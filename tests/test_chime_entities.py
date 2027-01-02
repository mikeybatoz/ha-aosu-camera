from __future__ import annotations

from unittest.mock import AsyncMock

from tests.doubles import DEVICE_ID


async def test_chime_entities_appear_only_for_reported_dps(
    hass, mock_api_client, config_entry, enable_custom_integrations
):
    mock_api_client.async_chime_devices = AsyncMock(
        return_value={
            DEVICE_ID: {
                "device_id": DEVICE_ID,
                "name": "HomeBase",
                "category": "sp",
                "datapoints": {"155": 1, "156": 2, "157": 60, "165": 0},
            }
        }
    )

    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    chime_states = [
        state
        for state in hass.states.async_all()
        if state.attributes.get("chime_control")
    ]
    assert {state.attributes["tuya_dp"] for state in chime_states} == {
        155,
        156,
        157,
        165,
    }
    volume = next(state for state in chime_states if state.attributes["tuya_dp"] == 157)
    assert volume.state == "60.0"
