#!/usr/bin/env bash
set -euo pipefail

POSTGRES_ADMIN_PASSWORD=$(openssl rand -hex 24)
POSTGRES_APP_PASSWORD=$(openssl rand -hex 24)
VERSE_SESSION_SECRET=$(openssl rand -hex 32)
export POSTGRES_ADMIN_PASSWORD POSTGRES_APP_PASSWORD VERSE_SESSION_SECRET

compose=(docker compose --env-file .env.example -p "verse-ingress-ci-${GITHUB_RUN_ID:-$$}" \
  -f compose.yaml -f compose.production.yaml)
cleanup() {
  if (( $? != 0 )); then
    "${compose[@]}" logs --tail 25
  fi
  "${compose[@]}" down --volumes
}
trap cleanup EXIT

"${compose[@]}" up -d --wait db redis
"${compose[@]}" run --rm --no-deps migrate
"${compose[@]}" up -d --wait --no-deps app ingress

container=$("${compose[@]}" ps -q app)
[[ $(docker inspect --format '{{.HostConfig.ReadonlyRootfs}}' "$container") == true ]]
[[ $(docker inspect --format '{{json .HostConfig.CapDrop}}' "$container") == '["ALL"]' ]]
[[ $(docker inspect --format '{{len .HostConfig.PortBindings}}' "$container") == 0 ]]
"${compose[@]}" exec -T app python -c '
import http.client
conn = http.client.HTTPConnection("127.0.0.1", 8000)
conn.request("GET", "/healthz", headers={"Host": "unexpected.test"})
assert conn.getresponse().status == 400
'

body="$RUNNER_TEMP/verse-ingress-body"
redirect=$(curl -fsS --retry 10 --retry-connrefused --max-time 5 \
  --resolve localhost:80:127.0.0.1 -o "$body" -w '%{http_code} %{redirect_url}' \
  http://localhost/healthz)
[[ $redirect == '308 https://localhost/healthz' ]]
"${compose[@]}" cp ingress:/data/caddy/pki/authorities/local/root.crt "$RUNNER_TEMP/verse-ingress-root.crt"
curl_tls=(curl --cacert "$RUNNER_TEMP/verse-ingress-root.crt" --resolve localhost:443:127.0.0.1 --max-time 10)
status=$("${curl_tls[@]}" -sS -o "$body" -w '%{http_code}' -H 'Host: unexpected.test' https://localhost/healthz)
[[ $status == 421 ]]

for forwarded_ip in 192.0.2.10 192.0.2.11; do
  "${curl_tls[@]}" -fsS -o "$body" -H "X-Forwarded-For: $forwarded_ip" https://localhost/api/v1/meta
done
key=$("${compose[@]}" exec -T redis redis-cli --scan --pattern 'verse-showdown:rate:api:*')
[[ $key =~ ^verse-showdown:rate:api:[0-9a-f]{64}$ ]]
for address in 172.30.80.2 192.0.2.10 192.0.2.11; do
  hash=$(printf '%s' "$address" | sha256sum)
  [[ $key != "verse-showdown:rate:api:${hash%% *}" ]]
done
[[ $("${compose[@]}" exec -T redis redis-cli GET "$key") == 2 ]]
