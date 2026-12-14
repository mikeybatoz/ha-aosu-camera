"""Select entities for reported Tuya indoor-chime controls."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.select import SelectEntity
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .chime import ChimeDataUpdateCoordinator, ChimeDeviceState
from .const import DOMAIN, MANUFACTURER, MODEL

_ERROR_CHIME_OPTION = "Unsupported indoor-chime option"
_ERROR_CHIME_SETTING_REJECTED = "The chime did not accept the selected setting"

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from .data import TuyaIpcP2pConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,  # noqa: ARG001 -- part of the signature Home Assistant calls
    entry: TuyaIpcP2pConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create tone and bell-type controls only for reported DPs 156/165."""
    coordinator = entry.runtime_data.chime_coordinator
    if coordinator is None:
        return
    async_add_entities(
        TuyaIpcP2pChimeToneSelect(coordinator, state, datapoint)
        for state in (coordinator.data or {}).values()
        for datapoint in ("156", "165")
        if datapoint in state["datapoints"]
    )


class TuyaIpcP2pChimeToneSelect(
    CoordinatorEntity[ChimeDataUpdateCoordinator], SelectEntity
):
    """Select a chime tone or bell type on devices reporting its DP."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: ChimeDataUpdateCoordinator,
        state: ChimeDeviceState,
        datapoint: str,
    ) -> None:
        """
        Bind a selector to the reported device and DP.

        DP 156 is the standard ringtone (1-4); DP 165 is the bell selection
        (0-4). The latter values are intentionally shown numerically because
        Tuya's public specification does not define user-facing names.
        """
        super().__init__(coordinator)
        self._device_id = state["device_id"]
        self._fallback_name = state["name"]
        self._datapoint = datapoint
        self._attr_translation_key = (
            "chime_tone" if datapoint == "156" else "chime_selection"
        )
        self._attr_options = (
            ["1", "2", "3", "4"] if datapoint == "156" else ["0", "1", "2", "3", "4"]
        )

    @property
    def unique_id(self) -> str:
        """Return a stable ringtone selector id."""
        return f"{self._device_id}_chime_dp_{self._datapoint}"

    @property
    def options(self) -> list[str]:
        """Return only documented values for the selected data point."""
        return self._attr_options

    @property
    def current_option(self) -> str | None:
        """Return the last tone value reported by Tuya."""
        state = (self.coordinator.data or {}).get(self._device_id)
        value = state["datapoints"].get(self._datapoint) if state else None
        if isinstance(value, bool) or value is None:
            return None
        option = str(value)
        return option if option in self.options else None

    @property
    def available(self) -> bool:
        """Only expose the control while DP 156 remains reported."""
        state = (self.coordinator.data or {}).get(self._device_id)
        return super().available and bool(
            state and self._datapoint in state["datapoints"]
        )

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        """Expose the device and DP number used by this control."""
        return {
            "device_id": self._device_id,
            "tuya_dp": int(self._datapoint),
            "chime_control": True,
        }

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

    async def async_select_option(self, option: str) -> None:
        """Send the selected standard Tuya ringtone value."""
        if option not in self.options:
            raise HomeAssistantError(_ERROR_CHIME_OPTION)
        if not await self.coordinator.async_publish(
            self._device_id, self._datapoint, int(option)
        ):
            raise HomeAssistantError(_ERROR_CHIME_SETTING_REJECTED)
