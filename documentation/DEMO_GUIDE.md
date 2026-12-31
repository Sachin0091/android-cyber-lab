# University demonstration guide (≈ 50 minutes)

**Audience:** students and professors. **Roles:** *Operator* (laptop + projector with the dashboard), *Phone holder* (a volunteer holding the lab phone, mirrored with `scrcpy` so the room can see the consent prompts).

## Before class (15 min)

```bash
./scripts/start.sh
./scripts/caddy-root-ca.sh
scripts/.venv/bin/python scripts/e2e_test.py --ca caddy-local-root.crt     # 39/39 = system healthy
brew install scrcpy && scrcpy --window-title "Lab phone"                   # mirror the phone
```

- Create named accounts: `prof` (admin), `student` (viewer).
- Phone: debug APK installed, Caddy CA trusted, enrolled, all demo permissions **not yet granted**.
- Optional backup: a mock device in a terminal (`mock_device.py`) in case Wi-Fi misbehaves.
- Open the dashboard at **Overview** in full screen.

## 1. Framing (5 min)

- Stalkerware and mobile RATs need **permissions + a C2 channel + persistence/stealth**.
- This lab implements the first two **transparently**: consent per session, a visible notification and Stop at any time. It deliberately refuses the third: no boot persistence, no hidden icon, no shell.
- Show the README's "Ethics by design" and the manifest's *deliberately absent permissions* ([ANDROID.md](ANDROID.md)).

## 2. Enrollment & C2 channel (7 min)

1. **Settings → Device authorization → Create code.** Explain one-time codes and why device secrets are never shown again.
2. Phone holder enrolls. The dashboard shows `device.registered` live and the device turns Online.
3. **Live Monitoring:** heartbeat every 20 s. Then **Attack Simulation → C2 visualization → Run**. Compare real heartbeat intervals with a RAT's 30 s ± 10 % jitter. *Discussion:* why low jitter is detectable (RITA/Zeek beacon analysis), JA3/JA4, rare domains.
4. **Device Information → Diagnostics.** Run `get_device_model`. Point out that only 6 fixed actions exist. Ask: *"What would a real RAT offer here?"*

## 3. Permission abuse (8 min)

1. Phone holder grants camera, microphone and precise location in the app's Permissions tab.
2. The dashboard raises a **HIGH** alert, `permissions.dangerous_combination` (T1429 / stalkerware indicator).
3. Phone holder revokes camera in system Settings. A `permission.revoked` event arrives.
4. **Attack Simulation → Permission abuse timeline:** real events vs. synthetic escalation ending in *Accessibility service enabled* (T1453, critical).

## 4. Consent-gated live capture (12 min)

1. **Screen Sharing → Request.** The phone shows the lab's Allow/Deny dialog **and then** Android's "Start recording or casting?" dialog. Stress that *two independent consents* are required.
2. Stream plays. Show the quality bar (kbps, fps, RTT, packet loss, path host/relay) and the red notification on the phone.
3. Phone holder taps **Stop** in the notification. The session ends instantly on both sides.
4. **Camera & Microphone:** request the camera and have the phone holder **Deny**. Show `session.denied` in Security Events. Request the mic again and let the 90 s consent timeout expire.
5. **Live Monitoring:** the phone holder starts *Location sharing* from the app. The track appears.
6. *Discussion:* Android's camera/mic indicators, while-in-use restrictions, Android 14 typed foreground services. What would malware have to do to bypass these, and why it can't on a patched device?

## 5. Data exposure (8 min)

1. Phone holder picks 2 photos with the **Photo Picker** and uploads one. **Media Management** shows metadata and the SHA-256. *Point:* the app holds no storage permission at all.
2. **Files:** choose a folder (SAF), then share its listing. Show it under Device Information.
3. **Attack Simulation → Cookie exposure → Run.** Walk through the synthetic cookie table: HttpOnly vs. JavaScript, Secure vs. Wireshark, SameSite vs. CSRF, and why sandbox access (root/backup) exposes everything.
4. **File access simulation:** contrast `MANAGE_EXTERNAL_STORAGE` with scoped storage.

## 6. Reverse shell & detection (5 min)

1. In the mock terminal, type `id`, `getprop`, `cat /data/data/.../Cookies` (permission denied, sandbox) and `su` (not found → high-severity simulated T1404).
2. In **Security Events**, filter *Simulated only*: each command was logged with a MITRE technique.
3. *Discussion:* detections (process ancestry, egress to port 4444, static analysis for `Runtime.exec`).

## 7. Defender's view & wrap-up (5 min)

- **Settings → Audit logs:** every operator action (login, session request, download, revoke) is attributable.
- **Emergency stop** and **Revoke device**: the phone shows "authorization revoked" immediately.
- Show the [MITRE mapping](MITRE_ATTACK_MAPPING.md) table and assign the [Kali testing guide](SECURITY_TESTING_KALI.md) as homework.

## Reset after class

```bash
./scripts/stop.sh -v && ./scripts/setup.sh --force && ./scripts/start.sh   # wipes all data, new secrets
```

On the phone, use **Home → Unenroll**, then uninstall.
