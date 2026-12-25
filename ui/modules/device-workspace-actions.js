import { esc, phoneDisplayName } from "/modules/text.js";

export function createPhoneProfileLoader({
  $, state, devModal, api, seedDevModalDrafts, renderDeviceConfigModal,
  recomputeDevModalDirty, refreshLinkedRecipientChoices
}) {
  function showDeviceProfilePending(shell) {
    shell.innerHTML = `<div class="ic-dev-modal-head"><div class="ic-dev-head-copy"><h2 id="dev-modal-title" tabindex="-1">Phone profile</h2></div>
      <button type="button" class="ic-dialog-x" data-dev-close aria-label="Close">×</button></div>
      <div class="ic-dev-panel"><p role="status" class="ic-muted">Loading saved phone profile…</p></div>`;
  }

  async function reloadDeviceModalWorkspace({ preserveDirty = true } = {}) {
    const { deviceId, epochId } = devModal;
    const dlg = $("#device-config-modal");
    const shell = $("#dev-modal-shell");
    if (!deviceId || !dlg?.open || !shell || devModal.mode !== "device") return false;
    const generation = ++devModal.loadGeneration;
    const live = () => dlg.open && devModal.mode === "device" && devModal.deviceId === deviceId
      && devModal.epochId === epochId && devModal.loadGeneration === generation;
    const pendingFirstLoad = !devModal.workspace;
    if (pendingFirstLoad && shell.querySelector("[data-dev-retry-load]")) {
      showDeviceProfilePending(shell);
      $("#dev-modal-title")?.focus();
    } else {
      const retry = shell.querySelector("[data-dev-retry-load]");
      if (retry) retry.disabled = true;
    }
    try {
      const params = new URLSearchParams({ view: "canvas-profile" });
      if (epochId) params.set("epoch_id", epochId);
      const ws = await api(`devices/${encodeURIComponent(deviceId)}?${params}`);
      if (!live()) return false;
      if (ws?.device?.id !== deviceId || !Array.isArray(ws.personas) || ws.preflight?.overall !== "not_checked") {
        throw new Error("Unexpected phone profile response");
      }
      const savedDraft = (preserveDirty && devModal.dirty && devModal.draftOverview && devModal.draftDefaults && devModal.workspace?.device?.id === deviceId)
        ? {
            overview: { ...devModal.draftOverview },
            defaults: {
              ...devModal.draftDefaults,
              interruption_policy: { ...(devModal.draftDefaults.interruption_policy || {}) },
            },
            defaultsTouched: Boolean(devModal.defaultsTouched),
          }
        : null;
      devModal.workspace = ws;
      devModal.personas = ws.personas;
      state.personas = ws.personas;
      seedDevModalDrafts(ws);
      if (savedDraft) {
        devModal.draftOverview = savedDraft.overview;
        devModal.draftDefaults = savedDraft.defaults;
        devModal.defaultsTouched = savedDraft.defaultsTouched;
      }
      renderDeviceConfigModal();
      if (savedDraft) recomputeDevModalDirty();
      if (devModal.tab === "recipients") void refreshLinkedRecipientChoices();
      if (pendingFirstLoad) {
        const heading = $("#dev-modal-title");
        heading?.setAttribute("tabindex", "-1");
        heading?.focus({ preventScroll: true });
      }
      return true;
    } catch {
      if (!live()) return false;
      if (pendingFirstLoad) showDeviceProfilePending(shell);
      shell.querySelector("[data-dev-load-error]")?.remove();
      const status = pendingFirstLoad ? shell.querySelector('[role="status"]') : null;
      status?.remove();
      const message = pendingFirstLoad ? "Couldn’t load this phone profile. Try again or close to keep planning."
        : "Couldn’t refresh this phone profile. The details shown are from the previous load.";
      shell.querySelector(".ic-dev-modal-head")?.insertAdjacentHTML("afterend",
        `<div data-dev-load-error class="ic-dev-inline-alert ic-dev-inline-alert-err" role="alert">
          <span>${message}</span>
          <button type="button" class="ic-btn-xs" data-dev-retry-load${preserveDirty ? "" : ' data-dev-retry-discard'}>Retry</button>
        </div>`);
      shell.querySelector("[data-dev-retry-load]")?.focus({ preventScroll: true });
      return false;
    }
  }
  return { showDeviceProfilePending, reloadDeviceModalWorkspace };
}

export function createDeviceWorkspaceActions({
  $, state, devModal, api, attemptCloseDeviceModal, markDevModalDirty, openDeviceConfigModal,
  openPersonasManagerModal, playSound, recomputeDevModalDirty, refreshDevicesAndReconciliations,
  refreshLinkedRecipientChoices, reloadDeviceModalWorkspace, renderDeviceConfigModal,
  saveDeviceModalProfile, scheduleValidation, seedDevModalDrafts, toast
}) {
  async function resolveReconciliationFromUi(recId, actionType, scopePrefix) {
    try {
      if (actionType === "associate") {
        const devSel = $(`#${CSS.escape(scopePrefix)}-rec-sel-${CSS.escape(recId)}`);
        const deviceId = devSel?.value || "";
        if (!deviceId) { toast("Select an existing device profile first.", true); return; }
        await api(`reconciliations/${encodeURIComponent(recId)}/resolve`, {
          action: "link_existing",
          resolution: "associate",
          device_id: deviceId,
        });
        toast("Associated discovered handset with existing device profile.");
      } else {
        const aliasInp = $(`#${CSS.escape(scopePrefix)}-rec-alias-${CSS.escape(recId)}`);
        const alias = String(aliasInp?.value || "").trim();
        await api(`reconciliations/${encodeURIComponent(recId)}/resolve`, {
          action: "create_new",
          resolution: "new_device",
          alias,
        });
        toast("Registered discovered handset as a new device profile.");
      }
      await refreshDevicesAndReconciliations();
      if ($("#device-config-modal")?.open && devModal.mode === "device") {
        await reloadDeviceModalWorkspace();
      }
    } catch (err) {
      toast(err.message, true);
    }
  }

  function bindDeviceConfigModal() {
    const dlg = $("#device-config-modal");
    if (!dlg) return;

    let crossSearchTimer = null;
    let crossSearchSeq = 0;

    async function runCrossPhoneSearch() {
      const inp = $("#recip-cross-search");
      const out = $("#recip-cross-results");
      const help = $("#recip-cross-help");
      if (!inp || !out) return;
      const q = inp.value.trim();
      const pkg = $("#recip-app-pkg")?.value || "";
      const seq = ++crossSearchSeq;
      if (!q) {
        out.innerHTML = "";
        if (help) help.textContent = "Matches across connected and previously known phones. Select a match to fill details below.";
        return;
      }
      if (help) help.textContent = "Searching saved accounts and contacts…";
      try {
        const res = await api(`accounts?search_app=${encodeURIComponent(pkg)}&q=${encodeURIComponent(q)}`);
        if (seq !== crossSearchSeq || !out.isConnected) return;
        const rows = Array.isArray(res) ? res : (res?.matches || res?.items || res?.accounts || []);
        if (!rows.length) {
          out.innerHTML = "";
          if (help) help.textContent = "No matching accounts or contacts found. You can enter details manually below.";
          return;
        }
        const phoneName = (did, fallback) => {
          const d = (state.devices || []).find((x) => x.id === did);
          return d ? phoneDisplayName(d, state.devices) : (fallback || did || "Unregistered phone");
        };
        out.innerHTML = rows.slice(0, 12).map((m) => {
          const name = m.display_name || m.exact_display_name || m.name || "";
          const ident = m.identifier || m.login_identifier || m.target_identifier || m.handle || "";
          const did = m.source === "contact_binding"
            ? (m.target_device_id || m.device_id || "")
            : (m.device_id || m.target_device_id || "");
          const acctId = m.source === "contact_binding"
            ? (m.target_account_id || "")
            : (m.account_id || m.id || "");
          const devLabel = m.device_alias || m.alias || phoneName(did, m.phone_label);
          const kindLabel = m.kind || m.source || (m.login_identifier ? "Account" : "Contact");
          return `<button type="button" class="ic-dev-item-row" role="option" data-cross-fill="1"` +
            ` data-fill-name="${esc(name)}"` +
            ` data-fill-ident="${esc(ident)}"` +
            ` data-fill-device="${esc(did)}"` +
            ` data-fill-account="${esc(acctId)}"` +
            ` data-fill-phone-label="${esc(devLabel)}"` +
            ` style="width:100%;text-align:left;cursor:pointer;padding:6px 8px;background:var(--puma-bg-surface,#FFFFFF);">` +
            `<div class="ic-dev-item-main" style="min-width:0;">` +
              `<div style="min-width:0;">` +
                `<div><strong>${esc(name || ident || "Unnamed")}</strong>${ident && name ? ` <span class="ic-muted">· <code>${esc(ident)}</code></span>` : ""}</div>` +
                `<div class="ic-muted" style="font-size:11px;">${esc(kindLabel)} · ${esc(devLabel)}</div>` +
              `</div>` +
            `</div>` +
            `<span class="ic-dev-badge">Use</span>` +
          `</button>`;
        }).join("");
        if (help) help.textContent = `${rows.length} match${rows.length === 1 ? "" : "es"} found across all phones. Click a match to fill details below.`;
      } catch {
        if (seq !== crossSearchSeq || !out.isConnected) return;
        out.innerHTML = "";
        if (help) help.textContent = "Could not search saved accounts right now. You can still enter details manually below.";
      }
    }

    dlg.addEventListener("close", () => {
      if (!dlg.open) devModal.loadGeneration++;
    });

    dlg.addEventListener("cancel", (e) => {
      if (devModal.pendingDelete) {
        e.preventDefault();
        devModal.pendingDelete = null;
        renderDeviceConfigModal();
        return;
      }
      if (devModal.mode === "device" && devModal.dirty) {
        e.preventDefault();
        devModal.confirmDiscard = true;
        devModal.pendingAction = null;
        renderDeviceConfigModal();
      } else {
        devModal.dirty = false;
      }
    });

    dlg.addEventListener("click", async (e) => {
      if (e.target === dlg) {
        attemptCloseDeviceModal();
        return;
      }
      if (e.target.closest("[data-dev-close]")) {
        attemptCloseDeviceModal();
        return;
      }
      if (e.target.closest("[data-dev-keep-editing]")) {
        devModal.confirmDiscard = false;
        devModal.pendingAction = null;
        renderDeviceConfigModal();
        return;
      }
      if (e.target.closest("[data-dev-discard-close]")) {
        const nextAct = devModal.pendingAction;
        devModal.dirty = false;
        devModal.confirmDiscard = false;
        devModal.pendingAction = null;
        if (typeof nextAct === "function") {
          await nextAct();
        } else {
          dlg.close();
        }
        return;
      }
      if (e.target.closest("[data-dev-save-close]")) {
        const nextAct = devModal.pendingAction;
        if (typeof nextAct === "function") {
          const ok = await saveDeviceModalProfile(false);
          if (ok) {
            devModal.pendingAction = null;
            await nextAct();
          }
        } else {
          await saveDeviceModalProfile(true);
        }
        return;
      }
      if (e.target.closest("[data-dev-del-cancel]")) {
        devModal.pendingDelete = null;
        renderDeviceConfigModal();
        return;
      }
      if (e.target.closest("[data-dev-del-confirm]")) {
        const pd = devModal.pendingDelete;
        if (!pd) return;
        devModal.pendingDelete = null;
        try {
          if (pd.kind === "account") {
            await api(`accounts/${encodeURIComponent(pd.id)}/delete`, {});
            if (devModal.editingAccountId === pd.id) devModal.editingAccountId = "";
            await reloadDeviceModalWorkspace();
            scheduleValidation(20);
            toast("Deleted test account.");
          } else if (pd.kind === "recipient") {
            await api(`contacts/${encodeURIComponent(pd.id)}/delete`, {});
            await reloadDeviceModalWorkspace();
            scheduleValidation(20);
            toast("Deleted recipient.");
          } else if (pd.kind === "persona") {
            await api(`personas/${encodeURIComponent(pd.id)}/delete`, {});
            if (devModal.editingPersonaId === pd.id) devModal.editingPersonaId = "";
            devModal.personas = await api("personas");
            state.personas = devModal.personas;
            await refreshDevicesAndReconciliations();
            renderDeviceConfigModal();
            toast("Deleted test persona.");
          }
        } catch (err) { toast(err.message, true); renderDeviceConfigModal(); }
        return;
      }
      const retryLoad = e.target.closest("[data-dev-retry-load]");
      if (retryLoad) {
        await reloadDeviceModalWorkspace({ preserveDirty: !retryLoad.hasAttribute("data-dev-retry-discard") });
        return;
      }
      if (e.target.closest("[data-dev-reload-latest]")) {
        if (await reloadDeviceModalWorkspace({ preserveDirty: false })) toast("Reloaded latest device profile.");
        return;
      }
      if (e.target.id === "dev-save-profile-btn") {
        await saveDeviceModalProfile(false);
        return;
      }
      if (e.target.closest("[data-dev-clock-clear]")) {
        if (!devModal.deviceId) return;
        try {
          await api(`devices/${encodeURIComponent(devModal.deviceId)}/clock`, {
            timezone: "",
            custom_time_iso: "",
            clear: true,
          });
          await reloadDeviceModalWorkspace();
          playSound("interface", "save");
          toast("Phone clock reset to automatic (ADB observed).");
        } catch (err) { toast(err.message, true); }
        return;
      }
      const crossFill = e.target.closest("[data-cross-fill]");
      if (crossFill) {
        const nameInp = $("#recip-name");
        const identInp = $("#recip-ident");
        const linkSel = $("#recip-link-phone");
        const peerSel = $("#recip-peer-account");
        const help = $("#recip-cross-help");
        const out = $("#recip-cross-results");
        const fillName = crossFill.dataset.fillName || "";
        const fillIdent = crossFill.dataset.fillIdent || "";
        const fillDev = crossFill.dataset.fillDevice || "";
        const fillAcct = crossFill.dataset.fillAccount || "";
        const fillPhoneLbl = crossFill.dataset.fillPhoneLabel || "";
        if (nameInp && fillName) nameInp.value = fillName;
        if (identInp) identInp.value = fillIdent;
        if (linkSel) {
          if (fillDev && Array.from(linkSel.options).some((opt) => opt.value === fillDev)) {
            linkSel.value = fillDev;
          } else if (fillDev === devModal.deviceId) {
            linkSel.value = "";
          }
        }
        if (peerSel && fillAcct && Array.from(peerSel.options).some((opt) => opt.value === fillAcct)) {
          peerSel.value = fillAcct;
        }
        if (out) out.innerHTML = "";
        if (help) {
          help.textContent = fillPhoneLbl
            ? `Filled from ${fillPhoneLbl}. Review the details below and select Add recipient.`
            : "Filled from saved match. Review the details below and select Add recipient.";
        }
        nameInp?.focus();
        return;
      }
      const tabBtn = e.target.closest("[data-dev-tab]");
      if (tabBtn) {
        devModal.tab = tabBtn.dataset.devTab;
        renderDeviceConfigModal();
        if (devModal.tab === "recipients") void refreshLinkedRecipientChoices();
        return;
      }
      const openPerBtn = e.target.closest("[data-open-personas]");
      if (openPerBtn) {
        const curDev = devModal.deviceId;
        const startNew = openPerBtn.dataset.openPersonas === "new";
        const proceed = () => openPersonasManagerModal(curDev, startNew);
        if (devModal.mode === "device" && devModal.dirty) {
          devModal.confirmDiscard = true;
          devModal.pendingAction = proceed;
          renderDeviceConfigModal();
          return;
        }
        await proceed();
        return;
      }
      if (e.target.closest("[data-per-back-device]")) {
        if (devModal.returnDeviceId) {
          await openDeviceConfigModal(devModal.returnDeviceId, "overview");
        }
        return;
      }
      const verConfirm = e.target.closest("[data-ver-confirm]");
      if (verConfirm) {
        if (!devModal.deviceId) return;
        const tid = verConfirm.dataset.verConfirm;
        const dtInput = dlg.querySelector(`[data-ver-input="${CSS.escape(tid)}"]`);
        let installedAt = String(dtInput?.value || "").trim();
        if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(installedAt)) {
          installedAt = `${installedAt}:00`;
        }
        verConfirm.disabled = true;
        try {
          await api(`devices/${encodeURIComponent(devModal.deviceId)}/version-changes`, {
            task_id: tid,
            installed_at: installedAt,
            dismiss: false,
          });
          await reloadDeviceModalWorkspace();
          playSound("interface", "save");
          toast("Saved install date to Journal.");
        } catch (err) {
          toast(err.message, true);
          if (verConfirm.isConnected) verConfirm.disabled = false;
        }
        return;
      }
      const verDismiss = e.target.closest("[data-ver-dismiss]");
      if (verDismiss) {
        if (!devModal.deviceId) return;
        const tid = verDismiss.dataset.verDismiss;
        verDismiss.disabled = true;
        try {
          await api(`devices/${encodeURIComponent(devModal.deviceId)}/version-changes`, {
            task_id: tid,
            dismiss: true,
          });
          await reloadDeviceModalWorkspace();
          toast("Dismissed update notice.");
        } catch (err) {
          toast(err.message, true);
          if (verDismiss.isConnected) verDismiss.disabled = false;
        }
        return;
      }
      const recAssoc = e.target.closest("[data-rec-associate]");
      if (recAssoc) {
        await resolveReconciliationFromUi(recAssoc.dataset.recAssociate, "associate", recAssoc.dataset.recScope || "modal");
        return;
      }
      const recNew = e.target.closest("[data-rec-new]");
      if (recNew) {
        await resolveReconciliationFromUi(recNew.dataset.recNew, "new_device", recNew.dataset.recScope || "modal");
        return;
      }
      const acctConfirm = e.target.closest("[data-acct-confirm]");
      if (acctConfirm) {
        try {
          await api(`accounts/${encodeURIComponent(acctConfirm.dataset.acctConfirm)}/confirm`, { actor: "practitioner" });
          await reloadDeviceModalWorkspace();
          scheduleValidation(20);
          toast("Manual device login confirmed.");
        } catch (err) { toast(err.message, true); }
        return;
      }
      const acctEdit = e.target.closest("[data-acct-edit]");
      if (acctEdit) {
        devModal.editingAccountId = acctEdit.dataset.acctEdit;
        devModal.showAddAccountForm = true;
        renderDeviceConfigModal();
        $("#acct-disp")?.focus();
        return;
      }
      if (e.target.closest("[data-acct-show-form]")) {
        devModal.editingAccountId = "";
        devModal.showAddAccountForm = true;
        renderDeviceConfigModal();
        $("#acct-pkg-sel")?.focus();
        return;
      }
      if (e.target.closest("[data-acct-cancel-edit]")) {
        devModal.editingAccountId = "";
        devModal.showAddAccountForm = false;
        renderDeviceConfigModal();
        return;
      }
      if (e.target.closest("[data-recip-show-quick-acct]")) {
        devModal.showQuickRecipAccount = true;
        renderDeviceConfigModal();
        $("#qacct-disp")?.focus();
        return;
      }
      if (e.target.closest("[data-recip-hide-quick-acct]")) {
        devModal.showQuickRecipAccount = false;
        renderDeviceConfigModal();
        return;
      }
      if (e.target.closest("[data-recip-goto-accounts]")) {
        devModal.returnToTab = "recipients";
        devModal.showAddAccountForm = true;
        devModal.tab = "accounts";
        renderDeviceConfigModal();
        $("#acct-pkg-sel")?.focus();
        return;
      }
      const acctDel = e.target.closest("[data-acct-delete]");
      if (acctDel) {
        const aid = acctDel.dataset.acctDelete;
        const acctObj = (devModal.workspace?.accounts || []).find((a) => a.id === aid);
        const lbl = acctObj?.display_name || acctObj?.login_identifier || acctObj?.app_package || "account";
        devModal.pendingDelete = { kind: "account", id: aid, label: lbl };
        renderDeviceConfigModal();
        $("#device-config-modal [data-dev-del-cancel]")?.focus();
        return;
      }
      const appFilterBtn = e.target.closest("[data-app-filter]");
      if (appFilterBtn) {
        devModal.appFilter = appFilterBtn.dataset.appFilter;
        renderDeviceConfigModal();
        return;
      }
      const recipAppBtn = e.target.closest("[data-recip-app]");
      if (recipAppBtn) {
        devModal.recipAppFilter = recipAppBtn.dataset.recipApp;
        renderDeviceConfigModal();
        return;
      }
      const recipDel = e.target.closest("[data-recip-delete]");
      if (recipDel) {
        const rid = recipDel.dataset.recipDelete;
        const rObj = (devModal.workspace?.recipients || devModal.workspace?.contacts || []).find((c) => c.id === rid);
        const lbl = rObj?.exact_display_name || rObj?.target_identifier || "recipient";
        devModal.pendingDelete = { kind: "recipient", id: rid, label: lbl };
        renderDeviceConfigModal();
        $("#device-config-modal [data-dev-del-cancel]")?.focus();
        return;
      }
      if (e.target.closest("[data-dev-reset-defaults]")) {
        try {
          const ws = devModal.workspace;
          const prevOverview = devModal.dirty && devModal.draftOverview ? { ...devModal.draftOverview } : null;
          const updated = await api(`devices/${encodeURIComponent(devModal.deviceId)}/update`, {
            expected_version: ws.profile_revision,
            defaults: null,
          });
          devModal.workspace = updated;
          seedDevModalDrafts(updated);
          if (prevOverview) {
            devModal.draftOverview = prevOverview;
            recomputeDevModalDirty();
          }
          renderDeviceConfigModal();
          scheduleValidation(20);
          toast("Reset device execution defaults to inherited baseline.");
        } catch (err) { toast(err.message, true); }
        return;
      }
      if (e.target.closest("[data-ph-add]")) {
        devModal.personaHandlesDraft.push({ pkg: "", login_identifier: "", display_name: "" });
        renderDeviceConfigModal();
        return;
      }
      const phRem = e.target.closest("[data-ph-remove]");
      if (phRem) {
        devModal.personaHandlesDraft.splice(Number(phRem.dataset.phRemove), 1);
        renderDeviceConfigModal();
        return;
      }
      const perEdit = e.target.closest("[data-per-edit]");
      if (perEdit) {
        devModal.editingPersonaId = perEdit.dataset.perEdit;
        devModal.personaHandlesDraft = [];
        renderDeviceConfigModal();
        $("#per-form-name")?.focus();
        return;
      }
      if (e.target.closest("[data-per-cancel-edit]")) {
        devModal.editingPersonaId = "";
        devModal.personaHandlesDraft = [];
        renderDeviceConfigModal();
        return;
      }
      const perDel = e.target.closest("[data-per-delete]");
      if (perDel) {
        const pid = perDel.dataset.perDelete;
        const pObj = (devModal.personas || []).find((p) => p.id === pid);
        devModal.pendingDelete = { kind: "persona", id: pid, label: pObj?.name || "persona" };
        renderDeviceConfigModal();
        $("#device-config-modal [data-dev-del-cancel]")?.focus();
        return;
      }
    });

    dlg.addEventListener("input", (e) => {
      const ovField = e.target?.dataset?.ovField;
      if (ovField && devModal.draftOverview) {
        devModal.draftOverview[ovField] = e.target.value;
        if (ovField === "alias") {
          const titleEl = $("#dev-modal-title");
          if (titleEl) titleEl.textContent = e.target.value.trim() || devModal.workspace?.device?.model || "Device";
        }
        markDevModalDirty();
        return;
      }
      const defField = e.target?.dataset?.defField;
      if (defField && devModal.draftDefaults) {
        devModal.draftDefaults[defField] = defField === "timeout_s" ? Number(e.target.value || 120) : e.target.value;
        devModal.defaultsTouched = true;
        markDevModalDirty();
        return;
      }
      if (e.target.id === "dev-app-search") {
        const pos = e.target.selectionStart;
        devModal.appSearch = e.target.value;
        renderDeviceConfigModal();
        const el = $("#dev-app-search");
        if (el) { el.focus(); el.setSelectionRange?.(pos, pos); }
        return;
      }
      if (e.target.id === "dev-recip-search") {
        const pos = e.target.selectionStart;
        devModal.recipSearch = e.target.value;
        renderDeviceConfigModal();
        const el = $("#dev-recip-search");
        if (el) { el.focus(); el.setSelectionRange?.(pos, pos); }
        return;
      }
      if (e.target.id === "recip-cross-search") {
        if (crossSearchTimer) clearTimeout(crossSearchTimer);
        crossSearchTimer = setTimeout(() => { void runCrossPhoneSearch(); }, 180);
        return;
      }
      if (e.target.dataset.phPkg !== undefined) {
        devModal.personaHandlesDraft[Number(e.target.dataset.phPkg)].pkg = e.target.value;
      } else if (e.target.dataset.phLogin !== undefined) {
        devModal.personaHandlesDraft[Number(e.target.dataset.phLogin)].login_identifier = e.target.value;
      } else if (e.target.dataset.phDisp !== undefined) {
        devModal.personaHandlesDraft[Number(e.target.dataset.phDisp)].display_name = e.target.value;
      }
    });

    dlg.addEventListener("change", async (e) => {
      if (e.target?.dataset?.ovField) {
        devModal.draftOverview[e.target.dataset.ovField] = e.target.value;
        markDevModalDirty();
        return;
      }
      if (e.target?.dataset?.defField) {
        devModal.draftDefaults[e.target.dataset.defField] = e.target.dataset.defField === "timeout_s"
          ? Number(e.target.value || 120)
          : e.target.value;
        devModal.defaultsTouched = true;
        markDevModalDirty();
        return;
      }
      if (e.target?.dataset?.defBool) {
        devModal.draftDefaults[e.target.dataset.defBool] = Boolean(e.target.checked);
        devModal.defaultsTouched = true;
        markDevModalDirty();
        return;
      }
      if (e.target?.dataset?.defIp) {
        devModal.draftDefaults.interruption_policy[e.target.dataset.defIp] = e.target.value;
        devModal.defaultsTouched = true;
        markDevModalDirty();
        return;
      }
      if (e.target.id === "dev-show-sys-pkgs") {
        devModal.showSystemPackages = Boolean(e.target.checked);
        renderDeviceConfigModal();
        return;
      }
      if (e.target.id === "dev-hist-epoch") {
        const targetEpoch = e.target.value;
        const curEpoch = devModal.epochId || "";
        const proceed = async () => {
          devModal.epochId = targetEpoch;
          await reloadDeviceModalWorkspace({ preserveDirty: false });
        };
        if (devModal.mode === "device" && devModal.dirty) {
          e.target.value = curEpoch;
          devModal.confirmDiscard = true;
          devModal.pendingAction = proceed;
          renderDeviceConfigModal();
          return;
        }
        await proceed();
        return;
      }
      if (e.target.id === "recip-app-pkg") {
        const acctSel = $("#recip-owner-acct");
        const accts = devModal.workspace?.accounts || [];
        const match = accts.find((a) => a.app_package === e.target.value);
        if (acctSel && match) acctSel.value = match.id;
        void refreshLinkedRecipientChoices();
        if ($("#recip-cross-search")?.value?.trim()) {
          void runCrossPhoneSearch();
        }
        return;
      }
      if (e.target.id === "recip-peer-account") {
        const phoneId = e.target.selectedOptions?.[0]?.dataset?.phoneId || "";
        const linkSel = $("#recip-link-phone");
        if (linkSel && phoneId && Array.from(linkSel.options).some((opt) => opt.value === phoneId)) {
          linkSel.value = phoneId;
        }
        return;
      }
    });

    dlg.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (e.target.id === "dev-epoch-form") {
        if (!devModal.deviceId) return;
        const fd = new FormData(e.target);
        const reason = String(fd.get("reason") || "").trim() || "Factory wipe / reprovisioned";
        try {
          const updatedWs = await api(`devices/${encodeURIComponent(devModal.deviceId)}/epochs`, { reason });
          devModal.epochId = updatedWs?.active_epoch_id || "";
          await reloadDeviceModalWorkspace({ preserveDirty: false });
          playSound("interface", "save");
          toast("Previous logs archived and new lifecycle started.");
        } catch (err) { toast(err.message, true); }
        return;
      }
      if (e.target.id === "dev-clock-form") {
        if (!devModal.deviceId) return;
        const fd = new FormData(e.target);
        const tz = String(fd.get("timezone") || "").trim();
        let customIso = String(fd.get("custom_time_iso") || "").trim();
        if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(customIso)) {
          customIso = `${customIso}:00`;
        }
        try {
          await api(`devices/${encodeURIComponent(devModal.deviceId)}/clock`, {
            timezone: tz,
            custom_time_iso: customIso,
            clear: false,
          });
          await reloadDeviceModalWorkspace();
          playSound("interface", "save");
          toast("Saved phone clock & timezone settings.");
        } catch (err) { toast(err.message, true); }
        return;
      }
      if (e.target.id === "dev-acct-form") {
        const fd = new FormData(e.target);
        const acctId = String(fd.get("acct_id") || "").trim();
        const expectedVer = String(fd.get("acct_ver") || "").trim();
        const payload = {
          device_id: devModal.deviceId,
          epoch_id: devModal.workspace?.selected_epoch_id || devModal.workspace?.active_epoch_id || "",
          scope: String(fd.get("scope") || "app_account"),
          platform: devModal.workspace?.device?.platform || "android",
          app_package: String(fd.get("app_package") || "").trim(),
          display_name: String(fd.get("display_name") || "").trim(),
          login_identifier: String(fd.get("login_identifier") || "").trim(),
          status: "configured",
        };
        if (acctId) {
          payload.id = acctId;
          if (expectedVer) payload.expected_version = Number(expectedVer);
        }
        try {
          await api("accounts", payload);
          devModal.editingAccountId = "";
          devModal.showAddAccountForm = false;
          const returnTab = devModal.returnToTab || "";
          devModal.returnToTab = "";
          if (returnTab) devModal.tab = returnTab;
          await reloadDeviceModalWorkspace();
          scheduleValidation(20);
          playSound("interface", "save");
          toast("Saved test account.");
        } catch (err) { toast(err.message, true); }
        return;
      }
      if (e.target.id === "dev-quick-acct-form") {
        const fd = new FormData(e.target);
        const pkg = String(fd.get("app_package") || "").trim();
        const payload = {
          device_id: devModal.deviceId,
          epoch_id: devModal.workspace?.selected_epoch_id || devModal.workspace?.active_epoch_id || "",
          scope: "app_account",
          platform: devModal.workspace?.device?.platform || "android",
          app_package: pkg,
          display_name: String(fd.get("display_name") || "").trim(),
          login_identifier: String(fd.get("login_identifier") || "").trim(),
          status: "configured",
        };
        try {
          const created = await api("accounts", payload);
          devModal.showQuickRecipAccount = false;
          await reloadDeviceModalWorkspace();
          const acctSel = $("#recip-owner-acct");
          if (acctSel && created?.id) acctSel.value = created.id;
          const pkgSel = $("#recip-app-pkg");
          if (pkgSel && pkg) pkgSel.value = pkg;
          scheduleValidation(20);
          playSound("interface", "save");
          toast("Created account and selected it for recipient binding.");
        } catch (err) { toast(err.message, true); }
        return;
      }
      if (e.target.id === "dev-recip-form") {
        const fd = new FormData(e.target);
        const ownerAccountId = String(fd.get("owner_account_id") || "").trim();
        if (!ownerAccountId) {
          toast("Select an owner device account first.", true);
          return;
        }
        const grp = String(fd.get("group_identifier") || "").trim();
        const linked = $("#recip-peer-account")?.selectedOptions?.[0];
        const explicitPhoneId = String(fd.get("target_device_id") || "").trim();
        const targetDeviceId = explicitPhoneId || linked?.dataset?.phoneId || "";
        const createTargetAccount = Boolean($("#recip-create-target-account")?.checked);
        if (createTargetAccount && !targetDeviceId) {
          toast("Choose a phone under 'Link to phone' to save this handle onto it.", true);
          return;
        }
        const payload = {
          owner_account_id: ownerAccountId,
          app_package: String(fd.get("app_package") || "").trim(),
          exact_display_name: String(fd.get("exact_display_name") || "").trim(),
          target_identifier: String(fd.get("target_identifier") || "").trim(),
          target_persona_id: String(fd.get("target_persona_id") || "").trim(),
          target_account_id: String(fd.get("target_account_id") || "").trim(),
          target_device_id: targetDeviceId,
          group_identifier: grp,
          notes: grp,
          ...(createTargetAccount ? { create_target_account: true } : {}),
        };
        try {
          await api(`accounts/${encodeURIComponent(ownerAccountId)}/contacts`, payload);
          await reloadDeviceModalWorkspace();
          scheduleValidation(20);
          playSound("interface", "save");
          toast(createTargetAccount
            ? "Added recipient and requested saving the handle onto the linked phone."
            : "Added recipient.");
        } catch (err) { toast(err.message, true); }
        return;
      }
      if (e.target.id === "dev-persona-form") {
        const fd = new FormData(e.target);
        const pid = String(fd.get("persona_id") || "").trim();
        const pver = String(fd.get("persona_ver") || "").trim();
        const handles = {};
        for (const h of devModal.personaHandlesDraft || []) {
          const pkg = String(h.pkg || "").trim();
          const login = String(h.login_identifier || "").trim();
          const disp = String(h.display_name || "").trim();
          if (pkg && (login || disp)) {
            handles[pkg] = { login_identifier: login, display_name: disp || login };
          }
        }
        const payload = {
          name: String(fd.get("name") || "").trim(),
          default_device_id: String(fd.get("default_device_id") || "").trim(),
          notes: String(fd.get("notes") || "").trim(),
          handles,
        };
        if (pid) {
          payload.id = pid;
          if (pver) payload.expected_version = Number(pver);
        }
        try {
          const saved = await api("personas", payload);
          devModal.editingPersonaId = "";
          devModal.personaHandlesDraft = [];
          devModal.personas = await api("personas");
          state.personas = devModal.personas;
          await refreshDevicesAndReconciliations();
          if (devModal.returnDeviceId && !pid) {
            // Return straight back to device overview if triggered via "+ New persona"
            await openDeviceConfigModal(devModal.returnDeviceId, "overview");
            if (devModal.draftOverview) {
              devModal.draftOverview.persona_id = saved.id;
              markDevModalDirty();
              renderDeviceConfigModal();
            }
          } else {
            renderDeviceConfigModal();
          }
          playSound("interface", "save");
          toast(`Saved persona '${saved.name}'.`);
        } catch (err) { toast(err.message, true); }
      }
    });
  }

  return { resolveReconciliationFromUi, bindDeviceConfigModal };
}
