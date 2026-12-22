"use strict";

(function installPumaSound(global) {
  const STORAGE_KEY = "puma.canvas.sound.v2";
  const CATEGORIES = ["ui", "flow", "devices", "execution"];
  const CATEGORY_ALIASES = Object.freeze({
    interface: "flow",
    alerts: "execution",
  });
  const CATEGORY_META = Object.freeze({
    ui: Object.freeze({ label: "Subtle UI clicks" }),
    flow: Object.freeze({ label: "Flow & connections", legacy: "interface" }),
    devices: Object.freeze({ label: "Phone events" }),
    execution: Object.freeze({ label: "Runs & alerts", legacy: "alerts" }),
  });

  const DEFAULT_SETTINGS = {
    muted: false,
    masterVolume: 0.50,
    ui: { enabled: true, volume: 0.35 },
    flow: { enabled: true, volume: 0.45 },
    devices: { enabled: true, volume: 0.55 },
    execution: { enabled: true, volume: 0.60 },
  };

  const PRESETS = Object.freeze({
    studio: Object.freeze({
      muted: false,
      ui: true,
      flow: true,
      devices: true,
      execution: true,
    }),
    execution: Object.freeze({
      muted: false,
      ui: false,
      flow: false,
      devices: true,
      execution: true,
    }),
    mute: Object.freeze({
      muted: true,
    }),
  });

  const MP3_BASE = "/assets/sounds/soft";
  const ALL_MP3_URLS = Object.freeze([
    `${MP3_BASE}/blocked.mp3`,
    `${MP3_BASE}/cancel.mp3`,
    `${MP3_BASE}/check.mp3`,
    `${MP3_BASE}/checkpoint.mp3`,
    `${MP3_BASE}/close.mp3`,
    `${MP3_BASE}/complete.mp3`,
    `${MP3_BASE}/connect.mp3`,
    `${MP3_BASE}/delete.mp3`,
    `${MP3_BASE}/disconnect.mp3`,
    `${MP3_BASE}/drop.mp3`,
    `${MP3_BASE}/error.mp3`,
    `${MP3_BASE}/info.mp3`,
    `${MP3_BASE}/notification.mp3`,
    `${MP3_BASE}/open.mp3`,
    `${MP3_BASE}/progress-step.mp3`,
    `${MP3_BASE}/redo.mp3`,
    `${MP3_BASE}/select.mp3`,
    `${MP3_BASE}/snap.mp3`,
    `${MP3_BASE}/start.mp3`,
    `${MP3_BASE}/stop.mp3`,
    `${MP3_BASE}/success.mp3`,
    `${MP3_BASE}/uncheck.mp3`,
    `${MP3_BASE}/undo.mp3`,
    `${MP3_BASE}/warning.mp3`,
  ]);

  const CORE_PRELOAD_URLS = Object.freeze([
    `${MP3_BASE}/select.mp3`,
    `${MP3_BASE}/success.mp3`,
    `${MP3_BASE}/undo.mp3`,
    `${MP3_BASE}/error.mp3`,
    `${MP3_BASE}/complete.mp3`,
  ]);

  // Mapped verbatim to uisfx.com Soft CC0 cues by valence:
  // positive -> bright/affirming, negative/low -> dampened/descending, neutral -> crisp/even.
  const CUES = Object.freeze({
    ui: Object.freeze({
      group: Object.freeze({ url: `${MP3_BASE}/select.mp3`, rate: 1.06, gain: 0.72, synth: Object.freeze({ wave: "triangle", f1: 523.25, f2: 659.25, ms: 38 }) }),
      phone_pick: Object.freeze({ url: `${MP3_BASE}/select.mp3`, rate: 1.0, gain: 0.70, synth: Object.freeze({ wave: "triangle", f1: 620, f2: 780, ms: 22 }) }),
      apply: Object.freeze({ url: `${MP3_BASE}/success.mp3`, rate: 1.0, gain: 0.72, synth: Object.freeze({ wave: "sine", f1: 660, f2: 880, ms: 26 }) }),
      undo: Object.freeze({ url: `${MP3_BASE}/undo.mp3`, rate: 1.0, gain: 0.72, synth: Object.freeze({ wave: "triangle", f1: 587.33, f2: 440, ms: 32 }) }),
      redo: Object.freeze({ url: `${MP3_BASE}/redo.mp3`, rate: 1.0, gain: 0.70, synth: Object.freeze({ wave: "triangle", f1: 440, f2: 587.33, ms: 32 }) }),
      delete: Object.freeze({ url: `${MP3_BASE}/delete.mp3`, rate: 1.0, gain: 0.74, synth: Object.freeze({ wave: "triangle", f1: 420, f2: 260, ms: 40 }) }),
      cancel: Object.freeze({ url: `${MP3_BASE}/cancel.mp3`, rate: 1.0, gain: 0.72, synth: Object.freeze({ wave: "triangle", f1: 390, f2: 280, ms: 35 }) }),
      modal_open: Object.freeze({ url: `${MP3_BASE}/open.mp3`, rate: 1.0, gain: 0.58, synth: Object.freeze({ wave: "sine", f1: 528, f2: 704, ms: 35 }) }),
      modal_close: Object.freeze({ url: `${MP3_BASE}/close.mp3`, rate: 1.0, gain: 0.55, synth: Object.freeze({ wave: "sine", f1: 640, f2: 480, ms: 30 }) }),
      info: Object.freeze({ url: `${MP3_BASE}/info.mp3`, rate: 1.0, gain: 0.65, synth: Object.freeze({ wave: "sine", f1: 580, f2: 580, ms: 28 }) }),
      tick: Object.freeze({ url: `${MP3_BASE}/check.mp3`, rate: 1.0, gain: 0.68, synth: Object.freeze({ wave: "sine", f1: 820, f2: 1046.5, ms: 18 }) }),
      untick: Object.freeze({ url: `${MP3_BASE}/uncheck.mp3`, rate: 1.0, gain: 0.66, synth: Object.freeze({ wave: "sine", f1: 680, f2: 460, ms: 18 }) }),
      note_logged: Object.freeze({ url: `${MP3_BASE}/checkpoint.mp3`, rate: 1.06, gain: 0.68 }),
    }),
    flow: Object.freeze({
      snap_hover: Object.freeze({ url: `${MP3_BASE}/snap.mp3`, rate: 1.0, gain: 0.44, cooldownMs: 180, synth: Object.freeze({ wave: "sine", f1: 740, f2: 880, ms: 16 }) }),
      place_action: Object.freeze({ url: `${MP3_BASE}/drop.mp3`, rate: 1.0, gain: 0.85 }),
      place_blueprint: Object.freeze({ url: `${MP3_BASE}/drop.mp3`, rate: 0.94, gain: 0.88 }),
      connect: Object.freeze({ url: `${MP3_BASE}/connect.mp3`, rate: 1.0, gain: 0.85 }),
      save: Object.freeze({ url: `${MP3_BASE}/checkpoint.mp3`, rate: 1.0, gain: 0.85 }),
    }),
    devices: Object.freeze({
      connected: Object.freeze({ url: `${MP3_BASE}/connect.mp3`, rate: 1.06, gain: 0.82 }),
      disconnected: Object.freeze({ url: `${MP3_BASE}/disconnect.mp3`, rate: 1.0, gain: 0.82 }),
      hold_cleared: Object.freeze({ url: `${MP3_BASE}/success.mp3`, rate: 1.0, gain: 0.82 }),
    }),
    execution: Object.freeze({
      start: Object.freeze({ url: `${MP3_BASE}/start.mp3`, rate: 1.0, gain: 0.85 }),
      step_start: Object.freeze({ url: `${MP3_BASE}/progress-step.mp3`, rate: 0.94, gain: 0.45 }),
      step: Object.freeze({ url: `${MP3_BASE}/progress-step.mp3`, rate: 1.0, gain: 0.72 }),
      blueprint_complete: Object.freeze({ url: `${MP3_BASE}/success.mp3`, rate: 1.0, gain: 0.84 }),
      checkpoint: Object.freeze({ url: `${MP3_BASE}/notification.mp3`, rate: 1.0, gain: 0.85 }),
      review: Object.freeze({ url: `${MP3_BASE}/notification.mp3`, rate: 1.0, gain: 0.85 }),
      complete: Object.freeze({ url: `${MP3_BASE}/complete.mp3`, rate: 1.0, gain: 0.9 }),
      stop: Object.freeze({ url: `${MP3_BASE}/stop.mp3`, rate: 1.0, gain: 0.85, cooldownMs: 350 }),
      blocked: Object.freeze({ url: `${MP3_BASE}/blocked.mp3`, rate: 1.0, gain: 0.86, priority: "alert", cooldownMs: 250 }),
      export_ready: Object.freeze({ url: `${MP3_BASE}/complete.mp3`, rate: 1.06, gain: 0.85 }),
      warning: Object.freeze({ url: `${MP3_BASE}/warning.mp3`, rate: 1.0, gain: 0.85, priority: "alert" }),
      error: Object.freeze({ url: `${MP3_BASE}/error.mp3`, rate: 1.0, gain: 0.9, priority: "alert", cooldownMs: 350 }),
    }),
  });

  const EVENT_ALIASES = Object.freeze({
    "interface.place": Object.freeze({ category: "flow", event: "place_action" }),
    "interface.connect": Object.freeze({ category: "flow", event: "connect" }),
    "interface.save": Object.freeze({ category: "flow", event: "save" }),
    "alerts.warning": Object.freeze({ category: "execution", event: "warning" }),
    "alerts.error": Object.freeze({ category: "execution", event: "error" }),
  });

  const PREVIEW_EVENT = Object.freeze({
    ui: "apply",
    flow: "connect",
    devices: "connected",
    execution: "step",
    interface: "place",
    alerts: "warning",
  });

  const DEFAULT_COOLDOWN_MS = 60;
  const ERROR_SUPPRESSION_AFTER_WARN_MS = 250;

  let settings = normalizeSettings(readStoredSettings());
  let audioContext = null;
  let masterGain = null;
  let categoryGains = {};
  let reducedMotion = false;
  let motionQuery = null;
  let unlockListenersAttached = false;
  let preloadStarted = false;
  let lastWarningOrReviewMs = -Infinity;
  const lastCuePlayedMs = new Map();
  const decodedBuffers = new Map();
  const pendingLoads = new Map();
  const listeners = new Set();

  function resolveCategory(category) {
    const raw = String(category || "").trim().toLowerCase();
    if (CATEGORIES.includes(raw)) return raw;
    if (Object.prototype.hasOwnProperty.call(CATEGORY_ALIASES, raw)) {
      return CATEGORY_ALIASES[raw];
    }
    return "";
  }

  function resolveCue(category, event) {
    const rawCat = String(category || "").trim().toLowerCase();
    const rawEvt = String(event || "").trim();
    const aliasKey = `${rawCat}.${rawEvt}`;
    if (Object.prototype.hasOwnProperty.call(EVENT_ALIASES, aliasKey)) {
      const target = EVENT_ALIASES[aliasKey];
      const cue = CUES[target.category] && CUES[target.category][target.event];
      if (cue) return { category: target.category, event: target.event, cue };
    }
    const cat = resolveCategory(rawCat);
    if (!cat) return null;
    const cue = CUES[cat] && CUES[cat][rawEvt];
    if (!cue) return null;
    return { category: cat, event: rawEvt, cue };
  }

  function readStoredSettings() {
    try {
      const raw = global.localStorage ? global.localStorage.getItem(STORAGE_KEY) : null;
      return raw ? JSON.parse(raw) : null;
    } catch {
      return null;
    }
  }

  function clampVolume(value) {
    const num = Number(value);
    if (!Number.isFinite(num)) return 0;
    return Math.max(0, Math.min(1, num));
  }

  function normalizeSettings(raw) {
    const source = raw && typeof raw === "object" ? raw : {};
    const out = {
      muted: typeof source.muted === "boolean" ? source.muted : DEFAULT_SETTINGS.muted,
      masterVolume: clampVolume(source.masterVolume !== undefined ? source.masterVolume : DEFAULT_SETTINGS.masterVolume),
    };
    for (const category of CATEGORIES) {
      const fallback = DEFAULT_SETTINGS[category];
      const legacyKey = CATEGORY_META[category].legacy;
      const current = source[category] && typeof source[category] === "object"
        ? source[category]
        : (legacyKey && source[legacyKey] && typeof source[legacyKey] === "object" ? source[legacyKey] : {});
      out[category] = {
        enabled: typeof current.enabled === "boolean" ? current.enabled : fallback.enabled,
        volume: clampVolume(current.volume !== undefined ? current.volume : fallback.volume),
      };
    }
    return out;
  }

  function cloneSettings() {
    return {
      muted: settings.muted,
      masterVolume: settings.masterVolume,
      ui: { ...settings.ui },
      flow: { ...settings.flow },
      devices: { ...settings.devices },
      execution: { ...settings.execution },
      // Legacy aliases kept in sync for backward compatibility.
      interface: { ...settings.flow },
      alerts: { ...settings.execution },
    };
  }

  function notifyListeners() {
    const snapshot = cloneSettings();
    for (const listener of Array.from(listeners)) {
      try {
        listener(snapshot);
      } catch {
        continue;
      }
    }
  }

  function persistSettings() {
    try {
      if (global.localStorage) global.localStorage.setItem(STORAGE_KEY, JSON.stringify(settings));
    } catch {
      notifyListeners();
      return;
    }
    notifyListeners();
  }

  function ensureContext() {
    if (audioContext) return audioContext;
    const Ctor = global.AudioContext || global.webkitAudioContext;
    if (!Ctor) return null;
    try {
      audioContext = new Ctor();
    } catch {
      return null;
    }
    try {
      masterGain = audioContext.createGain();
      masterGain.gain.value = 0;
      masterGain.connect(audioContext.destination);
      for (const category of CATEGORIES) {
        const gain = audioContext.createGain();
        gain.gain.value = 0;
        gain.connect(masterGain);
        categoryGains[category] = gain;
      }
    } catch {
      audioContext = null;
      masterGain = null;
      categoryGains = {};
      return null;
    }
    applyGains();
    return audioContext;
  }

  function applyGains() {
    if (!audioContext || !masterGain) return;
    const now = audioContext.currentTime;
    const masterTarget = settings.muted ? 0 : clampVolume(settings.masterVolume);
    try {
      masterGain.gain.cancelScheduledValues(now);
      masterGain.gain.setValueAtTime(masterGain.gain.value, now);
      masterGain.gain.linearRampToValueAtTime(masterTarget, now + 0.04);
      for (const category of CATEGORIES) {
        const gain = categoryGains[category];
        if (!gain) continue;
        const target = settings[category].enabled ? clampVolume(settings[category].volume) : 0;
        gain.gain.cancelScheduledValues(now);
        gain.gain.setValueAtTime(gain.gain.value, now);
        gain.gain.linearRampToValueAtTime(target, now + 0.04);
      }
    } catch {
      return;
    }
  }

  function decodeAudio(ctx, arrayBuffer) {
    return new Promise((resolve, reject) => {
      let settled = false;
      try {
        const maybePromise = ctx.decodeAudioData(
          arrayBuffer,
          (decoded) => {
            if (!settled) {
              settled = true;
              resolve(decoded);
            }
          },
          (err) => {
            if (!settled) {
              settled = true;
              reject(err || new Error("decodeAudioData failed"));
            }
          }
        );
        if (maybePromise && typeof maybePromise.then === "function") {
          maybePromise.then(
            (decoded) => {
              if (!settled) {
                settled = true;
                resolve(decoded);
              }
            },
            (err) => {
              if (!settled) {
                settled = true;
                reject(err);
              }
            }
          );
        }
      } catch (err) {
        if (!settled) {
          settled = true;
          reject(err);
        }
      }
    });
  }

  function loadCueBuffer(ctx, url) {
    if (decodedBuffers.has(url)) {
      return Promise.resolve(decodedBuffers.get(url));
    }
    if (pendingLoads.has(url)) {
      return pendingLoads.get(url);
    }
    if (typeof global.fetch !== "function") {
      return Promise.reject(new Error("fetch unavailable"));
    }
    const promise = Promise.resolve()
      .then(() => global.fetch(url, { credentials: "same-origin" }))
      .then((resp) => {
        if (!resp || resp.ok === false || typeof resp.arrayBuffer !== "function") {
          throw new Error(`Failed to fetch audio asset: ${url}`);
        }
        return resp.arrayBuffer();
      })
      .then((arrayBuffer) => decodeAudio(ctx, arrayBuffer))
      .then((decoded) => {
        if (!decoded) throw new Error(`Failed to decode audio asset: ${url}`);
        decodedBuffers.set(url, decoded);
        pendingLoads.delete(url);
        return decoded;
      })
      .catch((err) => {
        pendingLoads.delete(url);
        throw err;
      });
    pendingLoads.set(url, promise);
    return promise;
  }

  function preloadAllBuffers(ctx) {
    if (preloadStarted || !ctx) return;
    preloadStarted = true;
    for (const url of CORE_PRELOAD_URLS) {
      loadCueBuffer(ctx, url).catch(() => undefined);
    }
  }

  function nowMs() {
    if (global.performance && typeof global.performance.now === "function") {
      return global.performance.now();
    }
    return Date.now();
  }

  function shouldAllowCue(cat, key, cue, force) {
    if (force) return true;
    if (settings.muted || !settings[cat] || !settings[cat].enabled) return false;
    const t = nowMs();
    const cueId = `${cat}.${key}`;
    if (cueId === "execution.error" && t - lastWarningOrReviewMs < ERROR_SUPPRESSION_AFTER_WARN_MS) {
      return false;
    }
    const cooldown = Number(cue.cooldownMs) > 0 ? Number(cue.cooldownMs) : DEFAULT_COOLDOWN_MS;
    const last = lastCuePlayedMs.get(cueId);
    if (last !== undefined && t - last < cooldown) {
      return false;
    }
    lastCuePlayedMs.set(cueId, t);
    if (cueId === "execution.warning" || cueId === "execution.review" || cueId === "execution.checkpoint") {
      lastWarningOrReviewMs = t;
    }
    return true;
  }

  function motionGainScale() {
    return reducedMotion ? 0.75 : 1;
  }

  function playSynthCue(ctx, cue, cat, force) {
    const spec = cue.synth;
    if (!spec || typeof ctx.createOscillator !== "function") return false;
    try {
      const now = ctx.currentTime;
      const dur = Math.max(0.012, Number(spec.ms || 24) / 1000);
      const osc = ctx.createOscillator();
      const env = ctx.createGain();
      const scale = motionGainScale();
      const peak = Math.max(0.001, Math.min(0.95, clampVolume(cue.gain) * scale));
      osc.type = spec.wave || "sine";
      osc.frequency.setValueAtTime(Math.max(40, Number(spec.f1 || 520)), now);
      if (spec.f2 && spec.f2 !== spec.f1) {
        osc.frequency.exponentialRampToValueAtTime(Math.max(40, Number(spec.f2)), now + dur * 0.85);
      }
      env.gain.setValueAtTime(0.0001, now);
      env.gain.exponentialRampToValueAtTime(peak, now + Math.min(0.005, dur * 0.25));
      env.gain.exponentialRampToValueAtTime(0.0001, now + dur);

      osc.connect(env);
      let previewGain = null;
      if (force && (settings.muted || !settings[cat].enabled)) {
        previewGain = ctx.createGain();
        previewGain.gain.value = clampVolume(settings.masterVolume) * clampVolume(settings[cat].volume);
        env.connect(previewGain);
        previewGain.connect(ctx.destination);
      } else {
        const dest = categoryGains[cat];
        if (!dest) return false;
        env.connect(dest);
      }

      osc.onended = () => {
        try {
          osc.disconnect();
          env.disconnect();
          if (previewGain) previewGain.disconnect();
        } catch {
          return;
        }
      };
      osc.start(now);
      osc.stop(now + dur + 0.005);
      return true;
    } catch {
      return false;
    }
  }

  function playWithHtmlAudio(cue, cat, force) {
    if (!cue.url || typeof global.Audio !== "function") return false;
    if (!force && (settings.muted || !settings[cat].enabled)) {
      return false;
    }
    const masterVol = force ? clampVolume(settings.masterVolume) : settings.muted ? 0 : clampVolume(settings.masterVolume);
    const catVol = force ? clampVolume(settings[cat].volume) : settings[cat].enabled ? clampVolume(settings[cat].volume) : 0;
    const scale = motionGainScale();
    const volume = Math.max(0, Math.min(1, masterVol * catVol * clampVolume(cue.gain) * scale));
    try {
      const audio = new global.Audio(cue.url);
      audio.volume = volume;
      if (cue.rate && Number.isFinite(cue.rate)) {
        try { audio.playbackRate = cue.rate; } catch { /* ignore */ }
      }
      const playPromise = audio.play();
      if (playPromise && typeof playPromise.catch === "function") {
        playPromise.catch(() => undefined);
      }
      return true;
    } catch {
      return false;
    }
  }

  function scheduleBuffer(ctx, buffer, cue, cat, force) {
    if (!force && (settings.muted || !settings[cat].enabled)) {
      return false;
    }
    try {
      const source = ctx.createBufferSource();
      const cueGain = ctx.createGain();
      const scale = motionGainScale();
      source.buffer = buffer;
      if (cue.rate && Number.isFinite(cue.rate)) {
        try { source.playbackRate.value = cue.rate; } catch { /* ignore */ }
      }
      cueGain.gain.value = clampVolume(cue.gain) * scale;

      let filter = null;
      if (cue.lowpass && Number.isFinite(cue.lowpass) && typeof ctx.createBiquadFilter === "function") {
        filter = ctx.createBiquadFilter();
        filter.type = "lowpass";
        filter.frequency.value = Number(cue.lowpass);
        source.connect(filter);
        filter.connect(cueGain);
      } else {
        source.connect(cueGain);
      }

      let previewGain = null;
      if (force && (settings.muted || !settings[cat].enabled)) {
        previewGain = ctx.createGain();
        previewGain.gain.value = clampVolume(settings.masterVolume) * clampVolume(settings[cat].volume);
        cueGain.connect(previewGain);
        previewGain.connect(ctx.destination);
      } else {
        const dest = categoryGains[cat];
        if (!dest) return false;
        cueGain.connect(dest);
      }

      source.onended = () => {
        try {
          source.disconnect();
          if (filter) filter.disconnect();
          cueGain.disconnect();
          if (previewGain) previewGain.disconnect();
        } catch {
          return;
        }
      };

      source.start(0);
      return true;
    } catch {
      return false;
    }
  }

  function playCue(category, event, force) {
    const resolved = resolveCue(category, event);
    if (!resolved) return false;
    const { category: cat, event: key, cue } = resolved;
    if (!shouldAllowCue(cat, key, cue, force)) {
      return false;
    }

    const ctx = ensureContext();
    if (!ctx) {
      return playWithHtmlAudio(cue, cat, force);
    }

    if (ctx.state === "suspended") {
      try {
        const resume = ctx.resume();
        if (resume && typeof resume.catch === "function") resume.catch(() => undefined);
      } catch {
        return playWithHtmlAudio(cue, cat, force);
      }
    }

    applyGains();

    if (!cue.url && cue.synth) {
      return playSynthCue(ctx, cue, cat, force);
    }

    const cached = decodedBuffers.get(cue.url);
    if (cached) {
      if (scheduleBuffer(ctx, cached, cue, cat, force)) {
        return true;
      }
      return playWithHtmlAudio(cue, cat, force) || Boolean(cue.synth && playSynthCue(ctx, cue, cat, force));
    }

    loadCueBuffer(ctx, cue.url)
      .then((buffer) => {
        if (!scheduleBuffer(ctx, buffer, cue, cat, force)) {
          if (!playWithHtmlAudio(cue, cat, force) && cue.synth) {
            playSynthCue(ctx, cue, cat, force);
          }
        }
      })
      .catch(() => {
        if (!playWithHtmlAudio(cue, cat, force) && cue.synth) {
          playSynthCue(ctx, cue, cat, force);
        }
      });

    return true;
  }

  function play(category, event) {
    return playCue(category, event, false);
  }

  function getCueUrl(category, event) {
    const resolved = resolveCue(category, event);
    return resolved && resolved.cue.url ? resolved.cue.url : null;
  }

  function getCueManifest() {
    const out = {};
    for (const category of CATEGORIES) {
      const entries = {};
      for (const [key, cue] of Object.entries(CUES[category])) {
        entries[key] = Object.freeze({ ...cue });
      }
      out[category] = Object.freeze(entries);
    }
    return Object.freeze(out);
  }

  function getActivePreset() {
    if (settings.muted) return "mute";
    if (settings.ui.enabled && settings.flow.enabled && settings.devices.enabled && settings.execution.enabled) {
      return "studio";
    }
    if (!settings.ui.enabled && !settings.flow.enabled && settings.devices.enabled && settings.execution.enabled) {
      return "execution";
    }
    return "custom";
  }

  function applyPreset(name) {
    const key = String(name || "").trim().toLowerCase();
    const preset = PRESETS[key];
    if (!preset) return null;
    if (typeof preset.muted === "boolean") settings.muted = preset.muted;
    for (const category of CATEGORIES) {
      if (typeof preset[category] === "boolean") {
        settings[category].enabled = preset[category];
      }
    }
    persistSettings();
    applyGains();
    return cloneSettings();
  }

  function removeUnlockListeners() {
    if (!unlockListenersAttached) return;
    unlockListenersAttached = false;
    try {
      global.removeEventListener("click", handleUnlockGesture, true);
      global.removeEventListener("pointerup", handleUnlockGesture, true);
      global.removeEventListener("keydown", handleUnlockGesture, true);
    } catch {
      return;
    }
  }

  function handleUnlockGesture() {
    api.unlock();
    if (audioContext && audioContext.state === "running") {
      removeUnlockListeners();
    }
  }

  const api = {
    version: "2.0.0",
    storageKey: STORAGE_KEY,
    assetsSource: "uisfx.com/soft",
    categories: CATEGORIES.slice(),
    categoryMeta: CATEGORY_META,
    categoryAliases: CATEGORY_ALIASES,
    presets: Object.keys(PRESETS),
    events: {
      ui: Object.keys(CUES.ui),
      flow: Object.keys(CUES.flow),
      devices: Object.keys(CUES.devices),
      execution: Object.keys(CUES.execution),
      interface: ["place", "connect", "save"],
      alerts: ["warning", "error"],
    },
    cueManifest: CUES,
    getCueManifest,
    getCueUrl,
    getSettings: cloneSettings,
    get settings() {
      return cloneSettings();
    },
    get reducedMotion() {
      return reducedMotion;
    },
    getActivePreset,
    applyPreset,
    isSupported() {
      return Boolean(global.AudioContext || global.webkitAudioContext || typeof global.Audio === "function");
    },
    play,
    preview(category) {
      const raw = String(category || "").trim().toLowerCase();
      if (raw === "alerts") {
        const played = playCue("alerts", "warning", true);
        applyGains();
        return played;
      }
      if (raw === "interface") {
        const played = playCue("interface", "place", true);
        applyGains();
        return played;
      }
      const cat = resolveCategory(raw) || "flow";
      const evt = PREVIEW_EVENT[cat] || "connect";
      const played = playCue(cat, evt, true);
      applyGains();
      return played;
    },
    setMuted(value) {
      settings.muted = Boolean(value);
      persistSettings();
      applyGains();
      return settings.muted;
    },
    setMasterVolume(value) {
      settings.masterVolume = clampVolume(value);
      persistSettings();
      applyGains();
      return settings.masterVolume;
    },
    setCategoryEnabled(category, value) {
      const cat = resolveCategory(category);
      if (!cat) return false;
      settings[cat].enabled = Boolean(value);
      persistSettings();
      applyGains();
      return settings[cat].enabled;
    },
    setCategoryVolume(category, value) {
      const cat = resolveCategory(category);
      if (!cat) return false;
      settings[cat].volume = clampVolume(value);
      persistSettings();
      applyGains();
      return settings[cat].volume;
    },
    setReducedMotion(value) {
      reducedMotion = Boolean(value);
      notifyListeners();
      return reducedMotion;
    },
    reset() {
      settings = normalizeSettings(null);
      persistSettings();
      applyGains();
      return cloneSettings();
    },
    subscribe(listener) {
      if (typeof listener !== "function") return () => undefined;
      listeners.add(listener);
      try {
        listener(cloneSettings());
      } catch {
        return () => listeners.delete(listener);
      }
      return () => listeners.delete(listener);
    },
    unlock() {
      const ctx = ensureContext();
      if (!ctx) return false;
      preloadAllBuffers(ctx);
      if (ctx.state === "running") {
        removeUnlockListeners();
        return true;
      }
      if (ctx.state === "suspended") {
        try {
          const resume = ctx.resume();
          if (resume && typeof resume.then === "function") {
            resume.then(() => {
              if (audioContext && audioContext.state === "running") {
                removeUnlockListeners();
              }
            }).catch(() => undefined);
          }
        } catch {
          return false;
        }
      }
      return true;
    },
  };

  function initMotionPreference() {
    if (typeof global.matchMedia !== "function") return;
    try {
      motionQuery = global.matchMedia("(prefers-reduced-motion: reduce)");
      reducedMotion = Boolean(motionQuery.matches);
      const handler = (event) => {
        reducedMotion = Boolean(event.matches);
        notifyListeners();
      };
      if (typeof motionQuery.addEventListener === "function") motionQuery.addEventListener("change", handler);
      else if (typeof motionQuery.addListener === "function") motionQuery.addListener(handler);
    } catch {
      motionQuery = null;
    }
  }

  function initUnlockOnGesture() {
    if (unlockListenersAttached) return;
    unlockListenersAttached = true;
    try {
      global.addEventListener("click", handleUnlockGesture, { capture: true, passive: true });
      global.addEventListener("pointerup", handleUnlockGesture, { capture: true, passive: true });
      global.addEventListener("keydown", handleUnlockGesture, { capture: true });
    } catch {
      unlockListenersAttached = false;
    }
  }

  initMotionPreference();
  initUnlockOnGesture();
  global.PumaSound = api;
})(window);
