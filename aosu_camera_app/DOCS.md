# AOSU Camera Suite

The app installs the repository's Tuya IPC P2P integration into Home Assistant
and opens its setup page through Home Assistant Ingress. It does not connect to
the camera, create camera entities, or run a second video session. The
integration remains the only camera client.

Version 2.0.0 adds the companion app package and the AOSU-inspired sidebar panel.
Version 2.0.1 fixes thumbnail flicker while refreshing the cached image.
Version 2.0.2 adds experimental press-and-hold talkback using the existing P2P session.
Version 2.0.3 adds Devices, Live View, Events, and nested settings menus based on
the inspected AOSU navigation. Settings without a supported Home Assistant
command are shown as unavailable rather than simulated.
Version 2.0.4 adds the navigation drawer, add/manage shortcut, face-recognition
menu entry, and a buffered thumbnail refresh to prevent dimming.
Version 2.0.5 avoids custom-element name collisions when the frontend reloads.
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
and the integration's motion sensor. With AOSU linked login, the integration
polls event metadata while video is idle and exposes an Activity event entity
for automations. Up to 100 event metadata records are stored by Home Assistant,
and the panel shows the newest 20 after a browser refresh or HA restart.
Polling does not wake the camera or fetch cloud clips; cloud indexing and
account access can delay or prevent events. Without that source,
motion is an image-change estimate available only during live video. Motion
events are not facial identity or doorbell-ring events. Audio profiles are
configurable in the integration options. The owner confirmed audible audio
through Home Assistant on the tested V8P. Captured conversation-2 packets
(dynamic RTP type 99, 320 bytes at roughly 100 packets/s) and the app's
16 kHz mono PCM16 callback metadata strongly support PCM16 as the working
profile, while the proprietary RTP mapping remains an inference.

The panel's press-and-hold Talk control captures microphone audio in the
browser and sends PCM16 through the current P2P session. It follows Tuya's
`startAudioTalk`, `sendAudioTalkData`, and stop API sequence, with the V8P
profile statically mapped to 16 kHz mono PCM16 from APK metadata. The host-side
uplink framing is not confirmed on a live camera yet. Browser microphone access
requires HTTPS or localhost. The Activity history includes explicitly labeled
doorbell events when AOSU indexes them. Face recognition is supplied by optional
Frigate. The Facial Recognition page can show
Frigate face snapshots as circular images and enroll each event under a known
or new person name. Configure the Frigate URL, camera name, and AOSU camera in
the integration options. Frigate must analyze the existing go2rtc stream,
enable face recognition and retained snapshots, and publish MQTT updates to
Home Assistant. Enrollment requires a Frigate admin account. This feature
does not create another camera session. Frigate face recognition requires AVX
and AVX2; a Pi 4 needs a separate compatible Frigate host. The optional face-alert blueprint can route
Frigate MQTT results into HA notifications and the camera logbook.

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
