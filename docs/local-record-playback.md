# AOSU V8P recordings and playback: APK findings

## The APK has two playback backends

Static analysis of the supplied v5.11.41 APK found both an AOSU GZ camera path
and a generic Tuya IPC path. They must not be treated as the same implementation.

### AOSU GZ card playback and download

The GZ card playback engine handles `PlaybackBackend.GZ`. `GzCameraManager`
creates `com.glazero.iot.preview.agora.AgoraLiveCamera` as the
`ILiveCamera` implementation. `GzCardPlayCenter` gets that camera through
`GzCameraCenter` and calls its `ILiveCamera` methods:

| APK method | Static behavior |
| --- | --- |
| `AgoraLiveCamera.OooOOO0(year, month, callback)` | Builds a playback-days command. |
| `AgoraLiveCamera.OooO0oO(year, month, day, callback)` | Builds a playback-slices command. |
| `AgoraLiveCamera.OooOoO(beginMs, endMs, playMs, callback)` | Queues a playback-start session intent. |
| `AgoraLiveCamera.OooOO0(callback)` / `OooOOoo(callback)` | Pause / resume playback. |
| `AgoraLiveCamera.OooOoOO(callback)` | Stops playback. |
| `AgoraLiveCamera.OooOOOo(beginMs, endMs, progressCallback)` | Queues the `startDownloadPlayback` command. |

`GzCardPlaybackEngine.startDownload` selects the GZ backend, passes a `File`
from its playback utility into `GzCardPlayCenter`, and observes a result
containing a `File`. The APK's `FileUtils.OooOO0o(Context)` chooses the output
directory by Android version: API 29 and later use the app's private
`filesDir/Pictures`; earlier versions use the legacy public Movies directory.
The success callback converts the resulting `File` to an absolute-path string
for an internal `PlaybackEngineDelegate` callback. In the inspected download
path, no copy, Home Assistant transfer, or user-facing share handoff was found.
On modern Android, successful synthesis alone therefore does not make the MP4
available to a host-side Home Assistant process.

Static code also reveals the lower-level download assembly:

1. `RdtBinaryReceiver.OooO0o(uid, ByteBuffer)` parses a big-endian 10-byte
   chunk header and dispatches chunks to an RDT task.
2. `RdtTaskProxy.OooO0OO(packetId, receivedBytes, totalBytes, byte[])` appends
   task chunks to separate audio/video buffers. It maps video metadata to H.264
   or H.265 temporary tracks and audio metadata to PCM, AAC, or Opus tracks.
3. `MediaUtils` creates/writes an OGG header/footer for Opus audio and calls
   the APK's bundled `FFmpegManager.synthesizeMedia(...)` to combine the
   temporary tracks into the requested MP4 output.
4. The GZ playback center returns the output `File` through its download
   observable.

This is strong static evidence that the app can synthesize an MP4 from its GZ
RDT download path, with audio when the task metadata identifies a valid track.
It does not establish which codec a particular V8P clip uses, where the
recording is sourced from, whether the headless Linux client can obtain an RDT
session, or whether another AOSU screen offers an export path beyond the
download flow inspected here.

The download call path also checks `ILiveCamera.isConnected()` before it starts
the transfer. The nearby `IotCamera.Ooo(deviceId)` call in
`GzCardPlaybackEngine.startDownload` only records/selects the device in
`GzCameraCenter`; it does not initiate a camera connection. The APK's Download
action therefore appears to depend on an already connected GZ camera session.
Static analysis does not show that it can download while the V8P is asleep or
that the existing Home Assistant Tuya session can satisfy this Agora check.

The `AgoraLiveCamera` listener receives `VideoFrameInfo` (width, height,
timestamp, lazy Y/U/V planes) and `AudioBufferInfo` (sample rate, channel count,
bit width, timestamp, and a buffer). The probe reads metadata only; it never
reads those media buffers.

### Generic Tuya IPC playback

Separately, `TyCardPlayCenter` calls `IThingSmartCameraP2P` methods such as
`queryRecordDaysByMonth`, `queryRecordTimeSliceByDay`, and `startPlayBack`.
That path reaches `ThingCameraNative` in `libThingCameraSDK.so`. Static presence
alone does not show that the V8P GZ card screen selects it.

The generic Tuya wrapper passes start/stop/play times and video/audio output
enum values to native playback. The enums are `0` raw output and `1` decoded
YUV/PCM output. They describe Java callback output, not the wire codec.

## Capture status and next evidence

`work/tmp_capstone/aosu_gz_playback_probe.js` observes both playback routes,
GZ RDT download progress, decoded frame metadata, and final-file
existence/extension/size. It excludes identifiers, credentials, tokens, file
paths, payload bytes, and media buffers. The probe has not been run against a
stored clip.

One capture should establish which backend the V8P history screen uses,
whether decoded playback callbacks arrive, and whether a GZ Download action
completes MP4 synthesis. It will not prove the app-local file is available to a
headless client. Do not implement a wire protocol from the static method names
alone. Determine whether the existing Home Assistant client can reuse its
single camera session or whether a separate authorized sidecar is needed; do
not run two clients against the camera at once. Only after a real clip result
and supported export path are verified should the project build a local event
archive and optional user-authorized Google Drive sync.
