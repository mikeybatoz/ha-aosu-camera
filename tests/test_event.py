from __future__ import annotations

import pytest

from custom_components.tuya_ipc_p2p.event import _is_ring_event


@pytest.mark.parametrize(
    ("event_types", "expected"),
    [
        (("doorbell_press",), True),
        (("button press",), True),
        (("motion",), False),
        (("person", "motion"), False),
        ((), False),
    ],
)
def test_only_explicit_doorbell_labels_are_ring_events(event_types, expected):
    assert _is_ring_event(event_types) is expected
