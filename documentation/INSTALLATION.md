# Installation guide: MacBook Pro M2 (Apple Silicon)

Every image and dependency here is ARM64-native. Nothing runs under Rosetta.

## 1. Prerequisites

| Tool | Check | Notes |
|---|---|---|
| Docker Desktop **or** Colima | `docker info` | Colima: `colima start --arch aarch64 --cpu 4 --memory 6` |
| Docker Compose v2 | `docker compose version` | Homebrew users without Docker Desktop: `brew install docker-compose`. The scripts also accept the standalone `docker-compose`. |
| Python 3.12 | `python3.12 --version` | Backend tests + mock device (`brew install python@3.12`) |
| Node.js ≥ 20 | `node -v` | Dashboard development/tests |
| JDK 17 | `/usr/libexec/java_home -v 17` | Android build (`brew install openjdk@17`) or Android Studio's bundled JBR |
| Android SDK 35 | Android Studio → SDK Manager | or `sdkmanager "platforms;android-35" "build-tools;35.0.0" "platform-tools"` |
| adb | `adb version` | Installs the APK on the phone |

## 2. Configure

```bash
cd android-cyber-lab
./scripts/setup.sh
```

This creates `.env` (mode 600) with random values for `SECRET_KEY`, `POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `TURN_SECRET` and `ADMIN_PASSWORD`. It also fills `SITE_ADDRESS`, `CORS_ORIGINS` and `PUBLIC_BASE_URL` with your Mac's current LAN IP (`ipconfig getifaddr en0`). If that IP changes, edit those three lines, then run `./scripts/start.sh` again.

## 3. Start the stack

```bash
./scripts/start.sh            # = docker compose up -d --build, then waits for /api/v1/health
```

| Service | Exposure |
|---|---|
| caddy | `0.0.0.0:8443` (HTTPS/WSS, dashboard + API) and `127.0.0.1:8080` (plain-HTTP tunnel origin, loopback only) |
| backend | internal only (`edge` + `data` networks) |
| frontend | internal only |
| postgres, redis | internal `data` network (`internal: true`), **no published ports** |

On start, the backend applies Alembic migrations and creates the bootstrap admin from `ADMIN_USERNAME`/`ADMIN_PASSWORD`.

Useful commands:

```bash
docker compose ps
docker compose logs -f backend        # JSON structured logs
./scripts/stop.sh                     # stop (data kept)
./scripts/stop.sh -v                  # stop AND delete all volumes (destroys data)
```

## 4. Trust the local HTTPS certificate

Caddy's `tls internal` creates a private CA. Export it:

```bash
./scripts/caddy-root-ca.sh            # writes ./caddy-local-root.crt
```

- **Mac browser (optional):** `sudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain caddy-local-root.crt`. Alternatively, accept the browser warning once.
- **Android phone (debug APK):** copy `caddy-local-root.crt` to the phone, then go to *Settings → Security & privacy → More security settings → Encryption & credentials → Install a certificate → CA certificate*. Menu names vary by vendor. Debug builds trust user-installed CAs. Release builds trust only system CAs (see [REMOTE_ACCESS.md](REMOTE_ACCESS.md) for public certificates).

## 5. First login and enrolling a phone

1. Open `https://localhost:8443`, or `https://<LAN-IP>:8443` from another computer, and sign in as `admin`.
2. Go to **Settings → Device authorization → Create code**. The code (e.g. `ENR-7KQ2M9XW4PLD`) is shown only once. It is single-use by default and expires after 60 minutes.
3. Install the app:
   ```bash
   adb devices                                         # phone with USB debugging enabled
   adb install -r android-app/app/build/outputs/apk/debug/app-debug.apk
   ```
4. Open **Android Security Lab** on the phone. Enter `https://<LAN-IP>:8443` and the code, then tap **Enroll this phone**.
5. The phone appears under **Devices** with a green "Online" dot. Telemetry arrives every 20 s.

The phone and Mac must be on the same Wi-Fi for this setup. For different networks, see [REMOTE_ACCESS.md](REMOTE_ACCESS.md).

## 6. Try it without a phone (mock device)

```bash
python3.12 -m venv scripts/.venv && scripts/.venv/bin/pip install aiortc websockets httpx numpy
scripts/.venv/bin/python scripts/mock_device.py --server https://localhost:8443 --ca caddy-local-root.crt --enroll ENR-XXXXXXXXXXXX
```

The mock asks `Allow? [y/N]` in the terminal whenever the dashboard requests a session, just like the phone's consent dialog. It streams a colour-bar test pattern (screen/camera), a 440 Hz tone (microphone) and a synthetic GPS track. Add `--start location` to simulate the phone user starting a session from the app.

## 7. Building the APK yourself

```bash
cd android-app
export JAVA_HOME=$(/usr/libexec/java_home -v 17)
echo "sdk.dir=$HOME/Library/Android/sdk" > local.properties   # or your SDK path
./gradlew testDebugUnitTest assembleDebug                      # app/build/outputs/apk/debug/app-debug.apk
./gradlew assembleRelease                                      # see ANDROID.md for release signing
./gradlew assembleDebug -PlabServerUrl=https://192.168.1.20:8443   # pre-fill the server URL
```

Or open `android-app/` in Android Studio and press **Run**.

## 8. Developing the dashboard with hot reload

The backend is not published on the host, so either run it locally (below) or point Vite at a backend you start yourself:

```bash
# terminal 1 - backend against local Postgres/Redis (or SQLite for quick hacking)
cd backend && python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
DATABASE_URL=sqlite+aiosqlite:///./dev.db AUTO_CREATE_SCHEMA=true REDIS_URL=redis://localhost:6379/0 \
  ADMIN_PASSWORD='DevPassw0rd!!' .venv/bin/uvicorn app.main:app --reload
# terminal 2
cd frontend && npm install && npm run dev        # http://localhost:5173 (proxies /api and /ws to :8000)
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| `docker: unknown command: docker compose` | `brew install docker-compose`, or use Docker Desktop. The scripts fall back to `docker-compose`. |
| Phone: "Trust anchor for certification path not found" | Install `caddy-local-root.crt` on the phone and use the **debug** APK, or use Tailscale/Cloudflare (publicly trusted certs). |
| Phone can't reach the Mac | Same Wi-Fi? Some campus/guest Wi-Fi blocks client-to-client traffic. Use Tailscale. The macOS firewall must allow incoming connections for Docker/Colima. |
| Dashboard shows "Realtime: closed" | The origin must be listed in `CORS_ORIGINS`. Check `docker compose logs caddy backend`. |
| Video stays "checking"/"reconnecting" | NAT between phone and browser blocks P2P. Configure TURN ([REMOTE_ACCESS.md](REMOTE_ACCESS.md)). |
| `429 Rate limit exceeded` | Expected after repeated failures. Wait 60 s or raise the `RATE_LIMIT_*` values in `.env`. |
