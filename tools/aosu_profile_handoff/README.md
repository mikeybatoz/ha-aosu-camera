# One-time AOSU profile handoff

Fresh AOSU-linked login needs a shared AOSU app identity profile as well as the
user's own AOSU credentials. This experimental helper is intended to create
the profile locally from the user's own running AOSU Android app. The profile is never
sent to this repository, the helper author, AOSU, or Tuya.

The helper attaches to the app only to read its app-level signer and run
synthetic signing/body-key checks. It does not read account credentials,
account tokens, camera IDs, or video, and it does not issue AOSU/Tuya requests.
The Android app itself may continue its ordinary network activity while open.

## Requirements

- AOSU Camera app **5.12.11**, 64-bit process. Other builds and 32-bit
  processes are rejected because the native signer location has not been
  validated for them.
- A rooted Android device running a matching-version Frida Server, or another
  Frida-enabled Android runtime. Frida client and server versions must match.
- Python 3.11+ and the Frida Python package on the computer connected to that
  device.
- SSH access to the Home Assistant host to copy the output file.

This is an advanced one-time bootstrap, not an official AOSU API or an
unprivileged phone setup. Do not root a daily-use device solely for this tool.
If you cannot use a Frida-enabled runtime, the app profile still has to come
from an authorized maintainer/AOSU distribution path. Do not use another
customer's profile. An iOS-only user cannot generate this profile with the
helper; iOS onboarding needs an authorized profile distribution path.

The helper has passed synthetic local validation, but it has not yet been
verified against a live AOSU 5.12.11 process in this checkout. Treat it as
experimental until that live capture succeeds.

## Create the profile

Install the Frida Python client matching the Frida Server version:

```powershell
py -m pip install frida
```

Start the matching Frida Server on the Android device, open the official AOSU
app, then run the helper from the repository checkout. The app can be on any
screen; Live View is not needed.

```powershell
py .\tools\aosu_profile_handoff\capture_profile.py --output "$env:LOCALAPPDATA\AOSU\aosu_tuya_profile.json"
```

The helper refuses unsupported app builds and output paths inside the
repository. It creates a new private file and refuses to overwrite an existing
one. Its output shows only pass/fail status and the destination path; the app
signing material is not printed.

## Install on Home Assistant

Copy the generated file into the Home Assistant `/config` directory, keeping
the exact hidden filename:

```powershell
scp "$env:LOCALAPPDATA\AOSU\aosu_tuya_profile.json" root@HOME_ASSISTANT_IP:/config/.aosu_tuya_profile.json
```

For Docker, put the file in the host directory mounted as `/config`. Restart
Home Assistant Core and retry **AOSU Linked login**. The profile is not stored
in the config entry; each user still enters their own AOSU credentials through
Home Assistant.

This handoff verifies profile consistency against synthetic signer and body
key outputs. It does not prove that AOSU/Tuya will accept a particular account,
region, device model, or camera firmware. C9E firmware 2.2.12 has not been
tested. App updates may need a matching helper and profile format.
