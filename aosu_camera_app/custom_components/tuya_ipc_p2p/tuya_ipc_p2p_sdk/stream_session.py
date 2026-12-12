"""One streaming session, end to end: signaling, relay, channel-0 auth, media."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections import deque
from typing import TYPE_CHECKING, TypedDict

from .const import CLOSE_REASON_BUSY, LOGGER
from .control import (
    audio_metadata_from_control_payload,
    auth_credential,
    build_audio_talk_start,
    build_audio_talk_stop,
    is_control,
    parse_control,
    start_sequence,
)
from .audio import AUDIO_TALK_CHUNK_BYTES, build_audio_talk_record
from .crypto import decrypt_record, encrypt_record, random_alphanumeric
from .exceptions import (
    TuyaIpcP2pDeviceBusyError,
    TuyaIpcP2pError,
    TuyaIpcP2pSessionError,
)
from .hevc_rtp import HevcRtpDepacketizer
from .signaling import (
    HandshakeSigner,
    MotoClient,
    SdpAnswer,
    build_offer,
    parse_answer,
    relay_candidate_frame,
    relay_offer_frame,
)
from .transport import IceResponder, RelaySession

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from .json_types import JsonValue
    from .models import MqttIdentity, RelayToken, StreamConfig
    from .signaling import SdpOffer


class ControlReplySummary(TypedDict):
    """Non-sensitive fields retained from a channel-0 reply."""

    type: int
    flag: int
    sub_command: int
    payload_length: int
    audio_fields: dict[str, JsonValue]


_ANSWER_TIMEOUT_SECONDS = 20.0
_VIDEO_TIMEOUT_SECONDS = 20.0
_RELAY_DIAL_ATTEMPTS = 12
_RELAY_DIAL_BACKOFF_SECONDS = 3.0
_DISCONNECT_GRACE_SECONDS = 0.3
_RENDEZVOUS_SUFFIX_LENGTH = 8
_WAKE_FIRST_WAVE_ATTEMPTS = 4
_WAKE_SECOND_WAVE_ATTEMPTS = 8


class StreamSession:
    """
    Runs one session and ends on transport close, a device disconnect, or close().

    Every asset the session needs is minted per config fetch, so a caller that
    wants to reconnect builds a new session from a freshly fetched config
    rather than restarting this one.
    """

    def __init__(
        self,
        config: StreamConfig,
        identity: MqttIdentity,
        uid: str,
        on_access_unit: Callable[[bytes], None],
        on_wake_dp: Callable[[str], Awaitable[bool]] | None = None,
        on_audio_record: Callable[[bytes], None] | None = None,
    ) -> None:
        """Bind the session to one config and the callback its frames go to."""
        loop = asyncio.get_running_loop()
        self._config = config
        self._identity = identity
        self._uid = uid
        self._on_access_unit = on_access_unit
        self._on_wake_dp = on_wake_dp
        self._on_audio_record = on_audio_record
        self._depacketizer = HevcRtpDepacketizer()
        self._candidates: list[str] = []
        self._candidate_tasks: set[asyncio.Task[None]] = set()
        self._moto: MotoClient | None = None
        self._relay: RelaySession | None = None
        self._ice: IceResponder | None = None
        self._answer: asyncio.Future[SdpAnswer] = loop.create_future()
        self._ended: asyncio.Future[str] = loop.create_future()
        self._answer_key = b""
        self._send_key = b""
        self._audio_talk_active = False
        self._audio_talk_buffer = bytearray()
        self._audio_talk_timestamp_ms: int | None = None
        self._media_records = 0
        self._media_decrypt_failures = 0
        self._audio_records = 0
        self._audio_decrypt_failures = 0
        self._audio_record_bytes = 0
        self._audio_record_sizes: deque[int] = deque(maxlen=32)
        self._control_records = 0
        self._control_reply_summaries: deque[ControlReplySummary] = deque(maxlen=16)
        self._access_units = 0
        self._closing = False
        self._stage = "created"

    @property
    def frame_count(self) -> int:
        """How many HEVC access units this session has delivered."""
        return self._access_units

    @property
    def stage(self) -> str:
        """Return the current protocol step without exposing session material."""
        return self._stage

    @property
    def audio_talk_active(self) -> bool:
        """Whether the SDK-style microphone uplink is active in this session."""
        return self._audio_talk_active

    @property
    def media_record_count(self) -> int:
        """Return complete video-conversation messages received."""
        return self._media_records

    @property
    def media_decrypt_failures(self) -> int:
        """Return media messages that failed authenticated decryption checks."""
        return self._media_decrypt_failures

    @property
    def audio_record_count(self) -> int:
        """Return decrypted messages received on conversation 2."""
        return self._audio_records

    @property
    def audio_decrypt_failures(self) -> int:
        """Return conversation-2 messages that failed decryption."""
        return self._audio_decrypt_failures

    @property
    def audio_record_bytes(self) -> int:
        """Return the decrypted byte count for conversation 2."""
        return self._audio_record_bytes

    @property
    def audio_record_sizes(self) -> tuple[int, ...]:
        """Return recent decrypted record lengths without exposing audio data."""
        return tuple(self._audio_record_sizes)

    @property
    def control_record_count(self) -> int:
        """Return decrypted control messages received on the video conversation."""
        return self._control_records

    @property
    def control_reply_summaries(self) -> tuple[ControlReplySummary, ...]:
        """Return recent channel-0 reply headers and whitelisted audio metadata."""
        return tuple(self._control_reply_summaries)

    @property
    def media_packet_count(self) -> int:
        """Return valid RTP video packets extracted from decrypted messages."""
        return self._depacketizer.packet_count

    @property
    def access_unit_count(self) -> int:
        """Return complete Annex-B HEVC access units delivered to the decoder."""
        return self._access_units

    @property
    def rtp_sequence_gaps(self) -> int:
        """Return missing RTP sequence numbers detected during this session."""
        return self._depacketizer.sequence_gap_count

    @property
    def parser_rejected_packets(self) -> int:
        """Return malformed, unsupported, or out-of-order video packets."""
        return self._depacketizer.rejected_packet_count

    @property
    def conversation_segment_counts(self) -> dict[int, int]:
        """Return inbound KCP segment totals per relay conversation."""
        return self._relay.segment_counts if self._relay is not None else {}

    @property
    def conversation_push_counts(self) -> dict[int, int]:
        """Return inbound KCP data-segment totals per relay conversation."""
        return self._relay.push_counts if self._relay is not None else {}

    @property
    def invalid_segment_count(self) -> int:
        """Return relay payloads that failed KCP parsing."""
        return self._relay.invalid_segment_count if self._relay is not None else 0

    @property
    def conversation_message_counts(self) -> dict[int, int]:
        """Return complete inbound messages by KCP conversation."""
        return self._relay.message_counts if self._relay is not None else {}

    @property
    def conversation_message_bytes(self) -> dict[int, int]:
        """Return complete inbound message bytes by KCP conversation."""
        return self._relay.message_bytes if self._relay is not None else {}

    async def async_start(self) -> None:
        """Bring the session up to the point where frames are flowing."""
        config = self._config
        p2p = config.p2p_session
        # The app never offers the server's own relay session id — that one
        # embeds the token expiry. It mints a rendezvous id per session and
        # uses it both in the offer and in the relay handshake.
        rendezvous_id = f"{config.device_id}{int(time.time())}{random_alphanumeric(_RENDEZVOUS_SUFFIX_LENGTH)}"
        token = config.relay_token.with_session_id(rendezvous_id)
        trace_id = f"{p2p.trace_id}_{config.device_id}_{int(time.time() * 1000)}"
        offer = build_offer(
            self._uid,
            p2p.session_id,
            int(time.time()),
            p2p.ice_ufrag,
            p2p.ice_password,
            p2p.aes_key,
        )
        LOGGER.debug("Starting session %s (ufrag %s)", p2p.session_id, p2p.ice_ufrag)

        self._stage = "connecting_signaling"
        await self._async_connect_signaling(p2p.session_id)
        wake_task: asyncio.Task[None] | None = None
        try:
            if self._on_wake_dp is not None:
                self._stage = "waking_device"
                # Send the first wake attempt before the P2P offer. Continue
                # the observed wake burst while P2P negotiates so the remaining
                # rapid sends do not block camera startup.
                first_wake_sent = asyncio.Event()
                wake_task = asyncio.create_task(
                    self._async_wake_low_power_device(first_wake_sent)
                )
                await first_wake_sent.wait()
            self._stage = "publishing_offer"
            await self._async_publish_offer(offer, trace_id, token)
            self._stage = "gathering_candidates"
            await self._async_gather_candidates(p2p.ice_password)

            self._stage = "waiting_for_answer"
            answer = await self._async_await_answer()
        finally:
            if wake_task is not None:
                if not wake_task.done():
                    wake_task.cancel()
                await asyncio.gather(wake_task, return_exceptions=True)
        self._answer_key = answer.aes_key
        self._send_key = offer.aes_key
        LOGGER.debug("The device answered (ufrag %s)", answer.ice_ufrag)

        self._stage = "connecting_relay"
        self._relay = await self._async_dial_relay(token, offer.aes_key)
        self._relay.set_close_handler(self._on_relay_closed)
        self._stage = "tunneling_offer"
        self._tunnel_signaling(offer, trace_id, token)
        self._stage = "authenticating_channel_zero"
        self._send_channel_zero(offer.aes_key, answer.aes_key)

        self._stage = "waiting_for_video"
        await self._relay.async_wait_for_video(_VIDEO_TIMEOUT_SECONDS)
        self._stage = "receiving_video"
        LOGGER.debug("The video conversation is up")

    async def _async_wake_low_power_device(
        self, first_attempt_sent: asyncio.Event | None = None
    ) -> None:
        """Use the AOSU wake burst when a live viewer starts a new session."""
        on_wake_dp = self._on_wake_dp
        if on_wake_dp is None:
            return
        moto = self._require_moto()
        mqtt_sent = 0
        dp_accepted = 0

        async def attempt(index: int, wave: str) -> None:
            nonlocal mqtt_sent, dp_accepted
            try:
                await moto.async_publish_wireless_wake(self._config.local_key)
                mqtt_sent += 1
            except TuyaIpcP2pError as exception:
                LOGGER.warning(
                    "AOSU wake MQTT publish failed on %s attempt %s (%s)",
                    wave,
                    index,
                    type(exception).__name__,
                )
            try:
                accepted = await on_wake_dp(self._config.device_id)
                if accepted:
                    dp_accepted += 1
                else:
                    LOGGER.debug(
                        "AOSU wake DP publish was not acknowledged on %s attempt %s",
                        wave,
                        index,
                    )
            except TuyaIpcP2pError as exception:
                LOGGER.warning(
                    "AOSU wake DP publish failed on %s attempt %s (%s)",
                    wave,
                    index,
                    type(exception).__name__,
                )

        LOGGER.debug("Starting AOSU low-power wake sequence")
        try:
            for index in range(_WAKE_FIRST_WAVE_ATTEMPTS):
                await attempt(index + 1, "wave 1")
                if index == 0 and first_attempt_sent is not None:
                    first_attempt_sent.set()
                if index + 1 < _WAKE_FIRST_WAVE_ATTEMPTS:
                    await asyncio.sleep(0.5)
            for index in range(_WAKE_SECOND_WAVE_ATTEMPTS):
                await asyncio.sleep(2.0)
                await attempt(index + 1, "wave 2")
        finally:
            if first_attempt_sent is not None and not first_attempt_sent.is_set():
                first_attempt_sent.set()
        LOGGER.debug(
            "AOSU wake attempts complete (MQTT published=%s, DP accepted=%s)",
            mqtt_sent,
            dp_accepted,
        )

    async def _async_connect_signaling(self, session_id: str) -> None:
        """Connect the signaling broker before anything is published on it."""
        self._moto = MotoClient(
            identity=self._identity,
            uid=self._uid,
            device_id=self._config.device_id,
            session_id=session_id,
            local_key=self._config.local_key,
            on_answer=self._on_answer,
            on_candidate=self._on_remote_candidate,
            on_disconnect=self._on_device_disconnect,
        )
        await self._moto.async_connect()

    async def _async_publish_offer(
        self, offer: SdpOffer, trace_id: str, token: RelayToken
    ) -> None:
        """
        Publish the signal query and then the offer.

        Order matters: the query first, the offer next, candidates only once
        the device has the offer.
        """
        moto = self._require_moto()
        with contextlib.suppress(TuyaIpcP2pError):
            await moto.async_send_sig_query()
        await moto.async_send_offer(
            offer.sdp,
            self._config.ice_servers_as_json(),
            trace_id,
            token.as_json(),
            self._config.log_config_as_json(),
        )

    async def _async_gather_candidates(self, ice_password: str) -> None:
        """Bind the ICE socket and trickle the host candidate it listens on."""
        self._ice = IceResponder(ice_password, self._on_local_candidate)
        await self._ice.async_gather()

    async def _async_await_answer(self) -> SdpAnswer:
        """Wait for the device's answer, or fail the session."""
        try:
            async with asyncio.timeout(_ANSWER_TIMEOUT_SECONDS):
                return await asyncio.shield(self._answer)
        except TimeoutError as exception:
            raise TuyaIpcP2pSessionError(
                "Failed to start the session: the device sent no answer"
            ) from exception

    async def _async_dial_relay(
        self, token: RelayToken, media_key: bytes
    ) -> RelaySession:
        """
        Connect the relay, retrying while the device settles.

        The device joins the rendezvous only once it has processed the offer,
        so the first attempts legitimately find nobody there.
        """
        signer = HandshakeSigner(
            credential=token.credential,
            expire_timestamp=token.expire_timestamp,
            device_id=self._config.device_id,
            session_id=token.session_id,
            uid=self._uid,
        )
        host, port = token.endpoint
        LOGGER.debug("Connecting the relay %s:%s", host, port)
        last_error: Exception | None = None
        for attempt in range(1, _RELAY_DIAL_ATTEMPTS + 1):
            if self._ended.done():
                raise TuyaIpcP2pSessionError(
                    "Failed to connect the relay: the session ended while dialling"
                )
            relay = RelaySession(
                token,
                signer,
                self._config.device_id,
                self._uid,
                media_key,
                self._on_relay_message,
            )
            try:
                await relay.async_connect()
            except TuyaIpcP2pError as exception:
                last_error = exception
                LOGGER.debug("Relay attempt %s failed: %s", attempt, exception)
                await relay.async_close()
                await asyncio.sleep(_RELAY_DIAL_BACKOFF_SECONDS)
                continue
            return relay
        raise TuyaIpcP2pSessionError(f"Failed to connect the relay: {last_error}")

    def _tunnel_signaling(
        self, offer: SdpOffer, trace_id: str, token: RelayToken
    ) -> None:
        """
        Send the relay's copy of the offer and the candidates gathered so far.

        This is what binds the relay connection to the media session; without
        it the device joins the rendezvous and never starts streaming.
        """
        relay = self._require_relay()
        ice_servers = self._config.ice_servers_as_json()
        log_config = self._config.log_config_as_json()
        tcp_token: JsonValue = token.as_json()
        relay.send_tunnel_frame(
            offer.aes_key,
            relay_offer_frame(
                self._uid,
                self._config.device_id,
                offer.session_id,
                trace_id,
                offer.sdp,
                ice_servers,
                tcp_token,
                log_config,
            ),
        )
        for candidate in self._candidates:
            relay.send_tunnel_frame(
                offer.aes_key,
                relay_candidate_frame(
                    self._uid,
                    self._config.device_id,
                    offer.session_id,
                    trace_id,
                    candidate,
                ),
            )
        LOGGER.debug("Tunnelled the offer and %s candidates", len(self._candidates))

    def _send_channel_zero(self, send_key: bytes, receive_key: bytes) -> None:
        """Authenticate on channel 0 and send the start burst."""
        relay = self._require_relay()
        credential = auth_credential(
            self._config.device_password, self._config.local_key
        )
        relay.control.set_message_handler(
            lambda record: self._on_control_record(record, receive_key)
        )
        for packet in start_sequence(credential):
            relay.control.send(encrypt_record(send_key, packet))

    async def async_start_audio_talk(self) -> None:
        """Start talkback on this already-open camera session.

        This mirrors the APK's ``startAudioTalk`` command and does not create a
        second relay or camera session. Microphone frames follow on conversation
        2 after the channel-0 start command.
        """
        if self._stage != "receiving_video":
            raise TuyaIpcP2pSessionError(
                "Failed to start talkback: the live camera session is not ready"
            )
        if self._audio_talk_active:
            raise TuyaIpcP2pSessionError("Talkback is already active")
        relay = self._require_relay()
        relay.control.send(
            encrypt_record(self._send_key, build_audio_talk_start(session_index=0))
        )
        self._audio_talk_buffer.clear()
        self._audio_talk_timestamp_ms = int(time.monotonic() * 1000) & 0xFFFFFFFF
        self._audio_talk_active = True
        LOGGER.debug("Started microphone uplink on the existing P2P session")

    async def async_send_audio_talk_data(self, pcm: bytes) -> None:
        """Send PCM16 microphone bytes over the active session's audio channel."""
        if not self._audio_talk_active:
            raise TuyaIpcP2pSessionError("Talkback is not active")
        if not pcm or len(pcm) > 8192 or len(pcm) % 2:
            raise ValueError("Talkback input must be 1-8192 even PCM bytes")
        relay = self._require_relay()
        self._audio_talk_buffer.extend(pcm)
        while len(self._audio_talk_buffer) >= AUDIO_TALK_CHUNK_BYTES:
            chunk = bytes(self._audio_talk_buffer[:AUDIO_TALK_CHUNK_BYTES])
            del self._audio_talk_buffer[:AUDIO_TALK_CHUNK_BYTES]
            timestamp_ms = self._audio_talk_timestamp_ms
            if timestamp_ms is None:
                timestamp_ms = int(time.monotonic() * 1000) & 0xFFFFFFFF
            record = build_audio_talk_record(chunk, timestamp_ms=timestamp_ms)
            self._audio_talk_timestamp_ms = (timestamp_ms + 10) & 0xFFFFFFFF
            relay.audio.send(encrypt_record(self._send_key, record))

    async def async_stop_audio_talk(self) -> None:
        """Stop microphone uplink while leaving the video session untouched."""
        if not self._audio_talk_active:
            return
        self._audio_talk_active = False
        self._audio_talk_buffer.clear()
        self._audio_talk_timestamp_ms = None
        relay = self._relay
        if relay is not None:
            relay.control.send(
                encrypt_record(self._send_key, build_audio_talk_stop(session_index=0))
            )
        LOGGER.debug("Stopped microphone uplink on the existing P2P session")

    def _on_control_record(self, record: bytes, receive_key: bytes) -> None:
        """Drain the device's control replies so the conversation keeps acknowledging."""
        try:
            packet = parse_control(decrypt_record(receive_key, record))
        except TuyaIpcP2pError:
            return
        if packet is not None:
            summary: ControlReplySummary = {
                "type": packet.type,
                "flag": packet.flag,
                "sub_command": packet.sub_command,
                "payload_length": len(packet.payload),
                "audio_fields": audio_metadata_from_control_payload(packet.payload),
            }
            self._control_reply_summaries.append(summary)
            LOGGER.debug(
                "Channel-0 reply type=0x%x flag=%s sub=0x%x payload=%s audio=%s",
                packet.type,
                packet.flag,
                packet.sub_command,
                len(packet.payload),
                summary["audio_fields"],
            )

    def _on_relay_message(self, conversation: int, record: bytes) -> None:
        """Decrypt channel messages and depacketize HEVC from video channel 1."""
        if conversation not in (1, 2):
            return
        if conversation == 1:
            self._media_records += 1
        try:
            plaintext = decrypt_record(self._answer_key, record)
        except TuyaIpcP2pError:
            if conversation == 1:
                self._media_decrypt_failures += 1
            else:
                self._audio_decrypt_failures += 1
            return
        if is_control(plaintext):
            if conversation == 1:
                self._control_records += 1
            return
        if conversation == 2:
            self._audio_records += 1
            self._audio_record_bytes += len(plaintext)
            self._audio_record_sizes.append(len(plaintext))
            if self._audio_records == 1:
                LOGGER.debug(
                    "First decrypted audio-conversation record (%s bytes)",
                    len(plaintext),
                )
            if self._on_audio_record is not None:
                self._on_audio_record(plaintext)
            return
        if conversation != 1:
            return
        for access_unit in self._depacketizer.feed(plaintext):
            self._access_units += 1
            if self._access_units == 1:
                LOGGER.debug("First HEVC access unit received")
            self._on_access_unit(access_unit)

    def _on_answer(self, sdp: str) -> None:
        """Resolve the answer the start sequence is waiting on."""
        if self._answer.done():
            return
        try:
            self._answer.set_result(parse_answer(sdp))
        except TuyaIpcP2pError as exception:
            self._answer.set_exception(exception)

    def _on_remote_candidate(self, candidate: str) -> None:
        """Note a device candidate; the controlled role never checks against it."""
        LOGGER.debug("Device candidate: %s", candidate.strip())

    def _on_local_candidate(self, candidate: str) -> None:
        """Publish one gathered candidate and keep it for the relay tunnel."""
        self._candidates.append(candidate)
        moto = self._moto
        if moto is None:
            return
        task = asyncio.create_task(self._async_send_candidate(moto, candidate))
        self._candidate_tasks.add(task)
        task.add_done_callback(self._candidate_tasks.discard)

    async def _async_send_candidate(self, moto: MotoClient, candidate: str) -> None:
        """Trickle one candidate, tolerating a broker that has already gone."""
        with contextlib.suppress(TuyaIpcP2pError):
            await moto.async_send_candidate(candidate)

    def _on_device_disconnect(self, close_reason: int) -> None:
        """End the session because the device refused or dropped it."""
        self._stage = "device_disconnected"
        if not self._answer.done():
            message = f"Failed to start the session: the device refused it (close_reason={close_reason})"
            # A busy reply is worth telling apart: on its own it is ordinary,
            # and in a long run it is the device having stopped answering.
            error = (
                TuyaIpcP2pDeviceBusyError(message)
                if close_reason == CLOSE_REASON_BUSY
                else TuyaIpcP2pSessionError(message)
            )
            self._answer.set_exception(error)
        self._finish(f"device disconnect, close_reason={close_reason}")

    def _on_relay_closed(self, error: Exception | None) -> None:
        """End the session because its relay connection went away."""
        self._stage = "relay_closed"
        self._finish(f"relay closed: {error}" if error else "relay closed")

    def _finish(self, reason: str) -> None:
        """Record why the session ended, once."""
        if not self._ended.done():
            self._ended.set_result(reason)

    async def async_wait_closed(self) -> str:
        """Wait until the session ends and return why."""
        return await asyncio.shield(self._ended)

    def _require_moto(self) -> MotoClient:
        """Return the signaling client, or fail loudly if the order was broken."""
        if self._moto is None:
            raise TuyaIpcP2pSessionError(
                "Failed to publish: the session has no signaling client"
            )
        return self._moto

    def _require_relay(self) -> RelaySession:
        """Return the relay session, or fail loudly if the order was broken."""
        if self._relay is None:
            raise TuyaIpcP2pSessionError("Failed to send: the session has no relay")
        return self._relay

    async def async_close(self) -> None:
        """
        Tear the session down and release the device.

        The disconnect is what lets the device drop its own session; without it
        it holds the session and refuses the next offer until its timer fires.
        """
        if self._closing:
            return
        with contextlib.suppress(Exception):
            await self.async_stop_audio_talk()
        self._closing = True
        self._stage = "closed"
        self._finish("closed")
        for task in list(self._candidate_tasks):
            task.cancel()
        self._candidate_tasks.clear()
        if not self._answer.done():
            self._answer.cancel()
        if self._ice is not None:
            self._ice.close()
            self._ice = None
        if self._relay is not None:
            await self._relay.async_close()
            self._relay = None
        moto = self._moto
        self._moto = None
        if moto is not None:
            with contextlib.suppress(TuyaIpcP2pError):
                await moto.async_send_disconnect()
            await asyncio.sleep(_DISCONNECT_GRACE_SECONDS)
            await moto.async_close()
