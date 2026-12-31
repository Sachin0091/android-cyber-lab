import base64
import json
import time

import jwt

from tests.conftest import login, make_user


def test_health(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json()["database"] == "ok" and r.json()["redis"] == "ok"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"


def test_login_success_and_me(client):
    headers = login(client)
    r = client.get("/api/v1/auth/me", headers=headers)
    assert r.status_code == 200
    assert r.json()["username"] == "admin" and r.json()["role"] == "admin"


def test_login_failure_is_audited(client, admin_headers):
    r = client.post("/api/v1/auth/login", json={"username": "admin", "password": "wrong"})
    assert r.status_code == 401
    r = client.post("/api/v1/auth/login", json={"username": "ghost", "password": "wrong"})
    assert r.status_code == 401
    logs = client.get("/api/v1/audit-logs?action=auth.login", headers=admin_headers).json()["items"]
    assert any(l["outcome"] == "failure" and l["actor_id"] == "ghost" for l in logs)


def test_protected_requires_token(client):
    assert client.get("/api/v1/devices").status_code == 401
    assert client.get("/api/v1/devices", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_tampered_and_alg_none_tokens_rejected(client):
    headers = login(client)
    token = headers["Authorization"].split()[1]
    header, payload, sig = token.split(".")
    claims = json.loads(base64.urlsafe_b64decode(payload + "=="))
    claims["role"] = "admin"
    claims["sub"] = "someone-else"
    forged_payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    forged = f"{header}.{forged_payload}.{sig}"
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    none_token = jwt.encode(claims, key=None, algorithm="none")
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {none_token}"}).status_code == 401
    wrong_key = jwt.encode({**claims, "exp": int(time.time()) + 60}, "attacker-key-attacker-key-attacker-key!", algorithm="HS256")
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {wrong_key}"}).status_code == 401


def test_expired_token_rejected(client):
    from app.core.security import create_token
    from app.core.database import sessionmaker  # noqa: F401

    token, _, _ = create_token("x", "user", version=0, minutes=-1)
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_logout_revokes_token(client):
    headers = login(client)
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401


def test_revoke_all_invalidates_every_token(client):
    h1 = login(client)
    h2 = login(client)
    assert client.post("/api/v1/auth/revoke-all", headers=h1).status_code == 204
    assert client.get("/api/v1/auth/me", headers=h1).status_code == 401
    assert client.get("/api/v1/auth/me", headers=h2).status_code == 401


def test_change_password(client):
    headers = login(client)
    r = client.post("/api/v1/auth/change-password", headers=headers,
                    json={"current_password": "nope", "new_password": "AnotherPassw0rd!"})
    assert r.status_code == 400
    r = client.post("/api/v1/auth/change-password", headers=headers,
                    json={"current_password": "AdminPassw0rd!", "new_password": "AnotherPassw0rd!"})
    assert r.status_code == 204
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
    login(client, "admin", "AnotherPassw0rd!")


def test_login_rate_limited(client):
    codes = [client.post("/api/v1/auth/login", json={"username": "admin", "password": "bad"}).status_code for _ in range(10)]
    assert 429 in codes
    assert codes[0] == 401


def test_brute_force_raises_alert(client, admin_headers):
    for _ in range(6):
        client.post("/api/v1/auth/login", json={"username": "admin", "password": "bad"})
    alerts = client.get("/api/v1/alerts", headers=admin_headers).json()
    assert any(a["rule"] == "brute_force_login" for a in alerts)


def test_role_boundaries(client, admin_headers):
    viewer = make_user(client, admin_headers, "viewer1", "viewer")
    analyst = make_user(client, admin_headers, "analyst1", "analyst")
    # viewers can read
    assert client.get("/api/v1/devices", headers=viewer).status_code == 200
    # but not manage users, enroll devices, run simulations or start sessions
    assert client.get("/api/v1/users", headers=viewer).status_code == 403
    assert client.post("/api/v1/enrollment-tokens", json={}, headers=analyst).status_code == 403
    assert client.post("/api/v1/simulations/camera_abuse/run", json={}, headers=viewer).status_code == 403
    assert client.post("/api/v1/sessions", json={"device_id": "x" * 36, "session_type": "screen"}, headers=viewer).status_code == 403
    assert client.get("/api/v1/audit-logs", headers=analyst).status_code == 403


def test_disabling_user_kills_tokens(client, admin_headers):
    h = make_user(client, admin_headers, "temp1", "analyst")
    uid = client.get("/api/v1/auth/me", headers=h).json()["id"]
    r = client.patch(f"/api/v1/users/{uid}", json={"is_active": False}, headers=admin_headers)
    assert r.status_code == 200
    assert client.get("/api/v1/auth/me", headers=h).status_code == 401


def test_admin_cannot_demote_self(client, admin_headers):
    uid = client.get("/api/v1/auth/me", headers=admin_headers).json()["id"]
    assert client.patch(f"/api/v1/users/{uid}", json={"role": "viewer"}, headers=admin_headers).status_code == 400


def test_validation_errors_are_clean(client):
    r = client.post("/api/v1/auth/login", json={"username": ""})
    assert r.status_code == 422
    assert r.json()["detail"] == "Validation error"
