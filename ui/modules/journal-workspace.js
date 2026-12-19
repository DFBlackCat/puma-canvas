import {
  captureDownloadUrl,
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

const JOURNAL_TABS = [
  { id: "timeline", label: "Timeline" },
  { id: "runs", label: "Runs & Inspect" },
  { id: "sessions", label: "Sessions" },
  { id: "export", label: "Export" },
];

const DIRECTIONS = {
  outbound: { arrow: "→", label: "Outbound", cls: "is-outbound" },
  inbound: { arrow: "←", label: "Inbound", cls: "is-inbound" },
  bidirectional: { arrow: "⇄", label: "Bidirectional", cls: "is-bidirectional" },
  local: { arrow: "●", label: "Local", cls: "is-local" },
  system: { arrow: "⚙", label: "System", cls: "is-system" },
};

const OUTCOME_BUTTONS = [
  { key: "confirmed", label: "Confirmed", tone: "good" },
  { key: "partial", label: "Partial", tone: "warn" },
  { key: "failed", label: "Failed", tone: "bad" },
  { key: "unable_to_confirm", label: "Unable", tone: "muted" },
];

const OUTCOME_LABELS = {
  confirmed: "Confirmed",
  partial: "Partial",
  failed: "Failed",
  unable_to_confirm: "Unable to confirm",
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
  { value: "", label: "All outcomes" },
  { value: "returned", label: "Returned" },
  { value: "confirmed", label: "Confirmed" },
  { value: "partial", label: "Partial" },
  { value: "failed", label: "Failed" },
  { value: "unable_to_confirm", label: "Uncertain / Unable" },
  { value: "unreviewed", label: "Unreviewed" },
];

const EXPORT_SCOPES = [
  { id: "phone", title: "Entire phone history", desc: "All recorded actions, directions, and reviews for one phone." },
  { id: "run", title: "Individual scenario run", desc: "Every activity and amendment belonging to one scenario run." },
  { id: "selected", title: "Selected activities", desc: "Only the entries currently ticked on the Timeline." },
  { id: "date_range", title: "Defined date range", desc: "Activities occurring between two date/time boundaries." },
  { id: "session", title: "Named recording session", desc: "All automated and manual entries tied to one session." },
  { id: "all_phones", title: "All participating phones & data directions", desc: "Full cross-phone history plus Source → Target matrix." },
];

const EXPORT_FORMATS = [
  { id: "xlsx", label: "Excel workbook (.xlsx)", desc: "Multi-sheet report with directions, timings, and amendments", defaultChecked: true },
  { id: "csv", label: "CSV (.csv)", desc: "Flat spreadsheet table formatted in chosen timezone", defaultChecked: false },
  { id: "jsonl", label: "JSONL (.jsonl)", desc: "Machine-readable append-only lines with canonical UTC", defaultChecked: false },
  { id: "manifest", label: "Manifest (.json)", desc: "Scope metadata, summary counts, phones, and SHA-256 chain info", defaultChecked: false },
  { id: "package", label: "Full package (.zip)", desc: "Bundled workbook, CSV, JSONL, manifest, and supporting files", defaultChecked: false },
];

const FALLBACK_COLORS = [
  "#2563eb", "#0f766e", "#7c3aed", "#c2410c", "#0369a1", "#be123c", "#4338ca", "#15803d",
];

const STYLE_ID = "ic-journal-ws-fallback-styles";

function injectStylesOnce() {
  if (typeof document === "undefined" || document.getElementById(STYLE_ID)) return;
  const style = document.createElement("style");
  style.id = STYLE_ID;
  style.textContent = `
:where(#journal-workspace) {
  display: flex; flex-direction: column; flex: 1 1 auto; min-height: 0; min-width: 0;
  background: var(--studio-board, var(--ic-surface-subtle));
  color: var(--ic-text);
  font-family: var(--ic-font-sans);
  position: relative;
}
:where(#journal-workspace[hidden]) { display: none !important; }
:where(.ic-journal-bar) {
  min-height: 52px; padding: 6px 20px; display: flex; align-items: center; justify-content: space-between;
  gap: 12px; flex-wrap: wrap; flex: 0 0 auto;
  background: var(--studio-shell, var(--ic-bg));
  border-bottom: 1px solid var(--studio-line, var(--ic-border));
}
:where(.ic-journal-bar-right) { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
:where(.ic-journal-live-dot) {
  display: inline-block; width: 8px; height: 8px; border-radius: 50%;
  background: var(--ic-bad); margin-right: 6px; vertical-align: middle;
  box-shadow: 0 0 0 0 color-mix(in srgb, var(--ic-bad) 55%, transparent);
  animation: ic-j-pulse 1.8s ease-in-out infinite;
}
@keyframes ic-j-pulse {
  0%, 100% { box-shadow: 0 0 0 0 color-mix(in srgb, var(--ic-bad) 50%, transparent); }
  50% { box-shadow: 0 0 0 5px color-mix(in srgb, var(--ic-bad) 0%, transparent); }
}
:where(.ic-journal-filters) {
  padding: 8px 20px; display: flex; align-items: flex-end; gap: 8px 10px; flex-wrap: wrap; flex: 0 0 auto;
  background: var(--ic-surface-subtle, var(--studio-shell));
  border-bottom: 1px solid var(--studio-line, var(--ic-border));
}
:where(.ic-j-filter-field) { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
:where(.ic-j-filter-field label) { font-size: 11px; font-weight: 600; color: var(--ic-text-muted); }
:where(.ic-j-filter-field select, .ic-j-filter-field input) {
  min-height: 31px; padding: 3px 8px; border-radius: 6px;
  border: 1px solid var(--studio-line, var(--ic-border-strong));
  background: var(--ic-bg); color: var(--ic-text); font: 12.5px/1.3 var(--ic-font-sans);
}
:where(.ic-j-filter-search) { flex: 1 1 180px; min-width: 150px; }
:where(.ic-j-filter-search input) { width: 100%; }
:where(.ic-j-filter-actions) { display: flex; align-items: center; gap: 6px; margin-left: auto; }
:where(.ic-journal-body) {
  flex: 1 1 auto; min-height: 0; overflow-y: auto; padding: 16px 20px 28px;
}
:where(.ic-j-kpis) {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(108px, 1fr));
  gap: 8px; margin-bottom: 14px;
}
:where(.ic-j-kpi) {
  padding: 10px 12px; border-radius: 9px;
  background: var(--studio-shell, var(--ic-bg));
  border: 1px solid var(--studio-line, var(--ic-border));
  display: flex; flex-direction: column; gap: 2px;
}
:where(.ic-j-kpi-val) { font-size: 20px; font-weight: 700; line-height: 1.15; letter-spacing: -.02em; }
:where(.ic-j-kpi-lbl) { font-size: 11px; font-weight: 600; color: var(--ic-text-muted); }
:where(.ic-j-kpi[data-tone="good"] .ic-j-kpi-val) { color: var(--ic-good-ink); }
:where(.ic-j-kpi[data-tone="warn"] .ic-j-kpi-val) { color: var(--ic-warn-ink); }
:where(.ic-j-kpi[data-tone="bad"] .ic-j-kpi-val) { color: var(--ic-bad-ink); }
:where(.ic-j-kpi[data-tone="info"] .ic-j-kpi-val) { color: var(--ic-returned-ink); }
:where(.ic-j-kpi[data-tone="group"] .ic-j-kpi-val) { color: var(--ic-group-ink); }
:where(.ic-j-toolbar) {
  display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
  margin-bottom: 10px; padding: 7px 12px; border-radius: 8px;
  background: var(--studio-shell, var(--ic-bg));
  border: 1px solid var(--studio-line, var(--ic-border));
  font-size: 12.5px;
}
:where(.ic-j-toolbar-left, .ic-j-toolbar-right) { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
:where(.ic-j-list) { display: flex; flex-direction: column; gap: 10px; }
:where(.ic-j-card) {
  border: 1px solid var(--studio-line, var(--ic-border));
  border-left: 4px solid var(--studio-card-line, var(--ic-border-strong));
  border-radius: 10px; padding: 10px 12px;
  background: var(--studio-shell, var(--ic-bg));
  display: flex; flex-direction: column; gap: 6px;
}
:where(.ic-j-card[data-tone="good"]) { border-left-color: var(--ic-good); }
:where(.ic-j-card[data-tone="warn"]) { border-left-color: var(--ic-warn); }
:where(.ic-j-card[data-tone="bad"]) { border-left-color: var(--ic-bad); }
:where(.ic-j-card[data-tone="info"]) { border-left-color: var(--ic-returned-ink); }
:where(.ic-j-card[data-tone="muted"]) { border-left-color: var(--ic-text-subtle); }
:where(.ic-j-card.is-selected) {
  box-shadow: 0 0 0 2px color-mix(in srgb, var(--studio-primary, var(--ic-accent)) 35%, transparent);
}
:where(.ic-j-card-top) {
  display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; flex-wrap: wrap;
}
:where(.ic-j-card-head) {
  display: flex; align-items: center; gap: 8px; flex-wrap: wrap; min-width: 0; flex: 1 1 320px;
}
:where(.ic-j-card-title-row) {
  display: flex; align-items: center; gap: 8px; min-width: 0; flex-wrap: wrap;
}
:where(.ic-j-card-title) { font-size: 14px; font-weight: 700; color: var(--ic-text); overflow-wrap: anywhere; }
:where(.ic-j-card-params) {
  font-size: 12px; color: var(--ic-text-secondary); overflow-wrap: anywhere;
  font-family: var(--ic-font-mono);
}
:where(.ic-j-card-times) {
  display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 12px;
  color: var(--ic-text-muted); text-align: right;
}
:where(.ic-j-phone-chip) {
  display: inline-flex; align-items: center; gap: 5px; font-size: 12px; font-weight: 600;
  padding: 2px 8px; border-radius: 999px;
  border: 1px solid var(--studio-line, var(--ic-border));
  background: var(--ic-surface-muted); color: var(--ic-text);
}
:where(.ic-j-dot) { width: 8px; height: 8px; border-radius: 50%; flex: none; display: inline-block; }
:where(.ic-j-dir-pill) {
  display: inline-flex; align-items: center; gap: 4px; font-size: 11.5px; font-weight: 600;
  padding: 2px 8px; border-radius: 999px;
  border: 1px solid var(--studio-line, var(--ic-border));
  background: var(--ic-surface-tint); color: var(--ic-text-secondary);
}
:where(.ic-j-dir-pill.is-outbound) { border-color: var(--ic-info-border); background: var(--ic-info-wash); color: var(--ic-returned-ink); }
:where(.ic-j-dir-pill.is-inbound) { border-color: var(--ic-good-border); background: var(--ic-good-wash); color: var(--ic-good-ink); }
:where(.ic-j-dir-pill.is-bidirectional) { border-color: var(--ic-group-border); background: var(--ic-group-tint); color: var(--ic-group-ink); }
:where(.ic-j-dir-pill.is-system) { border-color: var(--ic-warn-border); background: var(--ic-warn-wash); color: var(--ic-warn-ink); }
:where(.ic-j-badge) {
  display: inline-flex; align-items: center; gap: 4px; font-size: 11px; font-weight: 600;
  padding: 2px 7px; border-radius: 999px;
  border: 1px solid var(--studio-line, var(--ic-border));
  background: var(--ic-surface-muted); color: var(--ic-text-secondary);
}
:where(.ic-j-badge[data-tone="good"]) { border-color: var(--ic-good-border); background: var(--ic-good-wash); color: var(--ic-good-ink); }
:where(.ic-j-badge[data-tone="warn"]) { border-color: var(--ic-warn-border); background: var(--ic-warn-wash); color: var(--ic-warn-ink); }
:where(.ic-j-badge[data-tone="bad"]) { border-color: var(--ic-bad-border); background: var(--ic-bad-wash); color: var(--ic-bad-ink); }
:where(.ic-j-badge[data-tone="info"]) { border-color: var(--ic-returned-border); background: var(--ic-returned-tint); color: var(--ic-returned-ink); }
:where(.ic-j-badge[data-tone="group"]) { border-color: var(--ic-group-border); background: var(--ic-group-tint); color: var(--ic-group-ink); }
:where(.ic-j-card-foot) {
  display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
  padding-top: 6px; border-top: 1px solid var(--studio-line, var(--ic-border));
}
:where(.ic-j-outcomes, .ic-j-card-actions) { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; }
:where(.ic-j-out-btn) {
  appearance: none; min-height: 26px; padding: 2px 9px; border-radius: 6px; cursor: pointer;
  font: 600 11.5px/1.2 var(--ic-font-sans);
  border: 1px solid var(--studio-line, var(--ic-border-strong));
  background: var(--ic-bg); color: var(--ic-text-secondary);
}
:where(.ic-j-out-btn:hover:not(:disabled)) { background: var(--studio-raise, var(--ic-surface-muted)); color: var(--ic-text); }
:where(.ic-j-out-btn[aria-pressed="true"][data-tone="good"]) { background: var(--ic-good-tint); border-color: var(--ic-good-border); color: var(--ic-good-ink); }
:where(.ic-j-out-btn[aria-pressed="true"][data-tone="warn"]) { background: var(--ic-warn-tint); border-color: var(--ic-warn-border); color: var(--ic-warn-ink); }
:where(.ic-j-out-btn[aria-pressed="true"][data-tone="bad"]) { background: var(--ic-bad-tint); border-color: var(--ic-bad-border); color: var(--ic-bad-ink); }
:where(.ic-j-out-btn[aria-pressed="true"][data-tone="muted"]) { background: var(--ic-surface-muted); border-color: var(--ic-border-strong); color: var(--ic-text); }
:where(.ic-j-note-line) { font-size: 12.5px; color: var(--ic-text-secondary); }
:where(.ic-j-subpanel) {
  padding: 10px 12px; border-radius: 8px; margin-top: 2px;
  background: var(--studio-board, var(--ic-surface-subtle));
  border: 1px solid var(--studio-line, var(--ic-border));
  display: flex; flex-direction: column; gap: 8px; font-size: 12.5px;
}
:where(.ic-j-pre) {
  margin: 0; padding: 8px 10px; border-radius: 6px; overflow: auto; max-height: 220px;
  background: var(--ic-bg); border: 1px solid var(--studio-line, var(--ic-border));
  font: 11.5px/1.45 var(--ic-font-mono); color: var(--ic-text); white-space: pre-wrap; word-break: break-word;
}
:where(.ic-j-form-grid) {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 8px 12px;
}
:where(.ic-j-form-grid .is-full) { grid-column: 1 / -1; }
:where(.ic-j-form-field) { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
:where(.ic-j-form-field label) { font-size: 11.5px; font-weight: 600; color: var(--ic-text-secondary); }
:where(.ic-j-form-field input, .ic-j-form-field select, .ic-j-form-field textarea) {
  min-height: 32px; padding: 5px 8px; border-radius: 6px;
  border: 1px solid var(--studio-line, var(--ic-border-strong));
  background: var(--ic-bg); color: var(--ic-text); font: 12.5px/1.35 var(--ic-font-sans);
}
:where(.ic-j-form-field textarea) { min-height: 62px; resize: vertical; }
:where(.ic-j-form-actions) { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
:where(.ic-j-amend-history) { display: flex; flex-direction: column; gap: 6px; margin-top: 4px; }
:where(.ic-j-amend-item) {
  padding: 7px 10px; border-radius: 6px;
  border-left: 3px solid var(--ic-group-ink);
  background: var(--ic-bg); border-top: 1px solid var(--studio-line, var(--ic-border));
  border-right: 1px solid var(--studio-line, var(--ic-border));
  border-bottom: 1px solid var(--studio-line, var(--ic-border));
  font-size: 12px;
}
:where(.ic-j-ev-strip) { display: flex; flex-wrap: wrap; gap: 8px; align-items: flex-start; }
:where(.ic-j-ev-thumb) {
  display: inline-flex; flex-direction: column; gap: 3px; padding: 5px; border-radius: 7px;
  border: 1px solid var(--studio-line, var(--ic-border)); background: var(--ic-bg);
  text-decoration: none; color: var(--ic-text); font-size: 11px; max-width: 150px;
}
:where(.ic-j-ev-thumb img) { width: 136px; height: 86px; object-fit: cover; border-radius: 4px; display: block; }
:where(.ic-j-split) {
  display: grid; grid-template-columns: minmax(250px, 330px) minmax(0, 1fr);
  gap: 14px; align-items: start;
}
@media (max-width: 900px) { :where(.ic-j-split) { grid-template-columns: minmax(0, 1fr); } }
:where(.ic-j-runs-list) {
  display: flex; flex-direction: column; gap: 8px; max-height: calc(100dvh - 240px); overflow-y: auto;
  padding-right: 2px;
}
:where(.ic-j-run-item) {
  appearance: none; text-align: left; width: 100%; cursor: pointer;
  padding: 10px 12px; border-radius: 9px;
  border: 1px solid var(--studio-line, var(--ic-border));
  background: var(--studio-shell, var(--ic-bg)); color: var(--ic-text);
  display: flex; flex-direction: column; gap: 4px;
}
:where(.ic-j-run-item:hover) { background: var(--studio-raise, var(--ic-surface-muted)); }
:where(.ic-j-run-item.is-active) {
  border-color: var(--studio-primary, var(--ic-accent));
  box-shadow: 0 0 0 2px color-mix(in srgb, var(--studio-primary, var(--ic-accent)) 22%, transparent);
}
:where(.ic-j-run-detail) {
  padding: 16px; border-radius: 10px;
  border: 1px solid var(--studio-line, var(--ic-border));
  background: var(--studio-shell, var(--ic-bg));
  display: flex; flex-direction: column; gap: 14px; min-width: 0;
}
:where(.ic-j-table-wrap) { overflow-x: auto; border: 1px solid var(--studio-line, var(--ic-border)); border-radius: 8px; }
:where(.ic-j-table) { width: 100%; border-collapse: collapse; font-size: 12.5px; }
:where(.ic-j-table th, .ic-j-table td) {
  padding: 8px 10px; text-align: left; vertical-align: top;
  border-bottom: 1px solid var(--studio-line, var(--ic-border));
}
:where(.ic-j-table th) {
  font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: .03em;
  color: var(--ic-text-muted); background: var(--ic-surface-subtle);
}
:where(.ic-j-table tr:last-child td) { border-bottom: 0; }
:where(.ic-j-panel) {
  padding: 16px; border-radius: 10px;
  border: 1px solid var(--studio-line, var(--ic-border));
  background: var(--studio-shell, var(--ic-bg));
  margin-bottom: 14px; display: flex; flex-direction: column; gap: 10px;
}
:where(.ic-j-panel.is-live) {
  border-color: var(--ic-bad-border);
  background: color-mix(in srgb, var(--ic-bad-wash) 45%, var(--studio-shell, var(--ic-bg)));
}
:where(.ic-j-export-section) {
  padding: 12px 14px; margin-bottom: 10px; gap: 9px;
}
:where(.ic-j-scopes) {
  display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px;
}
@media (max-width: 899px) {
  :where(.ic-j-scopes) { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 560px) {
  :where(.ic-j-scopes) { grid-template-columns: minmax(0, 1fr); }
}
:where(.ic-j-scope-card) {
  display: flex; flex-direction: column; gap: 3px; padding: 9px 11px; border-radius: 9px; cursor: pointer;
  border: 1px solid var(--studio-line, var(--ic-border));
  background: var(--ic-bg); color: var(--ic-text); text-align: left;
}
:where(.ic-j-scope-card:hover) { background: var(--studio-raise, var(--ic-surface-muted)); }
:where(.ic-j-scope-card.is-selected) {
  border-color: var(--studio-primary, var(--ic-accent));
  background: color-mix(in srgb, var(--studio-raise, var(--ic-info-wash)) 70%, var(--ic-bg));
  box-shadow: 0 0 0 2px color-mix(in srgb, var(--studio-primary, var(--ic-accent)) 22%, transparent);
}
:where(.ic-j-formats) {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 8px;
}
:where(.ic-j-format-opt) {
  display: flex; gap: 8px; align-items: flex-start; padding: 10px; border-radius: 8px; cursor: pointer;
  border: 1px solid var(--studio-line, var(--ic-border)); background: var(--ic-bg); font-size: 12.5px;
}
:where(.ic-j-empty) {
  padding: 28px 18px; border-radius: 10px; text-align: center;
  border: 1px dashed var(--studio-card-line, var(--ic-border-strong));
  background: var(--studio-shell, var(--ic-bg)); color: var(--ic-text-muted);
}
:where(.ic-j-drawer-backdrop) {
  position: fixed; inset: 0; z-index: 80;
  background: rgba(15, 23, 42, 0.45);
  display: flex; align-items: center; justify-content: center; padding: 18px;
}
:where(.ic-j-drawer) {
  width: min(680px, 100%); max-height: min(90dvh, 760px); overflow-y: auto;
  border-radius: 12px; padding: 18px 20px;
  background: var(--studio-shell, var(--ic-bg));
  border: 1px solid var(--studio-line, var(--ic-border-strong));
  box-shadow: var(--studio-shadow, var(--ic-shadow-lg));
  display: flex; flex-direction: column; gap: 12px;
}
:where(.ic-j-drawer-head) {
  display: flex; align-items: center; justify-content: space-between; gap: 10px;
  border-bottom: 1px solid var(--studio-line, var(--ic-border)); padding-bottom: 10px;
}
:where(.ic-j-error) {
  padding: 8px 10px; border-radius: 7px; font-size: 12.5px;
  border: 1px solid var(--ic-bad-border); background: var(--ic-bad-wash); color: var(--ic-bad-ink);
}
`;
  document.head.append(style);
}

function parseContentDispositionFilename(headerVal, fallbackName) {
  const raw = String(headerVal || "");
  const utf8 = /filename\*=UTF-8''([^;\s]+)/i.exec(raw);
  if (utf8) {
    try {
      return decodeURIComponent(utf8[1]);
    } catch { /* fall through */ }
  }
  const quoted = /filename="([^"]+)"/i.exec(raw);
  if (quoted) return quoted[1];
  const bare = /filename=([^;\s]+)/i.exec(raw);
  return bare ? bare[1] : fallbackName;
}

function datetimeLocalToIso(val) {
  const raw = String(val || "").trim();
  if (!raw) return "";
  const dt = new Date(raw);
  return Number.isNaN(dt.getTime()) ? "" : dt.toISOString();
}

function isoToDatetimeLocal(iso) {
  const raw = String(iso || "").trim();
  if (!raw) return "";
  const dt = new Date(raw);
  if (Number.isNaN(dt.getTime())) return "";
  const pad = (n) => String(n).padStart(2, "0");
  return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}T${pad(dt.getHours())}:${pad(dt.getMinutes())}`;
}

function formatDurationLabel(ms, startedAt = "", finishedAt = "") {
  let value = Number(ms);
  if (!Number.isFinite(value) || value <= 0) {
    const s = Date.parse(startedAt || "");
    const f = Date.parse(finishedAt || "");
    if (Number.isFinite(s) && Number.isFinite(f) && f > s) {
      value = f - s;
    }
  }
  if (!Number.isFinite(value) || value <= 0) return "—";
  if (value >= 1000 && value < 60000) return `${(value / 1000).toFixed(1)}s`;
  return formatExecDuration(value) || "—";
}

function safeEvidenceUrl(url) {
  const raw = String(url || "").trim();
  if (!raw) return "";
  const cap = safeCaptureUrl(raw);
  if (cap) return cap;
  const art = safeArtifactDownloadUrl(raw);
  if (art) return art;
  if (/^\/api\/[A-Za-z0-9_./?=&%-]+$/.test(raw)) return raw;
  return "";
}

function toneForEntry(entry) {
  const p = String(entry.effective_practitioner_outcome || entry.practitioner_outcome || "unreviewed").toLowerCase();
  const r = String(entry.run_outcome || "").toLowerCase();
  if (p === "failed" || r === "failed") return "bad";
  if (p === "partial" || r === "partial" || r === "uncertain") return "warn";
  if (p === "confirmed") return "good";
  if (p === "unable_to_confirm" || r === "cancelled" || r === "skipped") return "muted";
  if (r === "returned") return "info";
  if (entry.entry_kind === "manual_activity") return "group";
  return "muted";
}

function toneForRun(run) {
  const st = String(run?.state || "").toLowerCase();
  const vs = String(run?.verification_status || "").toLowerCase();
  if (vs === "rejected" || vs === "failed" || st === "failed" || Number(run?.outcome_counts?.failed || 0) > 0) return "bad";
  if (st === "paused" || st === "completed_with_review" || vs === "needs_review" || Number(run?.outstanding_reviews || 0) > 0) return "warn";
  if (vs === "verified_passed" || vs === "confirmed_passed") return "good";
  if (st === "cancelled") return "muted";
  if (st === "running" || st === "cancelling" || st === "completed") return "info";
  return "muted";
}

function labelForOutcome(key) {
  const k = String(key || "").trim().toLowerCase();
  return OUTCOME_LABELS[k] || (k ? k.replaceAll("_", " ") : "—");
}

function summarizeParams(params) {
  if (!params || typeof params !== "object") return "";
  const skip = new Set(["gtl_log", "gtl_excerpt", "log_excerpt", "screenshot_url", "gtl_log_url"]);
  const parts = [];
  for (const [k, v] of Object.entries(params)) {
    if (skip.has(k) || v === null || v === undefined || v === "") continue;
    const text = typeof v === "object" ? JSON.stringify(v) : String(v);
    parts.push(`${k}: ${text.length > 64 ? text.slice(0, 61) + "…" : text}`);
    if (parts.length >= 4) break;
  }
  return parts.join(" · ");
}

function normaliseEvidenceList(refs) {
  if (!Array.isArray(refs)) return [];
  const out = [];
  for (const item of refs) {
    if (typeof item === "string") {
      const url = safeEvidenceUrl(item);
      if (url) out.push({ kind: /\.(png|jpe?g|webp|gif)$/i.test(url) ? "screenshot" : "file", label: url.split("/").pop() || "Evidence", url });
      else if (item.trim()) out.push({ kind: "note", label: item.trim(), url: "" });
    } else if (item && typeof item === "object") {
      const url = safeEvidenceUrl(item.url || item.download_url || item.href || "");
      const kind = String(item.kind || item.type || (/\.(png|jpe?g|webp)$/i.test(url) ? "screenshot" : "file")).toLowerCase();
      const label = String(item.label || item.name || item.title || kind || "Evidence");
      const text = String(item.excerpt || item.preview || item.text || "");
      out.push({ kind, label, url, downloadUrl: captureDownloadUrlSafe(item.download_url || url), text });
    }
  }
  return out;
}

function captureDownloadUrlSafe(url) {
  const safe = safeEvidenceUrl(url);
  if (!safe) return "";
  return captureDownloadUrl(safe) || safe;
}

function extractEntryGtlExcerpt(entry) {
  const params = entry.effective_parameters || entry.parameters || {};
  for (const k of ["gtl_excerpt", "gtl_log", "log_excerpt", "gtl_preview"]) {
    if (typeof params[k] === "string" && params[k].trim()) return params[k].trim();
  }
  for (const ev of normaliseEvidenceList(entry.evidence_refs)) {
    if (ev.kind.includes("gtl") || ev.kind.includes("log")) {
      if (ev.text) return ev.text;
    }
  }
  return "";
}

function extractRunNodeEvidence(node) {
  const items = [];
  const seen = new Set();
  const push = (kind, label, rawUrl, text = "") => {
    const url = safeEvidenceUrl(rawUrl);
    if (!url && !text) return;
    const key = `${kind}|${url}|${text.slice(0, 40)}`;
    if (seen.has(key)) return;
    seen.add(key);
    items.push({ kind, label, url, text });
  };
  const diag = node?.diagnostics || {};
  const dsum = node?.diagnostic_summary || {};
  const legacy = node?.legacy_diagnostics || {};
  if (Array.isArray(dsum.evidence)) {
    for (const ev of dsum.evidence) {
      push(String(ev.kind || "file").toLowerCase(), ev.label || ev.kind || "Evidence", ev.url || ev.download_url, ev.excerpt || ev.preview || "");
    }
  }
  if (Array.isArray(node?.evidence_refs)) {
    for (const ev of normaliseEvidenceList(node.evidence_refs)) {
      push(ev.kind, ev.label, ev.url, ev.text);
    }
  }
  push("screenshot", "Screenshot", legacy.screenshot_url || diag.screenshot_url || node?.screenshot_url);
  push("gtl", "GTL log", legacy.gtl_log_url || diag.gtl_log_url || node?.gtl_log_url, diag.gtl_excerpt || dsum.gtl_excerpt || "");
  if (Array.isArray(node?.artifacts)) {
    for (const art of node.artifacts) {
      push(String(art.kind || "file").toLowerCase(), art.label || art.name || "Artifact", art.url || art.download_url);
    }
  }
  return items;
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

  injectStylesOnce();

  const jState = {
    activeTab: "timeline",
    filters: {
      device_id: "",
      from: "",
      to: "",
      session_id: "",
      outcome: "",
      search: "",
    },
    entries: [],
    summary: { total: 0, returned: 0, partial: 0, failed: 0, confirmed: 0, unreviewed: 0, manual: 0, amendments: 0 },
    phones: [],
    directions: [],
    knownDevices: [],
    knownSessions: [],
    selectedIds: new Set(),
    expandedIds: new Set(),
    amendingId: "",
    loadingJournal: false,
    journalError: "",
    runs: [],
    runsLoaded: false,
    loadingRuns: false,
    runsError: "",
    selectedRunId: "",
    selectedRunDetail: null,
    selectedRunJournalEntries: [],
    loadingRunDetail: false,
    sessions: [],
    sessionsLoaded: false,
    activeSession: null,
    manualDrawerOpen: false,
    manualPrefill: {},
    manualError: "",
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
  let journalReqSeq = 0;
  let runDetailReqSeq = 0;
  let exportCountReqSeq = 0;

  function getMount() {
    return queryOne("#journal-workspace");
  }

  function isVisible() {
    const mount = getMount();
    return Boolean(mount && !mount.hidden);
  }

  function colorForDevice(deviceId, label = "") {
    if (typeof deviceColor === "function") {
      try {
        const c = deviceColor(deviceId || label);
        if (c) return c;
      } catch { /* fall through */ }
    }
    const seed = String(deviceId || label || "unassigned");
    let h = 0;
    for (let i = 0; i < seed.length; i += 1) h = ((h * 31) + seed.charCodeAt(i)) >>> 0;
    return FALLBACK_COLORS[h % FALLBACK_COLORS.length];
  }

  function mergeDeviceOptions() {
    const byId = new Map();
    const add = (id, label) => {
      const k = String(id || "").trim();
      if (!k) return;
      if (!byId.has(k)) byId.set(k, String(label || k).trim() || k);
    };
    for (const d of jState.knownDevices) add(d.id, d.label || d.alias);
    for (const d of (state?.devices || [])) add(d.id, d.alias || d.model || d.id);
    for (const p of jState.phones) add(p.device_id, p.device_label || p.device_id);
    return Array.from(byId.entries())
      .map(([id, label]) => ({ id, label }))
      .sort((a, b) => a.label.localeCompare(b.label));
  }

  function mergeSessionOptions() {
    const byId = new Map();
    const add = (s) => {
      if (!s?.id) return;
      const prev = byId.get(s.id) || {};
      byId.set(s.id, { ...prev, ...s });
    };
    for (const s of jState.knownSessions) add(s);
    for (const s of jState.sessions) add(s);
    if (jState.activeSession?.id) add(jState.activeSession);
    return Array.from(byId.values()).sort((a, b) =>
      String(b.started_at || "").localeCompare(String(a.started_at || ""))
    );
  }

  function resolveActiveSession() {
    const all = mergeSessionOptions();
    const found = all.find((s) => s.status === "recording");
    if (found) {
      jState.activeSession = found;
      return found;
    }
    if (state?.recording?.status === "recording") {
      return state.recording;
    }
    jState.activeSession = null;
    return null;
  }

  function buildJournalQuery(overrides = {}) {
    const f = { ...jState.filters, ...overrides };
    const qs = new URLSearchParams();
    if (f.device_id) qs.set("device_id", f.device_id);
    if (f.scenario_run_id) qs.set("scenario_run_id", f.scenario_run_id);
    if (f.session_id) qs.set("session_id", f.session_id);
    if (f.from) {
      const iso = datetimeLocalToIso(f.from) || f.from;
      if (iso) qs.set("from", iso);
    }
    if (f.to) {
      const iso = datetimeLocalToIso(f.to) || f.to;
      if (iso) qs.set("to", iso);
    }
    if (f.outcome) qs.set("outcome", f.outcome);
    if (f.search) qs.set("search", f.search);
    qs.set("limit", String(overrides.limit ?? 500));
    return qs.toString();
  }

  function ensureShell() {
    const mount = getMount();
    if (!mount) return null;
    if (shellBuilt && queryOne(".ic-journal-bar", mount)) return mount;
    mount.innerHTML = `
      <div class="ic-journal-bar" role="region" aria-label="Journal controls">
        <div class="ic-view-switch" role="group" aria-label="Journal view">
          ${JOURNAL_TABS.map((t) => `
            <button type="button" data-journal-tab="${esc(t.id)}" aria-pressed="${jState.activeTab === t.id ? "true" : "false"}">${esc(t.label)}</button>
          `).join("")}
        </div>
        <div class="ic-journal-bar-right">
          <button type="button" id="ic-j-manual-btn" class="ic-pill">+ Manual entry</button>
          <button type="button" id="ic-j-session-btn" class="ic-pill">Start named session</button>
        </div>
      </div>
      <div class="ic-journal-filters" role="region" aria-label="Journal filters">
        <div class="ic-j-filter-field">
          <label for="ic-j-flt-phone">Phone</label>
          <select id="ic-j-flt-phone"><option value="">All phones</option></select>
        </div>
        <div class="ic-j-filter-field">
          <label for="ic-j-flt-from">From</label>
          <input id="ic-j-flt-from" type="datetime-local">
        </div>
        <div class="ic-j-filter-field">
          <label for="ic-j-flt-to">To</label>
          <input id="ic-j-flt-to" type="datetime-local">
        </div>
        <div class="ic-j-filter-field">
          <label for="ic-j-flt-session">Named session</label>
          <select id="ic-j-flt-session"><option value="">All sessions</option></select>
        </div>
        <div class="ic-j-filter-field">
          <label for="ic-j-flt-outcome">Outcome</label>
          <select id="ic-j-flt-outcome">
            ${FILTER_OUTCOMES.map((o) => `<option value="${esc(o.value)}">${esc(o.label)}</option>`).join("")}
          </select>
        </div>
        <div class="ic-j-filter-field ic-j-filter-search">
          <label for="ic-j-flt-search">Search</label>
          <input id="ic-j-flt-search" type="search" placeholder="Activity, app, note, scenario, parameter…">
        </div>
        <div class="ic-j-filter-actions">
          <button type="button" id="ic-j-flt-clear" class="ic-btn-xs">Clear</button>
          <button type="button" id="ic-j-flt-refresh" class="ic-pill">Refresh</button>
        </div>
      </div>
      <div id="ic-j-body" class="ic-journal-body"></div>
      <div id="ic-j-drawer-host"></div>
    `;
    shellBuilt = true;
    bindShellEvents(mount);
    return mount;
  }

  function bindShellEvents(mount) {
    for (const btn of queryAll("[data-journal-tab]", mount)) {
      btn.addEventListener("click", () => {
        const nextTab = btn.dataset.journalTab || "timeline";
        switchTab(nextTab);
      });
    }
    queryOne("#ic-j-manual-btn", mount)?.addEventListener("click", () => {
      openManualDrawer();
    });
    queryOne("#ic-j-session-btn", mount)?.addEventListener("click", () => {
      const live = resolveActiveSession();
      if (live) {
        void stopNamedSession(live.id, live.name);
      } else {
        switchTab("sessions");
        requestAnimationFrame(() => queryOne("#ic-j-sess-name", mount)?.focus());
      }
    });
    queryOne("#ic-j-flt-phone", mount)?.addEventListener("change", (e) => {
      jState.filters.device_id = e.target.value || "";
      void reloadActiveTab();
    });
    queryOne("#ic-j-flt-from", mount)?.addEventListener("change", (e) => {
      jState.filters.from = e.target.value || "";
      void reloadActiveTab();
    });
    queryOne("#ic-j-flt-to", mount)?.addEventListener("change", (e) => {
      jState.filters.to = e.target.value || "";
      void reloadActiveTab();
    });
    queryOne("#ic-j-flt-session", mount)?.addEventListener("change", (e) => {
      jState.filters.session_id = e.target.value || "";
      void reloadActiveTab();
    });
    queryOne("#ic-j-flt-outcome", mount)?.addEventListener("change", (e) => {
      jState.filters.outcome = e.target.value || "";
      void reloadActiveTab();
    });
    queryOne("#ic-j-flt-search", mount)?.addEventListener("input", (e) => {
      jState.filters.search = e.target.value || "";
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => void reloadActiveTab(), 160);
    });
    queryOne("#ic-j-flt-clear", mount)?.addEventListener("click", () => {
      jState.filters = { device_id: "", from: "", to: "", session_id: "", outcome: "", search: "" };
      syncFilterControls();
      void reloadActiveTab();
    });
    queryOne("#ic-j-flt-refresh", mount)?.addEventListener("click", () => {
      sfx("ui", "click");
      void refresh();
    });
    mount.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && jState.manualDrawerOpen) {
        e.stopPropagation();
        closeManualDrawer();
      }
    });
  }

  function syncFilterControls() {
    const mount = getMount();
    if (!mount || !shellBuilt) return;

    const phoneSel = queryOne("#ic-j-flt-phone", mount);
    if (phoneSel) {
      const devices = mergeDeviceOptions();
      phoneSel.innerHTML = `<option value="">All phones</option>` + devices.map((d) =>
        `<option value="${esc(d.id)}"${d.id === jState.filters.device_id ? " selected" : ""}>${esc(d.label)}</option>`
      ).join("");
    }
    const sessSel = queryOne("#ic-j-flt-session", mount);
    if (sessSel) {
      const sessions = mergeSessionOptions();
      sessSel.innerHTML = `<option value="">All sessions</option>` + sessions.map((s) =>
        `<option value="${esc(s.id)}"${s.id === jState.filters.session_id ? " selected" : ""}>${esc(s.name || s.id)}${s.status === "recording" ? " (live)" : ""}</option>`
      ).join("");
    }
    const fromEl = queryOne("#ic-j-flt-from", mount);
    if (fromEl && fromEl.value !== jState.filters.from) fromEl.value = jState.filters.from;
    const toEl = queryOne("#ic-j-flt-to", mount);
    if (toEl && toEl.value !== jState.filters.to) toEl.value = jState.filters.to;
    const outEl = queryOne("#ic-j-flt-outcome", mount);
    if (outEl && outEl.value !== jState.filters.outcome) outEl.value = jState.filters.outcome;
    const searchEl = queryOne("#ic-j-flt-search", mount);
    if (searchEl && document.activeElement !== searchEl && searchEl.value !== jState.filters.search) {
      searchEl.value = jState.filters.search;
    }
  }

  function syncChrome() {
    const mount = getMount();
    if (!mount) return;
    if (!shellBuilt) ensureShell();
    for (const btn of queryAll("[data-journal-tab]", mount)) {
      const active = btn.dataset.journalTab === jState.activeTab;
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    }
    const live = resolveActiveSession();
    const sessBtn = queryOne("#ic-j-session-btn", mount);
    if (sessBtn) {
      if (live) {
        sessBtn.innerHTML = `<span class="ic-j-live-wrap"><span class="ic-journal-live-dot" aria-hidden="true"></span>Stop session: ${esc(live.name || "Active")}</span>`;
        sessBtn.title = "Stop the active named recording session";
      } else {
        sessBtn.textContent = "Start named session";
        sessBtn.title = "Start a named recording session";
      }
    }
    syncFilterControls();
  }

  function switchTab(tabId) {
    const valid = JOURNAL_TABS.some((t) => t.id === tabId) ? tabId : "timeline";
    jState.activeTab = valid;
    syncChrome();
    renderBody();
    if (valid === "runs" && !jState.runsLoaded) void loadRuns();
    if (valid === "runs" && jState.selectedRunId && (!jState.selectedRunDetail || jState.selectedRunDetail.id !== jState.selectedRunId)) {
      void loadRunDetail(jState.selectedRunId);
    }
    if (valid === "sessions" && !jState.sessionsLoaded) void loadSessions();
    if (valid === "export") {
      if (!jState.runsLoaded) void loadRuns();
      if (!jState.sessionsLoaded) void loadSessions();
      void refreshExportCount();
    }
  }

  async function reloadActiveTab() {
    if (jState.activeTab === "timeline") {
      await loadJournal();
    } else if (jState.activeTab === "runs") {
      renderBody();
      await loadJournal();
    } else if (jState.activeTab === "export") {
      await Promise.all([loadJournal(), refreshExportCount()]);
    } else {
      await loadJournal();
    }
  }

  async function loadJournal() {
    const mySeq = ++journalReqSeq;
    jState.loadingJournal = true;
    jState.journalError = "";
    if (jState.activeTab === "timeline" && isVisible() && !jState.entries.length) {
      renderBody();
    }
    try {
      const qs = buildJournalQuery({ limit: 500 });
      const data = await api(`journal?${qs}`);
      if (mySeq !== journalReqSeq) return;
      jState.entries = Array.isArray(data?.entries) ? data.entries : [];
      jState.summary = data?.summary || { total: jState.entries.length, returned: 0, partial: 0, failed: 0, confirmed: 0, unreviewed: 0, manual: 0, amendments: 0 };
      jState.phones = Array.isArray(data?.phones) ? data.phones : [];
      jState.directions = Array.isArray(data?.directions) ? data.directions : [];
      jState.knownDevices = Array.isArray(data?.known_devices) ? data.known_devices : [];
      jState.knownSessions = Array.isArray(data?.known_sessions) ? data.known_sessions : [];
      // Drop selections that no longer exist in current DB view only if unfiltered? Keep them across filters so user can accumulate across pages.
    } catch (err) {
      if (mySeq !== journalReqSeq) return;
      jState.journalError = err?.message || "Could not load Journal entries.";
    } finally {
      if (mySeq === journalReqSeq) {
        jState.loadingJournal = false;
        syncChrome();
        renderBody();
      }
    }
  }

  async function loadRuns() {
    jState.loadingRuns = true;
    jState.runsError = "";
    try {
      const data = await api("scenario-runs?limit=200");
      jState.runs = Array.isArray(data) ? data : (Array.isArray(data?.items) ? data.items : (data?.runs || []));
      jState.runsLoaded = true;
      if (jState.selectedRunId && !jState.runs.some((r) => r.id === jState.selectedRunId)) {
        // Keep explicitly requested runId even if older than 200
      } else if (!jState.selectedRunId && jState.runs.length && jState.activeTab === "runs") {
        jState.selectedRunId = jState.runs[0].id;
      }
    } catch (err) {
      jState.runsError = err?.message || "Could not load scenario runs.";
    } finally {
      jState.loadingRuns = false;
      if (jState.activeTab === "runs" || jState.activeTab === "export") {
        renderBody();
      }
      if (jState.activeTab === "runs" && jState.selectedRunId && (!jState.selectedRunDetail || jState.selectedRunDetail.id !== jState.selectedRunId)) {
        void loadRunDetail(jState.selectedRunId);
      }
    }
  }

  async function loadRunDetail(srunId) {
    if (!srunId) return;
    const mySeq = ++runDetailReqSeq;
    jState.selectedRunId = srunId;
    jState.loadingRunDetail = true;
    if (jState.activeTab === "runs") renderBody();
    try {
      const [detail, jData] = await Promise.all([
        api(`scenario-runs/${encodeURIComponent(srunId)}`),
        api(`journal?scenario_run_id=${encodeURIComponent(srunId)}&limit=500`).catch(() => ({ entries: [] })),
      ]);
      if (mySeq !== runDetailReqSeq) return;
      jState.selectedRunDetail = detail || null;
      jState.selectedRunJournalEntries = Array.isArray(jData?.entries) ? jData.entries : [];
    } catch (err) {
      if (mySeq !== runDetailReqSeq) return;
      jState.selectedRunDetail = null;
      jState.selectedRunJournalEntries = [];
      notify(err?.message || "Could not load run details.", true);
    } finally {
      if (mySeq === runDetailReqSeq) {
        jState.loadingRunDetail = false;
        if (jState.activeTab === "runs") renderBody();
      }
    }
  }

  async function loadSessions() {
    try {
      const data = await api("recording-sessions");
      const list = Array.isArray(data) ? data : (Array.isArray(data?.sessions) ? data.sessions : []);
      jState.sessions = list;
      jState.sessionsLoaded = true;
      resolveActiveSession();
      syncChrome();
      if (jState.activeTab === "sessions" || jState.activeTab === "export") renderBody();
    } catch (err) {
      notify(err?.message || "Could not load recording sessions.", true);
    }
  }

  async function startNamedSession(name, classification = "") {
    const trimmed = String(name || "").trim();
    if (!trimmed) {
      notify("Enter a name for the recording session.", true);
      return;
    }
    try {
      const created = await api("recording-sessions", { name: trimmed, classification: String(classification || "").trim() });
      sfx("ui", "note_logged");
      notify(`Started recording session "${created?.name || trimmed}".`);
      jState.activeSession = created;
      if (state) {
        state.recording = created || null;
        state.recActiveId = created?.id || "";
      }
      syncChrome();
      await Promise.all([loadSessions(), loadJournal()]);
    } catch (err) {
      notify(err?.message || "Could not start recording session.", true);
    }
  }

  async function stopNamedSession(sessionId, sessionName = "") {
    if (!sessionId) return;
    try {
      const stopped = await api(`recording-sessions/${encodeURIComponent(sessionId)}/stop`, {});
      sfx("ui", "click");
      notify(`Stopped recording session "${sessionName || sessionId}".`);
      jState.activeSession = null;
      if (state) {
        if (stopped && typeof stopped === "object") state.recording = stopped;
        else if (state.recording) state.recording = { ...state.recording, status: "stopped" };
        if (state.recActiveId === sessionId) state.recActiveId = "";
      }
      syncChrome();
      await Promise.all([loadSessions(), loadJournal()]);
    } catch (err) {
      notify(err?.message || "Could not stop recording session.", true);
    }
  }

  async function submitOutcome(entryId, outcome, note = "", reason = "Practitioner review") {
    if (!entryId || !outcome) return;
    try {
      await api(`journal/entries/${encodeURIComponent(entryId)}/outcome`, {
        practitioner_outcome: outcome,
        practitioner_note: note,
        reason,
      });
      sfx("ui", "note_logged");
      notify(`Outcome recorded: ${labelForOutcome(outcome)}.`);
      await loadJournal();
      if (jState.activeTab === "runs" && jState.selectedRunId) {
        const jData = await api(`journal?scenario_run_id=${encodeURIComponent(jState.selectedRunId)}&limit=500`).catch(() => null);
        if (jData?.entries) {
          jState.selectedRunJournalEntries = jData.entries;
          renderBody();
        }
      }
    } catch (err) {
      notify(err?.message || "Could not record outcome.", true);
    }
  }

  async function submitAmendment(entryId, payload) {
    if (!entryId) return false;
    try {
      await api(`journal/entries/${encodeURIComponent(entryId)}/amend`, payload);
      sfx("ui", "note_logged");
      jState.amendingId = "";
      notify("Amendment appended to Journal ledger.");
      await loadJournal();
      return true;
    } catch (err) {
      notify(err?.message || "Could not save amendment.", true);
      return false;
    }
  }

  async function submitManualEntry(payload) {
    jState.manualError = "";
    try {
      await api("journal/manual", payload);
      sfx("ui", "note_logged");
      jState.manualDrawerOpen = false;
      jState.manualPrefill = {};
      notify("Manual entry added to Journal.");
      renderManualDrawer();
      await Promise.all([loadJournal(), loadSessions()]);
      return true;
    } catch (err) {
      jState.manualError = err?.message || "Could not save manual entry.";
      renderManualDrawer();
      return false;
    }
  }

  function buildExportPayload() {
    const ec = jState.exportConfig;
    const formats = Array.from(ec.formats);
    const payload = {
      scope: ec.scope,
      formats,
      tz_name: ec.tz_name || getDisplayTimezone(),
      device_id: "",
      scenario_run_id: "",
      session_id: "",
      entry_ids: [],
      from_iso: "",
      to_iso: "",
    };
    if (ec.scope === "phone") payload.device_id = ec.device_id || "";
    if (ec.scope === "run") payload.scenario_run_id = ec.scenario_run_id || "";
    if (ec.scope === "session") payload.session_id = ec.session_id || "";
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
      updateExportCountBadge();
      return;
    }
    if ((ec.scope === "phone" && !ec.device_id)
      || (ec.scope === "run" && !ec.scenario_run_id)
      || (ec.scope === "session" && !ec.session_id)) {
      ec.matchingCount = 0;
      ec.counting = false;
      updateExportCountBadge();
      return;
    }
    ec.counting = true;
    updateExportCountBadge();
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
        updateExportCountBadge();
      }
    }
  }

  function updateExportCountBadge() {
    const mount = getMount();
    if (!mount) return;
    const badge = queryOne("#ic-j-export-count", mount);
    const submit = queryOne("#ic-j-export-submit", mount);
    const ec = jState.exportConfig;
    if (badge) {
      if (ec.counting) badge.textContent = "Counting matching entries…";
      else if (ec.matchingCount === null) badge.textContent = "Count unavailable";
      else badge.textContent = `${ec.matchingCount} matching ${ec.matchingCount === 1 ? "entry" : "entries"}`;
    }
    if (submit) {
      submit.disabled = ec.exporting || ec.formats.size === 0 || (ec.scope === "selected" && jState.selectedIds.size === 0);
      if (ec.exporting) submit.textContent = "Preparing export…";
      else if (ec.formats.size === 0) submit.textContent = "Select a format";
      else submit.textContent = "Export now";
    }
  }

  async function runExportDownload() {
    const ec = jState.exportConfig;
    if (!ec.formats.size) {
      ec.error = "Select at least one export format.";
      renderBody();
      return;
    }
    if (ec.scope === "selected" && !jState.selectedIds.size) {
      ec.error = "Tick one or more activities on the Timeline first.";
      renderBody();
      return;
    }
    if (ec.scope === "phone" && !ec.device_id) {
      ec.error = "Choose a phone to export.";
      renderBody();
      return;
    }
    if (ec.scope === "run" && !ec.scenario_run_id) {
      ec.error = "Choose a scenario run to export.";
      renderBody();
      return;
    }
    if (ec.scope === "session" && !ec.session_id) {
      ec.error = "Choose a named recording session to export.";
      renderBody();
      return;
    }
    ec.error = "";
    ec.exporting = true;
    updateExportCountBadge();
    const chosenTz = ec.tz_name || getDisplayTimezone();
    if (ec.save_default) {
      setDisplayTimezone(chosenTz);
    }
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
      const ext = single === "manifest" ? "json" : (single === "package" ? "zip" : single);
      const fallback = `puma-journal-${payload.scope}.${ext}`;
      const fname = parseContentDispositionFilename(resp.headers.get("Content-Disposition"), fallback);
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
      renderBody();
      updateExportCountBadge();
    }
  }

  function openExportForScope(scope, overrides = {}) {
    jState.exportConfig.scope = scope;
    if (overrides.device_id !== undefined) jState.exportConfig.device_id = overrides.device_id;
    if (overrides.scenario_run_id !== undefined) jState.exportConfig.scenario_run_id = overrides.scenario_run_id;
    if (overrides.session_id !== undefined) jState.exportConfig.session_id = overrides.session_id;
    if (overrides.from !== undefined) jState.exportConfig.from = overrides.from;
    if (overrides.to !== undefined) jState.exportConfig.to = overrides.to;
    jState.exportConfig.error = "";
    switchTab("export");
  }

  function duplicateRunToBuild(srunId) {
    const runAction = async () => {
      try {
        const dup = await api(`scenario-runs/${encodeURIComponent(srunId)}/duplicate-scenario`, {});
        if (state) state.savedScenarios = await api("scenarios").catch(() => state.savedScenarios);
        if (typeof applyLoadedScenario === "function") applyLoadedScenario(dup);
        if (typeof onSwitchMode === "function") onSwitchMode("build");
        notify(`Duplicated "${dup?.name || "scenario"}" to Build.`);
      } catch (err) {
        notify(err?.message || "Could not duplicate scenario.", true);
      }
    };
    if (typeof confirmUnsavedScenarioChanges === "function") {
      confirmUnsavedScenarioChanges(() => void runAction());
    } else {
      void runAction();
    }
  }

  function renderBody() {
    const mount = getMount();
    if (!mount) return;
    const body = queryOne("#ic-j-body", mount);
    if (!body) return;
    if (jState.activeTab === "timeline") renderTimelineTab(body);
    else if (jState.activeTab === "runs") renderRunsTab(body);
    else if (jState.activeTab === "sessions") renderSessionsTab(body);
    else if (jState.activeTab === "export") renderExportTab(body);
  }

  function renderDirectionPill(entry) {
    const d = DIRECTIONS[String(entry.data_direction || "local").toLowerCase()] || DIRECTIONS.local;
    const target = entry.counterparty_device_label || entry.counterparty_device_id || "";
    const targetText = target ? ` ${esc(target)}` : "";
    return `<span class="ic-j-dir-pill ${d.cls}" title="Data direction">${esc(d.arrow)} ${esc(d.label)}${targetText ? ` · ${targetText}` : ""}</span>`;
  }

  function renderTimelineTab(host) {
    const s = jState.summary || {};
    const tz = getDisplayTimezone();
    const kpis = [
      { label: "Total", value: s.total ?? 0, tone: "" },
      { label: "Returned", value: s.returned ?? 0, tone: "info" },
      { label: "Confirmed", value: s.confirmed ?? 0, tone: "good" },
      { label: "Partial", value: s.partial ?? 0, tone: "warn" },
      { label: "Failed", value: s.failed ?? 0, tone: "bad" },
      { label: "Unreviewed", value: s.unreviewed ?? 0, tone: "" },
      { label: "Manual", value: s.manual ?? 0, tone: "group" },
      { label: "Amendments", value: s.amendments ?? 0, tone: "group" },
    ];
    const entries = jState.entries;
    const allVisibleSelected = entries.length > 0 && entries.every((e) => jState.selectedIds.has(e.id));

    const prevScroll = host.scrollTop;
    host.innerHTML = `
      <div class="ic-j-kpis" role="region" aria-label="Journal summary counts">
        ${kpis.map((k) => `
          <div class="ic-j-kpi"${k.tone ? ` data-tone="${k.tone}"` : ""}>
            <span class="ic-j-kpi-val">${Number(k.value) || 0}</span>
            <span class="ic-j-kpi-lbl">${esc(k.label)}</span>
          </div>
        `).join("")}
      </div>
      <div class="ic-j-toolbar">
        <div class="ic-j-toolbar-left">
          <label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;font-weight:600;">
            <input type="checkbox" id="ic-j-select-all"${allVisibleSelected ? " checked" : ""}${entries.length ? "" : " disabled"}>
            <span>Select all (${entries.length})</span>
          </label>
          <span class="ic-j-badge" id="ic-j-sel-count">${jState.selectedIds.size} selected</span>
          ${jState.selectedIds.size > 0 ? `<button type="button" id="ic-j-sel-clear" class="ic-btn-xs">Clear selection</button>` : ""}
        </div>
        <div class="ic-j-toolbar-right">
          <span class="ic-muted" style="font-size:11.5px;">Display TZ: ${esc(tz)}</span>
          <button type="button" id="ic-j-export-selected" class="ic-pill ic-btn-primary-dark"${jState.selectedIds.size > 0 ? "" : " disabled"}>Export selected →</button>
        </div>
      </div>
      ${jState.journalError ? `<div class="ic-j-error" role="alert">${esc(jState.journalError)}</div>` : ""}
      ${jState.loadingJournal && !entries.length
        ? `<div class="ic-j-empty">Loading Journal timeline…</div>`
        : !entries.length
          ? `<div class="ic-j-empty">No Journal entries match the current filters. Run a scenario or add a manual entry.</div>`
          : `<div class="ic-j-list">${entries.map((e) => renderJournalCardHtml(e, tz)).join("")}</div>`
      }
    `;

    queryOne("#ic-j-select-all", host)?.addEventListener("change", (ev) => {
      if (ev.target.checked) for (const e of entries) jState.selectedIds.add(e.id);
      else for (const e of entries) jState.selectedIds.delete(e.id);
      renderTimelineTab(host);
    });
    queryOne("#ic-j-sel-clear", host)?.addEventListener("click", () => {
      jState.selectedIds.clear();
      renderTimelineTab(host);
    });
    queryOne("#ic-j-export-selected", host)?.addEventListener("click", () => {
      if (!jState.selectedIds.size) return;
      openExportForScope("selected");
    });

    for (const cb of queryAll("[data-j-select]", host)) {
      cb.addEventListener("change", () => {
        const id = cb.dataset.jSelect;
        if (cb.checked) jState.selectedIds.add(id);
        else jState.selectedIds.delete(id);
        renderTimelineTab(host);
      });
    }
    for (const btn of queryAll("[data-j-outcome]", host)) {
      btn.addEventListener("click", () => {
        const id = btn.dataset.jEntry;
        const outcome = btn.dataset.jOutcome;
        const entry = entries.find((x) => x.id === id);
        void submitOutcome(id, outcome, entry?.effective_note || entry?.practitioner_note || "");
      });
    }
    for (const btn of queryAll("[data-j-toggle-details]", host)) {
      btn.addEventListener("click", () => {
        const id = btn.dataset.jToggleDetails;
        if (jState.expandedIds.has(id)) jState.expandedIds.delete(id);
        else jState.expandedIds.add(id);
        renderTimelineTab(host);
      });
    }
    for (const btn of queryAll("[data-j-toggle-amend]", host)) {
      btn.addEventListener("click", () => {
        const id = btn.dataset.jToggleAmend;
        jState.amendingId = jState.amendingId === id ? "" : id;
        renderTimelineTab(host);
      });
    }
    for (const btn of queryAll("[data-j-open-run]", host)) {
      btn.addEventListener("click", () => {
        const runId = btn.dataset.jOpenRun;
        if (!runId) return;
        jState.selectedRunId = runId;
        switchTab("runs");
        void loadRunDetail(runId);
      });
    }
    for (const form of queryAll("[data-j-amend-form]", host)) {
      form.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const id = form.dataset.jAmendForm;
        const fd = new FormData(form);
        const reason = String(fd.get("reason") || "").trim();
        if (!reason) {
          const err = queryOne("[data-j-amend-err]", form);
          if (err) { err.textContent = "Enter a short reason for this amendment."; err.hidden = false; }
          return;
        }
        const payload = {
          reason,
          activity: String(fd.get("activity") || "").trim(),
          intended_activity: String(fd.get("intended_activity") || "").trim(),
          app_name: String(fd.get("app_name") || "").trim(),
          device_label: String(fd.get("device_label") || "").trim(),
          data_direction: String(fd.get("data_direction") || "").trim(),
          practitioner_outcome: String(fd.get("practitioner_outcome") || "unreviewed").trim(),
          practitioner_note: String(fd.get("practitioner_note") || "").trim(),
        };
        const st = datetimeLocalToIso(fd.get("started_at"));
        const fi = datetimeLocalToIso(fd.get("finished_at"));
        if (st) payload.started_at = st;
        if (fi) payload.finished_at = fi;
        const submitBtn = queryOne("button[type=submit]", form);
        if (submitBtn) submitBtn.disabled = true;
        const ok = await submitAmendment(id, payload);
        if (!ok && submitBtn) submitBtn.disabled = false;
      });
    }
    for (const btn of queryAll("[data-j-amend-cancel]", host)) {
      btn.addEventListener("click", () => {
        jState.amendingId = "";
        renderTimelineTab(host);
      });
    }
    host.scrollTop = prevScroll;
  }

  function renderJournalCardHtml(e, tz) {
    const tone = toneForEntry(e);
    const checked = jState.selectedIds.has(e.id);
    const expanded = jState.expandedIds.has(e.id);
    const amending = jState.amendingId === e.id;
    const pColor = colorForDevice(e.device_id, e.device_label);
    const effOutcome = String(e.effective_practitioner_outcome || e.practitioner_outcome || "unreviewed");
    const effActivity = e.effective_intended_activity || e.intended_activity || e.effective_action_label || e.action_label || "Recorded activity";
    const effParams = e.effective_parameters || e.parameters || {};
    const paramSummary = summarizeParams(effParams);
    const effNote = e.effective_note || e.practitioner_note || "";
    const appKey = e.app_id || e.app_package || e.app_name || "blueprint";
    const startTxt = formatPractitionerTimestamp(e.started_at || e.recorded_at, tz);
    const finishTxt = e.finished_at && e.finished_at !== e.started_at ? formatPractitionerTimestamp(e.finished_at, tz) : "";
    const durTxt = formatDurationLabel(e.duration_ms, e.started_at, e.finished_at);
    const amendCount = Number(e.amendment_count || (Array.isArray(e.amendments) ? e.amendments.length : 0));
    const latestAmend = Array.isArray(e.amendments) && e.amendments.length ? e.amendments[e.amendments.length - 1] : null;
    const runTone = e.run_outcome === "failed" ? "bad"
      : (e.run_outcome === "partial" || e.run_outcome === "uncertain") ? "warn"
      : e.run_outcome === "returned" ? "info"
      : e.run_outcome === "manual" ? "group" : "";

    return `
      <article class="ic-j-card${checked ? " is-selected" : ""}" data-tone="${tone}" data-entry-id="${esc(e.id)}">
        <div class="ic-j-card-top">
          <div class="ic-j-card-head">
            <input type="checkbox" data-j-select="${esc(e.id)}"${checked ? " checked" : ""} aria-label="Select entry ${esc(effActivity)}">
            <span class="ic-j-phone-chip">
              <span class="ic-j-dot" style="background:${esc(pColor)}" aria-hidden="true"></span>
              <span>${esc(e.device_label || e.device_id || "Unassigned")}</span>
            </span>
            ${renderDirectionPill(e)}
            ${appLogo(appKey, 20, e.app_name || e.app_id || "")}
            ${e.app_name ? `<span class="ic-muted" style="font-size:12px;font-weight:600;">${esc(e.app_name)}</span>` : ""}
            ${e.entry_kind === "manual_activity" ? `<span class="ic-j-badge" data-tone="group">Manual</span>` : ""}
            ${e.entry_kind === "lifecycle_event" ? `<span class="ic-j-badge">Lifecycle</span>` : ""}
            ${amendCount > 0 ? `<span class="ic-j-badge" data-tone="group">Amended ×${amendCount}</span>` : ""}
          </div>
          <div class="ic-j-card-times">
            <span>${esc(startTxt)}${finishTxt ? ` → ${esc(finishTxt)}` : ""}</span>
            <span class="ic-j-badge">${esc(durTxt)}</span>
            ${e.run_outcome ? `<span class="ic-j-badge"${runTone ? ` data-tone="${runTone}"` : ""}>Run: ${esc(labelForOutcome(e.run_outcome))}</span>` : ""}
          </div>
        </div>
        <div class="ic-j-card-title-row">
          <span class="ic-j-card-title">${esc(effActivity)}</span>
          ${e.session_name ? `<span class="ic-j-badge">Session: ${esc(e.session_name)}</span>` : ""}
          ${e.scenario_name ? `<span class="ic-j-badge">${esc(e.scenario_name)}${e.scenario_revision ? ` · r${esc(e.scenario_revision)}` : ""}</span>` : ""}
        </div>
        ${paramSummary ? `<div class="ic-j-card-params">${esc(paramSummary)}</div>` : ""}
        ${effNote ? `<div class="ic-j-note-line"><strong>Note:</strong> ${esc(effNote)}</div>` : ""}
        <div class="ic-j-card-foot">
          <div class="ic-j-outcomes" role="group" aria-label="Practitioner outcome">
            ${OUTCOME_BUTTONS.map((ob) => `
              <button type="button" class="ic-j-out-btn" data-j-entry="${esc(e.id)}" data-j-outcome="${ob.key}" data-tone="${ob.tone}" aria-pressed="${effOutcome === ob.key ? "true" : "false"}">${esc(ob.label)}</button>
            `).join("")}
            <span class="ic-muted" style="font-size:11px;margin-left:4px;">${esc(labelForOutcome(effOutcome))}</span>
          </div>
          <div class="ic-j-card-actions">
            ${e.scenario_run_id ? `<button type="button" class="ic-btn-xs" data-j-open-run="${esc(e.scenario_run_id)}">View run</button>` : ""}
            <button type="button" class="ic-btn-xs" data-j-toggle-details="${esc(e.id)}" aria-expanded="${expanded ? "true" : "false"}">${expanded ? "Hide details" : "Details / Evidence"}</button>
            <button type="button" class="ic-btn-xs" data-j-toggle-amend="${esc(e.id)}" aria-expanded="${amending ? "true" : "false"}">${amending ? "Close amend" : "Amend"}</button>
          </div>
        </div>
        ${expanded ? renderEntryDetailsHtml(e, effParams) : ""}
        ${amending ? renderAmendFormHtml(e, latestAmend, tz) : ""}
      </article>
    `;
  }

  function renderEntryDetailsHtml(e, effParams) {
    const evList = normaliseEvidenceList(e.evidence_refs);
    const gtl = extractEntryGtlExcerpt(e);
    const amendments = Array.isArray(e.amendments) ? e.amendments : [];
    const tz = getDisplayTimezone();
    return `
      <div class="ic-j-subpanel">
        <div style="display:flex;flex-wrap:wrap;gap:10px 18px;font-size:12px;">
          <span><strong>Entry ID:</strong> <code>${esc(e.id)}</code></span>
          <span><strong>Recorded:</strong> ${esc(formatPractitionerTimestamp(e.recorded_at, tz))}</span>
          ${e.exit_code !== null && e.exit_code !== undefined ? `<span><strong>Exit code:</strong> ${esc(e.exit_code)}</span>` : ""}
          ${e.app_package ? `<span><strong>Package:</strong> <code>${esc(e.app_package)}</code></span>` : ""}
          ${e.ledger_hash ? `<span><strong>Ledger hash:</strong> <code>${esc(String(e.ledger_hash).slice(0, 16))}…</code></span>` : ""}
          ${e.scenario_run_id ? `<span><strong>Run:</strong> <button type="button" class="ic-btn-xs" data-j-open-run="${esc(e.scenario_run_id)}">${esc(e.scenario_run_id)}</button></span>` : ""}
        </div>
        ${evList.length ? `
          <div>
            <strong>Evidence</strong>
            <div class="ic-j-ev-strip" style="margin-top:5px;">
              ${evList.map((ev) => {
                if (ev.kind === "screenshot" && ev.url) {
                  return `<a class="ic-j-ev-thumb" href="${esc(ev.url)}" target="_blank" rel="noopener"><img src="${esc(ev.url)}" alt="${esc(ev.label)}" loading="lazy"><span>${esc(ev.label)}</span></a>`;
                }
                if (ev.url) {
                  return `<a class="ic-btn-xs" href="${esc(ev.url)}" target="_blank" rel="noopener">${esc(ev.label)}</a>`;
                }
                return `<span class="ic-j-badge">${esc(ev.label)}</span>`;
              }).join("")}
            </div>
          </div>
        ` : `<div class="ic-muted" style="font-size:12px;">No linked evidence files on this Journal entry.</div>`}
        ${gtl ? `<div><strong>GTL log excerpt</strong><pre class="ic-j-pre" style="margin-top:4px;">${esc(gtl)}</pre></div>` : ""}
        <div>
          <strong>Effective parameters</strong>
          <pre class="ic-j-pre" style="margin-top:4px;">${esc(JSON.stringify(effParams || {}, null, 2))}</pre>
        </div>
        ${amendments.length ? renderAmendmentHistoryHtml(amendments, tz) : ""}
      </div>
    `;
  }

  function renderAmendmentHistoryHtml(amendments, tz) {
    return `
      <div class="ic-j-amend-history">
        <strong>Append-only amendment history (${amendments.length})</strong>
        ${amendments.map((am, idx) => `
          <div class="ic-j-amend-item">
            <div><strong>#${idx + 1} · ${esc(am.amendment_reason || "Amendment")}</strong> <span class="ic-muted">· ${esc(formatPractitionerTimestamp(am.recorded_at, tz))}</span></div>
            <div style="margin-top:2px;">
              Outcome: <strong>${esc(labelForOutcome(am.practitioner_outcome))}</strong>
              ${am.intended_activity ? ` · Activity: ${esc(am.intended_activity)}` : ""}
              ${am.data_direction ? ` · Direction: ${esc(am.data_direction)}` : ""}
            </div>
            ${am.practitioner_note ? `<div class="ic-muted" style="margin-top:2px;">${esc(am.practitioner_note)}</div>` : ""}
          </div>
        `).join("")}
      </div>
    `;
  }

  function renderAmendFormHtml(e, latestAmend, tz) {
    const cur = latestAmend || e;
    const amendments = Array.isArray(e.amendments) ? e.amendments : [];
    return `
      <div class="ic-j-subpanel">
        <form data-j-amend-form="${esc(e.id)}" style="display:flex;flex-direction:column;gap:8px;">
          <strong style="font-size:12.5px;">Append amendment (original row stays immutable)</strong>
          <div class="ic-j-form-grid">
            <div class="ic-j-form-field is-full">
              <label>Reason for amendment (required)</label>
              <input name="reason" type="text" required maxlength="300" placeholder="e.g. Verified message arrived on target phone after delay">
            </div>
            <div class="ic-j-form-field">
              <label>Practitioner outcome</label>
              <select name="practitioner_outcome">
                ${["unreviewed", "confirmed", "partial", "failed", "unable_to_confirm"].map((k) =>
                  `<option value="${k}"${(cur.practitioner_outcome || "unreviewed") === k ? " selected" : ""}>${esc(labelForOutcome(k))}</option>`
                ).join("")}
              </select>
            </div>
            <div class="ic-j-form-field">
              <label>Data direction</label>
              <select name="data_direction">
                ${Object.entries(DIRECTIONS).map(([k, v]) =>
                  `<option value="${k}"${(cur.data_direction || "local") === k ? " selected" : ""}>${esc(v.arrow + " " + v.label)}</option>`
                ).join("")}
              </select>
            </div>
            <div class="ic-j-form-field">
              <label>Activity</label>
              <input name="activity" type="text" value="${esc(cur.action_label || e.action_label || "")}">
            </div>
            <div class="ic-j-form-field">
              <label>Intended activity</label>
              <input name="intended_activity" type="text" value="${esc(cur.intended_activity || e.intended_activity || "")}">
            </div>
            <div class="ic-j-form-field">
              <label>App name</label>
              <input name="app_name" type="text" value="${esc(cur.app_name || e.app_name || "")}">
            </div>
            <div class="ic-j-form-field">
              <label>Device label</label>
              <input name="device_label" type="text" value="${esc(cur.device_label || e.device_label || "")}">
            </div>
            <div class="ic-j-form-field">
              <label>Started at (local input)</label>
              <input name="started_at" type="datetime-local" value="${esc(isoToDatetimeLocal(cur.started_at || e.started_at))}">
            </div>
            <div class="ic-j-form-field">
              <label>Finished at (local input)</label>
              <input name="finished_at" type="datetime-local" value="${esc(isoToDatetimeLocal(cur.finished_at || e.finished_at))}">
            </div>
            <div class="ic-j-form-field is-full">
              <label>Practitioner note</label>
              <textarea name="practitioner_note" maxlength="4000" placeholder="Evidence or rationale for this amendment…">${esc(cur.practitioner_note || "")}</textarea>
            </div>
          </div>
          <div class="ic-j-error" data-j-amend-err hidden role="alert"></div>
          <div class="ic-j-form-actions">
            <button type="submit" class="ic-pill ic-btn-primary-dark">Append amendment</button>
            <button type="button" class="ic-pill" data-j-amend-cancel>Cancel</button>
          </div>
        </form>
        ${amendments.length ? renderAmendmentHistoryHtml(amendments, tz) : ""}
      </div>
    `;
  }

  function renderRunsTab(host) {
    const tz = getDisplayTimezone();
    const q = jState.filters.search.trim().toLowerCase();
    const devFlt = jState.filters.device_id;
    const filteredRuns = jState.runs.filter((r) => {
      if (q) {
        const hay = [r.scenario_name, r.id, (r.devices || []).join(" "), r.state, r.summary].join(" ").toLowerCase();
        if (!hay.includes(q)) return false;
      }
      if (devFlt) {
        const devLabel = mergeDeviceOptions().find((d) => d.id === devFlt)?.label || "";
        const list = (r.devices || []).map((x) => String(x).toLowerCase());
        const matchId = list.some((x) => x.includes(devFlt.toLowerCase()));
        const matchLabel = devLabel && list.some((x) => x.includes(devLabel.toLowerCase()));
        if (!matchId && !matchLabel) return false;
      }
      return true;
    });

    host.innerHTML = `
      ${jState.runsError ? `<div class="ic-j-error" role="alert" style="margin-bottom:10px;">${esc(jState.runsError)}</div>` : ""}
      <div class="ic-j-split">
        <div class="ic-j-runs-list" role="listbox" aria-label="Scenario runs">
          ${jState.loadingRuns && !jState.runs.length
            ? `<div class="ic-j-empty">Loading scenario runs…</div>`
            : !filteredRuns.length
              ? `<div class="ic-j-empty">No scenario runs match the current filter.</div>`
              : filteredRuns.map((r) => {
                const active = r.id === jState.selectedRunId;
                const tone = toneForRun(r);
                const oc = r.outcome_counts || {};
                const countBits = [
                  oc.passed ? `${oc.passed} ret` : "",
                  oc.failed ? `${oc.failed} fail` : "",
                  oc.inconclusive ? `${oc.inconclusive} unc` : "",
                ].filter(Boolean).join(" · ") || `${r.step_count || 0} steps`;
                return `
                  <button type="button" class="ic-j-run-item${active ? " is-active" : ""}" data-j-run-id="${esc(r.id)}" role="option" aria-selected="${active ? "true" : "false"}">
                    <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;width:100%;">
                      <strong style="font-size:13px;overflow-wrap:anywhere;">${esc(r.scenario_name || "Untitled scenario")}</strong>
                      <span class="ic-j-badge" data-tone="${tone}">${esc(labelForOutcome(r.state))}</span>
                    </div>
                    <div class="ic-muted" style="font-size:11.5px;">r${Number(r.scenario_revision || 1)} · ${esc(formatPractitionerTimestamp(r.started_at, tz))}</div>
                    <div style="display:flex;justify-content:space-between;font-size:11.5px;color:var(--ic-text-secondary);">
                      <span>${esc(countBits)}</span>
                      <span>${esc((r.devices || []).join(", ") || "—")}</span>
                    </div>
                  </button>
                `;
              }).join("")
          }
        </div>
        <div class="ic-j-run-detail">
          ${renderRunDetailHtml(tz)}
        </div>
      </div>
    `;

    for (const btn of queryAll("[data-j-run-id]", host)) {
      btn.addEventListener("click", () => {
        void loadRunDetail(btn.dataset.jRunId);
      });
    }
    queryOne("#ic-j-open-inspector", host)?.addEventListener("click", () => {
      if (jState.selectedRunDetail && typeof openExecutionInspector === "function") {
        openExecutionInspector(jState.selectedRunDetail, jState.runs, null, { fromJournal: true });
      }
    });
    queryOne("#ic-j-dup-run", host)?.addEventListener("click", () => {
      if (jState.selectedRunId) duplicateRunToBuild(jState.selectedRunId);
    });
    queryOne("#ic-j-export-run", host)?.addEventListener("click", () => {
      if (jState.selectedRunId) openExportForScope("run", { scenario_run_id: jState.selectedRunId });
    });
    for (const btn of queryAll("[data-j-step-outcome]", host)) {
      btn.addEventListener("click", () => {
        const entryId = btn.dataset.jStepEntry;
        const outcome = btn.dataset.jStepOutcome;
        if (!entryId) return;
        const je = jState.selectedRunJournalEntries.find((x) => x.id === entryId);
        void submitOutcome(entryId, outcome, je?.effective_note || je?.practitioner_note || "");
      });
    }
  }

  function renderRunDetailHtml(tz) {
    if (jState.loadingRunDetail) return `<div class="ic-j-empty">Loading run details…</div>`;
    const run = jState.selectedRunDetail;
    if (!run) return `<div class="ic-j-empty">Select a scenario run on the left to inspect its steps, evidence, and reviews.</div>`;
    const nodes = run.nodes || {};
    const order = Array.from(new Set([...(run.ordered_node_ids || []), ...Object.keys(nodes)])).filter((id) => Boolean(nodes[id]));
    const journalByNode = new Map();
    for (const je of jState.selectedRunJournalEntries) {
      if (!je.node_id) continue;
      if (!journalByNode.has(je.node_id) || je.entry_kind === "automated_action") {
        journalByNode.set(je.node_id, je);
      }
    }
    const tone = toneForRun(run);
    const runEndedAt = run.ended_at || run.finished_at || "";
    const runDurMs = run.total_elapsed_ms ?? run.duration_ms;
    const dur = formatDurationLabel(runDurMs, run.started_at, runEndedAt);

    return `
      <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:12px;flex-wrap:wrap;border-bottom:1px solid var(--studio-line, var(--ic-border));padding-bottom:12px;">
        <div style="display:flex;flex-direction:column;gap:4px;min-width:0;">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <h3 style="margin:0;font-size:16px;">${esc(run.scenario_name || "Scenario run")} <span class="ic-muted" style="font-weight:500;">r${Number(run.scenario_revision || 1)}</span></h3>
            <span class="ic-j-badge" data-tone="${tone}">${esc(labelForOutcome(run.state))}</span>
            ${run.execution_channel === "synthetic" || run.is_synthetic_simulation ? `<span class="ic-j-badge" data-tone="warn">Synthetic</span>` : ""}
          </div>
          <div class="ic-muted" style="font-size:12px;">
            Run <code>${esc(run.id)}</code> · Started ${esc(formatPractitionerTimestamp(run.started_at, tz))}
            ${runEndedAt ? ` · Finished ${esc(formatPractitionerTimestamp(runEndedAt, tz))}` : ""} · Duration ${esc(dur)}
          </div>
          ${run.summary ? `<div style="font-size:12.5px;">${esc(run.summary)}</div>` : ""}
        </div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;">
          ${typeof openExecutionInspector === "function" ? `<button type="button" id="ic-j-open-inspector" class="ic-pill ic-btn-primary-dark">Open in full Inspector</button>` : ""}
          <button type="button" id="ic-j-dup-run" class="ic-pill">Duplicate to Build</button>
          <button type="button" id="ic-j-export-run" class="ic-pill">Export run</button>
        </div>
      </div>
      <div class="ic-j-table-wrap">
        <table class="ic-j-table">
          <thead>
            <tr>
              <th>Step</th>
              <th>Phone</th>
              <th>Start / End / Duration</th>
              <th>State</th>
              <th>Observation / Evidence</th>
              <th>Practitioner review</th>
            </tr>
          </thead>
          <tbody>
            ${order.length ? order.map((nid) => {
              const node = nodes[nid] || {};
              const meta = run.node_meta?.[nid] || {};
              const devId = node.device_id || meta.device_id || "";
              const devLbl = node.device_label_snapshot || meta.device_label || run.historical_device_labels?.[devId] || devId || "—";
              const pColor = colorForDevice(devId, devLbl);
              const evItems = extractRunNodeEvidence(node);
              const matchedJe = journalByNode.get(nid) || null;
              const effOut = matchedJe ? String(matchedJe.effective_practitioner_outcome || matchedJe.practitioner_outcome || "unreviewed") : "";
              const nTone = node.state === "failed" ? "bad"
                : (node.state === "inconclusive" || node.state === "partial") ? "warn"
                : node.state === "passed" ? "info" : "";
              const obs = node.error || node.failure_reason || node.message || node.summary || node.observation || "";
              const gtlItem = evItems.find((x) => x.kind.includes("gtl") || x.kind.includes("log"));
              const stepAppId = meta.app_id || node.app_id || node.app || "blueprint";
              const stepAppName = meta.app_name || node.app_label || node.app_id || "";
              const stepLabel = meta.label || meta.action_label || meta.action_id || node.label || node.action_label || node.action_id || nid;
              const stepEndedAt = node.ended_at || node.finished_at || "";
              const stepDurMs = node.timing?.total_elapsed_ms ?? node.duration_ms;
              return `
                <tr>
                  <td>
                    <div style="display:flex;align-items:center;gap:6px;">
                      ${appLogo(stepAppId, 18, stepAppName || stepAppId)}
                      <div>
                        <strong>${esc(stepLabel)}</strong>
                        ${stepAppName ? `<div class="ic-muted" style="font-size:11px;">${esc(stepAppName)}</div>` : ""}
                      </div>
                    </div>
                  </td>
                  <td>
                    <span class="ic-j-phone-chip">
                      <span class="ic-j-dot" style="background:${esc(pColor)}" aria-hidden="true"></span>
                      <span>${esc(devLbl)}</span>
                    </span>
                  </td>
                  <td style="white-space:nowrap;font-size:11.5px;">
                    <div>${esc(formatPractitionerTimestamp(node.started_at, tz))}</div>
                    ${stepEndedAt ? `<div class="ic-muted">${esc(formatPractitionerTimestamp(stepEndedAt, tz))}</div>` : ""}
                    <div style="font-weight:600;">${esc(formatDurationLabel(stepDurMs, node.started_at, stepEndedAt))}</div>
                  </td>
                  <td><span class="ic-j-badge"${nTone ? ` data-tone="${nTone}"` : ""}>${esc(labelForOutcome(node.state || "pending"))}</span></td>
                  <td style="min-width:190px;max-width:340px;">
                    ${obs ? `<div style="font-size:12px;margin-bottom:4px;overflow-wrap:anywhere;">${esc(obs)}</div>` : ""}
                    ${evItems.length ? `<div class="ic-j-ev-strip">
                      ${evItems.map((ev) => ev.kind === "screenshot" && ev.url
                        ? `<a class="ic-j-ev-thumb" href="${esc(ev.url)}" target="_blank" rel="noopener"><img src="${esc(ev.url)}" alt="${esc(ev.label)}" loading="lazy" style="width:96px;height:60px;"><span>${esc(ev.label)}</span></a>`
                        : (ev.url ? `<a class="ic-btn-xs" href="${esc(ev.url)}" target="_blank" rel="noopener">${esc(ev.label)}</a>` : "")
                      ).join("")}
                    </div>` : (!obs ? `<span class="ic-muted">—</span>` : "")}
                    ${gtlItem?.text ? `<details style="margin-top:4px;"><summary style="cursor:pointer;font-size:11.5px;">GTL preview</summary><pre class="ic-j-pre" style="margin-top:4px;">${esc(gtlItem.text)}</pre></details>` : ""}
                  </td>
                  <td style="min-width:170px;">
                    ${matchedJe ? `
                      <div class="ic-j-outcomes">
                        ${OUTCOME_BUTTONS.map((ob) => `
                          <button type="button" class="ic-j-out-btn" data-j-step-entry="${esc(matchedJe.id)}" data-j-step-outcome="${ob.key}" data-tone="${ob.tone}" aria-pressed="${effOut === ob.key ? "true" : "false"}">${esc(ob.label)}</button>
                        `).join("")}
                      </div>
                    ` : `<span class="ic-muted" style="font-size:11.5px;">No linked Journal entry</span>`}
                  </td>
                </tr>
              `;
            }).join("") : `<tr><td colspan="6" class="ic-muted">No steps recorded in this run.</td></tr>`}
          </tbody>
        </table>
      </div>
    `;
  }

  function renderSessionsTab(host) {
    const tz = getDisplayTimezone();
    const sessions = mergeSessionOptions();
    const active = resolveActiveSession();

    host.innerHTML = `
      ${active ? `
        <section class="ic-j-panel is-live" aria-label="Active recording session">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
            <div>
              <h3 style="margin:0;font-size:15px;">
                <span class="ic-journal-live-dot" aria-hidden="true"></span>
                Active session: ${esc(active.name || active.id)}
              </h3>
              <div class="ic-muted" style="font-size:12px;margin-top:3px;">
                Started ${esc(formatPractitionerTimestamp(active.started_at, tz))}
                ${active.classification ? ` · Classification: ${esc(active.classification)}` : ""}
              </div>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <button type="button" id="ic-j-sess-add-manual" class="ic-pill">+ Add manual entry</button>
              <button type="button" id="ic-j-sess-view-active" class="ic-pill">View in Timeline</button>
              <button type="button" id="ic-j-sess-export-active" class="ic-pill">Export session</button>
              <button type="button" id="ic-j-sess-stop-active" class="ic-pill ic-btn-primary-dark">Stop session</button>
            </div>
          </div>
        </section>
      ` : ""}
      <section class="ic-j-panel" aria-label="Start named recording session">
        <h3 style="margin:0;font-size:15px;">Start named recording session</h3>
        <form id="ic-j-sess-start-form" class="ic-j-form-grid" style="align-items:end;">
          <div class="ic-j-form-field">
            <label for="ic-j-sess-name">Session name</label>
            <input id="ic-j-sess-name" name="name" type="text" required maxlength="120" placeholder="e.g. Case 2026-041 Bench Validation">
          </div>
          <div class="ic-j-form-field">
            <label for="ic-j-sess-class">Classification (optional)</label>
            <input id="ic-j-sess-class" name="classification" list="ic-j-sess-class-opts" maxlength="60" placeholder="bench, casework, validation, synthetic…">
            <datalist id="ic-j-sess-class-opts">
              <option value="bench"></option>
              <option value="casework"></option>
              <option value="validation"></option>
              <option value="synthetic"></option>
              <option value="training"></option>
            </datalist>
          </div>
          <div class="ic-j-form-actions">
            <button type="submit" class="ic-pill ic-btn-primary-dark"${active ? " title=\"Starts a new session\"" : ""}>Start session</button>
          </div>
        </form>
      </section>
      <section class="ic-j-panel" aria-label="All recording sessions">
        <h3 style="margin:0;font-size:15px;">Recording sessions (${sessions.length})</h3>
        ${!sessions.length
          ? `<div class="ic-j-empty">No named recording sessions yet.</div>`
          : `<div class="ic-j-table-wrap">
              <table class="ic-j-table">
                <thead>
                  <tr>
                    <th>Session</th>
                    <th>Status</th>
                    <th>Started</th>
                    <th>Stopped</th>
                    <th>Duration</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  ${sessions.map((s) => {
                    const isLive = s.status === "recording";
                    return `
                      <tr>
                        <td>
                          <strong>${esc(s.name || s.id)}</strong>
                          ${s.classification ? ` <span class="ic-j-badge">${esc(s.classification)}</span>` : ""}
                          <div class="ic-muted" style="font-size:11px;"><code>${esc(s.id)}</code></div>
                        </td>
                        <td><span class="ic-j-badge" data-tone="${isLive ? "bad" : "muted"}">${isLive ? "Recording" : esc(labelForOutcome(s.status || "stopped"))}</span></td>
                        <td style="white-space:nowrap;">${esc(formatPractitionerTimestamp(s.started_at, tz))}</td>
                        <td style="white-space:nowrap;">${s.stopped_at ? esc(formatPractitionerTimestamp(s.stopped_at, tz)) : "—"}</td>
                        <td>${esc(formatDurationLabel(0, s.started_at, s.stopped_at))}</td>
                        <td>
                          <div style="display:flex;gap:5px;flex-wrap:wrap;">
                            <button type="button" class="ic-btn-xs" data-j-sess-view="${esc(s.id)}">View in Timeline</button>
                            <button type="button" class="ic-btn-xs" data-j-sess-export="${esc(s.id)}">Export session</button>
                            ${isLive ? `<button type="button" class="ic-btn-xs" data-j-sess-stop="${esc(s.id)}" data-j-sess-name="${esc(s.name || s.id)}">Stop</button>` : ""}
                          </div>
                        </td>
                      </tr>
                    `;
                  }).join("")}
                </tbody>
              </table>
            </div>`
        }
      </section>
    `;

    queryOne("#ic-j-sess-start-form", host)?.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.currentTarget);
      await startNamedSession(fd.get("name"), fd.get("classification"));
    });
    queryOne("#ic-j-sess-add-manual", host)?.addEventListener("click", () => {
      openManualDrawer({ session_id: active?.id || "" });
    });
    queryOne("#ic-j-sess-view-active", host)?.addEventListener("click", () => {
      jState.filters.session_id = active?.id || "";
      switchTab("timeline");
      void loadJournal();
    });
    queryOne("#ic-j-sess-export-active", host)?.addEventListener("click", () => {
      openExportForScope("session", { session_id: active?.id || "" });
    });
    queryOne("#ic-j-sess-stop-active", host)?.addEventListener("click", () => {
      void stopNamedSession(active?.id, active?.name);
    });
    for (const btn of queryAll("[data-j-sess-view]", host)) {
      btn.addEventListener("click", () => {
        jState.filters.session_id = btn.dataset.jSessView || "";
        switchTab("timeline");
        void loadJournal();
      });
    }
    for (const btn of queryAll("[data-j-sess-export]", host)) {
      btn.addEventListener("click", () => {
        openExportForScope("session", { session_id: btn.dataset.jSessExport || "" });
      });
    }
    for (const btn of queryAll("[data-j-sess-stop]", host)) {
      btn.addEventListener("click", () => {
        void stopNamedSession(btn.dataset.jSessStop, btn.dataset.jSessName);
      });
    }
  }

  function renderExportTab(host) {
    const ec = jState.exportConfig;
    const devices = mergeDeviceOptions();
    const sessions = mergeSessionOptions();
    const runs = jState.runs || [];
    if (!ec.device_id && devices.length) ec.device_id = devices[0].id;
    if (!ec.scenario_run_id && runs.length) ec.scenario_run_id = runs[0].id;
    if (!ec.session_id && sessions.length) ec.session_id = sessions[0].id;
    const chosenTz = ec.tz_name || getDisplayTimezone();
    const sampleIso = jState.entries[0]?.started_at || new Date().toISOString();

    host.innerHTML = `
      <section class="ic-j-panel ic-j-export-section" aria-label="Export scope">
        <h3 style="margin:0;font-size:15px;">1. Choose export scope</h3>
        <div class="ic-j-scopes" role="radiogroup" aria-label="Export scope">
          ${EXPORT_SCOPES.map((sc) => {
            const sel = ec.scope === sc.id;
            const extra = sc.id === "selected" ? ` (${jState.selectedIds.size} selected)` : "";
            return `
              <button type="button" class="ic-j-scope-card${sel ? " is-selected" : ""}" data-j-scope="${sc.id}" role="radio" aria-checked="${sel ? "true" : "false"}">
                <strong style="font-size:13px;">${esc(sc.title)}${esc(extra)}</strong>
                <span class="ic-muted" style="font-size:11.5px;">${esc(sc.desc)}</span>
              </button>
            `;
          }).join("")}
        </div>
        <div id="ic-j-scope-params" style="margin-top:8px;">
          ${renderExportScopeParamsHtml(ec, devices, runs, sessions)}
        </div>
      </section>
      <section class="ic-j-panel ic-j-export-section" aria-label="Export formats">
        <h3 style="margin:0;font-size:15px;">2. Select formats</h3>
        <div class="ic-j-formats">
          ${EXPORT_FORMATS.map((f) => `
            <label class="ic-j-format-opt">
              <input type="checkbox" data-j-fmt="${f.id}"${ec.formats.has(f.id) ? " checked" : ""}>
              <span>
                <strong style="display:block;">${esc(f.label)}</strong>
                <span class="ic-muted" style="font-size:11.5px;">${esc(f.desc)}</span>
              </span>
            </label>
          `).join("")}
        </div>
      </section>
      <section class="ic-j-panel ic-j-export-section" aria-label="Export timezone">
        <h3 style="margin:0;font-size:15px;">3. Timezone &amp; export</h3>
        <div class="ic-j-form-grid">
          <div class="ic-j-form-field">
            <label for="ic-j-exp-tz-filter">Filter timezones</label>
            <input id="ic-j-exp-tz-filter" type="search" value="${esc(ec.tz_filter)}" placeholder="Filter 419 IANA zones (e.g. London, UTC, Tokyo)…">
          </div>
          <div class="ic-j-form-field">
            <label for="ic-j-exp-tz-select">Timestamp timezone (CSV &amp; Excel)</label>
            <select id="ic-j-exp-tz-select">${renderTimezoneOptionsHtml(chosenTz, ec.tz_filter)}</select>
          </div>
        </div>
        <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;font-size:12px;">
          <label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;">
            <input type="checkbox" id="ic-j-exp-tz-default"${ec.save_default ? " checked" : ""}>
            <span>Use as default display timezone</span>
          </label>
          <span class="ic-muted" id="ic-j-exp-tz-preview">Preview: ${esc(formatPractitionerTimestamp(sampleIso, chosenTz))}</span>
        </div>
        ${ec.error ? `<div class="ic-j-error" role="alert">${esc(ec.error)}</div>` : ""}
        <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;padding-top:6px;border-top:1px solid var(--studio-line, var(--ic-border));">
          <span class="ic-j-badge" id="ic-j-export-count" data-tone="info">Counting matching entries…</span>
          <button type="button" id="ic-j-export-submit" class="ic-pill ic-btn-primary-dark">Export now</button>
        </div>
      </section>
    `;

    for (const card of queryAll("[data-j-scope]", host)) {
      card.addEventListener("click", () => {
        ec.scope = card.dataset.jScope;
        ec.error = "";
        renderExportTab(host);
        void refreshExportCount();
      });
    }
    queryOne("#ic-j-exp-phone", host)?.addEventListener("change", (ev) => {
      ec.device_id = ev.target.value || "";
      void refreshExportCount();
    });
    queryOne("#ic-j-exp-run", host)?.addEventListener("change", (ev) => {
      ec.scenario_run_id = ev.target.value || "";
      void refreshExportCount();
    });
    queryOne("#ic-j-exp-session", host)?.addEventListener("change", (ev) => {
      ec.session_id = ev.target.value || "";
      void refreshExportCount();
    });
    queryOne("#ic-j-exp-from", host)?.addEventListener("change", (ev) => {
      ec.from = ev.target.value || "";
      void refreshExportCount();
    });
    queryOne("#ic-j-exp-to", host)?.addEventListener("change", (ev) => {
      ec.to = ev.target.value || "";
      void refreshExportCount();
    });
    queryOne("#ic-j-go-timeline-sel", host)?.addEventListener("click", () => {
      switchTab("timeline");
    });
    for (const cb of queryAll("[data-j-fmt]", host)) {
      cb.addEventListener("change", () => {
        const id = cb.dataset.jFmt;
        if (cb.checked) ec.formats.add(id);
        else ec.formats.delete(id);
        ec.error = "";
        updateExportCountBadge();
      });
    }
    const tzFilter = queryOne("#ic-j-exp-tz-filter", host);
    const tzSelect = queryOne("#ic-j-exp-tz-select", host);
    const tzPreview = queryOne("#ic-j-exp-tz-preview", host);
    if (tzFilter && tzSelect) {
      tzFilter.addEventListener("input", () => {
        ec.tz_filter = tzFilter.value || "";
        tzSelect.innerHTML = renderTimezoneOptionsHtml(ec.tz_name || chosenTz, ec.tz_filter);
        if (!tzSelect.value && tzSelect.options.length > 0) {
          tzSelect.selectedIndex = 0;
          ec.tz_name = tzSelect.value;
        }
        if (tzPreview) tzPreview.textContent = `Preview: ${formatPractitionerTimestamp(sampleIso, ec.tz_name || chosenTz)}`;
      });
      tzSelect.addEventListener("change", () => {
        ec.tz_name = tzSelect.value || getDisplayTimezone();
        if (tzPreview) tzPreview.textContent = `Preview: ${formatPractitionerTimestamp(sampleIso, ec.tz_name)}`;
      });
    }
    queryOne("#ic-j-exp-tz-default", host)?.addEventListener("change", (ev) => {
      ec.save_default = Boolean(ev.target.checked);
    });
    queryOne("#ic-j-export-submit", host)?.addEventListener("click", () => {
      void runExportDownload();
    });

    updateExportCountBadge();
  }

  function renderExportScopeParamsHtml(ec, devices, runs, sessions) {
    if (ec.scope === "phone") {
      return `
        <div class="ic-j-form-field" style="max-width:420px;">
          <label for="ic-j-exp-phone">Phone</label>
          <select id="ic-j-exp-phone">
            ${devices.length
              ? devices.map((d) => `<option value="${esc(d.id)}"${d.id === ec.device_id ? " selected" : ""}>${esc(d.label)}</option>`).join("")
              : `<option value="">No phones recorded</option>`}
          </select>
        </div>
      `;
    }
    if (ec.scope === "run") {
      return `
        <div class="ic-j-form-field" style="max-width:540px;">
          <label for="ic-j-exp-run">Scenario run</label>
          <select id="ic-j-exp-run">
            ${runs.length
              ? runs.map((r) => `<option value="${esc(r.id)}"${r.id === ec.scenario_run_id ? " selected" : ""}>${esc(r.scenario_name || "Untitled")} · r${Number(r.scenario_revision || 1)} · ${esc(r.id)}</option>`).join("")
              : `<option value="">No scenario runs recorded</option>`}
          </select>
        </div>
      `;
    }
    if (ec.scope === "selected") {
      return `
        <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;font-size:12.5px;">
          <span><strong>${jState.selectedIds.size}</strong> ${jState.selectedIds.size === 1 ? "activity" : "activities"} currently selected on the Timeline.</span>
          <button type="button" id="ic-j-go-timeline-sel" class="ic-btn-xs">Go to Timeline to adjust selection</button>
        </div>
      `;
    }
    if (ec.scope === "date_range") {
      return `
        <div class="ic-j-form-grid" style="max-width:540px;">
          <div class="ic-j-form-field">
            <label for="ic-j-exp-from">From (local time)</label>
            <input id="ic-j-exp-from" type="datetime-local" value="${esc(ec.from)}">
          </div>
          <div class="ic-j-form-field">
            <label for="ic-j-exp-to">To (local time)</label>
            <input id="ic-j-exp-to" type="datetime-local" value="${esc(ec.to)}">
          </div>
        </div>
      `;
    }
    if (ec.scope === "session") {
      return `
        <div class="ic-j-form-field" style="max-width:480px;">
          <label for="ic-j-exp-session">Named recording session</label>
          <select id="ic-j-exp-session">
            ${sessions.length
              ? sessions.map((s) => `<option value="${esc(s.id)}"${s.id === ec.session_id ? " selected" : ""}>${esc(s.name || s.id)}${s.status === "recording" ? " (live)" : ""}</option>`).join("")
              : `<option value="">No recording sessions found</option>`}
          </select>
        </div>
      `;
    }
    // all_phones: live preview of participating phones roster & Source -> Target matrix
    const phones = jState.phones || [];
    const dirs = jState.directions || [];
    return `
      <div class="ic-j-form-grid">
        <div>
          <strong style="display:block;font-size:12.5px;margin-bottom:6px;">Participating phones (${phones.length})</strong>
          ${phones.length ? `
            <div class="ic-j-table-wrap">
              <table class="ic-j-table">
                <thead><tr><th>Phone</th><th>Total</th><th>→ Out</th><th>← In</th><th>⇄ Bi</th><th>● Loc</th></tr></thead>
                <tbody>
                  ${phones.map((p) => `
                    <tr>
                      <td><span class="ic-j-phone-chip"><span class="ic-j-dot" style="background:${esc(colorForDevice(p.device_id, p.device_label))}" aria-hidden="true"></span><span>${esc(p.device_label || p.device_id || "Unassigned")}</span></span></td>
                      <td>${Number(p.total_actions || 0)}</td>
                      <td>${Number(p.outbound || 0)}</td>
                      <td>${Number(p.inbound || 0)}</td>
                      <td>${Number(p.bidirectional || 0)}</td>
                      <td>${Number(p.local || 0)}</td>
                    </tr>
                  `).join("")}
                </tbody>
              </table>
            </div>
          ` : `<div class="ic-muted" style="font-size:12px;">No participating phones recorded yet.</div>`}
        </div>
        <div>
          <strong style="display:block;font-size:12.5px;margin-bottom:6px;">Source → Target data directions (${dirs.length})</strong>
          ${dirs.length ? `
            <div class="ic-j-table-wrap">
              <table class="ic-j-table">
                <thead><tr><th>Source</th><th>Direction</th><th>Target</th><th>App</th><th>Count</th></tr></thead>
                <tbody>
                  ${dirs.map((d) => {
                    const meta = DIRECTIONS[String(d.data_direction || "local").toLowerCase()] || DIRECTIONS.local;
                    return `
                      <tr>
                        <td>${esc(d.source_label || d.source_device_id || "Unassigned")}</td>
                        <td><span class="ic-j-dir-pill ${meta.cls}">${esc(meta.arrow)} ${esc(meta.label)}</span></td>
                        <td>${esc(d.target_label || d.target_device_id || "External / Local")}</td>
                        <td>${esc(d.app_name || "—")}</td>
                        <td>${Number(d.action_count || 0)}</td>
                      </tr>
                    `;
                  }).join("")}
                </tbody>
              </table>
            </div>
          ` : `<div class="ic-muted" style="font-size:12px;">No directional interactions recorded yet.</div>`}
        </div>
      </div>
    `;
  }

  function openManualDrawer(prefill = {}) {
    jState.manualDrawerOpen = true;
    jState.manualError = "";
    jState.manualPrefill = prefill || {};
    renderManualDrawer();
    requestAnimationFrame(() => queryOne("#ic-j-man-activity", getMount())?.focus());
  }

  function closeManualDrawer() {
    jState.manualDrawerOpen = false;
    jState.manualError = "";
    renderManualDrawer();
  }

  function renderManualDrawer() {
    const mount = getMount();
    if (!mount) return;
    const host = queryOne("#ic-j-drawer-host", mount);
    if (!host) return;
    if (!jState.manualDrawerOpen) {
      host.innerHTML = "";
      return;
    }
    const devices = mergeDeviceOptions();
    const sessions = mergeSessionOptions();
    const active = resolveActiveSession();
    const defaultSessionId = jState.manualPrefill.session_id ?? active?.id ?? "";
    const nowLocal = isoToDatetimeLocal(new Date().toISOString());
    const appNames = Array.from(new Set(
      Object.values(state?.apps || {}).map((a) => String(a?.name || "").trim()).filter(Boolean)
    )).sort((a, b) => a.localeCompare(b));

    host.innerHTML = `
      <div class="ic-j-drawer-backdrop" id="ic-j-man-backdrop">
        <div class="ic-j-drawer" role="dialog" aria-modal="true" aria-labelledby="ic-j-man-title">
          <div class="ic-j-drawer-head">
            <h3 id="ic-j-man-title" style="margin:0;font-size:16px;">Add manual Journal entry</h3>
            <button type="button" class="ic-btn-xs" id="ic-j-man-close" aria-label="Close manual entry dialog">Close</button>
          </div>
          <form id="ic-j-man-form" style="display:flex;flex-direction:column;gap:10px;">
            <div class="ic-j-form-grid">
              <div class="ic-j-form-field is-full">
                <label for="ic-j-man-activity">Activity performed (required)</label>
                <input id="ic-j-man-activity" name="activity" type="text" required maxlength="400" placeholder="e.g. Placed manual test call from Handset A to Handset B">
              </div>
              <div class="ic-j-form-field">
                <label for="ic-j-man-device">Phone</label>
                <select id="ic-j-man-device" name="device_id">
                  <option value="">Unassigned / custom label</option>
                  ${devices.map((d) => `<option value="${esc(d.id)}"${d.id === jState.filters.device_id ? " selected" : ""}>${esc(d.label)}</option>`).join("")}
                </select>
              </div>
              <div class="ic-j-form-field">
                <label for="ic-j-man-device-label">Phone label override</label>
                <input id="ic-j-man-device-label" name="device_label" type="text" maxlength="120" placeholder="Optional custom label">
              </div>
              <div class="ic-j-form-field">
                <label for="ic-j-man-app">Application</label>
                <input id="ic-j-man-app" name="app_name" list="ic-j-man-apps-list" maxlength="120" placeholder="e.g. WhatsApp, Phone, Chrome">
                <datalist id="ic-j-man-apps-list">
                  ${appNames.map((n) => `<option value="${esc(n)}"></option>`).join("")}
                </datalist>
              </div>
              <div class="ic-j-form-field">
                <label for="ic-j-man-dir">Data direction</label>
                <select id="ic-j-man-dir" name="data_direction">
                  ${Object.entries(DIRECTIONS).map(([k, v]) =>
                    `<option value="${k}"${k === "local" ? " selected" : ""}>${esc(v.arrow + " " + v.label)}</option>`
                  ).join("")}
                </select>
              </div>
              <div class="ic-j-form-field">
                <label for="ic-j-man-counterparty">Counterparty phone (optional)</label>
                <select id="ic-j-man-counterparty" name="counterparty_device_id">
                  <option value="">None / external</option>
                  ${devices.map((d) => `<option value="${esc(d.id)}">${esc(d.label)}</option>`).join("")}
                </select>
              </div>
              <div class="ic-j-form-field">
                <label for="ic-j-man-session">Named session</label>
                <select id="ic-j-man-session" name="session_id">
                  <option value="">No session</option>
                  ${sessions.map((s) => `<option value="${esc(s.id)}"${s.id === defaultSessionId ? " selected" : ""}>${esc(s.name || s.id)}${s.status === "recording" ? " (live)" : ""}</option>`).join("")}
                </select>
              </div>
              <div class="ic-j-form-field">
                <label for="ic-j-man-start">Started at (local time)</label>
                <input id="ic-j-man-start" name="started_at" type="datetime-local" value="${esc(nowLocal)}">
              </div>
              <div class="ic-j-form-field">
                <label for="ic-j-man-finish">Finished at (local time)</label>
                <input id="ic-j-man-finish" name="finished_at" type="datetime-local" value="${esc(nowLocal)}">
              </div>
              <div class="ic-j-form-field">
                <label for="ic-j-man-outcome">Practitioner outcome</label>
                <select id="ic-j-man-outcome" name="practitioner_outcome">
                  ${["unreviewed", "confirmed", "partial", "failed", "unable_to_confirm"].map((k) =>
                    `<option value="${k}">${esc(labelForOutcome(k))}</option>`
                  ).join("")}
                </select>
              </div>
              <div class="ic-j-form-field is-full">
                <label for="ic-j-man-note">Notes / observations</label>
                <textarea id="ic-j-man-note" name="note" maxlength="4000" placeholder="Record what was observed on the handset(s)…"></textarea>
              </div>
            </div>
            ${jState.manualError ? `<div class="ic-j-error" role="alert">${esc(jState.manualError)}</div>` : ""}
            <div class="ic-j-form-actions" style="justify-content:flex-end;">
              <button type="button" class="ic-pill" id="ic-j-man-cancel">Cancel</button>
              <button type="submit" class="ic-pill ic-btn-primary-dark" id="ic-j-man-submit">Save manual entry</button>
            </div>
          </form>
        </div>
      </div>
    `;

    queryOne("#ic-j-man-backdrop", host)?.addEventListener("click", (ev) => {
      if (ev.target.id === "ic-j-man-backdrop") closeManualDrawer();
    });
    queryOne("#ic-j-man-close", host)?.addEventListener("click", closeManualDrawer);
    queryOne("#ic-j-man-cancel", host)?.addEventListener("click", closeManualDrawer);
    queryOne("#ic-j-man-form", host)?.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.currentTarget);
      const activity = String(fd.get("activity") || "").trim();
      if (!activity) {
        jState.manualError = "Enter the activity description.";
        renderManualDrawer();
        return;
      }
      const deviceId = String(fd.get("device_id") || "").trim();
      const customLabel = String(fd.get("device_label") || "").trim();
      const chosenDevice = devices.find((d) => d.id === deviceId);
      const payload = {
        activity,
        device_id: deviceId,
        device_label: customLabel || chosenDevice?.label || "",
        app_name: String(fd.get("app_name") || "").trim(),
        data_direction: String(fd.get("data_direction") || "local").trim(),
        counterparty_device_id: String(fd.get("counterparty_device_id") || "").trim(),
        started_at: datetimeLocalToIso(fd.get("started_at")) || new Date().toISOString(),
        finished_at: datetimeLocalToIso(fd.get("finished_at")) || datetimeLocalToIso(fd.get("started_at")) || new Date().toISOString(),
        practitioner_outcome: String(fd.get("practitioner_outcome") || "unreviewed").trim(),
        note: String(fd.get("note") || "").trim(),
        session_id: String(fd.get("session_id") || "").trim(),
      };
      const btn = queryOne("#ic-j-man-submit", host);
      if (btn) btn.disabled = true;
      await submitManualEntry(payload);
    });
  }

  async function refresh() {
    ensureShell();
    syncChrome();
    const tasks = [loadJournal(), loadRuns(), loadSessions()];
    await Promise.all(tasks);
    if (jState.activeTab === "runs" && jState.selectedRunId) {
      await loadRunDetail(jState.selectedRunId);
    } else if (jState.activeTab === "export") {
      await refreshExportCount();
    }
  }

  async function open(opts = {}) {
    const mount = ensureShell();
    if (!mount) return;
    mount.hidden = false;
    mount.dataset.journalOpen = "true";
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
      jState.exportConfig.scenario_run_id = opts.runId;
    }
    const nextTab = opts.tab || (opts.runId ? "runs" : jState.activeTab || "timeline");
    jState.activeTab = JOURNAL_TABS.some((t) => t.id === nextTab) ? nextTab : "timeline";
    syncChrome();
    renderBody();
    await refresh();
  }

  async function handleRunFinished(srunId) {
    if (srunId && (!jState.selectedRunId || !isVisible())) {
      jState.selectedRunId = srunId;
    }
    if (!isVisible()) return;
    await Promise.all([loadJournal(), loadRuns()]);
    if (jState.activeTab === "runs" && srunId && jState.selectedRunId === srunId) {
      await loadRunDetail(srunId);
    } else if (jState.activeTab === "export") {
      await refreshExportCount();
    }
  }

  if (typeof globalThis.addEventListener === "function") {
    globalThis.addEventListener("puma:timezone-changed", (ev) => {
      const nextTz = ev?.detail?.timezone;
      if (nextTz) jState.exportConfig.tz_name = nextTz;
      if (isVisible()) renderBody();
    });
  }

  if (getMount()) {
    ensureShell();
    syncChrome();
  }

  return { open, refresh, syncChrome, handleRunFinished };
}
