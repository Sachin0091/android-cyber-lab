"""Device telemetry, presence and permission-change processing."""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.redis import get_redis
from app.models import Device, TelemetrySample, utcnow
from app.schemas.api import DeviceOut, HeartbeatRequest
from app.services.events import SENSITIVE_PERMISSIONS, record_event
from app.websocket.manager import manager

log = logging.getLogger("devices")

TELEMETRY_KEEP = 2000  # samples per device


async def is_online(device_id: str) -> bool:
    return bool(await get_redis().exists(f"presence:{device_id}"))


async def device_out(device: Device) -> DeviceOut:
    out = DeviceOut.model_validate(device)
    out.online = await is_online(device.id)
    return out


async def mark_present(db: AsyncSession, device: Device) -> None:
    r = get_redis()
    ttl = get_settings().device_offline_seconds
    was_online = await r.exists(f"presence:{device.id}")
    await r.set(f"presence:{device.id}", "1", ex=ttl)
    await r.sadd("online_devices", device.id)
    if not was_online:
        await record_event(
            db, event_type="device.online", device_id=device.id, description=f"{device.lab_identifier} came online"
        )
        await manager.to_dashboards({"type": "device.status", "device_id": device.id, "online": True})


async def apply_heartbeat(db: AsyncSession, device: Device, hb: HeartbeatRequest, ip: str | None) -> None:
    now = utcnow()
    device.last_heartbeat_at = now
    if ip:
        device.last_ip = ip
    for attr in ("battery_level", "charging", "network_type", "storage_free_bytes", "storage_total_bytes"):
        val = getattr(hb, attr)
        if val is not None:
            setattr(device, attr, val)
    if hb.app_version:
        device.app_version = hb.app_version
    device.telemetry = {**(device.telemetry or {}), **hb.extra, "updated_at": now.isoformat()}
    old_perms = dict(device.permissions or {})
    if hb.permissions:
        device.permissions = {**old_perms, **hb.permissions}
    db.add(
        TelemetrySample(
            device_id=device.id,
            battery_level=device.battery_level,
            charging=device.charging,
            network_type=device.network_type,
            storage_free_bytes=device.storage_free_bytes,
        )
    )
    await db.commit()
    await _trim_telemetry(db, device.id)
    if hb.permissions:
        await process_permission_changes(db, device, old_perms, hb.permissions)
    await mark_present(db, device)
    await manager.to_dashboards(
        {
            "type": "device.telemetry",
            "device_id": device.id,
            "telemetry": {
                "battery_level": device.battery_level,
                "charging": device.charging,
                "network_type": device.network_type,
                "storage_free_bytes": device.storage_free_bytes,
                "storage_total_bytes": device.storage_total_bytes,
                "permissions": device.permissions,
                "last_heartbeat_at": now.isoformat(),
                **hb.extra,
            },
        }
    )


async def _trim_telemetry(db: AsyncSession, device_id: str) -> None:
    ids = (
        await db.scalars(
            select(TelemetrySample.id)
            .where(TelemetrySample.device_id == device_id)
            .order_by(TelemetrySample.id.desc())
            .offset(TELEMETRY_KEEP)
            .limit(500)
        )
    ).all()
    if ids:
        await db.execute(delete(TelemetrySample).where(TelemetrySample.id.in_(ids)))
        await db.commit()


async def process_permission_changes(
    db: AsyncSession, device: Device, old: dict[str, Any], new: dict[str, str]
) -> None:
    for perm, state in new.items():
        prev = old.get(perm)
        if prev == state:
            continue
        if state == "granted":
            etype, verb = "permission.granted", "granted"
        elif prev == "granted":
            etype, verb = "permission.revoked", "revoked"
        elif state == "denied":
            etype, verb = "permission.denied", "denied"
        else:
            continue
        await record_event(
            db,
            event_type=etype,
            device_id=device.id,
            description=f"Permission '{perm}' {verb} on {device.lab_identifier}",
            data={"permission": perm, "previous": prev, "current": state},
            source="device",
        )
    merged = {**old, **new}
    granted = {p for p, s in merged.items() if s == "granted"}
    combo = {"camera", "microphone"} <= granted and bool(granted & {"location_fine", "location_coarse"})
    newly = any(new.get(p) == "granted" and old.get(p) != "granted" for p in SENSITIVE_PERMISSIONS)
    if combo and newly:
        await record_event(
            db,
            event_type="permissions.dangerous_combination",
            device_id=device.id,
            description=(
                f"{device.lab_identifier} now holds camera + microphone + location. This combination is a "
                "common stalkerware indicator (here: granted to the lab app for demonstration)."
            ),
            data={"granted": sorted(granted)},
            mitre_technique="T1429",
        )


async def sweep_offline(db: AsyncSession) -> None:
    r = get_redis()
    for device_id in await r.smembers("online_devices"):
        if not await r.exists(f"presence:{device_id}"):
            await r.srem("online_devices", device_id)
            device = await db.get(Device, device_id)
            if device:
                await record_event(
                    db,
                    event_type="device.offline",
                    device_id=device_id,
                    description=f"{device.lab_identifier} missed heartbeats (offline)",
                )
            await manager.to_dashboards({"type": "device.status", "device_id": device_id, "online": False})
