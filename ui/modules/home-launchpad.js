import { esc as defaultEsc } from "/modules/text.js";

export const SHOW_HOME_KEY = "puma_show_home_on_launch";

const SUMMARY_TTL_MS = 15000;
const MAX_BENCH_ROWS = 4;
const MAX_RECENT_SCENARIOS = 5;
const MAX_HISTORY_CHIPS = 10;

export function readShowHomePreference() {
  try {
    const raw = String(localStorage.getItem(SHOW_HOME_KEY) || "").trim().toLowerCase();
    return raw === "1" || raw === "true" || raw === "yes";
  } catch {
    return false;
  }
}

export function writeShowHomePreference(enabled) {
  try {
    localStorage.setItem(SHOW_HOME_KEY, enabled ? "1" : "0");
    return true;
  } catch {
    return false;
  }
}

function resolveCurrentTheme(state) {
  const fromDoc = typeof document !== "undefined" ? document.documentElement?.dataset?.theme : "";
  if (fromDoc === "dark" || fromDoc === "light") return fromDoc;
  if (state?.effectiveTheme === "dark" || state?.effectiveTheme === "light") return state.effectiveTheme;
  try {
    return window.matchMedia?.("(prefers-color-scheme: dark)")?.matches ? "dark" : "light";
  } catch {
    return "light";
  }
}

function formatCount(value, { loading = false, unavailable = false } = {}) {
  if ((loading || unavailable) && (value === null || value === undefined)) return "—";
  const num = Number(value);
  return Number.isFinite(num) ? String(Math.max(0, Math.trunc(num))) : "0";
}

function toCount(value) {
  const num = Number(value);
  return Number.isFinite(num) ? Math.max(0, Math.trunc(num)) : null;
}

function truncateText(text, maxChars = 16) {
  const clean = String(text || "").replace(/\s+/g, " ").trim();
  if (clean.length <= maxChars) return clean;
  return `${clean.slice(0, Math.max(1, maxChars - 1))}…`;
}

function formatRelativeTime(iso) {
  if (!iso) return "—";
  const ms = Date.parse(String(iso));
  if (!Number.isFinite(ms)) return "—";
  const diffSec = Math.floor((Date.now() - ms) / 1000);
  if (diffSec < 0) return "Just now";
  if (diffSec < 60) return "Just now";
  const min = Math.floor(diffSec / 60);
  if (min < 60) return `${min} min ago`;
  const hr = Math.floor(min / 60);
  if (hr < 24) return `${hr} hr ago`;
  const day = Math.floor(hr / 24);
  if (day < 30) return `${day} d ago`;
  try {
    return new Date(ms).toLocaleDateString(undefined, { month: "short", day: "numeric" });
  } catch {
    return String(iso).slice(0, 10);
  }
}

function formatRunLabel(run) {
  if (!run) return "No runs yet";
  const runNum = Number(run.run_number);
  if (Number.isFinite(runNum) && runNum > 0) {
    return `Run #${String(Math.trunc(runNum)).padStart(3, "0")}`;
  }
  const rawId = String(run.id || "").trim();
  const srunMatch = rawId.match(/^srun-([0-9a-f]{6,})$/i);
  if (srunMatch) return `Run #${srunMatch[1].slice(0, 6)}`;
  if (/^\d+$/.test(rawId)) return `Run #${rawId.padStart(3, "0")}`;
  const numMatch = rawId.match(/^run[-_]?(\d{1,6})$/i);
  if (numMatch) return `Run #${numMatch[1].padStart(3, "0")}`;
  if (rawId.length <= 12 && rawId) return rawId;
  if (rawId) return `Run #${rawId.slice(0, 6)}`;
  return `Rev ${run.scenario_revision || 1}`;
}

function classifyRun(run) {
  if (!run) return { kind: "none", glyph: "", label: "No runs yet", pillClass: "" };
  const st = String(run.state || "").toLowerCase();
  const verif = String(run.verification_status || "").toLowerCase();
  const failedNodes = Number(run.outcome_counts?.failed || 0);
  const interrupted = run.recovery_state === "interrupted";

  if (interrupted) {
    return { kind: "warn", glyph: "!", label: "Interrupted", pillClass: "is-warn" };
  }
  if (st === "failed" || failedNodes > 0 || verif === "rejected" || verif === "contradicted") {
    return { kind: "fail", glyph: "✕", label: "Failed", pillClass: "is-bad" };
  }
  if (st === "running" || st === "cancelling") {
    return { kind: "warn", glyph: "◉", label: "Running", pillClass: "is-accent" };
  }
  if (st === "paused" || st === "completed_with_review" || verif === "needs_review" || verif === "returned_unconfirmed") {
    return { kind: "warn", glyph: "◐", label: "Needs review", pillClass: "is-warn" };
  }
  if (st === "cancelled") {
    return { kind: "warn", glyph: "—", label: "Cancelled", pillClass: "is-warn" };
  }
  if (st === "completed" || verif === "confirmed_passed" || verif === "verified_passed") {
    return { kind: "pass", glyph: "✓", label: "Passed", pillClass: "is-good" };
  }
  return { kind: "none", glyph: "○", label: st || "Recorded", pillClass: "" };
}

function runBadgeDetailText(run) {
  if (!run) return "Not run yet";
  const lbl = formatRunLabel(run);
  const cls = classifyRun(run);
  const failedNodes = Number(run.outcome_counts?.failed || 0);
  if (failedNodes > 0) {
    return `${lbl} · ${failedNodes} failed ${failedNodes === 1 ? "check" : "checks"}`;
  }
  if (cls.kind === "fail") return `${lbl} · Failed`;
  if (cls.kind === "pass") return `${lbl} · Passed`;
  return `${lbl} · ${cls.label}`;
}

function normalizeDeviceRow(raw) {
  if (!raw || typeof raw !== "object") return null;
  const id = String(raw.id || "").trim();
  if (!id) return null;
  const alias = String(raw.friendly_name || raw.alias || raw.label || raw.model || id).trim();
  const details = raw.details && typeof raw.details === "object" ? raw.details : {};
  const rawConn = String(raw.connection_type || details.transport || raw.transport || "").trim();
  const envKind = String(raw.environment_kind || details.form_factor || "").toLowerCase();
  const isVirtual = envKind === "virtual" || /emulator|avd/i.test(rawConn) || /^emulator-/i.test(String(raw.serial || id));

  let transport = "USB";
  if (isVirtual) transport = "Emulator";
  else if (/wifi|wi-fi|wireless|tcp/i.test(rawConn)) transport = "Wi-Fi";
  else if (/usb/i.test(rawConn)) transport = "USB";
  else if (rawConn) transport = truncateText(rawConn, 10);
  else transport = "—";

  const availability = String(raw.availability || "").toLowerCase();
  const opState = String(raw.operational_state || "available").toLowerCase();
  const legacyState = String(details.state || raw.state || "").toLowerCase();
  const isConnected = availability === "ready" || availability === "busy" || legacyState === "device";

  let statusText = "Offline";
  let statusClass = "";
  let iconClass = "is-offline";
  if (opState === "quarantined") {
    statusText = "Quarantined";
    statusClass = "is-bad";
    iconClass = "is-bad";
  } else if (opState === "maintenance") {
    statusText = "Maintenance";
    statusClass = "is-warn";
    iconClass = "is-offline";
  } else if (isConnected) {
    statusText = availability === "busy" ? "Busy" : "Connected";
    statusClass = "is-good";
    iconClass = "";
  } else if (availability === "needs_prep") {
    statusText = "Needs prep";
    statusClass = "is-warn";
    iconClass = "is-offline";
  }

  const rawBatt = raw.battery_pct !== undefined && raw.battery_pct !== null
    ? raw.battery_pct
    : details.battery;
  const parsedBatt = rawBatt === null || rawBatt === undefined || rawBatt === "" ? NaN : Number(rawBatt);
  const batteryPct = Number.isFinite(parsedBatt) ? Math.max(0, Math.min(100, Math.round(parsedBatt))) : null;

  return {
    id,
    alias,
    transport,
    isVirtual,
    isConnected,
    statusText,
    statusClass,
    iconClass,
    batteryPct,
    charging: raw.charging === true || details.charging === true,
    archived: Boolean(raw.archived),
  };
}

function phoneSvg(isVirtual = false) {
  if (isVirtual) {
    return `<svg width="22" height="32" viewBox="0 0 22 32" aria-hidden="true">
      <rect x="2" y="2" width="18" height="28" rx="3.2" fill="none" stroke="currentColor" stroke-width="1.8"/>
      <rect class="hm-phone-screen" x="4.5" y="5.5" width="13" height="20" rx="1.2"/>
      <rect x="8.5" y="27.2" width="5" height="1.2" rx="0.6" fill="currentColor"/>
    </svg>`;
  }
  return `<svg width="22" height="32" viewBox="0 0 22 32" aria-hidden="true">
    <rect x="2.5" y="1.8" width="17" height="28.4" rx="3" fill="currentColor"/>
    <rect class="hm-phone-screen" x="4.7" y="4.8" width="12.6" height="21.4" rx="1.2"/>
    <circle cx="11" cy="28" r="1.1" fill="var(--hm-surface)"/>
  </svg>`;
}

function transportIconSvg(transport) {
  if (transport === "Wi-Fi") {
    return `<svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true">
      <path d="M1.8 6.2a9 9 0 0 1 12.4 0"/><path d="M4.5 9a5.4 5.4 0 0 1 7 0"/><circle cx="8" cy="12.2" r="1.1" fill="currentColor" stroke="none"/>
    </svg>`;
  }
  if (transport === "Emulator") {
    return `<svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <rect x="2" y="3" width="12" height="9" rx="1.5"/><path d="M5 14h6"/>
    </svg>`;
  }
  if (transport === "USB") {
    return `<svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <path d="M8 13V3"/><path d="M5.8 5.2 8 3l2.2 2.2"/><path d="M8 10.2 5.2 8V6.8"/><path d="M8 8.8l2.8-1.8V5.8"/><circle cx="8" cy="13.2" r="1.2" fill="currentColor" stroke="none"/>
    </svg>`;
  }
  return "";
}

function batteryIconSvg(pct, charging) {
  if (pct === null) return "";
  const fillW = Math.max(1.5, Math.round((pct / 100) * 12));
  const color = pct <= 12 ? "var(--hm-bad-graphic)" : pct <= 25 ? "var(--hm-warn-graphic)" : "var(--hm-good-solid)";
  const bolt = charging ? `<path d="M10.5 2.5 8 7h2.5L9 11.5" stroke="#fff" stroke-width="1.2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>` : "";
  return `<svg width="19" height="12" viewBox="0 0 20 12" aria-hidden="true">
    <rect x="0.8" y="1" width="15.8" height="10" rx="2" fill="none" stroke="currentColor" stroke-width="1.4"/>
    <rect x="17.2" y="3.8" width="2" height="4.4" rx="0.8" fill="currentColor"/>
    <rect x="2.6" y="2.8" width="${fillW}" height="6.4" rx="1" fill="${color}"/>
    ${bolt}
  </svg>`;
}

function orderNodesForDiagram(nodes, edges) {
  const list = Array.isArray(nodes) ? nodes.filter((n) => n && n.id) : [];
  if (list.length <= 1) return list;
  const edgeList = Array.isArray(edges) ? edges : [];
  const inDeg = new Map(list.map((n) => [n.id, 0]));
  const adj = new Map(list.map((n) => [n.id, []]));
  for (const e of edgeList) {
    const from = e?.from ?? e?.source;
    const to = e?.to ?? e?.target;
    if (from && to && inDeg.has(from) && inDeg.has(to)) {
      adj.get(from).push(to);
      inDeg.set(to, inDeg.get(to) + 1);
    }
  }
  const byPos = (a, b) => {
    const ax = Number(a.x ?? 0);
    const bx = Number(b.x ?? 0);
    if (ax !== bx) return ax - bx;
    return Number(a.y ?? 0) - Number(b.y ?? 0);
  };
  const queue = list.filter((n) => inDeg.get(n.id) === 0).sort(byPos);
  const ordered = [];
  const seen = new Set();
  while (queue.length) {
    const cur = queue.shift();
    if (!cur || seen.has(cur.id)) continue;
    seen.add(cur.id);
    ordered.push(cur);
    for (const nextId of adj.get(cur.id) || []) {
      inDeg.set(nextId, inDeg.get(nextId) - 1);
      if (inDeg.get(nextId) === 0) {
        const nextNode = list.find((n) => n.id === nextId);
        if (nextNode) queue.push(nextNode);
      }
    }
  }
  for (const n of list.sort(byPos)) {
    if (!seen.has(n.id)) ordered.push(n);
  }
  return ordered;
}

function buildWorkflowDiagramModel(scenarioDetail, runDetail) {
  const rawNodes = Array.isArray(scenarioDetail?.nodes) ? scenarioDetail.nodes : [];
  if (!rawNodes.length) return null;
  const rawEdges = Array.isArray(scenarioDetail?.edges) ? scenarioDetail.edges : [];
  const ordered = orderNodesForDiagram(rawNodes, rawEdges);

  const runNodesMap = runDetail?.nodes && typeof runDetail.nodes === "object" ? runDetail.nodes : {};
  const roleNames = new Map(
    (Array.isArray(scenarioDetail?.phone_roles) ? scenarioDetail.phone_roles : [])
      .filter((r) => r && r.role_id)
      .map((r) => [r.role_id, r.label || r.role_id])
  );

  const laneKeyFor = (n) => {
    if (n.device_role_id) return `role:${n.device_role_id}`;
    if (n.device_id) return `dev:${n.device_id}`;
    if (n.target_device_role_id) return `role:${n.target_device_role_id}`;
    if (n.target_device_id) return `dev:${n.target_device_id}`;
    return "lane:default";
  };

  const laneOrder = [];
  const laneBuckets = new Map();
  for (const n of ordered) {
    const k = laneKeyFor(n);
    if (!laneBuckets.has(k)) {
      laneOrder.push(k);
      laneBuckets.set(k, []);
    }
    laneBuckets.get(k).push(n);
  }

  const maxLanes = 2;
  const maxStepsPerLane = 2;
  const activeLaneKeys = laneOrder.slice(0, maxLanes);
  const extraLanes = Math.max(0, laneOrder.length - maxLanes);

  const lanes = activeLaneKeys.map((key, idx) => {
    const letter = activeLaneKeys.length === 1 && key === "lane:default" ? "A" : String.fromCharCode(65 + idx);
    const fullNodes = laneBuckets.get(key) || [];
    // If a lane has a failed node beyond index 1, make sure it is included in the compact diagram.
    let picked = fullNodes.slice(0, maxStepsPerLane);
    const failedInLane = fullNodes.find((n) => String(runNodesMap[n.id]?.state || "").toLowerCase() === "failed");
    if (failedInLane && !picked.some((n) => n.id === failedInLane.id)) {
      picked = [fullNodes[0], failedInLane];
    }
    const roleId = key.startsWith("role:") ? key.slice(5) : "";
    const titleHint = roleId ? (roleNames.get(roleId) || letter) : letter;
    return {
      key,
      letter,
      titleHint,
      steps: picked.map((n) => {
        const nodeState = String(runNodesMap[n.id]?.state || "").toLowerCase();
        const label = String(n.label || n.action_id || "Step").trim();
        let status = "neutral";
        if (nodeState === "failed") status = "failed";
        else if (nodeState === "passed" || nodeState === "completed" || nodeState === "succeeded") status = "pass";
        else if (nodeState === "running" || nodeState === "paused" || nodeState === "pending" || nodeState === "interrupted") status = "warn";
        return {
          id: n.id,
          label: truncateText(label, failedInLane?.id === n.id ? 19 : (picked.indexOf(n) === 0 ? 13 : 14)),
          fullLabel: label,
          status,
        };
      }),
    };
  });

  // Detect any cross-lane edge between Lane 0 and Lane 1 (real graph link or fallback only when edges reference both lanes).
  let crossEdge = null;
  if (lanes.length === 2) {
    const lane0Ids = new Map(lanes[0].steps.map((s, i) => [s.id, i]));
    const lane1Ids = new Map(lanes[1].steps.map((s, i) => [s.id, i]));
    for (const e of rawEdges) {
      const from = e?.from ?? e?.source;
      const to = e?.to ?? e?.target;
      if (lane0Ids.has(from) && lane1Ids.has(to)) {
        crossEdge = { fromLane: 0, fromIdx: lane0Ids.get(from), toLane: 1, toIdx: lane1Ids.get(to) };
        break;
      }
      if (lane1Ids.has(from) && lane0Ids.has(to)) {
        crossEdge = { fromLane: 1, fromIdx: lane1Ids.get(from), toLane: 0, toIdx: lane0Ids.get(to) };
        break;
      }
    }
    if (!crossEdge && rawEdges.length) {
      const l0Set = new Set((laneBuckets.get(activeLaneKeys[0]) || []).map((n) => n.id));
      const l1Set = new Set((laneBuckets.get(activeLaneKeys[1]) || []).map((n) => n.id));
      const hasL0ToL1 = rawEdges.some((e) => l0Set.has(e?.from ?? e?.source) && l1Set.has(e?.to ?? e?.target));
      if (hasL0ToL1) {
        crossEdge = {
          fromLane: 0,
          fromIdx: Math.max(0, lanes[0].steps.length - 1),
          toLane: 1,
          toIdx: Math.max(0, lanes[1].steps.length - 1),
        };
      }
    }
  }

  return { lanes, crossEdge, extraLanes, totalNodes: rawNodes.length };
}

function renderWorkflowSvg(model, esc) {
  const markerId = "hm-wf-arrow";
  const twoLane = model.lanes.length >= 2;
  const vbW = 356;
  const vbH = twoLane ? 116 : 66;
  const laneYs = twoLane ? [31, 83] : [33];
  const nodeH = 26;
  const failedH = 30;
  const startX = 66;
  const colGap = 16;

  // Compute boxes per lane dynamically.
  const boxes = model.lanes.map((lane, li) => {
    const cy = laneYs[li];
    const count = lane.steps.length;
    const laneBoxes = [];
    let cursorX = startX;
    for (let si = 0; si < count; si++) {
      const step = lane.steps[si];
      const isFailed = step.status === "failed";
      const h = isFailed ? failedH : nodeH;
      const w = count === 1 ? 186 : (isFailed ? 148 : (si === 0 ? 104 : 114));
      laneBoxes.push({
        step,
        x: cursorX,
        y: cy - h / 2,
        w,
        h,
        cy,
      });
      cursorX += w + colGap;
    }
    return laneBoxes;
  });

  const parts = [];
  parts.push(`<svg class="hm-wf-svg" viewBox="0 0 ${vbW} ${vbH}" role="img" aria-label="${esc(model.lanes.map((l) => `Lane ${l.letter}: ${l.steps.map((s) => s.fullLabel).join(", ")}`).join("; "))}">`);
  parts.push(`<defs><marker id="${markerId}" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path class="hm-wf-arrowhead" d="M 0 1 L 7 4 L 0 7 z"/></marker></defs>`);

  // Cross-lane orthogonal connector behind nodes.
  if (model.crossEdge && boxes[model.crossEdge.fromLane]?.[model.crossEdge.fromIdx] && boxes[model.crossEdge.toLane]?.[model.crossEdge.toIdx]) {
    const fromB = boxes[model.crossEdge.fromLane][model.crossEdge.fromIdx];
    const toB = boxes[model.crossEdge.toLane][model.crossEdge.toIdx];
    const down = model.crossEdge.fromLane < model.crossEdge.toLane;
    const sx = fromB.x + fromB.w;
    const sy = fromB.cy;
    const ty = down ? toB.y : toB.y + toB.h;
    const targetRightSafe = toB.step.status === "failed" ? toB.x + toB.w - 34 : toB.x + toB.w - 14;
    const targetCenter = toB.step.status === "failed" ? toB.x + (toB.w - 28) * 0.52 : toB.x + toB.w * 0.56;
    const dropX = Math.min(targetRightSafe, Math.max(toB.x + 18, sx + 12 <= targetRightSafe ? sx + 12 : targetCenter));
    if (sx + 8 <= dropX) {
      const r = down ? 6 : -6;
      const vEnd = down ? ty - 2 : ty + 2;
      parts.push(`<path class="hm-wf-connector" d="M ${sx} ${sy} H ${dropX - 6} Q ${dropX} ${sy} ${dropX} ${sy + r} V ${vEnd}" marker-end="url(#${markerId})"/>`);
    } else {
      const outX = Math.min(vbW - 10, sx + 10);
      const midY = down ? (fromB.y + fromB.h + toB.y) / 2 : (toB.y + toB.h + fromB.y) / 2;
      const r1 = down ? 5 : -5;
      const vEnd = down ? ty - 2 : ty + 2;
      const dirX = targetCenter <= outX ? -5 : 5;
      parts.push(`<path class="hm-wf-connector" d="M ${sx} ${sy} H ${outX - 5} Q ${outX} ${sy} ${outX} ${sy + r1} V ${midY - r1} Q ${outX} ${midY} ${outX + dirX} ${midY} H ${targetCenter - dirX} Q ${targetCenter} ${midY} ${targetCenter} ${midY + r1} V ${vEnd}" marker-end="url(#${markerId})"/>`);
    }
  }

  model.lanes.forEach((lane, li) => {
    const cy = laneYs[li];
    // Lane badge letter + crisp mini phone icon
    parts.push(`<text class="hm-wf-lane-badge" x="8" y="${cy + 4}">${esc(lane.letter)}</text>`);
    parts.push(`<rect class="hm-wf-phone-body" x="24" y="${cy - 11}" width="14" height="22" rx="2.4"/>`);
    parts.push(`<rect class="hm-wf-phone-screen" x="25.8" y="${cy - 8.5}" width="10.4" height="16" rx="0.9"/>`);
    parts.push(`<circle cx="31" cy="${cy + 9.2}" r="0.85" fill="var(--hm-surface)"/>`);

    const laneBoxes = boxes[li];
    if (laneBoxes.length) {
      parts.push(`<path class="hm-wf-connector" d="M 41 ${cy} H ${laneBoxes[0].x - 2}" marker-end="url(#${markerId})"/>`);
    }

    laneBoxes.forEach((b, bi) => {
      if (bi > 0) {
        const prev = laneBoxes[bi - 1];
        parts.push(`<path class="hm-wf-connector" d="M ${prev.x + prev.w} ${cy} H ${b.x - 2}" marker-end="url(#${markerId})"/>`);
      }
      const cls = b.step.status === "failed"
        ? "is-failed"
        : b.step.status === "warn"
          ? "is-warn"
          : b.step.status === "pass"
            ? ""
            : "is-neutral";
      parts.push(`<g><title>${esc(b.step.fullLabel)}${b.step.status === "failed" ? " (Failed)" : b.step.status === "pass" ? " (Passed)" : ""}</title>`);
      parts.push(`<rect class="hm-wf-node-rect ${cls}" x="${b.x}" y="${b.y}" width="${b.w}" height="${b.h}" rx="6"/>`);
      if (b.step.status === "failed") {
        parts.push(`<text class="hm-wf-node-text is-failed" x="${b.x + 11}" y="${cy + 3.5}">${esc(b.step.label)}</text>`);
        const tx = b.x + b.w - 15;
        const ty = cy;
        parts.push(`<path class="hm-wf-tri" d="M ${tx} ${ty - 7.5} L ${tx + 8} ${ty + 6.5} H ${tx - 8} Z"/>`);
        parts.push(`<text class="hm-wf-tri-mark" x="${tx}" y="${ty + 4.8}" text-anchor="middle">!</text>`);
      } else if (b.step.status === "pass") {
        parts.push(`<text class="hm-wf-glyph-good" x="${b.x + 8}" y="${cy + 3.5}">✓</text>`);
        parts.push(`<text class="hm-wf-node-text" x="${b.x + 20}" y="${cy + 3.5}">${esc(b.step.label)}</text>`);
      } else {
        parts.push(`<text class="hm-wf-glyph-neutral" x="${b.x + 9}" y="${cy + 3.2}">○</text>`);
        parts.push(`<text class="hm-wf-node-text" x="${b.x + 20}" y="${cy + 3.5}">${esc(b.step.label)}</text>`);
      }
      parts.push(`</g>`);
    });
  });

  if (model.extraLanes > 0) {
    parts.push(`<text class="hm-wf-node-text is-muted" x="${vbW - 4}" y="${vbH - 4}" text-anchor="end">+${model.extraLanes} more</text>`);
  }

  parts.push(`</svg>`);
  return parts.join("");
}

export function createHomeLaunchpad(deps = {}) {
  const $ = deps.$ || ((sel, root = document) => root.querySelector(sel));
  const state = deps.state || {};
  const api = deps.api;
  const esc = deps.esc || defaultEsc;
  const onOpenWorkspace = deps.onOpenWorkspace || (() => {});
  const onOpenFarmTab = deps.onOpenFarmTab || ((tab) => onOpenWorkspace("farm", tab ? { tab } : {}));
  const onOpenLibrary = deps.onOpenLibrary || ((opts) => onOpenWorkspace("library", opts || {}));
  const onOpenCanvas = deps.onOpenCanvas || (() => onOpenWorkspace("build"));
  const onOpenJournal = deps.onOpenJournal || ((opts) => onOpenWorkspace("journal", opts));
  const onOpenSettings = deps.onOpenSettings || null;

  let farmSummary = null;
  let farmDevices = null;
  let scenariosList = null;
  let scenarioRuns = null;
  let librarySummary = null;
  let journalSummary = null;

  let selectedScenarioId = "";
  let setupExpanded = false;
  let loadingStats = false;
  let farmError = false;
  let devicesError = false;
  let scenariosError = false;
  let runsError = false;
  let libraryError = false;
  let journalError = false;
  let isOpen = false;
  let refreshInFlight = false;
  let listenersBound = false;
  let lastRendered = false;
  let lastStatsAt = 0;
  let statsDirty = true;

  const scenarioDetailCache = new Map();
  const runDetailCache = new Map();
  const inflightDetails = new Set();
  const failedDetailIds = new Set();

  function getMount() {
    return $("#home-workspace");
  }

  function syncTheme(explicitEffective = "") {
    const mount = getMount();
    if (!mount) return;
    const effective = explicitEffective === "dark" || explicitEffective === "light"
      ? explicitEffective
      : resolveCurrentTheme(state);
    mount.dataset.homeTheme = effective;
  }

  function handleAppearanceChanged(event) {
    syncTheme(event?.detail?.effective || "");
  }

  function bindGlobalListeners() {
    if (listenersBound || typeof window === "undefined") return;
    listenersBound = true;
    window.addEventListener("puma:appearance-changed", handleAppearanceChanged);
    document.addEventListener("click", (event) => {
      const mount = getMount();
      if (!mount || mount.hidden || mount.contains(event.target)) return;
      closeInfoPopovers(mount);
    });
    document.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      const mount = getMount();
      if (!mount || mount.hidden) return;
      const openBtn = mount.querySelector('.hm-info-btn[aria-expanded="true"]');
      if (!openBtn) return;
      closeInfoPopovers(mount, { restoreFocus: true });
    });
  }

  function setInfoOpen(button, open) {
    const popover = button?.closest(".hm-stat-more")?.querySelector(".hm-info-pop");
    if (!popover) return;
    button.setAttribute("aria-expanded", open ? "true" : "false");
    popover.hidden = !open;
  }

  function closeInfoPopovers(mount, { except = null, restoreFocus = false } = {}) {
    mount.querySelectorAll('.hm-info-btn[aria-expanded="true"]').forEach((btn) => {
      if (btn === except) return;
      setInfoOpen(btn, false);
      if (restoreFocus) btn.focus();
    });
  }

  function getMergedDevices() {
    const source = Array.isArray(farmDevices)
      ? farmDevices
      : (Array.isArray(state.devices) ? state.devices : []);
    return source
      .map(normalizeDeviceRow)
      .filter((d) => d && !d.archived)
      .sort((a, b) => {
        if (a.isConnected !== b.isConnected) return a.isConnected ? -1 : 1;
        return a.alias.localeCompare(b.alias);
      });
  }

  function getScenarioRows() {
    const baseScenarios = Array.isArray(scenariosList)
      ? scenariosList
      : (Array.isArray(state.savedScenarios) ? state.savedScenarios : []);
    const allRuns = Array.isArray(scenarioRuns) ? scenarioRuns : [];

    // Group actual runs by scenario_id (newest first from API).
    const runsByScn = new Map();
    for (const r of allRuns) {
      const sid = String(r?.scenario_id || "").trim();
      if (!sid) continue;
      if (!runsByScn.has(sid)) runsByScn.set(sid, []);
      runsByScn.get(sid).push(r);
    }

    const byId = new Map();
    for (const s of baseScenarios) {
      if (!s || !s.id) continue;
      const sid = String(s.id);
      const runs = runsByScn.get(sid) || [];
      const latestRun = runs[0] || null;
      const lastUpdated = latestRun?.started_at || s.updated_at || s.created_at || "";
      const nodeCount = Number(s.node_count || 0);
      byId.set(sid, {
        id: sid,
        name: String(s.name || "Untitled scenario"),
        subtitle: nodeCount > 0 ? `${nodeCount} ${nodeCount === 1 ? "step" : "steps"}` : "Saved scenario",
        updatedAt: lastUpdated,
        latestRun,
        recentRuns: runs.slice(0, MAX_HISTORY_CHIPS).reverse(), // oldest -> newest so rightmost = latest
        nodeCount,
        revision: s.revision || 1,
      });
    }

    // Also include scenarios present only in run history (if deleted from live table) gracefully.
    for (const [sid, runs] of runsByScn.entries()) {
      if (byId.has(sid) || !runs.length) continue;
      const latest = runs[0];
      byId.set(sid, {
        id: sid,
        name: String(latest.scenario_name || "Archived scenario"),
        subtitle: latest.scenario_deleted ? "Historical run record" : "Recorded scenario",
        updatedAt: latest.started_at || "",
        latestRun: latest,
        recentRuns: runs.slice(0, MAX_HISTORY_CHIPS).reverse(),
        nodeCount: Number(latest.planned_total || latest.step_count || 0),
        revision: latest.scenario_revision || 1,
        deleted: Boolean(latest.scenario_deleted),
      });
    }

    return [...byId.values()].sort((a, b) => {
      const ta = Date.parse(a.updatedAt || "") || 0;
      const tb = Date.parse(b.updatedAt || "") || 0;
      if (tb !== ta) return tb - ta;
      return a.name.localeCompare(b.name);
    });
  }

  async function ensureFeaturedDetails(row) {
    if (!row || typeof api !== "function") return;
    const tasks = [];
    const scnId = row.id;
    const scnFailKey = `scn:${scnId}`;
    const activeMatches = state.scenario?.id === scnId && Array.isArray(state.scenario?.nodes) && state.scenario.nodes.length > 0;
    if (!row.deleted && !activeMatches && !scenarioDetailCache.has(scnId) && !inflightDetails.has(scnFailKey) && !failedDetailIds.has(scnFailKey)) {
      inflightDetails.add(scnFailKey);
      tasks.push(
        api(`scenarios/${encodeURIComponent(scnId)}`)
          .then((res) => {
            if (res && typeof res === "object") {
              failedDetailIds.delete(scnFailKey);
              scenarioDetailCache.set(scnId, res);
            } else {
              scenarioDetailCache.delete(scnId);
              failedDetailIds.add(scnFailKey);
            }
          })
          .catch(() => {
            scenarioDetailCache.delete(scnId);
            failedDetailIds.add(scnFailKey);
          })
          .finally(() => inflightDetails.delete(scnFailKey))
      );
    }

    const latestRunId = row.latestRun?.id ? String(row.latestRun.id) : "";
    const runFailKey = `run:${latestRunId}`;
    if (latestRunId && !runDetailCache.has(latestRunId) && !inflightDetails.has(runFailKey) && !failedDetailIds.has(runFailKey)) {
      inflightDetails.add(runFailKey);
      tasks.push(
        api(`scenario-runs/${encodeURIComponent(latestRunId)}`)
          .then((res) => {
            if (res && typeof res === "object") {
              failedDetailIds.delete(runFailKey);
              runDetailCache.set(latestRunId, res);
            } else {
              runDetailCache.delete(latestRunId);
              failedDetailIds.add(runFailKey);
            }
          })
          .catch(() => {
            runDetailCache.delete(latestRunId);
            failedDetailIds.add(runFailKey);
          })
          .finally(() => inflightDetails.delete(runFailKey))
      );
    }

    if (tasks.length) {
      await Promise.allSettled(tasks);
      if (isOpen && selectedScenarioId === scnId) render();
    }
  }

  function computeChecklist() {
    const devicesTotal = Number(farmSummary?.total || 0);
    const devicesReady = Number(farmSummary?.ready || 0);
    const virtualTotal = Number(farmSummary?.virtual || 0);
    const adbAvailable = Boolean(farmSummary?.adb_available);
    const appiumCount =
      Number(farmSummary?.appium_ports_managed || 0) +
      Number(farmSummary?.appium_ports_external || 0) +
      Number(farmSummary?.appium_ports_allocated || 0);
    const savedPlans = Array.isArray(scenariosList)
      ? scenariosList.length
      : (Array.isArray(state.savedScenarios) ? state.savedScenarios.length : 0);
    const draftSteps = Array.isArray(state.scenario?.nodes) ? state.scenario.nodes.length : 0;

    const readinessDone = devicesReady > 0 || (devicesTotal > 0 && adbAvailable);
    const readinessStatus = devicesReady > 0
      ? `${devicesReady} ready`
      : devicesTotal > 0
        ? `${devicesTotal} saved`
        : adbAvailable
          ? "ADB found"
          : loadingStats
            ? "Checking"
            : "Optional";

    const avdDone = virtualTotal > 0;
    const avdStatus = virtualTotal > 0 ? `${virtualTotal} virtual` : loadingStats ? "Checking" : "Optional";

    const appiumDone = appiumCount > 0;
    const appiumStatus = appiumCount > 0 ? `${appiumCount} active` : loadingStats ? "Checking" : "Not running";

    const planDone = savedPlans > 0 || draftSteps > 0;
    const planStatus = savedPlans > 0
      ? `${savedPlans} saved`
      : draftSteps > 0
        ? `${draftSteps} in draft`
        : "Ready";

    const steps = [
      {
        id: "readiness",
        num: 1,
        title: "Check devices & readiness",
        desc: "Review detected phones, ADB status, and setup checks.",
        status: readinessStatus,
        done: readinessDone,
        action: "farm-readiness",
      },
      {
        id: "avds",
        num: 2,
        title: "Virtual devices (AVDs)",
        desc: "Skip if using a physical phone, or manage emulators.",
        status: avdStatus,
        done: avdDone,
        action: "farm-avds",
      },
      {
        id: "appium",
        num: 3,
        title: "Connect Appium",
        desc: "Start or inspect local Appium before running plans.",
        status: appiumStatus,
        done: appiumDone,
        action: "farm-appium",
      },
      {
        id: "canvas",
        num: 4,
        title: "Open or create a plan",
        desc: "Arrange actions and blueprints on the Canvas board.",
        status: planStatus,
        done: planDone,
        action: "open-canvas",
      },
    ];
    return { steps, doneCount: steps.filter((s) => s.done).length };
  }

  function renderInfoPopover({ sectionId, infoLabel, details = [] }) {
    if (!details.length) return "";
    const detailRows = details.map((item) => `
      <div class="hm-info-row">
        <span class="hm-info-lbl">${esc(item.label)}</span>
        <span class="hm-info-val" data-hm-stat="${esc(item.key)}">${esc(item.value)}</span>
      </div>`).join("");
    return `<div class="hm-stat-more">
      <button type="button" class="hm-info-btn" data-hm-info="${esc(sectionId)}" aria-expanded="false" aria-controls="hm-info-${esc(sectionId)}" aria-label="More ${esc(infoLabel)} counts" title="More ${esc(infoLabel)} counts">
        <span class="hm-info-glyph" aria-hidden="true">i</span>
      </button>
      <div class="hm-info-pop" id="hm-info-${esc(sectionId)}" role="group" aria-label="${esc(infoLabel)} details" hidden>
        ${detailRows}
      </div>
    </div>`;
  }

  function renderFeaturedCard(rows) {
    const selected = rows.find((r) => r.id === selectedScenarioId) || rows[0] || null;
    if (selected && selected.id !== selectedScenarioId) {
      selectedScenarioId = selected.id;
    }

    if (!selected) {
      if (scenariosError || runsError) {
        return `<section class="hm-panel hm-featured is-empty" aria-label="Resume work">
          <div class="hm-featured-copy">
            <h2 class="hm-featured-title">Could not load scenarios</h2>
            <p class="hm-featured-desc">Saved scenarios or run history could not be reached. Retry to refresh your workspace.</p>
            <div class="hm-featured-badge-row">
              <span class="hm-run-badge is-bad">Load failed</span>
            </div>
          </div>
          <div class="hm-featured-actions">
            <button type="button" class="hm-btn is-primary" data-hm-action="retry-load">
              <span>Retry</span>
            </button>
            <button type="button" class="hm-btn" data-hm-action="open-library">
              <span>Browse Library</span>
              <span class="hm-btn-arrow" aria-hidden="true">&#8594;</span>
            </button>
          </div>
        </section>`;
      }
      const draftCount = Array.isArray(state.scenario?.nodes) ? state.scenario.nodes.length : 0;
      const draftDetail = draftCount > 0 ? state.scenario : null;
      const draftModel = draftDetail ? buildWorkflowDiagramModel(draftDetail, null) : null;
      const draftTitle = draftCount > 0
        ? String(state.scenario?.name || "Current draft")
        : "No saved scenarios yet";
      const draftDesc = draftCount > 0
        ? `${draftCount} ${draftCount === 1 ? "step" : "steps"} in your active Build draft. Save or run when ready.`
        : "Build your first visual workflow or browse reusable blueprints in Library.";
      return `<section class="hm-panel hm-featured${draftModel ? "" : " is-empty"}" aria-label="Resume work">
        <div class="hm-featured-copy">
          <h2 class="hm-featured-title">${esc(draftTitle)}</h2>
          <p class="hm-featured-desc">${esc(draftDesc)}</p>
          <div class="hm-featured-badge-row">
            <span class="hm-run-badge">${esc(draftCount > 0 ? "Unsaved draft" : "Ready to start")}</span>
          </div>
        </div>
        ${draftModel ? `<div class="hm-featured-diagram">${renderWorkflowSvg(draftModel, esc)}</div>` : ""}
        <div class="hm-featured-actions">
          <button type="button" class="hm-btn is-primary" data-hm-action="open-canvas">
            <span>Open in Build</span>
            <span class="hm-btn-arrow" aria-hidden="true">&#8594;</span>
          </button>
          <button type="button" class="hm-btn" data-hm-action="open-library">
            <span>Browse Library</span>
            <span class="hm-btn-arrow" aria-hidden="true">&#8594;</span>
          </button>
        </div>
      </section>`;
    }

    const latestRun = selected.latestRun || null;
    const runClass = classifyRun(latestRun);
    const badgeCls = runClass.pillClass ? `hm-run-badge ${runClass.pillClass}` : "hm-run-badge";
    const badgeText = runBadgeDetailText(latestRun);

    const activeMatches = state.scenario?.id === selected.id && Array.isArray(state.scenario?.nodes) && state.scenario.nodes.length > 0;
    const detail = activeMatches ? state.scenario : scenarioDetailCache.get(selected.id);
    const runDetail = latestRun?.id ? runDetailCache.get(String(latestRun.id)) : null;
    const diagramModel = detail ? buildWorkflowDiagramModel(detail, runDetail) : null;

    const descText = String(
      detail?.description ||
      latestRun?.summary ||
      (selected.nodeCount > 0
        ? `${selected.nodeCount} ${selected.nodeCount === 1 ? "step" : "steps"}${latestRun?.devices?.length ? ` across ${latestRun.devices.length} ${latestRun.devices.length === 1 ? "phone" : "phones"}` : ""}.`
        : "Open in Build to inspect steps or review recorded results in Journal.")
    ).trim();

    const scnFailed = failedDetailIds.has(`scn:${selected.id}`);
    let diagramHtml = "";
    if (diagramModel) {
      diagramHtml = renderWorkflowSvg(diagramModel, esc);
    } else if (scnFailed) {
      diagramHtml = `<div class="hm-featured-empty-diagram">
        <strong>Workflow preview unavailable</strong>
        <span>Could not load scenario details.</span>
        <button type="button" class="hm-pill-btn" data-hm-action="retry-load">Retry</button>
      </div>`;
    } else if (inflightDetails.has(`scn:${selected.id}`) || (loadingStats && !selected.deleted && !activeMatches)) {
      diagramHtml = `<div class="hm-featured-empty-diagram"><span>Loading workflow preview…</span></div>`;
    } else if (!selected.deleted && !scenarioDetailCache.has(selected.id) && !activeMatches) {
      diagramHtml = `<div class="hm-featured-empty-diagram"><span>Loading workflow preview…</span></div>`;
    } else {
      diagramHtml = `<div class="hm-featured-empty-diagram">
        <strong>${esc(selected.nodeCount > 0 ? `${selected.nodeCount} recorded ${selected.nodeCount === 1 ? "step" : "steps"}` : "No workflow steps yet")}</strong>
        <span>${esc(selected.deleted ? "Scenario definition was removed; run record preserved." : "Open in Build to inspect or add steps.")}</span>
      </div>`;
    }

    const openCanvasBtn = (isPrimary) => {
      const cls = isPrimary ? "hm-btn is-primary" : "hm-btn";
      if (selected.deleted) {
        return `<button type="button" class="${cls}" data-hm-action="open-canvas" data-scenario-id="${esc(selected.id)}" disabled title="Scenario deleted" aria-label="Scenario deleted">
          <span>Scenario deleted</span>
        </button>`;
      }
      return `<button type="button" class="${cls}" data-hm-action="open-canvas" data-scenario-id="${esc(selected.id)}">
          <span>Open in Build</span>
          <span class="hm-btn-arrow" aria-hidden="true">&#8594;</span>
        </button>`;
    };

    const primaryAction = latestRun
      ? `<button type="button" class="hm-btn is-primary" data-hm-action="review-featured-journal" data-run-id="${esc(latestRun.id)}">
          <span>Review in Journal</span>
          <span class="hm-btn-arrow" aria-hidden="true">&#8594;</span>
        </button>`
      : openCanvasBtn(true);

    const secondaryAction = latestRun
      ? openCanvasBtn(false)
      : `<button type="button" class="hm-btn" data-hm-action="open-journal">
          <span>Open Journal</span>
          <span class="hm-btn-arrow" aria-hidden="true">&#8594;</span>
        </button>`;

    return `<section class="hm-panel hm-featured" aria-label="Selected scenario">
      <div class="hm-featured-copy">
        <h2 class="hm-featured-title">${esc(selected.name)}</h2>
        <p class="hm-featured-desc">${esc(descText)}</p>
        <div class="hm-featured-badge-row">
          <span class="${badgeCls}">${esc(badgeText)}</span>
          ${latestRun?.is_synthetic_simulation ? `<span class="hm-pill is-warn">Synthetic</span>` : ""}
        </div>
      </div>
      <div class="hm-featured-diagram">${diagramHtml}</div>
      <div class="hm-featured-actions">
        ${primaryAction}
        ${secondaryAction}
      </div>
    </section>`;
  }

  function renderBenchCard() {
    const allDevs = getMergedDevices();
    const connectedCount = allDevs.filter((d) => d.isConnected).length;
    const shown = allDevs.slice(0, MAX_BENCH_ROWS);
    const pillClass = devicesError && !shown.length ? "hm-pill is-bad" : (connectedCount > 0 ? "hm-pill is-good" : "hm-pill");
    const pillLabel = devicesError && !shown.length
      ? "Status unavailable"
      : (connectedCount === 1 ? "1 phone connected" : `${connectedCount} phones connected`);

    const benchErrNotice = devicesError && shown.length
      ? `<div class="hm-empty-box" role="alert" style="flex:0 0 auto;margin-bottom:8px;flex-direction:row;align-items:center;justify-content:space-between">
          <span><span class="hm-pill is-bad">Load failed</span> Could not refresh bench devices.</span>
          <button type="button" class="hm-pill-btn" data-hm-action="retry-load">Retry</button>
        </div>`
      : "";

    let bodyHtml = "";
    if (!shown.length && devicesError) {
      bodyHtml = `<div class="hm-empty-box" role="alert">
        <strong><span class="hm-pill is-bad">Load failed</span> Could not load bench devices</strong>
        <span>Device Manager records could not be reached. Check that the local server is running and retry.</span>
        <button type="button" class="hm-pill-btn" data-hm-action="retry-load">Retry</button>
      </div>`;
    } else if (!shown.length) {
      bodyHtml = `<div class="hm-empty-box">
        <strong>${loadingStats ? "Checking connected phones…" : "No phones on your bench yet"}</strong>
        <span>${loadingStats ? "Scanning Device Manager records." : "Connect a physical phone by USB/Wi-Fi or start a virtual device in Device Manager."}</span>
        <button type="button" class="hm-pill-btn" data-hm-action="open-farm">Open Device Manager &#8594;</button>
      </div>`;
    } else {
      bodyHtml = `<div class="hm-bench-list" role="list" aria-label="Bench handsets">${shown.map((d) => {
        const hasBatt = d.batteryPct !== null;
        const fillCls = hasBatt
          ? (d.batteryPct <= 12 ? " is-bad" : d.batteryPct <= 25 ? " is-warn" : "")
          : "";
        const battHtml = hasBatt
          ? `<div class="hm-battery" aria-label="Battery ${d.batteryPct}%${d.charging ? ", charging" : ""}">
              <div class="hm-battery-top">${batteryIconSvg(d.batteryPct, d.charging)}<span>${d.batteryPct}%</span></div>
              <div class="hm-battery-track" role="progressbar" aria-valuenow="${d.batteryPct}" aria-valuemin="0" aria-valuemax="100">
                <div class="hm-battery-fill${fillCls}" style="width:${d.batteryPct}%"></div>
              </div>
            </div>`
          : `<div class="hm-battery" aria-label="Battery not reported">
              <div class="hm-battery-top is-na"><span>—</span></div>
            </div>`;
        const statusPillCls = d.statusClass ? `hm-pill ${d.statusClass}` : "hm-pill";
        const statusGlyph = d.statusClass === "is-good" ? "&#10003; " : "";
        return `<button type="button" class="hm-device-row" role="listitem" data-hm-action="open-device" data-device-id="${esc(d.id)}" title="Open ${esc(d.alias)} in Device Manager">
          <span class="hm-device-icon ${esc(d.iconClass)}">${phoneSvg(d.isVirtual)}</span>
          <span class="hm-device-main">
            <span class="hm-device-name">${esc(d.alias)}</span>
            <span class="hm-device-meta">
              <span class="hm-transport">${transportIconSvg(d.transport)}${esc(d.transport)}</span>
              <span class="${statusPillCls}">${statusGlyph}${esc(d.statusText)}</span>
            </span>
          </span>
          <span class="hm-device-divider" aria-hidden="true"></span>
          ${battHtml}
          <span class="hm-row-chev" aria-hidden="true">&#8250;</span>
        </button>`;
      }).join("")}</div>`;
    }

    const overflowNote = allDevs.length > shown.length
      ? `<div class="hm-bench-foot">
          <span>Showing ${shown.length} of ${allDevs.length} devices</span>
          <button type="button" class="hm-text-link" data-hm-action="open-farm">Manage all &#8594;</button>
        </div>`
      : "";

    return `<section class="hm-panel" aria-labelledby="hm-bench-heading">
      <div class="hm-panel-head is-compact">
        <h2 id="hm-bench-heading" class="hm-panel-title">Bench</h2>
        <span class="${pillClass}"><span class="hm-dot" aria-hidden="true"></span>${esc(pillLabel)}</span>
      </div>
      ${benchErrNotice}
      ${bodyHtml}
      ${overflowNote}
    </section>`;
  }

  function renderRecentScenariosCard(rows) {
    const shown = rows.slice(0, MAX_RECENT_SCENARIOS);
    const recentLoadFailed = scenariosError || runsError;
    const recentErrNotice = recentLoadFailed && shown.length
      ? `<div class="hm-empty-box" role="alert" style="flex:0 0 auto;margin-bottom:8px;flex-direction:row;align-items:center;justify-content:space-between">
          <span><span class="hm-pill is-bad">Load failed</span> Could not refresh ${scenariosError && runsError ? "scenarios and run history" : scenariosError ? "scenarios" : "run history"}.</span>
          <button type="button" class="hm-pill-btn" data-hm-action="retry-load">Retry</button>
        </div>`
      : "";
    let contentHtml = "";
    if (!shown.length && recentLoadFailed) {
      contentHtml = `<div class="hm-empty-box" role="alert">
        <strong><span class="hm-pill is-bad">Load failed</span> Could not load recent scenarios</strong>
        <span>${esc(scenariosError && runsError ? "Saved scenarios and run history could not be reached." : scenariosError ? "Saved scenarios could not be reached." : "Run history could not be reached.")}</span>
        <button type="button" class="hm-pill-btn" data-hm-action="retry-load">Retry</button>
      </div>`;
    } else if (!shown.length) {
      contentHtml = `<div class="hm-empty-box">
        <strong>${loadingStats ? "Loading scenarios…" : "No recent scenarios yet"}</strong>
        <span>${loadingStats ? "Fetching saved scenarios and run history." : "Saved scenarios and their run history will appear here once you build or run a plan."}</span>
        <button type="button" class="hm-pill-btn" data-hm-action="open-library">Browse Library &#8594;</button>
      </div>`;
    } else {
      const tbodyHtml = shown.map((row) => {
        const isSel = row.id === selectedScenarioId;
        const latest = row.latestRun;
        const lClass = classifyRun(latest);
        const runPill = latest
          ? `<span class="hm-pill ${esc(lClass.pillClass)}">${lClass.glyph ? `${esc(lClass.glyph)} ` : ""}${esc(formatRunLabel(latest))}</span>`
          : `<span class="hm-pill">Unrun</span>`;
        const histHtml = row.recentRuns.length
          ? `<div class="hm-history-strip" aria-label="Last ${row.recentRuns.length} runs">${row.recentRuns.map((r) => {
            const c = classifyRun(r);
            const cls = c.kind === "pass" ? "is-pass" : c.kind === "fail" ? "is-fail" : c.kind === "warn" ? "is-warn" : "";
            return `<span class="hm-hist-chip ${cls}" title="${esc(`${formatRunLabel(r)} · ${c.label}`)}">${esc(c.glyph || "·")}</span>`;
          }).join("")}</div>`
          : `<span class="hm-hist-empty">No runs yet</span>`;
        const updatedLabel = formatRelativeTime(row.updatedAt);

        return `<tr class="hm-scn-row${isSel ? " is-selected" : ""}" data-hm-select-scn="${esc(row.id)}" tabindex="0" aria-selected="${isSel ? "true" : "false"}">
          <td>
            <span class="hm-scn-name">${esc(row.name)}</span>
            <span class="hm-scn-sub">${esc(row.subtitle)}</span>
          </td>
          <td>${runPill}</td>
          <td>${histHtml}</td>
          <td><span class="hm-updated">${esc(updatedLabel)}</span></td>
          <td><span class="hm-row-chev" aria-hidden="true">&#8250;</span></td>
        </tr>`;
      }).join("");

      contentHtml = `<div class="hm-table-wrap">
        <table class="hm-scn-table" aria-label="Recent scenarios">
          <colgroup>
            <col class="hm-col-scenario">
            <col class="hm-col-lastrun">
            <col class="hm-col-history">
            <col class="hm-col-updated">
            <col class="hm-col-chev">
          </colgroup>
          <thead>
            <tr>
              <th scope="col">Scenario</th>
              <th scope="col">Last run</th>
              <th scope="col">Run history (latest 10)</th>
              <th scope="col">Updated</th>
              <th scope="col" aria-label="Select"></th>
            </tr>
          </thead>
          <tbody>${tbodyHtml}</tbody>
        </table>
      </div>`;
    }

    return `<section class="hm-panel hm-recent-panel" aria-labelledby="hm-recent-heading">
      <div class="hm-panel-head">
        <div class="hm-panel-title-wrap">
          <h2 id="hm-recent-heading" class="hm-panel-title">Recent scenarios</h2>
          <p class="hm-panel-sub">Your latest runs across scenarios, with results and history.</p>
        </div>
        <button type="button" class="hm-pill-btn" data-hm-action="open-library">
          <span>All scenarios</span>
          <span aria-hidden="true">&#8594;</span>
        </button>
      </div>
      ${recentErrNotice}
      ${contentHtml}
    </section>`;
  }

  function renderQuickActionsCard() {
    const savedScenariosCount = Array.isArray(scenariosList)
      ? scenariosList.length
      : (Array.isArray(state.savedScenarios) ? state.savedScenarios.length : 0);
    const blueprintsCount = Array.isArray(state.blueprints) ? state.blueprints.length : 0;
    const draftStepsCount = Array.isArray(state.scenario?.nodes) ? state.scenario.nodes.length : 0;

    const farmOpts = { loading: loadingStats, unavailable: farmError };
    const libOpts = { loading: loadingStats, unavailable: libraryError };
    const jrnOpts = { loading: loadingStats, unavailable: journalError };

    const farmReadyVal = formatCount(farmError ? null : farmSummary?.ready, farmOpts);
    const farmDevicesVal = formatCount(farmError ? null : farmSummary?.total, farmOpts);
    const farmVirtualVal = formatCount(farmError ? null : farmSummary?.virtual, farmOpts);
    const libScenariosRaw = libraryError ? null : (librarySummary?.scenarios ?? (scenariosError ? null : savedScenariosCount));
    const libBlueprintsRaw = libraryError ? null : (librarySummary?.blueprints ?? blueprintsCount);
    const libDatasetsRaw = libraryError ? null : (librarySummary?.datasets ?? 0);
    const libScenariosVal = formatCount(libScenariosRaw, libOpts);
    const libBlueprintsVal = formatCount(libBlueprintsRaw, libOpts);
    const libDatasetsVal = formatCount(libDatasetsRaw, libOpts);
    const jrnTotalVal = formatCount(journalError ? null : journalSummary?.total, jrnOpts);
    const jrnUnreviewedVal = formatCount(journalError ? null : journalSummary?.unreviewed, jrnOpts);
    const jrnConfirmedVal = formatCount(journalError ? null : journalSummary?.confirmed, jrnOpts);

    const actions = [
      {
        id: "farm",
        action: "open-farm",
        logo: "/assets/device-manager-mark.png",
        w: 231,
        h: 96,
        title: "Device Manager",
        desc: "Set up, check, and control devices.",
        statKey: "farm-ready",
        statVal: farmReadyVal !== "—" ? `${farmReadyVal} ready` : "",
        details: [
          { key: "farm-ready", label: "Ready", value: farmReadyVal },
          { key: "farm-total", label: "Phones", value: farmDevicesVal },
          { key: "farm-virtual", label: "Virtual", value: farmVirtualVal },
        ],
      },
      {
        id: "library",
        action: "open-library",
        logo: "/assets/library-mark.png",
        w: 230,
        h: 96,
        title: "Library",
        desc: "Browse scenarios and test datasets.",
        statKey: "library-scenarios",
        statVal: !libraryError && toCount(libScenariosRaw) > 0 ? `${libScenariosVal} saved` : "",
        details: [
          { key: "library-scenarios", label: "Scenarios", value: libScenariosVal },
          { key: "library-blueprints", label: "Blueprints", value: libBlueprintsVal },
          { key: "library-datasets", label: "Datasets", value: libDatasetsVal },
        ],
      },
      {
        id: "build",
        action: "open-canvas",
        logo: "/assets/canvas-mark.png",
        w: 178,
        h: 96,
        title: "Build",
        desc: "Assemble plans and run steps.",
        statKey: "canvas-draft",
        statVal: draftStepsCount > 0 ? `${draftStepsCount} draft` : "",
        details: [
          { key: "canvas-plans", label: "Saved plans", value: scenariosError ? "—" : String(savedScenariosCount) },
          { key: "canvas-draft", label: "Draft steps", value: String(draftStepsCount) },
        ],
      },
      {
        id: "journal",
        action: "open-journal",
        logo: "/assets/journal-mark.png",
        w: 229,
        h: 96,
        title: "Journal",
        desc: "Review runs, notes, and reports.",
        statKey: "journal-unreviewed",
        statVal: toCount(journalSummary?.unreviewed) > 0 ? `${jrnUnreviewedVal} to review` : "",
        details: [
          { key: "journal-total", label: "Entries", value: jrnTotalVal },
          { key: "journal-unreviewed", label: "Unreviewed", value: jrnUnreviewedVal },
          { key: "journal-confirmed", label: "Confirmed", value: jrnConfirmedVal },
        ],
      },
    ];

    const itemsHtml = actions.map((item) => `
      <div class="hm-quick-item">
        <button type="button" class="hm-quick-btn" data-hm-action="${esc(item.action)}">
          <img class="hm-quick-logo" src="${esc(item.logo)}" alt="" width="${item.w}" height="${item.h}">
          <span class="hm-quick-copy">
            <span class="hm-quick-title-line">
              <span class="hm-quick-title">${esc(item.title)}</span>
              ${item.statVal ? `<span class="hm-quick-stat" data-hm-stat="${esc(item.statKey)}">${esc(item.statVal)}</span>` : ""}
            </span>
            <span class="hm-quick-desc">${esc(item.desc)}</span>
          </span>
          <span class="hm-quick-arrow" aria-hidden="true">&#8594;</span>
        </button>
        ${renderInfoPopover({ sectionId: item.id, infoLabel: item.title, details: item.details })}
      </div>`).join("");

    return `<section class="hm-panel" aria-labelledby="hm-quick-heading">
      <div class="hm-panel-head">
        <div class="hm-panel-title-wrap">
          <h2 id="hm-quick-heading" class="hm-panel-title">Quick actions</h2>
          <p class="hm-panel-sub">Jump to key workspaces.</p>
        </div>
      </div>
      <div class="hm-quick-list" role="group" aria-label="PUMA workspaces">${itemsHtml}</div>
    </section>`;
  }

  function render() {
    const mount = getMount();
    if (!mount) return;
    syncTheme();

    const showHome = readShowHomePreference();
    const version = String(state.config?.app_version || "").trim();
    const isPreview = Boolean(state.config?.preview);
    const versionPill = version
      ? `<span class="hm-meta-pill">${esc(version.startsWith("v") ? version : `v${version}`)}</span>`
      : "";
    const previewPill = isPreview
      ? `<span class="hm-meta-pill is-warn">${esc(state.config?.rehearsal_available ? "Demo mode" : "Preview mode")}</span>`
      : "";

    const rows = getScenarioRows();
    const featuredHtml = renderFeaturedCard(rows);
    const benchHtml = renderBenchCard();
    const recentHtml = renderRecentScenariosCard(rows);
    const quickHtml = renderQuickActionsCard();

    const { steps, doneCount } = computeChecklist();
    const checklistHtml = steps.map((step) => {
      const pillCls = step.done ? "hm-pill is-good" : "hm-pill";
      const numText = step.done ? "&#10003;" : String(step.num);
      return `<button type="button" class="hm-step${step.done ? " is-done" : ""}" data-hm-action="${esc(step.action)}">
        <span class="hm-step-top">
          <span class="hm-step-num" aria-hidden="true">${numText}</span>
          <span class="${pillCls}">${esc(step.status)}</span>
        </span>
        <span class="hm-step-title">${esc(step.title)}</span>
        <span class="hm-step-desc">${esc(step.desc)}</span>
      </button>`;
    }).join("");

    const settingsLink = onOpenSettings
      ? `<button type="button" class="hm-text-link" data-hm-action="open-settings">Settings</button>`
      : "";

    mount.innerHTML = `
      <div class="hm-shell">
        <div class="hm-header">
          <div class="hm-heading-block">
            <div class="hm-brand-line">
              <img class="hm-header-logo" src="/assets/home-mark.png" alt="PUMA Home" width="268" height="112">
              <p class="hm-eyebrow">PUMA Home</p>
            </div>
            <h1 class="hm-title">Resume work</h1>
            <p class="hm-subtitle">Continue your latest work, run scenarios, and review results across your connected phones.</p>
          </div>
          <div class="hm-header-controls">
            ${previewPill}
            ${versionPill}
            <label class="hm-launch-toggle" title="Open Home automatically when PUMA launches">
              <input id="hm-show-home-toggle" type="checkbox"${showHome ? " checked" : ""}>
              <span>Show Home on launch</span>
            </label>
          </div>
        </div>

        <div class="hm-top-grid">
          ${featuredHtml}
          ${benchHtml}
        </div>

        <div class="hm-bottom-grid">
          ${recentHtml}
          ${quickHtml}
        </div>

        <div class="hm-footer-dock">
          <div class="hm-footer">
            <div class="hm-setup-summary">
              <h2 id="hm-setup-heading" class="hm-setup-label">Optional setup</h2>
              <span class="hm-pill${doneCount === steps.length ? " is-good" : ""}">${esc(`${doneCount} of ${steps.length} ready`)}</span>
              <button type="button" class="hm-setup-toggle" data-hm-action="toggle-setup" aria-expanded="${setupExpanded ? "true" : "false"}" aria-controls="hm-setup-panel">
                <span>${setupExpanded ? "Hide steps" : "Setup steps"}</span>
                <span aria-hidden="true">${setupExpanded ? "&#9652;" : "&#9662;"}</span>
              </button>
            </div>
            <div class="hm-footer-links">
              <span class="hm-footer-note">Local workspace only. Records stay on this computer.</span>
              ${settingsLink}
              <a class="hm-text-link" href="/help.html" target="_blank" rel="noopener">Help guide</a>
            </div>
          </div>

          <section id="hm-setup-panel" class="hm-setup" aria-labelledby="hm-setup-heading"${setupExpanded ? "" : " hidden"}>
            <div class="hm-setup-head">
              <p class="hm-setup-hint">Every workspace opens directly. Follow these steps when preparing a phone for automation.</p>
            </div>
            <div class="hm-checklist">${checklistHtml}</div>
          </section>
        </div>
      </div>
    `;

    bindMountEvents(mount);
    lastRendered = true;

    const selectedRow = rows.find((r) => r.id === selectedScenarioId);
    if (selectedRow) void ensureFeaturedDetails(selectedRow);
  }

  function selectScenario(scnId, { restoreFocus = false } = {}) {
    if (!scnId || scnId === selectedScenarioId) return;
    selectedScenarioId = scnId;
    failedDetailIds.delete(`scn:${scnId}`);
    const row = getScenarioRows().find((r) => r.id === scnId);
    if (row?.latestRun?.id) failedDetailIds.delete(`run:${String(row.latestRun.id)}`);
    render();
    if (restoreFocus) {
      const mount = getMount();
      const escId = typeof CSS !== "undefined" && typeof CSS.escape === "function" ? CSS.escape(scnId) : scnId.replace(/["\\]/g, "\\$&");
      const target = mount?.querySelector(`[data-hm-select-scn="${escId}"]`);
      target?.focus?.();
    }
  }

  function bindMountEvents(mount) {
    if (mount.dataset.hmBound === "1") return;
    mount.dataset.hmBound = "1";
    mount.addEventListener("click", (event) => {
      const infoBtn = event.target.closest("[data-hm-info]");
      if (infoBtn) {
        const willOpen = infoBtn.getAttribute("aria-expanded") !== "true";
        closeInfoPopovers(mount, { except: willOpen ? infoBtn : null });
        setInfoOpen(infoBtn, willOpen);
        return;
      }
      if (!event.target.closest(".hm-info-pop")) {
        closeInfoPopovers(mount);
      }

      const scnRow = event.target.closest("[data-hm-select-scn]");
      if (scnRow && !event.target.closest("[data-hm-action]")) {
        selectScenario(scnRow.dataset.hmSelectScn);
        return;
      }

      const btn = event.target.closest("[data-hm-action]");
      if (!btn) return;
      const action = btn.dataset.hmAction;
      if (action === "open-farm") {
        onOpenWorkspace("farm");
      } else if (action === "open-device") {
        const deviceId = btn.dataset.deviceId || "";
        onOpenWorkspace("farm", deviceId ? { deviceId } : {});
      } else if (action === "open-library") {
        onOpenLibrary();
      } else if (action === "open-canvas") {
        const scenarioId = btn.dataset.scenarioId || "";
        if (scenarioId) onOpenCanvas({ scenarioId });
        else onOpenCanvas();
      } else if (action === "retry-load") {
        void refreshStats({ force: true });
      } else if (action === "open-journal") {
        onOpenJournal();
      } else if (action === "review-featured-journal") {
        const runId = btn.dataset.runId || "";
        onOpenJournal(runId ? { runId } : {});
      } else if (action === "farm-readiness") {
        onOpenFarmTab("readiness");
      } else if (action === "farm-avds") {
        onOpenFarmTab("avds");
      } else if (action === "farm-appium") {
        onOpenFarmTab("appium");
      } else if (action === "open-settings") {
        onOpenSettings?.();
      } else if (action === "toggle-setup") {
        setupExpanded = !setupExpanded;
        render();
        mount.querySelector('[data-hm-action="toggle-setup"]')?.focus?.();
      }
    });
    mount.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        const openBtn = mount.querySelector('.hm-info-btn[aria-expanded="true"]');
        if (openBtn) {
          closeInfoPopovers(mount, { restoreFocus: true });
          event.stopPropagation();
        }
        return;
      }
      if (event.key === "Enter" || event.key === " ") {
        const scnRow = event.target.closest?.("[data-hm-select-scn]");
        if (scnRow && event.target === scnRow) {
          event.preventDefault();
          selectScenario(scnRow.dataset.hmSelectScn, { restoreFocus: true });
        }
      }
    });
    mount.addEventListener("change", (event) => {
      const input = event.target;
      if (input && input.id === "hm-show-home-toggle") {
        writeShowHomePreference(Boolean(input.checked));
      }
    });
  }

  async function refreshStats({ force = false } = {}) {
    if (refreshInFlight || typeof api !== "function") return;
    if (!force && !statsDirty && lastStatsAt > 0 && (Date.now() - lastStatsAt) < SUMMARY_TTL_MS) {
      return;
    }
    refreshInFlight = true;
    loadingStats = true;
    farmError = false;
    devicesError = false;
    scenariosError = false;
    runsError = false;
    libraryError = false;
    journalError = false;
    failedDetailIds.clear();
    if (isOpen && (!lastRendered || force)) render();

    try {
      const [farmRes, devicesRes, scnRes, runsRes, libraryRes, journalRes] = await Promise.allSettled([
        api("farm/summary"),
        api("farm/devices"),
        api("scenarios"),
        api("scenario-runs?limit=120"),
        api("library/bootstrap"),
        api("journal?limit=1"),
      ]);

      let anyOk = false;
      if (farmRes.status === "fulfilled" && farmRes.value && typeof farmRes.value === "object") {
        farmSummary = farmRes.value;
        farmError = false;
        anyOk = true;
      } else {
        farmError = true;
      }

      if (devicesRes.status === "fulfilled" && Array.isArray(devicesRes.value?.devices)) {
        farmDevices = devicesRes.value.devices;
        devicesError = false;
        anyOk = true;
      } else {
        devicesError = true;
      }

      if (scnRes.status === "fulfilled" && Array.isArray(scnRes.value)) {
        scenariosList = scnRes.value;
        scenariosError = false;
        anyOk = true;
      } else {
        scenariosError = true;
      }

      if (runsRes.status === "fulfilled" && Array.isArray(runsRes.value?.items)) {
        scenarioRuns = runsRes.value.items;
        runsError = false;
        anyOk = true;
      } else {
        runsError = true;
      }

      if (libraryRes.status === "fulfilled" && libraryRes.value && typeof libraryRes.value === "object") {
        librarySummary = libraryRes.value.counts || null;
        libraryError = false;
        anyOk = true;
      } else {
        libraryError = true;
      }

      if (journalRes.status === "fulfilled" && journalRes.value && typeof journalRes.value === "object") {
        journalSummary = journalRes.value.summary || {
          total: Number(journalRes.value.total_rows ?? journalRes.value.filtered_total ?? 0),
          unreviewed: 0,
          confirmed: 0,
        };
        journalError = false;
        anyOk = true;
      } else {
        journalError = true;
      }

      if (anyOk && !farmError && !devicesError && !scenariosError && !runsError && !libraryError && !journalError) {
        lastStatsAt = Date.now();
        statsDirty = false;
      } else {
        statsDirty = true;
      }
    } finally {
      loadingStats = false;
      refreshInFlight = false;
      if (isOpen) render();
    }
  }

  async function open() {
    bindGlobalListeners();
    isOpen = true;
    const mount = getMount();
    if (mount) mount.hidden = false;
    syncTheme();
    render();
    await refreshStats();
  }

  function close() {
    isOpen = false;
    const mount = getMount();
    if (mount) mount.hidden = true;
  }

  bindGlobalListeners();

  return {
    open,
    close,
    refreshStats,
    invalidateCache: () => {
      statsDirty = true;
      scenarioDetailCache.clear();
      runDetailCache.clear();
      failedDetailIds.clear();
    },
    syncTheme,
    render,
    readShowHomePreference,
    writeShowHomePreference,
  };
}
