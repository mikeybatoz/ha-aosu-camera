"""One device on the account."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class TuyaDevice:
    """
    A device as the account's device list describes it.

    ``local_key`` is needed by the streaming path to key signaling payloads
    and the channel-0 credential. Account accessories that only support cloud
    datapoints may not have a local key.
    """

    device_id: str
    name: str
    category: str
    local_key: str
    product_id: str | None = None
    online: bool = True
    cp_device_id: str | None = None
