// A manual card guides the practitioner. Recording never invokes a Run route.
import { phoneDisplayName } from "/modules/text.js";

export const MANUAL_ACTIVITY = "manual_checkpoint";
export const manualActivity = (node) => node?.action_id === MANUAL_ACTIVITY;

export function createManualActivity({ $, state, api, closePopovers, closeNodeCard, isScenarioDirty,
  guardMatchingRunOverlayEdit, snapshotHistory, renderCanvas, scheduleValidation, renderRecorderPanel }) {
  return function openManualActivity(node, { projectionLane } = {}) {
    closePopovers();
    closeNodeCard({ restoreFocus: false });
    const dlg = $("#aux-dialog"), body = $("#aux-dialog-body");
    const rev = state.scenario.revision;
    const scenarioId = state.scenario.id;
    const planName = state.scenario.name;
    const phoneId = node.device_id || "";
    const phone = state.devices.find((item) => item.id === phoneId);
    const label = phone ? phoneDisplayName(phone, state.devices) : "";
    const expected = node.assertions?.expected || "";
    const instruction = node.inputs?.instruction || "";
    const appName = node.inputs?.application || state.apps[node.app_id]?.name || node.app_id || "";
    $("#aux-dialog-title").textContent = "Manual activity";
    body.innerHTML = `<section data-manual-step>
      <p>Follow these instructions yourself. Showing this instruction does not prove the activity happened. Canvas won’t start the phone or continue the plan.</p>
      <form data-manual-edit>
        <label class="ic-field">Step title<input data-manual-title maxlength="90" required></label>
        <label class="ic-field">Application<input data-manual-app maxlength="160" required
          placeholder="For example, Instagram"></label>
        <label class="ic-field">What to do<textarea data-manual-instruction rows="3" maxlength="2000" required></textarea></label>
        <label class="ic-field">Expected outcome on phone (optional)<textarea data-manual-expected rows="2" maxlength="1000" placeholder="For example, Wi-Fi toggle shows Off or confirmation banner appears"></textarea></label>
        <p class="ic-muted" data-manual-phone></p>
        <div class="ic-dialog-actions">
          <button type="submit" class="ic-pill">Apply to plan</button>
          <button type="button" class="ic-pill ic-pill-run" data-manual-report>Record result</button>
        </div>
      </form>
      <p role="status" data-manual-status></p>
      <form data-manual-observation hidden>
        <p data-manual-session>Checking the recording…</p>
        <button type="button" class="ic-pill" data-manual-start hidden>Start recording for this plan</button>
        <fieldset class="ic-manual-claim" data-manual-claim hidden disabled>
          <legend>Practitioner report</legend>
          ${phoneId ? '' : '<label class="ic-field">Handset or device<input data-manual-device maxlength="160" required></label>'}
          <label class="ic-field">Recorded by (name or initials)<input data-manual-actor maxlength="80" required></label>
          <div class="ic-field"><label for="manual-result-choice">Result</label>
            <select id="manual-result-choice" data-manual-outcome required><option value="">Choose a result…</option>
            <option value="observed">Observed</option><option value="unresolved">Unresolved</option></select></div>
          <label class="ic-field">What did you see, or why is it unresolved?
            <textarea data-manual-note rows="3" maxlength="4000" required></textarea></label>
          <button type="submit" class="ic-pill ic-pill-run">Save result</button>
        </fieldset>
      </form></section>`;
    const section = $("[data-manual-step]", body);
    const q = (sel) => $(sel, section);
    const fields = [q("[data-manual-title]"), q("[data-manual-app]"),
      q("[data-manual-instruction]"), q("[data-manual-expected]")];
    const original = [node.label, appName, instruction, expected];
    fields.forEach((input, i) => { input.value = original[i]; });
    q("[data-manual-phone]").textContent = phoneId
      ? label ? `Intended phone: ${label}` : "The chosen phone is no longer registered. Change the phone in the plan."
      : "No phone assigned. You can identify the device when recording the result.";
    const status = q("[data-manual-status]");
    const report = q("[data-manual-report]"), edit = q("[data-manual-edit]");
    const form = q("[data-manual-observation]"), claim = q("[data-manual-claim]");
    const sessionLabel = q("[data-manual-session]"), start = q("[data-manual-start]");
    const stored = () => scenarioId && Number.isInteger(rev) && rev > 0 && !isScenarioDirty()
      && state.scenario.id === scenarioId && state.scenario.revision === rev
      && state.scenario.nodes.includes(node) && fields.every((input, i) => input.value === original[i]);
    const active = () => dlg.open && section.isConnected;
    const allowed = () => stored() && !state.config?.preview && !phone?.is_synthetic
      && Boolean(!phoneId || phone) && Boolean(appName.trim() && instruction.trim());
    const help = () => {
      if (state.config?.preview) return "Use Normal Canvas to record a real practitioner report.";
      if (!stored()) return "Apply any changes, save the plan, then reopen this card to record a result.";
      if (phoneId && (!phone || phone.is_synthetic)) return "Choose the actual test phone in the plan.";
      if (!appName.trim() || !instruction.trim()) return "Add the application and instruction, then save the plan.";
      return "";
    };
    let session = null, retry = null, resultSaved = false;
    const refresh = () => {
      status.textContent = help();
      if (!allowed()) {
        form.hidden = true;
        claim.disabled = true;
      }
      report.disabled = !allowed() || resultSaved || !form.hidden;
    };
    fields.forEach(input => input.addEventListener("input", refresh));
    edit.onsubmit = event => {
      event.preventDefault();
      if (!active() || guardMatchingRunOverlayEdit("edit a manual activity") ||
          !state.scenario.nodes.includes(node)) return;
      const next = fields.map(input => input.value.trim());
      if (next.slice(0, 3).some(text => !text)) {
        status.textContent = "Enter a title, application and instruction.";
        return;
      }
      if (!next.every((value, i) => value === original[i])) {
        snapshotHistory();
        node.label = next[0];
        node.inputs = { ...node.inputs, application: next[1], instruction: next[2] };
        node.assertions = { ...node.assertions, check: "manual", expected: next[3] };
        renderCanvas();
        scheduleValidation();
      }
      dlg.close();
    };
    const showSession = item => {
      session = item;
      const isReal = item && item.status === "recording" && !item.classification;
      start.hidden = Boolean(item);
      claim.hidden = !isReal;
      claim.disabled = !isReal;
      sessionLabel.textContent = isReal ? `Save to recording: ${item.name}`
        : item ? "The active recording is an example. Stop it and open a Normal recording."
          : "Save the practitioner report in an activity recording, not a run.";
      if (isReal) (q("[data-manual-device]") || q("[data-manual-actor]")).focus();
      else if (!item) start.focus();
    };
    report.onclick = async () => {
      if (!active() || !allowed()) return;
      form.hidden = false;
      report.disabled = true;
      claim.hidden = true;
      claim.disabled = true;
      start.hidden = true;
      try {
        const res = await api("recording-sessions/active");
        if (active() && allowed()) showSession(res.session);
      } catch (error) {
        if (active()) sessionLabel.textContent = error.message;
      } finally {
        if (active()) refresh();
      }
    };
    start.onclick = async () => {
      if (!active() || !allowed()) return;
      start.disabled = true;
      try {
        const res = await api("recording-sessions", { name: planName });
        state.recording = res;
        state.recActiveId = res.id;
        state.recFormOpen = false;
        state.recCorrectOf = "";
        renderRecorderPanel();
        if (active() && allowed()) showSession(res);
      } catch (error) {
        if (active()) status.textContent = error.message;
      } finally {
        if (active()) start.disabled = false;
      }
    };
    form.onsubmit = async (event) => {
      event.preventDefault();
      if (!active() || !allowed() || !session || session.classification || resultSaved) return;
      const data = { scenario_id: scenarioId, revision: rev, node_id: node.id,
        device: phoneId || q("[data-manual-device]").value.trim(),
        operator: q("[data-manual-actor]").value.trim(), outcome: q("[data-manual-outcome]").value,
        note: q("[data-manual-note]").value.trim() };
      if (!data.device || !data.operator || !data.outcome || !data.note) {
        status.textContent = "Identify the device, enter your name or initials, and record the result with a note.";
        return;
      }
      const recordingId = session.id;
      const key = JSON.stringify([recordingId, data]);
      if (retry?.key !== key) retry = {key, requestId: crypto.randomUUID().replaceAll("-", "")};
      claim.disabled = true;
      try {
        await api(`recording-sessions/${encodeURIComponent(recordingId)}/checkpoint`, { ...data, request_id: retry.requestId });
        resultSaved = true;
        if (active()) {
          status.textContent = "Practitioner report saved. Canvas has not run or independently checked the activity.";
          edit.hidden = form.hidden = true;
        }
        try {
          const current = await api(`recording-sessions/${encodeURIComponent(recordingId)}`);
          if ((!state.recActiveId || state.recActiveId === current.id) && current.status === "recording") {
            state.recording = current;
            state.recActiveId = current.id;
            state.recPanelOpen = true;
            state.recFormOpen = false;
            state.recCorrectOf = "";
            renderRecorderPanel();
          }
        } catch { /* report committed; refresh via Recorder */ }
      } catch (error) {
        if (active()) {
          status.textContent = error.message;
          claim.disabled = !allowed();
        }
      }
    };
    refresh();
    dlg.addEventListener("close", () => {
      if (!section.isConnected) return;
      const focus = projectionLane === undefined ? `[data-node-id="${CSS.escape(node.id)}"]`
        : `[data-projection-node="${CSS.escape(node.id)}"][data-projection-lane="${CSS.escape(projectionLane)}"]`;
      $(focus)?.focus({ preventScroll: true });
    }, {once:true});
    dlg.classList.remove("ic-dialog-wide-exec", "ic-dialog-wide-runs");
    if (!dlg.open) dlg.showModal();
    if (allowed()) report.focus(); else fields[0].focus();
  };
}

function formatInterventionElapsed(startedAt) {
  const startMs = Date.parse(String(startedAt || ""));
  if (!Number.isFinite(startMs)) return "0m 00s";
  const totalSec = Math.max(0, Math.floor((Date.now() - startMs) / 1000));
  const hrs = Math.floor(totalSec / 3600);
  const mins = Math.floor((totalSec % 3600) / 60);
  const secs = totalSec % 60;
  const pad = (n) => String(n).padStart(2, "0");
  return hrs > 0 ? `${hrs}h ${pad(mins)}m ${pad(secs)}s` : `${mins}m ${pad(secs)}s`;
}

export function renderManualBoundaryPanel(container, { scenarioRunId, boundary, api, onResumed, onSkip, onStop }) {
  if (!container || !boundary || !scenarioRunId) return;
  const isPaused = boundary.state === "paused_at_manual_boundary";
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const targetPhone = boundary.device_label || boundary.target_phone || boundary.device_id || "Assigned phone";
  const instruction = boundary.instruction || boundary.inputs?.instruction || boundary.expected || "Complete this human-assisted step on the target phone, then record what you observed.";
  const startedAt = boundary.started_at || boundary.paused_at || "";
  const initialEpoch = boundary.epoch_id || "";
  const initialElapsed = formatInterventionElapsed(startedAt);
  container.innerHTML = `<section data-manual-boundary-panel class="ic-card">
    <h3>Manual step: ${esc(boundary.node_id)}</h3>
    <p class="ic-muted">Showing this instruction does not prove the activity happened. Canvas will not auto-advance or replay completed upstream steps.</p>
    <div class="ic-dev-section-card" data-bv-summary>
      <p><strong>Target phone:</strong> <span data-bv-target-phone>${esc(targetPhone)}</span></p>
      <p><strong>Operator instruction:</strong> <span data-bv-instruction>${esc(instruction)}</span></p>
      <p><strong>State:</strong> <strong>${esc(boundary.state)}</strong>${startedAt ? ` · <strong>Elapsed:</strong> <span data-bv-elapsed data-started-at="${esc(startedAt)}">${esc(initialElapsed)}</span>` : ""}</p>
    </div>
    ${isPaused ? `<form data-boundary-verify-form>
      <label class="ic-field">Verified by (operator)<input data-bv-operator required maxlength="80"></label>
      <label class="ic-field">Outcome<select data-bv-outcome required>
        <option value="">Choose…</option>
        <option value="observed">Observed</option>
        <option value="unresolved">Unresolved</option>
      </select></label>
      <label class="ic-field">Fresh state check<input data-bv-check required maxlength="240"></label>
      <label class="ic-field">Fresh state SHA-256<input data-bv-sha required pattern="[0-9a-fA-F]{64}" maxlength="64"></label>
      <label class="ic-field">Active device epoch ID<input data-bv-epoch required maxlength="120" value="${esc(initialEpoch)}"></label>
      <label class="ic-field">Operator note<textarea data-bv-note rows="2" maxlength="2000" placeholder="Record what you saw on the phone screen"></textarea></label>
      <div class="ic-field">
        <label>Optional evidence attachment</label>
        <input type="file" data-bv-evidence-file aria-label="Optional evidence attachment">
        <input type="text" data-bv-evidence-path maxlength="240" placeholder="Optional evidence reference or file note">
        <small class="ic-muted" data-bv-evidence-status>Saved as reference metadata inside the checkpoint note.</small>
      </div>
      <div class="ic-dialog-actions" style="display:flex;gap:8px;flex-wrap:wrap;margin-top:8px;">
        <button type="submit" class="ic-pill ic-pill-run" data-bv-confirm-resume>Confirm completed &amp; resume</button>
        <button type="button" class="ic-pill" data-bv-skip>Skip step</button>
        <button type="button" class="ic-pill ic-pill-danger" data-bv-stop>Stop scenario</button>
      </div>
    </form>` : ""}
    <p role="status" data-bv-status></p>
    <button type="button" class="ic-pill ic-pill-run" data-bv-resume hidden>Resume remaining steps</button>
  </section>`;
  const status = container.querySelector("[data-bv-status]");
  const resumeBtn = container.querySelector("[data-bv-resume]");
  const form = container.querySelector("[data-boundary-verify-form]");
  const elapsedEl = container.querySelector("[data-bv-elapsed]");
  const evidenceFile = container.querySelector("[data-bv-evidence-file]");
  const evidencePath = container.querySelector("[data-bv-evidence-path]");
  const evidenceStatus = container.querySelector("[data-bv-evidence-status]");
  const skipBtn = container.querySelector("[data-bv-skip]");
  const stopBtn = container.querySelector("[data-bv-stop]");
  let timerId = null;
  const stopTimer = () => {
    if (timerId !== null) {
      clearInterval(timerId);
      timerId = null;
    }
  };
  if (typeof setInterval === "function" && elapsedEl && startedAt && container.isConnected) {
    timerId = setInterval(() => {
      if (!container.isConnected) {
        stopTimer();
        return;
      }
      elapsedEl.textContent = formatInterventionElapsed(startedAt);
    }, 1000);
  }
  let selectedEvidence = null;
  if (evidenceFile) {
    evidenceFile.onchange = () => {
      const f = evidenceFile.files?.[0] || null;
      if (f) {
        selectedEvidence = { name: f.name, size: Number(f.size) || 0, type: f.type || "application/octet-stream" };
        if (evidenceStatus) evidenceStatus.textContent = `Attached reference: ${f.name} (${selectedEvidence.size} bytes)`;
        if (evidencePath && !evidencePath.value.trim()) evidencePath.value = f.name;
      } else {
        selectedEvidence = null;
        if (evidenceStatus) evidenceStatus.textContent = "Saved as reference metadata inside the checkpoint note.";
      }
    };
  }
  let resumeToken = "";
  let verifiedFreshStateSha256 = String(boundary.verification?.fresh_state_sha256 || "").trim().toLowerCase();
  let verifiedDeviceEpochId = String(boundary.verification?.device_epoch_id || boundary.epoch_id || "").trim();
  if (form) {
    form.onsubmit = async (ev) => {
      ev.preventDefault();
      try {
        const baseNote = (form.querySelector("[data-bv-note]")?.value || "").trim();
        const refText = (evidencePath?.value || "").trim();
        const metaParts = [];
        if (selectedEvidence) {
          metaParts.push(`attachment=${selectedEvidence.name} (${selectedEvidence.size} bytes, ${selectedEvidence.type})`);
        } else if (refText) {
          metaParts.push(`ref=${refText}`);
        }
        const combinedNote = metaParts.length
          ? [baseNote, `[Evidence reference: ${metaParts.join("; ")}]`].filter(Boolean).join("\n")
          : baseNote;
        const payload = {
          node_id: boundary.node_id,
          operator: (form.querySelector("[data-bv-operator]")?.value || "").trim(),
          outcome: form.querySelector("[data-bv-outcome]")?.value || "",
          fresh_state_check: (form.querySelector("[data-bv-check]")?.value || "").trim(),
          fresh_state_sha256: (form.querySelector("[data-bv-sha]")?.value || "").trim().toLowerCase(),
          device_epoch_id: (form.querySelector("[data-bv-epoch]")?.value || "").trim(),
          note: combinedNote,
        };
        if (refText || selectedEvidence) {
          payload.evidence_ref = refText || selectedEvidence.name;
        }
        const res = await api(`scenario-runs/${encodeURIComponent(scenarioRunId)}/manual-boundary/verify`, payload);
        resumeToken = res.resume_token || "";
        verifiedFreshStateSha256 = String(res.fresh_state_sha256 || payload.fresh_state_sha256 || "").trim().toLowerCase();
        verifiedDeviceEpochId = String(res.device_epoch_id || res.epoch_id || payload.device_epoch_id || "").trim();
        status.textContent = "Boundary verified. Click Resume remaining steps to continue unentered steps only.";
        form.hidden = true;
        resumeBtn.hidden = !resumeToken;
      } catch (err) {
        status.textContent = err.message;
      }
    };
  }
  if (skipBtn) {
    skipBtn.onclick = async () => {
      if (typeof onSkip === "function") {
        stopTimer();
        try {
          await onSkip(boundary);
          status.textContent = "Step skip requested.";
        } catch (err) {
          status.textContent = err.message;
        }
        return;
      }
      status.textContent = "Skipping this boundary requires stopping or adjusting the plan; no automatic skip was sent.";
    };
  }
  if (stopBtn) {
    stopBtn.onclick = async () => {
      stopBtn.disabled = true;
      if (skipBtn) skipBtn.disabled = true;
      stopTimer();
      try {
        if (typeof onStop === "function") {
          await onStop(boundary);
        } else {
          await api(`scenario-runs/${encodeURIComponent(scenarioRunId)}/cancel`, {});
        }
        status.textContent = "Stop requested for this scenario run.";
        if (form) form.hidden = true;
        resumeBtn.hidden = true;
      } catch (err) {
        status.textContent = err.message;
        stopBtn.disabled = false;
        if (skipBtn) skipBtn.disabled = false;
      }
    };
  }
  resumeBtn.onclick = async () => {
    if (!resumeToken) return;
    resumeBtn.disabled = true;
    try {
      const resumePayload = {
        node_id: boundary.node_id,
        resume_token: resumeToken,
      };
      if (verifiedFreshStateSha256) resumePayload.fresh_state_sha256 = verifiedFreshStateSha256;
      if (verifiedDeviceEpochId) resumePayload.device_epoch_id = verifiedDeviceEpochId;
      const next = await api(`scenario-runs/${encodeURIComponent(scenarioRunId)}/resume`, resumePayload);
      resumeToken = "";
      stopTimer();
      status.textContent = "Resuming remaining steps without replaying completed upstream nodes.";
      if (typeof onResumed === "function") onResumed(next);
    } catch (err) {
      status.textContent = err.message;
      resumeBtn.disabled = false;
    }
  };
}
