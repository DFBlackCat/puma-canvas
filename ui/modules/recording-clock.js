// Keep recorded wall-time and offset intact; these helpers only format or check stated values.
export function formatTimestampSource(src) {
  if (!src || src === "unavailable") return "Not recorded";
  if (src === "host_utc") return "Host workstation clock (UTC)";
  if (src === "host_filesystem_mtime") return "File modification time (host filesystem)";
  if (src === "native_puma_utc") return "Native PUMA recorded timestamp";
  if (src === "device_reported_utc") return "Device-reported clock";
  return String(src);
}

export function formatPractitionerTimestamp(isoStr, timeZone = "UTC") {
  const raw = String(isoStr || "").trim();
  if (!raw) return "Not recorded";
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return raw;
  try {
    const dtf = new Intl.DateTimeFormat("en-GB", {
      timeZone: timeZone || "UTC",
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
    const tzName = parts.timeZoneName || (timeZone === "UTC" ? "UTC" : timeZone);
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
