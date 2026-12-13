#!/usr/bin/env bash
# Test the image's actual CMD. Only the API needs an empty canonical database.
set -euo pipefail
image=${1:?image}
endpoint=${2:?health endpoint}
db=
app=
cleanup() {
  if [[ -n "$app" ]]; then docker rm -fv "$app" >/dev/null || true; fi
  if [[ -n "$db" ]]; then docker rm -fv "$db" >/dev/null || true; fi
}
trap cleanup EXIT
network=(--network none)
if [[ "$endpoint" == 8080/v1/health ]]; then
  db=$(docker run -d --network none -e POSTGRES_PASSWORD=postgres postgres:16)
  # Use TCP to wait for the final server, not the temporary init socket.
  for attempt in {1..60}; do
    if docker exec "$db" pg_isready -q -h 127.0.0.1 -U postgres; then break; fi
    sleep 1
  done
  network=(--network "container:$db" -e METIS_CANONICAL_DB_DSN=postgresql://postgres:postgres@127.0.0.1/postgres)
  docker run --rm "${network[@]}" -v "$PWD/tests:/app/tests:ro" "$image" python -c \
    'import os; from tests.postgres_support import install_schema; install_schema(os.environ["METIS_CANONICAL_DB_DSN"])'
elif [[ "$endpoint" != 8000/health ]]; then
  exit 2
fi
app=$(docker run -d "${network[@]}" "$image")
docker exec -i "$app" python - "$endpoint" <<'PY' || { docker logs --tail 40 "$app"; exit 1; }
import json
import sys
import time
from urllib.request import urlopen

url = 'http://127.0.0.1:' + sys.argv[1]
deadline = time.monotonic() + 60
while True:
    try:
        with urlopen(url, timeout=3) as response:
            data = json.load(response)
            if response.status != 200 or data.get('status') != 'ok' or data.get('mode') != 'real':
                sys.exit('Unexpected service health result')
            print(url, response.status, data['status'], data['mode'])
            break
    except OSError:
        if time.monotonic() >= deadline:
            raise
        time.sleep(1)
PY
