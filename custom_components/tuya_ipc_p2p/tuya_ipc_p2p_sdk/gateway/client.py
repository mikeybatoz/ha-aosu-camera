"""The Tuya mobile app gateway: signed, encrypted calls and what they return."""

from __future__ import annotations

import asyncio
import time
from dataclasses import replace
from logging import getLogger
from typing import TYPE_CHECKING, Self
from uuid import uuid4

import aiohttp
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from ..const import (
    AOSU_PROFILE_FAILURE,
    COMPOSITE_KEY,
    DEFAULT_DEVICE_FINGERPRINT,
    DEFAULT_REGION,
    LANGUAGE,
    gateway_url,
)
from ..crypto import md5_hex
from ..exceptions import (
    TuyaIpcP2pAuthenticationError,
    TuyaIpcP2pConnectionError,
    TuyaIpcP2pError,
    TuyaIpcP2pGatewayError,
    TuyaIpcP2pProtocolError,
)
from ..json_types import (
    JsonObject,
    JsonValue,
    dump_json,
    optional_str,
    parse_json_object,
    require_str,
)
from ..models import AccountSession, MqttIdentity, StreamConfig, TuyaDevice
from .body import decrypt_post_data, encrypt_post_data
from .identity import build_mqtt_identity
from .profile import GENERIC_GATEWAY_PROFILE, GatewayProfile, load_aosu_gateway_profile
from .signing import (
    body_key,
    build_sign_string,
    post_data_sign_field,
    pre_login_body_key,
    sign,
)

if TYPE_CHECKING:
    from types import TracebackType

_REQUEST_TIMEOUT_SECONDS = 20
_LOGIN_TOKEN_API = "smartlife.m.user.username.token.get"
_LOGIN_API = "smartlife.m.user.email.password.login"
_LOGIN_UID_TOKEN_API = "thing.m.user.username.token.get"
_LOGIN_UID_API = "thing.m.user.uid.password.login"
_RTC_CONFIG_API = "m.ipc.v4.rtc.config.get"
# Fresh sanitized capture of the first post-login Live View showed the app
# invoking smartlife.m.rtc.config.get v1.0 with a devId business parameter.
_AOSU_RTC_CONFIG_API = "smartlife.m.rtc.config.get"
_HOME_LIST_API = "tuya.m.location.list"
_DEVICE_LIST_API = "tuya.m.my.group.device.list"
_AOSU_HOME_LIST_API = "m.life.home.space.list"
_AOSU_DEVICE_LIST_API = "m.life.my.group.device.list"
LOGGER = getLogger(__name__)


def _encrypt_password(modulus_decimal: str, exponent: str, password_md5: str) -> str:
    """
    Encrypt the password MD5 under the key the token call hands out.

    The modulus arrives as a decimal string, the padding is PKCS#1 v1.5 and the
    output is hex rather than base64.
    """
    public_key = rsa.RSAPublicNumbers(int(exponent), int(modulus_decimal)).public_key()
    return public_key.encrypt(password_md5.encode(), padding.PKCS1v15()).hex()


def _encrypt_password_from_token(token: JsonObject, password_md5: str) -> str:
    """Encrypt the password digest using the token fields the Thing SDK reads.

    The bundled AOSU Thing SDK's ``loginWithUid`` callback explicitly builds
    its RSA public key from ``TokenBean.getPublicKey()`` and
    ``TokenBean.getExponent()``. A ``pbKey`` field may also appear in other
    Tuya gateway variants, but it is not the key representation this app uses.
    """
    LOGGER.info("Tuya login token RSA key representation: publicKey/exponent")
    return _encrypt_password(
        require_str(token, "publicKey"),
        require_str(token, "exponent"),
        password_md5,
    )


class GatewayClient:
    """
    Calls the mobile API gateway on behalf of one account.

    Every call is signed, its body is AES-GCM encrypted (``et=3``) and its
    response envelope is encrypted the same way. The client owns no session
    state: callers pass the :class:`AccountSession` back in, so a caller can
    hold several accounts against one client.
    """

    def __init__(
        self,
        region: str = DEFAULT_REGION,
        device_fingerprint: str = DEFAULT_DEVICE_FINGERPRINT,
        session: aiohttp.ClientSession | None = None,
        composite_key: str = COMPOSITE_KEY,
        aosu_linked: bool = False,
    ) -> None:
        """Point the client at a region and adopt an HTTP session, if one was given."""
        self._region = region
        self._aosu_linked = aosu_linked
        self._profile: GatewayProfile | None = None
        if aosu_linked:
            # The private profile lives on disk. Load it lazily in an executor
            # from async_ensure_profile so Home Assistant's event loop never
            # blocks on filesystem I/O during integration setup.
            self._profile_lock = asyncio.Lock()
        else:
            self._profile = replace(GENERIC_GATEWAY_PROFILE, signing_key=composite_key)
        self._url = gateway_url(region, aosu_linked=aosu_linked)
        self._device_fingerprint = device_fingerprint
        self._composite_key = (
            self._profile.signing_key if self._profile is not None else composite_key
        )
        self._session = session
        self._owns_session = session is None

    async def async_ensure_profile(self) -> None:
        """Load the private AOSU gateway profile without blocking the event loop."""
        if not self._aosu_linked:
            return
        async with self._profile_lock:
            if self._profile is not None:
                return
            try:
                self._profile = await asyncio.to_thread(load_aosu_gateway_profile)
            except ValueError as exception:
                raise TuyaIpcP2pAuthenticationError(
                    AOSU_PROFILE_FAILURE, gateway_code="AOSU_PROFILE_MISSING"
                ) from exception
            self._composite_key = self._profile.signing_key

    def get_session(self) -> aiohttp.ClientSession:
        """Return the gateway HTTP session, creating it on first use."""
        if self._session is None:
            self._session = aiohttp.ClientSession()
        return self._session

    async def __aenter__(self) -> Self:
        """Enter the context manager."""
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close the HTTP session this client created."""
        await self.async_close()

    async def async_close(self) -> None:
        """Release the HTTP session, but only the one this client opened itself."""
        if self._owns_session and self._session is not None:
            await self._session.close()
            self._session = None

    async def async_call(
        self,
        api: str,
        version: str,
        post: JsonValue,
        session: AccountSession | None = None,
        extra_params: dict[str, str] | None = None,
    ) -> JsonValue:
        """
        Issue one signed ``et=3`` request and return the decrypted result.

        Without a session the call is a pre-login one, whose body key is
        derived from the composite key alone.
        """
        await self.async_ensure_profile()
        # ThingApiParams.checkAPIName() in the AOSU-bundled SDK rewrites every
        # logical "thing.*" action to its "smartlife.*" wire action. Match
        # that behavior for AOSU's linked account, including both login calls.
        wire_api = self._wire_api_name(api)
        request_id = str(uuid4())
        key = (
            body_key(request_id, session.ecode, self._composite_key)
            if session
            else pre_login_body_key(request_id, self._composite_key)
        )
        encrypted = encrypt_post_data(key, dump_json(post))
        params = self._build_params(
            wire_api, version, request_id, encrypted, session, extra_params
        )
        return self._unwrap(wire_api, key, await self._post(wire_api, params))

    def _wire_api_name(self, api: str) -> str:
        """Return the endpoint name the bundled Android SDK puts on the wire."""
        if self._aosu_linked and api.startswith("thing."):
            return f"smartlife.{api[len('thing.') :]}"
        return api

    def _build_params(
        self,
        api: str,
        version: str,
        request_id: str,
        encrypted: str,
        session: AccountSession | None,
        extra_params: dict[str, str] | None,
    ) -> dict[str, str]:
        """Assemble the form parameters, signing the whitelisted ones."""
        profile = self._profile or GENERIC_GATEWAY_PROFILE
        params = {
            "a": api,
            "v": version,
            "clientId": profile.client_id,
            "time": str(int(time.time())),
            "requestId": request_id,
            "lang": LANGUAGE,
            "deviceId": self._device_fingerprint,
            "appVersion": profile.app_version,
            "ttid": profile.ttid,
            "os": "Android",
            "sdkVersion": profile.sdk_version,
            "chKey": profile.ch_key,
            "et": "3",
            "postData": encrypted,
        }
        if session:
            params["sid"] = session.sid
        if extra_params:
            params.update(extra_params)
        signed = dict(params)
        signed["postData"] = post_data_sign_field(encrypted)
        params["sign"] = sign(build_sign_string(signed), self._composite_key)
        return params

    async def _post(self, api: str, params: dict[str, str]) -> str:
        """Send the form and return the raw response text."""
        session = self.get_session()
        try:
            async with asyncio.timeout(_REQUEST_TIMEOUT_SECONDS):
                response = await session.post(
                    self._url,
                    data=params,
                    headers={
                        "Content-Type": "application/x-www-form-urlencoded",
                        "User-Agent": f"TY/{(self._profile or GENERIC_GATEWAY_PROFILE).app_version}",
                    },
                )
                response.raise_for_status()
                return await response.text()
        except TimeoutError as exception:
            raise TuyaIpcP2pConnectionError(
                f"Failed to call {api}: timed out"
            ) from exception
        except aiohttp.ClientError as exception:
            raise TuyaIpcP2pConnectionError(
                f"Failed to call {api}: {exception}"
            ) from exception

    def _unwrap(self, api: str, key: str, raw: str) -> JsonValue:
        """Decrypt the response envelope and return the inner result."""
        envelope = parse_json_object(raw)
        result = envelope.get("result")
        if isinstance(result, str) and result:
            inner = parse_json_object(decrypt_post_data(key, result))
            envelope = {**envelope, **inner}
            result = inner.get("result")
        error_code = optional_str(envelope, "errorCode")
        if error_code or envelope.get("success") is False:
            message = optional_str(envelope, "errorMsg") or "request rejected"
            raise TuyaIpcP2pGatewayError(api, error_code or "", message)
        if result is None:
            raise TuyaIpcP2pProtocolError(f"Failed to call {api}: empty result")
        return result

    async def _async_call_object(
        self,
        api: str,
        version: str,
        post: JsonValue,
        session: AccountSession | None = None,
        extra_params: dict[str, str] | None = None,
    ) -> JsonObject:
        """Call an API whose result must be an object."""
        result = await self.async_call(api, version, post, session, extra_params)
        if not isinstance(result, dict):
            raise TuyaIpcP2pProtocolError(
                f"Failed to call {api}: result is not an object"
            )
        return result

    async def _async_call_object_list(
        self,
        api: str,
        version: str,
        post: JsonValue,
        session: AccountSession,
        extra_params: dict[str, str] | None = None,
    ) -> list[JsonObject]:
        """Call an API whose result must be a list of objects."""
        result = await self.async_call(api, version, post, session, extra_params)
        if not isinstance(result, list):
            raise TuyaIpcP2pProtocolError(f"Failed to call {api}: result is not a list")
        return [item for item in result if isinstance(item, dict)]

    async def async_login(
        self, email: str, password: str, country_code: str
    ) -> AccountSession:
        """
        Log in with email and password.

        The password's MD5 is RSA-encrypted under the key the token call hands
        out, and posted to the login call. A refusal is an authentication error,
        except a rate limit, which is raised as the gateway error it is so the
        caller retries later instead of asking for new credentials.
        """
        try:
            token = await self._async_call_object(
                _LOGIN_TOKEN_API,
                "2.0",
                {"countryCode": country_code, "username": email, "isUid": False},
            )
            encrypted_password = _encrypt_password_from_token(token, md5_hex(password))
            account = await self._async_call_object(
                _LOGIN_API,
                "3.0",
                {
                    "countryCode": country_code,
                    "email": email,
                    "ifencrypt": 1,
                    "options": '{"group": 1}',
                    "passwd": encrypted_password,
                    "token": require_str(token, "token"),
                },
            )
        except TuyaIpcP2pGatewayError as exception:
            if exception.throttled:
                raise
            raise TuyaIpcP2pAuthenticationError(
                "Failed to log in", gateway_code=exception.code
            ) from None
        return AccountSession(
            sid=require_str(account, "sid"),
            ecode=require_str(account, "ecode"),
            uid=require_str(account, "uid"),
            device_fingerprint=self._device_fingerprint,
        )

    async def async_login_with_uid(
        self, uid: str, password: str, country_code: str
    ) -> AccountSession:
        """Log in with the linked Tuya UID used by AOSU's Thing SDK path.

        The AOSU APK asks ``thing.m.user.username.token.get`` v2.0 for a token
        using ``username=<linked Tuya username>`` and ``isUid=true``, then calls
        ``thing.m.user.uid.password.login`` v1.0. The APK's method named
        ``md5AsBase64`` actually returns lowercase MD5 hex; that value is
        RSA/PKCS#1-v1.5 encrypted and sent with ``ifencrypt`` and the standard
        group option. This standalone client currently signs the requests with
        the Tuya Smart Life app identity. The AOSU APK uses package
        ``com.glazero.android`` and a different signing certificate, so a
        rejected final login does not establish that the password is wrong or
        that this is an exact reproduction of AOSU's provisioned client.
        """
        try:
            token = await self._async_call_object(
                _LOGIN_UID_TOKEN_API,
                "2.0",
                {"countryCode": country_code, "username": uid, "isUid": True},
            )
            encrypted_password = _encrypt_password_from_token(token, md5_hex(password))
            account = await self._async_call_object(
                _LOGIN_UID_API,
                "1.0",
                {
                    "countryCode": country_code,
                    "uid": uid,
                    "passwd": encrypted_password,
                    "token": require_str(token, "token"),
                    "ifencrypt": 1,
                    "options": '{"group": 1}',
                },
            )
        except TuyaIpcP2pGatewayError as exception:
            if exception.throttled:
                raise
            raise TuyaIpcP2pAuthenticationError(
                "Failed to log in with linked UID", gateway_code=exception.code
            ) from None
        return AccountSession(
            sid=require_str(account, "sid"),
            ecode=require_str(account, "ecode"),
            uid=optional_str(account, "uid") or uid,
            device_fingerprint=self._device_fingerprint,
        )

    async def async_stream_config(
        self, session: AccountSession, device_id: str, local_key: str
    ) -> StreamConfig:
        """
        Fetch the RTC config a session is built from.

        Each fetch mints a fresh P2P session, media key and relay token, so a
        reconnect has to call this again rather than reuse the last result.
        """
        if self._aosu_linked:
            api = _AOSU_RTC_CONFIG_API
            # CameraBusiness.requestCameraInfo(deviceId, "", ...) ultimately
            # invokes smartlife.m.rtc.config.get v1.0. It puts devId in
            # encrypted postData, while ApiParams.setBizDM("ipc") adds
            # bizDM as an unencrypted form/query parameter. setCtId("") is a
            # no-op, so the active preview path sends no ctId.
            request: JsonObject = {"devId": device_id}
            extra_params = {"bizDM": "ipc"}
        else:
            api = _RTC_CONFIG_API
            request = {"devId": device_id}
            extra_params = None
        result = await self._async_call_object(
            api, "1.0", request, session, extra_params
        )
        return StreamConfig.from_json(result, device_id, local_key)

    async def async_publish_wireless_wake_dp(
        self, session: AccountSession, device_id: str
    ) -> bool:
        """Publish the AOSU low-power camera wake datapoint."""
        result = await self.async_call(
            "thing.m.device.dp.publish",
            "1.0",
            {
                "gwId": device_id,
                "devId": device_id,
                "dps": dump_json({"149": True}).decode("utf-8"),
            },
            session,
        )
        return result is True

    async def async_get_device_dps(
        self, session: AccountSession, device_id: str
    ) -> JsonObject:
        """Read the last cloud-reported datapoints for one Tuya device."""
        return await self._async_call_object(
            "thing.m.device.dp.get",
            "1.0",
            {"devId": device_id},
            session,
        )

    async def async_publish_device_dps(
        self,
        session: AccountSession,
        device_id: str,
        datapoints: JsonObject,
    ) -> bool:
        """Write selected datapoints using the same gateway call as camera wake."""
        result = await self.async_call(
            "thing.m.device.dp.publish",
            "1.0",
            {
                "gwId": device_id,
                "devId": device_id,
                "dps": dump_json(dict(datapoints)).decode("utf-8"),
            },
            session,
        )
        return result is True

    async def async_list_devices(self, session: AccountSession) -> list[TuyaDevice]:
        """Return every device on the account, across all of its homes."""
        if self._aosu_linked:
            home_api, home_version = _AOSU_HOME_LIST_API, "1.0"
            device_api, device_version = _AOSU_DEVICE_LIST_API, "2.2"
        else:
            home_api, home_version = _HOME_LIST_API, "2.1"
            device_api, device_version = _DEVICE_LIST_API, "1.0"
        homes = await self._async_call_object_list(home_api, home_version, {}, session)
        devices: list[TuyaDevice] = []
        seen: set[str] = set()
        for home in homes:
            group_id = home.get("gid")
            if not isinstance(group_id, int):
                continue
            if self._aosu_linked:
                raw_devices = await self._async_call_object_list(
                    device_api,
                    device_version,
                    {"gid": group_id},
                    session,
                )
            else:
                raw_devices = await self._async_call_object_list(
                    device_api,
                    device_version,
                    {},
                    session,
                    {"gid": str(group_id)},
                )
            for raw in raw_devices:
                device = _parse_device(raw)
                if device and device.device_id not in seen:
                    seen.add(device.device_id)
                    devices.append(device)
        return devices

    async def async_discover_cameras(self, session: AccountSession) -> list[TuyaDevice]:
        """
        Return the account's devices that answer the IPC config API.

        The API is the filter: only a camera has an RTC config, so a device
        that answers it is one this SDK can stream.
        """
        cameras: list[TuyaDevice] = []
        for device in await self.async_list_devices(session):
            if not device.local_key:
                continue
            try:
                await self.async_stream_config(
                    session, device.device_id, device.local_key
                )
            except TuyaIpcP2pError:
                continue
            cameras.append(device)
        return cameras

    def mqtt_identity(self, session: AccountSession) -> MqttIdentity:
        """Return the signaling broker identity of a logged-in account."""
        return build_mqtt_identity(
            session,
            self._region,
            aosu_linked=self._aosu_linked,
            profile=self._profile or GENERIC_GATEWAY_PROFILE,
        )


def _parse_device(raw: JsonObject) -> TuyaDevice | None:
    """Read one device list entry, skipping anything without an id."""
    device_id = optional_str(raw, "devId")
    if not device_id:
        return None
    # Account accessories such as a linked HomeBase can be controlled through
    # cloud datapoints without a stream local key. Keep them in the account
    # inventory; camera discovery still validates them through stream_config.
    local_key = optional_str(raw, "localKey") or ""
    online_value = raw.get("isOnline", raw.get("cloudOnline"))
    return TuyaDevice(
        device_id=device_id,
        name=optional_str(raw, "name") or device_id,
        category=optional_str(raw, "category") or "",
        local_key=local_key,
        product_id=optional_str(raw, "productId"),
        online=online_value if isinstance(online_value, bool) else True,
        cp_device_id=optional_str(raw, "cpDeviceId"),
    )
