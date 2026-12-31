"""ICE server configuration with short-lived TURN credentials.

Implements the coturn "TURN REST API" (use-auth-secret) scheme:
    username   = "<unix-expiry>:<principal>"
    credential = base64(HMAC-SHA1(static-auth-secret, username))
so no long-lived TURN password is ever handed to browsers or phones.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import time

from app.core.config import get_settings


def turn_credentials(principal: str, now: float | None = None) -> tuple[str, str, int]:
    settings = get_settings()
    expiry = int((now or time.time()) + settings.turn_ttl_seconds)
    username = f"{expiry}:{principal}"
    digest = hmac.new(settings.turn_secret.encode(), username.encode(), hashlib.sha1).digest()
    return username, base64.b64encode(digest).decode(), expiry


def ice_servers(principal: str) -> dict:
    settings = get_settings()
    servers: list[dict] = []
    if settings.stun_url_list:
        servers.append({"urls": settings.stun_url_list})
    expires_at = None
    if settings.turn_url_list and settings.turn_secret:
        username, credential, expires_at = turn_credentials(principal)
        servers.append({"urls": settings.turn_url_list, "username": username, "credential": credential})
    return {"ice_servers": servers, "ttl_seconds": settings.turn_ttl_seconds, "expires_at": expires_at}
