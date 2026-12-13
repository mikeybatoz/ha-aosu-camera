"""Register the AOSU-style Home Assistant camera panel."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig

from .const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_DATA_KEY = f"{DOMAIN}_aosu_panel"
_PANEL_PATH = "aosu-camera"
_PANEL_TITLE = "AOSU Camera"
_PANEL_ICON = "mdi:doorbell-video"
_PANEL_ELEMENT = "tuya-ipc-p2p-aosu-panel-v214"
_STATIC_URL = "/tuya_ipc_p2p"


async def async_register(hass: HomeAssistant, entry_id: str) -> None:
    """Register one shared sidebar panel for the configured camera entities."""
    state: dict[str, Any] = hass.data.setdefault(
        _DATA_KEY,
        {"static_registered": False, "panel_registered": False, "entries": set()},
    )

    if not state["static_registered"]:
        await hass.http.async_register_static_paths(
            [
                StaticPathConfig(
                    _STATIC_URL,
                    str(Path(__file__).parent / "www"),
                    cache_headers=True,
                )
            ]
        )
        state["static_registered"] = True

    if not state["panel_registered"]:
        await panel_custom.async_register_panel(
            hass,
            frontend_url_path=_PANEL_PATH,
            webcomponent_name=_PANEL_ELEMENT,
            module_url=f"{_STATIC_URL}/aosu-panel.js?v=2.1.0-doorbell-alert-v214",
            sidebar_title=_PANEL_TITLE,
            sidebar_icon=_PANEL_ICON,
            require_admin=False,
            config={"integration": DOMAIN},
            handle_safe_area=True,
        )
        state["panel_registered"] = True

    state["entries"].add(entry_id)


def async_remove_entry(hass: HomeAssistant, entry_id: str) -> None:
    """Remove the sidebar panel when its last integration entry is unloaded."""
    state: dict[str, Any] | None = hass.data.get(_DATA_KEY)
    if state is None:
        return

    state["entries"].discard(entry_id)
    if state["entries"] or not state["panel_registered"]:
        return

    frontend.async_remove_panel(hass, _PANEL_PATH, warn_if_unknown=False)
    state["panel_registered"] = False
