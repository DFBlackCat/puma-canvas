import { esc as defaultEsc } from "/modules/text.js";

const TABS = [
  { id: "library", label: "Library" },
  { id: "collections", label: "Collections" },
  { id: "operations", label: "Operations" },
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
    label: "Web & media pack",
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
    label: "Quick smoke pack",
    description: "Minimal deterministic pack for fast checks and dry-run attachment.",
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

function formatDuration(startIso, endIso) {
  const s = Date.parse(String(startIso || ""));
  const e = Date.parse(String(endIso || ""));
  if (!Number.isFinite(s) || !Number.isFinite(e) || e < s) return "—";
  const secs = Math.round((e - s) / 1000);
  if (secs < 60) return `${secs}s`;
  const mins = Math.floor(secs / 60);
  const rem = secs % 60;
  return `${mins}m ${rem}s`;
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

function clampHue(raw, fallback = 210) {
  const n = Number(raw);
  if (!Number.isFinite(n)) return fallback;
  return ((Math.round(n) % 360) + 360) % 360;
}

function artProps(item) {
  const art = item?.art && typeof item.art === "object" ? item.art : {};
  const hue = clampHue(art.hue, 212);
  const accent = clampHue(art.accent, (hue + 56) % 360);
  const pattern = Math.abs(Math.trunc(Number(art.pattern ?? 0))) % 6;
  const rawMono = String(art.monogram || "").trim();
  const monogram = rawMono
    ? rawMono.slice(0, 2).toUpperCase()
    : String(item?.title || "PC")
        .trim()
        .split(/\s+/)
        .map((w) => w[0] || "")
        .join("")
        .slice(0, 2)
        .toUpperCase() || "PC";
  return { hue, accent, pattern, monogram };
}

function renderArtworkSvg(item, esc, prefix, viewW, viewH, showMonogram = true) {
  const { hue, accent, pattern, monogram } = artProps(item);
  const gid = `lg-${safeId(prefix)}-${safeId(item?.item_key || item?.entity_id)}`;
  let motif = "";
  if (pattern === 0) {
    motif = `<circle cx="${viewW * 0.8}" cy="${viewH * 0.28}" r="${viewW * 0.22}" fill="hsla(${accent},48%,62%,0.22)"/>
      <path d="M0 ${viewH * 0.72} L${viewW * 0.42} ${viewH * 0.42} L${viewW} ${viewH * 0.76} L${viewW} ${viewH} L0 ${viewH}Z" fill="hsla(${hue},38%,14%,0.48)"/>`;
  } else if (pattern === 1) {
    motif = `<polygon points="${viewW * 0.14},${viewH * 0.88} ${viewW * 0.56},${viewH * 0.16} ${viewW * 0.94},${viewH * 0.88}" fill="hsla(${accent},46%,58%,0.18)"/>
      <rect x="${viewW * 0.08}" y="${viewH * 0.16}" width="${viewW * 0.34}" height="4" rx="2" fill="hsla(${accent},60%,72%,0.42)"/>`;
  } else if (pattern === 2) {
    motif = `<circle cx="${viewW * 0.56}" cy="${viewH * 0.46}" r="${viewH * 0.28}" fill="none" stroke="hsla(${accent},52%,68%,0.34)" stroke-width="4"/>
      <circle cx="${viewW * 0.56}" cy="${viewH * 0.46}" r="${viewH * 0.15}" fill="hsla(${accent},52%,68%,0.18)"/>`;
  } else if (pattern === 3) {
    motif = `<path d="M0 ${viewH * 0.62} Q${viewW * 0.48} ${viewH * 0.18} ${viewW} ${viewH * 0.56} L${viewW} ${viewH} L0 ${viewH}Z" fill="hsla(${accent},42%,52%,0.22)"/>`;
  } else if (pattern === 4) {
    motif = `<g stroke="hsla(${accent},54%,70%,0.26)" stroke-width="2.5">
      <line x1="0" y1="${viewH * 0.22}" x2="${viewW}" y2="${viewH * 0.58}"/>
      <line x1="0" y1="${viewH * 0.46}" x2="${viewW}" y2="${viewH * 0.82}"/>
      <line x1="${viewW * 0.18}" y1="0" x2="${viewW * 0.88}" y2="${viewH}"/>
    </g>`;
  } else {
    motif = `<rect x="${viewW * 0.14}" y="${viewH * 0.2}" width="${viewW * 0.28}" height="${viewH * 0.5}" rx="6" fill="hsla(${accent},45%,62%,0.2)"/>
      <rect x="${viewW * 0.5}" y="${viewH * 0.28}" width="${viewW * 0.34}" height="${viewH * 0.44}" rx="6" fill="hsla(${hue},44%,58%,0.22)"/>`;
  }
  const monoEl = showMonogram
    ? `<text x="${Math.round(viewW * 0.06)}" y="${Math.round(viewH * 0.82)}" fill="rgba(255,255,255,0.28)" font-family="Inter, Segoe UI, sans-serif" font-weight="800" font-size="${Math.round(viewH * 0.32)}" letter-spacing="1">${esc(monogram)}</text>`
    : "";
  return `<svg viewBox="0 0 ${viewW} ${viewH}" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
    <defs>
      <linearGradient id="${esc(gid)}" x1="0%" y1="0%" x2="100%" y2="100%">
        <stop offset="0%" stop-color="hsl(${hue}, 30%, 27%)"/>
        <stop offset="100%" stop-color="hsl(${(hue + 28) % 360}, 28%, 14%)"/>
      </linearGradient>
    </defs>
    <rect width="${viewW}" height="${viewH}" fill="url(#${esc(gid)})"/>
    ${motif}
    ${monoEl}
  </svg>`;
}

function itemKindLabel(item) {
  if (item?.kind === "scenario") return "Scenario";
  if (item?.kind === "blueprint") return "Blueprint";
  if (item?.kind === "dataset") {
    return item.content_origin === "user_supplied" ? "User-supplied pack" : "Generated pack";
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
  if (s === "ready_with_drift") return { label: "Ready (drift)", cls: "is-warn" };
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

/**
 * Full-page Steam-style Library & Test Data workspace.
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
    tab: "library", // "library" | "collections" | "operations" | "datasets"
    datasetOriginFilter: "all", // "all" | "generated" | "user_supplied"
    collectionId: "COL-DYN-SCENARIOS",
    selectedItemKey: "",
    viewMode: "grid", // "grid" | "compact" | "list"
    sortBy: "recent_desc",
    kindFilter: "all",
    searchText: "",
    readyOnly: false,
    sidebarCollapsed: false,
    sidebarWidth: 264,
    expandedCols: new Set(["COL-DYN-FAV", "COL-DYN-SCENARIOS", "COL-DYN-BLUEPRINTS", "COL-DYN-DATASETS"]),
    addingCollection: false,
    newCollectionName: "",
    items: [],
    filteredItems: [],
    itemMap: new Map(),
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
    // Modals: null | "launch" | "generate" | "import"
    modal: null,
    modalError: "",
    launch: {
      item: null,
      targetMode: "virtual", // "physical" | "virtual" | "dry_run"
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
    const effective = resolveThemeFromEnv(hostState);
    el.dataset.libraryTheme = effective;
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
    const sig = `${entry.tab}|${entry.collectionId || ""}|${entry.itemKey || ""}`;
    const cur = ls.history[ls.historyIdx];
    if (cur && `${cur.tab}|${cur.collectionId || ""}|${cur.itemKey || ""}` === sig) return;
    ls.history = ls.history.slice(0, ls.historyIdx + 1);
    ls.history.push({ tab: entry.tab, collectionId: entry.collectionId || "", itemKey: entry.itemKey || "" });
    if (ls.history.length > 40) ls.history.shift();
    ls.historyIdx = ls.history.length - 1;
  }

  function syncCollections(cols) {
    ls.collections = Array.isArray(cols) ? cols : [];
    ls.colMap = new Map(ls.collections.map((c) => [c.collection_id, c]));
  }

  function syncItems(items) {
    ls.items = Array.isArray(items) ? items : [];
    ls.itemMap = new Map(ls.items.map((i) => [i.item_key, i]));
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
    if (ls.readyOnly && item.kind !== "dataset" && !item.compat_ready) {
      return false;
    }
    if (ls.readyOnly && item.kind === "dataset") {
      return false;
    }
    if (includeKind && ls.kindFilter !== "all" && item.kind !== ls.kindFilter) {
      return false;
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

  function activeRunCount() {
    const s = ls.operations?.summary || {};
    return Number(s.running || 0) + Number(s.cancelling || 0);
  }

  let bootstrapDirty = true;
  let modalReturnFocus = null;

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
      const target = dlg.querySelector('button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [href], [tabindex]:not([tabindex="-1"])');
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
        if (Number.isFinite(sw) && sw >= 204 && sw <= 420) ls.sidebarWidth = sw;
      }
      if (ls.selectedItemKey && !ls.itemMap.has(ls.selectedItemKey)) {
        ls.selectedItemKey = "";
        ls.detail = null;
      }
      ls.initialized = true;
      bootstrapDirty = false;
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

  async function refreshOperations() {
    try {
      const res = await requestJson("library/operations?limit=50");
      ls.operations = res || { summary: {}, runs: [] };
      renderBodyOnly();
    } catch (err) {
      notify(`Could not refresh operations: ${err.message}`, "warn");
    }
  }

  async function refreshFilteredItemsFromServer() {
    const params = new URLSearchParams();
    if (ls.collectionId && ls.collectionId !== "all") params.set("collection_id", ls.collectionId);
    if (ls.kindFilter && ls.kindFilter !== "all") params.set("kind", ls.kindFilter);
    if (ls.searchText.trim()) params.set("q", ls.searchText.trim());
    if (ls.readyOnly) params.set("ready_only", "true");
    params.set("sort", ls.sortBy || "recent_desc");
    try {
      const res = await requestJson(`library/items?${params.toString()}`);
      if (Array.isArray(res.collections)) syncCollections(res.collections);
      ls.filteredItems = Array.isArray(res.items) ? res.items : [];
      for (const it of ls.filteredItems) ls.itemMap.set(it.item_key, it);
      renderBodyOnly();
    } catch {
      // Keep client-side filtered view responsive if transient error occurs.
    }
  }

  async function openItemDetail(itemKey, { recordHistory = true } = {}) {
    if (!itemKey) return;
    const mySeq = ++detailReqSeq;
    ls.selectedItemKey = itemKey;
    ls.detail = null;
    ls.manageOpen = false;
    ls.confirmDeleteKey = "";
    ls.detailLoading = true;
    ls.detailError = "";
    ls.noteSaving = false;
    const cached = ls.itemMap.get(itemKey);
    ls.noteDraft = String(cached?.notes || "");
    ls.tagsDraft = Array.isArray(cached?.tags) ? cached.tags.join(", ") : "";
    if (recordHistory) pushHistory({ tab: ls.tab, collectionId: ls.collectionId, itemKey });
    render();
    try {
      const res = await requestJson(`library/items/${encodeURIComponent(itemKey)}`);
      if (mySeq !== detailReqSeq || ls.selectedItemKey !== itemKey) return;
      if (res?.item) {
        ls.detail = res;
        ls.itemMap.set(res.item.item_key, res.item);
        const idx = ls.items.findIndex((x) => x.item_key === res.item.item_key);
        if (idx >= 0) ls.items[idx] = res.item;
        ls.noteDraft = String(res.item.notes || "");
        ls.tagsDraft = Array.isArray(res.item.tags) ? res.item.tags.join(", ") : "";
      } else {
        ls.detail = null;
      }
    } catch (err) {
      if (mySeq !== detailReqSeq || ls.selectedItemKey !== itemKey) return;
      ls.detailError = `Could not load item details: ${err.message}`;
    } finally {
      if (mySeq === detailReqSeq && ls.selectedItemKey === itemKey) {
        ls.detailLoading = false;
        render();
      }
    }
  }

  async function loadGeneratorDefaults() {
    if (ls.gen.defaultsLoaded) return;
    try {
      const res = await requestJson("synthetic-studio/defaults");
      if (res?.config && typeof res.config === "object") {
        ls.gen.config = cloneJson(res.config);
        applyPresetToConfig(ls.gen.presetId, ls.gen.sizeId);
        ls.gen.defaultsLoaded = true;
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

  function openGenerateDataset() {
    if (!ls.visible || !ls.initialized) {
      void open({ tab: "datasets", openGenerate: true });
      return;
    }
    captureModalFocus();
    ls.modal = "generate";
    ls.modalError = "";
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

  // ---- Rendering Helpers ----
  function renderCard(item, { showDatasetQuick = false } = {}) {
    const badge = itemBadgeMeta(item);
    const kindLbl = itemKindLabel(item);
    const dlUrl = showDatasetQuick ? safeDownloadUrl(item.download_url) : "";
    const prevUrl = showDatasetQuick ? safePreviewUrl(item.preview_url) : "";
    return `
      <article class="lib-card" data-lib-open-item="${esc(item.item_key)}" tabindex="0" role="button" aria-label="${esc(item.title)} — ${esc(kindLbl)}">
        <div class="lib-card-art">
          ${renderArtworkSvg(item, esc, "card", 320, 180, true)}
          ${item.is_favorite ? `<span class="lib-card-fav" title="Favourited" aria-label="Favourited">★</span>` : ""}
          <span class="lib-card-kind-tag">${esc(kindLbl)}</span>
        </div>
        <div class="lib-card-body">
          <h4 class="lib-card-title" title="${esc(item.title)}">${esc(item.title)}</h4>
          <p class="lib-card-sub" title="${esc(formatCardSubtitle(item))}">${esc(formatCardSubtitle(item))}</p>
          <div class="lib-card-foot">
            <span class="lib-pill ${esc(badge.cls)}">${esc(badge.label)}</span>
            ${item.kind === "scenario" && item.eligible_count > 0
              ? `<span class="lib-muted" style="font-size:11px">${esc(plural(item.eligible_count, "device"))}</span>`
              : item.kind === "dataset" && item.content_origin === "generated" && item.counts?.images != null
                ? `<span class="lib-muted" style="font-size:11px">${esc(plural(item.counts.images, "image"))}</span>`
                : ""}
          </div>
        </div>
        ${showDatasetQuick && (dlUrl || prevUrl || item.local_path) ? `
          <div class="lib-card-quick">
            ${prevUrl ? `<a class="lib-btn lib-btn-sm" href="${esc(prevUrl)}" target="_blank" rel="noopener" data-lib-stop>Preview</a>` : ""}
            ${dlUrl ? `<a class="lib-btn lib-btn-sm" href="${esc(dlUrl)}" download data-lib-stop>Download .zip</a>` : ""}
            ${item.local_path ? `<button type="button" class="lib-btn lib-btn-sm" data-lib-copy="${esc(item.local_path)}" data-lib-copy-label="Folder path" data-lib-stop>Copy path</button>` : ""}
          </div>` : ""}
      </article>
    `;
  }

  function renderCompactCard(item) {
    const { hue, monogram } = artProps(item);
    const badge = itemBadgeMeta(item);
    return `
      <button type="button" class="lib-compact-card" data-lib-open-item="${esc(item.item_key)}">
        <span class="lib-compact-chip" style="background:linear-gradient(135deg,hsl(${hue},30%,32%),hsl(${(hue + 28) % 360},28%,18%))">${esc(monogram)}</span>
        <span class="lib-compact-meta">
          <span class="lib-compact-title">${item.is_favorite ? "★ " : ""}${esc(item.title)}</span>
          <span class="lib-compact-sub">${esc(itemKindLabel(item))} · ${esc(formatCardSubtitle(item))}</span>
        </span>
        <span class="lib-pill ${esc(badge.cls)}">${esc(badge.label)}</span>
      </button>
    `;
  }

  function renderTopbar() {
    const running = activeRunCount();
    const canBack = ls.historyIdx > 0;
    const canFwd = ls.historyIdx < ls.history.length - 1;
    const tabBtns = TABS.map((t) => {
      const active = ls.tab === t.id && !ls.selectedItemKey;
      const badge = t.id === "operations" && running > 0
        ? `<span class="lib-pill is-accent">${esc(running)}</span>`
        : "";
      return `<button type="button" class="lib-tab ${active ? "is-active" : ""}" data-lib-tab="${esc(t.id)}" role="tab" aria-selected="${active}">${esc(t.label)}${badge}</button>`;
    }).join("");
    return `
      <header class="lib-topbar">
        <div class="lib-topbar-left">
          <button type="button" class="lib-btn lib-btn-ghost lib-btn-icon" data-lib-toggle-sidebar title="${ls.sidebarCollapsed ? "Show sidebar" : "Hide sidebar"}" aria-label="${ls.sidebarCollapsed ? "Show sidebar" : "Hide sidebar"}">☰</button>
          <div class="lib-history-nav">
            <button type="button" class="lib-btn lib-btn-ghost lib-btn-icon" data-lib-back ${canBack ? "" : "disabled"} title="Back" aria-label="Back">‹</button>
            <button type="button" class="lib-btn lib-btn-ghost lib-btn-icon" data-lib-forward ${canFwd ? "" : "disabled"} title="Forward" aria-label="Forward">›</button>
          </div>
          <nav class="lib-tabs" role="tablist" aria-label="Library sections">${tabBtns}</nav>
        </div>
        <div class="lib-topbar-actions">
          <button type="button" class="lib-btn lib-btn-sm" data-lib-new-scenario>+ New scenario</button>
          <button type="button" class="lib-btn lib-btn-sm" data-lib-open-generate>+ Generate test data</button>
          <button type="button" class="lib-btn lib-btn-sm" data-lib-open-import>+ Import dataset</button>
        </div>
      </header>
    `;
  }

  function renderSidebarTreeHtml() {
    const smart = ls.collections.filter((c) => c.is_builtin);
    const custom = ls.collections.filter((c) => !c.is_builtin);

    const renderGroup = (col) => {
      const expanded = ls.expandedCols.has(col.collection_id);
      const filtered = getFilteredItemsForCollection(col.collection_id, false);
      const active = ls.tab === "collections" && ls.collectionId === col.collection_id && !ls.selectedItemKey;
      const childrenHtml = expanded
        ? `<div class="lib-col-children">
            ${filtered.length
              ? filtered.slice(0, 60).map((it) => {
                  const badge = itemBadgeMeta(it);
                  const dotCls = badge.cls || "is-slate";
                  const isSel = ls.selectedItemKey === it.item_key;
                  return `<button type="button" class="lib-side-item ${isSel ? "is-selected" : ""}" data-lib-open-item="${esc(it.item_key)}" title="${esc(it.title)} — ${esc(badge.label)}">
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
            <span class="lib-col-count">${esc(filtered.length)}</span>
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
    const running = activeRunCount();
    const total = Number(ls.counts?.total ?? ls.items.length);
    return `
      <aside class="lib-sidebar ${ls.sidebarCollapsed ? "is-collapsed" : ""}" style="--lib-sidebar-w:${Math.round(ls.sidebarWidth)}px" aria-label="Library navigation">
        <div class="lib-side-top">
          <button type="button" class="lib-side-home ${ls.tab === "library" && !ls.selectedItemKey ? "is-active" : ""}" data-lib-tab="library">
            <span>Home</span>
            <span class="lib-col-count">${esc(total)}</span>
          </button>
          <button type="button" class="lib-btn lib-btn-icon ${ls.tab === "collections" && !ls.selectedItemKey ? "is-active" : ""}" data-lib-tab="collections" title="Collections grid" aria-label="Collections grid">⊞</button>
          <button type="button" class="lib-btn lib-btn-icon" data-lib-toggle-new-col title="New collection" aria-label="New collection">+</button>
        </div>
        ${ls.addingCollection ? `
          <form class="lib-side-new-col" data-lib-new-col-form>
            <input type="text" class="lib-input" data-lib-new-col-input maxlength="80" placeholder="Collection name" value="${esc(ls.newCollectionName)}" aria-label="New collection name">
            <button type="submit" class="lib-btn lib-btn-primary lib-btn-sm">Add</button>
          </form>` : ""}
        <div class="lib-side-search-wrap">
          <input type="search" class="lib-side-search" data-lib-search value="${esc(ls.searchText)}" placeholder="Search scenarios, blueprints, packs…" aria-label="Search Library">
          <div class="lib-side-filter-row">
            <button type="button" class="lib-btn lib-btn-sm ${ls.readyOnly ? "is-active" : ""}" data-lib-toggle-ready aria-pressed="${ls.readyOnly}">Ready only</button>
            ${ls.searchText || ls.readyOnly ? `<button type="button" class="lib-btn lib-btn-ghost lib-btn-sm" data-lib-clear-filters>Clear</button>` : ""}
          </div>
        </div>
        <div class="lib-side-tree">${renderSidebarTreeHtml()}</div>
        <div class="lib-side-foot">
          <button type="button" class="lib-ops-shortcut ${ls.tab === "operations" && !ls.selectedItemKey ? "is-active" : ""}" data-lib-tab="operations">
            <span>Operations</span>
            ${running > 0
              ? `<span class="lib-pill is-accent">${esc(running)} active</span>`
              : `<span class="lib-muted" style="font-size:11px;font-weight:500">No active runs</span>`}
          </button>
        </div>
      </aside>
      ${ls.sidebarCollapsed ? "" : `<div class="lib-resizer" data-lib-resizer role="separator" aria-orientation="vertical" aria-label="Resize sidebar"></div>`}
    `;
  }

  function renderHomeShelves() {
    const recent = sortItemsList(ls.items.filter((i) => Number(i.execution_count || 0) > 0 && matchesLocalSearch(i)));
    const scenarios = sortItemsList(ls.items.filter((i) => i.kind === "scenario" && matchesLocalSearch(i)));
    const blueprints = sortItemsList(ls.items.filter((i) => i.kind === "blueprint" && matchesLocalSearch(i)));
    const datasets = sortItemsList(ls.items.filter((i) => i.kind === "dataset" && matchesLocalSearch(i)));

    if (!ls.items.length && !ls.loading) {
      return `
        <div class="lib-pane-inner">
          <div class="lib-empty">
            <h3>Your Library is ready</h3>
            <p>Create a scenario in Build, generate an offline synthetic test pack, or import a dataset file to begin.</p>
            <div class="lib-action-group" style="justify-content:center">
              <button type="button" class="lib-btn lib-btn-primary" data-lib-new-scenario>+ New scenario</button>
              <button type="button" class="lib-btn" data-lib-open-generate>+ Generate test data</button>
              <button type="button" class="lib-btn" data-lib-open-import>+ Import dataset</button>
            </div>
          </div>
        </div>
      `;
    }

    const shelf = (title, items, { colId, tab, limit = 8, isDataset = false } = {}) => {
      if (!items.length && !ls.searchText.trim()) return "";
      const visible = items.slice(0, limit);
      return `
        <section class="lib-shelf">
          <div class="lib-shelf-head">
            <div class="lib-shelf-title-group">
              <h3>${esc(title)}</h3>
              <span class="lib-pill">${esc(items.length)}</span>
            </div>
            ${colId
              ? `<button type="button" class="lib-btn lib-btn-ghost lib-btn-sm" data-lib-select-col="${esc(colId)}">View all →</button>`
              : tab
                ? `<button type="button" class="lib-btn lib-btn-ghost lib-btn-sm" data-lib-tab="${esc(tab)}">View all →</button>`
                : ""}
          </div>
          ${visible.length
            ? `<div class="lib-card-grid">${visible.map((it) => renderCard(it, { showDatasetQuick: isDataset })).join("")}</div>`
            : `<p class="lib-muted" style="margin:0">No matching items in ${esc(title.toLowerCase())}.</p>`}
        </section>
      `;
    };

    const anyMatches = recent.length || scenarios.length || blueprints.length || datasets.length;
    return `
      <div class="lib-pane-inner">
        ${ls.error ? `<div class="lib-callout is-bad">${esc(ls.error)}</div>` : ""}
        ${!anyMatches
          ? `<div class="lib-empty">
              <h3>No matching items</h3>
              <p>Try clearing the search query or turning off Ready only.</p>
              <button type="button" class="lib-btn" data-lib-clear-filters>Clear filters</button>
            </div>`
          : `
            ${recent.length ? shelf("Recently Executed", recent, { colId: "COL-DYN-RECENT", limit: 4 }) : ""}
            ${shelf("Scenarios", scenarios, { colId: "COL-DYN-SCENARIOS", limit: 8 })}
            ${shelf("Blueprints", blueprints, { colId: "COL-DYN-BLUEPRINTS", limit: 8 })}
            ${shelf("Datasets & Packs", datasets, { tab: "datasets", limit: 8, isDataset: true })}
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
      bodyHtml = `
        <div class="lib-empty">
          <h3>No items match this view</h3>
          <p>${col && !col.is_builtin ? "Add scenarios, blueprints, or datasets from any item's Manage menu." : "Adjust your filters or create a new scenario or test pack."}</p>
          ${ls.searchText || ls.readyOnly || ls.kindFilter !== "all"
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
                return `<tr class="is-clickable" data-lib-open-item="${esc(it.item_key)}">
                  <td><strong>${it.is_favorite ? "★ " : ""}${esc(it.title)}</strong></td>
                  <td>${esc(itemKindLabel(it))}</td>
                  <td><span class="lib-pill ${esc(badge.cls)}">${esc(badge.label)}</span></td>
                  <td class="lib-muted">${esc(formatCardSubtitle(it))}</td>
                  <td class="lib-muted">${esc(formatRelativeOrDate(it.last_executed_at || it.updated_at || it.created_at))}</td>
                </tr>`;
              }).join("")}
            </tbody>
          </table>
        </div>`;
    } else {
      bodyHtml = `<div class="lib-card-grid">${items.map((it) => renderCard(it, { showDatasetQuick: it.kind === "dataset" })).join("")}</div>`;
    }

    return `
      <div class="lib-pane-inner">
        <div class="lib-pane-head">
          <div>
            <h2>${esc(title)} <span class="lib-pill" style="vertical-align:middle;margin-left:6px">${esc(items.length)}</span></h2>
            <p>${col?.is_builtin ? "Smart collection updated automatically from live workspace records." : "Custom manual collection."}</p>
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
            <button type="button" class="lib-btn lib-btn-sm" data-lib-toggle-new-col>+ New collection</button>
          </div>
        </div>
        <div class="lib-toolbar">
          <div class="lib-toolbar-group">
            <select class="lib-select" data-lib-kind-filter aria-label="Filter by type">${kindOptions}</select>
            <select class="lib-select" data-lib-sort aria-label="Sort items">${sortOptions}</select>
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
    const hasActiveFilter = Boolean(ls.searchText.trim() || ls.readyOnly || ls.datasetOriginFilter !== "all");

    const emptyHtml = totalDatasets > 0 && hasActiveFilter
      ? `<div class="lib-empty">
          <h3>No packs match your filters</h3>
          <p>Adjust your search text, origin filter, or readiness toggle to view saved packs.</p>
          <div class="lib-action-group" style="justify-content:center">
            <button type="button" class="lib-btn" data-lib-clear-filters>Clear filters</button>
          </div>
        </div>`
      : `<div class="lib-empty">
          <h3>No packs saved yet</h3>
          <p>Generate a deterministic offline test pack with one click, or import your own CSV, JSON, JSONL, text, or media files.</p>
          <div class="lib-action-group" style="justify-content:center">
            <button type="button" class="lib-btn lib-btn-primary" data-lib-open-generate>+ Generate test data</button>
            <button type="button" class="lib-btn" data-lib-open-import>+ Import dataset</button>
          </div>
        </div>`;

    return `
      <div class="lib-pane-inner">
        <div class="lib-pane-head">
          <div>
            <h2>Datasets &amp; Packs</h2>
            <p>Offline deterministic synthetic packs and user-supplied datasets stored locally for attachment and staging.</p>
          </div>
          <div class="lib-toolbar-group">
            <button type="button" class="lib-btn lib-btn-primary" data-lib-open-generate>+ Generate test data</button>
            <button type="button" class="lib-btn" data-lib-open-import>+ Import dataset</button>
          </div>
        </div>
        <div class="lib-toolbar">
          <div class="lib-segmented" role="group" aria-label="Filter packs by origin">
            <button type="button" class="lib-seg-btn ${ls.datasetOriginFilter === "all" ? "is-active" : ""}" data-lib-ds-filter="all">All packs (${esc(allDatasets.length)})</button>
            <button type="button" class="lib-seg-btn ${ls.datasetOriginFilter === "generated" ? "is-active" : ""}" data-lib-ds-filter="generated">Generated (${esc(genCount)})</button>
            <button type="button" class="lib-seg-btn ${ls.datasetOriginFilter === "user_supplied" ? "is-active" : ""}" data-lib-ds-filter="user_supplied">User-supplied (${esc(usrCount)})</button>
          </div>
          <span class="lib-muted" style="font-size:12px">Limits: 20 MiB per text file · 100 MiB per media file · 50,000 rows · 500 files per folder.</span>
        </div>
        ${visible.length
          ? `<div class="lib-card-grid">${visible.map((it) => renderCard(it, { showDatasetQuick: true })).join("")}</div>`
          : emptyHtml}
      </div>
    `;
  }

  function renderOperationsView() {
    const runs = Array.isArray(ls.operations?.runs) ? ls.operations.runs : [];
    const summary = ls.operations?.summary || {};
    const running = Number(summary.running || 0) + Number(summary.cancelling || 0);
    const queued = runs.filter((r) => ["queued", "pending"].includes(String(r.state || "").toLowerCase())).length;
    const needsReview = Number(summary.paused || 0) + runs.filter((r) => String(r.state || "").toLowerCase() === "needs_review").length;
    const failed = Number(summary.failed || 0);
    const completed = Number(summary.completed || 0);

    return `
      <div class="lib-pane-inner">
        <div class="lib-pane-head">
          <div>
            <h2>Operations</h2>
            <p>Live and recent scenario runs recorded across your workspace.</p>
          </div>
          <button type="button" class="lib-btn" data-lib-refresh-ops>Refresh</button>
        </div>
        <div class="lib-summary-strip">
          <span class="lib-stat-chip ${running > 0 ? "is-accent" : ""}">Running <strong>${esc(running)}</strong></span>
          <span class="lib-stat-chip">Queued <strong>${esc(queued)}</strong></span>
          <span class="lib-stat-chip ${needsReview > 0 ? "is-warn" : ""}">Needs review <strong>${esc(needsReview)}</strong></span>
          <span class="lib-stat-chip ${failed > 0 ? "is-bad" : ""}">Failed <strong>${esc(failed)}</strong></span>
          <span class="lib-stat-chip ${completed > 0 ? "is-good" : ""}">Completed <strong>${esc(completed)}</strong></span>
        </div>
        ${runs.length
          ? `<div class="lib-table-wrap">
              <table class="lib-table">
                <thead>
                  <tr>
                    <th>Scenario</th>
                    <th>State</th>
                    <th>Started</th>
                    <th>Duration</th>
                    <th>Nodes</th>
                    <th>Summary</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  ${runs.map((r) => {
                    const sm = runStateMeta(r.state);
                    const firstNode = Array.isArray(r.nodes) ? r.nodes[0] : null;
                    return `<tr>
                      <td>
                        <strong>${esc(r.scenario_name || r.scenario_id || "Scenario")}</strong>
                        <div class="lib-muted lib-mono" style="font-size:11px">Rev ${esc(r.scenario_revision || 1)} · ${esc(r.id)}</div>
                      </td>
                      <td><span class="lib-pill ${esc(sm.cls)}">${esc(sm.label)}</span></td>
                      <td class="lib-muted">${esc(formatDateShort(r.started_at))}</td>
                      <td class="lib-muted">${esc(formatDuration(r.started_at, r.ended_at))}</td>
                      <td class="lib-muted">${esc(r.node_count ?? (r.nodes?.length || 0))}</td>
                      <td class="lib-muted">${esc(r.summary || "—")}</td>
                      <td>
                        <div class="lib-action-group">
                          <button type="button" class="lib-btn lib-btn-sm" data-lib-open-journal="${esc(r.id)}" data-lib-journal-node="${esc(firstNode?.node_id || "")}">Inspect in Journal</button>
                          ${r.scenario_id ? `<button type="button" class="lib-btn lib-btn-ghost lib-btn-sm" data-lib-open-build-scn="${esc(r.scenario_id)}">Open in Build</button>` : ""}
                        </div>
                      </td>
                    </tr>`;
                  }).join("")}
                </tbody>
              </table>
            </div>`
          : `<div class="lib-empty">
              <h3>No scenario runs recorded</h3>
              <p>Launch a scenario from Library to monitor execution status and inspect evidence in Journal.</p>
              <button type="button" class="lib-btn" data-lib-select-col="COL-DYN-SCENARIOS">Browse scenarios</button>
            </div>`}
      </div>
    `;
  }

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
          <span class="lib-muted" style="font-size:11.5px">${esc(plural(item.eligible_count || 0, "eligible device"))} of ${esc(matrix.length)}</span>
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
    if (!item) return renderHomeShelves();

    const { monogram } = artProps(item);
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
        : "← Back to Library";

    let actionLeft = "";
    let kpis = "";
    let bodyHtml = "";

    if (item.kind === "scenario") {
      const lastOutcome = item.last_execution_status ? runStateMeta(item.last_execution_status).label : "Never run";
      actionLeft = `
        <button type="button" class="lib-btn lib-btn-launch" data-lib-launch-item="${esc(item.item_key)}">▶ Launch scenario</button>
        <span class="lib-pill">Rev ${esc(item.revision || 1)}</span>
        <button type="button" class="lib-btn" data-lib-open-build="${esc(item.item_key)}">Open in Build</button>
      `;
      kpis = `
        <div class="lib-kpi-row">
          <div class="lib-kpi"><span class="lib-kpi-label">Eligible devices</span><span class="lib-kpi-value">${esc(item.eligible_count || 0)}</span><span class="lib-kpi-sub">Ready or ready with drift</span></div>
          <div class="lib-kpi"><span class="lib-kpi-label">Required apps</span><span class="lib-kpi-value">${esc(reqApps.length)}</span><span class="lib-kpi-sub">${esc(plural(item.node_count || 0, "node"))} in scenario</span></div>
          <div class="lib-kpi"><span class="lib-kpi-label">Recorded runs</span><span class="lib-kpi-value">${esc(item.execution_count || 0)}</span><span class="lib-kpi-sub">Live scenario history</span></div>
          <div class="lib-kpi"><span class="lib-kpi-label">Last outcome</span><span class="lib-kpi-value" style="font-size:16px">${esc(lastOutcome)}</span><span class="lib-kpi-sub">${esc(formatDateShort(item.last_executed_at))}</span></div>
        </div>
      `;
      bodyHtml = `
        <div class="lib-detail-grid">
          <div style="display:flex;flex-direction:column;gap:16px">
            ${renderDeviceCompatibilityPanel(item)}
            <section class="lib-panel">
              <div class="lib-panel-head">
                <h3>Execution &amp; Journal history</h3>
                <span class="lib-muted" style="font-size:11.5px">${esc(plural(runs.length, "run"))}</span>
              </div>
              ${runs.length
                ? `<div class="lib-table-wrap">
                    <table class="lib-table">
                      <thead><tr><th>Run</th><th>State</th><th>Started</th><th>Summary</th><th></th></tr></thead>
                      <tbody>
                        ${runs.map((r) => {
                          const sm = runStateMeta(r.state);
                          return `<tr class="is-clickable" data-lib-open-journal="${esc(r.id)}">
                            <td class="lib-mono">${esc(r.id)}<div class="lib-muted" style="font-size:11px">Rev ${esc(r.scenario_revision || item.revision || 1)}</div></td>
                            <td><span class="lib-pill ${esc(sm.cls)}">${esc(sm.label)}</span></td>
                            <td class="lib-muted">${esc(formatDateShort(r.started_at))}</td>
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
                ? `<div class="lib-chip-row">${reqApps.map((a) => `<span class="lib-pill is-accent">${esc(a)}</span>`).join("")}</div>`
                : `<p class="lib-muted" style="margin:0">No application requirements detected.</p>`}
            </section>
            ${renderNotesPanel(item)}
          </div>
        </div>
      `;
    } else if (item.kind === "blueprint") {
      const bpSteps = Array.isArray(matchedDetail?.blueprint?.steps) ? matchedDetail.blueprint.steps : [];
      actionLeft = `
        <button type="button" class="lib-btn lib-btn-primary" data-lib-open-build="${esc(item.item_key)}">Open in Build</button>
        <span class="lib-pill">v${esc(item.version || "1.0")}</span>
        ${item.book_name ? `<span class="lib-pill">${esc(item.book_name)}</span>` : ""}
      `;
      kpis = `
        <div class="lib-kpi-row">
          <div class="lib-kpi"><span class="lib-kpi-label">Steps</span><span class="lib-kpi-value">${esc(item.step_count || bpSteps.length)}</span><span class="lib-kpi-sub">Reusable actions</span></div>
          <div class="lib-kpi"><span class="lib-kpi-label">Roles</span><span class="lib-kpi-value">${esc(item.role_count || 1)}</span><span class="lib-kpi-sub">Phone bindings</span></div>
          <div class="lib-kpi"><span class="lib-kpi-label">Required apps</span><span class="lib-kpi-value">${esc(reqApps.length)}</span><span class="lib-kpi-sub">${esc(item.category || "General")}</span></div>
          <div class="lib-kpi"><span class="lib-kpi-label">Eligible devices</span><span class="lib-kpi-value">${esc(item.eligible_count || 0)}</span><span class="lib-kpi-sub">Ready or ready with drift</span></div>
        </div>
      `;
      bodyHtml = `
        <div class="lib-detail-grid">
          <div style="display:flex;flex-direction:column;gap:16px">
            ${renderDeviceCompatibilityPanel(item)}
            ${bpSteps.length ? `
              <details class="lib-expander">
                <summary>Blueprint steps (${esc(bpSteps.length)})</summary>
                <div class="lib-expander-body">
                  <div class="lib-table-wrap">
                    <table class="lib-table">
                      <thead><tr><th>#</th><th>App / kind</th><th>Action</th><th>Label</th></tr></thead>
                      <tbody>
                        ${bpSteps.map((s, idx) => `<tr>
                          <td class="lib-muted">${esc(idx + 1)}</td>
                          <td class="lib-mono">${esc(s.app_id || s.kind || "step")}</td>
                          <td class="lib-mono">${esc(s.action_id || s.action || "—")}</td>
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
                ? `<div class="lib-chip-row">${reqApps.map((a) => `<span class="lib-pill is-accent">${esc(a)}</span>`).join("")}</div>`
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
          ? `<button type="button" class="lib-pill is-good is-btn" data-lib-copy="${esc(item.seed)}" data-lib-copy-label="Seed" title="Copy seed">Seed #${esc(item.seed)} · Copy</button>`
          : ""}
        ${prevUrl ? `<a class="lib-btn lib-btn-sm" href="${esc(prevUrl)}" target="_blank" rel="noopener">Open preview</a>` : ""}
        ${briefUrl ? `<a class="lib-btn lib-btn-sm" href="${esc(briefUrl)}" target="_blank" rel="noopener">Open case brief</a>` : ""}
        ${dlUrl ? `<a class="lib-btn lib-btn-primary lib-btn-sm" href="${esc(dlUrl)}" download>Download .zip</a>` : ""}
        ${item.local_path ? `<button type="button" class="lib-btn lib-btn-sm" data-lib-copy="${esc(item.local_path)}" data-lib-copy-label="Folder path">Copy folder path</button>` : ""}
        ${typeof onStageToVm === "function" ? `<button type="button" class="lib-btn lib-btn-sm" data-lib-stage-vm="${esc(item.item_key)}">Stage to virtual phone</button>` : ""}
        ${ls.confirmDeleteKey === item.item_key
          ? `<span class="lib-inline-confirm">
              <span>Delete pack from disk?</span>
              <button type="button" class="lib-btn lib-btn-danger lib-btn-sm" data-lib-confirm-del-ds="${esc(item.item_key)}">Delete</button>
              <button type="button" class="lib-btn lib-btn-ghost lib-btn-sm" data-lib-cancel-del-ds>Cancel</button>
            </span>`
          : `<button type="button" class="lib-btn lib-btn-danger lib-btn-sm" data-lib-ask-del-ds="${esc(item.item_key)}">Delete</button>`}
      `;

      kpis = isGenerated
        ? `<div class="lib-kpi-row">
            <div class="lib-kpi"><span class="lib-kpi-label">Personas</span><span class="lib-kpi-value">${esc(counts.personas || 0)}</span></div>
            <div class="lib-kpi"><span class="lib-kpi-label">Messages</span><span class="lib-kpi-value">${esc(counts.messages || 0)}</span></div>
            <div class="lib-kpi"><span class="lib-kpi-label">Images</span><span class="lib-kpi-value">${esc(counts.images || 0)}</span></div>
            <div class="lib-kpi"><span class="lib-kpi-label">Videos</span><span class="lib-kpi-value">${esc(counts.videos || 0)}</span></div>
            <div class="lib-kpi"><span class="lib-kpi-label">Docs</span><span class="lib-kpi-value">${esc(counts.docs ?? (Number(counts.documents || 0) + Number(counts.notes || 0)))}</span></div>
          </div>`
        : `<div class="lib-kpi-row">
            <div class="lib-kpi"><span class="lib-kpi-label">Items</span><span class="lib-kpi-value">${esc(counts.items || 0)}</span></div>
            <div class="lib-kpi"><span class="lib-kpi-label">Files</span><span class="lib-kpi-value">${esc(counts.files || srcFiles.length || 0)}</span></div>
            <div class="lib-kpi"><span class="lib-kpi-label">Format</span><span class="lib-kpi-value" style="font-size:16px">${esc(String(item.detected_kind || "data").toUpperCase())}</span></div>
            <div class="lib-kpi"><span class="lib-kpi-label">Warnings</span><span class="lib-kpi-value">${esc(counts.warnings ?? warnings.length)}</span></div>
          </div>`;

      bodyHtml = `
        <div class="lib-detail-grid">
          <div style="display:flex;flex-direction:column;gap:16px">
            <section class="lib-panel">
              <h3>Provenance &amp; integrity</h3>
              <dl class="lib-meta-kv">
                <dt>Pack ID</dt><dd class="lib-mono">${esc(item.entity_id)}</dd>
                <dt>Origin</dt><dd>${esc(isGenerated ? "Offline deterministic generator (synthetic)" : "User-supplied dataset import")}</dd>
                <dt>Created</dt><dd>${esc(formatDateShort(item.created_at))}</dd>
                ${item.local_path ? `<dt>Folder path</dt><dd class="lib-mono">${esc(item.local_path)}</dd>` : ""}
                ${item.manifest_sha256 ? `<dt>Manifest SHA-256</dt><dd><div class="lib-digest-row"><span class="lib-mono">${esc(item.manifest_sha256)}</span><button type="button" class="lib-btn lib-btn-sm" data-lib-copy="${esc(item.manifest_sha256)}" data-lib-copy-label="SHA-256 digest">Copy</button></div></dd>` : ""}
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
                      <div class="lib-mono" style="font-size:11px;color:var(--lib-text-muted)">${esc(pi.kind || pi.type || "record")} ${pi.filename ? `· ${esc(pi.filename)}` : ""}</div>
                      <div>${esc(pi.body || pi.text || pi.title || pi.relative_path || JSON.stringify(pi).slice(0, 180))}</div>
                    </div>`).join("")}
                </div>
              </section>` : ""}
            ${suggested.length ? `
              <details class="lib-expander">
                <summary>Suggested actions (${esc(suggested.length)})</summary>
                <div class="lib-expander-body">
                  <ul style="margin:0 0 0 18px;padding:0;font-size:12px">
                    ${suggested.slice(0, 12).map((sa) => `<li><span class="lib-mono">${esc(sa.app_id || "manual")}.${esc(sa.action_id || sa.kind || "step")}</span> — ${esc(sa.label || sa.description || "Review in Build")}</li>`).join("")}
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
          <span class="lib-muted lib-mono" style="font-size:11px">${esc(item.item_key)}</span>
        </div>
        <article class="lib-hero-card">
          <div class="lib-hero-banner">
            <div class="lib-hero-bg">${renderArtworkSvg(item, esc, "hero", 1200, 260, false)}</div>
            <div class="lib-hero-scrim"></div>
            <div class="lib-hero-content">
              <div class="lib-hero-monogram">${esc(monogram)}</div>
              <div class="lib-hero-titles">
                <div class="lib-hero-badges">
                  <span class="lib-hero-tag">${esc(kindLbl)}</span>
                  <span class="lib-pill ${esc(badge.cls)}">${esc(badge.label)}</span>
                  ${item.kind === "scenario" ? `<span class="lib-hero-tag">Rev ${esc(item.revision || 1)}</span>` : ""}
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

  function renderMainContent() {
    if (ls.loading && !ls.initialized) {
      return `<div class="lib-pane-inner"><div class="lib-empty"><span class="lib-spin"></span><p>Loading Library…</p></div></div>`;
    }
    if (ls.selectedItemKey) return renderHeroDetail();
    if (ls.tab === "collections") return renderCollectionsView();
    if (ls.tab === "operations") return renderOperationsView();
    if (ls.tab === "datasets") return renderDatasetsView();
    return renderHomeShelves();
  }

  // ---- Modals ----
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
        <div class="lib-modal" role="dialog" aria-modal="true" aria-labelledby="lib-launch-title">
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
                                <span class="lib-mono lib-muted" style="font-size:11px">${esc(d.device_id)}</span>
                              </div>
                              <div class="lib-muted" style="font-size:11.5px;margin-top:2px">${esc(reasons || "No extra notes.")}</div>
                            </div>
                          </label>`;
                        }).join("")}
                      </div>`
                    : `<div class="lib-callout is-warn">No ${l.targetMode === "physical" ? "physical" : "virtual"} phones are registered yet. Switch to Dry-run simulation or open Device Manager to register one.</div>`}
                </div>`}

            <label class="lib-field">Attach dataset pack (optional)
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
              ${l.launching ? `<span class="lib-spin"></span> Launching…` : "▶ Launch"}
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
        <div class="lib-modal is-wide" role="dialog" aria-modal="true" aria-labelledby="lib-gen-title">
          <div class="lib-modal-head">
            <div>
              <h2 id="lib-gen-title">Generate test data</h2>
              <p>Creates a local deterministic synthetic pack with fictional UK drama numbers and .example addresses.</p>
            </div>
            <button type="button" class="lib-btn lib-btn-ghost lib-btn-icon" data-lib-close-modal aria-label="Close">×</button>
          </div>
          <div class="lib-modal-body">
            <!-- Layer 1: Instant preset-first entry -->
            <div class="lib-preset-grid" role="group" aria-label="Test pack presets">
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
                <div class="lib-segmented" role="group" aria-label="Pack size">
                  <button type="button" class="lib-seg-btn ${g.sizeId === "small" ? "is-active" : ""}" data-lib-gen-size="small">Small</button>
                  <button type="button" class="lib-seg-btn ${g.sizeId === "medium" ? "is-active" : ""}" data-lib-gen-size="medium">Medium</button>
                  <button type="button" class="lib-seg-btn ${g.sizeId === "large" ? "is-active" : ""}" data-lib-gen-size="large">Large</button>
                </div>
              </div>
            </div>

            <!-- Layer 2: Immediate feedback & live preview -->
            ${ls.modalError ? `<div class="lib-callout is-bad">${esc(ls.modalError)}</div>` : ""}
            ${g.loading ? `<div class="lib-callout is-accent" style="display:flex;align-items:center;gap:8px"><span class="lib-spin"></span> Generating local synthetic pack…</div>` : ""}
            ${res ? `
              <section class="lib-gen-result" aria-live="polite">
                <div class="lib-panel-head">
                  <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
                    <strong>Pack saved to Datasets &amp; Packs</strong>
                    <button type="button" class="lib-pill is-good is-btn" data-lib-copy="${esc(res.manifest?.seed ?? cfg.seed)}" data-lib-copy-label="Seed">Seed #${esc(res.manifest?.seed ?? cfg.seed)} · Copy</button>
                  </div>
                  <span class="lib-mono lib-muted" style="font-size:11px">${esc(res.bundle_id || "")}</span>
                </div>
                <div class="lib-chip-row">
                  <span class="lib-pill">${esc(plural(counts.participants || 0, "persona"))}</span>
                  <span class="lib-pill">${esc(plural(counts.messages || 0, "message"))}</span>
                  <span class="lib-pill">${esc(plural(counts.images || 0, "image"))}</span>
                  <span class="lib-pill">${esc(plural(counts.videos || 0, "video"))}</span>
                  <span class="lib-pill">${esc(plural(Number(counts.documents || 0) + Number(counts.notes || 0), "doc"))}</span>
                </div>
                <div class="lib-action-group">
                  ${dlUrl ? `<a class="lib-btn lib-btn-primary lib-btn-sm" href="${esc(dlUrl)}" download>Download .zip</a>` : ""}
                  ${res.local_path ? `<button type="button" class="lib-btn lib-btn-sm" data-lib-copy="${esc(res.local_path)}" data-lib-copy-label="Folder path">Copy folder path</button>` : ""}
                  ${prevUrl ? `<a class="lib-btn lib-btn-sm" href="${esc(prevUrl)}" target="_blank" rel="noopener">Open preview</a>` : ""}
                  ${briefUrl ? `<a class="lib-btn lib-btn-sm" href="${esc(briefUrl)}" target="_blank" rel="noopener">Open case brief</a>` : ""}
                  ${res.bundle_id ? `<button type="button" class="lib-btn lib-btn-sm" data-lib-inspect-gen-bundle="${esc(res.bundle_id)}">Inspect pack details</button>` : ""}
                </div>
                ${thumbs.length ? `
                  <div class="lib-thumb-grid">
                    ${thumbs.map((img) => {
                      const uri = safePngUri(img.data_uri);
                      return `<div class="lib-thumb">
                        ${uri ? `<img src="${uri}" alt="${esc(img.filename)}">` : ""}
                        <span class="lib-mono lib-muted" style="font-size:10.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(img.filename)}</span>
                      </div>`;
                    }).join("")}
                  </div>` : ""}
                ${sampleMsgs.length ? `
                  <div style="display:flex;flex-direction:column;gap:5px">
                    ${sampleMsgs.map((m) => `<div class="lib-msg-preview">
                      <div class="lib-muted lib-mono" style="font-size:10.5px">${esc(m.sender_id)} → ${esc(m.recipient_id)}</div>
                      <div>${esc(m.body)}</div>
                    </div>`).join("")}
                  </div>` : ""}
              </section>` : ""}

            <!-- Layer 3: Collapsed reproducibility & advanced settings -->
            <details class="lib-expander" ${g.advancedOpen ? "open" : ""} data-lib-gen-advanced>
              <summary>Reproducibility &amp; advanced</summary>
              <div class="lib-expander-body">
                <div class="lib-form-grid">
                  <label class="lib-field">Seed
                    <div style="display:flex;gap:6px">
                      <input type="number" class="lib-input lib-mono" style="flex:1 1 auto" data-lib-gen-num="seed" value="${esc(cfg.seed ?? 42)}">
                      <button type="button" class="lib-btn lib-btn-sm" data-lib-gen-rand-seed>Randomise</button>
                    </div>
                  </label>
                  <label class="lib-field">Messages (1–200)
                    <input type="number" min="1" max="200" class="lib-input" data-lib-gen-num="message_count" value="${esc(cfg.message_count ?? 8)}">
                  </label>
                  <label class="lib-field">PNG images (1–24)
                    <input type="number" min="1" max="24" class="lib-input" data-lib-gen-num="media_count" value="${esc(cfg.media_count ?? 2)}">
                  </label>
                  <label class="lib-field">Documents (1–16)
                    <input type="number" min="1" max="16" class="lib-input" data-lib-gen-num="document_count" value="${esc(cfg.document_count ?? 2)}">
                  </label>
                  <label class="lib-field">Videos (0–8)
                    <input type="number" min="0" max="8" class="lib-input" data-lib-gen-num="video_count" value="${esc(cfg.video_count ?? 0)}">
                  </label>
                  <label class="lib-field">Timeline hours (1–720)
                    <input type="number" min="1" max="720" class="lib-input" data-lib-gen-num="relative_timeline_hours" value="${esc(cfg.relative_timeline_hours ?? 4)}">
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
                          <td class="lib-mono">${esc(p.persona_id)}</td>
                          <td><input class="lib-input" style="width:100%" data-lib-gen-p="${idx}" data-lib-gen-pf="display_name" value="${esc(p.display_name || "")}"></td>
                          <td><input class="lib-input" style="width:100%" data-lib-gen-p="${idx}" data-lib-gen-pf="handle" value="${esc(p.handle || "")}"></td>
                          <td><input class="lib-input lib-mono" style="width:100%" data-lib-gen-p="${idx}" data-lib-gen-pf="phone_number" value="${esc(p.phone_number || "")}"></td>
                          <td><input class="lib-input lib-mono" style="width:100%" data-lib-gen-p="${idx}" data-lib-gen-pf="email" value="${esc(p.email || "")}"></td>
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
              ${g.loading ? `<span class="lib-spin"></span> Generating…` : "Generate pack"}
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
        <div class="lib-modal" role="dialog" aria-modal="true" aria-labelledby="lib-imp-title">
          <div class="lib-modal-head">
            <div>
              <h2 id="lib-imp-title">Import dataset</h2>
              <p>Upload files from your computer as a user-supplied pack stored locally.</p>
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
                  const bad = !info.allowed || over;
                  return `<div class="lib-file-row">
                    <div style="min-width:0;flex:1 1 auto">
                      <span class="lib-mono">${esc(f.name)}</span>
                      <span class="lib-muted" style="margin-left:6px">${esc(formatBytes(f.size))}</span>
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
                <input type="text" class="lib-input lib-mono" data-lib-imp-role value="${esc(imp.targetRole)}" placeholder="device_a">
              </label>
            </div>

            <p class="lib-muted" style="margin:0;font-size:11.5px">Limits: 20 MiB per text file · 100 MiB per media file · 50,000 rows · 500 files per folder.</p>

            ${imp.progressText ? `<div class="lib-callout is-accent" style="display:flex;align-items:center;gap:8px">${imp.uploading ? `<span class="lib-spin"></span>` : ""} ${esc(imp.progressText)}</div>` : ""}
            ${ls.modalError ? `<div class="lib-callout is-bad">${esc(ls.modalError)}</div>` : ""}

            ${res ? `
              <section class="lib-gen-result" aria-live="polite">
                <div class="lib-panel-head">
                  <strong>User-supplied pack imported</strong>
                  <span class="lib-pill is-violet">${esc(String(res.detected_kind || "data").toUpperCase())}</span>
                </div>
                <div class="lib-chip-row">
                  <span class="lib-pill">${esc(plural(res.counts?.items ?? (res.items?.length || 0), "item"))}</span>
                  <span class="lib-pill">${esc(plural(res.counts?.warnings ?? (res.warnings?.length || 0), "warning"))}</span>
                </div>
                <div class="lib-action-group">
                  ${dlUrl ? `<a class="lib-btn lib-btn-sm" href="${esc(dlUrl)}" download>Download .zip</a>` : ""}
                  ${res.import_id ? `<button type="button" class="lib-btn lib-btn-primary lib-btn-sm" data-lib-inspect-imp-pack="${esc(res.import_id)}">Inspect pack details</button>` : ""}
                </div>
              </section>` : ""}

            <details class="lib-expander" ${imp.folderOpen ? "open" : ""} data-lib-imp-folder-details>
              <summary>Or import from local folder path…</summary>
              <div class="lib-expander-body">
                <label class="lib-field">Local file or folder path
                  <input type="text" class="lib-input lib-mono" data-lib-imp-folder-path value="${esc(imp.folderPath)}" placeholder="e.g. C:\\Samples\\case_pack">
                </label>
                <div class="lib-form-grid">
                  <label class="lib-field">Format
                    <select class="lib-select" data-lib-imp-folder-kind>
                      ${IMPORT_KINDS.map((k) => `<option value="${esc(k.id)}" ${imp.folderKind === k.id ? "selected" : ""}>${esc(k.label)}</option>`).join("")}
                    </select>
                  </label>
                  <label class="lib-field">Target role
                    <input type="text" class="lib-input lib-mono" data-lib-imp-folder-role value="${esc(imp.folderRole)}" placeholder="device_a">
                  </label>
                </div>
                <label class="lib-popover-check" style="padding:0">
                  <input type="checkbox" data-lib-imp-folder-copy ${imp.folderCopy ? "checked" : ""}>
                  <span>Copy files into local pack folder</span>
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

  function renderModalHtml() {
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

  function renderBodyOnly() {
    const el = resolveMount();
    if (!el) return;
    const tree = el.querySelector(".lib-side-tree");
    const main = el.querySelector(".lib-main");
    if (tree) tree.innerHTML = renderSidebarTreeHtml();
    if (main) main.innerHTML = renderMainContent();
  }

  function render() {
    const el = resolveMount();
    if (!el) return;
    // Preserve search input focus if re-rendering full shell.
    const active = typeof document !== "undefined" ? document.activeElement : null;
    const hadSearchFocus = active && el.contains(active) && active.hasAttribute("data-lib-search");
    const selStart = hadSearchFocus ? active.selectionStart : null;
    const selEnd = hadSearchFocus ? active.selectionEnd : null;

    el.innerHTML = `
      ${renderTopbar()}
      <div class="lib-body">
        ${renderSidebarShell()}
        <main class="lib-main" aria-label="Library content">${renderMainContent()}</main>
      </div>
      <div data-lib-modal-host>${renderModalHtml()}</div>
    `;

    if (hadSearchFocus) {
      const nextSearch = el.querySelector("[data-lib-search]");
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
    if (!clean) return;
    try {
      const res = await requestJson("library/collections", { method: "POST", body: { name: clean } });
      if (Array.isArray(res.collections)) syncCollections(res.collections);
      ls.addingCollection = false;
      ls.newCollectionName = "";
      if (res.collection?.collection_id) {
        ls.expandedCols.add(res.collection.collection_id);
        if (ls.manageOpen && ls.selectedItemKey) {
          await handleSetMembership(res.collection.collection_id, ls.selectedItemKey, true);
        } else {
          ls.tab = "collections";
          ls.collectionId = res.collection.collection_id;
          ls.selectedItemKey = "";
        }
      }
      notify(`Collection "${clean}" created.`);
      render();
    } catch (err) {
      notify(`Could not create collection: ${err.message}`, "warn");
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
      ls.selectedItemKey = "";
      ls.detail = null;
      ls.tab = "datasets";
      await loadBootstrap({ applySavedUi: false });
      notify("Pack deleted.");
    } catch (err) {
      notify(`Could not delete pack: ${err.message}`, "warn");
    }
  }

  async function handleGenerateSubmit() {
    ls.gen.loading = true;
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
      notify(`Generated pack saved (Seed #${res.manifest?.seed ?? cfg.seed}).`);
    } catch (err) {
      ls.modalError = err.message || "Could not generate synthetic pack.";
    } finally {
      ls.gen.loading = false;
      renderModal();
    }
  }

  async function handleUploadFiles() {
    if (!ls.imp.files.length) return;
    ls.imp.uploading = true;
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
      notify("Dataset imported as a user-supplied pack.");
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
      notify("Local folder imported as a user-supplied pack.");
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
      if (ls.selectedItemKey === l.item.item_key) {
        await openItemDetail(l.item.item_key, { recordHistory: false });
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
    ls.tab = entry.tab || "library";
    if (entry.collectionId) ls.collectionId = entry.collectionId;
    ls.selectedItemKey = entry.itemKey || "";
    ls.manageOpen = false;
    if (ls.selectedItemKey) {
      void openItemDetail(ls.selectedItemKey, { recordHistory: false });
    } else {
      ls.detail = null;
      render();
    }
  }

  // ---- Event Binding ----
  function bindEvents(el) {
    if (bound || !el) return;
    bound = true;

    const onDocKeyDown = (ev) => {
      if (!ls.visible) return;
      if (ev.key === "Tab" && ls.modal) {
        trapDialogTab(el.querySelector('.lib-modal[role="dialog"][aria-modal="true"]'), ev);
        return;
      }
      if (ev.key === "Escape") {
        if (ls.modal) {
          ev.preventDefault();
          closeModal();
        } else if (ls.manageOpen) {
          ls.manageOpen = false;
          render();
        }
      }
    };
    document.addEventListener("keydown", onDocKeyDown);

    const onAppearance = () => {
      syncTheme();
    };
    window.addEventListener("puma:appearance-changed", onAppearance);

    el.addEventListener("click", (ev) => {
      const target = ev.target;
      if (!(target instanceof Element)) return;

      // Close Manage popover when clicking outside.
      if (ls.manageOpen && !target.closest(".lib-menu-anchor")) {
        ls.manageOpen = false;
        renderBodyOnly();
      }

      // Close modal on backdrop click.
      if (target.matches("[data-lib-modal-backdrop]")) {
        closeModal();
        return;
      }

      // Stop propagation links inside clickable cards (Preview, Download, Copy path).
      const copyBtn = target.closest("[data-lib-copy]");
      if (copyBtn) {
        ev.preventDefault();
        ev.stopPropagation();
        copyText(copyBtn.getAttribute("data-lib-copy"), copyBtn.getAttribute("data-lib-copy-label") || "Value");
        return;
      }

      if (target.closest("[data-lib-stop]")) {
        ev.stopPropagation();
        return;
      }

      // Top actions & modal triggers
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
        const nextTab = tabBtn.getAttribute("data-lib-tab");
        ls.tab = nextTab;
        ls.selectedItemKey = "";
        ls.detail = null;
        ls.manageOpen = false;
        pushHistory({ tab: nextTab, collectionId: ls.collectionId, itemKey: "" });
        if (nextTab === "operations") void refreshOperations();
        render();
        return;
      }

      // Sidebar controls
      if (target.closest("[data-lib-toggle-ready]")) {
        ls.readyOnly = !ls.readyOnly;
        schedulePersistUi();
        render();
        if (ls.tab === "collections") void refreshFilteredItemsFromServer();
        return;
      }
      if (target.closest("[data-lib-clear-filters]")) {
        ls.searchText = "";
        ls.readyOnly = false;
        ls.kindFilter = "all";
        ls.datasetOriginFilter = "all";
        schedulePersistUi();
        render();
        return;
      }
      if (target.closest("[data-lib-toggle-new-col]")) {
        ls.addingCollection = !ls.addingCollection;
        ls.sidebarCollapsed = false;
        render();
        if (ls.addingCollection) el.querySelector("[data-lib-new-col-input]")?.focus();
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
        ls.selectedItemKey = "";
        ls.detail = null;
        ls.expandedCols.add(cid);
        pushHistory({ tab: "collections", collectionId: cid, itemKey: "" });
        schedulePersistUi();
        render();
        void refreshFilteredItemsFromServer();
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
      if (target.closest("[data-lib-refresh-ops]")) {
        void refreshOperations();
        return;
      }

      // Open item detail
      const openItemEl = target.closest("[data-lib-open-item]");
      if (openItemEl) {
        const key = openItemEl.getAttribute("data-lib-open-item");
        void openItemDetail(key);
        return;
      }
      if (target.closest("[data-lib-close-detail]")) {
        ls.selectedItemKey = "";
        ls.detail = null;
        ls.manageOpen = false;
        pushHistory({ tab: ls.tab, collectionId: ls.collectionId, itemKey: "" });
        render();
        return;
      }

      // Hero actions
      const favBtn = target.closest("[data-lib-toggle-fav]");
      if (favBtn) {
        void handleToggleFavorite(favBtn.getAttribute("data-lib-toggle-fav"));
        return;
      }
      if (target.closest("[data-lib-toggle-manage]")) {
        ls.manageOpen = !ls.manageOpen;
        renderBodyOnly();
        return;
      }
      if (target.closest("[data-lib-manage-new-col]")) {
        ls.addingCollection = true;
        ls.sidebarCollapsed = false;
        render();
        el.querySelector("[data-lib-new-col-input]")?.focus();
        return;
      }
      const saveNotesBtn = target.closest("[data-lib-save-notes]");
      if (saveNotesBtn) {
        void handleSaveNotes(saveNotesBtn.getAttribute("data-lib-save-notes"));
        return;
      }
      const launchBtn = target.closest("[data-lib-launch-item]");
      if (launchBtn) {
        const key = launchBtn.getAttribute("data-lib-launch-item");
        const it = (ls.detail?.item?.item_key === key ? ls.detail.item : null) || ls.itemMap.get(key);
        openLaunchModal(it);
        return;
      }
      const openBuildBtn = target.closest("[data-lib-open-build]");
      if (openBuildBtn) {
        const key = openBuildBtn.getAttribute("data-lib-open-build");
        const it = (ls.detail?.item?.item_key === key ? ls.detail.item : null) || ls.itemMap.get(key);
        if (it && typeof onOpenInBuild === "function") {
          onOpenInBuild({ kind: it.kind, id: it.entity_id, item: it });
        } else {
          notify("Build workspace callback is not connected.");
        }
        return;
      }
      const openBuildScnBtn = target.closest("[data-lib-open-build-scn]");
      if (openBuildScnBtn) {
        const sid = openBuildScnBtn.getAttribute("data-lib-open-build-scn");
        const it = ls.itemMap.get(`scenario:${sid}`) || null;
        if (typeof onOpenInBuild === "function") {
          onOpenInBuild({ kind: "scenario", id: sid, item: it });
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
      const askDelDs = target.closest("[data-lib-ask-del-ds]");
      if (askDelDs) {
        ls.confirmDeleteKey = askDelDs.getAttribute("data-lib-ask-del-ds");
        renderBodyOnly();
        return;
      }
      if (target.closest("[data-lib-cancel-del-ds]")) {
        ls.confirmDeleteKey = "";
        renderBodyOnly();
        return;
      }
      const confirmDelDs = target.closest("[data-lib-confirm-del-ds]");
      if (confirmDelDs) {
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
        applyPresetToConfig(presetBtn.getAttribute("data-lib-gen-preset"), ls.gen.sizeId);
        ls.modalError = "";
        renderModal();
        return;
      }
      const sizeBtn = target.closest("[data-lib-gen-size]");
      if (sizeBtn) {
        applyPresetToConfig(ls.gen.presetId, sizeBtn.getAttribute("data-lib-gen-size"));
        renderModal();
        return;
      }
      if (target.closest("[data-lib-gen-rand-seed]")) {
        ls.gen.config.seed = Math.floor(Math.random() * 900000) + 100;
        renderModal();
        return;
      }
      if (target.closest("[data-lib-gen-add-p]")) {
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
        void openItemDetail(`dataset:${bid}`);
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
        void openItemDetail(`dataset:${iid}`);
        return;
      }
    });

    el.addEventListener("keydown", (ev) => {
      const target = ev.target;
      if (!(target instanceof Element)) return;
      if ((ev.key === "Enter" || ev.key === " ") && target.matches(".lib-card[data-lib-open-item]")) {
        ev.preventDefault();
        void openItemDetail(target.getAttribute("data-lib-open-item"));
      }
    });

    el.addEventListener("submit", (ev) => {
      const form = ev.target;
      if (form instanceof Element && form.matches("[data-lib-new-col-form]")) {
        ev.preventDefault();
        void handleCreateCollection(ls.newCollectionName);
      }
    });

    el.addEventListener("input", (ev) => {
      const t = ev.target;
      if (!(t instanceof HTMLInputElement || t instanceof HTMLTextAreaElement || t instanceof HTMLSelectElement)) return;
      if (t.matches("[data-lib-search]")) {
        ls.searchText = t.value;
        renderBodyOnly();
        clearTimeout(ls.searchTimer);
        ls.searchTimer = setTimeout(() => {
          if (ls.tab === "collections") void refreshFilteredItemsFromServer();
        }, 280);
      } else if (t.matches("[data-lib-new-col-input]")) {
        ls.newCollectionName = t.value;
      } else if (t.matches("[data-lib-note-input]")) {
        ls.noteDraft = t.value;
      } else if (t.matches("[data-lib-tags-input]")) {
        ls.tagsDraft = t.value;
      } else if (t.hasAttribute("data-lib-gen-cfg")) {
        ls.gen.config[t.getAttribute("data-lib-gen-cfg")] = t.value;
      } else if (t.hasAttribute("data-lib-gen-num")) {
        const key = t.getAttribute("data-lib-gen-num");
        const parsed = Number(t.value);
        if (Number.isFinite(parsed)) ls.gen.config[key] = Math.trunc(parsed);
      } else if (t.hasAttribute("data-lib-gen-p")) {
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
      if (t.matches("[data-lib-kind-filter]")) {
        ls.kindFilter = t.value;
        schedulePersistUi();
        renderBodyOnly();
        void refreshFilteredItemsFromServer();
      } else if (t.matches("[data-lib-sort]")) {
        ls.sortBy = t.value;
        schedulePersistUi();
        renderBodyOnly();
        void refreshFilteredItemsFromServer();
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
        const appId = t.getAttribute("data-lib-gen-app");
        const set = new Set(ls.gen.config.applications || []);
        if (t.checked) set.add(appId);
        else set.delete(appId);
        ls.gen.config.applications = [...set];
      } else if (t.hasAttribute("data-lib-gen-r")) {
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

    // Track <details> open states cleanly so re-renders preserve expander state.
    el.addEventListener("toggle", (ev) => {
      const t = ev.target;
      if (!(t instanceof HTMLDetailsElement)) return;
      if (t.matches("[data-lib-gen-advanced]")) ls.gen.advancedOpen = t.open;
      if (t.matches("[data-lib-imp-folder-details]")) ls.imp.folderOpen = t.open;
    }, true);

    // Dropzone drag & drop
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

    // Sidebar resizing
    el.addEventListener("pointerdown", (ev) => {
      const resizer = ev.target instanceof Element ? ev.target.closest("[data-lib-resizer]") : null;
      if (!resizer) return;
      ev.preventDefault();
      const startX = ev.clientX;
      const startW = ls.sidebarWidth;
      resizer.classList.add("is-dragging");
      const sidebar = el.querySelector(".lib-sidebar");
      const onMove = (me) => {
        const next = Math.max(204, Math.min(420, startW + (me.clientX - startX)));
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
      if (opts.tab && TABS.some((t) => t.id === opts.tab)) ls.tab = opts.tab;
      if (opts.collectionId) ls.collectionId = String(opts.collectionId);
      if (opts.itemKey) ls.selectedItemKey = String(opts.itemKey);
    }

    if (!ls.initialized || bootstrapDirty) {
      await loadBootstrap({ applySavedUi: firstOpen && !opts?.collectionId });
    }

    if (opts?.collectionId && ls.colMap.has(opts.collectionId)) {
      ls.collectionId = opts.collectionId;
      ls.expandedCols.add(opts.collectionId);
    }
    if (opts?.itemKey) {
      await openItemDetail(opts.itemKey, { recordHistory: true });
    } else {
      pushHistory({ tab: ls.tab, collectionId: ls.collectionId, itemKey: "" });
      if (ls.tab === "operations") await refreshOperations();
      render();
    }
    if (opts?.openGenerate) {
      captureModalFocus();
      ls.modal = "generate";
      ls.modalError = "";
      ls.gen.result = null;
      applyPresetToConfig(ls.gen.presetId, ls.gen.sizeId);
      renderModal();
      focusActiveModal();
      void loadGeneratorDefaults();
    } else if (opts?.openImport) {
      captureModalFocus();
      ls.modal = "import";
      ls.modalError = "";
      ls.imp.result = null;
      ls.imp.progressText = "";
      renderModal();
      focusActiveModal();
    }
  }

  function close() {
    if (dragCleanup) dragCleanup();
    if (ls.modal) closeModal();
    ls.visible = false;
    ls.manageOpen = false;
    const el = resolveMount();
    if (el) el.hidden = true;
  }

  async function refresh() {
    await loadBootstrap({ applySavedUi: false });
    if (ls.selectedItemKey) {
      await openItemDetail(ls.selectedItemKey, { recordHistory: false });
    } else if (ls.tab === "operations") {
      await refreshOperations();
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
