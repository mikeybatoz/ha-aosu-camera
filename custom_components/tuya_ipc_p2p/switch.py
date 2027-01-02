"""Switch entities for Tuya-reported indoor-chime pairing."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.switch import SwitchEntity
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .chime import (
    ChimeDataUpdateCoordinator,
    ChimeDeviceState,
    async_add_chime_entities,
)
from .const import DOMAIN, MANUFACTURER, MODEL

_ERROR_CHIME_PAIR_REJECTED = "Could not send the chime-pair request"
_ERROR_CHIME_UNPAIR_REJECTED = "Could not send the chime-unpair request"

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from .data import TuyaIpcP2pConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,  # noqa: ARG001 -- part of the signature Home Assistant calls
    entry: TuyaIpcP2pConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add a pairing control only when the device reports DP 155."""
    coordinator = entry.runtime_data.chime_coordinator
    if coordinator is None:
        return
    async_add_chime_entities(
        coordinator,
        entry,
        async_add_entities,
        lambda state: (
            [TuyaIpcP2pChimePairingSwitch(coordinator, state)]
            if "155" in state["datapoints"]
            else []
        ),
    )


class TuyaIpcP2pChimePairingSwitch(
    CoordinatorEntity[ChimeDataUpdateCoordinator], SwitchEntity
):
    """Pair or unpair a chime using the standard Tuya DP 155 command."""

    _attr_has_entity_name = True
    _attr_translation_key = "chime_pairing"

    def __init__(
        self, coordinator: ChimeDataUpdateCoordinator, state: ChimeDeviceState
    ) -> None:
        """Bind the pairing control to the device that reports DP 155."""
        super().__init__(coordinator)
        self._device_id = state["device_id"]
        self._fallback_name = state["name"]

    @property
    def unique_id(self) -> str:
        """Return a stable pairing-control id."""
        return f"{self._device_id}_chime_pairing"

    @property
    def is_on(self) -> bool:
        """Return the last reported paired state."""
        state = (self.coordinator.data or {}).get(self._device_id)
        value = state["datapoints"].get("155") if state else None
        return value is True or value in {1, "1"}

    @property
    def available(self) -> bool:
        """Only expose the switch while the device still reports DP 155."""
        state = (self.coordinator.data or {}).get(self._device_id)
        return super().available and bool(state and "155" in state["datapoints"])

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        """Mark the entity as an indoor-chime setting for the panel."""
        state = (self.coordinator.data or {}).get(self._device_id)
        return {
            "device_id": self._device_id,
            "linked_camera_ids": state.get("linked_camera_ids", []) if state else [],
            "tuya_dp": 155,
            "chime_control": True,
        }

    @property
    def device_info(self) -> DeviceInfo:
        """Attach this setting to the camera or separately listed HomeBase."""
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

    async def async_turn_on(self, **kwargs: object) -> None:  # noqa: ARG002
        """Ask the device to pair its chime."""
        if not await self.coordinator.async_publish(self._device_id, "155", 1):
            raise HomeAssistantError(_ERROR_CHIME_PAIR_REJECTED)

    async def async_turn_off(self, **kwargs: object) -> None:  # noqa: ARG002
        """Ask the device to unpair its chime."""
        if not await self.coordinator.async_publish(self._device_id, "155", 0):
            raise HomeAssistantError(_ERROR_CHIME_UNPAIR_REJECTED)
