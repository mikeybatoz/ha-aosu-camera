# AOSU Camera Suite

An optional Home Assistant App for installing/updating the AOSU-compatible
Tuya IPC P2P integration and opening its camera panel.

The App does not connect to the camera. The existing integration remains the
only camera session and video pipeline. After installing the App, add the
**Tuya IPC P2P** integration and sign in through its Home Assistant setup flow.
Then open **AOSU Camera** from the sidebar.

The panel reuses the integration's camera entities, cached snapshots, audio
packet status, and motion estimate. Audio packet receipt is observed, but the
AOSU wire codec has not been confirmed. Tap the snapshot to open Home Assistant's native
Live View. The current client does not provide verified push-to-talk, face
recognition, or doorbell-ring history. AOSU linked-login provisioning may
require a maintainer-provided identity profile that is not included here.
