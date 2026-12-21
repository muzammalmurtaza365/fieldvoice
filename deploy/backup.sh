#!/usr/bin/env bash
# Back up the stack's PostgreSQL (the "database" profile) and the deletion log.
#   deploy/backup.sh            writes deploy/backups/<time>.dump and <time>.deletions.jsonl
# With Cloud SQL, backups and point-in-time recovery are on (infra/); this covers a single VM.
set -euo pipefail
deploy_dir="$(cd "$(dirname "$0")" && pwd)"
STACK="${STACK:-fieldvoice-prod}"
out="${BACKUP_DIR:-$deploy_dir/backups}"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
umask 077
mkdir -p "$out"

docker exec "$STACK-db-1" sh -ec 'pg_dump --format=custom --no-owner -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
  >"$out/$stamp.dump.partial"
mv "$out/$stamp.dump.partial" "$out/$stamp.dump"
# The deletion log lives outside the database on purpose; keep it with the dump it belongs to.
docker run --rm -v "${STACK}_files:/files:ro" alpine:3.23 cat /files/deletions.jsonl \
  >"$out/$stamp.deletions.jsonl" 2>/dev/null || : >"$out/$stamp.deletions.jsonl"
echo "Backed up to $out/$stamp.dump ($(du -h "$out/$stamp.dump" | cut -f1))"
