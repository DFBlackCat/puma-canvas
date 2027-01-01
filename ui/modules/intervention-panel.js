/**
 * Operation INTERVENTION - Focal Recovery Panel for PUMA Canvas 0.9.0-rc.7.
 * Calm technology: appears only when a scenario run reaches awaiting_intervention.
 * Pure ESM, British English, Sanzo Wada 179 single-CTA discipline.
 */

import { esc } from "/modules/text.js";

const OPERATOR_STORAGE_KEY = "puma_intervention_operator";

const DECISION_TABS = [
  { id: "retry_step", label: "Retry step" },
  { id: "assisted_execute", label: "Assisted retry" },
  { id: "manual_substitute", label: "Manual substitution" },
  { id: "skip_with_dependents", label: "Skip step & dependents" },
  { id: "stop_run", label: "Stop run", danger: true },
];

const DECISION_SUCCESS_LABELS = {
  retry_step: "Retry step",
  assisted_execute: "Assisted retry",
  manual_substitute: "Manual substitution",
  skip_with_dependents: "Skip step and dependents",
  stop_run: "Stop run",
  best_effort_skipped: "Best-effort skipped",
};

const REJECTED_SCHEME_RE = /^[a-z][a-z0-9+.-]*:/i;
const WINDOWS_DRIVE_RE = /^[a-z]:[\\/]/i;

export function isRunAwaitingIntervention(run) {
  if (!run || typeof run !== "object") return false;
  const st = String(run.state || "").trim().toLowerCase();
  const runSt = String(run.run_state || "").trim().toLowerCase();
  return st === "awaiting_intervention" || runSt === "awaiting_intervention" || Boolean(run.pending_intervention);
}

export function isRunActiveOrPaused(run) {
  if (!run || typeof run !== "object") return false;
  const st = String(run.state || "").trim().toLowerCase();
  return st === "running" || st === "cancelling" || isRunAwaitingIntervention(run);
}

export function classifyFailureMode(intervention) {
  const cat = String(intervention?.failure_category || "").trim().toLowerCase();
  if (intervention?.uncertain_physical_effect === true || cat === "uncertain_physical_effect") {
    return {
      kind: "uncertain",
      badgeLabel: "Uncertain physical effect",
      badgeClass: "ic-int-badge-uncertain",
      summaryLead: "The physical effect on the phone could not be established. Inspect the handset before deciding how to proceed.",
    };
  }
  if (intervention?.fast_missing_element === true || /missing_element|not_found|selector|no_such_element/.test(cat)) {
    return {
      kind: "fast_missing",
      badgeLabel: "Fast missing-element failure",
      badgeClass: "ic-int-badge-fast",
      summaryLead: "The step stopped quickly because an expected element was not found on screen.",
    };
  }
  if (/stall|timeout|long_running|hung/.test(cat)) {
    return {
      kind: "stall",
      badgeLabel: "Long-running stall",
      badgeClass: "ic-int-badge-stall",
      summaryLead: "The step did not finish within the expected time.",
    };
  }
  return {
    kind: "failure",
    badgeLabel: "Step failure",
    badgeClass: "ic-int-badge-fast",
    summaryLead: "The step stopped and requires an operator decision before the run continues.",
  };
}

export function sanitizeScreenshotUrl(rawPath) {
  const s = String(rawPath || "").trim();
  if (!s) return "";
  if (s.startsWith("//") || s.includes("..")) return "";
  if (s.startsWith("/api/")) return s;
  if (REJECTED_SCHEME_RE.test(s) && !WINDOWS_DRIVE_RE.test(s)) return "";
  return `/api/journal/evidence-file?path=${encodeURIComponent(s)}`;
}

export function createDecisionToken() {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  const partA = Date.now().toString(36);
  const partB = Math.random().toString(36).slice(2, 12);
  return `int-${partA}-${partB}`;
}

function isEditableTarget(target) {
  if (!target || typeof target !== "object") return false;
  const tag = String(target.tagName || "").toUpperCase();
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
  if (target.isContentEditable) return true;
  return false;
}

function loadStoredOperator() {
  try {
    return String(window.localStorage?.getItem(OPERATOR_STORAGE_KEY) || "").trim();
  } catch {
    return "";
  }
}

function saveStoredOperator(name) {
  const clean = String(name || "").trim();
  if (!clean) return;
  try {
    window.localStorage?.setItem(OPERATOR_STORAGE_KEY, clean);
  } catch { /* ignore storage errors */ }
}

function formatDurationMs(ms) {
  const n = Number(ms);
  if (!Number.isFinite(n) || n < 0) return "Not recorded";
  if (n < 1000) return `${Math.round(n)} ms`;
  return `${(n / 1000).toFixed(2)} s`;
}

function isDecisionAllowed(intObj, decision) {
  const allowed = Array.isArray(intObj?.allowed_decisions) ? intObj.allowed_decisions : null;
  if (allowed && allowed.length && !allowed.includes(decision)) return false;
  if (decision === "retry_step" || decision === "assisted_execute") {
    if (intObj?.uncertain_physical_effect === true) return false;
  }
  if (decision === "retry_step") {
    if (String(intObj?.retry_blocked_reason || "").trim()) return false;
    const maxR = intObj?.max_retries;
    const curR = Number(intObj?.retry_count || 0);
    if (maxR !== null && maxR !== undefined && Number.isFinite(Number(maxR)) && curR >= Number(maxR)) {
      return false;
    }
  }
  return true;
}

function retryBlockedExplanation(intObj, decision = "retry_step") {
  if (intObj?.uncertain_physical_effect === true) {
    return "Retry and assisted retry are disabled because the physical effect on the phone is uncertain. Inspect the phone and choose Manual substitution, Skip step & dependents, or Stop run.";
  }
  if (decision === "retry_step") {
    const explicit = String(intObj?.retry_blocked_reason || "").trim();
    if (explicit) return explicit;
    const maxR = intObj?.max_retries;
    const curR = Number(intObj?.retry_count || 0);
    if (maxR !== null && maxR !== undefined && Number.isFinite(Number(maxR)) && curR >= Number(maxR)) {
      return `Retry limit reached (${curR} of ${Number(maxR)} retries used). Choose Assisted retry, Manual substitution, Skip step & dependents, or Stop run.`;
    }
  }
  return "This option is not permitted for the current failure state.";
}

function chooseDefaultTab(intObj) {
  if (isDecisionAllowed(intObj, "retry_step")) return "retry_step";
  if (isDecisionAllowed(intObj, "assisted_execute")) return "assisted_execute";
  if (isDecisionAllowed(intObj, "manual_substitute")) return "manual_substitute";
  if (isDecisionAllowed(intObj, "skip_with_dependents")) return "skip_with_dependents";
  return "stop_run";
}

function buildInitialOverrides(intObj) {
  const specs = Array.isArray(intObj?.parameter_specs) ? intObj.parameter_specs : [];
  const out = {};
  for (const spec of specs) {
    if (!spec || !spec.name) continue;
    out[spec.name] = spec.current_value === null || spec.current_value === undefined ? "" : String(spec.current_value);
  }
  return out;
}

function parseOverridePayload(intObj, rawOverrides) {
  const specs = Array.isArray(intObj?.parameter_specs) ? intObj.parameter_specs : [];
  const out = {};
  const changes = [];
  for (const spec of specs) {
    if (!spec || !spec.name) continue;
    const raw = Object.prototype.hasOwnProperty.call(rawOverrides, spec.name) ? rawOverrides[spec.name] : "";
    const curStr = spec.current_value === null || spec.current_value === undefined ? "" : String(spec.current_value);
    const nextStr = String(raw ?? "");
    if (nextStr === curStr) continue;
    const typ = String(spec.type || "string").toLowerCase();
    let typedVal = nextStr;
    if (typ === "number" || typ === "int" || typ === "integer" || typ === "float") {
      if (nextStr.trim() === "") {
        if (spec.required) continue;
        typedVal = null;
      } else {
        const num = Number(nextStr);
        if (!Number.isFinite(num)) {
          return { error: `Parameter "${spec.label || spec.name}" must be a valid number.` };
        }
        typedVal = (typ === "int" || typ === "integer") ? Math.trunc(num) : num;
      }
    } else if (typ === "boolean" || typ === "bool") {
      typedVal = nextStr === "true";
    }
    out[spec.name] = typedVal;
    const sensitive = spec.sensitive === true;
    changes.push({
      name: spec.name,
      label: spec.label || spec.name,
      before: sensitive ? (curStr === "" ? "(empty)" : "(redacted)") : (curStr === "" ? "(empty)" : curStr),
      after: sensitive ? (nextStr === "" ? "(empty)" : "(redacted)") : (nextStr === "" ? "(empty)" : String(typedVal)),
    });
  }
  return { overrides: out, changes, error: "" };
}

export function createInterventionPanel({
  $,
  state,
  api,
  playSound = null,
  renderCanvas = null,
  startRunPolling = null,
  toast = null,
  onDecisionApplied = null,
} = {}) {
  let activeIntervention = null;
  let activeInterventionId = "";
  let activeRunId = "";
  let minimised = false;
  let selectedTab = "retry_step";
  let assistedStep = "edit";
  let screenshotExpanded = false;
  let submitting = false;
  let errorMessage = "";
  let decisionToken = "";
  let boundRoot = null;
  let keydownHandler = null;
  let draft = createFreshDraft(null);

  function createFreshDraft(intObj) {
    return {
      operator: loadStoredOperator(),
      note: "",
      screenReadyConfirmed: false,
      previewConfirmed: false,
      overrides: buildInitialOverrides(intObj),
      manualOutcome: "observed",
      evidenceRef: "",
      acknowledgedOperatorReported: false,
      blastConfirmed: false,
      stopConfirmed: false,
    };
  }

  function getRoot() {
    return typeof $ === "function" ? $("#intervention-panel-root") : document.getElementById("intervention-panel-root");
  }

  function announce(message) {
    const clean = String(message || "").trim();
    if (!clean) return;
    const region = typeof $ === "function"
      ? $("#intervention-live-announcer")
      : document.getElementById("intervention-live-announcer");
    if (!region) return;
    region.textContent = "";
    window.setTimeout(() => {
      if (region.isConnected) region.textContent = clean;
    }, 30);
  }

  function renderDiagnosisHtml(intObj, modeInfo) {
    const headline = String(intObj.headline || `${intObj.app_name || intObj.app_id || "Application"} stopped on ${intObj.node_label || intObj.node_id || "step"}.`).trim();
    const explanation = String(intObj.plain_explanation || modeInfo.summaryLead).trim();
    const prog = intObj.progress || {};
    const completed = Math.max(0, Number(prog.completed_count ?? prog.completed ?? 0));
    const remaining = Math.max(0, Number(prog.remaining_count ?? prog.pending ?? 0));
    const failed = Math.max(0, Number(prog.failed_count ?? prog.failed ?? 0));
    const total = Math.max(1, Number(prog.total || (completed + remaining + (failed > 0 ? 0 : 1))));
    const pct = Math.min(100, Math.round((completed / total) * 100));
    const shotUrl = sanitizeScreenshotUrl(intObj.screenshot_path);
    const tech = intObj.technical_details || {};
    const actionDisplay = [intObj.app_id || tech.app_id, intObj.action_id || tech.action_id].filter(Boolean).join(" / ") || "Not recorded";

    return `
      <section class="ic-int-diagnosis${modeInfo.kind === "uncertain" ? " is-uncertain" : ""}" aria-label="Failure diagnosis">
        <div class="ic-int-diag-top">
          <div class="ic-int-diag-copy">
            <div class="ic-int-eyebrow-row">
              <span class="ic-int-badge ${esc(modeInfo.badgeClass)}">${esc(modeInfo.badgeLabel)}</span>
              ${Number.isFinite(Number(intObj.attempt_number)) ? `<span class="ic-int-badge">Attempt ${Number(intObj.attempt_number)}${intObj.max_retries != null ? ` · retries ${Number(intObj.retry_count || 0)}/${Number(intObj.max_retries)}` : ""}</span>` : ""}
            </div>
            <p class="ic-int-explanation">${esc(explanation)}</p>
            <div class="ic-int-progress-strip" data-ic-int-progress="1">
              <div class="ic-int-progress-bar" aria-hidden="true"><div class="ic-int-progress-fill" style="width:${pct}%"></div></div>
              <span>${completed} completed · ${remaining} remaining${failed ? ` · ${failed} failed` : ""}</span>
            </div>
          </div>
          ${shotUrl ? `
            <div class="ic-int-shot-card">
              <button type="button" class="ic-int-shot-btn" data-int-action="toggle-shot" aria-expanded="${screenshotExpanded ? "true" : "false"}" title="${screenshotExpanded ? "Shrink screenshot" : "Enlarge failure screenshot"}">
                <img class="ic-int-shot-img${screenshotExpanded ? " is-expanded" : ""}" src="${esc(shotUrl)}" alt="Screen captured when the step stopped">
              </button>
              <span class="ic-int-shot-caption">${screenshotExpanded ? "Click to shrink" : "Click to inspect screen"}</span>
            </div>
          ` : ""}
        </div>
        <details class="ic-int-tech-details">
          <summary>Inspect technical diagnostics</summary>
          <div class="ic-int-tech-grid">
            <div class="ic-int-tech-kv"><span class="ic-int-tech-k">Node ID</span><span class="ic-int-tech-v">${esc(intObj.node_id || "Not recorded")}</span></div>
            <div class="ic-int-tech-kv"><span class="ic-int-tech-k">Action</span><span class="ic-int-tech-v">${esc(actionDisplay)}</span></div>
            <div class="ic-int-tech-kv"><span class="ic-int-tech-k">Execution stage</span><span class="ic-int-tech-v">${esc(tech.execution_stage || "Not recorded")}</span></div>
            <div class="ic-int-tech-kv"><span class="ic-int-tech-k">Exit code</span><span class="ic-int-tech-v">${tech.exit_code !== null && tech.exit_code !== undefined ? esc(String(tech.exit_code)) : "Not recorded"}</span></div>
            <div class="ic-int-tech-kv"><span class="ic-int-tech-k">Duration</span><span class="ic-int-tech-v">${esc(formatDurationMs(tech.duration_ms))}</span></div>
            <div class="ic-int-tech-kv"><span class="ic-int-tech-k">Failure category</span><span class="ic-int-tech-v">${esc(intObj.failure_category || "Not recorded")}</span></div>
          </div>
          ${intObj.selector_hint ? `<pre class="ic-int-tech-pre">Selector hint: ${esc(intObj.selector_hint)}</pre>` : ""}
          ${tech.error ? `<pre class="ic-int-tech-pre">${esc(tech.error)}</pre>` : ""}
          ${(tech.raw_outcome || tech.outcome) ? `<pre class="ic-int-tech-pre">Raw outcome: ${esc(typeof (tech.raw_outcome || tech.outcome) === "string" ? (tech.raw_outcome || tech.outcome) : JSON.stringify(tech.raw_outcome || tech.outcome, null, 2))}</pre>` : ""}
        </details>
      </section>
    `;
  }

  function renderOperatorAndNoteHtml({ noteLabel = "Note (optional)", notePlaceholder = "Record brief rationale for the Journal audit log", operatorRequired = false } = {}) {
    return `
      <div class="ic-int-form-grid">
        <div class="ic-int-field">
          <label for="ic-int-operator">Operator name or initials${operatorRequired ? " (required)" : ""}</label>
          <input id="ic-int-operator" type="text" maxlength="80" autocomplete="name" data-int-field="operator" value="${esc(draft.operator)}" placeholder="Initials or name"${operatorRequired ? " required" : ""}>
        </div>
        <div class="ic-int-field">
          <label for="ic-int-note">${esc(noteLabel)}</label>
          <input id="ic-int-note" type="text" maxlength="600" data-int-field="note" value="${esc(draft.note)}" placeholder="${esc(notePlaceholder)}">
        </div>
      </div>
    `;
  }

  function renderRetryPaneHtml(intObj) {
    const allowed = isDecisionAllowed(intObj, "retry_step");
    if (!allowed) {
      const assistedAllowed = isDecisionAllowed(intObj, "assisted_execute");
      const disabledLabel = intObj?.uncertain_physical_effect === true ? "Retry unavailable" : "Retry limit reached";
      return `
        <div class="ic-int-pane" role="tabpanel" id="ic-int-pane-retry_step" aria-labelledby="ic-int-tab-retry_step">
          <div class="ic-int-notice ic-int-notice-blocked" role="status">${esc(retryBlockedExplanation(intObj))}</div>
          <div class="ic-int-actions">
            <button type="button" class="ic-int-btn" data-int-submit="retry_step" disabled>${esc(disabledLabel)}</button>
            <div class="ic-int-actions-right">
              ${assistedAllowed ? `<button type="button" class="ic-int-btn ic-int-btn-primary" data-int-switch-tab="assisted_execute">Switch to Assisted retry</button>` : ""}
              <button type="button" class="ic-int-btn" data-int-switch-tab="manual_substitute">Switch to Manual substitution</button>
              <button type="button" class="ic-int-btn" data-int-switch-tab="skip_with_dependents">Preview skip impact</button>
            </div>
          </div>
        </div>
      `;
    }
    return `
      <div class="ic-int-pane" role="tabpanel" id="ic-int-pane-retry_step" aria-labelledby="ic-int-tab-retry_step">
        <p class="ic-int-pane-lead">Run this step again with the original inputs. Use this when a transient screen prompt or timing delay caused the miss.</p>
        ${renderOperatorAndNoteHtml({ notePlaceholder: "Reason for retrying this step" })}
        <div class="ic-int-actions">
          <span class="ic-int-field-hint">Single-use token guards against duplicate dispatch.</span>
          <div class="ic-int-actions-right">
            <button type="button" class="ic-int-btn" data-int-action="minimise">Minimise</button>
            <button type="button" class="ic-int-btn ic-int-btn-primary" data-int-submit="retry_step"${submitting ? " disabled" : ""}>${submitting ? "Submitting..." : "Retry step"}</button>
          </div>
        </div>
      </div>
    `;
  }

  function renderAssistedPaneHtml(intObj) {
    const allowed = isDecisionAllowed(intObj, "assisted_execute");
    if (!allowed) {
      return `
        <div class="ic-int-pane" role="tabpanel" id="ic-int-pane-assisted_execute" aria-labelledby="ic-int-tab-assisted_execute">
          <div class="ic-int-notice ic-int-notice-blocked" role="status">${esc(retryBlockedExplanation(intObj, "assisted_execute"))}</div>
          <div class="ic-int-actions">
            <div class="ic-int-actions-right">
              <button type="button" class="ic-int-btn" data-int-switch-tab="manual_substitute">Switch to Manual substitution</button>
            </div>
          </div>
        </div>
      `;
    }
    const specs = Array.isArray(intObj.parameter_specs) ? intObj.parameter_specs : [];
    const parsed = parseOverridePayload(intObj, draft.overrides);

    if (assistedStep === "preview") {
      const changes = parsed.changes || [];
      const canSubmit = !submitting && draft.previewConfirmed && Boolean(draft.operator.trim()) && Boolean(draft.note.trim());
      return `
        <div class="ic-int-pane" role="tabpanel" id="ic-int-pane-assisted_execute" aria-labelledby="ic-int-tab-assisted_execute">
          <div class="ic-int-preview-box">
            <h4>Step 2 of 2: Review assisted retry preview</h4>
            <p class="ic-int-pane-lead">Verify the exact changes below before authorising Canvas to re-run this step as an assisted recovery.</p>
            <div>
              <strong>Proposed input adjustments:</strong>
              ${changes.length
                ? `<ul class="ic-int-diff-list">${changes.map((c) => `<li><strong>${esc(c.label)}</strong>: <code>${esc(c.before)}</code> to <code>${esc(c.after)}</code></li>`).join("")}</ul>`
                : `<div class="ic-int-field-hint">No input value changes. Retrying with current inputs after screen check.</div>`}
            </div>
            <div class="ic-int-field-hint">
              <strong>Screen ready confirmed:</strong> ${draft.screenReadyConfirmed ? "Yes" : "No"} ·
              <strong>Operator:</strong> ${esc(draft.operator.trim() || "Required below")}
              ${draft.note.trim() ? ` · <strong>Note:</strong> ${esc(draft.note.trim())}` : ""}
            </div>
          </div>
          ${!draft.operator.trim() ? renderOperatorAndNoteHtml({ operatorRequired: true, noteLabel: "Rationale note", notePlaceholder: "Explain what you changed on screen or in inputs" }) : ""}
          <label class="ic-int-check-row">
            <input type="checkbox" data-int-check="previewConfirmed"${draft.previewConfirmed ? " checked" : ""}>
            <span>Preview confirmed. I have checked the proposed adjustments and approve running this assisted retry.</span>
          </label>
          <div class="ic-int-actions">
            <button type="button" class="ic-int-btn" data-int-assisted-step="edit"${submitting ? " disabled" : ""}>Back to edit</button>
            <div class="ic-int-actions-right">
              <button type="button" class="ic-int-btn ic-int-btn-primary" data-int-submit="assisted_execute"${canSubmit ? "" : " disabled"}>${submitting ? "Submitting..." : "Approve assisted retry"}</button>
            </div>
          </div>
        </div>
      `;
    }

    const paramFieldsHtml = specs.length
      ? `<div class="ic-int-form-grid">${specs.map((spec) => {
          const val = Object.prototype.hasOwnProperty.call(draft.overrides, spec.name)
            ? draft.overrides[spec.name]
            : (spec.current_value ?? "");
          const inputId = `ic-int-param-${String(spec.name).replace(/[^a-zA-Z0-9_-]/g, "_")}`;
          const typ = String(spec.type || "string").toLowerCase();
          let controlHtml = "";
          if (Array.isArray(spec.choices) && spec.choices.length) {
            controlHtml = `<select id="${esc(inputId)}" data-int-override="${esc(spec.name)}">${spec.choices.map((ch) => {
              const chVal = typeof ch === "object" && ch !== null ? String(ch.value ?? "") : String(ch);
              const chLbl = typeof ch === "object" && ch !== null ? String(ch.label ?? ch.value ?? "") : String(ch);
              return `<option value="${esc(chVal)}"${chVal === String(val) ? " selected" : ""}>${esc(chLbl)}</option>`;
            }).join("")}</select>`;
          } else if (typ === "boolean" || typ === "bool") {
            const bStr = String(val).toLowerCase() === "true" ? "true" : "false";
            controlHtml = `<select id="${esc(inputId)}" data-int-override="${esc(spec.name)}"><option value="true"${bStr === "true" ? " selected" : ""}>true</option><option value="false"${bStr === "false" ? " selected" : ""}>false</option></select>`;
          } else if (typ === "number" || typ === "int" || typ === "integer" || typ === "float") {
            controlHtml = `<input id="${esc(inputId)}" type="number" step="${typ === "float" || typ === "number" ? "any" : "1"}" data-int-override="${esc(spec.name)}" value="${esc(String(val))}">`;
          } else if (spec.sensitive === true) {
            controlHtml = `<input id="${esc(inputId)}" type="password" autocomplete="off" data-int-override="${esc(spec.name)}" value="${esc(String(val))}">`;
          } else {
            controlHtml = `<input id="${esc(inputId)}" type="text" data-int-override="${esc(spec.name)}" value="${esc(String(val))}">`;
          }
          const origDisplay = spec.sensitive === true && spec.current_value ? "(redacted)" : (spec.current_value === null || spec.current_value === undefined || spec.current_value === "" ? "(empty)" : String(spec.current_value));
          return `
            <div class="ic-int-field">
              <label for="${esc(inputId)}">${esc(spec.label || spec.name)}</label>
              ${controlHtml}
              <span class="ic-int-field-hint">Original: ${esc(origDisplay)}</span>
            </div>
          `;
        }).join("")}</div>`
      : `<div class="ic-int-notice">This step exposes no editable parameters. Confirm below once any pop-up or screen obstruction has been dismissed on the phone.</div>`;

    return `
      <div class="ic-int-pane" role="tabpanel" id="ic-int-pane-assisted_execute" aria-labelledby="ic-int-tab-assisted_execute">
        <p class="ic-int-pane-lead">Step 1 of 2: Adjust step inputs or confirm that the phone screen is ready after clearing a prompt, then review the preview before execution.</p>
        ${paramFieldsHtml}
        <label class="ic-int-check-row">
          <input type="checkbox" data-int-check="screenReadyConfirmed"${draft.screenReadyConfirmed ? " checked" : ""}>
          <span>Screen is ready on the phone (any blocking prompt or dialog has been dismissed).</span>
        </label>
        ${renderOperatorAndNoteHtml({ operatorRequired: true, noteLabel: "Rationale note (required)", notePlaceholder: "Describe the adjustment or pop-up dismissed" })}
        <div class="ic-int-actions">
          <span class="ic-int-field-hint">Recorded as Assisted recovery in the Journal.</span>
          <div class="ic-int-actions-right">
            <button type="button" class="ic-int-btn" data-int-action="minimise">Minimise</button>
            <button type="button" class="ic-int-btn ic-int-btn-primary" data-int-assisted-step="preview">Review preview</button>
          </div>
        </div>
      </div>
    `;
  }

  function renderManualPaneHtml() {
    const canSubmit = !submitting && Boolean(draft.operator.trim()) && Boolean(draft.note.trim()) && draft.acknowledgedOperatorReported;
    return `
      <div class="ic-int-pane" role="tabpanel" id="ic-int-pane-manual_substitute" aria-labelledby="ic-int-tab-manual_substitute">
        <div class="ic-int-epistemic-banner" role="note">
          <strong>Operator-reported epistemic notice</strong>
          Recorded as operator-reported manual activity. Canvas did not run or independently verify this step.
        </div>
        <div class="ic-int-form-grid">
          <div class="ic-int-field">
            <label for="ic-int-operator">Operator name or initials (required)</label>
            <input id="ic-int-operator" type="text" maxlength="80" autocomplete="name" data-int-field="operator" value="${esc(draft.operator)}" placeholder="Initials or name" required>
          </div>
          <div class="ic-int-field">
            <label for="ic-int-manual-outcome">Reported outcome</label>
            <select id="ic-int-manual-outcome" data-int-field="manualOutcome">
              <option value="observed"${draft.manualOutcome === "observed" ? " selected" : ""}>Observed (performed on phone)</option>
              <option value="unresolved"${draft.manualOutcome === "unresolved" ? " selected" : ""}>Unresolved (could not complete)</option>
            </select>
          </div>
        </div>
        <div class="ic-int-field">
          <label for="ic-int-note">Activity note (required)</label>
          <textarea id="ic-int-note" maxlength="1000" data-int-field="note" placeholder="Describe what you performed and observed on the phone">${esc(draft.note)}</textarea>
        </div>
        <div class="ic-int-field">
          <label for="ic-int-evidence-ref">Evidence reference (optional)</label>
          <input id="ic-int-evidence-ref" type="text" maxlength="260" data-int-field="evidenceRef" value="${esc(draft.evidenceRef)}" placeholder="Photo filename, case reference, or artefact label">
        </div>
        <label class="ic-int-check-row">
          <input type="checkbox" data-int-check="acknowledgedOperatorReported"${draft.acknowledgedOperatorReported ? " checked" : ""}>
          <span>I acknowledge this step will be recorded as operator-reported manual activity and was not independently verified by Canvas.</span>
        </label>
        <div class="ic-int-actions">
          <span class="ic-int-field-hint">Downstream steps may proceed if outcome is Observed.</span>
          <div class="ic-int-actions-right">
            <button type="button" class="ic-int-btn" data-int-action="minimise">Minimise</button>
            <button type="button" class="ic-int-btn ic-int-btn-primary" data-int-submit="manual_substitute"${canSubmit ? "" : " disabled"}>${submitting ? "Submitting..." : "Record manual substitution"}</button>
          </div>
        </div>
      </div>
    `;
  }

  function renderSkipPaneHtml(intObj) {
    const br = intObj.blast_radius || {};
    const depNodes = Array.isArray(br.dependent_nodes) ? br.dependent_nodes : [];
    const unaffectedNodes = Array.isArray(br.unaffected_pending_nodes) ? br.unaffected_pending_nodes : [];
    const canSubmit = !submitting && draft.blastConfirmed;

    return `
      <div class="ic-int-pane" role="tabpanel" id="ic-int-pane-skip_with_dependents" aria-labelledby="ic-int-tab-skip_with_dependents">
        <p class="ic-int-pane-lead">Skipping this step also skips every downstream dependent step. Review the exact blast radius before confirming.</p>
        <div class="ic-int-blast-grid">
          <div class="ic-int-blast-col is-affected">
            <div class="ic-int-blast-col-head">
              <span>Marked Skipped (dependency)</span>
              <span class="ic-int-badge ic-int-badge-fast">${depNodes.length} ${depNodes.length === 1 ? "step" : "steps"}</span>
            </div>
            ${depNodes.length
              ? `<ul class="ic-int-blast-list">${depNodes.map((n) => `
                  <li class="ic-int-blast-item">
                    <strong>${esc(n.label || n.node_id || "Dependent step")}</strong>
                    <span class="ic-int-blast-sub">${esc([n.app_id, n.action_id, n.edge_condition ? `edge: ${n.edge_condition}` : ""].filter(Boolean).join(" · ") || n.node_id || "")}</span>
                  </li>
                `).join("")}</ul>`
              : `<div class="ic-int-field-hint">No downstream dependent steps will be marked Skipped (dependency).</div>`}
          </div>
          <div class="ic-int-blast-col">
            <div class="ic-int-blast-col-head">
              <span>Independent steps continuing</span>
              <span class="ic-int-badge ic-int-badge-good">${unaffectedNodes.length} ${unaffectedNodes.length === 1 ? "step" : "steps"}</span>
            </div>
            ${unaffectedNodes.length
              ? `<ul class="ic-int-blast-list">${unaffectedNodes.map((n) => `
                  <li class="ic-int-blast-item">
                    <strong>${esc(n.label || n.node_id || "Sibling step")}</strong>
                    <span class="ic-int-blast-sub">${esc([n.app_id, n.action_id, n.device_id].filter(Boolean).join(" · ") || n.node_id || "")}</span>
                  </li>
                `).join("")}</ul>`
              : `<div class="ic-int-field-hint">No other independent steps remain queued in this run.</div>`}
          </div>
        </div>
        ${renderOperatorAndNoteHtml({ noteLabel: "Skip rationale", notePlaceholder: "Why this step is being skipped" })}
        <label class="ic-int-check-row">
          <input type="checkbox" data-int-check="blastConfirmed"${draft.blastConfirmed ? " checked" : ""}>
          <span>I confirm skipping this step${depNodes.length ? ` and marking ${depNodes.length} dependent ${depNodes.length === 1 ? "step" : "steps"} as Skipped (dependency)` : ""}.</span>
        </label>
        <div class="ic-int-actions">
          <span class="ic-int-field-hint">Skipped steps are recorded distinctly from failed steps.</span>
          <div class="ic-int-actions-right">
            <button type="button" class="ic-int-btn" data-int-action="minimise">Minimise</button>
            <button type="button" class="ic-int-btn ic-int-btn-primary" data-int-submit="skip_with_dependents"${canSubmit ? "" : " disabled"}>${submitting ? "Submitting..." : "Confirm skip & continue"}</button>
          </div>
        </div>
      </div>
    `;
  }

  function renderStopPaneHtml() {
    const canSubmit = !submitting && draft.stopConfirmed;
    return `
      <div class="ic-int-pane" role="tabpanel" id="ic-int-pane-stop_run" aria-labelledby="ic-int-tab-stop_run">
        <div class="ic-int-notice ic-int-notice-blocked" role="status">
          Stopping ends the scenario run immediately. Completed steps remain preserved in the Journal; unstarted steps will not run.
        </div>
        ${renderOperatorAndNoteHtml({ noteLabel: "Stop reason (optional)", notePlaceholder: "Why the run is being stopped" })}
        <label class="ic-int-check-row">
          <input type="checkbox" data-int-check="stopConfirmed"${draft.stopConfirmed ? " checked" : ""}>
          <span>I confirm stopping this scenario run now.</span>
        </label>
        <div class="ic-int-actions">
          <span class="ic-int-field-hint">This action cannot be undone for the current run.</span>
          <div class="ic-int-actions-right">
            <button type="button" class="ic-int-btn" data-int-action="minimise">Minimise</button>
            <button type="button" class="ic-int-btn ic-int-btn-danger" data-int-submit="stop_run"${canSubmit ? "" : " disabled"}>${submitting ? "Stopping..." : "Stop run"}</button>
          </div>
        </div>
      </div>
    `;
  }

  function renderActivePaneHtml(intObj) {
    if (selectedTab === "retry_step") return renderRetryPaneHtml(intObj);
    if (selectedTab === "assisted_execute") return renderAssistedPaneHtml(intObj);
    if (selectedTab === "manual_substitute") return renderManualPaneHtml();
    if (selectedTab === "skip_with_dependents") return renderSkipPaneHtml(intObj);
    return renderStopPaneHtml();
  }

  function render({ focusHeading = false } = {}) {
    const root = getRoot();
    if (!root) return;
    bindRootEvents(root);

    if (!activeIntervention) {
      root.hidden = true;
      root.innerHTML = "";
      return;
    }

    root.hidden = false;
    const intObj = activeIntervention;
    const modeInfo = classifyFailureMode(intObj);
    const headline = String(intObj.headline || `${intObj.app_name || intObj.app_id || "Step"} requires operator intervention.`).trim();
    const techMeta = intObj.technical_details || {};
    const stepLabel = String(intObj.node_label || techMeta.node_label || intObj.node_id || "Current step");
    const rawAppId = String(intObj.app_id || techMeta.app_id || "");
    const rawDevId = String(intObj.device_id || "");
    const appFromState = rawAppId && state?.apps?.[rawAppId] ? String(state.apps[rawAppId].name || "") : "";
    const devFromState = rawDevId && Array.isArray(state?.devices)
      ? String((state.devices.find((d) => d && d.id === rawDevId) || {}).alias || "")
      : "";
    const appLabel = String(intObj.app_name || techMeta.app_name || appFromState || rawAppId);
    const devLabel = String(intObj.device_label || techMeta.device_label || devFromState || rawDevId);

    if (minimised) {
      root.innerHTML = `
        <div class="ic-int-minimised-dock${modeInfo.kind === "uncertain" ? " is-uncertain" : ""}" role="region" aria-label="Paused run awaiting intervention">
          <div class="ic-int-minimised-copy">
            <strong>Intervention required: ${esc(stepLabel)}</strong>
            <span>${esc(headline)}</span>
          </div>
          <button type="button" class="ic-int-btn ic-int-btn-primary" data-int-action="restore">Resume recovery</button>
        </div>
      `;
      return;
    }

    const metaParts = [
      `Step: ${stepLabel}`,
      appLabel ? `App: ${appLabel}` : "",
      devLabel ? `Phone: ${devLabel}` : "",
    ].filter(Boolean);

    root.innerHTML = `
      <div class="ic-int-backdrop" data-int-backdrop="1">
        <section class="ic-int-panel${modeInfo.kind === "uncertain" ? " is-uncertain" : ""}" role="dialog" aria-modal="true" aria-labelledby="ic-int-title">
          <header class="ic-int-head">
            <div class="ic-int-head-copy">
              <div class="ic-int-eyebrow-row">
                <span class="ic-int-eyebrow">Run paused · operator intervention</span>
              </div>
              <h2 id="ic-int-title" class="ic-int-title" tabindex="-1">${esc(headline)}</h2>
              <div class="ic-int-meta-line">${metaParts.map((part) => `<span>${esc(part)}</span>`).join('<span class="ic-int-meta-sep" aria-hidden="true">·</span>')}</div>
            </div>
            <div class="ic-int-head-actions">
              <button type="button" class="ic-int-btn ic-int-btn-quiet" data-int-action="minimise" title="Minimise panel without cancelling the run (Esc)">Minimise</button>
            </div>
          </header>
          <div class="ic-int-body">
            ${renderDiagnosisHtml(intObj, modeInfo)}
            <div class="ic-int-tabs" role="tablist" aria-label="Recovery paths">
              ${DECISION_TABS.map((t) => {
                const isSel = selectedTab === t.id;
                const tabAllowed = isDecisionAllowed(intObj, t.id);
                const tabCls = `ic-int-tab${t.danger ? " is-danger-tab" : ""}${!tabAllowed ? " is-disabled" : ""}`;
                const titleAttr = !tabAllowed ? ` title="${esc(retryBlockedExplanation(intObj, t.id))}"` : "";
                return `<button type="button" role="tab" id="ic-int-tab-${esc(t.id)}" class="${tabCls}" aria-selected="${isSel ? "true" : "false"}" aria-disabled="${tabAllowed ? "false" : "true"}" aria-controls="ic-int-pane-${esc(t.id)}" tabindex="${isSel ? "0" : "-1"}" data-int-tab="${esc(t.id)}"${titleAttr}>${esc(t.label)}</button>`;
              }).join("")}
            </div>
            ${errorMessage ? `<p class="ic-int-error" role="alert">${esc(errorMessage)}</p>` : ""}
            ${renderActivePaneHtml(intObj)}
          </div>
        </section>
      </div>
    `;

    if (focusHeading) {
      const heading = root.querySelector("#ic-int-title");
      heading?.focus({ preventScroll: true });
    }
  }

  function updateProgressInPlace(intObj) {
    const root = getRoot();
    if (!root || root.hidden || minimised) return;
    const progEl = root.querySelector("[data-ic-int-progress]");
    if (!progEl) return;
    const prog = intObj?.progress || {};
    const completed = Math.max(0, Number(prog.completed_count ?? prog.completed ?? 0));
    const remaining = Math.max(0, Number(prog.remaining_count ?? prog.pending ?? 0));
    const failed = Math.max(0, Number(prog.failed_count ?? prog.failed ?? 0));
    const span = progEl.querySelector("span");
    const nextText = `${completed} completed · ${remaining} remaining${failed ? ` · ${failed} failed` : ""}`;
    if (span && span.textContent !== nextText) {
      span.textContent = nextText;
    }
  }

  function syncButtonDisabledStates() {
    const root = getRoot();
    if (!root || root.hidden || minimised) return;
    const submitBtn = root.querySelector("[data-int-submit]");
    if (!submitBtn) return;
    const decision = submitBtn.getAttribute("data-int-submit");
    if (submitting) {
      submitBtn.disabled = true;
      return;
    }
    if (decision === "assisted_execute") {
      submitBtn.disabled = !(draft.previewConfirmed && Boolean(draft.operator.trim()) && Boolean(draft.note.trim()));
    } else if (decision === "manual_substitute") {
      submitBtn.disabled = !(Boolean(draft.operator.trim()) && Boolean(draft.note.trim()) && draft.acknowledgedOperatorReported);
    } else if (decision === "skip_with_dependents") {
      submitBtn.disabled = !draft.blastConfirmed;
    } else if (decision === "stop_run") {
      submitBtn.disabled = !draft.stopConfirmed;
    } else {
      submitBtn.disabled = false;
    }
  }

  async function submitDecision(decision) {
    if (submitting || !activeIntervention) return;
    const intObj = activeIntervention;
    const runId = String(intObj.scenario_run_id || activeRunId || state?.activeRun?.id || state?.activeRunId || "").trim();
    if (!runId) {
      errorMessage = "Run identifier is unavailable. Refresh the run status and try again.";
      render();
      return;
    }

    errorMessage = "";
    const operator = String(draft.operator || "").trim();
    const note = String(draft.note || "").trim();
    let inputOverrides = {};
    let confirmedBlastIds = [];
    let outcome = "";
    let evidenceRef = "";
    let previewConfirmed = false;
    let screenReadyConfirmed = false;
    let ackManual = false;

    if (decision === "assisted_execute") {
      if (!operator) {
        errorMessage = "Enter your operator name or initials before approving an assisted retry.";
        render();
        return;
      }
      if (!note) {
        errorMessage = "Enter a brief rationale note describing the adjustment or prompt dismissed.";
        assistedStep = "edit";
        render();
        return;
      }
      if (!draft.previewConfirmed) {
        errorMessage = "Confirm the assisted retry preview checkbox before proceeding.";
        render();
        return;
      }
      const parsed = parseOverridePayload(intObj, draft.overrides);
      if (parsed.error) {
        errorMessage = parsed.error;
        assistedStep = "edit";
        render();
        return;
      }
      inputOverrides = parsed.overrides;
      previewConfirmed = true;
      screenReadyConfirmed = Boolean(draft.screenReadyConfirmed);
    } else if (decision === "manual_substitute") {
      if (!operator) {
        errorMessage = "Enter your operator name or initials to record a manual substitution.";
        render();
        return;
      }
      if (!note) {
        errorMessage = "Enter an activity note describing what you performed and observed on the phone.";
        render();
        return;
      }
      if (!draft.acknowledgedOperatorReported) {
        errorMessage = "Tick the acknowledgement confirming this is operator-reported manual activity.";
        render();
        return;
      }
      outcome = draft.manualOutcome === "unresolved" ? "unresolved" : "observed";
      evidenceRef = String(draft.evidenceRef || "").trim();
      ackManual = true;
    } else if (decision === "skip_with_dependents") {
      if (!draft.blastConfirmed) {
        errorMessage = "Confirm the blast-radius summary before skipping this step.";
        render();
        return;
      }
      const deps = Array.isArray(intObj?.blast_radius?.dependent_nodes) ? intObj.blast_radius.dependent_nodes : [];
      confirmedBlastIds = deps.map((n) => String(n?.node_id || "")).filter(Boolean);
    } else if (decision === "stop_run") {
      if (!draft.stopConfirmed) {
        errorMessage = "Tick the confirmation checkbox to stop the run.";
        render();
        return;
      }
    }

    if (operator) saveStoredOperator(operator);

    submitting = true;
    render();
    announce(`Submitting recovery decision: ${DECISION_SUCCESS_LABELS[decision] || decision}.`);

    const payload = {
      intervention_id: intObj.intervention_id,
      decision_token: String(intObj.decision_token || decisionToken || ""),
      decision,
      operator,
      note,
      preview_confirmed: previewConfirmed,
      screen_ready_confirmed: screenReadyConfirmed,
      input_overrides: inputOverrides,
      outcome,
      evidence_ref: evidenceRef,
      acknowledged_operator_reported: ackManual,
      confirmed_blast_radius_node_ids: confirmedBlastIds,
    };

    try {
      const res = await api(`scenario-runs/${encodeURIComponent(runId)}/intervention/decide`, payload);
      submitting = false;
      activeIntervention = null;
      activeInterventionId = "";
      minimised = false;
      errorMessage = "";
      decisionToken = "";

      if (state?.activeRun && (!state.activeRun.id || state.activeRun.id === runId)) {
        state.activeRun.pending_intervention = null;
        if (res?.run_state) {
          state.activeRun.run_state = res.run_state;
          if (res.run_state === "cancelled" || res.run_state === "failed" || res.run_state === "completed") {
            state.activeRun.state = res.run_state;
          } else if (state.activeRun.state === "awaiting_intervention") {
            state.activeRun.state = "running";
          }
        }
      }

      render();
      const actionLabel = DECISION_SUCCESS_LABELS[decision] || decision;
      const doneMsg = decision === "stop_run"
        ? "Run stopped by operator."
        : `Recovery decision recorded: ${actionLabel}.`;
      announce(doneMsg);
      toast?.(doneMsg);
      if (decision === "stop_run") playSound?.("execution", "stop");
      else playSound?.("execution", "step");

      if (typeof onDecisionApplied === "function") {
        onDecisionApplied(res, decision, runId);
      } else {
        renderCanvas?.();
        if (decision !== "stop_run") startRunPolling?.();
      }
    } catch (err) {
      submitting = false;
      decisionToken = String(activeIntervention?.decision_token || decisionToken || "");
      errorMessage = err?.message || "Could not submit recovery decision. Check connection and try again.";
      announce(errorMessage);
      toast?.(errorMessage, true);
      render();
    }
  }

  function bindRootEvents(root) {
    if (boundRoot === root) return;
    boundRoot = root;

    root.addEventListener("input", (ev) => {
      const el = ev.target;
      if (!el || typeof el.getAttribute !== "function") return;
      const field = el.getAttribute("data-int-field");
      if (field) {
        draft[field] = String(el.value ?? "");
        if (field === "operator") saveStoredOperator(draft.operator);
        syncButtonDisabledStates();
        return;
      }
      const overrideName = el.getAttribute("data-int-override");
      if (overrideName) {
        draft.overrides[overrideName] = String(el.value ?? "");
      }
    });

    root.addEventListener("change", (ev) => {
      const el = ev.target;
      if (!el || typeof el.getAttribute !== "function") return;
      const checkKey = el.getAttribute("data-int-check");
      if (checkKey) {
        draft[checkKey] = Boolean(el.checked);
        playSound?.("ui", el.checked ? "tick" : "untick");
        syncButtonDisabledStates();
        return;
      }
      const field = el.getAttribute("data-int-field");
      if (field) {
        draft[field] = String(el.value ?? "");
        syncButtonDisabledStates();
        return;
      }
      const overrideName = el.getAttribute("data-int-override");
      if (overrideName) {
        draft.overrides[overrideName] = String(el.value ?? "");
      }
    });

    root.addEventListener("click", (ev) => {
      const target = ev.target;
      if (!target || typeof target.closest !== "function") return;

      const tabBtn = target.closest("[data-int-tab]");
      if (tabBtn) {
        const nextTab = tabBtn.getAttribute("data-int-tab");
        if (nextTab && nextTab !== selectedTab) {
          selectedTab = nextTab;
          assistedStep = "edit";
          errorMessage = "";
          render();
          root.querySelector(`#ic-int-tab-${CSS.escape(nextTab)}`)?.focus();
        }
        return;
      }

      const switchBtn = target.closest("[data-int-switch-tab]");
      if (switchBtn) {
        const nextTab = switchBtn.getAttribute("data-int-switch-tab");
        if (nextTab) {
          selectedTab = nextTab;
          assistedStep = "edit";
          errorMessage = "";
          render();
        }
        return;
      }

      const assistedStepBtn = target.closest("[data-int-assisted-step]");
      if (assistedStepBtn) {
        const step = assistedStepBtn.getAttribute("data-int-assisted-step");
        if (step === "preview") {
          const parsed = parseOverridePayload(activeIntervention, draft.overrides);
          if (parsed.error) {
            errorMessage = parsed.error;
            render();
            return;
          }
          if (!draft.operator.trim()) {
            errorMessage = "Enter your operator name or initials before reviewing the assisted retry preview.";
            render();
            return;
          }
          if (!draft.note.trim()) {
            errorMessage = "Enter a brief rationale note before reviewing the assisted retry preview.";
            render();
            return;
          }
          errorMessage = "";
          assistedStep = "preview";
          draft.previewConfirmed = false;
          render();
        } else {
          assistedStep = "edit";
          errorMessage = "";
          render();
        }
        return;
      }

      const actionBtn = target.closest("[data-int-action]");
      if (actionBtn) {
        const act = actionBtn.getAttribute("data-int-action");
        if (act === "minimise") {
          minimise();
        } else if (act === "restore") {
          restore();
        } else if (act === "toggle-shot") {
          screenshotExpanded = !screenshotExpanded;
          render();
        }
        return;
      }

      const submitBtn = target.closest("[data-int-submit]");
      if (submitBtn && !submitBtn.disabled) {
        const decision = submitBtn.getAttribute("data-int-submit");
        if (decision) void submitDecision(decision);
      }
    });

    root.addEventListener("keydown", (ev) => {
      const target = ev.target;
      if (!target || typeof target.closest !== "function") return;
      const tabBtn = target.closest('[role="tab"][data-int-tab]');
      if (!tabBtn) return;
      if (ev.key !== "ArrowRight" && ev.key !== "ArrowLeft") return;
      ev.preventDefault();
      const idx = DECISION_TABS.findIndex((t) => t.id === tabBtn.getAttribute("data-int-tab"));
      if (idx < 0) return;
      const nextIdx = ev.key === "ArrowRight"
        ? (idx + 1) % DECISION_TABS.length
        : (idx - 1 + DECISION_TABS.length) % DECISION_TABS.length;
      const nextTab = DECISION_TABS[nextIdx].id;
      selectedTab = nextTab;
      assistedStep = "edit";
      errorMessage = "";
      render();
      root.querySelector(`#ic-int-tab-${CSS.escape(nextTab)}`)?.focus();
    });

    if (!keydownHandler && typeof document !== "undefined") {
      keydownHandler = (ev) => {
        if (!activeIntervention) return;
        if (ev.key === "Escape" && !minimised) {
          ev.preventDefault();
          ev.stopPropagation();
          if (screenshotExpanded) {
            screenshotExpanded = false;
            render();
          } else {
            minimise();
          }
          return;
        }
        if (isEditableTarget(ev.target)) return;
      };
      document.addEventListener("keydown", keydownHandler, true);
    }
  }

  function minimise() {
    if (!activeIntervention || minimised) return;
    minimised = true;
    render();
    announce("Intervention panel minimised. The run remains paused until you decide.");
  }

  function restore() {
    if (!activeIntervention) return;
    minimised = false;
    render({ focusHeading: true });
  }

  function sync(runOrNull, explicitPending = null) {
    const run = runOrNull && typeof runOrNull === "object" ? runOrNull : null;
    const pending = explicitPending || run?.pending_intervention || null;
    const awaiting = Boolean(pending) || isRunAwaitingIntervention(run);

    if (!awaiting || !pending) {
      if (activeIntervention) {
        activeIntervention = null;
        activeInterventionId = "";
        minimised = false;
        submitting = false;
        errorMessage = "";
        decisionToken = "";
        render();
      }
      return;
    }

    const nextId = String(pending.intervention_id || `${run?.id || ""}:${pending.node_id || ""}:${pending.attempt_number || 1}`);
    activeRunId = String(pending.scenario_run_id || run?.id || state?.activeRunId || "");

    if (nextId === activeInterventionId && activeIntervention) {
      // Preserve live DOM and user typing focus across polling refreshes.
      activeIntervention = pending;
      if (pending.decision_token) {
        decisionToken = String(pending.decision_token);
      }
      updateProgressInPlace(pending);
      return;
    }

    // New pending intervention arrived.
    activeIntervention = pending;
    activeInterventionId = nextId;
    minimised = false;
    submitting = false;
    errorMessage = "";
    screenshotExpanded = false;
    assistedStep = "edit";
    decisionToken = String(pending.decision_token || createDecisionToken());
    draft = createFreshDraft(pending);
    selectedTab = chooseDefaultTab(pending);

    render({ focusHeading: true });
    playSound?.("execution", "review");
    const stepName = pending.node_label || pending.node_id || "current step";
    const headline = pending.headline || "Operator decision required.";
    announce(`Run paused for intervention on ${stepName}: ${headline}`);
  }

  async function open({ runId = "" } = {}) {
    if (activeIntervention) {
      restore();
      return;
    }
    const targetRunId = String(runId || state?.activeRun?.id || state?.activeRunId || "").trim();
    if (!targetRunId || typeof api !== "function") return;
    try {
      const res = await api(`scenario-runs/${encodeURIComponent(targetRunId)}/intervention`);
      if (res?.pending) {
        if (state?.activeRun && (!state.activeRun.id || state.activeRun.id === targetRunId)) {
          state.activeRun.pending_intervention = res.pending;
          if (res.run_state) state.activeRun.run_state = res.run_state;
        }
        sync(state?.activeRun || { id: targetRunId, run_state: res.run_state || "awaiting_intervention" }, res.pending);
        restore();
      }
    } catch { /* ignore if intervention already resolved */ }
  }

  function destroy() {
    if (keydownHandler && typeof document !== "undefined") {
      document.removeEventListener("keydown", keydownHandler, true);
      keydownHandler = null;
    }
    activeIntervention = null;
    activeInterventionId = "";
    const root = getRoot();
    if (root) {
      root.hidden = true;
      root.innerHTML = "";
    }
  }

  return {
    sync,
    open,
    minimise,
    restore,
    destroy,
    isOpen: () => Boolean(activeIntervention && !minimised),
    isMinimised: () => Boolean(activeIntervention && minimised),
    getActiveIntervention: () => activeIntervention,
  };
}
