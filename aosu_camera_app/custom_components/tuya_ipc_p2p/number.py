"""Number entities for reported Tuya indoor-chime controls."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .chime import ChimeDataUpdateCoordinator, ChimeDeviceState
from .const import DOMAIN, MANUFACTURER, MODEL

_CHIME_VOLUME_MAX = 100
_ERROR_CHIME_VOLUME_RANGE = "Chime volume must be a whole number from 0 to 100"
_ERROR_CHIME_VOLUME_REJECTED = "The chime did not accept the volume setting"

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from .data import TuyaIpcP2pConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,  # noqa: ARG001 -- part of the signature Home Assistant calls
    entry: TuyaIpcP2pConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create volume controls only for devices that report DP 157."""
    coordinator = entry.runtime_data.chime_coordinator
    if coordinator is None:
        return
    async_add_entities(
        TuyaIpcP2pChimeVolumeNumber(coordinator, state)
        for state in (coordinator.data or {}).values()
        if "157" in state["datapoints"]
    )


class TuyaIpcP2pChimeVolumeNumber(
    CoordinatorEntity[ChimeDataUpdateCoordinator], NumberEntity
):
    """Control the HomeBase chime volume on devices reporting DP 157."""

    _attr_has_entity_name = True
    _attr_translation_key = "chime_volume"
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_mode = NumberMode.SLIDER

    def __init__(
        self, coordinator: ChimeDataUpdateCoordinator, state: ChimeDeviceState
    ) -> None:
        """Bind the volume control to the reported device."""
        super().__init__(coordinator)
        self._device_id = state["device_id"]
        self._fallback_name = state["name"]

    @property
    def unique_id(self) -> str:
        """Return a stable volume control id."""
        return f"{self._device_id}_chime_volume"

    @property
    def native_value(self) -> float | None:
        """Return the last volume reported by Tuya."""
        state = (self.coordinator.data or {}).get(self._device_id)
        value = state["datapoints"].get("157") if state else None
        if isinstance(value, bool):
            return None
        try:
            return float(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    @property
    def available(self) -> bool:
        """Only expose the control while DP 157 remains reported."""
        state = (self.coordinator.data or {}).get(self._device_id)
        return super().available and bool(state and "157" in state["datapoints"])

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        """Expose the device and DP number used by this control."""
        return {"device_id": self._device_id, "tuya_dp": 157, "chime_control": True}

    @property
    def device_info(self) -> DeviceInfo:
        """Attach controls to the device that reports the chime datapoints."""
        camera_data = self.coordinator.config_entry.runtime_data.coordinator.data or {}
        if self._device_id in camera_data:
            camera = camera_data[self._device_id]
            return DeviceInfo(
                identifiers={(DOMAIN, self._device_id)},
                name=camera["name"],
                manufacturer=MANUFACTURER,
                model=MODEL,
                serial_number=self._device_id,
            )
        state = (self.coordinator.data or {}).get(self._device_id)
        return DeviceInfo(
            identifiers={(DOMAIN, self._device_id)},
            name=state["name"] if state else self._fallback_name,
            manufacturer=MANUFACTURER,
            model="Indoor chime",
            serial_number=self._device_id,
        )

    async def async_set_native_value(self, value: float) -> None:
        """Send a validated integer volume to the device without opening P2P."""
        integer_value = round(value)
        if value != integer_value or not 0 <= integer_value <= _CHIME_VOLUME_MAX:
            raise HomeAssistantError(_ERROR_CHIME_VOLUME_RANGE)
        if not await self.coordinator.async_publish(
            self._device_id, "157", integer_value
        ):
            raise HomeAssistantError(_ERROR_CHIME_VOLUME_REJECTED)
