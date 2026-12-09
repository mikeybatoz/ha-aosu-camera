# Optional AOSU client identity handoff

The config flow accepts an optional `client_identity_json` document. This is
installation-specific app/device metadata used to match the AOSU client
fingerprint. It is not an account login, camera stream, or reusable session.

The document contains these fields:

- `schema_version`, `package`, and `fingerprint`
- `device_ids`, `selected_device_id`, and `fingerprint_source`
- optional metadata such as `brand`, `model`, `sdk_int`, `app_version`, and
  `timezone_id`

Treat the identity JSON as private. Do not publish camera serials, MAC
addresses, network addresses, or fingerprint values. This repository does not
include an identity capture utility; do not reuse another installation's
identity file.

This identity is separate from the AOSU gateway app profile at
`/config/.aosu_tuya_profile.json`. AOSU linked login requires that profile, and
it is intentionally not included in the repository. The identity handoff does
not replace it.

For each Home Assistant setup, the user enters their own AOSU email and
password through the integration. The integration logs in to AOSU, reads the
linked Tuya username and country code, then uses the entered password for the
linked Tuya UID login. Short-lived session values are obtained at runtime. The
phone or tablet and the AOSU app are not needed for normal streaming after
setup.

Live playback has been verified on one V8P/account combination. Other models
and accounts remain unverified.
