import { readBlueprintGlyph, renderBlueprintGlyph } from "/modules/blueprint-glyph.js";
// Crisp 16x16 pixel-grid inline SVG UI icons plus the local application artwork registry (package id -> /assets/app-icons).

const ICON_PATHS = {
  overview: '<rect x="1" y="1" width="6" height="6"/><rect x="9" y="1" width="6" height="6"/><rect x="1" y="9" width="6" height="6"/><rect x="9" y="9" width="6" height="6"/>',
  devices: '<path d="M4 1h8v14H4V1zm2 2v8h4V3H6zm1 10v1h2v-1H7z"/>',
  templates: '<path d="M2 1h9l3 3v11H2V1zm2 2v10h8V5h-3V3H4zm2 4h4v1H6V7zm0 3h4v1H6v-1z"/>',
  runs: '<path d="M3 2l10 6-10 6V2zm2 3.3v5.4L9.5 8 5 5.3z"/>',
  catalogue: '<path d="M1 2h6v5H1V2zm8 0h6v5H9V2zM1 9h6v5H1V9zm8 0h6v5H9V9zM3 4v1h2V4H3zm8 0v1h2V4h-2zM3 11v1h2v-1H3zm8 0v1h2v-1h-2z"/>',
  accounts: '<path d="M6 2h4v4H6V2zm-3 8h10v4H3v-4zm2 1v2h6v-2H5z"/>',
  history: '<path d="M7 2h2v5h4v2H7V2zm1-1a7 7 0 1 0 0 14A7 7 0 0 0 8 1zm0 2a5 5 0 1 1 0 10A5 5 0 0 1 8 3z"/>',
  evidence: '<path d="M2 2h12v12H2V2zm2 2v8h8V4H4zm1 5l2-2 2 2 2-3 1 1v3H5V9z"/>',
  ok: '<path d="M2 8l4 4 8-8-1.5-1.5L6 9 3.5 6.5 2 8z"/>',
  error: '<path d="M3 3l10 10M13 3L3 13" stroke="currentColor" stroke-width="2"/>',
  warn: '<path d="M7 2h2v7H7V2zm0 9h2v2H7v-2z"/>',
  unknown: '<path d="M6 3h4v3H8v2H7V5h2V4H6V3zm1 8h2v2H7v-2z"/>',
};

export function icon(name, cls = "pf-icon") {
  const body = ICON_PATHS[name] || ICON_PATHS.unknown;
  return `<svg class="${cls}" viewBox="0 0 16 16" width="16" height="16" fill="currentColor" shape-rendering="crispEdges" aria-hidden="true">${body}</svg>`;
}

const PLATFORM_SVGS = {
  android: (px) =>
    `<svg class="ic-plat-svg ic-plat-svg-android" viewBox="0 0 16 16" width="${px}" height="${px}" fill="none" aria-hidden="true">` +
    `<path d="M5.1 4.2 3.8 2.1M10.9 4.2l1.3-2.1" stroke="#3ddc84" stroke-width="1.3" stroke-linecap="round"/>` +
    `<path d="M2.5 9.1A5.5 5.1 0 0 1 13.5 9.1v.9H2.5v-.9Z" fill="#3ddc84"/>` +
    `<circle cx="5.9" cy="7.2" r="0.85" fill="#0f172a"/>` +
    `<circle cx="10.1" cy="7.2" r="0.85" fill="#0f172a"/>` +
    `<rect x="2.5" y="10.9" width="11" height="2.7" rx="1.2" fill="#3ddc84" opacity="0.82"/>` +
    `</svg>`,
  ios: (px) =>
    `<svg class="ic-plat-svg ic-plat-svg-ios" viewBox="0 0 16 16" width="${px}" height="${px}" fill="currentColor" aria-hidden="true">` +
    `<path d="M10.8 1.2c.06.95-.28 1.88-.84 2.53-.58.68-1.52 1.2-2.44 1.13-.09-.92.34-1.88.88-2.48.59-.66 1.58-1.15 2.4-1.18Z"/>` +
    `<path d="M13.28 11.44c-.26.6-.57 1.15-.94 1.66-.5.7-.91 1.18-1.22 1.44-.48.44-1 .67-1.55.68-.4 0-.88-.11-1.43-.34-.56-.23-1.07-.34-1.54-.34-.49 0-1.02.11-1.58.34-.57.23-1.03.35-1.38.36-.53.02-1.06-.21-1.59-.7-.34-.3-.77-.8-1.28-1.51-.55-.77-1-1.66-1.35-2.68C.95 9.25.75 8.21.75 7.22c0-1.13.28-2.1.84-2.92a4.08 4.08 0 0 1 1.43-1.3 3.92 3.92 0 0 1 1.94-.5c.46 0 1.07.14 1.83.42.75.28 1.23.42 1.44.42.16 0 .7-.17 1.61-.5.86-.3 1.59-.43 2.18-.38 1.61.13 2.82.77 3.62 1.92-1.44.87-2.15 2.09-2.14 3.66.01 1.22.46 2.24 1.33 3.04.4.38.84.67 1.33.88-.11.31-.22.61-.35.9Z" transform="translate(0.5 0.3) scale(0.92)"/>` +
    `</svg>`,
};

/** Crisp inline platform logo markup (default 14x14) for "android" or "ios". */
export function platformLogo(platform, size = 14) {
  const key = String(platform || "").trim().toLowerCase().replace(/^platform\./, "");
  const px = Math.max(10, Math.round(Number(size) || 14));
  if (key === "android" || key === "ios") {
    return PLATFORM_SVGS[key](px);
  }
  return icon("devices", "ic-plat-svg");
}


// ---- Application icon registry -------------------------------------------------------------
// One registry: Android package id or iOS bundle id -> local artwork (/assets/app-icons/registry.json).
// Integration app ids (state.apps[id].package) resolve to that id; a package or bundle id may also be
// passed directly. Platform marks use the same registry. Everything is served locally.
const ICON_BASE = "/assets/app-icons/";
const registry = { packages: {}, appPackage: {}, appNames: {}, loaded: false };

// Non-application glyphs used by the Factorio-style library (kept as inline vector art).
const UI_GLYPHS = {
  book: {
    label: "Blueprint book",
    svg: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4.5 5.5A2.5 2.5 0 0 1 7 3h11.5v15H7a2.5 2.5 0 0 0-2.5 2.5v-15Z" fill="#EFF6FF" stroke="#2563EB" stroke-width="1.6"/><path d="M4.5 18.5A2 2 0 0 1 6.5 16.5H19" fill="none" stroke="#2563EB" stroke-width="1.6"/><path d="M8.5 7.5h6M8.5 11h4.5" stroke="#1D4ED8" stroke-width="1.5" stroke-linecap="round"/></svg>`,
  },
  blueprint: {
    label: "Blueprint",
    svg: `<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3.5" y="3.5" width="17" height="17" rx="3.5" fill="#EFF6FF" stroke="#2563EB" stroke-width="1.6"/><path d="M8 8h3v3H8zm5 0h3v3h-3zM8 13h3v3H8zm5 0h3v3h-3z" fill="#2563EB"/></svg>`,
  },
};

/** Load the local package->artwork registry once (safe to call repeatedly). */
export async function loadAppIconRegistry() {
  if (registry.loaded) return registry;
  try {
    const res = await fetch(`${ICON_BASE}registry.json`, { cache: "no-cache" });
    if (res.ok) {
      const data = await res.json();
      registry.packages = data.packages || {};
    }
  } catch { /* offline/local failure: every app falls back to the generic badge */ }
  registry.loaded = true;
  return registry;
}

/** Teach the registry the integration app id -> package or bundle id mapping (from bootstrap action_apps). */
export function setAppPackages(apps = {}) {
  registry.appPackage = {};
  registry.appNames = {};
  for (const [aid, def] of Object.entries(apps || {})) {
    if (def?.package) {
      registry.appPackage[aid] = def.package;
      registry.appNames[aid] = def.name || aid;
    }
  }
}

function escAttr(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]
  ));
}

function resolvePackage(id) {
  const key = String(id || "").trim();
  if (!key) return "";
  if (registry.packages[key]) return key;
  return registry.appPackage[key] || "";
}

/** Package metadata for an integration app id or package id ({} when unmapped). */
export function appIconInfo(id) {
  const pkg = resolvePackage(id);
  const entry = pkg ? registry.packages[pkg] : null;
  return entry ? { package: pkg, name: entry.name, url: ICON_BASE + entry.file, scale: entry.artwork_scale } : {};
}

/** Icons the operator may pick for blueprints/books: every registered app plus the two glyphs. */
export function libraryIconOptions() {
  const seen = new Set();
  const seenLabels = new Set();
  const out = [];
  for (const [aid, pkg] of Object.entries(registry.appPackage)) {
    const entry = registry.packages[pkg];
    if (!seen.has(pkg)) {
      seen.add(pkg);
      let label = entry?.name || registry.appNames[aid];
      if (seenLabels.has(label)) label = `${label} · ${String(aid).startsWith("ios_") ? "iOS" : "Android"}`;
      seenLabels.add(label);
      out.push({ id: aid, label });
    }
  }
  out.sort((a, b) => a.label.localeCompare(b.label));
  return [...out, { id: "blueprint", label: UI_GLYPHS.blueprint.label }, { id: "book", label: UI_GLYPHS.book.label }];
}

const _PKG_NOISE = new Set([
  "com", "org", "net", "io", "app", "android", "mobile", "google",
  "me", "uk", "nl", "de", "fr", "co", "client",
  "ios", "apple", "sec", "samsung", "miui", "huawei", "xiaomi",
]);
const _SINGLE_WORD_MONOGRAMS = {
  file: "FL",
  files: "FL",
  firefox: "FX",
  contacts: "CT",
  contact: "CT",
  clock: "CK",
  compass: "CP",
  copilot: "CL",
  coinbase: "CB",
  calendar: "CA",
  calculator: "CC",
  camera: "CM",
  chrome: "CH",
  messages: "MS",
  message: "MS",
  mail: "ML",
  maps: "MP",
  music: "MU",
  notes: "NT",
  photos: "PH",
  phone: "PN",
  podcasts: "PD",
  reminders: "RM",
  safari: "SF",
  settings: "ST",
  shortcuts: "SC",
  signal: "SG",
  telegram: "TG",
  whatsapp: "WA",
  youtube: "YT",
  weather: "WT",
  wallet: "WL",
};
const _MONOGRAM_PALETTES = [
  ["#eef2ff", "#3730a3", "#c7d2fe"],
  ["#ecfeff", "#155e75", "#a5f3fc"],
  ["#ecfdf5", "#065f46", "#a7f3d0"],
  ["#fef3c7", "#92400e", "#fde68a"],
  ["#fce7f3", "#9d174d", "#fbcfe8"],
  ["#f3e8ff", "#6b21a8", "#e9d5ff"],
  ["#f1f5f9", "#334155", "#cbd5e1"],
  ["#fff1f2", "#9f1239", "#fecdd3"],
];

function _avoidCo(code, fallbackSource = "") {
  const up = String(code || "").toUpperCase();
  if (up !== "CO") return up || "AP";
  const cleaned = String(fallbackSource || "").replace(/[^a-zA-Z0-9]/g, "");
  const tail = cleaned.slice(2);
  const alt = tail.match(/[bcdfghjklmnpqrstvwxyz0-9]/i)?.[0] || tail.match(/[a-np-z0-9]/i)?.[0] || "";
  return alt ? `C${alt}`.toUpperCase() : "C·";
}

function _singleWordMonogram(word) {
  const clean = String(word || "").replace(/[^a-zA-Z0-9]/g, "");
  if (!clean) return "AP";
  const lower = clean.toLowerCase();
  if (_SINGLE_WORD_MONOGRAMS[lower]) return _SINGLE_WORD_MONOGRAMS[lower];
  const camel = clean.match(/[A-Z]?[a-z]+|[A-Z]+(?=[A-Z]|$)|[0-9]+/g) || [];
  if (camel.length >= 2) {
    const meaningfulCamel = camel.filter((p) => !_PKG_NOISE.has(p.toLowerCase()));
    const src = meaningfulCamel.length ? meaningfulCamel : camel;
    if (src.length >= 2) {
      return _avoidCo(`${src[0][0]}${src[1][0]}`, src.join(""));
    }
    if (src.length === 1 && src[0].toLowerCase() !== lower) {
      return _singleWordMonogram(src[0]);
    }
  }
  if (clean.length === 1) return `${clean}·`.toUpperCase();
  if (clean.length >= 3 && lower.startsWith("co")) {
    return _avoidCo("CO", clean);
  }
  return _avoidCo(clean.slice(0, 2), clean);
}

function inferAppMonogram(id, label = "") {
  const lbl = String(label || "").trim();
  const isHumanLabel = lbl && !/^[a-z0-9_]+(\.[a-z0-9_]+)+$/i.test(lbl);
  if (isHumanLabel) {
    const words = lbl.replace(/\.com$/i, "").split(/[^a-zA-Z0-9]+/).filter(Boolean);
    const meaningfulWords = words.filter((w) => !["ios", "android"].includes(w.toLowerCase()));
    const wSrc = meaningfulWords.length ? meaningfulWords : words;
    if (wSrc.length >= 2) {
      return _avoidCo(`${wSrc[0][0]}${wSrc[1][0]}`, wSrc.join(""));
    }
    if (wSrc.length === 1) {
      return _singleWordMonogram(wSrc[0]);
    }
  }
  const parts = String(id || lbl || "").split(/[._-]+/).filter(Boolean);
  const meaningful = parts.filter((p) => !_PKG_NOISE.has(p.toLowerCase()));
  const src = meaningful.length ? meaningful : parts;
  if (src.length >= 2) {
    return _avoidCo(`${src[0][0]}${src[1][0]}`, src.join(""));
  }
  if (src.length === 1) {
    return _singleWordMonogram(src[0]);
  }
  return "AP";
}

function monogramPalette(seed) {
  let h = 0;
  for (let i = 0; i < seed.length; i++) h = ((h * 31) + seed.charCodeAt(i)) >>> 0;
  return _MONOGRAM_PALETTES[h % _MONOGRAM_PALETTES.length];
}

// Original Canvas pictograms. These identify a purpose, not a publisher.
const PURPOSE_PATH = {
  browser: '<circle cx="8" cy="8" r="5"/><ellipse cx="8" cy="8" rx="2.2" ry="5"/><path d="M3 8h10"/>',
  conversation: '<path d="M3 4h8v5H6l-3 2V4Zm4 7h3l3 2V6h-1"/>',
  directions: '<path d="M3 12l3-5 3 3 4-6m-4 0h4v4"/><circle cx="3" cy="12" r="1"/>',
  files: '<path d="M3 4h4l1 2h5v6H3Z"/><path d="M5 9h6"/>',
  camera: '<path d="M3 5h3l1-2h2l1 2h3v7H3Z"/><circle cx="8" cy="8.5" r="2"/>',
};
const PURPOSE_APPS = new Map(Object.entries({
  google_chrome: "browser", firefox: "browser", opera: "browser", duckduckgo: "browser", ios_safari: "browser",
  whatsapp: "conversation", ios_whatsapp: "conversation", telegram: "conversation", ios_telegram: "conversation",
  messenger: "conversation", ios_messages: "conversation", discord: "conversation", slack: "conversation",
  google_maps: "directions", ios_apple_maps: "directions", files_by_google: "files",
  google_camera: "camera", open_camera: "camera",
}));

/**
 * The single renderer for application artwork. `id` is an integration app id (e.g. "firefox" or
 * "ios_safari"), a package id, or a bundle id. Same artwork, same aspect ratio (object-fit: contain) on every surface; unmapped
 * applications get one consistent initials badge.
 */
export function appLogo(id, size = 16, label = "") {
  const key = String(id || "").trim();
  const px = Math.max(10, Math.round(Number(size) || 16));
  const custom = readBlueprintGlyph(key);
  if (custom) return renderBlueprintGlyph(custom, px);
  const glyph = UI_GLYPHS[key];
  if (glyph) {
    return `<span class="ic-app-logo" style="width:${px}px;height:${px}px" title="${escAttr(glyph.label)}">${glyph.svg}</span>`;
  }
  const info = appIconInfo(key);
  if (info.url) {
    const scale = Number(info.scale) || 1;
    return `<span class="ic-app-logo ic-app-artwork" data-app-icon="${escAttr(info.package)}" data-app-id="${escAttr(key)}" style="width:${px}px;height:${px}px;--ic-artwork-scale:${scale}" title="${escAttr(label || info.name)}">` +
      `<img src="${info.url}" alt="" width="${px}" height="${px}" draggable="false" decoding="async"></span>`;
  }
  const pkg = resolvePackage(key) || key;
  const integrationId = Object.keys(registry.appPackage).find(id => registry.appPackage[id] === pkg);
  const purpose = PURPOSE_APPS.get(key) || PURPOSE_APPS.get(integrationId);
  if (purpose) {
    const [bg, fg, bd] = monogramPalette(pkg);
    return `<span class="ic-app-logo ic-app-logo-fallback" data-app-icon="canvas-purpose" data-purpose="${purpose}" data-app-id="${escAttr(key)}" style="width:${px}px;height:${px}px;background:${bg};color:${fg};border:1px solid ${bd}" title="${escAttr(label || registry.appNames[integrationId] || key)}"><svg aria-hidden="true" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round">${PURPOSE_PATH[purpose]}</svg></span>`;
  }
  if (key === "platform.android" || key === "platform.ios") {
    const plat = key === "platform.ios" ? "ios" : "android";
    const platTitle = label || (plat === "ios" ? "iOS" : "Android");
    return `<span class="ic-app-logo ic-platform-logo" data-app-icon="${escAttr(key)}" data-app-id="${escAttr(key)}" style="width:${px}px;height:${px}px" title="${escAttr(platTitle)}">${platformLogo(plat, px)}</span>`;
  }
  const letters = inferAppMonogram(key, label);
  const [bg, fg, bd] = monogramPalette(String(resolvePackage(key) || key || label || letters));
  return `<span class="ic-app-logo ic-app-logo-fallback" data-app-icon="generic" data-app-id="${escAttr(key)}" style="width:${px}px;height:${px}px;background:${bg};color:${fg};border:1px solid ${bd}" title="${escAttr(label || key)}">${letters}</span>`;
}

export function inferUniqueAppIcons(appIds = []) {
  const out = [];
  const seenPkg = new Set();
  for (const raw of appIds) {
    const aid = String(raw || "").trim();
    if (!aid || aid === "blueprint") continue;
    // Deduplicate by Android package so two ids for one app never take two slots.
    const pkg = resolvePackage(aid) || aid;
    if (seenPkg.has(pkg)) continue;
    seenPkg.add(pkg);
    out.push(aid);
    if (out.length >= 4) break;
  }
  return out.length ? out : ["blueprint"];
}

export function renderIconSlotGrid(icons = [], { isBook = false, compact = false } = {}) {
  const list = (Array.isArray(icons) && icons.length ? icons : [isBook ? "book" : "blueprint"]).slice(0, 4);
  const count = list.length;
  const logoSize = compact ? (count === 1 ? 16 : 12) : (count === 1 ? 24 : 14);
  const itemsHtml = list.map((id) => appLogo(id, logoSize, registry.appNames[id] || "")).join("");
  const bookFoot = isBook
    ? `<span class="ic-book-glyph" aria-hidden="true"><svg viewBox="0 0 16 12" width="12" height="10" fill="none" stroke="currentColor" stroke-width="1.4"><path d="M1.5 2.2C3.5 1.5 6 1.8 8 3c2-1.2 4.5-1.5 6.5-.8v7.6c-2-.7-4.5-.4-6.5.8-2-1.2-4.5-1.5-6.5-.8V2.2Z"/><path d="M8 3v7.6"/></svg></span>`
    : "";
  return `<span class="ic-icon-well ${isBook ? "ic-icon-well-book" : "ic-icon-well-bp"}${compact ? " ic-icon-well-compact" : ""} ic-icon-count-${count}">${itemsHtml}${bookFoot}</span>`;
}
