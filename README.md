# Android Security Lab

A university **Android cybersecurity monitoring & C2-simulation laboratory**. It teaches how Android malware abuses permissions, how command-and-control (C2) channels look on the wire, and how defenders detect them. It does this with a **consent-based** Android app, a FastAPI backend and a React SOC dashboard.

> **Ethics by design.** Screen, camera, microphone and location are shared only after the phone user approves **each session** on the phone. Screen capture also needs Android's own MediaProjection dialog. A visible notification with a Stop button stays up for the whole session. Media and files are shared only when the user picks them (Photo Picker / Storage Access Framework). The app cannot run shell commands. It has no boot persistence and never hides itself. The "attack" content (cookie theft, reverse shell, C2 beaconing) is **synthetic**.

```
 Android phone (Kotlin/Compose)            Mac (Docker Compose, arm64)                       Browser
┌──────────────────────────────┐  HTTPS   ┌──────────── Caddy :8443 (TLS) ─────────────┐     ┌─────────────────┐
│ Registration / heartbeat     │─────────▶│  /api/* /ws/*  ─▶ FastAPI ─┬─ PostgreSQL 16 │◀────│ React SOC        │
│ Permission monitor           │   WSS    │                            └─ Redis 7       │ WSS │ dashboard (Vite) │
│ Consent dialog + FGS notif.  │◀────────▶│  /             ─▶ frontend (static)        │     │ WebRTC viewer    │
│ CameraX / MediaProjection /  │          └────────────────────────────────────────────┘     └────────▲────────┘
│ Mic / Location → WebRTC      │════════════════ DTLS-SRTP media (P2P, or via coturn TURN) ═════════════╝
└──────────────────────────────┘
```

## What's inside

| Path | Contents |
|---|---|
| [`backend/`](backend) | FastAPI · SQLAlchemy 2 (async) · Alembic · Redis (rate limits, WS tickets, presence, pub/sub) · JWT · WebSockets · WebRTC signaling · 60 pytest tests |
| [`frontend/`](frontend) | React 19 · TypeScript · Vite · Tailwind 4 · Recharts · Lucide. Ten SOC pages, WebRTC player, attack simulation center, 7 vitest tests |
| [`android-app/`](android-app) | Kotlin · Jetpack Compose · CameraX · MediaProjection · Photo Picker · SAF · typed foreground services · WebRTC. 17 JUnit tests |
| [`docker/`](docker), [`docker-compose.yml`](docker-compose.yml) | Caddy (HTTPS/WSS edge), backend, frontend, PostgreSQL, Redis, optional coturn + Cloudflare Tunnel |
| [`scripts/`](scripts) | `setup.sh`, `start.sh`, `stop.sh`, `test-all.sh`, `caddy-root-ca.sh`, **`mock_device.py`** (protocol-exact phone simulator with WebRTC), **`e2e_test.py`** (39-check end-to-end test) |
| [`documentation/`](documentation) | Installation, architecture, Android, remote access, Kali testing guide, MITRE mapping, university demo guide, API, testing |

## Quick start (MacBook Pro M2)

```bash
cd android-cyber-lab
./scripts/setup.sh          # writes .env with random secrets and prints the admin password
./scripts/start.sh          # builds + starts the stack, waits for health
./scripts/caddy-root-ca.sh  # exports the local HTTPS root CA (for the phone + mock device)
```

Open **https://localhost:8443** and sign in as `admin` with the password from `.env`. Under **Settings → Device authorization**, create an enrollment code. Install the APK on the phone:

```bash
adb install -r android-app/app/build/outputs/apk/debug/app-debug.apk   # build it first, see documentation/ANDROID.md
```

In the app, enter `https://<your-Mac-LAN-IP>:8443` and the enrollment code. See [documentation/INSTALLATION.md](documentation/INSTALLATION.md) for the full guide, including trusting the CA on the phone.

No phone yet? Run the mock device. It speaks the real protocol and streams a synthetic WebRTC test pattern:

```bash
scripts/.venv/bin/python scripts/mock_device.py --server https://localhost:8443 --ca caddy-local-root.crt --enroll ENR-XXXXXXXXXXXX
```

## Tests

```bash
./scripts/test-all.sh                                                         # backend + frontend + Android unit tests + APK build
scripts/.venv/bin/python scripts/e2e_test.py --ca caddy-local-root.crt       # 39 end-to-end checks against the running stack
```

Latest results are in [PROJECT_STATUS.md](PROJECT_STATUS.md).

## Documentation

- [Installation & first run](documentation/INSTALLATION.md)
- [Architecture, protocols & security controls](documentation/ARCHITECTURE.md)
- [Android app: build, install, compatibility, signing](documentation/ANDROID.md)
- [Remote internet access, HTTPS & TURN](documentation/REMOTE_ACCESS.md)
- [Kali Linux security testing guide](documentation/SECURITY_TESTING_KALI.md)
- [MITRE ATT&CK for Mobile mapping](documentation/MITRE_ATTACK_MAPPING.md)
- [University demonstration guide](documentation/DEMO_GUIDE.md)
- [REST & WebSocket API reference](documentation/API.md)
- [Testing strategy & physical-device test plan](documentation/TESTING.md)

**Use only on devices you own or are authorised to test, with the informed consent of the person holding the phone.**
