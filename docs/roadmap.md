# AOSU Camera Integration Roadmap

## Current backend

- Home Assistant camera, motion, and conversation-2 diagnostic entities are
  provided by the integration.
- Account setup and stream options use Home Assistant's built-in flows.
- Camera video uses the existing P2P session, HEVC depacketizer, and decoder.
- No custom Camera Hub panel or companion app is included. Use Home Assistant's
  standard camera entity and built-in dashboard cards.
- Audio record framing is recognized. The first opaque record prefix, RTP
  metadata, sequence gaps, and whitelisted audio fields from channel-0 JSON
  replies are now exposed in diagnostics. Audio codec interpretations remain
  experimental and disabled by default.

## Next work, in dependency order

1. Verify live video end-to-end through the standard Home Assistant camera
   entity on one Home Assistant host at a time.
2. Identify the audio-start/unmute control step and negotiated codec/rate from
   captured channel-0 metadata, the record prefix, and the APK callback metadata.
3. Implement the verified control step and codec depacketizer, then confirm
   audible playback through Home Assistant before enabling audio by default.
4. Capture a real doorbell press while idle and while a P2P session is active.
5. Add a stable event or binary-sensor entity once the event source is known.

## Not implemented

Clarity/profile selection, hardware motion controls, doorbell ring history, and
push-to-talk remain unavailable until their device APIs are verified.
