/**
 * PUMA Canvas × OpenVAL Journal — Contextual Batch Action Bar (`0.6.0-beta.2`)
 * Pure ESM, zero side effects on import.
 * Language: en-GB (artefact, colour, organise, behaviour).
 */

function fallbackEsc(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

const FORMULA_PREFIX_RE = /^[=+\-@\t\r]/;
const STRIPPED_FORMULA_PREFIX_RE = /^[=+\-@]/;

const DEFAULT_EXPORT_COLS = [
  { id: "id", label: "ID" },
  { id: "timestamp", label: "Date & time" },
  { id: "device", label: "Phone" },
  { id: "app", label: "App" },
  { id: "activity", label: "Activity" },
  { id: "state", label: "Execution" },
  { id: "evidence", label: "Evidence" },
  { id: "review", label: "Status" },
  { id: "notes", label: "Notes" },
];

const batchBarBoundEls = new WeakSet();
const batchBarStateByEl = new WeakMap();

/**
 * Prefix spreadsheet formula-triggering characters with a leading apostrophe
 * so exported CSV/TSV cells are treated as plain text.
 * When `stripControlWhitespace` is true (for TSV), CR/LF/TAB characters are
 * collapsed first and the resulting string is re-checked.
 */
export function neutralizeFormulaCell(value, { stripControlWhitespace = false } = {}) {
  if (value === null || value === undefined) return "";
  const raw = String(value);
  if (!raw) return "";
  if (stripControlWhitespace) {
    const stripped = raw.replace(/[\r\n\t]+/g, " ").replace(/ {2,}/g, " ").trim();
    if (!stripped) return "";
    if (FORMULA_PREFIX_RE.test(raw) || FORMULA_PREFIX_RE.test(stripped) || STRIPPED_FORMULA_PREFIX_RE.test(stripped)) {
      return `'${stripped}`;
    }
    return stripped;
  }
  if (FORMULA_PREFIX_RE.test(raw)) {
    return `'${raw}`;
  }
  const afterCtrl = raw.replace(/[\r\n\t]+/g, "").trimStart();
  if (STRIPPED_FORMULA_PREFIX_RE.test(afterCtrl)) {
    return `'${raw}`;
  }
  return raw;
}

function csvEscapeCell(value) {
  const safe = neutralizeFormulaCell(value);
  if (/[",\r\n]/.test(safe)) {
    return `"${safe.replace(/"/g, '""')}"`;
  }
  return safe;
}

function resolveBatchCellValue(entry, colId, helpers = {}) {
  if (!entry || typeof entry !== "object") return "";
  switch (colId) {
    case "id":
      if (typeof helpers.displayId === "function") return helpers.displayId(entry);
      return Number.isFinite(Number(entry.seq)) && Number(entry.seq) > 0
        ? `JRN-${String(Math.trunc(Number(entry.seq))).padStart(4, "0")}`
        : String(entry.id ?? "");
    case "ts":
    case "timestamp": {
      const rawTs = entry.started_at || entry.recorded_at || "";
      return typeof helpers.formatTs === "function" ? helpers.formatTs(rawTs) : rawTs;
    }
    case "phone":
    case "device":
      return entry.device_display_label || entry.device_label || entry.device_id || "";
    case "app":
      return entry.app_name || entry.app_id || "";
    case "activity":
      return typeof helpers.activity === "function"
        ? helpers.activity(entry)
        : (entry.effective_action_label || entry.effective_intended_activity || entry.action_label || entry.intended_activity || "");
    case "state":
    case "execution":
      return typeof helpers.stateLabel === "function"
        ? helpers.stateLabel(entry)
        : (entry.run_outcome || "");
    case "relations": {
      const rels = Array.isArray(entry.derived_relations) ? entry.derived_relations : [];
      return rels.map((r) => `${r?.relation_type || "linked"} ${r?.peer_entry_id || ""}`.trim()).join("; ");
    }
    case "evidence": {
      const refs = Array.isArray(entry.evidence_refs) ? entry.evidence_refs : [];
      return refs.map((r) => String(r?.filename || r?.label || r?.path || r?.kind || "artefact").split(/[\\/]/).pop()).join("; ");
    }
    case "review":
    case "verdict":
      return typeof helpers.outcome === "function"
        ? helpers.outcome(entry)
        : (entry.effective_practitioner_outcome || entry.practitioner_outcome || "unreviewed");
    case "notes":
      return typeof helpers.note === "function"
        ? helpers.note(entry)
        : (entry.effective_note ?? entry.practitioner_note ?? "");
    default:
      return Object.prototype.hasOwnProperty.call(entry, colId) ? entry[colId] : "";
  }
}

export function formatRowsAsCsv(rows = [], cols = DEFAULT_EXPORT_COLS, helpers = {}) {
  const rowList = Array.isArray(rows) ? rows : [];
  const dataCols = (Array.isArray(cols) && cols.length ? cols : DEFAULT_EXPORT_COLS)
    .filter((c) => c && c.id && c.id !== "chk");
  if (!rowList.length || !dataCols.length) return "";
  const header = dataCols.map((c) => csvEscapeCell(c.label || c.id)).join(",");
  const lines = [header];
  for (const row of rowList) {
    lines.push(dataCols.map((c) => csvEscapeCell(resolveBatchCellValue(row, c.id, helpers))).join(","));
  }
  return lines.join("\n");
}

export function formatRowsAsJson(rows = [], cols = DEFAULT_EXPORT_COLS, helpers = {}) {
  const rowList = Array.isArray(rows) ? rows : [];
  if (!rowList.length) return "[]";
  const hasExplicitCols = Array.isArray(cols) && cols.length > 0;
  if (!hasExplicitCols) {
    return JSON.stringify(rowList, null, 2);
  }
  const dataCols = cols.filter((c) => c && c.id && c.id !== "chk");
  const out = rowList.map((row) => {
    const obj = {};
    for (const c of dataCols) {
      const val = resolveBatchCellValue(row, c.id, helpers);
      obj[c.id] = val === undefined ? null : val;
    }
    return obj;
  });
  return JSON.stringify(out, null, 2);
}

function readDomSelectedRows(el) {
  const pane = el && typeof el.closest === "function" ? el.closest("#ov-grid-pane") : null;
  const scroll = pane && typeof pane.querySelector === "function" ? pane.querySelector("#ov-grid-scroll") : null;
  if (!scroll || typeof scroll.querySelectorAll !== "function") return { cols: [], rows: [] };
  const headers = Array.from(scroll.querySelectorAll("thead th[data-ov-col]"))
    .filter((th) => th.dataset?.ovCol && th.dataset.ovCol !== "chk")
    .map((th) => {
      const labelEl = th.querySelector(".ov-th-label");
      return {
        id: String(th.dataset.ovCol),
        label: String(labelEl?.textContent || th.dataset.ovCol).trim(),
      };
    });
  const trs = Array.from(scroll.querySelectorAll("tbody tr[data-ov-row].is-selected"));
  const rows = trs.map((tr) => {
    const obj = { id: String(tr.dataset?.ovRow || "") };
    for (const h of headers) {
      const td = tr.querySelector(`td[data-ov-col="${h.id}"]`);
      if (!td) {
        obj[h.id] = "";
        continue;
      }
      const sel = td.querySelector("select");
      const rawText = sel ? (sel.value ?? "") : String(td.textContent ?? "").replace(/\s+/g, " ").trim();
      obj[h.id] = rawText === "—" ? "" : rawText;
    }
    return obj;
  });
  return { cols: headers, rows };
}

function flashCopyButton(btn, label) {
  if (!btn) return;
  const orig = btn.dataset?.ovOrigLabel || btn.textContent || label;
  if (btn.dataset) btn.dataset.ovOrigLabel = orig;
  btn.textContent = "Copied";
  if (typeof setTimeout === "function") {
    setTimeout(() => {
      if (btn.textContent === "Copied") btn.textContent = orig;
    }, 1200);
  }
}

function bindBatchBarEvents(el) {
  if (!el || typeof el.addEventListener !== "function" || batchBarBoundEls.has(el)) return;
  batchBarBoundEls.add(el);
  el.addEventListener("click", (ev) => {
    const target = ev.target;
    if (!target || typeof target.closest !== "function") return;
    const copyBtn = target.closest("[data-ov-batch-copy]");
    if (!copyBtn || copyBtn.disabled) return;
    const fmt = String(copyBtn.getAttribute("data-ov-batch-copy") || "").toLowerCase();
    const props = batchBarStateByEl.get(el) || {};
    let cols = Array.isArray(props.columns) && props.columns.length ? props.columns : DEFAULT_EXPORT_COLS;
    let rows = Array.isArray(props.selectedRows) && props.selectedRows.length
      ? props.selectedRows
      : (Array.isArray(props.rows) && props.rows.length ? props.rows : null);
    let helpers = props.helpers || {};
    if (!rows) {
      const domData = readDomSelectedRows(el);
      if (domData.rows.length) {
        rows = domData.rows;
        cols = domData.cols.length ? domData.cols : DEFAULT_EXPORT_COLS;
        helpers = {};
      } else {
        rows = [];
      }
    }
    if (!rows.length) return;
    if (fmt === "csv") {
      const csv = formatRowsAsCsv(rows, cols, helpers);
      if (typeof props.onCopyCsv === "function") {
        props.onCopyCsv(csv, rows);
        flashCopyButton(copyBtn, "CSV");
        return;
      }
      if (typeof navigator !== "undefined" && navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
        navigator.clipboard.writeText(csv).then(() => flashCopyButton(copyBtn, "CSV")).catch(() => {});
      }
    } else if (fmt === "json") {
      const json = formatRowsAsJson(rows, props.columns, helpers);
      if (typeof props.onCopyJson === "function") {
        props.onCopyJson(json, rows);
        flashCopyButton(copyBtn, "JSON");
        return;
      }
      if (typeof navigator !== "undefined" && navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
        navigator.clipboard.writeText(json).then(() => flashCopyButton(copyBtn, "JSON")).catch(() => {});
      }
    }
  });
  el.addEventListener("change", (ev) => {
    const target = ev.target;
    if (!target || typeof target.closest !== "function") return;
    const verdictSel = target.closest("[data-ov-batch-verdict-select]");
    if (!verdictSel || verdictSel.disabled) return;
    const val = String(verdictSel.value || "").trim().toLowerCase();
    if (!val) return;
    const props = batchBarStateByEl.get(el) || {};
    if (typeof props.onSetVerdict === "function") {
      verdictSel.value = "";
      props.onSetVerdict(val);
    }
  });
}

export function renderBatchBar({
  esc = fallbackEsc,
  el,
  selectedCount = 0,
  totalVisible = 0,
  busy = false,
  rows = null,
  selectedRows = null,
  columns = null,
  helpers = null,
  onCopyCsv = null,
  onCopyJson = null,
  onSetVerdict = null,
} = {}) {
  if (!el) return;
  const count = Math.max(0, Number(selectedCount) || 0);
  if (!count) {
    el.hidden = true;
    el.innerHTML = "";
    batchBarStateByEl.delete(el);
    return;
  }

  batchBarStateByEl.set(el, { rows, selectedRows, columns, helpers, onCopyCsv, onCopyJson, onSetVerdict });
  const safeEsc = typeof esc === "function" ? esc : fallbackEsc;
  const total = Math.max(count, Number(totalVisible) || 0);
  const disabledAttr = busy ? " disabled" : "";
  const confirmLabel = busy ? "Updating…" : "Confirm selected";

  el.hidden = false;
  el.innerHTML = `<div class="ov-batch-bar-inner" role="region" aria-label="Batch actions for selected entries" aria-busy="${busy ? "true" : "false"}"><span class="ov-batch-count"><strong>${safeEsc(count)}</strong> of ${safeEsc(total)} selected</span><div class="ov-batch-actions"><button type="button" class="ov-btn ov-btn-good" data-ov-action="batch-confirm"${disabledAttr}>${confirmLabel}</button><button type="button" class="ov-btn" data-ov-action="batch-reset-unreviewed" title="Reset selected entries to unreviewed"${disabledAttr}>Reset unreviewed</button><select class="ov-select ov-batch-verdict-select" id="ov-batch-verdict-select" data-ov-batch-verdict-select="1" aria-label="Set verdict for selected entries" title="Set a verdict for all selected entries"${disabledAttr}><option value="">Set verdict…</option><option value="confirmed">Confirmed</option><option value="partial">Partial</option><option value="failed">Failed</option><option value="unable_to_confirm">Unable to confirm</option><option value="unreviewed">Reset to unreviewed</option></select><button type="button" class="ov-btn" data-ov-action="open-bind"${disabledAttr}>Add to session…</button><span class="ov-batch-copy-group" role="group" aria-label="Copy selected entries" style="display:inline-flex;align-items:center;gap:4px;"><span class="ov-batch-copy-label" style="font-size:11.5px;color:var(--ov-text-secondary);">Copy selected:</span><button type="button" class="ov-btn ov-btn-xs" data-ov-batch-copy="csv" aria-label="Copy selected entries as CSV" title="Copy selected entries as CSV"${disabledAttr}>CSV</button><button type="button" class="ov-btn ov-btn-xs" data-ov-batch-copy="json" aria-label="Copy selected entries as JSON" title="Copy selected entries as JSON"${disabledAttr}>JSON</button></span><button type="button" class="ov-btn ov-btn-primary" data-ov-action="export-selected"${disabledAttr}>Export selected →</button><button type="button" class="ov-btn ov-btn-ghost" data-ov-action="clear-selection">Clear selection</button></div></div>`;
  bindBatchBarEvents(el);
}
