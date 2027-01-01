import { manualActivity } from "/modules/manual-activity.js";
import { esc, phoneDisplayName } from "/modules/text.js";
import { renderBlueprintPlanReview, renderCleanAppVersionSection, renderRunCheckDetails } from "/modules/readiness-panel.js";
import { appLogo } from "/icons.js";
import { captureRunStatusScope, hasStrictBenchProfile, isExplicitFixtureScope, normalModeNeedsComplete, rememberRunStatusCheck } from "/modules/run-status.js";
import { renderRunPlanReview } from "/modules/run-review.js";
import { createInterventionPanel, isRunAwaitingIntervention } from "/modules/intervention-panel.js";

let _activeRunUpdateHandler = null;
let _openInterventionHandler = null;
let _minimiseInterventionHandler = null;

const EXECUTION_POLICY_STORAGE_KEY = "puma.execution_policy.v1";
const EXECUTION_POLICIES = [
  {
    id: "assisted",
    label: "Assisted",
    badge: "Default",
    help: "Pauses on failure so you can retry, adjust inputs, substitute manually, skip, or stop.",
  },
  {
    id: "strict",
    label: "Strict",
    badge: "",
    help: "Stops that phone immediately on the first failed step without pausing for recovery (hard safety stops still apply; cross-device halt runs when halt_all_phones is enabled).",
  },
  {
    id: "best_effort",
    label: "Best effort",
    badge: "",
    help: "Records non-uncertain failed steps as Best-effort skipped and continues. Version-drift consent and uncertain-effect guards remain enforced.",
  },
];

function normalizeExecutionPolicy(value) {
  const clean = String(value || "").trim().toLowerCase();
  if (clean === "strict" || clean === "assisted" || clean === "best_effort") return clean;
  return "assisted";
}

function loadExecutionPolicy() {
  try {
    return normalizeExecutionPolicy(globalThis.localStorage?.getItem(EXECUTION_POLICY_STORAGE_KEY));
  } catch {
    return "assisted";
  }
}

function saveExecutionPolicy(policy) {
  const norm = normalizeExecutionPolicy(policy);
  try {
    globalThis.localStorage?.setItem(EXECUTION_POLICY_STORAGE_KEY, norm);
  } catch { /* ignore storage errors */ }
  return norm;
}

function executionPolicyMeta(policy) {
  const norm = normalizeExecutionPolicy(policy);
  return EXECUTION_POLICIES.find((p) => p.id === norm) || EXECUTION_POLICIES[0];
}

function executionPolicyRequestFields(policy) {
  const norm = normalizeExecutionPolicy(policy);
  return {
    execution_policy: norm,
    interactive_recovery: norm === "assisted",
  };
}

function renderExecutionPolicySelectorHtml(selectedPolicy = loadExecutionPolicy(), idPrefix = "exec-policy") {
  const active = normalizeExecutionPolicy(selectedPolicy);
  const activeMeta = executionPolicyMeta(active);
  return `<fieldset class="ic-exec-policy-box" data-exec-policy-group="${esc(idPrefix)}" style="border:1px solid var(--puma-border);border-radius:var(--puma-radius-card, 6px);padding:9px 11px;margin:8px 0;background:var(--puma-bg-subtle);">
    <legend style="font-size:12px;font-weight:600;padding:0 5px;color:var(--puma-text-primary);">Execution policy</legend>
    <div class="ic-exec-policy-options" style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
      ${EXECUTION_POLICIES.map((opt) => {
        const checked = opt.id === active;
        const radioId = `${idPrefix}-${opt.id}`;
        return `<label for="${esc(radioId)}" style="display:inline-flex;align-items:center;gap:6px;padding:4px 9px;border:1px solid ${checked ? "var(--puma-border-active, var(--puma-accent))" : "var(--puma-border)"};border-radius:var(--puma-radius-badge, 4px);background:${checked ? "var(--puma-accent-soft, var(--puma-bg-surface))" : "var(--puma-bg-surface)"};color:var(--puma-text-primary);font-size:12.5px;cursor:pointer;">
          <input type="radio" id="${esc(radioId)}" name="${esc(idPrefix)}" value="${esc(opt.id)}" data-exec-policy-radio="${esc(idPrefix)}"${checked ? " checked" : ""}>
          <span><strong>${esc(opt.label)}</strong></span>
          ${opt.badge ? `<span class="ic-badge-pill" style="font-size:10.5px;border-radius:var(--puma-radius-badge, 4px);padding:1px 5px;background:var(--puma-accent-pill-bg);border:1px solid var(--puma-accent-border);color:var(--puma-accent);">${esc(opt.badge)}</span>` : ""}
        </label>`;
      }).join("")}
    </div>
    <p id="${esc(idPrefix)}-help" data-exec-policy-help="${esc(idPrefix)}" class="ic-muted" style="margin:6px 0 0;font-size:12px;line-height:1.4;">${esc(activeMeta.help)}</p>
  </fieldset>`;
}

function bindExecutionPolicySelector(container, idPrefix, onChange = null, { persistOnChange = false } = {}) {
  if (!container || typeof container.querySelectorAll !== "function") {
    return { getPolicy: () => loadExecutionPolicy() };
  }
  const radios = Array.from(container.querySelectorAll(`[data-exec-policy-radio="${CSS.escape(idPrefix)}"]`));
  const helpEl = container.querySelector(`[data-exec-policy-help="${CSS.escape(idPrefix)}"]`);
  const getPolicy = () => {
    const picked = radios.find((r) => r.checked);
    return normalizeExecutionPolicy(picked ? picked.value : loadExecutionPolicy());
  };
  const syncVisuals = () => {
    const current = getPolicy();
    const meta = executionPolicyMeta(current);
    for (const r of radios) {
      const label = r.closest("label");
      if (!label) continue;
      label.style.borderColor = r.checked ? "var(--puma-border-active, var(--puma-accent))" : "var(--puma-border)";
      label.style.background = r.checked ? "var(--puma-accent-soft, var(--puma-bg-surface))" : "var(--puma-bg-surface)";
    }
    if (helpEl) helpEl.textContent = meta.help;
  };
  for (const r of radios) {
    r.addEventListener("change", () => {
      const next = persistOnChange ? saveExecutionPolicy(r.value) : normalizeExecutionPolicy(r.value);
      syncVisuals();
      if (typeof onChange === "function") onChange(next);
    });
  }
  syncVisuals();
  return { getPolicy };
}

export function createRunControls({
  $, state, api, closeExecNodePopover, detectScenarioTargetMix, isNodeCardDirty, isScenarioDirty, playSound,
  refreshRunsSummaryBadge, renderCanvas, renderRunModeControl, renderTestStepper, saveCurrentScenario,
  scenarioDirtyFingerprint, showValidationDialog, openTestDevicePledge, openAboutModal, openNodeConfig, startRunPolling, stepObservedState, toast,
  applyLoadedScenario = null,
  syncAuthoringCheck = null,
}) {
  let lastQuickRunDiscoverAt = 0;
  let interventionPollTimer = null;
  let interventionPollRunId = "";

  function stopInterventionWatcher() {
    if (interventionPollTimer !== null) {
      clearTimeout(interventionPollTimer);
      interventionPollTimer = null;
    }
    interventionPollRunId = "";
  }

  function keepPausedRunControlsVisible(srun) {
    if (!isRunAwaitingIntervention(srun)) return;
    const enforce = () => {
      if (!isRunAwaitingIntervention(state.activeRun)) return;
      const runBtn = $("#run-btn");
      const modeBtn = $("#run-mode-btn");
      const cancelBtn = $("#cancel-btn");
      if (runBtn) runBtn.hidden = true;
      if (modeBtn) modeBtn.hidden = true;
      if (cancelBtn) {
        cancelBtn.hidden = false;
        cancelBtn.disabled = false;
        cancelBtn.textContent = "Stop";
      }
    };
    enforce();
    queueMicrotask(enforce);
  }

  const interventionPanel = createInterventionPanel({
    $,
    state,
    api,
    playSound,
    renderCanvas,
    startRunPolling,
    toast,
    onDecisionApplied: (res, decision, runId) => {
      stopInterventionWatcher();
      renderCanvas();
      if (decision !== "stop_run" && res?.run_state !== "cancelled" && res?.run_state !== "completed" && res?.run_state !== "failed") {
        if (runId && !state.activeRunId) state.activeRunId = runId;
        startRunPolling?.();
      } else {
        void refreshRunsSummaryBadge?.();
      }
    },
  });

  async function pollInterventionStatus(runId) {
    if (!runId || interventionPollRunId !== runId) return;
    if (!state.activeRun || (state.activeRun.id && state.activeRun.id !== runId)) {
      stopInterventionWatcher();
      return;
    }
    try {
      const res = await api(`scenario-runs/${encodeURIComponent(runId)}/intervention`);
      if (interventionPollRunId !== runId) return;
      if (res?.pending) {
        state.activeRun.pending_intervention = res.pending;
        if (res.run_state) state.activeRun.run_state = res.run_state;
        interventionPanel.sync(state.activeRun, res.pending);
        keepPausedRunControlsVisible(state.activeRun);
      } else {
        state.activeRun.pending_intervention = null;
        if (res?.run_state) state.activeRun.run_state = res.run_state;
        interventionPanel.sync(state.activeRun, null);
        stopInterventionWatcher();
        const latest = await api(`scenario-runs/${encodeURIComponent(runId)}`).catch(() => null);
        if (latest && (!state.activeRun?.id || state.activeRun.id === runId)) {
          state.activeRun = latest;
        }
        renderCanvas();
        if (state.activeRun && ["running", "cancelling"].includes(state.activeRun.state)) {
          startRunPolling?.();
        }
        return;
      }
    } catch {
      // Keep waiting gently while paused; transient network error should not drop the pause state.
    }
    if (interventionPollRunId === runId && isRunAwaitingIntervention(state.activeRun)) {
      interventionPollTimer = setTimeout(() => { void pollInterventionStatus(runId); }, 1500);
    }
  }

  function syncInterventionFromRun(srun) {
    if (!srun || !isRunAwaitingIntervention(srun)) {
      stopInterventionWatcher();
      interventionPanel.sync(null);
      return;
    }
    keepPausedRunControlsVisible(srun);
    const runId = String(srun.id || state.activeRunId || "").trim();
    if (srun.pending_intervention) {
      interventionPanel.sync(srun, srun.pending_intervention);
    }
    if (runId && (!srun.pending_intervention || srun.state === "awaiting_intervention")) {
      if (interventionPollRunId !== runId) {
        stopInterventionWatcher();
        interventionPollRunId = runId;
        interventionPollTimer = setTimeout(() => { void pollInterventionStatus(runId); }, srun.pending_intervention ? 1500 : 50);
      }
    }
  }

  if (typeof window !== "undefined") {
    if (_activeRunUpdateHandler) {
      window.removeEventListener("puma:active-run-updated", _activeRunUpdateHandler);
    }
    _activeRunUpdateHandler = (ev) => {
      syncInterventionFromRun(ev?.detail?.run ?? state.activeRun ?? null);
    };
    window.addEventListener("puma:active-run-updated", _activeRunUpdateHandler);

    if (_openInterventionHandler) {
      window.removeEventListener("puma:open-intervention-panel", _openInterventionHandler);
    }
    _openInterventionHandler = (ev) => {
      const detail = ev?.detail || {};
      void interventionPanel.open({ runId: detail.runId || state.activeRun?.id || state.activeRunId || "" });
    };
    window.addEventListener("puma:open-intervention-panel", _openInterventionHandler);

    if (_minimiseInterventionHandler) {
      window.removeEventListener("puma:minimise-intervention-panel", _minimiseInterventionHandler);
    }
    _minimiseInterventionHandler = () => {
      interventionPanel.minimise();
    };
    window.addEventListener("puma:minimise-intervention-panel", _minimiseInterventionHandler);
  }
  function syncCheckState(val, snapshot, exactComplete) {
    if (typeof syncAuthoringCheck !== "function") return;
    const phones = val?.layers?.operational?.devices || [];
    const readiness = val?.normal_run_readiness;
    const passed = state.config?.preview
      ? val?.logical_valid === true
      : Boolean(exactComplete && state.runMode === "complete" && !state.recActiveId &&
          val?.valid === true && val.logical_valid === true && val.operational_ready === true &&
          val.layers?.operational?.ready === true && readiness?.server_status === "ready" &&
          Array.isArray(readiness.issues) && readiness.issues.length === 0 && phones.length > 0 &&
          phones.every(d => d.origin === "physical" && d.recorded_device_kind === "physical" &&
            d.transport_qualification === "supervised_bench" && d.test_device_pledge === "recorded"));
    syncAuthoringCheck(passed ? val : null, passed ? snapshot : "");
  }
  function showAuxModal(dlg = $("#aux-dialog")) {
    if (!dlg) return;
    dlg.classList.remove("ic-dialog-wide-exec", "ic-dialog-wide-runs");
    if (!dlg.open) dlg.showModal();
  }

  function getVersionDriftInfo(val) {
    const summary = val?.normal_run_readiness?.version_drift_summary;
    const rawDecisions = Array.isArray(val?.version_decisions)
      ? val.version_decisions
      : (Array.isArray(val?.layers?.operational?.version_decisions)
          ? val.layers.operational.version_decisions
          : (Array.isArray(summary?.decisions) ? summary.decisions : []));
    if (summary && typeof summary === "object") {
      const groupedSource = Array.isArray(summary.grouped_items) && summary.grouped_items.length
        ? summary.grouped_items
        : rawDecisions;
      const groupedItems = groupedSource.filter((it) => it && it.status && it.status !== "exact_match");
      const activeRemembered = Array.isArray(summary.active_remembered_exceptions)
        ? summary.active_remembered_exceptions.filter(Boolean)
        : [];
      const blockingOther = Array.isArray(summary.blocking_other_reasons)
        ? summary.blocking_other_reasons.filter(Boolean)
        : [];
      return {
        fromSummary: true,
        status: String(summary.status || ""),
        hasDrift: Boolean(summary.has_drift),
        hasUnapprovedDrift: Boolean(summary.has_unapproved_drift),
        hasUnknownOrConflicting: Boolean(summary.has_unknown_or_conflicting),
        hasStale: Boolean(summary.has_stale),
        decisions: rawDecisions,
        groupedItems,
        exceptionEligible: Boolean(summary.exception_eligible),
        rememberEligible: Boolean(summary.remember_eligible),
        rememberIneligibleReason: String(summary.remember_ineligible_reason || ""),
        activeRemembered,
        blockingOther,
      };
    }
    // Fallback only for older mocks without version_drift_summary.
    const legacyDrift = (val?.errors || []).filter((item) =>
      item?.code === "version_drift" ||
      (String(item?.message || "").startsWith("Version drift on ") && item?.fix?.kind === "repair_commission")
    );
    const legacyRows = (val?.layers?.operational?.saved_app_versions || [])
      .filter((r) => r.comparison === "differs_from_pin")
      .map((r) => ({
        status: "known_mismatch",
        device_id: r.device_id || "",
        device_alias: r.device_alias || "",
        app_id: r.app_id || "",
        app_name: r.app || r.app_id || "",
        pinned_version: r.pinned_version || "",
        observed_version: r.recorded_version || "",
        observed_build: r.observed_build || "",
        observation_source: r.observation_source || "",
        observation_label: r.observation_label || "",
        is_os_derived: Boolean(r.is_os_derived),
        exception_eligible: true,
        remember_eligible: false,
        remember_ineligible_reason: "This check response does not provide persistent exception scope.",
        consequence: "Runs without promoting compatibility verification.",
        node_ids: [],
        action_ids: [],
        step_labels: [],
        count: 1,
      }));
    const hasLegacy = legacyDrift.length > 0 || legacyRows.length > 0 || val?.normal_run_readiness?.quick_run_drift === true;
    return {
      fromSummary: false,
      status: hasLegacy ? "known_mismatch" : "exact_match",
      hasDrift: hasLegacy,
      hasUnapprovedDrift: hasLegacy,
      hasUnknownOrConflicting: false,
      hasStale: false,
      decisions: rawDecisions,
      groupedItems: legacyRows,
      exceptionEligible: hasLegacy && val?.normal_run_readiness?.can_request_one_drift_run === true,
      rememberEligible: false,
      rememberIneligibleReason: "This check response does not provide persistent exception scope.",
      activeRemembered: [],
      blockingOther: [],
    };
  }

  function versionDecisionBadgeMeta(item) {
    if (item?.remembered_exception_active) {
      return { label: "Saved exception active", bg: "var(--puma-warn-soft)", border: "var(--puma-warn-border)", ink: "var(--puma-warn)" };
    }
    const status = String(item?.status || "").toLowerCase();
    if (status === "unknown") return { label: "Unknown — not approvable", bg: "var(--puma-bad-soft)", border: "var(--puma-bad-border)", ink: "var(--puma-bad)" };
    if (status === "stale") return { label: "Stale reading — not approvable", bg: "var(--puma-bad-soft)", border: "var(--puma-bad-border)", ink: "var(--puma-bad)" };
    if (status === "conflicting") return { label: "Conflicting readings — not approvable", bg: "var(--puma-bad-soft)", border: "var(--puma-bad-border)", ink: "var(--puma-bad)" };
    return { label: "Version mismatch", bg: "var(--puma-warn-soft)", border: "var(--puma-warn-border)", ink: "var(--puma-warn)" };
  }

  function renderVersionMismatchItemsHtml(info, opts = {}) {
    const rows = Array.isArray(info?.groupedItems) ? info.groupedItems : [];
    const maxHeight = opts.maxHeight || "200px";
    if (!rows.length) {
      return `<p class="ic-muted" style="margin:6px 0;">App version differs from the saved pin. Both versions are kept in run evidence.</p>`;
    }
    return `<div class="ic-version-mismatch-list" style="display:flex;flex-direction:column;gap:8px;max-height:${esc(maxHeight)};overflow:auto;padding-right:2px;">${rows.map((item) => {
      const badge = versionDecisionBadgeMeta(item);
      const phoneName = item.device_alias || pinPhoneLabel(item);
      const appName = item.app_name || state.apps?.[item.app_id]?.name || item.app_id || item.package_name || "App";
      const stepCount = Number(item.count || (Array.isArray(item.node_ids) ? item.node_ids.length : 1) || 1);
      const stepLabels = Array.isArray(item.step_labels) ? item.step_labels.filter(Boolean) : [];
      const stepsSummary = stepLabels.length
        ? `${stepCount} ${stepCount === 1 ? "step" : "steps"}: ${stepLabels.slice(0, 4).join(", ")}${stepLabels.length > 4 ? ` (+${stepLabels.length - 4} more)` : ""}`
        : `${stepCount} ${stepCount === 1 ? "step" : "steps"}`;
      const obsBuild = item.observed_build ? ` (${esc(item.observed_build)})` : "";
      const obsLabel = String(item.observation_label || "").trim();
      const consequence = String(item.consequence || "").trim();
      const nonApprovable = ["unknown", "stale", "conflicting"].includes(String(item.status || "").toLowerCase());
      return `<div class="ic-version-mismatch-card" style="border:1px solid ${nonApprovable ? "var(--puma-bad-border)" : "var(--puma-border)"};border-radius:8px;padding:9px 11px;background:${nonApprovable ? "var(--puma-bad-soft)" : "var(--puma-bg-elevated)"};display:flex;flex-direction:column;gap:4px;">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
          <span style="display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap;">
            <strong>${esc(appName)}</strong>
            <span class="ic-muted">· ${esc(phoneName)}</span>
            ${item.is_os_derived ? `<span class="ic-badge-pill" style="font-size:11px;">OS-derived</span>` : ""}
          </span>
          <span class="ic-badge-pill" style="background:${badge.bg};border-color:${badge.border};color:${badge.ink};font-size:11px;">${esc(badge.label)}</span>
        </div>
        <div style="font-size:12px;">Pinned <code>${esc(item.pinned_version || "unknown")}</code> vs observed <code>${esc(item.observed_version || "unknown")}</code>${obsBuild} · <span class="ic-muted">${esc(stepsSummary)}</span></div>
        ${obsLabel ? `<div class="ic-muted" style="font-size:12px;">${esc(obsLabel)}</div>` : ""}
        ${consequence ? `<div style="font-size:12px;color:${nonApprovable ? "var(--puma-bad)" : "var(--puma-text-secondary)"};">${esc(consequence)}</div>` : ""}
        ${(!nonApprovable && !item.remember_eligible && item.remember_ineligible_reason) ? `<div class="ic-muted" style="font-size:11.5px;">Cannot remember: ${esc(item.remember_ineligible_reason)}</div>` : ""}
      </div>`;
    }).join("")}</div>`;
  }

  function renderActiveRememberedExceptionsBannerHtml(info) {
    const active = Array.isArray(info?.activeRemembered) ? info.activeRemembered : [];
    if (!active.length) return "";
    return `<section class="ic-active-version-exc-banner" role="status" aria-label="Active exploratory version exception" style="border:1px solid var(--puma-warn-border);background:var(--puma-warn-soft);color:var(--puma-warn);border-radius:8px;padding:9px 11px;margin:8px 0;display:flex;flex-direction:column;gap:6px;">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
        <span style="display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap;">
          <span class="ic-badge-pill" style="background:var(--puma-bg-surface);border-color:var(--puma-warn-border);color:var(--puma-warn);font-weight:700;">Exploratory version exception active</span>
          <span style="font-size:12px;">${active.length} saved local ${active.length === 1 ? "approval applies" : "approvals apply"} to this run.</span>
        </span>
      </div>
      <details style="font-size:12px;">
        <summary style="cursor:pointer;font-weight:600;">Review active exception details</summary>
        <div style="display:flex;flex-direction:column;gap:6px;margin-top:6px;">${active.map((exc) => {
          const dev = state.devices.find((d) => d.id === exc.device_id);
          const devLabel = exc.device_alias || (dev ? runPhoneLabel(dev) : (exc.device_id ? `Phone · ID …${String(exc.device_id).slice(-6)}` : "Phone"));
          const appName = exc.app_name || state.apps?.[exc.app_id]?.name || exc.app_id || exc.package_name || "App";
          return `<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:6px 8px;border-radius:6px;background:var(--puma-bg-surface);color:var(--puma-text-primary);border:1px solid var(--puma-border);">
            <span><strong>${esc(appName)}</strong> · ${esc(devLabel)} · pinned <code>${esc(exc.pinned_version || "—")}</code> vs observed <code>${esc(exc.observed_version || "—")}</code>${exc.expires_at ? ` · expires ${esc(String(exc.expires_at).slice(0, 10))}` : ""}</span>
            <button type="button" class="ic-btn-xs" data-forget-active-exc="${esc(exc.id)}">Forget</button>
          </div>`;
        }).join("")}</div>
      </details>
    </section>`;
  }

  function bindForgetActiveExceptions(container, onForgotten) {
    if (!container || typeof container.querySelectorAll !== "function") return;
    const buttons = container.querySelectorAll("[data-forget-active-exc]");
    if (!buttons || typeof buttons[Symbol.iterator] !== "function") return;
    for (const btn of buttons) {
      btn.onclick = async () => {
        const excId = btn.dataset.forgetActiveExc || "";
        if (!excId) return;
        btn.disabled = true;
        try {
          await api(`version-exceptions/${encodeURIComponent(excId)}/forget`, { reason: "operator_forgot" });
          toast("Saved version exception forgotten.");
          state.lastValidation = null;
          if (typeof onForgotten === "function") await onForgotten();
        } catch (err) {
          toast(err?.message || "Could not forget version exception.", true);
          if (btn.isConnected) btn.disabled = false;
        }
      };
    }
  }

  function renderBlockingOtherReasonsHtml(info) {
    const others = Array.isArray(info?.blockingOther) ? info.blockingOther : [];
    if (!others.length) return "";
    return `<section class="ic-other-blockers-note" role="alert" style="border:1px solid var(--puma-bad-border);background:var(--puma-bad-soft);color:var(--puma-bad);border-radius:8px;padding:8px 10px;margin:8px 0;font-size:12px;">
      <strong>Unrelated blockers still prevent running</strong>
      <p style="margin:3px 0 4px;">A version exception never bypasses device connection, Appium, pledge, or unsupported-action blockers.</p>
      <ul style="margin:0;padding-left:18px;">${others.map((r) => `<li>${esc(typeof r === "string" ? r : (r?.message || r?.title || r?.code || "Blocking issue"))}</li>`).join("")}</ul>
    </section>`;
  }

  function renderRememberScopeDisclosureHtml(info, ttlDays = 30) {
    const eligible = (info?.groupedItems || []).filter((it) => it && it.status === "known_mismatch" && !it.remembered_exception_active && it.remember_eligible);
    if (!eligible.length) return "";
    return `<div style="border:1px solid var(--puma-border);background:var(--puma-bg-subtle);border-radius:7px;padding:8px 10px;font-size:12px;">
      <strong>Remember scope disclosure (${Number(ttlDays)} days)</strong>
      <ul style="margin:4px 0 0;padding-left:18px;">${eligible.map((it) => {
        const phoneName = it.device_alias || pinPhoneLabel(it);
        const appName = it.app_name || state.apps?.[it.app_id]?.name || it.app_id || it.package_name || "App";
        return `<li>${esc(appName)} on ${esc(phoneName)}: pinned <code>${esc(it.pinned_version || "—")}</code> vs observed <code>${esc(it.observed_version || "—")}</code>${it.observation_label ? ` (${esc(it.observation_label)})` : ""}</li>`;
      }).join("")}</ul>
      <div class="ic-muted" style="margin-top:4px;">Stored locally only. Does not carry across RC profiles, strict bench profiles, or different app/OS versions. Revoke anytime in Settings or the Run banner.</div>
    </div>`;
  }

  async function saveRememberedExceptionsForGroups(plan, info, { directLocalRun = false, ttlDays = 30 } = {}) {
    const groups = (info?.groupedItems || []).filter((it) => it && it.status === "known_mismatch" && !it.remembered_exception_active && it.remember_eligible);
    if (!groups.length) throw new Error("No eligible mismatch group can be remembered for this configuration.");
    const createdIds = [];
    for (const grp of groups) {
      const res = await api("version-exceptions", {
        scenario: plan,
        node_ids: Array.isArray(grp.node_ids) && grp.node_ids.length ? grp.node_ids : undefined,
        device_id: grp.device_id || "",
        app_id: grp.app_id || "",
        action_ids: Array.isArray(grp.action_ids) && grp.action_ids.length ? grp.action_ids : undefined,
        ttl_days: ttlDays,
        direct_local_run: directLocalRun,
      });
      if (res?.exception?.id) createdIds.push(res.exception.id);
    }
    return createdIds;
  }

  function openStepRunConfirmDialog(exploratoryFingerprint = "", checkedFingerprint = "", phones = [], planReview = "", effectsHtml = "", opts = {}) {
    if (state.config?.preview) {
      toast("Preview mode disables physical device execution (connect handsets & Appium in live mode).", true);
      return;
    }
    const { driftInfo = null, rememberedExceptionIds = [], parentScenarioRunId = "", onForgetReload = null } = opts;
    const activeIds = [...new Set([
      ...rememberedExceptionIds,
      ...((driftInfo?.activeRemembered || []).map((ex) => ex.id).filter(Boolean)),
    ])];
    const initialPolicy = loadExecutionPolicy();
    $("#aux-dialog-title").textContent = "Step through scenario on physical handset";
    $("#aux-dialog-body").innerHTML = `
      ${scopedPhoneList(phones)}
      ${planReview}
      ${driftInfo ? renderActiveRememberedExceptionsBannerHtml(driftInfo) : ""}
      <p>You choose when to dispatch each checked step. Step-through mode pauses between every step under your control; this selection is recorded as run metadata only.</p>
      ${renderExecutionPolicySelectorHtml(initialPolicy, "step-exec-policy")}
      ${effectsHtml}
      ${exploratoryFingerprint ? "<p><strong>Exploratory version mismatch:</strong> the original scenario runs once without promoting compatibility verification.</p>" : ""}
      <label class="ic-field-inline"><input type="checkbox" id="test-confirm-real"> I confirm the assigned handsets &amp; accounts are authorised and may generate real artefacts.</label>
      <div class="ic-dialog-actions">
        <button type="button" id="test-cancel-btn" class="ic-pill">Cancel</button>
        <button type="button" id="test-begin-btn" data-checked-fingerprint="${esc(checkedFingerprint)}" class="ic-pill ic-pill-run" data-exploratory-fingerprint="${esc(exploratoryFingerprint)}">Start step-through run</button>
      </div>
    `;
    const stepPolicyCtl = bindExecutionPolicySelector($("#aux-dialog-body"), "step-exec-policy", () => playSound("ui", "tick"), { persistOnChange: false });
    if (driftInfo) bindForgetActiveExceptions($("#aux-dialog-body"), onForgetReload || (() => { $("#aux-dialog").close(); void runScenario(null); }));
    const cancelBtn = $("#test-cancel-btn");
    if (cancelBtn) cancelBtn.onclick = () => $("#aux-dialog").close();
    const beginBtn = $("#test-begin-btn");
    if (beginBtn) {
      beginBtn.onclick = async (ev) => {
        ev.stopPropagation();
        const confirmed = $("#test-confirm-real")?.checked === true;
        if (!confirmed) {
          toast("Confirm the physical execution artefact notice first.", true);
          return;
        }
        if (dispatchState.pending || isScenarioDirty()) return;
        dispatchState.pending = true;
        beginBtn.disabled = true;
        try {
          const plan = structuredClone(state.scenario);
          const grant = exploratoryFingerprint ? (await api("scenarios/exploratory-authorisation", {
            scenario: plan, fingerprint: exploratoryFingerprint, mode: "step",
            confirmed_physical_artifacts: true, exception_scope: "once",
          })).grant : "";
          const chosenPolicy = saveExecutionPolicy(stepPolicyCtl.getPolicy());
          const request = {
            scenario: plan,
            checked_fingerprint: checkedFingerprint,
            mode: "step",
            confirmed_physical_artifacts: true,
            ...executionPolicyRequestFields(chosenPolicy),
            recording_session_id: state.recActiveId,
            exploratory_grant: grant,
            ...(parentScenarioRunId ? { parent_scenario_run_id: parentScenarioRunId } : {}),
            ...(activeIds.length ? { remembered_exception_ids: activeIds } : {}),
          };
          const approval = await api("scenarios/normal-approval", request);
          if (isScenarioDirty() || state.scenario.id !== plan.id || state.scenario.revision !== plan.revision) {
            throw new Error("The plan changed after approval. Check it again.");
          }
          state.activeTest = await api("scenarios/execute", { ...request, normal_approval: approval.approval });
          $("#aux-dialog").close();
          renderCanvas();
          playSound("execution", "start");
        } catch (err) {
          toast(err?.message || "Could not start step-through run.", true);
        } finally {
          dispatchState.pending = false;
          if (beginBtn.isConnected) beginBtn.disabled = false;
        }
      };
    }
    showAuxModal();
    if (exploratoryFingerprint && cancelBtn) cancelBtn.focus();
  }

  async function loadStepOperatorReview(result, target) {
    try {
      const run = await api(`runs/${encodeURIComponent(result.run_id)}`);
      if (!target.isConnected) return;
      const row = run.case_rows?.find((item) => item.id === result.result_case_id &&
        item.verification_subject_sha256 === result.result_subject_sha256);
      if (!row || run.attempt_id !== result.result_attempt_id || !run.operator_review_available) {
        target.textContent = "Operator review unavailable for this evidence snapshot.";
        return;
      }
      const current = row.operator_review;
      const labels = { confirmed: "Confirmed", contradicted: "Rejected", inconclusive: "Inconclusive" };
      target.innerHTML = `
        <p><strong>Operator review</strong> ${current ? esc(labels[current.verification_outcome] || "Inconclusive") : "Awaiting review"}</p>
        <p>${row.independent_corroboration?.corroborated ? "Independently corroborated" : "No independent corroboration"}</p>
        <form class="ic-field">
          <label>Reviewer <input name="actor" required maxlength="80" value="${esc(current?.actor || "")}"></label>
          <label>Verdict <select name="verdict" required><option value="">Choose verdict</option>
            ${Object.entries(labels).map(([value, label]) =>
              `<option value="${value}"${current?.verification_outcome === value ? " selected" : ""}>${label}</option>`).join("")}
          </select></label>
          <label>Evidence note <input name="note" maxlength="400" value="${esc(current?.observed_note || "")}"></label>
          <button class="ic-pill" type="submit">Save operator verdict</button>
        </form>`;
      target.querySelector("form").addEventListener("submit", async (event) => {
        event.preventDefault();
        const fields = new FormData(event.currentTarget);
        const button = event.currentTarget.querySelector("button");
        button.disabled = true;
        try {
          await api(`runs/${encodeURIComponent(result.run_id)}/verify-step`, {
            attempt_id: result.result_attempt_id, step_id: result.result_case_id,
            subject_sha256: result.result_subject_sha256, operator_verdict: fields.get("verdict"),
            actor: fields.get("actor"), observed_note: fields.get("note"),
          });
          result.operator_review_state = "reviewed";
          renderTestStepper();
          await loadStepOperatorReview(result, target);
        } catch (err) {
          toast(err.message, true);
        } finally {
          button.disabled = false;
        }
      });
    } catch (err) {
      target.textContent = err.message;
    }
  }

  function openStepInspectDialog(stepIndex = -1) {
    const results = state.activeTest?.step_results || [];
    const plan = state.activeTest?.step_plan || [];
    if (!results.length) return;
    const selIdx = stepIndex >= 0 && stepIndex < results.length ? stepIndex : results.length - 1;
    const res = results[selIdx];
    if (!res) return;
    const diag = res.diagnostics || {};
    const durTxt = diag.duration_ms != null ? `${(Number(diag.duration_ms) / 1000).toFixed(2)}s` : "—";
    const obsStatesTxt = stepObservedState(res);
    const reportedReturn = Object.hasOwn(res, "reported_returned") ? res.reported_returned : res.returned;
    const failHeadline = (diag.exception_type || diag.exception_message)
      ? `<div class="ic-fail-banner"><strong>${esc(diag.exception_type || "Execution error")}:</strong> ${esc(diag.exception_message || res.observation || "")}</div>`
      : "";
    const ints = Array.isArray(diag.interruptions) ? diag.interruptions : [];
    const intSummary = ints.length
      ? `<p class="ic-muted"><strong>Interruptions (${ints.length}):</strong> ${ints.map((it) => `${esc(it.category)} (${esc(it.action_taken)})`).join(", ")}</p>`
      : "";
    const ledgerBadge = diag.ledger_integrity?.present
      ? `<span class="ic-badge-pill">${diag.ledger_integrity.valid ? "Ledger verified" : "Ledger mismatch"} · ${Number(diag.ledger_integrity.entry_count || 0)} events</span>`
      : "";
    const failStepPos = results.findIndex((r) => r.status === "failed");
    const testStatus = state.activeTest?.status || "";
    const timelineRows = plan.map((pm, idx) => {
      const r = results[idx];
      const stepIcon = (r?.app_id || pm.app_id) ? appLogo(r?.app_id || pm.app_id, 14) : "";
      if (r) {
        const actCls = idx === selIdx ? "font-weight:700;" : "";
        const stTxt = r.status === "inconclusive" ? "awaiting review" : r.status;
        return `<div class="ic-issue-row" style="${actCls}">` +
          `<span class="ic-with-logo">${stepIcon}<span><strong>${idx + 1}. ${esc(pm.label)}</strong> · <code>${esc(stTxt)}</code>` +
          `${r.observation ? ` — <span class="ic-muted">${esc(r.observation.slice(0, 90))}</span>` : ""}</span></span>` +
          `<button type="button" class="ic-btn-xs" data-inspect-step-idx="${idx}">${idx === selIdx ? "Viewing" : "Inspect"}</button>` +
          `</div>`;
      }
      const haltedReason = (testStatus === "failed" || failStepPos >= 0)
        ? `Halted — skipped after step ${failStepPos >= 0 ? failStepPos + 1 : results.length} failure`
        : (testStatus === "aborted" ? "Aborted — not executed" : "Pending (step not yet reached)");
      return `<div class="ic-issue-row" style="opacity:0.7;">` +
        `<span class="ic-with-logo">${stepIcon}<span><strong>${idx + 1}. ${esc(pm.label)}</strong> · <code>${esc(testStatus === "paused" ? "pending" : "halted")}</code> — <span class="ic-muted">${esc(haltedReason)}</span></span></span>` +
        `</div>`;
    }).join("");
    const seqPanel = plan.length > 1 ? `
      <details class="ic-step-details" open>
        <summary>Sequence timeline &amp; remaining steps (${results.length}/${plan.length} executed)</summary>
        <div class="ic-details-inner">${timelineRows}</div>
      </details>
    ` : "";
    const pend = diag.pending_interruption || (diag.outcome_status === "interruption_blocked" || res.observed_state === "runtime_state_mismatch" ? {
      category: "app_popup", title: diag.exception_message || res.observation || "",
      package: diag.foreground_package || "", matched_signals: [], reason: diag.exception_message || res.observation || "",
    } : null);
    const resPanel = pend ? `
      <details class="ic-step-details" open>
        <summary>Resolve interruption (Gmail-style filter &amp; authorisation gate)</summary>
        <div class="ic-details-inner">
          <p class="ic-muted"><strong>Detected:</strong> ${esc(pend.category || "unknown")} · <code>${esc(pend.package || diag.foreground_package || "unknown package")}</code>${pend.matched_signals?.length ? ` · Signals: ${esc(pend.matched_signals.join(", "))}` : ""}</p>
          <div class="ic-field"><label>Category</label>
            <select id="int-res-category">
              ${["app_popup", "notifications", "default_app", "whats_new", "onboarding", "updates", "permissions", "consent", "session", "payments", "account", "security"]
                .map((c) => `<option value="${esc(c)}"${c === (pend.category || "app_popup") ? " selected" : ""}>${esc(c)}</option>`).join("")}
            </select>
          </div>
          <div class="ic-field"><label>Match text / title pattern</label><input id="int-res-text" type="text" value="${esc(pend.title || "")}"></div>
          <div class="ic-field"><label>Resource IDs (comma-separated, optional)</label><input id="int-res-rids" type="text" placeholder="e.g. com.app:id/promo_title"></div>
          <div class="ic-field"><label>Package scope</label><input id="int-res-pkg" type="text" value="${esc(pend.package || diag.foreground_package || "")}"></div>
          <div class="ic-field"><label>Version scope</label>
            <select id="int-res-ver-scope">
              <option value="${esc(diag.app_version || "*")}" selected>Current app version only (${esc(diag.app_version || "exact")})</option>
              <option value="*">All versions (non-sensitive dismiss rules only)</option>
            </select>
          </div>
          <div class="ic-field"><label>Resolution action</label>
            <select id="int-res-strategy">
              <option value="click_label">Dismiss by button label</option>
              <option value="deny">Deny / Decline</option>
              <option value="stop">Stop &amp; report diagnostic</option>
              <option value="manual">Pause for operator handling</option>
            </select>
          </div>
          <div class="ic-field"><label>Dismiss button label or selector</label><input id="int-res-selector" type="text" value="Not now" placeholder="Not now, Cancel, Dismiss"></div>
          <div class="ic-field"><label>Explicit authorisation ref (required for permissions/consent/account/payments)</label><input id="int-res-auth" type="text" placeholder="e.g. AUTH-TICKET-2026-01"></div>
          <label class="ic-field-inline"><input id="int-res-remember" type="checkbox"> Remember this rule for subsequent runs (non-sensitive / explicitly authorised)</label>
          <div class="ic-dialog-actions">
            <button type="button" id="int-res-apply-btn" class="ic-pill ic-pill-run" data-app-id="${esc(res.app_id || "")}" data-app-ver="${esc(diag.app_version || "")}" data-dev-id="${esc(res.device_id || "")}">Apply resolution</button>
            <button type="button" id="int-res-manual-btn" class="ic-pill">Handled manually</button>
            <button type="button" id="int-res-stop-btn" class="ic-pill">Stop execution</button>
            ${diag.ui_hierarchy_xml ? `<button type="button" id="int-res-ai-btn" class="ic-pill" data-app-id="${esc(res.app_id || "")}" data-app-ver="${esc(diag.app_version || "")}">Propose rule (optional AI)</button>` : ""}
          </div>
          <div id="int-res-status" class="ic-muted"></div>
        </div>
      </details>
    ` : "";
    const stepAppName = state.apps[res.app_id]?.name || res.app_id || "";
    const stepAppHtml = res.app_id
      ? `<p class="ic-with-logo">${appLogo(res.app_id, 22)}<strong>${esc(stepAppName)}</strong></p>`
      : "";
    const stepExpMode = String(res.version_decision_mode || diag.version_decision_mode || state.activeTest?.version_decision_mode || "").trim().toLowerCase();
    const stepObsLabel = String(res.observation_label || diag.observation_label || "").trim();
    const stepIsOsDerived = Boolean(res.is_os_derived || diag.is_os_derived);
    const stepParentRun = String(res.parent_scenario_run_id || state.activeTest?.parent_scenario_run_id || "").trim();
    const stepRemExcId = String(res.remembered_exception_id || diag.remembered_exception_id || "").trim();
    const stepExpBadge = (stepExpMode === "exploratory_once" || stepExpMode === "exploratory_remembered")
      ? ` <span class="ic-badge-pill" style="background:var(--puma-warn-soft);border-color:var(--puma-warn-border);color:var(--puma-warn);">Exploratory${stepExpMode === "exploratory_remembered" ? " · remembered" : " · once"}</span>`
      : "";
    const stepVersionMetaHtml = (stepObsLabel || stepParentRun || stepRemExcId)
      ? `<p class="ic-muted" style="font-size:12px;">${stepObsLabel ? `${esc(stepObsLabel)}${stepIsOsDerived ? " (OS-derived)" : ""}` : ""}${stepRemExcId ? `${stepObsLabel ? " · " : ""}Exception: <code>${esc(stepRemExcId.slice(0, 16))}</code>` : ""}${stepParentRun ? `${(stepObsLabel || stepRemExcId) ? " · " : ""}Prior run: <code>${esc(stepParentRun)}</code>` : ""}</p>`
      : "";
    $("#aux-dialog-title").textContent = `Execution step: ${res.label}`;
    $("#aux-dialog-body").innerHTML = `
      ${stepAppHtml}
      <p><strong>Execution result:</strong> <code>${esc(res.status)}</code>${stepExpBadge} · <strong>Duration:</strong> ${esc(durTxt)} · <strong>Device:</strong> ${esc(res.device_alias || res.device_id)} ${ledgerBadge}</p>
      ${stepVersionMetaHtml}
      <p><strong>Predicted state:</strong> <code>${esc(res.expected_entry_state || "—")}</code> → <code>${esc(res.expected_end_state || "—")}</code><br>
         <strong>Observed state:</strong> <code>${esc(obsStatesTxt)}</code>${diag.execution_stage ? ` · <strong>Stage:</strong> <code>${esc(diag.execution_stage)}</code>` : ""}${diag.outcome_status ? ` · <strong>Reconciliation:</strong> <code>${esc(diag.outcome_status)}</code>` : ""}</p>
      ${diag.reconciliation_reason ? `<p class="ic-muted">${esc(diag.reconciliation_reason)}</p>` : ""}
      ${failHeadline}
      <p><strong>Outcome:</strong> ${esc(res.observation || "—")}</p>
      ${seqPanel}
      ${reportedReturn != null ? `<p><strong>Returned:</strong> <code>${esc(typeof reportedReturn === "string" ? reportedReturn : JSON.stringify(reportedReturn))}</code></p>` : ""}
      ${res.result_subject_sha256 ? '<div id="step-operator-review" aria-live="polite">Loading operator review…</div>' : ""}
      ${intSummary}
      ${res.screenshot_url ? `
        <div class="ic-shot-wrap">
          <img id="ic-step-shot-img" class="ic-test-shot" src="${esc(res.screenshot_url)}" alt="Captured step screenshot (click to enlarge)" title="Click to toggle enlarged view">
        </div>
      ` : ""}
      ${resPanel}
      <details class="ic-step-details">
        <summary>Technical diagnostics (Appium, version &amp; redacted inputs)</summary>
        <div class="ic-details-inner">
          <p><strong>App version:</strong> <code>${esc(diag.app_version || "—")}</code> (pinned: <code>${esc(diag.supported_version || "—")}</code>${diag.version_mode ? `, ${esc(diag.version_mode)}` : ""}) · <strong>Commit:</strong> <code>${esc((diag.commit || "").slice(0, 12) || "—")}</code> · <strong>Registry:</strong> v${Number(diag.registry_version || 1)}</p>
          ${diag.appium_error ? `<p><strong>Appium / WebDriver error:</strong></p><pre class="ic-log-pre">${esc(diag.appium_error)}</pre>` : ""}
          <p><strong>Redacted parameters:</strong></p>
          <pre class="ic-log-pre">${esc(JSON.stringify(diag.parameters || res.provenance?.resolved_inputs || {}, null, 2))}</pre>
          ${ints.length ? `<p><strong>Interruption events:</strong></p><pre class="ic-log-pre">${esc(JSON.stringify(ints, null, 2))}</pre>` : ""}
          ${diag.traceback ? `<p><strong>Exception traceback:</strong></p><pre class="ic-log-pre">${esc(diag.traceback)}</pre>` : ""}
        </div>
      </details>
      ${(diag.ui_hierarchy_xml || diag.ui_hierarchy_url) ? `
        <details class="ic-step-details">
          <summary>UI hierarchy XML</summary>
          <div class="ic-details-inner">
            ${diag.ui_hierarchy_url ? `<p><a href="${esc(diag.ui_hierarchy_url)}" target="_blank" rel="noopener">Open full UI hierarchy XML</a></p>` : ""}
            ${diag.ui_hierarchy_xml ? `<pre id="int-step-xml-pre" class="ic-log-pre">${esc(diag.ui_hierarchy_xml)}</pre>` : ""}
          </div>
        </details>
      ` : ""}
      <details class="ic-step-details">
        <summary>Ground-truth run &amp; logs${res.run_id ? ` (${esc(res.run_id)})` : ""}</summary>
        <div class="ic-details-inner">
          ${diag.gtl_log_url ? `<p><a href="${esc(diag.gtl_log_url)}" target="_blank" rel="noopener">Open full GTL log</a> · <a href="${esc(diag.gtl_log_url)}?download=1">Download GTL log</a></p>` : ""}
          <pre class="ic-log-pre">${esc(res.gtl_log || "No GTL log captured.")}</pre>
        </div>
      </details>
    `;
    const reviewTarget = $("#step-operator-review");
    if (reviewTarget) void loadStepOperatorReview(res, reviewTarget);
    showAuxModal();
  }

  async function openDefaultsModal(prefDev = "", prefApp = "", opts = {}) {
    const def = state.scenario.defaults || {};
    const ipol = def.interruption_policy || {};
    const devId = prefDev || state.defaultDeviceId;
    const appId = prefApp || state.selectedAppId;
    const devsOpts = state.devices.map((d) => `<option value="${esc(d.id)}"${d.id === devId ? " selected" : ""}>${esc(runPhoneLabel(d))}</option>`).join("");
    const appsOpts = state.appIds.map((aid) => `<option value="${esc(aid)}"${aid === appId ? " selected" : ""}>${esc(state.apps[aid].name)}</option>`).join("");
    const hasBack = typeof opts.onBack === "function";
    const backBtnHtml = hasBack
      ? `<button type="button" id="defaults-back-btn" class="ic-btn-xs">← ${esc(opts.backLabel || "Back")}</button>`
      : "";
    $("#aux-dialog-title").textContent = "Defaults and profiles";
    $("#aux-dialog-body").innerHTML = `
      ${hasBack ? `<div style="margin-bottom:10px;">${backBtnHtml}</div>` : ""}
      <p class="ic-muted">Individual actions inherit these values unless an action overrides them.</p>
      <section class="ic-form-section">
        <h3>Scenario defaults</h3>
        <div class="ic-field-row">
          <div class="ic-field"><label>Timeout (seconds)</label><input id="def-timeout" type="number" min="5" max="600" value="${Number(def.timeout_s || 120)}"></div>
          <div class="ic-field"><label>Maximum retries</label><input id="def-retries" type="number" min="1" max="5" value="${Number(def.max_attempts || 1)}"></div>
        </div>
        <div class="ic-field"><label>On failure</label>
          <select id="def-onfail">
            <option value="stop"${def.on_failure === "stop" ? " selected" : ""}>Stop scenario</option>
            <option value="continue"${def.on_failure === "continue" ? " selected" : ""}>Continue other branches</option>
            <option value="skip_dependents"${def.on_failure === "skip_dependents" ? " selected" : ""}>Skip dependents</option>
          </select>
        </div>
        <label class="ic-switch"><span>Capture screenshots</span><input id="def-shot" type="checkbox"${def.capture_screenshot !== false ? " checked" : ""}><span class="ic-switch-ui" aria-hidden="true"></span></label>
        <label class="ic-switch"><span>Record GTL logs</span><input id="def-gtl" type="checkbox"${def.record_gtl !== false ? " checked" : ""}><span class="ic-switch-ui" aria-hidden="true"></span></label>
        <label class="ic-switch"><span>Require tested app versions</span><input id="def-ver" type="checkbox"${def.require_app_version !== false ? " checked" : ""}><span class="ic-switch-ui" aria-hidden="true"></span></label>
        <label class="ic-switch"><span>Allow actions that send messages or change app data</span><input id="def-writes" type="checkbox"${def.writes_authorized ? " checked" : ""}><span class="ic-switch-ui" aria-hidden="true"></span></label>
        <p class="ic-muted">Only needed for apps that send outbound messages or modify account data, such as Discord or WhatsApp.</p>
        <details class="ic-step-details ic-disclosure">
          <summary>Interruption handling policy</summary>
          <div class="ic-details-inner">
            <p class="ic-muted">Runtime prompts and modals. Permission prompts are never granted automatically.</p>
            <div class="ic-field"><label>Default-app / link prompts</label>
              <select id="def-int-default-app"><option value="dismiss"${(ipol.default_app || "dismiss") === "dismiss" ? " selected" : ""}>Dismiss (Cancel / Not now)</option><option value="stop"${ipol.default_app === "stop" ? " selected" : ""}>Stop run</option></select>
            </div>
            <div class="ic-field"><label>Notification prompts</label>
              <select id="def-int-notifications"><option value="dismiss"${(ipol.notifications || "dismiss") === "dismiss" ? " selected" : ""}>Dismiss (Not now / Don't allow)</option><option value="deny"${ipol.notifications === "deny" ? " selected" : ""}>Deny notifications</option><option value="stop"${ipol.notifications === "stop" ? " selected" : ""}>Stop run</option></select>
            </div>
            <div class="ic-field"><label>Android permission prompts</label>
              <select id="def-int-permissions"><option value="stop"${(ipol.permissions || "stop") === "stop" ? " selected" : ""}>Stop run (Recommended)</option><option value="deny"${ipol.permissions === "deny" ? " selected" : ""}>Deny (Decline)</option><option value="manual"${ipol.permissions === "manual" ? " selected" : ""}>Pause for operator review</option></select>
            </div>
            <div class="ic-field"><label>What's new &amp; onboarding prompts</label>
              <select id="def-int-onboarding"><option value="dismiss"${(ipol.onboarding || "dismiss") === "dismiss" ? " selected" : ""}>Dismiss (Skip / Close)</option><option value="stop"${ipol.onboarding === "stop" ? " selected" : ""}>Stop run</option></select>
            </div>
            <div class="ic-field"><label>Session expiry / verification prompts</label>
              <select id="def-int-session"><option value="stop"${(ipol.session || "stop") === "stop" ? " selected" : ""}>Stop run</option><option value="manual"${ipol.session === "manual" ? " selected" : ""}>Pause for operator handling</option></select>
            </div>
            <div class="ic-dialog-actions"><button type="button" id="int-reg-manage-btn" class="ic-btn-xs">Manage saved pop-up rules</button></div>
            <div id="int-reg-list"></div>
          </div>
        </details>
        <div class="ic-dialog-actions">
          <span id="defaults-save-status" class="ic-muted" role="status" aria-live="polite" style="margin-right:auto;"></span>
          <button type="button" id="save-defaults-btn" class="ic-pill ic-pill-run">Apply defaults</button>
        </div>
      </section>
      <section class="ic-form-section">
        <h3>Device &amp; application profile</h3>
        <div class="ic-field"><label>Phone</label><select id="prof-dev">${devsOpts}</select></div>
        <div class="ic-field"><label class="ic-with-logo"><span data-app-icon-for="prof-app">${appLogo(appId, 16)}</span><span>Application</span></label><select id="prof-app">${appsOpts}</select></div>
        <div class="ic-field"><label>Signed-in username</label><input id="prof-acct" type="text" placeholder="Test account username"></div>
        <div class="ic-field"><label>Display name</label><input id="prof-disp" type="text" placeholder="Test account display name"></div>
        <div class="ic-field"><label>Approved test contacts</label><textarea id="prof-contacts" rows="2" placeholder="One contact per line"></textarea></div>
        <label class="ic-switch"><span>Allow sending to approved test contacts</span><input id="prof-writes" type="checkbox"><span class="ic-switch-ui" aria-hidden="true"></span></label>
        <div class="ic-dialog-actions">
          <span id="profile-save-status" class="ic-muted" role="status" aria-live="polite" style="margin-right:auto;"></span>
          <button type="button" id="save-profile-btn" class="ic-pill">Save profile</button>
        </div>
      </section>
    `;
    const backBtn = $("#defaults-back-btn");
    if (backBtn && hasBack) {
      backBtn.onclick = () => {
        $("#aux-dialog").close();
        opts.onBack();
      };
    }
    showAuxModal();
    if (opts.focusId === "def-ver") {
      const target = $("#def-ver");
      if (target) {
        target.scrollIntoView({ block: "center", behavior: "smooth" });
        target.focus({ preventScroll: true });
      }
    }
    void loadProfileIntoModal();
  }

  async function loadProfileIntoModal() {
    const did = $("#prof-dev")?.value;
    const aid = $("#prof-app")?.value;
    const pkg = state.apps[aid]?.package;
    if (!did || !pkg) return;
    try {
      const p = await api(`app-profile/${encodeURIComponent(did)}/${encodeURIComponent(pkg)}`);
      if ($("#prof-acct")) $("#prof-acct").value = p.account || "";
      if ($("#prof-disp")) $("#prof-disp").value = p.display || "";
      if ($("#prof-contacts")) $("#prof-contacts").value = p.contacts || "";
      if ($("#prof-writes")) $("#prof-writes").checked = p.writes_authorized === true || String(p.writes_authorized || "").toLowerCase() === "true";
    } catch { /* empty profile */ }
  }

  function pinPhoneLabel(item) {
    const phone = state.devices.find(candidate => candidate.id === item.device_id);
    return phone ? runPhoneLabel(phone) : (item.device_id ? "Phone identity not established" : (item.phone || "Phone identity not established"));
  }

  function runPhoneLabel(phone) {
    return phoneDisplayName({ ...phone, alias: phone.alias || phone.model || "Test phone" }, state.devices);
  }

  function showVersionMismatchReviewModal({ plan, val, selectedIds = null, planReview = "", parentScenarioRunId = "", onProceedOnce, onProceedRemembered }) {
    const dlg = $("#aux-dialog");
    const info = getVersionDriftInfo(val);
    const strictBench = hasStrictBenchProfile(val);
    const nonApprovable = info.hasUnknownOrConflicting || info.hasStale;
    const canOfferOnce = info.exceptionEligible && !nonApprovable && !info.blockingOther.length;
    const canOfferRemember = canOfferOnce && info.rememberEligible && !strictBench;
    const rememberReason = strictBench
      ? "Remembered local exceptions are disabled when a strict bench profile is active."
      : (info.rememberIneligibleReason || "Remembering is not eligible for this version reading.");
    $("#aux-dialog-title").textContent = "Version mismatch review";
    $("#aux-dialog-body").innerHTML = `
      ${renderActiveRememberedExceptionsBannerHtml(info)}
      ${renderBlockingOtherReasonsHtml(info)}
      <p style="margin:4px 0 8px;">${nonApprovable
        ? "One or more app version readings are unknown, stale, or conflicting. Refresh discovery on the assigned phone before running — these readings cannot be approved as exploratory exceptions."
        : "The observed app version differs from PUMA’s pin. Review each affected group below before choosing how to proceed. Ordinary live run confirmation still follows."}</p>
      ${renderVersionMismatchItemsHtml(info, { maxHeight: "200px" })}
      ${canOfferOnce ? `<div id="drift-remember-scope-wrap" hidden style="margin-top:8px;">${renderRememberScopeDisclosureHtml(info, 30)}</div>` : ""}
      ${(!nonApprovable && !canOfferRemember && info.exceptionEligible) ? `<p class="ic-muted" style="margin:8px 0 0;font-size:12px;"><strong>Remember unavailable:</strong> ${esc(rememberReason)}</p>` : ""}
      ${planReview ? `<details class="ic-run-check-details" style="margin-top:8px;"><summary>Plan review</summary>${planReview}</details>` : ""}
      <p id="drift-modal-status" class="ic-muted" role="status" aria-live="polite" style="margin:6px 0 0;"></p>
      <div class="ic-dialog-actions" style="flex-wrap:wrap;gap:6px;">
        <button type="button" id="drift-cancel-btn" class="ic-pill">Cancel</button>
        ${canOfferOnce ? `<button type="button" id="drift-run-anyway-btn" class="ic-pill ic-pill-run">Run once</button>` : ""}
        ${canOfferOnce ? `<button type="button" id="drift-remember-btn" class="ic-pill"${canOfferRemember ? "" : ` disabled title="${esc(rememberReason)}"`}>Remember for this configuration</button>` : ""}
        ${nonApprovable ? `<button type="button" id="drift-setup-btn" class="ic-pill">Open Phones &amp; discovery</button>` : ""}
      </div>
    `;
    bindForgetActiveExceptions($("#aux-dialog-body"), () => {
      dlg.close();
      void runScenario(selectedIds, "", { parentScenarioRunId });
    });
    const cancelBtn = $("#drift-cancel-btn");
    if (cancelBtn) cancelBtn.onclick = () => dlg.close();
    const runOnceBtn = $("#drift-run-anyway-btn");
    if (runOnceBtn) {
      runOnceBtn.onclick = (event) => {
        event.stopPropagation();
        dlg.close();
        if (typeof onProceedOnce === "function") onProceedOnce();
        else void runScenario(selectedIds, val.fingerprint, { parentScenarioRunId });
      };
    }
    const remBtn = $("#drift-remember-btn");
    const scopeWrap = $("#drift-remember-scope-wrap");
    const statusEl = $("#drift-modal-status");
    let scopeConfirmed = false;
    if (remBtn && canOfferRemember) {
      remBtn.onclick = async (event) => {
        event.stopPropagation();
        if (!scopeConfirmed) {
          scopeConfirmed = true;
          if (scopeWrap) scopeWrap.hidden = false;
          remBtn.textContent = "Confirm & remember (30 days)";
          remBtn.classList.add("ic-pill-run");
          if (statusEl) statusEl.textContent = "Review the scope above, then click Confirm & remember to save this local exception and continue to Run confirmation.";
          return;
        }
        remBtn.disabled = true;
        if (runOnceBtn) runOnceBtn.disabled = true;
        if (statusEl) statusEl.textContent = "Saving local version exception…";
        try {
          const createdIds = await saveRememberedExceptionsForGroups(plan, info, { directLocalRun: false, ttlDays: 30 });
          toast("Saved local version exception.");
          dlg.close();
          if (typeof onProceedRemembered === "function") onProceedRemembered(createdIds);
          else void runScenario(selectedIds, "", { rememberedExceptionIds: createdIds, parentScenarioRunId });
        } catch (err) {
          if (statusEl && statusEl.isConnected) statusEl.textContent = err?.message || "Could not save version exception.";
          toast(err?.message || "Could not save version exception.", true);
          if (remBtn.isConnected) remBtn.disabled = false;
          if (runOnceBtn && runOnceBtn.isConnected) runOnceBtn.disabled = false;
        }
      };
    }
    const setupBtn = $("#drift-setup-btn");
    if (setupBtn) setupBtn.onclick = () => { dlg.close(); $("#device-pill")?.click(); };
    showAuxModal(dlg);
    cancelBtn?.focus();
  }

  function showExploratoryExecutionDialog(val, selectedIds = null, planReview = "", opts = {}) {
    showVersionMismatchReviewModal({
      plan: structuredClone(state.scenario),
      val,
      selectedIds,
      planReview,
      parentScenarioRunId: opts.parentScenarioRunId || "",
    });
  }

  function openRunSetup(section) {
    $("#aux-dialog").close();
    $("#about-btn").click();
    const trigger = $(`#${section}`);
    if (trigger?.getAttribute("aria-expanded") === "false") trigger.click();
    trigger?.focus();
  }

  // Immutable review context; no cached validation, authority, form answers or
  // exploratory grant are accepted on return from a repair.
  function reviewContext() {
    const draft = state.scenario;
    const stamp = () => JSON.stringify([
      state.scenario.id, state.scenario.revision, scenarioDirtyFingerprint(), state.runMode, state.repeatIterations,
      [...(state.selectedNodes || [])].sort(), state.selectedEdgeId, state.recActiveId, state.config?.preview
    ]);
    const original = stamp();
    return { current: () => state.scenario === draft && stamp() === original };
  }

  function identityFailure(issue) {
    return issue.device_id && issue.fix?.kind === "discover_devices" &&
      ["Reconcile identity", "Verify via discovery"].includes(issue.fix.label);
  }

  function checkedTargets(val) {
    return (val.layers?.operational?.devices || []).map(row => {
      const matches = state.devices.filter(d => d.id === row.device_id);
      const phone = matches.length === 1 ? matches[0] : null;
      const roles = new Set();
      for (const node of state.scenario.nodes) {
        if (node.kind === "blueprint") {
          for (const [key, targetId] of Object.entries(node.blueprint?.role_bindings || {})) {
            if (targetId !== row.device_id) continue;
            const role = node.blueprint?.pinned_snapshot?.roles?.find(r => r.id === key);
            if (role) roles.add(role.label || role.id);
          }
        } else {
          if (node.device_id === row.device_id && node.label) roles.add(node.label);
          if (node.target_device_id === row.device_id && node.label) roles.add(node.label + " (recipient)");
        }
      }
      const role = [...roles].join(" / ") || "Role not established";
      const unresolved = Boolean((val.errors || []).some(i => i.device_id === row.device_id && identityFailure(i)) ||
        phone?.pending_reconciliation_count > 0);
      const exact = Boolean(phone && !unresolved && roles.size && /^[a-f0-9]{64}$/.test(phone.id) &&
        row.origin === "physical" && row.recorded_device_kind === "physical" &&
        phone.recorded_device_kind === "physical" && !phone.is_synthetic);
      const endpoint = exact ? runPhoneLabel(phone) : "Phone not confirmed";
      const safeLabel = exact && !endpoint.includes(" · ID ") ?
        [endpoint, phone.transport, "ID …" + phone.id.slice(-6)].filter(Boolean).join(" · ") : endpoint;
      const physicalLabel = [phone?.id, phone?.serial, phone?.active_epoch_id, phone?.recorded_device_kind, phone?.transport];
      const stillExact = () => {
        const current = state.devices.filter(d => d.id === row.device_id);
        if (!exact || current.length !== 1 || current[0].is_synthetic || current[0].pending_reconciliation_count > 0) return false;
        const [d] = current;
        return JSON.stringify([d.id, d.serial, d.active_epoch_id, d.recorded_device_kind, d.transport]) === JSON.stringify(physicalLabel);
      };
      return {id:row.device_id, role, row, exact, unresolved, stillExact, label:role + " · " + safeLabel};
    });
  }

  // Only navigate to a field that actually exists on this exact draft; the
  // check result cannot choose a phone or silently register/qualify one.
  function exactDraftRepair(issue) {
    const fix = issue.fix;
    if (!fix || fix.node_id !== issue.node_id) return null;
    const owners = state.scenario.nodes.filter(n => n.id === fix.node_id);
    if (owners.length !== 1) return null;
    const [node] = owners;
    if (fix.kind === "assign_device" && node?.kind === "blueprint") {
      const role = node.blueprint?.pinned_snapshot?.roles?.find(r => r.id === fix.role_id);
      if (!role || fix.field !== "bp_role:" + role.id) return null;
      return {node, field:fix.field, title:"Select a connected phone for '" + (role.label || role.id) + "'", mapping:true};
    }
    if (fix.kind === "assign_device" && node?.kind === "action" && !fix.role_id) {
      return {node, field:"device_id", title:"Select a connected phone for '" + (node.label || "this action") + "'", mapping:true};
    }
    if (fix.kind === "configure_node" && node?.kind === "blueprint") {
      const field = node.blueprint?.pinned_snapshot?.exposed_params?.find(p => fix.field === "bp_param:" + p.name);
      if (field) {
        const missing = String(fix.label || "").startsWith("Fill ");
        return {node, field:fix.field, title:(missing ? "Enter " : "Check ") + (field.label || field.name)};
      }
    }
    if (fix.kind === "configure_node" && node?.kind === "action" && fix.field) {
      const actions = state.apps?.[node.app_id]?.actions?.filter(a => a.id === node.action_id) || [];
      const fields = actions.length === 1 ? (actions[0].fields || []).filter(f => f.required === true && f.name === fix.field) : [];
      if (fields.length === 1) {
        const [field] = fields;
        const missing = String(fix.label || "").startsWith("Fill ");
        // Explicit input-control name, not the similarly named session or
        // unrelated input on another action. Required catalogue fields are
        // in the normal action editor's primary controls.
        return {node, field:"in:" + field.name,
          title:(missing ? "Enter " : "Check ") + (field.presentation?.display_name || field.label || field.name)};
      }
    }
    return null;
  }

  function distinctReviewErrors(val, readiness, phones) {
    const codes = new Set(readiness.map(i => i.code));
    const errors = val.errors || [];
    const seen = new Set();
    return [...(val.layers?.configuration?.errors || []), ...errors].filter(item => {
      const fix = item.fix;
      const phone = phones.find(p => p.device_id === item.device_id);
      if (fix?.kind === "recheck_appium" &&
          (phone?.transport_qualification === "not_qualified" &&
            ["discovery_only", "unreviewed", "scope_refused"].some(code => codes.has(code)) ||
           !item.device_id && ["appium_not_ready", "appium_unreachable", "appium_not_found"].some(code => codes.has(code)))) return false;
      if (codes.has("offline") && phone && !phone.online && fix?.kind === "discover_devices" &&
          String(item.display_message || "").startsWith("Phone state: ")) return false;
      if (codes.has("cleanup_required") && phone?.cleanup_review?.quarantine_pending &&
          item.message === "Previous run needs independent cleanup review before reuse.") return false;
      const key = JSON.stringify([item.node_id, item.device_id, item.app_id, fix?.field,
        item.display_message || item.message]);
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
  }

  function showNormalRunBlockers(val, context, preferredId = "", fallback = false) {
    const readiness = val.normal_run_readiness;
    if (state.config?.preview || state.runMode === "selected" ||
        (!readiness?.issues?.length && !(fallback && state.runMode === "complete"))) return false;
    const dlg = $("#aux-dialog"), body = $("#aux-dialog-body");
    const targets = checkedTargets(val);
    const errors = val.errors || [];
    const list = readiness?.issues || [];
    const current = context.current;
    const scopeChanged = () => {
      if (state.lastValidation === val) {
        state.lastValidation = null;
        if (typeof syncAuthoringCheck === "function") syncAuthoringCheck(null);
        renderCanvas();
      }
      body.innerHTML = '<p>Plan or selection changed. The previous review no longer applies. Return to your current plan and choose Run.</p>';
      backToPlan();
      $("#run-readiness-close").focus();
    };
    const backToPlan = () => {
      const button = document.createElement("button"); button.type = "button"; button.id = "run-readiness-close";
      button.className = "ic-pill"; button.textContent = "Return to plan";
      button.onclick = () => { dlg.close(); $("#run-btn")?.focus(); };
      const actions = body.querySelector(".ic-dialog-actions");
      if (actions) actions.prepend(button);
      else body.append(button);
    };
    const recheck = async () => {
      if (!dlg.open) return;
      if (!current()) { scopeChanged(); return; }
      $("#aux-dialog-title").textContent = "Checking this plan";
      body.innerHTML = '<p id="guided-checking" role="status">Checking the same plan and phone assignments…</p>';
      const token = $("#guided-checking");
      const visible = () => token.isConnected && dlg.open;
      try {
        // Unlike runScenario(), this continuation has no path to save, consent
        // or dispatch, even if every prerequisite is now clear.
        const snapshot = structuredClone(state.scenario);
        const exactSnapshot = JSON.stringify(snapshot);
        const statusScope = captureRunStatusScope(state);
        const next = await api("scenarios/validate", { ...snapshot, require_live_devices:true });
        if (!visible()) return;
        if (!current()) { scopeChanged(); return; }
        state.lastValidation = next;
        state.validationUnavailable = false;
        const exactComplete = state.runMode === "complete" && Boolean(state.scenario.id) && !isScenarioDirty();
        rememberRunStatusCheck(state, next, () => statusScope() && current(), exactComplete);
        syncCheckState(next, exactSnapshot, exactComplete);
        state.nodeIssues = next.node_issues || {}; state.nodeFixes = next.node_fixes || {};
        renderCanvas();
        if (showNormalRunBlockers(next, context, preferredId, !next.valid || !next.operational_ready)) return;
        if (!next.valid || !next.operational_ready) { showValidationDialog(next); return; }
        $("#aux-dialog-title").textContent = "Run review refreshed";
        body.innerHTML = '<p>The setup checks no longer report a blocker. Nothing started. Return to the plan and choose Run to review and start.</p>';
        backToPlan(); $("#run-readiness-close").focus();
      } catch (err) {
        if (visible()) { token.textContent = "Could not refresh this review: " + err.message; backToPlan(); }
      }
    };
    // A current registered identity is required before collecting evidence.
    // Never substitute the first phone when a requested target cannot be found.
    const pledges = targets.filter(t => t.exact && t.row.online && t.row.test_device_pledge === "not_current" &&
      !errors.some(e => e.device_id === t.id && e.fix?.kind === "discover_devices"));
    const chosen = pledges.find(t => t.id === preferredId) || pledges[0];
    const pledge = list.find(i => i.code === "pledge_required");
    const setup = list.find(i => ["discovery_only","unreviewed","scope_refused"].includes(i.code));
    const scoped = targets.length > 0 && targets.length <= 2 && targets.every(t => t.exact && t.row.online) &&
      new Set(targets.map(t => t.id)).size === targets.length;
    const unresolved = targets.filter(t => t.unresolved);
    const identity = unresolved.length ? {code:"identity_unresolved", title:"Phone identity is not established",
      detail:"The recorded assignment is not enough to identify the connected endpoint."} : null;
    const offline = list.find(i => i.code === "offline");
    const listener = list.find(i => i.code?.startsWith("appium_"));
    // An aggregate launcher status alone is not attributed to a phone. The
    // validator reports separate statuses only for an already reviewed scope.
    const failedListeners = listener && targets.every(t => t.row.transport_qualification === "supervised_bench")
      ? targets.filter(t => t.exact && ["not_ready", "not_reachable"].includes(t.row.server_status)) : [];
    const phoneRows = val.layers?.operational?.devices || [];
    const exactPlanIssues = distinctReviewErrors(val, list, phoneRows).map(item => {
      const draftRepair = exactDraftRepair(item);
      const sameLabel = draftRepair && state.scenario.nodes.filter(n => n.label === draftRepair.node.label).length > 1;
      const block = draftRepair && (draftRepair.node.label || "Action") +
        (sameLabel ? " · block " + (state.scenario.nodes.indexOf(draftRepair.node) + 1) : "");
      const issueTitle = (item.device_id ? pinPhoneLabel(item) + " · " : "") +
        (item.display_message || item.message || "Plan check needs attention");
      return {draftRepair, identity:identityFailure(item), title:draftRepair?.title || issueTitle, detail:block || ""};
    });
    const primary = exactPlanIssues.find(i => i.draftRepair?.mapping) || exactPlanIssues.find(i => i.draftRepair) ||
      list.find(i => i.code === "cleanup_required") || identity || offline ||
      (chosen && pledge) || setup || listener || exactPlanIssues[0] || list[0] || {
        title:"Live readiness not established",
        detail:"This check did not identify a qualified phone or a specific missing input. Review the details before trying again.",
      };
    const targetList = primary === pledge && chosen ? [chosen] :
      primary.code === "cleanup_required" ? targets.filter(t => t.row.cleanup_review?.quarantine_pending === true) :
      primary.code === "offline" ? targets.filter(t => !t.row.online) :
      primary === identity ? unresolved :
      primary === listener && failedListeners.length === 1 ? failedListeners :
      primary === setup ? targets : [];
    const cleanup = primary.code === "cleanup_required" && targetList.length === 1 && targetList[0].exact &&
      targetList[0].row.cleanup_review.state === "needs_independent_cleanup_review" ? targetList[0] : null;
    const guidance = !cleanup && primary.code === "cleanup_required" ? "cleanup" :
      primary === setup && !scoped ? "setup" :
      primary === offline && offline ? "offline" :
      primary === identity && identity ? "identity" :
      primary === listener && listener ? "listener" :
      primary === pledge && !chosen ? "identity" : "";
    const guidanceLabel = {cleanup:"Cleanup details", setup:"Setup details",
      offline:"Connection details", identity:"Phone identity details", listener:"Appium details"};
    const draftRepair = primary.draftRepair;
    const needsPhone = draftRepair?.mapping && !state.devices.length;
    const repair = draftRepair ? (draftRepair.mapping ? (needsPhone ? "Open Phones" : "Open device field") : "Open input") :
      primary === pledge && chosen ? "Confirm this test phone" :
      primary === setup && scoped ? "Check setup records" : cleanup ? "Check cleanup records" :
      guidance ? guidanceLabel[guidance] : "";
    const remaining = [...exactPlanIssues.filter(i => !identity || !i.identity), ...list, ...(identity ? [identity] : [])].filter(item => item !== primary);
    const morePledges = primary === pledge ? pledges.filter(t => t !== chosen) : [];
    $("#aux-dialog-title").textContent = "Not ready to run";
    body.innerHTML = `
      <h3 id="run-primary-title">${esc(primary.title)}</h3>
      ${targetList.map(t => `<p class="ic-muted">${esc(t.label)}</p>`).join("")}
      ${primary.detail ? `<p>${esc(primary.detail)}</p>` : ""}
      ${draftRepair ? `<p class="ic-muted">${needsPhone ?
        "Register a dedicated test phone first, then assign it here and review the plan again." :
        "Apply the change to your draft, then choose Run again."}</p>` : ""}
      ${primary === setup || (primary === listener && targetList.length !== 1) ?
        '<p class="ic-muted">This finding applies to the launch; it does not identify a handset that failed.</p>' : ""}
      ${guidance === "offline" ? '<p class="ic-muted">The label describes the saved assignment, not a confirmed connection.</p>' : ""}
      ${guidance === "cleanup" ? '<p class="ic-muted">No single cleanup target could be matched. Normal runs never wipe or reset phones; formal cleanup checks only block reuse when a strict bench profile is active.</p>' : ""}
      ${repair ? `<button type="button" id="run-readiness-repair" class="ic-pill ic-pill-run">${esc(repair)}</button>` : ""}
      ${remaining.length || morePledges.length ? `<details class="ic-run-check-details" id="run-other-checks"><summary>Other checks (${remaining.length + morePledges.length})</summary>
        <ul>${remaining.map(i => `<li>${esc(i.title)}${i.detail ? ": " + esc(i.detail) : ""}</li>`).join("")}${morePledges.map(t => `<li>Confirm test phone: ${esc(t.label)}</li>`).join("")}</ul></details>` : ""}
      ${savedOwnedPlanInfo(val.owned_plan)}
      ${renderRunPlanReview(state, val, context.planContext)}
      ${renderBlueprintPlanReview(context.planContext?.plan || state.scenario, val)}
      ${renderCleanAppVersionSection(val, pinPhoneLabel, {liveCheck:true})}
      ${renderRunCheckDetails(val, pinPhoneLabel)}
      <div class="ic-dialog-actions"><button id="run-readiness-recheck" type="button" class="ic-pill">Check again</button></div>`;
    if (repair) $("#run-readiness-repair").onclick = () => {
      if (!current()) { scopeChanged(); return; }
      if (draftRepair) {
        dlg.close();
        if (draftRepair.mapping && !state.devices.length) {
          const phones = $("#device-pill"); phones?.click();
        } else void openNodeConfig(draftRepair.node.id, {focusField:draftRepair.field});
      } else if (primary === pledge && chosen) {
        preferredId = chosen.id;
        const scopedCurrent = () => current() && chosen.stillExact();
        if (!scopedCurrent()) { recheck(); return; }
        openTestDevicePledge(chosen.id, {current:scopedCurrent, recheck, label:chosen.label});
      } else if (guidance) {
        openAboutModal({kind:"guide", topic:guidance, targets:targetList, current, recheck});
      } else {
        const selected = cleanup ? [cleanup] : targets;
        const scopedCurrent = () => current() && selected.every(t => t.stillExact());
        if (!scopedCurrent()) { recheck(); return; }
        openAboutModal({targets:selected, kind:cleanup ? "cleanup" : "setup", current:scopedCurrent, recheck});
      }
    };
    $("#run-readiness-recheck").onclick = recheck;
    backToPlan(); showAuxModal(dlg);
    ($("#run-readiness-repair") || $("#run-readiness-recheck")).focus();
    return true;
  }
  async function registerReviewedBundle(bundle) {
    const review = await api("integrations/import-preview", bundle);
    if (!review.review_digest || review.disposition === "blocked") {
      toast(review.reason, true);
      return null;
    }
    const details = [
      ...(review.platform ? [{ label: "Platform", value: review.platform }] : []),
      ...(review.package ? [{ label: "Package", value: review.package, mono: true }] : []),
      ...(review.integration_version ? [{ label: "Version", value: review.integration_version, mono: true }] : []),
    ];
    const files = Array.isArray(review.files) ? review.files : [];
    const confirmed = await window.pumaConfirmDialog({
      title: "Trust custom integration bundle?",
      message: review.reason || "Review this custom integration before registering it locally.",
      details,
      files,
      warnings: ["Custom code runs locally when selected. Register only code you trust."],
      confirmLabel: "Trust & register",
      cancelLabel: "Cancel",
      destructive: true,
    });
    if (!confirmed) return null;
    return api("integrations/import", { bundle, review_digest: review.review_digest });
  }

  async function watchCompatibility(batch, panel) {
    state.activeCompatibilityId = batch.id;
    $("#compat-stop-btn").hidden = false;
    try {
      while (["running", "cancelling"].includes(batch.state)) {
        if (panel?.isConnected) {
          const elapsed = Math.max(0, Math.floor((Date.now() - Date.parse(batch.started_at)) / 1000));
          panel.textContent = [
            batch.state === "cancelling" ? "Stopping" : batch.current_action || "Preparing compatibility test",
            Number.isFinite(elapsed) ? elapsed + "s" : "",
            batch.total ? batch.actions.length + "/" + batch.total + " assessed" : "",
          ].filter(Boolean).join(" · ");
        }
        await new Promise((resolve) => setTimeout(resolve, 500));
        batch = await api("compatibility-runs/" + encodeURIComponent(batch.id));
      }
      if (!batch.result) {
        if (panel?.isConnected) panel.textContent = batch.error || "The batch requires review.";
        playSound("execution", "review");
        toast(batch.error || "Compatibility batch requires review.");
        return null;
      }
      if (!panel?.isConnected) toast("Compatibility batch " + batch.state.replace("_", " ") + ".");
      return batch.result;
    } catch (error) {
      toast("Status unavailable. Stop remains available for this batch.", true);
      throw error;
    } finally {
      if (!["running", "cancelling"].includes(batch.state)) {
        state.activeCompatibilityId = "";
        $("#compat-stop-btn").hidden = true;
      }
    }
  }

  function renderPlannedEffects(plan, checked, mode, selectedIds = []) {
    const expanded = new Map();
    for (const node of plan.nodes) {
      if (node.kind === "action") expanded.set(node.id, { ...node, parentId: node.id });
      if (node.kind !== "blueprint") continue;
      for (const child of checked.blueprint_step_states?.[node.id] || []) {
        if (child.expanded_node_id) expanded.set(child.expanded_node_id, { ...child, parentId: node.id });
      }
    }
    const selected = mode === "selected" ? new Set(selectedIds) : null;
    const ordered = Array.isArray(checked.execution_plan) ? checked.execution_plan.flat() : [];
    const actions = ordered.flatMap(id => {
      const row = expanded.get(id);
      return row && (!selected || selected.has(id) || selected.has(row.parentId)) ? [{ ...row, id }] : [];
    });
    // Only interpret the checked scope. Do not substitute the whole board for an unavailable subset.
    const missing = !actions.length || ordered.some(id => !expanded.has(id)) ||
      (selected && [...selected].some(id => !actions.some(row => row.id === id || row.parentId === id)));
    const targets = new Map((checked.layers?.operational?.devices || []).map(row => [row.device_id, row]));
    const isSupervised = id => targets.get(id)?.transport_qualification === "supervised_bench";
    const phoneLabel = id => {
      const phone = state.devices.find(row => row.id === id);
      return phone ? runPhoneLabel(phone) : "Phone not established";
    };
    const rows = actions.slice(0, 24).map(row => {
      const app = state.apps?.[row.app_id];
      const action = app?.actions?.find(entry => entry.id === row.action_id);
      const resolved = checked.resolved_configs?.[row.id];
      const pinned = isSupervised(row.device_id) && app?.commit && app.commit === state.config?.native_distribution?.revision;
      let effect = "App effect not established.";
      if (pinned && row.app_id === "google_chrome" && row.action_id === "visit_url_new_tab" &&
          resolved?.inputs?.url_string === "about:blank") {
        effect = "Opens the blank page in a new Chrome tab, changing the tab state.";
      } else if (pinned && row.app_id === "settings" && row.action_id === "get_brightness") {
        effect = "Opens the display settings and reads the brightness setting.";
      } else if (state.stateModels?.[row.app_id]?.actions?.[row.action_id]?.effect === "state_changing") {
        effect = "The catalogue flags a possible app or device change; the exact effect is not established.";
      }
      const screenshot = resolved?.policies?.capture_screenshot;
      const capture = screenshot === true ? (isSupervised(row.device_id)
        ? "Step screenshot requested, but reviewed Normal runs require it off." : "Step screenshot requested.")
        : screenshot === false ? "Step screenshot not requested." : "Step screenshot setting not established.";
      const peer = row.target_device_id || resolved?.recipient_check?.target_device_id;
      const target = phoneLabel(row.device_id) + (peer ? " · Other phone: " + phoneLabel(peer) : "");
      // Deliberately exclude plan-supplied labels, URLs, message bodies and session inputs.
      return `<li><strong>${esc([app?.name, action?.label || "Action details not established"].filter(Boolean).join(" · "))}</strong>
        <small>${esc(target)}</small><small>${esc(effect)} ${esc(capture)}</small></li>`;
    }).join("");
    return `<section class="ic-check-section" aria-label="Planned effects and capture">
      <h3>Planned effects and capture</h3>
      <p>Starting can change the test phones. A driver session may temporarily change helper apps or settings. Canvas can save run and diagnostic logs locally.</p>
      ${rows ? `<ul class="ic-run-effect-list">${rows}</ul>` : ""}
      ${missing ? '<p>Some action or phone details are not established by this check.</p>' : ""}
      ${actions.length > 24 ? '<p>First 24 checked actions shown. Review the remaining steps in the plan.</p>' : ""}
      ${state.recActiveId && actions.some(row => isSupervised(row.device_id))
        ? '<p>Stop recording before a reviewed Normal phone run.</p>' : ""}
    </section>`;
  }

  function scopedPhoneList(rows) {
    if (!rows.length) return "<p>No assigned phones in this run.</p>";
    return "<p>Phones in this run:</p><ul>" + rows.map(row => {
      const d = state.devices.find(phone => phone.id === row.device_id);
      const label = d ? runPhoneLabel(d) : "Previously assigned phone (unavailable)";
      return `<li>${row.roles.length ? "<strong>" + esc(row.roles.join(" / ")) + "</strong>: " : ""}${esc(label)} · ${esc(row.uses.join(" and "))}</li>`;
    }).join("") + "</ul>";
  }

  function savedOwnedPlanInfo(info) {
    if (!info || info.schema !== "canvas.owned-saved-plan/1") return "";
    const steps = info.steps.length, links = info.dependencies.length;
    let explanation = "";
    if (info.blockers.includes("linked_physical_actions_not_qualified"))
      explanation = "This driver setup cannot run linked steps. Nothing will run, including the first step.";
    else if (info.blockers.includes("additional_physical_operation_not_qualified"))
      explanation = "This setup covers one reviewed action per phone, not another action on the same phone.";
    else if (info.blockers.length)
      explanation = "The saved plan is outside the actions covered by this driver setup.";
    else
      explanation = "The saved actions match the shape this setup can review.";
    return `<section id="saved-owned-plan-scope" aria-label="Saved run scope"><strong>Saved run scope</strong>
      <p>Revision ${Number(info.revision)} · ${steps} ${steps === 1 ? "step" : "steps"} · ${links} ${links === 1 ? "link" : "links"}. ${explanation}</p></section>`;
  }

  function confirmPhysicalRun(plan, mode, selectedIds, iterations, drift, phones, planReview, checked, opts = {}) {
    const dlg = $("#aux-dialog");
    if (dlg.open) dlg.close();
    dlg.classList.remove("ic-dialog-wide", "ic-dialog-wide-bp", "ic-dialog-wide-exec", "ic-dialog-wide-runs");
    const driftInfo = getVersionDriftInfo(checked);
    const initialPolicy = loadExecutionPolicy();
    const scope = mode === "selected" ? selectedIds.length + " selected steps"
      : (mode === "repeat" ? "Full plan × " + iterations : "Full plan");
    $("#aux-dialog-title").textContent = "Run on real phones?";
    $("#aux-dialog-body").innerHTML = `
      <p><strong>${esc(plan.name)}</strong> · revision ${Number(plan.revision)} · ${esc(scope)}</p>
      ${renderActiveRememberedExceptionsBannerHtml(driftInfo)}
      ${scopedPhoneList(phones)}
      ${savedOwnedPlanInfo(checked?.owned_plan)}
      ${planReview}
      ${renderExecutionPolicySelectorHtml(initialPolicy, "confirm-exec-policy")}
      ${renderPlannedEffects(plan, checked, mode, selectedIds)}
      <p>Nothing has started. By choosing Run on real phones, confirm that the test phones and accounts are authorised for these actions and the records they may create.</p>
      ${drift ? "<p>The app version differs from the saved pin. This run uses a one-time exploratory approval and does not qualify the version.</p>" : ""}
      ${opts.parentScenarioRunId ? `<p class="ic-muted" style="font-size:12px;">Linked to prior failed run: <code>${esc(opts.parentScenarioRunId)}</code></p>` : ""}
      <div class="ic-dialog-actions">
        <button type="button" id="cancel-live-btn" class="ic-pill">Cancel</button>
        <button type="button" id="confirm-live-btn" class="ic-pill ic-pill-run">Run on real phones</button>
      </div>`;
    const confirmPolicyCtl = bindExecutionPolicySelector($("#aux-dialog-body"), "confirm-exec-policy", () => playSound("ui", "tick"), { persistOnChange: false });
    return new Promise(resolve => {
      let accepted = false;
      dlg.addEventListener("close", () => resolve({
        accepted,
        executionPolicy: accepted ? saveExecutionPolicy(confirmPolicyCtl.getPolicy()) : normalizeExecutionPolicy(confirmPolicyCtl.getPolicy()),
      }), { once: true });
      bindForgetActiveExceptions($("#aux-dialog-body"), () => { dlg.close(); });
      $("#cancel-live-btn").onclick = () => dlg.close();
      $("#confirm-live-btn").onclick = () => { accepted = true; dlg.close(); };
      showAuxModal(dlg);
      $("#cancel-live-btn").focus();
    });
  }

  function supportsQuickRun(val) {
    const r = val?.normal_run_readiness;
    if (!r || hasStrictBenchProfile(val)) return false;
    return typeof r.quick_run_eligible === "boolean" ||
      typeof r.quick_run_available_with_pledge === "boolean" ||
      Array.isArray(r.quick_run_blockers) ||
      Array.isArray(r.quick_run_blocker_codes);
  }

  function formatDeviceTransport(dev) {
    const raw = String(dev?.transport || "").trim();
    if (dev?.platform === "ios") {
      const lower = raw.toLowerCase();
      if (lower === "usb" || lower.includes("wired")) return "USB";
      if (lower === "wireless" || lower === "wifi" || lower === "wi-fi" || lower.includes("network")) return "Wireless";
      if (lower === "offline") return "Offline";
      if (raw) return raw;
      return dev?.state === "device" ? "Connected (transport unverified)" : "";
    }
    return raw;
  }

  function iosReadinessSummaryLines(val, planForPhones, fallbackAppiumUrl = "") {
    const iosR = val?.layers?.operational?.ios_readiness;
    if (!iosR || !iosR.applicable) return null;
    const isMac = state.config?.host_platform === "darwin" || iosR.host_is_macos === true;
    const hostLabel = isMac
      ? "macOS (darwin)"
      : (iosR.host_os || state.config?.host_platform || "non-macOS");
    const iosPhones = collectQuickRunPhones(planForPhones, val)
      .filter(p => p.device?.platform === "ios");
    const phoneSummary = iosPhones.length
      ? iosPhones.map(p => {
          const st = p.device?.state === "device" ? "connected" : (p.device?.state || "offline");
          const tr = formatDeviceTransport(p.device);
          return `${p.label} (${st}${tr ? ` · ${tr}` : ""})`;
        }).join(", ")
      : "No iPhone assigned yet";
    const nodeEvals = Object.values(iosR.nodes || {});
    const firstHost = nodeEvals.find(n => n?.host_prerequisites)?.host_prerequisites || null;
    const appiumUrl = firstHost?.appium_url || nodeEvals.find(n => n?.appium_url)?.appium_url || fallbackAppiumUrl || "http://127.0.0.1:4723";
    const appiumState = firstHost?.appium_ready === true
      ? "reachable & ready"
      : (firstHost?.appium_reachable === true
          ? "reachable (not ready)"
          : (firstHost?.appium_reachable === false ? "unreachable" : "not checked"));
    const codes = Array.isArray(iosR.blocking_codes) ? iosR.blocking_codes : [];
    return { isMac, hostLabel, phoneSummary, appiumUrl, appiumState, codes };
  }

  function quickRunBlockerInfo(code, appiumUrl = "", contextInfo = {}) {
    const url = appiumUrl || "http://127.0.0.1:4723";
    const isMac = Boolean(contextInfo.isMac ?? (
      state.config?.host_platform === "darwin" ||
      contextInfo.iosReadiness?.host_is_macos === true
    ));
    const iosHostEntry = isMac
      ? {
          title: "macOS iOS readiness check incomplete",
          next: `Verify Xcode (xcrun, xcodebuild), Appium XCUITest at ${url}, and iPhone trust state, then check again.`,
        }
      : {
          title: "iOS requires a macOS host",
          next: "iOS actions can be planned and exported here; live iOS runs require a macOS host with Xcode and Appium XCUITest.",
        };
    const map = {
      offline: {
        title: "Assigned phone is offline",
        next: isMac
          ? "Reconnect the phone, unlock it (trust on iPhone if prompted), and run discovery in Phones."
          : "Reconnect the phone via USB ADB, unlock it, and run discovery in Phones.",
      },
      appium_not_ready: {
        title: "Appium is not ready",
        next: `Start or restart Appium and confirm it reports ready at ${url}.`,
      },
      appium_unreachable: {
        title: "Appium is not reachable",
        next: `Start Appium (for example: appium --port 4723) so it responds at ${url}.`,
      },
      appium_not_found: {
        title: "Appium was not found",
        next: `Install or start Appium so it listens at ${url}.`,
      },
      cleanup_required: {
        title: "Strict bench cleanup check needed",
        next: "Normal runs never wipe or reset phones. Formal cleanup checks only block reuse when a strict bench profile is active — check the phone screen is idle, then confirm below.",
      },
      hardware_identity_missing: {
        title: "Phone hardware serial is missing",
        next: "Re-scan the connected phone in Phones to record its hardware serial or UDID.",
      },
      ios_host: iosHostEntry,
      ios_host_not_macos: iosHostEntry,
      ios_xcrun_missing: {
        title: "Xcode Command Line Tools missing (xcrun)",
        next: "Install Xcode Command Line Tools on this macOS host (xcode-select --install) so xcrun is on PATH.",
      },
      ios_xcodebuild_missing: {
        title: "Xcode build tool missing (xcodebuild)",
        next: "Install Xcode and select it with xcode-select so xcodebuild is on PATH.",
      },
      ios_appium_unreachable: {
        title: "Appium is not reachable",
        next: `Start Appium on this Mac (for example: appium --port 4723) so it responds at ${url}. WebDriverAgent starts on demand when a session opens (ports 8200–8999 do not listen beforehand).`,
      },
      ios_appium_not_ready: {
        title: "Appium is not ready",
        next: `Inspect Appium server status and logs until ${url}/status reports ready=true. WebDriverAgent starts on demand when a session opens.`,
      },
      ios_xcuitest_missing: {
        title: "Appium XCUITest driver missing",
        next: "Install the XCUITest driver on this Mac (appium driver install xcuitest), restart Appium, and check again.",
      },
      ios_python_unhealthy: {
        title: "Canvas Python environment needs repair",
        next: "Launch Canvas with the managed .venv Python interpreter (for example: scripts/mac_launch_rc4.sh) and check again.",
      },
      ios_device_offline: {
        title: "iPhone is offline or not trusted",
        next: "Connect and unlock the iPhone, accept Trust This Computer directly on the phone if prompted (Canvas never dismisses consent dialogs automatically), then scan connected phones.",
      },
      ios_device_origin_unverified: {
        title: "iPhone origin is not verified",
        next: "Re-scan connected phones on this Mac via Xcode/CoreDevice so the physical iPhone origin is verified.",
      },
      ios_device_ambiguous: {
        title: "iPhone identity needs confirmation",
        next: "Resolve the ambiguous iOS device identity match in Phones before running.",
      },
      ios_action_unsupported: {
        title: "iOS action unsupported on target",
        next: "Choose a supported iOS app or action compatible with this target device.",
      },
      ios_consent_required: {
        title: "Test-device confirmation required",
        next: "Confirm the assigned iPhone is a dedicated test device before dispatch. Handle any on-phone trust prompts manually.",
      },
      ios_signing_unconfigured: {
        title: "WebDriverAgent signing not configured",
        next: "Configure Apple Development signing for WebDriverAgent on this Mac before starting a physical iPhone cold start.",
      },
      ios_run_state_not_idle: {
        title: "iPhone run state is not idle",
        next: "Wait for the device run state to return to idle or clear the hold before starting another run.",
      },
      missing_app: {
        title: "Required app is missing",
        next: "Install the required app on the assigned phone, then refresh phone inventory.",
      },
      unscanned: {
        title: "Apps have not been scanned on the phone",
        next: "Open Phones and scan the installed apps on the assigned phone before running.",
      },
      reconciliation_pending: {
        title: "Phone identity needs confirmation",
        next: "Resolve the pending identity match in Phones before running.",
      },
      identity_unresolved: {
        title: "Phone identity needs confirmation",
        next: "Resolve the pending identity match in Phones before running.",
      },
      pending_reconciliation: {
        title: "Phone identity needs confirmation",
        next: "Resolve the pending identity match in Phones before running.",
      },
      origin_invalid: {
        title: "Phone origin is not verified as physical",
        next: isMac
          ? "Re-scan the connected phone in Phones so its physical origin is verified."
          : "Re-scan the connected phone via USB ADB in Phones so its physical origin is verified.",
      },
      mixed_origins: {
        title: "Mixed Demo and physical targets",
        next: "Assign either all physical phones or all Demo fixtures in this plan.",
      },
      mixed_targets: {
        title: "Mixed Demo and physical targets",
        next: "Assign either all physical phones or all Demo fixtures in this plan.",
      },
      discovery_only: {
        title: "Discovery-only mode is active",
        next: "Restart Canvas without discovery-only mode to run plans on real phones.",
      },
      validation_error: {
        title: "Plan has validation errors",
        next: "Fix the highlighted issues in your plan, then check again.",
      },
      pledge_required: {
        title: "Test-phone confirmation required",
        next: "Confirm the assigned phone is a dedicated test device before running.",
      },
      recording_active: {
        title: "Recording is active",
        next: "Stop the active recording session before starting a run.",
      },
      manual_activity: {
        title: "Manual step in this plan",
        next: "Remove or handle the manual step separately before running automatically.",
      },
    };
    const key = String(code || "").trim();
    if (Object.hasOwn(map, key)) return map[key];
    const lower = key.toLowerCase();
    if (lower.includes("hardware serial") || lower.includes("hardware identity")) return map.hardware_identity_missing;
    if (lower.includes("appium") && lower.includes("not ready")) return map.appium_not_ready;
    if (lower.includes("appium") && (lower.includes("not reachable") || lower.includes("unreachable"))) return map.appium_unreachable;
    if (lower.includes("appium") && lower.includes("not found")) return map.appium_not_found;
    if (lower.includes("cleanup review") || lower.includes("cleanup hold")) return map.cleanup_required;
    if (lower.includes("ios") && lower.includes("xcrun")) return map.ios_xcrun_missing;
    if (lower.includes("ios") && lower.includes("xcodebuild")) return map.ios_xcodebuild_missing;
    if (lower.includes("xcuitest")) return map.ios_xcuitest_missing;
    if (lower.includes("signing") && lower.includes("web") || lower.includes("signing_unconfigured")) return map.ios_signing_unconfigured;
    if (!isMac && lower.includes("ios") && (lower.includes("unavailable") || lower.includes("macos") || lower.includes("windows host"))) return map.ios_host_not_macos;
    if (lower.includes("required app") && (lower.includes("not found") || lower.includes("missing"))) return map.missing_app;
    if (lower.includes("not been scanned") || lower.includes("unscanned")) return map.unscanned;
    if (lower.includes("identity conflict") || lower.includes("identity ambiguity") || lower.includes("reconciliation")) return map.reconciliation_pending;
    if (lower.includes("origin is not verified")) return map.origin_invalid;
    if (lower.includes("mix synthetic and physical") || lower.includes("mixed demo")) return map.mixed_origins;
    if (lower.includes("discovery only")) return map.discovery_only;
    if (lower.includes("validation errors")) return map.validation_error;
    if (lower.includes("offline") || lower.includes("not connected")) return map.offline;
    const label = key.replaceAll("_", " ").replace(/^./, ch => ch.toUpperCase()) || "Run check needs attention";
    return { title: label, next: "Check your connected phone, Appium, and plan inputs, then try again." };
  }

  function normalizeQuickRunBlockerCode(code, isMac = false) {
    const key = String(code || "").trim();
    const lower = key.toLowerCase();
    const exact = new Set([
      "offline", "appium_not_ready", "appium_unreachable", "appium_not_found",
      "cleanup_required", "hardware_identity_missing", "ios_host",
      "ios_host_not_macos", "ios_xcrun_missing", "ios_xcodebuild_missing",
      "ios_appium_unreachable", "ios_appium_not_ready", "ios_xcuitest_missing",
      "ios_python_unhealthy", "ios_device_offline", "ios_device_origin_unverified",
      "ios_device_ambiguous", "ios_action_unsupported", "ios_consent_required",
      "ios_signing_unconfigured", "ios_run_state_not_idle",
      "missing_app", "unscanned", "reconciliation_pending", "identity_unresolved",
      "pending_reconciliation", "origin_invalid", "mixed_origins", "mixed_targets",
      "discovery_only", "validation_error", "pledge_required", "recording_active",
      "manual_activity",
    ]);
    if (exact.has(key)) return key;
    if (lower.includes("hardware serial") || lower.includes("hardware identity")) return "hardware_identity_missing";
    if (lower.includes("cleanup review") || lower.includes("cleanup hold")) return "cleanup_required";
    if (!isMac && lower.includes("ios") && (lower.includes("unavailable") || lower.includes("macos") || lower.includes("windows host"))) return "ios_host_not_macos";
    if (lower.includes("not been scanned") || lower.includes("unscanned")) return "unscanned";
    if (lower.includes("offline") || lower.includes("not connected")) return "offline";
    return key;
  }

  function collectQuickRunPhones(plan, val) {
    const byId = new Map();
    const ensure = (id) => {
      if (!id) return null;
      if (!byId.has(id)) {
        const dev = state.devices.find(d => d.id === id) || null;
        byId.set(id, {
          device_id: id,
          device: dev,
          label: dev ? runPhoneLabel(dev) : `Phone · ID …${String(id).slice(-6)}`,
          roles: new Set(),
        });
      }
      return byId.get(id);
    };
    for (const row of (val?.layers?.operational?.devices || [])) ensure(row.device_id);
    for (const node of (plan?.nodes || [])) {
      if (node.kind === "blueprint") {
        const bindings = node.blueprint?.role_bindings || {};
        for (const [roleId, devId] of Object.entries(bindings)) {
          const entry = ensure(devId);
          if (!entry) continue;
          const role = node.blueprint?.pinned_snapshot?.roles?.find(r => r.id === roleId);
          entry.roles.add(role?.label || roleId);
        }
      } else {
        if (node.device_id) {
          const entry = ensure(node.device_id);
          if (entry && node.label) entry.roles.add(node.label);
        }
        if (node.target_device_id) {
          const entry = ensure(node.target_device_id);
          if (entry && node.label) entry.roles.add(`${node.label} (recipient)`);
        }
      }
    }
    return [...byId.values()].map(item => ({ ...item, roles: [...item.roles] }));
  }

  function activateRun(srun) {
    state.activeRunId = srun.id;
    state.lastRunId = srun.id;
    state.activeRun = srun;
    state.bpActiveRep = {};
    closeExecNodePopover();
    $("#run-btn").hidden = true;
    $("#run-mode-btn").hidden = true;
    $("#logs-btn").hidden = false;
    $("#cancel-btn").hidden = !(["running", "cancelling", "awaiting_intervention"].includes(srun.state) || isRunAwaitingIntervention(srun));
    renderCanvas();
    syncInterventionFromRun(srun);
    playSound("execution", "start");
    startRunPolling();
  }

  function renderTeardownWarningsHtml(readiness) {
    const warnings = Array.isArray(readiness?.teardown_warnings) ? readiness.teardown_warnings : [];
    if (!warnings.length) return "";
    const lines = warnings.map((item) => {
      if (item && typeof item === "object") {
        const dev = item.device_id ? state.devices.find((d) => d.id === item.device_id) : null;
        const phoneName = item.phone || item.alias || (dev ? runPhoneLabel(dev) : (item.device_id ? `Phone · ID …${String(item.device_id).slice(-6)}` : "this phone"));
        return `Previous Appium session didn't close cleanly on ${phoneName} — check the screen is idle, then continue.`;
      }
      const raw = String(item || "").trim();
      if (!raw) return "";
      return /didn.?t close cleanly|did not close cleanly/i.test(raw)
        ? raw
        : `Previous Appium session didn't close cleanly — ${raw}`;
    }).filter(Boolean);
    if (!lines.length) return "";
    return `<section class="ic-quick-run-teardown-notice" role="status" aria-label="Previous session notice" style="background:var(--ic-warn-wash);border:1px solid var(--ic-warn-border);color:var(--ic-warn-ink);border-radius:8px;padding:8px 10px;margin:8px 0;font-size:12.5px;">
      ${lines.map((msg) => `<div>${esc(msg)}</div>`).join("")}
      <div style="margin-top:4px;opacity:0.9;">Normal runs never wipe or reset phones, so you can continue once the screen looks idle.</div>
    </section>`;
  }

  function showQuickRunBlockers(val, context, planContext) {
    const dlg = $("#aux-dialog");
    const body = $("#aux-dialog-body");
    dlg.classList.remove("ic-dialog-wide", "ic-dialog-wide-bp", "ic-dialog-wide-exec", "ic-dialog-wide-runs");
    const readiness = val?.normal_run_readiness || {};
    const iosReadiness = val?.layers?.operational?.ios_readiness || null;
    const isMac = state.config?.host_platform === "darwin" || iosReadiness?.host_is_macos === true;
    const appiumUrl = readiness.appium_url || "";
    const blockerCodes = Array.isArray(readiness.quick_run_blocker_codes) ? readiness.quick_run_blocker_codes : [];
    const blockers = Array.isArray(readiness.quick_run_blockers) ? readiness.quick_run_blockers : [];
    const iosBlockingCodes = (iosReadiness?.applicable && Array.isArray(iosReadiness.blocking_codes))
      ? iosReadiness.blocking_codes
      : [];
    const seedList = blockerCodes.length ? [...blockerCodes] : [...blockers];
    const seenNorm = new Set(seedList.map(c => normalizeQuickRunBlockerCode(c, isMac)));
    for (const ic of iosBlockingCodes) {
      const normIc = normalizeQuickRunBlockerCode(ic, isMac);
      if (!seenNorm.has(normIc)) {
        seenNorm.add(normIc);
        seedList.push(ic);
      }
    }
    const rawList = isMac && seedList.some(c => {
      const n = normalizeQuickRunBlockerCode(c, isMac);
      return n.startsWith("ios_") && n !== "ios_host" && n !== "ios_host_not_macos";
    })
      ? seedList.filter(c => {
          const n = normalizeQuickRunBlockerCode(c, isMac);
          return n !== "ios_host" && n !== "ios_host_not_macos";
        })
      : seedList;
    const codeSet = new Set(rawList.map(c => normalizeQuickRunBlockerCode(c, isMac)));
    const items = rawList.map(code => quickRunBlockerInfo(code, appiumUrl, { isMac, iosReadiness }));
    const draftFixes = (val?.errors || []).map(err => ({ err, repair: exactDraftRepair(err) })).filter(x => x.repair);
    if (!items.length && draftFixes.length) {
      for (const { repair } of draftFixes) {
        items.push({ title: repair.title, next: "Open this field in the plan editor and update it." });
      }
    }
    if (!items.length) {
      for (const err of (val?.errors || []).slice(0, 6)) {
        items.push({
          title: err.display_message || err.message || "Plan check needs attention",
          next: "Update the plan or device setup, then check again.",
        });
      }
    }
    if (!items.length) {
      items.push({
        title: "Not ready to run yet",
        next: isMac
          ? "Verify a phone is connected and trusted and Appium is running."
          : "Verify a phone is connected via USB ADB and Appium is running.",
      });
    }
    const planForPhones = planContext?.plan || state.scenario;
    const iosCtx = iosReadinessSummaryLines(val, planForPhones, appiumUrl);
    const driftInfo = getVersionDriftInfo(val);
    const showDriftDetails = driftInfo.hasUnknownOrConflicting || driftInfo.hasStale || driftInfo.hasUnapprovedDrift;
    const heldPhones = (codeSet.has("cleanup_required") && !hasStrictBenchProfile(val))
      ? (() => {
          const opDevices = val?.layers?.operational?.devices || [];
          const flagged = opDevices.filter(d =>
            d.cleanup_review?.quarantine_pending === true ||
            d.cleanup_review?.state === "needs_independent_cleanup_review"
          );
          const ids = flagged.length
            ? flagged.map(d => d.device_id)
            : collectQuickRunPhones(planForPhones, val).map(p => p.device_id);
          return [...new Set(ids.filter(Boolean))].map(id => {
            const dev = state.devices.find(d => d.id === id);
            return { id, label: dev ? runPhoneLabel(dev) : `Phone · ID …${String(id).slice(-6)}` };
          });
        })()
      : [];
    const showScanBtn = codeSet.has("offline") || codeSet.has("unscanned") || codeSet.has("hardware_identity_missing")
      || codeSet.has("ios_device_offline") || codeSet.has("ios_device_origin_unverified") || codeSet.has("ios_device_ambiguous");
    const showIosExportBtn = !isMac && (codeSet.has("ios_host") || codeSet.has("ios_host_not_macos"));
    const iosContextHtml = iosCtx
      ? `<div class="ic-quick-run-ios-context ic-muted" style="margin:0 0 10px;padding:8px 10px;border:1px solid var(--ic-border, rgba(0,0,0,0.12));border-radius:8px;font-size:12px;">
          <div><strong>Host:</strong> ${esc(iosCtx.hostLabel)} · <strong>iPhone:</strong> ${esc(iosCtx.phoneSummary)}</div>
          <div><strong>Appium:</strong> <code>${esc(iosCtx.appiumUrl)}</code> (${esc(iosCtx.appiumState)})${iosCtx.codes.length ? ` · <strong>Codes:</strong> ${iosCtx.codes.map(c => `<code>${esc(c)}</code>`).join(" ")}` : ""}</div>
          <div>WebDriverAgent starts on demand on a per-UDID port (8200–8999) when a session opens; it does not listen beforehand.</div>
        </div>`
      : "";
    const quickActionButtons = [
      ...heldPhones.map(p =>
        `<button type="button" class="ic-btn-xs" data-qr-clear-hold="${esc(p.id)}">Phone looks idle — continue${heldPhones.length > 1 ? ` (${esc(p.label)})` : ""}</button>`
      ),
      showScanBtn ? `<button type="button" id="qr-scan-phones-btn" class="ic-btn-xs">Scan connected phones</button>` : "",
      showIosExportBtn ? `<button type="button" id="qr-export-portable-btn" class="ic-btn-xs">Export portable plan (.json)</button>` : "",
    ].filter(Boolean).join(" ");
    $("#aux-dialog-title").textContent = "Cannot start run yet";
    body.innerHTML = `
      <div class="ic-quick-run-banner">
        <strong>Fix ${items.length === 1 ? "this item" : `${items.length} items`} before running</strong>
        ${appiumUrl ? `<span class="ic-muted">Appium URL: <code>${esc(appiumUrl)}</code></span>` : ""}
      </div>
      ${iosContextHtml}
      ${renderActiveRememberedExceptionsBannerHtml(driftInfo)}
      ${showDriftDetails ? `<div style="margin-bottom:10px;">${renderVersionMismatchItemsHtml(driftInfo, { maxHeight: "160px" })}</div>` : ""}
      ${renderTeardownWarningsHtml(readiness)}
      <ul class="ic-quick-run-checklist">
        ${items.map(item => `<li><strong>${esc(item.title)}</strong><div class="ic-muted">${esc(item.next)}</div></li>`).join("")}
      </ul>
      ${quickActionButtons ? `<div class="ic-quick-run-discover-actions" style="margin-bottom:10px;">${quickActionButtons}</div>` : ""}
      <p id="qr-blockers-status" class="ic-muted" role="status" aria-live="polite"></p>
      <p class="ic-muted">Normal runs never wipe or reset phones. Need setup steps? <a href="/help.html" target="_blank" rel="noopener">Open help guide</a></p>
      <div class="ic-dialog-actions">
        <button type="button" id="qr-blockers-close" class="ic-pill">Return to plan</button>
        ${draftFixes.length ? `<button type="button" id="qr-blockers-fix" class="ic-pill">${esc(draftFixes[0].repair.mapping ? "Open device field" : "Open input")}</button>` : ""}
        <button type="button" id="qr-blockers-recheck" class="ic-pill ic-pill-run">Check again</button>
      </div>
    `;
    const statusEl = $("#qr-blockers-status");
    const rerunScope = () => planContext?.selectedIds?.length ? planContext.selectedIds : null;
    bindForgetActiveExceptions(body, () => {
      dlg.close();
      void runScenario(rerunScope());
    });
    for (const btn of body.querySelectorAll("[data-qr-clear-hold]")) {
      btn.onclick = async () => {
        const did = btn.dataset.qrClearHold;
        btn.disabled = true;
        if (statusEl) statusEl.textContent = "Updating phone status…";
        try {
          await api(`devices/${encodeURIComponent(did)}/clear-direct-hold`, {
            confirm: true,
            reason: "Operator confirmed phone state in Quick Run",
          });
          playSound("devices", "hold_cleared");
          dlg.close();
          void runScenario(rerunScope());
        } catch (err) {
          if (statusEl) statusEl.textContent = err?.message || "Could not update phone status.";
          toast(err?.message || "Could not update phone status.", true);
          if (btn.isConnected) btn.disabled = false;
        }
      };
    }
    if ($("#qr-scan-phones-btn")) {
      $("#qr-scan-phones-btn").onclick = async () => {
        const btn = $("#qr-scan-phones-btn");
        btn.disabled = true;
        if (statusEl) statusEl.textContent = "Scanning connected phones…";
        try {
          const scanned = await api("discover", {});
          if (Array.isArray(scanned)) state.devices = scanned;
          else {
            const refreshed = await api("devices");
            if (Array.isArray(refreshed)) state.devices = refreshed;
          }
          const discStatus = await api("discovery-status").catch(() => null);
          if (discStatus && typeof discStatus === "object") {
            state.lastDiscoveryStatus = discStatus;
            const warns = [];
            if (discStatus.ios?.status === "error" || discStatus.ios?.status === "unavailable") {
              warns.push(`iOS discovery ${discStatus.ios.status}${discStatus.ios.error ? `: ${discStatus.ios.error}` : ""}`);
            }
            if (discStatus.adb?.status === "error" || discStatus.adb?.status === "unavailable") {
              warns.push(`ADB discovery ${discStatus.adb.status}${discStatus.adb.error ? `: ${discStatus.adb.error}` : ""}`);
            }
            if (warns.length) toast(warns.join(" · "), false);
          }
          const recs = await api("reconciliations?status=pending").catch(() => null);
          if (Array.isArray(recs)) state.pendingReconciliations = recs;
          renderCanvas();
          dlg.close();
          void runScenario(rerunScope());
        } catch (err) {
          if (statusEl) statusEl.textContent = err?.message || "Could not scan connected phones.";
          toast(err?.message || "Could not scan connected phones.", true);
          if (btn.isConnected) btn.disabled = false;
        }
      };
    }
    if ($("#qr-export-portable-btn")) {
      $("#qr-export-portable-btn").onclick = () => {
        dlg.close();
        ($("#export-portable-btn") || $("#export-json-btn"))?.click();
      };
    }
    $("#qr-blockers-close").onclick = () => { dlg.close(); $("#run-btn")?.focus(); };
    if ($("#qr-blockers-fix")) {
      $("#qr-blockers-fix").onclick = () => {
        dlg.close();
        const fix = draftFixes[0].repair;
        if (fix.mapping && !state.devices.length) $("#device-pill")?.click();
        else void openNodeConfig(fix.node.id, { focusField: fix.field });
      };
    }
    $("#qr-blockers-recheck").onclick = () => {
      dlg.close();
      void runScenario(rerunScope());
    };
    showAuxModal(dlg);
    $("#qr-blockers-recheck").focus();
  }

  function openQuickRunDialog(plan, val, mode, selectedIds, iterations, planContext, context, opts = {}) {
    const dlg = $("#aux-dialog");
    const body = $("#aux-dialog-body");
    dlg.classList.remove("ic-dialog-wide", "ic-dialog-wide-bp", "ic-dialog-wide-exec", "ic-dialog-wide-runs");
    const readiness = val?.normal_run_readiness || {};
    const driftInfo = getVersionDriftInfo(val);
    const parentScenarioRunId = String(opts.parentScenarioRunId || "");
    const initialRememberedIds = Array.isArray(opts.rememberedExceptionIds) ? opts.rememberedExceptionIds.filter(Boolean) : [];
    const strictBench = hasStrictBenchProfile(val);
    const missingPledges = Array.isArray(readiness.quick_run_missing_pledges)
      ? readiness.quick_run_missing_pledges.filter(Boolean)
      : [];
    const missingSet = new Set(missingPledges);
    const nonApprovableDrift = driftInfo.hasUnknownOrConflicting || driftInfo.hasStale;
    const needsDriftDecision = driftInfo.hasUnapprovedDrift || Boolean(readiness.quick_run_drift && !driftInfo.activeRemembered.length);
    const canApproveOnce = needsDriftDecision && !nonApprovableDrift && (driftInfo.fromSummary ? driftInfo.exceptionEligible : true) && !driftInfo.blockingOther.length;
    const canRememberDrift = canApproveOnce && driftInfo.rememberEligible && !strictBench;
    const rememberBlockReason = strictBench
      ? "Disabled when a strict bench profile is active."
      : (driftInfo.rememberIneligibleReason || "Not eligible for remembering.");
    const isDirty = !plan.id || isScenarioDirty();
    const phones = collectQuickRunPhones(plan, val);
    for (const devId of missingPledges) {
      if (!phones.some(p => p.device_id === devId)) {
        const dev = state.devices.find(d => d.id === devId) || null;
        phones.push({
          device_id: devId,
          device: dev,
          label: dev ? runPhoneLabel(dev) : `Phone · ID …${String(devId).slice(-6)}`,
          roles: [],
        });
      }
    }
    const scopeLabel = mode === "selected"
      ? `${selectedIds.length} selected ${selectedIds.length === 1 ? "step" : "steps"}`
      : (mode === "repeat" ? `Full plan × ${iterations}` : "Full plan");
    const appiumUrl = readiness.appium_url || "";
    const hasIosInRun = Boolean(val?.layers?.operational?.ios_readiness?.applicable) || phones.some(p => p.device?.platform === "ios");
    const phonesHtml = phones.length
      ? `<section class="ic-check-section" aria-label="Phones in this run">
          <h3>Phones in this run</h3>
          <ul class="ic-driver-checks">${phones.map(p => {
            const dev = p.device;
            const isIos = dev?.platform === "ios";
            const needsConfirm = missingSet.has(p.device_id);
            const needsSerialInput = needsConfirm && !dev?.serial;
            const transportLabel = formatDeviceTransport(dev);
            const meta = [p.roles.join(" · "), dev?.serial || "", transportLabel].filter(Boolean).join(" · ");
            const serialLabel = isIos ? `iOS UDID for ${esc(p.label)}` : `ADB serial number for ${esc(p.label)}`;
            const serialPlaceholder = isIos ? "Enter exact iOS UDID" : "Enter exact device serial";
            const badge = needsConfirm
              ? `<span class="ic-badge-pill ic-st-stale">Confirm below</span>`
              : `<span class="ic-badge-pill ic-st-tested">Confirmed</span>`;
            return `<li>
              <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
                <span><strong>${esc(p.label)}</strong>${meta ? ` <span class="ic-muted">${esc(meta)}</span>` : ""}</span>
                ${badge}
              </div>
              ${needsSerialInput ? `<div class="ic-field"><label>${serialLabel}</label><input type="text" data-qr-pledge-serial="${esc(p.device_id)}" autocomplete="off" placeholder="${serialPlaceholder}"></div>` : ""}
            </li>`;
          }).join("")}</ul>
          ${missingPledges.length ? `<label class="ic-quick-run-inline-check">
            <input type="checkbox" id="qr-pledge-all-check">
            <span>I confirm the phones listed above are dedicated test phones.</span>
          </label>` : ""}
        </section>`
      : "";
    const driftCheckHtml = needsDriftDecision ? `
      <section class="ic-quick-run-checklist" aria-label="Version mismatch review" style="display:flex;flex-direction:column;gap:8px;">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
          <strong>Version mismatch review</strong>
          <span class="ic-muted" style="font-size:12px;">Both pinned and observed versions remain in run evidence.</span>
        </div>
        ${renderBlockingOtherReasonsHtml(driftInfo)}
        ${renderVersionMismatchItemsHtml(driftInfo, { maxHeight: "170px" })}
        ${nonApprovableDrift ? `<p style="margin:0;color:var(--puma-bad);font-size:12px;">Unknown, stale, or conflicting version readings cannot be approved as exploratory exceptions. Refresh discovery and check again.</p>` : ""}
        ${canApproveOnce ? `
          <fieldset style="border:1px solid var(--puma-border);border-radius:7px;padding:8px 10px;margin:0;display:flex;flex-direction:column;gap:5px;">
            <legend style="font-size:12px;font-weight:600;padding:0 4px;">Choose approval for this mismatch</legend>
            <label class="ic-field-inline" style="margin:0;">
              <input type="radio" name="qr-drift-choice" id="qr-drift-once" value="once">
              <span><strong>Run once</strong> — one-use approval for this run only (next run prompts again)</span>
            </label>
            <label class="ic-field-inline" style="margin:0;${canRememberDrift ? "" : "opacity:0.75;"}">
              <input type="radio" name="qr-drift-choice" id="qr-drift-remember" value="remember"${canRememberDrift ? "" : " disabled"}>
              <span><strong>Remember for this configuration</strong> (30 days)${canRememberDrift ? "" : ` — ${esc(rememberBlockReason)}`}</span>
            </label>
            <div id="qr-remember-scope-wrap" hidden>${renderRememberScopeDisclosureHtml(driftInfo, 30)}</div>
          </fieldset>` : ""}
      </section>` : "";
    const primaryLabel = isDirty ? "Save and start run" : "Start run";
    const initialPolicy = loadExecutionPolicy();
    $("#aux-dialog-title").textContent = "Confirm phone run";
    body.innerHTML = `
      <div class="ic-quick-run-banner">
        <span class="ic-badge-pill ${nonApprovableDrift ? "ic-st-stale" : "ic-st-tested"}">${nonApprovableDrift ? "Version check blocked" : "Ready to run"}</span>
        <strong>${esc(plan.name || "Untitled plan")}</strong>
        <span>${plan.id ? `rev ${Number(plan.revision)}` : "Unsaved draft"}${plan.id && isDirty ? " · unsaved changes" : ""} · ${esc(scopeLabel)}</span>
        ${appiumUrl ? `<span class="ic-muted">Appium: <code>${esc(appiumUrl)}</code></span>` : ""}
      </div>
      ${parentScenarioRunId ? `<p class="ic-muted" style="margin:4px 0;font-size:12px;">Linked to prior failed run: <code>${esc(parentScenarioRunId)}</code></p>` : ""}
      ${renderActiveRememberedExceptionsBannerHtml(driftInfo)}
      ${renderTeardownWarningsHtml(readiness)}
      <p class="ic-muted" style="margin:6px 0 8px;">Normal runs never wipe or reset phones.${hasIosInRun ? " WebDriverAgent starts on demand on a per-UDID port (8200–8999) when an iOS session opens." : ""}</p>
      ${phonesHtml}
      ${driftCheckHtml}
      ${renderExecutionPolicySelectorHtml(initialPolicy, "qr-exec-policy")}
      <details class="ic-run-check-details" style="margin-top:6px;">
        <summary>Plan &amp; version details</summary>
        ${renderRunPlanReview(state, val, { ...planContext, draft: isDirty })}
        ${renderBlueprintPlanReview(plan, val, mode === "selected" ? selectedIds : null)}
        ${renderCleanAppVersionSection(val, pinPhoneLabel, { liveCheck: true })}
      </details>
      <section class="ic-quick-run-discover" aria-label="Things you can configure">
        <h3>Things you can configure</h3>
        <div class="ic-quick-run-discover-actions">
          <button type="button" class="ic-btn-xs" data-qr-open-defaults="all">Defaults and profiles</button>
          <button type="button" class="ic-btn-xs" data-qr-open-defaults="version-pin">Version pinning</button>
          <button type="button" class="ic-btn-xs" data-qr-open-exceptions="1">Saved version exceptions</button>
          <a href="/help.html#strict-bench" target="_blank" rel="noopener">Strict bench profiles</a>
          <a href="/help.html" target="_blank" rel="noopener">Help guide</a>
        </div>
      </section>
      <p id="qr-status" class="ic-muted" role="status" aria-live="polite"></p>
      <div class="ic-dialog-actions">
        <button type="button" id="qr-cancel-btn" class="ic-pill">Cancel</button>
        <button type="button" id="qr-run-btn" class="ic-pill ic-pill-run"${nonApprovableDrift ? " disabled" : ""}>${esc(primaryLabel)}</button>
      </div>
    `;
    const qrPolicyCtl = bindExecutionPolicySelector(body, "qr-exec-policy", () => playSound("ui", "tick"), { persistOnChange: false });
    bindForgetActiveExceptions(body, () => {
      dlg.close();
      void runScenario(mode === "selected" ? selectedIds : null, "", { parentScenarioRunId });
    });
    const pledgeAllBox = $("#qr-pledge-all-check");
    pledgeAllBox?.addEventListener("change", () => {
      playSound("ui", pledgeAllBox.checked ? "tick" : "untick");
    });
    const onceRadio = $("#qr-drift-once");
    const rememberRadio = $("#qr-drift-remember");
    const scopeWrap = $("#qr-remember-scope-wrap");
    const runBtn = $("#qr-run-btn");
    const syncDriftChoiceUi = () => {
      if (scopeWrap) scopeWrap.hidden = !rememberRadio?.checked;
      if (runBtn && !nonApprovableDrift) {
        if (rememberRadio?.checked) runBtn.textContent = isDirty ? "Save, remember & start run" : "Remember & start run";
        else runBtn.textContent = primaryLabel;
      }
    };
    onceRadio?.addEventListener("change", () => { playSound("ui", "tick"); syncDriftChoiceUi(); });
    rememberRadio?.addEventListener("change", () => { playSound("ui", "tick"); syncDriftChoiceUi(); });
    for (const btn of body.querySelectorAll("[data-qr-open-defaults]")) {
      btn.onclick = () => {
        dlg.close();
        void openDefaultsModal("", "", {
          focusId: btn.dataset.qrOpenDefaults === "version-pin" ? "def-ver" : "",
          backLabel: "Back to Run",
          onBack: () => { void runScenario(mode === "selected" ? selectedIds : null, "", { parentScenarioRunId }); },
        });
      };
    }
    for (const btn of body.querySelectorAll("[data-qr-open-exceptions]")) {
      btn.onclick = () => {
        dlg.close();
        openAboutModal(null, "version-exceptions");
      };
    }
    const cancelBtn = $("#qr-cancel-btn");
    const statusEl = $("#qr-status");
    cancelBtn.onclick = () => dlg.close();
    runBtn.onclick = async () => {
      if (dispatchState.pending || ["running", "cancelling"].includes(state.activeRun?.state)) return;
      if (nonApprovableDrift) {
        statusEl.textContent = "Unknown, stale, or conflicting version readings cannot be approved. Refresh discovery first.";
        return;
      }
      if (missingPledges.length) {
        if (!pledgeAllBox?.checked) {
          statusEl.textContent = "Confirm that the listed phones are dedicated test phones before starting.";
          pledgeAllBox?.focus();
          return;
        }
        for (const devId of missingPledges) {
          const dev = state.devices.find(d => d.id === devId);
          const serialInput = body.querySelector(`[data-qr-pledge-serial="${CSS.escape(devId)}"]`);
          if (!dev?.serial && !String(serialInput?.value || "").trim()) {
            const isIos = dev?.platform === "ios";
            statusEl.textContent = isIos
              ? "Enter the iOS UDID for each iPhone being confirmed."
              : "Enter the ADB serial number for each phone being confirmed.";
            serialInput?.focus();
            return;
          }
        }
      }
      const chosenDriftMode = rememberRadio?.checked ? "remember" : (onceRadio?.checked ? "once" : "");
      if (needsDriftDecision && !chosenDriftMode) {
        statusEl.textContent = canApproveOnce
          ? "Choose Run once or Remember for this configuration before starting, or click Cancel."
          : "Resolve the blocking issues above before starting.";
        (onceRadio || cancelBtn)?.focus();
        return;
      }
      dispatchState.pending = true;
      renderRunModeControl();
      runBtn.disabled = true;
      cancelBtn.disabled = true;
      try {
        let activePlan = structuredClone(state.scenario);
        let activeVal = val;
        let rememberedIds = [...new Set([
          ...initialRememberedIds,
          ...driftInfo.activeRemembered.map((ex) => ex.id).filter(Boolean),
        ])];
        const needSaveNow = !state.scenario.id || isScenarioDirty();
        if (needSaveNow) {
          statusEl.textContent = "Saving plan…";
          const saved = await saveCurrentScenario({ allowDuringDispatch: true });
          if (!saved || state.scenario !== saved || isScenarioDirty()) {
            toast("Could not save the draft. Run was not started.", true);
            statusEl.textContent = "Save failed or was cancelled. Run was not started.";
            return;
          }
          activePlan = structuredClone(state.scenario);
          const savedSnapshot = JSON.stringify(activePlan);
          const savedScope = captureRunStatusScope(state);
          statusEl.textContent = "Validating saved plan…";
          activeVal = await api("scenarios/validate", { ...activePlan, require_live_devices: true });
          state.lastValidation = activeVal;
          state.validationUnavailable = false;
          state.nodeIssues = activeVal.node_issues || {};
          state.nodeFixes = activeVal.node_fixes || {};
          rememberRunStatusCheck(state, activeVal, () => savedScope(), mode === "complete");
          syncCheckState(activeVal, savedSnapshot, mode === "complete");
          renderCanvas();
        }
        if (missingPledges.length) {
          for (const devId of missingPledges) {
            statusEl.textContent = "Recording test-phone confirmation…";
            const dev = state.devices.find(d => d.id === devId);
            const serialInput = body.querySelector(`[data-qr-pledge-serial="${CSS.escape(devId)}"]`);
            const confirmedSerial = String(dev?.serial || serialInput?.value || "").trim();
            await api(`devices/${encodeURIComponent(devId)}/test-device-pledge`, {
              confirmed_serial: confirmedSerial,
              pledge: "TEST DEVICE ONLY",
            });
          }
          statusEl.textContent = "Re-checking plan after confirmation…";
          const refreshedSnapshot = JSON.stringify(activePlan);
          const refreshedScope = captureRunStatusScope(state);
          activeVal = await api("scenarios/validate", { ...activePlan, require_live_devices: true });
          state.lastValidation = activeVal;
          state.validationUnavailable = false;
          state.nodeIssues = activeVal.node_issues || {};
          state.nodeFixes = activeVal.node_fixes || {};
          rememberRunStatusCheck(state, activeVal, () => refreshedScope(), mode === "complete");
          syncCheckState(activeVal, refreshedSnapshot, mode === "complete");
          renderCanvas();
        }
        if (chosenDriftMode === "remember") {
          statusEl.textContent = "Saving local version exception…";
          const latestDriftInfo = getVersionDriftInfo(activeVal);
          const created = await saveRememberedExceptionsForGroups(activePlan, latestDriftInfo, { directLocalRun: true, ttlDays: 30 });
          rememberedIds = [...new Set([...rememberedIds, ...created])];
          const reSnapshot = JSON.stringify(activePlan);
          const reScope = captureRunStatusScope(state);
          activeVal = await api("scenarios/validate", { ...activePlan, require_live_devices: true });
          state.lastValidation = activeVal;
          state.validationUnavailable = false;
          state.nodeIssues = activeVal.node_issues || {};
          state.nodeFixes = activeVal.node_fixes || {};
          rememberRunStatusCheck(state, activeVal, () => reScope(), mode === "complete");
          syncCheckState(activeVal, reSnapshot, mode === "complete");
          renderCanvas();
        }
        const planDigest = activeVal?.quick_run_plan_digest;
        if (typeof planDigest !== "string" || !/^[0-9a-f]{64}$/.test(planDigest)) {
          if (activeVal?.normal_run_readiness?.quick_run_blockers?.length ||
              activeVal?.normal_run_readiness?.quick_run_blocker_codes?.length) {
            playSound("execution", "blocked");
            showQuickRunBlockers(activeVal, context, planContext);
            return;
          }
          throw new Error("The saved plan digest is unavailable. Check the plan blockers and try again.");
        }
        const grant = chosenDriftMode === "once"
          ? (statusEl.textContent = "Authorising one-time version run…",
            (await api("scenarios/exploratory-authorisation", {
              scenario: activePlan,
              fingerprint: activeVal.fingerprint,
              mode,
              iterations,
              selected_node_ids: selectedIds,
              confirmed_physical_artifacts: true,
              direct_local_run: true,
              exception_scope: "once",
            })).grant)
          : "";
        statusEl.textContent = "Approving run…";
        const chosenPolicy = saveExecutionPolicy(qrPolicyCtl.getPolicy());
        const request = {
          scenario: activePlan,
          checked_fingerprint: activeVal.fingerprint,
          mode,
          iterations,
          selected_node_ids: selectedIds,
          confirmed_physical_artifacts: true,
          ...executionPolicyRequestFields(chosenPolicy),
          recording_session_id: state.recActiveId,
          exploratory_grant: grant,
          direct_local_run: true,
          owned_plan_digest: planDigest,
          ...(parentScenarioRunId ? { parent_scenario_run_id: parentScenarioRunId } : {}),
          ...(rememberedIds.length ? { remembered_exception_ids: rememberedIds } : {}),
        };
        const approval = await api("scenarios/normal-approval", request);
        statusEl.textContent = "Starting run…";
        const srun = await api("scenarios/execute", { ...request, normal_approval: approval.approval });
        dlg.close();
        if (srun.scenario_id !== activePlan.id || Number(srun.scenario_revision) !== Number(activePlan.revision)) {
          await refreshRunsSummaryBadge();
          toast("The run belongs to a different revision. Open Runs to inspect it.", true);
          return;
        }
        activateRun(srun);
      } catch (err) {
        if (statusEl.isConnected) statusEl.textContent = err?.message || "Could not start run.";
        toast(err?.message || "Could not start run.", true);
      } finally {
        dispatchState.pending = false;
        renderRunModeControl();
        if (runBtn.isConnected) runBtn.disabled = false;
        if (cancelBtn.isConnected) cancelBtn.disabled = false;
      }
    };
    playSound("ui", "modal_open");
    showAuxModal(dlg);
    if (needsDriftDecision || nonApprovableDrift) cancelBtn.focus();
    else runBtn.focus();
  }

  async function openMismatchRecoveryModal({ scenarioRunId = "", journalEntryId = "" } = {}) {
    const dlg = $("#aux-dialog");
    const body = $("#aux-dialog-body");
    dlg.classList.remove("ic-dialog-wide", "ic-dialog-wide-bp", "ic-dialog-wide-exec", "ic-dialog-wide-runs");
    $("#aux-dialog-title").textContent = "Review version mismatch";
    body.innerHTML = `<p id="mismatch-rec-loading" class="ic-muted" role="status">Loading saved run breakdown…</p>`;
    showAuxModal(dlg);
    let rec;
    try {
      rec = await api("scenarios/prepare-mismatch-recovery", {
        scenario_run_id: scenarioRunId,
        journal_entry_id: journalEntryId,
      });
    } catch (err) {
      if (body.isConnected) {
        body.innerHTML = `<p class="ic-fail-banner">${esc(err?.message || "Could not prepare mismatch recovery.")}</p>
          <div class="ic-dialog-actions"><button type="button" id="mismatch-rec-close" class="ic-pill">Close</button></div>`;
        $("#mismatch-rec-close").onclick = () => dlg.close();
        $("#mismatch-rec-close").focus();
      }
      return;
    }
    if (!body.isConnected || !dlg.open) return;
    const resolvedRunId = String(rec?.scenario_run_id || scenarioRunId || "");
    const completed = Array.isArray(rec?.completed_steps) ? rec.completed_steps : [];
    const failed = Array.isArray(rec?.failed_steps) ? rec.failed_steps : [];
    const uncertain = Array.isArray(rec?.uncertain_steps) ? rec.uncertain_steps : [];
    const skipped = Array.isArray(rec?.skipped_steps) ? rec.skipped_steps : [];
    const safeNodeIds = Array.isArray(rec?.safe_node_ids)
      ? rec.safe_node_ids
      : [...new Set(skipped.map((s) => s?.node_id).filter(Boolean))];
    const fakeInfo = {
      groupedItems: Array.isArray(rec?.grouped_items)
        ? rec.grouped_items.filter((it) => it && it.status !== "exact_match")
        : (Array.isArray(rec?.version_decisions) ? rec.version_decisions.filter((it) => it && it.status !== "exact_match") : []),
      activeRemembered: [],
      blockingOther: Array.isArray(rec?.blocking_other_reasons) ? rec.blocking_other_reasons : [],
    };
    const renderStepList = (label, rows, toneBg, toneInk) => `
      <div style="border:1px solid var(--puma-border);border-radius:7px;padding:7px 9px;background:var(--puma-bg-elevated);">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;margin-bottom:4px;">
          <strong style="font-size:12px;">${esc(label)}</strong>
          <span class="ic-badge-pill" style="background:${toneBg};color:${toneInk};font-size:11px;">${rows.length}</span>
        </div>
        ${rows.length ? `<ul style="margin:0;padding-left:16px;font-size:12px;">${rows.slice(0, 8).map((s) => `<li>${esc(s?.label || s?.step_label || s?.node_id || s?.action_id || "Step")}</li>`).join("")}${rows.length > 8 ? `<li class="ic-muted">+${rows.length - 8} more</li>` : ""}</ul>` : `<span class="ic-muted" style="font-size:11.5px;">None</span>`}
      </div>`;
    const selectableSteps = [...failed, ...skipped].filter((s, idx, arr) => {
      const nid = s?.node_id || s?.id || "";
      if (!nid) return false;
      return arr.findIndex((o) => (o?.node_id || o?.id || "") === nid) === idx;
    });
    body.innerHTML = `
      <p style="margin:0 0 8px;">Original failed run <code>${esc(resolvedRunId || "unknown")}</code> remains preserved unchanged. Completed, attempted, and uncertain steps are <strong>never</strong> replayed automatically.</p>
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:8px;margin-bottom:10px;">
        ${renderStepList("Completed", completed, "var(--puma-good-soft)", "var(--puma-good)")}
        ${renderStepList("Failed", failed, "var(--puma-bad-soft)", "var(--puma-bad)")}
        ${renderStepList("Uncertain", uncertain, "var(--puma-warn-soft)", "var(--puma-warn)")}
        ${renderStepList("Skipped", skipped, "var(--puma-slate-pill-bg)", "var(--puma-slate)")}
      </div>
      ${renderBlockingOtherReasonsHtml(fakeInfo)}
      ${renderVersionMismatchItemsHtml(fakeInfo, { maxHeight: "150px" })}
      ${selectableSteps.length ? `
        <fieldset style="border:1px solid var(--puma-border);border-radius:7px;padding:8px 10px;margin:8px 0 0;">
          <legend style="font-size:12px;font-weight:600;padding:0 4px;">Select safe scope for linked new attempt</legend>
          <div style="display:flex;flex-direction:column;gap:4px;max-height:120px;overflow:auto;">
            ${selectableSteps.map((s) => {
              const nid = s.node_id || s.id;
              const isSafeDefault = safeNodeIds.includes(nid);
              return `<label class="ic-field-inline" style="margin:0;font-size:12px;">
                <input type="checkbox" data-rec-node="${esc(nid)}"${isSafeDefault ? " checked" : ""}>
                <span>${esc(s.label || s.step_label || nid)}${s.status ? ` <span class="ic-muted">(${esc(s.status)})</span>` : ""}</span>
              </label>`;
            }).join("")}
          </div>
        </fieldset>` : ""}
      <p id="mismatch-rec-status" class="ic-muted" role="status" style="margin:6px 0 0;"></p>
      <div class="ic-dialog-actions">
        <button type="button" id="mismatch-rec-cancel" class="ic-pill">Cancel</button>
        <button type="button" id="mismatch-rec-continue" class="ic-pill ic-pill-run"${selectableSteps.length ? "" : ` disabled aria-disabled="true" title="No unstarted steps remain for a linked new attempt"`}>Review linked new attempt</button>
      </div>
    `;
    const cancelBtn = $("#mismatch-rec-cancel");
    const continueBtn = $("#mismatch-rec-continue");
    const statusEl = $("#mismatch-rec-status");
    cancelBtn.onclick = () => dlg.close();
    continueBtn.onclick = async () => {
      if (!selectableSteps.length) return;
      const chosenIds = [...body.querySelectorAll("[data-rec-node]:checked")].map((el) => el.dataset.recNode).filter(Boolean);
      const targetScenarioId = String(rec?.scenario_id || "");
      if (targetScenarioId && targetScenarioId !== state.scenario?.id && typeof applyLoadedScenario === "function") {
        statusEl.textContent = "Loading scenario…";
        try {
          const loaded = await api(`scenarios/${encodeURIComponent(targetScenarioId)}`);
          if (loaded?.id) applyLoadedScenario(loaded);
        } catch (err) {
          statusEl.textContent = err?.message || "Could not load scenario.";
          return;
        }
      }
      dlg.close();
      if (chosenIds.length) {
        state.selectedNodes = new Set(chosenIds);
        state.runMode = "selected";
        renderRunModeControl();
        renderCanvas();
        void runScenario(chosenIds, "", { parentScenarioRunId: resolvedRunId });
      } else {
        void runScenario(null, "", { parentScenarioRunId: resolvedRunId });
      }
    };
    cancelBtn.focus();
  }

  const dispatchState = { pending: false };
  async function runScenario(overrideSelectedIds = null, exploratoryFingerprint = "", opts = {}) {
    if (dispatchState.pending || ["running", "cancelling"].includes(state.activeRun?.state)) return;
    if (!$("#node-card")?.hidden && isNodeCardDirty()) {
      toast("Apply or discard the open action first.", true);
      return;
    }
    dispatchState.pending = true;
    renderRunModeControl();
    try {
      await prepareRun(overrideSelectedIds, exploratoryFingerprint, opts);
    } finally {
      dispatchState.pending = false;
      renderRunModeControl();
    }
  }

  async function prepareRun(overrideSelectedIds, exploratoryFingerprint, opts = {}) {
    const parentScenarioRunId = String(opts?.parentScenarioRunId || "");
    const initialRememberedIds = Array.isArray(opts?.rememberedExceptionIds) ? opts.rememberedExceptionIds.filter(Boolean) : [];
    const manual = state.scenario.nodes.find(manualActivity);
    if (manual) {
      const dlg = $("#aux-dialog");
      $("#aux-dialog-title").textContent = "Manual activity in this plan";
      $("#aux-dialog-body").innerHTML = `<p>Follow and record <strong>${esc(manual.label)}</strong> yourself.
        Canvas cannot run this plan or automatically continue after the activity.</p>
        <div class="ic-dialog-actions"><button type="button" id="run-review-manual" class="ic-pill">Open manual activity</button></div>`;
      $("#run-review-manual").onclick = () => {
        dlg.close();
        void openNodeConfig(manual.id);
      };
      showAuxModal(dlg);
      $("#run-review-manual").focus();
      return;
    }
    if (!state.config?.preview && detectScenarioTargetMix().isMixed) {
      toast("This workflow mixes Demo fixtures and other device records. Review the assigned phones.", true);
      return;
    }
    if (!state.scenario.nodes.length) {
      toast("Add an action or open a saved plan first.");
      return;
    }
    const needsSave = !state.scenario.id || isScenarioDirty();
    // Normal review checks the current draft without writing it. Execution
    // still requires an explicitly saved, freshly reviewed exact revision.
    if (state.config.preview && needsSave) {
      const saved = await saveCurrentScenario({ allowDuringDispatch: true });
      if (!saved || state.scenario !== saved || isScenarioDirty()) {
        toast("Finish saving your latest changes before starting.", true);
        return;
      }
    }
    const returnToDraft = (planReview) => {
      $("#aux-dialog-title").textContent = "Save this plan before running";
      $("#aux-dialog-body").innerHTML = planReview + '<p>Review did not save your draft or start a run. Return to the plan, give it a name if needed, and save it. Then choose Run again to check the saved revision.</p><div class="ic-dialog-actions"><button type="button" id="return-unsaved-run" class="ic-pill">Return to plan</button></div>';
      $("#return-unsaved-run").onclick = () => {
        $("#aux-dialog").close();
        $("#run-btn")?.focus();
      };
      showAuxModal($("#aux-dialog"));
      $("#return-unsaved-run").focus();
    };
    const sourceDraft = state.scenario;
    const plan = structuredClone(sourceDraft);
    const exactSnapshot = JSON.stringify(plan);
    let statusScope = captureRunStatusScope(state);
    const snapshot = scenarioDirtyFingerprint(plan);
    const context = reviewContext();
    const changed = () => !context.current() || state.scenario.id !== plan.id || state.scenario.revision !== plan.revision ||
      scenarioDirtyFingerprint() !== snapshot;
    const showCompleteOnlyDialog = (title, html) => {
      const dlg = $("#aux-dialog");
      $("#aux-dialog-title").textContent = title;
      $("#aux-dialog-body").innerHTML = html +
        '<div class="ic-dialog-actions"><button id="run-readiness-close" type="button" class="ic-pill">Return to plan</button></div>';
      $("#run-readiness-close").onclick = () => { dlg.close(); $("#run-btn")?.focus(); };
      showAuxModal(dlg);
      $("#run-readiness-close").focus();
    };
    const mode = state.config.rehearsal_available ? "complete" : (state.runMode || "complete");
    if (normalModeNeedsComplete(state, mode, plan)) {
      showCompleteOnlyDialog(
        "Live runs use Complete",
        '<p>This Windows build runs complete plans on test phones. In Run options, choose Run complete scenario and review it again. No phone was checked or approved for this mode.</p>'
      );
      return;
    }
    const selectedIds = overrideSelectedIds || (mode === "selected" ? Array.from(state.selectedNodes) : []);
    const planContext = {plan, mode, selectedIds, iterations: state.repeatIterations, draft: needsSave, liveCheck: !state.config.preview};
    context.planContext = planContext;
    const planReview = (check) => renderRunPlanReview(state, check, planContext) + (check ? renderBlueprintPlanReview(plan, check, mode === "selected" ? selectedIds : null) + (mode === "selected" ? "" : renderCleanAppVersionSection(check, pinPhoneLabel, {liveCheck: !state.config.preview})) : "");
    if (mode === "selected") {
      if (!selectedIds.length) {
        toast("Select one or more boxes on the canvas to run.", true);
        return;
      }
      const scope = () => JSON.stringify([
        state.runMode, state.repeatIterations, [...state.selectedNodes].sort(), state.selectedEdgeId,
        state.recActiveId, state.config?.preview, state.config?.rehearsal_available,
      ]);
      const scopeBefore = scope();
      const sub = await api("scenarios/validate-subset", { scenario: plan, selected_node_ids: selectedIds });
      if (changed() || state.scenario !== sourceDraft || scope() !== scopeBefore) {
        throw new Error("The plan or selection changed during checks. Review it again.");
      }
      // A strict bench profile only admits complete plans. Without a strict bench,
      // selected mode flows through to Quick Run validation.
      const structuralOnly = !state.config.preview && !isExplicitFixtureScope(state, plan, selectedIds)
        && hasStrictBenchProfile(state.lastValidation);
      if (!sub.valid) {
        $("#aux-dialog-title").textContent = "Selected action prerequisites";
        $("#aux-dialog-body").innerHTML = `
          ${planReview(null)}
          <p>${esc(sub.message)}</p>
          <div class="ic-dialog-actions">
            <button type="button" id="run-include-prereqs-btn" data-expanded-ids="${esc(JSON.stringify(sub.expanded_node_ids || []))}" class="ic-pill ic-pill-run">Include prerequisites and review</button>
          </div>
        `;
        showAuxModal($("#aux-dialog"));
        return;
      }
      if (structuralOnly) {
        showCompleteOnlyDialog(
          "Selected actions checked",
          planReview(null) + '<p>The selected actions include their prerequisites. This Windows build runs complete plans only. Your draft and selection are unchanged.</p>'
        );
        return;
      }
    }

    const needsDiscoveryRefresh = (check) => {
      if (state.config?.preview || hasStrictBenchProfile(check)) return false;
      const readiness = check?.normal_run_readiness || {};
      const codes = Array.isArray(readiness.quick_run_blocker_codes) ? readiness.quick_run_blocker_codes : [];
      const blockers = Array.isArray(readiness.quick_run_blockers) ? readiness.quick_run_blockers : [];
      const pattern = /refresh discovery|not been scanned|unscanned/i;
      if (codes.some(c => normalizeQuickRunBlockerCode(c) === "unscanned")) return true;
      if (blockers.some(b => pattern.test(String(b || "")))) return true;
      return (check?.errors || []).some(e =>
        e?.code === "unscanned" || pattern.test(String(e?.display_message || e?.message || ""))
      );
    };

    const shouldRefreshQuickRunDiscovery = (check) => {
      if (state.config?.preview || hasStrictBenchProfile(check) || Boolean(exploratoryFingerprint)) return false;
      if (needsDiscoveryRefresh(check)) return true;
      return Date.now() - lastQuickRunDiscoverAt > 5000;
    };

    let val;
    try {
      val = await api("scenarios/validate", { ...plan, require_live_devices: !state.config.preview });
    } catch (error) {
      if (!changed()) {
        state.validationUnavailable = true;
        state.lastValidation = null;
        state.nodeIssues = {};
        state.nodeFixes = {};
        if (typeof syncAuthoringCheck === "function") syncAuthoringCheck(null);
        renderCanvas();
      }
      throw error;
    }
    if (changed()) throw new Error("The plan changed during checks. Review your changes and try again.");

    // Note 31 + Cycle 8c: Refresh live phone discovery & app versions before Quick Run so in-place app updates never fail immediately.
    let discoveryAttempted = false;
    if (!discoveryAttempted && shouldRefreshQuickRunDiscovery(val)) {
      discoveryAttempted = true;
      const runBtn = $("#run-btn");
      const statusCue = $("#status-pill");
      if (runBtn) {
        runBtn.textContent = "Checking connected phones…";
        runBtn.setAttribute("aria-busy", "true");
      }
      if (statusCue && !statusCue.hidden) statusCue.textContent = "Checking connected phones…";
      try {
        const scanned = await api("discover", {});
        lastQuickRunDiscoverAt = Date.now();
        if (Array.isArray(scanned)) state.devices = scanned;
        else {
          const refreshed = await api("devices");
          if (Array.isArray(refreshed)) state.devices = refreshed;
        }
        const recs = await api("reconciliations?status=pending").catch(() => null);
        if (Array.isArray(recs)) state.pendingReconciliations = recs;
        if (changed()) throw new Error("The plan changed during checks. Review your changes and try again.");
        statusScope = captureRunStatusScope(state);
        val = await api("scenarios/validate", { ...plan, require_live_devices: true });
        if (changed()) throw new Error("The plan changed during checks. Review your changes and try again.");
      } catch (discoverErr) {
        if (String(discoverErr?.message || "").includes("plan changed")) throw discoverErr;
        toast(discoverErr?.message || "Could not refresh connected phones.", true);
      }
    }
    planContext.iterations = state.repeatIterations;
    state.lastValidation = val;
    state.validationUnavailable = false;
    const exactComplete = mode === "complete" && !needsSave && !exploratoryFingerprint;
    rememberRunStatusCheck(state, val, () => statusScope() && context.current(), exactComplete);
    syncCheckState(val, exactSnapshot, exactComplete);
    state.nodeIssues = val.node_issues || {};
    state.nodeFixes = val.node_fixes || {};
    renderCanvas();
    const iterations = mode === "repeat" ? state.repeatIterations : 1;
    if (!state.config.preview && supportsQuickRun(val)) {
      const qr = val.normal_run_readiness || {};
      if (qr.quick_run_eligible === true || qr.quick_run_available_with_pledge === true) {
        openQuickRunDialog(plan, val, mode, selectedIds, iterations, planContext, context, {
          parentScenarioRunId,
          rememberedExceptionIds: initialRememberedIds,
        });
        return;
      }
      playSound("execution", "blocked");
      showQuickRunBlockers(val, context, planContext);
      return;
    }
    if (!state.config.preview && hasStrictBenchProfile(val) &&
        !isExplicitFixtureScope(state, plan, mode === "selected" ? selectedIds : null)) {
      if (mode === "repeat") {
        showCompleteOnlyDialog(
          "Live runs use Complete",
          '<p>This Windows build runs complete plans on test phones. In Run options, choose Run complete scenario and review it again. No phone was checked or approved for this mode.</p>'
        );
        return;
      }
      if (mode === "selected") {
        showCompleteOnlyDialog(
          "Selected actions checked",
          planReview(null) + '<p>The selected actions include their prerequisites. This Windows build runs complete plans only. Your draft and selection are unchanged.</p>'
        );
        return;
      }
    }
    const valDriftInfo = getVersionDriftInfo(val);
    if (!val.valid) {
      const nonApprovableDrift = valDriftInfo.hasUnknownOrConflicting || valDriftInfo.hasStale;
      const exactDriftReview = !state.config.preview && valDriftInfo.hasDrift
        && val.logical_valid && !state.recActiveId && !valDriftInfo.blockingOther.length
        && (valDriftInfo.fromSummary ? (valDriftInfo.exceptionEligible || nonApprovableDrift) : (val.normal_run_readiness?.can_request_one_drift_run === true));
      if (!exactDriftReview || (exploratoryFingerprint && exploratoryFingerprint !== val.fingerprint)) {
        playSound("alerts", "warning");
        if (!showNormalRunBlockers(val, context, "", true)) showValidationDialog(val, planContext);
        return;
      }
      if (needsSave && !nonApprovableDrift) { returnToDraft(planReview(val)); return; }
      if (!exploratoryFingerprint || nonApprovableDrift) {
        playSound("alerts", "warning");
        showVersionMismatchReviewModal({
          plan,
          val,
          selectedIds: overrideSelectedIds,
          planReview: planReview(val),
          parentScenarioRunId,
        });
        return;
      }
    }
    if (!state.config.preview && (val.layers?.operational?.devices || []).some(
      phone => phone.transport_qualification === "not_qualified"
    )) {
      if (!showNormalRunBlockers(val, context, "", true)) showValidationDialog(val, planContext);
      return;
    }
    if (!state.config.preview && showNormalRunBlockers(val, context)) return;
    if (!state.config.preview && needsSave) { returnToDraft(planReview(val)); return; }
    let srun;
    if (state.config.preview) {
      if (val.rehearsal?.supported === false) {
        showValidationDialog(val, planContext);
        return;
      }
      if (!state.config.rehearsal_available) {
        toast("Plan checked. This preview cannot run on a phone.");
        return;
      }
      srun = await api("scenarios/rehearse", {
        scenario_id: plan.id, revision: plan.revision, fingerprint: val.fingerprint,
      });
    } else {
      const {phones} = await api("scenarios/phone-scope", {scenario:plan, selected_node_ids:mode === "selected" ? selectedIds : []});
      if (changed()) throw new Error("The plan changed. Check the phone assignments again.");
      const activeRememberedIds = [...new Set([
        ...initialRememberedIds,
        ...valDriftInfo.activeRemembered.map((ex) => ex.id).filter(Boolean),
      ])];
      if (mode === "step") {
        openStepRunConfirmDialog(exploratoryFingerprint, val.fingerprint, phones, planReview(val), renderPlannedEffects(plan, val, mode), {
          driftInfo: valDriftInfo,
          rememberedExceptionIds: activeRememberedIds,
          parentScenarioRunId,
        });
        return;
      }
      const confirmResult = await confirmPhysicalRun(plan, mode, selectedIds, iterations, exploratoryFingerprint, phones, planReview(val), val, { parentScenarioRunId });
      if (!confirmResult?.accepted) return;
      if (changed()) throw new Error("The plan changed. Check it again.");
      const reviewedDigest = val.owned_plan?.digest;
      if (typeof reviewedDigest !== "string" || !/^[0-9a-f]{64}$/.test(reviewedDigest)) {
        throw new Error("The saved plan was not reviewed for this run. Reopen the saved revision and check its phone assignments.");
      }
      const grant = exploratoryFingerprint ? (await api("scenarios/exploratory-authorisation", {
        scenario: plan, fingerprint: exploratoryFingerprint, mode, iterations,
        selected_node_ids: selectedIds, confirmed_physical_artifacts: true,
        exception_scope: "once",
      })).grant : "";
      const chosenPolicy = saveExecutionPolicy(confirmResult.executionPolicy);
      const request = {
        scenario: plan, checked_fingerprint: val.fingerprint, mode, iterations,
        selected_node_ids: selectedIds,
        confirmed_physical_artifacts: true, ...executionPolicyRequestFields(chosenPolicy), recording_session_id: state.recActiveId,
        exploratory_grant: grant,
        owned_plan_digest: reviewedDigest,
        ...(parentScenarioRunId ? { parent_scenario_run_id: parentScenarioRunId } : {}),
        ...(activeRememberedIds.length ? { remembered_exception_ids: activeRememberedIds } : {}),
      };
      const approval = await api("scenarios/normal-approval", request);
      if (changed()) throw new Error("The plan changed after approval. Check it again.");
      srun = await api("scenarios/execute", { ...request, normal_approval: approval.approval });
    }
    if (changed() || srun.scenario_id !== plan.id || Number(srun.scenario_revision) !== Number(plan.revision)) {
      await refreshRunsSummaryBadge();
      toast("The run belongs to a different revision. Open Runs to inspect it. Your draft is unchanged.", true);
      return;
    }
    activateRun(srun);
  }

  return { openStepInspectDialog, openDefaultsModal, loadProfileIntoModal, registerReviewedBundle,
    watchCompatibility, dispatchState, runScenario, openMismatchRecoveryModal, interventionPanel };
}
