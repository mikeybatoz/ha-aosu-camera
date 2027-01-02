"""Create a private AOSU gateway profile from the user's running app."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import importlib
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
from contextlib import suppress
from pathlib import Path
from typing import Any

SUPPORTED_APP_VERSION = "5.12.11"
SUPPORTED_SDK_VERSION = "6.7.0"
PACKAGE_NAME = "com.glazero.android"
PROFILE_EVENT = "aosu_profile_probe"
LOGGER = logging.getLogger("aosu_profile_handoff")
REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


class ProfileCaptureError(RuntimeError):
    """Raised when the local AOSU app profile cannot be safely verified."""


def _require_string(payload: dict[str, Any], name: str) -> str:
    value = payload.get(name)
    if not isinstance(value, str) or not value:
        raise ProfileCaptureError("The AOSU app did not return a complete profile")
    return value


def profile_from_probe(payload: dict[str, Any]) -> dict[str, str | int]:
    """Validate synthetic signer outputs and return profile fields."""
    if payload.get("status") != "ok":
        if payload.get("stage") == "unsupported_app_build":
            raise ProfileCaptureError(
                "This helper supports AOSU app 5.12.11 only; no profile was written"
            )
        if payload.get("stage") == "unsupported_process_architecture":
            raise ProfileCaptureError(
                "Use a 64-bit AOSU process; no profile was written"
            )
        if payload.get("stage") == "security_library_unavailable":
            raise ProfileCaptureError(
                "The AOSU native security library is not loaded; open the app and retry"
            )
        if payload.get("stage") == "profile_not_initialized":
            raise ProfileCaptureError(
                "The AOSU app profile is not initialized; open the app and retry"
            )
        raise ProfileCaptureError("The AOSU app profile probe did not complete")

    package_name = _require_string(payload, "package_name")
    app_version = _require_string(payload, "app_version")
    if package_name != PACKAGE_NAME:
        raise ProfileCaptureError("The connected app is not the AOSU camera app")
    if app_version != SUPPORTED_APP_VERSION:
        raise ProfileCaptureError(
            "This helper supports only AOSU app 5.12.11; no profile was written"
        )

    signing_key = _require_string(payload, "signing_key")
    client_id = _require_string(payload, "client_id")
    ch_key = _require_string(payload, "ch_key")
    message = _require_string(payload, "canonical_message")
    signature = _require_string(payload, "signature")
    request_id = _require_string(payload, "request_id")
    ecode = _require_string(payload, "ecode")
    if not 16 <= len(signing_key) <= 512:
        raise ProfileCaptureError("The AOSU app profile has an invalid key length")

    expected_signature = hmac.new(
        signing_key.encode("utf-8"), message.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(signature.lower(), expected_signature):
        raise ProfileCaptureError("The profile failed its synthetic signature check")

    expected_pre_body = (
        hmac.new(
            request_id.encode("utf-8"), signing_key.encode("utf-8"), hashlib.sha256
        )
        .hexdigest()[:16]
        .encode("ascii")
    )
    expected_session_body = (
        hmac.new(
            request_id.encode("utf-8"),
            signing_key.encode("utf-8") + b"_" + ecode.encode("utf-8"),
            hashlib.sha256,
        )
        .hexdigest()[:16]
        .encode("ascii")
    )
    try:
        pre_body = bytes.fromhex(_require_string(payload, "pre_body_hex"))
        session_body = bytes.fromhex(_require_string(payload, "session_body_hex"))
    except ValueError as exception:
        raise ProfileCaptureError(
            "The profile body-key check was malformed"
        ) from exception

    if not hmac.compare_digest(pre_body, expected_pre_body) or not hmac.compare_digest(
        session_body, expected_session_body
    ):
        raise ProfileCaptureError("The profile failed its body-key checks")

    if not re.fullmatch(r"[A-Za-z0-9_-]{4,160}", client_id):
        raise ProfileCaptureError("The AOSU app returned an invalid client ID")
    if not re.fullmatch(r"[A-Fa-f0-9]{8,128}", ch_key):
        raise ProfileCaptureError("The AOSU app returned invalid identity fields")
    return {
        "schema": 1,
        "package_name": package_name,
        "client_id": client_id,
        "ch_key": ch_key,
        "app_version": app_version,
        "sdk_version": SUPPORTED_SDK_VERSION,
        "ttid": "android",
        "signing_key": signing_key,
    }


def _capture_probe(pid: int | None, timeout: float) -> dict[str, Any]:
    """Attach to the already-running app and receive synthetic signer output."""
    try:
        frida = importlib.import_module("frida")
    except ImportError as exception:
        raise ProfileCaptureError(
            "Install Frida on this computer with: py -m pip install frida"
        ) from exception

    script_path = Path(__file__).with_name("profile_probe.js")
    try:
        device = frida.get_usb_device(timeout=8)
        if pid is None:
            matches = [
                process
                for process in device.enumerate_processes()
                if process.name == PACKAGE_NAME
            ]
            if len(matches) != 1:
                raise ProfileCaptureError(
                    "Leave one AOSU app process open on the Frida-connected device"
                )
            pid = matches[0].pid
        session = device.attach(pid)
        script = session.create_script(script_path.read_text(encoding="utf-8"))
    except ProfileCaptureError:
        raise
    except Exception as exception:
        raise ProfileCaptureError(
            "Could not connect to a Frida-enabled device running the AOSU app"
        ) from exception

    result: dict[str, Any] = {}
    finished = threading.Event()

    def on_message(message: dict[str, Any], _data: bytes | None) -> None:
        if message.get("type") == "send":
            payload = message.get("payload", {})
            if isinstance(payload, dict) and payload.get("event") == PROFILE_EVENT:
                result.update(payload)
                finished.set()
        elif message.get("type") == "error":
            result.update(status="error")
            finished.set()

    try:
        script.on("message", on_message)
        script.load()
        if not finished.wait(timeout):
            raise ProfileCaptureError("The AOSU profile probe timed out")
    except ProfileCaptureError:
        raise
    except Exception as exception:
        raise ProfileCaptureError("The AOSU profile probe failed") from exception
    else:
        return result
    finally:
        with suppress(Exception):
            script.unload()
        with suppress(Exception):
            session.detach()


def _secure_output(path: Path, payload: bytes) -> None:
    """Create a new owner-only profile file, refusing repository paths."""
    resolved = path.expanduser().resolve()
    if resolved == REPOSITORY_ROOT or REPOSITORY_ROOT in resolved.parents:
        raise ProfileCaptureError("Choose an output path outside the repository")
    if resolved.exists():
        raise ProfileCaptureError("The output file already exists; choose a new path")

    resolved.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=".aosu-profile-", dir=resolved.parent
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as output:
            temporary_path.chmod(0o600)
            output.write(payload)
        if os.name == "nt":
            icacls = shutil.which("icacls")
            username = os.environ.get("USERNAME")
            if not icacls or not username:
                raise ProfileCaptureError("Could not restrict profile file permissions")
            domain = os.environ.get("USERDOMAIN", ".")
            completed = subprocess.run(
                [
                    icacls,
                    str(temporary_path),
                    "/inheritance:r",
                    "/grant:r",
                    f"{domain}\\{username}:F",
                ],
                capture_output=True,
                check=False,
            )
            if completed.returncode:
                raise ProfileCaptureError("Could not restrict profile file permissions")
        os.link(temporary_path, resolved)
        temporary_path.unlink()
    except Exception:
        with suppress(OSError):
            temporary_path.unlink()
        raise


def main() -> int:
    """Capture a profile and report only the result and destination path."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        required=True,
        type=Path,
        help="private file path outside the repository",
    )
    parser.add_argument(
        "--pid", type=int, help="AOSU process ID when automatic selection is ambiguous"
    )
    parser.add_argument("--timeout", type=float, default=20.0)
    args = parser.parse_args()
    try:
        profile = profile_from_probe(_capture_probe(args.pid, args.timeout))
        _secure_output(
            args.output,
            json.dumps(profile, separators=(",", ":")).encode("utf-8"),
        )
    except ProfileCaptureError:
        LOGGER.error("AOSU profile handoff failed")  # noqa: TRY400
        return 1
    else:
        LOGGER.info("Verified AOSU app profile saved privately to %s", args.output)
        LOGGER.info(
            "No account password, account token, device ID, or video was captured"
        )
        return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    raise SystemExit(main())
