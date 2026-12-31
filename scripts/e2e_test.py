#!/usr/bin/env python3
"""End-to-end integration test against the RUNNING Docker stack (through Caddy/HTTPS/WSS).

Exercises: login, enrollment, device registration, heartbeat/telemetry, dashboard
WebSocket, consent-gated screen/camera/microphone sessions with REAL WebRTC media
(aiortc mock device -> aiortc viewer, frames decoded), device-initiated location
session, diagnostics command queue, media upload, simulations, mock shell, audit
logs, session stop, device revocation.

  scripts/.venv/bin/python scripts/e2e_test.py --server https://localhost:8443 --ca caddy-local-root.crt
"""
from __future__ import annotations

import argparse
import asyncio
import json
import ssl
import struct
import sys
import tempfile
import time
import zlib
from pathlib import Path

import httpx
import websockets
from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCSessionDescription

sys.path.insert(0, str(Path(__file__).parent))
from mock_device import MockDevice  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name} {detail}")


def env_value(key: str) -> str:
    for line in Path(".env").read_text().splitlines():
        if line.startswith(key + "="):
            return line.split("=", 1)[1]
    raise KeyError(key)


def png() -> bytes:
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00\x00\xff\x00")) + chunk(b"IEND", b""))


async def wait_for(pred, timeout=20.0, interval=0.5):
    end = time.time() + timeout
    while time.time() < end:
        r = await pred()
        if r:
            return r
        await asyncio.sleep(interval)
    return None


class Viewer:
    """Dashboard-side WebRTC viewer (same protocol as the React dashboard)."""

    def __init__(self, ws, ice):
        self.ws, self.ice = ws, ice
        self.pcs: dict[str, RTCPeerConnection] = {}
        self.tracks: dict[str, asyncio.Future] = {}
        self.messages: list[dict] = []

    async def pump(self):
        async for raw in self.ws:
            msg = json.loads(raw)
            self.messages.append(msg)
            if msg.get("type") == "webrtc.offer":
                sid = msg["session_id"]
                pc = RTCPeerConnection(RTCConfiguration(iceServers=self.ice))
                self.pcs[sid] = pc
                fut = self.tracks.setdefault(sid, asyncio.get_running_loop().create_future())

                @pc.on("track")
                def on_track(track, fut=fut):
                    if not fut.done():
                        fut.set_result(track)

                await pc.setRemoteDescription(RTCSessionDescription(sdp=msg["sdp"], type="offer"))
                await pc.setLocalDescription(await pc.createAnswer())
                await self.ws.send(json.dumps({"type": "webrtc.answer", "session_id": sid, "sdp": pc.localDescription.sdp}))

    async def join(self, sid: str):
        self.tracks.setdefault(sid, asyncio.get_running_loop().create_future())
        await self.ws.send(json.dumps({"type": "webrtc.join", "session_id": sid}))


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default="https://localhost:8443")
    ap.add_argument("--ca", default="caddy-local-root.crt")
    ap.add_argument("--lan-ice", action="store_true",
                    help="use real LAN interfaces for ICE (default: loopback, because both test peers run in this one "
                         "process and the macOS application firewall in stealth mode drops LAN UDP between them)")
    args = ap.parse_args()
    if not args.lan_ice:
        import aioice.ice
        aioice.ice.get_host_addresses = lambda use_ipv4, use_ipv6: ["127.0.0.1"]
    ctx = ssl.create_default_context(cafile=args.ca)
    srv = args.server.rstrip("/")
    api = httpx.AsyncClient(base_url=srv, verify=ctx, timeout=20)

    print("== Authentication")
    r = await api.get("/api/v1/health")
    check("health through Caddy HTTPS", r.status_code == 200 and r.json()["status"] == "ok", r.text)
    r = await api.post("/api/v1/auth/login", json={"username": env_value("ADMIN_USERNAME"), "password": "definitely-wrong"})
    check("wrong password rejected", r.status_code == 401)
    r = await api.post("/api/v1/auth/login", json={"username": env_value("ADMIN_USERNAME"), "password": env_value("ADMIN_PASSWORD")})
    check("admin login", r.status_code == 200)
    H = {"Authorization": f"Bearer {r.json()['access_token']}"}
    r = await api.get("/api/v1/devices")
    check("unauthenticated API blocked", r.status_code == 401)

    print("== Enrollment + registration")
    code = (await api.post("/api/v1/enrollment-tokens", json={"label": "e2e", "max_uses": 1, "ttl_minutes": 10}, headers=H)).json()["token"]
    state = Path(tempfile.mkdtemp()) / "dev.json"
    dev = MockDevice(srv, state, insecure=False, auto_consent=True, interactive=False, ca_file=args.ca)
    await dev.register(code)
    check("device registered", bool(dev.state.get("device_id")))
    r = await api.post("/api/v1/devices/register", json={"enrollment_token": code, "lab_identifier": "LAB-REUSE0001"})
    check("enrollment code single-use", r.status_code == 401)
    runner = asyncio.create_task(dev.run())
    await asyncio.wait_for(dev.connected.wait(), 15)

    print("== Dashboard WebSocket + telemetry")
    ticket = (await api.post("/api/v1/auth/ws-ticket", headers=H)).json()["ticket"]
    wss = srv.replace("https://", "wss://")
    ws = await websockets.connect(f"{wss}/ws/dashboard?ticket={ticket}", ssl=ctx, additional_headers={"Origin": srv})
    hello = json.loads(await ws.recv())
    check("dashboard WSS authenticated with one-time ticket", hello.get("type") == "hello")
    try:
        await websockets.connect(f"{wss}/ws/dashboard?ticket={ticket}", ssl=ctx)
        check("ticket replay rejected", False)
    except Exception:
        check("ticket replay rejected", True)
    ice_cfg = (await api.get("/api/v1/webrtc/ice-servers", headers=H)).json()
    ice = [RTCIceServer(urls=s["urls"], username=s.get("username"), credential=s.get("credential")) for s in ice_cfg["ice_servers"]]
    viewer = Viewer(ws, ice)
    pump = asyncio.create_task(viewer.pump())
    did = dev.device_id
    online = await wait_for(lambda: _online(api, H, did))
    check("device online + telemetry stored", bool(online), f"battery={online and online['battery_level']}")
    tele = await wait_for(lambda: _any(viewer.messages, "device.telemetry"))
    check("live telemetry pushed to dashboard", bool(tele))

    async def media_session(kind: str, expect_video: bool):
        print(f"== {kind} session (consent -> WebRTC media)")
        r = await api.post("/api/v1/sessions", json={"device_id": did, "session_type": kind}, headers=H)
        check(f"{kind} session requested (pending consent)", r.status_code == 201 and r.json()["status"] == "pending")
        sid = r.json()["id"]
        active = await wait_for(lambda: _status(api, H, sid, "active"))
        check(f"{kind} session approved on device -> active", bool(active))
        await viewer.join(sid)
        try:
            track = await asyncio.wait_for(viewer.tracks[sid], 25)
            frames = []
            for _ in range(5):
                frames.append(await asyncio.wait_for(track.recv(), 10))
            if expect_video:
                f = frames[-1]
                check(f"{kind} WebRTC video frames received", f.width == 640 and f.height == 360, f"{f.width}x{f.height}, {len(frames)} frames")
            else:
                check(f"{kind} WebRTC audio frames received", frames[-1].sample_rate in (48000, 8000, 16000), f"{frames[-1].sample_rate} Hz")
        except Exception as exc:
            pc = viewer.pcs.get(sid)
            types = [m.get("type") for m in viewer.messages if m.get("session_id") == sid]
            check(f"{kind} WebRTC media received", False,
                  f"{exc!r} msgs={types} pc={pc and (pc.connectionState, pc.iceConnectionState, pc.signalingState)} "
                  f"device_msgs={[m.get('type') for m in dev.events if m.get('session_id') == sid]} "
                  f"device_pc={dev.pcs.get(sid) and (dev.pcs[sid].connectionState, dev.pcs[sid].signalingState)}")
        r = await api.post(f"/api/v1/sessions/{sid}/stop", json={"reason": "e2e done"}, headers=H)
        check(f"{kind} session stopped", r.json()["status"] == "stopped")
        stopped = await wait_for(lambda: _dev_got(dev, "session.stop", sid))
        check(f"device notified of {kind} stop", bool(stopped))
        pc = viewer.pcs.pop(sid, None)
        if pc:
            await pc.close()

    await media_session("screen", True)
    await media_session("camera", True)
    await media_session("microphone", False)

    print("== Device-initiated location session")
    await dev.start_own_session("location")
    loc = await wait_for(lambda: _any(viewer.messages, "location.update"), 20)
    check("location updates streamed to dashboard", bool(loc), loc and f"{loc['latitude']},{loc['longitude']}")
    sessions = (await api.get("/api/v1/sessions?status=active&session_type=location", headers=H)).json()
    if sessions:
        await api.post(f"/api/v1/sessions/{sessions[0]['id']}/stop", headers=H)
    pts = (await api.get(f"/api/v1/devices/{did}/locations", headers=H)).json()
    check("location points persisted", len(pts) >= 1, f"{len(pts)} points")

    print("== Diagnostics, media, simulations, audit")
    cmd = (await api.post(f"/api/v1/devices/{did}/commands", json={"action": "get_battery_status"}, headers=H)).json()
    done = await wait_for(lambda: _cmd_done(api, H, did, cmd["id"]))
    check("diagnostic command round-trip", bool(done), done and json.dumps(done["result"]))
    r = await api.post(f"/api/v1/devices/{did}/commands", json={"action": "shell rm -rf /"}, headers=H)
    check("arbitrary command rejected", r.status_code == 422)
    dh = {"Authorization": f"Bearer {dev.token}"}
    r = await api.post("/api/v1/media", headers=dh, files={"file": ("e2e.png", png(), "image/png")}, data={"source": "photo_picker"})
    check("user-selected media upload", r.status_code == 201, r.text[:80])
    mid = r.json().get("id")
    r = await api.get(f"/api/v1/media/{mid}/download", headers=H)
    check("authorized media download", r.status_code == 200 and r.content == png())
    r = await api.post("/api/v1/media", headers=dh, files={"file": ("x.png", b"MZ\x90\x00" * 10, "image/png")}, data={"source": "saf"})
    check("malicious upload rejected", r.status_code == 415)
    r = await api.post("/api/v1/simulations/reverse_shell/run", json={"device_id": did}, headers=H)
    check("attack simulation run", r.status_code == 200 and r.json()["simulated"] is True)
    r = await api.post("/api/v1/simulations/shell", json={"command": "id"}, headers=H)
    check("mock shell responds (no execution)", "untrusted_app" in r.json()["output"])
    audit = (await api.get("/api/v1/audit-logs?limit=500", headers=H)).json()
    actions = {a["action"] for a in audit["items"]}
    need = {"auth.login", "device.register", "session.create", "session.consent", "session.stop", "command.issue", "media.upload", "media.download"}
    check("audit trail complete", need <= actions, f"missing={sorted(need - actions)}")
    ov = (await api.get("/api/v1/stats/overview", headers=H)).json()
    check("overview stats", ov["total_devices"] >= 1 and ov["total_events"] > 0, f"events={ov['total_events']}")

    print("== Revocation / device isolation")
    r = await api.post(f"/api/v1/devices/{did}/revoke", headers=H)
    check("device revoked", r.json()["status"] == "revoked")
    await wait_for(lambda: _true(dev.revoked), 10)
    check("revoked device disconnected", dev.revoked)
    r = await api.post("/api/v1/devices/token", json={"device_id": did, "device_secret": dev.state["device_secret"]})
    check("revoked device cannot re-authenticate", r.status_code == 403)
    await api.delete(f"/api/v1/devices/{did}", headers=H)

    pump.cancel()
    runner.cancel()
    await ws.close()
    await api.aclose()
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    return 1 if failed else 0


async def _true(v):
    return v


async def _online(api, H, did):
    d = (await api.get(f"/api/v1/devices/{did}", headers=H)).json()
    return d if d["online"] and d["battery_level"] is not None else None


async def _status(api, H, sid, st):
    s = (await api.get(f"/api/v1/sessions/{sid}", headers=H)).json()
    return s if s["status"] == st else None


async def _cmd_done(api, H, did, cid):
    for c in (await api.get(f"/api/v1/devices/{did}/commands", headers=H)).json():
        if c["id"] == cid and c["status"] == "completed":
            return c
    return None


async def _any(msgs, t):
    return next((m for m in msgs if m.get("type") == t), None)


async def _dev_got(dev, t, sid):
    return any(m.get("type") == t and m.get("session_id") == sid for m in dev.events)


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
