#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/runtime.sh"
cd "$PROJECT_ROOT"
.venv/bin/python -m pytest backend/tests -q
cd frontend
"${PACKAGE_MANAGER[@]}" run build
