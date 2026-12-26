#!/usr/bin/env bash
# Starts the real API and frontend on a new throwaway database that holds one playable
# synthetic period. Stays in the foreground; stopping it stops both servers.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

# A server that already runs here would answer in place of the new one and take the orders.
for url in http://127.0.0.1:8000/ http://localhost:5173/; do
  if curl -s -o /dev/null --max-time 3 "$url"; then
    echo "Something already runs at $url. Nothing was started." >&2
    exit 1
  fi
done

mkdir -p frontend/test-results
out=$(mktemp -d "$PWD/frontend/test-results/verify-run.XXXXXX")

# Set here and not read from backend/.env, so every write below goes to the new file.
export PYTHON_DOTENV_DISABLED=1
export DATABASE_URL="sqlite:///$out/verify.db"
JWT_SECRET_KEY=$(openssl rand -hex 32)
export JWT_SECRET_KEY
unset FRONTEND_URL ENABLE_DEV_TOOLS

(cd backend && exec venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000) > "$out/api.log" 2>&1 &
api=$!
(cd frontend && VITE_ENABLE_DEV_TOOLS=false VITE_API_URL=http://127.0.0.1:8000 exec node_modules/.bin/vite --host localhost --port 5173 --strictPort) > "$out/web.log" 2>&1 &
web=$!
trap 'kill "$api" "$web" 2>/dev/null || true' EXIT

ready=
for _ in $(seq 1 240); do
  if ! kill -0 "$api" 2>/dev/null || ! kill -0 "$web" 2>/dev/null; then break; fi
  if curl -sf -o /dev/null http://127.0.0.1:8000/ && curl -sf -o /dev/null http://localhost:5173/; then
    ready=1
    break
  fi
  sleep 0.25
done
if [ -z "$ready" ]; then
  echo "The app did not start." >&2
  tail -n 20 "$out/api.log" "$out/web.log" >&2
  exit 1
fi

cd backend
for migration in 005_history_storage 006_history_ingestion 007_historical_game_sessions 008_historical_ledger; do
  venv/bin/python "scripts/migrations/$migration.py" --database-url "$DATABASE_URL" --apply
done > "$out/history.log"
history() { venv/bin/python scripts/ingest_history.py --database-url "$DATABASE_URL" "$@"; }
data=tests/fixtures/history
for source in krx-calendar us-index-calendar krx-listings us-index-listings krx-splits krx-suspensions krx-bars us-index-bars h10-usdkrw; do
  history ingest "$data/$source.manifest.json" --apply
done >> "$out/history.log"
report=$(history verify "$data/kr-1997-imf.spec.json" | venv/bin/python -c 'import json, sys; print(json.load(sys.stdin)["sha256"])')
history promote "$data/kr-1997-imf.spec.json" --report-sha256 "$report" --promoted-by verify --apply >> "$out/history.log"

echo "Ready: http://localhost:5173 (logs and database in $out)"
wait
