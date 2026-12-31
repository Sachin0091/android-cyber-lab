# Android app: Android Security Lab (`com.cyberlab.android`)

## Modules (package `com.cyberlab.android`)

| Package | Purpose |
|---|---|
| `Lab.kt` | Process-wide orchestrator: enrollment, WSS connection, heartbeat loop (20 s on WS / 30 s REST fallback), inbound protocol handling, consent queue |
| `core/` | Wire models, `Protocol` (typed parse/build of WS messages), `Backoff`, `ServerUrl` validation, random `LabIdentity` (never hardware IDs) |
| `data/SecureStore` | AES-256-GCM values with a non-exportable Android Keystore key (device secret, server URL) |
| `net/ApiClient` | OkHttp REST client. A 401 triggers a transparent token refresh via the device secret. Multipart uploads are streamed from `ContentResolver`. |
| `net/LabSocket` | Authenticated WSS (`Authorization: Bearer`) with exponential backoff and jitter. Reconnects on network change. |
| `device/` | `DeviceInfoCollector` (non-sensitive metadata), `PermissionMonitor`, `Diagnostics` (6 fixed read-only actions) |
| `session/SessionController` | Consent → service start → `session.accept`. Per-session WebRTC peer, trickle ICE, stop/teardown. |
| `session/LabSessionService` | `LifecycleService` with `foregroundServiceType="camera\|microphone\|mediaProjection\|location"`. Calls `startForeground` **before** any capture. Persistent notification with Stop actions. `START_NOT_STICKY`. |
| `rtc/` | `WebRtcEngine` (factory, EGL, screen/camera/mic tracks, offers), `CameraXCapturer` (CameraX `ImageAnalysis` → WebRTC `VideoFrame`), `I420` (YUV_420_888 → I420) |
| `media/MediaRepository` | Photo Picker selection + metadata, SAF folder listing, user-triggered uploads, saving files offered by the lab |
| `ui/` | Compose screens: Setup, Home, Sessions, Media, Files, Permissions, and the global **ConsentDialog** with countdown |

## Permissions and why

| Permission | Used for | When requested |
|---|---|---|
| `CAMERA` | Camera demo | When the camera session is approved/started |
| `RECORD_AUDIO` (+`MODIFY_AUDIO_SETTINGS`) | Microphone demo | When the mic session is approved/started |
| `ACCESS_FINE/COARSE_LOCATION` | Location demo (foreground only) | When the location session is approved/started (approximate is accepted) |
| `POST_NOTIFICATIONS` | Consent prompts + session notifications | First launch (Android 13+) |
| `FOREGROUND_SERVICE_*` | Typed FGS required by Android 14+ | Install-time |
| *(MediaProjection)* | Screen sharing | Android's system dialog, **every session** |

Deliberately **absent**: `READ_MEDIA_*`, `MANAGE_EXTERNAL_STORAGE`, `ACCESS_BACKGROUND_LOCATION`, `RECEIVE_BOOT_COMPLETED`, `SYSTEM_ALERT_WINDOW`, `QUERY_ALL_PACKAGES`, accessibility, device admin, SMS/contacts/call log. `allowBackup=false` and data-extraction rules exclude all app data.

## Android version compatibility (minSdk 26 → targetSdk 35)

| Feature | 8.0–9 (26–28) | 10 (29) | 11–12 (30–32) | 13 (33) | 14+ (34–35) |
|---|---|---|---|---|---|
| Enrollment, telemetry, WSS | ✓ | ✓ | ✓ | ✓ | ✓ |
| Screen sharing (MediaProjection) | ✓ | ✓ (FGS type mediaProjection) | ✓ | ✓ | ✓ consent per session enforced by OS |
| Camera / mic via FGS | ✓ | ✓ | ✓ while-in-use enforced | ✓ | ✓ typed FGS permissions |
| Photo Picker | ✓ via Google Play backport (falls back to document picker) | ✓ | ✓ | ✓ native | ✓ |
| Notification permission | n/a (enabled state reported) | n/a | n/a | runtime | runtime |
| Fused location provider | GPS/Network fallback | ← | ← (31+ fused) | ✓ | ✓ |

## Build

```bash
cd android-app
export JAVA_HOME=$(/usr/libexec/java_home -v 17)
./gradlew testDebugUnitTest      # 17 JVM unit tests
./gradlew assembleDebug          # app-debug.apk  (applicationId com.cyberlab.android.debug, trusts user CAs)
./gradlew assembleRelease        # app-release.apk (R8 minified, system CAs only, cleartext forbidden)
./gradlew lintDebug
```

Toolchain: AGP 8.7.3 · Gradle 8.11.1 · Kotlin 2.0.21 · Compose BOM 2024.12.01 · CameraX 1.4.1 · compileSdk/targetSdk 35 · JDK 17.

### Release signing

```bash
keytool -genkeypair -v -keystore ~/keys/cyberlab-release.jks -alias cyberlab -keyalg RSA -keysize 4096 -validity 3650
export LAB_KEYSTORE=~/keys/cyberlab-release.jks LAB_KEY_ALIAS=cyberlab
export LAB_KEYSTORE_PASSWORD='…' LAB_KEY_PASSWORD='…'     # or read them from your password manager CLI
./gradlew assembleRelease
```

Without `LAB_KEYSTORE`, the release APK is signed with the debug key and Gradle prints a warning. That is fine for a classroom, not for distribution.

### APK size

The APK bundles WebRTC native libraries for 4 ABIs (~45–55 MB). For a smaller arm64-only build, add `ndk { abiFilters += "arm64-v8a" }` to `defaultConfig`.

## Install & connect

```bash
adb install -r app/build/outputs/apk/debug/app-debug.apk
adb logcat -s Lab LabSocket SessionController LabSessionService WebRtcEngine CameraXCapturer
```

1. **HTTPS trust.** On the same LAN with Caddy's local CA, install `caddy-local-root.crt` as a user CA and use the **debug** APK. With Tailscale Serve or Cloudflare Tunnel, the certificate is publicly trusted and both APKs work.
2. **Enroll.** Enter the server URL and the enrollment code from the dashboard.
3. **Emulator.** `http://10.0.2.2:8080` (Caddy's loopback tunnel origin) is allowed **only** in the debug build.

## Physical-device test checklist

Run this once a phone is available. Record the device model and Android version in `PROJECT_STATUS.md`.

| # | Step | Expected |
|---|---|---|
| 1 | Enroll with a valid code | Device appears online; `device.registered` event |
| 2 | Enroll again with the same code | "Invalid or expired enrollment code" |
| 3 | Grant camera + mic + location in Permissions tab | `permission.granted` events, then a **high** `permissions.dangerous_combination` alert |
| 4 | Revoke camera in system Settings, return to app | `permission.revoked` event within 20 s |
| 5 | Dashboard: Request screen sharing | Consent dialog on phone, then Android "Start recording or casting?" dialog |
| 6 | Allow both | Red notification "Sharing with Security Lab"; dashboard video plays; quality badge shows |
| 7 | Tap **Stop** in the notification | Session `stopped`; dashboard player disappears |
| 8 | Request camera → **Deny** | Session `denied` with reason |
| 9 | Request mic → wait 90 s | Auto-denied / `expired` |
| 10 | Start location from Sessions tab | Track appears on Live Monitoring |
| 11 | Toggle airplane mode for 30 s | App shows "Offline – retrying"; reconnects; dashboard device goes offline then online |
| 12 | Pick 2 photos → Upload | Appear in Media Management with metadata; download works |
| 13 | Files → Choose folder → Share listing / Upload one file | Listing visible in Device Information; file in Media |
| 14 | Dashboard → Offer a file → phone Files → Save | File written to the chosen folder; `media.delivered` |
| 15 | Device Information → Run each diagnostic | Results within 2 s |
| 16 | Admin **Revoke** device | Phone shows "authorization revoked"; sessions stop |
| 17 | Mobile data (different network) + TURN configured | Video connects with `path: TURN relay` |

Instrumented tests (`androidTest`) are not included: capture flows need human approval of system dialogs by design. Automate steps 1–4 and 11–16 with UI Automator if your course needs it.
