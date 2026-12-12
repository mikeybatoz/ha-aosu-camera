"""Shared constants and the test double that stands in for an SDK stream."""

from __future__ import annotations

import asyncio
from base64 import b64decode

DEVICE_ID = "eb32bf0cd7c898317cxwf9"
LOCAL_KEY = "0123456789abcdef"

# A real 64x48 JPEG, so the tests that run the encoder feed it something it
# can actually decode rather than a placeholder that would make ffmpeg exit.
JPEG = b64decode(
    "/9j/4AAQSkZJRgABAgAAAQABAAD//gAQTGF2YzYyLjI4LjEwMgD/2wBDAAgoKC8oLzc3Nzc3"
    "N0E8QUNDQ0FBQUFDQ0NISEhVVVVISEhDQ0hIUFBVVVxfXFdXVVdfX2RkZHh4c3OMjJGsrM//"
    "xABKAAEAAAAAAAAAAAAAAAAAAAAAAQEAAAAAAAAAAAAAAAAAAAAAEAEAAAAAAAAAAAAAAAAA"
    "AAAAEQEAAAAAAAAAAAAAAAAAAAAA/8AAEQgAMABAAwEiAAIRAAMRAP/aAAwDAQACEQMRAD8A"
    "AAAAAAAAAAAAAAAAAAAAAAAA/9k="
)

ENTRY_DATA = {
    "account": "user@example.com",
    "password": "hunter2",
    "country_code": "1",
    "region": "us",
    "login_with_uid": True,
    "cameras": [{"device_id": DEVICE_ID, "name": "Feeder", "local_key": LOCAL_KEY}],
}

CAMERA_STATES = {
    DEVICE_ID: {"name": "Feeder", "online": True, "local_key": LOCAL_KEY},
}


class FakeCameraStream:
    """Stands in for the SDK's supervised stream, driven by the tests."""

    def __init__(self, device_id: str, local_key: str, motion_sensitivity: float):
        self.device_id = device_id
        self.local_key = local_key
        self.motion_sensitivity = motion_sensitivity
        self.running = False
        self.streaming = False
        self.motion_detected = False
        self.needs_power_cycle = False
        self.last_frame: bytes | None = None
        self.stage = "stopped"
        self.last_error_type: str | None = None
        self.media_record_count = 0
        self.media_decrypt_failures = 0
        self.audio_record_count = 0
        self.audio_decrypt_failures = 0
        self.audio_record_bytes = 0
        self.audio_record_sizes: tuple[int, ...] = ()
        self.last_audio_record_at = 0.0
        self.audio_rtp_packet_count = 0
        self.audio_empty_rtp_packet_count = 0
        self.audio_payload_type_counts: dict[int, int] = {}
        self.audio_record_prefix_hex: str | None = None
        self.last_audio_packet_metadata: dict[str, int | bool] | None = None
        self.audio_sequence_gaps = 0
        self.audio_packets_recent = False
        self.control_reply_metadata: list[dict[str, int | str]] = []
        self.audio_parser_rejected_packets = 0
        self.access_unit_count = 0
        self.rtp_sequence_gaps = 0
        self.parser_rejected_packets = 0
        self.control_record_count = 0
        self.media_packet_count = 0
        self.conversation_segment_counts: dict[int, int] = {}
        self.conversation_push_counts: dict[int, int] = {}
        self.conversation_message_counts: dict[int, int] = {}
        self.conversation_message_bytes: dict[int, int] = {}
        self.invalid_segment_count = 0
        self.viewer_count = 0
        self.start_calls = 0
        self.stop_calls = 0
        self.frames: list[bytes] = []
        self._listeners: list = []
        self._audio_subscribers: set[asyncio.Queue] = set()

    def add_state_listener(self, listener):
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    def subscribe_audio_packets(self):
        """Return an audio queue and unregister callback like the real stream."""
        queue = asyncio.Queue()
        self._audio_subscribers.add(queue)

        def release() -> None:
            self._audio_subscribers.discard(queue)

        return queue, release

    def notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    def deliver(self, frame: bytes = JPEG) -> None:
        self.last_frame = frame
        self.streaming = True
        self.notify()

    def register_viewer(self):
        """Track an HTTP viewer for the stream server tests."""
        self.viewer_count += 1
        released = False

        def release() -> None:
            nonlocal released
            if released:
                return
            released = True
            self.viewer_count -= 1

        return release

    async def async_start(self) -> None:
        self.running = True
        self.stage = "starting"
        self.start_calls += 1

    async def async_stop(self) -> None:
        self.running = False
        self.streaming = False
        self.stage = "stopped"
        self.stop_calls += 1

    async def async_close(self) -> None:
        await self.async_stop()

    async def async_wait_for_frame(self, timeout_seconds: float) -> bytes | None:
        del timeout_seconds
        return self.last_frame

    async def async_frames(self):
        for frame in self.frames:
            self.viewer_count = 1
            yield frame
        self.viewer_count = 0
        await asyncio.sleep(0)
