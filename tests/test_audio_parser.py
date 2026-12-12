from __future__ import annotations

import struct

from custom_components.tuya_ipc_p2p.tuya_ipc_p2p_sdk.audio import (
    AV_CHUNK_HEADER_SIZE,
    AV_STREAM_DESCRIPTOR_SIZE,
    AV_STREAM_EXTENSION_SIZE,
    AV_STREAM_HEADER_SIZE,
    AudioRecordLayoutProbe,
    AvAudioStreamParser,
    aac_rtp_payload_to_adts,
    parse_audio_conversation_record,
    parse_audio_rtp_packet,
)


def _rtp(payload: bytes, *, payload_type: int = 0, sequence: int = 1) -> bytes:
    return (
        bytes((0x80, payload_type))
        + sequence.to_bytes(2, "big")
        + (1234).to_bytes(4, "big")
        + (5678).to_bytes(4, "big")
        + payload
    )


def _av_stream(
    packet: bytes, *, chunked: bool = False, extended: bool = False
) -> bytes:
    header = bytearray(AV_STREAM_HEADER_SIZE)
    if extended:
        header[16:20] = (1).to_bytes(4, "little")
    descriptor = bytearray(AV_STREAM_DESCRIPTOR_SIZE)
    descriptor[33] = int(chunked)
    prefix = bytes(header)
    if extended:
        prefix += bytes(AV_STREAM_EXTENSION_SIZE)
    prefix += descriptor
    if not chunked:
        return prefix + len(packet).to_bytes(4, "little") + packet

    split = len(packet) // 2
    first = bytearray(AV_CHUNK_HEADER_SIZE) + packet[:split]
    first[2] = 1
    second = bytearray(AV_CHUNK_HEADER_SIZE) + packet[split:]
    second[3] = 1
    return (
        prefix
        + len(first).to_bytes(4, "little")
        + first
        + len(second).to_bytes(4, "little")
        + second
    )


def test_audio_stream_parser_handles_partial_reads_and_extracts_rtp() -> None:
    expected = _rtp(b"audio-sample", payload_type=8)
    parser = AvAudioStreamParser()
    wire = _av_stream(expected, extended=True)

    assert parser.feed(wire[:17]) == []
    assert parser.feed(wire[17:61]) == []
    assert parser.feed(wire[61:]) == [expected]

    parsed = parse_audio_rtp_packet(expected)
    assert parsed is not None
    assert parsed.payload_type == 8
    assert parsed.sequence == 1
    assert parsed.timestamp == 1234
    assert parsed.ssrc == 5678
    assert parsed.payload == b"audio-sample"


def test_audio_stream_parser_reassembles_auxiliary_chunks() -> None:
    expected = _rtp(b"fragmented-audio", payload_type=0)
    parser = AvAudioStreamParser()

    assert parser.feed(_av_stream(expected, chunked=True)) == [expected]


def test_audio_rtp_parser_handles_csrc_extension_and_padding() -> None:
    header = bytearray((0xB1, 0x80 | 8))  # RTP v2, one CSRC, extension, marker
    header.extend((99).to_bytes(2, "big"))
    header.extend((2500).to_bytes(4, "big"))
    header.extend((777).to_bytes(4, "big"))
    header.extend(b"CSRC")
    header.extend(b"\xbe\xde\x00\x01EXT!")  # one 32-bit extension word
    header.extend(b"payload\x02\x02")  # two bytes of RTP padding

    parsed = parse_audio_rtp_packet(bytes(header))

    assert parsed is not None
    assert parsed.payload_type == 8
    assert parsed.sequence == 99
    assert parsed.timestamp == 2500
    assert parsed.ssrc == 777
    assert parsed.marker is True
    assert parsed.payload == b"payload"


def test_audio_rtp_parser_rejects_invalid_headers() -> None:
    assert parse_audio_rtp_packet(b"too short") is None
    assert parse_audio_rtp_packet(b"\x40" + bytes(11)) is None
    assert parse_audio_rtp_packet(b"\x90\x00" + bytes(10)) is None


def test_audio_rtp_parser_preserves_payload_type_for_empty_packet() -> None:
    parsed = parse_audio_rtp_packet(b"\x80\x08" + bytes(10))

    assert parsed is not None
    assert parsed.payload_type == 8
    assert parsed.payload == b""


def test_audio_parser_rejects_unbounded_record_lengths() -> None:
    parser = AvAudioStreamParser()
    prefix = bytes(AV_STREAM_HEADER_SIZE + AV_STREAM_DESCRIPTOR_SIZE)

    assert parser.feed(prefix + struct.pack("<I", 1 << 21)) == []
    assert parser.rejected_records == 1


def test_audio_layout_probe_finds_repeated_rtp_without_retaining_audio() -> None:
    probe = AudioRecordLayoutProbe()
    result = None
    for sequence in range(AudioRecordLayoutProbe.SAMPLE_LIMIT):
        rtp = _rtp(bytes(320), payload_type=99, sequence=sequence)
        record = bytes(32) + len(rtp).to_bytes(4, "little") + rtp
        result = probe.observe(record)

    assert result is not None
    assert result["records_sampled"] == AudioRecordLayoutProbe.SAMPLE_LIMIT
    assert result["record_size_counts"] == {368: AudioRecordLayoutProbe.SAMPLE_LIMIT}
    candidates = result["sequential_rtp_candidates"]
    assert candidates == [
        {
            "offset": 36,
            "payload_type": 99,
            "ssrc_consistent_packets": AudioRecordLayoutProbe.SAMPLE_LIMIT,
            "max_sequence_run": AudioRecordLayoutProbe.SAMPLE_LIMIT,
        }
    ]
    assert all(not isinstance(value, bytes) for value in vars(probe).values())


def test_observed_conversation_record_extracts_one_complete_rtp_packet() -> None:
    rtp = _rtp(bytes(range(256)) + bytes(range(64)), payload_type=99, sequence=42)
    record = bytes(32) + len(rtp).to_bytes(4, "little") + rtp

    parsed = parse_audio_conversation_record(record)

    assert parsed is not None
    assert parsed.payload_type == 99
    assert parsed.sequence == 42
    assert len(parsed.payload) == 320
    assert parsed.payload == bytes(range(256)) + bytes(range(64))


def test_observed_conversation_record_rejects_mismatched_packet_length() -> None:
    rtp = _rtp(b"audio", payload_type=99)
    record = bytes(32) + (len(rtp) + 1).to_bytes(4, "little") + rtp

    assert parse_audio_conversation_record(record) is None


def test_aac_payload_gets_apk_style_prefix_removed_and_adts_header() -> None:
    access_unit = b"\x11\x22\x33"

    framed = aac_rtp_payload_to_adts(b"\x00\x00\x00\x00" + access_unit, 16000, 1)

    assert framed == b"\xff\xf1\x60\x40\x01\x5f\xfc" + access_unit


def test_aac_payload_rejects_unknown_rate_channels_and_oversize() -> None:
    assert aac_rtp_payload_to_adts(b"12345", 12345, 1) is None
    assert aac_rtp_payload_to_adts(b"12345", 16000, 3) is None
    assert aac_rtp_payload_to_adts(b"1234", 16000, 1) is None
    assert aac_rtp_payload_to_adts(b"1234" + bytes(8192), 16000, 1) is None
