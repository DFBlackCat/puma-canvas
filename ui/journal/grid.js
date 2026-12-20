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
  { id: "evidence", label: "Evidence" },
  { id: "review", label: "Status" },
  { id: "notes", label: "Notes" },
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
  state: "Execution",
  execution: "Execution",
  relations: "Linked",
  evidence: "Evidence",
  review: "Verdict",
  verdict: "Verdict",
  notes: "Notes",
};

const CLEAN_COLUMN_LABELS = {
  ts: "Date & time",
  timestamp: "Date & time",
  device: "Phone",
  phone: "Phone",
  app: "App",
  activity: "Activity",
  evidence: "Evidence",
  review: "Status",
  verdict: "Status",
  notes: "Notes",
};

export const MIN_COL_WIDTHS = {
  chk: 32,
  id: 92,
  ts: 102,
  timestamp: 102,
  phone: 144,
  device: 144,
  app: 116,
  activity: 220,
  state: 156,
  execution: 156,
  relations: 92,
  evidence: 128,
  review: 156,
  verdict: 156,
  notes: 140,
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
    phone: 164,
    device: 164,
    app: 132,
    activity: 300,
    evidence: 138,
    review: 164,
    verdict: 164,
    notes: 204,
  },
  compact: {
    chk: 32,
    id: 96,
    ts: 112,
    timestamp: 112,
    phone: 168,
    device: 168,
    app: 136,
    activity: 280,
    state: 168,
    execution: 168,
    relations: 96,
    evidence: 144,
    review: 160,
    verdict: 160,
    notes: 180,
  },
  detailed: {
    chk: 32,
    id: 96,
    ts: 112,
    timestamp: 112,
    phone: 168,
    device: 168,
    app: 136,
    activity: 320,
    state: 168,
    execution: 168,
    relations: 96,
    evidence: 144,
    review: 160,
    verdict: 160,
    notes: 220,
  },
  technical: {
    chk: 32,
    id: 112,
    ts: 132,
    timestamp: 132,
    phone: 176,
    device: 176,
    app: 144,
    activity: 360,
    state: 172,
    execution: 172,
    relations: 110,
    evidence: 152,
    review: 164,
    verdict: 164,
    notes: 240,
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
    if (Number.isFinite(n) && n >= 40) {
      return Math.max(getMinColWidth(colId), Math.min(1200, Math.round(n)));
    }
  }
  return null;
}

function hasAnyExplicitWidth(columnWidths, cols) {
  if (!columnWidths || !Array.isArray(cols)) return false;
  return cols.some((c) => c && c.id !== "chk" && lookupColumnWidth(columnWidths, c.id) !== null);
}

function buildColgroupHtml(esc, cols, columnWidths, density) {
  const norm = normaliseDensity(density);
  const defaults = DEFAULT_COL_WIDTHS_BY_DENSITY[norm] || DEFAULT_COL_WIDTHS_BY_DENSITY.detailed;
  const colTags = cols.map((c) => {
    if (!c || !c.id) return "";
    if (c.id === "chk") {
      const w = defaults.chk || 32;
      return `<col data-ov-col="chk" style="width:${w}px;min-width:${w}px;">`;
    }
    const minW = getMinColWidth(c.id);
    const explicit = lookupColumnWidth(columnWidths, c.id);
    const rawDef = Object.prototype.hasOwnProperty.call(defaults, c.id) ? defaults[c.id] : minW;
    const targetW = explicit !== null ? explicit : Math.max(minW, rawDef);
    return `<col data-ov-col="${esc(c.id)}" style="width:${targetW}px;min-width:${minW}px;">`;
  }).join("");
  return `<colgroup>${colTags}</colgroup>`;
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
  const byId = new Map();
  const rest = [];
  for (const col of colList) {
    if (col.id === "chk") {
      if (!chkCols.length) chkCols.push(col);
      continue;
    }
    if (!byId.has(col.id)) {
      byId.set(col.id, col);
      rest.push(col);
    }
  }

  if (!Array.isArray(columnOrder) || !columnOrder.length) {
    return [...chkCols, ...rest];
  }

  const ordered = [];
  const used = new Set();
  for (const rawId of columnOrder) {
    const id = String(rawId || "").trim();
    if (!id || id === "chk") continue;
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

  return [...chkCols, ...ordered];
}

function buildTableHead(esc, cols, allChecked, options = {}) {
  const scoped = options && options.scoped ? options.scoped : null;
  const activeColFilters = options ? options.activeColFilters : null;
  const density = normaliseDensity(options?.density);
  const hideAppInCombined = Boolean(options?.hideAppInCombined);
  const columnWidths = options ? options.columnWidths : null;
  let chkAttr;
  if (scoped) {
    const idsAttr = Array.isArray(scoped.entryIds) ? scoped.entryIds.join(",") : "";
    chkAttr = `data-ov-chk-all-scoped="${esc(scoped.key)}" data-ov-entry-ids="${esc(idsAttr)}" aria-label="Select all entries in ${esc(scoped.name)}"`;
  } else {
    chkAttr = 'id="ov-chk-all" aria-label="Select all visible rows"';
  }
  const dataCols = cols.filter((c) => c && c.id !== "chk");
  const headCells = dataCols.map((c) => {
    const colLabel = resolveColumnLabel(c, density, hideAppInCombined);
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
    const thCls = [
      `is-${esc(c.id)}`,
      (c.id === "phone" || c.id === "device") ? "is-phone" : "",
      "ov-th-draggable",
      "ov-th-resizable",
      explicitW !== null ? "is-col-resized" : "",
    ].filter(Boolean).join(" ");
    const thStyle = explicitW !== null
      ? ` style="width:${explicitW}px;min-width:${explicitW}px;max-width:none;"`
      : "";
    const resizerHtml = `<span class="ov-col-resizer" data-ov-col-resizer="${esc(c.id)}" role="separator" aria-orientation="vertical" aria-label="Resize ${esc(colLabel)} column" title="Drag to resize ${esc(colLabel)} column" draggable="false"></span>`;
    return `<th role="columnheader" class="${thCls}" draggable="true" data-ov-col-drag="${esc(c.id)}" data-ov-col="${esc(c.id)}" tabindex="0" title="${esc(colLabel)} — drag to reorder, or press Alt+Left / Alt+Right"${thStyle}><div class="ov-th-inner"><span class="ov-th-label">${esc(colLabel)}</span>${filterBtnHtml}</div>${resizerHtml}</th>`;
  }).join("");
  return `<thead><tr role="row"><th role="columnheader" class="is-chk" data-ov-col="chk"><input type="checkbox" ${chkAttr}${allChecked ? " checked" : ""}></th>${headCells}</tr></thead>`;
}

function buildRowCtx(baseCtx, cols, rowIndex, density, selected, focused, entry, columnOrder, hideAppInCombined = false, columnWidths = undefined) {
  return {
    ...baseCtx,
    esc: typeof baseCtx?.esc === "function" ? baseCtx.esc : fallbackEsc,
    cols,
    columnOrder,
    columnWidths,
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

  const colList = expandPhoneAppCols(Array.isArray(columns) ? columns : []);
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
          return inputCols.some((inCol) => inCol && (inCol.id === cleanCol.id || inCol.id === columnAliasId(cleanCol.id)));
        })
      : CLEAN_COLUMNS)
    : inputCols.filter((col) => col && !CLEAN_DISALLOWED_COL_IDS.has("phone_app" === col.id ? "phone_app" : "") && !(col.id === "relations" && !anyRelations));
  const effectiveColumnOrder = Array.isArray(columnOrder)
    ? columnOrder
    : (Array.isArray(ctx?.columnOrder) ? ctx.columnOrder : undefined);
  const effectiveColumnWidths = columnWidths !== undefined ? columnWidths : ctx?.columnWidths;
  const visibleCols = applyColumnOrder(rawCols, effectiveColumnOrder);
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
      const appColgroupHtml = buildColgroupHtml(safeEsc, appCols, effectiveColumnWidths, normDensity);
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
        ),
      )).join("");

      const headHtml = buildTableHead(safeEsc, appCols, sectionAllChecked, {
        scoped: { key: name, name, entryIds: groupEntryIds },
        activeColFilters,
        density: normDensity,
        hideAppInCombined: true,
        columnWidths: effectiveColumnWidths,
      });
      const iconHtml = safeAppIcon(sample?.app_id, name);
      const titlesHtml = `<div class="ov-app-section-titles"><span class="ov-app-section-name">${safeEsc(name)}</span>${pkgId ? ` <span class="ov-app-section-pkg">${safeEsc(pkgId)}</span>` : ""}</div>`;

      return `<details class="ov-app-section" open data-ov-app-section="${safeEsc(name)}"><summary class="ov-app-section-head"><div class="ov-app-section-id">${iconHtml ? `${iconHtml} ` : ""}${titlesHtml}</div> <div class="ov-app-section-meta">${metaHtml}</div></summary><div class="ov-app-section-body"><table class="ov-grid-table is-app-scoped${isClean ? " is-clean" : ""}${appHasResized ? " has-col-widths" : ""}" role="grid" aria-label="${safeEsc(name)} activities" aria-rowcount="${ordered.length + 1}" aria-multiselectable="true">${appColgroupHtml}${headHtml}<tbody role="rowgroup">${bodyRows}</tbody></table></div></details>`;
    }).join("");

    el.innerHTML = `<div class="ov-app-doc">${sectionsHtml}</div>`;
    bindColResizerGuards(el);
    return;
  }

  let bodyHtml = "";
  let rowIdx = 2;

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
        ),
      );
    }
  }

  const hasResized = hasAnyExplicitWidth(effectiveColumnWidths, visibleCols);
  const colgroupHtml = buildColgroupHtml(safeEsc, visibleCols, effectiveColumnWidths, normDensity);
  const headHtml = buildTableHead(safeEsc, visibleCols, allChecked, {
    activeColFilters,
    density: normDensity,
    columnWidths: effectiveColumnWidths,
  });
  const totalRowCount = rowIdx - 1;
  el.innerHTML = `<table class="ov-grid-table${isClean ? " is-clean" : ""}${hasResized ? " has-col-widths" : ""}" role="grid" aria-label="Activity journal" aria-rowcount="${totalRowCount}" aria-multiselectable="true">${colgroupHtml}${headHtml}<tbody role="rowgroup">${bodyHtml}</tbody></table>`;
  bindColResizerGuards(el);
}
