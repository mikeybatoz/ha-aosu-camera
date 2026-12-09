"""Typed shape of what one running stream reports to diagnostics."""

from __future__ import annotations

from typing import TypedDict


class TuyaIpcP2pStreamDiagnostics(TypedDict):
    """What a supervised stream reports about itself."""

    running: bool
    streaming: bool
    motion_detected: bool
    viewer_count: int
    last_frame_bytes: int | None
    stage: str
    last_error_type: str | None
    media_records: int
    media_decrypt_failures: int
    control_records: int
    media_packets: int
    access_units: int
    rtp_sequence_gaps: int
    parser_rejected_packets: int
    conversation_segments: dict[str, int]
    conversation_pushes: dict[str, int]
    conversation_messages: dict[str, int]
    conversation_message_bytes: dict[str, int]
    invalid_segments: int
