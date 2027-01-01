import { appColorFor, phoneSpectrumColor } from "/modules/app-colors.js";
import { manualActivity } from "/modules/manual-activity.js";
import { assignedLaneRole, roleColorFor } from "/modules/phone-roles.js";
import { blueprintActionCount, esc, phoneDisplayName, recordedPhoneStatus } from "/modules/text.js";
import { appLogo, inferUniqueAppIcons, renderIconSlotGrid } from "/icons.js";
import { evaluateLongRunningState, syncLongRunFloat } from "/modules/run-overlay.js";
import { computePlanSequence } from "/modules/plan-sequence.js";

// Rendering and camera share the editor state but never change the saved graph.
export function createGraphRenderer({
  $, $$, state, bpEntryRepIndex,
  deriveExecNodeBadge, deviceById, execBadgeIconSvg, formatExecDuration, formatMagicVarInfo, inventoryAppName, isRunHistoricalAgainstCanvas, isScenarioDirty,
  parseActionRepetition, positionExecNodePopover, renderRunOverlayPill, renderStatusIndicators,
  readSnapTarget, readWire, syncDirtyIndicator, isLongRunPromptDismissed = () => false,
  getTrackControl = () => ({ locked: false, muted: false }),
}) {
  function lockIconSvg(locked) {
    return locked
      ? `<svg width="11" height="11" viewBox="0 0 16 16" fill="none" aria-hidden="true"><rect x="3" y="7" width="10" height="7" rx="1.5" stroke="currentColor" stroke-width="1.6" fill="currentColor" fill-opacity="0.18"/><path d="M5.2 7V5.1a2.8 2.8 0 0 1 5.6 0V7" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>`
      : `<svg width="11" height="11" viewBox="0 0 16 16" fill="none" aria-hidden="true"><rect x="3" y="7" width="10" height="7" rx="1.5" stroke="currentColor" stroke-width="1.6"/><path d="M5.2 7V5.1a2.8 2.8 0 0 1 5.4-1" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>`;
  }

  function formatWaitShort(ms) {
    const v = Math.max(0, Number(ms) || 0);
    return v >= 1000 ? `${Math.round(v / 100) / 10}s` : `${Math.round(v)}ms`;
  }

  function nodeTrackFlags(node) {
    let locked = false;
    let muted = false;
    for (const pid of projectionPhones(node)) {
      const tc = getTrackControl(pid);
      if (tc?.locked) locked = true;
      if (tc?.muted) muted = true;
    }
    return { locked, muted };
  }

  function trackBadgesHtml(tc) {
    const parts = [];
    if (tc?.muted) {
      parts.push(`<span class="ic-muted-track-pill" title="Track is muted, skipped">Muted (skipped)</span>`);
    }
    if (tc?.locked) {
      parts.push(`<span class="ic-locked-track-pill" title="Track is locked, unlock to edit or move">${lockIconSvg(true)}Locked</span>`);
    }
    return parts.join("");
  }

  function formatUnassignedLaneLabel(rawId) {
    const s = String(rawId || "").trim();
    if (!s || s === "__unassigned__") return "Unassigned lane";
    if (/^role:/i.test(s)) {
      const body = s.replace(/^role:/i, "").trim();
      const phoneMatch = body.match(/^(?:phone|device)[_-]?([a-z0-9]+)$/i);
      if (phoneMatch) {
        const token = phoneMatch[1];
        const formatted = token.length === 1 ? token.toUpperCase() : token.replace(/^./, (ch) => ch.toUpperCase());
        return `Unassigned role ${formatted}`;
      }
      const cleaned = body.replace(/[_-]+/g, " ").replace(/\b\w/g, (ch) => ch.toUpperCase());
      return cleaned ? `Unassigned role ${cleaned}` : "Unassigned lane";
    }
    return s;
  }

  function laneDeviceDisplayName(dev, roster = []) {
    if (!dev) return "Unassigned lane";
    const baseRaw = [dev.friendly_name, dev.persona_name, dev.nickname, dev.alias, dev.model, dev.id]
      .map((value) => String(value || "").trim())
      .find(Boolean) || "Test phone";
    const cleaned = baseRaw
      .replace(/ \[SIMULATION\]$/, "")
      .replace(/\s*(?:·|\||-)\s*(?:iOS|Android)\s*$/i, "")
      .replace(/\s*\((?:iOS|Android)\)\s*$/i, "")
      .trim() || baseRaw;
    if (!dev.id) return cleaned;
    const duplicates = (roster || []).filter((candidate) => {
      if (!candidate || candidate.id === dev.id) return false;
      const otherRaw = [candidate.friendly_name, candidate.persona_name, candidate.nickname, candidate.alias, candidate.model, candidate.id]
        .map((value) => String(value || "").trim())
        .find(Boolean) || "";
      const otherClean = otherRaw
        .replace(/ \[SIMULATION\]$/, "")
        .replace(/\s*(?:·|\||-)\s*(?:iOS|Android)\s*$/i, "")
        .replace(/\s*\((?:iOS|Android)\)\s*$/i, "")
        .trim();
      return otherClean.toLocaleLowerCase() === cleaned.toLocaleLowerCase();
    });
    if (!duplicates.length) return cleaned;
    const idStr = String(dev.id);
    const shortId = idStr.length > 6 ? `…${idStr.slice(-4)}` : idStr;
    return `${cleaned} (${shortId})`;
  }

  function laneDeviceMeta(devId, dev, role) {
    const rawId = String(devId || "").trim();
    const isRolePlaceholder = !rawId || rawId === "__unassigned__" || rawId.startsWith("role:");
    const isVirtual = Boolean(
      dev && (
        dev.is_synthetic ||
        dev.recorded_device_kind === "synthetic" ||
        dev.device_origin === "virtual" ||
        /simulated|emulator|simulator|virtual/i.test(String(dev.transport || ""))
      )
    );
    const platformKey = !dev
      ? "unassigned"
      : isVirtual
        ? "virtual"
        : (dev.platform === "ios" ? "ios" : "android");
    const platformLabel = {
      ios: "iOS",
      android: "Android",
      virtual: "Virtual",
      unassigned: "Unassigned",
    }[platformKey];
    let connKey = "unassigned";
    let connText = "Unassigned";
    if (dev) {
      if (dev.is_synthetic || dev.recorded_device_kind === "synthetic" || dev.transport === "Simulated fixture") {
        connKey = "virtual";
        connText = "Virtual";
      } else if (dev.state === "device") {
        connKey = "online";
        connText = "Connected";
      } else {
        connKey = "offline";
        connText = "Offline";
      }
    }
    const friendly = String(dev?.friendly_name || dev?.persona_name || dev?.alias || "").trim();
    const hasFriendlyName = Boolean(
      (dev && friendly && friendly !== String(dev.id || "").trim()) ||
      (dev && String(dev.canvas_role || "").trim()) ||
      (role && String(role.label || "").trim())
    );
    const needsName = !dev || isRolePlaceholder || !hasFriendlyName;
    const isDashed = !dev || isVirtual || isRolePlaceholder;
    return { platformKey, platformLabel, connKey, connText, needsName, isDashed };
  }

  function renderLaneDeviceFrameHtml({
    devId, linkDeviceId, alias, fullTitle = "", letter, color, dev, role,
    badgeCls, aliasCls, linkCls, roleChipHtml = "", useHeading = false,
  }) {
    const meta = laneDeviceMeta(devId, dev, role);
    const notchCls = meta.platformKey === "ios"
      ? "is-ios"
      : (meta.platformKey === "android" ? "is-android" : "is-generic");
    const savedStatus = recordedPhoneStatus(dev);
    const tipBase = fullTitle || alias;
    const nameTitle = linkDeviceId
      ? `${tipBase} (open in Device Manager)`
      : tipBase;
    const innerNameHtml = linkDeviceId
      ? `<button type="button" class="${esc(linkCls)}" data-open-device-manager="${esc(linkDeviceId)}" title="${esc(nameTitle)}" aria-label="Open ${esc(alias)} in Device Manager"><span class="${esc(aliasCls)}">${esc(alias)}</span></button>`
      : `<span class="${esc(aliasCls)}" title="${esc(tipBase)}">${esc(alias)}</span>`;
    const primaryNameHtml = useHeading
      ? `<h3 class="ic-lane-device-heading" title="${esc(tipBase)}">${innerNameHtml}${roleChipHtml}</h3>`
      : innerNameHtml;
    const assignHtml = meta.needsName
      ? `<button type="button" class="ic-lane-assign-name" data-assign-lane-name="${esc(devId)}" data-lane-registered="${linkDeviceId ? "1" : "0"}" title="${esc(linkDeviceId ? `Set a friendly name for ${alias} in Device Manager` : "Assign a phone or role name for this lane")}">Assign name</button>`
      : "";
    return `<div class="ic-lane-device-frame is-${esc(meta.platformKey)}${meta.isDashed ? " is-dashed" : ""}" style="--lane-device-color:${esc(color)}">` +
      `<div class="ic-lane-bezel-top" aria-hidden="true"><span class="ic-lane-bezel-notch ${notchCls}"></span></div>` +
      `<div class="ic-lane-bezel-eyebrow">` +
        `<span class="ic-lane-platform-lbl">${esc(meta.platformLabel)}</span>` +
        `<span class="${esc(badgeCls)}">${esc(letter)}</span>` +
      `</div>` +
      primaryNameHtml +
      assignHtml +
      `<div class="ic-lane-status-row is-${esc(meta.connKey)}" title="${esc(savedStatus)}">` +
        `<span class="ic-lane-status-dot" aria-hidden="true"></span>` +
        `<span class="ic-lane-status-text">${esc(meta.connText)}</span>` +
      `</div>` +
    `</div>`;
  }
  function shortVersionToken(ver) {
    const clean = String(ver || "").trim();
    if (!clean) return "?";
    const token = clean.split(/\s+/)[0];
    return token.length > 18 ? `${token.slice(0, 17)}…` : token;
  }

  function renderCompactVersionBadge(row, { target = "" } = {}) {
    if (!row) return "";
    const title = {
      differs_from_pin: "App version differs from pin",
      matches_pin: "App version matches pin",
      not_established: "App version not established",
    }[row.comparison] || "App version not established";
    const recorded = row.recorded_version || "Not recorded";
    const pin = row.pinned_version || "Not recorded";
    const source = row.source === "demo_fixture" ? "Demo fixture" :
      row.source === "stored_phone_inventory" ? "Saved app scan" : "Inventory source not established";
    const time = row.recorded_version
      ? (row.observed_at ? `${source} · ${row.observed_at}` : `${source} · Time not recorded`)
      : (row.source === "demo_fixture" ? "No app version in the demo fixture" :
        row.observed_at ? `No app version in the saved scan · ${row.observed_at}` : "No saved app version");
    const freshness = row.latest_scan_failed
      ? (row.recorded_version ? `Earlier record retained; latest app scan failed. ${time}` : "Latest app scan failed; no saved app version.")
      : time;
    const scopeLine = row.provider_scope
      ? `${row.outside_provider_scope ? "Provider scope differs: " : ""}${row.provider_scope}`
      : "";
    const fullTip = [
      target,
      title,
      `Recorded version: ${recorded} · PUMA pin: ${pin}`,
      freshness,
      scopeLine,
    ].filter(Boolean).join("\n");

    if (row.comparison === "differs_from_pin") {
      return `<span class="ic-drift-pill" title="${esc(fullTip)}">Drift: ${esc(shortVersionToken(row.recorded_version))} ≠ ${esc(shortVersionToken(row.pinned_version))}</span>`;
    }
    if (row.comparison === "matches_pin") {
      if (row.latest_scan_failed) {
        return `<span class="ic-version-finding" title="${esc(fullTip)}">Scan failed</span>`;
      }
      if (row.outside_provider_scope) {
        return `<span class="ic-version-finding" title="${esc(fullTip)}">Scope differs</span>`;
      }
      return "";
    }
    const shortMissing = row.latest_scan_failed
      ? "Scan failed"
      : (row.recorded_version ? "Version unpinned" : "Not scanned");
    return `<span class="ic-version-finding" title="${esc(fullTip)}">${esc(shortMissing)}</span>`;
  }

  function renderOperatorNoteBadge(node) {
    const notes = Array.isArray(node?.operator_notes) ? node.operator_notes : [];
    if (!notes.length) return "";
    const summaryLines = notes.map((item) => {
      const kind = item?.prompt_kind || "Prompt";
      const text = item?.prompt_text ? `: ${item.prompt_text}` : "";
      const action = item?.action_taken ? ` (${item.action_taken})` : "";
      return `${kind}${text}${action}`;
    });
    const tip = `Operator-reported (not independently observed):\n${summaryLines.join("\n")}`;
    return `<span class="ic-op-note-badge" title="${esc(tip)}">Note (${notes.length})</span>`;
  }

  function orderedSpectrumDeviceIds(extraIds = []) {
    const ordered = (state.devices || [])
      .map((phone) => phone?.id)
      .filter(Boolean)
      .sort((a, b) => String(a).localeCompare(String(b)));
    for (const pid of extraIds) {
      if (pid && !ordered.includes(pid)) ordered.push(pid);
    }
    return ordered;
  }

  function resolvePhoneColor(deviceId, orderedIds = orderedSpectrumDeviceIds(), fallback = "#64748b") {
    if (!deviceId) return fallback;
    const spec = phoneSpectrumColor(deviceId, orderedIds);
    if (/^#[a-f0-9]{6}$/i.test(spec || "")) return spec;
    const raw = deviceById(deviceId)?.color || "";
    return /^#[a-f0-9]{6}$/i.test(raw) ? raw : fallback;
  }

  function renderBlueprintCanvasNode(n, commonMeta) {
    const { selCls, snapCls, incompleteCls, stInfo, versionFor, density = "detailed", showExecOnCanvas = true, stageNumber = 0, spectrumIds = [], wantedLongRuns = null, connectedInIds = null, connectedOutIds = null, minimapFailedIds = null, minimapPassedIds = null } = commonMeta;
    const densityCls = density === "technical" ? " ic-node-technical" : (density === "compact" ? " ic-node-compact" : " ic-node-detailed");
    const bp = n.blueprint || {};
    const snap = bp.pinned_snapshot || {};
    const steps = snap.steps || [];
    const roles = snap.roles || [];
    const roleBindings = bp.role_bindings || {};
    const firstUnassigned = roles.find(role => !roleBindings[role.id]);
    const expanded = Boolean(bp.expanded);
    const ver = bp.version || snap.version || "1.0";
    const { actions: stepCount, repetitions: reps } = blueprintActionCount(bp);
    const updateInfo = state.lastValidation?.blueprint_updates?.[n.id];

    // Aggregate execution or test states from expanded node IDs (n.id__...)
    const prefix = `${n.id}__`;
    const effectiveTest = state.activeTest || (!state.lastValidation?.latest_test?.stale ? state.lastValidation?.latest_test : null);
    const runEntries = showExecOnCanvas
      ? Object.entries(state.activeRun?.nodes || {}).filter(([k]) =>
          k === n.id || k.startsWith(prefix) || state.activeRun?.node_meta?.[k]?.blueprint_node_id === n.id
        )
      : [];
    const testEntries = (effectiveTest?.step_results || []).filter((r) => r.node_id === n.id || String(r.node_id || "").startsWith(prefix));
    const stepStatesList = state.lastValidation?.blueprint_step_states?.[n.id] || stInfo?.steps || [];
    const versionRows = [...new Set(stepStatesList.map(step => versionFor(step.device_id, step.app_id)).filter(Boolean))];
    const notableVersionRows = versionRows.filter(row => row.comparison !== "matches_pin" || row.latest_scan_failed || row.outside_provider_scope);
    const versionHtml = (row) => {
      const dev = row && deviceById(row.device_id);
      return dev ? renderCompactVersionBadge(row, { target: (row.app || row.app_id || "") + " · " + phoneDisplayName(dev, state.devices) }) : "";
    };
    const collapsedVersion = !expanded && notableVersionRows.length > 0
      ? versionHtml(notableVersionRows[0]) + (notableVersionRows.length > 1 ? `<span class="ic-muted" title="Show steps to inspect ${notableVersionRows.length - 1} other app version finding(s)"> +${notableVersionRows.length - 1} more</span>` : "")
      : "";


    const issues = state.nodeIssues?.[n.id] || [];
    const opStatus = stInfo?.operational_status || "ready";
    const opIssues = stInfo?.operational_issues || [];
    const matchesStepSuffix = (rawId, sid) => String(rawId || "") === `${n.id}__${sid}` || String(rawId || "").endsWith(`__${sid}`);
    const runActive = ["running", "cancelling"].includes(state.activeRun?.state);
    const runDone = runEntries.some(([, v]) => v.state && v.state !== "pending");
    let statusHtml = "";
    let bpExecAccentCls = "";
    let bpLongCls = "";
    if (runDone || (runEntries.length > 0 && (runActive || ["failed", "cancelled", "completed", "completed_with_review"].includes(state.activeRun?.state)))) {
      const derived = runEntries.map(([k, v]) => [k, v, deriveExecNodeBadge(v)]);
      const total = derived.length;
      const verifiedCnt = derived.filter(([, , b]) => b.key === "verified").length;
      const confirmedCnt = derived.filter(([, , b]) => b.key === "confirmed").length;
      const rejectedCnt = derived.filter(([, , b]) => b.key === "rejected").length;
      const failedCnt = derived.filter(([, , b]) => b.key === "failed").length;
      const reviewCnt = derived.filter(([, , b]) => b.key === "needs_review").length;
      const runningCnt = derived.filter(([, , b]) => b.key === "running").length;
      const passedCnt = derived.filter(([, v]) => v.state === "passed").length;
      const cancelledCnt = derived.filter(([, , b]) => b.key === "cancelled").length;
      const skippedCnt = derived.filter(([, , b]) => b.key === "skipped").length;
      const execDoneCnt = derived.filter(([, v]) => ["passed", "failed", "inconclusive"].includes(v.state)).length;
      const awaitingReviewCnt = derived.filter(([, v, b]) =>
        b.key === "needs_review" || (v.state !== "failed" && v.review?.available && !v.review?.practitioner_review && !v.review?.independently_verified)
      ).length;

      // Order blueprint segments cleanly by srun.ordered_node_ids so progress track matches execution order
      const orderIdx = new Map((state.activeRun?.ordered_node_ids || []).map((id, i) => [id, i]));
      const orderedDerived = [...derived].sort(([a], [b]) => {
        const ia = orderIdx.has(a) ? orderIdx.get(a) : 999999;
        const ib = orderIdx.has(b) ? orderIdx.get(b) : 999999;
        return ia - ib;
      });

      // Aggregate authoritative elapsed timer across child records (no invented breakdowns)
      const startTimes = orderedDerived.map(([, v]) => Date.parse(v.started_at || "")).filter(Number.isFinite);
      const endTimes = orderedDerived.map(([, v]) => Date.parse(v.ended_at || "")).filter(Number.isFinite);
      const firstStartIso = startTimes.length
        ? orderedDerived
            .filter(([, v]) => Number.isFinite(Date.parse(v.started_at || "")))
            .sort(([, a], [, b]) => Date.parse(a.started_at) - Date.parse(b.started_at))[0]?.[1]?.started_at || ""
        : "";
      let bpDurHtml = "";
      let bpLongRunHtml = "";
      let bpSlowChip = "";
      if (runningCnt > 0 && firstStartIso) {
        const liveElapsed = formatExecDuration(Math.max(0, Date.now() - Date.parse(firstStartIso)));
        bpDurHtml = `<span class="ic-node-exec-dur" data-live-started-at="${esc(firstStartIso)}">${esc(liveElapsed)}</span>`;
        const bpTimeout = Number(n.timing?.timeout_s ?? n.timeout_s ?? state.scenario?.defaults?.timeout_s);
        const bpSuppressed = state.activeRun?.state === "awaiting_intervention"
          || Boolean(state.activeRun?.pending_intervention)
          || orderedDerived.some(([, v]) => v?.fast_missing_element === true || v?.diagnostic_summary?.fast_missing_element === true || v?.diagnostic_summary?.failure_classification === "fast_missing_element");
        const lr = bpSuppressed
          ? { isLong: false, isCritical: false }
          : evaluateLongRunningState(firstStartIso, Date.now(), Number.isFinite(bpTimeout) && bpTimeout > 0 ? bpTimeout : null);
        if (lr.isLong) {
          bpLongCls = lr.isCritical ? " ic-exec-long-running ic-exec-long-critical" : " ic-exec-long-running";
          const promptKey = `${state.activeRun?.id || "run"}:${n.id}:${firstStartIso}`;
          bpSlowChip = `<button type="button" class="ic-long-run-chip" data-long-run-reopen="${esc(promptKey)}" title="Taking longer than usual: click to check">? Slow</button>`;
          if (!isLongRunPromptDismissed(promptKey) && wantedLongRuns) {
            wantedLongRuns.set(n.id, { nodeId: n.id, promptKey, elapsedText: liveElapsed, isCritical: lr.isCritical });
          }
        }
      } else if (startTimes.length && endTimes.length) {
        const aggMs = Math.max(0, Math.max(...endTimes) - Math.min(...startTimes));
        bpDurHtml = `<span class="ic-node-exec-dur">${esc(formatExecDuration(aggMs))}</span>`;
      }

      // Active blueprint iteration tracking (fixes rAll[rAll.length-1] showing queued iteration)
      const runningChild = orderedDerived.find(([, , b]) => b.key === "running");
      const nonPendingChildren = orderedDerived.filter(([, v]) => v.state && v.state !== "pending");
      const activeRep = runningChild
        ? bpEntryRepIndex(n.id, runningChild[0], state.activeRun)
        : (nonPendingChildren.length ? Math.max(...nonPendingChildren.map(([k]) => bpEntryRepIndex(n.id, k, state.activeRun))) : 1);

      let lbl = "";
      let pillCls = "ic-st-pending";
      let headBadgeKey = "pending";
      if (runningCnt > 0) {
        lbl = `Running (${execDoneCnt}/${total})`;
        pillCls = "ic-st-running";
        bpExecAccentCls = " ic-exec-running";
        headBadgeKey = "running";
      } else if (failedCnt > 0 || rejectedCnt > 0) {
        lbl = rejectedCnt > 0 && failedCnt === 0 ? `Rejected (${rejectedCnt}/${total})` : `Failed (${failedCnt + rejectedCnt}/${total})`;
        pillCls = "ic-st-failed";
        bpExecAccentCls = " ic-exec-red";
        headBadgeKey = "failed";
      } else if (reviewCnt > 0) {
        lbl = `Awaiting review (${reviewCnt}/${total})`;
        pillCls = "ic-st-needs-review";
        bpExecAccentCls = " ic-exec-amber";
        headBadgeKey = "needs_review";
      } else if (verifiedCnt > 0 && verifiedCnt === total) {
        lbl = `Verified (${verifiedCnt}/${total})`;
        pillCls = "ic-st-verified";
        bpExecAccentCls = " ic-exec-verified";
        headBadgeKey = "verified";
      } else if ((confirmedCnt + verifiedCnt) > 0 && (confirmedCnt + verifiedCnt) === total) {
        const resolvedCnt = confirmedCnt + verifiedCnt;
        lbl = verifiedCnt > 0 ? `Confirmed (${resolvedCnt}/${total}) · ${verifiedCnt} verified` : `Confirmed (${resolvedCnt}/${total})`;
        pillCls = "ic-st-confirmed";
        bpExecAccentCls = " ic-exec-green";
        headBadgeKey = "confirmed";
      } else if (passedCnt === total) {
        const extras = [];
        if (verifiedCnt > 0) extras.push(`${verifiedCnt} verified`);
        if (confirmedCnt > 0) extras.push(`${confirmedCnt} confirmed`);
        lbl = extras.length ? `Returned (${passedCnt}/${total}) · ${extras.join(" · ")}` : `Returned (${passedCnt}/${total})`;
        pillCls = "ic-st-returned";
        bpExecAccentCls = " ic-exec-returned";
        headBadgeKey = "returned";
      } else if (cancelledCnt > 0) {
        lbl = `Cancelled (${execDoneCnt}/${total})`;
        pillCls = "ic-st-cancelled";
        bpExecAccentCls = " ic-exec-muted";
        headBadgeKey = "cancelled";
      } else if (skippedCnt > 0) {
        lbl = `skipped (${execDoneCnt}/${total})`;
        pillCls = "ic-st-skipped";
        bpExecAccentCls = " ic-exec-muted";
        headBadgeKey = "skipped";
      } else if (runActive) {
        lbl = execDoneCnt > 0 ? `Running (${execDoneCnt}/${total})` : `Queued (0/${total})`;
        pillCls = execDoneCnt > 0 ? "ic-st-running" : "ic-st-pending";
        bpExecAccentCls = execDoneCnt > 0 ? " ic-exec-running" : " ic-exec-muted";
        headBadgeKey = execDoneCnt > 0 ? "running" : "pending";
      } else {
        lbl = `skipped (${execDoneCnt}/${total})`;
        pillCls = "ic-st-skipped";
        bpExecAccentCls = " ic-exec-muted";
        headBadgeKey = "skipped";
      }

      const inspectCandidate = (
        orderedDerived.find(([, , b]) => b.key === "failed" || b.key === "rejected") ||
        orderedDerived.find(([, , b]) => b.key === "needs_review") ||
        orderedDerived.find(([, v]) => v.review?.available && !v.review?.practitioner_review) ||
        orderedDerived.find(([, v]) => v.review?.available) ||
        orderedDerived[0]
      )?.[0] || n.id;

      const firstUnreviewedChildId = orderedDerived.find(([, v, b]) =>
        b.key === "needs_review" || (v.review?.available && !v.review?.practitioner_review && !v.review?.independently_verified)
      )?.[0] || inspectCandidate;

      const bpTrackHtml = orderedDerived.length
        ? `<div class="ic-bp-progress-wrap"><div class="ic-bp-progress-track">${orderedDerived.map(([cid, , b], sIdx) => {
            const cMeta = state.activeRun?.node_meta?.[cid];
            const cTitle = `${cMeta?.label || cid}: ${b.label}${b.durationText ? ` (${b.durationText})` : ""}`;
            return `<button type="button" class="ic-bp-prog-seg ic-bp-prog-seg-${esc(b.key)}" data-inspect-exec-node="${esc(cid)}" title="${esc(cTitle)}" aria-label="Step ${sIdx + 1}: ${esc(cTitle)}"></button>`;
          }).join("")}</div></div>`
        : "";

      const bpIterBadge = reps > 1
        ? `<span class="ic-bp-iter-pill" title="Active blueprint repetition ${activeRep} of ${reps}">Iter ${activeRep}/${reps}</span>`
        : "";
      const bpReviewBadge = awaitingReviewCnt > 0
        ? `<button type="button" class="ic-bp-review-chip" data-inspect-exec-node="${esc(firstUnreviewedChildId)}" title="Check result here or in Journal.">${awaitingReviewCnt} review</button>`
        : "";

      statusHtml = bpTrackHtml +
        `<div class="ic-node-exec-row">` +
        `<button type="button" class="ic-node-status ic-node-exec-btn ${pillCls}" data-inspect-exec-node="${esc(inspectCandidate)}" title="Click to inspect execution diagnostics &amp; confirmation">${execBadgeIconSvg(headBadgeKey)}${esc(lbl)}</button>` +
        `<span class="ic-node-exec-right">${bpSlowChip}${bpIterBadge}${bpReviewBadge}${bpDurHtml}</span>` +
        `</div>` +
        bpLongRunHtml;
    } else if (testEntries.length) {
      const firstFailEntry = testEntries.find((r) => r.status === "failed");
      const hasInconc = testEntries.some((r) => r.status === "inconclusive");
      const firstFailStepIdx = firstFailEntry ? steps.findIndex((st) => matchesStepSuffix(firstFailEntry.node_id, st.id)) : -1;
      const cls = firstFailEntry ? "ic-st-failed" : (hasInconc ? "ic-st-stale" : (testEntries.length >= stepCount ? "ic-st-tested" : "ic-st-configured"));
      const lbl = firstFailEntry
        ? `step ${firstFailStepIdx >= 0 ? firstFailStepIdx + 1 : testEntries.length}/${stepCount} failed`
        : hasInconc
          ? `Awaiting review (${testEntries.length}/${stepCount})`
          : (testEntries.length >= stepCount ? `test: ${testEntries.length}/${stepCount}` : `step ${testEntries.length}/${stepCount}`);
      const tip = firstFailEntry
        ? `${firstFailEntry.label}: ${firstFailEntry.observation || "failed"}`
        : testEntries.map((r) => `${r.label}: ${r.status}`).join("; ");
      statusHtml = `<div class="ic-node-status ${cls}" title="${esc(tip)}">${esc(lbl)}</div>`;
    } else if (firstUnassigned) {
      // The role chip is already an action in expanded density. Do not add
      // another status row after asynchronous validation: late card growth
      // can cross the board edge or the next card.
      if (density === "compact") statusHtml = `<button type="button" class="ic-node-status ic-node-fix-btn ic-st-configured" data-assign-blueprint-role="${esc(firstUnassigned.id)}">Assign phone</button>`;
    } else if (issues.length) {
      const fix = state.nodeFixes?.[n.id];
      const baseLbl = fix?.label || "Configure blueprint";
      const lbl = issues.length > 1 ? `${issues.length} issues · ${baseLbl}` : baseLbl;
      statusHtml = `<button type="button" class="ic-node-status ic-node-fix-btn ic-st-failed" data-fix-node="${esc(n.id)}" title="${esc(issues.join("; "))} — Click to resolve">${esc(lbl)}</button>`;
    } else if (state.lastValidation?.logical_valid) {
      const mappedDevs = Object.values(roleBindings).map((did) => deviceById(did)).filter(Boolean);
      const allOnline = mappedDevs.length > 0 && mappedDevs.every((d) => d.state === "device");
      const verSt = state.lastValidation?.verification_status;
      if (verSt === "stale_test") statusHtml = `<div class="ic-node-status ic-st-stale" title="Material change since last run">Stale</div>`;
      else if (verSt === "rejected" || verSt === "contradicted") statusHtml = `<div class="ic-node-status ic-st-failed" title="Practitioner review rejected an observed outcome">Review rejected</div>`;
      else if (verSt === "failed") statusHtml = `<div class="ic-node-status ic-st-failed" title="Last run reported a failure — inspect step results or logs">Run failed</div>`;
      else if (verSt === "needs_review") statusHtml = `<div class="ic-node-status ic-st-stale" title="Last run needs review. Check result here or in Journal.">Awaiting review</div>`;
      else if (verSt === "verified_passed") statusHtml = `<div class="ic-node-status ic-st-verified" title="Physical execution independently verified">Verified</div>`;
      else if (verSt === "confirmed_passed") statusHtml = `<div class="ic-node-status ic-st-confirmed" title="Practitioner confirmed">Confirmed</div>`;
      else if (verSt === "returned_unconfirmed") statusHtml = `<div class="ic-node-status ic-st-returned" title="Runner returned; practitioner confirmation pending">Last run: returned</div>`;
      else if (!mappedDevs.length) statusHtml = `<div class="ic-node-status ic-st-configured">Assign a test phone</div>`;
      else if (opStatus === "offline" || !allOnline) statusHtml = `<div class="ic-node-status ic-st-offline" title="${esc(opIssues.join("; ") || "Assigned phone is offline")}">Device offline</div>`;
      else if (opStatus === "missing_app") statusHtml = `<div class="ic-node-status ic-st-state" title="${esc(opIssues.join("; "))}">Missing app</div>`;
      else if (opStatus === "version_drift") statusHtml = notableVersionRows.length ? "" : `<div class="ic-node-status ic-st-stale" title="${esc(opIssues.join("; "))}">App version differs from pin</div>`;
      else if (state.lastValidation?.operational_ready && stInfo?.state_status !== "unknown" && opStatus === "ready") statusHtml = `<div class="ic-node-status ic-st-validated">Ready to run</div>`;
      else statusHtml = `<div class="ic-node-status ic-st-configured" title="${esc(opIssues.join("; ") || "Configured cleanly; operational checks pending")}">Configured</div>`;
    }

    const rolePills = roles.map((r) => {
      const did = roleBindings[r.id] || "";
      const dev = deviceById(did);
      const planRole = (state.scenario.phone_roles || []).find(row => row.role_id === bp.scenario_role_ids?.[r.id]);
      const roleColor = planRole
        ? roleColorFor(planRole.role_id, state.scenario.phone_roles)
        : roleColorFor(r.id, roles);
      const col = roleColor || (dev ? resolvePhoneColor(dev.id, spectrumIds, dev.color || "#cbd5e1") : "#cbd5e1");
      const handset = dev ? phoneDisplayName(dev,state.devices) : "No assigned phone";
      const lbl = planRole ? `${planRole.label} · ${handset}` : dev ? handset : `Map ${r.label}`;
      const text=esc(roles.length > 1 ? `${r.label}: ${lbl}` : lbl);
      const dot=`<span class="ic-dot" style="background-color:${esc(col)}"></span>`;
      const accentStyle = ` style="border-color:${esc(roleColor)};background:color-mix(in srgb,${esc(roleColor)} 10%,transparent);"`;
      return `<button type="button" class="ic-bp-pill ic-node-phone-picker" data-assign-blueprint-role="${esc(r.id)}" data-bp-node-id="${esc(n.id)}" data-role-color="${esc(roleColor)}"${accentStyle} aria-haspopup="menu" aria-label="${esc("Select phone for " + (planRole?.label || r.label || r.id))}" title="${esc(lbl)} · Click to select phone">${dot}<span>${text}</span><span class="ic-node-phone-caret" aria-hidden="true">▾</span></button>`;
    });
    const paramValues = bp.param_values || {};
    const paramPills = (snap.exposed_params || []).slice(0, density === "technical" ? 4 : 2).map((p) => {
      const raw = Object.hasOwn(paramValues, p.name) ? paramValues[p.name] : p.default;
      const val = String(raw ?? "").trim();
      if (!val) return p.required && p.kind === "url"
        ? `<span class="ic-bp-pill ic-bp-pill-warn">${esc(p.label || p.name)} missing</span>` : "";
      const mv = formatMagicVarInfo(val);
      const shortVal = mv ? mv.text : (val.startsWith("{{") ? val.replace(/^\{\{|\}\}$/g, "") : val);
      const varCls = mv ? " ic-bp-pill-var" : "";
      const prefix = mv ? `<span aria-hidden="true">✦</span> ` : "";
      return `<span class="ic-bp-pill ic-bp-pill-param${varCls}" title="${esc(`${p.label || p.name}: ${val}`)}">${prefix}${esc(shortVal)}</span>`;
    }).filter(Boolean);
    const updatePill = updateInfo?.has_update
      ? `<button type="button" class="ic-bp-pill ic-bp-pill-warn" data-bp-upgrade="${esc(n.id)}" title="${esc(`Library has v${updateInfo.latest_version} — click to inspect diff`)}">Update v${esc(updateInfo.latest_version)}</button>`
      : "";

    let stepsHtml = "";
    if (expanded) {
      const runningForExp = runEntries.find(([, v]) => v.state === "running");
      const nonPendingForExp = runEntries.filter(([, v]) => v.state && v.state !== "pending");
      const detectedActiveRep = runningForExp
        ? bpEntryRepIndex(n.id, runningForExp[0], state.activeRun)
        : (nonPendingForExp.length ? Math.max(...nonPendingForExp.map(([k]) => bpEntryRepIndex(n.id, k, state.activeRun))) : 1);
      const viewRep = reps > 1
        ? Math.min(reps, Math.max(1, Number(state.bpActiveRep?.[n.id] || detectedActiveRep || 1)))
        : 1;
      const scopedRunEntries = (reps > 1 && runEntries.length)
        ? runEntries.filter(([k]) => bpEntryRepIndex(n.id, k, state.activeRun) === viewRep)
        : runEntries;
      const effectiveRunEntries = scopedRunEntries.length ? scopedRunEntries : runEntries;

      let iterStripHtml = "";
      if (reps > 1 && runEntries.length) {
        const iterBtns = [];
        for (let rIdx = 1; rIdx <= reps; rIdx += 1) {
          const repRows = runEntries.filter(([k]) => bpEntryRepIndex(n.id, k, state.activeRun) === rIdx);
          const repRunning = repRows.some(([, v]) => v.state === "running");
          const repFailed = repRows.some(([, v]) => v.state === "failed" || deriveExecNodeBadge(v).key === "rejected");
          const repDone = repRows.length > 0 && repRows.every(([, v]) => ["passed", "failed", "inconclusive", "skipped", "cancelled", "not_attempted"].includes(v.state));
          const mark = repRunning ? " ●" : (repFailed ? " ✕" : (repDone ? " ✓" : ""));
          iterBtns.push(
            `<button type="button" class="ic-bp-iter-btn${repRunning ? " ic-bp-iter-run" : ""}" data-bp-rep-pick="${esc(n.id)}" data-bp-rep="${rIdx}" aria-pressed="${viewRep === rIdx ? "true" : "false"}" title="View blueprint iteration ${rIdx} of ${reps}">Iter ${rIdx}${mark}</button>`
          );
        }
        iterStripHtml = `<div class="ic-bp-iter-strip">${iterBtns.join("")}</div>`;
      }

      const firstFailedStepIdx = steps.findIndex((st) => {
        const rAll = effectiveRunEntries.filter(([k]) => matchesStepSuffix(k, st.id));
        const tAll = testEntries.filter((r) => matchesStepSuffix(r.node_id, st.id));
        return rAll.some(([, v]) => v.state === "failed") || tAll.some((r) => r.status === "failed");
      });
      const testHalted = effectiveTest?.status === "failed";
      const runHalted = ["failed", "cancelled"].includes(state.activeRun?.state || "");
      let prevStepRowCls = "";
      const stepRows = steps.map((st, idx) => {
        const rDid = roleBindings[st.role_id] || "";
        const rDev = deviceById(rDid);
        const rRole = roles.find((r) => r.id === st.role_id);
        const expMatches = stepStatesList.filter((s) => s.internal_step_id === st.id);
        const stepIssues = expMatches.flatMap((s) => s.issues || []);
        const hasErr = stepIssues.length > 0;
        const stepOpIssues = expMatches.flatMap((s) => s.operational_issues || []);
        const stepOpStatuses = expMatches.map((s) => s.operational_status).filter(Boolean);
        const stepOpBad = stepOpStatuses.some((st) => st !== "ready");
        const stepOpNonDriftBad = stepOpStatuses.some((st) => st !== "ready" && st !== "version_drift");
        const rAll = effectiveRunEntries.filter(([k]) => matchesStepSuffix(k, st.id));
        const runMatch = rAll.find(([, v]) => v.state === "running") || rAll.find(([, v]) => v.state === "failed") || rAll.find(([, v]) => v.state === "inconclusive") || rAll[rAll.length - 1];
        const tAll = testEntries.filter((r) => matchesStepSuffix(r.node_id, st.id));
        const testMatch = tAll.find((r) => r.status === "failed") || tAll.find((r) => r.status === "inconclusive") || tAll[tAll.length - 1];
        const haltedLater = firstFailedStepIdx >= 0 && idx > firstFailedStepIdx && !testMatch && (!runMatch || runMatch[1].state === "pending" || runMatch[1].state === "skipped") && (testHalted || runHalted);
        const stepVersion = expMatches.map(step => versionFor(step.device_id, step.app_id)).find(Boolean);
        const stepVersionHtml = versionHtml(stepVersion);
        const rawBadge = expMatches.find((s) => s.short_badge)?.short_badge || "";
        const shortBadge = stepVersionHtml && rawBadge === "Version drift" ? "" : rawBadge;

        const runBadge = runMatch ? deriveExecNodeBadge(runMatch[1]) : null;
        const runNodeId = runMatch ? runMatch[0] : "";
        const childMeta = runNodeId ? state.activeRun?.node_meta?.[runNodeId] : null;
        const stepLabel = st.label || childMeta?.label || st.action_id;

        const stBadge = runBadge && runMatch[1].state !== "pending"
          ? runBadge.label
          : (testMatch ? `test:${testMatch.status === "inconclusive" ? "review" : testMatch.status}` : (haltedLater ? "Skipped (halted)" : (hasErr ? (shortBadge || "Issue") : (stepOpBad ? shortBadge : ""))));
        const rowCls = hasErr || runBadge?.key === "failed" || runBadge?.key === "rejected" || testMatch?.status === "failed"
          ? " ic-bp-step-err"
          : (runBadge?.key === "running"
            ? " ic-bp-step-run"
            : (testMatch?.status === "inconclusive" || runBadge?.key === "needs_review" || stepOpNonDriftBad
              ? " ic-bp-step-warn"
              : (haltedLater || runBadge?.key === "skipped" || runBadge?.key === "cancelled"
                ? " ic-bp-step-skip"
                : (runBadge?.key === "passed" || runBadge?.key === "confirmed" || runBadge?.key === "verified" || testMatch?.status === "passed" ? " ic-bp-step-pass" : ""))));
        const stepFix = expMatches.find((s) => s.fix)?.fix;
        const execInspectAttr = runMatch ? ` data-inspect-exec-node="${esc(runNodeId)}"` : "";
        const fixIdxAttr = !execInspectAttr && stepFix && (hasErr || stepOpBad)
          ? ` role="button" tabindex="0" data-fix-bp-step="${esc(JSON.stringify(stepFix))}"`
          : "";
        const tipParts = [
          ...stepIssues,
          ...stepOpIssues,
          testMatch?.observation || runMatch?.[1]?.diagnostic_summary?.headline || runMatch?.[1]?.error || runMatch?.[1]?.outcome || "",
          haltedLater ? `Not executed because step ${firstFailedStepIdx + 1} failed.` : "",
        ].filter(Boolean);
        const rightTxt = stBadge || (rDev ? phoneDisplayName(rDev, state.devices) : "") || rRole?.label || st.app_id;
        const durHtml = runBadge?.durationText
          ? `<span class="ic-node-exec-dur"${runBadge.liveStartedAt ? ` data-live-started-at="${esc(runBadge.liveStartedAt)}"` : ""}>${esc(runBadge.durationText)}</span>`
          : "";
        const rightHtml = stBadge
          ? `<span class="ic-bp-step-right">${durHtml}<span class="ic-bp-step-badge">${esc(rightTxt)}</span></span>`
          : (density === "compact" ? "" : `<span class="ic-muted">${esc(rightTxt)}</span>`);
        const stepIcon = st.app_id ? appLogo(st.app_id, 14) : "";
        const stepTechSub = density === "technical"
          ? `<div class="ic-bp-step-tech"><code>${esc(st.app_id || "")}.${esc(st.action_id || "")}</code>${runMatch?.[1]?.run_id ? ` · <code>${esc(String(runMatch[1].run_id).slice(0, 8))}</code>` : ""}${runMatch?.[1]?.diagnostics?.execution_stage ? ` · ${esc(runMatch[1].diagnostics.execution_stage)}` : ""}</div>`
          : "";

        let arrowStateCls = "";
        if (effectiveRunEntries.length) {
          if (runBadge?.key === "running") arrowStateCls = " ic-bp-step-arrow-run";
          else if (prevStepRowCls === " ic-bp-step-err" || rowCls === " ic-bp-step-skip") arrowStateCls = rowCls === " ic-bp-step-skip" ? " ic-bp-step-arrow-skip" : " ic-bp-step-arrow-fail";
          else if (prevStepRowCls === " ic-bp-step-pass" || prevStepRowCls === " ic-bp-step-warn") arrowStateCls = " ic-bp-step-arrow-pass";
        }
        prevStepRowCls = rowCls;
        const arrowHtml = (idx > 0 && density !== "compact") ? `<div class="ic-bp-step-arrow${arrowStateCls}">↓</div>` : "";
        return arrowHtml +
          `<div class="ic-bp-step-row${rowCls}${execInspectAttr ? " ic-bp-step-clickable" : ""}${fixIdxAttr ? " ic-bp-step-fixable" : ""}"${execInspectAttr}${fixIdxAttr} title="${esc(tipParts.join("; ") || `${st.app_id}.${st.action_id}`)}">` +
          `<div class="ic-bp-step-main"><span class="ic-with-logo">${stepIcon}<span><strong>${idx + 1}.</strong> ${esc(stepLabel)}</span></span>${stepTechSub}${stepVersionHtml}</div>` +
          rightHtml +
          `</div>`;
      }).join("");
      stepsHtml = `<div class="ic-bp-steps">${iterStripHtml}${stepRows}</div>`;
    }

    const techMetaHtml = density === "technical"
      ? `<div class="ic-node-tech-meta puma-mono">` +
        `<div><code>${esc(bp.blueprint_id || n.id)}</code> · <code>v${esc(ver)}</code>${snap.content_hash ? ` · <code>${esc(String(snap.content_hash).slice(0, 8))}</code>` : ""}</div>` +
        (roles.length ? `<div>Roles: ${roles.slice(0, 3).map((r) => `<code>${esc(r.id)}→${esc(roleBindings[r.id] ? phoneDisplayName(deviceById(roleBindings[r.id]) || {id: roleBindings[r.id]}, state.devices) : "unmapped")}</code>`).join(" ")}</div>` : "") +
        (runEntries.length ? `<div>Steps: ${runEntries.filter(([, v]) => v.state !== "pending").length}/${runEntries.length} done</div>` : "") +
        `</div>`
      : "";

    const bpIcons = (snap.icons && snap.icons.length) ? snap.icons : inferUniqueAppIcons(steps.map((s) => s.app_id));
    const headIconHtml = renderIconSlotGrid(bpIcons, { isBook: false, compact: true });
    const actionLabel = `${stepCount} action${stepCount === 1 ? "" : "s"}${reps > 1 ? ` · ${reps} repetitions` : ""}`;
    const submetaText = density === "compact" ? actionLabel
      : `Blueprint · v${ver} · ${actionLabel}${bp.instance_mode === "independent" ? " · Unlinked" : ""}`;
    const pillsHtml = (density !== "compact" || updatePill)
      ? `<div class="ic-bp-pills">${density !== "compact" ? `${rolePills.join("")}${paramPills.join("")}` : ""}${updatePill}</div>`
      : "";
    const opNoteBadge = renderOperatorNoteBadge(n);
    const tc = nodeTrackFlags(n);
    const trackCls = `${tc.locked ? " is-track-locked" : ""}${tc.muted ? " is-track-muted" : ""}`;
    const trackBadgeHtml = trackBadgesHtml(tc);
    const stagePillHtml = stageNumber > 0
      ? `<span class="ic-node-stage-pill" title="Planned execution stage ${stageNumber}">S${stageNumber}</span>`
      : "";
    const bpHasErr = bpExecAccentCls === " ic-exec-red" || issues.length > 0;
    const bpHasPass = !bpHasErr && (bpExecAccentCls === " ic-exec-verified" || bpExecAccentCls === " ic-exec-green" || bpExecAccentCls === " ic-exec-returned");
    if (bpHasErr) minimapFailedIds?.add(n.id);
    if (bpHasPass) minimapPassedIds?.add(n.id);
    const bpFailBadgeHtml = bpHasErr
      ? `<span class="ic-node-fail-badge" aria-hidden="true" title="Blueprint failed or requires attention">` +
        `<svg viewBox="0 0 16 16" width="12" height="12" fill="none"><path d="M8 2.4 14 13.2H2L8 2.4Z" fill="#FFFFFF" fill-opacity="0.16" stroke="#FFFFFF" stroke-width="1.5" stroke-linejoin="round"/><path d="M8 6.1v3.2M8 11.3v.4" stroke="#FFFFFF" stroke-width="1.6" stroke-linecap="round"/></svg>` +
        `</span>`
      : "";
    const bpPortCls = `${connectedInIds?.has(n.id) ? " has-port-in" : ""}${connectedOutIds?.has(n.id) ? " has-port-out" : ""}`;
    const bpStateCls = `${bpHasErr ? " ic-node-has-error" : ""}${bpHasPass ? " ic-node-pass-tint" : ""}`;
    return `<div class="ic-node ic-node-blueprint${densityCls}${expanded ? " ic-node-bp-expanded" : ""}${bpExecAccentCls}${bpStateCls}${bpPortCls}${bpLongCls || ""}${selCls}${snapCls}${incompleteCls}${trackCls}" tabindex="0" data-node-id="${esc(n.id)}" style="left:${n.x}px;top:${n.y}px">` +
      bpFailBadgeHtml +
      `<div class="ic-port ic-port-in" data-port="in" data-node="${esc(n.id)}" title="Connect in"></div>` +
      `<div class="ic-bp-head">` +
      `<div class="ic-bp-title-block">${headIconHtml}` +
      `<div><div class="ic-node-title">${stagePillHtml}${esc(n.label)}</div>` +
      `<div class="ic-bp-submeta">${esc(submetaText)}</div></div></div>` +
      `<button type="button" class="ic-bp-toggle-btn" data-bp-toggle="${esc(n.id)}" title="${expanded ? "Collapse blueprint" : "Expand internal actions"}">${expanded ? (density === "compact" ? "Hide" : "Hide steps") : (density === "compact" ? "Show" : "Show steps")}</button>` +
      `</div>` +
      pillsHtml +
      stepsHtml +
      collapsedVersion +
      techMetaHtml +
      statusHtml +
      trackBadgeHtml +
      opNoteBadge +
      `<div class="ic-port ic-port-out" data-port="out" data-node="${esc(n.id)}" title="Drag to connect next"></div>` +
      `</div>`;
  }

  function effectiveNodeDensity() {
    if (state.nodeDensity === "compact") return "compact";
    if (state.nodeDensity === "technical") return "technical";
    return state.zoom < 0.72 ? "compact" : "detailed";
  }

  function renderSummarySegmentHtml(node, seg) {
    if (seg.kind === "text") {
      return `<span class="ic-seg-text">${esc(seg.text)}</span>`;
    }
    if (seg.kind === "masked") {
      return `<span class="ic-seg-chip ic-seg-masked" data-seg-origin="masked" aria-label="Masked secret">••••</span>`;
    }
    if (seg.kind === "placeholder" && seg.missing) {
      const f = seg.field || "";
      return `<button type="button" class="ic-seg-missing" data-seg-origin="missing" data-missing-node="${esc(node.id)}" data-missing-field="${esc(f)}" aria-label="${esc(seg.text)}" title="Missing required parameter (${esc(f)}) — click to configure">⚠ ${esc(seg.text)}</button>`;
    }
    if (seg.kind === "placeholder") {
      return `<span class="ic-seg-placeholder">${esc(seg.text)}</span>`;
    }
    const rawOrigin = String(seg.origin || seg.source || "").toLowerCase();
    if (seg.kind === "var" || rawOrigin === "magic" || rawOrigin === "variable") {
      return `<span class="ic-seg-chip ic-seg-var" data-seg-origin="magic" title="Magic Variable"><span aria-hidden="true">✦</span> ${esc(seg.text)}</span>`;
    }
    if (rawOrigin === "inherited" || rawOrigin === "app_profile" || rawOrigin === "device_profile" || rawOrigin === "persona" || rawOrigin === "device_default") {
      return `<span class="ic-seg-chip ic-seg-inherited" data-seg-origin="inherited" title="Inherited from profile"><span aria-hidden="true">↳</span> ${esc(seg.text)}</span>`;
    }
    if (rawOrigin === "scenario" || rawOrigin === "blueprint" || rawOrigin === "scenario_input" || rawOrigin === "blueprint_input") {
      return `<span class="ic-seg-chip ic-seg-scenario" data-seg-origin="${esc(rawOrigin === "blueprint" || rawOrigin === "blueprint_input" ? "blueprint" : "scenario")}" title="Scenario / blueprint input"><span aria-hidden="true">◈</span> ${esc(seg.text)}</span>`;
    }
    return `<span class="ic-seg-chip ic-seg-fixed" data-seg-origin="fixed" title="Fixed literal value">${esc(seg.text)}</span>`;
  }

  function renderInstructionSummaryHtml(node, density) {
    const rconf = state.lastValidation?.resolved_configs?.[node.id];
    const sum = rconf?.instruction_summary;
    if (!sum) return "";
    const hasCompactPills = Array.isArray(sum.compact_pills) && sum.compact_pills.length > 0;
    const segs = (density === "compact" || hasCompactPills)
      ? (Array.isArray(sum.compact_segments) && sum.compact_segments.length ? sum.compact_segments : sum.segments)
      : sum.segments;
    if (!Array.isArray(segs) || !segs.length) return "";
    const row1 = `<div class="ic-node-summary-row">${segs.map((seg) => renderSummarySegmentHtml(node, seg)).join("")}</div>`;
    const row2 = hasCompactPills
      ? `<div class="ic-node-summary-pills">${sum.compact_pills.map((p) => renderSummarySegmentHtml(node, p)).join("")}</div>`
      : "";
    return `<div class="ic-node-summary">${row1}${row2}</div>`;
  }

  function renderTechnicalMetaHtml(node, app, runNode = null, stInfo = null) {
    const rconf = state.lastValidation?.resolved_configs?.[node.id];
    const inputs = rconf?.inputs || node.inputs || {};
    const keys = Object.keys(inputs).filter((k) => String(inputs[k] ?? "") !== "");
    const pkg = app?.package ? String(app.package) : "";
    const timeoutS = node.timing?.timeout_s ?? rconf?.policies?.timeout_s ?? state.scenario.defaults?.timeout_s ?? 120;
    const statePair = stInfo?.expected_entry_state || stInfo?.expected_end_state
      ? `${stInfo.expected_entry_state || "?"} → ${stInfo.expected_end_state || "?"}`
      : "";
    const execStage = runNode?.diagnostics?.execution_stage || runNode?.outcome_status || "";
    const runLine = runNode?.run_id || execStage
      ? `<div>${execStage ? `Stage: <code>${esc(execStage)}</code>` : ""}${runNode?.run_id ? ` · <code>${esc(String(runNode.run_id).slice(0, 8))}</code>` : ""}</div>`
      : "";
    return `<div class="ic-node-tech-meta puma-mono">` +
      `<div><code>${esc(node.app_id || node.kind)}.${esc(node.action_id || "")}</code>${app?.version ? ` · <code>v${esc(app.version)}</code>` : ""}</div>` +
      (pkg ? `<div>Pkg: <code>${esc(pkg)}</code></div>` : "") +
      `<div>Timeout: <code>${esc(String(timeoutS))}s</code>${statePair ? ` · State: <code>${esc(statePair)}</code>` : ""}</div>` +
      (keys.length ? `<div>Params: ${keys.slice(0, 4).map((k) => `<code>${esc(k)}</code>`).join(" ")}${keys.length > 4 ? ` +${keys.length - 4}` : ""}</div>` : "") +
      runLine +
    `</div>`;
  }

  function rememberView() {
    if (!state.scenario?.id || isScenarioDirty()) return;
    const { id, revision } = state.scenario;
    const { zoom, panX, panY } = state;
    try {
      // Tab-local convenience only. Never save actions, parameters or evidence here.
      sessionStorage.setItem("canvas:view:" + id, JSON.stringify({
        revision, zoom, panX, panY, nodes: Array.from(state.selectedNodes), edge: state.selectedEdgeId,
        projection: { choice: projectionChoice, displayed: planProjection, usedDefault: phoneDefaultUsed },
      }));
    } catch { /* Session storage may be unavailable. Saved plans still work. */ }
  }

  function restoreView(scn) {
    state.panX = state.panY = 0;
    state.zoom = 1;
    try {
      const view = JSON.parse(sessionStorage.getItem("canvas:view:" + scn.id));
      if (view?.revision !== scn.revision || !Array.isArray(view.nodes)
          || ![view.zoom, view.panX, view.panY].every(Number.isFinite)
          || view.zoom < 0.1 || view.zoom > 2) return false;
      if (view.projection) {
        const { choice, displayed, usedDefault } = view.projection;
        if (["", "stack", "lanes"].includes(choice)) projectionChoice = choice;
        if (["", "stack", "lanes"].includes(displayed)) planProjection = displayed;
        phoneDefaultUsed = usedDefault === true;
      }
      state.zoom = view.zoom;
      state.panX = view.panX;
      state.panY = view.panY;
      state.selectedNodes = new Set(view.nodes.filter(id => scn.nodes.some(n => n.id === id)));
      state.selectedEdgeId = scn.edges.some(e => e.id === view.edge) ? view.edge : "";
      return true;
    } catch { return false; }
  }

  function measureFitBounds(boxes, includeChrome) {
    let left = Math.min(...boxes.map(el => el.offsetLeft));
    let top = Math.min(...boxes.map(el => el.offsetTop));
    let right = Math.max(...boxes.map(el => el.offsetLeft + el.offsetWidth));
    let bottom = Math.max(...boxes.map(el => el.offsetTop + el.offsetHeight));
    if (includeChrome) {
      const grpLayer = $("#group-layer");
      if (grpLayer) {
        for (const el of $$(".ic-canvas-swimlane, .ic-group-box", grpLayer)) {
          const sl = Number.parseFloat(el.style.left);
          const st = Number.parseFloat(el.style.top);
          const sw = Number.parseFloat(el.style.width);
          const sh = Number.parseFloat(el.style.height);
          const elLeft = Number.isFinite(sl) ? sl : el.offsetLeft;
          const elTop = Number.isFinite(st) ? st : el.offsetTop;
          const elW = Number.isFinite(sw) ? sw : el.offsetWidth;
          const elH = Number.isFinite(sh) ? sh : el.offsetHeight;
          const labelExtraTop = el.classList.contains("ic-group-box") ? 14 : 0;
          left = Math.min(left, elLeft);
          top = Math.min(top, elTop - labelExtraTop);
          right = Math.max(right, elLeft + elW);
          bottom = Math.max(bottom, elTop + elH);
        }
      }
    }
    return { left, top, width: Math.max(1, right - left), height: Math.max(1, bottom - top) };
  }

  function fitPlan(selectionOnly = false) {
    const vp = $("#canvas-viewport");
    if (!vp) return;
    const applyFitFromDom = (maxZoom = 1) => {
      const all = $$(".ic-node", $("#node-layer"));
      const boxes = all.filter(el => !selectionOnly || state.selectedNodes.has(el.dataset.nodeId));
      if (!boxes.length) return null;
      const { left, top, width, height } = measureFitBounds(boxes, !selectionOnly);
      const topControls = $(".ic-top-controls");
      const runOverlay = $("#run-overlay-pill");
      const topPad = (topControls && vp.contains(topControls))
        ? Math.max(100, topControls.offsetHeight + 32)
        : 36;
      const runPad = (runOverlay && !runOverlay.hidden)
        ? (runOverlay.offsetTop + runOverlay.offsetHeight + 20)
        : 0;
      const padTop = Math.max(topPad, runPad);
      const padLeft = 36;
      const padRight = 36;
      const minimapEl = $("#canvas-minimap");
      const minimapExpanded = Boolean(minimapEl && !minimapEl.hidden && !minimapEl.classList.contains("is-collapsed"));
      const minimapCollapsed = Boolean(minimapEl && !minimapEl.hidden && minimapEl.classList.contains("is-collapsed"));
      const padBottom = minimapExpanded
        ? Math.max(132, (minimapEl.offsetHeight || 124) + 28)
        : (minimapCollapsed ? Math.max(60, (minimapEl.offsetHeight || 34) + 28) : 48);
      const availW = Math.max(120, vp.clientWidth - padLeft - padRight);
      const availH = Math.max(120, vp.clientHeight - padTop - padBottom);
      const zoom = Math.max(0.1, Math.min(maxZoom, availW / width, availH / height));
      state.panX = Math.round(padLeft + (availW - width * zoom) / 2 - left * zoom);
      state.panY = Math.round(padTop + (availH - height * zoom) / 2 - top * zoom);
      state.zoom = zoom;
      renderCanvas();
      return zoom;
    };
    const prevDensity = effectiveNodeDensity();
    const z1 = applyFitFromDom(1);
    if (z1 === null) return;
    const nextDensity = effectiveNodeDensity();
    if (nextDensity !== prevDensity) {
      // Prevent oscillation across the 0.72 auto-compact threshold.
      const cap = nextDensity === "compact" ? Math.min(1, 0.71) : z1;
      applyFitFromDom(cap);
    }
  }

  function zoomAround(next, cx, cy) {
    const oldDensity = effectiveNodeDensity();
    state.panX = cx - ((cx - state.panX) / state.zoom) * next;
    state.panY = cy - ((cy - state.panY) / state.zoom) * next;
    state.zoom = next;
    if (effectiveNodeDensity() !== oldDensity) renderCanvas();
    else applyCamera();
  }

  function zoomAtCentre(factor) {
    const vp = $("#canvas-viewport");
    zoomAround(Math.min(2, Math.max(.1, state.zoom * factor)), vp.clientWidth / 2, vp.clientHeight / 2);
  }

  const MINIMAP_COLLAPSED_KEY = "canvas:minimap_collapsed";
  let _minimapMeta = null;
  let _minimapCollapsed = false;
  try {
    _minimapCollapsed = localStorage.getItem(MINIMAP_COLLAPSED_KEY) === "1";
  } catch { /* Storage may be unavailable. */ }

  function syncMinimapCollapsed(el) {
    if (!el) return;
    el.classList.toggle("is-collapsed", _minimapCollapsed);
    const toggleBtn = $("[data-minimap-toggle]", el);
    if (toggleBtn) {
      toggleBtn.textContent = _minimapCollapsed ? "+" : "−";
      toggleBtn.setAttribute("aria-expanded", String(!_minimapCollapsed));
      const lbl = _minimapCollapsed ? "Expand minimap" : "Collapse minimap";
      toggleBtn.title = lbl;
      toggleBtn.setAttribute("aria-label", lbl);
    }
    const fitBtn = $("[data-minimap-fit]", el);
    if (fitBtn) fitBtn.hidden = _minimapCollapsed;
    const svgEl = $("#canvas-minimap-svg", el);
    if (svgEl) svgEl.hidden = _minimapCollapsed;
    if (!_minimapCollapsed) updateMinimapViewport();
  }

  function updateMinimapViewport() {
    const vpRectEl = $("#canvas-minimap-vp");
    const vp = $("#canvas-viewport");
    if (!vpRectEl || !vp || !_minimapMeta) return;
    const { minX, minY, scale, offsetX, offsetY, svgW, svgH } = _minimapMeta;
    const worldLeft = -state.panX / state.zoom;
    const worldTop = -state.panY / state.zoom;
    const worldW = (vp.clientWidth || 800) / state.zoom;
    const worldH = (vp.clientHeight || 500) / state.zoom;
    const rx = offsetX + (worldLeft - minX) * scale;
    const ry = offsetY + (worldTop - minY) * scale;
    const rw = Math.max(10, worldW * scale);
    const rh = Math.max(8, worldH * scale);
    const clampedX = Math.max(1, Math.min(svgW - 11, rx));
    const clampedY = Math.max(1, Math.min(svgH - 9, ry));
    const clampedW = Math.max(10, Math.min(svgW - clampedX - 1, rw - Math.max(0, 1 - rx)));
    const clampedH = Math.max(8, Math.min(svgH - clampedY - 1, rh - Math.max(0, 1 - ry)));
    vpRectEl.setAttribute("x", clampedX.toFixed(1));
    vpRectEl.setAttribute("y", clampedY.toFixed(1));
    vpRectEl.setAttribute("width", clampedW.toFixed(1));
    vpRectEl.setAttribute("height", clampedH.toFixed(1));
  }

  function ensureMinimapElement() {
    const vp = $("#canvas-viewport");
    if (!vp) return null;
    let el = $("#canvas-minimap");
    if (!el) {
      el = document.createElement("aside");
      el.id = "canvas-minimap";
      el.className = "ic-minimap";
      el.setAttribute("aria-label", "Canvas minimap");
      el.innerHTML =
        `<div class="ic-minimap-head">` +
          `<span class="ic-minimap-title">Minimap</span>` +
          `<div class="ic-minimap-actions">` +
            `<button type="button" class="ic-minimap-fit" data-minimap-fit="1" title="Fit plan to view" aria-label="Fit plan to view">` +
              `<svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true">` +
                `<path d="M2.5 5.5v-3h3M13.5 5.5v-3h-3M2.5 10.5v3h3M13.5 10.5v3h-3"/>` +
              `</svg>` +
            `</button>` +
            `<button type="button" class="ic-minimap-toggle" data-minimap-toggle="1" title="Collapse minimap" aria-label="Collapse minimap" aria-expanded="true">−</button>` +
          `</div>` +
        `</div>` +
        `<svg id="canvas-minimap-svg" class="ic-minimap-svg" viewBox="0 0 176 80" width="176" height="80" role="img" aria-label="Workflow overview"></svg>`;
      vp.appendChild(el);

      const panToMinimapEvent = (ev) => {
        const svg = $("#canvas-minimap-svg");
        if (!svg || !_minimapMeta) return;
        const r = svg.getBoundingClientRect();
        if (!r.width || !r.height) return;
        const sx = ((ev.clientX - r.left) / r.width) * _minimapMeta.svgW;
        const sy = ((ev.clientY - r.top) / r.height) * _minimapMeta.svgH;
        const wx = _minimapMeta.minX + (sx - _minimapMeta.offsetX) / _minimapMeta.scale;
        const wy = _minimapMeta.minY + (sy - _minimapMeta.offsetY) / _minimapMeta.scale;
        state.panX = Math.round((vp.clientWidth / 2) - wx * state.zoom);
        state.panY = Math.round((vp.clientHeight / 2) - wy * state.zoom);
        applyCamera();
      };

      el.addEventListener("click", (ev) => {
        if (ev.target.closest("[data-minimap-toggle]")) {
          ev.stopPropagation();
          _minimapCollapsed = !_minimapCollapsed;
          try {
            localStorage.setItem(MINIMAP_COLLAPSED_KEY, _minimapCollapsed ? "1" : "0");
          } catch { /* Storage may be unavailable. */ }
          syncMinimapCollapsed(el);
          return;
        }
        if (ev.target.closest("[data-minimap-fit]")) {
          ev.stopPropagation();
          fitPlan(false);
        }
      });

      const svgEl = $("#canvas-minimap-svg", el);
      let draggingMini = false;
      svgEl?.addEventListener("pointerdown", (ev) => {
        if (ev.button !== 0) return;
        ev.preventDefault();
        ev.stopPropagation();
        draggingMini = true;
        try { svgEl.setPointerCapture?.(ev.pointerId); } catch { /* ignore */ }
        panToMinimapEvent(ev);
      });
      svgEl?.addEventListener("pointermove", (ev) => {
        if (!draggingMini) return;
        ev.preventDefault();
        panToMinimapEvent(ev);
      });
      const stopMiniDrag = (ev) => {
        if (!draggingMini) return;
        draggingMini = false;
        try { svgEl?.releasePointerCapture?.(ev.pointerId); } catch { /* ignore */ }
      };
      svgEl?.addEventListener("pointerup", stopMiniDrag);
      svgEl?.addEventListener("pointercancel", stopMiniDrag);
    }
    return el;
  }

  function renderMinimap(rects, swimlanes, failedIds, passedIds) {
    const el = ensureMinimapElement();
    if (!el) return;
    const nodes = state.scenario.nodes || [];
    if (!nodes.length || planProjection) {
      el.hidden = true;
      _minimapMeta = null;
      return;
    }
    el.hidden = false;
    syncMinimapCollapsed(el);
    if (_minimapCollapsed) return;
    const svg = $("#canvas-minimap-svg", el);
    if (!svg) return;

    const svgW = 176;
    const svgH = 80;
    const pad = 8;
    const itemsX1 = [];
    const itemsY1 = [];
    const itemsX2 = [];
    const itemsY2 = [];
    for (const r of Object.values(rects)) {
      itemsX1.push(r.x);
      itemsY1.push(r.y);
      itemsX2.push(r.x + r.w);
      itemsY2.push(r.y + r.h);
    }
    for (const lane of swimlanes) {
      itemsX1.push(lane.left);
      itemsY1.push(lane.top);
      itemsX2.push(lane.left + lane.width);
      itemsY2.push(lane.top + lane.height);
    }
    if (!itemsX1.length) {
      svg.innerHTML = "";
      _minimapMeta = null;
      return;
    }
    const minX = Math.min(...itemsX1) - 16;
    const minY = Math.min(...itemsY1) - 16;
    const maxX = Math.max(...itemsX2) + 16;
    const maxY = Math.max(...itemsY2) + 16;
    const spanW = Math.max(120, maxX - minX);
    const spanH = Math.max(80, maxY - minY);
    const scale = Math.min((svgW - pad * 2) / spanW, (svgH - pad * 2) / spanH);
    const offsetX = (svgW - spanW * scale) / 2;
    const offsetY = (svgH - spanH * scale) / 2;
    _minimapMeta = { minX, minY, scale, offsetX, offsetY, svgW, svgH };

    const tx = (x) => offsetX + (x - minX) * scale;
    const ty = (y) => offsetY + (y - minY) * scale;

    const laneSvg = swimlanes.map((lane) => {
      const lx = tx(lane.left);
      const ly = ty(lane.top);
      const lw = Math.max(16, lane.width * scale);
      const lh = Math.max(12, lane.height * scale);
      const hw = Math.max(14, Math.min(24, 110 * scale));
      return `<rect class="ic-mm-lane" x="${lx.toFixed(1)}" y="${ly.toFixed(1)}" width="${lw.toFixed(1)}" height="${lh.toFixed(1)}" rx="3"></rect>` +
        `<rect class="ic-mm-lane-head" x="${lx.toFixed(1)}" y="${ly.toFixed(1)}" width="${hw.toFixed(1)}" height="${lh.toFixed(1)}" rx="3"></rect>` +
        `<text class="ic-mm-lane-letter" x="${(lx + hw / 2).toFixed(1)}" y="${(ly + lh / 2 + 3).toFixed(1)}" text-anchor="middle">${esc(lane.letter)}</text>`;
    }).join("");

    const edgeSvg = (state.scenario.edges || []).map((e) => {
      const a = rects[e.from];
      const b = rects[e.to];
      if (!a || !b) return "";
      const x1 = tx(a.x + a.w);
      const y1 = ty(a.y + a.h / 2);
      const x2 = tx(b.x);
      const y2 = ty(b.y + b.h / 2);
      let d;
      if (Math.abs(y1 - y2) <= 2 && x2 >= x1) {
        d = `M ${x1.toFixed(1)} ${y1.toFixed(1)} L ${x2.toFixed(1)} ${y2.toFixed(1)}`;
      } else if (x2 >= x1 + 6) {
        const mx = ((x1 + x2) / 2).toFixed(1);
        d = `M ${x1.toFixed(1)} ${y1.toFixed(1)} L ${mx} ${y1.toFixed(1)} L ${mx} ${y2.toFixed(1)} L ${x2.toFixed(1)} ${y2.toFixed(1)}`;
      } else {
        const sx = tx(a.x + a.w / 2);
        const sy = y2 >= y1 ? ty(a.y + a.h) : ty(a.y);
        const ym = ((sy + (y2 >= y1 ? ty(b.y) : ty(b.y + b.h))) / 2).toFixed(1);
        const turnX = (x2 - 5).toFixed(1);
        d = `M ${sx.toFixed(1)} ${sy.toFixed(1)} L ${sx.toFixed(1)} ${ym} L ${turnX} ${ym} L ${turnX} ${y2.toFixed(1)} L ${x2.toFixed(1)} ${y2.toFixed(1)}`;
      }
      return `<path class="ic-mm-edge" d="${d}"></path>`;
    }).join("");

    const nodeSvg = nodes.map((n) => {
      const r = rects[n.id];
      if (!r) return "";
      const nx = tx(r.x);
      const ny = ty(r.y);
      const nw = Math.max(8, r.w * scale);
      const nh = Math.max(5, r.h * scale);
      const isSel = state.selectedNodes.has(n.id);
      const isFail = failedIds.has(n.id);
      const isPass = passedIds.has(n.id);
      const cls = isSel ? "ic-mm-node is-selected" : (isFail ? "ic-mm-node is-failed" : (isPass ? "ic-mm-node is-passed" : "ic-mm-node"));
      return `<rect class="${cls}" x="${nx.toFixed(1)}" y="${ny.toFixed(1)}" width="${nw.toFixed(1)}" height="${nh.toFixed(1)}" rx="2"></rect>`;
    }).join("");

    svg.innerHTML = `${laneSvg}${edgeSvg}${nodeSvg}<rect id="canvas-minimap-vp" class="ic-mm-viewport" x="2" y="2" width="40" height="24" rx="2"></rect>`;
    updateMinimapViewport();
  }

  function applyCamera() {
    const vp = $("#canvas-viewport");
    const stage = $("#canvas-stage");
    stage.style.transform = `translate(${state.panX}px, ${state.panY}px) scale(${state.zoom})`;
    const gridStep = Math.max(8, 20 * state.zoom);
    vp.style.backgroundSize = `${gridStep}px ${gridStep}px`;
    vp.style.backgroundPosition = `${state.panX}px ${state.panY}px`;
    $("#zoom-reset-btn").textContent = `${Math.round(state.zoom * 100)}%`;
    updateMinimapViewport();
    if (state.execPopoverNodeId && !$("#exec-node-popover")?.hidden) {
      positionExecNodePopover(null, state.execPopoverNodeId);
    }
  }

  let planProjection = "";
  let projectionSignature = "";
  let projectionChoice = null;
  let phoneDefaultUsed = false;
  let _lastGroupLayerHtml = "";
  let _lastEdgeLayerHtml = "";
  let _lastEdgeBadgeLayerHtml = "";

  function syncBoardToolsForView(view) {
    const isStackView = view === "stack";
    const appEl = $("#app");
    if (appEl) {
      appEl.dataset.planView = view || "canvas";
      appEl.classList.toggle("ic-plan-view-stack", isStackView);
    }
    const boardToolsEl = $("#board-tools");
    if (boardToolsEl) {
      boardToolsEl.dataset.planView = view || "canvas";
      for (const sel of ["#density-control", "#zoom-out-btn", "#zoom-reset-btn", "#zoom-in-btn", "#fit-btn", "#arrange-btn"]) {
        const ctrl = $(sel, boardToolsEl);
        if (ctrl) ctrl.hidden = isStackView;
      }
    }
  }

  function resetPlanProjection() {
    projectionChoice = null;
    planProjection = "";
    projectionSignature = "";
    phoneDefaultUsed = false;
    state.phoneLanePlacement = "";
    syncBoardToolsForView("");
  }

  function projectionPhones(node) {
    return [...new Set([node.device_id, node.target_device_id,
      ...Object.values(node.blueprint?.role_bindings || {})].filter(Boolean))];
  }

  function projectionRunEntries(node) {
    const prefix = `${node.id}__`;
    return Object.entries(state.activeRun?.nodes || {}).filter(([k]) =>
      k === node.id || k.startsWith(prefix) || state.activeRun?.node_meta?.[k]?.blueprint_node_id === node.id
    );
  }

  function runNodeSignature(rn) {
    if (!rn) return null;
    const pr = rn.review?.practitioner_review;
    const rs = rn.repetition_summary;
    return [
      rn.state || "",
      rn.started_at || "",
      rn.ended_at || "",
      rn.duration_ms ?? rn.timing?.total_elapsed_ms ?? rn.timing?.runner_duration_ms ?? "",
      rn.verification_status || "",
      rn.review?.independently_verified ? 1 : 0,
      rn.review?.available ? 1 : 0,
      rn.review_outcome || pr?.verification_outcome || "",
      rn.recovery_label || "",
      rn.action_iteration ?? "",
      rn.action_iteration_total ?? "",
      rn.outcome || "",
      rs ? [
        rs.has_earlier_rejection ? 1 : 0,
        rs.has_any_rejection ? 1 : 0,
        rs.has_earlier_failure ? 1 : 0,
        rs.has_earlier_review ? 1 : 0,
        rs.has_earlier_inconclusive_review ? 1 : 0,
      ] : null,
    ];
  }

  function renderProjectionExec(n, showExecOnProjection) {
    if (n.kind === "blueprint") {
      const bp = n.blueprint || {};
      const snap = bp.pinned_snapshot || {};
      const steps = snap.steps || [];
      const { actions: stepCount, repetitions: reps } = blueprintActionCount(bp);
      const runEntries = showExecOnProjection ? projectionRunEntries(n) : [];
      const runActive = ["running", "cancelling"].includes(state.activeRun?.state);
      const runDone = runEntries.some(([, v]) => v.state && v.state !== "pending");
      if (showExecOnProjection && (runDone || (runEntries.length > 0 && (runActive || ["failed", "cancelled", "completed", "completed_with_review"].includes(state.activeRun?.state))))) {
        const derived = runEntries.map(([k, v]) => [k, v, deriveExecNodeBadge(v)]);
        const total = derived.length;
        const verifiedCnt = derived.filter(([, , b]) => b.key === "verified").length;
        const confirmedCnt = derived.filter(([, , b]) => b.key === "confirmed").length;
        const rejectedCnt = derived.filter(([, , b]) => b.key === "rejected").length;
        const failedCnt = derived.filter(([, , b]) => b.key === "failed").length;
        const reviewCnt = derived.filter(([, , b]) => b.key === "needs_review").length;
        const runningCnt = derived.filter(([, , b]) => b.key === "running").length;
        const passedCnt = derived.filter(([, v]) => v.state === "passed").length;
        const cancelledCnt = derived.filter(([, , b]) => b.key === "cancelled").length;
        const skippedCnt = derived.filter(([, , b]) => b.key === "skipped").length;
        const execDoneCnt = derived.filter(([, v]) => ["passed", "failed", "inconclusive"].includes(v.state)).length;
        const awaitingReviewCnt = derived.filter(([, v, b]) =>
          b.key === "needs_review" || (v.state !== "failed" && v.review?.available && !v.review?.practitioner_review && !v.review?.independently_verified)
        ).length;

        const orderIdx = new Map((state.activeRun?.ordered_node_ids || []).map((id, i) => [id, i]));
        const orderedDerived = [...derived].sort(([a], [b]) => {
          const ia = orderIdx.has(a) ? orderIdx.get(a) : 999999;
          const ib = orderIdx.has(b) ? orderIdx.get(b) : 999999;
          return ia - ib;
        });

        const startTimes = orderedDerived.map(([, v]) => Date.parse(v.started_at || "")).filter(Number.isFinite);
        const endTimes = orderedDerived.map(([, v]) => Date.parse(v.ended_at || "")).filter(Number.isFinite);
        const firstStartIso = startTimes.length
          ? orderedDerived
              .filter(([, v]) => Number.isFinite(Date.parse(v.started_at || "")))
              .sort(([, a], [, b]) => Date.parse(a.started_at) - Date.parse(b.started_at))[0]?.[1]?.started_at || ""
          : "";
        let durHtml = "";
        if (runningCnt > 0 && firstStartIso) {
          const liveElapsed = formatExecDuration(Math.max(0, Date.now() - Date.parse(firstStartIso)));
          durHtml = `<span class="ic-node-exec-dur" data-live-started-at="${esc(firstStartIso)}">${esc(liveElapsed)}</span>`;
        } else if (startTimes.length && endTimes.length) {
          const aggMs = Math.max(0, Math.max(...endTimes) - Math.min(...startTimes));
          durHtml = `<span class="ic-node-exec-dur">${esc(formatExecDuration(aggMs))}</span>`;
        }

        const runningChild = orderedDerived.find(([, , b]) => b.key === "running");
        const nonPendingChildren = orderedDerived.filter(([, v]) => v.state && v.state !== "pending");
        const activeRep = runningChild
          ? bpEntryRepIndex(n.id, runningChild[0], state.activeRun)
          : (nonPendingChildren.length ? Math.max(...nonPendingChildren.map(([k]) => bpEntryRepIndex(n.id, k, state.activeRun))) : 1);

        let lbl = "";
        let pillCls = "ic-st-pending";
        let accentCls = "";
        let headBadgeKey = "pending";
        if (runningCnt > 0) {
          lbl = `Running (${execDoneCnt}/${total})`;
          pillCls = "ic-st-running";
          accentCls = "ic-exec-running";
          headBadgeKey = "running";
        } else if (failedCnt > 0 || rejectedCnt > 0) {
          lbl = rejectedCnt > 0 && failedCnt === 0 ? `Rejected (${rejectedCnt}/${total})` : `Failed (${failedCnt + rejectedCnt}/${total})`;
          pillCls = "ic-st-failed";
          accentCls = "ic-exec-red";
          headBadgeKey = "failed";
        } else if (reviewCnt > 0) {
          lbl = `Awaiting review (${reviewCnt}/${total})`;
          pillCls = "ic-st-needs-review";
          accentCls = "ic-exec-amber";
          headBadgeKey = "needs_review";
        } else if (verifiedCnt > 0 && verifiedCnt === total) {
          lbl = `Verified (${verifiedCnt}/${total})`;
          pillCls = "ic-st-verified";
          accentCls = "ic-exec-verified";
          headBadgeKey = "verified";
        } else if ((confirmedCnt + verifiedCnt) > 0 && (confirmedCnt + verifiedCnt) === total) {
          const resolvedCnt = confirmedCnt + verifiedCnt;
          lbl = verifiedCnt > 0 ? `Confirmed (${resolvedCnt}/${total}) · ${verifiedCnt} verified` : `Confirmed (${resolvedCnt}/${total})`;
          pillCls = "ic-st-confirmed";
          accentCls = "ic-exec-green";
          headBadgeKey = "confirmed";
        } else if (passedCnt === total) {
          const extras = [];
          if (verifiedCnt > 0) extras.push(`${verifiedCnt} verified`);
          if (confirmedCnt > 0) extras.push(`${confirmedCnt} confirmed`);
          lbl = extras.length ? `Returned (${passedCnt}/${total}) · ${extras.join(" · ")}` : `Returned (${passedCnt}/${total})`;
          pillCls = "ic-st-returned";
          accentCls = "ic-exec-returned";
          headBadgeKey = "returned";
        } else if (cancelledCnt > 0) {
          lbl = `Cancelled (${execDoneCnt}/${total})`;
          pillCls = "ic-st-cancelled";
          accentCls = "ic-exec-muted ic-exec-cancelled";
          headBadgeKey = "cancelled";
        } else if (skippedCnt > 0) {
          lbl = `skipped (${execDoneCnt}/${total})`;
          pillCls = "ic-st-skipped";
          accentCls = "ic-exec-muted ic-exec-skipped";
          headBadgeKey = "skipped";
        } else if (runActive) {
          lbl = execDoneCnt > 0 ? `Running (${execDoneCnt}/${total})` : `Queued (0/${total})`;
          pillCls = execDoneCnt > 0 ? "ic-st-running" : "ic-st-pending";
          accentCls = execDoneCnt > 0 ? "ic-exec-running" : "ic-exec-muted";
          headBadgeKey = execDoneCnt > 0 ? "running" : "pending";
        } else {
          lbl = `skipped (${execDoneCnt}/${total})`;
          pillCls = "ic-st-skipped";
          accentCls = "ic-exec-muted ic-exec-skipped";
          headBadgeKey = "skipped";
        }

        const bpIterBadge = reps > 1
          ? `<span class="ic-bp-iter-pill" title="Active blueprint repetition ${activeRep} of ${reps}">Iter ${activeRep}/${reps}</span>`
          : "";
        const childRep = runningChild ? parseActionRepetition(runningChild[1], 1) : null;
        const bpActionRepBadge = childRep && childRep.total > 1
          ? `<span class="ic-node-repeat ic-node-repeat-active" title="Executing repetition ${childRep.current} of ${childRep.total}">Rep ${childRep.current}/${childRep.total}</span>`
          : "";
        const bpReviewHtml = awaitingReviewCnt > 0
          ? `<span class="ic-review-dot" title="Execution returned — awaiting practitioner confirmation; not independently verified"></span>` +
            `<span class="ic-bp-review-chip" title="${awaitingReviewCnt} child action${awaitingReviewCnt === 1 ? "" : "s"} awaiting review. Check results here or in Journal.">${awaitingReviewCnt} review</span>`
          : "";
        const rightInner = `${bpIterBadge}${bpActionRepBadge}${bpReviewHtml}${durHtml}`;
        return {
          accentCls,
          rowHtml: `<span class="ic-projection-exec-row">` +
            `<span class="ic-node-status ${pillCls}">${execBadgeIconSvg(headBadgeKey)}${esc(lbl)}</span>` +
            (rightInner ? `<span class="ic-node-exec-right">${rightInner}</span>` : "") +
            `</span>`,
          isRunning: runningCnt > 0,
        };
      }

      const prefix = `${n.id}__`;
      const testEntries = !showExecOnProjection
        ? (state.activeTest?.step_results || []).filter((r) => r.node_id === n.id || String(r.node_id || "").startsWith(prefix))
        : [];
      const bpRepBadge = reps > 1
        ? `<span class="ic-bp-iter-pill" title="Repeats ${reps} times">×${reps}</span>`
        : "";
      if (testEntries.length) {
        const matchesStepSuffix = (rawId, sid) => String(rawId || "") === `${n.id}__${sid}` || String(rawId || "").endsWith(`__${sid}`);
        const firstFailEntry = testEntries.find((r) => r.status === "failed");
        const hasInconc = testEntries.some((r) => r.status === "inconclusive");
        const firstFailStepIdx = firstFailEntry ? steps.findIndex((st) => matchesStepSuffix(firstFailEntry.node_id, st.id)) : -1;
        const cls = firstFailEntry ? "ic-st-failed" : (hasInconc ? "ic-st-stale" : (testEntries.length >= stepCount ? "ic-st-tested" : "ic-st-configured"));
        const lbl = firstFailEntry
          ? `step ${firstFailStepIdx >= 0 ? firstFailStepIdx + 1 : testEntries.length}/${stepCount} failed`
          : hasInconc
            ? `Awaiting review (${testEntries.length}/${stepCount})`
            : (testEntries.length >= stepCount ? `test: ${testEntries.length}/${stepCount}` : `step ${testEntries.length}/${stepCount}`);
        const tip = firstFailEntry
          ? `${firstFailEntry.label}: ${firstFailEntry.observation || "failed"}`
          : testEntries.map((r) => `${r.label}: ${r.status}`).join("; ");
        const accentCls = firstFailEntry ? "ic-exec-failed" : (hasInconc ? "ic-exec-inconclusive" : (testEntries.length >= stepCount ? "ic-exec-passed" : ""));
        return {
          accentCls,
          rowHtml: `<span class="ic-projection-exec-row">` +
            `<span class="ic-node-status ${cls}" title="${esc(tip)}">${esc(lbl)}</span>` +
            (bpRepBadge ? `<span class="ic-node-exec-right">${bpRepBadge}</span>` : "") +
            `</span>`,
          isRunning: false,
        };
      }
      if (bpRepBadge) {
        return {
          accentCls: "",
          rowHtml: `<span class="ic-projection-exec-row"><span class="ic-node-exec-right">${bpRepBadge}</span></span>`,
          isRunning: false,
        };
      }
      return { accentCls: "", rowHtml: "", isRunning: false };
    }

    const runNode = showExecOnProjection ? (state.activeRun?.nodes?.[n.id] || null) : null;
    const testStepRes = !showExecOnProjection ? (state.activeTest?.step_results || []).find((r) => r.node_id === n.id) : null;
    const repCount = Math.max(1, Number(n.repeat?.count || 1));
    const repDelay = Math.max(0, Number(n.repeat?.delay_ms || 0));
    const repInfo = parseActionRepetition(runNode, repCount);
    const showLiveRep = Boolean(runNode?.state === "running" && repInfo.total > 1);
    const repBadge = showLiveRep
      ? `<span class="ic-node-repeat ic-node-repeat-active" title="Executing repetition ${repInfo.current} of ${repInfo.total}">Rep ${repInfo.current}/${repInfo.total}</span>`
      : (repCount > 1
        ? `<span class="ic-node-repeat" title="Repeats ${repCount} times${repDelay > 0 ? ` (${repDelay} ms between)` : ""}">×${repCount}</span>`
        : "");
    if (runNode) {
      const ex = deriveExecNodeBadge(runNode);
      let accentCls = ex.accentCls;
      if (!runNode.recovery_label && runNode.state === "skipped") accentCls += " ic-exec-skipped";
      else if (!runNode.recovery_label && runNode.state === "cancelled") accentCls += " ic-exec-cancelled";
      const revDotHtml = ex.needsConfirmDot
        ? `<span class="ic-review-dot" title="Execution returned — awaiting practitioner confirmation; not independently verified"></span>`
        : "";
      const durSpan = ex.durationText
        ? `<span class="ic-node-exec-dur"${ex.liveStartedAt ? ` data-live-started-at="${esc(ex.liveStartedAt)}"` : ""}>${esc(ex.durationText)}</span>`
        : "";
      const rightInner = `${repBadge}${revDotHtml}${durSpan}`;
      return {
        accentCls,
        rowHtml: `<span class="ic-projection-exec-row">` +
          `<span class="ic-node-status ${ex.pillCls}" title="${esc(ex.tooltip)}">${execBadgeIconSvg(ex.key)}${esc(ex.label)}</span>` +
          (rightInner ? `<span class="ic-node-exec-right">${rightInner}</span>` : "") +
          `</span>`,
        isRunning: runNode.state === "running",
      };
    }
    if (testStepRes) {
      const cls = testStepRes.status === "passed" ? "ic-st-tested" : (testStepRes.status === "inconclusive" ? "ic-st-stale" : "ic-st-failed");
      const lbl = testStepRes.status === "inconclusive" ? "Awaiting review" : `test: ${testStepRes.status}`;
      const accentCls = testStepRes.status === "passed" ? "ic-exec-passed" : (testStepRes.status === "inconclusive" ? "ic-exec-inconclusive" : "ic-exec-failed");
      return {
        accentCls,
        rowHtml: `<span class="ic-projection-exec-row">` +
          `<span class="ic-node-status ${cls}" title="${esc(testStepRes.observation || "Check result here or in Journal.")}">${esc(lbl)}</span>` +
          (repBadge ? `<span class="ic-node-exec-right">${repBadge}</span>` : "") +
          `</span>`,
        isRunning: false,
      };
    }
    if (repBadge) {
      return {
        accentCls: "",
        rowHtml: `<span class="ic-projection-exec-row"><span class="ic-node-exec-right">${repBadge}</span></span>`,
        isRunning: false,
      };
    }
    return { accentCls: "", rowHtml: "", isRunning: false };
  }

  function compactNodePayload(node) {
    if (!node) return "";
    const candidates = [];
    if (node.kind === "blueprint") {
      const vals = node.blueprint?.param_values || {};
      for (const v of Object.values(vals)) {
        if (v !== null && v !== undefined && String(v).trim()) candidates.push(String(v).trim());
      }
    } else if (manualActivity(node)) {
      if (String(node.inputs?.instruction || "").trim()) candidates.push(String(node.inputs.instruction).trim());
      if (String(node.inputs?.application || "").trim()) candidates.push(String(node.inputs.application).trim());
    } else {
      const inp = node.inputs || {};
      for (const key of ["url", "follow_up_url", "message", "text", "body", "recipient", "to", "chat_name", "query", "subject"]) {
        if (String(inp[key] ?? "").trim()) candidates.push(String(inp[key]).trim());
      }
      if (!candidates.length) {
        for (const v of Object.values(inp)) {
          if (typeof v === "string" && v.trim()) candidates.push(v.trim());
        }
      }
    }
    if (!candidates.length) return "";
    const first = candidates[0].replace(/\s+/g, " ");
    return first.length > 42 ? `${first.slice(0, 41)}…` : first;
  }

  function delayPillHtml(node) {
    const ms = Number(node?.timing?.delay_before_ms || 0);
    if (!Number.isFinite(ms) || ms <= 0) return "";
    const sec = formatWaitShort(ms);
    return `<span class="ic-delay-pill" title="Wait ${sec} before starting">+${esc(sec)} wait</span>`;
  }

  function drawTimelineConnectors() {
    const board = $(".ic-timeline-board");
    const svg = $(".ic-timeline-links");
    if (!board || !svg || typeof board.getBoundingClientRect !== "function") return;
    const raw = svg.dataset?.edges || "";
    if (!raw) {
      svg.innerHTML = "";
      return;
    }
    let edges = [];
    try { edges = JSON.parse(raw); } catch { return; }
    if (!Array.isArray(edges) || !edges.length) {
      svg.innerHTML = "";
      return;
    }
    const boardRect = board.getBoundingClientRect();
    const w = Math.max(1, Math.round(board.scrollWidth || boardRect.width));
    const h = Math.max(1, Math.round(board.scrollHeight || boardRect.height));
    svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
    svg.setAttribute("width", String(w));
    svg.setAttribute("height", String(h));
    const cardEls = new Map();
    for (const el of $$(".ic-projection-card[data-projection-node]", board)) {
      const nid = el.dataset?.projStepId || el.dataset?.projectionNode;
      if (nid && !cardEls.has(nid)) cardEls.set(nid, el);
    }
    const paths = [];
    for (const edge of edges) {
      const fromEl = cardEls.get(edge.from);
      const toEl = cardEls.get(edge.to);
      if (!fromEl || !toEl) continue;
      const r1 = fromEl.getBoundingClientRect();
      const r2 = toEl.getBoundingClientRect();
      const x1 = r1.right - boardRect.left;
      const y1 = r1.top - boardRect.top + r1.height / 2;
      const x2 = r2.left - boardRect.left;
      const y2 = r2.top - boardRect.top + r2.height / 2;
      const stroke = edge.crossTrack ? "var(--puma-primary, #1C4286)" : (/^#[a-f0-9]{6}$/i.test(edge.color || "") ? edge.color : "var(--puma-primary, #1C4286)");
      const cls = edge.crossTrack ? "ic-timeline-link-path is-cross-track" : "ic-timeline-link-path";
      let d;
      if (Math.abs(y2 - y1) <= 4 && x2 >= x1) {
        d = `M ${x1.toFixed(1)} ${y1.toFixed(1)} L ${x2.toFixed(1)} ${y2.toFixed(1)}`;
      } else if (x2 >= x1 + 20) {
        const mx = (x1 + x2) / 2;
        const r = Math.min(8, Math.abs(y2 - y1) / 2, (x2 - x1) / 4);
        const dirY = y2 > y1 ? 1 : -1;
        d = `M ${x1.toFixed(1)} ${y1.toFixed(1)} L ${(mx - r).toFixed(1)} ${y1.toFixed(1)} Q ${mx.toFixed(1)} ${y1.toFixed(1)} ${mx.toFixed(1)} ${(y1 + dirY * r).toFixed(1)} L ${mx.toFixed(1)} ${(y2 - dirY * r).toFixed(1)} Q ${mx.toFixed(1)} ${y2.toFixed(1)} ${(mx + r).toFixed(1)} ${y2.toFixed(1)} L ${x2.toFixed(1)} ${y2.toFixed(1)}`;
      } else {
        const ym = (y1 + y2) / 2;
        d = `M ${x1.toFixed(1)} ${y1.toFixed(1)} L ${(x1 + 14).toFixed(1)} ${y1.toFixed(1)} L ${(x1 + 14).toFixed(1)} ${ym.toFixed(1)} L ${(x2 - 14).toFixed(1)} ${ym.toFixed(1)} L ${(x2 - 14).toFixed(1)} ${y2.toFixed(1)} L ${x2.toFixed(1)} ${y2.toFixed(1)}`;
      }
      paths.push(`<path class="${cls}" d="${d}" style="stroke:${stroke}"></path>`);
    }
    svg.innerHTML = paths.join("");
  }

  function expandBlueprintsForProjection(nodes, edges) {
    const srcNodes = Array.isArray(nodes) ? nodes : [];
    const srcEdges = Array.isArray(edges) ? edges : [];
    const hasBlueprints = srcNodes.some((n) => n?.kind === "blueprint");
    const hasExpandable = srcNodes.some(
      (n) => n?.kind === "blueprint" && Array.isArray(n.blueprint?.pinned_snapshot?.steps) && n.blueprint.pinned_snapshot.steps.length > 0
    );
    if (state.expandBlueprintsInProjection === false) {
      return { nodes: srcNodes, edges: srcEdges, expandedCount: 0, hasBlueprints, hasExpandable };
    }

    const outNodes = [];
    const outEdges = [];
    const entryMap = new Map();
    const exitMap = new Map();
    let expandedCount = 0;

    for (const n of srcNodes) {
      const bp = n?.blueprint || {};
      const snap = bp.pinned_snapshot || {};
      const steps = Array.isArray(snap.steps) ? snap.steps : [];
      if (n?.kind !== "blueprint" || !steps.length) {
        outNodes.push(n);
        if (n?.id) {
          entryMap.set(n.id, [n.id]);
          exitMap.set(n.id, [n.id]);
        }
        continue;
      }

      expandedCount += 1;
      const reps = Math.max(1, Math.min(50, Math.trunc(Number(bp.repetitions || 1)) || 1));
      const roleBindings = bp.role_bindings || {};
      const exposedParams = Array.isArray(snap.exposed_params) ? snap.exposed_params : [];
      const paramMap = {};
      for (const p of exposedParams) {
        if (p?.name && p.default !== undefined && p.default !== null) {
          paramMap[p.name] = p.default;
        }
      }
      const paramOverrides = bp.param_values || {};
      for (const [k, v] of Object.entries(paramOverrides)) {
        if (v !== undefined && v !== null && String(v) !== "") {
          paramMap[k] = v;
        }
      }

      const bindingsByStep = new Map();
      for (const p of exposedParams) {
        if (!p?.name || !Array.isArray(p.bindings)) continue;
        for (const b of p.bindings) {
          if (!b?.step_id || b.target !== "inputs" || !b.field) continue;
          if (!bindingsByStep.has(b.step_id)) bindingsByStep.set(b.step_id, []);
          bindingsByStep.get(b.step_id).push({ name: p.name, field: b.field });
        }
      }

      const substBpTokens = (val) => {
        if (typeof val !== "string") return val;
        return val.replace(/\{\{bp_in\.([a-zA-Z0-9_.-]+)\}\}/g, (match, name) =>
          Object.prototype.hasOwnProperty.call(paramMap, name) ? String(paramMap[name]) : match
        );
      };

      const stepIdSet = new Set(steps.map((st) => st?.id).filter(Boolean));
      const rawSnapEdges = Array.isArray(snap.edges)
        ? snap.edges.filter((se) => se?.from && se?.to && stepIdSet.has(se.from) && stepIdSet.has(se.to))
        : [];
      const parentName = n.label || snap.name || "Blueprint";
      let prevRepExits = [];

      for (let rep = 1; rep <= reps; rep++) {
        const virtIdOf = (stepId) => (reps === 1 ? `${n.id}__${stepId}` : `${n.id}__r${rep}__${stepId}`);

        for (const st of steps) {
          if (!st?.id) continue;
          const vid = virtIdOf(st.id);
          const rawInputs = st.inputs && typeof st.inputs === "object" ? st.inputs : {};
          const resolvedInputs = {};
          for (const [ik, iv] of Object.entries(rawInputs)) {
            resolvedInputs[ik] = substBpTokens(iv);
          }
          for (const b of (bindingsByStep.get(st.id) || [])) {
            if (!Object.prototype.hasOwnProperty.call(paramMap, b.name)) continue;
            resolvedInputs[b.field] = String(paramMap[b.name]);
          }
          const devId = st.role_id ? (roleBindings[st.role_id] || "") : (st.device_id || "");
          const tgtDevId = st.target_role_id ? (roleBindings[st.target_role_id] || "") : (st.target_device_id || "");
          const child = {
            ...st,
            id: vid,
            kind: st.kind || "action",
            device_id: devId,
            target_device_id: tgtDevId,
            inputs: resolvedInputs,
            label: reps > 1 ? `${st.label || st.action_id || st.id} (r${rep})` : (st.label || st.action_id || st.id),
            x: Number(n.x || 0) + Number(st.x || 0) + (rep - 1) * 10000,
            y: Number(n.y || 0) + Number(st.y || 0),
            _bpParentId: n.id,
            _bpParentName: parentName,
            _bpStepId: st.id,
            _bpRep: rep,
            _bpReps: reps,
            _isBlueprintStep: true,
            _bpRoleId: st.role_id || "",
          };
          delete child.blueprint;
          outNodes.push(child);
        }

        const hasIn = new Set();
        const hasOut = new Set();
        if (rawSnapEdges.length > 0) {
          for (const se of rawSnapEdges) {
            outEdges.push({
              id: `${n.id}__r${rep}__${se.id || `${se.from}_${se.to}`}`,
              from: virtIdOf(se.from),
              to: virtIdOf(se.to),
              condition: se.condition || "always",
              _isBlueprintEdge: true,
            });
            hasOut.add(se.from);
            hasIn.add(se.to);
          }
        } else if (steps.length > 1) {
          for (let i = 0; i < steps.length - 1; i++) {
            const fromStep = steps[i];
            const toStep = steps[i + 1];
            if (!fromStep?.id || !toStep?.id) continue;
            outEdges.push({
              id: `${n.id}__r${rep}__seq_${i}`,
              from: virtIdOf(fromStep.id),
              to: virtIdOf(toStep.id),
              condition: "always",
              _isBlueprintEdge: true,
            });
            hasOut.add(fromStep.id);
            hasIn.add(toStep.id);
          }
        }

        let repEntries = steps.filter((st) => st?.id && !hasIn.has(st.id)).map((st) => virtIdOf(st.id));
        let repExits = steps.filter((st) => st?.id && !hasOut.has(st.id)).map((st) => virtIdOf(st.id));
        if (!repEntries.length && steps[0]?.id) repEntries = [virtIdOf(steps[0].id)];
        if (!repExits.length && steps[steps.length - 1]?.id) repExits = [virtIdOf(steps[steps.length - 1].id)];

        if (rep === 1) {
          entryMap.set(n.id, repEntries);
        } else {
          for (const pf of prevRepExits) {
            for (const nt of repEntries) {
              if (pf === nt) continue;
              outEdges.push({
                id: `${n.id}__r${rep - 1}_to_r${rep}__${pf}__${nt}`,
                from: pf,
                to: nt,
                condition: "always",
                _isBlueprintEdge: true,
              });
            }
          }
        }
        prevRepExits = repExits;
        if (rep === reps) {
          exitMap.set(n.id, repExits);
        }
      }
    }

    for (const e of srcEdges) {
      if (!e?.from || !e?.to) continue;
      const fromTargets = exitMap.get(e.from) || [e.from];
      const toTargets = entryMap.get(e.to) || [e.to];
      for (const f of fromTargets) {
        for (const t of toTargets) {
          if (f === t) continue;
          outEdges.push({
            ...e,
            id: fromTargets.length === 1 && toTargets.length === 1 ? e.id : `${e.id || "e"}__${f}__${t}`,
            from: f,
            to: t,
          });
        }
      }
    }

    return { nodes: outNodes, edges: outEdges, expandedCount, hasBlueprints, hasExpandable };
  }

  function renderPlanProjection() {
    const panel = $("#plan-projection");
    const nodes = state.scenario.nodes || [];
    const edges = state.scenario.edges || [];
    const proj = expandBlueprintsForProjection(nodes, edges);
    const projNodes = proj.nodes;
    const projEdges = proj.edges;
    const bpExpanded = state.expandBlueprintsInProjection !== false;
    const roster = state.devices || [];
    const devices = new Map(roster.map(phone => [phone.id, phone]));
    const labels = new Map(roster.map(phone => {
      const role = assignedLaneRole(state.scenario, phone.id);
      return [phone.id, (role ? role.label + " · " : "") + phoneDisplayName(phone, roster)];
    }));
    const shortLabels = new Map(roster.map(phone => {
      const role = assignedLaneRole(state.scenario, phone.id);
      const full = phoneDisplayName(phone, roster);
      return [phone.id, role ? role.label : (full.length > 22 ? full.slice(0, 21) + "…" : full)];
    }));
    const ids = [...new Set(projNodes.flatMap(projectionPhones))];
    const spectrumIds = orderedSpectrumDeviceIds(ids);
    const colorOfPhone = (id) => resolvePhoneColor(id, spectrumIds, "#64748b");
    if (planProjection === "lanes" && ids.length < 2) {
      planProjection = "";
      projectionChoice = "";
    }
    if (ids.length >= 2 && projectionChoice === null && !phoneDefaultUsed &&
        !state.activeRun && !state.activeConfigNodeId) {
      planProjection = "lanes";
      phoneDefaultUsed = true;
    }
    for (const button of $$(".ic-view-switch [data-plan-view]")) {
      button.setAttribute("aria-pressed", String(button.dataset.planView === planProjection));
      if (button.dataset.planView === "lanes") {
        button.setAttribute("aria-disabled", String(ids.length < 2));
        button.title = ids.length < 2 ? "Assign steps to two phones to see their lanes" : "See sequential multi-phone timeline";
      }
    }
    panel.hidden = !planProjection;
    panel.dataset.view = planProjection;
    syncBoardToolsForView(planProjection);
    const lanes = planProjection === "lanes";
    if (!lanes || !ids.includes(state.phoneLanePlacement) || !devices.has(state.phoneLanePlacement)) {
      state.phoneLanePlacement = "";
      state.phoneLaneChainFrom = "";
    }
    const chainNode = state.phoneLaneChainFrom ? nodes.find((n) => n.id === state.phoneLaneChainFrom) : null;
    const showExecOnProjection = Boolean(state.activeRun && !isRunHistoricalAgainstCanvas(state.activeRun));
    const seq = computePlanSequence(projNodes, projEdges, showExecOnProjection ? state.activeRun : null, projectionPhones);
    const orderedIds = [];
    for (const n of seq.orderedNodes) {
      for (const pid of projectionPhones(n)) {
        if (!orderedIds.includes(pid)) orderedIds.push(pid);
      }
    }
    for (const pid of ids) {
      if (!orderedIds.includes(pid)) orderedIds.push(pid);
    }
    const chainStage = chainNode ? (seq.byNode[chainNode.id]?.stageNumber || 1) : 0;
    $("#phone-lane-placement").hidden = !state.phoneLanePlacement;
    $("#phone-lane-placement-text").textContent = state.phoneLanePlacement
      ? (chainNode
          ? `Next step goes to ${labels.get(state.phoneLanePlacement)} after S${chainStage} · ${chainNode.label}. Choose an action or blueprint.`
          : `Next step goes to ${labels.get(state.phoneLanePlacement)}. Choose an action or blueprint.`)
      : "";
    $("#canvas-stage").inert = Boolean(planProjection);
    const viewport = $("#canvas-viewport");
    viewport.classList.toggle("ic-projecting", Boolean(planProjection));
    // Every board block is a node. Links and group labels only render around existing nodes.
    const emptyBoard = Boolean(state.config && !planProjection && !state.activeRun && !nodes.length);
    $("#board-caption").hidden = !emptyBoard;
    if (emptyBoard) viewport.setAttribute("aria-describedby", "board-caption");
    else viewport.removeAttribute("aria-describedby");
    if (panel.hidden) { projectionSignature = ""; return; }
    const nodeExecSig = nodes.map(n => {
      if (showExecOnProjection) {
        if (n.kind === "blueprint") {
          return [n.id, projectionRunEntries(n).map(([k, v]) => [k, runNodeSignature(v)])];
        }
        return [n.id, runNodeSignature(state.activeRun?.nodes?.[n.id] || null)];
      }
      const prefix = `${n.id}__`;
      const testHits = (state.activeTest?.step_results || []).filter(r =>
        n.kind === "blueprint" ? (r.node_id === n.id || String(r.node_id || "").startsWith(prefix)) : r.node_id === n.id
      );
      return [n.id, testHits.map(r => [r.node_id, r.status || "", r.observation || ""])];
    });
    const signature = JSON.stringify([
      planProjection,
      showExecOnProjection,
      state.activeRun?.id || "",
      state.activeRun?.state || "",
      state.activeTest?.id || "",
      state.activeTest?.status || "",
      nodes.map(n => [n.id, n.label, n.kind, n.app_id || "", n.inputs?.application || "", n.inputs?.url || "", n.inputs?.message || "", n.timing?.delay_before_ms || 0, n.repeat?.count || 1, n.repeat?.delay_ms || 0, n.x, n.y, projectionPhones(n), n.kind === "blueprint" ? [n.blueprint?.repetitions || 1, n.blueprint?.param_values || {}, n.blueprint?.pinned_snapshot?.content_hash || n.blueprint?.pinned_snapshot?.steps?.length || 0] : null]),
      nodeExecSig,
      edges,
      [...labels],
      state.scenario.phone_roles || [],
      roster.map(d => [d.id, colorOfPhone(d.id), recordedPhoneStatus(d)]),
      spectrumIds,
      state.phoneLanePlacement,
      state.phoneLaneChainFrom,
      Boolean(state.timelineRippleMode),
      state.scenario.track_controls || {},
      bpExpanded,
    ]);
    if (signature === projectionSignature) return;
    projectionSignature = signature;
    $("#plan-projection-title").textContent = lanes ? "Phone lanes" : "Step stack";
    $("#plan-projection-note").textContent = lanes
      ? "Sequential multi-phone timeline: columns are execution stages (same column runs in parallel; next column runs after). Use + Next to chain turns across phones."
      : "Inherited execution order grouped by stage. Cards in the same stage may run concurrently on different phones.";

    const predSummaryText = (n, laneId) => {
      const meta = seq.byNode[n.id];
      const preds = meta?.predecessors || [];
      if (!preds.length) return "";
      const parts = preds.map((p) => {
        const pPhone = p.fromPhones?.[0] || "";
        const pName = pPhone ? (shortLabels.get(pPhone) || labels.get(pPhone) || "Phone") : "Unassigned";
        const cond = p.condition && p.condition !== "always" ? ` (${p.condition === "on_success" ? "if returned" : "if failed"})` : "";
        return pPhone && laneId && pPhone === laneId
          ? `S${p.fromStage}${cond}`
          : `S${p.fromStage} · ${pName}${cond}`;
      });
      return `↳ After ${parts.join(", ")}`;
    };

    const renderCardHtml = (n, laneId, { showChainBar = false, isTimeline = false, isUnassigned = false } = {}) => {
      const meta = seq.byNode[n.id] || { stageNumber: 1, perPhoneStep: {}, globalOrder: 1 };
      const other = Boolean(laneId && laneId === n.target_device_id);
      const nodePhones = projectionPhones(n);
      const primaryPhoneId = laneId || nodePhones[0] || "";
      const nodeRole = other
        ? ((state.scenario.phone_roles || []).find((r) => r.role_id === n.target_device_role_id)
          || (laneId ? assignedLaneRole(state.scenario, laneId) : null))
        : ((state.scenario.phone_roles || []).find((r) => r.role_id === n.device_role_id)
          || (primaryPhoneId ? assignedLaneRole(state.scenario, primaryPhoneId) : null));
      const roleColor = nodeRole ? roleColorFor(nodeRole.role_id, state.scenario.phone_roles) : "";
      const phoneColor = roleColor || (primaryPhoneId ? colorOfPhone(primaryPhoneId) : "#94a3b8");
      const phones = nodePhones.map(id => labels.get(id) || formatUnassignedLaneLabel(id));
      const device = other ? "Receiving phone · observation not established" : phones.join(" · ") || "No phone assigned";
      const manual = manualActivity(n);
      const manualApp = String(n.inputs?.application || "").trim();
      const app = manual ? (manualApp ? "Manual · " + manualApp : "Manual activity") : n.app_id && state.apps[n.app_id] ? inventoryAppName(state.apps[n.app_id]) : "";
      const appColor = appColorFor(n.app_id || n.inputs?.application || "", state.apps);
      const payload = compactNodePayload(n);
      const tc = nodeTrackFlags(n);
      const trackCls = `${tc.locked ? " is-track-locked" : ""}${tc.muted ? " is-track-muted" : ""}`;
      const delayHtml = isTimeline ? "" : delayPillHtml(n);
      const phoneStepNum = primaryPhoneId && meta.perPhoneStep?.[primaryPhoneId];
      const isBpStep = Boolean(n._isBlueprintStep);
      const shortBpName = isBpStep
        ? (n._bpParentName.length > 18 ? `${n._bpParentName.slice(0, 17)}…` : n._bpParentName)
        : "";
      const bpStepPillHtml = isBpStep
        ? `<span class="ic-bp-step-pill" title="Step inside blueprint '${esc(n._bpParentName)}'" style="display:inline-flex;align-items:center;padding:1px 6px;border-radius:var(--puma-radius-badge, 4px);font-size:10px;font-weight:600;letter-spacing:.01em;background:var(--ic-surface-subtle, var(--ic-surface-muted));color:var(--ic-text-secondary, var(--ic-text));border:1px solid var(--ic-border);max-width:130px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">BP · ${esc(shortBpName)}</span>`
        : "";
      const roleChipHtml = nodeRole
        ? `<span class="ic-role-chip" data-role-id="${esc(nodeRole.role_id)}" style="display:inline-flex;align-items:center;padding:1px 6px;border-radius:var(--puma-radius-badge, 4px);font-size:10px;font-weight:700;color:${esc(roleColor)};border:1px solid ${esc(roleColor)};background:color-mix(in srgb,${esc(roleColor)} 10%,transparent);">${esc(nodeRole.label)}</span>`
        : "";
      const badgesHtml = `<span class="ic-projection-badges">` +
        `<span class="ic-stage-pill" title="Planned execution stage ${meta.stageNumber}">S${meta.stageNumber}</span>` +
        (phoneStepNum ? `<span class="ic-phone-step-num" title="Step ${phoneStepNum} on this phone">#${phoneStepNum}</span>` : "") +
        roleChipHtml +
        (other ? `<span class="ic-bp-step-pill is-receiving-pill" title="Target/receiving phone — action runs on the sender handset; observation on this phone is not established">Receiving</span>` : "") +
        bpStepPillHtml +
        delayHtml +
        trackBadgesHtml(tc) +
        `</span>`;
      const styleParts = [`--card-phone-color:${phoneColor}`];
      if (appColor) styleParts.push(`--app-color:${esc(appColor)}`);
      if (isUnassigned && !isBpStep) styleParts.push(`cursor:${tc.locked ? "not-allowed" : "grab"}`);
      const cardStyle = ` style="${styleParts.join(";")}"`;
      const exec = renderProjectionExec(n, showExecOnProjection);
      const accentCls = exec.accentCls ? ` ${exec.accentCls}` : "";
      const sliverHtml = exec.isRunning
        ? `<span class="ic-node-run-sliver" aria-hidden="true"><span class="ic-node-run-sliver-bar"></span></span>`
        : "";
      const predText = predSummaryText(n, laneId);
      const dragAttrs = isBpStep
        ? ` draggable="false"`
        : (isTimeline
          ? ` draggable="${tc.locked ? "false" : "true"}" data-timeline-node-id="${esc(n.id)}"`
          : (isUnassigned
            ? ` draggable="${tc.locked ? "false" : "true"}" data-unassigned-drag-id="${esc(n.id)}"`
            : ""));
      const waitMs = Math.max(0, Number(n?.timing?.delay_before_ms || 0) || 0);
      const waitBtnHtml = isTimeline && !isBpStep
        ? `<button type="button" class="ic-delay-pill ic-delay-pill-btn${waitMs > 0 ? "" : " is-zero"}" data-edit-wait="${esc(n.id)}" title="${tc.locked ? "Unlock track to edit wait delay" : "Click to edit wait delay before starting"}">${waitMs > 0 ? `+${esc(formatWaitShort(waitMs))} wait` : "+ wait"}</button>`
        : "";
      const rippleBtnHtml = isTimeline && !isBpStep && !tc.locked && !showExecOnProjection
        ? `<button type="button" class="ic-ripple-del-btn" data-ripple-delete="${esc(n.id)}" title="Ripple delete (stitch prev → next)">Ripple ×</button>`
        : "";
      const cardToolsHtml = (waitBtnHtml || rippleBtnHtml)
        ? `<div class="ic-tl-card-tools">${waitBtnHtml}${rippleBtnHtml}</div>`
        : "";
      const trimHandleHtml = isTimeline && !isBpStep
        ? `<span class="ic-tl-trim-handle" data-retime-wait="${esc(n.id)}" title="${tc.locked ? "Unlock track to adjust wait delay" : "Drag left/right to adjust wait delay before step"}"></span>`
        : "";
      const chainBtns = showChainBar && !isBpStep && !showExecOnProjection && primaryPhoneId && !tc.locked
        ? orderedIds.filter((pid) => devices.has(pid)).slice(0, 3).map((pid) => {
            const isSame = pid === primaryPhoneId;
            const targetLabel = isSame ? "this phone" : (shortLabels.get(pid) || "phone");
            const dotColor = colorOfPhone(pid);
            return `<button type="button" class="ic-chain-btn" data-chain-next-from="${esc(n.id)}" data-chain-next-phone="${esc(pid)}" title="Chain a new step after this one on ${esc(labels.get(pid) || targetLabel)}">` +
              `<span class="ic-chain-dot" style="background:${dotColor}" aria-hidden="true"></span>+ Next on ${esc(targetLabel)}</button>`;
          }).join("")
        : "";
      const chainBarHtml = chainBtns ? `<div class="ic-chain-bar">${chainBtns}</div>` : "";
      const clickNodeId = isBpStep ? n._bpParentId : n.id;
      const cardBtnHtml = `<button class="ic-projection-card${accentCls}${trackCls}${isBpStep ? " is-bp-step-card" : ""}${other ? " is-receiving-card" : ""}" data-projection-node="${esc(clickNodeId)}" data-proj-step-id="${esc(n.id)}" data-projection-lane="${esc(laneId)}"${dragAttrs}${cardStyle}>` +
        `<span class="ic-projection-glyph" aria-hidden="true">${n.kind === "blueprint"
          ? renderIconSlotGrid(n.blueprint?.pinned_snapshot?.icons || ["blueprint"], { compact: true })
          : manual ? "M" : appLogo(n.app_id || n.kind, 20)}</span>` +
        badgesHtml +
        `<strong>${esc(n.label)}</strong>` +
        `<span class="ic-projection-meta"><span class="ic-proj-phone-dot" style="background:${phoneColor}" aria-hidden="true"></span>${esc([app, other ? "Receiving · not confirmed" : (shortLabels.get(laneId) || device)].filter(Boolean).join(" · "))}</span>` +
        (payload ? `<span class="ic-projection-payload">${esc(payload)}</span>` : "") +
        exec.rowHtml +
        sliverHtml +
        `</button>`;
      return `<li>` +
        (isTimeline ? `<div class="ic-tl-card-shell${trackCls}">${trimHandleHtml}${cardBtnHtml}</div>` : cardBtnHtml) +
        cardToolsHtml +
        (predText ? `<span class="ic-projection-link">${esc(predText)}</span>` : "") +
        chainBarHtml +
        `</li>`;
    };

    if (!projNodes.length) {
      $("#plan-projection-content").innerHTML = "<p>No cards on this plan yet.</p>";
      return;
    }

    const bpToggleBarHtml = proj.hasBlueprints && proj.hasExpandable
      ? `<div class="ic-proj-bp-bar" style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin:0 0 8px;padding:6px 10px;border:1px solid var(--ic-border,#e2e8f0);border-radius:8px;background:rgba(99,102,241,0.05);font-size:12px;">` +
        `<span style="color:var(--ic-text-secondary,#475569);">${bpExpanded
          ? `Showing <strong>${proj.expandedCount}</strong> expanded blueprint${proj.expandedCount === 1 ? "" : "s"} across ${seq.stages.length} execution stage${seq.stages.length === 1 ? "" : "s"}. Click any step to configure its blueprint.`
          : `Blueprints are collapsed as single blocks.`}</span>` +
        `<button type="button" id="toggle-proj-bp-expand" class="ic-btn-xs" aria-pressed="${bpExpanded}" style="white-space:nowrap;">${bpExpanded ? "Collapse blueprint steps" : "Expand blueprint steps"}</button>` +
        `</div>`
      : "";

    if (lanes) {
      const stageCount = Math.max(1, seq.stages.length);
      const colTemplate = `minmax(188px, 212px) repeat(${stageCount + 1}, minmax(220px, 1fr))`;
      const edgeLinks = projEdges.map((e) => {
        const fromInfo = seq.byNode[e.from];
        const toInfo = seq.byNode[e.to];
        if (!fromInfo || !toInfo) return null;
        const fromPhone = fromInfo.phones?.[0] || "";
        const toPhone = toInfo.phones?.[0] || "";
        return {
          from: e.from,
          to: e.to,
          color: fromPhone ? colorOfPhone(fromPhone) : "#64748b",
          crossTrack: Boolean(fromPhone && toPhone && fromPhone !== toPhone),
        };
      }).filter(Boolean);

      const rulerHtml = `<div class="ic-timeline-ruler" style="grid-template-columns:${colTemplate}">` +
        `<div class="ic-timeline-corner">` +
          `<span>Tracks</span>` +
          `<button type="button" id="timeline-ripple-toggle" class="ic-ripple-toggle" data-ripple-toggle aria-pressed="${Boolean(state.timelineRippleMode)}" title="When active, Delete/Backspace ripple-deletes selected steps (stitch prev → next)">Ripple</button>` +
        `</div>` +
        seq.stages.map((st) => {
          const playhead = st.index === seq.activeStageIndex;
          const parTxt = st.isParallel ? " · parallel" : "";
          return `<div class="ic-timeline-stage-head${playhead ? " is-playhead" : ""}" data-stage-head="${st.index}">` +
            `<span>Stage ${st.number}${st.inCycle ? " (loop)" : ""}</span>` +
            `<small>${playhead ? "Running now" : `${st.nodes.length} step${st.nodes.length === 1 ? "" : "s"}${parTxt}`}</small></div>`;
        }).join("") +
        `<div class="ic-timeline-stage-head is-add-stage"><span>+ Next stage</span><small>Drop to chain</small></div>` +
        `</div>`;

      const tracksHtml = orderedIds.map((id, laneIdx) => {
        const phone = devices.get(id);
        const laneLetter = String.fromCharCode(65 + (laneIdx % 26));
        const laneRole = assignedLaneRole(state.scenario, id);
        const fullLabel = labels.get(id) || (laneRole?.label || formatUnassignedLaneLabel(id));
        const name = phone ? laneDeviceDisplayName(phone, roster) : (laneRole?.label || formatUnassignedLaneLabel(id));
        const laneRoleColor = laneRole ? roleColorFor(laneRole.role_id, state.scenario.phone_roles) : "";
        const color = laneRoleColor || colorOfPhone(id);
        const laneRoleChip = laneRole
          ? `<span class="ic-role-chip" data-role-id="${esc(laneRole.role_id)}" style="display:inline-flex;align-items:center;padding:1px 6px;border-radius:var(--puma-radius-badge, 4px);font-size:10px;font-weight:700;color:${esc(laneRoleColor)};border:1px solid ${esc(laneRoleColor)};background:color-mix(in srgb,${esc(laneRoleColor)} 10%,transparent);">${esc(laneRole.label)}</span>`
          : "";
        const laneFrameHtml = renderLaneDeviceFrameHtml({
          devId: id,
          linkDeviceId: phone?.id ? String(phone.id) : "",
          alias: name,
          fullTitle: fullLabel,
          letter: laneLetter,
          color,
          dev: phone,
          role: laneRole,
          badgeCls: "ic-phone-lane-badge",
          aliasCls: "ic-phone-lane-alias",
          linkCls: "ic-phone-lane-device-link",
          roleChipHtml: laneRoleChip,
          useHeading: true,
        });
        const tc = getTrackControl(id);
        const trackStateCls = `${tc.locked ? " is-track-locked" : ""}${tc.muted ? " is-track-muted" : ""}`;
        const cells = [];
        for (let sIdx = 0; sIdx < stageCount; sIdx++) {
          const cellNodes = (seq.stages[sIdx]?.nodes || []).filter((n) => projectionPhones(n).includes(id));
          const isPlayhead = sIdx === seq.activeStageIndex;
          cells.push(
            `<div class="ic-timeline-cell${isPlayhead ? " is-playhead" : ""}" data-phone-lane="${esc(id)}" data-stage-col="${sIdx}">` +
              (cellNodes.length
                ? `<ol>${cellNodes.map((n) => renderCardHtml(n, id, { showChainBar: true, isTimeline: true })).join("")}</ol>`
                : `<div class="ic-timeline-cell-empty" aria-hidden="true"></div>`) +
            `</div>`
          );
        }
        cells.push(
          `<div class="ic-timeline-cell is-next-slot" data-phone-lane="${esc(id)}" data-stage-col="${stageCount}">` +
            (phone ? `<div class="ic-phone-lane-drop" aria-hidden="true">${tc.locked ? "Track locked" : "Drop here to chain next"}</div>` : "") +
          `</div>`
        );
        const trackCtrlsHtml = `<div class="ic-tl-track-ctrls" role="group" aria-label="Track controls for ${esc(name)}">` +
          `<button type="button" class="ic-tl-track-ctrl ic-tl-lock-btn" data-lane-lock="${esc(id)}" aria-pressed="${Boolean(tc.locked)}" title="${tc.locked ? "Unlock phone track" : "Lock phone track (prevent edits/moves)"}" aria-label="${tc.locked ? "Unlock" : "Lock"} ${esc(name)} track">${lockIconSvg(tc.locked)}</button>` +
          `<button type="button" class="ic-tl-track-ctrl ic-tl-mute-btn" data-lane-mute="${esc(id)}" aria-pressed="${Boolean(tc.muted)}" title="${tc.muted ? "Unmute phone track" : "Mute phone track (mark skipped)"}" aria-label="${tc.muted ? "Unmute" : "Mute"} ${esc(name)} track">M</button>` +
        `</div>`;
        return `<section class="ic-phone-lane ic-timeline-track${trackStateCls}"${phone ? ` data-phone-lane="${esc(id)}"` : ""} style="--lane-device-color:${esc(color)};grid-template-columns:${colTemplate}">` +
          `<div class="ic-phone-lane-head">` +
            laneFrameHtml +
            `<span class="ic-muted ic-phone-lane-saved-status">${esc(recordedPhoneStatus(phone))}</span>` +
            (tc.muted ? `<span class="ic-muted-track-pill" title="Track is muted, skipped">Muted (skipped)</span>` : "") +
            `<div class="ic-phone-lane-actions">` +
              (phone
                ? `<button type="button" class="ic-btn-xs ic-lane-add" data-add-lane-step="${esc(id)}" aria-label="Add step to ${esc(name)}" aria-pressed="${state.phoneLanePlacement === id}">Add step</button>`
                : `<span class="ic-muted">Phone no longer registered</span>`) +
              trackCtrlsHtml +
            `</div>` +
          `</div>` +
          cells.join("") +
        `</section>`;
      }).join("");

      const unassigned = projNodes.filter((n) => !projectionPhones(n).length);
      const unassignedHtml = unassigned.length
        ? `<section class="ic-stage-group ic-unassigned-lane" data-unassigned-lane="1"><h3>Not assigned</h3><ol>${unassigned.map((n) => renderCardHtml(n, "", { showChainBar: false, isUnassigned: true })).join("")}</ol></section>`
        : "";

      const prevPanelScrollTop = panel.scrollTop;
      const prevTimelineScroll = panel.querySelector(".ic-timeline-scroll");
      const prevTimelineScrollLeft = prevTimelineScroll ? prevTimelineScroll.scrollLeft : 0;

      $("#plan-projection-content").innerHTML =
        bpToggleBarHtml +
        `<div class="ic-timeline-scroll"><div class="ic-timeline-board">` +
          `<svg class="ic-timeline-links" aria-hidden="true" data-edges="${esc(JSON.stringify(edgeLinks))}"></svg>` +
          rulerHtml +
          tracksHtml +
        `</div></div>` +
        unassignedHtml;
      const restoreScroll = () => {
        const nextScroll = panel.querySelector(".ic-timeline-scroll");
        if (nextScroll && prevTimelineScrollLeft > 0) {
          nextScroll.scrollLeft = prevTimelineScrollLeft;
        }
        if (prevPanelScrollTop > 0) {
          panel.scrollTop = prevPanelScrollTop;
        }
      };
      restoreScroll();
      if (typeof requestAnimationFrame === "function") {
        requestAnimationFrame(() => {
          restoreScroll();
          drawTimelineConnectors();
        });
      } else {
        drawTimelineConnectors();
      }
      return;
    }

    // Step Stack: grouped cleanly by inherited execution stage.
    const prevPanelScrollTop = panel.scrollTop;
    $("#plan-projection-content").innerHTML = bpToggleBarHtml + seq.stages.map((st) => {
      const playhead = st.index === seq.activeStageIndex;
      const metaLabel = st.inCycle
        ? "Dependency loop"
        : playhead
          ? "Running now"
          : (st.isParallel ? "Runs in parallel on different phones" : "Sequential step");
      return `<section class="ic-stage-group${playhead ? " is-playhead" : ""}">` +
        `<h3 class="ic-stage-group-head"><span class="ic-stage-pill">Stage ${st.number}</span><span class="ic-muted">${esc(metaLabel)}</span></h3>` +
        `<ol>${st.nodes.map((n) => renderCardHtml(n, "", { showChainBar: false })).join("")}</ol>` +
        `</section>`;
    }).join("");
    if (prevPanelScrollTop > 0) {
      panel.scrollTop = prevPanelScrollTop;
    }
  }

  function renderCanvas() {
    renderPlanProjection();
    const focused = document.activeElement;
    const roleButton = focused?.closest("button[data-assign-blueprint-role]");
    const focusId = focused?.matches(".ic-node") ? focused.dataset.nodeId :
      roleButton?.closest(".ic-node")?.dataset.nodeId || "";
    const focusRole = roleButton?.dataset.assignBlueprintRole || "";
    $("#logs-btn").hidden = !!state.activeRun || !(state.lastValidation?.latest_execution?.id || state.activeRunId || state.lastRunId);
    const inExecMode = Boolean(state.activeRun);
    $("#app")?.classList.toggle("ic-mode-execution", inExecMode);
    const vp = $("#canvas-viewport");
    vp?.classList.toggle("ic-mode-execution", inExecMode);

    applyCamera();
    $("#fit-btn").disabled = !state.scenario.nodes.length;
    $("#clear-btn").setAttribute("aria-disabled", String(!state.scenario.nodes.length));
    $("#edit-selected-node").disabled = state.selectedNodes.size !== 1;
    const undoBtn = $("#undo-btn");
    if (undoBtn) undoBtn.disabled = !(state.undoStack?.length > 0);
    const redoBtn = $("#redo-btn");
    if (redoBtn) redoBtn.disabled = !(state.redoStack?.length > 0);
    const dupBtn = $("#dup-btn");
    if (dupBtn) dupBtn.disabled = !(state.selectedNodes?.size > 0);
    $("#scenario-name").value = state.scenario.name;
    const roles = new Set(state.scenario.nodes.flatMap(projectionPhones)).size;
    const boxes = state.scenario.nodes;
    const blueprints = boxes.filter(node => node.kind === "blueprint");
    const standalone = boxes.filter(node => node.kind === "action").length;
    const actions = standalone + blueprints.reduce((total, node) => total + blueprintActionCount(node.blueprint).actions, 0);
    const other = boxes.length - blueprints.length - standalone;
    $("#plan-caption").textContent = boxes.length ? [
      blueprints.length ? `${blueprints.length} blueprint${blueprints.length === 1 ? "" : "s"}` : "",
      `${actions} action${actions === 1 ? "" : "s"}`,
      other ? `${other} other block${other === 1 ? "" : "s"}` : "",
      roles ? `${roles} phone${roles === 1 ? "" : "s"} assigned` : "No phone assigned",
    ].filter(Boolean).join(" · ") : "New plan";
    syncDirtyIndicator();

    const density = effectiveNodeDensity();
    for (const btn of $$("#density-control [data-density]")) {
      const on = btn.dataset.density === state.nodeDensity;
      btn.classList.toggle("ic-seg-active", on);
      btn.setAttribute("aria-pressed", String(on));
    }

    const hasBlueprints = state.scenario.nodes.some((n) => n.kind === "blueprint");
    const expAllBtn = $("#expand-all-bp-btn");
    if (expAllBtn) {
      expAllBtn.hidden = !hasBlueprints;
      const anyCollapsed = state.scenario.nodes.some((n) => n.kind === "blueprint" && !n.blueprint?.expanded);
      expAllBtn.textContent = anyCollapsed ? "Show all blueprint steps" : "Hide all blueprint steps";
    }

    // Render Nodes
    const nodeLayer = $("#node-layer");
    const showExecOnCanvas = Boolean(state.activeRun && !isRunHistoricalAgainstCanvas(state.activeRun));
    const canvasSeq = computePlanSequence(state.scenario.nodes, state.scenario.edges, showExecOnCanvas ? state.activeRun : null, projectionPhones);
    const versions = state.config?.preview ? [] : (state.lastValidation?.layers?.operational?.saved_app_versions || []);
    const versionKey = (did, app) => JSON.stringify([did, app]);
    const versionByTarget = new Map(versions.map(row => [versionKey(row.device_id, row.app_id), row]));
    const versionFor = (did, app) => versionByTarget.get(versionKey(did, app));
    const spectrumIds = orderedSpectrumDeviceIds(state.scenario.nodes.flatMap(projectionPhones));
    const connectedInIds = new Set((state.scenario.edges || []).map((e) => e.to));
    const connectedOutIds = new Set((state.scenario.edges || []).map((e) => e.from));
    const minimapFailedIds = new Set();
    const minimapPassedIds = new Set();
    const wantedLongRuns = new Map();
    const existingNodeEls = new Map();
    let hasMountedLongRunFloat = false;
    for (const el of $$(".ic-node[data-node-id]", nodeLayer)) {
      existingNodeEls.set(el.dataset.nodeId, el);
      if (el.querySelector?.(".ic-long-run-float[data-long-run-key]")) {
        hasMountedLongRunFloat = true;
      }
    }
    const nextNodesHtml = state.scenario.nodes.map((n) => {
      const dev = deviceById(n.device_id);
      const app = state.apps[n.app_id];
      const appLabel = app ? app.name : (n.kind === "action" ? n.app_id : n.kind.toUpperCase());
      const planRole = (state.scenario.phone_roles || []).find(r => r.role_id === n.device_role_id);
      const roleColor = planRole ? roleColorFor(planRole.role_id, state.scenario.phone_roles) : "";
      const phoneLabel = (planRole ? planRole.label+" · " : "") + (dev ? phoneDisplayName(dev, state.devices) : "No phone");
      const devColor = roleColor || (dev ? resolvePhoneColor(dev.id, spectrumIds, dev.color || "#cbd5e1") : "#cbd5e1");
      const rolePillStyle = roleColor
        ? ` style="border-color:${esc(roleColor)};background:color-mix(in srgb,${esc(roleColor)} 10%,transparent);"`
        : "";
      const selCls = state.selectedNodes.has(n.id) ? " ic-selected" : "";
      const snapTarget = readSnapTarget();
      const snapCls = snapTarget?.nodeId === n.id ? (snapTarget.blocked ? " ic-snap-blocked" : " ic-snap-ready") : "";
      const runNode = showExecOnCanvas ? (state.activeRun?.nodes?.[n.id] || null) : null;
      const testStepRes = (state.activeTest?.step_results || []).find((r) => r.node_id === n.id);
      const issues = state.nodeIssues?.[n.id] || [];
      const incompleteCls = issues.length ? " ic-node-incomplete" : "";
      const stInfo = state.lastValidation?.node_states?.[n.id];
      const stageNumber = canvasSeq.byNode[n.id]?.stageNumber || 0;
      const stagePillHtml = stageNumber > 0
        ? `<span class="ic-node-stage-pill" title="Planned execution stage ${stageNumber}">S${stageNumber}</span>`
        : "";
      if (n.kind === "blueprint") {
        return renderBlueprintCanvasNode(n, { selCls, snapCls, incompleteCls, stInfo, versionFor, density, showExecOnCanvas, stageNumber, spectrumIds, wantedLongRuns, connectedInIds, connectedOutIds, minimapFailedIds, minimapPassedIds });
      }
      const densityCls = density === "technical" ? " ic-node-technical" : (density === "detailed" ? " ic-node-detailed" : " ic-node-compact");
      const appColor = appColorFor(n.app_id || n.inputs?.application || "", state.apps);
      const appColorStyle = appColor ? `;--app-color:${esc(appColor)};` : "";
      const opNoteBadge = renderOperatorNoteBadge(n);
      const tc = nodeTrackFlags(n);
      const trackCls = `${tc.locked ? " is-track-locked" : ""}${tc.muted ? " is-track-muted" : ""}`;
      const trackBadgeHtml = trackBadgesHtml(tc);
      if (manualActivity(n)) {
        const guidance = n.inputs?.instruction;
        const manualApp = String(n.inputs?.application || "").trim();
        const isPlannedCheckpoint = n.kind === "manual_checkpoint" || n.app_id === "manual_checkpoint";
        const manualBadgeLabel = isPlannedCheckpoint ? "Planned checkpoint" : "Manual activity";
        const manualMetaLabel = manualApp ? `${manualBadgeLabel} · ${manualApp}` : manualBadgeLabel;
        const manualRunBadge = runNode && runNode.state === "awaiting_intervention"
          ? `<span class="ic-badge-pill ic-st-intervention" data-node-kind-badge="manual_intervention" style="border-radius:var(--puma-radius-badge, 4px);">Manual intervention</span>`
          : (isPlannedCheckpoint
            ? `<span class="ic-badge-pill" data-node-kind-badge="planned_checkpoint" style="border-radius:var(--puma-radius-badge, 4px);">Planned checkpoint</span>`
            : "");
        return `<div class="ic-node ic-node-manual${densityCls}${selCls}${snapCls}${trackCls}" tabindex="0"
          data-node-id="${esc(n.id)}" style="left:${n.x}px;top:${n.y}px;--dev-color:${esc(devColor)}${appColorStyle}">` +
          `<div class="ic-port ic-port-in" data-port="in" data-node="${esc(n.id)}" title="Connect in"></div>` +
          `<div class="ic-node-head">${stagePillHtml}<div class="ic-node-title">${esc(n.label)}</div>${manualRunBadge}</div>` +
          `<div class="ic-node-meta"><span>${esc(manualMetaLabel)}</span><button type="button" class="ic-node-phone ic-node-phone-picker" data-quick-device="${esc(n.id)}"${roleColor ? ` data-role-color="${esc(roleColor)}"` : ""}${rolePillStyle} aria-haspopup="menu" title="${esc(phoneLabel)} · Click to select phone"><span class="ic-dot" style="background-color:${esc(devColor)}"></span><span class="ic-node-phone-label">${esc(dev || planRole ? phoneLabel : "Select phone")}</span><span class="ic-node-phone-caret" aria-hidden="true">▾</span></button></div>` +
          (density === "compact" ? "" : `<p class="ic-manual-card-note">${esc(guidance || "Open to add instructions.")}</p>`) +
          trackBadgeHtml +
          opNoteBadge +
          `<div class="ic-port ic-port-out" data-port="out" data-node="${esc(n.id)}" title="Drag to connect next"></div></div>`;
      }
      const version = dev && versionFor(n.device_id, n.app_id);
      const versionHtml = version ? renderCompactVersionBadge(version, { target: [appLabel, phoneLabel].filter(Boolean).join(" · ") }) : "";
      const summaryHtml = renderInstructionSummaryHtml(n, density);
      const techHtml = density === "technical" ? renderTechnicalMetaHtml(n, app, runNode, stInfo) : "";
      let statusHtml = "";
      let execAccentCls = "";
      let longRunFloatHtml = "";
      if (runNode && (runNode.state !== "pending" || state.activeRun)) {
        const ex = deriveExecNodeBadge(runNode);
        execAccentCls = ` ${ex.accentCls}`;
        if (!runNode.recovery_label && runNode.state === "skipped") execAccentCls += " ic-exec-skipped";
        else if (!runNode.recovery_label && runNode.state === "cancelled") execAccentCls += " ic-exec-cancelled";
        const revDotHtml = ex.needsConfirmDot
          ? `<span class="ic-review-dot" title="Execution returned — awaiting practitioner confirmation; not independently verified"></span>`
          : "";
        let slowChipHtml = "";
        if (ex.liveStartedAt) {
          const nodeTimeout = Number(runNode?.timeout_s ?? n.timing?.timeout_s ?? n.timeout_s ?? state.scenario?.defaults?.timeout_s);
          const suppressed = state.activeRun?.state === "awaiting_intervention"
            || Boolean(state.activeRun?.pending_intervention)
            || runNode?.fast_missing_element === true
            || runNode?.diagnostic_summary?.fast_missing_element === true
            || runNode?.diagnostic_summary?.failure_classification === "fast_missing_element"
            || (runNode?.state && runNode.state !== "running");
          const lr = suppressed
            ? { isLong: false, isCritical: false }
            : evaluateLongRunningState(ex.liveStartedAt, Date.now(), Number.isFinite(nodeTimeout) && nodeTimeout > 0 ? nodeTimeout : null);
          if (lr.isLong) {
            execAccentCls += lr.isCritical ? " ic-exec-long-running ic-exec-long-critical" : " ic-exec-long-running";
            const promptKey = `${state.activeRun?.id || "run"}:${n.id}:${ex.liveStartedAt}`;
            slowChipHtml = `<button type="button" class="ic-long-run-chip" data-long-run-reopen="${esc(promptKey)}" title="Taking longer than usual: click to check">? Slow</button>`;
            if (!isLongRunPromptDismissed(promptKey)) {
              wantedLongRuns.set(n.id, { nodeId: n.id, promptKey, elapsedText: ex.durationText, isCritical: lr.isCritical });
            }
          }
        }
        const durSpan = ex.durationText
          ? `<span class="ic-node-exec-dur"${ex.liveStartedAt ? ` data-live-started-at="${esc(ex.liveStartedAt)}"` : ""}>${esc(ex.durationText)}</span>`
          : "";
        const rightSideHtml = (slowChipHtml || revDotHtml || durSpan)
          ? `<span class="ic-node-exec-right">${slowChipHtml}${revDotHtml}${durSpan}</span>`
          : "";
        statusHtml = `<div class="ic-node-exec-row">` +
          `<button type="button" class="ic-node-status ic-node-exec-btn ${ex.pillCls}" data-inspect-exec-node="${esc(n.id)}" title="${esc(ex.tooltip)}">${execBadgeIconSvg(ex.key)}${esc(ex.label)}</button>` +
          rightSideHtml +
          `</div>` +
          longRunFloatHtml;
      } else if (testStepRes) {
        const cls = testStepRes.status === "passed" ? "ic-st-tested" : (testStepRes.status === "inconclusive" ? "ic-st-stale" : "ic-st-failed");
        const lbl = testStepRes.status === "inconclusive" ? "Awaiting review" : `test: ${testStepRes.status}`;
        statusHtml = `<div class="ic-node-status ${cls}" title="${esc(testStepRes.observation || "Check result here or in Journal.")}">${esc(lbl)}</div>`;
      } else if (issues.length) {
        const isStateErr = stInfo && ["incompatible", "prerequisite"].includes(stInfo.state_status);
        const fix = state.nodeFixes?.[n.id];
        const cls = isStateErr ? "ic-st-state" : "ic-st-failed";
        const sum = state.lastValidation?.resolved_configs?.[n.id]?.instruction_summary;
        const fldDef = fix?.field ? (app?.actions?.find((a) => a.id === n.action_id)?.fields || []).find((f) => f.name === fix.field) : null;
        const friendlyFixLbl = fldDef?.presentation?.missing_placeholder || "";
        let lbl = fix?.label || (isStateErr ? "Invalid sequence" : "Missing configuration");
        if (!isStateErr && friendlyFixLbl && /^Fill\s+/i.test(lbl)) lbl = friendlyFixLbl;
        if (lbl === "Configure box") lbl = "Configure action";
        const inlineCoversAllMissing = Boolean(
          !isStateErr && density !== "technical" && summaryHtml && sum?.has_missing &&
          fix?.kind === "configure_node" && fix?.field &&
          Array.isArray(sum.missing_fields) && sum.missing_fields.includes(fix.field) &&
          issues.length <= sum.missing_fields.length
        );
        if (!inlineCoversAllMissing) {
          statusHtml = `<button type="button" class="ic-node-status ic-node-fix-btn ${cls}" data-fix-node="${esc(n.id)}" title="${esc(issues.join("; "))} — Click to resolve">${esc(lbl)}</button>`;
        }
      } else if (state.lastValidation?.logical_valid) {
        const execNode = state.lastValidation?.verification_status;
        const nodeLastSt = state.lastValidation?.latest_execution?.node_states?.[n.id] || "";
        const nodeLastRev = state.lastValidation?.latest_execution?.node_review_outcomes?.[n.id] || "";
        const devOnline = dev ? dev.state === "device" : false;
        const opSt = stInfo?.operational_status || "ready";
        const opMsg = (stInfo?.operational_issues || []).join("; ");
        if (execNode === "stale_test") {
          statusHtml = `<div class="ic-node-status ic-st-stale" title="Material change since last run">Stale</div>`;
        } else if (state.lastValidation.latest_execution?.recovery_state === "interrupted") {
          statusHtml = '<div class="ic-node-status ic-st-needs-review" title="Inspect the saved attempts in Run records">Last run interrupted</div>';
        } else if (nodeLastRev === "contradicted") {
          statusHtml = `<div class="ic-node-status ic-st-failed" title="Practitioner review rejected this observed outcome">Review rejected</div>`;
        } else if (nodeLastSt === "failed" || (!nodeLastSt && execNode === "failed")) {
          statusHtml = `<div class="ic-node-status ic-st-failed" title="This activity failed in the latest run — inspect step results or logs">Last run failed</div>`;
        } else if (execNode === "returned_unconfirmed") {
          statusHtml = `<div class="ic-node-status ic-st-returned" title="Runner returned; practitioner confirmation pending">Last run: returned</div>`;
        } else if (execNode === "rejected" || execNode === "contradicted" || execNode === "failed" || execNode === "needs_review") {
          if (nodeLastSt === "passed") {
            statusHtml = `<div class="ic-node-status ic-st-returned" title="This activity returned in the latest run (another step or review requires attention)">Last run: returned</div>`;
          } else if (nodeLastSt === "inconclusive") {
            statusHtml = `<div class="ic-node-status ic-st-needs-review" title="Last run needs review. Check result here or in Journal.">Awaiting review</div>`;
          } else if (nodeLastSt === "skipped" || nodeLastSt === "cancelled") {
            statusHtml = `<div class="ic-node-status ic-st-skipped" title="This activity was not executed in the latest run">Last run: ${esc(nodeLastSt)}</div>`;
          } else if (execNode === "rejected" || execNode === "contradicted") {
            statusHtml = `<div class="ic-node-status ic-st-failed" title="Practitioner review rejected an observed outcome">Review rejected</div>`;
          } else {
            statusHtml = `<div class="ic-node-status ic-st-stale" title="Last run needs review. Check result here or in Journal.">Awaiting review</div>`;
          }
        } else if (execNode === "verified_passed") {
          statusHtml = `<div class="ic-node-status ic-st-verified" title="Physical execution independently verified">Verified</div>`;
        } else if (execNode === "confirmed_passed") {
          statusHtml = `<div class="ic-node-status ic-st-confirmed" title="Practitioner confirmed observed activity">Confirmed</div>`;
        } else if (!dev) {
          statusHtml = `<div class="ic-node-status ic-st-configured">Assign a test phone</div>`;
        } else if (!devOnline || opSt === "offline") {
          statusHtml = `<div class="ic-node-status ic-st-offline" title="${esc(opMsg || "Action configured cleanly, but assigned phone is offline")}">Device offline</div>`;
        } else if (opSt === "missing_app") {
          statusHtml = `<div class="ic-node-status ic-st-state" title="${esc(opMsg)}">Missing app</div>`;
        } else if (opSt === "version_drift") {
          statusHtml = versionHtml ? "" : `<div class="ic-node-status ic-st-stale" title="${esc(opMsg)}">App version differs from pin</div>`;
        } else if (state.lastValidation?.operational_ready && stInfo?.state_status !== "unknown" && opSt === "ready") {
          statusHtml = `<div class="ic-node-status ic-st-validated" title="Configured and assigned phone is online">Ready to run</div>`;
        } else {
          const reason = opMsg || (stInfo?.state_status === "unknown"
            ? "Configured; state transition unverified offline"
            : "Configured cleanly; operational checks pending (Appium or app verification)");
          statusHtml = `<div class="ic-node-status ic-st-configured" title="${esc(reason)}">Configured</div>`;
        }
      }
      const appIcon = (n.kind === "action" && n.app_id) ? appLogo(n.app_id, 16) : "";
      const repCount = Math.max(1, Number(n.repeat?.count || 1));
      const repDelay = Math.max(0, Number(n.repeat?.delay_ms || 0));
      const repInfo = parseActionRepetition(runNode, repCount);
      const showLiveRep = Boolean(runNode?.state === "running" && repInfo.total > 1);
      const repBadge = showLiveRep
        ? `<span class="ic-node-repeat ic-node-repeat-active" title="Executing repetition ${repInfo.current} of ${repInfo.total}">Rep ${repInfo.current}/${repInfo.total}</span>`
        : (repCount > 1
          ? `<span class="ic-node-repeat" title="Repeats ${repCount} times${repDelay > 0 ? ` (${repDelay} ms between)` : ""}">×${repCount}</span>`
          : "");
      const runningSliverHtml = runNode?.state === "running"
        ? `<div class="ic-node-run-sliver" aria-hidden="true"><div class="ic-node-run-sliver-bar"></div></div>`
        : "";
      const nodeLastStateVal = state.lastValidation?.latest_execution?.node_states?.[n.id] || "";
      const nodeLastRevVal = state.lastValidation?.latest_execution?.node_review_outcomes?.[n.id] || "";
      const verStatusVal = state.lastValidation?.verification_status || "";
      const hasStepError = Boolean(
        runNode?.state === "failed" ||
        (runNode && ["failed", "rejected"].includes(deriveExecNodeBadge(runNode).key)) ||
        testStepRes?.status === "failed" ||
        nodeLastStateVal === "failed" ||
        nodeLastRevVal === "contradicted" ||
        issues.length > 0
      );
      const hasStepPass = !hasStepError && Boolean(
        (runNode && ["passed", "returned", "confirmed", "verified"].includes(deriveExecNodeBadge(runNode).key)) ||
        testStepRes?.status === "passed" ||
        nodeLastStateVal === "passed" ||
        verStatusVal === "verified_passed" ||
        verStatusVal === "confirmed_passed"
      );
      if (hasStepError) minimapFailedIds.add(n.id);
      if (hasStepPass) minimapPassedIds.add(n.id);
      const failBadgeHtml = hasStepError
        ? `<span class="ic-node-fail-badge" aria-hidden="true" title="Step failed or requires attention">` +
          `<svg viewBox="0 0 16 16" width="12" height="12" fill="none"><path d="M8 2.4 14 13.2H2L8 2.4Z" fill="#FFFFFF" fill-opacity="0.16" stroke="#FFFFFF" stroke-width="1.5" stroke-linejoin="round"/><path d="M8 6.1v3.2M8 11.3v.4" stroke="#FFFFFF" stroke-width="1.6" stroke-linecap="round"/></svg>` +
          `</span>`
        : "";
      const stateToneCls = `${hasStepError ? " ic-node-has-error" : ""}${hasStepPass ? " ic-node-pass-tint" : ""}`;
      const portCls = `${connectedInIds.has(n.id) ? " has-port-in" : ""}${connectedOutIds.has(n.id) ? " has-port-out" : ""}`;
      const headIconHtml = appIcon ? `<span class="ic-node-head-icon">${appIcon}</span>` : "";
      return `<div class="ic-node${densityCls}${execAccentCls}${stateToneCls}${portCls}${selCls}${snapCls}${incompleteCls}${trackCls}" tabindex="0" data-node-id="${esc(n.id)}" style="left:${n.x}px;top:${n.y}px;--dev-color:${esc(devColor)}${appColorStyle}">` +
        failBadgeHtml +
        `<div class="ic-port ic-port-in" data-port="in" data-node="${esc(n.id)}" title="Connect in"></div>` +
        `<div class="ic-node-head">${headIconHtml}${stagePillHtml}<div class="ic-node-title">${esc(n.label)}</div>${repBadge}</div>` +
        `<div class="ic-node-meta"><span class="ic-with-logo"><span>${esc(appLabel)}</span></span>` +
        `<button type="button" class="ic-node-phone ic-node-phone-picker" data-quick-device="${esc(n.id)}"${roleColor ? ` data-role-color="${esc(roleColor)}"` : ""}${rolePillStyle} aria-haspopup="menu" title="${esc(phoneLabel)} · Click to select phone"><span class="ic-dot" style="background-color:${esc(devColor)}"></span><span class="ic-node-phone-label">${esc(dev || planRole ? phoneLabel : "Select phone")}</span><span class="ic-node-phone-caret" aria-hidden="true">▾</span></button></div>` +
        summaryHtml +
        versionHtml +
        techHtml +
        statusHtml +
        trackBadgeHtml +
        opNoteBadge +
        runningSliverHtml +
        `<div class="ic-port ic-port-out" data-port="out" data-node="${esc(n.id)}" title="Drag to connect next"></div>` +
        `</div>`;
    }).join("");

    if (!hasMountedLongRunFloat) {
      nodeLayer.innerHTML = nextNodesHtml;
      for (const [nodeId, info] of wantedLongRuns.entries()) {
        const cardEl = $(`.ic-node[data-node-id="${CSS.escape(nodeId)}"]`, nodeLayer);
        if (cardEl) syncLongRunFloat(cardEl, info);
      }
    } else {
      // Preserve live .ic-long-run-float nodes (and their host cards) in place across polls
      // so action buttons never flicker, blur, or replay their entrance animation mid-click.
      const tpl = document.createElement("div");
      tpl.innerHTML = nextNodesHtml;
      const nextCards = Array.from(tpl.children);
      const keptIds = new Set();
      let cursor = nodeLayer.firstElementChild;
      for (const nextCard of nextCards) {
        const nodeId = nextCard.dataset?.nodeId || "";
        keptIds.add(nodeId);
        const existingCard = existingNodeEls.get(nodeId);
        const existingFloat = existingCard?.querySelector?.(".ic-long-run-float[data-long-run-key]");
        const wanted = wantedLongRuns.get(nodeId);
        const keepInPlace = Boolean(
          existingCard && existingFloat && wanted && existingFloat.dataset?.longRunKey === wanted.promptKey
        );
        if (keepInPlace) {
          if (existingCard.className !== nextCard.className) {
            existingCard.className = nextCard.className;
          }
          if (existingCard.style.cssText !== nextCard.style.cssText) {
            existingCard.style.cssText = nextCard.style.cssText;
          }
          const existingWithoutFloat = Array.from(existingCard.children).filter((c) => c !== existingFloat);
          const oldNonFloatHtml = existingWithoutFloat.map((c) => c.outerHTML).join("");
          const newNonFloatHtml = nextCard.innerHTML;
          if (oldNonFloatHtml !== newNonFloatHtml) {
            for (const c of existingWithoutFloat) c.remove();
            for (const child of Array.from(nextCard.childNodes)) {
              existingCard.insertBefore(child, existingFloat);
            }
          }
          syncLongRunFloat(existingCard, wanted);
          if (existingCard === cursor) {
            cursor = cursor.nextElementSibling;
          } else {
            nodeLayer.insertBefore(existingCard, cursor);
          }
        } else {
          if (wanted) syncLongRunFloat(nextCard, wanted);
          if (existingCard) {
            if (existingCard === cursor) cursor = cursor.nextElementSibling;
            existingCard.remove();
          }
          nodeLayer.insertBefore(nextCard, cursor);
        }
      }
      for (const [nodeId, el] of existingNodeEls.entries()) {
        if (!keptIds.has(nodeId)) el.remove();
      }
    }

    if (focusId) {
      const card = $(`.ic-node[data-node-id="${CSS.escape(focusId)}"]`);
      // Validation replaces the rendered cards. Preserve this exact slot on
      // the same card so Enter cannot disappear or select another phone.
      const sameRole = focusRole && card?.querySelector(`button[data-assign-blueprint-role="${CSS.escape(focusRole)}"]`);
      (sameRole || card)?.focus({preventScroll: true});
    }
    // Measure node boxes & render edges + groups
    const rects = {};
    for (const el of $$(".ic-node", nodeLayer)) {
      rects[el.dataset.nodeId] = {
        x: parseFloat(el.style.left),
        y: parseFloat(el.style.top),
        w: el.offsetWidth,
        h: el.offsetHeight,
      };
    }

    // Compute Device Swimlane Containers (neutral surface rail with 3px accent bar and minimal device frame)
    const nodesByDevice = new Map();
    for (const n of state.scenario.nodes || []) {
      const r = rects[n.id];
      if (!r) continue;
      const devId = n.device_id || (n.kind === "blueprint" ? Object.values(n.blueprint?.role_bindings || {}).find(Boolean) : "");
      if (!devId) continue;
      if (!nodesByDevice.has(devId)) nodesByDevice.set(devId, []);
      nodesByDevice.get(devId).push(r);
    }
    let swimlanes = [];
    if (nodesByDevice.size > 0) {
      const rawBands = [];
      for (const [devId, boxes] of nodesByDevice.entries()) {
        const minX = Math.min(...boxes.map((b) => b.x));
        const minY = Math.min(...boxes.map((b) => b.y));
        const maxX = Math.max(...boxes.map((b) => b.x + b.w));
        const maxY = Math.max(...boxes.map((b) => b.y + b.h));
        const dev = deviceById(devId);
        const role = assignedLaneRole(state.scenario, devId);
        const roleColor = role ? roleColorFor(role.role_id, state.scenario.phone_roles) : "";
        const laneColor = roleColor || (dev ? resolvePhoneColor(dev.id, spectrumIds, dev.color || "#1C4286") : "#64748b");
        const fullAlias = dev ? phoneDisplayName(dev, state.devices) : (role?.label || formatUnassignedLaneLabel(devId));
        const alias = dev ? laneDeviceDisplayName(dev, state.devices) : (role?.label || formatUnassignedLaneLabel(devId));
        const linkDeviceId = dev?.id
          ? String(dev.id)
          : (devId && devId !== "__unassigned__" && !String(devId).startsWith("role:") ? String(devId) : "");
        rawBands.push({ devId, linkDeviceId, alias, fullAlias, dev, role, laneColor, minX, minY, maxX, maxY });
      }
      rawBands.sort((a, b) => a.minY - b.minY);
      const laneHeaderW = 164;
      const padLeft = 24;
      const padRight = 30;
      const padY = 22;
      let hasVerticalOverlap = false;
      for (let i = 1; i < rawBands.length; i++) {
        if (rawBands[i].minY - padY < rawBands[i - 1].maxY + padY - 12) {
          hasVerticalOverlap = true;
          break;
        }
      }
      if (!hasVerticalOverlap) {
        const sharedLeft = Math.min(...rawBands.map((b) => b.minX)) - laneHeaderW - padLeft;
        const sharedRight = Math.max(...rawBands.map((b) => b.maxX)) + padRight;
        const sharedWidth = Math.max(290, sharedRight - sharedLeft);
        swimlanes = rawBands.map((band, idx) => {
          const top = band.minY - padY;
          const height = Math.max(118, (band.maxY - band.minY) + padY * 2);
          const letter = String.fromCharCode(65 + (idx % 26));
          return { ...band, left: sharedLeft, top, width: sharedWidth, height, letter };
        });
      }
    }

    const swimlanesHtml = swimlanes.map((lane) => {
      const frameHtml = renderLaneDeviceFrameHtml({
        devId: lane.devId,
        linkDeviceId: lane.linkDeviceId,
        alias: lane.alias,
        fullTitle: lane.fullAlias,
        letter: lane.letter,
        color: lane.laneColor,
        dev: lane.dev,
        role: lane.role,
        badgeCls: "ic-canvas-swimlane-badge",
        aliasCls: "ic-canvas-swimlane-alias",
        linkCls: "ic-canvas-swimlane-device-link",
      });
      return `<div class="ic-canvas-swimlane" data-canvas-lane="${esc(lane.devId)}" style="left:${lane.left}px;top:${lane.top}px;width:${lane.width}px;height:${lane.height}px;--lane-device-color:${esc(lane.laneColor)}">` +
        `<div class="ic-canvas-swimlane-head">` +
          frameHtml +
        `</div>` +
      `</div>`;
    }).join("");

    // Render Swimlanes & Groups behind nodes
    const grpLayer = $("#group-layer");
    const editingGroupId = String(state.editingGroupId || "");
    const groupsHtml = (state.scenario.groups || []).map((g) => {
      const boxes = (g.node_ids || []).map((id) => rects[id]).filter(Boolean);
      if (!boxes.length) return "";
      const minX = Math.min(...boxes.map((b) => b.x)) - 16;
      const minY = Math.min(...boxes.map((b) => b.y)) - 22;
      const maxX = Math.max(...boxes.map((b) => b.x + b.w)) + 16;
      const maxY = Math.max(...boxes.map((b) => b.y + b.h)) + 14;
      const rawTitle = g.name || g.label || g.title || "";
      const headerHtml = editingGroupId && editingGroupId === g.id
        ? `<input type="text" class="ic-group-title-input" data-group-title-input="${esc(g.id)}" value="${esc(rawTitle)}" aria-label="Group name" maxlength="60">`
        : `<button type="button" class="ic-group-title-btn" data-rename-group="${esc(g.id)}" title="Click to rename group">${esc(rawTitle || "Group")}</button>`;
      return `<div class="ic-group-box" data-group-id="${esc(g.id)}" style="left:${minX}px;top:${minY}px;width:${maxX - minX}px;height:${maxY - minY}px">` +
        `<span class="ic-group-label">${headerHtml}</span></div>`;
    }).join("");
    const nextGroupHtml = swimlanesHtml + groupsHtml;
    if (nextGroupHtml !== _lastGroupLayerHtml || (nextGroupHtml && !grpLayer.childNodes.length)) {
      grpLayer.innerHTML = nextGroupHtml;
      _lastGroupLayerHtml = nextGroupHtml;
    }

    renderEdges(rects);
    renderMinimap(rects, swimlanes, minimapFailedIds, minimapPassedIds);
    renderStatusIndicators();
    renderRunOverlayPill();
  }

  function orthogonalWirePath(x1, y1, x2, y2) {
    if (Math.abs(y2 - y1) <= 4 && x2 >= x1) {
      return `M ${x1} ${y1} L ${x2} ${y2}`;
    }
    const midX = x2 >= x1 + 24 ? (x1 + x2) / 2 : x1 + 22;
    const r = Math.min(8, Math.abs(y2 - y1) / 2, Math.max(0, Math.abs(midX - x1) / 2));
    const dirY = y2 >= y1 ? 1 : -1;
    if (x2 >= x1 + 24) {
      return `M ${x1} ${y1} L ${midX - r} ${y1} Q ${midX} ${y1} ${midX} ${y1 + dirY * r} L ${midX} ${y2 - dirY * r} Q ${midX} ${y2} ${midX + r} ${y2} L ${x2} ${y2}`;
    }
    const yMid = (y1 + y2) / 2;
    const tx = x2 - 22;
    return `M ${x1} ${y1} L ${midX} ${y1} L ${midX} ${yMid} L ${tx} ${yMid} L ${tx} ${y2} L ${x2} ${y2}`;
  }

  function orthogonalEdgePath(a, b, ox = 4000, oy = 4000) {
    const x1 = a.x + a.w + ox;
    const y1 = a.y + a.h / 2 + oy;
    const x2 = b.x + ox;
    const y2 = b.y + b.h / 2 + oy;

    // 1. Same horizontal lane (straight or slight step)
    if (Math.abs(y2 - y1) <= 6 && x2 >= x1 + 4) {
      return { d: `M ${x1} ${y1} L ${x2} ${y2}`, mx: (a.x + a.w + b.x) / 2, my: (a.y + a.h / 2 + b.y + b.h / 2) / 2 };
    }

    // 2. Forward orthogonal 2-bend step
    if (x2 >= x1 + 32) {
      const midX = (x1 + x2) / 2;
      const r = Math.min(8, Math.abs(y2 - y1) / 2, (x2 - x1) / 4);
      const dirY = y2 > y1 ? 1 : -1;
      const d = `M ${x1} ${y1} L ${midX - r} ${y1} Q ${midX} ${y1} ${midX} ${y1 + dirY * r} L ${midX} ${y2 - dirY * r} Q ${midX} ${y2} ${midX + r} ${y2} L ${x2} ${y2}`;
      return { d, mx: (a.x + a.w + b.x) / 2, my: (a.y + a.h / 2 + b.y + b.h / 2) / 2 };
    }

    // 3. Cross-lane wrap-back drop (e.g., Send on Lane A -> Check notification on Lane B)
    if (Math.abs(y2 - y1) >= 44) {
      const goingDown = y2 > y1;
      const sx = a.x + a.w / 2 + ox;
      const sy = goingDown ? (a.y + a.h + oy) : (a.y + oy);
      const corridorY = goingDown
        ? ((a.y + a.h + b.y) / 2) + oy
        : ((b.y + b.h + a.y) / 2) + oy;
      const turnX = x2 - 26;
      const dirY = goingDown ? 1 : -1;
      const dirX = turnX < sx ? -1 : 1;
      const r1 = Math.min(8, Math.abs(corridorY - sy) / 2, Math.abs(turnX - sx) / 2);
      const r2 = Math.min(8, Math.abs(y2 - corridorY) / 2, Math.abs(turnX - sx) / 2);
      const r3 = Math.min(8, Math.abs(y2 - corridorY) / 2, 13);
      const d =
        `M ${sx} ${sy} ` +
        `L ${sx} ${corridorY - dirY * r1} ` +
        `Q ${sx} ${corridorY} ${sx + dirX * r1} ${corridorY} ` +
        `L ${turnX - dirX * r2} ${corridorY} ` +
        `Q ${turnX} ${corridorY} ${turnX} ${corridorY + dirY * r2} ` +
        `L ${turnX} ${y2 - dirY * r3} ` +
        `Q ${turnX} ${y2} ${turnX + r3} ${y2} ` +
        `L ${x2} ${y2}`;
      return { d, mx: ((sx + turnX) / 2) - ox, my: corridorY - oy };
    }

    // 4. Same-lane wrap-back loop cleanly below both nodes
    const outX = x1 + 22;
    const inX = x2 - 22;
    const loopY = Math.max(a.y + a.h, b.y + b.h) + 28 + oy;
    const r = 8;
    const d =
      `M ${x1} ${y1} L ${outX - r} ${y1} Q ${outX} ${y1} ${outX} ${y1 + r} ` +
      `L ${outX} ${loopY - r} Q ${outX} ${loopY} ${outX - r} ${loopY} ` +
      `L ${inX + r} ${loopY} Q ${inX} ${loopY} ${inX} ${loopY - r} ` +
      `L ${inX} ${y2 + r} Q ${inX} ${y2} ${inX + r} ${y2} L ${x2} ${y2}`;
    return { d, mx: ((outX + inX) / 2) - ox, my: loopY - oy };
  }

  function resolveCanvasEndpointExecState(nodeId, srun, edgeRole) {
    if (!srun) return { key: "none", returned: false };
    const canvasNode = state.scenario.nodes.find((n) => n.id === nodeId);
    if (canvasNode?.kind === "blueprint") {
      const prefix = `${nodeId}__`;
      const entries = Object.entries(srun.nodes || {}).filter(([k]) =>
        k === nodeId || k.startsWith(prefix) || srun.node_meta?.[k]?.blueprint_node_id === nodeId
      );
      if (!entries.length) return { key: "pending", returned: false };
      const orderIdx = new Map((srun.ordered_node_ids || []).map((id, i) => [id, i]));
      const ordered = [...entries].sort(([a], [b]) => {
        const ia = orderIdx.has(a) ? orderIdx.get(a) : 999999;
        const ib = orderIdx.has(b) ? orderIdx.get(b) : 999999;
        return ia - ib;
      });
      const derived = ordered.map(([, v]) => ({ rn: v, b: deriveExecNodeBadge(v) }));
      if (derived.some((x) => x.b.key === "running")) {
        return { key: "running", returned: false };
      }
      const failedItem = derived.find((x) => x.b.key === "failed" || x.b.key === "rejected");
      if (failedItem && edgeRole === "from") {
        return { key: failedItem.b.key, returned: false };
      }
      if (edgeRole === "to") {
        const first = derived[0];
        if (!first) return { key: "pending", returned: false };
        return {
          key: first.b.key,
          returned: Boolean(first.rn?.review?.execution_returned || ["passed", "returned", "confirmed", "verified"].includes(first.b.key)),
        };
      }
      const last = derived[derived.length - 1];
      const returned = Boolean(
        last && (last.rn?.review?.execution_returned || ["passed", "returned", "confirmed", "verified"].includes(last.b.key)
        || (last.b.key === "needs_review" && last.rn?.review?.execution_returned !== false))
      );
      return { key: last?.b.key || "pending", returned };
    }
    const rn = srun.nodes?.[nodeId];
    if (!rn) return { key: "pending", returned: false };
    const ex = deriveExecNodeBadge(rn);
    const returned = Boolean(
      rn.review?.execution_returned
      || ["passed", "returned", "confirmed", "verified"].includes(ex.key)
      || (ex.key === "needs_review" && rn.review?.execution_returned !== false && !["skipped", "cancelled", "failed", "pending"].includes(rn.state))
    );
    return { key: ex.key, returned };
  }

  function renderEdges(rects) {
    const svg = $("#edge-layer");
    const defs = svg.querySelector("defs").outerHTML;
    const srun = (state.activeRun && !isRunHistoricalAgainstCanvas(state.activeRun)) ? state.activeRun : null;
    const edgeEval = new Map();

    const edgeMids = new Map();
    const paths = state.scenario.edges.map((e) => {
      const a = rects[e.from];
      const b = rects[e.to];
      if (!a || !b) return "";
      const sel = e.id === state.selectedEdgeId;
      const geom = orthogonalEdgePath(a, b, 4000, 4000);
      const d = geom.d;
      edgeMids.set(e.id, { mx: geom.mx, my: geom.my });

      let execCls = "";
      let markerId = sel ? "arrow-active" : "arrow";
      let execMarkerKind = "";
      if (srun) {
        const fromSt = resolveCanvasEndpointExecState(e.from, srun, "from");
        const toSt = resolveCanvasEndpointExecState(e.to, srun, "to");
        const cond = e.condition || "always";
        const upstreamFailed = ["failed", "rejected"].includes(fromSt.key);
        const checked = !srun.is_synthetic_simulation && ["verified", "confirmed"].includes(fromSt.key);
        const downstreamStopped = ["skipped", "cancelled", "pending"].includes(toSt.key);
        const downstreamActiveOrDone = !downstreamStopped;
        if (toSt.key === "running" && (fromSt.returned || (cond === "on_failure" && upstreamFailed))) {
          execCls = " ic-edge-exec-run";
          if (!sel) markerId = "arrow-exec-run";
          if (fromSt.returned && checked) execMarkerKind = "tick";
        } else if (upstreamFailed && cond !== "on_failure") {
          execCls = " ic-edge-exec-fail";
          if (!sel) markerId = "arrow-exec-fail";
          execMarkerKind = "break";
        } else if (fromSt.returned && checked && downstreamActiveOrDone) {
          execCls = " ic-edge-exec-pass";
          if (!sel) markerId = "arrow-exec-pass";
          execMarkerKind = "tick";
        } else if ((fromSt.key === "needs_review" || fromSt.returned) && downstreamActiveOrDone) {
          execCls = " ic-edge-exec-warn";
          if (!sel) markerId = "arrow-exec-warn";
        } else if (downstreamStopped || ["skipped", "cancelled", "pending"].includes(fromSt.key)) {
          execCls = " ic-edge-exec-dim";
          if (!sel) markerId = "arrow-exec-dim";
        }
      }
      edgeEval.set(e.id, { execMarkerKind });
      return `<path class="ic-edge-path${sel ? " ic-edge-selected" : ""}${execCls}" data-edge-id="${esc(e.id)}" d="${d}" ` +
        `marker-end="url(#${markerId})"></path>`;
    }).join("");

    let wireSvg = "";
    const wireTemp = readWire();
    if (wireTemp) {
      const a = rects[wireTemp.fromNode];
      if (a) {
        const x1 = a.x + a.w + 4000;
        const y1 = a.y + a.h / 2 + 4000;
        wireSvg = `<path class="ic-edge-wire" d="${orthogonalWirePath(x1, y1, wireTemp.toX + 4000, wireTemp.toY + 4000)}"></path>`;
      }
    }
    const nextEdgeHtml = defs + paths + wireSvg;
    if (nextEdgeHtml !== _lastEdgeLayerHtml || (nextEdgeHtml && !svg.childNodes.length)) {
      svg.innerHTML = nextEdgeHtml;
      _lastEdgeLayerHtml = nextEdgeHtml;
    }

    const badgeLayer = $("#edge-badge-layer");
    if (badgeLayer) {
      const nextBadgeHtml = state.scenario.edges.map((e) => {
        const a = rects[e.from];
        const b = rects[e.to];
        if (!a || !b) return "";
        const sel = e.id === state.selectedEdgeId;
        const hasCondBadge = sel || (e.condition && e.condition !== "always");
        const mid = edgeMids.get(e.id) || { mx: (a.x + a.w + b.x) / 2, my: (a.y + a.h / 2 + b.y + b.h / 2) / 2 };
        const mx = mid.mx;
        const my = mid.my;
        let htmlOut = "";
        if (hasCondBadge) {
          const condLabel = ({ always: "Always", on_success: "If returned", on_failure: "If failed" })[e.condition || "always"] || String(e.condition);
          htmlOut += `<button type="button" class="ic-edge-badge" data-edge-badge="${esc(e.id)}" ` +
            `style="left:${mx}px;top:${my}px" title="${esc(`Click or press Enter to cycle condition (${condLabel})`)}">` +
            `${esc(condLabel)}</button>`;
        }
        const ev = edgeEval.get(e.id);
        if (ev?.execMarkerKind === "tick") {
          const ty = hasCondBadge ? my - 18 : my;
          htmlOut += `<span class="ic-edge-exec-marker ic-edge-exec-tick" data-edge-exec-marker="tick" data-edge-id="${esc(e.id)}" ` +
            `style="left:${mx}px;top:${ty}px" title="Predecessor runner succeeded — flow proceeded to next action (practitioner review remains separate)">` +
            `<svg width="10" height="10" viewBox="0 0 12 12" fill="none" aria-hidden="true"><path d="M2.5 6.3 5 8.8 9.7 3.5" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg></span>`;
        } else if (ev?.execMarkerKind === "break") {
          const ty = hasCondBadge ? my - 18 : my;
          htmlOut += `<span class="ic-edge-exec-marker ic-edge-exec-break" data-edge-exec-marker="break" data-edge-id="${esc(e.id)}" ` +
            `style="left:${mx}px;top:${ty}px" title="Execution halted after upstream failure">` +
            `<svg width="10" height="10" viewBox="0 0 12 12" fill="none" aria-hidden="true"><path d="M3 3 9 9M9 3 3 9" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg></span>`;
        }
        return htmlOut;
      }).join("");
      if (nextBadgeHtml !== _lastEdgeBadgeLayerHtml || (nextBadgeHtml && !badgeLayer.childNodes.length)) {
        badgeLayer.innerHTML = nextBadgeHtml;
        _lastEdgeBadgeLayerHtml = nextBadgeHtml;
      }
    }
  }

  return { effectiveNodeDensity, rememberView, restoreView, fitPlan, zoomAround, zoomAtCentre, applyCamera, renderPlanProjection, renderCanvas,
    resetPlanProjection,
    setPlanProjection(view) {
      projectionChoice = view;
      planProjection = view;
      rememberView();
    },
    planProjectionActive() { return Boolean(planProjection); } };
}
