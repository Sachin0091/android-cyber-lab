#!/usr/bin/env bash
# Run every automated test suite that works without a physical phone.
set -euo pipefail
cd "$(dirname "$0")/.."
echo "== Backend (pytest) =="
( cd backend && { [[ -d .venv ]] || python3.12 -m venv .venv; } && .venv/bin/pip install -q -r requirements-dev.txt && .venv/bin/python -m pytest -q )
echo "== Frontend (vitest + typecheck + build) =="
( cd frontend && npm ci --no-audit --no-fund --silent && npx tsc -b --noEmit && npx vitest run && npx vite build >/dev/null )
echo "== Android (unit tests + debug APK) =="
( cd android-app && ./gradlew --no-daemon testDebugUnitTest assembleDebug )
echo "ALL SUITES PASSED"
