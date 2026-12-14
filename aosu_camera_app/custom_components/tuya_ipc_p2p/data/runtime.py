"""Runtime data stored on entry.runtime_data."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from homeassistant.loader import Integration

    from ..aosu_event_monitor import AosuCloudEventMonitor
    from ..api import TuyaIpcP2pApiClient
    from ..chime import ChimeDataUpdateCoordinator
    from ..coordinator import TuyaIpcP2pDataUpdateCoordinator
    from ..frigate_faces import FrigateFaceManager
    from ..stream_server import TuyaIpcP2pStreamServer
    from ..tuya_ipc_p2p_sdk import CameraStream


@dataclass
class TuyaIpcP2pData:
    """
    Data stored on entry.runtime_data for Tuya IPC P2P.

    ``streams`` holds one supervised stream per configured camera, keyed by
    device id. They live here rather than on the entities because the camera
    and the motion sensor of one device read the same stream, and the stream
    server serves all of them on one loopback port.
    """

    client: TuyaIpcP2pApiClient
    coordinator: TuyaIpcP2pDataUpdateCoordinator
    integration: Integration
    stream_server: TuyaIpcP2pStreamServer
    streams: dict[str, CameraStream] = field(default_factory=dict)
    event_monitors: dict[str, AosuCloudEventMonitor] = field(default_factory=dict)
    frigate_face_managers: dict[str, FrigateFaceManager] = field(default_factory=dict)
    chime_coordinator: ChimeDataUpdateCoordinator | None = None
