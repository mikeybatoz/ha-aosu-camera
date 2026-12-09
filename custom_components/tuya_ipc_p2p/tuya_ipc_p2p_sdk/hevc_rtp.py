"""Depacketize the camera's RTP-carried HEVC channel into Annex-B access units."""

from __future__ import annotations

from dataclasses import dataclass

_RTP_OFFSETS = (28, 36)
_RTP_VERSION = 2
_VIDEO_PAYLOAD_TYPE = 95
_MIN_RTP_PAYLOAD_BYTES = 3
_MAX_HEVC_NAL_TYPE = 50
_HEVC_AP_TYPE = 48
_HEVC_FU_TYPE = 49
_HEVC_PACI_TYPE = 50
_MIN_HEVC_FU_PAYLOAD_BYTES = 4
_SEQUENCE_HALF_RANGE = 0x8000
_ANNEX_B_START = b"\x00\x00\x00\x01"
_MAX_ACCESS_UNIT_BYTES = 8 << 20


@dataclass(frozen=True, slots=True)
class _RtpPacket:
    """The RTP fields needed by the HEVC depacketizer."""

    sequence: int
    timestamp: int
    marker: bool
    ssrc: int
    payload: bytes


def _parse_rtp(data: bytes, offset: int) -> _RtpPacket | None:  # noqa: PLR0911
    """Parse one RTP packet at a known outer-wrapper offset."""
    if len(data) < offset + 12:
        return None
    first = data[offset]
    second = data[offset + 1]
    if first >> 6 != _RTP_VERSION or second & 0x7F != _VIDEO_PAYLOAD_TYPE:
        return None

    header_end = offset + 12 + (first & 0x0F) * 4
    if header_end > len(data):
        return None
    if first & 0x10:
        if header_end + 4 > len(data):
            return None
        extension_words = int.from_bytes(data[header_end + 2 : header_end + 4], "big")
        header_end += 4 + extension_words * 4
        if header_end > len(data):
            return None

    payload_end = len(data)
    if first & 0x20:
        padding = data[-1]
        if padding == 0 or padding > payload_end - header_end:
            return None
        payload_end -= padding
    if payload_end - header_end < _MIN_RTP_PAYLOAD_BYTES:
        return None

    payload = data[header_end:payload_end]
    # RFC 7798 HEVC payloads carry the ordinary two-byte HEVC NAL header first.
    if payload[0] & 0x80 or payload[1] & 0x07 == 0:
        return None
    nal_type = (payload[0] >> 1) & 0x3F
    if nal_type > _MAX_HEVC_NAL_TYPE:
        return None

    return _RtpPacket(
        sequence=int.from_bytes(data[offset + 2 : offset + 4], "big"),
        timestamp=int.from_bytes(data[offset + 4 : offset + 8], "big"),
        marker=bool(second & 0x80),
        ssrc=int.from_bytes(data[offset + 8 : offset + 12], "big"),
        payload=payload,
    )


class HevcRtpDepacketizer:
    """
    Turn proprietary-wrapper RTP messages into complete Annex-B access units.

    This stream uses RTP payload type 95 and places RTP at wrapper offset 28 or
    36. HEVC single NAL and FU packets are supported. Aggregation and PACI
    packets are intentionally rejected until observed in this camera's stream.
    Sequence gaps discard an incomplete FU/access unit instead of forwarding
    corrupt data to the decoder.
    """

    def __init__(self) -> None:
        """Initialize a clean parser for one camera session."""
        self._ssrc: int | None = None
        self._last_sequence: int | None = None
        self._timestamp: int | None = None
        self._access_unit = bytearray()
        self._fu_timestamp: int | None = None
        self._fu_nal = bytearray()
        self.packet_count = 0
        self.access_unit_count = 0
        self.sequence_gap_count = 0
        self.rejected_packet_count = 0
        self.dropped_access_unit_count = 0

    def feed(self, message: bytes) -> list[bytes]:  # noqa: PLR0912
        """Consume one decrypted relay message and return completed access units."""
        packet = self._find_packet(message)
        if packet is None:
            self.rejected_packet_count += 1
            return []

        if self._ssrc is None:
            self._ssrc = packet.ssrc
        elif packet.ssrc != self._ssrc:
            self.rejected_packet_count += 1
            self._reset_partial()
            return []

        if self._last_sequence is not None:
            expected = (self._last_sequence + 1) & 0xFFFF
            if packet.sequence != expected:
                delta = (packet.sequence - expected) & 0xFFFF
                if delta >= _SEQUENCE_HALF_RANGE:
                    # Old/duplicate packets cannot safely be appended in order.
                    self.rejected_packet_count += 1
                    return []
                self.sequence_gap_count += delta or 1
                self._reset_partial()
        self._last_sequence = packet.sequence
        self.packet_count += 1

        completed: list[bytes] = []
        if self._timestamp is not None and packet.timestamp != self._timestamp:
            if self._fu_nal:
                self._reset_partial()
            else:
                self._flush_access_unit(completed)
        self._timestamp = packet.timestamp

        payload = packet.payload
        nal_type = (payload[0] >> 1) & 0x3F
        if nal_type == _HEVC_FU_TYPE:
            self._consume_fragment(packet)
        elif nal_type in {_HEVC_AP_TYPE, _HEVC_PACI_TYPE}:
            self.rejected_packet_count += 1
            self._reset_partial()
            return completed
        else:
            if self._fu_nal:
                self._reset_partial()
            self._append_nal(payload)

        if packet.marker and not self._fu_nal:
            self._flush_access_unit(completed)
        return completed

    def _find_packet(self, message: bytes) -> _RtpPacket | None:
        """Try only the two observed wrapper layouts, preferring sequence order."""
        candidates = [
            packet
            for offset in _RTP_OFFSETS
            if (packet := _parse_rtp(message, offset)) is not None
        ]
        if not candidates:
            return None
        if self._last_sequence is None:
            return candidates[0]
        expected = (self._last_sequence + 1) & 0xFFFF
        return next(
            (candidate for candidate in candidates if candidate.sequence == expected),
            candidates[0],
        )

    def _consume_fragment(self, packet: _RtpPacket) -> None:
        """Rebuild one fragmented HEVC NAL unit from RFC 7798 FU packets."""
        payload = packet.payload
        if len(payload) < _MIN_HEVC_FU_PAYLOAD_BYTES:
            self.rejected_packet_count += 1
            self._reset_partial()
            return
        fu_header = payload[2]
        start = bool(fu_header & 0x80)
        end = bool(fu_header & 0x40)
        fu_type = fu_header & 0x3F

        if start:
            if self._fu_nal:
                self._reset_partial()
            self._fu_timestamp = packet.timestamp
            nal_header = bytes(((payload[0] & 0x81) | (fu_type << 1), payload[1]))
            self._fu_nal.extend(nal_header)
            self._fu_nal.extend(payload[3:])
        elif not self._fu_nal or self._fu_timestamp != packet.timestamp:
            self.rejected_packet_count += 1
            self._reset_partial()
            return
        else:
            self._fu_nal.extend(payload[3:])

        if len(self._fu_nal) > _MAX_ACCESS_UNIT_BYTES:
            self.rejected_packet_count += 1
            self._reset_partial()
            return
        if end:
            self._append_nal(bytes(self._fu_nal))
            self._fu_nal.clear()
            self._fu_timestamp = None

    def _append_nal(self, nal: bytes) -> None:
        nal_size = len(self._access_unit) + len(_ANNEX_B_START) + len(nal)
        if not nal or nal_size > _MAX_ACCESS_UNIT_BYTES:
            self._reset_partial()
            self.dropped_access_unit_count += 1
            return
        self._access_unit.extend(_ANNEX_B_START)
        self._access_unit.extend(nal)

    def _flush_access_unit(self, completed: list[bytes]) -> None:
        if self._access_unit:
            completed.append(bytes(self._access_unit))
            self.access_unit_count += 1
            self._access_unit.clear()
        self._timestamp = None

    def _reset_partial(self) -> None:
        if self._access_unit or self._fu_nal:
            self.dropped_access_unit_count += 1
        self._access_unit.clear()
        self._fu_nal.clear()
        self._fu_timestamp = None
        self._timestamp = None
