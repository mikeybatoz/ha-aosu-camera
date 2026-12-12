"""Keeps one camera streaming, and fans its frames out to whoever is watching."""

from __future__ import annotations

import asyncio
import contextlib
import time
from typing import TYPE_CHECKING

from .const import LOGGER
from .exceptions import TuyaIpcP2pDeviceBusyError
from .audio import (
    AudioPacketMetadata,
    AudioFrameCapture,
    AudioRecordLayoutProbe,
    AudioRtpPacket,
    AvAudioStreamParser,
    parse_audio_conversation_record,
    parse_audio_rtp_packet,
)
from .hevc_jpeg_decoder import HevcJpegDecoder
from .motion_detector import DEFAULT_SENSITIVITY, MotionDetector
from .stream_session import StreamSession

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable
    from pathlib import Path

    from .client import TuyaIpcP2pClient
    from .stream_session import ControlReplySummary

DEFAULT_RETRY_MIN_SECONDS = 3.0
DEFAULT_RETRY_MAX_SECONDS = 60.0
DEFAULT_SESSION_COOLDOWN_SECONDS = 5.0

# A busy reply on its own is ordinary. This many in a row, with nothing
# streaming in between, is the device having stopped answering offers
# altogether — a state it enters after a dozen back-to-back attempts and stays
# in until it is power cycled, for the vendor app as much as for this client.
DEFAULT_BUSY_REFUSAL_LIMIT = 10
# Once it is in that state, offering every minute is what keeps it there.
DEFAULT_REFUSED_RETRY_SECONDS = 900.0

# A session that has streamed goes quiet between frames, and this hardware's
# cadence is a couple of frames a second, so a minute of silence is a stall
# rather than a slow scene.
DEFAULT_STALL_TIMEOUT_SECONDS = 60.0

_STALL_CHECK_INTERVAL_SECONDS = 5.0
_SUBSCRIBER_QUEUE_SIZE = 2
_AUDIO_SUBSCRIBER_QUEUE_SIZE = 128
_TALK_SESSION_START_TIMEOUT_SECONDS = 90.0
_TALK_IDLE_TIMEOUT_SECONDS = 5.0


class CameraStream:
    """
    One camera's supervised session, plus the frames it produces.

    Every attempt fetches a fresh config — the session, its media key and the
    relay token are minted per fetch, and a camera does not answer an offer
    built from a stale one — runs one session, and restarts after a backoff.
    Cameras serve one client at a time, so while this is running the vendor app
    cannot connect, and vice versa.
    """

    def __init__(
        self,
        client: TuyaIpcP2pClient,
        device_id: str,
        local_key: str,
        motion_sensitivity: float = DEFAULT_SENSITIVITY,
        stall_timeout_seconds: float = DEFAULT_STALL_TIMEOUT_SECONDS,
        retry_min_seconds: float = DEFAULT_RETRY_MIN_SECONDS,
        retry_max_seconds: float = DEFAULT_RETRY_MAX_SECONDS,
        session_cooldown_seconds: float = DEFAULT_SESSION_COOLDOWN_SECONDS,
        busy_refusal_limit: int = DEFAULT_BUSY_REFUSAL_LIMIT,
        refused_retry_seconds: float = DEFAULT_REFUSED_RETRY_SECONDS,
        ffmpeg_binary: str = "ffmpeg",
    ) -> None:
        """Describe the camera to stream and how patiently to retry it."""
        self._client = client
        self._device_id = device_id
        self._local_key = local_key
        self._stall_timeout = stall_timeout_seconds
        self._retry_min = retry_min_seconds
        self._retry_max = retry_max_seconds
        self._session_cooldown = session_cooldown_seconds
        self._busy_refusal_limit = busy_refusal_limit
        self._refused_retry_seconds = refused_retry_seconds
        self._ffmpeg_binary = ffmpeg_binary
        self._busy_refusals = 0
        self._motion = MotionDetector(self._on_motion, motion_sensitivity)
        self._subscribers: set[asyncio.Queue[bytes]] = set()
        self._audio_subscribers: set[asyncio.Queue[bytes]] = set()
        self._audio_packet_subscribers: set[asyncio.Queue[AudioRtpPacket]] = set()
        self._audio_parser = AvAudioStreamParser()
        self._audio_layout_probe = AudioRecordLayoutProbe()
        self._audio_rtp_packet_count = 0
        self._audio_empty_rtp_packet_count = 0
        self._audio_payload_type_counts: dict[int, int] = {}
        self._audio_record_prefix_hex: str | None = None
        self._last_audio_packet_metadata: AudioPacketMetadata | None = None
        self._last_audio_sequence: int | None = None
        self._audio_sequence_gaps = 0
        self._audio_parser_rejected_packets = 0
        self._audio_capture: AudioFrameCapture | None = None
        self._audio_capture_task: asyncio.Task[None] | None = None
        self._last_audio_record_at = 0.0
        self._last_audio_state_notify = 0.0
        self._external_viewers = 0
        self._state_listeners: list[Callable[[], None]] = []
        self._last_frame: bytes | None = None
        self._last_frame_at = 0.0
        self._session: StreamSession | None = None
        self._session_ready = asyncio.Event()
        self._talk_viewer_release: Callable[[], None] | None = None
        self._talk_watchdog_task: asyncio.Task[None] | None = None
        self._last_talk_audio_at = 0.0
        self._talk_started_stream = False
        self.keep_connected = False
        self._decoder: HevcJpegDecoder | None = None
        self._supervisor_task: asyncio.Task[None] | None = None
        self._stall_task: asyncio.Task[None] | None = None
        self._first_frame = asyncio.Event()
        self._stop_requested = asyncio.Event()
        self._stage = "stopped"
        self._last_error_type: str | None = None

    @property
    def device_id(self) -> str:
        """The device this stream belongs to."""
        return self._device_id

    @property
    def running(self) -> bool:
        """Whether the supervisor is up, which is not the same as streaming."""
        return self._supervisor_task is not None

    @property
    def streaming(self) -> bool:
        """Whether a frame arrived recently enough to call the stream live."""
        return (
            self._last_frame_at > 0
            and time.monotonic() - self._last_frame_at < self._stall_timeout
        )

    @property
    def needs_power_cycle(self) -> bool:
        """
        Whether the device has stopped answering and only a power cycle helps.

        Nothing this client does brings it back: it answers every offer with
        its busy reply, the vendor app cannot load the picture either, and the
        state survives for as long as the hardware stays powered.
        """
        return self._busy_refusals >= self._busy_refusal_limit

    @property
    def motion_detected(self) -> bool:
        """Whether the frames currently look like something is moving."""
        return self._motion.detected

    @property
    def last_frame(self) -> bytes | None:
        """The most recent JPEG this camera produced, if any."""
        return self._last_frame

    @property
    def viewer_count(self) -> int:
        """How many consumers are currently reading the frame stream."""
        return len(self._subscribers) + self._external_viewers

    def register_viewer(self) -> Callable[[], None]:
        """Track a URL-based viewer until its HTTP response closes."""
        self._external_viewers += 1
        released = False

        def release() -> None:
            nonlocal released
            if released:
                return
            released = True
            self._external_viewers -= 1

        return release

    @property
    def local_key(self) -> str:
        """The local key the sessions are built with."""
        return self._local_key

    @local_key.setter
    def local_key(self, value: str) -> None:
        """Adopt a rotated local key; it takes effect on the next session."""
        self._local_key = value

    @property
    def stage(self) -> str:
        """Return the current stream step without exposing session material."""
        if self._session is not None:
            return self._session.stage
        return self._stage

    @property
    def last_error_type(self) -> str | None:
        """Return the last exception class, without its potentially sensitive text."""
        return self._last_error_type

    @property
    def media_record_count(self) -> int:
        """Return video messages received in the current session."""
        return self._session.media_record_count if self._session is not None else 0

    @property
    def media_decrypt_failures(self) -> int:
        """Return video messages that failed decryption in the current session."""
        return self._session.media_decrypt_failures if self._session is not None else 0

    @property
    def audio_record_count(self) -> int:
        """Return decrypted conversation-2 records in the current session."""
        return self._session.audio_record_count if self._session is not None else 0

    @property
    def audio_decrypt_failures(self) -> int:
        """Return conversation-2 messages that failed decryption in this session."""
        return self._session.audio_decrypt_failures if self._session is not None else 0

    @property
    def audio_record_bytes(self) -> int:
        """Return decrypted conversation-2 bytes in the current session."""
        return self._session.audio_record_bytes if self._session is not None else 0

    @property
    def audio_record_sizes(self) -> tuple[int, ...]:
        """Return recent audio record sizes, never the audio payload itself."""
        return self._session.audio_record_sizes if self._session is not None else ()

    @property
    def audio_rtp_packet_count(self) -> int:
        """Return complete RTP audio packets recognized after AV reassembly."""
        return self._audio_rtp_packet_count

    @property
    def audio_empty_rtp_packet_count(self) -> int:
        """Return valid RTP headers that carried no media payload."""
        return self._audio_empty_rtp_packet_count

    @property
    def audio_payload_type_counts(self) -> dict[int, int]:
        """Return RTP payload-type counts without exposing audio samples."""
        return dict(self._audio_payload_type_counts)

    @property
    def audio_record_prefix_hex(self) -> str | None:
        """Return the first observed opaque conversation-2 prefix for analysis."""
        return self._audio_record_prefix_hex

    @property
    def last_audio_packet_metadata(self) -> AudioPacketMetadata | None:
        """Return RTP timing and size metadata without retaining the audio payload."""
        return self._last_audio_packet_metadata

    @property
    def audio_sequence_gaps(self) -> int:
        """Return forward RTP sequence gaps observed on conversation 2."""
        return self._audio_sequence_gaps

    @property
    def audio_packets_recent(self) -> bool:
        """Report whether conversation-2 records arrived within the last two seconds."""
        return bool(
            self._last_audio_record_at
            and time.monotonic() - self._last_audio_record_at <= 2
        )

    @property
    def control_reply_metadata(self) -> list[ControlReplySummary]:
        """Return recent channel-0 replies with only whitelisted audio fields."""
        if self._session is None:
            return []
        return list(self._session.control_reply_summaries)

    @property
    def audio_parser_rejected_packets(self) -> int:
        """Return malformed AV records or non-RTP audio packets rejected."""
        return self._audio_parser_rejected_packets + self._audio_parser.rejected_records

    @property
    def last_audio_record_at(self) -> float:
        """Return the monotonic arrival time of the latest audio record."""
        return self._last_audio_record_at

    @property
    def control_record_count(self) -> int:
        """Return control messages received in the current session."""
        return self._session.control_record_count if self._session is not None else 0

    @property
    def media_packet_count(self) -> int:
        """Return valid RTP video packets in the current session."""
        return self._session.media_packet_count if self._session is not None else 0

    @property
    def access_unit_count(self) -> int:
        """Return complete HEVC access units in the current session."""
        return self._session.access_unit_count if self._session is not None else 0

    @property
    def rtp_sequence_gaps(self) -> int:
        """Return missing RTP sequence numbers in the current session."""
        return self._session.rtp_sequence_gaps if self._session is not None else 0

    @property
    def parser_rejected_packets(self) -> int:
        """Return malformed or unsupported RTP packets in the current session."""
        return self._session.parser_rejected_packets if self._session is not None else 0

    @property
    def conversation_segment_counts(self) -> dict[int, int]:
        """Return inbound KCP segment totals in the current session."""
        return (
            self._session.conversation_segment_counts
            if self._session is not None
            else {}
        )

    @property
    def conversation_push_counts(self) -> dict[int, int]:
        """Return inbound KCP data-segment totals in the current session."""
        return (
            self._session.conversation_push_counts if self._session is not None else {}
        )

    @property
    def invalid_segment_count(self) -> int:
        """Return relay payloads that failed KCP parsing in the current session."""
        return self._session.invalid_segment_count if self._session is not None else 0

    @property
    def conversation_message_counts(self) -> dict[int, int]:
        """Return complete KCP messages by conversation in the current session."""
        return (
            self._session.conversation_message_counts
            if self._session is not None
            else {}
        )

    @property
    def conversation_message_bytes(self) -> dict[int, int]:
        """Return complete KCP message bytes by conversation in this session."""
        return (
            self._session.conversation_message_bytes
            if self._session is not None
            else {}
        )

    def add_state_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Register a callback for streaming and motion changes, and return its remover."""
        self._state_listeners.append(listener)

        def remove() -> None:
            with contextlib.suppress(ValueError):
                self._state_listeners.remove(listener)

        return remove

    def set_motion_sensitivity(self, sensitivity: float) -> None:
        """Rebuild the detector around a new sensitivity."""
        self._motion.reset()
        self._motion = MotionDetector(self._on_motion, sensitivity)

    async def async_start(self) -> None:
        """Start supervising the camera; the first session comes up in the background."""
        if self._supervisor_task is not None:
            return
        self._decoder = HevcJpegDecoder(self._ffmpeg_binary, self._on_frame)
        await self._decoder.async_start()
        self._stop_requested.clear()
        self._stage = "starting"
        self._last_error_type = None
        self._supervisor_task = asyncio.create_task(self._async_supervise())
        self._stall_task = asyncio.create_task(self._async_watch_for_stalls())

    async def async_stop(self) -> None:
        """Stop supervising and release the camera."""
        await self.async_stop_audio_talk()
        capture = self._audio_capture
        if capture is not None:
            capture.close()
            self._audio_capture = None
        capture_task = self._audio_capture_task
        if capture_task is not None:
            capture_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await capture_task
            self._audio_capture_task = None
        if self._supervisor_task is None:
            return
        self._stop_requested.set()
        self._session_ready.set()
        for task in (self._supervisor_task, self._stall_task):
            if task is not None:
                task.cancel()
        for task in (self._supervisor_task, self._stall_task):
            if task is not None:
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        self._supervisor_task = None
        self._stall_task = None
        session = self._session
        self._session = None
        self._session_ready.clear()
        if session is not None:
            await session.async_close()
        decoder = self._decoder
        self._decoder = None
        if decoder is not None:
            await decoder.async_stop()
        self._first_frame.clear()
        self._last_frame_at = 0.0
        self._stage = "stopped"
        self._motion.reset()
        self._notify_state()

    @property
    def audio_talk_active(self) -> bool:
        """Whether microphone talkback is active on the current P2P session."""
        return bool(self._session and self._session.audio_talk_active)

    async def async_start_audio_talk(self) -> None:
        """Start talkback on the stream's existing session, starting it if needed."""
        if self._talk_viewer_release is not None:
            raise RuntimeError("Talkback is already active for this camera")
        release_viewer = self.register_viewer()
        self._talk_viewer_release = release_viewer
        was_running = self.running
        self._talk_started_stream = not was_running
        try:
            await self.async_start()
            session = await self._async_wait_for_active_session()
            await session.async_start_audio_talk()
            self._last_talk_audio_at = time.monotonic()
            self._arm_talk_watchdog()
            self._notify_state()
        except asyncio.CancelledError:
            self._talk_viewer_release = None
            self._talk_started_stream = False
            release_viewer()
            if not was_running and self.running:
                await self.async_stop()
            raise
        except Exception:
            self._talk_viewer_release = None
            self._talk_started_stream = False
            release_viewer()
            if not was_running and self.running:
                await self.async_stop()
            raise

    async def async_send_audio_talk_data(self, pcm: bytes) -> None:
        """Forward PCM to the current session and refresh its talk timeout."""
        session = self._session
        if self._talk_viewer_release is None or session is None:
            raise RuntimeError("Talkback is not active")
        await session.async_send_audio_talk_data(pcm)
        self._last_talk_audio_at = time.monotonic()
        self._arm_talk_watchdog()

    async def async_stop_audio_talk(self) -> None:
        """Stop talkback, release its viewer hold, and leave video viewers alone."""
        watchdog = self._talk_watchdog_task
        self._talk_watchdog_task = None
        if watchdog is not None and watchdog is not asyncio.current_task():
            watchdog.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watchdog
        session = self._session
        if session is not None:
            with contextlib.suppress(Exception):
                await session.async_stop_audio_talk()
        release_viewer = self._talk_viewer_release
        self._talk_viewer_release = None
        self._talk_started_stream = False
        if release_viewer is not None:
            release_viewer()
            self._notify_state()

    async def _async_wait_for_active_session(self) -> StreamSession:
        """Wait for the supervised connection to finish opening its video channel."""
        try:
            async with asyncio.timeout(_TALK_SESSION_START_TIMEOUT_SECONDS):
                while True:
                    session = self._session
                    if session is not None and session.stage == "receiving_video":
                        return session
                    if self._supervisor_task is None or self._stop_requested.is_set():
                        raise RuntimeError("The camera stream stopped before talkback")
                    self._session_ready.clear()
                    # Recheck after clearing so a just-finished connection cannot
                    # leave this waiter asleep through the next session attempt.
                    session = self._session
                    if session is not None and session.stage == "receiving_video":
                        return session
                    await self._session_ready.wait()
        except TimeoutError as exception:
            raise RuntimeError(
                "Timed out waiting for the camera's live session before talkback"
            ) from exception

    def _arm_talk_watchdog(self) -> None:
        """Release talkback if its browser disappears without sending stop."""
        task = self._talk_watchdog_task
        if task is not None:
            task.cancel()
        self._talk_watchdog_task = asyncio.create_task(self._async_talk_watchdog())

    async def _async_talk_watchdog(self) -> None:
        """Stop the microphone uplink after five seconds without audio bytes."""
        try:
            await asyncio.sleep(_TALK_IDLE_TIMEOUT_SECONDS)
            if (
                self._talk_viewer_release is not None
                and time.monotonic() - self._last_talk_audio_at
                >= _TALK_IDLE_TIMEOUT_SECONDS
            ):
                LOGGER.info("Stopping idle microphone uplink for %s", self._device_id)
                started_by_talk = self._talk_started_stream
                await self.async_stop_audio_talk()
                if (
                    started_by_talk
                    and not self.keep_connected
                    and self.viewer_count == 0
                    and self.running
                ):
                    await self.async_stop()
        except asyncio.CancelledError:
            raise
        finally:
            if self._talk_watchdog_task is asyncio.current_task():
                self._talk_watchdog_task = None

    def arm_audio_capture(
        self, output_dir: Path, duration_seconds: int = 15
    ) -> tuple[Path, Path, Path]:
        """Arm a bounded capture of the next decrypted conversation-2 records."""
        if not 1 <= duration_seconds <= 15:
            raise ValueError("Audio capture duration must be between 1 and 15 seconds")
        if self._audio_capture is not None:
            raise RuntimeError("An audio capture is already armed")
        capture = AudioFrameCapture(output_dir, self._device_id, duration_seconds)
        self._audio_capture = capture
        self._audio_capture_task = asyncio.create_task(
            self._async_finish_audio_capture(capture)
        )
        return capture.paths

    async def _async_finish_audio_capture(self, capture: AudioFrameCapture) -> None:
        """Close a capture after 15 seconds of records or 120 seconds waiting."""
        try:
            await asyncio.wait_for(
                capture.first_record.wait(), timeout=capture.ARM_TIMEOUT_SECONDS
            )
            await asyncio.sleep(capture.duration_seconds)
        except TimeoutError:
            LOGGER.warning(
                "Conversation-2 audio capture for %s expired before any records",
                self._device_id,
            )
        finally:
            capture.close()
            if self._audio_capture is capture:
                self._audio_capture = None
            if self._audio_capture_task is asyncio.current_task():
                self._audio_capture_task = None
            LOGGER.info(
                "Conversation-2 audio capture finished for %s: %s records, "
                "%s RTP payload bytes; files: %s",
                self._device_id,
                capture.record_count,
                capture.payload_bytes,
                ", ".join(str(path) for path in capture.paths),
            )

    async def async_wait_for_frame(self, timeout_seconds: float) -> bytes | None:
        """Wait for the first frame of a cold session, and return it if it arrives."""
        if self._last_frame is not None:
            return self._last_frame
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(timeout_seconds):
                await self._first_frame.wait()
        return self._last_frame

    async def async_frames(self) -> AsyncIterator[bytes]:
        """
        Yield every frame the camera produces, starting with the most recent one.

        The queue is deliberately shallow: a consumer that cannot keep up with
        the camera should skip ahead rather than fall further behind.
        """
        queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=_SUBSCRIBER_QUEUE_SIZE)
        self._subscribers.add(queue)
        try:
            if self._last_frame is not None:
                yield self._last_frame
            while True:
                yield await queue.get()
        finally:
            self._subscribers.discard(queue)

    async def async_audio_records(self) -> AsyncIterator[bytes]:
        """Yield complete decrypted conversation-2 records for diagnostics."""
        queue, release = self.subscribe_audio_records()
        try:
            while True:
                yield await queue.get()
        finally:
            release()

    def subscribe_audio_records(
        self,
    ) -> tuple[asyncio.Queue[bytes], Callable[[], None]]:
        """Subscribe to decrypted conversation-2 records for diagnostics."""
        queue: asyncio.Queue[bytes] = asyncio.Queue(
            maxsize=_AUDIO_SUBSCRIBER_QUEUE_SIZE
        )
        self._audio_subscribers.add(queue)
        released = False

        def release() -> None:
            nonlocal released
            if released:
                return
            released = True
            self._audio_subscribers.discard(queue)

        return queue, release

    def subscribe_audio_packets(
        self,
    ) -> tuple[asyncio.Queue[AudioRtpPacket], Callable[[], None]]:
        """Subscribe to parsed RTP packets from conversation 2."""
        queue: asyncio.Queue[AudioRtpPacket] = asyncio.Queue(
            maxsize=_AUDIO_SUBSCRIBER_QUEUE_SIZE
        )
        self._audio_packet_subscribers.add(queue)
        released = False

        def release() -> None:
            nonlocal released
            if released:
                return
            released = True
            self._audio_packet_subscribers.discard(queue)

        return queue, release

    async def _async_supervise(self) -> None:
        """Run one session after another, backing off between failures."""
        backoff = self._retry_min
        while not self._stop_requested.is_set():
            started_at = time.monotonic()
            streamed: bool = False
            self._last_error_type = None
            try:
                streamed = await self._async_run_one_session()
            except asyncio.CancelledError:
                raise
            except Exception as exception:
                self._last_error_type = type(exception).__name__
                self._stage = "retry_wait"
                LOGGER.warning(
                    "Failed to stream %s after %.0fs: %s",
                    self._device_id,
                    time.monotonic() - started_at,
                    exception,
                )
                if isinstance(exception, TuyaIpcP2pDeviceBusyError):
                    self._note_busy_refusal()
                else:
                    self._clear_busy_refusals()
            if streamed:
                backoff = self._retry_min
                self._clear_busy_refusals()
            if not self._stop_requested.is_set():
                self._stage = "retry_wait"
            # The device needs a moment to release the session it just closed;
            # reconnecting too fast earns a busy reply on the next offer.
            wait = backoff + self._session_cooldown
            if self.needs_power_cycle:
                wait = self._refused_retry_seconds
            LOGGER.debug("Reconnecting %s in %.0fs", self._device_id, wait)
            await self._async_wait_before_retry(wait)
            backoff = min(backoff * 2, self._retry_max)

    def _note_busy_refusal(self) -> None:
        """Count one busy reply, and report a run of them as the state it is."""
        self._busy_refusals += 1
        if self._busy_refusals != self._busy_refusal_limit:
            return
        LOGGER.warning(
            "Camera %s has answered %s offers in a row as busy; it has stopped "
            "answering and needs to be power cycled",
            self._device_id,
            self._busy_refusals,
        )
        self._notify_state()

    def _clear_busy_refusals(self) -> None:
        """Forget the run of busy replies; the device is answering again."""
        was_stuck = self.needs_power_cycle
        self._busy_refusals = 0
        if was_stuck:
            self._notify_state()

    async def _async_wait_before_retry(self, seconds: float) -> None:
        """Back off, but come back the moment the caller asks the stream to stop."""
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(seconds):
                await self._stop_requested.wait()

    async def _async_run_one_session(self) -> bool:
        """Fetch a fresh config, run one session, and report whether it streamed."""
        self._audio_parser.reset()
        self._audio_parser.rejected_records = 0
        self._audio_layout_probe.reset()
        self._audio_rtp_packet_count = 0
        self._audio_empty_rtp_packet_count = 0
        self._audio_payload_type_counts.clear()
        self._audio_record_prefix_hex = None
        self._last_audio_packet_metadata = None
        self._last_audio_sequence = None
        self._audio_sequence_gaps = 0
        self._audio_parser_rejected_packets = 0
        self._last_audio_record_at = 0.0
        self._last_audio_state_notify = 0.0
        self._stage = "fetching_stream_config"
        config = await self._client.async_stream_config(
            self._device_id, self._local_key
        )
        self._stage = "fetching_mqtt_identity"
        identity = await self._client.async_mqtt_identity()
        self._stage = "fetching_uid"
        uid = await self._client.async_uid()
        self._stage = "starting_session"
        session = StreamSession(
            config,
            identity,
            uid,
            self._on_access_unit,
            on_wake_dp=(
                self._client.async_publish_wireless_wake_dp
                if self._client.aosu_linked
                else None
            ),
            on_audio_record=self._on_audio_record,
        )
        self._session = session
        try:
            await session.async_start()
            self._session_ready.set()
            self._notify_state()
            reason = await session.async_wait_closed()
            LOGGER.debug(
                "Session for %s ended after %s frames: %s",
                self._device_id,
                session.frame_count,
                reason,
            )
            return session.frame_count > 0
        finally:
            if session.audio_talk_active:
                with contextlib.suppress(Exception):
                    await session.async_stop_audio_talk()
            self._session_ready.clear()
            # Wake a talk-start waiter after either a failed or ended attempt.
            self._session_ready.set()
            self._session = None
            self._stage = "session_ended"
            self._last_frame_at = 0.0
            self._first_frame.clear()
            self._motion.reset()
            self._notify_state()
            await session.async_close()

    async def _async_watch_for_stalls(self) -> None:
        """
        Tear a stalled session down.

        A stalled stream keeps the relay connection alive, so nothing errors on
        its own: the frame cadence is the only thing that says the device
        stopped sending.
        """
        try:
            while not self._stop_requested.is_set():
                await asyncio.sleep(_STALL_CHECK_INTERVAL_SECONDS)
                self._motion.poll()
                session = self._session
                if session is None or self._last_frame_at == 0.0:
                    continue
                if time.monotonic() - self._last_frame_at < self._stall_timeout:
                    continue
                LOGGER.info(
                    "No frame from %s for %.0fs, restarting the session",
                    self._device_id,
                    self._stall_timeout,
                )
                await session.async_close()
        except asyncio.CancelledError:
            raise
        except Exception as exception:
            LOGGER.debug("Stall watcher for %s stopped: %s", self._device_id, exception)

    def _on_frame(self, frame: bytes) -> None:
        """Publish one frame to every consumer and feed the motion detector."""
        was_streaming = self.streaming
        self._last_frame = frame
        self._last_frame_at = time.monotonic()
        self._motion.sample(len(frame))
        for queue in self._subscribers:
            if queue.full():
                with contextlib.suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
            with contextlib.suppress(asyncio.QueueFull):
                queue.put_nowait(frame)
        if not self._first_frame.is_set():
            self._first_frame.set()
        if not was_streaming:
            self._notify_state()

    def _on_access_unit(self, access_unit: bytes) -> None:
        """Send one reassembled HEVC access unit to the shared decoder."""
        decoder = self._decoder
        if decoder is not None:
            decoder.submit(access_unit)

    def _on_audio_record(self, record: bytes) -> None:
        """Track decrypted audio bytes and publish only complete parsed RTP."""
        self._last_audio_record_at = time.monotonic()
        layout = self._audio_layout_probe.observe(record)
        if layout is not None:
            LOGGER.info(
                "Conversation-2 framing sample for %s (metadata only): %s",
                self._device_id,
                layout,
            )
        for record_queue in self._audio_subscribers:
            if record_queue.full():
                with contextlib.suppress(asyncio.QueueEmpty):
                    record_queue.get_nowait()
            with contextlib.suppress(asyncio.QueueFull):
                record_queue.put_nowait(record)

        # Captures show decrypted conv-2 records as a 32-byte prefix, a
        # little-endian RTP length, then exactly one RTP packet. Prefer this
        # observed wrapper; retain the SDK AV-stream parser for other layouts.
        packet = parse_audio_conversation_record(record)
        packets = [packet] if packet is not None else []
        if packet is not None and self._audio_record_prefix_hex is None:
            self._audio_record_prefix_hex = packet.record_prefix.hex()
        packet_bytes_list = self._audio_parser.feed(record) if packet is None else []
        for packet_bytes in packet_bytes_list:
            packet = parse_audio_rtp_packet(packet_bytes)
            if packet is None:
                self._audio_parser_rejected_packets += 1
                continue
            packets.append(packet)

        capture = self._audio_capture
        if capture is not None:
            capture.write(record, packets)

        for packet in packets:
            if self._last_audio_sequence is not None:
                sequence_delta = (packet.sequence - self._last_audio_sequence) & 0xFFFF
                if 1 < sequence_delta < 0x8000:
                    self._audio_sequence_gaps += sequence_delta - 1
                if 0 < sequence_delta < 0x8000:
                    self._last_audio_sequence = packet.sequence
            else:
                self._last_audio_sequence = packet.sequence
            self._last_audio_packet_metadata = {
                "payload_type": packet.payload_type,
                "sequence": packet.sequence,
                "timestamp": packet.timestamp,
                "ssrc": packet.ssrc,
                "marker": packet.marker,
                "payload_bytes": len(packet.payload),
            }
            self._audio_rtp_packet_count += 1
            payload_type_count = (
                self._audio_payload_type_counts.get(packet.payload_type, 0) + 1
            )
            self._audio_payload_type_counts[packet.payload_type] = payload_type_count
            if payload_type_count == 1:
                LOGGER.info(
                    "Received RTP audio payload type %d (%d payload bytes)",
                    packet.payload_type,
                    len(packet.payload),
                )
            if not packet.payload:
                self._audio_empty_rtp_packet_count += 1
                continue
            for packet_queue in self._audio_packet_subscribers:
                if packet_queue.full():
                    with contextlib.suppress(asyncio.QueueEmpty):
                        packet_queue.get_nowait()
                with contextlib.suppress(asyncio.QueueFull):
                    packet_queue.put_nowait(packet)
        if self._last_audio_record_at - self._last_audio_state_notify >= 1.0:
            self._last_audio_state_notify = self._last_audio_record_at
            self._notify_state()

    def _on_motion(self, detected: bool) -> None:
        """Publish a motion change."""
        LOGGER.debug(
            "Motion %s on %s", "detected" if detected else "cleared", self._device_id
        )
        self._notify_state()

    def _notify_state(self) -> None:
        """Tell every listener that something they display has changed."""
        for listener in list(self._state_listeners):
            try:
                listener()
            except Exception as exception:
                LOGGER.debug("A stream state listener failed: %s", exception)

    async def async_close(self) -> None:
        """Stop the stream and drop every subscriber."""
        await self.async_stop()
        self._subscribers.clear()
        self._audio_subscribers.clear()
        self._state_listeners.clear()
