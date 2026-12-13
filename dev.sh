#!/usr/bin/env bash
# Start Postgres, backend (FastAPI) en frontend (Vite) lokaal.
set -e
ROOT="$(cd "$(dirname "$0")" && pwd)"

echo "▸ Postgres starten…"
docker compose -f "$ROOT/docker-compose.yml" up -d

echo "▸ Wachten op database…"
until docker exec klepsy-db pg_isready -U klepsy -d klepsy >/dev/null 2>&1; do sleep 1; done

cd "$ROOT/backend"
# Lokaal: demo-accounts zonder verplichte 2FA (in productie staat die altijd aan)
export KLEPSY_TWEE_FACTOR_VERPLICHT=false
if [ ! -d .venv ]; then
  echo "▸ Backend-venv aanmaken…"
  python3.12 -m venv .venv
  ./.venv/bin/pip install -q -r requirements-dev.txt
fi
echo "▸ Migraties + seed…"
PYTHONPATH=. ./.venv/bin/alembic upgrade head
PYTHONPATH=. ./.venv/bin/python -m app.seed

echo "▸ Backend starten op :8065…"
PYTHONPATH=. ./.venv/bin/uvicorn app.main:app --port 8065 --reload &
BACK=$!

cd "$ROOT/frontend"
if [ ! -d node_modules ]; then
  echo "▸ Frontend-deps installeren…"
  npm install
fi
echo "▸ Frontend starten op :5174…"
npm run dev &
FRONT=$!

trap "kill $BACK $FRONT 2>/dev/null" EXIT
echo ""
echo "✓ Klepsy draait — open http://localhost:5174  (demo: controller@klepsy.test / Welkom2026!)"
wait
