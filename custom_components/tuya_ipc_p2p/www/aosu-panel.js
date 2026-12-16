/* AOSU-inspired Home Assistant panel, backed by the integration's one camera entity. */
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const COMMUNITY_URL = "https://community.home-assistant.io/t/aosu-v8p-doorbell-camera/1039105";
const GITHUB_ISSUE_URL = "https://github.com/mikeybatoz/ha-aosu-camera/issues/new";
const RING_PITCH_CLASSES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
const RING_NOTE_TO_PITCH = { C: 0, "C#": 1, Db: 1, D: 2, "D#": 3, Eb: 3, E: 4, F: 5, "F#": 6, Gb: 6, G: 7, "G#": 8, Ab: 8, A: 9, "A#": 10, Bb: 10, B: 11 };
const RING_PRESETS = {
  christmas_sparkle: { label: "Christmas sparkle (original)", sequence: "E5:180, G5:180, A5:300, E5:180, G5:180, C6:420, A5:250, G5:250, E5:400", wave: "triangle" },
  christmas_candlelight: { label: "Christmas candlelight (original)", sequence: "C5:260, E5:260, G5:340, E5:240, A5:320, G5:280, E5:260, C5:520", wave: "sine" },
  christmas_sleigh_bells: { label: "Christmas sleigh bells (original)", sequence: "G5:130, E5:130, C5:210, E5:130, G5:130, C6:300, A5:150, F5:150, D5:260, F5:150, A5:360", wave: "triangle" },
  christmas_star: { label: "Christmas star (original)", sequence: "E5:260, G5:260, C6:420, G5:240, B5:240, D6:480, C6:300, E6:300, G6:600", wave: "sine" },
  christmas_holly_bells: { label: "Holly bells (original)", sequence: "C5+E5+G5:300, G5:180, E5:180, C5:300, D5+F5+A5:300, A5:180, F5:180, D5:450", wave: "triangle" },
  winter_bells: { label: "Winter bells (original)", sequence: "C6:280, G5:220, E5:220, G5:380, C6:220, E6:220, G6:500", wave: "triangle" },
  spooky_steps: { label: "Spooky steps (original)", sequence: "C4:240, C#4:240, G3:380, F#3:240, C4:600" },
  warm_welcome: { label: "Warm welcome (original)", sequence: "G4:180, B4:180, D5:320, G5:450, D5:180, B4:180, G4:500" },
  gentle_chime: { label: "Gentle chime (original)", sequence: "C5:300, E5:260, G5:500" },
};

function ringMidiName(midi) {
  return RING_PITCH_CLASSES[((midi % 12) + 12) % 12] + (Math.floor(midi / 12) - 1);
}

function ringFftInPlace(real, imag) {
  const size = real.length;
  for (let i = 1, j = 0; i < size; i += 1) {
    let bit = size >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) {
      [real[i], real[j]] = [real[j], real[i]];
      [imag[i], imag[j]] = [imag[j], imag[i]];
    }
  }
  for (let length = 2; length <= size; length <<= 1) {
    const angle = -2 * Math.PI / length;
    const stepReal = Math.cos(angle);
    const stepImag = Math.sin(angle);
    for (let start = 0; start < size; start += length) {
      let waveReal = 1;
      let waveImag = 0;
      for (let offset = 0; offset < length / 2; offset += 1) {
        const even = start + offset;
        const odd = even + length / 2;
        const oddReal = waveReal * real[odd] - waveImag * imag[odd];
        const oddImag = waveReal * imag[odd] + waveImag * real[odd];
        real[odd] = real[even] - oddReal;
        imag[odd] = imag[even] - oddImag;
        real[even] += oddReal;
        imag[even] += oddImag;
        const nextReal = waveReal * stepReal - waveImag * stepImag;
        waveImag = waveReal * stepImag + waveImag * stepReal;
        waveReal = nextReal;
      }
    }
  }
}

class TuyaIpcP2pAosuPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = undefined;
    this._selected = "";
    this._tab = "devices";
    this._menuOpen = false;
    this._settingsPage = "";
    this._chimeError = "";
    this._pendingChimeSelections = new Map();
    this._chimeFocusedSelect = undefined;
    this._signature = "";
    this._generation = 0;
    this._motionStates = new Map();
    this._events = [];
    this._faceGalleryData = undefined;
    this._faceGalleryDeviceId = "";
    this._faceGalleryTimer = undefined;
    this._faceGalleryLoading = false;
    this._faceGalleryMessage = "";
    this._previewTimer = undefined;
    this._previewImageUrl = undefined;
    this._previewLoadGeneration = 0;
    this._previewActiveSlot = -1;
    this._previewLoading = false;
    this._devicePreviewTimer = undefined;
    this._devicePreviewActiveSlot = -1;
    this._devicePreviewLoading = false;
    this._devicePreviewGeneration = 0;
    this._talkWanted = false;
    this._talkStarting = false;
    this._talkStartSent = false;
    this._talkDeviceId = "";
    this._talkMediaStream = undefined;
    this._talkAudioContext = undefined;
    this._talkProcessor = undefined;
    this._talkFilter = undefined;
    this._talkMuteGain = undefined;
    this._talkPendingBytes = new Uint8Array(0);
    this._talkQueue = [];
    this._talkDrainPromise = undefined;
    this._talkStartPromise = undefined;
    this._talkStopPromise = undefined;
    this._talkError = "";
    this.shadowRoot.addEventListener("click", (event) => this._onClick(event));
    this.shadowRoot.addEventListener("change", (event) => this._onChange(event));
    this.shadowRoot.addEventListener("focusin", (event) => {
      if (event.target instanceof HTMLSelectElement && event.target.dataset.chimeSelect) {
        this._chimeFocusedSelect = event.target;
      }
    });
    this.shadowRoot.addEventListener("focusout", (event) => {
      if (event.target !== this._chimeFocusedSelect) return;
      window.setTimeout(() => {
        if (this.shadowRoot.activeElement !== event.target) {
          this._chimeFocusedSelect = undefined;
          this._updateState();
        }
      }, 0);
    });
    this.shadowRoot.addEventListener("input", (event) => {
      if (!event.target.matches?.("[data-ring-sequence]")) return;
      const preset = this.shadowRoot.querySelector("[data-ring-preset]");
      if (preset?.value !== "custom") preset.value = "custom";
    });
    this.shadowRoot.addEventListener("pointerdown", (event) => this._onTalkPointerDown(event));
    this.shadowRoot.addEventListener("pointerup", (event) => this._onTalkPointerEnd(event));
    this.shadowRoot.addEventListener("pointercancel", (event) => this._onTalkPointerEnd(event));
    this.shadowRoot.addEventListener("lostpointercapture", (event) => this._onTalkPointerEnd(event));
    this.shadowRoot.addEventListener("keydown", (event) => this._onTalkKeyDown(event));
    this.shadowRoot.addEventListener("keydown", (event) => {
      const card = event.target.closest?.('.face-feature[data-action="face-details"]');
      if (card && event.target === card && (event.key === "Enter" || event.key === " ")) {
        event.preventDefault();
        card.click();
      }
    });
    this.shadowRoot.addEventListener("keyup", (event) => this._onTalkKeyUp(event));
    this._onWindowBlur = () => { void this._endTalk(); };
    this._onVisibilityChange = () => {
      if (document.hidden) void this._endTalk();
    };
  }

  set hass(hass) {
    this._hass = hass;
    this._update();
  }

  connectedCallback() {
    window.addEventListener("blur", this._onWindowBlur);
    document.addEventListener("visibilitychange", this._onVisibilityChange);
    this._update();
  }

  disconnectedCallback() {
    window.removeEventListener("blur", this._onWindowBlur);
    document.removeEventListener("visibilitychange", this._onVisibilityChange);
    void this._endTalk();
    this._generation += 1;
    this._previewLoadGeneration += 1;
    this._previewLoading = false;
    clearInterval(this._previewTimer);
    this._previewTimer = undefined;
    clearInterval(this._devicePreviewTimer);
    this._devicePreviewTimer = undefined;
    clearInterval(this._faceGalleryTimer);
    this._faceGalleryTimer = undefined;
  }

  _cameras() {
    if (!this._hass) return [];
    return Object.values(this._hass.states)
      .filter((s) => s.entity_id.startsWith("camera.") && s.attributes.device_id)
      .sort((a, b) => String(a.attributes.friendly_name).localeCompare(String(b.attributes.friendly_name)));
  }

  _deviceEntities(domain, deviceId) {
    if (!this._hass || !deviceId) return [];
    return Object.values(this._hass.states).filter((s) =>
      s.entity_id.startsWith(domain + ".") && s.attributes.device_id === deviceId);
  }

  _update() {
    const cameras = this._cameras();
    if (!cameras.some((c) => c.entity_id === this._selected)) this._selected = cameras[0]?.entity_id || "";
    const signature = cameras.map((c) => c.entity_id + ":" + c.attributes.friendly_name).join("|");
    if (signature !== this._signature) {
      this._signature = signature;
      this._render();
    }
    this._trackMotion();
    this._updateState();
  }

  _trackMotion() {
    const camera = this._cameras().find((c) => c.entity_id === this._selected);
    if (!camera) return;
    const activityEntity = this._deviceEntities("event", camera.attributes.device_id)
      .find((state) => Array.isArray(state.attributes.recent_events));
    const cloudEvents = (activityEntity?.attributes.recent_events || []).map((item) => {
      const eventTypes = Array.isArray(item.event_types) ? item.event_types : [];
      const parsedAt = Date.parse(item.event_time);
      return {
        at: Number.isFinite(parsedAt) ? parsedAt : Date.now(),
        label: "AOSU activity" + (eventTypes.length ? " · " + eventTypes.join(", ") : ""),
        detail: "Event metadata saved by Home Assistant",
        source: "aosu",
      };
    });
    const localEvents = this._events.filter((item) => item.source === "live_frame");
    this._events = [...cloudEvents, ...localEvents]
      .sort((left, right) => right.at - left.at)
      .slice(0, 20);
    for (const state of this._deviceEntities("binary_sensor", camera.attributes.device_id)) {
      if (!/motion/i.test(state.attributes.friendly_name || state.entity_id)) continue;
      const previous = this._motionStates.get(state.entity_id) || {};
      const frameMotionStarted = previous.state === "off" && state.state === "on";
      this._motionStates.set(state.entity_id, { state: state.state });
      if (frameMotionStarted && !activityEntity) {
        this._events.unshift({
          at: Date.now(),
          label: "Motion detected",
          detail: "Detected from live video changes",
          source: "live_frame",
        });
        this._events = this._events.slice(0, 20);
      }
    }
  }

  _render() {
    this._card = undefined;
    this.shadowRoot.innerHTML = `
      <style>
        :host { display:block;min-height:100%;color:#f5f7fa;background:#34495b;font-family:var(--primary-font-family,Roboto,sans-serif); }
        * { box-sizing:border-box; }
        button,select { color:inherit;font:inherit; }
        button { cursor:pointer; }
        .app { height:100vh;height:100dvh;min-height:0;display:flex;flex-direction:column;background:#34495b; }
        .topbar { position:sticky;top:0;z-index:3;min-height:68px;display:flex;align-items:center;gap:13px;
          padding:9px clamp(12px,4vw,44px);background:#34495bf2;border-bottom:1px solid #ffffff12; }
        .back,.icon { width:44px;height:44px;flex:0 0 auto;border:0;border-radius:50%;background:transparent;font-size:26px; }
        .back:hover,.icon:hover { background:#ffffff18; }
        .icon ha-icon,.brand-mark ha-icon,.nav ha-icon,.drawer-item ha-icon { --mdc-icon-size:22px;display:block; }
        .brand-mark { width:34px;height:34px;display:grid;place-items:center;border-radius:11px;background:#d4eaf4;color:#274155;font-size:19px; }
        .header-copy { min-width:0;flex:1;display:flex;align-items:center;gap:8px; }
        .header-name { overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:clamp(18px,2.4vw,24px);font-weight:500; }
        .device-picker { max-width:min(48vw,380px);min-width:0;padding:8px 28px 8px 10px;border:0;border-radius:9px;background:transparent;font-size:clamp(17px,2.2vw,22px);font-weight:500;outline-offset:3px; }
        .device-picker option { color:#18232d; }
        .status { display:flex;align-items:center;gap:7px;color:#d1dce3;font-size:12px;white-space:nowrap; }
        .dot { width:8px;height:8px;border-radius:50%;background:#85929b; }
        .dot.on { background:#58d1a0;box-shadow:0 0 8px #58d1a088; }
        main { width:min(1240px,100%);min-height:0;margin:0 auto;padding:24px clamp(12px,3vw,34px) 30px;flex:1;overflow-y:auto;overscroll-behavior:contain; }
        .page[hidden],.settings-detail[hidden],.settings-home[hidden] { display:none; }
        .page-heading { display:flex;align-items:end;justify-content:space-between;gap:12px;margin:4px 2px 18px; }
        h1 { margin:0;font-size:24px;font-weight:500;letter-spacing:.01em; }
        h2 { margin:24px 2px 13px;font-size:18px;font-weight:500; }
        .subheading { color:#c5d3dc;font-size:13px;line-height:1.5; }
        .device-grid { display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,290px),1fr));gap:17px; }
        .device-card { overflow:hidden;border:1px solid #ffffff17;border-radius:15px;background:#263a4a;box-shadow:0 8px 24px #17263140; }
        .card-image { position:relative;display:block;width:100%;aspect-ratio:16/10;overflow:hidden;padding:0;border:0;background:#15232e;text-align:center; }
        .card-image-stack { position:absolute;inset:0;display:block;overflow:hidden; }
        .card-preview { position:absolute;inset:0;width:100%;height:100%;display:block;object-fit:cover;opacity:0; }
        .card-preview.active { opacity:1; }
        .card-placeholder { position:absolute;inset:0;display:grid;place-items:center;color:#d1dee6;font-size:38px; }
        .card-placeholder[hidden] { display:none; }
        .card-state { position:absolute;top:11px;left:11px;padding:6px 10px;border-radius:16px;background:#15232ed9;color:#eff7fa;font-size:11px; }
        .card-details { display:flex;align-items:center;gap:10px;padding:13px 14px 10px; }
        .card-copy { min-width:0;flex:1; }
        .card-title { overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:500; }
        .card-subtitle { margin-top:4px;color:#bdcbd4;font-size:12px; }
        .card-arrow { color:#c9dce6;font-size:21px; }
        .card-actions { padding:0 14px 14px; }
        .primary { min-height:40px;padding:9px 17px;border:0;border-radius:22px;background:#d7ebf4;color:#233c4e;font-weight:600; }
        .primary:hover { background:#e9f5fa; }
        .face-feature { display:grid;grid-template-columns:78px minmax(0,1fr) auto;align-items:center;gap:18px;
          margin:20px 0 8px;padding:18px 22px;border:1px solid #c4d8ff;border-radius:20px;
          color:#152f58;background:linear-gradient(112deg,#d8e8ff 0%,#c7d4ff 58%,#b5c9ff 100%);
          box-shadow:0 8px 22px #17263124; }
        .face-feature[hidden] { display:none; }
        .face-feature { cursor:pointer; }
        .face-feature:focus-visible { outline:3px solid #2459ec;outline-offset:3px; }
        .face-feature-icon { width:72px;height:72px;display:grid;place-items:center;border-radius:50%;
          color:#fff;background:radial-gradient(circle at 35% 28%,#91e7ff,#4388ff 60%,#3157d9);
          box-shadow:0 5px 18px #376be866; }
        .face-feature-icon ha-icon { --mdc-icon-size:42px; }
        .face-feature-copy { min-width:0; }
        .face-feature-title { font-size:19px;font-weight:600;line-height:1.25; }
        .face-feature-description { margin-top:4px;font-size:14px;line-height:1.4; }
        .face-feature-status { display:inline-block;margin-top:7px;color:#3c5680;font-size:11px; }
        .face-feature-button { min-height:42px;padding:9px 18px;border:0;border-radius:24px;color:#fff;
          background:linear-gradient(110deg,#4457ed,#378cf1);font-weight:600;white-space:nowrap; }
        .face-feature-button:hover { filter:brightness(1.06); }
        .face-gallery { display:grid;gap:16px; }
        .face-gallery-intro { margin:0 0 4px;color:#c5d3dc;line-height:1.5; }
        .face-gallery-status { min-height:24px;color:#c5d3dc;font-size:13px;line-height:1.5; }
        .face-gallery-grid { display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:13px; }
        .face-card { min-width:0;display:flex;align-items:center;gap:12px;padding:12px;border:1px solid #ffffff16;
          border-radius:14px;background:#ffffff0a; }
        .face-avatar { width:72px;height:72px;flex:0 0 72px;overflow:hidden;border-radius:50%;object-fit:cover;
          background:#172936;border:2px solid #d8edf844; }
        .face-avatar-placeholder { width:72px;height:72px;flex:0 0 72px;display:grid;place-items:center;
          border-radius:50%;background:#ffffff12;color:#c6d9e4; }
        .face-avatar-placeholder ha-icon { --mdc-icon-size:35px; }
        .face-card-copy { min-width:0;flex:1; }
        .face-card-name { overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:600; }
        .face-card-detail { margin-top:4px;color:#bdcbd4;font-size:12px; }
        .face-card-controls { display:flex;gap:7px;margin-top:9px; }
        .face-person-select { min-width:0;max-width:100%;flex:1;padding:7px 25px 7px 8px;border:1px solid #ffffff20;
          border-radius:8px;background:#263a4a;color:#f4f7fa;font-size:12px; }
        .face-save { padding:7px 11px;border:0;border-radius:18px;background:#d7ebf4;color:#233c4e;font-size:12px;font-weight:600; }
        .viewer { width:100%;aspect-ratio:16/9;min-height:210px;overflow:hidden;display:grid;place-items:center;background:#101820;border-radius:13px;box-shadow:0 10px 28px #111c2580; }
        .mount,.preview-button { width:100%;height:100%;display:block; }
        .preview-button { position:relative;padding:0;border:0;background:#101820;color:inherit; }
        .preview-img { position:absolute;inset:0;width:100%;height:100%;display:block;object-fit:contain;opacity:0;transition:none; }
        .preview-img.active { opacity:1; }
        .preview-placeholder { position:absolute;inset:0;display:grid;place-items:center;padding:20px;color:#d0dbe2;text-align:center; }
        .preview-placeholder[hidden] { display:none; }
        .preview-hint { position:absolute;right:14px;bottom:14px;padding:8px 12px;border-radius:18px;background:#14232dcc;color:white;font-size:12px; }
        .empty,.fallback { min-height:220px;display:flex;align-items:center;justify-content:center;flex-direction:column;gap:12px;padding:28px;color:#d0dbe2;text-align:center;line-height:1.5; }
        .actions { display:flex;justify-content:center;gap:16px;padding:18px 8px 5px; }
        .action { min-width:82px;border:0;background:transparent;color:#f4f7fa;display:flex;flex-direction:column;align-items:center;gap:7px; }
        .bubble { width:54px;height:54px;border:1px solid #b7d3e466;border-radius:50%;background:#ffffff0c;display:grid;place-items:center;font-size:22px; }
        .action[disabled] { opacity:.44;cursor:not-allowed; }
        .action.talking .bubble { background:#c84a4a;color:white;border-color:#ffaaaa; }
        .action.talk-pending { opacity:.68; }
        .action[data-action="talk-hold"] { touch-action:none;user-select:none;-webkit-user-select:none; }
        .label { font-size:12px;color:#d5e1e9; }
        .notice { margin:12px 2px;padding:14px 16px;border:1px solid #b7d3e433;border-radius:11px;color:#d3dfe6;background:#ffffff08;line-height:1.5; }
        .notice strong { color:white; }
        .ring-studio { display:grid;gap:12px;margin:14px 2px;padding:16px;border:1px solid #b7d3e433;border-radius:13px;background:#ffffff08; }
        .ring-studio h3 { margin:0;font-size:17px;font-weight:500; }
        .ring-studio p { margin:0;color:#c5d3dc;font-size:13px;line-height:1.5; }
        .ring-studio label { display:grid;gap:6px;color:#e8eef2;font-size:13px; }
        .ring-studio textarea,.ring-studio select,.ring-studio input[type="file"] { width:100%;padding:10px;border:1px solid #ffffff24;border-radius:9px;background:#233747;color:#f5f7fa;font:inherit; }
        .ring-studio textarea { min-height:88px;resize:vertical;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:13px; }
        .ring-studio-grid { display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px; }
        .ring-studio-buttons { display:flex;flex-wrap:wrap;gap:8px; }
        .ring-studio-button { min-height:38px;padding:8px 14px;border:1px solid #ffffff28;border-radius:20px;background:#d7ebf4;color:#233c4e;font-weight:600; }
        .ring-studio-button.secondary { background:#ffffff10;color:#f5f7fa; }
        .ring-studio-status { min-height:20px;white-space:pre-wrap;color:#d5e1e9;font-size:13px;line-height:1.5; }
        .chime-select-control { display:grid;grid-template-columns:minmax(0,1fr) auto;gap:8px;align-items:center; }
        .chime-select-control .row { min-width:0;margin:0; }
        .chime-apply { min-width:82px; }
        .rows { display:grid;gap:9px; }
        .row { width:100%;min-height:66px;display:flex;align-items:center;gap:13px;padding:12px 14px;border:1px solid #ffffff10;border-radius:12px;background:#ffffff0c;color:inherit;text-align:left; }
        button.row:hover { background:#ffffff16; }
        .row-icon { width:39px;height:39px;display:grid;place-items:center;border-radius:50%;background:#d8edf81a;font-size:18px;flex:0 0 auto; }
        .row-icon ha-icon { --mdc-icon-size:20px; }
        .copy { min-width:0;flex:1; }
        .row-title { font-weight:500; }
        .detail { margin-top:4px;color:#bdcbd4;font-size:13px;line-height:1.4; }
        .value { color:#c4d4de;font-size:13px; }
        .row-chevron { color:#c5d6df;font-size:20px; }
        .back-row { margin:0 0 15px;padding:6px 0;border:0;background:transparent;color:#deedf4;font-size:14px; }
        .nav { position:relative;bottom:auto;z-index:2;flex:0 0 auto;display:flex;justify-content:center;gap:8px;padding:8px 12px max(10px,env(safe-area-inset-bottom));background:#293b49;border-top:1px solid #ffffff16; }
        .nav button { min-width:82px;border:0;border-radius:11px;padding:8px 10px;color:#c3d1da;background:transparent;display:flex;align-items:center;flex-direction:column;gap:4px;font-size:11px; }
        .nav button.active { color:#f4f9fc;background:#d8edf81a; }
        .symbol { font-size:19px;line-height:1; }
        .drawer-scrim { position:fixed;inset:0;z-index:7;background:#071018a8; }
        .drawer-scrim[hidden],.drawer[hidden] { display:none; }
        .drawer { position:fixed;inset:0 auto 0 0;z-index:8;width:min(390px,88vw);max-height:100dvh;overflow:auto;
          padding:18px 15px max(20px,env(safe-area-inset-bottom));background:#f2f1f6;color:#24262b;
          box-shadow:12px 0 36px #07101844; }
        .drawer-profile { min-height:66px;display:flex;align-items:center;gap:12px;padding:3px 8px 16px; }
        .drawer-avatar { width:48px;height:48px;display:grid;place-items:center;flex:0 0 auto;border-radius:50%;
          background:#2481c8;color:#fff; }
        .drawer-avatar ha-icon { --mdc-icon-size:28px; }
        .drawer-profile-copy { min-width:0;display:grid;gap:3px; }
        .drawer-user-name { overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:16px;font-weight:600; }
        .drawer-camera-count { color:#73777e;font-size:13px; }
        .drawer-suite-card { min-height:112px;display:flex;align-items:center;justify-content:space-between;gap:12px;
          margin:0 0 14px;padding:16px 18px;border:1px solid #ffffffaa;border-radius:20px;
          background:linear-gradient(135deg,#9fadc2 0%,#8996aa 100%);color:#fff; }
        .drawer-suite-copy { min-width:0; }
        .drawer-suite-name { font-size:17px;font-weight:600; }
        .drawer-suite-detail { margin-top:6px;color:#f3f5fa;font-size:13px;line-height:1.35; }
        .drawer-suite-button { flex:0 0 auto;padding:9px 13px;border:0;border-radius:20px;background:#fff;color:#2879bd;
          font-size:13px;font-weight:600; }
        .drawer-group { display:grid;gap:0;overflow:hidden;margin:0 0 13px;padding:3px 0;border-radius:20px;background:#fff;
          box-shadow:0 2px 9px #2633420a; }
        .drawer-item { width:100%;min-height:56px;display:flex;align-items:center;gap:13px;padding:0 19px;border:0;
          border-radius:0;background:transparent;color:#26282d;text-align:left;font-size:16px; }
        .drawer-item:hover,.drawer-item.active { background:#f3f6f9;color:#176eb0; }
        .drawer-item ha-icon { width:23px;color:#59616a;--mdc-icon-size:22px; }
        .drawer-item:hover ha-icon { color:#176eb0; }
        .contact-form { display:grid;gap:14px;max-width:720px; }
        .contact-field { display:grid;gap:7px;color:#d9e4ea;font-size:14px;font-weight:500; }
        .contact-field input,.contact-field textarea { width:100%;padding:12px 13px;border:1px solid #ffffff28;border-radius:10px;
          outline:none;background:#203543;color:#f5f7fa;font:inherit;font-weight:400; }
        .contact-field input:focus,.contact-field textarea:focus { border-color:#8bc9ec;box-shadow:0 0 0 2px #8bc9ec44; }
        .contact-field textarea { min-height:180px;resize:vertical;line-height:1.5; }
        .contact-actions { display:flex;flex-wrap:wrap;gap:10px; }
        .contact-status { min-height:24px;color:#d9e4ea;font-size:13px;line-height:1.5; }
        a { color:#d7eefb;text-decoration:none; }
        a:hover { text-decoration:underline; }
        @media(max-width:600px) { .topbar { min-height:60px;gap:7px;padding-inline:8px; } main { padding:18px 12px 24px; } .viewer { min-height:185px; } .nav button { min-width:66px; } .status { font-size:11px; }
          .chime-select-control { grid-template-columns:minmax(0,1fr); }
          .chime-apply { justify-self:end; }
          .face-feature { grid-template-columns:58px minmax(0,1fr);gap:13px;padding:16px; }
          .face-feature-icon { width:56px;height:56px; }
          .face-feature-icon ha-icon { --mdc-icon-size:34px; }
          .face-feature-title { font-size:17px; }
          .face-feature-description { font-size:13px; }
          .face-feature-button { grid-column:2;justify-self:end;min-height:38px;padding:7px 17px; }
        }
      </style>
      <div class="app">
        <header class="topbar">
          <button class="icon" data-action="menu" aria-label="Open navigation menu" aria-expanded="false"><ha-icon icon="mdi:menu"></ha-icon></button>
          <span class="brand-mark" aria-hidden="true"><ha-icon icon="mdi:doorbell-video"></ha-icon></span>
          <div class="header-copy"><span class="header-name">Devices</span><select class="device-picker" aria-label="Choose camera" hidden></select></div>
          <div class="status"><span class="dot"></span><span class="status-text">Waiting</span></div>
          <button class="icon add-camera" data-action="add-camera" aria-label="Add or manage cameras" title="Add or manage cameras"><ha-icon icon="mdi:plus"></ha-icon></button>
          <button class="icon" data-action="settings" aria-label="Settings"><ha-icon icon="mdi:cog-outline"></ha-icon></button>
        </header>
        <div class="drawer-scrim" data-action="menu-close" hidden></div>
        <aside class="drawer" aria-label="AOSU camera navigation" hidden>
          <div class="drawer-profile">
            <span class="drawer-avatar" aria-hidden="true"><ha-icon icon="mdi:home-account"></ha-icon></span>
            <div class="drawer-profile-copy"><span class="drawer-user-name">Home Assistant</span><span class="drawer-camera-count">0 cameras</span></div>
          </div>
          <section class="drawer-suite-card" aria-label="AOSU Camera Suite">
            <div class="drawer-suite-copy"><div class="drawer-suite-name">AOSU Camera Suite</div>
              <div class="drawer-suite-detail">Your cameras, managed in Home Assistant</div></div>
            <button class="drawer-suite-button" data-tab="devices">Devices</button>
          </section>
          <nav class="drawer-group" aria-label="Camera management">
            <button class="drawer-item" data-action="add-camera"><ha-icon icon="mdi:account-cog-outline"></ha-icon><span>Account management</span></button>
            <button class="drawer-item" data-tab="devices"><ha-icon icon="mdi:camera-multiple-outline"></ha-icon><span>My cameras</span></button>
            <button class="drawer-item" data-tab="settings"><ha-icon icon="mdi:tune-variant"></ha-icon><span>Other settings</span></button>
          </nav>
          <nav class="drawer-group" aria-label="Community and support">
            <button class="drawer-item" data-action="community"><ha-icon icon="mdi:web"></ha-icon><span>Community</span></button>
            <button class="drawer-item" data-tab="contact"><ha-icon icon="mdi:headset"></ha-icon><span>Contact Us</span></button>
          </nav>
          <nav class="drawer-group" aria-label="Project information">
            <button class="drawer-item" data-tab="about"><ha-icon icon="mdi:information-outline"></ha-icon><span>About</span></button>
            <button class="drawer-item" data-tab="privacy"><ha-icon icon="mdi:shield-lock-outline"></ha-icon><span>Privacy and data</span></button>
            <a class="drawer-item" href="https://github.com/mikeybatoz/ha-aosu-camera/blob/main/LICENSE" target="_blank" rel="noopener noreferrer">
              <ha-icon icon="mdi:license"></ha-icon><span>Open source license</span></a>
          </nav>
        </aside>
        <main>
          <section class="page devices-page">
            <div class="page-heading"><div><h1>Devices</h1><div class="subheading">Your cameras in one place</div></div></div>
            <div class="device-grid"></div>
            <article class="face-feature" data-action="face-details" tabindex="0" aria-label="Open facial recognition" hidden>
              <div class="face-feature-icon" aria-hidden="true"><ha-icon icon="mdi:face-recognition"></ha-icon></div>
              <div class="face-feature-copy">
                <div class="face-feature-title">Facial recognition</div>
                <div class="face-feature-description">Family member identification and familiar-face alerts</div>
                <span class="face-feature-status">Review face snapshots and identify people locally with Frigate</span>
              </div>
              <button class="face-feature-button" data-action="face-details">Details</button>
            </article>
            <div class="notice no-cameras" hidden>No cameras are configured yet. Add the Tuya IPC P2P integration to discover a camera.</div>
          </section>
          <section class="page live-page" hidden>
            <div class="viewer"><div class="mount"></div></div>
            <div class="actions">
              <button class="action" data-action="talk-hold" aria-pressed="false" title="Press and hold to speak">
                <span class="bubble">🎙</span><span class="label">Talk</span></button>
              <button class="action" data-action="events"><span class="bubble">▤</span><span class="label">Events</span></button>
            </div>
            <div class="notice talk-live-note" hidden></div>
            <div class="notice audio-note"></div>
          </section>
          <section class="page events-page" hidden>
            <div class="page-heading"><div><h1>Events</h1><div class="subheading">Activity reported for the selected camera</div></div></div>
            <div class="rows event-rows"></div>
            <div class="notice motion-note"></div><div class="notice face-note"></div>
          </section>
          <section class="page settings-page" hidden>
            <div class="page-heading"><div><h1 class="settings-title">Device settings</h1><div class="subheading">Camera options and information</div></div></div>
            <div class="settings-home"><div class="rows settings-rows"></div></div>
            <div class="settings-detail" hidden><button class="back-row" data-action="settings-back">‹ &nbsp; All settings</button><div class="page-heading"><div><h1 class="settings-detail-title"></h1></div></div><div class="rows settings-detail-rows"></div><div class="notice settings-detail-note"></div></div>
          </section>
          <section class="page contact-page" hidden>
            <div class="page-heading"><div><h1>Contact Us</h1><div class="subheading">Send feedback or ask for help from the community.</div></div></div>
            <div class="contact-form">
              <div class="notice">Your draft stays in this page until you open GitHub or copy it to the Home Assistant forum. Nothing is submitted automatically. Don’t include passwords, tokens, or camera keys.</div>
              <label class="contact-field">Subject<input class="contact-subject" maxlength="120" placeholder="How can we help?"></label>
              <label class="contact-field">Message<textarea class="contact-message" maxlength="10000" placeholder="Describe what happened, what you expected, and any details that may help."></textarea></label>
              <div class="contact-actions">
                <button class="primary" data-action="contact-github">Copy draft and open GitHub</button>
                <button class="primary" data-action="contact-forum">Copy draft and open forum</button>
              </div>
              <div class="contact-status" role="status" aria-live="polite"></div>
            </div>
          </section>
          <section class="page about-page" hidden>
            <div class="page-heading"><div><h1>About</h1><div class="subheading">AOSU Camera Suite for Home Assistant</div></div></div>
            <div class="notice"><strong>Community project.</strong> This unofficial panel uses the camera entities already provided by the integration. It does not start a second camera session.</div>
            <div class="notice">Support drafts open the project’s GitHub issue form or the Home Assistant community topic. Your message is not sent until you submit it there.</div>
            <div class="rows">
              <a class="row" href="https://github.com/mikeybatoz/ha-aosu-camera" target="_blank" rel="noopener noreferrer"><span class="row-icon"><ha-icon icon="mdi:github"></ha-icon></span><span class="copy"><span class="row-title">Project on GitHub</span></span><span class="row-chevron">›</span></a>
              <a class="row" href="https://community.home-assistant.io/t/aosu-v8p-doorbell-camera/1039105" target="_blank" rel="noopener noreferrer"><span class="row-icon"><ha-icon icon="mdi:forum-outline"></ha-icon></span><span class="copy"><span class="row-title">Home Assistant community</span></span><span class="row-chevron">›</span></a>
            </div>
          </section>
          <section class="page privacy-page" hidden>
            <div class="page-heading"><div><h1>Privacy and data</h1><div class="subheading">What this panel does with your information</div></div></div>
            <div class="notice"><strong>Local panel behavior.</strong> The panel reads Home Assistant camera entities and sends support text only when you choose GitHub or the forum. It does not attach diagnostics, credentials, or camera keys automatically.</div>
            <div class="notice">The integration stores its configured account and camera settings in Home Assistant and communicates with the AOSU/Tuya services needed for login and streaming. Frigate face snapshots are requested from your configured Frigate server.</div>
            <div class="notice">GitHub and the Home Assistant Community are external services. If you submit a message there, their accounts and privacy policies apply.</div>
          </section>
        </main>
        <nav class="nav" aria-label="Camera sections">
          <button class="active" data-tab="devices"><ha-icon icon="mdi:home-outline"></ha-icon><span>Devices</span></button>
          <button data-tab="live"><ha-icon icon="mdi:video-outline"></ha-icon><span>Live View</span></button>
          <button data-tab="events"><ha-icon icon="mdi:calendar-clock"></ha-icon><span>Events</span></button>
          <button data-tab="settings"><ha-icon icon="mdi:cog-outline"></ha-icon><span>Settings</span></button>
        </nav>
      </div>`;

    this.shadowRoot.querySelector(".device-picker").addEventListener("change", (event) => {
      void this._endTalk();
      this._selected = event.target.value;
      this._motionStates.clear();
      this._events = [];
      this._render();
      this._updateState();
    });

    const cameras = this._cameras();
    const select = this.shadowRoot.querySelector(".device-picker");
    select.innerHTML = cameras.map((camera) =>
      '<option value="' + esc(camera.entity_id) + '">' +
      esc(camera.attributes.friendly_name || camera.entity_id) + "</option>").join("");
    select.value = this._selected;
    if (this._tab === "live" && this._selected) this._mountCamera(this._selected);
    this._updateState();
  }

  _mountCamera(entityId) {
    const mount = this.shadowRoot.querySelector(".mount");
    const generation = ++this._generation;
    if (!mount || !entityId) return;
    clearInterval(this._previewTimer);
    this._previewImageUrl = undefined;
    this._previewLoadGeneration += 1;
    this._previewActiveSlot = -1;
    this._previewLoading = false;
    mount.innerHTML = '<div class="fallback">Loading the last camera image…</div>';
    this._updatePreview(this._hass?.states?.[entityId], true);
    this._previewTimer = setInterval(() => {
      if (generation === this._generation) {
        this._updatePreview(this._hass?.states?.[entityId], true);
      }
    }, 1500);
  }

  _updatePreview(camera, refresh = false) {
    const mount = this.shadowRoot.querySelector(".mount");
    if (!mount || !camera) return;
    const imageUrl = camera.attributes.entity_picture;
    if (!imageUrl) {
      if (this._previewImageUrl !== null) {
        this._previewImageUrl = null;
        this._previewLoadGeneration += 1;
        this._previewActiveSlot = -1;
        this._previewLoading = false;
        mount.innerHTML = '<div class="fallback">No camera image is cached yet.' +
          '<button class="primary" data-action="open-camera">Open Live View</button></div>';
      }
      return;
    }
    if (!mount.querySelector(".preview-button")) {
      this._previewLoadGeneration += 1;
      this._previewActiveSlot = -1;
      this._previewLoading = false;
      mount.innerHTML = '<button class="preview-button" data-action="open-camera" ' +
        'aria-label="Open Live View"><img class="preview-img" alt="" aria-hidden="true">' +
        '<img class="preview-img" alt="" aria-hidden="true"><span class="preview-placeholder">' +
        'Loading the last camera image…</span><span class="preview-hint">Tap to open Live View</span></button>';
    }
    this._previewImageUrl = imageUrl;
    if (!refresh && this._previewActiveSlot >= 0) return;
    if (this._previewLoading) return;

    const generation = this._previewLoadGeneration;
    const images = mount.querySelectorAll(".preview-img");
    const targetSlot = this._previewActiveSlot === 0 ? 1 : 0;
    const targetImage = images[targetSlot];
    if (!targetImage) return;

    const image = new URL(imageUrl, window.location.href);
    image.searchParams.set("aosu_refresh", String(Date.now()));
    this._previewLoading = true;
    targetImage.onload = () => {
      if (generation !== this._previewLoadGeneration) return;
      if (this._previewActiveSlot >= 0) {
        images[this._previewActiveSlot].classList.remove("active");
      }
      targetImage.classList.add("active");
      this._previewActiveSlot = targetSlot;
      const placeholder = mount.querySelector(".preview-placeholder");
      if (placeholder) placeholder.hidden = true;
      this._previewLoading = false;
    };
    targetImage.onerror = () => {
      if (generation !== this._previewLoadGeneration) return;
      const placeholder = mount.querySelector(".preview-placeholder");
      if (placeholder && this._previewActiveSlot < 0) {
        placeholder.textContent = "Camera image unavailable; tap to open Live View.";
      }
      this._previewLoading = false;
    };
    targetImage.src = image.toString();
  }

  _refreshDevicePreview(camera) {
    if (this._tab !== "devices" || camera.entity_id !== this._selected) return;
    const button = Array.from(this.shadowRoot.querySelectorAll(".card-image"))
      .find((item) => item.dataset.entity === camera.entity_id);
    const images = button?.querySelectorAll(".card-preview");
    const placeholder = button?.querySelector(".card-placeholder");
    const imageUrl = camera.attributes.entity_picture;
    if (!images?.length || !imageUrl || this._devicePreviewLoading) return;

    const generation = this._devicePreviewGeneration;
    const targetSlot = this._devicePreviewActiveSlot === 0 ? 1 : 0;
    const targetImage = images[targetSlot];
    if (!targetImage) return;
    const image = new URL(imageUrl, window.location.href);
    image.searchParams.set("aosu_refresh", String(Date.now()));
    this._devicePreviewLoading = true;
    targetImage.onload = () => {
      if (generation !== this._devicePreviewGeneration) return;
      if (this._devicePreviewActiveSlot >= 0) {
        images[this._devicePreviewActiveSlot].classList.remove("active");
      }
      targetImage.classList.add("active");
      this._devicePreviewActiveSlot = targetSlot;
      if (placeholder) placeholder.hidden = true;
      this._devicePreviewLoading = false;
    };
    targetImage.onerror = () => {
      if (generation !== this._devicePreviewGeneration) return;
      if (placeholder && this._devicePreviewActiveSlot < 0) placeholder.hidden = false;
      this._devicePreviewLoading = false;
    };
    targetImage.src = image.toString();
  }

  _onClick(event) {
    const target = event.composedPath().find((item) =>
      item instanceof HTMLElement && (item.dataset.action || item.dataset.tab));
    if (!target) return;
    if (target.dataset.tab) {
      this._tab = target.dataset.tab;
      this._menuOpen = false;
      if (this._tab === "live" && this._selected) this._mountCamera(this._selected);
      this._updateState();
    } else if (target.dataset.action === "menu") {
      this._menuOpen = !this._menuOpen;
      this._updateState();
    } else if (target.dataset.action === "menu-close") {
      this._menuOpen = false;
      this._updateState();
    } else if (target.dataset.action === "add-camera") {
      this._menuOpen = false;
      window.location.assign("/config/integrations");
    } else if (target.dataset.action === "community") {
      this._menuOpen = false;
      window.open(COMMUNITY_URL, "_blank", "noopener,noreferrer");
      this._updateState();
    } else if (target.dataset.action === "contact-github") {
      void this._openGithubContactDraft();
    } else if (target.dataset.action === "contact-forum") {
      void this._openForumContactDraft();
    } else if (target.dataset.action === "back") {
      if (this._tab === "settings" && this._settingsPage) {
        this._settingsPage = "";
      } else {
        this._tab = "devices";
        this._settingsPage = "";
      }
      this._updateState();
    } else if (target.dataset.action === "settings") {
      this._menuOpen = false;
      this._tab = "settings";
      this._settingsPage = "";
      this._updateState();
    } else if (target.dataset.action === "settings-back") {
      this._settingsPage = "";
      this._updateState();
    } else if (target.dataset.action === "settings-menu") {
      this._settingsPage = target.dataset.page || "";
      this._updateState();
    } else if (target.dataset.action === "chime-toggle") {
      const entityId = target.dataset.entity;
      if (!entityId || !this._hass) return;
      const service = target.dataset.enabled === "true" ? "turn_off" : "turn_on";
      void this._callChimeService("switch", service, { entity_id: entityId });
    } else if (target.dataset.action === "chime-apply") {
      const select = target.closest(".chime-select-control")?.querySelector("[data-chime-select]");
      const entityId = select?.dataset.chimeSelect;
      if (!entityId || !this._hass || select.value === select.dataset.current) return;
      target.disabled = true;
      target.textContent = "Applying…";
      void this._callChimeService("select", "select_option", {
        entity_id: entityId,
        option: select.value,
      }).then((success) => {
        if (!success) this._pendingChimeSelections.delete(entityId);
        if (target.isConnected) {
          target.disabled = false;
          target.textContent = "Apply";
        }
        this._updateState();
      });
    } else if (target.dataset.action === "ring-compose") {
      this._composeRingPhrase();
    } else if (target.dataset.action === "ring-preview") {
      this._exportRing(false);
    } else if (target.dataset.action === "ring-download") {
      this._exportRing(true);
    } else if (target.dataset.action === "face-identify") {
      void this._identifyFace(target.dataset.eventId, target);
    } else if (target.dataset.action === "face-details") {
      this._menuOpen = false;
      this._tab = "settings";
      this._settingsPage = "facial_recognition";
      this._updateState();
    } else if (target.dataset.action === "events") {
      this._tab = "events";
      this._updateState();
    } else if (target.dataset.action === "device-select") {
      const entityId = target.dataset.entity;
      if (!entityId) return;
      this._selected = entityId;
      this._motionStates.clear();
      this._events = [];
      this._tab = "live";
      this._settingsPage = "";
      this._render();
      this._updateState();
    } else if (target.dataset.action === "open-camera") {
      const entityId = target.dataset.entity || this._selected;
      if (entityId) {
        this._selected = entityId;
        this._tab = "live";
        this._settingsPage = "";
        this._render();
        this._updateState();
        this._openMoreInfo(entityId);
      }
    }
  }

  _onChange(event) {
    const target = event.target;
    if (!(target instanceof HTMLSelectElement || target instanceof HTMLInputElement)) return;
    if (target.hasAttribute("data-ring-recording") && target.files?.[0]) {
      void this._analyzeRingRecording(target.files[0]);
      return;
    }
    if (target.hasAttribute("data-ring-preset")) {
      this._setRingPreset(target.value);
      return;
    }
    if (target.dataset.chimeSelect) {
      this._pendingChimeSelections.set(target.dataset.chimeSelect, target.value);
      const apply = target.closest(".chime-select-control")?.querySelector('[data-action="chime-apply"]');
      if (apply) apply.disabled = target.value === target.dataset.current;
      return;
    }
    if (!this._hass) return;
    if (target.dataset.chimeVolume) {
      void this._callChimeService("number", "set_value", {
        entity_id: target.dataset.chimeVolume,
        value: Number(target.value),
      });
    }
  }

  _ringStudioStatus(message) {
    const status = this.shadowRoot.querySelector(".ring-studio-status");
    if (status) status.textContent = message;
  }

  _setRingPreset(presetId) {
    const preset = RING_PRESETS[presetId];
    if (!preset) {
      this._ringStudioStatus("Choose an original chime preset, or enter your own notes below.");
      return;
    }
    const sequence = this.shadowRoot.querySelector("[data-ring-sequence]");
    if (sequence) sequence.value = preset.sequence;
    const wave = this.shadowRoot.querySelector("[data-ring-wave]");
    if (wave && preset.wave) wave.value = preset.wave;
    this._ringStudioStatus(preset.label + " is ready. Preview it or download the WAV; you can edit the notes before exporting.");
  }

  _composeRingPhrase() {
    const key = this.shadowRoot.querySelector("[data-ring-key]")?.value || "C";
    const scale = this.shadowRoot.querySelector("[data-ring-scale]")?.value || "major";
    const sequence = this.shadowRoot.querySelector("[data-ring-sequence]");
    if (!sequence || RING_NOTE_TO_PITCH[key] === undefined) return;
    const root = 72 + RING_NOTE_TO_PITCH[key];
    const intervals = {
      major: [0, 4, 7, 12, 7, 4, 0],
      minor: [0, 3, 7, 12, 7, 3, 0],
      major_pentatonic: [0, 4, 7, 12, 7, 4, 0],
      minor_pentatonic: [0, 3, 7, 12, 7, 3, 0],
    }[scale] || [0, 4, 7, 12, 7, 4, 0];
    const durations = [180, 180, 320, 420, 180, 180, 500];
    sequence.value = intervals.map((interval, index) => ringMidiName(root + interval) + ":" + durations[index]).join(", ");
    const preset = this.shadowRoot.querySelector("[data-ring-preset]");
    if (preset) preset.value = "custom";
    this._ringStudioStatus("Created a " + key + " " + scale.replaceAll("_", " ") + " starter phrase. Edit the notes or add chords, then preview or download it.");
  }

  _parseRingSequence() {
    const source = this.shadowRoot.querySelector("[data-ring-sequence]")?.value || "";
    const entries = source.split(/[\n,;]+/).map((item) => item.trim()).filter(Boolean);
    if (!entries.length || entries.length > 28) throw new Error("Enter 1–28 notes or chords, separated by commas.");
    let totalMs = 0;
    const parsed = entries.map((entry) => {
      const parts = entry.split(":");
      if (parts.length > 2) throw new Error("Use note:milliseconds, for example C5:300 or C4+E4+G4:500.");
      const noteNames = parts[0].trim().split("+");
      if (!noteNames.length || noteNames.length > 6) throw new Error("A chord can contain up to six notes.");
      const notes = noteNames.map((name) => {
        const match = /^([A-Ga-g])([#b]?)(-?\d)$/.exec(name.trim());
        if (!match) throw new Error("Could not read note '" + name + "'. Use names such as C5, F#4, or Bb3.");
        const pitchName = match[1].toUpperCase() + match[2];
        const pitch = RING_NOTE_TO_PITCH[pitchName];
        const midi = (Number(match[3]) + 1) * 12 + pitch;
        if (pitch === undefined || midi < 24 || midi > 108) throw new Error("Note '" + name + "' is outside the supported range.");
        return midi;
      });
      const duration = parts[1] ? Number(parts[1].trim()) : 260;
      if (!Number.isInteger(duration) || duration < 90 || duration > 2000) throw new Error("Each note duration must be 90–2000 milliseconds.");
      totalMs += duration + 60;
      return { notes, duration };
    });
    if (totalMs > 12000) throw new Error("Keep the complete ring under 12 seconds.");
    return parsed;
  }

  _ringWavBlob() {
    const sequence = this._parseRingSequence();
    const sampleRate = 44100;
    const gapSamples = Math.round(sampleRate * 0.06);
    const totalSamples = sequence.reduce((sum, item, index) =>
      sum + Math.round(sampleRate * item.duration / 1000) + (index === sequence.length - 1 ? 0 : gapSamples), 0);
    const samples = new Float32Array(totalSamples);
    const waveform = this.shadowRoot.querySelector("[data-ring-wave]")?.value || "sine";
    let offset = 0;
    for (const item of sequence) {
      const length = Math.round(sampleRate * item.duration / 1000);
      const attack = Math.max(1, Math.round(sampleRate * 0.012));
      const release = Math.max(1, Math.min(Math.round(sampleRate * 0.09), Math.round(length * 0.3)));
      for (const midi of item.notes) {
        const frequency = 440 * Math.pow(2, (midi - 69) / 12);
        const amplitude = 0.52 / Math.sqrt(item.notes.length);
        for (let i = 0; i < length; i += 1) {
          const phase = 2 * Math.PI * frequency * i / sampleRate;
          const sine = Math.sin(phase);
          const tone = waveform === "triangle" ? 2 * Math.asin(sine) / Math.PI
            : waveform === "square" ? (sine >= 0 ? 1 : -1) : sine;
          const envelope = Math.min(1, i / attack, (length - i) / release);
          samples[offset + i] += tone * amplitude * Math.max(0, envelope);
        }
      }
      offset += length + gapSamples;
    }
    let peak = 0;
    for (const sample of samples) peak = Math.max(peak, Math.abs(sample));
    const gain = peak > 0.88 ? 0.88 / peak : 1;
    const dataBytes = samples.length * 2;
    const buffer = new ArrayBuffer(44 + dataBytes);
    const view = new DataView(buffer);
    const writeText = (at, value) => { for (let i = 0; i < value.length; i += 1) view.setUint8(at + i, value.charCodeAt(i)); };
    writeText(0, "RIFF"); view.setUint32(4, 36 + dataBytes, true); writeText(8, "WAVE");
    writeText(12, "fmt "); view.setUint32(16, 16, true); view.setUint16(20, 1, true);
    view.setUint16(22, 1, true); view.setUint32(24, sampleRate, true); view.setUint32(28, sampleRate * 2, true);
    view.setUint16(32, 2, true); view.setUint16(34, 16, true); writeText(36, "data"); view.setUint32(40, dataBytes, true);
    for (let i = 0; i < samples.length; i += 1) {
      const value = Math.max(-1, Math.min(1, samples[i] * gain));
      view.setInt16(44 + i * 2, Math.round(value < 0 ? value * 32768 : value * 32767), true);
    }
    return new Blob([buffer], { type: "audio/wav" });
  }

  _exportRing(download) {
    try {
      const blob = this._ringWavBlob();
      const url = URL.createObjectURL(blob);
      if (download) {
        const selectedPreset = this.shadowRoot.querySelector("[data-ring-preset]")?.value;
        const preset = RING_PRESETS[selectedPreset];
        const sequence = this.shadowRoot.querySelector("[data-ring-sequence]")?.value.trim();
        const stem = preset && sequence === preset.sequence
          ? "aosu-" + selectedPreset.replaceAll("_", "-")
          : "aosu-custom-ring";
        const filename = stem + ".wav";
        const link = document.createElement("a");
        link.href = url;
        link.download = filename;
        link.style.display = "none";
        document.body.appendChild(link);
        link.click();
        link.remove();
        window.setTimeout(() => URL.revokeObjectURL(url), 30000);
        this._ringStudioStatus("Downloaded " + filename + ". Add it to Home Assistant Media, then select it in your doorbell ring automation.");
        return;
      }
      if (this._ringPreviewAudio) this._ringPreviewAudio.pause();
      const player = new Audio(url);
      this._ringPreviewAudio = player;
      player.addEventListener("ended", () => URL.revokeObjectURL(url), { once: true });
      player.addEventListener("error", () => URL.revokeObjectURL(url), { once: true });
      player.play().then(() => this._ringStudioStatus("Previewing through this browser’s audio output—not through the HomeBase."))
        .catch(() => this._ringStudioStatus("The browser blocked playback. Press Preview again to allow audio."));
    } catch (error) {
      this._ringStudioStatus(error?.message || "Could not create that ring. Check the note sequence.");
    }
  }

  async _analyzeRingRecording(file) {
    if (file.size > 25000000) {
      this._ringStudioStatus("Choose a recording smaller than 25 MB.");
      return;
    }
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (!AudioContextClass) {
      this._ringStudioStatus("This browser does not provide audio analysis.");
      return;
    }
    let context;
    try {
      this._ringStudioStatus("Analyzing the recording’s strongest pitches…");
      context = new AudioContextClass();
      const decoded = await context.decodeAudioData(await file.arrayBuffer());
      const frameSize = 4096;
      const hopSize = 2048;
      const sampleRate = decoded.sampleRate;
      const channelCount = decoded.numberOfChannels;
      const channels = Array.from({ length: channelCount }, (_, index) => decoded.getChannelData(index));
      const maxLength = Math.min(decoded.length, Math.floor(sampleRate * 20));
      const notesSeen = new Set();
      const segments = [];
      let previous = "";
      for (let start = 0; start < maxLength; start += hopSize) {
        const real = new Float64Array(frameSize);
        const imag = new Float64Array(frameSize);
        let energy = 0;
        for (let i = 0; i < frameSize && start + i < maxLength; i += 1) {
          let sample = 0;
          for (const channel of channels) sample += channel[start + i] || 0;
          sample /= channelCount;
          energy += sample * sample;
          const window = 0.5 - 0.5 * Math.cos(2 * Math.PI * i / (frameSize - 1));
          real[i] = sample * window;
        }
        if (Math.sqrt(energy / frameSize) < 0.003) {
          previous = "";
          continue;
        }
        ringFftInPlace(real, imag);
        const magnitudes = new Float64Array(frameSize / 2);
        let strongest = 0;
        for (let bin = 1; bin < magnitudes.length; bin += 1) {
          magnitudes[bin] = Math.hypot(real[bin], imag[bin]);
          if (bin * sampleRate / frameSize >= 100 && bin * sampleRate / frameSize <= 2600) {
            strongest = Math.max(strongest, magnitudes[bin]);
          }
        }
        const candidates = [];
        const minBin = Math.max(2, Math.ceil(100 * frameSize / sampleRate));
        const maxBin = Math.min(magnitudes.length - 2, Math.floor(2600 * frameSize / sampleRate));
        for (let bin = minBin; bin <= maxBin; bin += 1) {
          const magnitude = magnitudes[bin];
          if (magnitude < strongest * 0.17 || magnitude <= magnitudes[bin - 1] || magnitude < magnitudes[bin + 1]) continue;
          const left = Math.log(Math.max(magnitudes[bin - 1], 1e-12));
          const center = Math.log(Math.max(magnitude, 1e-12));
          const right = Math.log(Math.max(magnitudes[bin + 1], 1e-12));
          const denominator = left - 2 * center + right;
          const adjustment = denominator ? Math.max(-0.5, Math.min(0.5, 0.5 * (left - right) / denominator)) : 0;
          const frequency = (bin + adjustment) * sampleRate / frameSize;
          const midi = Math.round(69 + 12 * Math.log2(frequency / 440));
          candidates.push({ midi, frequency, magnitude });
        }
        candidates.sort((a, b) => b.magnitude - a.magnitude);
        const selected = [];
        for (const candidate of candidates) {
          if (selected.some((item) => {
            const ratio = candidate.frequency / item.frequency;
            return Math.abs(ratio - Math.round(ratio)) < 0.025 && ratio >= 1.95 && ratio <= 4.05;
          })) continue;
          if (!selected.some((item) => item.midi === candidate.midi)) selected.push(candidate);
          if (selected.length >= 4) break;
        }
        const midiNotes = selected.map((item) => item.midi).sort((a, b) => a - b);
        for (const midi of midiNotes) notesSeen.add(midi);
        const signature = midiNotes.map(ringMidiName).join(" + ");
        if (signature && signature === previous && segments.length) {
          segments[segments.length - 1].end = Math.min(start + hopSize, maxLength) / sampleRate;
        } else if (signature) {
          segments.push({ start: start / sampleRate, end: Math.min(start + hopSize, maxLength) / sampleRate, notes: signature });
        }
        previous = signature;
      }
      const noteList = Array.from(notesSeen).sort((a, b) => a - b).map(ringMidiName);
      const timeline = segments.slice(0, 12).map((item) => item.start.toFixed(2) + "–" + item.end.toFixed(2) + " s: " + item.notes).join("\n");
      this._ringStudioStatus("Approximate pitches: " + (noteList.join(", ") || "no clear pitched section found") +
        (timeline ? "\n\nTone changes:\n" + timeline : "") +
        "\n\nThis is a spectrum estimate; speaker harmonics can resemble extra notes. Use a clean recording of the physical HomeBase tone for best results.");
    } catch (error) {
      this._ringStudioStatus("Could not decode that audio file: " + (error?.message || "unsupported format"));
    } finally {
      if (context && context.state !== "closed") await context.close().catch(() => {});
    }
  }

  async _callChimeService(domain, service, data) {
    try {
      await this._hass.callService(domain, service, data);
      this._chimeError = "";
      this._updateState();
      return true;
    } catch (error) {
      this._chimeError = "The HomeBase did not accept that setting. Check its connection and try again.";
      this._updateState();
      console.warn("AOSU chime setting failed", error);
      return false;
    }
  }

  _talkButton(event) {
    return event.composedPath().find((item) =>
      item instanceof HTMLElement && item.dataset.action === "talk-hold");
  }

  _onTalkPointerDown(event) {
    const button = this._talkButton(event);
    if (!button || event.button !== undefined && event.button !== 0) return;
    event.preventDefault();
    this._talkButtonElement = button;
    if (event.pointerId !== undefined) {
      try { button.setPointerCapture(event.pointerId); } catch (_) { /* detached button */ }
    }
    void this._beginTalk();
  }

  _onTalkPointerEnd(event) {
    if (!this._talkButton(event) && !this._talkWanted && !this._talkStarting) return;
    event.preventDefault();
    void this._endTalk();
  }

  _onTalkKeyDown(event) {
    if (!this._talkButton(event) || ![" ", "Enter"].includes(event.key) || event.repeat) return;
    event.preventDefault();
    void this._beginTalk();
  }

  _onTalkKeyUp(event) {
    if (!this._talkButton(event) || ![" ", "Enter"].includes(event.key)) return;
    event.preventDefault();
    void this._endTalk();
  }

  async _beginTalk() {
    if (this._talkWanted || this._talkStarting || this._talkStartSent) return;
    const camera = this._hass?.states?.[this._selected];
    const deviceId = camera?.attributes?.device_id;
    if (!deviceId) {
      this._talkError = "Select a configured camera before starting talkback.";
      this._updateTalkUi();
      return;
    }

    this._talkWanted = true;
    this._talkStarting = true;
    this._talkDeviceId = deviceId;
    this._talkError = "";
    this._updateTalkUi();
    const startPromise = this._startTalk(deviceId);
    this._talkStartPromise = startPromise;
    try {
      await startPromise;
    } catch (error) {
      this._talkError = error?.message || "Could not start camera talkback.";
      this._talkWanted = false;
      await this._finishTalk();
    } finally {
      this._talkStarting = false;
      this._talkStartPromise = undefined;
      if (!this._talkWanted) await this._finishTalk();
      this._updateTalkUi();
    }
  }

  async _startTalk(deviceId) {
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      throw new Error("Microphone access requires a secure Home Assistant URL (HTTPS or localhost).");
    }

    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (!AudioContextClass) throw new Error("This browser does not support microphone audio capture.");
    const context = new AudioContextClass();
    this._talkAudioContext = context;
    await context.resume();
    const media = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      video: false,
    });
    this._talkMediaStream = media;
    if (!this._talkWanted) return;

    const source = context.createMediaStreamSource(media);
    const filter = context.createBiquadFilter();
    filter.type = "lowpass";
    filter.frequency.value = 7000;
    const processor = context.createScriptProcessor(2048, 1, 1);
    const muteGain = context.createGain();
    muteGain.gain.value = 0;
    this._talkProcessor = processor;
    this._talkFilter = filter;
    this._talkMuteGain = muteGain;
    processor.onaudioprocess = (audioEvent) => this._onTalkAudio(audioEvent);
    source.connect(filter);
    filter.connect(processor);
    processor.connect(muteGain);
    muteGain.connect(context.destination);

    await this._hass.callService("tuya_ipc_p2p", "start_audio_talk", { device_id: deviceId });
    this._talkStartSent = true;
    if (!this._talkWanted) return;
    this._updateTalkUi();
  }

  _onTalkAudio(event) {
    if (!this._talkWanted || !this._talkStartSent) return;
    const input = event.inputBuffer.getChannelData(0);
    const inputRate = this._talkAudioContext?.sampleRate || 48000;
    const outputCount = Math.max(1, Math.floor(input.length * 16000 / inputRate));
    const bytes = new Uint8Array(outputCount * 2);
    const view = new DataView(bytes.buffer);
    for (let index = 0; index < outputCount; index += 1) {
      const position = index * inputRate / 16000;
      const left = Math.min(Math.floor(position), input.length - 1);
      const right = Math.min(left + 1, input.length - 1);
      const fraction = position - left;
      const sample = input[left] + (input[right] - input[left]) * fraction;
      const pcm = Math.max(-1, Math.min(1, sample));
      view.setInt16(index * 2, pcm < 0 ? pcm * 32768 : pcm * 32767, true);
    }
    const combined = new Uint8Array(this._talkPendingBytes.length + bytes.length);
    combined.set(this._talkPendingBytes);
    combined.set(bytes, this._talkPendingBytes.length);
    this._talkPendingBytes = combined;
    const batchSize = 3200; // 100 ms of 16 kHz, mono, PCM16; ten 320-byte SDK frames.
    while (this._talkPendingBytes.length >= batchSize) {
      this._talkQueue.push(this._talkPendingBytes.slice(0, batchSize));
      this._talkPendingBytes = this._talkPendingBytes.slice(batchSize);
    }
    if (this._talkQueue.length > 10) {
      this._talkQueue.shift();
      this._talkError = "Microphone uplink is falling behind; an old audio chunk was dropped.";
      this._updateTalkUi();
    }
    this._startTalkDrain();
  }

  _startTalkDrain() {
    if (this._talkDrainPromise || !this._talkQueue.length) return;
    this._talkDrainPromise = this._drainTalkQueue().finally(() => {
      this._talkDrainPromise = undefined;
      if (this._talkQueue.length && this._talkStartSent) this._startTalkDrain();
      else if (!this._talkWanted && this._talkStartSent) void this._finishTalk();
    });
  }

  async _drainTalkQueue() {
    while (this._talkQueue.length && this._talkStartSent) {
      const batch = this._talkQueue.shift();
      try {
        await this._hass.callService("tuya_ipc_p2p", "send_audio_talk_data", {
          device_id: this._talkDeviceId,
          pcm: this._bytesToBase64(batch),
        });
      } catch (error) {
        this._talkError = error?.message || "Microphone audio could not be sent.";
        this._talkQueue = [];
        this._talkPendingBytes = new Uint8Array(0);
        this._talkWanted = false;
        this._updateTalkUi();
        break;
      }
    }
  }

  _bytesToBase64(bytes) {
    let binary = "";
    for (let offset = 0; offset < bytes.length; offset += 0x8000) {
      binary += String.fromCharCode(...bytes.subarray(offset, offset + 0x8000));
    }
    return btoa(binary);
  }

  async _endTalk() {
    this._talkWanted = false;
    const pendingStart = this._talkStartPromise;
    if (pendingStart) {
      try { await pendingStart; } catch (_) { /* start handler reports the error */ }
    }
    await this._finishTalk();
  }

  _finishTalk() {
    if (this._talkStopPromise) return this._talkStopPromise;
    this._talkStopPromise = this._asyncFinishTalk().finally(() => {
      this._talkStopPromise = undefined;
      this._updateTalkUi();
    });
    return this._talkStopPromise;
  }

  async _asyncFinishTalk() {
    if (this._talkProcessor) {
      this._talkProcessor.onaudioprocess = null;
      try { this._talkProcessor.disconnect(); } catch (_) { /* already disconnected */ }
      this._talkProcessor = undefined;
    }
    if (this._talkFilter) {
      try { this._talkFilter.disconnect(); } catch (_) { /* already disconnected */ }
      this._talkFilter = undefined;
    }
    if (this._talkMuteGain) {
      try { this._talkMuteGain.disconnect(); } catch (_) { /* already disconnected */ }
      this._talkMuteGain = undefined;
    }
    if (this._talkMediaStream) {
      for (const track of this._talkMediaStream.getTracks()) track.stop();
      this._talkMediaStream = undefined;
    }
    if (this._talkAudioContext) {
      const context = this._talkAudioContext;
      this._talkAudioContext = undefined;
      try { await context.close(); } catch (_) { /* browser already closed it */ }
    }
    const pending = this._talkPendingBytes;
    const sendableBytes = Math.floor(pending.length / 320) * 320;
    if (sendableBytes > 0 && this._talkStartSent) {
      this._talkQueue.push(pending.slice(0, sendableBytes));
    }
    this._talkPendingBytes = new Uint8Array(0);
    this._startTalkDrain();
    while (this._talkDrainPromise) await this._talkDrainPromise;
    if (this._talkStartSent) {
      this._talkStartSent = false;
      try {
        await this._hass.callService("tuya_ipc_p2p", "stop_audio_talk", {
          device_id: this._talkDeviceId,
        });
      } catch (error) {
        this._talkError = error?.message || "Could not stop camera talkback cleanly.";
      }
    }
    this._talkQueue = [];
    this._talkDeviceId = "";
  }

  _updateTalkUi() {
    const active = this._talkStartSent && this._talkWanted;
    this.shadowRoot.querySelectorAll('[data-action="talk-hold"]').forEach((button) => {
      button.classList.toggle("talking", active);
      button.classList.toggle("talk-pending", this._talkStarting);
      button.setAttribute("aria-pressed", String(active));
      const label = button.querySelector(".label");
      if (label) label.textContent = this._talkStarting ? "Starting…" : active ? "Talking…" : button.closest(".talk-page") ? "Hold to talk" : "Talk";
    });
    const note = this.shadowRoot.querySelector(".talk-status");
    const liveNote = this.shadowRoot.querySelector(".talk-live-note");
    const message = this._talkError
      ? "<strong>Talkback:</strong> " + esc(this._talkError)
      : this._talkStarting
        ? "<strong>Starting talkback…</strong><br>Connecting the microphone to the current camera session."
        : active
          ? "<strong>Microphone is live.</strong><br>Release the button to stop speaking."
          : "<strong>Press and hold to speak.</strong><br>Your browser requests microphone access. Audio is sent only while held and uses the existing camera session.";
    if (note) {
      note.innerHTML = message;
    }
    if (liveNote) {
      liveNote.hidden = !(this._talkError || this._talkStarting || active);
      liveNote.innerHTML = message;
    }
  }

  _openMoreInfo(entityId) {
    if (!entityId) return;
    this.dispatchEvent(new CustomEvent("hass-more-info", {
      bubbles: true, composed: true, detail: { entityId },
    }));
  }

  _contactFields() {
    const subject = this.shadowRoot.querySelector(".contact-subject")?.value.trim() || "";
    const message = this.shadowRoot.querySelector(".contact-message")?.value.trim() || "";
    return { subject: subject || "AOSU Camera Suite feedback", message };
  }

  async _openGithubContactDraft() {
    const { subject, message } = this._contactFields();
    const status = this.shadowRoot.querySelector(".contact-status");
    if (!message) {
      if (status) status.textContent = "Write a message first, then open the GitHub contact form.";
      return;
    }
    const url = new URL(GITHUB_ISSUE_URL);
    url.searchParams.set("template", "contact.yml");
    url.searchParams.set("title", subject);
    window.open(url.toString(), "_blank", "noopener,noreferrer");
    const copied = await this._copyContactDraft(message);
    if (status) status.textContent = copied
      ? "GitHub’s contact form opened and your draft is copied. Paste it into the Message field, review it, and submit it there."
      : "GitHub’s contact form opened. Copy your draft from this page into its Message field, then submit it there.";
  }

  async _openForumContactDraft() {
    const { subject, message } = this._contactFields();
    const status = this.shadowRoot.querySelector(".contact-status");
    if (!message) {
      if (status) status.textContent = "Write a message first, then open the community topic.";
      return;
    }
    window.open(COMMUNITY_URL, "_blank", "noopener,noreferrer");
    const copied = await this._copyContactDraft(subject + "\n\n" + message);
    if (status) status.textContent = copied
      ? "The community topic opened and your draft is copied. Paste it into a reply, review it, and submit it there."
      : "The community topic opened. Copy your draft from this page and paste it into a reply to post.";
  }

  async _copyContactDraft(text) {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (error) {
      // Fall back for Home Assistant instances served from a non-secure origin.
    }

    const fallback = document.createElement("textarea");
    fallback.value = text;
    fallback.setAttribute("readonly", "");
    fallback.style.position = "fixed";
    fallback.style.opacity = "0";
    this.shadowRoot.appendChild(fallback);
    fallback.select();
    let copied = false;
    try {
      copied = document.execCommand("copy");
    } finally {
      fallback.remove();
    }
    return copied;
  }

  _updateState() {
    if (!this._hass || !this.shadowRoot.querySelector(".app")) return;
    for (const [entityId, option] of this._pendingChimeSelections) {
      if (this._hass.states[entityId]?.state === option) this._pendingChimeSelections.delete(entityId);
    }
    const cameras = this._cameras();
    const camera = this._hass.states[this._selected] || cameras[0];
    const hasCamera = Boolean(camera);
    if (camera && camera.entity_id !== this._selected) this._selected = camera.entity_id;
    const deviceId = camera?.attributes?.device_id || "";
    const online = hasCamera && camera.state !== "unavailable" && camera.state !== "unknown";
    const streaming = Boolean(camera?.attributes?.is_streaming);
    const status = this.shadowRoot.querySelector(".status-text");
    const dot = this.shadowRoot.querySelector(".status .dot");
    if (status) status.textContent = hasCamera ? online ? "Online" : "Offline" : "No camera";
    if (dot) dot.classList.toggle("on", online);
    const headerName = this.shadowRoot.querySelector(".header-name");
    const picker = this.shadowRoot.querySelector(".device-picker");
    if (headerName) {
      headerName.hidden = this._tab !== "devices";
      headerName.textContent = this._tab === "devices" ? "AOSU Camera" : "";
    }
    if (picker) {
      picker.hidden = this._tab === "devices";
      if (picker.options.length !== cameras.length) {
        picker.innerHTML = cameras.map((item) =>
          '<option value="' + esc(item.entity_id) + '">' +
          esc(item.attributes.friendly_name || item.entity_id) + "</option>").join("");
      }
      picker.value = this._selected;
    }
    const back = this.shadowRoot.querySelector(".back");
    if (back) back.hidden = this._tab === "devices";
    const cards = this.shadowRoot.querySelector(".device-grid");
    if (cards) {
      const signature = cameras.map((item) => [item.entity_id,
        item.attributes.friendly_name].join("|")).join(";") + "|" + this._selected;
      if (signature !== this._deviceCardSignature) {
        this._deviceCardSignature = signature;
        this._devicePreviewGeneration += 1;
        this._devicePreviewActiveSlot = -1;
        this._devicePreviewLoading = false;
        cards.innerHTML = cameras.map((item) => {
          const itemOnline = item.state !== "unavailable" && item.state !== "unknown";
          return '<article class="device-card"><button class="card-image" data-action="open-camera" data-entity="' +
            esc(item.entity_id) + '" aria-label="Open Live View for ' + esc(item.attributes.friendly_name || item.entity_id) + '">' +
            '<span class="card-image-stack"><img class="card-preview" alt="" aria-hidden="true"><img class="card-preview" alt="" aria-hidden="true">' +
            '<span class="card-placeholder" aria-hidden="true"><ha-icon icon="mdi:doorbell-video"></ha-icon></span></span>' +
            '<span class="card-state">' + (itemOnline ? "Online" : "Offline") + '</span></button><div class="card-details">' +
            '<div class="card-copy"><div class="card-title">' + esc(item.attributes.friendly_name || item.entity_id) +
            '</div><div class="card-subtitle">' + (itemOnline ? "Tap the image to open live view" : "Camera unavailable") +
            '</div></div><span class="card-arrow" aria-hidden="true">›</span></div><div class="card-actions"><button class="primary" data-action="device-select" data-entity="' +
            esc(item.entity_id) + '">Camera details</button></div></article>';
        }).join("");
      }
      cards.querySelectorAll(".device-card").forEach((card) => {
        const entityId = card.querySelector(".card-image")?.dataset.entity;
        const item = cameras.find((candidate) => candidate.entity_id === entityId);
        if (!item) return;
        const itemOnline = item.state !== "unavailable" && item.state !== "unknown";
        const stateLabel = card.querySelector(".card-state");
        const subtitle = card.querySelector(".card-subtitle");
        if (stateLabel) stateLabel.textContent = itemOnline ? "Online" : "Offline";
        if (subtitle) subtitle.textContent = itemOnline ? "Tap the image to open live view" : "Camera unavailable";
      });
    }
    const noCameras = this.shadowRoot.querySelector(".no-cameras");
    if (noCameras) noCameras.hidden = cameras.length > 0;
    const faceFeature = this.shadowRoot.querySelector(".face-feature");
    if (faceFeature) faceFeature.hidden = !hasCamera;

    if (this._tab === "devices" && camera) {
      if (!this._devicePreviewTimer) {
        this._refreshDevicePreview(camera);
        this._devicePreviewTimer = setInterval(() => {
          const current = this._hass?.states?.[this._selected];
          if (this._tab === "devices" && current) this._refreshDevicePreview(current);
        }, 4000);
      }
    } else if (this._devicePreviewTimer) {
      clearInterval(this._devicePreviewTimer);
      this._devicePreviewTimer = undefined;
    }

    if (this._tab === "live" && camera) {
      if (!this._previewTimer) this._mountCamera(camera.entity_id);
      this._updatePreview(camera);
    } else if (this._previewTimer) {
      clearInterval(this._previewTimer);
      this._previewTimer = undefined;
    }

    const deviceStates = hasCamera ? Object.values(this._hass.states).filter((state) =>
      state.attributes.device_id === deviceId) : [];
    const motion = deviceStates.find((s) => s.entity_id.startsWith("binary_sensor.") &&
      /motion/i.test(s.attributes.friendly_name || s.entity_id));
    const audio = deviceStates.find((s) => s.entity_id.startsWith("sensor.") &&
      /audio.*records/i.test(s.attributes.friendly_name || s.entity_id));
    const events = this.shadowRoot.querySelector(".event-rows");
    const recorded = this._events.length
      ? this._events.map((item) =>
        '<div class="row"><div class="row-icon">◉</div><div class="copy"><div class="row-title">' +
        esc(item.label) + '</div><div class="detail">' + esc(item.detail) + '</div></div><div class="value">' +
        new Date(item.at).toLocaleTimeString() + "</div></div>").join("")
      : '<div class="row"><div class="row-icon">◉</div><div class="copy"><div class="row-title">' +
        (motion?.state === "on" ? "Motion detected" : "No recent activity") +
        '</div><div class="detail">' +
        (motion?.attributes.aosu_cloud_events_available
        ? "AOSU cloud event checks are active; button presses appear as ring events when the event record identifies them"
          : motion?.attributes.live_frame_detection
            ? "Live frame-change detection · updated " + esc(new Date(motion.last_changed).toLocaleTimeString())
            : "Standby alerts require AOSU linked login and event access") +
        "</div></div></div>";
    if (events) events.innerHTML = recorded;

    const motionNote = this.shadowRoot.querySelector(".motion-note");
    if (motionNote) motionNote.innerHTML =
        "<strong>Motion:</strong> " +
      (motion?.state === "on"
        ? motion.attributes.last_aosu_event_at
          ? "AOSU reported camera activity. "
          : "Activity detected in live video. "
        : "No recent activity reported. ") +
      (motion?.attributes.aosu_cloud_events_available
        ? "Standby event polling is active; cloud indexing can add delay. Ring events remain separate."
        : "Without AOSU event access, frame-change detection runs only while live video is open.");
    const faceNote = this.shadowRoot.querySelector(".face-note");
    if (faceNote) faceNote.innerHTML =
      "<strong>Face recognition:</strong> Open the Facial recognition page to review Frigate face snapshots and identify people.";
    const audioNote = this.shadowRoot.querySelector(".audio-note");
    if (audioNote) audioNote.innerHTML = audio
      ? "<strong>Live audio:</strong> " + esc(audio.state) + " conversation-2 records received in this session."
      : "<strong>Live audio:</strong> Audio uses the existing camera stream when the camera provides it.";

    const settings = this.shadowRoot.querySelector(".settings-rows");
    if (settings && !settings.dataset.ready) {
      const menus = [
        ["alarm", "shield-alert-outline", "Auto alarm", "Alarm controls and event notifications"],
        ["detection", "motion-sensor", "Detection", "Motion activity and detection status"],
        ["audio_video", "video-outline", "Audio & video", "Live sound, talkback, and stream status"],
        ["ring", "doorbell-video", "Doorbell alerts & chime", "Ring events, chime tones, and volume"],
        ["notifications", "bell-outline", "Notifications", "Home Assistant alert and automation setup"],
        ["battery", "battery-medium", "Battery management", "Battery state reported by the camera"],
        ["storage", "sd", "Storage & recording", "Recording and storage entities"],
        ["image", "flip-horizontal", "Image flip", "Camera orientation controls"],
        ["time", "clock-outline", "Time system", "Camera time and time-zone information"],
        ["schedule", "calendar-clock", "Schedules", "Scheduled on/off and sleep controls"],
        ["privacy", "eye-off-outline", "Privacy", "Privacy mode and area controls"],
        ["firmware", "update", "Firmware", "Current firmware information"],
        ["device", "information-outline", "Device information", "Model, firmware, and Home Assistant device"],
        ["thirdparty", "home-outline", "Third-party services", "Home Assistant integration and device options"],
        ["facial_recognition", "face-recognition", "Facial recognition", "Review face snapshots and identify people"],
      ];
      settings.innerHTML = menus.map(([page, icon, title, detail]) =>
        '<button class="row" data-action="settings-menu" data-page="' + page + '"><span class="row-icon"><ha-icon icon="mdi:' + icon + '"></ha-icon>' +
        '</span><span class="copy"><span class="row-title">' + title + '</span><span class="detail">' + detail +
        '</span></span><span class="row-chevron" aria-hidden="true">›</span></button>').join("");
      settings.dataset.ready = "true";
    }

    const settingsDetail = this.shadowRoot.querySelector(".settings-detail");
    const settingsHome = this.shadowRoot.querySelector(".settings-home");
    if (settingsDetail && settingsHome) {
      const activePage = this._settingsPage;
      settingsHome.hidden = Boolean(activePage);
      settingsDetail.hidden = !activePage;
      const titles = {
        alarm: "Auto alarm", detection: "Detection", audio_video: "Audio & video",
        ring: "Doorbell alerts & chime", notifications: "Notifications", battery: "Battery management", storage: "Storage & recording",
        image: "Image flip", time: "Time system", schedule: "Schedules", privacy: "Privacy",
        facial_recognition: "Facial recognition",
        firmware: "Firmware", device: "Device information", thirdparty: "Third-party services",
      };
      const title = this.shadowRoot.querySelector(".settings-detail-title");
      const rows = this.shadowRoot.querySelector(".settings-detail-rows");
      const note = this.shadowRoot.querySelector(".settings-detail-note");
      if (title) title.textContent = titles[activePage] || "Device settings";
      const entityRow = (icon, name, detail, value) =>
        '<div class="row"><span class="row-icon"><ha-icon icon="mdi:' + icon + '"></ha-icon></span><span class="copy"><span class="row-title">' +
        esc(name) + '</span><span class="detail">' + esc(detail) + '</span></span><span class="value">' +
        esc(value) + '</span></div>';
      let body = "";
      let explanation = "This page reports data exposed by the Home Assistant integration. It does not send unsupported camera-setting commands.";
      if (activePage === "detection") {
        body = motion ? entityRow("motion-sensor", motion.attributes.friendly_name || "Motion", "Current Home Assistant entity", motion.state)
          : entityRow("motion-sensor", "Motion detection", "No motion entity is exposed for this camera", "Unavailable");
        explanation = motion?.attributes.aosu_cloud_events_available
          ? "AOSU account event metadata can report activity while video is idle. Cloud delay and account access vary; detection zones are not changed here."
          : "Live-frame image-change detection works while video is open. AOSU-linked event access is needed for standby activity alerts.";
      } else if (activePage === "audio_video") {
        body = entityRow("video-outline", "Camera connection", "Current live session", streaming ? "Streaming" : online ? "Ready" : "Offline") +
          (audio ? entityRow("music-note", audio.attributes.friendly_name || "Audio records", "Conversation-2 records received", audio.state) :
            entityRow("music-note", "Live audio", "Uses the existing camera session when available", "Not reported"));
        explanation = "Open Live View to start the existing camera session. Hold Talk on the Live View page for supported browser talkback.";
      } else if (activePage === "notifications") {
        body = entityRow("bell-outline", "Home Assistant alerts", "Use automations with the camera's available entities", "Available");
        explanation = "Use the Motion sensor for a held state or the Activity event entity for every newly indexed camera event. Home Assistant automations can send notifications.";
      } else if (activePage === "ring") {
        const chimeEntities = Object.values(this._hass?.states || {}).filter((state) =>
          deviceId && state.attributes.chime_control &&
          (state.attributes.device_id === deviceId ||
            (Array.isArray(state.attributes.linked_camera_ids) && state.attributes.linked_camera_ids.includes(deviceId))));
        const pairings = chimeEntities.filter((state) => state.entity_id.startsWith("switch.") && Number(state.attributes.tuya_dp) === 155);
        const homeBaseTones = chimeEntities.filter((state) => state.entity_id.startsWith("select.") && (Number(state.attributes.tuya_dp) === 124 || (Number(state.attributes.tuya_dp) === 234 && state.attributes.chime_target === "homebase")));
        const tones = chimeEntities.filter((state) => state.entity_id.startsWith("select.") && Number(state.attributes.tuya_dp) === 156);
        const deviceRings = chimeEntities.filter((state) => state.entity_id.startsWith("select.") && Number(state.attributes.tuya_dp) === 234 && state.attributes.chime_target === "device");
        const homeBaseVolumes = chimeEntities.filter((state) => state.entity_id.startsWith("number.") && [123, 232].includes(Number(state.attributes.tuya_dp)));
        const deviceVolumes = chimeEntities.filter((state) => state.entity_id.startsWith("number.") && Number(state.attributes.tuya_dp) === 157);
        const bells = chimeEntities.filter((state) => state.entity_id.startsWith("select.") && Number(state.attributes.tuya_dp) === 165);
        const activity = this._deviceEntities("event", camera?.attributes?.device_id)
          .find((state) => Array.isArray(state.attributes.recent_events));
        const ringEvents = (activity?.attributes.recent_events || []).filter((item) =>
          Array.isArray(item.event_types) && item.event_types.some((type) => /doorbell|ring|bell_press|button_press/i.test(String(type))));
        const heading = '<div class="notice"><strong>Ring activity:</strong> ' +
          (ringEvents.length ? esc(ringEvents[0].event_time || "Received") : "No press reported yet") +
          '. The Activity event entity exposes a <code>ring</code> type for automations to send a notification or play audio on a media player.</div>' +
          (this._chimeError ? '<div class="notice"><strong>Chime setting:</strong> ' + esc(this._chimeError) + '</div>' : "");
        const eventRow = activity
          ? entityRow("bell-alert", "Home Assistant ring alert", activity.entity_id, activity.attributes.last_event_type || "Waiting for a ring")
          : entityRow("bell-alert", "Home Assistant ring alert", "Add the camera serial in integration options if the AOSU identity handoff did not include it", "Not set up");
        const pairingRows = pairings.length
          ? pairings.map((pairing) => '<div class="row"><span class="row-icon"><ha-icon icon="mdi:access-point"></ha-icon></span><span class="copy"><span class="row-title">' +
            esc(pairing.attributes.friendly_name || "Indoor chime pairing") + '</span><span class="detail">' +
            esc(pairing.state === "on" ? "Paired" : "Not paired") + '</span></span><button class="face-save" data-action="chime-toggle" data-entity="' +
            esc(pairing.entity_id) + '" data-enabled="' + String(pairing.state === "on") + '">' + (pairing.state === "on" ? "Unpair" : "Pair") + '</button></div>').join("")
          : '<div class="notice"><strong>Indoor chime pairing:</strong> No pairing control reported for this doorbell. Use AOSU device setup to pair or repair the HomeBase.</div>';
        const selectRow = (entity, label) => {
          if (!entity) return "";
          const selectedOption = this._pendingChimeSelections.get(entity.entity_id) ?? entity.state;
          const currentOption = String(entity.state);
          const pending = String(selectedOption) !== currentOption;
          return '<div class="chime-select-control"><label class="row"><span class="row-icon"><ha-icon icon="mdi:music-note"></ha-icon></span><span class="copy"><span class="row-title">' +
            esc(label) + '</span><span class="detail">' + esc(entity.attributes.friendly_name || entity.entity_id) + ' · DP ' + esc(entity.attributes.tuya_dp) +
            '</span></span><select class="face-person-select" data-chime-select="' + esc(entity.entity_id) + '" data-current="' + esc(currentOption) + '">' +
            (entity.attributes.options || []).map((option) => '<option value="' + esc(option) + '"' + (String(option) === String(selectedOption) ? " selected" : "") + '>' + esc(option) + '</option>').join("") +
            '</select></label><button class="ring-studio-button secondary chime-apply" data-action="chime-apply"' +
            (pending ? "" : " disabled") + '>Apply</button></div>';
        };
        const homeBaseVolumeRows = homeBaseVolumes.length ? homeBaseVolumes.map((volume) =>
          '<label class="row"><span class="row-icon"><ha-icon icon="mdi:volume-high"></ha-icon></span><span class="copy"><span class="row-title">HomeBase volume</span><span class="detail">' +
            esc(volume.attributes.friendly_name || volume.entity_id) + ' · DP ' + esc(volume.attributes.tuya_dp) + '</span></span><input type="range" min="' + esc(volume.attributes.min || 0) + '" max="' +
            esc(volume.attributes.max || 100) + '" step="' + esc(volume.attributes.step || 1) + '" value="' + esc(volume.state) + '" data-chime-volume="' + esc(volume.entity_id) + '"></label>'
          ).join("") : entityRow("volume-high", "HomeBase volume", "No HomeBase volume value reported yet (V8P DP 232 or H2L DP 123)", "Waiting");
        const deviceVolumeRows = deviceVolumes.map((volume) =>
          '<label class="row"><span class="row-icon"><ha-icon icon="mdi:volume-high"></ha-icon></span><span class="copy"><span class="row-title">Device chime volume</span><span class="detail">' +
            esc(volume.attributes.friendly_name || volume.entity_id) + ' · DP 157</span></span><input type="range" min="' + esc(volume.attributes.min || 0) + '" max="' +
            esc(volume.attributes.max || 100) + '" step="' + esc(volume.attributes.step || 1) + '" value="' + esc(volume.state) + '" data-chime-volume="' + esc(volume.entity_id) + '"></label>'
        ).join("");
        const volumeRows = homeBaseVolumeRows + deviceVolumeRows;
        const homeBaseToneRows = homeBaseTones.length
          ? homeBaseTones.map((entity) => selectRow(entity, "HomeBase ringtone")).join("")
          : entityRow("music-note", "HomeBase ringtone", "No HomeBase ringtone list reported yet (V8P DP 234 or H2L DP 124)", "Waiting");
        const deviceRingRows = deviceRings.length
          ? deviceRings.map((entity) => selectRow(entity, "Doorbell ringtone")).join("")
          : tones.length
            ? ""
            : entityRow("bell-ring", "Doorbell ringtone", "No doorbell ringtone list reported yet (V8P DP 234 or Tuya DP 156)", "Waiting");
        const selectRows = homeBaseToneRows
          + deviceRingRows
          + tones.map((entity) => selectRow(entity, "Doorbell ringtone")).join("")
          + bells.map((entity) => selectRow(entity, "Chime selection")).join("");
        const keyOptions = RING_PITCH_CLASSES.map((key) => '<option value="' + key + '">' + key + '</option>').join("");
        const ringPresetOptions = '<option value="custom">Custom notes</option>' + Object.entries(RING_PRESETS)
          .map(([presetId, preset]) => '<option value="' + presetId + '">' + preset.label + '</option>').join("");
        const ringStudio = '<section class="ring-studio"><h3>Ring Studio</h3>' +
          '<p>Choose an original seasonal or everyday chime, preview it, and download a WAV for Home Assistant media playback. These files do not change the ringtone stored in the HomeBase.</p>' +
          '<label>Original chime preset<select data-ring-preset>' + ringPresetOptions + '</select></label>' +
          '<label>Analyze a recorded chime<input type="file" accept="audio/*,.wav,.mp3,.ogg,.m4a" data-ring-recording></label>' +
          '<div class="ring-studio-status" aria-live="polite">Choose a recording of the physical HomeBase tone to inspect its strongest pitches.</div>' +
          '<div class="ring-studio-grid"><label>Musical key<select data-ring-key>' + keyOptions + '</select></label>' +
          '<label>Scale<select data-ring-scale><option value="major">Major</option><option value="minor">Minor</option><option value="major_pentatonic">Major pentatonic</option><option value="minor_pentatonic">Minor pentatonic</option></select></label>' +
          '<label>Tone shape<select data-ring-wave><option value="sine">Soft sine</option><option value="triangle">Bell-like triangle</option><option value="square">Bright square</option></select></label></div>' +
          '<label>Notes or chords<textarea data-ring-sequence spellcheck="false">C5:180, E5:180, G5:320, C6:420, G5:180, E5:180, C5:500</textarea></label>' +
          '<p>Use commas between notes. Add chords with + and duration in milliseconds, such as <code>C4+E4+G4:500, Bb4:250</code>.</p>' +
          '<div class="ring-studio-buttons"><button class="ring-studio-button secondary" data-action="ring-compose">Make key phrase</button>' +
          '<button class="ring-studio-button secondary" data-action="ring-preview">Preview</button><button class="ring-studio-button" data-action="ring-download">Download WAV</button></div>' +
          '<p>Generated WAVs play through a Home Assistant media player when used in a ring automation. This tool does not upload custom audio to the HomeBase firmware.</p></section>';
        body = heading + eventRow + pairingRows + selectRows + volumeRows + ringStudio;
        explanation = "The APK maps V8P HomeBase volume to DP 232 and its shared ring list to DP 234 (station s/su, doorbell b/bu). H2L uses DPs 123/124. V8P does not advertise pairing DP 155, so pairing stays in the AOSU device setup. DP 157 controls the doorbell speaker volume. Ring Studio makes local WAV files for Home Assistant playback; it does not upload custom tones to HomeBase firmware.";
      } else if (activePage === "battery") {
        const battery = deviceStates.find((state) => /battery/i.test(state.attributes.friendly_name || state.entity_id));
        body = battery ? entityRow("battery-medium", battery.attributes.friendly_name || "Battery", "Reported by the camera", battery.state + (battery.attributes.unit_of_measurement || ""))
          : entityRow("battery-medium", "Battery status", "No battery entity is exposed for this camera", "Unavailable");
        explanation = "Live View remains on-demand. This menu does not change camera sleep or wake behavior.";
      } else if (activePage === "storage") {
        const storage = deviceStates.filter((state) => /sd|storage|record/i.test(state.attributes.friendly_name || state.entity_id));
        body = storage.length ? storage.map((state) => entityRow("sd", state.attributes.friendly_name || state.entity_id, state.entity_id, state.state)).join("")
          : entityRow("sd", "Storage & recording", "No storage or recording entities are exposed", "Unavailable");
        explanation = "Playback and recording controls are not implemented by the current Home Assistant bridge.";
      } else if (activePage === "image") {
        body = entityRow("flip-horizontal", "Image orientation", "Camera-side flip controls are not exposed", "Unavailable");
        explanation = "The camera's own image overlay and timestamp remain part of the original video.";
      } else if (activePage === "time") {
        body = entityRow("clock-outline", "Device time", "The bridge does not read the camera clock", "Unavailable");
        explanation = "Time-zone and clock settings remain managed by the camera app; no write command is exposed here.";
      } else if (activePage === "schedule") {
        body = entityRow("calendar-clock", "Scheduled on/off", "No schedule entity or command is exposed", "Unavailable") +
          entityRow("calendar-clock", "Scheduled sleep", "No sleep schedule entity or command is exposed", "Unavailable");
        explanation = "The integration does not change camera sleep schedules, so the battery-saving wake behavior stays unchanged.";
      } else if (activePage === "privacy") {
        body = entityRow("eye-off-outline", "Privacy mode", "No privacy-mode control is exposed", "Unavailable");
        explanation = "Privacy areas and camera privacy controls are not available through the current client.";
      } else if (activePage === "firmware") {
        body = entityRow("update", "Firmware version", "Reported by the Home Assistant device", camera?.attributes?.sw_version || camera?.attributes?.firmware_version || "Not reported");
        explanation = "Firmware updates are not initiated from this panel.";
      } else if (activePage === "alarm") {
        body = entityRow("shield-alert-outline", "Alarm events", "Use the available Home Assistant motion entity", motion?.state || "Unavailable");
        explanation = "Alarm mode and schedules are not exposed by the current integration. Home Assistant automations can use the available motion entity.";
      } else if (activePage === "device") {
        const attrs = camera?.attributes || {};
        body = entityRow("home-outline", "Name", "Home Assistant camera entity", attrs.friendly_name || camera?.entity_id || "Unavailable") +
          entityRow("devices", "Model", "Reported device model", attrs.model || "Not reported") +
          entityRow("information-outline", "Firmware", "Reported firmware version", attrs.sw_version || attrs.firmware_version || "Not reported") +
          entityRow("check-circle-outline", "Availability", "Home Assistant entity state", camera?.state || "Unavailable");
        explanation = "For device registration and integration options, use Home Assistant's device and integration pages.";
      } else if (activePage === "thirdparty") {
        body = entityRow("home-outline", "Home Assistant", "The camera is provided by the existing Tuya IPC P2P integration", "Connected");
        explanation = "This menu keeps the existing integration as the source of the camera and stream.";
      } else if (activePage === "facial_recognition") {
        body = '<div class="face-gallery"><p class="face-gallery-intro">Recent face snapshots from Frigate. Select a person or add a name to teach Frigate who they are.</p>' +
          '<div class="face-gallery-status">Loading face snapshots…</div><div class="face-gallery-grid"></div></div>';
        explanation = "Frigate detects and recognizes faces from the existing go2rtc stream. Identifying a snapshot adds that face crop to Frigate’s local training set; it does not start another AOSU camera session.";
      }
      const focusedChimeSelect = this._chimeFocusedSelect?.isConnected &&
        rows?.contains(this._chimeFocusedSelect);
      if (rows && !focusedChimeSelect && rows.dataset.renderedBody !== body) {
        rows.innerHTML = body;
        rows.dataset.renderedBody = body;
      }
      if (note) note.innerHTML = '<strong>About this menu:</strong> ' + esc(explanation) +
        (["ring", "device", "audio_video", "thirdparty"].includes(activePage) ? ' <a href="/config/integrations" target="_top">Open integration settings</a>.' : "") +
        (activePage === "ring" ? ' <a href="https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fmikeybatoz%2Fha-aosu-camera%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fha-aosu-camera%2Fdoorbell_ring_alert_and_sound.yaml" target="_top">Set up ring alert and sound</a> · <a href="/config/automation/dashboard" target="_top">Open automations</a>.' : "");
      this._syncFaceGallery(deviceId, activePage === "facial_recognition");
    }

    this.shadowRoot.querySelector(".devices-page").hidden = this._tab !== "devices";
    this.shadowRoot.querySelector(".live-page").hidden = this._tab !== "live";
    this.shadowRoot.querySelector(".events-page").hidden = this._tab !== "events";
    this.shadowRoot.querySelector(".settings-page").hidden = this._tab !== "settings";
    this.shadowRoot.querySelector(".contact-page").hidden = this._tab !== "contact";
    this.shadowRoot.querySelector(".about-page").hidden = this._tab !== "about";
    this.shadowRoot.querySelector(".privacy-page").hidden = this._tab !== "privacy";
    const drawerCameraCount = this.shadowRoot.querySelector(".drawer-camera-count");
    if (drawerCameraCount) {
      drawerCameraCount.textContent = cameras.length + (cameras.length === 1 ? " camera" : " cameras");
    }
    this.shadowRoot.querySelectorAll(".nav button").forEach((button) =>
      button.classList.toggle("active", button.dataset.tab === this._tab));
    const drawer = this.shadowRoot.querySelector(".drawer");
    const scrim = this.shadowRoot.querySelector(".drawer-scrim");
    const menuButton = this.shadowRoot.querySelector('[data-action="menu"]');
    if (drawer) drawer.hidden = !this._menuOpen;
    if (scrim) scrim.hidden = !this._menuOpen;
    if (menuButton) menuButton.setAttribute("aria-expanded", String(this._menuOpen));
    this.shadowRoot.querySelectorAll(".drawer-item[data-tab]").forEach((button) =>
      button.classList.toggle("active", button.dataset.tab === this._tab));
    this._updateTalkUi();
  }

  _syncFaceGallery(deviceId, visible) {
    if (!visible || !deviceId) {
      clearInterval(this._faceGalleryTimer);
      this._faceGalleryTimer = undefined;
      this._faceGalleryDeviceId = "";
      return;
    }
    if (this._faceGalleryDeviceId !== deviceId) {
      this._faceGalleryDeviceId = deviceId;
      this._faceGalleryData = undefined;
      this._faceGalleryMessage = "";
      void this._loadFaceGallery(deviceId);
    }
    if (!this._faceGalleryTimer) {
      this._faceGalleryTimer = setInterval(() => {
        if (this._tab === "settings" && this._settingsPage === "facial_recognition") {
          void this._loadFaceGallery(this._faceGalleryDeviceId);
        }
      }, 15000);
    }
    this._renderFaceGallery();
  }

  async _loadFaceGallery(deviceId) {
    if (!deviceId || this._faceGalleryLoading || !this._hass) return;
    this._faceGalleryLoading = true;
    try {
      this._faceGalleryData = await this._hass.callApi(
        "GET", "/api/tuya_ipc_p2p/faces/" + encodeURIComponent(deviceId));
      this._faceGalleryMessage = "";
    } catch (error) {
      this._faceGalleryMessage = "Face gallery is unavailable. Check Frigate and its camera mapping in integration options.";
      this._faceGalleryData = undefined;
    } finally {
      this._faceGalleryLoading = false;
      if (this._faceGalleryDeviceId === deviceId) this._renderFaceGallery();
    }
  }

  _renderFaceGallery() {
    const grid = this.shadowRoot.querySelector(".face-gallery-grid");
    const status = this.shadowRoot.querySelector(".face-gallery-status");
    if (!grid || !status) return;
    const data = this._faceGalleryData;
    if (this._faceGalleryMessage) {
      status.textContent = this._faceGalleryMessage;
      grid.innerHTML = "";
      return;
    }
    if (!data?.configured) {
      status.textContent = "Connect this camera to Frigate in the integration options, enable face recognition there, and select its Frigate camera name.";
      grid.innerHTML = "";
      return;
    }
    const faces = Array.isArray(data.faces) ? data.faces : [];
    const people = Array.isArray(data.people) ? data.people : [];
    if (!faces.length) {
      status.textContent = data.error || "No face snapshots yet. Frigate will list a face here after it detects a person and processes a face.";
      grid.innerHTML = "";
      return;
    }
    const hasFaceImages = faces.some((face) => typeof face.image === "string" && face.image);
    status.textContent = data.error || (hasFaceImages
      ? (faces.length + " recent face snapshot" + (faces.length === 1 ? "" : "s"))
      : "Face detections arrived, but Frigate has no event images to show. Enable and retain snapshots in Frigate.");
    grid.innerHTML = faces.map((face) => {
      const eventId = esc(face.event_id);
      const faceName = typeof face.name === "string" ? face.name.trim() : "";
      const knownName = faceName && !["unknown", "null"].includes(faceName.toLowerCase());
      const name = knownName ? faceName : "Unknown face";
      const score = knownName && typeof face.score === "number"
        ? Math.round(face.score * 100) + "% match"
        : "Needs identification";
      const at = typeof face.timestamp === "number" ? new Date(face.timestamp * 1000).toLocaleString() : "Recent";
      const image = typeof face.image === "string" && face.image
        ? '<img class="face-avatar" loading="lazy" alt="Face snapshot" src="' + esc(face.image) + '">'
        : '<span class="face-avatar-placeholder"><ha-icon icon="mdi:account-question-outline"></ha-icon></span>';
      const options = ['<option value="__new__">Add a person…</option>'].concat(people.map((person) =>
        '<option value="' + esc(person) + '"' + (person === name ? " selected" : "") + '>' + esc(person) + "</option>"));
      return '<article class="face-card">' + image + '<div class="face-card-copy"><div class="face-card-name">' + esc(name) +
        '</div><div class="face-card-detail">' + esc(score) + ' · ' + esc(at) + '</div><div class="face-card-controls">' +
        '<select class="face-person-select" aria-label="Identify this person" data-event-id="' + eventId + '">' + options.join("") +
        '</select><button class="face-save" data-action="face-identify" data-event-id="' + eventId + '">Save</button></div></div></article>';
    }).join("");
  }

  async _identifyFace(eventId, button) {
    const card = button.closest(".face-card");
    const select = card?.querySelector(".face-person-select");
    if (!eventId || !select || !this._faceGalleryDeviceId) return;
    let name = select.value;
    if (name === "__new__") {
      name = window.prompt("Who is this person?", "");
      if (!name?.trim()) return;
      name = name.trim();
    }
    button.disabled = true;
    button.textContent = "Saving…";
    try {
      await this._hass.callApi(
        "POST",
        "/api/tuya_ipc_p2p/faces/" + encodeURIComponent(this._faceGalleryDeviceId),
        { event_id: eventId, name });
      this._faceGalleryMessage = "Face saved as " + name + ". Refreshing the gallery…";
      this._faceGalleryData = undefined;
      await this._loadFaceGallery(this._faceGalleryDeviceId);
    } catch (error) {
      this._faceGalleryMessage = "Frigate could not save this face. Check that face recognition is enabled and the Frigate account has admin access.";
      this._renderFaceGallery();
    } finally {
      if (button.isConnected) {
        button.disabled = false;
        button.textContent = "Save";
      }
    }
  }
}

if (!customElements.get("tuya-ipc-p2p-aosu-panel-v223")) {
  customElements.define("tuya-ipc-p2p-aosu-panel-v223", TuyaIpcP2pAosuPanel);
}
