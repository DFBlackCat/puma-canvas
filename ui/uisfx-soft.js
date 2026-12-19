"use strict";

(function installPumaSound(global) {
  const STORAGE_KEY = "puma.canvas.sound.v1";
  const CATEGORIES = ["interface", "execution", "alerts"];
  const DEFAULT_SETTINGS = {
    muted: true,
    masterVolume: 0.5,
    alerts: { enabled: true, volume: 0.7 },
    execution: { enabled: true, volume: 0.55 },
    interface: { enabled: false, volume: 0.4 },
  };

  const CUES = Object.freeze({
    interface: Object.freeze({
      place: Object.freeze({ url: "/assets/sounds/soft/drop.mp3", gain: 0.85 }),
      connect: Object.freeze({ url: "/assets/sounds/soft/connect.mp3", gain: 0.85 }),
      save: Object.freeze({ url: "/assets/sounds/soft/checkpoint.mp3", gain: 0.85 }),
    }),
    execution: Object.freeze({
      start: Object.freeze({ url: "/assets/sounds/soft/start.mp3", gain: 0.85 }),
      step: Object.freeze({ url: "/assets/sounds/soft/progress-step.mp3", gain: 0.75 }),
      complete: Object.freeze({ url: "/assets/sounds/soft/complete.mp3", gain: 0.9 }),
      review: Object.freeze({ url: "/assets/sounds/soft/notification.mp3", gain: 0.85 }),
      stop: Object.freeze({ url: "/assets/sounds/soft/stop.mp3", gain: 0.85 }),
    }),
    alerts: Object.freeze({
      error: Object.freeze({ url: "/assets/sounds/soft/error.mp3", gain: 0.9 }),
      warning: Object.freeze({ url: "/assets/sounds/soft/warning.mp3", gain: 0.85 }),
    }),
  });

  const PREVIEW_EVENT = { interface: "place", execution: "step", alerts: "warning" };

  let settings = normalizeSettings(readStoredSettings());
  let audioContext = null;
  let masterGain = null;
  let categoryGains = {};
  let reducedMotion = false;
  let motionQuery = null;
  const decodedBuffers = new Map();
  const pendingLoads = new Map();
  const listeners = new Set();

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
      const current = source[category] && typeof source[category] === "object" ? source[category] : {};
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
      alerts: { ...settings.alerts },
      execution: { ...settings.execution },
      interface: { ...settings.interface },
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
      masterGain.gain.linearRampToValueAtTime(masterTarget, now + 0.05);
      for (const category of CATEGORIES) {
        const gain = categoryGains[category];
        if (!gain) continue;
        const target = settings[category].enabled ? clampVolume(settings[category].volume) : 0;
        gain.gain.cancelScheduledValues(now);
        gain.gain.setValueAtTime(gain.gain.value, now);
        gain.gain.linearRampToValueAtTime(target, now + 0.05);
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

  function playWithHtmlAudio(cue, cat, force) {
    if (typeof global.Audio !== "function") return false;
    if (!force && (settings.muted || !settings[cat].enabled || (reducedMotion && cat === "interface"))) {
      return false;
    }
    const masterVol = force ? clampVolume(settings.masterVolume) : settings.muted ? 0 : clampVolume(settings.masterVolume);
    const catVol = force ? clampVolume(settings[cat].volume) : settings[cat].enabled ? clampVolume(settings[cat].volume) : 0;
    const scale = reducedMotion ? 0.7 : 1;
    const volume = Math.max(0, Math.min(1, masterVol * catVol * clampVolume(cue.gain) * scale));
    try {
      const audio = new global.Audio(cue.url);
      audio.volume = volume;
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
    if (!force && (settings.muted || !settings[cat].enabled || (reducedMotion && cat === "interface"))) {
      return false;
    }
    try {
      const source = ctx.createBufferSource();
      const cueGain = ctx.createGain();
      const scale = reducedMotion ? 0.7 : 1;
      source.buffer = buffer;
      cueGain.gain.value = clampVolume(cue.gain) * scale;
      source.connect(cueGain);

      if (force && (settings.muted || !settings[cat].enabled)) {
        const previewGain = ctx.createGain();
        previewGain.gain.value = clampVolume(settings.masterVolume) * clampVolume(settings[cat].volume);
        cueGain.connect(previewGain);
        previewGain.connect(ctx.destination);
        source.onended = () => {
          try {
            source.disconnect();
            cueGain.disconnect();
            previewGain.disconnect();
          } catch {
            return;
          }
        };
      } else {
        const dest = categoryGains[cat];
        if (!dest) return false;
        cueGain.connect(dest);
        source.onended = () => {
          try {
            source.disconnect();
            cueGain.disconnect();
          } catch {
            return;
          }
        };
      }

      source.start(0);
      return true;
    } catch {
      return false;
    }
  }

  function playCue(category, event, force) {
    const cat = String(category || "");
    const key = String(event || "");
    if (!CATEGORIES.includes(cat)) return false;
    const cue = CUES[cat] && CUES[cat][key];
    if (!cue) return false;
    if (!force && (settings.muted || !settings[cat].enabled || (reducedMotion && cat === "interface"))) {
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

    const cached = decodedBuffers.get(cue.url);
    if (cached) {
      if (scheduleBuffer(ctx, cached, cue, cat, force)) {
        return true;
      }
      return playWithHtmlAudio(cue, cat, force);
    }

    loadCueBuffer(ctx, cue.url)
      .then((buffer) => {
        if (!scheduleBuffer(ctx, buffer, cue, cat, force)) {
          playWithHtmlAudio(cue, cat, force);
        }
      })
      .catch(() => {
        playWithHtmlAudio(cue, cat, force);
      });

    return true;
  }

  function play(category, event) {
    return playCue(category, event, false);
  }

  function getCueUrl(category, event) {
    const cat = String(category || "");
    const key = String(event || "");
    const cue = CUES[cat] && CUES[cat][key];
    return cue ? cue.url : null;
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

  const api = {
    version: "1.0.0",
    storageKey: STORAGE_KEY,
    assetsSource: "uisfx.com/soft",
    categories: CATEGORIES.slice(),
    events: {
      interface: Object.keys(CUES.interface),
      execution: Object.keys(CUES.execution),
      alerts: Object.keys(CUES.alerts),
    },
    cueManifest: CUES,
    getCueManifest,
    getCueUrl,
    get settings() {
      return cloneSettings();
    },
    get reducedMotion() {
      return reducedMotion;
    },
    isSupported() {
      return Boolean(global.AudioContext || global.webkitAudioContext || typeof global.Audio === "function");
    },
    play,
    preview(category) {
      const cat = CATEGORIES.includes(category) ? category : "interface";
      const played = playCue(cat, PREVIEW_EVENT[cat], true);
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
      if (!CATEGORIES.includes(category)) return false;
      settings[category].enabled = Boolean(value);
      persistSettings();
      applyGains();
      return settings[category].enabled;
    },
    setCategoryVolume(category, value) {
      if (!CATEGORIES.includes(category)) return false;
      settings[category].volume = clampVolume(value);
      persistSettings();
      applyGains();
      return settings[category].volume;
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
      if (ctx.state === "suspended") {
        try {
          const resume = ctx.resume();
          if (resume && typeof resume.catch === "function") resume.catch(() => undefined);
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
    const unlock = () => {
      api.unlock();
    };
    try {
      global.addEventListener("pointerdown", unlock, { once: true, passive: true });
      global.addEventListener("keydown", unlock, { once: true });
    } catch {
      return;
    }
  }

  initMotionPreference();
  initUnlockOnGesture();
  global.PumaSound = api;
})(window);
