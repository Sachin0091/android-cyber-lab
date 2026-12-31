# Project status: 2026-11-28

## Completed

| # | Deliverable | State | Verified by |
|---|---|---|---|
| 1 | Android source (Kotlin/Compose, CameraX, MediaProjection, Photo Picker, SAF, typed FGS, WebRTC) | done | compiles, 17 unit tests, lint 0 errors |
| 2 | Buildable APK | done | `dist/AndroidSecurityLab-1.0.0-{debug,release}.apk` + `SHA256SUMS`; manifest inspected with aapt2 |
| 3 | FastAPI backend (all required endpoints + extras) | done | 60 pytest |
| 4 | React SOC dashboard (10 pages + login) | done | 7 vitest, strict typecheck, prod build, every page smoke-tested in a browser |
| 5 | Docker deployment (Caddy, backend, frontend, Postgres, Redis; coturn + cloudflared profiles) | done | stack healthy on Colima arm64; DB/Redis not published |
| 6 | PostgreSQL + Alembic migration | done | `alembic upgrade head` on PG16 |
| 7 | Redis (rate limits, WS tickets, presence, pub/sub, alert de-dup, JWT deny-list) | done | tests + e2e |
| 8 | WebSocket telemetry + events | done | tests + e2e + browser |
| 9 | WebRTC signaling + media | done | e2e decodes video/audio frames; browser viewer showed live stream with stats |
| 10 | Secure remote connectivity (Tailscale / Cloudflare Tunnel / TURN / VPS) | documented + configured | TURN credential HMAC unit-tested; tunnel/TURN profiles not exercised (need accounts/VPS) |
| 11 | Attack simulation module (8 scenarios, synthetic cookies, mock shell, C2 viz, permission timeline) | done | tests + browser |
| 12 | Security testing documentation (Kali) | done | n/a |
| 13 | Installation guide | done | n/a |
| 14 | University demonstration guide | done | n/a |

## Latest test results

- Backend: **60 passed**
- Dashboard: **7 passed**, `tsc` clean, `vite build` OK
- Android: **17 passed**, `assembleDebug` + `assembleRelease` OK, lint errors **0**
- End-to-end against the running stack: **39/39 checks passed**
- Manual browser verification: login, overview, devices, device info, live monitoring, screen-sharing WebRTC (30 fps, RTT 1 ms, 0 loss), stop, simulations, mock terminal, events, settings

## Bugs found & fixed during verification

1. Mock-terminal crash in newer Chromium. `scrollIntoView()` now returns a Promise, which became an effect "cleanup". Fixed, and a regression test now mimics this.
2. Stale dashboard after redeploy. `index.html` was cacheable. Now `Cache-Control: no-cache` (hashed assets stay immutable).
3. Duplicate `[SIMULATION]` prefix in alert titles. Fixed.
4. `LabSessionService` could restart itself during teardown. Guarded with `isRunning`.

## Not yet verified (needs hardware or accounts)

- **Physical Android phone.** Run the 17-step checklist in `documentation/ANDROID.md`. Record the model and Android version here.
- Emulator run (no system image installed on this Mac).
- Cloudflare Tunnel / Tailscale / public TURN (need your accounts or a VPS).
- HawkScan DAST. The `hawk` CLI is not installed and no `HAWK_API_KEY` is configured.

## Known limitations

- The app keeps its WebSocket only while the process is alive (foreground or during a session FGS). Session requests sent while the app is closed wait until it's opened. There is deliberately no background persistence.
- WebRTC media across different NATs requires a TURN server you deploy.
- Release APK is signed with the debug key unless `LAB_KEYSTORE` is set.
- The APK includes WebRTC for 4 ABIs (~45–55 MB). Add `abiFilters` for arm64-only.
