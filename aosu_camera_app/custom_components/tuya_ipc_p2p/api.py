"""Tuya IPC P2P API client, wrapping the SDK for Home Assistant."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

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
    AosuMotionEvent,
    AosuPlaybackInfo,
    async_aosu_playback_info,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable

    import aiohttp

    from .data import TuyaIpcP2pCameraConfig, TuyaIpcP2pCameraState
    from .tuya_ipc_p2p_sdk import CameraStream, TuyaDevice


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
