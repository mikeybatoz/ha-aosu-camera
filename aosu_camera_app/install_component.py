"""Install or safely upgrade the bundled Home Assistant integration."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SOURCE = Path("/opt/aosu/custom_components/tuya_ipc_p2p")
CONFIG = Path("/config")
TARGET = CONFIG / "custom_components" / "tuya_ipc_p2p"
BACKUPS = CONFIG / "backups" / "aosu_camera_suite"
STATUS = Path("/data/bootstrap.json")


def _read_version(component: Path) -> tuple[int, ...] | None:
    """Read a numeric manifest version, returning None for unknown formats."""
    try:
        manifest: dict[str, Any] = json.loads(
            (component / "manifest.json").read_text(encoding="utf-8")
        )
        return tuple(int(part) for part in manifest["version"].split("."))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _write_status(state: str, message: str, backup: str | None = None) -> None:
    """Write app status without logging or storing credentials."""
    payload = {"state": state, "message": message}
    if backup:
        payload["backup"] = backup
    STATUS.parent.mkdir(parents=True, exist_ok=True)
    STATUS.write_text(json.dumps(payload), encoding="utf-8")


def install() -> None:
    """Install a missing integration, or back up and upgrade an older one."""
    if not SOURCE.is_dir():
        _write_status("error", "The bundled integration source is missing.")
        return

    TARGET.parent.mkdir(parents=True, exist_ok=True)
    if not TARGET.exists():
        shutil.copytree(SOURCE, TARGET)
        _write_status("installed", "The integration was installed.")
        return

    bundled_version = _read_version(SOURCE)
    installed_version = _read_version(TARGET)
    if bundled_version is None or installed_version is None:
        _write_status(
            "preserved",
            "An integration with an unknown version exists; its files were preserved.",
        )
        return
    if installed_version >= bundled_version:
        _write_status(
            "preserved",
            "The installed integration is the same version or newer; "
            "its files were preserved.",
        )
        return

    BACKUPS.mkdir(parents=True, exist_ok=True)
    backup = BACKUPS / (
        "tuya_ipc_p2p-"
        + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    )
    shutil.copytree(TARGET, backup)
    try:
        shutil.rmtree(TARGET)
        shutil.copytree(SOURCE, TARGET)
    except (OSError, shutil.Error):
        if TARGET.exists():
            shutil.rmtree(TARGET)
        shutil.copytree(backup, TARGET)
        _write_status("error", "Upgrade failed; the previous integration was restored.")
        return

    _write_status(
        "upgraded",
        "The older integration was backed up and upgraded.",
        str(backup.relative_to(CONFIG)),
    )


if __name__ == "__main__":
    try:
        install()
    except (OSError, shutil.Error) as error:
        _write_status("error", "The integration could not be installed: " + str(error))
