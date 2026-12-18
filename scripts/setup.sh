#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/runtime.sh"
cd "$PROJECT_ROOT"
if ! command -v node >/dev/null 2>&1 || [[ ${#PACKAGE_MANAGER[@]} == 0 ]]; then
  echo "Install Node.js 22+ and npm, then run this script again." >&2
  exit 1
fi
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
cd frontend
if [[ "${PACKAGE_MANAGER[0]}" == npm && -f package-lock.json ]]; then
  npm ci
else
  "${PACKAGE_MANAGER[@]}" install
fi
"${PACKAGE_MANAGER[@]}" run build
echo "TraceCI is ready. Start it with ./scripts/start.sh"
