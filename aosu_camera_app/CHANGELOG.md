# AOSU Camera Suite App Changelog

## 2.1.0 - Unreleased

- Improve HEVC-to-JPEG playback on Raspberry Pi 4 with FFmpeg frame threading,
  a bounded 12-access-unit queue, and five-second decoder/drop diagnostics.
- Show AOSU-indexed activity in the existing motion sensor while video is idle.
- Provide a per-camera Activity event entity for automations. Polling uses event
  metadata only and does not wake the camera or fetch cloud recordings.
- Store a bounded event metadata timeline in Home Assistant so the panel can
  restore recent activity after reloads and restarts.
- Include optional Frigate blueprints for bounded event analysis and face
  notifications through the existing go2rtc camera path.
- Add a Facial Recognition page with circular face snapshots and Frigate-backed
  controls to label an event with a known or new person name, using the
  existing camera stream rather than creating another P2P session.
- Face recognition requires a compatible Frigate host with AVX and AVX2, MQTT,
  snapshots, and face recognition enabled; Raspberry Pi 4 cannot run Frigate's
  documented CPU face-recognition model.
- Label cloud event availability and indexing delay as best effort until verified
  on the target account and camera.

## 2.0.6

- Move Facial Recognition to a feature card below the camera on the Devices
  page. Its details view clearly reports that face events are not yet exposed.

## 2.0.5

- Version the panel custom-element name to avoid frontend registration
  collisions when the module is refreshed.

## 2.0.4

- Prevent thumbnail dimming by keeping the visible image during refresh and
  swapping the replacement only after it loads.
- Add a hamburger navigation drawer, menu icons, add/manage-camera shortcut,
  and Facial Recognition settings entry.

## 2.0.3

- Add app-style Devices, Live View, Events, and nested camera settings menus.
- Show only information the integration exposes and label unsupported camera
  settings as unavailable.
- Keep device tiles passive and preserve the existing on-demand camera session.

## 2.0.2

- Add experimental press-and-hold microphone talkback on the existing camera session.
- Fix Python exception syntax in the App installer and status server so they run on Python 3.
- Keep the talk uplink marked experimental pending live-camera confirmation.

## 2.0.1

- Fix thumbnail blinking while the panel refreshes the cached camera image.

## 2.0.0

- First public App release for Home Assistant OS (`aarch64` and `amd64`).
- Installs or updates the existing Tuya IPC P2P integration with a backup.
- Opens the integration's AOSU-inspired sidebar panel through Home Assistant.
- Uses the existing camera entity/session; it does not start its own camera client.
- Fixes Docker build paths to match the App's build context.
