import { actionSequenceLabel, esc } from "/modules/text.js";
import { appLogo, inferUniqueAppIcons, renderIconSlotGrid } from "/icons.js";

export function appPlatformOf(app) {
  return app?.platform === "ios" ? "ios" : "android";
}

export function inventoryAppName(app) {
  return String(app?.name || "").replace(/\s+\((?:Android|iOS)\)$/i, "");
}

export function actionOrigin(app, action) {
  return action.integration_class ?? app.integration_class;
}

export function originBadge(integrationClass) {
  if (!["Native", "Custom"].includes(integrationClass)) return "";
  const description = integrationClass === "Native" ? "Official NFI PUMA integration" : "Custom workspace integration";
  return `<span class="ic-origin-tag" title="${description}">${integrationClass}</span>`;
}

export function connectedDevicePlatform(devices) {
  const plats = [...new Set((devices || [])
    .filter((d) => d.state === "device")
    .map((d) => (d.platform === "ios" ? "ios" : "android")))];
  return plats.length === 1 ? plats[0] : "all";
}

export function createActionCatalogue({
  $, $$, state, actionOrigin, appPlatformOf, inventoryAppName, matchesOrigin, originBadge,
  revealCatalogue, scenarioDirtyFingerprint, deferInventoryRender
}) {
  function switchInventoryTab(tab) {
    state.inventoryTab = tab === "blueprints" ? "blueprints" : "actions";
    const actTab = $("#inv-tab-actions");
    const bpTab = $("#inv-tab-blueprints");
    const actPane = $("#inv-actions-pane");
    const bpPane = $("#inv-blueprints-pane");
    const platFilter = $("#platform-filter");
    const origFilter = $("#origin-filter");
    const isBp = state.inventoryTab === "blueprints";
    state.search = isBp ? (state.bpSearch || "") : (state.actSearch || "");
    const searchInput = $("#inv-search");
    if (searchInput && searchInput.value !== state.search) {
      searchInput.value = state.search;
    }
    actTab?.classList.toggle("ic-inv-tab-active", !isBp);
    bpTab?.classList.toggle("ic-inv-tab-active", isBp);
    actTab?.setAttribute("aria-selected", String(!isBp));
    bpTab?.setAttribute("aria-selected", String(isBp));
    if (platFilter) platFilter.hidden = isBp;
    if (origFilter) origFilter.hidden = isBp;
    if (actPane) actPane.hidden = isBp;
    if (bpPane) bpPane.hidden = !isBp;
    renderInventory();
  }

  function bookLineage(bookId) {
    const map = new Map((state.blueprintBooks || []).map((b) => [b.id, b]));
    const chain = [];
    const seen = new Set();
    let cur = bookId || "";
    while (cur && map.has(cur) && !seen.has(cur)) {
      seen.add(cur);
      const bk = map.get(cur);
      chain.unshift(bk);
      cur = bk.parent_book_id || "";
    }
    return chain;
  }

  function renderBookOptionsHtml(selectedBookId = "", excludeBookId = "") {
    const books = state.blueprintBooks || [];
    const childrenMap = new Map();
    for (const b of books) {
      const pid = b.parent_book_id || "";
      if (!childrenMap.has(pid)) childrenMap.set(pid, []);
      childrenMap.get(pid).push(b);
    }
    const opts = [`<option value=""${selectedBookId === "" ? " selected" : ""}>Main library (no book)</option>`];
    const walk = (pid, depth) => {
      for (const b of (childrenMap.get(pid) || [])) {
        if (b.id === excludeBookId) continue;
        const pad = depth > 0 ? `${"— ".repeat(depth)}` : "";
        opts.push(`<option value="${esc(b.id)}"${selectedBookId === b.id ? " selected" : ""}>${esc(pad + b.name)}</option>`);
        walk(b.id, depth + 1);
      }
    };
    walk("", 0);
    return opts.join("");
  }

  function _descendantBookIds(rootBookId, books = state.blueprintBooks || []) {
    const scope = new Set();
    if (!rootBookId) return scope;
    const queue = [rootBookId];
    while (queue.length) {
      const cur = queue.shift();
      if (!cur || scope.has(cur)) continue;
      scope.add(cur);
      for (const b of books) {
        if ((b.parent_book_id || "") === cur && !scope.has(b.id)) {
          queue.push(b.id);
        }
      }
    }
    return scope;
  }

  function canonicalFieldNumber(kind, value) {
    if (kind === "integer") return value === "null" ? value : (/^-?[0-9]+$/.test(value) ? BigInt(value).toString() : null);
    if (kind === "number") {
      if (value === "null") return value;
      if (!/^-?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$/.test(value)) return null;
      const num = Number(value);
      return Number.isFinite(num) ? value : null;
    }
    return value;
  }

  function actionSearchHaystack(app, appName, act) {
    const pres = act?.presentation || {};
    const aliases = Array.isArray(pres.search_aliases) ? pres.search_aliases : (Array.isArray(act?.search_aliases) ? act.search_aliases : []);
    const lims = Array.isArray(pres.limitations) ? pres.limitations : (Array.isArray(act?.limitations) ? act.limitations : []);
    const fields = (act?.fields || []).flatMap((f) => [f?.name, f?.label, f?.presentation?.display_name]);
    return [appName, app?.name, app?.id, act?.label, act?.id, act?.description, ...aliases, ...lims, ...fields]
      .filter((x) => x !== null && x !== undefined && x !== "")
      .join(" ")
      .toLowerCase();
  }

  function platformCompatReason(app, activePlat) {
    const appPlat = appPlatformOf(app);
    if (!activePlat || activePlat === "all" || activePlat === appPlat) return "";
    if (appPlat === "ios") {
      const needsMac = /macOS|Xcode|WDA/i.test(String(app?.execution_note || ""));
      return needsMac ? "Requires iOS device (macOS host with Xcode/WDA)" : "Requires iOS device";
    }
    return "Requires Android device";
  }

  function followStateBadge(c, {template = false} = {}) {
    if (!c) return "";
    const tone = {compatible:"green", prerequisite:"amber", unknown:"amber", incompatible:"grey"}[c.status];
    if (!tone) return "";
    const label = c.status === "compatible" && c.assessment_scope === "blueprint_template"
      ? "Start can follow" : actionSequenceLabel(c.status);
    const scope = c.status === "compatible" && typeof c.continuation === "boolean" ?
      (c.continuation ? " · Same app" : " · Switches app") : "";
    return `<span class="ic-follow-label ic-follow-${tone}"${template ? ` title="${esc(c.reason || "")}"` : ""}><span class="ic-compat-dot ic-dot-${tone}" aria-hidden="true"></span><span>${esc(label + scope)}</span></span>`;
  }

  function renderSequenceDetails(actions, assessments) {
    const tools = $("#action-sequence-tools");
    const button = $("#action-sequence-technical");
    const results = $("#action-sequence-results");
    const selected = state.selectedNodes.size === 1 && Boolean(assessments);
    tools.hidden = !selected;
    if (!selected) button.setAttribute("aria-expanded", "false");
    button.onclick = () => {
      button.setAttribute("aria-expanded", String(button.getAttribute("aria-expanded") !== "true"));
      renderInventory();
    };
    const expanded = selected && button.getAttribute("aria-expanded") === "true";
    results.hidden = !expanded;
    if (!expanded) { results.replaceChildren(); return; }
    const visible = actions.filter(({appId, act}) => assessments[appId]?.[act.id]?.reason);
    const rows = visible.slice(0, 24).map(({appId, appName, act}) => {
      const assessment = assessments[appId][act.id];
      const reason = String(assessment.reason).replace(/^Compatible:\s*/, "").replace(/^Compatible from /, "Path from ")
        .replace(/^Incompatible:\s*/, "");
      return `<li><strong>${esc(appName)} · ${esc(act.label)}</strong><br>${esc(reason)}</li>`;
    }).join("");
    results.innerHTML = rows ? `<ul>${rows}</ul>${visible.length > 24 ? "<p>First 24 results. Search to narrow the list.</p>" : ""}`
      : "<p>No technical details for the visible actions.</p>";
  }

  function renderBlueprintInventory() {
    // Preserve the tile from the initial press to dragend. An async refresh can
    // otherwise replace it before the browser crosses its drag threshold.
    if (deferInventoryRender()) return;
    const q = (state.bpSearch ?? state.search ?? "").trim().toLowerCase();
    const books = state.blueprintBooks || [];
    const bps = state.blueprints || [];
    const tabCountEl = $("#bp-tab-count");
    if (tabCountEl) tabCountEl.textContent = String(bps.length);

    if (state.currentBookId && !books.some((b) => b.id === state.currentBookId)) {
      state.currentBookId = "";
    }
    const curBook = books.find((b) => b.id === state.currentBookId) || null;
    const crumbEl = $("#bp-breadcrumb");
    if (crumbEl) {
      if (!curBook) {
        crumbEl.innerHTML = `<span class="ic-bp-crumb-current">Blueprints</span>`;
      } else {
        const chain = bookLineage(curBook.id);
        const parts = [
          `<button type="button" class="ic-bp-crumb-btn" data-open-book="" data-drop-book="">${q ? "Search all books" : "Blueprints"}</button>`,
        ];
        chain.forEach((bk, idx) => {
          parts.push(`<span class="ic-muted">/</span>`);
          if (idx === chain.length - 1) {
            parts.push(`<span class="ic-bp-crumb-current" aria-current="location">${esc(bk.name)}</span>`);
          } else {
            parts.push(`<button type="button" class="ic-bp-crumb-btn" data-open-book="${esc(bk.id)}" data-drop-book="${esc(bk.id)}">${esc(bk.name)}</button>`);
          }
        });
        crumbEl.innerHTML = parts.join("");
      }
    }

    const gridBtn = $("#bp-view-grid");
    const listBtn = $("#bp-view-list");
    if (gridBtn && listBtn) {
      const isGrid = state.bpViewMode !== "list";
      gridBtn.classList.toggle("ic-view-active", isGrid);
      listBtn.classList.toggle("ic-view-active", !isGrid);
      gridBtn.setAttribute("aria-pressed", String(isGrid));
      listBtn.setAttribute("aria-pressed", String(!isGrid));
    }

    const selId = state.selectedNodes.size === 1 ? Array.from(state.selectedNodes)[0] : "";
    const bpCompatMap = (selId && state.bpNextCompat?.selected_node_id === selId && state.bpNextCompat.planKey === scenarioDirtyFingerprint()) ? state.bpNextCompat?.blueprints : null;

    // Factorio library search scope: inside a book, search ONLY that book and its nested sub-books; at root, search the entire library.
    const subScope = curBook ? _descendantBookIds(curBook.id, books) : null;
    const pathFor = id => id ? bookLineage(id).map(book => book.name).join(" / ") : "Blueprints";
    const terms = q.split(/\s+/).filter(Boolean);
    const matches = haystack => terms.every(term => haystack.toLocaleLowerCase().includes(term));
    const pathLabel = id => q ? `<div class="ic-muted ic-bp-location">In ${esc(pathFor(id))}</div>` : "";
    const visibleBooks = books.filter((b) => {
      if (q) {
        if (subScope && (!subScope.has(b.parent_book_id || "") || b.id === curBook.id)) return false;
        return matches(`${b.name} ${b.description || ""} ${pathFor(b.parent_book_id)}`);
      }
      return (b.parent_book_id || "") === (state.currentBookId || "");
    });
    const visibleBps = bps.filter((bp) => {
      if (q) {
        if (subScope && !subScope.has(bp.book_id || "")) return false;
        const stepTerms = (bp.steps || []).map(step =>
          [step.label, step.action_id, step.app_id, state.apps[step.app_id] ? inventoryAppName(state.apps[step.app_id]) : ""].filter(Boolean).join(" ")).join(" ");
        return matches(`${bp.name} ${bp.description || ""} ${pathFor(bp.book_id)} ${stepTerms}`);
      }
      return (bp.book_id || "") === (state.currentBookId || "");
    });

    const footerEl = $("#bp-lib-summary");
    if (footerEl) {
      if (curBook && q) {
        footerEl.textContent = `Searching "${curBook.name}" · ${visibleBooks.length + visibleBps.length} match${visibleBooks.length + visibleBps.length === 1 ? "" : "es"}`;
      } else if (curBook) {
        const nb = visibleBooks.length;
        const np = visibleBps.length;
        footerEl.textContent = nb ? `${nb} sub-book${nb === 1 ? "" : "s"} · ${np} blueprint${np === 1 ? "" : "s"}` : `${np} blueprint${np === 1 ? "" : "s"}`;
      } else if (q) {
        footerEl.textContent = `Library search · ${visibleBooks.length + visibleBps.length} match${visibleBooks.length + visibleBps.length === 1 ? "" : "es"}`;
      } else {
        footerEl.textContent = `${books.length} book${books.length === 1 ? "" : "s"} · ${bps.length} total`;
      }
    }

    const listEl = $("#blueprint-list");
    if (!listEl) return;
    const isGrid = state.bpViewMode !== "list";
    const countBookItems = (bid) =>
      bps.filter((bp) => bp.book_id === bid).length + books.filter((b) => (b.parent_book_id || "") === bid).length;

    const html = [];
    if (isGrid) {
      html.push(`<div class="ic-bp-grid">`);
      for (const bk of visibleBooks) {
        const nItems = countBookItems(bk.id);
        const bkCount = bps.filter((bp) => bp.book_id === bk.id).length;
        const sbCount = books.filter((b) => (b.parent_book_id || "") === bk.id).length;
        const subLbl = sbCount && bkCount ? `${bkCount} bp · ${sbCount} book` : (sbCount ? `${sbCount} book${sbCount === 1 ? "" : "s"}` : (bkCount ? `${bkCount} blueprint${bkCount === 1 ? "" : "s"}` : "Empty"));
        const iconHtml = renderIconSlotGrid(bk.icons && bk.icons.length ? bk.icons : ["book"], { isBook: true });
        html.push(
          `<div class="ic-bp-tile ic-bp-tile-book" draggable="true" data-drag-book="${esc(bk.id)}" data-open-book="${esc(bk.id)}" data-drop-book="${esc(bk.id)}" title="${esc(bk.description || bk.name)} — Click to open, drag item here to file">` +
          `<div class="ic-bp-tile-actions">` +
          `<button type="button" class="ic-bp-mini-action" data-edit-book="${esc(bk.id)}" title="Edit book name and icon">Edit</button>` +
          `</div>` +
          `<button type="button" class="ic-bp-book-open" data-open-book="${esc(bk.id)}" aria-label="Open ${esc(bk.name)}">` +
          iconHtml +
          `<div class="ic-bp-tile-name">${esc(bk.name)}</div>` +
          `<div class="ic-bp-tile-meta">${esc(subLbl)}</div>${pathLabel(bk.parent_book_id)}` +
          `</button></div>`
        );
      }
      for (const bp of visibleBps) {
        const c = bpCompatMap?.[bp.id];
        const compatCls = c ? ` ic-compat-${c.status}` : "";
        const compatDot = followStateBadge(c, {template: true});
        const nSteps = (bp.steps || []).length;
        const icons = (bp.icons && bp.icons.length) ? bp.icons : inferUniqueAppIcons((bp.steps || []).map((s) => s.app_id));
        const iconHtml = renderIconSlotGrid(icons, { isBook: false });
        const tip = c ? `${c.reason} — ${bp.description || bp.name}` : (bp.description || bp.name);
        html.push(
          `<div class="ic-bp-tile ic-bp-tile-bp ic-bp-item${compatCls}" draggable="true" data-drag-bp="${esc(bp.id)}" title="${esc(tip)}">` +
          `<div class="ic-bp-tile-actions">` +
          `<button type="button" class="ic-bp-mini-action" data-inspect-bp="${esc(bp.id)}" title="Preview steps, inputs and connections">Preview</button>` +
          `<button type="button" class="ic-bp-mini-action" data-add-bp="${esc(bp.id)}" title="Place independent instance onto canvas" aria-label="Add ${esc(bp.name)} to canvas">+</button>` +
          `</div>` +
          iconHtml +
          `<div class="ic-bp-tile-name">${esc(bp.name)}</div>` +
          `<div class="ic-bp-tile-meta">${nSteps} action${nSteps === 1 ? "" : "s"} · v${esc(bp.version || "1.0")}</div>${compatDot}${pathLabel(bp.book_id)}` +
          `</div>`
        );
      }
      if (!visibleBooks.length && !visibleBps.length) {
        if (q && curBook) {
          html.push(
            `<div class="ic-muted" style="grid-column:1 / -1;padding:6px 2px;">` +
            `No matches for "${esc(q)}" inside <strong>${esc(curBook.name)}</strong>. ` +
            `<button type="button" class="ic-btn-xs" data-open-book="" style="margin-left:4px;">Search all blueprints</button>` +
            `</div>`
          );
        } else if (q) {
          html.push(`<div class="ic-muted" style="grid-column:1 / -1;padding:6px 2px;">No matching books or blueprints.</div>`);
        }
      }
      if (!q) {
        html.push(
          `<button type="button" class="ic-bp-tile ic-bp-tile-new" id="new-book-tile-btn" title="Create empty blueprint book">` +
          `<span style="font-size:18px;font-weight:600;line-height:1;">+</span>` +
          `<div class="ic-bp-tile-name">New book</div>` +
          `</button>`
        );
      }
      html.push(`</div>`);
    } else {
      html.push(`<div class="ic-bp-list">`);
      for (const bk of visibleBooks) {
        const nItems = countBookItems(bk.id);
        const iconHtml = renderIconSlotGrid(bk.icons && bk.icons.length ? bk.icons : ["book"], { isBook: true, compact: true });
        html.push(
          `<div class="ic-bp-item ic-bp-item-book" draggable="true" data-drag-book="${esc(bk.id)}" data-open-book="${esc(bk.id)}" data-drop-book="${esc(bk.id)}" title="${esc(bk.description || bk.name)}">` +
          `<div class="ic-bp-item-head">` +
          `<button type="button" class="ic-bp-book-open ic-bp-item-title" data-open-book="${esc(bk.id)}" aria-label="Open ${esc(bk.name)}">${iconHtml}<span>${esc(bk.name)}</span></button>` +
          `<button type="button" class="ic-btn-xs" data-edit-book="${esc(bk.id)}" title="Edit book">Edit</button>` +
          `</div>` +
          `<div class="ic-bp-item-sub"><span>Blueprint book · ${nItems} item${nItems === 1 ? "" : "s"}</span></div>${pathLabel(bk.parent_book_id)}` +
          `</div>`
        );
      }
      for (const bp of visibleBps) {
        const c = bpCompatMap?.[bp.id];
        const compatCls = c ? ` ic-compat-${c.status}` : "";
        const compatDot = followStateBadge(c, {template: true});
        const nSteps = (bp.steps || []).length;
        const icons = (bp.icons && bp.icons.length) ? bp.icons : inferUniqueAppIcons((bp.steps || []).map((s) => s.app_id));
        const iconHtml = renderIconSlotGrid(icons, { isBook: false, compact: true });
        const tip = c ? `${c.reason} — ${bp.description || bp.name}` : (bp.description || bp.name);
        html.push(
          `<div class="ic-bp-item${compatCls}" draggable="true" data-drag-bp="${esc(bp.id)}" title="${esc(tip)}">` +
          `<div class="ic-bp-item-head">` +
          `<span class="ic-bp-item-title">${iconHtml}<span>${esc(bp.name)}</span></span>` +
          `<span style="display:inline-flex;gap:4px;"><button type="button" class="ic-btn-xs" data-inspect-bp="${esc(bp.id)}" title="Preview steps, inputs and connections">Preview</button><button type="button" class="ic-btn-xs" data-add-bp="${esc(bp.id)}" title="Place onto canvas" aria-label="Add ${esc(bp.name)} to canvas">+</button></span>` +
          `</div>` +
          `<div class="ic-bp-item-sub"><span>${nSteps} action${nSteps === 1 ? "" : "s"} · v${esc(bp.version || "1.0")}</span>${compatDot}</div>${pathLabel(bp.book_id)}` +
          `</div>`
        );
      }
      if (!visibleBooks.length && !visibleBps.length) {
        if (q && curBook) {
          html.push(
            `<div class="ic-muted">No matches for "${esc(q)}" inside <strong>${esc(curBook.name)}</strong>. ` +
            `<button type="button" class="ic-btn-xs" data-open-book="" style="margin-left:4px;">Search all blueprints</button></div>`
          );
        } else {
          html.push(`<div class="ic-muted">${q ? "No matching books or blueprints." : "This blueprint book is empty. Drag blueprints here or save a new blueprint into it."}</div>`);
        }
      }
      html.push(`</div>`);
    }
    listEl.innerHTML = html.join("");
  }

  function renderInventory() {
    if (deferInventoryRender()) return;
    renderBlueprintInventory();
    const q = (state.actSearch ?? state.search ?? "").trim().toLowerCase();
    const qTerms = q ? q.split(/\s+/).filter(Boolean) : [];
    const selId = state.selectedNodes.size === 1 ? Array.from(state.selectedNodes)[0] : "";
    const selNode = selId ? (state.scenario?.nodes || []).find((n) => n.id === selId) : null;
    const selDev = selNode?.device_id ? (state.devices || []).find((d) => d.id === selNode.device_id) : null;
    const activePhonePlat = selDev?.platform
      ? (selDev.platform === "ios" ? "ios" : "android")
      : connectedDevicePlatform(state.devices);
    const compatApps = (selId && state.nextCompat?.selected_node_id === selId && state.nextCompat.planKey === scenarioDirtyFingerprint()) ? state.nextCompat?.apps : null;
    const plat = state.platformFilter || "all";
    const appPlatform = (app) => (app?.platform === "ios" ? "ios" : "android");
    const onPlatform = (app) => plat === "all" || appPlatform(app) === plat;
    const origin = state.originFilter;
    const matchesAction = (app, action) => origin === "all" || actionOrigin(app, action) === origin;
    const matchesActionTerms = (app, appName, action) => {
      if (!qTerms.length) return true;
      const hay = actionSearchHaystack(app, appName, action);
      return qTerms.every((term) => hay.includes(term));
    };
    const scopedCandidate = state.selectedAppId && state.apps[state.selectedAppId] ? state.apps[state.selectedAppId] : null;
    const scopedApp = scopedCandidate && onPlatform(scopedCandidate) && matchesOrigin(scopedCandidate) ? scopedCandidate : null;
    const isBp = state.inventoryTab === "blueprints";
    const platFilter = $("#platform-filter");
    const origFilter = $("#origin-filter");
    if (platFilter) platFilter.hidden = isBp;
    if (origFilter) origFilter.hidden = isBp;
    const searchInput = $("#inv-search");
    if (searchInput) {
      const curBook = isBp ? (state.blueprintBooks || []).find((b) => b.id === state.currentBookId) : null;
      searchInput.placeholder = isBp
        ? (curBook ? `Search within ${curBook.name}…` : "Search blueprints…")
        : (scopedApp ? `Search within ${inventoryAppName(scopedApp)}…` : plat === "ios" ? "Search iOS apps or actions…" : plat === "android" ? "Search Android apps or actions…" : "Search all apps or actions…");
      searchInput.setAttribute("aria-label", isBp ? "Search blueprints" : "Search apps or actions");
      const tabVal = isBp ? (state.bpSearch || "") : (state.actSearch || "");
      if (searchInput.value !== tabVal) searchInput.value = tabVal;
    }
    const platformIds = state.appIds.filter((aid) => onPlatform(state.apps[aid]) && matchesOrigin(state.apps[aid]));
    const matchingApps = platformIds.filter((aid) => {
      const app = state.apps[aid];
      if (!qTerms.length || aid === state.selectedAppId) return true;
      const appName = inventoryAppName(app);
      const appHay = `${appName} ${app.name} ${app.id || ""}`.toLowerCase();
      return qTerms.every((term) => appHay.includes(term)) ||
        app.actions.some((a) => matchesAction(app, a) && matchesActionTerms(app, appName, a));
    });
    matchingApps.sort((a, b) => {
      const pa = appPlatformOf(state.apps[a]) === "ios" ? 1 : 0;
      const pb = appPlatformOf(state.apps[b]) === "ios" ? 1 : 0;
      if (pa !== pb) return pa - pb;
      return inventoryAppName(state.apps[a]).localeCompare(inventoryAppName(state.apps[b]));
    });
    for (const slot of $$("[data-plat-icon]")) slot.innerHTML = appLogo(slot.dataset.platIcon, 16);
    for (const btn of $$("#platform-filter [data-platform-filter]")) {
      const on = btn.dataset.platformFilter === plat;
      btn.classList.toggle("ic-chip-active", on);
      btn.setAttribute("aria-pressed", String(on));
    }
    const nativeOnly = Boolean(state.config?.native_distribution?.revision);
    for (const btn of $$("#origin-filter [data-origin-filter]")) {
      const on = btn.dataset.originFilter === origin;
      btn.classList.toggle("ic-chip-active", on);
      btn.setAttribute("aria-pressed", String(on));
      if (btn.dataset.originFilter === "Custom") {
        btn.classList.toggle("ic-chip-restricted", nativeOnly);
        btn.title = nativeOnly
          ? "Custom integrations require a separate research workspace (unavailable in Native-only profile)"
          : "Filter to custom third-party integrations";
      }
    }
    const originNote = $("#origin-filter-note");
    originNote.hidden = origin !== "Custom" || (!nativeOnly && platformIds.length > 0);
    originNote.textContent = originNote.hidden ? "" : nativeOnly
      ? "Custom integrations require a separate research workspace. This Native-only profile cannot activate them."
      : "No Custom integrations for the selected platforms.";
    const hostNote = $("#ios-host-note");
    if (hostNote) {
      const showHost = plat === "ios" || scopedApp?.platform === "ios";
      hostNote.hidden = !showHost;
      hostNote.textContent = showHost
        ? [scopedApp?.execution_note || state.apps[platformIds.find((aid) => state.apps[aid]?.platform === "ios")]?.execution_note || "", scopedApp?.device_note || ""].filter(Boolean).join(" ")
        : "";
    }

    $("#apps-count").textContent = String(matchingApps.length);
    const allChip = `<button type="button" class="ic-chip${!scopedApp ? " ic-chip-active" : ""}" data-select-app="" aria-pressed="${String(!scopedApp)}" title="Show or search across applications in this view">All apps</button>`;
    const appChip = (aid) => {
      const app = state.apps[aid];
      const activeCls = aid === state.selectedAppId ? " ic-chip-active" : "";
      const hasCompat = !compatApps || !state.compatibleOnly ||
        app.actions.some((a) => compatApps?.[aid]?.[a.id]?.status === "compatible");
      const dimCls = hasCompat ? "" : " ic-app-no-compat";
      const badge = origin === app.integration_class ? "" : originBadge(app.integration_class);
      return `<button type="button" class="ic-chip${activeCls}${dimCls}" data-select-app="${esc(aid)}" aria-pressed="${String(aid === state.selectedAppId)}">${appLogo(aid, 16)}<span>${esc(inventoryAppName(app))}</span>${badge}</button>`;
    };
    const appGroup = (platform, label) => {
      const apps = matchingApps.filter((aid) => appPlatformOf(state.apps[aid]) === platform);
      if (!apps.length) return "";
      return `<section class="ic-app-group" aria-label="${label} applications"><h3>${label}</h3><div class="ic-chip-pool">${apps.map(appChip).join("")}</div></section>`;
    };
    const chips = plat === "all" ? appGroup("android", "Android") + appGroup("ios", "iOS")
      : `<div class="ic-chip-pool">${matchingApps.map(appChip).join("")}</div>`;
    $("#app-chips").innerHTML = platformIds.length ? allChip + chips : "";

    let actionsList = [];
    const candidateAppIds = scopedApp ? [scopedApp.id] : platformIds;
    for (const aid of candidateAppIds) {
      const app = state.apps[aid];
      if (!app) continue;
      const appName = inventoryAppName(app);
      for (const act of app.actions) {
        if (matchesAction(app, act) && matchesActionTerms(app, appName, act)) {
          actionsList.push({ appId: aid, appName, act });
        }
      }
    }

    const compatBtn = $("#compat-only-btn");
    if (compatBtn) {
      compatBtn.hidden = state.selectedNodes.size !== 1;
      if (state.selectedNodes.size !== 1) state.compatibleOnly = false;
      compatBtn.setAttribute("aria-pressed", String(state.compatibleOnly));
    }

    if (compatApps && state.compatibleOnly) {
      actionsList = actionsList.filter(({ appId, act }) => compatApps?.[appId]?.[act.id]?.status === "compatible");
    }

    $("#actions-count").textContent = String(actionsList.length);
    if (compatApps) {
      const rank = ({appId, act}) => {
        const c = compatApps[appId]?.[act.id];
        return c?.status === "compatible" ? (c.continuation ? 0 : 1)
          : c?.status === "prerequisite" ? 2 : c?.status === "incompatible" ? 4 : 3;
      };
      actionsList.sort((a,b)=>rank(a)-rank(b));
    }
    const showAppInAction = !scopedApp;
    const scopedLabel = scopedApp ? inventoryAppName(scopedApp) : "";
    const emptyMsg = state.compatibleOnly
      ? (scopedApp ? `No actions in ${scopedLabel} are known to follow this step. Try All apps or turn off the sequence filter.` : "No actions are known to follow this step. Turn off the sequence filter to see all actions.")
      : (scopedApp && q ? `No actions matching "${q}" in ${scopedLabel} — click ${scopedLabel} or All apps to search globally.` : "No matching actions.");
    $("#action-chips").innerHTML = actionsList.map(({ appId, appName, act }) => {
      const app = state.apps[appId];
      const compat = compatApps?.[appId]?.[act.id];
      const tone = compat ? (compat.tone || (compat.status === "compatible" ? "green" : compat.status === "incompatible" ? "grey" : "amber")) : "";
      const compatCls = compat ? ` ic-tone-${tone} ic-compat-${compat.status}` : "";
      const compatDot = followStateBadge(compat);
      const sequence = actionSequenceLabel(compat?.status);
      const platReason = platformCompatReason(app, activePhonePlat);
      const tip = [act.description || act.label, `(${appName})`, platReason].filter(Boolean).join(" ");
      const appNameHtml = showAppInAction ? ` <span class="ic-muted">${esc(appName)}</span>` : "";
      const platNoteHtml = platReason ? ` <span class="ic-muted" title="${esc(platReason)}">· ${esc(platReason)}</span>` : "";
      const ariaParts = [act.label, sequence, platReason].filter(Boolean).join(" · ");
      return `<div class="ic-chip ic-chip-action${compatCls}" draggable="true" tabindex="0" role="button" data-drag-app="${esc(appId)}" data-drag-action="${esc(act.id)}" ` +
        `title="${esc(tip)}" aria-label="${esc(ariaParts)}"><span class="ic-with-logo">${appLogo(appId, 16)}<span>${esc(act.label)}</span></span>${appNameHtml}${compatDot}${platNoteHtml}${originBadge(actionOrigin(app, act))}</div>`;
    }).join("") || `<span class="ic-muted">${esc(emptyMsg)}</span>`;
    renderSequenceDetails(actionsList, compatApps);
    revealCatalogue();
  }

  return { switchInventoryTab, renderBookOptionsHtml, canonicalFieldNumber, renderBlueprintInventory, renderInventory };
}
