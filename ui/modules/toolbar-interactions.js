import { esc, phoneDisplayName } from "/modules/text.js";

function describeDiscoveryResult(records) {
  const seen = new Set();
  let connectedCount = 0;
  for (const device of records) {
    if (device.state !== "device" || device.is_synthetic || device.recorded_device_kind === "synthetic") continue;
    const identifier = device.serial || device.id;
    if (identifier) {
      if (seen.has(identifier)) continue;
      seen.add(identifier);
    }
    ++connectedCount;
  }
  if (!connectedCount) return "No connected phones found";
  return `Scan complete: ${connectedCount} connected phone${connectedCount === 1 ? "" : "s"}`;
}

function discoveryStatusWarnings(statusObj) {
  if (!statusObj || typeof statusObj !== "object") return [];
  const warnings = [];
  const ios = statusObj.ios;
  if (ios && typeof ios === "object" && (ios.status === "error" || ios.status === "unavailable")) {
    const label = ios.status === "unavailable" ? "iOS discovery unavailable" : "iOS discovery error";
    const detail = String(ios.error || "").trim();
    warnings.push(detail ? `${label}: ${detail}` : label);
  }
  const adb = statusObj.adb;
  if (adb && typeof adb === "object" && (adb.status === "error" || adb.status === "unavailable")) {
    const label = adb.status === "unavailable" ? "ADB discovery unavailable" : "ADB discovery error";
    const detail = String(adb.error || "").trim();
    warnings.push(detail ? `${label}: ${detail}` : label);
  }
  return warnings;
}

export const toolbarPopupSelector = ".ic-workbench-header .ic-popover, .ic-board-tools .ic-popover";

export function bindToolbarPopup({ trigger, panel, closePopovers, focusTarget, beforeOpen, afterOpen, bindClick = true }) {
  function dismiss(restoreFocus = false) {
    panel.hidden = true;
    if (trigger.getAttribute("aria-controls") === panel.id) trigger.setAttribute("aria-expanded", "false");
    if (restoreFocus) trigger.focus({ preventScroll: true });
  }
  function open(last = false) {
    closePopovers(panel.id);
    beforeOpen?.();
    panel.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    focusTarget(last)?.focus();
    afterOpen?.();
  }
  function toggle() {
    if (panel.hidden) open();
    else dismiss(true);
  }
  // A pointer toggle must not blur/dismiss the popup before its click runs.
  trigger.addEventListener("pointerdown", (e) => {
    if (!panel.hidden && e.button === 0) e.preventDefault();
  });
  if (bindClick) trigger.addEventListener("click", toggle);
  panel.addEventListener("focusout", (e) => {
    // Labels can briefly move focus to no element before the native activation.
    if (!panel.hidden && e.relatedTarget && !panel.contains(e.relatedTarget)) dismiss();
  });
  document.addEventListener("pointerdown", (e) => {
    if (!panel.hidden && !trigger.contains(e.target) && !panel.contains(e.target)) dismiss();
  });
  panel.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      dismiss(true);
    } else if (e.key === "Tab") {
      // A footer popup can tab straight out of the page with no related target.
      setTimeout(() => {
        if (!panel.hidden && (!document.hasFocus() || !panel.contains(document.activeElement))) dismiss();
      }, 0);
    } else if (e.key === "Enter" && e.repeat && e.target.closest("button")) {
      // Holding Enter on an opener must not also activate the first command.
      e.preventDefault();
    }
  });
  return { dismiss, open, toggle };
}

const PORTABLE_CHANGE_LABELS = {
  phone: ["Assigned phone IDs", "Replaced with roles"],
  target: ["Target phone IDs", "Replaced with roles"],
  blueprint: ["Blueprint phone bindings", "Replaced with roles"],
  approvals: ["Write approvals", "Not carried over"],
  action: ["Local accounts, recipients or sensitive action inputs", "Left out"],
  session: ["Local account or sensitive session settings", "Left out"],
  parameters: ["Local accounts, recipients or sensitive blueprint inputs", "Left out"],
  serials: ["Device serials in plan metadata", "Left out"],
  paths: ["Local file paths in plan metadata", "Left out"],
  notes: ["Operator notes in plan metadata", "Left out"],
  unknown: ["Other listed changes", "Details not shown"],
};

const PORTABLE_METADATA_CHANGES = new Map([
  ["defaults.writes_authorized", "approvals"], ["metadata.device_serials", "serials"],
  ["metadata.local_paths", "paths"], ["metadata.operator_notes", "notes"],
]);

function portableNodeChange(path) {
  if (path === "device_id") return "phone";
  if (path === "target_device_id") return "target";
  if (/^blueprint\.role_bindings\.[\s\S]+$/.test(path)) return "blueprint";
  const input = /^(inputs|session_inputs|blueprint\.param_values)\.([\s\S]+)$/.exec(path);
  if (!input) return null;
  if (input[2] === "writes_authorized") return "approvals";
  return { inputs: "action", session_inputs: "session", "blueprint.param_values": "parameters" }[input[1]];
}

function portablePrivacySummary(payload) {
  const roleNames = new Map();
  const roles = Array.isArray(payload.roles) ? payload.roles : [];
  for (const role of roles) {
    const match = typeof role?.role_id === "string" && /^role_([1-9][0-9]{0,6})$/.exec(role.role_id);
    if (!match) continue;
    const platform = role.platform === "android" ? " · Android" : role.platform === "ios" ? " · iOS" : "";
    roleNames.set(match[1], "Role " + match[1] + platform);
  }
  // These are reported paths, not safe display text. Author-supplied node IDs
  // and field keys can contain dots, private identifiers or secrets themselves.
  const nodes = Array.isArray(payload.scenario?.nodes) ? payload.scenario.nodes : [];
  const ids = new Set(nodes.map(node => node?.id).filter(id => typeof id === "string" && id));
  const paths = Array.isArray(payload.redacted_fields) ? new Set(payload.redacted_fields) : new Set();
  const counts = new Map();
  for (const path of paths) {
    if (typeof path !== "string" || !path) continue;
    const possible = [];
    if (PORTABLE_METADATA_CHANGES.has(path)) possible.push(PORTABLE_METADATA_CHANGES.get(path));
    for (let i = path.indexOf("."); i >= 0; i = path.indexOf(".", i + 1)) {
      if (!ids.has(path.slice(0, i))) continue;
      const kind = portableNodeChange(path.slice(i + 1));
      if (kind) possible.push(kind);
    }
    const kind = possible.length === 1 ? possible[0] : "unknown";
    counts.set(kind, (counts.get(kind) || 0) + 1);
  }
  return {
    roles: [...roleNames.values()],
    roleListUnverified: !Array.isArray(payload.roles) || roleNames.size !== roles.length,
    changes: Object.entries(PORTABLE_CHANGE_LABELS).filter(([kind]) => counts.has(kind))
      .map(([kind, [label, how]]) => ({ label, how, count: counts.get(kind) })),
    changedPhoneFields: (counts.get("phone") || 0) + (counts.get("target") || 0) + (counts.get("blueprint") || 0),
    fieldListAvailable: Array.isArray(payload.redacted_fields),
  };
}

function portablePreviewError(error) {
  const msg = typeof error?.message === "string" ? error.message : "";
  if (msg.endsWith("remove write permission from the original blueprint before export."))
    return "Remove write permission from the original blueprint before exporting.";
  if (msg.endsWith("a blueprint parameter cannot supply write permission."))
    return "Remove the blueprint input for write permission before exporting.";
  if (msg.endsWith("malformed blueprint snapshot."))
    return "A saved blueprint could not be read. Check the blueprint before exporting.";
  return "Canvas couldn’t preview this portable plan. Check the plan and try Export again.";
}

export function bindToolbarInteractions({
  $, $$, state, api, applyLoadedScenario, autoArrange, closeExecNodePopover, closeNodeCard, closePopovers,
  confirmUnsavedScenarioChanges, createGroupForNodes, dismissExecutionOverlay, duplicateSelected, fitPlan, groupSelected,
  guardMatchingRunOverlayEdit, insertSuggestedIntermediate, inventoryAppName, openAboutModal, openDefaultsModal,
  openDeviceConfigModal, openEvolutionModal, openNodeConfig, openPackageCheck, openPersonasManagerModal,
  openCurrentPlanCheck, openQuickGuide, openRegisterDeviceModal, openRunHistory, openRunsHistoryModal, openStepInspectDialog, planProjectionActive,
  playSound, redo, refreshDevicesAndReconciliations, refreshRunsSummaryBadge, rememberView, renderCanvas, renderDeviceControl,
  renderInventory, renderLoadChoices, renderPlanProjection, renderRunModeControl, resetToBlankScenario, resolveReconciliationFromUi,
  runScenario, saveCurrentScenario, scheduleValidation, setInventoryOpen, setPlanProjection,
  snapshotHistory, syncDirtyIndicator, toast, undo, validateCurrentScenario = null, zoomAtCentre
}) {
  function bindCommandMenu(trigger, menu, beforeOpen) {
    // Browsers can add a tab stop to a scrollable menu when all its commands
    // are programmatically focused. Tab must move past the popup, not into it.
    menu.tabIndex = -1;
    const choices = () => $$('[role="menuitem"]', menu).filter((item) =>
      !item.disabled && item.getAttribute("aria-disabled") !== "true" && !item.closest("[hidden]"));
    const popup = bindToolbarPopup({ trigger, panel: menu, closePopovers, beforeOpen,
      focusTarget: (last) => choices().at(last ? -1 : 0) });
    trigger.addEventListener("keydown", (e) => {
      if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
      e.preventDefault();
      popup.open(e.key === "ArrowUp");
    });
    menu.addEventListener("keydown", (e) => {
      const items = choices();
      if (!items.length) return;
      const index = items.indexOf(document.activeElement);
      let next;
      if (e.key === "ArrowDown") next = (index + 1) % items.length;
      else if (e.key === "ArrowUp") next = (index < 0 ? items.length - 1 : (index - 1 + items.length) % items.length);
      else if (e.key === "Home") next = 0;
      else if (e.key === "End") next = items.length - 1;
      else return;
      e.preventDefault();
      items[next]?.focus();
    });
    return popup.dismiss;
  }

  const closeLoad = bindCommandMenu($("#load-btn"), $("#load-popover"), renderLoadChoices);
  const closeExport = bindCommandMenu($("#plan-export-btn"), $("#plan-export-popover"));

  const toolsMenu = $("#more-popover");
  const syncMoreMenuButtons = () => {
    const dupBtn = $("#dup-btn");
    if (dupBtn) dupBtn.disabled = !(state.selectedNodes?.size > 0);
    const undoBtn = $("#undo-btn");
    if (undoBtn) undoBtn.disabled = !(state.undoStack?.length > 0);
    const redoBtn = $("#redo-btn");
    if (redoBtn) redoBtn.disabled = !(state.redoStack?.length > 0);
  };
  const closeTools = bindCommandMenu($("#more-btn"), toolsMenu, syncMoreMenuButtons);
  // Close before any existing command runs so a native modal can return to the opener.
  toolsMenu.addEventListener("click", (e) => {
    if (!toolsMenu.hidden && e.target.closest('[role="menuitem"]')) closeTools(true);
  }, { capture: true });

  // Topbar & Bottom Controls
  const closePhones = bindToolbarPopup({ trigger: $("#device-pill"), panel: $("#device-popover"), closePopovers,
    focusTarget: () => $("#device-list [aria-pressed=true]") || $("#discover-btn"),
    afterOpen: () => void refreshDevicesAndReconciliations() }).dismiss;
  $("#device-popover-close")?.addEventListener("click", () => closePhones(true));
  $("#manage-personas-btn")?.addEventListener("click", () => {
    closePhones(true);
    void openPersonasManagerModal("");
  });
  $("#popover-register-device-btn")?.addEventListener("click", () => {
    closePhones(true);
    openRegisterDeviceModal("");
  });
  $("#device-popover")?.addEventListener("click", async (e) => {
    const cfgBtn = e.target.closest("[data-configure-device]");
    if (cfgBtn) {
      e.stopPropagation();
      closePhones(true);
      await openDeviceConfigModal(cfgBtn.dataset.configureDevice, "overview");
      return;
    }
    const recAssoc = e.target.closest("[data-rec-associate]");
    if (recAssoc) {
      e.stopPropagation();
      await resolveReconciliationFromUi(recAssoc.dataset.recAssociate, "associate", recAssoc.dataset.recScope || "pop");
      return;
    }
    const recNew = e.target.closest("[data-rec-new]");
    if (recNew) {
      e.stopPropagation();
      await resolveReconciliationFromUi(recNew.dataset.recNew, "new_device", recNew.dataset.recScope || "pop");
      return;
    }
    const pickBtn = e.target.closest("[data-pick-device]");
    if (pickBtn) {
      state.defaultDeviceId = pickBtn.dataset.pickDevice;
      closePhones(true);
      renderDeviceControl();
      renderCanvas();
    }
  });
  const discover = $("#discover-btn");
  const scanStatus = $("#device-scan-status");
  const deviceList = $("#device-list");
  function showScanResult(message, failed = false) {
    scanStatus.textContent = message;
    // The existing repair shortcut can trigger this while Phones is closed.
    // Use only one announcement surface at a time.
    if ($("#device-popover").hidden) toast(message, failed);
  }
  discover.addEventListener("click", async () => {
    if (discover.getAttribute("aria-disabled") === "true") return;
    if (state.config?.preview) {
      toast("Preview mode uses synthetic phones; live ADB discovery is disabled.", true);
      return;
    }
    // Keep the focused button in the popup's tab order while guarding duplicate clicks.
    discover.setAttribute("aria-disabled", "true");
    deviceList.setAttribute("aria-busy", "true");
    deviceList.hidden = !state.devices.length;
    scanStatus.textContent = "Scanning connected devices…";
    try {
      const records = await api("discover", {});
      if (!Array.isArray(records)) throw new Error("The workstation did not return a device list.");
      state.devices = records;
      const discStatus = await api("discovery-status").catch(() => null);
      if (discStatus && typeof discStatus === "object") state.lastDiscoveryStatus = discStatus;
      await refreshDevicesAndReconciliations();
      if (typeof validateCurrentScenario === "function") {
        void validateCurrentScenario(true);
      }
      const onlinePhysical = (state.devices || []).filter((d) =>
        d.state === "device" && !d.is_synthetic && d.recorded_device_kind !== "synthetic" && d.recorded_device_kind !== "emulator"
      );
      if (!state.defaultDeviceId && !(state.pendingReconciliations || []).length && onlinePhysical.length === 1) {
        state.defaultDeviceId = onlinePhysical[0].id;
        renderDeviceControl();
        renderCanvas();
      }
      if (onlinePhysical.length > 0) playSound("devices", "connected");
      const baseMsg = describeDiscoveryResult(state.devices);
      const discWarnings = discoveryStatusWarnings(discStatus);
      const combinedMsg = discWarnings.length ? `${baseMsg} · ${discWarnings.join(" · ")}` : baseMsg;
      showScanResult(combinedMsg, false);
    } catch (err) {
      const fallbackSetup = state.config?.host_platform === "darwin"
        ? "Check the workstation’s ADB or Xcode setup."
        : "Check the workstation’s ADB setup.";
      const reason = err?.message?.trim() || fallbackSetup;
      const stop = /[.!?]$/.test(reason) ? "" : ".";
      showScanResult("Scan failed. " + reason + stop + " Choose Find connected phones to retry.", true);
    } finally {
      discover.removeAttribute("aria-disabled");
      deviceList.setAttribute("aria-busy", "false");
      deviceList.hidden = false;
    }
  });

  $("#scenario-name").addEventListener("input", (e) => {
    state.scenario.name = e.target.value;
    syncDirtyIndicator();
    scheduleValidation(250);
    if (state.activeRun) renderCanvas();
    else renderRunModeControl();
  });
  $("#new-scenario-btn")?.addEventListener("click", () => {
    confirmUnsavedScenarioChanges(resetToBlankScenario);
  });
  $("#save-btn").addEventListener("click", () => void saveCurrentScenario().catch((err) => toast(err.message, true)));
  $("#check-package-btn").onclick = () => {
    closeLoad(true);
    openPackageCheck();
  };
  $("#new-canvas-btn").addEventListener("click", () => {
    closeLoad(true);
    confirmUnsavedScenarioChanges(resetToBlankScenario, () => $("#load-btn").focus());
  });
  $("#load-list").addEventListener("click", (e) => {
    const scnBtn = e.target.closest("[data-load-scenario]");
    const tplBtn = e.target.closest("[data-load-template]");
    if (!scnBtn && !tplBtn) return;
    const route = scnBtn
      ? `scenarios/${encodeURIComponent(scnBtn.dataset.loadScenario)}`
      : `scenarios/from-template/${encodeURIComponent(tplBtn.dataset.loadTemplate)}`;
    closeLoad(true);
    confirmUnsavedScenarioChanges(async () => {
      try {
        applyLoadedScenario(await api(route), {draft: Boolean(tplBtn)});
      } catch (err) { toast(err.message, true); }
    }, () => $("#load-btn").focus());
  });

  $("#run-overlay-pill")?.addEventListener("click", (e) => {
    if (e.target.closest("#run-overlay-inspect-btn")) {
      void openRunHistory();
    } else if (e.target.closest("#run-overlay-stop-btn")) {
      $("#cancel-btn")?.click();
    } else if (e.target.closest("#run-overlay-edit-btn") || e.target.closest("#run-overlay-close-btn")) {
      dismissExecutionOverlay();
    }
  });

  $("#status-pill").addEventListener("click", () => {
    if (state.activeRun && ["running", "cancelling"].includes(state.activeRun.state)) {
      void openRunHistory();
      return;
    }
    void openCurrentPlanCheck().catch((err) => toast(err.message, true));
  });
  $("#run-btn").addEventListener("click", () => void runScenario().catch((err) => toast(err.message, true)));
  const runOptions = $("#run-mode-popover");
  const closeRunOptions = bindToolbarPopup({ trigger: $("#run-mode-btn"), panel: runOptions, closePopovers,
    focusTarget: () => $("[data-run-mode]:checked:enabled", runOptions) || $("#run-mode-close") }).dismiss;
  $("#run-mode-close").addEventListener("click", () => closeRunOptions(true));
  for (const button of $$(".ic-view-switch [data-plan-view]")) button.addEventListener("click", () => {
    if (button.getAttribute("aria-disabled") === "true") {
      if (button.dataset.planView === "lanes") {
        toast("Assign steps to at least two phones to open Phone lanes.");
      }
      return;
    }
    closePopovers();
    setPlanProjection(button.dataset.planView);
    renderPlanProjection();
    if (planProjectionActive()) $("#plan-projection-title").focus();
  });
  $("#plan-projection-close")?.addEventListener("click", () => {
    setPlanProjection("");
    renderPlanProjection();
    $('[data-plan-view=""]').focus();
  });
  $("#phone-lane-placement-cancel")?.addEventListener("click", () => {
    const lane = state.phoneLanePlacement;
    state.phoneLanePlacement = "";
    state.phoneLaneChainFrom = "";
    renderPlanProjection();
    $(`[data-add-lane-step="${CSS.escape(lane)}"]`)?.focus();
  });
  $("#plan-projection-content")?.addEventListener("click", e => {
    const chainBtn = e.target.closest("[data-chain-next-from]");
    if (chainBtn) {
      state.phoneLaneChainFrom = chainBtn.dataset.chainNextFrom || "";
      state.phoneLanePlacement = chainBtn.dataset.chainNextPhone || "";
      renderPlanProjection();
      setInventoryOpen(true);
      $("#inv-search").focus();
      return;
    }
    const laneButton = e.target.closest("[data-add-lane-step]");
    if (laneButton) {
      state.phoneLaneChainFrom = "";
      state.phoneLanePlacement = laneButton.dataset.addLaneStep;
      renderPlanProjection();
      setInventoryOpen(true);
      $("#inv-search").focus();
      return;
    }
    const target = e.target.closest("[data-projection-node]");
    if (!target) return;
    void openNodeConfig(target.dataset.projectionNode, { projectionLane: target.dataset.projectionLane });
  });
  $("#run-repeat-count")?.addEventListener("input", (e) => {
    state.repeatIterations = Math.max(2, Math.min(50, Number(e.target.value || 3)));
    renderRunModeControl();
  });
  runOptions.addEventListener("change", (e) => {
    if (!e.target.matches("[data-run-mode]:checked:enabled")) return;
    state.runMode = e.target.dataset.runMode;
    renderRunModeControl();
  });
  runOptions.addEventListener("click", (e) => {
    const radio = e.target.closest(".ic-run-mode-choice")?.querySelector("[data-run-mode]");
    if (!e.detail || !radio || radio.disabled) return;
    // Keep mouse/touch selection a single click. Let the native radio's change
    // finish first; arrow/Space selection stays in the radio group.
    requestAnimationFrame(() => {
      if (!runOptions.hidden && radio.checked && document.activeElement === radio) closeRunOptions(true);
    });
  });
  $("#suggestion-bar").addEventListener("click", (e) => {
    if (e.target.id === "apply-suggestion-btn") {
      const sug = JSON.parse($("#suggestion-bar").dataset.suggestion || "{}");
      if (sug.insert_action_id) insertSuggestedIntermediate(sug);
    }
  });
  $("#test-stepper").addEventListener("click", async (e) => {
    const t = state.activeTest;
    if (!t) return;
    try {
      if (e.target.id === "test-step-btn") {
        state.activeTest = { ...t, status: "in_progress" };
        renderCanvas();
        state.activeTest = await api(`scenario-tests/${encodeURIComponent(t.id)}/step`, {});
        renderCanvas();
        const st = state.activeTest?.status;
        const stepResults = state.activeTest?.step_results || [];
        const lastStep = stepResults[stepResults.length - 1];
        const anyInconc = stepResults.some((r) => r?.status === "inconclusive");
        const anyFailed = stepResults.some((r) => r?.status === "failed");
        if (st === "aborted") playSound("execution", "stop");
        else if (st === "failed" || lastStep?.status === "failed" || anyFailed) playSound("alerts", "error");
        else if (st === "needs_review" || lastStep?.status === "inconclusive" || (st === "passed" && anyInconc)) playSound("execution", "review");
        else if (st === "passed") playSound("execution", "complete");
        else playSound("execution", "step");
        if (st && st !== "paused" && st !== "in_progress") void refreshRunsSummaryBadge();
      } else if (e.target.id === "test-abort-btn") {
        state.activeTest = await api(`scenario-tests/${encodeURIComponent(t.id)}/abort`, {});
        playSound("execution", "stop");
        renderCanvas();
        void refreshRunsSummaryBadge();
      } else if (e.target.id === "test-inspect-btn") {
        openStepInspectDialog();
      } else if (e.target.id === "test-close-btn") {
        state.activeTest = null;
        renderCanvas();
      }
    } catch (err) {
      state.activeTest = await api(`scenario-tests/${encodeURIComponent(t.id)}`).catch(() => t);
      renderCanvas();
      toast(err.message, true);
    }
  });
  $("#compat-stop-btn").addEventListener("click", async () => {
    if (!state.activeCompatibilityId) return;
    try {
      const batch = await api("compatibility-runs/" + encodeURIComponent(state.activeCompatibilityId) + "/cancel", {});
      playSound("execution", "stop");
      toast("Compatibility stop acknowledged. In-flight activity may require review.");
      if (!["running", "cancelling"].includes(batch.state)) {
        state.activeCompatibilityId = "";
        $("#compat-stop-btn").hidden = true;
      }
    } catch (err) { toast(err.message, true); }
  });
  $("#cancel-btn").addEventListener("click", async () => {
    if (!state.activeRunId) return;
    const cancelBtn = $("#cancel-btn");
    const overlayStopBtn = $("#run-overlay-stop-btn");
    const prevRunState = state.activeRun?.state;
    const prevCancelText = cancelBtn ? cancelBtn.textContent : "Stop";
    const prevOverlayText = overlayStopBtn ? overlayStopBtn.textContent : "Stop";
    if (cancelBtn) {
      cancelBtn.disabled = true;
      cancelBtn.textContent = "Stopping…";
    }
    if (overlayStopBtn) {
      overlayStopBtn.disabled = true;
      overlayStopBtn.textContent = "Stopping…";
    }
    if (state.activeRun && state.activeRun.state === "running") {
      state.activeRun = { ...state.activeRun, state: "cancelling" };
    }
    renderCanvas();
    try {
      state.activeRun = await api(`scenario-runs/${encodeURIComponent(state.activeRunId)}/cancel`, {});
      playSound("execution", "stop");
      toast("Stop acknowledged. In-flight activity may require review.");
    } catch (err) {
      if (state.activeRun && prevRunState === "running" && state.activeRun.state === "cancelling") {
        state.activeRun = { ...state.activeRun, state: prevRunState };
      }
      toast(err.message, true);
    } finally {
      const stillCancelling = state.activeRun && ["cancelling", "cancelled"].includes(state.activeRun.state);
      if (!stillCancelling) {
        if (cancelBtn) {
          cancelBtn.disabled = false;
          cancelBtn.textContent = prevCancelText || "Stop";
        }
        if (overlayStopBtn) {
          overlayStopBtn.disabled = false;
          overlayStopBtn.textContent = prevOverlayText || "Stop";
        }
      }
      renderCanvas();
    }
  });
  $("#logs-btn").addEventListener("click", () => void openRunHistory());
  $("#runs-btn")?.addEventListener("click", () => void openRunsHistoryModal());

  $("#zoom-in-btn").addEventListener("click", () => zoomAtCentre(1.15));
  $("#zoom-out-btn").addEventListener("click", () => zoomAtCentre(1 / 1.15));
  $("#fit-btn").addEventListener("click", (e) => fitPlan(e.shiftKey && !!state.selectedNodes.size));
  window.addEventListener("pagehide", rememberView);
  $(".ic-skip-board")?.addEventListener("click", (event) => {
    event.preventDefault();
    $("#canvas-viewport").focus({ preventScroll: true });
  });
  $("#canvas-quick-guide").addEventListener("click", openQuickGuide);
  $("#demo-open").addEventListener("click", () => {
    closeLoad(true);
    confirmUnsavedScenarioChanges(async () => {
      try {
        applyLoadedScenario(await api("scenarios/scn-demo-native"));
        $(".ic-node", $("#node-layer"))?.focus({preventScroll:true});
      } catch (err) { toast(err.message, true); }
    });
  });
  $("#zoom-reset-btn").addEventListener("click", () => {
    state.zoom = 1;
    let minX = Infinity;
    let minY = Infinity;
    const laneEls = $("#group-layer")?.querySelectorAll(".ic-canvas-swimlane") || [];
    laneEls.forEach((el) => {
      const lx = parseFloat(el.style.left);
      const ly = parseFloat(el.style.top);
      if (Number.isFinite(lx)) minX = Math.min(minX, lx);
      if (Number.isFinite(ly)) minY = Math.min(minY, ly);
    });
    if (!Number.isFinite(minX)) {
      for (const n of state.scenario.nodes || []) {
        if (Number.isFinite(n.x)) minX = Math.min(minX, n.x - 156);
        if (Number.isFinite(n.y)) minY = Math.min(minY, n.y);
      }
    }
    state.panX = Number.isFinite(minX) && minX < 36 ? Math.round(36 - minX) : 0;
    state.panY = Number.isFinite(minY) && minY < 36 ? Math.round(36 - minY) : 0;
    renderCanvas();
  });
  $("#density-control")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-density]");
    if (!btn) return;
    state.nodeDensity = btn.dataset.density || "detailed";
    renderCanvas();
  });
  $("#arrange-btn").addEventListener("click", autoArrange);
  $("#undo-btn").addEventListener("click", undo);
  $("#redo-btn").addEventListener("click", redo);
  $("#clear-btn").addEventListener("click", () => {
    if (!state.scenario.nodes.length) return;
    if (guardMatchingRunOverlayEdit("clear the plan")) return;
    const dlg = $("#aux-dialog");
    const body = $("#aux-dialog-body");
    if (!dlg || !body) return;
    dlg.classList.remove("ic-dialog-wide", "ic-dialog-wide-bp", "ic-dialog-wide-exec", "ic-dialog-wide-runs");
    body.dataset.runInspector = "";
    const count = state.scenario.nodes.length;
    $("#aux-dialog-title").textContent = "Clear this draft?";
    body.innerHTML = `
      <p>Remove <strong>${count}</strong> block${count === 1 ? "" : "s"}, plus any connections and groups, from this draft?</p>
      <p class="ic-muted">Saved plans, run records and evidence stay as they are. You can restore the draft with Undo (Ctrl+Z).</p>
      <div class="ic-dialog-actions">
        <button type="button" id="clear-cancel-btn" class="ic-pill">Cancel</button>
        <button type="button" id="clear-confirm-btn" class="ic-pill ic-pill-danger">Clear plan</button>
      </div>
    `;
    dlg._onCancelCallback = null;
    if (!dlg.open) dlg.showModal();
    $("#clear-cancel-btn").onclick = () => dlg.close();
    $("#clear-confirm-btn").onclick = () => {
      dlg.close();
      snapshotHistory();
      exitSelectGroupMode();
      state.editingGroupId = "";
      state.scenario.nodes = [];
      state.scenario.edges = [];
      state.scenario.groups = [];
      state.selectedNodes.clear();
      closeNodeCard();
      closeExecNodePopover();
      state.lastValidation = null;
      state.nextCompat = null;
      state.nodeIssues = {};
      state.nodeFixes = {};
      renderInventory();
      renderCanvas();
      toast("Draft cleared. Undo (Ctrl+Z) restores it.");
    };
    $("#clear-cancel-btn")?.focus();
  });
  $("#defaults-btn").addEventListener("click", () => void openDefaultsModal());
  $("#dup-btn").addEventListener("click", duplicateSelected);
  let selectGroupDrag = null;
  let selectGroupMarquee = null;
  let selectGroupHud = null;

  function rectsOverlap(a, b) {
    return a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
  }

  function removeSelectGroupMarquee() {
    selectGroupMarquee?.remove();
    selectGroupMarquee = null;
  }

  function fallbackCreateGroup(nodeIds) {
    const validIds = Array.from(new Set(
      (nodeIds || []).filter((id) => id && state.scenario.nodes.some((n) => n.id === id))
    ));
    if (!validIds.length) return null;
    snapshotHistory();
    if (!Array.isArray(state.scenario.groups)) state.scenario.groups = [];
    const used = new Set();
    for (const g of state.scenario.groups) {
      const m = /^Group (\d+)$/.exec(String(g?.name || "").trim());
      if (m) used.add(Number(m[1]));
    }
    let n = 1;
    while (used.has(n)) n += 1;
    const newGroup = {
      id: "grp-" + Math.random().toString(36).slice(2, 6),
      name: `Group ${n}`,
      node_ids: validIds,
      collapsed: false,
    };
    state.scenario.groups.push(newGroup);
    state.selectedNodes = new Set(validIds);
    state.editingGroupId = newGroup.id;
    renderCanvas();
    requestAnimationFrame(() => {
      const inp = $(`.ic-group-title-input[data-group-title-input="${CSS.escape(newGroup.id)}"]`) || $(".ic-group-title-input");
      if (inp) {
        inp.focus({ preventScroll: true });
        inp.select?.();
      }
    });
    return newGroup;
  }

  function onSelectGroupPointerDown(e) {
    if (!state.selectGroupMode) return;
    if (e.button !== 0) return;
    if (e.target.closest("#select-group-hud")) return;
    e.preventDefault();
    e.stopPropagation();
    const vp = $("#canvas-viewport");
    removeSelectGroupMarquee();
    selectGroupDrag = { startX: e.clientX, startY: e.clientY, pointerId: e.pointerId };
    try { vp?.setPointerCapture?.(e.pointerId); } catch { /* ignore capture errors */ }
    const box = document.createElement("div");
    box.id = "select-group-marquee";
    box.className = "ic-marquee-box";
    box.style.position = "fixed";
    box.style.pointerEvents = "none";
    box.style.left = `${e.clientX}px`;
    box.style.top = `${e.clientY}px`;
    box.style.width = "0px";
    box.style.height = "0px";
    document.body.appendChild(box);
    selectGroupMarquee = box;
  }

  function onSelectGroupPointerMove(e) {
    if (!state.selectGroupMode || !selectGroupDrag || e.pointerId !== selectGroupDrag.pointerId) return;
    e.preventDefault();
    e.stopPropagation();
    if (!selectGroupMarquee) return;
    const left = Math.min(selectGroupDrag.startX, e.clientX);
    const top = Math.min(selectGroupDrag.startY, e.clientY);
    const width = Math.abs(e.clientX - selectGroupDrag.startX);
    const height = Math.abs(e.clientY - selectGroupDrag.startY);
    selectGroupMarquee.style.left = `${left}px`;
    selectGroupMarquee.style.top = `${top}px`;
    selectGroupMarquee.style.width = `${width}px`;
    selectGroupMarquee.style.height = `${height}px`;
  }

  function onSelectGroupPointerUp(e) {
    if (!state.selectGroupMode || !selectGroupDrag || e.pointerId !== selectGroupDrag.pointerId) return;
    e.preventDefault();
    e.stopPropagation();
    const vp = $("#canvas-viewport");
    try { vp?.releasePointerCapture?.(e.pointerId); } catch { /* ignore capture errors */ }
    const drag = selectGroupDrag;
    selectGroupDrag = null;
    removeSelectGroupMarquee();
    const dragRect = {
      left: Math.min(drag.startX, e.clientX),
      right: Math.max(drag.startX, e.clientX),
      top: Math.min(drag.startY, e.clientY),
      bottom: Math.max(drag.startY, e.clientY),
    };
    const matchedIds = vp
      ? Array.from(new Set(
          $$(".ic-node[data-node-id]", vp)
            .filter((el) => {
              const r = el.getBoundingClientRect();
              return r.width > 0 && r.height > 0 && rectsOverlap(dragRect, r);
            })
            .map((el) => el.dataset.nodeId)
            .filter((id) => id && state.scenario.nodes.some((n) => n.id === id))
        ))
      : [];
    exitSelectGroupMode();
    if (!matchedIds.length) {
      toast("No blocks inside box — Select group cancelled.");
      return;
    }
    if (guardMatchingRunOverlayEdit("group selected items")) return;
    if (typeof createGroupForNodes === "function") createGroupForNodes(matchedIds);
    else fallbackCreateGroup(matchedIds);
  }

  function onSelectGroupPointerCancel(e) {
    if (!selectGroupDrag || e.pointerId !== selectGroupDrag.pointerId) return;
    selectGroupDrag = null;
    removeSelectGroupMarquee();
  }

  function onSelectGroupKeyDown(e) {
    if (!state.selectGroupMode || e.key !== "Escape") return;
    if ($("#picker-dialog")?.open || $("#aux-dialog")?.open || $("#export-run-dialog")?.open || $("#device-config-modal")?.open) return;
    e.preventDefault();
    e.stopPropagation();
    exitSelectGroupMode();
  }

  function exitSelectGroupMode() {
    const vp = $("#canvas-viewport");
    if (vp) {
      vp.classList.remove("ic-select-group-mode");
      vp.removeEventListener("pointerdown", onSelectGroupPointerDown, true);
      vp.removeEventListener("pointermove", onSelectGroupPointerMove, true);
      vp.removeEventListener("pointerup", onSelectGroupPointerUp, true);
      vp.removeEventListener("pointercancel", onSelectGroupPointerCancel, true);
    }
    window.removeEventListener("keydown", onSelectGroupKeyDown, true);
    removeSelectGroupMarquee();
    selectGroupDrag = null;
    selectGroupHud?.remove();
    selectGroupHud = null;
    $("#select-group-hud")?.remove();
    state.selectGroupMode = false;
  }

  function enterSelectGroupMode() {
    if (guardMatchingRunOverlayEdit("group items")) return;
    if (planProjectionActive?.()) {
      toast("Switch to Canvas view to drag-select a group.");
      return;
    }
    const vp = $("#canvas-viewport");
    if (!vp) return;
    closePopovers();
    exitSelectGroupMode();
    state.selectGroupMode = true;
    vp.classList.add("ic-select-group-mode");

    const hud = document.createElement("div");
    hud.id = "select-group-hud";
    hud.className = "ic-select-group-hud";
    hud.setAttribute("role", "status");
    hud.setAttribute("aria-live", "polite");
    const selCount = state.selectedNodes.size;
    hud.innerHTML =
      `<span>Drag a box over the blocks to group them · Esc to cancel</span>` +
      (selCount >= 2 ? `<button type="button" id="select-group-selected-btn" class="ic-btn-xs ic-btn-primary-xs">Group selected (${selCount})</button>` : "") +
      `<button type="button" id="select-group-cancel-btn" class="ic-btn-xs">Cancel</button>`;
    vp.appendChild(hud);
    selectGroupHud = hud;
    hud.querySelector("#select-group-cancel-btn")?.addEventListener("click", () => exitSelectGroupMode());
    hud.querySelector("#select-group-selected-btn")?.addEventListener("click", () => {
      exitSelectGroupMode();
      groupSelected();
    });

    vp.addEventListener("pointerdown", onSelectGroupPointerDown, true);
    vp.addEventListener("pointermove", onSelectGroupPointerMove, true);
    vp.addEventListener("pointerup", onSelectGroupPointerUp, true);
    vp.addEventListener("pointercancel", onSelectGroupPointerCancel, true);
    window.addEventListener("keydown", onSelectGroupKeyDown, true);
  }

  $("#group-btn").addEventListener("click", () => {
    closeTools();
    enterSelectGroupMode();
  });
  $("#ext-btn").addEventListener("click", openEvolutionModal);
  $("#about-btn")?.addEventListener("click", () => { closeTools(); openAboutModal(); });
  $("#export-py-btn").addEventListener("click", async () => {
    closeExport(true);
    try {
      const saved = await saveCurrentScenario();
      window.location.href = `/api/scenarios/${encodeURIComponent(saved.id)}/script.py`;
    } catch (err) { toast(err.message, true); }
  });
  $("#export-json-btn").addEventListener("click", () => {
    closeExport(true);
    const blob = new Blob([JSON.stringify(state.scenario, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${state.scenario.name.replace(/[^a-z0-9_-]/gi, "_")}.json`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
  });
  let portablePreviewRequest = 0;
  $("#export-portable-btn")?.addEventListener("click", async () => {
    const request = ++portablePreviewRequest;
    const trigger = $("#plan-export-btn");
    const draft = state.scenario;
    const submitted = JSON.stringify(draft);
    const sameDraft = () => state.scenario === draft && JSON.stringify(draft) === submitted;
    const filename = `${(draft.name || "scenario").replace(/[^a-z0-9_-]/gi, "_")}.portable.json`;
    const changedMessage = "The plan changed. Open Export again to preview the current plan.";
    closeExport(true);
    try {
      const res = await api("scenarios/export-portable", { scenario: draft });
      const dlg = $("#aux-dialog");
      if (request !== portablePreviewRequest || dlg.open) return;
      if (!sameDraft()) { toast(changedMessage); return; }
      if (res?.portable !== true || res.schema_version !== "1.0") throw new Error();
      const jsonTxt = JSON.stringify(res, null, 2);
      const { roles, roleListUnverified, changes, changedPhoneFields, fieldListAvailable } = portablePrivacySummary(res);
      const rolesHtml = roles.length
        ? '<ul class="ic-port-exp-roles" aria-labelledby="port-exp-roles-title">' +
          roles.map(label => `<li class="ic-dev-badge">${esc(label)}</li>`).join("") + "</ul>"
        : "";
      const phoneChange = changedPhoneFields === 1
        ? "1 local phone assignment replaced with a role."
        : changedPhoneFields > 1 ? `${changedPhoneFields} local phone assignments replaced with roles.` : "";
      const fieldsHtml = changes.map(({ label, how, count }) => `
        <li><strong>${esc(label)}</strong> <span class="ic-muted">${esc(how)} · ${count} ${count === 1 ? "field" : "fields"}</span></li>`).join("");
      dlg.classList.remove("ic-dialog-wide", "ic-dialog-wide-bp", "ic-dialog-wide-exec", "ic-dialog-wide-runs");
      dlg._onCancelCallback = null;
      const body = $("#aux-dialog-body");
      delete body.dataset.runInspector;
      $("#aux-dialog-title").textContent = "Portable plan preview";
      body.innerHTML = `
        <div class="ic-port-exp-preview" id="port-exp-overview" tabindex="-1" role="group" aria-labelledby="port-exp-roles-title">
          <h3 id="port-exp-roles-title">Device roles</h3>
          ${rolesHtml}
          <p class="ic-muted">${roleListUnverified ? "The full role list could not be confirmed." :
            roles.length ? "Assign these roles to local phones after importing." : "No device roles listed."}</p>
          ${phoneChange ? `<p>${phoneChange}</p>` : ""}
          ${fieldsHtml ? `
            <button type="button" class="ic-btn-xs" id="port-exp-changes-toggle" aria-expanded="false"
              aria-controls="port-exp-changes">Show field changes</button>
            <ul id="port-exp-changes" class="ic-port-exp-changes" hidden>${fieldsHtml}</ul>`
            : `<p class="ic-muted">${fieldListAvailable ? "No field changes were listed." : "Field changes were not listed for this preview."}</p>`}
          <p id="port-exp-sharing-note"><strong>Review the JSON before sharing.</strong> It may still contain source references, field names and identifying free text.</p>
        </div>
        <div class="ic-dialog-actions" aria-describedby="port-exp-sharing-note">
          <button type="button" id="port-exp-copy-btn" class="ic-pill">Copy JSON</button>
          <button type="button" id="port-exp-dl-btn" class="ic-pill ic-pill-run">Download .portable.json</button>
        </div>
      `;
      const toggle = $("#port-exp-changes-toggle");
      if (toggle) toggle.onclick = () => {
        const list = $("#port-exp-changes");
        list.hidden = !list.hidden;
        toggle.setAttribute("aria-expanded", String(!list.hidden));
        toggle.textContent = list.hidden ? "Show field changes" : "Hide field changes";
      };
      const overview = $("#port-exp-overview");
      dlg.addEventListener("close", () => {
        // Native close usually restores the trigger before this queued event. A
        // fast user may have reopened Export or selected another control since.
        // Restore only stranded focus, never dismiss their new popup.
        const focused = document.activeElement;
        if (!dlg.open && overview.isConnected &&
            (!focused || focused === document.body || dlg.contains(focused))) {
          trigger?.focus({ preventScroll: true });
        }
      }, { once: true });
      dlg.showModal();
      overview.focus({ preventScroll: true });
      const currentPreview = () => {
        if (!dlg.open || !overview.isConnected || request !== portablePreviewRequest) return false;
        if (sameDraft()) return true;
        dlg.close();
        toast(changedMessage);
        return false;
      };
      $("#port-exp-copy-btn").onclick = async () => {
        if (!currentPreview()) return;
        try { await navigator.clipboard.writeText(jsonTxt); toast("Portable plan copied."); }
        catch {
          if (dlg.open && overview.isConnected) $("#port-exp-dl-btn").focus();
          toast("Clipboard unavailable. Download the JSON to review it.", true);
        }
      };
      // Keep the exact serializer response for these explicit export actions.
      // The preview never puts raw JSON, path names or identifying values in the DOM.
      $("#port-exp-dl-btn").onclick = () => {
        if (!currentPreview()) return;
        const blob = new Blob([jsonTxt], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1500);
      };
    } catch (err) {
      if (request === portablePreviewRequest && sameDraft()) toast(portablePreviewError(err), true);
    }
  });
  function showPortableImport(dropped = null) {
    closeTools();
    closeLoad(!$("#load-popover").hidden);
    $("#aux-dialog-title").textContent = "Import portable scenario";
    $("#aux-dialog-body").innerHTML = `
      <p class="ic-muted">Bring in a plan without copying its history or approvals. Choose your own phone for each role.</p>
      <p class="ic-muted"><strong>Looking at a run record?</strong> Open its report separately. ZIP, CSV and run records cannot be imported as editable steps.</p>
      <div class="ic-field"><label for="port-imp-file">Choose a .portable.json file</label><input id="port-imp-file" type="file" accept=".json,application/json"></div>
      <details id="port-paste"><summary>Paste or inspect the JSON instead</summary>
      <div class="ic-field"><label for="port-imp-json">Portable JSON</label><textarea id="port-imp-json" class="ic-bp-string-box" rows="6" placeholder='{ "portable": true, "roles": [...], "scenario": {...} }'></textarea></div>
      </details>
      <p id="port-file-state" role="status"></p>
      <div id="port-imp-preview" aria-live="polite"></div>
      <div class="ic-dialog-actions">
        <button type="button" id="port-imp-check-btn" class="ic-pill ic-pill-run">Inspect &amp; map roles</button>
      </div>
    `;
    $("#aux-dialog").showModal();
    const input = $("#port-imp-json");
    const preview = $("#port-imp-preview");
    const reset = () => { preview.replaceChildren(); $("#port-imp-check-btn").hidden = false; };
    const fileState = $("#port-file-state");
    let revision = 0;
    input.oninput = () => { revision++; fileState.textContent = ""; reset(); };
    const loadFile = async (file, inspectImmediately) => {
      const reading = ++revision;
      fileState.textContent = "";
      input.value = "";
      reset();
      if (!file) return;
      const current = () => input.isConnected && $("#aux-dialog").open && reading === revision;
      try {
        if (file.size > 24 * 1024 * 1024) throw new Error("Choose a file up to 24 MiB.");
        const text = await file.text();
        if (!current()) return;
        input.value = text;
        if (inspectImmediately) await runPortableImportCheck();
        else fileState.textContent = file.name + " is ready to inspect. Nothing has been added to the canvas.";
      } catch (err) { if (current()) fileState.textContent = err.message; }
    };
    $("#port-imp-file").onchange = (event) => void loadFile(event.target.files?.[0], true);
    const runPortableImportCheck = async (roleBindings = null, commitToCanvas = false) => {
      const reviewRevision = revision;
      const raw = String($("#port-imp-json")?.value || "").trim();
      if (!raw) { toast("Paste or load portable scenario JSON first.", true); return; }
      let payload;
      try { payload = JSON.parse(raw); } catch (err) { preview.textContent = "This is not valid JSON. Choose a portable scenario file."; return; }
      try {
        const res = await api("scenarios/import-portable", { payload, role_bindings: roleBindings, save: false });
        if (!input.isConnected || reviewRevision !== revision || raw !== input.value.trim() || !$("#aux-dialog").open) return;
        $("#port-imp-check-btn").hidden = !commitToCanvas;
        if (commitToCanvas) {
          confirmUnsavedScenarioChanges(() => {
            $("#aux-dialog").close();
            applyLoadedScenario(res.scenario, {draft: true});
            toast(res.configuration_ready ? "Imported as a new draft. Check the plan before running." : "Imported as a draft. Check the highlighted steps before running.");
          });
          return;
        }
        const devOpts = `<option value="">Select local device…</option>` +
          state.devices.map((d) => `<option value="${esc(d.id)}">${esc(phoneDisplayName(d, state.devices))} (${esc(state.config?.rehearsal_available ? "offline example" : d.state === "device" ? "online" : "offline")})</option>`).join("");
        const rolesArr = res.unresolved_roles || [];
        const acctsArr = res.unresolved_accounts || [];
        const paramsArr = res.unresolved_parameters || [];
        const allRoles = (payload.roles || []).length ? payload.roles : rolesArr;
        const roleHtml = allRoles.length
          ? `<div class="ic-dev-section-card"><div class="ic-dev-section-head"><h3>Assign phones</h3><span class="ic-dev-badge ${rolesArr.length ? "ic-dev-badge-warn" : "ic-dev-badge-online"}">${rolesArr.length ? `${rolesArr.length} unresolved` : "All mapped"}</span></div>` +
              allRoles.map((r) => {
                const rid = r.role_id || r;
                const curVal = roleBindings?.[rid] || "";
                return `<div class="ic-field"><label>${esc(r.label || rid)} · ${esc(r.platform || "phone")}</label>` +
                  `<select aria-label="Choose a device for ${esc(r.label || rid)}" data-port-role-bind="${esc(rid)}">${devOpts.replace(`value="${esc(curVal)}"`, `value="${esc(curVal)}" selected`)}</select></div>`;
              }).join("") +
            `</div>`
          : "";
        const warnHtml = (acctsArr.length || paramsArr.length)
          ? `<div class="ic-reconcile-banner">` +
              (acctsArr.length ? `<div><strong>Unresolved accounts (${acctsArr.length}):</strong> ${acctsArr.map((a) => `${esc(a.label)} (${esc(a.app_id)})`).join(", ")}</div>` : "") +
              (paramsArr.length ? `<div><strong>Unresolved parameters (${paramsArr.length}):</strong> ${paramsArr.map((p) => `${esc(p.label)}.${esc(p.field)}`).join(", ")}</div>` : "") +
            `</div>`
          : "";
        const detail = res.configuration_ready
          ? "Mappings checked. Review this draft before you run it."
          : "Some settings still need attention. You can import an unfinished draft.";
        const listedSteps = res.scenario.nodes.slice(0, 30).map(n => {
          const app = state.apps[n.app_id];
          const action = app?.actions?.find(def => def.id === n.action_id);
          return `<li>${esc(n.label || action?.label || n.action_id || n.kind)}${app ? ` · ${esc(inventoryAppName(app))}` : ""}</li>`;
        }).join("");
        const steps = `<details><summary>Review planned steps</summary><ol>${listedSteps}</ol>${res.scenario.nodes.length > 30 ? "<p>Only the first 30 steps are shown here. Review the full draft after import.</p>" : ""}</details>`;
        preview.innerHTML = `<h3>${esc(res.scenario.name)}</h3><p class="ic-muted">${res.scenario.nodes.length} steps · ${esc([...new Set(res.scenario.nodes.map(n => state.apps[n.app_id]?.name || n.label))].join(", "))}</p>` + steps + roleHtml + warnHtml +
          '<p class="ic-muted">' + detail + ' Permissions to write to a phone do not transfer.</p>' +
          `<div class="ic-dialog-actions" style="margin-top:8px;">` +
            `<button type="button" id="port-imp-recheck-btn" class="ic-pill">Re-check mappings</button>` +
            `<button type="button" id="port-imp-apply-btn" class="ic-pill ic-pill-run">Import to canvas</button>` +
          `</div>`;
        const collectBindings = () => {
          const out = {};
          for (const sel of $$("[data-port-role-bind]", $("#port-imp-preview"))) {
            if (sel.value) out[sel.dataset.portRoleBind] = sel.value;
          }
          return out;
        };
        $("#port-imp-recheck-btn").onclick = () => void runPortableImportCheck(collectBindings(), false);
        $("#port-imp-apply-btn").onclick = () => void runPortableImportCheck(collectBindings(), true);
      } catch (err) { if (preview.isConnected && reviewRevision === revision && raw === input.value.trim()) { reset(); preview.textContent = err.message; } }
    };
    $("#port-imp-check-btn").onclick = () => void runPortableImportCheck(null, false);
    if (dropped) void loadFile(dropped, false);
  }
  $("#load-portable-btn")?.addEventListener("click", () => showPortableImport());
  return { showPortableImport, enterSelectGroupMode, exitSelectGroupMode };
}
