"""A loopback server that hands this camera to ffmpeg-based consumers as H.264."""

from __future__ import annotations

import asyncio
import contextlib
import secrets
import socket
from dataclasses import dataclass
from typing import TYPE_CHECKING

from aiohttp import web

from .const import LOGGER
from .tuya_ipc_p2p_sdk.audio import (
    AudioRtpPacket,
    aac_rtp_payload_to_adts,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from homeassistant.core import HomeAssistant

    from .tuya_ipc_p2p_sdk import CameraStream

# The camera sends a couple of frames a second and a JPEG sequence carries no
# timestamps, so an encoder times the frames off its own assumed rate and
# stream time advances several times faster than the clock. Feeding the latest
# frame at a fixed cadence — repeating it whenever the camera goes quiet —
# gives the encoder presentation times that match the times frames really have.
OUTPUT_FRAME_RATE = 10
_FRAME_INTERVAL_SECONDS = 1 / OUTPUT_FRAME_RATE

# Keyframes every two seconds, so a consumer that joins mid-stream starts
# decoding quickly and Home Assistant can cut HLS segments.
_KEYFRAME_INTERVAL_SECONDS = 2

# How long a consumer waits for the first frame of a cold session before the
# server gives up on it.
_WARMUP_SECONDS = 45

_READ_CHUNK_BYTES = 65536
_SHUTDOWN_GRACE_SECONDS = 2
_MAX_UDP_PAYLOAD_BYTES = 65507
_AUDIO_UDP_FIFO_SIZE = 512
_AUDIO_SAMPLE_RATES = {8000, 16000, 32000, 44100, 48000}
_AUDIO_SAMPLE_RATES.update({7350, 11025, 12000, 22050, 24000, 64000, 88200, 96000})
_AUDIO_CHANNEL_COUNTS = {1, 2}


_AUDIO_DEMUXERS = {
    "pcm_s16le": "s16le",
    "pcm_mulaw": "mulaw",
    "pcm_alaw": "alaw",
    "aac": "aac",
}
_STATIC_RTP_AUDIO_ASSIGNMENTS = {
    0: ("pcm_mulaw", 8000, 1),
    8: ("pcm_alaw", 8000, 1),
    10: ("pcm_s16le", 44100, 2),
    11: ("pcm_s16le", 44100, 1),
}


class AudioConfigurationError(ValueError):
    """Raised when the selected experimental audio input cannot be configured."""


@dataclass(frozen=True, slots=True)
class AudioInputConfig:
    """Raw sample assumptions used only when the experimental audio path is on."""

    codec: str
    sample_rate: int
    channels: int

    def __post_init__(self) -> None:
        """Reject settings that cannot be represented by the options UI."""
        if self.codec not in _AUDIO_DEMUXERS:
            raise AudioConfigurationError
        if self.sample_rate not in _AUDIO_SAMPLE_RATES:
            raise AudioConfigurationError
        if self.channels not in _AUDIO_CHANNEL_COUNTS:
            raise AudioConfigurationError


@dataclass(slots=True)
class _AudioSender:
    """The loopback UDP sender and feeder task for one FFmpeg consumer."""

    socket: socket.socket
    task: asyncio.Task[None]


def encoder_arguments(
    audio_input: AudioInputConfig | None = None,
    audio_port: int | None = None,
) -> list[str]:
    """
    Return arguments that turn JPEG frames and optional raw audio into MPEG-TS.

    The current decoder hands this pipeline a sequence of JPEG frames. Every
    consumer that matters — Home Assistant's own HLS pipeline and HomeKit
    bridges — needs H.264: handing them MJPEG produces a playlist no browser
    decodes and an accessory with nothing to show. This conversion is only
    usable for a camera if its stream decoder actually produces JPEG frames.
    Quality per bit is traded for speed because this runs alongside everything
    else on the host.
    """
    arguments = [
        "-hide_banner",
        "-nostats",
        "-loglevel",
        "error",
        "-f",
        "mjpeg",
        "-framerate",
        str(OUTPUT_FRAME_RATE),
        "-i",
        "pipe:0",
    ]
    if audio_input is None:
        arguments.append("-an")
    else:
        # Experimental: recognized AV/RTP framing or the strict raw-record
        # candidate is removed before the selected codec payload reaches FFmpeg.
        demuxer = _AUDIO_DEMUXERS.get(audio_input.codec)
        if demuxer is None:
            raise AudioConfigurationError
        if audio_port is None:
            raise AudioConfigurationError
        arguments.extend(
            [
                "-thread_queue_size",
                "64",
                "-f",
                demuxer,
                "-ar",
                str(audio_input.sample_rate),
                "-ac",
                str(audio_input.channels),
                "-i",
                f"udp://127.0.0.1:{audio_port}?fifo_size={_AUDIO_UDP_FIFO_SIZE}&overrun_nonfatal=1",
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
            ]
        )
    arguments.extend(
        [
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-tune",
            "zerolatency",
            "-profile:v",
            "baseline",
            "-pix_fmt",
            "yuv420p",
            # The camera writes a JFIF density of 640x480 in "aspect ratio" units,
            # which decodes as a pixel aspect ratio of 4:3 — so a 640x480 frame
            # claims to be displayed at 16:9 and every player stretches it. The
            # pixels are square; the header is wrong. Declaring that here is what
            # keeps the picture 4:3, and snapshots never showed the fault because
            # an <img> ignores the field entirely.
            "-vf",
            "setsar=1",
            "-bf",
            "0",
            "-g",
            str(OUTPUT_FRAME_RATE * _KEYFRAME_INTERVAL_SECONDS),
        ]
    )
    if audio_input is not None:
        arguments.extend(
            [
                "-c:a",
                "aac",
                "-b:a",
                "64k",
                "-ar",
                str(audio_input.sample_rate),
            ]
        )
    arguments.extend(["-f", "mpegts", "pipe:1"])
    return arguments


class TuyaIpcP2pStreamServer:
    """
    Serves each camera as H.264 over MPEG-TS on the loopback interface.

    Home Assistant's own consumers reach a camera through the entity, but
    anything built on ffmpeg — the ``stream`` integration, the HomeKit
    bridges — is a separate process that can only be handed a URL. This is
    that URL, and it transcodes because those consumers do not accept MJPEG.

    One encoder runs per connected consumer rather than one shared by all:
    at this camera's resolution and frame rate an encoder costs very little,
    and a consumer that joins late gets its own clean start instead of the
    middle of somebody else's stream.

    It listens on the loopback interface only, and each camera sits behind a
    path token minted per config entry, so the stream is not readable by
    anything that cannot already read this integration's memory.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        streams: dict[str, CameraStream],
        ffmpeg_binary: str,
        audio_input: AudioInputConfig | None = None,
    ) -> None:
        """Describe the streams to serve; no port is bound until one is asked for."""
        self._hass = hass
        self._streams = streams
        self._ffmpeg_binary = ffmpeg_binary
        self._audio_input = audio_input
        self._token = secrets.token_urlsafe(16)
        self._runner: web.AppRunner | None = None
        self._port: int | None = None
        self._lock = asyncio.Lock()

    async def async_url(self, device_id: str) -> str | None:
        """
        Return the URL one camera is served on, binding the port on first use.

        Nothing listens until an ffmpeg consumer actually asks for a source,
        so an installation whose cameras are only ever viewed through Home
        Assistant never opens a port at all.
        """
        if device_id not in self._streams:
            return None
        async with self._lock:
            if self._runner is None:
                await self._async_start()
        if self._port is None:
            return None
        return f"http://127.0.0.1:{self._port}/{self._token}/{device_id}"

    async def _async_start(self) -> None:
        """Bind an ephemeral loopback port and start serving."""
        application = web.Application()
        application.router.add_get("/{token}/{device_id}", self._async_serve)
        runner = web.AppRunner(application)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        self._runner = runner
        self._port = _bound_port(site)
        LOGGER.debug("Serving H.264 for ffmpeg consumers on 127.0.0.1:%s", self._port)

    async def async_stop(self) -> None:
        """Stop serving and release the port, if one was ever bound."""
        async with self._lock:
            runner = self._runner
            self._runner = None
            self._port = None
        if runner is not None:
            await runner.cleanup()

    # Keep the request-scoped process and viewer lifecycle together so cleanup
    # always runs for each early return, disconnect, and cancellation path.
    async def _async_serve(  # noqa: PLR0912, PLR0915
        self, request: web.Request
    ) -> web.StreamResponse:
        """Encode one camera for as long as the consumer keeps reading."""
        if request.match_info["token"] != self._token:
            raise web.HTTPNotFound
        stream = self._streams.get(request.match_info["device_id"])
        if stream is None:
            raise web.HTTPNotFound

        release_viewer = stream.register_viewer()
        audio_queue: asyncio.Queue[AudioRtpPacket] | None = None
        release_audio: Callable[[], None] | None = None
        if self._audio_input is not None:
            audio_queue, release_audio = stream.subscribe_audio_packets()
        audio_sender: _AudioSender | None = None
        stderr_reader: asyncio.Task[None] | None = None
        process: asyncio.subprocess.Process | None = None
        try:
            if not stream.running:
                await stream.async_start()
            if await stream.async_wait_for_frame(_WARMUP_SECONDS) is None:
                raise web.HTTPServiceUnavailable

            audio_port = (
                _available_udp_port() if self._audio_input is not None else None
            )
            process = await asyncio.create_subprocess_exec(
                self._ffmpeg_binary,
                *encoder_arguments(self._audio_input, audio_port),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=(
                    asyncio.subprocess.PIPE
                    if self._audio_input is not None
                    else asyncio.subprocess.DEVNULL
                ),
            )
            if self._audio_input is not None:
                if audio_queue is None or audio_port is None:
                    raise RuntimeError
                audio_sender = await _async_start_audio_sender(
                    audio_queue, self._audio_input, audio_port
                )
                LOGGER.info(
                    "Muxing conversation-2 audio into live video as %s, "
                    "%s Hz, %s channel(s)",
                    self._audio_input.codec,
                    self._audio_input.sample_rate,
                    self._audio_input.channels,
                )
                stderr_reader = asyncio.create_task(
                    _async_log_ffmpeg_stderr(process)
                )
            response = web.StreamResponse(
                headers={"Content-Type": "video/mp2t", "Cache-Control": "no-cache"}
            )
            feeder: asyncio.Task[None] | None = None
            try:
                await response.prepare(request)
                feeder = asyncio.create_task(_async_feed_encoder(process, stream))
                await _async_forward_encoder(process, response)
            finally:
                if feeder is not None:
                    feeder.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await feeder
                await _async_terminate(process)
            return response
        finally:
            await _async_stop_audio_sender(audio_sender)
            if process is not None and process.returncode is None:
                await _async_terminate(process)
            if stderr_reader is not None:
                stderr_reader.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await stderr_reader
            if release_audio is not None:
                release_audio()
            release_viewer()


async def _async_feed_encoder(
    process: asyncio.subprocess.Process, stream: CameraStream
) -> None:
    """Write the latest frame to the encoder at a steady cadence."""
    stdin = process.stdin
    if stdin is None:
        return
    with contextlib.suppress(
        BrokenPipeError, ConnectionResetError, asyncio.IncompleteReadError
    ):
        while True:
            frame = stream.last_frame
            if frame is not None:
                stdin.write(frame)
                await stdin.drain()
            await asyncio.sleep(_FRAME_INTERVAL_SECONDS)


async def _async_feed_audio(
    audio_socket: socket.socket,
    audio_queue: asyncio.Queue[AudioRtpPacket],
    audio_input: AudioInputConfig,
    destination: tuple[str, int],
) -> None:
    """Forward parsed RTP audio payloads in the selected FFmpeg input format."""
    loop = asyncio.get_running_loop()
    samples_per_chunk = max(1, audio_input.sample_rate // 50)
    bytes_per_sample = 2 if audio_input.codec == "pcm_s16le" else 1
    bytes_per_sample_frame = bytes_per_sample * audio_input.channels
    silence = b""
    if audio_input.codec != "aac":
        silence_byte = {
            "pcm_s16le": 0x00,
            "pcm_mulaw": 0xFF,
            "pcm_alaw": 0xD5,
        }[audio_input.codec]
        silence = (
            bytes([silence_byte])
            * samples_per_chunk
            * audio_input.channels
            * bytes_per_sample
        )
    invalid_alignment_count = 0
    forwarded_count = 0
    while True:
        payload: bytes | None
        packet: AudioRtpPacket | None = None
        try:
            packet = await asyncio.wait_for(audio_queue.get(), timeout=0.02)
        except TimeoutError:
            # Keep FFmpeg's audio input clock moving during quiet periods so
            # its MPEG-TS mux does not stall video while waiting for audio.
            if audio_input.codec == "aac":
                continue
            payload = silence
        else:
            payload = _audio_payload_for_ffmpeg(packet, audio_input)
            if payload is None:
                continue
        # UDP datagrams cannot exceed this limit. Reject oversized audio before
        # it reaches FFmpeg.
        if len(payload) > _MAX_UDP_PAYLOAD_BYTES:
            LOGGER.debug(
                "Skipping oversized conversation-2 audio packet (%s bytes)",
                len(payload),
            )
            continue
        if not payload or (
            audio_input.codec != "aac" and len(payload) % bytes_per_sample_frame
        ):
            invalid_alignment_count += 1
            if invalid_alignment_count == 1 or invalid_alignment_count % 100 == 0:
                LOGGER.warning(
                    "Skipping misaligned parsed conversation-2 audio payload: "
                    "frame=%s bytes=%s skipped=%s",
                    bytes_per_sample_frame,
                    len(payload),
                    invalid_alignment_count,
                )
            continue
        if packet is not None and forwarded_count == 0:
            LOGGER.info(
                "Forwarding conversation-2 RTP payload type %s (%s bytes) "
                "to the live-video audio input",
                packet.payload_type,
                len(payload),
            )
        forwarded_count += 1
        with contextlib.suppress(OSError):
            await loop.sock_sendto(audio_socket, payload, destination)


def _audio_packet_matches_config(
    packet: AudioRtpPacket, audio_input: AudioInputConfig
) -> bool:
    """Keep known static RTP assignments from being decoded as another codec."""
    assignment = _STATIC_RTP_AUDIO_ASSIGNMENTS.get(packet.payload_type)
    return assignment is None or assignment == (
        audio_input.codec,
        audio_input.sample_rate,
        audio_input.channels,
    )


def _audio_payload_for_ffmpeg(
    packet: AudioRtpPacket, audio_input: AudioInputConfig
) -> bytes | None:
    """Convert one parsed payload into the selected FFmpeg demuxer's format."""
    if not _audio_packet_matches_config(packet, audio_input):
        return None
    payload = packet.payload
    # RTP payload types 10 and 11 are 16-bit big-endian L16. FFmpeg's s16le
    # demuxer needs each sample swapped.
    if audio_input.codec == "pcm_s16le" and packet.payload_type in (10, 11):
        if len(payload) % 2:
            return None
        return b"".join(
            payload[offset : offset + 2][::-1] for offset in range(0, len(payload), 2)
        )
    if audio_input.codec == "aac":
        return aac_rtp_payload_to_adts(
            payload, audio_input.sample_rate, audio_input.channels
        )
    return payload


async def _async_start_audio_sender(
    audio_queue: asyncio.Queue[AudioRtpPacket] | None,
    audio_input: AudioInputConfig | None,
    audio_port: int | None,
) -> _AudioSender | None:
    """Start one UDP sender if this FFmpeg consumer has audio enabled."""
    if audio_queue is None or audio_input is None or audio_port is None:
        return None
    audio_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    # The socket API exposes its boolean argument as positional-only.
    audio_socket.setblocking(False)  # noqa: FBT003
    task = asyncio.create_task(
        _async_feed_audio(
            audio_socket,
            audio_queue,
            audio_input,
            ("127.0.0.1", audio_port),
        )
    )
    return _AudioSender(audio_socket, task)


async def _async_stop_audio_sender(audio_sender: _AudioSender | None) -> None:
    """Cancel an audio feeder and close its socket if it was started."""
    if audio_sender is None:
        return
    audio_sender.task.cancel()
    try:
        with contextlib.suppress(asyncio.CancelledError):
            await audio_sender.task
    finally:
        audio_sender.socket.close()


async def _async_log_ffmpeg_stderr(process: asyncio.subprocess.Process) -> None:
    """Keep FFmpeg diagnostics available while reporting codec test failures."""
    stderr = process.stderr
    if stderr is None:
        return
    while line := await stderr.readline():
        message = line.decode(errors="replace").strip()
        if message:
            LOGGER.warning("FFmpeg camera stream: %s", message)


async def _async_forward_encoder(
    process: asyncio.subprocess.Process, response: web.StreamResponse
) -> None:
    """Copy the encoder's output to the consumer until either side goes away."""
    stdout = process.stdout
    if stdout is None:
        return
    with contextlib.suppress(
        TimeoutError, ConnectionResetError, ConnectionError, BrokenPipeError
    ):
        while chunk := await stdout.read(_READ_CHUNK_BYTES):
            await response.write(chunk)


async def _async_terminate(process: asyncio.subprocess.Process) -> None:
    """Stop one encoder, killing it if it does not go quietly."""
    if process.returncode is not None:
        return
    with contextlib.suppress(ProcessLookupError):
        process.terminate()
    try:
        async with asyncio.timeout(_SHUTDOWN_GRACE_SECONDS):
            await process.wait()
    except TimeoutError:
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        await process.wait()


def _bound_port(site: web.TCPSite) -> int | None:
    """Read back the ephemeral port aiohttp actually bound."""
    name = site.name
    _, _, port = name.rpartition(":")
    return int(port) if port.isdigit() else None


def _available_udp_port() -> int:
    """Return a currently free loopback UDP port for FFmpeg to bind."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])
