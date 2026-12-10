# AOSU APK onboarding for maintainers

The APK is a maintainer-side compatibility source. Home Assistant users do
not upload, install, or run it. Each user enters their own AOSU credentials in
the integration; account tokens and playback grants must be obtained at
runtime and must not be copied from another installation.

## What the APK tells us

| Information | Source | Scope |
| --- | --- | --- |
| Package, app version, manifest settings, bundled SDK versions and ABIs | APK and splits | Shared app build |
| Java request routes, field names, lifecycle and callback structure | APK code | Shared app build |
| Signing certificate and app identity inputs | APK metadata/resources | Shared app build |
| AOSU account, linked account and short-lived login state | Authenticated AOSU response | Per user; runtime only |
| Camera serial/device ID and camera grants | Account inventory or playback response | Per user/device; runtime or selected config |
| Native-initialized request signer profile | Matching app runtime in current workflow | Shared app build, but not yet reproducible from APK bytes alone |

Static analysis of AOSU 5.11.41 and 5.12.11 exposed useful API and SDK
structure. It did not reproduce the complete native request signer profile.
The current 5.12.11 private bundle was assembled from that version's APK
provenance plus a profile captured from an already initialized app. The APK
alone is not currently a complete profile generator.

## Maintainer update flow

1. Obtain the new official APK/splits and record package, version, signer, ABI
   and SDK changes. Do not assume a profile from an older version still works.
2. Run the matching build in a maintainer-controlled test environment. Capture
   only deterministic app-profile inputs using synthetic request data; do not
   record account passwords, tokens, camera IDs or media.
3. Compare the resulting signer/profile output with the standalone client using
   synthetic vectors. A match is required before attempting account login.
4. Validate AOSU login, account/device discovery and a live camera stream using
   a dedicated test account and a non-production Home Assistant instance.
5. Package the profile only for a release whose distribution is authorized.
   The profile contains shared app-level signing material; do not commit it to
   the public source tree or include it in ordinary logs.

## Customer setup flow

1. The customer adds the integration in Home Assistant and enters their own
   AOSU account, password, calling code, and region. They do not upload the
   APK or use another customer's account.
2. The integration performs the AOSU linked-account login and discovers the
   compatible cameras on that account.
3. The customer chooses which discovered cameras to add. The selector shows
   each camera name and device ID; all are selected by default.
4. Home Assistant stores the account settings and selected camera connection
   data in that customer's config entry. Short-lived cloud session values stay
   in runtime memory and are refreshed when needed.

This setup screen is customer onboarding; the maintainer APK workflow above
only keeps the shared app profile compatible with a specific APK release.
Customers should not need to run the APK during normal Home Assistant setup
when the release includes the matching app profile.

The local maintainer bundle builder currently requires a DPAPI-protected
profile from this Windows account. It uses the APK path for versioned
provenance; it does not extract the native signer profile from the APK. The
generated private 5.12.11 bundle stays outside Git.

## Current release gate

The integration's user credential fields are separate from the shared app
profile, which is the right config-flow boundary. However, the AOSU-specific
linked Tuya login has previously returned `USER_PASSWD_WRONG`, and the
standalone signer has not been shown to match the app on all live request
paths. The private profile bundle is therefore a packaging proof of concept,
not evidence that a fresh AOSU account can complete setup. Do not describe a
new public release as plug-and-play until that end-to-end gate passes and the
profile distribution is authorized.
