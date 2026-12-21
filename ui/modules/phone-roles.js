import { esc, phoneDisplayName } from "/modules/text.js";

// High-contrast palette keyed by logical role index/ID so role colours stay stable even if phones are swapped.
export const ROLE_COLOR_PALETTE = [
  "#1d4ed8", // deep blue
  "#b45309", // rich amber
  "#0f766e", // deep teal
  "#7e22ce", // deep violet
  "#be123c", // crimson
  "#15803d", // forest green
  "#4338ca", // indigo
  "#c2410c", // burnt orange
];

export function roleColorFor(roleIdOrIndex, roles = []) {
  if (typeof roleIdOrIndex === "number" && Number.isInteger(roleIdOrIndex) && roleIdOrIndex >= 0) {
    return ROLE_COLOR_PALETTE[roleIdOrIndex % ROLE_COLOR_PALETTE.length];
  }
  const key = String(roleIdOrIndex || "").trim();
  if (!key) return ROLE_COLOR_PALETTE[0];
  if (Array.isArray(roles) && roles.length) {
    const idx = roles.findIndex((r) => (r?.role_id || r?.id) === key);
    if (idx >= 0) return ROLE_COLOR_PALETTE[idx % ROLE_COLOR_PALETTE.length];
  }
  let hash = 0;
  for (let i = 0; i < key.length; i += 1) {
    hash = ((hash * 31) + key.charCodeAt(i)) >>> 0;
  }
  return ROLE_COLOR_PALETTE[hash % ROLE_COLOR_PALETTE.length];
}

// A labelled lane is explicit. No label, display name, or discovery position
// can select a role for an ordinary free-board drop.
export function assignedLaneRole(plan, deviceId) {
  if (!deviceId) return null;
  const references = (plan.phone_roles || []).filter(r => r.device_id === deviceId);
  return references.length === 1 ? references[0] : null;
}

// UI choices are tagged explicitly: role names and transport aliases are never lookup keys.
export function phoneChoices(roles, devices, roleId, deviceId, blank) {
  const options = [`<option value="">${esc(blank)}</option>`];
  if (roles?.length) {
    options.push('<optgroup label="Roles in this plan">');
    for (const role of roles) {
      const phone = devices.find(d => d.id === role.device_id);
      options.push(`<option value="plan-role:${esc(role.role_id)}" data-role-id="${esc(role.role_id)}"${roleId===role.role_id ? " selected" : ""}>${esc(role.label)} · ${esc(phone ? phoneDisplayName(phone, devices) : "No assigned phone")}</option>`);
    }
    options.push('</optgroup><optgroup label="Use a specific phone instead">');
  }
  for (const d of devices) options.push(`<option value="${esc(d.id)}"${!roleId && deviceId===d.id ? " selected" : ""}>${esc(phoneDisplayName(d,devices))}</option>`);
  if (roles?.length) options.push('</optgroup>');
  return options.join("");
}

export function readChoice(select, roles) {
  const ref = select?.selectedOptions?.[0]?.dataset.roleId;
  return {roleId: ref || "", deviceId: ref ? (roles || []).find(r => r.role_id === ref)?.device_id || "" : select?.value || ""};
}

export function setNodeChoice(node, target, sel) {
  const ref = target ? "target_device_role_id" : "device_role_id";
  if (sel.roleId) node[ref] = sel.roleId; else delete node[ref];
  node[target ? "target_device_id" : "device_id"] = sel.deviceId;
}

function projectRoleBindings(plan) {
  const byRole = new Map((plan.phone_roles || []).map(r => [r.role_id, r.device_id]));
  for (const n of plan.nodes) {
    if (n.device_role_id) n.device_id = byRole.get(n.device_role_id) || "";
    if (n.target_device_role_id) n.target_device_id = byRole.get(n.target_device_role_id) || "";
    const bp = n.blueprint;
    if (bp?.scenario_role_ids) {
      for (const [slot,id] of Object.entries(bp.scenario_role_ids)) bp.role_bindings[slot] = byRole.get(id) || "";
      n.device_id = bp.role_bindings[bp.pinned_snapshot?.roles?.[0]?.id] || "";
    }
  }
}

export function openPlanRoles({$, state, closePopovers, guardMatchingRunOverlayEdit, renderCanvas, snapshotHistory, scheduleValidation, toast}) {
  if (guardMatchingRunOverlayEdit("edit roles") || $("#aux-dialog").open) return;
  const plan = state.scenario;
  const roles = structuredClone(plan.phone_roles || []);
  const dlg = $("#aux-dialog"), body = $("#aux-dialog-body");
  closePopovers();
  $("#aux-dialog-title").textContent = "Phone roles";
  body.innerHTML = '<p>Give a phone a job, such as Sender. Pick that role on any step. You can assign a handset now or leave it for later.</p><div id="plan-role-rows"></div>' +
    '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:8px;">' +
    '<button type="button" class="ic-pill" id="plan-role-add">Add role</button>' +
    '<button type="button" class="ic-pill" id="plan-role-swap" hidden>Swap phones</button>' +
    '</div><p id="plan-role-error" role="status"></p><div class="ic-dialog-actions"><button type="button" class="ic-pill" id="plan-role-cancel">Cancel</button><button type="button" class="ic-pill ic-pill-run" id="plan-role-apply">Apply to plan</button></div>';
  const swapBtn = $("#plan-role-swap");
  function draw() {
    $("#plan-role-rows").replaceChildren();
    if (swapBtn) swapBtn.hidden = roles.length !== 2;
    for (let idx = 0; idx < roles.length; idx += 1) {
      const r = roles[idx];
      const roleColor = roleColorFor(idx, roles);
      const group = document.createElement("div");
      group.className = "ic-dev-section-card";
      group.style.borderLeft = `4px solid ${roleColor}`;
      group.innerHTML = `<div style="display:flex;align-items:center;gap:6px;margin-bottom:6px;"><span class="ic-dot" style="background-color:${esc(roleColor)}" aria-hidden="true"></span><span style="font-size:12px;font-weight:700;color:${esc(roleColor)};">Role ${idx + 1}</span></div>` +
        `<label class="ic-field">Role name<input data-role-name value="${esc(r.label)}" maxlength="80" placeholder="e.g. Sender"></label>
        <label class="ic-field">Assigned phone<select data-bind-role aria-label="Assigned phone for ${esc(r.label || "new role")}">${phoneChoices([], state.devices,"",r.device_id, "Leave unassigned")}</select></label>`;
      const remove = document.createElement("button");
      remove.type = "button"; remove.className = "ic-btn-xs"; remove.textContent = "Remove role";
      remove.onclick = () => {
        const used = plan.nodes.some(n => n.device_role_id===r.role_id || n.target_device_role_id===r.role_id || Object.values(n.blueprint?.scenario_role_ids || {}).includes(r.role_id));
        if (used) { $("#plan-role-error").textContent = "Choose a different role on its steps before removing this role."; return; }
        roles.splice(roles.indexOf(r),1); draw();
      };
      group.append(remove);
      const sel = group.querySelector("select");
      // Preserve an explicitly bound but unavailable stable ID; don't swap to a similarly named phone.
      if (r.device_id && !state.devices.some(d=>d.id===r.device_id)) {
        sel.append(new Option("Previously assigned phone · not in this workspace", r.device_id, true, true));
      }
      const name = group.querySelector("input");
      name.oninput = () => { r.label = name.value; sel.setAttribute("aria-label", "Assigned phone for " + (r.label||"new role")); };
      sel.onchange = () => { r.device_id = sel.value; };
      $("#plan-role-rows").append(group);
    }
  }
  if (swapBtn) {
    swapBtn.onclick = () => {
      if (roles.length !== 2) return;
      const firstDevice = roles[0].device_id || "";
      roles[0].device_id = roles[1].device_id || "";
      roles[1].device_id = firstDevice;
      draw();
      $("#plan-role-error").textContent = `Swapped assigned phones between ${roles[0].label || "Role 1"} and ${roles[1].label || "Role 2"}. Apply to plan to save this draft; historical runs stay unchanged.`;
    };
  }
  $("#plan-role-add").onclick = () => {
    if (roles.length >= 128) return;
    roles.push({role_id:"r-"+crypto.randomUUID(),label:"",device_id:"",platform:""});
    draw(); $("#plan-role-rows").lastElementChild.querySelector("input").focus();
  };
  $("#plan-role-cancel").onclick = () => dlg.close();
  $("#plan-role-apply").onclick = () => {
    if (state.scenario !== plan || guardMatchingRunOverlayEdit("edit roles")) { dlg.close(); return; }
    const names = new Set(), phones = new Set();
    for (const r of roles) {
      r.label = r.label.trim();
      const key = r.label.toLocaleLowerCase();
      if (!key || names.has(key)) { $("#plan-role-error").textContent = "Give each role a different name."; return; }
      if (r.device_id && phones.has(r.device_id)) { $("#plan-role-error").textContent = "Two roles cannot use the same handset."; return; }
      const d = state.devices.find(d => d.id === r.device_id);
      if (d?.pending_reconciliation_count > 0) { $("#plan-role-error").textContent = "Resolve this phone’s identity before assigning it."; return; }
      if (d && r.platform && (d.platform || "android").toLowerCase() !== r.platform) {
        $("#plan-role-error").textContent = `Choose a ${r.platform} phone for ${r.label}.`; return;
      }
      names.add(key); if (r.device_id) phones.add(r.device_id);
    }
    snapshotHistory(); plan.phone_roles = roles; projectRoleBindings(plan);
    state.lastValidation = null; dlg.close(); renderCanvas(); scheduleValidation(0);
    toast("Roles applied to this draft. Saved runs are unchanged.");
  };
  draw();
  dlg.classList.remove("ic-dialog-wide-exec", "ic-dialog-wide-runs");
  if (!dlg.open) dlg.showModal();
  (roles.length ? $("#plan-role-rows input") : $("#plan-role-add")).focus();
}
