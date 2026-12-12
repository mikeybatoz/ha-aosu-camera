"""Diagnostic sensors for tuya_ipc_p2p."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.helpers.entity import EntityCategory

from .const import (
    CONF_AUDIO_CHANNELS,
    CONF_AUDIO_CODEC,
    CONF_AUDIO_SAMPLE_RATE,
    DEFAULT_AUDIO_CHANNELS,
    DEFAULT_AUDIO_CODEC,
    DEFAULT_AUDIO_SAMPLE_RATE,
)
from .entity import TuyaIpcP2pEntity
from .tuya_ipc_p2p_sdk.audio import RTP_AUDIO_PAYLOAD_TYPE_LABELS

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from .data import TuyaIpcP2pCameraConfig, TuyaIpcP2pConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,  # noqa: ARG001 -- part of the signature Home Assistant calls
    entry: TuyaIpcP2pConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up one audio-channel diagnostic sensor per configured camera."""
    cameras: list[TuyaIpcP2pCameraConfig] = list(entry.data["cameras"])
    async_add_entities(
        TuyaIpcP2pAudioChannelSensor(
            coordinator=entry.runtime_data.coordinator,
            device_id=camera["device_id"],
            fallback_name=camera["name"],
        )
        for camera in cameras
    )


class TuyaIpcP2pAudioChannelSensor(TuyaIpcP2pEntity, SensorEntity):
    """Show whether decrypted conversation-2 audio records are arriving."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:waveform"
    _attr_has_entity_name = True
    _attr_translation_key = "audio_records"
    _attr_native_unit_of_measurement = "records"

    @property
    def unique_id(self) -> str:
        """Return a stable audio diagnostic ID for this camera."""
        return f"{self._device_id}_audio_records"

    @property
    def native_value(self) -> int:
        """Return the decrypted record count for the current P2P session."""
        return self.camera_stream.audio_record_count

    @property
    def extra_state_attributes(
        self,
    ) -> dict[str, Any]:
        """Expose counters and the configured interpretation, never payload bytes."""
        options = self.coordinator.config_entry.options
        last_record_at = self.camera_stream.last_audio_record_at
        attributes = super().extra_state_attributes
        attributes.update(
            {
                "audio_channel": True,
                "session_active": self.camera_stream.running,
                "audio_record_bytes": self.camera_stream.audio_record_bytes,
                "recent_record_sizes": list(self.camera_stream.audio_record_sizes),
                "audio_decrypt_failures": self.camera_stream.audio_decrypt_failures,
                "audio_rtp_packet_count": self.camera_stream.audio_rtp_packet_count,
                "audio_packets_recent": self.camera_stream.audio_packets_recent,
                "audio_sequence_gaps": self.camera_stream.audio_sequence_gaps,
                "last_audio_packet_metadata": (
                    self.camera_stream.last_audio_packet_metadata
                ),
                "audio_record_prefix_hex": self.camera_stream.audio_record_prefix_hex,
                "channel_0_reply_metadata": self.camera_stream.control_reply_metadata,
                "audio_empty_rtp_packet_count": (
                    self.camera_stream.audio_empty_rtp_packet_count
                ),
                "audio_rtp_payload_type_counts": {
                    str(payload_type): count
                    for payload_type, count in (
                        self.camera_stream.audio_payload_type_counts.items()
                    )
                },
                "audio_rtp_payload_type_interpretations": {
                    str(payload_type): RTP_AUDIO_PAYLOAD_TYPE_LABELS.get(
                        payload_type, "Dynamic or unknown RTP assignment"
                    )
                    for payload_type in (self.camera_stream.audio_payload_type_counts)
                },
                "audio_parser_rejected_packets": (
                    self.camera_stream.audio_parser_rejected_packets
                ),
                "last_record_seconds_ago": (
                    round(time.monotonic() - last_record_at, 1)
                    if last_record_at
                    else None
                ),
                "selected_codec": options.get(CONF_AUDIO_CODEC, DEFAULT_AUDIO_CODEC),
                "sample_rate": int(
                    options.get(CONF_AUDIO_SAMPLE_RATE, DEFAULT_AUDIO_SAMPLE_RATE)
                ),
                "channels": int(
                    options.get(CONF_AUDIO_CHANNELS, DEFAULT_AUDIO_CHANNELS)
                ),
            }
        )
        return attributes

    async def async_added_to_hass(self) -> None:
        """Refresh the diagnostic sensor when audio records arrive."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self.camera_stream.add_state_listener(self._on_stream_state)
        )

    def _on_stream_state(self) -> None:
        """Publish the latest per-session audio counters."""
        self.async_write_ha_state()
