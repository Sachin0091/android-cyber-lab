"""Request/response schemas. All device-supplied input is validated here."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Role = Literal["admin", "analyst", "viewer"]
SessionType = Literal["screen", "camera", "microphone", "location"]
Severity = Literal["info", "low", "medium", "high", "critical"]
PermissionState = Literal["granted", "denied", "not_requested", "unavailable"]
DiagnosticAction = Literal[
    "get_android_version",
    "get_battery_status",
    "get_storage_status",
    "get_device_model",
    "get_network_info",
    "check_app_status",
]

# Only these permission keys are accepted from devices; anything else is dropped.
KNOWN_PERMISSIONS = {
    "camera",
    "microphone",
    "location_fine",
    "location_coarse",
    "notifications",
    "read_media_images",
    "read_media_video",
    "read_media_visual_user_selected",
}

MAX_JSON_BYTES = 4096


def _check_json_size(v: dict[str, Any]) -> dict[str, Any]:
    import json

    if len(json.dumps(v, default=str)) > MAX_JSON_BYTES:
        raise ValueError(f"payload exceeds {MAX_JSON_BYTES} bytes")
    return v


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------- auth / users
class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class UserOut(ORM):
    id: str
    username: str
    role: Role
    is_active: bool
    created_at: datetime
    last_login_at: datetime | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: UserOut


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    password: str = Field(min_length=10, max_length=256)
    role: Role = "analyst"


class UserUpdate(BaseModel):
    role: Role | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=10, max_length=256)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=10, max_length=256)


class WsTicketResponse(BaseModel):
    ticket: str
    expires_in: int


# ---------------------------------------------------------------- enrollment
class EnrollmentCreate(BaseModel):
    label: str = Field(default="", max_length=120)
    max_uses: int = Field(default=1, ge=1, le=50)
    ttl_minutes: int = Field(default=60, ge=5, le=10080)


class EnrollmentOut(ORM):
    id: str
    label: str
    created_at: datetime
    expires_at: datetime
    max_uses: int
    uses: int
    revoked: bool
    token: str | None = None  # only populated once at creation


# ---------------------------------------------------------------- devices
class DeviceRegisterRequest(BaseModel):
    enrollment_token: str = Field(min_length=8, max_length=128)
    lab_identifier: str = Field(pattern=r"^LAB-[A-Z0-9]{4,32}$")
    display_name: str = Field(default="", max_length=120)
    manufacturer: str = Field(default="", max_length=80)
    model: str = Field(default="", max_length=80)
    android_version: str = Field(default="", max_length=32)
    sdk_int: int = Field(default=0, ge=0, le=100)
    app_version: str = Field(default="", max_length=32)


class DeviceRegisterResponse(BaseModel):
    device_id: str
    device_secret: str
    access_token: str
    expires_at: datetime


class DeviceTokenRequest(BaseModel):
    device_id: str = Field(min_length=36, max_length=36)
    device_secret: str = Field(min_length=16, max_length=128)


class DeviceTokenResponse(BaseModel):
    access_token: str
    expires_at: datetime


class HeartbeatRequest(BaseModel):
    battery_level: int | None = Field(default=None, ge=0, le=100)
    charging: bool | None = None
    network_type: str | None = Field(default=None, max_length=32, pattern=r"^[a-zA-Z0-9_ -]*$")
    storage_free_bytes: int | None = Field(default=None, ge=0, le=2**50)
    storage_total_bytes: int | None = Field(default=None, ge=0, le=2**50)
    app_version: str | None = Field(default=None, max_length=32)
    permissions: dict[str, PermissionState] = Field(default_factory=dict)
    extra: dict[str, Any] = Field(default_factory=dict)

    @field_validator("permissions")
    @classmethod
    def _known_perms(cls, v: dict[str, str]) -> dict[str, str]:
        return {k: s for k, s in v.items() if k in KNOWN_PERMISSIONS}

    @field_validator("extra")
    @classmethod
    def _extra_size(cls, v: dict[str, Any]) -> dict[str, Any]:
        return _check_json_size(v)


class HeartbeatResponse(BaseModel):
    status: str
    server_time: datetime
    pending_commands: int


class DeviceOut(ORM):
    id: str
    lab_identifier: str
    display_name: str
    manufacturer: str
    model: str
    android_version: str
    sdk_int: int
    app_version: str
    status: str
    registered_at: datetime
    last_heartbeat_at: datetime | None
    last_ip: str | None
    battery_level: int | None
    charging: bool | None
    network_type: str | None
    storage_free_bytes: int | None
    storage_total_bytes: int | None
    permissions: dict[str, Any]
    telemetry: dict[str, Any]
    online: bool = False


class DeviceUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=120)


# ---------------------------------------------------------------- events / alerts
class EventCreate(BaseModel):
    event_type: str = Field(max_length=64)
    description: str = Field(default="", max_length=500)
    session_id: str | None = Field(default=None, max_length=36)
    data: dict[str, Any] = Field(default_factory=dict)

    @field_validator("data")
    @classmethod
    def _size(cls, v: dict[str, Any]) -> dict[str, Any]:
        return _check_json_size(v)


class EventOut(ORM):
    id: str
    device_id: str | None
    session_id: str | None
    event_type: str
    severity: Severity
    description: str
    data: dict[str, Any]
    source: str
    simulated: bool
    mitre_technique: str | None
    created_at: datetime


class AlertOut(ORM):
    id: str
    event_id: str | None
    device_id: str | None
    rule: str
    title: str
    severity: Severity
    status: str
    simulated: bool
    created_at: datetime
    acknowledged_by: str | None
    acknowledged_at: datetime | None


class Page(BaseModel):
    total: int
    items: list[Any]


# ---------------------------------------------------------------- sessions
class SessionCreate(BaseModel):
    device_id: str | None = Field(default=None, max_length=36)  # required for dashboard callers
    session_type: SessionType


class SessionStop(BaseModel):
    reason: str = Field(default="stopped by operator", max_length=120)


class SessionOut(ORM):
    id: str
    device_id: str
    session_type: SessionType
    status: str
    initiated_by: str
    requested_by: str | None
    created_at: datetime
    started_at: datetime | None
    ended_at: datetime | None
    expires_at: datetime
    end_reason: str | None
    stopped_by: str | None


# ---------------------------------------------------------------- commands
class CommandCreate(BaseModel):
    action: DiagnosticAction


class CommandOut(ORM):
    id: str
    device_id: str
    action: str
    status: str
    result: dict[str, Any] | None
    created_by: str | None
    created_at: datetime
    completed_at: datetime | None


# ---------------------------------------------------------------- media / files
class MediaOut(ORM):
    id: str
    device_id: str
    direction: str
    kind: str
    source: str
    original_name: str
    mime_type: str
    size_bytes: int
    sha256: str
    status: str
    meta: dict[str, Any]
    uploaded_by: str | None
    created_at: datetime


class FileEntry(BaseModel):
    name: str = Field(max_length=255)
    size_bytes: int = Field(ge=0, le=2**50)
    mime_type: str = Field(default="application/octet-stream", max_length=100)
    last_modified: datetime | None = None
    is_directory: bool = False


class FileListingCreate(BaseModel):
    directory_name: str = Field(max_length=255)
    entries: list[FileEntry] = Field(max_length=500)


class FileListingOut(ORM):
    id: str
    device_id: str
    directory_name: str
    entries: list[dict[str, Any]]
    created_at: datetime


class LocationOut(ORM):
    id: int
    device_id: str
    session_id: str
    latitude: float
    longitude: float
    accuracy_m: float | None
    recorded_at: datetime


class TelemetryOut(ORM):
    battery_level: int | None
    charging: bool | None
    network_type: str | None
    storage_free_bytes: int | None
    created_at: datetime


class AuditOut(ORM):
    id: int
    actor_type: str
    actor_id: str | None
    action: str
    target_type: str | None
    target_id: str | None
    outcome: str
    ip: str | None
    details: dict[str, Any]
    created_at: datetime


# ---------------------------------------------------------------- simulations
class SimulationRun(BaseModel):
    device_id: str | None = Field(default=None, max_length=36)


class ShellCommand(BaseModel):
    command: str = Field(min_length=0, max_length=200)
    device_id: str | None = Field(default=None, max_length=36)
