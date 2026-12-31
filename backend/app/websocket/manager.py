"""WebSocket connection registry + Redis pub/sub fan-out.

Messages are always routed through `publish()`. With REDIS_PUBSUB enabled the
message goes to Redis and every backend instance's listener delivers it to its
locally connected sockets; otherwise it is delivered in-process directly. This
keeps horizontal scaling possible without changing callers.
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket

from app.core.config import get_settings
from app.core.redis import get_redis

log = logging.getLogger("ws")

CHANNEL_PREFIX = "lab:"
DEVICE_CH = "lab:device:"
DASHBOARD_CH = "lab:dashboard"
DASHCONN_CH = "lab:dashconn:"


@dataclass
class DashboardConn:
    ws: WebSocket
    username: str
    role: str
    conn_id: str = field(default_factory=lambda: uuid.uuid4().hex)


class ConnectionManager:
    def __init__(self) -> None:
        self.devices: dict[str, WebSocket] = {}
        self.dashboards: dict[str, DashboardConn] = {}
        self._listener: asyncio.Task | None = None

    # ------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        if get_settings().redis_pubsub and self._listener is None:
            self._listener = asyncio.create_task(self._listen(), name="redis-pubsub-listener")

    async def stop(self) -> None:
        if self._listener:
            self._listener.cancel()
            try:
                await self._listener
            except (asyncio.CancelledError, Exception):
                pass
            self._listener = None

    async def _listen(self) -> None:
        backoff = 1.0
        while True:
            try:
                pubsub = get_redis().pubsub()
                await pubsub.psubscribe(f"{CHANNEL_PREFIX}*")
                backoff = 1.0
                async for msg in pubsub.listen():
                    if msg.get("type") != "pmessage":
                        continue
                    try:
                        await self._deliver_local(msg["channel"], json.loads(msg["data"]))
                    except Exception:
                        log.exception("pubsub delivery failed")
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("pubsub listener error; reconnecting", extra={"backoff": backoff})
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30)

    # ------------------------------------------------------------ registry
    async def register_device(self, device_id: str, ws: WebSocket) -> None:
        old = self.devices.get(device_id)
        if old is not None and old is not ws:
            try:
                await old.close(code=4409, reason="replaced by newer connection")
            except Exception:
                pass
        self.devices[device_id] = ws
        await self.touch_device(device_id)

    async def touch_device(self, device_id: str) -> None:
        ttl = get_settings().device_offline_seconds
        r = get_redis()
        await r.set(f"ws:device:{device_id}", "1", ex=ttl)
        await r.set(f"presence:{device_id}", "1", ex=ttl)
        await r.sadd("online_devices", device_id)

    async def unregister_device(self, device_id: str, ws: WebSocket) -> None:
        if self.devices.get(device_id) is ws:
            del self.devices[device_id]
            await get_redis().delete(f"ws:device:{device_id}")

    async def device_connected(self, device_id: str) -> bool:
        return device_id in self.devices or bool(await get_redis().exists(f"ws:device:{device_id}"))

    def register_dashboard(self, conn: DashboardConn) -> None:
        self.dashboards[conn.conn_id] = conn

    async def unregister_dashboard(self, conn_id: str) -> None:
        self.dashboards.pop(conn_id, None)
        # release any viewer slots held by this connection
        r = get_redis()
        async for key in r.scan_iter(match="viewer:*"):
            if await r.get(key) == conn_id:
                await r.delete(key)

    # ------------------------------------------------------------ viewers
    async def set_viewer(self, session_id: str, conn_id: str) -> None:
        await get_redis().set(f"viewer:{session_id}", conn_id, ex=get_settings().session_max_minutes * 60 + 60)

    async def get_viewer(self, session_id: str) -> str | None:
        return await get_redis().get(f"viewer:{session_id}")

    async def clear_viewer(self, session_id: str) -> None:
        await get_redis().delete(f"viewer:{session_id}")

    # ------------------------------------------------------------ publishing
    async def publish(self, channel: str, message: dict[str, Any]) -> None:
        if get_settings().redis_pubsub:
            try:
                await get_redis().publish(channel, json.dumps(message, default=str))
                return
            except Exception:
                log.exception("redis publish failed; delivering locally")
        await self._deliver_local(channel, json.loads(json.dumps(message, default=str)))

    async def to_device(self, device_id: str, message: dict[str, Any]) -> None:
        await self.publish(f"{DEVICE_CH}{device_id}", message)

    async def to_dashboards(self, message: dict[str, Any]) -> None:
        await self.publish(DASHBOARD_CH, message)

    async def to_dashboard_conn(self, conn_id: str, message: dict[str, Any]) -> None:
        await self.publish(f"{DASHCONN_CH}{conn_id}", message)

    async def _deliver_local(self, channel: str, message: dict[str, Any]) -> None:
        targets: list[WebSocket] = []
        if channel == DASHBOARD_CH:
            targets = [c.ws for c in list(self.dashboards.values())]
        elif channel.startswith(DASHCONN_CH):
            conn = self.dashboards.get(channel[len(DASHCONN_CH):])
            if conn:
                targets = [conn.ws]
        elif channel.startswith(DEVICE_CH):
            ws = self.devices.get(channel[len(DEVICE_CH):])
            if ws:
                targets = [ws]
        for ws in targets:
            try:
                await ws.send_json(message)
            except Exception:
                log.debug("send failed (socket closing)")


manager = ConnectionManager()
