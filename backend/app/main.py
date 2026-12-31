"""FastAPI application entrypoint."""
from __future__ import annotations

import asyncio
import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.routes import auth, devices, events, media, sessions, simulations, system
from app.core.config import get_settings
from app.core.database import Base, get_engine, sessionmaker
from app.core.logging import Timer, configure_logging, request_id_ctx
from app.core.ratelimit import client_ip, hit
from app.core.redis import close_redis
from app.core.security import hash_password
from app.models import User
from app.services import sessions as session_svc
from app.services.devices import sweep_offline
from app.websocket.manager import manager
from app.websocket.routes import router as ws_router

log = logging.getLogger("app")


async def bootstrap_admin() -> None:
    settings = get_settings()
    async with sessionmaker()() as db:
        existing = await db.scalar(select(User).where(User.username == settings.admin_username))
        if existing:
            return
        if not settings.admin_password:
            log.warning("ADMIN_PASSWORD not set - no admin user created")
            return
        db.add(User(username=settings.admin_username, password_hash=hash_password(settings.admin_password), role="admin"))
        await db.commit()
        log.info("bootstrap admin created", extra={"username": settings.admin_username})


async def maintenance_loop() -> None:
    while True:
        try:
            async with sessionmaker()() as db:
                await session_svc.expire_due(db)
                await sweep_offline(db)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("maintenance loop error")
        await asyncio.sleep(10)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level)
    if settings.auto_create_schema:
        async with get_engine().begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    await bootstrap_admin()
    await manager.start()
    task = asyncio.create_task(maintenance_loop(), name="maintenance") if settings.app_env != "test" else None
    log.info("startup complete", extra={"env": settings.app_env, "version": settings.app_version})
    yield
    if task:
        task.cancel()
    await manager.stop()
    await close_redis()
    await get_engine().dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Android Security Lab API",
        version=settings.app_version,
        lifespan=lifespan,
        docs_url="/api/docs" if settings.app_env != "production" else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if settings.app_env != "production" else None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = request.headers.get("x-request-id", "")[:64] or uuid.uuid4().hex
        token = request_id_ctx.set(rid)
        try:
            if request.url.path.startswith("/api/") and request.url.path != "/api/v1/health":
                allowed, retry = await hit("global", client_ip(request), settings.rate_limit_default_per_minute)
                if not allowed:
                    return JSONResponse({"detail": "Rate limit exceeded"}, status_code=429, headers={"Retry-After": str(retry)})
            with Timer() as t:
                response = await call_next(request)
            response.headers["X-Request-ID"] = rid
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            response.headers.setdefault("X-Frame-Options", "DENY")
            response.headers.setdefault("Referrer-Policy", "no-referrer")
            response.headers.setdefault("Cache-Control", "no-store")
            log.info("request", extra={"method": request.method, "path": request.url.path,
                                       "status": response.status_code, "ms": t.ms, "ip": client_ip(request)})
            return response
        finally:
            request_id_ctx.reset(token)

    @app.exception_handler(StarletteHTTPException)
    async def http_exc(request: Request, exc: StarletteHTTPException):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=getattr(exc, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def validation_exc(request: Request, exc: RequestValidationError):
        errors = [{"loc": e.get("loc"), "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()][:10]
        return JSONResponse({"detail": "Validation error", "errors": errors}, status_code=422)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        log.exception("unhandled error")
        return JSONResponse({"detail": "Internal server error", "request_id": request_id_ctx.get()}, status_code=500)

    prefix = "/api/v1"
    for r in (system.router, auth.router, media.router, devices.router, sessions.router, events.router, simulations.router):
        app.include_router(r, prefix=prefix)
    app.include_router(ws_router)
    return app


app = create_app()
