# Architecture

## Components

| Component | Tech | Responsibilities |
|---|---|---|
| **Android app** `com.cyberlab.android` | Kotlin, Compose, CameraX, MediaProjection, Photo Picker, SAF, typed FGS, `io.getstream:stream-webrtc-android` | Enrollment, heartbeat/telemetry, permission monitor, consent dialog, capture in a foreground service, WebRTC publisher, user-initiated uploads, fixed diagnostics |
| **Backend** `backend/app` | FastAPI, SQLAlchemy 2 async, asyncpg, Alembic, Redis, PyJWT, argon2 | Auth, device registry, sessions state machine, signaling relay, event pipeline + alert rules, media storage, simulations, audit |
| **Dashboard** `frontend/src` | React 19, TS, Vite, Tailwind 4, Recharts, Lucide | SOC views, realtime WS client, WebRTC viewer with stats, simulation center |
| **Edge** `docker/caddy/Caddyfile` | Caddy 2 | TLS (local CA or ACME), security headers/CSP, reverse proxy for `/api` and `/ws`, body-size guard |
| **Data** | PostgreSQL 16, Redis 7 | Persistence; Redis for rate limits, single-use WS tickets, presence TTLs, alert de-duplication, pub/sub fan-out, JWT deny-list |
| **TURN** (profile `turn`) | coturn 4.6 | Relays media when P2P is blocked; short-lived HMAC credentials |

## Backend layout

```
backend/app
├── main.py                 app factory, middleware (request-id, global rate limit, security headers, JSON logs), lifespan, maintenance loop
├── core/                   config (env only), security (argon2, JWT), database, redis, ratelimit, logging
├── models/entities.py      users, enrollment_tokens, devices, events, alerts, sessions, commands, media_items,
│                           file_listings, location_points, telemetry_samples, audit_logs
├── schemas/api.py          pydantic validation for every request (device input is size-capped & allow-listed)
├── services/               events (+alert rules), devices (telemetry, permission diff), sessions (state machine),
│                           media (sniffing, storage), turn (ICE creds), simulations (synthetic), audit
├── api/routes/             auth, devices, sessions, events, media, simulations, system
└── websocket/              manager (registry + Redis pub/sub), protocol (typed messages), routes (/ws/devices, /ws/dashboard)
```

## Authentication model

| Principal | Credential | Token | Revocation |
|---|---|---|---|
| Operator (admin/analyst/viewer) | username + argon2id password | HS256 JWT, 30 min, claims `sub, typ=user, ver, jti, role` | `POST /auth/logout` (jti deny-list in Redis), `revoke-all`/password change/disable (bumps `token_version`) |
| Device | `device_id` + 256-bit secret (argon2-hashed at rest, Keystore-encrypted on phone) issued once at enrollment | HS256 JWT, 15 min, `typ=device` | admin **Revoke** bumps `token_version` and pushes `device.revoked` |
| Enrollment | one-time code `ENR-…` (SHA-256 stored), TTL + max uses | n/a | admin revoke |
| Browser WebSocket | single-use 60 s **ticket** from `POST /auth/ws-ticket` (Redis `GETDEL`) | n/a | consumed on first use |

The JWT algorithm is pinned (no `none`, no alg switching). Issuer and required claims are enforced. Device tokens cannot call operator APIs and vice versa. A device can only touch its own resources (`/devices/{id}` must equal the token subject; sessions are filtered by owner).

## Consent-gated session state machine

```
dashboard POST /sessions ──► pending ──(phone user taps Allow, OS permission/MediaProjection OK,
                                │        FGS started, capture running → session.accept)──► active
                                ├─(Deny / OS dialog cancelled / capture failed)──► denied
                                └─(no answer in SESSION_CONSENT_SECONDS)──► expired
active ──(Stop on phone | notification Stop | dashboard Stop | emergency stop-all | revoke)──► stopped
active ──(SESSION_MAX_MINUTES elapsed)──► expired          (maintenance loop, every 10 s)
```

A dashboard can only **request**. The server refuses all signaling for a session that is not `active`. The phone sends `session.accept` only **after** its foreground service is running and showing a notification. Phone-initiated sessions (`session.start`) go through the same Android permission/MediaProjection flow before `accept`.

## WebRTC signaling (over the authenticated WebSockets)

```
Dashboard                         Backend                                Phone
   │ webrtc.join {sid} ─────────────►│ session active? role≥analyst?         │
   │◄──────────── webrtc.joined      │ viewer:{sid}=conn (Redis) ───────────►│ webrtc.viewer_joined
   │                                 │                                       │ fetch /webrtc/ice-servers
   │                                 │◄──────────────── webrtc.offer {sdp}   │ createOffer (send-only track)
   │◄──────── webrtc.offer           │ relay only to the joined viewer       │
   │ webrtc.answer ─────────────────►│ sender must be the viewer ───────────►│ setRemoteDescription
   │◄──── webrtc.ice (trickle) ─────►│◄─────────────────── webrtc.ice ──────►│
   │═══════════════ DTLS-SRTP media: P2P host/srflx, or TURN relay ═════════│
```

Recovery: on ICE `failed`/`disconnected` the viewer re-sends `webrtc.join`, and the phone builds a fresh peer connection and offer. Stopping a session clears the viewer slot and disposes the peers. Video frames never travel over the WebSocket.

## WebSocket message validation

- Frames over 64 KB are rejected. Each connection is limited to 200 messages per 10 s. After 20 violations the socket closes with 1008 and a `ws.protocol_violation` alert is raised.
- Every message is a pydantic discriminated union with `extra="forbid"`. Unknown types are rejected.
- Devices may submit only allow-listed event types. **Severity is always assigned by the server.**

## Event & alert pipeline

`record_event()` → classify severity (`SEVERITY_MAP`, sensitive-permission upgrade) → persist → push `event.new` → rules:

| Rule | Trigger | Severity |
|---|---|---|
| `brute_force_login` | ≥5 failed logins in 5 min | high |
| `device_auth_failure` | wrong device secret | medium |
| `upload_rejected` | upload failed type/size policy | medium |
| `ws_protocol_violation` | repeated invalid WS frames | medium |
| `high_severity_event` | any event ≥ high (incl. `permissions.dangerous_combination`, revoked-device access, simulations) | as event |

Alerts are de-duplicated with Redis `SET NX EX`. Simulated alerts are flagged and prefixed `[SIMULATION]`.

## Upload policy

Uploads are streamed in 1 MB chunks with a hard size cap. The type is detected from magic bytes; the client MIME type is not trusted, and a declared/actual family mismatch is rejected. Allowed: JPEG, PNG, GIF, WebP, HEIC, MP4/MOV/3GP/WebM, PDF, plain text. HTML, SVG, scripts, APK/ZIP and executables are rejected. Files are stored under random 128-bit names with mode 0600 outside any web root. Downloads use `Content-Disposition: attachment`, `nosniff` and `CSP: sandbox`.

## Data model (Alembic revision `0001`)

`users`, `enrollment_tokens`, `devices`, `events`, `alerts`, `sessions`, `commands`, `media_items`, `file_listings`, `location_points`, `telemetry_samples` (trimmed to 2000/device), `audit_logs` (append-only).

## Scaling note

All WS fan-out goes through `ConnectionManager.publish()`. With `REDIS_PUBSUB=true`, messages go through Redis channels `lab:*`, so several backend replicas behind Caddy deliver correctly. Viewer slots and presence live in Redis.
