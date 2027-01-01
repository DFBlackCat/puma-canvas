import {
  esc as defaultEsc,
  formatExecDuration,
  safeArtifactDownloadUrl,
  safeCaptureUrl,
} from "/modules/text.js";
import { appLogo as defaultAppLogo, platformLogo } from "/icons.js";
import { phoneSpectrumColor } from "/modules/app-colors.js";
import {
  formatPractitionerTimestamp,
  getDisplayTimezone,
  renderTimezoneOptionsHtml,
  setDisplayTimezone,
} from "/modules/recording-clock.js";
import {
  SAVED_FILTERS_KEY,
  WHERE_PRESETS,
  WHERE_FIELDS,
  parseWhereClient,
  removeSavedFilter,
  syncQueryHistory,
  pushRecentQueryLocal,
  loadRecentQueriesLocal,
} from "/modules/journal-where.js";
import {
  renderShellSkeleton,
  renderWhereBar,
  renderGtdOverview,
  renderSettingsPopover as renderSettingsPopoverBody,
  renderPaginationBar as renderPaginationBarView,
  renderStatusBar as renderStatusBarView,
  renderTimelinePanel,
  renderJournalSectionBar,
} from "/journal/shell.js";
import { renderBarOne, renderBarTwo, renderFiltersPopoverHtml } from "/journal/toolbar.js";
import {
  computeVisibleColumns,
  getMinColWidth,
  hideColumn as gridHideColumn,
  recalculateStickyOffsets,
  renderGrid as renderGridView,
  resetColumnWidths as gridResetColumnWidths,
  togglePinColumn as gridTogglePinColumn,
} from "/journal/grid.js";
import { neutralizeFormulaCell, renderBatchBar as renderBatchBarView } from "/journal/batch-bar.js";
import { renderSessionTree } from "/journal/session-tree.js";
import {
  buildStartSessionModalHtml,
  buildBindSessionModalHtml,
  buildEditAliasModalHtml,
} from "/journal/session-bind.js";
import { createHoverPeek } from "/journal/hover-peek.js";
import { createEvidenceLightbox } from "/journal/lightbox.js";
import {
  createInspectorAutoSave,
  pickSmartInspectorTab,
  renderInspector as renderInspectorView,
} from "/journal/inspector.js";
import { isEditableTarget, bindJournalShortcuts } from "/journal/shortcuts.js";
import {
  loadQuickRecordPrefs,
  saveQuickRecordPrefs,
  renderQuickRecordBar,
  formatRowsAsTsv,
} from "/journal/quick-record.js";

const PREFS_STORAGE_KEY = "puma.journal.workspace.prefs.v1";
const LEGACY_SAVED_FILTERS_LS_KEY = "puma_journal_saved_filters";
const INSP_WIDTH_STORAGE_KEY = "puma.journal.inspectorWidthPx";
const INSP_WIDTH_MIN = 320;
const INSP_WIDTH_MAX = 640;
const REVIEW_NOTES_EXPANDED_KEY = "puma.journal.reviewNotesExpanded";
const LIVE_POLL_INTERVAL_MS = 2500;

function clampInspectorWidth(px) {
  const vw = Number(globalThis.innerWidth) || 1366;
  const dynamicMax = Math.max(INSP_WIDTH_MIN, Math.min(INSP_WIDTH_MAX, Math.floor(vw * 0.52)));
  const n = Math.round(Number(px));
  if (!Number.isFinite(n)) return null;
  return Math.max(INSP_WIDTH_MIN, Math.min(dynamicMax, n));
}

function loadPersistedInspectorWidth() {
  try {
    const raw = globalThis.localStorage?.getItem(INSP_WIDTH_STORAGE_KEY);
    if (raw === null || raw === "") return null;
    const n = Number(raw);
    return Number.isFinite(n) && n > 0 ? clampInspectorWidth(n) : null;
  } catch {
    return null;
  }
}

function savePersistedInspectorWidth(px) {
  try {
    if (px === null) globalThis.localStorage?.removeItem(INSP_WIDTH_STORAGE_KEY);
    else globalThis.localStorage?.setItem(INSP_WIDTH_STORAGE_KEY, String(Math.round(px)));
  } catch { /* ignore */ }
}

function loadReviewNotesExpandedPref() {
  try {
    return globalThis.localStorage?.getItem(REVIEW_NOTES_EXPANDED_KEY) === "1";
  } catch {
    return false;
  }
}

function saveReviewNotesExpandedPref(expanded) {
  try {
    if (expanded) globalThis.localStorage?.setItem(REVIEW_NOTES_EXPANDED_KEY, "1");
    else globalThis.localStorage?.removeItem(REVIEW_NOTES_EXPANDED_KEY);
  } catch { /* ignore */ }
}

function normalizeSavedFilterRecord(item) {
  if (!item || typeof item !== "object") return null;
  const where = String(item.where ?? item.where_clause ?? item.expr ?? "").trim();
  if (!where) return null;
  const name = String(item.name ?? item.label ?? where.slice(0, 42)).trim() || "Saved filter";
  const id = String(item.id || "").trim() || `sf-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`;
  const created_at = String(item.created_at || new Date().toISOString());
  return {
    id,
    name,
    where,
    where_clause: where,
    record_scope: String(item.record_scope || "effective_only").trim() || "effective_only",
    sort_spec: Array.isArray(item.sort_spec) ? item.sort_spec : [],
    created_at,
  };
}

function loadSavedFiltersFromStorage() {
  try {
    const storage = globalThis.localStorage;
    if (!storage) return [];
    const canonicalRaw = storage.getItem(SAVED_FILTERS_KEY);
    if (canonicalRaw === null) {
      const legacyRaw = storage.getItem(LEGACY_SAVED_FILTERS_LS_KEY);
      if (legacyRaw !== null) {
        const legacyParsed = JSON.parse(legacyRaw);
        if (Array.isArray(legacyParsed)) {
          const migrated = legacyParsed.map(normalizeSavedFilterRecord).filter(Boolean);
          persistSavedFiltersToStorage(migrated);
          return migrated;
        }
      }
      return [];
    }
    if (!canonicalRaw) return [];
    const parsed = JSON.parse(canonicalRaw);
    if (!Array.isArray(parsed)) return [];
    return parsed.map(normalizeSavedFilterRecord).filter(Boolean);
  } catch {
    return [];
  }
}

function persistSavedFiltersToStorage(list) {
  try {
    const storage = globalThis.localStorage;
    if (!storage) return [];
    const compact = (Array.isArray(list) ? list : [])
      .map(normalizeSavedFilterRecord)
      .filter(Boolean)
      .map(({ id, name, where, where_clause, record_scope, sort_spec, created_at }) => ({
        id, name, where, where_clause, record_scope, sort_spec, created_at,
      }));
    storage.setItem(SAVED_FILTERS_KEY, JSON.stringify(compact));
    try { storage.removeItem(LEGACY_SAVED_FILTERS_LS_KEY); } catch { /* ignore */ }
    return compact;
  } catch {
    return [];
  }
}

function escapeWhereLiteral(value) {
  return String(value ?? "").replace(/'/g, "''");
}

function truncateMenuLabel(value, maxLen = 28) {
  const s = String(value ?? "").replace(/\s+/g, " ").trim();
  if (s.length <= maxLen) return s;
  return `${s.slice(0, maxLen - 1)}…`;
}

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
  returned: "Ran · awaiting review",
  manual: "Manual entry",
  uncertain: "Ran · awaiting review",
  inconclusive: "Ran · awaiting review",
  cancelled: "Not run (skipped)",
  skipped: "Not run (skipped)",
  best_effort_skipped: "Best-effort skipped",
  not_executed: "Not run (skipped)",
  "not executed": "Not run (skipped)",
  passed: "Ran · passed",
  running: "Running",
  pending: "Pending",
};

const FILTER_OUTCOMES = [
  { value: "", label: "Outcome: All" },
  { value: "returned", label: "Ran · awaiting review" },
  { value: "confirmed", label: "Confirmed" },
  { value: "partial", label: "Partial" },
  { value: "failed", label: "Failed" },
  { value: "unable_to_confirm", label: "Unable" },
  { value: "unreviewed", label: "Unreviewed" },
];

const RECORD_SCOPES = [
  { value: "effective_only", label: "Current versions" },
  { value: "all_revisions", label: "All versions" },
  { value: "all_including_tombstones", label: "Including removed" },
  { value: "superseded_only", label: "Previous versions only" },
  { value: "corrections_only", label: "Edited versions only" },
  { value: "originals_only", label: "Original entries only" },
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
  { id: "timestamp", label: "Time" },
  { id: "device", label: "Phone" },
  { id: "app", label: "App" },
  { id: "activity", label: "Activity" },
  { id: "state", label: "Execution" },
  { id: "relations", label: "Linked" },
  { id: "evidence", label: "Evidence" },
  { id: "review", label: "Verdict" },
  { id: "notes", label: "Notes" },
];

const DEFAULT_COL_ORDER = GRID_COLUMNS.map((c) => c.id);

function normalizeColumnOrder(raw) {
  const validIds = new Set(DEFAULT_COL_ORDER);
  const out = [];
  const seen = new Set();
  if (Array.isArray(raw)) {
    for (const item of raw) {
      let cid = String(item || "").trim();
      if (cid === "ts") cid = "timestamp";
      if (!cid || !validIds.has(cid) || seen.has(cid)) continue;
      seen.add(cid);
      out.push(cid);
    }
  }
  for (const id of DEFAULT_COL_ORDER) {
    if (!seen.has(id)) out.push(id);
  }
  return out;
}

const EXPORT_SCOPES = [
  { id: "filtered", title: "Current filtered view", desc: "All entries across the dataset matching active search, WHERE, phone, app, triage, and column filters." },
  { id: "phone", title: "Entire phone history", desc: "All recorded actions, directions, and reviews for one phone." },
  { id: "run", title: "Individual scenario run", desc: "Every activity and amendment belonging to one scenario run." },
  { id: "selected", title: "Selected activities", desc: "Only the entries currently ticked in the grid." },
  { id: "page", title: "Current visible page", desc: "Only the entries displayed on the current page." },
  { id: "date_range", title: "Defined date range", desc: "Activities occurring between two date/time boundaries." },
  { id: "session", title: "Named recording session", desc: "All automated and manual entries tied to one session." },
  { id: "all_phones", title: "All participating phones & data directions", desc: "Full cross-phone history plus Source → Target matrix." },
];

function isMacOsViewer() {
  try {
    const plat = String(globalThis.navigator?.userAgentData?.platform || globalThis.navigator?.platform || "");
    const ua = String(globalThis.navigator?.userAgent || "");
    return /mac|iphone|ipad|ipod/i.test(plat) || /mac os x|macintosh/i.test(ua);
  } catch {
    return false;
  }
}

const EXPORT_FORMATS = [
  { id: "xlsx", label: "Excel workbook (.xlsx)", desc: "Multi-sheet report with directions, timings, and amendments", defaultChecked: true },
  { id: "csv", label: "CSV (.csv)", desc: "Flat spreadsheet table formatted in chosen timezone", defaultChecked: false },
  { id: "jsonl", label: "JSONL (.jsonl)", desc: "Machine-readable append-only lines with canonical UTC", defaultChecked: false },
  { id: "manifest", label: "Manifest (.json)", desc: "Scope metadata, summary counts, phones, and SHA-256 chain info", defaultChecked: false },
  { id: "html_dossier", label: "GTD Dossier (.html)", desc: "Standalone printable ground-truth review dossier with provenance (HTML report requires no Excel)", defaultChecked: false },
  { id: "jsonld", label: "CASE / UCO Provenance (.jsonld)", desc: "Graph-linked forensic provenance JSON-LD bundle", defaultChecked: false },
  { id: "package", label: "Full package (.zip)", desc: "Bundled workbook, CSV, JSONL, manifest, dossier, and provenance", defaultChecked: false },
];

function getOrderedExportFormats() {
  if (!isMacOsViewer()) return EXPORT_FORMATS;
  const macOrder = ["html_dossier", "csv", "xlsx", "jsonl", "manifest", "jsonld", "package"];
  const byId = new Map(EXPORT_FORMATS.map((f) => [f.id, f]));
  return macOrder.map((id) => {
    const base = byId.get(id);
    if (!base) return null;
    if (id === "html_dossier") {
      return { ...base, label: "HTML report (Safari / Print PDF)", desc: "Standalone report requiring no Excel. Open in Safari and choose Print to save PDF." };
    }
    if (id === "csv") {
      return { ...base, label: "CSV for Numbers (.csv)", desc: "Flat spreadsheet table formatted in chosen timezone, ready for Apple Numbers." };
    }
    return base;
  }).filter(Boolean);
}

function getDefaultExportFormats() {
  return isMacOsViewer() ? new Set(["html_dossier", "csv"]) : new Set(["xlsx"]);
}

const TRIAGE_ITEMS = [
  { key: "total", label: "All", tone: "" },
  { key: "unreviewed", label: "Unreviewed", tone: "accent" },
  { key: "confirmed", label: "Confirmed", tone: "good" },
  { key: "partial", label: "Partial", tone: "warn" },
  { key: "failed", label: "Failed", tone: "bad", groupStart: true, title: "Failed execution or review verdict" },
  { key: "manual", label: "Manual", tone: "violet", groupStart: true, title: "Manually recorded notes" },
];

const FALLBACK_COLORS = [
  "#2563eb", "#0f766e", "#7c3aed", "#c2410c", "#0369a1", "#be123c", "#4338ca", "#15803d",
];

const SNIPPET_EXTS = new Set([".log", ".txt", ".xml", ".json", ".jsonl", ".csv", ".gtl"]);
const IMAGE_EXT_RE = /\.(png|jpe?g|webp|gif)$/i;
const URL_SCHEME_RE = /^[a-z][a-z0-9+.-]*:/i;
const WINDOWS_DRIVE_RE = /^[a-z]:[\\/]/i;
const CAPTURE_SNIPPET_URL_RE = /^\/api\/capture\/[A-Za-z0-9_-]+\/\d+(?:\?.*)?$/;

function cleanCaptureSnippetUrl(raw) {
  const s = String(raw || "").trim();
  if (!CAPTURE_SNIPPET_URL_RE.test(s)) return "";
  return s.split("?")[0];
}

function isLocalEvidencePath(raw) {
  const s = String(raw || "").trim();
  if (!s || s.startsWith("//")) return false;
  if (URL_SCHEME_RE.test(s) && !WINDOWS_DRIVE_RE.test(s)) return false;
  return true;
}

function parseTzOptionsFromHtml(html) {
  const out = [];
  const re = /<option[^>]*value="([^"]*)"[^>]*>([^<]*)<\/option>/gi;
  let m;
  while ((m = re.exec(String(html || ""))) !== null) {
    const val = m[1].replace(/&amp;/g, "&").replace(/&quot;/g, '"');
    const lbl = m[2].replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">");
    if (val) out.push({ value: val, label: lbl || val });
  }
  return out;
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
  if (effRetracted(entry)) return { label: "Removed", tone: "bad", title: "Entry removed (original preserved in ledger)" };
  const ro = String(entry?.run_outcome || "").trim().toLowerCase();
  const po = String(effOutcome(entry) || "unreviewed").trim().toLowerCase();
  const expMode = String(entry?.version_decision_mode || "").trim().toLowerCase();
  const expLabel = expMode === "exploratory_remembered" ? "Exploratory (remembered)" : (expMode === "exploratory_once" ? "Exploratory" : "");
  const expNote = expLabel ? (entry?.observation_label ? ` (${entry.observation_label})` : " (exploratory version approval)") : "";
  const withExp = (pill) => expLabel ? { ...pill, expLabel, expMode, title: `${pill.title}${expNote}` } : pill;
  if (ro === "skipped" || ro === "not executed" || ro === "not_executed" || ro === "cancelled") {
    const skipReason = String(entry?.skip_reason || entry?.intervention_kind || "").trim().toLowerCase();
    if (skipReason === "best_effort_skipped") {
      return withExp({ label: "Best-effort skipped", tone: "warn", epistemic: "not_attempted", title: "Failed step skipped automatically under Best effort execution policy" });
    }
    return withExp({ label: "Not run (skipped)", tone: "slate", title: "Never dispatched to the phone" });
  }
  if (ro === "failed" || ro === "error") {
    return withExp({ label: "Attempted · failed", tone: "bad", title: "Dispatched to the phone and failed during execution" });
  }
  if (ro === "uncertain" || ro === "inconclusive" || ro === "returned" || ro === "returned, unconfirmed" || ro === "partial") {
    if (po === "confirmed") {
      return withExp({ label: "Ran · confirmed", tone: "good", epistemic: "verified_observed", title: "Ran on the phone and confirmed by practitioner review" });
    }
    if (po === "partial") {
      return withExp({ label: "Ran · partial", tone: "warn", epistemic: "partial", title: "Ran on the phone; practitioner recorded partial confirmation" });
    }
    if (po === "failed") {
      return withExp({ label: "Ran · failed review", tone: "bad", epistemic: "failed", title: "Ran on the phone; practitioner recorded failure" });
    }
    if (po === "unable_to_confirm") {
      return withExp({ label: "Ran · unable to confirm", tone: "slate", epistemic: "inconclusive", title: "Ran on the phone; practitioner could not confirm outcome" });
    }
    return withExp({ label: "Ran · awaiting review", tone: "warn", title: "Ran on the phone; awaiting practitioner confirmation" });
  }
  if (ro === "running" || ro === "pending") {
    return withExp({ label: "Running", tone: "accent", title: "Currently executing on the phone" });
  }
  if (entry?.entry_kind === "manual_activity" && (!ro || ro === "manual")) {
    return withExp({ label: "Manual entry", tone: "violet", title: "Recorded manually by practitioner" });
  }
  if (ro === "passed" || ro === "ok" || ro === "success" || ro === "completed") {
    return withExp({ label: "Ran · passed", tone: "good", title: "Completed on the phone" });
  }
  return withExp({ label: OUTCOME_LABELS[ro] || ro || "Recorded", tone: "slate", title: "Recorded execution state" });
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
  const s = String(val || "clean").toLowerCase();
  if (s === "clean" || s === "compact" || s === "detailed" || s === "technical") return s;
  return "clean";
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
  openExecutionInspector, playSound, toast, onSwitchMode, onJumpToCanvasStep, onJumpToCanvasRun,
  onOpenMismatchRecovery,
} = {}) {
  const esc = passedEsc || defaultEsc;
  const appLogo = passedAppLogo || defaultAppLogo;
  const notify = typeof toast === "function" ? toast : () => {};
  const sfx = typeof playSound === "function" ? playSound : () => {};
  const queryOne = $ || ((sel, root = document) => root.querySelector(sel));
  const queryAll = $$ || ((sel, root = document) => Array.from(root.querySelectorAll(sel)));

  const localPrefs = loadLocalPrefs() || {};
  const qrPrefs = loadQuickRecordPrefs();
  const hiddenColsInitial = Array.isArray(localPrefs.hidden_columns) ? localPrefs.hidden_columns : [];
  const colOrderInitial = normalizeColumnOrder(localPrefs.column_order);

  const jState = {
    viewMode: "ledger", // "ledger" | "runs" | "apps"
    subView: "timeline", // "timeline" | "steps" | "messages" | "artifacts" | "environment"
    timelineZoom: 1,
    timelineCollapsed: false,
    timelineLinked: true,
    playheadMs: null,
    quickResultFilter: "",
    exportOpen: false,
    quickRecordOpen: false,
    quickRecord: {
      device_id: qrPrefs.device_id || "",
      app_name: qrPrefs.app_name || "",
      session_id: qrPrefs.session_id || "",
      activity: "",
      note: "",
      occurred_at: "",
      attachments: [],
      lastSubmitted: null,
      busy: false,
      capturing: false,
      error: "",
    },
    whereOpen: false,
    gtdOpen: false,
    settingsOpen: false,
    filtersOpen: false,
    inspMoreOpen: false,
    splitViewOpen: false,
    deviceFilterOpen: false,
    colFilterOpen: "",
    dragColId: "",
    cmdOpen: false,
    cmdQuery: "",
    cmdActiveIdx: 0,
    treeOpen: typeof localPrefs.tree_open === "boolean" ? localPrefs.tree_open : false,
    editingDeviceId: "",
    batchBusy: false,
    inspectorOpen: typeof localPrefs.inspector_open === "boolean" ? localPrefs.inspector_open : false,
    inspectorTab: String(localPrefs.inspector_tab || "record"), // "record" | "evidence" | "values" | "lineage"
    inspectorWidthPx: loadPersistedInspectorWidth(),
    reviewNotesExpanded: loadReviewNotesExpandedPref(),
    reviewNotesCollapsedEntryId: "",
    prefs: {
      theme: normalizePrefTheme(localPrefs.theme),
      density: normalizePrefDensity(localPrefs.density),
      hover_preview: localPrefs.hover_preview !== false,
      show_system_audit: Boolean(localPrefs.show_system_audit),
      show_retracted: localPrefs.show_retracted !== false,
      hide_archived_epochs: Boolean(localPrefs.hide_archived_epochs),
      hide_skipped: Boolean(localPrefs.hide_skipped),
      hidden_columns: new Set(hiddenColsInitial),
      pinned_columns: new Set(Array.isArray(localPrefs.pinned_columns) ? localPrefs.pinned_columns : []),
      column_order: colOrderInitial,
      column_widths_by_density: (localPrefs.column_widths_by_density && typeof localPrefs.column_widths_by_density === "object") ? localPrefs.column_widths_by_density : { clean: {}, detailed: {}, technical: {} },
      sort_mode: localPrefs.sort_mode === "causal" ? "causal" : "physical",
      record_scope: RECORD_SCOPES.some((s) => s.value === localPrefs.record_scope) ? localPrefs.record_scope : "effective_only",
    },
    filters: {
      device_id: "",
      device_ids: new Set(),
      app_id: "",
      app_ids: new Set(),
      exec_states: new Set(),
      verdicts: new Set(),
      evidence_mode: "", // "" | "screenshot" | "any" | "none"
      col_text: { id: "", activity: "", notes: "" },
      ts_from: "",
      ts_to: "",
      session_id: "",
      scenario_run_id: "",
      outcome: "",
      outcomes: new Set(),
      search: "",
      triage: "", // "" | "confirmed" | "partial" | "failed" | "unable" | "unreviewed" | "manual" | "amendments" | "retracted"
      clockSkewOnly: false,
    },
    whereText: "",
    whereApplied: "",
    whereError: null, // { message, position, hint }
    queryMeta: null, // { query_ms, preview, filtered_total, total_rows }
    savedFilters: loadSavedFiltersFromStorage(),
    recentQueries: [],
    rawEntries: [],
    entries: [],
    page: 1,
    pageSize: 100,
    filteredTotal: 0,
    totalRows: 0,
    rawTotalRows: 0,
    snapshotMaxSeq: null,
    pendingNewEntries: 0,
    pendingIntervention: null,
    liveRunActive: false,
    refreshing: false,
    hasMore: false,
    summary: { total: 0, returned: 0, partial: 0, failed: 0, confirmed: 0, unable: 0, unreviewed: 0, manual: 0, amendments: 0, retracted: 0 },
    clockDiscrepancies: [],
    knownDevices: [],
    farmDevices: [],
    farmDevicesLoaded: false,
    farmDevicesLoading: false,
    knownSessions: [],
    knownApps: [],
    runs: [],
    runsLoaded: false,
    sessions: [],
    sessionsLoaded: false,
    activeSession: null,
    selectedIds: new Set(),
    focusedEntryId: "",
    focusedEntry: null,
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
      formats: getDefaultExportFormats(),
      tz_name: getDisplayTimezone(),
      tz_filter: "",
      save_default: true,
      device_id: "",
      device_ids: new Set(),
      scenario_run_id: "",
      scenario_run_ids: new Set(),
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
  let colTextTimer = null;
  let prefsTimer = null;
  let journalReqSeq = 0;
  let exportCountReqSeq = 0;
  let evidenceViewer = null;
  let hoverPeek = null;
  let unbindShortcuts = null;
  let liveClockTimer = null;
  let livePollTimer = null;
  let livePollGen = 0;
  let livePollInFlight = false;
  let inspAutoSave = null;
  let ctxMenuEl = null;
  let ctxMenuBound = false;
  let ctxMenuReturnFocus = null;
  let ctxMenuOpenedAt = 0;
  let lastEnvRenderKey = "";

  function formatLiveClockText() {
    try {
      const tz = getDisplayTimezone() || "UTC";
      const fmt = new Intl.DateTimeFormat("en-GB", {
        timeZone: tz,
        day: "2-digit",
        month: "2-digit",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hour12: false,
      });
      const parts = Object.fromEntries(fmt.formatToParts(new Date()).map((p) => [p.type, p.value]));
      const hh = parts.hour === "24" ? "00" : parts.hour;
      const shortTz = tz === "Europe/London" ? "UK" : (tz === "UTC" ? "UTC" : tz.split("/").pop().replace(/_/g, " "));
      return `${parts.day}/${parts.month}/${parts.year} ${hh}:${parts.minute}:${parts.second} ${shortTz}`;
    } catch {
      return new Date().toISOString().replace("T", " ").slice(0, 19) + " UTC";
    }
  }

  function updateLiveClockEl() {
    const el = getMount()?.querySelector("#ov-live-clock");
    if (el && isVisible()) el.textContent = formatLiveClockText();
  }

  function startLiveClock() {
    if (liveClockTimer) return;
    liveClockTimer = setInterval(updateLiveClockEl, 1000);
  }

  async function fetchFreshEntryRevision(rootId) {
    if (!rootId) return null;
    try {
      const meta = await api(`journal/entries/${encodeURIComponent(rootId)}/inspector`);
      const entryObj = meta?.entry && typeof meta.entry === "object" ? meta.entry : (meta?.revision_n !== undefined ? meta : null);
      return entryObj || null;
    } catch {
      return null;
    }
  }

  async function postEntryOutcomeWithRetry(entry, outcomeKey, noteText) {
    const rootId = rootIdOf(entry);
    const cleanOutcome = String(outcomeKey || "unreviewed").trim().toLowerCase();
    const cleanNote = String(noteText ?? "").trim();
    const firstRev = latestRevisionOf(entry);
    try {
      const res = await api(`journal/entries/${encodeURIComponent(rootId)}/outcome`, {
        practitioner_outcome: cleanOutcome,
        note: cleanNote,
        expected_revision: firstRev,
      });
      return { res, retried: false };
    } catch (err) {
      if (Number(err?.status) !== 409) throw err;
      const latest = (err?.current && typeof err.current === "object" && err.current.revision_n !== undefined)
        ? err.current
        : await fetchFreshEntryRevision(rootId);
      if (!latest) throw err;
      if (effRetracted(latest)) {
        const retractedErr = new Error("Cannot update a removed entry.");
        retractedErr.status = 409;
        retractedErr.retracted = true;
        throw retractedErr;
      }
      const latestRev = Math.max(1, Number(latest.latest_revision_n || latest.revision_n || 1));
      const res = await api(`journal/entries/${encodeURIComponent(rootId)}/outcome`, {
        practitioner_outcome: cleanOutcome,
        note: cleanNote,
        expected_revision: latestRev,
      });
      return { res, retried: true };
    }
  }

  async function saveReviewQuietly({ entry, entryId, outcome, note, expectedRevision, isAuto }) {
    const targetEntry = entry || findEntryById(entryId);
    if (!targetEntry || effRetracted(targetEntry)) return null;
    const cleanOutcome = String(outcome || effOutcome(targetEntry) || "unreviewed").trim().toLowerCase();
    const cleanNote = String(note ?? "").trim();
    const baseEntry = expectedRevision
      ? { ...targetEntry, latest_revision_n: expectedRevision, revision_n: expectedRevision }
      : targetEntry;
    let res;
    try {
      ({ res } = await postEntryOutcomeWithRetry(baseEntry, cleanOutcome, cleanNote));
    } catch (err) {
      // Clear stale snapshot and refresh server truth on conflict or write failure
      jState.snapshotMaxSeq = null;
      void loadJournal({ fresh: true });
      throw err;
    }
    // Never retain a stale snapshot max_seq after any mutation
    jState.snapshotMaxSeq = null;
    // Patch in-memory entry AND canonical store entry quietly (preserving root id) so scroll/focus/auto-save stay intact
    const prevOutcome = effOutcome(targetEntry);
    const stateEntry = findEntryById(entryId || targetEntry.id);
    const newRev = Number(res?.revision_n || res?.entry?.revision_n || 0);
    const patchTarget = (obj) => {
      if (!obj || typeof obj !== "object") return;
      obj.effective_practitioner_outcome = cleanOutcome;
      obj.practitioner_outcome = cleanOutcome;
      obj.effective_note = cleanNote;
      obj.practitioner_note = cleanNote;
      if (Number.isFinite(newRev) && newRev >= 1) {
        const nextRev = Math.max(Number(obj.latest_revision_n || 1), Number(obj.revision_n || 1), newRev);
        obj.latest_revision_n = nextRev;
        obj.revision_n = nextRev;
      } else if (res?.id) {
        const nextRev = Math.max(Number(obj.latest_revision_n || 1), Number(obj.revision_n || 1)) + 1;
        obj.latest_revision_n = nextRev;
        obj.revision_n = nextRev;
      }
    };
    patchTarget(targetEntry);
    if (stateEntry && stateEntry !== targetEntry) {
      patchTarget(stateEntry);
    }
    if (jState.focusedEntryId && (targetEntry.id === jState.focusedEntryId || rootIdOf(targetEntry) === jState.focusedEntryId)) {
      jState.focusedEntry = findEntryById(jState.focusedEntryId) || targetEntry;
    }
    if (prevOutcome !== cleanOutcome && jState.summary) {
      const decKey = prevOutcome === "unable_to_confirm" ? "unable" : prevOutcome;
      const incKey = cleanOutcome === "unable_to_confirm" ? "unable" : cleanOutcome;
      if (typeof jState.summary[decKey] === "number" && jState.summary[decKey] > 0) jState.summary[decKey] -= 1;
      if (typeof jState.summary[incKey] === "number") jState.summary[incKey] += 1;
    }
    const rowEl = getMount()?.querySelector(`[data-ov-row="${CSS.escape(targetEntry.id)}"]`);
    if (rowEl) {
      const rowSel = rowEl.querySelector(".ov-verdict-select");
      if (rowSel) {
        if (rowSel.value !== cleanOutcome) rowSel.value = cleanOutcome;
        rowSel.dataset.verdict = cleanOutcome;
      }
      const wrapEl = rowEl.querySelector(".ov-verdict-wrap");
      if (wrapEl) wrapEl.dataset.verdict = cleanOutcome;
      const noteCell = rowEl.querySelector("td.ov-notes-cell");
      if (noteCell) {
        const noteWrap = noteCell.querySelector(".ov-notes-wrap") || noteCell;
        let noteTextEl = noteWrap.querySelector(".ov-notes-text");
        if (cleanNote) {
          if (!noteTextEl) {
            const muted = noteWrap.querySelector(".ov-muted-cell");
            noteTextEl = document.createElement("div");
            noteTextEl.className = "ov-notes-text";
            if (muted) muted.replaceWith(noteTextEl);
            else noteWrap.prepend(noteTextEl);
          }
          if (noteTextEl) noteTextEl.textContent = cleanNote;
        } else if (noteTextEl) {
          const muted = document.createElement("span");
          muted.className = "ov-muted-cell";
          muted.textContent = "—";
          noteTextEl.replaceWith(muted);
        }
      }
    }
    if (!isAuto) {
      sfx("ui", "note_logged");
    }
    renderStatusBar();
    return targetEntry;
  }

  function buildCopySummaryText(entry) {
    if (!entry) return "";
    const safeCell = (v) => neutralizeFormulaCell(v);
    const parts = [
      `${safeCell(displayId(entry))} — ${safeCell(effActivity(entry) || entry.action_label || "Activity")}`,
      `Phone: ${safeCell(entry.device_display_label || entry.device_label || entry.device_id || "Unknown")}`,
      `App: ${safeCell(entry.app_name || entry.app_id || "None")}`,
      `Date & time (Journal): ${formatPractitionerTimestamp(entry.started_at || entry.recorded_at, getDisplayTimezone())}`,
    ];
    if (entry.device_reported_at) {
      parts.push(`Phone date & time: ${safeCell(entry.device_reported_at)}${entry.device_timezone ? ` (${safeCell(entry.device_timezone)})` : ""}`);
    }
    parts.push(`Execution: ${safeCell(entry.run_outcome || "unknown")} | Verdict: ${safeCell(OUTCOME_LABELS[effOutcome(entry)] || effOutcome(entry))}`);
    if (entry.version_decision_mode) parts.push(`Version decision: ${safeCell(entry.version_decision_mode)}${entry.observation_label ? ` (${safeCell(entry.observation_label)})` : ""}`);
    if (entry.parent_scenario_run_id) parts.push(`Linked prior run: ${safeCell(entry.parent_scenario_run_id)}`);
    const note = effNote(entry);
    if (note) parts.push(`Note: ${safeCell(note)}`);
    const files = (Array.isArray(entry.evidence_refs) ? entry.evidence_refs : [])
      .map((r) => safeCell(r?.filename || (r?.path ? fileBasename(r.path) : "")))
      .filter(Boolean);
    if (files.length) parts.push(`Evidence: ${files.join(", ")}`);
    return parts.join("\n");
  }

  function currentColumnWidths() {
    const map = jState.prefs.column_widths_by_density;
    const d = jState.prefs.density || "clean";
    return (map && typeof map[d] === "object" && map[d]) ? map[d] : {};
  }

  function setColumnWidth(colId, px) {
    if (!colId) return;
    if (!jState.prefs.column_widths_by_density || typeof jState.prefs.column_widths_by_density !== "object") {
      jState.prefs.column_widths_by_density = { clean: {}, detailed: {}, technical: {} };
    }
    const d = jState.prefs.density || "clean";
    if (!jState.prefs.column_widths_by_density[d]) jState.prefs.column_widths_by_density[d] = {};
    jState.prefs.column_widths_by_density[d][colId] = Math.max(getMinColWidth(colId), Math.min(720, Math.round(px)));
  }

  let overlayNodes = {
    settings: null,
    cmd: null,
    modal: null,
    deviceFilter: null,
    colFilter: null,
    filtersPop: null,
  };
  const overlayReturnFocus = {
    settings: null,
    cmd: null,
    modal: null,
  };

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

  function restoreOverlayFocus(key) {
    const el = overlayReturnFocus[key];
    overlayReturnFocus[key] = null;
    if (el && el.isConnected && typeof el.focus === "function") {
      requestAnimationFrame(() => { try { el.focus(); } catch { /* ignore */ } });
    }
  }

  function getMount() {
    return queryOne("#journal-workspace");
  }

  function isVisible() {
    const m = getMount();
    return Boolean(m && !m.hidden);
  }

  function resolveEffectiveTheme() {
    if (typeof document !== "undefined") {
      const rootTheme = document.documentElement?.getAttribute("data-theme");
      if (rootTheme === "dark" || rootTheme === "light") return rootTheme;
    }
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
    for (const node of [overlayNodes.settings, overlayNodes.cmd, overlayNodes.modal, overlayNodes.deviceFilter, overlayNodes.colFilter, overlayNodes.filtersPop, ctxMenuEl]) {
      if (node) node.dataset.journalTheme = effTheme;
    }
    if (typeof document !== "undefined") {
      for (const el of document.querySelectorAll(".ov-hover-peek, .ov-peek-popover, .ov-lightbox-backdrop")) {
        el.dataset.journalTheme = effTheme;
      }
    }
  }

  function announce(msg) {
    const mount = getMount();
    const live = mount ? queryOne("#ov-live-announcer", mount) : null;
    if (!live) return;
    const text = String(msg || "");
    live.textContent = "";
    requestAnimationFrame(() => {
      if (live.isConnected) live.textContent = text;
    });
  }

  function devColorFor(deviceId) {
    const orderedIds = mergeDeviceOptions().map((d) => String(d?.id || "")).filter(Boolean);
    return phoneSpectrumColor(deviceId, orderedIds);
  }

  const ICON_ID_ALIASES = {
    chrome: "google_chrome",
    "google chrome": "google_chrome",
    android_settings: "settings",
    "android settings": "settings",
    settings: "settings",
    files: "files_by_google",
    "files by google": "files_by_google",
    maps: "google_maps",
    "google maps": "google_maps",
    messages: "google_messages",
    "google messages": "google_messages",
    "messages/sms": "google_messages",
  };

  function safeAppIcon(appId, appName) {
    try {
      const idKey = String(appId || "").trim().toLowerCase();
      const nameKey = String(appName || "").trim().toLowerCase();
      const canonical = ICON_ID_ALIASES[idKey] || ICON_ID_ALIASES[nameKey] || appId || appName || "";
      const svg = appLogo(canonical, 16, appName || appId || "");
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
      column_order: normalizeColumnOrder(jState.prefs.column_order),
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
      pinned_columns: Array.from(jState.prefs.pinned_columns || []),
      tree_open: Boolean(jState.treeOpen),
      show_retracted: Boolean(jState.prefs.show_retracted),
      hide_archived_epochs: Boolean(jState.prefs.hide_archived_epochs),
      hide_skipped: Boolean(jState.prefs.hide_skipped),
      column_widths_by_density: jState.prefs.column_widths_by_density,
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
      if (Array.isArray(remote.column_order) && remote.column_order.length) {
        jState.prefs.column_order = normalizeColumnOrder(remote.column_order);
      }
      jState.prefs.density = normalizePrefDensity(remote.density);
      jState.prefs.theme = normalizePrefTheme(remote.theme);
      if (typeof remote.hover_preview === "boolean") jState.prefs.hover_preview = remote.hover_preview;
      if (typeof remote.show_system_audit === "boolean") jState.prefs.show_system_audit = remote.show_system_audit;
      if (typeof remote.hide_skipped === "boolean") jState.prefs.hide_skipped = remote.hide_skipped;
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
    let remoteSaved = null;
    let remoteOk = false;
    try {
      const res = await api("journal/saved-filters");
      const list = Array.isArray(res?.saved_filters)
        ? res.saved_filters
        : (Array.isArray(res) ? res : null);
      if (list) {
        remoteSaved = list;
        remoteOk = true;
      }
    } catch {
      remoteOk = false;
    }
    if (remoteOk) {
      // Authoritative server sync prevents deleted filters from resurrecting on reload.
      jState.savedFilters = remoteSaved.map(normalizeSavedFilterRecord).filter(Boolean);
      persistSavedFiltersToStorage(jState.savedFilters);
    } else {
      jState.savedFilters = loadSavedFiltersFromStorage();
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
    if (jState.filtersOpen) renderFiltersPopover();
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
      map.set(d.id, {
        ...d,
        id: d.id,
        alias: d.alias || d.label || d.id,
        label: d.display_label || d.alias || d.label || d.id,
        display_label: d.display_label || d.alias || d.label || d.id,
      });
    }
    for (const d of (state?.devices || [])) {
      if (!d?.id) continue;
      const existing = map.get(d.id);
      if (existing) {
        map.set(d.id, {
          ...d,
          ...existing,
          model: existing.model || d.model || d.details?.model || "",
          os_version: existing.os_version || d.os_version || d.details?.os_version || d.details?.android_version || "",
          serial: existing.serial || d.serial || "",
          transport: existing.transport || d.transport || d.details?.transport || "",
        });
      } else {
        const alias = d.alias || d.model || d.id;
        map.set(d.id, {
          ...d,
          id: d.id,
          alias,
          label: alias,
          display_label: alias,
          model: d.model || d.details?.model || "",
          os_version: d.os_version || d.details?.os_version || d.details?.android_version || "",
          serial: d.serial || "",
          transport: d.transport || d.details?.transport || "",
        });
      }
    }
    for (const d of (jState.farmDevices || [])) {
      if (!d?.id) continue;
      const name = d.friendly_name || d.alias || d.label || d.model || d.id;
      const existing = map.get(d.id);
      if (existing) {
        map.set(d.id, {
          ...d,
          ...existing,
          alias: existing.alias || name,
          label: existing.label || name,
          display_label: existing.display_label || name,
          model: existing.model || d.model || "",
          os_version: existing.os_version || d.android_version || "",
          serial: existing.serial || d.serial || "",
          transport: existing.transport || d.connection_type || "",
        });
      } else {
        map.set(d.id, {
          ...d,
          id: d.id,
          alias: name,
          label: name,
          display_label: name,
          model: d.model || "",
          os_version: d.android_version || "",
          serial: d.serial || "",
          transport: d.connection_type || "",
        });
      }
    }
    for (const e of jState.rawEntries) {
      if (!e?.device_id || map.has(e.device_id)) continue;
      const lbl = e.device_display_label || e.device_label || e.device_id;
      map.set(e.device_id, { id: e.device_id, alias: lbl, label: lbl, display_label: lbl });
    }
    return Array.from(map.values()).sort((a, b) => String(a.label || "").localeCompare(String(b.label || "")));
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
    for (const a of (jState.knownApps || [])) {
      const id = String(a?.id || "").trim();
      const name = String(a?.name || id).trim();
      const key = id || name.toLowerCase();
      if (!key) continue;
      if (!map.has(key)) map.set(key, { id: id || name, name: name || id });
    }
    for (const e of jState.rawEntries) {
      const id = String(e?.app_id || "").trim();
      const name = String(e?.app_name || id).trim();
      const key = id || name.toLowerCase();
      if (!key) continue;
      if (!map.has(key)) map.set(key, { id: id || name, name: name || id });
    }
    return Array.from(map.values()).sort((a, b) => a.name.localeCompare(b.name));
  }

  function syncDeviceIdFromSet() {
    if (jState.filters.device_ids.size === 1) {
      const only = Array.from(jState.filters.device_ids)[0];
      jState.filters.device_id = only;
      jState.exportConfig.device_id = only;
    } else {
      jState.filters.device_id = "";
      if (jState.filters.device_ids.size === 0) jState.exportConfig.device_id = "";
    }
  }

  function execStateKey(entry) {
    if (effRetracted(entry)) return "retracted";
    if (entry.entry_kind === "manual_activity") return "manual";
    const ro = String(entry.run_outcome || "").trim().toLowerCase();
    if (ro === "returned" || ro === "returned, unconfirmed" || ro === "uncertain" || ro === "inconclusive") return "uncertain";
    if (ro === "passed" || ro === "completed" || ro === "ok" || ro === "success") return "passed";
    if (ro === "failed" || ro === "error") return "failed";
    if (ro === "partial") return "partial";
    if (ro === "skipped" || ro === "not executed" || ro === "not_executed" || ro === "cancelled" || ro === "best_effort_skipped") return "skipped";
    if (ro === "running" || ro === "pending") return "running";
    if (ro) return ro;
    return "inconclusive";
  }

  function getActiveColFiltersMap() {
    const f = jState.filters;
    return {
      id: Boolean(String(f.col_text?.id || "").trim()),
      timestamp: Boolean(f.ts_from || f.ts_to),
      ts: Boolean(f.ts_from || f.ts_to),
      device: f.device_ids.size > 0 || Boolean(f.device_id),
      app: f.app_ids.size > 0 || Boolean(f.app_id),
      activity: Boolean(String(f.col_text?.activity || "").trim()),
      state: f.exec_states.size > 0,
      evidence: Boolean(f.evidence_mode),
      review: f.verdicts.size > 0,
      notes: Boolean(String(f.col_text?.notes || "").trim()),
    };
  }

  function countActiveFilters() {
    const f = jState.filters;
    let n = 0;
    if (f.device_ids.size > 0 || f.device_id) n += 1;
    if (f.app_ids.size > 0 || f.app_id) n += 1;
    if (f.exec_states.size > 0) n += 1;
    if (f.verdicts.size > 0) n += 1;
    if (f.evidence_mode) n += 1;
    if (String(f.col_text?.id || "").trim()) n += 1;
    if (String(f.col_text?.activity || "").trim()) n += 1;
    if (String(f.col_text?.notes || "").trim()) n += 1;
    if (f.ts_from || f.ts_to) n += 1;
    if (f.session_id) n += 1;
    if (f.scenario_run_id) n += 1;
    if (f.outcomes?.size > 0 || f.outcome) n += 1;
    if (f.triage) n += 1;
    if (String(f.search || "").trim()) n += 1;
    if (f.clockSkewOnly) n += 1;
    if (String(jState.whereApplied || "").trim()) n += 1;
    return n;
  }

  function visibleColumns() {
    return computeVisibleColumns(
      GRID_COLUMNS,
      jState.prefs.hidden_columns,
      jState.entries,
      jState.prefs.density,
      jState.prefs.column_order,
      jState.viewMode,
    );
  }

  function entryMatchesClientFilters(entry) {
    const f = jState.filters;
    if (!jState.prefs.show_system_audit && (effOrigin(entry) === "system_audit" || entry.entry_kind === "lifecycle_event")) {
      return false;
    }
    if (!jState.prefs.show_retracted && jState.prefs.record_scope !== "all_including_tombstones" && effRetracted(entry)) {
      return false;
    }
    if (jState.prefs.hide_skipped) {
      const roNorm = String(entry.run_outcome || "").trim().toLowerCase();
      if (roNorm === "skipped" || roNorm === "not executed" || roNorm === "not_executed" || roNorm === "cancelled") {
        return false;
      }
    }
    if (f.clockSkewOnly && !entry.clock_discrepancy?.detected && !entry.clock_discrepancy) {
      return false;
    }
    if (f.device_ids.size > 0) {
      if (!f.device_ids.has(entry.device_id) && !f.device_ids.has(entry.counterparty_device_id)) {
        return false;
      }
    } else if (f.device_id && entry.device_id !== f.device_id && entry.counterparty_device_id !== f.device_id) {
      return false;
    }
    if (f.app_ids.size > 0) {
      const eAppId = String(entry.app_id || "").toLowerCase();
      const eAppName = String(entry.app_name || "").toLowerCase();
      let matched = false;
      for (const v of f.app_ids) {
        const t = String(v).toLowerCase();
        if (t && (eAppId === t || eAppName === t)) { matched = true; break; }
      }
      if (!matched) return false;
    } else if (f.app_id) {
      const target = f.app_id.toLowerCase();
      const appMatch = String(entry.app_id || "").toLowerCase() === target
        || String(entry.app_name || "").toLowerCase() === target;
      if (!appMatch) return false;
    }
    if (f.exec_states.size > 0 && !f.exec_states.has(execStateKey(entry))) {
      return false;
    }
    if (f.verdicts.size > 0 && !f.verdicts.has(effOutcome(entry))) {
      return false;
    }
    if (f.evidence_mode) {
      const refs = Array.isArray(entry.evidence_refs) ? entry.evidence_refs : [];
      if (f.evidence_mode === "screenshot") {
        const hasShot = refs.some((r) => String(r?.kind || "").toLowerCase() === "screenshot" || IMAGE_EXT_RE.test(String(r?.path || r?.filename || "")));
        if (!hasShot) return false;
      } else if (f.evidence_mode === "any" && refs.length === 0) {
        return false;
      } else if (f.evidence_mode === "none" && refs.length > 0) {
        return false;
      }
    }
    if (f.col_text?.id && String(f.col_text.id).trim()) {
      const q = String(f.col_text.id).trim().toLowerCase();
      if (!String(displayId(entry)).toLowerCase().includes(q) && !String(entry.id || "").toLowerCase().includes(q)) return false;
    }
    if (f.col_text?.activity && String(f.col_text.activity).trim()) {
      const q = String(f.col_text.activity).trim().toLowerCase();
      const hay = [effActivity(entry), effIntended(entry), entry.action_label, entry.action_id, effSessionName(entry), entry.scenario_name, JSON.stringify(effParams(entry))].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    if (f.col_text?.notes && String(f.col_text.notes).trim()) {
      const q = String(f.col_text.notes).trim().toLowerCase();
      if (!String(effNote(entry) || "").toLowerCase().includes(q)) return false;
    }
    if (f.ts_from || f.ts_to) {
      const rawTs = entry.started_at || entry.recorded_at || "";
      const ms = rawTs ? Date.parse(rawTs) : NaN;
      if (Number.isNaN(ms)) return false;
      if (f.ts_from) {
        const fromMs = Date.parse(`${f.ts_from}T00:00:00Z`);
        if (!Number.isNaN(fromMs) && ms < fromMs) return false;
      }
      if (f.ts_to) {
        const toMs = Date.parse(`${f.ts_to}T23:59:59.999Z`);
        if (!Number.isNaN(toMs) && ms > toMs) return false;
      }
    }
    if (f.session_id && effSessionId(entry) !== f.session_id && entry.session_id !== f.session_id) {
      return false;
    }
    if (f.scenario_run_id && entry.scenario_run_id !== f.scenario_run_id) {
      return false;
    }
    if (f.outcomes && f.outcomes.size > 0) {
      const po = effOutcome(entry);
      const ro = String(entry.run_outcome || "").toLowerCase();
      const execKey = execStateKey(entry);
      if (!f.outcomes.has(po) && !f.outcomes.has(ro) && !f.outcomes.has(execKey)) return false;
    } else if (f.outcome) {
      const po = effOutcome(entry);
      const ro = String(entry.run_outcome || "").toLowerCase();
      const execKey = execStateKey(entry);
      if (f.outcome !== po && f.outcome !== ro && f.outcome !== execKey) return false;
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
    // Filtering, sorting, and pagination now execute server-side against the full dataset.
    jState.entries = jState.rawEntries.slice();
    const visibleIds = new Set(jState.entries.map((e) => e.id));
    for (const sid of Array.from(jState.selectedIds)) {
      if (!visibleIds.has(sid)) jState.selectedIds.delete(sid);
    }
    if (jState.focusedEntryId && !visibleIds.has(jState.focusedEntryId)) {
      jState.focusedEntryId = jState.entries[0]?.id || "";
    } else if (!jState.focusedEntryId && jState.entries.length) {
      jState.focusedEntryId = jState.entries[0].id;
    }
    jState.focusedEntry = findEntryById(jState.focusedEntryId);
  }

  function buildServerFilterState() {
    const f = jState.filters;
    const devIds = f.device_ids.size ? Array.from(f.device_ids) : (f.device_id ? [f.device_id] : []);
    const appIds = f.app_ids.size ? Array.from(f.app_ids) : (f.app_id ? [f.app_id] : []);
    const outs = f.outcomes?.size ? Array.from(f.outcomes) : (f.outcome ? [f.outcome] : []);
    const colFilters = {};
    if (jState.prefs.hide_skipped) colFilters.hide_skipped = true;
    if (f.clockSkewOnly) colFilters.clock_skew_only = true;
    if (f.exec_states?.size) colFilters.exec_states = Array.from(f.exec_states);
    if (f.verdicts?.size) colFilters.verdicts = Array.from(f.verdicts);
    if (String(f.col_text?.id || "").trim()) colFilters.id = String(f.col_text.id).trim();
    if (String(f.col_text?.activity || "").trim()) colFilters.activity = String(f.col_text.activity).trim();
    if (String(f.col_text?.notes || "").trim()) colFilters.notes = String(f.col_text.notes).trim();
    if (f.evidence_mode) colFilters.evidence_mode = f.evidence_mode;
    return {
      search: String(f.search || "").trim(),
      device_ids: devIds,
      app_ids: appIds,
      session_id: String(f.session_id || "").trim(),
      scenario_run_id: String(f.scenario_run_id || "").trim(),
      outcomes: outs,
      triage: String(f.triage || "").trim(),
      evidence_mode: String(f.evidence_mode || "").trim(),
      from_iso: f.ts_from ? `${f.ts_from}T00:00:00Z` : "",
      to_iso: f.ts_to ? `${f.ts_to}T23:59:59.999Z` : "",
      col_filters: Object.keys(colFilters).length ? colFilters : null,
      record_scope: jState.prefs.record_scope,
      sort_mode: jState.prefs.sort_mode,
      include_system_audit: Boolean(jState.prefs.show_system_audit),
      include_retracted: Boolean(jState.prefs.show_retracted || jState.prefs.record_scope === "all_including_tombstones"),
      include_archived_epochs: !jState.prefs.hide_archived_epochs,
    };
  }

  function reloadFromServer({ resetPage = true, resetSnapshot = true } = {}) {
    if (resetPage) jState.page = 1;
    if (resetSnapshot) jState.snapshotMaxSeq = null;
    void loadJournal({ resetPage: false, resetSnapshot: Boolean(resetSnapshot), fresh: Boolean(resetSnapshot) });
  }

  function scheduleColTextReload() {
    clearTimeout(colTextTimer);
    colTextTimer = setTimeout(() => {
      reloadFromServer({ resetPage: true, resetSnapshot: true });
    }, 220);
  }

  function applyServerSummary(sumObj, fallbackTotal = 0) {
    if (sumObj && typeof sumObj === "object") {
      jState.summary = {
        total: Number(sumObj.total ?? fallbackTotal),
        returned: Number(sumObj.returned ?? 0),
        partial: Number(sumObj.partial ?? 0),
        failed: Number(sumObj.failed ?? 0),
        confirmed: Number(sumObj.confirmed ?? 0),
        unable: Number(sumObj.unable ?? 0),
        unreviewed: Number(sumObj.unreviewed ?? 0),
        manual: Number(sumObj.manual ?? 0),
        amendments: Number(sumObj.amendments ?? 0),
        retracted: Number(sumObj.retracted ?? 0),
      };
    } else {
      jState.summary = {
        total: Number(fallbackTotal || 0),
        returned: 0, partial: 0, failed: 0, confirmed: 0,
        unable: 0, unreviewed: 0, manual: 0, amendments: 0, retracted: 0,
      };
    }
  }

  function findEntryById(entryId) {
    if (!entryId) return null;
    const exact = jState.rawEntries.find((e) => e.id === entryId);
    if (exact) return exact;
    let best = null;
    let bestRev = -1;
    for (const e of jState.rawEntries) {
      if (rootIdOf(e) === entryId) {
        const rev = Number(e?.revision_n ?? e?.latest_revision_n ?? 0);
        if (!best || rev > bestRev) {
          best = e;
          bestRev = rev;
        }
      }
    }
    return best;
  }

  async function loadJournal({ resetPage = false, resetSnapshot = false, fresh = false, silent = false } = {}) {
    const isFresh = fresh === true || resetSnapshot === true;
    if (resetPage) jState.page = 1;
    if (isFresh) jState.snapshotMaxSeq = null;
    const mySeq = ++journalReqSeq;
    const scrollEl = silent ? getMount()?.querySelector("#ov-grid-scroll") : null;
    const prevScrollTop = scrollEl ? scrollEl.scrollTop : 0;
    const prevScrollLeft = scrollEl ? scrollEl.scrollLeft : 0;
    if (!silent) {
      jState.loadingJournal = true;
      jState.journalError = "";
      renderGrid();
      renderPaginationBar();
    }
    try {
      let data;
      const fs = buildServerFilterState();
      const pageSize = Math.max(1, Number(jState.pageSize || 100));
      const pageNum = Math.max(1, Number(jState.page || 1));
      const offset = (pageNum - 1) * pageSize;
      // Never send max_seq on Page 1 (offset === 0) or when fresh === true so new revisions and entries are always visible.
      const maxSeq = (offset > 0 && !isFresh && jState.snapshotMaxSeq !== null && jState.snapshotMaxSeq !== undefined)
        ? jState.snapshotMaxSeq
        : null;
      const whereExpr = jState.whereApplied.trim();
      if (whereExpr && whereExpr !== "__clock_skew__") {
        const qBody = {
          where_clause: whereExpr,
          record_scope: fs.record_scope,
          sort_mode: fs.sort_mode,
          include_system_audit: fs.include_system_audit,
          include_retracted: fs.include_retracted,
          include_archived_epochs: fs.include_archived_epochs,
          limit: pageSize,
          offset,
          record_history: true,
        };
        if (maxSeq !== null) qBody.max_seq = maxSeq;
        if (fs.search) qBody.global_search = fs.search;
        if (fs.device_ids.length) qBody.device_ids = fs.device_ids;
        if (fs.app_ids.length) qBody.app_ids = fs.app_ids;
        if (fs.session_id) qBody.session_id = fs.session_id;
        if (fs.scenario_run_id) qBody.scenario_run_id = fs.scenario_run_id;
        if (fs.outcomes.length) qBody.outcomes = fs.outcomes;
        if (fs.triage) qBody.triage = fs.triage;
        if (fs.evidence_mode) qBody.evidence_mode = fs.evidence_mode;
        if (fs.from_iso) qBody.date_from = fs.from_iso;
        if (fs.to_iso) qBody.date_to = fs.to_iso;
        if (fs.col_filters) qBody.col_filters = fs.col_filters;
        data = await rawJournalFetch("/api/journal/query", {
          method: "POST",
          body: JSON.stringify(qBody),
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
        applyServerSummary(data?.summary, Number(data?.filtered_total ?? jState.rawEntries.length));
      } else {
        const qs = new URLSearchParams();
        qs.set("limit", String(pageSize));
        qs.set("offset", String(offset));
        if (maxSeq !== null) qs.set("max_seq", String(maxSeq));
        qs.set("record_scope", fs.record_scope);
        qs.set("sort_mode", fs.sort_mode);
        qs.set("include_system_audit", fs.include_system_audit ? "1" : "0");
        qs.set("include_retracted", fs.include_retracted ? "1" : "0");
        qs.set("include_archived_epochs", fs.include_archived_epochs ? "1" : "0");
        if (fs.search) qs.set("search", fs.search);
        if (fs.device_ids.length === 1) qs.set("device_id", fs.device_ids[0]);
        else if (fs.device_ids.length > 1) qs.set("device_ids", fs.device_ids.join(","));
        if (fs.app_ids.length === 1) qs.set("app_id", fs.app_ids[0]);
        else if (fs.app_ids.length > 1) qs.set("app_ids", fs.app_ids.join(","));
        if (fs.session_id) qs.set("session_id", fs.session_id);
        if (fs.scenario_run_id) qs.set("scenario_run_id", fs.scenario_run_id);
        if (fs.outcomes.length === 1) qs.set("outcome", fs.outcomes[0]);
        else if (fs.outcomes.length > 1) qs.set("outcomes", fs.outcomes.join(","));
        if (fs.triage) qs.set("triage", fs.triage);
        if (fs.evidence_mode) qs.set("evidence_mode", fs.evidence_mode);
        if (fs.from_iso) qs.set("from", fs.from_iso);
        if (fs.to_iso) qs.set("to", fs.to_iso);
        if (fs.col_filters) qs.set("col_filters", JSON.stringify(fs.col_filters));
        data = await api(`journal?${qs.toString()}`);
        if (mySeq !== journalReqSeq) return;
        jState.queryMeta = null;
        jState.whereError = null;
        jState.rawEntries = Array.isArray(data?.entries) ? data.entries : [];
        applyServerSummary(data?.summary, Number(data?.filtered_total ?? jState.rawEntries.length));
      }
      jState.filteredTotal = Number(data?.filtered_total ?? data?.summary?.total ?? jState.rawEntries.length);
      jState.totalRows = Number(data?.total_rows ?? jState.filteredTotal);
      jState.rawTotalRows = Number(data?.raw_total_rows ?? jState.totalRows);
      if (offset === 0) {
        jState.pendingNewEntries = 0;
      }
      if (data?.pagination && typeof data.pagination === "object") {
        if (data.pagination.snapshot_max_seq !== undefined && data.pagination.snapshot_max_seq !== null) {
          jState.snapshotMaxSeq = Number(data.pagination.snapshot_max_seq);
        } else if (offset === 0) {
          jState.snapshotMaxSeq = null;
        }
        jState.hasMore = Boolean(data.pagination.has_more);
      } else {
        if (offset === 0) jState.snapshotMaxSeq = null;
        jState.hasMore = (offset + jState.rawEntries.length) < jState.filteredTotal;
      }
      jState.knownDevices = Array.isArray(data?.known_devices) ? data.known_devices : [];
      jState.knownSessions = Array.isArray(data?.known_sessions) ? data.known_sessions : [];
      if (Array.isArray(data?.known_apps)) jState.knownApps = data.known_apps;
      jState.clockDiscrepancies = Array.isArray(data?.clock_discrepancies) ? data.clock_discrepancies : [];

      if (pageNum > 1 && jState.rawEntries.length === 0 && jState.filteredTotal > 0) {
        jState.page = Math.max(1, Math.ceil(jState.filteredTotal / pageSize));
        void loadJournal({ resetPage: false, resetSnapshot: true, fresh: true });
        return;
      }

      applyClientFilters();
      if (jState.exportOpen && (jState.exportConfig.scope === "filtered" || jState.exportConfig.scope === "page")) {
        void refreshExportCount();
      }
      if (!silent) {
        const totalPages = Math.max(1, Math.ceil(jState.filteredTotal / pageSize));
        announce(`Showing ${jState.entries.length} of ${jState.filteredTotal} matching activities (page ${jState.page} of ${totalPages}).`);
      }
    } catch (err) {
      if (mySeq !== journalReqSeq) return;
      if (!silent) {
        jState.rawEntries = [];
        jState.entries = [];
        jState.filteredTotal = 0;
        jState.hasMore = false;
        if (jState.whereApplied.trim() && err?.status === 400) {
          jState.whereError = {
            message: err.message || "Invalid WHERE expression.",
            position: err.position,
            hint: err.hint || "",
          };
          jState.journalError = err.message || "Invalid WHERE expression.";
          jState.whereOpen = true;
        } else {
          jState.journalError = err?.message || "Could not load journal entries.";
        }
      }
    } finally {
      if (mySeq === journalReqSeq) {
        if (!silent) jState.loadingJournal = false;
        renderAll();
        if (silent) {
          const nextScroll = getMount()?.querySelector("#ov-grid-scroll");
          if (nextScroll) {
            nextScroll.scrollTop = prevScrollTop;
            nextScroll.scrollLeft = prevScrollLeft;
          }
        }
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

  function isRunObjActive(runObj) {
    if (!runObj || typeof runObj !== "object") return false;
    if (runObj.pending_intervention) return true;
    const st = String(runObj.status || runObj.state || runObj.run_state || "").trim().toLowerCase();
    return st === "running" || st === "cancelling" || st === "awaiting_intervention";
  }

  function isCanvasRunActive() {
    if (isRunObjActive(state?.activeRun) || isRunObjActive(state?.run)) return true;
    return Boolean(Array.isArray(jState.runs) && jState.runs.some((r) => isRunObjActive(r)));
  }

  function isUserEditingJournal() {
    if (jState.modal || jState.splitViewOpen || jState.editingDeviceId) return true;
    if (jState.quickRecord.busy || jState.quickRecord.capturing || jState.batchBusy) return true;
    const active = typeof document !== "undefined" ? document.activeElement : null;
    if (active?.matches?.("input, textarea, select") || active?.isContentEditable) return true;
    if (getMount()?.querySelector?.(".ov-notes-inline-input")) return true;
    return false;
  }

  function renderLiveNewEntriesPill() {
    const mount = getMount();
    if (!mount || typeof document === "undefined") return;
    let pill = mount.querySelector("#ov-live-pill");
    const count = Math.max(0, Number(jState.pendingNewEntries || 0));
    if (!count || jState.exportOpen) {
      pill?.remove();
      return;
    }
    if (!pill) {
      pill = document.createElement("div");
      pill.id = "ov-live-pill";
      pill.className = "ov-live-pill";
      pill.setAttribute("role", "status");
      pill.setAttribute("aria-live", "polite");
      pill.style.cssText = "position:fixed;top:58px;left:50%;transform:translateX(-50%);z-index:9200;display:inline-flex;align-items:center;gap:8px;padding:6px 12px;border-radius:var(--puma-radius-badge, 4px);background:var(--puma-bg-surface,#FFFFFF);color:var(--puma-text-primary,#14243B);border:1px solid var(--puma-accent,#1C4286);font:600 12px/1.2 var(--puma-font-sans,system-ui,sans-serif);box-shadow:var(--puma-shadow-md,0 6px 18px rgba(20,36,59,0.12));";
      const anchor = mount.querySelector("#ov-shell") || mount;
      anchor.append(pill);
    }
    const label = count > 1 ? `New entries available (${count}): Refresh` : "New entries available: Refresh";
    pill.innerHTML = `<button type="button" class="ov-btn ov-btn-primary ov-btn-xs" data-ov-action="refresh-latest" style="border-radius:var(--puma-radius-badge, 4px);">${esc(label)}</button><button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-action="dismiss-live-pill" aria-label="Dismiss notification">×</button>`;
  }

  function syncRefreshButtons() {
    const mount = getMount();
    if (!mount) return;
    for (const btn of queryAll('[data-ov-action="refresh"]', mount)) {
      btn.classList.toggle("is-refreshing", Boolean(jState.refreshing));
      btn.setAttribute("aria-busy", jState.refreshing ? "true" : "false");
      if (jState.refreshing) btn.setAttribute("disabled", "");
      else btn.removeAttribute("disabled");
    }
  }

  function stopLivePolling() {
    livePollGen += 1;
    if (livePollTimer) {
      clearTimeout(livePollTimer);
      livePollTimer = null;
    }
    jState.liveRunActive = false;
  }

  function scheduleNextLivePoll(gen) {
    if (livePollTimer) clearTimeout(livePollTimer);
    if (gen !== livePollGen || !isVisible()) return;
    livePollTimer = setTimeout(() => {
      livePollTimer = null;
      void runLivePollTick(gen);
    }, LIVE_POLL_INTERVAL_MS);
  }

  async function runLivePollTick(gen) {
    if (gen !== livePollGen || !isVisible()) {
      stopLivePolling();
      return;
    }
    if (livePollInFlight) {
      scheduleNextLivePoll(gen);
      return;
    }
    livePollInFlight = true;
    try {
      let runStillActive = isRunObjActive(state?.activeRun) || isRunObjActive(state?.run);
      try {
        const latestRuns = await api("scenario-runs?limit=1");
        if (gen !== livePollGen || !isVisible()) return;
        const list = Array.isArray(latestRuns) ? latestRuns : (Array.isArray(latestRuns?.items) ? latestRuns.items : (latestRuns?.runs || []));
        if (list.length) {
          runStillActive = runStillActive || isRunObjActive(list[0]);
        }
      } catch {
        // Keep current runStillActive flag on transient poll failure
      }
      jState.liveRunActive = runStillActive;

      const fs = buildServerFilterState();
      const probeQs = new URLSearchParams({
        limit: "1",
        offset: "0",
        record_scope: fs.record_scope,
        include_system_audit: fs.include_system_audit ? "1" : "0",
        include_retracted: fs.include_retracted ? "1" : "0",
        include_archived_epochs: fs.include_archived_epochs ? "1" : "0",
      });
      const probe = await api(`journal?${probeQs.toString()}`);
      if (gen !== livePollGen || !isVisible()) return;
      const nextRaw = Number(probe?.raw_total_rows ?? probe?.total_rows ?? jState.rawTotalRows);
      const delta = nextRaw - Number(jState.rawTotalRows || 0);
      if (delta > 0) {
        if (jState.page === 1 && !jState.exportOpen && !isUserEditingJournal()) {
          jState.pendingNewEntries = 0;
          await loadJournal({ fresh: true, silent: true });
        } else {
          jState.pendingNewEntries = Math.max(jState.pendingNewEntries || 0, delta);
          renderLiveNewEntriesPill();
        }
      }

      if (!runStillActive) {
        stopLivePolling();
        if (jState.page === 1 && !jState.exportOpen && !isUserEditingJournal()) {
          await Promise.all([loadJournal({ fresh: true, silent: true }), loadRuns()]);
        } else {
          await loadRuns();
        }
        return;
      }
      scheduleNextLivePoll(gen);
    } catch {
      if (gen === livePollGen && isVisible() && jState.liveRunActive) {
        scheduleNextLivePoll(gen);
      } else {
        stopLivePolling();
      }
    } finally {
      livePollInFlight = false;
    }
  }

  function ensureLivePolling() {
    if (!isVisible()) {
      stopLivePolling();
      return;
    }
    const active = isCanvasRunActive();
    jState.liveRunActive = active;
    if (!active) {
      stopLivePolling();
      return;
    }
    if (livePollTimer || livePollInFlight) return;
    const gen = ++livePollGen;
    scheduleNextLivePoll(gen);
  }

  async function refresh({ fromUser = false, resetPage = false } = {}) {
    ensureShell();
    syncThemeAndDensity();
    jState.refreshing = true;
    jState.pendingNewEntries = 0;
    renderLiveNewEntriesPill();
    syncRefreshButtons();
    try {
      await Promise.all([
        loadJournal({ resetPage: Boolean(resetPage), resetSnapshot: true, fresh: true }),
        loadRuns(),
        loadSessions(),
      ]);
      if (jState.exportOpen) await refreshExportCount();
      ensureLivePolling();
      if (fromUser) {
        notify("Journal refreshed.");
        announce("Journal refreshed.");
      }
    } finally {
      jState.refreshing = false;
      syncRefreshButtons();
    }
  }

  function applyWhereExpression(expr) {
    const raw = String(expr || "").trim();
    jState.whereText = raw;
    if (raw === "__clock_skew__") {
      jState.whereApplied = "__clock_skew__";
      jState.whereError = null;
      jState.filters.clockSkewOnly = true;
      reloadFromServer({ resetPage: true, resetSnapshot: true });
      announce("Filtering to clock-discrepancy entries.");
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
    reloadFromServer({ resetPage: true, resetSnapshot: true });
  }

  async function handleQuickOutcome(entryId, outcomeKey, noteOverride = null) {
    const entry = findEntryById(entryId);
    if (!entry) return false;
    if (effRetracted(entry)) {
      notify("Cannot review a removed entry.", true);
      return false;
    }
    const cleanOutcome = String(outcomeKey || "unreviewed").trim().toLowerCase();
    const noteText = noteOverride !== null ? noteOverride : effNote(entry);
    try {
      await postEntryOutcomeWithRetry(entry, cleanOutcome, noteText);
      sfx("ui", "note_logged");
      const label = OUTCOME_LABELS[cleanOutcome] || cleanOutcome;
      const msg = cleanOutcome === "unreviewed"
        ? `Reset ${displayId(entry)} to ${label}.`
        : `Marked ${displayId(entry)} as ${label}.`;
      notify(msg);
      announce(msg);
      await loadJournal({ fresh: true });
      return true;
    } catch (err) {
      if (err?.status === 409) {
        notify(err?.retracted ? err.message : "Entry was updated elsewhere (revision conflict). Reloaded latest.", true);
      } else {
        notify(err?.message || "Could not record outcome.", true);
      }
      await loadJournal({ fresh: true });
      return false;
    }
  }

  async function handleInlineVerdictChange(entryId, outcomeKey, selectEl = null) {
    if (!entryId || !outcomeKey) return;
    if (selectEl) selectEl.disabled = true;
    try {
      await handleQuickOutcome(entryId, outcomeKey);
    } finally {
      if (selectEl && selectEl.isConnected) selectEl.disabled = false;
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
      await Promise.all([loadSessions(), loadJournal({ fresh: true })]);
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
      else if (res?.hash_match === false) notify("SHA-256 mismatch detected.", true);
      else if (res?.present_on_disk) notify("SHA-256 computed.");
      else notify("Evidence file not present on disk.", true);
    } catch (err) {
      jState.verifyCache.set(path, { ok: false, error: err?.message || "Verification failed." });
      renderInspector();
    }
  }

  async function loadSnippet(pathOrUrl) {
    const raw = String(pathOrUrl || "").trim();
    const capUrl = cleanCaptureSnippetUrl(raw);
    const key = capUrl || raw;
    if (!key || jState.snippetLoading.has(key)) return;
    jState.snippetLoading.add(key);
    renderInspector();
    try {
      const res = capUrl
        ? await api(`journal/capture-snippet?url=${encodeURIComponent(capUrl)}&max_bytes=65536&max_lines=400`)
        : await api(`journal/evidence-snippet?path=${encodeURIComponent(raw)}&max_bytes=${/\.gtl$/i.test(raw) ? "65536&max_lines=400" : "16384&max_lines=80"}`);
      jState.snippetCache.set(key, res);
    } catch (err) {
      jState.snippetCache.set(key, { ok: false, error: err?.message || "Preview unavailable." });
    } finally {
      jState.snippetLoading.delete(key);
      renderInspector();
    }
  }

  function buildActiveFiltersSummaryObj() {
    const f = jState.filters;
    const active = {};
    if (String(f.search || "").trim()) active.search = String(f.search).trim();
    if (String(jState.whereApplied || "").trim() && jState.whereApplied !== "__clock_skew__") {
      active.where_clause = String(jState.whereApplied).trim();
    }
    if (jState.prefs.record_scope && jState.prefs.record_scope !== "effective_only") {
      active.record_scope = jState.prefs.record_scope;
    }
    const devIds = f.device_ids.size ? Array.from(f.device_ids) : (f.device_id ? [f.device_id] : []);
    if (devIds.length) active.device_ids = devIds;
    const appIds = f.app_ids.size ? Array.from(f.app_ids) : (f.app_id ? [f.app_id] : []);
    if (appIds.length) active.app_ids = appIds;
    if (f.session_id) active.session_id = f.session_id;
    if (f.scenario_run_id) active.scenario_run_id = f.scenario_run_id;
    const outs = f.outcomes?.size ? Array.from(f.outcomes) : (f.outcome ? [f.outcome] : []);
    if (outs.length) active.outcomes = outs;
    if (f.triage) active.triage = f.triage;
    if (f.ts_from) active.from_iso = f.ts_from;
    if (f.ts_to) active.to_iso = f.ts_to;
    if (f.evidence_mode) active.evidence_mode = f.evidence_mode;
    if (f.exec_states.size) active.exec_states = Array.from(f.exec_states);
    if (f.verdicts.size) active.verdicts = Array.from(f.verdicts);
    if (String(f.col_text?.id || "").trim()) active.col_id = String(f.col_text.id).trim();
    if (String(f.col_text?.activity || "").trim()) active.col_activity = String(f.col_text.activity).trim();
    if (String(f.col_text?.notes || "").trim()) active.col_notes = String(f.col_text.notes).trim();
    if (f.clockSkewOnly) active.clock_skew_only = true;
    if (jState.prefs.hide_skipped) active.hide_skipped = true;
    if (!jState.prefs.show_system_audit) active.include_system_audit = false;
    if (!jState.prefs.show_retracted) active.include_retracted = false;
    if (jState.prefs.hide_archived_epochs) active.include_archived_epochs = false;
    return active;
  }

  function buildExportPayload() {
    const ec = jState.exportConfig;
    const payload = {
      scope: ec.scope,
      formats: Array.from(ec.formats),
      tz_name: ec.tz_name || getDisplayTimezone(),
    };
    if (ec.scope === "filtered") {
      const f = jState.filters;
      payload.record_scope = jState.prefs.record_scope || "effective_only";
      payload.sort_mode = jState.prefs.sort_mode || "physical";
      payload.include_system_audit = Boolean(jState.prefs.show_system_audit);
      payload.include_retracted = Boolean(jState.prefs.show_retracted || jState.prefs.record_scope === "all_including_tombstones");
      payload.include_archived_epochs = !jState.prefs.hide_archived_epochs;
      if (String(f.search || "").trim()) payload.search = String(f.search).trim();
      if (String(jState.whereApplied || "").trim() && jState.whereApplied !== "__clock_skew__") {
        payload.where_clause = String(jState.whereApplied).trim();
      }
      const devIds = f.device_ids.size ? Array.from(f.device_ids) : (f.device_id ? [f.device_id] : []);
      if (devIds.length) {
        payload.device_ids = devIds;
        if (devIds.length === 1) payload.device_id = devIds[0];
      }
      const appIds = f.app_ids.size ? Array.from(f.app_ids) : (f.app_id ? [f.app_id] : []);
      if (appIds.length) payload.app_ids = appIds;
      if (f.session_id) payload.session_id = f.session_id;
      if (f.scenario_run_id) payload.scenario_run_id = f.scenario_run_id;
      const outs = f.outcomes?.size ? Array.from(f.outcomes) : (f.outcome ? [f.outcome] : []);
      if (outs.length) payload.outcomes = outs;
      if (f.triage) payload.triage = f.triage;
      if (f.ts_from) payload.from_iso = f.ts_from;
      if (f.ts_to) payload.to_iso = f.ts_to;
      payload.col_filters = {
        id: String(f.col_text?.id || "").trim(),
        activity: String(f.col_text?.activity || "").trim(),
        notes: String(f.col_text?.notes || "").trim(),
        exec_states: Array.from(f.exec_states || []),
        verdicts: Array.from(f.verdicts || []),
        evidence_mode: f.evidence_mode || "",
        clock_skew_only: Boolean(f.clockSkewOnly),
        hide_skipped: Boolean(jState.prefs.hide_skipped),
      };
      payload.active_filters = buildActiveFiltersSummaryObj();
    }
    if (ec.scope === "phone") {
      const ids = Array.from(ec.device_ids || []);
      if (ids.length) {
        payload.device_ids = ids;
        if (ids.length === 1) payload.device_id = ids[0];
      } else if (ec.device_id) {
        payload.device_id = ec.device_id;
        payload.device_ids = [ec.device_id];
      }
    }
    if (ec.scope === "run") {
      const rids = Array.from(ec.scenario_run_ids || []);
      if (rids.length) {
        payload.scenario_run_ids = rids;
        if (rids.length === 1) payload.scenario_run_id = rids[0];
      } else if (ec.scenario_run_id) {
        payload.scenario_run_id = ec.scenario_run_id;
        payload.scenario_run_ids = [ec.scenario_run_id];
      }
    }
    if (ec.scope === "session") payload.session_id = ec.session_id;
    if (ec.scope === "selected") payload.entry_ids = Array.from(jState.selectedIds);
    if (ec.scope === "page") payload.entry_ids = jState.entries.map((e) => e.id).filter(Boolean);
    if (ec.scope === "date_range") {
      payload.from_iso = datetimeLocalToIso(ec.from);
      payload.to_iso = datetimeLocalToIso(ec.to);
    }
    if (ec.device_ids?.size > 0) {
      const selectedDeviceIds = Array.from(ec.device_ids);
      payload.device_ids = selectedDeviceIds;
      if (selectedDeviceIds.length === 1) payload.device_id = selectedDeviceIds[0];
      else delete payload.device_id;
    }
    return payload;
  }

  async function refreshExportCount() {
    const ec = jState.exportConfig;
    const mySeq = ++exportCountReqSeq;
    const expDevIds = ec.device_ids?.size > 0 ? Array.from(ec.device_ids) : (ec.device_id ? [ec.device_id] : []);
    const matchesExpDevs = (entry) => (
      !expDevIds.length
      || ec.device_ids.has(entry?.device_id)
      || ec.device_ids.has(entry?.counterparty_device_id)
      || (ec.device_id && (entry?.device_id === ec.device_id || entry?.counterparty_device_id === ec.device_id))
    );
    if (ec.scope === "selected") {
      if (!expDevIds.length) {
        ec.matchingCount = jState.selectedIds.size;
      } else {
        const known = new Map(jState.entries.map((e) => [e.id, e]));
        let n = 0;
        for (const sid of jState.selectedIds) {
          const row = known.get(sid);
          if (!row || matchesExpDevs(row)) n += 1;
        }
        ec.matchingCount = n;
      }
      ec.counting = false;
      updateExportBadge();
      return;
    }
    if (ec.scope === "page") {
      ec.matchingCount = expDevIds.length ? jState.entries.filter(matchesExpDevs).length : jState.entries.length;
      ec.counting = false;
      updateExportBadge();
      return;
    }
    if (ec.scope === "filtered" && !ec.device_ids?.size) {
      ec.matchingCount = Number(jState.filteredTotal ?? jState.summary.total ?? 0);
      ec.counting = false;
      updateExportBadge();
      return;
    }
    const phoneSelCount = ec.device_ids?.size || (ec.device_id ? 1 : 0);
    const runSelCount = ec.scenario_run_ids?.size || (ec.scenario_run_id ? 1 : 0);
    if ((ec.scope === "phone" && phoneSelCount === 0)
      || (ec.scope === "run" && runSelCount === 0)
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
      if (ec.scope === "filtered") {
        const f = jState.filters;
        qs.set("record_scope", jState.prefs.record_scope || "effective_only");
        qs.set("sort_mode", jState.prefs.sort_mode || "physical");
        qs.set("include_system_audit", jState.prefs.show_system_audit ? "1" : "0");
        qs.set("include_retracted", (jState.prefs.show_retracted || jState.prefs.record_scope === "all_including_tombstones") ? "1" : "0");
        qs.set("include_archived_epochs", jState.prefs.hide_archived_epochs ? "0" : "1");
        if (String(f.search || "").trim()) qs.set("search", String(f.search).trim());
        if (String(jState.whereApplied || "").trim() && jState.whereApplied !== "__clock_skew__") {
          qs.set("where", String(jState.whereApplied).trim());
        }
        const appIds = f.app_ids.size ? Array.from(f.app_ids) : (f.app_id ? [f.app_id] : []);
        if (appIds.length) qs.set("app_ids", appIds.join(","));
        if (f.session_id) qs.set("session_id", f.session_id);
        if (f.scenario_run_id) qs.set("scenario_run_id", f.scenario_run_id);
        const outs = f.outcomes?.size ? Array.from(f.outcomes) : (f.outcome ? [f.outcome] : []);
        if (outs.length) qs.set("outcomes", outs.join(","));
        if (f.triage) qs.set("triage", f.triage);
        if (f.ts_from) qs.set("from", f.ts_from);
        if (f.ts_to) qs.set("to", f.ts_to);
        qs.set("col_filters", JSON.stringify({
          id: String(f.col_text?.id || "").trim(),
          activity: String(f.col_text?.activity || "").trim(),
          notes: String(f.col_text?.notes || "").trim(),
          exec_states: Array.from(f.exec_states || []),
          verdicts: Array.from(f.verdicts || []),
          evidence_mode: f.evidence_mode || "",
          clock_skew_only: Boolean(f.clockSkewOnly),
          hide_skipped: Boolean(jState.prefs.hide_skipped),
        }));
      }
      if (ec.scope === "run") {
        const rids = Array.from(ec.scenario_run_ids || []);
        if (rids.length === 1) qs.set("scenario_run_id", rids[0]);
        else if (rids.length > 1) qs.set("scenario_run_ids", rids.join(","));
        else if (ec.scenario_run_id) qs.set("scenario_run_id", ec.scenario_run_id);
      }
      if (ec.scope === "session" && ec.session_id) qs.set("session_id", ec.session_id);
      if (ec.scope === "date_range") {
        const fi = datetimeLocalToIso(ec.from);
        const ti = datetimeLocalToIso(ec.to);
        if (fi) qs.set("from", fi);
        if (ti) qs.set("to", ti);
      }
      if (expDevIds.length === 1) qs.set("device_id", expDevIds[0]);
      else if (expDevIds.length > 1) qs.set("device_ids", expDevIds.join(","));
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
    if (ec.scope === "phone" && !(ec.device_ids?.size || ec.device_id)) {
      ec.error = "Select at least one phone to export.";
      renderExportHub();
      return;
    }
    if (ec.scope === "run" && !(ec.scenario_run_ids?.size || ec.scenario_run_id)) {
      ec.error = "Select at least one scenario run to export.";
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
      const receipt = resp.headers.get("X-Canvas-Receipt");
      notify(`Exported ${fname}.${receipt ? ` (Receipt verified)` : ""}`);
    } catch (err) {
      ec.error = err?.message || "Export failed.";
      notify(ec.error, true);
    } finally {
      ec.exporting = false;
      renderExportHub();
      updateExportBadge();
    }
  }

  function resolveEvidenceImageUrl(ev) {
    if (!ev) return "";
    const pth = String(ev.path || ev.file_path || "").trim();
    if (pth) {
      const cap = safeCaptureUrl(pth);
      if (cap) return cap;
      if (isLocalEvidencePath(pth) && (IMAGE_EXT_RE.test(pth) || String(ev.kind || ev.type || "").toLowerCase() === "screenshot")) {
        return `/api/journal/evidence-file?path=${encodeURIComponent(pth)}`;
      }
    }
    const u = String(ev.url || "").trim();
    return u ? (safeCaptureUrl(u) || "") : "";
  }

  function resolveEvidenceDownloadUrl(ev) {
    if (!ev) return "";
    const candidates = [ev.downloadUrl, ev.url, ev.path || ev.file_path].filter(Boolean);
    for (const raw of candidates) {
      const art = safeArtifactDownloadUrl(raw);
      if (art) return art;
      const cap = safeCaptureUrl(raw);
      if (cap) return cap.includes("?download=1") ? cap : (safeCaptureUrl(`${cap}?download=1`) || cap);
    }
    const pth = String(ev.path || ev.file_path || "").trim();
    if (pth && isLocalEvidencePath(pth) && IMAGE_EXT_RE.test(pth)) {
      return `/api/journal/evidence-file?path=${encodeURIComponent(pth)}&download=1`;
    }
    return "";
  }

  async function fetchEvidenceSnippet(pathOrUrl, maxLines = 80, maxBytes = 16384) {
    const raw = String(pathOrUrl || "").trim();
    if (!raw) return null;
    const capUrl = cleanCaptureSnippetUrl(raw);
    if (capUrl) {
      if (jState.snippetCache.has(capUrl)) return jState.snippetCache.get(capUrl);
      const qs = `url=${encodeURIComponent(capUrl)}&max_lines=${encodeURIComponent(String(maxLines))}&max_bytes=${encodeURIComponent(String(maxBytes))}`;
      const res = await api(`journal/capture-snippet?${qs}`);
      jState.snippetCache.set(capUrl, res);
      return res;
    }
    if (!isLocalEvidencePath(raw)) return null;
    if (jState.snippetCache.has(raw)) return jState.snippetCache.get(raw);
    const qs = `path=${encodeURIComponent(raw)}&max_lines=${encodeURIComponent(String(maxLines))}&max_bytes=${encodeURIComponent(String(maxBytes))}`;
    const res = await api(`journal/evidence-snippet?${qs}`);
    jState.snippetCache.set(raw, res);
    return res;
  }

  function buildFlatEvidenceItems() {
    const items = [];
    for (const entry of jState.entries) {
      const refs = Array.isArray(entry?.evidence_refs) ? entry.evidence_refs : [];
      refs.forEach((rawEv, idx) => {
        items.push({ entry, evidence: rawEv, evidenceIndex: idx });
      });
    }
    return items;
  }

  function resolveEvidenceItemFromChip(chip) {
    if (!chip) return null;
    const entryId = chip.dataset.jEntryId || "";
    const evIdx = Math.max(0, Number(chip.dataset.jEvIndex || 0));
    const entry = findEntryById(entryId);
    if (!entry) return null;
    const refs = Array.isArray(entry.evidence_refs) ? entry.evidence_refs : [];
    const evidence = refs[evIdx] || refs[0] || null;
    if (!evidence) return null;
    return { entry, evidence, evidenceIndex: evIdx };
  }

  function buildEntriesByIdMap() {
    const map = new Map();
    for (const e of jState.rawEntries) {
      if (e?.id) map.set(e.id, e);
      const rid = rootIdOf(e);
      if (rid && !map.has(rid)) map.set(rid, e);
    }
    return map;
  }

  function buildDeviceLabelByIdMap() {
    const map = new Map();
    for (const d of mergeDeviceOptions()) {
      map.set(d.id, d.display_label || d.alias || d.label || d.id);
    }
    return map;
  }

  function ensureShell() {
    const mount = getMount();
    if (!mount) return null;
    if (shellBuilt) return mount;
    renderShellSkeleton(mount);
    shellBuilt = true;
    syncThemeAndDensity();
    try {
      hoverPeek = createHoverPeek({
        esc,
        resolveImageUrl: resolveEvidenceImageUrl,
        fetchSnippet: fetchEvidenceSnippet,
        formatTimestamp: (val) => formatPractitionerTimestamp(val, getDisplayTimezone()),
        getHoverEnabled: () => Boolean(jState.prefs.hover_preview),
        onPromoteToLightbox: (item) => {
          if (!item || !evidenceViewer) return;
          evidenceViewer.open({
            entry: item.entry,
            evidenceIndex: item.evidenceIndex || 0,
            items: buildFlatEvidenceItems(),
          });
        },
        onQuickOutcome: (entryId, verdict) => {
          if (entryId && verdict) void handleQuickOutcome(entryId, verdict);
        },
      });
    } catch {
      hoverPeek = null;
    }
    try {
      evidenceViewer = createEvidenceLightbox({
        esc,
        api,
        resolveImageUrl: resolveEvidenceImageUrl,
        resolveDownloadUrl: resolveEvidenceDownloadUrl,
        fetchSnippet: fetchEvidenceSnippet,
        formatTimestamp: (val) => formatPractitionerTimestamp(val, getDisplayTimezone()),
        isPeekOpen: () => Boolean(hoverPeek?.isOpen?.()),
        hidePeek: () => hoverPeek?.hide?.(),
        onAutoSave: saveReviewQuietly,
        onReviewSaved: (updatedEntry) => {
          jState.snapshotMaxSeq = null;
          if (!updatedEntry) void loadJournal({ fresh: true });
        },
        onAmendRequested: (entry) => {
          if (entry?.id) {
            jState.focusedEntryId = entry.id;
            const latestNote = entry.effective_note ?? entry.practitioner_note;
            openModal({
              type: "amend",
              entryId: entry.id,
              ...(typeof latestNote === "string" ? { initialNote: latestNote } : {}),
            });
          }
        },
        onRetractRequested: (entry) => {
          if (entry?.id) {
            jState.focusedEntryId = entry.id;
            openModal({ type: "retract", entryId: entry.id });
          }
        },
        onStateChange: ({ open, split } = {}) => {
          const nextSplit = Boolean(open && split);
          if (jState.splitViewOpen !== nextSplit) {
            jState.splitViewOpen = nextSplit;
            renderCtxBar();
          }
        },
        playSound: sfx,
        toast: notify,
      });
    } catch {
      evidenceViewer = null;
    }
    try {
      inspAutoSave = createInspectorAutoSave({
        onAutoSave: saveReviewQuietly,
        debounceMs: 1500,
      });
    } catch {
      inspAutoSave = null;
    }
    bindShellEvents(mount);
    bindGlobalKeys();
    startLiveClock();
    renderAll();
    updateLiveClockEl();
    return mount;
  }

  function syncInspectorWidthAndResizer() {
    const mount = getMount();
    if (!mount) return;
    const insp = queryOne("#ov-inspector-pane", mount);
    const resizer = queryOne("#ov-insp-resizer", mount);
    const isHidden = !jState.inspectorOpen || jState.subView === "environment" || Boolean(insp?.hidden);
    if (resizer) {
      resizer.hidden = isHidden;
      const vw = Number(globalThis.innerWidth) || 1366;
      const dynamicMax = Math.max(INSP_WIDTH_MIN, Math.min(INSP_WIDTH_MAX, Math.floor(vw * 0.52)));
      resizer.setAttribute("aria-valuemin", String(INSP_WIDTH_MIN));
      resizer.setAttribute("aria-valuemax", String(dynamicMax));
    }
    if (jState.inspectorWidthPx !== null) {
      const clamped = clampInspectorWidth(jState.inspectorWidthPx);
      if (clamped !== null) {
        jState.inspectorWidthPx = clamped;
        mount.style.setProperty("--ov-insp-width", `${clamped}px`);
        if (resizer) {
          resizer.setAttribute("aria-valuenow", String(clamped));
          resizer.setAttribute("aria-valuetext", `${clamped} pixels`);
        }
      }
    } else {
      mount.style.removeProperty("--ov-insp-width");
      if (resizer && insp && !isHidden) {
        const curW = Math.round(insp.getBoundingClientRect?.().width || 380);
        const resolvedW = curW > 0 ? (clampInspectorWidth(curW) || 380) : 380;
        resizer.setAttribute("aria-valuenow", String(resolvedW));
        resizer.setAttribute("aria-valuetext", `${resolvedW} pixels (default)`);
      } else if (resizer) {
        resizer.setAttribute("aria-valuenow", "380");
        resizer.setAttribute("aria-valuetext", "380 pixels (default)");
      }
    }
  }

  function renderShellVisibility() {
    const mount = getMount();
    if (!mount || !shellBuilt) return;
    const shell = queryOne("#ov-shell", mount);
    const exportHub = queryOne("#ov-export-hub", mount);
    const tree = queryOne("#ov-tree-pane", mount);
    const insp = queryOne("#ov-inspector-pane", mount);
    const gtdEl = queryOne("#ov-gtd-overview", mount);
    if (shell) shell.hidden = jState.exportOpen;
    if (exportHub) exportHub.hidden = !jState.exportOpen;
    if (tree) tree.hidden = !jState.treeOpen;
    if (insp) insp.hidden = !jState.inspectorOpen || jState.subView === "environment";
    syncInspectorWidthAndResizer();
    const envPane = queryOne("#ov-env-pane", mount);
    const gridScroll = queryOne("#ov-grid-scroll", mount);
    const isEnv = jState.subView === "environment" && !jState.exportOpen;
    if (envPane) envPane.hidden = !isEnv;
    if (gridScroll) gridScroll.hidden = isEnv;
    if (!isEnv) lastEnvRenderKey = "";
    if (gtdEl) gtdEl.hidden = true;
    const whereEl = queryOne("#ov-where-drawer", mount);
    if (whereEl) whereEl.hidden = !jState.whereOpen || jState.exportOpen;
    const qrEl = queryOne("#ov-quick-record", mount);
    if (qrEl) qrEl.hidden = !jState.quickRecordOpen || jState.exportOpen;
    const clockEl = queryOne("#ov-clock-banner", mount);
    if (clockEl) clockEl.hidden = !jState.clockDiscrepancies.length || jState.exportOpen;
    const pendingIntEl = queryOne("#ov-pending-intervention-banner", mount);
    if (pendingIntEl) pendingIntEl.hidden = !resolvePendingInterventionInfo() || jState.exportOpen;
  }

  function focusQuickRecordActivity() {
    const applyFocus = () => {
      const inp = getMount()?.querySelector("#ov-qr-activity");
      if (!inp || inp.disabled) return;
      inp.focus();
      try {
        const len = inp.value.length;
        inp.setSelectionRange(len, len);
      } catch {
        // Ignore selection errors on unsupported input types.
      }
    };
    applyFocus();
    if (typeof requestAnimationFrame === "function") {
      requestAnimationFrame(applyFocus);
    }
  }

  function renderQuickRecord() {
    const mount = getMount();
    const el = mount ? queryOne("#ov-quick-record", mount) : null;
    if (!el) return;
    renderQuickRecordBar({
      esc,
      el,
      open: Boolean(jState.quickRecordOpen && !jState.exportOpen),
      devices: mergeDeviceOptions(),
      apps: mergeAppOptions(),
      sessions: mergeSessionOptions(),
      draft: jState.quickRecord,
      busy: Boolean(jState.quickRecord.busy),
      capturing: Boolean(jState.quickRecord.capturing),
      error: jState.quickRecord.error || "",
    });
  }

  function duplicatePreviousQuickRecord() {
    const qr = jState.quickRecord;
    const prev = qr.lastSubmitted;
    if (!prev || !String(prev.activity || "").trim()) return;
    qr.activity = String(prev.activity || "");
    qr.device_id = String(prev.device_id || "");
    qr.app_name = String(prev.app_name || "");
    qr.error = "";
    saveQuickRecordPrefs({
      device_id: qr.device_id,
      app_name: qr.app_name,
      session_id: qr.session_id || "",
    });
    renderQuickRecord();
    focusQuickRecordActivity();
  }

  function toggleQuickRecord() {
    jState.quickRecordOpen = !jState.quickRecordOpen;
    if (jState.quickRecordOpen && jState.exportOpen) {
      jState.exportOpen = false;
    }
    jState.quickRecord.error = "";
    renderShellVisibility();
    renderCtxBar();
    renderQuickRecord();
    if (jState.quickRecordOpen) {
      focusQuickRecordActivity();
    }
  }

  async function captureQuickRecordScreenshot() {
    const qr = jState.quickRecord;
    const did = String(qr.device_id || "").trim();
    if (!did) {
      qr.error = "Select a registered phone before capturing a screenshot.";
      renderQuickRecord();
      return;
    }
    qr.capturing = true;
    qr.error = "";
    renderQuickRecord();
    try {
      const att = await api("journal/capture-screenshot", { device_id: did });
      qr.attachments = [...(qr.attachments || []), att];
      sfx("ui", "note_logged");
      notify(`Captured screenshot ${att.filename || "screenshot.png"}.`);
    } catch (err) {
      qr.error = err?.message || "Could not capture phone screenshot.";
      notify(qr.error, true);
    } finally {
      qr.capturing = false;
      renderQuickRecord();
    }
  }

  async function saveQuickRecord() {
    const qr = jState.quickRecord;
    if (qr.busy) return;
    const activity = String(qr.activity || "").trim();
    if (!activity) {
      qr.error = "Enter an activity description.";
      renderQuickRecord();
      focusQuickRecordActivity();
      return;
    }
    const devId = String(qr.device_id || "").trim();
    const appName = String(qr.app_name || "").trim();
    const sessId = String(qr.session_id || "").trim();
    const dev = mergeDeviceOptions().find((d) => d.id === devId);
    const sess = sessId ? mergeSessionOptions().find((s) => s.id === sessId) : null;
    const occRaw = String(qr.occurred_at || "").trim();
    const occIso = occRaw ? datetimeLocalToIso(occRaw) : "";
    saveQuickRecordPrefs({ device_id: devId, app_name: appName, session_id: sessId });
    qr.busy = true;
    qr.error = "";
    renderQuickRecord();
    try {
      const created = await api("journal/manual", {
        activity,
        device_id: devId,
        device_label: dev?.label || "",
        app_name: appName,
        session_id: sessId,
        ...(sess?.name ? { session_name: sess.name } : {}),
        ...(sessId ? {} : { unassign_session: true }),
        note: String(qr.note || "").trim(),
        ...(occIso ? { occurred_at: occIso, started_at: occIso, finished_at: occIso, retrospective: true } : {}),
        origin_class: "manual_observation",
        evidence_refs: Array.isArray(qr.attachments) ? qr.attachments : [],
      });
      qr.lastSubmitted = {
        activity,
        device_id: devId,
        app_name: appName,
        session_id: sessId,
      };
      qr.activity = "";
      qr.note = "";
      qr.occurred_at = "";
      qr.attachments = [];
      qr.busy = false;
      sfx("ui", "note_logged");
      await loadJournal({ fresh: true, resetPage: true });
      const hiddenByFilter = Boolean(created?.id && countActiveFilters() > 0 && !findEntryById(created.id));
      if (hiddenByFilter) {
        notify("Activity recorded (hidden by active filters).");
      } else {
        notify(occIso ? "Retrospective activity recorded." : "Activity recorded.");
      }
      focusQuickRecordActivity();
    } catch (err) {
      qr.error = err?.message || "Could not save activity.";
      qr.busy = false;
      notify(qr.error, true);
      focusQuickRecordActivity();
    } finally {
      qr.busy = false;
      renderQuickRecord();
    }
  }

  function copySelectedRowsAsTsv() {
    const rowsToCopy = jState.selectedIds.size > 0
      ? jState.entries.filter((e) => jState.selectedIds.has(e.id))
      : (jState.focusedEntryId ? [findEntryById(jState.focusedEntryId)].filter(Boolean) : []);
    if (!rowsToCopy.length) return false;
    const cols = visibleColumns();
    const tsv = formatRowsAsTsv(rowsToCopy, cols, {
      displayId,
      formatTs: (val) => formatPractitionerTimestamp(val, getDisplayTimezone()),
      activity: effActivity,
      outcome: effOutcome,
      note: effNote,
      stateLabel: (entry) => statePillInfo(entry)?.label || entry?.run_outcome || "",
    });
    if (!tsv) return false;
    const safeTsv = tsv
      .split("\n")
      .map((line) => line.split("\t").map((cell) => neutralizeFormulaCell(cell, { stripControlWhitespace: true })).join("\t"))
      .join("\n");
    const count = rowsToCopy.length;
    if (navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(safeTsv)
        .then(() => notify(`Copied ${count} ${count === 1 ? "row" : "rows"} as TSV.`))
        .catch(() => notify("Clipboard unavailable.", true));
    } else {
      notify("Clipboard unavailable.", true);
    }
    return true;
  }

  function startInlineNoteEdit(entryId, cellEl) {
    const entry = findEntryById(entryId);
    if (!entry || !cellEl) return;
    if (effRetracted(entry)) {
      notify("Cannot edit notes on a removed entry.", true);
      return;
    }
    if (cellEl.querySelector(".ov-notes-inline-input")) return;
    const originalNote = String(effNote(entry) || "");
    const prevHtml = cellEl.innerHTML;
    const input = document.createElement("input");
    input.type = "text";
    input.className = "ov-notes-inline-input";
    input.maxLength = 4000;
    input.value = originalNote;
    input.setAttribute("aria-label", `Edit notes for ${displayId(entry)}`);
    cellEl.innerHTML = "";
    cellEl.appendChild(input);
    input.focus();
    input.select();

    let finished = false;
    const restore = () => {
      if (cellEl.isConnected) cellEl.innerHTML = prevHtml;
    };
    const commit = async () => {
      if (finished) return;
      finished = true;
      const nextNote = input.value.trim();
      if (nextNote === originalNote.trim()) {
        restore();
        return;
      }
      input.disabled = true;
      try {
        await api(`journal/entries/${encodeURIComponent(rootIdOf(entry))}/amend`, {
          reason: "Inline notes edit",
          practitioner_note: nextNote,
          note: nextNote,
          expected_revision: latestRevisionOf(entry),
        });
        sfx("ui", "note_logged");
        notify(`Saved new note version for ${displayId(entry)}.`);
        await loadJournal({ fresh: true });
      } catch (err) {
        restore();
        if (err?.status === 409) {
          notify("Entry was updated elsewhere (revision conflict). Reloaded latest.", true);
        } else {
          notify(err?.message || "Could not update notes.", true);
        }
        await loadJournal({ fresh: true });
      }
    };
    input.addEventListener("keydown", (ev) => {
      ev.stopPropagation();
      if (ev.key === "Enter") {
        ev.preventDefault();
        void commit();
      } else if (ev.key === "Escape") {
        ev.preventDefault();
        finished = true;
        restore();
      }
    });
    input.addEventListener("blur", () => {
      if (!finished) void commit();
    });
  }

  function renderGtdPanel() {
    const mount = getMount();
    const el = mount ? queryOne("#ov-gtd-overview", mount) : null;
    if (el) {
      el.hidden = true;
      el.innerHTML = "";
    }
  }

  function renderAll() {
    syncThemeAndDensity();
    renderShellVisibility();
    renderCtxBar();
    renderToolbar();
    renderGtdPanel();
    renderQuickRecord();
    renderWhereDrawer();
    renderPendingInterventionBanner();
    renderClockBanner();
    syncRefreshButtons();
    renderLiveNewEntriesPill();
    if (jState.exportOpen) {
      renderExportHub();
    } else if (jState.subView === "environment") {
      renderTree();
      renderTimeline();
      renderEnvironmentPane(false);
      renderBatchBar();
      renderPaginationBar();
      renderStatusBar();
      renderInspector();
    } else {
      renderTree();
      renderTimeline();
      renderGrid();
      renderBatchBar();
      renderPaginationBar();
      renderStatusBar();
      renderInspector();
    }
    if (jState.settingsOpen) renderSettingsPopover();
  }

  function renderCtxBar() {
    const mount = getMount();
    const el = mount ? queryOne("#ov-bar-1", mount) : null;
    if (!el) return;
    const live = resolveActiveSession();
    const activeRun = jState.filters.scenario_run_id
      ? jState.runs.find((r) => r.id === jState.filters.scenario_run_id)
      : null;
    renderBarOne({
      esc,
      el,
      activeSession: live,
      activeRun,
      sessions: mergeSessionOptions(),
      runs: jState.runs,
      filters: jState.filters,
      summary: { ...jState.summary, total: jState.totalRows || jState.summary.total },
      treeOpen: Boolean(jState.treeOpen),
      inspectorOpen: Boolean(jState.inspectorOpen),
      exportOpen: Boolean(jState.exportOpen),
      settingsOpen: Boolean(jState.settingsOpen),
      filtersOpen: Boolean(jState.filtersOpen),
      whereOpen: Boolean(jState.whereOpen),
      whereApplied: Boolean(jState.whereApplied),
      quickRecordOpen: Boolean(jState.quickRecordOpen),
      liveUpdating: Boolean(jState.liveRunActive),
      streaming: Boolean(jState.liveRunActive),
      refreshing: Boolean(jState.refreshing),
      activeFilterCount: countActiveFilters(),
      searchValue: jState.filters.search || "",
    });
  }

  function renderTriageStrip() {
    renderCtxBar();
  }

  function renderToolbar() {
    const mount = getMount();
    const el = mount ? queryOne("#ov-bar-2", mount) : null;
    if (!el) return;
    renderBarTwo({
      esc,
      el,
      devices: mergeDeviceOptions(),
      apps: mergeAppOptions(),
      sessions: mergeSessionOptions(),
      runs: jState.runs,
      filters: jState.filters,
      selectedDeviceIds: jState.filters.device_ids,
      activeFilterCount: countActiveFilters(),
      whereOpen: jState.whereOpen,
      whereApplied: Boolean(jState.whereApplied),
      viewMode: jState.viewMode,
      density: jState.prefs.density,
      sortMode: jState.prefs.sort_mode,
      filterOutcomes: FILTER_OUTCOMES,
      tz: getDisplayTimezone(),
    });
  }

  function getWhereInputEl(mount = getMount()) {
    return mount ? queryOne("#ov-where-input", mount) : null;
  }

  function formatOrderByLabel() {
    if (jState.sortSpec?.col) {
      return `ORDER BY ${jState.sortSpec.col} ${String(jState.sortSpec.dir || "DESC").toUpperCase()}`;
    }
    return jState.prefs.sort_mode === "causal"
      ? "ORDER BY causal_order ASC"
      : "ORDER BY occurred_at_utc DESC";
  }

  function syncOrderByPill() {
    const pill = getMount()?.querySelector("#ov-order-by-pill");
    if (!pill) return;
    pill.textContent = formatOrderByLabel();
    pill.title = "Switch entry ordering";
  }

  function syncInlineWhereBar() {
    const mount = getMount();
    const bar = mount ? queryOne("#ov-where-bar", mount) : null;
    if (!bar) return;
    const inp = queryOne("#ov-where-input", bar);
    if (inp && document.activeElement !== inp) {
      inp.value = jState.whereText || "";
    }
    syncOrderByPill();
    const err = jState.whereError;
    let errSlot = queryOne("[data-ov-where-error], .ov-where-error", bar);
    if (err) {
      const msg = `${err.message}${err.position !== undefined && err.position !== null ? ` (pos ${err.position})` : ""}${err.hint ? ` — ${err.hint}` : ""}`;
      if (!errSlot) {
        errSlot = document.createElement("div");
        errSlot.className = "ov-where-error";
        errSlot.setAttribute("role", "alert");
        errSlot.setAttribute("data-ov-where-error", "1");
        bar.append(errSlot);
      }
      errSlot.hidden = false;
      errSlot.textContent = msg;
    } else if (errSlot) {
      errSlot.hidden = true;
      errSlot.textContent = "";
    }
  }

  function renderWhereDrawer() {
    const mount = getMount();
    syncOrderByPill();
    syncInlineWhereBar();
    const el = mount ? queryOne("#ov-where-drawer", mount) : null;
    if (!el) return;
    el.hidden = !jState.whereOpen || jState.exportOpen;
    if (!jState.whereOpen) return;
    renderWhereBar({
      esc,
      el,
      whereText: jState.whereText,
      whereApplied: jState.whereApplied,
      whereOpen: jState.whereOpen,
      whereError: jState.whereError,
      orderByLabel: formatOrderByLabel(),
      sortMode: jState.prefs.sort_mode,
      queryMs: jState.queryMeta?.query_ms,
    });
  }

  let pendingIntFetchInFlight = false;

  function resolvePendingInterventionInfo() {
    const activePend = state?.activeRun?.pending_intervention;
    if (activePend && typeof activePend === "object") {
      return {
        runId: String(activePend.scenario_run_id || state?.activeRun?.id || state?.activeRunId || "").trim(),
        nodeId: String(activePend.node_id || "").trim(),
        stepLabel: String(activePend.node_label || activePend.node_id || "current step").trim(),
        headline: String(activePend.headline || "").trim(),
      };
    }
    if (jState.pendingIntervention && typeof jState.pendingIntervention === "object") {
      return jState.pendingIntervention;
    }
    return null;
  }

  function renderPendingInterventionBanner() {
    const mount = getMount();
    const el = mount ? queryOne("#ov-pending-intervention-banner", mount) : null;
    if (!el) return;
    const info = resolvePendingInterventionInfo();
    el.hidden = !info || jState.exportOpen;
    if (!info) {
      el.innerHTML = "";
      return;
    }
    const stepText = info.stepLabel || info.nodeId || "current step";
    el.innerHTML = `
      <span class="ov-pending-intervention-copy">
        <span class="ov-pill is-warn ov-pending-intervention-badge">Intervention required</span>
        <span>Run paused: operator decision required on <strong>${esc(stepText)}</strong></span>
      </span>
      <button type="button" class="ov-btn ov-btn-primary ov-btn-xs ov-pending-intervention-btn" data-ov-action="return-to-intervention" data-run-id="${esc(info.runId)}" data-node-id="${esc(info.nodeId)}">Return to intervention</button>
    `;
  }

  async function refreshPendingIntervention() {
    if (state?.activeRun?.pending_intervention) {
      const p = state.activeRun.pending_intervention;
      jState.pendingIntervention = {
        runId: String(p.scenario_run_id || state.activeRun?.id || state.activeRunId || "").trim(),
        nodeId: String(p.node_id || "").trim(),
        stepLabel: String(p.node_label || p.node_id || "current step").trim(),
        headline: String(p.headline || "").trim(),
      };
      renderPendingInterventionBanner();
      return;
    }
    const awaitingRun = (state?.activeRun && (String(state.activeRun.state || "").toLowerCase() === "awaiting_intervention" || String(state.activeRun.run_state || "").toLowerCase() === "awaiting_intervention"))
      ? state.activeRun
      : (Array.isArray(jState.runs) ? jState.runs.find((r) => String(r?.state || r?.run_state || "").toLowerCase() === "awaiting_intervention") : null);
    const candidateId = String(awaitingRun?.id || state?.activeRunId || "").trim();
    const shouldFetch = Boolean(awaitingRun && candidateId);
    if (!shouldFetch) {
      if (jState.pendingIntervention) {
        jState.pendingIntervention = null;
        renderPendingInterventionBanner();
      }
      return;
    }
    if (pendingIntFetchInFlight) return;
    pendingIntFetchInFlight = true;
    try {
      const res = await api(`scenario-runs/${encodeURIComponent(candidateId)}/intervention`);
      if (res?.pending) {
        if (state?.activeRun && (!state.activeRun.id || state.activeRun.id === candidateId)) {
          state.activeRun.pending_intervention = res.pending;
          if (res.run_state) state.activeRun.run_state = res.run_state;
        }
        jState.pendingIntervention = {
          runId: String(res.pending.scenario_run_id || candidateId).trim(),
          nodeId: String(res.pending.node_id || "").trim(),
          stepLabel: String(res.pending.node_label || res.pending.node_id || "current step").trim(),
          headline: String(res.pending.headline || "").trim(),
        };
      } else {
        jState.pendingIntervention = null;
      }
      renderPendingInterventionBanner();
    } catch {
      // Leave existing state untouched on transient poll error.
    } finally {
      pendingIntFetchInFlight = false;
    }
  }

  function renderClockBanner() {
    const mount = getMount();
    const el = mount ? queryOne("#ov-clock-banner", mount) : null;
    if (!el) return;
    const count = jState.clockDiscrepancies.length;
    el.hidden = !count || jState.exportOpen;
    if (!count) return;
    el.innerHTML = `
      <span>⚠ Uncalibrated clock discrepancy detected across ${count} causal ${count === 1 ? "link" : "links"}: raw timestamps preserved, zero auto-subtraction.</span>
      <button type="button" class="ov-btn ov-btn-xs" data-ov-action="filter-skew">${jState.filters.clockSkewOnly ? "Show all" : "Inspect conflicts"}</button>
    `;
  }

  function renderTree() {
    const mount = getMount();
    const el = mount ? queryOne("#ov-tree-pane", mount) : null;
    if (!el) return;
    el.hidden = !jState.treeOpen;
    if (!jState.treeOpen) return;
    renderSessionTree({
      esc,
      el,
      sessions: mergeSessionOptions(),
      runs: jState.runs,
      devices: mergeDeviceOptions(),
      entries: jState.rawEntries,
      filters: jState.filters,
      selectedDeviceIds: jState.filters.device_ids,
      selectedCount: jState.selectedIds.size,
      editingDeviceId: jState.editingDeviceId,
      devColorFor,
      purposeMeta,
      effSessionId,
    });
    if (jState.editingDeviceId) {
      requestAnimationFrame(() => el.querySelector(".ov-alias-inline-form input[name='alias']")?.focus());
    }
  }

  function buildEffHelpers() {
    return {
      sessionId: effSessionId,
      sessionName: effSessionName,
      activity: effActivity,
      intended: effIntended,
      outcome: effOutcome,
      note: effNote,
      retracted: effRetracted,
      retractionReason: effRetractionReason,
      latestRev: latestRevisionOf,
      displayId,
      params: effParams,
      origin: effOrigin,
      truthDomain: effTruthDomain,
      expectedArtifact: effExpectedArtifact,
      mediaDescriptor: effMediaDescriptor,
      rootId: rootIdOf,
      error: (entry) => {
        const p = effParams(entry);
        return String(entry?.error || entry?.error_message || p?.error || p?.error_message || p?.reason || "");
      },
    };
  }

  function entriesForSubView() {
    let list = Array.isArray(jState.entries) ? jState.entries : [];
    if (jState.subView === "steps") {
      list = list.filter((e) => Boolean(e?.scenario_run_id || e?.run_id || e?.entry_kind === "automated_action"));
    } else if (jState.subView === "messages") {
      list = list.filter((e) => {
        const dir = String(e?.data_direction || "").toLowerCase();
        if (dir === "outbound" || dir === "inbound" || dir === "bidirectional") return true;
        const txt = `${e?.app_name || ""} ${e?.action_label || ""} ${e?.intended_activity || ""}`.toLowerCase();
        return /messag|whatsapp|signal|telegram|sms|chat|mail|email|call|notif/.test(txt);
      });
    } else if (jState.subView === "artifacts") {
      list = list.filter((e) => Array.isArray(e?.evidence_refs) && e.evidence_refs.length > 0);
    }
    const qRes = String(jState.quickResultFilter || "").trim().toLowerCase();
    if (qRes) {
      list = list.filter((e) => {
        const ro = String(e?.run_outcome || e?.execution_outcome || "").trim().toLowerCase();
        const po = String(effOutcome(e) || "").trim().toLowerCase();
        if (qRes === "passed") return ro === "passed" || ro === "completed" || ro === "succeeded" || ro === "ok" || po === "confirmed";
        if (qRes === "failed") return ro === "failed" || ro === "error" || ro === "timeout" || po === "failed";
        if (qRes === "partial") return ro === "partial" || ro === "uncertain" || ro === "inconclusive" || po === "partial" || po === "unable_to_confirm";
        if (qRes === "manual") return e?.entry_kind === "manual_activity" || ro === "manual";
        if (qRes === "skipped") return ro === "skipped" || ro === "not_attempted" || ro === "not_executed" || ro === "cancelled";
        return true;
      });
    }
    return list;
  }

  function snapPlayheadToEntry(entry) {
    if (!entry) return;
    const raw = entry.started_at || entry.recorded_at || "";
    const ms = raw ? Date.parse(raw) : NaN;
    if (Number.isFinite(ms)) {
      jState.playheadMs = ms;
    }
  }

  function renderTimeline() {
    const mount = getMount();
    if (!mount) return;
    const tlEl = queryOne("#ov-timeline-shell", mount);
    const secEl = queryOne("#ov-journal-section-bar", mount);
    const displayed = entriesForSubView();
    const activeRun = jState.filters.scenario_run_id
      ? jState.runs.find((r) => r.id === jState.filters.scenario_run_id)
      : null;
    if (tlEl) {
      renderTimelinePanel({
        esc,
        el: tlEl,
        entries: jState.entries,
        allEntriesCount: jState.filteredTotal || jState.entries.length,
        activeRun,
        activeSession: resolveActiveSession(),
        focusedEntryId: jState.focusedEntryId,
        subView: jState.subView,
        zoom: jState.timelineZoom,
        collapsed: jState.timelineCollapsed,
        playheadMs: jState.playheadMs,
        timezone: getDisplayTimezone(),
        deviceLabelById: buildDeviceLabelByIdMap(),
        failedFilterActive: jState.quickResultFilter === "failed",
      });
    }
    if (secEl) {
      if (jState.subView === "environment") {
        secEl.hidden = true;
      } else {
        renderJournalSectionBar({
          esc,
          el: secEl,
          shownCount: displayed.length,
          totalCount: jState.filteredTotal || jState.entries.length,
          linkedToTimeline: jState.timelineLinked,
          resultFilter: jState.quickResultFilter,
          subView: jState.subView,
        });
      }
    }
  }

  function renderEnvironmentPane(force = false) {
    const mount = getMount();
    const envEl = mount ? queryOne("#ov-env-pane", mount) : null;
    if (!envEl) return;
    if (jState.subView !== "environment" || jState.exportOpen) {
      envEl.hidden = true;
      return;
    }
    envEl.hidden = false;
    const deviceFilter = jState.filters.device_id
      || (jState.filters.device_ids && jState.filters.device_ids.size === 1 ? Array.from(jState.filters.device_ids)[0] : "");
    const scenarioRunIdFilter = jState.filters.scenario_run_id || "";
    const devList = mergeDeviceOptions();
    const renderKey = `${deviceFilter}|${scenarioRunIdFilter}|${devList.length}`;
    if (!force && lastEnvRenderKey === renderKey) return;
    lastEnvRenderKey = renderKey;
    void import("/modules/observer-panel.js").then(({ renderEnvironmentTab }) => {
      if (!envEl.isConnected || jState.subView !== "environment") return;
      void renderEnvironmentTab(envEl, {
        deviceFilter,
        scenarioRunIdFilter,
        devices: devList,
        token: state?.config?.token || "",
        onOpenSettings: () => document.querySelector("#about-btn")?.click?.(),
        onJumpToEntry: async ({ entryId, scenarioRunId, runId }) => {
          jState.subView = "timeline";
          lastEnvRenderKey = "";
          const localMatch = entryId ? findEntryById(entryId) : null;
          if (localMatch) {
            jState.focusedEntryId = localMatch.id;
            jState.focusedEntry = localMatch;
            jState.inspectorOpen = true;
            renderAll();
            requestAnimationFrame(() => {
              getMount()?.querySelector(`[data-ov-row="${CSS.escape(localMatch.id)}"]`)?.scrollIntoView?.({ block: "center" });
            });
            return;
          }
          if (scenarioRunId || runId) {
            jState.filters.scenario_run_id = String(scenarioRunId || runId || "");
            await reloadFromServer({ resetPage: true, resetSnapshot: true });
            const reloaded = entryId ? findEntryById(entryId) : jState.entries[0];
            if (reloaded) {
              jState.focusedEntryId = reloaded.id;
              jState.focusedEntry = reloaded;
              jState.inspectorOpen = true;
            }
          }
          renderAll();
        },
      });
    }).catch((err) => {
      if (envEl.isConnected) {
        envEl.innerHTML = `<div style="padding:16px;color:var(--puma-bad,#B32B16);">Could not load Environment panel: ${esc(err?.message || "unknown error")}</div>`;
      }
    });
  }

  function renderGrid() {
    const mount = getMount();
    const scroll = mount ? queryOne("#ov-grid-scroll", mount) : null;
    if (!scroll) return;
    const displayedEntries = entriesForSubView();
    const cols = visibleColumns();
    const orderedCols = normalizeColumnOrder(jState.prefs.column_order);
    const colWidths = currentColumnWidths();
    const pinnedColumns = Array.from(jState.prefs.pinned_columns || []);
    renderGridView({
      esc,
      el: scroll,
      entries: displayedEntries,
      cols,
      columnOrder: orderedCols,
      columnWidths: colWidths,
      pinnedColumns,
      activeColFilters: getActiveColFiltersMap(),
      activeFilterCount: countActiveFilters() + (jState.subView !== "timeline" || jState.quickResultFilter ? 1 : 0),
      viewMode: jState.viewMode,
      density: jState.prefs.density,
      selectedIds: jState.selectedIds,
      focusedEntryId: jState.focusedEntryId,
      loading: jState.loadingJournal && !jState.entries.length,
      error: jState.journalError,
      ctx: {
        esc,
        cols,
        columnOrder: orderedCols,
        density: jState.prefs.density,
        tz: getDisplayTimezone(),
        columnWidths: colWidths,
        pinnedColumns,
        platformLogo,
        devColorFor,
        safeAppIcon,
        originChipInfo,
        statePillInfo,
        directions: DIRECTIONS,
        verdictOptions: [
          { key: "unreviewed", label: "Unreviewed" },
          { key: "confirmed", label: "Confirmed" },
          { key: "partial", label: "Partial" },
          { key: "failed", label: "Failed" },
          { key: "unable_to_confirm", label: "Unable" },
        ],
        formatTs: (val) => formatPractitionerTimestamp(val, getDisplayTimezone()),
        formatDur: formatExecDuration,
        entriesById: buildEntriesByIdMap(),
        deviceLabelById: buildDeviceLabelByIdMap(),
        collapsedGroups: jState.collapsedGroups,
        eff: buildEffHelpers(),
      },
    });
    recalculateStickyOffsets(scroll);
    decorateSimulatedLocationRows(scroll, displayedEntries);
  }

  function decorateSimulatedLocationRows(scroll, entries) {
    if (!scroll || !Array.isArray(entries)) return;
    for (const entry of entries) {
      if (!entry?.id) continue;
      const isSim = entry.simulated_location === true;
      const isResidual = entry.residual_location_state_possible === true;
      if (!isSim && !isResidual) continue;
      const tr = scroll.querySelector(`[data-ov-row="${CSS.escape(entry.id)}"]`);
      if (!tr) continue;
      const line = tr.querySelector(".ov-activity-line");
      if (!line) continue;
      if (isSim && !line.querySelector(".ic-sim-loc-badge")) {
        const badge = document.createElement("span");
        badge.className = "ic-sim-loc-badge";
        badge.textContent = "Simulated location";
        badge.title = "Simulated location (not physical travel)";
        line.appendChild(badge);
      }
      if (isResidual && !line.querySelector(".ic-sim-loc-badge.is-residual")) {
        const warnTag = document.createElement("span");
        warnTag.className = "ic-sim-loc-badge is-residual";
        warnTag.textContent = "Residual location possible";
        warnTag.title = "Residual simulated location possible: driver reset was not independently confirmed. Verify or reset device location before physical testing.";
        line.appendChild(warnTag);
      }
    }
  }

  function formatLocationProvValue(val) {
    if (val === null || val === undefined || val === "") return "—";
    if (typeof val === "object") {
      try { return JSON.stringify(val, null, 2); } catch { return String(val); }
    }
    return String(val);
  }

  function decorateSimulatedLocationInspector(el, entry) {
    if (!el || !entry) return;
    const prev = el.querySelector("[data-ic-sim-loc-panel]");
    if (prev) prev.remove();
    const isSim = entry.simulated_location === true;
    const isResidual = entry.residual_location_state_possible === true;
    if (!isSim && !isResidual) return;
    const bodyEl = el.querySelector(".ov-insp-body");
    if (!bodyEl) return;
    const prov = entry.location_provenance && typeof entry.location_provenance === "object"
      ? entry.location_provenance
      : null;
    const provRows = [];
    if (prov) {
      if (prov.planned_source !== undefined && prov.planned_source !== null && prov.planned_source !== "") {
        provRows.push(["Planned source", prov.planned_source, false]);
      }
      if (prov.observed_driver_status !== undefined && prov.observed_driver_status !== null && prov.observed_driver_status !== "") {
        provRows.push(["Observed driver status", prov.observed_driver_status, typeof prov.observed_driver_status === "object"]);
      }
      if (prov.worker_pid !== undefined && prov.worker_pid !== null && prov.worker_pid !== "") {
        provRows.push(["Worker PID", prov.worker_pid, false]);
      }
      if (prov.cleanup_evidence !== undefined && prov.cleanup_evidence !== null && prov.cleanup_evidence !== "") {
        provRows.push(["Cleanup evidence", prov.cleanup_evidence, typeof prov.cleanup_evidence === "object"]);
      }
    }
    const panel = document.createElement("div");
    panel.className = "ic-sim-loc-panel";
    panel.dataset.icSimLocPanel = "1";
    const parts = [];
    if (isSim) {
      parts.push(
        `<div class="ic-sim-loc-head">` +
          `<span class="ic-sim-loc-badge" title="Simulated location (not physical travel)">Simulated location</span>` +
          `<span class="ic-sim-loc-sub">(not physical travel)</span>` +
        `</div>`,
      );
    }
    if (isResidual) {
      parts.push(
        `<div class="ic-residual-loc-warn" role="alert">` +
          `Residual simulated location possible: driver reset was not independently confirmed. Verify or reset device location before physical testing.` +
        `</div>`,
      );
    }
    if (provRows.length) {
      const rowsHtml = provRows.map(([k, v, isObj]) => {
        const text = formatLocationProvValue(v);
        return isObj
          ? `<div class="ov-kv-row"><span class="ov-kv-key">${esc(k)}</span><pre class="ov-json-pre ic-sim-loc-pre">${esc(text)}</pre></div>`
          : `<div class="ov-kv-row"><span class="ov-kv-key">${esc(k)}</span><span class="ov-kv-val">${esc(text)}</span></div>`;
      }).join("");
      parts.push(
        `<details class="ic-sim-loc-prov">` +
          `<summary>Location provenance</summary>` +
          `<div class="ic-sim-loc-prov-body">${rowsHtml}</div>` +
        `</details>`,
      );
    }
    panel.innerHTML = parts.join("");
    bodyEl.insertBefore(panel, bodyEl.firstChild);
  }

  function renderBatchBar() {
    const mount = getMount();
    const el = mount ? queryOne("#ov-batch-bar", mount) : null;
    if (!el) return;
    if (jState.subView === "environment") {
      el.hidden = true;
      return;
    }
    const selectedRows = jState.selectedIds.size > 0
      ? jState.entries.filter((e) => jState.selectedIds.has(e.id))
      : [];
    renderBatchBarView({
      esc,
      el,
      selectedCount: jState.selectedIds.size,
      totalVisible: jState.entries.length,
      busy: Boolean(jState.batchBusy),
      selectedRows,
      columns: visibleColumns(),
      helpers: {
        displayId,
        formatTs: (val) => formatPractitionerTimestamp(val, getDisplayTimezone()),
        activity: effActivity,
        outcome: effOutcome,
        note: effNote,
        stateLabel: (entry) => statePillInfo(entry)?.label || entry?.run_outcome || "",
      },
    });
  }

  function renderPaginationBar() {
    const mount = getMount();
    const el = mount ? queryOne("#ov-pagination-bar", mount) : null;
    if (!el) return;
    if (jState.subView === "environment") {
      el.hidden = true;
      return;
    }
    renderPaginationBarView({
      esc,
      el,
      page: jState.page,
      pageSize: jState.pageSize,
      totalRows: jState.totalRows || jState.summary.total || 0,
      filteredTotal: jState.filteredTotal,
      returnedCount: jState.entries.length,
      loading: jState.loadingJournal,
      error: jState.journalError,
      isFiltered: countActiveFilters() > 0,
      snapshotMaxSeq: jState.snapshotMaxSeq,
    });
  }

  function renderStatusBar() {
    const mount = getMount();
    const el = mount ? queryOne("#ov-status-bar", mount) : null;
    if (!el) return;
    const scopeLabel = RECORD_SCOPES.find((s) => s.value === jState.prefs.record_scope)?.label || jState.prefs.record_scope;
    renderStatusBarView({
      esc,
      el,
      entries: jState.entries,
      total: jState.totalRows || jState.summary.total,
      filteredTotal: jState.filteredTotal,
      selectedCount: jState.selectedIds.size,
      sortMode: jState.prefs.sort_mode,
      recordScope: scopeLabel,
      tz: getDisplayTimezone(),
      clockCount: jState.clockDiscrepancies.length,
      showAudit: jState.prefs.show_system_audit,
      liveClock: formatLiveClockText(),
      error: jState.journalError,
    });
  }

  function renderInspector() {
    const mount = getMount();
    const el = mount ? queryOne("#ov-inspector-pane", mount) : null;
    if (!el) return;
    el.hidden = !jState.inspectorOpen || jState.subView === "environment";
    syncInspectorWidthAndResizer();
    if (!jState.inspectorOpen || jState.subView === "environment") return;
    const entry = findEntryById(jState.focusedEntryId);
    const smartTab = pickSmartInspectorTab(jState.inspectorTab, entry);
    const activeDraft = inspAutoSave?.getDraft?.() || null;
    const draftNote = activeDraft && String(activeDraft.entryId || "") === String(entry?.id || "") && typeof activeDraft.note === "string"
      ? activeDraft.note
      : (entry ? effNote(entry) : "");
    const hasNoteText = Boolean(String(draftNote || "").trim());
    const reviewNotesExpanded = Boolean(
      entry && jState.reviewNotesCollapsedEntryId === entry.id
        ? false
        : (jState.reviewNotesExpanded || hasNoteText),
    );
    renderInspectorView({
      esc,
      el,
      entry,
      tab: smartTab,
      entriesById: buildEntriesByIdMap(),
      verifyCache: jState.verifyCache,
      snippetCache: jState.snippetCache,
      snippetLoading: jState.snippetLoading,
      deviceLabelById: buildDeviceLabelByIdMap(),
      outcomeButtons: OUTCOME_BUTTONS,
      safeAppIcon,
      safeCaptureUrl,
      formatTs: (val) => formatPractitionerTimestamp(val, getDisplayTimezone()),
      formatDur: formatExecDuration,
      devColorFor,
      moreOpen: Boolean(jState.inspMoreOpen),
      eff: buildEffHelpers(),
      snippetExts: SNIPPET_EXTS,
      fileBasename,
      fileExt,
      saveStatus: inspAutoSave?.getStatus?.() || "",
      draft: activeDraft,
      reviewNotesExpanded,
      onAutoLoadSnippet: (target) => {
        const key = cleanCaptureSnippetUrl(target) || String(target || "").trim();
        if (!key || jState.snippetCache.has(key) || jState.snippetLoading.has(key)) return;
        queueMicrotask(() => void loadSnippet(key));
      },
    });
    if (inspAutoSave) {
      inspAutoSave.syncEntry(entry);
      inspAutoSave.attach(el);
    }
    decorateSimulatedLocationInspector(el, entry);
  }

  async function ensureFarmDevicesLoaded() {
    if (jState.farmDevicesLoaded || jState.farmDevicesLoading) return;
    jState.farmDevicesLoading = true;
    try {
      const data = await api("farm/devices?include_archived=true");
      jState.farmDevices = Array.isArray(data?.devices) ? data.devices : (Array.isArray(data) ? data : []);
    } catch {
      jState.farmDevices = [];
    } finally {
      jState.farmDevicesLoading = false;
      jState.farmDevicesLoaded = true;
      if (jState.exportOpen) renderExportHub();
    }
  }

  function renderExportHub() {
    const mount = getMount();
    const el = mount ? queryOne("#ov-export-hub", mount) : null;
    if (!el) return;
    el.hidden = !jState.exportOpen;
    if (!jState.exportOpen) {
      jState.farmDevicesLoaded = false;
      return;
    }
    void ensureFarmDevicesLoaded();
    const ec = jState.exportConfig;
    const devices = mergeDeviceOptions();
    const sessions = mergeSessionOptions();
    el.innerHTML = `
      <div class="ov-export-card">
        <div class="ov-export-head">
          <div class="ov-export-head-titles">
            <h2 class="ov-export-title">Export Hub</h2>
            <div class="ov-muted-cell">${isMacOsViewer()
              ? "Mac-ready exports: HTML report (Safari / Print PDF) and CSV for Numbers selected by default. HTML report requires no Excel."
              : "Export secret-scrubbed ground-truth reports, standalone HTML dossiers, and CASE/UCO JSON-LD provenance bundles. HTML report requires no Excel."}</div>
          </div>
          <div class="ov-export-head-actions">
            <span id="ov-export-count" class="ov-pill is-accent puma-num">${ec.counting ? "Counting…" : `${ec.matchingCount ?? 0} matching entries`}</span>
            <button type="button" class="ov-btn" data-ov-action="toggle-export">Back to Journal</button>
          </div>
        </div>
        <div class="ov-export-body">
          <div class="ov-export-grid-2col">
            <section class="ov-export-col">
              <div class="ov-settings-sec">
                <div class="ov-settings-title">1 · Scope</div>
                <div class="ic-j-scopes" role="radiogroup" aria-label="Export scope">
                  ${EXPORT_SCOPES.map((sc) => `
                    <button type="button" class="ic-j-scope-card${ec.scope === sc.id ? " is-selected" : ""}" data-ov-exp-scope="${esc(sc.id)}" role="radio" aria-checked="${ec.scope === sc.id ? "true" : "false"}">
                      <strong>${esc(sc.title)}</strong>
                      <span class="ov-muted-cell ov-export-card-desc">${esc(sc.desc)}</span>
                    </button>
                  `).join("")}
                </div>
              </div>
              <div class="ov-form-field">
                <div class="ov-filters-group-head">
                  <label>Phones (select one or more)</label>
                  <span class="ov-filters-group-count puma-num">${ec.device_ids.size} / ${devices.length}</span>
                </div>
                <div class="ov-filters-checklist" id="ov-exp-phones">
                  <label class="ov-filters-opt is-all"><input type="checkbox" data-ov-exp-dev-all="1"${devices.length && ec.device_ids.size === devices.length ? " checked" : ""}><span class="ov-filters-opt-label">All phones</span></label>
                  ${devices.map((d) => `<label class="ov-filters-opt"><input type="checkbox" data-ov-exp-dev="${esc(d.id)}"${ec.device_ids.has(d.id) ? " checked" : ""}><span class="ov-dev-dot" style="background:${esc(devColorFor(d.id))};" aria-hidden="true"></span><span class="ov-filters-opt-label">${esc(d.label)}</span></label>`).join("") || `<div class="ov-tree-empty">No phones recorded yet.</div>`}
                </div>
                <div class="ov-muted-cell ov-export-phone-caption">Selected phones always include phone details, OS, primary account, installed apps, state records, and audit logs.</div>
              </div>
              ${ec.scope === "run" ? `
                <div class="ov-form-field">
                  <div class="ov-filters-group-head">
                    <label>Scenario runs (select one or more)</label>
                    <span class="ov-filters-group-count puma-num">${ec.scenario_run_ids.size} / ${jState.runs.length}</span>
                  </div>
                  <div class="ov-filters-checklist" id="ov-exp-runs">
                    <label class="ov-filters-opt is-all"><input type="checkbox" data-ov-exp-run-all="1"${jState.runs.length && ec.scenario_run_ids.size === jState.runs.length ? " checked" : ""}><span class="ov-filters-opt-label">All runs</span></label>
                    ${jState.runs.map((r) => `<label class="ov-filters-opt"><input type="checkbox" data-ov-exp-run="${esc(r.id)}"${ec.scenario_run_ids.has(r.id) ? " checked" : ""}><span class="ov-filters-opt-label">${esc(`${r.scenario_name || r.id} · ${String(r.id).slice(0, 12)}${r.started_at ? " · " + formatPractitionerTimestamp(r.started_at, getDisplayTimezone()) : ""}`)}</span></label>`).join("") || `<div class="ov-tree-empty">No scenario runs yet.</div>`}
                  </div>
                </div>
              ` : ec.scope === "session" ? `
                <div class="ov-form-field">
                  <label for="ov-exp-session">Recording session</label>
                  <select class="ov-select" id="ov-exp-session">
                    <option value="">Choose a recording session…</option>
                    ${sessions.map((s) => `<option value="${esc(s.id)}"${s.id === ec.session_id ? " selected" : ""}>${esc(s.name || s.id)}</option>`).join("")}
                  </select>
                </div>
              ` : ec.scope === "filtered" ? `
                <div class="ov-form-field">
                  <label>Active filters applied</label>
                  <div class="ov-muted-cell">${esc(Object.entries(buildActiveFiltersSummaryObj()).map(([k, v]) => `${k}=${Array.isArray(v) ? v.join(",") : v}`).join(" · ") || "No narrowing filters active: exports all entries in current record scope.")}</div>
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
            </section>
            <section class="ov-export-col">
              <div class="ov-settings-sec">
                <div class="ov-settings-title">2 · Formats</div>
                <div class="ic-j-formats">
                  ${getOrderedExportFormats().map((fmt) => `
                    <label class="ic-j-format-opt">
                      <input type="checkbox" data-ov-exp-fmt="${esc(fmt.id)}"${ec.formats.has(fmt.id) ? " checked" : ""}>
                      <span><strong>${esc(fmt.label)}</strong><br><span class="ov-muted-cell ov-export-card-desc">${esc(fmt.desc)}</span></span>
                    </label>
                  `).join("")}
                </div>
              </div>
              <div class="ov-export-tz-grid">
                <div class="ov-form-field">
                  <label for="ov-exp-tz">Display timezone</label>
                  <select class="ov-select" id="ov-exp-tz">${renderTimezoneOptionsHtml(ec.tz_name)}</select>
                </div>
                <label class="ov-check-row"><input type="checkbox" id="ov-exp-save-tz"${ec.save_default ? " checked" : ""}> Remember as default display timezone</label>
              </div>
            </section>
          </div>
          ${ec.error ? `<div class="ov-form-error" role="alert">${esc(ec.error)}</div>` : ""}
        </div>
        <div class="ov-export-footer">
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
    restoreOverlayFocus("settings");
  }

  function renderSettingsPopover() {
    if (!jState.settingsOpen) {
      overlayNodes.settings?.remove();
      overlayNodes.settings = null;
      return;
    }
    let pop = overlayNodes.settings;
    if (!pop) {
      overlayReturnFocus.settings = document.activeElement;
      pop = document.createElement("div");
      pop.className = "ov-settings-popover";
      pop.setAttribute("role", "dialog");
      pop.setAttribute("aria-label", "View options");
      pop.addEventListener("keydown", (e) => trapDialogTab(pop, e));
      pop.addEventListener("click", (e) => {
        const themeBtn = e.target.closest("[data-ov-set-theme]");
        if (themeBtn) {
          const nextPref = normalizePrefTheme(themeBtn.dataset.ovSetTheme);
          jState.prefs.theme = nextPref;
          if (typeof document !== "undefined") {
            const nextEff = nextPref === "auto" ? (resolveOsDark() ? "dark" : "light") : nextPref;
            document.documentElement.dataset.theme = nextEff;
            document.documentElement.dataset.appearance = nextPref;
            const appEl = document.getElementById("app");
            if (appEl) { appEl.dataset.theme = nextEff; appEl.dataset.appearance = nextPref; }
          }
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
          renderToolbar();
          renderGrid();
          renderSettingsPopover();
          return;
        }
        if (e.target.closest('[data-ov-action="open-global-settings"]')) {
          closeSettingsPopover();
          document.querySelector("#about-btn")?.click?.();
          return;
        }
        const viewBtn = e.target.closest("[data-ov-view]");
        if (viewBtn) {
          switchViewMode(viewBtn.dataset.ovView);
          renderSettingsPopover();
          return;
        }
        const sortBtn = e.target.closest("[data-ov-sort]");
        if (sortBtn) {
          jState.prefs.sort_mode = sortBtn.dataset.ovSort === "causal" ? "causal" : "physical";
          schedulePersistPrefs();
          reloadFromServer({ resetPage: true, resetSnapshot: true });
          renderSettingsPopover();
          return;
        }
        if (e.target.closest('[data-ov-action="toggle-sort"]')) {
          toggleSortMode();
          renderSettingsPopover();
          return;
        }
        if (e.target.closest('[data-ov-action="open-gtd-modal"]')) {
          closeSettingsPopover();
          openModal({ type: "dataset-overview" });
          return;
        }
        if (e.target.closest('[data-ov-action="start-session"]')) {
          closeSettingsPopover();
          openModal({ type: "session-new" });
          return;
        }
        if (e.target.closest('[data-ov-action="stop-session"]')) {
          closeSettingsPopover();
          const live = resolveActiveSession();
          if (live) void stopRecordingSession(live.id, live.name);
          return;
        }
        if (e.target.closest('[data-ov-action="reset-col-order"]')) {
          jState.prefs.column_order = [...DEFAULT_COL_ORDER];
          const curDensity = jState.prefs.density || "clean";
          if (jState.prefs.column_widths_by_density && typeof jState.prefs.column_widths_by_density === "object") {
            jState.prefs.column_widths_by_density[curDensity] = {};
          }
          schedulePersistPrefs();
          renderGrid();
          notify("Column order and widths reset.");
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
          reloadFromServer({ resetPage: true, resetSnapshot: true });
        } else if (t.id === "ov-set-retracted") {
          jState.prefs.show_retracted = Boolean(t.checked);
          schedulePersistPrefs();
          reloadFromServer({ resetPage: true, resetSnapshot: true });
        } else if (t.id === "ov-set-hide-archived") {
          jState.prefs.hide_archived_epochs = Boolean(t.checked);
          schedulePersistPrefs();
          reloadFromServer({ resetPage: true, resetSnapshot: true });
        } else if (t.id === "ov-set-hide-skipped") {
          jState.prefs.hide_skipped = Boolean(t.checked);
          schedulePersistPrefs();
          reloadFromServer({ resetPage: true, resetSnapshot: true });
        } else if (t.dataset?.ovColToggle) {
          const cid = t.dataset.ovColToggle;
          if (t.checked) jState.prefs.hidden_columns.delete(cid);
          else if (GRID_COLUMNS.filter((c) => !jState.prefs.hidden_columns.has(c.id)).length > 1) {
            jState.prefs.hidden_columns.add(cid);
          }
          schedulePersistPrefs();
          renderGrid();
        }
      });
      document.body.append(pop);
      overlayNodes.settings = pop;
    }
    pop.dataset.journalTheme = resolveEffectiveTheme();
    const curTz = getDisplayTimezone();
    const tzOpts = parseTzOptionsFromHtml(renderTimezoneOptionsHtml(curTz));
    const tzLabel = tzOpts.find((o) => o.value === curTz)?.label || curTz;
    renderSettingsPopoverBody({
      esc,
      popoverEl: pop,
      prefs: jState.prefs,
      columns: GRID_COLUMNS,
      viewMode: jState.viewMode,
      sortMode: jState.prefs.sort_mode,
      activeSession: resolveActiveSession(),
      tz: curTz,
      timezone: curTz,
      tzLabel,
      tzList: tzOpts,
    });
    if (!pop.contains(document.activeElement)) {
      requestAnimationFrame(() => pop.querySelector("button, select, input")?.focus());
    }
  }

  function closeCmdPalette() {
    jState.cmdOpen = false;
    jState.cmdQuery = "";
    jState.cmdActiveIdx = 0;
    overlayNodes.cmd?.remove();
    overlayNodes.cmd = null;
    restoreOverlayFocus("cmd");
  }

  function buildCmdItems(qRaw) {
    const q = String(qRaw || "").trim().toLowerCase();
    const switchWorkspace = (mode) => {
      if (typeof window !== "undefined" && typeof window.pumaOpenWorkspace === "function") {
        window.pumaOpenWorkspace(mode);
        return;
      }
      const trigger = document.querySelector(`#workspace-mode-switch [data-workspace-mode="${mode}"]`)
        || document.querySelector(`[data-workspace-mode="${mode}"]`);
      trigger?.click?.();
    };
    const actions = [
      { id: "ws-home", section: "Switch workspace", label: "Home", run: () => switchWorkspace("home") },
      { id: "ws-farm", section: "Switch workspace", label: "Device Manager", run: () => switchWorkspace("farm") },
      { id: "ws-library", section: "Switch workspace", label: "Library", run: () => switchWorkspace("library") },
      { id: "ws-build", section: "Switch workspace", label: "Build (Canvas)", run: () => switchWorkspace("build") },
      { id: "refresh", section: "Actions", label: "Refresh journal", hint: "Latest", run: () => void refresh({ fromUser: true }) },
      ...(jState.selectedIds.size > 0 ? [
        { id: "batch-confirm", section: "Actions", label: "Confirm selected entries", hint: `${jState.selectedIds.size} selected`, run: () => void handleBatchConfirm() },
        { id: "batch-reset", section: "Actions", label: "Reset selected to unreviewed", hint: `${jState.selectedIds.size} selected`, run: () => void handleBatchSetVerdict("unreviewed", { skipFailedExecution: false }) },
      ] : []),
      { id: "bind", section: "Actions", label: "Add selected entries to session…", hint: `${jState.selectedIds.size} selected`, run: () => openModal({ type: "bind", entryIds: Array.from(jState.selectedIds) }) },
      { id: "reset-flt", section: "Actions", label: "Reset all filters", hint: `${countActiveFilters()} active`, run: () => resetAllFilters() },
      { id: "sort", section: "Actions", label: "Switch time order / linked order", hint: jState.prefs.sort_mode === "causal" ? "Linked order" : "Time order", run: () => toggleSortMode() },
      { id: "quick-record", section: "Actions", label: "Toggle quick record bar", hint: "Shift+M", run: () => toggleQuickRecord() },
      { id: "copy-tsv", section: "Actions", label: "Copy selected rows as TSV", hint: "Ctrl+C", run: () => copySelectedRowsAsTsv() },
      { id: "manual", section: "Actions", label: "Add manual note…", run: () => openModal({ type: "manual" }) },
      { id: "export", section: "Actions", label: "Open export hub…", run: () => { jState.exportOpen = true; renderAll(); void refreshExportCount(); } },
      { id: "view-ledger", section: "Views", label: "Switch to Ledger view", run: () => switchViewMode("ledger") },
      { id: "view-runs", section: "Views", label: "Switch to Run-Step outline", run: () => switchViewMode("runs") },
      { id: "view-apps", section: "Views", label: "Switch to App-Grouped view", run: () => switchViewMode("apps") },
      { id: "reset-cols", section: "Layout", label: "Reset column order & widths", run: () => resetColumns() },
      { id: "insp", section: "Layout", label: "Toggle entry inspector", hint: "\\", run: () => toggleInspector() },
      { id: "where", section: "Layout", label: "Toggle filter query box", hint: "Ctrl+L", run: () => toggleWhereDrawer() },
      { id: "shortcuts", section: "Layout", label: "Keyboard shortcuts", run: () => openModal({ type: "shortcuts" }) },
      { id: "theme", section: "Layout", label: "Switch light / dark theme", hint: resolveEffectiveTheme(), run: () => {
        const nextEff = resolveEffectiveTheme() === "dark" ? "light" : "dark";
        jState.prefs.theme = nextEff;
        if (typeof document !== "undefined") {
          document.documentElement.dataset.theme = nextEff;
          document.documentElement.dataset.appearance = nextEff;
          const appEl = document.getElementById("app");
          if (appEl) { appEl.dataset.theme = nextEff; appEl.dataset.appearance = nextEff; }
        }
        schedulePersistPrefs();
        syncThemeAndDensity();
      } },
    ];
    const trimmedRaw = String(qRaw || "").trim();
    const whereDirect = (trimmedRaw && /[=<>~]|\b(?:CONTAINS|LIKE|ILIKE|IN|IS\s+NULL|IS\s+NOT\s+NULL)\b/i.test(trimmedRaw) && parseWhereClient(trimmedRaw)?.ok)
      ? [{
        id: "apply-where-direct",
        section: "WHERE Query",
        label: `Apply WHERE: ${trimmedRaw}`,
        hint: "Enter",
        run: () => { jState.whereOpen = true; jState.exportOpen = false; applyWhereExpression(trimmedRaw); },
      }]
      : [];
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
        jState.focusedEntry = e;
        jState.inspectorOpen = true;
        renderAll();
      },
    }));
    const combined = [...actions, ...recent, ...entries];
    if (!q) return [...actions, ...recent.slice(0, 3), ...entries.slice(0, 5)];
    return [...whereDirect, ...combined.filter((item) => item.label.toLowerCase().includes(q) || String(item.hint || "").toLowerCase().includes(q))].slice(0, 24);
  }

  function renderCmdPalette() {
    if (!jState.cmdOpen) {
      closeCmdPalette();
      return;
    }
    let bd = overlayNodes.cmd;
    if (!bd) {
      overlayReturnFocus.cmd = document.activeElement;
      bd = document.createElement("div");
      bd.className = "ov-cmd-backdrop";
      bd.setAttribute("role", "dialog");
      bd.setAttribute("aria-modal", "true");
      bd.setAttribute("aria-label", "Command palette");
      bd.innerHTML = `
        <div class="ov-cmd-dialog">
          <input class="ov-cmd-input" id="ov-cmd-input" type="search" aria-label="Search commands, queries, or entries" placeholder="Type a command, WHERE query, or JRN ID…">
          <div class="ov-cmd-list" id="ov-cmd-list"></div>
        </div>
      `;
      bd.addEventListener("keydown", (e) => trapDialogTab(bd, e));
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
    if (!jState.modal) overlayReturnFocus.modal = document.activeElement;
    jState.modal = { error: "", ...modal };
    renderModal();
  }

  function closeModal() {
    jState.modal = null;
    overlayNodes.modal?.remove();
    overlayNodes.modal = null;
    restoreOverlayFocus("modal");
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
      bd.addEventListener("keydown", (e) => trapDialogTab(bd, e));
      bd.addEventListener("click", (e) => {
        if (e.target === bd || e.target.closest("[data-ov-modal-close]")) closeModal();
        if (e.target.closest("[data-ov-reload-conflict]")) {
          closeModal();
          void loadJournal({ fresh: true });
        }
        if (e.target.closest("[data-ov-copy-run-logs]")) {
          const txt = bd.querySelector("#ov-run-logs-pre")?.textContent || "";
          navigator.clipboard?.writeText?.(txt)
            .then(() => notify("Copied runner logs."))
            .catch(() => notify("Clipboard unavailable.", true));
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

    if (m.type === "dataset-overview") {
      title = "Dataset overview";
      submitLabel = "";
      body = `<div id="ov-gtd-modal-body"></div>`;
    } else if (m.type === "runner-logs") {
      title = `Runner logs · ${m.scenarioRunId || ""}`;
      submitLabel = "";
      const logContent = m.loading ? "Loading runner logs…" : (m.error ? `Error: ${m.error}` : (m.logText || "No console logs recorded for this run."));
      body = `
        <div class="ov-muted-cell" style="margin-bottom:8px;">${esc(m.summary || "")}</div>
        <pre id="ov-run-logs-pre" class="ov-run-logs-pre puma-mono">${esc(logContent)}</pre>
        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:8px;">
          <button type="button" class="ov-btn" data-ov-copy-run-logs="1">Copy logs</button>
          <button type="button" class="ov-btn ov-btn-primary" data-ov-modal-close="1">Close</button>
        </div>
      `;
    } else if (m.type === "mismatch-recovery") {
      title = "Review version mismatch";
      submitLabel = "";
      const rec = m.recovery || null;
      const counts = rec?.counts || {};
      const items = Array.isArray(rec?.grouped_items) ? rec.grouped_items : (Array.isArray(rec?.version_decisions) ? rec.version_decisions.filter((d) => d?.status && d.status !== "exact_match") : []);
      body = m.loading
        ? `<p class="ov-muted-cell">Inspecting saved run breakdown…</p>`
        : (m.error
          ? `<div class="ov-form-error" role="alert">${esc(m.error)}</div><div style="display:flex;justify-content:flex-end;margin-top:8px;"><button type="button" class="ov-btn" data-ov-modal-close="1">Close</button></div>`
          : `<div style="display:flex;flex-direction:column;gap:10px;">
              <p class="ov-muted-cell">Original run <code>${esc(m.scenarioRunId || rec?.scenario_run_id || "")}</code> stays preserved unchanged. Completed, attempted, and uncertain steps are never replayed automatically.</p>
              <div style="display:flex;gap:8px;flex-wrap:wrap;font-size:12px;">
                <span class="ov-pill is-good">Completed: ${Number(counts.completed ?? (rec?.completed_steps || []).length)}</span>
                <span class="ov-pill is-bad">Failed: ${Number(counts.failed ?? (rec?.failed_steps || []).length)}</span>
                <span class="ov-pill is-warn">Uncertain: ${Number(counts.uncertain ?? (rec?.uncertain_steps || []).length)}</span>
                <span class="ov-pill is-slate">Skipped: ${Number(counts.skipped ?? (rec?.skipped_steps || []).length)}</span>
              </div>
              ${items.length ? `<div style="display:flex;flex-direction:column;gap:6px;">${items.map((it) => `
                <div style="border:1px solid var(--puma-border);border-radius:7px;padding:8px 10px;background:var(--puma-bg-elevated);">
                  <div><strong>${esc(it.app_name || it.app_id || "App")}</strong> · ${esc(it.device_alias || it.device_id || "Phone")}</div>
                  <div style="font-size:12px;">Pinned <code>${esc(it.pinned_version || "unknown")}</code> vs observed <code>${esc(it.observed_version || "unknown")}</code>${it.is_os_derived ? ` <span class="ov-pill is-slate">OS-derived</span>` : ""}</div>
                  ${it.observation_label ? `<div class="ov-muted-cell" style="font-size:11.5px;">${esc(it.observation_label)}</div>` : ""}
                </div>`).join("")}</div>` : ""}
              <div style="display:flex;justify-content:flex-end;gap:8px;">
                <button type="button" class="ov-btn" data-ov-modal-close="1">Close</button>
              </div>
            </div>`);
    } else if (m.type === "manual") {
      title = "Add manual note";
      submitLabel = "Save note";
      const nowLocal = toLocalDatetimeInput();
      const defApp = jState.filters.app_id ? (mergeAppOptions().find((a) => a.id === jState.filters.app_id)?.name || jState.filters.app_id) : "";
      const defSess = jState.filters.session_id || resolveActiveSession()?.id || "";
      body = `
        <div class="ov-form-grid">
          <div class="ov-form-field is-full">
            <label for="ov-m-activity">What happened? *</label>
            <input class="ov-input" id="ov-m-activity" name="activity" required maxlength="400" placeholder="e.g. Verified inbound WhatsApp voice note received">
          </div>
          <div class="ov-form-field">
            <label for="ov-m-dev">Phone</label>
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
            <label for="ov-m-sess">Recording session</label>
            <select class="ov-select" id="ov-m-sess" name="session_id">
              <option value="">None / active session</option>
              ${sessions.map((s) => `<option value="${esc(s.id)}"${s.id === defSess ? " selected" : ""}>${esc(s.name || s.id)}</option>`).join("")}
            </select>
          </div>
          <div class="ov-form-field">
            <label for="ov-m-out">Verdict</label>
            <select class="ov-select" id="ov-m-out" name="practitioner_outcome">
              ${["unreviewed", "confirmed", "partial", "failed", "unable_to_confirm"].map((k) => `<option value="${k}">${esc(OUTCOME_LABELS[k])}</option>`).join("")}
            </select>
          </div>
          <div class="ov-form-field">
            <label for="ov-m-origin">Source type</label>
            <select class="ov-select" id="ov-m-origin" name="origin_choice">
              <option value="manual_observation">Manual note</option>
              <option value="environmental">External / environmental</option>
            </select>
          </div>
          <div class="ov-form-field">
            <label for="ov-m-dir">Direction</label>
            <select class="ov-select" id="ov-m-dir" name="data_direction">
              ${Object.entries(DIRECTIONS).map(([k, d]) => `<option value="${k}">${esc(d.arrow)} ${esc(d.label)}</option>`).join("")}
            </select>
          </div>
          <div class="ov-form-field">
            <label for="ov-m-start">Started at (local)</label>
            <input class="ov-input" id="ov-m-start" name="started_at" type="datetime-local" value="${esc(nowLocal)}">
          </div>
          <div class="ov-form-field">
            <label for="ov-m-end">Finished at (local)</label>
            <input class="ov-input" id="ov-m-end" name="finished_at" type="datetime-local" value="${esc(nowLocal)}">
          </div>
          <div class="ov-form-field">
            <label for="ov-m-art">Expected artefact</label>
            <input class="ov-input" id="ov-m-art" name="expected_artifact" placeholder="Optional database row or file…">
          </div>
          <div class="ov-form-field">
            <label for="ov-m-media">Media description</label>
            <input class="ov-input" id="ov-m-media" name="media_descriptor" placeholder="Optional: voice note 14s, JPEG…">
          </div>
          <div class="ov-form-field is-full">
            <label for="ov-m-note">Notes</label>
            <textarea class="ov-textarea" id="ov-m-note" name="note" maxlength="4000" placeholder="Record factual observations from the phone…"></textarea>
          </div>
          <div class="ov-form-field is-full">
            <label for="ov-manual-files">Attach evidence (screenshots, logs, XML, JSON, CSV, PDF)</label>
            <div class="ov-attach-box">
              <input class="ov-attach-input" id="ov-manual-files" name="evidence_files" type="file" multiple accept=".png,.jpg,.jpeg,.webp,.gif,.log,.txt,.xml,.json,.jsonl,.csv,.pdf">
              <div class="ov-attach-list" id="ov-attach-list"></div>
            </div>
          </div>
        </div>
      `;
    } else if (m.type === "amend") {
      const entry = findEntryById(m.entryId);
      title = `Edit ${entry ? displayId(entry) : "entry"}`;
      submitLabel = "Save new version";
      body = `
        <div class="ov-muted-cell">The original entry stays untouched. Saving creates version v${entry ? latestRevisionOf(entry) + 1 : 2}.</div>
        <div class="ov-form-grid">
          <div class="ov-form-field is-full">
            <label for="ov-am-reason">Reason for edit *</label>
            <input class="ov-input" id="ov-am-reason" name="reason" required placeholder="Why are you saving a new version?">
          </div>
          <div class="ov-form-field is-full">
            <label for="ov-am-act">Activity description</label>
            <input class="ov-input" id="ov-am-act" name="activity" value="${esc(entry ? effActivity(entry) : "")}">
          </div>
          <div class="ov-form-field">
            <label for="ov-am-out">Verdict</label>
            <select class="ov-select" id="ov-am-out" name="practitioner_outcome">
              ${["unreviewed", "confirmed", "partial", "failed", "unable_to_confirm"].map((k) => `<option value="${k}"${entry && effOutcome(entry) === k ? " selected" : ""}>${esc(OUTCOME_LABELS[k])}</option>`).join("")}
            </select>
          </div>
          <div class="ov-form-field">
            <label for="ov-am-art">Expected artefact</label>
            <input class="ov-input" id="ov-am-art" name="expected_artifact" value="${esc(entry ? effExpectedArtifact(entry) : "")}">
          </div>
          <div class="ov-form-field is-full">
            <label for="ov-am-media">Media description</label>
            <input class="ov-input" id="ov-am-media" name="media_descriptor" value="${esc(entry ? effMediaDescriptor(entry) : "")}" placeholder="Optional description of attached media…">
          </div>
          <div class="ov-form-field is-full">
            <label for="ov-am-note">Notes</label>
            <textarea class="ov-textarea" id="ov-am-note" name="note">${esc(typeof m.initialNote === "string" ? m.initialNote : (entry ? effNote(entry) : ""))}</textarea>
          </div>
          <div class="ov-form-field is-full">
            <label for="ov-manual-files">Attach additional evidence files</label>
            <div class="ov-attach-box">
              <input class="ov-attach-input" id="ov-manual-files" name="evidence_files" type="file" multiple accept=".png,.jpg,.jpeg,.webp,.gif,.log,.txt,.xml,.json,.jsonl,.csv,.pdf">
              <div class="ov-attach-list" id="ov-attach-list"></div>
            </div>
          </div>
        </div>
        ${m.conflict ? `<button type="button" class="ov-btn" data-ov-reload-conflict="1">Reload latest version</button>` : ""}
      `;
    } else if (m.type === "retract") {
      const entry = findEntryById(m.entryId);
      title = `Mark ${entry ? displayId(entry) : "entry"} invalid`;
      submitLabel = "Mark invalid";
      body = `
        <div class="ov-muted-cell">Keeps the original entry intact for audit while marking it invalid in the current view.</div>
        <div class="ov-form-field">
          <label for="ov-ret-reason">Reason *</label>
          <textarea class="ov-textarea" id="ov-ret-reason" name="reason" required placeholder="State why this entry is being marked invalid…"></textarea>
        </div>
      `;
    } else if (m.type === "bind") {
      const ids = Array.isArray(m.entryIds) ? m.entryIds : [];
      title = `Add ${ids.length} ${ids.length === 1 ? "entry" : "entries"} to session`;
      submitLabel = "";
      body = buildBindSessionModalHtml({ esc, sessions, selectedIds: ids });
    } else if (m.type === "session-new") {
      title = "Start Recording Session";
      submitLabel = "";
      body = buildStartSessionModalHtml({ esc, purposeOptions: DATASET_PURPOSES });
    } else if (m.type === "edit-alias") {
      const dev = devices.find((d) => d.id === m.deviceId) || { id: m.deviceId, alias: m.deviceId };
      title = "Rename Device Alias";
      submitLabel = "";
      body = buildEditAliasModalHtml({ esc, device: dev });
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
    } else if (m.type === "shortcuts") {
      title = "Keyboard shortcuts";
      body = `
        <div class="ov-shortcut-list" style="display:grid;grid-template-columns:auto 1fr;gap:8px 16px;align-items:center;">
          <span class="ov-kbd">Ctrl+K</span><span>Open command palette</span>
          <span class="ov-kbd">/</span><span>Focus search box</span>
          <span class="ov-kbd">Ctrl+L</span><span>Toggle WHERE filter bar</span>
          <span class="ov-kbd">\\</span><span>Toggle entry inspector</span>
          <span class="ov-kbd">Shift+M</span><span>Toggle quick record bar</span>
          <span class="ov-kbd">j / k / ↑ / ↓</span><span>Move between rows</span>
          <span class="ov-kbd">Space</span><span>Select or deselect focused row</span>
          <span class="ov-kbd">Enter</span><span>Inspect focused row (or enter active cell)</span>
          <span class="ov-kbd">c / p / f / u</span><span>Quick verdict (Confirmed / Partial / Failed / Unable)</span>
          <span class="ov-kbd">Ctrl+C</span><span>Copy selected rows as TSV</span>
          <span class="ov-kbd">Alt+← / Alt+→</span><span>Reorder focused column</span>
          <span class="ov-kbd">Esc</span><span>Close top popover, modal, or drawer</span>
        </div>
      `;
    }

    const selfContainedForm = m.type === "bind" || m.type === "session-new" || m.type === "edit-alias" || m.type === "dataset-overview" || m.type === "shortcuts" || m.type === "runner-logs" || m.type === "mismatch-recovery";
    const modalWidthCls = m.type === "dataset-overview" ? "ov-modal ov-modal-wide" : "ov-modal";
    bd.innerHTML = selfContainedForm ? `
      <div class="${modalWidthCls}">
        <div class="ov-modal-head">
          <h2>${esc(title)}</h2>
          <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-modal-close="1" aria-label="Close">×</button>
        </div>
        <div class="ov-modal-body">
          ${body}
          ${m.error ? `<div class="ov-form-error" role="alert">${esc(m.error)}</div>` : ""}
        </div>
      </div>
    ` : `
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
    if (m.type === "dataset-overview") {
      const host = bd.querySelector("#ov-gtd-modal-body");
      if (host) {
        renderGtdOverview({
          esc,
          el: host,
          devices: mergeDeviceOptions(),
          apps: mergeAppOptions(),
          activeSession: resolveActiveSession(),
          runs: jState.runs,
          entries: jState.rawEntries,
          timezone: getDisplayTimezone(),
          expanded: true,
          purposeMeta,
          safeAppIcon,
        });
      }
    }
    const fileInput = bd.querySelector("#ov-manual-files");
    const fileListEl = bd.querySelector("#ov-attach-list");
    if (fileInput && fileListEl) {
      fileInput.addEventListener("change", () => {
        const files = Array.from(fileInput.files || []);
        fileListEl.innerHTML = files.map((f) => `<span class="ov-attach-chip">${esc(f.name)} (${Math.max(1, Math.round(f.size / 1024))} KB)</span>`).join("");
      });
    }
    bd.querySelector("#ov-modal-form, #ov-start-session-form, #ov-bind-session-form, #ov-edit-alias-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      void handleModalSubmit(new FormData(e.currentTarget), e.currentTarget);
    });
    requestAnimationFrame(() => bd.querySelector("input:not([readonly]):not([type='file']), textarea:not([readonly]), select")?.focus());
  }

  function readFileAsBase64(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => {
        const res = String(reader.result || "");
        const idx = res.indexOf(",");
        resolve(idx >= 0 ? res.slice(idx + 1) : res);
      };
      reader.onerror = () => reject(new Error(`Could not read ${file.name}.`));
      reader.readAsDataURL(file);
    });
  }

  async function collectModalAttachments(formEl) {
    const input = formEl?.querySelector?.("#ov-manual-files");
    const files = input ? Array.from(input.files || []) : [];
    const out = [];
    for (const f of files.slice(0, 12)) {
      const content_base64 = await readFileAsBase64(f);
      out.push({ filename: f.name, content_base64 });
    }
    return out;
  }

  async function handleModalSubmit(fd, formEl) {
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
        const attachments = await collectModalAttachments(formEl);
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
          attachments,
        });
        notify(attachments.length ? `Saved note with ${attachments.length} file${attachments.length === 1 ? "" : "s"}.` : "Manual note saved.");
        closeModal();
        await loadJournal({ fresh: true, resetPage: true });
      } else if (m.type === "amend") {
        const entry = findEntryById(m.entryId);
        if (!entry) throw new Error("Entry not found.");
        const reason = String(fd.get("reason") || "").trim();
        if (!reason) throw new Error("Provide a reason for this edit.");
        const attachments = await collectModalAttachments(formEl);
        await api(`journal/entries/${encodeURIComponent(rootIdOf(entry))}/amend`, {
          reason,
          activity: String(fd.get("activity") || "").trim(),
          practitioner_outcome: String(fd.get("practitioner_outcome") || "unreviewed"),
          expected_artifact: String(fd.get("expected_artifact") || "").trim(),
          media_descriptor: String(fd.get("media_descriptor") || "").trim(),
          note: String(fd.get("note") || "").trim(),
          expected_revision: latestRevisionOf(entry),
          attachments,
        });
        notify(`Saved new version of ${displayId(entry)}.`);
        closeModal();
        await loadJournal({ fresh: true });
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
        await loadJournal({ fresh: true });
      } else if (m.type === "bind") {
        if (!m.entryIds?.length) throw new Error("Select at least one journal entry.");
        await api("journal/bind-session", {
          entry_ids: m.entryIds,
          session_id: String(fd.get("session_id") || "").trim(),
          reason: String(fd.get("reason") || "").trim(),
        });
        notify(`Updated session binding for ${m.entryIds.length} ${m.entryIds.length === 1 ? "entry" : "entries"}.`);
        closeModal();
        await Promise.all([loadJournal({ fresh: true }), loadSessions()]);
      } else if (m.type === "session-new") {
        const rawName = String(fd.get("name") || "").trim() || `Session ${new Date().toISOString().slice(0, 16).replace("T", " ")}`;
        const envNotes = String(fd.get("environment_notes") || "").trim();
        await startRecordingSession(rawName, fd.get("dataset_purpose"));
        if (envNotes && jState.activeSession?.id) {
          try {
            await api(`journal/sessions/${encodeURIComponent(jState.activeSession.id)}/gtd`, {
              dataset_purpose: String(fd.get("dataset_purpose") || "actions_exploratory"),
              environment_snapshot: { notes: envNotes },
            });
          } catch { /* non-fatal */ }
        }
        closeModal();
      } else if (m.type === "edit-alias") {
        const nextAlias = String(fd.get("alias") || "").trim();
        if (!nextAlias) throw new Error("Enter a device alias.");
        await saveDeviceAlias(m.deviceId, nextAlias);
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
        await loadJournal({ fresh: true });
      } else if (m.type === "save-preset") {
        const name = String(fd.get("name") || "").trim();
        if (!name) throw new Error("Enter a preset name.");
        const whereClause = String(m.whereClause || "").trim();
        const payload = {
          name,
          where: whereClause,
          where_clause: whereClause,
          record_scope: jState.prefs.record_scope,
          sort_spec: [{ col: "started_at", dir: "desc" }],
        };
        const savedObj = await api("journal/saved-filters", payload);
        const normSaved = normalizeSavedFilterRecord(savedObj && typeof savedObj === "object" ? savedObj : payload);
        if (normSaved) {
          jState.savedFilters = [
            normSaved,
            ...jState.savedFilters.filter((sf) => sf.id !== normSaved.id && !(sf.name.toLowerCase() === normSaved.name.toLowerCase() && (sf.where || sf.where_clause) === normSaved.where)),
          ];
          persistSavedFiltersToStorage(jState.savedFilters);
        }
        notify(`Saved filter "${name}".`);
        closeModal();
        renderWhereDrawer();
        if (jState.filtersOpen) renderFiltersPopover();
        void loadFilterMetadata();
      }
    } catch (err) {
      jState.modal = { ...jState.modal, error: err?.message || "Action failed.", conflict: err?.status === 409 };
      renderModal();
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function saveDeviceAlias(deviceId, nextAlias) {
    const cleanId = String(deviceId || "").trim();
    const cleanAlias = String(nextAlias || "").trim();
    if (!cleanId || !cleanAlias) throw new Error("Provide a device alias (1-80 characters).");
    await api("device-label", { id: cleanId, alias: cleanAlias });
    jState.editingDeviceId = "";
    if (state && Array.isArray(state.devices)) {
      const target = state.devices.find((d) => d.id === cleanId);
      if (target) target.alias = cleanAlias;
    }
    sfx("ui", "note_logged");
    notify(`Renamed device to "${cleanAlias}".`);
    await loadJournal({ fresh: true });
  }

  function jumpToEntry(targetId) {
    const target = findEntryById(targetId);
    if (!target) {
      notify("Linked entry is not loaded in the current record scope.", true);
      return;
    }
    if (!jState.entries.some((e) => e.id === target.id)) {
      jState.filters = {
        device_id: "",
        device_ids: new Set(),
        app_id: "",
        app_ids: new Set(),
        exec_states: new Set(),
        verdicts: new Set(),
        evidence_mode: "",
        col_text: { id: "", activity: "", notes: "" },
        ts_from: "",
        ts_to: "",
        session_id: "",
        scenario_run_id: "",
        outcome: "",
        outcomes: new Set(),
        search: "",
        triage: "",
        clockSkewOnly: false,
      };
      reloadFromServer({ resetPage: true, resetSnapshot: true });
      notify(`Cleared active filters to jump to ${displayId(target)}.`);
    }
    jState.exportOpen = false;
    jState.focusedEntryId = target.id;
    jState.inspectorOpen = true;
    renderAll();
    requestAnimationFrame(() => {
      const rowEl = getMount()?.querySelector(`[data-ov-row="${CSS.escape(target.id)}"]`);
      if (rowEl) {
        const parentDetails = rowEl.closest("details.ov-app-section");
        if (parentDetails && !parentDetails.open) parentDetails.open = true;
        rowEl.scrollIntoView({ block: "center", behavior: "smooth" });
        rowEl.classList.add("ov-flash-jump");
        rowEl.focus({ preventScroll: true });
        setTimeout(() => rowEl.classList.remove("ov-flash-jump"), 1600);
      }
    });
  }

  async function handleBatchSetVerdict(outcomeKey, { entryIds = null, skipFailedExecution = false } = {}) {
    const cleanOutcome = String(outcomeKey || "").trim().toLowerCase();
    const allowed = new Set(["confirmed", "partial", "failed", "unable_to_confirm", "unreviewed"]);
    if (!allowed.has(cleanOutcome) || jState.batchBusy) return;
    const ids = Array.isArray(entryIds) && entryIds.length ? entryIds : Array.from(jState.selectedIds);
    if (!ids.length) return;
    jState.batchBusy = true;
    renderBatchBar();
    let ok = 0;
    let skipped = 0;
    let failed = 0;
    let retried = 0;
    const failedIds = new Set();
    let lastError = "";
    try {
      for (const id of ids) {
        const entry = findEntryById(id);
        if (!entry || effRetracted(entry)) {
          skipped += 1;
          continue;
        }
        if (skipFailedExecution && (execStateKey(entry) === "failed" || String(entry.run_outcome || "").toLowerCase() === "failed")) {
          skipped += 1;
          continue;
        }
        try {
          const result = await postEntryOutcomeWithRetry(entry, cleanOutcome, effNote(entry));
          if (result?.retried) retried += 1;
          ok += 1;
        } catch (err) {
          failed += 1;
          failedIds.add(id);
          lastError = err?.message || "Update failed.";
          console.warn("[journal] Batch verdict update failed for", id, err);
        }
      }
      if (!Array.isArray(entryIds)) {
        if (failed === 0) {
          jState.selectedIds.clear();
        } else {
          jState.selectedIds = failedIds;
        }
      }
      if (ok > 0) sfx("ui", "note_logged");
      const label = OUTCOME_LABELS[cleanOutcome] || cleanOutcome;
      const details = [];
      if (skipped) details.push(`${skipped} skipped`);
      if (failed) details.push(`${failed} failed`);
      if (retried) details.push(`${retried} retried`);
      const suffix = details.length ? ` (${details.join(", ")})` : "";
      const summaryMsg = cleanOutcome === "unreviewed"
        ? `Reset ${ok} ${ok === 1 ? "entry" : "entries"} to ${label}${suffix}.`
        : `Set ${ok} ${ok === 1 ? "entry" : "entries"} to ${label}${suffix}.`;
      notify(failed > 0 && ok === 0 ? `${summaryMsg} ${lastError}`.trim() : summaryMsg, failed > 0);
      announce(summaryMsg);
      await loadJournal({ fresh: true });
    } catch (err) {
      notify(err?.message || "Could not complete batch update.", true);
      await loadJournal({ fresh: true });
    } finally {
      jState.batchBusy = false;
      renderBatchBar();
    }
  }

  async function handleBatchConfirm() {
    await handleBatchSetVerdict("confirmed", { skipFailedExecution: true });
  }

  function inspectEntryById(entryId, { focusNote = false } = {}) {
    const entry = findEntryById(entryId);
    if (!entry) return;
    if (entry.id !== jState.focusedEntryId) void inspAutoSave?.flush?.();
    jState.focusedEntryId = entry.id;
    jState.focusedEntry = entry;
    if (jState.timelineLinked) snapPlayheadToEntry(entry);
    jState.exportOpen = false;
    jState.inspectorOpen = true;
    jState.inspMoreOpen = false;
    if (focusNote) {
      jState.inspectorTab = "record";
      jState.reviewNotesExpanded = true;
      jState.reviewNotesCollapsedEntryId = "";
      saveReviewNotesExpandedPref(true);
    }
    schedulePersistPrefs();
    renderShellVisibility();
    renderCtxBar();
    renderTimeline();
    renderInspector();
    const mount = getMount();
    if (mount) {
      mount.querySelectorAll("[data-ov-row]").forEach((tr) => {
        const isMatch = tr.dataset.ovRow === entry.id;
        tr.classList.toggle("is-focused", isMatch);
        tr.setAttribute("tabindex", isMatch ? "0" : "-1");
        tr.setAttribute("aria-selected", isMatch ? "true" : "false");
      });
    }
    renderInspector();
    if (focusNote) {
      requestAnimationFrame(() => {
        const noteEl = getMount()?.querySelector(".ov-insp-review-note");
        noteEl?.focus?.();
      });
    }
  }

  function jumpToCanvasStep(entry, overrides = {}) {
    const runId = String(overrides.runId || entry?.scenario_run_id || entry?.run_id || "").trim();
    const scenarioId = String(overrides.scenarioId || entry?.scenario_id || "").trim();
    const stepId = String(overrides.stepId || entry?.node_id || entry?.step_id || "").trim();
    if (!stepId && runId && typeof onJumpToCanvasRun === "function") {
      onJumpToCanvasRun(runId);
      return;
    }
    if (typeof onJumpToCanvasStep === "function") {
      onJumpToCanvasStep({ runId, scenarioId, stepId, entry: entry || null });
      return;
    }
    if (!runId && !stepId) {
      notify("No Canvas step linked to this entry.");
      return;
    }
    notify("Canvas step navigation is not available in this view.");
  }

  function normalizePinColId(colIdRaw) {
    const c = String(colIdRaw || "").trim();
    if (c === "ts") return "timestamp";
    if (c === "phone") return "device";
    if (c === "verdict") return "review";
    return c;
  }

  function togglePinColumn(colIdRaw) {
    const cid = normalizePinColId(colIdRaw);
    if (!cid || cid === "chk" || cid === "inspect") return;
    const prevPinned = jState.prefs.pinned_columns instanceof Set ? jState.prefs.pinned_columns : new Set();
    const wasPinned = prevPinned.has(cid);
    const nextPinnedList = gridTogglePinColumn(Array.from(prevPinned), cid);
    jState.prefs.pinned_columns = new Set(nextPinnedList);
    if (!wasPinned && jState.prefs.pinned_columns.has(cid)) {
      const curOrder = normalizeColumnOrder(jState.prefs.column_order);
      const rest = curOrder.filter((id) => id !== cid);
      const pinnedPrefix = [];
      const unpinnedRest = [];
      for (const id of rest) {
        if (jState.prefs.pinned_columns.has(id)) pinnedPrefix.push(id);
        else unpinnedRest.push(id);
      }
      jState.prefs.column_order = [...pinnedPrefix, cid, ...unpinnedRest];
    }
    schedulePersistPrefs();
    renderGrid();
    const lbl = GRID_COLUMNS.find((c) => c.id === cid)?.label || cid;
    notify(wasPinned ? `Unpinned column ${lbl}.` : `Pinned column ${lbl}.`);
  }

  function hideColumn(colIdRaw) {
    const cid = normalizePinColId(colIdRaw);
    if (!cid || cid === "chk" || cid === "inspect") return;
    const currentlyVisible = GRID_COLUMNS.filter((c) => !jState.prefs.hidden_columns.has(c.id));
    if (currentlyVisible.length <= 1) {
      notify("At least one column must remain visible.", true);
      return;
    }
    jState.prefs.hidden_columns = new Set(gridHideColumn(Array.from(jState.prefs.hidden_columns), cid));
    jState.prefs.pinned_columns?.delete?.(cid);
    schedulePersistPrefs();
    renderGrid();
    const lbl = GRID_COLUMNS.find((c) => c.id === cid)?.label || cid;
    notify(`Hidden column ${lbl}.`);
  }

  function resetColumns() {
    jState.prefs.column_order = [...DEFAULT_COL_ORDER];
    jState.prefs.hidden_columns.clear();
    jState.prefs.pinned_columns?.clear?.();
    const curDensity = jState.prefs.density || "clean";
    jState.prefs.column_widths_by_density = gridResetColumnWidths(jState.prefs.column_widths_by_density, curDensity);
    schedulePersistPrefs();
    renderGrid();
    notify("Column order and widths reset.");
  }

  function resolveCellWhereFilter(entry, colIdRaw, cellEl) {
    const colId = normalizePinColId(colIdRaw);
    if (!entry || !colId) return null;
    if (colId === "device") {
      const val = String(entry.device_label || entry.device_display_label || entry.device_id || "").trim();
      return val ? { field: "device", colLabel: "Phone", value: val } : null;
    }
    if (colId === "app") {
      const val = String(entry.app_name || entry.app_id || "").trim();
      return val ? { field: "app", colLabel: "App", value: val } : null;
    }
    if (colId === "review") {
      const val = effOutcome(entry);
      return val ? { field: "review", colLabel: "Verdict", value: val } : null;
    }
    if (colId === "state" || colId === "execution") {
      const val = String(entry.run_outcome || execStateKey(entry) || "").trim();
      return val ? { field: "outcome", colLabel: "Execution", value: val } : null;
    }
    if (colId === "activity") {
      const val = effActivity(entry).trim();
      return val ? { field: "activity", colLabel: "Activity", value: val } : null;
    }
    if (colId === "notes") {
      const val = effNote(entry).trim();
      return val ? { field: "note", colLabel: "Notes", value: val } : null;
    }
    if (colId === "id") {
      const val = String(entry.id || "").trim();
      return val ? { field: "id", colLabel: "ID", value: val } : null;
    }
    if (colId === "timestamp") {
      const val = String(entry.started_at || entry.recorded_at || "").trim();
      return val ? { field: "occurred_at", colLabel: "Time", value: val } : null;
    }
    void cellEl;
    return null;
  }

  function appendWhereClause(clause) {
    const clean = String(clause || "").trim();
    if (!clean) return;
    const existing = String(jState.whereApplied || "").trim();
    const next = (!existing || existing === "__clock_skew__")
      ? clean
      : `(${existing}) AND ${clean}`;
    const check = parseWhereClient(next);
    if (check && check.ok === false) {
      notify(check.error || "Could not build filter clause.", true);
      return;
    }
    jState.whereOpen = true;
    applyWhereExpression(next);
  }

  function closeCtxMenu() {
    const menu = ctxMenuEl || document.getElementById("ov-ctx-menu");
    if (!menu && !jState.ctxMenuOpen) return false;
    jState.ctxMenuOpen = false;
    if (menu) {
      menu.hidden = true;
      menu.innerHTML = "";
    }
    ctxMenuEl = null;
    const ret = ctxMenuReturnFocus;
    ctxMenuReturnFocus = null;
    if (ret && ret.isConnected && typeof ret.focus === "function") {
      try { ret.focus({ preventScroll: true }); } catch { /* ignore */ }
    }
    return true;
  }

  function openCtxMenu({ event, rowEl, cellEl }) {
    const entryId = rowEl?.dataset?.ovRow || "";
    const entry = findEntryById(entryId);
    if (!entry) return;
    event.preventDefault();
    event.stopPropagation();
    closeFilterPopovers();
    closeSettingsPopover();
    hoverPeek?.hide?.();
    closeCtxMenu();

    ctxMenuReturnFocus = document.activeElement;
    if (entry.id !== jState.focusedEntryId) {
      void inspAutoSave?.flush?.();
      jState.focusedEntryId = entry.id;
      jState.focusedEntry = entry;
      const mount = getMount();
      if (mount) {
        mount.querySelectorAll("[data-ov-row]").forEach((tr) => {
          const isMatch = tr.dataset.ovRow === entry.id;
          tr.classList.toggle("is-focused", isMatch);
          tr.setAttribute("tabindex", isMatch ? "0" : "-1");
        });
      }
    }

    const colIdRaw = String(cellEl?.dataset?.ovCol || cellEl?.dataset?.colId || cellEl?.getAttribute?.("data-col-id") || "").trim();
    const normColId = normalizePinColId(colIdRaw);
    const colLabel = GRID_COLUMNS.find((c) => c.id === normColId)?.label || normColId || "column";
    const isDataCol = Boolean(normColId && normColId !== "chk" && normColId !== "inspect");
    const isPinned = isDataCol && Boolean(jState.prefs.pinned_columns?.has?.(normColId));
    const retracted = effRetracted(entry);
    const hasEvidence = Array.isArray(entry.evidence_refs) && entry.evidence_refs.length > 0;
    const filterInfo = isDataCol ? resolveCellWhereFilter(entry, colIdRaw, cellEl) : null;
    const inSelection = jState.selectedIds.has(entry.id) && jState.selectedIds.size > 1;
    const verdictTargets = inSelection ? Array.from(jState.selectedIds) : [entry.id];
    const verdictSuffix = inSelection ? ` (${verdictTargets.length})` : "";
    const copyCount = jState.selectedIds.size > 0 && jState.selectedIds.has(entry.id) ? jState.selectedIds.size : 1;
    const rawCellValue = (() => {
      if (!cellEl) return "";
      const dataVal = cellEl.dataset?.cellVal ?? cellEl.getAttribute?.("data-cell-val");
      if (dataVal !== null && dataVal !== undefined && String(dataVal).trim() !== "") {
        return String(dataVal).trim();
      }
      const sel = cellEl.querySelector?.("select");
      if (sel) return String(sel.value || "").trim();
      const txt = String(cellEl.textContent || "").replace(/\s+/g, " ").trim();
      return txt === "—" ? "" : txt;
    })();
    const hasCanvasStep = Boolean(entry.scenario_run_id || entry.run_id || entry.node_id || entry.step_id);

    const items = [];
    items.push({ id: "inspect", label: "Inspect entry", action: () => inspectEntryById(entry.id) });
    if (hasEvidence) {
      items.push({
        id: "open-evidence",
        label: "Open evidence…",
        action: () => {
          evidenceViewer?.open?.({
            entry,
            evidenceIndex: 0,
            items: buildFlatEvidenceItems(),
          });
        },
      });
    }
    items.push({ sep: true });
    items.push({
      id: "v-confirmed",
      label: `Set verdict${verdictSuffix}: Confirmed`,
      disabled: retracted,
      action: () => {
        if (verdictTargets.length > 1) void handleBatchSetVerdict("confirmed", { entryIds: verdictTargets, skipFailedExecution: false });
        else void handleQuickOutcome(entry.id, "confirmed");
      },
    });
    items.push({
      id: "v-partial",
      label: `Set verdict${verdictSuffix}: Partial`,
      disabled: retracted,
      action: () => {
        if (verdictTargets.length > 1) void handleBatchSetVerdict("partial", { entryIds: verdictTargets, skipFailedExecution: false });
        else void handleQuickOutcome(entry.id, "partial");
      },
    });
    items.push({
      id: "v-failed",
      label: `Set verdict${verdictSuffix}: Failed`,
      disabled: retracted,
      action: () => {
        if (verdictTargets.length > 1) void handleBatchSetVerdict("failed", { entryIds: verdictTargets, skipFailedExecution: false });
        else void handleQuickOutcome(entry.id, "failed");
      },
    });
    items.push({
      id: "v-unreviewed",
      label: `Set verdict${verdictSuffix}: Reset to unreviewed`,
      disabled: retracted,
      action: () => {
        if (verdictTargets.length > 1) void handleBatchSetVerdict("unreviewed", { entryIds: verdictTargets, skipFailedExecution: false });
        else void handleQuickOutcome(entry.id, "unreviewed");
      },
    });

    if (filterInfo) {
      const lit = escapeWhereLiteral(filterInfo.value);
      const shortVal = truncateMenuLabel(filterInfo.value, 26);
      items.push({ sep: true });
      items.push({
        id: "filter-eq",
        label: `Filter by: ${filterInfo.colLabel} = '${shortVal}'`,
        action: () => appendWhereClause(`${filterInfo.field} = '${lit}'`),
      });
      items.push({
        id: "filter-neq",
        label: `Filter by: ${filterInfo.colLabel} != '${shortVal}'`,
        action: () => appendWhereClause(`${filterInfo.field} != '${lit}'`),
      });
    }

    items.push({ sep: true });
    items.push({
      id: "copy-selected",
      label: `Copy selected (${copyCount})`,
      hint: "Ctrl+C",
      action: () => {
        if (jState.selectedIds.size > 0 && jState.selectedIds.has(entry.id)) {
          copySelectedRowsAsTsv();
        } else {
          const tsv = formatRowsAsTsv([entry], visibleColumns(), {
            displayId,
            formatTs: (val) => formatPractitionerTimestamp(val, getDisplayTimezone()),
            activity: effActivity,
            outcome: effOutcome,
            note: effNote,
            stateLabel: (row) => statePillInfo(row)?.label || row?.run_outcome || "",
          });
          if (tsv && navigator.clipboard?.writeText) {
            navigator.clipboard.writeText(tsv)
              .then(() => notify("Copied 1 row as TSV."))
              .catch(() => notify("Clipboard unavailable.", true));
          }
        }
      },
    });
    if (rawCellValue) {
      items.push({
        id: "copy-cell",
        label: "Copy cell value",
        action: () => {
          navigator.clipboard?.writeText?.(neutralizeFormulaCell(rawCellValue))
            .then(() => notify("Copied cell value."))
            .catch(() => notify("Clipboard unavailable.", true));
        },
      });
    }
    items.push({
      id: "export-selected",
      label: "Export selected…",
      action: () => {
        if (!jState.selectedIds.size) jState.selectedIds.add(entry.id);
        jState.exportConfig.scope = "selected";
        jState.exportOpen = true;
        renderAll();
        void refreshExportCount();
      },
    });

    if (isDataCol) {
      items.push({ sep: true });
      items.push({
        id: "pin-col",
        label: isPinned ? `Unpin column (${colLabel})` : `Pin column (${colLabel})`,
        action: () => togglePinColumn(normColId),
      });
      items.push({
        id: "hide-col",
        label: `Hide column (${colLabel})`,
        action: () => hideColumn(normColId),
      });
      items.push({
        id: "reset-cols",
        label: "Reset columns",
        action: () => resetColumns(),
      });
    }

    items.push({ sep: true });
    items.push({
      id: "add-note",
      label: "Add observation / note…",
      disabled: retracted,
      action: () => inspectEntryById(entry.id, { focusNote: true }),
    });
    if (hasCanvasStep) {
      items.push({
        id: "jump-canvas",
        label: "Open Canvas step →",
        action: () => jumpToCanvasStep(entry),
      });
    }

    // Reuse #ov-ctx-menu from shell skeleton when available so there is strictly one element in the DOM.
    let menu = document.getElementById("ov-ctx-menu");
    const createdFresh = !menu;
    if (!menu) {
      menu = document.createElement("div");
      menu.id = "ov-ctx-menu";
      menu.className = "ov-ctx-menu puma-ctx-menu";
      menu.setAttribute("role", "menu");
      document.body.append(menu);
    } else {
      menu.className = "ov-ctx-menu puma-ctx-menu";
      if (menu.parentElement !== document.body) {
        document.body.append(menu);
      }
    }
    menu.hidden = false;
    menu.setAttribute("aria-label", `Actions for ${displayId(entry)}`);
    menu.dataset.journalTheme = resolveEffectiveTheme();
    menu.removeAttribute("style");

    const actionMap = new Map();
    menu.innerHTML = items.map((item) => {
      if (item.sep) {
        return `<div class="ov-ctx-sep puma-ctx-sep" role="separator"></div>`;
      }
      actionMap.set(item.id, item.action);
      const dis = item.disabled ? " disabled" : "";
      const dangerCls = item.danger ? " is-danger" : "";
      return `<button type="button" class="ov-ctx-item puma-ctx-item${dangerCls}" role="menuitem" data-ov-ctx-item="${esc(item.id)}"${dis}><span class="ov-ctx-item-label">${esc(item.label)}</span>${item.hint ? `<span class="ov-kbd ov-ctx-item-hint">${esc(item.hint)}</span>` : ""}</button>`;
    }).join("");
    menu._ovCtxActions = actionMap;

    if (createdFresh || !menu.dataset.ovCtxBound) {
      menu.dataset.ovCtxBound = "1";
      menu.addEventListener("click", (ev) => {
        const btn = ev.target.closest?.("[data-ov-ctx-item]");
        if (!btn || btn.disabled) return;
        ev.stopPropagation();
        const fn = menu._ovCtxActions?.get?.(btn.dataset.ovCtxItem);
        closeCtxMenu();
        fn?.();
      });
      menu.addEventListener("keydown", (ev) => {
        const enabledBtns = Array.from(menu.querySelectorAll(".ov-ctx-item:not([disabled])"));
        if (!enabledBtns.length) return;
        const idx = enabledBtns.indexOf(document.activeElement);
        if (ev.key === "Escape") {
          ev.preventDefault();
          ev.stopPropagation();
          closeCtxMenu();
        } else if (ev.key === "ArrowDown") {
          ev.preventDefault();
          enabledBtns[(idx + 1) % enabledBtns.length]?.focus();
        } else if (ev.key === "ArrowUp") {
          ev.preventDefault();
          enabledBtns[(idx - 1 + enabledBtns.length) % enabledBtns.length]?.focus();
        } else if (ev.key === "Home") {
          ev.preventDefault();
          enabledBtns[0]?.focus();
        } else if (ev.key === "End") {
          ev.preventDefault();
          enabledBtns[enabledBtns.length - 1]?.focus();
        }
      });
    }
    ctxMenuEl = menu;
    jState.ctxMenuOpen = true;
    ctxMenuOpenedAt = typeof performance !== "undefined" && typeof performance.now === "function" ? performance.now() : Date.now();

    const vw = globalThis.innerWidth || 1366;
    const vh = globalThis.innerHeight || 768;
    const bottomClearance = 48; // 38px #workspace-switcher-bar + 10px margin
    const maxMenuH = Math.max(120, vh - 56);
    const mw = menu.offsetWidth || 260;
    const mh = Math.min(menu.offsetHeight || 280, maxMenuH);
    const left = Math.max(8, Math.min(vw - mw - 8, event.clientX));
    const top = Math.max(8, Math.min(vh - mh - bottomClearance, event.clientY));
    menu.style.left = `${Math.round(left)}px`;
    menu.style.top = `${Math.round(top)}px`;

    if (!ctxMenuBound && typeof document !== "undefined") {
      ctxMenuBound = true;
      document.addEventListener("scroll", (scrollEv) => {
        if (!jState.ctxMenuOpen) return;
        const now = typeof performance !== "undefined" && typeof performance.now === "function" ? performance.now() : Date.now();
        if (now - ctxMenuOpenedAt < 180) return;
        if (ctxMenuEl && scrollEv?.target && typeof ctxMenuEl.contains === "function" && ctxMenuEl.contains(scrollEv.target)) return;
        closeCtxMenu();
      }, true);
      window.addEventListener("resize", () => closeCtxMenu());
    }
    requestAnimationFrame(() => menu.querySelector(".ov-ctx-item:not([disabled])")?.focus({ preventScroll: true }));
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
    syncOrderByPill();
    reloadFromServer({ resetPage: true, resetSnapshot: true });
    announce(`Ordering set to ${jState.prefs.sort_mode === "causal" ? "Causal topological" : "Physical UTC"}.`);
  }

  function toggleInspector() {
    if (jState.inspectorOpen) void inspAutoSave?.flush?.();
    jState.inspectorOpen = !jState.inspectorOpen;
    if (jState.inspectorOpen) {
      jState.exportOpen = false;
      if (!findEntryById(jState.focusedEntryId) && jState.entries.length > 0) {
        jState.focusedEntryId = jState.entries[0].id;
        jState.focusedEntry = jState.entries[0];
      }
    }
    schedulePersistPrefs();
    renderShellVisibility();
    renderCtxBar();
    renderToolbar();
    renderInspector();
  }

  function positionFloatingPopover(pop, anchorEl) {
    if (!pop || !anchorEl) return;
    const rect = anchorEl.getBoundingClientRect();
    const vw = globalThis.innerWidth || 1366;
    const vh = globalThis.innerHeight || 768;
    const pw = pop.offsetWidth || 260;
    const ph = pop.offsetHeight || 220;
    const left = Math.max(8, Math.min(vw - pw - 8, rect.left));
    const top = (rect.bottom + ph + 8 <= vh) ? rect.bottom + 4 : Math.max(8, rect.top - ph - 4);
    pop.style.position = "fixed";
    pop.style.left = `${Math.round(left)}px`;
    pop.style.top = `${Math.round(top)}px`;
    pop.style.zIndex = "9600";
  }

  function closeDeviceFilterPopover() {
    if (!jState.deviceFilterOpen && !overlayNodes.deviceFilter) return false;
    jState.deviceFilterOpen = false;
    overlayNodes.deviceFilter?.remove();
    overlayNodes.deviceFilter = null;
    const btn = getMount()?.querySelector("#ov-flt-device-btn");
    if (btn) btn.setAttribute("aria-expanded", "false");
    return true;
  }

  function closeColFilterPopover() {
    if (!jState.colFilterOpen && !overlayNodes.colFilter) return false;
    jState.colFilterOpen = "";
    overlayNodes.colFilter?.remove();
    overlayNodes.colFilter = null;
    return true;
  }

  function closeFiltersPopover() {
    if (!jState.filtersOpen && !overlayNodes.filtersPop) return false;
    jState.filtersOpen = false;
    overlayNodes.filtersPop?.remove();
    overlayNodes.filtersPop = null;
    const btn = getMount()?.querySelector("#ov-filters-btn");
    if (btn) btn.setAttribute("aria-expanded", "false");
    return true;
  }

  function renderFiltersPopover(anchorOverride = null, focusSaved = false) {
    if (!jState.filtersOpen) {
      closeFiltersPopover();
      return;
    }
    closeDeviceFilterPopover();
    closeColFilterPopover();
    let pop = overlayNodes.filtersPop;
    if (!pop) {
      pop = document.createElement("div");
      pop.className = "ov-filters-pop";
      pop.setAttribute("role", "dialog");
      pop.setAttribute("aria-label", "Filters");
      pop.addEventListener("change", (e) => {
        const t = e.target;
        if (t.dataset?.ovFpDevAll) {
          jState.filters.device_ids.clear();
          syncDeviceIdFromSet();
          reloadFromServer({ resetPage: true, resetSnapshot: true });
          renderFiltersPopover();
        } else if (t.dataset?.ovFpDev) {
          toggleDeviceIdFilter(t.dataset.ovFpDev);
          renderFiltersPopover();
        } else if (t.dataset?.ovFpAppAll) {
          jState.filters.app_ids.clear();
          jState.filters.app_id = "";
          reloadFromServer({ resetPage: true, resetSnapshot: true });
          renderFiltersPopover();
        } else if (t.dataset?.ovFpAppChk) {
          const v = t.dataset.ovFpAppChk;
          if (jState.filters.app_ids.has(v)) jState.filters.app_ids.delete(v);
          else jState.filters.app_ids.add(v);
          jState.filters.app_id = jState.filters.app_ids.size === 1 ? Array.from(jState.filters.app_ids)[0] : "";
          reloadFromServer({ resetPage: true, resetSnapshot: true });
          renderFiltersPopover();
        } else if (t.dataset?.ovFpOutcomeAll) {
          jState.filters.outcomes.clear();
          jState.filters.outcome = "";
          reloadFromServer({ resetPage: true, resetSnapshot: true });
          renderFiltersPopover();
        } else if (t.dataset?.ovFpOutcomeChk) {
          const v = t.dataset.ovFpOutcomeChk;
          if (jState.filters.outcomes.has(v)) jState.filters.outcomes.delete(v);
          else jState.filters.outcomes.add(v);
          jState.filters.outcome = jState.filters.outcomes.size === 1 ? Array.from(jState.filters.outcomes)[0] : "";
          reloadFromServer({ resetPage: true, resetSnapshot: true });
          renderFiltersPopover();
        }
      });
      pop.addEventListener("click", (e) => {
        const tr = e.target.closest("[data-ov-fp-triage]");
        if (tr) {
          const k = tr.dataset.ovFpTriage;
          jState.filters.triage = (k === "total" || jState.filters.triage === k) ? "" : k;
          reloadFromServer({ resetPage: true, resetSnapshot: true });
          renderFiltersPopover();
          return;
        }
        const delBtn = e.target.closest("[data-ov-del-filter]");
        if (delBtn) {
          e.stopPropagation();
          void deleteSavedFilterById(delBtn.dataset.ovDelFilter);
          return;
        }
        const savedBtn = e.target.closest("[data-ov-fp-saved]");
        if (savedBtn) {
          e.preventDefault();
          e.stopPropagation();
          const expr = savedBtn.getAttribute("data-ov-fp-saved") || "";
          closeFiltersPopover();
          applyWhereExpression(expr);
          return;
        }
        const presetBtn = e.target.closest("[data-ov-preset]");
        if (presetBtn) {
          const expr = presetBtn.dataset.ovPreset || "";
          closeFiltersPopover();
          applyWhereExpression(expr);
          return;
        }
        if (e.target.closest('[data-ov-fp-act="where"]')) {
          closeFiltersPopover();
          toggleWhereDrawer();
        } else if (e.target.closest('[data-ov-fp-act="save-current-where"]')) {
          const expr = (getWhereInputEl()?.value || jState.whereApplied || jState.whereText || "").trim();
          closeFiltersPopover();
          if (!expr) { notify("Enter a WHERE expression first."); return; }
          openModal({ type: "save-preset", whereClause: expr });
        } else if (e.target.closest('[data-ov-fp-act="reset"]')) {
          resetAllFilters();
        } else if (e.target.closest('[data-ov-fp-act="done"]')) {
          closeFiltersPopover();
        }
      });
      document.body.append(pop);
      overlayNodes.filtersPop = pop;
    }
    pop.dataset.journalTheme = resolveEffectiveTheme();
    const devs = mergeDeviceOptions();
    const apps = mergeAppOptions();
    const tri = jState.filters.triage;
    const tItems = [
      { k: "total", l: "All", c: jState.summary.total || 0 },
      { k: "unreviewed", l: "Unreviewed", c: jState.summary.unreviewed || 0 },
      { k: "confirmed", l: "Confirmed", c: jState.summary.confirmed || 0 },
      { k: "partial", l: "Partial", c: jState.summary.partial || 0 },
      { k: "failed", l: "Failed", c: jState.summary.failed || 0 },
      { k: "manual", l: "Manual", c: jState.summary.manual || 0 },
    ];
    pop.innerHTML = renderFiltersPopoverHtml({
      esc,
      triageItems: tItems,
      triage: tri,
      summary: { ...jState.summary, total: jState.totalRows || jState.summary.total },
      devices: devs,
      apps,
      outcomes: FILTER_OUTCOMES.filter((o) => o.value),
      filters: jState.filters,
      selectedDevices: jState.filters.device_ids,
      selectedApps: jState.filters.app_ids,
      selectedOutcomes: jState.filters.outcomes,
      savedFilters: jState.savedFilters,
      devColorFor,
    });
    const bodyEl = pop.querySelector(".ov-filters-pop-body");
    if (bodyEl && !pop.querySelector("#ov-fp-saved")) {
      const hasWhereDraft = Boolean(String(jState.whereApplied || jState.whereText || "").trim());
      if (hasWhereDraft) {
        const saveSec = document.createElement("div");
        saveSec.className = "ov-filters-sec";
        saveSec.id = "ov-fp-saved";
        saveSec.innerHTML = `<button type="button" class="ov-btn ov-btn-xs" data-ov-fp-act="save-current-where">Save current WHERE…</button>`;
        const whereSec = bodyEl.lastElementChild;
        if (whereSec) bodyEl.insertBefore(saveSec, whereSec);
        else bodyEl.append(saveSec);
      }
    }
    const anchor = anchorOverride || getMount()?.querySelector("#ov-filters-btn");
    if (anchor) {
      if (anchor.id === "ov-filters-btn") anchor.setAttribute("aria-expanded", "true");
      positionFloatingPopover(pop, anchor);
    }
    if (focusSaved) {
      requestAnimationFrame(() => pop.querySelector("#ov-fp-saved")?.scrollIntoView?.({ block: "nearest" }));
    }
  }

  async function deleteSavedFilterById(fid) {
    const cleanId = String(fid || "").trim();
    if (!cleanId) return;
    const prev = jState.savedFilters.slice();
    const localNext = prev.filter((sf) => sf.id !== cleanId);
    jState.savedFilters = localNext;
    persistSavedFiltersToStorage(localNext);
    renderWhereDrawer();
    if (jState.filtersOpen) renderFiltersPopover();
    try {
      const nextList = await removeSavedFilter(api, cleanId, { token: state?.config?.token || "" });
      if (Array.isArray(nextList)) {
        const merged = nextList.map(normalizeSavedFilterRecord).filter(Boolean);
        jState.savedFilters = merged;
        persistSavedFiltersToStorage(merged);
      }
      renderWhereDrawer();
      if (jState.filtersOpen) renderFiltersPopover();
      notify("Removed saved filter.");
    } catch (err) {
      notify(err?.message || "Could not remove saved filter on server; removed locally.", true);
    }
  }

  function closeFilterPopovers() {
    const a = closeDeviceFilterPopover();
    const b = closeColFilterPopover();
    const c = closeFiltersPopover();
    const d = closeCtxMenu();
    return a || b || c || d;
  }

  function resetAllFilters() {
    const hadWhere = Boolean(String(jState.whereApplied || "").trim());
    closeFilterPopovers();
    jState.filters = {
      device_id: "",
      device_ids: new Set(),
      app_id: "",
      app_ids: new Set(),
      exec_states: new Set(),
      verdicts: new Set(),
      evidence_mode: "",
      col_text: { id: "", activity: "", notes: "" },
      ts_from: "",
      ts_to: "",
      session_id: "",
      scenario_run_id: "",
      outcome: "",
      outcomes: new Set(),
      search: "",
      triage: "",
      clockSkewOnly: false,
    };
    jState.exportConfig.device_id = "";
    jState.quickResultFilter = "";
    jState.subView = "timeline";
    jState.whereText = "";
    jState.whereApplied = "";
    jState.whereError = null;
    if (hadWhere) {
      schedulePersistPrefs();
    }
    reloadFromServer({ resetPage: true, resetSnapshot: true });
    notify("All filters reset.");
    announce("All filters reset.");
  }

  function toggleDeviceIdFilter(did) {
    const id = String(did || "").trim();
    if (!id) return;
    if (jState.filters.device_ids.has(id)) jState.filters.device_ids.delete(id);
    else jState.filters.device_ids.add(id);
    syncDeviceIdFromSet();
    reloadFromServer({ resetPage: true, resetSnapshot: true });
    if (jState.deviceFilterOpen) renderDeviceFilterPopover();
  }

  function renderDeviceFilterPopover() {
    if (!jState.deviceFilterOpen) {
      closeDeviceFilterPopover();
      return;
    }
    closeColFilterPopover();
    let pop = overlayNodes.deviceFilter;
    if (!pop) {
      pop = document.createElement("div");
      pop.className = "ov-multi-pop";
      pop.setAttribute("role", "dialog");
      pop.setAttribute("aria-label", "Filter by phones");
      pop.addEventListener("change", (e) => {
        const t = e.target;
        if (t.dataset?.ovDevAll) {
          jState.filters.device_ids.clear();
          syncDeviceIdFromSet();
          reloadFromServer({ resetPage: true, resetSnapshot: true });
          renderDeviceFilterPopover();
        } else if (t.dataset?.ovDevChk) {
          toggleDeviceIdFilter(t.dataset.ovDevChk);
        }
      });
      pop.addEventListener("click", (e) => {
        if (e.target.closest('[data-ov-dev-act="clear"]')) {
          jState.filters.device_ids.clear();
          syncDeviceIdFromSet();
          reloadFromServer({ resetPage: true, resetSnapshot: true });
          renderDeviceFilterPopover();
        } else if (e.target.closest('[data-ov-dev-act="done"]')) {
          closeDeviceFilterPopover();
        }
      });
      document.body.append(pop);
      overlayNodes.deviceFilter = pop;
    }
    pop.dataset.journalTheme = resolveEffectiveTheme();
    const devs = mergeDeviceOptions();
    const allChecked = jState.filters.device_ids.size === 0;
    pop.innerHTML = `
      <div class="ov-multi-pop-head">
        <strong>Phones</strong>
        <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-dev-act="done" aria-label="Close phone filter">×</button>
      </div>
      <div class="ov-multi-pop-body">
        <label class="ov-multi-pop-item ov-multi-pop-all">
          <input type="checkbox" data-ov-dev-all="1"${allChecked ? " checked" : ""}>
          <span class="ov-multi-pop-text"><span class="ov-multi-pop-name">All phones</span></span>
        </label>
        ${devs.map((d) => {
          const id = String(d?.id || "");
          const lbl = d?.display_label || d?.alias || d?.label || d?.model || id;
          const sub = [d?.model, d?.transport].filter(Boolean).join(" · ");
          const checked = jState.filters.device_ids.has(id);
          return `<label class="ov-multi-pop-item">
            <input type="checkbox" data-ov-dev-chk="${esc(id)}"${checked ? " checked" : ""}>
            <span class="ov-dev-dot" style="background:${esc(devColorFor(id))};" aria-hidden="true"></span>
            <span class="ov-multi-pop-text">
              <span class="ov-multi-pop-name">${esc(lbl)}</span>
              ${sub ? `<span class="ov-multi-pop-sub">${esc(sub)}</span>` : ""}
            </span>
          </label>`;
        }).join("")}
      </div>
      <div class="ov-multi-pop-foot">
        <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-dev-act="clear"${allChecked ? " disabled" : ""}>Clear</button>
        <button type="button" class="ov-btn ov-btn-primary ov-btn-xs" data-ov-dev-act="done">Done</button>
      </div>
    `;
    const anchor = getMount()?.querySelector("#ov-flt-device-btn");
    if (anchor) {
      anchor.setAttribute("aria-expanded", "true");
      positionFloatingPopover(pop, anchor);
    }
  }

  function clearSingleColumnFilter(colId) {
    const k = colId === "ts" ? "timestamp" : colId;
    const f = jState.filters;
    if (k === "device") { f.device_ids.clear(); syncDeviceIdFromSet(); }
    else if (k === "app") { f.app_ids.clear(); f.app_id = ""; }
    else if (k === "state") { f.exec_states.clear(); }
    else if (k === "review") { f.verdicts.clear(); }
    else if (k === "evidence") { f.evidence_mode = ""; }
    else if (k === "timestamp") { f.ts_from = ""; f.ts_to = ""; }
    else if (k === "id" || k === "activity" || k === "notes") { f.col_text[k] = ""; }
    reloadFromServer({ resetPage: true, resetSnapshot: true });
  }

  function renderColFilterPopover() {
    const rawCol = jState.colFilterOpen;
    if (!rawCol) {
      closeColFilterPopover();
      return;
    }
    const colId = rawCol === "ts" ? "timestamp" : rawCol;
    closeDeviceFilterPopover();
    let pop = overlayNodes.colFilter;
    if (!pop) {
      pop = document.createElement("div");
      pop.className = "ov-col-filter-pop puma-pop";
      pop.setAttribute("role", "dialog");
      pop.setAttribute("aria-label", "Filter column");
      pop.addEventListener("input", (e) => {
        const t = e.target;
        const cid = jState.colFilterOpen === "ts" ? "timestamp" : jState.colFilterOpen;
        if (t.dataset?.ovCfText) {
          const key = t.dataset.ovCfText;
          jState.filters.col_text[key] = t.value || "";
          scheduleColTextReload();
        } else if (t.dataset?.ovCfDate) {
          if (t.dataset.ovCfDate === "from") jState.filters.ts_from = t.value || "";
          else jState.filters.ts_to = t.value || "";
          scheduleColTextReload();
        }
        void cid;
      });
      pop.addEventListener("change", (e) => {
        const t = e.target;
        if (t.dataset?.ovCfSet && t.dataset?.ovCfVal !== undefined) {
          const kind = t.dataset.ovCfSet;
          const val = t.dataset.ovCfVal;
          const setRef = kind === "device" ? jState.filters.device_ids
            : kind === "app" ? jState.filters.app_ids
            : kind === "state" ? jState.filters.exec_states
            : kind === "review" ? jState.filters.verdicts
            : null;
          if (setRef) {
            if (t.checked) setRef.add(val);
            else setRef.delete(val);
            if (kind === "device") syncDeviceIdFromSet();
            if (kind === "app") jState.filters.app_id = "";
            reloadFromServer({ resetPage: true, resetSnapshot: true });
            renderColFilterPopover();
          }
        } else if (t.dataset?.ovCfEv !== undefined) {
          jState.filters.evidence_mode = t.value || "";
          reloadFromServer({ resetPage: true, resetSnapshot: true });
          renderColFilterPopover();
        }
      });
      pop.addEventListener("click", (e) => {
        const actBtn = e.target.closest("[data-ov-cf-act]");
        if (!actBtn) return;
        const act = actBtn.dataset.ovCfAct;
        if (act === "close") closeColFilterPopover();
        else if (act === "clear-col") {
          clearSingleColumnFilter(jState.colFilterOpen);
          renderColFilterPopover();
        } else if (act === "reset-all") {
          resetAllFilters();
        }
      });
      document.body.append(pop);
      overlayNodes.colFilter = pop;
    }
    pop.dataset.journalTheme = resolveEffectiveTheme();
    const colMeta = GRID_COLUMNS.find((c) => c.id === colId) || { id: colId, label: colId };
    pop.setAttribute("aria-label", `Filter by ${colMeta.label}`);
    let bodyHtml = "";
    if (colId === "id" || colId === "activity" || colId === "notes") {
      const curVal = jState.filters.col_text[colId] || "";
      bodyHtml = `<label class="ov-settings-title" for="ov-cf-text-input">Contains text</label>
        <input type="search" id="ov-cf-text-input" class="ov-col-filter-input" data-ov-cf-text="${esc(colId)}" value="${esc(curVal)}" placeholder="Type to filter ${esc(colMeta.label.toLowerCase())}…">`;
    } else if (colId === "timestamp") {
      bodyHtml = `<div class="ov-col-filter-dates">
        <label class="ov-settings-title">From date (UTC)<input type="date" class="ov-col-filter-input" data-ov-cf-date="from" value="${esc(jState.filters.ts_from || "")}"></label>
        <label class="ov-settings-title">To date (UTC)<input type="date" class="ov-col-filter-input" data-ov-cf-date="to" value="${esc(jState.filters.ts_to || "")}"></label>
      </div>`;
    } else if (colId === "device") {
      const devs = mergeDeviceOptions();
      bodyHtml = devs.map((d) => {
        const id = String(d?.id || "");
        const lbl = d?.display_label || d?.alias || d?.label || id;
        const checked = jState.filters.device_ids.has(id);
        return `<label class="ov-col-filter-opt"><input type="checkbox" data-ov-cf-set="device" data-ov-cf-val="${esc(id)}"${checked ? " checked" : ""}><span class="ov-dev-dot" style="background:${esc(devColorFor(id))};" aria-hidden="true"></span><span>${esc(lbl)}</span></label>`;
      }).join("") || `<div class="ov-tree-empty">No phones recorded.</div>`;
    } else if (colId === "app") {
      const apps = mergeAppOptions();
      bodyHtml = apps.map((a) => {
        const val = String(a?.id || a?.name || "");
        const lbl = a?.name || val;
        const checked = jState.filters.app_ids.has(val);
        return `<label class="ov-col-filter-opt"><input type="checkbox" data-ov-cf-set="app" data-ov-cf-val="${esc(val)}"${checked ? " checked" : ""}><span>${esc(lbl)}</span></label>`;
      }).join("") || `<div class="ov-tree-empty">No apps recorded.</div>`;
    } else if (colId === "state") {
      const opts = [
        { k: "passed", l: "Passed" },
        { k: "failed", l: "Failed" },
        { k: "skipped", l: "Skipped" },
        { k: "partial", l: "Partial" },
        { k: "inconclusive", l: "Inconclusive" },
        { k: "manual", l: "Manual" },
        { k: "retracted", l: "Removed" },
      ];
      bodyHtml = opts.map((o) => `<label class="ov-col-filter-opt"><input type="checkbox" data-ov-cf-set="state" data-ov-cf-val="${esc(o.k)}"${jState.filters.exec_states.has(o.k) ? " checked" : ""}><span>${esc(o.l)}</span></label>`).join("");
    } else if (colId === "review") {
      const opts = [
        { k: "unreviewed", l: "Unreviewed" },
        { k: "confirmed", l: "Confirmed" },
        { k: "partial", l: "Partial" },
        { k: "failed", l: "Failed" },
        { k: "unable_to_confirm", l: "Unable" },
      ];
      bodyHtml = opts.map((o) => `<label class="ov-col-filter-opt"><input type="checkbox" data-ov-cf-set="review" data-ov-cf-val="${esc(o.k)}"${jState.filters.verdicts.has(o.k) ? " checked" : ""}><span>${esc(o.l)}</span></label>`).join("");
    } else if (colId === "evidence") {
      const cur = jState.filters.evidence_mode || "";
      const opts = [
        { k: "", l: "Any (show all)" },
        { k: "screenshot", l: "Has screenshot" },
        { k: "any", l: "Has any evidence" },
        { k: "none", l: "No evidence" },
      ];
      bodyHtml = opts.map((o) => `<label class="ov-col-filter-opt"><input type="radio" name="ov-cf-ev" data-ov-cf-ev="1" value="${esc(o.k)}"${cur === o.k ? " checked" : ""}><span>${esc(o.l)}</span></label>`).join("");
    }
    pop.innerHTML = `
      <div class="ov-multi-pop-head">
        <strong>Filter: ${esc(colMeta.label)}</strong>
        <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-cf-act="close" aria-label="Close column filter">×</button>
      </div>
      <div class="ov-multi-pop-body">${bodyHtml}</div>
      <div class="ov-col-filter-foot">
        <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-cf-act="clear-col">Clear column</button>
        <button type="button" class="ov-btn ov-btn-xs" data-ov-cf-act="reset-all">Reset all</button>
      </div>
    `;
    const anchor = getMount()?.querySelector(`[data-ov-col-filter-btn="${CSS.escape(rawCol)}"]`)
      || getMount()?.querySelector(`[data-ov-col-filter-btn="${CSS.escape(colId)}"]`);
    if (anchor) positionFloatingPopover(pop, anchor);
    if (colId === "id" || colId === "activity" || colId === "notes") {
      requestAnimationFrame(() => pop.querySelector("#ov-cf-text-input")?.focus());
    }
  }

  function reorderColumn(fromIdRaw, toIdRaw, placeAfter = false) {
    const fromId = fromIdRaw === "ts" ? "timestamp" : String(fromIdRaw || "");
    const toId = toIdRaw === "ts" ? "timestamp" : String(toIdRaw || "");
    if (!fromId || !toId || fromId === toId) return;
    const cur = normalizeColumnOrder(jState.prefs.column_order);
    const fromIdx = cur.indexOf(fromId);
    const toIdx = cur.indexOf(toId);
    if (fromIdx < 0 || toIdx < 0) return;
    cur.splice(fromIdx, 1);
    let insertIdx = cur.indexOf(toId);
    if (placeAfter) insertIdx += 1;
    cur.splice(Math.max(0, Math.min(cur.length, insertIdx)), 0, fromId);
    jState.prefs.column_order = cur;
    schedulePersistPrefs();
    renderGrid();
    announce(`Moved ${GRID_COLUMNS.find((c) => c.id === fromId)?.label || fromId} column.`);
  }

  function reorderColumnByDelta(colIdRaw, delta) {
    const colId = colIdRaw === "ts" ? "timestamp" : String(colIdRaw || "");
    const cur = normalizeColumnOrder(jState.prefs.column_order);
    const idx = cur.indexOf(colId);
    if (idx < 0) return;
    const nextIdx = Math.max(0, Math.min(cur.length - 1, idx + (delta < 0 ? -1 : 1)));
    if (nextIdx === idx) return;
    cur.splice(idx, 1);
    cur.splice(nextIdx, 0, colId);
    jState.prefs.column_order = cur;
    schedulePersistPrefs();
    renderGrid();
    requestAnimationFrame(() => getMount()?.querySelector(`th[data-ov-col-drag="${CSS.escape(colIdRaw)}"]`)?.focus());
  }

  function toggleWhereDrawer() {
    const mount = getMount();
    const bar = mount ? queryOne("#ov-where-bar", mount) : null;
    const drawer = mount ? queryOne("#ov-where-drawer", mount) : null;
    if (bar && !drawer) {
      jState.whereOpen = !bar.hidden ? false : true;
      bar.hidden = !jState.whereOpen;
      if (jState.whereOpen) {
        jState.exportOpen = false;
        renderShellVisibility();
        requestAnimationFrame(() => getWhereInputEl(mount)?.focus());
      }
      return;
    }
    jState.whereOpen = !jState.whereOpen;
    if (jState.whereOpen) jState.exportOpen = false;
    renderShellVisibility();
    renderToolbar();
    renderWhereDrawer();
    if (jState.whereOpen) {
      requestAnimationFrame(() => getWhereInputEl(mount)?.focus());
    }
  }

  function moveGridFocus(delta) {
    const mount = getMount();
    if (!jState.entries.length || !mount) return;
    const domRows = queryAll("[data-ov-row]", mount);
    const orderedIds = domRows.length
      ? domRows.map((r) => r.dataset.ovRow).filter(Boolean)
      : jState.entries.map((e) => e.id);
    if (!orderedIds.length) return;
    const curIdx = orderedIds.indexOf(jState.focusedEntryId);
    const nextIdx = curIdx < 0 ? 0 : Math.max(0, Math.min(orderedIds.length - 1, curIdx + delta));
    const nextId = orderedIds[nextIdx];
    const nextEntry = findEntryById(nextId);
    if (!nextEntry) return;
    jState.focusedEntryId = nextEntry.id;
    jState.focusedEntry = nextEntry;
    if (jState.timelineLinked) snapPlayheadToEntry(nextEntry);
    renderTimeline();
    renderGrid();
    renderInspector();
    const rowEl = mount.querySelector(`[data-ov-row="${CSS.escape(nextEntry.id)}"]`);
    if (rowEl) {
      const parentDetails = rowEl.closest("details.ov-app-section");
      if (parentDetails && !parentDetails.open) parentDetails.open = true;
      rowEl.focus({ preventScroll: false });
      rowEl.scrollIntoView({ block: "nearest" });
    }
  }

  function bindInspectorResizer(mount) {
    const resizer = queryOne("#ov-insp-resizer", mount);
    if (!resizer) return;
    let dragState = null;

    const applyResizerWidth = (nextPx, persist = false, shouldAnnounce = false) => {
      const clamped = clampInspectorWidth(nextPx);
      if (clamped === null) return;
      jState.inspectorWidthPx = clamped;
      mount.style.setProperty("--ov-insp-width", `${clamped}px`);
      resizer.setAttribute("aria-valuenow", String(clamped));
      resizer.setAttribute("aria-valuetext", `${clamped} pixels`);
      if (persist) savePersistedInspectorWidth(clamped);
      if (shouldAnnounce) announce(`Entry inspector width set to ${clamped} pixels.`);
    };

    resizer.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0) return;
      const insp = queryOne("#ov-inspector-pane", mount);
      if (!insp || insp.hidden) return;
      ev.preventDefault();
      const startWidth = Math.round(insp.getBoundingClientRect().width || jState.inspectorWidthPx || 380);
      dragState = { pointerId: ev.pointerId, startX: ev.clientX, startWidth };
      resizer.classList.add("is-dragging");
      mount.classList.add("is-resizing-inspector");
      try { resizer.setPointerCapture(ev.pointerId); } catch { /* ignore */ }
    });

    resizer.addEventListener("pointermove", (ev) => {
      if (!dragState || ev.pointerId !== dragState.pointerId) return;
      const delta = dragState.startX - ev.clientX;
      applyResizerWidth(dragState.startWidth + delta, false);
    });

    const finishDrag = (ev) => {
      if (!dragState || (ev && ev.pointerId !== dragState.pointerId)) return;
      const pid = dragState.pointerId;
      dragState = null;
      resizer.classList.remove("is-dragging");
      mount.classList.remove("is-resizing-inspector");
      try {
        if (resizer.hasPointerCapture?.(pid)) resizer.releasePointerCapture(pid);
      } catch { /* ignore */ }
      if (jState.inspectorWidthPx !== null) {
        savePersistedInspectorWidth(jState.inspectorWidthPx);
        announce(`Entry inspector width set to ${jState.inspectorWidthPx} pixels.`);
      }
    };

    resizer.addEventListener("pointerup", finishDrag);
    resizer.addEventListener("pointercancel", finishDrag);

    resizer.addEventListener("dblclick", (ev) => {
      ev.preventDefault();
      jState.inspectorWidthPx = null;
      savePersistedInspectorWidth(null);
      mount.style.removeProperty("--ov-insp-width");
      syncInspectorWidthAndResizer();
      const resetW = resizer.getAttribute("aria-valuenow");
      announce(resetW ? `Entry inspector width reset to default (${resetW} pixels).` : "Entry inspector width reset to default.");
    });

    resizer.addEventListener("keydown", (ev) => {
      const insp = queryOne("#ov-inspector-pane", mount);
      if (!insp || insp.hidden) return;
      const step = ev.shiftKey ? 48 : 16;
      const cur = Math.round(insp.getBoundingClientRect().width || jState.inspectorWidthPx || 380);
      const vw = Number(globalThis.innerWidth) || 1366;
      const maxW = Math.max(INSP_WIDTH_MIN, Math.min(INSP_WIDTH_MAX, Math.floor(vw * 0.52)));
      if (ev.key === "ArrowLeft") {
        ev.preventDefault();
        ev.stopPropagation();
        applyResizerWidth(cur + step, true, true);
      } else if (ev.key === "ArrowRight") {
        ev.preventDefault();
        ev.stopPropagation();
        applyResizerWidth(cur - step, true, true);
      } else if (ev.key === "Home") {
        ev.preventDefault();
        ev.stopPropagation();
        applyResizerWidth(INSP_WIDTH_MIN, true, true);
      } else if (ev.key === "End") {
        ev.preventDefault();
        ev.stopPropagation();
        applyResizerWidth(maxW, true, true);
      }
    });
  }

  function bindShellEvents(mount) {
    bindInspectorResizer(mount);
    mount.addEventListener("click", (e) => {
      const target = e.target;
      if (jState.settingsOpen && !target.closest('[data-ov-action="toggle-settings"], [data-ov-action="cycle-tz"], .ov-settings-popover')) {
        closeSettingsPopover();
      }
      if (jState.deviceFilterOpen && !target.closest('[data-ov-action="toggle-device-filter"], #ov-flt-device-btn, .ov-multi-pop')) {
        closeDeviceFilterPopover();
      }
      if (jState.colFilterOpen && !target.closest('[data-ov-col-filter-btn], .ov-col-filter-pop')) {
        closeColFilterPopover();
      }
      if (jState.filtersOpen && !target.closest('#ov-filters-btn, [data-ov-action="toggle-filters-pop"], [data-ov-action="open-saved-filters"], .ov-filters-pop')) {
        closeFiltersPopover();
      }
      if (jState.ctxMenuOpen && !target.closest("#ov-ctx-menu")) {
        closeCtxMenu();
      }
      if (jState.inspMoreOpen && !target.closest('.ov-insp-more-wrap')) {
        jState.inspMoreOpen = false;
        renderInspector();
      }

      const subViewBtn = target.closest("[data-ov-subview]");
      if (subViewBtn) {
        const nextSv = String(subViewBtn.dataset.ovSubview || "timeline");
        if (["timeline", "steps", "messages", "artifacts", "environment"].includes(nextSv)) {
          jState.subView = nextSv;
          if (nextSv === "environment") {
            lastEnvRenderKey = "";
          }
          renderAll();
        }
        return;
      }

      const tlZoomBtn = target.closest("[data-ov-tl-zoom]");
      if (tlZoomBtn) {
        const mode = tlZoomBtn.dataset.ovTlZoom;
        if (mode === "in") jState.timelineZoom = Math.min(4, +(jState.timelineZoom + 0.5).toFixed(1));
        else if (mode === "out") jState.timelineZoom = Math.max(0.5, +(jState.timelineZoom - 0.5).toFixed(1));
        else if (mode === "fit") {
          jState.timelineZoom = 1;
          jState.timelineCollapsed = false;
        }
        renderTimeline();
        return;
      }

      const tlToggleBtn = target.closest("[data-ov-tl-toggle]");
      if (tlToggleBtn) {
        jState.timelineCollapsed = !jState.timelineCollapsed;
        renderTimeline();
        return;
      }

      const tlEntryBtn = target.closest("[data-ov-tl-entry]");
      if (tlEntryBtn) {
        const eid = tlEntryBtn.dataset.ovTlEntry;
        const tsNum = Number(tlEntryBtn.dataset.ovTlTs);
        if (Number.isFinite(tsNum)) jState.playheadMs = tsNum;
        if (eid) {
          const entry = findEntryById(eid);
          if (entry) {
            jState.focusedEntryId = entry.id;
            jState.focusedEntry = entry;
            renderTimeline();
            renderGrid();
            if (jState.inspectorOpen) renderInspector();
            const rowEl = mount.querySelector(`[data-ov-row="${CSS.escape(entry.id)}"]`);
            rowEl?.scrollIntoView?.({ block: "nearest" });
          }
        }
        return;
      }

      const tlScrubEl = target.closest("[data-ov-tl-scrub]");
      if (tlScrubEl && !target.closest("[data-ov-tl-entry]")) {
        const rect = tlScrubEl.getBoundingClientRect();
        const dStart = Number(tlScrubEl.dataset.domainStart);
        const dEnd = Number(tlScrubEl.dataset.domainEnd);
        if (rect.width > 0 && Number.isFinite(dStart) && Number.isFinite(dEnd) && dEnd > dStart) {
          const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
          const targetMs = dStart + ratio * (dEnd - dStart);
          jState.playheadMs = targetMs;
          if (jState.timelineLinked && jState.entries.length) {
            let bestEntry = null;
            let bestDist = Infinity;
            for (const ent of jState.entries) {
              const t = Date.parse(ent?.started_at || ent?.recorded_at || "");
              if (!Number.isFinite(t)) continue;
              const d = Math.abs(t - targetMs);
              if (d < bestDist) {
                bestDist = d;
                bestEntry = ent;
              }
            }
            if (bestEntry) {
              jState.focusedEntryId = bestEntry.id;
              jState.focusedEntry = bestEntry;
              renderTimeline();
              renderGrid();
              if (jState.inspectorOpen) renderInspector();
              const rowEl = mount.querySelector(`[data-ov-row="${CSS.escape(bestEntry.id)}"]`);
              rowEl?.scrollIntoView?.({ block: "nearest" });
              return;
            }
          }
          renderTimeline();
        }
        return;
      }

      const colFltBtn = target.closest("[data-ov-col-filter-btn]");
      if (colFltBtn) {
        e.stopPropagation();
        const cid = colFltBtn.dataset.ovColFilterBtn || "";
        jState.colFilterOpen = jState.colFilterOpen === cid ? "" : cid;
        renderColFilterPopover();
        return;
      }

      const actionBtn = target.closest("[data-ov-action]");
      if (actionBtn) {
        const act = actionBtn.dataset.ovAction;
        if (act === "open-manual") openModal({ type: "manual" });
        else if (act === "toggle-quick-record") {
          toggleQuickRecord();
          return;
        }
        else if (act === "toggle-filters-pop") {
          jState.filtersOpen = !jState.filtersOpen;
          renderFiltersPopover();
          return;
        } else if (act === "open-saved-filters") {
          jState.filtersOpen = true;
          renderFiltersPopover(actionBtn, true);
          return;
        } else if (act === "inspect-row") {
          e.stopPropagation();
          const rid = actionBtn.dataset.entryId || actionBtn.dataset.ovEntry || actionBtn.closest?.("[data-ov-row]")?.dataset?.ovRow || jState.focusedEntryId;
          if (rid) inspectEntryById(rid);
          return;
        } else if (act === "return-to-intervention") {
          const info = resolvePendingInterventionInfo();
          const runId = actionBtn.dataset.runId || info?.runId || state?.activeRun?.id || state?.activeRunId || "";
          const nodeId = actionBtn.dataset.nodeId || info?.nodeId || "";
          if (typeof onSwitchMode === "function") onSwitchMode("build");
          if (typeof window !== "undefined") {
            window.dispatchEvent(new CustomEvent("puma:open-intervention-panel", {
              detail: { runId, nodeId },
            }));
          }
          return;
        } else if (act === "jump-canvas-step") {
          e.stopPropagation();
          const rowId = actionBtn.dataset.ovEntry || actionBtn.closest?.("[data-ov-row]")?.dataset?.ovRow || jState.focusedEntryId;
          const entry = findEntryById(rowId);
          jumpToCanvasStep(entry, {
            runId: actionBtn.dataset.runId || "",
            scenarioId: actionBtn.dataset.scenarioId || "",
            stepId: actionBtn.dataset.stepId || "",
          });
          return;
        } else if (act === "refresh-latest") {
          jState.pendingNewEntries = 0;
          renderLiveNewEntriesPill();
          void refresh({ fromUser: false, resetPage: true });
          return;
        } else if (act === "dismiss-live-pill") {
          jState.pendingNewEntries = 0;
          renderLiveNewEntriesPill();
          return;
        } else if (act === "insp-prev") {
          moveGridFocus(-1);
          return;
        } else if (act === "insp-next") {
          moveGridFocus(1);
          return;
        } else if (act === "toggle-timeline-link") {
          jState.timelineLinked = !jState.timelineLinked;
          renderTimeline();
          return;
        } else if (act === "filter-failed-checks") {
          jState.quickResultFilter = jState.quickResultFilter === "failed" ? "" : "failed";
          renderTimeline();
          renderGrid();
          return;
        } else if (act === "toggle-insp-more") {
          jState.inspMoreOpen = !jState.inspMoreOpen;
          renderInspector();
          return;
        } else if (act === "toggle-review-notes") {
          const wrap = mount.querySelector("[data-ov-review-notes-wrap]");
          const currentlyOpen = wrap ? !wrap.hidden : Boolean(jState.reviewNotesExpanded);
          const nextOpen = !currentlyOpen;
          const curId = mount.querySelector("#ov-insp-review-form")?.dataset?.ovEntry || jState.focusedEntryId || "";
          jState.reviewNotesExpanded = nextOpen;
          jState.reviewNotesCollapsedEntryId = nextOpen ? "" : curId;
          saveReviewNotesExpandedPref(nextOpen);
          if (wrap) {
            wrap.hidden = !nextOpen;
            actionBtn.setAttribute("aria-expanded", nextOpen ? "true" : "false");
            const textarea = wrap.querySelector(".ov-insp-review-note");
            const hasNote = Boolean(String(textarea?.value || "").trim());
            actionBtn.classList.toggle("has-note", hasNote);
            actionBtn.innerHTML = nextOpen
              ? "Hide note"
              : (hasNote ? '<span class="ov-insp-note-dot" aria-hidden="true"></span>Note' : "Add note");
            if (nextOpen && textarea) {
              requestAnimationFrame(() => textarea.focus?.());
            }
          } else {
            renderInspector();
          }
          return;
        } else if (act === "insp-save-exit" || act === "insp-save-next") {
          const form = mount.querySelector("#ov-insp-review-form");
          if (form) {
            const fd = new FormData(form);
            const curId = form.dataset.ovEntry;
            void (async () => {
              const flushed = await inspAutoSave?.flush?.();
              if (!flushed) {
                await handleQuickOutcome(curId, String(fd.get("outcome") || "unreviewed"), String(fd.get("note") || "").trim());
              }
              jState.inspectorOpen = false;
              schedulePersistPrefs();
              renderShellVisibility();
              renderCtxBar();
            })();
          }
          return;
        } else if (act === "open-gtd-modal") {
          closeSettingsPopover();
          openModal({ type: "dataset-overview" });
          return;
        } else if (act === "toggle-device-filter") {
          jState.deviceFilterOpen = !jState.deviceFilterOpen;
          renderDeviceFilterPopover();
          return;
        } else if (act === "reset-filters") {
          resetAllFilters();
          return;
        } else if (act === "close-split-view") {
          evidenceViewer?.close?.();
          return;
        } else if (act === "open-global-settings") {
          closeSettingsPopover();
          document.querySelector("#about-btn")?.click?.();
          return;
        } else if (act === "reset-col-order") {
          resetColumns();
          return;
        }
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
          const expr = getWhereInputEl(mount)?.value || "";
          applyWhereExpression(expr);
        } else if (act === "where-clear") {
          jState.whereText = "";
          jState.whereApplied = "";
          jState.whereError = null;
          jState.filters.clockSkewOnly = false;
          const inp = getWhereInputEl(mount);
          if (inp) inp.value = "";
          schedulePersistPrefs();
          reloadFromServer({ resetPage: true, resetSnapshot: true });
        } else if (act === "where-save") {
          const expr = (getWhereInputEl(mount)?.value || jState.whereText || "").trim();
          if (!expr) { notify("Enter a WHERE expression first."); return; }
          openModal({ type: "save-preset", whereClause: expr });
        } else if (act === "filter-skew") {
          jState.filters.clockSkewOnly = !jState.filters.clockSkewOnly;
          reloadFromServer({ resetPage: true, resetSnapshot: true });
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
          void refresh({ fromUser: true });
        } else if (act === "toggle-gtd") {
          openModal({ type: "dataset-overview" });
        } else if (act === "batch-confirm") {
          void handleBatchConfirm();
        } else if (act === "batch-reset-unreviewed") {
          void handleBatchSetVerdict("unreviewed", { skipFailedExecution: false });
        } else if (act === "clear-selection") {
          jState.selectedIds.clear();
          renderGrid();
          renderBatchBar();
          renderTree();
          renderStatusBar();
        } else if (act === "cancel-alias-edit") {
          jState.editingDeviceId = "";
          renderTree();
        } else if (act === "clear-all-filters") {
          resetAllFilters();
        }
        return;
      }

      const pageBtn = target.closest("[data-ov-page]");
      if (pageBtn && !pageBtn.disabled) {
        const totalPages = Math.max(1, Math.ceil(Number(jState.filteredTotal || 0) / Math.max(1, Number(jState.pageSize || 100))));
        const dir = pageBtn.dataset.ovPage;
        const nextPage = dir === "first" ? 1
          : dir === "prev" ? Math.max(1, jState.page - 1)
          : dir === "next" ? Math.min(totalPages, jState.page + 1)
          : dir === "last" ? totalPages
          : jState.page;
        if (nextPage !== jState.page) {
          jState.page = nextPage;
          void loadJournal({ resetPage: false, resetSnapshot: false });
        }
        return;
      }

      const triageBtn = target.closest("[data-ov-triage]");
      if (triageBtn) {
        const key = triageBtn.dataset.ovTriage;
        jState.filters.triage = (key === "total" || jState.filters.triage === key) ? "" : key;
        reloadFromServer({ resetPage: true, resetSnapshot: true });
        return;
      }

      const viewBtn = target.closest("[data-ov-view]");
      if (viewBtn) {
        switchViewMode(viewBtn.dataset.ovView);
        return;
      }

      const densBtn = target.closest("[data-ov-density]");
      if (densBtn) {
        jState.prefs.density = normalizePrefDensity(densBtn.dataset.ovDensity);
        schedulePersistPrefs();
        syncThemeAndDensity();
        renderToolbar();
        renderGrid();
        announce(`Row density set to ${jState.prefs.density}.`);
        return;
      }

      const aliasBtn = target.closest("[data-ov-edit-alias]");
      if (aliasBtn) {
        e.stopPropagation();
        const did = aliasBtn.dataset.ovEditAlias;
        if (did) {
          if (aliasBtn.closest("#ov-tree-pane")) {
            jState.editingDeviceId = did;
            renderTree();
          } else {
            openModal({ type: "edit-alias", deviceId: did });
          }
        }
        return;
      }

      const jumpBtn = target.closest("[data-ov-jump-entry]");
      if (jumpBtn) {
        e.stopPropagation();
        jumpToEntry(jumpBtn.dataset.ovJumpEntry);
        return;
      }

      const devFilterBtn = target.closest("[data-ov-filter-device]");
      if (devFilterBtn) {
        const did = devFilterBtn.dataset.ovFilterDevice || "";
        toggleDeviceIdFilter(did);
        return;
      }

      const delFilter = target.closest("[data-ov-del-filter]");
      if (delFilter) {
        void deleteSavedFilterById(delFilter.dataset.ovDelFilter);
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
        reloadFromServer({ resetPage: true, resetSnapshot: true });
        return;
      }
      const treeSess = target.closest("[data-ov-tree-session]");
      if (treeSess) {
        jState.filters.session_id = treeSess.dataset.ovTreeSession || "";
        jState.filters.scenario_run_id = "";
        reloadFromServer({ resetPage: true, resetSnapshot: true });
        return;
      }
      const treeRun = target.closest("[data-ov-tree-run]");
      if (treeRun) {
        const rid = treeRun.dataset.ovTreeRun || "";
        jState.filters.scenario_run_id = rid;
        jState.selectedRunId = rid;
        jState.filters.session_id = "";
        reloadFromServer({ resetPage: true, resetSnapshot: true });
        return;
      }
      const gtdBtn = target.closest("[data-ov-gtd-session]");
      if (gtdBtn) {
        openModal({ type: "dataset-overview", sessionId: gtdBtn.dataset.ovGtdSession });
        return;
      }

      const filterSess = target.closest("[data-ov-filter-session]");
      if (filterSess) {
        jState.filters.session_id = filterSess.dataset.ovFilterSession || "";
        jState.filters.scenario_run_id = "";
        reloadFromServer({ resetPage: true, resetSnapshot: true });
        return;
      }
      const filterRun = target.closest("[data-ov-filter-run]");
      if (filterRun) {
        const rid = filterRun.dataset.ovFilterRun || "";
        jState.filters.scenario_run_id = rid;
        jState.selectedRunId = rid;
        jState.filters.session_id = "";
        reloadFromServer({ resetPage: true, resetSnapshot: true });
        return;
      }

      const reviewMismatchBtn = target.closest("[data-ov-review-mismatch]");
      if (reviewMismatchBtn) {
        const scenarioRunId = reviewMismatchBtn.dataset.ovReviewMismatch || "";
        const journalEntryId = reviewMismatchBtn.dataset.ovReviewMismatchEntry || "";
        if (typeof onOpenMismatchRecovery === "function") {
          onOpenMismatchRecovery({ scenarioRunId, journalEntryId });
        } else if (typeof globalThis.pumaOpenMismatchRecovery === "function") {
          globalThis.pumaOpenMismatchRecovery({ scenarioRunId, journalEntryId });
        } else {
          openModal({ type: "mismatch-recovery", scenarioRunId, journalEntryId, loading: true, recovery: null, error: "" });
          void (async () => {
            try {
              const rec = await api("scenarios/prepare-mismatch-recovery", {
                scenario_run_id: scenarioRunId,
                journal_entry_id: journalEntryId,
              });
              if (jState.modal?.type === "mismatch-recovery" && jState.modal.journalEntryId === journalEntryId) {
                jState.modal = { ...jState.modal, loading: false, recovery: rec };
                renderModal();
              }
            } catch (err) {
              if (jState.modal?.type === "mismatch-recovery" && jState.modal.journalEntryId === journalEntryId) {
                jState.modal = { ...jState.modal, loading: false, error: err?.message || "Could not load mismatch recovery details." };
                renderModal();
              }
            }
          })();
        }
        return;
      }

      const dupBtn = target.closest("[data-ov-dup-run]");
      if (dupBtn) {
        duplicateRunToBuild(dupBtn.dataset.ovDupRun);
        return;
      }
      const logsBtn = target.closest("[data-ov-run-logs]");
      if (logsBtn) {
        const rid = logsBtn.dataset.ovRunLogs || "";
        if (rid) {
          openModal({ type: "runner-logs", scenarioRunId: rid, loading: true, logText: "", summary: "", error: "" });
          void (async () => {
            try {
              const res = await api(`journal/runs/${encodeURIComponent(rid)}/logs`);
              if (jState.modal?.type === "runner-logs" && jState.modal.scenarioRunId === rid) {
                jState.modal = { ...jState.modal, loading: false, logText: res.log_text || "", summary: res.summary || "" };
                renderModal();
              }
            } catch (err) {
              if (jState.modal?.type === "runner-logs" && jState.modal.scenarioRunId === rid) {
                jState.modal = { ...jState.modal, loading: false, error: err?.message || "Could not load runner logs." };
                renderModal();
              }
            }
          })();
        }
        return;
      }
      const copySumBtn = target.closest("[data-ov-copy-summary]");
      if (copySumBtn) {
        const entry = findEntryById(copySumBtn.dataset.ovCopySummary || jState.focusedEntryId);
        if (entry) {
          navigator.clipboard?.writeText?.(buildCopySummaryText(entry))
            .then(() => notify("Copied entry summary."))
            .catch(() => notify("Clipboard unavailable.", true));
        }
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

      if (target.closest("[data-ov-qr-dup]")) {
        duplicatePreviousQuickRecord();
        return;
      }
      const qrChip = target.closest("[data-ov-qr-chip]");
      if (qrChip) {
        jState.quickRecord.activity = qrChip.dataset.ovQrChip || "";
        jState.quickRecord.error = "";
        renderQuickRecord();
        focusQuickRecordActivity();
        return;
      }
      if (target.closest("[data-ov-qr-capture]")) {
        void captureQuickRecordScreenshot();
        return;
      }
      const qrRem = target.closest("[data-ov-qr-remove-att]");
      if (qrRem) {
        const idx = Number(qrRem.dataset.ovQrRemoveAtt);
        if (Number.isInteger(idx) && idx >= 0) {
          jState.quickRecord.attachments = (jState.quickRecord.attachments || []).filter((_, i) => i !== idx);
          renderQuickRecord();
        }
        return;
      }
      const editNoteBtn = target.closest("[data-ov-edit-note]");
      if (editNoteBtn) {
        e.stopPropagation();
        const cell = editNoteBtn.closest("td.ov-notes-cell");
        if (cell) startInlineNoteEdit(editNoteBtn.dataset.ovEditNote, cell);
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

      const evChip = target.closest("[data-j-ev-chip]");
      if (evChip) {
        e.stopPropagation();
        hoverPeek?.hide?.();
        const item = resolveEvidenceItemFromChip(evChip);
        if (item && evidenceViewer) {
          evidenceViewer.open({
            entry: item.entry,
            evidenceIndex: item.evidenceIndex,
            items: buildFlatEvidenceItems(),
            triggerEl: evChip,
          });
        }
        return;
      }

      if (target.closest("select, option, input, textarea, button, a, label, [data-ov-chk], .ov-verdict-select, [data-ov-col-filter-btn], .ov-col-filter-pop, .ov-multi-pop")) return;

      const row = target.closest("[data-ov-row]");
      if (row) {
        const nextId = row.dataset.ovRow;
        if (nextId !== jState.focusedEntryId) void inspAutoSave?.flush?.();
        jState.focusedEntryId = nextId;
        const nextEntry = findEntryById(nextId);
        if (nextEntry) {
          jState.focusedEntry = nextEntry;
          if (jState.timelineLinked) snapPlayheadToEntry(nextEntry);
        }
        jState.inspMoreOpen = false;
        mount.querySelectorAll("[data-ov-row]").forEach((tr) => {
          const isMatch = tr.dataset.ovRow === nextId;
          tr.classList.toggle("is-focused", isMatch);
          tr.setAttribute("tabindex", isMatch ? "0" : "-1");
          tr.setAttribute("aria-selected", isMatch ? "true" : "false");
        });
        row.focus?.({ preventScroll: true });
        renderTimeline();
        if (jState.inspectorOpen) renderInspector();
      }
    });

    mount.addEventListener("pointerdown", (e) => {
      const resizer = e.target.closest?.("[data-ov-col-resizer]");
      if (!resizer) return;
      e.preventDefault();
      e.stopPropagation();
      const colId = resizer.dataset.ovColResizer;
      const th = resizer.closest("th");
      if (!colId || !th) return;
      const startX = e.clientX;
      const startW = th.getBoundingClientRect().width;
      const onMove = (ev) => {
        const nextW = Math.max(getMinColWidth(colId), Math.min(720, Math.round(startW + (ev.clientX - startX))));
        setColumnWidth(colId, nextW);
        const colEl = mount.querySelector(`col[data-ov-col="${CSS.escape(colId)}"]`);
        if (colEl) { colEl.style.width = `${nextW}px`; colEl.style.minWidth = `${nextW}px`; }
        th.style.width = `${nextW}px`;
        th.style.minWidth = `${nextW}px`;
        th.style.maxWidth = "none";
      };
      const onUp = () => {
        window.removeEventListener("pointermove", onMove);
        window.removeEventListener("pointerup", onUp);
        window.removeEventListener("pointercancel", onUp);
        schedulePersistPrefs();
        renderGrid();
      };
      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", onUp);
      window.addEventListener("pointercancel", onUp);
    });

    mount.addEventListener("dblclick", (e) => {
      const notesCell = e.target.closest("td.ov-notes-cell[data-ov-notes-entry]");
      if (notesCell && !e.target.closest("input, textarea, button")) {
        e.stopPropagation();
        startInlineNoteEdit(notesCell.dataset.ovNotesEntry, notesCell);
        return;
      }
      if (e.target.closest("select, option, input, textarea, button, a, label, [data-j-ev-chip]")) return;
      const row = e.target.closest("[data-ov-row]");
      if (!row) return;
      jState.focusedEntryId = row.dataset.ovRow;
      jState.inspectorOpen = true;
      schedulePersistPrefs();
      renderShellVisibility();
      renderCtxBar();
      renderInspector();
    });

    mount.addEventListener("change", (e) => {
      const t = e.target;
      if (t.id === "ov-jsb-result-select") {
        jState.quickResultFilter = t.value || "";
        renderTimeline();
        renderGrid();
        return;
      }
      if (t.id === "ov-qr-session") {
        jState.quickRecord.session_id = t.value || "";
        saveQuickRecordPrefs({
          device_id: jState.quickRecord.device_id || "",
          app_name: jState.quickRecord.app_name || "",
          session_id: jState.quickRecord.session_id,
        });
      } else if (t.id === "ov-qr-device") {
        const prevDev = jState.quickRecord.device_id || "";
        const nextDev = t.value || "";
        jState.quickRecord.device_id = nextDev;
        if (prevDev !== nextDev && Array.isArray(jState.quickRecord.attachments) && jState.quickRecord.attachments.length > 0) {
          jState.quickRecord.attachments = [];
          renderQuickRecord();
          notify("Cleared attached screenshots because the selected phone changed.");
        }
        saveQuickRecordPrefs({
          device_id: jState.quickRecord.device_id,
          app_name: jState.quickRecord.app_name || "",
          session_id: jState.quickRecord.session_id || "",
        });
        const capBtn = getMount()?.querySelector("#ov-qr-capture");
        if (capBtn) capBtn.disabled = !jState.quickRecord.device_id || Boolean(jState.quickRecord.capturing) || Boolean(jState.quickRecord.busy);
      } else if (t.id === "ov-qr-occurred") {
        jState.quickRecord.occurred_at = t.value || "";
        renderQuickRecord();
      } else if (t.id === "ov-page-size") {
        const nextSize = Math.max(25, Math.min(500, Number(t.value) || 100));
        jState.pageSize = nextSize;
        reloadFromServer({ resetPage: true, resetSnapshot: true });
      } else if (t.id === "ov-flt-device") {
        jState.filters.device_id = t.value || "";
        jState.exportConfig.device_id = t.value || "";
        reloadFromServer({ resetPage: true, resetSnapshot: true });
      } else if (t.id === "ov-flt-app") {
        jState.filters.app_ids.clear();
        jState.filters.app_id = t.value || "";
        reloadFromServer({ resetPage: true, resetSnapshot: true });
      } else if (t.id === "ov-ctx-select" || t.id === "ov-flt-sessrun") {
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
        reloadFromServer({ resetPage: true, resetSnapshot: true });
      } else if (t.id === "ov-flt-outcome") {
        jState.filters.outcome = t.value || "";
        reloadFromServer({ resetPage: true, resetSnapshot: true });
      } else if (t.id === "ov-flt-scope") {
        jState.prefs.record_scope = t.value || "effective_only";
        schedulePersistPrefs();
        reloadFromServer({ resetPage: true, resetSnapshot: true });
      } else if (t.dataset?.ovBatchVerdictSelect !== undefined || t.id === "ov-batch-verdict-select") {
        const val = String(t.value || "").trim().toLowerCase();
        t.value = "";
        if (val) void handleBatchSetVerdict(val, { skipFailedExecution: false });
      } else if (t.dataset?.ovVerdictSelect !== undefined || t.classList?.contains("ov-verdict-select")) {
        const eid = t.dataset.ovEntry;
        if (eid && t.value) void handleInlineVerdictChange(eid, t.value, t);
      } else if (t.dataset?.ovChkAllScoped !== undefined) {
        const rawIds = String(t.dataset.ovEntryIds || "").split(",").map((s) => s.trim()).filter(Boolean);
        if (t.checked) {
          for (const id of rawIds) jState.selectedIds.add(id);
        } else {
          for (const id of rawIds) jState.selectedIds.delete(id);
        }
        renderGrid();
        renderBatchBar();
        renderTree();
        renderStatusBar();
      } else if (t.id === "ov-chk-all") {
        if (t.checked) {
          for (const ent of jState.entries) jState.selectedIds.add(ent.id);
        } else {
          for (const ent of jState.entries) jState.selectedIds.delete(ent.id);
        }
        renderGrid();
        renderBatchBar();
        renderTree();
        renderStatusBar();
      } else if (t.dataset?.ovChk) {
        const id = t.dataset.ovChk;
        if (t.checked) jState.selectedIds.add(id);
        else jState.selectedIds.delete(id);
        renderGrid();
        renderBatchBar();
        renderTree();
        renderStatusBar();
      } else if (t.dataset?.ovExpDevAll) {
        const allDevs = mergeDeviceOptions();
        if (t.checked) jState.exportConfig.device_ids = new Set(allDevs.map((d) => String(d.id)));
        else jState.exportConfig.device_ids.clear();
        jState.exportConfig.device_id = jState.exportConfig.device_ids.size === 1 ? Array.from(jState.exportConfig.device_ids)[0] : "";
        renderExportHub();
        void refreshExportCount();
      } else if (t.dataset?.ovExpDev) {
        const did = t.dataset.ovExpDev;
        if (t.checked) jState.exportConfig.device_ids.add(did);
        else jState.exportConfig.device_ids.delete(did);
        jState.exportConfig.device_id = jState.exportConfig.device_ids.size === 1 ? Array.from(jState.exportConfig.device_ids)[0] : "";
        renderExportHub();
        void refreshExportCount();
      } else if (t.dataset?.ovExpRunAll) {
        if (t.checked) jState.exportConfig.scenario_run_ids = new Set(jState.runs.map((r) => String(r.id)));
        else jState.exportConfig.scenario_run_ids.clear();
        jState.exportConfig.scenario_run_id = jState.exportConfig.scenario_run_ids.size === 1 ? Array.from(jState.exportConfig.scenario_run_ids)[0] : "";
        renderExportHub();
        void refreshExportCount();
      } else if (t.dataset?.ovExpRun) {
        const rid = t.dataset.ovExpRun;
        if (t.checked) jState.exportConfig.scenario_run_ids.add(rid);
        else jState.exportConfig.scenario_run_ids.delete(rid);
        jState.exportConfig.scenario_run_id = jState.exportConfig.scenario_run_ids.size === 1 ? Array.from(jState.exportConfig.scenario_run_ids)[0] : "";
        renderExportHub();
        void refreshExportCount();
      } else if (t.id === "ov-exp-phone") {
        jState.exportConfig.device_id = t.value || "";
        jState.exportConfig.device_ids = t.value ? new Set([t.value]) : new Set();
        void refreshExportCount();
      } else if (t.id === "ov-exp-run") {
        jState.exportConfig.scenario_run_id = t.value || "";
        jState.exportConfig.scenario_run_ids = t.value ? new Set([t.value]) : new Set();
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
      if (e.target.id === "ov-qr-app") {
        jState.quickRecord.app_name = e.target.value || "";
        saveQuickRecordPrefs({
          device_id: jState.quickRecord.device_id || "",
          app_name: jState.quickRecord.app_name,
          session_id: jState.quickRecord.session_id || "",
        });
        return;
      }
      if (e.target.id === "ov-qr-activity") {
        jState.quickRecord.activity = e.target.value || "";
        if (jState.quickRecord.error) {
          jState.quickRecord.error = "";
          getMount()?.querySelector(".ov-qr-error")?.remove?.();
        }
        return;
      }
      if (e.target.id === "ov-qr-note") {
        jState.quickRecord.note = e.target.value || "";
        if (jState.quickRecord.error) {
          jState.quickRecord.error = "";
          getMount()?.querySelector(".ov-qr-error")?.remove?.();
        }
        return;
      }
      if (e.target.id === "ov-where-input") {
        jState.whereText = e.target.value || "";
        return;
      }
      if (e.target.id === "ov-flt-search") {
        jState.filters.search = e.target.value || "";
        clearTimeout(searchTimer);
        searchTimer = setTimeout(() => {
          reloadFromServer({ resetPage: true, resetSnapshot: true });
        }, 200);
      }
    });

    mount.addEventListener("submit", (e) => {
      if (e.target.closest("#ov-qr-form")) {
        e.preventDefault();
        void saveQuickRecord();
        return;
      }
      const form = e.target.closest("#ov-insp-review-form");
      if (form) {
        e.preventDefault();
        const fd = new FormData(form);
        void handleQuickOutcome(form.dataset.ovEntry, String(fd.get("outcome") || "unreviewed"), String(fd.get("note") || "").trim());
        return;
      }
      const aliasForm = e.target.closest("[data-ov-alias-form]");
      if (aliasForm) {
        e.preventDefault();
        const fd = new FormData(aliasForm);
        const did = aliasForm.dataset.ovAliasForm;
        const val = String(fd.get("alias") || "").trim();
        if (did && val) {
          void saveDeviceAlias(did, val).catch((err) => notify(err?.message || "Could not rename device.", true));
        }
      }
    });

    mount.addEventListener("mouseover", (e) => {
      const chip = e.target.closest("[data-j-ev-chip]");
      if (!chip || !hoverPeek) return;
      const item = resolveEvidenceItemFromChip(chip);
      if (item) hoverPeek.show(chip, item);
    });

    mount.addEventListener("mouseout", (e) => {
      const chip = e.target.closest("[data-j-ev-chip]");
      if (!chip || !hoverPeek) return;
      if (e.relatedTarget && chip.contains(e.relatedTarget)) return;
      hoverPeek.scheduleHide();
    });

    mount.addEventListener("focusin", (e) => {
      const chip = e.target.closest("[data-j-ev-chip]");
      if (!chip || !hoverPeek) return;
      const item = resolveEvidenceItemFromChip(chip);
      if (item) hoverPeek.show(chip, item);
    });

    mount.addEventListener("dragstart", (e) => {
      const th = e.target.closest?.("th[data-ov-col-drag]");
      if (!th || e.target.closest?.("[data-ov-col-filter-btn]")) return;
      jState.dragColId = th.dataset.ovColDrag || "";
      th.classList.add("is-dragging");
      try {
        e.dataTransfer.effectAllowed = "move";
        e.dataTransfer.setData("text/plain", jState.dragColId);
      } catch { /* ignore */ }
    });
    mount.addEventListener("dragover", (e) => {
      const th = e.target.closest?.("th[data-ov-col-drag]");
      if (!th || !jState.dragColId) return;
      const targetId = th.dataset.ovColDrag || "";
      if (!targetId || targetId === jState.dragColId) return;
      e.preventDefault();
      try { e.dataTransfer.dropEffect = "move"; } catch { /* ignore */ }
      for (const el of queryAll("th.is-drag-over-left, th.is-drag-over-right", mount)) {
        el.classList.remove("is-drag-over-left", "is-drag-over-right");
      }
      const rect = th.getBoundingClientRect();
      const after = (e.clientX - rect.left) > rect.width / 2;
      th.classList.add(after ? "is-drag-over-right" : "is-drag-over-left");
    });
    mount.addEventListener("dragleave", (e) => {
      const th = e.target.closest?.("th[data-ov-col-drag]");
      if (th && !th.contains(e.relatedTarget)) {
        th.classList.remove("is-drag-over-left", "is-drag-over-right");
      }
    });
    mount.addEventListener("drop", (e) => {
      const th = e.target.closest?.("th[data-ov-col-drag]");
      if (!th || !jState.dragColId) return;
      e.preventDefault();
      const targetId = th.dataset.ovColDrag || "";
      const rect = th.getBoundingClientRect();
      const after = (e.clientX - rect.left) > rect.width / 2;
      const fromId = jState.dragColId;
      jState.dragColId = "";
      for (const el of queryAll("th.is-dragging, th.is-drag-over-left, th.is-drag-over-right", mount)) {
        el.classList.remove("is-dragging", "is-drag-over-left", "is-drag-over-right");
      }
      reorderColumn(fromId, targetId, after);
    });
    mount.addEventListener("dragend", () => {
      jState.dragColId = "";
      for (const el of queryAll("th.is-dragging, th.is-drag-over-left, th.is-drag-over-right", mount)) {
        el.classList.remove("is-dragging", "is-drag-over-left", "is-drag-over-right");
      }
    });

    mount.addEventListener("focusout", (e) => {
      const chip = e.target.closest("[data-j-ev-chip]");
      if (chip && hoverPeek) hoverPeek.scheduleHide();
    });

    mount.addEventListener("contextmenu", (e) => {
      const rowEl = e.target.closest?.("tbody tr[data-ov-row]");
      if (!rowEl) return;
      const cellEl = e.target.closest?.("td[data-ov-col], td[data-col-id]") || null;
      openCtxMenu({ event: e, rowEl, cellEl });
    });

    mount.addEventListener("keydown", (e) => {
      if (e.target.id === "ov-where-input" && e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        applyWhereExpression(e.target.value || "");
        return;
      }
      if (e.target.id === "ov-flt-search" && e.key === "Enter") {
        e.preventDefault();
        clearTimeout(searchTimer);
        jState.filters.search = e.target.value || "";
        reloadFromServer({ resetPage: true, resetSnapshot: true });
        return;
      }
      const tabBtn = e.target.closest?.('.ov-insp-tabs [role="tab"]');
      if (tabBtn && ["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) {
        const tabs = queryAll('.ov-insp-tabs [role="tab"]', mount);
        const idx = tabs.indexOf(tabBtn);
        if (idx >= 0 && tabs.length) {
          e.preventDefault();
          const nextIdx = e.key === "Home" ? 0
            : e.key === "End" ? tabs.length - 1
            : e.key === "ArrowRight" ? (idx + 1) % tabs.length
            : (idx - 1 + tabs.length) % tabs.length;
          const nextTab = tabs[nextIdx];
          if (nextTab?.dataset?.ovInspTab) {
            jState.inspectorTab = nextTab.dataset.ovInspTab;
            schedulePersistPrefs();
            renderInspector();
            requestAnimationFrame(() => mount.querySelector(`.ov-insp-tabs [data-ov-insp-tab="${CSS.escape(jState.inspectorTab)}"]`)?.focus());
          }
        }
      }
    });
  }

  function bindGlobalKeys() {
    if (unbindShortcuts || typeof document === "undefined") return;
    document.addEventListener("mousedown", (e) => {
      const t = e.target;
      if (jState.deviceFilterOpen && !t.closest?.('[data-ov-action="toggle-device-filter"], #ov-flt-device-btn, .ov-multi-pop')) {
        closeDeviceFilterPopover();
      }
      if (jState.colFilterOpen && !t.closest?.('[data-ov-col-filter-btn], .ov-col-filter-pop')) {
        closeColFilterPopover();
      }
      if (jState.filtersOpen && !t.closest?.('#ov-filters-btn, [data-ov-action="toggle-filters-pop"], [data-ov-action="open-saved-filters"], .ov-filters-pop')) {
        closeFiltersPopover();
      }
      if (jState.ctxMenuOpen && !t.closest?.("#ov-ctx-menu")) {
        closeCtxMenu();
      }
    });
    unbindShortcuts = bindJournalShortcuts({
      isActive: () => isVisible() && !(typeof document !== "undefined" && document.querySelector("#intervention-panel-root .ic-int-panel")),
      onClosePopovers: closeFilterPopovers,
      onReorderColumn: ({ colId, delta }) => reorderColumnByDelta(colId, delta),
      isHoverOpen: () => Boolean(hoverPeek?.isOpen?.()),
      closeHover: () => hoverPeek?.hide?.(),
      isLightboxOpen: () => Boolean(evidenceViewer?.isLightboxOpen?.()),
      closeLightbox: () => evidenceViewer?.close?.(),
      isPaletteOpen: () => Boolean(jState.cmdOpen),
      closePalette: closeCmdPalette,
      isSettingsOpen: () => Boolean(jState.settingsOpen),
      closeSettings: closeSettingsPopover,
      isAliasEditOpen: () => Boolean(jState.editingDeviceId),
      closeAliasEdit: () => {
        const prevDevId = jState.editingDeviceId;
        jState.editingDeviceId = "";
        renderTree();
        if (prevDevId) {
          requestAnimationFrame(() => getMount()?.querySelector(`#ov-tree-pane [data-ov-edit-alias="${CSS.escape(prevDevId)}"]`)?.focus());
        }
      },
      isWhereOpen: () => Boolean(jState.whereOpen),
      closeWhere: () => { if (jState.whereOpen) toggleWhereDrawer(); },
      isQuickRecordOpen: () => Boolean(jState.quickRecordOpen),
      closeQuickRecord: () => {
        if (!jState.quickRecordOpen) return;
        jState.quickRecordOpen = false;
        jState.quickRecord.error = "";
        renderShellVisibility();
        renderCtxBar();
        renderQuickRecord();
      },
      focusSearch: () => {
        const inp = getMount()?.querySelector("#ov-flt-search");
        if (inp) {
          inp.focus();
          try { inp.select?.(); } catch { /* ignore */ }
        }
      },
      isModalOpen: () => Boolean(jState.modal),
      closeModal,
      isInspectorOpen: () => Boolean(jState.inspectorOpen),
      closeInspector: () => {
        if (!jState.inspectorOpen) return;
        jState.inspectorOpen = false;
        jState.inspMoreOpen = false;
        schedulePersistPrefs();
        renderShellVisibility();
        renderCtxBar();
      },
      openPalette: () => {
        jState.cmdOpen = !jState.cmdOpen;
        jState.cmdQuery = "";
        jState.cmdActiveIdx = 0;
        renderCmdPalette();
      },
      toggleWhere: toggleWhereDrawer,
      toggleQuickRecord,
      copyRowsTsv: copySelectedRowsAsTsv,
      toggleInspector,
      stepRow: moveGridFocus,
      toggleFocusedSelection: () => {
        if (!jState.focusedEntryId) return;
        if (jState.selectedIds.has(jState.focusedEntryId)) jState.selectedIds.delete(jState.focusedEntryId);
        else jState.selectedIds.add(jState.focusedEntryId);
        renderGrid();
        renderBatchBar();
        renderTree();
        renderStatusBar();
      },
      inspectFocused: () => {
        if (!jState.focusedEntryId) return;
        jState.inspectorOpen = true;
        renderShellVisibility();
        renderInspector();
      },
      setFocusedVerdict: (verdict) => {
        if (!jState.focusedEntryId) return;
        void handleQuickOutcome(jState.focusedEntryId, verdict);
      },
    });
  }

  function syncChrome() {
    const mount = getMount();
    if (!mount) return;
    if (!shellBuilt) ensureShell();
    syncThemeAndDensity();
    renderCtxBar();
    ensureLivePolling();
  }

  async function open(opts = {}) {
    const mount = ensureShell();
    if (!mount) return;
    mount.hidden = false;
    mount.dataset.journalOpen = "true";
    syncThemeAndDensity();
    startLiveClock();
    updateLiveClockEl();

    const targetRunId = String(opts.runId || "").trim();
    const targetStepId = String(opts.stepId || opts.nodeId || "").trim();
    const targetNodeRunId = String(opts.nodeRunId || "").trim();
    const requestedInspTab = String(opts.focusInspectorTab || "").trim().toLowerCase();
    const isRunJump = Boolean(targetRunId || targetStepId || targetNodeRunId);

    if (isRunJump) {
      jState.filters = {
        device_id: opts.deviceId ? String(opts.deviceId) : "",
        device_ids: new Set(),
        app_id: "",
        app_ids: new Set(),
        exec_states: new Set(),
        verdicts: new Set(),
        evidence_mode: "",
        col_text: { id: "", activity: "", notes: "" },
        ts_from: "",
        ts_to: "",
        session_id: opts.sessionId ? String(opts.sessionId) : "",
        scenario_run_id: targetRunId,
        outcome: "",
        outcomes: new Set(),
        search: "",
        triage: "",
        clockSkewOnly: false,
      };
      jState.whereText = "";
      jState.whereApplied = "";
      jState.whereError = null;
      jState.page = 1;
      jState.snapshotMaxSeq = null;
      if (targetRunId) {
        jState.selectedRunId = targetRunId;
        jState.exportConfig.scenario_run_id = targetRunId;
      }
      if (opts.deviceId) jState.exportConfig.device_id = opts.deviceId;
      if (opts.sessionId) jState.exportConfig.session_id = opts.sessionId;
    } else {
      if (opts.deviceId) {
        jState.filters.device_id = opts.deviceId;
        jState.exportConfig.device_id = opts.deviceId;
      }
      if (opts.sessionId) {
        jState.filters.session_id = opts.sessionId;
        jState.exportConfig.session_id = opts.sessionId;
      }
    }

    const tab = opts.tab || "timeline";
    if (tab === "runs") {
      jState.exportOpen = false;
      jState.viewMode = "runs";
    } else if (tab === "sessions") {
      jState.exportOpen = false;
      jState.treeOpen = true;
    } else if (tab === "export") {
      jState.exportOpen = true;
    } else {
      jState.exportOpen = false;
      jState.viewMode = "ledger";
    }
    const pendingSub = globalThis.__PUMA_PENDING_JOURNAL_SUBVIEW__;
    if (pendingSub && pendingSub.subView === "environment") {
      delete globalThis.__PUMA_PENDING_JOURNAL_SUBVIEW__;
      jState.exportOpen = false;
      jState.subView = "environment";
      lastEnvRenderKey = "";
      if (pendingSub.deviceId) {
        jState.filters.device_id = String(pendingSub.deviceId);
        jState.exportConfig.device_id = String(pendingSub.deviceId);
      }
    } else if (tab === "environment") {
      jState.exportOpen = false;
      jState.subView = "environment";
      lastEnvRenderKey = "";
    }

    renderAll();
    await loadWorkspacePrefs();
    if (isRunJump) {
      jState.whereText = "";
      jState.whereApplied = "";
      jState.whereError = null;
      if (targetRunId) jState.filters.scenario_run_id = targetRunId;
    }
    await Promise.all([refresh(), loadFilterMetadata(), refreshPendingIntervention()]);
    ensureLivePolling();

    const findJumpTarget = (pool) => {
      if (!Array.isArray(pool) || !pool.length) return null;
      if (targetNodeRunId) {
        const byNodeRun = pool.find((e) => e.run_id === targetNodeRunId || e.scenario_run_id === targetNodeRunId);
        if (byNodeRun) return byNodeRun;
      }
      if (targetStepId) {
        const exact = pool.find((e) =>
          (!targetRunId || e.scenario_run_id === targetRunId)
          && (e.step_id === targetStepId || e.node_id === targetStepId)
        );
        if (exact) return exact;
        const prefix = pool.find((e) =>
          (!targetRunId || e.scenario_run_id === targetRunId)
          && e.node_id && targetStepId.startsWith(`${e.node_id}__`)
        );
        if (prefix) return prefix;
      }
      if (targetRunId) {
        const runMatches = pool.filter((e) => e.scenario_run_id === targetRunId || e.run_id === targetRunId);
        if (requestedInspTab === "evidence") {
          const issueMatch = runMatches.find((e) => ["failed", "error", "timeout", "inconclusive", "uncertain"].includes(String(e.run_outcome || e.execution_outcome || "").toLowerCase()));
          if (issueMatch) return issueMatch;
        }
        return runMatches[0] || null;
      }
      return null;
    };

    if (isRunJump && (tab === "timeline" || tab === "ledger" || tab === "runs")) {
      const MAX_JUMP_PAGES = 20;
      let target = findJumpTarget(jState.entries) || findJumpTarget(jState.rawEntries);
      while (!target && jState.hasMore && Number(jState.page || 1) < MAX_JUMP_PAGES) {
        jState.page = Number(jState.page || 1) + 1;
        await loadJournal({ resetPage: false, fresh: false });
        target = findJumpTarget(jState.entries) || findJumpTarget(jState.rawEntries);
      }
      if (target) {
        jState.focusedEntryId = target.id;
        jState.focusedEntry = target;
        jState.inspectorOpen = true;
        const desiredTab = requestedInspTab || (tab === "runs" ? "" : "evidence");
        if (desiredTab) {
          jState.inspectorTab = pickSmartInspectorTab(desiredTab, target);
        }
        renderAll();
        requestAnimationFrame(() => {
          getMount()?.querySelector(`[data-ov-row="${CSS.escape(target.id)}"]`)?.scrollIntoView({ block: "center" });
        });
      }
    }
  }

  function close() {
    stopLivePolling();
    if (liveClockTimer) {
      clearInterval(liveClockTimer);
      liveClockTimer = null;
    }
    closeFilterPopovers();
    closeSettingsPopover();
    closeCmdPalette();
    closeModal();
    if (jState.quickRecordOpen) {
      jState.quickRecordOpen = false;
      jState.quickRecord.error = "";
    }
    hoverPeek?.hide?.();
    evidenceViewer?.close?.();
    const mount = getMount();
    if (mount) {
      mount.hidden = true;
      mount.dataset.journalOpen = "false";
    }
  }

  async function handleRunStepProgress(srunId) {
    void srunId;
    if (!isVisible()) return;
    ensureLivePolling();
    void refreshPendingIntervention();
    if (jState.page !== 1 || jState.exportOpen || isUserEditingJournal()) {
      jState.pendingNewEntries = Math.max(jState.pendingNewEntries || 0, 1);
      renderLiveNewEntriesPill();
      return;
    }
    await Promise.all([loadJournal({ fresh: true, silent: true }), loadRuns()]);
  }

  async function handleRunFinished(srunId) {
    if (srunId && (!jState.selectedRunId || !isVisible())) {
      jState.selectedRunId = srunId;
    }
    jState.pendingIntervention = null;
    if (srunId && state?.activeRun && (!state.activeRun.id || state.activeRun.id === srunId)) {
      state.activeRun.pending_intervention = null;
    }
    renderPendingInterventionBanner();
    if (!isVisible()) return;
    stopLivePolling();
    if (jState.page !== 1 || isUserEditingJournal()) {
      jState.pendingNewEntries = Math.max(jState.pendingNewEntries || 0, 1);
      renderLiveNewEntriesPill();
      await loadRuns();
      return;
    }
    await Promise.all([loadJournal({ fresh: true }), loadRuns()]);
    if (jState.exportOpen) await refreshExportCount();
  }

  if (typeof globalThis.addEventListener === "function") {
    globalThis.addEventListener("resize", () => {
      syncInspectorWidthAndResizer();
    });
    globalThis.addEventListener("puma:timezone-changed", (ev) => {
      const nextTz = ev?.detail?.timezone;
      if (nextTz) jState.exportConfig.tz_name = nextTz;
      if (isVisible()) renderAll();
    });
    globalThis.addEventListener("puma:active-run-updated", () => {
      if (isVisible()) void refreshPendingIntervention();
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

  return { open, close, handleRunStepProgress, handleRunFinished, syncChrome, refresh };
}
