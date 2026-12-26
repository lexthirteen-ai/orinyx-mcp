#!/bin/sh
# Check a locally built image through its normal server entry point.
set -eu
if [ "$#" -lt 1 ] || [ "$#" -gt 2 ] || { [ "$#" -eq 2 ] && [ -z "$2" ]; }; then
    echo "usage: $0 IMAGE [EXPECTED_COMMIT_SHA]" >&2
    exit 2
fi

container=$(docker run --detach --pull=never --network none \
    -e MCP_PUBLIC_URL=http://127.0.0.1:8000 -e ORINYX_API_URL=http://localhost \
    -e ORINYX_HOP_SECRET="$(python3 -c 'import secrets; print(secrets.token_hex(32))')" "$1")
trap 'docker rm --force "$container" >/dev/null' EXIT

docker exec -i "$container" python - "${2-}" <<'PY'
import json
import sys
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

# Loopback only: a proxy set in the container's environment must not receive this request.
opener = build_opener(ProxyHandler({}))
deadline = time.monotonic() + 30
while True:
    try:
        with opener.open("http://127.0.0.1:8000/health", timeout=2) as response:
            actual = json.load(response)["commitSha"]
        break
    except URLError as exc:
        if not isinstance(exc.reason, ConnectionRefusedError) or time.monotonic() >= deadline:
            raise
        time.sleep(0.2)

expected = sys.argv[1] or None
if actual != expected:
    sys.exit(f"/health commitSha: expected {json.dumps(expected)}, got {json.dumps(actual)}")
print(f"/health commitSha: {json.dumps(actual)}")
PY
