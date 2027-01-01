/**
 * PUMA Canvas × OpenVAL Journal — Row Renderer (`0.6.0-beta.2`)
 * Pure ESM, zero side effects on import.
 * Language: en-GB (artefact, colour, organise, behaviour).
 */

import * as iconRegistry from "/icons.js";

const DEFAULT_VERDICT_OPTIONS = [
  { key: "unreviewed", label: "Unreviewed" },
  { key: "confirmed", label: "Confirmed" },
  { key: "partial", label: "Partial" },
  { key: "failed", label: "Failed" },
  { key: "unable_to_confirm", label: "Unable" },
];

const DEFAULT_DIRECTIONS = {
  outbound: { arrow: "→", label: "Outbound", tone: "accent" },
  inbound: { arrow: "←", label: "Inbound", tone: "violet" },
  bidirectional: { arrow: "⇄", label: "Bidirectional", tone: "good" },
  local: { arrow: "●", label: "Local", tone: "slate" },
  system: { arrow: "⚙", label: "System", tone: "slate" },
};

const RELATION_LABELS = {
  precedes: "precedes",
  caused_by: "caused by",
  reply_to: "reply to",
  reacts_to: "reacts to",
  edits: "edits",
  deletes: "deletes",
  unsends: "unsends",
  forwards: "forwards",
  corroborates: "corroborates",
  deviates_from: "deviates from",
  part_of: "part of",
};

const PENCIL_ICON_SVG = '<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11.5 2.5a1.5 1.5 0 0 1 2.12 2.12L5.5 12.74 2 13.5l.76-3.5 8.74-7.5Z"/></svg>';

const FALLBACK_ANDROID_SVG = '<svg width="12" height="12" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M4.2 5.9a4.1 4.1 0 0 1 7.6 0H4.2Zm1.3-1.6a.45.45 0 1 0 0 .9.45.45 0 0 0 0-.9Zm5 0a.45.45 0 1 0 0 .9.45.45 0 0 0 0-.9ZM5.3 2.6l-.85-1.1a.28.28 0 0 1 .44-.34l.95 1.23a4.6 4.6 0 0 1 4.32 0l.95-1.23a.28.28 0 0 1 .44.34l-.85 1.1c.97.62 1.68 1.6 1.94 2.75H3.36c.26-1.15.97-2.13 1.94-2.75ZM3.5 6.8h9v4.7c0 .6-.48 1.08-1.08 1.08h-.57v1.8a.75.75 0 0 1-1.5 0v-1.8H6.65v1.8a.75.75 0 0 1-1.5 0v-1.8h-.57c-.6 0-1.08-.48-1.08-1.08V6.8Zm-1.7.1a.7.7 0 0 1 .7.7v3.3a.7.7 0 0 1-1.4 0V7.6a.7.7 0 0 1 .7-.7Zm12.4 0a.7.7 0 0 1 .7.7v3.3a.7.7 0 0 1-1.4 0V7.6a.7.7 0 0 1 .7-.7Z"/></svg>';
const FALLBACK_IOS_SVG = '<svg width="12" height="12" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M11.18 8.32c-.02-1.72 1.4-2.54 1.47-2.58-.8-1.17-2.05-1.33-2.49-1.35-1.06-.11-2.07.62-2.61.62-.54 0-1.37-.61-2.25-.59-1.16.02-2.22.67-2.82 1.71-1.2 2.08-.31 5.17.86 6.86.57.83 1.26 1.76 2.16 1.73.86-.03 1.19-.56 2.24-.56 1.04 0 1.34.56 2.25.54.93-.02 1.52-.84 2.09-1.67.66-.96.93-1.89.94-1.94-.02-.01-1.82-.7-1.84-2.77ZM9.48 3.24c.48-.58.8-1.38.71-2.18-.69.03-1.52.46-2.01 1.04-.44.51-.83 1.33-.73 2.11.77.06 1.55-.39 2.03-.97Z"/></svg>';

function resolvePlatformKey(entry) {
  const raw = String(
    entry?.platform
    || entry?.device_platform
    || entry?.os_name
    || (String(entry?.app_id || "").trim().toLowerCase().startsWith("ios_") ? "ios" : "android"),
  ).trim().toLowerCase();
  if (raw.includes("ios") || raw.includes("apple") || raw.includes("iphone") || raw.includes("ipad")) {
    return "ios";
  }
  return "android";
}

function compactAppColumnLabel(appLabel, entry) {
  const full = String(appLabel || "").trim();
  if (!full) return "";
  const platformKey = resolvePlatformKey(entry);
  if (platformKey === "ios") {
    const stripped = full.replace(/\s*\(iOS\)\s*$/i, "").trim();
    if (stripped) return stripped;
  } else if (platformKey === "android") {
    const stripped = full.replace(/\s*\(Android\)\s*$/i, "").trim();
    if (stripped) return stripped;
  }
  return full;
}

function renderPlatformBadge(entry, customPlatformLogo) {
  const platformKey = resolvePlatformKey(entry);
  const label = platformKey === "ios" ? "iOS" : "Android";
  const platFn = typeof customPlatformLogo === "function"
    ? customPlatformLogo
    : (typeof iconRegistry.platformLogo === "function" ? iconRegistry.platformLogo : null);
  if (platFn) {
    try {
      const html = platFn(entry?.platform || platformKey);
      if (typeof html === "string" && html.trim()) {
        return `<span class="ov-platform-icon is-${platformKey}" title="${label}" aria-hidden="true">${html}</span>`;
      }
    } catch {
      // Fall back to crisp inline SVG mark below.
    }
  }
  return `<span class="ov-platform-icon is-${platformKey}" title="${label}" aria-hidden="true">${platformKey === "ios" ? FALLBACK_IOS_SVG : FALLBACK_ANDROID_SVG}</span>`;
}

function formatClockOffset(offsetMs) {
  const n = Number(offsetMs || 0);
  if (!Number.isFinite(n) || Math.abs(n) <= 5000) return "";
  const sign = n >= 0 ? "+" : "−";
  const totalSec = Math.round(Math.abs(n) / 1000);
  const hours = Math.floor(totalSec / 3600);
  const mins = Math.floor((totalSec % 3600) / 60);
  const secs = totalSec % 60;
  if (hours > 0) return `${sign}${hours}h ${mins}m`;
  if (mins > 0) return secs > 0 ? `${sign}${mins}m ${secs}s` : `${sign}${mins}m`;
  return `${sign}${secs}s`;
}

function buildClockOffsetBadge(entry, esc) {
  const rawOffset = Number(entry?.device_clock_offset_ms || 0);
  const label = formatClockOffset(rawOffset);
  if (!label) return "";
  const direction = rawOffset > 0 ? "ahead of" : "behind";
  const absFormatted = label.replace(/^[+−]/, "");
  const msFormatted = `${rawOffset > 0 ? "+" : "−"}${Math.round(Math.abs(rawOffset))} ms`;
  const rawSrc = String(entry?.device_clock_source || "").trim().toLowerCase();
  const srcText = rawSrc === "manual" ? "entered manually" : (rawSrc === "adb" ? "read over ADB" : "source not recorded");
  const tip = `Phone clock is ${absFormatted} ${direction} PC reference time (${msFormatted}; ${srcText}). Date & time (Journal) and Phone date & time are kept separately.`;
  return `<span class="ov-clock-offset-chip" data-ov-clock-offset="${esc(Math.round(rawOffset))}" title="${esc(tip)}" aria-label="${esc(tip)}">Clock ${esc(label)}</span>`;
}

function lookupColumnWidth(columnWidths, colId) {
  if (!columnWidths || !colId) return null;
  const aliases = [colId];
  if (colId === "ts") aliases.push("timestamp");
  else if (colId === "timestamp") aliases.push("ts");
  else if (colId === "phone") aliases.push("device");
  else if (colId === "device") aliases.push("phone");
  else if (colId === "review") aliases.push("verdict");
  else if (colId === "verdict") aliases.push("review");

  for (const key of aliases) {
    const raw = typeof columnWidths.get === "function"
      ? columnWidths.get(key)
      : (Object.prototype.hasOwnProperty.call(columnWidths, key) ? columnWidths[key] : undefined);
    if (raw === undefined || raw === null || raw === "") continue;
    const n = Number(raw);
    if (Number.isFinite(n) && n > 0) return Math.round(n);
  }
  return null;
}

const EVIDENCE_GROUPS = [
  {
    key: "image",
    singular: "screenshot",
    plural: "screenshots",
    svg: '<svg class="ov-ev-svg" width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="3" width="12" height="10" rx="1.75"/><circle cx="6" cy="6.75" r="1.25"/><path d="M2.5 11.5l3.2-3 2.4 2.2 2-1.8 3.4 2.8"/></svg>',
  },
  {
    key: "log",
    singular: "log file",
    plural: "log files",
    svg: '<svg class="ov-ev-svg" width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="2" width="10" height="12" rx="1.5"/><path d="M5.5 5.5h5M5.5 8h5M5.5 10.5h3"/></svg>',
  },
  {
    key: "code",
    singular: "XML/JSON dump",
    plural: "XML/JSON dumps",
    svg: '<svg class="ov-ev-svg" width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5.75 4.5L2.5 8l3.25 3.5"/><path d="M10.25 4.5L13.5 8l-3.25 3.5"/><path d="M9 3.5L7 12.5"/></svg>',
  },
  {
    key: "file",
    singular: "artefact",
    plural: "artefacts",
    svg: '<svg class="ov-ev-svg" width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9.5 2H4.5A1.5 1.5 0 003 3.5v9A1.5 1.5 0 004.5 14h7a1.5 1.5 0 001.5-1.5V5.5L9.5 2z"/><path d="M9.5 2v3.5H13"/></svg>',
  },
];

const IGNORED_PARAM_KEYS = new Set([
  "observation_subtype",
  "internal_id",
  "raw",
  "raw_payload",
  "screenshot",
  "image_data",
  "base64",
  "error",
  "error_message",
  "err",
  "failure_reason",
  "stderr",
  "exception",
  "device_snapshot",
  "retrospective",
]);

function fallbackEsc(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function fileBasename(rawPath) {
  const parts = String(rawPath || "").split(/[\\/]/);
  return parts[parts.length - 1] || String(rawPath || "");
}

function fileExt(rawPath) {
  const s = String(rawPath || "").trim().toLowerCase();
  const idx = s.lastIndexOf(".");
  return idx >= 0 ? s.slice(idx) : "";
}

function classifyEvidenceKind(ref) {
  const kind = String(ref?.kind || ref?.type || "").toLowerCase();
  const ext = fileExt(ref?.path || ref?.filename || "");

  if (
    kind === "screenshot" ||
    kind === "image" ||
    kind === "photo" ||
    kind === "screen" ||
    ext === ".png" ||
    ext === ".jpg" ||
    ext === ".jpeg" ||
    ext === ".webp" ||
    ext === ".gif"
  ) {
    return "image";
  }

  if (
    kind === "xml" ||
    kind === "hierarchy" ||
    kind === "json" ||
    kind === "jsonl" ||
    kind === "ui_dump" ||
    kind === "uiautomator" ||
    ext === ".xml" ||
    ext === ".json" ||
    ext === ".jsonl"
  ) {
    return "code";
  }

  if (
    kind === "gtl" ||
    kind === "log" ||
    kind === "text" ||
    kind === "txt" ||
    kind === "logcat" ||
    ext === ".log" ||
    ext === ".txt" ||
    ext === ".gtl" ||
    ext === ".csv"
  ) {
    return "log";
  }

  return "file";
}

function lookupMapOrObj(store, key) {
  if (!store || !key) return undefined;
  if (typeof store.get === "function") return store.get(key);
  return Object.prototype.hasOwnProperty.call(store, key) ? store[key] : undefined;
}

function fallbackDisplayId(entry) {
  const n = Number(entry?.seq);
  if (Number.isFinite(n) && n > 0) return `JRN-${String(Math.trunc(n)).padStart(4, "0")}`;
  const raw = String(entry?.id || "").replace(/^je-/, "");
  return `JRN-${raw.slice(0, 6).toUpperCase() || "0000"}`;
}

function resolveEff(effObj, key, entry, fallbackFn) {
  if (effObj && Object.prototype.hasOwnProperty.call(effObj, key)) {
    const val = effObj[key];
    if (typeof val === "function") return val(entry);
    if (val !== undefined) return val;
  }
  return fallbackFn(entry);
}

function formatParamKey(key) {
  const clean = String(key || "").trim();
  if (!clean) return "";
  if (clean.toLowerCase() === "url") return "URL";
  if (clean.toLowerCase() === "uri") return "URI";
  if (clean.toLowerCase() === "sms") return "SMS";
  const words = clean.replace(/[_-]+/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function truncateText(str, maxLen = 56) {
  const s = String(str ?? "").replace(/\s+/g, " ").trim();
  if (s.length <= maxLen) return s;
  return `${s.slice(0, maxLen - 1)}…`;
}

function formatRichParamValue(rawVal, maxLen = 64) {
  if (rawVal === null || rawVal === undefined || rawVal === "") return "";
  if (Array.isArray(rawVal)) {
    const items = rawVal
      .map((item) => (item && typeof item === "object" ? (item.name || item.display_name || item.filename || item.path || "") : String(item ?? "")))
      .map((s) => s.trim())
      .filter(Boolean);
    return items.length ? truncateText(items.join(", "), maxLen) : "";
  }
  if (typeof rawVal === "object") return "";
  return truncateText(String(rawVal), maxLen);
}

function summarizeParams(params) {
  if (!params || typeof params !== "object" || Array.isArray(params)) return [];
  const parts = [];
  const priorityOrder = [
    "conversation", "recipient", "recipients", "contact", "chat", "group", "to", "phone_number", "target",
    "message", "message_text", "text", "body", "caption", "content", "subject",
    "attachment", "attachments", "file", "filename", "media", "image", "video", "audio",
    "url_string", "url", "uri", "query", "ssid", "call_type", "duration",
  ];
  const seen = new Set();
  for (const key of priorityOrder) {
    if (!Object.prototype.hasOwnProperty.call(params, key)) continue;
    const valStr = formatRichParamValue(params[key], 56);
    if (!valStr) continue;
    seen.add(key);
    const label = formatParamKey(key);
    parts.push({ key: label, value: valStr, full: `${label}: ${String(params[key] ?? "").replace(/\s+/g, " ").trim()}` });
    if (parts.length >= 4) return parts;
  }
  for (const [rawKey, rawVal] of Object.entries(params)) {
    const low = String(rawKey).toLowerCase();
    if (seen.has(rawKey) || IGNORED_PARAM_KEYS.has(low)) continue;
    const valStr = formatRichParamValue(rawVal, 48);
    if (!valStr) continue;
    const label = formatParamKey(rawKey);
    parts.push({ key: label, value: valStr, full: `${label}: ${String(rawVal ?? "").replace(/\s+/g, " ").trim()}` });
    if (parts.length >= 4) break;
  }
  return parts;
}

function resolveRunStepMeta(entry) {
  const entryKind = String(entry?.entry_kind || "").trim().toLowerCase();
  const runId = String(entry?.scenario_run_id || entry?.run_id || "").trim();
  const scenarioId = String(entry?.scenario_id || "").trim();
  const stepId = String(entry?.node_id || entry?.step_id || "").trim();
  const scenarioName = String(entry?.scenario_name || "").trim();
  const isAutomated = Boolean(runId && entryKind !== "manual_activity" && entryKind !== "lifecycle_event");
  if (!isAutomated) {
    return { isAutomated: false, runId: "", scenarioId: "", stepId: "", label: "Manual", title: "Recorded manually" };
  }
  const explicitStepNum = Number(entry?.step_number);
  let label = "";
  if (Number.isFinite(explicitStepNum) && explicitStepNum > 0) {
    label = `Step ${Math.trunc(explicitStepNum)} · Run`;
  } else if (stepId) {
    const m = stepId.match(/(?:^|[_-])(?:step|s|n|node)[_-]?(\d+)$/i);
    if (m) {
      label = `Step ${Number(m[1])} · Run`;
    } else {
      label = "Step · Run";
    }
  } else {
    label = "View run";
  }
  const title = [
    scenarioName || runId,
    stepId ? `Step ${stepId}` : "",
    "Open in Canvas",
  ].filter(Boolean).join(" · ");
  return { isAutomated: true, runId, scenarioId, stepId, label, title };
}

export function buildActivityContentSummary(params, maxLen = 96) {
  if (!params || typeof params !== "object" || Array.isArray(params)) return "";
  const pick = (keys, cap = 56) => {
    for (const k of keys) {
      if (!Object.prototype.hasOwnProperty.call(params, k)) continue;
      const v = formatRichParamValue(params[k], cap);
      if (v) return v;
    }
    return "";
  };
  const recipient = pick(["conversation", "recipient", "recipients", "contact", "chat", "group", "to", "phone_number", "target"], 36);
  const body = pick(["message", "message_text", "text", "body", "caption", "content"], 60);
  const attachment = pick(["attachment", "attachments", "file", "filename", "media", "image", "video", "audio"], 36);
  const url = pick(["url_string", "url", "uri"], 48);
  const parts = [];
  if (recipient) parts.push(`To ${recipient}`);
  if (body) parts.push(`"${body}"`);
  if (attachment) parts.push(`Attachment: ${attachment}`);
  if (!body && !attachment && url) parts.push(url);
  if (parts.length) return truncateText(parts.join(" · "), maxLen);
  return extractPrimaryParamDetail(params);
}

function plainLabel(value) {
  let s = String(value ?? "");
  if (!s) return s;
  s = s.replace(/\bUnbound\b/g, "No session");
  s = s.replace(/\bunbound\b/g, "no session");
  s = s.replace(/\bRetracted\b/g, "Removed");
  s = s.replace(/\bretracted\b/g, "removed");
  s = s.replace(/\bDevice epoch\b/gi, "Phone baseline");
  s = s.replace(/\bSystem [Aa]udit\b/g, "System event");
  s = s.replace(/\bsystem audit\b/gi, "system event");
  return s;
}

function columnAliasId(id) {
  if (id === "ts") return "timestamp";
  if (id === "timestamp") return "ts";
  if (id === "phone") return "device";
  if (id === "device") return "phone";
  if (id === "review") return "verdict";
  if (id === "verdict") return "review";
  return "";
}

function orderRowCols(cols, columnOrder) {
  const colList = Array.isArray(cols) ? cols.filter((c) => c && c.id && c.id !== "chk") : [];
  if (!colList.length) return [];

  const byId = new Map();
  const inspectCols = [];
  const rest = [];
  for (const col of colList) {
    if (col.id === "inspect") {
      if (!inspectCols.length) inspectCols.push(col);
      continue;
    }
    if (!byId.has(col.id)) {
      byId.set(col.id, col);
      rest.push(col);
    }
  }

  if (!Array.isArray(columnOrder) || !columnOrder.length) return [...rest, ...inspectCols];

  const ordered = [];
  const used = new Set();
  for (const rawId of columnOrder) {
    const id = String(rawId || "").trim();
    if (!id || id === "chk" || id === "inspect") continue;
    if (id === "phone_app") {
      const phoneKey = byId.has("phone") ? "phone" : (byId.has("device") ? "device" : "");
      if (phoneKey && !used.has(phoneKey)) {
        used.add(phoneKey);
        ordered.push(byId.get(phoneKey));
      }
      if (byId.has("app") && !used.has("app")) {
        used.add("app");
        ordered.push(byId.get("app"));
      }
      if (byId.has("phone_app") && !used.has("phone_app")) {
        used.add("phone_app");
        ordered.push(byId.get("phone_app"));
      }
      continue;
    }
    let matchedId = byId.has(id) ? id : "";
    if (!matchedId) {
      const alias = columnAliasId(id);
      if (alias && byId.has(alias)) matchedId = alias;
    }
    if (!matchedId || used.has(matchedId)) continue;
    used.add(matchedId);
    ordered.push(byId.get(matchedId));
  }

  for (const col of rest) {
    if (!used.has(col.id)) ordered.push(col);
  }
  return [...ordered, ...inspectCols];
}

function resolveVerdictOptions(customOptions) {
  const customLabels = new Map();
  if (Array.isArray(customOptions)) {
    for (const opt of customOptions) {
      const k = normalizeVerdictKey(opt?.key ?? opt?.value);
      if (k && opt?.label !== undefined && opt?.label !== null && String(opt.label).trim() !== "") {
        customLabels.set(k, String(opt.label));
      }
    }
  }
  return DEFAULT_VERDICT_OPTIONS.map((def) => ({
    key: def.key,
    label: customLabels.get(def.key) || def.label,
  }));
}

function fallbackOriginChip(entry) {
  const orig = String(
    entry?.effective_origin_class ||
    entry?.origin_class ||
    (entry?.entry_kind === "manual_activity"
      ? "manual_observation"
      : entry?.entry_kind === "lifecycle_event"
        ? "system_audit"
        : "automated_synthesis"),
  );
  if (orig === "environmental") return { label: "Env", tone: "warn", title: "Environmental observation" };
  if (orig === "manual_observation") return { label: "Manual", tone: "violet", title: "Manual practitioner observation" };
  if (orig === "system_audit") return { label: "System event", tone: "slate", title: "System event / lifecycle record" };
  if (orig === "imported_artifact") return { label: "Import", tone: "accent", title: "Imported artefact record" };
  return { label: "Auto", tone: "accent", title: "Automated execution synthesis" };
}

function resolveEpistemicState(entry, retracted, outcome, pill) {
  if (retracted) return "retracted";
  if (entry?.clock_discrepancy) return "discrepancy";
  const orig = String(entry?.effective_origin_class || entry?.origin_class || "").trim().toLowerCase();
  const ro = String(entry?.run_outcome || entry?.execution_outcome || "").trim().toLowerCase();
  const po = String(outcome || "unreviewed").trim().toLowerCase();
  if (ro === "failed" || ro === "error" || ro === "timeout" || po === "failed") return "failed";
  if (ro === "running" || ro === "pending") return "running";
  if (ro === "skipped" || ro === "not executed" || ro === "not_executed" || ro === "not_attempted" || ro === "cancelled" || ro === "planned") return "not_attempted";
  if (ro === "partial" || po === "partial") return "partial";
  if (ro === "uncertain" || ro === "inconclusive" || po === "unable_to_confirm") return "inconclusive";
  if (entry?.entry_kind === "manual_activity" || orig === "manual_observation" || ro === "manual") return "manual_user";
  if (orig === "synthetic_generated" || entry?.provenance_dimensions?.content_origin === "generated") return "synthetic_generated";
  if (po === "confirmed") return "verified_observed";
  if (ro === "passed" || ro === "completed" || ro === "ok" || ro === "success" || ro === "succeeded") return "succeeded";
  if (pill?.tone === "bad") return "failed";
  if (pill?.tone === "good") return "succeeded";
  if (pill?.tone === "warn") return "inconclusive";
  if (pill?.tone === "violet") return "manual_user";
  if (pill?.tone === "accent") return "running";
  return "unreviewed";
}

function fallbackStatePill(entry, retracted, outcome) {
  if (retracted) return { label: "Removed", tone: "bad", epistemic: "retracted", title: "Entry removed (original preserved in ledger)" };
  const ro = String(entry?.run_outcome || "").trim().toLowerCase();
  const po = String(outcome || "unreviewed").trim().toLowerCase();
  if (ro === "skipped" || ro === "not executed" || ro === "not_executed" || ro === "cancelled") {
    const skipReason = String(entry?.skip_reason || entry?.intervention_kind || "").trim().toLowerCase();
    if (skipReason === "best_effort_skipped") {
      return { label: "Best-effort skipped", tone: "warn", epistemic: "not_attempted", title: "Failed step skipped automatically under Best effort execution policy" };
    }
    return { label: "Not run (skipped)", tone: "slate", epistemic: "not_attempted", title: "Never dispatched to the phone" };
  }
  if (ro === "failed" || ro === "error") {
    return { label: "Attempted · failed", tone: "bad", epistemic: "failed", title: "Dispatched to the phone and failed during execution" };
  }
  if (ro === "partial") {
    return { label: "Partial", tone: "warn", epistemic: "partial", title: "Partially completed or partially verified" };
  }
  if (ro === "uncertain" || ro === "inconclusive" || ro === "returned" || ro === "returned, unconfirmed") {
    if (po === "confirmed") {
      return { label: "Ran · confirmed", tone: "good", epistemic: "verified_observed", title: "Ran on the phone and confirmed by practitioner review" };
    }
    if (po === "partial") {
      return { label: "Ran · partial", tone: "warn", epistemic: "partial", title: "Ran on the phone; practitioner recorded partial confirmation" };
    }
    if (po === "failed") {
      return { label: "Ran · failed review", tone: "bad", epistemic: "failed", title: "Ran on the phone; practitioner recorded failure" };
    }
    if (po === "unable_to_confirm") {
      return { label: "Ran · unable to confirm", tone: "slate", epistemic: "inconclusive", title: "Ran on the phone; practitioner could not confirm outcome" };
    }
    return { label: "Ran · awaiting review", tone: "warn", epistemic: "inconclusive", title: "Ran on the phone; awaiting practitioner confirmation" };
  }
  if (ro === "running" || ro === "pending") {
    return { label: "Running", tone: "accent", epistemic: "running", title: "Currently executing on the phone" };
  }
  if (entry?.entry_kind === "manual_activity" && (!ro || ro === "manual")) {
    return { label: "Manual entry", tone: "violet", epistemic: "manual_user", title: "Recorded manually by practitioner" };
  }
  if (ro === "passed" || ro === "completed" || ro === "ok" || ro === "success") {
    return { label: "Ran · passed", tone: "good", epistemic: po === "confirmed" ? "verified_observed" : "succeeded", title: "Completed on the phone" };
  }
  if (po === "failed") {
    return { label: "Attempted · failed", tone: "bad", epistemic: "failed", title: "Dispatched to the phone and failed during execution" };
  }
  if (po === "confirmed") {
    return { label: "Ran · passed", tone: "good", epistemic: "verified_observed", title: "Completed on the phone" };
  }
  return { label: ro ? ro.charAt(0).toUpperCase() + ro.slice(1) : "Recorded", tone: "slate", epistemic: "unreviewed", title: "Recorded execution state" };
}

function normaliseDensity(density) {
  const s = String(density || "detailed").toLowerCase();
  if (s === "clean" || s === "compact" || s === "technical") return s;
  return "detailed";
}

export function formatDateTimeClean(rawTs, formattedFull, tz) {
  if (rawTs) {
    const date = new Date(rawTs);
    if (!Number.isNaN(date.getTime())) {
      try {
        const opts = {
          day: "2-digit",
          month: "2-digit",
          year: "numeric",
          hour: "2-digit",
          minute: "2-digit",
          second: "2-digit",
          hour12: false,
        };
        if (tz && typeof tz === "string" && tz !== "local") {
          opts.timeZone = tz;
        }
        const parts = new Intl.DateTimeFormat("en-GB", opts).formatToParts(date);
        const byType = {};
        for (const p of parts) {
          byType[p.type] = p.value;
        }
        if (byType.day && byType.month && byType.year && byType.hour && byType.minute && byType.second) {
          const hour = byType.hour === "24" ? "00" : byType.hour.padStart(2, "0");
          return {
            dateStr: `${byType.day.padStart(2, "0")}/${byType.month.padStart(2, "0")}/${byType.year}`,
            timeStr: `${hour}:${byType.minute.padStart(2, "0")}:${byType.second.padStart(2, "0")}`,
          };
        }
      } catch {
        // Fallback to string extraction below.
      }
    }
  }
  const full = String(formattedFull || "").trim();
  let dateStr = "";
  const ukDate = full.match(/\b(\d{1,2}\/\d{1,2}\/\d{4})\b/);
  const isoDate = full.match(/\b(\d{4})-(\d{2})-(\d{2})\b/);
  if (ukDate) {
    const [d, m, y] = ukDate[1].split("/");
    dateStr = `${d.padStart(2, "0")}/${m.padStart(2, "0")}/${y}`;
  } else if (isoDate) {
    dateStr = `${isoDate[3]}/${isoDate[2]}/${isoDate[1]}`;
  }
  const timeMatch = full.match(/\b(\d{1,2}:\d{2}:\d{2})\b/);
  const timeStr = timeMatch ? timeMatch[1].padStart(8, "0") : (full || String(rawTs || "—"));
  return { dateStr, timeStr };
}

function resolveCleanOriginText(entry) {
  const orig = String(
    entry?.effective_origin_class
    || entry?.origin_class
    || (entry?.entry_kind === "manual_activity"
      ? "manual_observation"
      : entry?.entry_kind === "lifecycle_event"
        ? "system_audit"
        : "automated_synthesis"),
  );
  if (orig === "manual_observation") return "Manual note";
  if (orig === "system_audit") return "System event";
  if (orig === "environmental") return "Environmental";
  if (orig === "imported_artifact") return "Imported";
  return "Auto-recorded";
}

function extractPrimaryParamDetail(params) {
  if (!params || typeof params !== "object" || Array.isArray(params)) return "";
  const preferredKeys = ["url", "uri", "target", "recipient", "query", "text", "screen", "package", "package_name"];
  for (const key of preferredKeys) {
    const val = params[key];
    if (val === null || val === undefined || val === "" || typeof val === "object") continue;
    return truncateText(String(val), 56);
  }
  for (const [rawKey, rawVal] of Object.entries(params)) {
    if (IGNORED_PARAM_KEYS.has(String(rawKey).toLowerCase())) continue;
    if (rawVal === null || rawVal === undefined || rawVal === "" || typeof rawVal === "object") continue;
    return truncateText(String(rawVal), 56);
  }
  return "";
}

export function renderCleanEvidenceChip(entry, { esc = fallbackEsc } = {}) {
  const refs = Array.isArray(entry?.evidence_refs) ? entry.evidence_refs : [];
  if (!refs.length) return '<span class="ov-muted-cell">—</span>';

  let primaryIdx = refs.findIndex((ref) => classifyEvidenceKind(ref) === "image");
  if (primaryIdx < 0) primaryIdx = 0;

  const primaryRef = refs[primaryIdx];
  const primaryKind = classifyEvidenceKind(primaryRef);
  const meta = EVIDENCE_GROUPS.find((g) => g.key === primaryKind) || EVIDENCE_GROUPS[3];
  const rawName = primaryRef?.path || primaryRef?.filename || primaryRef?.name || primaryRef?.run_id || primaryRef?.kind || meta.singular;
  const filename = fileBasename(rawName);
  const extraCount = refs.length - 1;
  const allNames = refs.map((r) => fileBasename(r?.path || r?.filename || r?.name || r?.run_id || r?.kind || "artefact")).filter(Boolean);
  const ariaLabel = extraCount > 0
    ? `Inspect ${filename} and ${extraCount} more ${extraCount === 1 ? "artefact" : "artefacts"}`
    : `Inspect ${filename}`;
  const titleText = allNames.length ? allNames.join(", ") : ariaLabel;
  const moreHtml = extraCount > 0
    ? `<span class="ov-ev-more" aria-hidden="true">+${extraCount}</span>`
    : "";

  return `<button type="button" class="ov-ev-icon-chip ov-ev-file-chip is-${meta.key}" data-j-ev-chip data-j-entry-id="${esc(entry.id)}" data-j-ev-index="${primaryIdx}" aria-label="${esc(ariaLabel)}" title="${esc(titleText)}">${meta.svg}<span class="ov-ev-filename">${esc(filename)}</span>${moreHtml}</button>`;
}

function normalizeVerdictKey(value) {
  const s = String(value || "unreviewed").toLowerCase();
  if (s === "unable") return "unable_to_confirm";
  return s || "unreviewed";
}

export function renderEvidenceIcons(entry, { esc = fallbackEsc } = {}) {
  const refs = Array.isArray(entry?.evidence_refs) ? entry.evidence_refs : [];
  if (!refs.length) return '<span class="ov-muted-cell">—</span>';

  const buckets = new Map();
  for (let idx = 0; idx < refs.length; idx += 1) {
    const ref = refs[idx];
    const groupKey = classifyEvidenceKind(ref);
    if (!buckets.has(groupKey)) {
      buckets.set(groupKey, { firstIdx: idx, count: 0, titles: [] });
    }
    const bucket = buckets.get(groupKey);
    bucket.count += 1;
    const rawName = ref?.path || ref?.filename || ref?.run_id || ref?.kind || groupKey;
    const label = fileBasename(rawName);
    if (label) bucket.titles.push(label);
  }

  const chips = [];
  for (const meta of EVIDENCE_GROUPS) {
    const bucket = buckets.get(meta.key);
    if (!bucket) continue;
    const noun = bucket.count === 1 ? meta.singular : meta.plural;
    const ariaLabel = `Inspect ${bucket.count} ${noun}`;
    const titleText = bucket.titles.length
      ? `${bucket.count} ${noun}: ${bucket.titles.join(", ")}`
      : ariaLabel;
    chips.push(
      `<button type="button" class="ov-ev-icon-chip is-${meta.key}" data-j-ev-chip data-j-entry-id="${esc(entry.id)}" data-j-ev-index="${bucket.firstIdx}" aria-label="${esc(ariaLabel)}" title="${esc(titleText)}">${meta.svg}<span class="ov-ev-count">${bucket.count}</span></button>`,
    );
  }

  return chips.length
    ? `<span class="ov-ev-icon-group">${chips.join("")}</span>`
    : '<span class="ov-muted-cell">—</span>';
}

export function renderRelationLinks(entry, { esc = fallbackEsc, entriesById, deviceLabelById } = {}) {
  const parts = [];
  if (entry?.clock_discrepancy) {
    parts.push('<span class="ov-pill is-warn" title="Raw UTC timestamp disagrees with causal link order">Clock skew</span>');
  }

  const derived = Array.isArray(entry?.derived_relations) ? entry.derived_relations : [];
  const maxShown = 3;
  for (const rel of derived.slice(0, maxShown)) {
    const peerId = String(rel?.peer_entry_id || "").trim();
    if (!peerId) continue;

    const peerEntry = lookupMapOrObj(entriesById, peerId);
    const peerDisp = rel?.peer_display_id
      || (peerEntry ? fallbackDisplayId(peerEntry) : fallbackDisplayId({ id: peerId }));
    const arrow = rel?.direction === "incoming" ? "←" : "→";
    const rawRelType = String(rel?.relation_type || "").toLowerCase();
    const friendlyRel = RELATION_LABELS[rawRelType] || rawRelType.replace(/_/g, " ");

    const peerDevId = String(rel?.peer_device_id || peerEntry?.device_id || "").trim();
    const isCrossDevice = Boolean(peerDevId && entry?.device_id && peerDevId !== entry.device_id);
    const peerDevAlias = isCrossDevice
      ? String(
        rel?.peer_device_label
        || lookupMapOrObj(deviceLabelById, peerDevId)
        || peerEntry?.device_display_label
        || peerEntry?.device_label
        || peerDevId,
      ).trim()
      : "";

    let labelText;
    if (rel?.direction === "incoming") {
      labelText = friendlyRel
        ? `${arrow} ${friendlyRel} ${peerDisp}`
        : `${arrow} ${peerDisp}`;
    } else {
      labelText = !friendlyRel || friendlyRel === "precedes"
        ? `${arrow} ${peerDisp}`
        : `${arrow} ${friendlyRel} ${peerDisp}`;
    }
    if (peerDevAlias) {
      labelText += ` · ${peerDevAlias}`;
    }

    const detailParts = [
      friendlyRel ? `Linked: ${friendlyRel}` : "",
      `Target: ${peerDisp}`,
      peerDevAlias ? `Phone: ${peerDevAlias}` : "",
      rel?.note ? String(rel.note) : "",
    ].filter(Boolean);
    const titleText = detailParts.join(" · ");
    const ariaText = `Jump to linked entry ${peerDisp}${friendlyRel ? ` (${friendlyRel})` : ""}${peerDevAlias ? ` on ${peerDevAlias}` : ""}`;

    parts.push(
      `<button type="button" class="ov-rel-link" tabindex="-1" data-ov-jump-entry="${esc(peerId)}" aria-label="${esc(ariaText)}" title="${esc(titleText)}">${esc(labelText)}</button>`,
    );
  }

  if (derived.length > maxShown) {
    parts.push(`<span class="ov-pill" title="${esc(`${derived.length - maxShown} more linked entries`)}">+${derived.length - maxShown}</span>`);
  }

  return parts.length
    ? `<span class="ov-rel-group">${parts.join("")}</span>`
    : '<span class="ov-muted-cell">—</span>';
}

function buildActivityCellHtml(entry, {
  esc,
  density,
  origin,
  dispId,
  revN,
  activityTitle,
  sessId,
  sessName,
  params,
  errMsg,
  retracted,
  retractionReason,
}) {
  const retroPill = entry?.retrospective
    ? '<span class="ov-pill is-warn" title="Retrospective manual entry: Occurred at differs from Recorded at">Retrospective</span>'
    : "";
  const rawIntKind = String(entry?.intervention_kind || entry?.metadata?.intervention?.intervention_kind || entry?.intervention?.intervention_kind || "").trim().toLowerCase();
  const isPlannedCheckpoint = entry?.entry_kind === "manual_checkpoint"
    || entry?.action_id === "manual_checkpoint"
    || entry?.event_type === "manual_checkpoint"
    || entry?.manual_mode === "planned_manual_checkpoint"
    || rawIntKind === "manual_checkpoint"
    || rawIntKind === "planned_manual_checkpoint";
  const isManualIntervention = !isPlannedCheckpoint && ["manual_intervention", "manual_substitution", "assisted_recovery", "operator_unresolved"].includes(rawIntKind);
  const manualKindPill = isPlannedCheckpoint
    ? '<span class="ov-pill is-accent" data-ov-kind-badge="planned_checkpoint" title="Planned checkpoint authored inside the scenario">Planned checkpoint</span>'
    : (isManualIntervention
      ? '<span class="ov-pill is-violet" data-ov-kind-badge="manual_intervention" title="Manual intervention recorded during execution recovery">Manual intervention</span>'
      : "");
  const bestEffortPill = String(entry?.skip_reason || rawIntKind || "").trim().toLowerCase() === "best_effort_skipped"
    ? '<span class="ov-pill is-warn" data-ov-kind-badge="best_effort_skipped" title="Skipped automatically under Best effort policy">Best-effort skipped</span>'
    : "";
  if (density === "clean") {
    const cleanLine1 = `<div class="ov-activity-line"><span class="ov-activity-title">${esc(plainLabel(activityTitle))}</span>${manualKindPill}${bestEffortPill}${retroPill}</div>`;
    if (errMsg) {
      return `${cleanLine1}<div class="ov-activity-sub"><span class="ov-activity-err" title="${esc(errMsg)}">Error: ${esc(truncateText(errMsg, 84))}</span></div>`;
    }
    if (retracted) {
      const removedText = retractionReason
        ? `Removed: ${truncateText(retractionReason, 72)}`
        : "Removed";
      return `${cleanLine1}<div class="ov-activity-sub"><span class="ov-activity-err" title="${esc(retractionReason || removedText)}">${esc(removedText)}</span></div>`;
    }
    const originText = resolveCleanOriginText(entry);
    const contentDetail = buildActivityContentSummary(params, 96);
    const subText = contentDetail ? `${contentDetail}` : originText;
    return `${cleanLine1}<div class="ov-activity-sub"><span class="ov-activity-meta" title="${esc(contentDetail ? `${originText} · ${contentDetail}` : originText)}">${esc(subText)}</span></div>`;
  }

  const sessionPill = sessId
    ? `<button type="button" class="ov-pill is-clickable is-accent" data-ov-filter-session="${esc(sessId)}" title="Filter to session: ${esc(sessName || sessId)}">${esc(sessName || sessId)}</button>`
    : "";
  const runPill = entry?.scenario_run_id
    ? `<button type="button" class="ov-pill is-clickable" data-ov-filter-run="${esc(entry.scenario_run_id)}" title="Filter to run: ${esc(entry.scenario_name || entry.scenario_run_id)}">${esc(entry.scenario_name || String(entry.scenario_run_id).slice(0, 12))}</button>`
    : "";
  const line1 = `<div class="ov-activity-line"><span class="ov-activity-title">${esc(plainLabel(activityTitle))}</span><span class="ov-pill is-${esc(origin.tone)}" title="${esc(plainLabel(origin.title))}">${esc(plainLabel(origin.label))}</span>${manualKindPill}${bestEffortPill}${retroPill}${sessionPill}${runPill}</div>`;

  if (density === "compact") {
    return line1;
  }

  if (density === "technical") {
    const chips = [
      `<span class="ov-tech-chip" title="Entry ID: ${esc(dispId)}">${esc(dispId)}</span>`,
      `<span class="ov-tech-chip is-violet" title="Version ${esc(revN)} of this entry — original preserved">v${esc(revN)}</span>`,
    ];
    if (entry?.exit_code !== null && entry?.exit_code !== undefined && entry?.exit_code !== "") {
      const exitNum = Number(entry.exit_code);
      const exitTone = Number.isFinite(exitNum) && exitNum !== 0 ? " is-bad" : "";
      chips.push(`<span class="ov-tech-chip${exitTone}" title="Process exit code: ${esc(entry.exit_code)}">exit ${esc(entry.exit_code)}</span>`);
    }
    if (entry?.action_id) {
      const friendlyAct = String(entry.action_id).trim();
      chips.push(`<span class="ov-tech-chip" title="Action ID: ${esc(friendlyAct)}">${esc(truncateText(friendlyAct, 28))}</span>`);
    }
    const ledgerHash = String(entry?.ledger_hash || entry?.entry_hash || "").trim();
    if (ledgerHash) {
      chips.push(`<span class="ov-tech-chip" title="SHA-256: ${esc(ledgerHash)}">${esc(ledgerHash.slice(0, 8))}</span>`);
    }
    const errInline = errMsg
      ? `<span class="ov-activity-err" title="${esc(errMsg)}">error: ${esc(truncateText(errMsg, 72))}</span>`
      : "";
    return `${line1}<div class="ov-activity-tech">${chips.join("")}${errInline}</div>`;
  }

  // Default: detailed 2-line narrative context
  const subParts = summarizeParams(params).map(
    (item) => `<span class="ov-activity-param" title="${esc(item.full)}"><span class="ov-activity-param-key">${esc(item.key)}:</span> ${esc(item.value)}</span>`,
  );
  if (errMsg) {
    subParts.push(`<span class="ov-activity-err" title="${esc(errMsg)}">error: ${esc(truncateText(errMsg, 84))}</span>`);
  } else if (retracted && retractionReason) {
    subParts.push(`<span class="ov-activity-err" title="${esc(retractionReason)}">removed: ${esc(truncateText(retractionReason, 72))}</span>`);
  }

  if (!subParts.length) return line1;
  return `${line1}<div class="ov-activity-sub">${subParts.join("")}</div>`;
}

export function renderEntryRow(entry, ctx = {}) {
  const esc = typeof ctx.esc === "function" ? ctx.esc : fallbackEsc;
  const cols = orderRowCols(ctx.cols, ctx.columnOrder);
  const rowIndex = Number.isFinite(ctx.rowIndex) ? ctx.rowIndex : 2;
  const density = normaliseDensity(ctx.density);
  const selected = Boolean(ctx.selected);
  const focused = Boolean(ctx.focused);
  const focusedColIndex = focused
    ? Math.max(0, Math.min(cols.length, Number.isFinite(ctx.focusedColIndex) ? Math.trunc(ctx.focusedColIndex) : 0))
    : -1;
  const tz = ctx.tz;
  const devColorFor = typeof ctx.devColorFor === "function" ? ctx.devColorFor : () => "#1C4286";
  const safeAppIcon = typeof ctx.safeAppIcon === "function" ? ctx.safeAppIcon : () => "";
  const directions = ctx.directions && typeof ctx.directions === "object" ? ctx.directions : DEFAULT_DIRECTIONS;
  const verdictOptions = resolveVerdictOptions(ctx.verdictOptions);
  const formatTs = typeof ctx.formatTs === "function"
    ? ctx.formatTs
    : (raw) => String(raw || "");
  const formatDur = typeof ctx.formatDur === "function"
    ? ctx.formatDur
    : (ms) => `${ms}ms`;
  const eff = ctx.eff && typeof ctx.eff === "object" ? ctx.eff : {};

  const dispId = String(resolveEff(eff, "displayId", entry, fallbackDisplayId));
  const revN = Math.max(1, Number(resolveEff(eff, "latestRev", entry, (e) => e?.latest_revision_n || e?.revision_n || 1)));
  const retracted = Boolean(resolveEff(eff, "retracted", entry, (e) => e?.effective_retracted ?? e?.retracted));
  const retractionReason = String(entry?.effective_retraction_reason || entry?.retraction_reason || "");
  const sessId = String(resolveEff(eff, "sessionId", entry, (e) => e?.effective_session_id ?? e?.session_id ?? ""));
  const sessName = String(resolveEff(eff, "sessionName", entry, (e) => e?.effective_session_name || e?.session_name || ""));
  const activityTitle = String(resolveEff(
    eff,
    "activity",
    entry,
    (e) => e?.effective_action_label || e?.effective_intended_activity || e?.action_label || e?.intended_activity || e?.action_id || "Activity",
  ));
  const po = normalizeVerdictKey(resolveEff(
    eff,
    "outcome",
    entry,
    (e) => e?.effective_practitioner_outcome || e?.practitioner_outcome || "unreviewed",
  ));
  const note = String(resolveEff(eff, "note", entry, (e) => e?.effective_note ?? e?.practitioner_note ?? ""));
  const params = resolveEff(eff, "params", entry, (e) => e?.effective_parameters ?? e?.parameters ?? {});
  const errMsg = String(resolveEff(
    eff,
    "error",
    entry,
    (e) => e?.error || e?.error_message || e?.failure_reason || e?.stderr || "",
  )).trim();

  const hasSkew = Boolean(entry?.clock_discrepancy);
  const tsStr = formatTs(entry?.started_at || entry?.recorded_at, tz);
  const durStr = Number(entry?.duration_ms) > 0 ? formatDur(entry.duration_ms) : "";
  const dirKey = String(entry?.data_direction || "local").toLowerCase();
  const dir = directions[dirKey] || directions.local || DEFAULT_DIRECTIONS.local;

  const devId = String(entry?.device_id || "");
  const devLabel = String(entry?.device_display_label || entry?.device_label || devId);
  const appLabel = String(entry?.app_name || entry?.app_id || "");
  const appDisplayLabel = compactAppColumnLabel(appLabel, entry);
  const appSvg = safeAppIcon(entry?.app_id, entry?.app_name);
  const hideAppInCombined = Boolean(ctx.hideAppInCombined);
  const platformIconHtml = renderPlatformBadge(entry, ctx.platformLogo);
  const clockOffsetHtml = buildClockOffsetBadge(entry, esc);
  const columnWidths = ctx.columnWidths;
  const pinnedMeta = ctx.pinnedMeta && ctx.pinnedMeta.pinnedSet
    ? ctx.pinnedMeta
    : { pinnedSet: new Set(), leftById: {}, lastPinnedId: "" };

  const origin = typeof ctx.originChipInfo === "function"
    ? ctx.originChipInfo(entry)
    : fallbackOriginChip(entry);
  const st = typeof ctx.statePillInfo === "function"
    ? ctx.statePillInfo(entry)
    : fallbackStatePill(entry, retracted, po);
  const runStepMeta = resolveRunStepMeta(entry);
  const evRefs = Array.isArray(entry?.evidence_refs) ? entry.evidence_refs : [];

  const cellMetaAttrs = (colId, cellVal, colIndex) => {
    const isPinned = pinnedMeta.pinnedSet.has(colId);
    const isPinnedLast = pinnedMeta.lastPinnedId === colId;
    return {
      pinnedCls: `${isPinned ? " is-pinned-col" : ""}${isPinnedLast ? " is-pinned-last" : ""}`,
      styleAttr: isPinned ? ` style="left:${pinnedMeta.leftById[colId] ?? 0}px;"` : "",
      dataAttrs: `data-ov-col="${esc(colId)}" data-col-id="${esc(colId)}" data-cell-val="${esc(cellVal ?? "")}" data-ov-col-idx="${colIndex + 1}" tabindex="${focused && focusedColIndex === colIndex + 1 ? "0" : "-1"}"`,
    };
  };

  const cells = cols.map((col, colIndex) => {
    const explicitWidth = lookupColumnWidth(columnWidths, col.id);
    const resizedCls = explicitWidth ? " is-col-resized" : "";
    switch (col.id) {
      case "id": {
        const m = cellMetaAttrs(col.id, dispId, colIndex);
        return `<td role="gridcell" class="is-${esc(col.id)} is-mono puma-num${resizedCls}${m.pinnedCls}" ${m.dataAttrs}${m.styleAttr}><span class="ov-id-pill puma-num">${esc(dispId)}</span>${revN > 1 ? ` <span class="ov-pill is-violet" title="Version ${esc(revN)} of this entry — original preserved">v${esc(revN)}</span>` : ""}</td>`;
      }

      case "ts":
      case "timestamp": {
        const rawTs = entry?.started_at || entry?.recorded_at;
        const { dateStr, timeStr } = formatDateTimeClean(rawTs, tsStr, tz);
        const timeTitle = [tsStr, dateStr, timeStr].filter(Boolean).join(" · ") || String(rawTs || "");
        const m = cellMetaAttrs(col.id, rawTs || timeStr, colIndex);
        if (density === "clean") {
          const dateHtml = dateStr ? `<span class="ov-ts-date puma-num">${esc(dateStr)}</span>` : "";
          const durHtml = durStr ? `<span class="ov-ts-sub puma-num">${esc(durStr)}</span>` : "";
          return `<td role="gridcell" class="is-${esc(col.id)} is-ts ov-time-cell puma-num${resizedCls}${m.pinnedCls}" ${m.dataAttrs} title="${esc(timeTitle)}"${m.styleAttr}><div class="ov-ts-stack">${dateHtml}<span class="ov-ts-clean puma-num">${esc(timeStr)}</span>${durHtml}${clockOffsetHtml}</div></td>`;
        }
        const dateHtml = dateStr ? `<span class="ov-ts-date puma-num">${esc(dateStr)}</span>` : "";
        return `<td role="gridcell" class="is-${esc(col.id)} is-ts ov-time-cell puma-num${resizedCls}${m.pinnedCls}" ${m.dataAttrs} title="${esc(timeTitle)}"${m.styleAttr}><div class="ov-ts-stack">${dateHtml}<span class="ov-ts-clean puma-num">${esc(timeStr)}</span><span class="ov-ts-sub puma-num">${durStr ? `${esc(durStr)} · ` : ""}${esc(dir.arrow)} ${esc(dir.label)}</span>${clockOffsetHtml}</div></td>`;
      }

      case "phone":
      case "device": {
        const m = cellMetaAttrs(col.id, devLabel, colIndex);
        if (!devLabel) return `<td role="gridcell" class="is-${esc(col.id)} is-phone${resizedCls}${m.pinnedCls}" ${m.dataAttrs}${m.styleAttr}><span class="ov-muted-cell">—</span></td>`;
        const _execHost = String(entry?.execution_host_id || "").trim();
        const _devPlat = String(entry?.device_platform || "").trim().toLowerCase();
        const _platLabel = _devPlat === "ios" ? "iOS" : (_devPlat === "android" ? "Android" : _devPlat);
        const _hostText = _execHost === "local"
          ? (_platLabel ? `Local · ${_platLabel}` : "Local")
          : (_platLabel ? `Remote · ${_platLabel}` : "Remote");
        const _hostBadge = _execHost
          ? ` <span class="ov-pill ov-host-tag${_execHost === "local" ? "" : " is-accent"}" title="Execution host: ${esc(_execHost)}${_platLabel ? ` (${esc(_platLabel)})` : ""}">${esc(_hostText)}</span>`
          : "";
        return `<td role="gridcell" class="is-${esc(col.id)} is-phone${resizedCls}${m.pinnedCls}" ${m.dataAttrs} title="${esc(devLabel)}"${m.styleAttr}><span class="ov-device-cell">${platformIconHtml}<span class="ov-dev-dot" style="background:${esc(devColorFor(devId))}" aria-hidden="true"></span><span class="ov-device-alias">${esc(devLabel)}</span>${_hostBadge}<button type="button" class="ov-alias-edit-btn" tabindex="-1" data-ov-edit-alias="${esc(devId)}" aria-label="Rename phone ${esc(devLabel)}" title="Rename phone alias">${PENCIL_ICON_SVG}</button></span></td>`;
      }

      case "app": {
        const m = cellMetaAttrs(col.id, appLabel, colIndex);
        return `<td role="gridcell" class="is-${esc(col.id)}${resizedCls}${m.pinnedCls}" ${m.dataAttrs} title="${esc(appLabel)}"${m.styleAttr}>${appDisplayLabel ? `<span class="ov-app-cell"><span class="ov-app-icon-slot" aria-hidden="true">${appSvg}</span><span class="ov-app-label">${esc(appDisplayLabel)}</span></span>` : '<span class="ov-muted-cell">—</span>'}</td>`;
      }

      case "phone_app": {
        const _execHost = String(entry?.execution_host_id || "").trim();
        const _devPlat = String(entry?.device_platform || "").trim().toLowerCase();
        const _hostMeta = _execHost
          ? `<div class="ov-host-meta"><span class="ov-pill ov-host-tag${_execHost === "local" ? "" : " is-accent"}" title="Execution host: ${esc(_execHost)}${_devPlat ? ` (${esc(_devPlat)})` : ""}">${esc(_execHost === "local" ? "Local" : "Remote")}${_devPlat ? ` · ${esc(_devPlat === "ios" ? "iOS" : (_devPlat === "android" ? "Android" : _devPlat))}` : ""}</span></div>`
          : "";
        const phoneLine = devLabel
          ? `<span class="ov-clean-phone">${platformIconHtml}<span class="ov-dev-dot" style="background:${esc(devColorFor(devId))}" aria-hidden="true"></span><span class="ov-device-alias">${esc(devLabel)}</span><button type="button" class="ov-alias-edit-btn" tabindex="-1" data-ov-edit-alias="${esc(devId)}" aria-label="Rename phone ${esc(devLabel)}" title="Rename phone alias">${PENCIL_ICON_SVG}</button></span>${_hostMeta}`
          : '<span class="ov-muted-cell">—</span>';
        const appLine = !hideAppInCombined && appLabel
          ? `<span class="ov-clean-app"><span class="ov-app-icon-slot" aria-hidden="true">${appSvg}</span><span class="ov-app-label">${esc(appLabel)}</span></span>`
          : "";
        const combinedTitle = [devLabel, hideAppInCombined ? "" : appLabel].filter(Boolean).join(" · ");
        const m = cellMetaAttrs(col.id, combinedTitle, colIndex);
        return `<td role="gridcell" class="is-${esc(col.id)}${resizedCls}${m.pinnedCls}" ${m.dataAttrs} title="${esc(combinedTitle)}"${m.styleAttr}><div class="ov-clean-phone-app">${phoneLine}${appLine}</div></td>`;
      }

      case "activity": {
        const m = cellMetaAttrs(col.id, plainLabel(activityTitle), colIndex);
        return `<td role="gridcell" class="is-${esc(col.id)}${resizedCls}${m.pinnedCls}" ${m.dataAttrs}${m.styleAttr}>${buildActivityCellHtml(entry, {
          esc,
          density,
          origin,
          dispId,
          revN,
          activityTitle,
          sessId,
          sessName,
          params,
          errMsg,
          retracted,
          retractionReason,
        })}</td>`;
      }

      case "run_step": {
        const m = cellMetaAttrs(col.id, runStepMeta.label, colIndex);
        const body = runStepMeta.isAutomated
          ? `<button type="button" class="ov-run-step-link" tabindex="-1" data-ov-action="jump-canvas-step" data-run-id="${esc(runStepMeta.runId)}" data-scenario-id="${esc(runStepMeta.scenarioId)}" data-step-id="${esc(runStepMeta.stepId)}" title="${esc(runStepMeta.title)}">${esc(runStepMeta.label)}</button>`
          : `<span class="ov-muted-cell ov-run-step-manual" title="${esc(runStepMeta.title)}">Manual</span>`;
        return `<td role="gridcell" class="is-run_step${resizedCls}${m.pinnedCls}" ${m.dataAttrs} title="${esc(runStepMeta.title)}"${m.styleAttr}>${body}</td>`;
      }

      case "state":
      case "execution": {
        const stateCls = col.id === "state" ? "is-state" : `is-${esc(col.id)} is-state`;
        const stTitle = st?.title ? ` title="${esc(st.title)}"` : "";
        const epState = st?.epistemic || resolveEpistemicState(entry, retracted, po, st);
        const m = cellMetaAttrs(col.id, plainLabel(st.label), colIndex);
        const expTagHtml = st?.expLabel ? ` <span class="ov-pill is-warn" data-ov-exploratory-pill="${esc(st.expMode || "exploratory")}" title="${esc(st.title || st.expLabel)}">${esc(st.expLabel)}</span>` : "";
        return `<td role="gridcell" class="${stateCls}${resizedCls}${m.pinnedCls}" ${m.dataAttrs}${m.styleAttr}><span class="ov-pill puma-ep-badge is-${esc(st.tone)}" data-epistemic="${esc(epState)}"${stTitle}>${esc(plainLabel(st.label))}</span>${expTagHtml}</td>`;
      }

      case "relations": {
        const relCount = Array.isArray(entry?.derived_relations) ? entry.derived_relations.length : 0;
        const m = cellMetaAttrs(col.id, relCount ? String(relCount) : "", colIndex);
        return `<td role="gridcell" class="is-${esc(col.id)}${resizedCls}${m.pinnedCls}" ${m.dataAttrs}${m.styleAttr}>${renderRelationLinks(entry, {
          esc,
          entriesById: ctx.entriesById,
          deviceLabelById: ctx.deviceLabelById,
        })}</td>`;
      }

      case "evidence": {
        const m = cellMetaAttrs(col.id, evRefs.length ? String(evRefs.length) : "", colIndex);
        return `<td role="gridcell" class="is-${esc(col.id)}${resizedCls}${m.pinnedCls}" ${m.dataAttrs}${m.styleAttr}>${density === "clean" ? renderCleanEvidenceChip(entry, { esc }) : renderEvidenceIcons(entry, { esc })}</td>`;
      }

      case "review":
      case "verdict": {
        const reviewCls = col.id === "review" ? "is-review" : `is-${esc(col.id)} is-review`;
        const m = cellMetaAttrs(col.id, po, colIndex);
        const optsHtml = verdictOptions.map((opt) => {
          const optKey = normalizeVerdictKey(opt.key ?? opt.value);
          const optLabel = opt.label ?? optKey;
          const isSelected = po === optKey;
          return `<option value="${esc(optKey)}"${isSelected ? " selected" : ""}>${esc(optLabel)}</option>`;
        }).join("");
        const wrapHtml = `<span class="ov-verdict-wrap" data-verdict="${esc(po)}"><span class="ov-verdict-dot" aria-hidden="true"></span><select class="ov-verdict-select" tabindex="-1" data-ov-verdict-select="1" data-ov-entry="${esc(entry.id)}" data-verdict="${esc(po)}" aria-label="Review verdict for ${esc(dispId)}"${retracted ? " disabled" : ""}>${optsHtml}</select></span>`;
        if (density === "clean") {
          const hasNonZeroExit = entry?.exit_code !== null && entry?.exit_code !== undefined && entry?.exit_code !== "" && Number.isFinite(Number(entry.exit_code)) && Number(entry.exit_code) !== 0;
          const cleanExecPill = !retracted && hasNonZeroExit && st?.tone !== "bad"
            ? { label: "Attempted · failed", tone: "bad", epistemic: "failed", title: "Dispatched to the phone and failed during execution" }
            : st;
          const cleanEp = cleanExecPill?.epistemic || resolveEpistemicState(entry, retracted, po, cleanExecPill);
          const execTitle = cleanExecPill?.title ? ` title="${esc(cleanExecPill.title)}"` : "";
          const execChipHtml = `<span class="ov-pill puma-ep-badge ov-clean-exec-pill is-${esc(cleanExecPill.tone)}" data-epistemic="${esc(cleanEp)}"${execTitle}>${esc(plainLabel(cleanExecPill.label))}</span>`;
          const expSubHtml = cleanExecPill?.expLabel
            ? `<span class="ov-pill is-warn ov-clean-exec-pill" data-ov-exploratory-pill="${esc(cleanExecPill.expMode || "exploratory")}"${execTitle}>${esc(cleanExecPill.expLabel)}</span>`
            : "";
          return `<td role="gridcell" class="${reviewCls}${resizedCls}${m.pinnedCls}" ${m.dataAttrs}${m.styleAttr}><div class="ov-verdict-stack">${wrapHtml}${execChipHtml}${expSubHtml}</div></td>`;
        }
        return `<td role="gridcell" class="${reviewCls}${resizedCls}${m.pinnedCls}" ${m.dataAttrs}${m.styleAttr}>${wrapHtml}</td>`;
      }

      case "notes": {
        const notesWidened = Boolean(explicitWidth && explicitWidth >= 240);
        const notesCls = `is-${esc(col.id)} ov-notes-cell${notesWidened ? " is-widened" : ""}${resizedCls}`;
        const m = cellMetaAttrs(col.id, note, colIndex);
        const editBtn = retracted
          ? ""
          : `<button type="button" class="ov-notes-edit-btn" tabindex="-1" data-ov-edit-note="${esc(entry.id)}" aria-label="Edit notes for ${esc(dispId)}" title="Edit notes (or double-click)">${PENCIL_ICON_SVG}</button>`;
        const noteBody = note
          ? `<div class="ov-notes-text">${esc(note)}</div>`
          : '<span class="ov-muted-cell">—</span>';
        return `<td role="gridcell" class="${notesCls}${m.pinnedCls}" ${m.dataAttrs} data-ov-notes-entry="${esc(entry.id)}" title="${esc(note || (retracted ? "" : "Double-click to edit notes"))}"${m.styleAttr}><div class="ov-notes-wrap">${noteBody}${editBtn}</div></td>`;
      }

      case "inspect": {
        const m = cellMetaAttrs(col.id, "", colIndex);
        return `<td role="gridcell" class="is-inspect${m.pinnedCls}" ${m.dataAttrs}${m.styleAttr}><button type="button" class="ov-row-inspect-btn" tabindex="-1" data-ov-action="inspect-row" data-entry-id="${esc(entry.id)}" aria-label="Inspect ${esc(dispId)}" title="Inspect screenshots, logs, provenance, and verdict">Inspect</button></td>`;
      }

      default: {
        const m = cellMetaAttrs(col.id, "", colIndex);
        return `<td role="gridcell" class="is-${esc(col.id)}${resizedCls}${m.pinnedCls}" ${m.dataAttrs}${m.styleAttr}><span class="ov-muted-cell">—</span></td>`;
      }
    }
  }).join("");

  const rowClasses = [
    "ov-grid-row",
    `is-density-${density}`,
    selected ? "is-selected" : "",
    focused ? "is-focused" : "",
    retracted ? "is-retracted" : "",
    hasSkew ? "is-has-skew" : "",
  ].filter(Boolean).join(" ");
  const chkPinned = pinnedMeta.pinnedSet.has("chk");
  const chkCls = ["is-chk", chkPinned ? "is-pinned-col" : "", pinnedMeta.lastPinnedId === "chk" ? "is-pinned-last" : ""].filter(Boolean).join(" ");
  const chkStyle = chkPinned ? ` style="left:${pinnedMeta.leftById.chk ?? 0}px;"` : "";

  return `<tr class="${rowClasses}" role="row" aria-rowindex="${rowIndex}" aria-selected="${selected ? "true" : "false"}" tabindex="-1" data-ov-row="${esc(entry.id)}"><td role="gridcell" class="${chkCls}" data-ov-col="chk" data-col-id="chk" data-cell-val="" data-ov-col-idx="0" tabindex="${focused && focusedColIndex === 0 ? "0" : "-1"}"${chkStyle}><input type="checkbox" tabindex="-1" data-ov-chk="${esc(entry.id)}" aria-label="Select ${esc(dispId)}"${selected ? " checked" : ""}></td>${cells}</tr>`;
}
