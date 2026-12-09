"""Typed shape of the credentials a config flow step collects."""

from __future__ import annotations

from typing import NotRequired, TypedDict


class TuyaIpcP2pCredentials(TypedDict):
    """What the user types into the account form."""

    account: str
    password: str
    country_code: str
    region: str
    login_with_uid: bool
    client_identity_json: NotRequired[str]
