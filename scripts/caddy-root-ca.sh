#!/usr/bin/env bash
# Export Caddy's local development root CA so the Mac and the Android phone can trust https://<LAN-IP>:8443
set -euo pipefail
cd "$(dirname "$0")/.."
if docker compose version >/dev/null 2>&1; then COMPOSE="docker compose"; else COMPOSE="docker-compose"; fi
$COMPOSE cp caddy:/data/caddy/pki/authorities/local/root.crt ./caddy-local-root.crt
echo "Saved caddy-local-root.crt"
echo "macOS : sudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain caddy-local-root.crt"
echo "Android: copy to phone -> Settings > Security > Encryption & credentials > Install a certificate > CA certificate"
echo "         (debug builds of the app trust user-installed CAs; release builds do not)"
