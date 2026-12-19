/**
 * Forensic Inspector renderer for PUMA Canvas x OpenVAL Journal.
 * Pure ESM, zero side effects on import, British English copy.
 */

const VALID_TABS = new Set(["record", "evidence", "values", "lineage"]);

const DEFAULT_OUTCOME_BUTTONS = [
  { key: "confirmed", label: "Confirmed", short: "Conf", tone: "good" },
  { key: "partial", label: "Partial", short: "Part", tone: "warn" },
  { key: "failed", label: "Failed", short: "Fail", tone: "bad" },
  { key: "unable_to_confirm", label: "Unable", short: "Unab", tone: "muted" },
];

const DIRECTIONS = {
  outbound: { arrow: "→", label: "Outbound", tone: "accent" },
  inbound: { arrow: "←", label: "Inbound", tone: "violet" },
  bidirectional: { arrow: "⇄", label: "Bidirectional", tone: "good" },
  local: { arrow: "●", label: "Local", tone: "slate" },
  system: { arrow: "⚙", label: "System", tone: "slate" },
};

const VERDICT_META = {
  confirmed: { label: "Confirmed", tone: "good" },
  partial: { label: "Partial", tone: "warn" },
  failed: { label: "Failed", tone: "bad" },
  unable_to_confirm: { label: "Unable", tone: "slate" },
  unreviewed: { label: "Unreviewed", tone: "accent" },
};

const TRUTH_DOMAIN_LABELS = {
  execution_reported: "Recorded by Canvas",
  observed: "Manual note",
  reviewed: "Reviewed",
  manual_observation: "Manual note",
  automated_synthesis: "Automated action",
  system_audit: "System log",
  imported_artifact: "Imported artefact",
  environmental: "Environmental",
};

const ENTRY_KIND_LABELS = {
  ...TRUTH_DOMAIN_LABELS,
  manual_activity: "Manual activity",
  lifecycle_event: "Lifecycle event",
  automated_action: "Automated action",
  entry: "Entry",
};

const RELATION_TYPE_LABELS = {
  caused_by: "Caused by",
  causes: "Causes",
  precedes: "Precedes",
  follows: "Follows",
  reply_to: "Reply to",
  supersedes: "Replaces",
  superseded_by: "Replaced by",
  amends: "Edits",
  amended_by: "Edited by",
  cites: "Cites",
  cited_by: "Cited by",
  references: "References",
  referenced_by: "Referenced by",
  linked: "Linked",
  related_to: "Related to",
  derived_from: "Derived from",
  duplicate_of: "Duplicate of",
  correlates_with: "Correlates with",
  verified_by: "Verified by",
  verifies: "Verifies",
};

function humaniseEnum(raw, labelMap, fallback) {
  const key = String(raw || "").trim().toLowerCase();
  if (!key) return fallback;
  if (Object.prototype.hasOwnProperty.call(labelMap, key)) return labelMap[key];
  const spaced = key.replace(/_/g, " ");
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

function formatTruthDomain(raw) {
  return humaniseEnum(raw, TRUTH_DOMAIN_LABELS, "Recorded by Canvas");
}

function formatEntryKind(raw) {
  return humaniseEnum(raw, ENTRY_KIND_LABELS, "Entry");
}

function formatRelationType(raw) {
  return humaniseEnum(raw, RELATION_TYPE_LABELS, "Linked");
}

const DEFAULT_SNIPPET_EXTS = new Set([".log", ".txt", ".xml", ".json", ".jsonl", ".csv"]);

const IMAGE_EXT_RE = /\.(png|jpe?g|webp|gif)$/i;
const URL_SCHEME_RE = /^[a-z][a-z0-9+.-]*:/i;
const WINDOWS_DRIVE_RE = /^[a-z]:[\\/]/i;
const SAFE_COLOR_RE = /^(?:#[0-9a-fA-F]{3,8}|rgb\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}\s*\)|rgba\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*(?:0|1|0?\.\d+)\s*\)|var\(--ov-[a-z0-9-]+\))$/;

const PENCIL_ICON_SVG = `<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11.5 2.5a1.5 1.5 0 0 1 2.12 2.12L5.5 12.74 2 13.5l.76-3.5 8.74-7.5Z"/></svg>`;

function fallbackEsc(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function defaultFileBasename(rawPath) {
  const parts = String(rawPath || "").split(/[\\/]/);
  return parts[parts.length - 1] || String(rawPath || "");
}

function defaultFileExt(rawPath) {
  const s = String(rawPath || "").trim().toLowerCase();
  const idx = s.lastIndexOf(".");
  return idx >= 0 ? s.slice(idx) : "";
}

function isRejectedScheme(rawPath) {
  const s = String(rawPath || "").trim();
  if (!s) return true;
  if (s.startsWith("//")) return true;
  if (URL_SCHEME_RE.test(s) && !WINDOWS_DRIVE_RE.test(s)) return true;
  return false;
}

function resolveSafeThumbUrl(rPath, safeCaptureUrl) {
  if (!rPath || isRejectedScheme(rPath)) return "";
  if (typeof safeCaptureUrl === "function") {
    try {
      const candidate = safeCaptureUrl(rPath);
      if (typeof candidate === "string" && candidate.trim()) {
        const trimmed = candidate.trim();
        if (trimmed.startsWith("/") && !trimmed.startsWith("//")) {
          return trimmed;
        }
        if (!isRejectedScheme(trimmed)) {
          return trimmed;
        }
      }
    } catch {
      // Fall back to the local journal evidence endpoint below.
    }
  }
  return `/api/journal/evidence-file?path=${encodeURIComponent(rPath)}`;
}

function safeDevColor(rawColor) {
  const s = String(rawColor || "").trim();
  return SAFE_COLOR_RE.test(s) ? s : "var(--ov-accent)";
}

function lookupMapOrObject(container, key) {
  if (!container || key === undefined || key === null || key === "") return undefined;
  if (typeof container === "function") return container(key);
  if (typeof container.get === "function") return container.get(key);
  if (typeof container === "object" && Object.prototype.hasOwnProperty.call(container, key)) {
    return container[key];
  }
  return undefined;
}

function hasInSetOrMap(container, key) {
  if (!container || key === undefined || key === null || key === "") return false;
  if (typeof container.has === "function") return Boolean(container.has(key));
  if (Array.isArray(container)) return container.includes(key);
  if (typeof container === "object" && Object.prototype.hasOwnProperty.call(container, key)) {
    return Boolean(container[key]);
  }
  return false;
}

function defaultDisplayId(entry) {
  const n = Number(entry?.seq);
  if (Number.isFinite(n) && n > 0) return `JRN-${String(Math.trunc(n)).padStart(4, "0")}`;
  const raw = String(entry?.id || "").replace(/^je-/, "");
  return `JRN-${raw.slice(0, 6).toUpperCase() || "0000"}`;
}

function defaultFormatTs(raw) {
  if (!raw) return "";
  try {
    const d = new Date(raw);
    if (Number.isNaN(d.getTime())) return String(raw);
    return d.toISOString().replace("T", " ").replace(/\.\d+Z$/, " UTC");
  } catch {
    return String(raw);
  }
}

function defaultFormatDur(ms) {
  const n = Number(ms);
  if (!Number.isFinite(n) || n <= 0) return "";
  if (n < 1000) return `${Math.round(n)} ms`;
  return `${(n / 1000).toFixed(2)} s`;
}

function executionOutcomeBadge(entry, retracted) {
  if (retracted) return { label: "Marked invalid", tone: "bad" };
  const ro = String(entry?.run_outcome || entry?.execution_outcome || "").trim().toLowerCase();
  if (ro === "passed" || ro === "returned" || ro === "succeeded" || ro === "success" || ro === "ok") {
    return { label: "Passed", tone: "good" };
  }
  if (ro === "failed" || ro === "error" || ro === "timeout") {
    return { label: "Failed", tone: "bad" };
  }
  if (ro === "inconclusive" || ro === "partial" || ro === "uncertain") {
    return { label: "Inconclusive", tone: "warn" };
  }
  if (ro === "manual" || entry?.entry_kind === "manual_activity") {
    return { label: "Manual", tone: "violet" };
  }
  if (ro === "running") {
    return { label: "Running", tone: "accent" };
  }
  if (ro === "skipped" || ro === "cancelled") {
    return { label: ro.charAt(0).toUpperCase() + ro.slice(1), tone: "slate" };
  }
  return { label: "Inconclusive", tone: "slate" };
}

function practitionerVerdictBadge(outcomeKey) {
  const k = String(outcomeKey || "unreviewed").trim().toLowerCase();
  return VERDICT_META[k] || VERDICT_META.unreviewed;
}

function resolveDeviceAlias(deviceId, entry, deviceLabelById) {
  const fromMap = lookupMapOrObject(deviceLabelById, deviceId);
  if (typeof fromMap === "string" && fromMap.trim()) return fromMap.trim();
  if (fromMap && typeof fromMap === "object") {
    const objLabel = fromMap.alias || fromMap.display_label || fromMap.label || "";
    if (String(objLabel).trim()) return String(objLabel).trim();
  }
  return String(
    entry?.device_display_label
    || entry?.device_alias
    || entry?.device_label
    || deviceId
    || "",
  ).trim();
}

function collectReverseCitations(entry, entriesById) {
  const seen = new Set();
  const citations = [];
  const entryId = String(entry?.id || "");
  const rootId = String(entry?.root_entry_id || "");

  const pushUnique = (item) => {
    const peerId = String(item?.peer_entry_id || item?.source_entry_id || item?.id || "").trim();
    const relType = String(item?.relation_type || "cites").trim();
    if (!peerId || peerId === entryId) return;
    const key = `${peerId}::${relType}`;
    if (seen.has(key)) return;
    seen.add(key);
    citations.push({
      peer_entry_id: peerId,
      relation_type: relType,
      note: String(item?.note || ""),
    });
  };

  if (Array.isArray(entry?.derived_relations)) {
    for (const rel of entry.derived_relations) {
      if (rel?.direction === "incoming") pushUnique(rel);
    }
  }
  const explicit = entry?.reverse_citations || entry?.cited_by;
  if (Array.isArray(explicit)) {
    for (const c of explicit) pushUnique(c);
  }

  const iterEntries = entriesById instanceof Map
    ? entriesById.values()
    : (entriesById && typeof entriesById === "object" && typeof entriesById !== "function"
      ? Object.values(entriesById)
      : []);

  for (const other of iterEntries) {
    if (!other || typeof other !== "object") continue;
    const otherId = String(other.id || "");
    if (!otherId || otherId === entryId) continue;
    const otherRels = Array.isArray(other.derived_relations) ? other.derived_relations : [];
    for (const rel of otherRels) {
      const targetId = String(rel?.peer_entry_id || "");
      if (rel?.direction !== "incoming" && (targetId === entryId || (rootId && targetId === rootId))) {
        pushUnique({ peer_entry_id: otherId, relation_type: rel?.relation_type || "references", note: rel?.note });
      }
    }
    if (String(other.supersedes_entry_id || "") === entryId) {
      pushUnique({ peer_entry_id: otherId, relation_type: "supersedes", note: "" });
    }
  }

  return citations;
}

function normalizeEff(eff, entry) {
  const safeCall = (name, fallback) => {
    const fn = eff?.[name];
    return typeof fn === "function" ? fn(entry) : fallback;
  };
  const paramsRaw = safeCall("params", entry?.effective_parameters ?? entry?.parameters);
  const params = paramsRaw && typeof paramsRaw === "object" && !Array.isArray(paramsRaw) ? paramsRaw : {};
  return {
    outcome: String(safeCall("outcome", entry?.effective_practitioner_outcome || entry?.practitioner_outcome || "unreviewed")).toLowerCase(),
    activity: String(safeCall("activity", entry?.effective_action_label || entry?.effective_intended_activity || entry?.action_label || entry?.intended_activity || entry?.action_id || "Activity")),
    intended: String(safeCall("intended", entry?.effective_intended_activity || entry?.intended_activity || entry?.action_label || "")),
    note: String(safeCall("note", entry?.effective_note ?? entry?.practitioner_note ?? "")),
    params,
    retracted: Boolean(safeCall("retracted", entry?.effective_retracted ?? entry?.retracted)),
    retractionReason: String(safeCall("retractionReason", entry?.effective_retraction_reason || entry?.retraction_reason || "")),
    sessionId: String(safeCall("sessionId", entry?.effective_session_id ?? entry?.session_id ?? "")),
    sessionName: String(safeCall("sessionName", entry?.effective_session_name || entry?.session_name || "")),
    origin: String(safeCall("origin", entry?.effective_origin_class || entry?.origin_class || (entry?.entry_kind === "manual_activity" ? "manual_observation" : entry?.entry_kind === "lifecycle_event" ? "system_audit" : "automated_synthesis"))),
    truthDomain: String(safeCall("truthDomain", entry?.effective_truth_domain || entry?.truth_domain || "execution_reported")),
    expectedArtifact: String(safeCall("expectedArtifact", entry?.effective_expected_artifact ?? entry?.expected_artifact ?? "")),
    mediaDescriptor: String(safeCall("mediaDescriptor", entry?.effective_media_descriptor ?? entry?.media_descriptor ?? "")),
    latestRevision: Math.max(1, Number(safeCall("latestRevision", entry?.latest_revision_n || entry?.revision_n || 1))),
    displayId: String(safeCall("displayId", defaultDisplayId(entry))),
    originChip: safeCall("originChip", null),
  };
}

function originChipFromKey(originKey) {
  if (originKey === "environmental") return { label: "Env", tone: "warn" };
  if (originKey === "manual_observation") return { label: "Manual", tone: "violet" };
  if (originKey === "system_audit") return { label: "System", tone: "slate" };
  if (originKey === "imported_artifact") return { label: "Import", tone: "accent" };
  return { label: "Auto", tone: "accent" };
}

function renderNull(text = "null", esc = fallbackEsc) {
  return `<span class="ov-null-val">${esc(text)}</span>`;
}

function renderRelationButton({ esc, rel, directionArrow, entriesById, deviceLabelById, eff }) {
  const peerId = String(rel?.peer_entry_id || "").trim();
  const peer = lookupMapOrObject(entriesById, peerId);
  const peerDispId = peer
    ? (typeof eff?.displayId === "function" ? String(eff.displayId(peer)) : defaultDisplayId(peer))
    : peerId;
  const peerDevAlias = peer
    ? resolveDeviceAlias(peer.device_id, peer, deviceLabelById)
    : "";
  const relType = formatRelationType(rel?.relation_type || "linked");
  const titleParts = [relType, peerDispId];
  if (peerDevAlias) titleParts.push(peerDevAlias);
  if (rel?.note) titleParts.push(String(rel.note));
  return `
    <div class="ov-chain-item">
      <button type="button" class="ov-rel-link" data-ov-jump-entry="${esc(peerId)}" title="${esc(titleParts.join(" · "))}">
        <span class="ov-rel-arrow" aria-hidden="true">${esc(directionArrow)}</span>
        <span class="ov-pill is-violet">${esc(relType)}</span>
        <span class="ov-rel-id">${esc(peerDispId)}</span>
        ${peerDevAlias ? `<span class="ov-rel-dev">${esc(peerDevAlias)}</span>` : ""}
      </button>
      ${rel?.note ? `<div class="ov-muted-cell">${esc(rel.note)}</div>` : ""}
    </div>
  `;
}

/**
 * Choose a safe Inspector tab so an empty Evidence tab never becomes a dead default view.
 * @param {string} requestedTab
 * @param {object|null|undefined} entry
 * @returns {"record"|"evidence"|"values"|"lineage"}
 */
export function pickSmartInspectorTab(requestedTab, entry) {
  const key = String(requestedTab || "").trim().toLowerCase();
  if (!VALID_TABS.has(key)) return "record";
  if (key === "evidence") {
    const refs = entry?.evidence_refs;
    if (!Array.isArray(refs) || refs.length === 0) {
      return "record";
    }
  }
  return key;
}

/**
 * Render the Forensic Inspector panel.
 * Writes to `el.innerHTML` when `el` is supplied and returns the rendered HTML string.
 */
export function renderInspector(opts = {}) {
  const {
    esc = fallbackEsc,
    el = null,
    entry = null,
    tab = "record",
    entriesById = null,
    verifyCache = null,
    snippetCache = null,
    snippetLoading = null,
    deviceLabelById = null,
    outcomeButtons = DEFAULT_OUTCOME_BUTTONS,
    safeAppIcon = null,
    safeCaptureUrl = null,
    formatTs = defaultFormatTs,
    formatDur = defaultFormatDur,
    devColorFor = null,
    eff = null,
    snippetExts = DEFAULT_SNIPPET_EXTS,
    fileBasename = defaultFileBasename,
    fileExt = defaultFileExt,
  } = opts;

  if (!entry) {
    const emptyHtml = `
      <div class="ov-insp-head" style="display:flex;flex-direction:column;align-items:stretch;gap:6px;min-width:0;">
        <div class="ov-insp-head-top" style="display:flex;align-items:center;justify-content:space-between;gap:8px;width:100%;min-width:0;">
          <span class="ov-insp-id">Forensic Inspector</span>
          <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-action="toggle-inspector" title="Close (\\)" aria-label="Close inspector">×</button>
        </div>
      </div>
      <div class="ov-empty-state">Select a journal row to view its summary, evidence, details, and history.</div>
    `;
    if (el) el.innerHTML = emptyHtml;
    return emptyHtml;
  }

  const e = normalizeEff(eff, entry);
  const activeTab = pickSmartInspectorTab(tab, entry);
  const refs = Array.isArray(entry.evidence_refs) ? entry.evidence_refs : [];
  const evCount = refs.length;
  const revN = e.latestRevision;
  const retracted = e.retracted;
  const buttons = Array.isArray(outcomeButtons) && outcomeButtons.length ? outcomeButtons : DEFAULT_OUTCOME_BUTTONS;
  const activeSnippetExts = snippetExts instanceof Set ? snippetExts : DEFAULT_SNIPPET_EXTS;

  let bodyHtml = "";

  if (activeTab === "record") {
    const origin = e.originChip || originChipFromKey(e.origin);
    const execBadge = executionOutcomeBadge(entry, retracted);
    const verdictBadge = practitionerVerdictBadge(e.outcome);
    const devId = String(entry.device_id || "");
    const devAlias = resolveDeviceAlias(devId, entry, deviceLabelById);
    const rawDevColor = typeof devColorFor === "function" ? devColorFor(devId) : "";
    const devColor = safeDevColor(rawDevColor);
    const dir = DIRECTIONS[String(entry.data_direction || "local").toLowerCase()] || DIRECTIONS.local;
    const counterpartyAlias = entry.counterparty_device_id
      ? resolveDeviceAlias(entry.counterparty_device_id, {
        device_display_label: entry.counterparty_device_label,
      }, deviceLabelById)
      : String(entry.counterparty_device_label || "");
    const appIconHtml = (typeof safeAppIcon === "function" && (entry.app_id || entry.app_name))
      ? String(safeAppIcon(entry.app_id, entry.app_name) || "")
      : "";
    const attemptedText = String(
      entry.attempted_action
      || entry.action_label
      || entry.action_id
      || e.activity
      || "",
    );
    const observedText = String(
      entry.observed
      || entry.actual_result
      || entry.effective_observed
      || entry.error_message
      || "",
    );
    const startRaw = entry.started_at || entry.recorded_at || "";
    const startFormatted = startRaw ? String(formatTs(startRaw) || startRaw) : "";
    const durFormatted = entry.duration_ms > 0 ? String(formatDur(entry.duration_ms) || "") : "";

    bodyHtml = `
      <div class="ov-stage-card">
        <span class="ov-stage-label">Outcome &amp; verdict</span>
        <div class="ov-stage-val ov-insp-badges" style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
          <span class="ov-badge-group">
            <span class="ov-badge-key">Outcome</span>
            <span class="ov-pill is-${esc(execBadge.tone)}" data-ov-exec-outcome>${esc(execBadge.label)}</span>
          </span>
          <span class="ov-badge-group">
            <span class="ov-badge-key">Verdict</span>
            <span class="ov-pill is-${esc(verdictBadge.tone)}" data-ov-verdict-badge>${esc(verdictBadge.label)}</span>
          </span>
          <span class="ov-pill is-${esc(origin.tone)}">${esc(origin.label)}</span>
          <span class="ov-pill" title="How this entry was recorded">${esc(formatTruthDomain(e.truthDomain))}</span>
          <span class="ov-pill is-violet" title="Version ${revN} of this entry">v${revN}</span>
        </div>
        ${retracted && e.retractionReason ? `<div class="ov-form-error" style="margin-top:4px;">Reason: ${esc(e.retractionReason)}</div>` : ""}
      </div>

      <div class="ov-stage-card ov-insp-device-card">
        <span class="ov-stage-label">Phone, app &amp; direction</span>
        <div class="ov-stage-val">
          <div class="ov-insp-dev-row" style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            <span class="ov-dev-dot" style="display:inline-block;width:9px;height:9px;border-radius:999px;background:${esc(devColor)};flex-shrink:0;" aria-hidden="true"></span>
            <strong class="ov-insp-dev-alias">${devAlias ? esc(devAlias) : renderNull("unknown device", esc)}</strong>
            ${devId ? `<button type="button" class="ov-btn ov-btn-xs ov-insp-alias-btn" data-ov-edit-alias="${esc(devId)}" title="Rename device alias" aria-label="Rename device alias">${PENCIL_ICON_SVG} Rename</button>` : ""}
            ${entry.device_epoch_id ? `<span class="ov-pill" title="Phone state before wipe or reset">Phone baseline</span>` : ""}
          </div>
          <div class="ov-insp-app-row" style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-top:4px;">
            ${appIconHtml ? `<span class="ov-insp-app-icon" aria-hidden="true">${appIconHtml}</span>` : ""}
            <span>${entry.app_name || entry.app_id ? `${esc(entry.app_name || entry.app_id)}${entry.app_version ? ` v${esc(entry.app_version)}` : ""}` : renderNull("no app", esc)}</span>
          </div>
          <div style="margin-top:4px;display:flex;align-items:center;gap:5px;flex-wrap:wrap;">
            <span class="ov-pill is-${esc(dir.tone)}">${esc(dir.arrow)} ${esc(dir.label)}</span>
            ${counterpartyAlias ? `<span class="ov-muted-cell">→ ${esc(counterpartyAlias)}</span>` : ""}
          </div>
        </div>
      </div>

      <div class="ov-stage-card">
        <span class="ov-stage-label">Intended</span>
        <div class="ov-stage-val">${e.intended ? esc(e.intended) : renderNull("none recorded", esc)}</div>
      </div>

      <div class="ov-stage-card">
        <span class="ov-stage-label">Attempted</span>
        <div class="ov-stage-val">
          <div>${attemptedText ? esc(attemptedText) : renderNull("none recorded", esc)}</div>
          <div style="display:flex;gap:5px;flex-wrap:wrap;margin-top:4px;">
            ${entry.exit_code !== null && entry.exit_code !== undefined ? `<span class="ov-pill">exit ${esc(entry.exit_code)}</span>` : ""}
            ${durFormatted ? `<span class="ov-pill">${esc(durFormatted)}</span>` : ""}
          </div>
          ${startRaw ? `
            <div class="ov-hash-mono" style="margin-top:4px;">
              Start: ${esc(startFormatted)}<br>
              UTC: ${esc(startRaw)}
            </div>
          ` : ""}
        </div>
      </div>

      <div class="ov-stage-card">
        <span class="ov-stage-label">Observed</span>
        <div class="ov-stage-val">${observedText ? esc(observedText) : (e.mediaDescriptor ? esc(e.mediaDescriptor) : renderNull("none recorded", esc))}</div>
      </div>

      <div class="ov-stage-card">
        <span class="ov-stage-label">Expected artefact</span>
        <div class="ov-stage-val">${e.expectedArtifact ? esc(e.expectedArtifact) : renderNull("none specified", esc)}</div>
      </div>

      <div class="ov-stage-card">
        <span class="ov-stage-label">Media description</span>
        <div class="ov-stage-val">${e.mediaDescriptor ? esc(e.mediaDescriptor) : renderNull("none attached", esc)}</div>
      </div>

      <div class="ov-stage-card">
        <span class="ov-stage-label">Session &amp; run</span>
        <div class="ov-stage-val" style="display:flex;gap:5px;flex-wrap:wrap;">
          ${e.sessionId ? `<button type="button" class="ov-pill is-clickable is-accent" data-ov-filter-session="${esc(e.sessionId)}">${esc(e.sessionName || e.sessionId)}</button>` : renderNull("no session", esc)}
          ${entry.scenario_run_id ? `<button type="button" class="ov-pill is-clickable" data-ov-filter-run="${esc(entry.scenario_run_id)}">${esc(entry.scenario_name || entry.scenario_run_id)}</button>` : ""}
        </div>
      </div>

      <form class="ov-stage-card ov-insp-review-form" id="ov-insp-review-form" data-ov-entry="${esc(entry.id)}">
        <span class="ov-stage-label">Practitioner review</span>
        <div class="ov-rev-actions" style="display:flex;flex-wrap:wrap;gap:4px;">
          ${buttons.map((b) => `<button type="button" class="ov-act-btn" data-ov-insp-out="${esc(b.key)}" data-tone="${esc(b.tone)}" aria-pressed="${e.outcome === b.key ? "true" : "false"}"${retracted ? " disabled" : ""}>${esc(b.label)}</button>`).join("")}
        </div>
        <input type="hidden" name="outcome" id="ov-insp-out-val" value="${esc(e.outcome)}">
        <textarea class="ov-textarea" name="note" rows="3" maxlength="4000" placeholder="Add practitioner review note…"${retracted ? " disabled" : ""}>${esc(e.note)}</textarea>
        <div style="display:flex;justify-content:flex-end;">
          <button type="submit" class="ov-btn ov-btn-primary ov-btn-xs"${retracted ? " disabled" : ""}>Save review</button>
        </div>
      </form>
    `;
  } else if (activeTab === "evidence") {
    bodyHtml = refs.length ? refs.map((ref, idx) => {
      const kind = String(ref?.kind || ref?.type || "file").toLowerCase();
      const rPath = String(ref?.path || ref?.file_path || "");
      const expectedSha = String(ref?.sha256 || ref?.expected_sha256 || "");
      const isImg = kind === "screenshot" || IMAGE_EXT_RE.test(rPath);
      const safeFilePath = Boolean(rPath && !isRejectedScheme(rPath));
      const shotUrl = isImg && safeFilePath ? resolveSafeThumbUrl(rPath, safeCaptureUrl) : "";
      const vRes = safeFilePath ? lookupMapOrObject(verifyCache, rPath) : null;
      const sRes = safeFilePath ? lookupMapOrObject(snippetCache, rPath) : null;
      const isSnip = Boolean(safeFilePath && activeSnippetExts.has(fileExt(rPath)));
      const isLoadingSnip = Boolean(safeFilePath && hasInSetOrMap(snippetLoading, rPath));

      return `
        <div class="ov-ev-card">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap;">
            <strong>${esc(kind.toUpperCase())} ${idx + 1}${safeFilePath ? ` · ${esc(fileBasename(rPath))}` : ""}</strong>
            <button type="button" class="ov-ev-chip" data-j-ev-chip data-j-entry-id="${esc(entry.id)}" data-j-ev-index="${idx}">Inspect</button>
          </div>
          ${shotUrl ? `
            <button type="button" class="ov-ev-thumb-btn" data-j-ev-chip data-j-entry-id="${esc(entry.id)}" data-j-ev-index="${idx}" title="Open in lightbox">
              <img src="${esc(shotUrl)}" alt="Evidence screenshot ${idx + 1}" loading="lazy">
            </button>
          ` : ""}
          ${ref?.text ? `<pre class="ov-json-pre">${esc(String(ref.text))}</pre>` : ""}
          ${expectedSha ? `<details class="ov-ev-digest-details"><summary>Recorded file hash</summary><div class="ov-hash-mono" title="${esc(expectedSha)}" style="word-break:break-all;">${esc(expectedSha)}</div></details>` : ""}
          ${safeFilePath ? `
            <div style="display:flex;gap:5px;flex-wrap:wrap;">
              <button type="button" class="ov-btn ov-btn-xs" data-ov-verify-path="${esc(rPath)}" data-ov-verify-sha="${esc(expectedSha)}">Verify SHA-256</button>
              ${isSnip ? `<button type="button" class="ov-btn ov-btn-xs" data-ov-snippet-path="${esc(rPath)}">${isLoadingSnip ? "Loading…" : "Preview snippet"}</button>` : ""}
            </div>
          ` : (rPath ? `<div class="ov-form-error">Blocked unsupported evidence file path.</div>` : "")}
          ${vRes ? `
            <div class="ov-hash-mono">
              ${vRes.hash_match === true
                ? `<span class="ov-pill is-good">SHA-256 MATCH</span>`
                : vRes.hash_match === false
                  ? `<span class="ov-pill is-bad">SHA-256 MISMATCH</span>`
                  : vRes.present_on_disk
                    ? `<span class="ov-pill is-accent">COMPUTED</span>`
                    : `<span class="ov-pill is-bad">MISSING / ERROR</span>`}
              ${vRes.sha256_actual ? `<br>${esc(vRes.sha256_actual)}` : ""}
              ${vRes.error ? `<br>${esc(vRes.error)}` : ""}
            </div>
          ` : ""}
          ${sRes ? (sRes.ok
            ? `<pre class="ov-json-pre">${esc(sRes.snippet || "")}</pre>`
            : `<div class="ov-form-error">${esc(sRes.error || "Preview unavailable.")}</div>`) : ""}
        </div>
      `;
    }).join("") : `<div class="ov-empty-state">No evidence files attached to this entry.</div>`;
  } else if (activeTab === "values") {
    const params = e.params;
    const keys = Object.keys(params);
    const prettyJson = JSON.stringify({
      id: e.displayId,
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
        <span class="ov-stage-label">Current parameters</span>
        ${keys.length ? `
          <table class="ov-kv-table">
            <tbody>
              ${keys.map((k) => {
                const v = params[k];
                const valHtml = (v === null || v === undefined || v === "")
                  ? renderNull("null", esc)
                  : esc(typeof v === "object" ? JSON.stringify(v) : String(v));
                return `<tr><th>${esc(k)}</th><td>${valHtml}</td></tr>`;
              }).join("")}
            </tbody>
          </table>
        ` : `<div>${renderNull("no parameters", esc)}</div>`}
      </div>
      <div class="ov-stage-card">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap;">
          <span class="ov-stage-label">Read-only JSON data</span>
          <button type="button" class="ov-btn ov-btn-xs" data-ov-copy-json="1">Copy JSON</button>
        </div>
        <pre class="ov-json-pre" id="ov-insp-json">${esc(prettyJson)}</pre>
      </div>
    `;
  } else if (activeTab === "lineage") {
    const derived = Array.isArray(entry.derived_relations) ? entry.derived_relations : [];
    const amendments = Array.isArray(entry.amendments) ? entry.amendments : [];
    const sessName = e.sessionName || e.sessionId;
    const reverseCitations = collectReverseCitations(entry, entriesById);
    const rootEntryId = String(entry.root_entry_id || entry.amends_entry_id || entry.id || "");
    const supersedesId = String(entry.supersedes_entry_id || "");
    const ledgerHash = String(entry.ledger_hash || "");

    bodyHtml = `
      <div class="ov-stage-card">
        <span class="ov-stage-label">Record history &amp; IDs</span>
        <p class="ov-insp-hint">Original entry ID stays fixed. Each edit adds a new version (v2, v3…) without erasing history.</p>
        <table class="ov-kv-table">
          <tbody>
            <tr><th>Original entry</th><td class="ov-hash-mono">${rootEntryId ? esc(rootEntryId) : renderNull("none", esc)}</td></tr>
            <tr><th>Replaces version</th><td class="ov-hash-mono">${supersedesId ? `<button type="button" class="ov-rel-link" data-ov-jump-entry="${esc(supersedesId)}">${esc(supersedesId)}</button>` : renderNull("none", esc)}</td></tr>
            <tr><th>Version</th><td class="ov-hash-mono">v${esc(revN)}</td></tr>
            <tr><th>Chain hash</th><td class="ov-hash-mono" title="${esc(ledgerHash)}">${ledgerHash ? esc(ledgerHash) : renderNull("none", esc)}</td></tr>
            ${entry.device_epoch_id ? `<tr><th title="Phone state before wipe or reset">Phone baseline</th><td class="ov-hash-mono">${esc(String(entry.device_epoch_id))}</td></tr>` : ""}
          </tbody>
        </table>
      </div>

      <div class="ov-stage-card">
        <span class="ov-stage-label">Session &amp; run</span>
        <div class="ov-stage-val">
          Session: ${sessName ? esc(sessName) : renderNull("Not in a session", esc)}<br>
          Run: ${entry.scenario_run_id ? esc(entry.scenario_name || entry.scenario_run_id) : renderNull("standalone", esc)}
        </div>
      </div>

      <div class="ov-stage-card">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap;">
          <span class="ov-stage-label">Linked activities</span>
          <button type="button" class="ov-btn ov-btn-xs" data-ov-action="open-link">+ Link activity</button>
        </div>
        ${entry.clock_discrepancy ? `<div class="ov-form-error" style="border-color:var(--ov-warn);color:var(--ov-warn);">Clock mismatch: raw timestamps put this linked activity out of order (${esc(entry.clock_discrepancy.raw_inversion_ms ?? "")} ms). Raw UTC kept.</div>` : ""}
        ${derived.length
          ? derived.map((rel) => renderRelationButton({
            esc,
            rel,
            directionArrow: rel?.direction === "incoming" ? "←" : "→",
            entriesById,
            deviceLabelById,
            eff,
          })).join("")
          : `<div>${renderNull("no linked entries", esc)}</div>`}
      </div>

      <div class="ov-stage-card ov-reverse-citations" data-ov-reverse-citations="1">
        <span class="ov-stage-label">Linked from (${reverseCitations.length})</span>
        ${reverseCitations.length
          ? reverseCitations.map((cit) => renderRelationButton({
            esc,
            rel: cit,
            directionArrow: "↙",
            entriesById,
            deviceLabelById,
            eff,
          })).join("")
          : `<div>${renderNull("no incoming links", esc)}</div>`}
      </div>

      <div class="ov-stage-card">
        <span class="ov-stage-label">Change history</span>
        <div class="ov-chain-item">
          <div><strong>v${Number(entry.revision_n || 1)} · Original entry</strong> (${esc(formatEntryKind(entry.entry_kind))})</div>
          <div class="ov-hash-mono">${esc(entry.recorded_at || "")}</div>
          ${ledgerHash ? `<div class="ov-hash-mono" title="${esc(ledgerHash)}">SHA-256: ${esc(ledgerHash.slice(0, 20))}…</div>` : ""}
        </div>
        ${amendments.map((am) => {
          const isTomb = Boolean(am?.retracted);
          const amHash = String(am?.ledger_hash || "");
          return `
            <div class="ov-chain-item${isTomb ? " is-tombstone" : ""}">
              <div><strong>v${Number(am?.revision_n || 2)} · ${isTomb ? "Marked invalid (kept for audit)" : "Edited version"}</strong>${am?.practitioner_outcome ? ` · ${esc(practitionerVerdictBadge(am.practitioner_outcome).label)}` : ""}</div>
              <div>${esc(am?.amendment_reason || am?.retraction_reason || "")}</div>
              <div class="ov-hash-mono">${esc(am?.recorded_at || "")}</div>
              ${amHash ? `<div class="ov-hash-mono" title="${esc(amHash)}">SHA-256: ${esc(amHash.slice(0, 20))}…</div>` : ""}
            </div>
          `;
        }).join("")}
      </div>
    `;
  }

  const tabs = [
    { id: "record", label: "Summary", title: "Summary and review" },
    { id: "evidence", label: `Evidence (${evCount})`, title: "Attached evidence files" },
    { id: "values", label: "Details", title: "Current parameters and JSON data" },
    { id: "lineage", label: "History", title: "Record history, versions, and linked activities" },
  ];

  const html = `
    <div class="ov-insp-head" style="display:flex;flex-direction:column;align-items:stretch;gap:6px;min-width:0;">
      <div class="ov-insp-head-top" style="display:flex;align-items:center;justify-content:space-between;gap:8px;width:100%;min-width:0;">
        <span class="ov-insp-id" style="display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap;min-width:0;">
          <span>${esc(e.displayId)}</span>
          <span class="ov-pill is-violet" title="Version ${revN} of this entry">v${revN}</span>
        </span>
        <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-action="toggle-inspector" title="Close (\\)" aria-label="Close inspector">×</button>
      </div>
      <div class="ov-insp-actions" style="display:flex;align-items:center;flex-wrap:wrap;gap:4px;width:100%;min-width:0;">
        <button type="button" class="ov-btn ov-btn-xs" data-ov-action="open-amend" title="Save an updated version while keeping the original"${retracted ? " disabled" : ""}>Edit…</button>
        <button type="button" class="ov-btn ov-btn-danger ov-btn-xs" data-ov-action="open-retract" title="Mark this entry invalid while keeping it for audit"${retracted ? " disabled" : ""}>Mark invalid…</button>
        <button type="button" class="ov-btn ov-btn-xs" data-ov-action="open-bind-single" title="Link this entry to a recording session"${retracted ? " disabled" : ""}>Add to session…</button>
      </div>
    </div>
    <div class="ov-insp-tabs" role="tablist" aria-label="Inspector sections">
      ${tabs.map((t) => {
        const selected = activeTab === t.id;
        return `<button type="button" class="ov-insp-tab" role="tab" id="ov-insp-tab-${t.id}" aria-controls="ov-insp-panel" data-ov-insp-tab="${t.id}" aria-selected="${selected ? "true" : "false"}" tabindex="${selected ? "0" : "-1"}" title="${esc(t.title)}">${esc(t.label)}</button>`;
      }).join("")}
    </div>
    <div class="ov-insp-body" role="tabpanel" id="ov-insp-panel" aria-labelledby="ov-insp-tab-${activeTab}">${bodyHtml}</div>
  `;

  if (el) el.innerHTML = html;
  return html;
}
