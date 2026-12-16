"""Select entities for reported Tuya indoor-chime controls."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.select import SelectEntity
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .chime import (
    ChimeDataUpdateCoordinator,
    ChimeDeviceState,
    async_add_chime_entities,
)
from .const import DOMAIN, MANUFACTURER, MODEL

_ERROR_CHIME_OPTION = "Unsupported indoor-chime option"
_ERROR_CHIME_SETTING_REJECTED = "Could not send the selected chime setting"

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from .data import TuyaIpcP2pConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,  # noqa: ARG001 -- part of the signature Home Assistant calls
    entry: TuyaIpcP2pConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create tone and bell controls for the DPs reported by the account."""
    coordinator = entry.runtime_data.chime_coordinator
    if coordinator is None:
        return
    async_add_chime_entities(
        coordinator,
        entry,
        async_add_entities,
        lambda state: _create_chime_selects(coordinator, state),
    )


def _create_chime_selects(
    coordinator: ChimeDataUpdateCoordinator, state: ChimeDeviceState
) -> list[TuyaIpcP2pChimeToneSelect]:
    """Build selectors for the exact choices advertised by the device."""
    datapoints = state["datapoints"]
    entities = [
        TuyaIpcP2pChimeToneSelect(coordinator, state, datapoint)
        for datapoint in ("124", "156", "165")
        if datapoint in datapoints
    ]
    v8p_rings = datapoints.get("234")
    if isinstance(v8p_rings, dict):
        for selection_key in ("s", "b"):
            if selection_key in v8p_rings:
                entities.append(
                    TuyaIpcP2pChimeToneSelect(
                        coordinator, state, "234", selection_key=selection_key
                    )
                )
    return entities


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
        *,
        selection_key: str | None = None,
    ) -> None:
        """
        Bind a selector to the reported device and DP.

        DP 124 is the AOSU H2L HomeBase ringtone list and current selection;
        DP 156 is the standard Tuya ringtone (1-4); DP 165 is the standard
        bell selection (0-4).
        """
        super().__init__(coordinator)
        self._device_id = state["device_id"]
        self._fallback_name = state["name"]
        self._datapoint = datapoint
        self._selection_key = selection_key
        self._attr_translation_key = {
            "124": "homebase_tone",
            "156": "chime_tone",
            "165": "chime_selection",
            "234": "homebase_tone" if selection_key == "s" else "chime_tone",
        }[datapoint]
        self._attr_options = (
            ["1", "2", "3", "4"]
            if datapoint == "156"
            else ["0", "1", "2", "3", "4"]
        )

    @property
    def unique_id(self) -> str:
        """Return a stable ringtone selector id."""
        if self._datapoint == "234":
            return f"{self._device_id}_chime_dp_234_{self._selection_key}"
        return f"{self._device_id}_chime_dp_{self._datapoint}"

    @property
    def options(self) -> list[str]:
        """Return only documented values for the selected data point."""
        if self._datapoint in {"124", "234"}:
            state = (self.coordinator.data or {}).get(self._device_id)
            value = state["datapoints"].get(self._datapoint) if state else None
            choices_key = "s" if self._datapoint == "124" else self._selection_key
            if isinstance(value, dict) and isinstance(value.get(choices_key), list):
                return [str(tone) for tone in value[choices_key]]
            return []
        return self._attr_options

    @property
    def current_option(self) -> str | None:
        """Return the last tone value reported by Tuya."""
        state = (self.coordinator.data or {}).get(self._device_id)
        value = state["datapoints"].get(self._datapoint) if state else None
        if self._datapoint in {"124", "234"} and isinstance(value, dict):
            selected_key = (
                "su"
                if self._datapoint == "124" or self._selection_key == "s"
                else "bu"
            )
            value = value.get(selected_key)
        if isinstance(value, bool) or value is None:
            return None
        option = str(value)
        return option if option in self.options else None

    @property
    def available(self) -> bool:
        """Only expose the control while DP 156 remains reported."""
        state = (self.coordinator.data or {}).get(self._device_id)
        if not state:
            return False
        value = state["datapoints"].get(self._datapoint)
        if self._datapoint == "234":
            return super().available and isinstance(value, dict) and isinstance(
                value.get(self._selection_key), list
            )
        return super().available and self._datapoint in state["datapoints"]

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        """Expose the device and DP number used by this control."""
        return {
            "device_id": self._device_id,
            "linked_camera_ids": (self.coordinator.data or {}).get(
                self._device_id, {}
            ).get("linked_camera_ids", []),
            "tuya_dp": int(self._datapoint),
            "chime_target": (
                "homebase"
                if self._datapoint == "124" or self._selection_key == "s"
                else "device"
            ),
            "chime_role": (
                "station_tone"
                if self._datapoint == "124" or self._selection_key == "s"
                else "device_tone"
            ),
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
            model=(
                "AOSU HomeBase"
                if self._datapoint == "124"
                or (self._datapoint == "234" and self._selection_key == "s")
                else "Indoor chime"
            ),
            serial_number=self._device_id,
        )

    async def async_select_option(self, option: str) -> None:
        """Send the selected AOSU or standard Tuya ringtone value."""
        if option not in self.options:
            raise HomeAssistantError(_ERROR_CHIME_OPTION)
        if not await self.coordinator.async_publish(
            self._device_id,
            self._datapoint,
            int(option),
            selection_key=self._selection_key,
        ):
            raise HomeAssistantError(_ERROR_CHIME_SETTING_REJECTED)
