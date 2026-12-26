import { esc } from "/modules/text.js";
import { appLogo } from "/icons.js";

export function bindDialogInteractions({
  $, $$, state, api, applyFix, applyLoadedScenario, confirmUnsavedScenarioChanges, dispatchState,
  guardMatchingRunOverlayEdit, insertSuggestedIntermediate, isScenarioDirty, loadProfileIntoModal, openEvolutionModal,
  openIntegrationsModal, openStepInspectDialog, playSound, refreshBootstrapCatalog, registerReviewedBundle, renderCanvas,
  renderDeviceControl, runScenario, scheduleValidation, snapshotHistory, spawnControlNode, toast,
  validateCurrentScenario, watchCompatibility
}) {
  // Clear inline save status when defaults/profile controls change.
  const clearSaveStatus = (target) => {
    const id = target?.id || "";
    if (id.startsWith("def-")) {
      const el = $("#defaults-save-status");
      if (el) el.textContent = "";
    } else if (id.startsWith("prof-")) {
      const el = $("#profile-save-status");
      if (el) el.textContent = "";
    }
  };

  const NFI_PUMA_REPO_URL = "https://github.com/NetherlandsForensicInstitute/puma";
  const DIALOG_PKG_DATALIST_ID = "ic-dialog-app-package-suggestions";

  const collectDialogAppPackageChoices = () => {
    const byPkg = new Map();
    const addEntry = (rawPkg, rawName = "") => {
      const pkg = String(rawPkg || "").trim();
      if (!pkg) return;
      const name = String(rawName || "").trim();
      const existing = byPkg.get(pkg);
      if (!existing || (!existing.name && name && name !== pkg)) {
        byPkg.set(pkg, { pkg, name: name && name !== pkg ? name : (existing?.name || "") });
      }
    };
    for (const aid of state.appIds || []) {
      const app = state.apps?.[aid];
      if (app?.package) addEntry(app.package, app.name || app.friendly_name || aid);
    }
    for (const dev of state.devices || []) {
      if (dev?.state !== "device") continue;
      const pkgs = Array.isArray(dev.packages) ? dev.packages : (Array.isArray(dev.installed_packages) ? dev.installed_packages : []);
      for (const item of pkgs) {
        if (typeof item === "string") {
          addEntry(item, "");
        } else if (item && typeof item === "object") {
          addEntry(item.package || item.package_name || item.id, item.friendly_name || item.app_name || item.name || item.label || "");
        }
      }
      if (Array.isArray(dev.applications)) {
        for (const item of dev.applications) {
          if (item && typeof item === "object") {
            addEntry(item.package, item.friendly_name || item.app_name || item.name || "");
          }
        }
      }
    }
    return Array.from(byPkg.values()).sort((a, b) => (a.name || a.pkg).localeCompare(b.name || b.pkg));
  };

  const enhanceDialogPackageInputs = () => {
    const body = $("#aux-dialog-body");
    if (!body) return;
    const targets = $$('#int-res-pkg, input[name="package"], input[name="app_package"], input[data-package-picker]', body);
    if (!targets.length) return;
    const choices = collectDialogAppPackageChoices();
    if (!choices.length) return;
    let dl = document.getElementById(DIALOG_PKG_DATALIST_ID);
    if (!dl || !body.contains(dl)) {
      dl = document.createElement("datalist");
      dl.id = DIALOG_PKG_DATALIST_ID;
      body.appendChild(dl);
    }
    dl.innerHTML = choices.map((c) => {
      const lbl = c.name ? `${c.name} — ${c.pkg}` : c.pkg;
      return `<option value="${esc(c.pkg)}" label="${esc(lbl)}">${esc(lbl)}</option>`;
    }).join("");
    for (const inp of targets) {
      if (inp.getAttribute("list") !== DIALOG_PKG_DATALIST_ID) {
        inp.setAttribute("list", DIALOG_PKG_DATALIST_ID);
      }
      if (!inp.getAttribute("placeholder")) {
        inp.setAttribute("placeholder", "Search app name or package ID…");
      }
    }
  };

  const auxBodyEl = $("#aux-dialog-body");
  if (auxBodyEl) {
    auxBodyEl.addEventListener("focusin", (e) => {
      if (e.target?.matches?.('#int-res-pkg, input[name="package"], input[name="app_package"], input[data-package-picker]')) {
        enhanceDialogPackageInputs();
      }
    });
    if (typeof MutationObserver === "function") {
      new MutationObserver(() => enhanceDialogPackageInputs()).observe(auxBodyEl, { childList: true, subtree: true });
    }
    enhanceDialogPackageInputs();
  }

  $("#aux-dialog-body").addEventListener("input", (e) => {
    clearSaveStatus(e.target);
  });
  // Aux dialog Evolution / Validation / Integrations / Step Execution / Profiles actions
  $("#aux-dialog-body").addEventListener("change", (e) => {
    clearSaveStatus(e.target);
    const iconSlot = e.target?.id && $(`[data-app-icon-for="${CSS.escape(e.target.id)}"]`);
    if (iconSlot) iconSlot.innerHTML = appLogo(e.target.value, 16);
    if (e.target.id === "prof-dev" || e.target.id === "prof-app") {
      void loadProfileIntoModal();
    } else if (e.target.id === "int-dev-select") {
      void openIntegrationsModal(e.target.value, state.selectedAppId, "discover");
    } else if (e.target.id === "int-test-scope") {
      const wrap = $("#int-test-action-wrap");
      if (wrap) wrap.hidden = e.target.value !== "single";
    } else if (e.target.id === "int-reg-app") {
      const appObj = state.apps[e.target.value];
      const actSel = $("#int-test-action");
      if (actSel && appObj) {
        actSel.innerHTML = (appObj.actions || []).map((a) => `<option value="${esc(a.id)}">${esc(a.label)}</option>`).join("");
      }
    }
  });
  $("#aux-dialog-body").addEventListener("click", async (e) => {
    const idxStepBtn = e.target.closest("[data-inspect-step-idx]");
    if (idxStepBtn) {
      openStepInspectDialog(Number(idxStepBtn.dataset.inspectStepIdx));
      return;
    }
    if (e.target.id === "ic-step-shot-img") {
      e.target.classList.toggle("ic-test-shot-zoomed");
      return;
    }
    if (e.target.id === "int-reg-manage-btn") {
      const reg = await api("interruptions/rules");
      const rows = (reg.rules || []).map((r) => {
        const revOpts = (r.revisions || []).map((rv) => `<button type="button" class="ic-btn-xs" data-rollback-int-rule="${esc(r.rule_id)}" data-rollback-ver="${Number(rv.version)}">Rollback v${Number(rv.version)}</button>`).join(" ");
        const approveBtn = (r.trust_level === "untrusted_bundle" || r.trust_level === "ai_proposed_pending")
          ? `<button type="button" class="ic-btn-xs" data-approve-int-rule="${esc(r.rule_id)}">Approve</button>` : "";
        return `<div class="ic-issue-row"><span><strong>${esc(r.rule_id)}</strong> v${Number(r.rule_version)} · ${esc(r.category)} (${esc(r.trust_level)}, ver=${esc(r.scope?.app_version_spec || "*")})</span><span>${approveBtn} ${revOpts}</span></div>`;
      }).join("");
      $("#int-reg-list").innerHTML = `<div class="ic-muted">Registry v${Number(reg.registry_version || 1)} (${(reg.rules || []).length} rules)</div>${rows}`;
      return;
    }
    const appIntBtn = e.target.closest("[data-approve-int-rule]");
    if (appIntBtn) {
      await api(`interruptions/rules/${encodeURIComponent(appIntBtn.dataset.approveIntRule)}/approve`, {});
      toast("Approved interruption rule.");
      $("#int-reg-manage-btn")?.click();
      return;
    }
    const rbIntBtn = e.target.closest("[data-rollback-int-rule]");
    if (rbIntBtn) {
      await api(`interruptions/rules/${encodeURIComponent(rbIntBtn.dataset.rollbackIntRule)}/rollback`, { target_version: Number(rbIntBtn.dataset.rollbackVer) });
      toast("Rolled back interruption rule.");
      $("#int-reg-manage-btn")?.click();
      return;
    }
    if (e.target.id === "int-res-ai-btn") {
      const xml = $("#int-step-xml-pre")?.textContent || "";
      const cls = await api("interruptions/classify", {
        ui_hierarchy_xml: xml,
        app_id: e.target.dataset.appId || "",
        app_version: e.target.dataset.appVer || "",
      });
      if (!cls.available) {
        $("#int-res-status").textContent = cls.reason || "No local AI classifier configured.";
      } else {
        const pr = cls.proposed_rule;
        $("#int-res-category").value = pr.category;
        $("#int-res-strategy").value = pr.resolution?.strategy || "stop";
        if (pr.resolution?.selectors?.[0]) $("#int-res-selector").value = pr.resolution.selectors[0];
        $("#int-res-status").textContent = `AI proposed ${pr.category} (confidence ${(cls.confidence * 100).toFixed(0)}%; operator review required before saving).`;
      }
      return;
    }
    if (e.target.id === "int-res-manual-btn") {
      await api("interruptions/resolve", { decision: "manual_handled", remember: false });
      toast("Recorded: handled manually on handset.");
      $("#aux-dialog").close();
      return;
    }
    if (e.target.id === "int-res-stop-btn") {
      await api("interruptions/resolve", { decision: "stop", remember: false });
      toast("Run stopped at your request.");
      $("#aux-dialog").close();
      return;
    }
    if (e.target.id === "int-res-apply-btn") {
      const remember = $("#int-res-remember")?.checked === true;
      const pkg = $("#int-res-pkg")?.value.trim() || "*";
      const rids = ($("#int-res-rids")?.value || "").split(",").map((s) => s.trim()).filter(Boolean);
      const txt = ($("#int-res-text")?.value || "").trim();
      const sel = ($("#int-res-selector")?.value || "").trim();
      const cat = $("#int-res-category")?.value || "app_popup";
      const verSpec = $("#int-res-ver-scope")?.value || "*";
      const strat = $("#int-res-strategy")?.value || "stop";
      const authRef = ($("#int-res-auth")?.value || "").trim();
      const res = await api("interruptions/resolve", {
        decision: "approve_resolution",
        remember,
        rule: {
          platform: "android",
          category: cat,
          trust_level: "operator_approved",
          scope: {
            app_id: e.target.dataset.appId || "*",
            package: pkg || "*",
            app_version_spec: verSpec,
            device_id: verSpec === "*" ? "*" : (e.target.dataset.devId || "*"),
            account_id: "*",
          },
          signals: {
            package_names: pkg && pkg !== "*" ? [pkg] : [],
            resource_ids: rids,
            text_patterns: txt ? [txt] : [],
            hierarchy_signature: { min_clickable: 1 },
          },
          resolution: { strategy: strat, selectors: sel ? [sel] : [], allow_back: false },
          provenance: { source: "operator_approved", authorisation_ref: authRef },
        },
      });
      toast(res.remembered_rule ? `Resolution recorded & remembered (${res.remembered_rule.rule_id} v${res.remembered_rule.rule_version}).` : "Applied one-time resolution.");
      $("#aux-dialog").close();
      return;
    }
    const ctrl = e.target.closest("[data-ctrl]");
    if (ctrl) {
      if (ctrl.disabled || ctrl.getAttribute("aria-disabled") === "true") {
        toast("Loop, Condition, and Parallel blocks are not supported in this beta build.", true);
        return;
      }
      spawnControlNode(ctrl.dataset.ctrl, ctrl.textContent);
      $("#aux-dialog").close();
      return;
    }
    const fixBtn = e.target.closest("[data-fix-idx]");
    if (fixBtn) {
      const fix = state.activeFixList?.[Number(fixBtn.dataset.fixIdx)];
      if (fix) await applyFix(fix);
      return;
    }
    const tabBtn = e.target.closest("[data-int-tab]");
    if (tabBtn) {
      const targetTab = tabBtn.dataset.intTab;
      for (const b of $$("[data-int-tab]", $("#aux-dialog-body"))) b.setAttribute("aria-pressed", String(b.dataset.intTab === targetTab));
      for (const p of $$("[data-int-panel]", $("#aux-dialog-body"))) p.hidden = p.dataset.intPanel !== targetTab;
      if (targetTab === "upstream") window.PumaUpstreamUpdates?.refresh();
      return;
    }
    const sugBtn = e.target.closest("[data-val-suggest]");
    if (sugBtn) {
      const sug = state.lastValidation?.suggestions?.[Number(sugBtn.dataset.valSuggest)];
      $("#aux-dialog").close();
      if (sug) insertSuggestedIntermediate(sug);
      return;
    }
    try {
      const scafBtn = e.target.closest("[data-int-scaffold]");
      if (scafBtn) {
        const res = await api("integrations/scaffold", {
          package: scafBtn.dataset.intScaffold,
          name: scafBtn.dataset.intName || "",
          app_version: scafBtn.dataset.intVer || "",
          device_id: $("#int-dev-select")?.value || state.defaultDeviceId || "",
        });
        $("#int-scaffold-out").innerHTML = `
          <div class="ic-layer-card">
            <div class="ic-layer-head"><span>Custom app onboarding kit (ONBOARDING_AGENT.md)</span>
              <button type="button" id="int-import-scaffold-btn" class="ic-btn-xs">Import scaffold</button>
            </div>
            <p class="ic-muted puma-int-note">Custom integrations are welcome here — use this starter kit to add support for apps not yet included in the built-in catalogue. Once reviewed and tested, importing the scaffold makes it available straight away in your local workspace.</p>
            <p class="ic-capability-note puma-int-note"><strong>Optional — consider sharing back:</strong> If you build an integration that could help other practitioners, you are warmly encouraged to consider submitting it to <a href="${NFI_PUMA_REPO_URL}" target="_blank" rel="noopener noreferrer">NFI / PUMA on GitHub</a> so it can be considered for native support. Sharing is completely optional.</p>
            <pre class="ic-log-pre">${esc(res.agent_prompt)}\n\nCommands:\n${esc((res.commands || []).join("\n"))}</pre>
          </div>
        `;
        $("#int-scaffold-out").dataset.scaffoldBundle = JSON.stringify(res.bundle);
        return;
      }
      if (e.target.id === "int-import-scaffold-btn") {
        const bundle = JSON.parse($("#int-scaffold-out").dataset.scaffoldBundle || "{}");
        const imp = await registerReviewedBundle(bundle);
        if (!imp) return;
        await refreshBootstrapCatalog();
        toast(`Imported custom scaffold '${imp.app_id}' (${imp.supported_version}). Feel free to share tested integrations with NFI / PUMA when ready.`);
        return;
      }
      if (e.target.id === "int-export-btn") {
        const aid = $("#int-bundle-app")?.value;
        if (!aid) return;
        const bundle = await api(`integrations/${encodeURIComponent(aid)}/export`);
        const blob = new Blob([JSON.stringify(bundle, null, 2)], { type: "application/json" });
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `puma-integration-${aid}.json`;
        a.click();
        toast(`Exported '${aid}' integration bundle.`);
        return;
      }
      if (e.target.id === "int-remove-btn") {
        const aid = $("#int-bundle-app")?.value;
        if (!aid) return;
        const route = `integrations/${encodeURIComponent(aid)}/remove`;
        const review = await api(route + "-preview", {});
        if (!review.review_digest) { toast(review.reason, true); return; }
        const confirmed = await window.pumaConfirmDialog({
          title: "Retire integration?",
          message: `Retire ${review.app_id} from the active catalogue? Its files and history will be retained.`,
          confirmLabel: "Retire integration",
          cancelLabel: "Cancel",
          destructive: true,
        });
        if (!confirmed) return;
        await api(route, { review_digest: review.review_digest });
        await refreshBootstrapCatalog();
        toast(`Removed '${aid}' integration from active inventory.`);
        await openIntegrationsModal(state.defaultDeviceId, "", "import");
        return;
      }
      if (e.target.id === "int-import-btn") {
        const rawText = ($("#int-import-json")?.value || "").trim();
        if (!rawText) { toast("Paste an integration bundle JSON payload first.", true); return; }
        const imp = await registerReviewedBundle(JSON.parse(rawText));
        if (!imp) return;
        await refreshBootstrapCatalog();
        toast(`Imported custom integration '${imp.app_id}' (${imp.action_count} actions). Consider sharing it with NFI / PUMA on GitHub so it can be reviewed for native support.`);
        await openIntegrationsModal(state.defaultDeviceId, imp.app_id, "import");
        return;
      }
      if (e.target.id === "int-run-reg-btn" || e.target.id === "int-run-compat-btn") {
        const aid = $("#int-reg-app")?.value;
        const did = $("#int-reg-dev")?.value || "";
        const isPhys = e.target.id === "int-run-compat-btn";
        if (isPhys && state.activeCompatibilityId) {
          toast("A compatibility batch is already active.", true);
          return;
        }
        const panel = $("#int-reg-out");
        const reg = isPhys
          ? await watchCompatibility(await api(`integrations/${encodeURIComponent(aid)}/compatibility-test`, {
              device_id: did,
              scope: $("#int-test-scope")?.value || "scenario",
              action_id: $("#int-test-action")?.value || "",
              scenario: state.scenario,
              confirm_artefacts: $("#int-confirm-artefacts")?.checked === true,
              allow_drifted: $("#int-allow-drift")?.checked === true,
              allow_state_changing: $("#int-confirm-artefacts")?.checked === true,
            }), panel)
          : await api(`integrations/${encodeURIComponent(aid)}/regression`, { device_id: did, mode: "offline" });
        if (!reg || !panel?.isConnected) return;
        const statuses = reg.batch_results?.map((row) => ({ ...row, test_status: row.status })) || reg.action_statuses || [];
        const appActions = state.apps?.[aid]?.actions || [];
        const rowsHtml = statuses.map((st) => {
          const badgeCls = st.test_status === "passed" ? "ic-st-tested" : (st.test_status === "failed" ? "ic-st-failed" : "ic-st-configured");
          const expTag = st.exploratory && st.test_status === "passed" ? " (exploratory)" : "";
          const errDet = st.exception_type ? ` — <code>${esc(st.exception_type)}: ${esc(st.exception_message || "")}</code>` : "";
          const shotLink = st.screenshot_url ? ` <a href="${esc(st.screenshot_url)}" target="_blank">Screenshot</a>` : "";
          const action = appActions.find((a) => a.id === st.action_id);
          const actionLabel = action?.label || st.action_id;
          return `<div class="ic-issue-row"><span><strong>${esc(actionLabel)}</strong> · ${esc(st.reason)}${errDet}${shotLink}</span>` +
            `<span class="ic-badge-pill ${badgeCls}">${esc(st.test_status)}${esc(expTag)}</span></div>`;
        }).join("");
        panel.innerHTML = `<div class="ic-layer-card"><div class="ic-layer-head"><strong>${esc(reg.name)}</strong>` +
          `<span class="ic-badge-pill">${esc(reg.batch_status || reg.status_label || reg.status)}</span></div>` +
          `<div class="ic-muted">${esc(reg.version_status_label || "")} · Pinned: <code>${esc(reg.pinned_version)}</code> · Installed: <code>${esc(reg.installed_version)}</code></div>` +
          `<div class="ic-muted">Passed: ${reg.passing_actions.length} · Failed: ${reg.failing_actions.length} · Blocked: ${(reg.blocked_actions || []).length} · Pending/Unattempted: ${(reg.pending_actions || []).length}</div>` +
          `<div class="puma-int-list-scroll">${rowsHtml}</div></div>`;
        return;
      }
      if (e.target.id === "int-commission-btn") {
        const aid = $("#int-reg-app")?.value;
        const did = $("#int-reg-dev")?.value || "";
        const com = await api(`integrations/${encodeURIComponent(aid)}/repair-commission`, { device_id: did });
        $("#int-reg-out").innerHTML = `<pre class="ic-log-pre">${esc(com.commission_markdown)}</pre>`;
        return;
      }
      if (e.target.id === "reg-dev-save-btn") {
        const alias = ($("#reg-dev-alias")?.value || "").trim();
        const serial = ($("#reg-dev-serial")?.value || "").trim();
        const model = ($("#reg-dev-model")?.value || "").trim() || alias;
        const platform = $("#reg-dev-platform")?.value || "android";
        if (!alias || !serial) { toast(platform === "ios" ? "Enter phone label and UDID." : "Enter phone label and ADB serial.", true); return; }
        const res = await api("devices", { alias, serial, model, platform, form_factor: "physical" });
        const dev = res.device;
        await refreshBootstrapCatalog();
        const assignNid = e.target.dataset.assignNode;
        if (assignNid) {
          const n = state.scenario.nodes.find((x) => x.id === assignNid);
          if (n) {delete n.device_role_id; n.device_id = dev.id;}
        }
        state.defaultDeviceId = dev.id;
        $("#aux-dialog").close();
        renderDeviceControl();
        renderCanvas();
        scheduleValidation(20);
        toast(`Registered '${dev.alias}'.`);
        return;
      }
      if (e.target.id === "drift-cancel-btn") {
        $("#aux-dialog").close();
        return;
      }
      if (e.target.id === "drift-check-btn") {
        await applyFix(JSON.parse(e.target.dataset.driftFix || "{}"));
        return;
      }
      if (e.target.id === "drift-run-anyway-btn") {
        const ids = JSON.parse(e.target.dataset.selectedIds || "[]");
        const fingerprint = state.lastValidation?.fingerprint || "";
        $("#aux-dialog").close();
        await runScenario(ids.length ? ids : null, fingerprint);
        return;
      }
      if (e.target.id === "run-include-prereqs-btn") {
        const ids = JSON.parse(e.target.dataset.expandedIds || "[]");
        $("#aux-dialog").close();
        state.selectedNodes = new Set(ids);
        renderCanvas();
        await runScenario(ids);
        return;
      }
      if (e.target.id === "test-begin-btn") {
        const confirmed = $("#test-confirm-real")?.checked === true;
        if (!confirmed) {
          toast("Confirm the physical execution artefact notice first.", true);
          return;
        }
        if (dispatchState.pending || isScenarioDirty()) return;
        dispatchState.pending = true;
        e.target.disabled = true;
        try {
          const fingerprint = e.target.dataset.exploratoryFingerprint;
          const plan = structuredClone(state.scenario);
          const grant = fingerprint ? (await api("scenarios/exploratory-authorisation", {
            scenario: plan, fingerprint, mode: "step", confirmed_physical_artifacts: true,
          })).grant : "";
          const request = {
            scenario: plan, checked_fingerprint: e.target.dataset.checkedFingerprint,
            mode: "step", confirmed_physical_artifacts: true,
            recording_session_id: state.recActiveId, exploratory_grant: grant,
          };
          const approval = await api("scenarios/normal-approval", request);
          if (isScenarioDirty() || state.scenario.id !== plan.id || state.scenario.revision !== plan.revision)
            throw new Error("The plan changed after approval. Check it again.");
          state.activeTest = await api("scenarios/execute", { ...request, normal_approval: approval.approval });
        } finally {
          dispatchState.pending = false;
          e.target.disabled = false;
        }
        $("#aux-dialog").close();
        renderCanvas();
        playSound("execution", "start");
      } else if (e.target.id === "save-defaults-btn") {
        if (guardMatchingRunOverlayEdit("update scenario defaults")) return;
        snapshotHistory();
        state.scenario.defaults = {
          ...(state.scenario.defaults || {}),
          timeout_s: Number($("#def-timeout").value || 120),
          delay_before_ms: state.scenario.defaults?.delay_before_ms || 0,
          max_attempts: Number($("#def-retries").value || 1),
          backoff_ms: state.scenario.defaults?.backoff_ms || 500,
          on_failure: $("#def-onfail").value || "stop",
          capture_screenshot: $("#def-shot").checked,
          record_gtl: $("#def-gtl").checked,
          require_app_version: $("#def-ver").checked,
          writes_authorized: $("#def-writes").checked,
          interruption_policy: {
            ...(state.scenario.defaults?.interruption_policy || {}),
            default_app: $("#def-int-default-app")?.value || "dismiss",
            notifications: $("#def-int-notifications")?.value || "dismiss",
            permissions: $("#def-int-permissions")?.value || "stop",
            onboarding: $("#def-int-onboarding")?.value || "dismiss",
            whats_new: $("#def-int-onboarding")?.value || "dismiss",
            updates: state.scenario.defaults?.interruption_policy?.updates || "dismiss",
            session: $("#def-int-session")?.value || "stop",
          },
        };
        const defStatus = $("#defaults-save-status");
        if (defStatus) defStatus.textContent = "✓ Defaults applied";
        playSound("flow", "save");
        toast("Applied scenario defaults.");
        renderCanvas();
        void validateCurrentScenario(true);
      } else if (e.target.id === "save-profile-btn") {
        const did = $("#prof-dev").value;
        const aid = $("#prof-app").value;
        const pkg = state.apps[aid]?.package;
        if (!did || !pkg) return;
        await api("app-profile", {
          device_id: did,
          package: pkg,
          profile: {
            account: $("#prof-acct").value.trim(),
            display: $("#prof-disp").value.trim(),
            contacts: $("#prof-contacts").value.trim(),
            writes_authorized: $("#prof-writes").checked ? "true" : "false",
          },
        });
        const profStatus = $("#profile-save-status");
        if (profStatus) profStatus.textContent = "✓ Profile saved";
        playSound("flow", "save");
        toast(`Saved ${state.apps[aid].name} profile cleanly.`);
        void validateCurrentScenario(true);
      } else if (e.target.id === "evo-generate-btn") {
        if (guardMatchingRunOverlayEdit("replace scenario with generated draft")) return;
        const seed = Number($("#evo-seed").value || 1);
        confirmUnsavedScenarioChanges(async () => {
          const generated = await api("scenarios/generate", {
            app_ids: [state.selectedAppId || "firefox"],
            device_ids: state.devices.map((d) => d.id),
            seed, length: 3,
          });
          $("#aux-dialog").close();
          applyLoadedScenario(generated, {draft: true});
        }, () => openEvolutionModal());
      } else if (e.target.id === "evo-mutate-btn") {
        if (guardMatchingRunOverlayEdit("mutate scenario")) return;
        const seed = Number($("#evo-seed").value || 1);
        confirmUnsavedScenarioChanges(async () => {
          const changed = await api("scenarios/mutate", { scenario: state.scenario, seed });
          $("#aux-dialog").close();
          applyLoadedScenario(changed, {draft: true});
        }, () => openEvolutionModal());
      }
    } catch (err) { toast(err.message, true); }
  });
}
