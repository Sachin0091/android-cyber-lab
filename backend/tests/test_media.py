import struct
import zlib

from tests.conftest import make_user, register_device


def _png() -> bytes:
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    raw = b"\x00\xff\x00\x00"
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def _upload(client, dev, name, content, ctype, source="photo_picker"):
    return client.post("/api/v1/media", headers=dev["headers"], files={"file": (name, content, ctype)},
                       data={"source": source, "width": "1", "height": "1"})


def test_upload_and_download_png(client, admin_headers):
    dev = register_device(client, admin_headers)
    r = _upload(client, dev, "holiday.png", _png(), "image/png")
    assert r.status_code == 201, r.text
    item = r.json()
    assert item["kind"] == "photo" and item["mime_type"] == "image/png" and item["meta"]["width"] == 1
    lst = client.get("/api/v1/media", headers=admin_headers).json()
    assert lst[0]["id"] == item["id"]
    dl = client.get(f"/api/v1/media/{item['id']}/download", headers=admin_headers)
    assert dl.status_code == 200 and dl.content == _png()
    assert "attachment" in dl.headers["content-disposition"]
    assert dl.headers["x-content-type-options"] == "nosniff"
    pv = client.get(f"/api/v1/media/{item['id']}/preview", headers=admin_headers)
    assert pv.status_code == 200 and pv.headers["content-type"] == "image/png"
    audit = client.get("/api/v1/audit-logs?action=media", headers=admin_headers).json()["items"]
    assert {"media.upload", "media.download"} <= {a["action"] for a in audit}


def test_reject_executable(client, admin_headers):
    dev = register_device(client, admin_headers)
    r = _upload(client, dev, "evil.png", b"MZ\x90\x00\x03" + b"\x00" * 100, "image/png")
    assert r.status_code == 415
    r = _upload(client, dev, "app.apk", b"PK\x03\x04" + b"\x00" * 100, "application/vnd.android.package-archive")
    assert r.status_code == 415
    alerts = client.get("/api/v1/alerts", headers=admin_headers).json()
    assert any(a["rule"] == "upload_rejected" for a in alerts)


def test_reject_html_and_svg(client, admin_headers):
    dev = register_device(client, admin_headers)
    assert _upload(client, dev, "x.txt", b"<html><script>alert(1)</script>", "text/plain").status_code == 415
    assert _upload(client, dev, "x.svg", b"<svg onload=alert(1)>", "image/svg+xml").status_code == 415


def test_reject_type_mismatch(client, admin_headers):
    dev = register_device(client, admin_headers)
    r = _upload(client, dev, "doc.jpg", b"%PDF-1.7\n...", "image/jpeg")
    assert r.status_code == 415


def test_reject_oversize(client, admin_headers):
    dev = register_device(client, admin_headers)
    big = b"\xff\xd8\xff" + b"\x00" * (1024 * 1024 + 10)
    r = _upload(client, dev, "big.jpg", big, "image/jpeg")
    assert r.status_code == 413


def test_filename_sanitised(client, admin_headers):
    dev = register_device(client, admin_headers)
    r = _upload(client, dev, "../../etc/pa<ss>wd.txt", b"hello lab", "text/plain", source="saf")
    assert r.status_code == 201
    assert r.json()["original_name"] == "pa_ss_wd.txt"


def test_invalid_source_rejected(client, admin_headers):
    dev = register_device(client, admin_headers)
    assert _upload(client, dev, "a.png", _png(), "image/png", source="silent_scan").status_code == 422


def test_viewer_cannot_download(client, admin_headers):
    dev = register_device(client, admin_headers)
    mid = _upload(client, dev, "a.png", _png(), "image/png").json()["id"]
    viewer = make_user(client, admin_headers, "viewer2", "viewer")
    assert client.get(f"/api/v1/media/{mid}/download", headers=viewer).status_code == 403


def test_offer_file_to_device(client, admin_headers):
    dev = register_device(client, admin_headers)
    other = register_device(client, admin_headers)
    r = client.post(f"/api/v1/devices/{dev['device_id']}/offers", headers=admin_headers,
                    files={"file": ("readme.txt", b"Lab instructions", "text/plain")})
    assert r.status_code == 201
    mid = r.json()["id"]
    offers = client.get("/api/v1/devices/me/offers", headers=dev["headers"]).json()
    assert offers[0]["id"] == mid
    assert client.get("/api/v1/devices/me/offers", headers=other["headers"]).json() == []
    assert client.get(f"/api/v1/devices/me/offers/{mid}/download", headers=other["headers"]).status_code == 404
    dl = client.get(f"/api/v1/devices/me/offers/{mid}/download", headers=dev["headers"])
    assert dl.status_code == 200 and dl.content == b"Lab instructions"


def test_delete_media(client, admin_headers):
    dev = register_device(client, admin_headers)
    mid = _upload(client, dev, "a.png", _png(), "image/png").json()["id"]
    assert client.delete(f"/api/v1/media/{mid}", headers=admin_headers).status_code == 204
    assert client.get(f"/api/v1/media/{mid}/download", headers=admin_headers).status_code == 404
