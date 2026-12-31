"""Health and non-secret server configuration."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_any_user
from app.core.config import get_settings
from app.core.database import get_db
from app.core.redis import get_redis
from app.models import User
from app.websocket.manager import manager

router = APIRouter(tags=["system"])


@router.get("/health")
async def health(db: AsyncSession = Depends(get_db)):
    checks = {"database": "ok", "redis": "ok"}
    try:
        await db.execute(text("SELECT 1"))
    except Exception:
        checks["database"] = "error"
    try:
        await get_redis().ping()
    except Exception:
        checks["redis"] = "error"
    ok = all(v == "ok" for v in checks.values())
    return {"status": "ok" if ok else "degraded", **checks, "version": get_settings().app_version}


@router.get("/settings")
async def server_settings(_: User = Depends(require_any_user)):
    s = get_settings()
    return {
        "app_name": s.app_name,
        "version": s.app_version,
        "environment": s.app_env,
        "public_base_url": s.public_base_url,
        "access_token_minutes": s.access_token_minutes,
        "device_token_minutes": s.device_token_minutes,
        "ws_ticket_seconds": s.ws_ticket_seconds,
        "session_max_minutes": s.session_max_minutes,
        "session_consent_seconds": s.session_consent_seconds,
        "device_offline_seconds": s.device_offline_seconds,
        "max_upload_mb": s.max_upload_mb,
        "rate_limits": {
            "default_per_minute": s.rate_limit_default_per_minute,
            "login_per_minute": s.rate_limit_login_per_minute,
            "register_per_minute": s.rate_limit_register_per_minute,
        },
        "stun_configured": bool(s.stun_url_list),
        "turn_configured": bool(s.turn_url_list and s.turn_secret),
        "turn_urls": s.turn_url_list,
        "connected_devices_this_instance": len(manager.devices),
        "connected_dashboards_this_instance": len(manager.dashboards),
    }
