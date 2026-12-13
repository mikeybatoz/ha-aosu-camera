"""AOSU activity event entities for automations that need every event edge."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.event import EventDeviceClass, EventEntity
from homeassistant.helpers.device_registry import DeviceInfo

from .const import ATTRIBUTION, DOMAIN, MANUFACTURER, MODEL

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from .aosu_event_monitor import AosuCloudEventMonitor
    from .coordinator import TuyaIpcP2pDataUpdateCoordinator
    from .data import TuyaIpcP2pCameraConfig, TuyaIpcP2pConfigEntry
    from .tuya_ipc_p2p_sdk.aosu_cloud import AosuMotionEvent


async def async_setup_entry(
    hass: HomeAssistant,  # noqa: ARG001 -- part of the signature Home Assistant calls
    entry: TuyaIpcP2pConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Expose one event entity for each camera with AOSU cloud event access."""
    cameras: list[TuyaIpcP2pCameraConfig] = list(entry.data["cameras"])
    entities: list[AosuActivityEventEntity] = []
    for camera in cameras:
        monitor = entry.runtime_data.event_monitors.get(camera["device_id"])
        if monitor is None:
            continue
        entities.append(
            AosuActivityEventEntity(
                coordinator=entry.runtime_data.coordinator,
                device_id=camera["device_id"],
                fallback_name=camera["name"],
                monitor=monitor,
            )
        )
    async_add_entities(entities)


class AosuActivityEventEntity(EventEntity):
    """Emit every new AOSU-indexed camera activity event to Home Assistant."""

    _attr_attribution = ATTRIBUTION
    _attr_device_class = EventDeviceClass.MOTION
    _attr_translation_key = "activity"
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: TuyaIpcP2pDataUpdateCoordinator,
        device_id: str,
        fallback_name: str,
        monitor: AosuCloudEventMonitor,
    ) -> None:
        """Bind the event entity to the existing account-level monitor."""
        super().__init__()
        self._attr_event_types = ["activity", "ring"]
        self._coordinator = coordinator
        self._device_id = device_id
        self._fallback_name = fallback_name
        self._monitor = monitor

    @property
    def unique_id(self) -> str:
        """Return a stable event entity ID for this camera."""
        return f"{self._device_id}_activity_event"

    @property
    def device_info(self) -> DeviceInfo:
        """Place the event entity on the same camera device as the stream."""
        state = (self._coordinator.data or {}).get(self._device_id)
        return DeviceInfo(
            identifiers={(DOMAIN, self._device_id)},
            name=state["name"] if state else self._fallback_name,
            manufacturer=MANUFACTURER,
            model=MODEL,
            serial_number=self._device_id,
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose the device and bounded, persistent AOSU event metadata."""
        return {
            "device_id": self._device_id,
            "last_event_at": self._monitor.last_event_at,
            "last_event_type": self._monitor.last_event_type,
            "recent_events": self._monitor.recent_events,
        }

    @property
    def available(self) -> bool:
        """Report unavailable until the AOSU event endpoint has answered."""
        state = (self._coordinator.data or {}).get(self._device_id)
        return bool(state and state["online"] and self._monitor.available)

    async def async_added_to_hass(self) -> None:
        """Subscribe to new event records after Home Assistant adds the entity."""
        await super().async_added_to_hass()
        self.async_on_remove(self._monitor.add_event_listener(self._handle_event))
        self.async_on_remove(
            self._monitor.add_state_listener(self.async_write_ha_state)
        )
        self.async_on_remove(
            self._coordinator.async_add_listener(self.async_write_ha_state)
        )

    def _handle_event(self, event: AosuMotionEvent) -> None:
        """Separate an explicitly typed bell press from general activity."""
        event_type = "ring" if _is_ring_event(event.event_types) else "activity"
        self._trigger_event(
            event_type,
            {
                "event_time": self._monitor.last_event_at,
                "aosu_event_types": list(event.event_types),
                "source": "aosu_cloud_event_index",
            },
        )
        self.async_write_ha_state()


def _is_ring_event(event_types: tuple[str, ...]) -> bool:
    """Recognize explicit ring labels without classifying ordinary motion."""
    markers = ("doorbell", "ring", "bell_press", "button_press")
    return any(
        marker in event_type.casefold().replace("-", "_").replace(" ", "_")
        for event_type in event_types
        for marker in markers
    )
