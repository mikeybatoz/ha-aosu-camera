from __future__ import annotations

from custom_components.tuya_ipc_p2p import _aosu_serial_for_camera


def test_single_camera_can_use_serial_from_options():
    config = {"cameras": [{"device_id": "tuya-device"}]}
    camera = config["cameras"][0]

    assert (
        _aosu_serial_for_camera(config, camera, 1, "AOSU-SERIAL-1")
        == "AOSU-SERIAL-1"
    )


def test_options_serial_is_not_guessed_for_multiple_cameras():
    config = {
        "cameras": [
            {"device_id": "tuya-one"},
            {"device_id": "tuya-two"},
        ]
    }

    assert _aosu_serial_for_camera(config, config["cameras"][0], 2, "V8P1AL") is None
