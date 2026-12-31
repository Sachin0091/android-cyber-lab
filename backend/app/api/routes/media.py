"""User-selected media/files: device uploads, dashboard downloads, dashboard->device offers."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import current_device, require_any_user, require_operator
from app.core.database import get_db
from app.core.ratelimit import client_ip
from app.models import Device, MediaItem, User
from app.schemas.api import MediaOut
from app.services.audit import audit
from app.services.events import record_event
from app.services.media import UploadRejected, file_path, kind_for, store_upload
from app.websocket.manager import manager

router = APIRouter(tags=["media"])

_SOURCES = {"photo_picker", "saf"}


def _attachment(item: MediaItem) -> FileResponse:
    return FileResponse(
        file_path(item.stored_name),
        media_type="application/octet-stream" if item.mime_type == "text/plain" else item.mime_type,
        filename=item.original_name,
        content_disposition_type="attachment",
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
                 "Content-Security-Policy": "default-src 'none'; sandbox"},
    )


@router.post("/media", response_model=MediaOut, status_code=201)
async def upload_from_device(
    request: Request,
    file: UploadFile = File(...),
    source: str = Form("photo_picker"),
    width: int | None = Form(None, ge=0, le=100000),
    height: int | None = Form(None, ge=0, le=100000),
    duration_ms: int | None = Form(None, ge=0, le=10**9),
    device: Device = Depends(current_device),
    db: AsyncSession = Depends(get_db),
):
    if source not in _SOURCES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid source")
    try:
        stored = await store_upload(file)
    except UploadRejected as exc:
        await record_event(db, event_type="upload.rejected", device_id=device.id,
                           description=f"Upload of '{(file.filename or '')[:80]}' rejected: {exc.reason}",
                           data={"declared_type": file.content_type, "reason": exc.reason})
        await audit(db, action="media.upload", actor_type="device", actor_id=device.lab_identifier, outcome="denied",
                    details={"reason": exc.reason}, ip=client_ip(request))
        raise HTTPException(exc.status_code, exc.reason)
    meta = {k: v for k, v in {"width": width, "height": height, "duration_ms": duration_ms}.items() if v is not None}
    item = MediaItem(device_id=device.id, direction="from_device", kind=kind_for(stored.mime_type), source=source,
                     original_name=stored.original_name, stored_name=stored.stored_name, mime_type=stored.mime_type,
                     size_bytes=stored.size_bytes, sha256=stored.sha256, meta=meta,
                     uploaded_by=f"device:{device.lab_identifier}")
    db.add(item)
    await db.commit()
    await db.refresh(item)
    await audit(db, action="media.upload", actor_type="device", actor_id=device.lab_identifier, target_type="media",
                target_id=item.id, details={"name": item.original_name, "size": item.size_bytes, "mime": item.mime_type},
                ip=client_ip(request))
    await record_event(db, event_type="media.uploaded", device_id=device.id,
                       description=f"User shared {item.kind} '{item.original_name}' ({item.size_bytes} bytes) via {source}",
                       data={"media_id": item.id, "sha256": item.sha256}, mitre_technique="T1646" if source == "saf" else None)
    out = MediaOut.model_validate(item)
    await manager.to_dashboards({"type": "media.new", "media": out.model_dump(mode="json")})
    return out


@router.get("/media", response_model=list[MediaOut])
async def list_media(device_id: str | None = None, direction: str | None = None, kind: str | None = None,
                     limit: int = Query(200, ge=1, le=1000), _: User = Depends(require_any_user),
                     db: AsyncSession = Depends(get_db)):
    q = select(MediaItem).where(MediaItem.status != "deleted")
    if device_id:
        q = q.where(MediaItem.device_id == device_id)
    if direction:
        q = q.where(MediaItem.direction == direction)
    if kind:
        q = q.where(MediaItem.kind == kind)
    return (await db.scalars(q.order_by(MediaItem.created_at.desc()).limit(limit))).all()


@router.get("/media/{media_id}/download")
async def download_media(media_id: str, request: Request, user: User = Depends(require_operator),
                         db: AsyncSession = Depends(get_db)):
    item = await db.get(MediaItem, media_id)
    if not item or item.status == "deleted":
        raise HTTPException(404, "Media not found")
    await audit(db, action="media.download", actor_type="user", actor_id=user.username, target_type="media",
                target_id=media_id, ip=client_ip(request))
    await record_event(db, event_type="media.downloaded", device_id=item.device_id,
                       description=f"{user.username} downloaded '{item.original_name}'", data={"media_id": item.id})
    return _attachment(item)


@router.get("/media/{media_id}/preview")
async def preview_media(media_id: str, _: User = Depends(require_any_user), db: AsyncSession = Depends(get_db)):
    """Inline preview for images/videos only (sniffed types), served with a sandbox CSP."""
    item = await db.get(MediaItem, media_id)
    if not item or item.status == "deleted" or item.kind not in ("photo", "video"):
        raise HTTPException(404, "Preview not available")
    return FileResponse(file_path(item.stored_name), media_type=item.mime_type,
                        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=300",
                                 "Content-Security-Policy": "default-src 'none'; sandbox"})


@router.delete("/media/{media_id}", status_code=204)
async def delete_media(media_id: str, request: Request, user: User = Depends(require_operator), db: AsyncSession = Depends(get_db)):
    item = await db.get(MediaItem, media_id)
    if not item:
        raise HTTPException(404, "Media not found")
    item.status = "deleted"
    await db.commit()
    file_path(item.stored_name).unlink(missing_ok=True)
    await audit(db, action="media.delete", actor_type="user", actor_id=user.username, target_type="media",
                target_id=media_id, ip=client_ip(request))


# --------------------------------------------------------------------- dashboard -> device
@router.post("/devices/{device_id}/offers", response_model=MediaOut, status_code=201)
async def offer_file_to_device(device_id: str, request: Request, file: UploadFile = File(...),
                               user: User = Depends(require_operator), db: AsyncSession = Depends(get_db)):
    """Make a file available to the phone. The phone user decides whether to save it (SAF)."""
    device = await db.get(Device, device_id)
    if not device:
        raise HTTPException(404, "Device not found")
    try:
        stored = await store_upload(file)
    except UploadRejected as exc:
        raise HTTPException(exc.status_code, exc.reason)
    item = MediaItem(device_id=device_id, direction="to_device", kind=kind_for(stored.mime_type), source="dashboard",
                     original_name=stored.original_name, stored_name=stored.stored_name, mime_type=stored.mime_type,
                     size_bytes=stored.size_bytes, sha256=stored.sha256, uploaded_by=user.username, meta={})
    db.add(item)
    await db.commit()
    await db.refresh(item)
    out = MediaOut.model_validate(item)
    await manager.to_device(device_id, {"type": "file.offer", "media": out.model_dump(mode="json")})
    await audit(db, action="media.offer", actor_type="user", actor_id=user.username, target_type="device",
                target_id=device_id, details={"name": item.original_name, "size": item.size_bytes}, ip=client_ip(request))
    await record_event(db, event_type="media.offered", device_id=device_id,
                       description=f"{user.username} offered '{item.original_name}' to the device")
    return out


@router.get("/devices/me/offers", response_model=list[MediaOut])
async def my_offers(device: Device = Depends(current_device), db: AsyncSession = Depends(get_db)):
    return (await db.scalars(select(MediaItem).where(MediaItem.device_id == device.id, MediaItem.direction == "to_device",
                                                     MediaItem.status == "available")
                             .order_by(MediaItem.created_at.desc()))).all()


@router.get("/devices/me/offers/{media_id}/download")
async def download_offer(media_id: str, request: Request, device: Device = Depends(current_device),
                         db: AsyncSession = Depends(get_db)):
    item = await db.get(MediaItem, media_id)
    if not item or item.device_id != device.id or item.direction != "to_device" or item.status == "deleted":
        raise HTTPException(404, "Offer not found")
    item.status = "delivered"
    await db.commit()
    await audit(db, action="media.offer_download", actor_type="device", actor_id=device.lab_identifier,
                target_type="media", target_id=media_id, ip=client_ip(request))
    await record_event(db, event_type="media.delivered", device_id=device.id,
                       description=f"Device saved offered file '{item.original_name}'")
    return _attachment(item)
