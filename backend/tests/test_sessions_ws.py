"""End-to-end consent + WebRTC signaling flows over real WebSockets."""
import asyncio

import pytest
from starlette.websockets import WebSocketDisconnect

from tests.conftest import make_user, recv_until, register_device, ws_ticket

SDP_OFFER = "v=0\r\no=- 1 2 IN IP4 127.0.0.1\r\ns=-\r\nt=0 0\r\nm=video 9 UDP/TLS/RTP/SAVPF 96\r\n"


def _device_ws(client, dev):
    return client.websocket_connect(f"/ws/devices/{dev['device_id']}", headers=dev["headers"])


def _dash_ws(client, headers):
    return client.websocket_connect(f"/ws/dashboard?ticket={ws_ticket(client, headers)}")


def test_ws_rejects_unauthenticated(client, admin_headers):
    dev = register_device(client, admin_headers)
    other = register_device(client, admin_headers)
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/ws/devices/{dev['device_id']}") as ws:
            ws.receive_json()
    # token of another device
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/ws/devices/{dev['device_id']}", headers=other["headers"]) as ws:
            ws.receive_json()
    # user ticket on device endpoint
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/ws/devices/{dev['device_id']}?ticket={ws_ticket(client, admin_headers)}") as ws:
            ws.receive_json()
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws/dashboard?ticket=invalid") as ws:
            ws.receive_json()


def test_ws_ticket_single_use(client, admin_headers):
    ticket = ws_ticket(client, admin_headers)
    with client.websocket_connect(f"/ws/dashboard?ticket={ticket}") as ws:
        assert ws.receive_json()["type"] == "hello"
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/ws/dashboard?ticket={ticket}") as ws:
            ws.receive_json()


def test_ws_rejects_foreign_origin(client, admin_headers):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/ws/dashboard?ticket={ws_ticket(client, admin_headers)}",
                                      headers={"origin": "https://evil.example"}) as ws:
            ws.receive_json()


def test_session_requires_connected_device(client, admin_headers):
    dev = register_device(client, admin_headers)
    r = client.post("/api/v1/sessions", json={"device_id": dev["device_id"], "session_type": "screen"}, headers=admin_headers)
    assert r.status_code == 409


def test_full_consent_and_signaling_flow(client, admin_headers):
    dev = register_device(client, admin_headers)
    with _device_ws(client, dev) as dws, _dash_ws(client, admin_headers) as uws:
        assert dws.receive_json()["type"] == "hello"
        assert uws.receive_json()["type"] == "hello"
        dws.send_json({"type": "heartbeat", "data": {"battery_level": 55, "network_type": "wifi"}})
        tele = recv_until(uws, "device.telemetry")
        assert tele["telemetry"]["battery_level"] == 55

        r = client.post("/api/v1/sessions", json={"device_id": dev["device_id"], "session_type": "screen"}, headers=admin_headers)
        assert r.status_code == 201, r.text
        sid = r.json()["id"]
        assert r.json()["status"] == "pending"

        req = recv_until(dws, "session.request")
        assert req["session_id"] == sid and req["session_type"] == "screen"

        # signaling before consent is refused
        uws.send_json({"type": "webrtc.join", "session_id": sid})
        assert recv_until(uws, "webrtc.error")["error"] == "session not active"

        dws.send_json({"type": "session.accept", "session_id": sid})
        assert recv_until(dws, "session.active")["session"]["status"] == "active"
        upd = recv_until(uws, "session.update")
        while upd["session"]["status"] != "active":
            upd = recv_until(uws, "session.update")

        uws.send_json({"type": "webrtc.join", "session_id": sid})
        recv_until(uws, "webrtc.joined")
        assert recv_until(dws, "webrtc.viewer_joined")["session_id"] == sid

        dws.send_json({"type": "webrtc.offer", "session_id": sid, "sdp": SDP_OFFER})
        offer = recv_until(uws, "webrtc.offer")
        assert offer["sdp"] == SDP_OFFER

        uws.send_json({"type": "webrtc.answer", "session_id": sid, "sdp": "v=0 answer"})
        assert recv_until(dws, "webrtc.answer")["sdp"] == "v=0 answer"

        dws.send_json({"type": "webrtc.ice", "session_id": sid,
                       "candidate": {"candidate": "candidate:1 1 udp 1 10.0.0.2 5000 typ host", "sdpMid": "0", "sdpMLineIndex": 0}})
        assert recv_until(uws, "webrtc.ice")["candidate"]["sdpMid"] == "0"

        stop = client.post(f"/api/v1/sessions/{sid}/stop", json={"reason": "demo finished"}, headers=admin_headers)
        assert stop.status_code == 200 and stop.json()["status"] == "stopped"
        assert recv_until(dws, "session.stop")["session_id"] == sid

        # signaling after stop is refused
        uws.send_json({"type": "webrtc.answer", "session_id": sid, "sdp": "late"})
        assert recv_until(uws, "webrtc.error")["error"] == "session not active"

    logs = client.get("/api/v1/audit-logs?action=session", headers=admin_headers).json()["items"]
    actions = {l["action"] for l in logs}
    assert {"session.create", "session.consent", "session.stop"} <= actions


def test_device_denies_session(client, admin_headers):
    dev = register_device(client, admin_headers)
    with _device_ws(client, dev) as dws:
        dws.receive_json()
        sid = client.post("/api/v1/sessions", json={"device_id": dev["device_id"], "session_type": "camera"},
                          headers=admin_headers).json()["id"]
        recv_until(dws, "session.request")
        dws.send_json({"type": "session.deny", "session_id": sid, "reason": "user tapped Deny"})
        dws.send_json({"type": "ping"})
        recv_until(dws, "pong")
    s = client.get(f"/api/v1/sessions/{sid}", headers=admin_headers).json()
    assert s["status"] == "denied" and s["end_reason"] == "user tapped Deny"


def test_device_initiated_location_session(client, admin_headers):
    dev = register_device(client, admin_headers)
    with _device_ws(client, dev) as dws, _dash_ws(client, admin_headers) as uws:
        dws.receive_json()
        uws.receive_json()
        dws.send_json({"type": "session.start", "session_type": "location", "client_ref": "abc"})
        created = recv_until(dws, "session.created")
        sid = created["session"]["id"]
        assert created["client_ref"] == "abc"
        # location before acceptance is ignored
        dws.send_json({"type": "session.accept", "session_id": sid})
        recv_until(dws, "session.active")
        dws.send_json({"type": "location", "session_id": sid, "latitude": 48.85, "longitude": 2.35, "accuracy_m": 12})
        loc = recv_until(uws, "location.update")
        assert loc["latitude"] == 48.85
        dws.send_json({"type": "location", "session_id": sid, "latitude": 999, "longitude": 2.35})
        assert recv_until(dws, "error")["error"] == "invalid message"
        dws.send_json({"type": "session.stop", "session_id": sid})
        dws.send_json({"type": "ping"})
        recv_until(dws, "pong")
    pts = client.get(f"/api/v1/devices/{dev['device_id']}/locations", headers=admin_headers).json()
    assert len(pts) == 1
    assert client.get(f"/api/v1/sessions/{sid}", headers=admin_headers).json()["status"] == "stopped"
    first_fix = client.get("/api/v1/events?event_type=location.first_fix", headers=admin_headers).json()
    assert first_fix["total"] == 1


def test_duplicate_session_rejected(client, admin_headers):
    dev = register_device(client, admin_headers)
    with _device_ws(client, dev) as dws:
        dws.receive_json()
        body = {"device_id": dev["device_id"], "session_type": "microphone"}
        assert client.post("/api/v1/sessions", json=body, headers=admin_headers).status_code == 201
        assert client.post("/api/v1/sessions", json=body, headers=admin_headers).status_code == 409


def test_device_cannot_touch_other_device_session(client, admin_headers):
    a = register_device(client, admin_headers)
    b = register_device(client, admin_headers)
    with _device_ws(client, a) as aws, _device_ws(client, b) as bws:
        aws.receive_json()
        bws.receive_json()
        sid = client.post("/api/v1/sessions", json={"device_id": a["device_id"], "session_type": "screen"},
                          headers=admin_headers).json()["id"]
        bws.send_json({"type": "session.accept", "session_id": sid})
        assert recv_until(bws, "session.error")["error"] == "session not pending"
        # b cannot read a's session over REST either
        assert client.get(f"/api/v1/sessions/{sid}", headers=b["headers"]).status_code == 404
        assert client.post(f"/api/v1/sessions/{sid}/stop", headers=b["headers"]).status_code == 404


def test_viewer_role_cannot_join_media(client, admin_headers):
    viewer = make_user(client, admin_headers, "watcher", "viewer")
    with _dash_ws(client, viewer) as uws:
        uws.receive_json()
        uws.send_json({"type": "webrtc.join", "session_id": "0" * 36})
        assert recv_until(uws, "error")["error"] == "insufficient role for media sessions"


def test_invalid_ws_messages(client, admin_headers):
    dev = register_device(client, admin_headers)
    with _device_ws(client, dev) as dws:
        dws.receive_json()
        dws.send_text("not json")
        assert dws.receive_json()["type"] == "error"
        dws.send_json({"type": "shell.exec", "cmd": "id"})
        assert dws.receive_json()["error"] == "invalid message"
        dws.send_text("x" * (70 * 1024))
        assert dws.receive_json()["error"] == "message too large"


def test_session_expiry(client, admin_headers):
    from datetime import timedelta

    from app.core.database import sessionmaker
    from app.models import MonitoringSession, utcnow
    from app.services.sessions import expire_due

    dev = register_device(client, admin_headers)
    with _device_ws(client, dev) as dws:
        dws.receive_json()
        sid = client.post("/api/v1/sessions", json={"device_id": dev["device_id"], "session_type": "camera"},
                          headers=admin_headers).json()["id"]
        recv_until(dws, "session.request")

        async def _expire():
            async with sessionmaker()() as db:
                s = await db.get(MonitoringSession, sid)
                s.expires_at = utcnow() - timedelta(seconds=1)
                await db.commit()
                return await expire_due(db)

        assert client.portal.call(_expire) == 1
        assert recv_until(dws, "session.stop")["session_id"] == sid
    assert client.get(f"/api/v1/sessions/{sid}", headers=admin_headers).json()["status"] == "expired"


def test_command_delivered_over_ws(client, admin_headers):
    dev = register_device(client, admin_headers)
    with _device_ws(client, dev) as dws:
        dws.receive_json()
        cid = client.post(f"/api/v1/devices/{dev['device_id']}/commands", json={"action": "get_device_model"},
                          headers=admin_headers).json()["id"]
        cmd = recv_until(dws, "command")
        assert cmd["command_id"] == cid and cmd["action"] == "get_device_model"
        dws.send_json({"type": "command.result", "command_id": cid, "ok": True, "result": {"model": "Pixel 8"}})
        dws.send_json({"type": "ping"})
        recv_until(dws, "pong")
    cmds = client.get(f"/api/v1/devices/{dev['device_id']}/commands", headers=admin_headers).json()
    assert cmds[0]["status"] == "completed"


def test_ice_servers_short_lived_turn(client, admin_headers):
    import base64
    import hashlib
    import hmac

    r = client.get("/api/v1/webrtc/ice-servers", headers=admin_headers).json()
    turn = [s for s in r["ice_servers"] if "username" in s][0]
    expected = base64.b64encode(hmac.new(b"unit-test-turn-secret-0123456789", turn["username"].encode(), hashlib.sha1).digest()).decode()
    assert turn["credential"] == expected
    assert int(turn["username"].split(":")[0]) == r["expires_at"]
    assert client.get("/api/v1/webrtc/ice-servers").status_code == 401


def test_stop_all_sessions(client, admin_headers):
    dev = register_device(client, admin_headers)
    with _device_ws(client, dev) as dws:
        dws.receive_json()
        client.post("/api/v1/sessions", json={"device_id": dev["device_id"], "session_type": "screen"}, headers=admin_headers)
        client.post("/api/v1/sessions", json={"device_id": dev["device_id"], "session_type": "camera"}, headers=admin_headers)
        r = client.post("/api/v1/sessions/stop-all", headers=admin_headers)
        assert r.status_code == 200 and len(r.json()) == 2
    active = client.get("/api/v1/sessions?status=pending,active", headers=admin_headers).json()
    assert active == []
