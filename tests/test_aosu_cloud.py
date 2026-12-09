from __future__ import annotations

import re
from unittest.mock import AsyncMock, Mock

import pytest

from custom_components.tuya_ipc_p2p.tuya_ipc_p2p_sdk.aosu_auth import (
    AosuCredentials,
    AosuLogin,
)
from custom_components.tuya_ipc_p2p.tuya_ipc_p2p_sdk.aosu_cloud import (
    AosuApiAuthenticationError,
    AosuCloudClient,
    async_aosu_playback_info,
)


class _RequestContext:
    def __init__(self, response: Mock) -> None:
        self.response = response

    async def __aenter__(self) -> Mock:
        return self.response

    async def __aexit__(self, *_args: object) -> None:
        return None


def _session(payloads: list[dict[str, object]]) -> Mock:
    responses = []
    for payload in payloads:
        response = Mock(status=200)
        response.json = AsyncMock(return_value=payload)
        responses.append(_RequestContext(response))
    session = Mock()
    session.post.side_effect = responses
    return session


def _account() -> AosuLogin:
    return AosuLogin("linked-account", "1", "aosu-uid", "aosu-sid")


async def test_play_info_request_matches_apk_fields_and_hides_secrets() -> None:
    session = _session(
        [
            {
                "errno": 0,
                "result": {
                    "appid": "agora-app-id",
                    "tokenRtm": "private-rtm-token",
                    "expireTimeRtm": 2000000000,
                    "serverTime": 1900000000,
                    "channelList": [
                        {
                            "sn": "doorbell-serial",
                            "channel": "private-channel",
                            "token": "private-rtc-token",
                            "devChannelIdRtm": "device-rtm-id",
                            "devEncKey": "private-device-key",
                            "devEncKdfSalt": "private-device-salt",
                        }
                    ],
                },
            }
        ]
    )
    client = AosuCloudClient("us", session, rtm_id="Android:test:123", rtc_id=456)

    info = await client.async_get_playback_info(_account(), ["doorbell-serial"])

    assert info.app_id == "agora-app-id"
    assert info.rtc_id == 456
    assert info.rtm_id == "Android:test:123"
    assert info.expires_at == 2000000000
    assert len(info.channels) == 1
    assert info.channels[0].serial_number == "doorbell-serial"
    assert info.channels[0].channel == "private-channel"
    assert info.channels[0].token == "private-rtc-token"
    assert info.channels[0].encryption_key == "private-device-key"
    assert "private-rtc-token" not in repr(info)
    assert "private-device-key" not in repr(info)
    assert "Android:test:123" not in repr(info)

    call = session.post.call_args
    assert call.args[0] == "https://api-us.aosulife.com/v1/sts/getPlayInfo"
    assert call.kwargs["data"] == [
        ("type", "agora"),
        ("rtmId", "Android:test:123"),
        ("rtcId", "456"),
        ("sn[]", "doorbell-serial"),
        ("refresh", "true"),
    ]


async def test_default_rtm_identity_matches_observed_apk_shape(monkeypatch) -> None:
    session = _session(
        [
            {
                "errno": 0,
                "result": {
                    "appid": "agora-app-id",
                    "channelList": [
                        {
                            "sn": "camera-serial",
                            "channel": "private-channel",
                            "token": "private-rtc-token",
                        }
                    ],
                },
            }
        ]
    )
    monkeypatch.setattr(
        "custom_components.tuya_ipc_p2p.tuya_ipc_p2p_sdk.aosu_cloud.time.time",
        lambda: 1_900_000_000,
    )
    client = AosuCloudClient("us", session, rtc_id=456)

    await client.async_get_playback_info(_account(), ["camera-serial"])

    submitted_rtm_id = session.post.call_args.kwargs["data"][1][1]
    assert re.fullmatch(r"Android:[0-9a-f]{32}:1900000000000", submitted_rtm_id)


async def test_observed_aosu_flow_stops_at_aosu_playback_credentials() -> None:
    session = _session(
        [
            {
                "success": True,
                "result": {
                    "user": {
                        "uid": "aosu-user-id",
                        "sid": "aosu-session-id",
                    }
                },
            },
            {
                "errno": 0,
                "result": {
                    "appid": "agora-app-id",
                    "channelList": [
                        {
                            "sn": "camera-serial",
                            "channel": "private-channel",
                            "token": "private-rtc-token",
                        }
                    ],
                },
            },
        ]
    )

    account, playback = await async_aosu_playback_info(
        AosuCredentials("user@example.com", "fake-password", "1", "us"),
        "camera-serial",
        session,
    )

    assert account.uid == "aosu-user-id"
    assert account.sid == "aosu-session-id"
    assert playback.app_id == "agora-app-id"
    assert playback.channels[0].serial_number == "camera-serial"
    assert session.post.call_count == 2
    assert session.post.call_args_list[0].args[0].endswith("/v1/user/login")
    assert session.post.call_args_list[1].args[0].endswith("/v1/sts/getPlayInfo")
    assert "fake-password" not in repr(session.post.call_args_list)


async def test_aosu_api_rejects_a_failed_authenticated_session() -> None:
    session = _session([{"success": False, "errno": 401}])
    client = AosuCloudClient("us", session)

    with pytest.raises(AosuApiAuthenticationError, match="AOSU rejected"):
        await client.async_get_playback_info(_account(), ["camera-serial"])


async def test_aosu_api_requires_login_uid_and_sid() -> None:
    session = Mock()
    client = AosuCloudClient("us", session)

    with pytest.raises(AosuApiAuthenticationError, match="AOSU rejected"):
        await client.async_get_playback_info(
            AosuLogin("linked-account", "1"), ["camera-serial"]
        )

    session.post.assert_not_called()
