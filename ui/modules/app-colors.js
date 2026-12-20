const STORAGE_KEY = "puma_canvas_app_colors_v1";
const HEX_COLOR_RE = /^#[0-9a-f]{6}$/i;
const GOLDEN_ANGLE = 137.50776405003785;

const memoryColors = new Map();
let storageLoaded = false;

function readStoredColors() {
  try {
    if (typeof localStorage === "undefined") return null;
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return {};
    const clean = {};
    for (const [k, v] of Object.entries(parsed)) {
      const key = String(k).trim().toLowerCase();
      if (key && typeof v === "string" && HEX_COLOR_RE.test(v.trim())) {
        clean[key] = v.trim().toLowerCase();
      }
    }
    return clean;
  } catch {
    return null;
  }
}

function ensureLoaded() {
  if (storageLoaded) return;
  storageLoaded = true;
  const stored = readStoredColors();
  if (!stored) return;
  for (const [k, v] of Object.entries(stored)) {
    if (!memoryColors.has(k)) memoryColors.set(k, v);
  }
}

function persistColor(key, hex) {
  try {
    if (typeof localStorage === "undefined") return;
    const stored = readStoredColors() || {};
    stored[key] = hex;
    for (const [k, v] of memoryColors.entries()) {
      if (!stored[k]) stored[k] = v;
    }
    localStorage.setItem(STORAGE_KEY, JSON.stringify(stored));
  } catch {
    // Storage may be unavailable or restricted; keep the in-memory map active.
  }
}

function normalizeAppKey(appKey, appMap) {
  const raw = String(appKey ?? "").trim();
  if (!raw) return "";
  const needle = raw.toLowerCase();
  if (appMap && typeof appMap === "object") {
    const entries = Object.entries(appMap);
    for (const [id, entry] of entries) {
      const canonical = id.trim().toLowerCase();
      if (!canonical) continue;
      if (canonical === needle || String(entry?.id ?? "").trim().toLowerCase() === needle) {
        return canonical;
      }
    }
    for (const [id, entry] of entries) {
      const canonical = id.trim().toLowerCase();
      if (!canonical) continue;
      if (String(entry?.name ?? "").trim().toLowerCase() === needle) {
        return canonical;
      }
    }
  }
  return needle;
}

function hexToHue(hex) {
  const value = String(hex ?? "").trim();
  if (!HEX_COLOR_RE.test(value)) return null;
  const r = parseInt(value.slice(1, 3), 16) / 255;
  const g = parseInt(value.slice(3, 5), 16) / 255;
  const b = parseInt(value.slice(5, 7), 16) / 255;
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const delta = max - min;
  if (delta === 0) return 0;
  let hue;
  if (max === r) hue = ((g - b) / delta) % 6;
  else if (max === g) hue = (b - r) / delta + 2;
  else hue = (r - g) / delta + 4;
  return (hue * 60 + 360) % 360;
}

function hslToHex(h, s, l) {
  const hue = ((h % 360) + 360) % 360;
  const sat = s / 100;
  const light = l / 100;
  const c = (1 - Math.abs(2 * light - 1)) * sat;
  const x = c * (1 - Math.abs(((hue / 60) % 2) - 1));
  const m = light - c / 2;
  let r = 0;
  let g = 0;
  let b = 0;
  if (hue < 60) [r, g, b] = [c, x, 0];
  else if (hue < 120) [r, g, b] = [x, c, 0];
  else if (hue < 180) [r, g, b] = [0, c, x];
  else if (hue < 240) [r, g, b] = [0, x, c];
  else if (hue < 300) [r, g, b] = [x, 0, c];
  else [r, g, b] = [c, 0, x];
  const toHex = (ch) => Math.max(0, Math.min(255, Math.round((ch + m) * 255))).toString(16).padStart(2, "0");
  return `#${toHex(r)}${toHex(g)}${toHex(b)}`;
}

function hueDistance(a, b) {
  const diff = Math.abs(a - b) % 360;
  return diff > 180 ? 360 - diff : diff;
}

function nearestHueDistance(candidate, existingHues) {
  let min = 180;
  for (const hue of existingHues) {
    const dist = hueDistance(candidate, hue);
    if (dist < min) min = dist;
  }
  return min;
}

function pickDistinctHue(existingHues) {
  if (!existingHues.length) return Math.random() * 360;

  const minSep = existingHues.length < 10 ? 28 : existingHues.length < 18 ? 18 : 11;
  for (let i = 0; i < 48; i += 1) {
    const candidate = Math.random() * 360;
    if (nearestHueDistance(candidate, existingHues) >= minSep) return candidate;
  }

  // Fallback to golden-angle steps to cover crowded hue wheels evenly.
  const start = existingHues[existingHues.length - 1];
  let bestHue = (start + GOLDEN_ANGLE) % 360;
  let bestDist = nearestHueDistance(bestHue, existingHues);
  for (let step = 1; step <= 60; step += 1) {
    const candidate = (start + step * GOLDEN_ANGLE) % 360;
    const dist = nearestHueDistance(candidate, existingHues);
    if (dist >= minSep) return candidate;
    if (dist > bestDist) {
      bestHue = candidate;
      bestDist = dist;
    }
  }
  return bestHue;
}

export function appColorFor(appKey, appMap) {
  const key = normalizeAppKey(appKey, appMap);
  if (!key) return "";

  ensureLoaded();
  const existing = memoryColors.get(key);
  if (existing) return existing;

  const existingHues = [];
  for (const color of memoryColors.values()) {
    const hue = hexToHue(color);
    if (hue !== null) existingHues.push(hue);
  }

  const hue = pickDistinctHue(existingHues);
  const saturation = 62 + Math.random() * 10;
  const lightness = 44 + Math.random() * 6;
  const hex = hslToHex(hue, saturation, lightness);

  memoryColors.set(key, hex);
  persistColor(key, hex);
  return hex;
}

export const PHONE_SPECTRUM_PALETTE = [
  "#2563eb",
  "#d97706",
  "#dc2626",
  "#059669",
  "#7c3aed",
  "#0891b2",
  "#db2777",
  "#475569",
];

function hashDeviceId(value) {
  const s = String(value ?? "");
  let h = 2166136261;
  for (let i = 0; i < s.length; i += 1) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

export function phoneSpectrumColor(deviceId, orderedDeviceIds = []) {
  const id = String(deviceId ?? "").trim();
  if (Array.isArray(orderedDeviceIds) && orderedDeviceIds.length && id) {
    const idx = orderedDeviceIds.findIndex((entry) => String(entry ?? "").trim() === id);
    if (idx >= 0) {
      return PHONE_SPECTRUM_PALETTE[idx % PHONE_SPECTRUM_PALETTE.length];
    }
  }
  if (!id) return PHONE_SPECTRUM_PALETTE[0];
  return PHONE_SPECTRUM_PALETTE[hashDeviceId(id) % PHONE_SPECTRUM_PALETTE.length];
}
