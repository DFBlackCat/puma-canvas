/**
 * PUMA Canvas × OpenVAL Journal — Row Renderer (`0.6.0-beta.2`)
 * Pure ESM, zero side effects on import.
 * Language: en-GB (artefact, colour, organise, behaviour).
 */

const DEFAULT_VERDICT_OPTIONS = [
  { key: "unreviewed", label: "Unreviewed" },
  { key: "confirmed", label: "Confirmed" },
  { key: "partial", label: "Partial" },
  { key: "failed", label: "Failed" },
  { key: "unable_to_confirm", label: "Unable" },
];

const DEFAULT_DIRECTIONS = {
  outbound: { arrow: "→", label: "Outbound", tone: "accent" },
  inbound: { arrow: "←", label: "Inbound", tone: "violet" },
  bidirectional: { arrow: "⇄", label: "Bidirectional", tone: "good" },
  local: { arrow: "●", label: "Local", tone: "slate" },
  system: { arrow: "⚙", label: "System", tone: "slate" },
};

const RELATION_LABELS = {
  precedes: "precedes",
  caused_by: "caused by",
  reply_to: "reply to",
  reacts_to: "reacts to",
  edits: "edits",
  deletes: "deletes",
  unsends: "unsends",
  forwards: "forwards",
  corroborates: "corroborates",
  deviates_from: "deviates from",
  part_of: "part of",
};

const PENCIL_ICON_SVG = '<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11.5 2.5a1.5 1.5 0 0 1 2.12 2.12L5.5 12.74 2 13.5l.76-3.5 8.74-7.5Z"/></svg>';

const EVIDENCE_GROUPS = [
  {
    key: "image",
    singular: "screenshot",
    plural: "screenshots",
    svg: '<svg class="ov-ev-svg" width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="3" width="12" height="10" rx="1.75"/><circle cx="6" cy="6.75" r="1.25"/><path d="M2.5 11.5l3.2-3 2.4 2.2 2-1.8 3.4 2.8"/></svg>',
  },
  {
    key: "log",
    singular: "log file",
    plural: "log files",
    svg: '<svg class="ov-ev-svg" width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="2" width="10" height="12" rx="1.5"/><path d="M5.5 5.5h5M5.5 8h5M5.5 10.5h3"/></svg>',
  },
  {
    key: "code",
    singular: "XML/JSON dump",
    plural: "XML/JSON dumps",
    svg: '<svg class="ov-ev-svg" width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5.75 4.5L2.5 8l3.25 3.5"/><path d="M10.25 4.5L13.5 8l-3.25 3.5"/><path d="M9 3.5L7 12.5"/></svg>',
  },
  {
    key: "file",
    singular: "artefact",
    plural: "artefacts",
    svg: '<svg class="ov-ev-svg" width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9.5 2H4.5A1.5 1.5 0 003 3.5v9A1.5 1.5 0 004.5 14h7a1.5 1.5 0 001.5-1.5V5.5L9.5 2z"/><path d="M9.5 2v3.5H13"/></svg>',
  },
];

const IGNORED_PARAM_KEYS = new Set([
  "observation_subtype",
  "internal_id",
  "raw",
  "raw_payload",
  "screenshot",
  "image_data",
  "base64",
  "error",
  "error_message",
  "err",
  "failure_reason",
  "stderr",
  "exception",
]);

function fallbackEsc(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function fileBasename(rawPath) {
  const parts = String(rawPath || "").split(/[\\/]/);
  return parts[parts.length - 1] || String(rawPath || "");
}

function fileExt(rawPath) {
  const s = String(rawPath || "").trim().toLowerCase();
  const idx = s.lastIndexOf(".");
  return idx >= 0 ? s.slice(idx) : "";
}

function classifyEvidenceKind(ref) {
  const kind = String(ref?.kind || ref?.type || "").toLowerCase();
  const ext = fileExt(ref?.path || ref?.filename || "");

  if (
    kind === "screenshot" ||
    kind === "image" ||
    kind === "photo" ||
    kind === "screen" ||
    ext === ".png" ||
    ext === ".jpg" ||
    ext === ".jpeg" ||
    ext === ".webp" ||
    ext === ".gif"
  ) {
    return "image";
  }

  if (
    kind === "xml" ||
    kind === "hierarchy" ||
    kind === "json" ||
    kind === "jsonl" ||
    kind === "ui_dump" ||
    kind === "uiautomator" ||
    ext === ".xml" ||
    ext === ".json" ||
    ext === ".jsonl"
  ) {
    return "code";
  }

  if (
    kind === "gtl" ||
    kind === "log" ||
    kind === "text" ||
    kind === "txt" ||
    kind === "logcat" ||
    ext === ".log" ||
    ext === ".txt" ||
    ext === ".gtl" ||
    ext === ".csv"
  ) {
    return "log";
  }

  return "file";
}

function lookupMapOrObj(store, key) {
  if (!store || !key) return undefined;
  if (typeof store.get === "function") return store.get(key);
  return Object.prototype.hasOwnProperty.call(store, key) ? store[key] : undefined;
}

function fallbackDisplayId(entry) {
  const n = Number(entry?.seq);
  if (Number.isFinite(n) && n > 0) return `JRN-${String(Math.trunc(n)).padStart(4, "0")}`;
  const raw = String(entry?.id || "").replace(/^je-/, "");
  return `JRN-${raw.slice(0, 6).toUpperCase() || "0000"}`;
}

function resolveEff(effObj, key, entry, fallbackFn) {
  if (effObj && Object.prototype.hasOwnProperty.call(effObj, key)) {
    const val = effObj[key];
    if (typeof val === "function") return val(entry);
    if (val !== undefined) return val;
  }
  return fallbackFn(entry);
}

function formatParamKey(key) {
  const clean = String(key || "").trim();
  if (!clean) return "";
  if (clean.toLowerCase() === "url") return "URL";
  if (clean.toLowerCase() === "uri") return "URI";
  if (clean.toLowerCase() === "sms") return "SMS";
  const words = clean.replace(/[_-]+/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function truncateText(str, maxLen = 56) {
  const s = String(str ?? "").replace(/\s+/g, " ").trim();
  if (s.length <= maxLen) return s;
  return `${s.slice(0, maxLen - 1)}…`;
}

function summarizeParams(params) {
  if (!params || typeof params !== "object" || Array.isArray(params)) return [];
  const parts = [];
  for (const [rawKey, rawVal] of Object.entries(params)) {
    if (IGNORED_PARAM_KEYS.has(String(rawKey).toLowerCase())) continue;
    if (rawVal === null || rawVal === undefined || rawVal === "") continue;
    if (typeof rawVal === "object") continue;
    const valStr = truncateText(String(rawVal), 48);
    if (!valStr) continue;
    parts.push(`${formatParamKey(rawKey)}: ${valStr}`);
    if (parts.length >= 3) break;
  }
  return parts;
}

function plainLabel(value) {
  let s = String(value ?? "");
  if (!s) return s;
  s = s.replace(/\bUnbound\b/g, "No session");
  s = s.replace(/\bunbound\b/g, "no session");
  s = s.replace(/\bRetracted\b/g, "Removed");
  s = s.replace(/\bretracted\b/g, "removed");
  s = s.replace(/\bDevice epoch\b/gi, "Phone baseline");
  s = s.replace(/\bSystem [Aa]udit\b/g, "System event");
  s = s.replace(/\bsystem audit\b/gi, "system event");
  s = s.replace(/\bAudit\b/g, "System event");
  return s;
}

function columnAliasId(id) {
  if (id === "ts") return "timestamp";
  if (id === "timestamp") return "ts";
  return "";
}

function orderRowCols(cols, columnOrder) {
  const colList = Array.isArray(cols) ? cols.filter((c) => c && c.id && c.id !== "chk") : [];
  if (!colList.length) return [];

  const byId = new Map();
  const rest = [];
  for (const col of colList) {
    if (!byId.has(col.id)) {
      byId.set(col.id, col);
      rest.push(col);
    }
  }

  if (!Array.isArray(columnOrder) || !columnOrder.length) return rest;

  const ordered = [];
  const used = new Set();
  for (const rawId of columnOrder) {
    const id = String(rawId || "").trim();
    if (!id || id === "chk") continue;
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
    if (!used.has(col.id)) ordered.push(col);
  }
  return ordered;
}

function resolveVerdictOptions(customOptions) {
  const customLabels = new Map();
  if (Array.isArray(customOptions)) {
    for (const opt of customOptions) {
      const k = normalizeVerdictKey(opt?.key ?? opt?.value);
      if (k && opt?.label !== undefined && opt?.label !== null && String(opt.label).trim() !== "") {
        customLabels.set(k, String(opt.label));
      }
    }
  }
  return DEFAULT_VERDICT_OPTIONS.map((def) => ({
    key: def.key,
    label: customLabels.get(def.key) || def.label,
  }));
}

function fallbackOriginChip(entry) {
  const orig = String(
    entry?.effective_origin_class ||
    entry?.origin_class ||
    (entry?.entry_kind === "manual_activity"
      ? "manual_observation"
      : entry?.entry_kind === "lifecycle_event"
        ? "system_audit"
        : "automated_synthesis"),
  );
  if (orig === "environmental") return { label: "Env", tone: "warn", title: "Environmental observation" };
  if (orig === "manual_observation") return { label: "Manual", tone: "violet", title: "Manual practitioner observation" };
  if (orig === "system_audit") return { label: "System event", tone: "slate", title: "System event / lifecycle record" };
  if (orig === "imported_artifact") return { label: "Import", tone: "accent", title: "Imported artefact record" };
  return { label: "Auto", tone: "accent", title: "Automated execution synthesis" };
}

function fallbackStatePill(entry, retracted, outcome) {
  if (retracted) return { label: "Removed", tone: "bad" };
  const ro = String(entry?.run_outcome || "").toLowerCase();
  const po = String(outcome || "unreviewed").toLowerCase();
  if (ro === "failed") return { label: "Failed", tone: "bad" };
  if (ro === "partial") return { label: "Inconclusive", tone: "warn" };
  if (ro === "uncertain") return { label: "Inconclusive", tone: "warn" };
  if (ro === "skipped") return { label: "Skipped", tone: "slate" };
  if (ro === "cancelled") return { label: "Cancelled", tone: "slate" };
  if (ro === "running") return { label: "Running", tone: "accent" };
  if (entry?.entry_kind === "manual_activity" && (!ro || ro === "manual")) {
    return { label: "Manual", tone: "violet" };
  }
  if (ro === "returned" || ro === "passed" || ro === "ok" || ro === "success") {
    return { label: "Passed", tone: "good" };
  }
  if (po === "failed") return { label: "Failed", tone: "bad" };
  if (po === "confirmed") return { label: "Passed", tone: "good" };
  return { label: ro ? ro.charAt(0).toUpperCase() + ro.slice(1) : "Recorded", tone: "slate" };
}

function normaliseDensity(density) {
  const s = String(density || "detailed").toLowerCase();
  if (s === "compact" || s === "technical") return s;
  return "detailed";
}

function normalizeVerdictKey(value) {
  const s = String(value || "unreviewed").toLowerCase();
  if (s === "unable") return "unable_to_confirm";
  return s || "unreviewed";
}

export function renderEvidenceIcons(entry, { esc = fallbackEsc } = {}) {
  const refs = Array.isArray(entry?.evidence_refs) ? entry.evidence_refs : [];
  if (!refs.length) return '<span class="ov-muted-cell">—</span>';

  const buckets = new Map();
  for (let idx = 0; idx < refs.length; idx += 1) {
    const ref = refs[idx];
    const groupKey = classifyEvidenceKind(ref);
    if (!buckets.has(groupKey)) {
      buckets.set(groupKey, { firstIdx: idx, count: 0, titles: [] });
    }
    const bucket = buckets.get(groupKey);
    bucket.count += 1;
    const rawName = ref?.path || ref?.filename || ref?.run_id || ref?.kind || groupKey;
    const label = fileBasename(rawName);
    if (label) bucket.titles.push(label);
  }

  const chips = [];
  for (const meta of EVIDENCE_GROUPS) {
    const bucket = buckets.get(meta.key);
    if (!bucket) continue;
    const noun = bucket.count === 1 ? meta.singular : meta.plural;
    const ariaLabel = `Inspect ${bucket.count} ${noun}`;
    const titleText = bucket.titles.length
      ? `${bucket.count} ${noun}: ${bucket.titles.join(", ")}`
      : ariaLabel;
    chips.push(
      `<button type="button" class="ov-ev-icon-chip is-${meta.key}" data-j-ev-chip data-j-entry-id="${esc(entry.id)}" data-j-ev-index="${bucket.firstIdx}" aria-label="${esc(ariaLabel)}" title="${esc(titleText)}">${meta.svg}<span class="ov-ev-count">${bucket.count}</span></button>`,
    );
  }

  return chips.length
    ? `<span class="ov-ev-icon-group">${chips.join("")}</span>`
    : '<span class="ov-muted-cell">—</span>';
}

export function renderRelationLinks(entry, { esc = fallbackEsc, entriesById, deviceLabelById } = {}) {
  const parts = [];
  if (entry?.clock_discrepancy) {
    parts.push('<span class="ov-pill is-warn" title="Raw UTC timestamp disagrees with causal link order">Clock skew</span>');
  }

  const derived = Array.isArray(entry?.derived_relations) ? entry.derived_relations : [];
  const maxShown = 3;
  for (const rel of derived.slice(0, maxShown)) {
    const peerId = String(rel?.peer_entry_id || "").trim();
    if (!peerId) continue;

    const peerEntry = lookupMapOrObj(entriesById, peerId);
    const peerDisp = rel?.peer_display_id
      || (peerEntry ? fallbackDisplayId(peerEntry) : fallbackDisplayId({ id: peerId }));
    const arrow = rel?.direction === "incoming" ? "←" : "→";
    const rawRelType = String(rel?.relation_type || "").toLowerCase();
    const friendlyRel = RELATION_LABELS[rawRelType] || rawRelType.replace(/_/g, " ");

    const peerDevId = String(rel?.peer_device_id || peerEntry?.device_id || "").trim();
    const isCrossDevice = Boolean(peerDevId && entry?.device_id && peerDevId !== entry.device_id);
    const peerDevAlias = isCrossDevice
      ? String(
        rel?.peer_device_label
        || lookupMapOrObj(deviceLabelById, peerDevId)
        || peerEntry?.device_display_label
        || peerEntry?.device_label
        || peerDevId,
      ).trim()
      : "";

    let labelText;
    if (rel?.direction === "incoming") {
      labelText = friendlyRel
        ? `${arrow} ${friendlyRel} ${peerDisp}`
        : `${arrow} ${peerDisp}`;
    } else {
      labelText = !friendlyRel || friendlyRel === "precedes"
        ? `${arrow} ${peerDisp}`
        : `${arrow} ${friendlyRel} ${peerDisp}`;
    }
    if (peerDevAlias) {
      labelText += ` · ${peerDevAlias}`;
    }

    const detailParts = [
      friendlyRel ? `Linked: ${friendlyRel}` : "",
      `Target: ${peerDisp}`,
      peerDevAlias ? `Phone: ${peerDevAlias}` : "",
      rel?.note ? String(rel.note) : "",
    ].filter(Boolean);
    const titleText = detailParts.join(" · ");
    const ariaText = `Jump to linked entry ${peerDisp}${friendlyRel ? ` (${friendlyRel})` : ""}${peerDevAlias ? ` on ${peerDevAlias}` : ""}`;

    parts.push(
      `<button type="button" class="ov-rel-link" data-ov-jump-entry="${esc(peerId)}" aria-label="${esc(ariaText)}" title="${esc(titleText)}">${esc(labelText)}</button>`,
    );
  }

  if (derived.length > maxShown) {
    parts.push(`<span class="ov-pill" title="${esc(`${derived.length - maxShown} more linked entries`)}">+${derived.length - maxShown}</span>`);
  }

  return parts.length
    ? `<span class="ov-rel-group">${parts.join("")}</span>`
    : '<span class="ov-muted-cell">—</span>';
}

function buildActivityCellHtml(entry, {
  esc,
  density,
  origin,
  dispId,
  revN,
  activityTitle,
  sessId,
  sessName,
  params,
  errMsg,
  retracted,
  retractionReason,
}) {
  const sessionPill = sessId
    ? `<button type="button" class="ov-pill is-clickable is-accent" data-ov-filter-session="${esc(sessId)}" title="Filter to session">${esc(plainLabel(sessName || sessId))}</button>`
    : "";
  const runPill = entry?.scenario_run_id
    ? `<button type="button" class="ov-pill is-clickable" data-ov-filter-run="${esc(entry.scenario_run_id)}" title="Filter to run">${esc(plainLabel(entry.scenario_name || String(entry.scenario_run_id).slice(0, 12)))}</button>`
    : "";
  const line1 = `<div class="ov-activity-line"><span class="ov-activity-title">${esc(plainLabel(activityTitle))}</span><span class="ov-pill is-${esc(origin.tone)}" title="${esc(plainLabel(origin.title))}">${esc(plainLabel(origin.label))}</span>${sessionPill}${runPill}</div>`;

  if (density === "compact") {
    return line1;
  }

  if (density === "technical") {
    const chips = [
      `<span class="ov-tech-chip">${esc(dispId)}</span>`,
      `<span class="ov-tech-chip is-violet" title="Version ${esc(revN)} of this entry — original preserved">v${esc(revN)}</span>`,
    ];
    if (entry?.exit_code !== null && entry?.exit_code !== undefined && entry?.exit_code !== "") {
      const exitNum = Number(entry.exit_code);
      const exitTone = Number.isFinite(exitNum) && exitNum !== 0 ? " is-bad" : "";
      chips.push(`<span class="ov-tech-chip${exitTone}">exit ${esc(entry.exit_code)}</span>`);
    }
    if (entry?.action_id) {
      chips.push(`<span class="ov-tech-chip" title="Action ID">${esc(entry.action_id)}</span>`);
    }
    const ledgerHash = String(entry?.ledger_hash || entry?.entry_hash || "").trim();
    if (ledgerHash) {
      chips.push(`<span class="ov-tech-chip" title="SHA-256: ${esc(ledgerHash)}">${esc(ledgerHash.slice(0, 8))}</span>`);
    }
    const errInline = errMsg
      ? `<span class="ov-activity-err" title="${esc(errMsg)}">error: ${esc(truncateText(errMsg, 72))}</span>`
      : "";
    return `${line1}<div class="ov-activity-tech">${chips.join("")}${errInline}</div>`;
  }

  // Default: detailed 2-line narrative context
  const subParts = summarizeParams(params).map(
    (item) => `<span class="ov-activity-param">${esc(item)}</span>`,
  );
  if (errMsg) {
    subParts.push(`<span class="ov-activity-err" title="${esc(errMsg)}">error: ${esc(truncateText(errMsg, 84))}</span>`);
  } else if (retracted && retractionReason) {
    subParts.push(`<span class="ov-activity-err" title="${esc(retractionReason)}">removed: ${esc(truncateText(retractionReason, 72))}</span>`);
  }

  if (!subParts.length) return line1;
  return `${line1}<div class="ov-activity-sub">${subParts.join('<span class="ov-sep" aria-hidden="true">·</span>')}</div>`;
}

export function renderEntryRow(entry, ctx = {}) {
  const esc = typeof ctx.esc === "function" ? ctx.esc : fallbackEsc;
  const cols = orderRowCols(ctx.cols, ctx.columnOrder);
  const rowIndex = Number.isFinite(ctx.rowIndex) ? ctx.rowIndex : 2;
  const density = normaliseDensity(ctx.density);
  const selected = Boolean(ctx.selected);
  const focused = Boolean(ctx.focused);
  const tz = ctx.tz;
  const devColorFor = typeof ctx.devColorFor === "function" ? ctx.devColorFor : () => "#3b82f6";
  const safeAppIcon = typeof ctx.safeAppIcon === "function" ? ctx.safeAppIcon : () => "";
  const directions = ctx.directions && typeof ctx.directions === "object" ? ctx.directions : DEFAULT_DIRECTIONS;
  const verdictOptions = resolveVerdictOptions(ctx.verdictOptions);
  const formatTs = typeof ctx.formatTs === "function"
    ? ctx.formatTs
    : (raw) => String(raw || "");
  const formatDur = typeof ctx.formatDur === "function"
    ? ctx.formatDur
    : (ms) => `${ms}ms`;
  const eff = ctx.eff && typeof ctx.eff === "object" ? ctx.eff : {};

  const dispId = String(resolveEff(eff, "displayId", entry, fallbackDisplayId));
  const revN = Math.max(1, Number(resolveEff(eff, "latestRev", entry, (e) => e?.latest_revision_n || e?.revision_n || 1)));
  const retracted = Boolean(resolveEff(eff, "retracted", entry, (e) => e?.effective_retracted ?? e?.retracted));
  const retractionReason = String(entry?.effective_retraction_reason || entry?.retraction_reason || "");
  const sessId = String(resolveEff(eff, "sessionId", entry, (e) => e?.effective_session_id ?? e?.session_id ?? ""));
  const sessName = String(resolveEff(eff, "sessionName", entry, (e) => e?.effective_session_name || e?.session_name || ""));
  const activityTitle = String(resolveEff(
    eff,
    "activity",
    entry,
    (e) => e?.effective_action_label || e?.effective_intended_activity || e?.action_label || e?.intended_activity || e?.action_id || "Activity",
  ));
  const po = normalizeVerdictKey(resolveEff(
    eff,
    "outcome",
    entry,
    (e) => e?.effective_practitioner_outcome || e?.practitioner_outcome || "unreviewed",
  ));
  const note = String(resolveEff(eff, "note", entry, (e) => e?.effective_note ?? e?.practitioner_note ?? ""));
  const params = resolveEff(eff, "params", entry, (e) => e?.effective_parameters ?? e?.parameters ?? {});
  const errMsg = String(resolveEff(
    eff,
    "error",
    entry,
    (e) => e?.error || e?.error_message || e?.failure_reason || e?.stderr || "",
  )).trim();

  const hasSkew = Boolean(entry?.clock_discrepancy);
  const tsStr = formatTs(entry?.started_at || entry?.recorded_at, tz);
  const durStr = Number(entry?.duration_ms) > 0 ? formatDur(entry.duration_ms) : "";
  const dirKey = String(entry?.data_direction || "local").toLowerCase();
  const dir = directions[dirKey] || directions.local || DEFAULT_DIRECTIONS.local;

  const devId = String(entry?.device_id || "");
  const devLabel = String(entry?.device_display_label || entry?.device_label || devId);
  const appLabel = String(entry?.app_name || entry?.app_id || "");
  const appSvg = safeAppIcon(entry?.app_id, entry?.app_name);

  const origin = typeof ctx.originChipInfo === "function"
    ? ctx.originChipInfo(entry)
    : fallbackOriginChip(entry);
  const st = typeof ctx.statePillInfo === "function"
    ? ctx.statePillInfo(entry)
    : fallbackStatePill(entry, retracted, po);

  const cells = cols.map((col) => {
    switch (col.id) {
      case "id":
        return `<td role="gridcell" class="is-${esc(col.id)} is-mono"><span class="ov-id-pill">${esc(dispId)}</span>${revN > 1 ? ` <span class="ov-pill is-violet" title="Version ${esc(revN)} of this entry — original preserved">v${esc(revN)}</span>` : ""}</td>`;

      case "ts":
      case "timestamp":
        return `<td role="gridcell" class="is-${esc(col.id)} is-ts"><div class="ov-ts-stack"><span>${esc(tsStr)}</span><span class="ov-ts-sub">${durStr ? `${esc(durStr)} · ` : ""}${esc(dir.arrow)} ${esc(dir.label)}</span></div></td>`;

      case "device":
        if (!devLabel) return `<td role="gridcell" class="is-${esc(col.id)}"><span class="ov-muted-cell">—</span></td>`;
        return `<td role="gridcell" class="is-${esc(col.id)}" title="${esc(devLabel)}"><span class="ov-device-cell"><span class="ov-dev-dot" style="background:${esc(devColorFor(devId))}" aria-hidden="true"></span><span class="ov-device-alias">${esc(devLabel)}</span><button type="button" class="ov-alias-edit-btn" data-ov-edit-alias="${esc(devId)}" aria-label="Rename phone ${esc(devLabel)}" title="Rename phone alias">${PENCIL_ICON_SVG}</button></span></td>`;

      case "app":
        return `<td role="gridcell" class="is-${esc(col.id)}"><span class="ov-app-cell" title="${esc(appLabel)}">${appSvg}${appLabel ? `<span class="ov-app-label">${esc(appLabel)}</span>` : '<span class="ov-muted-cell">—</span>'}</span></td>`;

      case "activity":
        return `<td role="gridcell" class="is-${esc(col.id)}">${buildActivityCellHtml(entry, {
          esc,
          density,
          origin,
          dispId,
          revN,
          activityTitle,
          sessId,
          sessName,
          params,
          errMsg,
          retracted,
          retractionReason,
        })}</td>`;

      case "state":
      case "execution": {
        const stateCls = col.id === "state" ? "is-state" : `is-${esc(col.id)} is-state`;
        return `<td role="gridcell" class="${stateCls}"><span class="ov-pill is-${esc(st.tone)}">${esc(plainLabel(st.label))}</span></td>`;
      }

      case "relations":
        return `<td role="gridcell" class="is-${esc(col.id)}">${renderRelationLinks(entry, {
          esc,
          entriesById: ctx.entriesById,
          deviceLabelById: ctx.deviceLabelById,
        })}</td>`;

      case "evidence":
        return `<td role="gridcell" class="is-${esc(col.id)}">${renderEvidenceIcons(entry, { esc })}</td>`;

      case "review":
      case "verdict": {
        const reviewCls = col.id === "review" ? "is-review" : `is-${esc(col.id)} is-review`;
        const optsHtml = verdictOptions.map((opt) => {
          const optKey = normalizeVerdictKey(opt.key ?? opt.value);
          const optLabel = opt.label ?? optKey;
          const isSelected = po === optKey;
          return `<option value="${esc(optKey)}"${isSelected ? " selected" : ""}>${esc(optLabel)}</option>`;
        }).join("");
        return `<td role="gridcell" class="${reviewCls}"><span class="ov-verdict-wrap" data-verdict="${esc(po)}"><span class="ov-verdict-dot" aria-hidden="true"></span><select class="ov-verdict-select" data-ov-verdict-select="1" data-ov-entry="${esc(entry.id)}" data-verdict="${esc(po)}" aria-label="Review verdict for ${esc(dispId)}"${retracted ? " disabled" : ""}>${optsHtml}</select></span></td>`;
      }

      case "notes":
        return `<td role="gridcell" class="is-${esc(col.id)}" title="${esc(note)}">${note ? esc(note) : '<span class="ov-muted-cell">—</span>'}</td>`;

      default:
        return `<td role="gridcell" class="is-${esc(col.id)}"><span class="ov-muted-cell">—</span></td>`;
    }
  }).join("");

  const rowClasses = [
    "ov-grid-row",
    `is-density-${density}`,
    selected ? "is-selected" : "",
    focused ? "is-focused" : "",
    retracted ? "is-retracted" : "",
    hasSkew ? "is-has-skew" : "",
  ].filter(Boolean).join(" ");

  return `<tr class="${rowClasses}" role="row" aria-rowindex="${rowIndex}" aria-selected="${selected ? "true" : "false"}" tabindex="${focused ? "0" : "-1"}" data-ov-row="${esc(entry.id)}"><td role="gridcell" class="is-chk"><input type="checkbox" data-ov-chk="${esc(entry.id)}" aria-label="Select ${esc(dispId)}"${selected ? " checked" : ""}></td>${cells}</tr>`;
}
