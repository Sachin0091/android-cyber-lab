"""Attack Simulation Center - purely synthetic, educational scenarios.

Nothing in this module touches a real device, executes commands, or reads real
user data. Every event it produces is flagged `simulated=True`, `source="simulation"`
and prefixed with "[SIMULATION]" so it can never be confused with a real detection.
"""
from __future__ import annotations

import random
import secrets
import shlex
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.events import record_event

SIM_DEVICE_LABEL = "SIM-LAB-DEVICE"

# --------------------------------------------------------------------------- MITRE
MITRE_MAPPING: list[dict[str, str]] = [
    {
        "id": "T1512",
        "name": "Video Capture",
        "tactic": "Collection",
        "lab_module": "Camera demonstration / camera abuse simulation",
        "demonstration": "Lab app opens the camera with CameraX after an explicit runtime permission grant and a per-session on-device approval, streaming frames over WebRTC.",
        "observable_event": "permission.granted(camera), session.started(camera), foreground service notification, Android camera privacy indicator",
        "detection": "Correlate CAMERA grants with foreground-service starts and outbound media streams; alert on camera use while the app is backgrounded or on unexpected destinations.",
        "mitigation": "Android 11+ while-in-use camera restriction, privacy indicators, permission auto-reset, MDM policy disabling camera for untrusted apps, user education.",
    },
    {
        "id": "T1429",
        "name": "Audio Capture",
        "tactic": "Collection",
        "lab_module": "Microphone demonstration / microphone abuse simulation",
        "demonstration": "WebRTC audio track captured from the microphone only during a user-approved session with a visible notification.",
        "observable_event": "permission.granted(microphone), session.started(microphone), microphone privacy indicator",
        "detection": "Detect RECORD_AUDIO + network permission combos, long audio sessions, audio capture during screen-off.",
        "mitigation": "Android 12+ mic indicator and quick-settings toggle, least privilege, Play Protect, MDM app allow-listing.",
    },
    {
        "id": "T1513",
        "name": "Screen Capture",
        "tactic": "Collection",
        "lab_module": "Screen sharing (MediaProjection)",
        "demonstration": "MediaProjection screen capture that requires Android's system consent dialog every session and shows a persistent casting notification.",
        "observable_event": "session.started(screen), MediaProjection consent, mediaProjection foreground service",
        "detection": "Alert on MediaProjection sessions from non-allow-listed apps; monitor long-running projections and VirtualDisplay creation.",
        "mitigation": "Android 14 single-use projection tokens, FLAG_SECURE for sensitive apps, Android 15 partial-screen sharing, user awareness of the cast icon.",
    },
    {
        "id": "T1430",
        "name": "Location Tracking",
        "tactic": "Collection",
        "lab_module": "Location demonstration / location disclosure simulation",
        "demonstration": "Foreground location updates sent only during a visible location-sharing session the user can stop at any time.",
        "observable_event": "permission.granted(location_fine), location.first_fix, session.started(location)",
        "detection": "Detect high-frequency location uploads, background location access, and location sent to unusual endpoints.",
        "mitigation": "Approximate location option, while-in-use only, background-location separate grant (Android 10+), location indicator, auto-reset.",
    },
    {
        "id": "T1533",
        "name": "Data from Local System",
        "tactic": "Collection",
        "lab_module": "File manager (SAF) / file access simulation",
        "demonstration": "Storage Access Framework: the app can only see the directory the user picks; files are uploaded only when the user selects them.",
        "observable_event": "file.directory_selected, file.listing_shared, media.uploaded",
        "detection": "Monitor bulk reads of shared storage, MANAGE_EXTERNAL_STORAGE requests, large outbound uploads.",
        "mitigation": "Scoped storage (Android 10+), Photo Picker, deny MANAGE_EXTERNAL_STORAGE, DLP on uploads.",
    },
    {
        "id": "T1409",
        "name": "Stored Application Data",
        "tactic": "Collection",
        "lab_module": "Synthetic cookie exposure demonstration",
        "demonstration": "Synthetic browser/WebView cookies show what an attacker with sandbox access (root, backup abuse, debuggable app) could read. Related Enterprise technique: T1539 Steal Web Session Cookie.",
        "observable_event": "simulation.cookie_exposure (synthetic only)",
        "detection": "Detect root/su binaries, adb backup of app data, debuggable release builds, session reuse from new IP/device fingerprint.",
        "mitigation": "HttpOnly + Secure + SameSite cookies, short session lifetime, token binding, android:allowBackup=false, no debuggable builds, root detection.",
    },
    {
        "id": "T1623.001",
        "name": "Command and Scripting Interpreter: Unix Shell",
        "tactic": "Execution",
        "lab_module": "Isolated reverse shell simulation terminal",
        "demonstration": "A mock terminal returns canned output from a fake filesystem. No command is ever executed on any host or device.",
        "observable_event": "simulation.shell_command (synthetic only)",
        "detection": "Detect apps spawning /system/bin/sh, outbound long-lived TCP sessions, Runtime.exec usage in static analysis.",
        "mitigation": "SELinux enforcing, no root, app sandbox, static/dynamic analysis of APKs, egress filtering.",
    },
    {
        "id": "T1426",
        "name": "System Information Discovery",
        "tactic": "Discovery",
        "lab_module": "Device information / diagnostics",
        "demonstration": "Predefined diagnostic actions return model, Android version, battery and storage. Arbitrary commands are not supported.",
        "observable_event": "command.issued, command.completed",
        "detection": "Fingerprinting bursts right after install; correlation with C2 registration.",
        "mitigation": "Limit device identifiers (Android 10+ restricts IMEI/serial), app vetting.",
    },
    {
        "id": "T1422",
        "name": "System Network Configuration Discovery",
        "tactic": "Discovery",
        "lab_module": "Diagnostics: get_network_info",
        "demonstration": "Network transport type (Wi-Fi/cellular/VPN) and validation state reported via heartbeat.",
        "observable_event": "device.telemetry network_type",
        "detection": "Apps querying network state at high frequency or before exfiltration.",
        "mitigation": "Restrict ACCESS_WIFI_STATE/NEARBY_WIFI_DEVICES, MDM network policies.",
    },
    {
        "id": "T1437.001",
        "name": "Application Layer Protocol: Web Protocols",
        "tactic": "Command and Control",
        "lab_module": "C2 communication visualization / heartbeat + WebSocket",
        "demonstration": "The lab app beacons over HTTPS/WSS (heartbeats, telemetry) exactly like many mobile RATs - but authenticated, visible and documented.",
        "observable_event": "device.online, periodic heartbeat, ws connection",
        "detection": "Beacon periodicity analysis (low jitter), JA3/JA4 fingerprints, rare domains, long-lived WebSockets from mobile apps.",
        "mitigation": "Egress filtering/DNS security, TLS inspection where lawful, mobile threat defence, certificate pinning for your own apps.",
    },
    {
        "id": "T1646",
        "name": "Exfiltration Over C2 Channel",
        "tactic": "Exfiltration",
        "lab_module": "Media upload / WebRTC streaming",
        "demonstration": "User-selected media is uploaded over the same authenticated channel as telemetry.",
        "observable_event": "media.uploaded, session.started",
        "detection": "Upload volume anomalies, uploads following sensitive permission grants.",
        "mitigation": "DLP, per-app VPN, data-usage monitoring, least privilege.",
    },
    {
        "id": "T1541",
        "name": "Foreground Persistence",
        "tactic": "Defense Evasion / Persistence",
        "lab_module": "Foreground services for sessions",
        "demonstration": "Sessions run in typed foreground services (camera|microphone|mediaProjection|location) with a mandatory visible notification.",
        "observable_event": "session.started + persistent notification",
        "detection": "Inventory apps with long-running foreground services and sensitive FGS types.",
        "mitigation": "Android 14 FGS type enforcement, Task Manager in quick settings, user review of notifications.",
    },
]

# --------------------------------------------------------------------------- scenarios
SCENARIOS: dict[str, dict[str, Any]] = {
    "camera_abuse": {
        "title": "Camera permission abuse",
        "summary": "How a malicious app could abuse a CAMERA grant, and which Android controls make it visible.",
        "steps": [
            ("Initial Access", "Trojanised 'QR scanner' installed from a third-party store", "T1660", "low",
             "Package install from unknown source", "Play Protect / MDM install source policy", "Install only from trusted stores"),
            ("Privilege", "App requests CAMERA with a plausible justification", "T1512", "low",
             "permission.granted(camera)", "Flag apps whose function does not need camera", "Least privilege review"),
            ("Collection", "Attempt to open camera while app is in background", "T1512", "medium",
             "Blocked by Android 11+ while-in-use rule (CameraAccessException)", "Logcat / MTD camera-access telemetry", "OS restriction - no action needed"),
            ("Defense Evasion", "Starts camera foreground service to bypass background restriction", "T1541", "high",
             "Persistent notification + green camera indicator", "Inventory FGS of type camera", "Users check indicator; Android 14 FGS typing"),
            ("Exfiltration", "JPEG frames posted to C2 every 5 s", "T1646", "high",
             "Periodic multipart uploads to rare domain", "Upload volume/periodicity analytics", "Egress filtering, DLP"),
        ],
    },
    "microphone_abuse": {
        "title": "Microphone permission abuse",
        "summary": "Covert audio recording patterns and the privacy indicators that expose them.",
        "steps": [
            ("Privilege", "Voice-notes app requests RECORD_AUDIO", "T1429", "low",
             "permission.granted(microphone)", "Correlate with app category", "Least privilege"),
            ("Collection", "Records ambient audio when screen turns off", "T1429", "high",
             "Mic indicator + FGS microphone notification", "Screen-off audio capture detection", "Android 12 mic toggle in Quick Settings"),
            ("Exfiltration", "Opus chunks uploaded over HTTPS", "T1646", "high",
             "Steady upstream bitrate ~24 kbps", "Flow analytics", "Per-app VPN / firewall"),
        ],
    },
    "cookie_exposure": {
        "title": "Cookie exposure (synthetic cookies)",
        "summary": "Demonstrates which cookie attributes protect session tokens. All cookies are generated synthetic values.",
        "steps": [
            ("Collection", "Attacker obtains app sandbox access (rooted device / allowBackup)", "T1409", "medium",
             "su binary present / adb backup executed", "Root & backup detection", "allowBackup=false, root detection"),
            ("Collection", "Reads WebView cookie database (synthetic)", "T1409", "high",
             "Access to app_webview/Default/Cookies", "File integrity / MTD alerts", "Encrypt at rest, short-lived sessions"),
            ("Credential Access", "Replays session cookie from attacker host (Enterprise T1539)", "T1409", "high",
             "Same session id from new IP + UA", "Impossible-travel / session fingerprint checks", "Token binding, re-auth on risk"),
        ],
    },
    "file_access": {
        "title": "File access simulation",
        "summary": "Contrasts legacy broad storage access with scoped storage and the Storage Access Framework.",
        "steps": [
            ("Discovery", "Requests MANAGE_EXTERNAL_STORAGE ('All files access')", "T1420", "medium",
             "Special app access prompt", "Flag all-files-access apps", "Deny unless file manager"),
            ("Collection", "Enumerates DCIM/, Download/, WhatsApp/Media/ (synthetic listing)", "T1533", "high",
             "Bulk file reads", "Burst file-access telemetry", "Scoped storage / Photo Picker"),
            ("Exfiltration", "Compresses and uploads 1.2 GB", "T1646", "high",
             "Large upload on Wi-Fi at night", "Data usage anomaly", "DLP, MDM data caps"),
        ],
    },
    "location_disclosure": {
        "title": "Location disclosure simulation",
        "summary": "Stalkerware-style location tracking vs. Android's location protections.",
        "steps": [
            ("Privilege", "Requests ACCESS_FINE_LOCATION then ACCESS_BACKGROUND_LOCATION", "T1430", "medium",
             "Two-step background location prompt", "Background-location app inventory", "Grant 'only while using'"),
            ("Collection", "Collects a fix every 60 s (synthetic track)", "T1430", "high",
             "Location indicator, frequent fixes", "Location access frequency analytics", "Approximate location"),
            ("Exfiltration", "Sends track to C2 hourly", "T1646", "medium",
             "Periodic JSON POSTs", "Beacon analysis", "Egress filtering"),
        ],
    },
    "reverse_shell": {
        "title": "Reverse shell (isolated mock terminal)",
        "summary": "Shows what an operator sees in a mobile reverse shell. The terminal is a simulator with a fake filesystem.",
        "steps": [
            ("Execution", "Payload calls Runtime.exec('/system/bin/sh') (simulated)", "T1623.001", "high",
             "Child process sh under app UID", "Process ancestry / EDR telemetry", "Static analysis, SELinux"),
            ("Command and Control", "Outbound TCP 4444 to attacker host (simulated)", "T1437.001", "high",
             "Long-lived TCP to rare port", "Netflow / Nmap of egress", "Egress allow-listing"),
            ("Discovery", "Operator runs id, getprop, ps (simulated)", "T1426", "medium",
             "Discovery command burst", "Command-line analytics", "Least privilege"),
        ],
    },
    "c2_communication": {
        "title": "C2 communication visualization",
        "summary": "Visualises beaconing using real lab heartbeats plus synthetic RAT beacons for comparison.",
        "steps": [
            ("Command and Control", "Implant registers with C2 (synthetic)", "T1437.001", "medium",
             "First-seen domain + device fingerprint POST", "Rare-domain analytics", "DNS filtering"),
            ("Command and Control", "Encrypted beacon every 30 s +/- 10 % jitter", "T1521", "medium",
             "Periodic TLS sessions, low jitter", "Beacon periodicity detection (RITA-style)", "TLS inspection where lawful"),
            ("Command and Control", "Fallback to web service dead-drop (synthetic)", "T1481", "medium",
             "Requests to paste/telegram API", "Proxy category alerts", "Block unsanctioned web services"),
        ],
    },
    "permission_timeline": {
        "title": "Permission abuse timeline",
        "summary": "Generates a synthetic sequence of permission grants that escalates towards stalkerware capability.",
        "steps": [
            ("Privilege", "POST_NOTIFICATIONS granted", "T1517", "info",
             "permission.granted(notifications)", "-", "-"),
            ("Privilege", "CAMERA granted", "T1512", "low", "permission.granted(camera)", "Permission audit", "Least privilege"),
            ("Privilege", "RECORD_AUDIO granted", "T1429", "low", "permission.granted(microphone)", "Permission audit", "Least privilege"),
            ("Privilege", "ACCESS_FINE_LOCATION granted", "T1430", "medium", "permission.granted(location_fine)", "Permission audit", "Approximate location"),
            ("Privilege", "Accessibility service enabled", "T1453", "critical",
             "Accessibility settings change", "MDM accessibility allow-list", "Block accessibility for non-assistive apps"),
        ],
    },
}


def list_scenarios() -> list[dict[str, Any]]:
    return [
        {
            "id": sid,
            "title": s["title"],
            "summary": s["summary"],
            "techniques": sorted({st[2] for st in s["steps"]}),
            "steps": len(s["steps"]),
        }
        for sid, s in SCENARIOS.items()
    ]


async def run_scenario(db: AsyncSession, scenario_id: str, device_id: str | None, actor: str) -> dict[str, Any]:
    scenario = SCENARIOS[scenario_id]
    run_id = secrets.token_hex(6)
    base = datetime.now(timezone.utc)
    timeline = []
    for i, (phase, title, technique, severity, observable, detection, mitigation) in enumerate(scenario["steps"]):
        ev = await record_event(
            db,
            event_type=f"simulation.{scenario_id}",
            device_id=device_id,
            description=f"[SIMULATION] {scenario['title']}: {title}",
            data={
                "run_id": run_id,
                "step": i + 1,
                "phase": phase,
                "observable": observable,
                "detection": detection,
                "mitigation": mitigation,
                "target": device_id or SIM_DEVICE_LABEL,
                "actor": actor,
            },
            source="simulation",
            simulated=True,
            mitre_technique=technique,
            severity=severity,
        )
        timeline.append(
            {
                "step": i + 1,
                "at": (base + timedelta(seconds=i * 7)).isoformat(),
                "phase": phase,
                "title": title,
                "technique": technique,
                "severity": severity,
                "observable": observable,
                "detection": detection,
                "mitigation": mitigation,
                "event_id": ev.id,
            }
        )
    extra: dict[str, Any] = {}
    if scenario_id == "cookie_exposure":
        extra["cookies"] = synthetic_cookie_jar()
    if scenario_id == "location_disclosure":
        extra["track"] = synthetic_track()
    if scenario_id == "c2_communication":
        extra["beacons"] = synthetic_beacons()
    if scenario_id == "file_access":
        extra["listing"] = [
            {"path": p, "size_bytes": s}
            for p, s in [
                ("DCIM/Camera/IMG_SYNTH_0001.jpg", 3_145_728),
                ("DCIM/Camera/VID_SYNTH_0002.mp4", 48_234_496),
                ("Download/synthetic_payslip.pdf", 182_044),
                ("Documents/synthetic_notes.txt", 2_048),
            ]
        ]
    return {
        "run_id": run_id,
        "scenario": scenario_id,
        "title": scenario["title"],
        "simulated": True,
        "disclaimer": "Synthetic demonstration. These events do not indicate a real compromise.",
        "timeline": timeline,
        **extra,
    }


# --------------------------------------------------------------------------- cookies
def synthetic_cookie_jar() -> list[dict[str, Any]]:
    def val() -> str:
        return "SYNTHETIC_" + secrets.token_hex(12)

    jar = [
        {"domain": "bank.example", "name": "SESSIONID", "http_only": True, "secure": True, "same_site": "Strict", "expires_days": 0},
        {"domain": "mail.example", "name": "auth_token", "http_only": False, "secure": True, "same_site": "Lax", "expires_days": 30},
        {"domain": "shop.example", "name": "cart_session", "http_only": False, "secure": False, "same_site": "None", "expires_days": 365},
        {"domain": "social.example", "name": "remember_me", "http_only": True, "secure": False, "same_site": "Lax", "expires_days": 90},
        {"domain": "intranet.example", "name": "SSO_JWT", "http_only": False, "secure": False, "same_site": "None", "expires_days": 7},
    ]
    out = []
    for c in jar:
        exposures = ["app sandbox (root/backup) - every cookie stored on disk"]
        if not c["http_only"]:
            exposures.append("JavaScript / XSS (document.cookie)")
        if not c["secure"]:
            exposures.append("network sniffing on HTTP (Wireshark)")
        if c["same_site"] == "None":
            exposures.append("cross-site requests (CSRF)")
        risk = 1 + (not c["http_only"]) * 3 + (not c["secure"]) * 3 + (c["same_site"] == "None") * 2 + (c["expires_days"] > 30)
        out.append(
            {
                **c,
                "value": val(),
                "storage_path": "/data/data/com.example.browser/app_webview/Default/Cookies (synthetic)",
                "exposed_to": exposures,
                "risk_score": min(risk, 10),
                "recommendation": "Set HttpOnly; Secure; SameSite=Strict|Lax and short expiry"
                if risk > 1
                else "Well configured",
            }
        )
    return out


def synthetic_track() -> list[dict[str, float]]:
    lat, lon = 51.5007, -0.1246  # synthetic start point (public landmark)
    rng = random.Random(42)
    pts = []
    for i in range(20):
        lat += rng.uniform(-0.0008, 0.0012)
        lon += rng.uniform(-0.0010, 0.0014)
        pts.append({"lat": round(lat, 6), "lon": round(lon, 6), "minute": i})
    return pts


def synthetic_beacons() -> list[dict[str, Any]]:
    rng = random.Random()
    out, t = [], 0.0
    for i in range(40):
        t += 30 * (1 + rng.uniform(-0.1, 0.1))
        out.append({"seq": i, "t": round(t, 1), "bytes_out": rng.randint(300, 900), "bytes_in": rng.randint(80, 400)})
    return out


# --------------------------------------------------------------------------- shell
_FAKE_FS: dict[str, str] = {
    "/sdcard/Download/notes.txt": "SYNTHETIC FILE - lab demonstration only\nmeeting at 10:00\n",
    "/sdcard/DCIM/Camera/IMG_SYNTH_0001.jpg": "<binary jpeg data - synthetic>",
    "/data/data/com.example.browser/app_webview/Default/Cookies": "<sqlite database - synthetic, see Cookie Exposure demo>",
    "/proc/version": "Linux version 5.15.0-sim (lab@simulator) #1 SMP PREEMPT",
}
_FAKE_DIRS = {
    "/": ["sdcard", "data", "proc", "system"],
    "/sdcard": ["Download", "DCIM", "Android"],
    "/sdcard/Download": ["notes.txt"],
    "/sdcard/DCIM": ["Camera"],
    "/sdcard/DCIM/Camera": ["IMG_SYNTH_0001.jpg"],
    "/data": ["data"],
    "/data/data": ["com.example.browser", "com.cyberlab.android"],
    "/proc": ["version", "cpuinfo"],
    "/system": ["bin", "app"],
}
_PACKAGES = ["com.cyberlab.android", "com.example.browser", "com.example.qrscanner", "com.android.settings"]


def _resolve(cwd: str, arg: str) -> str:
    if arg.startswith("/"):
        path = arg
    else:
        path = (cwd.rstrip("/") + "/" + arg) if cwd != "/" else "/" + arg
    parts: list[str] = []
    for p in path.split("/"):
        if p in ("", "."):
            continue
        if p == "..":
            if parts:
                parts.pop()
        else:
            parts.append(p)
    return "/" + "/".join(parts)


def simulate_shell(command: str, cwd: str = "/sdcard") -> dict[str, Any]:
    """Return canned output for a command. NEVER executes anything."""
    try:
        argv = shlex.split(command)
    except ValueError:
        return {"output": "sh: syntax error (simulated)", "cwd": cwd, "severity": "low", "technique": "T1623.001"}
    if not argv:
        return {"output": "", "cwd": cwd, "severity": "info", "technique": None}
    cmd, args = argv[0], argv[1:]
    technique, severity = "T1623.001", "medium"
    out: str
    if cmd == "help":
        out = "Simulated commands: whoami id uname pwd ls cd cat getprop ps netstat ip pm dumpsys su history clear exit"
        severity, technique = "info", None
    elif cmd == "whoami":
        out = "u0_a312"
    elif cmd == "id":
        out = "uid=10312(u0_a312) gid=10312(u0_a312) groups=3003(inet),9997(everybody) context=u:r:untrusted_app:s0"
        technique = "T1426"
    elif cmd == "uname":
        out = "Linux localhost 5.15.0-sim #1 SMP PREEMPT aarch64 Toybox" if "-a" in args else "Linux"
        technique = "T1426"
    elif cmd == "pwd":
        out = cwd
    elif cmd == "cd":
        target = _resolve(cwd, args[0] if args else "/sdcard")
        if target in _FAKE_DIRS:
            return {"output": "", "cwd": target, "severity": "info", "technique": "T1420"}
        out = f"sh: cd: {target}: No such file or directory"
    elif cmd == "ls":
        target = _resolve(cwd, args[-1]) if args and not args[-1].startswith("-") else cwd
        if target.startswith("/data/data/") and target.count("/") > 3:
            out = f"ls: {target}: Permission denied (app sandbox)"
            severity = "high"
        elif target in _FAKE_DIRS:
            out = "  ".join(_FAKE_DIRS[target])
        else:
            out = f"ls: {target}: No such file or directory"
        technique = "T1420"
    elif cmd == "cat":
        if not args:
            out = "cat: missing operand"
        else:
            target = _resolve(cwd, args[0])
            if target.startswith("/data/data/"):
                out = f"cat: {target}: Permission denied (requires root; see Cookie Exposure demo)"
                severity, technique = "high", "T1409"
            else:
                out = _FAKE_FS.get(target, f"cat: {target}: No such file or directory")
                technique = "T1533"
    elif cmd == "getprop":
        props = {
            "ro.build.version.release": "14",
            "ro.product.model": "Simulated Pixel",
            "ro.build.version.security_patch": "2026-10-05",
        }
        out = props.get(args[0], "") if args else "\n".join(f"[{k}]: [{v}]" for k, v in props.items())
        technique = "T1426"
    elif cmd == "ps":
        out = "USER      PID  NAME\nu0_a312  4242 com.example.qrscanner\nu0_a312  4250 sh (simulated)"
        technique = "T1424"
    elif cmd == "netstat":
        out = "tcp  0  0 10.0.2.15:51234  203.0.113.66:4444  ESTABLISHED  (simulated C2, TEST-NET-3)"
        technique = "T1421"
    elif cmd in ("ip", "ifconfig"):
        out = "wlan0: inet 10.0.2.15/24 (simulated)"
        technique = "T1422"
    elif cmd == "pm":
        out = "\n".join(f"package:{p}" for p in _PACKAGES)
        technique = "T1418"
    elif cmd == "dumpsys":
        out = "Current Battery Service state:\n  level: 76\n  AC powered: false (simulated)"
        technique = "T1426"
    elif cmd == "su":
        out = "su: not found  (device is not rooted - privilege escalation attempt logged)"
        severity, technique = "high", "T1404"
    elif cmd in ("exit", "logout"):
        out = "[simulated session closed]"
        severity, technique = "info", None
    else:
        out = f"sh: {cmd}: not found (simulator supports a fixed command set; type 'help')"
        severity = "low"
    return {"output": out, "cwd": cwd, "severity": severity, "technique": technique}


async def record_shell(db: AsyncSession, command: str, result: dict[str, Any], device_id: str | None, actor: str) -> None:
    if not command.strip():
        return
    await record_event(
        db,
        event_type="simulation.shell_command",
        device_id=device_id,
        description=f"[SIMULATION] mock shell command: {command[:120]}",
        data={"command": command[:200], "actor": actor, "target": device_id or SIM_DEVICE_LABEL},
        source="simulation",
        simulated=True,
        mitre_technique=result.get("technique"),
        severity=result.get("severity", "medium"),
    )
