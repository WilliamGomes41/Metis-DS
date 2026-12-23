set -eu
unset Nox OPENAI_API_KEY LINEAR_API_KEY GH_TOKEN GITHUB_TOKEN
p=$(cd "$(dirname "$0")" && pwd)
export METIS_PLAYWRIGHT_MODULE=$(node -p "require.resolve('playwright')")
export METIS_BROWSER_EXECUTABLE=/usr/bin/chromium
export METIS_BROWSER_BASE=http://127.0.0.1:45761
export METIS_BROWSER_OUTPUT="$p"
export PYTHONPATH="$PWD:$p"
bash scripts/test_postgres.sh >/dev/null
python -m uvicorn fixture361:app --host 127.0.0.1 --port 45761 >"$TMPDIR/server.log" 2>&1 &
server=$!
trap 'kill "$server" 2>/dev/null || true; wait "$server" || true' EXIT
for i in $(seq 1 120); do
  kill -0 "$server" || { tail -12 "$TMPDIR/server.log"; exit 1; }
  if curl -sf "$METIS_BROWSER_BASE/browser-manifest" >/dev/null; then break; fi
  sleep 1
done
node "$p/pilot.cjs"
