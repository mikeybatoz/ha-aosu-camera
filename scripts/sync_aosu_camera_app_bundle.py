"""Refresh the Home Assistant App's bundled integration source copy."""

from __future__ import annotations

import shutil
from pathlib import Path
from sys import exit as sys_exit

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "custom_components" / "tuya_ipc_p2p"
APP_ROOT = ROOT / "aosu_camera_app"
BUNDLE_ROOT = APP_ROOT / "custom_components" / "tuya_ipc_p2p"


def _inside(path: Path, parent: Path) -> bool:
    """Return whether a resolved path is contained by a resolved directory."""
    return path.resolve().is_relative_to(parent.resolve())


def main() -> None:
    """Copy tracked runtime files and remove stale files from the app bundle."""
    if not SOURCE.is_dir() or not APP_ROOT.is_dir():
        sys_exit("Run this script from the repository containing both trees.")
    if BUNDLE_ROOT.resolve().parent != (APP_ROOT / "custom_components").resolve():
        sys_exit("Refusing to write outside the AOSU app bundle directory.")

    source_files = {
        path.relative_to(SOURCE)
        for path in SOURCE.rglob("*")
        if path.is_file()
        and not path.is_symlink()
        and "__pycache__" not in path.parts
        and path.suffix not in {".pyc", ".pyo"}
    }
    BUNDLE_ROOT.mkdir(parents=True, exist_ok=True)

    for relative in source_files:
        source = SOURCE / relative
        destination = BUNDLE_ROOT / relative
        if not _inside(destination, BUNDLE_ROOT):
            sys_exit(f"Refusing to write an unexpected path: {destination}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)

    for path in BUNDLE_ROOT.rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        if path.relative_to(BUNDLE_ROOT) not in source_files:
            if not _inside(path, BUNDLE_ROOT):
                sys_exit(f"Refusing to remove an unexpected path: {path}")
            path.unlink()

    paths = sorted(
        BUNDLE_ROOT.rglob("*"), key=lambda item: len(item.parts), reverse=True
    )
    for path in paths:
        if path.is_dir() and not path.is_symlink() and not any(path.iterdir()):
            if not _inside(path, BUNDLE_ROOT):
                sys_exit(f"Refusing to remove an unexpected directory: {path}")
            path.rmdir()


if __name__ == "__main__":
    main()
