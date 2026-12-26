import { glyphPalette, readBlueprintGlyph, encodeBlueprintGlyph, importBlueprintGlyphPng } from "/modules/blueprint-glyph.js";
import { esc, phoneDisplayName } from "/modules/text.js";
import { appLogo, inferUniqueAppIcons, libraryIconOptions } from "/icons.js";

export function createBlueprintLibrary({
  $, $$, state, api, closeNodeCard, confirmOverwriteCollision, deviceById, guardMatchingRunOverlayEdit, playSound,
  renderBookOptionsHtml, renderCanvas, renderInventory, scheduleValidation, screenToCanvas,
  snapshotHistory, spawnBlueprintNode, switchInventoryTab, lanePlacementView, placePhoneLaneItem, toast
}) {
  function confirmDestructiveDialog({
    title = "Confirm deletion",
    message = "",
    detail = "",
    confirmLabel = "Delete",
    cancelLabel = "Cancel",
  } = {}) {
    let dlg = $("#bp-confirm-dialog");
    if (!dlg) {
      dlg = document.createElement("dialog");
      dlg.id = "bp-confirm-dialog";
      dlg.className = "puma-dialog";
      dlg.setAttribute("role", "alertdialog");
      dlg.setAttribute("aria-modal", "true");
      dlg.setAttribute("aria-labelledby", "bp-confirm-title");
      dlg.setAttribute("aria-describedby", "bp-confirm-desc");
      dlg.innerHTML = `
        <div class="puma-dialog-head">
          <h2 id="bp-confirm-title"></h2>
          <button id="bp-confirm-close" type="button" class="puma-dialog-close" aria-label="Close">×</button>
        </div>
        <div class="puma-dialog-body">
          <p id="bp-confirm-desc" style="margin:0"></p>
          <p id="bp-confirm-detail" style="margin:8px 0 0;color:var(--puma-text-secondary);font-size:var(--puma-text-sm)"></p>
        </div>
        <div class="puma-dialog-foot">
          <button id="bp-confirm-cancel" type="button" class="puma-btn-secondary"></button>
          <button id="bp-confirm-ok" type="button" class="puma-btn-danger-solid"></button>
        </div>
      `;
      document.body.appendChild(dlg);
    }
    const prevFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    dlg.style.width = "min(440px, calc(100vw - 32px))";
    const titleEl = $("#bp-confirm-title", dlg);
    const descEl = $("#bp-confirm-desc", dlg);
    const detailEl = $("#bp-confirm-detail", dlg);
    const closeBtn = $("#bp-confirm-close", dlg);
    const cancelBtn = $("#bp-confirm-cancel", dlg);
    const okBtn = $("#bp-confirm-ok", dlg);
    if (titleEl) titleEl.textContent = title;
    if (descEl) descEl.textContent = message;
    if (detailEl) {
      detailEl.textContent = detail;
      detailEl.hidden = !detail;
    }
    if (cancelBtn) cancelBtn.textContent = cancelLabel;
    if (okBtn) okBtn.textContent = confirmLabel;

    return new Promise((resolve) => {
      let settled = false;
      const finish = (confirmed) => {
        if (settled) return;
        settled = true;
        dlg.removeEventListener("cancel", onCancel);
        dlg.removeEventListener("close", onClose);
        dlg.removeEventListener("click", onBackdrop);
        if (dlg.open) dlg.close();
        if (prevFocus && prevFocus.isConnected && typeof prevFocus.focus === "function") {
          try { prevFocus.focus(); } catch { /* ignore */ }
        }
        resolve(Boolean(confirmed));
      };
      const onCancel = (ev) => {
        ev.preventDefault();
        finish(false);
      };
      const onClose = () => finish(false);
      const onBackdrop = (ev) => {
        if (ev.target === dlg) finish(false);
      };
      dlg.addEventListener("cancel", onCancel);
      dlg.addEventListener("close", onClose);
      dlg.addEventListener("click", onBackdrop);
      if (closeBtn) closeBtn.onclick = () => finish(false);
      if (cancelBtn) cancelBtn.onclick = () => finish(false);
      if (okBtn) okBtn.onclick = () => finish(true);
      if (!dlg.open) dlg.showModal();
      cancelBtn?.focus();
    });
  }

  function showAuxDialog() {
    const dlg = $("#aux-dialog");
    if (!dlg) return null;
    dlg.classList.remove("ic-dialog-wide-exec", "ic-dialog-wide-runs");
    if (!dlg.open) dlg.showModal();
    return dlg;
  }

  async function refreshBlueprintLibrary() {
    try {
      const lib = await api("blueprints");
      state.blueprintBooks = lib.books || [];
      state.blueprints = lib.blueprints || [];
      renderInventory();
    } catch { /* ignore */ }
  }

  function _resolveBlockPreviewSteps(n) {
    if (n.kind !== "blueprint") return [n];
    const snap = n.blueprint?.pinned_snapshot;
    if (!snap || !Array.isArray(snap.steps) || !snap.steps.length) return [];
    const reps = Math.max(1, Math.min(50, Number(n.blueprint?.repetitions || 1)));
    const roleBindings = n.blueprint?.role_bindings || {};
    const paramDefs = snap.exposed_params || [];
    const rawParamVals = n.blueprint?.param_values || {};
    const effParams = {};
    for (const p of paramDefs) {
      const v = rawParamVals[p.name];
      effParams[p.name] = Object.hasOwn(rawParamVals, p.name)
        ? (typeof v === "object" && v !== null ? JSON.stringify(v) : String(v ?? ""))
        : String(p.default ?? "");
    }
    for (const [k, v] of Object.entries(rawParamVals)) {
      if (!(k in effParams)) effParams[k] = String(v);
    }
    const out = [];
    for (let rep = 1; rep <= reps; rep++) {
      for (const st of snap.steps) {
        const expId = reps === 1 ? `${n.id}__${st.id}` : `${n.id}__r${rep}__${st.id}`;
        const stInputs = { ...(st.inputs || {}) };
        for (const p of paramDefs) {
          const pval = effParams[p.name] ?? "";
          for (const b of (p.bindings || [])) {
            if (b.step_id === st.id && (b.target || "inputs") === "inputs" && b.field) {
              stInputs[b.field] = pval;
            }
          }
        }
        for (const [k, val] of Object.entries(stInputs)) {
          let s = String(val);
          s = s.replace(/\{\{bp_in\.([a-zA-Z0-9_.-]+)\}\}/g, (m, pn) => (pn in effParams ? effParams[pn] : m));
          stInputs[k] = s;
        }
        out.push({
          id: expId,
          app_id: st.app_id || "",
          action_id: st.action_id || "",
          label: st.label || st.action_id || "Action",
          device_role_id: n.blueprint?.scenario_role_ids?.[st.role_id] || "",
          target_device_role_id: n.blueprint?.scenario_role_ids?.[st.target_role_id] || "",
          device_id: roleBindings[st.role_id] || "",
          target_device_id: st.target_role_id ? (roleBindings[st.target_role_id] || "") : "",
          inputs: stInputs,
        });
      }
    }
    return out;
  }

  function openSaveBlueprintModal() {
    if (!state.scenario.nodes.length) {
      toast("Add actions to the canvas before saving as a blueprint.", true);
      return;
    }
    const selIds = state.selectedNodes.size > 0
      ? Array.from(state.selectedNodes)
      : state.scenario.nodes.map((n) => n.id);
    const subNodes = state.scenario.nodes.filter((n) => selIds.includes(n.id));
    const resolvedNodes = subNodes.flatMap(_resolveBlockPreviewSteps);
    if (!resolvedNodes.length) {
      toast("Selected blocks contain no resolvable actions to save as a blueprint.", true);
      return;
    }
    const names = new Map((state.scenario.phone_roles || []).map(r => [r.role_id,r.label]));
    const slots = new Map();
    const scopeKey = (n,key,ref) => n[ref] ? "plan-role:"+n[ref] : (n[key] || "");
    for (const n of resolvedNodes) {
      for (const [field,ref] of [["device_id","device_role_id"],["target_device_id","target_device_role_id"]]) {
        const key = scopeKey(n,field,ref);
        if (key && !slots.has(key)) slots.set(key, {phone: deviceById(n[field]), role:n[ref] ? names.get(n[ref]) : ""});
      }
    }
    const roleInputsHtml = [...slots].map(([key,slot],idx) => {
      const visible = slot.role || (slot.phone ? phoneDisplayName(slot.phone,state.devices) : "Unassigned");
      const label = slot.role || (slots.size===2 ? ["sender","recipient"][idx] : idx===0 ? "primary" : "device_"+(idx+1));
      return `<div class="ic-field"><label for="savebp-role-${idx}">Role for ${esc(visible)}</label><input id="savebp-role-${idx}" type="text" data-savebp-role="${esc(key)}" value="${esc(label)}"></div>`;
    }).join("");

    const paramCands = [];
    const outCands = [];
    for (const n of resolvedNodes) {
      const app = state.apps[n.app_id];
      const act = app?.actions.find((a) => a.id === n.action_id);
      for (const f of (act?.fields || [])) {
        const val = String(n.inputs?.[f.name] ?? "");
        if (val.includes("{{step.") || val.includes("{{node.")) continue;
        if (f.required || val.trim() !== "") {
          paramCands.push({
            key: `${n.id}:${f.name}`,
            label: `${n.label} → ${f.presentation?.display_name || f.label}`,
            val,
            checked: Boolean(f.required || val.trim() !== ""),
          });
        }
      }
      if (act?.output?.has_output) {
        outCands.push({
          nodeId: n.id,
          label: `${n.label} → ${act.output.label || act.output.return_type}`,
        });
      }
    }

    const iconApps = inferUniqueAppIcons(resolvedNodes.map((n) => n.app_id));
    const bookOpts = renderBookOptionsHtml(state.currentBookId || "");
    const defaultName = subNodes.length === state.scenario.nodes.length && state.scenario.name !== "Untitled scenario"
      ? state.scenario.name
      : (subNodes.length === 2 && subNodes.every((n) => n.kind === "blueprint")
        ? `${subNodes[0].label} + ${subNodes[1].label}`
        : `${subNodes[0]?.label || "Scenario"} blueprint`);
    const blockNote = subNodes.some((n) => n.kind === "blueprint")
      ? `${resolvedNodes.length} resolved action${resolvedNodes.length === 1 ? "" : "s"} from ${subNodes.length} selected block${subNodes.length === 1 ? "" : "s"}`
      : `${resolvedNodes.length} action${resolvedNodes.length === 1 ? "" : "s"}`;

    const isPartialSelection = state.selectedNodes.size > 0 && state.selectedNodes.size < state.scenario.nodes.length;
    const scopeNote = isPartialSelection
      ? `Extracting ${state.selectedNodes.size} of ${state.scenario.nodes.length} canvas nodes (selected subgraph)`
      : (state.selectedNodes.size ? "selected subgraph" : "full canvas");

    $("#aux-dialog-title").textContent = "Save as blueprint";
    $("#aux-dialog-body").innerHTML = `
      <p class="ic-muted" style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
        <span>Saving ${blockNote} (${esc(scopeNote)}) as a parameterised, device-independent blueprint.</span>
        ${isPartialSelection ? `<button type="button" id="savebp-extract-all-btn" class="ic-btn-xs">Extract all ${state.scenario.nodes.length} nodes</button>` : ""}
      </p>
      <div style="display:grid;grid-template-columns:1fr 120px;gap:8px;">
        <div class="ic-field"><label for="savebp-name">Blueprint name *</label><input id="savebp-name" type="text" value="${esc(defaultName)}"></div>
        <div class="ic-field"><label for="savebp-ver">Version</label><input id="savebp-ver" type="text" value="1.0"></div>
      </div>
      <div class="ic-field">
        <label>Blueprint icons (up to 4 — suggested from actions, click slot to change)</label>
        <div id="savebp-icon-picker"></div>
      </div>
      <div class="ic-field">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
          <label for="savebp-book">Save to location</label>
          <button type="button" id="savebp-newbook-toggle" class="ic-btn-xs">+ New book</button>
        </div>
        <select id="savebp-book">${bookOpts}</select>
      </div>
      <div id="savebp-newbook-panel" class="ic-bp-card-section" hidden>
        <div class="ic-field"><label for="savebp-newbook-name">New blueprint book name *</label><input id="savebp-newbook-name" type="text" placeholder="e.g. Firefox"></div>
        <div class="ic-field"><label>Book icon</label><div id="savebp-newbook-icon-picker"></div></div>
      </div>
      <div class="ic-field"><label for="savebp-desc">Description</label><textarea id="savebp-desc" rows="2" placeholder="What experimental sequence does this blueprint capture?"></textarea></div>
      ${roleInputsHtml}
      ${paramCands.length ? `<div class="ic-field"><label>Exposed configurable parameters</label><div class="ic-bp-list">${paramCands.map((c) =>
        `<label class="ic-field-inline"><input type="checkbox" data-savebp-param="${esc(c.key)}"${c.checked ? " checked" : ""}> <span>${esc(c.label)}</span>${c.val ? ` <code class="ic-muted">${esc(c.val)}</code>` : ""}</label>`
      ).join("")}</div></div>` : ""}
      ${outCands.length ? `<div class="ic-field"><label>Exposed Magic Variable outputs</label><div class="ic-bp-list">${outCands.map((o) =>
        `<label class="ic-field-inline"><input type="checkbox" data-savebp-out="${esc(o.nodeId)}" checked> <span>${esc(o.label)}</span></label>`
      ).join("")}</div></div>` : ""}
      <div class="ic-dialog-actions">
        <button type="button" id="savebp-submit-btn" class="ic-pill ic-pill-run">Save blueprint</button>
      </div>
    `;
    const bpIconState = mountIconSlotPicker($("#savebp-icon-picker"), iconApps);
    const newBookIconState = mountIconSlotPicker($("#savebp-newbook-icon-picker"), iconApps.length ? [iconApps[0]] : ["book"]);
    $("#savebp-newbook-toggle").onclick = () => {
      const pan = $("#savebp-newbook-panel");
      const open = !pan.hidden;
      pan.hidden = open;
      $("#savebp-newbook-toggle").textContent = open ? "+ New book" : "Cancel new book";
      if (!open) $("#savebp-newbook-name").focus();
    };
    showAuxDialog();
    if ($("#savebp-extract-all-btn")) {
      $("#savebp-extract-all-btn").onclick = () => {
        state.selectedNodes.clear();
        openSaveBlueprintModal();
      };
    }
    $("#savebp-name")?.focus();
    $("#savebp-submit-btn").onclick = async () => {
      const name = String($("#savebp-name").value || "").trim();
      if (!name) { toast("Blueprint name is required.", true); return; }
      const roleLabels = {};
      for (const inp of $$("[data-savebp-role]", $("#aux-dialog-body"))) {
        roleLabels[inp.dataset.savebpRole] = String(inp.value || "").trim() || "Device";
      }
      const exposedParamKeys = $$("[data-savebp-param]:checked", $("#aux-dialog-body")).map((el) => el.dataset.savebpParam);
      const exposedOutputNodeIds = $$("[data-savebp-out]:checked", $("#aux-dialog-body")).map((el) => el.dataset.savebpOut);
      const creatingNewBook = !$("#savebp-newbook-panel").hidden;
      const newBookName = creatingNewBook ? String($("#savebp-newbook-name").value || "").trim() : "";
      if (creatingNewBook && !newBookName) {
        toast("Enter a name for the new blueprint book.", true);
        return;
      }
      const payload = {
        scenario: state.scenario,
        selected_node_ids: selIds,
        name,
        description: String($("#savebp-desc").value || "").trim(),
        book_id: creatingNewBook ? "" : String($("#savebp-book").value || ""),
        new_book: creatingNewBook ? {
          name: newBookName,
          icons: newBookIconState.getIcons(),
          parent_book_id: state.currentBookId || "",
        } : null,
        icons: bpIconState.getIcons(),
        version: String($("#savebp-ver").value || "1.0").trim() || "1.0",
        exposed_param_keys: exposedParamKeys,
        exposed_output_node_ids: exposedOutputNodeIds,
        role_labels: roleLabels,
        save: true,
        check_name_collision: true,
      };
      try {
        let saved;
        let overwrote = false;
        try {
          saved = await api("blueprints/from-scenario", payload);
        } catch (err) {
          const conflict = err?.current;
          if (err?.status === 409 && conflict?.conflict_type === "name_collision" && conflict?.existing?.id
              && typeof confirmOverwriteCollision === "function") {
            const confirmed = await confirmOverwriteCollision({
              kind: "blueprint",
              name,
              existing: conflict.existing,
            });
            if (!confirmed) {
              const nameInput = $("#savebp-name");
              nameInput?.focus();
              nameInput?.select?.();
              toast("Save cancelled. Rename this blueprint to save it separately.");
              return;
            }
            saved = await api("blueprints/from-scenario", {
              ...payload,
              confirm_overwrite: true,
              overwrite_existing_id: conflict.existing.id,
            });
            overwrote = true;
          } else {
            throw err;
          }
        }
        state.currentBookId = saved.book_id || "";
        state.bpSearch = "";
        await refreshBlueprintLibrary();
        $("#aux-dialog").close();
        switchInventoryTab("blueprints");
        $(`[data-inspect-bp="${CSS.escape(saved.id)}"]`)?.focus();
        playSound("interface", "save");
        toast(`${overwrote ? "Overwrote" : "Saved"} blueprint '${saved.name}' v${saved.version}.`);
      } catch (err) {
        toast(err.message, true);
      }
    };
  }

  function mountIconSlotPicker(container, initialIcons = ["blueprint"]) {
    let slots = [...(Array.isArray(initialIcons) && initialIcons.length ? initialIcons : ["blueprint"]).slice(0, 4)];
    while (slots.length < 4) slots.push("");
    let activeSlot = 0;
    let paletteOpen = false;
    let custom = null;
    let paintFocus = 0;
    const names = {ink:"Ink",ocean:"Ocean",leaf:"Leaf",berry:"Berry"};
    const beginCustom = () => {
      custom = readBlueprintGlyph(slots[activeSlot]) || {color:"ink", pixels:Array(64).fill(false)};
      paintFocus = 0;
    };

    const render = () => {
      const slotBtns = slots.map((ic, idx) =>
        `<button type="button" class="ic-icon-slot-btn${activeSlot === idx ? " ic-slot-active" : ""}" data-icon-slot="${idx}" title="${esc(ic ? `Slot ${idx + 1}: ${readBlueprintGlyph(ic) ? "Custom icon" : ic} (click to change)` : `Empty icon slot ${idx + 1}`)}">` +
        (ic ? appLogo(ic, 24) : `<span class="ic-muted" style="font-size:14px;">+</span>`) +
        `</button>`
      ).join("");
      const paletteHtml = paletteOpen ? (
        `<div class="ic-icon-palette">` +
        `<button type="button" class="ic-icon-pick-btn" data-pick-icon="" title="Clear slot">Clear slot</button>
        <button type="button" class="ic-icon-pick-btn" data-draw-custom>Create custom icon</button>` +
        libraryIconOptions().map((opt) =>
          `<button type="button" class="ic-icon-pick-btn" data-pick-icon="${esc(opt.id)}">${appLogo(opt.id, 16)}<span>${esc(opt.label)}</span></button>`
        ).join("") +
        `</div>`
      ) : "";
      const key = custom ? encodeBlueprintGlyph(custom.color, custom.pixels) : "";
      const editor = custom ? `<fieldset class="ic-blueprint-glyph-editor">
        <legend>Custom icon for slot ${activeSlot+1}</legend>
        <p>Draw an 8 × 8 icon, or turn a local static PNG into a simple one-colour mark. The original image is not saved.</p>
        <div class="ic-glyph-tools"><label>Colour <select data-glyph-color>${Object.keys(glyphPalette).map(c =>
          `<option value="${c}"${c===custom.color?" selected":""}>${names[c]}</option>`).join("")}</select></label>
          <label>Import PNG <input data-glyph-import type="file" accept=".png,image/png"></label></div>
        <div class="ic-glyph-workspace">
          <div class="ic-glyph-grid" role="group" aria-label="Icon pixels. Arrow keys move, Space toggles." style="--glyph-fill:${glyphPalette[custom.color][1]}">
            ${custom.pixels.map((on,i) => `<button type="button" data-glyph-pixel="${i}" tabindex="${i===paintFocus?0:-1}"
              aria-label="Pixel ${(i>>3)+1}, ${i%8+1}" aria-pressed="${on}"></button>`).join("")}
          </div>
          <div aria-label="Icon preview">${key ? appLogo(key, 32) : '<span class="ic-muted">Empty preview</span>'}</div>
        </div>
        <p data-glyph-error role="status"></p>
        <div class="ic-glyph-tools"><button type="button" data-glyph-clear class="ic-btn-xs">Clear drawing</button>
          <button type="button" data-glyph-cancel class="ic-btn-xs">Cancel</button>
          <button type="button" data-glyph-apply class="ic-btn-xs"${!key?" disabled":""}>Use icon</button></div>
      </fieldset>` : "";
      container.innerHTML = `<div class="ic-icon-slots-row">${slotBtns}<button type="button" class="ic-btn-xs" data-toggle-palette="1">${paletteOpen ? "Hide icons" : "Choose icons"}</button></div>${paletteHtml}${editor}`;
    };

    container.addEventListener("click", (e) => {
      const slotBtn = e.target.closest("[data-icon-slot]");
      if (slotBtn) {
        activeSlot = Number(slotBtn.dataset.iconSlot);
        custom = null;
        paletteOpen = true;
        render();
        return;
      }
      if (e.target.closest("[data-toggle-palette]")) {
        paletteOpen = !paletteOpen;
        if (!paletteOpen) custom = null;
        render();
        return;
      }
      if (e.target.closest("[data-draw-custom]")) {
        beginCustom();
        render();
        container.querySelector("[data-glyph-color]").focus();
        return;
      }
      const pixel = e.target.closest("[data-glyph-pixel]");
      if (pixel && custom) {
        paintFocus = Number(pixel.dataset.glyphPixel);
        custom.pixels[paintFocus] = !custom.pixels[paintFocus];
        render();
        container.querySelector(`[data-glyph-pixel="${paintFocus}"]`).focus();
        return;
      }
      if (custom && e.target.closest("[data-glyph-clear]")) {
        custom.pixels.fill(false);
        render();
        container.querySelector("[data-glyph-clear]").focus();
        return;
      }
      if (custom && e.target.closest("[data-glyph-cancel], [data-glyph-apply]")) {
        if (e.target.closest("[data-glyph-apply]")) slots[activeSlot] = encodeBlueprintGlyph(custom.color, custom.pixels);
        custom = null;
        render();
        container.querySelector(`[data-icon-slot="${activeSlot}"]`).focus();
        return;
      }
      const pick = e.target.closest("[data-pick-icon]");
      if (pick) {
        custom = null;
        slots[activeSlot] = pick.dataset.pickIcon || "";
        if (slots[activeSlot] && activeSlot < 3 && !slots[activeSlot + 1]) activeSlot += 1;
        render();
      }
    });
    container.addEventListener("keydown", (e) => {
      const pixel = e.target.closest("[data-glyph-pixel]");
      if (!pixel) return;
      const current = Number(pixel.dataset.glyphPixel);
      const column = current % 8, row = current >> 3;
      const delta = {ArrowLeft:column>0?-1:0,ArrowRight:column<7?1:0,
        ArrowUp:row>0?-8:0,ArrowDown:row<7?8:0}[e.key];
      if (delta === undefined) return;
      e.preventDefault();
      paintFocus = current + delta;
      pixel.tabIndex = -1;
      const next = container.querySelector(`[data-glyph-pixel="${paintFocus}"]`);
      next.tabIndex = 0;
      next.focus();
    });
    container.addEventListener("change", async (e) => {
      if (!custom) return;
      if (e.target.matches("[data-glyph-color]") && Object.hasOwn(glyphPalette, e.target.value)) {
        custom.color = e.target.value;
        render();
        container.querySelector("[data-glyph-color]").focus();
      } else if (e.target.matches("[data-glyph-import]") && e.target.files[0]) {
        const current = custom;
        const target = e.target;
        try {
          const pixels = await importBlueprintGlyphPng(target.files[0]);
          if (custom !== current || !target.isConnected) return;
          if (!pixels.some(Boolean)) throw new Error("No visible icon. Try a darker mark or a transparent background.");
          custom.pixels = pixels;
          render();
          container.querySelector("[data-glyph-apply]").focus();
        } catch (error) {
          if (custom === current && target.isConnected) {
            container.querySelector("[data-glyph-error]").textContent = error.message || "Could not read this PNG.";
            target.value = "";
          }
        }
      }
    });
    render();
    return {
      getIcons: () => {
        const clean = [];
        for (const s of slots) {
          if (s && !clean.includes(s)) clean.push(s);
        }
        return clean;
      },
    };
  }

  function openBookModal(book = null, { parentBookId = state.currentBookId } = {}) {
    const isEdit = Boolean(book);
    const initParent = isEdit ? (book.parent_book_id || "") : (parentBookId || "");
    const initIcons = isEdit && book.icons?.length ? book.icons : ["book"];
    $("#aux-dialog-title").textContent = isEdit ? `Edit blueprint book — ${book.name}` : "New blueprint book";
    $("#aux-dialog-body").innerHTML = `
      <p class="ic-muted">Blueprint books organise reusable blueprints and nested books visually in the library without affecting experimental behaviour.</p>
      <div class="ic-field"><label for="book-modal-name">Book name *</label><input id="book-modal-name" type="text" value="${esc(isEdit ? book.name : "")}" placeholder="e.g. Firefox"></div>
      <div class="ic-field"><label for="book-modal-parent">Parent book / library location</label><select id="book-modal-parent">${renderBookOptionsHtml(initParent, isEdit ? book.id : "")}</select></div>
      <div class="ic-field"><label>Book icons (up to 4 app or custom marks)</label><div id="book-modal-icons"></div></div>
      <div class="ic-field"><label for="book-modal-desc">Description</label><textarea id="book-modal-desc" rows="2" placeholder="Optional note about what goes in this book…">${esc(isEdit ? (book.description || "") : "")}</textarea></div>
      <div class="ic-dialog-actions" style="justify-content:${isEdit ? "space-between" : "flex-end"};">
        ${isEdit ? `<button type="button" id="book-modal-export-btn" class="ic-pill">Download book JSON</button>` : ""}
        ${isEdit ? `<button type="button" id="book-modal-del-btn" class="ic-btn-xs ic-btn-danger">Delete book</button>` : ""}
        <button type="button" id="book-modal-save-btn" class="ic-pill ic-pill-run">${isEdit ? "Save book" : "Create blueprint book"}</button>
      </div>
    `;
    const iconState = mountIconSlotPicker($("#book-modal-icons"), initIcons);
    showAuxDialog();
    $("#book-modal-name").focus();
    $("#book-modal-save-btn").onclick = async () => {
      const name = String($("#book-modal-name").value || "").trim();
      if (!name) { toast("Enter a blueprint book name.", true); return; }
      try {
        const icons = iconState.getIcons();
        const saved = await api("blueprint-books", {
          id: isEdit ? book.id : "",
          name,
          parent_book_id: String($("#book-modal-parent").value || ""),
          icons: icons.length ? icons : ["book"],
          description: String($("#book-modal-desc").value || "").trim(),
        });
        await refreshBlueprintLibrary();
        $("#aux-dialog").close();
        switchInventoryTab("blueprints");
        toast(`${isEdit ? "Updated" : "Created"} blueprint book '${saved.name}'.`);
      } catch (err) {
        toast(err.message, true);
      }
    };
    if (isEdit) {
      $("#book-modal-export-btn").onclick = async () => {
        try {
          const payload = await api(`blueprint-books/${encodeURIComponent(book.id)}/export`);
          const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
          const url = URL.createObjectURL(blob);
          const link = document.createElement("a");
          link.href = url;
          link.download = (book.name.replace(/[^a-z0-9_-]/gi, "-") || "blueprint-book") + ".pumabook.json";
          link.click();
          URL.revokeObjectURL(url);
          toast("Book downloaded. Review names, URLs and defaults before sharing.");
        } catch (err) { toast(err.message, true); }
      };
      $("#book-modal-del-btn").onclick = async () => {
        const confirmed = await confirmDestructiveDialog({
          title: "Delete blueprint book?",
          message: `Delete blueprint book '${book.name}'?`,
          detail: "Blueprints and nested books inside it will safely return to the parent library, and existing scenario instances remain pinned and intact.",
          confirmLabel: "Delete book",
          cancelLabel: "Cancel",
        });
        if (!confirmed) return;
        try {
          await api(`blueprint-books/${encodeURIComponent(book.id)}/delete`, { mode: "move_children" });
          if (state.currentBookId === book.id) state.currentBookId = book.parent_book_id || "";
          await refreshBlueprintLibrary();
          $("#aux-dialog").close();
          toast(`Deleted book '${book.name}' (contents moved to parent library).`);
        } catch (err) {
          toast(err.message, true);
        }
      };
    }
  }

  async function openInspectBlueprintModal(bpId, { starter = false } = {}) {
    let bp;
    try {
      bp = await api(`blueprints/${encodeURIComponent(bpId)}`);
    } catch (err) {
      toast(err.message, true);
      return;
    }
    const initIcons = (bp.icons && bp.icons.length) ? bp.icons : inferUniqueAppIcons((bp.steps || []).map((s) => s.app_id));
    $("#aux-dialog-title").textContent = `${bp.name} (v${bp.version})`;
    $("#aux-dialog-body").innerHTML = `
      ${starter ? "" : `<p class="ic-muted">Pinned hash: <code>${esc((bp.content_hash || "").slice(0, 14))}</code> · Rev ${Number(bp.revision || 1)}. Renaming, re-iconing, or moving preserves experimental logic and existing scenario instances.</p>
      <div class="ic-field"><label for="insp-bp-name">Blueprint name *</label><input id="insp-bp-name" type="text" value="${esc(bp.name)}"></div>
      <div class="ic-field"><label>Icons (up to 4 app or custom marks)</label><div id="insp-bp-icons"></div></div>
      <div class="ic-field"><label for="insp-bp-book">Book location</label><select id="insp-bp-book">${renderBookOptionsHtml(bp.book_id || "")}</select></div>
      ` }
      <section class="ic-bp-preview" aria-label="Blueprint preview">
        <h3>Before you place it</h3>
        <p>${esc(bp.description || "Add a reusable copy of these actions to your plan.")}</p>
        <dl>
          <dt>Phones needed</dt><dd>${(bp.roles || []).map(r => esc(r.label || r.id)).join(", ") || "None specified"}</dd>
          <dt>Plan inputs</dt><dd>${(bp.exposed_params || []).map(p => esc(p.label || p.name) +
            (starter && p.kind === "url" && p.default ? ": <code>" + esc(p.default) + "</code>" : (p.required ? " (required)" : ""))
          ).join(starter ? "<br>" : ", ") || "None"}</dd>
          <dt>Internal connections</dt><dd>${(bp.edges || []).map(e => {
            const title = id => (bp.steps || []).find(step => step.id === id)?.label || id;
            return esc(title(e.from)) + " to " + esc(title(e.to));
          }).join("; ") || "None"}</dd>
        </dl>
        ${bp.import_source?.blueprint_id ? `<details class="ic-rec-disclosure"><summary>Source of imported blueprint</summary>
          <p>Supplied source: ${esc(bp.import_source.blueprint_id)} · version ${esc(bp.import_source.version || "not supplied")} · revision ${esc(bp.import_source.revision || "not supplied")}. This is not a signed origin.</p></details>` : ""}
        ${starter ? "<p>Add the draft, then choose a test phone and review the URLs in its block. You can plan before a phone is connected.</p>" : ""}
      </section>
      <div class="ic-field"><label>Internal actions (${(bp.steps || []).length})</label>
        <div class="ic-bp-steps" style="margin-top:4px;">${(bp.steps || []).map((st, idx) =>
          `<div class="ic-bp-step-row"><span><strong>${idx + 1}.</strong> ${esc(st.label || st.action_id)}</span><span class="ic-muted ic-with-logo">${appLogo(st.app_id, 14)}<span>${esc(st.app_id)} · ${esc(st.role_id)}</span></span></div>`
        ).join("")}</div>
      </div>
      ${starter ? `<div class="ic-dialog-actions"><button type="button" id="insp-bp-place-btn" class="ic-pill">Add draft to canvas</button></div>` : `
      <div class="ic-dialog-actions" style="justify-content:space-between;flex-wrap:wrap;gap:6px;">
        <div style="display:flex;gap:6px;flex-wrap:wrap;">
          <button type="button" id="insp-bp-dup-btn" class="ic-pill">Duplicate</button>
          <button type="button" id="insp-bp-exp-btn" class="ic-pill">Export</button>
          <button type="button" id="insp-bp-trials-btn" class="ic-pill">Preview trial rows</button>
          <button type="button" id="insp-bp-del-btn" class="ic-btn-xs ic-btn-danger">Delete</button>
        </div>
        <div style="display:flex;gap:6px;">
          <button type="button" id="insp-bp-place-btn" class="ic-pill">Add to canvas</button>
          <button type="button" id="insp-bp-save-btn" class="ic-pill ic-pill-run">Save details</button>
        </div>
      </div>
      ` }
    `;
    const iconState = starter ? null : mountIconSlotPicker($("#insp-bp-icons"), initIcons);
    showAuxDialog();

    if (!starter) {
    $("#insp-bp-save-btn").onclick = async () => {
      const newName = String($("#insp-bp-name").value || "").trim();
      if (!newName) { toast("Blueprint name is required.", true); return; }
      const targetBook = String($("#insp-bp-book").value || "");
      try {
        await api(`blueprints/${encodeURIComponent(bp.id)}/meta`, {
          name: newName,
          icons: iconState.getIcons(),
        });
        if (targetBook !== (bp.book_id || "")) {
          await api(`blueprints/${encodeURIComponent(bp.id)}/move`, { book_id: targetBook });
        }
        await refreshBlueprintLibrary();
        $("#aux-dialog").close();
        toast(`Updated '${newName}'.`);
      } catch (err) {
        toast(err.message, true);
      }
    };
    $("#insp-bp-dup-btn").onclick = async () => {
      try {
        const dup = await api(`blueprints/${encodeURIComponent(bp.id)}/duplicate`, {});
        await refreshBlueprintLibrary();
        $("#aux-dialog").close();
        toast(`Duplicated blueprint '${dup.name}'.`);
      } catch (err) {
        toast(err.message, true);
      }
    };
    $("#insp-bp-trials-btn").onclick = () => openBlueprintTrialPreview(bp, { onBack: () => void openInspectBlueprintModal(bp.id, { starter }) });
    $("#insp-bp-exp-btn").onclick = () => {
      void openExportBlueprintModal(bp.id, 0, { onBack: () => void openInspectBlueprintModal(bp.id, { starter }) });
    };
    }
    $("#insp-bp-place-btn").onclick = () => {
      if (guardMatchingRunOverlayEdit("add blueprint node")) return;
      if (lanePlacementView()) {
        $("#aux-dialog").close();
        placePhoneLaneItem(state.phoneLanePlacement, { kind: "blueprint", bpId: bp.id }, { keyboard: true });
        return;
      }
      const rect = $("#canvas-viewport").getBoundingClientRect();
      const offset = (state.scenario.nodes.length % 5) * 28;
      const pt = screenToCanvas(rect.left + rect.width * 0.40 + offset, rect.top + rect.height * 0.38 + offset);
      spawnBlueprintNode(bp, pt.x, pt.y, "", { leaveRolesBlank: starter });
      $("#aux-dialog").close();
    };
    if (!starter) $("#insp-bp-del-btn").onclick = async () => {
      const confirmed = await confirmDestructiveDialog({
        title: "Delete library blueprint?",
        message: `Delete library blueprint '${bp.name}'?`,
        detail: "Pinned scenario instances on existing canvases will not be affected.",
        confirmLabel: "Delete blueprint",
        cancelLabel: "Cancel",
      });
      if (!confirmed) return;
      try {
        await api(`blueprints/${encodeURIComponent(bp.id)}/delete`, {});
        await refreshBlueprintLibrary();
        $("#aux-dialog").close();
        toast(`Deleted blueprint '${bp.name}'.`);
      } catch (err) {
        toast(err.message, true);
      }
    };
  }

  function openBlueprintTrialPreview(bp, { onBack } = {}) {
    const dialog = $("#aux-dialog");
    const roles = bp.roles || [], params = bp.exposed_params || [];
    const choices = '<option value="">Choose a test phone</option>' +
      state.devices.map(d => `<option value="${esc(d.id)}">${esc(phoneDisplayName(d, state.devices))}</option>`).join("");
    $("#aux-dialog-title").textContent = "Preview two trial rows";
    $("#aux-dialog-body").innerHTML = `${typeof onBack === "function" ? '<div style="margin-bottom:8px;"><button type="button" id="trial-preview-back-btn" class="ic-btn-xs">← Back to blueprint</button></div>' : ""}
      <p>Check two explicit rows against this saved revision. No campaign or run is created.</p>
      <p><strong>${esc(bp.name)}</strong> · revision ${esc(bp.revision)}</p>
      <div class="ic-field"><label for="trial-preview-seed">Seed</label><input id="trial-preview-seed" type="number" min="0" max="2147483647" value="1"></div>
      ${[1,2].map(index=>`<fieldset class="ic-field"><legend>Trial ${index}</legend>
        ${roles.map((r,i) => `<label for="trial-r-${index}-${i}">${esc(r.label || r.id)}</label><select id="trial-r-${index}-${i}">${choices}</select>`).join("")}
        ${params.map((x,i) => `<label for="trial-p-${index}-${i}">${esc(x.label || x.name)}</label><input id="trial-p-${index}-${i}" value="${esc(x.default ?? "")}">`).join("")}</fieldset>`).join("")}
      <button type="button" id="trial-preview-submit" class="ic-pill">Check these rows</button>
      <p id="trial-preview-status" role="status"></p><ol id="trial-preview-rows"></ol>
      ${state.config?.preview ? '<button type="button" id="trial-preview-stage" class="ic-pill" hidden>Save paused rehearsal queue</button>' : ""}`;
    if (typeof onBack === "function") $("#trial-preview-back-btn").onclick = onBack;
    const status = $("#trial-preview-status"), rows = $("#trial-preview-rows"), submit = $("#trial-preview-submit");
    const stageButton = $("#trial-preview-stage");
    const clear = () => {
      status.textContent = ""; rows.replaceChildren();
      if (stageButton) { stageButton.hidden = true; stageButton.onclick = null; }
    };
    let edits = 0;
    for (const field of $("#aux-dialog-body").querySelectorAll("input,select")) {
      field.addEventListener("input", () => { edits++; clear(); });
      field.addEventListener("change", () => { edits++; clear(); });
    }
    submit.onclick = async () => {
      const version = edits;
      submit.disabled = true;
      clear();
      try {
        const request = {
          blueprint_id: bp.id, revision: bp.revision, content_hash: bp.content_hash,
          seed: $("#trial-preview-seed").valueAsNumber,
          rows: [1,2].map(index=>({
            role_bindings: Object.fromEntries(roles.map((r,i)=>[r.id,$(`#trial-r-${index}-${i}`).value])),
            param_values: Object.fromEntries(params.map((param,i)=>[param.name,$(`#trial-p-${index}-${i}`).value])),
          })),
        };
        const result = await api("campaigns/preview-rows", request);
        if (!status.isConnected || !dialog.open || edits !== version) return;
        status.textContent = "Preview only · no live check or execution approval. Preview SHA-256: " + result.preview_sha256;
        if (stageButton) {
          stageButton.hidden = false;
          stageButton.onclick = async () => {
            stageButton.disabled = true;
            try {
              const queued = await api("trial-queues", {request, fingerprint: result.preview_sha256});
              if (status.isConnected && dialog.open && edits === version) await openTrialQueues(queued.id);
            } catch (err) { if (status.isConnected && edits === version) status.textContent = err.message; }
            finally { stageButton.disabled = false; }
          };
        }
        for (const trial of result.trials) {
          const item = document.createElement("li");
          item.textContent = "Trial " + trial.row + " · seed " + trial.plan.seed + " · " +
            trial.bindings.steps.map(x => x.label + " on " + (x.phone?.label || "unassigned")).join("; ");
          rows.append(item);
        }
      } catch (err) { if (status.isConnected && edits === version) status.textContent = err.message; }
      finally { submit.disabled = false; }
    };
  }

  async function openTrialQueues(id = "") {
    const body = $("#aux-dialog-body");
    $("#aux-dialog-title").textContent = "Demo trial queues";
    body.innerHTML = '<p>Local rehearsal only. No phone, PUMA action or outcome check runs here.</p><div id="trial-queue-view" aria-live="polite">Loading…</div>';
    const view = $("#trial-queue-view");
    try {
      const data = await api(id ? `trial-queues/${encodeURIComponent(id)}` : "trial-queues");
      if (!view.isConnected) return;
      view.replaceChildren();
      const add = (tag, value) => {
        const el = document.createElement(tag);
        el.textContent = value;
        view.append(el);
        return el;
      };
      const button = (label, fn) => {
        const el = add("button", label);
        el.type = "button"; el.className = "ic-pill";
        el.onclick = fn;
        return el;
      };
      if (!id) {
        if (!data.length) add("p", "No trials saved. Preview trial rows from the Blueprints tab.");
        for (const row of data) button(`${row.created} · ${row.state} · ${row.id.slice(0,8)}`, () => openTrialQueues(row.id));
        return;
      }
      button("All Demo trial queues", () => openTrialQueues());
      add("h3", `Queue ${id.slice(0,8)} · ${data.state}`);
      add("p", `Revision ${data.preview.revision} · seed ${data.preview.seed} · ${data.receipts.length}/${data.preview.trials.length} rehearsal receipts`);
      add("p", "Reviewed plan SHA-256: " + data.fingerprint);
      for (const trial of data.preview.trials) {
        add("p", `Trial ${trial.row} · seed ${trial.plan.seed} · ` +
          trial.bindings.steps.map((step) => step.label + " on " + (step.phone?.label || "unassigned")).join("; "));
      }
      for (const receipt of data.receipts) add("p", `Trial ${receipt.trial_number} receipt ${receipt.receipt_id} · No device observation`);
      if (data.state === "uncertain") add("p", "A rehearsal was interrupted. Review the local receipt before continuing; nothing will be retried automatically.");
      if (data.state === "held") add("p", "No receipt established the interrupted attempt. The original queue is held and cannot be resumed.");
      if (data.schedule) add("p", "Next due: " + data.schedule.deadline + " UTC · local rehearsal only");
      button("Refresh status", () => openTrialQueues(id));
      const commands = {paused: [["Resume queue","resume"]], ready: [["Pause queue","pause"],["Rehearse next row","rehearse-next"]],
                        scheduled: [["Pause and cancel timed schedule","pause"]],
                        uncertain: [["Review interruption","review-interruption"]]};
      const error = add("p", "");
      for (const [label, command] of commands[data.state] || []) {
        const el = button(label, async () => {
          const enabled = [...view.querySelectorAll("button:not(:disabled)")];
          enabled.forEach(x => { x.disabled = true; });
          try {
            await api(`trial-queues/${encodeURIComponent(id)}`, {command, expected_event: data.events.at(-1).seq});
            if (view.isConnected) await openTrialQueues(id);
          } catch (err) {
            if (view.isConnected) error.textContent = err.message;
          } finally { enabled.forEach(x => { x.disabled = false; }); }
        });
      }
      if (data.state === "paused" || data.state === "ready") {
        const form = add("fieldset","");
        const field = (name, value) => {
          const label = document.createElement("label");
          label.textContent = name + " ";
          const input = document.createElement("input");
          Object.assign(input,{type:"number",min:"5",max:"3600",step:"1",value});
          label.append(input);
          form.append(label);
          return input;
        };
        const delay = field("Start in seconds","30");
        const spacing = field("Seconds between rows","15");
        form.append(button("Arm timed Demo rehearsal", async () => {
          try {
            await api(`trial-queues/${encodeURIComponent(id)}`, {command:"arm-schedule",
              delay:delay.valueAsNumber,spacing:spacing.valueAsNumber,expected_event:data.events.at(-1).seq});
            if (view.isConnected) await openTrialQueues(id);
          } catch (err) { if (view.isConnected) error.textContent = err.message; }
        }));
      }
      const details = add("details", "");
      const summary = document.createElement("summary");
      summary.textContent = "Exact saved plan, receipts and queue history";
      const content = document.createElement("pre");
      content.className = "ic-log-pre";
      content.textContent = JSON.stringify({plan: data.preview, receipts: data.receipts, history: data.events}, null, 2);
      details.append(summary, content);
    } catch (err) { if (view.isConnected) view.textContent = err.message; }
  }

  async function openExportBlueprintModal(bpId, revision = 0, { onBack } = {}) {
    try {
      const data = await api(`blueprints/${encodeURIComponent(bpId)}/export${revision ? `?revision=${revision}` : ""}`);
      const jsonTxt = JSON.stringify(data.package, null, 2);
      $("#aux-dialog-title").textContent = `Export blueprint — ${data.package.blueprint.name}`;
      $("#aux-dialog-body").innerHTML = `
        ${typeof onBack === "function" ? `<div style="margin-bottom:8px;"><button type="button" id="exp-bp-back-btn" class="ic-btn-xs">← Back to blueprint</button></div>` : ""}
        <p class="ic-muted">Portable PUMA Blueprint (<code>${esc(data.package.format || data.package.schema || "puma-blueprint-v1")}</code>). Secrets and write permissions are removed on export.</p>
        <div class="ic-field"><label for="exp-bp-string">Portable blueprint string (Factorio-style)</label>
          <textarea id="exp-bp-string" class="ic-bp-string-box" rows="3" readonly>${esc(data.blueprint_string)}</textarea>
        </div>
        <div class="ic-dialog-actions" style="justify-content:flex-start;">
          <button type="button" id="exp-bp-copy-btn" class="ic-pill">Copy string</button>
          <button type="button" id="exp-bp-dl-btn" class="ic-pill ic-pill-run">Download .json</button>
        </div>
        <details class="ic-step-details"><summary>JSON package preview</summary><pre class="ic-log-pre" style="max-height:220px;">${esc(jsonTxt)}</pre></details>
      `;
      showAuxDialog();
      if (typeof onBack === "function") $("#exp-bp-back-btn").onclick = onBack;
      $("#exp-bp-copy-btn").onclick = async () => {
        try { await navigator.clipboard.writeText(data.blueprint_string); } catch { /* ok */ }
        toast("Copied PUMABP1 blueprint string.");
      };
      $("#exp-bp-dl-btn").onclick = () => {
        const blob = new Blob([jsonTxt], { type: "application/json" });
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `${(data.package.blueprint.name || "blueprint").replace(/[^a-z0-9_-]/gi, "_")}-v${data.package.blueprint.version}.puma-bp.json`;
        a.click();
      };
    } catch (err) {
      toast(err.message, true);
    }
  }

  function openImportBlueprintModal() {
    const bookOpts = renderBookOptionsHtml(state.currentBookId || "");
    $("#aux-dialog-title").textContent = "Import blueprint or book";
    $("#aux-dialog-body").innerHTML = `
      <p class="ic-muted">Paste a blueprint string, or select a Blueprint or book JSON file. A book is checked and previewed before it is added. No import runs anything.</p>
      <section class="ic-form-section">
        <div class="ic-field"><label for="imp-bp-book">Target blueprint book</label><select id="imp-bp-book">${bookOpts}</select></div>
        <div class="ic-field"><label for="imp-bp-payload">Blueprint string or JSON</label><textarea id="imp-bp-payload" class="ic-bp-string-box" rows="6" placeholder="PUMABP1:… or { &quot;format&quot;: &quot;puma-blueprint-v1&quot;, … }"></textarea></div>
        <div class="ic-field"><label for="imp-bp-file">Or load .json file</label><input id="imp-bp-file" class="puma-file-input" type="file" accept=".json,application/json"></div>
        <div id="imp-bp-warn" class="ic-fail-banner" hidden></div>
        <div id="imp-book-review" aria-live="polite"></div>
        <div class="ic-dialog-actions">
          <button type="button" id="imp-bp-submit-btn" class="ic-pill ic-pill-run">Inspect or import</button>
        </div>
      </section>
    `;
    showAuxDialog();
    const input = $("#imp-bp-payload");
    const destination = $("#imp-bp-book");
    const bookReview = $("#imp-book-review");
    const warnEl = $("#imp-bp-warn");
    const clearImportWarn = () => { if (warnEl) { warnEl.textContent = ""; warnEl.hidden = true; } };
    const clearBookReview = () => { bookReview.replaceChildren(); clearImportWarn(); };
    input.addEventListener("input", clearBookReview);
    destination.addEventListener("change", clearBookReview);
    $("#imp-bp-file").onchange = async (ev) => {
      const f = ev.target.files?.[0];
      clearBookReview();
      input.value = "";
      if (!f) return;
      if (f.size > 4 * 1024 * 1024) { toast("Choose a JSON file up to 4 MiB.", true); return; }
      try {
        const text = await f.text();
        if (input.isConnected && ev.target.files?.[0] === f) input.value = text;
      } catch (err) { toast(err.message, true); }
    };
    $("#imp-bp-submit-btn").onclick = async () => {
      clearImportWarn();
      const raw = String($("#imp-bp-payload").value || "").trim();
      if (!raw) { toast("Paste a blueprint string or JSON first.", true); return; }
      let payload = raw;
      if (raw.startsWith("{")) {
        try { payload = JSON.parse(raw); } catch (e) { toast(`Invalid JSON: ${e.message}`, true); return; }
      }
      try {
        if (payload?.format === "puma-blueprint-book-v1") {
          const parent = destination.value;
          const current = () => input.isConnected && $("#aux-dialog").open &&
            input.value.trim() === raw && destination.value === parent;
          const request = { package: payload, parent_book_id: parent };
          const preview = await api("blueprint-books/import", { ...request, inspect_only: true });
          if (!current()) return;
          bookReview.innerHTML = `<h3>${esc(preview.root_name)}</h3>
            <p>${preview.book_count} books · ${preview.blueprint_count} blueprints. Review this hierarchy before making a copy.</p><ul>
            ${(preview.paths || []).map(path => `<li>${esc(path.join(" / "))}</li>`).join("")}</ul>
            ${preview.warnings?.length ? `<ul>${preview.warnings.map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
            <button type="button" id="imp-book-confirm" class="ic-pill">Import book as new copies</button>`;
          $("#imp-book-confirm").onclick = async (event) => {
            if (!current()) return;
            clearImportWarn();
            const button = event.currentTarget;
            button.disabled = true;
            try {
              const imported = await api("blueprint-books/import", { ...request, inspect_only: false });
              state.currentBookId = imported.book_id;
              state.bpSearch = "";
              await refreshBlueprintLibrary();
              $("#aux-dialog").close();
              switchInventoryTab("blueprints");
              toast("Book imported as new copies. No actions were run.");
            } catch (err) {
              const warning = $("#imp-bp-warn");
              if (warning) { warning.textContent = err.message; warning.hidden = false; }
            } finally { button.disabled = false; }
          };
          return;
        }
        const res = await api("blueprints/import", { payload, book_id: destination.value });
        await refreshBlueprintLibrary();
        switchInventoryTab("blueprints");
        $("#aux-dialog").close();
        const extra = res.stripped_authorisations ? " (write permissions cleared on import)" : "";
        toast(`Imported blueprint '${res.blueprint.name}'${extra}.`);
      } catch (err) {
        const wb = $("#imp-bp-warn");
        if (wb) { wb.textContent = err.message; wb.hidden = false; }
      }
    };
  }

  async function openBlueprintDiffModal(nodeId) {
    const node = state.scenario.nodes.find((n) => n.id === nodeId && n.kind === "blueprint");
    if (!node?.blueprint) return;
    const bpId = node.blueprint.blueprint_id;
    try {
      const diff = await api(`blueprints/${encodeURIComponent(bpId)}/diff`, { pinned_snapshot: node.blueprint.pinned_snapshot || {} });
      $("#aux-dialog-title").textContent = `${node.label} — Blueprint version update`;
      $("#aux-dialog-body").innerHTML = `
        <p class="ic-muted">Comparing pinned instance snapshot against the latest saved library revision.</p>
        <table class="ic-inh-table">
          <tbody>
            <tr><td><strong>Pinned version</strong></td><td>v${esc(diff.pinned_version)} (rev ${diff.pinned_revision}) · <code>${esc((diff.pinned_hash || "").slice(0, 12))}</code></td></tr>
            <tr><td><strong>Latest library</strong></td><td>v${esc(diff.latest_version)} (rev ${diff.latest_revision}) · <code>${esc((diff.latest_hash || "").slice(0, 12))}</code></td></tr>
            <tr><td><strong>Summary</strong></td><td>${esc((diff.summary || []).join("; ") || "Up to date")}</td></tr>
          </tbody>
        </table>
        ${diff.added_steps?.length ? `<div class="ic-field"><label>Added actions</label><div>${diff.added_steps.map((s) => `<code>${esc(s)}</code>`).join(", ")}</div></div>` : ""}
        ${diff.removed_steps?.length ? `<div class="ic-field"><label>Removed actions</label><div>${diff.removed_steps.map((s) => `<code>${esc(s)}</code>`).join(", ")}</div></div>` : ""}
        ${diff.added_params?.length ? `<div class="ic-field"><label>New parameters</label><div>${diff.added_params.map((s) => `<code>${esc(s)}</code>`).join(", ")}</div></div>` : ""}
        <div class="ic-dialog-actions">
          <button type="button" id="bp-diff-cancel" class="ic-btn-xs">Keep pinned v${esc(diff.pinned_version)}</button>
          ${diff.has_update ? `<button type="button" id="bp-diff-upgrade" class="ic-pill ic-pill-run">Upgrade to v${esc(diff.latest_version)}</button>` : ""}
        </div>
      `;
      showAuxDialog();
      $("#bp-diff-cancel").onclick = () => $("#aux-dialog").close();
      $("#bp-diff-upgrade")?.addEventListener("click", async () => {
        try {
          const updatedScn = await api("scenarios/upgrade-blueprint", { scenario: state.scenario, node_id: nodeId });
          snapshotHistory();
          state.scenario = {...updatedScn, id: state.scenario.id, revision: state.scenario.revision};
          $("#aux-dialog").close();
          closeNodeCard();
          renderCanvas();
          scheduleValidation(20);
          toast(`Upgraded '${node.label}' to latest blueprint snapshot.`);
        } catch (err) { toast(err.message, true); }
      });
    } catch (err) {
      toast(err.message, true);
    }
  }

  return { refreshBlueprintLibrary, openSaveBlueprintModal, openBookModal, openInspectBlueprintModal,
    openTrialQueues, openExportBlueprintModal, openImportBlueprintModal, openBlueprintDiffModal };
}
