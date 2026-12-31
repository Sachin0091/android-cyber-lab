# API reference

Base path `/api/v1`. In development, interactive OpenAPI docs are at `https://<host>:8443/api/docs`; they are disabled when `APP_ENV=production`.
Auth header: `Authorization: Bearer <jwt>`. Roles: **A** admin, **N** analyst, **V** viewer, **D** device token.

## Auth & users

| Method | Path | Who | Notes |
|---|---|---|---|
| POST | `/auth/login` | public (10/min/IP) | `{username,password}` → `{access_token, expires_at, user}` |
| POST | `/auth/logout` | any token | deny-lists the token's `jti` |
| GET | `/auth/me` | A N V | |
| POST | `/auth/change-password` | A N V | revokes all of the user's tokens |
| POST | `/auth/revoke-all` | A N V | sign out everywhere |
| POST | `/auth/ws-ticket` | A N V D | single-use 60 s WebSocket ticket |
| GET/POST | `/users` | A | create `{username,password≥10,role}` |
| PATCH | `/users/{id}` | A | `{role?, is_active?, password?}` (self-demotion blocked) |

## Devices

| Method | Path | Who | Notes |
|---|---|---|---|
| POST/GET | `/enrollment-tokens` | A | `{label, max_uses 1-50, ttl_minutes 5-10080}`; raw code returned once |
| DELETE | `/enrollment-tokens/{id}` | A | revoke |
| POST | `/devices/register` | public + enrollment code (10/min/IP) | → `{device_id, device_secret, access_token}` |
| POST | `/devices/token` | device secret | 15-min device JWT; 403 if revoked |
| GET | `/devices` · `/devices/{id}` | A N V | includes `online` |
| GET | `/devices/me` | D | |
| PATCH | `/devices/{id}` | A N | `{display_name}` |
| POST | `/devices/{id}/heartbeat` | D (own id only) | battery, charging, network, storage, permissions (allow-listed keys), extra ≤ 4 KB |
| POST | `/devices/{id}/revoke` · `/authorize` | A | revoke bumps token version, stops sessions |
| DELETE | `/devices/{id}` | A | |
| GET | `/devices/{id}/telemetry` · `/locations` | A N V | |
| POST/GET | `/devices/{id}/commands` | A N / A N V | `action` ∈ get_android_version, get_battery_status, get_storage_status, get_device_model, get_network_info, check_app_status |
| POST | `/devices/{id}/commands/{cid}/result` | D | REST fallback for results |
| POST/GET | `/devices/{id}/file-listings` | D / A N V | SAF listing shared by the user (≤ 500 entries) |

## Sessions & WebRTC

| Method | Path | Who | Notes |
|---|---|---|---|
| GET | `/sessions?device_id&status&session_type` | A N V D | devices see only their own |
| POST | `/sessions` | A N (`device_id` required) · D (own) | `{session_type: screen\|camera\|microphone\|location}` → `pending` |
| GET | `/sessions/{id}` | A N V D(own) | |
| POST | `/sessions/{id}/stop` | A N · D(own) | `{reason}` |
| POST | `/sessions/stop-all` | A | emergency stop |
| GET | `/webrtc/ice-servers` | any token | STUN + time-limited TURN credentials |

## Events, alerts, audit, stats

| Method | Path | Who | Notes |
|---|---|---|---|
| GET | `/events?device_id&severity&event_type&session_id&simulated&since&limit&offset` | A N V | `{total, items}` |
| POST | `/events` | D | allow-listed `event_type`; severity assigned by server |
| GET | `/alerts?status` · POST `/alerts/{id}/ack` | A N V · A N | |
| GET | `/audit-logs?action&actor` | A | |
| GET | `/stats/overview` | A N V | counters, 24 h timeline, distributions, recent events |
| GET | `/health` | public | `{status, database, redis, version}` |
| GET | `/settings` | A N V | non-secret server configuration |

## Media

| Method | Path | Who | Notes |
|---|---|---|---|
| POST | `/media` | D | multipart `file`, `source` ∈ photo_picker\|saf, optional width/height/duration_ms |
| GET | `/media?device_id&direction&kind` | A N V | |
| GET | `/media/{id}/download` | A N | attachment, audited |
| GET | `/media/{id}/preview` | A N V | images/videos only, sandbox CSP |
| DELETE | `/media/{id}` | A N | |
| POST | `/devices/{id}/offers` | A N | offer a file to the phone |
| GET | `/devices/me/offers` · `/devices/me/offers/{id}/download` | D | |

## Simulations (synthetic only)

| Method | Path | Who |
|---|---|---|
| GET | `/simulations` · `/simulations/mitre` · `/simulations/cookies` | A N V |
| POST | `/simulations/{scenario}/run` `{device_id?}` | A N |
| POST | `/simulations/shell` `{command ≤ 200}` | A N |

Scenarios: `camera_abuse`, `microphone_abuse`, `cookie_exposure`, `file_access`, `location_disclosure`, `reverse_shell`, `c2_communication`, `permission_timeline`.

## WebSockets

`wss://<host>/ws/devices/{device_id}`: header `Authorization: Bearer <device jwt>` (or `?ticket=`).
`wss://<host>/ws/dashboard?ticket=<ticket>`: Origin must be allowed.

**Device → server:** `ping`, `heartbeat{data}`, `event{data}`, `session.start{session_type, client_ref}`, `session.accept{session_id}`, `session.deny{session_id, reason}`, `session.stop{session_id, reason}`, `webrtc.offer{session_id, sdp}`, `webrtc.ice{session_id, candidate{candidate, sdpMid, sdpMLineIndex}}`, `command.result{command_id, ok, result}`, `location{session_id, latitude, longitude, accuracy_m}`

**Server → device:** `hello{sessions}`, `session.request{session_id, session_type, requested_by, consent_deadline}`, `session.created`, `session.active`, `session.error`, `session.stop`, `webrtc.viewer_joined`, `webrtc.viewer_left`, `webrtc.answer`, `webrtc.ice`, `command{command_id, action}`, `file.offer{media}`, `device.revoked`, `pong`, `error`

**Dashboard → server:** `ping`, `webrtc.join{session_id}`, `webrtc.leave`, `webrtc.answer{session_id, sdp}`, `webrtc.ice{…}`

**Server → dashboard:** `hello`, `event.new`, `alert.new`, `session.update`, `device.status`, `device.telemetry`, `device.registered`, `command.update`, `media.new`, `location.update`, `webrtc.joined`, `webrtc.offer`, `webrtc.ice`, `webrtc.error`, `pong`, `error`

Limits: 64 KB per frame, 200 frames per 10 s, close 1008 after 20 violations.
