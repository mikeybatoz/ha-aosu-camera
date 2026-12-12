# AOSU Camera Suite

The app installs the repository's Tuya IPC P2P integration into Home Assistant
and opens its setup page through Home Assistant Ingress. It does not connect to
the camera, create camera entities, or run a second video session. The
integration remains the only camera client.

Version 2.0.0 adds the companion app package and the AOSU-inspired sidebar panel.
Version 2.0.1 fixes thumbnail flicker while refreshing the cached image.
The panel reads the existing camera entity. Its preview uses the latest cached
image; tapping it opens the native Home Assistant Live View so the integration's
existing on-demand wake and single-session handling remain in control.

## First install

1. Add this repository to Home Assistant Apps and install **AOSU Camera Suite**.
   Home Assistant builds the small app image on the HA host from the Dockerfile
   in this repository; no separate GHCR image or package setup is required.
2. Open the app's web UI. If it copied the integration files, select
   **Restart Home Assistant Core** once.
3. After Home Assistant returns, add **Tuya IPC P2P** from
   **Settings → Devices & services**, complete the account login flow, and
   select the cameras. AOSU linked login still requires the matching shared
   app-identity profile; this profile is not shipped in the public repository.
4. Open **AOSU Camera** from the sidebar for the app-style camera panel.

If the integration directory is missing, the app installs it. If it finds an
older version, it saves a timestamped backup under
config/backups/aosu_camera_suite before upgrading. Same-version, newer, or
unversioned installations are left untouched. No account credentials or
camera tokens are entered into this app.

## Current feature boundary

The panel shows the existing camera entity, same-session audio packet status,
and the integration's frame-change motion sensor. Motion is an image-change
estimate, not an AOSU doorbell ring or person event. Audio profiles are
configurable in the integration options; the exact wire codec for the AOSU V8P
is still unknown, so decoded sound is not guaranteed.

Talkback and face recognition are not implemented in the current P2P client.
The talk control remains disabled; the panel does not send invented audio
commands or infer identities. A verified microphone-to-camera protocol and
device recognition events are required before those controls can be enabled.

The installer requests only Home Assistant Supervisor API access so the user
can choose the one Core restart needed after copying a previously absent
integration. It accepts browser traffic only through the Home Assistant
Ingress proxy.

## App image build

The App builds locally on the Home Assistant host for its architecture. Its
build context contains a copy of the integration. Maintainers should refresh
that copy with `python scripts/sync_aosu_camera_app_bundle.py` before publishing
an integration update. The Docker build context is the `aosu_camera_app`
directory, so its `COPY` paths are relative to that directory.
