import { esc } from "/modules/text.js";
import { computePlanSequence } from "/modules/plan-sequence.js";

// Board pointer and wheel listeners share one gesture state with inventory.
export function bindBoardInteractions({
  $, $$, pointerState, state, api, applyCamera, applyFix, closeNodeCard, closePopovers,
  guardMatchingRunOverlayEdit, isMatchingRunOverlayActive, isNodeCardDirty, openBlueprintDiffModal,
  openExecNodePopover, openNodeConfig, openQuickDevicePicker, openQuickSearch, playSound,
  positionExecNodePopover, positionRunOverlayPill, refreshNextCompat, renderCanvas, renderInventory,
  renderQuickSearchList, renderRunModeControl, requestCloseNodeCard, scenarioDirtyFingerprint,
  screenToCanvas, settlePointerDrop, lanePlacementView, placePhoneLaneItem,
  resolveSmartSnapPlacement = (_item, pt) => ({ x: pt.x, y: pt.y, connectFromId: "", snapped: false, anchor: null, incompatibleReason: "" }),
  showPortableImport, snapshotHistory, spawnActionNode, spawnBlueprintNode, toast,
  toggleBlueprintExpanded, validateCurrentScenario, zoomAround,
  dismissLongRunPrompt = () => {}, reopenLongRunPrompt = () => {},
  getTrackControl = () => ({ locked: false, muted: false }),
  toggleTrackControl = () => {},
  retimeTimelineNode = () => false,
  adjustNodeWaitMs = () => false,
  rippleDeleteNodes = () => 0,
  toggleTimelineRippleMode = () => {},
  onOpenDeviceManager = () => {},
}) {
  const LOCKED_TRACK_TOAST = "Unlock this phone track before editing or moving its steps.";
  const vp = $("#canvas-viewport");
  let activeContextMenu = null;
  let contextMenuReturnFocus = null;
  let activeWaitPopover = null;
  let trimDrag = null;
  let lastSnapHoverNodeId = "";

  const nodePhonesOf = (node) => {
    if (!node) return [];
    return [...new Set([node.device_id, node.target_device_id,
      ...Object.values(node.blueprint?.role_bindings || {})].filter(Boolean))];
  };
  const isNodeLocked = (node) => nodePhonesOf(node).some((pid) => Boolean(getTrackControl(pid)?.locked));
  const isNodeLockedById = (nodeId) => isNodeLocked((state.scenario.nodes || []).find((n) => n.id === nodeId));
  const formatWaitSeconds = (ms) => {
    const v = Math.max(0, Number(ms) || 0);
    return v >= 1000 ? `${Math.round(v / 100) / 10}s` : `${Math.round(v)}ms`;
  };
  const closeWaitEditPopover = () => {
    if (activeWaitPopover) {
      activeWaitPopover.remove();
      activeWaitPopover = null;
    }
  };
  const openWaitEditPopover = (nodeId, anchorEl) => {
    closeWaitEditPopover();
    closeContextMenu();
    if (guardMatchingRunOverlayEdit("edit step wait delay")) return;
    const node = (state.scenario.nodes || []).find((n) => n.id === nodeId);
    if (!node) return;
    if (isNodeLocked(node)) {
      toast(LOCKED_TRACK_TOAST);
      return;
    }
    const curSec = Math.round((Math.max(0, Number(node.timing?.delay_before_ms || 0) || 0)) / 100) / 10;
    const pop = document.createElement("div");
    pop.className = "ic-popover ic-tl-wait-pop";
    pop.setAttribute("role", "dialog");
    pop.setAttribute("aria-label", `Wait delay before ${node.label}`);
    pop.innerHTML = `
      <form class="ic-tl-wait-form">
        <label class="ic-tl-wait-label">Wait before step (seconds)</label>
        <input type="number" class="ic-tl-wait-input" min="0" max="300" step="0.5" value="${esc(String(curSec))}" aria-label="Wait seconds">
        <div class="ic-tl-wait-chips">
          <button type="button" class="ic-btn-xs" data-wait-chip="0">0s</button>
          <button type="button" class="ic-btn-xs" data-wait-delta="1">+1s</button>
          <button type="button" class="ic-btn-xs" data-wait-delta="5">+5s</button>
          <button type="button" class="ic-btn-xs" data-wait-delta="10">+10s</button>
        </div>
        <div class="ic-tl-wait-actions">
          <button type="button" class="ic-btn-xs" data-wait-cancel>Cancel</button>
          <button type="submit" class="ic-pill ic-pill-run ic-btn-xs">Apply</button>
        </div>
      </form>
    `;
    document.body.appendChild(pop);
    const anchorRect = anchorEl?.getBoundingClientRect?.() || { left: 24, bottom: 80 };
    const popRect = pop.getBoundingClientRect();
    const pad = 8;
    const left = Math.max(pad, Math.min(anchorRect.left, window.innerWidth - popRect.width - pad));
    const top = Math.max(pad, Math.min(anchorRect.bottom + 6, window.innerHeight - popRect.height - pad));
    pop.style.left = `${left}px`;
    pop.style.top = `${top}px`;
    activeWaitPopover = pop;
    const input = pop.querySelector(".ic-tl-wait-input");
    input?.focus();
    input?.select();

    pop.addEventListener("click", (ev) => {
      const chip = ev.target.closest("[data-wait-chip]");
      if (chip && input) {
        input.value = String(Number(chip.dataset.waitChip || 0));
        input.focus();
        return;
      }
      const delta = ev.target.closest("[data-wait-delta]");
      if (delta && input) {
        const cur = Math.max(0, Number(input.value || 0) || 0);
        input.value = String(Math.min(300, Math.round((cur + Number(delta.dataset.waitDelta || 0)) * 10) / 10));
        input.focus();
        return;
      }
      if (ev.target.closest("[data-wait-cancel]")) {
        closeWaitEditPopover();
      }
    });
    pop.querySelector("form")?.addEventListener("submit", (ev) => {
      ev.preventDefault();
      const rawSec = Number(input?.value ?? 0);
      const ms = Math.max(0, Math.min(300000, Math.round((Number.isFinite(rawSec) ? rawSec : 0) * 1000)));
      closeWaitEditPopover();
      adjustNodeWaitMs(nodeId, ms, { absolute: true, pushUndo: true, notify: true });
    });
  };
  const closeContextMenu = ({ restoreFocus = false } = {}) => {
    if (activeContextMenu) {
      activeContextMenu.remove();
      activeContextMenu = null;
    }
    const target = contextMenuReturnFocus;
    contextMenuReturnFocus = null;
    if (restoreFocus && target?.isConnected && typeof target.focus === "function") {
      target.focus();
    }
  };

  const commitGroupRename = (groupId, rawValue, { render = true } = {}) => {
    if (!groupId || String(state.editingGroupId || "") !== groupId) return;
    const grp = (state.scenario.groups || []).find((g) => g.id === groupId);
    const trimmed = String(rawValue || "").trim();
    const prev = String(grp?.name || grp?.label || grp?.title || "");
    state.editingGroupId = "";
    if (grp && trimmed && trimmed !== prev) {
      snapshotHistory();
      grp.name = trimmed;
      playSound("ui", "group");
    }
    if (render) renderCanvas();
  };

  const cancelGroupRename = (groupId) => {
    if (groupId && String(state.editingGroupId || "") !== groupId) return;
    state.editingGroupId = "";
    renderCanvas();
  };

  const openOperatorNoteDialog = (node) => {
    const dlg = $("#aux-dialog");
    const body = $("#aux-dialog-body");
    const titleEl = $("#aux-dialog-title");
    if (!dlg || !body || !node) return;
    dlg.classList.remove("ic-dialog-wide", "ic-dialog-wide-bp", "ic-dialog-wide-exec", "ic-dialog-wide-runs");
    if (body.dataset) body.dataset.runInspector = "";
    if (titleEl) titleEl.textContent = "Log dismissed prompt / notification";
    const blockName = node.label || node.id;
    body.innerHTML = `
      <form id="op-note-form" class="ic-form">
        <p class="ic-muted">Step: <strong>${esc(blockName)}</strong></p>
        <label class="ic-field">
          <span>Prompt type</span>
          <select id="op-note-kind" name="prompt_kind">
            <option value="Notification">Notification</option>
            <option value="Permission prompt">Permission prompt</option>
            <option value="Onboarding / What's new">Onboarding / What's new</option>
            <option value="Default-app prompt">Default-app prompt</option>
            <option value="Session / Login prompt">Session / Login prompt</option>
            <option value="Other">Other</option>
          </select>
        </label>
        <label class="ic-field">
          <span>Prompt or notification shown</span>
          <input id="op-note-text" name="prompt_text" type="text" required maxlength="240" placeholder="e.g. Chrome notification prompt">
        </label>
        <label class="ic-field">
          <span>Action taken to clear it</span>
          <input id="op-note-action" name="action_taken" type="text" maxlength="240" value="Dismissed prompt on phone">
        </label>
        <p class="ic-muted">Saved as an operator-reported note (not independently observed by the runner).</p>
        <div id="op-note-error" class="ic-form-error" role="alert" hidden></div>
        <div class="ic-dialog-actions">
          <button type="button" id="op-note-cancel" class="ic-pill">Cancel</button>
          <button type="submit" id="op-note-submit" class="ic-pill ic-pill-run">Save note</button>
        </div>
      </form>
    `;
    if (!dlg.open) dlg.showModal();
    $("#op-note-text")?.focus();
    $("#op-note-cancel")?.addEventListener("click", () => dlg.close());
    $("#op-note-form")?.addEventListener("submit", (ev) => {
      ev.preventDefault();
      const promptKind = String($("#op-note-kind")?.value || "Notification").trim();
      const promptText = String($("#op-note-text")?.value || "").trim();
      const actionTaken = String($("#op-note-action")?.value || "").trim() || "Dismissed prompt on phone";
      const errEl = $("#op-note-error");
      if (!promptText) {
        if (errEl) {
          errEl.textContent = "Describe the prompt or notification that was shown.";
          errEl.hidden = false;
        }
        $("#op-note-text")?.focus();
        return;
      }
      const targetNode = (state.scenario.nodes || []).find((n) => n.id === node.id);
      if (!targetNode) {
        dlg.close();
        return;
      }
      const note = {
        id: "opn-" + Math.random().toString(36).slice(2, 10),
        recorded_utc: new Date().toISOString(),
        prompt_kind: promptKind,
        prompt_text: promptText,
        action_taken: actionTaken,
        operator_reported: true,
        independently_observed: false,
      };
      snapshotHistory();
      if (!Array.isArray(targetNode.operator_notes)) targetNode.operator_notes = [];
      targetNode.operator_notes.push(note);
      dlg.close();
      renderCanvas();
      playSound("ui", "note_logged");
      toast("Saved operator-reported note.");

      const runId = String(state.activeRunId || state.lastRunId || "");
      if (/^srun-[0-9a-f]{12}$/.test(runId) &&
          Boolean(state.scenario?.id) &&
          state.activeRun?.id === runId &&
          state.activeRun?.scenario_id === state.scenario.id) {
        api(`scenario-runs/${encodeURIComponent(runId)}/operator-note`, {
          node_id: targetNode.id,
          prompt_kind: note.prompt_kind,
          prompt_text: note.prompt_text,
          action_taken: note.action_taken,
        }).then((saved) => {
          if (saved && typeof saved === "object") {
            if (saved.id) note.id = saved.id;
            if (saved.recorded_utc) note.recorded_utc = saved.recorded_utc;
          }
        }).catch((err) => {
          console.warn("Could not save operator note on run", runId, err);
          toast("Note saved on plan (run record did not accept it).", true);
        });
      }
    });
  };

  const openNodeContextMenu = (nodeId, clientX, clientY, nodeEl) => {
    closeContextMenu();
    const node = (state.scenario.nodes || []).find((n) => n.id === nodeId);
    if (!node) return;
    const editable = !isMatchingRunOverlayActive();
    contextMenuReturnFocus = (document.activeElement && document.activeElement !== document.body && document.activeElement.isConnected)
      ? document.activeElement
      : (nodeEl || null);
    const menu = document.createElement("div");
    menu.className = "ic-context-menu";
    menu.setAttribute("role", "menu");
    menu.setAttribute("aria-label", "Block actions");
    menu.innerHTML =
      `<button type="button" role="menuitem" data-ctx-action="dismiss-note">Log dismissed prompt / notification…</button>` +
      `<button type="button" role="menuitem" data-ctx-action="edit">Edit block</button>` +
      (editable
        ? `<button type="button" role="menuitem" data-ctx-action="dup">Duplicate</button>` +
          `<button type="button" role="menuitem" data-ctx-action="del">Delete</button>`
        : "");
    menu.style.left = `${clientX}px`;
    menu.style.top = `${clientY}px`;
    document.body.appendChild(menu);
    const rect = menu.getBoundingClientRect();
    const pad = 8;
    const left = Math.max(pad, Math.min(clientX, window.innerWidth - rect.width - pad));
    const top = Math.max(pad, Math.min(clientY, window.innerHeight - rect.height - pad));
    menu.style.left = `${left}px`;
    menu.style.top = `${top}px`;
    activeContextMenu = menu;

    menu.addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-ctx-action]");
      if (!btn) return;
      ev.stopPropagation();
      const action = btn.dataset.ctxAction;
      closeContextMenu();
      if (action === "dismiss-note") {
        openOperatorNoteDialog(node);
      } else if (action === "edit") {
        if (isMatchingRunOverlayActive() && state.activeRun?.nodes?.[node.id]) {
          openExecNodePopover(node.id, nodeEl || $(`.ic-node[data-node-id="${CSS.escape(node.id)}"]`));
        } else {
          void openNodeConfig(node.id);
        }
      } else if (action === "dup") {
        if (guardMatchingRunOverlayEdit("duplicate block")) return;
        snapshotHistory();
        const copy = structuredClone(node);
        copy.id = "n-" + Math.random().toString(36).slice(2, 8);
        delete copy.operator_notes;
        copy.x += 36;
        copy.y += 36;
        state.scenario.nodes.push(copy);
        state.selectedNodes = new Set([copy.id]);
        state.selectedEdgeId = "";
        renderCanvas();
        void validateCurrentScenario(true);
        void refreshNextCompat();
      } else if (action === "del") {
        if (guardMatchingRunOverlayEdit("delete block")) return;
        if (isNodeLockedById(node.id)) {
          toast(LOCKED_TRACK_TOAST);
          return;
        }
        snapshotHistory();
        closePopovers();
        closeNodeCard();
        state.scenario.nodes = state.scenario.nodes.filter((n) => n.id !== node.id);
        state.scenario.edges = state.scenario.edges.filter((edge) => edge.from !== node.id && edge.to !== node.id);
        if (Array.isArray(state.scenario.groups)) {
          state.scenario.groups = state.scenario.groups
            .map((g) => ({ ...g, node_ids: (g.node_ids || []).filter((id) => id !== node.id) }))
            .filter((g) => g.node_ids.length > 0);
          if (state.editingGroupId && !state.scenario.groups.some((g) => g.id === state.editingGroupId)) {
            state.editingGroupId = "";
          }
        }
        state.selectedNodes.delete(node.id);
        if (state.selectedEdgeId && !state.scenario.edges.some((edge) => edge.id === state.selectedEdgeId)) {
          state.selectedEdgeId = "";
        }
        renderCanvas();
        void validateCurrentScenario(true);
        void refreshNextCompat();
      }
    });
  };

  // Capture-phase timeline NLE and long-run prompt controls so clicks never bubble into openNodeConfig.
  vp.addEventListener("click", (event) => {
    const lrLog = event.target.closest("[data-long-run-log]");
    if (lrLog) {
      event.preventDefault();
      event.stopPropagation();
      const targetNode = (state.scenario.nodes || []).find((n) => n.id === lrLog.dataset.longRunLog);
      if (lrLog.dataset.longRunKey) dismissLongRunPrompt(lrLog.dataset.longRunKey);
      lrLog.closest(".ic-long-run-float")?.remove();
      if (targetNode) openOperatorNoteDialog(targetNode);
      return;
    }
    const lrStop = event.target.closest("[data-long-run-stop]");
    if (lrStop) {
      event.preventDefault();
      event.stopPropagation();
      $("#cancel-btn")?.click();
      return;
    }
    const lrDismiss = event.target.closest("[data-long-run-dismiss]");
    if (lrDismiss) {
      event.preventDefault();
      event.stopPropagation();
      dismissLongRunPrompt(lrDismiss.dataset.longRunDismiss);
      lrDismiss.closest(".ic-long-run-float")?.remove();
      playSound?.("ui", "modal_close");
      return;
    }
    const lrReopen = event.target.closest("[data-long-run-reopen]");
    if (lrReopen) {
      event.preventDefault();
      event.stopPropagation();
      reopenLongRunPrompt(lrReopen.dataset.longRunReopen);
      renderCanvas();
      return;
    }
    const bpExpandToggle = event.target.closest("#toggle-proj-bp-expand");
    if (bpExpandToggle) {
      event.preventDefault();
      event.stopPropagation();
      state.expandBlueprintsInProjection = state.expandBlueprintsInProjection === false;
      renderCanvas();
      $("#toggle-proj-bp-expand")?.focus?.({ preventScroll: true });
      return;
    }
    const lockBtn = event.target.closest("[data-lane-lock]");
    if (lockBtn) {
      event.preventDefault();
      event.stopPropagation();
      toggleTrackControl(lockBtn.dataset.laneLock, "locked");
      return;
    }
    const muteBtn = event.target.closest("[data-lane-mute]");
    if (muteBtn) {
      event.preventDefault();
      event.stopPropagation();
      toggleTrackControl(muteBtn.dataset.laneMute, "muted");
      return;
    }
    const rippleToggle = event.target.closest("[data-ripple-toggle]");
    if (rippleToggle) {
      event.preventDefault();
      event.stopPropagation();
      toggleTimelineRippleMode();
      return;
    }
    const rippleDel = event.target.closest("[data-ripple-delete]");
    if (rippleDel) {
      event.preventDefault();
      event.stopPropagation();
      rippleDeleteNodes([rippleDel.dataset.rippleDelete]);
      return;
    }
    const waitEditBtn = event.target.closest("[data-edit-wait]");
    if (waitEditBtn) {
      event.preventDefault();
      event.stopPropagation();
      openWaitEditPopover(waitEditBtn.dataset.editWait, waitEditBtn);
      return;
    }
    if (event.target.closest("[data-retime-wait]")) {
      event.preventDefault();
      event.stopPropagation();
      return;
    }
    const addLaneBtn = event.target.closest("[data-add-lane-step]");
    if (addLaneBtn && getTrackControl(addLaneBtn.dataset.addLaneStep)?.locked) {
      event.preventDefault();
      event.stopPropagation();
      toast(LOCKED_TRACK_TOAST);
      return;
    }
    const chainBtn = event.target.closest("[data-chain-next-from]");
    if (chainBtn && getTrackControl(chainBtn.dataset.chainNextPhone)?.locked) {
      event.preventDefault();
      event.stopPropagation();
      toast(LOCKED_TRACK_TOAST);
    }
  }, true);

  // Capture-phase trim handle pointer drag (left-edge wait-delay trim).
  vp.addEventListener("pointerdown", (e) => {
    const trim = e.target.closest("[data-retime-wait]");
    if (!trim || e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    closeWaitEditPopover();
    closeContextMenu();
    const nodeId = trim.dataset.retimeWait;
    if (guardMatchingRunOverlayEdit("adjust step wait delay")) return;
    const node = (state.scenario.nodes || []).find((n) => n.id === nodeId);
    if (!node) return;
    if (isNodeLocked(node)) {
      toast(LOCKED_TRACK_TOAST);
      return;
    }
    const origMs = Math.max(0, Number(node.timing?.delay_before_ms || 0) || 0);
    const badgeEl = document.createElement("div");
    badgeEl.className = "ic-tl-wait-float";
    badgeEl.setAttribute("role", "status");
    badgeEl.setAttribute("aria-live", "polite");
    badgeEl.textContent = origMs > 0 ? `+${formatWaitSeconds(origMs)} wait` : "0s wait";
    badgeEl.style.left = `${Math.max(8, Math.min(e.clientX + 12, window.innerWidth - 140))}px`;
    badgeEl.style.top = `${Math.max(8, e.clientY - 30)}px`;
    document.body.appendChild(badgeEl);
    trim.classList.add("is-trimming");
    try { trim.setPointerCapture?.(e.pointerId); } catch { /* ignore */ }
    trimDrag = { nodeId, startX: e.clientX, origMs, nextMs: origMs, badgeEl, handleEl: trim };
  }, true);

  const activateBlueprintCardControl = (target, { restoreFocus = false } = {}) => {
    const bpToggle = target.closest("[data-bp-toggle]");
    if (bpToggle) {
      const nid = bpToggle.dataset.bpToggle;
      toggleBlueprintExpanded(nid);
      if (restoreFocus) {
        $(`[data-bp-toggle="${CSS.escape(nid)}"]`)?.focus({ preventScroll: true });
      }
      return true;
    }
    const bpRepPick = target.closest("[data-bp-rep-pick]");
    if (bpRepPick) {
      const nid = bpRepPick.dataset.bpRepPick;
      const rep = Number(bpRepPick.dataset.bpRep || 1);
      state.bpActiveRep = {
        ...(state.bpActiveRep || {}),
        [nid]: rep,
      };
      renderCanvas();
      if (restoreFocus) {
        $(`[data-bp-rep-pick="${CSS.escape(nid)}"][data-bp-rep="${rep}"]`)?.focus({ preventScroll: true });
      }
      return true;
    }
    const bpUpgrade = target.closest("[data-bp-upgrade]");
    if (bpUpgrade) {
      if (guardMatchingRunOverlayEdit("upgrade blueprint")) return true;
      void openBlueprintDiffModal(bpUpgrade.dataset.bpUpgrade);
      return true;
    }
    const bpStepFix = target.closest("[data-fix-bp-step]");
    if (bpStepFix) {
      if (guardMatchingRunOverlayEdit("modify blueprint step")) return true;
      try {
        const fx = JSON.parse(bpStepFix.dataset.fixBpStep || "{}");
        if (fx?.kind) void applyFix(fx);
      } catch { /* ignore */ }
      return true;
    }
    return false;
  };

  const cycleEdgeBadge = (badgeBtn, { restoreFocus = false } = {}) => {
    if (guardMatchingRunOverlayEdit("change edge condition")) return;
    const edge = state.scenario.edges.find((x) => x.id === badgeBtn.dataset.edgeBadge);
    if (!edge) return;
    if (isNodeLockedById(edge.from) || isNodeLockedById(edge.to)) {
      toast(LOCKED_TRACK_TOAST);
      return;
    }
    snapshotHistory();
    const order = ["always", "on_success", "on_failure"];
    edge.condition = order[(order.indexOf(edge.condition || "always") + 1) % order.length];
    state.selectedEdgeId = edge.id;
    renderCanvas();
    if (restoreFocus) {
      $(`[data-edge-badge="${CSS.escape(edge.id)}"]`)?.focus({ preventScroll: true });
    }
    void validateCurrentScenario(true);
    void refreshNextCompat();
  };

  vp.addEventListener("click", event => {
    if (event.detail === 0) {
      const badgeBtn = event.target.closest("[data-edge-badge]");
      if (badgeBtn) {
        event.stopPropagation();
        event.preventDefault();
        cycleEdgeBadge(badgeBtn, { restoreFocus: true });
        return;
      }
      if (activateBlueprintCardControl(event.target, { restoreFocus: true })) {
        event.stopPropagation();
        event.preventDefault();
        return;
      }
    }
    const devLinkBtn = event.target.closest("[data-open-device-manager]");
    if (devLinkBtn) {
      event.stopPropagation();
      event.preventDefault();
      const deviceId = String(devLinkBtn.dataset.openDeviceManager || "").trim();
      if (deviceId) onOpenDeviceManager({ deviceId });
      return;
    }
    const assignLaneBtn = event.target.closest("[data-assign-lane-name]");
    if (assignLaneBtn) {
      event.stopPropagation();
      event.preventDefault();
      const laneId = String(assignLaneBtn.dataset.assignLaneName || "").trim();
      const isRegistered = assignLaneBtn.dataset.laneRegistered === "1"
        || Boolean(laneId && (state.devices || []).some((d) => d.id === laneId));
      if (isRegistered && laneId) {
        onOpenDeviceManager({ deviceId: laneId });
        return;
      }
      const roleKey = laneId.startsWith("role:") ? laneId.slice(5) : "";
      const laneNode = (state.scenario.nodes || []).find((n) => (
        n.device_id === laneId
        || (roleKey && n.device_role_id === roleKey)
        || Object.values(n.blueprint?.role_bindings || {}).includes(laneId)
      ));
      if (laneNode && typeof openQuickDevicePicker === "function") {
        openQuickDevicePicker(laneNode.id, assignLaneBtn);
      } else {
        onOpenDeviceManager({});
      }
      return;
    }
    const renameBtn = event.target.closest("[data-rename-group]");
    if (renameBtn) {
      event.stopPropagation();
      event.preventDefault();
      if (guardMatchingRunOverlayEdit("rename group")) return;
      const groupId = renameBtn.dataset.renameGroup || "";
      if (!groupId) return;
      state.editingGroupId = groupId;
      renderCanvas();
      const input = $(`.ic-group-title-input[data-group-title-input="${CSS.escape(groupId)}"]`);
      input?.focus();
      input?.select();
      return;
    }
    const button = event.target.closest("[data-assign-blueprint-role]");
    if (button) {
      event.stopPropagation();
      event.preventDefault();
      if (guardMatchingRunOverlayEdit("assign a blueprint role")) return;
      const nodeId = button.dataset.bpNodeId || button.closest("[data-node-id]")?.dataset.nodeId;
      if (nodeId && isNodeLockedById(nodeId)) {
        toast(LOCKED_TRACK_TOAST);
        return;
      }
      if (nodeId) openQuickDevicePicker(nodeId, button, { bpRoleId: button.dataset.assignBlueprintRole });
      return;
    }
    const quickBtn = event.target.closest("button[data-quick-device]");
    if (quickBtn) {
      event.stopPropagation();
      event.preventDefault();
      // Pointer single-clicks open on pointerup (so dragging from the pill still works);
      // detail === 0 handles keyboard Enter/Space and programmatic clicks.
      if (event.detail !== 0) return;
      if (guardMatchingRunOverlayEdit("change device assignment")) return;
      if (quickBtn.dataset.quickDevice && isNodeLockedById(quickBtn.dataset.quickDevice)) {
        toast(LOCKED_TRACK_TOAST);
        return;
      }
      if (quickBtn.dataset.quickDevice) openQuickDevicePicker(quickBtn.dataset.quickDevice, quickBtn);
    }
  });
  const dropLane = event => event.target.closest("section[data-phone-lane]");
  const clearLaneHighlights = () => {
    $$(".ic-phone-lane.is-drop-target, .ic-phone-lane.is-lane-drop-target").forEach(lane => {
      lane.classList.remove("is-drop-target", "is-lane-drop-target");
    });
    $$(".ic-timeline-cell.is-retime-target, .ic-timeline-cell.is-lane-drop-target").forEach(cell => {
      cell.classList.remove("is-retime-target", "is-lane-drop-target");
    });
  };
  const assignUnassignedNodeToLane = (nodeId, targetDeviceId, targetStageCol) => {
    if (!nodeId || !targetDeviceId) return false;
    if (guardMatchingRunOverlayEdit("assign step to phone lane")) return false;
    const node = (state.scenario.nodes || []).find((n) => n.id === nodeId);
    if (!node) return false;
    if (isNodeLocked(node) || getTrackControl(targetDeviceId)?.locked) {
      toast(LOCKED_TRACK_TOAST);
      return false;
    }
    if (targetStageCol !== null && Number.isFinite(targetStageCol)) {
      const moved = retimeTimelineNode(nodeId, targetDeviceId, targetStageCol);
      if (moved) return true;
    }
    snapshotHistory();
    if (node.kind === "blueprint") {
      node.blueprint = node.blueprint || {};
      node.blueprint.role_bindings = node.blueprint.role_bindings || {};
      const firstRoleId = node.blueprint.pinned_snapshot?.roles?.[0]?.id || Object.keys(node.blueprint.role_bindings)[0] || "";
      if (firstRoleId) {
        node.blueprint.role_bindings[firstRoleId] = targetDeviceId;
        if (node.blueprint.scenario_role_ids) {
          delete node.blueprint.scenario_role_ids[firstRoleId];
        }
      }
      node.device_id = targetDeviceId;
    } else {
      delete node.device_role_id;
      node.device_id = targetDeviceId;
    }
    playSound("ui", "phone_pick");
    renderCanvas();
    void validateCurrentScenario(true);
    void refreshNextCompat();
    toast(`Assigned "${node.label}" to phone lane.`);
    return true;
  };
  vp.addEventListener("dragstart", (e) => {
    if (e.target.closest?.("[data-retime-wait]")) {
      e.preventDefault();
      return;
    }
    const unassignedCard = e.target.closest?.("[data-unassigned-drag-id]");
    if (unassignedCard) {
      const nid = unassignedCard.dataset.unassignedDragId || "";
      if (!nid) return;
      if (isNodeLockedById(nid)) {
        e.preventDefault();
        toast(LOCKED_TRACK_TOAST);
        return;
      }
      if (isMatchingRunOverlayActive()) {
        e.preventDefault();
        guardMatchingRunOverlayEdit("assign step to phone lane");
        return;
      }
      pointerState.draggingUnassignedNodeId = nid;
      e.dataTransfer.setData("application/x-puma-unassigned-node", nid);
      e.dataTransfer.setData("text/plain", nid);
      e.dataTransfer.effectAllowed = "move";
      unassignedCard.classList.add("is-dragging-timeline");
      return;
    }
    const card = e.target.closest?.("[data-timeline-node-id]");
    if (!card) return;
    const nid = card.dataset.timelineNodeId || "";
    if (!nid) return;
    if (isNodeLockedById(nid)) {
      e.preventDefault();
      toast(LOCKED_TRACK_TOAST);
      return;
    }
    if (isMatchingRunOverlayActive()) {
      e.preventDefault();
      guardMatchingRunOverlayEdit("retime timeline step");
      return;
    }
    pointerState.draggingTimelineNodeId = nid;
    e.dataTransfer.setData("application/x-puma-timeline-node", nid);
    e.dataTransfer.effectAllowed = "move";
    card.classList.add("is-dragging-timeline");
  });
  vp.addEventListener("dragend", () => {
    pointerState.draggingTimelineNodeId = "";
    pointerState.draggingUnassignedNodeId = "";
    clearLaneHighlights();
    $$(".is-dragging-timeline").forEach(el => el.classList.remove("is-dragging-timeline"));
  });
  vp.addEventListener("dragover", (e) => {
    const isUnassignedDrag = e.dataTransfer.types.includes("application/x-puma-unassigned-node") || Boolean(pointerState.draggingUnassignedNodeId);
    if (isUnassignedDrag) {
      e.preventDefault();
      clearLaneHighlights();
      const lane = dropLane(e);
      const cell = e.target.closest?.("[data-phone-lane][data-stage-col]");
      const targetDeviceId = cell?.dataset.phoneLane || lane?.dataset.phoneLane || "";
      if (!targetDeviceId || getTrackControl(targetDeviceId)?.locked) {
        e.dataTransfer.dropEffect = "none";
        return;
      }
      lane?.classList.add("is-lane-drop-target", "is-drop-target");
      cell?.classList.add("is-lane-drop-target", "is-retime-target");
      e.dataTransfer.dropEffect = "move";
      return;
    }
    const isTimelineDrag = e.dataTransfer.types.includes("application/x-puma-timeline-node");
    if (isTimelineDrag) {
      e.preventDefault();
      clearLaneHighlights();
      const lane = dropLane(e);
      const cell = e.target.closest?.("[data-phone-lane][data-stage-col]");
      if (!cell || getTrackControl(cell.dataset.phoneLane)?.locked) {
        e.dataTransfer.dropEffect = "none";
        return;
      }
      lane?.classList.add("is-lane-drop-target");
      cell.classList.add("is-lane-drop-target", "is-retime-target");
      e.dataTransfer.dropEffect = "move";
      return;
    }
    const isActionDrag = e.dataTransfer.types.includes("application/x-puma-action");
    const isBpDrag = e.dataTransfer.types.includes("application/x-puma-blueprint");
    if (e.dataTransfer.types.includes("Files")) { e.preventDefault(); return; }
    if (!isActionDrag && !isBpDrag) return;
    e.preventDefault();
    const hint = $("#snap-hint");
    pointerState.snapTarget = null;
    for (const el of $$(".ic-node")) el.classList.remove("ic-snap-ready", "ic-snap-blocked");
    if (lanePlacementView()) {
      lastSnapHoverNodeId = "";
      hint.hidden = true;
      const lane = dropLane(e);
      clearLaneHighlights();
      if (lane && getTrackControl(lane.dataset.phoneLane)?.locked) {
        e.dataTransfer.dropEffect = "none";
        return;
      }
      lane?.classList.add("is-drop-target", "is-lane-drop-target");
      e.dataTransfer.dropEffect = lane ? "copy" : "none";
      return;
    }
    if (pointerState.draggingInventory && state.selectedNodes.size === 1) {
      const selId = Array.from(state.selectedNodes)[0];
      const sel = state.scenario.nodes.find((n) => n.id === selId);
      if (sel) {
        const pt = screenToCanvas(e.clientX, e.clientY);
        const nearSel = pt.x >= sel.x + 50 && pt.x <= sel.x + 440 && Math.abs(pt.y - (sel.y + 24)) <= 115;
        if (nearSel) {
          const compat = pointerState.draggingInventory.kind === "blueprint"
            ? state.bpNextCompat?.blueprints?.[pointerState.draggingInventory.bpId]
            : state.nextCompat?.apps?.[pointerState.draggingInventory.appId]?.[pointerState.draggingInventory.actionId];
          const blocked = compat?.status === "incompatible";
          const xOffset = sel.kind === "blueprint" ? 280 : 240;
          const yTaken = state.scenario.nodes.some((n) => n.id !== sel.id && Math.abs(n.x - (sel.x + xOffset)) < 120 && Math.abs(n.y - sel.y) < 60);
          pointerState.snapTarget = {
            nodeId: sel.id,
            blocked,
            x: sel.x + xOffset,
            y: yTaken ? sel.y + 92 : sel.y,
            reason: compat?.reason || (blocked ? "Incompatible direct successor." : `Snap & connect after ${sel.label}`),
          };
          if (blocked) {
            lastSnapHoverNodeId = "";
          } else if (lastSnapHoverNodeId !== sel.id) {
            lastSnapHoverNodeId = sel.id;
            playSound("flow", "snap_hover");
          }
          const selEl = $(`.ic-node[data-node-id="${CSS.escape(sel.id)}"]`);
          selEl?.classList.add(blocked ? "ic-snap-blocked" : "ic-snap-ready");
          hint.textContent = blocked ? `Cannot connect: ${compat.reason}` : `Snap & connect after ${sel.label}`;
          hint.classList.toggle("ic-snap-hint-blocked", blocked);
          hint.style.left = `${e.clientX + 14}px`;
          hint.style.top = `${e.clientY + 14}px`;
          hint.hidden = false;
          if (blocked) e.dataTransfer.dropEffect = "none";
          return;
        }
      }
    }
    lastSnapHoverNodeId = "";
    hint.hidden = true;
  });
  vp.addEventListener("dragleave", (e) => {
    if (lanePlacementView()) {
      if (!(e.relatedTarget instanceof Node) || !dropLane(e)?.contains(e.relatedTarget)) clearLaneHighlights();
      return;
    }
    if (e.target === vp) {
      lastSnapHoverNodeId = "";
      pointerState.snapTarget = null;
      $("#snap-hint").hidden = true;
      for (const el of $$(".ic-node")) el.classList.remove("ic-snap-ready", "ic-snap-blocked");
    }
  });
  vp.addEventListener("drop", (e) => {
    if (e.dataTransfer.types.includes("Files")) {
      e.preventDefault();
      const files = Array.from(e.dataTransfer.files || []);
      if (files.length === 1 && /\.portable\.json$/i.test(files[0].name)) {
        if (!guardMatchingRunOverlayEdit("review a portable plan")) showPortableImport(files[0]);
      } else {
        toast("No file was opened. Drop one .portable.json plan, use the Blueprints tab, or Load to check a run ZIP.");
      }
      return;
    }
    const unassignedNodeId = e.dataTransfer.getData("application/x-puma-unassigned-node") || pointerState.draggingUnassignedNodeId || "";
    if (unassignedNodeId) {
      e.preventDefault();
      clearLaneHighlights();
      $$(".is-dragging-timeline").forEach(el => el.classList.remove("is-dragging-timeline"));
      pointerState.draggingUnassignedNodeId = "";
      const lane = dropLane(e);
      const cell = e.target.closest?.("[data-phone-lane][data-stage-col]");
      const targetDeviceId = cell?.dataset.phoneLane || lane?.dataset.phoneLane || "";
      if (!targetDeviceId) return;
      const targetStageCol = cell ? Number(cell.dataset.stageCol) : null;
      assignUnassignedNodeToLane(unassignedNodeId, targetDeviceId, targetStageCol);
      return;
    }
    const timelineNodeId = e.dataTransfer.getData("application/x-puma-timeline-node") || pointerState.draggingTimelineNodeId || "";
    if (timelineNodeId) {
      e.preventDefault();
      clearLaneHighlights();
      $$(".is-dragging-timeline").forEach(el => el.classList.remove("is-dragging-timeline"));
      pointerState.draggingTimelineNodeId = "";
      if (guardMatchingRunOverlayEdit("retime timeline step")) return;
      const cell = e.target.closest?.("[data-phone-lane][data-stage-col]");
      if (!cell) return;
      retimeTimelineNode(timelineNodeId, cell.dataset.phoneLane, Number(cell.dataset.stageCol));
      return;
    }
    const rawAct = e.dataTransfer.getData("application/x-puma-action");
    const rawBp = e.dataTransfer.getData("application/x-puma-blueprint");
    lastSnapHoverNodeId = "";
    $("#snap-hint").hidden = true;
    clearLaneHighlights();
    for (const el of $$(".ic-node")) el.classList.remove("ic-snap-ready", "ic-snap-blocked");
    if (!rawAct && !rawBp) return;
    e.preventDefault();
    if (guardMatchingRunOverlayEdit("drop new items onto the canvas")) {
      pointerState.snapTarget = null;
      pointerState.draggingInventory = null;
      return;
    }
    const snap = pointerState.snapTarget;
    pointerState.snapTarget = null;
    pointerState.draggingInventory = null;
    if (lanePlacementView()) {
      const lane = dropLane(e);
      if (!lane) {
        toast("Drop this inside a named phone lane.");
        return;
      }
      const laneId = lane.dataset.phoneLane;
      if (getTrackControl(laneId)?.locked) {
        toast(LOCKED_TRACK_TOAST);
        return;
      }
      let item;
      try {
        item = rawBp ? { ...JSON.parse(rawBp), kind: "blueprint" } : { ...JSON.parse(rawAct), kind: "action" };
      } catch {
        toast("That item could not be added.");
        return;
      }
      const stageCell = e.target.closest("[data-stage-col]");
      let connectFromId = state.phoneLaneChainFrom || "";
      if (!connectFromId && stageCell) {
        const dropCol = Number(stageCell.dataset.stageCol);
        const seq = computePlanSequence(state.scenario.nodes || [], state.scenario.edges || [], null, (n) =>
          n.kind === "blueprint"
            ? [...new Set(Object.values(n.blueprint?.role_bindings || {}).filter(Boolean))]
            : [...new Set([n.device_id, n.target_device_id].filter(Boolean))]
        );
        const priorOnPhone = seq.orderedNodes.filter((n) => {
          const info = seq.byNode[n.id];
          return info && info.phones.includes(laneId) && info.stageIndex < dropCol;
        });
        if (priorOnPhone.length) connectFromId = priorOnPhone[priorOnPhone.length - 1].id;
      }
      const point = screenToCanvas(e.clientX - 86, e.clientY - 24);
      placePhoneLaneItem(laneId, item, { point, connectFromId });
      return;
    }
    if (snap?.blocked) {
      toast(snap.reason || "Cannot connect incompatible direct successor.", true);
      return;
    }
    const pt = screenToCanvas(e.clientX, e.clientY);
    if (rawBp) {
      const { bpId } = JSON.parse(rawBp);
      const bp = (state.blueprints || []).find((b) => b.id === bpId);
      if (snap && !snap.blocked) settlePointerDrop(spawnBlueprintNode(bp, snap.x, snap.y, snap.nodeId));
      else settlePointerDrop(spawnBlueprintNode(bp, pt.x - 110, pt.y - 24));
      return;
    }
    const { appId, actionId } = JSON.parse(rawAct);
    if (snap && !snap.blocked) {
      settlePointerDrop(spawnActionNode(appId, actionId, snap.x, snap.y, snap.nodeId));
      return;
    }
    settlePointerDrop(spawnActionNode(appId, actionId, pt.x - 75, pt.y - 20));
  });

  vp.addEventListener("keydown", (e) => {
    const fixRow = e.target.closest("[data-fix-bp-step]");
    if (fixRow && (e.key === "Enter" || e.key === " ")) {
      e.preventDefault();
      e.stopPropagation();
      if (!e.repeat) activateBlueprintCardControl(fixRow);
      return;
    }
    const input = e.target.closest(".ic-group-title-input[data-group-title-input]");
    if (!input) return;
    e.stopPropagation();
    const groupId = input.dataset.groupTitleInput || "";
    if (e.key === "Enter") {
      e.preventDefault();
      commitGroupRename(groupId, input.value);
    } else if (e.key === "Escape") {
      e.preventDefault();
      cancelGroupRename(groupId);
    }
  });
  vp.addEventListener("focusout", (e) => {
    const input = e.target.closest?.(".ic-group-title-input[data-group-title-input]");
    if (!input) return;
    const movingToRenameBtn = Boolean(e.relatedTarget?.closest?.("[data-rename-group]"));
    commitGroupRename(input.dataset.groupTitleInput || "", input.value, { render: !movingToRenameBtn });
  });

  const nodesContainer = $("#canvas-nodes") || $("#node-layer");
  nodesContainer?.addEventListener("contextmenu", (e) => {
    if (e.target.closest("input, textarea, select, [contenteditable='true']")) return;
    const nodeEl = e.target.closest(".ic-node[data-node-id]");
    if (!nodeEl) return;
    if (isMatchingRunOverlayActive() && state.activeRun?.nodes) {
      const nid = nodeEl.dataset.nodeId || "";
      const hasExecEntry = Boolean(
        nid && (
          Object.prototype.hasOwnProperty.call(state.activeRun.nodes, nid)
          || Object.keys(state.activeRun.nodes).some((k) => k.startsWith(`${nid}__`))
        ),
      );
      if (hasExecEntry) return;
    }
    e.preventDefault();
    e.stopPropagation();
    openNodeContextMenu(nodeEl.dataset.nodeId, e.clientX, e.clientY, nodeEl);
  });

  document.addEventListener("pointerdown", (e) => {
    if (activeContextMenu && !e.target.closest?.(".ic-context-menu")) {
      closeContextMenu();
    }
    if (activeWaitPopover && !e.target.closest?.(".ic-tl-wait-pop")) {
      closeWaitEditPopover();
    }
  }, true);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && activeWaitPopover) {
      closeWaitEditPopover();
      return;
    }
    if (e.key === "Escape" && activeContextMenu) {
      closeContextMenu({ restoreFocus: true });
    }
  });
  vp.addEventListener("scroll", () => {
    closeContextMenu();
    closeWaitEditPopover();
  }, true);

  // Canvas Pointer Interactions (Pan, Node Drag, Port Wire, Marquee Select, Quick Device Swap)
  vp.addEventListener("pointerdown", (e) => {
    if (e.target.closest("[data-open-device-manager], [data-assign-lane-name], .ic-lane-assign-name, .ic-phone-lane-device-link, .ic-canvas-swimlane-device-link, [data-assign-blueprint-role], [data-rename-group], .ic-group-title-btn, .ic-group-title-input, .ic-long-run-float, [data-long-run-reopen], .ic-minimap")) return;
    if (e.target.closest(".ic-top-controls, .ic-run-overlay, .ic-exec-popover, .ic-sound-wrap, .ic-bottom-controls, .ic-popover, .ic-suggestion-bar, .ic-test-stepper, .ic-rec-panel, .ic-plan-projection, .ic-minimap")) {
      return;
    }
    closeContextMenu();
    closePopovers();
    if (!$("#node-card")?.hidden && isNodeCardDirty()) {
      requestCloseNodeCard();
      return;
    }
    closeNodeCard();

    const outPort = e.target.closest(".ic-port-out");
    if (outPort) {
      if (guardMatchingRunOverlayEdit("connect nodes")) return;
      const pt = screenToCanvas(e.clientX, e.clientY);
      pointerState.dragMode = "wire";
      pointerState.wireTemp = { fromNode: outPort.dataset.node, toX: pt.x, toY: pt.y };
      vp.classList.add("ic-wiring");
      return;
    }

    if (activateBlueprintCardControl(e.target)) return;

    const nodeEl = e.target.closest(".ic-node");
    if (nodeEl) {
      const nid = nodeEl.dataset.nodeId;
      const quickDev = e.target.closest("[data-quick-device]");
      const fixBtn = e.target.closest("[data-fix-node]");
      const execBtn = e.target.closest("[data-inspect-exec-node]");
      const missingBtn = e.target.closest("[data-missing-node]");
      if (e.shiftKey) {
        if (state.selectedNodes.has(nid)) state.selectedNodes.delete(nid);
        else state.selectedNodes.add(nid);
      } else if (!state.selectedNodes.has(nid)) {
        state.selectedNodes = new Set([nid]);
      }
      state.selectedEdgeId = "";
      for (const el of $$(".ic-node")) {
        el.classList.toggle("ic-selected", state.selectedNodes.has(el.dataset.nodeId));
      }
      renderRunModeControl();
      void refreshNextCompat();
      const startPt = screenToCanvas(e.clientX, e.clientY);
      const origins = Object.fromEntries(
        Array.from(state.selectedNodes).map((id) => {
          const n = state.scenario.nodes.find((x) => x.id === id);
          return [id, { x: n.x, y: n.y }];
        })
      );
      pointerState.dragMode = {
        type: "nodes",
        startPt,
        origins,
        snapshotted: false,
        quickDeviceId: quickDev?.dataset.quickDevice || "",
        fixNodeId: fixBtn?.dataset.fixNode || "",
        execInspectNodeId: execBtn?.dataset.inspectExecNode || "",
        execAnchorEl: execBtn || null,
        missingNodeId: missingBtn?.dataset.missingNode || "",
        missingField: missingBtn?.dataset.missingField || "",
      };
      return;
    }

    const edgeEl = e.target.closest(".ic-edge-path");
    if (edgeEl) {
      state.selectedEdgeId = edgeEl.dataset.edgeId;
      state.selectedNodes.clear();
      state.nextCompat = null;
      renderInventory();
      renderCanvas();
      return;
    }

    const badgeBtn = e.target.closest("[data-edge-badge]");
    if (badgeBtn) {
      cycleEdgeBadge(badgeBtn);
      return;
    }

    // Empty canvas: Shift = Marquee select, else Pan
    state.selectedEdgeId = "";
    if (!e.shiftKey) state.selectedNodes.clear();
    if (e.shiftKey) {
      pointerState.dragMode = { type: "marquee", startX: e.clientX, startY: e.clientY };
    } else {
      pointerState.dragMode = { type: "pan", startX: e.clientX, startY: e.clientY, origPanX: state.panX, origPanY: state.panY };
      vp.classList.add("ic-panning");
    }
    state.nextCompat = null;
    renderInventory();
    renderCanvas();
  });

  window.addEventListener("pointermove", (e) => {
    if (trimDrag) {
      const dx = e.clientX - trimDrag.startX;
      const stepMs = e.shiftKey ? 5000 : 1000;
      const steps = Math.round(dx / 16);
      const nextMs = Math.max(0, Math.min(300000, trimDrag.origMs + steps * stepMs));
      trimDrag.nextMs = nextMs;
      trimDrag.badgeEl.textContent = `${nextMs > 0 ? `+${formatWaitSeconds(nextMs)} wait` : "0s wait"}${e.shiftKey ? " · 5s" : ""}`;
      trimDrag.badgeEl.style.left = `${Math.max(8, Math.min(e.clientX + 12, window.innerWidth - 150))}px`;
      trimDrag.badgeEl.style.top = `${Math.max(8, e.clientY - 30)}px`;
      return;
    }
    if (!pointerState.dragMode) return;
    if (pointerState.dragMode === "wire") {
      const pt = screenToCanvas(e.clientX, e.clientY);
      pointerState.wireTemp.toX = pt.x;
      pointerState.wireTemp.toY = pt.y;
      renderCanvas();
    } else if (pointerState.dragMode.type === "pan") {
      state.panX = pointerState.dragMode.origPanX + (e.clientX - pointerState.dragMode.startX);
      state.panY = pointerState.dragMode.origPanY + (e.clientY - pointerState.dragMode.startY);
      applyCamera();
    } else if (pointerState.dragMode.type === "nodes") {
      if (isMatchingRunOverlayActive()) return;
      const pt = screenToCanvas(e.clientX, e.clientY);
      const dx = pt.x - pointerState.dragMode.startPt.x;
      const dy = pt.y - pointerState.dragMode.startPt.y;
      if (Math.abs(dx) < 1 && Math.abs(dy) < 1) return;
      if (Object.keys(pointerState.dragMode.origins).some((id) => isNodeLockedById(id))) {
        if (!pointerState.dragMode.lockWarned) {
          pointerState.dragMode.lockWarned = true;
          toast(LOCKED_TRACK_TOAST);
        }
        return;
      }
      if (!pointerState.dragMode.snapshotted) {
        snapshotHistory();
        pointerState.dragMode.snapshotted = true;
      }
      for (const [id, orig] of Object.entries(pointerState.dragMode.origins)) {
        const n = state.scenario.nodes.find((x) => x.id === id);
        if (n) { n.x = Math.round(orig.x + dx); n.y = Math.round(orig.y + dy); }
      }
      renderCanvas();
    } else if (pointerState.dragMode.type === "marquee") {
      const rect = vp.getBoundingClientRect();
      const x1 = Math.min(pointerState.dragMode.startX, e.clientX) - rect.left;
      const y1 = Math.min(pointerState.dragMode.startY, e.clientY) - rect.top;
      const w = Math.abs(e.clientX - pointerState.dragMode.startX);
      const h = Math.abs(e.clientY - pointerState.dragMode.startY);
      const m = $("#marquee");
      m.hidden = false;
      m.style.left = `${x1}px`;
      m.style.top = `${y1}px`;
      m.style.width = `${w}px`;
      m.style.height = `${h}px`;
    }
  });

  window.addEventListener("pointerup", async (e) => {
    if (trimDrag) {
      const done = trimDrag;
      trimDrag = null;
      done.handleEl?.classList.remove("is-trimming");
      done.badgeEl?.remove();
      if (done.nextMs !== done.origMs) {
        adjustNodeWaitMs(done.nodeId, done.nextMs, { absolute: true, pushUndo: true, notify: true });
      }
      return;
    }
    if (!pointerState.dragMode) return;
    if (pointerState.dragMode === "wire") {
      const targetNode = e.target.closest(".ic-node");
      const inPort = e.target.closest(".ic-port-in");
      const toId = inPort?.dataset.node || targetNode?.dataset.nodeId;
      const fromId = pointerState.wireTemp?.fromNode;
      pointerState.wireTemp = null;
      pointerState.dragMode = null;
      vp.classList.remove("ic-wiring");
      if (fromId && toId && toId !== fromId && !state.scenario.edges.some((x) => x.from === fromId && x.to === toId)) {
        const toNode = state.scenario.nodes.find((x) => x.id === toId);
        const wouldCreateCycle = () => {
          const adj = new Map();
          for (const edge of state.scenario.edges) {
            if (!adj.has(edge.from)) adj.set(edge.from, []);
            adj.get(edge.from).push(edge.to);
          }
          const seen = new Set();
          const stack = [toId];
          while (stack.length) {
            const cur = stack.pop();
            if (cur === fromId) return true;
            if (seen.has(cur)) continue;
            seen.add(cur);
            for (const nxt of (adj.get(cur) || [])) stack.push(nxt);
          }
          return false;
        };
        const wirePlan = scenarioDirtyFingerprint();
        let blockedMsg = wouldCreateCycle() ? "Circular dependency: connecting these nodes would create a loop." : "";
        if (!blockedMsg && toNode && toNode.kind === "action") {
          try {
            const cls = (state.nextCompat?.selected_node_id === fromId && state.nextCompat.planKey === wirePlan)
              ? state.nextCompat
              : await api("scenarios/classify-next", { scenario: state.scenario, selected_node_id: fromId });
            const compat = cls?.apps?.[toNode.app_id]?.[toNode.action_id];
            if (compat?.status === "incompatible") blockedMsg = compat.reason;
          } catch { /* fallback allow */ }
        } else if (toNode && toNode.kind === "blueprint") {
          try {
            const compat = await api("blueprints/classify", {
              scenario: state.scenario, selected_node_id: fromId, target_node_id: toId,
            });
            if (compat?.status === "incompatible") blockedMsg = compat.reason;
          } catch {
            blockedMsg = "The placed blueprint could not be checked. Review its pinned steps and try the link again.";
          }
        }
        if (wirePlan !== scenarioDirtyFingerprint()) {
          toast("The plan changed while checking this link. Try the connection again.", true);
        } else if (blockedMsg) {
          toast(`Blocked direct connection: ${blockedMsg}`, true);
        } else {
          snapshotHistory();
          const fromNode = state.scenario.nodes.find((x) => x.id === fromId);
          if (toNode && !toNode.device_id && fromNode?.device_id) {
            toNode.device_id = fromNode.device_id;
          }
          state.scenario.edges.push({ id: "e-" + Math.random().toString(36).slice(2, 7), from: fromId, to: toId, condition: "always" });
          playSound("interface", "connect");
        }
      }
      renderCanvas();
      void validateCurrentScenario(true);
      void refreshNextCompat();
      return;
    } else if (pointerState.dragMode.type === "marquee") {
      const m = $("#marquee");
      const r = m.getBoundingClientRect();
      m.hidden = true;
      for (const el of $$(".ic-node")) {
        const nr = el.getBoundingClientRect();
        if (nr.right >= r.left && nr.left <= r.right && nr.bottom >= r.top && nr.top <= r.bottom) {
          state.selectedNodes.add(el.dataset.nodeId);
        }
      }
      renderCanvas();
    } else if (pointerState.dragMode.type === "nodes" && !pointerState.dragMode.snapshotted && pointerState.dragMode.missingNodeId) {
      if (guardMatchingRunOverlayEdit("edit node inputs")) { pointerState.dragMode = null; vp.classList.remove("ic-panning"); return; }
      const mField = pointerState.dragMode.missingField ? `in:${pointerState.dragMode.missingField}` : "";
      void openNodeConfig(pointerState.dragMode.missingNodeId, { focusField: mField });
    } else if (pointerState.dragMode.type === "nodes" && !pointerState.dragMode.snapshotted && pointerState.dragMode.execInspectNodeId) {
      const anchor = $(`[data-inspect-exec-node="${CSS.escape(pointerState.dragMode.execInspectNodeId)}"]`) || pointerState.dragMode.execAnchorEl;
      openExecNodePopover(pointerState.dragMode.execInspectNodeId, anchor);
    } else if (pointerState.dragMode.type === "nodes" && !pointerState.dragMode.snapshotted && pointerState.dragMode.fixNodeId) {
      if (guardMatchingRunOverlayEdit("modify node configuration")) { pointerState.dragMode = null; vp.classList.remove("ic-panning"); return; }
      const fix = state.nodeFixes?.[pointerState.dragMode.fixNodeId] || { kind: "configure_node", node_id: pointerState.dragMode.fixNodeId };
      void applyFix(fix);
    } else if (pointerState.dragMode.type === "nodes" && !pointerState.dragMode.snapshotted && pointerState.dragMode.quickDeviceId) {
      if (guardMatchingRunOverlayEdit("change device assignment")) { pointerState.dragMode = null; vp.classList.remove("ic-panning"); return; }
      if (isNodeLockedById(pointerState.dragMode.quickDeviceId)) {
        toast(LOCKED_TRACK_TOAST);
        pointerState.dragMode = null;
        vp.classList.remove("ic-panning");
        return;
      }
      const el = $(`[data-quick-device="${CSS.escape(pointerState.dragMode.quickDeviceId)}"]`);
      if (el) openQuickDevicePicker(pointerState.dragMode.quickDeviceId, el);
    }
    vp.classList.remove("ic-panning");
    pointerState.dragMode = null;
  });

  // Double-click box -> contextual configuration card; double-click empty canvas -> quick action search
  vp.addEventListener("dblclick", (e) => {
    if (e.target.closest("[data-open-device-manager], [data-assign-lane-name], .ic-lane-assign-name, .ic-phone-lane-device-link, .ic-canvas-swimlane-device-link, [data-assign-blueprint-role], .ic-node-phone-picker, [data-rename-group], .ic-group-title-btn, .ic-group-title-input")) {
      e.stopPropagation();
      return;
    }
    if (e.target.closest(".ic-top-controls, .ic-run-overlay, .ic-exec-popover, [data-inspect-exec-node], .ic-sound-wrap, .ic-bottom-controls, .ic-popover, .ic-suggestion-bar, .ic-test-stepper, .ic-rec-panel, .ic-plan-projection, .ic-minimap")) return;
    const lrLog = e.target.closest("[data-long-run-log]");
    if (lrLog) {
      e.stopPropagation();
      const targetNode = (state.scenario.nodes || []).find((n) => n.id === lrLog.dataset.longRunLog);
      if (lrLog.dataset.longRunKey) dismissLongRunPrompt(lrLog.dataset.longRunKey);
      lrLog.closest(".ic-long-run-float")?.remove();
      if (targetNode) openOperatorNoteDialog(targetNode);
      return;
    }
    const lrStop = e.target.closest("[data-long-run-stop]");
    if (lrStop) {
      e.stopPropagation();
      $("#cancel-btn")?.click();
      return;
    }
    const lrDismiss = e.target.closest("[data-long-run-dismiss]");
    if (lrDismiss) {
      e.stopPropagation();
      dismissLongRunPrompt(lrDismiss.dataset.longRunDismiss);
      lrDismiss.closest(".ic-long-run-float")?.remove();
      playSound?.("ui", "modal_close");
      return;
    }
    const lrReopen = e.target.closest("[data-long-run-reopen]");
    if (lrReopen) {
      e.stopPropagation();
      reopenLongRunPrompt(lrReopen.dataset.longRunReopen);
      renderCanvas();
      return;
    }
    const bpToggle = e.target.closest("[data-bp-toggle]");
    if (bpToggle) {
      toggleBlueprintExpanded(bpToggle.dataset.bpToggle);
      return;
    }
    const bpRepPick = e.target.closest("[data-bp-rep-pick]");
    if (bpRepPick) {
      state.bpActiveRep = {
        ...(state.bpActiveRep || {}),
        [bpRepPick.dataset.bpRepPick]: Number(bpRepPick.dataset.bpRep || 1),
      };
      renderCanvas();
      return;
    }
    const bpUpgrade = e.target.closest("[data-bp-upgrade]");
    if (bpUpgrade) {
      if (guardMatchingRunOverlayEdit("upgrade blueprint")) return;
      void openBlueprintDiffModal(bpUpgrade.dataset.bpUpgrade);
      return;
    }
    const bpStepFix = e.target.closest("[data-fix-bp-step]");
    if (bpStepFix) {
      if (guardMatchingRunOverlayEdit("modify blueprint step")) return;
      try {
        const fx = JSON.parse(bpStepFix.dataset.fixBpStep || "{}");
        if (fx?.kind) void applyFix(fx);
      } catch { /* ignore */ }
      return;
    }

    const nodeEl = e.target.closest(".ic-node");
    if (nodeEl) {
      if (isMatchingRunOverlayActive()) {
        if (state.activeRun?.nodes?.[nodeEl.dataset.nodeId]) {
          openExecNodePopover(nodeEl.dataset.nodeId, nodeEl);
        } else {
          void guardMatchingRunOverlayEdit("edit node configuration");
        }
      } else {
        void openNodeConfig(nodeEl.dataset.nodeId);
      }
    } else {
      if (guardMatchingRunOverlayEdit("add action")) return;
      openQuickSearch(e.clientX, e.clientY);
    }
  });

  // Quick-add search & quick device picker handlers
  $("#quick-search-input")?.addEventListener("input", renderQuickSearchList);
  $("#quick-search-input")?.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      e.stopPropagation();
      $("#quick-search-pop").hidden = true;
    } else if (e.key === "Enter") {
      const first = $("#quick-search-list [data-qs-action]");
      if (first) first.click();
    }
  });
  $("#quick-search-list")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-qs-action]");
    if (!btn) return;
    if (guardMatchingRunOverlayEdit("add action")) return;
    const pt = pointerState.quickSearchAnchor || { x: 200, y: 200 };
    const dropPt = { x: pt.x - 75, y: pt.y - 20 };
    const place = resolveSmartSnapPlacement({ kind: "action", appId: btn.dataset.qsApp, actionId: btn.dataset.qsAction }, dropPt);
    $("#quick-search-pop").hidden = true;
    spawnActionNode(btn.dataset.qsApp, btn.dataset.qsAction, dropPt.x, dropPt.y, place.connectFromId);
    if (place.incompatibleReason) toast("Placed unconnected: " + place.incompatibleReason);
  });
  $("#quick-device-pop")?.addEventListener("click", (e) => {
    const openPhonesBtn = e.target.closest("[data-qd-open-phones]");
    if (openPhonesBtn) {
      $("#quick-device-pop").hidden = true;
      pointerState.quickDeviceNodeId = "";
      pointerState.quickDeviceBpRoleId = "";
      $("#device-pill")?.click();
      return;
    }
    const clearBtn = e.target.closest("[data-qd-clear]");
    const btn = e.target.closest("[data-qd-pick]");
    if ((!clearBtn && !btn) || !pointerState.quickDeviceNodeId) return;
    if (guardMatchingRunOverlayEdit("change device assignment")) return;
    const nodeId = pointerState.quickDeviceNodeId;
    const bpRoleId = pointerState.quickDeviceBpRoleId || "";
    const node = state.scenario.nodes.find((n) => n.id === nodeId);
    if (node) {
      if (isNodeLocked(node)) {
        $("#quick-device-pop").hidden = true;
        pointerState.quickDeviceNodeId = "";
        pointerState.quickDeviceBpRoleId = "";
        toast(LOCKED_TRACK_TOAST);
        return;
      }
      if (!clearBtn) {
        const roleId = btn.dataset.qdRole || "";
        const targetDid = roleId
          ? ((state.scenario.phone_roles || []).find((r) => r.role_id === roleId)?.device_id || "")
          : (btn.dataset.qdPick || "");
        if (targetDid && getTrackControl(targetDid)?.locked) {
          $("#quick-device-pop").hidden = true;
          pointerState.quickDeviceNodeId = "";
          pointerState.quickDeviceBpRoleId = "";
          toast(LOCKED_TRACK_TOAST);
          return;
        }
      }
      snapshotHistory();
      if (bpRoleId) {
        node.blueprint = node.blueprint || {};
        node.blueprint.role_bindings = node.blueprint.role_bindings || {};
        const firstRoleId = node.blueprint.pinned_snapshot?.roles?.[0]?.id || "";
        if (clearBtn) {
          node.blueprint.role_bindings[bpRoleId] = "";
          if (node.blueprint.scenario_role_ids) {
            delete node.blueprint.scenario_role_ids[bpRoleId];
          }
        } else {
          const roleId = btn.dataset.qdRole || "";
          if (roleId) {
            node.blueprint.scenario_role_ids = node.blueprint.scenario_role_ids || {};
            node.blueprint.scenario_role_ids[bpRoleId] = roleId;
            const planRole = (state.scenario.phone_roles || []).find((r) => r.role_id === roleId);
            node.blueprint.role_bindings[bpRoleId] = planRole?.device_id || "";
          } else {
            if (node.blueprint.scenario_role_ids) {
              delete node.blueprint.scenario_role_ids[bpRoleId];
            }
            node.blueprint.role_bindings[bpRoleId] = btn.dataset.qdPick || "";
          }
        }
        if (firstRoleId && bpRoleId === firstRoleId) {
          node.device_id = node.blueprint.role_bindings[bpRoleId] || "";
        }
      } else if (clearBtn) {
        node.device_id = "";
        delete node.device_role_id;
      } else {
        const roleId = btn.dataset.qdRole || "";
        if (roleId) {
          node.device_role_id = roleId;
          const planRole = (state.scenario.phone_roles || []).find((r) => r.role_id === roleId);
          node.device_id = planRole?.device_id || "";
        } else {
          delete node.device_role_id;
          node.device_id = btn.dataset.qdPick || "";
        }
      }
    }
    $("#quick-device-pop").hidden = true;
    pointerState.quickDeviceNodeId = "";
    pointerState.quickDeviceBpRoleId = "";
    if (node) playSound("ui", "phone_pick");
    renderCanvas();
    const restoreTarget = bpRoleId
      ? ($(`.ic-node[data-node-id="${CSS.escape(nodeId)}"] button[data-assign-blueprint-role="${CSS.escape(bpRoleId)}"]`) || $(`.ic-node[data-node-id="${CSS.escape(nodeId)}"]`))
      : ($(`button[data-quick-device="${CSS.escape(nodeId)}"]`) || $(`.ic-node[data-node-id="${CSS.escape(nodeId)}"]`));
    restoreTarget?.focus?.({ preventScroll: true });
    void validateCurrentScenario(true);
    void refreshNextCompat();
  });

  // Wheel Zoom
  vp.addEventListener("wheel", (e) => {
    closeContextMenu();
    if (e.target.closest(".ic-node-card, .ic-var-pop, .ic-popover, .ic-exec-popover, .ic-plan-projection, .ic-minimap")) return;
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.1 : 0.9;
    const nextZoom = Math.min(2.0, Math.max(0.1, state.zoom * factor));
    const rect = vp.getBoundingClientRect();
    const cx = e.clientX - rect.left;
    const cy = e.clientY - rect.top;
    zoomAround(nextZoom, cx, cy);
  }, { passive: false });

  // Horizontal wheel scrolling for Phone Lanes timeline during active runs and authoring
  $("#plan-projection")?.addEventListener("wheel", (e) => {
    const tlScroll = e.target.closest(".ic-timeline-scroll");
    if (!tlScroll || tlScroll.scrollWidth <= tlScroll.clientWidth) return;
    if (Math.abs(e.deltaY) > Math.abs(e.deltaX) && e.deltaY !== 0) {
      const panel = $("#plan-projection");
      const noVertOverflow = !panel || panel.scrollHeight <= panel.clientHeight + 2;
      const atVertEdge = panel && (
        (e.deltaY > 0 && panel.scrollTop + panel.clientHeight >= panel.scrollHeight - 2) ||
        (e.deltaY < 0 && panel.scrollTop <= 0)
      );
      if (e.shiftKey || noVertOverflow || atVertEdge) {
        const canScrollHoriz = (e.deltaY > 0 && tlScroll.scrollLeft + tlScroll.clientWidth < tlScroll.scrollWidth - 1) ||
          (e.deltaY < 0 && tlScroll.scrollLeft > 0);
        if (canScrollHoriz) {
          tlScroll.scrollLeft += e.deltaY;
          e.preventDefault();
        }
      }
    }
  }, { passive: false });

  window.addEventListener("pointercancel", () => {
    if (!trimDrag) return;
    trimDrag.handleEl?.classList.remove("is-trimming");
    trimDrag.badgeEl?.remove();
    trimDrag = null;
  });

  window.addEventListener("resize", () => {
    closeContextMenu();
    closeWaitEditPopover();
    positionRunOverlayPill();
    if (state.execPopoverNodeId && !$("#exec-node-popover")?.hidden) {
      positionExecNodePopover(null, state.execPopoverNodeId);
    }
  });

}
