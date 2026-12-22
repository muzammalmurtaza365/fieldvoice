#!/usr/bin/env bash
# Run three real releases through blue/green on this machine, with demo data, and leave the
# last one serving at http://localhost:8200. Uses only local git and Docker; nothing is pushed.
#
#   scripts/demo_release_train.sh          build, deploy A, seed, B, backfill, rollback, C
#   scripts/demo_release_train.sh down     remove the demo stack and its data
#   DEMO_PAUSE=1 scripts/...               wait for Enter between steps (for a recording)
#
# The releases are commits on this branch:
#   A  the app, with messy hand-typed participant references
#   B  expand: add a nullable external_ref_key; a backfill fixes old rows
#   C  contract: the backfill is required, an index is built CONCURRENTLY, imports match on it
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

export STACK="${STACK:-fieldvoice-demo}"
export IMAGE_PREFIX="${IMAGE_PREFIX:-fieldvoice-demo}"
export EDGE_BIND="${EDGE_BIND:-127.0.0.1:8200}"
export STATE_DIR="$root/deploy/state/$STACK"
export ENV_FILE="$STATE_DIR/stack.env"
export DRAIN_SECONDS="${DRAIN_SECONDS:-10}"
release="$root/deploy/release.sh"
url="http://localhost:${EDGE_BIND##*:}"

# B is found by its message; A is the commit before it; C is the latest commit.
B="${RELEASE_B:-$(git log --format=%h --grep '^Release B:' -1)}"
[ -n "$B" ] || { echo "No 'Release B:' commit on this branch" >&2; exit 1; }
A="${RELEASE_A:-$(git rev-parse --short "$B~1")}"
C="${RELEASE_C:-$(git rev-parse --short HEAD)}"

step() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; [ -z "${DEMO_PAUSE:-}" ] || read -rp "    (Enter to go on) " _; }
note() { printf '    %s\n' "$*"; }
sql() {
  docker exec -i "$STACK-db-1" psql -U fieldvoice -d fieldvoice -v ON_ERROR_STOP=1 -P pager=off -c "$1"
}
manage() { # manage <tag> <command...>
  local tag="$1"
  shift
  docker run --rm -i --network "$STACK" --env-file "$ENV_FILE" "$IMAGE_PREFIX-backend:$tag" python manage.py "$@"
}

down() {
  local ids project
  for project in "$STACK" "$STACK-blue" "$STACK-green"; do
    ids="$(docker ps -aq --filter "label=com.docker.compose.project=$project")"
    # shellcheck disable=SC2086
    [ -z "$ids" ] || docker rm -f $ids >/dev/null
  done
  ids="$(docker volume ls -q --filter "name=^${STACK}_")"
  # shellcheck disable=SC2086
  [ -z "$ids" ] || docker volume rm $ids >/dev/null
  docker network rm "$STACK" >/dev/null 2>&1 || true
  rm -rf "$STATE_DIR"
  echo "Removed the $STACK stack and its data."
}

build() { # build <commit>: the backend from a worktree of that commit; web and agent from here
  # The releases differ only in the backend, so the web and agent come from the current tree,
  # tagged with each commit (the web image carries the tag, which the smoke test checks).
  local commit="$1" tree="$STATE_DIR/worktrees/$1"
  if ! docker image inspect "$IMAGE_PREFIX-backend:$commit" >/dev/null 2>&1; then
    git worktree add --detach --force "$tree" "$commit" >/dev/null 2>&1
    docker build --quiet --target runtime --build-arg "APP_VERSION=$commit" \
      -t "$IMAGE_PREFIX-backend:$commit" "$tree/backend" >/dev/null
    git worktree remove --force "$tree"
  fi
  docker build --quiet --target runtime --build-arg "APP_VERSION=$commit" \
    -t "$IMAGE_PREFIX-web:$commit" web >/dev/null
  docker build --quiet --target runtime -t "$IMAGE_PREFIX-agent:$commit" agent >/dev/null
  note "$commit: built"
}

write_env() {
  [ -f "$ENV_FILE" ] && return
  mkdir -p "$STATE_DIR"
  (
    umask 077
    cat >"$ENV_FILE" <<ENV
DJANGO_DEBUG=false
DJANGO_SECRET_KEY=$(openssl rand -hex 32)
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,edge
POSTGRES_HOST=db
POSTGRES_DB=fieldvoice
POSTGRES_USER=fieldvoice
POSTGRES_PASSWORD=$(openssl rand -hex 16)
REDIS_URL=redis://redis:6379/0
PUBLIC_URL=$url
FIELD_ENCRYPTION_KEYS=$(openssl rand -base64 32 | tr '+/' '-_')
BLIND_INDEX_KEY=$(openssl rand -hex 32)
AI_PROVIDER=fake
WAREHOUSE_BACKEND=fake
TELEPHONY_PROVIDER=fake
PAYOUT_PROVIDER=fake
ENV
  )
}

refs() { # what the clean-up is about, for one organization
  sql "SELECT p.external_ref AS typed, p.external_ref_key AS key
       FROM participants_participant p JOIN accounts_organization o ON o.id = p.organization_id
       WHERE o.name = 'Northwind Transit Research' ORDER BY p.created_at LIMIT 8"
}

if [ "${1:-}" = down ]; then
  down
  exit
fi
if docker network inspect "$STACK" >/dev/null 2>&1; then
  echo "The $STACK stack already exists. Open $url, or start again with: $0 down" >&2
  exit 1
fi

step "Building releases A=$A, B=$B, C=$C from local commits"
write_env
for commit in "$A" "$B" "$C"; do build "$commit"; done

step "Release A: first deploy to the blue slot"
"$release" deploy "$A" --first

step "Seeding demo organizations, users and interviews through release A"
# The password goes to a file under deploy/state (ignored by git), never to the screen.
mkdir -p "$STATE_DIR/secret"
chmod 777 "$STATE_DIR/secret" # the container's app user writes it; the file itself is 0600
docker run --rm --network "$STACK" --env-file "$ENV_FILE" --volume "$STATE_DIR/secret:/out" \
  "$IMAGE_PREFIX-backend:$A" python manage.py seed_demo --allow-production --password-file /out/demo-password
chmod 700 "$STATE_DIR/secret"
sql "SELECT o.name AS organization, count(p.id) AS participants
     FROM accounts_organization o LEFT JOIN participants_participant p ON p.organization_id = o.id
     GROUP BY o.name ORDER BY o.name"
note "References were typed by hand, so one person can look like many:"
sql "SELECT p.external_ref AS typed FROM participants_participant p
     JOIN accounts_organization o ON o.id = p.organization_id
     WHERE o.name = 'Northwind Transit Research' ORDER BY p.created_at LIMIT 8"

step "Release B (expand): blue/green deploy; migration participants/0003 adds a nullable column"
manage "$B" sqlmigrate participants 0003
"$release" deploy "$B"
note "Old rows have no key yet. The migration moved no data, so it took milliseconds:"
refs

step "Backfill: fix and fill the key in batches, while B serves traffic"
manage "$B" backfill participant_external_ref_key --batch-size 50
refs

step "Something is wrong with B: roll back to A. The schema stays; A ignores the new column"
"$release" rollback
note "Release A keeps working, and writes rows the way it always did:"
manage "$A" shell -c '
from apps.accounts.models import Organization
from apps.participants.models import Participant
from apps.participants.services import import_participants
org = Organization.objects.get(name="Northwind Transit Research")
import_participants(org, [{"email": "late.signup@example.com", "external_ref": "nw 9001 "}])
first = Participant.objects.filter(organization=org).order_by("created_at").first()
Participant.objects.filter(organization=org, id=first.id).update(external_ref="nw_0001_b")
'
note "One new row with no key, and one row whose key is now stale:"
sql "SELECT external_ref AS typed, external_ref_key AS key FROM participants_participant
     WHERE external_ref IN ('nw 9001 ', 'nw_0001_b')"

step "Release C (contract) is refused: it reads the key, and rows are out of date"
if "$release" deploy "$C"; then
  echo "C was released with stale data; the gate did not work." >&2
  exit 1
fi
note "A is still live. Migration participants/0004 (the CONCURRENTLY built index) already ran:"
sql "SELECT indexrelid::regclass AS index, indisvalid AS valid FROM pg_index
     WHERE indexrelid = 'participant_ref_key'::regclass"

step "Run the backfill again: it finds the new row and the stale one"
manage "$C" backfill participant_external_ref_key
manage "$C" backfill --check

step "Release C: blue/green deploy, now allowed"
"$release" deploy "$C"
"$release" status
sql "SELECT external_ref AS typed, external_ref_key AS key FROM participants_participant
     WHERE external_ref IN ('nw 9001 ', 'nw_0001_b')"

step "Release C at work: import samples/participants.csv into a live study"
note "Messy references now match: 'CRM 2001' finds the person imported as 'crm-2001'."
manage "$C" shell -c '
import sys
from django.db import transaction
from apps.accounts.models import Organization
from apps.interviews.models import Interview
from apps.participants.services import import_participants, read_rows
from apps.studies.models import Study
org = Organization.objects.get(name="Northwind Transit Research")
study = Study.objects.get(organization=org, status="live")
with transaction.atomic():
    result = import_participants(org, read_rows(sys.stdin.buffer.read()), "US")
    for person in result.created + result.existing:
        Interview.objects.get_or_create(organization=org, study=study, participant=person)
print(f"{len(result.created)} new, {len(result.existing)} matched an existing person, "
      f"{len(result.skipped)} rejected with a reason, all invited to {study.title!r}")
' <samples/participants.csv
note "Those with a phone number have a Call button on the study's Participants tab."

step "Done"
note "Open $url and sign in as owner.northwind@demo.fieldvoice.test"
note "The demo password is in deploy/state/$STACK/secret/demo-password"
note "Roll back with: STACK=$STACK IMAGE_PREFIX=$IMAGE_PREFIX ENV_FILE=$ENV_FILE STATE_DIR=$STATE_DIR deploy/release.sh rollback"
note "Remove everything with: $0 down"
