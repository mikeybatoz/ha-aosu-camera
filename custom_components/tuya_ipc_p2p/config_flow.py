"""Config flow for tuya_ipc_p2p."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, TypedDict, cast

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.util import slugify

from .api import TuyaIpcP2pApiClient
from .const import DOMAIN, LOGGER
from .exceptions import (
    TuyaIpcP2pApiClientAuthenticationError,
    TuyaIpcP2pApiClientCommunicationError,
    TuyaIpcP2pApiClientError,
)
from .options_flow import TuyaIpcP2pOptionsFlow
from .tuya_ipc_p2p_sdk import (
    AOSU_CONFIGURATION_FAILURE,
    AOSU_CONNECTION_FAILURE,
    AOSU_LINKAGE_FAILURE,
    AOSU_LOGIN_FAILURE,
    DEFAULT_REGION,
    LINKED_UID_PASSWORD_LOGIN_FAILURE,
    LINKED_UID_TOKEN_LOGIN_FAILURE,
)
from .tuya_ipc_p2p_sdk.aosu_auth import AosuClientIdentity


def _unique_id(
    values: TuyaIpcP2pCredentials | TuyaIpcP2pConfigData,
) -> str:
    """Keep email and linked-UID entries distinct for the same identifier."""
    account = str(values.get("account", values.get("email", "")))
    if not values.get("login_with_uid", False):
        return slugify(account)
    return slugify(f"linked-uid-{account}")


if TYPE_CHECKING:
    from collections.abc import Mapping

    from .data import (
        TuyaIpcP2pCameraConfig,
        TuyaIpcP2pConfigData,
        TuyaIpcP2pConfigEntry,
        TuyaIpcP2pCredentials,
    )


class _CameraSelectOption(TypedDict):
    """An option shown in the camera selection form."""

    value: str
    label: str


def _credentials_schema(defaults: Mapping[str, object] | None = None) -> vol.Schema:
    """Build the account form, optionally pre-filled from an existing entry."""
    known = defaults or {}
    stored_identity = known.get("client_identity")
    identity_json = (
        json.dumps(stored_identity, separators=(",", ":"))
        if isinstance(stored_identity, dict)
        else ""
    )
    return vol.Schema(
        {
            vol.Required(
                "login_with_uid",
                default=known.get("login_with_uid", True),
            ): selector.BooleanSelector(),
            vol.Required(
                "account",
                default=known.get("account", known.get("email", vol.UNDEFINED)),
            ): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT),
            ),
            vol.Required("password"): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD),
            ),
            vol.Required(
                "country_code",
                default=known.get(
                    "country_code",
                    "1"
                    if str(known.get("region", DEFAULT_REGION)).lower()
                    == DEFAULT_REGION
                    else vol.UNDEFINED,
                ),
            ): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT),
            ),
            vol.Required(
                "region",
                default=known.get("region", DEFAULT_REGION),
            ): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT),
            ),
            vol.Optional(
                "client_identity_json",
                default=known.get("client_identity_json", identity_json),
            ): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT),
            ),
        },
    )


class TuyaIpcP2pFlowHandler(config_entries.ConfigFlow, domain=DOMAIN):
    """Config flow for Tuya IPC P2P."""

    VERSION = 1

    def __init__(self) -> None:
        """Start with nothing discovered."""
        self._cameras: list[TuyaIpcP2pCameraConfig] = []
        self._client_identity: AosuClientIdentity | None = None
        self._pending_credentials: TuyaIpcP2pCredentials | None = None

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: TuyaIpcP2pConfigEntry,  # noqa: ARG004
    ) -> TuyaIpcP2pOptionsFlow:
        """Return the options flow handler."""
        return TuyaIpcP2pOptionsFlow()

    # The narrowed ``TuyaIpcP2pCredentials`` parameter is intentional — HA's
    # base class declares ``dict[str, Any] | None`` here, and we trade strict
    # LSP compliance for stronger typing of our own user_input schema.
    async def async_step_user(  # type: ignore[override]
        self,
        user_input: TuyaIpcP2pCredentials | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Collect the account, then discover the cameras it can stream."""
        errors: dict[str, str] = {}

        if user_input is not None:
            errors = await self._async_validate(user_input)
            if not errors:
                self._pending_credentials = user_input
                return await self.async_step_cameras()

        return self.async_show_form(
            step_id="user",
            data_schema=_credentials_schema(
                cast("Mapping[str, object]", user_input) if user_input else None
            ),
            errors=errors,
        )

    async def async_step_cameras(
        self,
        user_input: dict[str, list[str]] | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Let the customer choose which discovered cameras to add."""
        if self._pending_credentials is None:
            return await self.async_step_user()

        # A single discovered camera is the common plug-and-play case. Save it
        # immediately; keep the picker for accounts with multiple cameras.
        if user_input is None and len(self._cameras) == 1:
            user_input = {"camera_ids": [self._cameras[0]["device_id"]]}

        errors: dict[str, str] = {}
        camera_ids = [camera["device_id"] for camera in self._cameras]
        if user_input is not None:
            selected_ids = user_input.get("camera_ids", [])
            if not selected_ids:
                errors["base"] = "no_camera_selected"
            elif any(camera_id not in camera_ids for camera_id in selected_ids):
                errors["base"] = "camera_selection_invalid"
            else:
                credentials = self._pending_credentials
                selected = set(selected_ids)
                selected_cameras = [
                    camera
                    for camera in self._cameras
                    if camera["device_id"] in selected
                ]
                await self.async_set_unique_id(_unique_id(credentials))
                self._abort_if_unique_id_configured()
                self._pending_credentials = None
                return self.async_create_entry(
                    title=credentials["account"],
                    data=self._entry_data(credentials, selected_cameras),
                )

        options: list[_CameraSelectOption] = [
            {
                "value": camera["device_id"],
                "label": f"{camera['name']} ({camera['device_id']})",
            }
            for camera in self._cameras
        ]
        return self.async_show_form(
            step_id="cameras",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        "camera_ids", default=camera_ids
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=options,
                            multiple=True,
                        )
                    )
                }
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self,
        entry_data: Mapping[str, str],  # noqa: ARG002
    ) -> config_entries.ConfigFlowResult:
        """Trigger reauth when the cloud rejects the stored credentials."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self,
        user_input: TuyaIpcP2pCredentials | None = None,
    ) -> config_entries.ConfigFlowResult:
        """
        Prompt for new credentials, keeping the cameras already configured.

        Re-authenticating is not the moment to re-run discovery: it probes the
        IPC config API once per device on the account, and the cameras have not
        changed just because the password did.
        """
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        existing = cast("TuyaIpcP2pConfigData", entry.data)

        if user_input is not None:
            errors = await self._async_validate(user_input, discover=False)
            if not errors:
                await self.async_set_unique_id(_unique_id(user_input))
                self._abort_if_unique_id_mismatch()
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates={
                        "account": user_input["account"],
                        "password": user_input["password"],
                        "country_code": user_input["country_code"],
                        "region": user_input["region"],
                        "login_with_uid": user_input["login_with_uid"],
                        **(
                            {"client_identity": self._client_identity.to_handoff()}
                            if self._client_identity is not None
                            else {}
                        ),
                    },
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=_credentials_schema(cast("Mapping[str, object]", existing)),
            errors=errors,
        )

    async def async_step_reconfigure(
        self,
        user_input: TuyaIpcP2pCredentials | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Edit the account and refresh the camera list from it."""
        errors: dict[str, str] = {}
        entry = self._get_reconfigure_entry()
        existing = cast("TuyaIpcP2pConfigData", entry.data)

        if user_input is not None:
            errors = await self._async_validate(user_input)
            if not errors:
                await self.async_set_unique_id(_unique_id(user_input))
                self._abort_if_unique_id_mismatch()
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates=dict(self._entry_data(user_input)),
                )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_credentials_schema(cast("Mapping[str, object]", existing)),
            errors=errors,
        )

    def _entry_data(
        self,
        user_input: TuyaIpcP2pCredentials,
        cameras: list[TuyaIpcP2pCameraConfig] | None = None,
    ) -> TuyaIpcP2pConfigData:
        """Assemble what the entry persists: the account and its cameras."""
        data: TuyaIpcP2pConfigData = {
            "account": user_input["account"],
            "password": user_input["password"],
            "country_code": user_input["country_code"],
            "region": user_input["region"],
            "login_with_uid": user_input["login_with_uid"],
            "cameras": self._cameras if cameras is None else cameras,
        }
        if self._client_identity is not None:
            data["client_identity"] = self._client_identity.to_handoff()
        return data

    async def _async_validate(
        self, user_input: TuyaIpcP2pCredentials, *, discover: bool = True
    ) -> dict[str, str]:
        """Test the account and, when asked, discover its cameras."""
        identity_value = user_input.get("client_identity_json", "")
        raw_identity = identity_value.strip() if isinstance(identity_value, str) else ""
        self._client_identity = None
        if raw_identity:
            try:
                parsed_identity = json.loads(raw_identity)
                if not isinstance(parsed_identity, dict):
                    raise ValueError("Identity must be a JSON object")
                self._client_identity = AosuClientIdentity.from_handoff(parsed_identity)
            except (json.JSONDecodeError, ValueError) as _exception:
                return {"base": "client_identity"}
        client = TuyaIpcP2pApiClient(
            email=user_input["account"],
            password=user_input["password"],
            country_code=user_input["country_code"],
            region=user_input["region"],
            session=async_create_clientsession(self.hass),
            login_with_uid=user_input["login_with_uid"],
            aosu_identity=self._client_identity,
        )
        try:
            await client.async_verify_credentials()
            if discover:
                self._cameras = await client.async_discover_cameras()
        except TuyaIpcP2pApiClientAuthenticationError as exception:
            LOGGER.warning("Failed to authenticate: %s", exception)
            if user_input["login_with_uid"]:
                if exception.gateway_code == "AOSU_PROFILE_MISSING":
                    base_error = "aosu_profile"
                elif AOSU_LOGIN_FAILURE in str(exception):
                    base_error = "aosu_auth"
                elif AOSU_LINKAGE_FAILURE in str(exception):
                    base_error = "aosu_linkage"
                elif LINKED_UID_TOKEN_LOGIN_FAILURE in str(exception):
                    base_error = "linked_token"
                elif LINKED_UID_PASSWORD_LOGIN_FAILURE in str(exception):
                    base_error = (
                        "linked_auth_passwd_wrong"
                        if exception.gateway_code == "USER_PASSWD_WRONG"
                        else "linked_auth"
                    )
                else:
                    base_error = "auth"
                return {"base": base_error}
            return {"base": "auth"}
        except TuyaIpcP2pApiClientCommunicationError as exception:
            LOGGER.error("Cloud connection failed: %s", exception)
            if user_input["login_with_uid"] and AOSU_CONNECTION_FAILURE in str(
                exception
            ):
                return {"base": "aosu_connection"}
            return {"base": "connection"}
        except TuyaIpcP2pApiClientError as exception:
            if user_input["login_with_uid"] and AOSU_CONFIGURATION_FAILURE in str(
                exception
            ):
                return {"base": "aosu_config"}
            LOGGER.exception("Failed to validate the account")
            return {"base": "unknown"}
        if discover and not self._cameras:
            return {"base": "no_cameras"}
        return {}
