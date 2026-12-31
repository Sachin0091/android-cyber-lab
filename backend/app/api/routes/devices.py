"""Device enrollment, registration, authentication, heartbeat, management, diagnostics."""
from __future__ import annotations

from datetime import timedelta, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import current_device, require_admin, require_any_user, require_operator
from app.core.database import get_db
from app.core.ratelimit import client_ip, rate_limit
from app.core.security import create_token, hash_password, new_secret, sha256_hex, verify_password, DUMMY_HASH
from app.models import Command, Device, EnrollmentToken, FileListing, LocationPoint, TelemetrySample, User, utcnow
from app.schemas.api import (
    CommandCreate,
    CommandOut,
    DeviceOut,
    DeviceRegisterRequest,
    DeviceRegisterResponse,
    DeviceTokenRequest,
    DeviceTokenResponse,
    DeviceUpdate,
    EnrollmentCreate,
    EnrollmentOut,
    FileListingCreate,
    FileListingOut,
    HeartbeatRequest,
    HeartbeatResponse,
    LocationOut,
    TelemetryOut,
)
from app.services import sessions as session_svc
from app.services.audit import audit
from app.services.devices import apply_heartbeat, device_out
from app.services.events import record_event
from app.websocket.manager import manager

router = APIRouter(tags=["devices"])


def _aware(dt):
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# ------------------------------------------------------------------ enrollment tokens
@router.post("/enrollment-tokens", response_model=EnrollmentOut, status_code=201)
async def create_enrollment_token(
    body: EnrollmentCreate, request: Request, admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)
):
    raw = "ENR-" + new_secret(9).replace("-", "").replace("_", "")[:12].upper()
    tok = EnrollmentToken(
        token_hash=sha256_hex(raw),
        label=body.label,
        created_by=admin.id,
        expires_at=utcnow() + timedelta(minutes=body.ttl_minutes),
        max_uses=body.max_uses,
    )
    db.add(tok)
    await db.commit()
    await db.refresh(tok)
    await audit(db, action="enrollment.create", actor_type="user", actor_id=admin.username, target_type="enrollment",
                target_id=tok.id, details={"label": body.label, "max_uses": body.max_uses}, ip=client_ip(request))
    out = EnrollmentOut.model_validate(tok)
    out.token = raw  # shown exactly once
    return out


@router.get("/enrollment-tokens", response_model=list[EnrollmentOut])
async def list_enrollment_tokens(_: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    return (await db.scalars(select(EnrollmentToken).order_by(EnrollmentToken.created_at.desc()).limit(100))).all()


@router.delete("/enrollment-tokens/{token_id}", status_code=204)
async def revoke_enrollment_token(token_id: str, request: Request, admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    tok = await db.get(EnrollmentToken, token_id)
    if not tok:
        raise HTTPException(404, "Enrollment token not found")
    tok.revoked = True
    await db.commit()
    await audit(db, action="enrollment.revoke", actor_type="user", actor_id=admin.username, target_type="enrollment",
                target_id=token_id, ip=client_ip(request))


# ------------------------------------------------------------------ registration / auth
@router.post(
    "/devices/register",
    response_model=DeviceRegisterResponse,
    status_code=201,
    dependencies=[Depends(rate_limit("register", "rate_limit_register_per_minute"))],
)
async def register_device(body: DeviceRegisterRequest, request: Request, db: AsyncSession = Depends(get_db)):
    ip = client_ip(request)
    tok = await db.scalar(select(EnrollmentToken).where(EnrollmentToken.token_hash == sha256_hex(body.enrollment_token)))
    if not tok or tok.revoked or tok.uses >= tok.max_uses or _aware(tok.expires_at) <= utcnow():
        await audit(db, action="device.register", actor_type="anonymous", actor_id=body.lab_identifier, outcome="denied", ip=ip,
                    details={"reason": "invalid enrollment token"})
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired enrollment code")
    if await db.scalar(select(Device).where(Device.lab_identifier == body.lab_identifier)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Lab identifier already registered")
    secret = new_secret(32)
    device = Device(
        lab_identifier=body.lab_identifier,
        secret_hash=hash_password(secret),
        display_name=body.display_name or body.model,
        manufacturer=body.manufacturer,
        model=body.model,
        android_version=body.android_version,
        sdk_int=body.sdk_int,
        app_version=body.app_version,
        enrollment_token_id=tok.id,
        last_ip=ip,
        permissions={},
        telemetry={},
    )
    tok.uses += 1
    db.add(device)
    await db.commit()
    await db.refresh(device)
    token, exp, _ = create_token(device.id, "device", version=device.token_version)
    await audit(db, action="device.register", actor_type="device", actor_id=device.lab_identifier, target_type="device",
                target_id=device.id, ip=ip, details={"model": device.model, "android": device.android_version})
    await record_event(db, event_type="device.registered", device_id=device.id,
                       description=f"{device.lab_identifier} ({device.manufacturer} {device.model}, Android {device.android_version}) enrolled")
    await manager.to_dashboards({"type": "device.registered", "device": (await device_out(device)).model_dump(mode="json")})
    return DeviceRegisterResponse(device_id=device.id, device_secret=secret, access_token=token, expires_at=exp)


@router.post("/devices/token", response_model=DeviceTokenResponse,
             dependencies=[Depends(rate_limit("device-token", "rate_limit_login_per_minute"))])
async def device_token(body: DeviceTokenRequest, request: Request, db: AsyncSession = Depends(get_db)):
    ip = client_ip(request)
    device = await db.get(Device, body.device_id)
    ok = verify_password(body.device_secret, device.secret_hash if device else DUMMY_HASH)
    if not device or not ok:
        await audit(db, action="device.auth", actor_type="device", actor_id=body.device_id, outcome="failure", ip=ip)
        if device:
            await record_event(db, event_type="device.auth_failed", device_id=device.id,
                               description=f"Invalid device secret for {device.lab_identifier} from {ip}", data={"ip": ip})
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid device credentials")
    if device.status != "authorized":
        await record_event(db, event_type="device.revoked_access_attempt", device_id=device.id,
                           description=f"Revoked device {device.lab_identifier} attempted to authenticate from {ip}", data={"ip": ip})
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Device authorization revoked")
    token, exp, _ = create_token(device.id, "device", version=device.token_version)
    device.last_ip = ip
    await db.commit()
    await audit(db, action="device.auth", actor_type="device", actor_id=device.lab_identifier, ip=ip, commit=True)
    return DeviceTokenResponse(access_token=token, expires_at=exp)


def _own(device: Device, device_id: str) -> None:
    """Device isolation: a device token can only act on its own resources."""
    if device.id != device_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Token does not belong to this device")


@router.post("/devices/{device_id}/heartbeat", response_model=HeartbeatResponse)
async def heartbeat(device_id: str, body: HeartbeatRequest, request: Request,
                    device: Device = Depends(current_device), db: AsyncSession = Depends(get_db)):
    _own(device, device_id)
    await apply_heartbeat(db, device, body, client_ip(request))
    pending = await db.scalar(select(func.count()).select_from(Command).where(
        Command.device_id == device.id, Command.status.in_(("queued", "sent"))))
    return HeartbeatResponse(status="ok", server_time=utcnow(), pending_commands=pending or 0)


@router.get("/devices/me", response_model=DeviceOut)
async def device_me(device: Device = Depends(current_device)):
    return await device_out(device)


# ------------------------------------------------------------------ dashboard device management
@router.get("/devices", response_model=list[DeviceOut])
async def list_devices(_: User = Depends(require_any_user), db: AsyncSession = Depends(get_db)):
    devices = (await db.scalars(select(Device).order_by(Device.registered_at.desc()))).all()
    return [await device_out(d) for d in devices]


async def _get_device(db: AsyncSession, device_id: str) -> Device:
    device = await db.get(Device, device_id)
    if not device:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Device not found")
    return device


@router.get("/devices/{device_id}", response_model=DeviceOut)
async def get_device(device_id: str, _: User = Depends(require_any_user), db: AsyncSession = Depends(get_db)):
    return await device_out(await _get_device(db, device_id))


@router.patch("/devices/{device_id}", response_model=DeviceOut)
async def update_device(device_id: str, body: DeviceUpdate, request: Request, user: User = Depends(require_operator),
                        db: AsyncSession = Depends(get_db)):
    device = await _get_device(db, device_id)
    if body.display_name is not None:
        device.display_name = body.display_name
    await db.commit()
    await audit(db, action="device.update", actor_type="user", actor_id=user.username, target_type="device",
                target_id=device_id, details=body.model_dump(exclude_none=True), ip=client_ip(request))
    return await device_out(device)


@router.post("/devices/{device_id}/revoke", response_model=DeviceOut)
async def revoke_device(device_id: str, request: Request, admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    device = await _get_device(db, device_id)
    device.status = "revoked"
    device.token_version += 1  # invalidate outstanding device JWTs immediately
    await db.commit()
    for sess in (await db.scalars(select(session_svc.MonitoringSession).where(
            session_svc.MonitoringSession.device_id == device_id,
            session_svc.MonitoringSession.status.in_(session_svc.OPEN_STATES)))).all():
        await session_svc.finish(db, sess, new_status="stopped", reason="device authorization revoked",
                                 stopped_by=admin.username, notify_device=True)
    await manager.to_device(device_id, {"type": "device.revoked"})
    await audit(db, action="device.revoke", actor_type="user", actor_id=admin.username, target_type="device",
                target_id=device_id, ip=client_ip(request))
    await record_event(db, event_type="device.revoked", device_id=device_id,
                       description=f"{admin.username} revoked authorization for {device.lab_identifier}")
    return await device_out(device)


@router.post("/devices/{device_id}/authorize", response_model=DeviceOut)
async def reauthorize_device(device_id: str, request: Request, admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    device = await _get_device(db, device_id)
    device.status = "authorized"
    await db.commit()
    await audit(db, action="device.authorize", actor_type="user", actor_id=admin.username, target_type="device",
                target_id=device_id, ip=client_ip(request))
    await record_event(db, event_type="device.reauthorized", device_id=device_id,
                       description=f"{admin.username} re-authorized {device.lab_identifier}")
    return await device_out(device)


@router.delete("/devices/{device_id}", status_code=204)
async def delete_device(device_id: str, request: Request, admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    device = await _get_device(db, device_id)
    await manager.to_device(device_id, {"type": "device.revoked"})
    await db.delete(device)
    await db.commit()
    await audit(db, action="device.delete", actor_type="user", actor_id=admin.username, target_type="device",
                target_id=device_id, ip=client_ip(request))


@router.get("/devices/{device_id}/telemetry", response_model=list[TelemetryOut])
async def device_telemetry(device_id: str, limit: int = Query(200, ge=1, le=2000), _: User = Depends(require_any_user),
                           db: AsyncSession = Depends(get_db)):
    rows = (await db.scalars(select(TelemetrySample).where(TelemetrySample.device_id == device_id)
                             .order_by(TelemetrySample.id.desc()).limit(limit))).all()
    return list(reversed(rows))


@router.get("/devices/{device_id}/locations", response_model=list[LocationOut])
async def device_locations(device_id: str, session_id: str | None = None, limit: int = Query(500, ge=1, le=5000),
                           _: User = Depends(require_any_user), db: AsyncSession = Depends(get_db)):
    q = select(LocationPoint).where(LocationPoint.device_id == device_id)
    if session_id:
        q = q.where(LocationPoint.session_id == session_id)
    rows = (await db.scalars(q.order_by(LocationPoint.id.desc()).limit(limit))).all()
    return list(reversed(rows))


# ------------------------------------------------------------------ diagnostics command queue
@router.post("/devices/{device_id}/commands", response_model=CommandOut, status_code=201)
async def issue_command(device_id: str, body: CommandCreate, request: Request, user: User = Depends(require_operator),
                        db: AsyncSession = Depends(get_db)):
    device = await _get_device(db, device_id)
    if device.status != "authorized":
        raise HTTPException(status.HTTP_409_CONFLICT, "Device is not authorized")
    cmd = Command(device_id=device_id, action=body.action, created_by=user.username)
    db.add(cmd)
    await db.commit()
    await db.refresh(cmd)
    if await manager.device_connected(device_id):
        await manager.to_device(device_id, {"type": "command", "command_id": cmd.id, "action": cmd.action})
        cmd.status = "sent"
        await db.commit()
    await audit(db, action="command.issue", actor_type="user", actor_id=user.username, target_type="device",
                target_id=device_id, details={"action": body.action, "command_id": cmd.id}, ip=client_ip(request))
    await record_event(db, event_type="command.issued", device_id=device_id,
                       description=f"{user.username} requested diagnostic '{body.action}'", data={"command_id": cmd.id},
                       mitre_technique="T1426")
    out = CommandOut.model_validate(cmd)
    await manager.to_dashboards({"type": "command.update", "command": out.model_dump(mode="json")})
    return out


@router.get("/devices/{device_id}/commands", response_model=list[CommandOut])
async def list_commands(device_id: str, _: User = Depends(require_any_user), db: AsyncSession = Depends(get_db)):
    return (await db.scalars(select(Command).where(Command.device_id == device_id)
                             .order_by(Command.created_at.desc()).limit(100))).all()


async def complete_command(db: AsyncSession, device: Device, command_id: str, ok: bool, result: dict[str, Any]) -> Command:
    cmd = await db.get(Command, command_id)
    if not cmd or cmd.device_id != device.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Command not found")
    if cmd.status in ("completed", "failed"):
        return cmd
    import json as _json
    if len(_json.dumps(result, default=str)) > 8192:
        result = {"error": "result too large"}
        ok = False
    cmd.status = "completed" if ok else "failed"
    cmd.result = result
    cmd.completed_at = utcnow()
    await db.commit()
    await record_event(db, event_type="command.completed" if ok else "command.failed", device_id=device.id,
                       description=f"Diagnostic '{cmd.action}' {'completed' if ok else 'failed'}", data={"command_id": cmd.id})
    await manager.to_dashboards({"type": "command.update", "command": CommandOut.model_validate(cmd).model_dump(mode="json")})
    return cmd


@router.post("/devices/{device_id}/commands/{command_id}/result", response_model=CommandOut)
async def command_result(device_id: str, command_id: str, ok: bool = Body(...), result: dict = Body(default_factory=dict),
                         device: Device = Depends(current_device), db: AsyncSession = Depends(get_db)):
    _own(device, device_id)
    return await complete_command(db, device, command_id, ok, result)


# ------------------------------------------------------------------ SAF file listings
@router.post("/devices/{device_id}/file-listings", response_model=FileListingOut, status_code=201)
async def share_listing(device_id: str, body: FileListingCreate, device: Device = Depends(current_device),
                        db: AsyncSession = Depends(get_db)):
    _own(device, device_id)
    listing = FileListing(device_id=device.id, directory_name=body.directory_name,
                          entries=[e.model_dump(mode="json") for e in body.entries])
    db.add(listing)
    await db.commit()
    await db.refresh(listing)
    await audit(db, action="file.listing_shared", actor_type="device", actor_id=device.lab_identifier,
                target_type="listing", target_id=listing.id, details={"directory": body.directory_name, "entries": len(body.entries)})
    await record_event(db, event_type="file.listing_shared", device_id=device.id,
                       description=f"User shared listing of '{body.directory_name}' ({len(body.entries)} entries)",
                       mitre_technique="T1420")
    return listing


@router.get("/devices/{device_id}/file-listings", response_model=list[FileListingOut])
async def list_listings(device_id: str, _: User = Depends(require_any_user), db: AsyncSession = Depends(get_db)):
    return (await db.scalars(select(FileListing).where(FileListing.device_id == device_id)
                             .order_by(FileListing.created_at.desc()).limit(20))).all()
