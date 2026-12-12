# AOSU headless stream sidecar: boundary and verification plan

> Historical investigation notes. A direct Tuya IPC P2P path was previously
> observed, but the current fresh-install test reaches control signaling and
> times out before media arrives. This Agora sidecar is not implemented; see
> the README for current setup and limits.

This is a protocol investigation plan, not a working AOSU client. It keeps
Agora out of Home Assistant Core and does not invent AOSU signing, wake
payloads, heartbeat messages, encryption, or frame formats. No Android `.so`
from the APK is used here.

## What the repository currently does

- `custom_components/tuya_ipc_p2p/config_flow.py` still configures and
  validates the existing Tuya IPC integration. It does not select an AOSU
  serial or provision a sidecar.
- `custom_components/tuya_ipc_p2p/tuya_ipc_p2p_sdk/aosu_auth.py` has an AOSU
  login implementation, but `_AOSU_DEVICE_ID` is generated with `uuid4()` at
  process import. That is not a restart-stable app fingerprint.
- The checked-in Python `Gz-Sign` formula matches the APK's static
  `SignInterceptor`. The physical-tablet handoff supplies Android API level,
  brand, model, app version and timezone. `Gz-OsVer` is `Build.VERSION.SDK_INT`.
  `DeviceUtils` reads a saved `imei_` preference, otherwise Android ID, then
  a persisted virtual ID. Shell ADB cannot read the app-private preference, so
  the handoff uses Android ID as a first-install fallback candidate.
- `custom_components/tuya_ipc_p2p/tuya_ipc_p2p_sdk/aosu_cloud.py` implements
  parsing for AOSU `getPlayInfo` grants, including short-lived RTM/RTC fields.
  It is not yet the integration's stream-start lifecycle.
- The user's selected camera serial is `<camera-serial>`.

## Existing Tuya IPC path versus AOSU Agora path

Static review of the supplied AOSU v5.11.41 APK also found an AOSU GZ card
backend: `GzCameraManager` constructs `AgoraLiveCamera` as its
`ILiveCamera` implementation, and `GzCardPlaybackEngine` routes GZ card
playback/download through `GzCardPlayCenter`. The APK separately contains a
generic Tuya `TyCardPlayCenter` path. This means the sanitized 2026-12-09 Tuya
callback capture proves that a Tuya path was active in that observed session;
it does not prove that the GZ recording-history screen uses that same path.
Use the playback probe to identify the selected backend at runtime before
choosing a recorder implementation. The static GZ route alone does not prove
that Agora was active in the previously observed live session.

The existing Tuya/Smart Life integration is the strongest reuse candidate for
a headless stream: its Python client performs its own gateway login, obtains a
per-session IPC configuration, signals the camera, and receives direct Tuya
P2P media without keeping an Android app running. That proves the architecture
for supported Tuya cameras. An earlier run displayed the AOSU V8P on one
account, but the current fresh-install test does not reproduce media delivery;
other models and accounts are also unverified.

The AOSU compatibility attempt has new runtime evidence. A sanitized fresh
login on 2026-12-09 showed both AOSU authentication and the official app's
linked Tuya login callback succeeding. The first Live View requested
`smartlife.m.rtc.config.get` v1.0 with a `devId` field, then delivered decoded
YUV frames at 2048×1536 and 20 fps. The observer discarded all field values,
tokens, keys, and frame bytes. It did not record a `getPlayInfo` request during
that first view. This makes the direct Tuya IPC/P2P path the primary route to
validate; the older Agora interpretation is not confirmed by this capture.

Earlier host attempts retrieved a Tuya login token but the final linked-UID
login failed. The client was later aligned with the AOSU app's `thing.*` to
`smartlife.*` API-name mapping and the observed RTC config action. The current
fresh Home Assistant run completes linked login and receives channel-0
control replies, but times out without opening a media conversation. A
previous V8P image display has not yet been reproduced from a clean install.

The older AOSU `getPlayInfo`/Agora route returned an empty channel list and has
not been shown to provide video. Linux ARM64 RTM/RTC compatibility,
wake acknowledgements, and raw RTC media format remain open only for anyone
choosing to pursue a separate Agora sidecar.

Keep the current config flow unchanged for now. The eventual persistent entry
should contain only AOSU re-authentication material, the stable opaque app or
device fingerprint if required, selected camera serials, and sidecar location
plus its local control credential. Agora grant fields are session state only.

## Agora compatibility gate

The running APK returned `sdk version: 2.2.8 | build number: 1005053` from
`io.agora.rtm.RtmClient.getVersion()`. Its `RtmClient.create`, `login`, and
channel `publish` calls are from the Signaling/RTM 2 API family, not legacy RTM
1 peer messaging.

Agora's Linux Java Signaling release notes identify v2.3.0 as the first Linux
Java release and say it supports Linux ARM64. The inspected official ARM64
artifact contains `native/libagora-rtm-sdk-jni.so`,
`native/libagora-rtm-sdk.so`, and `native/libaosl.so`, all AArch64; its RTM
library's ELF version strings include GLIBC through 2.18. This clears the
ARM64 package-availability gate for a Debian/Ubuntu candidate. The general
Signaling release notes now list v2.3.1, but the Linux Java release page still
only documents v2.3.0; verify the exact Linux Java artifact version before
pinning a production build. APK 2.2.8 and Linux Java 2.3.0 are both Signaling/
RTM 2, but version-family agreement does not prove that AOSU's channel,
identity, wake message, or camera will interoperate.

The separate generic archive `RTM_JAVA_SDK_for_Linux_v2.3.0.zip` contains
x86_64 libraries and must not be used on the Pi. The architecture-specific
Java Maven artifact is an RTM-only fallback. An earlier ARM64 Java RTC package
ships a `libaosl.so` with a different SHA-256 from the Java RTM artifact's
copy. That proves the packages contain different builds, not that they collide
or are ABI-incompatible. Do not treat the Java pair as the default design.
The Go source contains wrappers for both RTC and RTM, but the stock dependency
installer downloads only RTC; it is not a complete combined native package.
Treat one Go process as a candidate pending a verified Linux ARM64 RTM SDK and
co-load test. Process separation is only a fallback if both compatible ARM64
packages exist and a test demonstrates a real packaging conflict.

The official Go Server SDK contains both RTC and RTM Go wrapper packages, but
that is not yet a verified one-bundle ARM64 sidecar. In the inspected tags
v2.4.21, v2.4.22, and v2.6.6, stock `make deps` runs
`scripts/install_agora_sdk.sh`, which downloads the RTC SDK only.
The RTM Go wrapper has separate cgo includes under
`agora_sdk/agora_rtm_sdk_c/...` and links `libagora_rtm_sdk` plus
`libagora_rtm_sdk_c`; those RTM headers and libraries are not present in the
official ARM64 RTC archive inspected for this note. The SDK changelog says
Linux/macOS RTM was updated to 2.3.1 and that shared `aosl` was updated, but
that does not establish the RTM C++ package's Linux ARM64 availability or
compatibility with the ARM64 RTC archive. One Go process remains a candidate
only after the separate RTM package, architecture, SONAME/dependencies, and
shared-`aosl` compatibility are verified. This also does not prove that
AOSU's RTM 2.2.8 client can interoperate with the Go SDK's RTM 2.3.1 client.

The Go API reference documents `SubscribeVideo`/`SubscribeAudio`,
`RegisterVideoFrameObserver`, `VideoFrameObserver.OnFrame`, and
`VideoEncodedFrameObserver.OnEncodedVideoFrame`. It also documents
`RtcConnection.EnableEncryption` and an `EncryptionConfig` carrying
`EncryptionMode`, `EncryptionKey`, and `EncryptionKdfSalt`; documented modes
include AES-128-GCM and AES-128-GCM requiring a salt. This establishes that
the API surface has receive callbacks and an encryption-configuration path.
It does not establish that the AOSU `AES_128_GCM`/`AES_128_GCM2` enum values
map exactly to the Go SDK modes, that an encoded observer fires for this
camera, or that the camera's AOSU-specific framing is absent. H.265 encoder
support in a release note is not evidence of remote H.265 decode support.

The SDK tag must also be pinned with its architecture-specific RTC bundle.
For example, the v2.6.6 installer still selects ARM64 RTC v4.4.32.163 while
its x86-64 path selects RTC v4.6.31.135; v2.4.22's ARM64 path selects
v4.4.32.179. These are script-selected package versions, not proof of AOSU
interoperability. ARM64 is listed in Agora's current Server Gateway quickstart, which describes
direct downloads for x86-64 and ARM64 and requires glibc 2.18 or later. The Go
SDK repository says Linux ARM64 support was added in v2.4.8 ("not strictly
tested") and again in v2.4.18. The inspected ARM64 RTC archive is real, but
the Go repository's default dependency script does not install the separate
RTM native dependency. A successful ARM64 RTC build therefore does not yet
validate the RTM+RTC worker. Confirm the exact Linux ARM64 RTM package and
shared-library combination, then build/load both APIs together before choosing
one Go process. The quickstart also specifies an 8-core, 1.8-GHz-or-higher
server; an RPi4 is below that CPU specification. Treat it as an experimental
target until an actual aarch64 build/load and sustained receive test runs on
the Pi, with its CPU cost measured. Do not infer production performance from
architecture availability.

The exact architecture of the current Linux C++ RTM 2.3.1 package is still
unverified. The different `libaosl` hashes observed in earlier ARM64 artifacts
prove different builds only, not a collision. Prefer one Go process only if
the separate RTM ARM64 dependency and RTC ARM64 dependency can be built and
loaded together with a compatible `libaosl`; use separate RTM/RTC workers only
if both individual packages are confirmed for ARM64 and a real combined-process
test demonstrates a packaging/load conflict.

## Minimal process and data boundary

```text
Home Assistant integration
  ├─ stores AOSU auth + stable fingerprint + selected serials
  ├─ mints a fresh AOSU playback grant when a viewer attaches
  └─ sends that short-lived grant to the private sidecar endpoint
       ├─ one Go worker (candidate after ARM64 RTM+RTC dependency check)
       ├─ otherwise separate RTM/RTC workers, only if both ARM64 builds exist
       └─ local publisher: encoded media -> go2rtc/RTSP
```

If the inspected Go package cannot safely co-load both components, split the
RTM and RTC workers as a measured fallback; do not assume separate processes
are required merely because the SDK has multiple components.

The sidecar is a separate Debian/Ubuntu ARM64 glibc service. It must not run
inside HA Core or on Alpine/musl. Bind its control API to a protected local
network or Unix socket; require a local credential or mTLS. Do not log request
bodies, tokens, keys, or frame data. Keep grants in memory only and erase them
when the session ends.

### Proposed internal control API

These are sidecar-owned control contracts, not claims about AOSU's private
wire protocol:

- `POST /v1/cameras/{serial}/start` accepts the fresh playback grant in the
  request body. It is idempotent per serial and returns `202` with an
  `operation_id` and `state: starting`.
- `GET /v1/cameras/{serial}` returns only phase, safe error code, expiry time,
  viewer count, and the local stream URL when active. It never returns tokens.
- `POST /v1/cameras/{serial}/stop` detaches the caller. When the final viewer
  detaches, it enters a short grace period, then tears down the camera session.
- The local media output is an RTSP path or go2rtc source URL. It is not an
  endpoint that accepts invented camera packets.

Suggested in-memory grant fields: AOSU-issued App ID; RTM token and UID; RTC
channel, token and UID; expiry values; and only the RTC encryption fields
actually returned by AOSU. Never store Agora state in `config_flow` or config
entry data. Never fabricate missing grant fields.

## Runtime state machine

`start_stream(serial) -> active -> stop_stream(serial)` is a per-serial,
single-flight operation. Multiple viewers share one live session.

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> MintingGrant: Viewer attaches; HA calls AOSU getPlayInfo
    MintingGrant --> RtmLogin: Grant is complete and unexpired
    RtmLogin --> WakePending: RTM auth succeeds
    WakePending --> RtcJoining: Confirmed wake/start request receives ack
    RtcJoining --> MediaProbe: RTC join succeeds as subscriber
    MediaProbe --> Active: Recognized media frames arrive
    Active --> Renewing: Grant/token nears expiry
    Renewing --> RtmLogin: Fresh grant required; reconnect session
    Active --> StopGrace: Last viewer detaches
    StopGrace --> Active: Viewer returns before grace timeout
    StopGrace --> Stopping: Grace expires
    Stopping --> Idle: Confirmed stop/leave; erase in-memory grant
    MintingGrant --> Failed: AOSU auth/signature/device error
    RtmLogin --> Failed: RTM login error
    WakePending --> Failed: Ack/error timeout or explicit device error
    RtcJoining --> Failed: RTC join/token/config error
    MediaProbe --> Failed: No frames or unrecognized/encrypted frame format
    Failed --> Idle: Release resources; surface safe error to HA
```

`WakePending` remains a protocol gate: it cannot be implemented as guessed
JSON. Whether HTTP alone wakes a sleeping camera, or an RTM nudge is required,
is unknown. Heartbeat cadence and payload are unknown; do not add a made-up
keepalive. Retry only after observed error/expiry semantics are known.

## Protocol unknowns and the exact evidence needed

| Unknown | Evidence needed before implementation |
|---|---|
| AOSU grant request signing and fingerprint headers | Static APK references identify `AuthWebService$IService.OooO0OO(String,String,int,List,boolean)` as the form-encoded `POST /v1/sts/getPlayInfo`; its form fields are `type`, `rtmId`, `rtcId`, `sn[]`, and `refresh`. `CommonInterceptor.intercept` adds a random UUID query value and millisecond timestamp. `SignInterceptor.intercept` builds `uuid:<uuid>:t:<timestamp>:&sM&GGlUCSXjZqQNxmkdU^scUs**0R@C`, takes MD5, lowercases it, and adds `Gz-Sign`. The Python helper uses that exact formula. `AccountInterceptor.intercept` adds `Gz-Uid` and `Gz-Sid`. Python's build/channel values now match the APK (`release`/`appstore`), but the request is still not server-validated: the APK reads OS version, brand, model, locale and a persistent device ID from runtime/platform APIs, while Python still approximates those values. Compare sanitized status/schema; redact all header values, auth values, signatures, tokens, and bodies. |
| Grant field types, TTL and per-serial scope | Capture the `getPlayInfo` response schema locally with values redacted; retain field names, JSON types, and expiry units only. Match it against the APK caller that consumes the response. |
| HTTP-only wake versus RTM nudge; command envelope and ack | Static APK code establishes the Agora branch's command order and JSON shape: send `type="play", cmd="getStrmId"` with `rid`, `sn`, and the app RTC UID; accept only a response with `err == 0` and a positive `strmId`; then send `type="live", cmd="start"` with `rid`, monotonic `seq`, `sn`, RTC UID as `appId`, and `strmId`. The start coroutine also calls `IDevicePlatform.OooO0O0(deviceId, cmdJson, callback)` for the same live-start JSON, so the second transport/fallback behavior still needs to be identified before a host client can omit it. A sanitized runtime observation must confirm which command channel receives the ack and whether this path applies to the V8P. |
| Android RTM 2.2.8 ↔ Go Server SDK Linux RTM 2.3.1 interoperability | The SDK repo's v2.4.19 notes identify RTM 2.3.1 in Linux packages, but no cross-version guarantee is established. Inspect the exact v2.4.21+ ARM64 build and validate a disposable Signaling login before testing AOSU messaging; SDK login alone does not prove camera-channel interoperability. |
| RTC identity, role, join options and token pairing | The APK call path is `RtcEngineManager.Oooo0O0(String,String,IRtcEngineEventHandler)`, which calls `enableEncryptionEx` and `RtcEngineEx.joinChannelEx`. Capture sanitized channel/UID types, subscriber role, options, token expiry, and join callback status. Do not store token values. |
| Agora `EncryptionConfig` vs additional AOSU frame protection/framing | The APK helper `RtcEngineManager.OooOOOo(String): EncryptionConfig` builds the config consumed by `enableEncryptionEx`; mode selection depends on the grant. Confirm the selected enum and whether the grant supplied a KDF salt without logging the key or salt. Then inspect frame metadata in one session. Unknown extra vendor framing/encryption is a stop condition; do not invent a decryptor. |
| Encoded vs decoded RTC callback availability | The APK contains `VideoEncodedFrameObserver.onEncodedVideoFrameReceived(String,int,ByteBuffer,EncodedVideoFrameInfo)`, but the app-side static search found `registerVideoFrameObserver` and no registration of `registerVideoEncodedFrameObserver`. Treat encoded delivery as unconfirmed until one off-HA Live View capture proves whether that observer is registered/fires or identifies the actual active video callback. Record codec ID, dimensions, keyframe/config-frame flags, timestamp and length only. |
| Heartbeat/renewal and teardown behavior | Trace the APK coroutine/task that sends heartbeat or refreshes `getPlayInfo`; capture event timestamps and status only. Confirm stop/leave sequence after closing the final viewer and whether the battery camera returns to sleep. |
| Go SDK ARM64 package and RTM/RTC co-loading | Tags v2.4.21, v2.4.22, and v2.6.6 have stock dependency installers that download only RTC. The RTM cgo package separately requires `agora_rtm_sdk_c` headers and `libagora_rtm_sdk`/`libagora_rtm_sdk_c`. The v2.6.6 install script also selects an older RTC build for ARM64 than x86-64. Obtain and inspect the exact Linux ARM64 RTM package, then inspect the composed build output (ELF machine, `NEEDED`, SONAME, glibc baseline, RTM/RTC versions, and `libaosl`) and compile/load both APIs in one process. Until then, a unified Go worker is a candidate, not a verified path. |

## Verification checklist, in dependency order

1. **HTTP mint:** Reproduce the APK's signed AOSU request; check status, field names/types, serial scope, TTL and identity pairing. Do not proceed with guessed headers or token fields.
2. **RTM login:** First verify that an official Linux ARM64 RTM C++ package exists for the Go wrapper's 2.3.1 API, then inspect whether its headers/library and `libaosl` can coexist with the exact ARM64 RTC package. Build and load both APIs before trying a disposable project login. If the ARM64 build cannot be produced or loaded, stop rather than silently substituting x86-64 or Android libraries. No secrets in logs.
3. **Wake and ack:** Only after a complete AOSU grant and compatible RTM client exist, send the APK-observed `getStrmId` request, require a successful response with a positive stream ID, and send the observed `live/start` JSON. The APK also invokes `IDevicePlatform.OooO0O0` with that command JSON; identify this route before dropping it. A partial grant or empty channel list means no session can start, not that the wake command should be guessed.
4. **RTC join:** Join using the exact AOSU-issued RTC channel/token/UID and the observed subscriber/encryption options. Confirm join callback success.
5. **Raw media probe:** Verify incoming callback format and whether frames are encoded H.264/H.265 or decoded YUV. Check codec/config/keyframe metadata and whether extra AOSU encryption/framing remains. No FFmpeg work until this passes.
6. **go2rtc:** Only with known-valid encoded frames, publish locally and verify with VLC/ffprobe, then point HA at the local RTSP path.
7. **Lifecycle:** Measure token refresh, keepalive and stop behavior; verify last-viewer teardown and camera sleep before enabling retries or automatic reconnect.

Until steps 1-5 pass, the sidecar is an interface/state-machine proposal, not a working stream client. No config-flow migration or native SDK binding is included in this change.

## Sources

- [Agora Linux Java Signaling SDK v2.3.0 announcement](https://agoraio.zendesk.com/hc/en-us/articles/53174880614548-Signaling-Linux-Java-SDK-v2-3-0-Release)
- [Agora Linux Java SDK ARM64 artifact and native-package instructions](https://docs.agora.io/en/realtime-media/rtm/reference/downloads/linux-java)
- [Agora Linux Java Signaling release notes](https://docs.agora.io/en/realtime-media/rtm/reference/release-notes/linux-java)
- [Agora RTM downloads and Linux C++ package version](https://docs.shengwang.cn/realtime-media/rtm/reference/downloads)
- [Agora Server Gateway quickstart (ARM64, glibc, hardware requirements)](https://docs.agora.io/en/realtime-media/rtc-server-sdk/quickstart)
- [Agora Go Server SDK repository and release notes](https://github.com/AgoraIO-Extensions/Agora-Golang-Server-SDK)
- [Agora Go SDK RTC dependency installer](https://github.com/AgoraIO-Extensions/Agora-Golang-Server-SDK/blob/main/scripts/install_agora_sdk.sh)
- [Agora Go SDK RTM cgo dependencies](https://github.com/AgoraIO-Extensions/Agora-Golang-Server-SDK/blob/main/go_sdk/rtm/AgoraRtmBase.go)
- [Agora Signaling SDK downloads](https://docs.agora.io/en/realtime-media/rtm/reference/downloads)
- [Agora Signaling Linux C++ API reference](https://docs.agora.io/en/api-reference/api-ref/signaling/linux-cpp)
- [Agora Go Server Gateway API reference](https://docs.agora.io/en/api-reference/api-ref/server-gateway/go)
- [Agora Server Gateway receive-media guide](https://docs.agora.io/en/realtime-media/rtc-server-sdk/build/build-core-media-features/send-receive-media-streams)
- [Agora Signaling release notes and shared `libaosl.so` versions](https://docs.agora.io/en/realtime-media/rtm/reference/release-notes)

## Request metadata parity still to verify

The APK's `CommonInterceptor` includes a `Gz-Network` header built from a Java insertion-ordered map with `vpn`, `wifi`, and `available` fields. `vpn` comes from Android VPN connectivity; `wifi` concatenates the active Wi-Fi transport boolean with the active network's first IPv4 `InetAddress` (or `null`); `available` checks `NetworkCapabilities.hasCapability(16)`, which is `VALIDATED` on the tablet's Android API 30. The map is sent using Java's `toString()` representation. ADB currently reports Wi-Fi connected, no VPN, validated connectivity, and a Wi-Fi IPv4 address; the address was kept out of logs. The host still sends `{}` for `Gz-Network`, so this grant request is not byte-for-byte header-equivalent. The APK's default `ITemporaryPlatformImpl` returns an empty notification-permission map, which matches `{}` for `Gz-NotifyPermission`.

The optional handoff contains installation-specific Android client identity. Exact device fingerprints and physical device identifiers are not included here. The config flow validates the JSON and stores a reduced identity profile. The host constructs its own current `Gz-Network` header, so the request is not a byte-for-byte copy of an Android device's network state. Session tokens and Agora credentials remain runtime-only.

The APK route is now traced through the exact IoT Retrofit client: `AuthWebService` is created by `GzIotWebServer`, whose interceptor chain includes the IoT `CommonInterceptor`, `AccountInterceptor`, and `SignInterceptor`. The latter's MD5 formula matches the host implementation; the account interceptor uses the AOSU UID/SID; and after login the `Gz-Imei` header comes from `DeviceUtils.OooO0OO()`. The form fields (`type=agora`, RTM identity, RTC UID, full device-ID list, `refresh=true`) also match the APK shape. This rules out the previously suspected signer/form mismatch.

## Fresh AOSU account-login capture — 2026-12-09

The official app completed a fresh AOSU login followed by linked Tuya login. A previous Home Assistant run displayed live V8P video, but the fresh-install run described above has not reproduced the media channel. Secret request/response values were excluded from repository files; no captured session token is reused. The separate AOSU `getPlayInfo`/Agora sidecar remains unimplemented.

The remaining unknowns in this document apply to a possible Agora sidecar. The immediate blocker is still the missing media conversation in the direct Tuya IPC P2P path.
