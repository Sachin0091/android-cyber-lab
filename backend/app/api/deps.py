"""Authentication / authorization dependencies."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.redis import get_redis
from app.core.security import decode_token
from app.models import Device, User

bearer = HTTPBearer(auto_error=False)

UNAUTH = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Not authenticated",
    headers={"WWW-Authenticate": "Bearer"},
)


async def _claims(creds: HTTPAuthorizationCredentials | None) -> dict[str, Any]:
    if creds is None or creds.scheme.lower() != "bearer":
        raise UNAUTH
    try:
        claims = decode_token(creds.credentials)
    except jwt.PyJWTError:
        raise UNAUTH
    if await get_redis().exists(f"revoked:{claims['jti']}"):
        raise UNAUTH
    return claims


async def resolve_user(db: AsyncSession, claims: dict[str, Any]) -> User:
    if claims.get("typ") != "user":
        raise UNAUTH
    user = await db.get(User, claims["sub"])
    if not user or not user.is_active or user.token_version != claims.get("ver"):
        raise UNAUTH
    return user


async def resolve_device(db: AsyncSession, claims: dict[str, Any]) -> Device:
    if claims.get("typ") != "device":
        raise UNAUTH
    device = await db.get(Device, claims["sub"])
    if not device or device.token_version != claims.get("ver"):
        raise UNAUTH
    if device.status != "authorized":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Device authorization revoked")
    return device


async def current_claims(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> dict[str, Any]:
    return await _claims(creds)


async def current_user(
    request: Request, claims: dict = Depends(current_claims), db: AsyncSession = Depends(get_db)
) -> User:
    user = await resolve_user(db, claims)
    request.state.actor = f"user:{user.username}"
    request.state.claims = claims
    return user


def require_roles(*roles: str):
    async def _dep(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient role")
        return user

    return _dep


require_admin = require_roles("admin")
require_operator = require_roles("admin", "analyst")  # may start sessions / run simulations
require_any_user = require_roles("admin", "analyst", "viewer")


async def current_device(
    request: Request, claims: dict = Depends(current_claims), db: AsyncSession = Depends(get_db)
) -> Device:
    device = await resolve_device(db, claims)
    request.state.actor = f"device:{device.lab_identifier}"
    return device


@dataclass
class Principal:
    kind: str  # "user" | "device"
    user: User | None = None
    device: Device | None = None

    @property
    def label(self) -> str:
        if self.user:
            return self.user.username
        assert self.device
        return f"device:{self.device.lab_identifier}"


async def current_principal(claims: dict = Depends(current_claims), db: AsyncSession = Depends(get_db)) -> Principal:
    if claims.get("typ") == "user":
        return Principal("user", user=await resolve_user(db, claims))
    if claims.get("typ") == "device":
        return Principal("device", device=await resolve_device(db, claims))
    raise UNAUTH
