import { esc } from "/modules/text.js";
import { appLogo } from "/icons.js";

const TERMINAL_RUN = new Set(["completed", "completed_with_review", "failed", "cancelled"]);

function recordedCleanupScope(run, nodeId) {
  if (run.execution_channel !== "physical" || run.is_synthetic_simulation || run.fitness?.rehearsal_fixture
      || !TERMINAL_RUN.has(run.state) || !Array.isArray(run.attempt_receipts)) return null;
  const rows = run.attempt_receipts.filter(row => row?.node_id === nodeId);
  if (rows.length !== 1) return null;
  const [row] = rows;
  const actor = row.actor_device_id || "";
  if (row.scenario_run_id !== run.id || row.execution_channel !== "physical" ||
      !/^cr-[a-f0-9]{64}$/.test(row.receipt_id || "") || !/^[a-f0-9]{64}$/.test(actor) ||
      actor !== run.nodes?.[nodeId]?.device_id || !row.actor_epoch_id ||
      run.attempt_receipts.some(item => item?.execution_channel !== "physical") ||
      !/^[A-Za-z0-9][A-Za-z0-9_.-]{0,239}$/.test(row.output_key || "")) return null;
  return {scenario_run_id:run.id, receipt_id:row.receipt_id, device_id:actor, attempt:row.output_key,
    run_label:run.scenario_name || "Unnamed run", device_label:
      (run.historical_device_labels?.[actor] || "Test phone from the saved receipt") + " · ID …" + actor.slice(-8)};
}

export function createRunInspector({
  $, $$, state, api, buildConciseDiagnosticText, collectNodeEvidence, computeRunElapsedText,
  copyDiagnosticSummary, deriveExecNodeBadge, derivePractitionerReviewSummary, deviceById,
  duplicateRunScenario, execBadgeIconSvg, execToneClassForBadge, formatPractitionerTimestamp,
  getStoredReviewer, humanNodeLabelFromRun, isRunHistoricalAgainstCanvas, isScenarioDirty,
  openHistoricalCleanup, openRunExportModal, openRunsHistoryModal, playSound, refreshRecording, refreshRunsSummaryBadge,
  renderCanvas, renderConfigSnapshotHtml, renderEvidenceBarHtml, renderIntendedActivityCard,
  renderStepReviewFormHtml, renderTimingGridHtml, runDeviceAliasesText, safeArtifactDownloadUrl,
  setStoredReviewer, showEvidencePreview, submitStepReview, toast, validateCurrentScenario
}) {
  // Read-only host receipts and independent human checks use the same Runs view.
  const phoneStates = {seen:"Seen by practitioner", not_seen:"Not seen during check", unclear:"Could not tell",not_checked:"Not checked"};
  function renderPhoneChecks(run, receipt, refresh) {
    const card=document.createElement("section");
    card.className="ic-insp-card"; card.dataset.phoneReceipt=receipt.receipt_id;
    const host = receipt.outcome_unknown ? "Outcome unknown" : !receipt.finished_at ? "Admitted; no return recorded" :
      receipt.disposition === "passed" || receipt.disposition === "checks_passed" ? "Runner returned" : "Runner report: "+receipt.disposition.replaceAll("_"," ");
    card.innerHTML=`<h4>Phone observations</h4><p>Host: ${esc(host)} · Cycle ${esc(receipt.iteration)}, repetition ${esc(receipt.repetition)}, attempt ${esc(receipt.attempt)}.</p>`;
    for(const check of receipt.handset_checks || []) {
      const section=document.createElement("div"); section.className="ic-phone-check";
      section.dataset.phoneRole=check.role;
      const alias=run.historical_device_labels?.[check.device_id] || "";
      const peers = new Set((run.attempt_receipts || []).flatMap(r=>[r.actor_device_id,r.target_device_id]).filter(Boolean));
      let n=8; while(n<check.device_id.length && [...peers].some(d=>d!==check.device_id && d.endsWith(check.device_id.slice(-n)))) n++;
      const name=alias ? alias+" · "+check.device_id.slice(-n) : (check.device_id.length>24?"Canvas ID …"+check.device_id.slice(-n):check.device_id);
      const role=check.role==="actor"?"Action phone":"Target phone";
      section.title="Recorded Canvas device ID: "+check.device_id;
      const history = Array.isArray(check.history) ? check.history : [];
      const last = history.at(-1);
      section.innerHTML=`<p><strong>${esc(role)} · ${esc(name)}</strong><br><span>${esc(phoneStates[check.outcome] || "Not checked")}</span></p>`;
      if(check.history_status==="unbound") section.insertAdjacentHTML("beforeend","<p>The saved observation no longer matches this attempt. It is not counted.</p>");
      const prior=document.createElement("div"); prior.hidden=true;
      for(const item of history) {
        const entry=document.createElement("p");
        entry.textContent=(item.corrects?"Correction: ":"")+ (phoneStates[item.outcome] || "Not checked")+" · "+item.what+
          " · "+item.observer+" · Observed: "+(item.observed_at || "time unknown")+" · Recorded: "+item.recorded_at+
          (item.reference?" · Source label: "+item.reference:"")+(item.reason?" · Reason: "+item.reason:"");
        (item===last?section:prior).append(entry);
      }
      if(prior.childNodes.length){
        const toggle=document.createElement("button");toggle.type="button";toggle.className="ic-btn-xs";toggle.textContent="Show earlier observations";
        toggle.setAttribute("aria-expanded","false");toggle.addEventListener("click",()=>{prior.hidden=!prior.hidden;toggle.setAttribute("aria-expanded",String(!prior.hidden));toggle.textContent=prior.hidden?"Show earlier observations":"Hide earlier observations";});
        section.append(toggle,prior);
      }
      if(check.can_record){
        const open=document.createElement("button"); open.type="button"; open.className="ic-btn-xs";
        open.textContent=last?"Correct observation":"Add observation";
        const form=document.createElement("form"); form.hidden=true;
        form.className="ic-phone-check-form";
        form.innerHTML=`<label>What did you see?<select name="outcome" required><option value="">Choose</option><option value="seen">Seen on this phone</option><option value="not_seen">Not seen during my check</option><option value="unclear">Could not tell</option></select></label>
          <label>What you checked<input name="what" required maxlength="500" placeholder="e.g. I saw the attachment in the open conversation."></label>
          <label>Observer name or ID<input name="observer" required maxlength="80"></label>
          <label>Time observed, with offset (optional)<input name="observed_at" placeholder="2026-07-01T09:00:00+01:00"></label>
          <label>Source label (optional)<input name="reference" maxlength="96" placeholder="e.g. Bench notebook page 7"></label>
          ${last?'<label>Reason for correction<input name="reason" required maxlength="240"></label>':""}
          <p>Only records what you checked. A source label does not attach or verify a file.</p><button class="ic-pill" type="submit">Save observation</button><p role="alert"></p>`;
        open.addEventListener("click",()=>{form.hidden=!form.hidden;open.setAttribute("aria-expanded",String(!form.hidden));if(!form.hidden)form.elements.outcome.focus();});
        open.setAttribute("aria-expanded","false");
        form.addEventListener("submit",async e=>{
          e.preventDefault();const submit=form.querySelector("button[type=submit]");submit.disabled=true;
          const v=k=>(form.elements.namedItem(k)?.value || "").trim();
          try{
            await api("scenario-runs/"+encodeURIComponent(run.id)+"/phone-observations",{
              receipt_id:receipt.receipt_id,role:check.role,device_id:check.device_id,epoch_id:check.epoch_id,
              subject_sha256:check.subject_sha256,previous_id:check.previous_id,outcome:v("outcome"),observer:v("observer"),
              observed_at:v("observed_at"),what:v("what"),reference:v("reference"),reason:v("reason")});
            playSound("ui", "note_logged");
            await refresh();
          }catch(err){form.querySelector("[role=alert]").textContent=err.message;submit.disabled=false;}
        });
        section.append(open,form);
      }
      card.append(section);
    }
    return card;
  }
  function runSnapshotFingerprint(run, selectedNodeId, viewLogs, historyLen, opts) {
    if (!run) return "none";
    const nodes = run.nodes || {};
    const nodeSummary = Object.keys(nodes).sort().map((id) => {
      const n = nodes[id] || {};
      const pr = n.review?.practitioner_review;
      const diag = n.diagnostic_summary || {};
      return [
        id, n.state, n.outcome, n.error, n.started_at, n.ended_at,
        n.timing?.duration_ms, n.timing?.screenshot_captured_at,
        n.review?.available, n.review?.independently_verified,
        pr?.verification_outcome, pr?.actor, pr?.observed_note, pr?.recorded_at,
        diag.headline, diag.execution_stage, diag.activity_started_text,
        Array.isArray(n.repetition_outcomes) ? n.repetition_outcomes.length : 0,
        Array.isArray(n.native_artifacts) ? n.native_artifacts.length : 0,
        n.recovery_label,
      ];
    });
    const receipts = Array.isArray(run.attempt_receipts)
      ? run.attempt_receipts.map((r) => [
          r?.receipt_id, r?.disposition, r?.outcome_unknown, r?.finished_at,
          (r?.handset_checks || []).map((c) => [c?.role, c?.outcome, c?.history?.length, c?.history_status]),
        ])
      : [];
    const logText = String(run.log_text || "");
    return JSON.stringify([
      run.id, run.state, run.summary, run.review_status, run.review_summary,
      run.review_counts, run.ended_at, run.scenario_revision, run.scenario_deleted,
      Boolean(run.interruption_review), run.interruption_review?.recovery_detected_at,
      state.scenario?.id, state.scenario?.revision, isScenarioDirty(),
      run.ordered_node_ids, nodeSummary, receipts,
      logText.length, logText.slice(-240),
      selectedNodeId || "", Boolean(viewLogs), historyLen, Boolean(opts?.fromRunsHistory),
    ]);
  }

  function openExecutionInspector(run, history = [], selectedNodeId = null, opts = {}) {
    const dlg = $("#aux-dialog");
    const body = $("#aux-dialog-body");
    const prevSameRun = body.dataset.runInspector === (run?.id || "");
    if (!prevSameRun) state.inspBatchChecked = new Set();
    body.dataset.runInspector = run?.id || "";
    body._runHistory = history;
    body._inspOpts = opts || {};
    $("#aux-dialog-title").textContent = run?.fitness?.rehearsal_fixture ? "Review rehearsal" : "Review run";
    dlg?.classList.remove("ic-dialog-wide-runs");
    dlg?.classList.add("ic-dialog-wide-exec");
    const status = {
      pending: "Planned", running: "In progress", passed: "Returned", completed: "Run finished",
      completed_with_review: "Finished · awaiting review", paused: "Paused", cancelling: "Stopping", aborted: "Stopped",
      failed: "Failed", inconclusive: "Awaiting review", skipped: "Skipped", cancelled: "Cancelled",
    };
    if (!run) {
      delete body.dataset.inspFingerprint;
      dlg?.classList.remove("ic-dialog-wide-exec");
      body.textContent = "No saved executions for this scenario.";
      if (!dlg.open) dlg.showModal();
      return;
    }

    const interrupted = Boolean(run.interruption_review);
    const nodes = run.nodes || {};
    const order = Array.from(new Set([...(run.ordered_node_ids || []), ...Object.keys(nodes)])).filter((id) => Boolean(nodes[id]));
    if (selectedNodeId && nodes[selectedNodeId]) {
      state.inspSelectedNodeId = selectedNodeId;
      state.inspViewLogs = false;
    } else if (!prevSameRun || (!state.inspSelectedNodeId && order.length) || (state.inspSelectedNodeId && !nodes[state.inspSelectedNodeId])) {
      state.inspSelectedNodeId = order[0] || "";
      state.inspViewLogs = false;
    }

    // Note 8: Skip redundant full DOM rebuilds when polling returns an unchanged snapshot.
    const nextFingerprint = runSnapshotFingerprint(run, state.inspSelectedNodeId, state.inspViewLogs, history.length, opts);
    if (prevSameRun && dlg?.open && body.dataset.inspFingerprint === nextFingerprint && body.querySelector(".ic-insp-shell")) {
      return;
    }
    const prevScroll = prevSameRun ? {
      body: body.scrollTop,
      detail: body.querySelector(".ic-insp-detail")?.scrollTop ?? 0,
      rail: body.querySelector(".ic-insp-rail-scroll")?.scrollTop ?? 0,
      log: body.querySelector("#run-log-pre")?.scrollTop ?? 0,
      repList: body.querySelector(".ic-insp-rep-list")?.scrollTop ?? 0,
    } : null;
    body.dataset.inspFingerprint = nextFingerprint;

    const shell = document.createElement("div");
    shell.className = "ic-insp-shell";

    // Top Header Bar
    const head = document.createElement("div");
    head.className = "ic-insp-head";
    const headLeft = document.createElement("div");
    headLeft.className = "ic-insp-head-left";

    const titleRow = document.createElement("div");
    titleRow.className = "ic-insp-head-title";
    const isRunning = !interrupted && ["running", "cancelling"].includes(run.state);
    const inspRejCnt = Number(run.review_counts?.contradicted || 0);
    let cInspVer = 0;
    let cInspConf = 0;
    let cInspRej = 0;
    for (const nid of order) {
      const bk = deriveExecNodeBadge(nodes[nid]).key;
      if (bk === "verified") cInspVer += 1;
      else if (bk === "confirmed") cInspConf += 1;
      else if (bk === "rejected") cInspRej += 1;
    }
    const inspHasRejected = !isRunning && (run.review_status === "contradicted" || inspRejCnt > 0 || cInspRej > 0);
    const inspAllVerified = run.execution_channel === "physical" && !isRunning && run.state === "completed" && !inspHasRejected && order.length > 0 && cInspVer === order.length;
    const inspAllConfirmed = run.execution_channel === "physical" && !isRunning && run.state === "completed" && !inspHasRejected && order.length > 0 && (cInspVer + cInspConf) === order.length;
    const dotCls = isRunning ? "ic-run-dot-running"
      : (run.state === "failed" || inspHasRejected) ? "ic-run-dot-failed"
      : run.state === "cancelled" ? "ic-run-dot-cancelled"
      : inspAllVerified ? "ic-run-dot-verified"
      : inspAllConfirmed ? "ic-run-dot-passed"
      : run.state === "completed" ? "ic-run-dot-returned"
      : "ic-run-dot-review";
    const dot = document.createElement("span");
    dot.className = `ic-run-dot ${dotCls}`;
    titleRow.append(dot);
    const mainTitle = document.createElement("span");
    const cRunnerReturned = order.filter((nid) => nodes[nid]?.state === "passed").length;
    mainTitle.textContent = interrupted ? "Interrupted · review required" : (inspHasRejected && run.state !== "failed")
      ? `${order.length} step(s) — runner returned cleanly (${cRunnerReturned}/${order.length}) · Review: ${run.review_summary || "Review rejected"}`
      : (run.summary || status[run.state] || "Run state not established");
    if (run.fitness?.rehearsal_fixture && !isRunning && !interrupted) {
      if (run.state === "failed") mainTitle.textContent = "Rehearsal failed";
      else if (run.state === "completed_with_review") mainTitle.textContent = "Rehearsal · awaiting review";
    }
    titleRow.append(mainTitle);
    if (run.execution_channel === "synthetic" || run.execution_channel === "unknown") {
      const simPill = document.createElement("span");
      simPill.className = "ic-sim-chip";
      simPill.textContent = run.execution_channel === "unknown" ? "Source not established" :
        run.fitness?.rehearsal_fixture ? "No phone used" : "Synthetic simulation";
      titleRow.append(simPill);
    }
    headLeft.append(titleRow);

    const elapsedTxt = computeRunElapsedText(run);
    const devTxt = runDeviceAliasesText(run);
    const subRow = document.createElement("div");
    subRow.className = "ic-insp-head-sub";
    const subParts = [
      run.scenario_name ? `Scenario: ${run.scenario_name} (r${run.scenario_revision ?? 1})` : "",
      elapsedTxt ? `Duration: ${elapsedTxt}` : "",
      devTxt ? `Devices: ${devTxt}` : "",
      interrupted ? "" : `${order.length} step${order.length === 1 ? "" : "s"}`,
    ].filter(Boolean);
    subRow.textContent = subParts.join(" · ");
    headLeft.append(subRow);
    const parallel = run.fitness?.parallel_timing;
    if (!isRunning && parallel && !run.interruption_review) {
      const panel = document.createElement("div");
      panel.className = "ic-insp-head-sub";
      const pair = Object.entries(parallel.intervals || {});
      const text = document.createElement("div");
      text.textContent = parallel.status === "overlap_recorded"
        ? `PUMA action calls overlapped on this PC (${(parallel.overlap_ns / 1e6).toFixed(1)} ms)`
        : parallel.status === "no_overlap_recorded"
          ? "Both PUMA action calls returned; their recorded intervals did not overlap."
          : "PUMA action overlap was not established.";
      panel.append(text);
      if (pair.length === 2 && pair.every(([, v]) => Number.isSafeInteger(v.started_ns)
          && Number.isSafeInteger(v.returned_ns) && v.returned_ns > v.started_ns)) {
        const zero = Math.min(...pair.map(([, v]) => v.started_ns));
        const span = Math.max(...pair.map(([, v]) => v.returned_ns)) - zero;
        const chart = document.createElement("div");
        chart.style.maxWidth = "min(400px, 100%)";
        for (const [nid, interval] of pair) {
          const label = nodes[nid]?.device_label_snapshot || nodes[nid]?.label || "Assigned phone";
          const track = document.createElement("div");
          track.className = "ic-insp-head-sub";
          const startMs = ((interval.started_ns - zero)/1e6).toFixed(1);
          const endMs = ((interval.returned_ns - zero)/1e6).toFixed(1);
          track.textContent = `${label}: ${startMs}–${endMs} ms`;
          const bar = document.createElement("div");
          bar.style.marginInlineStart = `${100 * (interval.started_ns - zero) / span}%`;
          bar.style.width = `${100 * (interval.returned_ns - interval.started_ns) / span}%`;
          bar.style.height = "3px";
          bar.style.background = "currentColor";
          bar.setAttribute("aria-hidden", "true");
          track.append(bar);
          chart.append(track);
        }
        panel.append(chart);
      }
      const limit = document.createElement("div");
      limit.textContent = "Host timing only. This does not prove what either phone did.";
      panel.append(limit);
      headLeft.append(panel);
    }

    head.append(headLeft);

    const headRight = document.createElement("div");
    headRight.className = "ic-insp-head-right";

    if (opts?.fromRunsHistory) {
      const backRunsBtn = document.createElement("button");
      backRunsBtn.type = "button";
      backRunsBtn.id = "exec-back-runs-btn";
      backRunsBtn.className = "ic-btn-xs";
      backRunsBtn.textContent = "← Runs";
      backRunsBtn.addEventListener("click", () => void openRunsHistoryModal());
      headRight.append(backRunsBtn);
    } else if (typeof openRunsHistoryModal === "function") {
      const openJournalBtn = document.createElement("button");
      openJournalBtn.type = "button";
      openJournalBtn.id = "exec-open-journal-btn";
      openJournalBtn.className = "ic-btn-xs";
      openJournalBtn.textContent = "Open in Journal";
      openJournalBtn.title = "Switch to PUMA Journal to review this run alongside all saved records";
      openJournalBtn.addEventListener("click", () => {
        dlg?.close();
        void openRunsHistoryModal();
      });
      headRight.append(openJournalBtn);
    }

    // Mutually exclusive summary counts
    let cVer = 0; let cConf = 0; let cRet = 0; let cRev = 0; let cRej = 0; let cFail = 0; let cSkip = 0;
    for (const nid of order) {
      const b = deriveExecNodeBadge(nodes[nid]);
      if (b.key === "verified") cVer += 1;
      else if (b.key === "confirmed") cConf += 1;
      else if (b.key === "returned" || b.key === "passed") cRet += 1;
      else if (b.key === "needs_review" || b.key === "inconclusive") cRev += 1;
      else if (b.key === "rejected") cRej += 1;
      else if (b.key === "failed") cFail += 1;
      else if (b.key === "skipped" || b.key === "cancelled") cSkip += 1;
    }
    const countsWrap = document.createElement("div");
    countsWrap.className = "ic-run-counts";
    if (cVer) countsWrap.innerHTML += `<span class="ic-run-cnt ic-run-cnt-verified">${cVer} verified</span> `;
    if (cConf) countsWrap.innerHTML += `<span class="ic-run-cnt ic-run-cnt-confirmed">${cConf} confirmed</span> `;
    if (cRet) countsWrap.innerHTML += `<span class="ic-run-cnt ic-run-cnt-returned">${cRet} returned</span> `;
    if (cRev) countsWrap.innerHTML += `<span class="ic-run-cnt ic-run-cnt-review">${cRev} review</span> `;
    if (cRej) countsWrap.innerHTML += `<span class="ic-run-cnt ic-run-cnt-rejected">${cRej} rejected</span> `;
    if (cFail) countsWrap.innerHTML += `<span class="ic-run-cnt ic-run-cnt-failed">${cFail} failed</span> `;
    if (cSkip) countsWrap.innerHTML += `<span class="ic-run-cnt ic-run-cnt-skipped">${cSkip} skipped</span>`;
    if (countsWrap.childNodes.length && !run.interruption_review) headRight.append(countsWrap);

    if (history.length > 1) {
      const picker = document.createElement("select");
      picker.className = "ic-insp-history-select";
      picker.setAttribute("aria-label", "Execution history");
      for (const entry of history) {
        const date = new Date(entry.started_at).toLocaleString();
        picker.add(new Option(`${date} · ${entry.recovery_state === "interrupted" ? "interrupted" : String(entry.state || "").replaceAll("_", " ")}`, entry.id));
      }
      picker.value = run.id;
      picker.addEventListener("change", async () => {
        try {
          openExecutionInspector(await api(`scenario-runs/${encodeURIComponent(picker.value)}`), history, null, body._inspOpts || opts || {});
        } catch (err) { toast(err.message, true); }
      });
      headRight.append(picker);
    }

    const dupScnBtn = document.createElement("button");
    dupScnBtn.type = "button";
    dupScnBtn.id = "exec-duplicate-scn-btn";
    dupScnBtn.className = "ic-btn-xs";
    dupScnBtn.textContent = "Duplicate scenario";
    dupScnBtn.title = "Create a new editable experiment from this execution's preserved scenario revision";
    if (run.scenario_revision_available === false) {
      dupScnBtn.disabled = true;
      dupScnBtn.title = "Historical scenario revision snapshot is unavailable";
    }
    dupScnBtn.addEventListener("click", () => duplicateRunScenario(run.id, () => openExecutionInspector(run, history, selectedNodeId, opts)));
    headRight.append(dupScnBtn);

    const exportBtn = document.createElement("button");
    exportBtn.type = "button";
    exportBtn.id = "exec-export-run-btn";
    exportBtn.className = "ic-btn-xs";
    exportBtn.textContent = "Export evidence";
    exportBtn.title = "Export CSV, Excel workbook, JSONL, execution manifest, or complete ZIP evidence package";
    exportBtn.addEventListener("click", () => {
      openRunExportModal(run);
    });
    headRight.append(exportBtn);
    if (isRunning) {
      const stopRunBtn = document.createElement("button");
      stopRunBtn.type = "button";
      stopRunBtn.id = "exec-stop-run-btn";
      stopRunBtn.className = "ic-pill ic-pill-danger";
      stopRunBtn.textContent = run.state === "cancelling" ? "Stopping…" : "Stop";
      stopRunBtn.disabled = run.state === "cancelling";
      stopRunBtn.addEventListener("click", () => {
        $("#cancel-btn")?.click();
      });
      headRight.append(stopRunBtn);
    }
    head.append(headRight);
    shell.append(head);

    const curDraftRev = state.scenario.revision ?? run.scenario_current_revision ?? run.scenario_revision;
    const differentScenario = Boolean(run.scenario_id && (!state.scenario.id || run.scenario_id !== state.scenario.id));
    if (run.scenario_deleted) {
      const revBanner = document.createElement("div");
      revBanner.className = "ic-exec-rev-banner ic-insp-rev-strip ic-insp-deleted-banner";
      revBanner.textContent = `Historical execution from a deleted scenario (revision r${run.scenario_revision ?? 1}) — read-only record.`;
      shell.append(revBanner);
    } else if (differentScenario) {
      const revBanner = document.createElement("div");
      revBanner.className = "ic-exec-rev-banner ic-insp-rev-strip";
      revBanner.textContent = `Historical execution from '${run.scenario_name || "saved scenario"}' (revision r${run.scenario_revision ?? 1}) — read-only record.`;
      shell.append(revBanner);
    } else if (isRunHistoricalAgainstCanvas(run)) {
      const revBanner = document.createElement("div");
      revBanner.className = "ic-exec-rev-banner ic-insp-rev-strip";
      revBanner.textContent = Number(curDraftRev) === 0
        ? `Previous run from saved revision r${run.scenario_revision ?? 1} (canvas currently holds an unsaved draft).`
        : `Previous run (revision r${run.scenario_revision ?? 1} vs current canvas ${isScenarioDirty() && Number(run.scenario_revision) === Number(curDraftRev) ? "edited draft" : `revision r${curDraftRev}`}) — reflects an earlier graph revision.`;
      shell.append(revBanner);
    }

    if (run.interruption_review) {
      const view = run.interruption_review;
      const panel = document.createElement("section");
      panel.className = "ic-recovery-lanes";
      panel.setAttribute("aria-label", "Interruption review by phone");
      const text = (tag, value, parent) => {
        const el = document.createElement(tag); el.textContent = value; parent.append(el); return el;
      };
      text("h3", "What happened before interruption?", panel);
      text("p", view.scope_note, panel);
      const counts = view.summary;
      if (counts?.planned_slots_without_receipt != null && counts.planned_slots_without_receipt > 0) {
        const count = counts.planned_slots_without_receipt;
        text("p", `${count} planned ${count === 1 ? "slot has" : "slots have"} no matching receipt. That does not show whether they ran.`, panel);
      }
      text("p", view.recovery_detected_at ? "Interruption detected: " + view.recovery_detected_at
        + ". The action finish time and overlap cannot be inferred from this." : "Detection time not established.", panel);
      if (view.plan_scope === "not_established") text("p", "Plan scope not established. The current draft was not substituted.", panel);
      else if (view.plan_scope === "frozen_step_plan") text("p", "From the saved step list. Dependency links are unavailable.", panel);
      for (const group of view.groups || []) {
        const title = [group.role_id, group.actor_device_id].filter(Boolean).join(" · ") || "Executing phone not established";
        text("h4", title, panel);
        const list = document.createElement("ul");
        panel.append(list);
        for (const r of group.entries) {
          const slot = `Cycle ${r.iteration} · repeat ${r.repetition}${r.last_repetition > r.repetition ? "–"+r.last_repetition : ""}`
            + (r.attempt ? ` · attempt ${r.attempt}` : "");
          const li = text("li", "", list);
          text("strong", `${r.label} · ${r.hold_label || r.status_label}`, li);
          const detail = [slot, r.recipient_device_id ? `Recipient: ${r.recipient_device_id} (not a separate run)` : "",
            r.reason, r.reported_at ? "Host report: " + r.reported_at : ""].filter(Boolean);
          text("span", detail.join(" · "), li);
        }
      }
      if (!view.groups?.length) text("p", "No identifiable attempt or planned slot was preserved.", panel);
      const recovery = run.continuation;
      if (recovery) {
        text("h4", "Prepare untouched work", panel);
        text("p", recovery.message, panel);
        if (recovery.status === "can_draft" && recovery.eligible?.length) {
          text("p", "New draft: " + recovery.eligible.map(x => x.label).join(", "), panel);
          text("p", "The current canvas and original record stay unchanged. The new plan is saved under Load.", panel);
          const btn = text("button", "Create new draft from untouched actions", panel);
          btn.type = "button";
          btn.className = "ic-btn-xs";
          const result = text("p", "", panel);
          result.setAttribute("role", "status");
          btn.addEventListener("click", async () => {
            btn.disabled = true;
            try {
              const draft = await api(`scenario-runs/${encodeURIComponent(run.id)}/untouched-draft`,
                {basis_sha256: recovery.basis_sha256});
              state.savedScenarios = [{id:draft.id, name:draft.name, revision:draft.revision, node_count:draft.nodes.length},
                ...state.savedScenarios.filter(x => x.id !== draft.id)];
              result.textContent = `Saved "${draft.name}". Use Load to open it and choose phones. Nothing has run.`;
              if (!panel.isConnected) toast(result.textContent);
            } catch (e) {
              result.textContent = e.message || "Could not create the new plan. Reopen this record before trying again.";
              if (!panel.isConnected) toast(result.textContent, true);
            }
          });
        }
      }
      shell.append(panel);
    }

    // Master-detail body
    const split = document.createElement("div");
    split.className = "ic-insp-split";

    const rail = document.createElement("aside");
    rail.className = "ic-insp-rail";
    rail.setAttribute("aria-label", "Execution steps");
    const railScroll = document.createElement("div");
    railScroll.className = "ic-insp-rail-scroll";

    const detail = document.createElement("section");
    detail.className = "ic-insp-detail";
    detail.setAttribute("aria-label", "Step details");

    const renderRightStep = (nodeId) => {
      const node = nodes[nodeId];
      if (!node) return;
      const meta = run.node_meta?.[nodeId] || {};
      const diag = node.diagnostic_summary || {};
      const legacyDiag = run.fitness?.node_diagnostics?.[node.node_id] || {};
      const badge = deriveExecNodeBadge(node);
      const toneCls = execToneClassForBadge(badge.key);
      const appId = diag.app_id || meta.app_id || "";
      const appName = state.apps[appId]?.name || diag.app_name || appId || "";
      const fixture = Boolean(run.fitness?.rehearsal_fixture);
      const headline = node.recovery_label ? node.recovery_label + ". See the individual interruption records above." : fixture ? (node.outcome || "No fixture response recorded.")
        : diag.headline || legacyDiag.reconciliation_reason || node.outcome ||
        (node.state === "failed" ? "The runner reported a failure." : "Waiting for the runner.");

      const details = document.createElement("details");
      details.className = "ic-execution-step ic-insp-step-pane";
      details.open = true;

      const summary = document.createElement("summary");
      summary.addEventListener("click", (ev) => ev.preventDefault());
      const paneHead = document.createElement("div");
      paneHead.className = "ic-insp-pane-head";

      const titleBox = document.createElement("div");
      titleBox.className = "ic-insp-pane-title";
      if (appId) {
        const logoSpan = document.createElement("span");
        logoSpan.innerHTML = appLogo(appId, 18);
        titleBox.append(logoSpan);
      }
      const h3 = document.createElement("h3");
      h3.textContent = humanNodeLabelFromRun(run, nodeId);
      titleBox.append(h3);
      if (appName) {
        const appTag = document.createElement("span");
        appTag.className = "ic-muted";
        appTag.style.fontSize = "12px";
        appTag.textContent = appName;
        titleBox.append(appTag);
      }
      const pillSpan = document.createElement("span");
      pillSpan.className = `ic-node-status ${badge.pillCls}`;
      pillSpan.style.marginTop = "0";
      pillSpan.textContent = badge.label + (badge.durationText ? ` · ${badge.durationText}` : "");
      titleBox.append(pillSpan);
      paneHead.append(titleBox);

      const metaBits = node.recovery_label ? [] : fixture ? ["Offline fixture", "No handset observation", "Not verified"] : [
        diag.activity_started_text,
        diag.execution_stage_label || diag.execution_stage ? `Stage: ${diag.execution_stage_label || diag.execution_stage}` : "",
        diag.version_drift ? `Version drift: installed ${diag.installed_version || "?"} (supported ${diag.supported_version || "?"})` : "",
      ].filter(Boolean);
      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "ic-btn-xs ic-copy-diag-btn";
      copyBtn.textContent = "Copy summary";
      copyBtn.title = "Copy concise diagnostic summary without raw traceback";
      const stepConciseText = buildConciseDiagnosticText({
        actionLabel: humanNodeLabelFromRun(run, nodeId),
        appName,
        statusLabel: badge.label,
        execStatusLabel: badge.label,
        reviewSummary: interrupted ? "Host receipts only. An open review doesn't authorise retrying." : derivePractitionerReviewSummary(node),
        durationText: badge.durationText,
        headline,
        activityStartedText: interrupted ? "" : diag.activity_started_text || "",
        metaBits,
        knownIssue: !interrupted && diag.known_compatibility_issue?.corroborated_by_hierarchy ? diag.known_compatibility_issue : null,
        guidance: interrupted ? null : diag.recovery_guidance,
        timing: interrupted ? null : node.timing,
        legacyDiag: interrupted ? {} : legacyDiag,
        errorSummary: interrupted ? "" : node.error || diag.technical?.appium_error || legacyDiag.appium_error || "",
        isSynthetic: Boolean(run?.is_synthetic_simulation || run?.execution_channel === "synthetic" || node?.is_synthetic_simulation),
        intendedActivity: node.intended_activity || null,
      });
      copyBtn.dataset.diagSummary = stepConciseText;
      copyBtn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        copyDiagnosticSummary(stepConciseText, copyBtn);
      });
      paneHead.append(copyBtn);
      summary.append(paneHead);
      details.append(summary);

      // 0. Intended activity card (above execution outcome and captured evidence)
      details.append(renderIntendedActivityCard(node, run));

      if (!state.config?.preview && TERMINAL_RUN.has(run.state) && !run.is_synthetic_simulation && !run.fitness?.rehearsal_fixture &&
          (run.execution_channel === "physical" || (run.execution_channel === "unknown" &&
           Array.isArray(run.attempt_receipts) && run.attempt_receipts.some(row => row?.execution_channel === "physical")))) {
        const cleanup = document.createElement("section");
        cleanup.className = "ic-insp-card";
        cleanup.setAttribute("aria-label", "Cleanup evidence");
        const info = document.createElement("p");
        const scope = recordedCleanupScope(run, nodeId);
        info.textContent = scope ? "Cleanup status unknown. Check the retained files for this exact attempt."
          : "Cleanup status unknown: this record doesn't identify one exact physical attempt for this step. If you're using a strict bench profile, compare the original before and after records for this run.";
        cleanup.append(info);
        if (scope) {
          const check = document.createElement("button");
          check.type = "button";
          check.id = "exec-check-cleanup-files";
          check.className = "ic-btn-xs";
          check.textContent = "Check cleanup files";
          check.onclick = () => openHistoricalCleanup(scope, () => {
            openExecutionInspector(run, history, nodeId, opts);
            $("#exec-check-cleanup-files")?.focus({preventScroll:true});
          });
          cleanup.append(check);
        }
        details.append(cleanup);
      }

      // 1. Outcome & diagnostics hero card
      const heroCard = document.createElement("div");
      heroCard.className = `ic-insp-card ic-insp-card-hero ${toneCls}`;
      const expP = document.createElement("p");
      expP.className = "ic-exec-headline";
      expP.innerHTML = `<strong>${esc(headline)}</strong>`;
      heroCard.append(expP);
      if (metaBits.length) {
        const metaRow = document.createElement("div");
        metaRow.className = "ic-exec-meta-pills";
        metaRow.style.marginTop = "7px";
        for (const txt of metaBits) {
          const tag = document.createElement("span");
          tag.className = "ic-exec-meta-tag";
          tag.textContent = txt;
          metaRow.append(tag);
        }
        heroCard.append(metaRow);
      }
      const knownIssue = !interrupted && diag.known_compatibility_issue?.corroborated_by_hierarchy
        ? diag.known_compatibility_issue : null;
      if (knownIssue) {
        const kiBox = document.createElement("div");
        kiBox.className = "ic-exec-known-issue";
        kiBox.style.marginTop = "8px";
        kiBox.innerHTML = `<strong>${esc(knownIssue.title || "Matches known compatibility issue")} (${esc(knownIssue.id)})</strong><div>${esc(knownIssue.summary)}</div><div class="ic-muted" style="margin-top:2px;color:var(--ic-warn-ink);">${esc(knownIssue.detail)}</div>`;
        heroCard.append(kiBox);
      }
      details.append(heroCard);

      // 2. Evidence card
      const evItems = collectNodeEvidence(node, diag, legacyDiag);
      const evCard = document.createElement("div");
      evCard.className = "ic-insp-card";
      const evLbl = document.createElement("div");
      evLbl.className = "ic-insp-section-lbl";
      evLbl.textContent = fixture ? "Rehearsal files" : "Captured evidence";
      evCard.append(evLbl);
      if (evItems.length) {
        const scopeId = `insp-${nodeId.replace(/[^a-zA-Z0-9_-]/g, "_")}`;
        const evWrap = document.createElement("div");
        evWrap.innerHTML = renderEvidenceBarHtml(evItems, scopeId);
        for (const btn of $$("[data-exec-preview]", evWrap)) {
          btn.addEventListener("click", () => {
            const ev = evItems[Number(btn.dataset.evIdx)];
            void showEvidencePreview($(`#exec-preview-${CSS.escape(scopeId)}`, evWrap), ev);
          });
        }
        evCard.append(evWrap);
      } else {
        const noEv = document.createElement("div");
        noEv.className = "ic-muted";
        noEv.style.fontSize = "12px";
        noEv.textContent = fixture ? "These files describe the simulation, not an action on a phone."
          : "No screenshot, UI hierarchy, or GTL artefact recorded for this step.";
        evCard.append(noEv);
      }
      if (Array.isArray(node.native_artifacts) && node.native_artifacts.length) {
        const dlList = document.createElement("div");
        dlList.className = "ic-insp-artefacts-list";
        for (const art of node.native_artifacts) {
          const dlHref = safeArtifactDownloadUrl(art?.download_url);
          if (!dlHref) continue;
          const link = document.createElement("a");
          link.className = "ic-insp-artefact-link";
          link.href = dlHref;
          link.setAttribute("download", art.name || "artefact");
          link.textContent = `Download ${art.name || art.kind || "artefact"}`;
          dlList.append(link);
        }
        if (dlList.childNodes.length) evCard.append(dlList);
      }
      details.append(evCard);

      const receipts = (run.attempt_receipts || []).filter(r=>r.node_id===nodeId);
      if (!interrupted && !fixture && run.execution_channel==="physical") {
        for(const receipt of receipts) details.append(renderPhoneChecks(run,receipt,async ()=>{
          const updated=await api("scenario-runs/"+encodeURIComponent(run.id));
          openExecutionInspector(updated,history,nodeId,opts);
        }));
      }
      // Historical records without an exact host receipt retain their legacy review lane.
      if (!interrupted && receipts.length && !fixture && node.review && (node.review.practitioner_review || node.review.independently_verified)) {
        // Existing result reviews did not identify which phone the person looked at.
        const legacy=document.createElement("div");legacy.className="ic-insp-card";
        const old=node.review.practitioner_review;
        legacy.textContent="Earlier result review · "+(old ? (old.actor || "Practitioner")+": "+old.verification_outcome+(old.observed_note?" · "+old.observed_note:"")+". " : "")+
          (node.review.independently_verified?"The separate file check matched. ":"")+
          "This record was not assigned to a phone observation.";
        details.append(legacy);
      }
      // 3. Practitioner confirmation card (when available)
      if (interrupted && node.review?.practitioner_review) {
        const note = node.review.practitioner_review;
        const card = document.createElement("div");
        card.className = "ic-insp-card";
        const title = document.createElement("strong");
        title.textContent = "Saved practitioner note · separate from the interruption result";
        const content = document.createElement("p");
        content.textContent = [note.recorded_at, note.actor, note.observed_note].filter(Boolean).join(" · ");
        card.append(title, content);
        details.append(card);
      } else if (!interrupted && node.review && !fixture && !receipts.length) {
        if (node.review.available) {
          const revWrap = document.createElement("div");
          revWrap.style.marginBottom = "11px";
          revWrap.innerHTML = `<div class="ic-insp-section-lbl">Practitioner observation &amp; verification</div>${renderStepReviewFormHtml(node.review, "exec-insp")}`;
          const inspForm = $("#exec-insp-review-form", revWrap);
          inspForm?.addEventListener("submit", async (e) => {
            e.preventDefault();
            await submitStepReview({
              rev: node.review,
              formEl: inspForm,
              radioName: "exec-insp-verdict",
              actorId: "exec-insp-actor",
              noteId: "exec-insp-note",
              saveBtnId: "exec-insp-save-btn",
              runId: run.id,
              selectedNodeId: nodeId,
            });
          });
          details.append(revWrap);
        } else {
          const revNote = document.createElement("div");
          revNote.className = "ic-insp-card";
          revNote.innerHTML = `<div class="ic-insp-section-lbl">Verification state</div><div class="ic-muted" style="font-size:12px;">${esc(`${node.review.execution_returned ? "Returned cleanly" : "Did not return cleanly"} · Practitioner review unavailable · ${node.review.independently_verified ? "Independently verified" : "Not independently verified"}`)}</div>`;
          details.append(revNote);
        }
      }

      // 4. 2-Column metadata grid (Timing + Configuration snapshot)
      const metaGrid = document.createElement("div");
      metaGrid.className = "ic-insp-meta-grid";
      const timingDiv = document.createElement("div");
      timingDiv.className = "ic-exec-timing-block";
      timingDiv.innerHTML = `<h4>Execution timing</h4>${renderTimingGridHtml(node.timing, legacyDiag, node)}<div class="ic-muted" style="font-size:10.5px;">Host start and runner return timestamps reflect the workstation clock and do not prove the exact moment an on-device activity occurred.</div>`;
      if (!interrupted) metaGrid.append(timingDiv);
      if (node.configuration_snapshot) {
        const snapWrap = document.createElement("div");
        snapWrap.innerHTML = renderConfigSnapshotHtml(node.configuration_snapshot);
        if (snapWrap.firstElementChild) metaGrid.append(snapWrap.firstElementChild);
      }
      if (metaGrid.childNodes.length) details.append(metaGrid);

      if (!interrupted && Array.isArray(node.repetition_outcomes) && node.repetition_outcomes.length > 1) {
        const repCard = document.createElement("div");
        repCard.className = "ic-insp-card";
        const repLbl = document.createElement("div");
        repLbl.className = "ic-insp-section-lbl";
        repLbl.textContent = `Repetition history (${node.repetition_outcomes.length})`;
        repCard.append(repLbl);
        const repList = document.createElement("div");
        repList.className = "ic-insp-rep-list";
        for (const rep of node.repetition_outcomes) {
          const item = document.createElement("div");
          const rst = String(rep.state || "");
          const rvo = rep.review?.practitioner_review?.verification_outcome || "";
          const itemCls = (rst === "failed" || rvo === "contradicted") ? " is-fail" : (rst === "inconclusive" || rvo === "inconclusive" ? " is-review" : "");
          item.className = `ic-insp-rep-item${itemCls}`;
          const left = document.createElement("span");
          const revTag = rvo ? ` · Review: ${rvo}` : "";
          const repTs = rep.started_at
            ? ` · ${formatPractitionerTimestamp(rep.started_at, "UTC")}${rep.ended_at ? ` -> ${formatPractitionerTimestamp(rep.ended_at, "UTC")}` : ""}`
            : " · Not recorded";
          const repShot = rep.timing?.screenshot_captured_at
            ? ` · Screenshot: ${formatPractitionerTimestamp(rep.timing.screenshot_captured_at, "UTC")}`
            : "";
          const repIntended = rep.intended_activity?.available && rep.intended_activity.compact
            ? ` · ${rep.intended_activity.compact}`
            : "";
          left.textContent = `Iter ${rep.iteration || 1} · Rep ${rep.action_iteration || 1}/${rep.action_iteration_total || 1} — ${rst || "unknown"}${repTs}${repShot}${revTag}${repIntended}`;
          const right = document.createElement("span");
          right.className = "ic-muted";
          right.textContent = rep.outcome || rep.error || "";
          item.append(left, right);
          repList.append(item);
        }
        repCard.append(repList);
        details.append(repCard);
      }

      // 5. Recovery guidance & technical details
      if (!interrupted && diag.recovery_guidance && (diag.recovery_guidance.summary || (diag.recovery_guidance.steps || []).length || diag.recovery_guidance.retry_allowed_safely === false)) {
        const gBox = document.createElement("div");
        gBox.className = "ic-exec-guidance";
        gBox.style.marginBottom = "11px";
        if (diag.recovery_guidance.summary) {
          const strong = document.createElement("strong");
          strong.textContent = "Recovery guidance: ";
          gBox.append(strong, document.createTextNode(diag.recovery_guidance.summary));
        }
        if (Array.isArray(diag.recovery_guidance.steps) && diag.recovery_guidance.steps.length) {
          const ul = document.createElement("ul");
          for (const stepText of diag.recovery_guidance.steps) {
            const li = document.createElement("li");
            li.textContent = stepText;
            ul.append(li);
          }
          gBox.append(ul);
        }
        if (diag.recovery_guidance.retry_allowed_safely === false) {
          const warn = document.createElement("div");
          warn.className = "ic-exec-guidance-blocked";
          warn.textContent = diag.activity_started === false
            ? "Automatic retry disabled: inspect captured screen and resolve navigation/interruption state first."
            : "Automatic retry blocked: re-running is unsafe because the activity may have occurred on device.";
          gBox.append(warn);
        }
        details.append(gBox);
      }

      const technical = document.createElement("details");
      technical.className = "ic-details ic-exec-tech";
      const techHeading = document.createElement("summary");
      techHeading.textContent = interrupted ? "Raw diagnostics (not an action timeline)" : "Technical details";
      const techObj = diag.technical || {};
      const rawTrace = String(techObj.traceback || legacyDiag.traceback || "").trim();
      const techLines = [
        (interrupted ? run.device_labels?.[node.device_id] : deviceById(node.device_id)?.alias) || node.device_id,
        node.started_at && "Started " + node.started_at,
        node.ended_at && "Ended " + node.ended_at,
        techObj.termination_reason === "host_timeout" || legacyDiag.termination_reason === "host_timeout" ? "Runner deadline reached" : "",
        techObj.termination_reason === "stop_requested" || legacyDiag.termination_reason === "stop_requested" ? "Operator stop requested" : "",
        techObj.foreground_package || legacyDiag.foreground_package,
        (techObj.observed_states || legacyDiag.observed_states)?.length && "Observed states " + (techObj.observed_states || legacyDiag.observed_states).join(", "),
        node.run_id && "Evidence run " + node.run_id,
        Object.keys(diag.parameters || legacyDiag.parameters || {}).length && JSON.stringify(diag.parameters || legacyDiag.parameters, null, 2),
        node.error, techObj.appium_error || legacyDiag.appium_error,
        ...(run.fitness?.attempt_history || []).filter((a) => a.node_id === node.node_id).map(
          (a) => "Iteration " + a.iteration + (Number(a.action_iteration || 1) > 1 || Number(a.action_iteration_total || 1) > 1 ? " · Repeat " + (a.action_iteration || 1) : "") +
            " · Attempt " + a.attempt + " · " + a.outcome_status +
            (a.evidence_persisted ? " · evidence stored" : "")
        ),
      ].filter(Boolean).join("\n");
      technical.append(techHeading);
      if (techLines) {
        const data = document.createElement("pre");
        data.className = "ic-log-pre";
        data.textContent = techLines;
        technical.append(data);
      }
      if (rawTrace) {
        const traceDet = document.createElement("details");
        traceDet.className = "ic-details ic-exec-traceback-details";
        const traceSum = document.createElement("summary");
        traceSum.textContent = "Raw technical traceback";
        const tracePre = document.createElement("pre");
        tracePre.className = "ic-log-pre";
        tracePre.textContent = rawTrace;
        traceDet.append(traceSum, tracePre);
        technical.append(traceDet);
      }
      details.append(technical);
      return details;
    };

    // Logs pane (always present in DOM for live runner polling)
    const logsCard = document.createElement("div");
    logsCard.id = "exec-insp-logs-pane";
    logsCard.className = "ic-insp-logs-card";
    logsCard.hidden = !state.inspViewLogs;
    const logsHead = document.createElement("div");
    logsHead.className = "ic-insp-pane-head";
    logsHead.innerHTML = `<h3 style="margin:0;font-size:15px;">Runner logs</h3><button type="button" id="exec-copy-logs-btn" class="ic-btn-xs">Copy logs</button>`;
    const log = document.createElement("pre");
    log.id = "run-log-pre";
    log.className = "ic-log-pre";
    log.textContent = run.log_text || "No logs available.";
    logsCard.append(logsHead, log);

    const stepPaneHost = document.createElement("div");
    stepPaneHost.id = "exec-insp-step-host";
    stepPaneHost.hidden = Boolean(state.inspViewLogs);

    const syncSelection = () => {
      for (const rowEl of $$(".ic-insp-step-row", railScroll)) {
        rowEl.classList.toggle("is-active", !state.inspViewLogs && rowEl.dataset.inspStepRow === state.inspSelectedNodeId);
      }
      $("#exec-insp-logs-btn", rail)?.classList.toggle("is-active", Boolean(state.inspViewLogs));
      logsCard.hidden = !state.inspViewLogs;
      stepPaneHost.hidden = Boolean(state.inspViewLogs);
      if (!state.inspViewLogs) {
        if (state.inspSelectedNodeId && nodes[state.inspSelectedNodeId]) {
          const rendered = renderRightStep(state.inspSelectedNodeId);
          stepPaneHost.replaceChildren(rendered);
        } else {
          stepPaneHost.innerHTML = `<div class="ic-insp-card ic-muted">No steps recorded for this execution yet.</div>`;
        }
      }
    };

    const hasAttemptReceipts = (nodeId) => (run.attempt_receipts || []).some((r) => r?.node_id === nodeId);

    for (const nodeId of order) {
      const node = nodes[nodeId];
      const meta = run.node_meta?.[nodeId] || {};
      const diag = node.diagnostic_summary || {};
      const badge = deriveExecNodeBadge(node);
      const toneCls = execToneClassForBadge(badge.key);
      const appId = diag.app_id || meta.app_id || "";
      const devLabel = interrupted ? run.device_labels?.[node.device_id] || node.device_id || ""
        : deviceById(node.device_id)?.alias || meta.device_alias || "";

      const row = document.createElement("div");
      row.className = "ic-insp-step-row";
      row.dataset.inspStepRow = nodeId;

      if (!interrupted && node.review?.available && !hasAttemptReceipts(nodeId)) {
        const cbWrap = document.createElement("label");
        cbWrap.className = "ic-insp-step-check";
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.className = "ic-exec-batch-cb";
        cb.dataset.batchReviewNode = nodeId;
        cb.checked = state.inspBatchChecked.has(nodeId);
        cb.setAttribute("aria-label", `Select ${humanNodeLabelFromRun(run, nodeId)} for batch confirmation`);
        cb.addEventListener("change", () => {
          if (cb.checked) state.inspBatchChecked.add(nodeId);
          else state.inspBatchChecked.delete(nodeId);
        });
        cbWrap.append(cb);
        row.append(cbWrap);
      }

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "ic-insp-step-btn";
      btn.dataset.inspPickNode = nodeId;
      const compactIntended = node.intended_activity?.available && node.intended_activity.compact
        ? node.intended_activity.compact
        : "";
      btn.innerHTML = `
        <span class="ic-insp-step-bar ${toneCls}" aria-hidden="true"></span>
        <span class="ic-insp-step-copy">
          <span class="ic-insp-step-top">
            <span class="ic-node-exec-glyph" aria-hidden="true">${execBadgeIconSvg(badge.key)}</span>
            ${appId ? appLogo(appId, 14) : ""}
            <span class="ic-insp-step-name">${esc(humanNodeLabelFromRun(run, nodeId))}</span>
          </span>
          ${compactIntended ? `<span class="ic-insp-step-intended" title="${esc(node.intended_activity.summary || compactIntended)}">${esc(compactIntended)}</span>` : ""}
          <span class="ic-insp-step-sub">
            <span>${esc(badge.label)}${devLabel ? ` · ${esc(devLabel)}` : ""}</span>
            <span>${esc(badge.durationText || "")}</span>
          </span>
        </span>
      `;
      btn.addEventListener("click", () => {
        state.inspSelectedNodeId = nodeId;
        state.inspViewLogs = false;
        syncSelection();
        detail.scrollTop = 0;
      });
      row.append(btn);
      railScroll.append(row);
    }

    const railFoot = document.createElement("div");
    railFoot.className = "ic-insp-rail-foot";
    const logsBtn = document.createElement("button");
    logsBtn.type = "button";
    logsBtn.id = "exec-insp-logs-btn";
    logsBtn.className = "ic-insp-logs-tab";
    logsBtn.innerHTML = `<span>Runner logs</span><span class="ic-muted" style="font-size:11px;color:inherit;opacity:0.8;">${run.log_text ? `${run.log_text.split(/\r?\n/).length} lines` : "Empty"}</span>`;
    logsBtn.addEventListener("click", () => {
      state.inspViewLogs = true;
      syncSelection();
      detail.scrollTop = 0;
    });
    railFoot.append(logsBtn);

    rail.append(railScroll, railFoot);
    detail.append(stepPaneHost, logsCard);
    syncSelection();

    split.append(rail, detail);
    shell.append(split);

    // Docked batch confirmation footer
    const reviewableIds = interrupted ? [] : order.filter((nid) => nodes[nid]?.review?.available && !hasAttemptReceipts(nid));
    if (reviewableIds.length > 0) {
      const batchBar = document.createElement("div");
      batchBar.className = "ic-exec-batch-bar ic-insp-footer-batch";
      batchBar.innerHTML = `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
          <strong style="font-size:12px;">Batch practitioner confirmation (${reviewableIds.length} reviewable)</strong>
          <button type="button" id="exec-batch-select-awaiting" class="ic-btn-xs">Select awaiting review</button>
        </div>
        <div class="ic-exec-batch-controls">
          <select id="exec-batch-verdict" aria-label="Batch practitioner verdict">
            <option value="">Choose observation</option>
            <option value="confirmed">I observed the intended activity</option>
            <option value="contradicted">The intended activity did not occur</option>
            <option value="inconclusive">Unable to confirm</option>
          </select>
          <input id="exec-batch-actor" type="text" maxlength="80" value="${esc(getStoredReviewer())}" placeholder="practitioner" aria-label="Reviewer">
          <input id="exec-batch-note" type="text" maxlength="400" placeholder="Optional observation note" aria-label="Optional observation note">
          <button type="button" id="exec-batch-submit-btn" class="ic-pill ic-pill-run">Record review</button>
        </div>
      `;
      shell.append(batchBar);
    }

    body.replaceChildren(shell);

    const applySavedScroll = () => {
      if (!prevScroll) return;
      body.scrollTop = prevScroll.body;
      const nextDetail = body.querySelector(".ic-insp-detail");
      if (nextDetail) nextDetail.scrollTop = prevScroll.detail;
      const nextRail = body.querySelector(".ic-insp-rail-scroll");
      if (nextRail) nextRail.scrollTop = prevScroll.rail;
      const nextLog = body.querySelector("#run-log-pre");
      if (nextLog) nextLog.scrollTop = prevScroll.log;
      const nextRep = body.querySelector(".ic-insp-rep-list");
      if (nextRep) nextRep.scrollTop = prevScroll.repList;
    };
    if (prevScroll) {
      applySavedScroll();
      requestAnimationFrame(() => {
        if (dlg?.open && body.dataset.inspFingerprint === nextFingerprint) applySavedScroll();
      });
    }

    $("#exec-copy-logs-btn", body)?.addEventListener("click", () => {
      navigator.clipboard?.writeText(log.textContent || "").then(() => toast("Runner logs copied.")).catch(() => {});
    });

    $("#exec-batch-select-awaiting", body)?.addEventListener("click", () => {
      for (const cb of $$(".ic-exec-batch-cb", body)) {
        const nid = cb.dataset.batchReviewNode;
        const rn = nodes[nid];
        const prOut = rn?.review?.practitioner_review?.verification_outcome || "";
        const rep = rn?.repetition_summary || {};
        const eligibleState = ["passed", "inconclusive"].includes(String(rn?.state || ""));
        const want = Boolean(
          eligibleState
          && rn?.review?.available
          && rn?.review?.subject_sha256
          && (!prOut || prOut === "inconclusive")
          && !rep.has_earlier_failure
          && !rep.has_earlier_rejection
        );
        cb.checked = want;
        if (want) state.inspBatchChecked.add(nid);
        else state.inspBatchChecked.delete(nid);
      }
    });
    $("#exec-batch-submit-btn", body)?.addEventListener("click", async () => {
      const selectedCbs = $$(".ic-exec-batch-cb:checked", body);
      if (!selectedCbs.length) {
        toast("Select at least one reviewable step first.", true);
        return;
      }
      const operator_verdict = $("#exec-batch-verdict", body)?.value;
      if (!operator_verdict) { toast("Choose an observation for the selected actions.", true); return; }
      if (operator_verdict === "confirmed") {
        const blocked = selectedCbs.filter((cb) => {
          const rn = nodes[cb.dataset.batchReviewNode];
          const prOut = rn?.review?.practitioner_review?.verification_outcome || "";
          const rep = rn?.repetition_summary || {};
          return rn?.state === "failed" || prOut === "contradicted" || rep.has_earlier_failure || rep.has_earlier_rejection;
        });
        if (blocked.length) {
          toast("Failed or previously rejected steps cannot be batch-confirmed. Review those steps individually.", true);
          return;
        }
      }
      const actor = ($("#exec-batch-actor", body)?.value || "").trim();
      if (!actor) { toast("Enter your reviewer name or ID.", true); return; }
      const observed_note = ($("#exec-batch-note", body)?.value || "").trim();
      const items = selectedCbs.map((cb) => {
        const nid = cb.dataset.batchReviewNode;
        if (hasAttemptReceipts(nid)) return null;
        const rev = nodes[nid]?.review;
        if (!rev?.available) return null;
        return {
          run_id: rev.run_id,
          step_id: rev.step_id,
          attempt_id: rev.attempt_id,
          subject_sha256: rev.subject_sha256,
          operator_verdict,
          actor,
          observed_note,
        };
      }).filter(Boolean);
      if (!items.length) return;
      const btn = $("#exec-batch-submit-btn", body);
      if (btn) btn.disabled = true;
      try {
        setStoredReviewer(actor);
        await api("runs/verify-steps-batch", { items });
        const refreshed = await api(`scenario-runs/${encodeURIComponent(run.id)}`);
        if (state.activeRun && state.activeRun.id === run.id) {
          state.activeRun = refreshed;
        }
        renderCanvas();
        openExecutionInspector(refreshed, history, null, body._inspOpts || {});
        void refreshRunsSummaryBadge();
        if (state.recording?.id) void refreshRecording();
        void validateCurrentScenario(true);
        playSound("interface", "save");
        toast(`Saved confirmation for ${items.length} step${items.length === 1 ? "" : "s"}.`);
      } catch (err) {
        toast(err.message, true);
      } finally {
        if (btn) btn.disabled = false;
      }
    });

    if (!dlg.open) dlg.showModal();
  }

  return openExecutionInspector;
}
