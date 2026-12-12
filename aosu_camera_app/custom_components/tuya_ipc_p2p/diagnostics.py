"""Diagnostics support for tuya_ipc_p2p."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from homeassistant.components.diagnostics import async_redact_data

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .data import (
        TuyaIpcP2pCameraState,
        TuyaIpcP2pConfigEntry,
        TuyaIpcP2pDiagnosticsEntry,
        TuyaIpcP2pDiagnosticsPayload,
        TuyaIpcP2pStreamDiagnostics,
    )

# The local key is what encrypts the signaling and derives the channel-0
# credential, so it belongs in a dump no more than the password does. The entry
# title is the account email.
TO_REDACT: frozenset[str] = frozenset(
    {"title", "email", "account", "password", "country_code", "local_key"}
)


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,  # noqa: ARG001 -- part of the signature Home Assistant calls
    entry: TuyaIpcP2pConfigEntry,
) -> TuyaIpcP2pDiagnosticsPayload:
    """Return diagnostics for a config entry."""
    diag_entry = cast(
        "TuyaIpcP2pDiagnosticsEntry",
        async_redact_data(
            {
                "title": entry.title,
                "version": entry.version,
                "domain": entry.domain,
                "data": dict(entry.data),
                "options": dict(entry.options),
            },
            set(TO_REDACT),
        ),
    )
    streams: dict[str, TuyaIpcP2pStreamDiagnostics] = {
        device_id: {
            "running": stream.running,
            "streaming": stream.streaming,
            "motion_detected": stream.motion_detected,
            "viewer_count": stream.viewer_count,
            "last_frame_bytes": (
                len(stream.last_frame) if stream.last_frame is not None else None
            ),
            "stage": stream.stage,
            "last_error_type": stream.last_error_type,
            "media_records": stream.media_record_count,
            "media_decrypt_failures": stream.media_decrypt_failures,
            "audio_records": stream.audio_record_count,
            "audio_decrypt_failures": stream.audio_decrypt_failures,
            "audio_record_bytes": stream.audio_record_bytes,
            "audio_rtp_packets": stream.audio_rtp_packet_count,
            "audio_empty_rtp_packets": stream.audio_empty_rtp_packet_count,
            "audio_rtp_payload_types": {
                str(payload_type): count
                for payload_type, count in stream.audio_payload_type_counts.items()
            },
            "audio_record_prefix_hex": stream.audio_record_prefix_hex,
            "audio_last_packet_metadata": stream.last_audio_packet_metadata,
            "audio_sequence_gaps": stream.audio_sequence_gaps,
            "audio_packets_recent": stream.audio_packets_recent,
            "audio_control_reply_metadata": stream.control_reply_metadata,
            "audio_parser_rejected_packets": stream.audio_parser_rejected_packets,
            "control_records": stream.control_record_count,
            "media_packets": stream.media_packet_count,
            "access_units": stream.access_unit_count,
            "rtp_sequence_gaps": stream.rtp_sequence_gaps,
            "parser_rejected_packets": stream.parser_rejected_packets,
            "conversation_segments": {
                str(conversation): count
                for conversation, count in stream.conversation_segment_counts.items()
            },
            "conversation_pushes": {
                str(conversation): count
                for conversation, count in stream.conversation_push_counts.items()
            },
            "conversation_messages": {
                str(conversation): count
                for conversation, count in stream.conversation_message_counts.items()
            },
            "conversation_message_bytes": {
                str(conversation): count
                for conversation, count in stream.conversation_message_bytes.items()
            },
            "invalid_segments": stream.invalid_segment_count,
        }
        for device_id, stream in entry.runtime_data.streams.items()
    }
    coordinator_data: dict[str, TuyaIpcP2pCameraState] | None = (
        entry.runtime_data.coordinator.data
    )
    return {
        "entry": diag_entry,
        "coordinator_data": (
            cast(
                "dict[str, TuyaIpcP2pCameraState]",
                async_redact_data(coordinator_data, set(TO_REDACT)),
            )
            if coordinator_data is not None
            else None
        ),
        "streams": streams,
    }
