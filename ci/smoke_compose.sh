#!/usr/bin/env bash
# Runs the notes API through the real containers from compose.yaml: tokens from the dev identity provider,
# storage in DynamoDB Local. Expects the stack to be up already. Usage: ci/smoke_compose.sh
set -euo pipefail

api=http://127.0.0.1:8000
fails=0
pass() { echo "ok   $1"; }
fail() { echo "FAIL $1"; fails=$((fails + 1)); }
expect() { # expect <name> <status> <curl args...>
  local name=$1 want=$2 got
  shift 2
  got=$(curl -s -o /tmp/body -w '%{http_code}' "$@")
  [[ $got == "$want" ]] && pass "$name ($got)" || { fail "$name: wanted $want, got $got"; cat /tmp/body; echo; }
}
token() {
  curl -sf -X POST http://127.0.0.1:9000/token -d "{\"sub\": \"$1\", \"scope\": \"notes:read notes:write\"}" \
    | jq -r .access_token
}

for _ in $(seq 60); do
  curl -sf "$api/health" >/dev/null && break
  sleep 2
done

alice=$(token alice)
bob=$(token bob)

expect "health" 200 "$api/health"
expect "no token" 401 "$api/v1/notes"
expect "create" 201 -X POST "$api/v1/notes" -H "Authorization: Bearer $alice" -H "content-type: application/json" \
  -d '{"title": "from compose", "body": "stored in DynamoDB Local"}'
id=$(jq -r .id /tmp/body)
expect "list" 200 "$api/v1/notes" -H "Authorization: Bearer $alice"
[[ $(jq -r '.items[0].id' /tmp/body) == "$id" ]] && pass "list has the note" || fail "list has the note"
expect "get" 200 "$api/v1/notes/$id" -H "Authorization: Bearer $alice"
expect "another user's get" 404 "$api/v1/notes/$id" -H "Authorization: Bearer $bob"
expect "another user's delete" 404 -X DELETE "$api/v1/notes/$id" -H "Authorization: Bearer $bob"
expect "delete" 204 -X DELETE "$api/v1/notes/$id" -H "Authorization: Bearer $alice"
expect "gone" 404 "$api/v1/notes/$id" -H "Authorization: Bearer $alice"

docker compose logs api >/tmp/api.log 2>&1
grep -qF "${alice##*.}" /tmp/api.log && fail "token kept out of the logs" || pass "token kept out of the logs"

if ((fails)); then
  echo "$fails check(s) failed"
  docker compose logs
  exit 1
fi
