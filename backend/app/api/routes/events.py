"""Security events, alerts, audit logs and overview statistics."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import current_device, require_admin, require_any_user, require_operator
from app.core.database import get_db
from app.models import Alert, AuditLog, Device, Event, MonitoringSession, User, utcnow
from app.schemas.api import AlertOut, AuditOut, EventCreate, EventOut, Page
from app.services.audit import audit
from app.services.events import DEVICE_ALLOWED_EVENTS, record_event
from app.core.ratelimit import client_ip

router = APIRouter(tags=["events"])


@router.get("/events", response_model=Page)
async def list_events(
    device_id: str | None = None,
    severity: str | None = None,
    event_type: str | None = None,
    session_id: str | None = None,
    simulated: bool | None = None,
    since: datetime | None = None,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    _: User = Depends(require_any_user),
    db: AsyncSession = Depends(get_db),
):
    q = select(Event)
    if device_id:
        q = q.where(Event.device_id == device_id)
    if severity:
        q = q.where(Event.severity.in_(severity.split(",")))
    if event_type:
        q = q.where(Event.event_type.startswith(event_type))
    if session_id:
        q = q.where(Event.session_id == session_id)
    if simulated is not None:
        q = q.where(Event.simulated == simulated)
    if since:
        q = q.where(Event.created_at >= since)
    total = await db.scalar(select(func.count()).select_from(q.subquery()))
    rows = (await db.scalars(q.order_by(Event.created_at.desc()).offset(offset).limit(limit))).all()
    return Page(total=total or 0, items=[EventOut.model_validate(r) for r in rows])


@router.post("/events", response_model=EventOut, status_code=201)
async def submit_device_event(body: EventCreate, device: Device = Depends(current_device), db: AsyncSession = Depends(get_db)):
    """Device-submitted events: type allow-list, server-assigned severity, size-capped data."""
    if body.event_type not in DEVICE_ALLOWED_EVENTS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "event_type not permitted for devices")
    if body.session_id:
        sess = await db.get(MonitoringSession, body.session_id)
        if not sess or sess.device_id != device.id:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "unknown session_id")
    return await record_event(db, event_type=body.event_type, description=body.description, device_id=device.id,
                              session_id=body.session_id, data=body.data, source="device")


@router.get("/alerts", response_model=list[AlertOut])
async def list_alerts(status_filter: str | None = Query(None, alias="status"), limit: int = Query(100, ge=1, le=500),
                      _: User = Depends(require_any_user), db: AsyncSession = Depends(get_db)):
    q = select(Alert)
    if status_filter:
        q = q.where(Alert.status.in_(status_filter.split(",")))
    return (await db.scalars(q.order_by(Alert.created_at.desc()).limit(limit))).all()


@router.post("/alerts/{alert_id}/ack", response_model=AlertOut)
async def ack_alert(alert_id: str, request: Request, user: User = Depends(require_operator), db: AsyncSession = Depends(get_db)):
    alert = await db.get(Alert, alert_id)
    if not alert:
        raise HTTPException(404, "Alert not found")
    alert.status = "acknowledged"
    alert.acknowledged_by = user.username
    alert.acknowledged_at = utcnow()
    await db.commit()
    await audit(db, action="alert.ack", actor_type="user", actor_id=user.username, target_type="alert", target_id=alert_id,
                ip=client_ip(request))
    return alert


@router.get("/audit-logs", response_model=Page)
async def audit_logs(action: str | None = None, actor: str | None = None, limit: int = Query(100, ge=1, le=1000),
                     offset: int = Query(0, ge=0), _: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    q = select(AuditLog)
    if action:
        q = q.where(AuditLog.action.startswith(action))
    if actor:
        q = q.where(AuditLog.actor_id == actor)
    total = await db.scalar(select(func.count()).select_from(q.subquery()))
    rows = (await db.scalars(q.order_by(AuditLog.id.desc()).offset(offset).limit(limit))).all()
    return Page(total=total or 0, items=[AuditOut.model_validate(r) for r in rows])


@router.get("/stats/overview")
async def overview(_: User = Depends(require_any_user), db: AsyncSession = Depends(get_db)):
    from app.services.devices import is_online

    devices = (await db.scalars(select(Device))).all()
    online = [d.id for d in devices if await is_online(d.id)]
    active_sessions = (await db.scalars(select(MonitoringSession).where(MonitoringSession.status == "active"))).unique().all()
    total_events = await db.scalar(select(func.count()).select_from(Event)) or 0
    open_high = await db.scalar(select(func.count()).select_from(Alert).where(
        Alert.status == "open", Alert.severity.in_(("high", "critical")))) or 0
    since = utcnow() - timedelta(hours=24)
    recent = (await db.scalars(select(Event).where(Event.created_at >= since).order_by(Event.created_at.desc()).limit(5000))).all()

    def _hour(dt: datetime) -> str:
        dt = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:00")

    now = utcnow()
    buckets = {(now - timedelta(hours=h)).strftime("%Y-%m-%dT%H:00"): {"info": 0, "low": 0, "medium": 0, "high": 0, "critical": 0}
               for h in range(23, -1, -1)}
    for e in recent:
        b = buckets.get(_hour(e.created_at))
        if b is not None:
            b[e.severity] = b.get(e.severity, 0) + 1
    sev = Counter(e.severity for e in recent)
    types = Counter(e.event_type.split(".")[0] for e in recent)
    return {
        "total_devices": len(devices),
        "online_devices": len(online),
        "online_device_ids": online,
        "active_sessions": len(active_sessions),
        "active_by_type": dict(Counter(s.session_type for s in active_sessions)),
        "total_events": total_events,
        "open_high_alerts": open_high,
        "events_timeline": [{"hour": k[11:16], **v} for k, v in buckets.items()],
        "severity_distribution": [{"severity": s, "count": sev.get(s, 0)} for s in ("info", "low", "medium", "high", "critical")],
        "category_distribution": [{"category": k, "count": v} for k, v in types.most_common(8)],
        "recent_events": [EventOut.model_validate(e).model_dump(mode="json") for e in recent[:12]],
    }
