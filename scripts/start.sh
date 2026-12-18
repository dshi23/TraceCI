#!/usr/bin/env bash
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_ROOT"
if [[ ! -x .venv/bin/python || ! -f frontend/dist/index.html ]]; then
  echo "Run ./scripts/setup.sh first." >&2
  exit 1
fi
echo "TraceCI dashboard: http://127.0.0.1:${PORT:-8000}"
echo "API documentation: http://127.0.0.1:${PORT:-8000}/docs"
ENV_ARGS=()
if [[ -f .env ]]; then ENV_ARGS=(--env-file .env); fi
exec .venv/bin/python -m uvicorn app.main:app --no-access-log --app-dir backend --host 127.0.0.1 --port "${PORT:-8000}" "${ENV_ARGS[@]}"
