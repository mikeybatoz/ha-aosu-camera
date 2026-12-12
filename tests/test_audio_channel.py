from __future__ import annotations

from custom_components.tuya_ipc_p2p.tuya_ipc_p2p_sdk.audio import (
    AudioRtpPacket,
)
from custom_components.tuya_ipc_p2p.tuya_ipc_p2p_sdk.camera_stream import CameraStream
from custom_components.tuya_ipc_p2p.tuya_ipc_p2p_sdk.crypto import encrypt_record
from custom_components.tuya_ipc_p2p.tuya_ipc_p2p_sdk.stream_session import StreamSession


async def test_conversation_two_decrypts_and_forwards_records_without_guessing_codec():
    key = b"0123456789abcdef"
    record_payload = bytes(range(64))
    delivered: list[bytes] = []
    session = StreamSession(
        config=None,
        identity=None,
        uid="test-uid",
        on_access_unit=lambda _access_unit: None,
        on_audio_record=delivered.append,
    )
    session._answer_key = key

    session._on_relay_message(2, encrypt_record(key, record_payload))

    assert session.audio_record_count == 1
    assert session.audio_decrypt_failures == 0
    assert session.audio_record_bytes == len(record_payload)
    assert session.audio_record_sizes == (len(record_payload),)
    assert delivered == [record_payload]


async def test_conversation_two_rejects_undecryptable_records():
    session = StreamSession(
        config=None,
        identity=None,
        uid="test-uid",
        on_access_unit=lambda _access_unit: None,
    )
    session._answer_key = b"0123456789abcdef"

    session._on_relay_message(2, b"not-an-encrypted-record")

    assert session.audio_record_count == 0
    assert session.audio_decrypt_failures == 1


async def test_camera_stream_fans_out_audio_and_releases_subscribers():
    stream = CameraStream(client=None, device_id="camera", local_key="local-key")
    queue, release = stream.subscribe_audio_records()
    record = bytes(range(32))

    stream._on_audio_record(record)

    assert queue.get_nowait() == record
    release()
    stream._on_audio_record(b"later-record")
    assert queue.empty()


async def test_camera_stream_emits_only_complete_audio_rtp_packets():
    stream = CameraStream(client=None, device_id="camera", local_key="local-key")
    queue, release = stream.subscribe_audio_packets()
    rtp = (
        b"\x80\x00"
        + (12).to_bytes(2, "big")
        + (3456).to_bytes(4, "big")
        + (7890).to_bytes(4, "big")
        + b"\xff\xfe\xfd\xfc"
    )
    header = bytes(24)
    descriptor = bytearray(52)
    record = len(rtp).to_bytes(4, "little") + rtp

    stream._on_audio_record(header + descriptor + record)

    packet = queue.get_nowait()
    assert packet == AudioRtpPacket(
        0, 12, 3456, 7890, marker=False, payload=b"\xff\xfe\xfd\xfc"
    )
    assert stream.audio_rtp_packet_count == 1
    assert stream.audio_payload_type_counts == {0: 1}
    release()


async def test_camera_stream_parses_observed_conversation_two_rtp_wrapper():
    stream = CameraStream(client=None, device_id="camera", local_key="local-key")
    queue, release = stream.subscribe_audio_packets()
    pcm_candidate = bytes(range(256)) + bytes(range(64))
    rtp = (
        b"\x80\x63"
        + (42).to_bytes(2, "big")
        + (3456).to_bytes(4, "big")
        + (7890).to_bytes(4, "big")
        + pcm_candidate
    )
    record = bytes(32) + len(rtp).to_bytes(4, "little") + rtp

    stream._on_audio_record(record)

    packet = queue.get_nowait()
    assert packet == AudioRtpPacket(
        99,
        42,
        3456,
        7890,
        marker=False,
        payload=pcm_candidate,
        record_prefix=bytes(32),
    )
    assert stream.audio_rtp_packet_count == 1
    assert stream.audio_payload_type_counts == {99: 1}
    release()


async def test_camera_stream_counts_codec_header_on_empty_audio_packet():
    stream = CameraStream(client=None, device_id="camera", local_key="local-key")
    queue, release = stream.subscribe_audio_packets()
    empty_rtp = (
        b"\x80\x08"
        + (13).to_bytes(2, "big")
        + (4000).to_bytes(4, "big")
        + (7890).to_bytes(4, "big")
    )
    wrapped = bytes(24) + bytes(52) + len(empty_rtp).to_bytes(4, "little") + empty_rtp

    stream._on_audio_record(wrapped)

    assert stream.audio_rtp_packet_count == 1
    assert stream.audio_empty_rtp_packet_count == 1
    assert stream.audio_payload_type_counts == {8: 1}
    assert stream.audio_parser_rejected_packets == 0
    assert queue.empty()
    release()
