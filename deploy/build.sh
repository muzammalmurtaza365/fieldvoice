#!/usr/bin/env bash
# Build both production images for one release: deploy/build.sh <tag>
set -euo pipefail
cd "$(dirname "$0")/.."
tag="${1:?Usage: deploy/build.sh <tag>}"
prefix="${IMAGE_PREFIX:-fieldvoice}"
docker build --quiet --target runtime --build-arg "APP_VERSION=$tag" -t "$prefix-backend:$tag" backend &
backend=$!
docker build --quiet --target runtime --build-arg "APP_VERSION=$tag" -t "$prefix-web:$tag" web &
web=$!
wait "$backend"
wait "$web"
