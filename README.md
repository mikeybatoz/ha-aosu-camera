# AOSU Camera Suite and Tuya IPC P2P

<!-- ha-marketplace:exclude-start -->
[![CI](https://github.com/mikeybatoz/ha-aosu-camera/actions/workflows/ci.yml/badge.svg)](https://github.com/mikeybatoz/ha-aosu-camera/actions/workflows/ci.yml)
[![GitHub release](https://img.shields.io/github/v/release/mikeybatoz/ha-aosu-camera)](https://github.com/mikeybatoz/ha-aosu-camera/releases/latest)
[![Sponsor](https://img.shields.io/badge/Sponsor-%E2%9D%A4-db61a2?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/roquerodrigo)

[![Open your Home Assistant instance and show the add app repository dialog with a specific repository URL pre-filled.](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fmikeybatoz%2Fha-aosu-camera)
<!-- ha-marketplace:exclude-end -->

Watch your Tuya and Smart Life cameras in Home Assistant, including the ones
the official Tuya integration cannot stream. Pet feeders and other low-cost
Tuya cameras often have no cloud RTSP link, so the official integration shows
no picture for them. This integration opens the same peer-to-peer video
session the Tuya app uses, and gives you live video, snapshots and a motion
sensor for each camera. The protocol lives in the companion library
[tuya-ipc-p2p-sdk](https://github.com/roquerodrigo/tuya-ipc-p2p-sdk).

This fork adds the **AOSU Camera Suite** Home Assistant App and an AOSU-inspired
sidebar panel. The panel is a view over the existing camera entity: thumbnails
use the cached frame, and tapping the preview opens Home Assistant's native Live
View. The App installs or upgrades the integration; it does not start a second
camera session.

**Latest release — 2.1.1** improves the Doorbell alerts & chime menu with
model-specific HomeBase and doorbell tone controls, linked-device discovery,
and Ring Studio presets for Home Assistant playback. Physical custom MP3
uploads remain exploratory. See [the changelog](CHANGELOG.md) for details.

This is an unofficial integration. It is not affiliated with or supported by
Tuya, and it uses the same cloud API and video protocol as the Tuya app, which
Tuya can change at any time.

## Features

- See live video and snapshots from every camera on your Tuya account, added
  automatically when you sign in.
- Get a motion sensor for each camera, even though these cameras report no
  motion of their own. In AOSU-linked mode, best-effort polling of the account's
  event index can update motion while video is idle; use the motion sensor or
  per-camera Activity event entity in automations. Delivery depends on AOSU
  account access and indexing latency.
- Use the panel's **Doorbell alerts & chime** menu for supported tone and
  volume controls when the account reports the matching device data points.
  The Activity event entity exposes a distinct `ring` event when AOSU's cloud
  event record explicitly identifies a button press. The HomeBase plays its
  own paired chime; Home Assistant automations can use `ring` to send a phone
  notification or play audio on another media player. The menu links to a
  ready-to-configure automation blueprint that does both. Tuya documents the
  standard low-power doorbell DPs ([155 pairing, 156 ringtone, 157 volume,
  165 bell selection](https://developer.tuya.com/en/docs/iot-device-dev/doorbell_solution?id=Kayamyivh15ox)). APK inspection of AOSU 5.11.41 shows model-specific mappings: H2L uses DP123 for HomeBase volume and DP124 for its station ringtone; V8P uses DP232 for HomeBase volume and shared DP234 for station (`s`/`su`) and doorbell (`b`/`bu`) ringtone lists. V8P does not define the generic pairing DP155. DP157 remains a separate device-reported chime control. The integration exposes only controls backed by reported data and writes the APK's selected tone field. The menu shows controls linked to the selected doorbell. Ring Studio creates downloadable WAVs for Home Assistant media playback; it does not upload audio to the physical HomeBase or doorbell. Chime entities
  can appear after a later cloud capability refresh, and their state is read
  back from reported DPs after a setting is sent. If the AOSU identity handoff
  did not include a camera serial, enter the
  printed serial in integration options to enable AOSU event polling for a
  single configured camera.
- Review Frigate face snapshots in the Facial Recognition page below the camera
  card, then assign a known person or enroll a new name. Frigate analyzes the
  existing go2rtc stream; it does not start a second camera session or unlock
  AOSU's paid cloud features.
- Keep battery cameras asleep between views: cached dashboard previews do not
  wake the camera, and **Keep connected** remains an explicit option.
- Use a Raspberry Pi-tuned HEVC decode path with FFmpeg frame threading and a
  bounded input queue. Five-second decode/drop counters help diagnose playback
  on the host.
- Use press-and-hold push-to-talk from the sidebar panel. It sends microphone
  audio through the existing P2P session, without opening a second connection;
  the current V8P uplink profile still needs confirmation on a live camera.
- Use the panel’s **Contact Us** page to copy a message draft and open the
  project’s GitHub contact form or Home Assistant community topic. Review and
  submit the message yourself; it is never sent automatically.
- Receive conversation-2 packets on the same P2P session, with configurable
  audio interpretations and a per-camera diagnostic sensor. The owner has
  confirmed audible audio through Home Assistant on the V8P; other models and
  the proprietary wire-codec mapping remain unverified.
- Add the cameras to HomeKit through the HomeKit Bridge, and play them in any
  dashboard card that uses Home Assistant's video stream.
- Choose between instant video and sharing the camera with the Tuya app.
- Get a repair notice when a camera stops answering and has to be unplugged.

## AOSU Camera Suite App

The App gives Home Assistant OS users one place to install or update the
integration and open its camera panel. It supports `aarch64` and `amd64` and
builds on the Home Assistant host. It does not run Android, BlueStacks, Frida, a
second camera client, or a separate video pipeline.

### Install on Home Assistant OS

1. Select the **Add AOSU Camera Suite to Home Assistant** badge above. It opens
   Home Assistant's add-app-repository dialog with this repository filled in.
   Confirm the repository, then open **Settings → Apps → App Store**.
2. Find **AOSU Camera Suite** and install it.
3. Open the App and let it install or upgrade the custom integration. If it
   asks, restart Home Assistant Core once.
4. Go to **Settings → Devices & services → Add integration**, choose **Tuya IPC
   P2P**, sign in, and select the cameras.
5. Open **AOSU Camera** in the sidebar. Select a camera; its preview is passive
   until you tap it to open Home Assistant's native live player.

The App is the recommended install path for Home Assistant OS. It installs or
updates the integration used by the camera panel; it does not create a second
camera client or video stream. Existing HACS users can continue using their
current integration. A manual integration install is also documented below.

### Current feature boundary

The panel includes a Devices home, camera-specific Live View, Events, and nested
camera settings menus modeled on the AOSU navigation, with a hamburger drawer,
grouped account, camera, community, and project links, a Contact Us form that
copies a draft and opens GitHub or the Home Assistant forum for the user to
review and submit, an add/manage shortcut, and a Facial Recognition entry. The
menus display Home Assistant entities and clearly label settings the bridge
cannot change.
Camera tiles stay passive until tapped; playback still uses the existing camera
entity. The panel also shows recent camera activity, audio packet status,
and press-and-hold push-to-talk. Talkback captures browser
microphone audio and sends it through the camera's existing P2P session; it does
not open a second camera connection. The AOSU V8P talk profile is statically
mapped to 16 kHz mono PCM16 from the app's reported audio parameters. The P2P
uplink has not yet been confirmed against a live camera. Face snapshots and
enrollment are available through the optional Frigate-backed page described
below. The **Doorbell alerts & chime** menu reads and writes only reported DPs:
generic Tuya controls (155 pairing, 156 ringtone, 157 volume, 165 bell
selection) and APK-mapped AOSU controls (V8P 232/234, H2L 123/124). AOSU event records with explicit doorbell/ring labels are exposed
as `ring` events on the Activity entity; confirm the label and timing with a
real V8P button press before relying on ring alerts.

## Requirements

- Home Assistant 2026.8.2 or newer.
- A Tuya or Smart Life account that signs in with an email and a password,
  with the cameras added to it.
- Internet access for Home Assistant. The account, the camera list and the
  video all go through Tuya's cloud.

<!-- ha-marketplace:exclude-start -->
## Installation

### HACS or manual integration install

The repository also contains the Home Assistant App, so use the App repository
button above for the complete Home Assistant OS setup. If you only want the
integration on a HACS-supported setup, add this GitHub repository as a custom
repository of type **Integration**, install **Tuya IPC P2P**, and restart Home
Assistant. Otherwise, use the manual install below.

### Manual

1. Download `tuya_ipc_p2p.zip` from the
   [latest release](https://github.com/mikeybatoz/ha-aosu-camera/releases/latest).
2. Extract it into `config/custom_components/tuya_ipc_p2p/`.
3. Restart Home Assistant.

Keep any rollback copy outside `config/custom_components/`. Home Assistant
scans each directory there as a possible integration; a backup with the same
manifest domain can make it import the wrong package path.
<!-- ha-marketplace:exclude-end -->

## Configuration

Go to **Settings → Devices & services → Add integration**, search for
**Tuya IPC P2P** and sign in with the account the cameras belong to.

For an AOSU account, enable **Try AOSU linked login (experimental)**. The
config flow accepts that user's AOSU email and password. The integration signs
in to AOSU, reads the linked Tuya username and country code from the response,
then uses the entered password for the linked Tuya UID login. It does not
extract a separate Tuya password from the AOSU app.

**AOSU app profile:** AOSU-linked login also needs a shared app identity/signing
profile, separate from a user's password or session token. The public checkout
does not bundle this private material. Advanced users can create it locally
from their own 64-bit AOSU app 5.12.11 with the one-time
[profile handoff helper](tools/aosu_profile_handoff/README.md), then copy it to
`/config/.aosu_tuya_profile.json`. That helper requires a rooted or
Frida-enabled Android runtime; it does not capture account credentials, tokens,
device IDs, or video. Users without that setup still need an authorized
profile distribution path; an iOS-only user cannot run this helper. The
integration reports a distinct profile error instead of telling them their
password or region is wrong. Users with a
separately supported Tuya/Smart Life account can turn off **Try AOSU linked
login** and use standard Tuya login; that is not a substitute for an AOSU-only
account.

The profile helper is experimental: it has synthetic local tests, but has not
yet been verified against a live AOSU app process in this checkout. Do not
assume it completes linked login until that live test succeeds.

The helper uses the matching app runtime because static APK inspection alone
did not reproduce the native-initialized signer profile. It runs synthetic
checks before writing the private profile; it does not validate the AOSU/Tuya
account login or camera stream. Users enter their own credentials in Home
Assistant. The optional device-identity handoff JSON is separate and does not
replace this app profile. Standard Tuya account login does not need it.

Profile setup and device compatibility status are documented in
[`docs/aosu-apk-onboarding.md`](docs/aosu-apk-onboarding.md).

A fresh AOSU login and first Live View were observed on 2026-12-09 using a
metadata-only observer. Both AOSU login and the app's linked Tuya login
completed successfully. The first view then called Tuya's
`smartlife.m.rtc.config.get` v1.0 action with a `devId` field, followed by
`smartlife.m.rtc.log`; decoded frames arrived at 2048×1536 and 20 fps. The
reported codec ID was 20, whose mapping is not confirmed. Request and frame
values, credentials, tokens, keys, and media bytes were discarded.

The observed AOSU first-view exchange uses the direct Tuya IPC P2P path. The
AOSU-bundled `ThingApiParams` rewrites logical `thing.*` method names to
`smartlife.*` before sending them, so the standalone gateway client applies the
same wire-name conversion to its login methods and uses the observed
`smartlife.m.rtc.config.get` action. The separate Agora `getPlayInfo` path
returned an empty channel list in an earlier attempt and is not required by the
experimental direct-P2P path.

On the maintainer's Home Assistant OS host, the V8P P2P session has delivered
HEVC access units to the decoder, which produced JPEG frames. Conversation-2
records also arrive on that same session. The maintainer's V8P account path has
been exercised; C9E firmware 2.2.12 and other accounts/models have not been
validated. Fresh AOSU-linked setup requires the user's own credentials and a
compatible app profile. The experimental helper is designed to create a
private profile from the supported 5.12.11 app build using a Frida-enabled
Android runtime, but it has not been live-verified in this checkout. C9E
firmware 2.2.12 remains untested. Live playback remains an experimental
compatibility path, not an AOSU-supported API.

This is separate from AOSU's supported interfaces. AOSU says its
[battery-powered cameras](https://community.aosulife.com/t/2k-wi-fi-camera-home-assistant-integration/5826/5),
including the V8P, do not provide RTSP, ONVIF, or NAS/NVR access; its published
options are the AOSU app or local aosuBase. The direct Tuya P2P path here is an
experimental compatibility attempt, not an AOSU-supported API.

| Field                | What to enter                                                                 | Default |
|----------------------|-------------------------------------------------------------------------------|---------|
| Try AOSU linked login (experimental) | Legacy direct-Tuya experiment; it is not the AOSU Agora playback path | On      |
| Email                | The email for the selected account                                           |         |
| Password             | The password for the selected account                                        |         |
| Country code         | Calling code: `1` for US (`+1` also accepted), `55` for Brazil                 |         |
| Region               | The account's Tuya data center                                                | US      |

Home Assistant checks the account once and lists the compatible cameras by
name and device ID. Choose which cameras to add; all are selected by default.
Only the selected cameras are saved in this integration entry. Setup fails if
the account has no compatible cameras.

The selected camera list is kept, not checked again at every restart. When you
add a camera to the account or remove one, use **Reconfigure** to refresh the
integration's inventory. Reconfigure includes all compatible cameras returned
by the account and also lets you change the password, country code or region,
as long as you sign in to the same account.

If Tuya stops accepting the stored password, Home Assistant asks you to sign
in again. Your cameras are kept.

## Options

Open the integration and select **Configure**. Changes apply right away.

| Option             | Default | Range                     | Effect |
|--------------------|---------|---------------------------|--------|
| Keep connected     | Off     | On or off                 | Off leaves battery cameras asleep until you open live view. Dashboard thumbnails use the cached frame and do not wake the camera. On keeps the session open continuously. |
| Motion sensitivity | 6       | 1 to 60, in steps of 0.5  | How much a frame has to stand out from a quiet scene to count as motion. Lower catches more and gives more false alarms. |
| Scan interval      | 300 s   | 60 s or more              | How often the account is checked for camera names, online state and new keys. It does not affect the video. |
| Live audio format | PCM s16le | PCM s16le, G.711 μ-law, G.711 A-law, AAC, or video-only | Receive conversation-2 audio and mux it into the same live stream. PCM 16 kHz mono is the starting profile. Captures show 320-byte RTP payloads near 100 packets/s, consistent with 10 ms PCM16 blocks; payload type 99 is dynamic, so the wire codec remains an evidence-based inference. |
| Audio sample rate  | 16000 Hz | AAC rates from 7350 to 96000 Hz | Input rate FFmpeg assumes. The app's decoded callback reports 16 kHz mono PCM. |
| Audio channels     | 1       | 1 or 2                     | Input channel count FFmpeg assumes; the app's decoded callback reports mono. |

These cameras accept one connection at a time. With **Keep connected** off,
dashboard thumbnails do not start a session. Use a Picture Entity card with
`camera_view: auto`; tapping the card opens its live-view dialog, which starts
the session and sends the AOSU low-power wake sequence. Home Assistant releases
the session one minute after the last live viewer leaves. Set `camera_view:
live` only if you want the dashboard itself to keep the camera awake while the
view is open.

## Entities

Each camera becomes a device with the name it has in the Tuya app.

| Entity      | Type          | Shows                  | Notes |
|-------------|---------------|------------------------|-------|
| Camera name | Camera        | Live video, snapshots  | Also offers a video stream for HomeKit and dashboard cards |
| Motion      | Binary sensor | Detected or Clear      | Combines live-frame detection with recent AOSU event metadata when linked login and event access are available. |
| Activity event | Event       | One event per new AOSU activity record | Event entity changes for each newly indexed activity; video does not need to be open. |
| Audio channel records | Sensor | Decrypted conversation-2 record count for the active session | Diagnostic only; includes RTP payload-type counts and framing/decrypt counters, never audio payload bytes. |

Camera and motion entities are unavailable while the Tuya account reports the
camera as offline. The motion sensor also needs either a live stream or a
recent successful AOSU event poll. The Activity event entity is available only
when that account event source answers. The audio diagnostic sensor follows
account availability and reports per-session counters.

### Standby motion events

With **AOSU linked login** and an unambiguous camera-to-serial mapping, the
integration polls AOSU's event-card index every 30 seconds without opening or
keeping alive a P2P camera session. It reads event IDs, timestamps, and type
metadata only. The integration keeps the latest 100 metadata records in
Home Assistant storage and exposes the newest 20 on the Activity event entity,
so the panel's Events page survives browser refreshes and Home Assistant
restarts. It does not retain thumbnails or clips or bypass AOSU storage access.
Cloud indexing and account entitlements can delay or prevent delivery, so this
is not a guaranteed real-time push notification. For each new event, Home
Assistant updates the Motion binary sensor and emits the camera's Activity
event entity. Use the event entity when an automation should run for every
record, including events that arrive while the binary sensor is already on.

Example automation trigger:

```yaml
alias: AOSU camera activity alert
triggers:
  - trigger: state
    entity_id: event.video_doorbell_activity
actions:
  - action: persistent_notification.create
    data:
      title: Camera activity
      message: >-
        AOSU reported activity at
        {{ trigger.to_state.attributes.event_time }}.
mode: queued
```

Replace the entity ID with the Activity event entity created for your camera.
Standard Tuya login has no AOSU event source, so its image-change detector can
only run while video is open. The AOSU event source is based on the app's
authenticated event-list API and still needs confirmation on the target
account/camera; if the account lacks event access, it will remain unavailable.

### Event-gated Frigate analysis

The optional [Frigate event-window blueprint](blueprints/automation/ha-aosu-camera/aosu_motion_event_frigate_window.yaml)
turns a Frigate camera on when this integration emits a new AOSU Activity event,
then turns the whole Frigate camera off after a short window. Repeated events
extend that window. It uses Frigate's existing MQTT `enabled/set` control and
the existing go2rtc restream; it does not add another Tuya P2P client. This
keeps event metadata in Home Assistant and video analysis in the Frigate
consumer. Import
the blueprint, select this camera's Activity event entity, and enter Frigate's
configured camera ID. Frigate MQTT must be available in Home Assistant.

This is event-triggered analysis, not pre-event recording: the AOSU event index
is polled every 30 seconds, so Frigate may start after the person has already
left. The current Pi 4 host also does not meet Frigate's documented AVX2 CPU
requirement for its face-recognition models; run Frigate recognition on an
AVX2-capable host. The AOSU panel now has a **Facial recognition** page with
round face snapshots and a person picker. Select an existing name or add a
new one; Save enrolls that event's face crop in Frigate. To connect it, open
the integration's options and set the Frigate URL, Frigate camera name, and
the AOSU camera to pair. Add Frigate credentials if login is enabled. Frigate
must receive the existing go2rtc stream, have face recognition and snapshots
enabled, and publish MQTT updates to Home Assistant. Enrollment requires a
Frigate admin account. Face images and recognition models stay in Frigate;
Home Assistant stores only a bounded list of event IDs and metadata. This
page does not start another AOSU/P2P session or keep the battery camera awake.
Recognition therefore happens only while Frigate is receiving and analyzing
the existing stream. The optional [face alert blueprint](blueprints/automation/ha-aosu-camera/frigate_face_recognition_alert.yaml)
can also turn recognition results into a Home Assistant notification and
logbook entry.

## AOSU Camera Suite app and panel

The repository includes a Home Assistant App that installs the integration
source on a fresh Home Assistant system. Add this repository to the Home
Assistant Apps store and install **AOSU Camera Suite**. Home Assistant builds
the small app image locally from the bundled Dockerfile; users do not need a
separate container registry or image package. Open its web UI and restart
Home Assistant Core once if the app copied new integration files.
Then add **Tuya IPC P2P** from **Settings → Devices & services**, sign in with
the camera owner's AOSU-linked account, and select the cameras. Open **AOSU
Camera** from the sidebar for the app-style camera panel. The app installation
bundles the camera integration and panel; first-time account login remains in
Home Assistant's native config flow.

The app installs the integration if it is missing. If it finds an older
version, it makes a timestamped copy under config/backups/aosu_camera_suite
before upgrading. Same-version, newer, or unversioned installations are left
untouched.

The panel uses the same Home Assistant camera entity and the integration's
existing supervised session. It does not create another P2P client or a second
camera entity. The live page follows the AOSU-style dark blue layout, camera
selector, live view, events, talk and settings sections. Events can come from
AOSU's account event index while the camera is idle, or from live-frame motion
detection while a stream is open. Explicitly labeled doorbell press events are
published as the `ring` type on the Activity event entity; this still needs a
real V8P button-press capture to confirm AOSU's event label and timing. The
Doorbell alerts & chime menu exposes only controls reported by the linked
account. The APK-backed V8P mappings are HomeBase volume DP 232, shared
HomeBase/doorbell ringtone DP 234, and doorbell speaker volume DP 157; H2L
HomeBase settings use DPs 123/124. V8P does not advertise pairing DP 155, so
pairing remains part of AOSU device setup. The automation blueprint lets you
choose a notification target and Home Assistant media player/sound.

The panel's Talk control captures microphone audio only while the user holds the
button. It requests browser microphone permission, resamples to 16 kHz mono
PCM16, and calls the integration's talk services. The integration starts the
Tuya talk command on the existing stream, sends PCM in 320-byte records, and
sends the stop command when released. An idle watchdog stops talk if the browser
disappears. This path is based on Tuya's documented `startAudioTalk`,
`sendAudioTalkData`, and stop APIs plus the APK's static call path; it has not
been confirmed against the live AOSU V8P. Microphone permission requires a
secure Home Assistant URL (HTTPS or localhost). Face identities come from
Frigate recognition and user enrollment, not from an inference made by this
integration. See
[aosu_camera_app/DOCS.md](aosu_camera_app/DOCS.md) for app installation and
current capability limits.

### Live audio

Each configured camera has a diagnostic **Audio channel records** sensor. The
entity shows how many decrypted conversation-2 records arrived in the current
session, the byte count, recent record lengths, decryption failures, recognized
RTP packet count, empty-payload RTP headers, payload-type counts and standard
codec interpretations, parser rejections, and time since the last record. It
never publishes audio payload bytes as entity attributes. Open
the camera entity to start the same session as video and watch those counters;
it does not create a second camera connection.

The selected live audio format is fed into a second input of the same FFmpeg
process that encodes camera video. FFmpeg muxes it as AAC into the same MPEG-TS
stream Home Assistant already consumes; the integration does not open another
camera session. Conversation records are reassembled into AV stream records,
RTP headers are parsed, and audio payloads are handed to the configured decoder.
The diagnostic sensor now also reports the first opaque 32-byte record prefix,
recent channel-0 reply headers and audio-related JSON fields, last RTP metadata,
and sequence gaps. It does not retain audio samples or arbitrary control
payloads; these fields are for identifying negotiation and framing.
The [TuyaOpen P2P docs](https://docs.tuyaopen.ai/docs/tuyaopen-core/p2p-api)
assign logical channel 2 to audio and say its audio-frame API carries codec,
sample rate, bit depth, and channel count. The current AOSU session already
delivers decrypted conversation-2 records alongside live video; the host
integration parses those records and feeds the audio into the same viewer
pipeline. The observed RTP payload type is dynamic (`99`), so its codec mapping
is still unknown. Tuya's [`setMute` and `startAudioTalk` APIs](https://developer.tuya.com/en/docs/app-development/avfunction?id=Ka6nuvucjujar)
are distinct: `setMute` controls preview sound, while `startAudioTalk` is the
phone-microphone-to-camera path. The panel's talk control uses that separate
uplink path and shares the existing P2P session.
The Tuya docs' [`Audio data` section](https://developer.tuya.com/en/docs/app-development/avfunction?id=Ka6nuvucjujar#title-23-Audio%20data)
describes `receiveSpeakerEchoData` as microphone PCM collected by the app after
echo cancellation, then optionally sent back to the camera with
`sendAudioTalkData`; it does not document the camera-to-app audio payload.
Malformed records and non-RTP packets are dropped. The APK's native RTP
dispatcher contains AAC, PCM, G.711 μ-law and G.711 A-law unpackers, selected
from the RTP payload type. AOSU starts preview with PCM output, and the Java
callback reports 16 kHz mono, 16-bit output in 320-byte buffers (10 ms), with
audio type `129` (PCM). That is decoded callback output, not by itself proof of
the wire codec. Three sanitized conversation-2 captures show dynamic RTP
payload type `99`, fixed 320-byte payloads, continuous sequence numbers, and
roughly 9–11 ms arrival spacing. This strongly matches 10 ms PCM16 blocks, but
the RTP timestamps do not follow a normal 16 kHz sample-clock increment, so
the negotiated wire mapping remains an inference. The owner has confirmed
that audio is audible in the Home Assistant live player on the tested V8P.
The APK's Java enum labels callback types as PCM `129`, G.711 μ-law `133`, and
G.711 A-law `134`; those are callback metadata, not RTP payload-type
assignments.
The talk command and data framing are statically mapped from the APK but do not
yet have a live-camera acknowledgement capture. The current live capture
reports dynamic RTP payload type 99, which does not identify its codec. PCM
16 kHz mono is the default because it matches the callback metadata and the
captured payload sizing; keep the other options available for different
firmware or models. Standard
RTP types 0 and 8 identify PCMU/PCMA; types 10 and 11 identify L16, as assigned
by [RFC 3551](https://www.rfc-editor.org/rfc/rfc3551.html).
Known codec/rate mismatches are skipped. Empty RTP packets still contribute
their payload type to the sensor because the header can identify a static codec;
they are never sent to FFmpeg as audio. Dynamic payload types (96–127) do not
identify a codec by themselves, so their mapping must come from negotiated
session metadata or another confirmed capability field. Tuya's
[intercom format rule](https://support.tuya.com/en/help/_detail/Keq7as484quc1)
is specifically for app-to-camera audio (8 kHz G.711U or 16 kHz PCM); it does
not identify the camera-to-app wire codec. The APK's AAC unpacker skips four
bytes after the fixed RTP header and wraps the remaining access unit in ADTS;
the AAC profile mirrors that transformation. FFmpeg converts accepted audio to
AAC in the same MPEG-TS stream as video. For PCM, 16 kHz mono is the starting
profile from the app callback. Microphone talkback is a separate uplink path.
A still image or MJPEG preview has no audio track; play the
Home Assistant live video stream to hear the muxed audio. Check the diagnostic
sensor's RTP payload-type counts and Home Assistant's FFmpeg logs if the
selected profile does not decode cleanly. These options apply to every camera
under that account entry.

## Optional: add a camera to your Home Assistant dashboard

Add a standard **Picture Entity** card and select the camera entity created by
this integration. For example, if Home Assistant assigned the entity ID
`camera.video_doorbell`, the card YAML is:

```yaml
type: picture-entity
entity: camera.video_doorbell
camera_view: auto
show_state: false
tap_action:
  action: more-info
```

For another camera or account, replace that entity ID with the one shown under
**Settings → Devices & services → Tuya IPC P2P**. You can also add the card in
the dashboard editor without YAML: **Add card → Picture Entity → Entity**,
choose the integration's camera, and leave the camera view on **Auto**. Tapping
the card opens live view. Setting the card to **Live** starts streaming as soon
as the dashboard renders it, which keeps a battery camera awake for as long as
that view is open.

For a complete one-view dashboard example, see
[`examples/aosu-camera-dashboard.yaml`](examples/aosu-camera-dashboard.yaml).
Change `camera.video_doorbell` to the entity ID Home Assistant assigned to your
camera before importing the view.

## How it works

Home Assistant signs in to your Tuya account and checks it at every scan
interval for the name and online state of each camera. When you re-pair a
camera, it gets a new key, and Home Assistant picks it up on the next check.
If Tuya's cloud stops answering for less than five minutes, your cameras keep
their last known state instead of turning unavailable.

The video does not depend on that check. The camera sends encrypted RTP
messages through Tuya's relay. Home Assistant decrypts the messages, unwraps
RTP payload type 95, and reassembles HEVC (H.265) NAL units into Annex-B access
units. Its ffmpeg decodes those access units to JPEG for snapshots and motion
detection. The decoder uses four FFmpeg threads and a 12-access-unit queue to
absorb short scheduling bursts without allowing an unbounded backlog. It logs
submitted, decoded, and dropped access-unit counts every five seconds. On the
maintainer's Raspberry Pi 4 with the V8P, stable intervals have decoded about
14–15 frames per second; temporary overload can still drop access units. For
HomeKit and players that need H.264 video, Home Assistant then
encodes the JPEG frames with ffmpeg only while something is watching; that
local stream is served on loopback. When live audio is enabled, decrypted KCP
conversation-2 records pass through the APK-derived AV record and RTP parsers.
Parsed RTP audio payloads are sent to a second input in the same per-viewer
FFmpeg process using the selected PCM/G.711/AAC interpretation, then muxed as
AAC alongside video. The AAC path removes
the four-byte prefix and prepends an ADTS header in the same way as the APK's
native unpacker. The parser has synthetic-
vector coverage. The saved captures provide strong packet-size/cadence evidence
for PCM16 at 16 kHz, and the owner confirmed audible output through Home
Assistant on the V8P. RTP payload type 99 remains dynamically assigned, so
this codec mapping is not claimed as a protocol-level guarantee for other
firmware or models.

When the connection drops, Home Assistant reconnects on its own, waiting a
little longer after each failed attempt.

When the live session is open, the integration can also estimate motion from
the received pictures. In AOSU-linked mode, the idle event source comes from
new event metadata reported by the authenticated AOSU account API; it does not
keep the battery camera awake.
A picture of a busy scene takes more space than a picture of a quiet one, so
the sensor compares the size of each picture with the one before. It learns
how much a quiet scene varies, following the camera from day into night, and
turns on when two pictures in a row stand out by more than **Motion
sensitivity** times that amount.

## Troubleshooting

**Sign-in fails with "The email, password, country code or region is wrong".**
Enter `1` for a US account (`+1` is also accepted), and select the region where
the account was created.

**Setup says no device on the account answers.** None of the devices on the
account answered as a camera this integration can stream. Check that you
signed in with the account the cameras belong to.

**A camera I added to the account does not appear.** The camera list is only
refreshed when you select **Reconfigure** on the integration.

**The camera is unavailable.** The Tuya account reports it as offline. Check
that it has power and Wi-Fi.

**The motion sensor is unavailable.** It needs a live video stream, or an
AOSU-linked login whose event index is currently reachable for this camera.
Standard Tuya login does not provide the AOSU standby event source. AOSU event
access and indexing can depend on the account, model, and service plan.

**The Tuya app cannot connect to the camera.** **Keep connected** is holding
the camera. Turn it off to share the camera with the app.

**The picture stops and comes back.** The connection dropped and Home
Assistant reconnected. A log line with `close_reason=12` means the camera
was still holding the previous connection, and a later attempt gets through.

**Live video looks choppy.** Check the `HEVC pipeline` counters in the Home
Assistant log. `dropped` counts compressed HEVC access units discarded when the
decoder queue fills; repeated increases mean the host briefly cannot keep up.
The tested Pi 4/V8P path typically decodes about 14–15 frames per second when
stable, but performance varies by host and camera stream.

**A repair says the camera needs to be power cycled.** After 10 refused
attempts in a row, these cameras stop answering anyone, the Tuya app included,
until they are unplugged. Unplug the camera for a few seconds and plug it back
in. Meanwhile Home Assistant only tries again every 15 minutes, and the notice
goes away once video returns.

**Live-frame motion triggers too often, or misses movement.** Raise **Motion
sensitivity** to get fewer false alarms, or lower it to catch more. The image
detector cannot tell a cat from the lights coming on. AOSU event metadata is
camera-classified, but can arrive late or be unavailable for some accounts.

**HomeKit does not offer recording.** HomeKit only records cameras that have a
motion sensor. In the HomeKit Bridge options for the camera, link it to the
camera's **Motion** sensor.

**Something else is wrong.** Download the diagnostics from the integration's
menu and attach them to an
[issue](https://github.com/roquerodrigo/ha-tuya-ipc-p2p/issues), along with
the log after you select **Enable debug logging** on the integration. The
email, password, country code and camera keys are removed from the
diagnostics.

## Known limitations

- A camera accepts one connection at a time, so Home Assistant and the Tuya
  app cannot use it at the same time.
- Audible incoming conversation-2 audio is confirmed on the V8P, but the exact
  wire-codec mapping and push-to-talk uplink remain model-dependent and are not
  fully verified. Camera and chime controls appear only when exposed by the
  device and account.
- The motion sensor reacts to any change in the picture, not only to people or
  animals.
- Tuya can change its cloud API or the video protocol at any time, which can
  break the integration until it is updated.

## Support

This integration is built and maintained on personal time, on hardware bought
for the purpose. If it is useful to you, consider
[sponsoring the work](https://github.com/sponsors/roquerodrigo). It keeps the
devices, the testing and the releases coming.

Report bugs and request features on the
[issue tracker](https://github.com/roquerodrigo/ha-tuya-ipc-p2p/issues).

<!-- ha-marketplace:exclude-start -->
## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for the development setup and
workflow, and [CODE_STYLE.md](CODE_STYLE.md) for the code conventions.

## License

[MIT](LICENSE)
<!-- ha-marketplace:exclude-end -->
