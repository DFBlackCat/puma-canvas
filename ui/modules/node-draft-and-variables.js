import { esc } from "/modules/text.js";
import { appLogo } from "/icons.js";

export function createNodeDraftControls({ $, state, RECIPIENT_FIELDS, applyCamera, deviceById }) {
  function snapshotNodeCardForm(form = $("#node-config-form")) {
    if (!form || !form.dataset.nodeId) return "";
    const pairs = [];
    for (const [k, v] of new FormData(form).entries()) {
      pairs.push([k, String(v)]);
    }
    pairs.sort((a, b) => (a[0] === b[0] ? a[1].localeCompare(b[1]) : a[0].localeCompare(b[0])));
    const overrides = Array.from(form._activeOverrides || []).sort();
    return JSON.stringify({ pairs, overrides });
  }

  function isNodeCardDirty() {
    const card = $("#node-card");
    const form = $("#node-config-form");
    if (!card || card.hidden || !form || !form.dataset.nodeId || form._initialCardSnapshot === undefined) {
      return false;
    }
    if (form._removedUnavailable && form._removedUnavailable.size > 0) return true;
    return snapshotNodeCardForm(form) !== form._initialCardSnapshot;
  }

  function syncNodeCardDirtyIndicator() {
    const dirty = isNodeCardDirty();
    const pill = $("#node-card-dirty-pill");
    if (pill) pill.hidden = !dirty;
    if (!dirty) {
      const bar = $("#node-card-dirty-bar");
      if (bar) {
        bar.hidden = true;
        bar.replaceChildren();
      }
    }
  }

  function captureNodeCardCleanSnapshot() {
    const form = $("#node-config-form");
    if (!form) return;
    form._initialCardSnapshot = snapshotNodeCardForm(form);
    form._afterApplyCallback = null;
    syncNodeCardDirtyIndicator();
  }

  function closeNodeCard({ restoreFocus = false, afterApplying = false } = {}) {
    const prevNodeId = state.activeConfigNodeId;
    state.nodeConfigRequest += 1;
    const card = $("#node-card");
    const projectionLane = card?.dataset.projectionLane;
    if (card) {
      card.hidden = true;
      delete card.dataset.projectionLane;
    }
    const bar = $("#node-card-dirty-bar");
    if (bar) {
      bar.hidden = true;
      bar.replaceChildren();
    }
    const pill = $("#node-card-dirty-pill");
    if (pill) pill.hidden = true;
    const form = $("#node-config-form");
    if (form) {
      delete form._initialCardSnapshot;
      delete form._afterApplyCallback;
    }
    for (const id of ["var-picker-pop", "override-picker-pop", "card-more-pop"]) {
      $(`#${id}`)?.setAttribute("hidden", "");
    }
    $("#node-card-more")?.setAttribute("aria-expanded", "false");
    state.activeConfigNodeId = "";
    if (prevNodeId && projectionLane !== undefined && (restoreFocus || afterApplying)) {
      // Apply can rebuild the lanes synchronously. Resolve the originating card
      // after the rebuild; if it moved, focus its new lane rather than a stale button.
      queueMicrotask(() => {
        if (!card?.hidden) return;
        const node = CSS.escape(prevNodeId);
        const projection = $("#plan-projection");
        if (projection && !projection.hidden) {
          const button = `[data-projection-node="${node}"]`;
          ($(button + `[data-projection-lane="${CSS.escape(projectionLane)}"]`, projection) ||
            $(button, projection) || $("#plan-projection-title"))?.focus();
        } else {
          ($(`.ic-node[data-node-id="${node}"]`) || $('[data-plan-view=""]'))?.focus();
        }
      });
    } else if (restoreFocus && prevNodeId) {
      $(`.ic-node[data-node-id="${CSS.escape(prevNodeId)}"]`)?.focus();
    }
  }

  function requestCloseNodeCard(onClosed = null, { force = false, restoreFocus = false } = {}) {
    const card = $("#node-card");
    const form = $("#node-config-form");
    if (!card || card.hidden) {
      if (typeof onClosed === "function") onClosed();
      return;
    }
    if (force || !isNodeCardDirty()) {
      closeNodeCard({ restoreFocus: restoreFocus && typeof onClosed !== "function" });
      if (typeof onClosed === "function") onClosed();
      return;
    }
    const bar = $("#node-card-dirty-bar");
    if (!bar) {
      closeNodeCard({ restoreFocus: restoreFocus && typeof onClosed !== "function" });
      if (typeof onClosed === "function") onClosed();
      return;
    }
    bar.innerHTML =
      `<span>Unapplied action configuration edits. Apply changes or discard them before closing?</span>` +
      `<div class="ic-node-dirty-actions">` +
        `<button type="button" id="node-dirty-keep-btn" class="ic-btn-xs">Keep editing</button>` +
        `<button type="button" id="node-dirty-discard-btn" class="ic-btn-xs ic-pill-danger">Discard edits</button>` +
        `<button type="button" id="node-dirty-apply-btn" class="ic-btn-xs ic-btn-primary-xs">Apply &amp; close</button>` +
      `</div>`;
    bar.hidden = false;
    $("#node-dirty-keep-btn", bar).onclick = () => {
      bar.hidden = true;
      bar.replaceChildren();
    };
    $("#node-dirty-discard-btn", bar).onclick = () => {
      closeNodeCard({ restoreFocus: restoreFocus && typeof onClosed !== "function" });
      if (typeof onClosed === "function") onClosed();
    };
    $("#node-dirty-apply-btn", bar).onclick = () => {
      if (!form) return;
      form._afterApplyCallback = typeof onClosed === "function" ? onClosed : null;
      form._restoreFocusOnApply = Boolean(restoreFocus && typeof onClosed !== "function");
      form.requestSubmit();
    };
    $("#node-dirty-keep-btn", bar)?.focus();
  }

  function revealEditedNode(nodeId) {
    const node = $(`.ic-node[data-node-id="${CSS.escape(nodeId)}"]`);
    const board = $("#canvas-viewport");
    if (!node || !board || board.classList.contains("ic-projecting")) return;
    const box = node.getBoundingClientRect();
    const view = board.getBoundingClientRect();
    const pad = 18;
    const left = box.left < view.left + pad && box.width < view.width - pad * 2;
    const above = box.top < view.top + pad && box.height < view.height - pad * 2;
    const dx = left ? view.left + pad - box.left : Math.min(0, view.right - pad - box.right);
    const dy = above ? view.top + pad - box.top : Math.min(0, view.bottom - pad - box.bottom);
    if (!dx && !dy) return;
    state.panX += dx;
    state.panY += dy;
    applyCamera();
  }

  function positionInspectorPopover(pop, anchor) {
    const dock = $(".ic-inspector-dock");
    if (!dock || !pop || !anchor) return;
    const area = dock.getBoundingClientRect();
    const control = anchor.getBoundingClientRect();
    const maxHeight = Math.max(112, area.height - 24);
    pop.hidden = false;
    pop.style.maxHeight = `${Math.min(330, maxHeight)}px`;
    const limit = area.height - pop.offsetHeight - 12;
    const below = control.bottom - area.top + 6;
    const above = control.top - area.top - pop.offsetHeight - 6;
    const top = below > limit && above >= 12 ? above : below;
    pop.style.top = `${Math.round(Math.max(12, Math.min(limit, top)))}px`;
  }

  function setInventoryOpen(open) {
    const inventory = $("#inventory");
    const button = $("#inventory-toggle");
    const viewport = $("#canvas-viewport");
    const wasLeft = viewport.getBoundingClientRect().left;
    inventory.hidden = !open;
    const shift = wasLeft - viewport.getBoundingClientRect().left;
    if (shift) { state.panX += shift; applyCamera(); }
    button.setAttribute("aria-expanded", String(open));
    button.textContent = open ? "Hide actions" : "Show actions";
  }

  function clientTypeCompatible(sourceType, targetKind, fullTokenOnly = true) {
    if (sourceType === "none") return { ok: false, reason: "Does not expose an output." };
    if (!fullTokenOnly) {
      if (["text", "multiline"].includes(targetKind)) return { ok: true, reason: "" };
      if (targetKind === "url" && ["string", "url", "integer", "scalar_field"].includes(sourceType)) return { ok: true, reason: "" };
      return { ok: false, reason: `Cannot interpolate into ${targetKind}.` };
    }
    if (["text", "multiline"].includes(targetKind)) return { ok: true, reason: "" };
    if (targetKind === "url") return ["url", "string", "scalar_field"].includes(sourceType) ? { ok: true, reason: "" } : { ok: false, reason: `Incompatible (${sourceType} → URL)` };
    if (targetKind === "integer") return ["integer", "scalar_field"].includes(sourceType) ? { ok: true, reason: "" } : { ok: false, reason: `Incompatible (${sourceType} → integer)` };
    if (targetKind === "number") return ["integer", "number", "scalar_field"].includes(sourceType) ? { ok: true, reason: "" } : { ok: false, reason: `Incompatible (${sourceType} → number)` };
    if (targetKind === "boolean") return ["boolean", "scalar_field"].includes(sourceType) ? { ok: true, reason: "" } : { ok: false, reason: `Incompatible (${sourceType} → boolean)` };
    if (targetKind === "choice") return ["string", "scalar_field"].includes(sourceType) ? { ok: true, reason: "" } : { ok: false, reason: `Incompatible (${sourceType} → choice)` };
    if (targetKind === "json") return ["json", "list", "string", "scalar_field"].includes(sourceType) ? { ok: true, reason: "" } : { ok: false, reason: `Incompatible (${sourceType} → JSON)` };
    return { ok: true, reason: "" };
  }

  const FILE_LIKE_FIELDS = new Set([
    "attachment", "attachment_path", "file_path", "source_path", "destination_path",
    "gpx_file", "media_path", "filename", "filenames", "folder_path",
    "directory_name", "photo_dir_name",
  ]);

  function isFileLikeField(fieldName, appId = "") {
    if (fieldName === "destination") return appId !== "google_maps";
    return FILE_LIKE_FIELDS.has(fieldName);
  }

  function autosizeTokenInput(inp) {
    if (!inp || inp.tagName === "SELECT") return;
    if (inp.tagName === "TEXTAREA") {
      const valLen = (inp.value || inp.placeholder || "").length;
      inp.style.width = `${Math.max(16, Math.min(34, valLen + 2))}ch`;
      inp.rows = (inp.value || "").includes("\n") || valLen > 34 ? 2 : 1;
      return;
    }
    const txt = inp.value || inp.placeholder || "";
    const isNum = inp.inputMode === "numeric" || inp.inputMode === "decimal";
    const isUrl = inp.inputMode === "url";
    const minW = isNum ? 2.4 : isUrl ? 18 : 11;
    const maxW = isNum ? 10 : 32;
    inp.style.width = `${Math.max(minW, Math.min(maxW, txt.length + 1.6))}ch`;
  }

  function describeFieldSource(bareName, val, resolved, isRequired = false) {
    const s = String(val ?? "").trim();
    const marker = resolved?.variables?.test_marker_slots?.[bareName];
    if (marker && s === `{{${marker.token}}}`) {
      return { kind: "generated", icon: "#", label: "Test marker", cls: "ic-src-scenario", title: "New searchable value for each run" };
    }
    if (/^\{\{node\.[^}]+\}\}$/.test(s) || /^\{\{peer\.[^}]+\}\}$/.test(s)) {
      return { kind: "magic", icon: "✦", label: "Magic Var", cls: "ic-src-magic", title: "Magic Variable (upstream output or peer device)" };
    }
    if (/^\{\{bp_in\.[^}]+\}\}$/.test(s)) {
      return { kind: "scenario", icon: "◈", label: "Blueprint", cls: "ic-src-scenario", title: "Blueprint parameter" };
    }
    if (/^\{\{[^}]+\}\}$/.test(s)) {
      return { kind: "scenario", icon: "◈", label: "Scenario", cls: "ic-src-scenario", title: "Scenario / generated token" };
    }
    const src = resolved?.sources?.[`in:${bareName}`];
    const eff = resolved?.inputs?.[bareName] ?? "";
    const inheritedSources = [
      "app_profile", "device_profile", "persona", "persona_handle",
      "device_account", "recipient", "device_default", "schema_default", "scenario_default",
    ];
    if (s !== "" && src && inheritedSources.includes(src.source) && s === String(eff)) {
      return { kind: "inherited", icon: "↳", label: "Inherited", cls: "ic-src-inherited", title: src.label || "Inherited from profile" };
    }
    if (s === "" && isRequired && !eff) {
      return { kind: "missing", icon: "⚠", label: "Missing", cls: "ic-src-missing", title: "Required parameter missing" };
    }
    if (s === "" && src && inheritedSources.includes(src.source) && eff) {
      return { kind: "inherited", icon: "↳", label: "Inherited", cls: "ic-src-inherited", title: src.label || "Inherited from profile" };
    }
    return { kind: "fixed", icon: "✎", label: "Fixed", cls: "ic-src-fixed", title: "Fixed literal value" };
  }

  function formatMagicVarInfo(rawVal, varInfo) {
    const m = String(rawVal || "").trim().match(/^\{\{([a-zA-Z0-9_.-]+)\}\}$/);
    if (!m) return null;
    const tok = m[1];
    const marker = Object.values(varInfo?.test_marker_slots || {}).find((slot) => slot.token === tok);
    if (marker) return { text: marker.label, tag: "Test marker", cssClass: "ic-sc-token-gen",
      title: "One value per action repetition. Find the planned value in the exported run record." };
    const nodeMatch = tok.match(/^node\.([a-zA-Z0-9_-]+)\.output(?:\.([a-zA-Z0-9_.-]+))?$/);
    if (nodeMatch) {
      const srcId = nodeMatch[1];
      const sub = nodeMatch[2] || "";
      const n = state.scenario.nodes.find((item) => item.id === srcId);
      const up = (varInfo?.upstream_outputs || []).find((u) => u.node_id === srcId);
      const eo = sub && Array.isArray(up?.exposed_outputs) ? up.exposed_outputs.find((o) => o.name === sub) : null;
      const actLbl = up?.label || n?.label || srcId;
      const outLbl = eo?.label || (sub ? sub : (up?.output_label || "Output"));
      return {
        text: `${actLbl} → ${outLbl}`,
        tag: "Magic Var",
        cssClass: "ic-sc-token-var",
        title: `Previous action output (${tok})`,
      };
    }
    const peerMatch = tok.match(/^peer\.([a-zA-Z0-9_-]+)\.(.+)$/);
    if (peerMatch) {
      const peerVar = (varInfo?.connected_device_variables || []).find((c) => c.token === tok);
      const devAlias = peerVar?.device_alias || deviceById(peerMatch[1])?.alias || peerMatch[1];
      return {
        text: peerVar?.label || `${devAlias} · ${peerMatch[2]}`,
        tag: "Peer",
        cssClass: "ic-sc-token-var",
        title: `${peerVar?.description || tok} ({{${tok}}})`,
      };
    }
    const ctx = (varInfo?.context_variables || []).find((c) => c.token === tok);
    const isGen = ctx?.source_group === "generated" || tok === "rand_int" || tok === "rand_text";
    return {
      text: ctx?.label || tok,
      tag: isGen ? "Generated" : "Scenario",
      cssClass: isGen ? "ic-sc-token-gen" : "ic-sc-token-var",
      title: `${ctx?.description || tok} ({{${tok}}})`,
    };
  }

  function syncMagicVarDisplay(wrap, varInfo) {
    if (!wrap) return;
    const inp = $(".ic-sc-token-input", wrap);
    const badge = $(".ic-sc-var-badge", wrap);
    if (!inp || !badge) return;
    const val = inp.value.trim();
    const info = formatMagicVarInfo(val, varInfo);
    const defVal = wrap.dataset.defaultVal ?? "";
    wrap.classList.toggle("ic-sc-token-empty", val === "");
    wrap.classList.toggle("ic-sc-token-override", Boolean(val && defVal !== "" && val !== defVal && !info));
    wrap.classList.remove("ic-sc-token-var", "ic-sc-token-gen");
    autosizeTokenInput(inp);
    if (info && inp !== document.activeElement) {
      wrap.classList.add(info.cssClass);
      const tagEl = $(".ic-sc-var-kind-tag", badge);
      if (tagEl) tagEl.textContent = info.tag;
      $(".ic-sc-var-text", badge).textContent = info.text;
      badge.title = info.title;
      badge.hidden = false;
      inp.hidden = true;
    } else {
      if (info) wrap.classList.add(info.cssClass);
      badge.hidden = true;
      inp.hidden = false;
    }
  }

  function openVariablePicker(anchorBtn, fieldName, fieldKind, resolved, appId = "") {
    const vpop = $("#var-picker-pop");
    const vp = $("#canvas-viewport");
    if (!vpop || !vp) return;
    vpop._returnFocusEl = anchorBtn || null;
    const varInfo = resolved?.variables || { upstream_outputs: [], unavailable_upstream: [], context_variables: [], connected_device_variables: [] };
    const suggestions = resolved?.recipient_suggestions || [];
    const form = $("#node-config-form");
    const targetInput = $(`[name="${CSS.escape(fieldName)}"]`, form);
    if (!targetInput) return;
    const wrap = targetInput.closest(".ic-sc-token-wrap");
    const defVal = wrap?.dataset.defaultVal || "";
    const bareName = fieldName.replace(/^(in:|bp_param:|sess:)/, "");
    const avail = resolved?.available_sources?.[bareName] || null;
    const fixedAvail = avail?.fixed?.available !== false;
    const inhAvail = avail?.inherited;
    const scenAvail = avail?.scenario_input?.available !== false;
    const magicAvail = avail ? avail.magic_variable?.available !== false : true;
    const bpAvail = Boolean(avail?.blueprint_input?.available);

    const insertToken = (valToInsert, asLiteral = false) => {
      targetInput.value = asLiteral ? valToInsert : `{{${valToInsert}}}`;
      targetInput.dispatchEvent(new Event("input", { bubbles: true }));
      syncMagicVarDisplay(wrap, varInfo);
      vpop.hidden = true;
    };

    let html = "";
    if (fixedAvail) {
      html += `<div class="ic-var-sec-title">Fixed value</div><div class="ic-var-chips">` +
        `<button type="button" class="ic-btn-xs" data-vp-edit-literal="1">Type custom value</button>` +
        (defVal !== "" ? `<button type="button" class="ic-btn-xs" data-vp-literal="${esc(defVal)}">Default (${esc(defVal)})</button>` : "") +
        `</div>`;
    }

    // 1. Inherited Profile Value
    const profileTokens = (varInfo.context_variables || []).filter((c) => c.source_group === "profile");
    const hasRecipientSuggestions = suggestions.length > 0 && RECIPIENT_FIELDS.has(bareName);
    if (inhAvail?.available || profileTokens.length || hasRecipientSuggestions) {
      html += `<div class="ic-var-sec-title">Inherited Profile Value</div>`;
      if (inhAvail?.available) {
        html += `<button type="button" class="ic-var-item" data-vp-restore-inherited="${esc(inhAvail.preview || "")}" title="${esc(inhAvail.source_label || "Inherited profile default")}">` +
          `<div class="ic-var-item-top"><strong>↳ Restore inherited (${esc(inhAvail.preview)})</strong><span class="ic-var-type">${esc(inhAvail.source_label || "Inherited")}</span></div>` +
        `</button>`;
      }
      if (hasRecipientSuggestions) {
        const assignedId = state.scenario.nodes.find((n) => n.id === state.activeConfigNodeId)?.device_id || "";
        const other = suggestions.filter((s) => s.kind !== "approved_contact" && s.device_id !== assignedId);
        const local = suggestions.filter((s) => s.kind === "approved_contact" || s.device_id === assignedId);
        const chips = (list) => list.map((s) =>
          `<button type="button" class="ic-btn-xs" data-vp-literal="${esc(s.value)}" title="${esc(s.device_alias || "")}">${esc(s.value)}</button>`
        ).join("");
        if (local.length) html += `<div class="ic-var-chips">${chips(local)}</div>`;
        if (other.length) html += `<div class="ic-muted" style="padding:2px 7px;">Other devices:</div><div class="ic-var-chips">${chips(other)}</div>`;
      }
      for (const cv of profileTokens) {
        const compat = clientTypeCompatible(cv.type, fieldKind, true);
        const dis = !compat.ok || !cv.configured;
        html += `<button type="button" class="ic-var-item" data-vp-token="${esc(cv.token)}" title="${esc(cv.description)}"${dis ? " disabled" : ""}>` +
          `<div class="ic-var-item-top"><span>${esc(cv.label)}</span><span class="ic-var-type">Profile</span></div>` +
          `${!cv.configured ? `<div class="ic-var-err">Configure in device/app profile first</div>` : (!compat.ok ? `<div class="ic-var-err">${esc(compat.reason)}</div>` : (cv.preview ? `<div class="ic-muted">Current: ${esc(cv.preview)}</div>` : ""))}` +
        `</button>`;
      }
    }

    // 2. Connected Devices & Personas
    const peerVars = varInfo.connected_device_variables || [];
    if (peerVars.length && scenAvail) {
      const sortedPeers = [...peerVars].sort((a, b) => Number(b.is_other_device) - Number(a.is_other_device));
      html += `<div class="ic-var-sec-title">Connected Devices &amp; Personas</div>`;
      for (const pv of sortedPeers) {
        const compat = clientTypeCompatible(pv.type || "string", fieldKind, true);
        const statusBadge = pv.online ? "Online" : "Offline";
        html += `<button type="button" class="ic-var-item" data-vp-token="${esc(pv.token)}" title="${esc(pv.description)}"${compat.ok ? "" : " disabled"}>` +
          `<div class="ic-var-item-top"><strong>${esc(pv.label)}</strong><span class="ic-var-type">${esc(statusBadge)}</span></div>` +
          `<div class="ic-muted">${pv.persona_name ? `Persona: ${esc(pv.persona_name)} · ` : ""}Value: <code>${esc(pv.preview)}</code></div>` +
          `${!compat.ok ? `<div class="ic-var-err">${esc(compat.reason)}</div>` : ""}` +
        `</button>`;
      }
    }

    // 3. Magic Variables — Upstream Action Outputs
    const ups = varInfo.upstream_outputs || [];
    const unavailUps = varInfo.unavailable_upstream || [];
    html += `<div class="ic-var-sec-title">Magic Variables — Upstream Action Outputs</div>`;
    const fileInputNote = fieldName.startsWith("in:") ? varInfo.file_input_notes?.[bareName] : "";
    if (fileInputNote) html += `<p class="ic-muted" data-exact-file-note>${esc(fileInputNote)}</p>`;
    const fileRestriction = output => {
      if (!output.device_local_file) return "";
      if (output.file_source_notice) return output.file_source_notice;
      if (fileInputNote) return fileInputNote;
      const blueprint = fieldName.startsWith("bp_param:");
      const mapped = blueprint ? varInfo.file_blueprint_targets?.[bareName] : undefined;
      if (!mapped && !isFileLikeField(bareName, appId)) return "";
      const targets = blueprint ? (mapped || [""]) : [varInfo.file_target_device || ""];
      if (!output.device_id || !targets.length || targets.some(id=>!id))
        return "Assign the exact source and destination phone roles before using a local file.";
      return targets.every(id=>id===output.device_id) ? "" :
        `This file stays on ${output.device_alias || "its source phone"}; it cannot transfer to a different phone.`;
    };

    if (!magicAvail && !ups.length && !unavailUps.length) {
      html += `<div class="ic-muted" style="padding:4px 7px;">No upstream action outputs available for this parameter.</div>`;
    } else if (!ups.length && !unavailUps.length) {
      html += `<div class="ic-muted" style="padding:4px 7px;">Connect a preceding action to pass its output here.</div>`;
    } else {
      for (const u of ups) {
        if (Array.isArray(u.exposed_outputs) && u.exposed_outputs.length > 0) {
          for (const eo of u.exposed_outputs) {
            const eoName = eo.name || "";
            const eoToken = eo.token || (eoName ? `node.${u.node_id}.output.${eoName}` : u.token);
            const eoType = eo.output_type || eo.type || u.output_type || "string";
            const fileError = fileRestriction(eo);
            const compat = fileError
              ? { ok: false, reason: fileError }
              : clientTypeCompatible(eoType, fieldKind, true);
            const warnNote = compat.ok && (u.branch_status === "conditional" || eo.nullable || u.nullable)
              ? `<div class="ic-var-warn">Conditional/nullable branch — fails explicitly if unavailable.</div>`
              : "";
            const errNote = !compat.ok ? `<div class="ic-var-err">${esc(compat.reason)}</div>` : "";
            const outTitle = `${u.label} → ${eo.label || eoName || "Output"}`;
            html += `<button type="button" class="ic-var-item" data-vp-token="${esc(eoToken)}" title="${esc(eo.description || u.output_description || eoToken)}"${compat.ok ? "" : " disabled"}>
              <div class="ic-var-item-top"><strong>${esc(outTitle)}</strong><span class="ic-var-type">${esc(eoType)}</span></div>
              <div class="ic-muted ic-with-logo">${u.app_id ? appLogo(u.app_id, 14) : ""}<span>${esc(u.app_name)} · ${esc(eo.device_alias || "Unassigned phone")}</span></div>
              ${warnNote}${errNote}
            </button>`;
          }
          continue;
        }
        const fileError = fileRestriction(u);
        const compat = fileError
          ? { ok: false, reason: fileError }
          : clientTypeCompatible(u.output_type, fieldKind, true);
        const warnNote = compat.ok && (u.branch_status === "conditional" || u.nullable)
          ? `<div class="ic-var-warn">Conditional/nullable branch — fails explicitly if unavailable.</div>`
          : "";
        const errNote = !compat.ok ? `<div class="ic-var-err">${esc(compat.reason)}</div>` : "";
        const outTitle = `${u.label} → ${u.output_label || "Output"}`;
        html += `<button type="button" class="ic-var-item" data-vp-token="${esc(u.token)}" title="${esc(u.output_description || u.token)}"${compat.ok ? "" : " disabled"}>
          <div class="ic-var-item-top"><strong>${esc(outTitle)}</strong><span class="ic-var-type">${esc(u.output_type || "Output")}</span></div>
          <div class="ic-muted ic-with-logo">${u.app_id ? appLogo(u.app_id, 14) : ""}<span>${esc(u.app_name)} · ${esc(u.device_alias || "Phone")}</span></div>
          ${warnNote}${errNote}
        </button>`;
        if (u.subfields_allowed && !fileError) {
          const subCompat = clientTypeCompatible("scalar_field", fieldKind, true);
          if (subCompat.ok) {
            const knownKeys = u.output_fields || [];
            if (knownKeys.length) {
              html += `<div class="ic-var-chips">` + knownKeys.map((k) =>
                `<button type="button" class="ic-btn-xs" data-vp-token="node.${esc(u.node_id)}.output.${esc(k)}">${esc(k)}</button>`
              ).join("") + `</div>`;
            }
            html += `<div class="ic-var-subrow">
              <input type="text" placeholder="Custom field name" data-vp-subinput="${esc(u.node_id)}">
              <button type="button" class="ic-btn-xs" data-vp-subbtn="${esc(u.node_id)}">Use field</button>
            </div>`;
          }
        }
      }
      for (const nu of unavailUps) {
        html += `<button type="button" class="ic-var-item" disabled>
          <div class="ic-var-item-top"><span>${esc(nu.label)}</span><span class="ic-var-type">Unavailable</span></div>
          <div class="ic-var-err">${esc(nu.reason || "Non-returning actions cannot be used.")}</div>
        </button>`;
      }
    }

    const testMarker = fieldName.startsWith("in:") && varInfo.test_marker_slots?.[bareName];
    if (testMarker) {
      html += '<div class="ic-var-sec-title">Searchable test data</div>' +
        `<button type="button" class="ic-var-item" data-vp-token="${esc(testMarker.token)}">` +
        `<strong>${esc(testMarker.label)}</strong><div class="ic-muted">New for each run. Find the exact value in its exported record.</div></button>`;
    }

    // 4. Scenario / Blueprint Parameters & Generated
    if (scenAvail) {
      const scenVars = (varInfo.context_variables || []).filter((c) => c.source_group === "scenario");
      const genVars = (varInfo.context_variables || []).filter((c) => c.source_group === "generated");
      const renderVarGroup = (title, list, tagLabel) => {
        if (!list.length) return "";
        let s = `<div class="ic-var-sec-title">${title}</div>`;
        for (const cv of list) {
          const compat = clientTypeCompatible(cv.type, fieldKind, true);
          const uncfg = cv.configured ? "" : "Configure in device/app profile first";
          const dis = !compat.ok || !cv.configured;
          s += `<button type="button" class="ic-var-item" data-vp-token="${esc(cv.token)}" title="${esc(cv.description)}"${dis ? " disabled" : ""}>
            <div class="ic-var-item-top"><span>${esc(cv.label)}</span><span class="ic-var-type">${tagLabel}</span></div>
            ${uncfg ? `<div class="ic-var-err">${esc(uncfg)}</div>` : (!compat.ok ? `<div class="ic-var-err">${esc(compat.reason)}</div>` : (cv.preview && !cv.preview.startsWith("(") ? `<div class="ic-muted">Current: ${esc(cv.preview)}</div>` : `<div class="ic-muted">${esc(cv.description)}</div>`))}
          </button>`;
        }
        return s;
      };
      if (bpAvail) {
        html += `<div class="ic-var-sec-title">Blueprint Parameters</div>` +
          `<button type="button" class="ic-var-item" data-vp-token="bp_in.${esc(bareName)}">` +
            `<div class="ic-var-item-top"><strong>Expose as blueprint input</strong><span class="ic-var-type">Blueprint</span></div>` +
            `<div class="ic-muted">Insert <code>{{bp_in.${esc(bareName)}}}</code></div>` +
          `</button>`;
      }
      html += renderVarGroup("Scenario / Blueprint Parameters &amp; Context", scenVars, "Scenario");
      html += renderVarGroup("Generated values", genVars, "Generated");
    }

    vpop.innerHTML = html;
    vpop.onclick = (ev) => {
      ev.stopPropagation();
      if (ev.target.closest("[data-vp-edit-literal]")) {
        vpop.hidden = true;
        const badge = wrap ? $(".ic-sc-var-badge", wrap) : null;
        if (badge) badge.hidden = true;
        targetInput.hidden = false;
        targetInput.focus();
        targetInput.select?.();
        return;
      }
      const restInh = ev.target.closest("[data-vp-restore-inherited]");
      if (restInh) {
        if (form?._resolvedContext) {
          form._resolvedContext.inputs = {
            ...(form._resolvedContext.inputs || {}),
            [bareName]: restInh.dataset.vpRestoreInherited,
          };
          form._resolvedContext.sources = {
            ...(form._resolvedContext.sources || {}),
            [`in:${bareName}`]: {
              source: inhAvail?.source || "app_profile",
              label: inhAvail?.source_label || "Inherited from profile",
            },
          };
        }
        if (wrap) {
          wrap.dataset.restoredInherited = "1";
          wrap.dataset.restoredValue = restInh.dataset.vpRestoreInherited;
        }
        insertToken(restInh.dataset.vpRestoreInherited, true);
        form?._syncAllSourceChips?.();
        return;
      }
      const lit = ev.target.closest("[data-vp-literal]");
      if (lit) { insertToken(lit.dataset.vpLiteral, true); return; }
      const tokBtn = ev.target.closest("[data-vp-token]");
      if (tokBtn && !tokBtn.disabled) { insertToken(tokBtn.dataset.vpToken, false); return; }
      const subBtn = ev.target.closest("[data-vp-subbtn]");
      if (subBtn) {
        const subNid = subBtn.dataset.vpSubbtn;
        const key = ($(`[data-vp-subinput="${CSS.escape(subNid)}"]`, vpop)?.value || "").trim().replace(/[^a-zA-Z0-9_.-]/g, "");
        if (key) insertToken(`node.${subNid}.output.${key}`, false);
      }
    };

    positionInspectorPopover(vpop, anchorBtn);
    $("button:not(:disabled), input", vpop)?.focus();
  }

  return { isNodeCardDirty, syncNodeCardDirtyIndicator, captureNodeCardCleanSnapshot, closeNodeCard,
  requestCloseNodeCard, revealEditedNode, positionInspectorPopover, setInventoryOpen,
  autosizeTokenInput, describeFieldSource, formatMagicVarInfo, syncMagicVarDisplay, openVariablePicker };
}
