"""Typed shape of the account persisted on the config entry."""

from __future__ import annotations

from typing import TYPE_CHECKING, NotRequired, TypedDict

if TYPE_CHECKING:
    from .camera_config import TuyaIpcP2pCameraConfig


class TuyaIpcP2pConfigData(TypedDict):
    """
    Shape of the account persisted on the config entry.

    The selected camera list is persisted rather than rediscovered on every
    setup: discovery probes the IPC config API once per device on the account,
    which is too heavy to run on a restart. Re-running the flow's reconfigure
    step refreshes it.
    """

    account: str
    password: str
    country_code: str
    region: str
    login_with_uid: bool
    cameras: list[TuyaIpcP2pCameraConfig]
    client_identity: NotRequired[dict[str, object]]
