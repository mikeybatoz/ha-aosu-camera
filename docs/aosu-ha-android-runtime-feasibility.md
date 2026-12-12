# AOSU Android runtime on the Home Assistant host

## Target architecture

Run an ARM64 Android-in-container runtime as a separate Home Assistant App,
install the official AOSU APK inside its persistent Android data volume, and
bridge decoded preview frames to a local RTSP endpoint. Home Assistant's
camera entity consumes that endpoint. The AOSU app performs its own account
login in the Android runtime; user passwords and short-lived tokens are not
copied into logs or a shared profile.

This design still needs the AOSU app session alive. The currently confirmed
frame source is the Live View preview callback, so a one-time login handoff by
itself does not keep video flowing after the Android runtime stops.

## Host preflight on 2026-12-09

Read-only checks over the existing SSH connection reported:

- Home Assistant OS 18.5, `rpi4-64`, ARM64, kernel `6.18.59-haos-raspi`.
- 8 GiB total memory; about 0.60 GiB available at the time of the check.
- About 1.25 GiB swap available, with swap already in use.
- `/dev/kvm` and `/dev/dri/renderD128` are visible from the SSH app container.
- Kernel config has Binder IPC and BinderFS enabled; the binder filesystem is
  present, but no binder device nodes are currently mounted.
- A temporary BinderFS mount attempt from the existing SSH App was denied,
  consistent with that container lacking `SYS_ADMIN`; the temporary mount
  point was removed. This does not test the privileges a dedicated App could
  request.
- About 8.3 GiB free on the visible data filesystem.

Supervisor cgroup samples identified the main memory consumers:

| Process/app | Observed memory | Notes |
| --- | ---: | --- |
| Home Assistant Core | about 3.1 GiB, stable across short samples | Core remains running; this sample does not identify which integration owns the allocation. |
| GrOverview Plant Sense Local AI | about 0.06–2.64 GiB across samples | Configured for `plantsense-qwen3vl:2b-q8-vision`, queue processing enabled, up to 4 CPU threads. The fluctuation is consistent with model/work-queue activity, but is not proof of the cause. |
| go2rtc | about 1.02 GiB, stable across samples | Its stream list was not available through the SSH App, so the reason for this usage is unresolved. |
| Supervisor | about 0.08 GiB | Not a major consumer in these samples. |

Available memory ranged from about 0.60 to 1.06 GiB during these checks. This
is real workload pressure, not missing RAM: the host has 8 GiB total. No
evidence from this short sampling proves a memory leak.

These results make an ARM64 Android container technically plausible, but do
not prove that a Home Assistant App can boot it. The SSH container lacks
`SYS_ADMIN`; a dedicated app would need a narrowly configured capability to
mount BinderFS and access any required device. Home Assistant App configuration
supports device mapping and Linux capabilities, but granting those privileges
reduces container isolation.

The host is not safe for an Android boot test at its current memory level. No
Android image was installed or started. This avoids risking the existing Home
Assistant and camera service.

A temporary setup mode could free memory by **stopping** optional Apps and
starting them again afterward; pausing a container does not reliably release
its memory. Plant Sense and go2rtc are the largest optional candidates, but
stopping go2rtc interrupts any streams it currently serves, and stopping Plant
Sense interrupts queued analysis. Core and Supervisor should remain running.
If the Android runtime must remain active for continuous Live View, it competes
for memory for the full streaming period, so Plant Sense may need to stay
stopped or use its smaller model. This has not been tested yet.

## Candidate runtime and gates

Redroid is a better first candidate than the Android Studio emulator for an
HA App: it runs Android userspace in a container and has ARM64 builds. Its
upstream requirements include BinderFS, ashmem or memfd, IPv6, DMA-BUF/ION
support, and 4 KiB pages. The host check confirmed BinderFS and KVM, but the
remaining kernel features and the AOSU app's compatibility are not yet
verified. A standard hardware-accelerated Android Studio emulator inside a
Docker container is not an officially supported setup.

Proceed in this order:

1. Wait for materially more memory headroom; do not stop existing HA services
   just to force this test.
2. Build an experimental ARM64 HA App that checks required kernel features,
   mounts BinderFS in its container namespace, and starts Redroid with a
   persistent `/data` volume. Expose ADB only to the local network and only
   during setup.
3. Confirm Android boots, survives an App restart, and stays within available
   memory before installing the camera app.
4. Install the version-matched AOSU APK/splits and verify first-run login and
   persistent session state. Do not package user credentials or session tokens.
5. Open the camera's Live View and verify the known YUV callback, then run the
   existing frame encoder/RTSP bridge and consume it from the HA camera entity.
6. Test whether the app can reopen the stream automatically after a restart.
   Until that passes, document that Live View is the active source.

The emulator/app profile does not make the APK a protocol implementation. It
uses the official client to perform the session setup and supplies video to HA
through the preview bridge. A public release must also resolve APK
redistribution rights and the handling of shared app-level signing material.

## References

- [Redroid deployment requirements](https://github.com/remote-android/redroid-doc/blob/master/deploy/README.md)
- [Home Assistant App device and capability settings](https://developers.home-assistant.io/docs/apps/reference/configuration/)
- [Android Emulator acceleration and container restriction](https://developer.android.com/studio/run/emulator-acceleration)
