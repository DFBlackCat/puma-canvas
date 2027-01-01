import { esc as defaultEsc } from "/modules/text.js";
import { appLogo } from "/icons.js";

const TABS = [
  { id: "library", label: "Library" },
  { id: "collections", label: "Collections" },
  { id: "datasets", label: "Datasets & Packs" },
];

const SORT_OPTIONS = [
  { id: "recent_desc", label: "Recently used" },
  { id: "title_asc", label: "Name A–Z" },
  { id: "title_desc", label: "Name Z–A" },
  { id: "compat_asc", label: "Readiness" },
];

const KIND_FILTERS = [
  { id: "all", label: "All types" },
  { id: "scenario", label: "Scenarios" },
  { id: "blueprint", label: "Blueprints" },
  { id: "dataset", label: "Datasets & Packs" },
];

const GENERATOR_PRESETS = [
  {
    id: "two_person_chat",
    label: "Two-person chat",
    description: "Fictional dialogue between two contacts with notes and sample media.",
    theme: "harbour bench kit check",
    applications: ["settings", "google_chrome"],
    sizes: {
      small: { message_count: 8, media_count: 2, document_count: 2, video_count: 0, relative_timeline_hours: 4 },
      medium: { message_count: 24, media_count: 4, document_count: 3, video_count: 1, relative_timeline_hours: 12 },
      large: { message_count: 60, media_count: 8, document_count: 6, video_count: 2, relative_timeline_hours: 48 },
    },
  },
  {
    id: "web_media_pack",
    label: "Web & media dataset",
    description: "Offline HTML brief, synthetic PNG images, AVI clip, and working notes.",
    theme: "north locker inventory",
    applications: ["settings", "google_chrome", "open_camera"],
    sizes: {
      small: { message_count: 6, media_count: 4, document_count: 2, video_count: 1, relative_timeline_hours: 6 },
      medium: { message_count: 16, media_count: 8, document_count: 5, video_count: 2, relative_timeline_hours: 24 },
      large: { message_count: 36, media_count: 16, document_count: 10, video_count: 4, relative_timeline_hours: 72 },
    },
  },
  {
    id: "quick_smoke_pack",
    label: "Quick smoke dataset",
    description: "Minimal deterministic dataset for fast checks and dry-run attachment.",
    theme: "morning route sheet",
    applications: ["settings", "google_chrome"],
    sizes: {
      small: { message_count: 4, media_count: 1, document_count: 1, video_count: 0, relative_timeline_hours: 2 },
      medium: { message_count: 10, media_count: 2, document_count: 2, video_count: 0, relative_timeline_hours: 6 },
      large: { message_count: 20, media_count: 4, document_count: 4, video_count: 1, relative_timeline_hours: 12 },
    },
  },
];

const ALLOWED_APPS = [
  { id: "settings", label: "Settings (brightness)" },
  { id: "google_chrome", label: "Google Chrome (offline brief)" },
  { id: "open_camera", label: "Open Camera (photo fixture)" },
];

const ALLOWED_RELATIONS = ["colleague", "neighbour", "friend", "contact", "household"];

const IMPORT_KINDS = [
  { id: "auto", label: "Auto-detect" },
  { id: "csv", label: "CSV (.csv)" },
  { id: "json", label: "JSON (.json)" },
  { id: "jsonl", label: "JSONL (.jsonl / .ndjson)" },
  { id: "text", label: "Plain text (.txt / .md)" },
  { id: "media", label: "Media file or folder" },
];

const TEXT_UPLOAD_EXTS = new Set([".csv", ".json", ".jsonl", ".ndjson", ".txt", ".md", ".log", ".tsv", ".xml"]);
const MEDIA_UPLOAD_EXTS = new Set([
  ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg",
  ".mp4", ".mov", ".avi", ".mkv", ".wav", ".mp3", ".ogg", ".m4a", ".pdf",
]);
const MAX_TEXT_BYTES = 20 * 1024 * 1024;
const MAX_MEDIA_BYTES = 100 * 1024 * 1024;
const MAX_BODY_RAW_WARN_BYTES = 96 * 1024 * 1024;

const SAFE_PNG_DATA_URI_RE = /^data:image\/png;base64,[A-Za-z0-9+/=]+$/;
const SAFE_PREVIEW_URL_RE = /^\/api\/synthetic-studio\/preview\/[A-Za-z0-9_-]+\/(?:preview\.html|case_brief\.html)$/;
const SAFE_DOWNLOAD_URL_RE = /^\/api\/synthetic-studio\/(?:bundles|imports)\/[A-Za-z0-9_-]+\/download$/;

const BUILTIN_DEFAULT_CONFIG = {
  seed: 42,
  conversation_theme: "harbour bench kit check",
  message_count: 8,
  media_count: 2,
  document_count: 2,
  video_count: 0,
  relative_timeline_hours: 4,
  base_utc: "2026-06-15T09:00:00Z",
  host_port: 18990,
  brightness_pct: 55,
  chrome_tab_index: 1,
  applications: ["settings", "google_chrome"],
  target_devices: [
    {
      role_id: "device_a",
      label: "Primary Test Device (Android 15 AVD)",
      platform: "android",
      persona_slot: "alice",
      serial: "",
    },
  ],
  role_bindings: { device_a: "" },
  participants: [
    {
      persona_id: "p_01",
      blueprint_slot: "alice",
      display_name: "Alice Alder",
      handle: "@alice.alder.s42",
      role_label: "alice_primary",
      bio: "Fictional primary participant.",
      tags: ["synthetic", "alice"],
      phone_number: "07700 900101",
      email: "alice.alder.01@northgate-supplies.example",
      organisation: "Northgate Example Supplies Ltd",
      address: { line1: "1 Example Quay", town: "Brackenbridge", postcode: "ZZ99 1AA", country: "United Kingdom (Fictional)" },
      vault_reference: null,
      synthetic: true,
    },
    {
      persona_id: "p_02",
      blueprint_slot: "bob",
      display_name: "Bob Bramwell",
      handle: "@bob.bramwell.s42",
      role_label: "bob_primary",
      bio: "Fictional secondary participant.",
      tags: ["synthetic", "bob"],
      phone_number: "07700 900102",
      email: "bob.bramwell.02@severn-quay.example",
      organisation: "Severn Quay Mock Studio",
      address: { line1: "2 Fiction Lane", town: "Westford", postcode: "ZZ99 2BB", country: "United Kingdom (Fictional)" },
      vault_reference: null,
      synthetic: true,
    },
  ],
  relationships: [
    {
      edge_id: "edge_01",
      source_id: "p_01",
      target_id: "p_02",
      relation_type: "colleague",
      established_offset_s: -86400,
      notes: "Fictional workplace contact.",
      synthetic: true,
    },
  ],
  synthetic: true,
};

/* ---- Inline UI Icons (Offline SVG, zero CDNs) ---- */
const UI_SVG = {
  search: `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><circle cx="7" cy="7" r="4.5"/><path d="M10.5 10.5 14 14"/></svg>`,
  menu: `<svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><path d="M2.5 4h11M2.5 8h11M2.5 12h11"/></svg>`,
  chevronLeft: `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9.5 3.5 5 8l4.5 4.5"/></svg>`,
  chevronRight: `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6.5 3.5 11 8l-4.5 4.5"/></svg>`,
  grid: `<svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><rect x="2.2" y="2.2" width="4.6" height="4.6" rx="0.8"/><rect x="9.2" y="2.2" width="4.6" height="4.6" rx="0.8"/><rect x="2.2" y="9.2" width="4.6" height="4.6" rx="0.8"/><rect x="9.2" y="9.2" width="4.6" height="4.6" rx="0.8"/></svg>`,
  more: `<svg viewBox="0 0 16 16" width="14" height="14" fill="currentColor" aria-hidden="true"><circle cx="8" cy="3.2" r="1.25"/><circle cx="8" cy="8" r="1.25"/><circle cx="8" cy="12.8" r="1.25"/></svg>`,
  phone: `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><rect x="4" y="1.5" width="8" height="13" rx="1.6"/><path d="M6.8 12.2h2.4" stroke-linecap="round"/></svg>`,
  table: `<svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.4" aria-hidden="true"><rect x="2" y="2.5" width="12" height="11" rx="1.5"/><path d="M2 6h12M2 9.8h12M6.2 6v7.5"/></svg>`,
  download: `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 2.5v7.5M5 7.5 8 10.5l3-3M2.8 12.8h10.4"/></svg>`,
  play: `<svg viewBox="0 0 12 12" width="11" height="11" fill="currentColor" aria-hidden="true"><path d="M2.5 1.8 10.2 6 2.5 10.2Z"/></svg>`,
};

function cloneJson(value) {
  return JSON.parse(JSON.stringify(value));
}

function safeId(raw) {
  return String(raw || "item").replace(/[^A-Za-z0-9_-]/g, "_").slice(0, 64);
}

function safePreviewUrl(raw) {
  const s = String(raw || "").trim();
  return SAFE_PREVIEW_URL_RE.test(s) ? s : "";
}

function safeDownloadUrl(raw) {
  const s = String(raw || "").trim();
  return SAFE_DOWNLOAD_URL_RE.test(s) ? s : "";
}

function safePngUri(raw) {
  const s = String(raw || "").trim();
  return SAFE_PNG_DATA_URI_RE.test(s) ? s : "";
}

function plural(count, singular, pluralWord = `${singular}s`) {
  const n = Number(count || 0);
  return `${n} ${n === 1 ? singular : pluralWord}`;
}

function formatBytes(bytes) {
  const n = Number(bytes || 0);
  if (!Number.isFinite(n) || n < 0) return "0 B";
  if (n < 1024) return `${Math.round(n)} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KiB`;
  return `${(n / (1024 * 1024)).toFixed(2)} MiB`;
}

function formatDateShort(iso) {
  const raw = String(iso || "").trim();
  if (!raw) return "Never";
  const dt = new Date(raw);
  if (Number.isNaN(dt.getTime())) return raw.replace("T", " ").slice(0, 16);
  return dt.toLocaleString("en-GB", {
    year: "numeric",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

function formatRelativeOrDate(iso) {
  const raw = String(iso || "").trim();
  if (!raw) return "—";
  return formatDateShort(raw);
}

function fileExt(name) {
  const s = String(name || "");
  const idx = s.lastIndexOf(".");
  return idx >= 0 ? s.slice(idx).toLowerCase() : "";
}

function uploadLimitForFile(name) {
  const ext = fileExt(name);
  if (TEXT_UPLOAD_EXTS.has(ext)) return { allowed: true, category: "Text", limit: MAX_TEXT_BYTES };
  if (MEDIA_UPLOAD_EXTS.has(ext)) return { allowed: true, category: "Media", limit: MAX_MEDIA_BYTES };
  return { allowed: false, category: "Unsupported", limit: 0 };
}

function readFileAsBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error(`Could not read ${file.name}.`));
    reader.onload = () => {
      const buf = reader.result;
      if (!(buf instanceof ArrayBuffer)) {
        reject(new Error(`Unexpected file read result for ${file.name}.`));
        return;
      }
      const bytes = new Uint8Array(buf);
      const chunks = [];
      const chunkSize = 0x4000;
      for (let i = 0; i < bytes.length; i += chunkSize) {
        chunks.push(String.fromCharCode(...bytes.subarray(i, i + chunkSize)));
      }
      resolve(btoa(chunks.join("")));
    };
    reader.readAsArrayBuffer(file);
  });
}

function resolveThemeFromEnv(stateObj) {
  const attr = typeof document !== "undefined" ? document.documentElement?.dataset?.theme : "";
  if (attr === "dark" || attr === "light") return attr;
  const eff = String(stateObj?.effectiveTheme || "").toLowerCase();
  if (eff === "dark" || eff === "light") return eff;
  const pref = String(stateObj?.appearance || "").toLowerCase();
  if (pref === "dark" || pref === "light") return pref;
  try {
    return window.matchMedia?.("(prefers-color-scheme: dark)")?.matches ? "dark" : "light";
  } catch {
    return "light";
  }
}

const APP_DISPLAY_NAMES = {
  whatsapp: "WhatsApp",
  ios_whatsapp: "WhatsApp",
  whatsapp_business: "WhatsApp Business",
  google_chrome: "Chrome",
  chrome: "Chrome",
  google_maps: "Maps",
  ios_apple_maps: "Apple Maps",
  gmail: "Gmail",
  youtube: "YouTube",
  duckduckgo: "DuckDuckGo",
  teleguard: "TeleGuard",
  open_camera: "Open Camera",
  google_camera: "Camera",
  settings: "Settings",
  ios_settings: "Settings",
  ios_safari: "Safari",
  ios_messages: "Messages",
  ios_contacts: "Contacts",
  ios_calendar: "Calendar",
  ios_reminders: "Reminders",
};

function humanAppLabel(appId) {
  const raw = String(appId || "").trim();
  if (!raw) return "";
  const lower = raw.toLowerCase();
  if (APP_DISPLAY_NAMES[lower]) return APP_DISPLAY_NAMES[lower];
  return raw
    .replace(/^ios_/, "")
    .replace(/[_-]+/g, " ")
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

function truthifyItemDescription(item, graph) {
  const raw = String(item?.description || "").trim();
  if (!raw) return formatCardSubtitle(item);
  if (item?.kind === "scenario" && graph && graph.lanes.length > 0 && /across \d+ role\(s\)\.$/.test(raw)) {
    return raw.replace(/across \d+ role\(s\)\.$/, `across ${plural(graph.lanes.length, "role")}.`);
  }
  return raw;
}

function truncateText(str, maxLen) {
  const s = String(str || "").trim();
  if (s.length <= maxLen) return s;
  return `${s.slice(0, Math.max(1, maxLen - 1)).trimEnd()}…`;
}

function wrapSvgText(text, maxChars = 13, maxLines = 2) {
  const clean = String(text || "").replace(/\s+/g, " ").trim();
  if (!clean) return [""];
  if (clean.length <= maxChars) return [clean];
  const words = clean.split(" ");
  const lines = [];
  let cur = "";
  for (const w of words) {
    const candidate = cur ? `${cur} ${w}` : w;
    if (candidate.length <= maxChars) {
      cur = candidate;
    } else if (!cur) {
      lines.push(truncateText(w, maxChars));
      cur = "";
    } else {
      lines.push(cur);
      cur = w;
    }
    if (lines.length === maxLines) break;
  }
  if (lines.length < maxLines && cur) {
    lines.push(cur);
  }
  const used = lines.join(" ").replace(/…$/, "");
  if (lines.length === maxLines && clean.length > used.length) {
    lines[maxLines - 1] = truncateText(lines[maxLines - 1], maxChars);
  }
  return lines.slice(0, maxLines).map((ln) => truncateText(ln, maxChars));
}

function roleBadgeLetter(label, idx = 0) {
  const clean = String(label || "").trim();
  if (/^sender/i.test(clean)) return "S";
  if (/^receiver|^recipient/i.test(clean)) return "R";
  const m = clean.match(/[A-Za-z0-9]/);
  if (m) return m[0].toUpperCase();
  return String.fromCharCode(65 + (idx % 26));
}

const LONG_HEX_ID_RE = /^[0-9a-f]{21,}$/i;
const PREFIXED_HEX_ID_RE = /^(?:device|role)[_-]([0-9a-f]{21,})$/i;

function extractLongHexId(raw) {
  const s = String(raw || "").trim();
  if (LONG_HEX_ID_RE.test(s)) return s;
  const m = s.match(PREFIXED_HEX_ID_RE);
  return m ? m[1] : "";
}

function isLongHexId(raw) {
  return Boolean(extractLongHexId(raw));
}

function compactHexId(raw) {
  const hex = extractLongHexId(raw) || String(raw || "").trim();
  if (hex.length <= 14) return hex;
  return `${hex.slice(0, 8)}…${hex.slice(-4)}`;
}

function findDeviceAlias(rawId, devices) {
  const raw = String(rawId || "").trim();
  if (!raw || !Array.isArray(devices) || !devices.length) return "";
  const hex = extractLongHexId(raw);
  const needles = new Set([raw.toLowerCase()]);
  if (hex) needles.add(hex.toLowerCase());
  for (const d of devices) {
    if (!d || typeof d !== "object") continue;
    const keys = [d.id, d.device_id, d.serial, d.adb_serial, d.udid, d.hardware_id];
    const matched = keys.some((k) => {
      const ks = String(k || "").trim().toLowerCase();
      return ks && needles.has(ks);
    });
    if (!matched) continue;
    for (const c of [d.friendly_name, d.display_name, d.alias, d.name, d.label, d.model]) {
      const name = String(c || "").trim();
      if (name && !isLongHexId(name)) return name;
    }
  }
  return "";
}

function shortSvgRoleLabel(label, maxChars) {
  const clean = String(label || "").trim();
  if (!clean) return "";
  const lower = clean.toLowerCase();
  if (lower === "browser phone" || lower === "browser device") return "Browser";
  if (lower === "mailbox phone" || lower === "mailbox device") return "Mailbox";
  if (lower === "primary phone" || lower === "primary device") return "Primary";
  if (lower === "secondary phone" || lower === "secondary device") return "Secondary";
  if (lower === "sender phone" || lower === "sender device") return "Sender";
  if (lower === "receiver phone" || lower === "receiver device") return "Receiver";
  if (lower === "recipient phone" || lower === "recipient device") return "Recipient";
  if (/^[a-z]{3,10}\s+(?:phone|device)$/i.test(clean)) {
    return clean.replace(/\s+(?:phone|device)$/i, "");
  }
  return truncateText(clean, maxChars);
}

function formatShortRunLabel(runId) {
  const raw = String(runId || "").trim();
  if (!raw) return "Run";
  const m = raw.match(/^(?:srun|run)-([A-Za-z0-9]+)/i);
  if (m) return `Run ${m[1].slice(0, 6)}`;
  if (isLongHexId(raw)) return `Run ${raw.slice(0, 6)}`;
  if (raw.length > 14) return `Run ${raw.slice(0, 6)}…`;
  return raw;
}

function prettyRoleLabel(raw, idx = 0) {
  const s = String(raw || "").trim();
  if (!s) return idx === 0 ? "Primary" : `Device ${idx + 1}`;
  if (isLongHexId(s)) return s;
  if (/^role:/i.test(s)) {
    const body = s.replace(/^role:/i, "").trim();
    const phoneMatch = body.match(/^(?:phone|device)[_-]?([a-z0-9]+)$/i);
    if (phoneMatch) {
      const token = phoneMatch[1];
      const formatted = token.length === 1 ? token.toUpperCase() : token.replace(/^./, (ch) => ch.toUpperCase());
      return `Phone role ${formatted}`;
    }
    const cleaned = body.replace(/[_-]+/g, " ").replace(/\b\w/g, (ch) => ch.toUpperCase());
    return cleaned ? `Phone role ${cleaned}` : (idx === 0 ? "Primary" : `Device ${idx + 1}`);
  }
  if (/^[a-z0-9_]+$/.test(s)) {
    return s
      .replace(/^role_/, "Device ")
      .replace(/^device_/, "Device ")
      .replace(/[_-]+/g, " ")
      .replace(/\b\w/g, (ch) => ch.toUpperCase());
  }
  return s;
}

function friendlyRoleLabel(roleOrId, devices = [], idx = 0, { maxSvgChars = 11 } = {}) {
  const isObj = roleOrId && typeof roleOrId === "object";
  const rawId = isObj
    ? String(roleOrId.id || roleOrId.role_id || roleOrId.device_id || "").trim()
    : String(roleOrId || "").trim();
  const rawLabel = isObj
    ? String(roleOrId.label || roleOrId.name || rawId).trim()
    : rawId;

  const alias = findDeviceAlias(rawId, devices) || (rawLabel && rawLabel !== rawId ? findDeviceAlias(rawLabel, devices) : "");
  if (alias) {
    return {
      label: alias,
      svgLabel: shortSvgRoleLabel(alias, maxSvgChars),
      title: rawId && rawId.toLowerCase() !== alias.toLowerCase() ? `${alias} (${rawId})` : alias,
      isHex: false,
      badge: roleBadgeLetter(alias, idx),
    };
  }

  const labelHex = extractLongHexId(rawLabel);
  const idHex = extractLongHexId(rawId);
  const candidateHex = labelHex || (rawLabel === rawId ? idHex : "");
  if (rawLabel && !candidateHex) {
    const pretty = prettyRoleLabel(rawLabel, idx);
    const hideRawRoleToken = /^role:/i.test(rawId);
    return {
      label: pretty,
      svgLabel: shortSvgRoleLabel(pretty, maxSvgChars),
      title: rawId && !hideRawRoleToken && rawId.toLowerCase() !== pretty.toLowerCase() ? `${pretty} (${rawId})` : pretty,
      isHex: false,
      badge: roleBadgeLetter(pretty, idx),
    };
  }

  if (candidateHex || idHex) {
    const fullHex = candidateHex || idHex;
    const compact = compactHexId(fullHex);
    return {
      label: compact,
      svgLabel: compact,
      title: rawId && rawId !== fullHex ? `${fullHex} (${rawId})` : fullHex,
      isHex: true,
      badge: fullHex.slice(0, 1).toUpperCase(),
    };
  }

  const fallback = prettyRoleLabel("", idx);
  return {
    label: fallback,
    svgLabel: shortSvgRoleLabel(fallback, maxSvgChars),
    title: fallback,
    isHex: false,
    badge: roleBadgeLetter(fallback, idx),
  };
}

function renderItemIcon(item, size = 24) {
  if (item?.kind === "dataset") {
    const cls = item.content_origin === "user_supplied" ? "is-dataset-user" : "is-dataset-gen";
    return `<span class="lib-item-icon ${cls}" style="width:${size}px;height:${size}px" aria-hidden="true">${UI_SVG.table}</span>`;
  }
  const apps = Array.isArray(item?.required_apps) ? item.required_apps.filter(Boolean) : [];
  if (apps.length) {
    return `<span class="lib-item-icon is-app" style="width:${size}px;height:${size}px">${appLogo(apps[0], size, humanAppLabel(apps[0]))}</span>`;
  }
  if (item?.kind === "blueprint") {
    return `<span class="lib-item-icon is-app" style="width:${size}px;height:${size}px">${appLogo("blueprint", size, "Blueprint")}</span>`;
  }
  return `<span class="lib-item-icon is-scenario" style="width:${size}px;height:${size}px" aria-hidden="true">${UI_SVG.grid}</span>`;
}

function renderHeroBannerPatternSvg(item) {
  const seedStr = String(item?.item_key || item?.title || "puma");
  let hash = 0;
  for (let i = 0; i < seedStr.length; i++) hash = ((hash * 31) + seedStr.charCodeAt(i)) >>> 0;
  const xOff = (hash % 180);
  return `<svg viewBox="0 0 1200 180" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
    <g stroke="currentColor" stroke-width="1" opacity="0.14" fill="none">
      <line x1="${80 + xOff}" y1="0" x2="${260 + xOff}" y2="180"/>
      <line x1="${280 + xOff}" y1="0" x2="${460 + xOff}" y2="180"/>
      <line x1="${680 + xOff * 0.5}" y1="0" x2="${860 + xOff * 0.5}" y2="180"/>
      <circle cx="${960 - xOff * 0.4}" cy="64" r="72"/>
      <circle cx="${960 - xOff * 0.4}" cy="64" r="36"/>
      <rect x="${42 + xOff * 0.3}" y="30" width="90" height="44" rx="8"/>
      <rect x="${170 + xOff * 0.3}" y="96" width="110" height="44" rx="8"/>
    </g>
  </svg>`;
}

function itemKindLabel(item) {
  if (item?.kind === "scenario") return "Scenario";
  if (item?.kind === "blueprint") return "Blueprint";
  if (item?.kind === "dataset") {
    return item.content_origin === "user_supplied" ? "User-supplied dataset" : "Generated dataset";
  }
  return "Item";
}

function deviceEnvKind(dev) {
  const env = String(dev?.environment_kind || "").trim().toLowerCase();
  if (env === "physical" || env === "virtual" || env === "synthetic") return env;
  const id = String(dev?.device_id || "").trim().toLowerCase();
  if (id.startsWith("emulator-")) return "virtual";
  return "physical";
}

function deviceStatusMeta(dev) {
  const st = String(dev?.status || "offline_or_unscanned").toLowerCase();
  const op = String(dev?.operational_state || "").toLowerCase();
  if (st === "ready") return { label: "Ready", cls: "is-good" };
  if (st === "ready_with_drift") return { label: "Ready (drift)", cls: "is-warn" };
  if (st === "busy_or_fenced") {
    if (op === "quarantined") return { label: "Quarantined", cls: "is-bad" };
    if (op === "maintenance") return { label: "Maintenance", cls: "is-warn" };
    if (dev?.active_lease_id) return { label: "Reserved", cls: "is-warn" };
    return { label: "Busy", cls: "is-warn" };
  }
  if (st === "incompatible") return { label: "Incompatible", cls: "is-bad" };
  if (st === "offline_or_unscanned") return { label: "Offline", cls: "" };
  return { label: "Untested", cls: "" };
}

function itemBadgeMeta(item) {
  if (!item) return { label: "Item", cls: "" };
  if (item.kind === "dataset") {
    return item.content_origin === "user_supplied"
      ? { label: "User-supplied", cls: "is-violet" }
      : { label: "Generated", cls: "is-accent" };
  }
  const s = String(item.compatibility_status || "untested");
  if (s === "ready") return { label: "Ready", cls: "is-good" };
  if (s === "ready_with_drift" || s === "version_drift" || s === "drift") return { label: "Ready (drift)", cls: "is-warn" };
  if (s === "busy_or_fenced") return { label: "Reserved", cls: "is-warn" };
  if (s === "incompatible") return { label: "Incompatible", cls: "is-bad" };
  if (s === "offline_or_unscanned") return { label: "Offline", cls: "" };
  return { label: "Untested", cls: "" };
}

function runStateMeta(rawState) {
  const st = String(rawState || "").toLowerCase();
  if (st === "running") return { label: "Running", cls: "is-accent" };
  if (st === "cancelling") return { label: "Cancelling", cls: "is-warn" };
  if (st === "queued" || st === "pending") return { label: "Queued", cls: "is-accent" };
  if (st === "paused" || st === "needs_review") return { label: "Needs review", cls: "is-warn" };
  if (st === "completed" || st === "succeeded" || st === "passed") return { label: "Completed", cls: "is-good" };
  if (st === "failed" || st === "error") return { label: "Failed", cls: "is-bad" };
  if (st === "cancelled" || st === "canceled") return { label: "Cancelled", cls: "" };
  return { label: st ? st.replaceAll("_", " ") : "Recorded", cls: "" };
}

function formatCardSubtitle(item) {
  if (item.kind === "scenario") {
    const rev = item.revision ? `Rev ${item.revision}` : "Rev 1";
    const runs = Number(item.execution_count || 0);
    return `${rev} · ${plural(runs, "run")}`;
  }
  if (item.kind === "blueprint") {
    return String(item.subtitle || `v${item.version || "1.0"} · ${plural(item.step_count || 0, "step")}`);
  }
  if (item.content_origin === "user_supplied") {
    const kind = String(item.detected_kind || "data").toUpperCase();
    return `User-supplied · ${kind} · ${plural(item.counts?.items || 0, "item")}`;
  }
  const seed = item.seed !== null && item.seed !== undefined ? `Seed ${item.seed}` : "Deterministic";
  return `Generated · ${seed} · ${plural(item.counts?.messages || 0, "msg")}`;
}

function datasetMetricSummary(item) {
  if (!item) return "";
  const c = item.counts || {};
  if (item.content_origin === "user_supplied") {
    const parts = [];
    if (item.detected_kind) parts.push(String(item.detected_kind).toUpperCase());
    parts.push(plural(c.items || 0, "item"));
    if (c.files) parts.push(plural(c.files, "file"));
    return parts.join(" · ");
  }
  const parts = [];
  if (c.messages) parts.push(plural(c.messages, "message"));
  if (c.images) parts.push(plural(c.images, "image"));
  const docs = c.docs ?? (Number(c.documents || 0) + Number(c.notes || 0));
  if (docs) parts.push(plural(docs, "doc"));
  if (c.videos) parts.push(plural(c.videos, "video"));
  return parts.length ? parts.join(" · ") : plural(c.personas || 0, "persona");
}

/* ==========================================================================
   Deterministic Real-Data Workflow Graph Extractor & Inline SVG Renderer
   Zero fabricated steps, zero duplicate marker IDs, strict esc() hygiene.
   ========================================================================== */

function extractRealWorkflow(rawObj, kind) {
  if (!rawObj || typeof rawObj !== "object") return null;
  const isBp = kind === "blueprint";
  const rawSteps = (isBp ? rawObj.steps : rawObj.nodes) || [];
  const steps = rawSteps.filter((s) => s && typeof s === "object" && String(s.kind || "").toLowerCase() !== "note");
  const rawEdges = Array.isArray(rawObj.edges) ? rawObj.edges : [];
  const rawRoles = (isBp ? rawObj.roles : (rawObj.phone_roles || rawObj.roles)) || [];

  const roleInfoMap = new Map();
  for (let i = 0; i < rawRoles.length; i++) {
    const r = rawRoles[i];
    if (!r || typeof r !== "object") continue;
    const rid = String(r.id || r.role_id || "").trim();
    if (!rid) continue;
    const label = prettyRoleLabel(r.label || r.name || rid, i);
    roleInfoMap.set(rid, {
      id: rid,
      label,
      platform: String(r.platform || "").trim(),
      description: String(r.description || "").trim(),
      apps: new Set(),
      stepCount: 0,
    });
  }

  const stepById = new Map();
  const normalizedSteps = steps.map((s, idx) => {
    const sid = String(s.id || `step_${idx}`);
    const roleKey = String(
      isBp
        ? (s.role_id || "")
        : (s.device_role_id || s.role_id || s.device_id || "")
    ).trim() || (roleInfoMap.size ? [...roleInfoMap.keys()][0] : "primary");
    if (!roleInfoMap.has(roleKey)) {
      roleInfoMap.set(roleKey, {
        id: roleKey,
        label: prettyRoleLabel(roleKey === "primary" ? "Primary" : roleKey, roleInfoMap.size),
        platform: String(s.platform || "").trim(),
        description: "",
        apps: new Set(),
        stepCount: 0,
      });
    }
    const appId = String(s.app_id || s.app || "").trim();
    const roleEntry = roleInfoMap.get(roleKey);
    if (appId) roleEntry.apps.add(appId);
    roleEntry.stepCount += 1;

    const actionId = String(s.action_id || s.action || "").trim();
    const rawLabel = String(s.label || s.title || humanAppLabel(actionId) || "Step").trim();
    const isCheck = /check|verify|assert|expect|confirm|validate/i.test(`${actionId} ${rawLabel}`);
    const obj = {
      id: sid,
      roleId: roleKey,
      label: rawLabel,
      appId,
      actionId,
      isCheck,
      order: idx,
      x: Number.isFinite(Number(s.x)) ? Number(s.x) : idx,
      y: Number.isFinite(Number(s.y)) ? Number(s.y) : 0,
    };
    stepById.set(sid, obj);
    return obj;
  });

  // Normalize valid edges referencing real steps
  const edges = [];
  const inDeg = new Map();
  const outDeg = new Map();
  for (const st of normalizedSteps) {
    inDeg.set(st.id, 0);
    outDeg.set(st.id, 0);
  }
  for (const e of rawEdges) {
    if (!e || typeof e !== "object") continue;
    const from = String(e.from || e.source || e.from_node || "").trim();
    const to = String(e.to || e.target || e.to_node || "").trim();
    if (!stepById.has(from) || !stepById.has(to) || from === to) continue;
    edges.push({ from, to });
    outDeg.set(from, (outDeg.get(from) || 0) + 1);
    inDeg.set(to, (inDeg.get(to) || 0) + 1);
  }

  // Topological sort (Kahn) with stable fallback by x coordinate / array index
  const adj = new Map();
  const remIn = new Map(inDeg);
  for (const e of edges) {
    if (!adj.has(e.from)) adj.set(e.from, []);
    adj.get(e.from).push(e.to);
  }
  const queue = normalizedSteps
    .filter((s) => (remIn.get(s.id) || 0) === 0)
    .sort((a, b) => a.x - b.x || a.order - b.order);
  const topo = [];
  const seen = new Set();
  while (queue.length) {
    const cur = queue.shift();
    if (seen.has(cur.id)) continue;
    seen.add(cur.id);
    topo.push(cur);
    for (const nxt of (adj.get(cur.id) || [])) {
      remIn.set(nxt, (remIn.get(nxt) || 0) - 1);
      if (remIn.get(nxt) === 0) queue.push(stepById.get(nxt));
    }
  }
  for (const s of normalizedSteps) {
    if (!seen.has(s.id)) topo.push(s);
  }

  // Group into active lanes (preserve declared role order; drop empty roles only if non-empty roles exist)
  const hasAnySteps = topo.length > 0;
  const lanes = [];
  for (const r of roleInfoMap.values()) {
    const laneSteps = topo.filter((s) => s.roleId === r.id);
    if (hasAnySteps && laneSteps.length === 0 && roleInfoMap.size > 1) continue;
    lanes.push({
      id: r.id,
      label: r.label,
      badge: roleBadgeLetter(r.label, lanes.length),
      platform: r.platform,
      description: r.description,
      apps: [...r.apps],
      steps: laneSteps,
    });
  }

  const crossLaneEdges = edges.filter((e) => {
    const a = stepById.get(e.from);
    const b = stepById.get(e.to);
    return a && b && a.roleId !== b.roleId;
  });

  const hasBranchOrMerge = normalizedSteps.some(
    (s) => (inDeg.get(s.id) || 0) >= 2 || (outDeg.get(s.id) || 0) >= 2
  );

  // Extract genuinely attached dataset if present on scenario/blueprint metadata
  let attachedDataset = null;
  if (rawObj.attached_dataset && typeof rawObj.attached_dataset === "object") {
    attachedDataset = {
      id: String(rawObj.attached_dataset.id || rawObj.attached_dataset.entity_id || ""),
      name: String(rawObj.attached_dataset.filename || rawObj.attached_dataset.name || rawObj.attached_dataset.title || ""),
      sizeBytes: Number(rawObj.attached_dataset.size_bytes || rawObj.attached_dataset.size || 0),
      rowCount: Number(rawObj.attached_dataset.row_count || rawObj.attached_dataset.rows || 0),
      downloadUrl: safeDownloadUrl(rawObj.attached_dataset.download_url || ""),
    };
  } else if (rawObj.dataset_id) {
    attachedDataset = { id: String(rawObj.dataset_id), name: "", sizeBytes: 0, rowCount: 0, downloadUrl: "" };
  }

  return {
    lanes,
    roles: [...roleInfoMap.values()].map((r, i) => ({
      id: r.id,
      label: r.label,
      badge: roleBadgeLetter(r.label, i),
      platform: r.platform,
      description: r.description,
      apps: [...r.apps],
      stepCount: r.stepCount,
    })),
    stepCount: normalizedSteps.length,
    edgeCount: edges.length,
    crossLaneCount: crossLaneEdges.length,
    hasDiamond: Boolean(hasBranchOrMerge || (lanes.length >= 2 && crossLaneEdges.length > 0)),
    attachedDataset,
  };
}

function realOutcomePill(item) {
  if (!item || item.kind !== "scenario") return null;
  const st = String(item.last_execution_status || "").toLowerCase();
  if (!st) return null;
  if (st === "completed" || st === "succeeded" || st === "passed") {
    return { label: "Passed", glyph: "✓", tone: "pass" };
  }
  if (st === "failed" || st === "error") {
    return { label: "Failed", glyph: "✕", tone: "fail" };
  }
  if (st === "paused" || st === "needs_review") {
    return { label: "Review", glyph: "◐", tone: "warn" };
  }
  if (st === "running" || st === "queued" || st === "pending") {
    return { label: "Running", glyph: "◉", tone: "active" };
  }
  return null;
}

function drawArrowHead(tipX, tipY, dir = "right", color = "var(--lib-wf-wire)") {
  if (dir === "down") {
    return `<polygon points="${tipX},${tipY} ${tipX - 3},${tipY - 5} ${tipX + 3},${tipY - 5}" fill="${color}"/>`;
  }
  if (dir === "up") {
    return `<polygon points="${tipX},${tipY} ${tipX - 3},${tipY + 5} ${tipX + 3},${tipY + 5}" fill="${color}"/>`;
  }
  return `<polygon points="${tipX},${tipY} ${tipX - 5},${tipY - 2.8} ${tipX - 5},${tipY + 2.8}" fill="${color}"/>`;
}

function renderWorkflowSvg(item, graph, esc, { variant = "card", devices = [] } = {}) {
  const isInspector = variant === "inspector";
  if (!graph) {
    // Truthful loading placeholder — zero fake steps
    const apps = Array.isArray(item?.required_apps) ? item.required_apps.filter(Boolean) : [];
    const total = Number(item?.kind === "blueprint" ? (item.step_count || 0) : (item?.node_count || 0));
    const appText = apps.slice(0, 3).map(humanAppLabel).join(" · ") || "Workflow";
    return `<div class="lib-wf-placeholder">
      <span class="lib-wf-placeholder-meta">${esc(plural(total, item?.kind === "blueprint" ? "step" : "node"))} · ${esc(appText)}</span>
    </div>`;
  }
  if (!graph.lanes.length || graph.stepCount === 0) {
    return `<div class="lib-wf-placeholder">
      <span class="lib-wf-placeholder-meta">No steps saved yet — open in Build to add actions.</span>
    </div>`;
  }

  const maxLanes = isInspector ? 5 : 3;
  const visibleLanes = graph.lanes.slice(0, maxLanes);
  const hiddenLanes = graph.lanes.length - visibleLanes.length;
  const resolvedLanes = visibleLanes.map((lane, li) => ({
    lane,
    role: friendlyRoleLabel(lane, devices, li, { maxSvgChars: isInspector ? 9 : 11 }),
  }));
  const hasHexLane = resolvedLanes.some((entry) => entry.role.isHex);
  const outcome = realOutcomePill(item);
  const showDiamond = Boolean(graph.hasDiamond && (visibleLanes.length >= 2 || Boolean(outcome)));

  const W = isInspector ? 330 : 386;
  const laneH = isInspector ? 52 : (visibleLanes.length === 1 ? 58 : visibleLanes.length === 2 ? 54 : 46);
  const laneGap = visibleLanes.length > 1 ? 6 : 0;
  const padY = 8;
  const H = padY * 2 + visibleLanes.length * laneH + (visibleLanes.length - 1) * laneGap;

  const roleZoneW = hasHexLane ? (isInspector ? 88 : 92) : (isInspector ? 72 : 80);
  const roleBadgeSz = 16;
  const startCx = roleZoneW + 8;
  const rightMargin = 6;
  const outcomeW = outcome ? (isInspector ? 64 : 74) : 0;
  const diamondSpace = showDiamond ? (outcome ? 34 : 30) : 0;
  const stepsStartX = startCx + 12;
  const stepsEndX = W - rightMargin - outcomeW - diamondSpace - (outcome && !showDiamond ? 12 : 0);
  const availW = Math.max(88, stepsEndX - stepsStartX);

  const boxH = isInspector ? 32 : (visibleLanes.length === 3 ? 30 : 34);
  const stepGap = isInspector ? 10 : 12;
  const maxStepsShown = isInspector ? 2 : (outcome || showDiamond ? 2 : 3);

  const parts = [];
  const laneEnds = [];
  const laneYs = [];

  for (let li = 0; li < resolvedLanes.length; li++) {
    const { lane, role } = resolvedLanes[li];
    const cy = padY + li * (laneH + laneGap) + laneH / 2;
    laneYs.push(cy);

    // Role initial badge (soft green tint matching reference grammar)
    parts.push(`<g><title>${esc(role.title)}</title>`);
    parts.push(`<rect x="2" y="${cy - roleBadgeSz / 2}" width="${roleBadgeSz}" height="${roleBadgeSz}" rx="3.5" fill="var(--lib-wf-role-bg)" stroke="var(--lib-wf-role-border)" stroke-width="0.8"/>`);
    parts.push(`<text x="${2 + roleBadgeSz / 2}" y="${cy + 3.5}" text-anchor="middle" font-size="9.5" font-weight="700" fill="var(--lib-wf-role-ink)">${esc(role.badge)}</text>`);
    parts.push(
      role.isHex
        ? `<text x="${2 + roleBadgeSz + 5}" y="${cy + 3.0}" font-family="var(--lib-font-mono)" font-size="${isInspector ? 7.4 : 7.6}" font-weight="600" fill="var(--lib-wf-label)">${esc(role.svgLabel)}</text>`
        : `<text x="${2 + roleBadgeSz + 5}" y="${cy + 3.3}" font-size="${isInspector ? 9 : 9.8}" font-weight="600" fill="var(--lib-wf-label)">${esc(role.svgLabel)}</text>`
    );
    parts.push(`</g>`);

    // Start circle
    parts.push(`<circle cx="${startCx}" cy="${cy}" r="3.4" fill="var(--lib-wf-node-bg)" stroke="var(--lib-wf-wire)" stroke-width="1.4"/>`);

    // Determine visible step boxes + overflow pill
    const totalLaneSteps = lane.steps.length;
    if (totalLaneSteps === 0) {
      parts.push(`<line x1="${startCx + 3.6}" y1="${cy}" x2="${stepsStartX + 44}" y2="${cy}" stroke="var(--lib-wf-wire)" stroke-width="1.1" stroke-dasharray="3 2.5"/>`);
      parts.push(`<text x="${stepsStartX + 50}" y="${cy + 3}" font-size="9" fill="var(--lib-wf-muted)">No steps</text>`);
      laneEnds.push({ x: stepsStartX + 44, y: cy, empty: true });
      continue;
    }

    const overflowCount = totalLaneSteps > maxStepsShown ? totalLaneSteps - maxStepsShown + 1 : 0;
    const renderNodes = overflowCount > 0
      ? [
          ...lane.steps.slice(0, maxStepsShown - 1).map((s) => ({ type: "step", step: s })),
          { type: "more", count: overflowCount },
        ]
      : lane.steps.map((s) => ({ type: "step", step: s }));

    const nCount = renderNodes.length;
    const moreW = isInspector ? 30 : 34;
    const realCount = renderNodes.filter((n) => n.type === "step").length;
    const hasMore = overflowCount > 0;
    const totalGap = stepGap * Math.max(0, nCount - 1);
    const spaceForReal = availW - totalGap - (hasMore ? moreW : 0);
    const maxBoxW = isInspector ? 96 : (realCount === 1 && !hasMore ? 132 : 88);
    const boxW = Math.max(46, Math.min(maxBoxW, Math.floor(spaceForReal / Math.max(1, realCount))));

    let cursorX = stepsStartX;
    let prevRightX = startCx + 3.5;

    for (let ni = 0; ni < renderNodes.length; ni++) {
      const node = renderNodes[ni];
      const w = node.type === "more" ? moreW : boxW;

      // Orthogonal connector line from start circle or previous box
      const lineEnd = cursorX - 1;
      parts.push(`<line x1="${prevRightX}" y1="${cy}" x2="${lineEnd}" y2="${cy}" stroke="var(--lib-wf-wire)" stroke-width="1.35"/>`);
      if (ni > 0 || node.type === "step") {
        parts.push(drawArrowHead(cursorX, cy, "right"));
      }

      if (node.type === "more") {
        const pillH = 20;
        parts.push(`<rect x="${cursorX}" y="${cy - pillH / 2}" width="${w}" height="${pillH}" rx="10" fill="var(--lib-wf-more-bg)" stroke="var(--lib-wf-node-border)" stroke-width="1"/>`);
        parts.push(`<text x="${cursorX + w / 2}" y="${cy + 3.2}" text-anchor="middle" font-size="9" font-weight="700" fill="var(--lib-wf-label)">+${esc(node.count)}</text>`);
      } else {
        const stroke = node.step.isCheck ? "var(--lib-wf-pass-border)" : "var(--lib-wf-node-border)";
        const fill = node.step.isCheck ? "var(--lib-wf-pass-soft)" : "var(--lib-wf-node-bg)";
        parts.push(`<rect x="${cursorX}" y="${cy - boxH / 2}" width="${w}" height="${boxH}" rx="5.5" fill="${fill}" stroke="${stroke}" stroke-width="1.2"/>`);
        const maxChars = Math.max(7, Math.floor((w - 10) / 5.2));
        const lines = wrapSvgText(node.step.label, maxChars, 2);
        if (lines.length === 1) {
          parts.push(`<text x="${cursorX + w / 2}" y="${cy + 3.1}" text-anchor="middle" font-size="8.8" font-weight="600" fill="var(--lib-wf-text)">${esc(lines[0])}</text>`);
        } else {
          parts.push(`<text x="${cursorX + w / 2}" y="${cy - 2.3}" text-anchor="middle" font-size="8.6" font-weight="600" fill="var(--lib-wf-text)">${esc(lines[0])}</text>`);
          parts.push(`<text x="${cursorX + w / 2}" y="${cy + 8.3}" text-anchor="middle" font-size="8.6" font-weight="600" fill="var(--lib-wf-text)">${esc(lines[1])}</text>`);
        }
      }

      prevRightX = cursorX + w;
      cursorX += w + stepGap;
    }

    laneEnds.push({ x: prevRightX, y: cy, empty: false });
  }

  // Convergence / branch diamond ONLY when real branching/convergence exists
  const activeEnds = laneEnds.filter((e) => !e.empty);
  const maxEndX = activeEnds.reduce((m, e) => Math.max(m, e.x), stepsStartX);
  const diamondCx = showDiamond ? Math.min(W - rightMargin - outcomeW - 18, maxEndX + 18) : maxEndX;
  const diamondCy = laneYs.length > 1 ? (laneYs[0] + laneYs[laneYs.length - 1]) / 2 : laneYs[0];

  if (showDiamond && activeEnds.length) {
    for (const end of activeEnds) {
      if (Math.abs(end.y - diamondCy) < 2) {
        parts.push(`<line x1="${end.x}" y1="${end.y}" x2="${diamondCx - 7.5}" y2="${diamondCy}" stroke="var(--lib-wf-wire)" stroke-width="1.35"/>`);
      } else {
        const elbowX = diamondCx - 11;
        const dirY = end.y < diamondCy ? 1 : -1;
        parts.push(`<path d="M ${end.x} ${end.y} L ${elbowX - 3} ${end.y} Q ${elbowX} ${end.y} ${elbowX} ${end.y + dirY * 3} L ${elbowX} ${diamondCy - dirY * 3} Q ${elbowX} ${diamondCy} ${elbowX + 3} ${diamondCy} L ${diamondCx - 7.5} ${diamondCy}" fill="none" stroke="var(--lib-wf-wire)" stroke-width="1.35"/>`);
      }
    }
    const r = 7;
    parts.push(`<polygon points="${diamondCx},${diamondCy - r} ${diamondCx + r},${diamondCy} ${diamondCx},${diamondCy + r} ${diamondCx - r},${diamondCy}" fill="var(--lib-wf-node-bg)" stroke="var(--lib-wf-wire)" stroke-width="1.45"/>`);
  }

  // Real execution outcome pill ONLY (never fabricated)
  if (outcome) {
    const px = W - rightMargin - outcomeW;
    const py = diamondCy - 10.5;
    const fillVar = outcome.tone === "pass" ? "var(--lib-wf-pass-bg)"
      : outcome.tone === "fail" ? "var(--lib-wf-fail-bg)"
        : outcome.tone === "warn" ? "var(--lib-wf-warn-bg)"
          : "var(--lib-wf-active-bg)";
    const strokeVar = outcome.tone === "pass" ? "var(--lib-wf-pass-border)"
      : outcome.tone === "fail" ? "var(--lib-wf-fail-border)"
        : outcome.tone === "warn" ? "var(--lib-wf-warn-border)"
          : "var(--lib-wf-wire)";
    const inkVar = outcome.tone === "pass" ? "var(--lib-wf-pass-ink)"
      : outcome.tone === "fail" ? "var(--lib-wf-fail-ink)"
        : outcome.tone === "warn" ? "var(--lib-wf-warn-ink)"
          : "var(--lib-wf-wire)";
    const connStart = showDiamond ? diamondCx + 7 : maxEndX;
    if (px - connStart > 4) {
      if (!showDiamond && activeEnds.length > 1) {
        for (const end of activeEnds) {
          const elbowX = px - 7;
          const dirY = end.y < diamondCy ? 1 : -1;
          parts.push(`<path d="M ${end.x} ${end.y} L ${elbowX - 2} ${end.y} Q ${elbowX} ${end.y} ${elbowX} ${end.y + dirY * 2} L ${elbowX} ${diamondCy} L ${px - 1} ${diamondCy}" fill="none" stroke="var(--lib-wf-wire)" stroke-width="1.3"/>`);
        }
      } else {
        parts.push(`<line x1="${connStart}" y1="${diamondCy}" x2="${px - 1}" y2="${diamondCy}" stroke="var(--lib-wf-wire)" stroke-width="1.35"/>`);
      }
      parts.push(drawArrowHead(px, diamondCy, "right"));
    }
    parts.push(`<rect x="${px}" y="${py}" width="${outcomeW}" height="21" rx="10.5" fill="${fillVar}" stroke="${strokeVar}" stroke-width="1"/>`);
    parts.push(`<text x="${px + outcomeW / 2}" y="${diamondCy + 3.4}" text-anchor="middle" font-size="9" font-weight="700" fill="${inkVar}">${esc(outcome.glyph)} ${esc(outcome.label)}</text>`);
  }

  return `
    <svg class="lib-wf-svg ${isInspector ? "is-inspector" : ""}" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(item?.title || "Workflow")} diagram, ${esc(plural(graph.lanes.length, "lane"))}, ${esc(plural(graph.stepCount, "step"))}">
      ${parts.join("")}
    </svg>
    ${hiddenLanes > 0 ? `<div class="lib-wf-more-lanes">+${esc(plural(hiddenLanes, "more lane"))}</div>` : ""}
  `;
}

/**
 * Full-page Wada 179 Library & Test Data workspace (3-pane Scenario Browser + Right Inspector).
 * Pure ESM factory with zero side effects on import.
 */
export function createLibraryWorkspace({
  $,
  state: hostState,
  api,
  esc: injectedEsc,
  toast,
  onOpenInBuild,
  onLaunchScenario,
  onOpenInJournal,
  onOpenDeviceManager,
  onStageToVm,
  onCreateScenario,
  getOpenBuildScenarioId,
} = {}) {
  const esc = typeof injectedEsc === "function" ? injectedEsc : defaultEsc;
  const notify = (msg, kind = "") => {
    if (typeof toast === "function") {
      try { toast(msg, kind); return; } catch { /* ignore */ }
    }
  };
  const qEl = (sel) => (typeof $ === "function" ? $(sel) : document.querySelector(sel));

  const ls = {
    initialized: false,
    visible: false,
    loading: false,
    error: "",
    tab: "library", // "library" | "collections" | "datasets"
    datasetOriginFilter: "all", // "all" | "generated" | "user_supplied"
    collectionId: "COL-DYN-SCENARIOS",
    selectedItemKey: "",
    detailViewOpen: false,
    openMenuKey: "", // card or inspector overflow menu key ("card:<itemKey>" | "insp:<itemKey>")
    viewMode: "grid", // "grid" | "compact" | "list"
    sortBy: "recent_desc",
    kindFilter: "all",
    deviceFilter: "all", // "all" | "any_ready" | "multi_device" | <device_id>
    appFilter: "all",
    tagFilter: "all",
    searchText: "",
    readyOnly: false,
    sidebarCollapsed: false,
    sidebarWidth: 214,
    expandedCols: new Set(),
    newCollectionName: "",
    items: [],
    itemMap: new Map(),
    graphCache: new Map(), // key: `${item_key}@r${rev}` -> extracted workflow graph
    collections: [],
    colMap: new Map(),
    counts: {},
    operations: { summary: {}, runs: [] },
    detail: null,
    detailLoading: false,
    detailError: "",
    noteDraft: "",
    tagsDraft: "",
    noteSaving: false,
    manageOpen: false,
    confirmDeleteKey: "",
    confirmDeleteColId: "",
    history: [],
    historyIdx: -1,
    // Modals: null | "launch" | "generate" | "import" | "create_collection" | "rename_scenario"
    modal: null,
    modalError: "",
    rename: {
      item: null,
      value: "",
      openInBuild: false,
      submitting: false,
    },
    launch: {
      item: null,
      targetMode: "virtual",
      deviceId: "",
      datasetId: "",
      launching: false,
      statusMessage: "",
    },
    gen: {
      presetId: "two_person_chat",
      sizeId: "small",
      config: cloneJson(BUILTIN_DEFAULT_CONFIG),
      defaultsLoaded: false,
      dirty: false,
      loading: false,
      result: null,
      advancedOpen: false,
    },
    imp: {
      files: [],
      kind: "auto",
      targetRole: "device_a",
      dragOver: false,
      uploading: false,
      progressText: "",
      result: null,
      folderPath: "",
      folderKind: "auto",
      folderCopy: false,
      folderRole: "device_a",
      folderOpen: false,
    },
    persistTimer: null,
    searchTimer: null,
  };

  let mountEl = null;
  let bound = false;
  let dragCleanup = null;
  let bootstrapReqSeq = 0;
  let detailReqSeq = 0;
  let notesReqSeq = 0;
  let graphReqSeq = 0;
  let bootstrapDirty = true;
  let modalReturnFocus = null;

  function graphCacheKey(item) {
    return `${item.item_key}@r${item.revision || 1}`;
  }

  function getCachedGraph(item) {
    if (!item || (item.kind !== "scenario" && item.kind !== "blueprint")) return null;
    return ls.graphCache.get(graphCacheKey(item)) || null;
  }

  function collectKnownDevices(item = null) {
    const out = [];
    for (const list of [hostState?.devices, hostState?.farmDevices, item?.device_matrix]) {
      if (Array.isArray(list)) {
        for (const d of list) {
          if (d && typeof d === "object") out.push(d);
        }
      }
    }
    for (const it of ls.items) {
      if (Array.isArray(it?.device_matrix)) {
        for (const d of it.device_matrix) {
          if (d && typeof d === "object") out.push(d);
        }
      }
    }
    return out;
  }

  function nextUniquePrefixedId(items, field, prefix) {
    const used = new Set((items || []).map((x) => String(x?.[field] || "").trim()));
    let n = 1;
    while (used.has(`${prefix}_${String(n).padStart(2, "0")}`)) n += 1;
    return { n, id: `${prefix}_${String(n).padStart(2, "0")}` };
  }

  function resolveMount() {
    const el = qEl("#library-workspace");
    if (el) mountEl = el;
    return mountEl;
  }

  function syncTheme() {
    const el = resolveMount();
    if (!el) return;
    el.dataset.libraryTheme = resolveThemeFromEnv(hostState);
  }

  async function requestJson(route, { method = "GET", body } = {}) {
    const clean = String(route || "").replace(/^\/+/, "").replace(/^api\//, "");
    if (method === "GET" && typeof api === "function") {
      return api(clean);
    }
    if (method === "POST" && typeof api === "function") {
      return api(clean, body ?? {});
    }
    const token = hostState?.config?.token || "";
    const headers = {};
    if (method !== "GET" && method !== "HEAD" && token) {
      headers["X-PUMA-Token"] = token;
    }
    if (body !== undefined && method !== "GET" && method !== "HEAD") {
      headers["Content-Type"] = "application/json";
    }
    const resp = await fetch("/api/" + clean, {
      method,
      headers,
      ...(body !== undefined && method !== "GET" && method !== "HEAD" ? { body: JSON.stringify(body) } : {}),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      const err = new Error(data?.error || `Request failed (${resp.status})`);
      err.status = resp.status;
      err.payload = data;
      throw err;
    }
    return data;
  }

  function copyText(text, label = "Text") {
    const value = String(text || "");
    if (!value) return;
    if (navigator?.clipboard?.writeText) {
      navigator.clipboard.writeText(value).then(
        () => notify(`${label} copied.`),
        () => fallbackCopy(value, label),
      );
      return;
    }
    fallbackCopy(value, label);
  }

  function fallbackCopy(value, label) {
    try {
      const ta = document.createElement("textarea");
      ta.value = value;
      ta.style.cssText = "position:fixed;left:-9999px;top:-9999px;";
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
      notify(`${label} copied.`);
    } catch {
      notify(`Could not copy ${label.toLowerCase()}.`, "warn");
    }
  }

  function schedulePersistUi(immediate = false) {
    clearTimeout(ls.persistTimer);
    const send = () => {
      requestJson("library/ui-state", {
        method: "POST",
        body: {
          selected_collection_id: ls.collectionId,
          selected_item_key: ls.selectedItemKey,
          view_mode: ls.viewMode,
          sort_by: ls.sortBy,
          kind_filter: ls.kindFilter,
          ready_only: ls.readyOnly,
          sidebar_collapsed: ls.sidebarCollapsed,
          sidebar_width: Math.round(ls.sidebarWidth),
        },
      }).catch(() => {});
    };
    if (immediate) send();
    else ls.persistTimer = setTimeout(send, 220);
  }

  function pushHistory(entry) {
    const sig = `${entry.tab}|${entry.collectionId || ""}|${entry.itemKey || ""}|${entry.detail ? 1 : 0}`;
    const cur = ls.history[ls.historyIdx];
    if (cur && `${cur.tab}|${cur.collectionId || ""}|${cur.itemKey || ""}|${cur.detail ? 1 : 0}` === sig) return;
    ls.history = ls.history.slice(0, ls.historyIdx + 1);
    ls.history.push({
      tab: entry.tab,
      collectionId: entry.collectionId || "",
      itemKey: entry.itemKey || "",
      detail: Boolean(entry.detail),
    });
    if (ls.history.length > 40) ls.history.shift();
    ls.historyIdx = ls.history.length - 1;
  }

  function syncCollections(cols) {
    ls.collections = Array.isArray(cols) ? cols : [];
    ls.colMap = new Map(ls.collections.map((c) => [c.collection_id, c]));
  }

  function syncItems(items) {
    // Deduplicate strictly by item_key to prevent duplicate cards
    const seen = new Set();
    const out = [];
    for (const raw of (Array.isArray(items) ? items : [])) {
      if (!raw || !raw.item_key || seen.has(raw.item_key)) continue;
      seen.add(raw.item_key);
      out.push(raw);
    }
    ls.items = out;
    ls.itemMap = new Map(ls.items.map((i) => [i.item_key, i]));
  }

  function gatherFacetOptions() {
    const devices = new Map();
    const apps = new Set();
    const tags = new Set();
    for (const it of ls.items) {
      for (const d of (it.device_matrix || [])) {
        if (d?.device_id && !devices.has(d.device_id)) {
          devices.set(d.device_id, d.display_name || d.device_id);
        }
      }
      for (const a of (it.required_apps || [])) {
        if (a) apps.add(String(a));
      }
      for (const t of (it.tags || [])) {
        if (t) tags.add(String(t));
      }
    }
    return {
      devices: [...devices.entries()].sort((a, b) => a[1].localeCompare(b[1], "en-GB")),
      apps: [...apps].sort((a, b) => a.localeCompare(b, "en-GB")),
      tags: [...tags].sort((a, b) => a.localeCompare(b, "en-GB")),
    };
  }

  function itemRoleCount(item) {
    const graph = getCachedGraph(item);
    if (graph && graph.lanes.length > 0) return graph.lanes.length;
    if (item?.kind === "blueprint") return Math.max(1, Number(item.role_count || 1));
    if (item?.kind === "scenario") return Math.max(1, Number(item.eligible_count || 1));
    return 0;
  }

  function matchesLocalSearch(item, includeKind = false) {
    const q = ls.searchText.trim().toLowerCase();
    if (q) {
      const hit =
        String(item.title || "").toLowerCase().includes(q) ||
        String(item.description || "").toLowerCase().includes(q) ||
        String(item.entity_id || "").toLowerCase().includes(q) ||
        String(item.notes || "").toLowerCase().includes(q) ||
        (item.required_apps || []).some((a) => String(a).toLowerCase().includes(q)) ||
        (item.tags || []).some((t) => String(t).toLowerCase().includes(q));
      if (!hit) return false;
    }
    if (ls.readyOnly) {
      if (item.kind === "dataset" || !item.compat_ready) return false;
    }
    if (includeKind && ls.kindFilter !== "all" && item.kind !== ls.kindFilter) {
      return false;
    }
    if (ls.deviceFilter !== "all") {
      if (ls.deviceFilter === "any_ready") {
        if (!item.compat_ready) return false;
      } else if (ls.deviceFilter === "multi_device") {
        if (itemRoleCount(item) < 2) return false;
      } else {
        const hitDev = (item.device_matrix || []).some(
          (d) => d.device_id === ls.deviceFilter && d.eligible
        );
        if (!hitDev) return false;
      }
    }
    if (ls.appFilter !== "all") {
      const hitApp = (item.required_apps || []).some(
        (a) => String(a).toLowerCase() === ls.appFilter.toLowerCase()
      );
      if (!hitApp) return false;
    }
    if (ls.tagFilter !== "all") {
      const hitTag = (item.tags || []).some(
        (t) => String(t).toLowerCase() === ls.tagFilter.toLowerCase()
      );
      if (!hitTag) return false;
    }
    return true;
  }

  function sortItemsList(list) {
    const out = [...list];
    if (ls.sortBy === "title_asc") {
      out.sort((a, b) => String(a.title || "").localeCompare(String(b.title || ""), "en-GB"));
    } else if (ls.sortBy === "title_desc") {
      out.sort((a, b) => String(b.title || "").localeCompare(String(a.title || ""), "en-GB"));
    } else if (ls.sortBy === "compat_asc") {
      const rank = {
        ready: 0, ready_with_drift: 1, busy_or_fenced: 2,
        incompatible: 3, offline_or_unscanned: 4, untested: 5, not_applicable: 6,
      };
      out.sort((a, b) => {
        const d = (rank[a.compatibility_status] ?? 9) - (rank[b.compatibility_status] ?? 9);
        return d !== 0 ? d : String(a.title || "").localeCompare(String(b.title || ""), "en-GB");
      });
    } else {
      out.sort((a, b) => {
        const ta = String(a.last_executed_at || a.updated_at || a.created_at || "");
        const tb = String(b.last_executed_at || b.updated_at || b.created_at || "");
        if (tb !== ta) return tb.localeCompare(ta);
        return String(a.title || "").localeCompare(String(b.title || ""), "en-GB");
      });
    }
    return out;
  }

  function getFilteredItemsForCollection(cid, applyKindFilter = false) {
    let base = ls.items;
    if (cid && cid !== "all") {
      const col = ls.colMap.get(cid);
      if (col) {
        const keys = new Set(col.item_keys || []);
        base = base.filter((i) => keys.has(i.item_key));
      } else {
        base = [];
      }
    }
    return sortItemsList(base.filter((i) => matchesLocalSearch(i, applyKindFilter)));
  }

  function pickDefaultSelection() {
    if (ls.selectedItemKey && ls.itemMap.has(ls.selectedItemKey)) return;
    const scenarios = sortItemsList(ls.items.filter((i) => i.kind === "scenario"));
    const blueprints = sortItemsList(ls.items.filter((i) => i.kind === "blueprint"));
    const datasets = sortItemsList(ls.items.filter((i) => i.kind === "dataset"));
    const first = scenarios[0] || blueprints[0] || datasets[0] || null;
    ls.selectedItemKey = first ? first.item_key : "";
  }

  function trapDialogTab(container, e) {
    if (e.key !== "Tab" || !container) return;
    const focusables = Array.from(container.querySelectorAll(
      'button:not([disabled]), [href], input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
    )).filter((el) => el.offsetParent !== null);
    if (!focusables.length) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  }

  function captureModalFocus() {
    if (!modalReturnFocus && document.activeElement instanceof HTMLElement) {
      modalReturnFocus = document.activeElement;
    }
  }

  function focusActiveModal() {
    requestAnimationFrame(() => {
      const dlg = resolveMount()?.querySelector?.('.lib-modal[role="dialog"][aria-modal="true"]');
      if (!dlg || dlg.contains(document.activeElement)) return;
      const target = dlg.querySelector('input:not([disabled]):not([type="hidden"]), button:not([disabled]), select:not([disabled]), textarea:not([disabled]), [href], [tabindex]:not([tabindex="-1"])');
      if (target && typeof target.focus === "function") target.focus();
      else {
        dlg.setAttribute("tabindex", "-1");
        dlg.focus();
      }
    });
  }

  function restoreModalFocus() {
    const prev = modalReturnFocus;
    modalReturnFocus = null;
    if (prev && prev.isConnected && typeof prev.focus === "function") {
      requestAnimationFrame(() => { try { prev.focus(); } catch { /* ignore */ } });
    }
  }

  async function hydrateWorkflowGraphs() {
    const mySeq = ++graphReqSeq;
    const needBp = ls.items.some((i) => i.kind === "blueprint" && !ls.graphCache.has(graphCacheKey(i)));
    const scenariosToFetch = ls.items
      .filter((i) => i.kind === "scenario" && !ls.graphCache.has(graphCacheKey(i)))
      .slice(0, 16);

    let changed = false;

    if (needBp) {
      try {
        const bpRes = await requestJson("blueprints");
        if (mySeq !== graphReqSeq) return;
        const bpList = Array.isArray(bpRes?.blueprints) ? bpRes.blueprints : [];
        for (const bp of bpList) {
          if (!bp?.id) continue;
          const item = ls.itemMap.get(`blueprint:${bp.id}`);
          if (!item) continue;
          const wf = extractRealWorkflow(bp, "blueprint");
          if (wf) {
            ls.graphCache.set(graphCacheKey(item), wf);
            changed = true;
          }
        }
      } catch {
        // Silent graceful fallback to truthful step-count placeholder.
      }
    }

    if (scenariosToFetch.length) {
      const concurrency = 4;
      let idx = 0;
      const worker = async () => {
        while (idx < scenariosToFetch.length && mySeq === graphReqSeq) {
          const item = scenariosToFetch[idx++];
          try {
            const detail = await requestJson(`library/items/${encodeURIComponent(item.item_key)}`);
            if (mySeq !== graphReqSeq) return;
            if (detail?.scenario) {
              const wf = extractRealWorkflow(detail.scenario, "scenario");
              if (wf) {
                ls.graphCache.set(graphCacheKey(item), wf);
                changed = true;
              }
            }
            if (detail?.item && ls.selectedItemKey === item.item_key && !ls.detail) {
              ls.detail = detail;
            }
          } catch {
            // Leave uncached so fallback summary remains honest.
          }
        }
      };
      await Promise.all(Array.from({ length: Math.min(concurrency, scenariosToFetch.length) }, worker));
    }

    if (changed && mySeq === graphReqSeq && ls.visible && !ls.detailViewOpen) {
      renderBodyOnly();
      renderInspectorOnly();
    }
  }

  async function loadBootstrap({ applySavedUi = false } = {}) {
    const mySeq = ++bootstrapReqSeq;
    ls.loading = true;
    ls.error = "";
    render();
    try {
      const data = await requestJson("library/bootstrap");
      if (mySeq !== bootstrapReqSeq) return;
      syncItems(data.items);
      syncCollections(data.collections);
      ls.counts = data.counts || {};
      ls.operations = data.operations || { summary: {}, runs: [] };
      if (applySavedUi && data.ui_state && typeof data.ui_state === "object") {
        const u = data.ui_state;
        if (u.selected_collection_id && ls.colMap.has(u.selected_collection_id)) {
          ls.collectionId = u.selected_collection_id;
        }
        if (["grid", "compact", "list"].includes(u.view_mode)) ls.viewMode = u.view_mode;
        if (SORT_OPTIONS.some((o) => o.id === u.sort_by)) ls.sortBy = u.sort_by;
        if (typeof u.ready_only === "boolean") ls.readyOnly = u.ready_only;
        if (typeof u.sidebar_collapsed === "boolean") ls.sidebarCollapsed = u.sidebar_collapsed;
        const sw = Number(u.sidebar_width);
        if (Number.isFinite(sw) && sw >= 196 && sw <= 380) ls.sidebarWidth = sw;
      }
      if (ls.selectedItemKey && !ls.itemMap.has(ls.selectedItemKey)) {
        ls.selectedItemKey = "";
        ls.detail = null;
        ls.detailViewOpen = false;
      }
      if (!ls.detailViewOpen) pickDefaultSelection();
      ls.initialized = true;
      bootstrapDirty = false;
      void hydrateWorkflowGraphs();
    } catch (err) {
      if (mySeq !== bootstrapReqSeq) return;
      bootstrapDirty = true;
      ls.error = `Could not load Library: ${err.message}`;
    } finally {
      if (mySeq === bootstrapReqSeq) {
        ls.loading = false;
        render();
      }
    }
  }

  async function selectItem(itemKey, { openFullDetail = false, recordHistory = true } = {}) {
    if (!itemKey) return;
    const item = ls.itemMap.get(itemKey);
    ls.selectedItemKey = itemKey;
    ls.openMenuKey = "";
    ls.manageOpen = false;
    ls.confirmDeleteKey = "";
    if (openFullDetail) {
      ls.detailViewOpen = true;
      ls.detailLoading = true;
      ls.detailError = "";
      ls.noteSaving = false;
      ls.noteDraft = String(item?.notes || "");
      ls.tagsDraft = Array.isArray(item?.tags) ? item.tags.join(", ") : "";
      if (recordHistory) pushHistory({ tab: ls.tab, collectionId: ls.collectionId, itemKey, detail: true });
      render();
    } else {
      ls.detailViewOpen = false;
      if (recordHistory) pushHistory({ tab: ls.tab, collectionId: ls.collectionId, itemKey, detail: false });
      updateSelectionClasses();
      renderInspectorOnly();
    }

    const mySeq = ++detailReqSeq;
    try {
      const res = await requestJson(`library/items/${encodeURIComponent(itemKey)}`);
      if (mySeq !== detailReqSeq || ls.selectedItemKey !== itemKey) return;
      if (res?.item) {
        ls.detail = res;
        ls.itemMap.set(res.item.item_key, res.item);
        const idx = ls.items.findIndex((x) => x.item_key === res.item.item_key);
        if (idx >= 0) ls.items[idx] = res.item;
        if (res.scenario) {
          const wf = extractRealWorkflow(res.scenario, "scenario");
          if (wf) ls.graphCache.set(graphCacheKey(res.item), wf);
        } else if (res.blueprint) {
          const wf = extractRealWorkflow(res.blueprint, "blueprint");
          if (wf) ls.graphCache.set(graphCacheKey(res.item), wf);
        }
        ls.noteDraft = String(res.item.notes || "");
        ls.tagsDraft = Array.isArray(res.item.tags) ? res.item.tags.join(", ") : "";
      }
    } catch (err) {
      if (mySeq !== detailReqSeq || ls.selectedItemKey !== itemKey) return;
      if (openFullDetail) ls.detailError = `Could not load item details: ${err.message}`;
    } finally {
      if (mySeq === detailReqSeq && ls.selectedItemKey === itemKey) {
        ls.detailLoading = false;
        if (ls.detailViewOpen) render();
        else {
          renderBodyOnly();
          renderInspectorOnly();
        }
      }
    }
  }

  async function loadGeneratorDefaults() {
    if (ls.gen.defaultsLoaded) return;
    try {
      const res = await requestJson("synthetic-studio/defaults");
      if (res?.config && typeof res.config === "object") {
        ls.gen.defaultsLoaded = true;
        if (ls.gen.dirty) return;
        const dlg = resolveMount()?.querySelector?.(".lib-modal");
        const active = document.activeElement;
        const isEditingField = Boolean(dlg && active && dlg.contains(active) && active.matches("input, textarea, select"));
        if (isEditingField) return;
        ls.gen.config = cloneJson(res.config);
        applyPresetToConfig(ls.gen.presetId, ls.gen.sizeId);
        if (ls.modal === "generate") renderModal();
      }
    } catch {
      ls.gen.defaultsLoaded = true;
    }
  }

  function applyPresetToConfig(presetId, sizeId) {
    const preset = GENERATOR_PRESETS.find((p) => p.id === presetId) || GENERATOR_PRESETS[0];
    const sz = preset.sizes[sizeId] || preset.sizes.small;
    ls.gen.presetId = preset.id;
    ls.gen.sizeId = sizeId;
    ls.gen.config = {
      ...ls.gen.config,
      conversation_theme: preset.theme,
      applications: [...preset.applications],
      ...sz,
    };
  }

  function openLaunchModal(item) {
    if (!item || item.kind !== "scenario") return;
    const matrix = Array.isArray(item.device_matrix) ? item.device_matrix : [];
    const phys = matrix.filter((d) => deviceEnvKind(d) === "physical");
    const virt = matrix.filter((d) => deviceEnvKind(d) === "virtual");
    let defaultMode = "dry_run";
    if (virt.some((d) => d.eligible)) defaultMode = "virtual";
    else if (phys.some((d) => d.eligible)) defaultMode = "physical";
    const pool = defaultMode === "physical" ? phys : defaultMode === "virtual" ? virt : [];
    const firstEligible = pool.find((d) => d.eligible);
    captureModalFocus();
    ls.openMenuKey = "";
    ls.modal = "launch";
    ls.modalError = "";
    ls.launch = {
      item,
      targetMode: defaultMode,
      deviceId: firstEligible ? firstEligible.device_id : "",
      datasetId: "",
      launching: false,
      statusMessage: "",
    };
    renderModal();
    focusActiveModal();
  }

  function openCreateCollectionModal() {
    captureModalFocus();
    ls.openMenuKey = "";
    ls.modal = "create_collection";
    ls.modalError = "";
    ls.newCollectionName = "";
    renderModal();
    focusActiveModal();
  }

  function openRenameScenarioModal(item) {
    if (!item || item.kind !== "scenario") return;
    captureModalFocus();
    ls.openMenuKey = "";
    const openBuildId = typeof getOpenBuildScenarioId === "function"
      ? String(getOpenBuildScenarioId() || "")
      : "";
    ls.rename = {
      item,
      value: String(item.title || ""),
      openInBuild: Boolean(openBuildId && item.entity_id && openBuildId === String(item.entity_id)),
      submitting: false,
    };
    ls.modal = "rename_scenario";
    ls.modalError = "";
    renderBodyOnly();
    renderInspectorOnly();
    renderModal();
    focusActiveModal();
    const inp = qEl("[data-lib-rename-input]");
    if (inp) { inp.focus(); inp.select?.(); }
  }

  function openGenerateDataset() {
    if (!ls.visible || !ls.initialized) {
      void open({ tab: "datasets", openGenerate: true });
      return;
    }
    captureModalFocus();
    ls.openMenuKey = "";
    ls.modal = "generate";
    ls.modalError = "";
    ls.gen.dirty = false;
    ls.gen.result = null;
    applyPresetToConfig(ls.gen.presetId, ls.gen.sizeId);
    renderModal();
    focusActiveModal();
    void loadGeneratorDefaults();
  }

  function openImportDataset() {
    if (!ls.visible || !ls.initialized) {
      void open({ tab: "datasets", openImport: true });
      return;
    }
    captureModalFocus();
    ls.openMenuKey = "";
    ls.modal = "import";
    ls.modalError = "";
    ls.imp.result = null;
    ls.imp.progressText = "";
    renderModal();
    focusActiveModal();
  }

  function closeModal() {
    ls.modal = null;
    ls.modalError = "";
    renderModal();
    restoreModalFocus();
  }

  // ---- Overflow Menu Popover ----
  function renderOverflowMenu(item, menuId) {
    if (ls.openMenuKey !== menuId || !item) return "";
    const dlUrl = item.kind === "dataset" ? safeDownloadUrl(item.download_url) : "";
    const isConfirmingDel = item.kind === "dataset" && ls.confirmDeleteKey === item.item_key;
    return `
      <div class="lib-card-menu puma-ctx-menu" role="menu" aria-label="Item actions" data-lib-stop>
        ${item.kind === "scenario" || item.kind === "blueprint"
          ? `<button type="button" class="puma-ctx-item" role="menuitem" data-lib-open-build="${esc(item.item_key)}">Open in Build</button>`
          : ""}
        ${item.kind === "scenario"
          ? `<button type="button" class="puma-ctx-item" role="menuitem" data-lib-launch-item="${esc(item.item_key)}">Launch scenario…</button>
             <button type="button" class="puma-ctx-item" role="menuitem" data-lib-rename-scenario="${esc(item.item_key)}">Rename scenario…</button>`
          : ""}
        ${item.kind === "blueprint"
          ? `<button type="button" class="puma-ctx-item" role="menuitem" data-lib-dup-bp="${esc(item.item_key)}">Duplicate blueprint</button>`
          : ""}
        <button type="button" class="puma-ctx-item" role="menuitem" data-lib-open-full="${esc(item.item_key)}">Inspect full details</button>
        <button type="button" class="puma-ctx-item" role="menuitem" data-lib-toggle-fav="${esc(item.item_key)}">${item.is_favorite ? "Remove from Favourites" : "Add to Favourites"}</button>
        ${item.kind === "dataset" && dlUrl
          ? `<a class="puma-ctx-item" role="menuitem" href="${esc(dlUrl)}" download data-lib-stop>Download .zip</a>`
          : ""}
        <hr class="puma-ctx-sep">
        <button type="button" class="puma-ctx-item" role="menuitem" data-lib-copy="${esc(item.entity_id)}" data-lib-copy-label="ID">Copy ID</button>
        ${item.kind === "dataset"
          ? (isConfirmingDel
            ? `<div class="lib-menu-confirm" data-lib-stop>
                 <span style="font-size:11.5px;font-weight:600;color:var(--lib-bad)">Delete dataset from disk?</span>
                 <div style="display:flex;gap:6px">
                   <button type="button" class="lib-btn lib-btn-danger lib-btn-sm" data-lib-confirm-del-ds="${esc(item.item_key)}">Delete</button>
                   <button type="button" class="lib-btn lib-btn-ghost lib-btn-sm" data-lib-cancel-del-ds>Cancel</button>
                 </div>
               </div>`
            : `<button type="button" class="puma-ctx-item lib-ctx-danger" role="menuitem" data-lib-ask-del-ds="${esc(item.item_key)}" data-lib-stop>Delete dataset…</button>`)
          : ""}
      </div>
    `;
  }

  // ---- Cards ----
  function renderWorkflowCard(item, { showDatasetQuick = false } = {}) {
    const isSel = ls.selectedItemKey === item.item_key && !ls.detailViewOpen;
    const badge = itemBadgeMeta(item);
    const kindLbl = itemKindLabel(item);
    const menuId = `card:${item.item_key}`;
    const graph = getCachedGraph(item);
    const dlUrl = showDatasetQuick ? safeDownloadUrl(item.download_url) : "";
    const prevUrl = showDatasetQuick ? safePreviewUrl(item.preview_url) : "";

    let countPill = "";
    if (item.kind === "scenario" || item.kind === "blueprint") {
      const rolesN = itemRoleCount(item);
      countPill = `<span class="lib-pill is-device-count puma-num">${esc(plural(rolesN, "device"))}</span>`;
    } else {
      countPill = `<span class="lib-pill ${esc(badge.cls)}">${esc(badge.label)}</span>`;
    }

    const previewBody = item.kind === "dataset"
      ? `<div class="lib-ds-preview">
           <div class="lib-ds-stats puma-num">${esc(datasetMetricSummary(item))}</div>
           <div class="lib-ds-sub">${esc(item.seed !== null && item.seed !== undefined ? `Seed #${item.seed}` : (item.source_filenames?.slice(0, 2).join(", ") || "Local dataset"))}</div>
         </div>`
      : `<div class="lib-wf-canvas">
           ${renderWorkflowSvg(item, graph, esc, { variant: "card", devices: collectKnownDevices(item) })}
         </div>`;

    const footHtml = item.kind === "dataset" && (dlUrl || prevUrl || item.local_path)
      ? `<div class="lib-card-quick">
           ${prevUrl ? `<a class="lib-btn lib-btn-sm" href="${esc(prevUrl)}" target="_blank" rel="noopener" data-lib-stop>Preview</a>` : ""}
           ${dlUrl ? `<a class="lib-btn lib-btn-sm" href="${esc(dlUrl)}" download data-lib-stop>Download .zip</a>` : ""}
           ${item.local_path ? `<button type="button" class="lib-btn lib-btn-sm" data-lib-copy="${esc(item.local_path)}" data-lib-copy-label="Folder path" data-lib-stop>Copy path</button>` : ""}
         </div>`
      : `<div class="lib-wf-foot">
           <span class="lib-wf-kind">${esc(kindLbl)}${item.is_favorite ? " · ★" : ""}</span>
           <span class="lib-pill ${esc(badge.cls)}">${esc(badge.label)}</span>
           ${item.kind === "scenario" && item.execution_count > 0
             ? `<span class="lib-wf-runs puma-num">${esc(plural(item.execution_count, "run"))}</span>`
             : (item.kind === "blueprint" && item.version
               ? `<span class="lib-wf-runs puma-num">v${esc(item.version)}</span>`
               : "")}
         </div>`;

    return `
      <article class="lib-wf-card ${isSel ? "is-selected" : ""}" data-lib-open-item="${esc(item.item_key)}" tabindex="0" role="button" aria-pressed="${isSel}" aria-label="${esc(item.title)} — ${esc(kindLbl)}">
        <div class="lib-wf-head">
          ${renderItemIcon(item, 24)}
          <h4 class="lib-wf-title" title="${esc(item.title)}">${esc(item.title)}</h4>
          ${countPill}
          <div class="lib-menu-anchor">
            <button type="button" class="lib-icon-more" data-lib-toggle-menu="${esc(menuId)}" aria-label="Actions for ${esc(item.title)}" aria-expanded="${ls.openMenuKey === menuId}" data-lib-stop>${UI_SVG.more}</button>
            ${renderOverflowMenu(item, menuId)}
          </div>
        </div>
        ${previewBody}
        ${footHtml}
      </article>
    `;
  }

  function renderCompactCard(item) {
    const isSel = ls.selectedItemKey === item.item_key && !ls.detailViewOpen;
    const badge = itemBadgeMeta(item);
    return `
      <button type="button" class="lib-compact-card ${isSel ? "is-selected" : ""}" data-lib-open-item="${esc(item.item_key)}">
        ${renderItemIcon(item, 28)}
        <span class="lib-compact-meta">
          <span class="lib-compact-title">${item.is_favorite ? "★ " : ""}${esc(item.title)}</span>
          <span class="lib-compact-sub">${esc(itemKindLabel(item))} · ${esc(formatCardSubtitle(item))}</span>
        </span>
        <span class="lib-pill ${esc(badge.cls)}">${esc(badge.label)}</span>
      </button>
    `;
  }

  // ---- Top Sub-Header ----
  function renderTopbar() {
    const canBack = ls.historyIdx > 0;
    const canFwd = ls.historyIdx < ls.history.length - 1;
    const tabBtns = TABS.map((t) => {
      const active = ls.tab === t.id && !ls.detailViewOpen;
      return `<button type="button" class="lib-tab ${active ? "is-active" : ""}" data-lib-tab="${esc(t.id)}" role="tab" aria-selected="${active}">${esc(t.label)}</button>`;
    }).join("");
    return `
      <header class="lib-topbar">
        <div class="lib-topbar-left">
          <button type="button" class="lib-btn-icon-bare" data-lib-toggle-sidebar title="${ls.sidebarCollapsed ? "Show sidebar" : "Hide sidebar"}" aria-label="${ls.sidebarCollapsed ? "Show sidebar" : "Hide sidebar"}">${UI_SVG.menu}</button>
          <div class="lib-history-nav">
            <button type="button" class="lib-circle-nav" data-lib-back ${canBack ? "" : "disabled"} title="Back" aria-label="Back">${UI_SVG.chevronLeft}</button>
            <button type="button" class="lib-circle-nav" data-lib-forward ${canFwd ? "" : "disabled"} title="Forward" aria-label="Forward">${UI_SVG.chevronRight}</button>
          </div>
          <nav class="lib-tabs" role="tablist" aria-label="Library sections">${tabBtns}</nav>
        </div>
        <div class="lib-topbar-actions">
          <button type="button" class="lib-btn lib-btn-outline" data-lib-open-generate>Generate</button>
          <button type="button" class="lib-btn lib-btn-outline" data-lib-open-import>Import</button>
        </div>
      </header>
    `;
  }

  // ---- Left Rail (~210px) ----
  function renderSidebarTreeHtml() {
    const smart = ls.collections.filter((c) => c.is_builtin);
    const custom = ls.collections.filter((c) => !c.is_builtin);

    const renderGroup = (col) => {
      const expanded = ls.expandedCols.has(col.collection_id);
      const filtered = getFilteredItemsForCollection(col.collection_id, false);
      const active = ls.tab === "collections" && ls.collectionId === col.collection_id && !ls.detailViewOpen;
      const childrenHtml = expanded
        ? `<div class="lib-col-children">
            ${filtered.length
              ? filtered.slice(0, 60).map((it) => {
                  const badge = itemBadgeMeta(it);
                  const dotCls = badge.cls || "is-slate";
                  const isSel = ls.selectedItemKey === it.item_key;
                  return `<button type="button" class="lib-side-item ${isSel ? "is-selected" : ""}" data-lib-open-full="${esc(it.item_key)}" title="${esc(it.title)} — ${esc(badge.label)}">
                    <span class="lib-side-dot ${esc(dotCls)}"></span>
                    <span class="lib-side-item-label">${esc(it.title)}</span>
                  </button>`;
                }).join("")
              : `<div class="lib-side-empty">${ls.searchText.trim() || ls.readyOnly ? "No matches." : "Empty collection."}</div>`}
            ${filtered.length > 60 ? `<div class="lib-side-empty">${esc(filtered.length - 60)} more items in view.</div>` : ""}
          </div>`
        : "";

      const confirmRow = ls.confirmDeleteColId === col.collection_id
        ? `<span class="lib-inline-confirm" style="margin:2px 6px 4px">
            <span>Delete?</span>
            <button type="button" class="lib-btn lib-btn-danger lib-btn-sm" style="height:20px;padding:0 7px" data-lib-confirm-del-col="${esc(col.collection_id)}">Yes</button>
            <button type="button" class="lib-btn lib-btn-ghost lib-btn-sm" style="height:20px;padding:0 6px" data-lib-cancel-del-col>No</button>
          </span>`
        : "";

      return `<div class="lib-col-group">
        <div class="lib-col-row ${active ? "is-active" : ""}">
          <button type="button" class="lib-col-toggle" data-lib-toggle-col="${esc(col.collection_id)}" aria-label="${expanded ? "Collapse" : "Expand"} ${esc(col.name)}" aria-expanded="${expanded}">${expanded ? "▾" : "▸"}</button>
          <button type="button" class="lib-col-btn" data-lib-select-col="${esc(col.collection_id)}">
            <span class="lib-col-name">${esc(col.name)}</span>
            <span class="lib-col-count puma-num">${esc(filtered.length)}</span>
          </button>
          ${!col.is_builtin
            ? `<button type="button" class="lib-col-del" data-lib-ask-del-col="${esc(col.collection_id)}" title="Delete collection" aria-label="Delete ${esc(col.name)}">×</button>`
            : ""}
        </div>
        ${confirmRow}
        ${childrenHtml}
      </div>`;
    };

    return `
      <div class="lib-side-section-label">Smart collections</div>
      ${smart.map(renderGroup).join("")}
      <div class="lib-side-section-label">Your collections</div>
      ${custom.length
        ? custom.map(renderGroup).join("")
        : `<div class="lib-side-empty" style="padding:4px 10px">No custom collections yet.</div>`}
    `;
  }

  function renderSidebarShell() {
    const total = Number(ls.counts?.total ?? ls.items.length);
    return `
      <aside class="lib-sidebar ${ls.sidebarCollapsed ? "is-collapsed" : ""}" style="--lib-sidebar-w:${Math.round(ls.sidebarWidth)}px" aria-label="Library navigation">
        <div class="lib-side-top">
          <button type="button" class="lib-side-home ${ls.tab === "library" && !ls.detailViewOpen ? "is-active" : ""}" data-lib-tab="library">
            <span>Home</span>
            <span class="lib-col-count puma-num">${esc(total)}</span>
          </button>
          <button type="button" class="lib-circle-nav ${ls.tab === "collections" && !ls.detailViewOpen ? "is-active" : ""}" data-lib-tab="collections" title="Collections view" aria-label="Collections view">${UI_SVG.grid}</button>
          <button type="button" class="lib-circle-nav" data-lib-open-new-col title="New collection" aria-label="New collection">+</button>
        </div>
        <div class="lib-side-search-wrap">
          <input type="search" class="lib-side-search" data-lib-search value="${esc(ls.searchText)}" placeholder="Search scenarios, blueprints, datasets…" aria-label="Search Library">
          <div class="lib-side-filter-row">
            <button type="button" class="lib-btn lib-btn-sm ${ls.readyOnly ? "is-active" : ""}" data-lib-toggle-ready aria-pressed="${ls.readyOnly}">Ready only</button>
            ${hasActiveFilters() ? `<button type="button" class="lib-btn lib-btn-ghost lib-btn-sm" data-lib-clear-filters>Clear</button>` : ""}
          </div>
        </div>
        <div class="lib-side-tree">${renderSidebarTreeHtml()}</div>
      </aside>
      ${ls.sidebarCollapsed ? "" : `<div class="lib-resizer" data-lib-resizer role="separator" aria-orientation="vertical" aria-label="Resize sidebar"></div>`}
    `;
  }

  function hasActiveFilters() {
    return Boolean(
      ls.searchText.trim() ||
      ls.readyOnly ||
      ls.deviceFilter !== "all" ||
      ls.appFilter !== "all" ||
      ls.tagFilter !== "all" ||
      ls.kindFilter !== "all"
    );
  }

  // ---- Center Scenario Browser (Library tab — ZERO duplicate cards) ----
  function renderScenarioBrowser() {
    const facets = gatherFacetOptions();
    const scenarios = sortItemsList(ls.items.filter((i) => i.kind === "scenario" && matchesLocalSearch(i)));
    const blueprints = sortItemsList(ls.items.filter((i) => i.kind === "blueprint" && matchesLocalSearch(i)));
    const datasets = sortItemsList(ls.items.filter((i) => i.kind === "dataset" && matchesLocalSearch(i)));
    const totalVisible = scenarios.length + blueprints.length + datasets.length;

    const filterBar = `
      <div class="lib-browser-filters">
        <div class="lib-search-box">
          <span class="lib-search-ico">${UI_SVG.search}</span>
          <input type="search" class="lib-browser-search" data-lib-search value="${esc(ls.searchText)}" placeholder="Search scenarios…" aria-label="Search scenarios">
        </div>
        <select class="lib-select-pill" data-lib-device-filter aria-label="Filter by device">
          <option value="all" ${ls.deviceFilter === "all" ? "selected" : ""}>All devices</option>
          <option value="any_ready" ${ls.deviceFilter === "any_ready" ? "selected" : ""}>Ready on any device</option>
          <option value="multi_device" ${ls.deviceFilter === "multi_device" ? "selected" : ""}>Multi-device (2+)</option>
          ${facets.devices.map(([id, name]) => `<option value="${esc(id)}" ${ls.deviceFilter === id ? "selected" : ""}>${esc(name)}</option>`).join("")}
        </select>
        <select class="lib-select-pill" data-lib-app-filter aria-label="Filter by app">
          <option value="all" ${ls.appFilter === "all" ? "selected" : ""}>All apps</option>
          ${facets.apps.map((a) => `<option value="${esc(a)}" ${ls.appFilter === a ? "selected" : ""}>${esc(humanAppLabel(a))}</option>`).join("")}
        </select>
        <select class="lib-select-pill" data-lib-tag-filter aria-label="Filter by tag">
          <option value="all" ${ls.tagFilter === "all" ? "selected" : ""}>All tags</option>
          ${facets.tags.map((t) => `<option value="${esc(t)}" ${ls.tagFilter === t ? "selected" : ""}>${esc(t)}</option>`).join("")}
        </select>
        <span class="lib-browser-count puma-num">${esc(plural(totalVisible, scenarios.length === totalVisible ? "scenario" : "item"))}</span>
      </div>
    `;

    if (!ls.items.length && !ls.loading) {
      return `
        <div class="lib-browser-inner">
          <div class="lib-browser-head">
            <div>
              <h1 class="lib-display-title">Scenario Browser</h1>
              <p class="lib-display-sub">Browse and manage executable scenarios, reusable blueprints, and test datasets.</p>
            </div>
            <button type="button" class="lib-btn lib-btn-sm" data-lib-new-scenario>+ New scenario</button>
          </div>
          ${ls.error
            ? `<div class="lib-empty">
                 <h3>Library unavailable</h3>
                 <p>Use Retry above to reload your saved scenarios, blueprints, and datasets.</p>
               </div>`
            : `<div class="lib-empty">
                 <h3>Your Library is ready</h3>
                 <p>Create a scenario in Build, generate an offline synthetic dataset, or import a dataset file to begin.</p>
               </div>`}
        </div>
      `;
    }

    const section = (title, items, { colId, tab, isDataset = false } = {}) => {
      if (!items.length) return "";
      return `
        <section class="lib-shelf">
          <div class="lib-shelf-head">
            <div class="lib-shelf-title-group">
              <h3>${esc(title)}</h3>
              <span class="lib-pill puma-num">${esc(items.length)}</span>
            </div>
            ${colId
              ? `<button type="button" class="lib-btn lib-btn-ghost lib-btn-sm" data-lib-select-col="${esc(colId)}">View all →</button>`
              : tab
                ? `<button type="button" class="lib-btn lib-btn-ghost lib-btn-sm" data-lib-tab="${esc(tab)}">View all →</button>`
                : ""}
          </div>
          <div class="lib-wf-grid">
            ${items.map((it) => renderWorkflowCard(it, { showDatasetQuick: isDataset })).join("")}
          </div>
        </section>
      `;
    };

    // Scenarios appear ONCE (deduplicated — never duplicated under Recently Executed + Scenarios).
    return `
      <div class="lib-browser-inner">
        <div class="lib-browser-head">
          <div>
            <h1 class="lib-display-title">Scenario Browser</h1>
            <p class="lib-display-sub">Browse and manage executable scenarios, reusable blueprints, and test datasets.</p>
          </div>
          <button type="button" class="lib-btn lib-btn-sm" data-lib-new-scenario>+ New scenario</button>
        </div>
        ${filterBar}
        ${totalVisible === 0
          ? `<div class="lib-empty">
               <h3>No matching items</h3>
               <p>Try clearing your search or filter selections.</p>
               <button type="button" class="lib-btn" data-lib-clear-filters>Clear filters</button>
             </div>`
          : `
            ${scenarios.length
              ? (blueprints.length || datasets.length
                ? section("Scenarios", scenarios, { colId: "COL-DYN-SCENARIOS" })
                : `<div class="lib-wf-grid">${scenarios.map((it) => renderWorkflowCard(it)).join("")}</div>`)
              : ""}
            ${section("Blueprints", blueprints, { colId: "COL-DYN-BLUEPRINTS" })}
            ${section("Datasets & Packs", datasets, { tab: "datasets", isDataset: true })}
          `}
      </div>
    `;
  }

  function renderCollectionsView() {
    const col = ls.colMap.get(ls.collectionId);
    const title = col ? col.name : "All Library items";
    const items = getFilteredItemsForCollection(ls.collectionId, true);

    const kindOptions = KIND_FILTERS.map((k) =>
      `<option value="${esc(k.id)}" ${ls.kindFilter === k.id ? "selected" : ""}>${esc(k.label)}</option>`
    ).join("");
    const sortOptions = SORT_OPTIONS.map((s) =>
      `<option value="${esc(s.id)}" ${ls.sortBy === s.id ? "selected" : ""}>${esc(s.label)}</option>`
    ).join("");

    let bodyHtml = "";
    if (!items.length) {
      bodyHtml = ls.error && !ls.items.length
        ? `<div class="lib-empty">
            <h3>Collection unavailable</h3>
            <p>Use Retry above to reload Library items.</p>
          </div>`
        : `<div class="lib-empty">
            <h3>No items match this view</h3>
            <p>${col && !col.is_builtin ? "Add scenarios, blueprints, or datasets from any item's Manage menu." : "Adjust your filters or create a new scenario or dataset."}</p>
            ${hasActiveFilters()
              ? `<button type="button" class="lib-btn" data-lib-clear-filters>Clear filters</button>`
              : ""}
          </div>`;
    } else if (ls.viewMode === "compact") {
      bodyHtml = `<div class="lib-card-grid is-compact">${items.map(renderCompactCard).join("")}</div>`;
    } else if (ls.viewMode === "list") {
      bodyHtml = `
        <div class="lib-table-wrap">
          <table class="lib-table">
            <thead>
              <tr>
                <th>Title</th>
                <th>Type</th>
                <th>Status / origin</th>
                <th>Details</th>
                <th>Updated</th>
              </tr>
            </thead>
            <tbody>
              ${items.map((it) => {
                const badge = itemBadgeMeta(it);
                const isSel = ls.selectedItemKey === it.item_key && !ls.detailViewOpen;
                return `<tr class="is-clickable ${isSel ? "is-selected" : ""}" data-lib-open-item="${esc(it.item_key)}" tabindex="0" aria-selected="${isSel}">
                  <td><strong>${it.is_favorite ? "★ " : ""}${esc(it.title)}</strong></td>
                  <td>${esc(itemKindLabel(it))}</td>
                  <td><span class="lib-pill ${esc(badge.cls)}">${esc(badge.label)}</span></td>
                  <td class="lib-muted">${esc(formatCardSubtitle(it))}</td>
                  <td class="lib-muted puma-num">${esc(formatRelativeOrDate(it.last_executed_at || it.updated_at || it.created_at))}</td>
                </tr>`;
              }).join("")}
            </tbody>
          </table>
        </div>`;
    } else {
      bodyHtml = `<div class="lib-wf-grid">${items.map((it) => renderWorkflowCard(it, { showDatasetQuick: it.kind === "dataset" })).join("")}</div>`;
    }

    return `
      <div class="lib-browser-inner">
        <div class="lib-browser-head">
          <div>
            <h1 class="lib-display-title">${esc(title)} <span class="lib-pill puma-num" style="vertical-align:middle;margin-left:6px">${esc(items.length)}</span></h1>
            <p class="lib-display-sub">${col?.is_builtin ? "Smart collection updated automatically from live workspace records." : "Custom manual collection."}</p>
          </div>
          <div class="lib-toolbar-group">
            ${col && !col.is_builtin ? (
              ls.confirmDeleteColId === col.collection_id
                ? `<span class="lib-inline-confirm">
                    <span>Delete collection?</span>
                    <button type="button" class="lib-btn lib-btn-danger lib-btn-sm" data-lib-confirm-del-col="${esc(col.collection_id)}">Confirm</button>
                    <button type="button" class="lib-btn lib-btn-ghost lib-btn-sm" data-lib-cancel-del-col>Cancel</button>
                  </span>`
                : `<button type="button" class="lib-btn lib-btn-danger lib-btn-sm" data-lib-ask-del-col="${esc(col.collection_id)}">Delete collection</button>`
            ) : ""}
            <button type="button" class="lib-btn lib-btn-sm" data-lib-open-new-col>+ New collection</button>
          </div>
        </div>
        <div class="lib-toolbar">
          <div class="lib-toolbar-group">
            <select class="lib-select-pill" data-lib-kind-filter aria-label="Filter by type">${kindOptions}</select>
            <select class="lib-select-pill" data-lib-sort aria-label="Sort items">${sortOptions}</select>
          </div>
          <div class="lib-segmented" role="group" aria-label="Layout view">
            <button type="button" class="lib-seg-btn ${ls.viewMode === "grid" ? "is-active" : ""}" data-lib-view="grid">Grid</button>
            <button type="button" class="lib-seg-btn ${ls.viewMode === "compact" ? "is-active" : ""}" data-lib-view="compact">Compact</button>
            <button type="button" class="lib-seg-btn ${ls.viewMode === "list" ? "is-active" : ""}" data-lib-view="list">List</button>
          </div>
        </div>
        ${bodyHtml}
      </div>
    `;
  }

  function renderDatasetsView() {
    const totalDatasets = ls.items.filter((i) => i.kind === "dataset").length;
    const allDatasets = ls.items.filter((i) => i.kind === "dataset" && matchesLocalSearch(i));
    const genCount = allDatasets.filter((i) => i.content_origin === "generated").length;
    const usrCount = allDatasets.filter((i) => i.content_origin === "user_supplied").length;
    const visible = sortItemsList(
      allDatasets.filter((i) => ls.datasetOriginFilter === "all" || i.content_origin === ls.datasetOriginFilter)
    );
    const activeFilter = Boolean(hasActiveFilters() || ls.datasetOriginFilter !== "all");

    const emptyHtml = ls.error && !ls.items.length
      ? `<div class="lib-empty">
          <h3>Datasets unavailable</h3>
          <p>Use Retry above to reload saved datasets.</p>
        </div>`
      : totalDatasets > 0 && activeFilter
      ? `<div class="lib-empty">
          <h3>No datasets match your filters</h3>
          <p>Adjust your search text, origin filter, or readiness toggle to view saved datasets.</p>
          <div class="lib-action-group" style="justify-content:center">
            <button type="button" class="lib-btn" data-lib-clear-filters>Clear filters</button>
          </div>
        </div>`
      : `<div class="lib-empty">
          <h3>No datasets saved yet</h3>
          <p>Generate a deterministic offline dataset with one click, or import your own CSV, JSON, JSONL, text, or media files.</p>
          <div class="lib-action-group" style="justify-content:center">
            <button type="button" class="lib-btn lib-btn-primary" data-lib-open-generate>Generate</button>
            <button type="button" class="lib-btn" data-lib-open-import>Import</button>
          </div>
        </div>`;

    return `
      <div class="lib-browser-inner">
        <div class="lib-browser-head">
          <div>
            <h1 class="lib-display-title">Datasets &amp; Packs</h1>
            <p class="lib-display-sub">Generate or import local test datasets.</p>
          </div>
        </div>
        <div class="lib-toolbar">
          <div class="lib-segmented" role="group" aria-label="Filter datasets by origin">
            <button type="button" class="lib-seg-btn ${ls.datasetOriginFilter === "all" ? "is-active" : ""}" data-lib-ds-filter="all">All datasets (${esc(allDatasets.length)})</button>
            <button type="button" class="lib-seg-btn ${ls.datasetOriginFilter === "generated" ? "is-active" : ""}" data-lib-ds-filter="generated">Generated (${esc(genCount)})</button>
            <button type="button" class="lib-seg-btn ${ls.datasetOriginFilter === "user_supplied" ? "is-active" : ""}" data-lib-ds-filter="user_supplied">User-supplied (${esc(usrCount)})</button>
          </div>
          <span class="lib-browser-count puma-num">${esc(plural(visible.length, "dataset"))}</span>
        </div>
        ${visible.length
          ? `<div class="lib-wf-grid">${visible.map((it) => renderWorkflowCard(it, { showDatasetQuick: true })).join("")}</div>`
          : emptyHtml}
      </div>
    `;
  }

  // ---- Right Inspector Panel (~310px) ----
  function resolveAttachedDataset(item, graph) {
    if (item?.kind === "dataset") {
      return {
        isSelf: true,
        name: item.title || item.entity_id,
        meta: datasetMetricSummary(item),
        downloadUrl: safeDownloadUrl(item.download_url),
        previewUrl: safePreviewUrl(item.preview_url),
      };
    }
    const dsRef = graph?.attachedDataset;
    if (!dsRef) return null;
    if (dsRef.id) {
      const matched = ls.items.find((i) => i.kind === "dataset" && i.entity_id === dsRef.id);
      if (matched) {
        return {
          isSelf: false,
          name: dsRef.name || matched.title || matched.entity_id,
          meta: dsRef.sizeBytes || dsRef.rowCount
            ? `${dsRef.sizeBytes ? formatBytes(dsRef.sizeBytes) : ""}${dsRef.sizeBytes && dsRef.rowCount ? " · " : ""}${dsRef.rowCount ? plural(dsRef.rowCount, "row") : ""}`
            : datasetMetricSummary(matched),
          downloadUrl: dsRef.downloadUrl || safeDownloadUrl(matched.download_url),
          previewUrl: safePreviewUrl(matched.preview_url),
        };
      }
    }
    if (!dsRef.name) return null;
    const metaParts = [];
    if (dsRef.sizeBytes) metaParts.push(formatBytes(dsRef.sizeBytes));
    if (dsRef.rowCount) metaParts.push(plural(dsRef.rowCount, "row"));
    return {
      isSelf: false,
      name: dsRef.name,
      meta: metaParts.join(" · "),
      downloadUrl: dsRef.downloadUrl || "",
      previewUrl: "",
    };
  }

  function renderInspectorHtml() {
    if (ls.detailViewOpen) return "";
    const item = ls.selectedItemKey ? ls.itemMap.get(ls.selectedItemKey) : null;
    if (!item) {
      return `
        <aside class="lib-inspector" aria-label="Item inspector">
          <div class="lib-insp-empty">
            <p class="lib-muted" style="margin:0">Select a scenario, blueprint, or dataset card to inspect its workflow, roles, and readiness.</p>
          </div>
        </aside>
      `;
    }

    const graph = getCachedGraph(item);
    const knownDevices = collectKnownDevices(item);
    const menuId = `insp:${item.item_key}`;
    const isFlow = item.kind === "scenario" || item.kind === "blueprint";
    const ds = resolveAttachedDataset(item, graph);
    const devices = Array.isArray(item.device_matrix) ? item.device_matrix : [];
    const lastMeta = item.last_execution_status ? runStateMeta(item.last_execution_status) : null;

    const rolesHtml = isFlow && graph?.roles?.length
      ? `
        <section class="lib-insp-section">
          <h3 class="lib-insp-label">Required roles</h3>
          <div class="lib-insp-roles">
            ${graph.roles.slice(0, 6).map((r, ri) => {
              const role = friendlyRoleLabel(r, knownDevices, ri);
              const appNames = r.apps.slice(0, 2).map(humanAppLabel).join(", ");
              const desc = r.description || (r.stepCount
                ? `${plural(r.stepCount, "step")}${appNames ? ` using ${appNames}` : ""}.`
                : (r.platform ? `${r.platform} role.` : "Assigned role."));
              return `
                <div class="lib-insp-role-row">
                  <span class="lib-role-chip${role.isHex ? " is-hex" : ""}" title="${esc(role.title)}">
                    <span class="lib-role-letter">${esc(role.badge)}</span>
                    <span class="lib-role-name${role.isHex ? " is-hex puma-mono" : ""}" title="${esc(role.title)}">${esc(role.label)}</span>
                  </span>
                  <span class="lib-insp-role-desc">${esc(desc)}</span>
                </div>
              `;
            }).join("")}
          </div>
        </section>
      `
      : "";

    const devicesHtml = isFlow
      ? `
        <section class="lib-insp-section">
          <h3 class="lib-insp-label">Devices</h3>
          ${devices.length
            ? `<div class="lib-insp-devices">
                 ${devices.slice(0, 5).map((d, di) => {
                   const sm = deviceStatusMeta(d);
                   const devLabel = friendlyRoleLabel({ id: d.device_id, label: d.display_name || d.device_id }, knownDevices, di);
                   return `
                     <button type="button" class="lib-insp-dev-row" data-lib-inspect-device="${esc(d.device_id)}">
                       <span class="lib-insp-dev-ico">${UI_SVG.phone}</span>
                       <span class="lib-insp-dev-name${devLabel.isHex ? " is-hex puma-mono" : ""}" title="${esc(devLabel.title)}">${esc(devLabel.label)}</span>
                       <span class="lib-pill ${esc(sm.cls)}">${esc(sm.label)}</span>
                     </button>
                   `;
                 }).join("")}
                 ${devices.length > 5 ? `<div class="lib-muted" style="font-size:11px;padding:2px 0">+${esc(devices.length - 5)} more in full details</div>` : ""}
               </div>`
            : `<div class="lib-insp-muted-box">No devices registered yet. Open Device Manager to connect or register a handset.</div>`}
        </section>
      `
      : "";

    const datasetHtml = ds
      ? `
        <section class="lib-insp-section">
          <h3 class="lib-insp-label">${ds.isSelf ? "Dataset file" : "Attached dataset"}</h3>
          <div class="lib-insp-dataset-card">
            <span class="lib-insp-ds-ico">${UI_SVG.table}</span>
            <div class="lib-insp-ds-info">
              <strong title="${esc(ds.name)}">${esc(ds.name)}</strong>
              <span class="puma-num">${esc(ds.meta || "Local dataset")}</span>
            </div>
            ${ds.downloadUrl
              ? `<a class="lib-insp-dl-btn" href="${esc(ds.downloadUrl)}" download title="Download dataset" aria-label="Download ${esc(ds.name)}">${UI_SVG.download}</a>`
              : ""}
          </div>
        </section>
      `
      : (isFlow
        ? `<section class="lib-insp-section">
             <h3 class="lib-insp-label">Attached dataset</h3>
             <div class="lib-insp-muted-box">No dataset attached.</div>
           </section>`
        : "");

    const lastRunHtml = item.kind === "scenario"
      ? `
        <section class="lib-insp-section">
          <h3 class="lib-insp-label">Last run</h3>
          ${lastMeta && item.last_execution_id
            ? `<button type="button" class="lib-insp-lastrun ${esc(lastMeta.cls)}" data-lib-open-journal="${esc(item.last_execution_id)}" title="${esc(`${item.last_execution_id} · ${lastMeta.label}`)}" aria-label="${esc(`Open run ${item.last_execution_id}, ${lastMeta.label}`)}">
                 <span class="puma-num">${esc(formatShortRunLabel(item.last_execution_id))}</span>
                 <span>· ${esc(lastMeta.label)}</span>
               </button>`
            : `<span class="lib-pill">No runs yet</span>`}
        </section>
      `
      : "";

    const primaryCta = isFlow
      ? `<button type="button" class="lib-btn-cta" data-lib-open-build="${esc(item.item_key)}">${UI_SVG.play}<span>Open in Build</span></button>`
      : `<button type="button" class="lib-btn-cta" data-lib-open-full="${esc(item.item_key)}"><span>Full details →</span></button>`;

    const secondaryActions = isFlow
      ? `<div class="lib-insp-sec-row">
           ${item.kind === "scenario" ? `<button type="button" class="lib-btn lib-btn-sm" data-lib-launch-item="${esc(item.item_key)}">Launch</button>` : ""}
           <button type="button" class="lib-btn lib-btn-ghost lib-btn-sm" data-lib-open-full="${esc(item.item_key)}">Full details →</button>
         </div>`
      : (ds?.downloadUrl || ds?.previewUrl
        ? `<div class="lib-insp-sec-row">
             ${ds.previewUrl ? `<a class="lib-btn lib-btn-sm" href="${esc(ds.previewUrl)}" target="_blank" rel="noopener">Open preview</a>` : ""}
             ${ds.downloadUrl ? `<a class="lib-btn lib-btn-sm" href="${esc(ds.downloadUrl)}" download>Download .zip</a>` : ""}
           </div>`
        : "");

    return `
      <aside class="lib-inspector" aria-label="Selected item inspector">
        <div class="lib-insp-scroll">
          <div class="lib-insp-head">
            ${renderItemIcon(item, 28)}
            <h2 class="lib-insp-title" title="${esc(item.title)}">${esc(item.title)}</h2>
            <div class="lib-menu-anchor">
              <button type="button" class="lib-icon-more" data-lib-toggle-menu="${esc(menuId)}" aria-label="More actions for ${esc(item.title)}" aria-expanded="${ls.openMenuKey === menuId}">${UI_SVG.more}</button>
              ${renderOverflowMenu(item, menuId)}
            </div>
          </div>
          <p class="lib-insp-desc">${esc(truthifyItemDescription(item, graph))}</p>

          ${isFlow ? `
            <section class="lib-insp-section">
              <h3 class="lib-insp-label puma-num">Workflow (${esc(plural(graph ? graph.lanes.length : itemRoleCount(item), "lane"))})</h3>
              <div class="lib-insp-wf-box">
                ${renderWorkflowSvg(item, graph, esc, { variant: "inspector", devices: knownDevices })}
              </div>
            </section>
          ` : `
            <section class="lib-insp-section">
              <h3 class="lib-insp-label">Summary</h3>
              <div class="lib-insp-ds-summary">
                <div class="lib-pill ${item.content_origin === "user_supplied" ? "is-violet" : "is-accent"}">${esc(item.content_origin === "user_supplied" ? "User-supplied" : "Generated")}</div>
                <span class="lib-muted puma-num" style="font-size:12px">${esc(formatDateShort(item.created_at))}</span>
              </div>
              ${item.manifest_sha256 ? `<div class="lib-insp-hash puma-mono" title="${esc(item.manifest_sha256)}">SHA-256: ${esc(item.manifest_sha256.slice(0, 16))}…</div>` : ""}
            </section>
          `}

          ${rolesHtml}
          ${devicesHtml}
          ${datasetHtml}
          ${lastRunHtml}
        </div>
        <div class="lib-insp-foot">
          ${primaryCta}
          ${secondaryActions}
        </div>
      </aside>
    `;
  }

  // ---- Full Hero Detail Drill-In ----
  function renderManageMenu(item) {
    if (!ls.manageOpen) return "";
    const manual = ls.collections.filter((c) => !c.is_builtin);
    const inSet = new Set(item.manual_collection_ids || []);
    return `
      <div class="lib-popover" role="menu" aria-label="Manage collections">
        <div class="lib-popover-title">Collections</div>
        ${manual.length
          ? manual.map((c) => `
              <label class="lib-popover-check">
                <input type="checkbox" data-lib-toggle-membership="${esc(c.collection_id)}" data-lib-membership-item="${esc(item.item_key)}" ${inSet.has(c.collection_id) ? "checked" : ""}>
                <span>${esc(c.name)}</span>
              </label>`).join("")
          : `<div class="lib-side-empty">No custom collections yet.</div>`}
        <button type="button" class="lib-btn lib-btn-sm" style="margin-top:4px" data-lib-manage-new-col>+ Create collection</button>
      </div>
    `;
  }

  function renderDeviceCompatibilityPanel(item) {
    const matrix = Array.isArray(item.device_matrix) ? item.device_matrix : [];
    return `
      <section class="lib-panel">
        <div class="lib-panel-head">
          <h3>Device compatibility</h3>
          <span class="lib-muted puma-num" style="font-size:11.5px">${esc(plural(item.eligible_count || 0, "eligible device"))} of ${esc(matrix.length)}</span>
        </div>
        ${matrix.length
          ? `<div class="lib-compat-list">
              ${matrix.map((d) => {
                const sm = deviceStatusMeta(d);
                const env = deviceEnvKind(d);
                const reasons = Array.isArray(d.reasons) ? d.reasons.filter(Boolean) : [];
                const missing = Array.isArray(d.missing_apps) ? d.missing_apps : [];
                const drift = Array.isArray(d.drift_details) ? d.drift_details : [];
                return `<div class="lib-compat-row">
                  <div class="lib-compat-info">
                    <div class="lib-compat-title">
                      <span class="lib-pill ${esc(sm.cls)}">${esc(sm.label)}</span>
                      <span>${esc(d.display_name || d.device_id)}</span>
                      <span class="lib-pill">${esc(env === "virtual" ? "Virtual" : env === "synthetic" ? "Synthetic" : "Physical")}</span>
                      ${d.platform && d.platform !== "unknown" ? `<span class="lib-muted" style="font-size:11px;font-weight:500">${esc(d.platform)}</span>` : ""}
                    </div>
                    <div class="lib-muted" style="font-size:12px">${esc(reasons.join(" ") || "No extra notes.")}</div>
                    ${missing.length ? `<div class="lib-muted" style="font-size:11.5px">Missing apps: ${esc(missing.join(", "))}</div>` : ""}
                    ${drift.length ? `<div class="lib-muted" style="font-size:11.5px">Version drift: ${esc(drift.map((dr) => `${dr.app} (${dr.installed_version || "?"} vs ${dr.reference_version || "?"})`).join(", "))}</div>` : ""}
                  </div>
                  <button type="button" class="lib-btn lib-btn-sm" data-lib-inspect-device="${esc(d.device_id)}">Inspect in Device Manager</button>
                </div>`;
              }).join("")}
            </div>`
          : `<p class="lib-muted" style="margin:0">No registered devices yet. Register a device in Device Manager or run a dry-run simulation.</p>`}
      </section>
    `;
  }

  function renderNotesPanel(item) {
    return `
      <section class="lib-panel">
        <div class="lib-panel-head">
          <h3>Notes &amp; tags</h3>
        </div>
        <label class="lib-field">Notes
          <textarea class="lib-textarea" data-lib-note-input placeholder="Practitioner notes for this item…">${esc(ls.noteDraft)}</textarea>
        </label>
        <label class="lib-field">Tags (comma-separated)
          <input type="text" class="lib-input" data-lib-tags-input value="${esc(ls.tagsDraft)}" placeholder="e.g. regression, pilot, android15">
        </label>
        <div class="lib-action-group">
          <button type="button" class="lib-btn lib-btn-primary lib-btn-sm" data-lib-save-notes="${esc(item.item_key)}" ${ls.noteSaving ? "disabled" : ""}>${ls.noteSaving ? "Saving…" : "Save notes"}</button>
        </div>
      </section>
    `;
  }

  function renderHeroDetail() {
    const matchedDetail = ls.detail?.item?.item_key === ls.selectedItemKey ? ls.detail : null;
    const item = matchedDetail?.item || ls.itemMap.get(ls.selectedItemKey);
    if (ls.detailLoading && !item) {
      return `<div class="lib-pane-inner"><div class="lib-empty"><span class="lib-spin"></span><p>Loading details…</p></div></div>`;
    }
    if (ls.detailError && !item) {
      return `<div class="lib-pane-inner">
        <button type="button" class="lib-btn lib-btn-sm" data-lib-close-detail style="align-self:flex-start">← Back</button>
        <div class="lib-callout is-bad">${esc(ls.detailError)}</div>
      </div>`;
    }
    if (!item) return renderScenarioBrowser();

    const badge = itemBadgeMeta(item);
    const kindLbl = itemKindLabel(item);
    const reqApps = Array.isArray(item.required_apps) ? item.required_apps : [];
    const runs = Array.isArray(matchedDetail?.runs) ? matchedDetail.runs : [];
    const dlUrl = safeDownloadUrl(item.download_url);
    const prevUrl = safePreviewUrl(item.preview_url);
    const briefUrl = safePreviewUrl(item.case_brief_local_url);
    const backLabel = ls.tab === "datasets"
      ? "← Back to Datasets & Packs"
      : ls.tab === "collections"
        ? `← Back to ${ls.colMap.get(ls.collectionId)?.name || "Collections"}`
        : "← Back to Scenario Browser";

    let actionLeft = "";
    let kpis = "";
    let bodyHtml = "";

    if (item.kind === "scenario") {
      const lastOutcome = item.last_execution_status ? runStateMeta(item.last_execution_status).label : "Never run";
      actionLeft = `
        <button type="button" class="lib-btn lib-btn-primary" data-lib-open-build="${esc(item.item_key)}">${UI_SVG.play}<span>Open in Build</span></button>
        <button type="button" class="lib-btn lib-btn-launch" data-lib-launch-item="${esc(item.item_key)}">Launch scenario</button>
        <button type="button" class="lib-btn" data-lib-rename-scenario="${esc(item.item_key)}">Rename</button>
        <span class="lib-pill puma-num">Rev ${esc(item.revision || 1)}</span>
      `;
      kpis = `
        <div class="lib-kpi-row">
          <div class="lib-kpi"><span class="lib-kpi-label">Eligible devices</span><span class="lib-kpi-value puma-num">${esc(item.eligible_count || 0)}</span><span class="lib-kpi-sub">Ready or ready with drift</span></div>
          <div class="lib-kpi"><span class="lib-kpi-label">Required apps</span><span class="lib-kpi-value puma-num">${esc(reqApps.length)}</span><span class="lib-kpi-sub">${esc(plural(item.node_count || 0, "node"))} in scenario</span></div>
          <div class="lib-kpi"><span class="lib-kpi-label">Recorded runs</span><span class="lib-kpi-value puma-num">${esc(item.execution_count || 0)}</span><span class="lib-kpi-sub">Live scenario history</span></div>
          <div class="lib-kpi"><span class="lib-kpi-label">Last outcome</span><span class="lib-kpi-value" style="font-size:16px">${esc(lastOutcome)}</span><span class="lib-kpi-sub puma-num">${esc(formatDateShort(item.last_executed_at))}</span></div>
        </div>
      `;
      bodyHtml = `
        <div class="lib-detail-grid">
          <div style="display:flex;flex-direction:column;gap:16px">
            ${renderDeviceCompatibilityPanel(item)}
            <section class="lib-panel">
              <div class="lib-panel-head">
                <h3>Execution &amp; Journal history</h3>
                <span class="lib-muted puma-num" style="font-size:11.5px">${esc(plural(runs.length, "run"))}</span>
              </div>
              ${runs.length
                ? `<div class="lib-table-wrap">
                    <table class="lib-table">
                      <thead><tr><th>Run</th><th>State</th><th>Started</th><th>Summary</th><th></th></tr></thead>
                      <tbody>
                        ${runs.map((r) => {
                          const sm = runStateMeta(r.state);
                          return `<tr class="is-clickable" data-lib-open-journal="${esc(r.id)}" tabindex="0">
                            <td class="puma-mono">${esc(r.id)}<div class="lib-muted" style="font-size:11px">Rev ${esc(r.scenario_revision || item.revision || 1)}</div></td>
                            <td><span class="lib-pill ${esc(sm.cls)}">${esc(sm.label)}</span></td>
                            <td class="lib-muted puma-num">${esc(formatDateShort(r.started_at))}</td>
                            <td class="lib-muted">${esc(r.summary || "—")}</td>
                            <td><button type="button" class="lib-btn lib-btn-sm" data-lib-open-journal="${esc(r.id)}">Journal →</button></td>
                          </tr>`;
                        }).join("")}
                      </tbody>
                    </table>
                  </div>`
                : `<p class="lib-muted" style="margin:0">No runs recorded for this scenario yet. Click Launch scenario to start a run.</p>`}
            </section>
          </div>
          <div style="display:flex;flex-direction:column;gap:16px">
            <section class="lib-panel">
              <h3>Required apps</h3>
              ${reqApps.length
                ? `<div class="lib-chip-row">${reqApps.map((a) => `<span class="lib-pill is-accent">${esc(humanAppLabel(a))}</span>`).join("")}</div>`
                : `<p class="lib-muted" style="margin:0">No application requirements detected.</p>`}
            </section>
            ${renderNotesPanel(item)}
          </div>
        </div>
      `;
    } else if (item.kind === "blueprint") {
      const bpSteps = Array.isArray(matchedDetail?.blueprint?.steps) ? matchedDetail.blueprint.steps : [];
      actionLeft = `
        <button type="button" class="lib-btn lib-btn-primary" data-lib-open-build="${esc(item.item_key)}">${UI_SVG.play}<span>Open in Build</span></button>
        <button type="button" class="lib-btn" data-lib-dup-bp="${esc(item.item_key)}">Duplicate</button>
        <span class="lib-pill puma-num">v${esc(item.version || "1.0")}</span>
        ${item.book_name ? `<span class="lib-pill">${esc(item.book_name)}</span>` : ""}
      `;
      kpis = `
        <div class="lib-kpi-row">
          <div class="lib-kpi"><span class="lib-kpi-label">Steps</span><span class="lib-kpi-value puma-num">${esc(item.step_count || bpSteps.length)}</span><span class="lib-kpi-sub">Reusable actions</span></div>
          <div class="lib-kpi"><span class="lib-kpi-label">Roles</span><span class="lib-kpi-value puma-num">${esc(item.role_count || 1)}</span><span class="lib-kpi-sub">Phone bindings</span></div>
          <div class="lib-kpi"><span class="lib-kpi-label">Required apps</span><span class="lib-kpi-value puma-num">${esc(reqApps.length)}</span><span class="lib-kpi-sub">${esc(item.category || "General")}</span></div>
          <div class="lib-kpi"><span class="lib-kpi-label">Eligible devices</span><span class="lib-kpi-value puma-num">${esc(item.eligible_count || 0)}</span><span class="lib-kpi-sub">Ready or ready with drift</span></div>
        </div>
      `;
      bodyHtml = `
        <div class="lib-detail-grid">
          <div style="display:flex;flex-direction:column;gap:16px">
            ${renderDeviceCompatibilityPanel(item)}
            ${bpSteps.length ? `
              <details class="lib-expander" open>
                <summary>Blueprint steps (${esc(bpSteps.length)})</summary>
                <div class="lib-expander-body">
                  <div class="lib-table-wrap">
                    <table class="lib-table">
                      <thead><tr><th>#</th><th>App / kind</th><th>Action</th><th>Label</th></tr></thead>
                      <tbody>
                        ${bpSteps.map((s, idx) => `<tr>
                          <td class="lib-muted puma-num">${esc(idx + 1)}</td>
                          <td class="puma-mono">${esc(s.app_id || s.kind || "step")}</td>
                          <td class="puma-mono">${esc(s.action_id || s.action || "—")}</td>
                          <td>${esc(s.label || s.title || "—")}</td>
                        </tr>`).join("")}
                      </tbody>
                    </table>
                  </div>
                </div>
              </details>` : ""}
          </div>
          <div style="display:flex;flex-direction:column;gap:16px">
            <section class="lib-panel">
              <h3>Required apps</h3>
              ${reqApps.length
                ? `<div class="lib-chip-row">${reqApps.map((a) => `<span class="lib-pill is-accent">${esc(humanAppLabel(a))}</span>`).join("")}</div>`
                : `<p class="lib-muted" style="margin:0">No application requirements detected.</p>`}
            </section>
            ${renderNotesPanel(item)}
          </div>
        </div>
      `;
    } else {
      const isGenerated = item.content_origin === "generated";
      const counts = item.counts || {};
      const warnings = Array.isArray(item.warnings) ? item.warnings : [];
      const previewItems = Array.isArray(item.items_preview) ? item.items_preview : [];
      const suggested = Array.isArray(item.suggested_actions) ? item.suggested_actions : [];
      const srcFiles = Array.isArray(item.source_filenames) ? item.source_filenames : [];

      actionLeft = `
        <span class="lib-pill ${isGenerated ? "is-accent" : "is-violet"}">${esc(isGenerated ? "Generated" : "User-supplied")}</span>
        ${isGenerated && item.seed !== null && item.seed !== undefined
          ? `<button type="button" class="lib-pill is-good is-btn puma-num" data-lib-copy="${esc(item.seed)}" data-lib-copy-label="Seed" title="Copy seed">Seed #${esc(item.seed)} · Copy</button>`
          : ""}
        ${prevUrl ? `<a class="lib-btn lib-btn-sm" href="${esc(prevUrl)}" target="_blank" rel="noopener">Open preview</a>` : ""}
        ${briefUrl ? `<a class="lib-btn lib-btn-sm" href="${esc(briefUrl)}" target="_blank" rel="noopener">Open case brief</a>` : ""}
        ${dlUrl ? `<a class="lib-btn lib-btn-primary lib-btn-sm" href="${esc(dlUrl)}" download>Download .zip</a>` : ""}
        ${item.local_path ? `<button type="button" class="lib-btn lib-btn-sm" data-lib-copy="${esc(item.local_path)}" data-lib-copy-label="Folder path">Copy folder path</button>` : ""}
        ${typeof onStageToVm === "function" ? `<button type="button" class="lib-btn lib-btn-sm" data-lib-stage-vm="${esc(item.item_key)}">Stage to virtual phone</button>` : ""}
        ${ls.confirmDeleteKey === item.item_key
          ? `<span class="lib-inline-confirm">
              <span>Delete dataset from disk?</span>
              <button type="button" class="lib-btn lib-btn-danger lib-btn-sm" data-lib-confirm-del-ds="${esc(item.item_key)}">Delete</button>
              <button type="button" class="lib-btn lib-btn-ghost lib-btn-sm" data-lib-cancel-del-ds>Cancel</button>
            </span>`
          : `<button type="button" class="lib-btn lib-btn-danger lib-btn-sm" data-lib-ask-del-ds="${esc(item.item_key)}">Delete</button>`}
      `;

      kpis = isGenerated
        ? `<div class="lib-kpi-row">
            <div class="lib-kpi"><span class="lib-kpi-label">Personas</span><span class="lib-kpi-value puma-num">${esc(counts.personas || 0)}</span></div>
            <div class="lib-kpi"><span class="lib-kpi-label">Messages</span><span class="lib-kpi-value puma-num">${esc(counts.messages || 0)}</span></div>
            <div class="lib-kpi"><span class="lib-kpi-label">Images</span><span class="lib-kpi-value puma-num">${esc(counts.images || 0)}</span></div>
            <div class="lib-kpi"><span class="lib-kpi-label">Videos</span><span class="lib-kpi-value puma-num">${esc(counts.videos || 0)}</span></div>
            <div class="lib-kpi"><span class="lib-kpi-label">Docs</span><span class="lib-kpi-value puma-num">${esc(counts.docs ?? (Number(counts.documents || 0) + Number(counts.notes || 0)))}</span></div>
          </div>`
        : `<div class="lib-kpi-row">
            <div class="lib-kpi"><span class="lib-kpi-label">Items</span><span class="lib-kpi-value puma-num">${esc(counts.items || 0)}</span></div>
            <div class="lib-kpi"><span class="lib-kpi-label">Files</span><span class="lib-kpi-value puma-num">${esc(counts.files || srcFiles.length || 0)}</span></div>
            <div class="lib-kpi"><span class="lib-kpi-label">Format</span><span class="lib-kpi-value" style="font-size:16px">${esc(String(item.detected_kind || "data").toUpperCase())}</span></div>
            <div class="lib-kpi"><span class="lib-kpi-label">Warnings</span><span class="lib-kpi-value puma-num">${esc(counts.warnings ?? warnings.length)}</span></div>
          </div>`;

      bodyHtml = `
        <div class="lib-detail-grid">
          <div style="display:flex;flex-direction:column;gap:16px">
            <section class="lib-panel">
              <h3>Provenance &amp; integrity</h3>
              <dl class="lib-meta-kv">
                <dt>Dataset ID</dt><dd class="puma-mono">${esc(item.entity_id)}</dd>
                <dt>Origin</dt><dd>${esc(isGenerated ? "Offline deterministic generator (synthetic)" : "User-supplied dataset import")}</dd>
                <dt>Created</dt><dd class="puma-num">${esc(formatDateShort(item.created_at))}</dd>
                ${item.local_path ? `<dt>Folder path</dt><dd class="puma-mono">${esc(item.local_path)}</dd>` : ""}
                ${item.manifest_sha256 ? `<dt>Manifest SHA-256</dt><dd><div class="lib-digest-row"><span class="puma-mono">${esc(item.manifest_sha256)}</span><button type="button" class="lib-btn lib-btn-sm" data-lib-copy="${esc(item.manifest_sha256)}" data-lib-copy-label="SHA-256 digest">Copy</button></div></dd>` : ""}
                ${srcFiles.length ? `<dt>Source files</dt><dd>${esc(srcFiles.join(", "))}</dd>` : ""}
              </dl>
            </section>
            ${warnings.length ? `
              <div class="lib-callout is-warn">
                <strong>Import warnings (${esc(warnings.length)})</strong>
                <ul style="margin:6px 0 0 18px;padding:0">
                  ${warnings.slice(0, 10).map((w) => `<li>${esc(typeof w === "string" ? w : JSON.stringify(w))}</li>`).join("")}
                </ul>
              </div>` : ""}
            ${previewItems.length ? `
              <section class="lib-panel">
                <h3>Sample records (${esc(previewItems.length)})</h3>
                <div style="display:flex;flex-direction:column;gap:6px">
                  ${previewItems.slice(0, 8).map((pi) => `
                    <div class="lib-msg-preview">
                      <div class="puma-mono lib-muted" style="font-size:11px">${esc(pi.kind || pi.type || "record")} ${pi.filename ? `· ${esc(pi.filename)}` : ""}</div>
                      <div>${esc(pi.body || pi.text || pi.title || pi.relative_path || JSON.stringify(pi).slice(0, 180))}</div>
                    </div>`).join("")}
                </div>
              </section>` : ""}
            ${suggested.length ? `
              <details class="lib-expander">
                <summary>Suggested actions (${esc(suggested.length)})</summary>
                <div class="lib-expander-body">
                  <ul style="margin:0 0 0 18px;padding:0;font-size:12px">
                    ${suggested.slice(0, 12).map((sa) => `<li><span class="puma-mono">${esc(sa.app_id || "manual")}.${esc(sa.action_id || sa.kind || "step")}</span> — ${esc(sa.label || sa.description || "Review in Build")}</li>`).join("")}
                  </ul>
                </div>
              </details>` : ""}
          </div>
          <div style="display:flex;flex-direction:column;gap:16px">
            ${renderNotesPanel(item)}
          </div>
        </div>
      `;
    }

    return `
      <div class="lib-pane-inner">
        <div class="lib-breadcrumb">
          <button type="button" class="lib-btn lib-btn-ghost lib-btn-sm" data-lib-close-detail>${esc(backLabel)}</button>
          <span class="lib-muted puma-mono" style="font-size:11px">${esc(item.item_key)}</span>
        </div>
        <article class="lib-hero-card">
          <div class="lib-hero-banner">
            <div class="lib-hero-bg">${renderHeroBannerPatternSvg(item)}</div>
            <div class="lib-hero-content">
              <div class="lib-hero-icon-box">${renderItemIcon(item, 42)}</div>
              <div class="lib-hero-titles">
                <div class="lib-hero-badges">
                  <span class="lib-hero-tag">${esc(kindLbl)}</span>
                  <span class="lib-pill ${esc(badge.cls)}">${esc(badge.label)}</span>
                  ${item.kind === "scenario" ? `<span class="lib-hero-tag puma-num">Rev ${esc(item.revision || 1)}</span>` : ""}
                  ${item.is_favorite ? `<span class="lib-hero-tag">★ Favourited</span>` : ""}
                </div>
                <h1>${esc(item.title)}</h1>
                <p>${esc(item.description || formatCardSubtitle(item))}</p>
              </div>
            </div>
          </div>
          <div class="lib-action-bar">
            <div class="lib-action-group">${actionLeft}</div>
            <div class="lib-action-group">
              <button type="button" class="lib-btn ${item.is_favorite ? "is-active" : ""}" data-lib-toggle-fav="${esc(item.item_key)}" aria-pressed="${Boolean(item.is_favorite)}">${item.is_favorite ? "★ Favourited" : "☆ Favourite"}</button>
              <div class="lib-menu-anchor">
                <button type="button" class="lib-btn" data-lib-toggle-manage aria-expanded="${ls.manageOpen}">Manage ▾</button>
                ${renderManageMenu(item)}
              </div>
            </div>
          </div>
        </article>
        ${kpis}
        ${bodyHtml}
      </div>
    `;
  }

  function renderErrorBanner() {
    if (!ls.error) return "";
    return `
      <div class="lib-callout is-bad lib-error-banner" role="alert">
        <span>${esc(ls.error)}</span>
        <button type="button" class="lib-btn lib-btn-sm" data-lib-retry-load>Retry</button>
      </div>
    `;
  }

  function renderMainContent() {
    if (ls.loading && !ls.initialized) {
      return `<div class="lib-browser-inner"><div class="lib-empty"><span class="lib-spin"></span><p>Loading Library…</p></div></div>`;
    }
    const errBanner = renderErrorBanner();
    let content = "";
    if (ls.detailViewOpen && ls.selectedItemKey) content = renderHeroDetail();
    else if (ls.tab === "collections") content = renderCollectionsView();
    else if (ls.tab === "datasets") content = renderDatasetsView();
    else content = renderScenarioBrowser();
    return errBanner ? `${errBanner}${content}` : content;
  }

  // ---- Modals (Wada 179 styled, focus-trapped, Escape-dismissible) ----
  function renderCreateCollectionModal() {
    return `
      <div class="lib-modal-backdrop" data-lib-modal-backdrop>
        <div class="lib-modal is-narrow puma-dialog" role="dialog" aria-modal="true" aria-labelledby="lib-newcol-title">
          <div class="lib-modal-head">
            <div>
              <h2 id="lib-newcol-title">Create collection</h2>
              <p>Group scenarios, blueprints, and datasets into a custom Library collection.</p>
            </div>
            <button type="button" class="lib-btn lib-btn-ghost lib-btn-icon" data-lib-close-modal aria-label="Close">×</button>
          </div>
          <form data-lib-new-col-form>
            <div class="lib-modal-body">
              <label class="lib-field">Collection name
                <input type="text" class="lib-input" data-lib-new-col-input maxlength="80" placeholder="e.g. Messaging regression" value="${esc(ls.newCollectionName)}" required>
              </label>
              ${ls.modalError ? `<div class="lib-callout is-bad">${esc(ls.modalError)}</div>` : ""}
            </div>
            <div class="lib-modal-foot">
              <button type="button" class="lib-btn" data-lib-close-modal>Cancel</button>
              <button type="submit" class="lib-btn lib-btn-primary">Create collection</button>
            </div>
          </form>
        </div>
      </div>
    `;
  }

  function renderLaunchModal() {
    const l = ls.launch;
    const item = l.item;
    if (!item) return "";
    const matrix = Array.isArray(item.device_matrix) ? item.device_matrix : [];
    const phys = matrix.filter((d) => deviceEnvKind(d) === "physical");
    const virt = matrix.filter((d) => deviceEnvKind(d) === "virtual");
    const devicesForMode = l.targetMode === "physical" ? phys : l.targetMode === "virtual" ? virt : [];
    const datasets = ls.items.filter((i) => i.kind === "dataset");
    const needsDevice = l.targetMode !== "dry_run";
    const selectedDev = devicesForMode.find((d) => d.device_id === l.deviceId);
    const canLaunch = !l.launching && (!needsDevice || Boolean(selectedDev?.eligible));

    return `
      <div class="lib-modal-backdrop" data-lib-modal-backdrop>
        <div class="lib-modal puma-dialog" role="dialog" aria-modal="true" aria-labelledby="lib-launch-title">
          <div class="lib-modal-head">
            <div>
              <h2 id="lib-launch-title">Launch scenario</h2>
              <p>${esc(item.title)} · Rev ${esc(item.revision || 1)}</p>
            </div>
            <button type="button" class="lib-btn lib-btn-ghost lib-btn-icon" data-lib-close-modal aria-label="Close">×</button>
          </div>
          <div class="lib-modal-body">
            <div>
              <div class="lib-field" style="margin-bottom:6px">Target mode</div>
              <div class="lib-mode-grid" role="radiogroup" aria-label="Target mode">
                <button type="button" class="lib-mode-btn ${l.targetMode === "physical" ? "is-active" : ""}" data-lib-launch-mode="physical" aria-pressed="${l.targetMode === "physical"}">
                  <strong>Physical phone</strong>
                  <span>USB or wireless handset</span>
                </button>
                <button type="button" class="lib-mode-btn ${l.targetMode === "virtual" ? "is-active" : ""}" data-lib-launch-mode="virtual" aria-pressed="${l.targetMode === "virtual"}">
                  <strong>Virtual phone</strong>
                  <span>Local Android emulator</span>
                </button>
                <button type="button" class="lib-mode-btn ${l.targetMode === "dry_run" ? "is-active" : ""}" data-lib-launch-mode="dry_run" aria-pressed="${l.targetMode === "dry_run"}">
                  <strong>Dry-run simulation</strong>
                  <span>No phone reserved or changed</span>
                </button>
              </div>
            </div>

            ${l.targetMode === "dry_run"
              ? `<div class="lib-callout is-accent">Runs a local dry-run simulation without reserving, connecting to, or modifying any physical or virtual phone.</div>`
              : `<div>
                  <div class="lib-panel-head" style="margin-bottom:6px">
                    <span class="lib-field" style="margin:0">${l.targetMode === "physical" ? "Physical phones" : "Virtual phones"}</span>
                    <button type="button" class="lib-btn lib-btn-ghost lib-btn-sm" data-lib-inspect-device="">Open Device Manager</button>
                  </div>
                  ${devicesForMode.length
                    ? `<div class="lib-device-radios">
                        ${devicesForMode.map((d) => {
                          const sm = deviceStatusMeta(d);
                          const disabled = !d.eligible;
                          const checked = l.deviceId === d.device_id && !disabled;
                          const reasons = Array.isArray(d.reasons) ? d.reasons.join(" ") : "";
                          return `<label class="lib-device-option ${checked ? "is-selected" : ""} ${disabled ? "is-disabled" : ""}">
                            <input type="radio" name="lib-launch-dev" value="${esc(d.device_id)}" ${checked ? "checked" : ""} ${disabled ? "disabled" : ""} data-lib-launch-dev="${esc(d.device_id)}">
                            <div style="flex:1 1 auto;min-width:0">
                              <div class="lib-compat-title">
                                <span>${esc(d.display_name || d.device_id)}</span>
                                <span class="lib-pill ${esc(sm.cls)}">${esc(sm.label)}</span>
                                <span class="puma-mono lib-muted" style="font-size:11px">${esc(d.device_id)}</span>
                              </div>
                              <div class="lib-muted" style="font-size:11.5px;margin-top:2px">${esc(reasons || "No extra notes.")}</div>
                            </div>
                          </label>`;
                        }).join("")}
                      </div>`
                    : `<div class="lib-callout is-warn">No ${l.targetMode === "physical" ? "physical" : "virtual"} phones are registered yet. Switch to Dry-run simulation or open Device Manager to register one.</div>`}
                </div>`}

            <label class="lib-field">Attach dataset (optional)
              <select class="lib-select" data-lib-launch-dataset>
                <option value="">None</option>
                ${datasets.map((ds) => {
                  const tag = ds.content_origin === "user_supplied" ? "User-supplied" : "Generated";
                  return `<option value="${esc(ds.entity_id)}" ${l.datasetId === ds.entity_id ? "selected" : ""}>[${esc(tag)}] ${esc(ds.title)}</option>`;
                }).join("")}
              </select>
            </label>

            ${ls.modalError ? `<div class="lib-callout is-bad">${esc(ls.modalError)}</div>` : ""}
            ${l.statusMessage ? `<div class="lib-callout is-good">${esc(l.statusMessage)}</div>` : ""}
          </div>
          <div class="lib-modal-foot">
            ${l.launching
              ? `<span id="lib-launch-disabled-reason" class="lib-foot-note">Launching scenario…</span>`
              : (needsDevice && !selectedDev?.eligible ? `<span id="lib-launch-disabled-reason" class="lib-foot-note">Select an eligible device or choose Dry-run simulation.</span>` : "")}
            <button type="button" class="lib-btn" data-lib-close-modal ${l.launching ? "disabled" : ""}>Cancel</button>
            <button type="button" class="lib-btn lib-btn-launch" style="height:32px" data-lib-confirm-launch ${canLaunch ? "" : 'disabled aria-describedby="lib-launch-disabled-reason"'}>
              ${l.launching ? `<span class="lib-spin"></span> Launching…` : `${UI_SVG.play}<span>Launch</span>`}
            </button>
          </div>
        </div>
      </div>
    `;
  }

  function renderGenerateModal() {
    const g = ls.gen;
    const cfg = g.config || BUILTIN_DEFAULT_CONFIG;
    const res = g.result;
    const counts = res?.manifest?.summary_counts || {};
    const prev = res?.preview || {};
    const thumbs = Array.isArray(prev.images) ? prev.images.slice(0, 6) : [];
    const sampleMsgs = (prev.conversations?.threads || []).flatMap((t) => t.messages || []).slice(0, 4);
    const prevUrl = safePreviewUrl(res?.preview_url);
    const briefUrl = safePreviewUrl(res?.case_brief_local_url);
    const dlUrl = safeDownloadUrl(res?.download_url);

    return `
      <div class="lib-modal-backdrop" data-lib-modal-backdrop>
        <div class="lib-modal is-wide puma-dialog" role="dialog" aria-modal="true" aria-labelledby="lib-gen-title">
          <div class="lib-modal-head">
            <div>
              <h2 id="lib-gen-title">Generate test data</h2>
              <p>Creates a local deterministic synthetic dataset with fictional UK drama numbers and .example addresses.</p>
            </div>
            <button type="button" class="lib-btn lib-btn-ghost lib-btn-icon" data-lib-close-modal aria-label="Close">×</button>
          </div>
          <div class="lib-modal-body">
            <div class="lib-preset-grid" role="group" aria-label="Dataset presets">
              ${GENERATOR_PRESETS.map((p) => `
                <button type="button" class="lib-preset-card ${g.presetId === p.id ? "is-active" : ""}" data-lib-gen-preset="${esc(p.id)}">
                  <strong>${esc(p.label)}</strong>
                  <span>${esc(p.description)}</span>
                </button>`).join("")}
            </div>

            <div class="lib-form-grid" style="align-items:end">
              <label class="lib-field" style="grid-column: span 2">Topic / theme
                <input type="text" class="lib-input" data-lib-gen-cfg="conversation_theme" maxlength="120" value="${esc(cfg.conversation_theme || "")}" placeholder="e.g. harbour bench kit check">
              </label>
              <div class="lib-field">Size
                <div class="lib-segmented" role="group" aria-label="Dataset size">
                  <button type="button" class="lib-seg-btn ${g.sizeId === "small" ? "is-active" : ""}" data-lib-gen-size="small">Small</button>
                  <button type="button" class="lib-seg-btn ${g.sizeId === "medium" ? "is-active" : ""}" data-lib-gen-size="medium">Medium</button>
                  <button type="button" class="lib-seg-btn ${g.sizeId === "large" ? "is-active" : ""}" data-lib-gen-size="large">Large</button>
                </div>
              </div>
            </div>

            ${ls.modalError ? `<div class="lib-callout is-bad">${esc(ls.modalError)}</div>` : ""}
            ${g.loading ? `<div class="lib-callout is-accent" style="display:flex;align-items:center;gap:8px"><span class="lib-spin"></span> Generating local synthetic dataset…</div>` : ""}
            ${res ? `
              <section class="lib-gen-result" aria-live="polite">
                <div class="lib-panel-head">
                  <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
                    <strong>Dataset saved to Datasets &amp; Packs</strong>
                    <button type="button" class="lib-pill is-good is-btn puma-num" data-lib-copy="${esc(res.manifest?.seed ?? cfg.seed)}" data-lib-copy-label="Seed">Seed #${esc(res.manifest?.seed ?? cfg.seed)} · Copy</button>
                  </div>
                  <span class="puma-mono lib-muted" style="font-size:11px">${esc(res.bundle_id || "")}</span>
                </div>
                <div class="lib-chip-row">
                  <span class="lib-pill puma-num">${esc(plural(counts.participants || 0, "persona"))}</span>
                  <span class="lib-pill puma-num">${esc(plural(counts.messages || 0, "message"))}</span>
                  <span class="lib-pill puma-num">${esc(plural(counts.images || 0, "image"))}</span>
                  <span class="lib-pill puma-num">${esc(plural(counts.videos || 0, "video"))}</span>
                  <span class="lib-pill puma-num">${esc(plural(Number(counts.documents || 0) + Number(counts.notes || 0), "doc"))}</span>
                </div>
                <div class="lib-action-group">
                  ${dlUrl ? `<a class="lib-btn lib-btn-primary lib-btn-sm" href="${esc(dlUrl)}" download>Download .zip</a>` : ""}
                  ${res.local_path ? `<button type="button" class="lib-btn lib-btn-sm" data-lib-copy="${esc(res.local_path)}" data-lib-copy-label="Folder path">Copy folder path</button>` : ""}
                  ${prevUrl ? `<a class="lib-btn lib-btn-sm" href="${esc(prevUrl)}" target="_blank" rel="noopener">Open preview</a>` : ""}
                  ${briefUrl ? `<a class="lib-btn lib-btn-sm" href="${esc(briefUrl)}" target="_blank" rel="noopener">Open case brief</a>` : ""}
                  ${res.bundle_id ? `<button type="button" class="lib-btn lib-btn-sm" data-lib-inspect-gen-bundle="${esc(res.bundle_id)}">Inspect dataset details</button>` : ""}
                </div>
                ${thumbs.length ? `
                  <div class="lib-thumb-grid">
                    ${thumbs.map((img) => {
                      const uri = safePngUri(img.data_uri);
                      return `<div class="lib-thumb">
                        ${uri ? `<img src="${uri}" alt="${esc(img.filename)}">` : ""}
                        <span class="puma-mono lib-muted" style="font-size:10.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(img.filename)}</span>
                      </div>`;
                    }).join("")}
                  </div>` : ""}
                ${sampleMsgs.length ? `
                  <div style="display:flex;flex-direction:column;gap:5px">
                    ${sampleMsgs.map((m) => `<div class="lib-msg-preview">
                      <div class="lib-muted puma-mono" style="font-size:10.5px">${esc(m.sender_id)} → ${esc(m.recipient_id)}</div>
                      <div>${esc(m.body)}</div>
                    </div>`).join("")}
                  </div>` : ""}
              </section>` : ""}

            <details class="lib-expander" ${g.advancedOpen ? "open" : ""} data-lib-gen-advanced>
              <summary>Reproducibility &amp; advanced</summary>
              <div class="lib-expander-body">
                <div class="lib-form-grid">
                  <label class="lib-field">Seed
                    <div style="display:flex;gap:6px">
                      <input type="number" class="lib-input puma-mono" style="flex:1 1 auto" data-lib-gen-num="seed" value="${esc(cfg.seed ?? 42)}">
                      <button type="button" class="lib-btn lib-btn-sm" data-lib-gen-rand-seed>Randomise</button>
                    </div>
                  </label>
                  <label class="lib-field">Messages (1–200)
                    <input type="number" min="1" max="200" class="lib-input puma-num" data-lib-gen-num="message_count" value="${esc(cfg.message_count ?? 8)}">
                  </label>
                  <label class="lib-field">PNG images (1–24)
                    <input type="number" min="1" max="24" class="lib-input puma-num" data-lib-gen-num="media_count" value="${esc(cfg.media_count ?? 2)}">
                  </label>
                  <label class="lib-field">Documents (1–16)
                    <input type="number" min="1" max="16" class="lib-input puma-num" data-lib-gen-num="document_count" value="${esc(cfg.document_count ?? 2)}">
                  </label>
                  <label class="lib-field">Videos (0–8)
                    <input type="number" min="0" max="8" class="lib-input puma-num" data-lib-gen-num="video_count" value="${esc(cfg.video_count ?? 0)}">
                  </label>
                  <label class="lib-field">Timeline hours (1–720)
                    <input type="number" min="1" max="720" class="lib-input puma-num" data-lib-gen-num="relative_timeline_hours" value="${esc(cfg.relative_timeline_hours ?? 4)}">
                  </label>
                </div>

                <div>
                  <div class="lib-field" style="margin-bottom:5px">Applications</div>
                  <div class="lib-checks">
                    ${ALLOWED_APPS.map((a) => `
                      <label><input type="checkbox" data-lib-gen-app="${esc(a.id)}" ${(cfg.applications || []).includes(a.id) ? "checked" : ""}> ${esc(a.label)}</label>`).join("")}
                  </div>
                </div>

                <div>
                  <div class="lib-panel-head" style="margin-bottom:6px">
                    <span class="lib-field" style="margin:0">Participants (UK drama 07700 900xxx &amp; .example)</span>
                    <button type="button" class="lib-btn lib-btn-sm" data-lib-gen-add-p>+ Add participant</button>
                  </div>
                  <div class="lib-table-wrap">
                    <table class="lib-table">
                      <thead><tr><th>ID</th><th>Name</th><th>Handle</th><th>Phone</th><th>Email</th><th></th></tr></thead>
                      <tbody>
                        ${(cfg.participants || []).map((p, idx) => `<tr>
                          <td class="puma-mono">${esc(p.persona_id)}</td>
                          <td><input class="lib-input" style="width:100%" data-lib-gen-p="${idx}" data-lib-gen-pf="display_name" value="${esc(p.display_name || "")}"></td>
                          <td><input class="lib-input" style="width:100%" data-lib-gen-p="${idx}" data-lib-gen-pf="handle" value="${esc(p.handle || "")}"></td>
                          <td><input class="lib-input puma-mono" style="width:100%" data-lib-gen-p="${idx}" data-lib-gen-pf="phone_number" value="${esc(p.phone_number || "")}"></td>
                          <td><input class="lib-input puma-mono" style="width:100%" data-lib-gen-p="${idx}" data-lib-gen-pf="email" value="${esc(p.email || "")}"></td>
                          <td><button type="button" class="lib-btn lib-btn-ghost lib-btn-sm" data-lib-gen-rem-p="${idx}" ${(cfg.participants || []).length <= 2 ? "disabled" : ""}>×</button></td>
                        </tr>`).join("")}
                      </tbody>
                    </table>
                  </div>
                </div>

                <div>
                  <div class="lib-panel-head" style="margin-bottom:6px">
                    <span class="lib-field" style="margin:0">Relationships</span>
                    <button type="button" class="lib-btn lib-btn-sm" data-lib-gen-add-r>+ Add edge</button>
                  </div>
                  <div class="lib-table-wrap">
                    <table class="lib-table">
                      <thead><tr><th>Source</th><th>Target</th><th>Relationship</th><th></th></tr></thead>
                      <tbody>
                        ${(cfg.relationships || []).map((e, idx) => `<tr>
                          <td><select class="lib-select" data-lib-gen-r="${idx}" data-lib-gen-rf="source_id">
                            ${(cfg.participants || []).map((p) => `<option value="${esc(p.persona_id)}" ${p.persona_id === e.source_id ? "selected" : ""}>${esc(p.display_name || p.persona_id)}</option>`).join("")}
                          </select></td>
                          <td><select class="lib-select" data-lib-gen-r="${idx}" data-lib-gen-rf="target_id">
                            ${(cfg.participants || []).map((p) => `<option value="${esc(p.persona_id)}" ${p.persona_id === e.target_id ? "selected" : ""}>${esc(p.display_name || p.persona_id)}</option>`).join("")}
                          </select></td>
                          <td><select class="lib-select" data-lib-gen-r="${idx}" data-lib-gen-rf="relation_type">
                            ${ALLOWED_RELATIONS.map((rt) => `<option value="${esc(rt)}" ${rt === e.relation_type ? "selected" : ""}>${esc(rt)}</option>`).join("")}
                          </select></td>
                          <td><button type="button" class="lib-btn lib-btn-ghost lib-btn-sm" data-lib-gen-rem-r="${idx}" ${(cfg.relationships || []).length <= 1 ? "disabled" : ""}>×</button></td>
                        </tr>`).join("")}
                      </tbody>
                    </table>
                  </div>
                </div>
              </div>
            </details>
          </div>
          <div class="lib-modal-foot">
            <span class="lib-foot-note">Offline only. Never modifies connected devices.</span>
            <button type="button" class="lib-btn" data-lib-close-modal>Close</button>
            <button type="button" class="lib-btn lib-btn-primary" data-lib-submit-generate ${g.loading ? "disabled" : ""}>
              ${g.loading ? `<span class="lib-spin"></span> Generating…` : "Generate dataset"}
            </button>
          </div>
        </div>
      </div>
    `;
  }

  function renderImportModal() {
    const imp = ls.imp;
    const totalRaw = imp.files.reduce((sum, f) => sum + Number(f.size || 0), 0);
    const hasBlocked = imp.files.some((f) => {
      const info = uploadLimitForFile(f.name);
      return !info.allowed || f.size > info.limit;
    });
    const res = imp.result;
    const dlUrl = safeDownloadUrl(res?.download_url);

    return `
      <div class="lib-modal-backdrop" data-lib-modal-backdrop>
        <div class="lib-modal puma-dialog" role="dialog" aria-modal="true" aria-labelledby="lib-imp-title">
          <div class="lib-modal-head">
            <div>
              <h2 id="lib-imp-title">Import dataset</h2>
              <p>Upload files from your computer as a user-supplied dataset stored locally.</p>
            </div>
            <button type="button" class="lib-btn lib-btn-ghost lib-btn-icon" data-lib-close-modal aria-label="Close">×</button>
          </div>
          <div class="lib-modal-body">
            <div class="lib-dropzone ${imp.dragOver ? "is-dragover" : ""}" data-lib-dropzone>
              <input type="file" multiple data-lib-file-input aria-label="Choose dataset files">
              <strong>Drop files here or click to choose</strong>
              <span>Supports CSV, JSON, JSONL, text, documents, images, audio, and video.</span>
            </div>

            ${imp.files.length ? `
              <div class="lib-file-list">
                ${imp.files.map((f, idx) => {
                  const info = uploadLimitForFile(f.name);
                  const over = info.allowed && f.size > info.limit;
                  return `<div class="lib-file-row">
                    <div style="min-width:0;flex:1 1 auto">
                      <span class="puma-mono">${esc(f.name)}</span>
                      <span class="lib-muted puma-num" style="margin-left:6px">${esc(formatBytes(f.size))}</span>
                      ${!info.allowed ? `<span class="lib-pill is-bad" style="margin-left:6px">Unsupported format</span>` : ""}
                      ${over ? `<span class="lib-pill is-bad" style="margin-left:6px">Exceeds ${esc(formatBytes(info.limit))}</span>` : ""}
                    </div>
                    <button type="button" class="lib-btn lib-btn-ghost lib-btn-sm" data-lib-imp-rem="${idx}" ${imp.uploading ? "disabled" : ""} aria-label="Remove ${esc(f.name)}">×</button>
                  </div>`;
                }).join("")}
              </div>
              ${totalRaw > MAX_BODY_RAW_WARN_BYTES ? `<div class="lib-callout is-warn">Selected files total ${esc(formatBytes(totalRaw))}. Large combined uploads may exceed the request limit; upload in smaller batches if needed.</div>` : ""}
              ` : ""}

            <div class="lib-form-grid">
              <label class="lib-field">Format
                <select class="lib-select" data-lib-imp-kind>
                  ${IMPORT_KINDS.map((k) => `<option value="${esc(k.id)}" ${imp.kind === k.id ? "selected" : ""}>${esc(k.label)}</option>`).join("")}
                </select>
              </label>
              <label class="lib-field">Target role
                <input type="text" class="lib-input puma-mono" data-lib-imp-role value="${esc(imp.targetRole)}" placeholder="device_a">
              </label>
            </div>

            <p class="lib-muted puma-num" style="margin:0;font-size:11.5px">Limits: 20 MiB per text file · 100 MiB per media file · 50,000 rows · 500 files per folder.</p>

            ${imp.progressText ? `<div class="lib-callout is-accent" style="display:flex;align-items:center;gap:8px">${imp.uploading ? `<span class="lib-spin"></span>` : ""} ${esc(imp.progressText)}</div>` : ""}
            ${ls.modalError ? `<div class="lib-callout is-bad">${esc(ls.modalError)}</div>` : ""}

            ${res ? `
              <section class="lib-gen-result" aria-live="polite">
                <div class="lib-panel-head">
                  <strong>User-supplied dataset imported</strong>
                  <span class="lib-pill is-violet">${esc(String(res.detected_kind || "data").toUpperCase())}</span>
                </div>
                <div class="lib-chip-row">
                  <span class="lib-pill puma-num">${esc(plural(res.counts?.items ?? (res.items?.length || 0), "item"))}</span>
                  <span class="lib-pill puma-num">${esc(plural(res.counts?.warnings ?? (res.warnings?.length || 0), "warning"))}</span>
                </div>
                <div class="lib-action-group">
                  ${dlUrl ? `<a class="lib-btn lib-btn-sm" href="${esc(dlUrl)}" download>Download .zip</a>` : ""}
                  ${res.import_id ? `<button type="button" class="lib-btn lib-btn-primary lib-btn-sm" data-lib-inspect-imp-pack="${esc(res.import_id)}">Inspect dataset details</button>` : ""}
                </div>
              </section>` : ""}

            <details class="lib-expander" ${imp.folderOpen ? "open" : ""} data-lib-imp-folder-details>
              <summary>Or import from local folder path…</summary>
              <div class="lib-expander-body">
                <label class="lib-field">Local file or folder path
                  <input type="text" class="lib-input puma-mono" data-lib-imp-folder-path value="${esc(imp.folderPath)}" placeholder="e.g. C:\\Samples\\case_pack">
                </label>
                <div class="lib-form-grid">
                  <label class="lib-field">Format
                    <select class="lib-select" data-lib-imp-folder-kind>
                      ${IMPORT_KINDS.map((k) => `<option value="${esc(k.id)}" ${imp.folderKind === k.id ? "selected" : ""}>${esc(k.label)}</option>`).join("")}
                    </select>
                  </label>
                  <label class="lib-field">Target role
                    <input type="text" class="lib-input puma-mono" data-lib-imp-folder-role value="${esc(imp.folderRole)}" placeholder="device_a">
                  </label>
                </div>
                <label class="lib-popover-check" style="padding:0">
                  <input type="checkbox" data-lib-imp-folder-copy ${imp.folderCopy ? "checked" : ""}>
                  <span>Copy files into local dataset folder</span>
                </label>
                <div>
                  <button type="button" class="lib-btn lib-btn-sm" data-lib-submit-folder-import ${imp.uploading ? "disabled" : ""}>Import folder</button>
                </div>
              </div>
            </details>
          </div>
          <div class="lib-modal-foot">
            <button type="button" class="lib-btn" data-lib-close-modal ${imp.uploading ? "disabled" : ""}>Close</button>
            <button type="button" class="lib-btn lib-btn-primary" data-lib-submit-upload ${imp.uploading || !imp.files.length || hasBlocked ? "disabled" : ""}>
              ${imp.uploading ? `<span class="lib-spin"></span> Uploading…` : `Upload ${imp.files.length ? plural(imp.files.length, "file") : ""}`}
            </button>
          </div>
        </div>
      </div>
    `;
  }

  function renderRenameScenarioModal() {
    const r = ls.rename || {};
    const item = r.item;
    if (!item) return "";
    return `
      <div class="lib-modal-backdrop" data-lib-modal-backdrop>
        <div class="lib-modal is-narrow puma-dialog" role="dialog" aria-modal="true" aria-labelledby="lib-rename-title">
          <div class="lib-modal-head">
            <div>
              <h2 id="lib-rename-title">Rename scenario</h2>
              <p>Update the scenario name in PUMA Library without altering its revision history.</p>
            </div>
            <button type="button" class="lib-btn lib-btn-ghost lib-btn-icon" data-lib-close-modal aria-label="Close">×</button>
          </div>
          <form data-lib-rename-form>
            <div class="lib-modal-body">
              ${r.openInBuild
                ? `<div class="lib-callout is-warn" role="alert"><strong>Currently open in Build.</strong> You can still rename this scenario in Library, but you must restart Canvas for the change to take effect in Build.</div>`
                : ""}
              <label class="lib-field">New scenario name
                <input type="text" class="lib-input" data-lib-rename-input maxlength="120" value="${esc(r.value || "")}" required>
              </label>
              ${ls.modalError ? `<div class="lib-callout is-bad" role="alert">${esc(ls.modalError)}</div>` : ""}
            </div>
            <div class="lib-modal-foot">
              <button type="button" class="lib-btn" data-lib-close-modal ${r.submitting ? "disabled" : ""}>Cancel</button>
              <button type="submit" class="lib-btn lib-btn-primary" ${r.submitting ? "disabled" : ""}>${r.submitting ? "Renaming…" : "Rename scenario"}</button>
            </div>
          </form>
        </div>
      </div>
    `;
  }

  function renderModalHtml() {
    if (ls.modal === "create_collection") return renderCreateCollectionModal();
    if (ls.modal === "rename_scenario") return renderRenameScenarioModal();
    if (ls.modal === "launch") return renderLaunchModal();
    if (ls.modal === "generate") return renderGenerateModal();
    if (ls.modal === "import") return renderImportModal();
    return "";
  }

  function renderModal() {
    const el = resolveMount();
    if (!el) return;
    let host = el.querySelector("[data-lib-modal-host]");
    if (!host) {
      host = document.createElement("div");
      host.setAttribute("data-lib-modal-host", "");
      el.appendChild(host);
    }
    host.innerHTML = renderModalHtml();
  }

  function updateSelectionClasses() {
    const el = resolveMount();
    if (!el) return;
    for (const card of el.querySelectorAll("[data-lib-open-item]")) {
      const sel = card.getAttribute("data-lib-open-item") === ls.selectedItemKey && !ls.detailViewOpen;
      card.classList.toggle("is-selected", sel);
      if (card.matches("article")) card.setAttribute("aria-pressed", String(sel));
    }
  }

  function renderInspectorOnly() {
    const el = resolveMount();
    if (!el) return;
    const slot = el.querySelector("[data-lib-inspector-slot]");
    if (!slot) return;
    slot.innerHTML = renderInspectorHtml();
  }

  function renderBodyOnly() {
    const el = resolveMount();
    if (!el) return;
    const tree = el.querySelector(".lib-side-tree");
    const main = el.querySelector(".lib-main");
    if (tree) tree.innerHTML = renderSidebarTreeHtml();
    if (main) {
      const active = document.activeElement;
      const hadMainSearchFocus = active && main.contains(active) && active.hasAttribute("data-lib-search");
      const selStart = hadMainSearchFocus ? active.selectionStart : null;
      const selEnd = hadMainSearchFocus ? active.selectionEnd : null;
      main.innerHTML = renderMainContent();
      if (hadMainSearchFocus) {
        const nextSearch = main.querySelector("[data-lib-search]");
        if (nextSearch) {
          nextSearch.focus();
          try {
            if (selStart !== null && selEnd !== null) nextSearch.setSelectionRange(selStart, selEnd);
          } catch { /* ignore */ }
        }
      }
    }
  }

  function render() {
    const el = resolveMount();
    if (!el) return;
    const active = typeof document !== "undefined" ? document.activeElement : null;
    const hadSearchFocus = active && el.contains(active) && active.hasAttribute("data-lib-search");
    const focusInMain = hadSearchFocus && Boolean(active.closest(".lib-main"));
    const selStart = hadSearchFocus ? active.selectionStart : null;
    const selEnd = hadSearchFocus ? active.selectionEnd : null;

    el.innerHTML = `
      ${renderTopbar()}
      <div class="lib-body ${ls.detailViewOpen ? "is-detail-open" : ""}">
        ${renderSidebarShell()}
        <main class="lib-main" aria-label="Library content">${renderMainContent()}</main>
        <div class="lib-inspector-slot" data-lib-inspector-slot>${renderInspectorHtml()}</div>
      </div>
      <div data-lib-modal-host>${renderModalHtml()}</div>
    `;

    if (hadSearchFocus) {
      const scope = focusInMain ? el.querySelector(".lib-main") : el.querySelector(".lib-sidebar");
      const nextSearch = scope?.querySelector("[data-lib-search]") || el.querySelector("[data-lib-search]");
      if (nextSearch) {
        nextSearch.focus();
        try {
          if (selStart !== null && selEnd !== null) nextSearch.setSelectionRange(selStart, selEnd);
        } catch { /* ignore */ }
      }
    }
  }

  // ---- Actions ----
  async function handleToggleFavorite(itemKey) {
    try {
      const res = await requestJson(`library/items/${encodeURIComponent(itemKey)}/favorite`, {
        method: "POST",
        body: {},
      });
      const fav = Boolean(res.is_favorite);
      const item = ls.itemMap.get(itemKey);
      if (item) {
        item.is_favorite = fav;
        item.favorite = fav;
      }
      if (ls.detail?.item?.item_key === itemKey) {
        ls.detail.item.is_favorite = fav;
        ls.detail.item.favorite = fav;
      }
      ls.openMenuKey = "";
      await loadBootstrap({ applySavedUi: false });
      notify(fav ? "Added to Favourites." : "Removed from Favourites.");
    } catch (err) {
      notify(`Could not update favourite: ${err.message}`, "warn");
    }
  }

  async function handleSaveNotes(itemKey) {
    const mySeq = ++notesReqSeq;
    const savedKey = String(itemKey || "");
    const submittedNotes = ls.noteDraft;
    const tags = ls.tagsDraft
      .split(",")
      .map((t) => t.trim())
      .filter(Boolean);
    ls.noteSaving = true;
    renderBodyOnly();
    try {
      const res = await requestJson(`library/items/${encodeURIComponent(savedKey)}/notes`, {
        method: "POST",
        body: { notes: submittedNotes, tags },
      });
      const item = ls.itemMap.get(savedKey);
      if (item) {
        item.notes = res.notes || "";
        item.tags = Array.isArray(res.tags) ? res.tags : [];
      }
      if (ls.detail?.item?.item_key === savedKey) {
        ls.detail.item.notes = res.notes || "";
        ls.detail.item.tags = Array.isArray(res.tags) ? res.tags : [];
      }
      if (ls.selectedItemKey === savedKey && mySeq === notesReqSeq) {
        ls.noteDraft = res.notes || "";
        ls.tagsDraft = Array.isArray(res.tags) ? res.tags.join(", ") : "";
      }
      notify("Notes and tags saved.");
    } catch (err) {
      if (ls.selectedItemKey === savedKey && mySeq === notesReqSeq) {
        notify(`Could not save notes: ${err.message}`, "warn");
      }
    } finally {
      if (mySeq === notesReqSeq && ls.selectedItemKey === savedKey) {
        ls.noteSaving = false;
        renderBodyOnly();
      }
    }
  }

  async function handleCreateCollection(name) {
    const clean = String(name || "").trim();
    if (!clean) {
      ls.modalError = "Enter a collection name.";
      if (ls.modal === "create_collection") renderModal();
      return;
    }
    try {
      const res = await requestJson("library/collections", { method: "POST", body: { name: clean } });
      if (Array.isArray(res.collections)) syncCollections(res.collections);
      ls.newCollectionName = "";
      ls.modal = null;
      ls.modalError = "";
      if (res.collection?.collection_id) {
        if (ls.manageOpen && ls.detailViewOpen && ls.selectedItemKey) {
          await handleSetMembership(res.collection.collection_id, ls.selectedItemKey, true);
        } else {
          ls.tab = "collections";
          ls.collectionId = res.collection.collection_id;
          ls.detailViewOpen = false;
        }
      }
      notify(`Collection "${clean}" created.`);
      render();
      restoreModalFocus();
    } catch (err) {
      ls.modalError = err.message || "Could not create collection.";
      if (ls.modal === "create_collection") renderModal();
      else notify(`Could not create collection: ${err.message}`, "warn");
    }
  }

  async function handleDeleteCollection(cid) {
    try {
      const res = await requestJson(`library/collections/${encodeURIComponent(cid)}`, { method: "DELETE" });
      if (Array.isArray(res.collections)) syncCollections(res.collections);
      for (const it of ls.items) {
        it.manual_collection_ids = (it.manual_collection_ids || []).filter((id) => id !== cid);
      }
      ls.confirmDeleteColId = "";
      if (ls.collectionId === cid) {
        ls.collectionId = "COL-DYN-SCENARIOS";
      }
      notify("Collection deleted.");
      render();
    } catch (err) {
      notify(`Could not delete collection: ${err.message}`, "warn");
    }
  }

  async function handleSetMembership(cid, itemKey, add) {
    try {
      const res = add
        ? await requestJson(`library/collections/${encodeURIComponent(cid)}/items`, {
            method: "POST",
            body: { item_key: itemKey },
          })
        : await requestJson(
            `library/collections/${encodeURIComponent(cid)}/items/${encodeURIComponent(itemKey)}`,
            { method: "DELETE" },
          );
      if (Array.isArray(res.collections)) syncCollections(res.collections);
      const item = ls.itemMap.get(itemKey);
      if (item) {
        const set = new Set(item.manual_collection_ids || []);
        if (add) set.add(cid);
        else set.delete(cid);
        item.manual_collection_ids = [...set].sort();
      }
      if (ls.detail?.item?.item_key === itemKey) {
        const set = new Set(ls.detail.item.manual_collection_ids || []);
        if (add) set.add(cid);
        else set.delete(cid);
        ls.detail.item.manual_collection_ids = [...set].sort();
      }
      render();
    } catch (err) {
      notify(`Could not update collection: ${err.message}`, "warn");
    }
  }

  async function handleRenameScenario() {
    const r = ls.rename || {};
    const item = r.item;
    if (!item || item.kind !== "scenario" || r.submitting) return;
    const clean = String(r.value || "").trim();
    if (!clean) {
      ls.modalError = "Scenario name cannot be empty.";
      renderModal();
      return;
    }
    ls.rename.submitting = true;
    ls.modalError = "";
    renderModal();
    try {
      const res = await requestJson(`scenarios/${encodeURIComponent(item.entity_id)}/rename`, {
        method: "POST",
        body: { name: clean },
      });
      const updatedName = String(res?.name || clean);
      const wasOpenInBuild = Boolean(r.openInBuild);
      closeModal();
      await loadBootstrap({ applySavedUi: false });
      ls.selectedItemKey = item.item_key;
      if (ls.detailViewOpen) {
        await selectItem(item.item_key, { openFullDetail: true, recordHistory: false });
      } else {
        render();
      }
      if (wasOpenInBuild) {
        notify(`Renamed scenario to '${updatedName}'. Because it is open in Build, restart Canvas for the change to take effect.`, "warn");
      } else {
        notify(`Renamed scenario to '${updatedName}'.`);
      }
    } catch (err) {
      ls.rename.submitting = false;
      ls.modalError = err?.message || "Could not rename scenario.";
      renderModal();
    }
  }

  async function handleDuplicateBlueprint(itemKey) {
    const item = ls.itemMap.get(itemKey) || ls.detail?.item;
    if (!item || item.kind !== "blueprint") return;
    try {
      ls.openMenuKey = "";
      const res = await requestJson(`blueprints/${encodeURIComponent(item.entity_id)}/duplicate`, {
        method: "POST",
        body: { name: `${item.title} (Copy)` },
      });
      await loadBootstrap({ applySavedUi: false });
      const newId = res?.id || res?.blueprint?.id || "";
      if (newId) {
        ls.selectedItemKey = `blueprint:${newId}`;
        if (ls.detailViewOpen) {
          await selectItem(ls.selectedItemKey, { openFullDetail: true, recordHistory: true });
        } else {
          render();
        }
      }
      notify(`Duplicated "${item.title}".`);
    } catch (err) {
      notify(`Could not duplicate blueprint: ${err.message}`, "warn");
    }
  }

  async function handleDeleteDataset(itemKey) {
    const item = ls.itemMap.get(itemKey) || ls.detail?.item;
    if (!item || item.kind !== "dataset") return;
    const isGenerated = item.content_origin === "generated";
    const route = isGenerated
      ? `synthetic-studio/bundles/${encodeURIComponent(item.entity_id)}`
      : `synthetic-studio/imports/${encodeURIComponent(item.entity_id)}`;
    try {
      await requestJson(route, { method: "DELETE" });
      ls.confirmDeleteKey = "";
      ls.openMenuKey = "";
      ls.selectedItemKey = "";
      ls.detail = null;
      ls.detailViewOpen = false;
      ls.tab = "datasets";
      await loadBootstrap({ applySavedUi: false });
      notify("Dataset deleted.");
    } catch (err) {
      notify(`Could not delete dataset: ${err.message}`, "warn");
    }
  }

  async function handleGenerateSubmit() {
    ls.gen.loading = true;
    ls.gen.result = null;
    ls.modalError = "";
    renderModal();
    try {
      const cfg = cloneJson(ls.gen.config || BUILTIN_DEFAULT_CONFIG);
      cfg.seed = Number.isFinite(Number(cfg.seed)) ? Math.trunc(Number(cfg.seed)) : 42;
      cfg.message_count = Math.max(1, Math.min(200, Math.trunc(Number(cfg.message_count || 8))));
      cfg.media_count = Math.max(1, Math.min(24, Math.trunc(Number(cfg.media_count || 2))));
      cfg.document_count = Math.max(1, Math.min(16, Math.trunc(Number(cfg.document_count || 2))));
      cfg.video_count = Math.max(0, Math.min(8, Math.trunc(Number(cfg.video_count ?? 0))));
      cfg.relative_timeline_hours = Math.max(1, Math.min(720, Math.trunc(Number(cfg.relative_timeline_hours || 4))));
      if (!Array.isArray(cfg.applications) || !cfg.applications.length) {
        throw new Error("Select at least one application in Reproducibility & advanced.");
      }
      const res = await requestJson("synthetic-studio/generate", {
        method: "POST",
        body: { config: cfg },
      });
      ls.gen.result = res;
      await loadBootstrap({ applySavedUi: false });
      notify(`Generated dataset saved (Seed #${res.manifest?.seed ?? cfg.seed}).`);
    } catch (err) {
      ls.modalError = err.message || "Could not generate synthetic dataset.";
    } finally {
      ls.gen.loading = false;
      renderModal();
    }
  }

  async function handleUploadFiles() {
    if (!ls.imp.files.length) return;
    ls.imp.uploading = true;
    ls.imp.result = null;
    ls.modalError = "";
    ls.imp.progressText = `Reading ${plural(ls.imp.files.length, "file")}…`;
    renderModal();
    try {
      const encoded = [];
      for (let i = 0; i < ls.imp.files.length; i++) {
        const f = ls.imp.files[i];
        ls.imp.progressText = `Reading ${f.name} (${i + 1} of ${ls.imp.files.length})…`;
        renderModal();
        const content_base64 = await readFileAsBase64(f);
        encoded.push({ filename: f.name, content_base64 });
      }
      ls.imp.progressText = "Uploading and validating dataset…";
      renderModal();
      const body = encoded.length === 1
        ? {
            filename: encoded[0].filename,
            content_base64: encoded[0].content_base64,
            kind: ls.imp.kind,
            target_role: ls.imp.targetRole.trim() || "device_a",
          }
        : {
            files: encoded,
            kind: ls.imp.kind,
            target_role: ls.imp.targetRole.trim() || "device_a",
          };
      const res = await requestJson("synthetic/upload-dataset", { method: "POST", body });
      ls.imp.result = res;
      ls.imp.files = [];
      ls.imp.progressText = "";
      await loadBootstrap({ applySavedUi: false });
      notify("Dataset imported.");
    } catch (err) {
      ls.modalError = err.message || "Could not upload dataset.";
      ls.imp.progressText = "";
    } finally {
      ls.imp.uploading = false;
      renderModal();
    }
  }

  async function handleFolderImport() {
    const inputPath = ls.imp.folderPath.trim();
    if (!inputPath) {
      ls.modalError = "Enter a local file or folder path first.";
      renderModal();
      return;
    }
    ls.imp.uploading = true;
    ls.imp.result = null;
    ls.modalError = "";
    ls.imp.progressText = "Importing local folder…";
    renderModal();
    try {
      const res = await requestJson("synthetic/import-dataset", {
        method: "POST",
        body: {
          input_path: inputPath,
          kind: ls.imp.folderKind,
          copy_files: Boolean(ls.imp.folderCopy),
          target_role: ls.imp.folderRole.trim() || "device_a",
        },
      });
      ls.imp.result = res;
      ls.imp.progressText = "";
      await loadBootstrap({ applySavedUi: false });
      notify("Local folder imported as a dataset.");
    } catch (err) {
      ls.modalError = err.message || "Could not import local folder.";
      ls.imp.progressText = "";
    } finally {
      ls.imp.uploading = false;
      renderModal();
    }
  }

  async function handleConfirmLaunch() {
    const l = ls.launch;
    if (!l.item || l.launching) return;
    if (l.targetMode !== "dry_run" && !l.deviceId) {
      ls.modalError = "Select an eligible device or switch to Dry-run simulation.";
      renderModal();
      return;
    }
    l.launching = true;
    ls.modalError = "";
    l.statusMessage = "";
    renderModal();
    try {
      if (typeof onLaunchScenario !== "function") {
        throw new Error("Scenario launcher is not connected in this host.");
      }
      await onLaunchScenario({
        scenarioId: l.item.entity_id,
        revision: Number(l.item.revision || 1),
        deviceId: l.targetMode === "dry_run" ? "" : l.deviceId,
        targetMode: l.targetMode,
        datasetId: l.datasetId || "",
      });
      notify(`Launched "${l.item.title}".`);
      closeModal();
      await loadBootstrap({ applySavedUi: false });
      if (ls.selectedItemKey === l.item.item_key && ls.detailViewOpen) {
        await selectItem(l.item.item_key, { openFullDetail: true, recordHistory: false });
      }
    } catch (err) {
      ls.modalError = err.message || "Could not launch scenario.";
    } finally {
      l.launching = false;
      if (ls.modal === "launch") renderModal();
    }
  }

  function applyHistoryEntry(entry) {
    if (!entry) return;
    ls.tab = TABS.some((t) => t.id === entry.tab) ? entry.tab : "library";
    if (entry.collectionId) ls.collectionId = entry.collectionId;
    ls.selectedItemKey = entry.itemKey || "";
    ls.detailViewOpen = Boolean(entry.detail && entry.itemKey);
    ls.manageOpen = false;
    ls.openMenuKey = "";
    if (ls.detailViewOpen) {
      void selectItem(ls.selectedItemKey, { openFullDetail: true, recordHistory: false });
    } else {
      render();
    }
  }

  // ---- Event Binding ----
  function bindEvents(el) {
    if (bound || !el) return;
    bound = true;

    const onDocKeyDown = (ev) => {
      if (!ls.visible) return;
      if (document.querySelector("dialog[open]")) return;
      if (ev.key === "Tab" && ls.modal) {
        trapDialogTab(el.querySelector('.lib-modal[role="dialog"][aria-modal="true"]'), ev);
        return;
      }
      if (ev.key === "Escape") {
        if (ls.modal) {
          ev.preventDefault();
          closeModal();
        } else if (ls.openMenuKey) {
          ev.preventDefault();
          const prevMenuKey = ls.openMenuKey;
          ls.openMenuKey = "";
          if (!ls.detailViewOpen) ls.confirmDeleteKey = "";
          renderBodyOnly();
          renderInspectorOnly();
          const trigger = Array.from(el.querySelectorAll("[data-lib-toggle-menu]"))
            .find((btn) => btn.getAttribute("data-lib-toggle-menu") === prevMenuKey);
          trigger?.focus?.();
        } else if (ls.manageOpen) {
          ev.preventDefault();
          ls.manageOpen = false;
          renderBodyOnly();
          el.querySelector("[data-lib-toggle-manage]")?.focus?.();
        }
      }
    };
    document.addEventListener("keydown", onDocKeyDown);

    window.addEventListener("puma:appearance-changed", () => {
      syncTheme();
    });

    el.addEventListener("click", (ev) => {
      const target = ev.target;
      if (!(target instanceof Element)) return;

      // Close open overflow menu / Manage popover when clicking outside.
      const toggleMenuBtn = target.closest("[data-lib-toggle-menu]");
      if (ls.openMenuKey && !toggleMenuBtn && !target.closest(".lib-card-menu")) {
        ls.openMenuKey = "";
        if (!ls.detailViewOpen) ls.confirmDeleteKey = "";
        renderBodyOnly();
        renderInspectorOnly();
      }
      if (ls.manageOpen && !target.closest(".lib-menu-anchor")) {
        ls.manageOpen = false;
        renderBodyOnly();
      }

      if (target.closest("[data-lib-retry-load]")) {
        void refresh();
        return;
      }

      if (target.matches("[data-lib-modal-backdrop]")) {
        closeModal();
        return;
      }

      // Overflow menu toggle
      if (toggleMenuBtn) {
        ev.preventDefault();
        ev.stopPropagation();
        const mid = toggleMenuBtn.getAttribute("data-lib-toggle-menu");
        ls.openMenuKey = ls.openMenuKey === mid ? "" : mid;
        renderBodyOnly();
        renderInspectorOnly();
        return;
      }

      // Copy buttons
      const copyBtn = target.closest("[data-lib-copy]");
      if (copyBtn) {
        ev.preventDefault();
        ev.stopPropagation();
        ls.openMenuKey = "";
        copyText(copyBtn.getAttribute("data-lib-copy"), copyBtn.getAttribute("data-lib-copy-label") || "Value");
        renderBodyOnly();
        renderInspectorOnly();
        return;
      }

      if (target.closest("[data-lib-stop]") && !target.closest("[data-lib-open-build],[data-lib-launch-item],[data-lib-rename-scenario],[data-lib-open-full],[data-lib-toggle-fav],[data-lib-dup-bp],[data-lib-ask-del-ds],[data-lib-confirm-del-ds],[data-lib-cancel-del-ds]")) {
        ev.stopPropagation();
        return;
      }

      if (target.closest("[data-lib-new-scenario]")) {
        if (typeof onCreateScenario === "function") onCreateScenario();
        else notify("Build workspace launcher is not connected.");
        return;
      }
      if (target.closest("[data-lib-open-generate]")) {
        openGenerateDataset();
        return;
      }
      if (target.closest("[data-lib-open-import]")) {
        openImportDataset();
        return;
      }
      if (target.closest("[data-lib-open-new-col],[data-lib-manage-new-col]")) {
        openCreateCollectionModal();
        return;
      }
      if (target.closest("[data-lib-close-modal]")) {
        closeModal();
        return;
      }
      if (target.closest("[data-lib-toggle-sidebar]")) {
        ls.sidebarCollapsed = !ls.sidebarCollapsed;
        schedulePersistUi(true);
        render();
        return;
      }
      if (target.closest("[data-lib-back]")) {
        if (ls.historyIdx > 0) {
          ls.historyIdx -= 1;
          applyHistoryEntry(ls.history[ls.historyIdx]);
        }
        return;
      }
      if (target.closest("[data-lib-forward]")) {
        if (ls.historyIdx < ls.history.length - 1) {
          ls.historyIdx += 1;
          applyHistoryEntry(ls.history[ls.historyIdx]);
        }
        return;
      }

      // Tabs
      const tabBtn = target.closest("[data-lib-tab]");
      if (tabBtn) {
        const requestedTab = tabBtn.getAttribute("data-lib-tab");
        const nextTab = TABS.some((t) => t.id === requestedTab) ? requestedTab : "library";
        ls.tab = nextTab;
        ls.detailViewOpen = false;
        ls.manageOpen = false;
        ls.openMenuKey = "";
        ls.error = "";
        ls.confirmDeleteKey = "";
        ls.confirmDeleteColId = "";
        if (nextTab === "datasets") {
          const cur = ls.itemMap.get(ls.selectedItemKey);
          if (!cur || cur.kind !== "dataset") {
            const firstDs = sortItemsList(ls.items.filter((i) => i.kind === "dataset"))[0];
            ls.selectedItemKey = firstDs ? firstDs.item_key : "";
          }
        } else if (nextTab === "collections") {
          const list = getFilteredItemsForCollection(ls.collectionId, true);
          if (list.length && !list.some((i) => i.item_key === ls.selectedItemKey)) {
            ls.selectedItemKey = list[0].item_key;
          }
        } else {
          pickDefaultSelection();
        }
        pushHistory({ tab: nextTab, collectionId: ls.collectionId, itemKey: ls.selectedItemKey, detail: false });
        render();
        return;
      }

      // Sidebar controls
      if (target.closest("[data-lib-toggle-ready]")) {
        ls.readyOnly = !ls.readyOnly;
        schedulePersistUi();
        render();
        return;
      }
      if (target.closest("[data-lib-clear-filters]")) {
        ls.searchText = "";
        ls.readyOnly = false;
        ls.kindFilter = "all";
        ls.deviceFilter = "all";
        ls.appFilter = "all";
        ls.tagFilter = "all";
        ls.datasetOriginFilter = "all";
        schedulePersistUi();
        render();
        return;
      }
      const toggleCol = target.closest("[data-lib-toggle-col]");
      if (toggleCol) {
        const cid = toggleCol.getAttribute("data-lib-toggle-col");
        if (ls.expandedCols.has(cid)) ls.expandedCols.delete(cid);
        else ls.expandedCols.add(cid);
        renderBodyOnly();
        return;
      }
      const selCol = target.closest("[data-lib-select-col]");
      if (selCol) {
        const cid = selCol.getAttribute("data-lib-select-col");
        ls.tab = "collections";
        ls.collectionId = cid;
        ls.detailViewOpen = false;
        ls.openMenuKey = "";
        ls.error = "";
        ls.confirmDeleteKey = "";
        ls.confirmDeleteColId = "";
        const list = getFilteredItemsForCollection(cid, true);
        if (list.length && !list.some((i) => i.item_key === ls.selectedItemKey)) {
          ls.selectedItemKey = list[0].item_key;
        }
        pushHistory({ tab: "collections", collectionId: cid, itemKey: ls.selectedItemKey, detail: false });
        schedulePersistUi();
        render();
        return;
      }
      const askDelCol = target.closest("[data-lib-ask-del-col]");
      if (askDelCol) {
        ls.confirmDeleteColId = askDelCol.getAttribute("data-lib-ask-del-col");
        render();
        return;
      }
      if (target.closest("[data-lib-cancel-del-col]")) {
        ls.confirmDeleteColId = "";
        render();
        return;
      }
      const confirmDelCol = target.closest("[data-lib-confirm-del-col]");
      if (confirmDelCol) {
        void handleDeleteCollection(confirmDelCol.getAttribute("data-lib-confirm-del-col"));
        return;
      }

      // View mode & dataset origin filters
      const viewBtn = target.closest("[data-lib-view]");
      if (viewBtn) {
        ls.viewMode = viewBtn.getAttribute("data-lib-view");
        schedulePersistUi();
        renderBodyOnly();
        return;
      }
      const dsFilterBtn = target.closest("[data-lib-ds-filter]");
      if (dsFilterBtn) {
        ls.datasetOriginFilter = dsFilterBtn.getAttribute("data-lib-ds-filter");
        renderBodyOnly();
        return;
      }

      // Full detail drill-in trigger
      const openFullEl = target.closest("[data-lib-open-full]");
      if (openFullEl) {
        ev.stopPropagation();
        const key = openFullEl.getAttribute("data-lib-open-full");
        void selectItem(key, { openFullDetail: true });
        return;
      }

      // Select card into Right Inspector (or Hero Detail directly on narrow viewports)
      const openItemEl = target.closest("[data-lib-open-item]");
      if (openItemEl) {
        const key = openItemEl.getAttribute("data-lib-open-item");
        let isNarrow = false;
        try {
          isNarrow = Boolean(window.matchMedia?.("(max-width: 960px)")?.matches);
        } catch { /* ignore */ }
        void selectItem(key, { openFullDetail: isNarrow });
        return;
      }
      if (target.closest("[data-lib-close-detail]")) {
        ls.detailViewOpen = false;
        ls.manageOpen = false;
        ls.openMenuKey = "";
        pushHistory({ tab: ls.tab, collectionId: ls.collectionId, itemKey: ls.selectedItemKey, detail: false });
        render();
        return;
      }

      // Hero & menu actions
      const favBtn = target.closest("[data-lib-toggle-fav]");
      if (favBtn) {
        ev.stopPropagation();
        void handleToggleFavorite(favBtn.getAttribute("data-lib-toggle-fav"));
        return;
      }
      if (target.closest("[data-lib-toggle-manage]")) {
        ls.manageOpen = !ls.manageOpen;
        renderBodyOnly();
        return;
      }
      const saveNotesBtn = target.closest("[data-lib-save-notes]");
      if (saveNotesBtn) {
        void handleSaveNotes(saveNotesBtn.getAttribute("data-lib-save-notes"));
        return;
      }
      const launchBtn = target.closest("[data-lib-launch-item]");
      if (launchBtn) {
        ev.stopPropagation();
        const key = launchBtn.getAttribute("data-lib-launch-item");
        const it = (ls.detail?.item?.item_key === key ? ls.detail.item : null) || ls.itemMap.get(key);
        openLaunchModal(it);
        return;
      }
      const renameBtn = target.closest("[data-lib-rename-scenario]");
      if (renameBtn) {
        ev.stopPropagation();
        const key = renameBtn.getAttribute("data-lib-rename-scenario");
        const it = (ls.detail?.item?.item_key === key ? ls.detail.item : null) || ls.itemMap.get(key);
        openRenameScenarioModal(it);
        return;
      }
      const openBuildBtn = target.closest("[data-lib-open-build]");
      if (openBuildBtn) {
        ev.stopPropagation();
        ls.openMenuKey = "";
        const key = openBuildBtn.getAttribute("data-lib-open-build");
        const it = (ls.detail?.item?.item_key === key ? ls.detail.item : null) || ls.itemMap.get(key);
        if (it && typeof onOpenInBuild === "function") {
          onOpenInBuild({ kind: it.kind, id: it.entity_id, item: it });
        } else {
          notify("Build workspace callback is not connected.");
        }
        return;
      }
      const openJournalBtn = target.closest("[data-lib-open-journal]");
      if (openJournalBtn) {
        const runId = openJournalBtn.getAttribute("data-lib-open-journal");
        const nodeRunId = openJournalBtn.getAttribute("data-lib-journal-node") || "";
        if (typeof onOpenInJournal === "function") {
          onOpenInJournal({ runId, stepId: "", nodeRunId });
        } else {
          notify("Journal callback is not connected.");
        }
        return;
      }
      const inspectDevBtn = target.closest("[data-lib-inspect-device]");
      if (inspectDevBtn) {
        const deviceId = inspectDevBtn.getAttribute("data-lib-inspect-device") || "";
        if (ls.modal) closeModal();
        if (typeof onOpenDeviceManager === "function") {
          onOpenDeviceManager({ deviceId });
        } else {
          notify("Device Manager callback is not connected.");
        }
        return;
      }
      const stageVmBtn = target.closest("[data-lib-stage-vm]");
      if (stageVmBtn) {
        const it = ls.itemMap.get(stageVmBtn.getAttribute("data-lib-stage-vm")) || ls.detail?.item;
        if (it && typeof onStageToVm === "function") {
          onStageToVm({ bundleId: it.entity_id, localPath: it.local_path || "", contentOrigin: it.content_origin || "" });
        }
        return;
      }
      const dupBpBtn = target.closest("[data-lib-dup-bp]");
      if (dupBpBtn) {
        ev.stopPropagation();
        void handleDuplicateBlueprint(dupBpBtn.getAttribute("data-lib-dup-bp"));
        return;
      }
      const askDelDs = target.closest("[data-lib-ask-del-ds]");
      if (askDelDs) {
        ev.stopPropagation();
        ls.confirmDeleteKey = askDelDs.getAttribute("data-lib-ask-del-ds");
        renderBodyOnly();
        renderInspectorOnly();
        return;
      }
      if (target.closest("[data-lib-cancel-del-ds]")) {
        ev.stopPropagation();
        ls.confirmDeleteKey = "";
        renderBodyOnly();
        renderInspectorOnly();
        return;
      }
      const confirmDelDs = target.closest("[data-lib-confirm-del-ds]");
      if (confirmDelDs) {
        ev.stopPropagation();
        void handleDeleteDataset(confirmDelDs.getAttribute("data-lib-confirm-del-ds"));
        return;
      }

      // Launch modal controls
      const modeBtn = target.closest("[data-lib-launch-mode]");
      if (modeBtn) {
        const mode = modeBtn.getAttribute("data-lib-launch-mode");
        ls.launch.targetMode = mode;
        ls.modalError = "";
        const matrix = Array.isArray(ls.launch.item?.device_matrix) ? ls.launch.item.device_matrix : [];
        if (mode === "dry_run") {
          ls.launch.deviceId = "";
        } else {
          const pool = matrix.filter((d) => deviceEnvKind(d) === mode && d.eligible);
          ls.launch.deviceId = pool[0]?.device_id || "";
        }
        renderModal();
        return;
      }
      if (target.closest("[data-lib-confirm-launch]")) {
        void handleConfirmLaunch();
        return;
      }

      // Generate modal controls
      const presetBtn = target.closest("[data-lib-gen-preset]");
      if (presetBtn) {
        ls.gen.dirty = true;
        applyPresetToConfig(presetBtn.getAttribute("data-lib-gen-preset"), ls.gen.sizeId);
        ls.modalError = "";
        renderModal();
        return;
      }
      const sizeBtn = target.closest("[data-lib-gen-size]");
      if (sizeBtn) {
        ls.gen.dirty = true;
        applyPresetToConfig(ls.gen.presetId, sizeBtn.getAttribute("data-lib-gen-size"));
        renderModal();
        return;
      }
      if (target.closest("[data-lib-gen-rand-seed]")) {
        ls.gen.dirty = true;
        ls.gen.config.seed = Math.floor(Math.random() * 900000) + 100;
        renderModal();
        return;
      }
      if (target.closest("[data-lib-gen-add-p]")) {
        ls.gen.dirty = true;
        const parts = ls.gen.config.participants || [];
        const { n, id: personaId } = nextUniquePrefixedId(parts, "persona_id", "p");
        const seed = Number(ls.gen.config.seed || 42);
        parts.push({
          persona_id: personaId,
          blueprint_slot: `contact_${n}`,
          display_name: `Contact ${n}`,
          handle: `@contact.${n}.s${seed}`,
          role_label: `contact_${n}`,
          bio: "Fictional participant.",
          tags: ["synthetic"],
          phone_number: `07700 900${String(100 + n).slice(-3)}`,
          email: `contact.${String(n).padStart(2, "0")}@example-bench.example`,
          organisation: "Example Bench Ltd",
          address: { line1: `${n} Example Quay`, town: "Brackenbridge", postcode: `ZZ99 ${(n % 9) + 1}AA`, country: "United Kingdom (Fictional)" },
          vault_reference: null,
          synthetic: true,
        });
        ls.gen.config.participants = parts;
        renderModal();
        return;
      }
      const remP = target.closest("[data-lib-gen-rem-p]");
      if (remP) {
        ls.gen.dirty = true;
        const idx = Number(remP.getAttribute("data-lib-gen-rem-p"));
        const parts = ls.gen.config.participants || [];
        if (parts.length > 2) {
          const removedId = parts[idx]?.persona_id;
          parts.splice(idx, 1);
          ls.gen.config.relationships = (ls.gen.config.relationships || []).filter(
            (r) => r.source_id !== removedId && r.target_id !== removedId
          );
          if (!ls.gen.config.relationships.length && parts.length >= 2) {
            const { id: edgeId } = nextUniquePrefixedId(ls.gen.config.relationships, "edge_id", "edge");
            ls.gen.config.relationships = [{
              edge_id: edgeId,
              source_id: parts[0].persona_id,
              target_id: parts[1].persona_id,
              relation_type: "colleague",
              established_offset_s: -86400,
              notes: "Fictional workplace contact.",
              synthetic: true,
            }];
          }
          renderModal();
        }
        return;
      }
      if (target.closest("[data-lib-gen-add-r]")) {
        ls.gen.dirty = true;
        const parts = ls.gen.config.participants || [];
        if (parts.length >= 2) {
          const rels = ls.gen.config.relationships || [];
          const { id: edgeId } = nextUniquePrefixedId(rels, "edge_id", "edge");
          rels.push({
            edge_id: edgeId,
            source_id: parts[0].persona_id,
            target_id: parts[Math.min(1, parts.length - 1)].persona_id,
            relation_type: "colleague",
            established_offset_s: -86400,
            notes: "Fictional workplace contact.",
            synthetic: true,
          });
          ls.gen.config.relationships = rels;
          renderModal();
        }
        return;
      }
      const remR = target.closest("[data-lib-gen-rem-r]");
      if (remR) {
        ls.gen.dirty = true;
        const idx = Number(remR.getAttribute("data-lib-gen-rem-r"));
        const rels = ls.gen.config.relationships || [];
        if (rels.length > 1) {
          rels.splice(idx, 1);
          renderModal();
        }
        return;
      }
      if (target.closest("[data-lib-submit-generate]")) {
        void handleGenerateSubmit();
        return;
      }
      const inspectGen = target.closest("[data-lib-inspect-gen-bundle]");
      if (inspectGen) {
        const bid = inspectGen.getAttribute("data-lib-inspect-gen-bundle");
        closeModal();
        ls.tab = "datasets";
        void selectItem(`dataset:${bid}`, { openFullDetail: true });
        return;
      }

      // Import modal controls
      const impRem = target.closest("[data-lib-imp-rem]");
      if (impRem) {
        const idx = Number(impRem.getAttribute("data-lib-imp-rem"));
        ls.imp.files.splice(idx, 1);
        renderModal();
        return;
      }
      if (target.closest("[data-lib-submit-upload]")) {
        void handleUploadFiles();
        return;
      }
      if (target.closest("[data-lib-submit-folder-import]")) {
        void handleFolderImport();
        return;
      }
      const inspectImp = target.closest("[data-lib-inspect-imp-pack]");
      if (inspectImp) {
        const iid = inspectImp.getAttribute("data-lib-inspect-imp-pack");
        closeModal();
        ls.tab = "datasets";
        void selectItem(`dataset:${iid}`, { openFullDetail: true });
        return;
      }
    });

    el.addEventListener("dblclick", (ev) => {
      const target = ev.target;
      if (!(target instanceof Element)) return;
      if (target.closest("[data-lib-stop],[data-lib-toggle-menu],.lib-card-menu")) return;
      const card = target.closest(".lib-wf-card[data-lib-open-item]");
      if (card) {
        void selectItem(card.getAttribute("data-lib-open-item"), { openFullDetail: true });
      }
    });

    el.addEventListener("keydown", (ev) => {
      const target = ev.target;
      if (!(target instanceof Element)) return;
      if ((ev.key === "Enter" || ev.key === " ") && target.matches(".lib-wf-card[data-lib-open-item], tr[data-lib-open-item]")) {
        ev.preventDefault();
        let isNarrow = false;
        try {
          isNarrow = Boolean(window.matchMedia?.("(max-width: 960px)")?.matches);
        } catch { /* ignore */ }
        void selectItem(target.getAttribute("data-lib-open-item"), { openFullDetail: isNarrow });
        return;
      }
      if ((ev.key === "Enter" || ev.key === " ") && target.matches("tr[data-lib-open-journal]")) {
        ev.preventDefault();
        const runId = target.getAttribute("data-lib-open-journal");
        const nodeRunId = target.getAttribute("data-lib-journal-node") || "";
        if (typeof onOpenInJournal === "function") {
          onOpenInJournal({ runId, stepId: "", nodeRunId });
        } else {
          notify("Journal callback is not connected.");
        }
      }
    });

    el.addEventListener("submit", (ev) => {
      const form = ev.target;
      if (form instanceof Element && form.matches("[data-lib-new-col-form]")) {
        ev.preventDefault();
        void handleCreateCollection(ls.newCollectionName);
      } else if (form instanceof Element && form.matches("[data-lib-rename-form]")) {
        ev.preventDefault();
        void handleRenameScenario();
      }
    });

    el.addEventListener("input", (ev) => {
      const t = ev.target;
      if (!(t instanceof HTMLInputElement || t instanceof HTMLTextAreaElement || t instanceof HTMLSelectElement)) return;
      if (t.matches("[data-lib-search]")) {
        ls.searchText = t.value;
        // Mirror search input value across sidebar + Scenario Browser inputs without stealing focus
        for (const other of el.querySelectorAll("[data-lib-search]")) {
          if (other !== t && other.value !== t.value) other.value = t.value;
        }
        renderBodyOnly();
      } else if (t.matches("[data-lib-new-col-input]")) {
        ls.newCollectionName = t.value;
        if (ls.modalError) ls.modalError = "";
      } else if (t.matches("[data-lib-rename-input]")) {
        ls.rename.value = t.value;
        if (ls.modalError) ls.modalError = "";
      } else if (t.matches("[data-lib-note-input]")) {
        ls.noteDraft = t.value;
      } else if (t.matches("[data-lib-tags-input]")) {
        ls.tagsDraft = t.value;
      } else if (t.hasAttribute("data-lib-gen-cfg")) {
        ls.gen.dirty = true;
        ls.gen.config[t.getAttribute("data-lib-gen-cfg")] = t.value;
      } else if (t.hasAttribute("data-lib-gen-num")) {
        ls.gen.dirty = true;
        const key = t.getAttribute("data-lib-gen-num");
        const parsed = Number(t.value);
        if (Number.isFinite(parsed)) ls.gen.config[key] = Math.trunc(parsed);
      } else if (t.hasAttribute("data-lib-gen-p")) {
        ls.gen.dirty = true;
        const idx = Number(t.getAttribute("data-lib-gen-p"));
        const field = t.getAttribute("data-lib-gen-pf");
        if (ls.gen.config.participants?.[idx]) ls.gen.config.participants[idx][field] = t.value;
      } else if (t.matches("[data-lib-imp-role]")) {
        ls.imp.targetRole = t.value;
      } else if (t.matches("[data-lib-imp-folder-path]")) {
        ls.imp.folderPath = t.value;
      } else if (t.matches("[data-lib-imp-folder-role]")) {
        ls.imp.folderRole = t.value;
      }
    });

    el.addEventListener("change", (ev) => {
      const t = ev.target;
      if (!(t instanceof HTMLInputElement || t instanceof HTMLSelectElement)) return;
      if (t.matches("[data-lib-device-filter]")) {
        ls.deviceFilter = t.value;
        renderBodyOnly();
      } else if (t.matches("[data-lib-app-filter]")) {
        ls.appFilter = t.value;
        renderBodyOnly();
      } else if (t.matches("[data-lib-tag-filter]")) {
        ls.tagFilter = t.value;
        renderBodyOnly();
      } else if (t.matches("[data-lib-kind-filter]")) {
        ls.kindFilter = t.value;
        schedulePersistUi();
        renderBodyOnly();
      } else if (t.matches("[data-lib-sort]")) {
        ls.sortBy = t.value;
        schedulePersistUi();
        renderBodyOnly();
      } else if (t.hasAttribute("data-lib-toggle-membership")) {
        const cid = t.getAttribute("data-lib-toggle-membership");
        const key = t.getAttribute("data-lib-membership-item");
        void handleSetMembership(cid, key, Boolean(t.checked));
      } else if (t.hasAttribute("data-lib-launch-dev")) {
        ls.launch.deviceId = t.value;
        renderModal();
      } else if (t.matches("[data-lib-launch-dataset]")) {
        ls.launch.datasetId = t.value;
      } else if (t.hasAttribute("data-lib-gen-app")) {
        ls.gen.dirty = true;
        const appId = t.getAttribute("data-lib-gen-app");
        const set = new Set(ls.gen.config.applications || []);
        if (t.checked) set.add(appId);
        else set.delete(appId);
        ls.gen.config.applications = [...set];
      } else if (t.hasAttribute("data-lib-gen-r")) {
        ls.gen.dirty = true;
        const idx = Number(t.getAttribute("data-lib-gen-r"));
        const field = t.getAttribute("data-lib-gen-rf");
        if (ls.gen.config.relationships?.[idx]) ls.gen.config.relationships[idx][field] = t.value;
      } else if (t.matches("[data-lib-file-input]")) {
        const picked = Array.from(t.files || []);
        if (picked.length) {
          ls.imp.files = [...ls.imp.files, ...picked];
          ls.modalError = "";
          renderModal();
        }
      } else if (t.matches("[data-lib-imp-kind]")) {
        ls.imp.kind = t.value;
      } else if (t.matches("[data-lib-imp-folder-kind]")) {
        ls.imp.folderKind = t.value;
      } else if (t.matches("[data-lib-imp-folder-copy]")) {
        ls.imp.folderCopy = Boolean(t.checked);
      }
    });

    el.addEventListener("toggle", (ev) => {
      const t = ev.target;
      if (!(t instanceof HTMLDetailsElement)) return;
      if (t.matches("[data-lib-gen-advanced]")) ls.gen.advancedOpen = t.open;
      if (t.matches("[data-lib-imp-folder-details]")) ls.imp.folderOpen = t.open;
    }, true);

    el.addEventListener("dragover", (ev) => {
      const dz = ev.target instanceof Element ? ev.target.closest("[data-lib-dropzone]") : null;
      if (!dz) return;
      ev.preventDefault();
      if (!ls.imp.dragOver) {
        ls.imp.dragOver = true;
        dz.classList.add("is-dragover");
      }
    });
    el.addEventListener("dragleave", (ev) => {
      const dz = ev.target instanceof Element ? ev.target.closest("[data-lib-dropzone]") : null;
      if (!dz) return;
      if (ev.relatedTarget instanceof Node && dz.contains(ev.relatedTarget)) return;
      ls.imp.dragOver = false;
      dz.classList.remove("is-dragover");
    });
    el.addEventListener("drop", (ev) => {
      const dz = ev.target instanceof Element ? ev.target.closest("[data-lib-dropzone]") : null;
      if (!dz) return;
      ev.preventDefault();
      ls.imp.dragOver = false;
      dz.classList.remove("is-dragover");
      const dropped = Array.from(ev.dataTransfer?.files || []);
      if (dropped.length) {
        ls.imp.files = [...ls.imp.files, ...dropped];
        ls.modalError = "";
        renderModal();
      }
    });

    el.addEventListener("pointerdown", (ev) => {
      const resizer = ev.target instanceof Element ? ev.target.closest("[data-lib-resizer]") : null;
      if (!resizer) return;
      ev.preventDefault();
      const startX = ev.clientX;
      const startW = ls.sidebarWidth;
      resizer.classList.add("is-dragging");
      const sidebar = el.querySelector(".lib-sidebar");
      const onMove = (me) => {
        const next = Math.max(196, Math.min(380, startW + (me.clientX - startX)));
        ls.sidebarWidth = next;
        if (sidebar) sidebar.style.setProperty("--lib-sidebar-w", `${Math.round(next)}px`);
      };
      const onUp = () => {
        resizer.classList.remove("is-dragging");
        window.removeEventListener("pointermove", onMove);
        window.removeEventListener("pointerup", onUp);
        dragCleanup = null;
        schedulePersistUi(true);
      };
      dragCleanup = onUp;
      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", onUp);
    });
  }

  // ---- Public API ----
  async function open(opts = {}) {
    const el = resolveMount();
    if (!el) return;
    bindEvents(el);
    syncTheme();
    ls.visible = true;
    el.hidden = false;

    const firstOpen = !ls.initialized;
    if (opts && typeof opts === "object") {
      if (opts.tab) ls.tab = TABS.some((t) => t.id === opts.tab) ? opts.tab : "library";
      if (opts.collectionId) ls.collectionId = String(opts.collectionId);
      if (opts.itemKey) {
        ls.selectedItemKey = String(opts.itemKey);
        ls.detailViewOpen = true;
      } else if (opts.tab) {
        ls.detailViewOpen = false;
      }
    }

    if (!ls.initialized || bootstrapDirty) {
      await loadBootstrap({ applySavedUi: firstOpen && !opts?.collectionId });
    } else {
      void hydrateWorkflowGraphs();
    }

    if (opts?.collectionId && ls.colMap.has(opts.collectionId)) {
      ls.collectionId = opts.collectionId;
    }
    if (opts?.itemKey) {
      await selectItem(opts.itemKey, { openFullDetail: true, recordHistory: true });
    } else {
      pickDefaultSelection();
      pushHistory({ tab: ls.tab, collectionId: ls.collectionId, itemKey: ls.selectedItemKey, detail: false });
      render();
    }
    if (opts?.openGenerate) {
      openGenerateDataset();
    } else if (opts?.openImport) {
      openImportDataset();
    }
  }

  function close() {
    if (dragCleanup) dragCleanup();
    if (ls.modal) closeModal();
    ls.openMenuKey = "";
    ls.visible = false;
    ls.manageOpen = false;
    const el = resolveMount();
    if (el) el.hidden = true;
  }

  async function refresh() {
    await loadBootstrap({ applySavedUi: false });
    if (ls.selectedItemKey && ls.detailViewOpen) {
      await selectItem(ls.selectedItemKey, { openFullDetail: true, recordHistory: false });
    }
  }

  return {
    open,
    close,
    refresh,
    invalidateCache: () => { bootstrapDirty = true; },
    syncTheme,
    openGenerateDataset,
    openImportDataset,
  };
}
