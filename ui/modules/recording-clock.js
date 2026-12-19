// Keep recorded wall-time and offset intact; these helpers only format or check stated values.
export const DEFAULT_TIMEZONE = "Europe/London";
export const TIMEZONE_STORAGE_KEY = "puma.canvas.timezone.v1";

const FALLBACK_TIMEZONES = [
  "Europe/London", "UTC", "Europe/Dublin", "Europe/Paris", "Europe/Berlin",
  "Europe/Amsterdam", "Europe/Brussels", "Europe/Madrid", "Europe/Rome",
  "Europe/Zurich", "Europe/Stockholm", "Europe/Warsaw", "Europe/Athens",
  "America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles",
  "America/Toronto", "America/Vancouver", "America/Sao_Paulo",
  "Asia/Dubai", "Asia/Kolkata", "Asia/Singapore", "Asia/Tokyo", "Asia/Hong_Kong",
  "Australia/Sydney", "Australia/Melbourne", "Pacific/Auckland",
];

function isValidTimeZone(tz) {
  const raw = String(tz || "").trim();
  if (!raw) return false;
  try {
    new Intl.DateTimeFormat("en-GB", { timeZone: raw }).format(new Date(0));
    return true;
  } catch {
    return false;
  }
}

export function getDisplayTimezone() {
  try {
    const stored = globalThis.localStorage?.getItem(TIMEZONE_STORAGE_KEY);
    if (stored && isValidTimeZone(stored)) return stored;
  } catch { /* ignore storage errors */ }
  return DEFAULT_TIMEZONE;
}

export function setDisplayTimezone(tz) {
  const raw = String(tz || "").trim() || DEFAULT_TIMEZONE;
  const resolved = isValidTimeZone(raw) ? raw : DEFAULT_TIMEZONE;
  try {
    globalThis.localStorage?.setItem(TIMEZONE_STORAGE_KEY, resolved);
  } catch { /* ignore storage errors */ }
  try {
    globalThis.dispatchEvent?.(new CustomEvent("puma:timezone-changed", { detail: { timezone: resolved } }));
  } catch { /* ignore non-browser env */ }
  return resolved;
}

function zoneLabel(tz) {
  if (tz === "Europe/London") return "Europe/London (UK — GMT/BST)";
  if (tz === "UTC") return "UTC (Coordinated Universal Time)";
  const parts = String(tz).split("/");
  const city = parts[parts.length - 1].replaceAll("_", " ");
  if (parts.length >= 2) {
    return `${tz} (${city}, ${parts[0].replaceAll("_", " ")})`;
  }
  return tz.replaceAll("_", " ");
}

export function listAvailableTimezones() {
  let rawList = [];
  try {
    if (typeof Intl.supportedValuesOf === "function") {
      rawList = Intl.supportedValuesOf("timeZone");
    }
  } catch { rawList = []; }
  const unique = Array.from(new Set(["Europe/London", "UTC", ...rawList, ...FALLBACK_TIMEZONES]))
    .filter((tz) => tz && typeof tz === "string");
  const rest = unique.filter((tz) => tz !== "Europe/London" && tz !== "UTC").sort();
  return [
    { id: "Europe/London", label: zoneLabel("Europe/London"), group: "Common" },
    { id: "UTC", label: zoneLabel("UTC"), group: "Common" },
    ...rest.map((tz) => ({
      id: tz,
      label: zoneLabel(tz),
      group: tz.includes("/") ? tz.split("/", 1)[0] : "Other",
    })),
  ];
}

export function renderTimezoneOptionsHtml(selectedTz = "", filterText = "") {
  const chosen = selectedTz || getDisplayTimezone();
  const q = String(filterText || "").trim().toLowerCase();
  const all = listAvailableTimezones();
  const filtered = q
    ? all.filter((item) => item.id.toLowerCase().includes(q) || item.label.toLowerCase().includes(q))
    : all;
  const groups = new Map();
  for (const item of filtered) {
    if (!groups.has(item.group)) groups.set(item.group, []);
    groups.get(item.group).push(item);
  }
  const escHtml = (s) => String(s).replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]);
  const out = [];
  for (const [grp, items] of groups.entries()) {
    out.push(`<optgroup label="${escHtml(grp)}">`);
    for (const item of items) {
      out.push(`<option value="${escHtml(item.id)}"${item.id === chosen ? " selected" : ""}>${escHtml(item.label)}</option>`);
    }
    out.push("</optgroup>");
  }
  return out.join("");
}

export function formatTimestampSource(src) {
  if (!src || src === "unavailable") return "Not recorded";
  if (src === "host_utc") return "Host workstation clock (UTC)";
  if (src === "host_filesystem_mtime") return "File modification time (host filesystem)";
  if (src === "native_puma_utc") return "Native PUMA recorded timestamp";
  if (src === "device_reported_utc") return "Device-reported clock";
  return String(src);
}

export function formatPractitionerTimestamp(isoStr, timeZone = "") {
  const raw = String(isoStr || "").trim();
  if (!raw) return "Not recorded";
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return raw;
  const tz = String(timeZone || "").trim() || getDisplayTimezone();
  try {
    const dtf = new Intl.DateTimeFormat("en-GB", {
      timeZone: tz,
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hourCycle: "h23",
      timeZoneName: "short",
    });
    const parts = {};
    for (const p of dtf.formatToParts(d)) {
      parts[p.type] = p.value;
    }
    const tzName = parts.timeZoneName || (tz === "UTC" ? "UTC" : tz);
    return `${parts.day}/${parts.month}/${parts.year} ${parts.hour}:${parts.minute}:${parts.second} ${tzName}`;
  } catch {
    const pad = (n) => String(n).padStart(2, "0");
    return `${pad(d.getUTCDate())}/${pad(d.getUTCMonth() + 1)}/${d.getUTCFullYear()} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())} UTC`;
  }
}

export function formatIsoUtcTimestamp(isoStr) {
  return formatPractitionerTimestamp(isoStr, "UTC");
}

export function localDateTimeValue(date = new Date()) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}

const RECORDED_TIME_PATTERN = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d{3}|\.\d{6})?)?(Z|[+-]\d{2}:\d{2})$/;

export function parseRecordedTimestamp(value) {
  const raw = String(value == null ? "" : value).trim();
  if (!raw) return { ok: false, value: "", offset: "", error: "Enter the time performed." };
  const match = RECORDED_TIME_PATTERN.exec(raw);
  if (!match) {
    return {
      ok: false,
      value: raw,
      offset: "",
      error: "Use a date and time with a UTC offset, for example 2026-01-31T09:15:00+00:00.",
    };
  }
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const hour = Number(match[4]);
  const minute = Number(match[5]);
  const second = Number(match[6] || 0);
  const offset = match[7];
  if (year < 1 || month < 1 || month > 12) {
    return { ok: false, value: raw, offset: "", error: "Use a valid calendar date." };
  }
  const monthEnd = new Date(0);
  monthEnd.setUTCFullYear(year, month, 0);
  const daysInMonth = monthEnd.getUTCDate();
  if (day < 1 || day > daysInMonth) {
    return { ok: false, value: raw, offset: "", error: "Use a valid calendar date." };
  }
  if (hour > 23 || minute > 59 || second > 59) {
    return { ok: false, value: raw, offset: "", error: "Use a 24-hour time between 00:00:00 and 23:59:59." };
  }
  if (offset !== "Z") {
    const offsetHour = Number(offset.slice(1, 3));
    const offsetMinute = Number(offset.slice(4, 6));
    if (offsetHour > 23 || offsetMinute > 59) {
      return { ok: false, value: raw, offset: "", error: "Use a UTC offset between -23:59 and +23:59." };
    }
  }
  return { ok: true, value: raw, offset: offset === "Z" ? "+00:00" : offset, error: "" };
}

export function recordedTimestampNow(date = new Date()) {
  const pad = (n) => String(n).padStart(2, "0");
  const offsetMinutes = -date.getTimezoneOffset();
  const sign = offsetMinutes < 0 ? "-" : "+";
  const absolute = Math.abs(offsetMinutes);
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}` +
    `T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}` +
    `${sign}${pad(Math.floor(absolute / 60))}:${pad(absolute % 60)}`;
}

export function recordedTimestampPrefill(item) {
  const reported = item?.provenance?.time?.original_occurred_at;
  if (reported) return String(reported);
  return item?.occurred_at ? String(item.occurred_at) : "";
}
