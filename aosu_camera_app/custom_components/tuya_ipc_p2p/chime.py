"""Cloud-only discovery and control for Tuya/AOSU indoor chimes."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, TypedDict

from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import DOMAIN, LOGGER
from .exceptions import TuyaIpcP2pApiClientError

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .api import TuyaIpcP2pApiClient
    from .data import TuyaIpcP2pConfigEntry


class ChimeDeviceState(TypedDict):
    """Only the public identity and supported chime DPs for one account device."""

    device_id: str
    name: str
    category: str
    datapoints: dict[str, object]


class ChimeDataUpdateCoordinator(DataUpdateCoordinator[dict[str, ChimeDeviceState]]):
    """Discover reported chime capabilities without creating a P2P session."""

    config_entry: TuyaIpcP2pConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        client: TuyaIpcP2pApiClient,
        config_entry: TuyaIpcP2pConfigEntry,
    ) -> None:
        """Bind the low-rate cloud poll to the existing account client."""
        super().__init__(
            hass=hass,
            logger=LOGGER,
            name=f"{DOMAIN}_chime",
            update_interval=timedelta(minutes=10),
            always_update=False,
            config_entry=config_entry,
        )
        self._client = client

    async def _async_update_data(self) -> dict[str, ChimeDeviceState]:
        """Return only devices that report one or more known chime datapoints."""
        try:
            devices = await self._client.async_chime_devices()
        except TuyaIpcP2pApiClientError as exception:
            # Chime support is optional. An unavailable DP endpoint must not
            # block the camera entity or the existing video connection.
            LOGGER.debug(
                "Optional chime discovery failed (%s)", type(exception).__name__
            )
            return self.data or {}
        return {
            device_id: ChimeDeviceState(
                device_id=device_id,
                name=str(state.get("name") or device_id),
                category=str(state.get("category") or ""),
                datapoints=dict(state.get("datapoints") or {}),
            )
            for device_id, state in devices.items()
        }

    async def async_publish(self, device_id: str, datapoint: str, value: int) -> bool:
        """Send a setting and refresh or update its reported Home Assistant state."""
        accepted = await self._client.async_publish_chime_dp(
            device_id, datapoint, value
        )
        if not accepted:
            return False
        if datapoint == "155":
            # Pairing is a device-side operation with a returned result. Do
            # not optimistically claim it succeeded before the device reports
            # its new paired state.
            await self.async_request_refresh()
            return True
        devices = dict(self.data or {})
        state = devices.get(device_id)
        if state is not None:
            datapoints = dict(state["datapoints"])
            datapoints[datapoint] = value
            devices[device_id] = {**state, "datapoints": datapoints}
            self.async_set_updated_data(devices)
        return True
