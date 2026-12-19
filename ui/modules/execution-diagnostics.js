import { esc } from "/modules/text.js";
import { appLogo } from "/icons.js";

export function createExecutionDiagnostics({
  $, $$, state, api, captureDownloadUrl, closeExecNodePopover, closePopovers, deriveExecNodeBadge,
  derivePractitionerReviewSummary, deviceById, formatPractitionerTimestamp, formatTimestampSource,
  formatTimingOrNotRecorded, getStoredReviewer, openExecutionInspector, playSound, positionExecNodePopover,
  refreshRecording, refreshRunsSummaryBadge, renderCanvas, safeCaptureUrl, setStoredReviewer, toast,
  validateCurrentScenario
}) {
  function collectNodeEvidence(runNode, diagSummary, legacyDiag) {
    const out = [];
    const seen = new Set();
    const pushItem = (kind, label, url, downloadUrl = "") => {
      const cleanUrl = safeCaptureUrl(url);
      if (!cleanUrl || seen.has(cleanUrl)) return;
      seen.add(cleanUrl);
      out.push({
        kind: String(kind || "artifact"),
        label: label || "Artefact",
        url: cleanUrl,
        download_url: captureDownloadUrl(cleanUrl, downloadUrl),
      });
    };
    if (Array.isArray(diagSummary?.evidence)) {
      for (const ev of diagSummary.evidence) {
        pushItem(ev?.kind, ev?.label, ev?.url, ev?.download_url);
      }
    }
    pushItem("screenshot", "Screenshot", legacyDiag?.screenshot_url);
    pushItem("ui_hierarchy", "UI hierarchy", legacyDiag?.ui_hierarchy_url);
    pushItem("gtl", "GTL", legacyDiag?.gtl_log_url);
    return out;
  }

  function renderEvidenceBarHtml(evidenceItems, scopeId) {
    if (!evidenceItems.length) return "";
    const links = evidenceItems.map((ev, idx) =>
      `<span class="ic-exec-ev-pair">` +
      `<button type="button" class="ic-btn-xs" data-exec-preview="${esc(scopeId)}" data-ev-idx="${idx}">${esc(ev.label)}</button>` +
      (ev.download_url ? `<a class="ic-btn-xs" href="${esc(ev.download_url)}" download title="Download original ${esc(ev.label)}">↓</a>` : "") +
      `</span>`
    ).join(" ");
    return `<div class="ic-exec-evidence-bar">${links}</div><div id="exec-preview-${esc(scopeId)}" class="ic-exec-preview" hidden></div>`;
  }

  async function showEvidencePreview(containerEl, ev) {
    if (!containerEl || !ev) return;
    const currentlySame = !containerEl.hidden && containerEl.dataset.activeUrl === ev.url;
    if (currentlySame) {
      containerEl.hidden = true;
      containerEl.innerHTML = "";
      delete containerEl.dataset.activeUrl;
      return;
    }
    containerEl.dataset.activeUrl = ev.url;
    containerEl.hidden = false;
    const headHtml = `<div class="ic-exec-preview-head"><strong>${esc(ev.label)}</strong>` +
      `<span style="display:inline-flex;gap:6px;">` +
      `<a href="${esc(ev.url)}" target="_blank" rel="noopener">Open full tab</a>` +
      (ev.download_url ? `<a href="${esc(ev.download_url)}" download>Download</a>` : "") +
      `</span></div>`;

    if (ev.kind === "screenshot") {
      containerEl.innerHTML = `${headHtml}<img class="ic-exec-preview-img" src="${esc(ev.url)}" alt="${esc(ev.label)}">`;
      return;
    }
    containerEl.innerHTML = `${headHtml}<div class="ic-muted">Loading ${esc(ev.label)}…</div>`;
    try {
      const resp = await fetch(ev.url);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const txt = await resp.text();
      const pre = document.createElement("pre");
      pre.className = "ic-log-pre ic-exec-preview-pre";
      pre.textContent = txt.length > 40000 ? `${txt.slice(0, 40000)}\n… (truncated; open full tab or download for complete bytes)` : txt;
      containerEl.innerHTML = headHtml;
      containerEl.append(pre);
    } catch (err) {
      containerEl.innerHTML = `${headHtml}<div class="ic-muted">Unable to load inline preview: ${esc(err.message)}</div>`;
    }
  }

  if (typeof window !== "undefined") {
    window.__pumaFormatPractitionerTimestamp = formatPractitionerTimestamp;
  }

  function renderTimingGridHtml(timing, legacyDiag, node = null) {
    const t = timing || {};
    const startedAt = t.started_at || node?.started_at || "";
    const endedAt = t.ended_at || node?.ended_at || "";
    const totalMs = t.total_elapsed_ms ?? legacyDiag?.duration_ms ?? null;
    const shotAt = t.screenshot_captured_at || "";
    const shotProv = t.screenshot_timestamp_provenance_label || formatTimestampSource(t.screenshot_timestamp_provenance);
    const shotDisplay = shotAt
      ? `${formatPractitionerTimestamp(shotAt, "UTC")} (${shotProv})`
      : "Not recorded";

    const rows = [
      ["Execution started", formatPractitionerTimestamp(startedAt, "UTC"), startedAt],
      ["Runner return / ended", formatPractitionerTimestamp(endedAt, "UTC"), endedAt],
      ["Duration", formatTimingOrNotRecorded(totalMs), ""],
      ["Runner duration", formatTimingOrNotRecorded(t.runner_duration_ms), ""],
      ["Screenshot captured", shotDisplay, shotAt],
    ];
    if (t.native_puma_started_at || t.native_puma_ended_at) {
      const nativeVal = t.native_puma_started_at && t.native_puma_ended_at && t.native_puma_started_at !== t.native_puma_ended_at
        ? `${formatPractitionerTimestamp(t.native_puma_started_at, "UTC")} -> ${formatPractitionerTimestamp(t.native_puma_ended_at, "UTC")}`
        : formatPractitionerTimestamp(t.native_puma_started_at || t.native_puma_ended_at, "UTC");
      rows.push(["Native PUMA timestamp", `${nativeVal} (Native PUMA recorded timestamp)`, t.native_puma_started_at || t.native_puma_ended_at]);
    }
    if (t.device_reported_at) {
      rows.push(["Device-reported time", `${formatPractitionerTimestamp(t.device_reported_at, "UTC")} (Device-reported clock)`, t.device_reported_at]);
    }
    const otherArts = (Array.isArray(t.artifact_timestamps) ? t.artifact_timestamps : [])
      .filter((a) => a && a.kind !== "Screenshot" && a.captured_at);
    for (const art of otherArts.slice(0, 4)) {
      const provLbl = art.provenance_label || formatTimestampSource(art.provenance);
      rows.push([`Artefact (${art.name})`, `${formatPractitionerTimestamp(art.captured_at, "UTC")} (${provLbl})`, art.captured_at]);
    }
    rows.push(["Clock provenance", t.timestamp_source_label || formatTimestampSource(t.timestamp_source), ""]);
    if (t.attempt_id || t.run_id) {
      const refParts = [t.run_id ? `Run ${t.run_id}` : "", t.attempt_id ? `Attempt ${t.attempt_id}` : ""].filter(Boolean);
      rows.push(["Correlation ref", refParts.join(" · "), ""]);
    }
    return `<div class="ic-exec-timing-grid">${rows.map(([k, v, rawIso]) =>
      `<div class="ic-exec-timing-item"${rawIso ? ` title="ISO 8601 UTC: ${esc(rawIso)}"` : ""}><span>${esc(k)}</span><span>${esc(v)}</span></div>`
    ).join("")}</div>`;
  }

  function buildConciseDiagnosticText({
    actionLabel, appName, statusLabel, execStatusLabel, reviewSummary,
    durationText, headline, activityStartedText = "", metaBits = [],
    knownIssue = null, guidance = null, timing = null, legacyDiag = null, errorSummary = "",
    isSynthetic = false, intendedActivity = null,
  }) {
    const lines = [];
    const execLbl = execStatusLabel || statusLabel || "Recorded";
    lines.push(`${actionLabel || "Action"}${appName ? ` · ${appName}` : ""} [${execLbl}${durationText ? ` · ${durationText}` : ""}]`);
    if (intendedActivity?.available && intendedActivity.summary) {
      lines.push(`Intended activity: ${intendedActivity.summary}`);
      if (intendedActivity.scenario_revision != null) {
        lines.push(`Inherited from executed scenario revision r${intendedActivity.scenario_revision}`);
      }
      if (Array.isArray(intendedActivity.parameter_resolutions) && intendedActivity.parameter_resolutions.length) {
        for (const pr of intendedActivity.parameter_resolutions) {
          lines.push(`- ${pr.label || pr.field}: planned ${pr.planned} -> resolved ${pr.resolved}`);
        }
      }
    } else if (intendedActivity && intendedActivity.available === false) {
      lines.push(`Intended activity: ${intendedActivity.unavailable_reason || "Intended activity details are unavailable for this historical execution."}`);
    }
    if (isSynthetic) lines.push("Execution channel: Synthetic simulation (no physical device actions dispatched)");
    if (headline) lines.push(`Outcome: ${headline}`);
    if (activityStartedText) lines.push(`Activity started: ${activityStartedText}`);
    if (reviewSummary) {
      lines.push(`Practitioner review: ${reviewSummary.reviewLabel} · Independent verification: ${reviewSummary.verifyLabel}`);
    }
    if (knownIssue && knownIssue.corroborated_by_hierarchy) {
      lines.push(`Known compatibility issue (${knownIssue.id}): ${knownIssue.summary}`);
    }
    for (const m of metaBits) {
      if (m && m !== activityStartedText) lines.push(`- ${m}`);
    }
    if (errorSummary) lines.push(`Failure reason: ${errorSummary}`);
    const t = timing || {};
    lines.push(`Execution started: ${formatPractitionerTimestamp(t.started_at, "UTC")}`);
    lines.push(`Runner return / ended: ${formatPractitionerTimestamp(t.ended_at, "UTC")}`);
    if (t.screenshot_captured_at) {
      const sProv = t.screenshot_timestamp_provenance_label || formatTimestampSource(t.screenshot_timestamp_provenance);
      lines.push(`Screenshot captured: ${formatPractitionerTimestamp(t.screenshot_captured_at, "UTC")} (${sProv})`);
    } else {
      lines.push("Screenshot captured: Not recorded");
    }
    if (t.native_puma_started_at || t.native_puma_ended_at) {
      lines.push(`Native PUMA timestamp: ${formatPractitionerTimestamp(t.native_puma_started_at || t.native_puma_ended_at, "UTC")} (Native PUMA recorded timestamp)`);
    }
    const otherArtTs = (Array.isArray(t.artifact_timestamps) ? t.artifact_timestamps : [])
      .filter((a) => a && a.kind !== "Screenshot" && a.captured_at);
    for (const art of otherArtTs.slice(0, 4)) {
      lines.push(`Artefact (${art.name}): ${formatPractitionerTimestamp(art.captured_at, "UTC")} (${art.provenance_label || formatTimestampSource(art.provenance)})`);
    }
    const totalMs = t.total_elapsed_ms ?? legacyDiag?.duration_ms ?? null;
    const timingParts = [
      totalMs != null ? `Duration ${formatTimingOrNotRecorded(totalMs)}` : "",
      t.runner_duration_ms != null ? `Runner ${formatTimingOrNotRecorded(t.runner_duration_ms)}` : "",
    ].filter(Boolean);
    if (timingParts.length) lines.push(`Timing: ${timingParts.join(" · ")}`);
    lines.push(`Timestamp provenance: ${t.timestamp_source_label || formatTimestampSource(t.timestamp_source)} — host dispatch and runner return timestamps do not prove the exact moment an on-device activity occurred.`);
    if (t.run_id || t.attempt_id) {
      lines.push(`Correlation ref: ${[t.run_id ? `Run ${t.run_id}` : "", t.attempt_id ? `Attempt ${t.attempt_id}` : ""].filter(Boolean).join(" · ")}`);
    }
    if (guidance?.summary) lines.push(`Recovery: ${guidance.summary}`);
    if (Array.isArray(guidance?.steps) && guidance.steps.length) {
      for (const s of guidance.steps) lines.push(`  * ${s}`);
    }
    return lines.join("\n");
  }

  function copyDiagnosticSummary(text, triggerBtn = null) {
    const payload = String(text || "");
    if (navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(payload).then(() => {
        toast("Concise diagnostic summary copied.");
        if (triggerBtn) {
          const prev = triggerBtn.textContent;
          triggerBtn.textContent = "Copied";
          setTimeout(() => { triggerBtn.textContent = prev; }, 1400);
        }
      }).catch(() => toast("Clipboard copy unavailable in this browser context.", true));
    } else {
      toast("Clipboard API unavailable in this browser context.", true);
    }
  }

  function renderConfigSnapshotHtml(snap) {
    if (!snap || typeof snap !== "object") return "";
    const personaName = snap.assigned_persona?.name || "";
    const acct = snap.configured_account || {};
    const acctDesc = acct.display && acct.identifier && acct.display !== acct.identifier
      ? `${acct.display} (${acct.identifier})`
      : (acct.display || acct.identifier || "None");
    const acctStatusLabels = {
      not_configured: "Not configured",
      persona_fallback: "Persona fallback",
      configured: "Configured (login unconfirmed)",
    };
    const acctStatus = acct.is_login_confirmed
      ? "Login confirmed"
      : (acctStatusLabels[acct.status] || acct.status || "Not configured");
    const revTxt = snap.device_profile_revision ? `Profile rev ${snap.device_profile_revision}` : "";
    const intRev = snap.integration_revision ? String(snap.integration_revision).slice(0, 12) : "—";
    return `<div class="ic-exec-snapshot-box">` +
      `<h4>Configuration at execution</h4>` +
      `<div class="ic-exec-prov-list">` +
        `<div class="ic-exec-prov-row"><span class="ic-exec-prov-lbl">Device</span><span class="ic-exec-prov-val">${esc(snap.device_alias || snap.device_id || "—")}${revTxt ? ` · ${esc(revTxt)}` : ""}</span></div>` +
        (personaName ? `<div class="ic-exec-prov-row"><span class="ic-exec-prov-lbl">Assigned persona</span><span class="ic-exec-prov-val">${esc(personaName)}</span></div>` : "") +
        `<div class="ic-exec-prov-row"><span class="ic-exec-prov-lbl">Configured account</span><span class="ic-exec-prov-val">${esc(acctDesc)} (${esc(acctStatus)})</span></div>` +
        `<div class="ic-exec-prov-row"><span class="ic-exec-prov-lbl">${snap.is_synthetic ? "Example app version" : "App version on file"}</span><span class="ic-exec-prov-val"><code>${esc(snap.fixture_version || snap.app_version_installed || "Not recorded")}</code> · rev <code>${esc(intRev)}</code></span></div>` +
      `</div>` +
    `</div>`;
  }

  function deriveReviewProvenanceModel(rev) {
    const pr = rev?.practitioner_review;
    const prOutcome = pr?.verification_outcome || "";
    const prLabel = prOutcome === "confirmed" ? "✓ Confirmed"
      : prOutcome === "contradicted" ? "✗ Contradicted"
      : prOutcome === "inconclusive" ? "? Unable to confirm"
      : "● Review pending";
    const prCls = prOutcome === "confirmed" ? "ic-prov-ok"
      : prOutcome === "contradicted" ? "ic-prov-bad"
      : prOutcome === "inconclusive" ? "ic-prov-warn"
      : "ic-prov-muted";
    const prStamp = pr?.recorded_at ? ` · ${new Date(pr.recorded_at).toLocaleString()}` : "";
    const prActorNote = pr ? ` (${pr.actor || "practitioner"}${prStamp})` : "";
    const expObsTxt = rev?.expected_state_observed === true ? "Runner reported expected state"
      : rev?.expected_state_observed === false ? "Runner reported a different state"
      : "No runner state reading";
    const expObsCls = rev?.expected_state_observed === true ? "ic-prov-ok"
      : rev?.expected_state_observed === false ? "ic-prov-bad"
      : "ic-prov-warn";
    const chips = [
      { cls: rev?.execution_returned ? "ic-prov-ok" : "ic-prov-bad", text: rev?.execution_returned ? "✓ Returned cleanly" : "✗ Did not return cleanly" },
      { cls: expObsCls, text: expObsTxt },
      { cls: rev?.evidence_captured ? "ic-prov-ok" : "ic-prov-muted", text: rev?.evidence_captured ? "✓ Evidence captured" : "— No evidence captured" },
      { cls: prCls, text: prLabel + prActorNote },
      { cls: rev?.independently_verified ? "ic-prov-ok" : "ic-prov-muted", text: rev?.independently_verified ? "File check matched" : "No independent file check" },
    ];
    return {
      prOutcome,
      actorVal: getStoredReviewer() || "",
      noteVal: pr?.observed_note || "",
      chipsHtml: `<div class="ic-exec-prov-chips">${chips.map((c) => `<span class="ic-exec-prov-chip ${c.cls}">${esc(c.text)}</span>`).join("")}</div>`,
    };
  }

  function renderStepReviewFormHtml(rev, idPrefix, radioName = `${idPrefix}-verdict`) {
    if (!rev?.available) return "";
    const { prOutcome, actorVal, noteVal, chipsHtml } = deriveReviewProvenanceModel(rev);
    return `
      <form id="${esc(idPrefix)}-review-form" class="ic-exec-review-box">
        ${chipsHtml}
        <div class="ic-exec-radios" role="radiogroup" aria-label="Practitioner verdict">
          <label class="ic-exec-radio"><input type="radio" name="${esc(radioName)}" value="confirmed"${prOutcome === "confirmed" ? " checked" : ""}><span>I observed the intended activity</span></label>
          <label class="ic-exec-radio"><input type="radio" name="${esc(radioName)}" value="contradicted"${prOutcome === "contradicted" ? " checked" : ""}><span>The intended activity did not occur</span></label>
          <label class="ic-exec-radio"><input type="radio" name="${esc(radioName)}" value="inconclusive"${prOutcome === "inconclusive" ? " checked" : ""}><span>Unable to confirm</span></label>
        </div>
        <div class="ic-exec-review-action-row">
          <input id="${esc(idPrefix)}-actor" type="text" maxlength="80" value="${esc(actorVal)}" placeholder="practitioner" aria-label="Reviewer">
          <input id="${esc(idPrefix)}-note" type="text" maxlength="400" value="${esc(noteVal)}" placeholder="Optional evidence note" aria-label="Evidence note">
          <button type="submit" id="${esc(idPrefix)}-save-btn" class="ic-pill ic-pill-run">Save confirmation</button>
        </div>
      </form>`;
  }

  async function submitStepReview({ rev, formEl, radioName, actorId, noteId, saveBtnId, runId, selectedNodeId = "" }) {
    const verdictEl = formEl.querySelector(`input[name="${radioName}"]:checked`);
    if (!verdictEl) {
      toast("Select a practitioner confirmation verdict first.", true);
      return;
    }
    const actor = ($(`#${actorId}`, formEl)?.value || "").trim();
    if (!actor) { toast("Enter your reviewer name or ID.", true); return; }
    const observed_note = ($(`#${noteId}`, formEl)?.value || "").trim();
    const saveBtn = $(`#${saveBtnId}`, formEl);
    if (saveBtn) saveBtn.disabled = true;
    try {
      setStoredReviewer(actor);
      await api(`runs/${encodeURIComponent(rev.run_id)}/verify-step`, {
        attempt_id: rev.attempt_id,
        step_id: rev.step_id,
        subject_sha256: rev.subject_sha256,
        operator_verdict: verdictEl.value,
        actor,
        observed_note,
      });
      const refreshed = runId ? await api(`scenario-runs/${encodeURIComponent(runId)}`) : null;
      if (refreshed && state.activeRunId && state.activeRunId === runId) {
        state.activeRun = refreshed;
      }
      renderCanvas();
      if (!$("#exec-node-popover")?.hidden && state.execPopoverNodeId) {
        openExecNodePopover(state.execPopoverNodeId);
      }
      if ($("#aux-dialog")?.open && $("#aux-dialog-body")?.dataset.runInspector === runId && refreshed) {
        openExecutionInspector(
          refreshed,
          $("#aux-dialog-body")._runHistory || [],
          selectedNodeId || null,
          $("#aux-dialog-body")._inspOpts || {},
        );
      }
      void refreshRunsSummaryBadge();
      if (state.recording?.id) void refreshRecording();
      void validateCurrentScenario(true);
      playSound("interface", "save");
      toast("Practitioner confirmation saved.");
    } catch (err) {
      toast(err.message, true);
    } finally {
      if (saveBtn) saveBtn.disabled = false;
    }
  }

  function execToneClassForBadge(badgeKey) {
    if (badgeKey === "running") return "tone-running";
    if (badgeKey === "verified") return "tone-verified";
    if (badgeKey === "confirmed") return "tone-passed";
    if (badgeKey === "returned" || badgeKey === "passed") return "tone-returned";
    if (badgeKey === "needs_review" || badgeKey === "inconclusive") return "tone-review";
    if (badgeKey === "failed" || badgeKey === "rejected") return "tone-failed";
    return "tone-skipped";
  }

  function openExecNodePopover(execNodeId, anchorEl = null) {
    const srun = state.activeRun;
    const pop = $("#exec-node-popover");
    if (!srun || !pop) return;
    const runNode = srun.nodes?.[execNodeId];
    if (!runNode) return;
    if (srun.interruption_review) {
      closeExecNodePopover();
      openExecutionInspector(srun, [], execNodeId);
      return;
    }
    const preserveSame = !pop.hidden && state.execPopoverNodeId === execNodeId;
    const prevTechOpen = preserveSame ? Boolean($(".ic-exec-tech", pop)?.open) : false;
    const prevTraceOpen = preserveSame ? Boolean($(".ic-exec-traceback-details", pop)?.open) : false;
    const prevSnapOpen = preserveSame ? Boolean($(".ic-exec-snap-details", pop)?.open) : false;
    const prevPreviewUrl = preserveSame && !$("#exec-preview-pop", pop)?.hidden ? ($("#exec-preview-pop", pop)?.dataset?.activeUrl || "") : "";
    closePopovers("exec-node-popover");
    state.execPopoverNodeId = execNodeId;

    const meta = srun.node_meta?.[execNodeId] || {};
    const diag = runNode.diagnostic_summary || {};
    const legacyDiag = srun.fitness?.node_diagnostics?.[execNodeId] || {};
    const badge = deriveExecNodeBadge(runNode);
    const toneCls = execToneClassForBadge(badge.key);
    pop.classList.remove("tone-running", "tone-verified", "tone-passed", "tone-returned", "tone-review", "tone-failed", "tone-skipped");
    pop.classList.add(toneCls);

    const appId = diag.app_id || meta.app_id || state.scenario.nodes.find((n) => n.id === execNodeId)?.app_id || "";
    const appName = diag.app_name || meta.app_name || state.apps[appId]?.name || appId || "Action";
    const actionLabel = diag.action_label || meta.label || state.scenario.nodes.find((n) => n.id === execNodeId)?.label || execNodeId;
    const bpLine = meta.blueprint_label
      ? `<div class="ic-muted" style="font-size:11px;">Blueprint: ${esc(meta.blueprint_label)}${meta.step_index ? ` · Step ${meta.step_index}/${meta.step_total || "?"}` : ""}</div>`
      : "";

    const headline = diag.headline || legacyDiag.reconciliation_reason || runNode.outcome || runNode.error || `State: ${badge.label}`;
    const reviewSummary = derivePractitionerReviewSummary(runNode);
    const stageLabel = diag.execution_stage_label || diag.execution_stage || "Not recorded";
    const knownIssue = diag.known_compatibility_issue?.corroborated_by_hierarchy ? diag.known_compatibility_issue : null;
    const compatCardHtml = (diag.installed_version || diag.supported_version || diag.execution_stage || knownIssue)
      ? `<div class="ic-exec-compat-card">` +
          `<div class="ic-exec-compat-grid">` +
            `<div class="ic-exec-compat-cell"><span>Installed version</span><strong>${esc(diag.installed_version || "Not recorded")}</strong></div>` +
            `<div class="ic-exec-compat-cell"><span>Supported version</span><strong>${esc(diag.supported_version || "Pinned")}</strong></div>` +
            `<div class="ic-exec-compat-cell"><span>Execution stage</span><strong>${esc(stageLabel)}</strong></div>` +
          `</div>` +
          (knownIssue
            ? `<div class="ic-exec-known-issue" role="note"><strong>${esc(knownIssue.title || "Matches known compatibility issue")} (${esc(knownIssue.id)})</strong><div>${esc(knownIssue.summary)}</div><div class="ic-muted" style="margin-top:2px;color:var(--ic-warn-ink);">${esc(knownIssue.detail)}</div></div>`
            : "") +
        `</div>`
      : "";

    const paramsObj = diag.parameters || legacyDiag.parameters || {};
    const paramSummary = Object.entries(paramsObj)
      .filter(([, v]) => v !== "" && v !== null && v !== undefined)
      .slice(0, 5)
      .map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : String(v)}`)
      .join(" · ");

    const evidenceItems = collectNodeEvidence(runNode, diag, legacyDiag);
    const evidenceHtml = evidenceItems.length
      ? `<div class="ic-pop-ev-strip"><span class="ic-pop-section-mini-lbl">Captured evidence</span>${renderEvidenceBarHtml(evidenceItems, "pop")}</div>`
      : `<div class="ic-pop-ev-strip"><span class="ic-pop-section-mini-lbl">Captured evidence</span><div class="ic-muted" style="font-size:11.5px;">No screenshot, UI hierarchy, or GTL artefact recorded for this step.</div></div>`;

    const guidance = diag.recovery_guidance;
    let guidanceHtml = "";
    if (guidance && (guidance.summary || (guidance.steps || []).length || guidance.retry_allowed_safely === false)) {
      const stepsList = Array.isArray(guidance.steps) && guidance.steps.length
        ? `<ul>${guidance.steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>`
        : "";
      const retryMsg = diag.activity_started === false
        ? "Automatic retry disabled: inspect captured screen and resolve navigation/interruption state first."
        : "Automatic retry blocked: re-running is unsafe because the activity may have occurred on device.";
      const retryWarn = guidance.retry_allowed_safely === false
        ? `<div class="ic-exec-guidance-blocked">${retryMsg}</div>`
        : "";
      guidanceHtml = `<details class="ic-details ic-exec-guidance-details">` +
        `<summary>Recovery guidance</summary>` +
        `<div class="ic-exec-guidance" style="margin-top:6px;">` +
          (guidance.summary ? `<strong>Guidance:</strong> ${esc(guidance.summary)}` : "") +
          stepsList + retryWarn +
        `</div>` +
      `</details>`;
    }

    const tech = diag.technical || {};
    const techDetails = [
      deviceById(runNode.device_id)?.alias ? `Device: ${deviceById(runNode.device_id).alias}` : (runNode.device_id ? `Device: ${runNode.device_id}` : ""),
      runNode.run_id ? `Evidence run: ${runNode.run_id}` : "",
      (tech.observed_states || legacyDiag.observed_states)?.length ? `Observed states: ${(tech.observed_states || legacyDiag.observed_states).join(", ")}` : "",
      tech.foreground_package || legacyDiag.foreground_package ? `Foreground package: ${tech.foreground_package || legacyDiag.foreground_package}` : "",
      tech.appium_error || legacyDiag.appium_error ? `Appium error: ${tech.appium_error || legacyDiag.appium_error}` : "",
      runNode.error ? `Error: ${runNode.error}` : "",
    ].filter(Boolean).join("\n");
    const rawTrace = String(tech.traceback || legacyDiag.traceback || "").trim();
    const conciseSummaryText = buildConciseDiagnosticText({
      actionLabel,
      appName,
      statusLabel: badge.label,
      execStatusLabel: badge.label,
      reviewSummary,
      durationText: badge.durationText,
      headline,
      activityStartedText: diag.activity_started_text || "",
      metaBits: [
        stageLabel ? `Stage: ${stageLabel}` : "",
        diag.version_drift ? `Installed version ${diag.installed_version || "?"} vs supported ${diag.supported_version || "?"}` : "",
      ].filter(Boolean),
      knownIssue,
      guidance,
      timing: runNode.timing,
      legacyDiag,
      errorSummary: runNode.error || tech.appium_error || legacyDiag.appium_error || "",
      isSynthetic: Boolean(srun?.is_synthetic_simulation || srun?.execution_channel === "synthetic" || runNode?.is_synthetic_simulation),
    });

    const rev = runNode.review;
    const reviewHtml = renderStepReviewFormHtml(rev, "exec-pop", "exec-verdict");
    const snapHtml = runNode.configuration_snapshot
      ? `<details class="ic-details ic-exec-snap-details" data-exec-section="8-config"${prevSnapOpen ? " open" : ""}><summary>Configuration at execution</summary>${renderConfigSnapshotHtml(runNode.configuration_snapshot)}</details>`
      : "";

    pop.innerHTML = `
      <div class="ic-exec-pop-head">
        <div class="ic-exec-pop-title">
          ${appId ? appLogo(appId, 18) : ""}
          <div>
            <strong>${esc(actionLabel)} · ${esc(appName)}</strong>
            ${bpLine}
          </div>
          <span class="ic-node-status ${badge.pillCls}" style="margin-top:0;">${esc(badge.label)}${badge.durationText ? ` · ${esc(badge.durationText)}` : ""}</span>
        </div>
        <div class="ic-exec-pop-actions">
          <button type="button" id="exec-pop-full-btn" class="ic-btn-xs" title="Open full-run Execution Inspector at this step">Full view</button>
          <button type="button" id="exec-pop-copy-btn" class="ic-btn-xs ic-copy-diag-btn" title="Copy concise diagnostic summary without raw traceback">Copy summary</button>
          <button type="button" id="exec-pop-close" class="ic-mini-btn" aria-label="Close" title="Close (Esc)">✕</button>
        </div>
      </div>
      <div class="ic-exec-pop-body">
        <div class="ic-pop-hero ${toneCls}">
          <p class="ic-exec-headline" data-exec-section="1-outcome"><strong>${esc(headline)}</strong></p>
          ${diag.activity_started_text ? `<div class="ic-exec-activity-started ic-muted" data-exec-section="2-activity">${esc(diag.activity_started_text)}${paramSummary ? ` (${esc(paramSummary)})` : ""}</div>` : ""}
        </div>
        ${compatCardHtml ? `<div data-exec-section="3-compat">${compatCardHtml}</div>` : ""}
        <div data-exec-section="4-evidence">${evidenceHtml}</div>
        <div class="ic-exec-timing-block" data-exec-section="5-timing"><h4>Execution timing</h4>${renderTimingGridHtml(runNode.timing, legacyDiag)}<div class="ic-muted" style="font-size:10.5px;">Host start and runner return timestamps reflect the workstation clock and do not prove the exact moment an on-device activity occurred.</div></div>
        ${guidanceHtml ? `<div data-exec-section="6-recovery">${guidanceHtml}</div>` : ""}
        <details class="ic-details ic-exec-tech" data-exec-section="7-technical"${prevTechOpen ? " open" : ""}>
          <summary>Technical diagnostics</summary>
          ${techDetails ? `<pre class="ic-log-pre" style="max-height:140px;">${esc(techDetails)}</pre>` : `<div class="ic-muted">No additional technical metadata recorded.</div>`}
          ${rawTrace ? `<details class="ic-details ic-exec-traceback-details"${prevTraceOpen ? " open" : ""}><summary>Raw technical traceback</summary><pre class="ic-log-pre" style="max-height:170px;">${esc(rawTrace)}</pre></details>` : ""}
        </details>
        ${reviewHtml}
        ${snapHtml}
      </div>
    `;

    pop.hidden = false;
    $("#exec-pop-full-btn", pop)?.addEventListener("click", () => {
      closeExecNodePopover();
      openExecutionInspector(srun, [], execNodeId);
    });
    const copyBtn = $("#exec-pop-copy-btn", pop);
    if (copyBtn) {
      copyBtn.dataset.diagSummary = conciseSummaryText;
      copyBtn.addEventListener("click", () => copyDiagnosticSummary(conciseSummaryText, copyBtn));
    }
    positionExecNodePopover(anchorEl, execNodeId);
    if (prevPreviewUrl) {
      const matchEv = evidenceItems.find((ev) => ev.url === prevPreviewUrl);
      if (matchEv) {
        void showEvidencePreview($("#exec-preview-pop", pop), matchEv).then(() => positionExecNodePopover(anchorEl, execNodeId));
      }
    }

    $("#exec-pop-close", pop)?.addEventListener("click", closeExecNodePopover);
    for (const prevBtn of $$("[data-exec-preview]", pop)) {
      prevBtn.addEventListener("click", () => {
        const ev = evidenceItems[Number(prevBtn.dataset.evIdx)];
        void showEvidencePreview($("#exec-preview-pop", pop), ev).then(() => positionExecNodePopover(anchorEl, execNodeId));
      });
    }
    const revForm = $("#exec-pop-review-form", pop);
    if (revForm && rev?.available) {
      revForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        await submitStepReview({
          rev,
          formEl: revForm,
          radioName: "exec-verdict",
          actorId: "exec-pop-actor",
          noteId: "exec-pop-note",
          saveBtnId: "exec-pop-save-btn",
          runId: srun.id || state.activeRunId,
        });
      });
    }
  }

  return { collectNodeEvidence, renderEvidenceBarHtml, showEvidencePreview, renderTimingGridHtml,
    buildConciseDiagnosticText, copyDiagnosticSummary, renderConfigSnapshotHtml, renderStepReviewFormHtml,
    submitStepReview, execToneClassForBadge, openExecNodePopover };
}
