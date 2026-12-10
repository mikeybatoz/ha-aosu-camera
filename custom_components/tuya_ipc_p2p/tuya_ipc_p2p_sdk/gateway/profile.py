"""Gateway application identity profiles.

The AOSU-linked Tuya account flow must use the identity provisioned to the
AOSU app. Its signing key is installed as a private runtime file; it is never
part of a Home Assistant config entry or diagnostics.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..const import (
    APP_VERSION,
    CH_KEY,
    CLIENT_ID,
    CLIENT_ID_SALT,
    COMPOSITE_KEY,
    PACKAGE_NAME,
    PARTNER_IDENTITY,
    SDK_VERSION,
    TTID,
)

DEFAULT_AOSU_PROFILE_PATH = Path("/config/.aosu_tuya_profile.json")
BUNDLED_AOSU_PROFILE_PATH = Path(__file__).with_name(".aosu_tuya_profile.json")
PROFILE_PATH_ENV = "AOSU_TUYA_PROFILE_PATH"


@dataclass(frozen=True, slots=True)
class GatewayProfile:
    """The non-ephemeral app identity used to sign gateway and MQTT calls."""

    package_name: str
    client_id: str
    ch_key: str
    app_version: str
    sdk_version: str
    ttid: str
    signing_key: str
    client_id_salt: str = CLIENT_ID_SALT
    partner_identity: str = PARTNER_IDENTITY


GENERIC_GATEWAY_PROFILE = GatewayProfile(
    package_name=PACKAGE_NAME,
    client_id=CLIENT_ID,
    ch_key=CH_KEY,
    app_version=APP_VERSION,
    sdk_version=SDK_VERSION,
    ttid=TTID,
    signing_key=COMPOSITE_KEY,
)


class GatewayProfileError(ValueError):
    """Raised when an AOSU gateway profile is missing or malformed."""


def aosu_profile_path() -> Path:
    """Select an explicit, packaged, or private Home Assistant profile.

    A release can carry the maintainer-provisioned profile derived from its
    matching AOSU APK. End users then sign in with their own AOSU account; they
    do not need to provide or run the APK. A private /config profile takes
    precedence so existing installations can keep their locally provisioned
    profile while upgrading.
    """

    configured_path = os.environ.get(PROFILE_PATH_ENV)
    if configured_path:
        return Path(configured_path)
    if DEFAULT_AOSU_PROFILE_PATH.is_file():
        return DEFAULT_AOSU_PROFILE_PATH
    if BUNDLED_AOSU_PROFILE_PATH.is_file():
        return BUNDLED_AOSU_PROFILE_PATH
    return DEFAULT_AOSU_PROFILE_PATH


def load_aosu_gateway_profile(path: Path | None = None) -> GatewayProfile:
    """Load the AOSU app profile without logging any profile values."""

    profile_path = path or aosu_profile_path()
    try:
        raw: Any = json.loads(profile_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exception:
        raise GatewayProfileError(
            "The AOSU gateway profile is unavailable or invalid"
        ) from exception

    if not isinstance(raw, dict) or raw.get("schema") != 1:
        raise GatewayProfileError("The AOSU gateway profile has an unsupported schema")

    required = (
        "package_name",
        "client_id",
        "ch_key",
        "app_version",
        "sdk_version",
        "ttid",
        "signing_key",
    )
    values: dict[str, str] = {}
    for name in required:
        value = raw.get(name)
        if not isinstance(value, str) or not value or len(value) > 1024:
            raise GatewayProfileError(
                "The AOSU gateway profile is missing a required field"
            )
        values[name] = value

    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,160}", values["package_name"]):
        raise GatewayProfileError("The AOSU gateway profile package name is invalid")
    if not re.fullmatch(r"[A-Za-z0-9_-]{4,160}", values["client_id"]):
        raise GatewayProfileError("The AOSU gateway profile client ID is invalid")
    if not re.fullmatch(r"[A-Fa-f0-9]{8,128}", values["ch_key"]):
        raise GatewayProfileError("The AOSU gateway profile channel key is invalid")
    if len(values["signing_key"]) < 16:
        raise GatewayProfileError("The AOSU gateway signing key is invalid")

    client_id_salt = raw.get("client_id_salt", CLIENT_ID_SALT)
    partner_identity = raw.get("partner_identity", PARTNER_IDENTITY)
    if not isinstance(client_id_salt, str) or not isinstance(partner_identity, str):
        raise GatewayProfileError("The AOSU gateway profile is malformed")

    return GatewayProfile(
        **values,
        client_id_salt=client_id_salt,
        partner_identity=partner_identity,
    )
