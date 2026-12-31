"""WebSocket endpoints: /ws/devices/{device_id} and /ws/dashboard.

Authentication happens BEFORE accept():
  * single-use ticket (?ticket=..., from POST /api/v1/auth/ws-ticket), or
  * `Authorization: Bearer <jwt>` header (native clients such as the Android app).
Every inbound frame is size-checked, rate-limited and schema-validated; signaling
is only relayed between the device that owns an ACTIVE session and the single
dashboard connection that joined it as viewer.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any
from urllib.parse import urlparse

import jwt
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status
from pydantic import ValidationError
from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import sessionmaker
from app.core.redis import get_redis
from app.core.security import decode_token
from app.models import Command, Device, LocationPoint, MonitoringSession, User
from app.schemas.api import SessionOut
from app.services import sessions as session_svc
from app.services.audit import audit
from app.services.devices import apply_heartbeat, mark_present
from app.services.events import DEVICE_ALLOWED_EVENTS, record_event
from app.websocket.manager import DashboardConn, manager
from app.websocket import protocol as P

log = logging.getLogger("ws")
router = APIRouter()

RATE_WINDOW = 10.0
RATE_MAX = 200
MAX_VIOLATIONS = 20


class _Bucket:
    def __init__(self) -> None:
        self.start = time.monotonic()
        self.count = 0
        self.violations = 0

    def allow(self) -> bool:
        now = time.monotonic()
        if now - self.start > RATE_WINDOW:
            self.start, self.count = now, 0
        self.count += 1
        return self.count <= RATE_MAX


async def _ticket_claims(ticket: str) -> dict[str, Any] | None:
    r = get_redis()
    key = f"wsticket:{ticket}"
    raw = await r.getdel(key)  # single use: atomically fetch + delete
    if raw is None:
        return None
    return json.loads(raw)


async def _authenticate(ws: WebSocket, expected_kind: str) -> dict[str, Any] | None:
    ticket = ws.query_params.get("ticket")
    if ticket:
        data = await _ticket_claims(ticket[:128])
        if data and data.get("kind") == expected_kind:
            return data
        return None
    auth = ws.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        try:
            claims = decode_token(auth[7:].strip())
        except jwt.PyJWTError:
            return None
        if await get_redis().exists(f"revoked:{claims['jti']}"):
            return None
        if claims.get("typ") == expected_kind:
            return {"kind": expected_kind, "sub": claims["sub"], "ver": claims["ver"]}
    return None


def _origin_ok(ws: WebSocket) -> bool:
    origin = ws.headers.get("origin")
    if not origin:  # native clients
        return True
    if origin in get_settings().cors_origin_list:
        return True
    return urlparse(origin).netloc == ws.headers.get("host")


async def _recv(ws: WebSocket, bucket: _Bucket, adapter) -> Any | None:
    raw = await ws.receive_text()
    if len(raw.encode()) > P.MAX_MESSAGE_BYTES:
        bucket.violations += 1
        await ws.send_json({"type": "error", "error": "message too large"})
        return None
    if not bucket.allow():
        bucket.violations += 1
        await ws.send_json({"type": "error", "error": "rate limited"})
        return None
    try:
        return adapter.validate_json(raw)
    except ValidationError as exc:
        bucket.violations += 1
        await ws.send_json({"type": "error", "error": "invalid message", "detail": exc.errors(include_url=False)[:3]})
        return None


# =========================================================================== device
@router.websocket("/ws/devices/{device_id}")
async def device_ws(ws: WebSocket, device_id: str) -> None:
    claims = await _authenticate(ws, "device")
    if not claims or claims["sub"] != device_id:
        await ws.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    async with sessionmaker()() as db:
        device = await db.get(Device, device_id)
        if not device or device.token_version != claims["ver"] or device.status != "authorized":
            await ws.close(code=status.WS_1008_POLICY_VIOLATION)
            return
        label = device.lab_identifier
    await ws.accept()
    await manager.register_device(device_id, ws)
    bucket = _Bucket()
    log.info("device connected", extra={"device": label})
    try:
        async with sessionmaker()() as db:
            device = await db.get(Device, device_id)
            await mark_present(db, device)
            pending_cmds = (await db.scalars(select(Command).where(
                Command.device_id == device_id, Command.status.in_(("queued", "sent"))))).all()
            pending_sessions = (await db.scalars(select(MonitoringSession).where(
                MonitoringSession.device_id == device_id, MonitoringSession.status.in_(session_svc.OPEN_STATES)))).unique().all()
            for c in pending_cmds:
                c.status = "sent"
            await db.commit()
        await ws.send_json({
            "type": "hello",
            "device_id": device_id,
            "server_time": time.time(),
            "sessions": [SessionOut.model_validate(s).model_dump(mode="json") for s in pending_sessions],
        })
        for c in pending_cmds:
            await ws.send_json({"type": "command", "command_id": c.id, "action": c.action})
        for s in pending_sessions:
            if s.status == "pending" and s.initiated_by == "dashboard":
                await ws.send_json({"type": "session.request", "session_id": s.id, "session_type": s.session_type,
                                    "requested_by": s.requested_by, "consent_deadline": s.expires_at.isoformat()})

        while True:
            msg = await _recv(ws, bucket, P.DeviceMessage)
            if bucket.violations >= MAX_VIOLATIONS:
                await _violation(device_id, label, "too many invalid messages")
                await ws.close(code=status.WS_1008_POLICY_VIOLATION)
                return
            if msg is None:
                continue
            await manager.touch_device(device_id)
            async with sessionmaker()() as db:
                device = await db.get(Device, device_id)
                if not device or device.status != "authorized":
                    await ws.close(code=status.WS_1008_POLICY_VIOLATION)
                    return
                ok = await _handle_device(ws, db, device, msg)
                if not ok:
                    bucket.violations += 1
    except WebSocketDisconnect:
        pass
    except Exception:
        log.exception("device ws error", extra={"device": label})
    finally:
        await manager.unregister_device(device_id, ws)
        log.info("device disconnected", extra={"device": label})


async def _violation(device_id: str | None, label: str, reason: str) -> None:
    async with sessionmaker()() as db:
        await record_event(db, event_type="ws.protocol_violation", device_id=device_id,
                           description=f"WebSocket protocol violation by {label}: {reason}")


async def _own_session(db, device: Device, session_id: str, *, states=("active",)) -> MonitoringSession | None:
    sess = await db.get(MonitoringSession, session_id)
    if not sess or sess.device_id != device.id or sess.status not in states:
        return None
    return sess


async def _handle_device(ws: WebSocket, db, device: Device, msg) -> bool:
    t = msg.type
    if t == "ping":
        await ws.send_json({"type": "pong", "server_time": time.time()})
    elif t == "heartbeat":
        await apply_heartbeat(db, device, msg.data, None)
    elif t == "event":
        if msg.data.event_type not in DEVICE_ALLOWED_EVENTS:
            await ws.send_json({"type": "error", "error": "event_type not permitted"})
            return False
        if msg.data.session_id and not await _own_session(db, device, msg.data.session_id,
                                                          states=session_svc.OPEN_STATES + session_svc.TERMINAL_STATES):
            return False
        await record_event(db, event_type=msg.data.event_type, description=msg.data.description, device_id=device.id,
                           session_id=msg.data.session_id, data=msg.data.data, source="device")
    elif t == "session.start":
        try:
            sess = await session_svc.create_session(db, device, msg.session_type, initiated_by="device", requested_by=None)
        except Exception as exc:  # HTTPException from service
            await ws.send_json({"type": "session.error", "client_ref": msg.client_ref, "error": getattr(exc, "detail", str(exc))})
            return True
        await audit(db, action="session.create", actor_type="device", actor_id=device.lab_identifier,
                    target_type="session", target_id=sess.id, details={"type": sess.session_type})
        await ws.send_json({"type": "session.created", "client_ref": msg.client_ref,
                            "session": SessionOut.model_validate(sess).model_dump(mode="json")})
    elif t == "session.accept":
        sess = await _own_session(db, device, msg.session_id, states=("pending",))
        if not sess:
            await ws.send_json({"type": "session.error", "session_id": msg.session_id, "error": "session not pending"})
            return False
        await session_svc.accept(db, sess)
        await audit(db, action="session.consent", actor_type="device", actor_id=device.lab_identifier,
                    target_type="session", target_id=sess.id, details={"decision": "allow"})
        await ws.send_json({"type": "session.active", "session": SessionOut.model_validate(sess).model_dump(mode="json")})
        viewer = await manager.get_viewer(sess.id)
        if viewer:
            await manager.to_device(device.id, {"type": "webrtc.viewer_joined", "session_id": sess.id})
    elif t == "session.deny":
        sess = await _own_session(db, device, msg.session_id, states=("pending",))
        if not sess:
            return False
        await session_svc.finish(db, sess, new_status="denied", reason=msg.reason, stopped_by=f"device:{device.lab_identifier}",
                                 notify_device=False)
        await audit(db, action="session.consent", actor_type="device", actor_id=device.lab_identifier,
                    target_type="session", target_id=sess.id, details={"decision": "deny", "reason": msg.reason})
    elif t == "session.stop":
        sess = await _own_session(db, device, msg.session_id, states=session_svc.OPEN_STATES)
        if not sess:
            return True  # idempotent
        await session_svc.finish(db, sess, new_status="stopped", reason=msg.reason, stopped_by=f"device:{device.lab_identifier}",
                                 notify_device=False)
    elif t in ("webrtc.offer", "webrtc.ice"):
        sess = await _own_session(db, device, msg.session_id)
        if not sess:
            return False
        viewer = await manager.get_viewer(sess.id)
        if not viewer:
            return True  # nobody watching yet; device will re-offer on viewer_joined
        payload = msg.model_dump(mode="json")
        await manager.to_dashboard_conn(viewer, payload)
    elif t == "command.result":
        from app.api.routes.devices import complete_command

        try:
            await complete_command(db, device, msg.command_id, msg.ok, msg.result)
        except Exception:
            return False
    elif t == "location":
        sess = await _own_session(db, device, msg.session_id)
        if not sess or sess.session_type != "location":
            return False
        first = not await db.scalar(select(LocationPoint.id).where(LocationPoint.session_id == sess.id).limit(1))
        pt = LocationPoint(device_id=device.id, session_id=sess.id, latitude=msg.latitude, longitude=msg.longitude,
                           accuracy_m=msg.accuracy_m)
        db.add(pt)
        await db.commit()
        await db.refresh(pt)
        if first:
            await record_event(db, event_type="location.first_fix", device_id=device.id, session_id=sess.id,
                               description=f"First location fix received from {device.lab_identifier}",
                               mitre_technique="T1430")
        await manager.to_dashboards({"type": "location.update", "device_id": device.id, "session_id": sess.id,
                                     "latitude": pt.latitude, "longitude": pt.longitude, "accuracy_m": pt.accuracy_m,
                                     "recorded_at": pt.recorded_at.isoformat()})
    return True


# =========================================================================== dashboard
@router.websocket("/ws/dashboard")
async def dashboard_ws(ws: WebSocket) -> None:
    if not _origin_ok(ws):
        await ws.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    claims = await _authenticate(ws, "user")
    if not claims:
        await ws.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    async with sessionmaker()() as db:
        user = await db.get(User, claims["sub"])
        if not user or not user.is_active or user.token_version != claims["ver"]:
            await ws.close(code=status.WS_1008_POLICY_VIOLATION)
            return
        username, role = user.username, user.role
    await ws.accept()
    conn = DashboardConn(ws=ws, username=username, role=role)
    manager.register_dashboard(conn)
    bucket = _Bucket()
    await ws.send_json({"type": "hello", "conn_id": conn.conn_id, "user": username, "role": role})
    try:
        while True:
            msg = await _recv(ws, bucket, P.DashboardMessage)
            if bucket.violations >= MAX_VIOLATIONS:
                await ws.close(code=status.WS_1008_POLICY_VIOLATION)
                return
            if msg is None:
                continue
            if msg.type == "ping":
                await ws.send_json({"type": "pong", "server_time": time.time()})
                continue
            if role == "viewer" and msg.type != "ping":
                # viewers may watch the event stream but not join media sessions
                await ws.send_json({"type": "error", "error": "insufficient role for media sessions"})
                continue
            async with sessionmaker()() as db:
                sess = await db.get(MonitoringSession, msg.session_id)
                if not sess or sess.status != "active":
                    await ws.send_json({"type": "webrtc.error", "session_id": msg.session_id, "error": "session not active"})
                    continue
                device_id = sess.device_id
            if msg.type == "webrtc.join":
                await manager.set_viewer(msg.session_id, conn.conn_id)
                await manager.to_device(device_id, {"type": "webrtc.viewer_joined", "session_id": msg.session_id})
                await ws.send_json({"type": "webrtc.joined", "session_id": msg.session_id})
                continue
            if await manager.get_viewer(msg.session_id) != conn.conn_id:
                await ws.send_json({"type": "webrtc.error", "session_id": msg.session_id, "error": "not the session viewer"})
                continue
            if msg.type == "webrtc.leave":
                await manager.clear_viewer(msg.session_id)
                await manager.to_device(device_id, {"type": "webrtc.viewer_left", "session_id": msg.session_id})
            else:
                await manager.to_device(device_id, msg.model_dump(mode="json"))
    except WebSocketDisconnect:
        pass
    except Exception:
        log.exception("dashboard ws error")
    finally:
        await manager.unregister_dashboard(conn.conn_id)
