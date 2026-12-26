import { esc as escapeText, phoneDisplayName, renderAppVersionSection } from "/modules/text.js";

export function renderCleanAppVersionSection(val, phoneLabel, opts = {}) {
  const html = renderAppVersionSection(val, phoneLabel, opts);
  if (!html) return "";
  return html.replace(/<p class="ic-muted">[^<]*Canvas did not recheck app versions on the phone\.[^<]*<\/p>/, "");
}

export function renderBlueprintPlanReview(plan, val, selectedIds = null) {
  const scope = selectedIds === null ? null : new Set(selectedIds);
  const groups = (plan?.nodes || []).filter(node => node.kind === "blueprint").map(node => {
    const children = val.blueprint_step_states?.[node.id] || [];
    const full = !scope || scope.has(node.id);
    return { node, full, steps: children.filter(step => step.action_id &&
      (full || scope.has(step.expanded_node_id))) };
  }).filter(group => group.full || group.steps.length);
  if (!groups.length) return "";

  const count = (number, item) => `${number} ${item}${number === 1 ? "" : "s"}`;
  const rows = groups.flatMap(({ node, steps }) => steps.map(step => ({ node, step })));
  const displayRows = rows.slice(0, 32).map(({ node, step }) => {
    const params = node.blueprint?.pinned_snapshot?.exposed_params || [];
    const blockInputs = val.resolved_configs?.[node.id]?.inputs || {};
    const actionInputs = val.resolved_configs?.[step.expanded_node_id]?.inputs || {};
    const urls = params.filter(param => param.kind === "url").flatMap(param =>
      (param.bindings || []).filter(binding => binding.step_id === step.internal_step_id && binding.target === "inputs")
        .map(binding => {
          const raw = blockInputs[param.name];
          const effective = actionInputs[binding.field];
          const label = escapeText(param.label || param.name);
          // A cleared required blueprint value blocks the plan. Do not display
          // an app/schema fallback as though the operator selected that URL.
          if (param.required && typeof raw === "string" && !raw.trim()) return `<div>${label}: <strong>Missing required URL</strong></div>`;
          if (typeof effective !== "string" || !effective.trim()) return `<div>${label}: Not set</div>`;
          if (/\{\{[a-zA-Z0-9_.-]+\}\}/.test(effective)) return `<div>${label}: <code>${escapeText(effective)}</code> (resolved during the run)</div>`;
          return `<div>${label}: <code>${escapeText(effective)}</code></div>`;
        }));
    return `<li><strong>${escapeText(step.label)}</strong>${groups.length > 1 ? " · " + escapeText(node.label) : ""}${urls.join("")}</li>`;
  });
  return `<section class="ic-check-section ic-blueprint-run-review" aria-label="Planned blueprint actions">
    <h3>Planned blueprint actions</h3>
    <div>${count(groups.length, "blueprint")} · ${count(rows.length, "action")}</div>
    ${displayRows.length ? `<ol>${displayRows.join("")}</ol>` : "<p>No expanded blueprint actions are available in these checks.</p>"}
    ${rows.length > 32 ? "<p>Showing the first 32 planned blueprint actions.</p>" : ""}
  </section>`;
}

// Detailed stage information remains available without repeating each stage as a verdict
// or putting unrelated repair controls back in the guided review.
export function renderRunCheckDetails(val, phoneFor) {
  const {semantic, configuration, operational} = val.layers || {};
  const label = (flag, yes, no) => flag === true ? yes : flag === false ? no : "Not established";
  const stages = [
    ["Plan logic", label(semantic?.valid, "No errors reported", "Needs attention"), semantic],
    ["Required inputs", label(configuration?.valid, "No errors reported", "Needs attention"), configuration],
    ["Phone readiness", label(operational?.ready, "Checks passed", "Not established"), operational],
  ];
  const execution = {
    not_run:"Not started", running:"Running", completed:"Runner finished",
    completed_with_review:"Awaiting review", failed:"Run failed", stale:"From another plan revision"
  }[val.execution_status] || "Not established";
  const verification = {
    untested:"Not checked", needs_review:"Awaiting review", returned_unconfirmed:"Returned; not confirmed",
    verified_passed:"Independently checked", confirmed_passed:"Practitioner confirmed", stale_test:"From another plan revision"
  }[val.verification_status] || "Not established";
  const list = (items) => items.map(i => {
    const phone = i.device_id ? phoneFor(i) + " · " : "";
    return `<li>${escapeText(phone + (i.display_message || i.message || "Details not available."))}</li>`;
  }).join("");
  const versions = operational?.recorded_app_pins || val.normal_run_readiness?.versions || [];
  const pinList = versions.map(i => `<li>${escapeText(phoneFor(i) + " · " + i.app)}:
        recorded <strong>${escapeText(i.installed || "not recorded")}</strong>,
        PUMA pin <strong>${escapeText(i.required || "not recorded")}</strong>
        ${i.observed_at ? " · " + escapeText(i.observed_at) : ""}</li>`).join("");
  const hostStatus = {
    ready: "Appium listener reachable",
    responded_not_ready: "Appium listener responded but was not ready",
    not_reachable: "Appium listener did not respond",
  }[val.normal_run_readiness?.server_status] || "Appium listener status not checked";
  return `<details class="ic-run-check-details" id="review-technical">
    <summary id="review-technical-toggle">Check details</summary>
    <div class="ic-check-meta"><span>Last recorded execution: ${escapeText(execution)}</span><span>Verification: ${escapeText(verification)}</span></div>
    ${stages.map(([title, status, layer]) => {
      const rows = list([...(layer?.errors || []), ...(layer?.warnings || [])]);
      return `<section class="ic-check-section"><h3>${escapeText(title)}</h3><p>${escapeText(status)}</p>${rows ? `<ul>${rows}</ul>` : ""}</section>`;
    }).join("")}
    ${pinList ? `<section class="ic-check-section"><h3>Recorded app versions</h3><ul>${pinList}</ul></section>` : ""}
    <p class="ic-muted">${escapeText(hostStatus)}. This check did not open a phone session.</p>
  </details>`;
}
import { renderRunPlanReview } from "/modules/run-review.js";

// Read-only plans and deliberate local pledge edits; no connection or dispatch.
export function createReadinessPanel({ $, esc, state, api, validateCurrentScenario, reviewPlannedBindings }) {
  function showValidationDialog(val, context = {}) {
    const blueprintReview = renderBlueprintPlanReview(context.plan || state.scenario, val, context.mode === "selected" ? context.selectedIds : null);
    const {liveCheck = false, fullPlan = false} = context;
    const planReview = renderRunPlanReview(state, val, context);
    const mode = context.mode || (state.config?.rehearsal_available ? "complete" : state.runMode);
    const dlg = $("#aux-dialog");
    if (mode === "selected") {
      $("#aux-dialog-title").textContent = "Review selected actions";
      $("#aux-dialog-body").innerHTML = planReview +
        '<p>Check the complete plan separately for detailed device findings.</p>' +
        '<div class="ic-dialog-actions"><button type="button" id="return-selected-review" class="ic-pill">Return to plan</button></div>';
      $("#return-selected-review").onclick = () => dlg.close();
      if (!dlg.open) dlg.showModal();
      $("#return-selected-review").focus();
      return;
    }
    const inventoryButton = '<button type="button" id="preview-bindings-btn" class="ic-pill">Inspect saved assignments and app versions</button>';
    const bindInventoryButton = () => {
      const btn = $("#preview-bindings-btn");
      if (!btn) return;
      btn.onclick = () => void reviewPlannedBindings(() => {
        showValidationDialog(val, context);
        $("#preview-bindings-btn")?.focus();
      });
    };
    const l = val.layers || {};
    const sem = l.semantic || { valid: true, status: "valid", errors: [], warnings: [] };
    const cfg = l.configuration || { valid: true, status: "valid", errors: [], warnings: [] };
    const op = l.operational || { valid: false, ready: false, errors: [], warnings: [], devices: [] };
    const operationalReady = val.operational_ready === true && op.ready === true;
    state.activeFixList = [];

    const reviewedPhone = (id) => {
      const exact = (state.devices || []).find(device => id && device.id === id);
      return exact ? phoneDisplayName(exact, state.devices) : "Phone identity not established";
    };

    const renderRows = (items, kindLabel, tone) => {
      const grouped = new Map();
      for (const it of items) {
        const detail = it.code === "version_drift"
          ? "App version differs from pin. See app versions on file."
          : (it.display_message || it.message || "Details not available");
        const fixKey = it.fix ? `${it.fix.kind || ""}:${it.fix.node_id || ""}:${it.fix.field || ""}:${it.fix.role_id || ""}` : "";
        const key = `${it.device_id || ""}|${it.code === "version_drift" ? "version_drift" : (it.display_message || it.message || "Details not available")}|${fixKey}`;
        if (!grouped.has(key)) {
          grouped.set(key, { first: it, detail, count: 1, fix: it.fix || null });
        } else {
          const g = grouped.get(key);
          g.count += 1;
          if (!g.fix && it.fix) g.fix = it.fix;
        }
      }
      return Array.from(grouped.values()).map(({ first, detail, count, fix }) => {
        const fIdx = fix ? state.activeFixList.push(fix) - 1 : -1;
        const btn = fix ? `<button type="button" class="ic-btn-xs" data-fix-idx="${fIdx}">${esc(fix.label || "Resolve")}</button>` : "";
        const countPill = count > 1
          ? ` <span class="puma-pill is-neutral puma-readiness-count-pill">${count} steps</span>`
          : "";
        return `<div class="ic-check-row"><span class="ic-issue-mark ${tone === "warn" ? "ic-mark-warn" : "ic-mark-bad"}" aria-hidden="true"></span>` +
          `<span class="ic-check-copy"><strong>${esc((first.device_id ? reviewedPhone(first.device_id) + ": " : "") + detail)}</strong><span class="ic-muted">${esc(kindLabel)}</span>${countPill}</span>${btn}</div>`;
      }).join("");
    };

    const renderLayer = (title, layerObj, empty = "No issues found.") => {
      const errs = layerObj.errors || [];
      const warns = layerObj.warnings || [];
      return `<section class="ic-check-section">` +
        `<h3>${esc(title)}</h3>` +
        (errs.length || warns.length
          ? `${renderRows(errs, "Required")}${renderRows(warns, "Warning", "warn")}`
          : `<div class="ic-muted">${esc(empty)}</div>`) +
        `</section>`;
    };

    const cfgIssues = (cfg.errors || []).length;
    const opErrs = (op.errors || []).length;
    const opWarns = (op.warnings || []).length;
    const cfgLine = cfgIssues ? `${cfgIssues} issue${cfgIssues === 1 ? "" : "s"} to resolve` : "No issues";
    const devLine = opErrs
      ? `${opErrs} blocking${opWarns ? `, ${opWarns} warning${opWarns === 1 ? "" : "s"}` : ""}`
      : opWarns ? `${opWarns} warning${opWarns === 1 ? "" : "s"}`
        : operationalReady ? "Preflight checks clear" : "Phone readiness not established";
    const serverLabels = { ready:"Appium reports ready", not_ready:"Appium not ready",
      not_reachable:"Appium not reachable", not_checked:"Host status not checked", demo_no_driver:"Demo · no device driver" };
    const driverCards = (op.devices || []).map(d => `<li><strong>${esc(reviewedPhone(d.device_id))}</strong>
      ${d.receiving_only
        ? `<span class="puma-ep-badge" data-epistemic="not_attempted">Receiving phone · no steps run on this phone</span>`
        : (d.online
          ? `<span class="puma-ep-badge" data-epistemic="verified_observed">Phone has a connected record</span>`
          : `<span class="puma-ep-badge" data-epistemic="inconclusive">Phone not connected in the record</span>`)}
      <span class="puma-pill is-neutral">${esc(serverLabels[d.server_status] || "Host status not checked")}${d.server_version ? " · " + esc(d.server_version) : ""}</span>
      ${d.transport_qualification === "not_qualified" ? `<span class="puma-ep-badge" data-epistemic="failed">Driver session not qualified</span>` : ""}
      ${d.recorded_device_kind === "physical" ? (d.test_device_pledge === "recorded" ? `<span class="puma-ep-badge" data-epistemic="verified_observed">Test phone confirmed</span>` : `<button type="button" class="ic-btn-xs" data-pledge-phone="${esc(d.device_id)}">Confirm test phone</button>`) : ""}
      ${d.has_saved_test_device_pledge ? `<button type="button" class="ic-btn-xs" data-remove-pledge-phone="${esc(d.device_id)}">Remove confirmation</button>` : ""}</li>`).join("");

    const appPins = op.recorded_app_pins || [];
    const incompatible = appPins.some(item => ["version_mismatch", "outside_provider_scope"].includes(item.status));
    const unknownPin = appPins.some(item => item.status === "not_recorded");
    if (state.config?.rehearsal_available) {
      $("#aux-dialog-title").textContent = val.rehearsal?.supported ? "Ready to rehearse" :
        val.logical_valid ? "Plan only · not rehearsed" : "Check the plan";
      $("#aux-dialog-body").innerHTML =
        '<p id="demo-check-result">' + esc(val.rehearsal?.reason || "Resolve the following before rehearsal.") + '</p>' +
        (val.rehearsal?.supported === false ? '<p class="ic-muted">You can save and edit this plan. No attempt was made.</p>' : "") +
        planReview + blueprintReview + renderLayer("Plan checks", sem) + renderLayer("Settings", cfg) +
        '<div class="ic-dialog-actions">' + inventoryButton + '<button id="demo-check-close" class="ic-pill ic-pill-run">Back to plan</button></div>';
      $("#demo-check-close").onclick = () => dlg.close();
      bindInventoryButton();
      if (!dlg.open) dlg.showModal();
      return;
    }
    $("#aux-dialog-title").textContent = "Scenario checks";
    const transportUnqualified = (op.devices || []).some(phone => phone.transport_qualification === "not_qualified");
    const nextStep = cfgIssues ? "Fix the required plan settings below, then check the same revision again."
      : incompatible ? "Keep the saved plan. Select an already prepared test phone and app that match the listed provider; no phone run was started."
      : unknownPin ? "Review the recorded app version on the selected test phone. This check does not scan other phones."
      : transportUnqualified ? "This driver is not qualified for the selected phone. You can save the plan, but Canvas will not start a phone session."
      : !op.devices?.length ? "Assign a registered test phone to each action that needs one."
      : !operationalReady ? "Review the assigned phone and the readiness details below before running."
      : "Review the proposed action and named phones before you confirm a run.";
    const runLabel = {not_run:"Not started", running:"Running", completed:"Runner finished", completed_with_review:"Awaiting review", failed:"Run failed"};
    const outcomeLabel = {untested:"Not checked", needs_review:"Awaiting review", returned_unconfirmed:"Returned; not confirmed", verified_passed:"Independently checked", confirmed_passed:"Practitioner confirmed"};
    const teardownWarnings = Array.isArray(val.normal_run_readiness?.teardown_warnings) ? val.normal_run_readiness.teardown_warnings : [];
    const teardownHtml = teardownWarnings.length ? `<section class="puma-banner is-warn puma-readiness-teardown ic-quick-run-teardown-notice" role="status" aria-label="Previous session notice">
      ${teardownWarnings.map((item) => {
        if (item && typeof item === "object") {
          const phoneName = item.phone || item.alias || (item.device_id ? reviewedPhone(item.device_id) : "this phone");
          return `<div>Previous Appium session didn't close cleanly on ${esc(phoneName)} — check the screen is idle, then continue.</div>`;
        }
        return `<div>${esc(String(item || "Previous Appium session didn't close cleanly — check the screen is idle, then continue."))}</div>`;
      }).join("")}
      <div class="ic-muted">Normal runs never wipe or reset phones. Formal cleanup checks only block reuse when a strict bench profile is active.</div>
    </section>` : "";

    const execEpistemic = { not_run: "not_attempted", running: "running", completed: "succeeded", completed_with_review: "unreviewed", failed: "failed" }[val.execution_status] || "not_attempted";
    const verifyEpistemic = { untested: "not_attempted", needs_review: "unreviewed", returned_unconfirmed: "inconclusive", verified_passed: "verified_observed", confirmed_passed: "verified_observed" }[val.verification_status] || "not_attempted";

    $("#aux-dialog-body").innerHTML = `
      <p class="ic-check-next"><strong>Next:</strong> ${esc(nextStep)}</p>
      ${teardownHtml}
      ${planReview}
      <div class="ic-check-summary">
        <div><div class="ic-check-kicker">Configuration</div><div class="ic-check-count ${cfgIssues ? "ic-check-bad" : "ic-check-ok"}">${esc(cfgLine)}</div></div>
        <div><div class="ic-check-kicker">Device readiness</div><div class="ic-check-count ${opErrs || opWarns || !operationalReady ? "ic-check-warn" : "ic-check-ok"}">${esc(devLine)}</div></div>
      </div>
      <div class="puma-readiness-meta-strip">
        <span class="puma-ep-badge" data-epistemic="${val.logical_valid ? "succeeded" : "failed"}">Logical: ${val.logical_valid ? "Valid" : "Blocked"}</span>
        <span class="puma-ep-badge" data-epistemic="${operationalReady ? "verified_observed" : "inconclusive"}">Operational: ${operationalReady ? "Ready" : "Not established"}</span>
        <span class="puma-ep-badge" data-epistemic="${execEpistemic}">Execution: ${esc(runLabel[val.execution_status] || "Not started")}</span>
        <span class="puma-ep-badge" data-epistemic="${verifyEpistemic}">Verification: ${esc(outcomeLabel[val.verification_status] || "Not checked")}</span>
      </div>
      ${blueprintReview}
      ${renderLayer("Order of actions", sem)}
      ${renderLayer("Required configuration", cfg)}
      ${renderCleanAppVersionSection(val, item => reviewedPhone(item.device_id), {liveCheck, fullPlan})}
      ${driverCards ? `<section class="ic-check-section"><h3>Assigned phones</h3><ul class="ic-driver-checks">${driverCards}</ul>
        <p class="ic-muted">Read-only check; no phone session was opened. Normal runs never wipe or reset phones — formal cleanup checks only apply to strict bench profiles.</p></section>` : ""}
      ${renderLayer("Device readiness", op, operationalReady ? "No issues found." : "This plan has not been cleared to run on a phone.")}
      <div class="ic-dialog-actions">${inventoryButton}</div>
    `;
    for (const button of $("#aux-dialog-body").querySelectorAll("[data-pledge-phone]")) {
      button.onclick = () => openTestDevicePledge(button.dataset.pledgePhone);
    }
    for (const button of $("#aux-dialog-body").querySelectorAll("[data-remove-pledge-phone]")) {
      button.onclick = () => openRemovePledge(button.dataset.removePledgePhone);
    }
    bindInventoryButton();
    if (!dlg.open) dlg.showModal();
  }

  function openTestDevicePledge(deviceId, guided = null) {
    $("#aux-dialog-title").textContent = "Confirm test phone";
    $("#aux-dialog-body").innerHTML = `
      ${guided ? `<p><strong>${esc(guided.label)}</strong></p>` : ""}
      <p>Confirm this phone using the ADB serial number from your latest scan.</p>
      <div class="ic-field">
        <label for="test-pledge-id">ADB serial number</label>
        <input id="test-pledge-id" type="text" autocomplete="off" aria-describedby="test-pledge-id-error">
        <small id="test-pledge-id-error" class="ic-evidence-error" hidden></small>
      </div>
      <label class="ic-field-inline"><input id="test-pledge-consent" type="checkbox" aria-describedby="test-pledge-consent-error"><span>This is a dedicated test phone</span></label>
      <small id="test-pledge-consent-error" class="ic-evidence-error" hidden></small>
      <div class="ic-dialog-actions"><button type="button" class="ic-pill" id="test-pledge-cancel">${guided ? "Back to run review" : "Cancel"}</button>
      <button type="button" class="ic-pill ic-pill-run" id="test-pledge-save">Confirm test phone</button></div>
      <p id="test-pledge-result" class="puma-banner puma-status-banner" role="status"></p>`;
    $("#test-pledge-cancel").onclick = () => guided ? guided.recheck() : $("#aux-dialog").close();
    const identifier = $("#test-pledge-id"), consent = $("#test-pledge-consent");
    const setError = (input, message) => {
      if (message) input.setAttribute("aria-invalid", "true");
      else input.removeAttribute("aria-invalid");
      const hint = $("#" + input.id + "-error");
      hint.textContent = message;
      hint.hidden = !message;
    };
    for (const el of [identifier, consent]) el.addEventListener("input", () => setError(el, ""));
    identifier.focus();
    $("#test-pledge-save").onclick = async () => {
      const result = $("#test-pledge-result");
      const button = $("#test-pledge-save");
      if (guided && !guided.current()) { guided.recheck(); return; }
      const missingId = !identifier.value.trim(), missingConsent = !consent.checked;
      setError(identifier, missingId ? "Enter this phone’s ADB serial number from the latest scan." : "");
      setError(consent, missingConsent ? "Tick the box to confirm this is a dedicated test phone." : "");
      if (missingId || missingConsent) { (missingId ? identifier : consent).focus(); return; }
      button.disabled = true;
      try {
        await api(`devices/${encodeURIComponent(deviceId)}/test-device-pledge`, {
          confirmed_serial: identifier.value, pledge: "TEST DEVICE ONLY"
        });
        if (guided) {
          if (result.isConnected && $("#aux-dialog").open) await guided.recheck();
          return;
        }
        state.lastValidation = null;
        try { await validateCurrentScenario(true); } catch { /* the saved pledge is independent of this refresh */ }
        if (result.isConnected) {
          result.className = "puma-banner is-good puma-status-banner";
          result.textContent = "Test phone confirmed.";
        }
      } catch (error) {
        if (result.isConnected) {
          result.className = "puma-banner is-bad puma-status-banner";
          result.textContent = error.message;
          if (String(error.message).includes("exact phone identifier")) {
            setError(identifier, "Use the exact ADB serial number for this phone, not one from a different connection.");
            identifier.focus();
          }
        }
        if (button.isConnected) button.disabled = false;
      }
    };
  }

  function openRemovePledge(deviceId) {
    $("#aux-dialog-title").textContent = "Remove test phone confirmation";
    $("#aux-dialog-body").innerHTML = `
      <p>Remove the saved test-phone confirmation for this device?</p>
      <div class="ic-dialog-actions"><button type="button" id="pledge-remove-cancel" class="ic-pill">Cancel</button>
      <button type="button" id="pledge-remove-confirm" class="ic-pill ic-pill-danger">Remove confirmation</button></div>
      <p id="pledge-remove-result" class="puma-banner puma-status-banner" role="status"></p>`;
    $("#pledge-remove-cancel").onclick = () => $("#aux-dialog").close();
    $("#pledge-remove-cancel").focus();
    $("#pledge-remove-confirm").onclick = async () => {
      const result = $("#pledge-remove-result");
      const button = $("#pledge-remove-confirm");
      button.disabled = true;
      try {
        await api(`devices/${encodeURIComponent(deviceId)}/revoke-test-device-pledge`, {confirm:true});
        state.lastValidation = null;
        try { await validateCurrentScenario(true); } catch { /* the recorded action already succeeded */ }
        if (result.isConnected) {
          result.className = "puma-banner is-good puma-status-banner";
          result.textContent = "Test phone confirmation removed.";
        }
      } catch (error) {
        if (result.isConnected) {
          result.className = "puma-banner is-bad puma-status-banner";
          result.textContent = error.message;
        }
        if (button.isConnected) button.disabled = false;
      }
    };
  }
  return { showValidationDialog, openTestDevicePledge };
}
