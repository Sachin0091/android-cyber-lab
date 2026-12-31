# Security testing guide (Kali Linux VM)

> **Scope and authorisation.** Test **only** your own lab: the Mac running this stack (`<LAB_HOST>` = its LAN IP or Tailscale name), your own enrolled test phone, and your own TURN VPS. Write down the scope and test window before you start. Do not scan campus networks, other students' devices or third-party services. Cloudflare and Tailscale infrastructure are out of scope.

## 0. Setup

```bash
# Kali VM: bridged networking (so it sees the Mac's LAN IP) or Tailscale installed in the VM
export LAB=https://<LAB_HOST>:8443
curl -sk $LAB/api/v1/health                   # {"status":"ok",...}
# credentials: create a dedicated "pentest" analyst + a viewer in Settings → User management
TOKEN=$(curl -sk $LAB/api/v1/auth/login -H 'Content-Type: application/json' \
  -d '{"username":"pentest","password":"<pw>"}' | jq -r .access_token)
```

Tools: `nmap`, `sslscan` / `testssl.sh`, `curl`, `jq`, Burp Suite Community, `jwt_tool`, `websocat`, `ffuf`, Wireshark/`tshark`, Python 3.

## 1. Network exposure (Nmap)

```bash
sudo nmap -sS -sV -p- --min-rate 2000 <LAB_HOST>
sudo nmap -sU -p 3478,49160-49200 <LAB_HOST>          # only if the turn profile is running
```

**Expected:** only `8443/tcp` (Caddy, HTTP/2 + TLS) is open from the LAN. `8080` listens on Mac loopback only and is **not** reachable from Kali. `5432`, `6379` and `8000` are closed or filtered. Any other open port is a finding.

## 2. TLS configuration

```bash
testssl.sh --quiet --sneaky $LAB      # or: sslscan <LAB_HOST>:8443
```

**Expected:** TLS 1.2/1.3 only, no SSLv3/TLS1.0/1.1, no weak ciphers, HSTS present. In dev the certificate is untrusted, which is expected for the local CA. Re-run against the Tailscale/production hostname for a trusted chain.

Headers:

```bash
curl -skI $LAB/ | grep -iE 'strict|content-security|x-frame|x-content|referrer|permissions'
```

## 3. API authentication & JWT

```bash
curl -sk -o /dev/null -w '%{http_code}\n' $LAB/api/v1/devices                       # 401
jwt_tool $TOKEN                                                                      # inspect claims: typ, ver, jti, exp (30 min)
jwt_tool $TOKEN -X a                                                                 # alg:none attack → expect 401
jwt_tool $TOKEN -I -pc role -pv admin -X s                                           # tamper + resign with blank key → 401
jwt_tool $TOKEN -C -d /usr/share/wordlists/rockyou.txt                               # HMAC secret crack → should NOT succeed (64-char random)
curl -sk -X POST $LAB/api/v1/auth/logout -H "Authorization: Bearer $TOKEN"
curl -sk -o /dev/null -w '%{http_code}\n' $LAB/api/v1/auth/me -H "Authorization: Bearer $TOKEN"   # 401 (jti deny-list)
```

**Expected:** every forged, expired or revoked token gets 401. Error bodies are generic and never say *why* a token failed. Login failures for valid and invalid usernames take equal time (argon2 dummy hash).

## 4. Authorization boundaries (Burp Suite)

1. Proxy the dashboard through Burp (install Burp's CA in the Kali browser).
2. Log in as **viewer** and replay these with the viewer token. All must be **403**:
   `POST /api/v1/sessions`, `POST /api/v1/devices/{id}/commands`, `GET /api/v1/media/{id}/download`, `POST /api/v1/simulations/*/run`, `GET /api/v1/users`, `GET /api/v1/audit-logs`, `POST /api/v1/devices/{id}/revoke`.
3. As **analyst**: users, enrollment tokens, audit logs, revoke and stop-all return **403**.
4. **IDOR / device isolation.** Enroll two devices (mock devices are fine). With device A's token:
   - `POST /api/v1/devices/<B>/heartbeat` → 403
   - `GET /api/v1/sessions/<B's session>` → 404
   - `GET /api/v1/devices/me/offers/<B's media>/download` → 404
   - `GET /api/v1/devices` (operator API) → 401
5. **Mass assignment.** Add `"role":"admin"` or `"severity":"critical"` to bodies. These fields are ignored or rejected.

## 5. Input validation

```bash
# heartbeat with oversized / malformed fields → 422
curl -sk $LAB/api/v1/devices/<ID>/heartbeat -H "Authorization: Bearer $DEV" -H 'Content-Type: application/json' \
  -d '{"battery_level":9999,"network_type":"<script>"}'
# arbitrary diagnostic command → 422 (enum)
curl -sk $LAB/api/v1/devices/<ID>/commands -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{"action":"; id"}'
# Burp Intruder: fuzz lab_identifier, display_name, event_type, description with SQLi/XSS payload lists
```

**Expected:** 422 with a generic "Validation error". No stack traces. Stored strings show up as text (React escapes) on the dashboard. SQL injection is impossible through the ORM, so confirm there are no 500s.

## 6. File-upload restrictions

```bash
DEV=<device token>
printf 'MZ\x90\x00' > evil.png;  curl -sk $LAB/api/v1/media -H "Authorization: Bearer $DEV" -F file=@evil.png -F source=photo_picker   # 415
echo '<svg onload=alert(1)>' > x.svg; curl -sk $LAB/api/v1/media -H "Authorization: Bearer $DEV" -F 'file=@x.svg;type=image/svg+xml' -F source=saf   # 415
head -c 60M /dev/urandom > big.jpg; printf '\xff\xd8\xff' | cat - big.jpg > big2.jpg
curl -sk $LAB/api/v1/media -H "Authorization: Bearer $DEV" -F file=@big2.jpg -F source=saf   # 413 (backend 50 MB / Caddy 60 MB)
curl -sk $LAB/api/v1/media -H "Authorization: Bearer $DEV" -F 'file=@doc.pdf;filename=../../etc/passwd' -F source=saf   # stored as sanitised name
```

Also check that downloads come back as `Content-Disposition: attachment`, `X-Content-Type-Options: nosniff` and `Content-Security-Policy: default-src 'none'; sandbox`. A rejected upload should raise an `upload_rejected` alert in the dashboard.

## 7. Rate limiting

```bash
for i in $(seq 1 15); do curl -sk -o /dev/null -w '%{http_code} ' $LAB/api/v1/auth/login \
  -H 'Content-Type: application/json' -d '{"username":"admin","password":"x"}'; done; echo
# expect 401 ×10 then 429 (RATE_LIMIT_LOGIN_PER_MINUTE=10), plus a "brute_force_login" HIGH alert
ffuf -u $LAB/api/v1/health -w /usr/share/wordlists/dirb/common.txt -rate 50 -mc all -fc 200   # global limiter 240/min/IP on /api
```

## 8. WebSocket authentication

```bash
websocat -k "wss://<LAB_HOST>:8443/ws/dashboard"                          # closed: 1008 policy violation
websocat -k "wss://<LAB_HOST>:8443/ws/dashboard?ticket=guess"             # 1008
T=$(curl -sk -X POST $LAB/api/v1/auth/ws-ticket -H "Authorization: Bearer $TOKEN" | jq -r .ticket)
websocat -k "wss://<LAB_HOST>:8443/ws/dashboard?ticket=$T"                # hello
websocat -k "wss://<LAB_HOST>:8443/ws/dashboard?ticket=$T"                # replay → 1008 (single use)
websocat -k -H 'Origin: https://evil.example' "wss://<LAB_HOST>:8443/ws/dashboard?ticket=<fresh>"   # 1008 (CSWSH)
websocat -k -H "Authorization: Bearer <device A token>" "wss://<LAB_HOST>:8443/ws/devices/<device B id>"  # 1008
```

Inside an authenticated device socket, send `{"type":"shell.exec","cmd":"id"}`, a 70 KB frame, or 300 messages in a second. Expected: `error` replies, then close 1008 and a `ws_protocol_violation` alert.

## 9. Session authorization & termination

1. With an analyst token, `POST /api/v1/sessions` for the phone. The phone shows a consent dialog, and **no media flows** until you tap Allow.
2. Before Allow, send `{"type":"webrtc.join","session_id":"<sid>"}` on the dashboard socket. Expected: `webrtc.error: session not active`.
3. After the session is active, open a **second** analyst dashboard and send `webrtc.answer` for the same session. Expected: `not the session viewer`.
4. Click **Stop** (or tap it in the phone notification), then replay captured signaling. Expected: refused.
5. **Settings → Emergency stop.** Every session goes `stopped` and every phone gets `session.stop`.
6. **Revoke** the device. Its JWT stops working immediately (`token_version`), `/devices/token` returns 403, and the WS closes.

## 10. Network traffic analysis (Wireshark)

```bash
sudo tshark -i eth0 -f "host <PHONE_IP>" -w lab.pcapng
```

**Expected:**

- API/WS: TLS 1.3 to `:8443` only. No plaintext HTTP from the phone (release APK forbids cleartext).
- Media: STUN binding requests, then **DTLS** handshakes and **SRTP** (`rtp` is not decodable as plaintext).
- With TURN: `TURN ChannelData` to the relay. The credentials in `Allocate` show the time-limited username `<expiry>:device:LAB-…`.
- Heartbeats every ~20 s: point out the low-jitter beacon pattern (same as the C2 demo) and discuss how RITA/Zeek would flag it.

## 11. Mobile-side checks

```bash
adb shell dumpsys package com.cyberlab.android | grep -E 'permission|allowBackup|debuggable'
adb backup -noapk com.cyberlab.android     # should produce an empty backup (allowBackup=false)
adb shell run-as com.cyberlab.android ls shared_prefs   # release: "not debuggable"; debug: values are AES-GCM ciphertext
```

Static analysis with MobSF (`docker run -it -p 8000:8000 opensecurity/mobile-security-framework-mobsf`): confirm no hard-coded secrets, no exported components besides the launcher, and only the cleartext rules from the network security config (debug).

## Reporting template

| ID | Test | Expected | Observed | Pass/Fail | Evidence (screenshot/pcap/request) |
|---|---|---|---|---|---|
| NET-01 | Port scan | only 8443 | | | |
| JWT-02 | alg:none | 401 | | | |
| … | | | | | |

Map each finding to OWASP ASVS 4.0 / OWASP MASVS v2 and rate it with CVSS 3.1.
