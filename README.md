# Tuya IPC P2P

<!-- ha-marketplace:exclude-start -->
[![CI](https://github.com/roquerodrigo/ha-tuya-ipc-p2p/actions/workflows/ci.yml/badge.svg)](https://github.com/roquerodrigo/ha-tuya-ipc-p2p/actions/workflows/ci.yml)
[![GitHub release](https://img.shields.io/github/v/release/roquerodrigo/ha-tuya-ipc-p2p)](https://github.com/roquerodrigo/ha-tuya-ipc-p2p/releases/latest)
[![Sponsor](https://img.shields.io/badge/Sponsor-%E2%9D%A4-db61a2?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/roquerodrigo)

[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=roquerodrigo&repository=ha-tuya-ipc-p2p&category=integration)
<!-- ha-marketplace:exclude-end -->

Watch your Tuya and Smart Life cameras in Home Assistant, including the ones
the official Tuya integration cannot stream. Pet feeders and other low-cost
Tuya cameras often have no cloud RTSP link, so the official integration shows
no picture for them. This integration opens the same peer-to-peer video
session the Tuya app uses, and gives you live video, snapshots and a motion
sensor for each camera. The protocol lives in the companion library
[tuya-ipc-p2p-sdk](https://github.com/roquerodrigo/tuya-ipc-p2p-sdk).

This is an unofficial integration. It is not affiliated with or supported by
Tuya, and it uses the same cloud API and video protocol as the Tuya app, which
Tuya can change at any time.

## Features

- See live video and snapshots from every camera on your Tuya account, added
  automatically when you sign in.
- Get a motion sensor for each camera, even though these cameras report no
  motion of their own. Use it in automations, or to let HomeKit record.
- Add the cameras to HomeKit through the HomeKit Bridge, and play them in any
  dashboard card that uses Home Assistant's video stream.
- Choose between instant video and sharing the camera with the Tuya app.
- Get a repair notice when a camera stops answering and has to be unplugged.

## Requirements

- Home Assistant 2026.8.2 or newer.
- A Tuya or Smart Life account that signs in with an email and a password,
  with the cameras added to it.
- Internet access for Home Assistant. The account, the camera list and the
  video all go through Tuya's cloud.

<!-- ha-marketplace:exclude-start -->
## Installation

### Home Assistant Marketplace (recommended)

1. Select the **Open your Home Assistant instance** button above, or go to
   **Settings → Marketplace**, select **Add from link** in the upper right
   corner, enter `roquerodrigo/ha-tuya-ipc-p2p` and select **Add**.
2. Select **Install**.
3. Restart Home Assistant.

The Marketplace comes with Home Assistant 2026.11 and later. On older
versions, add this repository to HACS as a custom repository of type
**Integration** and install it from there.

### Manual

1. Download `tuya_ipc_p2p.zip` from the
   [latest release](https://github.com/roquerodrigo/ha-tuya-ipc-p2p/releases/latest).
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

**AOSU app profile:** AOSU linked login also needs shared app identity, separate
from a user's password or session token. The loader accepts a profile packaged
beside the gateway code; an existing private `/config/.aosu_tuya_profile.json`
takes precedence. The current source checkout does not include that profile.

The APK provides useful package, version, SDK, certificate, and protocol
metadata, but it has not been enough to regenerate the complete native signer
profile from APK bytes alone. One value is initialized by the app's native
security layer. The maintainer bundle built for 5.12.11 combines the matching
APK's provenance with a locally captured profile; it is a private artifact,
not part of this checkout. A release must be version-matched and validated
before users can rely on it. Users should not upload an APK or provide another
person's AOSU login: they enter their own credentials in Home Assistant. The
optional device-identity handoff JSON is separate and does not replace this app
profile. Standard Tuya account login does not need the AOSU profile.

Maintainer APK update and release gates are documented in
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
experimental direct-P2P attempt. That attempt has not yet reproduced media on
the fresh Home Assistant host.

An earlier run displayed live V8P images through `camera.video_doorbell` on one
Home Assistant host. The current fresh-install verification has **not** yet
reproduced media delivery: authentication and control/signaling complete, but
the tested host times out before video frames arrive. Treat live playback from
this checkout as experimental and not yet verified end to end. The dashboard
card below is the same native Home Assistant UI used for the earlier display;
it does not create a stream if the integration has not received frames.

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
| Motion      | Binary sensor | Detected or Clear      | Stays on for 12 seconds after the last movement. Unavailable while the camera is not connected. |

Both entities are unavailable while the Tuya account reports the camera as
offline.

## Home Assistant dashboard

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
detection. For HomeKit and players that need H.264 video, Home Assistant then
encodes the JPEG frames with ffmpeg only while something is watching; that
local stream is served on loopback. The current parser handles video; audio
has not yet been added to the published stream.

When the connection drops, Home Assistant reconnects on its own, waiting a
little longer after each failed attempt.

The cameras report no motion, so the motion sensor reads it from the pictures.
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

**The motion sensor is unavailable.** Motion is only known while the camera is
connected. With **Keep connected** off, that is only while someone is
watching it.

**The Tuya app cannot connect to the camera.** **Keep connected** is holding
the camera. Turn it off to share the camera with the app.

**The picture stops and comes back.** The connection dropped and Home
Assistant reconnected. A log line with `close_reason=12` means the camera
was still holding the previous connection, and a later attempt gets through.

**A repair says the camera needs to be power cycled.** After 10 refused
attempts in a row, these cameras stop answering anyone, the Tuya app included,
until they are unplugged. Unplug the camera for a few seconds and plug it back
in. Meanwhile Home Assistant only tries again every 15 minutes, and the notice
goes away once video returns.

**Motion triggers too often, or misses movement.** Raise **Motion
sensitivity** to get fewer false alarms, or lower it to catch more. The sensor
cannot tell a cat from the lights coming on.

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
- Video only, with no sound and no camera controls.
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
