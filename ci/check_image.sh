#!/usr/bin/env bash
# Checks a built app image the way it will run: as whom, with what in it, and that it starts with a read-only
# filesystem and no capabilities. Usage: ci/check_image.sh <image>
set -euo pipefail

image=${1:?usage: ci/check_image.sh <image>}
port=18000
fails=0

pass() { echo "ok   $1"; }
fail() { echo "FAIL $1"; fails=$((fails + 1)); }
in_image() { docker run --rm --entrypoint python "$image" -c "$1"; }

[[ $(docker image inspect -f '{{.Config.User}}' "$image") == 10001 ]] && pass "runs as uid 10001" || fail "runs as uid 10001"
in_image "import os, sys; sys.exit(os.getuid() == 0)" && pass "not root inside" || fail "not root inside"
in_image "import os, sys; sys.exit(os.access('/srv/app/main.py', os.W_OK))" \
  && pass "app code not writable" || fail "app code not writable"
in_image "import os, sys; sys.exit(os.path.exists('/srv/scripts'))" \
  && pass "no dev identity provider" || fail "no dev identity provider"
in_image "import importlib.util, sys; sys.exit(importlib.util.find_spec('pip') is not None)" \
  && pass "no pip" || fail "no pip"
in_image "import os, sys; sys.exit(not os.access('/opt/extensions/lambda-adapter', os.X_OK))" \
  && pass "lambda adapter present" || fail "lambda adapter present"

# Production with the default (dev, plain http) identity provider must refuse to start (THREAT_MODEL S4).
if out=$(timeout 60 docker run --rm -e APP_ENVIRONMENT=production "$image" 2>&1); then
  fail "production refuses the dev identity provider"
else
  grep -q "oidc_issuer must be an https URL" <<<"$out" \
    && pass "production refuses the dev identity provider" || { echo "$out" | tail -5; fail "production refuses the dev identity provider"; }
fi

cid=$(docker run -d --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges \
  -e APP_ENVIRONMENT=local -p "127.0.0.1:$port:8000" "$image")
trap 'docker rm -f "$cid" >/dev/null' EXIT

for _ in $(seq 60); do
  [[ $(docker inspect -f '{{.State.Health.Status}}' "$cid") == healthy ]] && break
  sleep 1
done
[[ $(docker inspect -f '{{.State.Health.Status}}' "$cid") == healthy ]] \
  && pass "healthy, read-only, no capabilities" || { docker logs "$cid" | tail -20; fail "healthy, read-only, no capabilities"; }

headers=$(curl -s -D - -o /dev/null "http://127.0.0.1:$port/health")
grep -qi '^x-content-type-options: nosniff' <<<"$headers" && pass "security headers" || fail "security headers"
grep -qi '^server:' <<<"$headers" && echo "note server header: $(grep -i '^server:' <<<"$headers")"

docker exec "$cid" python -c "open('/srv/app/x', 'w')" 2>/dev/null && fail "root filesystem read-only" \
  || pass "root filesystem read-only"

# The app's own access line, as JSON with the route template, and no uvicorn access line beside it.
logs=$(docker logs "$cid" 2>&1)
python3 - "$logs" <<'PY' && pass "JSON access log" || fail "JSON access log"
import json, sys
lines = [json.loads(l) for l in sys.argv[1].splitlines() if l.startswith("{")]
assert any(l.get("route") == "/health" and l.get("status") == 200 for l in lines), lines
assert not any('"GET /health HTTP/1.1"' in l for l in sys.argv[1].splitlines())
PY

if ((fails)); then
  echo "$fails check(s) failed"
  exit 1
fi
