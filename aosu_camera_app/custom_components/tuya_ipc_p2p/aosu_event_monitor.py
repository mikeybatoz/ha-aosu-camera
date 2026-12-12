"""Battery-friendly AOSU cloud event polling for motion automations."""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from contextlib import suppress
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from .const import LOGGER
from .tuya_ipc_p2p_sdk.aosu_cloud import AosuMotionEvent

if TYPE_CHECKING:
    from collections.abc import Callable

    from homeassistant.helpers.storage import Store

    from .api import TuyaIpcP2pApiClient

_POLL_INTERVAL_SECONDS = 30
_MAX_RETRY_SECONDS = 15 * 60
_MOTION_HOLD_SECONDS = 60
_EVENT_LOOKBACK_MS = 5 * 60 * 1000
_MAX_SEEN_EVENTS = 1000
_MAX_RECENT_EVENTS = 100
_EXPOSED_RECENT_EVENTS = 20


class AosuCloudEventMonitor:
    """Poll event metadata without waking or holding a P2P video session."""

    def __init__(  # noqa: PLR0913 -- timing and storage dependencies are injectable.
        self,
        client: TuyaIpcP2pApiClient,
        serial_number: str,
        *,
        poll_interval: float = _POLL_INTERVAL_SECONDS,
        hold_seconds: float = _MOTION_HOLD_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
        store: Store[dict[str, object]] | None = None,
    ) -> None:
        """Bind one AOSU serial to the account API and motion state."""
        self._client = client
        self._serial_number = serial_number
        self._poll_interval = poll_interval
        self._hold_seconds = hold_seconds
        self._clock = clock
        self._wall_clock = wall_clock
        self._store = store
        self._started_at_ms = int(wall_clock() * 1000)
        self._seen_events: OrderedDict[str, None] = OrderedDict()
        self._recent_events: OrderedDict[str, AosuMotionEvent] = OrderedDict()
        self._motion_until = 0.0
        self._last_event_at: str | None = None
        self._last_event_type: str | None = None
        self._last_event_time_ms: int | None = None
        self._last_success_at = 0.0
        self._retry_delay = self._poll_interval
        self._listeners: list[Callable[[], None]] = []
        self._event_listeners: list[Callable[[AosuMotionEvent], None]] = []
        self._task: asyncio.Task[None] | None = None
        self._closed = False
        self._last_notified_state: tuple[bool, bool, str | None, str | None] | None = (
            None
        )

    @property
    def motion_detected(self) -> bool:
        """Whether a recent camera-native cloud activity event is active."""
        return self._clock() < self._motion_until

    @property
    def available(self) -> bool:
        """Whether the event API has answered recently enough to trust its state."""
        return bool(
            self._last_success_at
            and self._clock() - self._last_success_at <= self._poll_interval * 3
        )

    @property
    def last_event_at(self) -> str | None:
        """Return the timestamp of the most recently accepted motion event."""
        return self._last_event_at

    @property
    def last_event_type(self) -> str | None:
        """Return the latest event type, if AOSU provided one."""
        return self._last_event_type

    @property
    def recent_events(self) -> list[dict[str, object]]:
        """Return a small, recorder-safe view of persistent event metadata."""
        return [
            {
                "event_id": event.event_id,
                "event_time": datetime.fromtimestamp(
                    event.event_time_ms / 1000, tz=UTC
                ).isoformat(),
                "event_time_ms": event.event_time_ms,
                "event_types": list(event.event_types),
            }
            for event in sorted(
                self._recent_events.values(),
                key=lambda item: item.event_time_ms,
                reverse=True,
            )
        ][:_EXPOSED_RECENT_EVENTS]

    def add_state_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Register an observer and return its removal callback."""
        self._listeners.append(listener)

        def remove() -> None:
            with suppress(ValueError):
                self._listeners.remove(listener)

        return remove

    def add_event_listener(
        self, listener: Callable[[AosuMotionEvent], None]
    ) -> Callable[[], None]:
        """Register a callback for each newly indexed camera activity event."""
        self._event_listeners.append(listener)

        def remove() -> None:
            with suppress(ValueError):
                self._event_listeners.remove(listener)

        return remove

    def async_start(self) -> None:
        """Start the account-level poller; this does not start a camera stream."""
        if self._task is None:
            self._closed = False
            self._task = asyncio.create_task(
                self._async_run(), name="aosu-event-monitor"
            )

    async def async_close(self) -> None:
        """Stop polling during integration unload."""
        self._closed = True
        task = self._task
        self._task = None
        if task is not None:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    async def _async_run(self) -> None:
        """Poll recent events and publish state changes without leaking errors."""
        await self._async_restore_history()
        initialized = False
        while not self._closed:
            old_state = self._state_signature()
            next_delay = self._poll_interval
            try:
                now_ms = int(self._wall_clock() * 1000)
                events = await self._client.async_get_aosu_motion_events(
                    self._serial_number,
                    max(0, now_ms - _EVENT_LOOKBACK_MS),
                    now_ms + 5000,
                )
                self._last_success_at = self._clock()
                self._retry_delay = self._poll_interval
                if initialized:
                    changed = self._consume_new_events(events)
                else:
                    changed = self._prime_seen_events(events)
                    initialized = True
                if changed:
                    await self._async_save_history()
            except asyncio.CancelledError:
                raise
            except Exception as exception:  # noqa: BLE001
                next_delay = self._retry_delay
                self._retry_delay = min(_MAX_RETRY_SECONDS, self._retry_delay * 2)
                LOGGER.debug(
                    "AOSU event poll failed for configured camera (%s)",
                    type(exception).__name__,
                )
            self._notify_if_changed(old_state)
            await asyncio.sleep(next_delay)

    def _prime_seen_events(self, events: list[AosuMotionEvent]) -> bool:
        """Establish a baseline so old cloud history does not fire on startup."""
        changed = False
        for event in sorted(events, key=lambda item: item.event_time_ms):
            changed = self._remember(event) or changed
            self._set_last_event(event)
        return changed

    def _consume_new_events(self, events: list[AosuMotionEvent]) -> bool:
        """Turn newly indexed camera activity into a held Home Assistant state."""
        changed = False
        for event in sorted(events, key=lambda item: item.event_time_ms):
            is_new = event.event_id not in self._seen_events
            changed = self._remember(event) or changed
            self._set_last_event(event)
            if (
                not is_new
                or event.serial_number != self._serial_number
                or event.event_time_ms < self._started_at_ms - 90_000
            ):
                continue
            self._motion_until = self._clock() + self._hold_seconds
            for listener in tuple(self._event_listeners):
                try:
                    listener(event)
                except Exception as exception:  # noqa: BLE001
                    LOGGER.debug(
                        "AOSU event listener failed (%s)", type(exception).__name__
                    )
        return changed

    def _set_last_event(self, event: AosuMotionEvent) -> None:
        """Update the latest-event attributes without changing motion state."""
        if event.serial_number != self._serial_number:
            return
        if (
            self._last_event_time_ms is not None
            and event.event_time_ms < self._last_event_time_ms
        ):
            return
        self._last_event_time_ms = event.event_time_ms
        self._last_event_at = datetime.fromtimestamp(
            event.event_time_ms / 1000, tz=UTC
        ).isoformat()
        self._last_event_type = event.event_types[0] if event.event_types else None

    def _remember(self, event: AosuMotionEvent) -> bool:
        """Keep bounded dedupe and timeline records; return if history changed."""
        if event.serial_number != self._serial_number:
            return False
        self._seen_events.setdefault(event.event_id, None)
        if event.event_id in self._recent_events:
            self._trim_history()
            return False
        self._recent_events[event.event_id] = event
        self._trim_history()
        return True

    async def _async_restore_history(self) -> None:
        """Restore persisted metadata without replaying old activity events."""
        if self._store is None:
            return
        try:
            data = await self._store.async_load()
        except Exception as exception:  # noqa: BLE001
            LOGGER.debug(
                "Could not restore AOSU event history (%s)",
                type(exception).__name__,
            )
            return
        if not isinstance(data, dict):
            return
        self._restore_seen_ids(data.get("seen_ids"))
        self._restore_event_records(data.get("events"))

    def _restore_seen_ids(self, value: object) -> None:
        """Restore the bounded de-duplication set from Home Assistant storage."""
        if not isinstance(value, list):
            return
        for event_id in value:
            if isinstance(event_id, str) and event_id:
                self._seen_events[event_id] = None
        self._trim_history()

    def _restore_event_records(self, value: object) -> None:
        """Restore validated event metadata from the saved history list."""
        if not isinstance(value, list):
            return
        for record in value:
            event = self._event_from_storage_record(record)
            if event is None:
                continue
            self._remember(event)
            self._set_last_event(event)

    def _event_from_storage_record(self, value: object) -> AosuMotionEvent | None:
        """Decode one stored record, rejecting data from another camera."""
        if not isinstance(value, dict):
            return None
        serial = value.get("serial_number")
        event_id = value.get("event_id")
        event_time_ms = value.get("event_time_ms")
        event_types = value.get("event_types", [])
        if (
            serial != self._serial_number
            or not isinstance(event_id, str)
            or not event_id
            or not isinstance(event_time_ms, int)
            or isinstance(event_time_ms, bool)
            or not isinstance(event_types, list)
            or not all(isinstance(item, str) for item in event_types)
        ):
            return None
        return AosuMotionEvent(
            serial_number=serial,
            event_id=event_id,
            event_time_ms=event_time_ms,
            event_types=tuple(event_types),
        )

    def _trim_history(self) -> None:
        """Keep the persistent duplicate set and timeline bounded."""
        while len(self._seen_events) > _MAX_SEEN_EVENTS:
            self._seen_events.pop(next(iter(self._seen_events)))
        while len(self._recent_events) > _MAX_RECENT_EVENTS:
            oldest_event_id = min(
                self._recent_events,
                key=lambda event_id: self._recent_events[event_id].event_time_ms,
            )
            self._recent_events.pop(oldest_event_id)

    async def _async_save_history(self) -> None:
        """Persist only bounded event IDs and metadata, never media or tokens."""
        if self._store is None:
            return
        data: dict[str, object] = {
            "seen_ids": list(self._seen_events),
            "events": [
                {
                    "serial_number": event.serial_number,
                    "event_id": event.event_id,
                    "event_time_ms": event.event_time_ms,
                    "event_types": list(event.event_types),
                }
                for event in self._recent_events.values()
            ],
        }
        try:
            await self._store.async_save(data)
        except Exception as exception:  # noqa: BLE001
            LOGGER.debug(
                "Could not persist AOSU event history (%s)",
                type(exception).__name__,
            )

    def _state_signature(self) -> tuple[bool, bool, str | None, str | None]:
        """Return the fields entities publish for this event source."""
        return (
            self.available,
            self.motion_detected,
            self._last_event_at,
            self._last_event_type,
        )

    def _notify_if_changed(
        self, old_state: tuple[bool, bool, str | None, str | None]
    ) -> None:
        """Notify entities on availability or motion edges."""
        new_state = self._state_signature()
        if new_state == old_state and new_state == self._last_notified_state:
            return
        self._last_notified_state = new_state
        for listener in tuple(self._listeners):
            try:
                listener()
            except Exception as exception:  # noqa: BLE001
                LOGGER.debug(
                    "AOSU event state listener failed (%s)",
                    type(exception).__name__,
                )
