"""Tests for the opt-in conversation-2 audio capture files."""

import json

from custom_components.tuya_ipc_p2p.tuya_ipc_p2p_sdk.audio import (
    AudioFrameCapture,
    parse_audio_rtp_packet,
)


def test_audio_capture_saves_decrypted_record_and_rtp_payload(tmp_path) -> None:
    """Keep the original decrypted record and index the exact RTP payload."""
    payload = bytes(range(32))
    rtp_packet = (
        b"\x80\xe3"
        + (41).to_bytes(2, "big")
        + (3200).to_bytes(4, "big")
        + (0x12345678).to_bytes(4, "big")
        + payload
    )
    packet = parse_audio_rtp_packet(rtp_packet)
    assert packet is not None
    record = bytes(32) + len(rtp_packet).to_bytes(4, "little") + rtp_packet

    capture = AudioFrameCapture(tmp_path, "doorbell/serial", 15)
    capture.write(record, [packet])
    capture.close()

    records_path, payloads_path, index_path = capture.paths
    assert records_path.read_bytes() == len(record).to_bytes(4, "big") + record
    assert payloads_path.read_bytes() == payload
    metadata = json.loads(index_path.read_text(encoding="utf-8"))
    assert metadata["record_bytes"] == len(record)
    assert metadata["rtp_packets"] == [
        {
            "rtp_payload_offset": 0,
            "rtp_payload_bytes": len(payload),
            "payload_type": 99,
            "sequence": 41,
            "timestamp": 3200,
            "ssrc": 0x12345678,
            "marker": True,
        }
    ]
