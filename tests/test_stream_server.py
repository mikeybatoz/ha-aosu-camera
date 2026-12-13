from __future__ import annotations

import asyncio
import contextlib
import os
import socket
from pathlib import Path

import aiohttp
import pytest

from custom_components.tuya_ipc_p2p.stream_server import (
    OUTPUT_FRAME_RATE,
    AudioConfigurationError,
    AudioInputConfig,
    _async_feed_audio,
    _audio_packet_matches_config,
    _audio_payload_for_ffmpeg,
    encoder_arguments,
)
from custom_components.tuya_ipc_p2p.tuya_ipc_p2p_sdk.audio import (
    AudioRtpPacket,
)
from tests.doubles import DEVICE_ID, JPEG

NON_BLOCKING = False


async def _read_encoded(
    url: str, wanted_bytes: int, deadline_seconds: float = 30.0
) -> bytes:
    """Read from the loopback server until the encoder has produced enough output."""
    collected = bytearray()
    async with aiohttp.ClientSession() as session, session.get(url) as response:
        assert response.status == 200
        assert response.headers["Content-Type"] == "video/mp2t"
        async with asyncio.timeout(deadline_seconds):
            while len(collected) < wanted_bytes:
                chunk = await response.content.read(4096)
                if not chunk:
                    break
                collected += chunk
    return bytes(collected)


async def test_the_server_publishes_a_url_per_camera(
    hass, setup_integration, stream_server, socket_enabled
):
    url = await stream_server.async_url(DEVICE_ID)
    assert url is not None
    assert url.startswith("http://127.0.0.1:")
    assert DEVICE_ID in url


async def test_an_unknown_camera_has_no_url(hass, setup_integration, stream_server):
    assert await stream_server.async_url("not-a-camera") is None


async def test_the_encoded_stream_reaches_the_consumer(
    hass, setup_integration, stream_server, socket_enabled, camera_stream
):
    camera_stream.deliver(JPEG)
    body = await _read_encoded(await stream_server.async_url(DEVICE_ID), 1880)
    assert body[0] == 0x47, "MPEG-TS packets start with the sync byte"


async def test_the_encoder_is_reaped_when_the_consumer_leaves(
    hass, setup_integration, stream_server, socket_enabled, camera_stream, fake_encoder
):
    camera_stream.deliver(JPEG)
    await _read_encoded(await stream_server.async_url(DEVICE_ID), 1880)

    pid_file = Path(str(fake_encoder) + ".pid")
    pid = int(pid_file.read_text())
    async with asyncio.timeout(10):
        while _is_alive(pid):
            await asyncio.sleep(0.1)


def _is_alive(pid: int) -> bool:
    """Whether a process is still around, reaped children included."""
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    return Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z"


def test_the_encoder_produces_h264_over_mpeg_ts_at_a_fixed_rate():
    arguments = encoder_arguments()
    assert arguments[arguments.index("-c:v") + 1] == "libx264"
    assert arguments[arguments.index("-f", arguments.index("-c:v")) + 1] == "mpegts"
    assert arguments[arguments.index("-framerate") + 1] == str(OUTPUT_FRAME_RATE)
    # A JPEG sequence carries no timestamps, so the declared input rate is
    # what keeps stream time running at the speed of the clock.
    assert arguments[arguments.index("-f") + 1] == "mjpeg"
    assert arguments[arguments.index("-i") + 1] == "pipe:0"
    # The camera declares a 4:3 pixel aspect ratio in its JPEG headers, which
    # would have every player stretch a 640x480 frame to 16:9.
    assert arguments[arguments.index("-vf") + 1] == "setsar=1"


@pytest.mark.parametrize(
    ("codec", "demuxer"),
    [
        ("pcm_s16le", "s16le"),
        ("pcm_mulaw", "mulaw"),
        ("pcm_alaw", "alaw"),
        ("aac", "aac"),
    ],
)
def test_audio_input_is_mapped_and_muxed_as_aac(codec, demuxer):
    audio_input = AudioInputConfig(codec, 16000, 1)
    arguments = encoder_arguments(audio_input, 12345)
    udp_input = arguments.index(
        "udp://127.0.0.1:12345?fifo_size=512&overrun_nonfatal=1"
    )
    second_input = arguments.index("-i", arguments.index("-i") + 1)

    assert arguments[second_input - 6 : second_input] == [
        "-f",
        demuxer,
        "-ar",
        "16000",
        "-ac",
        "1",
    ]
    assert arguments[udp_input - 1] == "-i"
    map_values = [
        arguments[index + 1]
        for index, argument in enumerate(arguments[:-1])
        if argument == "-map"
    ]
    assert map_values == ["0:v:0", "1:a:0"]
    assert arguments[arguments.index("-c:a") + 1] == "aac"
    assert arguments[-3:] == ["-f", "mpegts", "pipe:1"]


def test_disabled_audio_does_not_add_a_second_input():
    arguments = encoder_arguments()

    assert "-an" in arguments
    assert "-thread_queue_size" not in arguments
    assert not any(argument.startswith("udp://") for argument in arguments)


@pytest.mark.parametrize(
    ("sample_rate", "channels"),
    [(12345, 1), (16000, 3)],
)
def test_audio_input_rejects_unsupported_assumptions(sample_rate, channels):
    with pytest.raises(AudioConfigurationError):
        AudioInputConfig("pcm_s16le", sample_rate, channels)


@pytest.mark.parametrize(
    ("payload_type", "codec", "sample_rate", "channels", "matches"),
    [
        (0, "pcm_mulaw", 8000, 1, True),
        (0, "pcm_s16le", 16000, 1, False),
        (8, "pcm_alaw", 8000, 1, True),
        (8, "pcm_mulaw", 8000, 1, False),
        (10, "pcm_s16le", 44100, 2, True),
        (11, "pcm_s16le", 44100, 1, True),
        (96, "aac", 16000, 1, True),
    ],
)
def test_static_rtp_types_must_match_selected_format(
    payload_type, codec, sample_rate, channels, matches
):
    packet = AudioRtpPacket(payload_type, 1, 1, 1, marker=False, payload=b"audio")

    assert (
        _audio_packet_matches_config(
            packet, AudioInputConfig(codec, sample_rate, channels)
        )
        is matches
    )


@pytest.mark.parametrize("codec", ["pcm_s16le", "pcm_mulaw", "pcm_alaw"])
def test_dynamic_rtp_payload_type_uses_selected_audio_codec(codec):
    packet = AudioRtpPacket(99, 42, 100, 7, marker=False, payload=bytes(320))
    audio_input = AudioInputConfig(codec, 16000, 1)

    assert _audio_packet_matches_config(packet, audio_input)
    assert _audio_payload_for_ffmpeg(packet, audio_input) == packet.payload


async def test_parsed_audio_payloads_are_sent_as_udp_datagrams(socket_enabled):
    loop = asyncio.get_running_loop()
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    receiver.setblocking(NON_BLOCKING)
    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sender.setblocking(NON_BLOCKING)
    payload = b"audio-sample-payload"
    queue: asyncio.Queue[AudioRtpPacket] = asyncio.Queue()
    queue.put_nowait(AudioRtpPacket(96, 7, 700, 1234, marker=False, payload=payload))
    feeder = asyncio.create_task(
        _async_feed_audio(
            sender,
            queue,
            AudioInputConfig("pcm_s16le", 16000, 1),
            ("127.0.0.1", receiver.getsockname()[1]),
        )
    )
    try:
        data, _address = await asyncio.wait_for(
            loop.sock_recvfrom(receiver, 65507), timeout=1
        )
        assert data == payload
    finally:
        feeder.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await feeder
        sender.close()
        receiver.close()


async def test_aac_audio_gets_adts_framing_before_ffmpeg(socket_enabled):
    loop = asyncio.get_running_loop()
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    receiver.setblocking(NON_BLOCKING)
    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sender.setblocking(NON_BLOCKING)
    access_unit = b"\x11\x22\x33"
    queue: asyncio.Queue[AudioRtpPacket] = asyncio.Queue()
    queue.put_nowait(
        AudioRtpPacket(
            96,
            7,
            700,
            1234,
            marker=False,
            payload=b"\x00\x00\x00\x00" + access_unit,
        )
    )
    feeder = asyncio.create_task(
        _async_feed_audio(
            sender,
            queue,
            AudioInputConfig("aac", 16000, 1),
            ("127.0.0.1", receiver.getsockname()[1]),
        )
    )
    try:
        data, _address = await asyncio.wait_for(
            loop.sock_recvfrom(receiver, 65507), timeout=1
        )
        assert data == b"\xff\xf1\x60\x40\x01\x5f\xfc" + access_unit
    finally:
        feeder.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await feeder
        sender.close()
        receiver.close()


async def test_raw_pcm_input_drops_records_not_aligned_to_sample_frames(
    socket_enabled,
):
    loop = asyncio.get_running_loop()
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    receiver.setblocking(NON_BLOCKING)
    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sender.setblocking(NON_BLOCKING)
    queue: asyncio.Queue[AudioRtpPacket] = asyncio.Queue()
    queue.put_nowait(AudioRtpPacket(96, 1, 100, 7, marker=False, payload=b"\x01"))
    queue.put_nowait(AudioRtpPacket(96, 2, 200, 7, marker=False, payload=b"\x02\x00"))
    feeder = asyncio.create_task(
        _async_feed_audio(
            sender,
            queue,
            AudioInputConfig("pcm_s16le", 16000, 1),
            ("127.0.0.1", receiver.getsockname()[1]),
        )
    )
    try:
        data, _address = await asyncio.wait_for(
            loop.sock_recvfrom(receiver, 65507), timeout=1
        )
        assert data == b"\x02\x00"
    finally:
        feeder.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await feeder
        sender.close()
        receiver.close()


async def test_a_wrong_token_is_not_served(
    hass, setup_integration, stream_server, socket_enabled
):
    url = await stream_server.async_url(DEVICE_ID)
    wrong = url.rsplit("/", 2)[0] + f"/not-the-token/{DEVICE_ID}"
    async with aiohttp.ClientSession() as session, session.get(wrong) as response:
        assert response.status == 404


async def test_an_unknown_path_is_not_served(
    hass, setup_integration, stream_server, socket_enabled
):
    url = await stream_server.async_url(DEVICE_ID)
    unknown = url.rsplit("/", 1)[0] + "/not-a-camera"
    async with aiohttp.ClientSession() as session, session.get(unknown) as response:
        assert response.status == 404


async def test_a_camera_that_never_produces_a_frame_is_refused(
    hass, setup_integration, stream_server, socket_enabled, camera_stream, monkeypatch
):
    monkeypatch.setattr(
        "custom_components.tuya_ipc_p2p.stream_server._WARMUP_SECONDS", 0.05
    )

    async def never(_timeout):
        return None

    camera_stream.async_wait_for_frame = never
    async with (
        aiohttp.ClientSession() as session,
        session.get(await stream_server.async_url(DEVICE_ID)) as response,
    ):
        assert response.status == 503


async def test_a_request_brings_a_stopped_session_up(
    hass, setup_integration, stream_server, socket_enabled, camera_stream
):
    await camera_stream.async_stop()
    camera_stream.deliver(JPEG)
    await _read_encoded(await stream_server.async_url(DEVICE_ID), 188)
    assert camera_stream.running is True


async def test_stopping_the_server_releases_the_port(
    hass, setup_integration, stream_server, socket_enabled
):
    url = await stream_server.async_url(DEVICE_ID)
    await stream_server.async_stop()
    with pytest.raises(aiohttp.ClientError):
        async with (
            aiohttp.ClientSession() as session,
            session.get(url, timeout=aiohttp.ClientTimeout(total=5)),
        ):
            pass


async def test_nothing_binds_a_port_until_a_url_is_asked_for(
    hass, setup_integration, stream_server
):
    # The socket guard of the test harness is the assertion: this test does
    # not lift it, so a server that bound eagerly would fail here.
    assert stream_server._runner is None
    assert await stream_server.async_url("not-a-camera") is None
    assert stream_server._runner is None
