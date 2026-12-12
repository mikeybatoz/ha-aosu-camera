/* AOSU-inspired Home Assistant panel, backed by the integration's one camera entity. */
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

class TuyaIpcP2pAosuPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = undefined;
    this._selected = "";
    this._tab = "live";
    this._signature = "";
    this._generation = 0;
    this._motionStates = new Map();
    this._events = [];
    this._previewTimer = undefined;
    this._previewImageUrl = undefined;
    this._previewLoadGeneration = 0;
    this._previewActiveSlot = -1;
    this._previewLoading = false;
    this.shadowRoot.addEventListener("click", (event) => this._onClick(event));
  }

  set hass(hass) {
    this._hass = hass;
    this._update();
  }

  connectedCallback() { this._update(); }

  disconnectedCallback() {
    this._generation += 1;
    this._previewLoadGeneration += 1;
    this._previewLoading = false;
    clearInterval(this._previewTimer);
    this._previewTimer = undefined;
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
    for (const state of this._deviceEntities("binary_sensor", camera.attributes.device_id)) {
      if (!/motion/i.test(state.attributes.friendly_name || state.entity_id)) continue;
      const previous = this._motionStates.get(state.entity_id);
      this._motionStates.set(state.entity_id, state.state);
      if (previous === "off" && state.state === "on") {
        this._events.unshift({ at: Date.now(), label: "Motion detected" });
        this._events = this._events.slice(0, 20);
      }
    }
  }

  _render() {
    this._card = undefined;
    this.shadowRoot.innerHTML = `
      <style>
        :host { display:block; min-height:100%; color:#f4f7fa; background:#263746;
          font-family:var(--primary-font-family,Roboto,sans-serif); }
        * { box-sizing:border-box; }
        .app { min-height:100vh; display:flex; flex-direction:column; background:#263746; }
        .topbar { min-height:76px; display:flex; align-items:center; gap:16px;
          padding:12px clamp(12px,4vw,48px); }
        button,select { color:inherit; font:inherit; }
        button { cursor:pointer; }
        .icon { width:46px;height:46px;border:0;border-radius:50%;background:transparent;font-size:28px; }
        .icon:hover { background:#ffffff18; }
        .device { flex:1;max-width:480px;min-width:0;border:0;background:transparent;
          font-size:clamp(19px,2.7vw,27px);font-weight:500;outline:0; }
        .device option { color:#18232d; }
        .status { display:flex;align-items:center;gap:8px;color:#c5d6e2;font-size:13px;white-space:nowrap; }
        .dot { width:9px;height:9px;border-radius:50%;background:#75818a; }
        .dot.on { background:#55d5a0;box-shadow:0 0 9px #55d5a088; }
        main { width:min(1280px,100%);margin:auto;padding:0 clamp(10px,3vw,36px) 24px;flex:1; }
        .heading { display:flex;align-items:center;gap:12px;padding:2px 4px 15px; }
        h1 { margin:0;font-size:21px;font-weight:500; }
        .live-label { margin-left:auto;display:flex;align-items:center;gap:7px;color:#d2e0e8;font-size:12px;letter-spacing:.08em; }
        .live-dot { width:8px;height:8px;border-radius:50%;background:#7f8990; }
        .live-dot.on { background:#54d6a1;box-shadow:0 0 9px #54d6a188; }
        .viewer { width:100%;aspect-ratio:16/9;min-height:210px;overflow:hidden;display:grid;
          place-items:center;background:#101820;border-radius:13px;box-shadow:0 10px 28px #111c2580; }
        .mount,.preview-button { width:100%;height:100%;display:block; }
        .preview-button { position:relative;padding:0;border:0;background:#101820;color:inherit; }
        .preview-img { position:absolute;inset:0;width:100%;height:100%;display:block;
          object-fit:contain;opacity:0;transition:opacity 160ms ease; }
        .preview-img.active { opacity:1; }
        .preview-placeholder { position:absolute;inset:0;display:grid;place-items:center;
          padding:20px;color:#d0dbe2;text-align:center; }
        .preview-placeholder[hidden] { display:none; }
        .preview-hint { position:absolute;right:14px;bottom:14px;padding:8px 12px;
          border-radius:18px;background:#14232dcc;color:white;font-size:12px; }
        .empty,.fallback { min-height:220px;display:flex;align-items:center;justify-content:center;
          flex-direction:column;gap:12px;padding:28px;color:#d0dbe2;text-align:center;line-height:1.5; }
        .primary { border:0;border-radius:24px;background:#d9edf8;color:#172d3c;padding:11px 20px;font-weight:600; }
        .actions { display:flex;justify-content:center;gap:16px;padding:20px 8px 7px; }
        .action { min-width:82px;border:0;background:transparent;color:#f4f7fa;display:flex;
          flex-direction:column;align-items:center;gap:7px; }
        .bubble { width:56px;height:56px;border:1px solid #b7d3e466;border-radius:50%;
          background:#ffffff0c;display:grid;place-items:center;font-size:22px; }
        .action[disabled] { opacity:.44;cursor:not-allowed; }
        .label { font-size:12px;color:#d5e1e9; }
        .notice { margin:12px 2px;padding:14px 16px;border:1px solid #b7d3e433;
          border-radius:11px;color:#d3dfe6;background:#ffffff08;line-height:1.5; }
        .notice strong { color:white; }
        h2 { margin:22px 2px 12px;font-size:18px;font-weight:500; }
        .rows { display:grid;gap:10px; }
        .row { display:flex;align-items:center;gap:14px;padding:15px 16px;border-radius:11px;background:#ffffff0c; }
        .row-icon { width:38px;height:38px;display:grid;place-items:center;border-radius:50%;
          background:#d8edf81a;font-size:18px;flex:0 0 auto; }
        .copy { min-width:0;flex:1; }
        .row-title { font-weight:500; }
        .detail { margin-top:4px;color:#bdcbd4;font-size:13px;line-height:1.4; }
        .value { color:#c4d4de;font-size:13px; }
        .nav { position:sticky;bottom:0;display:flex;justify-content:center;gap:8px;padding:9px 12px max(10px,env(safe-area-inset-bottom));
          background:#20303c;border-top:1px solid #ffffff16; }
        .nav button { min-width:82px;border:0;border-radius:10px;padding:8px 10px;color:#bfd0da;
          background:transparent;display:flex;align-items:center;flex-direction:column;gap:4px;font-size:11px; }
        .nav button.active { color:#f4f9fc;background:#d8edf81a; }
        .symbol { font-size:19px;line-height:1; }
        a { color:#d7eefb;text-decoration:none; }
        @media(max-width:600px) {
          .topbar { min-height:62px;gap:8px;padding-inline:9px; }
          main { padding-inline:10px; }
          .viewer { min-height:185px; }
          .nav button { min-width:62px; }
        }
      </style>
      <div class="app">
        <header class="topbar">
          <button class="icon" data-action="back" aria-label="Back">‹</button>
          <select class="device" aria-label="Choose camera"></select>
          <div class="status"><span class="dot"></span><span class="status-text">Waiting</span></div>
          <button class="icon" data-action="settings" aria-label="Settings">⚙</button>
        </header>
        <main>
          <div class="heading"><h1 class="page-name">Live View</h1><span class="live-label"><i class="live-dot"></i><span class="live-text">READY</span></span></div>
          <section class="live-page">
            <div class="viewer"><div class="mount"></div></div>
            <div class="actions">
              <button class="action" data-action="talk" disabled title="Talkback is not supported by this P2P client">
                <span class="bubble">🎙</span><span class="label">Talk</span></button>
              <button class="action" data-action="events"><span class="bubble">▤</span><span class="label">Events</span></button>
            </div>
            <div class="notice audio-note"></div>
          </section>
          <section class="events-page" hidden>
            <h2>Activity</h2><div class="rows event-rows"></div>
            <div class="notice motion-note"></div><div class="notice face-note"></div>
          </section>
          <section class="talk-page" hidden>
            <h2>Two-way audio</h2>
            <div class="notice"><strong>Talkback is not available yet.</strong><br>
              The current client receives audio with video but has no verified microphone-to-camera command.
              The talk button stays disabled instead of sending unsupported data.</div>
            <div class="actions"><button class="action" disabled><span class="bubble">🎙</span><span class="label">Hold to talk</span></button></div>
          </section>
          <section class="settings-page" hidden>
            <h2>Camera settings</h2><div class="rows settings-rows"></div>
            <div class="notice"><a href="/config/integrations" target="_top">Open Home Assistant integration settings</a></div>
          </section>
        </main>
        <nav class="nav" aria-label="Camera sections">
          <button class="active" data-tab="live"><span class="symbol">◉</span><span>Live</span></button>
          <button data-tab="events"><span class="symbol">▤</span><span>Events</span></button>
          <button data-tab="talk"><span class="symbol">♬</span><span>Talk</span></button>
          <button data-tab="settings"><span class="symbol">⚙</span><span>Settings</span></button>
        </nav>
      </div>`;

    this.shadowRoot.querySelector(".device").addEventListener("change", (event) => {
      this._selected = event.target.value;
      this._motionStates.clear();
      this._events = [];
      this._render();
      this._updateState();
    });

    const cameras = this._cameras();
    const select = this.shadowRoot.querySelector(".device");
    if (!cameras.length) {
      select.innerHTML = '<option value="">No AOSU cameras configured</option>';
      select.disabled = true;
      this.shadowRoot.querySelector(".mount").innerHTML =
        '<div class="empty">Add Tuya IPC P2P and select your camera to begin.</div>';
      return;
    }
    select.innerHTML = cameras.map((camera) =>
      '<option value="' + esc(camera.entity_id) + '">' +
      esc(camera.attributes.friendly_name || camera.entity_id) + "</option>").join("");
    select.value = this._selected;
    this._mountCamera(this._selected);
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
    if (imageUrl !== this._previewImageUrl || !mount.querySelector(".preview-button")) {
      this._previewImageUrl = imageUrl;
      this._previewLoadGeneration += 1;
      this._previewActiveSlot = -1;
      this._previewLoading = false;
      mount.innerHTML = '<button class="preview-button" data-action="open-camera" ' +
        'aria-label="Open Live View"><img class="preview-img" alt="" aria-hidden="true">' +
        '<img class="preview-img" alt="" aria-hidden="true"><span class="preview-placeholder">' +
        'Loading the last camera image…</span><span class="preview-hint">Tap to open Live View</span></button>';
    }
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

  _onClick(event) {
    const target = event.composedPath().find((item) =>
      item instanceof HTMLElement && (item.dataset.action || item.dataset.tab));
    if (!target) return;
    if (target.dataset.tab) {
      this._tab = target.dataset.tab;
      this._updateState();
    } else if (target.dataset.action === "back") {
      window.history.back();
    } else if (target.dataset.action === "settings") {
      this._tab = "settings";
      this._updateState();
    } else if (target.dataset.action === "events") {
      this._tab = "events";
      this._updateState();
    } else if (target.dataset.action === "open-camera") {
      this._openMoreInfo(this._selected);
    }
  }

  _openMoreInfo(entityId) {
    if (!entityId) return;
    this.dispatchEvent(new CustomEvent("hass-more-info", {
      bubbles: true, composed: true, detail: { entityId },
    }));
  }

  _updateState() {
    if (!this._hass || !this.shadowRoot.querySelector(".app")) return;
    const camera = this._hass.states[this._selected];
    if (!camera) return;
    const deviceId = camera.attributes.device_id;
    const online = camera.state !== "unavailable" && camera.state !== "unknown";
    const streaming = Boolean(camera.attributes.is_streaming);
    const status = this.shadowRoot.querySelector(".status-text");
    const dot = this.shadowRoot.querySelector(".status .dot");
    if (status) status.textContent = online ? "Connected" : "Offline";
    if (dot) dot.classList.toggle("on", online);
    const liveDot = this.shadowRoot.querySelector(".live-dot");
    const liveText = this.shadowRoot.querySelector(".live-text");
    if (liveDot) liveDot.classList.toggle("on", streaming);
    if (liveText) liveText.textContent = streaming ? "LIVE" : online ? "READY" : "OFFLINE";
    const title = this.shadowRoot.querySelector(".page-name");
    if (title) title.textContent = camera.attributes.friendly_name || "Live View";
    this._updatePreview(camera);

    const motion = this._deviceEntities("binary_sensor", deviceId).find((s) =>
      /motion/i.test(s.attributes.friendly_name || s.entity_id));
    const audio = this._deviceEntities("sensor", deviceId).find((s) =>
      /audio.*records/i.test(s.attributes.friendly_name || s.entity_id));
    const events = this.shadowRoot.querySelector(".event-rows");
    const recorded = this._events.length
      ? this._events.map((item) =>
        '<div class="row"><div class="row-icon">◉</div><div class="copy"><div class="row-title">' +
        esc(item.label) + '</div><div class="detail">Estimated from live image changes</div></div><div class="value">' +
        new Date(item.at).toLocaleTimeString() + "</div></div>").join("")
      : '<div class="row"><div class="row-icon">◉</div><div class="copy"><div class="row-title">' +
        (motion?.state === "on" ? "Motion detected" : "No recent activity") +
        '</div><div class="detail">' +
        (motion ? "Frame-change sensor · updated " + esc(new Date(motion.last_changed).toLocaleTimeString())
          : "Motion is available only while the stream receives frames") +
        "</div></div></div>";
    if (events) events.innerHTML = recorded;

    const motionNote = this.shadowRoot.querySelector(".motion-note");
    if (motionNote) motionNote.innerHTML =
      "<strong>Motion:</strong> " +
      (motion?.state === "on" ? "Activity detected in the current video. " : "No activity currently detected. ") +
      "This integration estimates motion from image changes; it does not yet receive doorbell-press events.";
    const faceNote = this.shadowRoot.querySelector(".face-note");
    if (faceNote) faceNote.innerHTML =
      "<strong>Face recognition:</strong> The current client exposes no face identity events, so no identities are inferred or displayed.";
    const audioNote = this.shadowRoot.querySelector(".audio-note");
    if (audioNote) audioNote.innerHTML = audio
      ? "<strong>Live audio:</strong> " + esc(audio.state) + " conversation-2 records received in this session."
      : "<strong>Live audio:</strong> Audio uses the existing camera stream when the camera provides it.";

    const settings = this.shadowRoot.querySelector(".settings-rows");
    if (settings) {
      settings.innerHTML =
        '<div class="row"><div class="row-icon">◉</div><div class="copy"><div class="row-title">Camera status</div>' +
        '<div class="detail">Existing Home Assistant camera entity</div></div><div class="value">' +
        (online ? "Online" : "Offline") +
        '</div></div><div class="row"><div class="row-icon">♫</div><div class="copy"><div class="row-title">Live audio</div>' +
        '<div class="detail">Received on the same P2P session as video</div></div><div class="value">' +
        (audio ? esc(audio.state + " records") : "Not reported") + "</div></div>";
    }

    this.shadowRoot.querySelector(".live-page").hidden = this._tab !== "live";
    this.shadowRoot.querySelector(".events-page").hidden = this._tab !== "events";
    this.shadowRoot.querySelector(".talk-page").hidden = this._tab !== "talk";
    this.shadowRoot.querySelector(".settings-page").hidden = this._tab !== "settings";
    this.shadowRoot.querySelectorAll(".nav button").forEach((button) =>
      button.classList.toggle("active", button.dataset.tab === this._tab));
  }
}

customElements.define("tuya-ipc-p2p-aosu-panel", TuyaIpcP2pAosuPanel);
