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

const CONTENT_ORIGIN_META = {
  generated: { label: "Generated", tone: "accent", epistemic: "synthetic_generated" },
  user_supplied: { label: "User-supplied", tone: "violet", epistemic: "manual_user" },
  template_derived: { label: "Template-derived", tone: "warn", epistemic: "synthetic_generated" },
  real_observed: { label: "Real observed", tone: "good", epistemic: "verified_observed" },
  unknown: { label: "Unknown", tone: "slate", epistemic: "unreviewed" },
};

const EXECUTION_METHOD_META = {
  puma_behavioural: { label: "PUMA behavioural", tone: "accent", epistemic: "succeeded" },
  farm_provisioned: { label: "Farm provisioned", tone: "violet", epistemic: "synthetic_generated" },
  manual_user: { label: "Manual user", tone: "slate", epistemic: "manual_user" },
  assisted_hybrid: { label: "Assisted hybrid", tone: "warn", epistemic: "partial" },
  service_api: { label: "Service API", tone: "slate", epistemic: "succeeded" },
  not_executed: { label: "Not executed", tone: "slate", epistemic: "not_attempted" },
};

const DEVICE_ENV_META = {
  virtual: { label: "Virtual", tone: "violet", epistemic: "synthetic_generated" },
  physical: { label: "Physical", tone: "accent", epistemic: "verified_observed" },
  none: { label: "None", tone: "slate", epistemic: "not_attempted" },
  unknown: { label: "Unknown", tone: "slate", epistemic: "unreviewed" },
};

const ACTIVITY_OUTCOME_META = {
  succeeded: { label: "Succeeded", tone: "good", epistemic: "succeeded", hint: "Attempted and completed." },
  failed: { label: "Failed", tone: "bad", epistemic: "failed", hint: "Attempted and failed (distinct from not attempted)." },
  partial: { label: "Partial", tone: "warn", epistemic: "partial", hint: "Attempted with partial completion." },
  uncertain: { label: "Uncertain", tone: "warn", epistemic: "inconclusive", hint: "Attempted; outcome could not be confirmed automatically." },
  skipped: { label: "Skipped", tone: "slate", epistemic: "not_attempted", hint: "Not attempted (skipped by plan or operator)." },
  not_attempted: { label: "Not attempted", tone: "slate", epistemic: "not_attempted", hint: "Not attempted (distinct from attempted and failed)." },
  planned: { label: "Planned", tone: "accent", epistemic: "not_attempted", hint: "Not attempted yet (planned step)." },
};

const PRACTITIONER_VERDICT_DIM_META = {
  unreviewed: { label: "Unreviewed", tone: "accent", epistemic: "unreviewed" },
  confirmed: { label: "Confirmed", tone: "good", epistemic: "verified_observed" },
  discrepancy: { label: "Discrepancy", tone: "bad", epistemic: "discrepancy" },
  inconclusive: { label: "Inconclusive", tone: "warn", epistemic: "inconclusive" },
  not_applicable: { label: "Not applicable", tone: "slate", epistemic: "not_attempted" },
};

const LIFECYCLE_EVENT_LABELS = {
  snapshot_restored: "Phone state restored",
  epoch_started: "Baseline started",
  clock_measured: "Clock measured",
  provisioning_started: "Provisioning started",
  provisioning_verified: "Provisioning verified",
  provisioning_removed: "Provisioning removed",
  synthetic_population_executed: "Provisioning executed",
  synthetic_population_verified: "Provisioning verified",
  synthetic_population_removed: "Provisioning removed",
  run_started: "Run started",
  run_completed: "Run completed",
  run_failed: "Run failed",
  readiness_refreshed: "Readiness refreshed",
};

const INTERVENTION_KIND_META = {
  automated: { label: "Automated", tone: "accent", epistemic: "succeeded" },
  retry_attempt: { label: "Retry attempt", tone: "accent", epistemic: "succeeded" },
  assisted_recovery: { label: "Assisted recovery (manual intervention)", tone: "warn", epistemic: "partial" },
  manual_checkpoint: { label: "Planned checkpoint", tone: "accent", epistemic: "manual_user" },
  planned_manual_checkpoint: { label: "Planned checkpoint", tone: "accent", epistemic: "manual_user" },
  manual_intervention: { label: "Manual intervention", tone: "violet", epistemic: "manual_user" },
  manual_substitution: { label: "Manual substitution (operator-reported)", tone: "violet", epistemic: "manual_user" },
  best_effort_skipped: { label: "Best-effort skipped", tone: "warn", epistemic: "not_attempted" },
  operator_skipped: { label: "Operator skipped", tone: "slate", epistemic: "not_attempted" },
  dependency_skipped: { label: "Skipped (dependency)", tone: "slate", epistemic: "not_attempted" },
  operator_unresolved: { label: "Manual intervention (unresolved)", tone: "warn", epistemic: "inconclusive" },
};

const DETAILS_KEY_LABELS = {
  version_decision_mode: "Version decision mode",
  exploratory_exception_scope: "Exception scope",
  remembered_exception_id: "Remembered exception",
  parent_scenario_run_id: "Prior run ID",
  observation_label: "Observation source",
  is_os_derived: "OS-derived version",
};

function formatDetailKeyLabel(rawKey) {
  const clean = String(rawKey || "").trim();
  if (Object.prototype.hasOwnProperty.call(DETAILS_KEY_LABELS, clean)) {
    return DETAILS_KEY_LABELS[clean];
  }
  return clean;
}

function parseMetadataObject(rawMeta) {
  if (!rawMeta) return null;
  if (typeof rawMeta === "object" && !Array.isArray(rawMeta)) return rawMeta;
  if (typeof rawMeta === "string") {
    const trimmed = rawMeta.trim();
    if (!trimmed) return null;
    try {
      const parsed = JSON.parse(trimmed);
      return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : null;
    } catch {
      return null;
    }
  }
  return null;
}

export function extractInterventionProvenance(entry, enrichedMeta = null) {
  if (!entry || typeof entry !== "object") return null;
  const metaObj = parseMetadataObject(entry.metadata) || parseMetadataObject(entry.metadata_json) || null;
  const enrichedMetaObj = parseMetadataObject(enrichedMeta?.metadata) || parseMetadataObject(enrichedMeta?.metadata_json) || null;

  const rawInt = (
    (enrichedMeta?.intervention && typeof enrichedMeta.intervention === "object" ? enrichedMeta.intervention : null)
    || (enrichedMetaObj?.intervention && typeof enrichedMetaObj.intervention === "object" ? enrichedMetaObj.intervention : null)
    || (entry.intervention && typeof entry.intervention === "object" ? entry.intervention : null)
    || (metaObj?.intervention && typeof metaObj.intervention === "object" ? metaObj.intervention : null)
  );

  const skipReason = String(
    rawInt?.skip_reason
    || entry.skip_reason
    || metaObj?.skip_reason
    || ""
  ).trim().toLowerCase();

  const rawKind = String(
    rawInt?.intervention_kind
    || entry.intervention_kind
    || metaObj?.intervention_kind
    || ""
  ).trim().toLowerCase();

  const interventionId = String(
    rawInt?.intervention_id
    || entry.intervention_id
    || metaObj?.intervention_id
    || ""
  ).trim();

  const isPlannedCheckpoint = entry.entry_kind === "manual_checkpoint"
    || entry.action_id === "manual_checkpoint"
    || entry.event_type === "manual_checkpoint"
    || entry.manual_mode === "planned_manual_checkpoint";
  const hasExplicitIntervention = Boolean(
    rawInt
    || rawKind
    || interventionId
    || isPlannedCheckpoint
    || ["operator_skipped", "dependency_skipped", "operator_unresolved", "best_effort_skipped"].includes(skipReason)
  );
  if (!hasExplicitIntervention) return null;

  let kind = rawKind;
  if (!kind) {
    if (isPlannedCheckpoint) kind = "manual_checkpoint";
    else if (skipReason === "dependency_skipped") kind = "dependency_skipped";
    else if (skipReason === "best_effort_skipped") kind = "best_effort_skipped";
    else if (skipReason === "operator_skipped") kind = "operator_skipped";
    else if (skipReason === "operator_unresolved") kind = "operator_unresolved";
    else if (entry.entry_kind === "manual_activity") kind = "manual_substitution";
    else kind = "automated";
  }

  const meta = Object.prototype.hasOwnProperty.call(INTERVENTION_KIND_META, kind)
    ? INTERVENTION_KIND_META[kind]
    : {
      label: kind.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()),
      tone: "slate",
      epistemic: "unreviewed",
    };

  const operatorReported = rawInt?.operator_reported === true
    || entry.operator_reported === true
    || kind === "manual_substitution"
    || kind === "operator_unresolved";

  const independentlyVerified = rawInt?.independently_verified === true
    ? true
    : (rawInt?.independently_verified === false || operatorReported || kind === "assisted_recovery" ? false : null);

  return {
    kind,
    label: meta.label,
    tone: meta.tone,
    epistemic: meta.epistemic,
    intervention_id: interventionId,
    recovery_of_node_id: String(rawInt?.recovery_of_node_id || entry.recovery_of_node_id || metaObj?.recovery_of_node_id || "").trim(),
    related_entry_id: String(rawInt?.related_entry_id || entry.related_entry_id || metaObj?.related_entry_id || "").trim(),
    skipped_by_node_id: String(rawInt?.skipped_by_node_id || entry.skipped_by_node_id || metaObj?.skipped_by_node_id || "").trim(),
    operator: String(rawInt?.operator || entry.operator || metaObj?.operator || "").trim(),
    note: String(rawInt?.note || metaObj?.intervention_note || "").trim(),
    reason: String(rawInt?.reason || metaObj?.intervention_reason || "").trim(),
    operator_reported: operatorReported,
    independently_verified: independentlyVerified,
  };
}

export function renderInterventionProvenanceHtml({ entry, enrichedMeta = null, entriesById = null, eff = null, esc = fallbackEsc } = {}) {
  const prov = extractInterventionProvenance(entry, enrichedMeta);
  if (!prov) return "";

  const relatedEntry = prov.related_entry_id ? lookupMapOrObject(entriesById, prov.related_entry_id) : null;
  const relatedDisplayId = relatedEntry
    ? (typeof eff?.displayId === "function" ? String(eff.displayId(relatedEntry)) : defaultDisplayId(relatedEntry))
    : prov.related_entry_id;

  const epistemicBannerHtml = prov.operator_reported
    ? `<div class="ov-int-epistemic-note" role="note">Recorded as operator-reported manual activity. Not independently verified by Canvas.</div>`
    : (prov.independently_verified === false
      ? `<div class="ov-int-epistemic-note is-warn" role="note">Not independently verified.</div>`
      : "");

  return `
    <section class="ov-kv-section ov-int-prov-card" data-ov-intervention-provenance="1">
      <div class="ov-kv-section-head">
        <span class="ov-kv-section-title">Intervention provenance</span>
        <span class="ov-pill puma-ep-badge ov-int-prov-badge is-${esc(prov.tone)}" data-epistemic="${esc(prov.epistemic)}" data-ov-intervention-kind="${esc(prov.kind)}">${esc(prov.label)}</span>
      </div>
      ${epistemicBannerHtml}
      ${prov.operator ? `
      <div class="ov-kv-row">
        <span class="ov-kv-key">Operator</span>
        <span class="ov-kv-val">${esc(prov.operator)}</span>
      </div>` : ""}
      ${prov.reason ? `
      <div class="ov-kv-row">
        <span class="ov-kv-key">Reason</span>
        <span class="ov-kv-val">${esc(prov.reason)}</span>
      </div>` : ""}
      ${prov.note ? `
      <div class="ov-kv-row">
        <span class="ov-kv-key">Note</span>
        <span class="ov-kv-val">${esc(prov.note)}</span>
      </div>` : ""}
      ${prov.recovery_of_node_id ? `
      <div class="ov-kv-row">
        <span class="ov-kv-key">Original failed step</span>
        <span class="ov-kv-val ov-hash-mono">${esc(prov.recovery_of_node_id)}</span>
      </div>` : ""}
      ${prov.skipped_by_node_id ? `
      <div class="ov-kv-row">
        <span class="ov-kv-key">Skipped by step</span>
        <span class="ov-kv-val ov-hash-mono">${esc(prov.skipped_by_node_id)}</span>
      </div>` : ""}
      ${prov.related_entry_id ? `
      <div class="ov-kv-row">
        <span class="ov-kv-key">Recovery link</span>
        <span class="ov-kv-val">
          <button type="button" class="ov-rel-link" data-ov-jump-entry="${esc(prov.related_entry_id)}" title="Jump to linked entry ${esc(relatedDisplayId)}">
            <span class="ov-rel-arrow" aria-hidden="true">→</span>
            <span class="ov-rel-id">${esc(relatedDisplayId)}</span>
          </button>
        </span>
      </div>` : ""}
      ${prov.intervention_id ? `
      <div class="ov-kv-row">
        <span class="ov-kv-key">Intervention ID</span>
        <span class="ov-kv-val ov-hash-mono" title="${esc(prov.intervention_id)}">${esc(prov.intervention_id)}</span>
      </div>` : ""}
    </section>
  `;
}

const INSPECTOR_META_CACHE_MAX = 64;
const inspectorMetaCache = new Map();
const inspectorBoundEls = new WeakSet();
const inspectorActiveEntryByEl = new WeakMap();

function cacheInspectorMeta(entryId, record) {
  if (!entryId) return;
  if (inspectorMetaCache.has(entryId)) inspectorMetaCache.delete(entryId);
  inspectorMetaCache.set(entryId, record);
  while (inspectorMetaCache.size > INSPECTOR_META_CACHE_MAX) {
    const oldestKey = inspectorMetaCache.keys().next().value;
    inspectorMetaCache.delete(oldestKey);
  }
}

function inspectorCacheKey(entry) {
  if (!entry?.id) return "";
  const rev = Math.max(1, Number(entry.latest_revision_n || entry.revision_n || 1));
  return `${String(entry.id)}:v${rev}`;
}

function resolveProvenanceDimensions(entry, enrichedMeta) {
  const raw = (enrichedMeta?.provenance_dimensions && typeof enrichedMeta.provenance_dimensions === "object")
    ? enrichedMeta.provenance_dimensions
    : ((entry?.provenance_dimensions && typeof entry.provenance_dimensions === "object") ? entry.provenance_dimensions : null);
  const serial = String(entry?.device_serial || entry?.device_snapshot?.serial || entry?.device_id || "").trim().toLowerCase();
  const isEmulatorSerial = /^emulator-\d{4,5}$/.test(serial) || serial.startsWith("emulator-");

  const contentOriginRaw = String(raw?.content_origin || "").trim().toLowerCase();
  const contentOrigin = Object.prototype.hasOwnProperty.call(CONTENT_ORIGIN_META, contentOriginRaw)
    ? contentOriginRaw
    : "unknown";

  const execMethodRaw = String(raw?.execution_method || "").trim().toLowerCase();
  const execMethod = Object.prototype.hasOwnProperty.call(EXECUTION_METHOD_META, execMethodRaw)
    ? execMethodRaw
    : (entry?.entry_kind === "manual_activity" ? "manual_user" : entry?.entry_kind === "automated_action" ? "puma_behavioural" : "not_executed");

  let deviceEnvRaw = String(raw?.device_environment || "").trim().toLowerCase();
  if (isEmulatorSerial) deviceEnvRaw = "virtual";
  const deviceEnv = Object.prototype.hasOwnProperty.call(DEVICE_ENV_META, deviceEnvRaw)
    ? deviceEnvRaw
    : "unknown";

  const ro = String(entry?.run_outcome || entry?.execution_outcome || "").trim().toLowerCase();
  let actOutcomeRaw = String(raw?.activity_outcome || "").trim().toLowerCase();
  if (!Object.prototype.hasOwnProperty.call(ACTIVITY_OUTCOME_META, actOutcomeRaw)) {
    if (ro === "passed" || ro === "completed" || ro === "succeeded" || ro === "success" || ro === "ok") actOutcomeRaw = "succeeded";
    else if (ro === "failed" || ro === "error" || ro === "timeout") actOutcomeRaw = "failed";
    else if (ro === "partial") actOutcomeRaw = "partial";
    else if (ro === "skipped" || ro === "cancelled") actOutcomeRaw = "skipped";
    else if (ro === "not_attempted" || ro === "not_executed" || ro === "not executed") actOutcomeRaw = "not_attempted";
    else if (ro === "planned" || ro === "pending") actOutcomeRaw = "planned";
    else actOutcomeRaw = "uncertain";
  }

  let evCount = 0;
  let evTypes = [];
  const rawEv = raw?.observed_evidence;
  if (rawEv && typeof rawEv === "object" && !Array.isArray(rawEv)) {
    evCount = Number(rawEv.count || 0);
    evTypes = Array.isArray(rawEv.types) ? rawEv.types.map((t) => String(t).trim()).filter(Boolean) : [];
  } else if (Array.isArray(rawEv)) {
    evCount = rawEv.length;
    evTypes = [...new Set(rawEv.map((it) => String(it?.kind || it?.type || "file").trim()).filter(Boolean))];
  } else if (Array.isArray(entry?.evidence_refs)) {
    const filtered = entry.evidence_refs.filter((ref) => !isBareMetadataStub(ref));
    evCount = filtered.length;
    evTypes = [...new Set(filtered.map((ref) => String(ref?.kind || ref?.type || "file").trim()).filter(Boolean))];
  }

  let verdictRaw = String(raw?.practitioner_verdict || "").trim().toLowerCase();
  if (!Object.prototype.hasOwnProperty.call(PRACTITIONER_VERDICT_DIM_META, verdictRaw)) {
    const po = String(entry?.effective_practitioner_outcome || entry?.practitioner_outcome || "unreviewed").trim().toLowerCase();
    if (po === "confirmed") verdictRaw = "confirmed";
    else if (po === "failed" || po === "partial") verdictRaw = "discrepancy";
    else if (po === "unable_to_confirm") verdictRaw = "inconclusive";
    else if (entry?.entry_kind === "lifecycle_event") verdictRaw = "not_applicable";
    else verdictRaw = "unreviewed";
  }

  return {
    contentOrigin,
    execMethod,
    deviceEnv,
    actOutcome: actOutcomeRaw,
    evCount: Number.isFinite(evCount) ? evCount : 0,
    evTypes,
    verdict: verdictRaw,
  };
}

function resolveExpectedOutcomes(entry, enrichedMeta) {
  const eo = (enrichedMeta?.expected_outcomes && typeof enrichedMeta.expected_outcomes === "object")
    ? enrichedMeta.expected_outcomes
    : ((entry?.expected_outcomes && typeof entry.expected_outcomes === "object") ? entry.expected_outcomes : null);
  const sha = String(
    eo?.expected_outcomes_manifest_sha256
    || eo?.manifest_sha256
    || entry?.expected_outcomes_manifest_sha256
    || ""
  ).trim();
  let status = "none";
  if (eo?.tampered === true || eo?.integrity_verified === false || String(eo?.status || "").toLowerCase() === "tampered") {
    status = "tampered";
  } else if (eo?.integrity_verified === true || String(eo?.status || "").toLowerCase() === "verified") {
    status = "verified";
  } else if (sha) {
    status = "locked";
  }
  const negRaw = eo?.negative_space_json ?? eo?.negative_controls ?? null;
  let negCount = 0;
  let negSummary = "";
  if (Array.isArray(negRaw) && negRaw.length) {
    negCount = negRaw.length;
    negSummary = negRaw.slice(0, 3).map((x) => (typeof x === "string" ? x : String(x?.label || x?.id || x?.rule || "control"))).join(", ");
  } else if (negRaw && typeof negRaw === "object") {
    const keys = Object.keys(negRaw);
    if (Array.isArray(negRaw.controls)) {
      negCount = negRaw.controls.length;
      negSummary = negRaw.controls.slice(0, 3).map((x) => (typeof x === "string" ? x : String(x?.label || x?.id || "control"))).join(", ");
    } else if (keys.length) {
      negCount = keys.length;
      negSummary = keys.slice(0, 3).join(", ");
    }
  }
  return { sha, status, negCount, negSummary };
}

function resolveLifecycleEvents(entry, enrichedMeta) {
  const candidates = [
    enrichedMeta?.environment_lifecycle_events,
    enrichedMeta?.lifecycle_events,
    entry?.environment_lifecycle_events,
    entry?.lifecycle_events,
  ];
  for (const list of candidates) {
    if (Array.isArray(list) && list.length) return list;
  }
  return [];
}

function renderLifecycleChainHtml(events, esc, formatTs) {
  if (!Array.isArray(events) || !events.length) {
    return `<div class="ov-kv-row"><span class="ov-kv-val"><span class="ov-kv-muted">No environment lifecycle events recorded.</span></span></div>`;
  }
  const itemsHtml = events.slice(0, 20).map((ev) => {
    const rawType = String(ev?.event_type || "event").trim().toLowerCase();
    const label = Object.prototype.hasOwnProperty.call(LIFECYCLE_EVENT_LABELS, rawType)
      ? LIFECYCLE_EVENT_LABELS[rawType]
      : rawType.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
    const epochId = String(ev?.environment_epoch_id || "").trim();
    const rawOff = ev?.clock_offset_ms;
    const hasOff = rawOff !== null && rawOff !== undefined && rawOff !== "" && Number.isFinite(Number(rawOff));
    const offText = hasOff ? formatClockOffsetLabel(Number(rawOff)) : "Unavailable";
    const ts = ev?.created_at || ev?.occurred_at || ev?.transition_at || "";
    const tsLabel = ts ? String(formatTs(ts) || ts) : "";
    const tone = rawType.includes("failed") ? "bad"
      : rawType.includes("restored") || rawType.includes("epoch") ? "violet"
      : rawType.includes("verified") || rawType.includes("completed") ? "good"
      : rawType.includes("clock") ? "warn"
      : "accent";
    return `
      <div class="ov-chain-item" style="padding:6px 8px;display:flex;flex-direction:column;gap:3px;">
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
          <span class="ov-pill is-${tone}">${esc(label)}</span>
          ${epochId ? `<span class="ov-hash-mono" style="font-size:11px;" title="Phone baseline: ${esc(epochId)}">${esc(epochId.slice(0, 14))}${epochId.length > 14 ? "…" : ""}</span>` : ""}
          <span class="ov-pill is-${hasOff ? "good" : "warn"}" title="${esc(hasOff ? "Host-to-device clock offset" : (ev?.clock_measurement_error || "Clock offset unavailable"))}">${esc(offText)}</span>
        </div>
        ${tsLabel ? `<div class="ov-kv-muted" style="font-size:11px;">${esc(tsLabel)}</div>` : ""}
      </div>`;
  }).join("");
  const extraNote = events.length > 20 ? `<div class="ov-kv-muted" style="padding:4px 0;">Showing first 20 of ${esc(events.length)} events.</div>` : "";
  return `${itemsHtml}${extraNote}`;
}

function renderProvenanceSectionHtml({ entry, enrichedMeta, esc, formatTs }) {
  const dims = resolveProvenanceDimensions(entry, enrichedMeta);
  const co = CONTENT_ORIGIN_META[dims.contentOrigin];
  const em = EXECUTION_METHOD_META[dims.execMethod];
  const de = DEVICE_ENV_META[dims.deviceEnv];
  const ao = ACTIVITY_OUTCOME_META[dims.actOutcome];
  const pv = PRACTITIONER_VERDICT_DIM_META[dims.verdict];
  const evText = dims.evCount > 0
    ? `${dims.evCount} ${dims.evCount === 1 ? "file" : "files"}${dims.evTypes.length ? ` · ${dims.evTypes.join(", ")}` : ""}`
    : "None recorded";

  const eo = resolveExpectedOutcomes(entry, enrichedMeta);
  const eoBadge = eo.status === "verified"
    ? { label: "Verified", tone: "good" }
    : eo.status === "tampered"
      ? { label: "Tampered", tone: "bad" }
      : eo.status === "locked"
        ? { label: "Locked", tone: "accent" }
        : { label: "None", tone: "slate" };
  const shortEoSha = eo.sha.length > 20 ? `${eo.sha.slice(0, 12)}…${eo.sha.slice(-8)}` : eo.sha;
  const lifecycle = resolveLifecycleEvents(entry, enrichedMeta);

  const chipRow = (label, pillHtml, extraHtml = "") => `
    <div class="ov-prov-card">
      <span class="ov-prov-label" title="${esc(label)}">${esc(label)}</span>
      <div class="ov-prov-val">${pillHtml}${extraHtml}</div>
    </div>`;

  return `
    <section class="ov-kv-section" data-ov-provenance-section="1" style="border-top:1px solid var(--ov-border);">
      <div class="ov-kv-section-head">
        <span class="ov-kv-section-title">Provenance &amp; lifecycle</span>
        <span class="ov-kv-muted" style="font-size:11px;">6 dimensions</span>
      </div>
      <div class="ov-prov-grid">
        ${chipRow("Content origin", `<span class="ov-pill puma-ep-badge is-${co.tone}" data-epistemic="${co.epistemic}" title="${esc(co.label)}">${esc(co.label)}</span>`)}
        ${chipRow("Execution method", `<span class="ov-pill puma-ep-badge is-${em.tone}" data-epistemic="${em.epistemic}" title="${esc(em.label)}">${esc(em.label)}</span>`)}
        ${chipRow("Device environment", `<span class="ov-pill puma-ep-badge is-${de.tone}" data-epistemic="${de.epistemic}" title="${esc(de.label)}">${esc(de.label)}</span>`)}
        ${chipRow("Activity outcome", `<span class="ov-pill puma-ep-badge is-${ao.tone}" data-epistemic="${ao.epistemic}" title="${esc(ao.label)} — ${esc(ao.hint)}">${esc(ao.label)}</span>`)}
        ${chipRow("Observed evidence", `<span class="ov-pill puma-ep-badge is-${dims.evCount > 0 ? "good" : "slate"}" data-epistemic="${dims.evCount > 0 ? "verified_observed" : "not_attempted"}" title="${esc(evText)}">${esc(evText)}</span>`)}
        ${chipRow("Practitioner verdict", `<span class="ov-pill puma-ep-badge is-${pv.tone}" data-epistemic="${pv.epistemic}" title="${esc(pv.label)}">${esc(pv.label)}</span>`)}
      </div>
      ${(dims.actOutcome === "failed" || dims.actOutcome === "not_attempted" || dims.actOutcome === "skipped")
        ? `<div class="ov-kv-muted" style="font-size:11px;margin-bottom:8px;">${esc(ao.hint)}</div>`
        : ""}
      <div class="ov-kv-row" style="align-items:center;">
        <span class="ov-kv-key">Expected outcomes</span>
        <span class="ov-kv-val">
          <span style="display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap;">
            <span class="ov-pill is-${eoBadge.tone}" data-ov-eo-status="${esc(eo.status)}">${esc(eoBadge.label)}</span>
            ${eo.sha ? `<span class="ov-hash-mono puma-mono" style="font-size:11px;" title="${esc(eo.sha)}">${esc(shortEoSha)}</span><button type="button" class="ov-btn ov-btn-xs" data-ov-copy-sha="${esc(eo.sha)}" title="Copy full SHA-256 hash">Copy</button>` : ""}
          </span>
          ${eo.negCount > 0 ? `<div class="ov-kv-muted" style="font-size:11px;margin-top:3px;">Negative controls (${esc(eo.negCount)}): ${esc(eo.negSummary)}</div>` : ""}
        </span>
      </div>
      ${lifecycle.length ? `
        <details style="margin-top:6px;">
          <summary style="cursor:pointer;font-size:12px;font-weight:600;color:var(--ov-text-secondary);">Environment lifecycle chain (${esc(lifecycle.length)})</summary>
          <div style="margin-top:6px;display:flex;flex-direction:column;gap:4px;">${renderLifecycleChainHtml(lifecycle, esc, formatTs)}</div>
        </details>` : `<div class="ov-kv-muted" style="font-size:11px;margin-top:6px;">Environment lifecycle chain: no events recorded.</div>`}
    </section>
  `;
}

function bindInspectorDelegatedEvents(el) {
  if (!el || typeof el.addEventListener !== "function" || inspectorBoundEls.has(el)) return;
  inspectorBoundEls.add(el);
  el.addEventListener("click", (ev) => {
    const target = ev.target;
    if (!target || typeof target.closest !== "function") return;
    const copyBtn = target.closest("[data-ov-copy-sha]");
    if (copyBtn) {
      const fullSha = String(copyBtn.getAttribute("data-ov-copy-sha") || "").trim();
      if (!fullSha) return;
      const done = () => {
        const prev = copyBtn.textContent;
        copyBtn.textContent = "Copied";
        setTimeout(() => {
          if (copyBtn.textContent === "Copied") copyBtn.textContent = prev || "Copy";
        }, 1200);
      };
      if (typeof navigator !== "undefined" && navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
        navigator.clipboard.writeText(fullSha).then(done).catch(() => {});
      }
      return;
    }

    const prettyBtn = target.closest("[data-ov-pretty-json]");
    if (prettyBtn) {
      const viewer = prettyBtn.closest("[data-ov-value-viewer]") || el;
      const pre = viewer && typeof viewer.querySelector === "function" ? viewer.querySelector("#ov-insp-json") : null;
      if (!pre) return;
      const rawText = String(pre.textContent || "");
      let parsed;
      try {
        parsed = JSON.parse(rawText);
      } catch {
        return;
      }
      const mode = String(pre.getAttribute("data-ov-json-mode") || "pretty");
      if (mode === "compact") {
        pre.textContent = JSON.stringify(parsed, null, 2);
        pre.setAttribute("data-ov-json-mode", "pretty");
        prettyBtn.setAttribute("aria-pressed", "true");
      } else {
        pre.textContent = JSON.stringify(parsed);
        pre.setAttribute("data-ov-json-mode", "compact");
        prettyBtn.setAttribute("aria-pressed", "false");
      }
      return;
    }

    const copyJsonBtn = target.closest("[data-ov-copy-json]");
    if (copyJsonBtn) {
      const viewer = copyJsonBtn.closest("[data-ov-value-viewer]") || el;
      const pre = viewer && typeof viewer.querySelector === "function" ? viewer.querySelector("#ov-insp-json") : null;
      const payload = String(pre?.textContent || "");
      if (!payload) return;
      const done = () => {
        const prev = copyJsonBtn.textContent;
        copyJsonBtn.textContent = "Copied";
        setTimeout(() => {
          if (copyJsonBtn.textContent === "Copied") copyJsonBtn.textContent = prev || "Copy";
        }, 1200);
      };
      if (typeof navigator !== "undefined" && navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
        navigator.clipboard.writeText(payload).then(done).catch(() => {});
      }
      return;
    }

    const copySnippetBtn = target.closest("[data-ov-copy-snippet]");
    if (copySnippetBtn) {
      const box = copySnippetBtn.closest("[data-ov-snippet-box]") || el;
      const pre = box && typeof box.querySelector === "function" ? box.querySelector(".ov-gtl-pre, .ov-json-pre") : null;
      const payload = String(pre?.textContent || "");
      if (!payload) return;
      const done = () => {
        const prev = copySnippetBtn.textContent;
        copySnippetBtn.textContent = "Copied";
        setTimeout(() => {
          if (copySnippetBtn.textContent === "Copied") copySnippetBtn.textContent = prev || "Copy";
        }, 1200);
      };
      if (typeof navigator !== "undefined" && navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
        navigator.clipboard.writeText(payload).then(done).catch(() => {});
      }
    }
  });
}

function maybeLazyEnrichInspector(el, entry, esc, formatTs) {
  if (!el || !entry?.id || typeof fetch !== "function") return;
  const entryId = String(entry.id);
  const cacheKey = inspectorCacheKey(entry);
  inspectorActiveEntryByEl.set(el, cacheKey);
  const existing = inspectorMetaCache.get(cacheKey);
  if (existing) return;
  const hasComplete = Boolean(
    entry.provenance_dimensions
    && entry.expected_outcomes !== undefined
    && (entry.environment_lifecycle_events !== undefined || entry.lifecycle_events !== undefined)
  );
  if (hasComplete) {
    cacheInspectorMeta(cacheKey, {
      status: "done",
      data: {
        provenance_dimensions: entry.provenance_dimensions,
        expected_outcomes: entry.expected_outcomes,
        environment_lifecycle_events: entry.environment_lifecycle_events || entry.lifecycle_events || [],
      },
    });
    return;
  }
  cacheInspectorMeta(cacheKey, { status: "loading", data: null });
  fetch(`/api/journal/entries/${encodeURIComponent(entryId)}/inspector`, {
    method: "GET",
    headers: { Accept: "application/json" },
  })
    .then(async (resp) => {
      if (!resp.ok) {
        if (resp.status === 404) {
          cacheInspectorMeta(cacheKey, { status: "missing", data: null });
        } else {
          inspectorMetaCache.delete(cacheKey);
        }
        return null;
      }
      const data = await resp.json().catch(() => null);
      if (!data || typeof data !== "object") {
        inspectorMetaCache.delete(cacheKey);
        return null;
      }
      cacheInspectorMeta(cacheKey, { status: "done", data });
      return data;
    })
    .then((data) => {
      if (!data || inspectorActiveEntryByEl.get(el) !== cacheKey || typeof el.querySelector !== "function") return;
      const intProvSlot = el.querySelector("[data-ov-int-prov-slot]");
      if (intProvSlot) {
        intProvSlot.innerHTML = renderInterventionProvenanceHtml({ entry, enrichedMeta: data, esc });
      }
      const provSlot = el.querySelector("[data-ov-prov-slot]");
      if (provSlot) {
        provSlot.innerHTML = renderProvenanceSectionHtml({ entry, enrichedMeta: data, esc, formatTs });
      }
      const lifeSlot = el.querySelector("[data-ov-lifecycle-slot]");
      if (lifeSlot) {
        const events = resolveLifecycleEvents(entry, data);
        lifeSlot.innerHTML = renderLifecycleChainHtml(events, esc, formatTs);
      }
    })
    .catch(() => {
      inspectorMetaCache.delete(cacheKey);
    });
}

function formatTruthDomain(raw) {
  return humaniseEnum(raw, TRUTH_DOMAIN_LABELS, "Recorded by Canvas");
}

function formatCalmSource(truthDomain, origin, verdictOutcome) {
  const td = String(truthDomain || "").trim().toLowerCase();
  const verdict = String(verdictOutcome || "unreviewed").trim().toLowerCase();
  const orig = String(origin || "").trim().toLowerCase();
  // Never emit "Reviewed" when the practitioner verdict is still "unreviewed".
  if (verdict === "unreviewed" && td === "reviewed") {
    if (orig === "manual_observation") return "Manual note";
    if (orig === "system_audit") return "System log";
    if (orig === "imported_artifact") return "Imported artefact";
    if (orig === "environmental") return "Environmental";
    return "Canvas";
  }
  if (!td || td === "execution_reported") return "Canvas";
  return formatTruthDomain(td);
}

function relationDedupKey(rel, entryId) {
  if (rel?.id) return `id:${String(rel.id).trim()}`;
  const isIncoming = rel?.direction === "incoming";
  const fromId = String(rel?.from_entry_id || rel?.source_entry_id || (isIncoming ? rel?.peer_entry_id : entryId) || "").trim();
  const toId = String(rel?.to_entry_id || rel?.target_entry_id || (isIncoming ? entryId : rel?.peer_entry_id) || "").trim();
  const type = String(rel?.relation_type || "linked").trim().toLowerCase();
  return `${fromId}|${toId}|${type}`;
}

function formatEntryKind(raw) {
  return humaniseEnum(raw, ENTRY_KIND_LABELS, "Entry");
}

function formatRelationType(raw) {
  return humaniseEnum(raw, RELATION_TYPE_LABELS, "Linked");
}

const DEFAULT_SNIPPET_EXTS = new Set([".log", ".txt", ".xml", ".json", ".jsonl", ".csv", ".gtl"]);
const INSPECTOR_AUTO_SAVE_DEBOUNCE_MS = 1500;
const CAPTURE_URL_RE = /^\/api\/capture\/[A-Za-z0-9_-]+\/\d+(?:\?.*)?$/;

function cleanCaptureUrl(rawUrl) {
  const s = String(rawUrl || "").trim();
  if (!CAPTURE_URL_RE.test(s)) return "";
  return s.split("?")[0];
}

function renderDiagnosticFallbackHtml(fb, esc) {
  if (!fb || typeof fb !== "object") return "";
  const exParts = [fb.exception_type, fb.exception_message].filter(Boolean).join(": ");
  const rows = [
    ["Exception", exParts],
    ["Stage", fb.execution_stage || ""],
    ["Outcome", fb.outcome_status || ""],
    ["Reason", fb.reconciliation_reason || ""],
  ].filter(([, val]) => String(val || "").trim());
  if (!rows.length) return "";
  return `
    <div class="ov-gtl-fallback-card" style="margin-top:6px;padding:7px 9px;border-radius:var(--ov-radius-xs,5px);border:1px solid var(--ov-border,#323741);background:var(--ov-bg-input,#17191e);font-family:var(--ov-font-sans,system-ui,sans-serif);font-size:11.5px;">
      <div style="font-weight:700;margin-bottom:4px;color:var(--ov-text-primary,#e5e9f0);">Failure diagnostics (results.json)</div>
      ${rows.map(([k, v]) => `<div style="display:grid;grid-template-columns:76px minmax(0,1fr);gap:6px;padding:2px 0;"><span style="color:var(--ov-text-muted,#9aa3af);font-weight:600;">${esc(k)}</span><span style="color:var(--ov-text-primary,#e5e9f0);word-break:break-word;">${esc(String(v))}</span></div>`).join("")}
    </div>
  `;
}

const IMAGE_EXT_RE = /\.(png|jpe?g|webp|gif)$/i;
const URL_SCHEME_RE = /^[a-z][a-z0-9+.-]*:/i;
const WINDOWS_DRIVE_RE = /^[a-z]:[\\/]/i;
const SAFE_COLOR_RE = /^(?:#[0-9a-fA-F]{3,8}|rgb\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}\s*\)|rgba\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*(?:0|1|0?\.\d+)\s*\)|var\(--ov-[a-z0-9-]+\))$/;

const PENCIL_ICON_SVG = `<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11.5 2.5a1.5 1.5 0 0 1 2.12 2.12L5.5 12.74 2 13.5l.76-3.5 8.74-7.5Z"/></svg>`;

function isBareMetadataStub(ref) {
  if (!ref || typeof ref !== "object") return false;
  const k = String(ref.kind || ref.type || "").trim().toLowerCase();
  if (k !== "run" && k !== "ledger") return false;
  if (String(ref.path || ref.file_path || "").trim()) return false;
  if (String(ref.text || ref.excerpt || ref.preview || "").trim()) return false;
  const url = String(ref.url || "").trim();
  const dl = String(ref.downloadUrl || ref.download_url || "").trim();
  if (url && !isRejectedScheme(url)) return false;
  if (dl && !isRejectedScheme(dl)) return false;
  return true;
}

function formatClockOffsetLabel(offsetMs) {
  const n = Number(offsetMs);
  if (!Number.isFinite(n)) return "";
  const sign = n >= 0 ? "+" : "−";
  const abs = Math.abs(n);
  if (abs < 1000) return `${sign}${Math.round(abs)} ms`;
  if (abs < 60000) return `${sign}${(abs / 1000).toFixed(1)} s`;
  const mins = Math.floor(abs / 60000);
  const secs = Math.round((abs % 60000) / 1000);
  return `${sign}${mins}m ${secs}s`;
}

function extractRunAndLedgerMeta(entry, refs) {
  let runId = String(entry?.scenario_run_id || "").trim();
  let ledgerHead = String(entry?.ledger_head || entry?.ledger_hash || "").trim();
  let ledgerValid = null;
  if (Array.isArray(refs)) {
    for (const ref of refs) {
      if (!ref || typeof ref !== "object") continue;
      const k = String(ref.kind || ref.type || "").trim().toLowerCase();
      if (k === "run" && !runId && ref.run_id) {
        runId = String(ref.run_id).trim();
      }
      if (k === "ledger") {
        if (!ledgerHead && ref.head) ledgerHead = String(ref.head).trim();
        if (typeof ref.valid === "boolean" && ledgerValid === null) ledgerValid = ref.valid;
      }
    }
  }
  return { runId, ledgerHead, ledgerValid };
}

function saveStatusLabel(status) {
  if (status === "saving") return "Saving…";
  if (status === "saved") return "Saved";
  if (status === "error") return "Save failed";
  return "";
}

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

function resolveExploratoryMode(entry) {
  const raw = String(entry?.version_decision_mode || "").trim().toLowerCase();
  if (raw === "exploratory_once" || raw === "exploratory_remembered") return raw;
  return "";
}

function isVersionMismatchEntry(entry) {
  if (!entry || typeof entry !== "object") return false;
  const ro = String(entry.run_outcome || entry.execution_outcome || "").trim().toLowerCase();
  const isFailed = ro === "failed" || ro === "error" || Boolean(entry.error_message);
  if (!isFailed) return false;
  const parts = [
    entry.error_message,
    entry.exception_type,
    entry.reconciliation_reason,
    entry.outcome_status,
    entry.status_reason,
    entry.diagnostics?.exception_type,
    entry.diagnostics?.exception_message,
    entry.diagnostics?.reconciliation_reason,
    entry.parameters?.exception_type,
    entry.parameters?.reconciliation_reason,
  ];
  const blob = parts.filter(Boolean).join(" ").toLowerCase();
  return blob.includes("versionmismatcherror")
    || blob.includes("approval_version_changed")
    || blob.includes("version_mismatch")
    || (blob.includes("version drift") && ro === "failed");
}

function executionOutcomeBadge(entry, retracted, outcome = "") {
  if (retracted) return { label: "Removed", tone: "bad", epistemic: "retracted" };
  const ro = String(entry?.run_outcome || entry?.execution_outcome || "").trim().toLowerCase();
  const po = String(outcome || entry?.effective_practitioner_outcome || entry?.practitioner_outcome || "unreviewed").trim().toLowerCase();
  const reviewedBadge = () => {
    if (po === "confirmed") return { label: "Ran · confirmed", tone: "good", epistemic: "verified_observed" };
    if (po === "partial") return { label: "Ran · partial", tone: "warn", epistemic: "partial" };
    if (po === "failed") return { label: "Ran · failed review", tone: "bad", epistemic: "failed" };
    if (po === "unable_to_confirm") return { label: "Ran · unable to confirm", tone: "slate", epistemic: "inconclusive" };
    return null;
  };
  const intProv = extractInterventionProvenance(entry);
  if (intProv?.kind === "dependency_skipped") {
    return { label: "Skipped (dependency)", tone: "slate", epistemic: "not_attempted" };
  }
  if (intProv?.kind === "operator_skipped") {
    return { label: "Operator skipped", tone: "slate", epistemic: "not_attempted" };
  }
  if (ro === "skipped" || ro === "not executed" || ro === "not_executed" || ro === "cancelled") {
    return { label: "Not run (skipped)", tone: "slate", epistemic: "not_attempted" };
  }
  if (ro === "failed" || ro === "error" || ro === "timeout") {
    return { label: "Attempted · failed", tone: "bad", epistemic: "failed" };
  }
  if (ro === "partial") {
    return reviewedBadge() || { label: "Partial", tone: "warn", epistemic: "partial" };
  }
  if (ro === "inconclusive" || ro === "uncertain" || ro === "returned" || ro === "returned, unconfirmed") {
    return reviewedBadge() || { label: "Ran · awaiting review", tone: "warn", epistemic: "inconclusive" };
  }
  if (ro === "passed" || ro === "completed" || ro === "succeeded" || ro === "success" || ro === "ok") {
    return { label: "Ran · passed", tone: "good", epistemic: po === "confirmed" ? "verified_observed" : "succeeded" };
  }
  if (ro === "manual" || entry?.entry_kind === "manual_activity") {
    return { label: "Manual entry", tone: "violet", epistemic: "manual_user" };
  }
  if (ro === "running" || ro === "pending") {
    return { label: "Running", tone: "accent", epistemic: "running" };
  }
  return reviewedBadge() || { label: "Ran · awaiting review", tone: "warn", epistemic: "unreviewed" };
}

function practitionerVerdictBadge(outcomeKey) {
  const k = String(outcomeKey || "unreviewed").trim().toLowerCase();
  const base = VERDICT_META[k] || VERDICT_META.unreviewed;
  const epMap = {
    confirmed: "verified_observed",
    partial: "partial",
    failed: "failed",
    unable_to_confirm: "inconclusive",
    unreviewed: "unreviewed",
  };
  return { ...base, epistemic: epMap[k] || "unreviewed" };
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
      id: item?.id && item.id !== peerId ? String(item.id) : "",
      from_entry_id: String(item?.from_entry_id || item?.source_entry_id || peerId),
      to_entry_id: String(item?.to_entry_id || item?.target_entry_id || entryId),
      peer_entry_id: peerId,
      relation_type: relType,
      direction: "incoming",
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

export function formatInspectorParamValue(v, esc = fallbackEsc) {
  if (v === null || v === undefined) {
    return renderNull("<NULL>", esc);
  }
  if (v === "") {
    return `<span class="ov-empty-str" data-ov-empty-str="1" style="color:var(--ov-text-muted);font-family:var(--ov-font-mono);font-size:11.5px;">${esc('"" (empty string, 0 bytes)')}</span>`;
  }
  if (typeof v === "boolean") {
    return `<span class="ov-bool-val">${v ? "true" : "false"}</span>`;
  }
  if (typeof v === "number") {
    return `<span class="ov-num-val">${esc(String(v))}</span>`;
  }
  if (typeof v === "object") {
    return esc(JSON.stringify(v));
  }
  return esc(String(v));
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
    const refs = Array.isArray(entry?.evidence_refs) ? entry.evidence_refs : [];
    const realRefs = refs.filter((ref) => !isBareMetadataStub(ref));
    if (realRefs.length === 0) {
      return "record";
    }
  }
  return key;
}

/**
 * Single tiny bounded auto-save controller for the active Inspector review draft.
 * Zero unbounded cache growth · zero side effects on import.
 */
export function createInspectorAutoSave({
  onAutoSave,
  debounceMs = INSPECTOR_AUTO_SAVE_DEBOUNCE_MS,
} = {}) {
  const saveFn = typeof onAutoSave === "function" ? onAutoSave : null;
  const delay = Number.isFinite(Number(debounceMs)) && Number(debounceMs) >= 0 ? Number(debounceMs) : INSPECTOR_AUTO_SAVE_DEBOUNCE_MS;

  // Bounded single-entry draft slot.
  let draft = {
    entry: null,
    entryId: "",
    outcome: "",
    note: "",
    savedOutcome: "",
    savedNote: "",
    expectedRevision: 1,
  };
  let timer = null;
  let saving = false;
  let status = ""; // "", "saving", "saved", "error"
  let boundEl = null;

  function clearTimer() {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
  }

  function paintStatus(nextStatus) {
    status = nextStatus || "";
    if (!boundEl || typeof boundEl.querySelector !== "function") return;
    const statusEl = boundEl.querySelector("[data-ov-insp-save-status]");
    if (!statusEl) return;
    const text = saveStatusLabel(status);
    statusEl.setAttribute("data-status", status);
    statusEl.textContent = text;
    if (statusEl.style) statusEl.style.color = "";
    statusEl.hidden = !text;
  }

  let inFlightPromise = null;
  async function flush() {
    clearTimer();
    if (inFlightPromise) {
      await inFlightPromise;
    }
    if (!saveFn || !draft.entryId || saving) return false;
    // Skip no-op writes if verdict + note match already-saved values (consistent trim).
    if (draft.outcome === draft.savedOutcome && draft.note.trim() === draft.savedNote.trim()) {
      return false;
    }
    const snap = { ...draft, note: draft.note.trim() };
    saving = true;
    paintStatus("saving");
    const runPromise = (async () => {
      try {
        const saved = await saveFn({
          entry: snap.entry,
          entryId: snap.entryId,
          outcome: snap.outcome,
          note: snap.note,
          expectedRevision: snap.expectedRevision,
          isAuto: true,
        });
        if (draft.entryId === snap.entryId) {
          draft.savedOutcome = snap.outcome;
          draft.savedNote = snap.note;
          const nextRev = Number(saved?.latest_revision_n || saved?.revision_n || 0);
          if (Number.isFinite(nextRev) && nextRev >= 1) {
            draft.expectedRevision = Math.max(snap.expectedRevision, nextRev);
          } else {
            draft.expectedRevision = snap.expectedRevision + 1;
          }
          if (saved && typeof saved === "object" && String(saved.id || "") === draft.entryId) {
            draft.entry = saved;
          }
          paintStatus("saved");
        }
        return true;
      } catch {
        if (draft.entryId === snap.entryId) {
          paintStatus("error");
        }
        return false;
      } finally {
        saving = false;
        inFlightPromise = null;
      }
    })();
    inFlightPromise = runPromise;
    return runPromise;
  }

  function schedule() {
    clearTimer();
    if (!draft.entryId) return;
    if (draft.outcome === draft.savedOutcome && draft.note === draft.savedNote) {
      return;
    }
    paintStatus("");
    timer = setTimeout(() => {
      timer = null;
      void flush();
    }, delay);
  }

  function syncEntry(entry) {
    const nextId = entry?.id !== undefined && entry?.id !== null ? String(entry.id) : "";
    if (nextId !== draft.entryId) {
      if (draft.entryId) {
        void flush();
      }
      const outcome = String(entry?.effective_practitioner_outcome || entry?.practitioner_outcome || "unreviewed").toLowerCase();
      const note = String(entry?.effective_note ?? entry?.practitioner_note ?? "");
      const revRaw = Number(entry?.latest_revision_n || entry?.revision_n || 1);
      draft = {
        entry: entry || null,
        entryId: nextId,
        outcome,
        note,
        savedOutcome: outcome,
        savedNote: note,
        expectedRevision: Math.max(1, Number.isFinite(revRaw) ? revRaw : 1),
      };
      status = "";
    } else if (entry) {
      draft.entry = entry;
      const revRaw = Number(entry?.latest_revision_n || entry?.revision_n || 1);
      draft.expectedRevision = Math.max(1, Number.isFinite(revRaw) ? revRaw : 1);
    }
  }

  function onInput(e) {
    const target = e.target;
    if (!target || !target.classList || !target.classList.contains("ov-insp-review-note")) return;
    const form = target.closest?.("#ov-insp-review-form");
    if (!form || String(form.dataset?.ovEntry || "") !== draft.entryId) return;
    const hidden = form.querySelector("#ov-insp-out-val");
    if (hidden) draft.outcome = String(hidden.value || "unreviewed").toLowerCase();
    draft.note = String(target.value || "");
    schedule();
  }

  function onFocusOut(e) {
    const target = e.target;
    if (!target || !target.classList || !target.classList.contains("ov-insp-review-note")) return;
    void flush();
  }

  function onClick(e) {
    const target = e.target;
    if (!target || typeof target.closest !== "function") return;
    const outBtn = target.closest("[data-ov-insp-out]");
    if (outBtn) {
      const val = String(outBtn.getAttribute("data-ov-insp-out") || "").toLowerCase();
      if (val && draft.entryId) {
        draft.outcome = val;
        schedule();
      }
      return;
    }
    if (target.closest('[data-ov-action="toggle-inspector"]')) {
      void flush();
    }
  }

  function attach(el) {
    if (boundEl === el) return;
    if (boundEl) {
      boundEl.removeEventListener("input", onInput);
      boundEl.removeEventListener("focusout", onFocusOut);
      boundEl.removeEventListener("click", onClick);
    }
    boundEl = el || null;
    if (boundEl) {
      boundEl.addEventListener("input", onInput);
      boundEl.addEventListener("focusout", onFocusOut);
      boundEl.addEventListener("click", onClick);
    }
  }

  function destroy() {
    clearTimer();
    attach(null);
    draft = {
      entry: null,
      entryId: "",
      outcome: "",
      note: "",
      savedOutcome: "",
      savedNote: "",
      expectedRevision: 1,
    };
    status = "";
  }

  return {
    attach,
    syncEntry,
    flush,
    getStatus: () => status,
    getDraft: () => ({ entryId: draft.entryId, outcome: draft.outcome, note: draft.note }),
    destroy,
  };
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
    moreOpen = false,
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
    saveStatus = "",
    draft = null,
    inspectorMeta = null,
    disableLazyEnrich = false,
    onAutoLoadSnippet = null,
    reviewNotesExpanded = null,
  } = opts;
  const autoLoadQueue = [];

  if (!entry) {
    const emptyHtml = `
      <div class="ov-insp-head">
        <span class="ov-insp-id">Inspector</span>
        <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-action="toggle-inspector" title="Close (\\)" aria-label="Close inspector">×</button>
      </div>
      <div class="ov-empty-state">Select a journal row to view its summary, evidence, details, and history.</div>
    `;
    if (el) el.innerHTML = emptyHtml;
    return emptyHtml;
  }

  const e = normalizeEff(eff, entry);
  const activeTab = pickSmartInspectorTab(tab, entry);
  const allRefs = Array.isArray(entry.evidence_refs) ? entry.evidence_refs : [];
  const indexedRefs = allRefs
    .map((ref, origIdx) => ({ ref, origIdx }))
    .filter(({ ref }) => !isBareMetadataStub(ref));
  const evCount = indexedRefs.length;
  const { runId: metaRunId, ledgerHead: metaLedgerHead, ledgerValid: metaLedgerValid } = extractRunAndLedgerMeta(entry, allRefs);
  const revN = e.latestRevision;
  const retracted = e.retracted;
  const buttons = Array.isArray(outcomeButtons) && outcomeButtons.length ? outcomeButtons : DEFAULT_OUTCOME_BUTTONS;
  const activeSnippetExts = snippetExts instanceof Set ? snippetExts : DEFAULT_SNIPPET_EXTS;
  const activeDraftMatches = draft && String(draft.entryId || "") === String(entry.id || "");
  const effectiveDraftOutcome = activeDraftMatches && draft.outcome ? String(draft.outcome).toLowerCase() : e.outcome;
  const effectiveDraftNote = activeDraftMatches && typeof draft.note === "string" ? draft.note : e.note;
  const currentSaveStatus = String(saveStatus || "");
  const currentSaveStatusText = saveStatusLabel(currentSaveStatus);
  const cachedMeta = entry?.id ? inspectorMetaCache.get(inspectorCacheKey(entry)) : null;
  const effectiveInspectorMeta = inspectorMeta || (cachedMeta?.status === "done" ? cachedMeta.data : null);

  let bodyHtml = "";

  if (activeTab === "record") {
    const execBadge = executionOutcomeBadge(entry, retracted, e.outcome);
    const verdictBadge = practitionerVerdictBadge(e.outcome);
    const sourceText = formatCalmSource(e.truthDomain, e.origin, e.outcome);
    const devId = String(entry.device_id || "");
    const devAlias = resolveDeviceAlias(devId, entry, deviceLabelById);
    const rawDevColor = typeof devColorFor === "function" ? devColorFor(devId) : "";
    const devColor = safeDevColor(rawDevColor);
    const dirKey = String(entry.data_direction || "local").toLowerCase();
    const dir = DIRECTIONS[dirKey] || DIRECTIONS.local;
    const counterpartyAlias = entry.counterparty_device_id
      ? resolveDeviceAlias(entry.counterparty_device_id, {
        device_display_label: entry.counterparty_device_label,
      }, deviceLabelById)
      : String(entry.counterparty_device_label || "");
    const appIconHtml = (typeof safeAppIcon === "function" && (entry.app_id || entry.app_name))
      ? String(safeAppIcon(entry.app_id, entry.app_name) || "")
      : "";
    const intendedText = String(e.intended || "").trim();
    const attemptedText = String(
      entry.attempted_action
      || entry.action_label
      || entry.action_id
      || e.activity
      || "",
    ).trim();
    const sameAction = Boolean(
      intendedText
      && attemptedText
      && intendedText.toLowerCase() === attemptedText.toLowerCase(),
    );
    const errorText = String(entry.error_message || "").trim();
    const observedText = String(
      entry.observed
      || entry.actual_result
      || entry.effective_observed
      || "",
    ).trim();
    const expectedText = String(e.expectedArtifact || "").trim();
    const mediaText = String(e.mediaDescriptor || "").trim();
    const hasAnyNoteField = Boolean(observedText || expectedText || mediaText);
    const startRaw = entry.started_at || entry.recorded_at || "";
    const startFormatted = startRaw ? String(formatTs(startRaw) || startRaw) : "";
    const durFormatted = entry.duration_ms > 0 ? String(formatDur(entry.duration_ms) || "") : "";
    const phoneTimeRaw = String(entry.device_reported_at || "").trim();
    const phoneTz = String(entry.device_timezone || "").trim();
    const phoneClockSrcRaw = String(entry.device_clock_source || "").trim().toLowerCase();
    const phoneClockSrcLabel = phoneClockSrcRaw === "manual" ? "manual" : (phoneClockSrcRaw === "adb" ? "ADB" : "source not recorded");
    const rawOffsetMs = entry.device_clock_offset_ms;
    const hasPhoneOffset = rawOffsetMs !== undefined && rawOffsetMs !== null && rawOffsetMs !== "" && Number.isFinite(Number(rawOffsetMs));
    const phoneOffsetMs = hasPhoneOffset ? Number(rawOffsetMs) : 0;
    const phoneOffsetLabel = hasPhoneOffset ? formatClockOffsetLabel(phoneOffsetMs) : "";
    const hasClockDrift = hasPhoneOffset && Math.abs(phoneOffsetMs) > 5000;
    const phoneTimeFormatted = (() => {
      if (!phoneTimeRaw) return "";
      if (phoneTz) {
        try {
          const dt = new Date(phoneTimeRaw);
          if (!Number.isNaN(dt.getTime())) {
            const parts = Object.fromEntries(new Intl.DateTimeFormat("en-GB", {
              timeZone: phoneTz,
              day: "2-digit", month: "2-digit", year: "numeric",
              hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
            }).formatToParts(dt).map((p) => [p.type, p.value]));
            const hh = parts.hour === "24" ? "00" : parts.hour;
            return `${parts.day}/${parts.month}/${parts.year} ${hh}:${parts.minute}:${parts.second}`;
          }
        } catch { /* fallback below */ }
      }
      return String(formatTs(phoneTimeRaw) || phoneTimeRaw);
    })();
    const showPhoneTime = Boolean(phoneTimeRaw || phoneTz || hasPhoneOffset);
    const showDirection = Boolean(counterpartyAlias || (dirKey && dirKey !== "local"));
    const shortLedgerHead = metaLedgerHead.length > 20 ? `${metaLedgerHead.slice(0, 20)}…` : metaLedgerHead;
    const isFailedEntry = execBadge.tone === "bad" || Boolean(errorText) || e.outcome === "failed";
    const exploratoryMode = resolveExploratoryMode(entry);
    const mismatchEntry = isVersionMismatchEntry(entry);
    const obsLabelText = String(entry.observation_label || "").trim();
    const pinnedVerText = String(entry.pinned_version || entry.supported_version || "").trim();
    const observedVerText = String(entry.observed_version || entry.app_version || "").trim();
    const parentRunId = String(entry.parent_scenario_run_id || "").trim();
    const remExcId = String(entry.remembered_exception_id || "").trim();
    const failBannerText = errorText
      || (retracted && e.retractionReason ? `Marked invalid: ${e.retractionReason}` : "")
      || `${attemptedText || intendedText || "Check"} failed${startFormatted ? ` at ${startFormatted}` : ""}`;

    // Find first inline screenshot artefact for quick editorial preview in Summary
    let inlineShotHtml = "";
    for (const { ref, origIdx } of indexedRefs) {
      const k = String(ref?.kind || ref?.type || "").toLowerCase();
      const rPath = String(ref?.path || ref?.file_path || "");
      const rUrlClean = cleanCaptureUrl(String(ref?.url || "").trim());
      const isImg = k === "screenshot" || k === "image" || IMAGE_EXT_RE.test(rPath) || IMAGE_EXT_RE.test(rUrlClean);
      if (!isImg) continue;
      const safePath = Boolean(rPath && !isRejectedScheme(rPath));
      const shotUrl = safePath ? resolveSafeThumbUrl(rPath, safeCaptureUrl) : (rUrlClean || "");
      if (!shotUrl) continue;
      inlineShotHtml = `
        <section class="ov-kv-section ov-insp-shot-sec">
          <div class="ov-kv-section-head">
            <span class="ov-kv-section-title">Screenshot</span>
            <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-j-ev-chip data-j-entry-id="${esc(entry.id)}" data-j-ev-index="${origIdx}">Open viewer</button>
          </div>
          <button type="button" class="ov-ev-thumb-btn ov-insp-shot-frame" data-j-ev-chip data-j-entry-id="${esc(entry.id)}" data-j-ev-index="${origIdx}" title="Click to open screenshot in full viewer">
            <img src="${esc(shotUrl)}" alt="Entry screenshot preview" loading="lazy">
          </button>
        </section>
      `;
      break;
    }

    bodyHtml = `
      ${isFailedEntry ? `
        <div class="ov-insp-fail-banner" role="alert">
          <span class="ov-insp-fail-body">
            <span class="ov-insp-fail-icon" aria-hidden="true">✕</span>
            <span class="ov-insp-fail-text">${esc(failBannerText)}</span>
          </span>
          ${mismatchEntry ? `<button type="button" class="ov-btn ov-btn-xs ov-insp-mismatch-btn" data-ov-review-mismatch="${esc(entry.scenario_run_id || "")}" data-ov-review-mismatch-entry="${esc(entry.id)}">Review mismatch</button>` : ""}
        </div>
      ` : ""}
      <section class="ov-kv-section">
        <div class="ov-kv-row">
          <span class="ov-kv-key">Outcome</span>
          <span class="ov-kv-val">
            <span class="ov-kv-inline" style="flex-wrap:wrap;">
              <span class="ov-pill puma-ep-badge is-${esc(execBadge.tone)}" data-epistemic="${esc(execBadge.epistemic)}" data-ov-exec-outcome>${esc(execBadge.label)}</span>
              ${exploratoryMode ? `<span class="ov-pill is-warn" data-ov-exploratory-badge="${esc(exploratoryMode)}" title="Executed under an explicit exploratory version approval">Exploratory${exploratoryMode === "exploratory_remembered" ? " · remembered" : " · once"}</span>` : ""}
              ${entry.exit_code !== null && entry.exit_code !== undefined ? `<span class="ov-kv-muted puma-num">exit ${esc(entry.exit_code)}</span>` : ""}
            </span>
            ${retracted && e.retractionReason ? `<div class="ov-insp-error-text">Reason: ${esc(e.retractionReason)}</div>` : ""}
          </span>
        </div>
        <div class="ov-kv-row">
          <span class="ov-kv-key">Verdict</span>
          <span class="ov-kv-val">
            <span class="ov-kv-inline">
              <span class="ov-pill puma-ep-badge is-${esc(verdictBadge.tone)}" data-epistemic="${esc(verdictBadge.epistemic)}" data-ov-verdict-badge>${esc(verdictBadge.label)}</span>
              ${sourceText ? `<span class="ov-kv-muted" title="Source">${esc(sourceText)}</span>` : ""}
            </span>
          </span>
        </div>
        <div class="ov-kv-row">
          <span class="ov-kv-key">Phone</span>
          <span class="ov-kv-val">
            <span class="ov-insp-dev-row">
              <span class="ov-insp-dev-title">
                <span class="ov-dev-dot" style="background:${esc(devColor)};" aria-hidden="true"></span>
                <strong class="ov-insp-dev-alias">${devAlias ? esc(devAlias) : renderNull("unknown device", esc)}</strong>
              </span>
              ${devId ? `<button type="button" class="ov-btn ov-btn-ghost ov-btn-xs ov-insp-alias-btn" data-ov-edit-alias="${esc(devId)}" title="Rename device alias" aria-label="Rename device alias">${PENCIL_ICON_SVG} Rename</button>` : ""}
              ${entry.device_epoch_id ? `<span class="ov-kv-muted ov-insp-dev-meta" title="Phone state before wipe or reset">Phone baseline</span>` : ""}
            </span>
          </span>
        </div>
        <div class="ov-kv-row">
          <span class="ov-kv-key">App</span>
          <span class="ov-kv-val">
            <span class="ov-kv-inline ov-insp-app-row">
              ${appIconHtml ? `<span class="ov-insp-app-icon" aria-hidden="true">${appIconHtml}</span>` : ""}
              <span>${entry.app_name || entry.app_id ? `${esc(entry.app_name || entry.app_id)}${entry.app_version ? ` v${esc(entry.app_version)}` : ""}` : renderNull("no app", esc)}</span>
            </span>
          </span>
        </div>
        ${(exploratoryMode || obsLabelText || (pinnedVerText && observedVerText && pinnedVerText !== observedVerText)) ? `
        <div class="ov-kv-row">
          <span class="ov-kv-key">Version decision</span>
          <span class="ov-kv-val" style="display:flex;flex-direction:column;gap:3px;">
            <span style="display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap;">
              ${(pinnedVerText || observedVerText) ? `<span>Pinned <code>${esc(pinnedVerText || "—")}</code> vs observed <code>${esc(observedVerText || "—")}</code></span>` : ""}
              ${entry.is_os_derived ? `<span class="ov-pill is-slate">OS-derived</span>` : ""}
            </span>
            ${obsLabelText ? `<span class="ov-kv-muted" style="font-size:11.5px;">${esc(obsLabelText)}</span>` : ""}
            ${remExcId ? `<span class="ov-kv-muted ov-hash-mono" style="font-size:11px;" title="${esc(remExcId)}">Exception: ${esc(remExcId.slice(0, 16))}${remExcId.length > 16 ? "…" : ""}</span>` : ""}
          </span>
        </div>` : ""}
        ${showDirection ? `
        <div class="ov-kv-row">
          <span class="ov-kv-key">Direction</span>
          <span class="ov-kv-val">
            <span class="ov-kv-inline">
              <span class="ov-kv-dir">${esc(dir.arrow)} ${esc(dir.label)}</span>
              ${counterpartyAlias ? `<span class="ov-kv-muted">→ ${esc(counterpartyAlias)}</span>` : ""}
            </span>
          </span>
        </div>` : ""}
        <div class="ov-kv-row">
          <span class="ov-kv-key">Date &amp; time (Journal)</span>
          <span class="ov-kv-val is-ts"${startRaw ? ` title="${esc(startRaw)}"` : ""}>${startFormatted ? (() => {
            const sp = startFormatted.indexOf(" ");
            const parts = sp > 0
              ? [startFormatted.slice(0, sp), startFormatted.slice(sp + 1)]
              : [startFormatted];
            return `${parts.map((pt) => `<span class="ov-ts-part">${esc(pt)}</span>`).join("")}${durFormatted ? `<span class="ov-ts-part ov-kv-muted">(${esc(durFormatted)})</span>` : ""}`;
          })() : renderNull("none recorded", esc)}</span>
        </div>
        ${showPhoneTime ? `
        <div class="ov-kv-row">
          <span class="ov-kv-key">Phone date &amp; time</span>
          <span class="ov-kv-val is-ts"${phoneTimeRaw ? ` title="${esc(phoneTimeRaw)} (${esc(phoneClockSrcLabel)})"` : ""}>
            ${phoneTimeFormatted ? `<span class="ov-ts-part">${esc(phoneTimeFormatted)}</span>` : ""}
            ${phoneTz ? `<span class="ov-ts-part ov-kv-muted">${esc(phoneTz)}</span>` : ""}
            <span class="ov-ts-part ov-kv-muted">(${esc(phoneClockSrcLabel)})</span>
            ${hasPhoneOffset ? (hasClockDrift
              ? `<span class="ov-ts-part" style="font-family:var(--ov-font-sans);font-size:11.5px;font-weight:600;color:var(--ov-warn);" title="Phone clock differs from host clock by ${esc(phoneOffsetLabel)} (${esc(phoneClockSrcLabel)})">Clock drift ${esc(phoneOffsetLabel)}</span>`
              : `<span class="ov-ts-part ov-kv-muted" title="Phone clock offset relative to host clock (${esc(phoneClockSrcLabel)})">offset ${esc(phoneOffsetLabel)}</span>`) : ""}
          </span>
        </div>` : ""}
        ${entry.execution_host_id || entry.correlation_id ? `
        <div class="ov-kv-row">
          <span class="ov-kv-key">Execution host</span>
          <span class="ov-kv-val">
            <span class="ov-pill${entry.execution_host_id && entry.execution_host_id !== "local" ? " is-accent" : ""}">${esc(entry.execution_host_id === "local" ? "Local controller" : (entry.execution_host_id ? `Remote · ${entry.execution_host_id}` : "Local"))}</span>
            ${entry.device_platform ? ` <span class="ov-kv-muted">${esc(entry.device_platform === "ios" ? "iOS" : (entry.device_platform === "android" ? "Android" : entry.device_platform))}</span>` : ""}
            ${entry.source_monotonic_seq !== null && entry.source_monotonic_seq !== undefined ? ` <span class="ov-kv-muted puma-num">seq ${esc(entry.source_monotonic_seq)}</span>` : ""}
          </span>
        </div>` : ""}
        ${entry.correlation_id ? `
        <div class="ov-kv-row">
          <span class="ov-kv-key">Correlation ID</span>
          <span class="ov-kv-val is-mono">${esc(entry.correlation_id)}</span>
        </div>` : ""}
        ${entry.source_occurred_at || entry.controller_received_at ? `
        <div class="ov-kv-row">
          <span class="ov-kv-key">Source / receipt</span>
          <span class="ov-kv-val is-ts" style="display:flex;flex-direction:column;align-items:flex-start;gap:2px;min-width:0;max-width:100%;white-space:normal;overflow-wrap:anywhere;">
            ${entry.source_occurred_at ? `<span class="ov-ts-part" style="white-space:normal;overflow-wrap:anywhere;">${esc(entry.execution_host_id === "local" ? "Local" : "Node")}: ${esc(entry.source_occurred_at)}</span>` : ""}
            ${entry.controller_received_at ? `<span class="ov-ts-part ov-kv-muted" style="white-space:normal;overflow-wrap:anywhere;">Controller: ${esc(entry.controller_received_at)}</span>` : ""}
            ${entry.clock_offset_ms !== null && entry.clock_offset_ms !== undefined ? `<span class="ov-ts-part ov-kv-muted" style="white-space:normal;">offset ${esc(entry.clock_offset_ms)} ms${entry.clock_uncertainty_ms !== null && entry.clock_uncertainty_ms !== undefined ? ` ±${esc(entry.clock_uncertainty_ms)} ms` : ""}</span>` : (entry.clock_uncertainty_ms !== null && entry.clock_uncertainty_ms !== undefined ? `<span class="ov-ts-part ov-kv-muted" style="white-space:normal;">±${esc(entry.clock_uncertainty_ms)} ms</span>` : "")}
          </span>
        </div>` : ""}
        ${sameAction || !intendedText || !attemptedText ? `
        <div class="ov-kv-row">
          <span class="ov-kv-key">Action</span>
          <span class="ov-kv-val">${(attemptedText || intendedText) ? esc(attemptedText || intendedText) : renderNull("none recorded", esc)}</span>
        </div>` : `
        <div class="ov-kv-row">
          <span class="ov-kv-key">Intended</span>
          <span class="ov-kv-val">${esc(intendedText)}</span>
        </div>
        <div class="ov-kv-row">
          <span class="ov-kv-key">Attempted</span>
          <span class="ov-kv-val">${esc(attemptedText)}</span>
        </div>`}
        ${errorText ? `
        <div class="ov-kv-row">
          <span class="ov-kv-key">Error</span>
          <span class="ov-kv-val is-error">${esc(errorText)}</span>
        </div>` : ""}
        <div class="ov-kv-row">
          <span class="ov-kv-key">Session</span>
          <span class="ov-kv-val">${e.sessionId ? `<button type="button" class="ov-pill is-clickable is-accent" data-ov-filter-session="${esc(e.sessionId)}" title="${esc(e.sessionName || e.sessionId)}">${esc(e.sessionName || e.sessionId)}</button>` : `<span class="ov-kv-muted">Not in a session</span>`}</span>
        </div>
        ${entry.scenario_run_id ? `
        <div class="ov-kv-row">
          <span class="ov-kv-key">Run</span>
          <span class="ov-kv-val">
            <span class="ov-kv-inline" style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;min-width:0;max-width:100%;">
              <button type="button" class="ov-pill is-clickable" data-ov-filter-run="${esc(entry.scenario_run_id)}" title="${esc(entry.scenario_name || entry.scenario_run_id)}">${esc(entry.scenario_name || entry.scenario_run_id)}</button>
            </span>
            <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;margin-top:6px;">
              ${mismatchEntry ? `<button type="button" class="ov-btn ov-btn-xs" style="font-family:var(--ov-font-sans);border-color:var(--puma-warn-border);color:var(--puma-warn);" data-ov-review-mismatch="${esc(entry.scenario_run_id)}" data-ov-review-mismatch-entry="${esc(entry.id)}" title="Review version mismatch and choose safe retry scope">Review mismatch</button>` : ""}
              <button type="button" class="ov-btn ov-btn-xs" style="font-family:var(--ov-font-sans);" data-ov-dup-run="${esc(entry.scenario_run_id)}" title="Duplicate this run into Build">Duplicate to Build</button>
              <button type="button" class="ov-btn ov-btn-xs" style="font-family:var(--ov-font-sans);" data-ov-run-logs="${esc(entry.scenario_run_id)}" title="Open runner logs for this run">Runner logs</button>
              <button type="button" class="ov-btn ov-btn-xs" style="font-family:var(--ov-font-sans);" data-ov-copy-summary="${esc(entry.id)}" title="Copy entry summary to clipboard">Copy summary</button>
            </div>
          </span>
        </div>` : ""}
        ${parentRunId ? `
        <div class="ov-kv-row">
          <span class="ov-kv-key">Linked prior run</span>
          <span class="ov-kv-val">
            <button type="button" class="ov-pill is-clickable" data-ov-filter-run="${esc(parentRunId)}" title="Filter Journal to prior attempt">${esc(parentRunId)}</button>
          </span>
        </div>` : ""}
        ${metaRunId ? `
        <div class="ov-kv-row">
          <span class="ov-kv-key">Run ID</span>
          <span class="ov-kv-val ov-hash-mono" style="font-family:var(--ov-font-mono);font-size:11.5px;" title="${esc(metaRunId)}">${esc(metaRunId)}</span>
        </div>` : ""}
        ${metaLedgerHead ? `
        <div class="ov-kv-row">
          <span class="ov-kv-key">Ledger head</span>
          <span class="ov-kv-val">
            <span class="ov-hash-mono" style="font-family:var(--ov-font-mono);font-size:11.5px;" title="${esc(metaLedgerHead)}">${esc(shortLedgerHead)}</span>
            ${metaLedgerValid === true ? `<span class="ov-pill is-good" style="margin-left:5px;">Valid</span>` : (metaLedgerValid === false ? `<span class="ov-pill is-bad" style="margin-left:5px;">Invalid</span>` : "")}
          </span>
        </div>` : ""}
        ${hasAnyNoteField ? `
          ${observedText ? `
          <div class="ov-kv-row">
            <span class="ov-kv-key">Observed</span>
            <span class="ov-kv-val">${esc(observedText)}</span>
          </div>` : ""}
          ${expectedText ? `
          <div class="ov-kv-row">
            <span class="ov-kv-key">Expected artefact</span>
            <span class="ov-kv-val">${esc(expectedText)}</span>
          </div>` : ""}
          ${mediaText ? `
          <div class="ov-kv-row">
            <span class="ov-kv-key">Media note</span>
            <span class="ov-kv-val">${esc(mediaText)}</span>
          </div>` : ""}
        ` : `
        <div class="ov-kv-row ov-kv-row-add">
          <button type="button" class="ov-insp-inline-add" data-ov-action="open-amend" title="Add observation or media note"${retracted ? " disabled" : ""}>+ Add observation / media note</button>
        </div>`}
      </section>
      ${inlineShotHtml}
      <div data-ov-int-prov-slot="1">${renderInterventionProvenanceHtml({ entry, enrichedMeta: effectiveInspectorMeta, entriesById, eff, esc })}</div>
      <div data-ov-prov-slot="1">${renderProvenanceSectionHtml({ entry, enrichedMeta: effectiveInspectorMeta, esc, formatTs })}</div>
    `;
  } else if (activeTab === "evidence") {
    const attachBtnHtml = `<div class="ov-ev-toolbar"><button type="button" class="ov-insp-inline-add" data-ov-action="open-amend" title="Attach file"${retracted ? " disabled" : ""}>+ Attach file…</button></div>`;
    bodyHtml = indexedRefs.length ? `${attachBtnHtml}${indexedRefs.map(({ ref, origIdx }, displayIdx) => {
      const kind = String(ref?.kind || ref?.type || "file").toLowerCase();
      const rPath = String(ref?.path || ref?.file_path || "");
      const rUrl = String(ref?.url || "").trim();
      const rUrlClean = cleanCaptureUrl(rUrl);
      const expectedSha = String(ref?.sha256 || ref?.expected_sha256 || "");
      const isGtl = kind === "gtl" || /\.gtl$/i.test(rPath || rUrlClean) || /gtl/i.test(String(ref?.label || ""));
      const isTextCaptureUrl = Boolean(
        rUrlClean && (
          isGtl
          || kind === "log"
          || kind === "ui_hierarchy"
          || /\.(log|txt|xml|json|jsonl|csv|gtl)$/i.test(rUrlClean)
        )
      );
      const isImg = kind === "screenshot" || IMAGE_EXT_RE.test(rPath) || IMAGE_EXT_RE.test(rUrlClean);
      const safeFilePath = Boolean(rPath && !isRejectedScheme(rPath));
      const shotUrl = isImg
        ? (safeFilePath ? resolveSafeThumbUrl(rPath, safeCaptureUrl) : (rUrlClean || ""))
        : "";
      const snippetTarget = safeFilePath ? rPath : (isTextCaptureUrl ? rUrlClean : "");
      const vRes = safeFilePath ? lookupMapOrObject(verifyCache, rPath) : null;
      const sRes = snippetTarget ? lookupMapOrObject(snippetCache, snippetTarget) : null;
      const isSnip = Boolean(safeFilePath && activeSnippetExts.has(fileExt(rPath)));
      const canPreviewInline = Boolean(snippetTarget && (isSnip || isGtl || isTextCaptureUrl));
      const isLoadingSnip = Boolean(snippetTarget && hasInSetOrMap(snippetLoading, snippetTarget));
      if (isGtl && canPreviewInline && !sRes && !isLoadingSnip && typeof onAutoLoadSnippet === "function") {
        autoLoadQueue.push(snippetTarget);
      }
      const cardTitleSuffix = safeFilePath
        ? ` · ${esc(fileBasename(rPath))}`
        : (ref?.label ? ` · ${esc(String(ref.label))}` : "");
      let snippetHtml = "";
      if (sRes) {
        if (sRes.ok && sRes.is_empty) {
          snippetHtml = `
            <div class="ov-gtl-empty-callout" role="note" style="padding:8px 10px;border-radius:var(--ov-radius-sm,7px);border:1px solid var(--puma-warn-border,#d9b06a);background:var(--puma-warn-pill-bg,#fdf5e6);color:var(--puma-warn,#7a4a06);font-family:var(--ov-font-sans,system-ui,sans-serif);font-size:12px;">
              <div style="font-weight:600;">${esc(sRes.empty_reason || "This log file is empty (0 bytes).")}</div>
              ${renderDiagnosticFallbackHtml(sRes.diagnostic_fallback, esc)}
            </div>
          `;
        } else if (sRes.ok) {
          const metaParts = [];
          if (sRes.line_count !== undefined && sRes.line_count !== null) {
            const lc = Number(sRes.line_count);
            metaParts.push(`${lc} ${lc === 1 ? "line" : "lines"}`);
          }
          if (sRes.byte_size !== undefined && sRes.byte_size !== null) {
            metaParts.push(`${sRes.byte_size} bytes`);
          }
          if (sRes.truncated) metaParts.push("truncated");
          snippetHtml = `
            <div class="ov-gtl-snippet-box" data-ov-snippet-box="1" style="display:flex;flex-direction:column;gap:4px;">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;font-family:var(--ov-font-sans,system-ui,sans-serif);font-size:11px;color:var(--ov-text-muted,#9aa3af);">
                <span>${esc(metaParts.join(" · ") || "Inline preview")}</span>
                <button type="button" class="ov-btn ov-btn-xs" data-ov-copy-snippet="1" title="Copy inline log preview">Copy</button>
              </div>
              <pre class="ov-json-pre ov-gtl-pre" style="font-family:var(--ov-font-mono);max-height:300px;white-space:pre-wrap;">${esc(sRes.snippet || "")}</pre>
            </div>
          `;
        } else {
          snippetHtml = `<div class="ov-form-error">${esc(sRes.error || "Preview unavailable.")}</div>`;
        }
      }

      return `
        <div class="ov-ev-card">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap;font-family:var(--ov-font-sans);">
            <strong>${esc(isGtl ? "GTL LOG" : kind.toUpperCase())} ${displayIdx + 1}${cardTitleSuffix}</strong>
            <button type="button" class="ov-ev-chip" style="font-family:var(--ov-font-sans);" data-j-ev-chip data-j-entry-id="${esc(entry.id)}" data-j-ev-index="${origIdx}">Inspect</button>
          </div>
          ${shotUrl ? `
            <button type="button" class="ov-ev-thumb-btn" data-j-ev-chip data-j-entry-id="${esc(entry.id)}" data-j-ev-index="${origIdx}" title="Open in lightbox">
              <img src="${esc(shotUrl)}" alt="Evidence screenshot ${displayIdx + 1}" loading="lazy">
            </button>
          ` : ""}
          ${ref?.text ? `<pre class="ov-json-pre" style="font-family:var(--ov-font-mono);">${esc(String(ref.text))}</pre>` : ""}
          ${expectedSha ? `<details class="ov-ev-digest-details"><summary>Recorded file hash</summary><div class="ov-hash-mono" title="${esc(expectedSha)}" style="word-break:break-all;font-family:var(--ov-font-mono);">${esc(expectedSha)}</div></details>` : ""}
          ${(safeFilePath || canPreviewInline) ? `
            <div style="display:flex;gap:5px;flex-wrap:wrap;">
              ${safeFilePath ? `<button type="button" class="ov-btn ov-btn-xs" style="font-family:var(--ov-font-sans);" data-ov-verify-path="${esc(rPath)}" data-ov-verify-sha="${esc(expectedSha)}">Verify SHA-256</button>` : ""}
              ${canPreviewInline ? `<button type="button" class="ov-btn ov-btn-xs" style="font-family:var(--ov-font-sans);" data-ov-snippet-path="${esc(snippetTarget)}">${isLoadingSnip ? "Loading…" : (isGtl ? "View GTL inline" : "Preview inline")}</button>` : ""}
            </div>
          ` : (rPath ? `<div class="ov-form-error">Blocked unsupported evidence file path.</div>` : "")}
          ${vRes ? `
            <div class="ov-hash-mono" style="font-family:var(--ov-font-mono);">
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
          ${snippetHtml}
        </div>
      `;
    }).join("")}` : `<div class="ov-empty-state">No evidence files attached to this entry.${retracted ? "" : `<div style="margin-top:8px;"><button type="button" class="ov-insp-inline-add" data-ov-action="open-amend">+ Attach file…</button></div>`}</div>`;
  } else if (activeTab === "values") {
    const params = e.params;
    const keys = Object.keys(params);
    const intProvValues = extractInterventionProvenance(entry, effectiveInspectorMeta);
    const prettyJson = JSON.stringify({
      id: e.displayId,
      entry_id: entry.id,
      revision_n: revN,
      device_id: entry.device_id,
      app_id: entry.app_id,
      app_version: entry.app_version,
      version_decision_mode: entry.version_decision_mode || "",
      observation_label: entry.observation_label || "",
      is_os_derived: Boolean(entry.is_os_derived),
      remembered_exception_id: entry.remembered_exception_id || "",
      parent_scenario_run_id: entry.parent_scenario_run_id || "",
      exploratory_exception_scope: entry.exploratory_exception_scope || "",
      data_direction: entry.data_direction,
      ...(intProvValues ? { intervention: intProvValues } : {}),
      parameters: params,
    }, null, 2);

    bodyHtml = `
      <section class="ov-kv-section">
        <div class="ov-kv-section-head">
          <span class="ov-kv-section-title">Current parameters</span>
        </div>
        ${(() => {
          const filteredKeys = keys.filter((k) => k !== "version_decision_mode" && k !== "exploratory_exception_scope");
          return filteredKeys.length ? filteredKeys.map((k) => {
            const valHtml = formatInspectorParamValue(params[k], esc);
            const displayKey = formatDetailKeyLabel(k);
            return `<div class="ov-kv-row"><span class="ov-kv-key" title="${esc(k)}">${esc(displayKey)}</span><span class="ov-kv-val">${valHtml}</span></div>`;
          }).join("") : `<div class="ov-kv-row"><span class="ov-kv-val">${renderNull("no parameters", esc)}</span></div>`;
        })()}
      </section>
      <section class="ov-kv-section">
        <div class="ov-kv-section-head">
          <span class="ov-kv-section-title">Decision &amp; provenance fields</span>
        </div>
        <div class="ov-kv-row"><span class="ov-kv-key" title="version_decision_mode">${esc(formatDetailKeyLabel("version_decision_mode"))}</span><span class="ov-kv-val">${entry.version_decision_mode ? esc(entry.version_decision_mode) : renderNull("standard", esc)}</span></div>
        <div class="ov-kv-row"><span class="ov-kv-key" title="exploratory_exception_scope">${esc(formatDetailKeyLabel("exploratory_exception_scope"))}</span><span class="ov-kv-val">${entry.exploratory_exception_scope ? esc(entry.exploratory_exception_scope) : renderNull("none", esc)}</span></div>
      </section>
      <section class="ov-kv-section" data-ov-value-viewer="1">
        <div class="ov-kv-section-head">
          <span class="ov-kv-section-title">Read-only JSON data</span>
          <span style="display:inline-flex;align-items:center;gap:5px;">
            <button type="button" class="ov-btn ov-btn-xs" data-ov-pretty-json="1" aria-pressed="true" title="Toggle formatted or compact JSON">Pretty JSON</button>
            <button type="button" class="ov-btn ov-btn-xs" data-ov-copy-json="1" title="Copy JSON payload">Copy</button>
          </span>
        </div>
        <pre class="ov-json-pre" id="ov-insp-json" data-ov-json-mode="pretty">${esc(prettyJson)}</pre>
      </section>
    `;
  } else if (activeTab === "lineage") {
    const derived = Array.isArray(entry.derived_relations) ? entry.derived_relations : [];
    const amendments = Array.isArray(entry.amendments) ? entry.amendments : [];
    const entryIdStr = String(entry.id || "");
    const seenRelKeys = new Set();
    const uniqueDerived = [];
    for (const rel of derived) {
      const k = relationDedupKey(rel, entryIdStr);
      if (seenRelKeys.has(k)) continue;
      seenRelKeys.add(k);
      uniqueDerived.push(rel);
    }
    const rawReverse = collectReverseCitations(entry, entriesById);
    const uniqueReverse = [];
    for (const cit of rawReverse) {
      const k = relationDedupKey(cit, entryIdStr);
      if (seenRelKeys.has(k)) continue;
      seenRelKeys.add(k);
      uniqueReverse.push(cit);
    }

    const rootEntryId = String(entry.root_entry_id || entry.amends_entry_id || entry.id || "");
    const supersedesId = String(entry.supersedes_entry_id || "");
    const ledgerHash = String(entry.ledger_hash || "");

    bodyHtml = `
      <section class="ov-kv-section">
        <p class="ov-insp-hint">Original entry ID stays fixed. Each edit adds a new version (v2, v3…) without erasing history.</p>
        <div class="ov-kv-row">
          <span class="ov-kv-key">Original entry</span>
          <span class="ov-kv-val ov-hash-mono">${rootEntryId ? esc(rootEntryId) : renderNull("none", esc)}</span>
        </div>
        <div class="ov-kv-row">
          <span class="ov-kv-key">Replaces version</span>
          <span class="ov-kv-val ov-hash-mono">${supersedesId ? `<button type="button" class="ov-rel-link" data-ov-jump-entry="${esc(supersedesId)}">${esc(supersedesId)}</button>` : renderNull("none", esc)}</span>
        </div>
        <div class="ov-kv-row">
          <span class="ov-kv-key">Version</span>
          <span class="ov-kv-val ov-hash-mono">v${esc(revN)}</span>
        </div>
        <div class="ov-kv-row">
          <span class="ov-kv-key">Chain hash</span>
          <span class="ov-kv-val ov-hash-mono"${ledgerHash ? ` title="${esc(ledgerHash)}"` : ""}>${ledgerHash ? esc(ledgerHash) : renderNull("none", esc)}</span>
        </div>
        ${entry.device_epoch_id ? `
        <div class="ov-kv-row">
          <span class="ov-kv-key" title="Phone state before wipe or reset">Phone baseline</span>
          <span class="ov-kv-val ov-hash-mono">${esc(String(entry.device_epoch_id))}</span>
        </div>` : ""}
        <div class="ov-kv-row">
          <span class="ov-kv-key">Session</span>
          <span class="ov-kv-val">${e.sessionId ? `<button type="button" class="ov-pill is-clickable is-accent" data-ov-filter-session="${esc(e.sessionId)}">${esc(e.sessionName || e.sessionId)}</button>` : `<span class="ov-kv-muted">Not in a session</span>`}</span>
        </div>
        <div class="ov-kv-row">
          <span class="ov-kv-key">Run</span>
          <span class="ov-kv-val">${entry.scenario_run_id ? `<button type="button" class="ov-pill is-clickable" data-ov-filter-run="${esc(entry.scenario_run_id)}">${esc(entry.scenario_name || entry.scenario_run_id)}</button>` : `<span class="ov-kv-muted">Standalone</span>`}</span>
        </div>
        ${entry.parent_scenario_run_id ? `
        <div class="ov-kv-row">
          <span class="ov-kv-key">Prior run</span>
          <span class="ov-kv-val"><button type="button" class="ov-pill is-clickable" data-ov-filter-run="${esc(entry.parent_scenario_run_id)}">${esc(entry.parent_scenario_run_id)}</button></span>
        </div>` : ""}
        ${entry.version_decision_mode ? `
        <div class="ov-kv-row">
          <span class="ov-kv-key">Decision mode</span>
          <span class="ov-kv-val">${esc(entry.version_decision_mode)}${entry.exploratory_exception_scope ? ` (${esc(entry.exploratory_exception_scope)})` : ""}</span>
        </div>` : ""}
      </section>

      <section class="ov-kv-section">
        <div class="ov-kv-section-head">
          <span class="ov-kv-section-title">Linked activities</span>
          <button type="button" class="ov-btn ov-btn-xs" data-ov-action="open-link">+ Link activity</button>
        </div>
        ${entry.clock_discrepancy ? `<div class="ov-insp-error-text" style="color:var(--ov-warn);">Clock mismatch: raw timestamps put this linked activity out of order (${esc(entry.clock_discrepancy.raw_inversion_ms ?? "")} ms). Raw UTC kept.</div>` : ""}
        ${uniqueDerived.length
          ? uniqueDerived.map((rel) => renderRelationButton({
            esc,
            rel,
            directionArrow: rel?.direction === "incoming" ? "←" : "→",
            entriesById,
            deviceLabelById,
            eff,
          })).join("")
          : `<div class="ov-kv-row"><span class="ov-kv-val">${renderNull("no linked entries", esc)}</span></div>`}
      </section>

      ${uniqueReverse.length ? `
      <section class="ov-kv-section ov-reverse-citations" data-ov-reverse-citations="1">
        <div class="ov-kv-section-head">
          <span class="ov-kv-section-title">Linked from (${uniqueReverse.length})</span>
        </div>
        ${uniqueReverse.map((cit) => renderRelationButton({
          esc,
          rel: cit,
          directionArrow: "↙",
          entriesById,
          deviceLabelById,
          eff,
        })).join("")}
      </section>` : ""}

      <section class="ov-kv-section ov-change-history">
        <div class="ov-kv-section-head">
          <span class="ov-kv-section-title">Change history</span>
        </div>
        <div class="ov-chain-item">
          <div><strong>v${Number(entry.revision_n || 1)} · Original entry</strong> <span class="ov-kv-muted">(${esc(formatEntryKind(entry.entry_kind))})</span></div>
          <div class="ov-hash-mono">${esc(entry.recorded_at || "")}</div>
          ${ledgerHash ? `<div class="ov-hash-mono" title="${esc(ledgerHash)}">SHA-256: ${esc(ledgerHash.slice(0, 20))}…</div>` : ""}
        </div>
        ${amendments.map((am) => {
          const isTomb = Boolean(am?.retracted);
          const amHash = String(am?.ledger_hash || "");
          return `
            <div class="ov-chain-item${isTomb ? " is-tombstone" : ""}">
              <div><strong>v${Number(am?.revision_n || 2)} · ${isTomb ? "Marked invalid (kept for audit)" : "Edited version"}</strong>${am?.practitioner_outcome ? ` · ${esc(practitionerVerdictBadge(am.practitioner_outcome).label)}` : ""}</div>
              ${(am?.amendment_reason || am?.retraction_reason) ? `<div>${esc(am?.amendment_reason || am?.retraction_reason || "")}</div>` : ""}
              <div class="ov-hash-mono">${esc(am?.recorded_at || "")}</div>
              ${amHash ? `<div class="ov-hash-mono" title="${esc(amHash)}">SHA-256: ${esc(amHash.slice(0, 20))}…</div>` : ""}
            </div>
          `;
        }).join("")}
      </section>
      <section class="ov-kv-section" data-ov-lifecycle-section="1" style="border-top:1px solid var(--ov-border);">
        <div class="ov-kv-section-head">
          <span class="ov-kv-section-title">Environment lifecycle chain</span>
        </div>
        <div data-ov-lifecycle-slot="1">${renderLifecycleChainHtml(resolveLifecycleEvents(entry, effectiveInspectorMeta), esc, formatTs)}</div>
      </section>
    `;
  }

  const tabs = [
    { id: "record", label: "Summary", title: "Summary and review" },
    { id: "evidence", label: `Evidence (${evCount})`, title: "Attached evidence files" },
    { id: "values", label: "Details", title: "Current parameters and JSON data" },
    { id: "lineage", label: "History", title: "Record history, versions, and linked activities" },
  ];

  const hasBuildOrigin = Boolean(
    entry?.scenario_run_id || entry?.run_id || entry?.scenario_id || entry?.node_id || entry?.step_id,
  );
  const buildHeaderBtnHtml = hasBuildOrigin ? `
    <button type="button" class="ov-btn ov-btn-xs ov-insp-build-btn" data-ov-action="jump-canvas-step" data-ov-entry="${esc(entry.id)}" data-run-id="${esc(entry.scenario_run_id || entry.run_id || "")}" data-scenario-id="${esc(entry.scenario_id || "")}" data-step-id="${esc(entry.node_id || entry.step_id || "")}" title="Show step in Build" aria-label="Show step in Build">
      <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 3H3.5A1.5 1.5 0 0 0 2 4.5v8A1.5 1.5 0 0 0 3.5 14h8a1.5 1.5 0 0 0 1.5-1.5V9"/><path d="M9.5 2H14v4.5"/><path d="M7.5 8.5 14 2"/></svg>
      <span>Build</span>
    </button>
  ` : "";

  const hasDraftNote = Boolean(String(effectiveDraftNote || "").trim());
  const notesExpanded = typeof reviewNotesExpanded === "boolean"
    ? reviewNotesExpanded
    : hasDraftNote;
  const notesToggleLabel = notesExpanded ? "Hide note" : (hasDraftNote ? "Note" : "Add note");

  const footerHtml = retracted ? "" : `
    <footer class="ov-insp-footer">
      <form class="ov-insp-review-form" id="ov-insp-review-form" data-ov-entry="${esc(entry.id)}">
        <div class="ov-insp-footer-head">
          <div class="ov-insp-footer-title-group">
            <span class="ov-insp-footer-label">Practitioner review</span>
            <span class="ov-insp-save-status" data-ov-insp-save-status="1" data-status="${esc(currentSaveStatus)}"${currentSaveStatusText ? "" : " hidden"}>${esc(currentSaveStatusText)}</span>
          </div>
          <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs ov-insp-notes-toggle${hasDraftNote ? " has-note" : ""}" data-ov-action="toggle-review-notes" aria-expanded="${notesExpanded ? "true" : "false"}" aria-controls="ov-insp-review-notes-wrap">${hasDraftNote && !notesExpanded ? `<span class="ov-insp-note-dot" aria-hidden="true"></span>` : ""}${esc(notesToggleLabel)}</button>
        </div>
        <div class="ov-insp-footer-controls">
          <div class="ov-rev-actions ov-insp-verdict-seg" role="group" aria-label="Review verdict">
            ${buttons.map((b) => `<button type="button" class="ov-act-btn" data-ov-insp-out="${esc(b.key)}" data-tone="${esc(b.tone)}" aria-pressed="${effectiveDraftOutcome === b.key ? "true" : "false"}">${esc(b.label)}</button>`).join("")}
          </div>
          <div class="ov-insp-footer-btns">
            <button type="submit" class="ov-btn ov-btn-xs">Save</button>
            <button type="button" class="ov-btn ov-btn-primary ov-btn-xs" data-ov-action="insp-save-exit">Save &amp; exit</button>
          </div>
        </div>
        <input type="hidden" name="outcome" id="ov-insp-out-val" value="${esc(effectiveDraftOutcome)}">
        <div class="ov-insp-review-notes-wrap" id="ov-insp-review-notes-wrap" data-ov-review-notes-wrap="1"${notesExpanded ? "" : " hidden"}>
          <textarea class="ov-textarea ov-insp-review-note" name="note" rows="2" maxlength="4000" placeholder="Review notes…">${esc(effectiveDraftNote)}</textarea>
        </div>
      </form>
    </footer>
  `;

  const html = `
    <div class="ov-insp-head">
      <span class="ov-insp-id puma-num">
        <span>${esc(e.displayId)}</span>
        <span class="ov-pill is-violet" title="Version ${revN} of this entry">v${revN}</span>
      </span>
      <div class="ov-insp-head-actions">
        ${buildHeaderBtnHtml}
        <div class="ov-insp-stepper" role="group" aria-label="Step between entries">
          <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs ov-insp-step-btn" data-ov-action="insp-prev" aria-label="Previous entry" title="Previous entry (k)">‹</button>
          <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs ov-insp-step-btn" data-ov-action="insp-next" aria-label="Next entry" title="Next entry (j)">›</button>
        </div>
        <div class="ov-insp-more-wrap">
          <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs ov-insp-more-btn" data-ov-action="toggle-insp-more" aria-haspopup="menu" aria-expanded="${moreOpen ? "true" : "false"}" aria-label="More entry actions" title="More entry actions">⋯</button>
          <div class="ov-insp-more-menu" role="menu"${moreOpen ? "" : " hidden"}>
            <button type="button" class="ov-insp-more-item" role="menuitem" data-ov-action="open-bind-single" title="Link this entry to a recording session"${retracted ? " disabled" : ""}>Add to session…</button>
            <button type="button" class="ov-insp-more-item" role="menuitem" data-ov-copy-summary="${esc(entry.id)}" title="Copy entry summary to clipboard">Copy summary</button>
            ${entry.scenario_run_id ? `<button type="button" class="ov-insp-more-item" role="menuitem" data-ov-dup-run="${esc(entry.scenario_run_id)}" title="Duplicate this run into Build">Duplicate to Build</button>` : ""}
            ${entry.scenario_run_id ? `<button type="button" class="ov-insp-more-item" role="menuitem" data-ov-run-logs="${esc(entry.scenario_run_id)}" title="Open runner logs for this run">Runner logs</button>` : ""}
            <button type="button" class="ov-insp-more-item" role="menuitem" data-ov-action="open-amend" title="Save an updated version while keeping the original"${retracted ? " disabled" : ""}>Edit…</button>
            <button type="button" class="ov-insp-more-item is-danger" role="menuitem" data-ov-action="open-retract" title="Mark this entry invalid while keeping it for audit"${retracted ? " disabled" : ""}>Mark invalid…</button>
          </div>
        </div>
        <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-action="toggle-inspector" title="Close (\\)" aria-label="Close inspector">×</button>
      </div>
    </div>
    <div class="ov-insp-tabs" role="tablist" aria-label="Inspector sections">
      ${tabs.map((t) => {
        const selected = activeTab === t.id;
        return `<button type="button" class="ov-insp-tab" role="tab" id="ov-insp-tab-${t.id}" aria-controls="ov-insp-panel" data-ov-insp-tab="${t.id}" aria-selected="${selected ? "true" : "false"}" tabindex="${selected ? "0" : "-1"}" title="${esc(t.title)}">${esc(t.label)}</button>`;
      }).join("")}
    </div>
    <div class="ov-insp-body" role="tabpanel" id="ov-insp-panel" aria-labelledby="ov-insp-tab-${activeTab}">${bodyHtml}</div>
    ${footerHtml}
  `;

  if (el) {
    el.innerHTML = html;
    bindInspectorDelegatedEvents(el);
    if (!disableLazyEnrich && !inspectorMeta) {
      maybeLazyEnrichInspector(el, entry, esc, formatTs);
    }
    if (autoLoadQueue.length && typeof onAutoLoadSnippet === "function") {
      for (const target of autoLoadQueue) {
        onAutoLoadSnippet(target);
      }
    }
  }
  return html;
}
