import { esc } from "/modules/text.js";

export function renderRecorderPanel(state, $, syncRecorderChrome) {
  syncRecorderChrome();
  const panel = $("#rec-panel");
  if (!panel) return;
  const session = state.recording;
  panel.hidden = !(state.recPanelOpen && session);
  if (!session || panel.hidden) return;
  const live = session.status === "recording";
  $("#rec-dot").hidden = !live;
  $("#rec-title-text").textContent = live ? "Recording session" : "Recording stopped";
  const count = session.activity_count ?? (session.activities || []).length;
  const captureStatus = [`${count} activit${count === 1 ? "y" : "ies"}`];
  if (session.provenance?.status === "degraded") captureStatus.push("Provenance needs review");
  if (session.provenance?.status === "pending") captureStatus.push("Provenance publication pending");
  const unresolved = session.unresolved_attempts?.length ?? 0;
  if (unresolved) captureStatus.push(`${unresolved} without a recorded outcome`);
  const pending = $("#rec-unresolved");
  pending.hidden = !unresolved;
  if (pending.dataset.sessionId !== session.id) pending.open = false;
  pending.dataset.sessionId = session.id;
  $("#rec-unresolved-list").innerHTML = (session.unresolved_attempts || []).slice(0, 20).map(item =>
    `<li><time>${esc(item.started_at)}</time> · Step ${esc(item.node_id)} · Attempt ${esc(item.attempt)}</li>`
  ).join("") + (unresolved > 20 ? "<li>Only the first 20 unmatched attempts are shown.</li>" : "");
  if (session.capture_boundary?.bound_executions_at_stop?.length) captureStatus.push("Stop ended capture only");
  $("#rec-count").textContent = captureStatus.join(" · ");
  $("#rec-session-name").textContent = session.name || "";
  const syntheticExports = $("#rec-synthetic-exports");
  if (syntheticExports) {
    syntheticExports.hidden = session.classification !== "synthetic";
    if (syntheticExports.dataset.sessionId !== session.id) {
      syntheticExports.open = false;
      syntheticExports.dataset.sessionId = session.id;
    }
  }
  const history = $("#rec-history");
  if (history) history.hidden = !session;
  const full = Boolean(state.recFullReview);
  const fullButton = $("#rec-full-btn");
  panel.classList.toggle("ic-rec-expanded", full);
  fullButton.textContent = full ? "Compact view" : "Full review";
  fullButton.setAttribute("aria-expanded", String(full));
  const originals = (session.activities || []).filter((item) => !item.correction_of);
  const amendments = new Map();
  const roots = new Map((session.activities || []).map((item) => [item.id, item.correction_of]));
  for (const item of session.activities || []) {
    let root = item.correction_of;
    if (!root) continue;
    while (roots.get(root)) root = roots.get(root);
    if (!amendments.has(root)) amendments.set(root, []);
    amendments.get(root).push(item);
  }
  const limit = full ? state.recVisibleLimit || 100 : 3;
  const effective = (row) => amendments.get(row.id)?.at(-1) || row;
  for (const fixes of amendments.values()) fixes.sort((a, b) => a.seq - b.seq);
  const rows = originals.sort((a, b) => {
    const first = effective(a);
    const second = effective(b);
    return Date.parse(second.occurred_at) - Date.parse(first.occurred_at) || second.seq - first.seq;
  }).slice(0, limit);
  const wrap = $("#rec-table-wrap");
  const zone = $("#rec-time-zone")?.value || "UTC";
  const clock = new Intl.DateTimeFormat([], {
    year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit",
    second: "2-digit", hourCycle: "h23", timeZone: zone === "local" ? undefined : zone,
    timeZoneName: "longOffset",
  });
  const stamp = (iso) => {
    if (!iso) return "";
    const date = new Date(iso);
    if (!Number.isFinite(date.getTime())) return String(iso);
    const fraction = /T[\d:]+(\.\d+)/.exec(iso)?.[1] || "";
    return clock.formatToParts(date).map(p => p.type === "second" ? p.value + fraction : p.value).join("");
  };
  const timeSources = {
    operator_reported: "Operator-reported time",
    preserved_original: "Original time retained",
    host_recorded_default: "Host record time",
    host_dispatch: "Host dispatch time",
    runner_supplied: "Runner-supplied time",
  };
  wrap.innerHTML = rows.length ? rows.map((original) => {
    const fixes = amendments.get(original.id) || [];
    const item = fixes.at(-1) || original;
    const manual = original.source === "manual";
    const source = manual ? "Practitioner report" : original.independently_observed ? "Independent observation" : "Runner record";
    const tone = original.independently_observed ? "observed" : manual ? "manual" : "automated";
    const opRev = item.operator_review || original.operator_review || null;
    const opRevOut = opRev?.outcome || opRev?.verification_outcome || "";
    const opRevMap = { confirmed: "Practitioner: Confirmed", contradicted: "Practitioner: Rejected", inconclusive: "Practitioner: Inconclusive" };
    const opRevBadge = opRevOut
      ? '<span class="ic-rec-badge tone-practitioner-' + esc(opRevOut) + '" title="Practitioner confirmation by ' + esc(opRev?.actor || "practitioner") + ' — distinct from independent observation">' + esc(opRevMap[opRevOut] || "Practitioner: Reviewed") + '</span>'
      : '';
    const checkpoint = item.provenance?.manual_checkpoint;
    const checkpointLabel = checkpoint ? "From " + checkpoint.scenario_name + " · r" + checkpoint.revision
      + " · " + checkpoint.operator + " (as entered)" : "";
    const technical = original.provenance?.technical_error;
    const params = original.provenance?.parameters || {};
    const timing = original.provenance?.runner_timing;
    const diagnostics = [technical, Object.keys(params).length && JSON.stringify(params, null, 2),
      timing && Object.keys(timing).length && JSON.stringify(timing, null, 2)].filter(Boolean);
    const sourceTime = item.provenance?.time || {};
    const timeLabel = timeSources[sourceTime.occurred_source] || "Activity time";
    return '<article class="ic-rec-activity">' +
      '<div class="ic-rec-activity-head"><strong>' + esc(item.activity) + '</strong>' +
      '<span>' + timeLabel + ' <time datetime="' + esc(item.occurred_at) + '">' +
      esc(stamp(item.occurred_at)) + '</time></span></div>' +
      '<div class="ic-rec-meta">' + esc(item.application) + ' · ' + esc(item.device_label) + '</div>' +
      (checkpoint ? '<p class="ic-rec-meta">' + esc(checkpointLabel) + '</p>' : '') +
      (item.details ? '<p>' + esc(item.details) + '</p>' : '') +
      '<div class="ic-rec-badges"><span class="ic-rec-badge tone-' + tone + '">' + source + '</span>' +
      opRevBadge +
      '<span>' + esc(checkpoint ? item.outcome : original.outcome) + '</span>' +
      (fixes.length ? '<span class="ic-rec-amended">Amended</span>' : '') + '</div>' +
      (full ? '<div class="ic-rec-row-actions"><button type="button" class="ic-rec-correct" data-rec-correct="' +
        esc(original.id) + '" data-rec-prefill="' + esc(item.id) + '">Correct activity</button></div>' : '') +
      (full ? '<details class="ic-rec-disclosure"><summary>Original time and source</summary>' +
        '<p><strong>As recorded:</strong> ' + esc(sourceTime.original_occurred_at || "Not recorded") + '</p>' +
        '<p><strong>Clock:</strong> ' + esc(timeSources[sourceTime.preserved_source || sourceTime.occurred_source] || "Not reported") + '</p>' +
        '<p><strong>Written by Canvas (UTC):</strong> ' + esc(item.recorded_at || "Not recorded") + '</p></details>' : '') +
      (full && !manual ? '<details class="ic-rec-disclosure"><summary>What this record establishes</summary>' +
        '<p><strong>Planned:</strong> ' + esc(original.intended_activity || "Not recorded") + '</p>' +
        '<p><strong>Attempt recorded:</strong> ' + (original.attempted ? "Yes" : "No") + '</p>' +
        '<p><strong>Recorded result:</strong> ' + esc(original.outcome || "Not established") + '</p>' +
        '<p><strong>Independent observation:</strong> ' +
        (original.independently_observed ? "Recorded for this item" : "Not established") + '</p></details>' : '') +
      (full && fixes.length ? '<details class="ic-rec-disclosure"><summary>Amendment history (' + fixes.length + ')</summary>' +
        '<p><strong>Original</strong> ' + esc(original.activity) + ' · ' + esc(original.details) + '</p>' +
        fixes.map((fix) => '<section class="ic-rec-amendment"><p><strong>' + esc(fix.activity) + '</strong> · ' +
          esc(stamp(fix.recorded_at)) + '</p><p>Author (as entered): ' + esc(fix.provenance?.amendment?.author || "Not recorded") +
          ' · Reason: ' + esc(fix.provenance?.amendment?.reason || "Not recorded") +
          '</p><p>' + esc(fix.device_label) + ' · ' + esc(fix.application) + ' · ' + esc(fix.details) + '</p></section>').join("") +
        '</details>' : '') +
      (full && diagnostics.length ?
        '<details><summary>Technical details</summary><pre>' + esc(diagnostics.join("\n")) + '</pre></details>' : '') +
      '</article>';
  }).join("") : '<p class="ic-rec-empty">No activities recorded yet.</p>';
  if (!full && count > 3) {
    wrap.insertAdjacentHTML("afterbegin",
      '<div class="ic-rec-compact-banner"><span>Showing latest ' + rows.length + ' of ' + Number(count) + ' recorded activities</span>' +
      '<button type="button" class="ic-btn-xs" data-rec-open-full="1">Open full review</button></div>');
  }
  if (full && rows.length < originals.length) {
    wrap.insertAdjacentHTML("beforeend", '<button type="button" class="ic-pill" data-rec-more>Load older activities</button>');
  }
  const form = $("#rec-manual-form");
  const showForm = state.recFormOpen && (live || state.recCorrectOf);
  if (form) form.hidden = !showForm;
  const title = $(".ic-rec-form-title", form);
  const addBtn = $("#rec-add-btn");
  if (title) title.textContent = state.recCorrectOf ? "Correct activity" : "Add manual activity";
  if (addBtn) addBtn.textContent = state.recCorrectOf ? "Save correction" : "+ Add activity";
  syncRecorderChrome();
}
