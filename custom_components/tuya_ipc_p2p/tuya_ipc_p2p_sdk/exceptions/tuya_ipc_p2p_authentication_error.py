"""Error raised when the account credentials are rejected."""

from __future__ import annotations

import re

from .tuya_ipc_p2p_error import TuyaIpcP2pError

_SAFE_GATEWAY_CODE = re.compile(r"[A-Za-z0-9_]{1,64}\Z")


class TuyaIpcP2pAuthenticationError(TuyaIpcP2pError):
    """The email, the password or the country code do not identify an account."""

    def __init__(self, message: str, *, gateway_code: str | None = None) -> None:
        """Keep a safe gateway code without retaining its response message."""
        super().__init__(message)
        self.gateway_code = (
            gateway_code
            if isinstance(gateway_code, str)
            and _SAFE_GATEWAY_CODE.fullmatch(gateway_code)
            else None
        )
