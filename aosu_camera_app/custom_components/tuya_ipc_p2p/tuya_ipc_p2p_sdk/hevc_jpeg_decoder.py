"""Decode Annex-B HEVC access units to JPEGs with Home Assistant's ffmpeg."""

from __future__ import annotations

import asyncio
import contextlib
import time
from typing import TYPE_CHECKING

from .const import LOGGER

if TYPE_CHECKING:
    from collections.abc import Callable

# Absorb short decoder/event-loop bursts while keeping queued video under a
# second at the camera's observed ~16 fps cadence.
_INPUT_QUEUE_SIZE = 12
_FFMPEG_THREADS = 4
_READ_CHUNK_BYTES = 65536
_MAX_JPEG_BYTES = 16 << 20
_RESTART_DELAY_SECONDS = 1.0
_SHUTDOWN_GRACE_SECONDS = 2.0
_MAX_STDERR_LINES_PER_PROCESS = 12
_RATE_LOG_INTERVAL_SECONDS = 5.0


def decoder_arguments() -> list[str]:
    """Return ffmpeg arguments for HEVC elementary stream to JPEG image pipe."""
    return [
        "-hide_banner",
        "-nostats",
        "-loglevel",
        "error",
        "-f",
        "hevc",
        # Keep HEVC decode and JPEG conversion parallel on the four-core Pi
        # rather than increasing the input queue and making live video stale.
        "-threads:v",
        str(_FFMPEG_THREADS),
        "-thread_type",
        "frame",
        "-i",
        "pipe:0",
        "-an",
        "-vf",
        "setsar=1",
        "-c:v",
        "mjpeg",
        "-threads:v",
        str(_FFMPEG_THREADS),
        "-q:v",
        "5",
        "-fps_mode",
        "passthrough",
        "-f",
        "image2pipe",
        "pipe:1",
    ]


class HevcJpegDecoder:
    """Own one bounded HEVC-to-JPEG worker for a camera stream."""

    def __init__(self, ffmpeg_binary: str, on_frame: Callable[[bytes], None]) -> None:
        """Bind this decoder to the FFmpeg executable and JPEG frame callback."""
        self._ffmpeg_binary = ffmpeg_binary
        self._on_frame = on_frame
        self._queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=_INPUT_QUEUE_SIZE)
        self._task: asyncio.Task[None] | None = None
        self._process: asyncio.subprocess.Process | None = None
        self._stopping = asyncio.Event()
        self._submitted_access_units = 0
        self._decoded_frames = 0
        self._dropped_access_units = 0
        self._interval_submitted = 0
        self._interval_decoded = 0
        self._interval_dropped = 0
        self._last_rate_log_at = time.monotonic()

    async def async_start(self) -> None:
        """Start the decoder worker if it is not already running."""
        if self._task is not None:
            return
        self._stopping.clear()
        self._task = asyncio.create_task(self._async_run())

    def submit(self, access_unit: bytes) -> None:
        """Queue an access unit without blocking the relay receive callback."""
        if self._task is None or self._stopping.is_set() or not access_unit:
            return
        if self._queue.full():
            with contextlib.suppress(asyncio.QueueEmpty):
                self._queue.get_nowait()
                self._dropped_access_units += 1
                self._interval_dropped += 1
        with contextlib.suppress(asyncio.QueueFull):
            self._queue.put_nowait(access_unit)
            self._submitted_access_units += 1
            self._interval_submitted += 1
            if (
                self._submitted_access_units in (1, 100)
                or self._submitted_access_units % 500 == 0
            ):
                LOGGER.debug(
                    "HEVC decoder received access unit %s (%s bytes)",
                    self._submitted_access_units,
                    len(access_unit),
                )
        self._log_pipeline_rate_if_due()

    def _log_pipeline_rate_if_due(self) -> None:
        """Log bounded input/output/drop counters every five seconds."""
        now = time.monotonic()
        elapsed = now - self._last_rate_log_at
        if elapsed < _RATE_LOG_INTERVAL_SECONDS:
            return
        LOGGER.warning(
            "HEVC pipeline (%s s): submitted=%s decoded=%s queue=%s/%s "
            "dropped=%s total_submitted=%s total_decoded=%s total_dropped=%s",
            round(elapsed, 1),
            self._interval_submitted,
            self._interval_decoded,
            self._queue.qsize(),
            _INPUT_QUEUE_SIZE,
            self._interval_dropped,
            self._submitted_access_units,
            self._decoded_frames,
            self._dropped_access_units,
        )
        self._interval_submitted = 0
        self._interval_decoded = 0
        self._interval_dropped = 0
        self._last_rate_log_at = now

    async def async_stop(self) -> None:
        """Stop the process and discard queued access units."""
        task = self._task
        if task is None:
            return
        self._stopping.set()
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        self._task = None
        while not self._queue.empty():
            with contextlib.suppress(asyncio.QueueEmpty):
                self._queue.get_nowait()

    async def _async_run(self) -> None:
        """Run ffmpeg and restart it if the decoder exits unexpectedly."""
        while not self._stopping.is_set():
            process: asyncio.subprocess.Process | None = None
            reader: asyncio.Task[None] | None = None
            stderr_reader: asyncio.Task[None] | None = None
            try:
                process = await asyncio.create_subprocess_exec(
                    self._ffmpeg_binary,
                    *decoder_arguments(),
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                self._process = process
                LOGGER.debug("Started HEVC-to-JPEG decoder process")
                if process.stdout is not None:
                    reader = asyncio.create_task(self._async_read_jpegs(process.stdout))
                if process.stderr is not None:
                    stderr_reader = asyncio.create_task(
                        self._async_read_stderr(process.stderr)
                    )
                await self._async_feed(process)
                if process.returncode is not None:
                    LOGGER.warning(
                        "HEVC decoder process exited with status %s",
                        process.returncode,
                    )
            except asyncio.CancelledError:
                raise
            except (OSError, BrokenPipeError, ConnectionError) as exception:
                LOGGER.warning(
                    "HEVC decoder stopped (%s); it will retry",
                    type(exception).__name__,
                )
            finally:
                self._process = None
                if process is not None:
                    await self._async_terminate(process)
                if reader is not None:
                    reader.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await reader
                if stderr_reader is not None:
                    stderr_reader.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await stderr_reader
            if not self._stopping.is_set():
                await asyncio.sleep(_RESTART_DELAY_SECONDS)

    async def _async_feed(self, process: asyncio.subprocess.Process) -> None:
        """Write queued HEVC access units until stopped or ffmpeg exits."""
        stdin = process.stdin
        if stdin is None:
            raise OSError
        while not self._stopping.is_set() and process.returncode is None:
            try:
                access_unit = await asyncio.wait_for(self._queue.get(), timeout=0.5)
            except TimeoutError:
                continue
            stdin.write(access_unit)
            await stdin.drain()

    async def _async_read_jpegs(self, stdout: asyncio.StreamReader) -> None:
        """Parse concatenated JPEG images from ffmpeg's image2pipe output."""
        buffer = bytearray()
        while chunk := await stdout.read(_READ_CHUNK_BYTES):
            buffer.extend(chunk)
            while True:
                start = buffer.find(b"\xff\xd8")
                if start < 0:
                    if len(buffer) > 1:
                        del buffer[:-1]
                    break
                if start:
                    del buffer[:start]
                end = buffer.find(b"\xff\xd9", 2)
                if end < 0:
                    if len(buffer) > _MAX_JPEG_BYTES:
                        buffer.clear()
                        LOGGER.debug("Discarded an oversized JPEG decoder output")
                    break
                frame = bytes(buffer[: end + 2])
                del buffer[: end + 2]
                self._decoded_frames += 1
                self._interval_decoded += 1
                if self._decoded_frames == 1:
                    LOGGER.info(
                        "HEVC decoder produced its first JPEG frame (%s bytes)",
                        len(frame),
                    )
                elif self._decoded_frames % 500 == 0:
                    LOGGER.debug(
                        "HEVC decoder produced %s JPEG frames", self._decoded_frames
                    )
                self._on_frame(frame)

    async def _async_read_stderr(self, stderr: asyncio.StreamReader) -> None:
        """Surface a bounded number of FFmpeg errors to the Home Assistant log."""
        logged = 0
        while line := await stderr.readline():
            message = line.decode(errors="replace").strip()
            if not message:
                continue
            if logged < _MAX_STDERR_LINES_PER_PROCESS:
                LOGGER.warning("HEVC decoder: %s", message[:500])
                logged += 1
            elif logged == _MAX_STDERR_LINES_PER_PROCESS:
                LOGGER.warning("HEVC decoder: further FFmpeg diagnostics suppressed")
                logged += 1

    async def _async_terminate(self, process: asyncio.subprocess.Process) -> None:
        """Close ffmpeg gracefully, then kill it if it does not exit."""
        if process.returncode is not None:
            return
        if process.stdin is not None:
            process.stdin.close()
        with contextlib.suppress(ProcessLookupError):
            process.terminate()
        try:
            async with asyncio.timeout(_SHUTDOWN_GRACE_SECONDS):
                await process.wait()
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.wait()
