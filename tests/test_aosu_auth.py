from __future__ import annotations

import asyncio
import base64
from datetime import UTC, datetime, timedelta, timezone
from unittest.mock import AsyncMock, Mock

import aiohttp
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.asymmetric.padding import PKCS1v15

from custom_components.tuya_ipc_p2p.tuya_ipc_p2p_sdk import aosu_auth
from custom_components.tuya_ipc_p2p.tuya_ipc_p2p_sdk import client as sdk_client
from custom_components.tuya_ipc_p2p.tuya_ipc_p2p_sdk.aosu_auth import (
    AosuClientIdentity,
    AosuConfigurationError,
    AosuConnectionError,
    AosuLogin,
    AosuLoginError,
    async_aosu_login,
    normalize_country_code,
)
from custom_components.tuya_ipc_p2p.tuya_ipc_p2p_sdk.crypto import md5_hex
from custom_components.tuya_ipc_p2p.tuya_ipc_p2p_sdk.exceptions import (
    TuyaIpcP2pAuthenticationError,
    TuyaIpcP2pGatewayError,
)
from custom_components.tuya_ipc_p2p.tuya_ipc_p2p_sdk.gateway import (
    client as sdk_gateway_client,
)
from custom_components.tuya_ipc_p2p.tuya_ipc_p2p_sdk.models import AccountSession


class _RequestContext:
    def __init__(self, response):
        self.response = response

    async def __aenter__(self):
        return self.response

    async def __aexit__(self, *_args):
        return None


def _session(payload):
    response = Mock(status=200)
    response.json = AsyncMock(return_value=payload)
    session = Mock()
    session.post.return_value = _RequestContext(response)
    return session


async def test_aosu_login_uses_expected_us_request_and_returns_linked_username():
    session = _session(
        {
            "success": True,
            "result": {
                "user": {
                    "uid": "aosu-user-id",
                    "sid": "short-lived-session",
                    "tuyaUsername": "linked-user",
                    "countryCode": "+1",
                }
            },
        }
    )

    result = await async_aosu_login(
        " User@Example.com ", "fake-password", "+1", "us", session
    )

    assert result == AosuLogin(
        "linked-user", "1", "aosu-user-id", "short-lived-session"
    )
    call = session.post.call_args
    assert call.args[0] == "https://api-us.aosulife.com/v1/user/login"
    assert call.kwargs["data"]["region"] == "US"
    assert call.kwargs["data"]["countryCode"] == "1"
    assert call.kwargs["data"]["countryAbbr"] == "US"
    assert call.kwargs["data"]["email"] == "user@example.com"
    assert call.kwargs["data"]["type"] == "1"
    assert call.kwargs["data"]["pwType"] == "2"
    encrypted_password = call.kwargs["data"]["password"]
    assert encrypted_password != "fake-password"
    assert len(base64.b64decode(encrypted_password, validate=True)) % 16 == 0
    assert call.kwargs["params"]["uuid"]
    assert call.kwargs["headers"]["Gz-Uid"] == ""
    assert "fake-password" not in repr(call.kwargs)


def test_password_encryption_matches_apk_transform_vector():
    assert aosu_auth._encrypt_password("fake-password") == "+wLKQKtc3Hj1QE0pCO6cew=="


def test_request_timezone_matches_android_colon_format(monkeypatch):
    class _FixedDateTime:
        @staticmethod
        def now(tz=None):
            return datetime(2026, 1, 15, 12, 0, tzinfo=tz or UTC)

    monkeypatch.setattr(aosu_auth, "datetime", _FixedDateTime)
    monkeypatch.setattr(
        aosu_auth, "ZoneInfo", lambda _name: timezone(timedelta(hours=-5))
    )
    identity = AosuClientIdentity(
        fingerprint="test-device-id",
        device_ids=("camera-1",),
        selected_device_id="camera-1",
        timezone_id="America/New_York",
    )

    _, headers = aosu_auth._request_metadata(identity=identity)

    assert headers["Gz-Timezone"] == "-05:00"
    assert headers["Gz-TimezoneID"] == "America/New_York"


@pytest.mark.parametrize(("value", "expected"), [("1", "1"), ("+1", "1")])
def test_country_code_normalization(value, expected):
    assert normalize_country_code(value) == expected


def test_country_code_must_be_numeric():
    with pytest.raises(AosuConfigurationError, match="calling code"):
        normalize_country_code("US")


async def test_unsupported_region_does_not_send_a_request():
    session = _session({})

    with pytest.raises(AosuConfigurationError, match="US region only"):
        await async_aosu_login("user@example.com", "fake-password", "1", "eu", session)

    session.post.assert_not_called()


async def test_rejected_login_error_does_not_include_credentials():
    session = _session({"success": False, "errno": 104})

    with pytest.raises(AosuLoginError) as error:
        await async_aosu_login("user@example.com", "fake-password", "1", "us", session)

    assert "fake-password" not in str(error.value)
    assert "user@example.com" not in str(error.value)


async def test_linked_client_runs_aosu_then_uid_login(monkeypatch):
    session = object()
    account = object()
    calls = {}

    class _Gateway:
        def __init__(self, *args, **kwargs):
            calls["gateway_args"] = args
            calls["gateway_kwargs"] = kwargs

        def get_session(self):
            return session

        async def async_login_with_uid(self, *args):
            calls["uid_login_args"] = args
            return account

    aosu_login = AsyncMock(return_value=AosuLogin("linked-user", "1"))
    monkeypatch.setattr(sdk_client, "GatewayClient", _Gateway)
    monkeypatch.setattr(sdk_client, "async_aosu_login", aosu_login)
    client = sdk_client.TuyaIpcP2pClient(
        "user@example.com",
        "fake-password",
        "+1",
        region="us",
        session=session,
        login_with_uid=True,
    )

    result = await client.async_login()

    assert result is account
    aosu_login.assert_awaited_once_with(
        "user@example.com", "fake-password", "+1", "us", session
    )
    assert calls["gateway_kwargs"]["aosu_linked"] is True
    assert calls["uid_login_args"] == ("linked-user", "fake-password", "1")


def test_aosu_gateway_uses_android_sdk_wire_action_names():
    aosu_gateway = sdk_gateway_client.GatewayClient(aosu_linked=True)
    standard_gateway = sdk_gateway_client.GatewayClient(aosu_linked=False)

    assert aosu_gateway._wire_api_name("thing.m.user.username.token.get") == (
        "smartlife.m.user.username.token.get"
    )
    assert aosu_gateway._wire_api_name("thing.m.user.uid.password.login") == (
        "smartlife.m.user.uid.password.login"
    )
    assert aosu_gateway._wire_api_name("smartlife.m.rtc.config.get") == (
        "smartlife.m.rtc.config.get"
    )
    assert standard_gateway._wire_api_name("thing.m.user.uid.password.login") == (
        "thing.m.user.uid.password.login"
    )


async def test_final_uid_login_keeps_only_safe_gateway_code(monkeypatch):
    gateway = sdk_gateway_client.GatewayClient(aosu_linked=True)
    gateway_call = AsyncMock(
        side_effect=[
            {"pbKey": "ephemeral-public-key", "token": "ephemeral"},
            TuyaIpcP2pGatewayError(
                "thing.m.user.uid.password.login",
                "MOCK_GATEWAY_REJECTED",
                "private remote response text",
            ),
        ]
    )
    monkeypatch.setattr(gateway, "_async_call_object", gateway_call)
    monkeypatch.setattr(
        sdk_gateway_client,
        "_encrypt_password_from_token",
        lambda *_args: "ciphertext",
    )

    with pytest.raises(TuyaIpcP2pAuthenticationError) as error:
        await gateway.async_login_with_uid("linked-user", "fake-password", "1")

    assert error.value.gateway_code == "MOCK_GATEWAY_REJECTED"
    assert "private remote response text" not in str(error.value)
    assert gateway_call.await_count == 2
    assert gateway_call.await_args_list[0].args[:2] == (
        "thing.m.user.username.token.get",
        "2.0",
    )
    assert gateway_call.await_args_list[1].args[:2] == (
        "thing.m.user.uid.password.login",
        "1.0",
    )


async def test_linked_uid_login_encrypts_the_apk_password_digest_and_request_shape(
    monkeypatch,
):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_numbers = private_key.public_key().public_numbers()
    token = {
        "publicKey": str(public_numbers.n),
        "exponent": str(public_numbers.e),
        "token": "one-time-token",
    }
    account = {
        "sid": "session-id",
        "ecode": "session-code",
        "uid": "linked-user-id",
    }
    gateway = sdk_gateway_client.GatewayClient(aosu_linked=True)
    gateway_call = AsyncMock(side_effect=[token, account])
    monkeypatch.setattr(gateway, "_async_call_object", gateway_call)

    result = await gateway.async_login_with_uid(
        "linked-user-id", "test-only-password", "1"
    )

    assert result.uid == "linked-user-id"
    token_request = gateway_call.await_args_list[0].args
    assert token_request[:2] == ("thing.m.user.username.token.get", "2.0")
    assert token_request[2] == {
        "countryCode": "1",
        "username": "linked-user-id",
        "isUid": True,
    }
    final_request = gateway_call.await_args_list[1].args
    assert final_request[:2] == ("thing.m.user.uid.password.login", "1.0")
    body = final_request[2]
    assert body["countryCode"] == "1"
    assert body["uid"] == "linked-user-id"
    assert body["token"] == "one-time-token"
    assert body["ifencrypt"] == 1
    assert body["options"] == '{"group": 1}'

    encrypted_digest = bytes.fromhex(body["passwd"])
    digest = private_key.decrypt(encrypted_digest, PKCS1v15())
    assert digest.decode("ascii") == md5_hex("test-only-password")


async def test_aosu_stream_config_matches_active_camera_business_request(monkeypatch):
    gateway = sdk_gateway_client.GatewayClient(aosu_linked=True)
    gateway_call = AsyncMock(
        return_value={
            "p2pConfig": {
                "session": {
                    "sessionId": "session-id",
                    "aesKey": "00112233445566778899aabbccddeeff",
                    "iceUfrag": "ufrag",
                    "icePassword": "ice-password",
                },
                "tcpRelay": {
                    "urls": ["tcp4:127.0.0.1:1443"],
                    "username": "expiry:user",
                    "credential": "credential",
                    "sessionId": "relay-session",
                },
            }
        }
    )
    monkeypatch.setattr(gateway, "_async_call_object", gateway_call)
    session = AccountSession("sid", "ecode", "uid", "fingerprint")

    config = await gateway.async_stream_config(session, "device-id", "local-key")

    assert config.device_id == "device-id"
    assert config.local_key == "local-key"
    gateway_call.assert_awaited_once_with(
        "smartlife.m.rtc.config.get",
        "1.0",
        {"devId": "device-id"},
        session,
        {"bizDM": "ipc"},
    )


def test_token_rsa_fields_take_precedence_over_other_public_key_fields():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_numbers = private_key.public_key().public_numbers()
    encrypted_hex = sdk_gateway_client._encrypt_password_from_token(
        {
            "publicKey": str(public_numbers.n),
            "exponent": str(public_numbers.e),
            "pbKey": "not-the-token-key",
        },
        md5_hex("test-only-password"),
    )

    digest = private_key.decrypt(bytes.fromhex(encrypted_hex), PKCS1v15())

    assert digest.decode("ascii") == md5_hex("test-only-password")


def test_authentication_error_discards_unsafe_gateway_code():
    error = TuyaIpcP2pAuthenticationError(
        "linked UID login failed", gateway_code="BAD CODE; secret"
    )

    assert error.gateway_code is None


async def test_aosu_server_error_is_classified_as_aosu_connection_failure():
    session = _session({})
    session.post.return_value.response.status = 503

    with pytest.raises(AosuConnectionError, match="AOSU login service"):
        await async_aosu_login("user@example.com", "fake-password", "1", "us", session)


async def test_aosu_http_client_error_does_not_leak_transport_details():
    session = Mock()
    session.post.side_effect = aiohttp.ClientError("private transport detail")

    with pytest.raises(AosuConnectionError) as error:
        await async_aosu_login("user@example.com", "fake-password", "1", "us", session)

    assert "private transport detail" not in str(error.value)


async def test_aosu_login_timeout_is_classified_separately(monkeypatch):
    class _SlowRequestContext:
        async def __aenter__(self):
            await asyncio.sleep(0.1)

        async def __aexit__(self, *_args):
            return None

    monkeypatch.setattr(aosu_auth, "_TIMEOUT_SECONDS", 0.001)
    session = Mock()
    session.post.return_value = _SlowRequestContext()

    with pytest.raises(AosuConnectionError, match="timed out"):
        await async_aosu_login("user@example.com", "fake-password", "1", "us", session)


async def test_aosu_playback_login_does_not_require_a_linked_tuya_username():
    session = _session(
        {"success": True, "result": {"uid": "aosu-user-id", "sid": "session"}}
    )

    result = await async_aosu_login(
        "user@example.com", "fake-password", "1", "us", session
    )

    assert result.uid == "aosu-user-id"
    assert result.sid == "session"
    assert result.tuya_username is None
