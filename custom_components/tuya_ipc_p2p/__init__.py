"""Tuya IPC P2P integration for Home Assistant."""

from __future__ import annotations

import asyncio
import base64
import binascii
from datetime import timedelta
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, cast

import voluptuous as vol
from homeassistant.components.ffmpeg import get_ffmpeg_manager
from homeassistant.const import CONF_SCAN_INTERVAL, Platform
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.loader import async_get_loaded_integration

from .aosu_event_monitor import AosuCloudEventMonitor
from .api import TuyaIpcP2pApiClient
from .camera_health import TuyaIpcP2pCameraHealth
from .chime import ChimeDataUpdateCoordinator
from .const import (
    CONF_AOSU_SERIAL,
    CONF_AUDIO_CHANNELS,
    CONF_AUDIO_CODEC,
    CONF_AUDIO_SAMPLE_RATE,
    CONF_FRIGATE_CAMERA_ID,
    CONF_FRIGATE_DEVICE_ID,
    CONF_FRIGATE_PASSWORD,
    CONF_FRIGATE_URL,
    CONF_FRIGATE_USERNAME,
    CONF_KEEP_CONNECTED,
    CONF_MOTION_SENSITIVITY,
    DEFAULT_AUDIO_CHANNELS,
    DEFAULT_AUDIO_CODEC,
    DEFAULT_AUDIO_SAMPLE_RATE,
    DEFAULT_KEEP_CONNECTED,
    DEFAULT_SCAN_INTERVAL_SECONDS,
    DOMAIN,
    LOGGER,
)
from .coordinator import TuyaIpcP2pDataUpdateCoordinator
from .data import TuyaIpcP2pData
from .frigate_faces import (
    FrigateFaceConfig,
    FrigateFaceManager,
    async_register_gallery_view,
)
from .issues import async_clear_camera_issues
from .options_flow import DEFAULT_MOTION_SENSITIVITY
from .panel import async_register as async_register_aosu_panel
from .panel import async_remove_entry as async_remove_aosu_panel_entry
from .stream_server import AudioInputConfig, TuyaIpcP2pStreamServer

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant, ServiceCall
    from homeassistant.helpers.device_registry import DeviceEntry

    from .data import (
        TuyaIpcP2pCameraConfig,
        TuyaIpcP2pConfigData,
        TuyaIpcP2pConfigEntry,
    )
    from .tuya_ipc_p2p_sdk import CameraStream

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.CAMERA,
    Platform.EVENT,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]
SERVICE_CAPTURE_AUDIO = "capture_audio_packets"
SERVICE_START_AUDIO_TALK = "start_audio_talk"
SERVICE_SEND_AUDIO_TALK_DATA = "send_audio_talk_data"
SERVICE_STOP_AUDIO_TALK = "stop_audio_talk"
_MAX_TALK_AUDIO_BYTES = 8192
_ERROR_INVALID_TALK_AUDIO_BASE64 = "Talk audio must be valid base64 PCM"
_ERROR_INVALID_TALK_AUDIO_PCM = "Talk audio must be 1-8192 even bytes of PCM16"
_ERROR_UNKNOWN_DEVICE = "Unknown device"


def _aosu_serial_for_camera(
    config: TuyaIpcP2pConfigData,
    camera: TuyaIpcP2pCameraConfig,
    configured_camera_count: int,
    fallback_serial: object = None,
) -> str | None:
    """Resolve one AOSU serial from identity or the single-camera option."""
    identity = config.get("client_identity")
    device_id = camera["device_id"]
    if not isinstance(identity, dict):
        return (
            fallback_serial.strip()
            if configured_camera_count == 1
            and isinstance(fallback_serial, str)
            and fallback_serial.strip()
            else None
        )
    raw_device_ids = identity.get("device_ids")
    device_ids = (
        {value for value in raw_device_ids if isinstance(value, str)}
        if isinstance(raw_device_ids, list)
        else set()
    )
    if device_id in device_ids:
        return device_id
    selected_device_id = identity.get("selected_device_id")
    if (
        configured_camera_count == 1
        and isinstance(selected_device_id, str)
        and selected_device_id in device_ids
    ):
        # The AOSU playback API uses selected_device_id as its camera serial.
        return selected_device_id
    if (
        configured_camera_count == 1
        and isinstance(fallback_serial, str)
        and fallback_serial.strip()
    ):
        return fallback_serial.strip()
    return None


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
    event_monitors: dict[str, AosuCloudEventMonitor] = {}
    if config.get("login_with_uid"):
        for camera in config["cameras"]:
            serial_number = _aosu_serial_for_camera(
                config,
                camera,
                len(config["cameras"]),
                entry.options.get(CONF_AOSU_SERIAL),
            )
            if serial_number is None:
                continue
            monitor = AosuCloudEventMonitor(
                client,
                serial_number,
                store=Store(
                    hass,
                    1,
                    f"{DOMAIN}_{entry.entry_id}_events_{camera['device_id']}",
                ),
            )
            event_monitors[camera["device_id"]] = monitor
            monitor.async_start()
    keep_connected = bool(
        entry.options.get(CONF_KEEP_CONNECTED, DEFAULT_KEEP_CONNECTED)
    )
    for stream in streams.values():
        stream.keep_connected = keep_connected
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
    frigate_face_managers: dict[str, FrigateFaceManager] = {}
    frigate_device_id = str(entry.options.get(CONF_FRIGATE_DEVICE_ID, ""))
    frigate_url = str(entry.options.get(CONF_FRIGATE_URL, "")).strip()
    frigate_camera_id = str(entry.options.get(CONF_FRIGATE_CAMERA_ID, "")).strip()
    if frigate_device_id in streams and frigate_url and frigate_camera_id:
        face_manager = FrigateFaceManager(
            hass,
            async_get_clientsession(hass),
            FrigateFaceConfig(
                device_id=frigate_device_id,
                camera_id=frigate_camera_id,
                base_url=frigate_url,
                username=str(entry.options.get(CONF_FRIGATE_USERNAME, "")),
                password=str(entry.options.get(CONF_FRIGATE_PASSWORD, "")),
            ),
            store=Store(
                hass,
                1,
                f"{DOMAIN}_{entry.entry_id}_frigate_faces_{frigate_device_id}",
            ),
        )
        await face_manager.async_start()
        frigate_face_managers[frigate_device_id] = face_manager
    entry.runtime_data = TuyaIpcP2pData(
        client=client,
        coordinator=coordinator,
        integration=async_get_loaded_integration(hass, entry.domain),
        stream_server=stream_server,
        streams=streams,
        event_monitors=event_monitors,
        frigate_face_managers=frigate_face_managers,
    )
    chime_coordinator = ChimeDataUpdateCoordinator(hass, client, entry)
    entry.runtime_data.chime_coordinator = chime_coordinator
    await chime_coordinator.async_refresh()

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

    def _get_camera_stream(device_id: str) -> CameraStream:
        stream = streams.get(device_id)
        if stream is None:
            raise HomeAssistantError(_ERROR_UNKNOWN_DEVICE)
        return stream

    async def async_start_audio_talk(call: ServiceCall) -> None:
        """Start microphone uplink on the existing camera connection."""
        stream = _get_camera_stream(call.data["device_id"])
        try:
            await stream.async_start_audio_talk()
        except Exception as exception:
            raise HomeAssistantError(str(exception)) from exception

    async def async_send_audio_talk_data(call: ServiceCall) -> None:
        """Forward one bounded base64 PCM chunk to the active P2P session."""
        stream = _get_camera_stream(call.data["device_id"])
        try:
            pcm = base64.b64decode(call.data["pcm"], validate=True)
        except (binascii.Error, ValueError) as exception:
            raise HomeAssistantError(_ERROR_INVALID_TALK_AUDIO_BASE64) from exception
        if not pcm or len(pcm) > _MAX_TALK_AUDIO_BYTES or len(pcm) % 2:
            raise HomeAssistantError(_ERROR_INVALID_TALK_AUDIO_PCM)
        try:
            await stream.async_send_audio_talk_data(pcm)
        except Exception as exception:
            raise HomeAssistantError(str(exception)) from exception

    async def async_stop_audio_talk(call: ServiceCall) -> None:
        """Stop talkback and release an otherwise-unused battery camera session."""
        stream = _get_camera_stream(call.data["device_id"])
        await stream.async_stop_audio_talk()
        if (
            not entry.options.get(CONF_KEEP_CONNECTED, DEFAULT_KEEP_CONNECTED)
            and stream.viewer_count == 0
        ):
            await stream.async_stop()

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
        partial(hass.services.async_remove, DOMAIN, SERVICE_CAPTURE_AUDIO)
    )
    for service, handler, schema in (
        (
            SERVICE_START_AUDIO_TALK,
            async_start_audio_talk,
            vol.Schema({vol.Required("device_id"): cv.string}),
        ),
        (
            SERVICE_SEND_AUDIO_TALK_DATA,
            async_send_audio_talk_data,
            vol.Schema(
                {
                    vol.Required("device_id"): cv.string,
                    vol.Required("pcm"): vol.All(
                        cv.string, vol.Length(min=4, max=16_384)
                    ),
                }
            ),
        ),
        (
            SERVICE_STOP_AUDIO_TALK,
            async_stop_audio_talk,
            vol.Schema({vol.Required("device_id"): cv.string}),
        ),
    ):
        hass.services.async_register(DOMAIN, service, handler, schema=schema)
        entry.async_on_unload(partial(hass.services.async_remove, DOMAIN, service))

    await coordinator.async_config_entry_first_refresh()

    # This frontend is a view over the existing camera entity. It does not
    # create another CameraStream or another upstream P2P session. A frontend
    # registration problem must not prevent the camera integration from loading.
    try:
        await async_register_aosu_panel(hass, entry.entry_id)
    except Exception:  # noqa: BLE001
        LOGGER.exception("Could not register the AOSU Camera sidebar panel")
    try:
        async_register_gallery_view(hass)
    except Exception:  # noqa: BLE001
        LOGGER.exception("Could not register the Frigate face gallery API")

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
        *(
            monitor.async_close()
            for monitor in entry.runtime_data.event_monitors.values()
        )
    )
    await asyncio.gather(
        *(
            manager.async_close()
            for manager in entry.runtime_data.frigate_face_managers.values()
        )
    )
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
