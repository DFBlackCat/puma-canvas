export function bindInventoryInteractions({
  $, $$, state, api, closePopovers, expandAllBlueprints, guardMatchingRunOverlayEdit,
  isMatchingRunOverlayActive, matchesOrigin, openBookModal, openExecNodePopover, openImportBlueprintModal,
  openInspectBlueprintModal, openIntegrationsModal, openNodeConfig, openSaveBlueprintModal, pointerState,
  readInventoryPref, refreshBlueprintLibrary, refreshNextCompat, renderBlueprintInventory, renderInventory,
  renderQuickSearchList, resolveAppSelection, saveInventoryPref, screenToCanvas, setInventoryOpen, lanePlacementView, placePhoneLaneItem,
  findSmartSnapAnchor = () => null,
  resolveSmartSnapPlacement = (_item, pt) => ({ x: pt.x, y: pt.y, connectFromId: "", snapped: false, anchor: null, incompatibleReason: "" }),
  revealEditedNode = () => {},
  onOpenSyntheticStudio = () => {},
  spawnActionNode, spawnBlueprintNode, switchInventoryTab, toast
}) {
  function resolveLaneSnapArgs() {
    if (!state.smartSnapEnabled) {
      return { phoneId: state.phoneLanePlacement, connectFromId: "" };
    }
    const anchor = findSmartSnapAnchor();
    let laneId = state.phoneLanePlacement || "";
    const laneExists = (id) => Boolean(id && $(`[data-phone-lane="${CSS.escape(id)}"]`));
    if (!laneExists(laneId)) {
      const anchorPhone = anchor
        ? (anchor.kind === "blueprint"
          ? Object.values(anchor.blueprint?.role_bindings || {}).find(Boolean)
          : anchor.device_id)
        : "";
      if (laneExists(anchorPhone)) laneId = anchorPhone;
      else if (laneExists(state.defaultDeviceId)) laneId = state.defaultDeviceId;
    }
    const connectFromId = state.phoneLaneChainFrom || (anchor ? anchor.id : "");
    return { phoneId: laneId, connectFromId };
  }
  // Inventory Search & Selection
  $("#inv-search").addEventListener("input", (e) => {
    const val = e.target.value;
    if (state.inventoryTab === "blueprints") state.bpSearch = val;
    else state.actSearch = val;
    state.search = val;
    renderInventory();
  });
  $("#platform-filter")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-platform-filter]");
    if (!btn) return;
    const pref = readInventoryPref() || { apps: {} };
    state.platformFilter = btn.dataset.platformFilter || "all";
    state.selectedAppId = resolveAppSelection(state.platformFilter, pref.apps?.[state.platformFilter]);
    saveInventoryPref();
    renderInventory();
  });
  $("#origin-filter").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-origin-filter]");
    if (!btn) return;
    state.originFilter = btn.dataset.originFilter;
    const current = state.apps[state.selectedAppId];
    if (current && !matchesOrigin(current)) state.selectedAppId = "";
    renderInventory();
  });
  $("#app-chips").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-select-app]");
    if (!btn) return;
    const chosen = btn.dataset.selectApp ?? "";
    state.selectedAppId = chosen && state.selectedAppId === chosen ? "" : chosen;
    saveInventoryPref();
    renderInventory();
  });

  $("#compat-only-btn")?.addEventListener("click", async () => {
    state.compatibleOnly = !state.compatibleOnly;
    const selId = state.selectedNodes.size === 1 ? Array.from(state.selectedNodes)[0] : "";
    if (state.compatibleOnly && selId && state.nextCompat?.selected_node_id !== selId) {
      await refreshNextCompat();
    } else {
      renderInventory();
    }
    if (!$("#quick-search-pop").hidden) renderQuickSearchList();
  });

  $("#apps-manage-btn")?.addEventListener("click", () => {
    void openIntegrationsModal(state.defaultDeviceId, state.selectedAppId, "discover");
  });

  $("#inv-tab-actions")?.addEventListener("click", () => switchInventoryTab("actions"));
  $("#inv-tab-blueprints")?.addEventListener("click", () => switchInventoryTab("blueprints"));
  $("#bp-view-grid")?.addEventListener("click", () => {
    state.bpViewMode = "grid";
    renderBlueprintInventory();
  });
  $("#bp-view-list")?.addEventListener("click", () => {
    state.bpViewMode = "list";
    renderBlueprintInventory();
  });
  $("#new-book-btn")?.addEventListener("click", () => openBookModal(null, { parentBookId: state.currentBookId || "" }));
  $("#bp-import-btn")?.addEventListener("click", openImportBlueprintModal);
  $("#bp-synthetic-btn")?.addEventListener("click", () => onOpenSyntheticStudio?.());
  $("#save-bp-btn")?.addEventListener("click", openSaveBlueprintModal);
  setInventoryOpen(true);
  $("#inventory-toggle").addEventListener("click", () => setInventoryOpen($("#inventory").hidden));
  $("#edit-selected-node").addEventListener("click", () => {
    if (state.selectedNodes.size !== 1) return;
    const nid = [...state.selectedNodes][0];
    if (isMatchingRunOverlayActive()) {
      if (state.activeRun?.nodes?.[nid]) {
        const anchor = $(`.ic-node[data-node-id="${CSS.escape(nid)}"]`);
        openExecNodePopover(nid, anchor);
      } else {
        void guardMatchingRunOverlayEdit("edit node configuration");
      }
      return;
    }
    void openNodeConfig(nid);
  });
  $("#expand-all-bp-btn")?.addEventListener("click", () => { closePopovers(); expandAllBlueprints(); });

  // Blueprint Library Navigation, Drag-to-Canvas, and Drag-to-Book Organization
  let draggingLibraryItem = null;
  const clearLibDrops = () => {
    for (const el of $$(".ic-bp-drop-target")) el.classList.remove("ic-bp-drop-target");
  };
  const handleLibraryDrop = async (targetBookId) => {
    if (!draggingLibraryItem) return;
    const { kind, id } = draggingLibraryItem;
    draggingLibraryItem = null;
    clearLibDrops();
    if (kind === "bp") {
      try {
        const res = await api(`blueprints/${encodeURIComponent(id)}/move`, { book_id: targetBookId });
        await refreshBlueprintLibrary();
        const dest = targetBookId ? ((state.blueprintBooks || []).find((b) => b.id === targetBookId)?.name || "book") : "Main library";
        toast(`Moved '${res.name}' to ${dest}.`);
      } catch (err) {
        toast(err.message, true);
      }
    } else if (kind === "book" && id !== targetBookId) {
      try {
        const res = await api(`blueprint-books/${encodeURIComponent(id)}/move`, { parent_book_id: targetBookId });
        await refreshBlueprintLibrary();
        toast(`Moved book '${res.name}'.`);
      } catch (err) {
        toast(err.message, true);
      }
    }
  };

  $("#bp-breadcrumb")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-open-book]");
    if (!btn) return;
    state.currentBookId = btn.dataset.openBook ?? "";
    renderInventory();
  });
  $("#bp-breadcrumb")?.addEventListener("dragover", (e) => {
    const target = e.target.closest("[data-drop-book]");
    if (!target || !draggingLibraryItem) return;
    e.preventDefault();
    clearLibDrops();
    target.classList.add("ic-bp-drop-target");
  });
  $("#bp-breadcrumb")?.addEventListener("dragleave", clearLibDrops);
  $("#bp-breadcrumb")?.addEventListener("drop", (e) => {
    const target = e.target.closest("[data-drop-book]");
    if (!target || !draggingLibraryItem) return;
    e.preventDefault();
    void handleLibraryDrop(target.dataset.dropBook ?? "");
  });

  const blueprintList = $("#blueprint-list");
  const actionPane = $("#inv-actions-pane");
  // Keep the actual pressed source until the browser crosses its native drag
  // threshold. Compatibility may redraw either catalogue while it is held.
  const rememberInventoryPress = e => {
    if (e.isPrimary && e.button === 0 && e.pointerType !== "touch" &&
        e.target.closest("[data-drag-action],[data-drag-bp],[data-drag-book]")) pointerState.inventoryPressId = e.pointerId;
  };
  blueprintList?.addEventListener("pointerdown", rememberInventoryPress);
  actionPane.addEventListener("pointerdown", rememberInventoryPress);
  function finishInventoryPress(pointerId) {
    if (pointerState.inventoryPressId === null ||
        (pointerId !== undefined && pointerState.inventoryPressId !== pointerId)) return;
    pointerState.inventoryPressId = null;
    const deferred = pointerState.inventoryRenderDeferred;
    pointerState.inventoryRenderDeferred = false;
    // pointerup is before click; dragend owns the repaint for an active drag.
    if (deferred && !pointerState.inventoryGestureActive) requestAnimationFrame(() => renderInventory());
  }
  window.addEventListener("pointerup", (e) => finishInventoryPress(e.pointerId), true);
  window.addEventListener("pointercancel", (e) => finishInventoryPress(e.pointerId), true);
  window.addEventListener("blur", () => finishInventoryPress());

  blueprintList?.addEventListener("dragstart", (e) => {
    const bpItem = e.target.closest("[data-drag-bp]");
    if (bpItem) {
      pointerState.inventoryGestureActive = true;
      pointerState.draggingInventory = { kind: "blueprint", bpId: bpItem.dataset.dragBp };
      draggingLibraryItem = { kind: "bp", id: bpItem.dataset.dragBp };
      e.dataTransfer.setData("application/x-puma-blueprint", JSON.stringify({ bpId: bpItem.dataset.dragBp }));
      return;
    }
    const bkItem = e.target.closest("[data-drag-book]");
    if (bkItem) {
      pointerState.inventoryGestureActive = true;
      draggingLibraryItem = { kind: "book", id: bkItem.dataset.dragBook };
      e.dataTransfer.setData("application/x-puma-book", JSON.stringify({ bookId: bkItem.dataset.dragBook }));
    }
  });
  $("#blueprint-list")?.addEventListener("dragover", (e) => {
    const dropBook = e.target.closest("[data-drop-book]");
    if (!dropBook || !draggingLibraryItem) return;
    if (draggingLibraryItem.kind === "book" && draggingLibraryItem.id === dropBook.dataset.dropBook) return;
    e.preventDefault();
    clearLibDrops();
    dropBook.classList.add("ic-bp-drop-target");
  });
  $("#blueprint-list")?.addEventListener("dragleave", (e) => {
    if (!e.target.closest("[data-drop-book]")) clearLibDrops();
  });
  $("#blueprint-list")?.addEventListener("drop", (e) => {
    const dropBook = e.target.closest("[data-drop-book]");
    if (!dropBook || !draggingLibraryItem) return;
    e.preventDefault();
    void handleLibraryDrop(dropBook.dataset.dropBook ?? "");
  });
  blueprintList?.addEventListener("dragend", () => {
    finishInventoryPress();
    pointerState.inventoryGestureActive = false;
    pointerState.draggingInventory = null;
    draggingLibraryItem = null;
    pointerState.snapTarget = null;
    clearLibDrops();
    $("#snap-hint").hidden = true;
    for (const lane of $$(".ic-phone-lane.is-drop-target")) lane.classList.remove("is-drop-target");
    for (const el of $$(".ic-node")) el.classList.remove("ic-snap-ready", "ic-snap-blocked");
    renderInventory();
  });
  $("#blueprint-list")?.addEventListener("keydown", (e) => {
    const item = e.target.closest("[data-drag-bp]");
    if (!item || (e.key !== "Enter" && e.key !== " ")) return;
    if (e.target !== item && e.target.closest("button,a,input,select,textarea")) return;
    e.preventDefault();
    if (!e.repeat) item.click();
  });
  $("#blueprint-list")?.addEventListener("click", (e) => {
    if (e.target.closest("#new-book-tile-btn")) {
      openBookModal(null, { parentBookId: state.currentBookId || "" });
      return;
    }
    const editBookBtn = e.target.closest("[data-edit-book]");
    if (editBookBtn) {
      const bk = (state.blueprintBooks || []).find((b) => b.id === editBookBtn.dataset.editBook);
      if (bk) openBookModal(bk);
      return;
    }
    const inspBpBtn = e.target.closest("[data-inspect-bp]");
    if (inspBpBtn) {
      void openInspectBlueprintModal(inspBpBtn.dataset.inspectBp);
      return;
    }
    const addBpBtn = e.target.closest("[data-add-bp]");
    if (addBpBtn) {
      if (guardMatchingRunOverlayEdit("add blueprint node")) return;
      const bp = (state.blueprints || []).find((b) => b.id === addBpBtn.dataset.addBp);
      if (!bp) return;
      if (lanePlacementView()) {
        const { phoneId, connectFromId } = resolveLaneSnapArgs();
        placePhoneLaneItem(phoneId, { kind: "blueprint", bpId: bp.id }, { keyboard: true, connectFromId });
        return;
      }
      const rect = $("#canvas-viewport").getBoundingClientRect();
      const offset = (state.scenario.nodes.length % 5) * 28;
      const pt = screenToCanvas(rect.left + rect.width * 0.40 + offset, rect.top + rect.height * 0.38 + offset);
      const place = resolveSmartSnapPlacement({ kind: "blueprint", bpId: bp.id }, pt);
      const spawned = spawnBlueprintNode(bp, place.x, place.y, place.connectFromId);
      if (place.snapped && spawned) revealEditedNode(spawned.id);
      if (place.incompatibleReason) toast("Placed unconnected: " + place.incompatibleReason);
      return;
    }
    const openBookEl = e.target.closest("[data-open-book]");
    if (openBookEl) {
      state.currentBookId = openBookEl.dataset.openBook ?? "";
      renderInventory();
      return;
    }
    const item = e.target.closest("[data-drag-bp]");
    if (!item) return;
    if (guardMatchingRunOverlayEdit("add blueprint node")) return;
    const bp = (state.blueprints || []).find((b) => b.id === item.dataset.dragBp);
    if (!bp) return;
    if (lanePlacementView()) {
      const { phoneId, connectFromId } = resolveLaneSnapArgs();
      placePhoneLaneItem(phoneId, { kind: "blueprint", bpId: bp.id }, { keyboard: true, connectFromId });
      return;
    }
    const rect = $("#canvas-viewport").getBoundingClientRect();
    const offset = (state.scenario.nodes.length % 5) * 28;
    const pt = screenToCanvas(rect.left + rect.width * 0.40 + offset, rect.top + rect.height * 0.38 + offset);
    const place = resolveSmartSnapPlacement({ kind: "blueprint", bpId: bp.id }, pt);
    const spawned = spawnBlueprintNode(bp, place.x, place.y, place.connectFromId);
    if (place.snapped && spawned) revealEditedNode(spawned.id);
    if (place.incompatibleReason) toast("Placed unconnected: " + place.incompatibleReason);
  });

  // Drag / Click from Inventory onto Canvas
  actionPane.addEventListener("dragstart", (e) => {
    const chip = e.target.closest("[data-drag-action]");
    if (!chip) return;
    pointerState.inventoryGestureActive = true;
    pointerState.draggingInventory = { kind: "action", appId: chip.dataset.dragApp, actionId: chip.dataset.dragAction };
    e.dataTransfer.setData("application/x-puma-action", JSON.stringify(pointerState.draggingInventory));
  });
  actionPane.addEventListener("dragend", () => {
    if (pointerState.draggingInventory?.kind !== "action" && !pointerState.inventoryGestureActive) return;
    finishInventoryPress();
    pointerState.inventoryGestureActive = false;
    pointerState.draggingInventory = null;
    pointerState.snapTarget = null;
    $("#snap-hint").hidden = true;
    for (const lane of $$(".ic-phone-lane.is-drop-target")) lane.classList.remove("is-drop-target");
    for (const el of $$(".ic-node")) el.classList.remove("ic-snap-ready", "ic-snap-blocked");
    renderInventory();
  });
  actionPane.addEventListener("click", (e) => {
    const chip = e.target.closest("[data-drag-action]");
    if (!chip) return;
    if (guardMatchingRunOverlayEdit("add actions")) return;
    const item = { kind: "action", appId: chip.dataset.dragApp, actionId: chip.dataset.dragAction };
    if (lanePlacementView()) {
      const { phoneId, connectFromId } = resolveLaneSnapArgs();
      placePhoneLaneItem(phoneId, item, { keyboard: true, connectFromId });
      return;
    }
    const rect = $("#canvas-viewport").getBoundingClientRect();
    const offset = (state.scenario.nodes.length % 5) * 28;
    const pt = screenToCanvas(rect.left + rect.width * 0.42 + offset, rect.top + rect.height * 0.42 + offset);
    const place = resolveSmartSnapPlacement(item, pt);
    const spawned = spawnActionNode(chip.dataset.dragApp, chip.dataset.dragAction, place.x, place.y, place.connectFromId);
    if (place.snapped && spawned) revealEditedNode(spawned.id);
    if (place.incompatibleReason) toast("Placed unconnected: " + place.incompatibleReason);
  });
  actionPane.addEventListener("keydown", (e) => {
    const chip = e.target.closest("[data-drag-action]");
    if (!chip || (e.key !== "Enter" && e.key !== " ")) return;
    e.preventDefault();
    if (!e.repeat) chip.click();
  });
  $("#node-layer")?.addEventListener("keydown", (e) => {
    const missingBtn = e.target.closest("[data-missing-node]");
    if (missingBtn && (e.key === "Enter" || e.key === " ")) {
      e.preventDefault();
      e.stopPropagation();
      if (guardMatchingRunOverlayEdit("edit node inputs")) return;
      const mf = missingBtn.dataset.missingField ? `in:${missingBtn.dataset.missingField}` : "";
      void openNodeConfig(missingBtn.dataset.missingNode, { focusField: mf });
      return;
    }
    const nodeEl = e.target.closest(".ic-node");
    if (!nodeEl || e.target !== nodeEl || (e.key !== "Enter" && e.key !== " ")) return;
    e.preventDefault();
    if (isMatchingRunOverlayActive()) {
      if (state.activeRun?.nodes?.[nodeEl.dataset.nodeId]) {
        openExecNodePopover(nodeEl.dataset.nodeId, nodeEl);
      } else {
        void guardMatchingRunOverlayEdit("edit node configuration");
      }
    } else {
      void openNodeConfig(nodeEl.dataset.nodeId);
    }
  });

}
