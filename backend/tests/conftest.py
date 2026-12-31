"""Test harness: isolated SQLite DB + fakeredis per test, real FastAPI app."""
from __future__ import annotations

import os
import tempfile

# Environment must be configured before the app is imported.
_TMP = tempfile.mkdtemp(prefix="cyberlab-test-")
os.environ.update(
    APP_ENV="test",
    SECRET_KEY="test-secret-key-that-is-long-enough-1234567890",
    ADMIN_USERNAME="admin",
    ADMIN_PASSWORD="AdminPassw0rd!",
    REDIS_PUBSUB="false",
    AUTO_CREATE_SCHEMA="true",
    MEDIA_DIR=os.path.join(_TMP, "media"),
    MAX_UPLOAD_MB="1",
    RATE_LIMIT_LOGIN_PER_MINUTE="8",
    RATE_LIMIT_DEFAULT_PER_MINUTE="100000",
    TURN_URLS="turn:turn.lab.test:3478?transport=udp",
    TURN_SECRET="unit-test-turn-secret-0123456789",
    LOG_LEVEL="WARNING",
)

import uuid  # noqa: E402

import fakeredis  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core import config  # noqa: E402
from app.core.database import init_engine  # noqa: E402
from app.core.redis import set_redis  # noqa: E402

ADMIN = ("admin", "AdminPassw0rd!")


@pytest.fixture()
def client():
    config.get_settings.cache_clear()
    db_path = os.path.join(_TMP, f"test-{uuid.uuid4().hex}.db")
    init_engine(f"sqlite+aiosqlite:///{db_path}")
    set_redis(fakeredis.FakeAsyncRedis(decode_responses=True))
    from app.main import create_app

    app = create_app()
    with TestClient(app) as c:
        yield c


def login(client: TestClient, username: str = ADMIN[0], password: str = ADMIN[1]) -> dict[str, str]:
    r = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture()
def admin_headers(client) -> dict[str, str]:
    return login(client)


def make_user(client: TestClient, admin_headers, username: str, role: str, password: str = "UserPassw0rd!!") -> dict[str, str]:
    r = client.post("/api/v1/users", json={"username": username, "password": password, "role": role}, headers=admin_headers)
    assert r.status_code == 201, r.text
    return login(client, username, password)


def enroll(client: TestClient, admin_headers, max_uses: int = 1) -> str:
    r = client.post("/api/v1/enrollment-tokens", json={"label": "test", "max_uses": max_uses}, headers=admin_headers)
    assert r.status_code == 201, r.text
    return r.json()["token"]


def register_device(client: TestClient, admin_headers, lab_id: str | None = None) -> dict:
    token = enroll(client, admin_headers)
    lab_id = lab_id or "LAB-" + uuid.uuid4().hex[:8].upper()
    r = client.post(
        "/api/v1/devices/register",
        json={
            "enrollment_token": token,
            "lab_identifier": lab_id,
            "manufacturer": "Google",
            "model": "Pixel 8",
            "android_version": "15",
            "sdk_int": 35,
            "app_version": "1.0.0",
        },
    )
    assert r.status_code == 201, r.text
    body = r.json()
    body["headers"] = {"Authorization": f"Bearer {body['access_token']}"}
    body["lab_identifier"] = lab_id
    return body


def ws_ticket(client: TestClient, headers: dict[str, str]) -> str:
    r = client.post("/api/v1/auth/ws-ticket", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["ticket"]


def recv_until(ws, msg_type: str, limit: int = 30) -> dict:
    for _ in range(limit):
        msg = ws.receive_json()
        if msg.get("type") == msg_type:
            return msg
    raise AssertionError(f"did not receive {msg_type}")
