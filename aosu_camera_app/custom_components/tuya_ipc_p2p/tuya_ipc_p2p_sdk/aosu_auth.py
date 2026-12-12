"""AOSU account login used to obtain the linked Tuya account name."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import ipaddress
import re
import socket
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import aiohttp
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from .exceptions import (
    TuyaIpcP2pAuthenticationError,
    TuyaIpcP2pConnectionError,
    TuyaIpcP2pError,
)

# The 16-byte constant passed as both key and IV by
# SecurityJni.nativeEncryptP in libglazero-security.so.
_PASSWORD_KEY = bytes.fromhex("505a523172796955684a6c6f576f5264")
_TIMEOUT_SECONDS = 20
_AOSU_HOSTS = {"us": "https://api-us.aosulife.com"}
# The AOSU APK country table stores country abbreviation (a), calling code (c),
# and service region (r) separately. United States is US / 1 / US. AZ is the
# country abbreviation for Azerbaijan, not the US service region.
_AOSU_LOGIN_REGIONS = {"us": "US"}
_AOSU_APP_ID = "com.glazero.android"
_AOSU_PID = "glazero"
_AOSU_BUILD_TYPE = "release"
_AOSU_CHANNEL = "appstore"
# This app-level request-signing material is present in the inspected APK.
_AOSU_SIGNING_SUFFIX = "&sM&GGlUCSXjZqQNxmkdU^scUs**0R@C"
_AOSU_DEVICE_ID = uuid.uuid4().hex
_NETWORK_HEADER_RE = re.compile(
    r"\{vpn=(?:true|false), wifi=(?:true|false)(?:/(?:\d{1,3}\.){3}\d{1,3}|null), "
    r"available=(?:true|false)\}"
)


def _format_network_header(
    *, vpn: bool, wifi: bool, ipv4: str | None, available: bool
) -> str:
    """Match the Android LinkedHashMap.toString() network header shape."""
    address = f"/{ipv4}" if wifi and ipv4 else "null"
    return (
        f"{{vpn={str(vpn).lower()}, wifi={str(wifi).lower()}{address}, "
        f"available={str(available).lower()}}}"
    )


def _linux_network_header() -> str | None:
    """Build the observed network-header shape from the HA host's Linux route.

    Android computes these values from ConnectivityManager. On a headless Linux
    host, the default-route interface is the closest available equivalent.
    The `available` bit therefore means a default route is configured; AOSU's
    API response remains the definitive reachability check.
    """
    route_file = Path("/proc/net/route")
    try:
        routes = route_file.read_text(encoding="ascii").splitlines()[1:]
    except OSError:
        return None

    candidates: list[tuple[int, str]] = []
    for row in routes:
        fields = row.split()
        if len(fields) < 4 or fields[1] != "00000000":
            continue
        try:
            flags = int(fields[3], 16)
            metric = int(fields[6]) if len(fields) > 6 else 0
        except ValueError:
            continue
        if flags & 1:
            candidates.append((metric, fields[0]))
    interface = min(candidates)[1] if candidates else None
    if interface is None:
        return _format_network_header(vpn=False, wifi=False, ipv4=None, available=False)

    interface_path = Path("/sys/class/net") / interface
    try:
        interface_names = [name for _index, name in socket.if_nameindex()]
    except OSError:
        interface_names = [interface]

    vpn_prefixes = ("tun", "tap", "ppp", "wg", "utun", "tailscale", "zt")
    vpn = False
    for name in interface_names:
        if not name.startswith(vpn_prefixes):
            continue
        try:
            state = (
                (Path("/sys/class/net") / name / "operstate")
                .read_text(encoding="ascii", errors="ignore")
                .strip()
            )
        except OSError:
            continue
        if state in {"up", "unknown"}:
            vpn = True
            break
    wifi = (interface_path / "wireless").exists() or interface.startswith(
        ("wlan", "wlp", "wifi")
    )
    ipv4: str | None = None
    if wifi:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                # UDP connect selects a local route; it does not send a packet.
                probe.connect(("1.1.1.1", 443))
                candidate = probe.getsockname()[0]
            ipaddress.IPv4Address(candidate)
            ipv4 = candidate
        except (OSError, ValueError) as _exception:
            pass
    return _format_network_header(vpn=vpn, wifi=wifi, ipv4=ipv4, available=True)


@dataclass(frozen=True, slots=True)
class AosuLogin:
    """AOSU account session; Tuya linkage is optional for AOSU playback."""

    tuya_username: str | None
    country_code: str
    uid: str = field(default="", repr=False)
    sid: str = field(default="", repr=False)


@dataclass(frozen=True, slots=True)
class AosuCredentials:
    """AOSU login inputs; keep the password out of repr and logs."""

    email: str
    password: str = field(repr=False)
    country_code: str
    region: str
    client_identity: AosuClientIdentity | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class AosuClientIdentity:
    """Persistent client/device identity for AOSU requests, not auth credentials."""

    fingerprint: str = field(repr=False)
    device_ids: tuple[str, ...] = field(repr=False)
    selected_device_id: str = field(repr=False)
    brand: str = ""
    model: str = ""
    android_sdk: int | None = None
    app_version: str = ""
    timezone_id: str = ""
    network_header: str = field(default="", repr=False)
    fingerprint_source: str = ""
    camera_model: str = ""
    camera_serial: str = ""
    camera_mac: str = ""
    camera_ipv4: str = ""

    def to_handoff(self) -> dict[str, Any]:
        """Return the minimal persistent identity profile needed after restart.

        Network details and physical-device inventory are deliberately omitted:
        the host should construct its own current network header, and the user
        selects a camera separately in Home Assistant.
        """
        metadata: dict[str, Any] = {
            "brand": self.brand,
            "model": self.model,
            "app_version": self.app_version,
            "timezone_id": self.timezone_id,
        }
        if self.android_sdk is not None:
            metadata["sdk_int"] = self.android_sdk
        return {
            "schema_version": 1,
            "package": _AOSU_APP_ID,
            "fingerprint": self.fingerprint,
            "device_ids": list(self.device_ids),
            "selected_device_id": self.selected_device_id,
            "fingerprint_source": self.fingerprint_source,
            "metadata": metadata,
        }

    @classmethod
    def from_handoff(cls, value: dict[str, Any]) -> AosuClientIdentity:
        """Validate a one-time handoff document without exposing its values."""
        if value.get("package") != _AOSU_APP_ID or value.get("schema_version") != 1:
            raise ValueError("Unsupported AOSU identity handoff")
        fingerprint = value.get("fingerprint")
        raw_ids = value.get("device_ids")
        selected = value.get("selected_device_id")
        if (
            not isinstance(fingerprint, str)
            or not 8 <= len(fingerprint) <= 128
            or not all(
                ch.isascii() and (ch.isalnum() or ch in "._:-") for ch in fingerprint
            )
            or not isinstance(raw_ids, list)
            or not raw_ids
            or not isinstance(selected, str)
        ):
            raise ValueError("AOSU identity handoff is incomplete")
        device_ids = tuple(
            dict.fromkeys(
                item.strip()
                for item in raw_ids
                if isinstance(item, str) and item.strip()
            )
        )
        if selected not in device_ids:
            raise ValueError("Selected AOSU device is not in the captured inventory")
        metadata = value.get("metadata")
        if not isinstance(metadata, dict):
            metadata = {}
        physical = value.get("physical_device")
        if not isinstance(physical, dict):
            physical = {}
        sdk = metadata.get("sdk_int")
        network_header = str(metadata.get("network_header") or "")
        if network_header and not _NETWORK_HEADER_RE.fullmatch(network_header):
            raise ValueError("AOSU network header has an unsupported shape")
        return cls(
            fingerprint=fingerprint,
            device_ids=device_ids,
            selected_device_id=selected,
            brand=str(metadata.get("brand") or ""),
            model=str(metadata.get("model") or ""),
            android_sdk=sdk if isinstance(sdk, int) else None,
            app_version=str(metadata.get("app_version") or ""),
            timezone_id=str(metadata.get("timezone_id") or ""),
            network_header=network_header,
            fingerprint_source=str(value.get("fingerprint_source") or ""),
            camera_model=str(physical.get("model") or ""),
            camera_serial=str(physical.get("serial") or ""),
            camera_mac=str(physical.get("mac_address") or ""),
            camera_ipv4=str(physical.get("last_known_ipv4") or ""),
        )

    @classmethod
    def from_handoff_file(cls, path: str | Path) -> AosuClientIdentity:
        """Load and validate the local one-time handoff JSON file."""
        try:
            value = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError("Could not read the AOSU identity handoff") from error
        if not isinstance(value, dict):
            raise ValueError("AOSU identity handoff must be a JSON object")
        return cls.from_handoff(value)


class AosuLoginError(TuyaIpcP2pAuthenticationError):
    """An AOSU first-stage authentication or response error."""


class AosuConnectionError(TuyaIpcP2pConnectionError):
    """A failure to reach the AOSU login service."""


class AosuConfigurationError(TuyaIpcP2pError):
    """An unsupported local region or country-code setting."""


def normalize_country_code(country_code: str) -> str:
    """Normalize a calling code for the AOSU/Tuya APIs (``+1`` becomes ``1``)."""
    value = country_code.strip()
    if value.startswith("+"):
        value = value[1:]
    if not value.isdigit():
        raise AosuConfigurationError(
            "Country code must be a calling code such as 1, without a plus sign"
        )
    return value


def _encrypt_password(password: str) -> str:
    """Mirror nativeEncryptP: AES-128-CBC, PKCS7, same fixed key and IV, Base64."""
    plain = password.encode("utf-8")
    padding = 16 - len(plain) % 16
    padded = plain + bytes([padding]) * padding
    encryptor = Cipher(
        algorithms.AES(_PASSWORD_KEY), modes.CBC(_PASSWORD_KEY)
    ).encryptor()
    ciphertext = encryptor.update(padded) + encryptor.finalize()
    return base64.b64encode(ciphertext).decode("ascii")


def _request_metadata(
    uid: str = "",
    sid: str = "",
    *,
    identity: AosuClientIdentity | None = None,
) -> tuple[dict[str, str], dict[str, str]]:
    """Build the AOSU interceptor query and headers without logging their values."""
    request_uuid = str(uuid.uuid4())
    timestamp = str(int(time.time() * 1000))
    signature_input = f"uuid:{request_uuid}:t:{timestamp}:{_AOSU_SIGNING_SUFFIX}"
    query = {
        "uuid": request_uuid,
        "t": timestamp,
    }
    local_timezone = datetime.now().astimezone()
    timezone_id = (
        identity.timezone_id
        if identity is not None and identity.timezone_id
        else getattr(local_timezone.tzinfo, "key", None)
        or local_timezone.tzname()
        or "UTC"
    )
    try:
        device_timezone = datetime.now(ZoneInfo(timezone_id))
    except (ZoneInfoNotFoundError, ValueError) as _exception:
        device_timezone = local_timezone
    raw_offset = device_timezone.strftime("%z") or "+0000"
    # The Android interceptor formats SimpleDateFormat("Z") as ±HH:MM.
    # Python's %z omits the colon, so normalize the request metadata to match.
    offset = (
        f"{raw_offset[:3]}:{raw_offset[3:]}"
        if len(raw_offset) == 5 and raw_offset[0] in "+-"
        else raw_offset
    )
    headers = {
        "Accept": "application/json",
        "Gz-Pid": _AOSU_PID,
        "Gz-OsType": "android",
        "Gz-OsVer": str(
            identity.android_sdk
            if identity is not None and identity.android_sdk is not None
            else 28
        ),
        "Gz-OsLang": "en-US",
        "Gz-Lang": "en",
        "Gz-Timezone": offset,
        "Gz-TimezoneID": timezone_id,
        "Gz-Brand": identity.brand if identity and identity.brand else "samsung",
        "Gz-Model": identity.model if identity and identity.model else "SM-S908E",
        # A process-stable opaque ID avoids collecting an actual IMEI.
        "Gz-Imei": identity.fingerprint if identity else _AOSU_DEVICE_ID,
        "Gz-AppId": _AOSU_APP_ID,
        "Gz-AppVer": identity.app_version
        if identity and identity.app_version
        else "5.12.11",
        "Gz-BuildType": _AOSU_BUILD_TYPE,
        "Gz-Channel": _AOSU_CHANNEL,
        "Gz-FontSize": "1.0",
        "Gz-NotifyPermission": "{}",
        # AccountInterceptor adds the session identity after AOSU login.
        "Gz-Uid": uid,
        "Gz-Sid": sid,
        "Gz-Sign": hashlib.md5(signature_input.encode("utf-8")).hexdigest(),
        "Content-Type": "application/x-www-form-urlencoded",
    }
    network_header = (
        identity.network_header
        if identity is not None and identity.network_header
        else _linux_network_header()
    )
    if network_header:
        headers["Gz-Network"] = network_header
    return query, headers


def _linked_fields(value: Any) -> tuple[str | None, str | None]:
    """Find linkage fields in common AOSU response wrappers without logging data."""
    if isinstance(value, dict):
        username = value.get("tuyaUsername") or value.get("tuyaUserName")
        country = value.get("countryCode")
        if isinstance(username, str) and username.strip():
            return username.strip(), str(country) if country is not None else None
        for child in value.values():
            found = _linked_fields(child)
            if found[0]:
                return found
    elif isinstance(value, list):
        for child in value:
            found = _linked_fields(child)
            if found[0]:
                return found
    elif isinstance(value, str):
        try:
            decoded = json.loads(value)
        except json.JSONDecodeError:
            return None, None
        if isinstance(decoded, (dict, list)):
            return _linked_fields(decoded)
    return None, None


def _session_fields(value: Any) -> tuple[str | None, str | None]:
    """Find AOSU's uid and sid in the login response without logging either."""
    if isinstance(value, dict):
        uid = value.get("uid") or value.get("userId")
        sid = value.get("sid") or value.get("sessionId")
        if isinstance(uid, (str, int)) and isinstance(sid, str) and sid:
            return str(uid), sid
        for child in value.values():
            found = _session_fields(child)
            if found[0] and found[1]:
                return found
    elif isinstance(value, list):
        for child in value:
            found = _session_fields(child)
            if found[0] and found[1]:
                return found
    elif isinstance(value, str):
        try:
            decoded = json.loads(value)
        except json.JSONDecodeError:
            return None, None
        if isinstance(decoded, (dict, list)):
            return _session_fields(decoded)
    return None, None


async def async_aosu_login(
    email: str,
    password: str,
    country_code: str,
    region: str,
    session: aiohttp.ClientSession,
    *,
    identity: AosuClientIdentity | None = None,
) -> AosuLogin:
    """Authenticate against AOSU and return its linked Tuya username.

    Request and response bodies are deliberately excluded from exceptions and
    logs because they carry credentials and short-lived account tokens.
    """
    region_key = region.lower()
    host = _AOSU_HOSTS.get(region_key)
    login_region = _AOSU_LOGIN_REGIONS.get(region_key)
    if host is None or login_region is None:
        raise AosuConfigurationError(
            "AOSU login is currently configured for the US region only"
        )
    data = {
        "region": login_region,
        "countryCode": normalize_country_code(country_code),
        "countryAbbr": login_region,
        "type": "1",
        "email": email.strip().lower(),
        "password": _encrypt_password(password),
        "pwType": "2",
    }
    query, headers = _request_metadata(identity=identity)
    try:
        async with asyncio.timeout(_TIMEOUT_SECONDS):
            async with session.post(
                f"{host}/v1/user/login",
                data=data,
                params=query,
                headers=headers,
            ) as response:
                if response.status >= 500:
                    raise AosuConnectionError(
                        "AOSU login service returned a server error"
                    )
                if response.status >= 400:
                    raise AosuLoginError("AOSU rejected the login request")
                try:
                    payload = await response.json(content_type=None)
                except (json.JSONDecodeError, aiohttp.ContentTypeError) as exception:
                    raise AosuLoginError(
                        "AOSU returned an unreadable login response"
                    ) from exception
    except TimeoutError as exception:
        raise AosuConnectionError("AOSU login timed out") from exception
    except aiohttp.ClientError as exception:
        raise AosuConnectionError("Could not reach AOSU login service") from exception

    if not isinstance(payload, (dict, list)):
        raise AosuLoginError("AOSU returned an unexpected login response")
    success = payload.get("success") if isinstance(payload, dict) else None
    code = payload.get("code") if isinstance(payload, dict) else None
    errno = payload.get("errno") if isinstance(payload, dict) else None
    successful_codes = {"0", "200", "SUCCESS", "000000"}
    username, response_country = _linked_fields(payload)
    uid, sid = _session_fields(payload)
    if success is False or (
        not username and code is not None and str(code).upper() not in successful_codes
    ):
        raise AosuLoginError("AOSU account or password was rejected")
    if not username and errno is not None and str(errno) not in {"0", "200"}:
        safe_errno = str(errno) if str(errno).isdigit() else "unknown"
        raise AosuLoginError(
            f"AOSU account or password was rejected (code {safe_errno})"
        )
    if not uid or not sid:
        raise AosuLoginError(
            "AOSU login succeeded but returned no authenticated session"
        )
    # The current direct Tuya IPC P2P path uses the linked Tuya username for its
    # separate UID login. The AOSU uid/sid are retained only in this runtime
    # result; they are not persisted in the Home Assistant config entry.
    return AosuLogin(
        username,
        normalize_country_code(response_country or country_code),
        uid,
        sid,
    )
