"""
The channel-0 control protocol, which is what releases the video.

Messages are plaintext packets, PKCS#7-padded and AES-CBC'd into records
exactly like media — the client's records under the offer key, the device's
under the answer key. All fields are little-endian::

    magic  uint32 = 0x12345678
    type   uint32                 # 1 = auth, otherwise a control/IOCtrl command
    -- auth:     username[32] "admin" ‖ cred[32] ‖ reserved[32]
    -- control:  flag uint32 ‖ subCmd uint32 ‖ len uint32 ‖ payload[len]

The device answers each message on conversation 0 and only then opens the video
conversation.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .crypto import md5_hex

if TYPE_CHECKING:
    from .json_types import JsonValue

CONTROL_MAGIC = 0x12345678
TYPE_AUTH = 1
AUTH_USERNAME = "admin"

_AUTH_FIELD_LENGTH = 32
_AUTH_BODY_LENGTH = _AUTH_FIELD_LENGTH * 3
_COMMAND_HEADER_LENGTH = 20
_MINIMUM_PACKET_LENGTH = 8

_CAPABILITY_PAYLOAD = (
    b'{"cmd":"capability_exchange_req","protocol_version":1,'
    b'"data":{"capabilities":{"opus_encode":1,"opus_decode":1}}}\x00'
)
_AUDIO_FIELD_MARKERS = (
    "audio",
    "codec",
    "opus",
    "pcm",
    "g711",
    "sample",
    "rate",
    "channel",
    "bitwidth",
    "frequency",
    "mute",
    "payloadtype",
)
_SENSITIVE_FIELD_MARKERS = ("key", "token", "password", "secret", "auth", "uid")
_MAX_AUDIO_METADATA_FIELDS = 32


@dataclass(frozen=True, slots=True)
class ControlPacket:
    """One decoded channel-0 message."""

    type: int
    flag: int
    sub_command: int
    payload: bytes


def auth_credential(device_password: str, local_key: str) -> str:
    """Return the channel-0 auth token, ``md5(password + "||" + localKey)``."""
    return md5_hex(f"{device_password}||{local_key}")


def build_auth(username: str, credential: str) -> bytes:
    """Build the type-1 auth packet."""
    body = bytearray(_AUTH_BODY_LENGTH)
    body[0 : len(username)] = username.encode()
    body[_AUTH_FIELD_LENGTH : _AUTH_FIELD_LENGTH + len(credential)] = (
        credential.encode()
    )
    return (
        CONTROL_MAGIC.to_bytes(4, "little")
        + TYPE_AUTH.to_bytes(4, "little")
        + bytes(body)
    )


def build_command(
    packet_type: int, flag: int, sub_command: int, payload: bytes
) -> bytes:
    """Build one control or IOCtrl command packet."""
    return b"".join(
        (
            CONTROL_MAGIC.to_bytes(4, "little"),
            (packet_type & 0xFFFFFFFF).to_bytes(4, "little"),
            flag.to_bytes(4, "little"),
            (sub_command & 0xFFFFFFFF).to_bytes(4, "little"),
            len(payload).to_bytes(4, "little"),
            payload,
        )
    )


def _uint32(value: int) -> bytes:
    """Encode one little-endian command argument."""
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def build_audio_talk_params(session_index: int = 0) -> bytes:
    """Build the SDK's GetAudioTalkParams command for one live session."""
    return build_command(2, 0, 0x02, _uint32(session_index))


def start_sequence(credential: str, username: str = AUTH_USERNAME) -> tuple[bytes, ...]:
    """
    Return the ordered channel-0 burst that brings the video up.

    Only the auth credential is session-specific; the control commands that
    follow it are fixed.
    """
    return (
        build_auth(username, credential),
        build_command(0, 0, 0x0A, _uint32(0x00010001)),
        build_command(0, 0, 0x15, _CAPABILITY_PAYLOAD),
        build_audio_talk_params(session_index=0),
        build_command(0x00010004, 0, 0x09, _uint32(0) + _uint32(4)),
        build_command(0x00010003, 0, 0x06, _uint32(0) + _uint32(0)),
        build_command(0x00010005, 0, 0x00040006, _uint32(0) + _uint32(4)),
    )


def build_audio_talk_start(session_index: int = 0) -> bytes:
    """Build the Tuya IPC audio-talk start command used by ThingCameraSDK.

    The APK calls ``StartAudioTalk(0, ...)`` for its live session and sends
    two little-endian uint32 values: session index 0 and operation 0 (start).
    The command is type 8 with a zero flag and an eight-byte payload.
    """
    return build_command(8, 0, 0, _uint32(session_index) + _uint32(0))


def build_audio_talk_stop(session_index: int = 0) -> bytes:
    """Build the corresponding speaker-stop command from the APK call path."""
    return build_command(0, 0, 0, _uint32(session_index) + _uint32(1))


def is_control(plaintext: bytes) -> bool:
    """Whether a decrypted record is a channel-0 message rather than media."""
    return (
        len(plaintext) >= _MINIMUM_PACKET_LENGTH
        and int.from_bytes(plaintext[0:4], "little") == CONTROL_MAGIC
    )


def parse_control(plaintext: bytes) -> ControlPacket | None:
    """Decode one channel-0 message, or return None when the magic is absent."""
    if len(plaintext) < _COMMAND_HEADER_LENGTH or not is_control(plaintext):
        return None
    length = int.from_bytes(plaintext[16:20], "little")
    available = len(plaintext) - _COMMAND_HEADER_LENGTH
    end = _COMMAND_HEADER_LENGTH + min(length, available)
    return ControlPacket(
        type=int.from_bytes(plaintext[4:8], "little"),
        flag=int.from_bytes(plaintext[8:12], "little"),
        sub_command=int.from_bytes(plaintext[12:16], "little"),
        payload=plaintext[_COMMAND_HEADER_LENGTH:end],
    )


def audio_metadata_from_control_payload(payload: bytes) -> dict[str, JsonValue]:
    """Extract audio-related JSON fields without retaining arbitrary replies."""
    try:
        value: object = json.loads(payload.rstrip(b"\x00").decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as _exception:
        return {}

    fields: dict[str, JsonValue] = {}

    def collect(current: object, path: str, depth: int) -> None:
        if depth > 6 or len(fields) >= _MAX_AUDIO_METADATA_FIELDS:
            return
        if isinstance(current, dict):
            for name, child in current.items():
                if not isinstance(name, str):
                    continue
                normalized = name.casefold().replace("_", "").replace("-", "")
                child_path = f"{path}.{name}" if path else name
                relevant = any(marker in normalized for marker in _AUDIO_FIELD_MARKERS)
                sensitive = any(
                    marker in normalized for marker in _SENSITIVE_FIELD_MARKERS
                )
                if (
                    relevant
                    and not sensitive
                    and isinstance(child, (str, int, float, bool, type(None)))
                ):
                    fields[child_path] = (
                        child[:128] if isinstance(child, str) else child
                    )
                collect(child, child_path, depth + 1)
        elif isinstance(current, list):
            for index, child in enumerate(current[:16]):
                collect(child, f"{path}[{index}]", depth + 1)
        elif isinstance(current, str) and path.rsplit(".", 1)[-1] in {
            "data",
            "result",
            "payload",
        }:
            try:
                nested: object = json.loads(current)
            except json.JSONDecodeError:
                return
            collect(nested, path, depth + 1)

    collect(value, "", 0)
    return fields
