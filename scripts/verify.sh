#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CHECK="${1:-all}"
case "$CHECK" in
  all|backend|frontend) ;;
  *) echo "Usage: $0 [all|backend|frontend]" >&2; exit 2 ;;
esac

if [[ "$CHECK" == all || "$CHECK" == backend ]]; then
  PYTHON_BIN="${PYTHON:-$ROOT_DIR/backend/venv/bin/python}"
  if [[ ! -x "$PYTHON_BIN" ]] && ! command -v "$PYTHON_BIN" >/dev/null; then
    echo "Install backend dependencies first (README.md), or set PYTHON to Python 3.11." >&2
    exit 1
  fi
  (
    cd "$ROOT_DIR/backend"
    env -u JWT_SECRET_KEY DATABASE_URL=sqlite:///:memory: "$PYTHON_BIN" -m pytest
    "$PYTHON_BIN" -m compileall -q app tests
  )
fi

if [[ "$CHECK" == all || "$CHECK" == frontend ]]; then
  (
    cd "$ROOT_DIR/frontend"
    npm test
    npm run lint
    # VERIFY_FAST=1 (set by scripts/check.sh --fast) stops at unit tests and lint.
    if [[ -z "${VERIFY_FAST:-}" ]]; then
      # This artifact is for local/CI verification. Deployment builds supply their
      # own API URL and must not fall back to localhost.
      VITE_API_URL=http://127.0.0.1:8000 npm run build
      # CI gives each group its own runner, and "others" takes whatever the first two
      # leave. Without E2E_TESTS, every test runs here.
      case "${E2E_TESTS:-all}" in
        all) npm run test:e2e ;;
        accessibility-ko) npm run test:e2e -- --grep "accessibility matrix: ko" ;;
        accessibility-en) npm run test:e2e -- --grep "accessibility matrix: en" ;;
        others) npm run test:e2e -- --grep-invert "accessibility matrix: (ko|en)" ;;
        *) echo "Unknown E2E_TESTS: $E2E_TESTS" >&2; exit 2 ;;
      esac
    fi
  )
fi

git -C "$ROOT_DIR" diff --check
