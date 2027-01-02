"""Tuya IPC P2P API client, wrapping the SDK for Home Assistant."""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING

from .const import LOGGER
from .exceptions import (
    TuyaIpcP2pApiClientAuthenticationError,
    TuyaIpcP2pApiClientCommunicationError,
    TuyaIpcP2pApiClientError,
)
from .tuya_ipc_p2p_sdk import (
    AOSU_CONFIGURATION_FAILURE,
    AOSU_CONNECTION_FAILURE,
    AOSU_LINKAGE_FAILURE,
    AOSU_LOGIN_FAILURE,
    TuyaIpcP2pAuthenticationError,
    TuyaIpcP2pClient,
    TuyaIpcP2pConnectionError,
    TuyaIpcP2pError,
)
from .tuya_ipc_p2p_sdk.aosu_auth import (
    AosuClientIdentity,
    AosuConfigurationError,
    AosuConnectionError,
    AosuCredentials,
    AosuLogin,
    AosuLoginError,
    async_aosu_login,
)
from .tuya_ipc_p2p_sdk.aosu_cloud import (
    AosuApiAuthenticationError,
    AosuCloudClient,
    AosuDeviceLink,
    AosuMotionEvent,
    AosuPlaybackInfo,
    async_aosu_playback_info,
)

_CHIME_DP_IDS = frozenset({"123", "124", "155", "156", "157", "165", "232", "234"})
_AOSU_HOMEBASE_DP_IDS = frozenset({"123", "124"})
_ERROR_UNSUPPORTED_CHIME_DP = "Unsupported chime datapoint"
_ERROR_CHIME_DP_RANGE = "Chime datapoint value is out of range"

if TYPE_CHECKING:
    from collections.abc import Awaitable

    import aiohttp

    from .data import TuyaIpcP2pCameraConfig, TuyaIpcP2pCameraState
    from .tuya_ipc_p2p_sdk import CameraStream, TuyaDevice
    from .tuya_ipc_p2p_sdk.json_types import JsonObject, JsonValue


class TuyaIpcP2pApiClient:
    """
    Talks to the AOSU and Tuya clouds on behalf of one account.

    Everything the SDK raises is translated here, so nothing above this
    boundary ever catches an SDK type.
    """

    def __init__(
        self,
        email: str,
        password: str,
        country_code: str,
        region: str,
        session: aiohttp.ClientSession,
        login_with_uid: bool = False,
        aosu_identity: AosuClientIdentity | dict[str, object] | None = None,
    ) -> None:
        """Build the SDK client for one account."""
        if isinstance(aosu_identity, dict):
            aosu_identity = AosuClientIdentity.from_handoff(aosu_identity)
        self._aosu_email = email
        self._aosu_password = password
        self._aosu_country_code = country_code
        self._aosu_region = region
        self._aosu_session = session
        self._aosu_identity = aosu_identity
        self._aosu_linked = login_with_uid
        self._aosu_login: AosuLogin | None = None
        self._aosu_login_lock = asyncio.Lock()
        self._client = TuyaIpcP2pClient(
            email=email,
            password=password,
            country_code=country_code,
            region=region,
            session=session,
            login_with_uid=login_with_uid,
            aosu_identity=aosu_identity,
        )

    async def async_get_aosu_playback_info(
        self, serial_number: str
    ) -> AosuPlaybackInfo:
        """
        Mint fresh AOSU playback credentials for one serial at stream start.

        The result contains short-lived channel/token values and must remain in
        runtime memory; it is intentionally not written into the config entry.
        """
        credentials = AosuCredentials(
            email=self._aosu_email,
            password=self._aosu_password,
            country_code=self._aosu_country_code,
            region=self._aosu_region,
            client_identity=self._aosu_identity,
        )
        _account, playback = await self._async_guarded(
            async_aosu_playback_info(
                credentials,
                serial_number,
                self._aosu_session,
            )
        )
        return playback

    async def async_get_aosu_motion_events(
        self,
        serial_number: str,
        start_time_ms: int,
        end_time_ms: int,
    ) -> list[AosuMotionEvent]:
        """Poll AOSU's cloud event index without starting a P2P stream."""
        account = await self._async_aosu_account()
        cloud = AosuCloudClient(
            self._aosu_region,
            self._aosu_session,
            identity=self._aosu_identity,
        )
        try:
            return await cloud.async_get_motion_events(
                account, serial_number, start_time_ms, end_time_ms
            )
        except AosuApiAuthenticationError:
            # AOSU sessions expire independently from the Tuya gateway login.
            account = await self._async_aosu_account(force=True)
            return await cloud.async_get_motion_events(
                account, serial_number, start_time_ms, end_time_ms
            )

    async def async_get_aosu_device_links(self) -> tuple[AosuDeviceLink, ...]:
        """Return AOSU serial-to-Tuya links from the APK's device-list API."""
        account = await self._async_aosu_account()
        cloud = AosuCloudClient(
            self._aosu_region,
            self._aosu_session,
            identity=self._aosu_identity,
        )
        try:
            return await cloud.async_get_device_links(account)
        except AosuApiAuthenticationError:
            account = await self._async_aosu_account(force=True)
            return await cloud.async_get_device_links(account)

    async def _async_aosu_account(self, *, force: bool = False) -> AosuLogin:
        """Return a cached in-memory AOSU session, refreshing it on rejection."""
        async with self._aosu_login_lock:
            if self._aosu_login is not None and not force:
                return self._aosu_login
            self._aosu_login = await async_aosu_login(
                self._aosu_email,
                self._aosu_password,
                self._aosu_country_code,
                self._aosu_region,
                self._aosu_session,
                identity=self._aosu_identity,
            )
            return self._aosu_login

    async def async_verify_credentials(self) -> None:
        """Prove the credentials work, by logging in for real."""
        await self._async_guarded(self._client.async_login())

    async def async_discover_cameras(self) -> list[TuyaIpcP2pCameraConfig]:
        """
        Return the account's devices that this integration can stream.

        Only a camera answers the IPC config API, so the API itself is the
        filter — a device that answers it is one the P2P path works against.
        """
        cameras = await self._async_guarded(self._client.async_discover_cameras())
        return [
            {
                "device_id": camera.device_id,
                "name": camera.name,
                "local_key": camera.local_key,
            }
            for camera in cameras
        ]

    async def async_camera_states(
        self, device_ids: frozenset[str]
    ) -> dict[str, TuyaIpcP2pCameraState]:
        """
        Return what the account's device list says about the configured cameras.

        This is the cheap poll: it lists the account's devices and never probes
        the IPC config API, so it can run on every refresh without minting a
        cloud session for every device on the account.
        """
        devices: list[TuyaDevice] = await self._async_guarded(
            self._client.async_list_devices(),
        )
        return {
            device.device_id: {
                "name": device.name,
                "online": device.online,
                "local_key": device.local_key,
            }
            for device in devices
            if device.device_id in device_ids
        }

    async def async_chime_devices(  # noqa: PLR0915 -- optional multi-DP discovery
        self,
    ) -> dict[str, dict[str, object]]:
        """
        Discover devices that actually report one of Tuya's chime DPs.

        AOSU accounts can expose the indoor HomeBase separately from its
        doorbell. Probe account devices at a low rate and create controls only
        for devices that report the documented chime datapoints. This reads
        cloud state only; it does not wake a camera or open a P2P stream.
        """
        devices: list[TuyaDevice] = await self._async_guarded(
            self._client.async_list_devices(),
        )
        linked_base_ids: set[str] = set()
        cameras_by_base: dict[str, set[str]] = {}
        device_ids_by_cp = {
            device.cp_device_id: device.device_id
            for device in devices
            if device.cp_device_id
        }
        try:
            links = (
                await self.async_get_aosu_device_links() if self._aosu_linked else ()
            )
            links_by_serial = {link.serial_number: link for link in links}
            for camera in links:
                if not camera.base_serial_number:
                    continue
                base = links_by_serial.get(camera.base_serial_number)
                camera_id = device_ids_by_cp.get(camera.tuya_device_id)
                base_id = device_ids_by_cp.get(base.tuya_device_id) if base else None
                if camera_id:
                    cameras_by_base.setdefault(camera.base_serial_number, set()).add(
                        camera_id
                    )
                if base_id:
                    linked_base_ids.add(base_id)
                    cameras_by_base.setdefault(base_id, set()).update(
                        cameras_by_base.get(camera.base_serial_number, set())
                    )
        except TuyaIpcP2pError as exception:
            # AOSU linkage is an optional aid for finding HomeBase DPs. Keep
            # the existing Tuya category/name discovery usable without it.
            LOGGER.debug(
                "Could not resolve linked AOSU HomeBase (%s)",
                type(exception).__name__,
            )
        LOGGER.debug(
            "Resolved %d linked AOSU HomeBase device IDs for chime discovery",
            len(linked_base_ids),
        )
        candidates = [
            device
            for device in devices
            if device.device_id in linked_base_ids
            or device.category.casefold() in {"sp", "ipc"}
            or any(
                token in device.name.casefold()
                for token in (
                    "doorbell",
                    "homebase",
                    "home base",
                    "base",
                    "chime",
                    "station",
                )
            )
        ]
        # AOSU serials and cpDeviceIds are not Tuya devIds. Query only IDs
        # resolved from the Tuya account inventory.
        candidate_map = {
            device.device_id: (device.name, device.category) for device in candidates
        }
        for device_id in linked_base_ids:
            candidate_map.setdefault(device_id, ("HomeBase", ""))
        semaphore = asyncio.Semaphore(4)

        async def read(
            device_id: str, name: str, category: str
        ) -> tuple[str, dict[str, object]] | None:
            async with semaphore:
                try:
                    response = await self._async_guarded(
                        self._client.async_get_device_dps(device_id)
                    )
                except TuyaIpcP2pApiClientError as exception:
                    # A non-chime camera may not support this endpoint. Keep
                    # the optional settings scan from affecting video setup.
                    LOGGER.debug(
                        "Could not read optional DP state for an account device (%s)",
                        type(exception).__name__,
                    )
                    return None
            datapoints = _reported_datapoints(response)
            chime_values: dict[str, object] = {}
            for datapoint, value in datapoints.items():
                if datapoint in _AOSU_HOMEBASE_DP_IDS:
                    normalized_homebase = _normalize_aosu_homebase_dp(datapoint, value)
                    if normalized_homebase is not None:
                        chime_values[datapoint] = normalized_homebase
                elif datapoint == "232":
                    # The APK's V8P model map defines HomeBaseVolume as an
                    # integer DP 232 (H2L uses the older JSON DP 123).
                    normalized_volume = _normalize_aosu_v8p_homebase_volume(value)
                    if normalized_volume is not None:
                        chime_values[datapoint] = normalized_volume
                elif datapoint == "234":
                    # V8P's single DP 234 carries both DeviceRing (b/bu) and
                    # StationRing (s/su). Keep only valid advertised choices.
                    normalized_rings = _normalize_aosu_v8p_ring_dp(value)
                    if normalized_rings is not None:
                        chime_values[datapoint] = normalized_rings
                elif datapoint in _CHIME_DP_IDS:
                    chime_values[datapoint] = value
            if not chime_values:
                return None
            return device_id, {
                "device_id": device_id,
                "name": name,
                "category": category,
                "datapoints": chime_values,
                "linked_camera_ids": sorted(cameras_by_base.get(device_id, set())),
            }

        results = await asyncio.gather(
            *(
                read(device_id, name, category)
                for device_id, (name, category) in candidate_map.items()
            )
        )
        chime_devices = {item[0]: item[1] for item in results if item is not None}
        LOGGER.debug(
            "Found chime datapoints on %d Tuya account devices",
            len(chime_devices),
        )
        return chime_devices

    async def async_publish_chime_dp(
        self,
        device_id: str,
        datapoint: str,
        value: int,
        *,
        selection_key: str | None = None,
    ) -> bool:
        """Write one supported chime setting to its reported Tuya device."""
        if datapoint not in _CHIME_DP_IDS:
            raise ValueError(_ERROR_UNSUPPORTED_CHIME_DP)
        valid_ranges = {
            "123": range(101),
            "155": range(2),
            "156": range(1, 5),
            "157": range(101),
            "165": range(5),
            "232": range(101),
        }
        if datapoint in {"124", "234"}:
            # The selected IDs are validated against the exact advertised list
            # by the coordinator; do not guess a fixed ringtone range.
            valid_value = (
                isinstance(value, int)
                and not isinstance(value, bool)
                and value >= 0
                and (
                    (datapoint == "124" and selection_key in {None, "s"})
                    or (datapoint == "234" and selection_key in {"s", "b"})
                )
            )
        else:
            valid_value = (
                selection_key is None
                and isinstance(value, int)
                and not isinstance(value, bool)
                and value in valid_ranges[datapoint]
            )
        if not valid_value:
            raise ValueError(_ERROR_CHIME_DP_RANGE)
        dp_value: JsonValue = value
        if datapoint == "123":
            # AOSU's H2L HomeBase volume DP carries a JSON string, not an int.
            dp_value = json.dumps({"volume": value}, separators=(",", ":"))
        elif datapoint == "124":
            # The APK's station-ring parser publishes the chosen tone as {"s": id}.
            dp_value = json.dumps({"s": value}, separators=(",", ":"))
        elif datapoint == "234":
            # The V8P APK routes station and device rings through DP 234,
            # writing {"s": id} or {"b": id} respectively.
            dp_value = json.dumps({selection_key: value}, separators=(",", ":"))
        return await self._async_guarded(
            self._client.async_publish_device_dps(device_id, {datapoint: dp_value})
        )

    def create_stream(
        self,
        device_id: str,
        local_key: str,
        motion_sensitivity: float,
        ffmpeg_binary: str | None = None,
    ) -> CameraStream:
        """Build a supervised stream for one camera; nothing connects until start."""
        if ffmpeg_binary is not None:
            return self._client.create_camera_stream(
                device_id=device_id,
                local_key=local_key,
                motion_sensitivity=motion_sensitivity,
                ffmpeg_binary=ffmpeg_binary,
            )
        return self._client.create_camera_stream(
            device_id=device_id,
            local_key=local_key,
            motion_sensitivity=motion_sensitivity,
        )

    async def async_close(self) -> None:
        """Release whatever the SDK client owns."""
        await self._client.async_close()

    async def _async_guarded[ResultT](self, call: Awaitable[ResultT]) -> ResultT:
        """Await one SDK call, translating its errors into this integration's."""
        try:
            return await call
        except AosuConfigurationError as exception:
            raise TuyaIpcP2pApiClientError(AOSU_CONFIGURATION_FAILURE) from exception
        except AosuConnectionError as exception:
            raise TuyaIpcP2pApiClientCommunicationError(
                AOSU_CONNECTION_FAILURE
            ) from exception
        except AosuLoginError as exception:
            marker = (
                AOSU_LINKAGE_FAILURE
                if "no linked Tuya username" in str(exception)
                else AOSU_LOGIN_FAILURE
            )
            raise TuyaIpcP2pApiClientAuthenticationError(marker) from exception
        except TuyaIpcP2pAuthenticationError as exception:
            message = f"Failed to authenticate: {exception}"
            if exception.gateway_code:
                message += f" (gateway code: {exception.gateway_code})"
            raise TuyaIpcP2pApiClientAuthenticationError(
                message, gateway_code=exception.gateway_code
            ) from exception
        except TuyaIpcP2pConnectionError as exception:
            message = f"Failed to reach the Tuya cloud: {exception}"
            raise TuyaIpcP2pApiClientCommunicationError(message) from exception
        except TuyaIpcP2pError as exception:
            message = f"Failed to talk to the Tuya cloud: {exception}"
            raise TuyaIpcP2pApiClientError(message) from exception


def _reported_datapoints(response: JsonObject) -> dict[str, object]:
    """Normalize the map and list forms returned by Tuya's DP query endpoint."""
    raw: object = response.get("dps", response.get("dpList", response))
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return {}
    if isinstance(raw, list):
        values: dict[str, object] = {}
        for item in raw:
            if not isinstance(item, dict):
                continue
            datapoint = item.get("dpId", item.get("dp_id", item.get("id")))
            value = item.get("value")
            if datapoint is not None and isinstance(datapoint, (str, int)):
                values[str(datapoint)] = value
        return values
    if not isinstance(raw, dict):
        return {}
    values = {}
    for datapoint, raw_value in raw.items():
        if not isinstance(datapoint, str):
            continue
        value = (
            raw_value["value"]
            if isinstance(raw_value, dict) and "value" in raw_value
            else raw_value
        )
        values[datapoint] = value
    return values


_MAX_CHIME_VOLUME = 100


def _normalize_aosu_homebase_dp(
    datapoint: str, value: object
) -> dict[str, object] | None:
    """Validate and decode the AOSU HomeBase DPs used by its Android app."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return None
    if not isinstance(value, dict):
        return None

    if datapoint == "123":
        volume = value.get("volume")
        if (
            isinstance(volume, int)
            and not isinstance(volume, bool)
            and 0 <= volume <= _MAX_CHIME_VOLUME
        ):
            return {"volume": volume}
        return None

    if datapoint == "124":
        tones = value.get("s")
        selected = value.get("su")
        if (
            isinstance(tones, list)
            and tones
            and all(
                isinstance(tone, int) and not isinstance(tone, bool) and tone >= 0
                for tone in tones
            )
            and isinstance(selected, int)
            and not isinstance(selected, bool)
            and selected in tones
        ):
            return {"s": tones, "su": selected}
    return None


def _normalize_aosu_v8p_homebase_volume(value: object) -> int | None:
    """Validate the V8P HomeBase volume DP 232 (plain integer 0 to 100)."""
    if isinstance(value, str) and value.isdecimal():
        value = int(value)
    if (
        isinstance(value, int)
        and not isinstance(value, bool)
        and 0 <= value <= _MAX_CHIME_VOLUME
    ):
        return value
    return None


def _normalize_aosu_v8p_ring_dp(value: object) -> dict[str, object] | None:
    """Parse the V8P shared DP 234 station/device ringtone structure."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return None
    if not isinstance(value, dict):
        return None

    normalized: dict[str, object] = {}
    for choices_key, selected_key in (("s", "su"), ("b", "bu")):
        choices = value.get(choices_key)
        selected = value.get(selected_key)
        if (
            isinstance(choices, list)
            and choices
            and all(
                isinstance(item, int) and not isinstance(item, bool) and item >= 0
                for item in choices
            )
            and isinstance(selected, int)
            and not isinstance(selected, bool)
            and selected in choices
        ):
            normalized[choices_key] = choices
            normalized[selected_key] = selected
    return normalized or None
