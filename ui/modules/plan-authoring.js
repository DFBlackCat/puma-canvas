import { MANUAL_ACTIVITY, manualActivity } from "/modules/manual-activity.js";
import {assignedLaneRole} from "/modules/phone-roles.js";
export function createPlanAuthoring({
  state, api, guardMatchingRunOverlayEdit, playSound, renderCanvas, renderInventory, renderSuggestionBar,
  scenarioDirtyFingerprint, scheduleValidation, snapshotHistory, toast, validateCurrentScenario
}) {
  async function refreshNextCompat() {
    if (state.selectedNodes.size !== 1) {
      state.nextCompat = null;
      state.bpNextCompat = null;
      renderInventory();
      renderSuggestionBar();
      return;
    }
    const nid = Array.from(state.selectedNodes)[0];
    if (manualActivity(state.scenario.nodes.find(n => n.id === nid))) {
      state.nextCompat = null;
      state.bpNextCompat = null;
      renderInventory();
      renderSuggestionBar();
      return;
    }
    const queriedPlan = scenarioDirtyFingerprint();
    try {
      const [actRes, bpRes] = await Promise.all([
        api("scenarios/classify-next", { scenario: state.scenario, selected_node_id: nid }),
        api("blueprints/classify", { scenario: state.scenario, selected_node_id: nid }).catch(() => null),
      ]);
      if (state.selectedNodes.size !== 1 || !state.selectedNodes.has(nid) ||
          queriedPlan !== scenarioDirtyFingerprint()) return;
      state.nextCompat = actRes ? {...actRes,planKey:queriedPlan} : null;
      state.bpNextCompat = bpRes ? {...bpRes,planKey:queriedPlan} : null;
      renderInventory();
      renderSuggestionBar();
    } catch { /* keep quiet */ }
  }

  function spawnBlueprintNode(bpObj, x, y, connectFromId = "", { leaveRolesBlank = false, laneDeviceId } = {}) {
    if (!bpObj) return null;
    snapshotHistory();
    const nid = "bp-" + Math.random().toString(36).slice(2, 8);
    // Free-board placement does not identify a physical phone. Lanes identify
    // exactly one slot; a second slot is never guessed from discovery order.
    const roleBindings = {};
    const laneRole = !leaveRolesBlank ? assignedLaneRole(state.scenario,laneDeviceId) : null;
    if (!leaveRolesBlank && laneDeviceId !== undefined && bpObj.roles?.[0]) {
      roleBindings[bpObj.roles[0].id] = laneDeviceId;
    } else if (!leaveRolesBlank && bpObj.roles?.length === 1 && state.defaultDeviceId) {
      const onlyRole = bpObj.roles[0];
      const defaultDev = (state.devices || []).find((d) => d.id === state.defaultDeviceId);
      const rolePlat = String(onlyRole?.platform || "").toLowerCase();
      const devPlat = String(defaultDev?.platform || "").toLowerCase();
      if (defaultDev && (!rolePlat || rolePlat === "any" || !devPlat || rolePlat === devPlat)) {
        roleBindings[onlyRole.id] = defaultDev.id;
      }
    }
    const paramValues = {};
    for (const p of (bpObj.exposed_params || [])) {
      if (p.default !== undefined && p.default !== null && String(p.default) !== "") {
        paramValues[p.name] = String(p.default);
      }
    }
    const snapCopy = structuredClone(bpObj);
    const node = {
      id: nid,
      kind: "blueprint",
      app_id: "blueprint",
      action_id: bpObj.id,
      label: bpObj.name || "Blueprint",
      device_id: Object.values(roleBindings)[0] || "",
      target_device_id: "",
      x: Math.round(x),
      y: Math.round(y),
      inputs: {},
      session_inputs: {},
      overrides: [],
      timing: { delay_before_ms: state.scenario.defaults?.delay_before_ms ?? 0, timeout_s: state.scenario.defaults?.timeout_s ?? 120 },
      preconditions: { require_app_version: state.scenario.defaults?.require_app_version ?? true, require_logged_in: false },
      assertions: { check: "manual", target: "", expected: "" },
      retry: { max_attempts: state.scenario.defaults?.max_attempts ?? 1, backoff_ms: state.scenario.defaults?.backoff_ms ?? 500 },
      on_failure: state.scenario.defaults?.on_failure || "stop",
      ground_truth: { capture_screenshot: state.scenario.defaults?.capture_screenshot ?? true, record_gtl: state.scenario.defaults?.record_gtl ?? true, tag: "" },
      advanced: {},
      blueprint: {
        blueprint_id: bpObj.id,
        version: bpObj.version || "1.0",
        revision: bpObj.revision || 1,
        content_hash: bpObj.content_hash || "",
        instance_mode: "linked",
        collapsed: true,
        expanded: false,
        repetitions: 1,
        delay_between_ms: 0,
        role_bindings: roleBindings,
        ...(laneRole && bpObj.roles?.[0]?.id ? {scenario_role_ids:{[bpObj.roles[0].id]:laneRole.role_id}} : {}),
        param_values: paramValues,
        pinned_snapshot: snapCopy,
      },
    };
    state.scenario.nodes.push(node);
    if (connectFromId) {
      state.scenario.edges.push({ id: "e-" + Math.random().toString(36).slice(2, 7), from: connectFromId, to: nid, condition: "always" });
    }
    state.selectedNodes = new Set([nid]);
    renderCanvas();
    playSound("flow", "place_blueprint");
    if (connectFromId) playSound("flow", "connect");
    scheduleValidation(40);
    void refreshNextCompat();
    return node;
  }

  function toggleBlueprintExpanded(nodeId) {
    const n = state.scenario.nodes.find((x) => x.id === nodeId && x.kind === "blueprint");
    if (!n || !n.blueprint) return;
    n.blueprint.expanded = !Boolean(n.blueprint.expanded);
    n.blueprint.collapsed = !n.blueprint.expanded;
    renderCanvas();
  }

  function expandAllBlueprints() {
    const bps = state.scenario.nodes.filter((n) => n.kind === "blueprint" && n.blueprint);
    if (!bps.length) return;
    const anyCollapsed = bps.some((n) => !n.blueprint.expanded);
    for (const n of bps) {
      n.blueprint.expanded = anyCollapsed;
      n.blueprint.collapsed = !anyCollapsed;
    }
    renderCanvas();
  }

  function insertSuggestedIntermediate(sug) {
    if (guardMatchingRunOverlayEdit("insert suggested step")) return;
    const target = state.scenario.nodes.find((n) => n.id === (sug.target_node_id || sug.before_node_id));
    const app = state.apps[sug.insert_app_id];
    const act = app?.actions.find((a) => a.id === sug.insert_action_id);
    if (!target || !app || !act) return;
    snapshotHistory();
    const nid = "n-" + Math.random().toString(36).slice(2, 8);
    const newNode = {
      id: nid,
      kind: "action",
      app_id: sug.insert_app_id,
      action_id: sug.insert_action_id,
      label: act.label,
      device_id: target.device_id || state.defaultDeviceId || "",
      target_device_id: target.target_device_id || "",
      x: Math.max(40, target.x - 220),
      y: target.y,
      inputs: { ...Object.fromEntries(act.fields.filter((f) => f.required && target.inputs[f.name]).map((f) => [f.name, target.inputs[f.name]])) },
      session_inputs: {},
      overrides: [],
      timing: { delay_before_ms: state.scenario.defaults?.delay_before_ms ?? 0, timeout_s: state.scenario.defaults?.timeout_s ?? 120 },
      preconditions: { require_app_version: state.scenario.defaults?.require_app_version ?? true, require_logged_in: false },
      assertions: { check: "manual", target: "", expected: "" },
      retry: { max_attempts: state.scenario.defaults?.max_attempts ?? 1, backoff_ms: state.scenario.defaults?.backoff_ms ?? 500 },
      repeat: { count: 1, delay_ms: 0 },
      on_failure: state.scenario.defaults?.on_failure || "stop",
      ground_truth: { capture_screenshot: state.scenario.defaults?.capture_screenshot ?? true, record_gtl: state.scenario.defaults?.record_gtl ?? true, tag: "" },
      advanced: {},
    };
    state.scenario.nodes.push(newNode);
    // Splice upstream edges of target through newNode
    const incEdges = state.scenario.edges.filter((e) => e.to === target.id);
    for (const e of incEdges) e.to = nid;
    state.scenario.edges.push({ id: "e-" + Math.random().toString(36).slice(2, 7), from: nid, to: target.id, condition: "always" });
    state.selectedNodes = new Set([nid]);
    renderCanvas();
    playSound("flow", "place_action");
    void validateCurrentScenario(true);
  }

  function spawnActionNode(appId, actionId, x, y, connectFromId = "", draft = null, { laneDeviceId } = {}) {
    const app = state.apps[appId];
    const manual = actionId === MANUAL_ACTIVITY && !appId;
    if (manual && state.config?.preview) return;
    const act = manual ? { label: "Manual activity", fields: [] } : app?.actions.find(a => a.id === actionId);
    if (!act) return;
    snapshotHistory();
    const nid = "n-" + Math.random().toString(36).slice(2, 8);
    const inputs = {};
    for (const f of act.fields) {
      if (f.required && f.default && f.default !== "None") inputs[f.name] = String(f.default).replace(/^['"]|['"]$/g, "");
    }
    const laneRole = assignedLaneRole(state.scenario,laneDeviceId);
    const srcNode = connectFromId ? state.scenario.nodes.find((n) => n.id === connectFromId) : null;
    const node = {
      id: nid,
      kind: "action",
      app_id: appId,
      action_id: actionId,
      label: act.label,
      ...(laneRole ? {device_role_id:laneRole.role_id}
          : laneDeviceId===undefined && srcNode?.device_role_id ? {device_role_id:srcNode.device_role_id} : {}),
      device_id: laneDeviceId ?? (srcNode?.device_id || (manual ? "" : state.defaultDeviceId) || ""),
      target_device_id: "",
      x: Math.round(x),
      y: Math.round(y),
      inputs,
      session_inputs: {},
      overrides: [],
      timing: { delay_before_ms: state.scenario.defaults?.delay_before_ms ?? 0, timeout_s: state.scenario.defaults?.timeout_s ?? 120 },
      preconditions: { require_app_version: state.scenario.defaults?.require_app_version ?? true, require_logged_in: false },
      assertions: { check: "manual", target: "", expected: "" },
      retry: { max_attempts: state.scenario.defaults?.max_attempts ?? 1, backoff_ms: state.scenario.defaults?.backoff_ms ?? 500 },
      repeat: { count: 1, delay_ms: 0 },
      on_failure: state.scenario.defaults?.on_failure || "stop",
      ground_truth: { capture_screenshot: state.scenario.defaults?.capture_screenshot ?? true, record_gtl: state.scenario.defaults?.record_gtl ?? true, tag: "" },
      advanced: {},
    };
    if (draft) {
      if (draft.device_role_id) node.device_role_id = draft.device_role_id; else delete node.device_role_id;
      if (draft.target_device_role_id) node.target_device_role_id = draft.target_device_role_id;
      node.device_id = draft.device_id;
      node.target_device_id = draft.target_device_id;
      node.inputs = { ...draft.inputs };
    }
    if (manual && !String(node.inputs.application ?? "").trim() && state.selectedAppId && state.apps[state.selectedAppId]?.name) {
      node.inputs.application = state.apps[state.selectedAppId].name;
    }
    state.scenario.nodes.push(node);
    if (connectFromId) {
      state.scenario.edges.push({ id: "e-" + Math.random().toString(36).slice(2, 7), from: connectFromId, to: nid, condition: "always" });
    }
    state.selectedNodes = new Set([nid]);
    state.selectedEdgeId = "";
    renderCanvas();
    playSound("flow", "place_action");
    if (connectFromId) playSound("flow", "connect");
    void validateCurrentScenario(true);
    void refreshNextCompat();
    return node;
  }

  function spawnControlNode(kind, label) {
    toast(`${label || kind} control blocks are not supported in this experimental alpha. Use action Repeat overrides, Run ×N, or edge conditions instead.`, true);
    return;
  }

  return { refreshNextCompat, spawnBlueprintNode, toggleBlueprintExpanded, expandAllBlueprints,
    insertSuggestedIntermediate, spawnActionNode, spawnControlNode };
}
