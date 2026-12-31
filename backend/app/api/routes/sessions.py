"""Monitoring sessions (screen / camera / microphone / location) + ICE config."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Principal, current_principal, require_admin
from app.core.database import get_db
from app.core.ratelimit import client_ip
from app.models import Device, MonitoringSession, User
from app.schemas.api import SessionCreate, SessionOut, SessionStop
from app.services import sessions as svc
from app.services.audit import audit
from app.services.turn import ice_servers

router = APIRouter(tags=["sessions"])


@router.get("/sessions", response_model=list[SessionOut])
async def list_sessions(
    device_id: str | None = None,
    status_filter: str | None = Query(None, alias="status"),
    session_type: str | None = None,
    limit: int = Query(100, ge=1, le=500),
    principal: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
):
    q = select(MonitoringSession)
    if principal.device:  # devices only ever see their own sessions
        q = q.where(MonitoringSession.device_id == principal.device.id)
    elif device_id:
        q = q.where(MonitoringSession.device_id == device_id)
    if status_filter:
        q = q.where(MonitoringSession.status.in_(status_filter.split(",")))
    if session_type:
        q = q.where(MonitoringSession.session_type == session_type)
    return (await db.scalars(q.order_by(MonitoringSession.created_at.desc()).limit(limit))).unique().all()


@router.post("/sessions", response_model=SessionOut, status_code=201)
async def create_session(body: SessionCreate, request: Request, principal: Principal = Depends(current_principal),
                         db: AsyncSession = Depends(get_db)):
    if principal.user:
        if principal.user.role not in ("admin", "analyst"):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient role")
        if not body.device_id:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "device_id is required")
        device = await db.get(Device, body.device_id)
        if not device:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Device not found")
        sess = await svc.create_session(db, device, body.session_type, initiated_by="dashboard",
                                        requested_by=principal.user.username)
    else:
        assert principal.device
        if body.device_id and body.device_id != principal.device.id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Token does not belong to this device")
        sess = await svc.create_session(db, principal.device, body.session_type, initiated_by="device", requested_by=None)
    await audit(db, action="session.create", actor_type=principal.kind, actor_id=principal.label, target_type="session",
                target_id=sess.id, details={"type": body.session_type, "device_id": sess.device_id}, ip=client_ip(request))
    return sess


async def _load(db: AsyncSession, session_id: str, principal: Principal) -> MonitoringSession:
    sess = await db.get(MonitoringSession, session_id)
    if not sess or (principal.device and sess.device_id != principal.device.id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Session not found")
    return sess


@router.get("/sessions/{session_id}", response_model=SessionOut)
async def get_session(session_id: str, principal: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)):
    return await _load(db, session_id, principal)


@router.post("/sessions/{session_id}/stop", response_model=SessionOut)
async def stop_session(session_id: str, request: Request, body: SessionStop | None = None,
                       principal: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)):
    sess = await _load(db, session_id, principal)
    if principal.user and principal.user.role not in ("admin", "analyst"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient role")
    reason = (body.reason if body else None) or ("stopped on device" if principal.device else "stopped by operator")
    sess = await svc.finish(db, sess, new_status="stopped", reason=reason, stopped_by=principal.label,
                            notify_device=principal.user is not None)
    await audit(db, action="session.stop", actor_type=principal.kind, actor_id=principal.label, target_type="session",
                target_id=session_id, details={"reason": reason}, ip=client_ip(request))
    return sess


@router.post("/sessions/stop-all", response_model=list[SessionOut])
async def stop_all_sessions(request: Request, admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    open_sessions = (await db.scalars(select(MonitoringSession).where(MonitoringSession.status.in_(svc.OPEN_STATES)))).unique().all()
    for sess in open_sessions:
        await svc.finish(db, sess, new_status="stopped", reason="emergency stop (all sessions)", stopped_by=admin.username,
                         notify_device=True)
    await audit(db, action="session.stop_all", actor_type="user", actor_id=admin.username,
                details={"count": len(open_sessions)}, ip=client_ip(request))
    return open_sessions


@router.get("/webrtc/ice-servers")
async def get_ice_servers(principal: Principal = Depends(current_principal)):
    return ice_servers(principal.label)
