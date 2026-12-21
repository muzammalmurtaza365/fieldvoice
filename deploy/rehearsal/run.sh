#!/usr/bin/env bash
# Rehearse risky releases with the real images and scripts, under constant traffic.
# Usage: deploy/rehearsal/run.sh build | 1 | 2 | 3 | 4 | 5 | 6
set -euo pipefail
cd "$(dirname "$0")"
release=../release.sh
scenario="${1:?Usage: run.sh build|1|2|3|4|5|6}"
export IMAGE_PREFIX=fv-rehearsal

if [ "$scenario" = build ]; then
  ../build.sh rehearsal-base 2>/dev/null >&2 || { echo "Build failed" >&2; exit 1; }
  for n in 1 2 3 4 5 6; do
    docker build -q --build-arg "BASE=$IMAGE_PREFIX-backend:rehearsal-base" --build-arg "RELEASE=$n" \
      --build-arg "APP_VERSION=r$n" -t "$IMAGE_PREFIX-backend:r$n" . >/dev/null
    printf 'FROM %s\nRUN echo r%s > /usr/share/nginx/html/release.txt\n' "$IMAGE_PREFIX-web:rehearsal-base" "$n" |
      docker build -q -t "$IMAGE_PREFIX-web:r$n" - >/dev/null
    docker tag "$IMAGE_PREFIX-agent:rehearsal-base" "$IMAGE_PREFIX-agent:r$n"
  done
  # Release 2 as it might go wrong: one that crashes, and one that is not what its tag says.
  printf 'FROM %s\nCMD ["false"]\n' "$IMAGE_PREFIX-backend:r2" | docker build -q -t "$IMAGE_PREFIX-backend:crash" - >/dev/null
  docker tag "$IMAGE_PREFIX-backend:r2" "$IMAGE_PREFIX-backend:mislabelled"
  docker tag "$IMAGE_PREFIX-web:r2" "$IMAGE_PREFIX-web:crash"
  docker tag "$IMAGE_PREFIX-web:r2" "$IMAGE_PREFIX-web:mislabelled"
  docker tag "$IMAGE_PREFIX-agent:r2" "$IMAGE_PREFIX-agent:crash"
  docker tag "$IMAGE_PREFIX-agent:r2" "$IMAGE_PREFIX-agent:mislabelled"
  exit
fi

export STACK="fvr$scenario" EDGE_BIND="127.0.0.1:0" DRAIN_SECONDS=20
work="$(mktemp -d)"
export STATE_DIR="$work/state" ENV_FILE="$work/stack.env"
cat >"$ENV_FILE" <<ENV
DJANGO_DEBUG=false
DJANGO_SECRET_KEY=$(openssl rand -hex 32)
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,edge
POSTGRES_HOST=db
POSTGRES_DB=fieldvoice
POSTGRES_USER=fieldvoice
POSTGRES_PASSWORD=$(openssl rand -hex 16)
REDIS_URL=redis://redis:6379/0
FIELD_ENCRYPTION_KEYS=$(openssl rand -base64 32 | tr '+/' '-_')
BLIND_INDEX_KEY=$(openssl rand -hex 32)
AI_PROVIDER=fake
WAREHOUSE_BACKEND=fake
PUBLIC_URL=http://localhost
ENV

cleanup() { # removes only what this stack created
  local ids
  ids="$(docker ps -aq --filter "network=$STACK")"
  # shellcheck disable=SC2086
  [ -z "$ids" ] || docker rm -f $ids >/dev/null 2>&1
  docker volume rm "${STACK}_assets" "${STACK}_live" "${STACK}_db" "${STACK}_redis" >/dev/null 2>&1
  docker network rm "$STACK" >/dev/null 2>&1
  rm -rf "$work"
}
trap 'cleanup || true' EXIT

log() { { echo "## $*"; cat "$work/out"; } >>"${REHEARSAL_LOGS:-$work}/scenario-$scenario.log"; }
pass() { printf 'PASS  %3ss  %s\n' "$SECONDS" "$*"; }
fail() { echo "FAIL  $*"; echo "----- last output"; tail -25 "$work/out"; exit 1; }
ok() { # ok <what> <command...>
  local what="$1"; shift
  "$@" >"$work/out" 2>&1 || fail "$what"
  log "$what"
  pass "$what"
}
refused() { # refused <what> <expected message> <command...>
  local what="$1" message="$2"; shift 2
  if "$@" >"$work/out" 2>&1; then fail "$what (it was allowed)"; fi
  grep -qE "$message" "$work/out" || fail "$what (wrong reason)"
  log "$what"
  pass "$what"
}
sql() { docker exec -i "$STACK-db-1" psql -U fieldvoice -d fieldvoice -v ON_ERROR_STOP=1 -qAt -c "$1"; }
equals() { local got; got="$(sql "$3")"; [ "$got" = "$2" ] || { echo "got: $got" >"$work/out"; fail "$1"; }; pass "$1"; }
manage() { local tag="$1"; shift; docker run --rm -i --network "$STACK" --env-file "$ENV_FILE" "$IMAGE_PREFIX-backend:$tag" python manage.py "$@"; }
live_is() { "$release" status >"$work/out" 2>&1 && grep -q "^Live: $1 " "$work/out" || fail "live release is $1"; pass "live release is $1"; }

start() { # start <release> <insert-select for 300,000 existing rows>
  ok "first deploy of $1" "$release" deploy "$1" --first
  sql "INSERT INTO rehearsal_item $2 FROM generate_series(1, 300000) g; ANALYZE rehearsal_item" >/dev/null
  start_load
}
start_load() {
  docker run -d --name "$STACK-load" --network "$STACK" -v "$PWD/load.py:/load.py:ro" \
    "$IMAGE_PREFIX-backend:r1" python -u /load.py >/dev/null
  sleep 2
}
stop_load() {
  docker stop -t 90 "$STACK-load" >/dev/null
  docker logs "$STACK-load" 2>&1 | grep '^slow:' >>"${REHEARSAL_LOGS:-$work}/scenario-$scenario.log" || true
  docker logs "$STACK-load" 2>&1 | tail -1 | tee "$work/out"
  docker rm "$STACK-load" >/dev/null
}
no_failures() {
  stop_load >/dev/null
  grep -q '"failed": 0, "wrong_values": 0' "$work/out" || fail "zero failed requests and zero wrong values"
  pass "zero failed requests, zero lost or wrong values: $(cat "$work/out")"
}

case "$scenario" in
  1) echo "== 1. Add a required column, roll back, roll forward"
    start r1 "(id, phone) SELECT gen_random_uuid(), g::text"
    ok "deploy r2, which adds a required column" "$release" deploy r2
    ok "roll back to r1, which does not know the column" "$release" rollback
    sleep 3
    live_is r1
    ok "roll forward to r2" "$release" rollback
    no_failures
    equals "every row has a language" 0 "SELECT count(*) FROM rehearsal_item WHERE language IS NULL" ;;
  2) echo "== 2. Rename a column: copy data, crash halfway, roll back, stale data"
    start r2 "(id, phone) SELECT gen_random_uuid(), g::text"
    ok "deploy r3, which writes both columns" "$release" deploy r3
    docker run -d --name "$STACK-backfill" --network "$STACK" --env-file "$ENV_FILE" "$IMAGE_PREFIX-backend:r3" \
      python manage.py backfill item_contact --batch-size 2000 >/dev/null
    until [ "$(sql "SELECT count(*) > 20000 FROM rehearsal_item WHERE contact IS NOT NULL")" = t ]; do sleep 0.2; done
    docker rm -f "$STACK-backfill" >/dev/null
    equals "the copy was killed partway" t "SELECT count(*) > 0 FROM rehearsal_item WHERE contact IS NULL"
    ok "run the copy again to finish it" manage r3 backfill item_contact --batch-size 5000
    equals "all rows are copied" 0 "SELECT count(*) FROM rehearsal_item WHERE contact IS DISTINCT FROM phone"
    ok "roll back to r2, which updates only the old column" "$release" rollback
    sleep 3
    equals "some copied values are now stale" t "SELECT count(*) > 0 FROM rehearsal_item WHERE contact <> phone"
    refused "r4, which reads the new column, is refused" "item_contact" "$release" deploy r4
    live_is r2
    ok "return to r3" "$release" rollback
    ok "repair the stale rows" manage r3 backfill item_contact --batch-size 5000
    ok "deploy r4" "$release" deploy r4
    no_failures ;;
  3) echo "== 3. Index and rule on a full table: interrupted build, bad existing data"
    start r3 "(id, phone, contact) SELECT gen_random_uuid(), g::text, CASE WHEN g <= 5 THEN '' ELSE g::text END"
    sql "UPDATE rehearsal_item SET phone = '' WHERE contact = ''"
    # An open transaction keeps the index build waiting, so it can be cut off in the middle.
    docker exec -d "$STACK-db-1" psql -U fieldvoice -d fieldvoice -c "BEGIN; UPDATE rehearsal_item SET phone = phone WHERE phone = '7'; SELECT pg_sleep(8); COMMIT"
    sleep 1
    manage r4 migrate rehearsal 0004 </dev/null >"$work/migrate" 2>&1 & migrating=$!
    until [ "$(sql "SELECT count(*) FROM pg_stat_activity WHERE query LIKE 'CREATE INDEX CONCURRENTLY%'")" = 1 ]; do sleep 0.2; done
    sql "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE query LIKE 'CREATE INDEX CONCURRENTLY%'" >/dev/null
    wait "$migrating" && fail "the build should have been cut off"
    equals "the interrupted build left a broken index" f "SELECT indisvalid FROM pg_index WHERE indexrelid = 'item_contact'::regclass"
    refused "deploy r4 stops at the bad rows" "item_contact_not_empty" "$release" deploy r4
    live_is r3
    equals "the broken index was rebuilt" t "SELECT indisvalid FROM pg_index WHERE indexrelid = 'item_contact'::regclass"
    sql "UPDATE rehearsal_item SET phone = 'unknown', contact = 'unknown' WHERE phone = ''"
    ok "deploy r4 after the data is fixed" "$release" deploy r4
    equals "the rule covers old rows too" t "SELECT convalidated FROM pg_constraint WHERE conname = 'item_contact_not_empty'"
    no_failures ;;
  4) echo "== 4. A long transaction holds the table"
    start r1 "(id, phone) SELECT gen_random_uuid(), g::text"
    docker exec -d "$STACK-db-1" psql -U fieldvoice -d fieldvoice -c "BEGIN; SELECT 1 FROM rehearsal_item LIMIT 1; SELECT pg_sleep(300); COMMIT"
    sleep 1
    refused "deploy r2 gives up instead of blocking traffic" "stayed busy" "$release" deploy r2
    live_is r1
    sql "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE query LIKE '%pg_sleep%' AND pid <> pg_backend_pid()" >/dev/null
    ok "deploy r2 once the table is free" "$release" deploy r2
    no_failures
    slowest="$(sed -E 's/.*"slowest_ms": ([0-9]+).*/\1/' "$work/out")"
    [ "$slowest" -lt 5000 ] || fail "no request waited 5 seconds"
    pass "the slowest request took ${slowest} ms" ;;
  5) echo "== 5. Delete a column, and try to roll back past it"
    start r4 "(id, phone, contact) SELECT gen_random_uuid(), g::text, g::text"
    refused "dropping the column while r4 uses it is refused" "drops rehearsal_item.phone" "$release" deploy r6
    equals "the column is still there" 1 "SELECT count(*) FROM information_schema.columns WHERE table_name = 'rehearsal_item' AND column_name = 'phone'"
    ok "deploy r5, which forgets the column" "$release" deploy r5
    sleep 2
    ok "roll back to r4" "$release" rollback
    equals "r5 left new values that the old column does not have" t "SELECT count(*) > 0 FROM rehearsal_item WHERE contact IS DISTINCT FROM phone"
    refused "a backfill that would overwrite them is refused" "destroy newer values" manage r4 backfill item_contact
    ok "return to r5" "$release" rollback
    ok "deploy r6, which drops the column" "$release" deploy r6
    equals "the column is gone" 0 "SELECT count(*) FROM information_schema.columns WHERE table_name = 'rehearsal_item' AND column_name = 'phone'"
    ok "roll back to r5 still works" "$release" rollback
    manage r4 release_check --list </dev/null >"$work/r4"
    past_the_drop() { manage r6 release_check <"$work/r4"; }
    manage r3 release_check --list </dev/null >"$work/r3"
    skip_a_release() { manage r5 release_check <"$work/r3"; }
    refused "releasing r5 over r3, skipping r4, is refused" "stops writing" skip_a_release
    refused "going back to r4, which needs the column, is refused" "cannot run" past_the_drop
    refused "deploying r4 over a newer release is refused" "newer" "$release" deploy r4
    no_failures ;;
  6) echo "== 6. Broken releases, killed and overlapping deploys"
    start r1 "(id, phone) SELECT gen_random_uuid(), g::text"
    refused "a release that crashes never gets traffic" "did not become healthy" "$release" deploy crash
    refused "an image with the wrong version never gets traffic" "did not become healthy" "$release" deploy mislabelled
    live_is r1
    "$release" deploy r2 >"$work/first" 2>&1 & first=$!
    until [ -f "$STATE_DIR/lock/pid" ]; do sleep 0.1; done
    refused "a second deploy at the same time is refused" "Another release is running" "$release" deploy r2
    refused "unlocking a running deploy is refused" "still running" "$release" unlock
    until grep -q Switching "$work/first"; do sleep 0.1; done
    kill -9 "$first"; wait "$first" 2>/dev/null || true
    refused "after a kill, the next deploy waits for a person" "run: release.sh unlock" "$release" deploy r2
    ok "unlock recovers" "$release" unlock
    ok "status is readable" "$release" status
    grep -q 'Live: r2' "$work/out" || ok "deploy r2" "$release" deploy r2
    live_is r2
    live_record() { docker run --rm -i -v "${STACK}_live:/live" nginx:1.30.9-alpine sh -c "$1"; }
    live_record 'cp /live/live.conf /live/saved && echo "# damaged" > /live/live.conf'
    refused "a damaged live record stops a deploy" "cannot be read" "$release" deploy r1
    live_record 'mv /live/saved /live/live.conf'
    no_failures
    start_load
    sql "ALTER TABLE rehearsal_item RENAME COLUMN phone TO number"
    sleep 2
    sql "ALTER TABLE rehearsal_item RENAME COLUMN number TO phone"
    stop_load >/dev/null
    grep -q '"failed": 0,' "$work/out" && fail "control: the traffic test notices a careless rename"
    pass "control: the traffic test notices a careless rename: $(cat "$work/out")" ;;
  *) echo "Unknown scenario" >&2; exit 2 ;;
esac
