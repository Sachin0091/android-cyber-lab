# Testing

| Suite | Command | Count | What it covers |
|---|---|---|---|
| Backend (pytest) | `cd backend && .venv/bin/python -m pytest -q` | 60 | auth (login, logout, revoke-all, expired/tampered/`alg:none` JWT, rate limiting, brute-force alert, roles), enrollment, registration, heartbeat validation, device isolation, permission events + dangerous-combo alert, revocation, diagnostics queue, file listings, device event allow-list, **real WebSocket flows** (ticket single-use, origin check, consent accept/deny, full offer/answer/ICE relay, signaling refused before consent and after stop, device-initiated location, duplicate sessions, cross-device isolation, viewer role, malformed/oversize frames, expiry, command over WS), TURN HMAC credentials, uploads (PNG ok; EXE/APK/HTML/SVG/type-mismatch/oversize rejected; filename sanitising; offers), all 8 simulations, mock shell, static "never executes" guarantee, overview stats |
| Dashboard (vitest) | `cd frontend && npx vitest run` | 7 | login against real endpoint, token header, WS ticket (no JWT in URL), overview stat rendering, live telemetry push, events table, simulation run + mock terminal, quality rating, byte formatting |
| Dashboard typecheck/build | `npx tsc -b --noEmit && npx vite build` | n/a | strict TypeScript, production bundle |
| Android (JUnit) | `cd android-app && ./gradlew testDebugUnitTest` | 17 | WS protocol parse/build + malformed input, backoff, server-URL validation (no cleartext in release, no paths/userinfo), random lab IDs, permission diff, diagnostics allow-list, YUV→I420 (planar + semi-planar), ApiClient vs MockWebServer (register, transparent 401→token refresh, streaming multipart) |
| Android build + lint | `./gradlew assembleDebug assembleRelease lintDebug` | n/a | both APKs, R8 release, lint errors = 0 |
| **End-to-end** | `scripts/.venv/bin/python scripts/e2e_test.py --ca caddy-local-root.crt` | 39 checks | Against the running Docker stack through Caddy HTTPS/WSS + Postgres + Redis: login, enrollment single-use, mock device registration, dashboard WSS ticket + replay, telemetry push, **screen/camera/microphone sessions with real WebRTC media decoded on the viewer side** (640×360 video, 48 kHz audio), stop notifications, device-initiated location, diagnostics round-trip, upload/download, malicious upload, simulation + shell, audit trail, revocation |
| All of the above | `./scripts/test-all.sh` | n/a | backend + frontend + Android in one go |

## Notes

- Backend tests use SQLite + fakeredis for isolation. The **same models and migrations** are verified on PostgreSQL 16 by `alembic upgrade head` on every container start and by the e2e suite.
- In `e2e_test.py`, ICE is restricted to loopback by default because both WebRTC peers run in one Python process, and the macOS application firewall (stealth mode) drops LAN UDP between them. `--lan-ice` uses real interfaces. Browser ↔ mock-device WebRTC over the normal path was verified manually in the dashboard (connected, 30 fps, RTT 1 ms, 0 loss).
- Capture flows on a real phone need a human to approve Android system dialogs by design. Use the physical-device checklist in [ANDROID.md](ANDROID.md#physical-device-test-checklist).
- Security testing with Kali: [SECURITY_TESTING_KALI.md](SECURITY_TESTING_KALI.md).
