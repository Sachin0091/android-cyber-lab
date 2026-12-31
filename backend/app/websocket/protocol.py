"""Strictly-typed WebSocket message schemas (discriminated on `type`)."""
from __future__ import annotations

from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from app.schemas.api import EventCreate, HeartbeatRequest, SessionType

MAX_MESSAGE_BYTES = 64 * 1024
SID = Annotated[str, Field(min_length=36, max_length=36)]


class _Msg(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IceCandidate(BaseModel):
    candidate: str = Field(max_length=1024)
    sdpMid: str | None = Field(default=None, max_length=64)
    sdpMLineIndex: int | None = Field(default=None, ge=0, le=64)


# ---------------------------------------------------------------- device -> server
class DPing(_Msg):
    type: Literal["ping"]


class DHeartbeat(_Msg):
    type: Literal["heartbeat"]
    data: HeartbeatRequest


class DEvent(_Msg):
    type: Literal["event"]
    data: EventCreate


class DSessionAccept(_Msg):
    type: Literal["session.accept"]
    session_id: SID


class DSessionDeny(_Msg):
    type: Literal["session.deny"]
    session_id: SID
    reason: str = Field(default="denied by device user", max_length=120)


class DSessionStart(_Msg):
    type: Literal["session.start"]
    session_type: SessionType
    client_ref: str = Field(default="", max_length=64)


class DSessionStop(_Msg):
    type: Literal["session.stop"]
    session_id: SID
    reason: str = Field(default="stopped on device", max_length=120)


class DOffer(_Msg):
    type: Literal["webrtc.offer"]
    session_id: SID
    sdp: str = Field(max_length=20000)


class DIce(_Msg):
    type: Literal["webrtc.ice"]
    session_id: SID
    candidate: IceCandidate


class DCommandResult(_Msg):
    type: Literal["command.result"]
    command_id: SID
    ok: bool
    result: dict[str, Any] = Field(default_factory=dict)


class DLocation(_Msg):
    type: Literal["location"]
    session_id: SID
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, ge=0, le=100000)


DeviceMessage = TypeAdapter(
    Annotated[
        Union[DPing, DHeartbeat, DEvent, DSessionAccept, DSessionDeny, DSessionStart, DSessionStop, DOffer, DIce,
              DCommandResult, DLocation],
        Field(discriminator="type"),
    ]
)


# ---------------------------------------------------------------- dashboard -> server
class UPing(_Msg):
    type: Literal["ping"]


class UJoin(_Msg):
    type: Literal["webrtc.join"]
    session_id: SID


class ULeave(_Msg):
    type: Literal["webrtc.leave"]
    session_id: SID


class UAnswer(_Msg):
    type: Literal["webrtc.answer"]
    session_id: SID
    sdp: str = Field(max_length=20000)


class UIce(_Msg):
    type: Literal["webrtc.ice"]
    session_id: SID
    candidate: IceCandidate


DashboardMessage = TypeAdapter(
    Annotated[Union[UPing, UJoin, ULeave, UAnswer, UIce], Field(discriminator="type")]
)
