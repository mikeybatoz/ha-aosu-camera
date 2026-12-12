"""Typed shape of what one running stream reports to diagnostics."""

from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict

if TYPE_CHECKING:
    from custom_components.tuya_ipc_p2p.tuya_ipc_p2p_sdk.audio import (
        AudioPacketMetadata,
    )
    from custom_components.tuya_ipc_p2p.tuya_ipc_p2p_sdk.stream_session import (
        ControlReplySummary,
    )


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
    audio_records: int
    audio_decrypt_failures: int
    audio_record_bytes: int
    audio_rtp_packets: int
    audio_empty_rtp_packets: int
    audio_rtp_payload_types: dict[str, int]
    audio_record_prefix_hex: str | None
    audio_last_packet_metadata: AudioPacketMetadata | None
    audio_sequence_gaps: int
    audio_packets_recent: bool
    audio_control_reply_metadata: list[ControlReplySummary]
    audio_parser_rejected_packets: int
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
