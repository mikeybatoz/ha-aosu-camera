"""Tests for the private AOSU profile handoff helper."""

from __future__ import annotations

import hashlib
import hmac
import json

import pytest

from custom_components.tuya_ipc_p2p.tuya_ipc_p2p_sdk.gateway.profile import (
    load_aosu_gateway_profile,
)
from tools.aosu_profile_handoff.capture_profile import (
    REPOSITORY_ROOT,
    ProfileCaptureError,
    _secure_output,
    profile_from_probe,
)

_TEST_KEY = "unit-test-only-signing-profile-key"


def _valid_probe() -> dict[str, str]:
    request_id = "synthetic-request-id"
    ecode = "synthetic-ecode"
    message = "a=synthetic.action||clientId=synthetic-client"
    signature = hmac.new(
        _TEST_KEY.encode(), message.encode(), hashlib.sha256
    ).hexdigest()
    pre_body = hmac.new(
        request_id.encode(), _TEST_KEY.encode(), hashlib.sha256
    ).hexdigest()[:16]
    session_body = hmac.new(
        request_id.encode(),
        f"{_TEST_KEY}_{ecode}".encode(),
        hashlib.sha256,
    ).hexdigest()[:16]
    return {
        "status": "ok",
        "package_name": "com.glazero.android",
        "app_version": "5.12.11",
        "client_id": "synthetic-client",
        "ch_key": "0123456789abcdef",
        "canonical_message": message,
        "signature": signature,
        "request_id": request_id,
        "ecode": ecode,
        "pre_body_hex": pre_body.encode().hex(),
        "session_body_hex": session_body.encode().hex(),
        "signing_key": _TEST_KEY,
    }


def test_profile_probe_verifies_signature_and_body_keys() -> None:
    profile = profile_from_probe(_valid_probe())

    assert profile["schema"] == 1
    assert profile["package_name"] == "com.glazero.android"
    assert profile["signing_key"] == _TEST_KEY


@pytest.mark.parametrize("field", ["signature", "pre_body_hex", "session_body_hex"])
def test_profile_probe_rejects_invalid_crypto_output(field: str) -> None:
    probe = _valid_probe()
    probe[field] = "00"

    with pytest.raises(ProfileCaptureError):
        profile_from_probe(probe)


def test_profile_probe_rejects_unvalidated_app_build() -> None:
    probe = _valid_probe()
    probe["app_version"] = "0.0-test"

    with pytest.raises(ProfileCaptureError, match="supports only"):
        profile_from_probe(probe)


def test_handoff_file_is_accepted_by_gateway_profile_loader(tmp_path) -> None:
    profile = profile_from_probe(_valid_probe())
    path = tmp_path / ".aosu_tuya_profile.json"
    _secure_output(path, json.dumps(profile).encode())

    loaded = load_aosu_gateway_profile(path)

    assert loaded.package_name == "com.glazero.android"
    assert loaded.app_version == "5.12.11"
    assert loaded.signing_key == _TEST_KEY


def test_secure_output_refuses_repository_path() -> None:
    with pytest.raises(ProfileCaptureError, match="outside the repository"):
        _secure_output(REPOSITORY_ROOT / "profile-test.json", b"{}")
