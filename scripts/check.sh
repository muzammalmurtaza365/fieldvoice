#!/usr/bin/env bash
# Runs the checks in parallel, locally and in CI.
# Usage: scripts/check.sh [backend] [agent] [contract] [web] [infra] [security]   (default: all)
set -euo pipefail
cd "$(dirname "$0")/.."

groups=" ${*:-backend agent contract web infra security} "
for group in $groups; do
  case "$group" in
    backend | agent | contract | web | infra | security) ;;
    *) echo "Unknown check group: $group" >&2; exit 2 ;;
  esac
done
wants() { [[ "$groups" == *" $1 "* ]]; }

[ -f .env ] || cp .env.example .env

logs="$(mktemp -d)"
trap 'rm -rf "$logs"' EXIT
names=()
pids=()

# At most this many checks run at once. More than that overloads a laptop and is slower overall.
mkfifo "$logs/slots"
exec 9<>"$logs/slots"
for ((i = 0; i < ${CHECK_JOBS:-4}; i++)); do echo >&9; done

run() { # run <name> <command...>
  local name="$1"
  shift
  (
    read -r -u 9
    start=$SECONDS
    status=0
    "$@" >"$logs/$name" 2>&1 || status=$?
    echo $((SECONDS - start)) >"$logs/$name.time"
    echo >&9
    exit "$status"
  ) &
  names+=("$name")
  pids+=("$!")
}

in_service() { # in_service <service> <shell command>
  docker compose run --rm --no-deps -T "$1" sh -ec "$2"
}

check_contract() {
  in_service api 'python manage.py spectacular --validate --fail-on-warn' >"$logs/openapi.yaml"
  diff -u backend/openapi.yaml "$logs/openapi.yaml" &&
    in_service web 'npx openapi-typescript' <"$logs/openapi.yaml" >"$logs/schema.d.ts" &&
    diff -u web/src/api/schema.d.ts "$logs/schema.d.ts" ||
    { echo "The API contract is out of date. Run: make contract"; return 1; }
}

check_infra() {
  docker run --rm -v "$PWD/infra:/infra" -w /infra --entrypoint sh hashicorp/terraform:1.17.3 -ec '
    terraform fmt -check -recursive -diff
    for env in staging production; do
      terraform -chdir=$env init -backend=false -input=false -lockfile=readonly
      terraform -chdir=$env validate
    done'
}

check_secrets() {
  # Only files git would track, so the ignored local .env is not scanned.
  git ls-files --cached --others --exclude-standard -z | tar --null -T - -cf - |
    docker run --rm -i --entrypoint sh zricethezav/gitleaks:v8.30.1 -ec '
      mkdir /tmp/repo && tar -xf - -C /tmp/repo && gitleaks dir /tmp/repo --no-banner --redact'
}

services=()
if wants backend || wants contract || wants security; then services+=(api); fi
if wants web || wants contract || wants security; then services+=(web); fi
if wants agent || wants security; then services+=(agent); fi
if [ ${#services[@]} -gt 0 ]; then docker compose build --quiet "${services[@]}"; fi
if wants backend; then docker compose up --detach --wait --quiet-pull db redis; fi

if wants backend; then
  run backend-lint in_service api 'ruff check . && ruff format --check .'
  run backend-types in_service api 'mypy .'
  run backend-tests in_service api 'MIGRATIONS_IDEMPOTENT=false pytest'
  run migrations in_service api 'python manage.py makemigrations --check --dry-run && python manage.py check_migrations && python manage.py warehouse_migrate --check'
fi
if wants agent; then
  run agent in_service agent 'ruff check . && ruff format --check . && mypy . && pytest -q'
fi
if wants contract; then run contract check_contract; fi
if wants web; then
  run web-lint in_service web 'npm run lint'
  run web-types in_service web 'npm run types'
  run web-tests in_service web 'npm test'
  run web-build in_service web 'npm run build'
fi
if wants infra; then run infra check_infra; fi
if wants security; then
  run python-audit in_service api 'pip-audit --cache-dir /tmp/pip-audit --progress-spinner off'
  run npm-audit in_service web 'npm audit --audit-level=high'
  run secrets check_secrets
fi

failed=0
for i in "${!pids[@]}"; do
  name="${names[$i]}"
  if wait "${pids[$i]}"; then
    result=PASS
  else
    result=FAIL
    failed=1
    echo "----- $name -----"
    cat "$logs/$name"
  fi
  printf '%-5s %-15s %ss\n' "$result" "$name" "$(cat "$logs/$name.time")" >>"$logs/summary"
done
echo
cat "$logs/summary"
exit "$failed"
