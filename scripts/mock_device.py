#!/usr/bin/env python3
"""Mock Android device for the Android Security Lab.

Speaks exactly the same protocol as the real Android app (REST + WSS + WebRTC)
so the whole system can be demonstrated and integration-tested before a physical
phone is available.

Consent is still required: when the dashboard requests a session you are asked
in this terminal ("Allow? [y/N]") - just like the phone's Allow/Deny dialog. Use
--auto-consent only for unattended automated tests.

Streams are SYNTHETIC: an animated colour-bar test pattern (screen/camera), a
440 Hz tone (microphone) and a fake GPS track (location).

  scripts/.venv/bin/python scripts/mock_device.py --server https://localhost:8443 --ca caddy-local-root.crt --enroll ENR-XXXX
"""
from __future__ import annotations

import argparse
import asyncio
import fractions
import json
import logging
import math
import os
import platform
import random
import ssl
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import websockets
from aiortc import (
    AudioStreamTrack,
    RTCConfiguration,
    RTCIceServer,
    RTCPeerConnection,
    RTCSessionDescription,
    VideoStreamTrack,
)
from aiortc.sdp import candidate_from_sdp
from av import AudioFrame, VideoFrame

log = logging.getLogger("mock-device")


# ----------------------------------------------------------------------------- synthetic media
class TestPatternTrack(VideoStreamTrack):
    """Animated SMPTE-like colour bars with a moving marker (synthetic screen/camera)."""

    def __init__(self, label: str, width: int = 640, height: int = 360):
        super().__init__()
        self.label, self.w, self.h = label, width, height
        colors = [(192, 192, 192), (192, 192, 0), (0, 192, 192), (0, 192, 0), (192, 0, 192), (192, 0, 0), (0, 0, 192)]
        bar = width // len(colors)
        self.base = np.zeros((height, width, 3), dtype=np.uint8)
        for i, c in enumerate(colors):
            self.base[:, i * bar:(i + 1) * bar] = c
        self.frames = 0

    async def recv(self) -> VideoFrame:
        pts, time_base = await self.next_timestamp()
        img = self.base.copy()
        x = int((self.frames * 6) % (self.w - 40))
        img[self.h - 60:self.h - 20, x:x + 40] = (255, 255, 255)
        img[10:30, 10:10 + (self.frames % 200)] = (255, 0, 0) if self.label == "camera" else (0, 0, 255)
        self.frames += 1
        frame = VideoFrame.from_ndarray(img, format="rgb24")
        frame.pts, frame.time_base = pts, time_base
        return frame


class ToneTrack(AudioStreamTrack):
    def __init__(self, freq: float = 440.0, rate: int = 48000):
        super().__init__()
        self.freq, self.rate, self.t = freq, rate, 0

    async def recv(self) -> AudioFrame:
        samples = 960
        if not hasattr(self, "_start"):
            self._start = time.time()
        wait = self._start + (self.t / self.rate) - time.time()
        if wait > 0:
            await asyncio.sleep(wait)
        n = np.arange(self.t, self.t + samples)
        data = (0.2 * 32767 * np.sin(2 * math.pi * self.freq * n / self.rate)).astype(np.int16).reshape(1, -1)
        frame = AudioFrame.from_ndarray(data, format="s16", layout="mono")
        frame.sample_rate = self.rate
        frame.pts = self.t
        frame.time_base = fractions.Fraction(1, self.rate)
        self.t += samples
        return frame


# ----------------------------------------------------------------------------- device
class DeviceRevoked(Exception):
    pass


class MockDevice:
    def __init__(self, server: str, state_file: Path, insecure: bool, auto_consent: bool, interactive: bool = True,
                 ca_file: str | None = None):
        self.server = server.rstrip("/")
        self.state_file = state_file
        # Prefer verifying against the lab CA (--ca); --insecure is a last resort for throwaway local tests.
        self.ca_file = ca_file
        self.verify: Any = ssl.create_default_context(cafile=ca_file) if ca_file else (False if insecure else True)
        self.auto_consent = auto_consent
        self.interactive = interactive
        self.state: dict[str, Any] = json.loads(state_file.read_text()) if state_file.exists() else {}
        self.token: str | None = None
        self.ws: Any = None
        self.sessions: dict[str, dict[str, Any]] = {}
        self.pcs: dict[str, RTCPeerConnection] = {}
        self.tasks: dict[str, asyncio.Task] = {}
        self.permissions = {
            "camera": "granted", "microphone": "granted", "location_fine": "granted",
            "location_coarse": "granted", "notifications": "granted", "read_media_visual_user_selected": "granted",
        }
        self.battery = random.randint(55, 95)
        self.events: list[dict[str, Any]] = []  # for tests
        self.connected = asyncio.Event()
        self.revoked = False

    @property
    def device_id(self) -> str:
        return self.state["device_id"]

    def http(self) -> httpx.AsyncClient:
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        return httpx.AsyncClient(base_url=self.server, verify=self.verify, headers=headers, timeout=15)

    # --------------------------------------------------------------- auth
    async def register(self, enrollment: str) -> None:
        lab_id = "LAB-MOCK" + uuid.uuid4().hex[:6].upper()
        async with self.http() as c:
            r = await c.post("/api/v1/devices/register", json={
                "enrollment_token": enrollment, "lab_identifier": lab_id, "display_name": "Mock device (synthetic)",
                "manufacturer": "CyberLab", "model": "MockPhone", "android_version": "15", "sdk_int": 35, "app_version": "1.0.0-mock",
            })
            r.raise_for_status()
            body = r.json()
        self.state = {"device_id": body["device_id"], "device_secret": body["device_secret"], "lab_identifier": lab_id}
        self.state_file.write_text(json.dumps(self.state))
        os.chmod(self.state_file, 0o600)
        self.token = body["access_token"]
        log.info("registered as %s (%s)", lab_id, self.device_id)

    async def authenticate(self) -> None:
        async with self.http() as c:
            r = await c.post("/api/v1/devices/token", json={"device_id": self.device_id, "device_secret": self.state["device_secret"]})
            r.raise_for_status()
            self.token = r.json()["access_token"]

    # --------------------------------------------------------------- telemetry
    def heartbeat_body(self) -> dict[str, Any]:
        self.battery = max(5, self.battery - random.choice([0, 0, 1]))
        return {
            "battery_level": self.battery, "charging": False, "network_type": "wifi",
            "storage_free_bytes": 23 * 1024**3, "storage_total_bytes": 128 * 1024**3,
            "app_version": "1.0.0-mock", "permissions": self.permissions,
            "extra": {"app_state": "foreground", "host": platform.node()[:30], "mock": True},
        }

    async def rest_heartbeat(self) -> None:
        async with self.http() as c:
            r = await c.post(f"/api/v1/devices/{self.device_id}/heartbeat", json=self.heartbeat_body())
            if r.status_code == 401:
                await self.authenticate()
            r.raise_for_status()

    async def send(self, msg: dict[str, Any]) -> None:
        if self.ws:
            await self.ws.send(json.dumps(msg))

    # --------------------------------------------------------------- main loop
    async def run(self) -> None:
        backoff = 1
        while True:
            try:
                await self.authenticate()
                await self.rest_heartbeat()
                url = self.server.replace("https://", "wss://").replace("http://", "ws://") + f"/ws/devices/{self.device_id}"
                ssl_ctx = None
                if url.startswith("wss://"):
                    ssl_ctx = ssl.create_default_context(cafile=self.ca_file) if self.ca_file else ssl.create_default_context()
                    if self.verify is False:
                        ssl_ctx.check_hostname = False
                        ssl_ctx.verify_mode = ssl.CERT_NONE
                async with websockets.connect(url, additional_headers={"Authorization": f"Bearer {self.token}"},
                                              ssl=ssl_ctx, max_size=2**20) as ws:
                    self.ws = ws
                    self.connected.set()
                    backoff = 1
                    log.info("connected to %s", url)
                    hb = asyncio.create_task(self._ws_heartbeat())
                    try:
                        async for raw in ws:
                            await self.handle(json.loads(raw))
                    finally:
                        hb.cancel()
                        self.ws = None
                        self.connected.clear()
            except asyncio.CancelledError:
                raise
            except DeviceRevoked:
                self.revoked = True
                return
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 403:
                    log.error("server says this device is revoked")
                    self.revoked = True
                    return
                log.warning("http error %s; retrying in %ss", exc.response.status_code, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30)
            except Exception as exc:
                log.warning("connection lost (%s); reconnecting in %ss", exc, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30)

    async def _ws_heartbeat(self) -> None:
        while True:
            await self.send({"type": "heartbeat", "data": self.heartbeat_body()})
            await asyncio.sleep(15)

    async def consent(self, session_type: str, requested_by: str) -> bool:
        if self.auto_consent:
            log.info("AUTO-CONSENT (test mode): allowing %s session requested by %s", session_type, requested_by)
            return True
        if not self.interactive:
            return False
        prompt = f"\n>>> {requested_by} requests a {session_type.upper()} session. Allow? [y/N] "
        answer = await asyncio.get_running_loop().run_in_executor(None, lambda: input(prompt))
        return answer.strip().lower() in ("y", "yes")

    async def handle(self, msg: dict[str, Any]) -> None:
        t = msg.get("type")
        self.events.append(msg)
        if t == "session.request":
            sid = msg["session_id"]
            await self.send({"type": "event", "data": {"event_type": "session.consent_shown", "description": "Consent prompt shown", "session_id": sid}})
            if await self.consent(msg["session_type"], msg.get("requested_by") or "?"):
                self.sessions[sid] = {"type": msg["session_type"]}
                await self.send({"type": "session.accept", "session_id": sid})
            else:
                await self.send({"type": "session.deny", "session_id": sid, "reason": "denied on mock device"})
        elif t == "session.active":
            s = msg["session"]
            self.sessions[s["id"]] = {"type": s["session_type"]}
            log.info("session %s ACTIVE (%s) - visible indicator would be shown on a phone", s["id"][:8], s["session_type"])
            if s["session_type"] == "location":
                self.tasks[s["id"]] = asyncio.create_task(self._location(s["id"]))
        elif t == "webrtc.viewer_joined":
            await self._offer(msg["session_id"])
        elif t == "webrtc.answer":
            pc = self.pcs.get(msg["session_id"])
            if pc:
                await pc.setRemoteDescription(RTCSessionDescription(sdp=msg["sdp"], type="answer"))
        elif t == "webrtc.ice":
            pc = self.pcs.get(msg["session_id"])
            cand = msg.get("candidate") or {}
            if pc and cand.get("candidate"):
                try:
                    c = candidate_from_sdp(cand["candidate"].split(":", 1)[1])
                    c.sdpMid, c.sdpMLineIndex = cand.get("sdpMid"), cand.get("sdpMLineIndex")
                    await pc.addIceCandidate(c)
                except Exception:
                    pass
        elif t in ("session.stop",):
            await self._teardown(msg["session_id"])
            log.info("session %s stopped: %s", msg["session_id"][:8], msg.get("reason"))
        elif t == "command":
            await self.send({"type": "command.result", "command_id": msg["command_id"], "ok": True, "result": self._diag(msg["action"])})
        elif t == "session.created":
            s = msg["session"]
            # device-initiated: the user already tapped Start in the app, and OS consent was granted
            self.sessions[s["id"]] = {"type": s["session_type"]}
            await self.send({"type": "session.accept", "session_id": s["id"]})
        elif t == "device.revoked":
            log.error("device authorization revoked by administrator - stopping")
            raise DeviceRevoked()

    def _diag(self, action: str) -> dict[str, Any]:
        return {
            "get_android_version": {"release": "15", "sdk_int": 35, "security_patch": "2026-10-05 (mock)"},
            "get_battery_status": {"level": self.battery, "charging": False, "health": "good"},
            "get_storage_status": {"free_bytes": 23 * 1024**3, "total_bytes": 128 * 1024**3},
            "get_device_model": {"manufacturer": "CyberLab", "model": "MockPhone"},
            "get_network_info": {"transport": "wifi", "validated": True, "metered": False},
            "check_app_status": {"version": "1.0.0-mock", "foreground": True, "active_sessions": list(self.sessions)},
        }.get(action, {"error": "unknown action"})

    async def _ice_servers(self) -> list[RTCIceServer]:
        async with self.http() as c:
            r = await c.get("/api/v1/webrtc/ice-servers")
            r.raise_for_status()
        out = []
        for s in r.json()["ice_servers"]:
            out.append(RTCIceServer(urls=s["urls"], username=s.get("username"), credential=s.get("credential")))
        return out

    async def _offer(self, sid: str) -> None:
        sess = self.sessions.get(sid)
        if not sess or sess["type"] == "location":
            return
        old = self.pcs.pop(sid, None)
        if old:
            await old.close()
        pc = RTCPeerConnection(RTCConfiguration(iceServers=await self._ice_servers()))
        self.pcs[sid] = pc
        if sess["type"] == "microphone":
            pc.addTrack(ToneTrack())
        else:
            pc.addTrack(TestPatternTrack(sess["type"]))

        @pc.on("connectionstatechange")
        async def _state() -> None:
            log.info("webrtc %s: %s", sid[:8], pc.connectionState)
            if pc.connectionState == "connected":
                await self.send({"type": "event", "data": {"event_type": "webrtc.connected", "description": f"WebRTC {sess['type']} stream connected", "session_id": sid}})

        await pc.setLocalDescription(await pc.createOffer())  # aiortc gathers ICE before returning
        await self.send({"type": "webrtc.offer", "session_id": sid, "sdp": pc.localDescription.sdp})

    async def _location(self, sid: str) -> None:
        lat, lon = 51.5079, -0.0877  # synthetic
        while sid in self.sessions:
            lat += random.uniform(-0.0003, 0.0004)
            lon += random.uniform(-0.0003, 0.0004)
            await self.send({"type": "location", "session_id": sid, "latitude": round(lat, 6), "longitude": round(lon, 6), "accuracy_m": 8.0})
            await asyncio.sleep(3)

    async def _teardown(self, sid: str) -> None:
        self.sessions.pop(sid, None)
        task = self.tasks.pop(sid, None)
        if task:
            task.cancel()
        pc = self.pcs.pop(sid, None)
        if pc:
            await pc.close()

    async def start_own_session(self, session_type: str) -> None:
        """Equivalent of the phone user tapping 'Start' inside the app."""
        await self.send({"type": "session.start", "session_type": session_type, "client_ref": uuid.uuid4().hex[:8]})


async def amain() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--server", default="https://localhost:8443")
    ap.add_argument("--enroll", help="enrollment code from Settings → Device authorization (first run only)")
    ap.add_argument("--state", default=str(Path.home() / ".cyberlab-mock-device.json"))
    ap.add_argument("--ca", help="CA bundle to verify the server (e.g. caddy-local-root.crt from scripts/caddy-root-ca.sh)")
    ap.add_argument("--insecure", action="store_true", help="skip TLS verification - avoid; prefer --ca")
    ap.add_argument("--auto-consent", action="store_true", help="UNATTENDED TESTS ONLY: approve session requests automatically")
    ap.add_argument("--start", choices=["screen", "camera", "microphone", "location"], help="start a device-initiated session")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    dev = MockDevice(args.server, Path(args.state), args.insecure, args.auto_consent, ca_file=args.ca)
    if not dev.state:
        if not args.enroll:
            ap.error("first run requires --enroll <code>")
        await dev.register(args.enroll)
    runner = asyncio.create_task(dev.run())
    if args.start:
        await dev.connected.wait()
        await dev.start_own_session(args.start)
    await runner


if __name__ == "__main__":
    try:
        asyncio.run(amain())
    except KeyboardInterrupt:
        pass
