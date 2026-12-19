import { esc, phoneDisplayName, recordedPhoneStatus } from "/modules/text.js";

const LIMIT = 24;
const MODE_LABEL = { complete: "Complete plan", step: "Step through", repeat: "Repeat the plan", selected: "Selected blocks" };
const EDGE_LABEL = { always: "After its result", on_success: "If it returns without error",
  on_failure: "If it fails", if_contains: "If its result contains the configured text", unknown: "Link condition not established" };

export function renderRunPlanReview(state, check, {
  plan = state.scenario, mode = state.config?.rehearsal_available ? "complete" : state.runMode || "complete",
  selectedIds = [...state.selectedNodes], iterations = state.repeatIterations, draft = !plan?.id,
} = {}) {
  const review = check?.run_review;
  const blocks = plan?.nodes || [];
  const selected = mode === "selected" ? new Set(selectedIds) : null;
  const scoped = blocks.filter(n => !selected || selected.has(n.id));
  const sources = new Map(scoped.map(n => [n.id, n]));
  const compiled = (review?.nodes || []).filter(n => sources.has(n.source_node_id));
  const mapped = new Set(compiled.map(n => n.source_node_id));
  // A failed or unavailable compilation can still show declared draft bindings,
  // but they do not establish a schedule or replace missing role resolution.
  const rows = compiled.concat(scoped.filter(n => !mapped.has(n.id)).map(n => ({ ...n, source_node_id: n.id, draftOnly: true })));
  const phones = new Map((state.devices || []).map(d => [d.id, d]));
  const targetRows = new Map();
  const checkedPhones = new Map((selected ? [] : check?.layers?.operational?.devices || []).map(d => [d.device_id, d]));
  const found = (id) => id ? (phones.has(id) ? phoneDisplayName(phones.get(id), state.devices) :
    "Unregistered phone · ID " + String(id).slice(-12)) : "No phone assigned";
  const add = (id, usage) => {
    if (!id) return;
    if (!targetRows.has(id)) targetRows.set(id, new Set());
    targetRows.get(id).add(usage);
  };
  const roles = (row) => sources.get(row.source_node_id)?.blueprint?.pinned_snapshot?.roles || [];
  const role = (row, id) => {
    const entry = roles(row).find(item => item.id === id);
    return entry?.label || entry?.name || id || "";
  };
  const planRoles = new Map((plan?.phone_roles || []).map(item => [item.role_id, item]));
  const exactPlanRole = (id, phoneId) => {
    const entry = id && planRoles.get(id);
    return entry && (entry.device_id || "") === (phoneId || "") ? entry.label || "" : "";
  };
  const executionRole = (row) => {
    const original = sources.get(row.source_node_id);
    return role(row, row.role_id) || exactPlanRole(row.device_role_id || original?.device_role_id, row.device_id);
  };
  const receivingRole = (row) => exactPlanRole(row.target_device_role_id ||
    sources.get(row.source_node_id)?.target_device_role_id, row.target_device_id);
  for (const row of rows) {
    if (row.kind === "blueprint" && row.draftOnly) {
      for (const [roleId, id] of Object.entries(row.blueprint?.role_bindings || {})) {
        add(id, role(row, roleId) || "Draft role");
      }
    } else if (row.kind === "action") {
      add(row.device_id, executionRole(row) || "Runs actions");
      add(row.target_device_id, receivingRole(row) || "Receiving phone");
    }
  }
  const findings = (id) => {
    if (selected) return "Readiness not checked for this selection.";
    const checked = checkedPhones.get(id);
    if (!checked) return "No device check for this assignment.";
    let transport = "Driver session not established.";
    if (checked.transport_qualification === "not_qualified") transport = "Driver session not qualified.";
    if (checked.transport_qualification === "supervised_bench") transport = "Transport matched the reviewed setup in this check.";
    if (checked.transport_qualification === "not_applicable" && checked.origin === "synthetic") transport = "No phone driver used.";
    const note = [transport];
    if (checked.test_device_pledge === "not_current") note.push("Test phone pledge needs review.");
    if (checked.cleanup_review?.quarantine_pending) note.push("Cleanup review required before reuse.");
    return note.join(" ");
  };
  const targets = [...targetRows.entries()].map(([id, usage]) =>
    '<li><strong>' + esc(found(id)) + '</strong><span>' + esc([...usage].join(" · ")) +
    '</span><span>' + esc(recordedPhoneStatus(phones.get(id))) + '</span><span>' + esc(findings(id)) + '</span></li>').join("");
  const omitted = blocks.length - scoped.length;
  const passes = Number(iterations);
  const countLabel = Number.isInteger(passes) && passes >= 2 && passes <= 50
    ? "Up to " + passes + " passes of the full plan" : "Choose a whole number of passes from 2 to 50";
  const counts = selected
    ? scoped.length + " selected · " + omitted + (omitted === 1 ? " other block omitted" : " other blocks omitted")
    : mode === "repeat" ? countLabel : "";
  const title = MODE_LABEL[mode] || "Complete plan";
  const waves = Array.isArray(check?.execution_plan) ? check.execution_plan : [];
  const nodeMap = new Map(compiled.map(n => [n.id, n]));
  const ordered = waves.flat();
  const canOrder = !selected && check?.logical_valid === true && review?.complete === true &&
    ordered.length > 0 && ordered.length === compiled.length && new Set(ordered).size === ordered.length &&
    ordered.every(id => nodeMap.has(id)) && scoped.every(n => mapped.has(n.id));
  const edgesTo = new Map();
  for (const edge of review?.links || []) {
    if (!edgesTo.has(edge.to)) edgesTo.set(edge.to, []);
    edgesTo.get(edge.to).push(edge);
  }
  const details = (row) => {
    const original = sources.get(row.source_node_id);
    const receiverRoleId = row.kind === "action" && original?.blueprint?.pinned_snapshot?.steps?.find(
      step => step.id === row.internal_step_id)?.target_role_id;
    const receiver = (row.target_device_id || receiverRoleId)
      ? " · " + (receivingRole(row) || "Receiver") + ": " + found(row.target_device_id) : "";
    const phone = row.kind === "blueprint" && row.draftOnly
      ? (Object.entries(row.blueprint?.role_bindings || {}).map(([r, id]) => role(row, r) + ": " + found(id)).join(" · ") ||
          "Blueprint roles not resolved")
      : row.kind === "action" ? [executionRole(row), found(row.device_id)].filter(Boolean).join(": ") + receiver : "Control block";
    const reps = row.blueprint_pass > 1 ? " · Blueprint pass " + row.blueprint_pass : "";
    // The step-through engine dispatches the expanded action once per operator step;
    // node repeat counts apply to the grouped scenario runner, not the stepper.
    const actionRepeat = (mode !== "step" && row.repeat > 1) ? " · Action repeats ×" + row.repeat : "";
    const incoming = canOrder ? edgesTo.get(row.id) || [] : [];
    return '<li><strong>' + esc(row.label) + '</strong><small>' + esc(phone + reps + actionRepeat) + '</small>' +
      incoming.map(edge => '<small>' + esc((EDGE_LABEL[edge.rule] || EDGE_LABEL.unknown) + ": " +
        (nodeMap.get(edge.from)?.label || "Dependency not established")) + '</small>').join("") +
      (incoming.length > 1 ? '<small>Any one of these links can allow this action.</small>' : '') + '</li>';
  };
  let rule;
  let schedule;
  let remaining = LIMIT;
  if (canOrder) {
    const simulated = state.config?.rehearsal_available === true;
    rule = mode === "step" ? "The stepper offers one action at a time in this order. A link may skip an action."
      : (mode === "repeat" ? "Each pass finishes before the next begins. " : "") +
        "Each group finishes before the next starts. Independent actions on different phones may overlap; actions on one phone run one at a time. No start order is promised within a group." +
        (simulated ? " This is an offline rehearsal plan, not physical timing." : "");
    const show = (list) => {
      const visible = list.slice(0, Math.max(0, remaining));
      remaining -= visible.length;
      return visible.map(details).join("");
    };
    schedule = mode === "step" ? '<ol class="ic-run-review-list">' + show(ordered.map(id => nodeMap.get(id)).filter(n => n.kind === "action")) + '</ol>'
      : '<ol class="ic-run-review-stages">' + waves.map((wave, i) => {
        if (remaining <= 0) return "";
        return '<li><strong>Group ' + (i + 1) + '</strong><ul class="ic-run-review-list">' +
          show(wave.map(id => nodeMap.get(id))) + '</ul></li>';
      }).join("") + '</ol>';
    if (review.links?.some(edge => edge.rule !== "always")) {
      rule += " Link conditions can skip actions.";
    }
  } else {
    rule = selected ? "Selected execution order was not checked. Whole-plan order and readiness do not apply to this selection."
      : "Execution order is not established for this plan.";
    remaining -= Math.min(rows.length, LIMIT);
    schedule = rows.length ? '<p class="ic-muted">Assignments only, not execution order.</p><ul class="ic-run-review-list">' +
      rows.slice(0, LIMIT).map(details).join("") + '</ul>' : "";
  }
  const total = canOrder ? (mode === "step" ? compiled.filter(n => n.kind === "action").length : ordered.length) : rows.length;
  return '<section class="ic-check-section ic-run-review" aria-label="Run plan review"><h3>Run plan review</h3><p><strong>' +
    esc(title) + '</strong>' + (counts ? " · " + esc(counts) : "") + (draft ? " · Unsaved draft" : "") +
    '</p>' + (targets ? '<ul class="ic-driver-checks" aria-label="Assigned phones">' + targets +
      '</ul>' : '<p>No phone assigned in this scope.</p>') +
    '<h4>Order and dependencies</h4><p>' + esc(rule) + '</p>' + schedule +
    (total > LIMIT ? '<p>Showing the first ' + LIMIT + ' of ' + total + ' rows.</p>' : '') + '</section>';
}
