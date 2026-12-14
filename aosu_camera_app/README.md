# AOSU Camera Suite

[![Open your Home Assistant instance and show the add app repository dialog with a specific repository URL pre-filled.](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fmikeybatoz%2Fha-aosu-camera)

Select the badge to add this app repository, then install **AOSU Camera Suite**
from **Settings → Apps → App Store**.

An optional Home Assistant App for installing/updating the AOSU-compatible
Tuya IPC P2P integration and opening its camera panel.

The App does not connect to the camera. The existing integration remains the
only camera session and video pipeline. After installing the App, add the
**Tuya IPC P2P** integration and sign in through its Home Assistant setup flow.
Then open **AOSU Camera** from the sidebar.

The panel provides a Devices home, Live View, Events, and nested camera settings
menus modeled on the AOSU navigation, with a hamburger drawer, menu icons, an
add/manage shortcut, and a Facial Recognition entry. It reuses the integration's camera
entities, cached snapshots, audio packet status, and motion entity. AOSU-linked
accounts can also report indexed activity events while video is idle. Settings
the bridge cannot control are labeled unavailable. Tap a camera tile to open
Home Assistant's native Live View. Press and hold Talk to send microphone audio through the same
P2P session. The talk uplink is based on Tuya's talk API and the APK's static
call path, but still needs confirmation on a live V8P. Browser microphone
access requires HTTPS or localhost. The Facial Recognition page can show round
Frigate face snapshots and enroll them under a person name. Frigate must be
configured separately to analyze the existing go2rtc stream and publish MQTT
events; it does not create another camera session. Doorbell-ring history is
not implemented. AOSU linked-login provisioning may require a
maintainer-provided identity profile that is not included here.

Frigate face recognition is a separate local feature; it does not unlock or
replace AOSU's paid cloud services.

For AOSU-linked accounts, the Activity entity retains up to 100 event metadata
records in Home Assistant storage; the panel displays the latest 20 after a
browser refresh or Home Assistant restart. It does not store event media. The
repository also includes an optional automation blueprint that briefly enables
an existing Frigate camera through MQTT after an AOSU event, using the existing
go2rtc restream and the integration's single camera session.

The integration's HEVC decoder uses four FFmpeg threads and a bounded
12-access-unit queue, with five-second submitted/decoded/drop counters in the
Home Assistant log. On the maintainer's Raspberry Pi 4 and V8P, stable intervals
have decoded about 14–15 frames per second; short overload bursts can still drop
access units.
