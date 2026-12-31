#!/usr/bin/env bash
# Start the full stack (add "turn" and/or "tunnel" as arguments to enable those profiles).
set -euo pipefail
cd "$(dirname "$0")/.."
if docker compose version >/dev/null 2>&1; then COMPOSE="docker compose"; else COMPOSE="docker-compose"; fi
[[ -f .env ]] || ./scripts/setup.sh
profiles=()
for p in "$@"; do profiles+=(--profile "$p"); done
$COMPOSE ${profiles[@]+"${profiles[@]}"} up -d --build
echo "Waiting for backend health..."
for i in $(seq 1 60); do
  if curl -skf https://localhost:${HTTPS_PORT:-8443}/api/v1/health >/dev/null; then break; fi
  sleep 2
done
curl -sk https://localhost:${HTTPS_PORT:-8443}/api/v1/health; echo
$COMPOSE ps
echo "Dashboard: https://localhost:${HTTPS_PORT:-8443}"
