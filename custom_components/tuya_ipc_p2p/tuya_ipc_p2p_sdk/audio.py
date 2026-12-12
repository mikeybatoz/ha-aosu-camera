"""Audio-side AV framing and RTP parsing for the Tuya IPC stream."""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import struct
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, TypedDict

if TYPE_CHECKING:
    from pathlib import Path

AV_STREAM_HEADER_SIZE = 24
AV_STREAM_EXTENSION_SIZE = 8
AV_STREAM_DESCRIPTOR_SIZE = 52
AV_CHUNK_HEADER_SIZE = 12
MAX_AUDIO_RECORD_SIZE = 1 << 20
AUDIO_TALK_MAGIC = 0x12345678
AUDIO_TALK_PCM_TYPE = 0x81
AUDIO_TALK_SAMPLE_RATE = 16000
AUDIO_TALK_BIT_WIDTH = 16
AUDIO_TALK_CHANNELS = 1
AUDIO_TALK_CHUNK_BYTES = 320
AAC_SAMPLE_RATE_INDEX = {
    96000: 0,
    88200: 1,
    64000: 2,
    48000: 3,
    44100: 4,
    32000: 5,
    24000: 6,
    22050: 7,
    16000: 8,
    12000: 9,
    11025: 10,
    8000: 11,
    7350: 12,
}
RTP_AUDIO_PAYLOAD_TYPE_LABELS = {
    0: "PCMU / G.711 μ-law, 8 kHz mono",
    8: "PCMA / G.711 A-law, 8 kHz mono",
    10: "L16 PCM, 44.1 kHz stereo",
    11: "L16 PCM, 44.1 kHz mono",
}


@dataclass(frozen=True, slots=True)
class AudioRtpPacket:
    """One complete RTP audio packet after the AV stream wrapper is removed."""

    payload_type: int
    sequence: int
    timestamp: int
    ssrc: int
    marker: bool
    payload: bytes
    record_prefix: bytes = b""


def build_audio_talk_record(
    pcm: bytes,
    *,
    request_reference: int = 0,
    sample_rate: int = AUDIO_TALK_SAMPLE_RATE,
    bit_width: int = AUDIO_TALK_BIT_WIDTH,
    channels: int = AUDIO_TALK_CHANNELS,
    audio_type: int = AUDIO_TALK_PCM_TYPE,
    timestamp_ms: int | None = None,
) -> bytes:
    """Build the 32-byte native ThingCameraSDK microphone-data header + PCM.

    ``SendAudioData`` in the APK writes eight little-endian uint32 fields:
    magic, talk request reference, codec/type, sample rate, bit width, channel
    count, timestamp, and sample-byte count. The V8P app reports PCM type 0x81,
    16 kHz, mono, 16-bit samples. The SDK sends data in 320-byte chunks.
    """
    if not pcm or len(pcm) > AUDIO_TALK_CHUNK_BYTES or len(pcm) % 2:
        raise ValueError("Talk audio must be 1-320 even PCM bytes")
    if sample_rate != AUDIO_TALK_SAMPLE_RATE or channels != AUDIO_TALK_CHANNELS:
        raise ValueError("AOSU V8P talk audio currently requires 16 kHz mono PCM")
    if bit_width != AUDIO_TALK_BIT_WIDTH or audio_type != AUDIO_TALK_PCM_TYPE:
        raise ValueError("AOSU V8P talk audio currently requires PCM16")
    timestamp = (
        int(time.monotonic() * 1000) & 0xFFFFFFFF
        if timestamp_ms is None
        else timestamp_ms & 0xFFFFFFFF
    )
    header = struct.pack(
        "<8I",
        AUDIO_TALK_MAGIC,
        request_reference & 0xFFFFFFFF,
        audio_type,
        sample_rate,
        bit_width,
        channels,
        timestamp,
        len(pcm),
    )
    return header + pcm


class AudioFrameCapture:
    """Write a bounded post-decryption conversation-2 capture for codec analysis."""

    ARM_TIMEOUT_SECONDS = 120

    def __init__(self, output_dir: Path, device_id: str, duration_seconds: int) -> None:
        """Create private, timestamped files; fail rather than overwrite a capture."""
        safe_device_id = re.sub(r"[^A-Za-z0-9_.-]", "_", device_id)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        prefix = output_dir / f"{safe_device_id}_{stamp}"
        output_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        with contextlib.suppress(OSError):
            output_dir.chmod(0o700)
        self.records_path = prefix.with_suffix(".records.bin")
        self.payloads_path = prefix.with_suffix(".payloads.bin")
        self.index_path = prefix.with_suffix(".index.jsonl")
        self.duration_seconds = duration_seconds
        self.first_record = asyncio.Event()
        self.started_at: float | None = None
        self.record_count = 0
        self.payload_bytes = 0
        self._closed = False
        self._records = self.records_path.open("xb")
        self._payloads = self.payloads_path.open("xb")
        self._index = self.index_path.open("x", encoding="utf-8", buffering=1)
        for path in (self.records_path, self.payloads_path, self.index_path):
            with contextlib.suppress(OSError):
                path.chmod(0o600)

    @property
    def paths(self) -> tuple[Path, Path, Path]:
        """Return the exact decrypted-record, RTP-payload, and index paths."""
        return self.records_path, self.payloads_path, self.index_path

    def write(self, record: bytes, packets: list[AudioRtpPacket]) -> bool:
        """Append one decrypted record and its raw RTP payloads, if parsed."""
        if self._closed:
            return False
        now = time.monotonic()
        if self.started_at is None:
            self.started_at = now
            self.first_record.set()
        elapsed = now - self.started_at
        if elapsed >= self.duration_seconds:
            self.close()
            return False

        record_offset = self._records.tell()
        self._records.write(len(record).to_bytes(4, "big"))
        self._records.write(record)
        payloads = []
        for packet in packets:
            payload_offset = self._payloads.tell()
            payload_size = len(packet.payload)
            self._payloads.write(packet.payload)
            self.payload_bytes += payload_size
            payloads.append(
                {
                    "rtp_payload_offset": payload_offset,
                    "rtp_payload_bytes": payload_size,
                    "payload_type": packet.payload_type,
                    "sequence": packet.sequence,
                    "timestamp": packet.timestamp,
                    "ssrc": packet.ssrc,
                    "marker": packet.marker,
                }
            )
        self._index.write(
            json.dumps(
                {
                    "captured_at_utc": datetime.now(UTC).isoformat(),
                    "elapsed_seconds": round(elapsed, 6),
                    "record_offset": record_offset,
                    "record_bytes": len(record),
                    "rtp_packets": payloads,
                },
                separators=(",", ":"),
            )
            + "\n"
        )
        self.record_count += 1
        return True

    def close(self) -> None:
        """Flush and close the files once the capture window ends."""
        if self._closed:
            return
        self._closed = True
        for handle in (self._records, self._payloads, self._index):
            handle.flush()
            handle.close()


class AudioPacketMetadata(TypedDict):
    """RTP fields retained for audio-path diagnostics, without sample bytes."""

    payload_type: int
    sequence: int
    timestamp: int
    ssrc: int
    marker: bool
    payload_bytes: int


def parse_audio_rtp_packet(packet: bytes) -> AudioRtpPacket | None:
    """Parse an RTP v2 packet, returning None for malformed/non-RTP input."""
    if len(packet) < 12 or packet[0] >> 6 != 2:
        return None

    csrc_count = packet[0] & 0x0F
    header_end = 12 + 4 * csrc_count
    if header_end > len(packet):
        return None

    if packet[0] & 0x10:
        if header_end + 4 > len(packet):
            return None
        extension_words = int.from_bytes(packet[header_end + 2 : header_end + 4], "big")
        header_end += 4 + extension_words * 4
        if header_end > len(packet):
            return None

    payload_end = len(packet)
    if packet[0] & 0x20:
        padding = packet[-1]
        if padding == 0 or padding > payload_end - header_end:
            return None
        payload_end -= padding
    return AudioRtpPacket(
        payload_type=packet[1] & 0x7F,
        sequence=int.from_bytes(packet[2:4], "big"),
        timestamp=int.from_bytes(packet[4:8], "big"),
        ssrc=int.from_bytes(packet[8:12], "big"),
        marker=bool(packet[1] & 0x80),
        payload=packet[header_end:payload_end],
    )


def parse_audio_conversation_record(record: bytes) -> AudioRtpPacket | None:
    """Parse the observed length-prefixed RTP packet in a conv-2 record.

    The live AOSU capture has a 32-byte record prefix, followed by a
    little-endian packet length at offset 32 and one RTP packet at offset 36.
    The length must consume the entire record; payload-type interpretation is
    intentionally left to the negotiated codec/options path.
    """
    length_offset = 32
    packet_offset = length_offset + 4
    if len(record) < packet_offset:
        return None
    packet_length = int.from_bytes(record[length_offset:packet_offset], "little")
    if packet_length != len(record) - packet_offset:
        return None
    packet = parse_audio_rtp_packet(
        record[packet_offset : packet_offset + packet_length]
    )
    return replace(packet, record_prefix=record[:length_offset]) if packet else None


class AudioRecordLayoutProbe:
    """Summarize audio record framing without retaining or logging audio data."""

    SAMPLE_LIMIT = 32
    MAX_RTP_OFFSET = 512

    def __init__(self) -> None:
        """Initialize an empty, one-session probe."""
        self.reset()

    def reset(self) -> None:
        """Forget prior session metadata; no media bytes are retained."""
        self._records_seen = 0
        self._sizes: dict[int, int] = {}
        self._rtp_candidates: dict[tuple[int, int, int], dict[str, int]] = {}
        self._exact_length_offsets: dict[int, int] = {}
        self._first_av_layout: dict[str, object] | None = None
        self._first_record_prefix_hex: str | None = None
        self._finished = False

    def observe(self, record: bytes) -> dict[str, object] | None:
        """Return one metadata-only summary after a bounded sample window."""
        if self._finished:
            return None

        self._records_seen += 1
        self._sizes[len(record)] = self._sizes.get(len(record), 0) + 1
        if self._records_seen == 1:
            self._first_av_layout = self._describe_av_stream(record)
            if len(record) >= 32:
                self._first_record_prefix_hex = record[:32].hex()

        # A candidate is credible only when the same RTP header location,
        # payload type, SSRC, and consecutive sequence numbers recur.
        found_candidates: set[tuple[int, int, int]] = set()
        scan_end = min(self.MAX_RTP_OFFSET, max(0, len(record) - 12))
        for offset in range(scan_end + 1):
            packet = parse_audio_rtp_packet(record[offset:])
            if packet is None:
                continue
            key = (offset, packet.payload_type, packet.ssrc)
            found_candidates.add(key)
            candidate = self._rtp_candidates.setdefault(
                key, {"last_sequence": -1, "run": 0, "max_run": 0, "hits": 0}
            )
            if packet.sequence == (candidate["last_sequence"] + 1) & 0xFFFF:
                candidate["run"] += 1
            else:
                candidate["run"] = 1
            candidate["last_sequence"] = packet.sequence
            candidate["max_run"] = max(candidate["max_run"], candidate["run"])
            candidate["hits"] += 1

        for offset in range(min(128, max(0, len(record) - 4)) + 1):
            declared_length = int.from_bytes(record[offset : offset + 4], "little")
            if declared_length == len(record) - offset - 4:
                self._exact_length_offsets[offset] = (
                    self._exact_length_offsets.get(offset, 0) + 1
                )

        for key, candidate in self._rtp_candidates.items():
            if key not in found_candidates:
                candidate["run"] = 0

        if self._records_seen < self.SAMPLE_LIMIT:
            return None
        self._finished = True
        return self.summary()

    def summary(self) -> dict[str, object]:
        """Describe record sizes, likely RTP offsets, and AV wrapper fields."""
        candidates = [
            {
                "offset": offset,
                "payload_type": payload_type,
                "ssrc_consistent_packets": candidate["hits"],
                "max_sequence_run": candidate["max_run"],
            }
            for (offset, payload_type, _ssrc), candidate in self._rtp_candidates.items()
            if candidate["max_run"] >= 3
        ]
        return {
            "records_sampled": self._records_seen,
            "record_size_counts": dict(sorted(self._sizes.items())),
            "opaque_32_byte_prefix_first_record_hex": self._first_record_prefix_hex,
            "exact_remainder_length_prefix_offsets": {
                offset: matches
                for offset, matches in sorted(self._exact_length_offsets.items())
                if matches >= 3
            },
            "sequential_rtp_candidates": sorted(
                candidates,
                key=lambda item: (
                    -int(item["max_sequence_run"]),
                    int(item["offset"]),
                ),
            ),
            "av_stream_header_at_offset_0": self._first_av_layout,
        }

    @staticmethod
    def _describe_av_stream(record: bytes) -> dict[str, object] | None:
        """Compare numeric AV framing fields with and without the extension."""
        if len(record) < AV_STREAM_HEADER_SIZE:
            return None
        layouts: dict[str, object] = {}
        for name, extension_size in (
            ("without_extension", 0),
            ("with_8_byte_extension", AV_STREAM_EXTENSION_SIZE),
        ):
            descriptor_offset = AV_STREAM_HEADER_SIZE + extension_size
            length_offset = descriptor_offset + AV_STREAM_DESCRIPTOR_SIZE
            if len(record) < length_offset + 4:
                layouts[name] = {"record_length_field_present": False}
                continue
            declared_length = int.from_bytes(
                record[length_offset : length_offset + 4], "little"
            )
            layouts[name] = {
                "descriptor_chunked_value": int(record[descriptor_offset + 33]),
                "declared_record_length": declared_length,
                "expected_remainder_length": len(record) - length_offset - 4,
                "declared_length_matches_record_remainder": (
                    declared_length == len(record) - length_offset - 4
                ),
                "record_length_field_present": True,
            }
        return layouts


def aac_rtp_payload_to_adts(
    payload: bytes, sample_rate: int, channels: int
) -> bytes | None:
    """Build an ADTS AAC-LC frame from the payload layout used by Thing SDK.

    The APK's AAC unpacker reads the RTP timestamp from the fixed RTP header,
    copies audio bytes from packet offset 16, and creates a seven-byte ADTS
    header. That means four bytes after the 12-byte RTP header are SDK framing
    and are skipped here. This helper accepts the RTP payload after the RTP
    header has already been removed.
    """
    sample_rate_index = AAC_SAMPLE_RATE_INDEX.get(sample_rate)
    if len(payload) <= 4 or sample_rate_index is None or channels not in (1, 2):
        return None
    access_unit = payload[4:]
    frame_length = len(access_unit) + 7
    if frame_length > 0x1FFF:
        return None

    profile = 1  # AAC-LC, object type 2 encoded as profile 1.
    channel_high = channels >> 2
    channel_low = channels & 0x03
    header = bytes(
        (
            0xFF,
            0xF1,
            (profile << 6) | (sample_rate_index << 2) | channel_high,
            (channel_low << 6) | (frame_length >> 11),
            (frame_length >> 3) & 0xFF,
            ((frame_length & 0x07) << 5) | 0x1F,
            0xFC,
        )
    )
    return header + access_unit


class AvAudioStreamParser:
    """Reassemble audio RTP packets from the native AV byte-stream framing.

    The framing follows the APK's ``ThingAvStreamReader::HandleReadAudioStream``
    path: a 24-byte stream header, an optional 8-byte extension when the
    little-endian word at offset 16 is nonzero, a 52-byte descriptor, then
    little-endian length-prefixed records. Descriptor byte 33 selects records
    with 12-byte chunk headers; chunk byte 2 starts an assembly and byte 3
    marks its completion. The contents of those headers are deliberately not
    interpreted as codec metadata.
    """

    def __init__(self) -> None:
        """Initialize an empty AV stream parser."""
        self.reset()
        self.rejected_records = 0

    def reset(self) -> None:
        """Discard partial state before a new camera session."""
        self._buffer = bytearray()
        self._phase = "stream_header"
        self._stream_header = b""
        self._descriptor = b""
        self._chunked = False
        self._assembly = bytearray()

    def feed(self, data: bytes) -> list[bytes]:
        """Accept an arbitrary byte chunk and return complete RTP packets."""
        if data:
            self._buffer.extend(data)
        packets: list[bytes] = []

        while True:
            if self._phase == "stream_header":
                if len(self._buffer) < AV_STREAM_HEADER_SIZE:
                    break
                self._stream_header = bytes(self._buffer[:AV_STREAM_HEADER_SIZE])
                del self._buffer[:AV_STREAM_HEADER_SIZE]
                has_extension = (
                    int.from_bytes(self._stream_header[16:20], "little") != 0
                )
                self._phase = "stream_extension" if has_extension else "descriptor"

            elif self._phase == "stream_extension":
                if len(self._buffer) < AV_STREAM_EXTENSION_SIZE:
                    break
                del self._buffer[:AV_STREAM_EXTENSION_SIZE]
                self._phase = "descriptor"

            elif self._phase == "descriptor":
                if len(self._buffer) < AV_STREAM_DESCRIPTOR_SIZE:
                    break
                self._descriptor = bytes(self._buffer[:AV_STREAM_DESCRIPTOR_SIZE])
                del self._buffer[:AV_STREAM_DESCRIPTOR_SIZE]
                self._chunked = self._descriptor[33] != 0
                self._phase = "record_length"

            elif self._phase == "record_length":
                if len(self._buffer) < 4:
                    break
                record_size = int.from_bytes(self._buffer[:4], "little")
                if record_size <= 0 or record_size > MAX_AUDIO_RECORD_SIZE:
                    self.rejected_records += 1
                    self.reset()
                    continue
                del self._buffer[:4]
                self._record_size = record_size
                self._phase = "record_body"

            else:  # record_body
                if len(self._buffer) < self._record_size:
                    break
                body = bytes(self._buffer[: self._record_size])
                del self._buffer[: self._record_size]
                self._phase = "record_length"
                packet = self._consume_record(body)
                if packet is not None:
                    packets.append(packet)

        return packets

    def _consume_record(self, body: bytes) -> bytes | None:
        """Apply optional chunk assembly and return one complete RTP packet."""
        if not self._chunked:
            return body
        if len(body) < AV_CHUNK_HEADER_SIZE:
            self.rejected_records += 1
            self._assembly.clear()
            return None

        chunk_header = body[:AV_CHUNK_HEADER_SIZE]
        if chunk_header[2] == 1:
            self._assembly.clear()
        self._assembly.extend(body[AV_CHUNK_HEADER_SIZE:])
        if chunk_header[3] != 1:
            return None

        packet = bytes(self._assembly)
        self._assembly.clear()
        return packet
