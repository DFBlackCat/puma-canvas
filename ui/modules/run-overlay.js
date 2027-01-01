import { esc } from "/modules/text.js";
import { appLogo } from "/icons.js";
import { isRunAwaitingIntervention } from "/modules/intervention-panel.js";

export const LONG_RUNNING_WARN_MS = 60_000;
export const LONG_RUNNING_CRITICAL_MS = 120_000;

export function formatStepStopReason(runNode) {
  if (!runNode || typeof runNode !== "object") return "";
  const diag = runNode.diagnostic_summary || {};
  const st = String(runNode.state || "").toLowerCase();
  const skipReason = String(runNode.skip_reason || "").trim().toLowerCase();
  const rawHeadline = String(diag.headline || runNode.error || runNode.outcome || "")
    .replace(/\s+/g, " ")
    .trim();
  const exitCode = runNode.exit_code ?? diag.exit_code ?? null;
  const hasExit = exitCode !== null && exitCode !== undefined && String(exitCode).trim() !== "";
  const exitSuffix = hasExit && !/\bexit\s*-?\d+/i.test(rawHeadline) ? ` (exit ${exitCode})` : "";

  let text = "";
  if (st === "awaiting_intervention") {
    text = rawHeadline || "Paused for operator intervention";
  } else if (skipReason === "dependency_skipped") {
    text = "Skipped (dependency)";
  } else if (skipReason === "best_effort_skipped") {
    text = "Best-effort skipped";
  } else if (skipReason === "operator_skipped") {
    text = "Skipped (operator)";
  } else if (skipReason === "operator_unresolved") {
    text = "Unresolved (operator)";
  } else if (/plan\s+changed|blueprint\s+changed/i.test(rawHeadline) && /stop|before|pre[- ]driver|reconcil/i.test(rawHeadline)) {
    text = "Stopped before start: plan changed";
  } else if (/stopped before (?:the )?(?:driver )?start|pre[- ]driver/i.test(rawHeadline) || diag.execution_stage === "pre_driver") {
    const cleaned = rawHeadline.replace(/^stopped before (?:the )?(?:driver )?start[:\s—-]*/i, "").trim();
    text = cleaned ? `Stopped before start: ${cleaned}` : "Stopped before driver start";
  } else if (/could not recogni[sz]e|unknown screen|screen not recogni[sz]ed|unrecogni[sz]ed screen/i.test(rawHeadline)) {
    text = `Could not recognise app screen${exitSuffix}`;
  } else if (rawHeadline) {
    text = (st === "failed" || st === "inconclusive") ? `${rawHeadline}${exitSuffix}` : rawHeadline;
  } else if (st === "failed") {
    text = `Execution failed${exitSuffix}`;
  } else if (st === "inconclusive") {
    text = "Stopped · review required";
  } else if (st === "cancelled") {
    text = "Stopped (cancelled)";
  } else if (st === "not_attempted") {
    text = "Not attempted";
  } else if (st === "skipped") {
    text = "Skipped";
  }

  text = text.replace(/!+/g, "").trim();
  if (text.length > 90) {
    return `${text.slice(0, 89).trimEnd()}…`;
  }
  return text;
}

export function evaluateLongRunningState(startedIso, nowMs = Date.now(), timeoutS = null) {
  const ts = typeof startedIso === "number" ? startedIso : Date.parse(String(startedIso || ""));
  if (!Number.isFinite(ts)) {
    return { isLong: false, isCritical: false, elapsedMs: 0, thresholdMs: LONG_RUNNING_WARN_MS };
  }
  const elapsedMs = Math.max(0, nowMs - ts);
  const thresholdMs = (Number.isFinite(timeoutS) && timeoutS > 0)
    ? Math.max(15_000, Math.min(LONG_RUNNING_WARN_MS, Math.round(timeoutS * 500)))
    : LONG_RUNNING_WARN_MS;
  const criticalMs = Math.max(LONG_RUNNING_CRITICAL_MS, thresholdMs * 2);
  return {
    isLong: elapsedMs >= thresholdMs,
    isCritical: elapsedMs >= criticalMs,
    elapsedMs,
    thresholdMs,
  };
}

export function buildLongRunPromptHtml({ nodeId, promptKey, elapsedText, isCritical = false }) {
  return (
    `<div class="ic-long-run-float${isCritical ? " is-critical" : ""}" data-long-run-key="${esc(promptKey)}" role="status" aria-live="polite">` +
      `<div class="ic-long-run-head">` +
        `<span class="ic-long-run-q" aria-hidden="true">?</span>` +
        `<div class="ic-long-run-copy">` +
          `<strong>Taking longer than usual (<span data-long-run-elapsed>${esc(elapsedText)}</span>)</strong>` +
          `<span>A notification or prompt may be in the way on the phone. Do you want to dismiss it?</span>` +
        `</div>` +
      `</div>` +
      `<div class="ic-long-run-actions">` +
        `<button type="button" class="ic-btn-xs ic-long-run-btn-primary" data-long-run-log="${esc(nodeId)}" data-long-run-key="${esc(promptKey)}">Yes, log dismissal</button>` +
        `<button type="button" class="ic-btn-xs ic-btn-danger" data-long-run-stop="1">Stop run</button>` +
        `<button type="button" class="ic-btn-xs" data-long-run-dismiss="${esc(promptKey)}">Dismiss</button>` +
      `</div>` +
    `</div>`
  );
}

export function syncLongRunFloat(card, { nodeId, promptKey, elapsedText, isCritical = false, dismissed = false } = {}) {
  const existingFloat = card?.querySelector?.(".ic-long-run-float") || null;
  if (dismissed || !promptKey) {
    existingFloat?.remove();
    return null;
  }
  if (existingFloat && existingFloat.dataset?.longRunKey === promptKey) {
    existingFloat.classList.toggle("is-critical", Boolean(isCritical));
    const liveEl = existingFloat.querySelector?.("[data-long-run-elapsed]");
    if (liveEl && liveEl.textContent !== elapsedText) {
      liveEl.textContent = elapsedText;
    }
    return existingFloat;
  }
  existingFloat?.remove();
  const tpl = document.createElement("div");
  tpl.innerHTML = buildLongRunPromptHtml({ nodeId, promptKey, elapsedText, isCritical });
  const nextEl = tpl.firstElementChild;
  if (nextEl && card) {
    card.appendChild(nextEl);
  }
  return nextEl || null;
}

let _journalJumpHandler = null;
let _visibilityChangeHandler = null;
const _interventionClickBound = new WeakSet();

export function createRunOverlay({ $, $$, state, deviceById, formatExecDuration, isScenarioDirty, playSound, renderCanvas, syncStopButtonVisibility, onOpenStepInJournal = null }) {
  function nodeTimeoutSeconds(nodeId) {
    if (!nodeId) return null;
    const rn = state.activeRun?.nodes?.[nodeId];
    const scenarioNode = Array.isArray(state.scenario?.nodes)
      ? state.scenario.nodes.find((n) => n.id === nodeId)
      : null;
    const rawCandidates = [
      rn?.timeout_s,
      rn?.diagnostic_summary?.timeout_s,
      scenarioNode?.timing?.timeout_s,
      scenarioNode?.timeout_s,
      state.scenario?.defaults?.timeout_s,
    ];
    for (const raw of rawCandidates) {
      const n = Number(raw);
      if (Number.isFinite(n) && n > 0) return n;
    }
    return null;
  }

  function isSlowBannerSuppressed(card, nodeId) {
    if (!card) return true;
    if (card.classList.contains("ic-exec-intervention") || isRunAwaitingIntervention(state.activeRun)) return true;
    const pending = state.activeRun?.pending_intervention;
    if (pending?.fast_missing_element === true && (!nodeId || pending.node_id === nodeId)) return true;
    const rn = nodeId ? state.activeRun?.nodes?.[nodeId] : null;
    if (rn) {
      const st = String(rn.state || "").toLowerCase();
      if (st && st !== "running") return true;
      if (rn.fast_missing_element === true) return true;
      const diag = rn.diagnostic_summary || {};
      if (diag.fast_missing_element === true || diag.failure_classification === "fast_missing_element") return true;
    }
    return false;
  }

  function updateElapsedAndLongRunning() {
    const el = $("#run-overlay-elapsed");
    if (el && state.activeRun) el.textContent = computeRunElapsedText(state.activeRun);
    const now = Date.now();
    const activeCardsWithLiveSpan = new Set();
    for (const span of $$("[data-live-started-at]")) {
      const startedIso = span.dataset.liveStartedAt || "";
      const ts = Date.parse(startedIso);
      if (!Number.isFinite(ts)) continue;
      const elapsedText = formatExecDuration(Math.max(0, now - ts));
      span.textContent = elapsedText;

      const card = span.closest?.(".ic-node, .ic-projection-card");
      if (!card) continue;
      const nodeId = card.dataset?.nodeId || card.dataset?.projNodeId || "";
      if (isSlowBannerSuppressed(card, nodeId)) {
        card.classList.remove("ic-exec-long-running", "ic-exec-long-critical");
        card.querySelector?.(".ic-long-run-float")?.remove();
        continue;
      }
      activeCardsWithLiveSpan.add(card);
      const lr = evaluateLongRunningState(startedIso, now, nodeTimeoutSeconds(nodeId));
      card.classList.toggle("ic-exec-long-running", lr.isLong);
      card.classList.toggle("ic-exec-long-critical", lr.isCritical);
      if (!lr.isLong) {
        card.querySelector?.(".ic-long-run-float")?.remove();
        continue;
      }
      const promptKey = `${state.activeRun?.id || "run"}:${nodeId}:${startedIso}`;
      if (!flaggedLongRunningKeys.has(promptKey)) {
        flaggedLongRunningKeys.add(promptKey);
        playSound?.("execution", "review");
      }
      if (!card.classList.contains("ic-node") || !nodeId) continue;
      syncLongRunFloat(card, {
        nodeId,
        promptKey,
        elapsedText,
        isCritical: lr.isCritical,
        dismissed: isLongRunPromptDismissed(promptKey),
      });
    }
    for (const stale of $$(".ic-long-run-float")) {
      const card = stale.closest?.(".ic-node, .ic-projection-card");
      const nodeId = card?.dataset?.nodeId || card?.dataset?.projNodeId || "";
      if (!card || !activeCardsWithLiveSpan.has(card) || isSlowBannerSuppressed(card, nodeId)) {
        card?.classList?.remove("ic-exec-long-running", "ic-exec-long-critical");
        stale.remove();
      }
    }
  }

  if (typeof document !== "undefined") {
    if (_visibilityChangeHandler) {
      document.removeEventListener("visibilitychange", _visibilityChangeHandler);
    }
    _visibilityChangeHandler = () => {
      if (document.visibilityState === "visible") {
        updateElapsedAndLongRunning();
      }
    };
    document.addEventListener("visibilitychange", _visibilityChangeHandler);
  }

  if (typeof window !== "undefined" && typeof onOpenStepInJournal === "function") {
    if (_journalJumpHandler) {
      window.removeEventListener("puma:open-step-in-journal", _journalJumpHandler);
    }
    _journalJumpHandler = (ev) => {
      const detail = ev?.detail || {};
      onOpenStepInJournal(detail);
    };
    window.addEventListener("puma:open-step-in-journal", _journalJumpHandler);
  }

  function bindInterventionCardClick(container) {
    if (!container || typeof container.addEventListener !== "function" || _interventionClickBound.has(container)) return;
    _interventionClickBound.add(container);
    container.addEventListener("click", (ev) => {
      const target = ev.target;
      if (!target || typeof target.closest !== "function") return;
      const card = target.closest(".ic-node, .ic-projection-card");
      if (!card) return;
      const nid = card.dataset?.nodeId || card.dataset?.projNodeId || "";
      if (!nid || !state.activeRun) return;
      const pendingNodeId = state.activeRun?.pending_intervention?.node_id || "";
      const rn = state.activeRun?.nodes?.[nid] || null;
      const isInterventionCard = Boolean(
        card.classList.contains("ic-exec-intervention")
        || (pendingNodeId && nid === pendingNodeId)
        || rn?.state === "awaiting_intervention"
      );
      if (!isInterventionCard) return;
      ev.preventDefault();
      ev.stopPropagation();
      window.dispatchEvent(new CustomEvent("puma:open-intervention-panel", {
        detail: { runId: state.activeRun?.id || state.activeRunId || "", nodeId: nid },
      }));
    }, true);
  }
  if (typeof document !== "undefined") {
    bindInterventionCardClick($("#node-layer"));
    bindInterventionCardClick($("#plan-projection"));
  }
  let overlayElapsedTimer = null;
  let lastTrackedRunId = "";
  const flaggedLongRunningKeys = new Set();
  const dismissedLongRunPrompts = new Set();

  function syncRunTracker(runId) {
    const clean = String(runId || "");
    if (clean !== lastTrackedRunId) {
      lastTrackedRunId = clean;
      flaggedLongRunningKeys.clear();
      dismissedLongRunPrompts.clear();
    }
  }

  function dismissLongRunPrompt(key) {
    if (key) dismissedLongRunPrompts.add(String(key));
  }

  function isLongRunPromptDismissed(key) {
    return Boolean(key && dismissedLongRunPrompts.has(String(key)));
  }

  function reopenLongRunPrompt(key) {
    if (key) dismissedLongRunPrompts.delete(String(key));
  }

  function execBadgeIconSvg(key) {
    if (key === "running") {
      return `<svg class="ic-exec-st-svg ic-exec-spin-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><circle cx="8" cy="8" r="5.5" stroke="currentColor" stroke-width="1.8" stroke-opacity="0.25"/><path d="M8 2.5a5.5 5.5 0 0 1 5.5 5.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>`;
    }
    if (key === "intervention") {
      return `<svg class="ic-exec-st-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><circle cx="8" cy="8" r="6" stroke="currentColor" stroke-width="1.5"/><path d="M6.4 5.5v5M9.6 5.5v5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>`;
    }
    if (key === "verified") {
      return `<svg class="ic-exec-st-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M8 1.8 13 4v3.8c0 3.2-2.1 5.6-5 6.4-2.9-.8-5-3.2-5-6.4V4l5-2.2Z" stroke="currentColor" stroke-width="1.4"/><path d="M5.4 8.1 7.2 9.9 10.7 6.3" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
    }
    if (key === "confirmed") {
      return `<svg class="ic-exec-st-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><circle cx="8" cy="8" r="6" stroke="currentColor" stroke-width="1.5"/><path d="M5.2 8.2 7.1 10.1 10.9 6" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
    }
    if (key === "passed" || key === "returned") {
      return `<svg class="ic-exec-st-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M3.8 8.3 6.6 11 12.2 5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
    }
    if (key === "needs_review") {
      return `<svg class="ic-exec-st-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><circle cx="8" cy="8" r="6" stroke="currentColor" stroke-width="1.5"/><path d="M8 4.8v3.7M8 11v.4" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>`;
    }
    if (key === "failed" || key === "rejected") {
      return `<svg class="ic-exec-st-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><circle cx="8" cy="8" r="6" stroke="currentColor" stroke-width="1.5"/><path d="M5.7 5.7 10.3 10.3M10.3 5.7 5.7 10.3" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>`;
    }
    if (key === "cancelled") {
      return `<svg class="ic-exec-st-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><circle cx="8" cy="8" r="6" stroke="currentColor" stroke-width="1.5"/><rect x="5.6" y="5.6" width="4.8" height="4.8" rx="0.8" fill="currentColor"/></svg>`;
    }
    if (key === "skipped") {
      return `<svg class="ic-exec-st-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M4.5 8h7" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>`;
    }
    return `<svg class="ic-exec-st-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><circle cx="8" cy="8" r="5.5" stroke="currentColor" stroke-width="1.5" stroke-dasharray="2.5 2"/></svg>`;
  }

  function parseActionRepetition(runNode, configuredRepeat = 1) {
    const fitCur = Number(runNode?.action_iteration);
    const fitTot = Number(runNode?.action_iteration_total);
    if (Number.isFinite(fitTot) && fitTot > 1 && Number.isFinite(fitCur) && fitCur >= 1) {
      return { current: fitCur, total: fitTot };
    }
    const outcome = String(runNode?.outcome || "");
    const m = outcome.match(/action\s+rep\s+(\d+)\s*\/\s*(\d+)/i);
    if (m) {
      return { current: Number(m[1]), total: Number(m[2]) };
    }
    return { current: 1, total: Math.max(1, Number(configuredRepeat || 1)) };
  }

  function bpEntryRepIndex(bpNodeId, rawId, srun) {
    const fitRep = Number(srun?.fitness?.blueprint_nodes?.[rawId]?.repetition);
    if (Number.isFinite(fitRep) && fitRep >= 1) return fitRep;
    const s = String(rawId || "");
    const pref = `${bpNodeId}__r`;
    if (s.startsWith(pref)) {
      const m = s.slice(pref.length).match(/^(\d+)__/);
      if (m) return Number(m[1]);
    }
    const mAny = s.match(/__r(\d+)__/);
    return mAny ? Number(mAny[1]) : 1;
  }

  function deriveExecNodeBadge(runNode) {
    const revOutcome = runNode?.review?.practitioner_review?.verification_outcome || "";
    const st = runNode?.state || "pending";
    const durMs = runNode?.timing?.total_elapsed_ms ?? runNode?.timing?.runner_duration_ms ?? null;
    const showDur = durMs !== null && durMs !== undefined && !["skipped", "pending"].includes(st);
    const durationText = showDur ? formatExecDuration(durMs) : "";
    const liveStartedAt = (st === "running" && runNode?.started_at) ? String(runNode.started_at) : "";
    const isUncertain = Boolean(
      runNode?.diagnostic_summary?.failure_classification === "uncertain_physical_effect"
      || /uncertain|unknown state/i.test(String(runNode?.diagnostic_summary?.headline || runNode?.outcome || ""))
    );
    const needsConfirmDot = Boolean(
      st === "passed" && runNode?.review?.available && !runNode?.review?.practitioner_review && !runNode?.review?.independently_verified
    );

    if (runNode?.recovery_label) {
      const returned = runNode.recovery_label === "Runner returned";
      return {key: returned ? "returned" : "needs_review", label: runNode.recovery_label,
        pillCls: returned ? "ic-st-returned" : "ic-st-inconclusive", accentCls: "ic-exec-review",
        tooltip: "See the host receipts in the interruption review.", durationText: "", liveStartedAt: "", needsConfirmDot: false};
    }
    const pendingInt = state.activeRun?.pending_intervention || null;
    const isPendingInterventionNode = Boolean(
      st === "awaiting_intervention"
      || (pendingInt && runNode && (
        (runNode.node_id && runNode.node_id === pendingInt.node_id)
        || (pendingInt.node_id && state.activeRun?.nodes?.[pendingInt.node_id] === runNode)
      ))
    );
    if (isPendingInterventionNode) {
      return {
        key: "intervention",
        label: "Intervention needed",
        pillCls: "ic-st-intervention",
        accentCls: "ic-exec-intervention",
        tooltip: pendingInt?.headline || "Paused awaiting operator intervention. Click to resolve.",
        durationText,
        liveStartedAt: "",
        needsConfirmDot: false,
      };
    }
    if (st === "running") {
      return {
        key: "running",
        label: "Running",
        pillCls: "ic-st-running",
        accentCls: "ic-exec-running",
        tooltip: "Executing. Click for live details.",
        durationText: durationText || "0s",
        liveStartedAt,
        needsConfirmDot: false,
      };
    }
    // Execution failure always remains Failed on canvas/inspector even if review metadata exists; never conflate with "Rejected".
    if (st === "failed") {
      return {
        key: "failed",
        label: "Failed",
        pillCls: "ic-st-failed",
        accentCls: "ic-exec-red",
        tooltip: runNode?.diagnostic_summary?.headline || runNode?.error || "Execution failed. Click for diagnostics.",
        durationText,
        liveStartedAt: "",
        needsConfirmDot: false,
      };
    }
    const repSum = runNode?.repetition_summary || {};
    const hasEarlierRejection = Boolean(repSum.has_earlier_rejection || repSum.has_any_rejection);
    const hasEarlierIssue = Boolean(repSum.has_earlier_failure || repSum.has_earlier_review || repSum.has_earlier_inconclusive_review);
    if (revOutcome === "contradicted" || hasEarlierRejection) {
      return {
        key: "rejected",
        label: "Rejected",
        pillCls: "ic-st-rejected",
        accentCls: "ic-exec-red",
        tooltip: revOutcome === "contradicted"
          ? "Practitioner review: intended activity did not occur"
          : "An earlier repetition was rejected by practitioner review. Inspect repetition history.",
        durationText,
        liveStartedAt: "",
        needsConfirmDot: false,
      };
    }
    if (hasEarlierIssue) {
      return {
        key: "needs_review",
        label: "Awaiting review",
        pillCls: "ic-st-needs-review",
        accentCls: "ic-exec-amber",
        tooltip: repSum.has_earlier_failure
          ? "An earlier attempt failed. Check result here or in Journal."
          : "An earlier attempt needs review. Check result here or in Journal.",
        durationText,
        liveStartedAt: "",
        needsConfirmDot: false,
      };
    }
    if (runNode?.review?.independently_verified) {
      return {
        key: "verified",
        label: "Verified",
        pillCls: "ic-st-verified",
        accentCls: "ic-exec-verified",
        tooltip: "Independently verified against artefact digest",
        durationText,
        liveStartedAt: "",
        needsConfirmDot: false,
      };
    }
    if (revOutcome === "confirmed") {
      return {
        key: "confirmed",
        label: "Confirmed",
        pillCls: "ic-st-confirmed",
        accentCls: "ic-exec-green",
        tooltip: "Practitioner confirmed (not independent forensic verification).",
        durationText,
        liveStartedAt: "",
        needsConfirmDot: false,
      };
    }
    if (revOutcome === "inconclusive" || st === "inconclusive") {
      return {
        key: "needs_review",
        label: "Awaiting review",
        pillCls: "ic-st-needs-review",
        accentCls: "ic-exec-amber",
        tooltip: isUncertain
          ? "Outcome uncertain. Check captured evidence here or in Journal before retrying."
          : (runNode?.diagnostic_summary?.headline || "Check result here or in Journal."),
        durationText,
        liveStartedAt: "",
        needsConfirmDot: false,
      };
    }
    if (st === "skipped" || st === "not_attempted") {
      const skipReason = String(runNode?.skip_reason || "").trim().toLowerCase();
      if (skipReason === "dependency_skipped") {
        const blocker = runNode?.skipped_by_node_id ? ` after ${runNode.skipped_by_node_id}` : "";
        return {
          key: "skipped",
          label: "Skipped (dependency)",
          pillCls: "ic-st-skipped ic-st-skipped-dep",
          accentCls: "ic-exec-muted",
          tooltip: runNode?.diagnostic_summary?.headline || `Skipped due to skipped dependency${blocker}.`,
          durationText: "",
          liveStartedAt: "",
          needsConfirmDot: false,
        };
      }
      if (skipReason === "best_effort_skipped") {
        return {
          key: "skipped",
          label: "Best-effort skipped",
          pillCls: "ic-st-skipped ic-st-best-effort-skipped",
          accentCls: "ic-exec-amber",
          tooltip: runNode?.diagnostic_summary?.headline || "Skipped automatically under Best effort execution policy.",
          durationText: "",
          liveStartedAt: "",
          needsConfirmDot: false,
        };
      }
      if (skipReason === "operator_skipped") {
        return {
          key: "skipped",
          label: "Skipped (operator)",
          pillCls: "ic-st-skipped ic-st-skipped-op",
          accentCls: "ic-exec-muted",
          tooltip: runNode?.diagnostic_summary?.headline || "Skipped by operator decision.",
          durationText: "",
          liveStartedAt: "",
          needsConfirmDot: false,
        };
      }
      if (skipReason === "operator_unresolved") {
        return {
          key: "needs_review",
          label: "Unresolved (operator)",
          pillCls: "ic-st-needs-review",
          accentCls: "ic-exec-amber",
          tooltip: runNode?.diagnostic_summary?.headline || "Recorded as unresolved manual activity by operator.",
          durationText: "",
          liveStartedAt: "",
          needsConfirmDot: false,
        };
      }
      return {
        key: "skipped",
        label: st === "not_attempted" ? "Not attempted" : "Skipped",
        pillCls: "ic-st-skipped",
        accentCls: "ic-exec-muted",
        tooltip: runNode?.diagnostic_summary?.headline || runNode?.outcome || (st === "not_attempted" ? "Not attempted" : "Skipped"),
        durationText: "",
        liveStartedAt: "",
        needsConfirmDot: false,
      };
    }
    if (st === "cancelled") {
      return {
        key: "cancelled",
        label: "Cancelled",
        pillCls: "ic-st-cancelled",
        accentCls: "ic-exec-muted",
        tooltip: runNode?.outcome || "Cancelled",
        durationText,
        liveStartedAt: "",
        needsConfirmDot: false,
      };
    }
    if (st === "passed") {
      return {
        key: "returned",
        label: "Returned",
        pillCls: "ic-st-returned",
        accentCls: "ic-exec-returned",
        tooltip: needsConfirmDot
          ? "Execution returned without error; awaiting practitioner confirmation (not independently verified)."
          : "Execution checks returned. Click to inspect evidence or confirm.",
        durationText,
        liveStartedAt: "",
        needsConfirmDot,
      };
    }
    return {
      key: "pending",
      label: "Queued",
      pillCls: "ic-st-pending",
      accentCls: "ic-exec-muted",
      tooltip: "Queued for execution",
      durationText: "",
      liveStartedAt: "",
      needsConfirmDot: false,
    };
  }

  function derivePractitionerReviewSummary(runNode) {
    const rev = runNode?.review;
    const pr = rev?.practitioner_review;
    const prOutcome = pr?.verification_outcome || "";
    const reviewLabel = prOutcome === "confirmed"
      ? `Confirmed (${pr?.actor || "practitioner"})`
      : prOutcome === "contradicted"
        ? `Rejected: intended activity did not occur (${pr?.actor || "practitioner"})`
        : prOutcome === "inconclusive"
          ? `Inconclusive (${pr?.actor || "practitioner"})`
          : "Not reviewed";
    const verifyLabel = rev?.independently_verified ? "Independently verified" : "Not independently verified";
    return { reviewLabel, verifyLabel, prOutcome };
  }

  function computeRunElapsedText(srun) {
    if (!srun || srun.interruption_review) return "";
    const isRunning = ["running", "cancelling"].includes(srun.state) || isRunAwaitingIntervention(srun);
    if (!isRunning && srun.total_elapsed_ms != null) {
      return formatExecDuration(srun.total_elapsed_ms);
    }
    const startMs = srun.started_at ? Date.parse(srun.started_at) : NaN;
    if (!Number.isFinite(startMs)) return "";
    const endMs = (!isRunning && srun.ended_at) ? Date.parse(srun.ended_at) : Date.now();
    return formatExecDuration(Math.max(0, endMs - startMs));
  }

  function runDeviceAliasesText(srun) {
    if (!srun) return "";
    if (Array.isArray(srun.participating_devices) && srun.participating_devices.length) {
      const vals = [...new Set(srun.participating_devices.map((d) => d?.alias || d?.id).filter(Boolean))];
      if (vals.length) return vals.join(", ");
    }
    if (Array.isArray(srun.device_labels) && srun.device_labels.length) {
      return [...new Set(srun.device_labels.filter(Boolean))].join(", ");
    }
    const seen = new Set();
    const labels = [];
    for (const rn of Object.values(srun.nodes || {})) {
      const did = rn?.device_id;
      if (!did || seen.has(did)) continue;
      seen.add(did);
      const snapAlias = rn?.device_label_snapshot || rn?.configuration_snapshot?.device_alias;
      const mapped = (srun.device_labels && typeof srun.device_labels === "object") ? srun.device_labels[did] : "";
      labels.push(snapAlias || mapped || deviceById(did)?.alias || did);
    }
    if (labels.length) return [...new Set(labels)].join(", ");
    if (srun.device_labels && typeof srun.device_labels === "object") {
      const vals = [...new Set(Object.values(srun.device_labels).filter(Boolean))];
      if (vals.length) return vals.join(", ");
    }
    if (typeof srun.device_labels === "string" && srun.device_labels.trim()) {
      return srun.device_labels.trim();
    }
    return "";
  }

  function isRunHistoricalAgainstCanvas(srun) {
    if (!srun) return false;
    const sameScenario = !srun.scenario_id || !state.scenario.id || srun.scenario_id === state.scenario.id;
    if (!sameScenario) return true;
    if (srun.scenario_id && !state.scenario.id) return true;
    const runRev = srun.scenario_revision != null ? Number(srun.scenario_revision) : null;
    const curDraftRev = state.scenario.revision != null
      ? Number(state.scenario.revision)
      : (srun.scenario_current_revision != null ? Number(srun.scenario_current_revision) : null);
    if (srun.id && srun.id === state.activeRunId && (["running", "cancelling"].includes(srun.state) || isRunAwaitingIntervention(srun))) {
      return isScenarioDirty();
    }
    if (runRev != null && curDraftRev != null && runRev !== curDraftRev) {
      return true;
    }
    return srun.id === state.activeRun?.id && isScenarioDirty();
  }

  function humanNodeLabelFromRun(srun, nodeId) {
    const meta = srun?.node_meta?.[nodeId];
    if (meta) {
      if (meta.blueprint_label && meta.label && meta.blueprint_label !== meta.label) {
        return `${meta.blueprint_label} → ${meta.label}`;
      }
      if (meta.label) return meta.label;
    }
    const rn = srun?.nodes?.[nodeId];
    if (rn?.diagnostic_summary?.action_label) return rn.diagnostic_summary.action_label;
    return state.scenario.nodes.find((n) => n.id === nodeId)?.label || nodeId;
  }

  function positionRunOverlayPill() {
    const pill = $("#run-overlay-pill");
    const vp = $("#canvas-viewport");
    if (!pill || pill.hidden || !vp) return;
    const topBar = $(".ic-top-controls");
    const vpRect = vp.getBoundingClientRect();
    let top = 62;
    if (topBar) {
      const tbRect = topBar.getBoundingClientRect();
      if (tbRect.height > 0) {
        top = Math.max(58, Math.round(tbRect.bottom - vpRect.top + 8));
      }
    }
    pill.style.top = `${top}px`;
  }

  function dismissExecutionOverlay() {
    clearInterval(overlayElapsedTimer);
    overlayElapsedTimer = null;
    const wasRunning = ["running", "cancelling"].includes(state.activeRun?.state || "") || isRunAwaitingIntervention(state.activeRun);
    if (state.activeRun?.id) state.lastRunId = state.activeRun.id;
    state.activeRun = null;
    state.bpActiveRep = {};
    if (!wasRunning) {
      state.activeRunId = "";
    }
    closeExecNodePopover();
    renderCanvas();
  }

  function formatRunActiveStageLabel(srun) {
    const curId = srun?.current_node_id;
    if (!curId) return "";
    const rn = srun.nodes?.[curId];
    const rawStage = String(srun.current_stage || rn?.diagnostic_summary?.execution_stage_label || "");
    const m = rawStage.match(/Executing\s+iter\s+(\d+)\s*\/\s*(\d+),\s*action\s+rep\s+(\d+)\s*\/\s*(\d+)(?:,\s*attempt\s+(\d+)\s*\/\s*(\d+))?/i);
    if (m) {
      const parts = [];
      if (Number(m[4]) > 1) parts.push(`Rep ${m[3]}/${m[4]}`);
      if (Number(m[6] || 1) > 1) parts.push(`Attempt ${m[5]}/${m[6]}`);
      return parts.length ? parts.join(" · ") : "Executing";
    }
    return rawStage;
  }

  function renderRunOverlayPill() {
    const pill = $("#run-overlay-pill");
    if (!pill) return;
    clearInterval(overlayElapsedTimer);
    overlayElapsedTimer = null;
    const srun = state.activeRun;
    if (typeof document !== "undefined") {
      bindInterventionCardClick($("#node-layer"));
      bindInterventionCardClick($("#plan-projection"));
    }
    if (typeof window !== "undefined") {
      window.dispatchEvent(new CustomEvent("puma:active-run-updated", { detail: { run: srun || null } }));
    }
    if (!srun) {
      pill.hidden = true;
      pill.innerHTML = "";
      syncStopButtonVisibility();
      return;
    }
    pill.hidden = false;
    syncStopButtonVisibility();
    const st = srun.state || "running";
    const interrupted = Boolean(srun.interruption_review);
    const isPausedIntervention = !interrupted && isRunAwaitingIntervention(srun);
    const isRunning = !interrupted && (["running", "cancelling"].includes(st) || isPausedIntervention);

    const elapsedTxt = computeRunElapsedText(srun);
    const devChipsHtml = (Array.isArray(srun.participating_devices) && srun.participating_devices.length)
      ? `<span class="ic-run-dev-row">${srun.participating_devices.map((d) => {
          const col = deviceById(d?.id)?.color || "#94a3b8";
          return `<span class="ic-run-dev-chip"><span class="ic-dot" style="background-color:${esc(col)}"></span>${esc(d?.alias || d?.id || "")}</span>`;
        }).join(" ")}</span>`
      : (runDeviceAliasesText(srun) ? `<span class="ic-run-dev-chip">${esc(runDeviceAliasesText(srun))}</span>` : "");

    let activeStepHtml = "";
    let scenIterHtml = "";
    if (!interrupted && Number(srun.iterations_requested || 1) > 1) {
      const rawStage = String(srun.current_stage || srun.nodes?.[srun.current_node_id]?.outcome || "");
      const im = rawStage.match(/iter\s+(\d+)\s*\/\s*(\d+)/i);
      const curIter = im ? Number(im[1]) : Number(srun.iterations_completed || 1);
      const totIter = Number(srun.iterations_requested);
      scenIterHtml = `<span class="ic-run-iter-chip" title="Scenario repeat iteration">Iter ${Math.min(totIter, Math.max(1, curIter))}/${totIter}</span>`;
    }
    if (isRunning && srun.current_node_id) {
      const curName = humanNodeLabelFromRun(srun, srun.current_node_id);
      const curMeta = srun.node_meta?.[srun.current_node_id];
      const stageTxt = formatRunActiveStageLabel(srun);
      const appIco = curMeta?.app_id ? appLogo(curMeta.app_id, 14) : "";
      activeStepHtml = `<span class="ic-run-step-micro">${appIco}<span>${esc(curName)}${stageTxt ? ` (${esc(stageTxt)})` : ""}</span></span>`;
    }

    // Mutually exclusive ordered classification across planned actions (never double-count confirmations vs returned)
    const nodesMap = srun.nodes || {};
    const orderedIds = (Array.isArray(srun.ordered_node_ids) && srun.ordered_node_ids.length)
      ? srun.ordered_node_ids.filter((id) => Boolean(nodesMap[id]))
      : Object.keys(nodesMap);
    const extraIds = Object.keys(nodesMap).filter((id) => !orderedIds.includes(id));
    const allOrderedIds = [...orderedIds, ...extraIds];
    const plannedTotal = Math.max(Number(srun.planned_total ?? 0), allOrderedIds.length);

    let returnedCnt = 0;
    let verifiedCnt = 0;
    let confirmedCnt = 0;
    let rejectedCnt = 0;
    let reviewCnt = 0;
    let interventionCnt = 0;
    let failedCnt = 0;
    let skippedCnt = 0;
    let cancelledCnt = 0;
    let doneCnt = 0;
    const segItems = [];

    for (const nid of allOrderedIds) {
      const rn = nodesMap[nid];
      const ex = deriveExecNodeBadge(rn);
      const lbl = humanNodeLabelFromRun(srun, nid);
      segItems.push({ nid, key: ex.key, label: ex.label, nodeLabel: lbl });
      if (["verified", "confirmed", "rejected", "failed", "needs_review", "returned", "passed", "skipped", "cancelled"].includes(ex.key)) {
        doneCnt += 1;
      }
      if (ex.key === "verified") verifiedCnt += 1;
      else if (ex.key === "confirmed") confirmedCnt += 1;
      else if (ex.key === "rejected") rejectedCnt += 1;
      else if (ex.key === "failed") failedCnt += 1;
      else if (ex.key === "intervention") interventionCnt += 1;
      else if (ex.key === "needs_review") reviewCnt += 1;
      else if (ex.key === "returned" || ex.key === "passed") returnedCnt += 1;
      else if (ex.key === "cancelled") cancelledCnt += 1;
      else if (ex.key === "skipped") skippedCnt += 1;
    }
    const remainingCnt = Math.max(0, plannedTotal - doneCnt);
    const hasRejected = !isRunning && (srun.review_status === "contradicted" || rejectedCnt > 0 || Number(srun.review_counts?.contradicted || 0) > 0);
    const needsReviewRun = st === "completed_with_review"
      || (!isRunning && st !== "failed" && st !== "cancelled" && (
        reviewCnt > 0
        || Object.values(nodesMap).some((n) => n?.state === "inconclusive")
      ));
    const allVerified = srun.execution_channel === "physical" && !isRunning && st === "completed" && !hasRejected && plannedTotal > 0 && verifiedCnt === plannedTotal;
    const allConfirmed = srun.execution_channel === "physical" && !isRunning && st === "completed" && !hasRejected && plannedTotal > 0 && (confirmedCnt + verifiedCnt) === plannedTotal;
    const dotCls = isPausedIntervention ? "ic-run-dot-intervention"
      : isRunning ? "ic-run-dot-running"
      : (st === "failed" || hasRejected) ? "ic-run-dot-failed"
      : allVerified ? "ic-run-dot-verified"
      : allConfirmed ? "ic-run-dot-passed"
      : needsReviewRun ? "ic-run-dot-review"
      : st === "completed" ? "ic-run-dot-returned"
      : "ic-run-dot-review";
    const haltedOrSkippedCnt = failedCnt + skippedCnt + cancelledCnt + remainingCnt;
    const reviewHeadline = haltedOrSkippedCnt > 0
      ? "Stopped · review required"
      : "Finished · review required";
    const headline = interrupted ? "Interrupted · review required"
      : isPausedIntervention ? "Paused · intervention required"
      : srun.fitness?.rehearsal_fixture
      ? (isRunning ? "Rehearsing…" : st === "failed" ? "Rehearsal failed" : st === "cancelled" ? "Rehearsal stopped" : "Review rehearsal")
      : st === "running" ? "Execution running…"
      : st === "cancelling" ? "Stopping execution…"
      : st === "failed" ? "Execution failed"
      : hasRejected ? "Execution finished · review rejected"
      : st === "cancelled" ? "Execution cancelled"
      : needsReviewRun ? reviewHeadline
      : allVerified ? "Execution verified"
      : allConfirmed ? "Execution confirmed"
      : "Execution finished";
    const firstIssueNodeId = allOrderedIds.find((id) => {
      const n = nodesMap[id];
      return n?.state === "failed" || n?.state === "inconclusive";
    }) || allOrderedIds.find((id) => deriveExecNodeBadge(nodesMap[id]).key === "needs_review") || "";
    const hasFailureOrReview = failedCnt > 0 || reviewCnt > 0;
    const issueStopReason = (!isRunning && hasFailureOrReview && firstIssueNodeId)
      ? formatStepStopReason(nodesMap[firstIssueNodeId])
      : "";
    const failureBtnStyle = failedCnt > 0
      ? "background:var(--ic-bad-tint, var(--puma-bad-pill-bg));color:var(--ic-bad-ink, var(--puma-bad));border-color:var(--ic-bad-border, var(--puma-bad-border));font-weight:600;"
      : "background:var(--ic-warn-tint, var(--puma-warn-pill-bg));color:var(--ic-warn-ink, var(--puma-warn));border-color:var(--ic-warn-border, var(--puma-warn-border));font-weight:600;";
    const viewFailureBtnHtml = hasFailureOrReview
      ? `<button type="button" id="run-overlay-view-failure-btn" class="ic-pill ic-run-failure-btn" style="${failureBtnStyle}" title="Open the failed or halted step and logs in Journal">View failure &amp; logs</button>`
      : "";

    const countPills = [];
    if (interrupted) {
      countPills.push('<span class="ic-run-cnt ic-run-cnt-review">Inspect saved attempts by phone</span>');
    } else if (isRunning) {
      countPills.push(`<span class="ic-run-cnt">${doneCnt}/${plannedTotal} · ${remainingCnt} remaining</span>`);
      if (isPausedIntervention || interventionCnt) {
        countPills.push(`<span class="ic-run-cnt ic-run-cnt-intervention">Intervention required</span>`);
      }
      if (returnedCnt) countPills.push(`<span class="ic-run-cnt ic-run-cnt-returned" title="Runner returned without error; awaiting practitioner confirmation">${returnedCnt} returned</span>`);
      if (verifiedCnt) countPills.push(`<span class="ic-run-cnt ic-run-cnt-verified" title="Independently verified">${verifiedCnt} verified</span>`);
      if (confirmedCnt) countPills.push(`<span class="ic-run-cnt ic-run-cnt-confirmed" title="Practitioner confirmed">${confirmedCnt} confirmed</span>`);
      if (reviewCnt) countPills.push(`<span class="ic-run-cnt ic-run-cnt-review" title="Check result here or in Journal.">${reviewCnt} review</span>`);
      if (failedCnt) countPills.push(`<span class="ic-run-cnt ic-run-cnt-failed">${failedCnt} failed</span>`);
    } else {
      if (verifiedCnt) countPills.push(`<span class="ic-run-cnt ic-run-cnt-verified" title="Independently verified against artefact digest">${verifiedCnt} verified</span>`);
      if (confirmedCnt) countPills.push(`<span class="ic-run-cnt ic-run-cnt-confirmed" title="Practitioner confirmed observed activity (not independent verification)">${confirmedCnt} confirmed</span>`);
      if (returnedCnt) countPills.push(`<span class="ic-run-cnt ic-run-cnt-returned" title="Runner returned without error; practitioner confirmation &amp; independent verification separate">${returnedCnt} returned</span>`);
      if (reviewCnt) countPills.push(`<span class="ic-run-cnt ic-run-cnt-review" title="Check result here or in Journal.">${reviewCnt} review</span>`);
      if (rejectedCnt) countPills.push(`<span class="ic-run-cnt ic-run-cnt-rejected">${rejectedCnt} rejected</span>`);
      if (failedCnt) countPills.push(`<span class="ic-run-cnt ic-run-cnt-failed">${failedCnt} failed</span>`);
      if (skippedCnt && cancelledCnt) {
        countPills.push(`<span class="ic-run-cnt ic-run-cnt-skipped">${skippedCnt} skipped</span>`);
        countPills.push(`<span class="ic-run-cnt ic-run-cnt-skipped">${cancelledCnt} cancelled</span>`);
      } else if (cancelledCnt) {
        countPills.push(`<span class="ic-run-cnt ic-run-cnt-skipped" title="Stopped before or during dispatch">${cancelledCnt} skipped (cancelled)</span>`);
      } else if (skippedCnt) {
        countPills.push(`<span class="ic-run-cnt ic-run-cnt-skipped">${skippedCnt} skipped</span>`);
      }
      if (remainingCnt) countPills.push(`<span class="ic-run-cnt ic-run-cnt-skipped">${remainingCnt} remaining</span>`);
      if (!countPills.length) countPills.push(`<span class="ic-run-cnt">${doneCnt}/${plannedTotal}</span>`);
    }

    const curDraftRev = state.scenario.revision ?? srun.scenario_current_revision ?? srun.scenario_revision ?? 1;
    const runRev = srun.scenario_revision ?? 1;
    const isHistorical = isRunHistoricalAgainstCanvas(srun);
    const differentScenario = Boolean(srun.scenario_id && (!state.scenario.id || srun.scenario_id !== state.scenario.id));
    const technicalTitle = differentScenario
      ? `Historical run from another scenario (saved revision r${runRev})`
      : (Number(curDraftRev) === 0
        ? `Historical run from saved revision r${runRev} (canvas currently holds an unsaved draft)`
        : `Historical run from saved revision r${runRev} (current canvas revision r${curDraftRev}${isScenarioDirty() ? ", edited" : ""})`);
    const histShort = differentScenario
      ? "Previous run · different scenario"
      : (Number(curDraftRev) === 0
        ? "Previous run · unsaved canvas draft"
        : (isScenarioDirty() && Number(runRev) === Number(curDraftRev)
          ? "Previous run · canvas edited since"
          : "Previous run · earlier saved version"));
    const histBadge = isHistorical
      ? `<span class="ic-run-hist-tag" title="${esc(technicalTitle)}">${esc(histShort)}</span>`
      : "";
    const isSim = srun.execution_channel === "synthetic";
    const simBadge = isSim
      ? `<span class="ic-sim-chip" title="Deterministic synthetic simulation run: no physical handset actions dispatched.">Synthetic simulation</span>`
      : srun.execution_channel === "unknown" ? '<span class="ic-run-hist-tag">Source not established</span>' : "";

    const subItems = [
      elapsedTxt ? `<span id="run-overlay-elapsed">${esc(elapsedTxt)}</span>` : "",
      devChipsHtml,
      activeStepHtml,
      issueStopReason ? `<span class="ic-run-stop-reason" title="${esc(issueStopReason)}">${esc(issueStopReason)}</span>` : "",
    ].filter(Boolean);

    const trackHtml = segItems.length && !interrupted
      ? `<div class="ic-run-progress-track" role="img" aria-label="Execution progress: ${doneCnt} of ${plannedTotal} processed">${segItems.map((seg) =>
          `<span class="ic-run-seg ic-run-seg-${esc(seg.key)}" title="${esc(`${seg.nodeLabel}: ${seg.label}`)}"></span>`
        ).join("")}</div>`
      : "";

    const canRecordObs = isRunning || needsReviewRun || interrupted;
    const recordObsBtnHtml = canRecordObs
      ? `<button type="button" id="run-overlay-record-obs-btn" class="ic-pill" style="border-color:var(--puma-warn-border,#DF9A4E);color:var(--puma-warn,#8A4F08);background:var(--puma-warn-soft,#FEF4E2);" title="Log an out-of-scenario external observation (temporal context only)">Record observation</button>`
      : "";
    const resolveInterventionBtnHtml = isPausedIntervention
      ? `<button type="button" id="run-overlay-intervention-btn" class="ic-pill ic-pill-intervention" title="Open the operator intervention recovery panel">Resolve intervention</button>`
      : "";
    pill.innerHTML =
      `<div class="ic-run-overlay-row">` +
        `<div class="ic-run-overlay-main">` +
          `<span class="ic-run-dot ${dotCls}" aria-hidden="true"></span>` +
          `<div class="ic-run-overlay-copy">` +
            `<div class="ic-run-overlay-headline"><span>${esc(headline)}</span>${scenIterHtml}${simBadge}${histBadge}</div>` +
            (subItems.length ? `<div class="ic-run-overlay-sub">${subItems.join(" · ")}</div>` : "") +
          `</div>` +
        `</div>` +
        `<div class="ic-run-counts">${countPills.join(" ")}</div>` +
        `<div class="ic-run-overlay-actions">` +
          resolveInterventionBtnHtml +
          recordObsBtnHtml +
          viewFailureBtnHtml +
          `<button type="button" id="run-overlay-inspect-btn" class="ic-pill${isPausedIntervention ? "" : " ic-pill-run"}">Inspect run</button>` +
          (isRunning
            ? `<button type="button" id="run-overlay-stop-btn" class="ic-pill ic-pill-danger"${st === "cancelling" ? " disabled" : ""}>${st === "cancelling" ? "Stopping…" : "Stop"}</button>`
            : `<button type="button" id="run-overlay-edit-btn" class="ic-pill ic-run-edit-btn" title="Dismiss execution overlay and return to authoring canvas">Edit canvas</button>` +
              `<button type="button" id="run-overlay-close-btn" class="ic-mini-btn" aria-label="Dismiss execution overlay" title="Dismiss">✕</button>`) +
        `</div>` +
      `</div>` +
      trackHtml;

    const resolveIntBtn = $("#run-overlay-intervention-btn", pill);
    if (resolveIntBtn) {
      resolveIntBtn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        window.dispatchEvent(new CustomEvent("puma:open-intervention-panel", {
          detail: {
            runId: srun.id || state.activeRunId || "",
            nodeId: srun.pending_intervention?.node_id || "",
          },
        }));
      });
    }

    const recObsBtn = $("#run-overlay-record-obs-btn", pill);
    if (recObsBtn) {
      recObsBtn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        const curStepId = srun.current_node_id || firstIssueNodeId || "";
        const curNode = curStepId ? nodesMap[curStepId] : null;
        const firstDev = (Array.isArray(srun.participating_devices) && srun.participating_devices[0]) || null;
        const devId = curNode?.device_id || firstDev?.id || state.defaultDeviceId || state.devices?.[0]?.id || "";
        const devAlias = firstDev?.alias || deviceById(devId)?.alias || "";
        void import("/modules/observer-panel.js").then(({ openRecordObservationModal }) => {
          openRecordObservationModal({
            deviceId: devId,
            deviceAlias: devAlias,
            scenarioRunId: srun.id || state.activeRunId || "",
            runId: curNode?.run_id || "",
            stepId: curStepId,
            stepLabel: curStepId ? humanNodeLabelFromRun(srun, curStepId) : "",
            devices: state?.devices || [],
            token: state?.config?.token || "",
          });
        });
      });
    }

    const failBtn = $("#run-overlay-view-failure-btn", pill);
    if (failBtn) {
      failBtn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        if (typeof onOpenStepInJournal === "function") {
          const issueNode = firstIssueNodeId ? nodesMap[firstIssueNodeId] : null;
          onOpenStepInJournal({
            runId: srun.id || state.activeRunId || "",
            stepId: firstIssueNodeId,
            nodeRunId: issueNode?.run_id || "",
            focusTab: "evidence",
          });
        } else {
          $("#run-overlay-inspect-btn")?.click();
        }
      });
    }

    positionRunOverlayPill();
    syncRunTracker(srun?.id || state.activeRunId);
    if (isRunning) {
      updateElapsedAndLongRunning();
      overlayElapsedTimer = setInterval(updateElapsedAndLongRunning, 1000);
    }
  }

  function closeExecNodePopover() {
    state.execPopoverNodeId = "";
    const pop = $("#exec-node-popover");
    if (pop) {
      pop.hidden = true;
      pop.innerHTML = "";
    }
  }

  function positionExecNodePopover(anchorEl, nodeId) {
    const pop = $("#exec-node-popover");
    const vp = $("#canvas-viewport");
    if (!pop || !vp) return;
    const vpRect = vp.getBoundingClientRect();
    const topBar = $(".ic-top-controls");
    const pill = $("#run-overlay-pill");
    let minTop = 64;
    if (topBar) minTop = Math.max(minTop, Math.round(topBar.getBoundingClientRect().bottom - vpRect.top + 8));
    if (pill && !pill.hidden) minTop = Math.max(minTop, Math.round(pill.getBoundingClientRect().bottom - vpRect.top + 8));

    const targetEl = anchorEl ||
      $(`[data-inspect-exec-node="${CSS.escape(nodeId)}"]`) ||
      $(`.ic-node[data-node-id="${CSS.escape(nodeId.split("__")[0])}"]`);
    const popW = Math.min(440, Math.max(280, vpRect.width - 24));
    pop.style.width = `${popW}px`;
    const popH = Math.min(vpRect.height - minTop - 16, pop.offsetHeight || 360);

    let left = Math.max(12, Math.round((vpRect.width - popW) / 2));
    let top = minTop;
    if (targetEl) {
      const aRect = targetEl.getBoundingClientRect();
      const relRight = aRect.right - vpRect.left;
      const relLeft = aRect.left - vpRect.left;
      const relTop = aRect.top - vpRect.top;
      const relBottom = aRect.bottom - vpRect.top;
      if (vpRect.width - relRight >= popW + 18) {
        left = relRight + 10;
        top = relTop - 8;
      } else if (relLeft >= popW + 18) {
        left = relLeft - popW - 10;
        top = relTop - 8;
      } else {
        left = relLeft;
        top = relBottom + 8;
        if (top + popH > vpRect.height - 14 && relTop - popH - 10 >= minTop) {
          top = relTop - popH - 10;
        }
      }
    }
    const finalLeft = Math.round(Math.max(12, Math.min(vpRect.width - popW - 12, left)));
    const finalTop = Math.round(Math.max(minTop, Math.min(vpRect.height - Math.min(popH, 260) - 14, top)));
    pop.style.left = `${finalLeft}px`;
    pop.style.top = `${finalTop}px`;
    pop.style.right = "auto";
    pop.style.maxHeight = `${Math.max(200, Math.min(540, Math.round(vpRect.height - finalTop - 48)))}px`;
  }

  return { execBadgeIconSvg, parseActionRepetition, bpEntryRepIndex, deriveExecNodeBadge, derivePractitionerReviewSummary,
    computeRunElapsedText, runDeviceAliasesText, isRunHistoricalAgainstCanvas, humanNodeLabelFromRun,
    positionRunOverlayPill, dismissExecutionOverlay, renderRunOverlayPill, closeExecNodePopover, positionExecNodePopover,
    dismissLongRunPrompt, isLongRunPromptDismissed, reopenLongRunPrompt, formatStepStopReason };
}
