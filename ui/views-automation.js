import {
  state, esc, safe, num, localTime, formatBytes,
  statusStamp, actionBtn, windowPanel, dataTable, dlGrid,
  openDialog, api,
} from "./components.js";

function builderDef() {
  return state.config?.action_apps?.[state.draft?.app_id];
}

function actionInput(field, index, value) {
  const attr = (index === "session"
    ? `data-session="${esc(field.name)}"`
    : `data-index="${index}" data-input="${esc(field.name)}"`) + (field.required ? " required" : "");
  const cur = esc(value);
  let control = "";
  if (field.kind === "boolean") {
    control = `<select ${attr}><option value="">Use default</option>` +
      ["true", "false"].map((v) => `<option value="${v}"${value === v ? " selected" : ""}>${v}</option>`).join("") +
      `</select>`;
  } else if (field.kind === "multiline" || field.kind === "json") {
    control = `<textarea rows="2" maxlength="6000" ${attr}>${cur}</textarea>`;
  } else {
    const mode = field.kind === "url" ? "url" : field.kind === "integer" ? "numeric" : field.kind === "number" ? "decimal" : "text";
    control = `<input type="text" inputmode="${mode}" ${attr} value="${cur}">`;
  }
  const help = field.kind === "json" ? "Enter JSON value." : field.default && !field.required ? `Default: ${field.default}` : "";
  const varHint = (index !== "session" && ["text", "multiline", "url"].includes(field.kind))
    ? `<div class="pf-actions"><small>Variables:</small>` +
      ["{{contact.display}}", "{{account.login}}", "{{fixture.path}}", "{{run.id}}"].map((v) =>
        `<button type="button" class="pf-btn pf-btn-sm" data-action="insert-var" data-value="${index}|${esc(field.name)}|${esc(v)}">${esc(v)}</button>`
      ).join("") + `</div>`
    : "";
  return `<div class="pf-field-wrap"><label class="pf-field"><span class="pf-field-label">${esc(field.label)}${field.required ? " *" : ""}</span>` +
    control + (help ? `<small>${esc(help)}</small>` : "") + `</label>${varHint}</div>`;
}

function stepControls(index, total, value) {
  return `<div class="pf-actions">` +
    `<span class="pf-drag-handle" draggable="true" title="Drag to reorder" aria-hidden="true">Drag</span>` +
    (index > 0 ? actionBtn("Up", "step-up", String(value), "pf-btn-sm") : "") +
    (index + 1 < total ? actionBtn("Down", "step-down", String(value), "pf-btn-sm") : "") +
    actionBtn("Duplicate", "step-dup", String(value), "pf-btn-sm") +
    actionBtn("Remove", "step-remove", String(value), "pf-btn-sm pf-btn-danger") +
    `</div>`;
}

export function templatesView() {
  const draft = state.draft;
  const appDef = builderDef();
  const checks = [
    ["manual", "Operator review"], ["true", "Returns true"], ["false", "Returns false"],
    ["contains", "Return contains text"], ["equals", "Return equals text"],
  ];

  let editorBody = "";
  if (draft.kind === "fixture") {
    const avail = (state.config?.cases || []).filter((c) => !draft.steps.includes(c.id));
    editorBody = `
      <div class="pf-note">Firefox fixture suite using verified local test scenarios.</div>
      <div class="pf-toolbar">
        <label class="pf-field"><span class="pf-field-label">Add fixture scenario</span>
          <select id="add-step"${avail.length ? "" : " disabled"}>
            <option value="">Choose a scenario…</option>
            ${avail.map((s) => `<option value="${esc(s.id)}">${esc(s.name)}</option>`).join("")}
          </select>
        </label>
        ${actionBtn("Use all 11 scenarios", "all-steps", "", "pf-btn-sm")}
        ${actionBtn("Clear", "clear-steps", "", "pf-btn-sm")}
      </div>
      ${draft.steps.map((id, idx) => {
        const found = (state.config?.cases || []).find((c) => c.id === id) || { name: id, expected: "" };
        return `<fieldset class="pf-step-card" data-drag-index="${idx}"><legend>${idx + 1}. ${esc(found.name)}</legend>` +
          `<div class="pf-context-top"><span>${esc(found.expected)}</span>${stepControls(idx, draft.steps.length, id)}</div></fieldset>`;
      }).join("")}
    `;
  } else {
    const appOpts = state.apps.map((a) =>
      `<option value="${esc(a.id)}"${a.id === draft.app_id ? " selected" : ""}>${esc(a.name)} (${esc(a.builder_version)})</option>`
    ).join("");
    const actOpts = appDef ? appDef.actions.map((a) =>
      `<option value="${esc(a.id)}">${esc(a.label)}${a.kind === "verification_predicate" ? " [check]" : ""}</option>`
    ).join("") : "";

    const sessionHtml = appDef?.session_fields?.length
      ? `<fieldset class="pf-step-card"><legend>Test account &amp; session parameters</legend><div class="pf-form-grid">` +
        appDef.session_fields.map((f) => actionInput(f, "session", draft.session_inputs?.[f.name] || "")).join("") +
        `</div></fieldset>`
      : "";

    const stepsHtml = draft.steps.map((item, idx) => {
      if (item.kind === "manual_checkpoint" || item.action === "manual_checkpoint") {
        return `<fieldset class="pf-step-card" data-drag-index="${idx}">` +
          `<legend>${idx + 1}. Manual Checkpoint</legend>` +
          `<div class="pf-context-top"><strong>Operator verification checkpoint</strong>${stepControls(idx, draft.steps.length, idx)}</div>` +
          `<div class="pf-form-grid">` +
          `<label class="pf-field"><span class="pf-field-label">Checkpoint title</span>` +
          `<input data-index="${idx}" data-step="label" maxlength="90" value="${esc(item.label || "Manual checkpoint")}"></label>` +
          `<label class="pf-field"><span class="pf-field-label">Instruction for practitioner *</span>` +
          `<input required data-index="${idx}" data-step="instruction" maxlength="2000" value="${esc(item.inputs?.instruction || "")}"></label>` +
          `<label class="pf-field"><span class="pf-field-label">Expected observation</span>` +
          `<input data-index="${idx}" data-step="expected" maxlength="600" value="${esc(item.expected || "")}"></label>` +
          `</div></fieldset>`;
      }
      const found = appDef?.actions.find((a) => a.id === item.action);
      if (!found) {
        return `<fieldset class="pf-step-card"><legend>${idx + 1}. Unavailable action (${esc(item.action)})</legend>` +
          stepControls(idx, draft.steps.length, idx) + `</fieldset>`;
      }
      const reqFields = found.fields.filter((f) => f.required);
      const optFields = found.fields.filter((f) => !f.required);
      return `<fieldset class="pf-step-card" data-drag-index="${idx}">` +
        `<legend>${idx + 1}. ${esc(found.label)}</legend>` +
        `<div class="pf-context-top"><span class="pf-muted">${esc(found.description)}</span>${stepControls(idx, draft.steps.length, idx)}</div>` +
        `<div class="pf-form-grid">` +
        reqFields.map((f) => actionInput(f, idx, item.inputs?.[f.name] || "")).join("") +
        `<label class="pf-field"><span class="pf-field-label">Expected result</span>` +
        `<input maxlength="600" data-index="${idx}" data-step="expected" value="${esc(item.expected || "")}" placeholder="What should be observed"></label>` +
        `</div>` +
        `<details><summary>Advanced options (optional parameters, return check, screenshot)</summary>` +
        `<div class="pf-form-grid">` +
        optFields.map((f) => actionInput(f, idx, item.inputs?.[f.name] || "")).join("") +
        `<label class="pf-field"><span class="pf-field-label">Return-value check</span>` +
        `<select data-index="${idx}" data-step="check">` +
        checks.map(([k, lbl]) => `<option value="${k}"${item.check === k ? " selected" : ""}>${esc(lbl)}</option>`).join("") +
        `</select></label>` +
        (["contains", "equals"].includes(item.check)
          ? `<label class="pf-field"><span class="pf-field-label">Expected return text *</span>` +
            `<input required maxlength="600" data-index="${idx}" data-step="target" value="${esc(item.target || "")}"></label>`
          : "") +
        `</div><label class="pf-check-row"><input type="checkbox" data-index="${idx}" data-step="screenshot"${item.screenshot ? " checked" : ""}> Capture screenshot after step</label>` +
        `</details></fieldset>`;
    }).join("");

    editorBody = `
      <div class="pf-form-grid">
        <label class="pf-field"><span class="pf-field-label">1. Application *</span>
          <select id="template-app"${draft.steps.length ? " disabled" : ""}>${appOpts}</select>
        </label>
        <label class="pf-field"><span class="pf-field-label">2. Add PUMA action or manual checkpoint</span>
          <select id="add-step"><option value="">Choose action…</option>${actOpts}</select>
        </label>
      </div>
      <div class="pf-actions">
        ${actionBtn("+ Add manual checkpoint step", "add-checkpoint", "", "pf-btn-sm")}
        ${actionBtn("Switch to Firefox fixture builder", "new-fixture-template", "", "pf-btn-sm")}
      </div>
      ${sessionHtml}
      ${stepsHtml || `<p class="pf-empty">Select an action above to assemble template steps.</p>`}
    `;
  }

  const previewSection = draft.id
    ? `<details class="pf-panel"><summary class="pf-panel-head">Preview resolved bindings &amp; generated Python</summary><div class="pf-content">` +
      `<div class="pf-toolbar"><label class="pf-field"><span class="pf-field-label">Target device for variable preview</span>` +
      `<select id="preview-device-select"><option value="">Choose device…</option>` +
      state.devices.map((d) => `<option value="${esc(d.id)}"${d.id === state.previewDeviceId ? " selected" : ""}>${esc(d.asset_tag || d.id.slice(0, 6))} — ${esc(d.alias)}</option>`).join("") +
      `</select></label>${actionBtn("Resolve preview", "resolve-preview", "", "pf-btn-sm")}` +
      `<a class="pf-btn pf-btn-sm" href="/api/script/${encodeURIComponent(draft.id)}/${num(draft.revision)}">Download Python (.py)</a></div>` +
      (state.previewBindings ? `<pre>${esc(JSON.stringify(state.previewBindings, null, 2))}</pre>` : "") +
      `</div></details>`
    : "";

  const savedRows = state.templates.map((t) => [
    `<strong>${esc(t.name)}</strong><div><small>${esc(t.runner?.name || "Firefox fixtures")} · r${num(t.revision)} · ${num(t.steps.length)} steps</small></div>`,
    localTime(t.saved),
    `<div class="pf-actions">` +
      actionBtn("Edit", "edit-template", t.id, "pf-btn-sm") +
      actionBtn("Clone", "clone-template", `${t.id}/${t.revision}`, "pf-btn-sm") +
      actionBtn("Revisions", "show-revisions", t.id, "pf-btn-sm") +
      `<a class="pf-btn pf-btn-sm" href="/api/script/${encodeURIComponent(t.id)}/${num(t.revision)}">Python</a>` +
      actionBtn("Assign", "launch-template", t.id, "pf-btn-sm pf-btn-primary") +
    `</div>`,
  ]);

  return `
    <div class="pf-page-head">
      <div>
        <h1>Templates</h1>
        <p>Assemble reproducible ground-truth instructions from verified PUMA actions, variables, and manual checkpoints.</p>
      </div>
      <div class="pf-actions">
        ${actionBtn("New action template", "new-template", "", "pf-btn-primary")}
        ${actionBtn("Go to Runs & Assignment", "go-runs", "")}
      </div>
    </div>
    <div class="pf-grid">
      <div>
        ${windowPanel(draft.id ? `Edit template (r${num(draft.revision)} -> next r${num(draft.revision + 1)})` : "New template",
          `<form id="template-form">` +
          `<label class="pf-field"><span class="pf-field-label">Template name *</span>` +
          `<input id="template-name" required maxlength="90" value="${esc(draft.name)}" placeholder="Firefox browser verification"></label>` +
          editorBody +
          `<div class="pf-actions">` +
          `<button type="submit" class="pf-btn pf-btn-primary"${draft.steps.length ? "" : " disabled"}>${draft.id ? "Save new revision" : "Save template"}</button>` +
          (draft.id || draft.steps.length ? actionBtn("Reset draft", "new-template", "") : "") +
          `</div></form>`,
          draft.kind === "fixture" ? statusStamp("matched", `Firefox ${state.config?.pin}`) : (appDef ? statusStamp("matched", `${appDef.name} ${appDef.version}`) : ""))}
        ${previewSection}
      </div>
      <div>
        ${windowPanel("Saved templates", dataTable(["Template", "Saved", "Actions"], savedRows, "No templates saved yet."))}
      </div>
    </div>
  `;
}

export function runsView() {
  const isPreview = Boolean(state.config?.preview);
  const setup = state.regression;
  const tplChoices = setup ? state.templates.filter((t) => t.app_id === setup.app_id) : state.templates;

  const assignRows = state.batch.map((row, idx) => {
    const devOpts = state.devices.map((d) =>
      `<option value="${esc(d.id)}"${d.id === row.device_id ? " selected" : ""}>${esc(d.asset_tag || d.id.slice(0, 6))} — ${esc(d.alias)} (${esc(d.state)})</option>`
    ).join("");
    const tplOpts = tplChoices.map((t) => {
      const key = `${t.id}/${t.revision}`;
      return `<option value="${esc(key)}"${key === row.key ? " selected" : ""}>${esc(t.name)} (r${num(t.revision)})</option>`;
    }).join("");
    const pfKey = `${row.device_id}|${row.key}`;
    const pf = state.batchPreflight[pfKey];
    const pfHtml = pf
      ? `<div class="pf-actions">${statusStamp(pf.overall)} <span>${pf.gates.filter((g) => g.status === "blocked").map((g) => esc(g.remedy)).join(" · ") || "All gates ready."}</span></div>` +
        pf.gates.filter((g) => g.action === "confirm_login" && g.account_id).map((g) =>
          actionBtn("Confirm login now", "confirm-login-preflight", `${g.account_id}|${row.device_id}|${row.key}`, "pf-btn-sm pf-btn-primary")
        ).join("")
      : `<span class="pf-muted">Select device &amp; template to run preflight check.</span>`;

    return `<fieldset class="pf-step-card"><legend>Assignment ${idx + 1}</legend>` +
      `<div class="pf-form-grid">` +
      `<label class="pf-field"><span class="pf-field-label">Template &amp; revision *</span>` +
      `<select required data-batch="key" data-row="${idx}"><option value="">Choose template…</option>${tplOpts}</select></label>` +
      `<label class="pf-field"><span class="pf-field-label">Target device *</span>` +
      `<select required data-batch="device_id" data-row="${idx}"><option value="">Choose device…</option>${devOpts}</select></label>` +
      `</div>` +
      `<div>${pfHtml}</div>` +
      (state.batch.length > 1 ? `<div class="pf-actions">${actionBtn("Remove row", "remove-assignment", String(idx), "pf-btn-sm pf-btn-danger")}</div>` : "") +
      `</fieldset>`;
  }).join("");

  const allReady = state.batch.length > 0 && state.batch.every((r) => {
    const pf = state.batchPreflight[`${r.device_id}|${r.key}`];
    return pf && pf.overall === "ready";
  });

  const jobRows = state.jobs.map((j) => {
    const hb = j.heartbeat ? `Step ${num(j.heartbeat.step_index)}/${num(j.heartbeat.step_count)}: ${esc(j.heartbeat.current_action)}` : "";
    return [
      `<strong>${esc(j.payload.name)}</strong><div><small>${esc(j.payload.device)} · r${num(j.payload.template_revision)} · Attempt #${num(j.attempt_number || 1)}</small></div>` +
        (hb ? `<div><small>${hb}</small></div>` : ""),
      statusStamp(j.state),
      `<div>${localTime(j.started || j.created)}</div>` + (j.detail ? `<div><small>${esc(j.detail)}</small></div>` : ""),
      `<div class="pf-actions">` +
        (["QUEUED", "RUNNING"].includes(j.state) ? actionBtn("Cancel", "cancel-job", j.id, "pf-btn-sm pf-btn-danger") : "") +
        (!["QUEUED", "CANCELLED"].includes(j.state) ? actionBtn("Console", "console", j.id, "pf-btn-sm") : "") +
        (j.run_id ? actionBtn("Review run", "open-run", j.run_id, "pf-btn-sm pf-btn-primary") : "") +
        (["FAILED", "CANCELLED", "INTERRUPTED", "BLOCKED"].includes(j.state) && !isPreview
          ? actionBtn("Retry", "retry-run", j.id, "pf-btn-sm")
          : "") +
      `</div>`,
    ];
  });

  const rf = state.runFilter;
  const appChoices = Array.from(new Map(state.runs.map((r) => [r.app_id, r.app_name])));
  const filteredRuns = state.runs.filter((r) => {
    if (rf.app && r.app_id !== rf.app) return false;
    if (rf.outcome === "FAIL" && !r.counts.FAIL) return false;
    if (rf.outcome === "PASS" && !r.counts.PASS) return false;
    if (rf.outcome === "REVIEW" && r.review_state === "reviewed") return false;
    return true;
  });

  const runRows = filteredRuns.map((r) => [
    `<input type="checkbox" data-run-select="${esc(r.id)}" aria-label="Select ${esc(r.run_label)}"${rf.selectedIds.has(r.id) ? " checked" : ""}>`,
    `<strong>${safe(r.app_name)}</strong><div><small>${safe(r.app_version, "Version unknown")} · ${safe(r.run_label)}</small></div>`,
    r.asset ? actionBtn(r.asset.label, "open-device", r.asset.id, "pf-btn-sm") : safe(r.device_label, "Unlinked"),
    localTime(r.started),
    statusStamp(r.execution_state || "completed"),
    statusStamp(r.observation_state || "not_checked"),
    `${num(r.counts.PASS)}P / ${num(r.counts.FAIL)}F / ${num(r.cases - r.counts.PASS - r.counts.FAIL)}O`,
    `<div class="pf-actions">${actionBtn("Inspect & verify", "open-run", r.id, "pf-btn-sm pf-btn-primary")}</div>`,
  ]);

  const regBanner = setup
    ? `<div class="pf-note">Regression workflow for <strong>${esc(setup.app)}</strong>. ${actionBtn("Show all templates", "clear-regression", "", "pf-btn-sm")}</div>`
    : "";

  return `
    <div class="pf-page-head">
      <div>
        <h1>Runs</h1>
        <p>Assign templates to devices, satisfy readiness gates, monitor sequential execution, and verify ground-truth evidence.</p>
      </div>
      <div class="pf-actions">
        ${actionBtn("Import results", "open-import", "")}
        ${actionBtn("Export selected", "export-selected-runs", "", "", rf.selectedIds.size ? "" : "disabled")}
      </div>
    </div>

    ${windowPanel("1–4. Assign template(s) & resolve preflight",
      `${regBanner}` +
      (isPreview ? `<div class="pf-note">Preview mode: preflight checks run safely, while live execution queueing is disabled server-side.</div>` : "") +
      `<form id="batch-form">${assignRows}` +
      `<div class="pf-actions">${actionBtn("+ Add assignment row", "add-assignment", "", "pf-btn-sm")}</div>` +
      `<label class="pf-check-row"><input type="checkbox" name="confirmed"${state.batchConfirmed ? " checked" : ""} required> ` +
      `I confirm these synthetic devices, app versions, accounts, and inputs are ready.</label>` +
      `<button type="submit" class="pf-btn pf-btn-primary"${!allReady || isPreview ? " disabled" : ""}>Queue ${num(state.batch.length)} sequential run(s)</button>` +
      `</form>`)}

    ${windowPanel("Execution queue & recent attempts", dataTable(["Run / Attempt", "Execution state", "Timing & detail", "Actions"], jobRows, "No jobs queued or executed yet."))}

    ${windowPanel("Recorded runs & ground-truth review",
      `<div class="pf-toolbar">` +
      `<label class="pf-field"><span class="pf-field-label">Application</span>` +
      `<select id="run-app-filter"><option value="">All apps</option>` +
      appChoices.map(([id, nm]) => `<option value="${esc(id)}"${rf.app === id ? " selected" : ""}>${esc(nm)}</option>`).join("") +
      `</select></label>` +
      `<label class="pf-field"><span class="pf-field-label">Outcome / review</span>` +
      `<select id="run-outcome-filter">` +
      [["", "All runs"], ["REVIEW", "Pending review"], ["FAIL", "Has failures"], ["PASS", "Has passes"]].map(([k, lbl]) =>
        `<option value="${k}"${rf.outcome === k ? " selected" : ""}>${esc(lbl)}</option>`
      ).join("") + `</select></label>` +
      `</div>` +
      dataTable(["Sel", "Application / Run", "Device asset", "Started", "Execution", "Observation", "Steps", "Actions"], runRows,
        "No runs recorded yet. Import existing results or execute a template."))}
  `;
}

export function catalogueView() {
  const cf = state.catalogueFilter;
  const q = cf.q.trim().toLowerCase();
  const rows = state.catalogue.filter((entry) => {
    if (cf.platform !== "all" && entry.platform !== cf.platform) return false;
    if (cf.category !== "all" && entry.verification_category !== cf.category) return false;
    if (!q) return true;
    return [entry.name, entry.package, entry.id, entry.branch].some((v) => String(v || "").toLowerCase().includes(q));
  });

  const tableRows = rows.map((app) => {
    const srcLabel = app.source_kind === "upstream" ? "Upstream" : app.source_kind === "local_extension" ? "Local extension" : app.source_kind === "local_only" ? "Local branch" : "Proposed";
    const catMap = {
      physically_verified_bounded: ["ready", "Physically verified (bounded)"],
      offline_or_implemented: ["pending", "Implemented / offline tested"],
      upstream_only: ["unknown", "Upstream iOS (macOS req.)"],
      not_implemented: ["unknown", "Not implemented"],
    };
    const [stKey, stLabel] = catMap[app.verification_category] || ["unknown", app.verification_category];
    return [
      `<strong>${esc(app.name)}</strong><div><small class="mono">${esc(app.package)}</small></div>`,
      esc(app.platform.toUpperCase()),
      esc(srcLabel) + (app.branch ? `<div><small>${esc(app.branch)}</small></div>` : ""),
      safe(app.builder_version || (app.pins || []).join(", "), "None"),
      statusStamp(stKey, stLabel),
      num(app.action_count),
      `<div class="pf-actions">` +
        actionBtn("Inspect", "open-catalogue-app", app.id, "pf-btn-sm") +
        (app.executable_on_host ? actionBtn("Build template", "build-app", app.id, "pf-btn-sm pf-btn-primary") : "") +
      `</div>`,
    ];
  });

  return `
    <div class="pf-page-head">
      <div>
        <h1>Catalogue</h1>
        <p>Verified capabilities discovered from local PUMA Git commits and register metadata (never hardcoded).</p>
      </div>
    </div>
    ${windowPanel("PUMA integrations & capability boundary",
      `<div class="pf-toolbar">` +
      `<label class="pf-field"><span class="pf-field-label">Search integrations</span>` +
      `<input id="cat-search" type="search" value="${esc(cf.q)}" placeholder="App name, package, branch"></label>` +
      `<label class="pf-field"><span class="pf-field-label">Platform</span>` +
      `<select id="cat-platform">` +
      `<option value="all"${cf.platform === "all" ? " selected" : ""}>All platforms (${num(state.catalogue.length)})</option>` +
      `<option value="android"${cf.platform === "android" ? " selected" : ""}>Android</option>` +
      `<option value="ios"${cf.platform === "ios" ? " selected" : ""}>iOS (Upstream — requires macOS)</option>` +
      `</select></label>` +
      `<label class="pf-field"><span class="pf-field-label">Capability status</span>` +
      `<select id="cat-category">` +
      `<option value="all"${cf.category === "all" ? " selected" : ""}>All categories</option>` +
      `<option value="physically_verified_bounded"${cf.category === "physically_verified_bounded" ? " selected" : ""}>Physically verified (bounded)</option>` +
      `<option value="offline_or_implemented"${cf.category === "offline_or_implemented" ? " selected" : ""}>Implemented / offline tested</option>` +
      `<option value="upstream_only"${cf.category === "upstream_only" ? " selected" : ""}>Upstream iOS</option>` +
      `<option value="not_implemented"${cf.category === "not_implemented" ? " selected" : ""}>Not implemented</option>` +
      `</select></label>` +
      `</div>` +
      dataTable(["Application / Identifier", "Platform", "Source", "Pinned version", "Verification category", "Actions", ""], tableRows,
        "No matching integrations in local registry."))}
  `;
}

// --- Automation & Inspection Modals ---

export async function showRunModal(runId) {
  state.activeRunId = runId;
  const run = await api("runs/" + runId);
  const originKnown = run.record_origin === "canvas_run";
  const outcomes = [
    ["confirmed", "Confirmed"], ["contradicted", "Rejected"], ["inconclusive", "Inconclusive"],
  ];

  const caseRows = (run.case_rows || []).map((row) => {
    const ver = row.operator_review || {};
    const curVer = ver.verification_outcome || "";
    const corroboration = row.independent_corroboration;
    const obsHtml = row.recorded_details
      ? Object.entries(row.recorded_details).map(([k, v]) => `<div><small><strong>${esc(k)}:</strong> ${esc(typeof v === "string" ? v : JSON.stringify(v))}</small></div>`).join("")
      : `<span class="pf-muted">${esc(row.observation || row.recorded_details_state || "No detailed observation")}</span>`;

    return [
      `<strong>${esc(row.action || row.id)}</strong>` +
        (row.expected ? `<div><small><strong>Expected:</strong> ${esc(row.expected)}</small></div>` : "") +
        (row.capture ? `<div><small>${esc(row.capture)}</small></div>` : ""),
      originKnown ? statusStamp(row.status) : `<span class="pf-muted">Reported: ${esc(row.raw_status || row.status || "Unknown")}</span>`,
      obsHtml,
      (curVer ? statusStamp(curVer, outcomes.find(([value]) => value === curVer)?.[1]) : "Awaiting review") +
        '<div><small>' + (corroboration?.corroborated ? "Independently corroborated" : "No independent corroboration") + '</small></div>' +
        (ver.observed_note ? `<div><small>${esc(ver.observed_note)}</small></div>` : ""),
      run.operator_review_available && row.verification_subject_sha256
        ? `<form class="verify-step-form" data-run="${esc(run.id)}" data-step="${esc(row.id)}" data-attempt="${esc(run.attempt_id)}" data-subject="${esc(row.verification_subject_sha256)}">` +
        `<select name="operator_verdict" required aria-label="Operator verdict for ${esc(row.id)}">` +
        '<option value="">Choose verdict</option>' +
        outcomes.map(([k, lbl]) => `<option value="${k}"${k === curVer ? " selected" : ""}>${esc(lbl)}</option>`).join("") +
        `</select>` +
        `<input name="actor" aria-label="Reviewer" required maxlength="80" value="${esc(ver.actor || "")}">` +
        `<input name="observed_note" placeholder="Review note" value="${esc(ver.observed_note || "")}" maxlength="400">` +
        `<button type="submit" class="pf-btn pf-btn-sm pf-btn-primary">Save</button>` +
      `</form>`
        : `<small>Result identity unavailable</small>`,
    ];
  });

  const evRows = (run.artifacts || []).map((art, idx) => [
    `<strong>${esc(art.name)}</strong><div><small class="mono">${esc(art.sha256)}</small></div>`,
    esc(art.kind),
    formatBytes(art.size),
    statusStamp(art.integrity_status || "unverified"),
    art.kind === "Screenshot" ? actionBtn("Preview", "preview-run-capture", `${run.id}/${idx}`, "pf-btn-sm") : "",
  ]);

  const timelineRows = (run.events || []).slice(0, 120).map((ev) => [
    localTime(ev.at), esc(ev.kind), `<code>${esc(ev.stage)}</code>`, statusStamp(ev.status), `${esc(ev.source)}:${num(ev.line)}`,
  ]);

  const assetSection = run.asset
    ? `<div class="pf-actions"><strong>Linked asset:</strong> ${actionBtn(run.asset.label, "open-device", run.asset.id, "pf-btn-sm")} <small>(${esc(run.asset.basis)})</small></div>`
    : (!run.device_id && state.devices.length
      ? `<form id="link-run-form" data-run="${esc(run.id)}" class="pf-toolbar">` +
        `<label class="pf-field"><span class="pf-field-label">Link historical run to device asset</span>` +
        `<select name="device_id" required><option value="">Choose device…</option>` +
        state.devices.map((d) => `<option value="${esc(d.id)}">${esc(d.asset_tag || d.id.slice(0, 6))} — ${esc(d.alias)}</option>`).join("") +
        `</select></label>` +
        `<label class="pf-field"><span class="pf-field-label">Link reason *</span>` +
        `<input name="reason" required value="Confirmed device from bench log" maxlength="200"></label>` +
        `<button type="submit" class="pf-btn pf-btn-sm pf-btn-primary">Link asset</button></form>`
      : `<p class="pf-muted">Unlinked historical run</p>`);

  const html = `
    ${originKnown ? "" : `<div class="pf-note">Execution source unconfirmed. Results below are reported in the file. Canvas did not establish the phone, outcome or delivery from this record.</div>`}
    ${dlGrid([
      ["Application", `${safe(run.app_name)} ${safe(run.app_version)}`],
      ["OS / Model", `Android ${safe(run.android)} · ${safe(run.model)}`],
      ["Execution state", statusStamp(run.execution_state || "completed")],
      ["Record source", originKnown ? "Recorded by Canvas" : run.record_origin === "external_import" ? "Imported file" : "Not established"],
      ["Observation state", statusStamp(run.observation_state || "not_checked")],
      ["Operator review", statusStamp(run.operator_review_state || "unavailable")],
      ["Template rev / Commit", `r${num(run.attempt?.template_revision || run.template_revision)} · <code>${safe(run.commit)}</code>`],
    ])}
    <div class="pf-actions">${assetSection}</div>
    <div class="pf-actions">
      <a class="pf-btn pf-btn-sm" href="/api/export.xlsx/${encodeURIComponent(run.id)}">Export Run Excel</a>
      <a class="pf-btn pf-btn-sm" href="/api/export/run/${encodeURIComponent(run.id)}.json">Export JSON Manifest</a>
      ${actionBtn("Verify file hashes", "verify-run-evidence", run.id, "pf-btn-sm")}
    </div>
    <div id="capture-preview" hidden class="pf-capture-preview" aria-live="polite"></div>
    <h3>Step review: Expected vs Observed vs Verification</h3>
    ${dataTable(["Action / Expected", "Execution", "Recorded observation", "Verification", "Record verification"], caseRows, "No step outcomes recorded.")}
    <details><summary>Evidence manifest (${num((run.artifacts || []).length)} files)</summary>
      ${dataTable(["File / SHA-256", "Type", "Size", "Integrity", ""], evRows, "No evidence artifacts indexed.")}
    </details>
    <details><summary>Normalized timeline (${num((run.events || []).length)} events, showing up to 120)</summary>
      ${dataTable(["Time", "Kind", "Stage", "Outcome", "Source"], timelineRows, "No timeline events.")}
    </details>
  `;
  openDialog(`Run Review — ${run.app_name} (${run.run_label || run.id.slice(0, 8)})`, html, { pushHistory: false });
}

export function showCatalogueAppModal(appId) {
  const app = state.catalogue.find((c) => c.id === appId);
  if (!app) return;
  const actRows = (app.actions || []).map((a) => [
    `<strong>${esc(a.id)}</strong><div><small>${esc(a.kind || "action")} · returns ${esc(a.return_type || "unknown")}</small></div>`,
    esc(a.description || "—"),
    (a.fields || []).map((f) => `${esc(f.name)} (${esc(f.kind)}${f.required ? ", req" : ""})`).join(", ") || "None",
  ]);
  openDialog(`Catalogue — ${app.name}`, `
    ${dlGrid([
      ["Package / Bundle ID", `<code>${esc(app.package)}</code>`],
      ["Platform", esc(app.platform.toUpperCase())],
      ["Source branch / ref", safe(app.branch || app.ref)],
      ["Git commit", `<code>${safe(app.commit ? app.commit.slice(0, 12) : "")}</code>`],
      ["Pinned version", safe(app.builder_version || app.pins?.join(", "))],
      ["Audited device version", safe(app.audited_version)],
      ["Historical physical test", safe(app.tested_version)],
      ["Class / Module", `<code>${safe(app.module)}.${safe(app.class_name)}</code>`],
    ])}
    <p class="pf-note">${safe(app.scope, "No physical verification scope recorded.")}</p>
    ${app.limits?.length ? `<ul>${app.limits.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>` : ""}
    ${app.executable_on_host ? `<div class="pf-actions">${actionBtn("Build template for " + app.name, "build-app", app.id, "pf-btn-primary")}</div>` : ""}
    <h3>Implemented actions (${num(actRows.length)})</h3>
    ${dataTable(["Action / Return", "Description", "Parameters"], actRows, "No implemented actions exposed.")}
  `);
}

export async function showRevisionsModal(templateId) {
  const revs = await api(`templates/${encodeURIComponent(templateId)}/revisions`);
  const rows = revs.map((r) => [
    `r${num(r.revision)}`,
    esc(r.name),
    localTime(r.saved),
    num(r.steps.length),
    `<div class="pf-actions">` +
      actionBtn("Clone to new", "clone-template", `${r.id}/${r.revision}`, "pf-btn-sm") +
      `<a class="pf-btn pf-btn-sm" href="/api/script/${encodeURIComponent(r.id)}/${num(r.revision)}">Python</a>` +
    `</div>`,
  ]);
  openDialog("Template revision history", `
    <p class="pf-note">Executed revisions remain immutable so historical runs always reflect the exact steps used.</p>
    ${dataTable(["Revision", "Name", "Saved", "Steps", "Actions"], rows, "No revisions found.")}
  `);
}
