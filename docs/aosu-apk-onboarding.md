# AOSU linked-login profile setup

An AOSU-only account needs two things for linked login: that user's AOSU
credentials and the shared app-identity profile used by the AOSU Android
client. The profile is not derived from the user's password or account token.
The public integration does not ship the app signing material.

## New-user setup

Advanced users can create the profile locally with the one-time helper in
[`tools/aosu_profile_handoff`](../tools/aosu_profile_handoff/README.md). It
attaches to the user's own running 64-bit AOSU app 5.12.11 using a
Frida-enabled Android runtime, runs only synthetic signing/body-key checks,
and writes a private profile file. It does not read account credentials,
tokens, camera identifiers, or video, and it does not send API requests.

This helper is experimental. Synthetic local tests pass, but it has not yet
been verified against a live AOSU app process in this checkout. A successful
synthetic check does not prove the captured profile works for linked login.

The helper currently requires a rooted device or Frida-enabled runtime, a
matching Frida Server/client, and Python on the connected computer. It is not
an unprivileged phone flow. Do not distribute a generated profile to other
users. If this setup is not available, a profile must come from an authorized
maintainer/AOSU distribution path; do not use another customer's profile.

After generating the profile, copy it to
`/config/.aosu_tuya_profile.json` on the Home Assistant host and restart Core.
Then add the integration, select **Try AOSU linked login**, and enter the user's
own AOSU account details. The integration performs AOSU login, linked Tuya UID
login, device discovery, and runtime session requests. Account and stream
tokens remain runtime-only.

The dedicated `AOSU linked login needs an authorized app profile` error means
the profile file is missing or invalid. It is separate from bad credentials,
country code, or region. The helper and Home Assistant loader validate the
profile's app version and required fields. A successful local synthetic check
does not guarantee that the server accepts a user's account or region.

## Maintainer update flow

1. Obtain the new official AOSU APK/splits and record package, version, signer,
   ABI, and bundled SDK changes. Do not assume the 5.12.11 profile works with a
   later app build.
2. Review the helper's native layout/version assumptions and update it only
   after a matching app runtime confirms them.
3. Compare signer and body-key outputs with the standalone client using
   synthetic vectors.
4. Test account login, device discovery, and a live stream using an authorized
   test account and a non-production Home Assistant host.
5. Do not commit the profile or add it to an ordinary public release. Keep
   app signing material private and use only an authorized distribution path.

## Camera compatibility

The integration has been exercised with the maintainer's V8P/account path.
The C9E on firmware 2.2.12 has not been tested, so this repository makes no
compatibility claim for that model/firmware combination. Test it only after
linked login succeeds and the camera is selected; profile setup does not
validate a device's P2P behavior.
