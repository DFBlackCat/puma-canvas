import { esc } from "/modules/text.js";
import { bindToolbarPopup } from "/modules/toolbar-interactions.js";
import { renderRecorderPanel as renderRecordingPanel } from "/modules/recorder-panel.js";
import { getDisplayTimezone, localDateTimeValue, parseRecordedTimestamp, recordedTimestampNow, recordedTimestampPrefill } from "/modules/recording-clock.js";

export function createRecorderControls({ $, state, api, closePopovers, toast }) {
  const MANUAL_DEVICE_KEY = "puma-canvas-manual-device";
  const MANUAL_APP_KEY = "puma-canvas-manual-application";
  let recordingSetup = null;
  let startHistoryRequest = 0;

  const RECORDED_TIME_HINT = "Date and time with a UTC offset, for example 2026-01-31T09:15:00+00:00.";

  function setRecordedTimeHint(message) {
    const hint = $("#rec-time-hint");
    if (hint) hint.textContent = message || RECORDED_TIME_HINT;
  }

  function syncRecorderChrome() {
    const session = state.recording;
    const live = session?.status === "recording";
    const active = Boolean(state.recActiveId);
    const recordBtn = $("#rec-record-btn");
    if (recordBtn) {
      recordBtn.textContent = active ? "Recording" : "Record";
      recordBtn.classList.toggle("ic-rec-live", active);
      recordBtn.setAttribute("aria-controls", active ? "rec-panel" : "rec-start-pop");
      if (active) recordBtn.removeAttribute("aria-haspopup");
      else recordBtn.setAttribute("aria-haspopup", "dialog");
      recordBtn.setAttribute("aria-expanded", String(active ?
        live && state.recPanelOpen : $("#rec-start-pop")?.hidden === false));
    }
    const manual = $("#rec-manual-btn");
    const stop = $("#rec-stop-btn");
    const review = $("#rec-review-btn");
    const exp = $("#rec-export-btn");
    if (manual) manual.hidden = !live;
    if (stop) stop.hidden = !live;
    if (review) review.hidden = !session || live;
    if (exp) exp.hidden = !session;
  }

  function renderRecorderPanel() {
    renderRecordingPanel(state, $, syncRecorderChrome);
  }

  function hideRecordingPanel() {
    const restore = $("#rec-panel")?.contains(document.activeElement);
    state.recPanelOpen = false;
    renderRecorderPanel();
    if (restore) $("#rec-record-btn")?.focus({ preventScroll: true });
  }

  function dismissRecordingSetup() {
    const panel = $("#rec-start-pop");
    if (panel && !panel.hidden) recordingSetup?.dismiss(panel.contains(document.activeElement));
  }

  function appIdForName(name) {
    const text = String(name || "").trim().toLowerCase();
    if (!text) return "";
    for (const id of state.appIds) {
      const app = state.apps[id] || {};
      for (const key of [id, app.name, app.package]) {
        if (String(key || "").toLowerCase() === text) return id;
      }
    }
    return "";
  }

  function manualActivitySuggestions(application) {
    const appId = appIdForName(application);
    const ids = appId ? [appId] : [];
    const labels = [];
    const seen = new Set();
    for (const id of ids) {
      for (const act of state.apps[id]?.actions || []) {
        const label = act.label || act.id;
        if (!label || seen.has(label)) continue;
        seen.add(label);
        labels.push(label);
      }
    }
    return labels.sort((a, b) => a.localeCompare(b));
  }

  function fillActivitySuggestions() {
    const acts = $("#rec-activity-list");
    if (!acts) return;
    const application = $("#rec-application")?.value || "";
    acts.innerHTML = manualActivitySuggestions(application)
      .map((label) => `<option value="${esc(label)}"></option>`).join("");
  }

  function fillManualSuggestions() {
    const devices = $("#rec-device-list");
    const apps = $("#rec-app-list");
    if (devices) {
      devices.innerHTML = state.devices.map((d) => `<option value="${esc(d.alias)}"></option>`).join("");
    }
    if (apps) {
      const names = state.appIds.map((id) => state.apps[id]?.name).filter(Boolean);
      apps.innerHTML = [...new Set(names)].sort((a, b) => a.localeCompare(b)).map((name) => `<option value="${esc(name)}"></option>`).join("");
    }
    fillActivitySuggestions();
  }

  function openManualForm(prefill = null) {
    if (!state.recording) return;
    if (state.recording.status !== "recording" && !prefill) {
      toast("Start a recording before adding a manual activity.", true);
      return;
    }
    state.recPanelOpen = true;
    state.recFormOpen = true;
    state.recCorrectOf = prefill?.id || "";
    const timeField = $("#rec-time");
    if (timeField) timeField.value = prefill ? recordedTimestampPrefill(prefill) : recordedTimestampNow();
    setRecordedTimeHint("");
    $("#rec-device").value = prefill?.device_label || localStorage.getItem(MANUAL_DEVICE_KEY) || state.devices.find((d) => d.id === state.defaultDeviceId)?.alias || "";
    $("#rec-application").value = prefill?.application || localStorage.getItem(MANUAL_APP_KEY) || "";
    $("#rec-activity").value = prefill?.activity || "";
    $("#rec-details").value = prefill?.details || "";
    const planned = Boolean(prefill?.provenance?.manual_checkpoint);
    for (const selector of ["#rec-device", "#rec-application", "#rec-activity"]) $(selector).readOnly = planned;
    $("#rec-checkpoint-amend-fields").hidden = !planned;
    $("#rec-checkpoint-amend-outcome").required = planned;
    $("#rec-checkpoint-amend-outcome").value = planned ? prefill.provenance.manual_checkpoint.outcome : "";
    $("#rec-amendment-fields").hidden = !prefill;
    $("#rec-amendment-author").required = Boolean(prefill);
    $("#rec-amendment-reason").required = Boolean(prefill);
    $("#rec-amendment-author").value = "";
    $("#rec-amendment-reason").value = "";
    fillManualSuggestions();
    renderRecorderPanel();
    $("#rec-device")?.focus();
  }

  async function refreshRecording() {
    const id = state.recording?.id;
    if (!id) return;
    try {
      const session = await api(`recording-sessions/${encodeURIComponent(id)}`);
      if (id !== state.recording?.id) return;
      if (session.status === "recording") state.recActiveId = id;
      else if (state.recActiveId === id) state.recActiveId = "";
      state.recording = session;
      renderRecorderPanel();
    } catch { /* keep the last session on screen */ }
  }

  async function openRecordingSession(sessionId) {
    if (!sessionId) return;
    try {
      state.recording = await api(`recording-sessions/${encodeURIComponent(sessionId)}`);
      if (state.recording.status === "recording") state.recActiveId = sessionId;
      else if (state.recActiveId === sessionId) state.recActiveId = "";
      state.recPanelOpen = true;
      state.recFormOpen = false;
      state.recCorrectOf = "";
      dismissRecordingSetup();
      renderRecorderPanel();
    } catch (err) { toast(err.message, true); }
  }

  function renderSessionHistory(container, sessions) {
    if (!container) return;
    container.innerHTML = (sessions || []).map((s) =>
      `<button type="button" class="ic-menu-item" data-rec-open="${esc(s.id)}"><span>${esc(s.name)}</span><span class="ic-muted">${esc(s.status)} · ${s.activity_count || 0}</span></button>`
    ).join("") || `<div class="ic-muted" style="padding:6px;">No earlier recordings.</div>`;
  }

  async function loadSessionHistory(container) {
    if (!container) return;
    try {
      const sessions = await api("recording-sessions");
      renderSessionHistory(container, sessions || []);
    } catch (err) {
      container.innerHTML = `<div class="ic-muted" style="padding:6px;">${esc(err.message)}</div>`;
    }
  }

  async function openRecordingMenu() {
    const pop = $("#rec-start-pop");
    if (!pop) return;
    if (state.recActiveId && state.recording?.id !== state.recActiveId) {
      await openRecordingSession(state.recActiveId);
      return;
    }
    if (state.recording?.status === "recording") {
      state.recPanelOpen = !state.recPanelOpen;
      if (state.recPanelOpen) void refreshRecording();
      renderRecorderPanel();
      return;
    }
    recordingSetup?.toggle();
  }

  function prepareRecordingSetup() {
    const stamp = localDateTimeValue().replace("T", " ").slice(0, 16);
    $("#rec-name-input").value = `Recording ${stamp}`;
    // The recorder assigns a synthetic label in every Preview, independent of rehearsal.
    const preview = state.config?.preview === true;
    const demo = preview && state.config?.rehearsal_available === true;
    $("#rec-demo-note").hidden = !demo;
    $("#rec-normal-note").hidden = preview;
    let capture = "Saves manual notes locally. Supported attached runs can add attempts, times, results and links to evidence such as screenshots or logs. It does not monitor the phone. Stop recording ends the log, not a run.";
    if (demo) capture = "Saves manual notes locally, not phone activity or rehearsal results. Stop recording closes the log.";
    else if (preview) capture = "Preview saves manual notes locally, not phone activity. Rehearsal is unavailable. Stop recording closes the log.";
    $("#rec-capture-note").textContent = capture;
    const syntheticNote = $("#rec-synthetic-note");
    if (syntheticNote) {
      syntheticNote.textContent = preview
        ? (demo ? "Demo" : "Preview") + " sets this label automatically. It does not check or redact what you enter. More detailed exports are optional."
        : "Your declaration, not a filter. It enables more detailed synthetic exports; it does not check or redact what you record.";
    }
    const syntheticToggle = $("#rec-synthetic");
    if (syntheticToggle) {
      syntheticToggle.disabled = preview;
      if (preview) syntheticToggle.checked = true;
    }
  }

  async function refreshRecordingSetupHistory() {
    const ticket = ++startHistoryRequest;
    const stillOpen = () => ticket === startHistoryRequest && !$("#rec-start-pop").hidden;
    try {
      const sessions = await api("recording-sessions");
      if (!stillOpen()) return;
      const list = $("#rec-recent");
      const focusedId = list.contains(document.activeElement) ? document.activeElement.dataset.recOpen : "";
      renderSessionHistory(list, sessions || []);
      if (focusedId) {
        (list.querySelector(`[data-rec-open="${CSS.escape(focusedId)}"]`) || $("#rec-name-input"))
          .focus({ preventScroll: true });
      }
    } catch (err) {
      if (stillOpen()) toast(err.message, true);
    }
  }

  async function exportRecording(format, synthetic = false) {
    if (!state.recording?.id) return;
    const tz = getDisplayTimezone();
    const options = synthetic ? {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-PUMA-Token": state.config?.token || "" },
      body: JSON.stringify({ mode: "synthetic", authorised: true, timezone: tz }),
    } : {
      method: "GET",
      headers: { "X-PUMA-Token": state.config?.token || "" },
    };
    const qs = synthetic ? "" : `?tz=${encodeURIComponent(tz)}`;
    const resp = await fetch(`/api/recording-sessions/${encodeURIComponent(state.recording.id)}/export.${format}${qs}`, options);
    if (!resp.ok) {
      const body = await resp.json().catch(() => ({}));
      throw new Error(body.error || "Could not export the activity record.");
    }
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    const match = (resp.headers.get("Content-Disposition") || "").match(/filename="([^"]+)"/);
    link.href = url;
    link.download = match?.[1] || "puma-activity." + format;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  }

  function bindRecorder() {
    const trigger = $("#rec-record-btn");
    const panel = $("#rec-start-pop");
    if (trigger && panel) {
      recordingSetup = bindToolbarPopup({ trigger, panel, closePopovers, bindClick: false,
        focusTarget: () => $("#rec-name-input"), beforeOpen: prepareRecordingSetup,
        afterOpen: () => void refreshRecordingSetupHistory() });
      trigger.addEventListener("click", () => void openRecordingMenu().catch((err) => toast(err.message, true)));
      trigger.disabled = false;
    }
    $("#rec-start-btn")?.addEventListener("click", async () => {
      try {
        const classification = $("#rec-synthetic");
        const startPayload = {
          name: $("#rec-name-input")?.value || "",
          classification: classification ? (classification.checked && !classification.disabled ? "synthetic" : "") : "",
        };
        state.recording = await api("recording-sessions", startPayload);
        if (classification) classification.checked = false;
        state.recActiveId = state.recording.id;
        state.recPanelOpen = true;
        state.recFullReview = false;
        state.recVisibleLimit = 100;
        state.recFormOpen = false;
        state.recCorrectOf = "";
        dismissRecordingSetup();
        renderRecorderPanel();
        toast(`Recording “${state.recording.name}”.`);
      } catch (err) { toast(err.message, true); }
    });
    $("#rec-recent")?.addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-rec-open]");
      if (!btn) return;
      void openRecordingSession(btn.dataset.recOpen);
    });
    $("#rec-manual-btn")?.addEventListener("click", () => openManualForm());
    $("#rec-review-btn")?.addEventListener("click", () => {
      dismissRecordingSetup();
      state.recPanelOpen = true;
      state.recFullReview = true;
      void refreshRecording();
    });
    for (const selector of ["#rec-panel-close", "#rec-hide-btn"]) {
      $(selector)?.addEventListener("click", hideRecordingPanel);
    }
    $("#rec-history")?.addEventListener("toggle", (ev) => {
      if (ev.target.open) void loadSessionHistory($("#rec-history-list"));
    });
    $("#rec-history-list")?.addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-rec-open]");
      if (!btn) return;
      void openRecordingSession(btn.dataset.recOpen);
    });
    $("#rec-stop-btn")?.addEventListener("click", async () => {
      if (!state.recording?.id) return;
      try {
        const id = state.recording.id;
        const session = await api(`recording-sessions/${encodeURIComponent(id)}/stop`, {});
        if (state.recActiveId === id) state.recActiveId = "";
        if (state.recording.id === id) state.recording = session;
        state.recFormOpen = false;
        state.recPanelOpen = true;
        renderRecorderPanel();
        if ($("#rec-history")?.open) void loadSessionHistory($("#rec-history-list"));
        toast("Recording stopped.");
      } catch (err) { toast(err.message, true); }
    });
    $("#rec-time-zone")?.addEventListener("change", () => renderRecorderPanel());
    $("#rec-full-btn")?.addEventListener("click", () => {
      state.recFullReview = !state.recFullReview;
      renderRecorderPanel();
    });
    $("#rec-form-cancel")?.addEventListener("click", () => {
      state.recFormOpen = false;
      state.recCorrectOf = "";
      renderRecorderPanel();
    });
    for (const [selector, format] of [["#rec-export-xlsx-btn", "xlsx"], ["#rec-export-btn", "csv"], ["#rec-export-jsonl-btn", "jsonl"], ["#rec-export-unresolved", "unresolved.json"]]) {
      $(selector)?.addEventListener("click", () => void exportRecording(format).catch((err) => toast(err.message, true)));
    }
    for (const [selector, format] of [["#rec-synthetic-xlsx-btn", "xlsx"], ["#rec-synthetic-csv-btn", "csv"], ["#rec-synthetic-jsonl-btn", "jsonl"]]) {
      $(selector)?.addEventListener("click", () => void exportRecording(format, true).catch((err) => toast(err.message, true)));
    }
    $("#rec-time")?.addEventListener("input", () => {
      const value = $("#rec-time")?.value?.trim() || "";
      if (!value) {
        setRecordedTimeHint("");
        return;
      }
      const parsed = parseRecordedTimestamp(value);
      setRecordedTimeHint(parsed.ok ? "" : parsed.error);
    });
    $("#rec-now-btn")?.addEventListener("click", () => {
      const field = $("#rec-time");
      if (!field) return;
      field.value = recordedTimestampNow();
      setRecordedTimeHint("");
      field.focus();
    });
    $("#rec-application")?.addEventListener("input", () => fillActivitySuggestions());
    $("#rec-application")?.addEventListener("change", () => fillActivitySuggestions());
    $("#rec-manual-form")?.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      if (!state.recording?.id) return;
      const reportedTime = $("#rec-time")?.value?.trim() || "";
      if (reportedTime) {
        const parsed = parseRecordedTimestamp(reportedTime);
        if (!parsed.ok) {
          setRecordedTimeHint(parsed.error);
          toast(parsed.error, true);
          $("#rec-time")?.focus();
          return;
        }
      }
      const body = {
        occurred_at: reportedTime,
        device: $("#rec-device")?.value || "",
        application: $("#rec-application")?.value || "",
        activity: $("#rec-activity")?.value || "",
        details: $("#rec-details")?.value || "",
      };
      try {
        if (state.recCorrectOf) {
          const author = $("#rec-amendment-author").value.trim();
          const reason = $("#rec-amendment-reason").value.trim();
          const result = $("#rec-checkpoint-amend-outcome");
          await api(`recording-sessions/${encodeURIComponent(state.recording.id)}/activities/${encodeURIComponent(state.recCorrectOf)}/correct`, {
            ...body, author, reason, expected_current_id: state.recCorrectOf,
            ...(result.required ? { checkpoint_outcome: result.value } : {}),
          });
        } else {
          await api(`recording-sessions/${encodeURIComponent(state.recording.id)}/manual`, body);
        }
        localStorage.setItem(MANUAL_DEVICE_KEY, body.device);
        localStorage.setItem(MANUAL_APP_KEY, body.application);
        state.recCorrectOf = "";
        state.recFormOpen = false;
        await refreshRecording();
      } catch (err) { toast(err.message, true); }
    });
    $("#rec-table-wrap")?.addEventListener("click", (ev) => {
      if (ev.target.closest("[data-rec-open-full]")) {
        state.recFullReview = true;
        renderRecorderPanel();
        return;
      }
      if (ev.target.closest("[data-rec-more]")) {
        state.recVisibleLimit = (state.recVisibleLimit || 100) + 100;
        renderRecorderPanel();
        return;
      }
      const btn = ev.target.closest("[data-rec-correct]");
      if (!btn || !state.recording) return;
      const item = (state.recording.activities || []).find((row) => row.id === btn.dataset.recPrefill);
      if (item) openManualForm(item);
    });
  }

  return { renderRecorderPanel, refreshRecording, bindRecorder, hideRecordingPanel, manualActivitySuggestions };
}
