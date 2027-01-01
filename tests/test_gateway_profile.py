import pytest

from custom_components.tuya_ipc_p2p.tuya_ipc_p2p_sdk.gateway.profile import (
    GatewayProfileError,
    load_aosu_gateway_profile,
)


def test_missing_aosu_profile_is_reported_as_a_profile_error(tmp_path):
    missing_profile = tmp_path / ".aosu_tuya_profile.json"

    with pytest.raises(GatewayProfileError, match="unavailable or invalid"):
        load_aosu_gateway_profile(missing_profile)
