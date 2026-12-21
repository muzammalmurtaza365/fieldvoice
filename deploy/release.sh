#!/usr/bin/env bash
# Blue/green releases. See deploy/RUNBOOK.md.
#
#   release.sh deploy <tag> [--first]   release the images with this tag
#   release.sh rollback                 return to the previous release; never touches the schema
#   release.sh status                   show the live slot and release
#   release.sh unlock                   clean up after a deploy that was killed
set -euo pipefail
deploy_dir="$(cd "$(dirname "$0")" && pwd)"

export STACK="${STACK:-fieldvoice-prod}"
export IMAGE_PREFIX="${IMAGE_PREFIX:-fieldvoice}"
export ENV_FILE="${ENV_FILE:-$deploy_dir/production.env}"
export STATE_DIR="${STATE_DIR:-$deploy_dir/state/$STACK}"
export COMPOSE_PROFILES="${COMPOSE_PROFILES-database}"
export SLOT="" TAG=""
drain_seconds="${DRAIN_SECONDS:-60}"
nginx_image=nginx:1.30.9-alpine
lock="$STATE_DIR/lock"

say() { echo "[$(date +%H:%M:%S)] $*"; }
die() { echo "STOPPED: $*" >&2; exit 1; }

# ---------- state ----------

# nginx's own config is the only record of the live slot. If it is unclear, stop; never guess.
# It lives in a Docker volume, where replacing it is atomic; on a host folder shared with
# Docker Desktop, nginx can briefly see no file at all.
live_volume() { docker run --rm -i --volume "${STACK}_live:/live" "$nginx_image" "$@"; }
has_live_conf() { live_volume test -s /live/live.conf 2>/dev/null; }
live_slot() {
  local conf slot
  conf="$(live_volume cat /live/live.conf 2>/dev/null)" ||
    die "No live slot is recorded. For a new server, use --first."
  # shellcheck disable=SC2016 # the $ is literal nginx syntax
  slot="$(sed -nE 's/^map "" \$live_slot \{ default (blue|green); \}$/\1/p' <<<"$conf")"
  case "$slot" in
    blue | green) echo "$slot" ;;
    *) die "The live slot cannot be read from live.conf" ;;
  esac
}
other_slot() { if [ "$1" = blue ]; then echo green; else echo blue; fi; }
edge() { docker exec "$STACK-edge-1" "$@"; }
serving_slot() { edge wget -qO- http://127.0.0.1:8080/__slot; }
confirm_live_slot() {
  local recorded serving
  recorded="$(live_slot)" || exit 1
  serving="$(serving_slot)" || die "nginx is not answering"
  [ "$recorded" = "$serving" ] ||
    die "nginx serves $serving but the config says $recorded. Run: release.sh unlock"
  echo "$recorded"
}

containers() { # containers <slot> [service]
  docker ps -aq --filter "label=com.docker.compose.project=$STACK-$1" \
    ${2:+--filter "label=com.docker.compose.service=$2"}
}
slot_tag() {
  local api
  api="$(containers "$1" api)"
  [ -n "$api" ] || die "Slot $1 holds no release"
  docker inspect --format '{{.Config.Image}}' "$api" | sed 's/.*://'
}

take_lock() {
  mkdir -p "$STATE_DIR"
  mkdir "$lock" 2>/dev/null ||
    die "Another release is running (pid $(cat "$lock/pid" 2>/dev/null || echo unknown)). If it was killed, run: release.sh unlock"
  echo $$ >"$lock/pid"
  trap 'rm -rf "$lock"' EXIT
  trap 'exit 130' INT TERM
}

# ---------- steps ----------

list_migrations() { # list_migrations <slot>; works whether or not the slot is running
  docker run --rm --network none --env-file "$ENV_FILE" "$IMAGE_PREFIX-backend:$(slot_tag "$1")" \
    python manage.py release_check --list
}

manage() { # manage <tag> <command...>
  local tag="$1"
  shift
  docker run --rm -i --network "$STACK" --env-file "$ENV_FILE" "$IMAGE_PREFIX-backend:$tag" \
    python manage.py "$@"
}

prepare() { # prepare <tag> <file with the live release's migrations, or empty>
  local attempt code
  for attempt in 1 2 3 4 5 6; do
    code=0
    if [ -n "$2" ]; then
      manage "$1" prepare_release <"$2" || code=$?
    else
      manage "$1" prepare_release --first </dev/null || code=$?
    fi
    case "$code" in
      0) return ;;
      75) say "Gave up waiting, so traffic is not blocked (attempt $attempt of 6)" ;;
      *) die "$1 is not safe to release. The live release was not touched." ;;
    esac
    sleep 3
  done
  die "The table stayed busy. The live release was not touched. Find the long transaction and try again."
}

wait_healthy() {
  local id deadline=$((SECONDS + 120)) state
  for id in $(containers "$1"); do
    while :; do
      state="$(docker inspect --format '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}unchecked{{end}} {{.RestartCount}}' "$id")"
      case "$state" in
        "running healthy "*) break ;;
        # Without a health check, "running" proves nothing. Every slot service must have one.
        *" unchecked "*) echo "$(docker inspect --format '{{.Name}}' "$id") has no health check" >&2; return 1 ;;
        exited* | dead* | *" "[3-9]) return 1 ;;
      esac
      [ $SECONDS -lt $deadline ] || return 1
      sleep 1
    done
  done
}

show_slot() { # why a slot is not healthy
  local id
  for id in $(containers "$1"); do
    docker inspect --format '--- {{.Name}}: {{.State.Status}}, {{if .State.Health}}{{.State.Health.Status}}{{else}}no health check{{end}}, restarts {{.RestartCount}}' "$id"
    docker logs --tail 10 "$id" 2>&1
  done >&2
}

smoke_test() { # smoke_test <slot> <tag>, straight to the idle slot
  local ready
  ready="$(edge wget -qO- --header 'Host: localhost' "http://api-$1:8000/readyz")" || return 1
  [[ "$ready" == *'"ready":true'* && "$ready" == *"\"version\":\"$2\""* ]] || return 1
  [ "$(edge wget -qO- "http://web-$1:8080/release.txt")" = "$2" ]
}

write_live_conf() {
  live_volume sh -ec 'cat >/live/live.conf.new && mv -f /live/live.conf.new /live/live.conf' <<CONF
# Written by release.sh. This is the only record of the live slot.
map "" \$live_slot { default $1; }
upstream api { server api-$1:8000; keepalive 0; }
upstream web { server web-$1:8080; keepalive 0; }
CONF
}

publicly_serving() { # publicly_serving <slot> <tag>
  local good=0
  for _ in $(seq 40); do
    if [ "$(serving_slot)" = "$1" ] &&
      [[ "$(edge wget -qO- --header 'Host: localhost' http://127.0.0.1:8080/readyz)" == *"\"version\":\"$2\""* ]]; then
      good=$((good + 1))
      [ $good -lt 3 ] || return 0
    else
      good=0
    fi
    sleep 0.25
  done
  return 1
}

switch_to() { # switch_to <new slot> <tag> <old slot>
  write_live_conf "$1"
  if edge nginx -t -q && edge nginx -s reload && publicly_serving "$1" "$2"; then return; fi
  write_live_conf "$3"
  edge nginx -s reload
  return 1
}

stop_slot() {
  local ids
  ids="$(containers "$1")"
  # shellcheck disable=SC2086
  [ -z "$ids" ] || docker stop $ids >/dev/null
}

drain() {
  local deadline=$((SECONDS + drain_seconds))
  # Not `edge ps | grep -q`: under pipefail, grep exiting early can fail the pipe and end the drain.
  while grep -q 'worker process is shutting down' <<<"$(edge ps)" && [ $SECONDS -lt $deadline ]; do sleep 1; done
  stop_slot "$1"
}

# Everything after the idle slot's containers exist. Shared by deploy and rollback.
go_live() { # go_live <new slot> <tag> <old slot>
  local old_worker
  if ! wait_healthy "$1" || ! smoke_test "$1" "$2"; then
    show_slot "$1"
    stop_slot "$1"
    die "$2 did not become healthy. $3 is still live."
  fi
  # The old worker must stop taking jobs before new code can queue a job it does not know.
  old_worker="$(containers "$3" worker)"
  docker kill --signal TERM "$old_worker" >/dev/null 2>&1 || true
  say "Switching traffic from $3 to $1"
  if ! switch_to "$1" "$2" "$3"; then
    docker stop "$old_worker" >/dev/null && docker start "$old_worker" >/dev/null
    stop_slot "$1"
    die "The switch failed and was undone. $3 is live."
  fi
  say "Draining $3"
  drain "$3"
  say "LIVE: $2 on $1. $3 is stopped and ready for a rollback."
}

# ---------- commands ----------

deploy() {
  TAG="${1:?Usage: release.sh deploy <tag> [--first]}"
  local first="${2:-}" live="" migrations="" part
  [ -f "$ENV_FILE" ] || die "Missing $ENV_FILE"
  for part in backend web agent; do
    docker image inspect "$IMAGE_PREFIX-$part:$TAG" >/dev/null 2>&1 || die "Image $IMAGE_PREFIX-$part:$TAG does not exist"
  done
  take_lock

  if [ "$first" = --first ]; then
    ! has_live_conf || die "This server already has a live slot. Leave out --first."
    SLOT=blue
    docker network inspect "$STACK" >/dev/null 2>&1 || docker network create "$STACK" >/dev/null
    docker volume create "${STACK}_assets" >/dev/null
    docker volume create "${STACK}_live" >/dev/null
    docker compose -p "$STACK" -f "$deploy_dir/compose.base.yaml" up --detach --wait --quiet-pull
  else
    live="$(confirm_live_slot)"
    SLOT="$(other_slot "$live")"
    say "Live: $(slot_tag "$live") on $live. Releasing $TAG to $SLOT."
    migrations="$STATE_DIR/live-migrations"
    list_migrations "$live" >"$migrations"
  fi

  say "Checking and migrating"
  prepare "$TAG" "$migrations"
  # BigQuery is not on the path of an interview, so its outage must not block a release.
  manage "$TAG" warehouse_migrate </dev/null || say "WARNING: warehouse migrations did not run. Exports wait until they do."

  docker run --rm --user 0 --volume "${STACK}_assets:/out" "$IMAGE_PREFIX-web:$TAG" sh -ec '
    cd /usr/share/nginx/html/assets
    for f in *; do [ -e "/out/$f" ] || { cp "$f" "/out/.$f" && mv "/out/.$f" "/out/$f"; }; done'

  say "Starting $SLOT"
  docker compose -p "$STACK-$SLOT" -f "$deploy_dir/compose.slot.yaml" up --detach --force-recreate --remove-orphans --quiet-pull 2>&1 |
    grep -iE 'error|failed' || true

  if [ "$first" = --first ]; then
    wait_healthy "$SLOT" || { show_slot "$SLOT"; die "$TAG did not become healthy"; }
    write_live_conf "$SLOT"
    COMPOSE_PROFILES="$COMPOSE_PROFILES,edge" docker compose -p "$STACK" -f "$deploy_dir/compose.base.yaml" up --detach --no-recreate
    publicly_serving "$SLOT" "$TAG" || die "nginx does not serve $TAG"
    say "LIVE: $TAG on $SLOT"
  else
    go_live "$SLOT" "$TAG" "$live"
  fi
}

rollback() {
  take_lock
  local live target tag code=0
  live="$(confirm_live_slot)"
  target="$(other_slot "$live")"
  tag="$(slot_tag "$target")"
  say "Rolling back from $(slot_tag "$live") to $tag. The schema stays as it is."
  list_migrations "$target" | manage "$(slot_tag "$live")" release_check || code=$?
  # 3: the target is the newer release, as after an earlier rollback. Ask it instead.
  if [ "$code" = 3 ]; then
    code=0
    list_migrations "$live" | manage "$tag" release_check || code=$?
  fi
  [ "$code" = 0 ] || die "$tag cannot run on the current schema. $live is still live. Fix forward instead."
  manage "$tag" backfill --check </dev/null || die "$tag reads data that is out of date. Run its backfill first."
  # shellcheck disable=SC2046
  docker start $(containers "$target") >/dev/null
  go_live "$target" "$tag" "$live"
}

status() {
  local live
  live="$(confirm_live_slot)"
  echo "Live: $(slot_tag "$live") on $live"
  echo "Idle: $(slot_tag "$(other_slot "$live")" 2>/dev/null || echo nothing) on $(other_slot "$live")"
}

unlock() {
  local pid recorded
  pid="$(cat "$lock/pid" 2>/dev/null || true)"
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then die "Release process $pid is still running"; fi
  recorded="$(live_slot)" || exit 1
  if [ "$(serving_slot)" != "$recorded" ]; then
    # Killed between writing the config and reloading. The slot was healthy before it was written.
    wait_healthy "$recorded" || die "$recorded is recorded as live but is not healthy. Fix this by hand."
    edge nginx -t -q && edge nginx -s reload
    sleep 1
    [ "$(serving_slot)" = "$recorded" ] || die "nginx did not switch to $recorded"
  fi
  # shellcheck disable=SC2046
  docker start $(containers "$recorded") >/dev/null
  wait_healthy "$recorded" || die "$recorded is not healthy"
  stop_slot "$(other_slot "$recorded")"
  rm -rf "$lock"
  say "Unlocked. $recorded is live."
}

case "${1:-}" in
  deploy) shift; deploy "$@" ;;
  rollback) rollback ;;
  status) status ;;
  unlock) unlock ;;
  *) sed -n '2,8p' "$0"; exit 2 ;;
esac
