"""Constants for tuya_ipc_p2p."""

from __future__ import annotations

from logging import Logger, getLogger

LOGGER: Logger = getLogger(__package__)

DOMAIN = "tuya_ipc_p2p"
ATTRIBUTION = "Data provided by the Tuya cloud"
MANUFACTURER = "Tuya"
MODEL = "IPC camera (native P2P)"

CONF_KEEP_CONNECTED = "keep_connected"
CONF_MOTION_SENSITIVITY = "motion_sensitivity"

DEFAULT_SCAN_INTERVAL_SECONDS = 300
MIN_SCAN_INTERVAL_SECONDS = 60

# Do not wake a battery camera at Home Assistant startup. The session starts
# when a viewer asks for its live stream; users can opt into Keep Connected.
DEFAULT_KEEP_CONNECTED = False

# How long an on-demand session stays up after the last viewer leaves, so a
# snapshot or a quick reconnect does not pay for a whole new session.
IDLE_SHUTDOWN_SECONDS = 60

MJPEG_BOUNDARY = "tuyaipcp2pframe"
