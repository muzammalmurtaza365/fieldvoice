#!/usr/bin/env bash
# Runs the previous release's tests on the new schema. During a deploy, and after a rollback,
# the old code really does run on it.
# Usage: scripts/check_previous_release.sh <git ref of the previous release>
set -euo pipefail
cd "$(dirname "$0")/.."
ref="${1:?Usage: scripts/check_previous_release.sh <git ref>}"
git rev-parse --verify --quiet "$ref^{commit}" >/dev/null || { echo "Unknown ref: $ref" >&2; exit 2; }

# A migration that may already have run somewhere must never change.
changed="$(git diff --name-only --diff-filter=MDR "$ref" -- 'backend/apps/*/migrations/0*.py')"
if [ -n "$changed" ]; then
  echo "These migrations were already released. Add a new one instead of changing them:" >&2
  echo "$changed" >&2
  exit 1
fi

[ -f .env ] || cp .env.example .env
old="$(mktemp -d)"
image="fieldvoice-backend:previous-$$"
trap 'rm -rf "$old"; docker image rm "$image" >/dev/null 2>&1 || true' EXIT
git archive "$ref" backend | tar -x -C "$old"

docker compose build --quiet api &
new_build=$!
docker build --quiet --target dev -t "$image" "$old/backend" >/dev/null &
old_build=$!
wait "$new_build"
wait "$old_build"
docker compose up --detach --wait --quiet-pull db redis

# pytest-django adds "test_" to the name, and --reuse-db keeps the schema it finds.
docker compose exec -T db sh -ec '
  dropdb -U "$POSTGRES_USER" --if-exists test_previous_release
  createdb -U "$POSTGRES_USER" test_previous_release'
docker compose run --rm --no-deps -T -e POSTGRES_DB=test_previous_release api python manage.py migrate --noinput
docker run --rm --network fieldvoice_default --env-file .env \
  -e POSTGRES_HOST=db -e POSTGRES_DB=previous_release -e REDIS_URL=redis://redis:6379/0 \
  "$image" pytest -q --reuse-db
echo "The previous release ($ref) works on the new schema."
