# AOSU Camera Integration Roadmap

## Current backend

- Home Assistant camera, motion, activity-event, and conversation-2 diagnostic
  entities are provided by the integration.
- Camera video uses the existing P2P session, HEVC depacketizer, and decoder.
- The optional AOSU Camera Suite App reuses the integration's existing camera
  entity and single camera client.
- Dashboard thumbnails use cached JPEGs. Live sessions start on demand and are
  released after viewers leave, preserving the battery-saving behavior.
- Conversation-2 record framing and RTP metadata are exposed as diagnostics.
  The owner confirmed audible V8P audio through Home Assistant. Three captured
  sessions show RTP type 99, fixed 320-byte payloads, continuous sequence
  numbers, and about 9–11 ms packet spacing, consistent with 16 kHz mono PCM16.
  Because the RTP timestamps do not advance like a standard 16 kHz sample
  clock, that wire-codec mapping remains an inference. Other models and the
  press-and-hold talk uplink remain unverified.
- AOSU-linked entries poll the authenticated event-card index every 30 seconds
  for metadata only. New records update the Motion binary sensor and the
  per-camera Activity event entity without waking or holding open the P2P
  session. Up to 100 event IDs and metadata records are retained in Home
  Assistant storage, and the latest 20 are exposed to the panel/entity after a
  restart. The optional Frigate automation blueprint uses the existing go2rtc
  restream and opens a bounded analysis window after an event. Event access,
  service-plan gating, Frigate behavior, and delivery latency are not yet
  verified on the target camera/account. The poller does not retrieve
  recordings or bypass AOSU entitlement checks.

## Home Assistant-owned event archive

The requested destination is the user's Google Drive. This is a separate,
user-owned archive; it does not unlock or copy AOSU Protect+ cloud recordings.
Google OAuth authorization and Drive quota still apply. The APK's event-card
endpoint can return metadata alongside optional media URLs, and AOSU account
entitlements may gate access. The motion poller uses only the authenticated
metadata response; it discards media URLs and does not imitate a subscription
entitlement or retrieve recordings.

The APK contains two recording paths, so the V8P backend must be confirmed
before implementation. Its AOSU GZ card player uses `GzCameraManager` to create
`AgoraLiveCamera`; the GZ playback engine selects a GZ backend for card playback
and has a download path that passes a `File` through `GzCardPlayCenter`.
`FileUtils.OooOO0o(Context)` places the result in app-private `filesDir/Pictures`
on Android 10+ and the legacy public Movies directory on older Android. The
inspected success callback passes the absolute path to an internal delegate;
no Home Assistant export or user-facing share handoff was found in this path.
Separately, the APK also contains a generic Tuya
`ThingCameraNative` playback API. The latter's static presence does not prove
that the AOSU GZ card UI uses it.

The AOSU GZ route has APK-visible query, playback, pause/resume/stop, and clip
download calls. Static inspection traces its download through RDT chunk
assembly, temporary H.264/H.265 and PCM/AAC/Opus tracks, and the app's bundled
FFmpeg synthesis to an MP4. On Android 10+, the final file is app-private and
unavailable to Home Assistant without an additional supported export mechanism.
Playback media callbacks expose decoded
YUV planes and audio buffer metadata. The generic Tuya route exposes its own
query and playback calls, with `0` raw and `1` decoded YUV/PCM output enums.
Those enums describe callback output, not the wire codec. Static code still
does not prove which storage source this V8P uses, the codec in a real clip, or
whether a headless client can obtain the GZ RDT session.

The APK download path checks that its `ILiveCamera` is already connected; its
nearby device-selection call is not itself a connect operation. This makes an
already active GZ session a runtime prerequisite to test, and provides no
evidence that the direct Tuya session or a sleeping camera can service the
download.

The detailed APK call paths and open questions are in
[`local-record-playback.md`](local-record-playback.md). The
`work/tmp_capstone/aosu_gz_playback_probe.js` observes both playback routes,
GZ RDT download progress, and MP4 synthesis metadata without logging
identifiers, credentials, file paths, payload bytes, or media buffers. It has
not yet been run against a stored clip.

The current Python implementation does not implement local-record queries,
playback, or clip download. Its local motion estimate is derived from JPEG
frame-size changes and only runs while the existing P2P stream is delivering
frames. Standby activity comes from the authenticated AOSU event-card metadata
API, not from the sleeping camera's P2P stream. The poller never retrieves media
URLs and backs off to 15 minutes after repeated failures. Do not keep the camera
awake or start a second client to work around unavailable event access.

## Next work, in dependency order

1. Live audio is implemented and owner-confirmed on the tested V8P using the
   existing single P2P session. Keep the PCM16 16 kHz profile as the default
   and retain codec overrides; confirm the negotiated mapping before claiming
   cross-model support.
2. Confirm that the V8P has a stored event clip and identify whether the AOSU
   GZ card screen uses the Agora facade or generic Tuya IPC. Use
   `work/tmp_capstone/aosu_gz_playback_probe.js` for one playback session. If
   available, download that same clip and verify RDT progress, MP4 synthesis
   success, and final file size.
3. Check whether GZ download uses only the existing camera session and whether
   the result can be exported to Home Assistant through a supported mechanism.
   Do not guess the command envelope or copy session data.
4. Implement only a verified clip source. Save verified clips locally with
   event time/source metadata; preserve the live stream's single-client and
   battery-saving behavior.
5. Add local retention and a Home Assistant event-history/playback surface
   after local clips work. Keep recording disabled until the user enables it.
6. Add optional Google Drive sync after local clips work. It requires the
   user's Google OAuth authorization and an application client configuration;
   use the narrow `drive.file` scope, resumable uploads, a retry queue, visible
   sync status, credential-safe logs, and configurable retention/upload policy.
7. A provisional `ring` event type now shares the per-camera Activity event
   entity when AOSU's event card explicitly labels a record as a doorbell/ring
   press. Capture a real V8P press while idle and during P2P to confirm its
   `uniformType`, source, and delivery delay before treating this as verified.
   The panel links to an automation blueprint that sends a selected
   notification and then plays selected media for each `ring` event.
8. Verify the Activity event entity with an actual motion event while the
   battery camera's P2P session is stopped. Measure AOSU indexing delay and
   confirm account/service access. This is best-effort cloud metadata, not a
   real-time push guarantee. Keep generic activity and doorbell ring distinct.
9. Verify playback/live-view switching, clip completeness, audio, Drive sync,
   retention, and battery behavior on the user's Home Assistant host before
   publishing the feature.

## Face identity and visit history

AOSU's cloud Face AI and event recordings are service features with account,
plan, and model eligibility requirements. The integration must not present its
own feature as an unlock for AOSU Protect+ or copy AOSU's face database.

There is a Tuya face-recognition path worth checking before building a local
recognizer: Tuya documents camera cloud APIs to add/change/delete face images,
plus recognized-face events carrying a face ID, optional username, similarity,
timestamp, and image URLs. These are Tuya Camera Open APIs and message-service
events; they are not methods in the unofficial Python P2P frame SDK currently
used here. Tuya's device-side IPC SDK also has face-data callbacks, but those
are firmware integration points for camera manufacturers, not callbacks a
Home Assistant client can register against a retail camera. Whether AOSU's
V8P supports the cloud face APIs, whether its AOSU-linked account can access
them, and whether its face events appear in the existing AOSU event feed are
all unverified.

If the V8P account path cannot expose those Tuya face APIs, the independent
Home Assistant fallback should keep recognition local. Frigate is the
face-recognition engine to evaluate; enrollments and face templates stay in
the user's local storage. The integration can surface recognized-person events
in its UI and Home Assistant entities after a supported image/clip source is
available. Google Drive is for user-authorized event clips only; face
templates and enrollment images should not be uploaded there by default.

The AOSU panel now includes a Frigate-backed face gallery. It listens to
Frigate's `tracked_object_update` MQTT topic, shows recent face crops as round
snapshots, and lets the user enroll an event under an existing or new person
name. It reuses the existing go2rtc feed; it does not start a second P2P
client. The optional face-alert blueprint can separately publish recognized
or unknown results to Home Assistant notifications and the camera logbook.

The current event poller receives event IDs, timestamps, and event types, but
does not retain thumbnails or retrieve clips. It cannot identify a person from
metadata. The camera's decoded frames are only available through the existing
P2P session, so recognition must consume frames from that same session rather
than opening another client. For standby recognition, first verify an
entitlement-authorized event image/clip path; if none is available, this
battery-powered camera cannot provide reliable idle face recognition through
the current API alone.

The desired “who came and went” history needs two distinct signals:
recognized-person detections for arrivals, and a confirmed exit/direction
observation for departures. A motion event or face match alone does not prove
that someone left. Until the doorbell's view supports reliable direction
tracking, label records as visits/detections rather than occupancy or
presence.

Frigate must be event-gated for this battery camera: subscribe to the existing
go2rtc restream only for a bounded analysis window after a motion event, then
release the viewer so the existing idle-shutdown logic can stop the one P2P
session. This means turning the Frigate camera itself off at the end of the
window (`enabled: OFF` through its camera control API/MQTT), not merely turning
its `detect` role off: Frigate continues decoding the configured stream when
object detection is disabled. Do not leave Frigate permanently connected. The
current AOSU event monitor polls every 30 seconds, so measure event-to-trigger
delay and whether the camera remains reachable after that delay. If the event
arrives too late for a useful live burst, prefer an authorized event image/clip
from the event API over keeping the camera awake.

Implementation order:

1. Inspect the V8P's actual AOSU event response and APK API calls for face IDs,
   person names, similarity, and image/clip URLs; the current poller only
   retains event IDs, timestamps, and event types.
2. Verify whether the Tuya Camera Open APIs apply to this AOSU-linked account
   and camera. Do not assume AOSU login credentials are a Tuya cloud-project
   API grant or that the device supports face enrollment.
3. Verify an authorized event thumbnail or clip source without opening a
   second P2P session. If the vendor face event already returns identity,
   surface that event. Otherwise, evaluate local face recognition from the
   event image/clip, or from a bounded Frigate detect window using the existing
   go2rtc restream and existing P2P session.
4. Save event clips locally with configurable retention and a timeline entry.
5. Add optional Google Drive upload using the user's OAuth grant, after local
   clip capture works.
6. Add rename and forget controls for enrolled names, plus confidence controls;
   keep face templates local.
7. Expose recognized-person and unknown-person events as Home Assistant
   entities, then add arrival/departure labels only after direction tracking is
   validated.

## Current limitations

- The AOSU event-card API is implemented as an idle motion metadata source, but
  it has not been runtime-verified on the target account or camera. Polling
  latency and account/service gating remain unknown.
- The Python client has no local-record query/playback implementation yet.
- The APK has a GZ Agora card playback/download path that statically synthesizes
  an MP4 from RDT chunks. Android 10+ stores it under app-private files; a
  separate generic Tuya P2P playback path also exists. Runtime selection for
  the user's V8P and any supported export route remain unknown.
- No real clip has been captured through the metadata-only probe; no HA event
  archive or Drive upload path is implemented yet.
- The Events page now restores event metadata after reload/restart, but it does
  not display images or clips. The Frigate event-window blueprint is supplied
  but has not been installed or verified against the user's MQTT/Frigate setup.
- Live-frame motion cannot distinguish a person from other image changes.
  AOSU event metadata is camera-classified but may be delayed or unavailable
  depending on account and service access.
- Frigate face gallery code is implemented but still needs a live end-to-end
  check against the user's Frigate instance. It requires MQTT, Frigate face
  recognition, retained event snapshots, and Frigate's existing go2rtc input.
  Frigate's face-recognition CPU model requires AVX and AVX2; the Raspberry Pi
  4 cannot host that model, so recognition must run on a compatible Frigate
  host. The Home Assistant panel stores only recent event metadata; Frigate
  owns the face images and training data.
- The gallery does not create a dedicated Home Assistant person entity or
  infer arrivals/departures. Those remain separate follow-up work after
  recognition events and direction tracking are validated.
- The AOSU Protect+ subscription remains separate; this roadmap targets local
  V8P recordings and a Home Assistant-owned, user-authorized Google Drive copy.

## References

- [Tuya IPC live streaming and SD playback APIs](https://developer.tuya.com/en/docs/app-development/ipc?id=Kf5fxtjv15t98)
- [Tuya Android IPC playback tutorial](https://developer.tuya.com/en/docs/app-development/android-ipc-sdk-tutorial?id=Kavqw6037lhs4)
- [AOSU Video Doorbell Pro local-storage specification](https://www.aosulife.com/products/video-doorbell-pro)
- [AOSU Protect+ cloud-storage plans](https://www.aosulife.com/pages/cloud-storage?country=US)
- [Google Drive resumable uploads](https://developers.google.com/drive/api/guides/manage-uploads)
