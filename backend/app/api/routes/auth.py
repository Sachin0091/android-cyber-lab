"""User authentication, user management, WebSocket tickets."""
from __future__ import annotations

import json
import time

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Principal, current_claims, current_principal, current_user, require_admin
from app.core.config import get_settings
from app.core.database import get_db
from app.core.ratelimit import client_ip, rate_limit
from app.core.redis import get_redis
from app.core.security import DUMMY_HASH, create_token, hash_password, new_secret, verify_password
from app.models import User, utcnow
from app.schemas.api import (
    ChangePasswordRequest,
    LoginRequest,
    TokenResponse,
    UserCreate,
    UserOut,
    UserUpdate,
    WsTicketResponse,
)
from app.services.audit import audit
from app.services.events import record_event

router = APIRouter(tags=["auth"])


@router.post("/auth/login", response_model=TokenResponse, dependencies=[Depends(rate_limit("login", "rate_limit_login_per_minute"))])
async def login(body: LoginRequest, request: Request, db: AsyncSession = Depends(get_db)) -> TokenResponse:
    ip = client_ip(request)
    user = await db.scalar(select(User).where(User.username == body.username))
    ok = verify_password(body.password, user.password_hash if user else DUMMY_HASH)
    if not user or not ok or not user.is_active:
        await audit(db, action="auth.login", actor_type="anonymous", actor_id=body.username[:64], outcome="failure", ip=ip)
        await record_event(
            db, event_type="auth.login_failed", description=f"Failed login for '{body.username[:64]}' from {ip}", data={"ip": ip}
        )
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid username or password")
    user.last_login_at = utcnow()
    await db.commit()
    token, exp, _ = create_token(user.id, "user", version=user.token_version, extra={"role": user.role, "name": user.username})
    await audit(db, action="auth.login", actor_type="user", actor_id=user.username, ip=ip)
    await record_event(db, event_type="auth.login_success", description=f"{user.username} signed in from {ip}", data={"ip": ip})
    return TokenResponse(access_token=token, expires_at=exp, user=UserOut.model_validate(user))


@router.post("/auth/logout", status_code=204)
async def logout(request: Request, claims: dict = Depends(current_claims), db: AsyncSession = Depends(get_db)) -> None:
    ttl = max(int(claims["exp"] - time.time()), 1)
    await get_redis().set(f"revoked:{claims['jti']}", "1", ex=ttl)
    await audit(db, action="auth.logout", actor_type=claims["typ"], actor_id=claims.get("name") or claims["sub"], ip=client_ip(request))


@router.get("/auth/me", response_model=UserOut)
async def me(user: User = Depends(current_user)) -> User:
    return user


@router.post("/auth/change-password", status_code=204)
async def change_password(
    body: ChangePasswordRequest, request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> None:
    if not verify_password(body.current_password, user.password_hash):
        await audit(db, action="auth.change_password", actor_type="user", actor_id=user.username, outcome="failure", ip=client_ip(request))
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect")
    user.password_hash = hash_password(body.new_password)
    user.token_version += 1  # invalidates every existing token for this user
    await db.commit()
    await audit(db, action="auth.change_password", actor_type="user", actor_id=user.username, ip=client_ip(request))


@router.post("/auth/revoke-all", status_code=204)
async def revoke_all_tokens(request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> None:
    """Sign out everywhere: bump token_version so all outstanding JWTs fail."""
    user.token_version += 1
    await db.commit()
    await audit(db, action="auth.revoke_all", actor_type="user", actor_id=user.username, ip=client_ip(request))
    await record_event(db, event_type="auth.tokens_revoked", description=f"All sessions revoked for {user.username}")


@router.post("/auth/ws-ticket", response_model=WsTicketResponse)
async def ws_ticket(principal: Principal = Depends(current_principal)) -> WsTicketResponse:
    """Issue a single-use, short-lived ticket so browsers never put a JWT in a WS URL."""
    ttl = get_settings().ws_ticket_seconds
    ticket = new_secret(24)
    payload = {"kind": principal.kind}
    if principal.user:
        payload.update(sub=principal.user.id, ver=principal.user.token_version)
    else:
        assert principal.device
        payload.update(sub=principal.device.id, ver=principal.device.token_version)
    await get_redis().set(f"wsticket:{ticket}", json.dumps(payload), ex=ttl)
    return WsTicketResponse(ticket=ticket, expires_in=ttl)


# ------------------------------------------------------------------- user management
@router.get("/users", response_model=list[UserOut])
async def list_users(_: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    return (await db.scalars(select(User).order_by(User.created_at))).all()


@router.post("/users", response_model=UserOut, status_code=201)
async def create_user(body: UserCreate, request: Request, admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    if await db.scalar(select(User).where(User.username == body.username)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Username already exists")
    user = User(username=body.username, password_hash=hash_password(body.password), role=body.role)
    db.add(user)
    await db.commit()
    await db.refresh(user)
    await audit(db, action="user.create", actor_type="user", actor_id=admin.username, target_type="user", target_id=user.username,
                details={"role": user.role}, ip=client_ip(request))
    await record_event(db, event_type="user.created", description=f"{admin.username} created user {user.username} ({user.role})")
    return user


@router.patch("/users/{user_id}", response_model=UserOut)
async def update_user(
    user_id: str, body: UserUpdate, request: Request, admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)
):
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    if user.id == admin.id and (body.is_active is False or (body.role and body.role != "admin")):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot demote or disable your own account")
    changes = body.model_dump(exclude_none=True)
    if body.role:
        user.role = body.role
    if body.is_active is not None:
        user.is_active = body.is_active
    if body.password:
        user.password_hash = hash_password(body.password)
    user.token_version += 1  # force re-login with new privileges
    await db.commit()
    await db.refresh(user)
    changes.pop("password", None)
    await audit(db, action="user.update", actor_type="user", actor_id=admin.username, target_type="user", target_id=user.username,
                details=changes, ip=client_ip(request))
    return user
