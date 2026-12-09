"""
AOSU authenticated Agora playback API.

The Android client obtains its playback credentials from AOSU's own cloud
after AOSU login. This client intentionally does not perform the separate
linked-Tuya UID password login.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import aiohttp

from .aosu_auth import (
    _AOSU_DEVICE_ID,
    _AOSU_HOSTS,
    AosuClientIdentity,
    AosuCredentials,
    AosuLogin,
    _request_metadata,
    async_aosu_login,
)
from .exceptions import (
    TuyaIpcP2pAuthenticationError,
    TuyaIpcP2pConnectionError,
    TuyaIpcP2pError,
)

_TIMEOUT_SECONDS = 20
_HTTP_CLIENT_ERROR = 400
_HTTP_SERVER_ERROR = 500

if TYPE_CHECKING:
    from collections.abc import Iterator


class AosuApiAuthenticationError(TuyaIpcP2pAuthenticationError):
    """AOSU rejected an authenticated device or playback request."""

    def __init__(
        self, message: str = "AOSU rejected the authenticated request"
    ) -> None:
        """Initialize a sanitized API authentication error."""
        super().__init__(message)


class AosuApiConnectionError(TuyaIpcP2pConnectionError):
    """AOSU's account or playback API could not be reached."""

    def __init__(self, message: str = "Could not reach AOSU cloud") -> None:
        """Initialize a sanitized API connection error."""
        super().__init__(message)


class AosuApiResponseError(AosuApiAuthenticationError):
    """AOSU returned a response that does not match the observed API schema."""

    def __init__(
        self, message: str = "AOSU returned an unexpected API response"
    ) -> None:
        """Initialize a sanitized API response error."""
        super().__init__(message)


class AosuApiConfigurationError(TuyaIpcP2pError):
    """The requested AOSU API region is not implemented."""

    def __init__(self) -> None:
        """Initialize an unsupported-region error."""
        super().__init__("AOSU cloud access is configured for the US region")


@dataclass(frozen=True, slots=True)
class AosuChannelCredential:
    """Per-camera Agora channel credentials returned by AOSU."""

    serial_number: str
    channel: str = field(repr=False)
    token: str = field(repr=False)
    device_rtm_channel_id: str = field(default="", repr=False)
    encryption_key: str = field(default="", repr=False)
    encryption_kdf_salt: str = field(default="", repr=False)


@dataclass(frozen=True, slots=True)
class AosuPlaybackInfo:
    """Short-lived AOSU-issued Agora credentials for the requested devices."""

    app_id: str = field(repr=False)
    channels: tuple[AosuChannelCredential, ...]
    # Preserve the RTC identity used in getPlayInfo. If AOSU binds the issued
    # token to that identity, the downstream Agora join must reuse it.
    rtc_id: int
    rtm_id: str = field(repr=False)
    rtm_token: str = field(default="", repr=False)
    expires_at: int | None = None
    server_time: int | None = None


async def async_aosu_playback_info(
    credentials: AosuCredentials,
    serial_number: str,
    session: aiohttp.ClientSession,
    *,
    rtm_id: str | None = None,
    rtc_id: int | None = None,
) -> tuple[AosuLogin, AosuPlaybackInfo]:
    """
    Run the observed AOSU login → playback-credential flow.

    This path deliberately stops before Tuya's separate linked-UID password
    login. The AOSU player requests its Agora credentials with the AOSU
    ``uid``/``sid`` session and a known camera serial number.
    """
    account = await async_aosu_login(
        credentials.email,
        credentials.password,
        credentials.country_code,
        credentials.region,
        session,
        identity=credentials.client_identity,
    )
    identity = credentials.client_identity
    if identity is not None:
        if serial_number != identity.selected_device_id:
            raise AosuApiResponseError
        # The APK requests grants for the complete Thing device inventory.
        # Keep that wire shape, then let the caller select its chosen camera.
        device_ids = list(identity.device_ids)
    else:
        device_ids = [serial_number]
    client = AosuCloudClient(
        credentials.region,
        session,
        rtm_id=rtm_id,
        rtc_id=rtc_id,
        identity=identity,
    )
    playback = await client.async_get_playback_info(account, device_ids)
    return account, playback


def _walk(value: Any) -> Iterator[Any]:
    """Yield nested JSON values, decoding JSON strings used by some responses."""
    yield value
    if isinstance(value, dict):
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)
    elif isinstance(value, str):
        try:
            decoded = json.loads(value)
        except json.JSONDecodeError:
            return
        if isinstance(decoded, (dict, list)):
            yield from _walk(decoded)


def _as_string(value: Any) -> str:
    return str(value).strip() if isinstance(value, (str, int)) else ""


def _first_field(value: Any, *names: str) -> str:
    for item in _walk(value):
        if isinstance(item, dict):
            for name in names:
                result = _as_string(item.get(name))
                if result:
                    return result
    return ""


def _check_response(payload: Any) -> None:
    """Reject common AOSU error envelopes without exposing remote text."""
    if not isinstance(payload, (dict, list)):
        raise AosuApiResponseError
    if not isinstance(payload, dict):
        return
    if payload.get("success") is False:
        raise AosuApiAuthenticationError
    for name in ("errno", "errorCode", "code"):
        code = payload.get(name)
        if code is None:
            continue
        if str(code).upper() not in {"0", "200", "SUCCESS", "000000"}:
            raise AosuApiAuthenticationError


class AosuCloudClient:
    """Call the AOSU account APIs using the UID/SID from AOSU login."""

    def __init__(
        self,
        region: str,
        session: aiohttp.ClientSession,
        *,
        rtm_id: str | None = None,
        rtc_id: int | None = None,
        identity: AosuClientIdentity | None = None,
    ) -> None:
        """Create the client for a supported AOSU account region."""
        region_key = region.lower()
        self._host = _AOSU_HOSTS.get(region_key)
        if self._host is None:
            raise AosuApiConfigurationError
        self._session = session
        self._identity = identity
        # GzPlayAuthSdk builds this as
        # ``Android:<DeviceUtils ID>:<currentTimeMillis>``. Reuse the process
        # client ID already sent in Gz-Imei and match the observed separator.
        # Callers may still supply a full RTM identity from a verified runtime.
        self._rtm_id = (
            rtm_id
            or f"Android:{identity.fingerprint if identity else _AOSU_DEVICE_ID}:{int(time.time() * 1000)}"
        )
        # GzPlayAuthSdk creates a positive nine-digit UID with
        # Random.nextInt(100_000_000, 1_000_000_000). Keep the upper bound
        # exclusive, matching Kotlin's and Python's range semantics.
        self._rtc_id = rtc_id or secrets.randbelow(900_000_000) + 100_000_000

    async def _post_json(
        self,
        path: str,
        account: AosuLogin,
        *,
        data: Any = None,
    ) -> Any:
        if not account.uid or not account.sid:
            raise AosuApiAuthenticationError
        query, headers = _request_metadata(
            uid=account.uid, sid=account.sid, identity=self._identity
        )
        try:
            async with asyncio.timeout(_TIMEOUT_SECONDS):
                async with self._session.post(
                    f"{self._host}{path}",
                    params=query,
                    headers=headers,
                    data=data,
                ) as response:
                    if response.status >= _HTTP_SERVER_ERROR:
                        raise AosuApiConnectionError
                    if response.status >= _HTTP_CLIENT_ERROR:
                        raise AosuApiAuthenticationError
                    try:
                        payload = await response.json(content_type=None)
                    except (json.JSONDecodeError, aiohttp.ContentTypeError) as error:
                        raise AosuApiResponseError from error
        except TimeoutError as error:
            raise AosuApiConnectionError from error
        except aiohttp.ClientError as error:
            raise AosuApiConnectionError from error
        _check_response(payload)
        return payload

    async def async_get_playback_info(
        self,
        account: AosuLogin,
        serial_numbers: list[str] | tuple[str, ...],
        *,
        refresh: bool = True,
    ) -> AosuPlaybackInfo:
        """Request the AOSU-issued Agora credentials used by the APK player."""
        serials = tuple(
            dict.fromkeys(sn.strip() for sn in serial_numbers if sn.strip())
        )
        if not serials:
            raise AosuApiResponseError
        form: list[tuple[str, str]] = [
            ("type", "agora"),
            ("rtmId", self._rtm_id),
            ("rtcId", str(self._rtc_id)),
            *(("sn[]", serial) for serial in serials),
            ("refresh", str(refresh).lower()),
        ]
        payload = await self._post_json("/v1/sts/getPlayInfo", account, data=form)
        root = next(
            (
                item
                for item in _walk(payload)
                if isinstance(item, dict) and isinstance(item.get("channelList"), list)
            ),
            None,
        )
        if root is None:
            raise AosuApiResponseError
        channels: list[AosuChannelCredential] = []
        for item in root["channelList"]:
            if not isinstance(item, dict):
                continue
            serial = _as_string(item.get("sn"))
            channel = _as_string(item.get("channel"))
            token = _as_string(item.get("token"))
            if serial and channel and token:
                channels.append(
                    AosuChannelCredential(
                        serial_number=serial,
                        channel=channel,
                        token=token,
                        device_rtm_channel_id=(
                            _as_string(item.get("devChannelIdRtm"))
                        ),
                        encryption_key=_as_string(item.get("devEncKey")),
                        encryption_kdf_salt=_as_string(item.get("devEncKdfSalt")),
                    )
                )
        if not channels:
            raise AosuApiResponseError
        app_id = _first_field(root, "appid")
        if not app_id:
            raise AosuApiResponseError
        return AosuPlaybackInfo(
            app_id=app_id,
            channels=tuple(channels),
            rtc_id=self._rtc_id,
            rtm_id=self._rtm_id,
            rtm_token=_first_field(root, "tokenRtm"),
            expires_at=_safe_int(_first_field(root, "expireTimeRtm")),
            server_time=_safe_int(_first_field(root, "serverTime")),
        )

def _safe_int(value: str) -> int | None:
    try:
        return int(value)
    except ValueError:
        return None
