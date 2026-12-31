"""Consent-gated monitoring session state machine.

pending  --(device user taps Allow + OS consent)-->  active  --> stopped | expired | failed
pending  --(device user taps Deny / OS dialog cancelled)--> denied
pending  --(no answer within SESSION_CONSENT_SECONDS)--> expired

A dashboard can only *request* a session. Nothing is captured until the person
holding the phone approves it on the device (and, for screen capture, also in
Android's own MediaProjection dialog).
"""
from __future__ import annotations

import logging
from datetime import timedelta

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Device, MonitoringSession, utcnow
from app.schemas.api import SessionOut
from app.services.events import record_event
from app.websocket.manager import manager

log = logging.getLogger("sessions")

OPEN_STATES = ("pending", "active")
TERMINAL_STATES = ("stopped", "denied", "expired", "failed")

MITRE = {"screen": "T1513", "camera": "T1512", "microphone": "T1429", "location": "T1430"}


def _aware(dt):
    from datetime import timezone

    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


async def broadcast(sess: MonitoringSession) -> None:
    payload = SessionOut.model_validate(sess).model_dump(mode="json")
    await manager.to_dashboards({"type": "session.update", "session": payload})


async def create_session(
    db: AsyncSession, device: Device, session_type: str, *, initiated_by: str, requested_by: str | None
) -> MonitoringSession:
    settings = get_settings()
    if device.status != "authorized":
        raise HTTPException(status.HTTP_409_CONFLICT, "Device is not authorized")
    existing = await db.scalar(
        select(MonitoringSession).where(
            MonitoringSession.device_id == device.id,
            MonitoringSession.session_type == session_type,
            MonitoringSession.status.in_(OPEN_STATES),
        )
    )
    if existing:
        raise HTTPException(status.HTTP_409_CONFLICT, f"A {session_type} session is already {existing.status}")

    now = utcnow()
    if initiated_by == "dashboard":
        if not await manager.device_connected(device.id):
            raise HTTPException(status.HTTP_409_CONFLICT, "Device is not connected; open the app on the phone")
        sess = MonitoringSession(
            device_id=device.id,
            session_type=session_type,
            status="pending",
            initiated_by="dashboard",
            requested_by=requested_by,
            expires_at=now + timedelta(seconds=settings.session_consent_seconds),
        )
    else:
        # Started by the phone user from the app UI: consent is implicit in the tap,
        # but the device still reports `session.accept` once OS capture consent is given.
        sess = MonitoringSession(
            device_id=device.id,
            session_type=session_type,
            status="pending",
            initiated_by="device",
            requested_by=f"device:{device.lab_identifier}",
            expires_at=now + timedelta(seconds=settings.session_consent_seconds),
        )
    db.add(sess)
    await db.commit()
    await db.refresh(sess)

    await record_event(
        db,
        event_type="session.requested",
        device_id=device.id,
        session_id=sess.id,
        description=f"{session_type} session requested by {sess.requested_by} (awaiting on-device consent)",
        data={"session_type": session_type, "initiated_by": initiated_by},
    )
    if initiated_by == "dashboard":
        await manager.to_device(
            device.id,
            {
                "type": "session.request",
                "session_id": sess.id,
                "session_type": session_type,
                "requested_by": requested_by,
                "consent_deadline": sess.expires_at.isoformat(),
            },
        )
    await broadcast(sess)
    return sess


async def accept(db: AsyncSession, sess: MonitoringSession) -> MonitoringSession:
    if sess.status != "pending":
        raise ValueError(f"cannot accept session in state {sess.status}")
    now = utcnow()
    sess.status = "active"
    sess.started_at = now
    sess.expires_at = now + timedelta(minutes=get_settings().session_max_minutes)
    await db.commit()
    await record_event(
        db,
        event_type="session.started",
        device_id=sess.device_id,
        session_id=sess.id,
        description=f"{sess.session_type} session approved on device and started",
        data={"session_type": sess.session_type},
        mitre_technique=MITRE.get(sess.session_type),
    )
    await broadcast(sess)
    return sess


async def finish(
    db: AsyncSession,
    sess: MonitoringSession,
    *,
    new_status: str,
    reason: str,
    stopped_by: str,
    notify_device: bool,
) -> MonitoringSession:
    if sess.status in TERMINAL_STATES:
        return sess
    sess.status = new_status
    sess.ended_at = utcnow()
    sess.end_reason = reason[:120]
    sess.stopped_by = stopped_by[:64]
    await db.commit()
    etype = {"stopped": "session.stopped", "denied": "session.denied", "expired": "session.expired"}.get(
        new_status, "session.failed"
    )
    await record_event(
        db,
        event_type=etype,
        device_id=sess.device_id,
        session_id=sess.id,
        description=f"{sess.session_type} session {new_status}: {reason}",
        data={"session_type": sess.session_type, "stopped_by": stopped_by},
    )
    await manager.clear_viewer(sess.id)
    if notify_device:
        await manager.to_device(sess.device_id, {"type": "session.stop", "session_id": sess.id, "reason": reason})
    await broadcast(sess)
    return sess


async def expire_due(db: AsyncSession) -> int:
    now = utcnow()
    rows = (await db.scalars(select(MonitoringSession).where(MonitoringSession.status.in_(OPEN_STATES)))).all()
    n = 0
    for sess in rows:
        if _aware(sess.expires_at) <= now:
            reason = "no consent response" if sess.status == "pending" else "maximum session duration reached"
            await finish(db, sess, new_status="expired", reason=reason, stopped_by="system", notify_device=True)
            n += 1
    return n
