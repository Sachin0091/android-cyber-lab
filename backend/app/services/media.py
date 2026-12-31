"""Upload validation and storage.

Defences:
* streaming size cap (MAX_UPLOAD_MB) - never buffers the full file in memory
* content sniffing by magic bytes; the client-declared MIME type is not trusted
* allow-list of media/document types; executables, archives, APKs, HTML, SVG rejected
* random on-disk names outside any web root; original name is sanitised and only
  ever returned in a Content-Disposition: attachment header
"""
from __future__ import annotations

import hashlib
import os
import re
import unicodedata
import uuid
from dataclasses import dataclass
from pathlib import Path

from fastapi import UploadFile

from app.core.config import get_settings

CHUNK = 1024 * 1024

ALLOWED_MIME = {
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/webp",
    "image/heic",
    "video/mp4",
    "video/quicktime",
    "video/3gpp",
    "video/webm",
    "application/pdf",
    "text/plain",
}

_IMAGE_BRANDS = {b"heic", b"heix", b"mif1", b"msf1", b"hevc", b"heim", b"heis", b"avif"}
_QT_BRANDS = {b"qt  "}
_3GP_BRANDS = {b"3gp4", b"3gp5", b"3gp6", b"3g2a"}


class UploadRejected(Exception):
    def __init__(self, reason: str, status_code: int = 415):
        super().__init__(reason)
        self.reason = reason
        self.status_code = status_code


def sniff_mime(head: bytes) -> str | None:
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if len(head) >= 12 and head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in _IMAGE_BRANDS:
            return "image/heic"
        if brand in _QT_BRANDS:
            return "video/quicktime"
        if brand in _3GP_BRANDS:
            return "video/3gpp"
        return "video/mp4"
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "video/webm"
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    if head and b"\x00" not in head:
        try:
            text = head.decode("utf-8")
        except UnicodeDecodeError:
            # might be a multi-byte char cut at the chunk boundary
            try:
                text = head[:-3].decode("utf-8")
            except UnicodeDecodeError:
                return None
        lowered = text.lstrip().lower()
        if lowered.startswith(("<!doctype", "<html", "<svg", "<?xml", "<script")):
            return None  # active content is never accepted
        return "text/plain"
    return None


def kind_for(mime: str) -> str:
    if mime.startswith("image/"):
        return "photo"
    if mime.startswith("video/"):
        return "video"
    return "document"


def sanitize_filename(name: str | None) -> str:
    name = unicodedata.normalize("NFKC", os.path.basename(name or "upload"))
    name = re.sub(r"[^\w .()-]", "_", name).strip(" .")
    return (name or "upload")[:200]


@dataclass
class StoredFile:
    stored_name: str
    mime_type: str
    size_bytes: int
    sha256: str
    original_name: str


def media_root() -> Path:
    root = Path(get_settings().media_dir)
    root.mkdir(parents=True, exist_ok=True)
    return root


async def store_upload(upload: UploadFile) -> StoredFile:
    settings = get_settings()
    limit = settings.max_upload_bytes
    stored_name = uuid.uuid4().hex
    path = media_root() / stored_name
    digest = hashlib.sha256()
    size = 0
    mime: str | None = None
    try:
        with open(path, "wb") as fh:
            while True:
                chunk = await upload.read(CHUNK)
                if not chunk:
                    break
                if mime is None:
                    mime = sniff_mime(chunk[:4096])
                    if mime is None or mime not in ALLOWED_MIME:
                        raise UploadRejected("file type not allowed (content sniffing)")
                    declared = (upload.content_type or "").split(";")[0].strip().lower()
                    if declared and declared != "application/octet-stream":
                        if declared.split("/")[0] != mime.split("/")[0] and not (
                            declared == "text/plain" and mime == "text/plain"
                        ):
                            raise UploadRejected(f"declared type {declared} does not match content {mime}")
                size += len(chunk)
                if size > limit:
                    raise UploadRejected(f"file exceeds {settings.max_upload_mb} MB limit", 413)
                digest.update(chunk)
                fh.write(chunk)
        if size == 0 or mime is None:
            raise UploadRejected("empty file", 400)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    os.chmod(path, 0o600)
    return StoredFile(
        stored_name=stored_name,
        mime_type=mime,
        size_bytes=size,
        sha256=digest.hexdigest(),
        original_name=sanitize_filename(upload.filename),
    )


def file_path(stored_name: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", stored_name):
        raise ValueError("invalid stored name")
    return media_root() / stored_name
