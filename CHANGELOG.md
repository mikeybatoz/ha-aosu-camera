# Changelog

## [2.1.2] - Unreleased

### AOSU linked-login onboarding

- Report a missing/invalid AOSU app profile separately from bad account
  credentials, country code, or region.
- Add an experimental one-time local profile handoff helper for AOSU app 5.12.11. It reads
  app-level signer material from the user's own Frida-enabled Android runtime,
  verifies synthetic signer/body-key outputs, and writes a private profile
  without capturing account credentials, tokens, camera IDs, or media.
- The helper has passed synthetic local checks but has not yet been verified
  against a live AOSU process. iOS-only onboarding remains unsupported without
  an authorized profile distribution path.
- Document the helper's rooted/Frida runtime requirement and the private
  `/config/.aosu_tuya_profile.json` installation path. The profile is not
  bundled in the public release.
- C9E firmware 2.2.12 remains untested; no model-specific validation is
  claimed.

## [2.1.1] - 2026-12-16

### Doorbell and HomeBase chimes

- Resolve AOSU camera and HomeBase links through the account inventory so each
  doorbell's chime menu shows its own controls.
- Add V8P HomeBase volume (DP 232) and HomeBase/doorbell tone selection
  (DP 234), plus H2L HomeBase volume and tone controls (DPs 123/124) when
  reported by the device. Keep generic Tuya controls available when reported.
- Add Ring Studio presets and WAV previews/downloads for Home Assistant media
  playback. Custom uploads to the physical HomeBase or doorbell remain exploratory.
- Refresh the bundled app integration and correct exception handling in the
  app installer and ingress server.

The model mappings come from APK inspection. Physical tone changes and ring
delivery still require confirmation on each supported device.

## [2.1.0] - Unreleased

### Features

- Add AOSU event-index polling that can update motion while the battery camera's
  P2P video session is idle, without waking the camera or downloading clips.
- Add a per-camera Activity event entity so Home Assistant automations can react
  to each newly indexed event, even when the Motion binary sensor is already on.
- Keep live-frame motion detection as the fallback and expose which source is
  currently available.
- Persist a bounded AOSU event metadata history in Home Assistant storage and
  expose it to the Activity entity so the existing panel timeline survives
  browser and Home Assistant restarts.
- Add an optional automation blueprint to enable Frigate for a short analysis
  window after an AOSU Activity event, then release its viewer.
- Add a Frigate-backed Facial Recognition page with circular event face crops,
  a picker for known people, and enrollment of new names from the existing
  go2rtc stream without opening another camera session.
- Make the Facial Recognition card itself open its page, alongside the Details
  button, and add a one-click Home Assistant App repository badge to the README.
- Restyle the sidebar drawer with grouped account, camera, community, and project
  sections, and add Contact Us drafts for GitHub and the Home Assistant forum.
- Add a dedicated GitHub contact issue form; drafts are copied for review and are
  never submitted automatically.
- Add a dedicated Doorbell alerts & chime menu with cloud-reported HomeBase
  volume, pairing, ringtone, and chime-selection controls, without opening a P2P
  session. Add a single-camera serial option when the AOSU identity handoff did
  not include the camera serial.
- Expose explicitly labeled AOSU doorbell presses as a `ring` event and add an
  automation blueprint that sends a chosen notification before playing selected
  media on a Home Assistant media player.

### Performance

- Thread the HEVC-to-JPEG decoder across four FFmpeg workers and use a bounded
  12-access-unit queue to absorb short scheduling bursts without unbounded live
  delay. Log submitted, decoded, and dropped access-unit counts every five
  seconds for diagnosis. On the maintainer's Raspberry Pi 4/V8P, stable
  intervals decode at about 14–15 frames per second; overload bursts can still
  drop access units.

### Limitations

- AOSU event indexing, account entitlement, and delivery latency have not yet
  been verified on the target camera; this is best-effort cloud metadata, not a
  real-time push guarantee.
- The Frigate blueprint requires an existing MQTT connection and Frigate camera
  configuration; it is not automatically installed or enabled.
- HomeBase chime controls appear only for Tuya data points actually reported by
  the account. The V8P has reported volume (DP 157), but pairing, ringtone, and
  bell-selection data points have not been confirmed on this model. Ring-event
  labels and delivery timing still need validation with a physical button press.
- Face gallery requires Frigate MQTT, face recognition, retained event
  snapshots, and a Frigate camera mapped to the existing go2rtc stream. Face
  recognition itself must run on a CPU with AVX and AVX2; the Raspberry Pi 4
  cannot host Frigate's documented CPU model.

## [2.0.6] - 2026-12-12

### UI

- Move Facial Recognition out of Device Settings and show it as a feature card
  directly below the camera card on the Devices page, with a details view.
- Label facial-recognition support as unavailable until the integration exposes
  face events; the card does not infer identities from video.

## [2.0.5] - 2026-12-12

### Fixes

- Give the refreshed frontend panel a versioned custom-element name so it does
  not collide with the already-registered panel in an open browser document.

## [2.0.4] - 2026-12-12

### Fixes

- Keep the current thumbnail visible until its replacement is loaded, and stop
  rebuilding the camera tile for routine entity-state updates.
- Use an immediate buffered frame swap so the preview does not fade/dim during
  refresh.

### Features

- Add the app navigation drawer, navigation icons, add/manage-camera shortcut,
  and a Facial Recognition settings menu entry.

## [2.0.3] - 2026-12-12

### Features

- Add an app-style Devices home, Live View, Events, and nested camera-settings menus.
- Base the menu categories on the inspected AOSU navigation while showing only
  information and controls the Home Assistant bridge actually exposes.
- Keep device tiles passive; opening Live View still uses the existing camera
  entity and its on-demand session.

### Limitations

- Camera-side settings without an implemented command are identified as unavailable;
  the panel does not display pretend switches or issue guessed commands.

## [2.0.2] - 2026-12-12

### Features

- Add experimental press-and-hold microphone talkback through the existing P2P
  camera session, with automatic cleanup when the browser stops sending audio.

### Fixes

- Fix Python exception syntax in the Home Assistant App installer and status
  server so the App starts on Python 3.

### Limitations

- The talk uplink is based on the Tuya IPC talk sequence and APK call path but
  still requires confirmation on a live AOSU V8P camera.

## [2.0.1] - 2026-12-12

### Fixes

- Refresh the cached camera thumbnail with a double-buffered image swap so the
  AOSU Camera panel does not blink while it updates.

## [2.0.0] - 2026-12-12

### Features

- Add the AOSU Camera Suite Home Assistant App for installation and safe
  integration updates on HAOS and supported architectures.
- Add an AOSU-inspired sidebar experience with a passive latest-frame preview;
  opening Live View uses Home Assistant's existing camera entity and session.
- Add configurable conversation-2 audio profiles and packet diagnostics on the
  existing shared video session.
- Add motion activity, audio status, camera selection, and integration settings
  links to the companion panel.

### Fixes

- Build the App from its own Docker context using paths Supervisor can resolve.
- Avoid a second P2P camera client: the App installs the integration and the
  panel uses the existing Home Assistant camera entity.
- Replace a panel card-helper dependency with the native snapshot endpoint so
  the panel works outside a Lovelace dashboard.

### Limitations

- The App does not reproduce the AOSU mobile app, authenticate users itself, or
  implement push-to-talk, face recognition, or doorbell-ring history.
- AOSU linked-login app identity is still an experimental provisioning
  requirement; do not assume every account can be onboarded without it.

## [1.4.0] - Unreleased

### Features

- Mux conversation-2 audio into the existing per-viewer video FFmpeg pipeline,
  with PCM 16 kHz mono as the initial profile and configurable codec options.
- Keep one shared camera session for audio and video and expose conversation-2
  packet metadata through a diagnostic sensor.

## [1.2.2](https://github.com/roquerodrigo/ha-tuya-ipc-p2p/compare/v1.2.1...v1.2.2) (2026-11-24)

### Bug fixes

- The diagnostics dump no longer exposes the Tuya account email, as the config entry title, which is that email, is now redacted. ([#42](https://github.com/roquerodrigo/ha-tuya-ipc-p2p/pull/42))

## [1.2.1](https://github.com/roquerodrigo/ha-tuya-ipc-p2p/compare/v1.2.0...v1.2.1) (2026-11-08)

### Bug fixes

- When the Tuya cloud rate-limits logins, the integration now retries later instead of asking you to sign in again. ([#35](https://github.com/roquerodrigo/ha-tuya-ipc-p2p/pull/35))

## [1.2.0](https://github.com/roquerodrigo/ha-tuya-ipc-p2p/compare/v1.1.0...v1.2.0) (2026-08-31)


### Features

* raise a repair issue for a camera that needs a power cycle ([d271ab7](https://github.com/roquerodrigo/ha-tuya-ipc-p2p/commit/d271ab740a85fa1efa443df649201ec3e8e98ef0))


### Documentation

* drop the module tree from CLAUDE.md ([91cd050](https://github.com/roquerodrigo/ha-tuya-ipc-p2p/commit/91cd050b45cae2e732f7b147dae7e8a86472b34e))

## [1.1.0](https://github.com/roquerodrigo/ha-tuya-ipc-p2p/compare/v1.0.0...v1.1.0) (2026-08-24)


### Features

* **hacs:** ship the install zip with every release ([8ae3ce4](https://github.com/roquerodrigo/ha-tuya-ipc-p2p/commit/8ae3ce447c78e34694769ef614c1099122fd9e99))


### Development Dependencies

* **deps-dev:** bump the python-deps group across 1 directory with 5 updates ([23c5bb7](https://github.com/roquerodrigo/ha-tuya-ipc-p2p/commit/23c5bb72db40303d3778df6cc810d06652747f20))


### Tests

* **deps:** hold pytest at the version pytest-homeassistant-custom-component pins ([ec7bb72](https://github.com/roquerodrigo/ha-tuya-ipc-p2p/commit/ec7bb7222a5517d8de4c316a1256623a13f719bd))

## 1.0.0 (2026-08-22)


### Features

* add the Tuya IPC P2P integration ([520a5a1](https://github.com/roquerodrigo/ha-tuya-ipc-p2p/commit/520a5a11464401b383de93aa17ec6ff1355f376f))
* publish an H.264 stream source for HomeKit and HLS ([c3b095c](https://github.com/roquerodrigo/ha-tuya-ipc-p2p/commit/c3b095ccadf7230b8290fbfb413e1c658401cc08))


### Bug Fixes

* keep the encoded picture 4:3 instead of stretching it to 16:9 ([06fa5f4](https://github.com/roquerodrigo/ha-tuya-ipc-p2p/commit/06fa5f492ba5257a5cf07fcfaf689ee7b2beb71c))


### Tests

* run the encoder plumbing against a stand-in, not ffmpeg ([ff9fc13](https://github.com/roquerodrigo/ha-tuya-ipc-p2p/commit/ff9fc139d4e842e70e4f267cc602fe33f20816c5))


### Styles

* keep the test lint gate clean ([4e9cf76](https://github.com/roquerodrigo/ha-tuya-ipc-p2p/commit/4e9cf76633fd8bebf458b02268747f089549bd44))

## Changelog
