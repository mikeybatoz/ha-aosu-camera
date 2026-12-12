# Changelog

## [1.4.0] - Unreleased

### Features

- Add an AOSU-inspired Home Assistant sidebar panel that reuses the existing
  camera entity and supervised stream.
- Add the AOSU Camera Suite Home Assistant App to install or back up and upgrade
  the integration on supported systems.
- Show current-session audio, frame-change activity, and truthful availability
  states for talkback and face recognition.

## [1.3.0] - Unreleased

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
