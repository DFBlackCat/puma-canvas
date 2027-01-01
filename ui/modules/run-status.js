import { esc } from "/modules/text.js";
import { appLogo } from "/icons.js";
import { isRunAwaitingIntervention, isRunActiveOrPaused } from "/modules/intervention-panel.js";

const _statusPillInterventionBound = new WeakSet();

// A toolbar cue describes checks of this draft, not an approval or a driver session.
// Forget the result visually if a plan, launch or inventory refresh supersedes it.
export function captureRunStatusScope(state) {
  const draft = state.scenario, config = state.config, devices = state.devices;
  const snapshot = JSON.stringify(draft);
  return () => state.scenario === draft && state.config === config && state.devices === devices &&
    JSON.stringify(draft) === snapshot;
}

export function rememberRunStatusCheck(state, value, current, exactCompleteReview = false) {
  state.runStatusCheck = {value, current, exactCompleteReview};
}

// The supervised Windows physical runner admits complete plans only. This
// presentation guard never provides readiness; explicit fixtures keep their
// existing simulation/refusal path without relying on the toolbar default.
export function isExplicitFixtureScope(state, plan, selectedIds = null) {
  const selected = selectedIds && new Set(selectedIds);
  const actions = (plan.nodes || []).filter(n => ["action", "blueprint"].includes(n.kind) &&
    (!selected || selected.has(n.id)));
  if (selected && actions.length !== selected.size) return false;
  const isFixture = (id) => Boolean(id && (state.devices || []).some(d => d.id === id &&
    (d.recorded_device_kind === "synthetic" || d.is_synthetic === true || d.transport === "Simulated fixture")));
  return actions.length > 0 && actions.every(node => {
    if (node.kind === "action") return isFixture(node.device_id) && (!node.target_device_id || isFixture(node.target_device_id));
    const bindings = node.blueprint?.role_bindings || {};
    const roles = node.blueprint?.pinned_snapshot?.roles || [];
    return roles.length > 0 && roles.every(role => isFixture(bindings[role.id])) &&
      Object.values(bindings).filter(Boolean).every(isFixture) &&
      (!node.device_id || isFixture(node.device_id)) && (!node.target_device_id || isFixture(node.target_device_id));
  });
}

export function hasStrictBenchProfile(val) {
  return Boolean(
    val?.normal_bench_sha256 ||
    val?.normal_run_readiness?.strict_bench_configured ||
    (val?.layers?.operational?.devices || []).some(d => d.transport_qualification === "supervised_bench")
  );
}

export function normalModeNeedsComplete(state, mode = state.runMode, plan = state.scenario) {
  if (state.config?.preview || isExplicitFixtureScope(state, plan)) return false;
  if (mode === "step") return true;
  if (mode === "repeat") return hasStrictBenchProfile(state.lastValidation);
  return false;
}

export function createRunStatus({
  $, $$, state, deviceById, formatExecDuration, isRunHistoricalAgainstCanvas, readDispatchPending
}) {
  let stepperElapsedTimer = null;

  function detectScenarioTargetMix() {
    const targetIds = new Set();
    for (const n of (state.scenario.nodes || [])) {
      if (n.device_id) targetIds.add(n.device_id);
      if (n.target_device_id) targetIds.add(n.target_device_id);
      if (n.blueprint?.role_bindings && typeof n.blueprint.role_bindings === "object") {
        for (const rb of Object.values(n.blueprint.role_bindings)) {
          if (rb) targetIds.add(rb);
        }
      }
    }
    if (!targetIds.size && state.defaultDeviceId) targetIds.add(state.defaultDeviceId);
    const targets = Array.from(targetIds).map((did) => deviceById(did)).filter(Boolean);
    const synCount = targets.filter((d) => d.is_synthetic || d.transport === "Simulated fixture").length;
    const phyCount = targets.length - synCount;
    const isMixed = targets.length > 0 && phyCount > 0 && synCount > 0;
    return { targets, synCount, phyCount, isMixed };
  }

  function bindStatusPillInterventionClick() {
    const pill = $("#status-pill");
    if (!pill || typeof pill.addEventListener !== "function" || _statusPillInterventionBound.has(pill)) return;
    _statusPillInterventionBound.add(pill);
    pill.addEventListener("click", (ev) => {
      if (!isRunAwaitingIntervention(state.activeRun)) return;
      ev.preventDefault();
      ev.stopImmediatePropagation();
      window.dispatchEvent(new CustomEvent("puma:open-intervention-panel", {
        detail: {
          runId: state.activeRun?.id || state.activeRunId || "",
          nodeId: state.activeRun?.pending_intervention?.node_id || "",
        },
      }));
    }, true);
  }
  bindStatusPillInterventionClick();

  function renderRunModeControl() {
    const runBtn = $("#run-btn");
    if (!runBtn) return;
    const selCount = state.selectedNodes.size;
    $("#edit-selected-node").disabled = selCount !== 1;
    const activeSt = state.activeRun?.state || "";
    const awaitingInt = isRunAwaitingIntervention(state.activeRun);
    const isBusyRunning = ["running", "cancelling"].includes(activeSt) || awaitingInt;
    const isChecking = readDispatchPending();
    const baseLabel = "Run";
    let label = baseLabel;
    if (state.runMode === "step") label = baseLabel + " · Step";
    else if (state.runMode === "repeat") label = baseLabel + " ×" + state.repeatIterations;
    else if (state.runMode === "selected") label = baseLabel + " · " + selCount + " sel";
    const countBadge = $("#run-selected-count");
    if (countBadge) countBadge.textContent = `${selCount} selected`;

    const mix = detectScenarioTargetMix();
    const isMixed = !state.config?.preview && mix.isMixed;
    const demo = state.config?.rehearsal_available;
    if (isChecking) label = "Checking…";
    else if (awaitingInt) label = "Paused";
    else if (isBusyRunning) label = "Running…";
    else if (demo) label = "Rehearse";
    else if (state.config?.preview) label = "Check plan";
    runBtn.textContent = label;
    runBtn.disabled = isMixed || isChecking || isBusyRunning || !state.scenario.nodes.length;
    runBtn.setAttribute("aria-disabled", String(runBtn.disabled));
    runBtn.setAttribute("aria-busy", String(isChecking || (isBusyRunning && !awaitingInt)));
    runBtn.setAttribute("aria-label", isChecking ? "Checking plan before running"
      : awaitingInt ? "Run paused awaiting operator intervention"
      : isBusyRunning ? "Run in progress"
      : demo ? "Rehearse plan with offline fixtures"
      : state.config?.preview ? "Check plan without running on phones"
      : state.runMode === "step" ? "Run plan step by step"
      : state.runMode === "repeat" ? `Run plan ${state.repeatIterations} times`
      : state.runMode === "selected" ? `Run ${selCount} selected steps`
      : "Run plan on connected phones");
    runBtn.title = isMixed
      ? "This workflow mixes Demo fixtures and other device records."
      : demo ? "Save, check and rehearse with offline fixtures. No app or device is opened."
      : state.config?.preview ? "Check this plan without contacting phones."
      : "Run the current plan on connected phones (opens review before starting).";
    if (!state.config?.preview && state.scenario.nodes.length) runBtn.setAttribute("aria-describedby", "status-pill");
    else runBtn.removeAttribute("aria-describedby");
    if (!state.config?.preview && !state.validationUnavailable && !isBusyRunning) {
      const cue = $("#status-pill");
      const text = normalRunStatus(state.lastValidation);
      if (cue.textContent !== text) cue.textContent = text;
      cue.title = "Inspect plan checks. Live setup checks are not approval to start.";
      cue.className = "ic-pill ic-status-pill ic-run-readiness";
    }
    for (const mb of $$("#run-mode-popover [data-run-mode]")) {
      mb.disabled = isMixed;
      mb.setAttribute("aria-disabled", String(isMixed));
    }
    const repInp = $("#run-repeat-count");
    if (repInp) repInp.disabled = isMixed;

    const noteEl = $("#run-mode-safety-note");
    if (noteEl) {
      if (state.config?.preview) {
        noteEl.textContent = "Simulation preview mode — live handset execution is disabled.";
        noteEl.classList.remove("ic-mode-note-warn");
      } else {
        noteEl.classList.toggle("ic-mode-note-warn", isMixed);
        if (isMixed) {
          noteEl.textContent = "This workflow mixes Demo fixtures and other device records. Review the assigned phones.";
        } else if (mix.targets.length && mix.synCount === mix.targets.length) {
          noteEl.textContent = "Simulation mode — targeted devices are synthetic fixtures; no physical handset actions will run.";
        } else {
          noteEl.textContent = "Opens a quick review of planned actions and assigned phones before starting.";
        }
      }
    }
  }

  function syncStopButtonVisibility() {
    const cancelBtn = $("#cancel-btn");
    if (!cancelBtn) return;
    const activeSt = state.activeRun?.state || "";
    const isActivelyRunning = Boolean((state.activeRunId || state.activeRun?.id) && isRunActiveOrPaused(state.activeRun));
    cancelBtn.textContent = activeSt === "cancelling" ? "Stopping…" : "Stop";
    cancelBtn.disabled = activeSt === "cancelling";
    cancelBtn.hidden = !isActivelyRunning;
  }

  function normalRunStatus(v) {
    if (normalModeNeedsComplete(state)) return "Live runs use Complete";
    const check = state.runStatusCheck;
    if (!v || check?.value !== v || !check.current()) return "Live readiness not checked";
    const readiness = v.normal_run_readiness;
    const issues = readiness?.issues || [];
    if (issues.some(i => i.code === "discovery_only")) return "Discovery only · no live runs";
    const hasNonQuickRunIssue = issues.some(i => !["unreviewed", "quick_run_ready"].includes(i.code));
    if (!hasNonQuickRunIssue && (issues.some(i => i.code === "quick_run_ready") ||
        (readiness?.quick_run_eligible === true && !readiness?.strict_bench_configured))) {
      return "Quick Run ready";
    }
    if (issues.some(i => i.code === "quick_run_ready")) return "Quick Run checks need attention";
    if (issues.some(i => i.code === "unreviewed")) return "Live setup not reviewed";
    if (issues.some(i => i.code === "scope_refused")) return "Live setup does not match";
    const phones = v.layers?.operational?.devices || [];
    if (check.exactCompleteReview && state.runMode === "complete" && !state.recActiveId &&
        v.valid === true && v.logical_valid === true && v.operational_ready === true &&
        v.layers?.operational?.ready === true && readiness?.server_status === "ready" &&
        Array.isArray(readiness.issues) && !issues.length && phones.length &&
        phones.every(d => d.origin === "physical" && d.recorded_device_kind === "physical" &&
          d.transport_qualification === "supervised_bench" && d.test_device_pledge === "recorded")) {
      return "Live setup checks passed";
    }
    return issues.length || (v.errors || []).length || v.logical_valid === false ?
      "Run checks need attention" : "Live readiness not established";
  }

  function renderStatusIndicators() {
    bindStatusPillInterventionClick();
    renderRunModeControl();
    syncStopButtonVisibility();
    const pill = $("#status-pill");
    const v = state.lastValidation;
    const lt = state.activeTest || v?.latest_test || state.scenario.latest_test;
    const activeRunSt = state.activeRun?.state || "";
    const awaitingInt = isRunAwaitingIntervention(state.activeRun);
    const isRunningScenario = Boolean(state.activeRun && (["running", "cancelling"].includes(activeRunSt) || awaitingInt));
    const isHistoricalRun = isRunHistoricalAgainstCanvas(state.activeRun);
    const runRejected = Boolean(state.activeRun && !isHistoricalRun && (state.activeRun.review_status === "contradicted" || Number(state.activeRun.review_counts?.contradicted || 0) > 0));
    if (!state.scenario.nodes.length && !awaitingInt) {
      pill.hidden = true;
      renderSuggestionBar();
      renderTestStepper();
      return;
    }
    pill.hidden = false;
    if (awaitingInt) {
      pill.textContent = "Intervention required";
      pill.title = "Scenario run is paused awaiting an operator decision. Click to open the intervention recovery panel.";
      pill.className = "ic-pill ic-status-pill ic-st-intervention";
      pill.dataset.interventionRequired = "1";
      renderSuggestionBar();
      renderTestStepper();
      return;
    }
    delete pill.dataset.interventionRequired;
    if (!state.config?.preview && !isRunningScenario && !state.validationUnavailable) {
      renderSuggestionBar();
      renderTestStepper();
      return;
    }
    if (isRunningScenario) {
      pill.textContent = activeRunSt === "cancelling" ? "Stopping execution…" : "Execution active";
      pill.title = "Scenario passed preflight admission and is actively executing — click to open the Execution Inspector";
      pill.className = "ic-pill ic-status-pill ic-st-running";
    } else if (state.validationUnavailable) {
      pill.textContent = "Plan check unavailable";
      pill.title = "Canvas could not refresh the checks. Your draft is unchanged. Select to retry.";
      pill.className = "ic-pill ic-status-pill ic-st-stale";
    } else if (!v) {
      pill.textContent = "Checking…";
      pill.title = "Running authoring validation checks";
      pill.className = "ic-pill ic-status-pill";
    } else if (!v.logical_valid) {
      const nErr = (v.layers?.semantic?.errors?.length || 0) + (v.layers?.configuration?.errors?.length || 0);
      pill.textContent = `${nErr} issue(s) · Fix`;
      pill.title = "Fix the plan or setting errors before running.";
      pill.className = "ic-pill ic-status-pill ic-st-failed";
    } else if (state.config?.rehearsal_available) {
      const stale = lt?.stale || v.verification_status === "stale_test";
      const failed = !stale && v.execution_status === "failed";
      pill.textContent = v.rehearsal?.supported === false ? "Plan only" : stale ? "Plan changed" : failed ? "Test failed"
        : v.execution_status === "completed_with_review" ? "Review run" : "Plan checked";
      pill.title = v.rehearsal?.reason || "View plan checks. A rehearsal never confirms a real device action.";
      pill.className = "ic-pill ic-status-pill " + (failed ? "ic-st-failed" : "ic-st-stale");
    } else if (v.verification_status === "rejected" || v.verification_status === "contradicted" || runRejected) {
      pill.textContent = "Review rejected";
      pill.title = "Practitioner review rejected one or more observed activities — authoring validity is separate from verification";
      pill.className = "ic-pill ic-status-pill ic-st-failed";
    } else if (lt?.status === "failed" || v.execution_status === "failed") {
      pill.textContent = "Run failed";
      pill.title = "Latest execution reported a failure — click to inspect checks";
      pill.className = "ic-pill ic-status-pill ic-st-failed";
    } else if (lt?.stale || v.verification_status === "stale_test") {
      pill.textContent = "Stale since edit";
      pill.title = "Scenario changed after the previous execution";
      pill.className = "ic-pill ic-status-pill ic-st-stale";
    } else if (v.verification_status === "verified_passed") {
      pill.textContent = `Verified (r${state.scenario.revision || 1})`;
      pill.title = "Execution independently verified against recorded ground-truth evidence";
      pill.className = "ic-pill ic-status-pill ic-st-verified-pill";
    } else if (v.verification_status === "confirmed_passed") {
      pill.textContent = `Confirmed (r${state.scenario.revision || 1})`;
      pill.title = "All reviewable steps practitioner-confirmed (authoring valid; not independent forensic verification)";
      pill.className = "ic-pill ic-status-pill ic-st-tested";
    } else if (v.verification_status === "returned_unconfirmed" || (v.verification_status === "checks_passed" && (lt?.status === "passed" || v.execution_status === "completed"))) {
      pill.textContent = "Returned · review pending";
      pill.title = "Authoring valid; runner returned cleanly without error — awaiting practitioner review & confirmation";
      pill.className = "ic-pill ic-status-pill ic-st-returned";
    } else if (v.verification_status === "needs_review" || v.execution_status === "completed_with_review") {
      pill.textContent = "Awaiting review";
      pill.title = "Run finished with items to check. Check results here or in Journal.";
      pill.className = "ic-pill ic-status-pill ic-st-stale";
    } else if (v.layers?.semantic?.status === "unverified") {
      pill.textContent = "Unverified state";
      pill.title = "State graph contains unverified checks";
      pill.className = "ic-pill ic-status-pill ic-st-stale";
    } else if (!v.operational_ready) {
      const anyOffline = (v.layers?.operational?.devices || []).some((d) => !d.online);
      pill.textContent = anyOffline ? "Authoring · Device offline" : "Authoring · Preflight pending";
      pill.title = "Authoring validation passed; click to view pre-execution device or version readiness checks";
      pill.className = "ic-pill ic-status-pill ic-st-stale";
    } else {
      pill.textContent = "Plan checked";
      pill.title = "Review plan checks; this preview does not run on phones.";
      pill.className = "ic-pill ic-status-pill ic-st-validated";
    }
    renderSuggestionBar();
    renderTestStepper();
  }

  function renderSuggestionBar() {
    const bar = $("#suggestion-bar");
    const allSug = [
      ...(state.nextCompat?.suggestions || []),
      ...(state.lastValidation?.suggestions || []),
    ];
    const selId = state.selectedNodes.size === 1 ? Array.from(state.selectedNodes)[0] : "";
    const sug = (selId && allSug.find((s) => s.target_node_id === selId || s.before_node_id === selId)) || allSug[0];
    if (!sug) {
      bar.hidden = true;
      bar.innerHTML = "";
      return;
    }
    bar.hidden = false;
    bar.innerHTML = `<span>${esc(sug.reason)}</span>` +
      `<button type="button" id="apply-suggestion-btn" class="ic-btn-xs">+ Insert ${esc(sug.insert_label)}</button>`;
    bar.dataset.suggestion = JSON.stringify(sug);
  }

  function stepObservedState(result) {
    if (Object.hasOwn(result, "reported_observed_state")) return result.reported_observed_state || "Unreported";
    const states = result.diagnostics?.observed_states;
    return states?.length ? states.join(", ") : "Unreported";
  }

  function computeStepperElapsedText(t) {
    if (!t) return "";
    if (t.total_elapsed_ms != null && !["paused", "in_progress", "cancelling"].includes(t.status)) {
      return formatExecDuration(t.total_elapsed_ms);
    }
    const startMs = t.started_at ? Date.parse(t.started_at) : NaN;
    if (!Number.isFinite(startMs)) return "";
    const endMs = (t.ended_at && !["paused", "in_progress", "cancelling"].includes(t.status))
      ? Date.parse(t.ended_at)
      : Date.now();
    return formatExecDuration(Math.max(0, endMs - startMs));
  }

  function renderTestStepper() {
    const bar = $("#test-stepper");
    const t = state.activeTest;
    clearInterval(stepperElapsedTimer);
    stepperElapsedTimer = null;
    if (!t || t.status === "aborted") {
      bar.hidden = true;
      bar.innerHTML = "";
      return;
    }
    bar.hidden = false;
    const idx = t.current_step_index || 0;
    const plan = t.step_plan || [];
    const total = plan.length;
    const results = t.step_results || [];
    const nextStep = plan[idx] || null;
    const prevStep = results.length ? results[results.length - 1] : null;
    const currentActive = t.status === "in_progress" ? nextStep : null;
    const afterNext = (t.status === "in_progress" && plan[idx + 1]) ? plan[idx + 1] : null;
    const stepNum = total ? Math.min(t.status === "in_progress" ? idx + 1 : Math.max(1, results.length || 1), total) : 0;

    const stateLabel = t.status === "cancelling" ? "Stopping after active step" :
      t.status === "in_progress" ? `Executing step ${stepNum}/${total}` :
      t.status === "passed" ? `Step run finished (${results.length}/${total})` :
      t.status === "needs_review" ? `Awaiting review (${results.length}/${total})` :
      t.status === "failed" ? `Step ${Math.min(results.length || idx, total)}/${total} failed` :
      `Step ${Math.min(idx + 1, total)}/${total}`;

    const elapsedTxt = computeStepperElapsedText(t);
    const stageTxt = t.current_stage || prevStep?.diagnostics?.execution_stage_label || prevStep?.diagnostics?.execution_stage || "";
    const prevIcon = prevStep?.app_id ? appLogo(prevStep.app_id, 14) : "";
    const curIcon = currentActive?.app_id ? appLogo(currentActive.app_id, 14) : "";
    const nextIcon = (afterNext || nextStep)?.app_id ? appLogo((afterNext || nextStep).app_id, 14) : "";

    const prevChip = prevStep
      ? `<span class="ic-stepper-step-chip" title="Previous step (${esc(prevStep.status)})">${prevIcon}<span>Prev: ${esc(prevStep.label)} (${esc(prevStep.status === "inconclusive" ? "review" : prevStep.status)})</span></span>`
      : "";
    const curChip = currentActive
      ? `<span class="ic-stepper-step-chip ic-stepper-current">${curIcon}<span>Current: ${esc(currentActive.label)}</span></span>`
      : "";
    const upcomingStep = t.status === "in_progress" ? afterNext : (t.status === "paused" ? nextStep : null);
    const nextChip = upcomingStep
      ? `<span class="ic-stepper-step-chip">${nextIcon}<span>Next: ${esc(upcomingStep.label)}</span></span>`
      : "";

    bar.innerHTML =
      `<strong>${esc(stateLabel)}</strong>` +
      (elapsedTxt ? `<span id="test-stepper-elapsed" class="ic-muted">${esc(elapsedTxt)}</span>` : "") +
      (stageTxt ? `<span class="ic-exec-meta-tag">${esc(stageTxt)}</span>` : "") +
      prevChip + curChip + nextChip +
      (t.status === "failed" && idx < total ? `<span class="ic-muted">(${total - idx} remaining halted)</span>` : "") +
      (prevStep ? `<span class="ic-muted">Observed: ${esc(stepObservedState(prevStep))}${prevStep.operator_review_state === "awaiting_review" ? " · Awaiting review" : ""}</span>` : "") +
      (t.status === "paused" && nextStep ? `<button type="button" id="test-step-btn" class="ic-pill ic-pill-run">Next step</button>` : "") +
      (["paused", "in_progress"].includes(t.status) ? `<button type="button" id="test-record-obs-btn" class="ic-btn-xs" style="border-color:var(--puma-warn-border,#DF9A4E);color:var(--puma-warn,#8A4F08);background:var(--puma-warn-soft,#FEF4E2);">Record observation</button>` : "") +
      (prevStep ? `<button type="button" id="test-inspect-btn" class="ic-btn-xs">Inspect</button>` : "") +
      (t.status === "needs_review" ? `<button type="button" id="test-open-journal-btn" class="ic-btn-xs">Open in Journal</button>` : "") +
      (["paused", "in_progress", "cancelling"].includes(t.status)
        ? `<button type="button" id="test-abort-btn" class="ic-pill ic-pill-danger"${t.status === "cancelling" ? " disabled" : ""}>Stop</button>`
        : `<button type="button" id="test-close-btn" class="ic-btn-xs">Close</button>`);

    const recObsStepBtn = $("#test-record-obs-btn", bar);
    if (recObsStepBtn) {
      recObsStepBtn.addEventListener("click", () => {
        const focusStep = currentActive || nextStep || prevStep || null;
        const devId = focusStep?.device_id || state.defaultDeviceId || state.devices?.[0]?.id || "";
        void import("/modules/observer-panel.js").then(({ openRecordObservationModal }) => {
          openRecordObservationModal({
            deviceId: devId,
            deviceAlias: deviceById(devId)?.alias || "",
            scenarioRunId: t.scenario_run_id || t.id || "",
            runId: focusStep?.run_id || "",
            stepId: focusStep?.node_id || focusStep?.id || "",
            stepLabel: focusStep?.label || "",
            devices: state?.devices || [],
            token: state?.config?.token || "",
          });
        });
      });
    }

    const openJournalBtn = $("#test-open-journal-btn", bar);
    if (openJournalBtn) {
      openJournalBtn.addEventListener("click", () => {
        const trigger = document.querySelector('#workspace-mode-switch [data-workspace-mode="journal"]')
          || document.querySelector('[data-workspace-mode="journal"]')
          || document.querySelector("#runs-btn");
        trigger?.click();
      });
    }

    if (["paused", "in_progress", "cancelling"].includes(t.status)) {
      stepperElapsedTimer = setInterval(() => {
        const el = $("#test-stepper-elapsed");
        if (el && state.activeTest) el.textContent = computeStepperElapsedText(state.activeTest);
      }, 1000);
    }
  }

  return { detectScenarioTargetMix, renderRunModeControl, syncStopButtonVisibility, renderStatusIndicators,
    stepObservedState, renderTestStepper, renderSuggestionBar };
}
