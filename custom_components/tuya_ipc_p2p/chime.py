"""Cloud-only discovery and control for Tuya/AOSU indoor chimes."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, NotRequired, TypedDict

from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import DOMAIN, LOGGER
from .exceptions import TuyaIpcP2pApiClientError

_ERROR_TONE_NOT_REPORTED = "Selected chime tone was not reported by the device"

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity import Entity
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from .api import TuyaIpcP2pApiClient
    from .data import TuyaIpcP2pConfigEntry


def async_add_chime_entities(
    coordinator: ChimeDataUpdateCoordinator,
    config_entry: TuyaIpcP2pConfigEntry,
    async_add_entities: AddEntitiesCallback,
    create_entities: Callable[[ChimeDeviceState], Iterable[Entity]],
) -> None:
    """Add matching chime entities now and as optional cloud DPs appear later."""
    added_unique_ids: set[str] = set()

    def _add_reported_entities() -> None:
        new_entities: list[Entity] = []
        for state in (coordinator.data or {}).values():
            for entity in create_entities(state):
                unique_id = entity.unique_id
                if unique_id is None or unique_id in added_unique_ids:
                    continue
                added_unique_ids.add(unique_id)
                new_entities.append(entity)
        if new_entities:
            async_add_entities(new_entities)

    config_entry.async_on_unload(coordinator.async_add_listener(_add_reported_entities))
    _add_reported_entities()


class ChimeDeviceState(TypedDict):
    """Only the public identity and supported chime DPs for one account device."""

    device_id: str
    name: str
    category: str
    datapoints: dict[str, object]
    linked_camera_ids: NotRequired[list[str]]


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
        results: dict[str, ChimeDeviceState] = {}
        for device_id, state in devices.items():
            raw_datapoints = state.get("datapoints")
            raw_linked_camera_ids = state.get("linked_camera_ids")
            datapoints = raw_datapoints if isinstance(raw_datapoints, dict) else {}
            linked_camera_ids = (
                raw_linked_camera_ids if isinstance(raw_linked_camera_ids, list) else []
            )
            results[device_id] = ChimeDeviceState(
                device_id=device_id,
                name=str(state.get("name") or device_id),
                category=str(state.get("category") or ""),
                datapoints=datapoints,
                linked_camera_ids=linked_camera_ids,
            )
        return results

    async def async_publish(
        self,
        device_id: str,
        datapoint: str,
        value: int,
        *,
        selection_key: str | None = None,
    ) -> bool:
        """Send a setting, then refresh from the device's reported DP state."""
        if datapoint in {"124", "234"}:
            state = (self.data or {}).get(device_id)
            tone_data = state["datapoints"].get(datapoint) if state else None
            key = "s" if datapoint == "124" else selection_key
            tone_ids = tone_data.get(key) if isinstance(tone_data, dict) else None
            if not isinstance(tone_ids, list) or value not in tone_ids:
                raise ValueError(_ERROR_TONE_NOT_REPORTED)
        accepted = await self._client.async_publish_chime_dp(
            device_id, datapoint, value, selection_key=selection_key
        )
        if accepted:
            # Tuya DPs are send-and-report. A successful cloud publish is not
            # proof that the physical chime accepted the setting; use the
            # reported value instead of making HA state optimistic.
            await self.async_request_refresh()
        return accepted
