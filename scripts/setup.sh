#!/usr/bin/env bash
# Generate a .env with strong random secrets for local development on macOS.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ -f .env && "${1:-}" != "--force" ]]; then
  echo ".env already exists (use --force to regenerate)"; exit 0
fi

rand() { openssl rand -base64 48 | tr -dc 'A-Za-z0-9' | head -c "${1:-48}"; }
LAN_IP="$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || echo 127.0.0.1)"
ADMIN_PW="$(rand 20)"

sed -e "s|^SECRET_KEY=.*|SECRET_KEY=$(rand 64)|" \
    -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(rand 32)|" \
    -e "s|^REDIS_PASSWORD=.*|REDIS_PASSWORD=$(rand 32)|" \
    -e "s|^ADMIN_PASSWORD=.*|ADMIN_PASSWORD=${ADMIN_PW}|" \
    -e "s|^TURN_SECRET=.*|TURN_SECRET=$(rand 40)|" \
    -e "s|^SITE_ADDRESS=.*|SITE_ADDRESS=https://localhost:8443, https://${LAN_IP}:8443|" \
    -e "s|^CORS_ORIGINS=.*|CORS_ORIGINS=https://localhost:8443,https://${LAN_IP}:8443,http://localhost:5173|" \
    -e "s|^PUBLIC_BASE_URL=.*|PUBLIC_BASE_URL=https://${LAN_IP}:8443|" \
    .env.example > .env
chmod 600 .env

echo "Created .env (mode 600)"
echo "  LAN address : https://${LAN_IP}:8443"
echo "  Admin user  : admin"
echo "  Admin pass  : ${ADMIN_PW}   <- store this in your password manager"
