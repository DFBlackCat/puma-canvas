/**
 * PUMA Canvas × OpenVAL Journal — Grid Renderer (`0.6.0-beta.2`)
 * Pure ESM, zero side effects on import.
 * Language: en-GB (artefact, colour, organise, behaviour).
 */

import { renderEntryRow } from "./row.js";

function fallbackEsc(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function hasInSet(collection, value) {
  if (!collection) return false;
  if (typeof collection.has === "function") return collection.has(value);
  if (Array.isArray(collection)) return collection.includes(value);
  return false;
}

function lookupMapOrObj(store, key) {
  if (!store || !key) return undefined;
  if (typeof store.get === "function") return store.get(key);
  return Object.prototype.hasOwnProperty.call(store, key) ? store[key] : undefined;
}

function resolveOutcome(entry, ctx) {
  const eff = ctx?.eff;
  if (eff && typeof eff.outcome === "function") return String(eff.outcome(entry) || "unreviewed").toLowerCase();
  return String(entry?.effective_practitioner_outcome || entry?.practitioner_outcome || "unreviewed").toLowerCase();
}

function resolvePackageId(items) {
  for (const item of items) {
    if (item?.package_name) return String(item.package_name);
    if (item?.package_id) return String(item.package_id);
    if (item?.app_package) return String(item.app_package);
  }
  const sampleId = String(items[0]?.app_id || "").trim();
  if (sampleId && /^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$/i.test(sampleId)) {
    return sampleId;
  }
  return "";
}

function collectVersions(items, ctx) {
  const versions = new Set();
  let pinMismatch = false;
  const appPins = ctx?.appPins || ctx?.pinnedApps;

  for (const item of items) {
    const ver = String(item?.app_version || "").trim();
    if (ver) versions.add(ver);
    if (item?.version_drift || item?.pin_mismatch || item?.app_version_mismatch) {
      pinMismatch = true;
    }
    const pinned = item?.pinned_version
      || item?.expected_app_version
      || lookupMapOrObj(appPins, item?.app_id)
      || lookupMapOrObj(appPins, item?.package_name);
    if (pinned && ver && String(pinned).trim() !== ver) {
      pinMismatch = true;
    }
  }
  if (versions.size > 1) {
    pinMismatch = true;
  }
  return { versions: Array.from(versions), pinMismatch };
}

function collectDeviceAliases(items, ctx) {
  const seen = new Map();
  const deviceLabelById = ctx?.deviceLabelById;
  for (const item of items) {
    const devId = String(item?.device_id || "").trim();
    const alias = String(
      item?.device_display_label
      || lookupMapOrObj(deviceLabelById, devId)
      || item?.device_label
      || devId,
    ).trim();
    const key = devId || alias;
    if (!key || seen.has(key)) continue;
    seen.set(key, { id: devId, alias });
  }
  return Array.from(seen.values());
}

function countEvidence(items) {
  let total = 0;
  for (const item of items) {
    if (Array.isArray(item?.evidence_refs)) total += item.evidence_refs.length;
  }
  return total;
}

const CLEAN_COLUMNS = [
  { id: "chk", label: "" },
  { id: "timestamp", label: "Date & time" },
  { id: "phone", label: "Phone" },
  { id: "app", label: "App" },
  { id: "activity", label: "Activity" },
  { id: "run_step", label: "Run / step" },
  { id: "evidence", label: "Evidence" },
  { id: "review", label: "Status" },
  { id: "notes", label: "Notes" },
  { id: "inspect", label: "Inspect" },
];

const CLEAN_DISALLOWED_COL_IDS = new Set([
  "id",
  "state",
  "execution",
  "relations",
  "phone_app",
]);

const PLAIN_COLUMN_LABELS = {
  id: "ID",
  ts: "Time",
  timestamp: "Time",
  device: "Phone",
  phone: "Phone",
  app: "App",
  phone_app: "Phone & app",
  activity: "Activity",
  run_step: "Run / step",
  state: "Execution",
  execution: "Execution",
  relations: "Linked",
  evidence: "Evidence",
  review: "Verdict",
  verdict: "Verdict",
  notes: "Notes",
  inspect: "Inspect",
};

const CLEAN_COLUMN_LABELS = {
  ts: "Date & time",
  timestamp: "Date & time",
  device: "Phone",
  phone: "Phone",
  app: "App",
  activity: "Activity",
  run_step: "Run / step",
  evidence: "Evidence",
  review: "Status",
  verdict: "Status",
  notes: "Notes",
  inspect: "Inspect",
};

export const MIN_COL_WIDTHS = {
  chk: 32,
  id: 76,
  ts: 102,
  timestamp: 102,
  phone: 148,
  device: 148,
  app: 96,
  activity: 196,
  run_step: 112,
  state: 158,
  execution: 158,
  relations: 80,
  evidence: 72,
  review: 156,
  verdict: 156,
  notes: 132,
  inspect: 78,
};

export function getMinColWidth(colId) {
  const key = String(colId || "").trim();
  if (Object.prototype.hasOwnProperty.call(MIN_COL_WIDTHS, key)) {
    return MIN_COL_WIDTHS[key];
  }
  return 88;
}

const DEFAULT_COL_WIDTHS_BY_DENSITY = {
  clean: {
    chk: 32,
    ts: 108,
    timestamp: 108,
    phone: 148,
    device: 148,
    app: 112,
    activity: 228,
    run_step: 124,
    evidence: 116,
    review: 168,
    verdict: 168,
    notes: 156,
    inspect: 78,
  },
  compact: {
    chk: 32,
    id: 112,
    ts: 112,
    timestamp: 112,
    phone: 172,
    device: 172,
    app: 136,
    activity: 220,
    run_step: 132,
    state: 178,
    execution: 178,
    relations: 84,
    evidence: 80,
    review: 176,
    verdict: 176,
    notes: 156,
    inspect: 78,
  },
  detailed: {
    chk: 32,
    id: 112,
    ts: 112,
    timestamp: 112,
    phone: 172,
    device: 172,
    app: 136,
    activity: 220,
    run_step: 132,
    state: 178,
    execution: 178,
    relations: 84,
    evidence: 84,
    review: 176,
    verdict: 176,
    notes: 164,
    inspect: 78,
  },
  technical: {
    chk: 32,
    id: 112,
    ts: 112,
    timestamp: 112,
    phone: 172,
    device: 172,
    app: 136,
    activity: 210,
    run_step: 132,
    state: 178,
    execution: 178,
    relations: 84,
    evidence: 80,
    review: 176,
    verdict: 176,
    notes: 148,
    inspect: 78,
  },
};

const FILTERABLE_COLUMN_IDS = new Set([
  "id",
  "ts",
  "timestamp",
  "device",
  "phone",
  "app",
  "activity",
  "state",
  "execution",
  "evidence",
  "review",
  "verdict",
  "notes",
]);

function expandPhoneAppCols(colList) {
  const out = [];
  const seen = new Set();
  for (const col of colList) {
    if (!col || !col.id) continue;
    if (col.id === "phone_app") {
      if (!seen.has("phone") && !seen.has("device")) {
        seen.add("phone");
        out.push({ id: "phone", label: "Phone" });
      }
      if (!seen.has("app")) {
        seen.add("app");
        out.push({ id: "app", label: "App" });
      }
      continue;
    }
    if (seen.has(col.id)) continue;
    seen.add(col.id);
    out.push(col);
  }
  return out;
}

function lookupColumnWidth(columnWidths, colId) {
  if (!columnWidths || !colId) return null;
  const keys = [colId];
  const alias = columnAliasId(colId);
  if (alias) keys.push(alias);
  for (const key of keys) {
    const raw = typeof columnWidths.get === "function"
      ? columnWidths.get(key)
      : (Object.prototype.hasOwnProperty.call(columnWidths, key) ? columnWidths[key] : undefined);
    if (raw === undefined || raw === null || raw === "") continue;
    const n = Number(raw);
    if (Number.isFinite(n) && n > 0) {
      return Math.max(getMinColWidth(colId), Math.min(1200, Math.round(n)));
    }
  }
  return null;
}

export function clampColumnWidths(cols, columnWidths, density) {
  const norm = normaliseDensity(density);
  const defaults = DEFAULT_COL_WIDTHS_BY_DENSITY[norm] || DEFAULT_COL_WIDTHS_BY_DENSITY.detailed;
  const widthsById = {};
  let totalWidth = 0;
  for (const c of Array.isArray(cols) ? cols : []) {
    if (!c || !c.id) continue;
    if (c.id === "chk") {
      const w = defaults.chk || 32;
      widthsById.chk = w;
      totalWidth += w;
      continue;
    }
    const minW = getMinColWidth(c.id);
    const explicit = lookupColumnWidth(columnWidths, c.id);
    const rawDef = Object.prototype.hasOwnProperty.call(defaults, c.id) ? defaults[c.id] : minW;
    const safeDef = Number.isFinite(Number(rawDef)) && Number(rawDef) > 0 ? Number(rawDef) : minW;
    const clamped = explicit !== null
      ? Math.max(minW, Math.min(1200, Math.round(explicit)))
      : Math.max(minW, Math.min(1200, Math.round(safeDef)));
    widthsById[c.id] = clamped;
    totalWidth += clamped;
  }
  return { widthsById, totalWidth };
}

function normaliseColumnList(input) {
  if (!input) return [];
  const out = [];
  const seen = new Set();
  const push = (val) => {
    const id = String(val || "").trim();
    if (!id || seen.has(id)) return;
    seen.add(id);
    out.push(id);
  };
  if (typeof input.forEach === "function" && typeof input !== "string") {
    input.forEach((v) => push(v));
  } else if (Array.isArray(input)) {
    for (const v of input) push(v);
  }
  return out;
}

export function togglePinColumn(pinnedColumns, colId) {
  const id = String(colId || "").trim();
  const current = normaliseColumnList(pinnedColumns);
  if (!id || id === "chk" || id === "inspect") return current;
  const alias = columnAliasId(id);
  const exists = current.some((c) => c === id || (alias && c === alias));
  if (exists) {
    return current.filter((c) => c !== id && (!alias || c !== alias));
  }
  return [...current, id];
}

export function hideColumn(hiddenColumns, colId) {
  const id = String(colId || "").trim();
  const current = normaliseColumnList(hiddenColumns);
  if (!id || id === "chk") return current;
  if (current.includes(id)) return current;
  return [...current, id];
}

export function resetColumnWidths(columnWidthsByDensity, density) {
  if (
    columnWidthsByDensity
    && typeof columnWidthsByDensity === "object"
    && !Array.isArray(columnWidthsByDensity)
    && density
  ) {
    return { ...columnWidthsByDensity, [String(density)]: {} };
  }
  return {};
}

export function computePinnedOffsets(cols, pinnedColumns, widthsById = {}) {
  const rawPinned = normaliseColumnList(pinnedColumns).filter((id) => id !== "inspect");
  const pinnedDataIds = new Set();
  for (const id of rawPinned) {
    pinnedDataIds.add(id);
    const alias = columnAliasId(id);
    if (alias) pinnedDataIds.add(alias);
  }
  const hasPinnedData = Array.isArray(cols) && cols.some((c) => c && c.id !== "chk" && pinnedDataIds.has(c.id));
  const pinnedSet = new Set();
  const leftById = {};
  let lastPinnedId = "";
  if (!hasPinnedData) {
    return { pinnedSet, leftById, lastPinnedId };
  }
  let left = 0;
  for (const c of Array.isArray(cols) ? cols : []) {
    if (!c || !c.id || c.id === "inspect") continue;
    const shouldPin = c.id === "chk" || pinnedDataIds.has(c.id);
    if (!shouldPin) continue;
    pinnedSet.add(c.id);
    leftById[c.id] = Math.round(left);
    lastPinnedId = c.id;
    const rawW = widthsById && Object.prototype.hasOwnProperty.call(widthsById, c.id)
      ? Number(widthsById[c.id])
      : getMinColWidth(c.id);
    const safeW = Number.isFinite(rawW) && rawW > 0 ? rawW : getMinColWidth(c.id);
    left += Math.max(c.id === "chk" ? 32 : getMinColWidth(c.id), Math.round(safeW));
  }
  return { pinnedSet, leftById, lastPinnedId };
}

export function recalculateStickyOffsets(container) {
  if (!container || typeof container.querySelectorAll !== "function") return;
  container.querySelectorAll("table.ov-grid-table").forEach((table) => {
    const colEls = Array.from(table.querySelectorAll("colgroup > col[data-ov-col]"));
    const widthMap = {};
    colEls.forEach((colEl) => {
      const cid = colEl.getAttribute("data-ov-col") || "";
      if (!cid) return;
      const styleW = parseFloat(colEl.style?.width || "");
      const minW = cid === "chk" ? 32 : getMinColWidth(cid);
      const rectW = typeof colEl.getBoundingClientRect === "function" ? colEl.getBoundingClientRect().width : 0;
      const resolved = Number.isFinite(rectW) && rectW > 0 ? rectW : (Number.isFinite(styleW) && styleW > 0 ? styleW : minW);
      widthMap[cid] = Math.max(minW, Math.round(resolved));
    });

    const headCells = Array.from(table.querySelectorAll("thead th[data-ov-col]"));
    const pinnedIds = [];
    headCells.forEach((th) => {
      if (th.classList?.contains("is-pinned-col")) {
        pinnedIds.push(th.getAttribute("data-ov-col") || "");
      }
    });
    if (!pinnedIds.length) return;
    let runningLeft = 0;
    const leftMap = {};
    let lastId = "";
    pinnedIds.forEach((cid) => {
      if (!cid) return;
      leftMap[cid] = runningLeft;
      lastId = cid;
      runningLeft += widthMap[cid] || (cid === "chk" ? 32 : getMinColWidth(cid));
    });
    table.querySelectorAll("th.is-pinned-col, td.is-pinned-col").forEach((cell) => {
      const cid = cell.getAttribute("data-ov-col") || cell.getAttribute("data-col-id") || "";
      if (Object.prototype.hasOwnProperty.call(leftMap, cid)) {
        cell.style.left = `${leftMap[cid]}px`;
      }
      if (cid === lastId) cell.classList.add("is-pinned-last");
      else cell.classList.remove("is-pinned-last");
    });
  });
}

function hasAnyExplicitWidth(columnWidths, cols) {
  if (!columnWidths || !Array.isArray(cols)) return false;
  return cols.some((c) => c && c.id !== "chk" && lookupColumnWidth(columnWidths, c.id) !== null);
}

function buildColgroupHtml(esc, cols, widthsById) {
  const colTags = cols.map((c) => {
    if (!c || !c.id) return "";
    const minW = c.id === "chk" ? 32 : getMinColWidth(c.id);
    const rawW = widthsById && Object.prototype.hasOwnProperty.call(widthsById, c.id)
      ? Number(widthsById[c.id])
      : minW;
    const targetW = Number.isFinite(rawW) && rawW > 0 ? Math.max(minW, Math.round(rawW)) : minW;
    return `<col data-ov-col="${esc(c.id)}" style="width:${targetW}px;">`;
  }).join("");
  return `<colgroup>${colTags}</colgroup>`;
}

function ensureUtilityColumns(cols, hiddenSet) {
  const out = Array.isArray(cols) ? [...cols] : [];
  const hasCol = (id) => out.some((c) => c && c.id === id);
  if (!hasCol("run_step") && !hasInSet(hiddenSet, "run_step")) {
    const actIdx = out.findIndex((c) => c && c.id === "activity");
    const runStepCol = { id: "run_step", label: "Run / step" };
    if (actIdx >= 0) out.splice(actIdx + 1, 0, runStepCol);
    else {
      const evIdx = out.findIndex((c) => c && (c.id === "evidence" || c.id === "review" || c.id === "verdict" || c.id === "notes"));
      if (evIdx >= 0) out.splice(evIdx, 0, runStepCol);
      else out.push(runStepCol);
    }
  }
  if (!hasCol("inspect") && !hasInSet(hiddenSet, "inspect")) {
    out.push({ id: "inspect", label: "Inspect" });
  }
  return out;
}

function bindColResizerGuards(container) {
  if (!container || typeof container.querySelectorAll !== "function") return;
  container.querySelectorAll(".ov-col-resizer").forEach((handle) => {
    const restoreDraggable = (th) => {
      if (th) th.setAttribute("draggable", "true");
    };
    const disableWhileDragging = () => {
      const th = handle.closest("th");
      if (!th) return;
      th.setAttribute("draggable", "false");
      if (typeof window === "undefined") return;
      const cleanup = () => {
        restoreDraggable(th);
        window.removeEventListener("pointerup", cleanup);
        window.removeEventListener("pointercancel", cleanup);
        window.removeEventListener("mouseup", cleanup);
      };
      window.addEventListener("pointerup", cleanup);
      window.addEventListener("pointercancel", cleanup);
      window.addEventListener("mouseup", cleanup);
    };
    handle.addEventListener("pointerdown", disableWhileDragging);
    handle.addEventListener("mousedown", disableWhileDragging);
    handle.addEventListener("dragstart", (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
    });
    handle.addEventListener("click", (ev) => {
      ev.stopPropagation();
    });
  });
}

function normaliseDensity(density) {
  const s = String(density || "detailed").toLowerCase();
  if (s === "clean" || s === "compact" || s === "technical") return s;
  return "detailed";
}

function resolveColumnLabel(col, density, hideAppInCombined = false) {
  const id = String(col?.id || "");
  if (density === "clean") {
    if (id === "phone_app" && hideAppInCombined) return "Phone";
    if (Object.prototype.hasOwnProperty.call(CLEAN_COLUMN_LABELS, id)) {
      return CLEAN_COLUMN_LABELS[id];
    }
  }
  if (Object.prototype.hasOwnProperty.call(PLAIN_COLUMN_LABELS, id)) {
    return PLAIN_COLUMN_LABELS[id];
  }
  return String(col?.label || id);
}

function columnAliasId(id) {
  if (id === "ts") return "timestamp";
  if (id === "timestamp") return "ts";
  if (id === "phone") return "device";
  if (id === "device") return "phone";
  if (id === "review") return "verdict";
  if (id === "verdict") return "review";
  return "";
}

function isColumnFiltered(activeColFilters, colId) {
  if (!activeColFilters || !colId) return false;
  const keys = [colId];
  const alias = columnAliasId(colId);
  if (alias) keys.push(alias);

  for (const key of keys) {
    if (typeof activeColFilters.get === "function") {
      if (activeColFilters.get(key)) return true;
    } else if (typeof activeColFilters.has === "function") {
      if (activeColFilters.has(key)) return true;
    } else if (Array.isArray(activeColFilters)) {
      if (activeColFilters.includes(key)) return true;
    } else if (typeof activeColFilters === "object") {
      if (Object.prototype.hasOwnProperty.call(activeColFilters, key) && Boolean(activeColFilters[key])) {
        return true;
      }
    }
  }
  return false;
}

export function applyColumnOrder(cols, columnOrder) {
  const expanded = expandPhoneAppCols(Array.isArray(cols) ? cols : []);
  const colList = expanded.filter((c) => c && c.id);
  if (!colList.length) return [];

  const chkCols = [];
  const inspectCols = [];
  const byId = new Map();
  const rest = [];
  for (const col of colList) {
    if (col.id === "chk") {
      if (!chkCols.length) chkCols.push(col);
      continue;
    }
    if (col.id === "inspect") {
      if (!inspectCols.length) inspectCols.push(col);
      continue;
    }
    if (!byId.has(col.id)) {
      byId.set(col.id, col);
      rest.push(col);
    }
  }

  if (!Array.isArray(columnOrder) || !columnOrder.length) {
    return [...chkCols, ...rest, ...inspectCols];
  }

  const ordered = [];
  const used = new Set();
  for (const rawId of columnOrder) {
    const id = String(rawId || "").trim();
    if (!id || id === "chk" || id === "inspect") continue;
    if (id === "phone_app") {
      const phoneKey = byId.has("phone") ? "phone" : (byId.has("device") ? "device" : "");
      if (phoneKey && !used.has(phoneKey)) {
        used.add(phoneKey);
        ordered.push(byId.get(phoneKey));
      }
      if (byId.has("app") && !used.has("app")) {
        used.add("app");
        ordered.push(byId.get("app"));
      }
      continue;
    }
    let matchedId = byId.has(id) ? id : "";
    if (!matchedId) {
      const alias = columnAliasId(id);
      if (alias && byId.has(alias)) matchedId = alias;
    }
    if (!matchedId || used.has(matchedId)) continue;
    used.add(matchedId);
    ordered.push(byId.get(matchedId));
  }

  for (const col of rest) {
    if (!used.has(col.id)) {
      ordered.push(col);
    }
  }

  return [...chkCols, ...ordered, ...inspectCols];
}

function buildTableHead(esc, cols, allChecked, options = {}) {
  const scoped = options && options.scoped ? options.scoped : null;
  const activeColFilters = options ? options.activeColFilters : null;
  const density = normaliseDensity(options?.density);
  const hideAppInCombined = Boolean(options?.hideAppInCombined);
  const columnWidths = options ? options.columnWidths : null;
  const pinnedMeta = options && options.pinnedMeta ? options.pinnedMeta : { pinnedSet: new Set(), leftById: {}, lastPinnedId: "" };
  let chkAttr;
  if (scoped) {
    const idsAttr = Array.isArray(scoped.entryIds) ? scoped.entryIds.join(",") : "";
    chkAttr = `data-ov-chk-all-scoped="${esc(scoped.key)}" data-ov-entry-ids="${esc(idsAttr)}" aria-label="Select all entries in ${esc(scoped.name)}"`;
  } else {
    chkAttr = 'id="ov-chk-all" aria-label="Select all visible rows"';
  }
  const chkPinned = pinnedMeta.pinnedSet.has("chk");
  const chkCls = ["is-chk", chkPinned ? "is-pinned-col" : "", pinnedMeta.lastPinnedId === "chk" ? "is-pinned-last" : ""].filter(Boolean).join(" ");
  const chkStyle = chkPinned ? ` style="left:${pinnedMeta.leftById.chk ?? 0}px;"` : "";
  const dataCols = cols.filter((c) => c && c.id !== "chk");
  const headCells = dataCols.map((c) => {
    const colLabel = resolveColumnLabel(c, density, hideAppInCombined);
    if (c.id === "inspect") {
      return `<th role="columnheader" class="is-inspect" data-ov-col="inspect" data-col-id="inspect"><span class="ov-th-label">${esc(colLabel)}</span></th>`;
    }
    const isFilterable = FILTERABLE_COLUMN_IDS.has(c.id);
    const filterKey = (c.id === "phone_app" || c.id === "phone") ? "device" : c.id;
    const isFiltered = isFilterable && (
      isColumnFiltered(activeColFilters, filterKey)
      || isColumnFiltered(activeColFilters, c.id)
      || (c.id === "phone_app" && isColumnFiltered(activeColFilters, "app"))
    );
    const filterTitle = isFiltered
      ? `Filtered by ${colLabel} — click to edit`
      : `Filter by ${colLabel}`;
    const filterBtnHtml = isFilterable
      ? `<button type="button" class="ov-col-filter-btn${isFiltered ? " is-active" : ""}" data-ov-col-filter-btn="${esc(filterKey)}" aria-label="Filter ${esc(colLabel)}" aria-haspopup="dialog" aria-expanded="false" title="${esc(filterTitle)}"><svg width="11" height="11" viewBox="0 0 16 16" fill="${isFiltered ? "currentColor" : "none"}" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" aria-hidden="true"><path d="M2 3h12L9.5 8.5v4.5l-3-1.5v-3L2 3z"/></svg></button>`
      : "";
    const explicitW = lookupColumnWidth(columnWidths, c.id);
    const isPinned = pinnedMeta.pinnedSet.has(c.id);
    const isPinnedLast = pinnedMeta.lastPinnedId === c.id;
    const thCls = [
      `is-${esc(c.id)}`,
      (c.id === "phone" || c.id === "device") ? "is-phone" : "",
      "ov-th-draggable",
      "ov-th-resizable",
      explicitW !== null ? "is-col-resized" : "",
      isPinned ? "is-pinned-col" : "",
      isPinnedLast ? "is-pinned-last" : "",
    ].filter(Boolean).join(" ");
    const thStyleParts = [];
    if (isPinned) thStyleParts.push(`left:${pinnedMeta.leftById[c.id] ?? 0}px`);
    const thStyle = thStyleParts.length ? ` style="${thStyleParts.join(";")};"` : "";
    const resizerHtml = `<span class="ov-col-resizer" data-ov-col-resizer="${esc(c.id)}" role="separator" aria-orientation="vertical" aria-label="Resize ${esc(colLabel)} column" title="Drag to resize ${esc(colLabel)} column" draggable="false"></span>`;
    return `<th role="columnheader" class="${thCls}" draggable="true" data-ov-col-drag="${esc(c.id)}" data-ov-col="${esc(c.id)}" data-col-id="${esc(c.id)}" tabindex="0" title="${esc(colLabel)} — drag to reorder, or press Alt+Left / Alt+Right"${thStyle}><div class="ov-th-inner"><span class="ov-th-label">${esc(colLabel)}</span>${filterBtnHtml}</div>${resizerHtml}</th>`;
  }).join("");
  return `<thead><tr role="row"><th role="columnheader" class="${chkCls}" data-ov-col="chk" data-col-id="chk"${chkStyle}><input type="checkbox" ${chkAttr}${allChecked ? " checked" : ""}></th>${headCells}</tr></thead>`;
}

function buildRowCtx(baseCtx, cols, rowIndex, density, selected, focused, entry, columnOrder, hideAppInCombined = false, columnWidths = undefined, pinnedMeta = undefined) {
  return {
    ...baseCtx,
    esc: typeof baseCtx?.esc === "function" ? baseCtx.esc : fallbackEsc,
    cols,
    columnOrder,
    columnWidths,
    pinnedMeta,
    rowIndex,
    density,
    selected,
    focused,
    hideAppInCombined: Boolean(hideAppInCombined),
    entriesById: baseCtx?.entriesById,
    deviceLabelById: baseCtx?.deviceLabelById,
    entry,
  };
}

export function computeVisibleColumns(columns, hiddenSet, entries, density, columnOrder, viewMode) {
  const normDensity = normaliseDensity(density);
  const hideApp = viewMode === "apps";
  if (normDensity === "clean") {
    const filteredClean = CLEAN_COLUMNS.filter((col) => {
      if (col.id === "chk") return true;
      if (hideApp && col.id === "app") return false;
      if (hasInSet(hiddenSet, col.id)) return false;
      if (col.id === "timestamp" && hasInSet(hiddenSet, "ts")) return false;
      if (col.id === "phone" && hasInSet(hiddenSet, "device")) return false;
      if (col.id === "review" && hasInSet(hiddenSet, "verdict")) return false;
      return true;
    });
    return applyColumnOrder(filteredClean, columnOrder);
  }

  const colList = ensureUtilityColumns(expandPhoneAppCols(Array.isArray(columns) ? columns : []), hiddenSet);
  const rowList = Array.isArray(entries) ? entries : [];
  const anyRelations = rowList.some(
    (e) => (Array.isArray(e?.derived_relations) && e.derived_relations.length > 0) || Boolean(e?.clock_discrepancy),
  );

  const filtered = colList.filter((col) => {
    if (!col || hasInSet(hiddenSet, col.id)) return false;
    if (hideApp && col.id === "app") return false;
    if (col.id === "relations" && !anyRelations) return false;
    if ((col.id === "phone" && hasInSet(hiddenSet, "device")) || (col.id === "device" && hasInSet(hiddenSet, "phone"))) return false;
    return true;
  });
  return applyColumnOrder(filtered, columnOrder);
}

export function renderGrid({
  esc = fallbackEsc,
  el,
  entries = [],
  cols = [],
  columnOrder,
  columnWidths,
  pinnedColumns,
  hiddenColumns,
  activeColFilters,
  activeFilterCount = 0,
  viewMode = "ledger",
  density = "detailed",
  selectedIds,
  focusedEntryId = "",
  loading = false,
  error = "",
  ctx = {},
} = {}) {
  if (!el) return;
  const safeEsc = typeof esc === "function" ? esc : fallbackEsc;
  const rows = Array.isArray(entries) ? entries : [];
  const normDensity = normaliseDensity(density);
  const isClean = normDensity === "clean";
  const effectiveHidden = hiddenColumns !== undefined ? hiddenColumns : ctx?.hiddenColumns;
  const effectivePinned = pinnedColumns !== undefined ? pinnedColumns : ctx?.pinnedColumns;
  const anyRelations = rows.some(
    (e) => (Array.isArray(e?.derived_relations) && e.derived_relations.length > 0) || Boolean(e?.clock_discrepancy),
  );
  const inputCols = expandPhoneAppCols(Array.isArray(cols) ? cols : []);
  const hasSeparatePhoneAndApp = inputCols.some((col) => col && (col.id === "phone" || col.id === "device"))
    && inputCols.some((col) => col && col.id === "app");
  const rawCols = isClean
    ? (hasSeparatePhoneAndApp
      ? CLEAN_COLUMNS.filter((cleanCol) => {
          if (cleanCol.id === "chk") return true;
          if (hasInSet(effectiveHidden, cleanCol.id)) return false;
          if (cleanCol.id === "run_step" || cleanCol.id === "inspect") return true;
          return inputCols.some((inCol) => inCol && (inCol.id === cleanCol.id || inCol.id === columnAliasId(cleanCol.id)));
        })
      : CLEAN_COLUMNS.filter((cleanCol) => cleanCol.id === "chk" || !hasInSet(effectiveHidden, cleanCol.id)))
    : ensureUtilityColumns(
        inputCols.filter((col) => col && !CLEAN_DISALLOWED_COL_IDS.has("phone_app" === col.id ? "phone_app" : "") && !(col.id === "relations" && !anyRelations)),
        effectiveHidden,
      );
  const effectiveColumnOrder = Array.isArray(columnOrder)
    ? columnOrder
    : (Array.isArray(ctx?.columnOrder) ? ctx.columnOrder : undefined);
  const effectiveColumnWidths = columnWidths !== undefined ? columnWidths : ctx?.columnWidths;
  const orderedCols = applyColumnOrder(rawCols, effectiveColumnOrder);
  const visibleCols = orderedCols.some((c) => c && c.id === "chk")
    ? orderedCols
    : [{ id: "chk", label: "" }, ...orderedCols];
  const dataCols = visibleCols.filter((c) => c.id !== "chk");

  if (loading && !rows.length) {
    el.innerHTML = '<div class="ov-empty-state" role="status">Loading activity journal…</div>';
    return;
  }
  if (error) {
    el.innerHTML = `<div class="ov-empty-state"><div class="ov-form-error" role="alert">${safeEsc(error)}</div><button type="button" class="ov-btn" data-ov-action="refresh">Retry</button></div>`;
    return;
  }
  if (!rows.length) {
    const filterCount = Math.max(0, Number(activeFilterCount) || 0);
    if (filterCount > 0) {
      el.innerHTML = '<div class="ov-empty-state"><strong>No entries match your current filters.</strong><span>Try widening or resetting your filters to see all entries.</span><button type="button" class="ov-btn ov-btn-primary" data-ov-action="reset-filters">Reset all filters</button></div>';
    } else {
      el.innerHTML = '<div class="ov-empty-state"><strong>No journal entries yet.</strong><span>Adjust filters, switch record scope, or add a manual observation.</span><button type="button" class="ov-btn" data-ov-action="clear-all-filters">Clear filters</button></div>';
    }
    return;
  }

  const baseCtx = { ...ctx, esc: safeEsc };
  const devColorFor = typeof baseCtx.devColorFor === "function" ? baseCtx.devColorFor : () => "#3b82f6";
  const safeAppIcon = typeof baseCtx.safeAppIcon === "function" ? baseCtx.safeAppIcon : () => "";
  const collapsedGroups = baseCtx.collapsedGroups;
  const runs = Array.isArray(baseCtx.runs) ? baseCtx.runs : [];
  const allChecked = rows.length > 0 && rows.every((e) => hasInSet(selectedIds, e.id));
  const totalColspan = dataCols.length + 1;

  if (viewMode === "apps") {
    const groups = new Map();
    for (const entry of rows) {
      const name = String(entry?.app_name || entry?.app_id || "Unassigned / System");
      if (!groups.has(name)) groups.set(name, []);
      groups.get(name).push(entry);
    }

    const sortedNames = Array.from(groups.keys()).sort((a, b) => a.localeCompare(b));
    const sectionsHtml = sortedNames.map((name) => {
      const items = groups.get(name);
      const ordered = [...items].sort((a, b) => String(a?.started_at || a?.recorded_at || "").localeCompare(String(b?.started_at || b?.recorded_at || "")));
      const sample = ordered[0];
      const pkgId = resolvePackageId(ordered);
      const { versions, pinMismatch } = collectVersions(ordered, baseCtx);
      const devices = collectDeviceAliases(ordered, baseCtx);
      const evCount = countEvidence(ordered);
      const sectionAllChecked = ordered.length > 0 && ordered.every((e) => hasInSet(selectedIds, e.id));
      const groupEntryIds = ordered.map((e) => e.id).filter((id) => id !== undefined && id !== null && id !== "");

      const verPills = versions.map(
        (ver) => `<span class="ov-pill is-mono">v${safeEsc(ver)}</span>`,
      ).join(" ");
      const pinPill = pinMismatch
        ? `<span class="ov-pill is-warn" title="${safeEsc(versions.length > 1 ? "Multiple app versions recorded" : "Recorded version differs from pinned version")}">Pin mismatch</span>`
        : "";
      const devChips = devices.map(
        (d) => `<span class="ov-pill ov-app-dev-chip"><span class="ov-dev-dot" style="background:${safeEsc(devColorFor(d.id))}" aria-hidden="true"></span> ${safeEsc(d.alias)}</span>`,
      ).join(" ");
      const countPills = `<span class="ov-pill">${ordered.length} ${ordered.length === 1 ? "activity" : "activities"}</span> <span class="ov-pill is-accent">${evCount} ${evCount === 1 ? "artefact" : "artefacts"}</span>`;
      const metaSegments = [
        [verPills, pinPill].filter(Boolean).join(" "),
        devChips,
        countPills,
      ].filter(Boolean);
      const metaHtml = metaSegments.join(' <span class="ov-sep" aria-hidden="true">·</span> ');

      const appCols = visibleCols.filter((c) => c && c.id !== "app");
      const appColOrder = Array.isArray(effectiveColumnOrder)
        ? effectiveColumnOrder.filter((id) => id !== "app")
        : undefined;
      const appHasResized = hasAnyExplicitWidth(effectiveColumnWidths, appCols);
      const { widthsById: appWidths, totalWidth: appTotalW } = clampColumnWidths(appCols, effectiveColumnWidths, normDensity);
      const appPinned = computePinnedOffsets(appCols, effectivePinned, appWidths);
      const appColgroupHtml = buildColgroupHtml(safeEsc, appCols, appWidths);
      const bodyRows = ordered.map((entry, idx) => renderEntryRow(
        entry,
        buildRowCtx(
          baseCtx,
          appCols,
          idx + 2,
          normDensity,
          hasInSet(selectedIds, entry.id),
          focusedEntryId === entry.id,
          entry,
          appColOrder,
          true,
          effectiveColumnWidths,
          appPinned,
        ),
      )).join("");

      const headHtml = buildTableHead(safeEsc, appCols, sectionAllChecked, {
        scoped: { key: name, name, entryIds: groupEntryIds },
        activeColFilters,
        density: normDensity,
        hideAppInCombined: true,
        columnWidths: effectiveColumnWidths,
        pinnedMeta: appPinned,
      });
      const iconHtml = safeAppIcon(sample?.app_id, name);
      const titlesHtml = `<div class="ov-app-section-titles"><span class="ov-app-section-name">${safeEsc(name)}</span>${pkgId ? ` <span class="ov-app-section-pkg">${safeEsc(pkgId)}</span>` : ""}</div>`;

      return `<details class="ov-app-section" open data-ov-app-section="${safeEsc(name)}"><summary class="ov-app-section-head"><div class="ov-app-section-id">${iconHtml ? `${iconHtml} ` : ""}${titlesHtml}</div> <div class="ov-app-section-meta">${metaHtml}</div></summary><div class="ov-app-section-body"><table class="ov-grid-table is-app-scoped is-density-${normDensity}${isClean ? " is-clean" : ""}${appHasResized ? " has-col-widths" : ""}" style="table-layout:fixed;border-collapse:separate;border-spacing:0;width:100%;min-width:${appTotalW}px;" role="grid" aria-label="${safeEsc(name)} activities" aria-colcount="${appCols.length + 1}" aria-rowcount="${ordered.length + 1}" aria-multiselectable="true">${appColgroupHtml}${headHtml}<tbody role="rowgroup">${bodyRows}</tbody></table></div></details>`;
    }).join("");

    el.innerHTML = `<div class="ov-app-doc">${sectionsHtml}</div>`;
    bindColResizerGuards(el);
    recalculateStickyOffsets(el);
    return;
  }

  let bodyHtml = "";
  let rowIdx = 2;
  const { widthsById: tableWidths, totalWidth: tableTotalW } = clampColumnWidths(visibleCols, effectiveColumnWidths, normDensity);
  const tablePinned = computePinnedOffsets(visibleCols, effectivePinned, tableWidths);

  if (viewMode === "runs") {
    const groups = new Map();
    for (const entry of rows) {
      const key = entry?.scenario_run_id || "__standalone__";
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(entry);
    }

    for (const [key, items] of groups.entries()) {
      const gKey = `run:${key}`;
      const collapsed = hasInSet(collapsedGroups, gKey);
      const runMeta = key !== "__standalone__" ? runs.find((r) => r.id === key) : null;
      const label = key === "__standalone__"
        ? "Manual & standalone observations"
        : (runMeta?.scenario_name || items[0]?.scenario_name || key);
      const failedN = items.filter((i) => i.run_outcome === "failed" || resolveOutcome(i, baseCtx) === "failed").length;
      const confN = items.filter((i) => resolveOutcome(i, baseCtx) === "confirmed").length;

      bodyHtml += `<tr class="ov-group-row is-run" role="row" aria-rowindex="${rowIdx++}"><td colspan="${totalColspan}"><div class="ov-group-head"><div class="ov-group-head-left"><button type="button" class="ov-group-toggle" data-ov-toggle-group="${safeEsc(gKey)}" aria-expanded="${collapsed ? "false" : "true"}"><span aria-hidden="true">${collapsed ? "▸" : "▾"}</span><span>${safeEsc(label)}</span></button><span class="ov-pill">${items.length} ${items.length === 1 ? "step" : "steps"}</span>${confN ? `<span class="ov-pill is-good">${confN} confirmed</span>` : ""}${failedN ? `<span class="ov-pill is-bad">${failedN} failed</span>` : ""}</div><div class="ov-group-head-right">${key !== "__standalone__" ? `<button type="button" class="ov-btn ov-btn-xs" data-ov-dup-run="${safeEsc(key)}">Duplicate to Build</button>` : ""}</div></div></td></tr>`;

      if (!collapsed) {
        for (const entry of items) {
          bodyHtml += renderEntryRow(
            entry,
            buildRowCtx(
              baseCtx,
              visibleCols,
              rowIdx++,
              normDensity,
              hasInSet(selectedIds, entry.id),
              focusedEntryId === entry.id,
              entry,
              effectiveColumnOrder,
              false,
              effectiveColumnWidths,
              tablePinned,
            ),
          );
        }
      }
    }
  } else {
    for (const entry of rows) {
      bodyHtml += renderEntryRow(
        entry,
        buildRowCtx(
          baseCtx,
          visibleCols,
          rowIdx++,
          normDensity,
          hasInSet(selectedIds, entry.id),
          focusedEntryId === entry.id,
          entry,
          effectiveColumnOrder,
          false,
          effectiveColumnWidths,
          tablePinned,
        ),
      );
    }
  }

  const hasResized = hasAnyExplicitWidth(effectiveColumnWidths, visibleCols);
  const colgroupHtml = buildColgroupHtml(safeEsc, visibleCols, tableWidths);
  const headHtml = buildTableHead(safeEsc, visibleCols, allChecked, {
    activeColFilters,
    density: normDensity,
    columnWidths: effectiveColumnWidths,
    pinnedMeta: tablePinned,
  });
  const totalRowCount = rowIdx - 1;
  el.innerHTML = `<table class="ov-grid-table is-density-${normDensity}${isClean ? " is-clean" : ""}${hasResized ? " has-col-widths" : ""}" style="table-layout:fixed;border-collapse:separate;border-spacing:0;width:100%;min-width:${tableTotalW}px;" role="grid" aria-label="Activity journal" aria-colcount="${visibleCols.length + 1}" aria-rowcount="${totalRowCount}" aria-multiselectable="true">${colgroupHtml}${headHtml}<tbody role="rowgroup">${bodyHtml}</tbody></table>`;
  bindColResizerGuards(el);
  recalculateStickyOffsets(el);
}
