"""Binary sensor platform for tuya_ipc_p2p."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)

from .entity import TuyaIpcP2pEntity

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from .aosu_event_monitor import AosuCloudEventMonitor
    from .data import TuyaIpcP2pCameraConfig, TuyaIpcP2pConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,  # noqa: ARG001 -- part of the signature Home Assistant calls
    entry: TuyaIpcP2pConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up one motion sensor per configured camera."""
    cameras: list[TuyaIpcP2pCameraConfig] = list(entry.data["cameras"])
    async_add_entities(
        TuyaIpcP2pMotionBinarySensor(
            coordinator=entry.runtime_data.coordinator,
            device_id=camera["device_id"],
            fallback_name=camera["name"],
        )
        for camera in cameras
    )


class TuyaIpcP2pMotionBinarySensor(TuyaIpcP2pEntity, BinarySensorEntity):
    """
    Motion derived from the frames the camera already sends.

    The local fallback reads how much each JPEG differs in size from the one
    before it. It is an indirect signal, and it cannot tell a cat from the
    lights coming on. An AOSU cloud event source can report camera-classified
    activity without keeping the video session open.

    While video is live, the existing frame-change estimate remains available.
    For an unambiguously mapped AOSU-linked camera, recent cloud event metadata
    also reports motion while the battery-saving P2P session is stopped.
    """

    _attr_device_class = BinarySensorDeviceClass.MOTION
    _attr_translation_key = "motion"

    @property
    def unique_id(self) -> str:
        """Return a unique id derived from the Tuya device id."""
        return f"{self._device_id}_motion"

    @property
    def is_on(self) -> bool:
        """Whether live video or AOSU event metadata reported activity."""
        monitor = self.event_monitor
        return self.camera_stream.motion_detected or bool(
            monitor and monitor.motion_detected
        )

    @property
    def available(self) -> bool:
        """
        Whether the motion state means anything right now.

        With video idle, the sensor stays available if cloud event polling is
        configured and healthy for this AOSU camera.
        """
        monitor = self.event_monitor
        return super().available and (
            self.camera_stream.streaming or bool(monitor and monitor.available)
        )

    @property
    def event_monitor(self) -> AosuCloudEventMonitor | None:
        """Return the optional account-level event source for this camera."""
        return self.coordinator.config_entry.runtime_data.event_monitors.get(
            self._device_id
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose which event path is live without retaining private payloads."""
        attributes = super().extra_state_attributes
        monitor = self.event_monitor
        attributes.update(
            {
                "live_frame_detection": self.camera_stream.streaming,
                "aosu_cloud_events_available": bool(monitor and monitor.available),
                "motion_source": (
                    "aosu_cloud_and_live_video"
                    if monitor and self.camera_stream.streaming
                    else "aosu_cloud"
                    if monitor
                    else "live_video"
                ),
            }
        )
        if monitor is not None:
            attributes["last_aosu_event_at"] = monitor.last_event_at
            attributes["last_aosu_event_type"] = monitor.last_event_type
        return attributes

    async def async_added_to_hass(self) -> None:
        """Start reporting the stream's motion state."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self.camera_stream.add_state_listener(self._on_stream_state)
        )
        monitor = self.event_monitor
        if monitor is not None:
            self.async_on_remove(monitor.add_state_listener(self._on_stream_state))

    def _on_stream_state(self) -> None:
        """Write the new state whenever the stream reports a change."""
        self.async_write_ha_state()
