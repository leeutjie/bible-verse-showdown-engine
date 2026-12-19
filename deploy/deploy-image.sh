#!/usr/bin/env bash
set -euo pipefail

image=${1:?Pass an ECR image by digest}
if [[ ! $image =~ ^[0-9]{12}\.dkr\.ecr\.([a-z0-9-]+)\.amazonaws\.com/[a-z0-9/_-]+@sha256:[0-9a-f]{64}$ ]]; then
  echo 'Expected a private ECR image URI with a sha256 digest.' >&2
  exit 2
fi
region=${BASH_REMATCH[1]}

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
exec 9>.deploy.lock
flock --exclusive 9

export VERSE_IMAGE=$image
compose=(docker compose --env-file .env -f compose.yaml -f compose.production.yaml)
origin=$("${compose[@]}" config --format json | jq -er .services.app.environment.VERSE_ORIGIN)
host=${origin#https://}
export DOCKER_CONFIG
DOCKER_CONFIG=$(mktemp -d)
trap 'rm -r -- "$DOCKER_CONFIG"' EXIT

aws ecr get-login-password --region "$region" | docker login --username AWS --password-stdin "${image%%/*}"
docker pull "$image"
"${compose[@]}" up -d --wait --wait-timeout 90 db redis
"${compose[@]}" run --rm --no-deps migrate
"${compose[@]}" up -d --wait --wait-timeout 90 --no-deps app ingress

curl --fail --silent --show-error --output /dev/null --retry 12 --retry-all-errors \
  --retry-max-time 120 --max-time 8 --resolve "$host:443:127.0.0.1" "$origin/api/v1/meta"
printf 'Deployed %s\n' "$image"
