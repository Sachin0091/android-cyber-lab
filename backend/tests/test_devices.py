from tests.conftest import enroll, register_device


def test_register_requires_valid_enrollment(client, admin_headers):
    body = {"enrollment_token": "ENR-NOTREAL123", "lab_identifier": "LAB-ABCD1234"}
    assert client.post("/api/v1/devices/register", json=body).status_code == 401


def test_register_validates_identifier(client, admin_headers):
    token = enroll(client, admin_headers)
    r = client.post("/api/v1/devices/register", json={"enrollment_token": token, "lab_identifier": "../../etc/passwd"})
    assert r.status_code == 422


def test_enrollment_single_use(client, admin_headers):
    token = enroll(client, admin_headers, max_uses=1)
    ok = client.post("/api/v1/devices/register", json={"enrollment_token": token, "lab_identifier": "LAB-ONE11111"})
    assert ok.status_code == 201
    again = client.post("/api/v1/devices/register", json={"enrollment_token": token, "lab_identifier": "LAB-TWO22222"})
    assert again.status_code == 401


def test_register_and_list(client, admin_headers):
    dev = register_device(client, admin_headers)
    devices = client.get("/api/v1/devices", headers=admin_headers).json()
    assert len(devices) == 1
    d = devices[0]
    assert d["id"] == dev["device_id"] and d["model"] == "Pixel 8" and d["status"] == "authorized"
    assert "secret_hash" not in d
    events = client.get("/api/v1/events?event_type=device.registered", headers=admin_headers).json()
    assert events["total"] == 1


def test_device_token_exchange(client, admin_headers):
    dev = register_device(client, admin_headers)
    r = client.post("/api/v1/devices/token", json={"device_id": dev["device_id"], "device_secret": dev["device_secret"]})
    assert r.status_code == 200
    bad = client.post("/api/v1/devices/token", json={"device_id": dev["device_id"], "device_secret": "x" * 40})
    assert bad.status_code == 401
    alerts = client.get("/api/v1/alerts", headers=admin_headers).json()
    assert any(a["rule"] == "device_auth_failure" for a in alerts)


def test_heartbeat_updates_device(client, admin_headers):
    dev = register_device(client, admin_headers)
    r = client.post(
        f"/api/v1/devices/{dev['device_id']}/heartbeat",
        headers=dev["headers"],
        json={"battery_level": 77, "charging": True, "network_type": "wifi", "storage_free_bytes": 1000,
              "storage_total_bytes": 5000, "permissions": {"camera": "granted", "bogus_perm": "granted"}},
    )
    assert r.status_code == 200, r.text
    d = client.get(f"/api/v1/devices/{dev['device_id']}", headers=admin_headers).json()
    assert d["battery_level"] == 77 and d["charging"] is True and d["online"] is True
    assert d["permissions"] == {"camera": "granted"}  # unknown permission keys dropped
    tele = client.get(f"/api/v1/devices/{dev['device_id']}/telemetry", headers=admin_headers).json()
    assert tele[-1]["battery_level"] == 77


def test_heartbeat_validation(client, admin_headers):
    dev = register_device(client, admin_headers)
    r = client.post(f"/api/v1/devices/{dev['device_id']}/heartbeat", headers=dev["headers"], json={"battery_level": 500})
    assert r.status_code == 422
    r = client.post(f"/api/v1/devices/{dev['device_id']}/heartbeat", headers=dev["headers"],
                    json={"network_type": "<script>alert(1)</script>"})
    assert r.status_code == 422


def test_device_isolation(client, admin_headers):
    a = register_device(client, admin_headers)
    b = register_device(client, admin_headers)
    r = client.post(f"/api/v1/devices/{b['device_id']}/heartbeat", headers=a["headers"], json={"battery_level": 1})
    assert r.status_code == 403
    # device tokens cannot use dashboard APIs
    assert client.get("/api/v1/devices", headers=a["headers"]).status_code == 401
    # user tokens cannot impersonate devices
    assert client.post(f"/api/v1/devices/{a['device_id']}/heartbeat", headers=admin_headers, json={}).status_code == 401


def test_permission_events_and_dangerous_combo(client, admin_headers):
    dev = register_device(client, admin_headers)
    url = f"/api/v1/devices/{dev['device_id']}/heartbeat"
    client.post(url, headers=dev["headers"], json={"permissions": {"camera": "not_requested", "microphone": "denied"}})
    client.post(url, headers=dev["headers"],
                json={"permissions": {"camera": "granted", "microphone": "granted", "location_fine": "granted"}})
    client.post(url, headers=dev["headers"], json={"permissions": {"camera": "denied"}})
    ev = client.get(f"/api/v1/events?device_id={dev['device_id']}&event_type=permission", headers=admin_headers).json()["items"]
    types = [e["event_type"] for e in ev]
    assert "permission.granted" in types and "permission.revoked" in types and "permission.denied" in types
    granted_cam = [e for e in ev if e["event_type"] == "permission.granted" and e["data"]["permission"] == "camera"][0]
    assert granted_cam["severity"] == "medium"  # server-assigned
    combo = client.get("/api/v1/events?event_type=permissions.dangerous_combination", headers=admin_headers).json()
    assert combo["total"] == 1
    alerts = client.get("/api/v1/alerts", headers=admin_headers).json()
    assert any(a["severity"] == "high" for a in alerts)


def test_revoke_device_blocks_access(client, admin_headers):
    dev = register_device(client, admin_headers)
    assert client.post(f"/api/v1/devices/{dev['device_id']}/revoke", headers=admin_headers).status_code == 200
    hb = client.post(f"/api/v1/devices/{dev['device_id']}/heartbeat", headers=dev["headers"], json={})
    assert hb.status_code == 401  # token_version bumped
    tok = client.post("/api/v1/devices/token", json={"device_id": dev["device_id"], "device_secret": dev["device_secret"]})
    assert tok.status_code == 403
    assert client.post(f"/api/v1/devices/{dev['device_id']}/authorize", headers=admin_headers).status_code == 200
    tok = client.post("/api/v1/devices/token", json={"device_id": dev["device_id"], "device_secret": dev["device_secret"]})
    assert tok.status_code == 200


def test_diagnostic_commands(client, admin_headers):
    dev = register_device(client, admin_headers)
    bad = client.post(f"/api/v1/devices/{dev['device_id']}/commands", json={"action": "rm -rf /"}, headers=admin_headers)
    assert bad.status_code == 422  # arbitrary commands are impossible
    r = client.post(f"/api/v1/devices/{dev['device_id']}/commands", json={"action": "get_battery_status"}, headers=admin_headers)
    assert r.status_code == 201
    cid = r.json()["id"]
    assert r.json()["status"] == "queued"  # device not connected
    res = client.post(f"/api/v1/devices/{dev['device_id']}/commands/{cid}/result", headers=dev["headers"],
                      json={"ok": True, "result": {"level": 80}})
    assert res.status_code == 200 and res.json()["status"] == "completed"
    cmds = client.get(f"/api/v1/devices/{dev['device_id']}/commands", headers=admin_headers).json()
    assert cmds[0]["result"] == {"level": 80}


def test_file_listing_share(client, admin_headers):
    dev = register_device(client, admin_headers)
    r = client.post(f"/api/v1/devices/{dev['device_id']}/file-listings", headers=dev["headers"],
                    json={"directory_name": "Documents", "entries": [{"name": "a.txt", "size_bytes": 3, "mime_type": "text/plain"}]})
    assert r.status_code == 201
    lst = client.get(f"/api/v1/devices/{dev['device_id']}/file-listings", headers=admin_headers).json()
    assert lst[0]["entries"][0]["name"] == "a.txt"


def test_device_can_submit_only_allowed_events(client, admin_headers):
    dev = register_device(client, admin_headers)
    ok = client.post("/api/v1/events", headers=dev["headers"], json={"event_type": "app.started", "description": "hi"})
    assert ok.status_code == 201 and ok.json()["severity"] == "info" and ok.json()["source"] == "device"
    forged = client.post("/api/v1/events", headers=dev["headers"],
                         json={"event_type": "device.revoked", "description": "fake", "severity": "critical"})
    assert forged.status_code == 422
    big = client.post("/api/v1/events", headers=dev["headers"],
                      json={"event_type": "app.started", "data": {"x": "A" * 10000}})
    assert big.status_code == 422
