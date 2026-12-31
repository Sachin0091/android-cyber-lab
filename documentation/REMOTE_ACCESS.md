# Remote internet connectivity

**Goal:** the phone and the Mac/dashboard sit on different networks (e.g. phone on mobile data, Mac on campus Wi-Fi), with no router port forwarding and nothing internal exposed.

**Never expose publicly:** PostgreSQL, Redis, the Docker socket/API, the backend container port, or Caddy's `:8080` tunnel origin. The compose file already keeps the first four on internal networks and binds `:8080` to `127.0.0.1`.

Two kinds of traffic matter:

1. **Signaling and API** (HTTPS + WSS). It goes through any HTTPS reverse tunnel.
2. **WebRTC media** (UDP, DTLS-SRTP). It needs a direct path, a VPN mesh, or a **TURN** relay. HTTP tunnels do **not** carry it.

## Option A (recommended for development): Tailscale

WireGuard mesh, free for personal use, no port forwarding, real HTTPS certificates.

```bash
brew install --cask tailscale        # Mac, then sign in
# Phone: install Tailscale from Play Store, sign in to the same tailnet
tailscale serve --bg http://127.0.0.1:8080      # publishes https://<mac-name>.<tailnet>.ts.net → Caddy origin
tailscale serve status
```

In `.env`:

```
PUBLIC_BASE_URL=https://<mac-name>.<tailnet>.ts.net
CORS_ORIGINS=https://<mac-name>.<tailnet>.ts.net,https://localhost:8443
```

Then run `./scripts/start.sh` and enter `https://<mac-name>.<tailnet>.ts.net` in the app. The certificate is publicly trusted, so the **release** APK works too. Media flows directly between the tailnet IPs (100.x.y.z), so TURN is usually unnecessary.

## Option B: Cloudflare Tunnel (public URL, outbound-only)

1. In Cloudflare Zero Trust go to **Networks → Tunnels → Create tunnel (cloudflared)** and copy the token.
2. Add a public hostname `lab.example.edu` → service `http://caddy:8080`.
3. Put `CLOUDFLARE_TUNNEL_TOKEN=…` in `.env` and set `PUBLIC_BASE_URL`/`CORS_ORIGINS` to `https://lab.example.edu`.
4. Run `./scripts/start.sh tunnel`.
5. Strongly recommended: add **Cloudflare Access** (SSO/e-mail OTP) in front of the dashboard path. Leave `/api/v1/devices/*`, `/api/v1/media`, `/api/v1/events`, `/api/v1/sessions*`, `/api/v1/webrtc/*` and `/ws/devices/*` reachable for the phone.

WebSockets are supported. Media needs **TURN** (Option C), because Cloudflare Tunnel does not carry WebRTC UDP.

## Option C: TURN relay (coturn)

Run coturn on a host with a public IP, such as a small ARM64 VPS (Oracle Ampere, Hetzner CAX, AWS t4g):

```bash
# on the VPS, with this repo and a .env containing the SAME TURN_SECRET as the backend
TURN_EXTERNAL_IP=<vps-public-ip> docker compose --profile turn up -d coturn
# firewall: allow 3478/udp, 3478/tcp, 49160-49200/udp
```

On the backend `.env`:

```
TURN_URLS=turn:<vps-ip-or-name>:3478?transport=udp,turn:<vps-ip-or-name>:3478?transport=tcp
TURN_SECRET=<same random secret>
TURN_TTL_SECONDS=3600
```

The backend never hands out a static TURN password. `GET /api/v1/webrtc/ice-servers` returns `username = "<expiry>:<principal>"` and `credential = base64(HMAC-SHA1(secret, username))` (coturn `use-auth-secret`). Credentials expire after `TURN_TTL_SECONDS`. coturn is configured with `denied-peer-ip` for loopback, link-local and Docker ranges, which stops the relay being used to reach internal hosts. The dashboard's quality bar shows `path: TURN relay` when media is relayed.

## Option D: production deployment on a VPS

```
APP_ENV=production                 # disables /api/docs, enforces strong secrets at startup
SITE_ADDRESS=lab.example.edu
CADDY_TLS=security-team@example.edu   # ACME / Let's Encrypt
HTTPS_PORT=443
PUBLIC_BASE_URL=https://lab.example.edu
CORS_ORIGINS=https://lab.example.edu
TURN_URLS=turn:lab.example.edu:3478?transport=udp,turn:lab.example.edu:3478?transport=tcp
TURN_EXTERNAL_IP=<public ip>
```

```bash
docker compose --profile turn up -d --build
```

Hardening checklist:

- [ ] Firewall: inbound only 443/tcp, 3478/udp+tcp and 49160–49200/udp. SSH only from your IP or over Tailscale.
- [ ] `ADMIN_PASSWORD` ≥ 16 chars. Create named analyst accounts and stop using the bootstrap admin.
- [ ] Back up the `pgdata` and `media` volumes (`docker run --rm -v android-cyber-lab_pgdata:/v -v $PWD:/b alpine tar czf /b/pg.tgz /v`).
- [ ] Ship logs (Caddy and backend log JSON to stdout) to your SIEM.
- [ ] Sign the release APK with your own key ([ANDROID.md](ANDROID.md)).
- [ ] Review `SESSION_MAX_MINUTES` and the rate limits for the class size.

## Development vs production summary

| | Development | Production |
|---|---|---|
| TLS | Caddy local CA (debug APK trusts user CA) or Tailscale cert | Let's Encrypt via Caddy, or Cloudflare |
| Reachability | LAN, or Tailscale (no port forwarding) | Public 443 (VPS) or Cloudflare Tunnel |
| TURN | usually not needed (LAN/tailnet) | coturn profile on the VPS |
| API docs | `/api/docs` enabled | disabled |
| Secrets | `scripts/setup.sh` | secret manager / `.env` with 600 perms; strong values enforced on startup |
