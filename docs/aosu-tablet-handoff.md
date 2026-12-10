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

This identity is separate from the AOSU gateway app profile. A release may
carry a version-matched app profile beside the gateway code; an existing
`/config/.aosu_tuya_profile.json` overrides it. The profile is shared app
identity, not a user's password or session token. APK inspection supplies
package, build, SDK, certificate, and protocol metadata, but the current audit
has not reproduced the native-initialized signer profile from APK bytes alone.
The private 5.12.11 bundle was assembled from a matching APK and a locally
captured profile; the profile is not committed or included in this source
checkout. End users do not upload or install the APK. They enter their own
AOSU credentials. The identity handoff does not replace the app profile.

For each Home Assistant setup, the user enters their own AOSU email and
password through the integration. The integration logs in to AOSU, reads the
linked Tuya username and country code, then uses the entered password for the
linked Tuya UID login. Short-lived session values are obtained at runtime. The
phone or tablet and the AOSU app are not needed for normal streaming after
setup.

A prior run displayed live video on one V8P/account combination. The current
fresh-install path has not yet reproduced media delivery; other models and
accounts remain unverified.
