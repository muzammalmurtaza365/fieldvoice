#!/usr/bin/env bash
# Prove a backup can be restored, and that deleted people stay deleted after a restore.
#   deploy/restore_drill.sh <backup.dump>
# Restores into a throwaway database, never the live one; removes it when done.
set -euo pipefail
deploy_dir="$(cd "$(dirname "$0")" && pwd)"
STACK="${STACK:-fieldvoice-prod}"
IMAGE_PREFIX="${IMAGE_PREFIX:-fieldvoice}"
ENV_FILE="${ENV_FILE:-$deploy_dir/production.env}"
dump="$(cd "$(dirname "${1:?Usage: restore_drill.sh <backup.dump>}")" && pwd)/$(basename "$1")"
drill="$STACK-restore-drill"
say() { echo "[$(date +%H:%M:%S)] $*"; }

live_api="$(docker ps -q --filter "label=com.docker.compose.project" --filter "network=$STACK" --filter "label=com.docker.compose.service=api" | head -1)"
[ -n "$live_api" ] || { echo "No running api container on $STACK" >&2; exit 1; }
image="$(docker inspect --format '{{.Config.Image}}' "$live_api")"
password="$(openssl rand -hex 16)"

cleanup() { docker rm -f "$drill" >/dev/null 2>&1 || true; }
trap cleanup EXIT

say "Starting a throwaway database"
docker run -d --name "$drill" --network "$STACK" -e POSTGRES_PASSWORD="$password" \
  -e POSTGRES_USER=fieldvoice -e POSTGRES_DB=fieldvoice postgres:18.7-alpine >/dev/null
until docker exec "$drill" pg_isready -h 127.0.0.1 -U fieldvoice -q; do sleep 1; done

say "Restoring $(basename "$dump")"
docker exec -i "$drill" pg_restore --no-owner -U fieldvoice -d fieldvoice <"$dump"

# The release running now must be able to use the restored schema.
run() {
  docker run --rm -i --network "$STACK" --env-file "$ENV_FILE" -e POSTGRES_HOST="$drill" \
    -e POSTGRES_PASSWORD="$password" -e POSTGRES_USER=fieldvoice -e POSTGRES_DB=fieldvoice \
    -v "${STACK}_files:/var/lib/fieldvoice:ro" "$image" "$@"
}
say "Checking the schema against $image"
run python manage.py migrate --check >/dev/null || { echo "FAIL: the backup needs migrations" >&2; exit 1; }

say "Replaying the deletion log"
run python manage.py replay_deletions
left="$(run python manage.py shell -c '
from apps.lifecycle.stores import DeletionLog
from apps.participants.models import Participant
ids = [e["participant_id"] for e in DeletionLog().entries()]
print(Participant.unscoped.filter(id__in=ids, deleted_at__isnull=True).count())')"
counts="$(docker exec "$drill" psql -U fieldvoice -d fieldvoice -tAc \
  "select (select count(*) from participants_participant) || ' participants, ' || (select count(*) from interviews_turn) || ' turns'")"
say "Restored: $counts"
if [ "$left" != 0 ]; then
  echo "FAIL: $left deleted participants came back without being marked deleted" >&2
  exit 1
fi
say "PASS: the backup restores, and every deleted participant is blocked again (the worker clears their rows)."
