"""Tuya IPC P2P integration for Home Assistant."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, cast

import voluptuous as vol
from homeassistant.components.ffmpeg import get_ffmpeg_manager
from homeassistant.const import CONF_SCAN_INTERVAL, Platform
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.loader import async_get_loaded_integration

from .api import TuyaIpcP2pApiClient
from .camera_health import TuyaIpcP2pCameraHealth
from .const import (
    CONF_AUDIO_CHANNELS,
    CONF_AUDIO_CODEC,
    CONF_AUDIO_SAMPLE_RATE,
    CONF_MOTION_SENSITIVITY,
    DEFAULT_AUDIO_CHANNELS,
    DEFAULT_AUDIO_CODEC,
    DEFAULT_AUDIO_SAMPLE_RATE,
    DEFAULT_SCAN_INTERVAL_SECONDS,
    DOMAIN,
    LOGGER,
)
from .coordinator import TuyaIpcP2pDataUpdateCoordinator
from .data import TuyaIpcP2pData
from .issues import async_clear_camera_issues
from .options_flow import DEFAULT_MOTION_SENSITIVITY
from .panel import async_register as async_register_aosu_panel
from .panel import async_remove_entry as async_remove_aosu_panel_entry
from .stream_server import AudioInputConfig, TuyaIpcP2pStreamServer

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant, ServiceCall
    from homeassistant.helpers.device_registry import DeviceEntry

    from .data import TuyaIpcP2pConfigData, TuyaIpcP2pConfigEntry

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.CAMERA, Platform.SENSOR]
SERVICE_CAPTURE_AUDIO = "capture_audio_packets"
_ERROR_UNKNOWN_DEVICE = "Unknown device"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TuyaIpcP2pConfigEntry,
) -> bool:
    """Set up Tuya IPC P2P from a config entry."""
    config = cast("TuyaIpcP2pConfigData", entry.data)
    scan_interval_seconds: int = int(
        entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_SECONDS),
    )
    motion_sensitivity = float(
        entry.options.get(CONF_MOTION_SENSITIVITY, DEFAULT_MOTION_SENSITIVITY),
    )
    device_ids = frozenset(camera["device_id"] for camera in config["cameras"])

    client = TuyaIpcP2pApiClient(
        email=config.get("account", config.get("email", "")),
        password=config["password"],
        country_code=config["country_code"],
        region=config["region"],
        session=async_get_clientsession(hass),
        login_with_uid=config.get("login_with_uid", False),
        aosu_identity=config.get("client_identity"),
    )
    coordinator = TuyaIpcP2pDataUpdateCoordinator(
        hass=hass,
        scan_interval=timedelta(seconds=scan_interval_seconds),
        device_ids=device_ids,
        config_entry=entry,
    )
    ffmpeg_binary = get_ffmpeg_manager(hass).binary
    streams = {
        camera["device_id"]: client.create_stream(
            device_id=camera["device_id"],
            local_key=camera["local_key"],
            motion_sensitivity=motion_sensitivity,
            ffmpeg_binary=ffmpeg_binary,
        )
        for camera in config["cameras"]
    }
    audio_codec = str(entry.options.get(CONF_AUDIO_CODEC, DEFAULT_AUDIO_CODEC))
    audio_input = (
        None
        if audio_codec == "disabled"
        else AudioInputConfig(
            codec=audio_codec,
            sample_rate=int(
                entry.options.get(CONF_AUDIO_SAMPLE_RATE, DEFAULT_AUDIO_SAMPLE_RATE)
            ),
            channels=int(
                entry.options.get(CONF_AUDIO_CHANNELS, DEFAULT_AUDIO_CHANNELS)
            ),
        )
    )
    # Conversation 2 is subscribed from the same supervised camera session and
    # muxed into this viewer's existing video output; no second camera session
    # or separate player is created.
    stream_server = TuyaIpcP2pStreamServer(
        hass, streams, ffmpeg_binary, audio_input=audio_input
    )
    entry.runtime_data = TuyaIpcP2pData(
        client=client,
        coordinator=coordinator,
        integration=async_get_loaded_integration(hass, entry.domain),
        stream_server=stream_server,
        streams=streams,
    )

    async def async_capture_audio(call: ServiceCall) -> None:
        """Arm a short capture before the user opens Live View."""
        device_id = call.data["device_id"]
        stream = streams.get(device_id)
        if stream is None:
            raise HomeAssistantError(_ERROR_UNKNOWN_DEVICE)
        try:
            paths = stream.arm_audio_capture(
                Path(hass.config.path("tuya_ipc_p2p_audio_captures")),
                int(call.data["duration"]),
            )
        except (OSError, RuntimeError, ValueError) as exception:
            raise HomeAssistantError(str(exception)) from exception
        LOGGER.info(
            "Armed a %s-second conversation-2 audio capture for %s; output: %s",
            call.data["duration"],
            device_id,
            ", ".join(str(path) for path in paths),
        )

    hass.services.async_register(
        DOMAIN,
        SERVICE_CAPTURE_AUDIO,
        async_capture_audio,
        schema=vol.Schema(
            {
                vol.Required("device_id"): cv.string,
                vol.Optional("duration", default=15): vol.All(
                    cv.positive_int, vol.Range(min=1, max=15)
                ),
            }
        ),
    )
    entry.async_on_unload(
        lambda: hass.services.async_remove(DOMAIN, SERVICE_CAPTURE_AUDIO)
    )

    await coordinator.async_config_entry_first_refresh()

    # This frontend is a view over the existing camera entity. It does not
    # create another CameraStream or another upstream P2P session. A frontend
    # registration problem must not prevent the camera integration from loading.
    try:
        await async_register_aosu_panel(hass, entry.entry_id)
    except Exception:  # noqa: BLE001
        LOGGER.exception("Could not register the AOSU Camera sidebar panel")

    # A camera that has stopped answering offers comes back only when someone
    # power cycles it, so it is worth saying so where the user looks.
    for camera in config["cameras"]:
        health = TuyaIpcP2pCameraHealth(
            hass, entry, streams[camera["device_id"]], camera["name"]
        )
        entry.async_on_unload(health.async_watch())

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))

    return True


async def async_unload_entry(
    hass: HomeAssistant,
    entry: TuyaIpcP2pConfigEntry,
) -> bool:
    """
    Handle removal of an entry.

    The streams are stopped whether or not the platforms unload cleanly: each
    one holds a relay connection and a broker session, and a camera that is
    never released refuses the next offer until its own timer fires.
    """
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    async_clear_camera_issues(hass, entry, entry.runtime_data.streams)
    await entry.runtime_data.stream_server.async_stop()
    await asyncio.gather(
        *(stream.async_close() for stream in entry.runtime_data.streams.values())
    )
    await entry.runtime_data.client.async_close()
    if unloaded:
        try:
            async_remove_aosu_panel_entry(hass, entry.entry_id)
        except Exception:  # noqa: BLE001
            LOGGER.exception("Could not remove the AOSU Camera sidebar panel")
    return unloaded


async def async_reload_entry(
    hass: HomeAssistant,
    entry: TuyaIpcP2pConfigEntry,
) -> None:
    """Reload config entry."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_remove_config_entry_device(
    hass: HomeAssistant,  # noqa: ARG001 -- part of the signature Home Assistant calls
    entry: TuyaIpcP2pConfigEntry,
    device_entry: DeviceEntry,
) -> bool:
    """
    Allow deleting cameras this entry no longer configures.

    Home Assistant hides the "delete device" button unless the integration
    implements this hook, so without it a camera removed from the account stays
    in the registry with all of its entities unavailable, and the only way out
    is deleting the whole config entry.

    A camera the entry still lists is refused — setup would recreate it on the
    next reload anyway. Rediscovering the account through the flow's
    reconfigure step is what removes one from the list.
    """
    config = cast("TuyaIpcP2pConfigData", entry.data)
    configured = {(DOMAIN, camera["device_id"]) for camera in config["cameras"]}
    if device_entry.identifiers & configured:
        LOGGER.debug("Refusing to remove a camera the entry still configures")
        return False
    return True
