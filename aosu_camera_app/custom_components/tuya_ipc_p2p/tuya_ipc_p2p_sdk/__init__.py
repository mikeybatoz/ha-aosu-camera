"""
Public surface of the SDK.

Everything a consumer is meant to import is re-exported here, so the module
layout stays free to change without breaking the integration that depends on
it.
"""

from __future__ import annotations

from .camera_stream import (
    DEFAULT_BUSY_REFUSAL_LIMIT,
    DEFAULT_REFUSED_RETRY_SECONDS,
    DEFAULT_RETRY_MAX_SECONDS,
    DEFAULT_RETRY_MIN_SECONDS,
    DEFAULT_SESSION_COOLDOWN_SECONDS,
    DEFAULT_STALL_TIMEOUT_SECONDS,
    CameraStream,
)
from .client import TuyaIpcP2pClient
from .aosu_cloud import (
    AosuApiAuthenticationError,
    AosuApiConfigurationError,
    AosuApiConnectionError,
    AosuApiResponseError,
    AosuChannelCredential,
    AosuCloudClient,
    AosuPlaybackInfo,
    async_aosu_playback_info,
)
from .aosu_auth import AosuClientIdentity, AosuCredentials
from .const import (
    AOSU_CONFIGURATION_FAILURE,
    AOSU_CONNECTION_FAILURE,
    AOSU_LINKAGE_FAILURE,
    AOSU_LOGIN_FAILURE,
    DEFAULT_REGION,
    LINKED_UID_PASSWORD_LOGIN_FAILURE,
    LINKED_UID_TOKEN_LOGIN_FAILURE,
    REGIONS,
)
from .exceptions import (
    TuyaIpcP2pAuthenticationError,
    TuyaIpcP2pConnectionError,
    TuyaIpcP2pDeviceBusyError,
    TuyaIpcP2pError,
    TuyaIpcP2pGatewayError,
    TuyaIpcP2pProtocolError,
    TuyaIpcP2pSessionError,
)
from .models import AccountSession, MqttIdentity, StreamConfig, TuyaDevice
from .motion_detector import (
    DEFAULT_MOTION_HOLD_SECONDS,
    DEFAULT_SENSITIVITY,
    MotionDetector,
)

__all__ = [
    "AosuCredentials",
    "AosuClientIdentity",
    "AosuApiAuthenticationError",
    "AosuApiConfigurationError",
    "AosuApiConnectionError",
    "AosuApiResponseError",
    "AosuChannelCredential",
    "AosuCloudClient",
    "AosuPlaybackInfo",
    "async_aosu_playback_info",
    "AOSU_CONNECTION_FAILURE",
    "AOSU_CONFIGURATION_FAILURE",
    "AOSU_LINKAGE_FAILURE",
    "AOSU_LOGIN_FAILURE",
    "DEFAULT_BUSY_REFUSAL_LIMIT",
    "DEFAULT_MOTION_HOLD_SECONDS",
    "DEFAULT_REFUSED_RETRY_SECONDS",
    "DEFAULT_REGION",
    "DEFAULT_RETRY_MAX_SECONDS",
    "DEFAULT_RETRY_MIN_SECONDS",
    "DEFAULT_SENSITIVITY",
    "DEFAULT_SESSION_COOLDOWN_SECONDS",
    "DEFAULT_STALL_TIMEOUT_SECONDS",
    "LINKED_UID_PASSWORD_LOGIN_FAILURE",
    "LINKED_UID_TOKEN_LOGIN_FAILURE",
    "REGIONS",
    "AccountSession",
    "CameraStream",
    "MotionDetector",
    "MqttIdentity",
    "StreamConfig",
    "TuyaDevice",
    "TuyaIpcP2pAuthenticationError",
    "TuyaIpcP2pClient",
    "TuyaIpcP2pConnectionError",
    "TuyaIpcP2pDeviceBusyError",
    "TuyaIpcP2pError",
    "TuyaIpcP2pGatewayError",
    "TuyaIpcP2pProtocolError",
    "TuyaIpcP2pSessionError",
]
