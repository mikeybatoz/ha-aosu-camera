from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.tuya_ipc_p2p.api import TuyaIpcP2pApiClient
from custom_components.tuya_ipc_p2p.exceptions import (
    TuyaIpcP2pApiClientAuthenticationError,
    TuyaIpcP2pApiClientCommunicationError,
    TuyaIpcP2pApiClientError,
)
from custom_components.tuya_ipc_p2p.tuya_ipc_p2p_sdk import (
    AOSU_CONFIGURATION_FAILURE,
    AOSU_CONNECTION_FAILURE,
    AOSU_LINKAGE_FAILURE,
    AOSU_LOGIN_FAILURE,
    TuyaDevice,
    TuyaIpcP2pAuthenticationError,
    TuyaIpcP2pConnectionError,
    TuyaIpcP2pError,
    TuyaIpcP2pProtocolError,
)
from custom_components.tuya_ipc_p2p.tuya_ipc_p2p_sdk.aosu_auth import (
    AosuConfigurationError,
    AosuConnectionError,
    AosuLoginError,
)

CAMERA = TuyaDevice("cam-1", "Feeder", "cwwsq", "0123456789abcdef")
PLUG = TuyaDevice("plug-1", "Plug", "cz", "fedcba9876543210", online=False)


@pytest.fixture
def sdk():
    with patch("custom_components.tuya_ipc_p2p.api.TuyaIpcP2pClient") as mock_class:
        instance = mock_class.return_value
        instance.async_login = AsyncMock(return_value=None)
        instance.async_discover_cameras = AsyncMock(return_value=[CAMERA])
        instance.async_list_devices = AsyncMock(return_value=[CAMERA, PLUG])
        instance.create_camera_stream = MagicMock(return_value="a-stream")
        instance.async_close = AsyncMock(return_value=None)
        yield instance


def _client() -> TuyaIpcP2pApiClient:
    return TuyaIpcP2pApiClient(
        email="user@example.com",
        password="hunter2",
        country_code="55",
        region="us",
        session=MagicMock(),
    )


async def test_verifying_credentials_logs_in_for_real(sdk):
    await _client().async_verify_credentials()
    sdk.async_login.assert_awaited_once()


async def test_discovery_returns_the_persisted_shape(sdk):
    assert await _client().async_discover_cameras() == [
        {"device_id": "cam-1", "name": "Feeder", "local_key": "0123456789abcdef"}
    ]


async def test_camera_states_keep_only_the_configured_devices(sdk):
    states = await _client().async_camera_states(frozenset({"cam-1"}))
    assert states == {
        "cam-1": {"name": "Feeder", "online": True, "local_key": "0123456789abcdef"}
    }


async def test_camera_states_carry_the_online_flag(sdk):
    states = await _client().async_camera_states(frozenset({"cam-1", "plug-1"}))
    assert states["plug-1"]["online"] is False


async def test_chime_discovery_only_keeps_reported_chime_datapoints(sdk):
    base = TuyaDevice("base-1", "HomeBase", "sp", "local-key")
    sdk.async_list_devices.return_value = [base, PLUG]
    sdk.async_get_device_dps = AsyncMock(
        return_value={
            "dps": {
                "155": {"value": 1},
                "156": 3,
                "157": {"value": 65},
                "165": 2,
                "149": True,
            }
        }
    )

    result = await _client().async_chime_devices()

    assert result == {
        "base-1": {
            "device_id": "base-1",
            "name": "HomeBase",
            "category": "sp",
            "datapoints": {"155": 1, "156": 3, "157": 65, "165": 2},
            "linked_camera_ids": [],
        }
    }
    sdk.async_get_device_dps.assert_awaited_once_with("base-1")


@pytest.mark.parametrize(
    ("datapoint", "value"),
    [("155", 2), ("156", 0), ("157", 101), ("165", 5)],
)
async def test_chime_dp_write_rejects_undocumented_values(sdk, datapoint, value):
    sdk.async_publish_device_dps = AsyncMock()
    with pytest.raises(ValueError, match="out of range"):
        await _client().async_publish_chime_dp("base-1", datapoint, value)
    sdk.async_publish_device_dps.assert_not_awaited()


async def test_creating_a_stream_passes_the_sensitivity_through(sdk):
    assert _client().create_stream("cam-1", "key", 12) == "a-stream"
    sdk.create_camera_stream.assert_called_once_with(
        device_id="cam-1", local_key="key", motion_sensitivity=12
    )


async def test_closing_releases_the_sdk_client(sdk):
    await _client().async_close()
    sdk.async_close.assert_awaited_once()


@pytest.mark.parametrize(
    ("raised", "expected"),
    [
        (TuyaIpcP2pAuthenticationError("no"), TuyaIpcP2pApiClientAuthenticationError),
        (TuyaIpcP2pConnectionError("down"), TuyaIpcP2pApiClientCommunicationError),
        (TuyaIpcP2pProtocolError("garbage"), TuyaIpcP2pApiClientError),
        (TuyaIpcP2pError("something"), TuyaIpcP2pApiClientError),
    ],
)
async def test_sdk_errors_never_escape_the_boundary(sdk, raised, expected):
    sdk.async_login = AsyncMock(side_effect=raised)
    with pytest.raises(expected):
        await _client().async_verify_credentials()


async def test_safe_linked_gateway_code_survives_api_boundary(sdk):
    sdk.async_login = AsyncMock(
        side_effect=TuyaIpcP2pAuthenticationError(
            "Failed to complete the linked UID password login",
            gateway_code="MOCK_GATEWAY_REJECTED",
        )
    )

    with pytest.raises(TuyaIpcP2pApiClientAuthenticationError) as error:
        await _client().async_verify_credentials()

    assert "MOCK_GATEWAY_REJECTED" in str(error.value)
    assert "hunter2" not in str(error.value)


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("AOSU account or password was rejected", AOSU_LOGIN_FAILURE),
        (
            "AOSU login succeeded but returned no linked Tuya username",
            AOSU_LINKAGE_FAILURE,
        ),
    ],
)
async def test_aosu_errors_keep_the_failing_stage(sdk, message, expected):
    sdk.async_login = AsyncMock(side_effect=AosuLoginError(message))
    with pytest.raises(TuyaIpcP2pApiClientAuthenticationError, match=expected):
        await _client().async_verify_credentials()


async def test_aosu_connection_error_keeps_the_failing_stage(sdk):
    sdk.async_login = AsyncMock(side_effect=AosuConnectionError("private detail"))

    with pytest.raises(
        TuyaIpcP2pApiClientCommunicationError, match=AOSU_CONNECTION_FAILURE
    ) as error:
        await _client().async_verify_credentials()

    assert "private detail" not in str(error.value)


async def test_aosu_configuration_error_is_not_mislabeled_as_auth(sdk):
    sdk.async_login = AsyncMock(side_effect=AosuConfigurationError("invalid region"))

    with pytest.raises(TuyaIpcP2pApiClientError, match=AOSU_CONFIGURATION_FAILURE):
        await _client().async_verify_credentials()


async def test_an_unrelated_error_is_left_alone(sdk):
    sdk.async_list_devices = AsyncMock(side_effect=ValueError("not ours"))
    with pytest.raises(ValueError, match="not ours"):
        await _client().async_camera_states(frozenset())
