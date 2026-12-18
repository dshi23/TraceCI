#!/usr/bin/env bash
# Shared runtime discovery; prefer the developer's configured toolchain.
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if ! command -v node >/dev/null 2>&1; then
  for candidate in "$HOME"/.local/share/deepseek-harness/node-*/bin "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin"; do
    if [[ -x "$candidate/node" ]]; then
      export PATH="$candidate:$PATH"
      break
    fi
  done
fi
if command -v npm >/dev/null 2>&1; then
  PACKAGE_MANAGER=(npm)
elif command -v pnpm >/dev/null 2>&1; then
  PACKAGE_MANAGER=(pnpm)
elif [[ -x "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/bin/fallback/pnpm" ]]; then
  PACKAGE_MANAGER=("$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/bin/fallback/pnpm")
else
  PACKAGE_MANAGER=()
fi
