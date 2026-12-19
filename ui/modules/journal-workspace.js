import {
  esc as defaultEsc,
  formatExecDuration,
  safeArtifactDownloadUrl,
  safeCaptureUrl,
} from "/modules/text.js";
import { appLogo as defaultAppLogo } from "/icons.js";
import {
  formatPractitionerTimestamp,
  getDisplayTimezone,
  renderTimezoneOptionsHtml,
  setDisplayTimezone,
} from "/modules/recording-clock.js";
import {
  WHERE_PRESETS,
  WHERE_FIELDS,
  parseWhereClient,
  syncSavedFilters,
  persistSavedFilter,
  removeSavedFilter,
  syncQueryHistory,
  pushRecentQueryLocal,
  loadRecentQueriesLocal,
} from "/modules/journal-where.js";
import { createEvidenceViewer } from "/modules/journal-evidence.js";

const PREFS_STORAGE_KEY = "puma.journal.workspace.prefs.v1";

const DIRECTIONS = {
  outbound: { arrow: "→", label: "Outbound", tone: "accent" },
  inbound: { arrow: "←", label: "Inbound", tone: "violet" },
  bidirectional: { arrow: "⇄", label: "Bidirectional", tone: "good" },
  local: { arrow: "●", label: "Local", tone: "slate" },
  system: { arrow: "⚙", label: "System", tone: "slate" },
};

const OUTCOME_BUTTONS = [
  { key: "confirmed", label: "Confirmed", short: "Conf", tone: "good" },
  { key: "partial", label: "Partial", short: "Part", tone: "warn" },
  { key: "failed", label: "Failed", short: "Fail", tone: "bad" },
  { key: "unable_to_confirm", label: "Unable", short: "Unab", tone: "muted" },
];

const OUTCOME_LABELS = {
  confirmed: "Confirmed",
  partial: "Partial",
  failed: "Failed",
  unable_to_confirm: "Unable",
  unreviewed: "Unreviewed",
  returned: "Returned",
  manual: "Manual",
  uncertain: "Uncertain",
  cancelled: "Cancelled",
  skipped: "Skipped",
  running: "Running",
  pending: "Pending",
};

const FILTER_OUTCOMES = [
  { value: "", label: "Outcome: All" },
  { value: "returned", label: "Returned" },
  { value: "confirmed", label: "Confirmed" },
  { value: "partial", label: "Partial" },
  { value: "failed", label: "Failed" },
  { value: "unable_to_confirm", label: "Unable" },
  { value: "unreviewed", label: "Unreviewed" },
];

const RECORD_SCOPES = [
  { value: "effective_only", label: "Effective only" },
  { value: "all_revisions", label: "All revisions" },
  { value: "all_including_tombstones", label: "Including tombstones" },
  { value: "superseded_only", label: "Superseded only" },
  { value: "corrections_only", label: "Corrections only" },
  { value: "originals_only", label: "Originals only" },
];

const DATASET_PURPOSES = [
  { value: "actions_exploratory", label: "Actions", desc: "Exploratory actions capture", tone: "accent" },
  { value: "ground_truth_validation", label: "Validation", desc: "Ground-truth validation set", tone: "good" },
  { value: "synthetic_demo", label: "Demo", desc: "Synthetic demonstration dataset", tone: "violet" },
  { value: "rehearsal", label: "Rehearsal", desc: "Dry-run rehearsal session", tone: "warn" },
];

const RELATION_TYPES = [
  "precedes",
  "caused_by",
  "reply_to",
  "reacts_to",
  "edits",
  "deletes",
  "unsends",
  "forwards",
  "corroborates",
  "deviates_from",
  "part_of",
];

const GRID_COLUMNS = [
  { id: "id", label: "ID" },
  { id: "timestamp", label: "Timestamp" },
  { id: "device", label: "Device" },
  { id: "app", label: "App" },
  { id: "activity", label: "Ground-Truth Activity / Step" },
  { id: "state", label: "State" },
  { id: "relations", label: "Relations" },
  { id: "evidence", label: "Evidence" },
  { id: "review", label: "Review Actions" },
  { id: "notes", label: "Notes" },
];

const EXPORT_SCOPES = [
  { id: "phone", title: "Entire phone history", desc: "All recorded actions, directions, and reviews for one phone." },
  { id: "run", title: "Individual scenario run", desc: "Every activity and amendment belonging to one scenario run." },
  { id: "selected", title: "Selected activities", desc: "Only the entries currently ticked in the grid." },
  { id: "date_range", title: "Defined date range", desc: "Activities occurring between two date/time boundaries." },
  { id: "session", title: "Named recording session", desc: "All automated and manual entries tied to one session." },
  { id: "all_phones", title: "All participating phones & data directions", desc: "Full cross-phone history plus Source → Target matrix." },
];

const EXPORT_FORMATS = [
  { id: "xlsx", label: "Excel workbook (.xlsx)", desc: "Multi-sheet report with directions, timings, and amendments", defaultChecked: true },
  { id: "csv", label: "CSV (.csv)", desc: "Flat spreadsheet table formatted in chosen timezone", defaultChecked: false },
  { id: "jsonl", label: "JSONL (.jsonl)", desc: "Machine-readable append-only lines with canonical UTC", defaultChecked: false },
  { id: "manifest", label: "Manifest (.json)", desc: "Scope metadata, summary counts, phones, and SHA-256 chain info", defaultChecked: false },
  { id: "html_dossier", label: "GTD Dossier (.html)", desc: "Standalone printable ground-truth review dossier with provenance", defaultChecked: false },
  { id: "jsonld", label: "CASE / UCO Provenance (.jsonld)", desc: "Graph-linked forensic provenance JSON-LD bundle", defaultChecked: false },
  { id: "package", label: "Full package (.zip)", desc: "Bundled workbook, CSV, JSONL, manifest, dossier, and provenance", defaultChecked: false },
];

const TRIAGE_ITEMS = [
  { key: "total", label: "Total", tone: "" },
  { key: "confirmed", label: "Confirmed", tone: "good" },
  { key: "partial", label: "Partial", tone: "warn" },
  { key: "failed", label: "Failed", tone: "bad" },
  { key: "unable", label: "Unable", tone: "slate" },
  { key: "unreviewed", label: "Unreviewed", tone: "accent" },
  { key: "manual", label: "Manual", tone: "violet" },
  { key: "amendments", label: "Amendments", tone: "violet" },
  { key: "retracted", label: "Retracted", tone: "bad" },
];

const FALLBACK_COLORS = [
  "#2563eb", "#0f766e", "#7c3aed", "#c2410c", "#0369a1", "#be123c", "#4338ca", "#15803d",
];

const SNIPPET_EXTS = new Set([".log", ".txt", ".xml", ".json", ".jsonl", ".csv"]);

function isEditableTarget(target) {
  if (!target || typeof target !== "object") return false;
  const tag = String(target.tagName || "").toUpperCase();
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
  if (target.isContentEditable) return true;
  if (typeof target.closest === "function" && target.closest('[contenteditable="true"]')) return true;
  return false;
}

function hashColor(str) {
  const s = String(str || "");
  let h = 0;
  for (let i = 0; i < s.length; i += 1) h = ((h << 5) - h + s.charCodeAt(i)) | 0;
  return FALLBACK_COLORS[Math.abs(h) % FALLBACK_COLORS.length];
}

function displayId(entry) {
  const n = Number(entry?.seq);
  if (Number.isFinite(n) && n > 0) return `JRN-${String(Math.trunc(n)).padStart(4, "0")}`;
  const raw = String(entry?.id || "").replace(/^je-/, "");
  return `JRN-${raw.slice(0, 6).toUpperCase() || "0000"}`;
}

function rootIdOf(entry) {
  return String(entry?.root_entry_id || entry?.amends_entry_id || entry?.id || "");
}

function effOutcome(entry) {
  return String(entry?.effective_practitioner_outcome || entry?.practitioner_outcome || "unreviewed").toLowerCase();
}

function effActivity(entry) {
  return String(
    entry?.effective_action_label
    || entry?.effective_intended_activity
    || entry?.action_label
    || entry?.intended_activity
    || entry?.action_id
    || "Activity",
  );
}

function effIntended(entry) {
  return String(entry?.effective_intended_activity || entry?.intended_activity || entry?.action_label || "");
}

function effNote(entry) {
  return String(entry?.effective_note ?? entry?.practitioner_note ?? "");
}

function effParams(entry) {
  const p = entry?.effective_parameters ?? entry?.parameters;
  return p && typeof p === "object" && !Array.isArray(p) ? p : {};
}

function effRetracted(entry) {
  return Boolean(entry?.effective_retracted ?? entry?.retracted);
}

function effRetractionReason(entry) {
  return String(entry?.effective_retraction_reason || entry?.retraction_reason || "");
}

function effSessionId(entry) {
  return String(entry?.effective_session_id ?? entry?.session_id ?? "");
}

function effSessionName(entry) {
  return String(entry?.effective_session_name || entry?.session_name || "");
}

function effOrigin(entry) {
  const params = effParams(entry);
  if (String(params?.observation_subtype || "").toLowerCase() === "environmental") return "environmental";
  return String(entry?.effective_origin_class || entry?.origin_class || (
    entry?.entry_kind === "manual_activity" ? "manual_observation"
      : entry?.entry_kind === "lifecycle_event" ? "system_audit"
        : "automated_synthesis"
  ));
}

function effTruthDomain(entry) {
  return String(entry?.effective_truth_domain || entry?.truth_domain || "execution_reported");
}

function effExpectedArtifact(entry) {
  return String(entry?.effective_expected_artifact ?? entry?.expected_artifact ?? "");
}

function effMediaDescriptor(entry) {
  return String(entry?.effective_media_descriptor ?? entry?.media_descriptor ?? "");
}

function latestRevisionOf(entry) {
  return Math.max(1, Number(entry?.latest_revision_n || entry?.revision_n || 1));
}

function originChipInfo(entry) {
  const orig = effOrigin(entry);
  if (orig === "environmental") return { label: "Env", tone: "warn", title: "Environmental observation" };
  if (orig === "manual_observation") return { label: "Manual", tone: "violet", title: "Manual practitioner observation" };
  if (orig === "system_audit") return { label: "System", tone: "slate", title: "System audit / lifecycle event" };
  if (orig === "imported_artifact") return { label: "Import", tone: "accent", title: "Imported artifact record" };
  return { label: "Auto", tone: "accent", title: "Automated execution synthesis" };
}

function statePillInfo(entry) {
  if (effRetracted(entry)) return { label: "Retracted", tone: "bad" };
  const ro = String(entry?.run_outcome || "").toLowerCase();
  const po = effOutcome(entry);
  if (ro === "failed" || po === "failed") return { label: "Failed", tone: "bad" };
  if (ro === "partial" || po === "partial") return { label: "Partial", tone: "warn" };
  if (ro === "uncertain" || po === "unable_to_confirm") return { label: ro === "uncertain" ? "Uncertain" : "Unable", tone: "warn" };
  if (ro === "skipped" || ro === "cancelled") return { label: OUTCOME_LABELS[ro] || ro, tone: "slate" };
  if (entry?.entry_kind === "manual_activity" && (!ro || ro === "manual")) {
    return po === "confirmed" ? { label: "Confirmed", tone: "good" } : { label: "Manual", tone: "violet" };
  }
  if (po === "confirmed") return { label: "Confirmed", tone: "good" };
  if (ro === "returned") return { label: "Returned", tone: "good" };
  if (ro === "running") return { label: "Running", tone: "accent" };
  return { label: OUTCOME_LABELS[ro] || ro || "Recorded", tone: "slate" };
}

function purposeMeta(purpose) {
  return DATASET_PURPOSES.find((p) => p.value === purpose) || DATASET_PURPOSES[0];
}

function datetimeLocalToIso(raw) {
  const s = String(raw || "").trim();
  if (!s) return "";
  const d = new Date(s);
  if (Number.isNaN(d.getTime())) return "";
  return d.toISOString();
}

function toLocalDatetimeInput(date = new Date()) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function parseContentDispositionFilename(header, fallback) {
  const h = String(header || "");
  const mStar = /filename\*\s*=\s*UTF-8''([^;\r\n]+)/i.exec(h);
  if (mStar) {
    try { return decodeURIComponent(mStar[1].trim().replace(/^"|"$/g, "")); } catch { /* ignore */ }
  }
  const m = /filename\s*=\s*"([^"]+)"|filename\s*=\s*([^;\r\n]+)/i.exec(h);
  const raw = (m?.[1] || m?.[2] || "").trim();
  return raw || fallback;
}

function fileExt(rawPath) {
  const s = String(rawPath || "").trim().toLowerCase();
  const idx = s.lastIndexOf(".");
  return idx >= 0 ? s.slice(idx) : "";
}

function fileBasename(rawPath) {
  const parts = String(rawPath || "").split(/[\\/]/);
  return parts[parts.length - 1] || String(rawPath || "");
}

function presetClause(preset) {
  return String(preset?.expr ?? preset?.where_clause ?? preset?.where ?? preset?.clause ?? "").trim();
}

function presetLabel(preset) {
  return String(preset?.label ?? preset?.name ?? preset?.id ?? "Preset");
}

function presetId(preset) {
  return String(preset?.id ?? presetClause(preset));
}

function normalizePrefTheme(val) {
  const s = String(val || "auto").toLowerCase();
  return s === "light" || s === "dark" || s === "auto" ? s : "auto";
}

function normalizePrefDensity(val) {
  const s = String(val || "compact").toLowerCase();
  return s === "comfortable" ? "comfortable" : "compact";
}

function loadLocalPrefs() {
  try {
    const raw = globalThis.localStorage?.getItem(PREFS_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === "object" ? parsed : null;
  } catch {
    return null;
  }
}

function saveLocalPrefs(prefs) {
  try {
    globalThis.localStorage?.setItem(PREFS_STORAGE_KEY, JSON.stringify(prefs));
  } catch { /* ignore */ }
}

function resolveOsDark() {
  const rootTheme = document?.documentElement?.dataset?.theme;
  if (rootTheme === "dark") return true;
  if (rootTheme === "light") return false;
  try {
    return Boolean(globalThis.matchMedia?.("(prefers-color-scheme: dark)")?.matches);
  } catch {
    return false;
  }
}

function nullHtml(label = "<null>") {
  return `<span class="ov-null">${label}</span>`;
}

export function createJournalWorkspace({
  $, $$, state, api, esc: passedEsc, appLogo: passedAppLogo, deviceColor,
  applyLoadedScenario, confirmUnsavedScenarioChanges,
  openExecutionInspector, playSound, toast, onSwitchMode,
} = {}) {
  const esc = passedEsc || defaultEsc;
  const appLogo = passedAppLogo || defaultAppLogo;
  const notify = typeof toast === "function" ? toast : () => {};
  const sfx = typeof playSound === "function" ? playSound : () => {};
  const queryOne = $ || ((sel, root = document) => root.querySelector(sel));
  const queryAll = $$ || ((sel, root = document) => Array.from(root.querySelectorAll(sel)));

  const localPrefs = loadLocalPrefs() || {};
  const hiddenColsInitial = Array.isArray(localPrefs.hidden_columns) ? localPrefs.hidden_columns : [];

  const jState = {
    viewMode: "ledger", // "ledger" | "runs" | "apps"
    exportOpen: false,
    whereOpen: false,
    settingsOpen: false,
    cmdOpen: false,
    cmdQuery: "",
    cmdActiveIdx: 0,
    treeOpen: true,
    inspectorOpen: typeof localPrefs.inspector_open === "boolean" ? localPrefs.inspector_open : true,
    inspectorTab: String(localPrefs.inspector_tab || "record"), // "record" | "evidence" | "values" | "lineage"
    prefs: {
      theme: normalizePrefTheme(localPrefs.theme),
      density: normalizePrefDensity(localPrefs.density),
      hover_preview: localPrefs.hover_preview !== false,
      show_system_audit: Boolean(localPrefs.show_system_audit),
      show_retracted: localPrefs.show_retracted !== false,
      hidden_columns: new Set(hiddenColsInitial),
      sort_mode: localPrefs.sort_mode === "causal" ? "causal" : "physical",
      record_scope: RECORD_SCOPES.some((s) => s.value === localPrefs.record_scope) ? localPrefs.record_scope : "effective_only",
    },
    filters: {
      device_id: "",
      app_id: "",
      session_id: "",
      scenario_run_id: "",
      outcome: "",
      search: "",
      triage: "", // "" | "confirmed" | "partial" | "failed" | "unable" | "unreviewed" | "manual" | "amendments" | "retracted"
      clockSkewOnly: false,
    },
    whereText: "",
    whereApplied: "",
    whereError: null, // { message, position, hint }
    queryMeta: null, // { query_ms, preview, filtered_total, total_rows }
    savedFilters: [],
    recentQueries: [],
    rawEntries: [],
    entries: [],
    summary: { total: 0, returned: 0, partial: 0, failed: 0, confirmed: 0, unable: 0, unreviewed: 0, manual: 0, amendments: 0, retracted: 0 },
    clockDiscrepancies: [],
    knownDevices: [],
    knownSessions: [],
    runs: [],
    runsLoaded: false,
    sessions: [],
    sessionsLoaded: false,
    activeSession: null,
    selectedIds: new Set(),
    focusedEntryId: "",
    selectedRunId: "",
    collapsedGroups: new Set(),
    loadingJournal: false,
    journalError: "",
    modal: null, // { type, ... }
    verifyCache: new Map(), // path -> verify result
    snippetCache: new Map(), // path -> snippet result
    snippetLoading: new Set(),
    exportConfig: {
      scope: "all_phones",
      formats: new Set(["xlsx"]),
      tz_name: getDisplayTimezone(),
      tz_filter: "",
      save_default: true,
      device_id: "",
      scenario_run_id: "",
      session_id: "",
      from: "",
      to: "",
      matchingCount: null,
      counting: false,
      exporting: false,
      error: "",
    },
  };

  let shellBuilt = false;
  let searchTimer = null;
  let prefsTimer = null;
  let journalReqSeq = 0;
  let exportCountReqSeq = 0;
  let evidenceViewer = null;
  let keyListenerBound = false;

  const overlayNodes = {
    settings: null,
    cmd: null,
    modal: null,
  };

  function getMount() {
    return queryOne("#journal-workspace");
  }

  function isVisible() {
    const m = getMount();
    return Boolean(m && !m.hidden);
  }

  function resolveEffectiveTheme() {
    if (jState.prefs.theme === "dark") return "dark";
    if (jState.prefs.theme === "light") return "light";
    return resolveOsDark() ? "dark" : "light";
  }

  function syncThemeAndDensity() {
    const effTheme = resolveEffectiveTheme();
    const mount = getMount();
    if (mount) {
      mount.dataset.journalTheme = effTheme;
      mount.dataset.journalDensity = jState.prefs.density;
    }
    for (const node of [overlayNodes.settings, overlayNodes.cmd, overlayNodes.modal]) {
      if (node) node.dataset.journalTheme = effTheme;
    }
    if (typeof document !== "undefined") {
      for (const el of document.querySelectorAll(".ov-peek-popover, .ov-lightbox-backdrop")) {
        el.dataset.journalTheme = effTheme;
      }
    }
  }

  function announce(msg) {
    const mount = getMount();
    const live = mount ? queryOne("#ov-live-announcer", mount) : null;
    if (live) live.textContent = String(msg || "");
  }

  function devColorFor(deviceId) {
    if (typeof deviceColor === "function" && deviceId) {
      const c = deviceColor(deviceId);
      if (c) return c;
    }
    return hashColor(deviceId);
  }

  function safeAppIcon(appId, appName) {
    try {
      const svg = appLogo(appId || appName || "");
      return typeof svg === "string" ? svg : "";
    } catch {
      return "";
    }
  }

  async function rawJournalFetch(path, opts = {}) {
    const headers = {
      ...(opts.headers || {}),
      "X-PUMA-Token": state?.config?.token || "",
    };
    if (opts.body !== undefined && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    const resp = await fetch(path, { ...opts, headers });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      const err = new Error(data.error || `Request failed (${resp.status})`);
      err.status = resp.status;
      err.position = data.position;
      err.hint = data.hint;
      err.current = data.current || null;
      throw err;
    }
    return data;
  }

  function currentPrefsPayload() {
    return {
      record_scope: jState.prefs.record_scope,
      where_clause: jState.whereApplied,
      hidden_columns: Array.from(jState.prefs.hidden_columns),
      density: jState.prefs.density,
      theme: jState.prefs.theme,
      hover_preview: Boolean(jState.prefs.hover_preview),
      show_system_audit: Boolean(jState.prefs.show_system_audit),
      sort_mode: jState.prefs.sort_mode,
      inspector_open: Boolean(jState.inspectorOpen),
      inspector_tab: jState.inspectorTab,
    };
  }

  function schedulePersistPrefs() {
    saveLocalPrefs({
      ...currentPrefsPayload(),
      show_retracted: Boolean(jState.prefs.show_retracted),
    });
    clearTimeout(prefsTimer);
    prefsTimer = setTimeout(async () => {
      try {
        await api("journal/workspace", currentPrefsPayload());
      } catch {
        // Local fallback already saved cleanly
      }
    }, 280);
  }

  async function loadWorkspacePrefs() {
    try {
      const remote = await api("journal/workspace");
      if (!remote || typeof remote !== "object") return;
      if (RECORD_SCOPES.some((s) => s.value === remote.record_scope)) jState.prefs.record_scope = remote.record_scope;
      if (Array.isArray(remote.hidden_columns)) jState.prefs.hidden_columns = new Set(remote.hidden_columns);
      jState.prefs.density = normalizePrefDensity(remote.density);
      jState.prefs.theme = normalizePrefTheme(remote.theme);
      if (typeof remote.hover_preview === "boolean") jState.prefs.hover_preview = remote.hover_preview;
      if (typeof remote.show_system_audit === "boolean") jState.prefs.show_system_audit = remote.show_system_audit;
      if (remote.sort_mode === "causal" || remote.sort_mode === "physical") jState.prefs.sort_mode = remote.sort_mode;
      if (typeof remote.inspector_open === "boolean") jState.inspectorOpen = remote.inspector_open;
      if (["record", "evidence", "values", "lineage"].includes(remote.inspector_tab)) {
        jState.inspectorTab = remote.inspector_tab;
      }
      if (typeof remote.where_clause === "string" && remote.where_clause.trim() && !jState.whereApplied) {
        jState.whereText = remote.where_clause;
        jState.whereApplied = remote.where_clause;
      }
      syncThemeAndDensity();
    } catch {
      // Fallback silently to local prefs
    }
  }

  async function loadFilterMetadata() {
    try {
      const saved = await syncSavedFilters(api);
      jState.savedFilters = Array.isArray(saved) ? saved : (Array.isArray(saved?.saved_filters) ? saved.saved_filters : []);
    } catch {
      try {
        const res = await api("journal/saved-filters");
        jState.savedFilters = Array.isArray(res?.saved_filters) ? res.saved_filters : [];
      } catch {
        jState.savedFilters = [];
      }
    }
    const localRecent = (() => {
      try {
        const r = loadRecentQueriesLocal();
        return Array.isArray(r) ? r : [];
      } catch {
        return [];
      }
    })();
    try {
      const hist = await syncQueryHistory(api);
      const list = Array.isArray(hist) ? hist : (Array.isArray(hist?.history) ? hist.history : []);
      const serverClauses = list.map((h) => (typeof h === "string" ? h : String(h?.where_clause || ""))).filter(Boolean);
      jState.recentQueries = Array.from(new Set([...serverClauses, ...localRecent])).slice(0, 12);
    } catch {
      jState.recentQueries = localRecent.slice(0, 12);
    }
    renderWhereDrawer();
  }

  function resolveActiveSession() {
    const liveFromList = jState.sessions.find((s) => s.status === "recording")
      || jState.knownSessions.find((s) => s.status === "recording");
    if (liveFromList) {
      jState.activeSession = liveFromList;
      return liveFromList;
    }
    if (state?.recording?.status === "recording") {
      jState.activeSession = state.recording;
      return state.recording;
    }
    jState.activeSession = null;
    return null;
  }

  function mergeDeviceOptions() {
    const map = new Map();
    for (const d of jState.knownDevices) {
      if (!d?.id) continue;
      map.set(d.id, { id: d.id, label: d.display_label || d.label || d.id });
    }
    for (const d of (state?.devices || [])) {
      if (!d?.id || map.has(d.id)) continue;
      map.set(d.id, { id: d.id, label: d.alias || d.model || d.id });
    }
    for (const e of jState.rawEntries) {
      if (!e?.device_id || map.has(e.device_id)) continue;
      map.set(e.device_id, { id: e.device_id, label: e.device_display_label || e.device_label || e.device_id });
    }
    return Array.from(map.values()).sort((a, b) => a.label.localeCompare(b.label));
  }

  function mergeSessionOptions() {
    const map = new Map();
    for (const s of [...jState.sessions, ...jState.knownSessions]) {
      if (!s?.id) continue;
      const existing = map.get(s.id) || {};
      map.set(s.id, {
        ...existing,
        ...s,
        dataset_purpose: s.dataset_purpose || existing.dataset_purpose || "actions_exploratory",
        entry_count: Number(s.entry_count ?? existing.entry_count ?? 0),
        run_ids: Array.isArray(s.run_ids) ? s.run_ids : (existing.run_ids || []),
      });
    }
    return Array.from(map.values()).sort((a, b) => String(b.started_at || "").localeCompare(String(a.started_at || "")));
  }

  function mergeAppOptions() {
    const map = new Map();
    for (const e of jState.rawEntries) {
      const id = String(e?.app_id || "").trim();
      const name = String(e?.app_name || id).trim();
      const key = id || name.toLowerCase();
      if (!key) continue;
      if (!map.has(key)) map.set(key, { id: id || name, name: name || id });
    }
    return Array.from(map.values()).sort((a, b) => a.name.localeCompare(b.name));
  }

  function visibleColumns() {
    return GRID_COLUMNS.filter((c) => !jState.prefs.hidden_columns.has(c.id));
  }

  function entryMatchesClientFilters(entry) {
    const f = jState.filters;
    if (!jState.prefs.show_system_audit && (effOrigin(entry) === "system_audit" || entry.entry_kind === "lifecycle_event")) {
      return false;
    }
    if (!jState.prefs.show_retracted && jState.prefs.record_scope !== "all_including_tombstones" && effRetracted(entry)) {
      return false;
    }
    if (f.clockSkewOnly && !entry.clock_discrepancy?.detected && !entry.clock_discrepancy) {
      return false;
    }
    if (f.device_id && entry.device_id !== f.device_id && entry.counterparty_device_id !== f.device_id) {
      return false;
    }
    if (f.app_id) {
      const target = f.app_id.toLowerCase();
      const appMatch = String(entry.app_id || "").toLowerCase() === target
        || String(entry.app_name || "").toLowerCase() === target;
      if (!appMatch) return false;
    }
    if (f.session_id && effSessionId(entry) !== f.session_id && entry.session_id !== f.session_id) {
      return false;
    }
    if (f.scenario_run_id && entry.scenario_run_id !== f.scenario_run_id) {
      return false;
    }
    if (f.outcome) {
      const po = effOutcome(entry);
      const ro = String(entry.run_outcome || "").toLowerCase();
      if (f.outcome !== po && f.outcome !== ro) return false;
    }
    if (f.triage) {
      const po = effOutcome(entry);
      const ro = String(entry.run_outcome || "").toLowerCase();
      if (f.triage === "confirmed" && po !== "confirmed") return false;
      if (f.triage === "partial" && po !== "partial" && ro !== "partial") return false;
      if (f.triage === "failed" && po !== "failed" && ro !== "failed") return false;
      if (f.triage === "unable" && po !== "unable_to_confirm") return false;
      if (f.triage === "unreviewed" && po !== "unreviewed") return false;
      if (f.triage === "manual" && entry.entry_kind !== "manual_activity") return false;
      if (f.triage === "amendments" && Number(entry.amendment_count || 0) <= 0 && entry.entry_kind !== "amendment") return false;
      if (f.triage === "retracted" && !effRetracted(entry)) return false;
    }
    if (f.search.trim()) {
      const q = f.search.trim().toLowerCase();
      const hay = [
        displayId(entry),
        entry.device_label,
        entry.device_display_label,
        entry.scenario_name,
        entry.app_name,
        entry.app_id,
        effActivity(entry),
        effIntended(entry),
        effNote(entry),
        effSessionName(entry),
        effExpectedArtifact(entry),
        effMediaDescriptor(entry),
        JSON.stringify(effParams(entry)),
      ].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  }

  function applyClientFilters() {
    jState.entries = jState.rawEntries.filter(entryMatchesClientFilters);
    if (jState.focusedEntryId && !jState.entries.some((e) => e.id === jState.focusedEntryId)) {
      jState.focusedEntryId = jState.entries[0]?.id || "";
    } else if (!jState.focusedEntryId && jState.entries.length) {
      jState.focusedEntryId = jState.entries[0].id;
    }
  }

  function computeSummaryFromRaw() {
    const base = jState.rawEntries;
    jState.summary = {
      total: base.length,
      returned: base.filter((e) => e.run_outcome === "returned").length,
      partial: base.filter((e) => e.run_outcome === "partial" || effOutcome(e) === "partial").length,
      failed: base.filter((e) => e.run_outcome === "failed" || effOutcome(e) === "failed").length,
      confirmed: base.filter((e) => effOutcome(e) === "confirmed").length,
      unable: base.filter((e) => effOutcome(e) === "unable_to_confirm").length,
      unreviewed: base.filter((e) => effOutcome(e) === "unreviewed").length,
      manual: base.filter((e) => e.entry_kind === "manual_activity").length,
      amendments: base.reduce((acc, e) => acc + Number(e.amendment_count || (e.entry_kind === "amendment" ? 1 : 0)), 0),
      retracted: base.filter((e) => effRetracted(e)).length,
    };
  }

  function findEntryById(entryId) {
    if (!entryId) return null;
    return jState.rawEntries.find((e) => e.id === entryId || rootIdOf(e) === entryId) || null;
  }

  async function loadJournal() {
    const mySeq = ++journalReqSeq;
    jState.loadingJournal = true;
    jState.journalError = "";
    renderGrid();
    try {
      let data;
      const whereExpr = jState.whereApplied.trim();
      if (whereExpr && whereExpr !== "__clock_skew__") {
        data = await rawJournalFetch("/api/journal/query", {
          method: "POST",
          body: JSON.stringify({
            where_clause: whereExpr,
            record_scope: jState.prefs.record_scope,
            sort_mode: jState.prefs.sort_mode,
            limit: 500,
            record_history: true,
          }),
        });
        if (mySeq !== journalReqSeq) return;
        jState.whereError = null;
        jState.queryMeta = {
          query_ms: data?.query_ms,
          preview: data?.preview,
          filtered_total: data?.filtered_total,
          total_rows: data?.total_rows,
        };
        jState.rawEntries = Array.isArray(data?.entries) ? data.entries : (Array.isArray(data?.rows) ? data.rows : []);
        computeSummaryFromRaw();
      } else {
        const qs = new URLSearchParams();
        qs.set("limit", "500");
        qs.set("record_scope", jState.prefs.record_scope);
        qs.set("sort_mode", jState.prefs.sort_mode);
        qs.set("include_system_audit", jState.prefs.show_system_audit ? "1" : "0");
        qs.set("include_retracted", (jState.prefs.show_retracted || jState.prefs.record_scope === "all_including_tombstones") ? "1" : "0");
        data = await api(`journal?${qs.toString()}`);
        if (mySeq !== journalReqSeq) return;
        jState.queryMeta = null;
        jState.whereError = null;
        jState.rawEntries = Array.isArray(data?.entries) ? data.entries : [];
        if (data?.summary && typeof data.summary === "object") {
          jState.summary = {
            total: Number(data.summary.total ?? jState.rawEntries.length),
            returned: Number(data.summary.returned ?? 0),
            partial: Number(data.summary.partial ?? 0),
            failed: Number(data.summary.failed ?? 0),
            confirmed: Number(data.summary.confirmed ?? 0),
            unable: Number(data.summary.unable ?? 0),
            unreviewed: Number(data.summary.unreviewed ?? 0),
            manual: Number(data.summary.manual ?? 0),
            amendments: Number(data.summary.amendments ?? 0),
            retracted: Number(data.summary.retracted ?? 0),
          };
        } else {
          computeSummaryFromRaw();
        }
      }
      jState.knownDevices = Array.isArray(data?.known_devices) ? data.known_devices : [];
      jState.knownSessions = Array.isArray(data?.known_sessions) ? data.known_sessions : [];
      jState.clockDiscrepancies = Array.isArray(data?.clock_discrepancies) ? data.clock_discrepancies : [];
      applyClientFilters();
      announce(`${jState.entries.length} of ${jState.summary.total} journal entries shown.`);
    } catch (err) {
      if (mySeq !== journalReqSeq) return;
      if (jState.whereApplied.trim() && err?.status === 400) {
        jState.whereError = {
          message: err.message || "Invalid WHERE expression.",
          position: err.position,
          hint: err.hint || "",
        };
        jState.whereOpen = true;
      } else {
        jState.journalError = err?.message || "Could not load journal entries.";
      }
    } finally {
      if (mySeq === journalReqSeq) {
        jState.loadingJournal = false;
        renderAll();
      }
    }
  }

  async function loadRuns() {
    try {
      const data = await api("scenario-runs?limit=200");
      jState.runs = Array.isArray(data) ? data : (Array.isArray(data?.items) ? data.items : (data?.runs || []));
      jState.runsLoaded = true;
    } catch (err) {
      notify(err?.message || "Could not load scenario runs.", true);
    } finally {
      renderTree();
      if (jState.exportOpen) renderExportHub();
    }
  }

  async function loadSessions() {
    try {
      const data = await api("recording-sessions");
      jState.sessions = Array.isArray(data) ? data : (Array.isArray(data?.sessions) ? data.sessions : []);
      jState.sessionsLoaded = true;
      resolveActiveSession();
    } catch (err) {
      notify(err?.message || "Could not load recording sessions.", true);
    } finally {
      renderCtxBar();
      renderTree();
      renderToolbar();
      if (jState.exportOpen) renderExportHub();
    }
  }

  async function refresh() {
    ensureShell();
    syncThemeAndDensity();
    await Promise.all([loadJournal(), loadRuns(), loadSessions()]);
    if (jState.exportOpen) await refreshExportCount();
  }

  function applyWhereExpression(expr) {
    const raw = String(expr || "").trim();
    jState.whereText = raw;
    if (raw === "__clock_skew__") {
      jState.whereApplied = "__clock_skew__";
      jState.whereError = null;
      jState.filters.clockSkewOnly = true;
      applyClientFilters();
      renderAll();
      announce(`Filtered to ${jState.entries.length} clock-discrepancy entries.`);
      return;
    }
    jState.filters.clockSkewOnly = false;
    if (raw) {
      try {
        const parsed = parseWhereClient(raw);
        if (parsed && parsed.ok === false) {
          jState.whereError = {
            message: parsed.error || parsed.message || "Invalid WHERE syntax.",
            position: parsed.position,
            hint: parsed.hint || "",
          };
          renderWhereDrawer();
          return;
        }
      } catch {
        // Defer validation to server if client parser throws unexpectedly
      }
      try {
        pushRecentQueryLocal(raw);
      } catch { /* ignore */ }
      jState.recentQueries = Array.from(new Set([raw, ...jState.recentQueries])).slice(0, 12);
    }
    if (/\bretracted\s*=\s*(?:true|1)\b/i.test(raw) && jState.prefs.record_scope === "effective_only") {
      jState.prefs.record_scope = "all_including_tombstones";
      announce("Switched scope to include retracted entries.");
    }
    jState.whereApplied = raw;
    jState.whereError = null;
    schedulePersistPrefs();
    void loadJournal();
  }

  async function handleQuickOutcome(entryId, outcomeKey, noteOverride = null) {
    const entry = findEntryById(entryId);
    if (!entry) return;
    if (effRetracted(entry)) {
      notify("Cannot review a retracted entry.", true);
      return;
    }
    try {
      const payload = {
        practitioner_outcome: outcomeKey,
        note: noteOverride !== null ? noteOverride : effNote(entry),
        expected_revision: latestRevisionOf(entry),
      };
      await api(`journal/entries/${encodeURIComponent(rootIdOf(entry))}/outcome`, payload);
      sfx("ui", "note_logged");
      notify(`Marked ${displayId(entry)} as ${OUTCOME_LABELS[outcomeKey] || outcomeKey}.`);
      announce(`${displayId(entry)} marked ${OUTCOME_LABELS[outcomeKey] || outcomeKey}.`);
      await loadJournal();
    } catch (err) {
      if (err?.status === 409) {
        notify("Entry was updated elsewhere (revision conflict). Reloaded latest.", true);
        await loadJournal();
      } else {
        notify(err?.message || "Could not record outcome.", true);
      }
    }
  }

  async function startRecordingSession(name, purpose = "actions_exploratory") {
    const trimmed = String(name || "").trim();
    if (!trimmed) throw new Error("Enter a recording session name.");
    const created = await api("recording-sessions", { name: trimmed });
    if (created?.id && purpose) {
      try {
        await api(`journal/sessions/${encodeURIComponent(created.id)}/gtd`, { dataset_purpose: purpose });
      } catch { /* non-fatal if metadata endpoint unavailable */ }
    }
    jState.activeSession = created;
    if (state) {
      state.recording = created || null;
      state.recActiveId = created?.id || "";
    }
    sfx("ui", "note_logged");
    notify(`Started session "${created?.name || trimmed}".`);
    await loadSessions();
  }

  async function stopRecordingSession(sessionId, sessionName) {
    if (!sessionId) return;
    try {
      const stopped = await api(`recording-sessions/${encodeURIComponent(sessionId)}/stop`, {});
      jState.activeSession = null;
      if (state) {
        if (stopped && typeof stopped === "object") state.recording = stopped;
        else if (state.recording) state.recording = { ...state.recording, status: "stopped" };
        if (state.recActiveId === sessionId) state.recActiveId = "";
      }
      sfx("ui", "click");
      notify(`Stopped session "${sessionName || sessionId}".`);
      await Promise.all([loadSessions(), loadJournal()]);
    } catch (err) {
      notify(err?.message || "Could not stop recording session.", true);
    }
  }

  function duplicateRunToBuild(srunId) {
    if (!srunId) return;
    const runAction = async () => {
      try {
        const dup = await api(`scenario-runs/${encodeURIComponent(srunId)}/duplicate-scenario`, {});
        if (state) state.savedScenarios = await api("scenarios").catch(() => state.savedScenarios);
        if (typeof applyLoadedScenario === "function") applyLoadedScenario(dup);
        if (typeof onSwitchMode === "function") onSwitchMode("build");
        notify(`Duplicated "${dup?.name || "scenario"}" to Build.`);
      } catch (err) {
        notify(err?.message || "Could not duplicate scenario run.", true);
      }
    };
    if (typeof confirmUnsavedScenarioChanges === "function") {
      confirmUnsavedScenarioChanges(() => void runAction());
    } else {
      void runAction();
    }
  }

  async function verifyEvidence(path, expectedSha = "") {
    if (!path) return;
    try {
      const res = await api("journal/evidence/verify", { path, expected_sha256: expectedSha });
      jState.verifyCache.set(path, res);
      renderInspector();
      if (res?.hash_match === true) notify("SHA-256 verified: matches recorded digest.");
      else if (res?.hash_match === false) notify("SHA-256 mismatch detected!", true);
      else if (res?.present_on_disk) notify("SHA-256 computed.");
      else notify("Evidence file not present on disk.", true);
    } catch (err) {
      jState.verifyCache.set(path, { ok: false, error: err?.message || "Verification failed." });
      renderInspector();
    }
  }

  async function loadSnippet(path) {
    if (!path || jState.snippetLoading.has(path)) return;
    jState.snippetLoading.add(path);
    renderInspector();
    try {
      const res = await api(`journal/evidence-snippet?path=${encodeURIComponent(path)}&max_bytes=16384&max_lines=80`);
      jState.snippetCache.set(path, res);
    } catch (err) {
      jState.snippetCache.set(path, { ok: false, error: err?.message || "Preview unavailable." });
    } finally {
      jState.snippetLoading.delete(path);
      renderInspector();
    }
  }

  function buildExportPayload() {
    const ec = jState.exportConfig;
    const payload = {
      scope: ec.scope,
      formats: Array.from(ec.formats),
      tz_name: ec.tz_name || getDisplayTimezone(),
    };
    if (ec.scope === "phone") payload.device_id = ec.device_id;
    if (ec.scope === "run") payload.scenario_run_id = ec.scenario_run_id;
    if (ec.scope === "session") payload.session_id = ec.session_id;
    if (ec.scope === "selected") payload.entry_ids = Array.from(jState.selectedIds);
    if (ec.scope === "date_range") {
      payload.from_iso = datetimeLocalToIso(ec.from);
      payload.to_iso = datetimeLocalToIso(ec.to);
    }
    return payload;
  }

  async function refreshExportCount() {
    const ec = jState.exportConfig;
    const mySeq = ++exportCountReqSeq;
    if (ec.scope === "selected") {
      ec.matchingCount = jState.selectedIds.size;
      ec.counting = false;
      updateExportBadge();
      return;
    }
    if ((ec.scope === "phone" && !ec.device_id)
      || (ec.scope === "run" && !ec.scenario_run_id)
      || (ec.scope === "session" && !ec.session_id)) {
      ec.matchingCount = 0;
      ec.counting = false;
      updateExportBadge();
      return;
    }
    ec.counting = true;
    updateExportBadge();
    try {
      const qs = new URLSearchParams();
      if (ec.scope === "phone" && ec.device_id) qs.set("device_id", ec.device_id);
      if (ec.scope === "run" && ec.scenario_run_id) qs.set("scenario_run_id", ec.scenario_run_id);
      if (ec.scope === "session" && ec.session_id) qs.set("session_id", ec.session_id);
      if (ec.scope === "date_range") {
        const fi = datetimeLocalToIso(ec.from);
        const ti = datetimeLocalToIso(ec.to);
        if (fi) qs.set("from", fi);
        if (ti) qs.set("to", ti);
      }
      qs.set("limit", "1");
      const data = await api(`journal?${qs.toString()}`);
      if (mySeq !== exportCountReqSeq) return;
      ec.matchingCount = Number(data?.summary?.total ?? 0);
    } catch {
      if (mySeq !== exportCountReqSeq) return;
      ec.matchingCount = null;
    } finally {
      if (mySeq === exportCountReqSeq) {
        ec.counting = false;
        updateExportBadge();
      }
    }
  }

  function updateExportBadge() {
    const mount = getMount();
    if (!mount) return;
    const ec = jState.exportConfig;
    const badge = queryOne("#ov-export-count", mount);
    const submit = queryOne("#ov-export-submit", mount);
    if (badge) {
      if (ec.counting) badge.textContent = "Counting…";
      else if (ec.matchingCount === null) badge.textContent = "Count unavailable";
      else badge.textContent = `${ec.matchingCount} matching ${ec.matchingCount === 1 ? "entry" : "entries"}`;
    }
    if (submit) {
      submit.disabled = ec.exporting || ec.formats.size === 0 || (ec.scope === "selected" && jState.selectedIds.size === 0);
      submit.textContent = ec.exporting ? "Preparing…" : (ec.formats.size === 0 ? "Select format" : "Download export");
    }
  }

  async function runExportDownload() {
    const ec = jState.exportConfig;
    if (!ec.formats.size) {
      ec.error = "Select at least one export format.";
      renderExportHub();
      return;
    }
    if (ec.scope === "selected" && !jState.selectedIds.size) {
      ec.error = "Tick one or more rows in the journal grid first.";
      renderExportHub();
      return;
    }
    if (ec.scope === "phone" && !ec.device_id) {
      ec.error = "Select a phone to export.";
      renderExportHub();
      return;
    }
    if (ec.scope === "run" && !ec.scenario_run_id) {
      ec.error = "Select a scenario run to export.";
      renderExportHub();
      return;
    }
    if (ec.scope === "session" && !ec.session_id) {
      ec.error = "Select a recording session to export.";
      renderExportHub();
      return;
    }
    ec.error = "";
    ec.exporting = true;
    updateExportBadge();
    const chosenTz = ec.tz_name || getDisplayTimezone();
    if (ec.save_default) setDisplayTimezone(chosenTz);
    const payload = buildExportPayload();
    try {
      const resp = await fetch("/api/journal/export", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-PUMA-Token": state?.config?.token || "",
        },
        body: JSON.stringify(payload),
      });
      if (!resp.ok) {
        const errBody = await resp.json().catch(() => ({}));
        throw new Error(errBody.error || `Export failed (${resp.status})`);
      }
      const blob = await resp.blob();
      const single = payload.formats.length === 1 ? payload.formats[0] : "package";
      const extMap = { manifest: "json", package: "zip", html_dossier: "html", jsonld: "jsonld" };
      const ext = extMap[single] || single;
      const fname = parseContentDispositionFilename(resp.headers.get("Content-Disposition"), `puma-journal-${payload.scope}.${ext}`);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = fname;
      document.body.append(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1500);
      sfx("ui", "note_logged");
      notify(`Exported ${fname}.`);
    } catch (err) {
      ec.error = err?.message || "Export failed.";
      notify(ec.error, true);
    } finally {
      ec.exporting = false;
      renderExportHub();
      updateExportBadge();
    }
  }

  function ensureShell() {
    const mount = getMount();
    if (!mount) return null;
    if (shellBuilt) return mount;
    mount.innerHTML = `
      <div class="ov-ctx-bar" id="ov-ctx-bar" role="region" aria-label="Session context"></div>
      <div class="ov-triage-strip" id="ov-triage-strip" role="region" aria-label="Triage counters"></div>
      <div class="ov-toolbar" id="ov-toolbar" role="region" aria-label="Journal filters and views"></div>
      <div class="ov-where-drawer" id="ov-where-drawer" hidden role="region" aria-label="WHERE query editor"></div>
      <div class="ov-clock-banner" id="ov-clock-banner" hidden role="status"></div>
      <div class="ov-shell" id="ov-shell">
        <aside class="ov-tree-pane" id="ov-tree-pane" aria-label="Runs and sessions"></aside>
        <section class="ov-grid-pane" id="ov-grid-pane" aria-label="Activity journal grid">
          <div class="ov-grid-scroll" id="ov-grid-scroll"></div>
          <footer class="ov-status-bar" id="ov-status-bar"></footer>
        </section>
        <aside class="ov-inspector-pane" id="ov-inspector-pane" aria-label="Forensic inspector"></aside>
      </div>
      <div class="ov-export-hub" id="ov-export-hub" hidden role="region" aria-label="Export hub"></div>
      <div id="ov-live-announcer" class="ov-sr-only" aria-live="polite"></div>
    `;
    shellBuilt = true;
    syncThemeAndDensity();
    try {
      evidenceViewer = createEvidenceViewer({
        esc,
        api,
        safeCaptureUrl,
        safeArtifactDownloadUrl,
        formatTimestamp: (val) => formatPractitionerTimestamp(val, getDisplayTimezone()),
        getHoverEnabled: () => Boolean(jState.prefs.hover_preview),
        onReviewSaved: () => {
          void loadJournal();
        },
        onAmendRequested: (entry) => {
          if (entry?.id) {
            jState.focusedEntryId = entry.id;
            openModal({ type: "amend", entryId: entry.id });
          }
        },
        onRetractRequested: (entry) => {
          if (entry?.id) {
            jState.focusedEntryId = entry.id;
            openModal({ type: "retract", entryId: entry.id });
          }
        },
        playSound: sfx,
        toast: notify,
      });
      evidenceViewer.bindContainer(mount, () => ({
        entries: jState.entries,
        getEvidenceList: (entry) => (Array.isArray(entry?.evidence_refs) ? entry.evidence_refs : []),
      }));
    } catch {
      evidenceViewer = null;
    }
    bindShellEvents(mount);
    bindGlobalKeys();
    renderAll();
    return mount;
  }

  function renderShellVisibility() {
    const mount = getMount();
    if (!mount || !shellBuilt) return;
    const shell = queryOne("#ov-shell", mount);
    const exportHub = queryOne("#ov-export-hub", mount);
    const tree = queryOne("#ov-tree-pane", mount);
    const insp = queryOne("#ov-inspector-pane", mount);
    if (shell) shell.hidden = jState.exportOpen;
    if (exportHub) exportHub.hidden = !jState.exportOpen;
    if (tree) tree.hidden = !jState.treeOpen;
    if (insp) insp.hidden = !jState.inspectorOpen;
    const whereEl = queryOne("#ov-where-drawer", mount);
    if (whereEl) whereEl.hidden = !jState.whereOpen || jState.exportOpen;
    const clockEl = queryOne("#ov-clock-banner", mount);
    if (clockEl) clockEl.hidden = !jState.clockDiscrepancies.length || jState.exportOpen;
  }

  function renderAll() {
    syncThemeAndDensity();
    renderShellVisibility();
    renderCtxBar();
    renderTriageStrip();
    renderToolbar();
    renderWhereDrawer();
    renderClockBanner();
    if (jState.exportOpen) {
      renderExportHub();
    } else {
      renderTree();
      renderGrid();
      renderStatusBar();
      renderInspector();
    }
    if (jState.settingsOpen) renderSettingsPopover();
  }

  function renderCtxBar() {
    const mount = getMount();
    const el = mount ? queryOne("#ov-ctx-bar", mount) : null;
    if (!el) return;
    const live = resolveActiveSession();
    const activeRun = jState.filters.scenario_run_id
      ? jState.runs.find((r) => r.id === jState.filters.scenario_run_id)
      : null;
    const pMeta = live ? purposeMeta(live.dataset_purpose) : null;
    const tz = getDisplayTimezone();
    el.innerHTML = `
      <div class="ov-ctx-left">
        <div class="ov-assoc-pill${live ? " is-recording" : ""}" title="${live ? "Active recording session" : "No recording session active"}">
          <span class="${live ? "ov-live-dot" : "ov-idle-dot"}" aria-hidden="true"></span>
          ${live ? `
            <span class="ov-assoc-name">${esc(live.name || live.id)}</span>
            <span class="ov-pill is-${esc(pMeta.tone)}">${esc(pMeta.label)}</span>
          ` : `<span>No active session</span>`}
          ${activeRun ? `
            <span class="ov-assoc-sep">↔</span>
            <span class="ov-pill is-accent">${esc(activeRun.scenario_name || activeRun.id)}</span>
          ` : ""}
        </div>
        ${live
          ? `<button type="button" class="ov-btn ov-btn-live" data-ov-action="stop-session">Stop Session</button>`
          : `<button type="button" class="ov-btn" data-ov-action="start-session">Start Session</button>`}
      </div>
      <div class="ov-ctx-right">
        <button type="button" class="ov-btn ov-btn-primary" data-ov-action="open-manual">+ Manual Entry</button>
        <button type="button" class="ov-btn${jState.exportOpen ? " is-active" : ""}" data-ov-action="toggle-export" aria-pressed="${jState.exportOpen ? "true" : "false"}">Export</button>
        <button type="button" class="ov-btn${jState.settingsOpen ? " is-active" : ""}" data-ov-action="toggle-settings" aria-expanded="${jState.settingsOpen ? "true" : "false"}">View &amp; Settings</button>
        <button type="button" class="ov-tz-pill" data-ov-action="cycle-tz" title="Display timezone (click to open settings)">${esc(tz)}</button>
      </div>
    `;
  }

  function renderTriageStrip() {
    const mount = getMount();
    const el = mount ? queryOne("#ov-triage-strip", mount) : null;
    if (!el) return;
    const s = jState.summary;
    el.innerHTML = TRIAGE_ITEMS.map((item, idx) => {
      const count = Number(s[item.key] ?? 0);
      const isActive = (item.key === "total" && !jState.filters.triage) || jState.filters.triage === item.key;
      const dot = item.tone ? `<span class="ov-triage-dot" aria-hidden="true"></span>` : "";
      const sep = idx < TRIAGE_ITEMS.length - 1 ? `<span class="ov-triage-sep" aria-hidden="true">·</span>` : "";
      return `
        <button type="button" class="ov-triage-btn" data-ov-triage="${esc(item.key)}" data-tone="${esc(item.tone)}" aria-pressed="${isActive ? "true" : "false"}">
          ${dot}<span>${esc(item.label)}</span><span class="ov-triage-count">${count}</span>
        </button>${sep}
      `;
    }).join("");
  }

  function renderToolbar() {
    const mount = getMount();
    const el = mount ? queryOne("#ov-toolbar", mount) : null;
    if (!el) return;
    const devices = mergeDeviceOptions();
    const apps = mergeAppOptions();
    const sessions = mergeSessionOptions();
    const srVal = jState.filters.session_id
      ? `sess:${jState.filters.session_id}`
      : (jState.filters.scenario_run_id ? `run:${jState.filters.scenario_run_id}` : "");
    const searchActive = document.activeElement?.id === "ov-flt-search";
    el.innerHTML = `
      <div class="ov-toolbar-group">
        <select class="ov-select" id="ov-flt-device" aria-label="Filter by device">
          <option value="">Device: All</option>
          ${devices.map((d) => `<option value="${esc(d.id)}"${d.id === jState.filters.device_id ? " selected" : ""}>${esc(d.label)}</option>`).join("")}
        </select>
        <select class="ov-select" id="ov-flt-app" aria-label="Filter by app">
          <option value="">App: All</option>
          ${apps.map((a) => `<option value="${esc(a.id)}"${a.id === jState.filters.app_id ? " selected" : ""}>${esc(a.name)}</option>`).join("")}
        </select>
        <select class="ov-select" id="ov-flt-sessrun" aria-label="Filter by session or run">
          <option value="">Session / Run: All</option>
          ${sessions.length ? `<optgroup label="Sessions">${sessions.map((s) => `<option value="sess:${esc(s.id)}"${srVal === `sess:${s.id}` ? " selected" : ""}>${esc(s.name || s.id)}${s.status === "recording" ? " ●" : ""}</option>`).join("")}</optgroup>` : ""}
          ${jState.runs.length ? `<optgroup label="Scenario Runs">${jState.runs.map((r) => `<option value="run:${esc(r.id)}"${srVal === `run:${r.id}` ? " selected" : ""}>${esc(r.scenario_name || r.id)}</option>`).join("")}</optgroup>` : ""}
        </select>
        <select class="ov-select" id="ov-flt-outcome" aria-label="Filter by outcome">
          ${FILTER_OUTCOMES.map((o) => `<option value="${esc(o.value)}"${o.value === jState.filters.outcome ? " selected" : ""}>${esc(o.label)}</option>`).join("")}
        </select>
      </div>
      <div class="ov-search-wrap">
        <input class="ov-input" id="ov-flt-search" type="search" value="${esc(jState.filters.search)}" placeholder="Search activity, app, note…" aria-label="Search journal entries">
        <span class="ov-kbd" aria-hidden="true">Ctrl+K</span>
      </div>
      <button type="button" class="ov-btn${jState.whereOpen || jState.whereApplied ? " is-active" : ""}" data-ov-action="toggle-where" aria-expanded="${jState.whereOpen ? "true" : "false"}">WHERE <span class="ov-kbd">Ctrl+L</span></button>
      <div class="ov-seg" role="group" aria-label="View mode">
        <button type="button" class="ov-seg-btn" data-ov-view="ledger" aria-pressed="${jState.viewMode === "ledger" ? "true" : "false"}">Ledger</button>
        <button type="button" class="ov-seg-btn" data-ov-view="runs" aria-pressed="${jState.viewMode === "runs" ? "true" : "false"}">Run-Step</button>
        <button type="button" class="ov-seg-btn" data-ov-view="apps" aria-pressed="${jState.viewMode === "apps" ? "true" : "false"}">App-Grouped</button>
      </div>
      <button type="button" class="ov-btn${jState.prefs.sort_mode === "causal" ? " is-active" : ""}" data-ov-action="toggle-sort" title="Switch between Physical UTC and Causal topological order">
        ${jState.prefs.sort_mode === "causal" ? "Causal" : "Physical UTC"}
      </button>
      <select class="ov-select" id="ov-flt-scope" aria-label="Record scope">
        ${RECORD_SCOPES.map((s) => `<option value="${esc(s.value)}"${s.value === jState.prefs.record_scope ? " selected" : ""}>${esc(s.label)}</option>`).join("")}
      </select>
      <div class="ov-toolbar-spacer"></div>
      <div class="ov-toolbar-group">
        <button type="button" class="ov-btn ov-btn-xs${jState.treeOpen ? " is-active" : ""}" data-ov-action="toggle-tree" aria-pressed="${jState.treeOpen ? "true" : "false"}">Tree</button>
        <button type="button" class="ov-btn ov-btn-xs${jState.inspectorOpen ? " is-active" : ""}" data-ov-action="toggle-inspector" aria-pressed="${jState.inspectorOpen ? "true" : "false"}">Inspector <span class="ov-kbd">\</span></button>
      </div>
    `;
    if (searchActive) {
      const sEl = queryOne("#ov-flt-search", el);
      if (sEl) {
        sEl.focus();
        sEl.setSelectionRange(sEl.value.length, sEl.value.length);
      }
    }
  }

  function renderWhereDrawer() {
    const mount = getMount();
    const el = mount ? queryOne("#ov-where-drawer", mount) : null;
    if (!el) return;
    el.hidden = !jState.whereOpen || jState.exportOpen;
    if (!jState.whereOpen) return;
    const fieldHints = Array.isArray(WHERE_FIELDS)
      ? WHERE_FIELDS.slice(0, 12).map((f) => (typeof f === "string" ? f : (f?.name || f?.field || ""))).filter(Boolean).join(", ")
      : "";
    const presets = Array.isArray(WHERE_PRESETS) ? WHERE_PRESETS : [];
    const err = jState.whereError;
    el.innerHTML = `
      <div class="ov-where-row">
        <textarea class="ov-textarea" id="ov-where-input" spellcheck="false" placeholder="e.g. app_id = 'whatsapp' AND run_outcome = 'failed'">${esc(jState.whereText)}</textarea>
        <div class="ov-where-actions">
          <button type="button" class="ov-btn ov-btn-primary" data-ov-action="where-apply">Apply Filter (Enter)</button>
          <div style="display:flex;gap:5px;">
            <button type="button" class="ov-btn" data-ov-action="where-clear">Clear</button>
            <button type="button" class="ov-btn" data-ov-action="where-save">Save Preset</button>
          </div>
        </div>
      </div>
      ${err ? `
        <div class="ov-where-error" role="alert">
          ${esc(err.message)}${err.position !== undefined && err.position !== null ? ` (pos ${esc(err.position)})` : ""}${err.hint ? ` — ${esc(err.hint)}` : ""}
        </div>
      ` : ""}
      ${fieldHints ? `<div class="ov-where-hint">Fields: ${esc(fieldHints)}${jState.queryMeta?.query_ms !== undefined ? ` · Last query: ${esc(jState.queryMeta.query_ms)} ms` : ""}</div>` : ""}
      <div class="ov-where-meta">
        <span class="ov-where-meta-label">Presets</span>
        ${presets.map((p) => {
          const cl = presetClause(p);
          const pid = presetId(p);
          const active = (cl === "__clock_skew__" && jState.filters.clockSkewOnly) || (cl && cl === jState.whereApplied);
          return `<button type="button" class="ov-chip-btn${active ? " is-active" : ""}" data-ov-preset="${esc(cl || pid)}">${esc(presetLabel(p))}</button>`;
        }).join("")}
      </div>
      ${jState.savedFilters.length ? `
        <div class="ov-where-meta">
          <span class="ov-where-meta-label">Saved</span>
          ${jState.savedFilters.map((sf) => `
            <span class="ov-chip-btn${sf.where_clause === jState.whereApplied ? " is-active" : ""}" style="padding-inline-end:4px;">
              <button type="button" style="border:0;background:transparent;color:inherit;font:inherit;padding:0;cursor:pointer;" data-ov-preset="${esc(sf.where_clause || "")}">${esc(sf.name || sf.where_clause || "Filter")}</button>
              <button type="button" class="ov-chip-del" data-ov-del-filter="${esc(sf.id)}" aria-label="Delete saved filter ${esc(sf.name || sf.id)}">×</button>
            </span>
          `).join("")}
        </div>
      ` : ""}
      ${jState.recentQueries.length ? `
        <div class="ov-where-meta">
          <span class="ov-where-meta-label">Recent</span>
          ${jState.recentQueries.slice(0, 6).map((q) => `
            <button type="button" class="ov-chip-btn" data-ov-preset="${esc(q)}" title="${esc(q)}">${esc(q.length > 42 ? `${q.slice(0, 41)}…` : q)}</button>
          `).join("")}
        </div>
      ` : ""}
    `;
  }

  function renderClockBanner() {
    const mount = getMount();
    const el = mount ? queryOne("#ov-clock-banner", mount) : null;
    if (!el) return;
    const count = jState.clockDiscrepancies.length;
    el.hidden = !count || jState.exportOpen;
    if (!count) return;
    el.innerHTML = `
      <span>⚠ Uncalibrated clock discrepancy detected across ${count} causal ${count === 1 ? "link" : "links"} — raw timestamps preserved, zero auto-subtraction.</span>
      <button type="button" class="ov-btn ov-btn-xs" data-ov-action="filter-skew">${jState.filters.clockSkewOnly ? "Show all" : "Inspect conflicts"}</button>
    `;
  }

  function renderTree() {
    const mount = getMount();
    const el = mount ? queryOne("#ov-tree-pane", mount) : null;
    if (!el) return;
    el.hidden = !jState.treeOpen;
    if (!jState.treeOpen) return;
    const sessions = mergeSessionOptions();
    const linkedRunIds = new Set();
    for (const s of sessions) {
      for (const rid of (s.run_ids || [])) linkedRunIds.add(rid);
    }
    const ungroupedRuns = jState.runs.filter((r) => !linkedRunIds.has(r.id));
    const isAllActive = !jState.filters.session_id && !jState.filters.scenario_run_id;
    el.innerHTML = `
      <div class="ov-pane-head">
        <span>Runs &amp; Sessions</span>
        <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-action="toggle-tree" title="Hide tree">×</button>
      </div>
      <div class="ov-tree-scroll">
        <button type="button" class="ov-tree-node${isAllActive ? " is-active" : ""}" data-ov-tree-all="1">
          <span class="ov-tree-label">All records</span>
          <span class="ov-tree-count">${jState.summary.total}</span>
        </button>
        <div class="ov-tree-sec-label">Named Recording Sessions</div>
        ${sessions.length ? sessions.map((s) => {
          const pm = purposeMeta(s.dataset_purpose);
          const isActive = jState.filters.session_id === s.id;
          const childRuns = (s.run_ids || []).map((rid) => jState.runs.find((r) => r.id === rid) || { id: rid, scenario_name: rid });
          return `
            <div class="ov-tree-session-card">
              <button type="button" class="ov-tree-node${isActive ? " is-active" : ""}" data-ov-tree-session="${esc(s.id)}">
                <span class="${s.status === "recording" ? "ov-live-dot" : "ov-idle-dot"}" aria-hidden="true"></span>
                <span class="ov-tree-label" title="${esc(s.name || s.id)}">${esc(s.name || s.id)}</span>
                <span class="ov-tree-count">${Number(s.entry_count || 0)}</span>
              </button>
              <div class="ov-tree-session-meta">
                <span class="ov-pill is-${esc(pm.tone)}">${esc(pm.label)}</span>
                <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-gtd-session="${esc(s.id)}">GTD Header</button>
              </div>
              ${childRuns.map((r) => `
                <button type="button" class="ov-tree-node is-nested${jState.filters.scenario_run_id === r.id ? " is-active" : ""}" data-ov-tree-run="${esc(r.id)}">
                  <span class="ov-tree-label" title="${esc(r.scenario_name || r.id)}">↳ ${esc(r.scenario_name || r.id)}</span>
                  <span class="ov-tree-count">${esc(r.node_count ?? r.step_count ?? "")}</span>
                </button>
              `).join("")}
            </div>
          `;
        }).join("") : `<div class="ov-muted-cell" style="padding:4px 8px;font-size:0.7rem;">No sessions yet</div>`}
        <div class="ov-tree-sec-label">Ungrouped Scenario Runs</div>
        ${ungroupedRuns.length ? ungroupedRuns.map((r) => {
          const isActive = jState.filters.scenario_run_id === r.id;
          const st = String(r.status || r.state || "").toLowerCase();
          const stTone = st === "failed" ? "bad" : st === "partial" ? "warn" : st === "passed" || st === "completed" || st === "returned" ? "good" : "slate";
          return `
            <button type="button" class="ov-tree-node${isActive ? " is-active" : ""}" data-ov-tree-run="${esc(r.id)}">
              <span class="ov-tree-label" title="${esc(r.scenario_name || r.id)}">${esc(r.scenario_name || r.id)}</span>
              ${st ? `<span class="ov-pill is-${stTone}">${esc(st.slice(0, 6))}</span>` : ""}
              <span class="ov-tree-count">${esc(r.node_count ?? r.step_count ?? "")}</span>
            </button>
          `;
        }).join("") : `<div class="ov-muted-cell" style="padding:4px 8px;font-size:0.7rem;">None</div>`}
      </div>
      <div class="ov-tree-footer">
        <div class="ov-tree-footer-row">
          <button type="button" class="ov-btn" data-ov-action="start-session">+ New Session</button>
          <button type="button" class="ov-btn" data-ov-action="open-bind"${jState.selectedIds.size ? "" : " disabled"}>Bind Selected (${jState.selectedIds.size})</button>
        </div>
      </div>
    `;
  }

  function renderEvidenceChips(entry) {
    const refs = Array.isArray(entry.evidence_refs) ? entry.evidence_refs : [];
    if (!refs.length) return nullHtml();
    return refs.map((ref, idx) => {
      const kind = String(ref?.kind || ref?.type || "file").toLowerCase();
      const label = kind === "screenshot" ? "Shot" : kind === "gtl" ? "GTL" : kind === "run" ? "Run" : (kind.slice(0, 5) || "Ev");
      const title = ref?.path ? fileBasename(ref.path) : (ref?.run_id || kind);
      return `<button type="button" class="ov-ev-chip" data-j-ev-chip data-j-entry-id="${esc(entry.id)}" data-j-ev-index="${idx}" title="${esc(title)}">${esc(label)} ${idx + 1}</button>`;
    }).join("");
  }

  function renderRelationsCell(entry) {
    const chips = [];
    if (entry.clock_discrepancy) {
      chips.push(`<span class="ov-pill is-warn" title="Raw timestamp order disagrees with explicit causal link">CONFLICT</span>`);
    }
    const derived = Array.isArray(entry.derived_relations) ? entry.derived_relations : [];
    for (const rel of derived.slice(0, 2)) {
      const arrow = rel.direction === "incoming" ? "←" : "→";
      chips.push(`<span class="ov-pill is-violet" title="${esc(rel.note || rel.peer_entry_id || "")}">${esc(rel.relation_type)} ${arrow}</span>`);
    }
    if (derived.length > 2) chips.push(`<span class="ov-pill">+${derived.length - 2}</span>`);
    return chips.length ? chips.join(" ") : nullHtml();
  }

  function renderEntryRow(entry, cols, rowIndex) {
    const selected = jState.selectedIds.has(entry.id);
    const focused = jState.focusedEntryId === entry.id;
    const retracted = effRetracted(entry);
    const hasSkew = Boolean(entry.clock_discrepancy);
    const tz = getDisplayTimezone();
    const tsStr = formatPractitionerTimestamp(entry.started_at || entry.recorded_at, tz);
    const durStr = entry.duration_ms > 0 ? formatExecDuration(entry.duration_ms) : "";
    const devLabel = entry.device_display_label || entry.device_label || entry.device_id || "";
    const appSvg = safeAppIcon(entry.app_id, entry.app_name);
    const origin = originChipInfo(entry);
    const st = statePillInfo(entry);
    const sessId = effSessionId(entry);
    const sessName = effSessionName(entry);
    const revN = latestRevisionOf(entry);
    const po = effOutcome(entry);
    const note = effNote(entry);
    const dir = DIRECTIONS[String(entry.data_direction || "local").toLowerCase()] || DIRECTIONS.local;

    const cells = cols.map((col) => {
      switch (col.id) {
        case "id":
          return `<td role="gridcell" class="is-mono"><span class="ov-id-pill">${esc(displayId(entry))}</span>${revN > 1 ? ` <span class="ov-pill is-violet">r${revN}</span>` : ""}</td>`;
        case "timestamp":
          return `<td role="gridcell" class="is-ts"><div class="ov-ts-stack"><span>${esc(tsStr)}</span>${durStr ? `<span class="ov-ts-sub">${esc(durStr)} · ${esc(dir.arrow)} ${esc(dir.label)}</span>` : `<span class="ov-ts-sub">${esc(dir.arrow)} ${esc(dir.label)}</span>`}</div></td>`;
        case "device":
          return `<td role="gridcell" title="${esc(devLabel)}">${devLabel ? `<span class="ov-dev-dot" style="background:${esc(devColorFor(entry.device_id))}" aria-hidden="true"></span>${esc(devLabel)}` : nullHtml()}</td>`;
        case "app":
          return `<td role="gridcell"><span class="ov-app-cell" title="${esc(entry.app_name || entry.app_id || "")}">${appSvg}${entry.app_name || entry.app_id ? `<span>${esc(entry.app_name || entry.app_id)}</span>` : nullHtml()}</span></td>`;
        case "activity":
          return `<td role="gridcell" class="is-activity"><div class="ov-activity-line"><span class="ov-activity-title">${esc(effActivity(entry))}</span><span class="ov-pill is-${esc(origin.tone)}" title="${esc(origin.title)}">${esc(origin.label)}</span>${sessId ? `<button type="button" class="ov-pill is-clickable is-accent" data-ov-filter-session="${esc(sessId)}" title="Filter to session">${esc(sessName || sessId)}</button>` : ""}${entry.scenario_run_id ? `<button type="button" class="ov-pill is-clickable" data-ov-filter-run="${esc(entry.scenario_run_id)}" title="Filter to run">${esc(entry.scenario_name || entry.scenario_run_id.slice(0, 12))}</button>` : ""}</div></td>`;
        case "state":
          return `<td role="gridcell" class="is-state"><span class="ov-pill is-${esc(st.tone)}">${esc(st.label)}</span></td>`;
        case "relations":
          return `<td role="gridcell">${renderRelationsCell(entry)}</td>`;
        case "evidence":
          return `<td role="gridcell">${renderEvidenceChips(entry)}</td>`;
        case "review":
          return `<td role="gridcell" class="is-review"><div class="ov-rev-actions">${OUTCOME_BUTTONS.map((b) => `<button type="button" class="ov-act-btn" data-ov-outcome="${esc(b.key)}" data-ov-entry="${esc(entry.id)}" data-tone="${esc(b.tone)}" aria-pressed="${po === b.key ? "true" : "false"}" title="${esc(b.label)}"${retracted ? " disabled" : ""}>${esc(b.label)}</button>`).join("")}</div></td>`;
        case "notes":
          return `<td role="gridcell" class="is-notes" title="${esc(note)}">${note ? esc(note) : nullHtml()}</td>`;
        default:
          return `<td role="gridcell">${nullHtml()}</td>`;
      }
    }).join("");

    return `
      <tr class="ov-grid-row${selected ? " is-selected" : ""}${focused ? " is-focused" : ""}${retracted ? " is-retracted" : ""}${hasSkew ? " is-has-skew" : ""}"
          role="row" aria-rowindex="${rowIndex}" aria-selected="${selected ? "true" : "false"}"
          tabindex="${focused ? "0" : "-1"}" data-ov-row="${esc(entry.id)}">
        <td role="gridcell" class="is-chk">
          <input type="checkbox" data-ov-chk="${esc(entry.id)}" aria-label="Select ${esc(displayId(entry))}"${selected ? " checked" : ""}>
        </td>
        ${cells}
      </tr>
    `;
  }

  function renderGrid() {
    const mount = getMount();
    const scroll = mount ? queryOne("#ov-grid-scroll", mount) : null;
    if (!scroll) return;
    if (jState.loadingJournal && !jState.entries.length) {
      scroll.innerHTML = `<div class="ov-empty-state">Loading ground-truth journal…</div>`;
      return;
    }
    if (jState.journalError) {
      scroll.innerHTML = `<div class="ov-empty-state"><div class="ov-form-error" role="alert">${esc(jState.journalError)}</div><button type="button" class="ov-btn" data-ov-action="refresh">Retry</button></div>`;
      return;
    }
    if (!jState.entries.length) {
      scroll.innerHTML = `<div class="ov-empty-state"><strong>No journal entries match the current filters.</strong><span>Adjust filters, switch record scope, or add a manual observation.</span><button type="button" class="ov-btn" data-ov-action="clear-all-filters">Clear filters</button></div>`;
      return;
    }

    const cols = visibleColumns();
    const allChecked = jState.entries.length > 0 && jState.entries.every((e) => jState.selectedIds.has(e.id));
    const headHtml = `
      <thead>
        <tr role="row">
          <th role="columnheader" class="is-chk">
            <input type="checkbox" id="ov-chk-all" aria-label="Select all visible rows"${allChecked ? " checked" : ""}>
          </th>
          ${cols.map((c) => `<th role="columnheader">${esc(c.label)}</th>`).join("")}
        </tr>
      </thead>
    `;
    const totalColspan = cols.length + 1;
    let bodyHtml = "";
    let rowIdx = 2;

    if (jState.viewMode === "runs") {
      const groups = new Map();
      for (const e of jState.entries) {
        const key = e.scenario_run_id || "__standalone__";
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(e);
      }
      for (const [key, items] of groups.entries()) {
        const gKey = `run:${key}`;
        const collapsed = jState.collapsedGroups.has(gKey);
        const runMeta = key !== "__standalone__" ? jState.runs.find((r) => r.id === key) : null;
        const label = key === "__standalone__"
          ? "Manual & standalone observations"
          : (runMeta?.scenario_name || items[0]?.scenario_name || key);
        const failedN = items.filter((i) => i.run_outcome === "failed" || effOutcome(i) === "failed").length;
        const confN = items.filter((i) => effOutcome(i) === "confirmed").length;
        bodyHtml += `
          <tr class="ov-group-row is-run" role="row">
            <td colspan="${totalColspan}">
              <div class="ov-group-head">
                <div class="ov-group-head-left">
                  <button type="button" class="ov-group-toggle" data-ov-toggle-group="${esc(gKey)}" aria-expanded="${collapsed ? "false" : "true"}">
                    <span>${collapsed ? "▸" : "▾"}</span>
                    <span>${esc(label)}</span>
                  </button>
                  <span class="ov-pill">${items.length} steps</span>
                  ${confN ? `<span class="ov-pill is-good">${confN} confirmed</span>` : ""}
                  ${failedN ? `<span class="ov-pill is-bad">${failedN} failed</span>` : ""}
                </div>
                <div class="ov-group-head-right">
                  ${key !== "__standalone__" ? `<button type="button" class="ov-btn ov-btn-xs" data-ov-dup-run="${esc(key)}">Duplicate to Build</button>` : ""}
                </div>
              </div>
            </td>
          </tr>
        `;
        if (!collapsed) {
          for (const e of items) {
            bodyHtml += renderEntryRow(e, cols, rowIdx++);
          }
        }
      }
    } else if (jState.viewMode === "apps") {
      const groups = new Map();
      for (const e of jState.entries) {
        const name = String(e.app_name || e.app_id || "Unassigned / System");
        if (!groups.has(name)) groups.set(name, []);
        groups.get(name).push(e);
      }
      const sortedNames = Array.from(groups.keys()).sort((a, b) => a.localeCompare(b));
      for (const name of sortedNames) {
        const items = groups.get(name);
        const gKey = `app:${name}`;
        const collapsed = jState.collapsedGroups.has(gKey);
        const sample = items[0];
        const ver = items.find((i) => i.app_version)?.app_version || "";
        const failedN = items.filter((i) => i.run_outcome === "failed" || effOutcome(i) === "failed").length;
        const confN = items.filter((i) => effOutcome(i) === "confirmed").length;
        bodyHtml += `
          <tr class="ov-group-row is-app" role="row">
            <td colspan="${totalColspan}">
              <div class="ov-group-head">
                <div class="ov-group-head-left">
                  <button type="button" class="ov-group-toggle" data-ov-toggle-group="${esc(gKey)}" aria-expanded="${collapsed ? "false" : "true"}">
                    <span>${collapsed ? "▸" : "▾"}</span>
                    <span class="ov-app-cell">${safeAppIcon(sample?.app_id, name)}<span>${esc(name)}</span></span>
                  </button>
                  ${ver ? `<span class="ov-pill">v${esc(ver)}</span>` : ""}
                  <span class="ov-pill">${items.length} actions</span>
                  ${confN ? `<span class="ov-pill is-good">${confN} confirmed</span>` : ""}
                  ${failedN ? `<span class="ov-pill is-bad">${failedN} failed</span>` : ""}
                </div>
              </div>
            </td>
          </tr>
        `;
        if (!collapsed) {
          const ordered = [...items].sort((a, b) => String(a.started_at || "").localeCompare(String(b.started_at || "")));
          for (const e of ordered) {
            bodyHtml += renderEntryRow(e, cols, rowIdx++);
          }
        }
      }
    } else {
      for (const e of jState.entries) {
        bodyHtml += renderEntryRow(e, cols, rowIdx++);
      }
    }

    scroll.innerHTML = `
      <table class="ov-grid" role="grid" aria-label="Ground-truth activity journal" aria-rowcount="${rowIdx - 1}" aria-multiselectable="true">
        ${headHtml}
        <tbody>${bodyHtml}</tbody>
      </table>
    `;
  }

  function renderStatusBar() {
    const mount = getMount();
    const el = mount ? queryOne("#ov-status-bar", mount) : null;
    if (!el) return;
    const scopeLabel = RECORD_SCOPES.find((s) => s.value === jState.prefs.record_scope)?.label || jState.prefs.record_scope;
    const tz = getDisplayTimezone();
    const selN = jState.selectedIds.size;
    const activeRunId = jState.filters.scenario_run_id || jState.selectedRunId;
    el.innerHTML = `
      <div class="ov-status-left">
        <span>${jState.entries.length} of ${jState.summary.total} entries</span>
        <span>·</span>
        <span>${esc(scopeLabel)}</span>
        <span>·</span>
        <span>${esc(tz)}</span>
        <span>·</span>
        <span>Selected: ${selN}</span>
      </div>
      <div class="ov-status-right">
        ${selN ? `<button type="button" class="ov-btn ov-btn-xs" data-ov-action="export-selected">Export Selected</button>` : ""}
        ${selN ? `<button type="button" class="ov-btn ov-btn-xs" data-ov-action="open-bind">Bind Selected</button>` : ""}
        ${activeRunId ? `<button type="button" class="ov-btn ov-btn-xs" data-ov-dup-run="${esc(activeRunId)}">Duplicate Run to Build</button>` : ""}
      </div>
    `;
  }

  function renderInspector() {
    const mount = getMount();
    const el = mount ? queryOne("#ov-inspector-pane", mount) : null;
    if (!el) return;
    el.hidden = !jState.inspectorOpen;
    if (!jState.inspectorOpen) return;
    const entry = findEntryById(jState.focusedEntryId);
    if (!entry) {
      el.innerHTML = `
        <div class="ov-insp-head">
          <span class="ov-insp-id">Forensic Inspector</span>
          <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-action="toggle-inspector" title="Close (\)">×</button>
        </div>
        <div class="ov-empty-state">Select a journal row to inspect provenance, evidence, and lineage.</div>
      `;
      return;
    }

    const revN = latestRevisionOf(entry);
    const retracted = effRetracted(entry);
    const tab = jState.inspectorTab;

    let bodyHtml = "";
    if (tab === "record") {
      const origin = originChipInfo(entry);
      const po = effOutcome(entry);
      const tz = getDisplayTimezone();
      const note = effNote(entry);
      const expectedArt = effExpectedArtifact(entry);
      const mediaDesc = effMediaDescriptor(entry);
      const dir = DIRECTIONS[String(entry.data_direction || "local").toLowerCase()] || DIRECTIONS.local;
      const devLabel = entry.device_display_label || entry.device_label || entry.device_id || "";
      const sessId = effSessionId(entry);
      const sessName = effSessionName(entry);
      bodyHtml = `
        <div class="ov-stage-card">
          <span class="ov-stage-label">1 · Origin &amp; Truth Domain</span>
          <div class="ov-stage-val" style="display:flex;gap:5px;flex-wrap:wrap;align-items:center;">
            <span class="ov-pill is-${esc(origin.tone)}">${esc(origin.label)}</span>
            <span class="ov-pill">${esc(effTruthDomain(entry))}</span>
            <span class="ov-pill is-violet">r${revN}</span>
            ${retracted ? `<span class="ov-pill is-bad">Retracted</span>` : ""}
          </div>
          ${retracted && effRetractionReason(entry) ? `<div class="ov-form-error" style="margin-top:4px;">Reason: ${esc(effRetractionReason(entry))}</div>` : ""}
        </div>
        <div class="ov-stage-card">
          <span class="ov-stage-label">2 · Intended Action</span>
          <div class="ov-stage-val">${effIntended(entry) ? esc(effIntended(entry)) : nullHtml()}</div>
        </div>
        <div class="ov-stage-card">
          <span class="ov-stage-label">3 · Run Outcome / Executed</span>
          <div class="ov-stage-val">
            <span class="ov-pill is-${esc(statePillInfo(entry).tone)}">${esc(OUTCOME_LABELS[entry.run_outcome] || entry.run_outcome || "recorded")}</span>
            ${entry.exit_code !== null && entry.exit_code !== undefined ? ` <span class="ov-pill">exit ${esc(entry.exit_code)}</span>` : ""}
            ${entry.duration_ms > 0 ? ` <span class="ov-pill">${esc(formatExecDuration(entry.duration_ms))}</span>` : ""}
          </div>
          <div class="ov-hash-mono" style="margin-top:4px;">
            Start: ${esc(formatPractitionerTimestamp(entry.started_at || entry.recorded_at, tz))}<br>
            UTC: ${esc(entry.started_at || entry.recorded_at || "")}
          </div>
        </div>
        <div class="ov-stage-card">
          <span class="ov-stage-label">4 · Observed / Media Descriptor</span>
          <div class="ov-stage-val">${mediaDesc ? esc(mediaDesc) : nullHtml()}</div>
        </div>
        <div class="ov-stage-card">
          <span class="ov-stage-label">5 · Expected Artefact</span>
          <div class="ov-stage-val">${expectedArt ? esc(expectedArt) : nullHtml()}</div>
        </div>
        <div class="ov-stage-card">
          <span class="ov-stage-label">6 · Device, App &amp; Data Direction</span>
          <div class="ov-stage-val">
            ${devLabel ? esc(devLabel) : nullHtml()} ${entry.device_epoch_id ? `<span class="ov-pill">epoch ${esc(entry.device_epoch_id.slice(0, 8))}</span>` : ""}<br>
            ${entry.app_name || entry.app_id ? `${esc(entry.app_name || entry.app_id)}${entry.app_version ? ` v${esc(entry.app_version)}` : ""}` : nullHtml()}<br>
            <span class="ov-pill is-${esc(dir.tone)}">${esc(dir.arrow)} ${esc(dir.label)}</span>
            ${entry.counterparty_device_label || entry.counterparty_device_id ? ` → ${esc(entry.counterparty_device_label || entry.counterparty_device_id)}` : ""}
          </div>
        </div>
        <div class="ov-stage-card">
          <span class="ov-stage-label">7 · Session / Run Binding</span>
          <div class="ov-stage-val" style="display:flex;gap:5px;flex-wrap:wrap;">
            ${sessId ? `<button type="button" class="ov-pill is-clickable is-accent" data-ov-filter-session="${esc(sessId)}">${esc(sessName || sessId)}</button>` : nullHtml("<no session>")}
            ${entry.scenario_run_id ? `<button type="button" class="ov-pill is-clickable" data-ov-filter-run="${esc(entry.scenario_run_id)}">${esc(entry.scenario_name || entry.scenario_run_id)}</button>` : ""}
          </div>
        </div>
        <form class="ov-stage-card" id="ov-insp-review-form" data-ov-entry="${esc(entry.id)}">
          <span class="ov-stage-label">8 · Practitioner Verdict</span>
          <div class="ov-rev-actions" style="flex-wrap:wrap;gap:4px;">
            ${OUTCOME_BUTTONS.map((b) => `<button type="button" class="ov-act-btn" data-ov-insp-out="${esc(b.key)}" data-tone="${esc(b.tone)}" aria-pressed="${po === b.key ? "true" : "false"}"${retracted ? " disabled" : ""}>${esc(b.label)}</button>`).join("")}
          </div>
          <input type="hidden" name="outcome" id="ov-insp-out-val" value="${esc(po)}">
          <textarea class="ov-textarea" name="note" rows="3" maxlength="4000" placeholder="Add practitioner review note…"${retracted ? " disabled" : ""}>${esc(note)}</textarea>
          <div style="display:flex;justify-content:flex-end;">
            <button type="submit" class="ov-btn ov-btn-primary ov-btn-xs"${retracted ? " disabled" : ""}>Save Review</button>
          </div>
        </form>
      `;
    } else if (tab === "evidence") {
      const refs = Array.isArray(entry.evidence_refs) ? entry.evidence_refs : [];
      bodyHtml = refs.length ? refs.map((ref, idx) => {
        const kind = String(ref?.kind || ref?.type || "file").toLowerCase();
        const rPath = String(ref?.path || ref?.file_path || "");
        const expectedSha = String(ref?.sha256 || ref?.expected_sha256 || "");
        const shotUrl = kind === "screenshot" && rPath ? safeCaptureUrl(rPath) : "";
        const vRes = rPath ? jState.verifyCache.get(rPath) : null;
        const sRes = rPath ? jState.snippetCache.get(rPath) : null;
        const isSnip = rPath && SNIPPET_EXTS.has(fileExt(rPath));
        return `
          <div class="ov-ev-card">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;">
              <strong>${esc(kind.toUpperCase())} ${idx + 1}${rPath ? ` · ${esc(fileBasename(rPath))}` : ""}</strong>
              <button type="button" class="ov-ev-chip" data-j-ev-chip data-j-entry-id="${esc(entry.id)}" data-j-ev-index="${idx}">Inspect</button>
            </div>
            ${shotUrl ? `
              <button type="button" class="ov-ev-thumb-btn" data-j-ev-chip data-j-entry-id="${esc(entry.id)}" data-j-ev-index="${idx}" title="Open in lightbox">
                <img src="${esc(shotUrl)}" alt="Evidence screenshot ${idx + 1}" loading="lazy">
              </button>
            ` : ""}
            ${ref?.text ? `<pre class="ov-json-pre">${esc(String(ref.text))}</pre>` : ""}
            ${rPath ? `
              <div style="display:flex;gap:5px;flex-wrap:wrap;">
                <button type="button" class="ov-btn ov-btn-xs" data-ov-verify-path="${esc(rPath)}" data-ov-verify-sha="${esc(expectedSha)}">Verify SHA-256</button>
                ${isSnip ? `<button type="button" class="ov-btn ov-btn-xs" data-ov-snippet-path="${esc(rPath)}">${jState.snippetLoading.has(rPath) ? "Loading…" : "Preview snippet"}</button>` : ""}
              </div>
            ` : ""}
            ${vRes ? `
              <div class="ov-hash-mono">
                ${vRes.hash_match === true ? `<span class="ov-pill is-good">SHA-256 MATCH</span>` : vRes.hash_match === false ? `<span class="ov-pill is-bad">SHA-256 MISMATCH</span>` : vRes.present_on_disk ? `<span class="ov-pill is-accent">COMPUTED</span>` : `<span class="ov-pill is-bad">MISSING / ERROR</span>`}
                ${vRes.sha256_actual ? `<br>${esc(vRes.sha256_actual)}` : ""}
                ${vRes.error ? `<br>${esc(vRes.error)}` : ""}
              </div>
            ` : ""}
            ${sRes ? (sRes.ok ? `<pre class="ov-json-pre">${esc(sRes.snippet || "")}</pre>` : `<div class="ov-form-error">${esc(sRes.error || "Preview unavailable.")}</div>`) : ""}
          </div>
        `;
      }).join("") : `<div class="ov-empty-state">No evidence references attached to this entry.</div>`;
    } else if (tab === "values") {
      const params = effParams(entry);
      const keys = Object.keys(params);
      const prettyJson = JSON.stringify({
        id: displayId(entry),
        entry_id: entry.id,
        revision_n: revN,
        device_id: entry.device_id,
        app_id: entry.app_id,
        app_version: entry.app_version,
        data_direction: entry.data_direction,
        parameters: params,
      }, null, 2);
      bodyHtml = `
        <div class="ov-stage-card">
          <span class="ov-stage-label">Effective Parameters</span>
          ${keys.length ? `
            <table class="ov-kv-table">
              <tbody>
                ${keys.map((k) => {
                  const v = params[k];
                  const valHtml = (v === null || v === undefined || v === "") ? nullHtml() : esc(typeof v === "object" ? JSON.stringify(v) : String(v));
                  return `<tr><th>${esc(k)}</th><td>${valHtml}</td></tr>`;
                }).join("")}
              </tbody>
            </table>
          ` : `<div>${nullHtml("<no parameters>")}</div>`}
        </div>
        <div class="ov-stage-card">
          <div style="display:flex;align-items:center;justify-content:space-between;">
            <span class="ov-stage-label">Read-Only JSON Payload</span>
            <button type="button" class="ov-btn ov-btn-xs" data-ov-copy-json="1">Copy JSON</button>
          </div>
          <pre class="ov-json-pre" id="ov-insp-json">${esc(prettyJson)}</pre>
        </div>
      `;
    } else if (tab === "lineage") {
      const derived = Array.isArray(entry.derived_relations) ? entry.derived_relations : [];
      const amendments = Array.isArray(entry.amendments) ? entry.amendments : [];
      const sessName = effSessionName(entry) || effSessionId(entry);
      bodyHtml = `
        <div class="ov-stage-card">
          <span class="ov-stage-label">Session ↔ Run Hierarchy</span>
          <div class="ov-stage-val">
            Session: ${sessName ? esc(sessName) : nullHtml("<unbound>")}<br>
            Run: ${entry.scenario_run_id ? esc(entry.scenario_name || entry.scenario_run_id) : nullHtml("<standalone>")}
          </div>
        </div>
        <div class="ov-stage-card">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;">
            <span class="ov-stage-label">Explicit Causal Relationships</span>
            <button type="button" class="ov-btn ov-btn-xs" data-ov-action="open-link">+ Link entry</button>
          </div>
          ${entry.clock_discrepancy ? `<div class="ov-form-error" style="border-color:var(--ov-amber-border);background:var(--ov-amber-pill-bg);color:var(--ov-amber);">CONFLICT: raw timestamps invert this causal link (${esc(entry.clock_discrepancy.raw_inversion_ms ?? "")} ms). Raw UTC preserved.</div>` : ""}
          ${derived.length ? derived.map((rel) => {
            const peer = findEntryById(rel.peer_entry_id);
            const peerLabel = peer ? `${displayId(peer)} · ${effActivity(peer)}` : rel.peer_entry_id;
            return `
              <div class="ov-chain-item">
                <div><span class="ov-pill is-violet">${esc(rel.relation_type)}</span> ${rel.direction === "incoming" ? "from" : "to"} <strong>${esc(peerLabel)}</strong></div>
                ${rel.note ? `<div class="ov-muted-cell">${esc(rel.note)}</div>` : ""}
              </div>
            `;
          }).join("") : `<div>${nullHtml("<no linked entries>")}</div>`}
        </div>
        <div class="ov-stage-card">
          <span class="ov-stage-label">Append-Only Revision Chain</span>
          <div class="ov-chain-item">
            <div><strong>r${Number(entry.revision_n || 1)} · Original record</strong> (${esc(entry.entry_kind)})</div>
            <div class="ov-hash-mono">${esc(entry.recorded_at || "")}</div>
            ${entry.ledger_hash ? `<div class="ov-hash-mono" title="${esc(entry.ledger_hash)}">SHA-256: ${esc(entry.ledger_hash.slice(0, 20))}…</div>` : ""}
          </div>
          ${amendments.map((am) => {
            const isTomb = Boolean(am.retracted);
            return `
              <div class="ov-chain-item${isTomb ? " is-tombstone" : ""}">
                <div><strong>r${Number(am.revision_n || 2)} · ${isTomb ? "Retraction (tombstone)" : "Amendment"}</strong> · ${esc(OUTCOME_LABELS[am.practitioner_outcome] || am.practitioner_outcome || "")}</div>
                <div>${esc(am.amendment_reason || am.retraction_reason || "")}</div>
                <div class="ov-hash-mono">${esc(am.recorded_at || "")}</div>
                ${am.ledger_hash ? `<div class="ov-hash-mono" title="${esc(am.ledger_hash)}">SHA-256: ${esc(am.ledger_hash.slice(0, 20))}…</div>` : ""}
              </div>
            `;
          }).join("")}
        </div>
      `;
    }

    el.innerHTML = `
      <div class="ov-insp-head">
        <span class="ov-insp-id">${esc(displayId(entry))} <span class="ov-pill is-violet">r${revN}</span></span>
        <div class="ov-insp-actions">
          <button type="button" class="ov-btn ov-btn-xs" data-ov-action="open-amend"${retracted ? " disabled" : ""}>Amend…</button>
          <button type="button" class="ov-btn ov-btn-danger ov-btn-xs" data-ov-action="open-retract"${retracted ? " disabled" : ""}>Retract…</button>
          <button type="button" class="ov-btn ov-btn-xs" data-ov-action="open-bind-single"${retracted ? " disabled" : ""}>Bind…</button>
          <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-action="toggle-inspector" title="Close (\)">×</button>
        </div>
      </div>
      <div class="ov-insp-tabs" role="tablist" aria-label="Inspector sections">
        ${[
          { id: "record", label: "Record View" },
          { id: "evidence", label: "Evidence" },
          { id: "values", label: "Value Inspector" },
          { id: "lineage", label: "Lineage" },
        ].map((t) => `<button type="button" class="ov-insp-tab" role="tab" data-ov-insp-tab="${t.id}" aria-selected="${tab === t.id ? "true" : "false"}">${esc(t.label)}</button>`).join("")}
      </div>
      <div class="ov-insp-body">${bodyHtml}</div>
    `;
  }

  function renderExportHub() {
    const mount = getMount();
    const el = mount ? queryOne("#ov-export-hub", mount) : null;
    if (!el) return;
    el.hidden = !jState.exportOpen;
    if (!jState.exportOpen) return;
    const ec = jState.exportConfig;
    const devices = mergeDeviceOptions();
    const sessions = mergeSessionOptions();
    el.innerHTML = `
      <div class="ov-export-card">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
          <div>
            <h2 style="margin:0;font-size:var(--ov-text-lg);">Export Hub</h2>
            <div class="ov-muted-cell">Export secret-scrubbed ground-truth reports, standalone HTML dossiers, and CASE/UCO JSON-LD provenance bundles.</div>
          </div>
          <div style="display:flex;gap:6px;align-items:center;">
            <span id="ov-export-count" class="ov-pill is-accent">${ec.counting ? "Counting…" : `${ec.matchingCount ?? 0} matching entries`}</span>
            <button type="button" class="ov-btn" data-ov-action="toggle-export">Back to Grid</button>
          </div>
        </div>
        <div class="ov-settings-sec">
          <div class="ov-settings-title">1 · Scope</div>
          <div class="ic-j-scopes" role="radiogroup" aria-label="Export scope">
            ${EXPORT_SCOPES.map((sc) => `
              <button type="button" class="ic-j-scope-card${ec.scope === sc.id ? " is-selected" : ""}" data-ov-exp-scope="${esc(sc.id)}" role="radio" aria-checked="${ec.scope === sc.id ? "true" : "false"}">
                <strong>${esc(sc.title)}</strong>
                <span class="ov-muted-cell" style="font-size:0.7rem;">${esc(sc.desc)}</span>
              </button>
            `).join("")}
          </div>
        </div>
        ${ec.scope === "phone" ? `
          <div class="ov-form-field">
            <label for="ov-exp-phone">Phone</label>
            <select class="ov-select" id="ov-exp-phone">
              <option value="">Choose a phone…</option>
              ${devices.map((d) => `<option value="${esc(d.id)}"${d.id === ec.device_id ? " selected" : ""}>${esc(d.label)}</option>`).join("")}
            </select>
          </div>
        ` : ec.scope === "run" ? `
          <div class="ov-form-field">
            <label for="ov-exp-run">Scenario run</label>
            <select class="ov-select" id="ov-exp-run">
              <option value="">Choose a scenario run…</option>
              ${jState.runs.map((r) => `<option value="${esc(r.id)}"${r.id === ec.scenario_run_id ? " selected" : ""}>${esc(r.scenario_name || r.id)}</option>`).join("")}
            </select>
          </div>
        ` : ec.scope === "session" ? `
          <div class="ov-form-field">
            <label for="ov-exp-session">Recording session</label>
            <select class="ov-select" id="ov-exp-session">
              <option value="">Choose a recording session…</option>
              ${sessions.map((s) => `<option value="${esc(s.id)}"${s.id === ec.session_id ? " selected" : ""}>${esc(s.name || s.id)}</option>`).join("")}
            </select>
          </div>
        ` : ec.scope === "date_range" ? `
          <div class="ov-form-grid">
            <div class="ov-form-field">
              <label for="ov-exp-from">From (local)</label>
              <input class="ov-input" id="ov-exp-from" type="datetime-local" value="${esc(ec.from)}">
            </div>
            <div class="ov-form-field">
              <label for="ov-exp-to">To (local)</label>
              <input class="ov-input" id="ov-exp-to" type="datetime-local" value="${esc(ec.to)}">
            </div>
          </div>
        ` : ""}
        <div class="ov-settings-sec">
          <div class="ov-settings-title">2 · Formats</div>
          <div class="ic-j-formats">
            ${EXPORT_FORMATS.map((fmt) => `
              <label class="ic-j-format-opt">
                <input type="checkbox" data-ov-exp-fmt="${esc(fmt.id)}"${ec.formats.has(fmt.id) ? " checked" : ""}>
                <span><strong>${esc(fmt.label)}</strong><br><span class="ov-muted-cell" style="font-size:0.69rem;">${esc(fmt.desc)}</span></span>
              </label>
            `).join("")}
          </div>
        </div>
        <div class="ov-form-grid">
          <div class="ov-form-field">
            <label for="ov-exp-tz">Display Timezone</label>
            <select class="ov-select" id="ov-exp-tz">${renderTimezoneOptionsHtml(ec.tz_name)}</select>
          </div>
          <div class="ov-form-field" style="justify-content:flex-end;">
            <label class="ov-check-row"><input type="checkbox" id="ov-exp-save-tz"${ec.save_default ? " checked" : ""}> Remember as default display timezone</label>
          </div>
        </div>
        ${ec.error ? `<div class="ov-form-error" role="alert">${esc(ec.error)}</div>` : ""}
        <div style="display:flex;justify-content:flex-end;gap:8px;">
          <button type="button" class="ov-btn" data-ov-action="toggle-export">Cancel</button>
          <button type="button" class="ov-btn ov-btn-primary" id="ov-export-submit" data-ov-action="run-export">Download export</button>
        </div>
      </div>
    `;
    updateExportBadge();
  }

  function closeSettingsPopover() {
    jState.settingsOpen = false;
    overlayNodes.settings?.remove();
    overlayNodes.settings = null;
    renderCtxBar();
  }

  function renderSettingsPopover() {
    if (!jState.settingsOpen) {
      overlayNodes.settings?.remove();
      overlayNodes.settings = null;
      return;
    }
    let pop = overlayNodes.settings;
    if (!pop) {
      pop = document.createElement("div");
      pop.className = "ov-settings-popover";
      pop.setAttribute("role", "dialog");
      pop.setAttribute("aria-label", "View and visual settings");
      pop.addEventListener("click", (e) => {
        const themeBtn = e.target.closest("[data-ov-set-theme]");
        if (themeBtn) {
          jState.prefs.theme = normalizePrefTheme(themeBtn.dataset.ovSetTheme);
          schedulePersistPrefs();
          syncThemeAndDensity();
          renderSettingsPopover();
          return;
        }
        const densBtn = e.target.closest("[data-ov-set-density]");
        if (densBtn) {
          jState.prefs.density = normalizePrefDensity(densBtn.dataset.ovSetDensity);
          schedulePersistPrefs();
          syncThemeAndDensity();
          renderSettingsPopover();
          return;
        }
        if (e.target.closest("[data-ov-close-settings]")) closeSettingsPopover();
      });
      pop.addEventListener("change", (e) => {
        const t = e.target;
        if (t.id === "ov-set-hover") {
          jState.prefs.hover_preview = Boolean(t.checked);
          schedulePersistPrefs();
        } else if (t.id === "ov-set-audit") {
          jState.prefs.show_system_audit = Boolean(t.checked);
          schedulePersistPrefs();
          void loadJournal();
        } else if (t.id === "ov-set-retracted") {
          jState.prefs.show_retracted = Boolean(t.checked);
          schedulePersistPrefs();
          void loadJournal();
        } else if (t.id === "ov-set-tz") {
          const nextTz = setDisplayTimezone(t.value);
          jState.exportConfig.tz_name = nextTz;
          renderAll();
        } else if (t.dataset?.ovColToggle) {
          const cid = t.dataset.ovColToggle;
          if (t.checked) jState.prefs.hidden_columns.delete(cid);
          else if (visibleColumns().length > 1) jState.prefs.hidden_columns.add(cid);
          schedulePersistPrefs();
          renderGrid();
        }
      });
      document.body.append(pop);
      overlayNodes.settings = pop;
    }
    pop.dataset.journalTheme = resolveEffectiveTheme();
    const curTz = getDisplayTimezone();
    pop.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;">
        <strong>View &amp; Visual Settings</strong>
        <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-close-settings="1">×</button>
      </div>
      <div class="ov-settings-sec">
        <div class="ov-settings-title">Theme</div>
        <div class="ov-seg" style="width:100%;">
          ${["auto", "light", "dark"].map((t) => `<button type="button" class="ov-seg-btn" style="flex:1;" data-ov-set-theme="${t}" aria-pressed="${jState.prefs.theme === t ? "true" : "false"}">${t[0].toUpperCase() + t.slice(1)}</button>`).join("")}
        </div>
      </div>
      <div class="ov-settings-sec">
        <div class="ov-settings-title">Row Density</div>
        <div class="ov-seg" style="width:100%;">
          <button type="button" class="ov-seg-btn" style="flex:1;" data-ov-set-density="compact" aria-pressed="${jState.prefs.density === "compact" ? "true" : "false"}">Compact (26px)</button>
          <button type="button" class="ov-seg-btn" style="flex:1;" data-ov-set-density="comfortable" aria-pressed="${jState.prefs.density === "comfortable" ? "true" : "false"}">Comfortable (32px)</button>
        </div>
      </div>
      <div class="ov-settings-sec">
        <div class="ov-settings-title">Display Options</div>
        <label class="ov-check-row"><input type="checkbox" id="ov-set-hover"${jState.prefs.hover_preview ? " checked" : ""}> Hover-to-View Screenshots</label>
        <label class="ov-check-row"><input type="checkbox" id="ov-set-audit"${jState.prefs.show_system_audit ? " checked" : ""}> Show System Audit</label>
        <label class="ov-check-row"><input type="checkbox" id="ov-set-retracted"${jState.prefs.show_retracted ? " checked" : ""}> Show Retracted</label>
      </div>
      <div class="ov-settings-sec">
        <div class="ov-settings-title">Display Timezone</div>
        <select class="ov-select" id="ov-set-tz" style="width:100%;">${renderTimezoneOptionsHtml(curTz)}</select>
      </div>
      <div class="ov-settings-sec">
        <div class="ov-settings-title">Visible Columns</div>
        <div class="ov-col-checklist">
          ${GRID_COLUMNS.map((c) => `<label class="ov-check-row"><input type="checkbox" data-ov-col-toggle="${esc(c.id)}"${!jState.prefs.hidden_columns.has(c.id) ? " checked" : ""}> ${esc(c.label)}</label>`).join("")}
        </div>
      </div>
    `;
  }

  function closeCmdPalette() {
    jState.cmdOpen = false;
    jState.cmdQuery = "";
    jState.cmdActiveIdx = 0;
    overlayNodes.cmd?.remove();
    overlayNodes.cmd = null;
  }

  function buildCmdItems(qRaw) {
    const q = String(qRaw || "").trim().toLowerCase();
    const actions = [
      { id: "bind", section: "Actions", label: "Bind Selected Rows to Session…", hint: `${jState.selectedIds.size} selected`, run: () => openModal({ type: "bind", entryIds: Array.from(jState.selectedIds) }) },
      { id: "sort", section: "Actions", label: "Toggle Physical UTC / Causal Order", hint: jState.prefs.sort_mode, run: () => toggleSortMode() },
      { id: "view-ledger", section: "Views", label: "Switch to Ledger View", run: () => switchViewMode("ledger") },
      { id: "view-runs", section: "Views", label: "Switch to Run-Step Outline", run: () => switchViewMode("runs") },
      { id: "view-apps", section: "Views", label: "Switch to App-Grouped (Hickman) View", run: () => switchViewMode("apps") },
      { id: "manual", section: "Actions", label: "Add Manual Observation…", run: () => openModal({ type: "manual" }) },
      { id: "insp", section: "Layout", label: "Toggle Forensic Inspector", hint: "\\", run: () => toggleInspector() },
      { id: "where", section: "Layout", label: "Toggle WHERE Drawer", hint: "Ctrl+L", run: () => toggleWhereDrawer() },
      { id: "theme", section: "Layout", label: "Toggle Light / Dark Theme", hint: resolveEffectiveTheme(), run: () => { jState.prefs.theme = resolveEffectiveTheme() === "dark" ? "light" : "dark"; schedulePersistPrefs(); syncThemeAndDensity(); } },
      { id: "export", section: "Actions", label: "Open Export Hub…", run: () => { jState.exportOpen = true; renderAll(); void refreshExportCount(); } },
    ];
    const recent = jState.recentQueries.slice(0, 5).map((expr) => ({
      id: `rq:${expr}`,
      section: "Recent WHERE Queries",
      label: expr,
      run: () => { jState.whereOpen = true; jState.exportOpen = false; applyWhereExpression(expr); },
    }));
    const entries = jState.rawEntries.slice(0, 200).map((e) => ({
      id: `ent:${e.id}`,
      section: "Jump to Entry",
      label: `${displayId(e)} · ${effActivity(e)}`,
      hint: e.app_name || e.device_label || "",
      run: () => {
        jState.exportOpen = false;
        jState.focusedEntryId = e.id;
        jState.inspectorOpen = true;
        renderAll();
      },
    }));
    const combined = [...actions, ...recent, ...entries];
    if (!q) return [...actions, ...recent.slice(0, 3), ...entries.slice(0, 5)];
    return combined.filter((item) => item.label.toLowerCase().includes(q) || String(item.hint || "").toLowerCase().includes(q)).slice(0, 24);
  }

  function renderCmdPalette() {
    if (!jState.cmdOpen) {
      closeCmdPalette();
      return;
    }
    let bd = overlayNodes.cmd;
    if (!bd) {
      bd = document.createElement("div");
      bd.className = "ov-cmd-backdrop";
      bd.setAttribute("role", "dialog");
      bd.setAttribute("aria-modal", "true");
      bd.setAttribute("aria-label", "Command palette");
      bd.innerHTML = `
        <div class="ov-cmd-dialog">
          <input class="ov-cmd-input" id="ov-cmd-input" type="search" placeholder="Type a command, WHERE query, or JRN ID…">
          <div class="ov-cmd-list" id="ov-cmd-list"></div>
        </div>
      `;
      bd.addEventListener("click", (e) => {
        if (e.target === bd) { closeCmdPalette(); return; }
        const btn = e.target.closest("[data-ov-cmd-idx]");
        if (btn) {
          const items = buildCmdItems(jState.cmdQuery);
          const item = items[Number(btn.dataset.ovCmdIdx)];
          closeCmdPalette();
          item?.run?.();
        }
      });
      const input = bd.querySelector("#ov-cmd-input");
      input?.addEventListener("input", (e) => {
        jState.cmdQuery = e.target.value || "";
        jState.cmdActiveIdx = 0;
        renderCmdList();
      });
      input?.addEventListener("keydown", (e) => {
        const items = buildCmdItems(jState.cmdQuery);
        if (e.key === "ArrowDown") {
          e.preventDefault();
          jState.cmdActiveIdx = items.length ? (jState.cmdActiveIdx + 1) % items.length : 0;
          renderCmdList();
        } else if (e.key === "ArrowUp") {
          e.preventDefault();
          jState.cmdActiveIdx = items.length ? (jState.cmdActiveIdx - 1 + items.length) % items.length : 0;
          renderCmdList();
        } else if (e.key === "Enter" && items[jState.cmdActiveIdx]) {
          e.preventDefault();
          const chosen = items[jState.cmdActiveIdx];
          closeCmdPalette();
          chosen.run?.();
        } else if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          closeCmdPalette();
        }
      });
      document.body.append(bd);
      overlayNodes.cmd = bd;
      requestAnimationFrame(() => input?.focus());
    }
    bd.dataset.journalTheme = resolveEffectiveTheme();
    renderCmdList();
  }

  function renderCmdList() {
    const list = overlayNodes.cmd?.querySelector("#ov-cmd-list");
    if (!list) return;
    const items = buildCmdItems(jState.cmdQuery);
    if (!items.length) {
      list.innerHTML = `<div class="ov-empty-state" style="padding:18px;">No matching commands or entries.</div>`;
      return;
    }
    let lastSec = "";
    list.innerHTML = items.map((item, idx) => {
      const secHead = item.section !== lastSec ? `<div class="ov-cmd-sec">${esc(item.section)}</div>` : "";
      lastSec = item.section;
      return `${secHead}<button type="button" class="ov-cmd-item${idx === jState.cmdActiveIdx ? " is-active" : ""}" data-ov-cmd-idx="${idx}"><span>${esc(item.label)}</span>${item.hint ? `<span class="ov-kbd">${esc(item.hint)}</span>` : ""}</button>`;
    }).join("");
  }

  function openModal(modal) {
    jState.modal = { error: "", ...modal };
    renderModal();
  }

  function closeModal() {
    jState.modal = null;
    overlayNodes.modal?.remove();
    overlayNodes.modal = null;
  }

  function renderModal() {
    const m = jState.modal;
    if (!m) {
      overlayNodes.modal?.remove();
      overlayNodes.modal = null;
      return;
    }
    let bd = overlayNodes.modal;
    if (!bd) {
      bd = document.createElement("div");
      bd.className = "ov-modal-backdrop";
      bd.setAttribute("role", "dialog");
      bd.setAttribute("aria-modal", "true");
      bd.addEventListener("click", (e) => {
        if (e.target === bd || e.target.closest("[data-ov-modal-close]")) closeModal();
        if (e.target.closest("[data-ov-reload-conflict]")) {
          closeModal();
          void loadJournal();
        }
      });
      document.body.append(bd);
      overlayNodes.modal = bd;
    }
    bd.dataset.journalTheme = resolveEffectiveTheme();
    const devices = mergeDeviceOptions();
    const sessions = mergeSessionOptions();
    let title = "";
    let body = "";
    let submitLabel = "Save";

    if (m.type === "manual") {
      title = "Add Manual Observation";
      submitLabel = "Save entry";
      const nowLocal = toLocalDatetimeInput();
      const defApp = jState.filters.app_id ? (mergeAppOptions().find((a) => a.id === jState.filters.app_id)?.name || jState.filters.app_id) : "";
      const defSess = jState.filters.session_id || resolveActiveSession()?.id || "";
      body = `
        <div class="ov-form-grid">
          <div class="ov-form-field is-full">
            <label for="ov-m-activity">Activity description *</label>
            <input class="ov-input" id="ov-m-activity" name="activity" required maxlength="400" placeholder="e.g. Verified inbound WhatsApp voice note received">
          </div>
          <div class="ov-form-field">
            <label for="ov-m-origin">Origin</label>
            <select class="ov-select" id="ov-m-origin" name="origin_choice">
              <option value="manual_observation">Manual Observation</option>
              <option value="environmental">Environmental</option>
            </select>
          </div>
          <div class="ov-form-field">
            <label for="ov-m-dir">Data Direction</label>
            <select class="ov-select" id="ov-m-dir" name="data_direction">
              ${Object.entries(DIRECTIONS).map(([k, d]) => `<option value="${k}">${esc(d.arrow)} ${esc(d.label)}</option>`).join("")}
            </select>
          </div>
          <div class="ov-form-field">
            <label for="ov-m-dev">Device</label>
            <select class="ov-select" id="ov-m-dev" name="device_id">
              <option value="">Unassigned</option>
              ${devices.map((d) => `<option value="${esc(d.id)}"${d.id === jState.filters.device_id ? " selected" : ""}>${esc(d.label)}</option>`).join("")}
            </select>
          </div>
          <div class="ov-form-field">
            <label for="ov-m-app">App</label>
            <input class="ov-input" id="ov-m-app" name="app_name" value="${esc(defApp)}" placeholder="WhatsApp, Signal, Chrome…">
          </div>
          <div class="ov-form-field">
            <label for="ov-m-sess">Session</label>
            <select class="ov-select" id="ov-m-sess" name="session_id">
              <option value="">None / active session</option>
              ${sessions.map((s) => `<option value="${esc(s.id)}"${s.id === defSess ? " selected" : ""}>${esc(s.name || s.id)}</option>`).join("")}
            </select>
          </div>
          <div class="ov-form-field">
            <label for="ov-m-out">Outcome</label>
            <select class="ov-select" id="ov-m-out" name="practitioner_outcome">
              ${["unreviewed", "confirmed", "partial", "failed", "unable_to_confirm"].map((k) => `<option value="${k}">${esc(OUTCOME_LABELS[k])}</option>`).join("")}
            </select>
          </div>
          <div class="ov-form-field">
            <label for="ov-m-art">Expected Artefact</label>
            <input class="ov-input" id="ov-m-art" name="expected_artifact" placeholder="msgstore.db row, media file, SQLite entry…">
          </div>
          <div class="ov-form-field">
            <label for="ov-m-media">Media Descriptor</label>
            <input class="ov-input" id="ov-m-media" name="media_descriptor" placeholder="Voice note 14s opus, JPEG 2.1 MB…">
          </div>
          <div class="ov-form-field">
            <label for="ov-m-start">Started at (local)</label>
            <input class="ov-input" id="ov-m-start" name="started_at" type="datetime-local" value="${esc(nowLocal)}">
          </div>
          <div class="ov-form-field">
            <label for="ov-m-end">Finished at (local)</label>
            <input class="ov-input" id="ov-m-end" name="finished_at" type="datetime-local" value="${esc(nowLocal)}">
          </div>
          <div class="ov-form-field is-full">
            <label for="ov-m-note">Notes / observations</label>
            <textarea class="ov-textarea" id="ov-m-note" name="note" maxlength="4000" placeholder="Record factual observations from the handset(s)…"></textarea>
          </div>
        </div>
      `;
    } else if (m.type === "amend") {
      const entry = findEntryById(m.entryId);
      title = `Amend ${entry ? displayId(entry) : "Entry"}`;
      submitLabel = "Append amendment";
      body = `
        <div class="ov-muted-cell">Originals are never overwritten. Submitting appends revision r${entry ? latestRevisionOf(entry) + 1 : 2}.</div>
        <div class="ov-form-grid">
          <div class="ov-form-field is-full">
            <label for="ov-am-reason">Amendment reason *</label>
            <input class="ov-input" id="ov-am-reason" name="reason" required placeholder="Why is this revision being appended?">
          </div>
          <div class="ov-form-field is-full">
            <label for="ov-am-act">Activity label</label>
            <input class="ov-input" id="ov-am-act" name="activity" value="${esc(entry ? effActivity(entry) : "")}">
          </div>
          <div class="ov-form-field">
            <label for="ov-am-out">Practitioner outcome</label>
            <select class="ov-select" id="ov-am-out" name="practitioner_outcome">
              ${["unreviewed", "confirmed", "partial", "failed", "unable_to_confirm"].map((k) => `<option value="${k}"${entry && effOutcome(entry) === k ? " selected" : ""}>${esc(OUTCOME_LABELS[k])}</option>`).join("")}
            </select>
          </div>
          <div class="ov-form-field">
            <label for="ov-am-art">Expected artefact</label>
            <input class="ov-input" id="ov-am-art" name="expected_artifact" value="${esc(entry ? effExpectedArtifact(entry) : "")}">
          </div>
          <div class="ov-form-field is-full">
            <label for="ov-am-note">Note</label>
            <textarea class="ov-textarea" id="ov-am-note" name="note">${esc(entry ? effNote(entry) : "")}</textarea>
          </div>
        </div>
        ${m.conflict ? `<button type="button" class="ov-btn" data-ov-reload-conflict="1">Reload latest revision</button>` : ""}
      `;
    } else if (m.type === "retract") {
      const entry = findEntryById(m.entryId);
      title = `Retract ${entry ? displayId(entry) : "Entry"}`;
      submitLabel = "Append retraction tombstone";
      body = `
        <div class="ov-muted-cell">Soft-tombstones this entry while preserving the original record and SHA-256 chain intact.</div>
        <div class="ov-form-field">
          <label for="ov-ret-reason">Mandatory retraction reason *</label>
          <textarea class="ov-textarea" id="ov-ret-reason" name="reason" required placeholder="State clearly why this entry is retracted…"></textarea>
        </div>
      `;
    } else if (m.type === "bind") {
      const ids = Array.isArray(m.entryIds) ? m.entryIds : [];
      title = `Bind ${ids.length} ${ids.length === 1 ? "entry" : "entries"} to Session`;
      submitLabel = "Bind entries";
      body = `
        <div class="ov-muted-cell">Appends session-binding revisions for the selected entries (originals preserved).</div>
        <div class="ov-form-field">
          <label for="ov-bind-sess">Target session</label>
          <select class="ov-select" id="ov-bind-sess" name="session_id">
            <option value="">(Unbind from session)</option>
            ${sessions.map((s) => `<option value="${esc(s.id)}">${esc(s.name || s.id)}${s.status === "recording" ? " (live)" : ""}</option>`).join("")}
          </select>
        </div>
        <div class="ov-form-field">
          <label for="ov-bind-reason">Reason (optional)</label>
          <input class="ov-input" id="ov-bind-reason" name="reason" placeholder="Retroactive association note…">
        </div>
      `;
    } else if (m.type === "session-new") {
      title = "Start Recording Session";
      submitLabel = "Start session";
      body = `
        <div class="ov-form-grid">
          <div class="ov-form-field is-full">
            <label for="ov-sn-name">Session name *</label>
            <input class="ov-input" id="ov-sn-name" name="name" required placeholder="e.g. Case 2026-04 — WhatsApp media capture">
          </div>
          <div class="ov-form-field is-full">
            <label for="ov-sn-purpose">GTD Dataset Purpose</label>
            <select class="ov-select" id="ov-sn-purpose" name="dataset_purpose">
              ${DATASET_PURPOSES.map((p) => `<option value="${esc(p.value)}">${esc(p.label)} — ${esc(p.desc)}</option>`).join("")}
            </select>
          </div>
        </div>
      `;
    } else if (m.type === "session-gtd") {
      const sess = sessions.find((s) => s.id === m.sessionId);
      const env = sess?.environment_snapshot && typeof sess.environment_snapshot === "object" ? sess.environment_snapshot : {};
      title = `GTD Header · ${sess?.name || m.sessionId}`;
      submitLabel = "Update GTD header";
      body = `
        <div class="ov-form-grid">
          <div class="ov-form-field is-full">
            <label for="ov-gtd-purpose">Dataset Purpose</label>
            <select class="ov-select" id="ov-gtd-purpose" name="dataset_purpose">
              ${DATASET_PURPOSES.map((p) => `<option value="${esc(p.value)}"${sess?.dataset_purpose === p.value ? " selected" : ""}>${esc(p.label)} — ${esc(p.desc)}</option>`).join("")}
            </select>
          </div>
          <div class="ov-form-field is-full">
            <label for="ov-gtd-env">Environment Snapshot (JSON)</label>
            <textarea class="ov-textarea" id="ov-gtd-env" name="environment_snapshot" style="font-family:var(--ov-font-mono);min-height:110px;">${esc(JSON.stringify(env, null, 2))}</textarea>
          </div>
        </div>
      `;
    } else if (m.type === "link") {
      const entry = findEntryById(m.entryId);
      const candidates = jState.rawEntries.filter((e) => rootIdOf(e) !== rootIdOf(entry));
      title = `Link causal relationship from ${entry ? displayId(entry) : "entry"}`;
      submitLabel = "Create link";
      body = `
        <div class="ov-form-grid">
          <div class="ov-form-field">
            <label for="ov-lnk-type">Relation type</label>
            <select class="ov-select" id="ov-lnk-type" name="relation_type">
              ${RELATION_TYPES.map((rt) => `<option value="${esc(rt)}">${esc(rt)}</option>`).join("")}
            </select>
          </div>
          <div class="ov-form-field">
            <label for="ov-lnk-target">Target entry</label>
            <select class="ov-select" id="ov-lnk-target" name="to_entry_id" required>
              <option value="">Choose target…</option>
              ${candidates.map((c) => `<option value="${esc(rootIdOf(c))}">${esc(displayId(c))} · ${esc(effActivity(c).slice(0, 48))}</option>`).join("")}
            </select>
          </div>
          <div class="ov-form-field is-full">
            <label for="ov-lnk-note">Note (optional)</label>
            <input class="ov-input" id="ov-lnk-note" name="note" placeholder="Why these events are linked…">
          </div>
        </div>
      `;
    } else if (m.type === "save-preset") {
      title = "Save WHERE Preset";
      submitLabel = "Save preset";
      body = `
        <div class="ov-form-field">
          <label for="ov-sp-name">Preset name *</label>
          <input class="ov-input" id="ov-sp-name" name="name" required placeholder="e.g. Failed WhatsApp actions">
        </div>
        <div class="ov-form-field">
          <label for="ov-sp-expr">WHERE expression</label>
          <textarea class="ov-textarea" id="ov-sp-expr" name="where_clause" readonly>${esc(m.whereClause || "")}</textarea>
        </div>
      `;
    }

    bd.innerHTML = `
      <form class="ov-modal" id="ov-modal-form">
        <div class="ov-modal-head">
          <h2>${esc(title)}</h2>
          <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-modal-close="1" aria-label="Close">×</button>
        </div>
        <div class="ov-modal-body">
          ${body}
          ${m.error ? `<div class="ov-form-error" role="alert">${esc(m.error)}</div>` : ""}
        </div>
        <div class="ov-modal-foot">
          <button type="button" class="ov-btn" data-ov-modal-close="1">Cancel</button>
          <button type="submit" class="ov-btn ${m.type === "retract" ? "ov-btn-danger" : "ov-btn-primary"}" id="ov-modal-submit">${esc(submitLabel)}</button>
        </div>
      </form>
    `;
    bd.querySelector("#ov-modal-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      void handleModalSubmit(new FormData(e.currentTarget));
    });
    requestAnimationFrame(() => bd.querySelector("input:not([readonly]), textarea:not([readonly]), select")?.focus());
  }

  async function handleModalSubmit(fd) {
    const m = jState.modal;
    if (!m) return;
    const btn = overlayNodes.modal?.querySelector("#ov-modal-submit");
    if (btn) btn.disabled = true;
    try {
      if (m.type === "manual") {
        const activity = String(fd.get("activity") || "").trim();
        if (!activity) throw new Error("Enter an activity description.");
        const originChoice = String(fd.get("origin_choice") || "manual_observation");
        const deviceId = String(fd.get("device_id") || "").trim();
        const dev = mergeDeviceOptions().find((d) => d.id === deviceId);
        const params = originChoice === "environmental" ? { observation_subtype: "environmental" } : {};
        await api("journal/manual", {
          activity,
          device_id: deviceId,
          device_label: dev?.label || "",
          app_name: String(fd.get("app_name") || "").trim(),
          data_direction: String(fd.get("data_direction") || "local"),
          session_id: String(fd.get("session_id") || "").trim(),
          practitioner_outcome: String(fd.get("practitioner_outcome") || "unreviewed"),
          expected_artifact: String(fd.get("expected_artifact") || "").trim(),
          media_descriptor: String(fd.get("media_descriptor") || "").trim(),
          started_at: datetimeLocalToIso(fd.get("started_at")) || new Date().toISOString(),
          finished_at: datetimeLocalToIso(fd.get("finished_at")) || datetimeLocalToIso(fd.get("started_at")) || new Date().toISOString(),
          note: String(fd.get("note") || "").trim(),
          origin_class: "manual_observation",
          parameters: params,
        });
        notify("Manual observation recorded.");
        closeModal();
        await loadJournal();
      } else if (m.type === "amend") {
        const entry = findEntryById(m.entryId);
        if (!entry) throw new Error("Entry not found.");
        const reason = String(fd.get("reason") || "").trim();
        if (!reason) throw new Error("Provide a reason for this amendment.");
        await api(`journal/entries/${encodeURIComponent(rootIdOf(entry))}/amend`, {
          reason,
          activity: String(fd.get("activity") || "").trim(),
          practitioner_outcome: String(fd.get("practitioner_outcome") || "unreviewed"),
          expected_artifact: String(fd.get("expected_artifact") || "").trim(),
          note: String(fd.get("note") || "").trim(),
          expected_revision: latestRevisionOf(entry),
        });
        notify(`Appended amendment to ${displayId(entry)}.`);
        closeModal();
        await loadJournal();
      } else if (m.type === "retract") {
        const entry = findEntryById(m.entryId);
        if (!entry) throw new Error("Entry not found.");
        const reason = String(fd.get("reason") || "").trim();
        if (!reason) throw new Error("Provide a mandatory retraction reason.");
        await api(`journal/entries/${encodeURIComponent(rootIdOf(entry))}/retract`, {
          reason,
          expected_revision: latestRevisionOf(entry),
        });
        notify(`Retracted ${displayId(entry)} (tombstone appended).`);
        closeModal();
        await loadJournal();
      } else if (m.type === "bind") {
        if (!m.entryIds?.length) throw new Error("Select at least one journal entry.");
        await api("journal/bind-session", {
          entry_ids: m.entryIds,
          session_id: String(fd.get("session_id") || "").trim(),
          reason: String(fd.get("reason") || "").trim(),
        });
        notify(`Updated session binding for ${m.entryIds.length} ${m.entryIds.length === 1 ? "entry" : "entries"}.`);
        closeModal();
        await Promise.all([loadJournal(), loadSessions()]);
      } else if (m.type === "session-new") {
        await startRecordingSession(fd.get("name"), fd.get("dataset_purpose"));
        closeModal();
      } else if (m.type === "session-gtd") {
        let envObj = {};
        const rawEnv = String(fd.get("environment_snapshot") || "").trim();
        if (rawEnv) {
          envObj = JSON.parse(rawEnv);
          if (!envObj || typeof envObj !== "object" || Array.isArray(envObj)) {
            throw new Error("Environment snapshot must be a JSON object.");
          }
        }
        await api(`journal/sessions/${encodeURIComponent(m.sessionId)}/gtd`, {
          dataset_purpose: String(fd.get("dataset_purpose") || "actions_exploratory"),
          environment_snapshot: envObj,
        });
        notify("Updated session GTD header.");
        closeModal();
        await loadSessions();
      } else if (m.type === "link") {
        const entry = findEntryById(m.entryId);
        const targetId = String(fd.get("to_entry_id") || "").trim();
        if (!entry || !targetId) throw new Error("Choose a target entry.");
        await api(`journal/entries/${encodeURIComponent(rootIdOf(entry))}/link`, {
          to_entry_id: targetId,
          relation_type: String(fd.get("relation_type") || "precedes"),
          note: String(fd.get("note") || "").trim(),
        });
        notify("Causal link created.");
        closeModal();
        await loadJournal();
      } else if (m.type === "save-preset") {
        const name = String(fd.get("name") || "").trim();
        if (!name) throw new Error("Enter a preset name.");
        const payload = {
          name,
          where_clause: String(m.whereClause || ""),
          record_scope: jState.prefs.record_scope,
          sort_spec: [{ col: "started_at", dir: "desc" }],
        };
        try {
          await persistSavedFilter(api, payload);
        } catch {
          await api("journal/saved-filters", payload);
        }
        notify(`Saved preset "${name}".`);
        closeModal();
        await loadFilterMetadata();
      }
    } catch (err) {
      jState.modal = { ...jState.modal, error: err?.message || "Action failed.", conflict: err?.status === 409 };
      renderModal();
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function switchViewMode(mode) {
    if (!["ledger", "runs", "apps"].includes(mode)) return;
    jState.viewMode = mode;
    jState.exportOpen = false;
    renderAll();
    announce(`Switched to ${mode === "runs" ? "Run-Step Outline" : mode === "apps" ? "App-Grouped view" : "Chronological Ledger"}.`);
  }

  function toggleSortMode() {
    jState.prefs.sort_mode = jState.prefs.sort_mode === "causal" ? "physical" : "causal";
    schedulePersistPrefs();
    void loadJournal();
    announce(`Ordering set to ${jState.prefs.sort_mode === "causal" ? "Causal topological" : "Physical UTC"}.`);
  }

  function toggleInspector() {
    jState.inspectorOpen = !jState.inspectorOpen;
    schedulePersistPrefs();
    renderShellVisibility();
    renderToolbar();
    renderInspector();
  }

  function toggleWhereDrawer() {
    jState.whereOpen = !jState.whereOpen;
    if (jState.whereOpen) jState.exportOpen = false;
    renderShellVisibility();
    renderToolbar();
    renderWhereDrawer();
    if (jState.whereOpen) {
      requestAnimationFrame(() => getMount()?.querySelector("#ov-where-input")?.focus());
    }
  }

  function moveGridFocus(delta) {
    if (!jState.entries.length) return;
    const curIdx = jState.entries.findIndex((e) => e.id === jState.focusedEntryId);
    const nextIdx = curIdx < 0 ? 0 : Math.max(0, Math.min(jState.entries.length - 1, curIdx + delta));
    const nextEntry = jState.entries[nextIdx];
    if (!nextEntry) return;
    jState.focusedEntryId = nextEntry.id;
    renderGrid();
    renderInspector();
    const rowEl = getMount()?.querySelector(`[data-ov-row="${CSS.escape(nextEntry.id)}"]`);
    if (rowEl) {
      rowEl.focus({ preventScroll: false });
      rowEl.scrollIntoView({ block: "nearest" });
    }
  }

  function bindShellEvents(mount) {
    mount.addEventListener("click", (e) => {
      const target = e.target;
      if (jState.settingsOpen && !target.closest('[data-ov-action="toggle-settings"], [data-ov-action="cycle-tz"]')) {
        closeSettingsPopover();
      }

      const actionBtn = target.closest("[data-ov-action]");
      if (actionBtn) {
        const act = actionBtn.dataset.ovAction;
        if (act === "open-manual") openModal({ type: "manual" });
        else if (act === "start-session") openModal({ type: "session-new" });
        else if (act === "stop-session") {
          const live = resolveActiveSession();
          if (live) void stopRecordingSession(live.id, live.name);
        } else if (act === "toggle-export") {
          jState.exportOpen = !jState.exportOpen;
          renderAll();
          if (jState.exportOpen) void refreshExportCount();
        } else if (act === "toggle-settings" || act === "cycle-tz") {
          jState.settingsOpen = !jState.settingsOpen;
          renderCtxBar();
          renderSettingsPopover();
        } else if (act === "toggle-where") {
          toggleWhereDrawer();
        } else if (act === "toggle-tree") {
          jState.treeOpen = !jState.treeOpen;
          renderShellVisibility();
          renderToolbar();
          renderTree();
        } else if (act === "toggle-inspector") {
          toggleInspector();
        } else if (act === "toggle-sort") {
          toggleSortMode();
        } else if (act === "where-apply") {
          const expr = queryOne("#ov-where-input", mount)?.value || "";
          applyWhereExpression(expr);
        } else if (act === "where-clear") {
          jState.whereText = "";
          jState.whereApplied = "";
          jState.whereError = null;
          jState.filters.clockSkewOnly = false;
          schedulePersistPrefs();
          void loadJournal();
        } else if (act === "where-save") {
          const expr = (queryOne("#ov-where-input", mount)?.value || jState.whereText || "").trim();
          if (!expr) { notify("Enter a WHERE expression first.", true); return; }
          openModal({ type: "save-preset", whereClause: expr });
        } else if (act === "filter-skew") {
          jState.filters.clockSkewOnly = !jState.filters.clockSkewOnly;
          applyClientFilters();
          renderAll();
        } else if (act === "open-bind") {
          if (jState.selectedIds.size) openModal({ type: "bind", entryIds: Array.from(jState.selectedIds) });
        } else if (act === "open-bind-single") {
          if (jState.focusedEntryId) openModal({ type: "bind", entryIds: [jState.focusedEntryId] });
        } else if (act === "open-amend") {
          if (jState.focusedEntryId) openModal({ type: "amend", entryId: jState.focusedEntryId });
        } else if (act === "open-retract") {
          if (jState.focusedEntryId) openModal({ type: "retract", entryId: jState.focusedEntryId });
        } else if (act === "open-link") {
          if (jState.focusedEntryId) openModal({ type: "link", entryId: jState.focusedEntryId });
        } else if (act === "export-selected") {
          jState.exportConfig.scope = "selected";
          jState.exportOpen = true;
          renderAll();
          void refreshExportCount();
        } else if (act === "run-export") {
          void runExportDownload();
        } else if (act === "refresh") {
          void refresh();
        } else if (act === "clear-all-filters") {
          jState.filters = { device_id: "", app_id: "", session_id: "", scenario_run_id: "", outcome: "", search: "", triage: "", clockSkewOnly: false };
          jState.whereText = "";
          jState.whereApplied = "";
          jState.whereError = null;
          void loadJournal();
        }
        return;
      }

      const triageBtn = target.closest("[data-ov-triage]");
      if (triageBtn) {
        const key = triageBtn.dataset.ovTriage;
        jState.filters.triage = (key === "total" || jState.filters.triage === key) ? "" : key;
        applyClientFilters();
        renderTriageStrip();
        renderGrid();
        renderStatusBar();
        announce(`Triage filter: ${jState.filters.triage || "All"} (${jState.entries.length} entries).`);
        return;
      }

      const viewBtn = target.closest("[data-ov-view]");
      if (viewBtn) {
        switchViewMode(viewBtn.dataset.ovView);
        return;
      }

      const delFilter = target.closest("[data-ov-del-filter]");
      if (delFilter) {
        const fid = delFilter.dataset.ovDelFilter;
        void (async () => {
          try {
            const nextList = await removeSavedFilter(api, fid, { token: state?.config?.token || "" });
            jState.savedFilters = Array.isArray(nextList) ? nextList : [];
            renderWhereDrawer();
            notify("Removed saved filter.");
          } catch (err) {
            notify(err?.message || "Could not remove saved filter.", true);
          }
        })();
        return;
      }

      const presetBtn = target.closest("[data-ov-preset]");
      if (presetBtn) {
        applyWhereExpression(presetBtn.dataset.ovPreset || "");
        return;
      }

      if (target.closest("[data-ov-tree-all]")) {
        jState.filters.session_id = "";
        jState.filters.scenario_run_id = "";
        applyClientFilters();
        renderAll();
        return;
      }
      const treeSess = target.closest("[data-ov-tree-session]");
      if (treeSess) {
        jState.filters.session_id = treeSess.dataset.ovTreeSession || "";
        jState.filters.scenario_run_id = "";
        applyClientFilters();
        renderAll();
        return;
      }
      const treeRun = target.closest("[data-ov-tree-run]");
      if (treeRun) {
        const rid = treeRun.dataset.ovTreeRun || "";
        jState.filters.scenario_run_id = rid;
        jState.selectedRunId = rid;
        jState.filters.session_id = "";
        applyClientFilters();
        renderAll();
        return;
      }
      const gtdBtn = target.closest("[data-ov-gtd-session]");
      if (gtdBtn) {
        openModal({ type: "session-gtd", sessionId: gtdBtn.dataset.ovGtdSession });
        return;
      }

      const filterSess = target.closest("[data-ov-filter-session]");
      if (filterSess) {
        jState.filters.session_id = filterSess.dataset.ovFilterSession || "";
        jState.filters.scenario_run_id = "";
        applyClientFilters();
        renderAll();
        return;
      }
      const filterRun = target.closest("[data-ov-filter-run]");
      if (filterRun) {
        const rid = filterRun.dataset.ovFilterRun || "";
        jState.filters.scenario_run_id = rid;
        jState.selectedRunId = rid;
        jState.filters.session_id = "";
        applyClientFilters();
        renderAll();
        return;
      }

      const dupBtn = target.closest("[data-ov-dup-run]");
      if (dupBtn) {
        duplicateRunToBuild(dupBtn.dataset.ovDupRun);
        return;
      }

      const grpBtn = target.closest("[data-ov-toggle-group]");
      if (grpBtn) {
        const gk = grpBtn.dataset.ovToggleGroup;
        if (jState.collapsedGroups.has(gk)) jState.collapsedGroups.delete(gk);
        else jState.collapsedGroups.add(gk);
        renderGrid();
        return;
      }

      const outBtn = target.closest("[data-ov-outcome]");
      if (outBtn) {
        e.stopPropagation();
        void handleQuickOutcome(outBtn.dataset.ovEntry, outBtn.dataset.ovOutcome);
        return;
      }

      const inspOut = target.closest("[data-ov-insp-out]");
      if (inspOut) {
        const hidden = queryOne("#ov-insp-out-val", mount);
        if (hidden) hidden.value = inspOut.dataset.ovInspOut;
        for (const b of queryAll("[data-ov-insp-out]", mount)) {
          b.setAttribute("aria-pressed", b === inspOut ? "true" : "false");
        }
        return;
      }

      const inspTab = target.closest("[data-ov-insp-tab]");
      if (inspTab) {
        jState.inspectorTab = inspTab.dataset.ovInspTab;
        schedulePersistPrefs();
        renderInspector();
        return;
      }

      const verifyBtn = target.closest("[data-ov-verify-path]");
      if (verifyBtn) {
        void verifyEvidence(verifyBtn.dataset.ovVerifyPath, verifyBtn.dataset.ovVerifySha || "");
        return;
      }

      const snipBtn = target.closest("[data-ov-snippet-path]");
      if (snipBtn) {
        void loadSnippet(snipBtn.dataset.ovSnippetPath);
        return;
      }

      if (target.closest("[data-ov-copy-json]")) {
        const txt = queryOne("#ov-insp-json", mount)?.textContent || "";
        navigator.clipboard?.writeText?.(txt).then(() => notify("Copied JSON payload.")).catch(() => notify("Clipboard unavailable.", true));
        return;
      }

      const expScope = target.closest("[data-ov-exp-scope]");
      if (expScope) {
        jState.exportConfig.scope = expScope.dataset.ovExpScope;
        jState.exportConfig.error = "";
        renderExportHub();
        void refreshExportCount();
        return;
      }

      if (target.closest("[data-j-ev-chip]")) {
        // Delegate to F1 evidence viewer; call openLightbox only if viewer did not already handle click
        return;
      }

      if (target.closest("[data-ov-chk]")) return;

      const row = target.closest("[data-ov-row]");
      if (row) {
        jState.focusedEntryId = row.dataset.ovRow;
        if (!jState.inspectorOpen) jState.inspectorOpen = true;
        renderGrid();
        renderInspector();
        renderShellVisibility();
      }
    });

    mount.addEventListener("change", (e) => {
      const t = e.target;
      if (t.id === "ov-flt-device") {
        jState.filters.device_id = t.value || "";
        jState.exportConfig.device_id = t.value || "";
        applyClientFilters();
        renderAll();
      } else if (t.id === "ov-flt-app") {
        jState.filters.app_id = t.value || "";
        applyClientFilters();
        renderAll();
      } else if (t.id === "ov-flt-sessrun") {
        const v = t.value || "";
        if (v.startsWith("sess:")) {
          jState.filters.session_id = v.slice(5);
          jState.filters.scenario_run_id = "";
        } else if (v.startsWith("run:")) {
          jState.filters.scenario_run_id = v.slice(4);
          jState.selectedRunId = v.slice(4);
          jState.filters.session_id = "";
        } else {
          jState.filters.session_id = "";
          jState.filters.scenario_run_id = "";
        }
        applyClientFilters();
        renderAll();
      } else if (t.id === "ov-flt-outcome") {
        jState.filters.outcome = t.value || "";
        applyClientFilters();
        renderAll();
      } else if (t.id === "ov-flt-scope") {
        jState.prefs.record_scope = t.value || "effective_only";
        schedulePersistPrefs();
        void loadJournal();
      } else if (t.id === "ov-chk-all") {
        if (t.checked) {
          for (const ent of jState.entries) jState.selectedIds.add(ent.id);
        } else {
          for (const ent of jState.entries) jState.selectedIds.delete(ent.id);
        }
        renderGrid();
        renderTree();
        renderStatusBar();
      } else if (t.dataset?.ovChk) {
        const id = t.dataset.ovChk;
        if (t.checked) jState.selectedIds.add(id);
        else jState.selectedIds.delete(id);
        renderGrid();
        renderTree();
        renderStatusBar();
      } else if (t.id === "ov-exp-phone") {
        jState.exportConfig.device_id = t.value || "";
        void refreshExportCount();
      } else if (t.id === "ov-exp-run") {
        jState.exportConfig.scenario_run_id = t.value || "";
        void refreshExportCount();
      } else if (t.id === "ov-exp-session") {
        jState.exportConfig.session_id = t.value || "";
        void refreshExportCount();
      } else if (t.id === "ov-exp-from") {
        jState.exportConfig.from = t.value || "";
        void refreshExportCount();
      } else if (t.id === "ov-exp-to") {
        jState.exportConfig.to = t.value || "";
        void refreshExportCount();
      } else if (t.id === "ov-exp-tz") {
        jState.exportConfig.tz_name = t.value || getDisplayTimezone();
      } else if (t.id === "ov-exp-save-tz") {
        jState.exportConfig.save_default = Boolean(t.checked);
      } else if (t.dataset?.ovExpFmt) {
        const fid = t.dataset.ovExpFmt;
        if (t.checked) jState.exportConfig.formats.add(fid);
        else jState.exportConfig.formats.delete(fid);
        updateExportBadge();
      }
    });

    mount.addEventListener("input", (e) => {
      if (e.target.id === "ov-flt-search") {
        jState.filters.search = e.target.value || "";
        clearTimeout(searchTimer);
        searchTimer = setTimeout(() => {
          applyClientFilters();
          renderGrid();
          renderStatusBar();
          announce(`${jState.entries.length} entries match search.`);
        }, 140);
      }
    });

    mount.addEventListener("submit", (e) => {
      const form = e.target.closest("#ov-insp-review-form");
      if (form) {
        e.preventDefault();
        const fd = new FormData(form);
        void handleQuickOutcome(form.dataset.ovEntry, String(fd.get("outcome") || "unreviewed"), String(fd.get("note") || "").trim());
      }
    });

    mount.addEventListener("keydown", (e) => {
      if (e.target.id === "ov-where-input" && e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        applyWhereExpression(e.target.value || "");
      }
    });
  }

  function bindGlobalKeys() {
    if (keyListenerBound || typeof document === "undefined") return;
    keyListenerBound = true;
    document.addEventListener("keydown", (e) => {
      if (!isVisible()) return;

      const mod = e.ctrlKey || e.metaKey;
      const lower = String(e.key || "").toLowerCase();

      if (mod && lower === "k") {
        e.preventDefault();
        jState.cmdOpen = !jState.cmdOpen;
        jState.cmdQuery = "";
        jState.cmdActiveIdx = 0;
        renderCmdPalette();
        return;
      }
      if (mod && lower === "l") {
        e.preventDefault();
        toggleWhereDrawer();
        return;
      }

      if (e.key === "Escape") {
        if (evidenceViewer?.isLightboxOpen?.() || document.querySelector(".ov-lightbox-backdrop:not([hidden])")) {
          return; // Let evidence viewer handle its own Escape
        }
        if (jState.cmdOpen) { e.preventDefault(); closeCmdPalette(); return; }
        if (jState.modal) { e.preventDefault(); closeModal(); return; }
        if (jState.settingsOpen) { e.preventDefault(); closeSettingsPopover(); return; }
        if (jState.exportOpen) { e.preventDefault(); jState.exportOpen = false; renderAll(); return; }
        if (jState.whereOpen) { e.preventDefault(); toggleWhereDrawer(); return; }
        return;
      }

      if (jState.cmdOpen || jState.modal || jState.exportOpen || evidenceViewer?.isLightboxOpen?.()) return;
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (isEditableTarget(e.target)) return;

      if (e.key === "\\") {
        e.preventDefault();
        toggleInspector();
        return;
      }
      if (e.key === "ArrowDown" || e.key === "j") {
        e.preventDefault();
        moveGridFocus(1);
        return;
      }
      if (e.key === "ArrowUp" || e.key === "k") {
        e.preventDefault();
        moveGridFocus(-1);
        return;
      }
      if (e.key === " ") {
        if (e.target.closest?.("button, a, summary, [role='button'], [data-j-ev-chip]")) return;
        if (!jState.focusedEntryId) return;
        e.preventDefault();
        if (jState.selectedIds.has(jState.focusedEntryId)) jState.selectedIds.delete(jState.focusedEntryId);
        else jState.selectedIds.add(jState.focusedEntryId);
        renderGrid();
        renderTree();
        renderStatusBar();
        return;
      }
      if (e.key === "Enter") {
        if (e.target.closest?.("button, a, summary, [role='button'], [data-j-ev-chip]")) return;
        if (!jState.focusedEntryId) return;
        e.preventDefault();
        jState.inspectorOpen = true;
        renderShellVisibility();
        renderInspector();
        return;
      }
      if (e.key === "F2") {
        if (!jState.focusedEntryId) return;
        e.preventDefault();
        const rowEl = getMount()?.querySelector(`[data-ov-row="${CSS.escape(jState.focusedEntryId)}"]`);
        rowEl?.querySelector("[data-ov-outcome]")?.focus();
      }
    });
  }

  function syncChrome() {
    const mount = getMount();
    if (!mount) return;
    if (!shellBuilt) ensureShell();
    syncThemeAndDensity();
    renderCtxBar();
  }

  async function open(opts = {}) {
    const mount = ensureShell();
    if (!mount) return;
    mount.hidden = false;
    mount.dataset.journalOpen = "true";
    syncThemeAndDensity();

    if (opts.deviceId) {
      jState.filters.device_id = opts.deviceId;
      jState.exportConfig.device_id = opts.deviceId;
    }
    if (opts.sessionId) {
      jState.filters.session_id = opts.sessionId;
      jState.exportConfig.session_id = opts.sessionId;
    }
    if (opts.runId) {
      jState.selectedRunId = opts.runId;
      jState.filters.scenario_run_id = opts.runId;
      jState.exportConfig.scenario_run_id = opts.runId;
    }

    const tab = opts.tab || "timeline";
    if (tab === "runs") {
      jState.exportOpen = false;
      jState.viewMode = "runs";
      jState.treeOpen = true;
      jState.inspectorOpen = true;
    } else if (tab === "sessions") {
      jState.exportOpen = false;
      jState.treeOpen = true;
    } else if (tab === "export") {
      jState.exportOpen = true;
    } else {
      jState.exportOpen = false;
      jState.viewMode = "ledger";
    }

    renderAll();
    await loadWorkspacePrefs();
    if (tab === "runs") jState.inspectorOpen = true;
    await Promise.all([refresh(), loadFilterMetadata()]);

    if (tab === "runs" && opts.nodeId) {
      const target = jState.rawEntries.find((e) =>
        (!opts.runId || e.scenario_run_id === opts.runId) && e.node_id === opts.nodeId
      );
      if (target) {
        jState.focusedEntryId = target.id;
        jState.inspectorOpen = true;
        renderAll();
        requestAnimationFrame(() => {
          getMount()?.querySelector(`[data-ov-row="${CSS.escape(target.id)}"]`)?.scrollIntoView({ block: "center" });
        });
      }
    }
  }

  function close() {
    closeSettingsPopover();
    closeCmdPalette();
    closeModal();
    evidenceViewer?.hidePeek?.();
    evidenceViewer?.closeLightbox?.();
    const mount = getMount();
    if (mount) {
      mount.hidden = true;
      mount.dataset.journalOpen = "false";
    }
  }

  async function handleRunFinished(srunId) {
    if (srunId && (!jState.selectedRunId || !isVisible())) {
      jState.selectedRunId = srunId;
    }
    if (!isVisible()) return;
    await Promise.all([loadJournal(), loadRuns()]);
    if (jState.exportOpen) await refreshExportCount();
  }

  if (typeof globalThis.addEventListener === "function") {
    globalThis.addEventListener("puma:timezone-changed", (ev) => {
      const nextTz = ev?.detail?.timezone;
      if (nextTz) jState.exportConfig.tz_name = nextTz;
      if (isVisible()) renderAll();
    });
    try {
      globalThis.matchMedia?.("(prefers-color-scheme: dark)")?.addEventListener?.("change", () => {
        if (jState.prefs.theme === "auto") syncThemeAndDensity();
      });
    } catch { /* ignore */ }
  }

  if (getMount()) {
    ensureShell();
    syncChrome();
  }

  return { open, close, handleRunFinished, syncChrome, refresh };
}
