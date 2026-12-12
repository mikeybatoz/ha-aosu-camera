# AOSU Camera Suite App Changelog

## 2.0.1

- Fix thumbnail blinking while the panel refreshes the cached camera image.

## 2.0.0

- First public App release for Home Assistant OS (`aarch64` and `amd64`).
- Installs or updates the existing Tuya IPC P2P integration with a backup.
- Opens the integration's AOSU-inspired sidebar panel through Home Assistant.
- Uses the existing camera entity/session; it does not start its own camera client.
- Fixes Docker build paths to match the App's build context.
