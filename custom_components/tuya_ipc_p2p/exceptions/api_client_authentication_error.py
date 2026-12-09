"""Authentication error raised by the API client."""

from __future__ import annotations

import re

from .api_client_error import TuyaIpcP2pApiClientError

_SAFE_GATEWAY_CODE = re.compile(r"[A-Za-z0-9_]{1,64}\Z")


class TuyaIpcP2pApiClientAuthenticationError(
    TuyaIpcP2pApiClientError,
):
    """Exception to indicate an authentication error."""

    def __init__(self, message: str, *, gateway_code: str | None = None) -> None:
        """Keep only a safe gateway code; never retain a response body."""
        super().__init__(message)
        self.gateway_code = (
            gateway_code
            if isinstance(gateway_code, str)
            and _SAFE_GATEWAY_CODE.fullmatch(gateway_code)
            else None
        )
