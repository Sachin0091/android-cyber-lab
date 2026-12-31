"""Event processing pipeline: classify -> persist -> broadcast -> alert rules.

Severity is ALWAYS assigned server-side; devices cannot choose their own
severity, and only an allow-listed set of event types is accepted from devices.
"""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import get_redis
from app.models import Alert, Event, utcnow
from app.schemas.api import AlertOut, EventOut
from app.websocket.manager import manager

log = logging.getLogger("events")

SEVERITY_MAP: dict[str, str] = {
    "auth.login_success": "info",
    "auth.login_failed": "low",
    "auth.logout": "info",
    "auth.tokens_revoked": "medium",
    "user.created": "medium",
    "user.updated": "low",
    "device.registered": "medium",
    "device.auth_failed": "medium",
    "device.revoked": "high",
    "device.reauthorized": "medium",
    "device.revoked_access_attempt": "high",
    "device.online": "info",
    "device.offline": "low",
    "permission.granted": "low",
    "permission.denied": "info",
    "permission.revoked": "info",
    "permissions.dangerous_combination": "high",
    "session.requested": "info",
    "session.started": "medium",
    "session.stopped": "info",
    "session.denied": "low",
    "session.expired": "low",
    "session.failed": "low",
    "command.issued": "info",
    "command.completed": "info",
    "command.failed": "low",
    "media.uploaded": "medium",
    "media.offered": "info",
    "media.downloaded": "low",
    "media.delivered": "info",
    "upload.rejected": "medium",
    "file.listing_shared": "medium",
    "location.first_fix": "medium",
    "ws.protocol_violation": "medium",
    # device-originated lifecycle/UI events
    "app.started": "info",
    "app.foreground": "info",
    "app.background": "info",
    "connection.restored": "info",
    "media.selected": "low",
    "file.directory_selected": "low",
    "file.saved": "info",
    "session.consent_shown": "info",
    "webrtc.connected": "info",
    "webrtc.failed": "low",
}

SENSITIVE_PERMISSIONS = {"camera", "microphone", "location_fine", "location_coarse"}

# Event types a device is allowed to submit directly (REST or WS "event").
DEVICE_ALLOWED_EVENTS = {
    "app.started",
    "app.foreground",
    "app.background",
    "connection.restored",
    "media.selected",
    "file.directory_selected",
    "file.saved",
    "session.consent_shown",
    "webrtc.connected",
    "webrtc.failed",
}

SEVERITY_ORDER = ["info", "low", "medium", "high", "critical"]


def classify(event_type: str, data: dict[str, Any] | None = None) -> str:
    sev = SEVERITY_MAP.get(event_type, "info")
    if event_type == "permission.granted" and data and data.get("permission") in SENSITIVE_PERMISSIONS:
        sev = "medium"
    return sev


async def record_event(
    db: AsyncSession,
    *,
    event_type: str,
    description: str,
    device_id: str | None = None,
    session_id: str | None = None,
    data: dict[str, Any] | None = None,
    source: str = "server",
    simulated: bool = False,
    mitre_technique: str | None = None,
    severity: str | None = None,
) -> Event:
    data = data or {}
    ev = Event(
        event_type=event_type,
        description=description[:500],
        device_id=device_id,
        session_id=session_id,
        data=data,
        source=source,
        simulated=simulated,
        mitre_technique=mitre_technique,
        severity=severity if severity in SEVERITY_ORDER else classify(event_type, data),
    )
    db.add(ev)
    await db.commit()
    await db.refresh(ev)
    await manager.to_dashboards({"type": "event.new", "event": EventOut.model_validate(ev).model_dump(mode="json")})
    try:
        await evaluate_rules(db, ev)
    except Exception:
        log.exception("alert rule evaluation failed")
    return ev


async def _dedupe(key: str, seconds: int) -> bool:
    """Return True if this alert key has not fired within the window."""
    return bool(await get_redis().set(f"alert-dedupe:{key}", "1", nx=True, ex=seconds))


async def raise_alert(db: AsyncSession, ev: Event, rule: str, title: str, severity: str) -> Alert:
    alert = Alert(
        event_id=ev.id, device_id=ev.device_id, rule=rule, title=title, severity=severity, simulated=ev.simulated
    )
    db.add(alert)
    await db.commit()
    await db.refresh(alert)
    await manager.to_dashboards({"type": "alert.new", "alert": AlertOut.model_validate(alert).model_dump(mode="json")})
    return alert


async def evaluate_rules(db: AsyncSession, ev: Event) -> None:
    if ev.event_type == "auth.login_failed":
        ip = ev.data.get("ip", "?")
        since = utcnow() - timedelta(minutes=5)
        count = await db.scalar(
            select(func.count()).select_from(Event).where(Event.event_type == "auth.login_failed", Event.created_at >= since)
        )
        if (count or 0) >= 5 and await _dedupe(f"bruteforce:{ip}", 600):
            await raise_alert(db, ev, "brute_force_login", f"Possible password brute force from {ip}", "high")
        return

    if ev.event_type == "device.auth_failed" and await _dedupe(f"devauth:{ev.device_id}", 600):
        await raise_alert(db, ev, "device_auth_failure", "Device presented an invalid secret", "medium")
        return

    if ev.event_type == "upload.rejected" and await _dedupe(f"upload:{ev.device_id}", 300):
        await raise_alert(db, ev, "upload_rejected", "Rejected file upload (type/size policy)", "medium")
        return

    if ev.event_type == "ws.protocol_violation" and await _dedupe(f"wsviol:{ev.device_id}", 300):
        await raise_alert(db, ev, "ws_protocol_violation", "Client sent invalid/unauthorised WebSocket message", "medium")
        return

    if SEVERITY_ORDER.index(ev.severity) >= SEVERITY_ORDER.index("high"):
        key = f"high:{ev.event_type}:{ev.device_id}:{ev.simulated}"
        if await _dedupe(key, 120):
            prefix = "[SIMULATION] " if ev.simulated and not ev.description.startswith("[SIMULATION]") else ""
            await raise_alert(db, ev, "high_severity_event", f"{prefix}{ev.description[:180]}", ev.severity)
