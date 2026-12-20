#!/usr/bin/env bash
# Fails a pull request that changes a migration, contract or infrastructure without a rollback plan.
# Usage: PR_BODY="..." scripts/check_pr.sh <base ref>
set -euo pipefail
base="${1:?Usage: scripts/check_pr.sh <base ref>}"
risky="$(git diff --name-only "$base"...HEAD -- \
  'backend/apps/*/migrations/*' 'backend/warehouse/*' 'backend/openapi.yaml' 'infra/*' 'deploy/*')"
[ -n "$risky" ] || { echo "No migration, contract or infrastructure changes."; exit 0; }
plan="$(printf '%s\n' "${PR_BODY:-}" | sed -n '/^## Rollback plan/,/^## /p' | grep -v '^##' | grep -v '^<!--' | grep -v -- '-->$' | tr -d '[:space:]')"
if [ -z "$plan" ]; then
  echo "This pull request changes:" >&2
  echo "$risky" >&2
  echo "Fill in the 'Rollback plan' section of the description." >&2
  exit 1
fi
echo "Rollback plan present."
