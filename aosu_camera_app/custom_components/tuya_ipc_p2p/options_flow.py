"""Options flow for tuya_ipc_p2p."""

from __future__ import annotations

from typing import TYPE_CHECKING

import voluptuous as vol
from homeassistant.config_entries import ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_SCAN_INTERVAL
from homeassistant.helpers import selector

from .const import (
    CONF_AOSU_SERIAL,
    CONF_AUDIO_CHANNELS,
    CONF_AUDIO_CODEC,
    CONF_AUDIO_SAMPLE_RATE,
    CONF_FRIGATE_CAMERA_ID,
    CONF_FRIGATE_DEVICE_ID,
    CONF_FRIGATE_PASSWORD,
    CONF_FRIGATE_URL,
    CONF_FRIGATE_USERNAME,
    CONF_KEEP_CONNECTED,
    CONF_MOTION_SENSITIVITY,
    DEFAULT_AUDIO_CHANNELS,
    DEFAULT_AUDIO_CODEC,
    DEFAULT_AUDIO_SAMPLE_RATE,
    DEFAULT_KEEP_CONNECTED,
    DEFAULT_SCAN_INTERVAL_SECONDS,
    MIN_SCAN_INTERVAL_SECONDS,
)

if TYPE_CHECKING:
    from .data import TuyaIpcP2pOptionsData

DEFAULT_MOTION_SENSITIVITY = 6.0
MIN_MOTION_SENSITIVITY = 1.0
MAX_MOTION_SENSITIVITY = 60.0


class TuyaIpcP2pOptionsFlow(OptionsFlow):
    """Options flow for Tuya IPC P2P."""

    async def async_step_init(
        self,
        user_input: TuyaIpcP2pOptionsData | None = None,
    ) -> ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=dict(user_input))

        options = self.config_entry.options
        cameras = self.config_entry.data.get("cameras", [])
        linked_aosu = bool(self.config_entry.data.get("login_with_uid"))
        camera_options = [
            selector.SelectOptionDict(
                label=str(camera.get("name", camera.get("device_id", "Camera"))),
                value=str(camera.get("device_id", "")),
            )
            for camera in cameras
            if isinstance(camera, dict) and camera.get("device_id")
        ]
        camera_schema: dict[vol.Marker, object] = {}
        if camera_options:
            camera_schema[
                vol.Optional(
                    CONF_FRIGATE_DEVICE_ID,
                    default=options.get(CONF_FRIGATE_DEVICE_ID, ""),
                )
            ] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        selector.SelectOptionDict(label="Disabled", value=""),
                        *camera_options,
                    ],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_KEEP_CONNECTED,
                        default=options.get(
                            CONF_KEEP_CONNECTED, DEFAULT_KEEP_CONNECTED
                        ),
                    ): selector.BooleanSelector(),
                    vol.Optional(
                        CONF_MOTION_SENSITIVITY,
                        default=options.get(
                            CONF_MOTION_SENSITIVITY, DEFAULT_MOTION_SENSITIVITY
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=MIN_MOTION_SENSITIVITY,
                            max=MAX_MOTION_SENSITIVITY,
                            step=0.5,
                            mode=selector.NumberSelectorMode.BOX,
                        ),
                    ),
                    vol.Optional(
                        CONF_SCAN_INTERVAL,
                        default=options.get(
                            CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_SECONDS
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=MIN_SCAN_INTERVAL_SECONDS,
                            step=10,
                            unit_of_measurement="s",
                            mode=selector.NumberSelectorMode.BOX,
                        ),
                    ),
                    vol.Optional(
                        CONF_AUDIO_CODEC,
                        default=options.get(CONF_AUDIO_CODEC, DEFAULT_AUDIO_CODEC),
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[
                                selector.SelectOptionDict(
                                    label="Disabled (video only)", value="disabled"
                                ),
                                selector.SelectOptionDict(
                                    label="PCM 16 kHz mono (AOSU callback reference)",
                                    value="pcm_s16le",
                                ),
                                selector.SelectOptionDict(
                                    label="Interpret RTP payload as G.711 μ-law",
                                    value="pcm_mulaw",
                                ),
                                selector.SelectOptionDict(
                                    label="Interpret RTP payload as G.711 A-law",
                                    value="pcm_alaw",
                                ),
                                selector.SelectOptionDict(
                                    label="AAC (Thing SDK framing)", value="aac"
                                ),
                            ],
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        ),
                    ),
                    vol.Optional(
                        CONF_AUDIO_SAMPLE_RATE,
                        default=str(
                            options.get(
                                CONF_AUDIO_SAMPLE_RATE, DEFAULT_AUDIO_SAMPLE_RATE
                            )
                        ),
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[
                                selector.SelectOptionDict(
                                    label=f"{rate} Hz", value=str(rate)
                                )
                                for rate in (
                                    7350,
                                    8000,
                                    11025,
                                    12000,
                                    16000,
                                    22050,
                                    24000,
                                    32000,
                                    44100,
                                    48000,
                                    64000,
                                    88200,
                                    96000,
                                )
                            ],
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        ),
                    ),
                    vol.Optional(
                        CONF_AUDIO_CHANNELS,
                        default=str(
                            options.get(CONF_AUDIO_CHANNELS, DEFAULT_AUDIO_CHANNELS)
                        ),
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[
                                selector.SelectOptionDict(label="Mono", value="1"),
                                selector.SelectOptionDict(label="Stereo", value="2"),
                            ],
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        ),
                    ),
                    **(
                        {
                            vol.Optional(
                                CONF_AOSU_SERIAL,
                                default=options.get(CONF_AOSU_SERIAL, ""),
                            ): selector.TextSelector()
                        }
                        if linked_aosu and len(cameras) == 1
                        else {}
                    ),
                    vol.Optional(
                        CONF_FRIGATE_URL,
                        default=options.get(CONF_FRIGATE_URL, ""),
                    ): selector.TextSelector(),
                    vol.Optional(
                        CONF_FRIGATE_CAMERA_ID,
                        default=options.get(CONF_FRIGATE_CAMERA_ID, ""),
                    ): selector.TextSelector(),
                    vol.Optional(
                        CONF_FRIGATE_USERNAME,
                        default=options.get(CONF_FRIGATE_USERNAME, ""),
                    ): selector.TextSelector(),
                    vol.Optional(
                        CONF_FRIGATE_PASSWORD,
                        default=options.get(CONF_FRIGATE_PASSWORD, ""),
                    ): selector.TextSelector(
                        selector.TextSelectorConfig(
                            type=selector.TextSelectorType.PASSWORD
                        )
                    ),
                    **camera_schema,
                },
            ),
        )
