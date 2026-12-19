import { esc } from "/modules/text.js";
import { formatRunDateFull, formatRunDateHuman } from "/modules/trace-inspector.js";
import { createPackageInspector } from "/modules/package-inspector.js";
import { getDisplayTimezone, setDisplayTimezone, renderTimezoneOptionsHtml, formatPractitionerTimestamp } from "/modules/recording-clock.js";

export function createRunHistory({
  $, $$, state, api, applyLoadedScenario, confirmUnsavedScenarioChanges, getCurrentPlanCheck, isScenarioDirty,
  openExecutionInspector, openTrialQueues, playSound, toast, validateCurrentScenario
}) {
  async function refreshRunsSummaryBadge() {
    const badge = $("#runs-review-badge");
    if (!badge) return;
    try {
      const res = await api("scenario-runs?limit=1");
      const cnt = Number(res?.summary_counts?.needs_review || 0);
      badge.textContent = String(cnt);
      badge.hidden = cnt <= 0;
    } catch { /* ignore background badge refresh failure */ }
  }

  function formatRunsCardOutcome(item) {
    const oc = item.outcome_counts || {};
    const rc = item.review_counts || {};
    const st = String(item.state || "");
    if (item.recovery_state === "interrupted") return {text: "Interrupted · inspect the saved attempts by phone", cls: "tone-review"};
    if (st === "running" || st === "cancelling") {
      return { text: "Execution in progress", cls: "tone-returned" };
    }
    if (st === "cancelled") {
      const partial = (oc.passed || 0) + (oc.failed || 0) + (oc.inconclusive || 0);
      return {
        text: partial > 0 || item.has_partial_evidence ? "Cancelled · Partial results retained" : "Cancelled before completion",
        cls: "tone-cancelled",
      };
    }
    if (st === "paused") {
      return { text: "Paused · Step-through execution incomplete", cls: "tone-review" };
    }
    const parts = [];
    if (oc.passed) parts.push(`${oc.passed} returned`);
    if (oc.failed) parts.push(`${oc.failed} failed`);
    if (oc.inconclusive) parts.push(`${oc.inconclusive} uncertain`);
    const notRun = (oc.not_attempted || 0) + (oc.skipped || 0);
    if (notRun) parts.push(`${notRun} skipped`);
    if (rc.contradicted) parts.push(`${rc.contradicted} rejected`);
    if (item.outstanding_reviews) parts.push(`${item.outstanding_reviews} awaiting review`);
    if (item.unavailable_results) parts.push(`${item.unavailable_results} linked result(s) unavailable`);
    if (rc.independently_verified) parts.push(`${rc.independently_verified} verified`);
    if (rc.confirmed) parts.push(`${rc.confirmed} confirmed`);

    let cls = "tone-returned";
    if (item.verification_status === "rejected" || rc.contradicted > 0 || item.verification_status === "failed" || st === "failed") {
      cls = "tone-failed";
    } else if (item.outstanding_reviews > 0 || item.verification_status === "needs_review") {
      cls = oc.passed && !oc.failed && !oc.inconclusive ? "tone-returned" : "tone-review";
    } else if (item.verification_status === "verified_passed") {
      cls = "tone-verified";
    } else if (item.verification_status === "confirmed_passed") {
      cls = "tone-confirmed";
    }
    return { text: parts.join(" · ") || item.summary || "Recorded execution", cls };
  }

  function duplicateRunScenario(srunId, onCancel = null) {
    confirmUnsavedScenarioChanges(async () => {
      try {
        const dup = await api(`scenario-runs/${encodeURIComponent(srunId)}/duplicate-scenario`, {});
        state.savedScenarios = await api("scenarios");
        $("#export-run-dialog")?.close();
        $("#aux-dialog")?.close();
        applyLoadedScenario(dup);
        toast(`Duplicated '${dup.name}' from historical revision r${dup.source_scenario_revision}.`);
      } catch (err) {
        toast(err.message, true);
      }
    }, onCancel);
  }

  function parseContentDispositionFilename(headerVal, fallbackName) {
    const m = /filename="([^"]+)"/i.exec(String(headerVal || ""));
    return m ? m[1] : fallbackName;
  }

  const { receiptHtml, bindDigestCopy, openPackageCheck: showPackageInspector } = createPackageInspector({ $, esc });
  function openPackageCheck() { showPackageInspector(state.config?.token); }

  function openRunExportModal(runMeta) {
    $("#export-dialog-title").textContent = "Export this run";
    const dlg = $("#export-run-dialog");
    const sub = $("#export-dialog-sub");
    const body = $("#export-dialog-body");
    if (!dlg || !body || !runMeta?.id) return;
    const scnName = runMeta.scenario_name || "Scenario execution";
    const dateTxt = formatRunDateFull(runMeta.started_at) || formatRunDateHuman(runMeta.started_at);
    const isSyn = Boolean(
      runMeta.is_synthetic_simulation
      || runMeta.execution_channel === "synthetic"
      || runMeta.fitness?.is_synthetic_simulation
    );
    if (sub) {
      sub.innerHTML = `<span>${esc(scnName)} · r${Number(runMeta.scenario_revision)}${dateTxt ? ` · ${esc(dateTxt)}` : ""}<br><code>${esc(runMeta.id)}</code></span>`
        + (isSyn ? `<span class="ic-sim-chip">Synthetic</span>` : "");
    }

    const options = [
      {
        key: "csv", title: "CSV", desc: "Tabular activity records", checked: false,
        ico: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none"><rect x="2.5" y="2.5" width="11" height="11" rx="1.5" stroke="currentColor" stroke-width="1.3"/><path d="M2.5 6.5h11M6.5 6.5v7" stroke="currentColor" stroke-width="1.3"/></svg>`,
      },
      {
        key: "xlsx", title: "Excel workbook", desc: "Activities, timings, reviews and evidence index", checked: false,
        ico: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none"><rect x="2.5" y="2.5" width="11" height="11" rx="1.5" stroke="currentColor" stroke-width="1.3"/><path d="M2.5 6h11M2.5 9.5h11M6.5 2.5v11" stroke="currentColor" stroke-width="1.3"/></svg>`,
      },
      {
        key: "jsonl", title: "JSONL", desc: "Machine readable activity records", checked: false,
        ico: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none"><path d="M5 2.5h4.5L13 6v7.5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1v-10a1 1 0 0 1 1-1Z" stroke="currentColor" stroke-width="1.3"/><path d="M6.5 9l-1 1 1 1M9.5 9l1 1-1 1" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></svg>`,
      },
      {
        key: "manifest", title: "Execution manifest", desc: "Configuration, provenance and outcomes", checked: false,
        ico: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none"><path d="M6.2 9.8 9.8 6.2M5 11.2a2.4 2.4 0 0 1 0-3.4l1.1-1.1a2.4 2.4 0 0 1 3.4 0M11 4.8a2.4 2.4 0 0 1 0 3.4L9.9 9.3a2.4 2.4 0 0 1-3.4 0" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/></svg>`,
      },
      {
        key: "package", title: "Full package · ZIP", desc: "Offline review, all formats below, linked files and hash checks", checked: true,
        ico: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none"><rect x="2.5" y="3.5" width="11" height="9" rx="1.5" stroke="currentColor" stroke-width="1.3"/><path d="M2.5 6.5h11M6.5 9h3" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/></svg>`,
      },
    ];

    const initialTz = getDisplayTimezone();
    body.innerHTML = `
      <div class="ic-export-opts">
        ${[options.at(-1), ...options.slice(0, -1)].map((o) => `
          <label class="ic-export-opt">
            <input type="checkbox" class="ic-export-fmt-cb" value="${esc(o.key)}"${o.checked ? " checked" : ""}>
            <span class="ic-export-opt-ico" aria-hidden="true">${o.ico}</span>
            <span>
              <div class="ic-export-opt-title">${esc(o.title)}</div>
              <div class="ic-export-opt-desc">${esc(o.desc)}</div>
            </span>
          </label>
        `).join("")}
      </div>
      <div class="ic-field" style="margin:10px 0 6px;">
        <label for="export-tz-select">Timestamp timezone (CSV &amp; Excel)</label>
        <input type="search" id="export-tz-filter" placeholder="Filter timezones (e.g. London, UTC, New York)…" autocomplete="off">
        <select id="export-tz-select">${renderTimezoneOptionsHtml(initialTz)}</select>
        <small id="export-tz-preview" class="ic-muted"></small>
        <label class="ic-field-inline" style="margin-top:4px;">
          <input type="checkbox" id="export-tz-save-default" checked>
          <span>Use this timezone as my default</span>
        </label>
      </div>
      <div class="ic-export-scope-note">
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" style="flex-shrink:0;margin-top:2px;" aria-hidden="true">
          <path d="M8 2.5a5.5 5.5 0 1 0 5.5 5.5A5.5 5.5 0 0 0 8 2.5Zm0 3v3l2 1.2" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/>
        </svg>
        <span>${isSyn ? "Simulation only. No phone activity is established." : "Original files may contain private information. Review them before sharing."} Only the selected run is exported. Canonical UTC is preserved in manifest.json and JSONL.</span>
      </div>
      <div id="export-run-error" class="ic-form-error" role="alert" hidden></div>
      <button type="button" id="export-run-submit-btn" class="ic-pill ic-btn-primary-dark ic-export-submit">Export full package</button>
    `;

    const exportTzFilter = $("#export-tz-filter", body);
    const exportTzSelect = $("#export-tz-select", body);
    const exportTzPreview = $("#export-tz-preview", body);
    const updateExportTzPreview = () => {
      if (!exportTzPreview || !exportTzSelect) return;
      const tz = exportTzSelect.value || initialTz;
      const sample = runMeta.started_at || new Date().toISOString();
      exportTzPreview.textContent = `Preview: ${formatPractitionerTimestamp(sample, tz)}`;
    };
    if (exportTzFilter && exportTzSelect) {
      exportTzFilter.oninput = () => {
        const cur = exportTzSelect.value || initialTz;
        exportTzSelect.innerHTML = renderTimezoneOptionsHtml(cur, exportTzFilter.value);
        if (!exportTzSelect.value && exportTzSelect.options.length > 0) {
          exportTzSelect.selectedIndex = 0;
        }
        updateExportTzPreview();
      };
      exportTzSelect.onchange = updateExportTzPreview;
      updateExportTzPreview();
    }

    const clearExportErr = () => {
      const errEl = $("#export-run-error", body);
      if (errEl) {
        errEl.textContent = "";
        errEl.hidden = true;
      }
    };
    const syncCount = () => {
      const checked = $$(".ic-export-fmt-cb:checked", body);
      const btn = $("#export-run-submit-btn", body);
      if (!btn) return;
      btn.disabled = checked.length === 0;
      btn.textContent = checked.length === 0
        ? "Select at least one format"
        : checked[0].value === "package" ? "Export full package"
        : checked.length === 1 ? "Export selected format" : `Export ${checked.length} selected formats`;
    };
    for (const cb of $$(".ic-export-fmt-cb", body)) {
      cb.addEventListener("change", () => {
        if (cb.checked) for (const other of $$(".ic-export-fmt-cb", body)) {
          if ((cb.value === "package") !== (other.value === "package")) other.checked = false;
        }
        clearExportErr();
        syncCount();
      });
    }
    syncCount();

    $("#export-run-submit-btn", body).onclick = async () => {
      const formats = $$(".ic-export-fmt-cb:checked", body).map((cb) => cb.value);
      if (!formats.length) return;
      clearExportErr();
      const btn = $("#export-run-submit-btn", body);
      btn.disabled = true;
      btn.textContent = "Preparing export…";
      const selectedTz = $("#export-tz-select", body)?.value || getDisplayTimezone();
      if ($("#export-tz-save-default", body)?.checked) {
        setDisplayTimezone(selectedTz);
      }
      try {
        const resp = await fetch(`/api/scenario-runs/${encodeURIComponent(runMeta.id)}/export`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-PUMA-Token": state.config.token || "",
          },
          body: JSON.stringify({
            formats,
            scenario_id: runMeta.scenario_id,
            revision: runMeta.scenario_revision,
            timezone: selectedTz,
          }),
        });
        if (!resp.ok) {
          const errPayload = await resp.json().catch(() => ({}));
          throw new Error(errPayload.error || `Export failed (${resp.status})`);
        }
        const blob = await resp.blob();
        const receipt = JSON.parse(resp.headers.get("X-Canvas-Receipt") || "null");
        if (formats.includes("package") && !receipt) throw new Error("The exported bytes have no check receipt.");
        if (receipt && !btn.isConnected) return;
        const fallback = formats.length === 1 ? `puma-execution.${formats[0] === "manifest" ? "json" : (formats[0] === "package" ? "zip" : formats[0])}` : "puma-execution-export-bundle.zip";
        const fname = parseContentDispositionFilename(resp.headers.get("Content-Disposition"), fallback);
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = fname;
        document.body.append(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1500);
        if (receipt && btn.isConnected) {
          $("#export-dialog-title").textContent = "Package prepared";
          body.innerHTML = `<p>Extract the ZIP and open <strong>OPEN-FIRST.html</strong>. Keep the ZIP and store its hash separately.</p>
            <p class="ic-muted ic-filename">${esc(fname)}</p>${receiptHtml(receipt)}
            <button type="button" id="receipt-close" class="ic-pill ic-pill-run">Done</button>`;
          bindDigestCopy(body);
          $("#receipt-close").onclick = () => dlg.close();
          $("#receipt-close").focus();
          playSound?.("execution", "export_ready");
        } else {
          dlg.close();
          playSound?.("execution", "export_ready");
          toast(`Prepared ${fname}.`);
        }
      } catch (err) {
        const errEl = $("#export-run-error", body);
        if (errEl) {
          errEl.textContent = err.message || "Export failed.";
          errEl.hidden = false;
        }
        syncCount();
      }
    };

    if (!dlg.open) dlg.showModal();
  }

  function emptyRunNextStep() {
    if (!state.scenario.nodes.length) return {
      action: "open", label: "Open or import a plan",
      detail: "Open a plan or add an action to the board. Records appear here after a run.",
    };
    const runBtn = $("#run-btn");
    if (["running", "cancelling"].includes(state.activeRun?.state) || runBtn?.getAttribute("aria-busy") === "true") return {
      detail: "A run or its review is already in progress. Close Run records to return to it.",
    };
    const checked = getCurrentPlanCheck();
    const canUseRun = runBtn && !runBtn.hidden && !runBtn.disabled;
    if (state.config?.rehearsal_available) {
      if (canUseRun && !state.recActiveId && checked?.logical_valid === true && checked.rehearsal?.supported === true) return {
        action: "run", label: "Rehearse current plan",
        detail: "Rehearse with local Demo data. No phone, app or website is opened.",
      };
      return {
        action: "check", label: "Review current plan",
        detail: "Check whether this Demo plan can be rehearsed. Reviewing it does not start a rehearsal.",
      };
    }
    if (state.config?.preview) return {
      action: "check", label: "Check current plan",
      detail: "This preview lets you check a plan but does not run it on a phone.",
    };
    const targets = checked?.layers?.operational?.devices || [];
    const reviewed = checked?.valid === true && checked.logical_valid === true && checked.operational_ready === true &&
      checked.layers?.operational?.ready === true && checked.normal_run_readiness?.issues?.length === 0 &&
      targets.length > 0 && targets.every(target =>
        target.recorded_device_kind === "physical" && target.transport_qualification === "supervised_bench");
    // This only offers the existing Run review. It is not a grant or a substitute for its fresh checks.
    if (canUseRun && reviewed && state.scenario.id && !isScenarioDirty() && state.runMode === "complete" && !state.recActiveId) return {
      action: "run", label: "Review and run",
      detail: "The last checks found no run blocker for this saved plan. Open Run review and confirm there. Nothing starts from this panel.",
    };
    return {
      action: "check", label: "Review run setup",
      detail: "Open the current plan checks to see what it needs before a phone run. Reviewing does not start a run or give permission to run.",
    };
  }

  async function openRunsHistoryModal() {
    const dlg = $("#aux-dialog");
    const body = $("#aux-dialog-body");
    if (!dlg || !body) return;
    dlg.classList.remove("ic-dialog-wide-exec");
    dlg.classList.add("ic-dialog-wide-runs");
    body.dataset.runInspector = "";
    $("#aux-dialog-title").textContent = "Run records";

    if (!state.runsFilterState) {
      state.runsFilterState = { q: "", status: "", channel: "" };
    }
    const fState = state.runsFilterState;

    body.innerHTML = `
      <div class="ic-runs-shell">
        <div class="ic-runs-subhead">Recorded runs across all plans
          ${state.config?.preview ? '<button id="runs-demo-trial-queues" type="button" class="ic-pill">Demo trial queues</button>' : ""}
        </div>
        <div class="ic-runs-toolbar">
          <div class="ic-runs-search-wrap">
            <svg class="ic-runs-search-ico" width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
              <circle cx="7" cy="7" r="4.5" stroke="currentColor" stroke-width="1.4"/><path d="M10.5 10.5 13.5 13.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>
            </svg>
            <input id="runs-search-input" class="ic-runs-search-input" type="search" value="${esc(fState.q)}" placeholder="Find a plan, test phone or run ID…" aria-label="Find a plan, test phone or run ID">
          </div>
          <select id="runs-channel-filter" class="ic-runs-channel-select" aria-label="Filter by source">
            <option value=""${!fState.channel ? " selected" : ""}>All sources</option>
            <option value="physical"${fState.channel === "physical" ? " selected" : ""}>Physical handsets</option>
            <option value="synthetic"${fState.channel === "synthetic" ? " selected" : ""}>Synthetic simulations</option>
            <option value="unknown"${fState.channel === "unknown" ? " selected" : ""}>Source not established</option>
          </select>
        </div>
        <div id="runs-filter-bar" class="ic-runs-filters" role="group" aria-label="Execution status filters"></div>
        <div id="runs-list-host" class="ic-runs-list"><div class="ic-muted">Loading execution history…</div></div>
      </div>
    `;
    if (!dlg.open) dlg.showModal();

    let reqToken = 0;
    const listHost = $("#runs-list-host", body);
    const historyOpen = () => listHost.isConnected && dlg.open;
    const renderEmpty = () => {
      const next = emptyRunNextStep();
      listHost.innerHTML = `<section class="ic-runs-empty" aria-labelledby="runs-empty-title">
        <h3 id="runs-empty-title">0 executions recorded</h3>
        <p>${esc(next.detail)}</p>
        ${next.action ? `<button type="button" id="runs-empty-next" class="ic-pill">${esc(next.label)}</button>` : ""}
      </section>`;
      $("#runs-empty-next", listHost)?.addEventListener("click", () => {
        // Re-evaluate the same next step at the click. A changed draft/status must not follow an old CTA.
        const current = emptyRunNextStep();
        if (current.label !== next.label || current.action !== next.action) {
          renderEmpty();
          $("#runs-empty-next", listHost)?.focus();
          return;
        }
        ++reqToken;
        dlg.classList.remove("ic-dialog-wide-runs");
        delete body.dataset.runInspector;
        dlg.close();
        if (next.action === "open" || next.action === "run") {
          const trigger = $(next.action === "open" ? "#load-btn" : "#run-btn");
          trigger?.focus();
          trigger?.click();
          return;
        }
        $("#status-pill")?.focus();
        void validateCurrentScenario(false).catch(error => toast(error.message, true));
      });
    };
    $("#runs-demo-trial-queues")?.addEventListener("click", () => {
      ++reqToken;
      dlg.classList.remove("ic-dialog-wide-runs");
      delete body.dataset.runInspector;
      openTrialQueues();
    });

    // A choice belongs to the new source/query immediately. Never show the
    // previous result's inspect/export buttons underneath that new choice.
    const beginListRead = () => {
      const token = ++reqToken;
      if (listHost.getAttribute("aria-busy") !== "true") {
        listHost.setAttribute("aria-busy", "true");
        listHost.innerHTML = '<div class="ic-muted" role="status">Updating run records…</div>';
      }
      const filterBar = $("#runs-filter-bar", body);
      for (const button of $$("[data-runs-filter]", filterBar)) {
        const active = (button.dataset.runsFilter || "") === fState.status;
        button.classList.toggle("is-active", active);
        button.setAttribute("aria-pressed", String(active));
        $(".ic-runs-filter-cnt", button).textContent = "";
      }
      return token;
    };
    const loadList = async (myTok = beginListRead()) => {
      if (myTok !== reqToken || !historyOpen()) return;
      const qs = new URLSearchParams();
      if (fState.q) qs.set("q", fState.q);
      if (fState.status) qs.set("status", fState.status);
      if (fState.channel) qs.set("channel", fState.channel);
      let data;
      try {
        data = await api(`scenario-runs?${qs.toString()}`);
      } catch (err) {
        if (myTok !== reqToken || !historyOpen()) return;
        listHost.removeAttribute("aria-busy");
        listHost.innerHTML = `<div class="ic-muted">${esc(err.message)}</div>`;
        return;
      }
      if (myTok !== reqToken || !historyOpen()) return;
      listHost.removeAttribute("aria-busy");

      const counts = data.summary_counts || {};
      const revBadge = $("#runs-review-badge");
      if (revBadge) {
        const nr = Number(counts.needs_review || 0);
        revBadge.textContent = String(nr);
        revBadge.hidden = nr <= 0;
      }

      const pills = [
        { key: "", label: "All", cnt: counts.all || 0 },
        { key: "needs_review", label: "Needs review", cnt: counts.needs_review || 0 },
        { key: "confirmed", label: "Confirmed", cnt: counts.confirmed || 0 },
        { key: "failed", label: "Failed", cnt: counts.failed || 0 },
        { key: "cancelled", label: "Cancelled", cnt: counts.cancelled || 0 },
        { key: "incomplete", label: "Incomplete", cnt: counts.incomplete || 0 },
      ];
      const filterBar = $("#runs-filter-bar", body);
      filterBar.innerHTML = pills.map((p) => `
        <button type="button" class="ic-runs-filter-pill${fState.status === p.key ? " is-active" : ""}" data-runs-filter="${esc(p.key)}" aria-pressed="${fState.status === p.key ? "true" : "false"}">
          <span>${esc(p.label)}</span>
          <span class="ic-runs-filter-cnt">${p.cnt}</span>
        </button>
      `).join("");
      for (const pb of $$("[data-runs-filter]", filterBar)) {
        pb.addEventListener("click", () => {
          fState.status = pb.dataset.runsFilter || "";
          void loadList();
        });
      }

      const items = data.items || [];
      if (!items.length) {
        if (data.total === 0 && !counts.all) renderEmpty();
        else listHost.innerHTML = '<p class="ic-runs-empty ic-muted">No executions match the selected search and filters.</p>';
        return;
      }

      listHost.replaceChildren();
      for (const item of items) {
        const card = document.createElement("article");
        const hasRev = item.outstanding_reviews > 0;
        card.className = `ic-runs-card${hasRev ? " is-needs-review" : ""}`;
        card.dataset.runCardId = item.id;

        const dotCls = ["running", "cancelling"].includes(item.state) ? "ic-run-dot-running"
          : (item.verification_status === "rejected" || item.state === "failed" || (item.outcome_counts?.failed || 0) > 0) ? "ic-run-dot-failed"
          : item.state === "cancelled" ? "ic-run-dot-cancelled"
          : item.verification_status === "verified_passed" ? "ic-run-dot-verified"
          : item.verification_status === "confirmed_passed" ? "ic-run-dot-passed"
          : item.state === "completed" ? "ic-run-dot-returned"
          : "ic-run-dot-review";

        const tags = [];
        if (item.scenario_deleted) tags.push(`<span class="ic-runs-tag ic-runs-tag-del">Scenario deleted</span>`);
        else if (item.scenario_modified) tags.push(`<span class="ic-runs-tag ic-runs-tag-warn">Edited since run · r${esc(item.scenario_revision)}</span>`);
        if (item.is_synthetic_simulation) tags.push(`<span class="ic-runs-tag ic-runs-tag-syn">Synthetic</span>`);
        if (item.execution_channel === "unknown") tags.push(`<span class="ic-runs-tag ic-runs-tag-warn">Source not established</span>`);

        const metaParts = [
          formatRunDateHuman(item.started_at),
          (item.devices || []).join(", ") || "No device recorded",
          item.execution_mode && item.execution_mode !== "complete" ? `${item.execution_mode} mode` : "",
        ].filter(Boolean);

        const outcome = formatRunsCardOutcome(item);
        card.innerHTML = `
          <div class="ic-runs-card-top">
            <div class="ic-runs-card-title-row">
              <span class="ic-run-dot ${dotCls}" aria-hidden="true"></span>
              <span class="ic-runs-card-title">${esc(item.scenario_name || "Untitled scenario")}</span>
            </div>
            ${tags.length ? `<div class="ic-runs-card-badges">${tags.join("")}</div>` : ""}
          </div>
          <div class="ic-runs-card-meta">${esc(metaParts.join(" · "))}</div>
          <div class="ic-runs-card-outcome ${outcome.cls}">${esc(outcome.text)}</div>
          <div class="ic-runs-card-actions">
            <button type="button" class="ic-btn-xs ic-btn-primary-dark" data-run-inspect="${esc(item.id)}">Inspect</button>
            <button type="button" class="ic-btn-xs" data-run-export="${esc(item.id)}">Export evidence</button>
            <button type="button" class="ic-btn-xs" data-run-duplicate="${esc(item.id)}"${item.scenario_revision_available ? "" : " disabled title=\"Historical revision snapshot unavailable\""}>Duplicate scenario</button>
          </div>
        `;

        $("[data-run-inspect]", card).addEventListener("click", async () => {
          try {
            const fullRun = await api(`scenario-runs/${encodeURIComponent(item.id)}`);
            if (myTok !== reqToken || !historyOpen()) return;
            const scnHist = item.scenario_id ? await api(`scenarios/${encodeURIComponent(item.scenario_id)}/runs`).catch(() => []) : [];
            if (myTok !== reqToken || !historyOpen()) return;
            openExecutionInspector(fullRun, scnHist, null, { fromRunsHistory: true });
          } catch (err) {
            if (myTok === reqToken && historyOpen()) toast(err.message, true);
          }
        });
        $("[data-run-export]", card).addEventListener("click", () => {
          openRunExportModal(item);
        });
        $("[data-run-duplicate]", card).addEventListener("click", () => {
          duplicateRunScenario(item.id, () => void openRunsHistoryModal());
        });

        listHost.append(card);
      }
    };

    let searchTimer = null;
    $("#runs-search-input", body)?.addEventListener("input", (e) => {
      fState.q = e.target.value || "";
      const token = beginListRead();
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => void loadList(token), 120);
    });
    $("#runs-channel-filter", body)?.addEventListener("change", (e) => {
      fState.channel = e.target.value || "";
      void loadList();
    });

    await loadList();
  }

  async function openRunHistory() {
    try {
      const scenarioId = state.scenario.id || state.activeRun?.scenario_id;
      const history = scenarioId ? await api("scenarios/" + encodeURIComponent(scenarioId) + "/runs") : [];
      const matchingRun = state.activeRun?.scenario_id === scenarioId ? state.activeRun : null;
      const targetId = matchingRun?.id || history[0]?.id || state.lastRunId || state.activeRunId;
      const run = targetId ? await api("scenario-runs/" + encodeURIComponent(targetId)) : null;
      if (run && state.activeRun?.id === run.id) state.activeRun = run;
      openExecutionInspector(run, history);
    } catch (err) {
      toast(err.message, true);
    }
  }

  return { refreshRunsSummaryBadge, duplicateRunScenario, openPackageCheck,
    openRunExportModal, openRunsHistoryModal, openRunHistory };
}
