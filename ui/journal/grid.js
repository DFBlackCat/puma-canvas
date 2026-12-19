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

function buildTableHead(esc, cols, allChecked, options = {}) {
  const scoped = options && options.scoped ? options.scoped : null;
  let chkAttr;
  if (scoped) {
    const idsAttr = Array.isArray(scoped.entryIds) ? scoped.entryIds.join(",") : "";
    chkAttr = `data-ov-chk-all-scoped="${esc(scoped.key)}" data-ov-entry-ids="${esc(idsAttr)}" aria-label="Select all entries in ${esc(scoped.name)}"`;
  } else {
    chkAttr = 'id="ov-chk-all" aria-label="Select all visible rows"';
  }
  return `<thead><tr role="row"><th role="columnheader" class="is-chk"><input type="checkbox" ${chkAttr}${allChecked ? " checked" : ""}></th>${cols.map((c) => `<th role="columnheader" class="is-${esc(c.id)}">${esc(c.label)}</th>`).join("")}</tr></thead>`;
}

function buildRowCtx(baseCtx, cols, rowIndex, density, selected, focused, entry) {
  return {
    ...baseCtx,
    esc: typeof baseCtx?.esc === "function" ? baseCtx.esc : fallbackEsc,
    cols,
    rowIndex,
    density,
    selected,
    focused,
    entriesById: baseCtx?.entriesById,
    deviceLabelById: baseCtx?.deviceLabelById,
    entry,
  };
}

export function computeVisibleColumns(columns, hiddenSet, entries, _density) {
  const colList = Array.isArray(columns) ? columns : [];
  const rowList = Array.isArray(entries) ? entries : [];
  const anyRelations = rowList.some(
    (e) => (Array.isArray(e?.derived_relations) && e.derived_relations.length > 0) || Boolean(e?.clock_discrepancy),
  );

  return colList.filter((col) => {
    if (!col || hasInSet(hiddenSet, col.id)) return false;
    if (col.id === "relations" && !anyRelations) return false;
    return true;
  });
}

export function renderGrid({
  esc = fallbackEsc,
  el,
  entries = [],
  cols = [],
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
  const visibleCols = Array.isArray(cols) ? cols : [];

  if (loading && !rows.length) {
    el.innerHTML = '<div class="ov-empty-state" role="status">Loading ground-truth journal…</div>';
    return;
  }
  if (error) {
    el.innerHTML = `<div class="ov-empty-state"><div class="ov-form-error" role="alert">${safeEsc(error)}</div><button type="button" class="ov-btn" data-ov-action="refresh">Retry</button></div>`;
    return;
  }
  if (!rows.length) {
    el.innerHTML = '<div class="ov-empty-state"><strong>No journal entries match the current filters.</strong><span>Adjust filters, switch record scope, or add a manual observation.</span><button type="button" class="ov-btn" data-ov-action="clear-all-filters">Clear filters</button></div>';
    return;
  }

  const baseCtx = { ...ctx, esc: safeEsc };
  const devColorFor = typeof baseCtx.devColorFor === "function" ? baseCtx.devColorFor : () => "#3b82f6";
  const safeAppIcon = typeof baseCtx.safeAppIcon === "function" ? baseCtx.safeAppIcon : () => "";
  const collapsedGroups = baseCtx.collapsedGroups;
  const runs = Array.isArray(baseCtx.runs) ? baseCtx.runs : [];
  const allChecked = rows.length > 0 && rows.every((e) => hasInSet(selectedIds, e.id));
  const totalColspan = visibleCols.length + 1;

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

      const bodyRows = ordered.map((entry, idx) => renderEntryRow(
        entry,
        buildRowCtx(
          baseCtx,
          visibleCols,
          idx + 2,
          density,
          hasInSet(selectedIds, entry.id),
          focusedEntryId === entry.id,
          entry,
        ),
      )).join("");

      const headHtml = buildTableHead(safeEsc, visibleCols, sectionAllChecked, {
        scoped: { key: name, name, entryIds: groupEntryIds },
      });
      const iconHtml = safeAppIcon(sample?.app_id, name);
      const titlesHtml = `<div class="ov-app-section-titles"><span class="ov-app-section-name">${safeEsc(name)}</span>${pkgId ? ` <span class="ov-app-section-pkg">${safeEsc(pkgId)}</span>` : ""}</div>`;

      return `<details class="ov-app-section" open data-ov-app-section="${safeEsc(name)}"><summary class="ov-app-section-head"><div class="ov-app-section-id">${iconHtml ? `${iconHtml} ` : ""}${titlesHtml}</div> <div class="ov-app-section-meta">${metaHtml}</div></summary><div class="ov-app-section-body"><table class="ov-grid-table is-app-scoped" role="grid" aria-label="${safeEsc(name)} activities" aria-rowcount="${ordered.length + 1}" aria-multiselectable="true">${headHtml}<tbody role="rowgroup">${bodyRows}</tbody></table></div></details>`;
    }).join("");

    el.innerHTML = `<div class="ov-app-doc">${sectionsHtml}</div>`;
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
              density,
              hasInSet(selectedIds, entry.id),
              focusedEntryId === entry.id,
              entry,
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
          density,
          hasInSet(selectedIds, entry.id),
          focusedEntryId === entry.id,
          entry,
        ),
      );
    }
  }

  const headHtml = buildTableHead(safeEsc, visibleCols, allChecked);
  const totalRowCount = rowIdx - 1;
  el.innerHTML = `<table class="ov-grid-table" role="grid" aria-label="Ground-truth activity journal" aria-rowcount="${totalRowCount}" aria-multiselectable="true">${headHtml}<tbody role="rowgroup">${bodyHtml}</tbody></table>`;
}
