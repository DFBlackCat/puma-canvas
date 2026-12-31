import { esc as defaultEsc } from "/modules/text.js";

const SURFACES = [
  { id: "devices", label: "Device prep & Info" },
  { id: "live-ops", label: "Live operations" },
  { id: "virtual", label: "Virtual phones" },
];

const LIVE_SUBTABS = [
  { id: "screen", label: "Active devices & screen" },
  { id: "appium", label: "Appium & connections" },
  { id: "hosts", label: "Hosts & nodes" },
];

const KIND_FILTERS = [
  { id: "all", label: "All", title: "Show all devices in inventory" },
  { id: "physical", label: "Physical", title: "Physical phones connected by USB or wireless debugging" },
  { id: "virtual", label: "Virtual", title: "Android emulators and virtual handsets" },
];

const OPERATIONAL_STATE_FILTERS = [
  { id: "all", label: "All states", title: "Show devices in every operational state" },
  { id: "available", label: "Available", title: "Devices available for scheduling and runs" },
  { id: "reserved", label: "Reserved", title: "Devices with an active reservation" },
  { id: "quarantined", label: "Quarantined", title: "Devices isolated from scheduling pending review" },
  { id: "maintenance", label: "Maintenance", title: "Devices temporarily held for upkeep" },
];

const OPERATIONAL_STATE_CHOICES = [
  { id: "available", label: "Available", cls: "fm-op-btn-available" },
  { id: "quarantined", label: "Quarantine", cls: "fm-op-btn-quarantined" },
  { id: "maintenance", label: "Maintenance", cls: "fm-op-btn-maintenance" },
];

const DRILL_SECTIONS = [
  { id: "overview", label: "Overview" },
  { id: "apps", label: "Apps" },
  { id: "accounts", label: "Accounts" },
  { id: "state-records", label: "State records" },
  { id: "audit", label: "Audit log" },
  { id: "provision", label: "Provision & reset" },
];

const PROTECTED_AVDS = new Set(["medium_phone_api_35"]);

function isProtectedAvdName(name) {
  return Boolean(name && PROTECTED_AVDS.has(String(name).trim().toLowerCase()));
}

const FALLBACK_TIMEZONES = [
  { id: "Europe/London", label: "Europe/London (UK — GMT/BST)" },
  { id: "UTC", label: "UTC (Coordinated Universal Time)" },
  { id: "Europe/Dublin", label: "Europe/Dublin" },
  { id: "Europe/Paris", label: "Europe/Paris" },
  { id: "Europe/Berlin", label: "Europe/Berlin" },
  { id: "America/New_York", label: "America/New_York" },
  { id: "America/Chicago", label: "America/Chicago" },
  { id: "America/Los_Angeles", label: "America/Los_Angeles" },
  { id: "Asia/Tokyo", label: "Asia/Tokyo" },
  { id: "Australia/Sydney", label: "Australia/Sydney" },
];

const COMPAT_FILTERS = [
  { id: "all", label: "All", cls: "" },
  { id: "demonstrated_compatible", label: "Compatible", cls: "is-good" },
  { id: "partially_compatible", label: "Partial", cls: "is-accent" },
  { id: "version_difference", label: "Version drift", cls: "is-warn" },
  { id: "preparation_required", label: "Needs prep", cls: "is-warn" },
  { id: "known_incompatible", label: "Incompatible", cls: "is-bad" },
  { id: "untested", label: "Untested", cls: "" },
];

const FALLBACK_SVG_MARKUP = `<svg viewBox="0 0 40 64" width="40" height="64" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2"><rect x="6" y="3" width="28" height="58" rx="5"/><line x1="15" y1="8" x2="25" y2="8"/><circle cx="20" cy="54" r="2"/></svg>`;

const SVG_ICONS = {
  topology: `<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="10" cy="4.2" r="2.2"/><circle cx="4.5" cy="15.5" r="2.2"/><circle cx="15.5" cy="15.5" r="2.2"/><path d="M10 6.4V10M10 10H5.8a1.3 1.3 0 0 0-1.3 1.3v2M10 10h4.2a1.3 1.3 0 0 1 1.3 1.3v2"/></svg>`,
  laptop: `<svg class="fm-topo-host-icon" viewBox="0 0 28 22" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="2.5" width="20" height="13.5" rx="2"/><path d="M1.5 18.5h25"/></svg>`,
  phone: `<svg viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4.5" y="1.75" width="9" height="14.5" rx="2"/><line x1="8" y1="13.75" x2="10" y2="13.75"/></svg>`,
  usb: `<svg viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.55" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="3" cy="9" r="1.5"/><path d="M4.5 9H14.5"/><path d="M12.5 7l2.2 2-2.2 2"/><path d="M7.5 9V6.2c0-.7.5-1.2 1.2-1.2h2.1"/><circle cx="12" cy="5" r="1.2"/><path d="M9.2 9v2.8c0 .7.5 1.2 1.2 1.2h1.6"/><rect x="12" y="11.8" width="2.4" height="2.4" rx="0.4"/></svg>`,
  layers: `<svg viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.55" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 2.5 2.5 6 9 9.5 15.5 6 9 2.5Z"/><path d="M2.5 9.2 9 12.7l6.5-3.5"/><path d="M2.5 12.4 9 15.9l6.5-3.5"/></svg>`,
  apps: `<svg viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.55" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2.5" y="2.5" width="5.2" height="5.2" rx="1.2"/><rect x="10.3" y="2.5" width="5.2" height="5.2" rx="1.2"/><rect x="2.5" y="10.3" width="5.2" height="5.2" rx="1.2"/><rect x="10.3" y="10.3" width="5.2" height="5.2" rx="1.2"/></svg>`,
  bell: `<svg viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.55" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M13.5 11.8V7.6a4.5 4.5 0 0 0-9 0v4.2L3 13.5h12l-1.5-1.7Z"/><path d="M7.5 15.2a1.7 1.7 0 0 0 3 0"/></svg>`,
  checkCircle: `<svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M8 1.2a6.8 6.8 0 1 0 0 13.6A6.8 6.8 0 0 0 8 1.2Zm3.15 5.15-3.7 3.85a.75.75 0 0 1-1.08 0L4.8 8.58a.75.75 0 1 1 1.08-1.04l1.03 1.06 3.16-3.28a.75.75 0 0 1 1.08 1.03Z"/></svg>`,
  warnTriangle: `<svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M8.72 2.26a.82.82 0 0 0-1.44 0L1.32 13.1a.82.82 0 0 0 .72 1.22h11.92a.82.82 0 0 0 .72-1.22L8.72 2.26ZM8 5.6c.42 0 .75.34.75.75v3.1a.75.75 0 0 1-1.5 0v-3.1c0-.41.33-.75.75-.75Zm0 6.8a.9.9 0 1 1 0-1.8.9.9 0 0 1 0 1.8Z"/></svg>`,
  android: `<svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M5.2 2.2a.4.4 0 0 0-.62.5l.88 1.1A4.3 4.3 0 0 0 3.7 7.1h8.6a4.3 4.3 0 0 0-1.76-3.3l.88-1.1a.4.4 0 1 0-.62-.5l-.95 1.18a4.3 4.3 0 0 0-3.7 0L5.2 2.2ZM6.3 5.2a.55.55 0 1 1 0 1.1.55.55 0 0 1 0-1.1Zm3.4 0a.55.55 0 1 1 0 1.1.55.55 0 0 1 0-1.1ZM3.7 7.9v4.1a1.2 1.2 0 0 0 1.2 1.2h.7v1.5a.7.7 0 0 0 1.4 0v-1.5h2v1.5a.7.7 0 0 0 1.4 0v-1.5h.7a1.2 1.2 0 0 0 1.2-1.2V7.9H3.7ZM2.2 7.9a.7.7 0 0 0-.7.7v3a.7.7 0 0 0 1.4 0v-3a.7.7 0 0 0-.7-.7Zm11.6 0a.7.7 0 0 0-.7.7v3a.7.7 0 0 0 1.4 0v-3a.7.7 0 0 0-.7-.7Z"/></svg>`,
  apple: `<svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M11.6 8.4c0-1.5 1.2-2.2 1.3-2.3-.7-1-1.8-1.2-2.2-1.2-.9-.1-1.8.6-2.3.6-.5 0-1.2-.5-2-.5-1 0-2 .6-2.5 1.5-1.1 1.9-.3 4.6.8 6.1.5.7 1.1 1.5 1.9 1.5.8 0 1.1-.5 2-.5.9 0 1.2.5 2 .5.8 0 1.4-.7 1.9-1.5.6-.9.8-1.7.9-1.8-.1 0-1.8-.7-1.8-2.4ZM10.1 3.7c.4-.5.7-1.2.6-1.9-.6 0-1.4.4-1.8.9-.4.4-.7 1.1-.6 1.8.7.1 1.4-.3 1.8-.8Z"/></svg>`,
  battery: `<svg viewBox="0 0 18 14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="1.5" y="2.5" width="13" height="9" rx="1.8"/><path d="M16.2 5.2v3.6"/><rect x="3.5" y="4.5" width="6.5" height="5" rx="0.6" fill="currentColor" stroke="none"/></svg>`,
  storage: `<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="3" width="12" height="10" rx="1.8"/><line x1="2" y1="8.5" x2="14" y2="8.5"/><circle cx="11.2" cy="10.8" r="0.8" fill="currentColor" stroke="none"/></svg>`,
  pencil: `<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11.3 2.5a1.5 1.5 0 0 1 2.1 2.1L5.4 12.6l-3 .9.9-3 8-8Z"/></svg>`,
  play: `<svg viewBox="0 0 14 14" width="12" height="12" fill="currentColor" aria-hidden="true"><path d="M3.2 2.2a.7.7 0 0 1 1.06-.6l7.5 4.8a.7.7 0 0 1 0 1.2l-7.5 4.8a.7.7 0 0 1-1.06-.6V2.2Z"/></svg>`,
  search: `<svg class="fm-search-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="7" cy="7" r="4.5"/><path d="m10.5 10.5 3 3"/></svg>`,
  lock: `<svg class="fm-topo-phone-lock" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="6.2" width="8" height="5.8" rx="1.2"/><path d="M4.8 6.2V4.6a2.2 2.2 0 0 1 4.4 0v1.6"/></svg>`,
  dropArrow: `<svg class="fm-topo-drop-svg" viewBox="0 0 16 22" fill="none" aria-hidden="true"><line x1="8" y1="0" x2="8" y2="17" stroke="currentColor" stroke-width="1.8"/><path d="M3.8 13.5 8 19.2l4.2-5.7" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
  screenPlaceholder: `<svg class="fm-screen-phone-svg" viewBox="0 0 48 80" width="48" height="80" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="6" y="4" width="36" height="72" rx="7"/><line x1="19" y1="10" x2="29" y2="10"/><rect x="11" y="16" width="26" height="48" rx="3" stroke-dasharray="3 3"/><line x1="19" y1="35" x2="29" y2="45"/><line x1="29" y1="35" x2="19" y2="45"/><line x1="20" y1="70" x2="28" y2="70"/></svg>`,
  screenLoading: `<svg class="fm-screen-phone-svg" viewBox="0 0 48 80" width="48" height="80" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="6" y="4" width="36" height="72" rx="7"/><line x1="19" y1="10" x2="29" y2="10"/><rect x="11" y="16" width="26" height="48" rx="3"/><line x1="20" y1="70" x2="28" y2="70"/></svg>`,
};

function isDeviceConnected(dev) {
  if (!dev || dev.archived) return false;
  const avail = String(dev.availability || "").trim().toLowerCase();
  const lastState = String(dev.details?.last_state || "").trim().toLowerCase();
  return avail === "ready" || avail === "online" || avail === "busy" || lastState === "device";
}

function resolveDeviceTransport(dev) {
  if (!dev) return "";
  const kind = resolveDeviceKind(dev);
  const serial = String(dev.serial || "").trim();
  const raw = String(
    dev.connection_type ||
    dev.transport ||
    dev.details?.transport ||
    dev.details?.connection_type ||
    "",
  ).trim();
  const low = raw.toLowerCase();
  if (kind === "virtual" || /^emulator-\d{4,5}$/i.test(serial)) return "Emulator";
  if (kind === "synthetic") return "Synthetic";
  if (low.includes("wifi") || low.includes("wi-fi") || low.includes("wireless") || low.includes("tcp") || looksLikeWirelessEndpoint(serial)) {
    return "Wi-Fi";
  }
  if (low.includes("usb")) return raw.length <= 12 ? raw.toUpperCase() : "USB";
  if (raw) return raw;
  if (kind === "physical" && serial) return "USB";
  return "";
}

function resolveDeviceOsLine(dev) {
  const plat = platformLabel(dev);
  const osVer = String(dev?.profile?.os_version || dev?.android_version || "").trim();
  return osVer ? `${plat} ${osVer}` : plat;
}

function resolveDeviceStorage(dev) {
  if (!dev) return null;
  const totalGbRaw = dev.profile?.storage_total_gb ?? dev.details?.storage_total_gb ??
    (dev.details?.storage_total_mb ? Number(dev.details.storage_total_mb) / 1024 : null);
  const freeMbRaw = dev.storage_free_mb ?? dev.profile?.storage_free_mb ?? dev.details?.storage_free_mb;
  const totalGb = totalGbRaw !== null && totalGbRaw !== undefined && totalGbRaw !== "" ? Number(totalGbRaw) : NaN;
  const freeMb = freeMbRaw !== null && freeMbRaw !== undefined && freeMbRaw !== "" ? Number(freeMbRaw) : NaN;
  if (Number.isFinite(totalGb) && totalGb > 0 && Number.isFinite(freeMb) && freeMb >= 0) {
    const freeGb = freeMb / 1024;
    const usedGb = Math.max(0, totalGb - freeGb);
    const pct = Math.max(0, Math.min(100, Math.round((usedGb / totalGb) * 100)));
    return {
      hasBar: true,
      pct,
      text: `${usedGb.toFixed(1)} GB used of ${totalGb % 1 === 0 ? totalGb.toFixed(0) : totalGb.toFixed(1)} GB (${pct}%)`,
    };
  }
  if (Number.isFinite(freeMb) && freeMb >= 0) {
    return {
      hasBar: false,
      pct: null,
      text: `${formatGbFromMb(freeMb)} free`,
    };
  }
  if (Number.isFinite(totalGb) && totalGb > 0) {
    return {
      hasBar: false,
      pct: null,
      text: `${totalGb % 1 === 0 ? totalGb.toFixed(0) : totalGb.toFixed(1)} GB total`,
    };
  }
  return null;
}

function formatClockOffset(ms, missingLabel = "Unavailable") {
  if (ms === null || ms === undefined || ms === "") return missingLabel;
  const num = Number(ms);
  if (!Number.isFinite(num)) return missingLabel;
  const abs = Math.abs(num);
  if (abs < 1000) return `${num >= 0 ? "+" : "-"}${Math.round(abs)} ms`;
  return `${num >= 0 ? "+" : ""}${(num / 1000).toFixed(1)} s`;
}

function formatBytes(bytes) {
  const n = Number(bytes);
  if (!Number.isFinite(n) || n < 0) return "0 B";
  if (n < 1024) return `${Math.round(n)} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(2)} MB`;
}

function formatGbFromMb(mb) {
  if (mb === null || mb === undefined || mb === "") return "";
  const n = Number(mb);
  if (!Number.isFinite(n) || n < 0) return "";
  if (n >= 1024) return `${(n / 1024).toFixed(1)} GB`;
  return `${Math.round(n)} MB`;
}

function formatShortIso(iso) {
  const raw = String(iso || "").trim();
  if (!raw) return "—";
  const dt = new Date(raw);
  if (Number.isNaN(dt.getTime())) return raw.replace("T", " ").slice(0, 16);
  return dt.toLocaleString("en-GB", {
    year: "numeric",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

function toDatetimeLocalValue(raw) {
  const str = String(raw || "").trim();
  if (!str) return "";
  const dt = new Date(str);
  if (Number.isNaN(dt.getTime())) return "";
  const pad = (n) => String(n).padStart(2, "0");
  return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}T${pad(dt.getHours())}:${pad(dt.getMinutes())}`;
}

function looksLikeWirelessEndpoint(val) {
  const s = String(val || "").trim();
  return /^\d{1,3}(?:\.\d{1,3}){3}:\d{2,5}$/.test(s) || /^\[?[0-9a-fA-F:]+\]?:\d{2,5}$/.test(s) || s.includes("_adb-tls-connect");
}

function resolveDeviceKind(devOrKind) {
  if (typeof devOrKind === "string") {
    const val = devOrKind.trim().toLowerCase();
    if (val === "synthetic") return "synthetic";
    if (val === "virtual" || val === "emulator") return "virtual";
    if (val === "physical") return "physical";
    return "unclassified";
  }
  const dev = devOrKind;
  if (!dev || typeof dev !== "object") return "unclassified";
  const details = dev.details && typeof dev.details === "object" ? dev.details : {};
  const serial = String(dev.serial || "").trim().toLowerCase();
  const envRaw = String(dev.device_environment || dev.environment_kind || "").trim().toLowerCase();
  if (details.is_synthetic || dev.is_synthetic || envRaw === "synthetic") return "synthetic";
  if (/^emulator-\d{4,5}$/.test(serial) || serial.startsWith("emulator-")) return "virtual";
  if (envRaw === "virtual" || envRaw === "emulator") return "virtual";
  if (envRaw === "physical") return "physical";
  return "unclassified";
}

function resolvePlatform(dev) {
  const raw = String(
    dev?.profile?.platform ||
    dev?.platform ||
    dev?.details?.platform ||
    "",
  ).trim().toLowerCase();
  if (raw.includes("ios") || raw.includes("iphone") || raw.includes("ipad") || raw.includes("apple")) {
    return "ios";
  }
  const clue = `${dev?.model || ""} ${dev?.manufacturer || ""} ${dev?.friendly_name || ""}`.toLowerCase();
  if (clue.includes("iphone") || clue.includes("ipad") || clue.includes("apple")) return "ios";
  return "android";
}

function platformLabel(dev) {
  return resolvePlatform(dev) === "ios" ? "iOS" : "Android";
}

function deviceSvgSrc(dev) {
  const kind = resolveDeviceKind(dev);
  if (kind === "virtual" || kind === "synthetic") return "/assets/devices/virtual-phone.svg";
  return resolvePlatform(dev) === "ios"
    ? "/assets/devices/ios-phone.svg"
    : "/assets/devices/android-phone.svg";
}

function isProtectedAvd(devOrAvd) {
  if (!devOrAvd || typeof devOrAvd !== "object") return false;
  return Boolean(
    isProtectedAvdName(devOrAvd.name) ||
    isProtectedAvdName(devOrAvd.friendly_name) ||
    isProtectedAvdName(devOrAvd.details?.avd_name) ||
    devOrAvd.protected ||
    devOrAvd.details?.protected,
  );
}

function isDisposableVirtualDevice(dev) {
  if (!dev || typeof dev !== "object") return false;
  if (resolveDeviceKind(dev) !== "virtual") return false;
  if (isProtectedAvd(dev) || dev.archived) return false;
  return /^emulator-\d{4,5}$/i.test(String(dev.serial || "").trim());
}

function deviceGeneration(dev) {
  const raw =
    dev?.profile?.generation_number ??
    dev?.profile?.generation ??
    dev?.generation_number ??
    dev?.generation ??
    dev?.details?.generation ??
    dev?.details?.environment_generation ??
    1;
  const num = Number(raw);
  return Number.isFinite(num) && num >= 1 ? Math.floor(num) : 1;
}

function kindPillHtml(devOrKind, esc) {
  const val = resolveDeviceKind(devOrKind);
  if (val === "physical") return `<span class="fm-pill is-accent">Physical</span>`;
  if (val === "virtual") return `<span class="fm-pill is-violet">Virtual</span>`;
  if (val === "synthetic") return `<span class="fm-pill is-warn">Synthetic</span>`;
  return `<span class="fm-pill">${esc("Unclassified")}</span>`;
}

function resolveOperationalState(dev) {
  const raw = String(dev?.operational_state || "available").trim().toLowerCase();
  if (raw === "quarantined") return "quarantined";
  if (raw === "maintenance") return "maintenance";
  return "available";
}

function operationalStatePillHtml(stateVal, esc) {
  const val = String(stateVal || "available").trim().toLowerCase();
  if (val === "quarantined") return `<span class="fm-pill is-bad">Quarantined</span>`;
  if (val === "maintenance") return `<span class="fm-pill is-warn">Maintenance</span>`;
  return `<span class="fm-pill is-good">Available</span>`;
}

function availabilityPillHtml(avail, esc) {
  const val = String(avail || "offline").toLowerCase();
  const map = {
    ready: ["Ready", "is-good"],
    online: ["Online", "is-good"],
    planned: ["Planned", "is-accent"],
    busy: ["Busy", "is-warn"],
    needs_prep: ["Needs prep", "is-warn"],
    awaiting_reconciliation: ["Needs check", "is-warn"],
    fenced: ["Needs check", "is-warn"],
    offline: ["Offline", ""],
    archived: ["Archived", "is-muted"],
  };
  const [label, cls] = map[val] || [val.replaceAll("_", " "), ""];
  return `<span class="fm-pill ${cls}">${esc(label)}</span>`;
}

const READINESS_PILLARS = [
  { key: "application_available", label: "Application" },
  { key: "runtime_ready", label: "Runtime" },
  { key: "node_readiness", label: "Node" },
  { key: "device_detection", label: "Device" },
  { key: "mission_compatibility", label: "Mission" },
];

const HOST_READINESS_PILLARS = [
  { key: "application_available", label: "Application" },
  { key: "node_readiness", label: "Node" },
  { key: "device_detection", label: "Device" },
  { key: "session_health", label: "Session" },
  { key: "mission_compatibility", label: "Mission" },
];

const DOCTOR_DOMAINS = [
  { id: "all", label: "All domains" },
  { id: "host", label: "Host" },
  { id: "python", label: "Python" },
  { id: "android", label: "Android" },
  { id: "ios", label: "iOS" },
  { id: "canvas", label: "Canvas" },
];

const DOCTOR_STATUSES = [
  { id: "all", label: "All statuses" },
  { id: "failed", label: "Failed" },
  { id: "blocked", label: "Blocked" },
  { id: "unknown", label: "Unknown" },
  { id: "not_tested", label: "Not tested" },
  { id: "warning", label: "Warning" },
  { id: "passed", label: "Passed" },
  { id: "not_applicable", label: "Not applicable" },
];

const NON_PASSING_BLOCKING_STATUSES = new Set(["failed", "blocked", "unknown", "not_tested"]);

const STATUS_PRECEDENCE = {
  failed: 6,
  blocked: 5,
  unknown: 4,
  not_tested: 3,
  warning: 2,
  passed: 1,
  not_applicable: 0,
};

const ONBOARDING_STEPS = [
  { num: 1, title: "Install", required: true, detail: "Install PUMA Canvas into an isolated Python 3.12 virtual environment with pinned pumapy 7.1.0." },
  { num: 2, title: "Discover", required: true, detail: "Verify connected workstations, USB devices, and registered remote node endpoints without opening device sessions." },
  { num: 3, title: "Diagnose", required: true, detail: "Select Run Doctor to inspect all 43 checks across host, Python, Android, iOS, and Canvas domains." },
  { num: 4, title: "Authorised remediation", required: false, detail: "Only when Doctor flags an automation-eligible item, preview the dry run first and apply only after explicit confirmation." },
  { num: 5, title: "Connect", required: false, detail: "Add and probe remote execution nodes (for example, a Mac mini for iOS) over SSH port forwarding or pinned TLS. Optional for local-only Android." },
  { num: 6, title: "Qualify", required: true, detail: "Select Qualify on each host to confirm the five readiness indicators before scheduling missions." },
  { num: 7, title: "Native smoke test", required: true, detail: "Run the standalone native smoke check for the target platform (for example, puma_canvas.ios_smoke on macOS) and record evidence." },
  { num: 8, title: "Canvas smoke mission", required: true, detail: "Run a minimal non-destructive mission in Canvas and confirm Journal records, SHA-256 hashes, and screenshots." },
  { num: 9, title: "Normal operation", required: true, detail: "Proceed to approved workflows and re-run Doctor or Qualify whenever operating system, Xcode, app versions, or signing profiles change." },
];

function bannerToneClass(tone) {
  if (tone === "good") return "is-good";
  if (tone === "bad") return "is-bad";
  if (tone === "accent") return "is-accent";
  return "is-warn";
}

function hostQualificationPillHtml(qState, esc) {
  const val = String(qState || "unqualified").trim().toLowerCase();
  const map = {
    discovered: ["Discovered", "is-accent"],
    registered: ["Registered", "is-accent"],
    unqualified: ["Unqualified", ""],
    qualifying: ["Qualifying…", "is-accent"],
    qualified: ["Qualified", "is-good"],
    degraded: ["Degraded", "is-warn"],
    busy: ["Busy", "is-warn"],
    offline: ["Offline", "is-muted"],
    blocked: ["Blocked", "is-bad"],
  };
  const [label, cls] = map[val] || [val.replaceAll("_", " "), ""];
  return `<span class="fm-pill ${cls}" data-fm-qual-state="${esc(val)}">${esc(label)}</span>`;
}

function readinessStatusMeta(rawStatus) {
  const val = String(rawStatus || "not_tested").trim().toLowerCase();
  const map = {
    passed: { key: "passed", label: "Passed", cls: "is-good" },
    warning: { key: "warning", label: "Warning", cls: "is-warn" },
    failed: { key: "failed", label: "Failed", cls: "is-bad" },
    blocked: { key: "blocked", label: "Blocked", cls: "is-bad" },
    unknown: { key: "unknown", label: "Unknown", cls: "is-warn" },
    not_tested: { key: "not_tested", label: "Not tested", cls: "" },
    not_applicable: { key: "not_applicable", label: "Not applicable", cls: "is-muted" },
  };
  return map[val] || { key: val, label: val.replaceAll("_", " "), cls: "" };
}

function readinessPillHtml(rawStatus, esc, extraAttr = "") {
  const meta = readinessStatusMeta(rawStatus);
  return `<span class="fm-pill ${meta.cls}" data-fm-status="${esc(meta.key)}"${extraAttr ? ` ${extraAttr}` : ""}>${esc(meta.label)}</span>`;
}

function computeHonestOverallReadiness(report) {
  if (!report || !Array.isArray(report.checks) || !report.checks.length) {
    return "not_tested";
  }
  let worstBlocking = "";
  let worstRank = 0;
  for (const check of report.checks) {
    if (!check || !check.blocking) continue;
    const st = String(check.status || "unknown").trim().toLowerCase();
    if (NON_PASSING_BLOCKING_STATUSES.has(st)) {
      const rank = STATUS_PRECEDENCE[st] ?? 4;
      if (rank > worstRank) {
        worstRank = rank;
        worstBlocking = st;
      }
    }
  }
  const readiness = report.readiness && typeof report.readiness === "object" ? report.readiness : {};
  for (const p of READINESS_PILLARS) {
    const st = String(readiness[p.key]?.status || "not_tested").trim().toLowerCase();
    if (NON_PASSING_BLOCKING_STATUSES.has(st)) {
      const rank = STATUS_PRECEDENCE[st] ?? 4;
      if (rank > worstRank) {
        worstRank = rank;
        worstBlocking = st;
      }
    }
  }
  if (worstBlocking) return worstBlocking;

  const reportedOverall = String(report.overall_status || "").trim().toLowerCase();
  if (NON_PASSING_BLOCKING_STATUSES.has(reportedOverall)) {
    return reportedOverall;
  }
  const hasWarning = reportedOverall === "warning"
    || report.checks.some((c) => String(c?.status || "").toLowerCase() === "warning")
    || READINESS_PILLARS.some((p) => String(readiness[p.key]?.status || "").toLowerCase() === "warning");
  return hasWarning ? "warning" : "passed";
}

function formatObservedValue(val) {
  if (val === null || val === undefined || val === "") return "None";
  if (typeof val === "string") return val;
  if (typeof val === "boolean" || typeof val === "number") return String(val);
  if (Array.isArray(val)) {
    if (!val.length) return "None";
    const items = val.map((item) => (item && typeof item === "object" ? JSON.stringify(item) : String(item)));
    const text = items.join(", ");
    return text.length > 220 ? `${text.slice(0, 217)}…` : text;
  }
  if (typeof val === "object") {
    const entries = Object.entries(val);
    if (!entries.length) return "None";
    const lines = entries.map(([k, v]) => {
      const rendered = (v === null || v === undefined || v === "")
        ? "None"
        : (typeof v === "object" ? JSON.stringify(v) : String(v));
      return `${k}: ${rendered}`;
    });
    const text = lines.join("\n");
    return text.length > 360 ? `${text.slice(0, 357)}…` : text;
  }
  return String(val);
}

function validateHostEndpointForUi(rawUrl) {
  const value = String(rawUrl || "").trim();
  if (!value) return "";
  let parsed;
  try {
    parsed = new URL(value);
  } catch {
    return "Endpoint URL must be a valid http:// or https:// URL.";
  }
  const scheme = parsed.protocol.toLowerCase();
  if (scheme !== "http:" && scheme !== "https:") {
    return "Endpoint URL must use https:// for remote hosts or http:// for loopback.";
  }
  const host = parsed.hostname.replace(/^\[|\]$/g, "").toLowerCase();
  const isLoopback = host === "localhost" || host === "127.0.0.1" || host === "::1";
  if (scheme === "http:" && !isLoopback) {
    return "Plain http:// is only allowed on loopback (127.0.0.1, ::1, localhost). Switch to https:// with TLS pinning or tunnel over SSH to localhost.";
  }
  return "";
}

function buildTechnicalDetailsText(report, hosts, selectedReadiness) {
  const lines = [];
  const overall = computeHonestOverallReadiness(report);
  lines.push(`PUMA Canvas Qualification Summary`);
  lines.push(`Doctor schema: ${report?.schema_version || "not_run"}`);
  lines.push(`Overall readiness: ${overall}`);
  if (report?.readiness && typeof report.readiness === "object") {
    for (const p of READINESS_PILLARS) {
      const entry = report.readiness[p.key] || {};
      lines.push(`- ${p.label}: ${entry.status || "not_tested"}${entry.summary ? ` — ${entry.summary}` : ""}`);
    }
  }
  if (Array.isArray(report?.checks) && report.checks.length) {
    const nonPassing = report.checks.filter((c) => {
      const st = String(c?.status || "").toLowerCase();
      return st !== "passed" && st !== "not_applicable";
    });
    lines.push(`Checks: ${report.checks.length} total, ${nonPassing.length} needing attention`);
    for (const c of nonPassing.slice(0, 30)) {
      lines.push(`  [${c.status}] ${c.id} (${c.domain}${c.blocking ? ", blocking" : ""}): ${c.explanation || ""}`);
    }
  }
  if (Array.isArray(hosts) && hosts.length) {
    lines.push(`Registered hosts (${hosts.length}):`);
    for (const h of hosts) {
      lines.push(`- ${h.id || "local"} (${h.platform || "unknown"}): status=${h.status || "unknown"}, qualification=${h.qualification_state || "unqualified"}`);
    }
  }
  if (selectedReadiness && selectedReadiness.host_id) {
    lines.push(`Last qualified host detail: ${selectedReadiness.host_id} (${selectedReadiness.qualification_state || "unqualified"})`);
  }
  return lines.join("\n");
}

async function copyTextToClipboard(text) {
  if (navigator?.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // Fallback below for restricted local contexts.
    }
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    return Boolean(ok);
  } catch {
    return false;
  }
}

function accountStatusPillHtml(status, esc) {
  const val = String(status || "unprepared").toLowerCase();
  const map = {
    ready: ["Ready", "is-good"],
    pending: ["Pending", "is-warn"],
    needs_attention: ["Needs attention", "is-bad"],
    archived: ["Archived", "is-muted"],
    unprepared: ["Unprepared", ""],
  };
  const [label, cls] = map[val] || [val.replaceAll("_", " "), ""];
  return `<span class="fm-pill ${cls}">${esc(label)}</span>`;
}

function checkStatusPillHtml(status, esc) {
  const val = String(status || "pending").toLowerCase();
  const map = {
    pass: ["Pass", "is-good"],
    fail: ["Fail", "is-bad"],
    warn: ["Warn", "is-warn"],
  };
  const [label, cls] = map[val] || ["Needs check", ""];
  return `<span class="fm-pill ${cls}">${esc(label)}</span>`;
}

function eventTypeLabel(raw) {
  const val = String(raw || "updated").toLowerCase();
  const map = {
    registered: "Device registered",
    discovered: "Device discovered",
    updated: "Details updated",
    profile_updated: "Profile updated",
    package_metadata_updated: "App metadata updated",
    generation_reset: "Generation reset",
    snapshot_saved: "State record saved",
    snapshot_restored: "VM checkpoint restored",
    lease_acquired: "Device reserved",
    lease_released: "Reservation released",
    lease_reaped: "Expired reservation cleared",
    avd_started: "Virtual phone started",
    avd_stopped: "Virtual phone stopped",
    avd_created: "Virtual phone created",
    appium_started: "Appium started",
    device_reconnected: "Reconnected",
    device_reconnect_failed: "Reconnect failed",
    apk_installed: "APK installed",
    apk_install_failed: "APK install failed",
    role_assigned: "Scenario role updated",
    account_updated: "Account updated",
    compatibility_recorded: "Compatibility updated",
    readiness_changed: "Readiness changed",
    operational_state_changed: "Device status changed",
    archived: "Archived",
    restored: "Restored",
    screenshot_saved: "Screenshot saved",
    screenshot_captured: "Screenshot captured",
  };
  if (map[val]) return map[val];
  const spaced = val.replaceAll("_", " ");
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

function eventTypePillHtml(eventType, esc) {
  const val = String(eventType || "updated").toLowerCase();
  let cls = "";
  if (["registered", "discovered", "lease_acquired", "avd_started", "appium_started", "device_reconnected", "apk_installed", "screenshot_saved", "screenshot_captured"].includes(val)) {
    cls = "is-accent";
  } else if (["role_assigned", "snapshot_saved", "snapshot_restored", "account_updated", "compatibility_recorded", "profile_updated", "package_metadata_updated"].includes(val)) {
    cls = "is-violet";
  } else if (["lease_reaped", "archived", "readiness_changed", "generation_reset", "operational_state_changed"].includes(val)) {
    cls = "is-warn";
  } else if (["apk_install_failed", "device_reconnect_failed"].includes(val)) {
    cls = "is-bad";
  }
  return `<span class="fm-pill ${cls}">${esc(eventTypeLabel(val))}</span>`;
}

function originPillHtml(origin, esc) {
  const val = String(origin || "").trim().toLowerCase();
  if (val === "generated") return `<span class="fm-pill is-accent">Generated</span>`;
  if (val === "user_supplied") return `<span class="fm-pill is-violet">User-supplied</span>`;
  if (val === "template_derived") return `<span class="fm-pill is-warn">Template-derived</span>`;
  if (val === "real_observed") return `<span class="fm-pill is-good">Real observed</span>`;
  return `<span class="fm-pill">${esc(val ? val.replaceAll("_", " ") : "Unclassified")}</span>`;
}

function compareVersions(a, b) {
  const parse = (v) => {
    const clean = String(v || "").trim().replace(/^v/i, "").split(/[-+]/)[0];
    if (!/^\d+(?:\.\d+)*$/.test(clean)) return null;
    return clean.split(".").map((n) => Number(n));
  };
  const pa = parse(a);
  const pb = parse(b);
  if (!pa || !pb) return 0;
  const len = Math.max(pa.length, pb.length);
  for (let i = 0; i < len; i += 1) {
    const va = pa[i] || 0;
    const vb = pb[i] || 0;
    if (va < vb) return -1;
    if (va > vb) return 1;
  }
  return 0;
}

function resolveDrift(app) {
  const rawDir = String(app?.version_drift_direction || "").trim().toLowerCase();
  const ref = String(app?.reference_version || "").trim();
  const inst = String(app?.installed_version || "").trim();
  let direction = "";
  if (rawDir === "older" || rawDir === "newer" || rawDir === "match") {
    direction = rawDir === "match" ? "" : rawDir;
  } else if (inst && ref && inst.toLowerCase() !== ref.toLowerCase()) {
    const cmp = compareVersions(inst, ref);
    if (cmp < 0) direction = "older";
    else if (cmp > 0) direction = "newer";
  }
  if (!direction) {
    if (inst && ref && inst.toLowerCase() !== ref.toLowerCase()) {
      return {
        direction: "diff",
        label: "Version difference",
        cls: "is-warn",
        message: app?.version_drift_message || `Installed version differs from PUMA reference (${ref}).`,
      };
    }
    return { direction: "", label: "", cls: "", message: "" };
  }
  if (direction === "older") {
    return {
      direction: "older",
      label: "Older version",
      cls: "is-warn",
      message: app?.version_drift_message || `Older version — consider updating. PUMA supports ${ref}.`,
    };
  }
  return {
    direction: "newer",
    label: "Newer than supported",
    cls: "is-warn",
    message: app?.version_drift_message || `Newer than supported (ref ${ref}) · may break actions, never blocks runs.`,
  };
}

function buildPiiFreeIssueDraft(dev, app) {
  if (app?.upstream_issue_title || app?.upstream_issue_body) {
    return {
      title: String(app.upstream_issue_title || `App compatibility report: ${app.name || app.package_name || app.app_id} ${app.installed_version || ""}`).trim(),
      body: String(app.upstream_issue_body || "").trim(),
    };
  }
  const appName = app?.name || app?.app_id || app?.package_name || "App";
  const pkg = app?.package_name || app?.package || app?.app_id || "unknown";
  const inst = app?.installed_version || "unavailable";
  const ref = app?.reference_version || "unavailable";
  const model = [dev?.manufacturer, dev?.model].filter(Boolean).join(" ") || "Unspecified model";
  const plat = platformLabel(dev);
  const osVer = dev?.profile?.os_version || dev?.android_version || "Unspecified";
  const title = `Compatibility update: ${appName} ${inst} (supported ${ref})`;
  const body = [
    "### Summary",
    `${appName} is running a newer version than PUMA currently supports.`,
    "",
    "### Environment (personal identifiers removed)",
    `- Platform: ${plat} ${osVer}`,
    `- Device model: ${model}`,
    `- App: ${appName}`,
    `- Package: \`${pkg}\``,
    `- Installed version: \`${inst}\``,
    `- PUMA reference version: \`${ref}\``,
    "",
    "### Notes",
    "Add observed action behaviour or screen changes here. Do not include serial numbers, IMEI values, phone numbers, account emails, or case data.",
  ].join("\n");
  return { title, body };
}

function humanizeFieldName(key) {
  const map = {
    friendly_name: "Device name",
    environment_kind: "Device type",
    hardware_serial: "Hardware serial",
    wireless_endpoint: "Wireless endpoint",
    phone_number: "Phone number",
    phone_number_2: "Phone number 2",
    imei: "IMEI",
    imei_2: "IMEI 2",
    carrier: "Carrier",
    carrier_2: "Carrier 2",
    wifi_mac: "Wi-Fi MAC",
    bt_mac: "Bluetooth MAC",
    bluetooth_mac: "Bluetooth MAC",
    architecture: "Architecture",
    cpu_arch: "Architecture",
    bootloader_state: "Bootloader",
    bootloader_status: "Bootloader",
    root_status: "Root status",
    order_number: "Order / SKU",
    order_sku: "Order / SKU",
    model_variant: "Variant",
    ram_gb: "RAM",
    storage_total_gb: "Total storage",
    storage_free_mb: "Free storage",
    os_version: "OS version",
    android_version: "OS version",
    os_build: "Build number",
    build_number: "Build number",
    security_patch: "Security patch",
    screen_lock_type: "Screen lock",
    vault_reference: "Vault reference",
    vault_ref: "Vault reference",
    primary_account_email: "Primary account email",
    primary_account_display_name: "Primary display name",
    primary_account_added_at: "Primary account added",
    manual_install_at: "Manual install date",
    account_username: "Account username",
    account_display_name: "Account display name",
    account_email: "Account email",
    generation_number: "Generation",
    generation: "Generation",
    timezone: "Timezone",
    locale: "Locale",
    availability: "Status",
    operational_state: "Device status",
    canvas_role: "Scenario role",
  };
  if (map[key]) return map[key];
  const spaced = String(key || "").replaceAll("_", " ").trim();
  return spaced ? spaced.charAt(0).toUpperCase() + spaced.slice(1) : "Field";
}

function formatDiffVal(val) {
  if (val === null || val === undefined || val === "") return "empty";
  if (typeof val === "boolean") return val ? "Yes" : "No";
  if (typeof val === "object") return JSON.stringify(val);
  return String(val);
}

function extractEventDiffs(ev) {
  const details = ev?.details && typeof ev.details === "object" ? ev.details : {};
  const diffs = [];

  const pushDiff = (field, oldVal, newVal) => {
    if (String(oldVal ?? "") === String(newVal ?? "")) return;
    diffs.push({
      field: humanizeFieldName(field),
      oldVal: formatDiffVal(oldVal),
      newVal: formatDiffVal(newVal),
    });
  };

  const rawList = Array.isArray(details.changes)
    ? details.changes
    : Array.isArray(details.diff)
      ? details.diff
      : null;

  if (rawList) {
    for (const item of rawList) {
      if (!item || typeof item !== "object") continue;
      const field = item.label || item.field || item.key || "Field";
      const hasVer = item.version_from !== undefined || item.version_to !== undefined;
      const oldV = hasVer ? item.version_from : (item.old_value ?? item.old ?? item.before ?? item.from ?? item.previous);
      const newV = hasVer ? item.version_to : (item.new_value ?? item.new ?? item.after ?? item.to ?? item.current);
      pushDiff(field, oldV, newV);
    }
    if (diffs.length) return diffs;
  }

  const rawMap = details.changes && typeof details.changes === "object" && !Array.isArray(details.changes)
    ? details.changes
    : details.diff && typeof details.diff === "object" && !Array.isArray(details.diff)
      ? details.diff
      : null;

  if (rawMap) {
    for (const [k, v] of Object.entries(rawMap)) {
      if (Array.isArray(v) && v.length >= 2) pushDiff(k, v[0], v[1]);
      else if (v && typeof v === "object") {
        const hasVer = v.version_from !== undefined || v.version_to !== undefined;
        const oldV = hasVer ? v.version_from : (v.old_value ?? v.old ?? v.before ?? v.from ?? v.previous);
        const newV = hasVer ? v.version_to : (v.new_value ?? v.new ?? v.after ?? v.to ?? v.current);
        pushDiff(k, oldV, newV);
      }
    }
    if (diffs.length) return diffs;
  }

  if (details.before && typeof details.before === "object" && details.after && typeof details.after === "object") {
    const keys = new Set([...Object.keys(details.before), ...Object.keys(details.after)]);
    for (const k of keys) pushDiff(k, details.before[k], details.after[k]);
    if (diffs.length) return diffs;
  }

  if (details.field && (details.old_value !== undefined || details.new_value !== undefined)) {
    pushDiff(details.field, details.old_value, details.new_value);
  }
  if (details.from_generation !== undefined || details.to_generation !== undefined) {
    pushDiff("generation", `v${details.from_generation ?? 1}`, `v${details.to_generation ?? 1}`);
  }
  if (details.previous_version !== undefined || details.new_version !== undefined) {
    pushDiff("version", details.previous_version, details.new_version);
  }
  return diffs;
}

function mergeProfile(dev, fetchedProfile) {
  const details = dev?.details && typeof dev.details === "object" ? dev.details : {};
  const embedded = dev?.profile && typeof dev.profile === "object" ? dev.profile : {};
  const remote = fetchedProfile && typeof fetchedProfile === "object"
    ? (fetchedProfile.profile && typeof fetchedProfile.profile === "object" ? fetchedProfile.profile : fetchedProfile)
    : {};
  const remoteEndpoint = fetchedProfile && typeof fetchedProfile === "object" ? (fetchedProfile.adb_endpoint || "") : "";
  const merged = { ...details, ...embedded, ...remote };
  const rawSerial = String(dev?.serial || "").trim();
  const isWireless = looksLikeWirelessEndpoint(rawSerial);
  return {
    platform: merged.platform || resolvePlatform(dev),
    make: merged.make || merged.manufacturer || dev?.manufacturer || "",
    model: merged.model || dev?.model || "",
    model_variant: merged.model_variant || merged.variant || "",
    order_number: merged.order_number || merged.order_sku || merged.sku || "",
    ram_gb: merged.ram_gb ?? (merged.ram_mb ? (Number(merged.ram_mb) / 1024).toFixed(1) : ""),
    storage_total_gb: merged.storage_total_gb ?? (merged.storage_total_mb ? (Number(merged.storage_total_mb) / 1024).toFixed(1) : ""),
    storage_free_mb: merged.storage_free_mb ?? dev?.storage_free_mb ?? "",
    carrier: merged.carrier || merged.sim_carrier || "",
    carrier_2: merged.carrier_2 || merged.secondary_carrier || merged.sim_carrier_2 || "",
    phone_number: merged.phone_number || "",
    phone_number_2: merged.phone_number_2 || merged.secondary_phone_number || "",
    imei: merged.imei || merged.imei_1 || "",
    imei_2: merged.imei_2 || "",
    hardware_serial: merged.hardware_serial || (isWireless ? "" : rawSerial),
    wireless_endpoint: remoteEndpoint || merged.wireless_endpoint || merged.adb_endpoint || (isWireless ? rawSerial : ""),
    wifi_mac: merged.wifi_mac || "",
    bt_mac: merged.bt_mac || merged.bluetooth_mac || "",
    architecture: merged.architecture || merged.cpu_arch || merged.arch || merged.abi || "",
    bootloader_state: merged.bootloader_state || merged.bootloader_status || merged.bootloader || "",
    root_status: merged.root_status || (merged.rooted === true ? "Rooted" : merged.rooted === false ? "Not rooted" : ""),
    os_version: merged.os_version || merged.android_version || dev?.android_version || "",
    os_build: merged.os_build || merged.build_number || merged.build_id || dev?.build_fingerprint || "",
    security_patch: merged.security_patch || "",
    timezone: merged.timezone || dev?.timezone || "Europe/London",
    locale: merged.locale || dev?.locale || "en-GB",
    screen_lock_type: merged.screen_lock_type || merged.lock_type || "",
    vault_reference: merged.vault_reference || merged.vault_ref || merged.lock_vault_ref || merged.credential_ref || "",
    primary_account_type: merged.primary_account_type || (merged.platform === "ios" ? "apple" : "google"),
    primary_account_email: merged.primary_account_email || merged.primary_email || "",
    primary_account_display_name: merged.primary_account_display_name || merged.primary_display_name || "",
    primary_account_added_at: merged.primary_account_added_at || merged.primary_added_at || "",
    notes: merged.notes ?? dev?.notes ?? "",
    generation: Number(merged.generation_number ?? merged.generation ?? deviceGeneration(dev)) || 1,
  };
}

function normalizeApps(raw, dev) {
  const pkgIndex = new Map();
  for (const p of (Array.isArray(dev?.packages) ? dev.packages : [])) {
    const key = String(p?.package_name || p?.package || "").trim().toLowerCase();
    if (key) pkgIndex.set(key, p);
  }
  const sourceApps = Array.isArray(raw?.apps) ? raw.apps : [];
  const apps = sourceApps.map((a) => {
    const pkgName = String(a.package_name || a.package || "").trim();
    const meta = pkgIndex.get(pkgName.toLowerCase()) || {};
    const cls = a.classification || ({
      Installed: "untested",
      "Version difference": "version_difference",
      Untested: "untested",
      Unavailable: "unavailable",
    }[a.status] || "untested");
    return {
      ...meta,
      ...a,
      package_name: pkgName,
      name: a.name || a.app_name || pkgName || a.app_id || "App",
      installed_version: a.installed_version || a.version || a.app_version || meta.app_version || meta.version || "",
      reference_version: a.reference_version || (a.pins || [])[0] || "",
      first_install_at: a.first_install_at || meta.first_install_at || "",
      last_update_at: a.last_update_at || meta.last_update_at || "",
      manual_install_at: a.manual_install_at || meta.manual_install_at || "",
      account_username: a.account_username || meta.account_username || "",
      account_display_name: a.account_display_name || meta.account_display_name || "",
      account_email: a.account_email || meta.account_email || "",
      notes: a.notes || meta.notes || "",
      supported_actions: Array.isArray(a.supported_actions) ? a.supported_actions : [],
      tested_actions: a.tested_actions && typeof a.tested_actions === "object" ? a.tested_actions : {},
      supported_action_count: Number(a.supported_action_count ?? a.action_count ?? 0),
      tested_action_count: Number(a.tested_action_count ?? 0),
      passed_action_count: Number(a.passed_action_count ?? 0),
      prep_requirements: Array.isArray(a.prep_requirements) ? a.prep_requirements : [],
      limitations: a.limitations || "",
      classification: cls,
      last_diagnostic_summary: a.last_diagnostic_summary || a.detail || "",
      last_diagnostic_technical: a.last_diagnostic_technical || "",
    };
  });

  if (!apps.length && pkgIndex.size) {
    for (const meta of pkgIndex.values()) {
      const pkgName = String(meta.package_name || meta.package || "").trim();
      apps.push({
        ...meta,
        app_id: pkgName,
        package_name: pkgName,
        name: meta.app_name || meta.name || pkgName.split(".").pop() || pkgName,
        installed_version: meta.installed_version || meta.app_version || meta.version || "",
        reference_version: "",
        classification: "untested",
        supported_actions: [],
        tested_actions: {},
        supported_action_count: 0,
        tested_action_count: 0,
        passed_action_count: 0,
      });
    }
  }

  return {
    device_id: raw?.device_id || dev?.id || "",
    apps,
    other_installed: Array.isArray(raw?.other_installed) ? raw.other_installed : [],
  };
}

function resolveTheme() {
  const rootTheme = document?.documentElement?.dataset?.theme;
  if (rootTheme === "dark" || rootTheme === "light") return rootTheme;
  const journalMount = document?.querySelector?.("#journal-workspace");
  const jTheme = journalMount?.dataset?.journalTheme;
  if (jTheme === "dark" || jTheme === "light") return jTheme;
  if (typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)")?.matches) {
    return "dark";
  }
  return "light";
}

function mapSurfaceRoute(raw) {
  const key = String(raw || "").trim().toLowerCase();
  if (!key || ["readiness", "devices", "inventory", "prep", "overview"].includes(key)) {
    return { surface: "devices" };
  }
  if (["appium", "connections"].includes(key)) {
    return { surface: "live-ops", liveSubTab: "appium" };
  }
  if (["hosts", "nodes"].includes(key)) {
    return { surface: "live-ops", liveSubTab: "hosts" };
  }
  if (["live-ops", "liveops", "live", "screen", "active"].includes(key)) {
    return { surface: "live-ops", liveSubTab: "screen" };
  }
  if (["avds", "virtual", "virtual-phones"].includes(key)) {
    return { surface: "virtual" };
  }
  if (["apps", "accounts", "audit", "provision"].includes(key)) {
    return { surface: "devices", section: key };
  }
  if (["state-records", "snapshots"].includes(key)) {
    return { surface: "devices", section: "state-records" };
  }
  if (key === "history") {
    return { surface: "devices", section: "audit" };
  }
  return null;
}

export function createFarmWorkspace({
  $, state, api, esc = defaultEsc, toast,
  onUseInCanvas, onViewInJournal, onDevicesChanged, onRoleAssigned, onOpenSyntheticStudio = null,
  onValidateScenario = null,
  getActiveRun, onOpenCanvas, onJumpToCanvasRun,
}) {
  const fState = {
    opened: false,
    loading: false,
    refreshing: false,
    error: "",
    warnings: [],
    summary: null,
    devices: [],
    profiles: [],
    leases: [],
    appium: null,
    hosts: [],
    hostsMessage: "",
    hostsMessageTone: "warn",
    qualifyingHostId: "",
    hostReadinessById: {},
    selectedReadinessHostId: "",
    doctorLoading: false,
    doctorReport: null,
    doctorMessage: "",
    doctorMessageTone: "warn",
    doctorDomainFilter: "all",
    doctorStatusFilter: "all",
    doctorShowAllChecks: false,
    doctorChecksOpen: false,
    exportBusy: false,
    diagnosticsBundle: null,
    remediationBusyId: "",
    remediationPreviewById: {},
    remediationResult: null,
    timezones: FALLBACK_TIMEZONES,

    // Request deduplication & freshness guards
    coreLoadPromise: null,
    refreshPromise: null,
    avdLoadPromise: null,
    liveRunFetchPromise: null,
    lastDevicesLoadedAt: 0,
    lastRefreshAt: 0,
    lastRefreshResult: null,
    avdsLoadedAt: 0,
    avdLoading: false,

    // Live Canvas mini-view state (Live operations surface only)
    polledLiveRun: null,
    liveRunPollTimer: null,

    // Navigation
    surface: "devices",
    liveSubTab: "screen",
    benchView: "topology",
    viewMode: "grid",
    drillDeviceId: "",
    drillSection: "overview",
    selectedDeviceId: "",
    selectedDeviceIds: new Set(),
    triageTab: "properties",
    triageEditingAlias: false,
    triageChecksBusyId: "",
    bulkConfirm: "",
    bulkBusy: false,

    // Per-device cached telemetry for Capability Matrix & Triage Inspector
    profileReportsByDevice: {},
    appsByDevice: {},
    historyByDevice: {},

    // Overview filters
    kindFilter: "all",
    opStateFilter: "all",
    showArchived: false,
    search: "",
    registerOpen: false,
    registerSubmitting: false,
    registerDiscovering: false,
    registerDiscovery: null,
    registerDiscoveryError: "",

    // Operational state & guided reset readiness
    opStateBusy: false,
    opReasonByDevice: {},
    resetSubmitting: false,
    resetReadiness: { loading: false, deviceId: "", data: null, error: "" },

    // Device detail data
    deviceProfile: null,
    selectedProfileId: "",
    profileReport: null,
    appsReport: null,
    appFilter: "all",
    appSearch: "",
    appSortKey: "name",
    appSortDir: "asc",
    accounts: [],
    prevAccountStatusByKey: {},
    showArchivedAccounts: false,
    accountCustomApp: false,
    editingAccountId: "",
    history: [],
    snapshots: [],
    envTransitions: [],
    screenshotsByDevice: {},
    livePreviewNonce: {},
    liveScreenState: { url: "", status: "idle" },
    liveBusy: false,
    apkInstallOpen: false,
    apkBusy: false,
    reconnectBusyId: "",
    refreshReadinessBusy: false,

    // Virtual phones
    avdAvailable: true,
    avdMessage: "",
    avdSdk: null,
    avds: [],
    avdSnapshots: {},
    avdCreateOpen: false,
    avdCustomImage: false,
    avdSnapInputs: {},

    // Disposable virtual provisioning
    popBundleDirs: {},
    popContentOrigins: {},
    popDisposableConfirmed: {},
    popIncludeVideos: true,
    popIncludeVcf: true,
    popIncludeContentContacts: false,
    popBusy: "",
    popPreviewByDevice: {},
    popManifestByDevice: {},
    popVerifyByDevice: {},
    popRemoveByDevice: {},
    popErrorByDevice: {},

    // Modals
    modal: null,
  };

  let themeObserver = null;

  function getMount() {
    return $("#farm-workspace");
  }

  function syncTheme() {
    const mount = getMount();
    if (!mount) return;
    mount.dataset.farmTheme = resolveTheme();
  }

  function ensureThemeObserver() {
    if (themeObserver || typeof MutationObserver !== "function") return;
    themeObserver = new MutationObserver(() => syncTheme());
    if (document.documentElement) {
      themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    }
    const journalMount = document.querySelector("#journal-workspace");
    if (journalMount) {
      themeObserver.observe(journalMount, { attributes: true, attributeFilter: ["data-journal-theme"] });
    }
  }

  function currentDevice() {
    const targetId = fState.drillDeviceId || fState.selectedDeviceId;
    return fState.devices.find((d) => d.id === targetId) || null;
  }

  function isDeviceReserved(dev) {
    if (!dev || !dev.id) return false;
    if (fState.leases.some((l) => l.device_id === dev.id && String(l.status || "active").toLowerCase() === "active")) {
      return true;
    }
    return String(dev.availability || "").toLowerCase() === "busy";
  }

  function operationalStateCounts() {
    const pool = fState.devices.filter((d) => fState.showArchived || !d.archived);
    const s = !fState.showArchived && fState.summary ? fState.summary : null;
    const opMap = s?.operational_states && typeof s.operational_states === "object" ? s.operational_states : null;
    const hasLoaded = fState.devices.length > 0;
    return {
      all: hasLoaded ? pool.length : Number(s?.total ?? 0),
      available: hasLoaded
        ? pool.filter((d) => resolveOperationalState(d) === "available").length
        : Number(s?.operational_available ?? opMap?.available ?? 0),
      reserved: hasLoaded
        ? pool.filter(isDeviceReserved).length
        : Number(s?.active_leases ?? 0),
      quarantined: hasLoaded
        ? pool.filter((d) => resolveOperationalState(d) === "quarantined").length
        : Number(s?.quarantined ?? opMap?.quarantined ?? 0),
      maintenance: hasLoaded
        ? pool.filter((d) => resolveOperationalState(d) === "maintenance").length
        : Number(s?.maintenance ?? opMap?.maintenance ?? 0),
    };
  }

  function filteredDevices() {
    const q = fState.search.trim().toLowerCase();
    return fState.devices.filter((d) => {
      if (!fState.showArchived && d.archived) return false;
      if (fState.kindFilter !== "all" && resolveDeviceKind(d) !== fState.kindFilter) return false;
      if (fState.opStateFilter === "reserved") {
        if (!isDeviceReserved(d)) return false;
      } else if (fState.opStateFilter !== "all") {
        if (resolveOperationalState(d) !== fState.opStateFilter) return false;
      }
      if (!q) return true;
      return [
        d.id, d.friendly_name, d.serial, d.profile?.hardware_serial,
        d.model, d.manufacturer, d.android_version, d.profile?.os_version,
        d.connection_type, d.notes, d.canvas_role, d.operational_state,
      ].some((v) => String(v || "").toLowerCase().includes(q));
    });
  }

  function updateTopbarBadge() {
    const badge = $("#farm-count-badge");
    if (!badge) return;
    const count = Number(fState.summary?.active_leases || 0);
    badge.textContent = String(count);
    badge.hidden = !Number.isFinite(count) || count <= 0;
  }

  function timezoneOptionsHtml(selectedValue) {
    const current = String(selectedValue || "Europe/London").trim();
    const list = Array.isArray(fState.timezones) && fState.timezones.length
      ? fState.timezones
      : FALLBACK_TIMEZONES;
    const hasCurrent = list.some((tz) => (tz.id || tz) === current);
    const items = hasCurrent ? list : [{ id: current, label: current }, ...list];
    return items.map((tz) => {
      const id = typeof tz === "string" ? tz : String(tz.id || "");
      const label = typeof tz === "string" ? tz : String(tz.label || id);
      return `<option value="${esc(id)}"${id === current ? " selected" : ""}>${esc(label)}</option>`;
    }).join("");
  }

  function accountAppOptions(dev) {
    const map = new Map();
    const add = (id, label) => {
      const cleanId = String(id || "").trim();
      if (!cleanId) return;
      if (!map.has(cleanId.toLowerCase())) {
        map.set(cleanId.toLowerCase(), { id: cleanId, label: String(label || cleanId).trim() });
      }
    };
    for (const a of (fState.appsReport?.apps || [])) {
      add(a.app_id || a.package_name || a.name, a.name || a.app_id || a.package_name);
    }
    for (const p of (Array.isArray(dev?.packages) ? dev.packages : [])) {
      const pkg = String(p?.package_name || p?.package || "").trim();
      const friendly = p?.app_name || p?.name || pkg.split(".").pop() || pkg;
      add(pkg, friendly);
    }
    for (const acc of fState.accounts) {
      add(acc.app_id || acc.app_name, acc.app_name || acc.app_id);
    }
    return [...map.values()].sort((a, b) => a.label.localeCompare(b.label, "en-GB"));
  }

  async function ensureTimezones() {
    if (fState.timezones !== FALLBACK_TIMEZONES) return;
    try {
      const resp = await api("farm/timezones");
      const list = Array.isArray(resp) ? resp : (Array.isArray(resp?.timezones) ? resp.timezones : []);
      if (list.length) fState.timezones = list;
    } catch {
      // Keep built-in fallback list cleanly.
    }
  }

  const REFRESH_COOLDOWN_MS = 5000;
  const LIVE_RUN_POLL_MS = 2500;

  function isActiveRunState(rawState) {
    return ["running", "cancelling", "paused"].includes(String(rawState || "").toLowerCase());
  }

  function isActivelyRunningState(rawState) {
    return ["running", "cancelling"].includes(String(rawState || "").toLowerCase());
  }

  function resolveActiveCanvasRun() {
    const hostRun = typeof getActiveRun === "function" ? getActiveRun() : null;
    if (hostRun && isActiveRunState(hostRun.state)) return hostRun;
    if (fState.polledLiveRun && isActiveRunState(fState.polledLiveRun.state)) return fState.polledLiveRun;
    return null;
  }

  function stopLiveRunPolling() {
    if (fState.liveRunPollTimer !== null) {
      clearTimeout(fState.liveRunPollTimer);
      fState.liveRunPollTimer = null;
    }
  }

  function scheduleLiveRunPollingIfNeeded() {
    stopLiveRunPolling();
    if (!fState.opened || fState.surface !== "live-ops") return;
    const active = resolveActiveCanvasRun();
    if (!active || !isActivelyRunningState(active.state)) return;
    fState.liveRunPollTimer = setTimeout(() => {
      fState.liveRunPollTimer = null;
      void pollLiveCanvasRun();
    }, LIVE_RUN_POLL_MS);
  }

  async function pollLiveCanvasRun({ renderAfter = true } = {}) {
    if (!fState.opened || fState.surface !== "live-ops") {
      stopLiveRunPolling();
      return null;
    }
    if (fState.liveRunFetchPromise) return fState.liveRunFetchPromise;
    fState.liveRunFetchPromise = (async () => {
      try {
        const resp = await api("scenario-runs?limit=1");
        const items = Array.isArray(resp?.items) ? resp.items : (Array.isArray(resp) ? resp : []);
        const latest = items[0] || null;
        fState.polledLiveRun = latest && isActiveRunState(latest.state) ? latest : null;
      } catch {
        // Keep last known run state quietly without interrupting Live operations.
      } finally {
        fState.liveRunFetchPromise = null;
      }
      if (renderAfter && fState.opened && fState.surface === "live-ops") {
        render();
      }
      scheduleLiveRunPollingIfNeeded();
      return resolveActiveCanvasRun();
    })();
    return fState.liveRunFetchPromise;
  }

  function formatElapsedCompact(ms) {
    const n = Number(ms);
    if (!Number.isFinite(n) || n < 0) return "";
    const totalSec = Math.floor(n / 1000);
    if (totalSec < 60) return `${totalSec}s`;
    const mins = Math.floor(totalSec / 60);
    const secs = totalSec % 60;
    if (mins < 60) return `${mins}m ${String(secs).padStart(2, "0")}s`;
    const hrs = Math.floor(mins / 60);
    const remMins = mins % 60;
    return `${hrs}h ${String(remMins).padStart(2, "0")}m`;
  }

  function buildLiveCanvasRunVm(run) {
    if (!run || !isActiveRunState(run.state)) return null;
    const rawState = String(run.state || "").toLowerCase();
    const statusLabel = rawState === "paused" ? "Paused" : rawState === "cancelling" ? "Stopping" : "Running";
    const statusCls = rawState === "running" ? "is-good" : "is-warn";

    const scenarioName = String(
      run.scenario_name ||
      run.fitness?.scenario_name ||
      (state?.scenario?.id && state.scenario.id === run.scenario_id ? state.scenario.name : "") ||
      state?.scenario?.name ||
      "Active scenario",
    ).trim();

    const finishedSet = new Set(["passed", "completed", "completed_with_review", "failed", "skipped", "aborted", "cancelled", "inconclusive"]);
    let total = 0;
    let done = 0;
    let currentStepLabel = "";
    const deviceNames = [];
    const seenDevices = new Set();

    const addDevName = (raw) => {
      const val = String(raw || "").trim();
      if (!val || seenDevices.has(val)) return;
      seenDevices.add(val);
      deviceNames.push(val);
    };

    if (Array.isArray(run.devices)) {
      for (const d of run.devices) addDevName(d);
    }

    const nodeEntries = run.nodes && typeof run.nodes === "object" && !Array.isArray(run.nodes)
      ? Object.entries(run.nodes)
      : [];

    if (nodeEntries.length) {
      const plannedIds = Array.isArray(run.fitness?.ordered_node_ids) ? run.fitness.ordered_node_ids : [];
      const scnNodes = Array.isArray(state?.scenario?.nodes) ? state.scenario.nodes : [];
      total = Math.max(
        plannedIds.length,
        Number(run.fitness?.steps_total || 0),
        run.scenario_id && state?.scenario?.id === run.scenario_id ? scnNodes.length : 0,
        nodeEntries.length,
      );
      for (const [, nr] of nodeEntries) {
        if (finishedSet.has(String(nr?.state || "").toLowerCase())) done += 1;
        if (nr?.device_id && !deviceNames.length) {
          const match = fState.devices.find((d) => d.id === nr.device_id)
            || (Array.isArray(state?.devices) ? state.devices.find((d) => d.id === nr.device_id) : null);
          addDevName(match?.friendly_name || match?.alias || match?.model || nr.device_id);
        }
      }
      const curId = String(run.current_node_id || "").trim();
      if (curId) {
        const scnNode = scnNodes.find((n) => n.id === curId);
        const nr = run.nodes[curId];
        currentStepLabel = String(scnNode?.label || nr?.label || nr?.action_id || curId).trim();
      }
    } else {
      total = Math.max(0, Number(run.planned_total || 0));
      const oc = run.outcome_counts && typeof run.outcome_counts === "object" ? run.outcome_counts : {};
      const counted = Object.entries(oc).reduce((sum, [k, v]) => (
        finishedSet.has(String(k).toLowerCase()) ? sum + (Number(v) || 0) : sum
      ), 0);
      done = counted > 0 ? counted : Math.max(0, Number(run.step_count || 0));
      if (run.summary) currentStepLabel = String(run.summary).trim();
    }

    if (!currentStepLabel && run.summary) {
      currentStepLabel = String(run.summary).trim();
    }
    if (currentStepLabel.length > 96) {
      currentStepLabel = `${currentStepLabel.slice(0, 93)}…`;
    }

    const stepNum = total > 0
      ? Math.min(total, rawState === "running" && done < total ? done + 1 : Math.max(done, 1))
      : 0;
    const stepText = total > 0
      ? `Step ${stepNum} of ${total}`
      : done > 0
        ? `${done} step${done === 1 ? "" : "s"} done`
        : "Preparing steps";
    const pct = total > 0 ? Math.max(4, Math.min(100, Math.round((done / total) * 100))) : 0;

    let elapsedMs = Number(run.elapsed_ms);
    if (!Number.isFinite(elapsedMs) || elapsedMs < 0) {
      const startedMs = Date.parse(String(run.started_at || ""));
      elapsedMs = Number.isFinite(startedMs) ? Math.max(0, Date.now() - startedMs) : NaN;
    }

    return {
      id: String(run.id || ""),
      state: rawState,
      statusLabel,
      statusCls,
      scenarioName,
      stepText,
      currentStepLabel,
      deviceLabel: deviceNames.slice(0, 2).join(", ") + (deviceNames.length > 2 ? ` +${deviceNames.length - 2}` : ""),
      elapsedText: Number.isFinite(elapsedMs) ? formatElapsedCompact(elapsedMs) : "",
      pct,
    };
  }

  async function refreshDevices({ force = false } = {}) {
    if (fState.refreshPromise) return fState.refreshPromise;
    if (!force && fState.lastRefreshAt && Date.now() - fState.lastRefreshAt < REFRESH_COOLDOWN_MS) {
      return fState.lastRefreshResult;
    }
    fState.refreshing = true;
    render();
    fState.refreshPromise = (async () => {
      try {
        const resp = await api("farm/devices/refresh", { probe_adb: !state.config?.preview, create_snapshots: true });
        fState.lastRefreshAt = Date.now();
        fState.lastRefreshResult = resp || null;
        fState.warnings = Array.isArray(resp?.warnings) ? resp.warnings : [];
        toast?.(`Inventory refreshed (${resp?.refreshed_count || 0} synced).`);
        await onDevicesChanged?.();
        await loadCore({ force: true });
        return resp;
      } catch (err) {
        toast?.(err.message || "Refresh failed.", true);
        return null;
      } finally {
        fState.refreshing = false;
        fState.refreshPromise = null;
        render();
      }
    })();
    return fState.refreshPromise;
  }

  async function discoverPhonesForRegister() {
    if (fState.registerDiscovering) return;
    const prevSelectedId = String(fState.registerDiscovery?.selectedId || "");
    fState.registerDiscovering = true;
    fState.registerDiscoveryError = "";
    render();
    try {
      const resp = await api("farm/devices/refresh", {
        probe_adb: !state.config?.preview,
        create_snapshots: false,
      });
      const discStatus = await api("discovery-status").catch(() => null);
      if (discStatus && typeof discStatus === "object") state.lastDiscoveryStatus = discStatus;
      const hostIsMac = state.config?.host_platform === "darwin";
      const allDevices = Array.isArray(resp?.devices) ? resp.devices : [];
      const connected = allDevices.filter((d) => {
        if (!d || d.archived) return false;
        const plat = String(d.profile?.platform || "android").toLowerCase();
        const lastState = String(d.details?.last_state || "").toLowerCase();
        const avail = String(d.availability || "").toLowerCase();
        const isConn = lastState === "device" || avail === "ready" || avail === "needs_prep" || avail === "busy";
        if (plat === "ios" && !hostIsMac) return false;
        return isConn;
      });
      const warnings = Array.isArray(resp?.warnings)
        ? resp.warnings.map((w) => String(w || "").trim()).filter(Boolean)
        : [];
      const pushDiscWarn = (key, label) => {
        const entry = discStatus?.[key];
        if (!entry || typeof entry !== "object") return;
        if (entry.status !== "error" && entry.status !== "unavailable") return;
        const msg = `${label} discovery ${entry.status}${entry.error ? `: ${entry.error}` : ""}`;
        if (!warnings.some((w) => w.toLowerCase().includes(msg.toLowerCase().slice(0, 24)))) {
          warnings.push(msg);
        }
      };
      pushDiscWarn("ios", "iOS");
      pushDiscWarn("adb", "ADB");
      const stillPresent = prevSelectedId && connected.some((d) => String(d.id || d.serial || "") === prevSelectedId);
      fState.registerDiscovery = {
        devices: connected,
        warnings,
        adbProbed: Boolean(resp?.adb_probed),
        iosProbed: Boolean(resp?.ios_probed || (discStatus?.ios?.status && discStatus.ios.status !== "not_applicable")),
        previewMode: Boolean(state.config?.preview),
        refreshedAt: String(resp?.refreshed_at || ""),
        selectedId: stillPresent ? prevSelectedId : "",
      };
      fState.warnings = warnings;
      await onDevicesChanged?.();
      onValidateScenario?.();
      await loadCore({ force: true });
    } catch (err) {
      fState.registerDiscovery = null;
      fState.registerDiscoveryError = String(err?.message || "Could not scan for connected phones.");
    } finally {
      fState.registerDiscovering = false;
      render();
    }
  }

  async function loadCore({ force = false } = {}) {
    if (fState.coreLoadPromise) return fState.coreLoadPromise;
    if (!force && fState.lastDevicesLoadedAt && Date.now() - fState.lastDevicesLoadedAt < REFRESH_COOLDOWN_MS) {
      await loadActiveViewData();
      return;
    }
    fState.coreLoadPromise = (async () => {
      fState.loading = true;
      fState.error = "";
      render();
      try {
        const [summary, devResp, profResp, leaseResp, appiumResp] = await Promise.all([
          api("farm/summary"),
          api("farm/devices?include_archived=1"),
          api("farm/profiles"),
          api("farm/leases?status=active"),
          api("farm/appium/status?probe=0"),
          ensureTimezones(),
        ]);
        fState.summary = summary || null;
        fState.devices = Array.isArray(devResp?.devices) ? devResp.devices : [];
        fState.profiles = Array.isArray(profResp?.profiles) ? profResp.profiles : [];
        fState.leases = Array.isArray(leaseResp?.leases) ? leaseResp.leases : [];
        fState.appium = appiumResp || null;
        fState.lastDevicesLoadedAt = Date.now();

        if (!fState.selectedDeviceId || !fState.devices.some((d) => d.id === fState.selectedDeviceId)) {
          const firstActive = fState.devices.find((d) => !d.archived) || fState.devices[0] || null;
          fState.selectedDeviceId = firstActive ? firstActive.id : "";
        }
        if (fState.drillDeviceId && !fState.devices.some((d) => d.id === fState.drillDeviceId)) {
          fState.drillDeviceId = "";
        }
        const dev = currentDevice();
        if (dev && !fState.selectedProfileId) {
          fState.selectedProfileId = dev.prep_profile_id || fState.profiles[0]?.id || "";
        }
        updateTopbarBadge();
      } catch (err) {
        fState.error = err.message || "Could not load Device Manager inventory.";
      } finally {
        fState.loading = false;
        fState.coreLoadPromise = null;
      }
      render();
      await loadActiveViewData();
    })();
    return fState.coreLoadPromise;
  }

  async function loadDeviceProfile(devId) {
    try {
      const resp = await api(`farm/devices/${encodeURIComponent(devId)}/profile`);
      if (fState.drillDeviceId === devId) fState.deviceProfile = resp || null;
    } catch {
      if (fState.drillDeviceId === devId) fState.deviceProfile = null;
    }
  }

  async function loadDeviceApps(dev) {
    if (!dev) return;
    let matrix = null;
    try {
      matrix = await api(`farm/devices/${encodeURIComponent(dev.id)}/compatibility`);
    } catch (compatErr) {
      if (compatErr.status === 404 || compatErr.status === 501) {
        matrix = await api(`farm/devices/${encodeURIComponent(dev.id)}/apps`).catch(() => null);
      } else {
        matrix = null;
      }
    }
    const normalized = normalizeApps(matrix, dev);
    fState.appsByDevice[dev.id] = normalized;
    if (currentDevice()?.id === dev.id) {
      fState.appsReport = normalized;
    }
  }

  async function loadDeviceAccounts(devId) {
    try {
      const resp = await api(`farm/devices/${encodeURIComponent(devId)}/accounts`);
      if (currentDevice()?.id === devId) {
        fState.accounts = Array.isArray(resp?.accounts) ? resp.accounts : [];
      }
    } catch {
      if (currentDevice()?.id === devId) fState.accounts = [];
    }
  }

  async function loadDeviceSnapshots(devId) {
    try {
      const resp = await api(`farm/devices/${encodeURIComponent(devId)}/snapshots`);
      if (currentDevice()?.id === devId) {
        fState.snapshots = Array.isArray(resp?.snapshots) ? resp.snapshots : [];
      }
    } catch {
      if (currentDevice()?.id === devId) fState.snapshots = [];
    }
  }

  async function loadDeviceHistory(devId) {
    try {
      const [histResp, transResp] = await Promise.all([
        api(`farm/devices/${encodeURIComponent(devId)}/history?limit=150`).catch(() => null),
        api(`farm/devices/${encodeURIComponent(devId)}/environment-transitions?limit=30`).catch(() => null),
      ]);
      const evs = Array.isArray(histResp?.events) ? histResp.events : [];
      fState.historyByDevice[devId] = evs;
      if (currentDevice()?.id === devId) {
        fState.history = evs;
        fState.envTransitions = Array.isArray(transResp?.transitions) ? transResp.transitions : [];
      }
    } catch {
      fState.historyByDevice[devId] = fState.historyByDevice[devId] || [];
      if (currentDevice()?.id === devId) {
        fState.history = [];
        fState.envTransitions = [];
      }
    }
  }

  async function prefetchTriageDeviceData(dev) {
    if (!dev || !dev.id) return;
    const tasks = [];
    if (!fState.appsByDevice[dev.id]) {
      tasks.push(loadDeviceApps(dev));
    }
    if (!fState.historyByDevice[dev.id]) {
      tasks.push(loadDeviceHistory(dev.id));
    }
    if (!tasks.length) return;
    await Promise.all(tasks);
    if (fState.opened && fState.surface === "devices" && !fState.drillDeviceId) {
      render();
    }
  }

  async function loadDeviceScreenshots(devId) {
    if (!devId) return;
    try {
      const resp = await api(`farm/devices/${encodeURIComponent(devId)}/screenshots`);
      const list = Array.isArray(resp) ? resp : (Array.isArray(resp?.screenshots) ? resp.screenshots : []);
      fState.screenshotsByDevice[devId] = list;
    } catch {
      fState.screenshotsByDevice[devId] = fState.screenshotsByDevice[devId] || [];
    }
  }

  async function loadHosts({ preserveMessage = false } = {}) {
    try {
      const resp = await api("farm/hosts");
      fState.hosts = Array.isArray(resp) ? resp : (Array.isArray(resp?.hosts) ? resp.hosts : []);
      if (!fState.selectedReadinessHostId) {
        const qualifiedOrLocal = fState.hosts.find((h) => h.qualification && Object.keys(h.qualification).length > 0)
          || fState.hosts.find((h) => h.id === "local");
        if (qualifiedOrLocal?.id) fState.selectedReadinessHostId = qualifiedOrLocal.id;
      }
      if (!preserveMessage) {
        fState.hostsMessage = "";
        fState.hostsMessageTone = "warn";
      }
    } catch (err) {
      fState.hosts = [];
      fState.hostsMessageTone = err.status === 404 || err.status === 501 ? "warn" : "bad";
      fState.hostsMessage = err.status === 404 || err.status === 501
        ? "Host registry endpoint is not enabled in this build yet."
        : (err.message || "Could not load host nodes.");
    }
  }

  async function loadAvds({ force = false } = {}) {
    if (fState.avdLoadPromise) return fState.avdLoadPromise;
    if (!force && fState.avdsLoadedAt && Date.now() - fState.avdsLoadedAt < REFRESH_COOLDOWN_MS) {
      return;
    }
    fState.avdLoading = true;
    fState.avdLoadPromise = (async () => {
      try {
        const [sdkResp, listResp] = await Promise.all([
          api("farm/avds/sdk"),
          api("farm/avds"),
        ]);
        fState.avdAvailable = true;
        fState.avdMessage = "";
        fState.avdSdk = sdkResp || null;
        fState.avds = Array.isArray(listResp) ? listResp : (Array.isArray(listResp?.avds) ? listResp.avds : []);
        fState.avdsLoadedAt = Date.now();
      } catch (err) {
        if (err.status === 501) {
          fState.avdAvailable = false;
          fState.avdMessage = err.message || "Virtual phone management is not enabled in this build.";
          fState.avdSdk = null;
          fState.avds = [];
        } else {
          fState.avdAvailable = true;
          fState.avdMessage = err.message || "Could not load virtual phones.";
        }
      } finally {
        fState.avdLoading = false;
        fState.avdLoadPromise = null;
      }
    })();
    return fState.avdLoadPromise;
  }

  async function loadDrillData(dev) {
    if (!dev) return;
    await Promise.all([
      loadDeviceProfile(dev.id),
      loadDeviceApps(dev),
      loadDeviceAccounts(dev.id),
      loadDeviceSnapshots(dev.id),
      loadDeviceHistory(dev.id),
    ]);
    render();
  }

  async function loadActiveViewData() {
    if (fState.surface !== "live-ops") {
      stopLiveRunPolling();
    }
    if (fState.surface === "virtual") {
      await loadAvds();
      render();
      return;
    }
    if (fState.surface === "live-ops") {
      const tasks = [pollLiveCanvasRun({ renderAfter: false })];
      if (fState.liveSubTab === "appium") {
        tasks.push((async () => {
          try {
            const [leaseResp, appiumResp] = await Promise.all([
              api("farm/leases?status=active"),
              api("farm/appium/status?probe=1"),
            ]);
            fState.leases = Array.isArray(leaseResp?.leases) ? leaseResp.leases : [];
            fState.appium = appiumResp || fState.appium;
          } catch (err) {
            fState.error = err.message || "Could not refresh Appium status.";
          }
        })());
      } else if (fState.liveSubTab === "hosts") {
        tasks.push(loadHosts());
      } else if (fState.selectedDeviceId) {
        tasks.push(loadDeviceScreenshots(fState.selectedDeviceId));
      }
      await Promise.all(tasks);
      render();
      scheduleLiveRunPollingIfNeeded();
      return;
    }
    if (fState.drillDeviceId) {
      const dev = currentDevice();
      if (dev) await loadDrillData(dev);
    } else if (fState.surface === "devices") {
      const dev = currentDevice();
      if (dev) void prefetchTriageDeviceData(dev);
    }
  }

  function openDrillIn(deviceId, section = "overview") {
    const dev = fState.devices.find((d) => d.id === deviceId);
    if (!dev) return;
    fState.surface = "devices";
    fState.registerOpen = false;
    fState.triageEditingAlias = false;
    fState.selectedDeviceId = deviceId;
    fState.drillDeviceId = deviceId;
    fState.drillSection = DRILL_SECTIONS.some((s) => s.id === section) ? section : "overview";
    fState.selectedProfileId = dev.prep_profile_id || fState.profiles[0]?.id || "";
    fState.deviceProfile = null;
    fState.profileReport = fState.profileReportsByDevice[deviceId] || null;
    fState.appsReport = fState.appsByDevice[deviceId] || null;
    fState.accounts = [];
    fState.history = fState.historyByDevice[deviceId] || [];
    fState.snapshots = [];
    fState.envTransitions = [];
    fState.apkInstallOpen = false;
    fState.editingAccountId = "";
    fState.accountCustomApp = false;
    render();
    void loadDrillData(dev);
  }

  function renderStatusLine() {
    if (fState.refreshing) return "Scanning connected phones…";
    const activePool = fState.devices.filter((d) => !d.archived);
    if (fState.devices.length) {
      const connCount = activePool.filter(isDeviceConnected).length;
      return `${connCount} connected`;
    }
    const s = fState.summary;
    if (!s) return "Loading inventory…";
    const readyCount = Number(s.ready ?? 0);
    return `${readyCount} connected`;
  }

  function renderStatusLineTitle() {
    const s = fState.summary;
    if (!s) return "Device Manager inventory status";
    const parts = [
      `${s.total} device${s.total === 1 ? "" : "s"}`,
      `${s.ready} ready`,
    ];
    const qCount = Number(s.quarantined ?? s.operational_states?.quarantined ?? 0);
    const mCount = Number(s.maintenance ?? s.operational_states?.maintenance ?? 0);
    if (s.active_leases > 0) parts.push(`${s.active_leases} reserved`);
    if (qCount > 0) parts.push(`${qCount} quarantined`);
    if (mCount > 0) parts.push(`${mCount} maintenance`);
    if (s.archived > 0) parts.push(`${s.archived} archived`);
    return parts.join(" · ");
  }

  function renderTopBar() {
    const surfaceTabs = SURFACES.map((s) => `
      <button type="button" class="fm-surface-tab" role="tab" data-fm-surface="${s.id}" aria-selected="${fState.surface === s.id}">${esc(s.label)}</button>
    `).join("");
    const showViewToggle = fState.surface === "devices" && !fState.drillDeviceId && fState.benchView === "devices";
    return `
      <div class="fm-topbar">
        <div class="fm-surface-nav" role="tablist" aria-label="Device Manager surfaces">${surfaceTabs}</div>
        <div class="fm-toolbar-actions">
          ${fState.refreshing ? `<span class="fm-scan-status" role="status">Scanning connected phones…</span>` : ""}
          ${showViewToggle ? `
            <div class="fm-seg" role="group" aria-label="Device layout">
              <button type="button" class="fm-seg-btn" data-fm-view-mode="grid" aria-pressed="${fState.viewMode === "grid"}">Grid</button>
              <button type="button" class="fm-seg-btn" data-fm-view-mode="list" aria-pressed="${fState.viewMode === "list"}">List</button>
            </div>` : ""}
          <button type="button" class="fm-btn" data-fm-refresh${fState.refreshing ? " disabled" : ""}>${fState.refreshing ? "Scanning…" : "Refresh"}</button>
          <button type="button" class="fm-btn fm-btn-primary" data-fm-open-register>+ Register device</button>
        </div>
      </div>`;
  }

  function renderFilterBar() {
    if (fState.surface !== "devices" || fState.drillDeviceId) return "";
    const kindBtns = KIND_FILTERS.map((k) => `
      <button type="button" class="fm-seg-btn" data-fm-kind="${k.id}" title="${esc(k.title)}" aria-pressed="${fState.kindFilter === k.id}">${esc(k.label)}</button>
    `).join("");
    const opCounts = operationalStateCounts();
    const opBtns = OPERATIONAL_STATE_FILTERS.map((op) => `
      <button type="button" class="fm-seg-btn fm-op-btn-${op.id}" data-fm-op-filter="${op.id}" title="${esc(op.title)}" aria-pressed="${fState.opStateFilter === op.id}">${esc(op.label)}<span class="fm-seg-count">${esc(opCounts[op.id] ?? 0)}</span></button>
    `).join("");
    return `
      <div class="fm-filterbar">
        <div class="fm-filterbar-left">
          <div class="fm-seg" role="group" aria-label="Device type filter">${kindBtns}</div>
          <div class="fm-seg" role="group" aria-label="Operational state filter">${opBtns}</div>
          <span class="fm-search-wrap">
            ${SVG_ICONS.search}
            <input id="fm-search" class="fm-search" type="search" placeholder="Search devices..." value="${esc(fState.search)}" aria-label="Search devices">
          </span>
          <label class="fm-toggle-label">
            <input type="checkbox" id="fm-show-archived"${fState.showArchived ? " checked" : ""}>
            <span>Show archived</span>
          </label>
        </div>
        <div class="fm-filterbar-right">
          <span class="fm-status-line" title="${esc(renderStatusLineTitle())}">${esc(renderStatusLine())}</span>
        </div>
      </div>`;
  }

  function renderRegisterFieldsHtml(prefill = null, isPrefilled = false) {
    const serialVal = String(prefill?.serial || "");
    const makeVal = String(prefill?.manufacturer || "");
    const modelVal = String(prefill?.model || "");
    const osVal = String(prefill?.android_version || prefill?.profile?.os_version || "");
    const tzVal = String(prefill?.timezone || "Europe/London").trim() || "Europe/London";
    const localeVal = String(prefill?.locale || "en-GB").trim() || "en-GB";
    const envKindRaw = String(prefill?.environment_kind || "").toLowerCase();
    const envKind = envKindRaw === "virtual" ? "virtual" : "physical";
    const platVal = resolvePlatform(prefill) === "ios" ? "ios" : "android";
    const isSyntheticEnv = isPrefilled && envKindRaw === "synthetic";
    const existingId = isPrefilled ? String(prefill?.id || "").trim() : "";
    const friendlyVal = isPrefilled ? String(prefill?.friendly_name || "") : "";
    const notesVal = isPrefilled ? String(prefill?.notes || "") : "";
    const rawAvail = String(prefill?.availability || "offline").toLowerCase();
    const preserveStatus = Boolean(existingId && !["offline", "ready", "needs_prep"].includes(rawAvail));
    const preservedStatusLabel = rawAvail
      ? rawAvail.charAt(0).toUpperCase() + rawAvail.slice(1).replace(/_/g, " ")
      : "Not set";
    const availVal = ["offline", "ready", "needs_prep"].includes(rawAvail) ? rawAvail : "offline";
    const suggestedName = [makeVal, modelVal].filter(Boolean).join(" ") || friendlyVal || serialVal || "Lab Pixel 8";
    const optionalTag = ` <span class="fm-muted">(optional)</span>`;
    return `
      ${existingId ? `<input type="hidden" name="existing_device_id" value="${esc(existingId)}">` : ""}
      <div class="fm-form-grid-3">
        <label class="fm-field"><span>${isPrefilled ? "Friendly name" : "Device name"}${optionalTag}</span>
          <input name="friendly_name" class="fm-input" maxlength="100" value="${esc(friendlyVal)}" placeholder="${esc(suggestedName)}">
        </label>
        <label class="fm-field">Device type
          ${isSyntheticEnv
            ? `<select name="environment_kind" class="fm-select" disabled><option value="synthetic" selected>Synthetic fixture</option></select>`
            : `<select name="environment_kind" class="fm-select">
                <option value="physical"${envKind === "physical" ? " selected" : ""}>Physical</option>
                <option value="virtual"${envKind === "virtual" ? " selected" : ""}>Virtual</option>
              </select>`}
        </label>
        <label class="fm-field">Platform
          <select name="platform" class="fm-select">
            <option value="android"${platVal !== "ios" ? " selected" : ""}>Android</option>
            <option value="ios"${platVal === "ios" ? " selected" : ""}>iOS</option>
          </select>
        </label>
        <label class="fm-field"><span>Hardware serial / endpoint${optionalTag}</span>
          <input name="serial" class="fm-input fm-mono" maxlength="120" value="${esc(serialVal)}" placeholder="R5CR123456 or emulator-5554">
        </label>
        <label class="fm-field"><span>Make${optionalTag}</span>
          <input name="manufacturer" class="fm-input" maxlength="80" value="${esc(makeVal)}" placeholder="Google">
        </label>
        <label class="fm-field"><span>Model${optionalTag}</span>
          <input name="model" class="fm-input" maxlength="120" value="${esc(modelVal)}" placeholder="Pixel 8">
        </label>
        <label class="fm-field"><span>OS version${optionalTag}</span>
          <input name="android_version" class="fm-input" maxlength="40" value="${esc(osVal)}" placeholder="15">
        </label>
        <label class="fm-field">Status
          ${preserveStatus
            ? `<select name="availability" class="fm-select" disabled><option value="${esc(rawAvail)}" selected>${esc(preservedStatusLabel)}</option></select>`
            : `<select name="availability" class="fm-select">
                <option value="offline"${availVal === "offline" ? " selected" : ""}>Offline</option>
                <option value="ready"${availVal === "ready" ? " selected" : ""}>Ready</option>
                <option value="needs_prep"${availVal === "needs_prep" ? " selected" : ""}>Needs prep</option>
              </select>`}
        </label>
        <label class="fm-field"><span>Timezone${optionalTag}</span>
          <select name="timezone" class="fm-select">${timezoneOptionsHtml(tzVal)}</select>
        </label>
        <label class="fm-field"><span>Locale${optionalTag}</span>
          <input name="locale" class="fm-input" maxlength="40" value="${esc(localeVal)}" placeholder="en-GB">
        </label>
        <label class="fm-field fm-field-wide"><span>Notes${optionalTag}</span>
          <input name="notes" class="fm-input" maxlength="1200" value="${esc(notesVal)}" placeholder="Lab notes">
        </label>
      </div>
      <div class="fm-form-actions">
        ${isPrefilled ? `<button type="button" class="fm-btn" data-fm-clear-discovered>Clear selection</button>` : ""}
        <button type="button" class="fm-btn" data-fm-close-register>Cancel</button>
        <button type="submit" class="fm-btn fm-btn-primary"${fState.registerSubmitting ? " disabled" : ""}>${fState.registerSubmitting ? "Saving…" : (existingId ? "Save phone details" : "Save device")}</button>
      </div>`;
  }

  function renderRegisterDrawer() {
    if (!fState.registerOpen) return "";
    const discovery = fState.registerDiscovery;
    const discoveredDevices = Array.isArray(discovery?.devices) ? discovery.devices : [];
    const selectedId = String(discovery?.selectedId || "");
    const selectedPhone = selectedId
      ? discoveredDevices.find((d) => String(d.id || d.serial || "") === selectedId) || null
      : null;

    const hostIsMac = state.config?.host_platform === "darwin";
    let discoveryStatusHtml = "";
    if (fState.registerDiscovering) {
      discoveryStatusHtml = `
        <div class="fm-banner fm-banner-inline" role="status" aria-live="polite">
          <span class="fm-muted">${hostIsMac ? "Checking connected Android phones via ADB and iPhones via Xcode…" : "Checking connected Android phones via ADB…"}</span>
        </div>`;
    } else if (fState.registerDiscoveryError) {
      discoveryStatusHtml = `
        <div class="fm-banner fm-banner-inline is-warn" role="status" aria-live="polite">
          <span>Could not scan connected phones: ${esc(fState.registerDiscoveryError)} You can still register a phone manually below.</span>
        </div>`;
    } else if (discovery) {
      const warningBanners = (discovery.warnings || []).map((w) => `
        <div class="fm-banner fm-banner-inline is-warn" role="status" aria-live="polite">
          <span>${esc(w)}</span>
        </div>`).join("");
      if (!discoveredDevices.length) {
        const emptyText = discovery.previewMode
          ? "Device scanning is unavailable in demonstration mode. Use manual offline registration below."
          : (hostIsMac
              ? "No connected phones were found. Check USB or wireless connections (and Trust This Computer on iPhone) and scan again, or register a phone manually below."
              : "No connected Android phones were found. Check USB or wireless debugging and scan again, or register a phone manually below.");
        discoveryStatusHtml = `${warningBanners}
          <div class="fm-banner fm-banner-inline" role="status" aria-live="polite">
            <span class="fm-muted">${esc(emptyText)}</span>
          </div>`;
      } else {
        const rowsHtml = discoveredDevices.map((d) => {
          const key = String(d.id || d.serial || "");
          const isSelected = Boolean(selectedPhone && key === selectedId);
          const isIos = String(d.profile?.platform || "android").toLowerCase() === "ios";
          const title = d.friendly_name || [d.manufacturer, d.model].filter(Boolean).join(" ") || d.serial || (isIos ? "iPhone" : "Android phone");
          const osText = isIos ? (d.profile?.os_version || d.os_version || "") : (d.android_version || d.profile?.os_version || "");
          const metaParts = [
            d.serial ? `${isIos ? "UDID" : "Serial"} ${d.serial}` : "",
            [d.manufacturer, d.model].filter(Boolean).join(" "),
            osText ? `${isIos ? "iOS" : "Android"} ${osText}` : (isIos ? "iOS" : ""),
            d.environment_kind === "virtual" ? "Virtual" : "Physical",
          ].filter(Boolean);
          return `
            <div class="fm-check-row">
              <div class="fm-dev-primary">
                <span class="fm-check-label">${esc(title)}</span>
                <span class="fm-check-detail">${esc(metaParts.join(" · "))}</span>
              </div>
              <div class="fm-inline-row" style="gap:6px;">
                ${availabilityPillHtml(d.availability, esc)}
                <button type="button" class="fm-btn fm-btn-xs${isSelected ? " fm-btn-primary" : ""}" data-fm-select-discovered="${esc(key)}" aria-pressed="${isSelected}">${isSelected ? "Selected" : "Select"}</button>
              </div>
            </div>`;
        }).join("");
        discoveryStatusHtml = `${warningBanners}
          <div class="fm-list-stack" role="region" aria-label="Connected Android phones">
            <span class="fm-muted" style="font-size:12px;">Select a connected phone to prefill its details below.</span>
            ${rowsHtml}
          </div>`;
      }
    }

    const selectedLabel = selectedPhone
      ? (selectedPhone.friendly_name || [selectedPhone.manufacturer, selectedPhone.model].filter(Boolean).join(" ") || selectedPhone.serial || "selected phone")
      : "";

    const bodyHtml = selectedPhone
      ? `
        <div class="fm-banner fm-banner-inline" role="status" aria-live="polite">
          <span>Selected <strong>${esc(selectedLabel)}</strong>. Confirm the detected details and add an optional friendly name or notes.</span>
        </div>
        ${renderRegisterFieldsHtml(selectedPhone, true)}`
      : `
        <details class="fm-details fm-details-boxed">
          <summary>Step 2: Register manually for offline phones</summary>
          <div class="fm-details-body">
            <p class="fm-muted" style="font-size:12px;">Use this fallback when a phone is offline or cannot be discovered over ADB.</p>
            ${renderRegisterFieldsHtml(null, false)}
          </div>
        </details>`;

    return `
      <div class="fm-modal-backdrop" data-fm-close-register-backdrop>
        <form id="fm-register-form" class="fm-modal is-wide" role="dialog" aria-modal="true" aria-labelledby="fm-register-title" autocomplete="off">
          <div class="fm-modal-head">
            <h2 id="fm-register-title">Register device</h2>
            <button type="button" class="fm-modal-close" data-fm-close-register aria-label="Close">×</button>
          </div>
          <div class="fm-modal-body">
            <div class="fm-list-stack">
              <div class="fm-inline-between">
                <div>
                  <strong>Step 1: Find connected phones</strong>
                  <div class="fm-muted" style="font-size:12px;">${hostIsMac ? "Scan connected phones (ADB on Android; Xcode on macOS for iPhone) to prefill identifiers, make, model, and OS version." : "Scan connected Android phones over ADB to prefill serial, make, model, OS version, timezone, and locale."}</div>
                </div>
                <button type="button" class="fm-btn fm-btn-primary" data-fm-discover-phones${fState.registerDiscovering ? " disabled" : ""}>${fState.registerDiscovering ? "Scanning connected phones…" : "Find connected phones"}</button>
              </div>
              ${discoveryStatusHtml}
            </div>
            ${bodyHtml}
          </div>
        </form>
      </div>`;
  }

  function renderBulkBar(rows) {
    if (!fState.selectedDeviceIds.size) return "";
    const selectedSet = fState.selectedDeviceIds;
    const selectedDevices = fState.devices.filter((d) => selectedSet.has(d.id));
    const eligibleAvds = selectedDevices
      .filter((d) => {
        const avdName = d.details?.avd_name || d.avd_name || "";
        return avdName && !isProtectedAvd(d) && !isProtectedAvdName(avdName)
          && (d.availability === "ready" || d.availability === "running" || d.availability === "busy" || d.running || fState.avds.some((a) => (typeof a === "string" ? a : a.name) === avdName && (a.running || a.state === "running")));
      })
      .map((d) => String(d.details?.avd_name || d.avd_name));
    const uniqueAvds = [...new Set(eligibleAvds)];
    const activeLeases = fState.leases.filter((l) => l.status === "active" && selectedSet.has(l.device_id));
    const stopDisabledReason = !uniqueAvds.length ? "No non-protected running virtual phones in selection." : "";
    const leaseDisabledReason = !activeLeases.length ? "No active reservations on selected devices." : "";

    if (fState.bulkConfirm === "stop_avds") {
      return `
        <div class="fm-bulk-bar" role="region" aria-label="Confirm stopping selected virtual phones">
          <span><strong>Stop ${uniqueAvds.length} disposable virtual phone${uniqueAvds.length === 1 ? "" : "s"}?</strong> Protected baselines are skipped.</span>
          <div class="fm-bulk-actions">
            <button type="button" class="fm-btn fm-btn-xs fm-btn-danger" data-fm-bulk-confirm-exec="stop_avds"${fState.bulkBusy || !uniqueAvds.length ? " disabled" : ""}>${fState.bulkBusy ? "Stopping…" : "Confirm"}</button>
            <button type="button" class="fm-btn fm-btn-xs" data-fm-bulk-confirm-cancel${fState.bulkBusy ? " disabled" : ""}>Cancel</button>
          </div>
        </div>`;
    }
    if (fState.bulkConfirm === "release_leases") {
      return `
        <div class="fm-bulk-bar" role="region" aria-label="Confirm releasing selected reservations">
          <span><strong>Release ${activeLeases.length} active reservation${activeLeases.length === 1 ? "" : "s"}?</strong></span>
          <div class="fm-bulk-actions">
            <button type="button" class="fm-btn fm-btn-xs fm-btn-danger" data-fm-bulk-confirm-exec="release_leases"${fState.bulkBusy || !activeLeases.length ? " disabled" : ""}>${fState.bulkBusy ? "Releasing…" : "Confirm"}</button>
            <button type="button" class="fm-btn fm-btn-xs" data-fm-bulk-confirm-cancel${fState.bulkBusy ? " disabled" : ""}>Cancel</button>
          </div>
        </div>`;
    }
    return `
      <div class="fm-bulk-bar" role="region" aria-label="Bulk device actions">
        <span><strong>${selectedSet.size} selected</strong>${stopDisabledReason && leaseDisabledReason ? ` <span id="fm-bulk-reason" class="fm-muted">— ${esc(stopDisabledReason)} ${esc(leaseDisabledReason)}</span>` : ""}</span>
        <div class="fm-bulk-actions">
          <button type="button" class="fm-btn fm-btn-xs fm-btn-danger" data-fm-bulk-ask="stop_avds"${uniqueAvds.length ? "" : ' disabled aria-describedby="fm-bulk-stop-reason"'}>Stop selected AVDs (${uniqueAvds.length})</button>
          ${!uniqueAvds.length && !leaseDisabledReason ? `<span id="fm-bulk-stop-reason" class="fm-muted" style="font-size:11px;">${esc(stopDisabledReason)}</span>` : ""}
          <button type="button" class="fm-btn fm-btn-xs fm-btn-danger" data-fm-bulk-ask="release_leases"${activeLeases.length ? "" : ' disabled aria-describedby="fm-bulk-lease-reason"'}>Release selected reservations (${activeLeases.length})</button>
          ${!activeLeases.length && !stopDisabledReason ? `<span id="fm-bulk-lease-reason" class="fm-muted" style="font-size:11px;">${esc(leaseDisabledReason)}</span>` : ""}
          <button type="button" class="fm-btn fm-btn-xs" data-fm-bulk-clear>Clear selection</button>
        </div>
      </div>`;
  }

  function resolveDeviceAppiumInfo(dev) {
    if (!dev) return { port: null, status: "neutral", label: "Not assigned", shortPort: "—" };
    const lease = fState.leases.find((l) => l.device_id === dev.id && String(l.status || "active").toLowerCase() === "active");
    const ports = Array.isArray(fState.appium?.ports) ? fState.appium.ports : [];
    const matchedPortObj = ports.find((p) => p.device_id === dev.id) ||
      ports.find((p) => (dev.appium_port && Number(p.port) === Number(dev.appium_port)) || (lease?.appium_port && Number(p.port) === Number(lease.appium_port))) ||
      null;
    const portNum = dev.appium_port ?? lease?.appium_port ?? matchedPortObj?.port ?? null;
    if (portNum !== null && portNum !== undefined && String(portNum).trim() !== "") {
      if (matchedPortObj) {
        if (matchedPortObj.ready || matchedPortObj.reachable) {
          return { port: portNum, status: "pass", label: `Port ${portNum} (running)`, shortPort: String(portNum) };
        }
        return { port: portNum, status: "warn", label: `Port ${portNum} (not responding)`, shortPort: String(portNum) };
      }
      if (fState.appium?.any_reachable) {
        return { port: portNum, status: "pass", label: `Port ${portNum} (running)`, shortPort: String(portNum) };
      }
      return { port: portNum, status: "neutral", label: `Port ${portNum}`, shortPort: String(portNum) };
    }
    if (isDeviceConnected(dev) && fState.appium?.any_reachable) {
      const readyPort = ports.find((p) => p.ready || p.reachable);
      if (readyPort?.port) {
        return { port: readyPort.port, status: "pass", label: `Port ${readyPort.port} (running)`, shortPort: String(readyPort.port) };
      }
      return { port: null, status: "pass", label: "Appium reachable", shortPort: "Auto" };
    }
    return { port: null, status: "neutral", label: "Not checked", shortPort: "Not assigned" };
  }

  function resolveCapabilityCells(dev) {
    const connected = isDeviceConnected(dev);
    const transport = resolveDeviceTransport(dev);
    const opState = resolveOperationalState(dev);
    const avail = String(dev.availability || "offline").toLowerCase();

    // 1. Connection / USB
    let connCell;
    if (dev.archived) {
      connCell = { status: "neutral", text: "Archived" };
    } else if (connected && opState === "available") {
      connCell = { status: "pass", text: transport ? `Connected (${transport})` : "Connected" };
    } else if (opState === "quarantined" || opState === "maintenance" || avail === "needs_prep" || avail === "awaiting_reconciliation" || avail === "fenced") {
      connCell = { status: "warn", text: "Check required" };
    } else {
      connCell = { status: "neutral", text: "Offline" };
    }

    // 2. Appium
    const appiumInfo = resolveDeviceAppiumInfo(dev);
    const appiumCell = { status: appiumInfo.status, text: appiumInfo.label };

    // 3. Apps / Readiness
    const appsCached = fState.appsByDevice[dev.id]?.apps || null;
    const rawPkgs = Array.isArray(dev.packages) ? dev.packages : [];
    let appsCell;
    if (appsCached && appsCached.length) {
      const drifted = appsCached.filter((a) => a.classification === "version_difference" || a.classification === "known_incompatible");
      const prepReq = appsCached.filter((a) => a.classification === "preparation_required");
      if (drifted.length) {
        appsCell = { status: "warn", text: `${drifted.length} version drift` };
      } else if (prepReq.length) {
        appsCell = { status: "warn", text: "Check required" };
      } else {
        const installed = appsCached.filter((a) => a.installed_version);
        if (installed.length === 1) {
          appsCell = { status: "pass", text: `${installed[0].name} (${installed[0].installed_version})` };
        } else if (installed.length > 1) {
          appsCell = { status: "pass", text: `${installed.length} apps verified` };
        } else {
          appsCell = { status: "neutral", text: "Not checked" };
        }
      }
    } else if (rawPkgs.length) {
      if (rawPkgs.length === 1) {
        const p0 = rawPkgs[0];
        const nm = p0.app_name || p0.name || p0.package || p0.package_name || "1 app";
        const ver = p0.app_version || p0.version || p0.installed_version || "";
        appsCell = { status: "pass", text: ver ? `${nm} (${ver})` : `${nm} installed` };
      } else {
        appsCell = { status: "pass", text: `${rawPkgs.length} apps installed` };
      }
    } else {
      appsCell = { status: "neutral", text: "Not checked" };
    }

    // 4. Notifications / Permissions (strictly from real readiness checks / telemetry)
    const report = fState.profileReportsByDevice[dev.id] || null;
    const clockOff = dev.clock_offset_ms !== null && dev.clock_offset_ms !== undefined ? Math.abs(Number(dev.clock_offset_ms)) : null;
    const notifDetail = String(dev.details?.notifications_status || dev.details?.permissions_status || "").trim().toLowerCase();
    let notifCell;
    if (opState === "quarantined" || opState === "maintenance" || avail === "needs_prep" || avail === "awaiting_reconciliation") {
      notifCell = { status: "warn", text: "Check required" };
    } else if (report) {
      const failedChecks = (report.checks || []).filter((c) => c.status === "fail" || c.status === "warn");
      if (report.ready && !failedChecks.length) {
        notifCell = { status: "pass", text: "Working" };
      } else {
        notifCell = { status: "warn", text: "Check required" };
      }
    } else if (notifDetail === "check_required" || notifDetail === "failed" || notifDetail === "warn") {
      notifCell = { status: "warn", text: "Check required" };
    } else if (notifDetail === "working" || notifDetail === "ok" || notifDetail === "pass") {
      notifCell = { status: "pass", text: "Working" };
    } else if (clockOff !== null && Number.isFinite(clockOff) && clockOff > 5000) {
      notifCell = { status: "warn", text: "Check required" };
    } else {
      notifCell = { status: "neutral", text: "Not checked" };
    }

    return { connCell, appiumCell, appsCell, notifCell };
  }

  function renderCapCellHtml(cell) {
    if (cell.status === "pass") {
      return `<span class="fm-cap-cell is-pass">${SVG_ICONS.checkCircle}<span>${esc(cell.text)}</span></span>`;
    }
    if (cell.status === "warn") {
      return `<span class="fm-cap-cell is-warn">${SVG_ICONS.warnTriangle}<span>${esc(cell.text)}</span></span>`;
    }
    return `<span class="fm-cap-cell is-neutral"><span>—</span><span>${esc(cell.text)}</span></span>`;
  }

  function renderTopologyBusSvg(count) {
    if (count <= 1) {
      return `
        <svg class="fm-topo-bus-svg" viewBox="0 0 1000 30" preserveAspectRatio="none" aria-hidden="true">
          <path d="M 500 0 L 500 30" fill="none" stroke="currentColor" stroke-width="1.8" vector-effect="non-scaling-stroke"/>
        </svg>`;
    }
    const centers = [];
    for (let i = 0; i < count; i += 1) {
      centers.push(((i + 0.5) / count) * 1000);
    }
    const firstX = centers[0];
    const lastX = centers[centers.length - 1];
    const drops = centers.map((x) => `<path d="M ${x.toFixed(1)} 16 L ${x.toFixed(1)} 30" fill="none" stroke="currentColor" stroke-width="1.8" vector-effect="non-scaling-stroke"/>`).join("");
    return `
      <svg class="fm-topo-bus-svg" viewBox="0 0 1000 30" preserveAspectRatio="none" aria-hidden="true">
        <path d="M 500 0 L 500 16" fill="none" stroke="currentColor" stroke-width="1.8" vector-effect="non-scaling-stroke"/>
        <path d="M ${firstX.toFixed(1)} 16 L ${lastX.toFixed(1)} 16" fill="none" stroke="currentColor" stroke-width="1.8" vector-effect="non-scaling-stroke"/>
        ${drops}
      </svg>`;
  }

  function renderBenchTopology(rows, selectedDev) {
    const topoDevices = rows.slice(0, 6);
    const count = topoDevices.length;
    const localHost = (fState.hosts || []).find((h) => h.id === "local" || h.is_local);
    const hostTitle = localHost?.name || "Bench 01";
    const hostSub = localHost?.platform ? `Workstation · ${localHost.platform}` : "Workstation";

    let usbSeq = 0;
    const colsHtml = topoDevices.map((d, idx) => {
      const isSelected = Boolean(selectedDev && d.id === selectedDev.id);
      const transport = resolveDeviceTransport(d);
      let transportBadge = transport || "Unlinked";
      if (transport === "USB") {
        usbSeq += 1;
        transportBadge = `USB ${usbSeq}`;
      }
      const connected = isDeviceConnected(d);
      const opState = resolveOperationalState(d);
      const avail = String(d.availability || "offline").toLowerCase();
      let statusCls = "is-offline";
      let statusTxt = "Offline";
      if (d.archived) {
        statusCls = "is-offline";
        statusTxt = "Archived";
      } else if (opState === "quarantined") {
        statusCls = "is-bad";
        statusTxt = "Quarantined";
      } else if (opState === "maintenance") {
        statusCls = "is-warn";
        statusTxt = "Maintenance";
      } else if (connected) {
        statusCls = "is-connected";
        statusTxt = "Connected";
      } else if (avail === "needs_prep" || avail === "awaiting_reconciliation") {
        statusCls = "is-warn";
        statusTxt = "Needs prep";
      }
      const kind = resolveDeviceKind(d);
      const screenTone = isSelected
        ? "is-selected-tone"
        : (kind === "virtual" ? "is-virtual" : "is-physical");
      const slotLetter = idx < 26 ? String.fromCharCode(65 + idx) : String(idx + 1);
      const screenLabel = d.canvas_role || `Phone ${slotLetter}`;
      const osLine = resolveDeviceOsLine(d);
      const opCardCls = opState === "quarantined" ? " is-quarantined" : opState === "maintenance" ? " is-maintenance" : "";
      return `
        <div class="fm-topo-col">
          <span class="fm-topo-transport-pill">${esc(transportBadge)}</span>
          ${SVG_ICONS.dropArrow}
          <button type="button" class="fm-topo-card${isSelected ? " is-selected" : ""}${d.archived ? " is-archived" : ""}${opCardCls}" data-fm-select-bench="${esc(d.id)}" aria-pressed="${isSelected}">
            <span class="fm-topo-phone" aria-hidden="true">
              <span class="fm-topo-phone-screen ${screenTone}">
                <span class="fm-topo-phone-notch"></span>
                <span class="fm-topo-phone-badge">${esc(screenLabel)}</span>
                <span class="fm-topo-phone-os">${esc(platformLabel(d))}</span>
                ${SVG_ICONS.lock}
              </span>
            </span>
            <span class="fm-topo-card-copy">
              <span class="fm-topo-card-alias">${esc(d.friendly_name || d.model || d.id)}</span>
              <span class="fm-topo-card-os">${esc(osLine)}</span>
              <span class="fm-topo-card-pills">
                <span class="fm-status-dot-pill ${statusCls}"><span class="fm-status-dot" aria-hidden="true"></span>${esc(statusTxt)}</span>
              </span>
            </span>
          </button>
        </div>`;
    }).join("");

    const minTreeW = count > 3 ? `${count * 224}px` : "100%";
    const gridStyle = `grid-template-columns:repeat(${count}, minmax(0, 1fr));`;

    return `
      <div class="fm-topo-section" aria-label="Bench topology">
        <div class="fm-topo-scroll">
          <div class="fm-topo-tree" style="min-width:${minTreeW};">
            <div class="fm-topo-host-node">
              ${SVG_ICONS.laptop}
              <div class="fm-topo-host-copy">
                <span class="fm-topo-host-name">${esc(hostTitle)}</span>
                <span class="fm-topo-host-sub">${esc(hostSub)}</span>
              </div>
            </div>
            <div class="fm-topo-bus-wrap">${renderTopologyBusSvg(count)}</div>
            <div class="fm-topo-grid" style="${gridStyle}">${colsHtml}</div>
          </div>
        </div>
        ${rows.length > 6 ? `<p class="fm-muted" style="margin-top:6px;">Showing first 6 of ${esc(rows.length)} devices in topology. Switch to <strong>Devices</strong> for the full list.</p>` : ""}
      </div>`;
  }

  function renderCapabilityMatrix(rows, selectedDev) {
    const matrixDevs = rows.slice(0, 6);
    if (!matrixDevs.length) return "";
    const cellsByDev = matrixDevs.map((d) => ({ dev: d, cells: resolveCapabilityCells(d) }));
    const colHeaders = matrixDevs.map((d, idx) => {
      const isSelected = Boolean(selectedDev && d.id === selectedDev.id);
      const slot = idx < 26 ? `${String.fromCharCode(65 + idx)} – ` : "";
      const title = `${slot}${d.friendly_name || d.model || d.id}`;
      return `
        <th class="${isSelected ? "is-selected" : ""}" scope="col">
          <button type="button" class="fm-cap-col-btn" data-fm-select-bench="${esc(d.id)}" aria-pressed="${isSelected}">
            <span class="fm-cap-col-icon">${SVG_ICONS.phone}</span>
            <span class="fm-cap-col-copy">
              <span class="fm-cap-col-title">${esc(title)}</span>
              <span class="fm-cap-col-sub">${esc(resolveDeviceOsLine(d))}</span>
            </span>
          </button>
        </th>`;
    }).join("");

    const matrixRows = [
      { key: "connCell", label: "Connection / USB", icon: SVG_ICONS.usb },
      { key: "appiumCell", label: "Appium", icon: SVG_ICONS.layers },
      { key: "appsCell", label: "Apps / Readiness", icon: SVG_ICONS.apps },
      { key: "notifCell", label: "Notifications / Permissions", icon: SVG_ICONS.bell },
    ];

    const bodyHtml = matrixRows.map((row) => `
      <tr>
        <td><span class="fm-cap-row-label">${row.icon}<span>${esc(row.label)}</span></span></td>
        ${cellsByDev.map(({ cells }) => `<td>${renderCapCellHtml(cells[row.key])}</td>`).join("")}
      </tr>`).join("");

    return `
      <div class="fm-cap-matrix-wrap" aria-label="Device capability matrix">
        <div class="fm-cap-scroll">
          <table class="fm-cap-table">
            <thead>
              <tr>
                <th class="fm-cap-corner" scope="col">Capability matrix</th>
                ${colHeaders}
              </tr>
            </thead>
            <tbody>${bodyHtml}</tbody>
          </table>
        </div>
      </div>`;
  }

  function renderTriageInspector(dev) {
    if (!dev) {
      return `
        <aside class="fm-triage-panel" aria-label="Selected device inspector">
          <div class="fm-triage-head">
            <div class="fm-triage-head-left">
              ${SVG_ICONS.phone}
              <h3 class="fm-triage-title">No device selected</h3>
            </div>
          </div>
          <div class="fm-triage-body">
            <p class="fm-muted">Select a handset from Bench connections to inspect its status and run checks.</p>
          </div>
        </aside>`;
    }

    const alias = dev.friendly_name || dev.model || dev.id;
    const plat = resolvePlatform(dev);
    const osLine = resolveDeviceOsLine(dev);
    const transport = resolveDeviceTransport(dev);
    const connected = isDeviceConnected(dev);
    const opState = resolveOperationalState(dev);
    const appiumInfo = resolveDeviceAppiumInfo(dev);
    const storageInfo = resolveDeviceStorage(dev);
    const hwSerial = dev.profile?.hardware_serial || (!looksLikeWirelessEndpoint(dev.serial) ? dev.serial : "") || "";
    const modelDisplay = [dev.manufacturer, dev.model].filter(Boolean).join(" ") || "—";
    const checksBusy = fState.triageChecksBusyId === dev.id;

    let connText = "Offline";
    let connDotCls = "is-offline";
    if (dev.archived) {
      connText = "Archived";
    } else if (connected) {
      connText = transport ? `Connected (${transport})` : "Connected";
      connDotCls = "is-connected";
    } else if (String(dev.availability || "").toLowerCase() === "needs_prep") {
      connText = "Needs prep";
      connDotCls = "is-warn";
    }

    const battPct = dev.battery_pct !== null && dev.battery_pct !== undefined && dev.battery_pct !== ""
      ? Number(dev.battery_pct)
      : NaN;
    const battValid = Number.isFinite(battPct);
    const battFillCls = battValid ? (battPct <= 12 ? " is-bad" : battPct <= 25 ? " is-warn" : "") : "";

    const triageTabs = [
      { id: "properties", label: "Properties" },
      { id: "apps", label: "Apps" },
      { id: "logs", label: "Logs" },
      { id: "actions", label: "Actions" },
    ];
    const tabsHtml = triageTabs.map((t) => `
      <button type="button" class="fm-triage-tab" role="tab" data-fm-triage-tab="${t.id}" aria-selected="${fState.triageTab === t.id}">${esc(t.label)}</button>
    `).join("");

    let bodyContent = "";
    if (fState.triageTab === "properties") {
      const aliasValHtml = fState.triageEditingAlias
        ? `<form id="fm-triage-alias-form" class="fm-triage-inline-form" autocomplete="off">
             <input name="friendly_name" class="fm-input" style="height:26px;" maxlength="100" required value="${esc(dev.friendly_name || "")}" aria-label="Edit device alias">
             <button type="submit" class="fm-btn fm-btn-xs fm-btn-primary">Save</button>
             <button type="button" class="fm-btn fm-btn-xs" data-fm-triage-cancel-alias>Cancel</button>
           </form>`
        : `<span>${esc(alias)}</span>
           <button type="button" class="fm-btn-icon" data-fm-triage-edit-alias title="Edit alias" aria-label="Edit alias">${SVG_ICONS.pencil}</button>`;

      const battHtml = battValid
        ? `<div class="fm-triage-bar-row">
             <span class="fm-triage-val-inline">${SVG_ICONS.battery}<span class="puma-num">${esc(Math.round(battPct))}%</span></span>
             <div class="fm-triage-bar-track" aria-hidden="true"><div class="fm-triage-bar-fill${battFillCls}" style="width:${esc(Math.max(0, Math.min(100, Math.round(battPct))))}%"></div></div>
           </div>`
        : `<span class="fm-muted">—</span>`;

      const storageHtml = storageInfo
        ? `<div class="fm-triage-val-stack">
             <span class="fm-triage-val-inline">${SVG_ICONS.storage}<span class="puma-num">${esc(storageInfo.text)}</span></span>
             ${storageInfo.hasBar ? `<div class="fm-triage-bar-track" aria-hidden="true"><div class="fm-triage-bar-fill${storageInfo.pct >= 90 ? " is-bad" : storageInfo.pct >= 78 ? " is-warn" : ""}" style="width:${esc(storageInfo.pct)}%"></div></div>` : ""}
           </div>`
        : `<span class="fm-muted">—</span>`;

      bodyContent = `
        <div class="fm-triage-list">
          <div class="fm-triage-row">
            <span class="fm-triage-key">Alias</span>
            <div class="fm-triage-val">${aliasValHtml}</div>
          </div>
          <div class="fm-triage-row">
            <span class="fm-triage-key">Platform</span>
            <div class="fm-triage-val">
              <span class="fm-triage-val-inline">${plat === "ios" ? SVG_ICONS.apple : SVG_ICONS.android}<span>${esc(osLine)}</span></span>
            </div>
          </div>
          <div class="fm-triage-row">
            <span class="fm-triage-key">Connection</span>
            <div class="fm-triage-val">
              <span class="fm-triage-val-inline"><span class="fm-status-dot" style="color:${connDotCls === "is-connected" ? "var(--fm-good)" : connDotCls === "is-warn" ? "var(--fm-warn-graphic)" : "var(--fm-text-muted)"};" aria-hidden="true"></span><span>${esc(connText)}</span></span>
            </div>
          </div>
          <div class="fm-triage-row">
            <span class="fm-triage-key">Battery</span>
            <div class="fm-triage-val">${battHtml}</div>
          </div>
          <div class="fm-triage-row">
            <span class="fm-triage-key">Appium port</span>
            <div class="fm-triage-val">
              <span class="fm-triage-val-inline">${SVG_ICONS.layers}<span class="puma-mono">${esc(appiumInfo.shortPort)}</span></span>
              <button type="button" class="fm-btn-icon" data-fm-triage-manage-appium title="Manage Appium ports in Live operations" aria-label="Manage Appium port">${SVG_ICONS.pencil}</button>
            </div>
          </div>
          <div class="fm-triage-row">
            <span class="fm-triage-key">Storage</span>
            <div class="fm-triage-val">${storageHtml}</div>
          </div>
        </div>

        <button type="button" class="fm-btn fm-btn-primary fm-triage-cta" data-fm-triage-run-checks="${esc(dev.id)}"${dev.archived || checksBusy ? " disabled" : ""}>
          ${SVG_ICONS.play}<span>${checksBusy ? "Running checks…" : "Run checks"}</span>
        </button>

        <section class="fm-quick-info" aria-label="Quick info">
          <h4 class="fm-quick-info-title">Quick info</h4>
          <dl class="fm-quick-info-grid">
            <div class="fm-quick-info-row"><dt>Model</dt><dd>${esc(modelDisplay)}</dd></div>
            <div class="fm-quick-info-row"><dt>Execution host</dt><dd class="puma-mono">${esc(dev.host_id && dev.host_id !== "local" ? `Remote · ${dev.host_id}` : "local")}</dd></div>
            <div class="fm-quick-info-row"><dt>${String(dev.platform || "").toLowerCase() === "ios" ? "Device ID (UDID)" : "Device ID (ADB)"}</dt><dd class="puma-mono">${esc(dev.serial || dev.id || "—")}</dd></div>
            <div class="fm-quick-info-row"><dt>Serial number</dt><dd class="puma-mono">${esc(hwSerial || "—")}</dd></div>
            <div class="fm-quick-info-row"><dt>Transport</dt><dd>${esc(transport || "—")}</dd></div>
          </dl>
        </section>`;
    } else if (fState.triageTab === "apps") {
      const apps = fState.appsByDevice[dev.id]?.apps ||
        (Array.isArray(dev.packages) ? dev.packages.map((p) => ({
          name: p.app_name || p.name || p.package || p.package_name || "App",
          installed_version: p.app_version || p.version || p.installed_version || "",
          classification: "untested",
        })) : []);
      const appListHtml = apps.length
        ? `<div class="fm-triage-mini-list">${apps.slice(0, 7).map((a) => {
            const drift = resolveDrift(a);
            return `
              <div class="fm-triage-mini-item">
                <div class="fm-dev-primary">
                  <span class="fm-dev-name" style="font-size:12px;">${esc(a.name || a.package_name || "App")}</span>
                  <span class="fm-dev-meta">${esc(a.installed_version || "Version not reported")}</span>
                </div>
                ${drift.label ? `<span class="fm-pill is-warn">${esc(drift.label)}</span>` : `<span class="fm-pill is-good">Installed</span>`}
              </div>`;
          }).join("")}</div>`
        : `<p class="fm-muted">No app inventory scanned yet for this handset.</p>`;
      bodyContent = `
        ${appListHtml}
        <button type="button" class="fm-btn fm-btn-sm" data-fm-open-device-section="apps" data-fm-target-device="${esc(dev.id)}" style="width:100%;">Open Apps in Full details →</button>`;
    } else if (fState.triageTab === "logs") {
      const evs = fState.historyByDevice[dev.id] || [];
      const logsHtml = evs.length
        ? `<div class="fm-triage-mini-list">${evs.slice(0, 6).map((ev) => `
            <div class="fm-triage-mini-item" style="flex-direction:column;align-items:stretch;gap:4px;">
              <div class="fm-inline-between">
                ${eventTypePillHtml(ev.event_type, esc)}
                <span class="fm-muted puma-num" style="font-size:11px;">${esc(formatShortIso(ev.occurred_at))}</span>
              </div>
              <span style="font-size:12px;">${esc(ev.summary || eventTypeLabel(ev.event_type))}</span>
            </div>`).join("")}</div>`
        : `<p class="fm-muted">No recent audit events recorded yet.</p>`;
      bodyContent = `
        ${logsHtml}
        <div class="fm-action-row">
          <button type="button" class="fm-btn fm-btn-sm" data-fm-open-device-section="audit" data-fm-target-device="${esc(dev.id)}">Audit log →</button>
          <button type="button" class="fm-btn fm-btn-sm" data-fm-view-journal="${esc(dev.id)}">Open in Journal →</button>
        </div>`;
    } else {
      const kind = resolveDeviceKind(dev);
      const isVirtual = kind === "virtual";
      bodyContent = `
        <div class="fm-overview-meta-row">
          <span class="fm-muted">Operational state</span>
          ${operationalStatePillHtml(opState, esc)}
        </div>
        <div class="fm-action-stack">
          <button type="button" class="fm-btn fm-btn-primary" data-fm-triage-run-checks="${esc(dev.id)}"${dev.archived || checksBusy ? " disabled" : ""}>${SVG_ICONS.play}<span>${checksBusy ? "Running checks…" : "Run checks"}</span></button>
          <button type="button" class="fm-btn" data-fm-open-device="${esc(dev.id)}">Full details &amp; configuration →</button>
          <div class="fm-action-row">
            <button type="button" class="fm-btn fm-btn-sm" data-fm-reconnect="${esc(dev.id)}"${dev.archived || !dev.serial || state.config?.preview || fState.reconnectBusyId === dev.id ? " disabled" : ""}>${fState.reconnectBusyId === dev.id ? "Reconnecting…" : "Reconnect"}</button>
            <button type="button" class="fm-btn fm-btn-sm" data-fm-use-canvas="${esc(dev.id)}">Use in Build</button>
          </div>
          <button type="button" class="fm-btn fm-btn-sm" data-fm-capture-snap-device="${esc(dev.id)}">Capture state record</button>
          <button type="button" class="fm-btn fm-btn-sm" data-fm-record-obs="${esc(dev.id)}" style="border-color:var(--puma-warn-border,#DF9A4E);color:var(--puma-warn,#8A4F08);background:var(--puma-warn-soft,#FEF4E2);">Record observation</button>
          <button type="button" class="fm-btn fm-btn-sm" data-fm-view-journal="${esc(dev.id)}">Open in Journal →</button>
          <button type="button" class="fm-btn fm-btn-sm" data-fm-view-env="${esc(dev.id)}">Review environment &amp; versions in Journal →</button>
          ${isVirtual ? `<button type="button" class="fm-btn fm-btn-sm" data-fm-surface="virtual">Manage in Virtual phones →</button>` : ""}
        </div>`;
    }

    return `
      <aside class="fm-triage-panel" aria-label="Selected device inspector">
        <div class="fm-triage-head">
          <div class="fm-triage-head-left">
            ${SVG_ICONS.phone}
            <h3 class="fm-triage-title" title="${esc(alias)}">${esc(alias)}</h3>
          </div>
          <span class="fm-triage-selected-pill">Selected</span>
        </div>
        <div class="fm-triage-full-row">
          <span>${esc(resolveDeviceKind(dev) === "virtual" ? "Virtual handset" : "Physical handset")}</span>
          <button type="button" class="fm-triage-full-link" data-fm-open-device="${esc(dev.id)}">Full details →</button>
        </div>
        <div class="fm-triage-tabs-bar" role="tablist" aria-label="Device inspector sections">
          <div class="fm-triage-tabs">${tabsHtml}</div>
        </div>
        <div class="fm-triage-body">${bodyContent}</div>
      </aside>`;
  }

  function renderDevicesInventoryBody(rows, selectedDev) {
    const visibleIds = new Set(rows.map((d) => d.id));
    for (const id of [...fState.selectedDeviceIds]) {
      if (!fState.devices.some((d) => d.id === id)) fState.selectedDeviceIds.delete(id);
    }
    const allVisibleSelected = rows.length > 0 && rows.every((d) => fState.selectedDeviceIds.has(d.id));

    if (fState.viewMode === "grid") {
      const cards = rows.map((d) => {
        const modelLine = [
          d.model || d.manufacturer || platformLabel(d),
          (d.profile?.os_version || d.android_version) ? `${platformLabel(d)} ${d.profile?.os_version || d.android_version}` : "",
        ].filter(Boolean).join(" · ");
        const hwSerial = d.profile?.hardware_serial || (!looksLikeWirelessEndpoint(d.serial) ? d.serial : "") || d.id;
        const opState = resolveOperationalState(d);
        const opCardCls = opState === "quarantined" ? " is-quarantined" : opState === "maintenance" ? " is-maintenance" : "";
        const isChecked = fState.selectedDeviceIds.has(d.id);
        const isActive = Boolean(selectedDev && d.id === selectedDev.id);
        return `
          <div class="fm-device-card${d.archived ? " is-archived" : ""}${opCardCls}${isActive || isChecked ? " is-selected" : ""}" data-fm-select-bench="${esc(d.id)}" data-fm-dbl-open="${esc(d.id)}" role="group" tabindex="0" aria-label="${esc(d.friendly_name || d.model || d.id)}">
            <div class="fm-card-top-media">
              <div class="fm-svg-frame">
                <img class="fm-device-svg" src="${esc(deviceSvgSrc(d))}" alt="" loading="lazy" data-fm-svg-fallback="1">
              </div>
              <div class="fm-card-pills">
                <label class="fm-card-check" data-fm-stop-prop title="Select ${esc(d.friendly_name || d.model || d.id)} for bulk actions">
                  <input type="checkbox" data-fm-select-device="${esc(d.id)}" aria-label="Select ${esc(d.friendly_name || d.model || d.id)}"${isChecked ? " checked" : ""}>
                </label>
                ${opState !== "available" ? operationalStatePillHtml(opState, esc) : ""}
                ${availabilityPillHtml(d.archived ? "archived" : d.availability, esc)}
                ${kindPillHtml(d, esc)}
              </div>
            </div>
            <div class="fm-card-title-block">
              <span class="fm-card-name">${esc(d.friendly_name || d.model || d.id)}</span>
              <span class="fm-card-sub">${esc(modelLine || "—")}</span>
            </div>
            <div class="fm-card-foot">
              <span class="fm-serial-text" title="${esc(hwSerial)}">${esc(hwSerial)}</span>
              <div class="fm-inline-row" style="gap:6px;" data-fm-stop-prop>
                ${d.canvas_role ? `<span class="fm-pill is-violet">${esc(d.canvas_role)}</span>` : ""}
                <button type="button" class="fm-btn fm-btn-xs" data-fm-open-device="${esc(d.id)}">Full details →</button>
              </div>
            </div>
          </div>`;
      }).join("");
      return `<div class="fm-device-grid">${cards}</div>`;
    }

    const trs = rows.map((d) => {
      const modelLine = [
        d.model || d.manufacturer,
        (d.profile?.os_version || d.android_version) ? `${platformLabel(d)} ${d.profile?.os_version || d.android_version}` : "",
      ].filter(Boolean).join(" · ") || "—";
      const hwSerial = d.profile?.hardware_serial || (!looksLikeWirelessEndpoint(d.serial) ? d.serial : "") || d.id;
      const battText = d.battery_pct === null || d.battery_pct === undefined ? "—" : `${d.battery_pct}%`;
      const opState = resolveOperationalState(d);
      const opRowCls = opState === "quarantined" ? " is-quarantined" : opState === "maintenance" ? " is-maintenance" : "";
      const isChecked = fState.selectedDeviceIds.has(d.id);
      const isActive = Boolean(selectedDev && d.id === selectedDev.id);
      return `
        <tr class="fm-device-row${d.archived ? " is-archived" : ""}${opRowCls}${isActive || isChecked ? " is-selected" : ""}" data-fm-select-bench="${esc(d.id)}" data-fm-dbl-open="${esc(d.id)}" tabindex="0">
          <td class="fm-check-col" data-fm-stop-prop>
            <input type="checkbox" data-fm-select-device="${esc(d.id)}" aria-label="Select ${esc(d.friendly_name || d.model || d.id)}"${isChecked ? " checked" : ""}>
          </td>
          <td>
            <div class="fm-row-identity">
              <div class="fm-svg-frame fm-svg-frame-sm">
                <img class="fm-device-svg" src="${esc(deviceSvgSrc(d))}" alt="" loading="lazy" data-fm-svg-fallback="1">
              </div>
              <div class="fm-dev-primary">
                <span class="fm-dev-name">${esc(d.friendly_name || d.model || d.id)}${d.canvas_role ? ` <span class="fm-pill is-violet" style="margin-left:4px;">${esc(d.canvas_role)}</span>` : ""}</span>
                <span class="fm-dev-meta">${esc(hwSerial)}</span>
              </div>
            </div>
          </td>
          <td>${kindPillHtml(d, esc)}</td>
          <td><div class="fm-inline-row" style="gap:4px;">${availabilityPillHtml(d.archived ? "archived" : d.availability, esc)}${opState !== "available" ? operationalStatePillHtml(opState, esc) : ""}</div></td>
          <td>${esc(modelLine)}</td>
          <td class="fm-mono">${esc(battText)}</td>
          <td>
            <div class="fm-row-actions" data-fm-stop-prop>
              <button type="button" class="fm-btn fm-btn-xs" data-fm-open-device="${esc(d.id)}">Open</button>
              <button type="button" class="fm-btn fm-btn-xs" data-fm-view-journal="${esc(d.id)}">Journal →</button>
            </div>
          </td>
        </tr>`;
    }).join("");

    return `
      <div class="fm-table-card">
        <div class="fm-table-scroll">
          <table class="fm-table">
            <thead>
              <tr>
                <th class="fm-check-col"><input type="checkbox" id="fm-select-all" aria-label="Select all visible devices"${allVisibleSelected ? " checked" : ""}${visibleIds.size ? "" : " disabled"}></th>
                <th>Device</th>
                <th>Type</th>
                <th>Status</th>
                <th>Model / OS</th>
                <th>Battery</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>${trs}</tbody>
          </table>
        </div>
      </div>`;
  }

  function renderDevicesOverview() {
    const rows = filteredDevices();
    if (fState.loading && !fState.devices.length) {
      return `<div class="fm-stage-scroll"><div class="fm-empty">Loading inventory…</div></div>`;
    }
    if (!rows.length) {
      return `
        <div class="fm-stage-scroll">
          <div class="fm-card fm-empty">
            <p style="margin:0 0 10px;">No devices match this filter. Refresh to scan connected phones, or register a device manually.</p>
            <div class="fm-inline-row" style="justify-content:center;">
              <button type="button" class="fm-btn fm-btn-sm" data-fm-refresh>Refresh</button>
              <button type="button" class="fm-btn fm-btn-sm fm-btn-primary" data-fm-open-register>+ Register device</button>
            </div>
          </div>
        </div>`;
    }

    const selectedDev = rows.find((d) => d.id === fState.selectedDeviceId) || rows[0] || null;
    if (selectedDev && fState.selectedDeviceId !== selectedDev.id) {
      fState.selectedDeviceId = selectedDev.id;
    }

    const bulkBarHtml = renderBulkBar(rows);
    const activeBenchView = fState.benchView === "devices" ? "devices" : "topology";
    const benchBodyHtml = activeBenchView === "topology"
      ? `${renderBenchTopology(rows, selectedDev)}${renderCapabilityMatrix(rows, selectedDev)}`
      : renderDevicesInventoryBody(rows, selectedDev);

    return `
      ${bulkBarHtml}
      <div class="fm-stage-scroll">
        <div class="fm-bench-layout">
          <section class="fm-bench-card" aria-label="Bench connections">
            <div class="fm-bench-card-head">
              <div class="fm-bench-card-title">
                ${SVG_ICONS.topology}
                <h2>Bench connections</h2>
              </div>
              <div class="fm-seg" role="group" aria-label="Bench connections view">
                <button type="button" class="fm-seg-btn" data-fm-bench-view="topology" aria-pressed="${activeBenchView === "topology"}">Topology</button>
                <button type="button" class="fm-seg-btn" data-fm-bench-view="devices" aria-pressed="${activeBenchView === "devices"}">Devices</button>
              </div>
            </div>
            ${benchBodyHtml}
          </section>
          ${renderTriageInspector(selectedDev)}
        </div>
      </div>`;
  }

  function renderOverviewSection(dev) {
    const p = mergeProfile(dev, fState.deviceProfile);
    const gen = Number(p.generation || deviceGeneration(dev));
    const latestTrans = fState.envTransitions[0] || null;
    const baselineId = String(latestTrans?.environment_epoch_id || dev.details?.environment_epoch_id || "").trim();
    const clockOffset = formatClockOffset(latestTrans?.clock_offset_ms ?? dev.clock_offset_ms, "Unavailable");
    const freeStorage = formatGbFromMb(p.storage_free_mb) || (dev.storage_free_mb != null ? `${dev.storage_free_mb} MB` : "—");
    const totalStorage = p.storage_total_gb !== "" && p.storage_total_gb !== null ? `${p.storage_total_gb} GB` : "—";
    const ramText = p.ram_gb !== "" && p.ram_gb !== null ? `${p.ram_gb} GB` : "—";
    const profileOpts = fState.profiles.map((prof) =>
      `<option value="${esc(prof.id)}"${prof.id === fState.selectedProfileId ? " selected" : ""}>${esc(prof.name)}</option>`,
    ).join("");
    const checkRows = fState.profileReport?.checks?.length
      ? fState.profileReport.checks.map((c) => `
          <div class="fm-check-row">
            <span class="fm-check-label">${esc(c.label)}</span>
            ${checkStatusPillHtml(c.status, esc)}
            <span class="fm-check-detail">${esc(c.detail || `Expected ${c.expected} · Actual ${c.actual}`)}</span>
          </div>`).join("")
      : `<p class="fm-muted">Run a check to verify readiness criteria.</p>`;

    return `
      <div class="fm-overview-grid">
        <section class="fm-card" aria-label="Phone information">
          <div class="fm-card-head">
            <h3>Phone information</h3>
            <button type="button" class="fm-btn fm-btn-xs" data-fm-open-modal="edit-phone">Edit…</button>
          </div>
          <dl class="fm-dl">
            <div class="fm-dl-item"><dt>Make</dt><dd>${esc(p.make || "—")}</dd></div>
            <div class="fm-dl-item"><dt>Model / variant</dt><dd>${esc([p.model, p.model_variant].filter(Boolean).join(" · ") || "—")}</dd></div>
            <div class="fm-dl-item"><dt>Order / SKU</dt><dd class="fm-mono">${esc(p.order_number || "—")}</dd></div>
            <div class="fm-dl-item"><dt>RAM</dt><dd class="fm-mono">${esc(ramText)}</dd></div>
            <div class="fm-dl-item"><dt>Total storage</dt><dd class="fm-mono">${esc(totalStorage)}</dd></div>
            <div class="fm-dl-item"><dt>Free storage</dt><dd class="fm-mono">${esc(freeStorage)}</dd></div>
            <div class="fm-dl-item"><dt>Carrier</dt><dd>${esc(p.carrier || "—")}</dd></div>
            <div class="fm-dl-item"><dt>Carrier 2</dt><dd>${esc(p.carrier_2 || "—")}</dd></div>
            <div class="fm-dl-item"><dt>Phone number</dt><dd class="fm-mono">${esc(p.phone_number || "—")}</dd></div>
            <div class="fm-dl-item"><dt>Phone number 2</dt><dd class="fm-mono">${esc(p.phone_number_2 || "—")}</dd></div>
            <div class="fm-dl-item"><dt>IMEI</dt><dd class="fm-mono">${esc(p.imei || "—")}</dd></div>
            <div class="fm-dl-item"><dt>IMEI 2</dt><dd class="fm-mono">${esc(p.imei_2 || "—")}</dd></div>
            <div class="fm-dl-item"><dt>Hardware serial</dt><dd class="fm-mono">${esc(p.hardware_serial || "—")}</dd></div>
            <div class="fm-dl-item"><dt>Wireless endpoint</dt><dd class="fm-mono">${esc(p.wireless_endpoint || "—")}</dd></div>
            <div class="fm-dl-item"><dt>Wi-Fi MAC</dt><dd class="fm-mono">${esc(p.wifi_mac || "—")}</dd></div>
            <div class="fm-dl-item"><dt>Bluetooth MAC</dt><dd class="fm-mono">${esc(p.bt_mac || "—")}</dd></div>
            <div class="fm-dl-item"><dt>Architecture</dt><dd class="fm-mono">${esc(p.architecture || "—")}</dd></div>
            <div class="fm-dl-item"><dt>Bootloader / root</dt><dd>${esc([p.bootloader_state, p.root_status].filter(Boolean).join(" · ") || "—")}</dd></div>
          </dl>
        </section>

        <section class="fm-card" aria-label="OS and primary account">
          <div class="fm-card-head">
            <h3>OS &amp; primary account</h3>
            <button type="button" class="fm-btn fm-btn-xs" data-fm-open-modal="edit-os">Edit…</button>
          </div>
          <dl class="fm-dl">
            <div class="fm-dl-item"><dt>Platform</dt><dd>${esc(p.platform === "ios" ? "iOS" : "Android")}</dd></div>
            <div class="fm-dl-item"><dt>OS version</dt><dd class="fm-mono">${esc(p.os_version || "—")}</dd></div>
            <div class="fm-dl-item is-wide"><dt>Build number</dt><dd class="fm-mono">${esc(p.os_build || "—")}</dd></div>
            <div class="fm-dl-item"><dt>Security patch</dt><dd class="fm-mono">${esc(p.security_patch || "—")}</dd></div>
            <div class="fm-dl-item"><dt>Locale</dt><dd class="fm-mono">${esc(p.locale || "—")}</dd></div>
            <div class="fm-dl-item is-wide">
              <dt>Timezone</dt>
              <dd>
                <select class="fm-select fm-dl-select" data-fm-inline-tz aria-label="Device timezone">
                  ${timezoneOptionsHtml(p.timezone)}
                </select>
              </dd>
            </div>
            <div class="fm-dl-item"><dt>Screen lock</dt><dd>${esc(p.screen_lock_type || "—")}</dd></div>
            <div class="fm-dl-item"><dt>Vault reference</dt><dd class="fm-mono">${esc(p.vault_reference || "—")}</dd></div>
            <div class="fm-dl-item is-wide"><dt>${esc(p.platform === "ios" ? "Primary Apple account" : "Primary Google account")}</dt><dd class="fm-mono">${esc(p.primary_account_email || "—")}</dd></div>
            <div class="fm-dl-item"><dt>Display name</dt><dd>${esc(p.primary_account_display_name || "—")}</dd></div>
            <div class="fm-dl-item"><dt>Account added</dt><dd>${esc(p.primary_account_added_at ? formatShortIso(p.primary_account_added_at) : "—")}</dd></div>
            ${p.notes ? `<div class="fm-dl-item is-wide"><dt>Notes</dt><dd>${esc(p.notes)}</dd></div>` : ""}
          </dl>
        </section>

        <section class="fm-card" aria-label="Lifecycle and actions">
          <div class="fm-card-head">
            <h3>Lifecycle &amp; actions</h3>
            <span class="fm-pill is-accent">Generation ${esc(gen)}</span>
          </div>
          <div class="fm-overview-meta-row">
            <span class="fm-muted">Connection</span>
            ${availabilityPillHtml(dev.archived ? "archived" : dev.availability, esc)}
          </div>
          <div class="fm-op-status-panel" role="group" aria-label="Device status">
            <div class="fm-op-status-head">
              <span class="fm-muted">Device status</span>
              ${operationalStatePillHtml(resolveOperationalState(dev), esc)}
            </div>
            <div class="fm-seg" role="group" aria-label="Change device operational state">
              ${OPERATIONAL_STATE_CHOICES.map((opt) => `
                <button type="button" class="fm-seg-btn ${opt.cls}" data-fm-set-op-state="${opt.id}" aria-pressed="${resolveOperationalState(dev) === opt.id}"${dev.archived || fState.opStateBusy ? " disabled" : ""}>${esc(opt.label)}</button>
              `).join("")}
            </div>
            <input type="text" class="fm-input fm-op-reason-input" maxlength="240" data-fm-op-reason="${esc(dev.id)}" value="${esc(fState.opReasonByDevice[dev.id] || "")}" placeholder="Optional reason for status change…" aria-label="Reason for device status change"${dev.archived || fState.opStateBusy ? " disabled" : ""}>
          </div>
          <div class="fm-overview-meta-row">
            <span class="fm-muted">Phone baseline</span>
            <span class="fm-mono" title="${esc(baselineId || "None recorded")}">${esc(baselineId ? `${baselineId.slice(0, 14)}${baselineId.length > 14 ? "…" : ""}` : "None recorded")}</span>
          </div>
          <div class="fm-overview-meta-row">
            <span class="fm-muted">Clock offset</span>
            <span class="fm-mono">${esc(clockOffset)}</span>
          </div>
          <div class="fm-action-stack">
            <button type="button" class="fm-btn fm-btn-primary" data-fm-capture-snap>Capture state record</button>
            <button type="button" class="fm-btn" data-fm-open-modal="reset-generation"${dev.archived ? " disabled" : ""}>Start fresh generation…</button>
            <div class="fm-action-row">
              <button type="button" class="fm-btn fm-btn-sm" data-fm-reconnect="${esc(dev.id)}"${dev.archived || !dev.serial || state.config?.preview || fState.reconnectBusyId === dev.id ? " disabled" : ""}>${fState.reconnectBusyId === dev.id ? "Reconnecting…" : "Reconnect"}</button>
              <button type="button" class="fm-btn fm-btn-sm" data-fm-use-canvas="${esc(dev.id)}">Use in Canvas</button>
            </div>
            <button type="button" class="fm-btn fm-btn-sm" data-fm-record-obs="${esc(dev.id)}" style="border-color:var(--puma-warn-border,#DF9A4E);color:var(--puma-warn,#8A4F08);background:var(--puma-warn-soft,#FEF4E2);">Record observation</button>
            <button type="button" class="fm-btn fm-btn-sm" data-fm-view-journal="${esc(dev.id)}">Open in Journal →</button>
            <button type="button" class="fm-btn fm-btn-sm" data-fm-view-env="${esc(dev.id)}">Review environment &amp; versions in Journal →</button>
          </div>

          <details class="fm-details">
            <summary>Scenario role${dev.canvas_role ? ` (${esc(dev.canvas_role)})` : ""}</summary>
            <div class="fm-details-body">
              <p class="fm-muted" style="font-size:11.5px;">Assigns a scenario role slot (for example 'Sender' or 'Receiver'). This is separate from the person or app account signed in on the phone.</p>
              <form id="fm-role-form" class="fm-list-stack">
                <input name="role" list="fm-role-suggestions" class="fm-input" maxlength="80" placeholder="Sender, Receiver, Observer…" value="${esc(dev.canvas_role || "")}" aria-label="Scenario role slot">
                <datalist id="fm-role-suggestions">
                  <option value="Sender"></option>
                  <option value="Receiver"></option>
                  <option value="Observer"></option>
                  <option value="Baseline"></option>
                </datalist>
                <input name="scenario_id" class="fm-input" maxlength="120" placeholder="Scenario ID (optional)" value="${esc(dev.canvas_role_meta?.scenario_id || "")}" aria-label="Scenario ID">
                <div class="fm-inline-between">
                  ${dev.canvas_role ? `<button type="button" class="fm-btn fm-btn-xs" data-fm-clear-role>Clear role</button>` : `<span></span>`}
                  <button type="submit" class="fm-btn fm-btn-xs fm-btn-primary"${dev.archived ? " disabled" : ""}>Save role</button>
                </div>
              </form>
            </div>
          </details>

          <details class="fm-details">
            <summary>Advanced checks</summary>
            <div class="fm-details-body">
              <div class="fm-inline-between">
                <span class="fm-muted" style="font-size:11.5px;">Optional prep profile check</span>
                <button type="button" class="fm-btn fm-btn-xs" data-fm-refresh-readiness${dev.archived || fState.refreshReadinessBusy ? " disabled" : ""}>${fState.refreshReadinessBusy ? "Checking…" : "Refresh clock"}</button>
              </div>
              <select id="fm-profile-select" class="fm-select">${profileOpts}</select>
              <div class="fm-inline-row">
                <button type="button" class="fm-btn fm-btn-xs fm-btn-primary" data-fm-run-profile>Check profile</button>
                <button type="button" class="fm-btn fm-btn-xs" data-fm-assign-profile>Save default</button>
              </div>
              ${fState.profileReport ? `<div class="fm-list-stack">${checkRows}</div>` : ""}
            </div>
          </details>
        </section>
      </div>`;
  }

  function filteredSortedApps() {
    const allApps = fState.appsReport?.apps || [];
    const q = fState.appSearch.trim().toLowerCase();
    const rows = allApps.filter((a) => {
      if (fState.appFilter !== "all" && a.classification !== fState.appFilter) return false;
      if (!q) return true;
      return [a.name, a.package_name, a.installed_version, a.reference_version, a.account_username, a.account_display_name, a.account_email]
        .some((v) => String(v || "").toLowerCase().includes(q));
    });
    const dir = fState.appSortDir === "desc" ? -1 : 1;
    const key = fState.appSortKey;
    return [...rows].sort((a, b) => {
      const av = key === "installed" ? a.installed_version
        : key === "ref" ? a.reference_version
        : key === "date" ? (a.manual_install_at || a.last_update_at || a.first_install_at || "")
        : key === "account" ? (a.account_display_name || a.account_username || "")
        : (a.name || a.package_name || "");
      const bv = key === "installed" ? b.installed_version
        : key === "ref" ? b.reference_version
        : key === "date" ? (b.manual_install_at || b.last_update_at || b.first_install_at || "")
        : key === "account" ? (b.account_display_name || b.account_username || "")
        : (b.name || b.package_name || "");
      return String(av || "").localeCompare(String(bv || ""), "en-GB", { numeric: true }) * dir;
    });
  }

  function renderAppsSection(dev) {
    const report = fState.appsReport;
    if (!report) return `<div class="fm-card fm-empty">Loading apps…</div>`;
    const isProtected = isProtectedAvd(dev);
    const isPhysical = resolveDeviceKind(dev) === "physical";
    const apkDisabled = Boolean(dev.archived || state.config?.preview || isProtected || fState.apkBusy);

    const filterBtns = COMPAT_FILTERS.map((f) => {
      const count = f.id === "all"
        ? report.apps.length
        : report.apps.filter((a) => a.classification === f.id).length;
      return `<button type="button" class="fm-seg-btn fm-compat-chip ${f.cls}" data-fm-app-filter="${f.id}" aria-pressed="${fState.appFilter === f.id}">${esc(f.label)} (${esc(count)})</button>`;
    }).join("");

    const sortArrow = (key) => (fState.appSortKey === key ? (fState.appSortDir === "asc" ? " ▲" : " ▼") : "");
    const apps = filteredSortedApps();
    const rowsHtml = apps.length
      ? apps.map((a) => {
          const drift = resolveDrift(a);
          const installStamp = a.manual_install_at || a.last_update_at || a.first_install_at || "";
          const installNote = a.manual_install_at ? "manual" : a.last_update_at ? "updated" : a.first_install_at ? "first install" : "";
          const acctLine = [a.account_display_name, a.account_username].filter(Boolean).join(" · ") || a.account_email || "—";
          return `
            <tr>
              <td>
                <div class="fm-dev-primary">
                  <span class="fm-dev-name">${esc(a.name || a.app_id)}</span>
                  <span class="fm-dev-meta">${esc(a.package_name || "—")}</span>
                </div>
              </td>
              <td class="fm-mono">${esc(a.installed_version || "—")}</td>
              <td>
                <div class="fm-drift-cell">
                  <div class="fm-inline-row" style="gap:6px;">
                    <span class="fm-mono">${esc(a.reference_version || "—")}</span>
                    ${drift.label ? `<span class="fm-pill ${drift.cls}">${esc(drift.label)}</span>` : ""}
                  </div>
                  ${drift.message ? `<span class="fm-note-sm is-warn">${esc(drift.message)}</span>` : ""}
                  ${drift.direction === "newer" ? `<div><button type="button" class="fm-btn fm-btn-xs" data-fm-report-app="${esc(a.package_name || a.app_id)}">Report to PUMA…</button></div>` : ""}
                </div>
              </td>
              <td>
                <div>${esc(installStamp ? formatShortIso(installStamp) : "—")}</div>
                ${installNote ? `<span class="fm-muted" style="font-size:11px;">${esc(installNote)}</span>` : ""}
              </td>
              <td>
                <div>${esc(acctLine)}</div>
                ${a.account_email && acctLine !== a.account_email ? `<span class="fm-muted" style="font-size:11px;">${esc(a.account_email)}</span>` : ""}
              </td>
              <td>
                <button type="button" class="fm-btn fm-btn-xs" data-fm-edit-app="${esc(a.package_name || a.app_id)}">Edit…</button>
              </td>
            </tr>`;
        }).join("")
      : `<tr><td colspan="6" class="fm-empty">No apps match this filter.</td></tr>`;

    const apkDrawer = fState.apkInstallOpen ? `
      <form id="fm-apk-form" class="fm-card" autocomplete="off">
        <div class="fm-card-head">
          <h3>Install local APK</h3>
          <button type="button" class="fm-btn fm-btn-xs" data-fm-apk-toggle>Cancel</button>
        </div>
        <p class="fm-muted">${isProtected
          ? "This baseline virtual phone ('Medium_Phone_API_35') is protected. Local APK installation is blocked."
          : "Installs a local .apk file onto this device and records its SHA-256 digest in the audit log."}</p>
        <label class="fm-field">Local APK path
          <input name="apk_path" class="fm-input fm-mono" required placeholder="C:\\path\\to\\app.apk"${apkDisabled ? " disabled" : ""}>
        </label>
        <label class="fm-toggle-label">
          <input type="checkbox" name="replace" checked${apkDisabled ? " disabled" : ""}>
          <span>Replace existing installation</span>
        </label>
        ${isPhysical ? `<label class="fm-toggle-label"><input type="checkbox" name="allow_physical"${apkDisabled ? " disabled" : ""}><span>Allow installation on this physical phone</span></label>` : ""}
        <div class="fm-form-actions">
          <button type="button" class="fm-btn fm-btn-xs" data-fm-apk-toggle>Cancel</button>
          <button type="submit" class="fm-btn fm-btn-xs fm-btn-primary"${apkDisabled ? " disabled" : ""}>${fState.apkBusy ? "Installing…" : "Install APK"}</button>
        </div>
      </form>` : "";

    const diagItems = report.apps.filter((a) => a.last_diagnostic_summary || a.last_diagnostic_technical || a.limitations);
    const otherPkgs = report.other_installed || [];

    return `
      <div class="fm-card">
        <div class="fm-card-head">
          <h3>Apps &amp; compatibility</h3>
          <div class="fm-inline-row">
            <input id="fm-app-search" class="fm-search fm-search-plain" style="width:180px;" type="search" placeholder="Search apps…" value="${esc(fState.appSearch)}" aria-label="Search apps">
            <button type="button" class="fm-btn fm-btn-xs" data-fm-apk-toggle${dev.archived || state.config?.preview ? " disabled" : ""}>Install local APK…</button>
          </div>
        </div>
        <div class="fm-seg fm-seg-wrap" role="group" aria-label="Compatibility filter">${filterBtns}</div>
      </div>
      ${apkDrawer}
      <div class="fm-table-card">
        <div class="fm-table-scroll">
          <table class="fm-table">
            <thead>
              <tr>
                <th><button type="button" class="fm-sort-btn" data-fm-app-sort="name">App name${sortArrow("name")}</button></th>
                <th><button type="button" class="fm-sort-btn" data-fm-app-sort="installed">Installed${sortArrow("installed")}</button></th>
                <th><button type="button" class="fm-sort-btn" data-fm-app-sort="ref">PUMA support / ref${sortArrow("ref")}</button></th>
                <th><button type="button" class="fm-sort-btn" data-fm-app-sort="date">Install date &amp; time${sortArrow("date")}</button></th>
                <th><button type="button" class="fm-sort-btn" data-fm-app-sort="account">Username / display name${sortArrow("account")}</button></th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>${rowsHtml}</tbody>
          </table>
        </div>
      </div>
      ${diagItems.length ? `
        <details class="fm-details fm-details-boxed">
          <summary>Technical diagnostics (${esc(diagItems.length)})</summary>
          <div class="fm-details-body">
            ${diagItems.map((a) => `
              <div class="fm-record-card">
                <div class="fm-inline-between">
                  <strong>${esc(a.name || a.app_id)}</strong>
                  <span class="fm-mono fm-muted">${esc(a.package_name || "")}</span>
                </div>
                ${a.last_diagnostic_summary ? `<p class="fm-muted">${esc(a.last_diagnostic_summary)}</p>` : ""}
                ${a.limitations ? `<p class="fm-muted">Limitations: ${esc(a.limitations)}</p>` : ""}
                ${a.last_diagnostic_technical ? `<pre class="fm-pre">${esc(a.last_diagnostic_technical)}</pre>` : ""}
              </div>`).join("")}
          </div>
        </details>` : ""}
      ${otherPkgs.length ? `
        <details class="fm-details fm-details-boxed">
          <summary>Other installed packages (${esc(otherPkgs.length)})</summary>
          <div class="fm-details-body">
            <table class="fm-table">
              <thead><tr><th>Package</th><th>Version</th></tr></thead>
              <tbody>${otherPkgs.slice(0, 80).map((o) => `<tr><td class="fm-mono">${esc(o.package || o.package_name)}</td><td class="fm-mono">${esc(o.app_version || o.version || "—")}</td></tr>`).join("")}</tbody>
            </table>
          </div>
        </details>` : ""}`;
  }

  function renderAccountsSection(dev) {
    const appOpts = accountAppOptions(dev);
    const editing = fState.editingAccountId
      ? fState.accounts.find((a) => String(a.id || `${a.app_id}::${a.account_alias}`) === fState.editingAccountId) || null
      : null;
    const selectedAppId = editing ? (editing.app_id || editing.app_name || "") : (appOpts[0]?.id || "");
    const visibleAccounts = fState.accounts.filter((a) => fState.showArchivedAccounts || String(a.status || "").toLowerCase() !== "archived");
    const archivedCount = fState.accounts.filter((a) => String(a.status || "").toLowerCase() === "archived").length;

    const appSelectOptions = appOpts.map((opt) =>
      `<option value="${esc(opt.id)}"${!fState.accountCustomApp && opt.id === selectedAppId ? " selected" : ""}>${esc(opt.label)}</option>`,
    ).join("") + `<option value="__custom__"${fState.accountCustomApp || !appOpts.length ? " selected" : ""}>Custom app…</option>`;

    const rowsHtml = visibleAccounts.length
      ? visibleAccounts.map((a) => {
          const rowKey = String(a.id || `${a.app_id}::${a.account_alias}`);
          const appTitle = a.app_name || appOpts.find((o) => o.id === a.app_id)?.label || a.app_id || "—";
          const isArchived = String(a.status || "").toLowerCase() === "archived";
          return `
            <tr${isArchived ? ` style="opacity:0.68;"` : ""}>
              <td>
                <div class="fm-dev-primary">
                  <span class="fm-dev-name">${esc(appTitle)}</span>
                  <span class="fm-dev-meta">${esc(a.app_id || "")}</span>
                </div>
              </td>
              <td>
                <div class="fm-dev-primary">
                  <span class="fm-dev-name">${esc(a.display_name || a.account_alias || "—")}</span>
                  <span class="fm-dev-meta">${esc(a.username || "")}</span>
                </div>
              </td>
              <td class="fm-mono">${esc(a.email || "—")}</td>
              <td>${esc(a.added_at ? formatShortIso(a.added_at) : "—")}</td>
              <td>${accountStatusPillHtml(a.status, esc)}</td>
              <td>${esc(a.notes || "—")}</td>
              <td>
                <div class="fm-row-actions">
                  <button type="button" class="fm-btn fm-btn-xs" data-fm-edit-account="${esc(rowKey)}">Edit</button>
                  <button type="button" class="fm-btn fm-btn-xs" data-fm-toggle-account-archive="${esc(rowKey)}">${isArchived ? "Restore" : "Archive"}</button>
                </div>
              </td>
            </tr>`;
        }).join("")
      : `<tr><td colspan="7" class="fm-empty">No accounts recorded for this view.</td></tr>`;

    return `
      <form id="fm-account-form" class="fm-card" autocomplete="off">
        ${editing?.id ? `<input type="hidden" name="id" value="${esc(editing.id)}">` : ""}
        <div class="fm-card-head">
          <h3>${editing ? "Edit app account" : "Add app account"}</h3>
          <div class="fm-inline-row">
            ${editing ? `<button type="button" class="fm-btn fm-btn-xs" data-fm-cancel-edit-account>Cancel edit</button>` : ""}
            <button type="submit" class="fm-btn fm-btn-primary fm-btn-xs">Save account</button>
          </div>
        </div>
        <div class="fm-form-grid-3">
          <label class="fm-field">App name
            <select name="app_select" id="fm-account-app-select" class="fm-select">${appSelectOptions}</select>
          </label>
          ${fState.accountCustomApp || !appOpts.length ? `
            <label class="fm-field">Custom app name
              <input name="custom_app_name" class="fm-input" required maxlength="120" value="${esc(editing?.app_name || editing?.app_id || "")}" placeholder="Signal">
            </label>` : ""}
          <label class="fm-field">Username
            <input name="username" class="fm-input" maxlength="120" value="${esc(editing?.username || editing?.account_alias || "")}" placeholder="@labuser">
          </label>
          <label class="fm-field">Display name
            <input name="display_name" class="fm-input" maxlength="120" value="${esc(editing?.display_name || editing?.account_alias || "")}" placeholder="Lab Account A">
          </label>
          <label class="fm-field">Email
            <input name="email" type="email" class="fm-input" maxlength="160" value="${esc(editing?.email || "")}" placeholder="account@example.org">
          </label>
          <label class="fm-field">Added date &amp; time
            <input name="added_at" type="datetime-local" class="fm-input" value="${esc(toDatetimeLocalValue(editing?.added_at))}">
          </label>
          <label class="fm-field">Status
            <select name="status" class="fm-select">
              <option value="ready"${editing?.status === "ready" ? " selected" : ""}>Ready</option>
              <option value="pending"${editing?.status === "pending" ? " selected" : ""}>Pending</option>
              <option value="unprepared"${!editing || editing?.status === "unprepared" ? " selected" : ""}>Unprepared</option>
              <option value="needs_attention"${editing?.status === "needs_attention" ? " selected" : ""}>Needs attention</option>
              <option value="archived"${editing?.status === "archived" ? " selected" : ""}>Archived</option>
            </select>
          </label>
          <label class="fm-field fm-field-wide">Notes
            <input name="notes" class="fm-input" maxlength="1000" value="${esc(editing?.notes || "")}" placeholder="Optional setup notes">
          </label>
        </div>
      </form>

      <div class="fm-table-card">
        <div class="fm-drill-header" style="border-bottom:1px solid var(--fm-border);">
          <div class="fm-drill-header-left">
            <strong style="font-size:13px;">Accounts</strong>
            <span class="fm-muted">${esc(visibleAccounts.length)} shown${archivedCount ? ` · ${esc(archivedCount)} archived` : ""}</span>
          </div>
          <label class="fm-toggle-label">
            <input type="checkbox" id="fm-show-archived-accounts"${fState.showArchivedAccounts ? " checked" : ""}>
            <span>Show archived</span>
          </label>
        </div>
        <div class="fm-table-scroll">
          <table class="fm-table">
            <thead>
              <tr>
                <th>App name</th>
                <th>Display name / username</th>
                <th>Email</th>
                <th>Added date &amp; time</th>
                <th>Status</th>
                <th>Notes</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>${rowsHtml}</tbody>
          </table>
        </div>
      </div>`;
  }

  function renderStateRecordsSection() {
    const listHtml = fState.snapshots.length
      ? fState.snapshots.map((s) => {
          const body = s.snapshot || {};
          const reasonRaw = String(s.reason || "manual").toLowerCase();
          const isPreReset = reasonRaw.includes("pre_reset") || reasonRaw.includes("pre-reset") || reasonRaw.includes("generation");
          const reasonLabel = isPreReset ? "Pre-reset generation" : (reasonRaw === "manual" ? "Manual record" : reasonRaw.replaceAll("_", " "));
          const genNum = body.generation ?? s.generation ?? null;
          return `
            <div class="fm-record-card${isPreReset ? " is-pre-reset" : ""}">
              <div class="fm-inline-between">
                <div class="fm-inline-row">
                  <strong>${esc(formatShortIso(s.captured_at))}</strong>
                  <span class="fm-pill ${isPreReset ? "is-warn" : "is-accent"}">${esc(reasonLabel)}</span>
                  ${genNum ? `<span class="fm-pill">Generation ${esc(genNum)}</span>` : ""}
                </div>
                ${availabilityPillHtml(body.availability || "offline", esc)}
              </div>
              <div class="fm-muted">
                SHA-256 <span class="fm-mono">${esc(String(s.sha256 || "").slice(0, 12) || "—")}</span> ·
                Clock <span class="fm-mono">${esc(formatClockOffset(body.clock_offset_ms))}</span> ·
                ${esc((body.packages || []).length)} apps
              </div>
              <details class="fm-details">
                <summary>View JSON state record</summary>
                <pre class="fm-pre">${esc(JSON.stringify(body, null, 2))}</pre>
              </details>
            </div>`;
        }).join("")
      : `<div class="fm-empty">No state records captured yet.</div>`;

    return `
      <div class="fm-card">
        <div class="fm-card-head">
          <h3>State records</h3>
          <button type="button" class="fm-btn fm-btn-primary fm-btn-xs" data-fm-capture-snap>Capture state record</button>
        </div>
        <p class="fm-muted">Immutable JSON configuration records saved before changes or generation resets. For Virtual Phone VM restore checkpoints, open the 'Virtual phones' surface.</p>
        <div class="fm-list-stack">${listHtml}</div>
      </div>`;
  }

  function renderAuditSection() {
    const listHtml = fState.history.length
      ? fState.history.map((ev) => {
          const diffs = extractEventDiffs(ev);
          const diffHtml = diffs.length
            ? `<div class="fm-diff-list">${diffs.map((d) => `
                 <div class="fm-diff-row">
                   <span class="fm-diff-field">${esc(d.field)}</span>
                   <span class="fm-diff-old">${esc(d.oldVal)}</span>
                   <span class="fm-diff-arrow">→</span>
                   <span class="fm-diff-new">${esc(d.newVal)}</span>
                 </div>`).join("")}</div>`
            : "";
          return `
            <div class="fm-record-card">
              <div class="fm-inline-between">
                <div class="fm-inline-row">
                  ${eventTypePillHtml(ev.event_type, esc)}
                  <strong>${esc(formatShortIso(ev.occurred_at))}</strong>
                </div>
                ${ev.actor ? `<span class="fm-muted">${esc(ev.actor)}</span>` : ""}
              </div>
              <div>${esc(ev.summary || eventTypeLabel(ev.event_type))}</div>
              ${diffHtml}
              ${ev.details && Object.keys(ev.details).length ? `
                <details class="fm-details">
                  <summary>Raw event data</summary>
                  <pre class="fm-pre">${esc(JSON.stringify(ev.details, null, 2))}</pre>
                </details>` : ""}
            </div>`;
        }).join("")
      : `<div class="fm-empty">No audit events recorded yet.</div>`;

    return `
      <div class="fm-card">
        <div class="fm-card-head">
          <h3>Audit log</h3>
          <button type="button" class="fm-btn fm-btn-xs" data-fm-refresh-audit>Refresh</button>
        </div>
        <p class="fm-muted">Field-level history of registration, profile edits, app metadata updates, generation resets, state records, and archive changes.</p>
        <div class="fm-list-stack">${listHtml}</div>
      </div>`;
  }

  function renderDisposableProvisionCard(dev) {
    const isPreviewMode = Boolean(state.config?.preview);
    const bundleDir = fState.popBundleDirs[dev.id] || "";
    const contentOrigin = fState.popContentOrigins[dev.id] || "";
    const confirmed = Boolean(fState.popDisposableConfirmed[dev.id]);
    const preview = fState.popPreviewByDevice[dev.id] || null;
    const manifest = fState.popManifestByDevice[dev.id] || null;
    const verifyRes = fState.popVerifyByDevice[dev.id] || null;
    const removeRes = fState.popRemoveByDevice[dev.id] || null;
    const popErr = fState.popErrorByDevice[dev.id] || "";
    const busy = fState.popBusy;
    const readySerial = isDisposableVirtualDevice(dev);
    const blockedNote = isPreviewMode
      ? "Turned off in preview mode."
      : !readySerial
        ? "Requires a running, non-protected disposable virtual phone."
        : "";
    const canPreview = Boolean(!blockedNote && bundleDir.trim() && !busy);
    const canExecute = Boolean(!blockedNote && bundleDir.trim() && confirmed && !busy);
    const canVerify = Boolean(!blockedNote && manifest && !busy);
    const canRemove = Boolean(!blockedNote && manifest && confirmed && !busy);

    return `
      <div class="fm-card">
        <div class="fm-card-head">
          <h3>Populate &amp; prepare</h3>
          <span class="fm-pill is-violet">Disposable virtual only</span>
        </div>
        <p class="fm-muted">Stages synthetic fixtures strictly under <code class="fm-mono">/sdcard/Download/PUMA_SYNTHETIC</code> and <code class="fm-mono">/sdcard/Pictures/PUMA_SYNTHETIC</code>.</p>
        ${blockedNote ? `<div class="fm-banner fm-banner-inline is-warn">${esc(blockedNote)}</div>` : ""}
        ${popErr ? `<div class="fm-banner fm-banner-inline is-bad">${esc(popErr)}</div>` : ""}
        <div class="fm-form-grid">
          <label class="fm-field">Local bundle directory
            <input type="text" class="fm-input fm-mono" data-fm-pop-bundle value="${esc(bundleDir)}" placeholder="C:\\path\\to\\bundle"${blockedNote ? " disabled" : ""}>
          </label>
          <label class="fm-field">Content origin override
            <select class="fm-select" data-fm-pop-origin${blockedNote ? " disabled" : ""}>
              <option value=""${contentOrigin === "" ? " selected" : ""}>Auto from manifest</option>
              <option value="generated"${contentOrigin === "generated" ? " selected" : ""}>Generated</option>
              <option value="user_supplied"${contentOrigin === "user_supplied" ? " selected" : ""}>User-supplied</option>
              <option value="template_derived"${contentOrigin === "template_derived" ? " selected" : ""}>Template-derived</option>
            </select>
          </label>
        </div>
        <div class="fm-inline-row">
          <label class="fm-toggle-label"><input type="checkbox" data-fm-pop-bool="popIncludeVideos"${fState.popIncludeVideos ? " checked" : ""}${blockedNote ? " disabled" : ""}><span>Videos</span></label>
          <label class="fm-toggle-label"><input type="checkbox" data-fm-pop-bool="popIncludeVcf"${fState.popIncludeVcf ? " checked" : ""}${blockedNote ? " disabled" : ""}><span>.vcf contacts</span></label>
          <label class="fm-toggle-label"><input type="checkbox" data-fm-pop-bool="popIncludeContentContacts"${fState.popIncludeContentContacts ? " checked" : ""}${blockedNote ? " disabled" : ""}><span>Contacts provider</span></label>
        </div>
        <label class="fm-toggle-label fm-pop-confirm">
          <input type="checkbox" data-fm-pop-confirm${confirmed ? " checked" : ""}${blockedNote ? " disabled" : ""}>
          <span>I confirm this virtual phone is disposable and authorised for managed fixture writes and removal.</span>
        </label>
        <div class="fm-inline-row">
          <button type="button" class="fm-btn fm-btn-xs" data-fm-pop-preview${canPreview ? "" : " disabled"}>${busy === "preview" ? "Previewing…" : "Preview"}</button>
          <button type="button" class="fm-btn fm-btn-xs fm-btn-primary" data-fm-pop-execute${canExecute ? "" : " disabled"}>${busy === "execute" ? "Populating…" : "Populate"}</button>
          <button type="button" class="fm-btn fm-btn-xs" data-fm-pop-verify${canVerify ? "" : " disabled"}>${busy === "verify" ? "Verifying…" : "Verify"}</button>
          <button type="button" class="fm-btn fm-btn-xs fm-btn-danger" data-fm-pop-remove${canRemove ? "" : " disabled"}>${busy === "remove" ? "Removing…" : "Remove managed files"}</button>
        </div>
        ${preview ? `
          <div class="fm-pop-status">
            <div class="fm-inline-between"><strong>Preview plan</strong>${originPillHtml(preview.content_origin, esc)}</div>
            <div class="fm-inline-row">
              <span class="fm-pill">${esc(preview.file_count ?? 0)} files</span>
              <span class="fm-pill">${esc(formatBytes(preview.total_bytes || 0))}</span>
            </div>
          </div>` : ""}
        ${manifest && !removeRes ? `
          <div class="fm-pop-status">
            <div class="fm-inline-between"><strong>Staged manifest</strong>${originPillHtml(manifest.content_origin, esc)}</div>
            <span class="fm-pill is-good">${esc(manifest.summary_counts?.verified ?? 0)} verified</span>
          </div>` : ""}
        ${verifyRes ? `
          <div class="fm-pop-status">
            <div class="fm-inline-between">
              <strong>Verification result</strong>
              <span class="fm-pill ${verifyRes.transfer?.transfer_verified ? "is-good" : "is-bad"}">${verifyRes.transfer?.transfer_verified ? "SHA-256 verified" : "Check required"}</span>
            </div>
          </div>` : ""}
        ${removeRes ? `
          <div class="fm-pop-status">
            <strong>Managed files removed</strong>
            <span class="fm-muted">${esc(removeRes.removed_count ?? 0)} removed · ${esc(removeRes.orphan_mediastore_rows ?? 0)} orphan MediaStore rows</span>
          </div>` : ""}
      </div>`;
  }

  function renderProvisionSection(dev) {
    const kind = resolveDeviceKind(dev);
    const gen = deviceGeneration(dev);
    const isProtected = isProtectedAvd(dev);
    const showVirtualPopulate = kind === "virtual" && !isProtected;

    return `
      <div class="fm-card">
        <div class="fm-card-head">
          <h3>Generation reset</h3>
          <span class="fm-pill is-accent">Generation ${esc(gen)}</span>
        </div>
        <p class="fm-muted">Saves an immutable pre-reset JSON state record and advances this device to Generation ${esc(gen + 1)}. Physical handset data is not modified.</p>
        <div>
          <button type="button" class="fm-btn fm-btn-primary" data-fm-open-modal="reset-generation"${dev.archived ? " disabled" : ""}>Start fresh generation…</button>
        </div>
      </div>

      ${showVirtualPopulate ? renderDisposableProvisionCard(dev) : ""}

      <div class="fm-card">
        <div class="fm-card-head">
          <h3>${dev.archived ? "Restore device" : "Archive device"}</h3>
          ${availabilityPillHtml(dev.archived ? "archived" : dev.availability, esc)}
        </div>
        <p class="fm-muted">${dev.archived
          ? "Restores this device to the active inventory list with its full state history preserved."
          : "Hides this device from the default inventory view while keeping all records and audit logs intact."}</p>
        <div>
          <button type="button" class="fm-btn ${dev.archived ? "fm-btn-primary" : "fm-btn-danger"}" data-fm-toggle-archive="${esc(dev.id)}" data-fm-archived="${dev.archived ? "1" : "0"}">${dev.archived ? "Restore device" : "Archive device"}</button>
        </div>
      </div>`;
  }

  function renderDrillIn() {
    const dev = currentDevice();
    if (!dev) return renderDevicesOverview();
    const gen = deviceGeneration(dev);
    const hwSerial = dev.profile?.hardware_serial || (!looksLikeWirelessEndpoint(dev.serial) ? dev.serial : "") || dev.id;
    const counts = {
      apps: fState.appsReport?.apps?.length ?? (Array.isArray(dev.packages) ? dev.packages.length : null),
      accounts: fState.accounts.filter((a) => String(a.status || "").toLowerCase() !== "archived").length,
      "state-records": fState.snapshots.length,
      audit: fState.history.length,
    };
    const navHtml = DRILL_SECTIONS.map((s) => `
      <button type="button" class="fm-rail-btn" data-fm-section="${s.id}"${fState.drillSection === s.id ? ` aria-current="page"` : ""}>
        <span>${esc(s.label)}</span>
        ${counts[s.id] !== null && counts[s.id] !== undefined ? `<span class="fm-rail-count">${esc(counts[s.id])}</span>` : ""}
      </button>
    `).join("");

    let contentHtml = "";
    if (fState.drillSection === "overview") contentHtml = renderOverviewSection(dev);
    else if (fState.drillSection === "apps") contentHtml = renderAppsSection(dev);
    else if (fState.drillSection === "accounts") contentHtml = renderAccountsSection(dev);
    else if (fState.drillSection === "state-records") contentHtml = renderStateRecordsSection();
    else if (fState.drillSection === "audit") contentHtml = renderAuditSection();
    else if (fState.drillSection === "provision") contentHtml = renderProvisionSection(dev);

    return `
      <div class="fm-drill-wrap">
        <div class="fm-drill-header">
          <div class="fm-drill-header-left">
            <button type="button" class="fm-btn fm-btn-xs fm-btn-ghost" data-fm-back-devices>‹ Back to devices</button>
            <h2 class="fm-drill-title">${esc(dev.friendly_name || dev.model || dev.id)}</h2>
            ${resolveOperationalState(dev) !== "available" ? operationalStatePillHtml(resolveOperationalState(dev), esc) : ""}
            ${availabilityPillHtml(dev.archived ? "archived" : dev.availability, esc)}
            ${kindPillHtml(dev, esc)}
          </div>
          <div class="fm-drill-header-right">
            <span class="fm-pill is-accent">Generation ${esc(gen)}</span>
          </div>
        </div>
        <div class="fm-drill-body">
          <aside class="fm-rail" aria-label="Device sections">
            <div class="fm-rail-device-card">
              <div class="fm-svg-frame fm-svg-frame-lg">
                <img class="fm-device-svg" src="${esc(deviceSvgSrc(dev))}" alt="" data-fm-svg-fallback="1">
              </div>
              <div class="fm-rail-device-name">${esc(dev.friendly_name || dev.model || dev.id)}</div>
              <span class="fm-pill is-accent">Generation ${esc(gen)}</span>
              <span class="fm-serial-text" style="max-width:100%;" title="${esc(hwSerial)}">${esc(hwSerial)}</span>
            </div>
            <nav class="fm-rail-nav">${navHtml}</nav>
          </aside>
          <main class="fm-drill-main">${contentHtml}</main>
        </div>
      </div>`;
  }

  function renderLiveScreenSubTab() {
    const activeDevices = fState.devices.filter((d) => !d.archived);
    if (!activeDevices.length) {
      return `<div class="fm-card fm-empty">No active devices registered yet.</div>`;
    }
    const selId = fState.selectedDeviceId && activeDevices.some((d) => d.id === fState.selectedDeviceId)
      ? fState.selectedDeviceId
      : activeDevices[0].id;
    const selDev = activeDevices.find((d) => d.id === selId) || activeDevices[0];
    const nonce = fState.livePreviewNonce[selDev.id] || 0;
    const shotUrl = `/api/farm/devices/${encodeURIComponent(selDev.id)}/screenshot${nonce ? `?t=${nonce}` : ""}`;
    const screenStatus = fState.liveScreenState.url === shotUrl && fState.liveScreenState.status === "error"
      ? "error"
      : fState.liveScreenState.url === shotUrl && fState.liveScreenState.status === "loaded"
        ? "loaded"
        : "loading";
    const savedShots = fState.screenshotsByDevice[selDev.id] || [];

    const devBtns = activeDevices.map((d) => `
      <button type="button" class="fm-live-device-btn" data-fm-live-device="${esc(d.id)}" aria-pressed="${d.id === selDev.id}">
        <div class="fm-svg-frame fm-svg-frame-sm">
          <img class="fm-device-svg" src="${esc(deviceSvgSrc(d))}" alt="" data-fm-svg-fallback="1">
        </div>
        <div class="fm-dev-primary">
          <span class="fm-dev-name" style="font-size:12.5px;">${esc(d.friendly_name || d.model || d.id)}</span>
          <span class="fm-muted" style="font-size:11px;">${esc(d.availability || "offline")}</span>
        </div>
      </button>`).join("");

    const thumbsHtml = savedShots.length
      ? savedShots.map((s) => {
          const sid = s.id || s.shot_id;
          const imgSrc = `/api/farm/screenshots/${encodeURIComponent(sid)}`;
          return `
            <button type="button" class="fm-thumb-btn" data-fm-open-shot="${esc(imgSrc)}" data-fm-shot-label="${esc(formatShortIso(s.captured_at || s.created_at))}">
              <img src="${esc(imgSrc)}" alt="" loading="lazy">
              <span>${esc(formatShortIso(s.captured_at || s.created_at))}</span>
            </button>`;
        }).join("")
      : `<p class="fm-muted">No saved screenshots for this device yet.</p>`;

    return `
      <div class="fm-live-grid">
        <div class="fm-card">
          <div class="fm-card-head"><h3>Active devices</h3><span class="fm-muted">${esc(activeDevices.length)}</span></div>
          <div class="fm-list-stack">${devBtns}</div>
        </div>
        <div class="fm-card">
          <div class="fm-card-head">
            <div>
              <h3>${esc(selDev.friendly_name || selDev.id)}</h3>
              <span class="fm-muted">${esc(selDev.serial || "No serial")}</span>
            </div>
            <div class="fm-inline-row">
              <button type="button" class="fm-btn fm-btn-xs" data-fm-refresh-screen="${esc(selDev.id)}">Refresh screen</button>
              <button type="button" class="fm-btn fm-btn-xs fm-btn-primary" data-fm-save-screenshot="${esc(selDev.id)}"${fState.liveBusy ? " disabled" : ""}>${fState.liveBusy ? "Saving…" : "Capture screenshot (view only)"}</button>
            </div>
          </div>
          <div class="fm-screen-stage" data-fm-screen-stage data-fm-screen-url="${esc(shotUrl)}" data-fm-screen-state="${esc(screenStatus)}">
            <img class="fm-screen-img${screenStatus === "loading" ? " is-loading" : ""}"${screenStatus === "error" ? " hidden" : ` src="${esc(shotUrl)}"`} alt="Live screen preview" data-fm-screen-img="1">
            <div class="fm-screen-loading" data-fm-screen-loading${screenStatus === "loading" ? "" : " hidden"} role="status" aria-live="polite">
              ${SVG_ICONS.screenLoading}
              <p class="fm-screen-placeholder-title">Loading screen preview…</p>
            </div>
            <div class="fm-screen-placeholder" data-fm-screen-placeholder${screenStatus === "error" ? "" : " hidden"} role="status" aria-live="polite">
              ${SVG_ICONS.screenPlaceholder}
              <p class="fm-screen-placeholder-title">Screen capture unavailable</p>
              <p class="fm-screen-placeholder-sub">Tap Refresh to retry</p>
            </div>
          </div>
          <div>
            <strong style="font-size:12px;">Saved screenshots</strong>
            <div class="fm-thumb-strip">${thumbsHtml}</div>
          </div>
        </div>
      </div>`;
  }

  function renderLiveAppiumSubTab() {
    const dev = currentDevice();
    const devLease = dev ? fState.leases.find((l) => l.device_id === dev.id && l.status === "active") : null;
    const ports = fState.appium?.ports || [];
    const managedRange = fState.appium?.managed_port_range || { start: 4725, end: 4799 };

    const activeRows = fState.leases.length
      ? fState.leases.map((l) => {
          const target = fState.devices.find((d) => d.id === l.device_id);
          return `
            <tr>
              <td>${esc(target?.friendly_name || l.device_id)}</td>
              <td>${esc(l.owner)}</td>
              <td class="fm-mono">${esc(l.appium_port ?? "—")}</td>
              <td>${esc(formatShortIso(l.expires_at))}</td>
              <td><button type="button" class="fm-btn fm-btn-xs fm-btn-danger" data-fm-release-lease="${esc(l.id)}">Release</button></td>
            </tr>`;
        }).join("")
      : `<tr><td colspan="5" class="fm-empty">No active reservations.</td></tr>`;

    const portRows = ports.length
      ? ports.map((p) => {
          const ownership = p.ownership || (p.state === "managed" ? "managed" : p.state === "external" ? "external" : "none");
          const isManaged = ownership === "managed";
          const ownerPill = isManaged
            ? `<span class="fm-pill is-accent">Managed${p.managed_pid ? ` #${esc(p.managed_pid)}` : ""}</span>`
            : ownership === "external"
              ? `<span class="fm-pill is-warn">External</span>`
              : `<span class="fm-pill">—</span>`;
          return `
            <tr>
              <td class="fm-mono">${esc(p.port)}</td>
              <td>${ownerPill}</td>
              <td>${p.reachable ? (p.ready ? `<span class="fm-pill is-good">Ready</span>` : `<span class="fm-pill is-warn">Reachable</span>`) : `<span class="fm-pill">Not responding</span>`}</td>
              <td class="fm-mono">${esc(p.version || "—")}</td>
              <td>${isManaged
                ? `<button type="button" class="fm-btn fm-btn-xs fm-btn-danger" data-fm-appium-stop="${esc(p.port)}">Stop</button>`
                : ownership === "external"
                  ? `<span class="fm-muted">Protected</span>`
                  : `<span class="fm-muted">—</span>`}</td>
            </tr>`;
        }).join("")
      : `<tr><td colspan="5" class="fm-empty">No Appium ports reported yet.</td></tr>`;

    const advReservation = !dev
      ? `<p class="fm-muted">Select a device first to reserve or release it.</p>`
      : devLease
        ? `<div class="fm-inline-between">
             <span>Reserved by <strong>${esc(devLease.owner)}</strong> on port <span class="fm-mono">${esc(devLease.appium_port ?? "—")}</span> until ${esc(formatShortIso(devLease.expires_at))}</span>
             <button type="button" class="fm-btn fm-btn-xs fm-btn-danger" data-fm-release-lease="${esc(devLease.id)}">Release reservation</button>
           </div>`
        : `<form id="fm-lease-form" class="fm-inline-row">
             <input name="owner" class="fm-input" style="width:160px;" placeholder="Owner" value="practitioner">
             <input name="ttl_seconds" type="number" min="30" max="86400" class="fm-input" style="width:100px;" value="900" aria-label="Reservation duration seconds">
             <button type="submit" class="fm-btn fm-btn-xs fm-btn-primary"${dev.archived ? " disabled" : ""}>Reserve device</button>
           </form>`;

    return `
      <div class="fm-list-stack">
        <div class="fm-card">
          <div class="fm-card-head">
            <h3>Active connections</h3>
            <span class="fm-pill ${fState.appium?.any_reachable ? "is-good" : ""}">${fState.appium?.any_reachable ? "Appium online" : "Appium offline"}</span>
          </div>
          <div class="fm-table-scroll">
            <table class="fm-table">
              <thead><tr><th>Device</th><th>Owner</th><th>Port</th><th>Expires</th><th>Actions</th></tr></thead>
              <tbody>${activeRows}</tbody>
            </table>
          </div>
        </div>

        <div class="fm-card">
          <div class="fm-card-head">
            <h3>Appium port pool (${esc(fState.appium?.port_range?.start ?? 4723)}–${esc(fState.appium?.port_range?.end ?? 4799)})</h3>
            <button type="button" class="fm-btn fm-btn-xs" data-fm-probe-appium>Probe status</button>
          </div>
          <p class="fm-muted">Managed servers run strictly on ports ${esc(managedRange.start)}–${esc(managedRange.end)}. External Appium instances (such as 4723) remain protected.</p>
          <form id="fm-appium-start-form" class="fm-inline-row">
            <input name="port" type="number" min="${esc(managedRange.start)}" max="${esc(managedRange.end)}" class="fm-input" style="width:170px;" placeholder="Auto (${esc(managedRange.start)}–${esc(managedRange.end)})" aria-label="Managed Appium port">
            <button type="submit" class="fm-btn fm-btn-xs fm-btn-primary"${state.config?.preview ? ' disabled aria-describedby="fm-appium-preview-reason"' : ""}>Start managed Appium</button>
            ${state.config?.preview ? `<span id="fm-appium-preview-reason" class="fm-muted" style="font-size:11px;">Unavailable in preview mode.</span>` : ""}
          </form>
          <div class="fm-table-scroll">
            <table class="fm-table">
              <thead><tr><th>Port</th><th>Ownership</th><th>Status</th><th>Version</th><th>Control</th></tr></thead>
              <tbody>${portRows}</tbody>
            </table>
          </div>
        </div>

        <details class="fm-details fm-details-boxed">
          <summary>Advanced reservation controls</summary>
          <div class="fm-details-body">
            <div class="fm-inline-between">
              <strong style="font-size:12.5px;">Active reservation</strong>
              <button type="button" class="fm-btn fm-btn-xs" data-fm-reap-leases>Clear expired reservations</button>
            </div>
            ${advReservation}
          </div>
        </details>
      </div>`;
  }

  function renderQualificationPanel(displayHosts) {
    const report = fState.doctorReport;
    const hasReport = Boolean(report && Array.isArray(report.checks));
    const overallStatus = computeHonestOverallReadiness(report);
    const readiness = report?.readiness && typeof report.readiness === "object" ? report.readiness : {};

    const pillarCardsHtml = READINESS_PILLARS.map((p) => {
      const entry = readiness[p.key] || null;
      const st = hasReport ? String(entry?.status || "not_tested") : "not_tested";
      const blockingList = Array.isArray(entry?.blocking_checks) ? entry.blocking_checks : [];
      const summaryText = hasReport
        ? String(entry?.summary || "No detail supplied.")
        : "Run Doctor to inspect this dimension.";
      return `
        <div data-fm-readiness-pillar="${esc(p.key)}" data-fm-readiness-status="${esc(st)}" style="border:1px solid var(--fm-border);border-radius:var(--fm-radius-sm);background:var(--fm-bg-elevated);padding:9px 10px;display:flex;flex-direction:column;gap:5px;min-width:0;">
          <div class="fm-inline-between" style="gap:6px;">
            <strong style="font-size:12px;color:var(--fm-text);">${esc(p.label)}</strong>
            ${readinessPillHtml(st, esc)}
          </div>
          <span class="fm-muted" style="font-size:11.5px;line-height:1.35;overflow-wrap:anywhere;">${esc(summaryText)}</span>
          ${blockingList.length ? `<span class="fm-mono" style="font-size:10.5px;color:var(--fm-text-secondary);overflow-wrap:anywhere;">Blocking: ${esc(blockingList.join(", "))}</span>` : ""}
        </div>`;
    }).join("");

    const allChecks = hasReport ? report.checks : [];
    const nonPassingCount = allChecks.filter((c) => {
      const st = String(c?.status || "").toLowerCase();
      return st !== "passed" && st !== "not_applicable";
    }).length;
    const filteredChecks = allChecks.filter((c) => {
      const domain = String(c?.domain || "").toLowerCase();
      const status = String(c?.status || "").toLowerCase();
      if (fState.doctorDomainFilter !== "all" && domain !== fState.doctorDomainFilter) return false;
      if (fState.doctorStatusFilter !== "all") return status === fState.doctorStatusFilter;
      if (fState.doctorShowAllChecks) return true;
      return (status !== "passed" && status !== "not_applicable") || (Boolean(c?.blocking) && status !== "passed");
    });

    const domainOpts = DOCTOR_DOMAINS.map((d) => `<option value="${esc(d.id)}"${fState.doctorDomainFilter === d.id ? " selected" : ""}>${esc(d.label)}</option>`).join("");
    const statusOpts = DOCTOR_STATUSES.map((s) => `<option value="${esc(s.id)}"${fState.doctorStatusFilter === s.id ? " selected" : ""}>${esc(s.label)}</option>`).join("");

    const checkRowsHtml = filteredChecks.map((c) => {
      const st = String(c?.status || "unknown").toLowerCase();
      const rid = String(c?.remediation_id || "").trim();
      const eligible = c?.automation_eligible === true && Boolean(rid);
      const actionHtml = eligible
        ? `<div class="fm-inline-row" style="gap:4px;flex-wrap:wrap;">
            <button type="button" class="fm-btn fm-btn-xs" data-fm-remediate-preview="${esc(rid)}" data-fm-remediate-check="${esc(c.id)}"${fState.remediationBusyId ? " disabled" : ""}>Preview remediation</button>
            <button type="button" class="fm-btn fm-btn-xs fm-btn-primary" data-fm-remediate-confirm="${esc(rid)}" data-fm-remediate-check="${esc(c.id)}"${fState.remediationBusyId ? " disabled" : ""}>Apply (authorised)</button>
          </div>`
        : `<span class="fm-muted" style="font-size:11px;">${st === "passed" || st === "not_applicable" ? "None" : "Manual"}</span>`;
      return `
        <tr data-fm-doctor-check-row="${esc(c.id)}">
          <td style="vertical-align:top;min-width:130px;">
            <div style="display:flex;flex-direction:column;gap:3px;align-items:flex-start;">
              <span class="fm-mono">${esc(c.id || "Unknown")}</span>
              ${c.blocking ? `<span class="fm-pill is-warn">Blocking</span>` : `<span class="fm-muted" style="font-size:10.5px;">Optional</span>`}
            </div>
          </td>
          <td style="vertical-align:top;">${esc(c.domain === "ios" ? "iOS" : (c.domain ? c.domain.charAt(0).toUpperCase() + c.domain.slice(1) : "Unknown"))}</td>
          <td style="vertical-align:top;">${readinessPillHtml(st, esc, `data-fm-check-status="${esc(st)}"`)}</td>
          <td style="vertical-align:top;max-width:240px;overflow-wrap:anywhere;">
            <div style="font-size:11.5px;"><strong>Observed:</strong> <span class="fm-mono" style="white-space:pre-line;display:inline-block;vertical-align:top;">${esc(formatObservedValue(c.observed))}</span></div>
            <div class="fm-muted" style="font-size:11px;margin-top:2px;"><strong>Expected:</strong> ${esc(c.expected || "Not specified")}</div>
          </td>
          <td style="vertical-align:top;max-width:280px;overflow-wrap:anywhere;">
            <div style="font-size:11.5px;">${esc(c.explanation || "None")}</div>
            ${c.remediation ? `<div class="fm-muted" style="font-size:11px;margin-top:2px;">${esc(c.remediation)}</div>` : ""}
          </td>
          <td style="vertical-align:top;min-width:140px;">${actionHtml}</td>
        </tr>`;
    }).join("");

    const rem = fState.remediationResult;
    const remTone = rem
      ? (rem.status === "failed" || rem.status === "error"
        ? "is-bad"
        : (rem.status === "applied" || rem.status === "checked" || rem.status === "no_op")
          ? "is-good"
          : "is-accent")
      : "";
    const remBannerHtml = rem ? `
      <div class="fm-banner fm-banner-inline ${remTone}" data-fm-remediation-result role="status" style="align-items:flex-start;">
        <div style="display:flex;flex-direction:column;gap:3px;min-width:0;overflow-wrap:anywhere;">
          <strong>${esc(rem.dry_run ? "Remediation preview" : "Remediation result")}: <span class="fm-mono">${esc(rem.remediation_id || "")}</span> (${esc(rem.status || "unknown")})</strong>
          <span>${esc(rem.message || rem.summary || "Completed.")}</span>
          ${rem.rollback_hint ? `<span class="fm-muted" style="font-size:11px;">Rollback: ${esc(rem.rollback_hint)}</span>` : ""}
        </div>
        <button type="button" class="fm-btn fm-btn-xs" data-fm-dismiss-remediation>Dismiss</button>
      </div>` : "";

    const diag = fState.diagnosticsBundle;
    const diagSha = diag ? String(diag.bundle_sha256 || diag.sanitised_sha256 || "") : "";
    const diagPayload = diag ? (diag.bundle || diag) : null;
    const diagRedactions = diagPayload?.redaction_counts && typeof diagPayload.redaction_counts === "object"
      ? Object.entries(diagPayload.redaction_counts).map(([k, v]) => `${k}: ${v}`).join(", ")
      : "";
    const diagJsonText = diagPayload ? JSON.stringify(diagPayload, null, 2) : "";
    const diagHtml = diag ? `
      <div class="fm-banner fm-banner-inline is-accent" data-fm-diagnostics-bundle role="status" style="flex-direction:column;align-items:stretch;gap:6px;">
        <div class="fm-inline-between" style="flex-wrap:wrap;gap:6px;">
          <div style="display:flex;flex-direction:column;gap:2px;min-width:0;overflow-wrap:anywhere;">
            <strong>Sanitised diagnostics bundle ready</strong>
            <span class="fm-mono" style="font-size:11px;">SHA-256: ${esc(diagSha || "Unavailable")}</span>
            ${diagRedactions ? `<span class="fm-muted" style="font-size:11px;">Redacted fields: ${esc(diagRedactions)}</span>` : `<span class="fm-muted" style="font-size:11px;">No sensitive fields required redaction.</span>`}
          </div>
          <div class="fm-inline-row" style="gap:4px;flex-wrap:wrap;">
            <button type="button" class="fm-btn fm-btn-xs" data-fm-download-bundle>Download JSON</button>
            <button type="button" class="fm-btn fm-btn-xs" data-fm-copy-bundle-sha>Copy SHA-256</button>
            <button type="button" class="fm-btn fm-btn-xs" data-fm-copy-bundle-json>Copy JSON</button>
            <button type="button" class="fm-btn fm-btn-xs" data-fm-dismiss-bundle>Dismiss</button>
          </div>
        </div>
        <details class="fm-details">
          <summary>Preview sanitised JSON</summary>
          <pre class="fm-mono" style="margin:6px 0 0;max-height:220px;overflow:auto;padding:8px;background:var(--fm-bg-surface);border:1px solid var(--fm-border);border-radius:var(--fm-radius-sm);font-size:11px;white-space:pre-wrap;overflow-wrap:anywhere;">${esc(diagJsonText.slice(0, 12000))}${diagJsonText.length > 12000 ? "\n…(truncated in preview; use Download JSON for the full file)" : ""}</pre>
        </details>
      </div>` : "";

    const selHostId = fState.selectedReadinessHostId;
    const selHostObj = displayHosts.find((h) => h.id === selHostId);
    const cachedHostReadiness = selHostId ? fState.hostReadinessById[selHostId] : null;
    const fallbackQualReadiness = selHostObj?.qualification?.readiness && typeof selHostObj.qualification.readiness === "object"
      ? { host_id: selHostObj.id, qualification_state: selHostObj.qualification_state, pillars: selHostObj.qualification.readiness, constraints: selHostObj.qualification.constraints || [], tls_pinned: Boolean(selHostObj.tls_fingerprint_sha256), last_heartbeat_at: selHostObj.last_heartbeat_at || "" }
      : null;
    const hostDetail = cachedHostReadiness || fallbackQualReadiness;
    const hostDetailPillars = hostDetail?.pillars || hostDetail?.readiness || null;
    const hostDetailHtml = hostDetail && hostDetailPillars ? `
      <details class="fm-details fm-details-boxed" data-fm-host-readiness-details>
        <summary>Last host qualification: ${esc(selHostObj?.name || hostDetail.host_id)} (${esc(hostDetail.qualification_state || "unqualified")})</summary>
        <div class="fm-details-body">
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:6px;">
            ${HOST_READINESS_PILLARS.map((p) => {
              const entry = hostDetailPillars[p.key] || {};
              return `
                <div style="border:1px solid var(--fm-border);border-radius:var(--fm-radius-sm);background:var(--fm-bg-surface);padding:7px 9px;display:flex;flex-direction:column;gap:4px;min-width:0;">
                  <div class="fm-inline-between" style="gap:4px;">
                    <strong style="font-size:11.5px;">${esc(p.label)}</strong>
                    ${readinessPillHtml(entry.status || "not_tested", esc)}
                  </div>
                  <span class="fm-muted" style="font-size:11px;overflow-wrap:anywhere;">${esc(entry.summary || "Not tested yet.")}</span>
                </div>`;
            }).join("")}
          </div>
          <div class="fm-inline-row" style="gap:8px;flex-wrap:wrap;font-size:11px;">
            <span class="fm-muted">Last heartbeat: <span class="fm-mono">${esc(hostDetail.last_heartbeat_at || "None")}</span></span>
            <span class="fm-pill ${hostDetail.tls_pinned ? "is-good" : "is-muted"}">${hostDetail.tls_pinned ? "TLS pinned" : "No TLS pin"}</span>
          </div>
          ${Array.isArray(hostDetail.constraints) && hostDetail.constraints.length ? `<ul class="fm-readiness-list fm-muted">${hostDetail.constraints.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
        </div>
      </details>` : "";

    const onboardingRowsHtml = ONBOARDING_STEPS.map((s) => `
      <li style="display:flex;flex-direction:column;gap:2px;padding:4px 0;">
        <div class="fm-inline-row" style="gap:6px;flex-wrap:wrap;">
          <strong>${esc(s.num)}. ${esc(s.title)}</strong>
          <span class="fm-pill ${s.required ? "is-accent" : "is-muted"}">${s.required ? "Mandatory" : "Optional"}</span>
        </div>
        <span class="fm-muted" style="font-size:11.5px;">${esc(s.detail)}</span>
      </li>`).join("");

    return `
      <section class="fm-card" data-fm-qualification-panel aria-labelledby="fm-qual-panel-title">
        <div class="fm-card-head" style="gap:8px;">
          <div class="fm-inline-row" style="gap:8px;flex-wrap:wrap;">
            <h3 id="fm-qual-panel-title">Qualification &amp; onboarding</h3>
            ${readinessPillHtml(overallStatus, esc, 'data-fm-overall-readiness-pill=""')}
          </div>
          <div class="fm-inline-row" style="gap:6px;flex-wrap:wrap;">
            <button type="button" class="fm-btn fm-btn-xs fm-btn-primary" data-fm-run-doctor${fState.doctorLoading ? " disabled" : ""}>${fState.doctorLoading ? "Running Doctor…" : "Run Doctor"}</button>
            <button type="button" class="fm-btn fm-btn-xs" data-fm-export-diagnostics${fState.exportBusy ? " disabled" : ""}>${fState.exportBusy ? "Exporting…" : "Export sanitised diagnostics"}</button>
            <button type="button" class="fm-btn fm-btn-xs" data-fm-copy-tech-details>Copy technical details</button>
          </div>
        </div>
        <p class="fm-muted">Five independent readiness indicators for this workstation. Overall status never reads passed while any blocking check is failed, blocked, unknown, or not tested.</p>
        ${fState.doctorMessage ? `<div class="fm-banner fm-banner-inline ${bannerToneClass(fState.doctorMessageTone)}" role="status" data-fm-doctor-message>${esc(fState.doctorMessage)}</div>` : ""}
        <div data-fm-readiness-grid style="display:grid;grid-template-columns:repeat(auto-fit,minmax(175px,1fr));gap:8px;">
          ${pillarCardsHtml}
        </div>
        ${remBannerHtml}
        ${diagHtml}
        ${hostDetailHtml}
        <details class="fm-details fm-details-boxed" data-fm-doctor-checks-section${fState.doctorChecksOpen ? " open" : ""}>
          <summary>${hasReport ? `Doctor checks (${nonPassingCount} needing attention of ${allChecks.length} total)` : "Doctor checks (select Run Doctor to inspect all 43 checks)"}</summary>
          <div class="fm-details-body">
            ${hasReport ? `
              <div class="fm-inline-between" style="flex-wrap:wrap;gap:8px;">
                <div class="fm-inline-row" style="flex-wrap:wrap;gap:8px;">
                  <label class="fm-inline-row" style="gap:4px;font-size:11.5px;">Domain
                    <select class="fm-select" style="height:26px;font-size:11.5px;padding:0 6px;" data-fm-doctor-domain aria-label="Filter Doctor checks by domain">${domainOpts}</select>
                  </label>
                  <label class="fm-inline-row" style="gap:4px;font-size:11.5px;">Status
                    <select class="fm-select" style="height:26px;font-size:11.5px;padding:0 6px;" data-fm-doctor-status aria-label="Filter Doctor checks by status">${statusOpts}</select>
                  </label>
                  <label class="fm-toggle-label" style="font-size:11.5px;">
                    <input type="checkbox" data-fm-doctor-show-all${fState.doctorShowAllChecks ? " checked" : ""}>
                    Show all ${esc(allChecks.length)} checks
                  </label>
                </div>
                <span class="fm-muted" style="font-size:11px;">Showing ${esc(filteredChecks.length)} of ${esc(allChecks.length)} checks</span>
              </div>
              ${filteredChecks.length ? `
                <div class="fm-table-scroll">
                  <table class="fm-table">
                    <thead><tr><th>Check</th><th>Domain</th><th>Status</th><th>Observed / Expected</th><th>Guidance</th><th>Action</th></tr></thead>
                    <tbody>${checkRowsHtml}</tbody>
                  </table>
                </div>` : `<p class="fm-muted">No checks match the current filters. Turn on Show all ${esc(allChecks.length)} checks to inspect passing and not-applicable items.</p>`}
            ` : `<p class="fm-muted">No Doctor report loaded yet. Select <strong>Run Doctor</strong> to execute read-only checks without contacting connected phones.</p>`}
          </div>
        </details>
        <details class="fm-details fm-details-boxed" data-fm-onboarding-steps>
          <summary>Guided onboarding steps (9 steps: mandatory and optional)</summary>
          <div class="fm-details-body">
            <ol style="margin:0;padding-left:18px;display:flex;flex-direction:column;gap:4px;list-style:none;">
              ${onboardingRowsHtml}
            </ol>
          </div>
        </details>
        <details class="fm-details fm-details-boxed" data-fm-apple-signing-guide>
          <summary>Apple signing and WebDriverAgent guide (optional, physical iOS only)</summary>
          <div class="fm-details-body">
            <p class="fm-muted">Canvas does not modify Xcode, keychains, or Apple accounts. Complete these manual steps on the macOS execution host before qualifying physical iOS devices:</p>
            <ol class="fm-readiness-list" style="font-size:12px;">
              <li>Install Xcode on macOS, confirm selection with <span class="fm-mono">xcode-select -p</span>, and run <span class="fm-mono">xcodebuild -runFirstLaunch</span> if prompted.</li>
              <li>Inspect available signing identities with <span class="fm-mono">security find-identity -v -p codesigning</span>, then set your Apple Team ID and a unique WebDriverAgent bundle identifier in Xcode.</li>
              <li>Connect the iPhone by USB, turn on <strong>Developer Mode</strong> (<span class="fm-mono">Settings &gt; Privacy &amp; Security &gt; Developer Mode</span>), and trust both the macOS host and developer certificate on the handset.</li>
              <li>Note the <strong>7-day free-account expiry</strong>: signing profiles created with a free personal Apple ID expire after seven days and must be re-signed in Xcode. Paid Apple Developer Program membership avoids weekly expiry.</li>
              <li>Build WebDriverAgent for the target device and verify loopback health on port <span class="fm-mono">8100</span> before running <span class="fm-mono">puma_canvas.ios_smoke</span>.</li>
            </ol>
          </div>
        </details>
      </section>`;
  }

  function renderLiveHostsSubTab() {
    const hosts = Array.isArray(fState.hosts) ? fState.hosts : [];
    const hasLocal = hosts.some((h) => h.id === "local" || String(h.role || h.kind || "").toLowerCase() === "local" || h.is_local);
    const localRow = {
      name: "Local workstation",
      platform: "windows",
      endpoint_url: "http://127.0.0.1",
      status: fState.appium?.any_reachable ? "online" : "offline",
      qualification_state: "unqualified",
      capabilities: ["android_adb", "appium", "avd"],
    };
    const displayRows = hasLocal ? hosts : [localRow, ...hosts];

    const trs = displayRows.map((h) => {
      const capsText = Array.isArray(h.capabilities) ? h.capabilities.join(", ") : (h.capabilities || h.role || "None");
      const hostId = String(h.id || "local");
      const isQualifying = Boolean(h.id) && (fState.qualifyingHostId === hostId || String(h.qualification_state || "").toLowerCase() === "qualifying");
      const rawQState = isQualifying ? "qualifying" : (h.qualification_state || (String(h.status || "").toLowerCase() === "offline" ? "offline" : "unqualified"));
      const probeBtn = `<button type="button" class="fm-btn fm-btn-xs" data-fm-probe-host="${esc(hostId)}"${h.id ? "" : " disabled"}>Probe</button>`;
      const qualifyBtn = `<button type="button" class="fm-btn fm-btn-xs fm-btn-primary" data-fm-qualify-host="${esc(hostId)}"${h.id && !isQualifying ? "" : " disabled"}>${isQualifying ? "Qualifying…" : "Qualify"}</button>`;
      return `
      <tr data-fm-host-row="${esc(hostId)}">
        <td>
          <div class="fm-dev-primary">
            <span class="fm-dev-name">${esc(h.name || h.hostname || h.id || "Host")}</span>
            ${h.notes ? `<span class="fm-muted" style="font-size:11px;">${esc(h.notes)}</span>` : ""}
          </div>
        </td>
        <td>${esc(h.platform || h.os || "Unknown")}</td>
        <td class="fm-mono" style="overflow-wrap:anywhere;">${esc(h.endpoint_url || h.endpoint || h.address || h.host || "Local")}</td>
        <td>${availabilityPillHtml(h.status || (h.id === "local" ? "online" : "offline"), esc)}</td>
        <td>${hostQualificationPillHtml(rawQState, esc)}</td>
        <td style="max-width:200px;overflow-wrap:anywhere;">${esc(capsText || "None")}</td>
        <td><div class="fm-inline-row" style="gap:4px;flex-wrap:nowrap;">${probeBtn}${qualifyBtn}</div></td>
      </tr>`;
    }).join("");

    return `
      <div class="fm-card">
        <div class="fm-card-head">
          <h3>Hosts &amp; nodes</h3>
          <button type="button" class="fm-btn fm-btn-xs fm-btn-primary" data-fm-open-modal="add-host">+ Add host node…</button>
        </div>
        <p class="fm-muted">Tracks this workstation alongside remote execution nodes (for example, a Mac mini for iOS testing).</p>
        ${fState.hostsMessage ? `<div class="fm-banner fm-banner-inline ${bannerToneClass(fState.hostsMessageTone)}" data-fm-hosts-message role="status">${esc(fState.hostsMessage)}</div>` : ""}
        <div class="fm-table-scroll">
          <table class="fm-table">
            <thead><tr><th>Host</th><th>Platform</th><th>Address</th><th>Status</th><th>Qualification</th><th>Capabilities</th><th>Check</th></tr></thead>
            <tbody>${trs}</tbody>
          </table>
        </div>
      </div>
      ${renderQualificationPanel(displayRows)}`;
  }

  function renderLiveCanvasMiniView() {
    const run = resolveActiveCanvasRun();
    const vm = buildLiveCanvasRunVm(run);
    if (!vm) return "";
    return `
      <button type="button" class="fm-live-canvas-strip${vm.state === "paused" ? " is-paused" : ""}" data-fm-jump-canvas-run="${esc(vm.id)}" aria-label="Open active Canvas run ${esc(vm.scenarioName)}">
        <div class="fm-live-canvas-main">
          <div class="fm-live-canvas-head">
            <span class="fm-live-pulse${vm.state === "paused" ? " is-paused" : ""}" aria-hidden="true"></span>
            <span class="fm-live-canvas-title">${esc(vm.scenarioName)}</span>
            <span class="fm-pill ${vm.statusCls}">${esc(vm.statusLabel)}</span>
            ${vm.deviceLabel ? `<span class="fm-live-canvas-meta">${esc(vm.deviceLabel)}</span>` : ""}
            ${vm.elapsedText ? `<span class="fm-live-canvas-meta">${esc(vm.elapsedText)}</span>` : ""}
          </div>
          <div class="fm-live-canvas-progress-row">
            <div class="fm-live-progress" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${esc(vm.pct)}" aria-label="Scenario run progress">
              <div class="fm-live-progress-fill" style="width:${esc(vm.pct)}%"></div>
            </div>
            <span class="fm-live-canvas-step">${esc(vm.stepText)}</span>
            ${vm.currentStepLabel ? `<span class="fm-live-canvas-action" title="${esc(vm.currentStepLabel)}">${esc(vm.currentStepLabel)}</span>` : ""}
          </div>
        </div>
        <span class="fm-live-canvas-cta">Open in Canvas →</span>
      </button>`;
  }

  function renderLiveOpsSurface() {
    const subTabs = LIVE_SUBTABS.map((t) => `
      <button type="button" class="fm-seg-btn" data-fm-live-sub="${t.id}" aria-pressed="${fState.liveSubTab === t.id}">${esc(t.label)}</button>
    `).join("");
    let bodyHtml = "";
    if (fState.liveSubTab === "screen") bodyHtml = renderLiveScreenSubTab();
    else if (fState.liveSubTab === "appium") bodyHtml = renderLiveAppiumSubTab();
    else bodyHtml = renderLiveHostsSubTab();

    return `
      <div class="fm-stage-scroll">
        <div class="fm-list-stack">
          ${renderLiveCanvasMiniView()}
          <div class="fm-inline-between">
            <div class="fm-seg" role="group" aria-label="Live operations views">${subTabs}</div>
            <span class="fm-status-line">${esc(fState.appium?.any_reachable ? "Appium online" : "Appium offline")}</span>
          </div>
          ${bodyHtml}
        </div>
      </div>`;
  }

  function renderVirtualPhonesSurface() {
    if (!fState.avdAvailable) {
      return `
        <div class="fm-stage-scroll">
          <div class="fm-card">
            <div class="fm-card-head"><h3>Virtual phones</h3><span class="fm-pill">Unavailable</span></div>
            <p class="fm-muted">${esc(fState.avdMessage || "Virtual phone management is not enabled in this build.")}</p>
          </div>
        </div>`;
    }
    const rawSdk = fState.avdSdk || {};
    const sdk = rawSdk.sdk && typeof rawSdk.sdk === "object" ? rawSdk.sdk : rawSdk;
    const hostRes = (rawSdk.host_resources && typeof rawSdk.host_resources === "object")
      ? rawSdk.host_resources
      : (sdk.host_resources && typeof sdk.host_resources === "object" ? sdk.host_resources : {});
    const sysImages = (Array.isArray(sdk.system_images) ? sdk.system_images : [])
      .map((img) => {
        if (typeof img === "string") return { id: img, label: img };
        const id = String(img?.id || img?.package || img?.path || "");
        const api = img?.api_level ? `API ${img.api_level}` : "";
        const label = [id, api, img?.abi || ""].filter(Boolean).join(" · ");
        return { id, label };
      })
      .filter((x) => x.id);

    const toFiniteNum = (v) => (v === null || v === undefined || v === "" ? NaN : Number(v));
    const totalRamMb = toFiniteNum(
      hostRes.total_ram_mb ?? sdk.host_ram_total_mb ?? sdk.total_ram_mb ?? sdk.memory?.total_mb,
    );
    const freeRamMb = toFiniteNum(
      hostRes.available_ram_mb ?? sdk.host_ram_free_mb ?? sdk.available_ram_mb ?? sdk.memory?.available_mb,
    );
    const usedPctRaw = toFiniteNum(
      hostRes.used_ram_percent ?? sdk.used_ram_percent ?? sdk.memory?.used_percent,
    );
    const usedPct = Number.isFinite(usedPctRaw)
      ? Math.round(usedPctRaw)
      : (Number.isFinite(freeRamMb) && Number.isFinite(totalRamMb) && totalRamMb > 0
        ? Math.round(((totalRamMb - freeRamMb) / totalRamMb) * 100)
        : NaN);
    const usedSuffix = Number.isFinite(usedPct) ? ` (${usedPct}% used)` : "";
    const runningRamMb = fState.avds
      .filter((a) => a?.running || a?.state === "running")
      .reduce((sum, a) => sum + (Number(a?.ram_mb) || 0), 0);
    const ramSummary = Number.isFinite(freeRamMb) && Number.isFinite(totalRamMb) && totalRamMb > 0
      ? `${formatGbFromMb(freeRamMb)} free of ${formatGbFromMb(totalRamMb)}${usedSuffix}`
      : Number.isFinite(freeRamMb)
        ? `${formatGbFromMb(freeRamMb)} free${usedSuffix}`
        : runningRamMb > 0
          ? `${formatGbFromMb(runningRamMb)} assigned to running VMs`
          : "Unavailable";

    const createForm = fState.avdCreateOpen ? `
      <form id="fm-avd-create-form" class="fm-card" autocomplete="off">
        <div class="fm-card-head">
          <h3>Create isolated virtual phone</h3>
          <button type="button" class="fm-btn fm-btn-xs" data-fm-avd-create-toggle>Cancel</button>
        </div>
        <div class="fm-form-grid">
          <label class="fm-field">Virtual phone name
            <input name="name" class="fm-input" required pattern="[A-Za-z0-9._-]{1,64}" placeholder="lab_phone_api34">
          </label>
          <label class="fm-field">Installed system image
            ${sysImages.length && !fState.avdCustomImage ? `
              <select name="system_image" class="fm-select">
                ${sysImages.map((img) => `<option value="${esc(img.id)}">${esc(img.label)}</option>`).join("")}
              </select>` : `
              <input name="system_image" class="fm-input fm-mono" required placeholder="system-images;android-34;google_apis;x86_64" value="${esc(sysImages[0]?.id || "")}">`}
          </label>
        </div>
        <div class="fm-inline-between">
          ${sysImages.length ? `
            <label class="fm-toggle-label">
              <input type="checkbox" id="fm-avd-custom-img"${fState.avdCustomImage ? " checked" : ""}>
              <span>Enter custom image ID</span>
            </label>` : `<span></span>`}
          <div class="fm-inline-row">
            <button type="button" class="fm-btn fm-btn-xs" data-fm-avd-create-toggle>Cancel</button>
            <button type="submit" class="fm-btn fm-btn-xs fm-btn-primary">Create virtual phone</button>
          </div>
        </div>
      </form>` : "";

    const avdCards = fState.avds.length
      ? fState.avds.map((avd, idx) => {
          const name = typeof avd === "string" ? avd : String(avd.name || "");
          const isProtected = isProtectedAvd(avd) || isProtectedAvdName(name);
          const running = Boolean(avd?.running || avd?.state === "running");
          const cpVal = fState.avdSnapInputs[name] || "";
          const cps = Array.isArray(fState.avdSnapshots[name]) ? fState.avdSnapshots[name] : null;
          const reasonId = `fm-avd-reason-${idx}`;
          const disabledReason = isProtected
            ? "Protected baseline emulator — start, stop, and checkpoint actions are locked."
            : (running ? "Virtual phone is already running." : "Virtual phone is not currently running.");
          return `
            <article class="fm-avd-card${isProtected ? " is-protected" : ""}">
              <div class="fm-inline-between">
                <div class="fm-inline-row">
                  <div class="fm-svg-frame fm-svg-frame-sm">
                    <img class="fm-device-svg" src="/assets/devices/virtual-phone.svg" alt="" data-fm-svg-fallback="1">
                  </div>
                  <div class="fm-dev-primary">
                    <strong class="fm-mono">${esc(name)}</strong>
                    <span class="fm-muted" style="font-size:11px;">${esc([avd.target, avd.api_level ? `API ${avd.api_level}` : "", avd.ram_mb ? formatGbFromMb(avd.ram_mb) : ""].filter(Boolean).join(" · ") || "Android virtual device")}</span>
                  </div>
                </div>
                <div class="fm-inline-row">
                  ${isProtected ? `<span class="fm-pill is-warn">Protected baseline</span>` : `<span class="fm-pill">Isolated</span>`}
                  ${running ? `<span class="fm-pill is-good">Running</span>` : `<span class="fm-pill">Stopped</span>`}
                </div>
              </div>
              <div class="fm-inline-between">
                <span class="fm-muted" style="font-size:11px;">${esc(avd.serial || (isProtected ? "Excluded from reset and cleanup" : "Disposable instance"))}</span>
                <div class="fm-inline-row">
                  <button type="button" class="fm-btn fm-btn-xs" data-fm-avd-start="${esc(name)}"${running || isProtected ? ` disabled aria-describedby="${reasonId}"` : ""}>Start</button>
                  <button type="button" class="fm-btn fm-btn-xs fm-btn-danger" data-fm-avd-stop="${esc(name)}"${!running || isProtected ? ` disabled aria-describedby="${reasonId}"` : ""}>Stop</button>
                </div>
              </div>
              <div class="fm-inline-row">
                <input type="text" class="fm-input" style="flex:1 1 120px;height:25px;" data-fm-avd-snap-input="${esc(name)}" value="${esc(cpVal)}" placeholder="VM checkpoint name">
                <button type="button" class="fm-btn fm-btn-xs" data-fm-avd-snap-save="${esc(name)}"${isProtected || !running ? ` disabled aria-describedby="${reasonId}"` : ""}>Save checkpoint</button>
                <button type="button" class="fm-btn fm-btn-xs" data-fm-avd-snap-restore="${esc(name)}"${isProtected || !running ? ` disabled aria-describedby="${reasonId}"` : ""}>Restore checkpoint</button>
                <button type="button" class="fm-btn fm-btn-xs" data-fm-avd-snap-list="${esc(name)}">List</button>
              </div>
              <span id="${reasonId}" class="fm-muted" style="font-size:11px;">${esc(disabledReason)}</span>
              ${cps ? `<div class="fm-muted" style="font-size:11.5px;">VM checkpoints: ${cps.length ? esc(cps.map((x) => (typeof x === "string" ? x : (x?.tag || x?.name || x?.id || ""))).filter(Boolean).join(", ")) : "None saved"}</div>` : ""}
            </article>`;
        }).join("")
      : `<div class="fm-card fm-empty">${esc(fState.avdMessage || "No virtual phones found.")}</div>`;

    return `
      <div class="fm-stage-scroll">
        <div class="fm-list-stack">
          <div class="fm-card">
            <div class="fm-card-head">
              <h3>Virtual phones &amp; SDK tooling</h3>
              <div class="fm-inline-row">
                <button type="button" class="fm-btn fm-btn-xs" data-fm-avd-refresh${fState.avdLoading ? " disabled" : ""}>${fState.avdLoading ? "Refreshing…" : "Refresh"}</button>
                <button type="button" class="fm-btn fm-btn-xs fm-btn-primary" data-fm-avd-create-toggle>+ Create virtual phone</button>
              </div>
            </div>
            <div class="fm-kv-row">
              <div class="fm-dl-item"><dt>Android SDK</dt><dd>${esc(sdk.sdk_root || (sdk.found ? "Detected" : "Not detected"))}</dd></div>
              <div class="fm-dl-item"><dt>Host RAM headroom</dt><dd>${esc(ramSummary)}</dd></div>
              <div class="fm-dl-item"><dt>Installed system images</dt><dd>${esc(sysImages.length)}</dd></div>
              <div class="fm-dl-item"><dt>Emulator binary</dt><dd>${esc(sdk.emulator_available ? "Available" : "Missing")}</dd></div>
            </div>
            <p class="fm-muted">'Medium_Phone_API_35' is protected as a read-only baseline and excluded from disposable cleanup.</p>
          </div>
          ${createForm}
          <div class="fm-avd-grid">${avdCards}</div>
        </div>
      </div>`;
  }

  function renderModal() {
    const m = fState.modal;
    if (!m) return "";
    const dev = currentDevice();

    if (m.type === "edit-phone" && dev) {
      const p = mergeProfile(dev, fState.deviceProfile);
      return `
        <div class="fm-modal-backdrop" data-fm-close-modal-backdrop>
          <form id="fm-modal-phone-form" class="fm-modal is-wide" role="dialog" aria-modal="true" aria-label="Edit phone information" autocomplete="off">
            <div class="fm-modal-head">
              <h2>Edit phone information</h2>
              <button type="button" class="fm-btn fm-btn-xs" data-fm-close-modal>Cancel</button>
            </div>
            <div class="fm-modal-body">
              <div class="fm-form-grid-3">
                <label class="fm-field">Make<input name="make" class="fm-input" value="${esc(p.make)}"></label>
                <label class="fm-field">Model<input name="model" class="fm-input" value="${esc(p.model)}"></label>
                <label class="fm-field">Variant<input name="model_variant" class="fm-input" value="${esc(p.model_variant)}"></label>
                <label class="fm-field">Order / SKU<input name="order_number" class="fm-input fm-mono" value="${esc(p.order_number)}"></label>
                <label class="fm-field">RAM (GB)<input name="ram_gb" type="number" step="0.5" min="0" class="fm-input" value="${esc(p.ram_gb)}"></label>
                <label class="fm-field">Total storage (GB)<input name="storage_total_gb" type="number" step="0.5" min="0" class="fm-input" value="${esc(p.storage_total_gb)}"></label>
                <label class="fm-field">Free storage (MB)<input name="storage_free_mb" type="number" min="0" class="fm-input" value="${esc(p.storage_free_mb)}"></label>
                <label class="fm-field">Carrier<input name="carrier" class="fm-input" value="${esc(p.carrier)}"></label>
                <label class="fm-field">Carrier 2<input name="carrier_2" class="fm-input" value="${esc(p.carrier_2)}"></label>
                <label class="fm-field">Phone number<input name="phone_number" class="fm-input fm-mono" value="${esc(p.phone_number)}"></label>
                <label class="fm-field">Phone number 2<input name="phone_number_2" class="fm-input fm-mono" value="${esc(p.phone_number_2)}"></label>
                <label class="fm-field">IMEI<input name="imei" class="fm-input fm-mono" value="${esc(p.imei)}"></label>
                <label class="fm-field">IMEI 2<input name="imei_2" class="fm-input fm-mono" value="${esc(p.imei_2)}"></label>
                <label class="fm-field">Hardware serial<input name="hardware_serial" class="fm-input fm-mono" value="${esc(p.hardware_serial)}"></label>
                <label class="fm-field">Wireless endpoint<input name="wireless_endpoint" class="fm-input fm-mono" value="${esc(p.wireless_endpoint)}" placeholder="192.168.1.40:5555"></label>
                <label class="fm-field">Wi-Fi MAC<input name="wifi_mac" class="fm-input fm-mono" value="${esc(p.wifi_mac)}"></label>
                <label class="fm-field">Bluetooth MAC<input name="bt_mac" class="fm-input fm-mono" value="${esc(p.bt_mac)}"></label>
                <label class="fm-field">Architecture<input name="architecture" class="fm-input fm-mono" value="${esc(p.architecture)}" placeholder="arm64-v8a"></label>
                <label class="fm-field">Bootloader<input name="bootloader_state" class="fm-input" value="${esc(p.bootloader_state)}" placeholder="green / locked"></label>
                <label class="fm-field">Root status<input name="root_status" class="fm-input" value="${esc(p.root_status)}" placeholder="unrooted"></label>
              </div>
            </div>
            <div class="fm-modal-foot">
              <button type="button" class="fm-btn" data-fm-close-modal>Cancel</button>
              <button type="submit" class="fm-btn fm-btn-primary">Save changes</button>
            </div>
          </form>
        </div>`;
    }

    if (m.type === "edit-os" && dev) {
      const p = mergeProfile(dev, fState.deviceProfile);
      return `
        <div class="fm-modal-backdrop" data-fm-close-modal-backdrop>
          <form id="fm-modal-os-form" class="fm-modal is-wide" role="dialog" aria-modal="true" aria-label="Edit OS and primary account" autocomplete="off">
            <div class="fm-modal-head">
              <h2>Edit OS &amp; primary account</h2>
              <button type="button" class="fm-btn fm-btn-xs" data-fm-close-modal>Cancel</button>
            </div>
            <div class="fm-modal-body">
              <div class="fm-form-grid">
                <label class="fm-field">Platform
                  <select name="platform" class="fm-select">
                    <option value="android"${p.platform !== "ios" ? " selected" : ""}>Android</option>
                    <option value="ios"${p.platform === "ios" ? " selected" : ""}>iOS</option>
                  </select>
                </label>
                <label class="fm-field">OS version<input name="os_version" class="fm-input fm-mono" value="${esc(p.os_version)}"></label>
                <label class="fm-field fm-field-wide">Build number<input name="os_build" class="fm-input fm-mono" value="${esc(p.os_build)}"></label>
                <label class="fm-field">Security patch<input name="security_patch" class="fm-input fm-mono" value="${esc(p.security_patch)}" placeholder="2026-11-05"></label>
                <label class="fm-field">Locale<input name="locale" class="fm-input fm-mono" value="${esc(p.locale)}" placeholder="en-GB"></label>
                <label class="fm-field fm-field-wide">Timezone
                  <select name="timezone" class="fm-select">${timezoneOptionsHtml(p.timezone)}</select>
                </label>
                <label class="fm-field">Screen lock type<input name="screen_lock_type" class="fm-input" value="${esc(p.screen_lock_type)}" placeholder="PIN (vaulted)"></label>
                <label class="fm-field">Vault reference<input name="vault_reference" class="fm-input fm-mono" value="${esc(p.vault_reference)}" placeholder="vault://lab/phone-01"></label>
                <label class="fm-field fm-field-wide">Primary Google / Apple account email<input name="primary_account_email" type="email" class="fm-input fm-mono" value="${esc(p.primary_account_email)}"></label>
                <label class="fm-field">Display name<input name="primary_account_display_name" class="fm-input" value="${esc(p.primary_account_display_name)}"></label>
                <label class="fm-field">Account added date &amp; time<input name="primary_account_added_at" type="datetime-local" class="fm-input" value="${esc(toDatetimeLocalValue(p.primary_account_added_at))}"></label>
                <label class="fm-field fm-field-wide">Notes<textarea name="notes" class="fm-textarea" rows="3" maxlength="1200">${esc(p.notes)}</textarea></label>
              </div>
            </div>
            <div class="fm-modal-foot">
              <button type="button" class="fm-btn" data-fm-close-modal>Cancel</button>
              <button type="submit" class="fm-btn fm-btn-primary">Save changes</button>
            </div>
          </form>
        </div>`;
    }

    if (m.type === "edit-app" && m.app) {
      const a = m.app;
      return `
        <div class="fm-modal-backdrop" data-fm-close-modal-backdrop>
          <form id="fm-modal-app-form" class="fm-modal" role="dialog" aria-modal="true" aria-label="Edit app metadata" autocomplete="off">
            <div class="fm-modal-head">
              <h2>Edit app details — ${esc(a.name || a.package_name)}</h2>
              <button type="button" class="fm-btn fm-btn-xs" data-fm-close-modal>Cancel</button>
            </div>
            <div class="fm-modal-body">
              <div class="fm-muted fm-mono">${esc(a.package_name || a.app_id)}</div>
              <div class="fm-form-grid">
                <label class="fm-field">Manual install date &amp; time
                  <input name="manual_install_at" type="datetime-local" class="fm-input" value="${esc(toDatetimeLocalValue(a.manual_install_at || a.last_update_at || a.first_install_at))}">
                </label>
                <label class="fm-field">Account username
                  <input name="account_username" class="fm-input" value="${esc(a.account_username || "")}">
                </label>
                <label class="fm-field">Account display name
                  <input name="account_display_name" class="fm-input" value="${esc(a.account_display_name || "")}">
                </label>
                <label class="fm-field">Account email
                  <input name="account_email" type="email" class="fm-input" value="${esc(a.account_email || "")}">
                </label>
                <label class="fm-field fm-field-wide">Notes
                  <textarea name="notes" class="fm-textarea" rows="3" maxlength="1000">${esc(a.notes || "")}</textarea>
                </label>
              </div>
            </div>
            <div class="fm-modal-foot">
              <button type="button" class="fm-btn" data-fm-close-modal>Cancel</button>
              <button type="submit" class="fm-btn fm-btn-primary">Save app details</button>
            </div>
          </form>
        </div>`;
    }

    if (m.type === "report-puma" && m.draft) {
      const md = `# ${m.draft.title}\n\n${m.draft.body}`;
      return `
        <div class="fm-modal-backdrop" data-fm-close-modal-backdrop>
          <div class="fm-modal" role="dialog" aria-modal="true" aria-label="Report compatibility issue to PUMA">
            <div class="fm-modal-head">
              <h2>Report to PUMA</h2>
              <button type="button" class="fm-btn fm-btn-xs" data-fm-close-modal>Close</button>
            </div>
            <div class="fm-modal-body">
              <p class="fm-muted">Copy this Markdown draft to open an upstream compatibility issue. Serial numbers, IMEI values, phone numbers, and account details are omitted.</p>
              <textarea id="fm-issue-markdown" class="fm-textarea fm-mono" rows="13" readonly>${esc(md)}</textarea>
            </div>
            <div class="fm-modal-foot">
              <button type="button" class="fm-btn" data-fm-close-modal>Close</button>
              <button type="button" class="fm-btn fm-btn-primary" data-fm-copy-issue>Copy Markdown</button>
            </div>
          </div>
        </div>`;
    }

    if (m.type === "reset-generation" && dev) {
      const gen = deviceGeneration(dev);
      const rr = fState.resetReadiness;
      const matchesDev = rr.deviceId === dev.id;
      const isLoading = !matchesDev || rr.loading;
      const rrError = matchesDev ? rr.error : "";
      const data = matchesDev ? rr.data : null;
      const blockers = Array.isArray(data?.blockers) ? data.blockers : [];
      const warnings = Array.isArray(data?.warnings) ? data.warnings : [];
      const hasBlockers = Boolean(data && (data.ready_to_reset === false || blockers.length > 0));
      const canConfirm = Boolean(!isLoading && !rrError && data && !hasBlockers);
      const leaseCount = Array.isArray(data?.active_leases) ? data.active_leases.length : 0;
      const runCount = Array.isArray(data?.active_runs) ? data.active_runs.length : 0;
      const accountCount = Array.isArray(data?.active_accounts) ? data.active_accounts.length : 0;

      let readinessHtml = "";
      if (isLoading) {
        readinessHtml = `<div class="fm-readiness-box" role="status"><span>Checking active reservations, running scenarios, and recorded accounts…</span></div>`;
      } else if (rrError) {
        readinessHtml = `
          <div class="fm-readiness-box is-bad" role="alert">
            <div class="fm-readiness-head">
              <span>Could not verify reset readiness</span>
              <button type="button" class="fm-btn fm-btn-xs" data-fm-retry-reset-readiness>Retry check</button>
            </div>
            <span>${esc(rrError)}</span>
          </div>`;
      } else {
        const parts = [];
        if (hasBlockers) {
          const metaBits = [];
          if (leaseCount > 0) metaBits.push(`${leaseCount} active reservation${leaseCount === 1 ? "" : "s"}`);
          if (runCount > 0) metaBits.push(`${runCount} running scenario${runCount === 1 ? "" : "s"}`);
          parts.push(`
            <div class="fm-readiness-box is-bad" role="alert">
              <div class="fm-readiness-head">
                <span>Blockers</span>
                ${metaBits.length ? `<span class="fm-pill is-bad">${esc(metaBits.join(" · "))}</span>` : ""}
              </div>
              <ul class="fm-readiness-list">
                ${(blockers.length ? blockers : [{ message: "Device is not ready to reset yet. Clear active work first." }]).map((b) => `<li>${esc(b?.message || b?.code || "Blocked")}</li>`).join("")}
              </ul>
            </div>`);
        }
        if (warnings.length) {
          parts.push(`
            <div class="fm-readiness-box is-warn" role="status">
              <div class="fm-readiness-head">
                <span>Warnings (non-blocking)</span>
                ${accountCount > 0 ? `<span class="fm-pill is-warn">${esc(accountCount)} recorded account${accountCount === 1 ? "" : "s"}</span>` : ""}
              </div>
              <ul class="fm-readiness-list">
                ${warnings.map((w) => `<li>${esc(w?.message || w?.code || "Check before resetting")}</li>`).join("")}
              </ul>
            </div>`);
        }
        if (!hasBlockers && !warnings.length) {
          parts.push(`
            <div class="fm-readiness-box is-good" role="status">
              <div class="fm-readiness-head"><span>Ready to reset</span></div>
              <span>No active reservations, running scenarios, or recorded account warnings found.</span>
            </div>`);
        }
        readinessHtml = parts.join("");
      }

      return `
        <div class="fm-modal-backdrop" data-fm-close-modal-backdrop>
          <form id="fm-modal-reset-form" class="fm-modal" role="dialog" aria-modal="true" aria-label="Start fresh generation" autocomplete="off">
            <div class="fm-modal-head">
              <h2>Start fresh generation</h2>
              <button type="button" class="fm-btn fm-btn-xs" data-fm-close-modal>Cancel</button>
            </div>
            <div class="fm-modal-body">
              <p class="fm-muted">Automatically saves an immutable 'Pre-reset generation' JSON state record for Generation ${esc(gen)}, then advances <strong>${esc(dev.friendly_name || dev.id)}</strong> to <strong>Generation ${esc(gen + 1)}</strong>. Nothing on the physical phone is erased.</p>
              ${readinessHtml}
              <label class="fm-field">Reason or note (optional)
                <input name="notes" class="fm-input" maxlength="400" placeholder="Handset factory reset completed before new study">
              </label>
              <label class="fm-toggle-label">
                <input type="checkbox" name="clear_accounts">
                <span>Clear recorded app accounts and carrier details after saving the pre-reset state record</span>
              </label>
            </div>
            <div class="fm-modal-foot">
              <button type="button" class="fm-btn" data-fm-close-modal>Cancel</button>
              <button type="submit" class="fm-btn fm-btn-primary"${canConfirm && !fState.resetSubmitting ? "" : " disabled"}>${fState.resetSubmitting ? "Advancing…" : `Advance to Generation ${esc(gen + 1)}`}</button>
            </div>
          </form>
        </div>`;
    }

    if (m.type === "add-host") {
      return `
        <div class="fm-modal-backdrop" data-fm-close-modal-backdrop>
          <form id="fm-modal-host-form" class="fm-modal" role="dialog" aria-modal="true" aria-label="Add host node" autocomplete="off">
            <div class="fm-modal-head">
              <h2>Add host node</h2>
              <button type="button" class="fm-btn fm-btn-xs" data-fm-close-modal>Cancel</button>
            </div>
            <div class="fm-modal-body">
              <div class="fm-form-grid">
                <label class="fm-field">Host name<input name="name" class="fm-input" required placeholder="Lab Mac mini (iOS)"></label>
                <label class="fm-field">Platform<input name="platform" class="fm-input" required placeholder="macos"></label>
                <label class="fm-field">Endpoint URL<input name="endpoint_url" class="fm-input fm-mono" placeholder="https://mac-node.local:8443"><span class="fm-muted" style="font-size:10.5px;">Use https:// for remote hosts. Plain http:// is restricted to loopback (127.0.0.1, ::1, localhost).</span></label>
                <label class="fm-field">Status
                  <select name="status" class="fm-select">
                    <option value="planned">Planned</option>
                    <option value="offline">Offline</option>
                    <option value="online">Online</option>
                  </select>
                </label>
                <label class="fm-field fm-field-wide">Capabilities (comma-separated)<input name="capabilities" class="fm-input" placeholder="ios_wda, appium"></label>
                <label class="fm-field fm-field-wide">Notes<input name="notes" class="fm-input" placeholder="Optional hardware notes"></label>
              </div>
            </div>
            <div class="fm-modal-foot">
              <button type="button" class="fm-btn" data-fm-close-modal>Cancel</button>
              <button type="submit" class="fm-btn fm-btn-primary">Save host node</button>
            </div>
          </form>
        </div>`;
    }

    if (m.type === "confirm-remediation" && m.remediationId) {
      const preview = fState.remediationPreviewById[m.remediationId] || null;
      const busy = Boolean(fState.remediationBusyId);
      return `
        <div class="fm-modal-backdrop" data-fm-close-modal-backdrop>
          <div class="fm-modal" role="dialog" aria-modal="true" aria-label="Confirm authorised remediation" data-fm-remediation-modal>
            <div class="fm-modal-head">
              <h2>Confirm authorised remediation</h2>
              <button type="button" class="fm-btn fm-btn-xs" data-fm-close-modal${busy ? " disabled" : ""}>Cancel</button>
            </div>
            <div class="fm-modal-body" style="display:flex;flex-direction:column;gap:8px;">
              <p class="fm-muted">You are about to authorise a scoped Doctor remediation action. The attempt and outcome are logged to <span class="fm-mono">doctor_remediation.jsonl</span>.</p>
              <div class="fm-kv-row"><span class="fm-muted">Remediation ID</span><strong class="fm-mono">${esc(m.remediationId)}</strong></div>
              ${m.checkId ? `<div class="fm-kv-row"><span class="fm-muted">Triggered by check</span><span class="fm-mono">${esc(m.checkId)}</span></div>` : ""}
              ${preview ? `
                <div class="fm-banner fm-banner-inline is-accent" style="flex-direction:column;align-items:flex-start;gap:3px;">
                  <strong>Dry-run preview (${esc(preview.status || "dry_run")})</strong>
                  <span>${esc(preview.message || preview.summary || "No changes reported.")}</span>
                  ${preview.rollback_hint ? `<span class="fm-muted" style="font-size:11px;">Rollback: ${esc(preview.rollback_hint)}</span>` : ""}
                </div>` : `<p class="fm-muted" style="font-size:11.5px;">Select <strong>Preview only (dry run)</strong> first to inspect planned changes and obtain a scoped approval token before applying.</p>`}
            </div>
            <div class="fm-modal-foot">
              <button type="button" class="fm-btn" data-fm-close-modal${busy ? " disabled" : ""}>Cancel</button>
              <button type="button" class="fm-btn" data-fm-remediate-preview="${esc(m.remediationId)}" data-fm-remediate-check="${esc(m.checkId || "")}"${busy ? " disabled" : ""}>${busy ? "Working…" : "Preview only (dry run)"}</button>
              <button type="button" class="fm-btn fm-btn-primary" data-fm-remediate-apply="${esc(m.remediationId)}" data-fm-remediate-check="${esc(m.checkId || "")}"${busy ? " disabled" : ""}>${busy ? "Applying…" : "Authorise and apply"}</button>
            </div>
          </div>
        </div>`;
    }

    if (m.type === "lightbox" && m.src) {
      return `
        <div class="fm-modal-backdrop" data-fm-close-modal-backdrop>
          <div class="fm-modal is-wide" role="dialog" aria-modal="true" aria-label="Saved screenshot">
            <div class="fm-modal-head">
              <h2>Screenshot — ${esc(m.label || "Saved view")}</h2>
              <button type="button" class="fm-btn fm-btn-xs" data-fm-close-modal>Close</button>
            </div>
            <div class="fm-modal-body">
              <img class="fm-lightbox-img" src="${esc(m.src)}" alt="Saved device screenshot">
            </div>
          </div>
        </div>`;
    }

    return "";
  }

  let liveScreenTimer = null;

  function render() {
    const mount = getMount();
    if (!mount) return;
    syncTheme();
    const bannerHtml = fState.error
      ? `<div class="fm-banner is-bad" role="alert"><span>${esc(fState.error)}</span><button type="button" class="fm-btn fm-btn-xs" data-fm-dismiss-error>Dismiss</button></div>`
      : fState.warnings.length
        ? `<div class="fm-banner is-warn" role="status"><span>${esc(fState.warnings.join(" · "))}</span><button type="button" class="fm-btn fm-btn-xs" data-fm-dismiss-warnings>Dismiss</button></div>`
        : "";

    let mainHtml = "";
    if (fState.surface === "devices") {
      mainHtml = fState.drillDeviceId ? renderDrillIn() : renderDevicesOverview();
    } else if (fState.surface === "live-ops") {
      mainHtml = renderLiveOpsSurface();
    } else {
      mainHtml = renderVirtualPhonesSurface();
    }

    mount.innerHTML = `
      ${renderTopBar()}
      ${renderFilterBar()}
      ${bannerHtml}
      ${renderRegisterDrawer()}
      ${mainHtml}
      ${renderModal()}`;
    syncLiveScreenPreview(mount);
  }

  function clearLiveScreenTimer() {
    if (liveScreenTimer !== null) {
      clearTimeout(liveScreenTimer);
      liveScreenTimer = null;
    }
  }

  function setLiveScreenStageState(stage, nextState) {
    const img = stage.querySelector("[data-fm-screen-img]");
    const loadingEl = stage.querySelector("[data-fm-screen-loading]");
    const placeholderEl = stage.querySelector("[data-fm-screen-placeholder]");
    const url = stage.dataset.fmScreenUrl || "";
    stage.dataset.fmScreenState = nextState;
    if (nextState === "loaded") {
      clearLiveScreenTimer();
      fState.liveScreenState = { url, status: "loaded" };
      if (img) {
        img.hidden = false;
        img.classList.remove("is-loading");
      }
      if (loadingEl) loadingEl.hidden = true;
      if (placeholderEl) placeholderEl.hidden = true;
    } else if (nextState === "error") {
      clearLiveScreenTimer();
      fState.liveScreenState = { url, status: "error" };
      if (img) {
        img.hidden = true;
        img.classList.remove("is-loading");
        img.removeAttribute("src");
      }
      if (loadingEl) loadingEl.hidden = true;
      if (placeholderEl) placeholderEl.hidden = false;
    } else {
      fState.liveScreenState = { url, status: "loading" };
      if (img) {
        img.hidden = false;
        img.classList.add("is-loading");
      }
      if (loadingEl) loadingEl.hidden = false;
      if (placeholderEl) placeholderEl.hidden = true;
    }
  }

  function syncLiveScreenPreview(mount) {
    clearLiveScreenTimer();
    const stage = mount?.querySelector("[data-fm-screen-stage]");
    if (!stage) return;
    const img = stage.querySelector("[data-fm-screen-img]");
    const url = stage.dataset.fmScreenUrl || "";
    if (!img || !url) {
      setLiveScreenStageState(stage, "error");
      return;
    }
    if (fState.liveScreenState.url === url && fState.liveScreenState.status === "error") {
      setLiveScreenStageState(stage, "error");
      return;
    }
    if (img.complete && img.getAttribute("src") === url) {
      if (img.naturalWidth > 0) {
        setLiveScreenStageState(stage, "loaded");
        return;
      }
      if (fState.liveScreenState.url === url && fState.liveScreenState.status === "loaded") {
        setLiveScreenStageState(stage, "error");
        return;
      }
    }
    setLiveScreenStageState(stage, "loading");
    img.addEventListener("load", () => {
      if (!stage.isConnected || stage.dataset.fmScreenUrl !== url) return;
      if (img.naturalWidth > 0) setLiveScreenStageState(stage, "loaded");
      else setLiveScreenStageState(stage, "error");
    }, { once: true });
    img.addEventListener("error", () => {
      if (!stage.isConnected || stage.dataset.fmScreenUrl !== url) return;
      setLiveScreenStageState(stage, "error");
    }, { once: true });
    liveScreenTimer = setTimeout(() => {
      if (!stage.isConnected || stage.dataset.fmScreenUrl !== url) return;
      if (stage.dataset.fmScreenState === "loaded") return;
      setLiveScreenStageState(stage, "error");
    }, 5000);
  }

  async function loadResetReadiness(devId) {
    if (!devId) return;
    fState.resetReadiness = { loading: true, deviceId: devId, data: null, error: "" };
    render();
    try {
      const resp = await api(`farm/devices/${encodeURIComponent(devId)}/reset-readiness`);
      if (fState.modal?.type !== "reset-generation" || fState.resetReadiness.deviceId !== devId) return;
      fState.resetReadiness = { loading: false, deviceId: devId, data: resp || null, error: "" };
    } catch (err) {
      if (fState.modal?.type !== "reset-generation" || fState.resetReadiness.deviceId !== devId) return;
      fState.resetReadiness = {
        loading: false,
        deviceId: devId,
        data: null,
        error: err.message || "Reset readiness check failed.",
      };
    }
    render();
  }

  let modalReturnFocus = null;
  let modalReturnSelector = "";
  let docKeyBound = false;

  function trapDialogTab(container, e) {
    if (e.key !== "Tab" || !container) return;
    const focusables = Array.from(container.querySelectorAll(
      'button:not([disabled]), [href], input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
    )).filter((el) => el.offsetParent !== null);
    if (!focusables.length) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  }

  function captureModalFocus(selector = "") {
    if (!modalReturnFocus && document.activeElement instanceof HTMLElement) {
      modalReturnFocus = document.activeElement;
    }
    if (selector) modalReturnSelector = selector;
  }

  function focusActiveModal() {
    requestAnimationFrame(() => {
      const dlg = getMount()?.querySelector?.('.fm-modal[role="dialog"][aria-modal="true"]');
      if (!dlg || dlg.contains(document.activeElement)) return;
      const target = dlg.querySelector('button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [href], [tabindex]:not([tabindex="-1"])');
      if (target && typeof target.focus === "function") target.focus();
      else {
        dlg.setAttribute("tabindex", "-1");
        dlg.focus();
      }
    });
  }

  function openRegister() {
    captureModalFocus("[data-fm-open-register]");
    fState.registerOpen = true;
    render();
    focusActiveModal();
  }

  function closeRegister({ restoreFocus = true } = {}) {
    if (!fState.registerOpen && !fState.registerDiscovery && !fState.registerDiscoveryError) return;
    fState.registerOpen = false;
    fState.registerSubmitting = false;
    fState.registerDiscovery = null;
    fState.registerDiscoveryError = "";
    render();
    if (restoreFocus) {
      const prev = modalReturnFocus;
      const sel = modalReturnSelector || "[data-fm-open-register]";
      modalReturnFocus = null;
      modalReturnSelector = "";
      requestAnimationFrame(() => {
        const target = (prev && prev.isConnected)
          ? prev
          : getMount()?.querySelector?.(sel);
        if (target && typeof target.focus === "function") {
          try { target.focus(); } catch { /* ignore */ }
        }
      });
    } else {
      modalReturnFocus = null;
      modalReturnSelector = "";
    }
  }

  function closeModal() {
    fState.modal = null;
    fState.resetSubmitting = false;
    fState.resetReadiness = { loading: false, deviceId: "", data: null, error: "" };
    render();
    const prev = modalReturnFocus;
    const sel = modalReturnSelector;
    modalReturnFocus = null;
    modalReturnSelector = "";
    requestAnimationFrame(() => {
      const target = (prev && prev.isConnected)
        ? prev
        : (sel ? getMount()?.querySelector?.(sel) : null);
      if (target && typeof target.focus === "function") {
        try { target.focus(); } catch { /* ignore */ }
      }
    });
  }

  async function saveProfileFields(dev, profilePatch, devicePatch, successMsg) {
    const tasks = [];
    if (profilePatch && Object.keys(profilePatch).length) {
      tasks.push(
        api(`farm/devices/${encodeURIComponent(dev.id)}/profile`, profilePatch).catch((err) => {
          if (err.status === 404 || err.status === 501) return null;
          throw err;
        }),
      );
    }
    if (devicePatch && Object.keys(devicePatch).length) {
      tasks.push(api(`farm/devices/${encodeURIComponent(dev.id)}/update`, devicePatch));
    }
    await Promise.all(tasks);
    toast?.(successMsg);
    await loadCore({ force: true });
  }

  function bindEvents() {
    const mount = getMount();
    if (!mount || mount.dataset.farmBound === "true") return;
    mount.dataset.farmBound = "true";

    mount.addEventListener("error", (e) => {
      const img = e.target;
      if (!img || img.tagName !== "IMG") return;
      if (img.dataset.fmSvgFallback === "1" && img.parentElement) {
        img.parentElement.innerHTML = FALLBACK_SVG_MARKUP;
      } else if (img.dataset.fmScreenImg === "1" && img.parentElement) {
        const stage = img.closest("[data-fm-screen-stage]");
        if (stage) {
          setLiveScreenStageState(stage, "error");
        } else {
          img.hidden = true;
          img.removeAttribute("src");
        }
      }
    }, true);

    if (!docKeyBound) {
      docKeyBound = true;
      document.addEventListener("keydown", (e) => {
        const curMount = getMount();
        if (!curMount || curMount.hidden) return;
        if (!fState.modal && !fState.registerOpen) return;
        if (e.key === "Escape") {
          e.preventDefault();
          if (fState.modal) closeModal();
          else if (fState.registerOpen) closeRegister({ restoreFocus: true });
          return;
        }
        if (e.key === "Tab") {
          trapDialogTab(curMount.querySelector('.fm-modal[role="dialog"][aria-modal="true"]'), e);
        }
      });
    }

    mount.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" && e.key !== " " && e.key !== "Spacebar") return;
      const target = e.target;
      if (!target || typeof target.matches !== "function") return;
      if (!target.matches(".fm-device-card[data-fm-select-bench], .fm-device-row[data-fm-select-bench]")) return;
      const did = target.dataset?.fmSelectBench;
      if (!did) return;
      e.preventDefault();
      if (e.key === "Enter") {
        openDrillIn(did, "overview");
        return;
      }
      fState.selectedDeviceId = did;
      fState.triageEditingAlias = false;
      render();
      const selDev = fState.devices.find((d) => d.id === did);
      if (selDev) void prefetchTriageDeviceData(selDev);
      requestAnimationFrame(() => {
        const selector = CSS.escape ? `[data-fm-select-bench="${CSS.escape(did)}"]` : `[data-fm-select-bench="${did}"]`;
        mount.querySelector(selector)?.focus?.();
      });
    });

    mount.addEventListener("input", (e) => {
      if (e.target.id === "fm-search") {
        fState.search = e.target.value;
        const pos = e.target.selectionStart;
        render();
        const next = mount.querySelector("#fm-search");
        if (next) {
          next.focus();
          if (typeof pos === "number") next.setSelectionRange(pos, pos);
        }
        return;
      }
      if (e.target.id === "fm-app-search") {
        fState.appSearch = e.target.value;
        const pos = e.target.selectionStart;
        render();
        const next = mount.querySelector("#fm-app-search");
        if (next) {
          next.focus();
          if (typeof pos === "number") next.setSelectionRange(pos, pos);
        }
        return;
      }
      if (e.target.dataset?.fmPopBundle !== undefined) {
        const dev = currentDevice();
        if (dev) {
          fState.popBundleDirs[dev.id] = e.target.value;
          const canAct = Boolean(isDisposableVirtualDevice(dev) && !state.config?.preview && e.target.value.trim() && !fState.popBusy);
          const pBtn = mount.querySelector("[data-fm-pop-preview]");
          if (pBtn) pBtn.disabled = !canAct;
          const eBtn = mount.querySelector("[data-fm-pop-execute]");
          if (eBtn) eBtn.disabled = !(canAct && fState.popDisposableConfirmed[dev.id]);
        }
        return;
      }
      const opReasonDevId = e.target.dataset?.fmOpReason;
      if (opReasonDevId !== undefined) {
        fState.opReasonByDevice[opReasonDevId] = e.target.value;
        return;
      }
      const avdInput = e.target.dataset?.fmAvdSnapInput;
      if (avdInput !== undefined) {
        fState.avdSnapInputs[avdInput] = e.target.value;
      }
    });

    mount.addEventListener("toggle", (e) => {
      const target = e.target;
      if (target && target.matches?.("[data-fm-doctor-checks-section]")) {
        fState.doctorChecksOpen = Boolean(target.open);
      }
    }, true);

    mount.addEventListener("change", async (e) => {
      if (e.target.dataset?.fmDoctorDomain !== undefined) {
        fState.doctorDomainFilter = String(e.target.value || "all");
        fState.doctorChecksOpen = true;
        render();
        return;
      }
      if (e.target.dataset?.fmDoctorStatus !== undefined) {
        fState.doctorStatusFilter = String(e.target.value || "all");
        fState.doctorChecksOpen = true;
        render();
        return;
      }
      if (e.target.dataset?.fmDoctorShowAll !== undefined) {
        fState.doctorShowAllChecks = Boolean(e.target.checked);
        fState.doctorChecksOpen = true;
        render();
        return;
      }
      if (e.target.id === "fm-select-all") {
        const rows = filteredDevices();
        if (e.target.checked) {
          for (const d of rows) fState.selectedDeviceIds.add(d.id);
        } else {
          for (const d of rows) fState.selectedDeviceIds.delete(d.id);
        }
        fState.bulkConfirm = "";
        render();
        return;
      }
      if (e.target.dataset?.fmSelectDevice !== undefined) {
        const did = String(e.target.dataset.fmSelectDevice || "");
        if (did) {
          if (e.target.checked) fState.selectedDeviceIds.add(did);
          else fState.selectedDeviceIds.delete(did);
          fState.bulkConfirm = "";
          render();
        }
        return;
      }
      if (e.target.id === "fm-show-archived") {
        fState.showArchived = Boolean(e.target.checked);
        render();
        return;
      }
      if (e.target.id === "fm-show-archived-accounts") {
        fState.showArchivedAccounts = Boolean(e.target.checked);
        render();
        return;
      }
      if (e.target.id === "fm-account-app-select") {
        fState.accountCustomApp = e.target.value === "__custom__";
        render();
        return;
      }
      if (e.target.id === "fm-avd-custom-img") {
        fState.avdCustomImage = Boolean(e.target.checked);
        render();
        return;
      }
      if (e.target.id === "fm-profile-select") {
        fState.selectedProfileId = e.target.value;
        return;
      }
      if (e.target.dataset?.fmInlineTz !== undefined) {
        const dev = currentDevice();
        if (!dev) return;
        const tz = String(e.target.value || "").trim();
        try {
          await saveProfileFields(dev, null, { timezone: tz }, `Timezone updated to ${tz}.`);
        } catch (err) {
          toast?.(err.message || "Could not update timezone.", true);
        }
        return;
      }
      if (e.target.dataset?.fmPopOrigin !== undefined) {
        const dev = currentDevice();
        if (dev) fState.popContentOrigins[dev.id] = e.target.value;
        return;
      }
      if (e.target.dataset?.fmPopBool !== undefined) {
        fState[e.target.dataset.fmPopBool] = Boolean(e.target.checked);
        return;
      }
      if (e.target.dataset?.fmPopConfirm !== undefined) {
        const dev = currentDevice();
        if (dev) {
          fState.popDisposableConfirmed[dev.id] = Boolean(e.target.checked);
          render();
        }
      }
    });

    mount.addEventListener("submit", async (e) => {
      e.preventDefault();
      const form = e.target;

      if (form.id === "fm-triage-alias-form") {
        const dev = currentDevice();
        if (!dev) return;
        const fd = new FormData(form);
        const nextName = String(fd.get("friendly_name") || "").trim();
        if (!nextName) return;
        try {
          await api(`farm/devices/${encodeURIComponent(dev.id)}/update`, { friendly_name: nextName });
          fState.triageEditingAlias = false;
          toast?.(`Renamed device to ${nextName}.`);
          await loadCore({ force: true });
        } catch (err) {
          toast?.(err.message || "Could not update alias.", true);
        }
        return;
      }

      if (form.id === "fm-register-form") {
        if (fState.registerSubmitting) return;
        const fd = new FormData(form);
        const submitBtn = form.querySelector('button[type="submit"]');
        const existingId = String(fd.get("existing_device_id") || "").trim();
        fState.registerSubmitting = true;
        if (submitBtn) submitBtn.disabled = true;
        if (existingId) {
          const updatePayload = {
            serial: String(fd.get("serial") || "").trim(),
            manufacturer: String(fd.get("manufacturer") || "").trim(),
            model: String(fd.get("model") || "").trim(),
            android_version: String(fd.get("android_version") || "").trim(),
            locale: String(fd.get("locale") || "en-GB").trim(),
            timezone: String(fd.get("timezone") || "Europe/London").trim(),
            notes: String(fd.get("notes") || "").trim(),
          };
          const friendlyName = String(fd.get("friendly_name") || "").trim();
          if (friendlyName) updatePayload.friendly_name = friendlyName;
          if (fd.has("environment_kind")) {
            updatePayload.environment_kind = String(fd.get("environment_kind") || "physical");
          }
          if (fd.has("platform")) {
            updatePayload.platform = String(fd.get("platform") || "android");
          }
          if (fd.has("availability")) {
            updatePayload.availability = String(fd.get("availability") || "offline");
          }
          try {
            const saved = await api(`farm/devices/${encodeURIComponent(existingId)}/update`, updatePayload);
            if (updatePayload.platform) {
              await api(`farm/devices/${encodeURIComponent(existingId)}/profile`, { platform: updatePayload.platform }).catch((err) => {
                if (err.status === 404 || err.status === 501) return null;
                throw err;
              });
            }
            fState.registerOpen = false;
            fState.registerDiscovery = null;
            fState.registerDiscoveryError = "";
            toast?.(`Updated ${saved.friendly_name || saved.id}.`);
            await loadCore({ force: true });
            if (saved?.id) openDrillIn(saved.id, "overview");
          } catch (err) {
            toast?.(err.message || "Could not update device.", true);
          } finally {
            fState.registerSubmitting = false;
            if (submitBtn && submitBtn.isConnected) submitBtn.disabled = false;
          }
          return;
        }
        const payload = {
          friendly_name: String(fd.get("friendly_name") || "").trim(),
          environment_kind: String(fd.get("environment_kind") || "physical"),
          platform: String(fd.get("platform") || "android"),
          serial: String(fd.get("serial") || "").trim(),
          manufacturer: String(fd.get("manufacturer") || "").trim(),
          model: String(fd.get("model") || "").trim(),
          android_version: String(fd.get("android_version") || "").trim(),
          availability: String(fd.get("availability") || "offline"),
          locale: String(fd.get("locale") || "en-GB").trim(),
          timezone: String(fd.get("timezone") || "Europe/London").trim(),
          notes: String(fd.get("notes") || "").trim(),
        };
        try {
          const created = await api("farm/devices/register", payload);
          fState.registerOpen = false;
          fState.registerDiscovery = null;
          fState.registerDiscoveryError = "";
          toast?.(`Registered ${created.friendly_name || created.id}.`);
          await loadCore({ force: true });
          if (created?.id) openDrillIn(created.id, "overview");
        } catch (err) {
          toast?.(err.message || "Could not register device.", true);
        } finally {
          fState.registerSubmitting = false;
          if (submitBtn && submitBtn.isConnected) submitBtn.disabled = false;
        }
        return;
      }

      if (form.id === "fm-modal-phone-form") {
        const dev = currentDevice();
        if (!dev) return;
        const fd = new FormData(form);
        const numOrNull = (k) => {
          const v = String(fd.get(k) || "").trim();
          return v === "" ? null : Number(v);
        };
        const profilePatch = {
          make: String(fd.get("make") || "").trim(),
          model_variant: String(fd.get("model_variant") || "").trim(),
          order_number: String(fd.get("order_number") || "").trim(),
          ram_gb: numOrNull("ram_gb"),
          storage_total_gb: numOrNull("storage_total_gb"),
          storage_free_mb: numOrNull("storage_free_mb"),
          carrier: String(fd.get("carrier") || "").trim(),
          carrier_2: String(fd.get("carrier_2") || "").trim(),
          phone_number: String(fd.get("phone_number") || "").trim(),
          phone_number_2: String(fd.get("phone_number_2") || "").trim(),
          imei: String(fd.get("imei") || "").trim(),
          imei_2: String(fd.get("imei_2") || "").trim(),
          hardware_serial: String(fd.get("hardware_serial") || "").trim(),
          wifi_mac: String(fd.get("wifi_mac") || "").trim(),
          bt_mac: String(fd.get("bt_mac") || "").trim(),
          architecture: String(fd.get("architecture") || "").trim(),
          bootloader_state: String(fd.get("bootloader_state") || "").trim(),
          root_status: String(fd.get("root_status") || "").trim(),
        };
        const modelVal = String(fd.get("model") || "").trim();
        const endpointVal = String(fd.get("wireless_endpoint") || "").trim();
        const devicePatch = { model: modelVal };
        if (endpointVal && looksLikeWirelessEndpoint(endpointVal)) devicePatch.serial = endpointVal;
        try {
          await saveProfileFields(dev, profilePatch, devicePatch, "Phone information saved.");
          fState.modal = null;
          render();
        } catch (err) {
          toast?.(err.message || "Could not save phone information.", true);
        }
        return;
      }

      if (form.id === "fm-modal-os-form") {
        const dev = currentDevice();
        if (!dev) return;
        const fd = new FormData(form);
        const addedRaw = String(fd.get("primary_account_added_at") || "").trim();
        const plat = String(fd.get("platform") || "android");
        try {
          let addedAtIso = "";
          if (addedRaw) {
            const addedDate = new Date(addedRaw);
            if (Number.isNaN(addedDate.getTime())) throw new Error("Enter a valid account added date and time.");
            addedAtIso = addedDate.toISOString();
          }
          const profilePatch = {
            platform: plat,
            os_version: String(fd.get("os_version") || "").trim(),
            os_build: String(fd.get("os_build") || "").trim(),
            security_patch: String(fd.get("security_patch") || "").trim(),
            screen_lock_type: String(fd.get("screen_lock_type") || "").trim(),
            vault_reference: String(fd.get("vault_reference") || "").trim(),
            primary_account_type: plat === "ios" ? "apple" : "google",
            primary_account_email: String(fd.get("primary_account_email") || "").trim(),
            primary_account_display_name: String(fd.get("primary_account_display_name") || "").trim(),
            primary_account_added_at: addedAtIso,
          };
          const devicePatch = {
            locale: String(fd.get("locale") || "").trim(),
            timezone: String(fd.get("timezone") || "Europe/London").trim(),
            notes: String(fd.get("notes") || "").trim(),
          };
          await saveProfileFields(dev, profilePatch, devicePatch, "OS and account details saved.");
          fState.modal = null;
          render();
        } catch (err) {
          toast?.(err.message || "Could not save OS details.", true);
        }
        return;
      }

      if (form.id === "fm-modal-app-form") {
        const dev = currentDevice();
        const app = fState.modal?.app;
        if (!dev || !app) return;
        const fd = new FormData(form);
        const manualRaw = String(fd.get("manual_install_at") || "").trim();
        try {
          let manualIso = "";
          if (manualRaw) {
            const manualDate = new Date(manualRaw);
            if (Number.isNaN(manualDate.getTime())) throw new Error("Enter a valid install date and time.");
            manualIso = manualDate.toISOString();
          }
          const payload = {
            package: app.package_name || app.app_id,
            manual_install_at: manualIso,
            account_username: String(fd.get("account_username") || "").trim(),
            account_display_name: String(fd.get("account_display_name") || "").trim(),
            account_email: String(fd.get("account_email") || "").trim(),
            notes: String(fd.get("notes") || "").trim(),
          };
          await api(`farm/devices/${encodeURIComponent(dev.id)}/packages/metadata`, payload);
          fState.modal = null;
          toast?.("App metadata saved.");
          await loadCore({ force: true });
        } catch (err) {
          toast?.(err.message || "Could not save app metadata.", true);
        }
        return;
      }

      if (form.id === "fm-modal-reset-form") {
        if (fState.resetSubmitting) return;
        const dev = currentDevice();
        if (!dev) return;
        const rr = fState.resetReadiness;
        if (rr.loading || rr.error || rr.deviceId !== dev.id || !rr.data) return;
        if (rr.data.ready_to_reset === false || (Array.isArray(rr.data.blockers) && rr.data.blockers.length > 0)) {
          toast?.("Resolve reset blockers before advancing the generation.", true);
          return;
        }
        const fd = new FormData(form);
        const notes = String(fd.get("notes") || "").trim();
        const clearAccounts = fd.get("clear_accounts") === "on";
        const submitBtn = form.querySelector('button[type="submit"]');
        fState.resetSubmitting = true;
        if (submitBtn) submitBtn.disabled = true;
        try {
          const resp = await api(`farm/devices/${encodeURIComponent(dev.id)}/reset-generation`, {
            clear_accounts: clearAccounts,
            reason: "pre_reset_generation",
            notes,
          });
          fState.modal = null;
          fState.resetReadiness = { loading: false, deviceId: "", data: null, error: "" };
          const nextGen = resp?.generation_number ?? resp?.device?.profile?.generation_number ?? (deviceGeneration(dev) + 1);
          toast?.(`Saved pre-reset state record and started Generation ${nextGen}.`);
          await loadCore({ force: true });
        } catch (err) {
          toast?.(err.message || "Could not start fresh generation.", true);
        } finally {
          fState.resetSubmitting = false;
          if (submitBtn && submitBtn.isConnected) submitBtn.disabled = false;
        }
        return;
      }

      if (form.id === "fm-modal-host-form") {
        const fd = new FormData(form);
        const endpointUrl = String(fd.get("endpoint_url") || "").trim();
        const endpointError = validateHostEndpointForUi(endpointUrl);
        if (endpointError) {
          toast?.(endpointError, true);
          return;
        }
        const capsRaw = String(fd.get("capabilities") || "").trim();
        const capabilities = capsRaw
          ? capsRaw.split(",").map((c) => c.trim()).filter(Boolean)
          : [];
        try {
          await api("farm/hosts", {
            name: String(fd.get("name") || "").trim(),
            platform: String(fd.get("platform") || "").trim(),
            endpoint_url: endpointUrl,
            status: String(fd.get("status") || "planned"),
            capabilities,
            notes: String(fd.get("notes") || "").trim(),
          });
          fState.modal = null;
          toast?.("Host node saved.");
          await loadHosts();
          render();
        } catch (err) {
          toast?.(err.message || "Could not save host node.", true);
        }
        return;
      }

      if (form.id === "fm-role-form") {
        const dev = currentDevice();
        if (!dev) return;
        const fd = new FormData(form);
        const role = String(fd.get("role") || "").trim();
        const scenario_id = String(fd.get("scenario_id") || "").trim();
        try {
          await api(`farm/devices/${encodeURIComponent(dev.id)}/assign-role`, { role, scenario_id });
          toast?.(role ? `Assigned scenario role '${role}'.` : "Scenario role cleared.");
          onRoleAssigned?.(dev.id, role, scenario_id);
          await loadCore({ force: true });
        } catch (err) {
          toast?.(err.message || "Could not update scenario role.", true);
        }
        return;
      }

      if (form.id === "fm-account-form") {
        const dev = currentDevice();
        if (!dev) return;
        const fd = new FormData(form);
        const selVal = String(fd.get("app_select") || "").trim();
        const customName = String(fd.get("custom_app_name") || "").trim();
        const appOpts = accountAppOptions(dev);
        const appId = selVal === "__custom__" ? customName : selVal;
        const appName = selVal === "__custom__"
          ? customName
          : (appOpts.find((o) => o.id === selVal)?.label || selVal);
        const username = String(fd.get("username") || "").trim();
        const displayName = String(fd.get("display_name") || "").trim();
        const addedRaw = String(fd.get("added_at") || "").trim();
        const editingAcc = fState.editingAccountId
          ? fState.accounts.find((a) => String(a.id || `${a.app_id}::${a.account_alias}`) === fState.editingAccountId) || null
          : null;
        const editId = String(fd.get("id") || editingAcc?.id || "").trim();
        try {
          let addedAtIso = "";
          if (addedRaw) {
            const addedDate = new Date(addedRaw);
            if (Number.isNaN(addedDate.getTime())) throw new Error("Enter a valid added date and time.");
            addedAtIso = addedDate.toISOString();
          }
          const payload = {
            app_id: appId,
            app_name: appName,
            account_alias: displayName || username || appName,
            username,
            display_name: displayName,
            email: String(fd.get("email") || "").trim(),
            added_at: addedAtIso,
            status: String(fd.get("status") || "unprepared"),
            notes: String(fd.get("notes") || "").trim(),
          };
          if (editId) payload.id = editId;
          await api(`farm/devices/${encodeURIComponent(dev.id)}/accounts`, payload);
          fState.editingAccountId = "";
          fState.accountCustomApp = false;
          toast?.("Account saved.");
          await loadDeviceAccounts(dev.id);
          render();
        } catch (err) {
          toast?.(err.message || "Could not save account.", true);
        }
        return;
      }

      if (form.id === "fm-apk-form") {
        const dev = currentDevice();
        if (!dev) return;
        const fd = new FormData(form);
        const apkPath = String(fd.get("apk_path") || "").trim();
        if (!apkPath) return;
        fState.apkBusy = true;
        render();
        try {
          const res = await api(`farm/devices/${encodeURIComponent(dev.id)}/install-apk`, {
            apk_path: apkPath,
            replace: fd.get("replace") === "on",
            allow_physical: fd.get("allow_physical") === "on",
          });
          fState.apkInstallOpen = false;
          toast?.(`Installed ${res.apk_name || "APK"}.`);
          await loadCore({ force: true });
        } catch (err) {
          toast?.(err.message || "Could not install local APK.", true);
        } finally {
          fState.apkBusy = false;
          render();
        }
        return;
      }

      if (form.id === "fm-appium-start-form") {
        const dev = currentDevice();
        const fd = new FormData(form);
        const portRaw = String(fd.get("port") || "").trim();
        const payload = { device_id: dev?.id || "", wait_ready_s: 12 };
        if (portRaw !== "") payload.port = Number(portRaw);
        try {
          const started = await api("farm/appium/start", payload);
          toast?.(`Started managed Appium on port ${started.port}.`);
          await loadCore({ force: true });
        } catch (err) {
          toast?.(err.message || "Could not start managed Appium.", true);
        }
        return;
      }

      if (form.id === "fm-lease-form") {
        const dev = currentDevice();
        if (!dev) return;
        const fd = new FormData(form);
        try {
          const lease = await api("farm/leases/acquire", {
            device_id: dev.id,
            owner: String(fd.get("owner") || "practitioner").trim() || "practitioner",
            ttl_seconds: Number(fd.get("ttl_seconds") || 900),
          });
          toast?.(`Device reserved on port ${lease.appium_port}.`);
          await loadCore({ force: true });
        } catch (err) {
          toast?.(err.message || "Could not reserve device.", true);
        }
        return;
      }

      if (form.id === "fm-avd-create-form") {
        const fd = new FormData(form);
        try {
          await api("farm/avds/create", {
            name: String(fd.get("name") || "").trim(),
            system_image: String(fd.get("system_image") || "").trim(),
          });
          fState.avdCreateOpen = false;
          fState.avdCustomImage = false;
          toast?.("Virtual phone created.");
          await loadAvds({ force: true });
          render();
        } catch (err) {
          toast?.(err.message || "Could not create virtual phone.", true);
        }
      }
    });

    mount.addEventListener("dblclick", (e) => {
      if (e.target.closest("[data-fm-stop-prop]") || e.target.closest("button")) return;
      const card = e.target.closest("[data-fm-dbl-open]");
      if (card && card.dataset.fmDblOpen) {
        openDrillIn(card.dataset.fmDblOpen, "overview");
      }
    });

    mount.addEventListener("click", async (e) => {
      if (e.target.hasAttribute?.("data-fm-close-modal-backdrop")) {
        closeModal();
        return;
      }
      if (e.target.hasAttribute?.("data-fm-close-register-backdrop")) {
        closeRegister({ restoreFocus: true });
        return;
      }

      const btn = e.target.closest("button");
      if (btn) {
        if (btn.dataset.fmDismissError !== undefined) {
          fState.error = "";
          render();
          return;
        }
        if (btn.dataset.fmDismissWarnings !== undefined) {
          fState.warnings = [];
          render();
          return;
        }
        if (btn.dataset.fmCloseModal !== undefined) {
          closeModal();
          return;
        }
        if (btn.dataset.fmRetryResetReadiness !== undefined) {
          const dev = currentDevice();
          if (dev) void loadResetReadiness(dev.id);
          return;
        }
        if (btn.dataset.fmOpenModal !== undefined) {
          const modalType = btn.dataset.fmOpenModal;
          captureModalFocus(`[data-fm-open-modal="${CSS.escape ? CSS.escape(modalType) : modalType}"]`);
          fState.modal = { type: modalType };
          if (modalType === "reset-generation") {
            const dev = currentDevice();
            if (dev) {
              void loadResetReadiness(dev.id);
            } else {
              render();
            }
          } else {
            render();
          }
          focusActiveModal();
          return;
        }
        if (btn.dataset.fmOpFilter !== undefined) {
          fState.opStateFilter = btn.dataset.fmOpFilter;
          render();
          return;
        }
        if (btn.dataset.fmSetOpState !== undefined) {
          const dev = currentDevice();
          const nextState = String(btn.dataset.fmSetOpState || "").trim().toLowerCase();
          if (!dev || dev.archived || fState.opStateBusy) return;
          if (!["available", "quarantined", "maintenance"].includes(nextState)) return;
          if (resolveOperationalState(dev) === nextState) return;
          const reason = String(fState.opReasonByDevice[dev.id] || "").trim();
          fState.opStateBusy = true;
          render();
          try {
            const updated = await api(`farm/devices/${encodeURIComponent(dev.id)}/operational-state`, {
              operational_state: nextState,
              reason,
            });
            if (updated && updated.id) {
              fState.devices = fState.devices.map((item) => (item.id === updated.id ? updated : item));
            }
            fState.opReasonByDevice[dev.id] = "";
            const stateLabel = nextState === "quarantined"
              ? "quarantined"
              : nextState === "maintenance"
                ? "in maintenance"
                : "available";
            toast?.(`${dev.friendly_name || dev.id} marked as ${stateLabel}.`);
            await loadCore({ force: true });
          } catch (err) {
            toast?.(err.message || "Could not update device status.", true);
          } finally {
            fState.opStateBusy = false;
            render();
          }
          return;
        }
        if (btn.dataset.fmProbeHost !== undefined) {
          const hid = btn.dataset.fmProbeHost;
          if (hid) {
            fState.hostsMessage = `Probing host '${hid}'…`;
            fState.hostsMessageTone = "accent";
            render();
            try {
              const res = await api(`farm/hosts/${encodeURIComponent(hid)}/probe`, {});
              const missing = Array.isArray(res?.capabilities?.missing_prerequisites) ? res.capabilities.missing_prerequisites : [];
              if (res?.reachable) {
                const pidNote = res?.health?.pid ? ` (PID ${res.health.pid})` : "";
                const missNote = missing.length ? ` Missing: ${missing.join(", ")}.` : "";
                fState.hostsMessage = `Host '${hid}' online${pidNote}.${missNote}`;
                fState.hostsMessageTone = missing.length ? "warn" : "good";
              } else {
                fState.hostsMessage = `Host '${hid}' offline: ${res?.error || "unreachable"}.`;
                fState.hostsMessageTone = "warn";
              }
            } catch (err) {
              fState.hostsMessage = `Probe failed for '${hid}': ${err?.message || err}`;
              fState.hostsMessageTone = "bad";
            }
            await loadHosts({ preserveMessage: true });
            render();
          }
          return;
        }
        if (btn.dataset.fmQualifyHost !== undefined) {
          const hid = btn.dataset.fmQualifyHost;
          if (hid && !fState.qualifyingHostId) {
            fState.qualifyingHostId = hid;
            fState.selectedReadinessHostId = hid;
            fState.hostsMessage = `Qualifying host '${hid}'…`;
            fState.hostsMessageTone = "accent";
            render();
            try {
              const res = await api(`farm/hosts/${encodeURIComponent(hid)}/qualify`, {});
              const qState = String(res?.qualification_state || res?.host?.qualification_state || res?.qualification?.qualification_state || "unqualified").toLowerCase();
              if (res?.readiness) fState.hostReadinessById[hid] = res.readiness;
              const constraints = Array.isArray(res?.qualification?.constraints) ? res.qualification.constraints : [];
              const errNote = res?.error ? ` ${res.error}` : "";
              const conNote = !errNote && constraints.length ? ` ${constraints[0]}` : "";
              const fullyQualified = qState === "qualified" && res?.readiness?.overall_qualified !== false;
              fState.hostsMessage = `Host '${hid}' qualification: ${qState}.${errNote}${conNote}`;
              fState.hostsMessageTone = fullyQualified ? "good" : (qState === "blocked" ? "bad" : "warn");
            } catch (err) {
              fState.hostsMessage = `Qualification failed for '${hid}': ${err?.message || err}`;
              fState.hostsMessageTone = "bad";
            } finally {
              fState.qualifyingHostId = "";
            }
            await loadHosts({ preserveMessage: true });
            render();
          }
          return;
        }
        if (btn.dataset.fmRunDoctor !== undefined) {
          if (fState.doctorLoading) return;
          fState.doctorLoading = true;
          fState.doctorMessage = "Running read-only Doctor checks…";
          fState.doctorMessageTone = "accent";
          render();
          try {
            const report = await api("doctor/full");
            fState.doctorReport = report;
            fState.doctorChecksOpen = true;
            const overall = computeHonestOverallReadiness(report);
            const total = Array.isArray(report?.checks) ? report.checks.length : 0;
            const blockingNonPass = Array.isArray(report?.checks)
              ? report.checks.filter((c) => c?.blocking && NON_PASSING_BLOCKING_STATUSES.has(String(c.status || "").toLowerCase())).length
              : 0;
            fState.doctorMessage = `Doctor completed (${total} checks): overall ${overall.replaceAll("_", " ")}${blockingNonPass ? `, ${blockingNonPass} blocking check${blockingNonPass === 1 ? "" : "s"} not passed` : ""}.`;
            fState.doctorMessageTone = overall === "passed" ? "good" : ((overall === "failed" || overall === "blocked") ? "bad" : "warn");
          } catch (err) {
            fState.doctorMessage = err?.status === 404 || err?.status === 501
              ? "Doctor endpoint (/api/doctor/full) is not enabled in this build yet."
              : `Doctor failed: ${err?.message || err}`;
            fState.doctorMessageTone = err?.status === 404 || err?.status === 501 ? "warn" : "bad";
          } finally {
            fState.doctorLoading = false;
            render();
          }
          return;
        }
        if (btn.dataset.fmExportDiagnostics !== undefined) {
          if (fState.exportBusy) return;
          fState.exportBusy = true;
          render();
          try {
            const resp = await api("doctor/export", {});
            fState.diagnosticsBundle = resp;
            const sha = String(resp?.bundle_sha256 || resp?.sanitised_sha256 || "");
            if (sha) {
              const copied = await copyTextToClipboard(sha);
              toast?.(copied ? "Sanitised diagnostics exported and SHA-256 copied." : "Sanitised diagnostics bundle ready.");
            } else {
              toast?.("Sanitised diagnostics bundle ready.");
            }
          } catch (err) {
            toast?.(err?.message || "Could not export sanitised diagnostics.", true);
            fState.doctorMessage = `Diagnostics export failed: ${err?.message || err}`;
            fState.doctorMessageTone = "bad";
          } finally {
            fState.exportBusy = false;
            render();
          }
          return;
        }
        if (btn.dataset.fmDownloadBundle !== undefined) {
          const diag = fState.diagnosticsBundle;
          if (!diag) return;
          const payload = diag.bundle || diag;
          const text = JSON.stringify(payload, null, 2);
          const url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
          const a = document.createElement("a");
          a.href = url;
          a.download = "puma-doctor-sanitised.json";
          document.body.appendChild(a);
          a.click();
          a.remove();
          setTimeout(() => URL.revokeObjectURL(url), 30_000);
          toast?.("Downloaded sanitised diagnostics JSON.");
          return;
        }
        if (btn.dataset.fmCopyBundleSha !== undefined) {
          const sha = String(fState.diagnosticsBundle?.bundle_sha256 || fState.diagnosticsBundle?.sanitised_sha256 || "");
          if (sha) {
            const ok = await copyTextToClipboard(sha);
            toast?.(ok ? "Diagnostics SHA-256 copied." : "Could not copy SHA-256.", !ok);
          }
          return;
        }
        if (btn.dataset.fmCopyBundleJson !== undefined) {
          const payload = fState.diagnosticsBundle?.bundle || fState.diagnosticsBundle;
          if (payload) {
            const ok = await copyTextToClipboard(JSON.stringify(payload, null, 2));
            toast?.(ok ? "Sanitised diagnostics JSON copied." : "Could not copy diagnostics JSON.", !ok);
          }
          return;
        }
        if (btn.dataset.fmDismissBundle !== undefined) {
          fState.diagnosticsBundle = null;
          render();
          return;
        }
        if (btn.dataset.fmDismissRemediation !== undefined) {
          fState.remediationResult = null;
          render();
          return;
        }
        if (btn.dataset.fmCopyTechDetails !== undefined) {
          const selReadiness = fState.selectedReadinessHostId ? fState.hostReadinessById[fState.selectedReadinessHostId] : null;
          const text = buildTechnicalDetailsText(fState.doctorReport, fState.hosts, selReadiness);
          const ok = await copyTextToClipboard(text);
          toast?.(ok ? "Technical qualification details copied." : "Could not copy technical details.", !ok);
          return;
        }
        if (btn.dataset.fmRemediatePreview !== undefined) {
          const rid = btn.dataset.fmRemediatePreview;
          if (rid && !fState.remediationBusyId) {
            fState.remediationBusyId = rid;
            render();
            try {
              const res = await api("doctor/remediate", { remediation_id: rid, authorize: false, dry_run: true });
              fState.remediationPreviewById[rid] = res;
              fState.remediationResult = res;
              toast?.(`Preview ready for '${rid}'.`);
            } catch (err) {
              fState.remediationResult = { remediation_id: rid, status: "failed", dry_run: true, message: err?.message || String(err) };
              toast?.(err?.message || "Could not preview remediation.", true);
            } finally {
              fState.remediationBusyId = "";
              render();
            }
          }
          return;
        }
        if (btn.dataset.fmRemediateConfirm !== undefined) {
          const rid = btn.dataset.fmRemediateConfirm;
          const checkId = btn.dataset.fmRemediateCheck || "";
          if (rid) {
            const safeRid = CSS.escape ? CSS.escape(rid) : rid;
            captureModalFocus(`[data-fm-remediate-confirm="${safeRid}"]`);
            fState.modal = { type: "confirm-remediation", remediationId: rid, checkId };
            render();
            focusActiveModal();
          }
          return;
        }
        if (btn.dataset.fmRemediateApply !== undefined) {
          const rid = btn.dataset.fmRemediateApply;
          if (rid && !fState.remediationBusyId) {
            const isGuidance = rid.startsWith("guidance_");
            const approvalToken = String(fState.remediationPreviewById[rid]?.approval?.approval_token || "");
            if (!isGuidance && !approvalToken) {
              fState.remediationResult = {
                remediation_id: rid,
                status: "preview_required",
                dry_run: true,
                message: "Run Preview only (dry run) first to obtain a scoped approval token bound to the current host state.",
              };
              toast?.("Run Preview only (dry run) first to obtain an approval token.", true);
              render();
              return;
            }
            fState.remediationBusyId = rid;
            render();
            try {
              const res = await api("doctor/remediate", {
                remediation_id: rid,
                authorize: true,
                dry_run: false,
                approval_token: approvalToken,
              });
              delete fState.remediationPreviewById[rid];
              fState.remediationResult = res;
              fState.modal = null;
              toast?.(`Remediation '${rid}' finished: ${res?.status || "completed"}.`);
              try {
                const updatedReport = await api("doctor/full");
                fState.doctorReport = updatedReport;
              } catch {
                // Leave prior report intact if refresh fails; banner shows remediation outcome.
              }
            } catch (err) {
              delete fState.remediationPreviewById[rid];
              fState.remediationResult = { remediation_id: rid, status: "failed", dry_run: false, message: err?.message || String(err) };
              fState.modal = null;
              toast?.(err?.message || "Remediation failed.", true);
            } finally {
              fState.remediationBusyId = "";
              render();
            }
          }
          return;
        }
        if (btn.dataset.fmSurface !== undefined) {
          fState.surface = btn.dataset.fmSurface;
          if (fState.registerOpen) closeRegister({ restoreFocus: false });
          if (fState.surface !== "devices") fState.drillDeviceId = "";
          render();
          await loadActiveViewData();
          return;
        }
        if (btn.dataset.fmBenchView !== undefined) {
          fState.benchView = btn.dataset.fmBenchView === "devices" ? "devices" : "topology";
          render();
          return;
        }
        if (btn.dataset.fmViewMode !== undefined) {
          fState.viewMode = btn.dataset.fmViewMode;
          fState.benchView = "devices";
          render();
          return;
        }
        if (btn.dataset.fmSelectBench !== undefined) {
          const did = btn.dataset.fmSelectBench;
          if (did) {
            fState.selectedDeviceId = did;
            fState.triageEditingAlias = false;
            render();
            const selDev = fState.devices.find((d) => d.id === did);
            if (selDev) void prefetchTriageDeviceData(selDev);
          }
          return;
        }
        if (btn.dataset.fmTriageTab !== undefined) {
          fState.triageTab = btn.dataset.fmTriageTab;
          fState.triageEditingAlias = false;
          render();
          const selDev = currentDevice();
          if (selDev) void prefetchTriageDeviceData(selDev);
          return;
        }
        if (btn.dataset.fmTriageEditAlias !== undefined) {
          fState.triageEditingAlias = true;
          render();
          requestAnimationFrame(() => {
            const inp = getMount()?.querySelector?.("#fm-triage-alias-form input");
            inp?.focus?.();
            inp?.select?.();
          });
          return;
        }
        if (btn.dataset.fmTriageCancelAlias !== undefined) {
          fState.triageEditingAlias = false;
          render();
          return;
        }
        if (btn.dataset.fmTriageManageAppium !== undefined) {
          fState.surface = "live-ops";
          fState.liveSubTab = "appium";
          fState.drillDeviceId = "";
          render();
          await loadActiveViewData();
          return;
        }
        if (btn.dataset.fmTriageRunChecks !== undefined) {
          const did = btn.dataset.fmTriageRunChecks;
          const dev = fState.devices.find((d) => d.id === did);
          if (!dev || fState.triageChecksBusyId === did) return;
          fState.triageChecksBusyId = did;
          render();
          try {
            const profId = dev.prep_profile_id || fState.profiles[0]?.id || "";
            const resp = await api(`farm/devices/${encodeURIComponent(dev.id)}/readiness/refresh`, {
              profile_id: profId,
              probe_adb: !state.config?.preview,
            });
            if (resp?.device) {
              fState.devices = fState.devices.map((item) => (item.id === dev.id ? resp.device : item));
            }
            if (resp?.readiness) {
              fState.profileReportsByDevice[dev.id] = resp.readiness;
              if (currentDevice()?.id === dev.id) fState.profileReport = resp.readiness;
            } else if (profId) {
              const checkRes = await api(`farm/devices/${encodeURIComponent(dev.id)}/check-profile`, {
                profile_id: profId,
              }).catch(() => null);
              if (checkRes) {
                fState.profileReportsByDevice[dev.id] = checkRes;
                if (currentDevice()?.id === dev.id) fState.profileReport = checkRes;
              }
            }
            await Promise.all([
              loadDeviceApps(fState.devices.find((d) => d.id === dev.id) || dev),
              loadDeviceHistory(dev.id),
            ]);
            const rep = fState.profileReportsByDevice[dev.id];
            toast?.(rep?.ready
              ? `Checks passed for ${dev.friendly_name || dev.id}.`
              : `Checks complete for ${dev.friendly_name || dev.id} — review flagged items.`,
              Boolean(rep && !rep.ready));
          } catch (err) {
            toast?.(err.message || "Could not run device checks.", true);
          } finally {
            fState.triageChecksBusyId = "";
            render();
          }
          return;
        }
        if (btn.dataset.fmOpenDeviceSection !== undefined) {
          const targetId = btn.dataset.fmTargetDevice || fState.selectedDeviceId;
          if (targetId) openDrillIn(targetId, btn.dataset.fmOpenDeviceSection);
          return;
        }
        if (btn.dataset.fmCaptureSnapDevice !== undefined) {
          const did = btn.dataset.fmCaptureSnapDevice;
          if (!did) return;
          try {
            await api(`farm/devices/${encodeURIComponent(did)}/snapshot`, { reason: "manual" });
            toast?.("State record captured.");
            await loadDeviceHistory(did);
            render();
          } catch (err) {
            toast?.(err.message || "Could not capture state record.", true);
          }
          return;
        }
        if (btn.dataset.fmKind !== undefined) {
          fState.kindFilter = btn.dataset.fmKind;
          render();
          return;
        }
        if (btn.dataset.fmBackDevices !== undefined) {
          fState.drillDeviceId = "";
          render();
          return;
        }
        if (btn.dataset.fmSection !== undefined) {
          fState.drillSection = btn.dataset.fmSection;
          render();
          const dev = currentDevice();
          if (dev && fState.drillSection === "apps" && !fState.appsReport) await loadDeviceApps(dev);
          if (dev && fState.drillSection === "accounts") await loadDeviceAccounts(dev.id);
          if (dev && fState.drillSection === "state-records") await loadDeviceSnapshots(dev.id);
          if (dev && fState.drillSection === "audit") await loadDeviceHistory(dev.id);
          render();
          return;
        }
        if (btn.dataset.fmLiveSub !== undefined) {
          fState.liveSubTab = btn.dataset.fmLiveSub;
          render();
          await loadActiveViewData();
          return;
        }
        if (btn.dataset.fmLiveDevice !== undefined) {
          fState.selectedDeviceId = btn.dataset.fmLiveDevice;
          render();
          await loadDeviceScreenshots(fState.selectedDeviceId);
          render();
          return;
        }
        if (btn.dataset.fmRefreshScreen !== undefined) {
          const id = btn.dataset.fmRefreshScreen;
          fState.liveScreenState = { url: "", status: "idle" };
          fState.livePreviewNonce[id] = Date.now();
          render();
          return;
        }
        if (btn.dataset.fmSaveScreenshot !== undefined) {
          const id = btn.dataset.fmSaveScreenshot;
          fState.liveBusy = true;
          render();
          try {
            const resp = await api(`farm/devices/${encodeURIComponent(id)}/screenshot?save=1&meta=1`);
            if (resp && resp.available === false) {
              toast?.(resp.message || resp.error || `Screen capture unavailable (${resp.reason || "offline"}).`, true);
            } else {
              toast?.("Screenshot saved (view only).");
              await loadDeviceScreenshots(id);
            }
          } catch (err) {
            toast?.(err.message || "Could not save screenshot.", true);
          } finally {
            fState.liveBusy = false;
            render();
          }
          return;
        }
        if (btn.dataset.fmOpenShot !== undefined) {
          captureModalFocus(`[data-fm-open-shot="${CSS.escape ? CSS.escape(btn.dataset.fmOpenShot) : btn.dataset.fmOpenShot}"]`);
          fState.modal = { type: "lightbox", src: btn.dataset.fmOpenShot, label: btn.dataset.fmShotLabel || "" };
          render();
          focusActiveModal();
          return;
        }
        if (btn.dataset.fmOpenRegister !== undefined) {
          if (fState.registerOpen) closeRegister({ restoreFocus: true });
          else openRegister();
          return;
        }
        if (btn.dataset.fmCloseRegister !== undefined) {
          closeRegister({ restoreFocus: true });
          return;
        }
        if (btn.dataset.fmDiscoverPhones !== undefined) {
          await discoverPhonesForRegister();
          return;
        }
        if (btn.dataset.fmSelectDiscovered !== undefined) {
          if (fState.registerDiscovery) {
            fState.registerDiscovery = {
              ...fState.registerDiscovery,
              selectedId: String(btn.dataset.fmSelectDiscovered || ""),
            };
          }
          render();
          return;
        }
        if (btn.dataset.fmClearDiscovered !== undefined) {
          if (fState.registerDiscovery) {
            fState.registerDiscovery = {
              ...fState.registerDiscovery,
              selectedId: "",
            };
          }
          render();
          return;
        }
        if (btn.dataset.fmOpenSynthetic !== undefined) {
          onOpenSyntheticStudio?.();
          return;
        }
        if (btn.dataset.fmJumpCanvasRun !== undefined) {
          const runId = btn.dataset.fmJumpCanvasRun || "";
          const activeRun = resolveActiveCanvasRun();
          if (typeof onJumpToCanvasRun === "function") {
            onJumpToCanvasRun(runId, activeRun);
          } else {
            onOpenCanvas?.();
          }
          return;
        }
        if (btn.dataset.fmRefresh !== undefined) {
          if (fState.surface === "live-ops" && fState.liveSubTab === "screen" && fState.selectedDeviceId) {
            fState.liveScreenState = { url: "", status: "idle" };
            fState.livePreviewNonce[fState.selectedDeviceId] = Date.now();
          }
          await refreshDevices({ force: true });
          return;
        }
        if (btn.dataset.fmOpenDevice !== undefined) {
          openDrillIn(btn.dataset.fmOpenDevice, "overview");
          return;
        }
        if (btn.dataset.fmUseCanvas !== undefined) {
          onUseInCanvas?.(btn.dataset.fmUseCanvas);
          return;
        }
        if (btn.dataset.fmViewJournal !== undefined) {
          onViewInJournal?.(btn.dataset.fmViewJournal);
          return;
        }
        if (btn.dataset.fmViewEnv !== undefined) {
          const targetDevId = btn.dataset.fmViewEnv;
          globalThis.__PUMA_PENDING_JOURNAL_SUBVIEW__ = { subView: "environment", deviceId: targetDevId };
          onViewInJournal?.(targetDevId);
          return;
        }
        if (btn.dataset.fmRecordObs !== undefined) {
          const targetDevId = btn.dataset.fmRecordObs;
          const targetDev = fState.devices.find((d) => d.id === targetDevId) || null;
          void import("/modules/observer-panel.js").then(({ openRecordObservationModal }) => {
            openRecordObservationModal({
              deviceId: targetDevId,
              deviceAlias: targetDev?.friendly_name || targetDev?.alias || targetDevId,
              scenarioRunId: "",
              devices: fState.devices,
              token: state?.config?.token || "",
              onSaved: () => toast?.("External observation recorded (out of scenario)."),
            });
          }).catch((err) => {
            toast?.(err?.message || "Could not open observation modal.", true);
          });
          return;
        }
        if (btn.dataset.fmAppFilter !== undefined) {
          fState.appFilter = btn.dataset.fmAppFilter;
          render();
          return;
        }
        if (btn.dataset.fmAppSort !== undefined) {
          const key = btn.dataset.fmAppSort;
          if (fState.appSortKey === key) {
            fState.appSortDir = fState.appSortDir === "asc" ? "desc" : "asc";
          } else {
            fState.appSortKey = key;
            fState.appSortDir = "asc";
          }
          render();
          return;
        }
        if (btn.dataset.fmEditApp !== undefined) {
          const target = btn.dataset.fmEditApp;
          const app = (fState.appsReport?.apps || []).find((a) => (a.package_name || a.app_id) === target);
          if (app) {
            captureModalFocus(`[data-fm-edit-app="${CSS.escape ? CSS.escape(target) : target}"]`);
            fState.modal = { type: "edit-app", app };
            render();
            focusActiveModal();
          }
          return;
        }
        if (btn.dataset.fmReportApp !== undefined) {
          const dev = currentDevice();
          const target = btn.dataset.fmReportApp;
          const app = (fState.appsReport?.apps || []).find((a) => (a.package_name || a.app_id) === target);
          if (dev && app) {
            captureModalFocus(`[data-fm-report-app="${CSS.escape ? CSS.escape(target) : target}"]`);
            fState.modal = { type: "report-puma", draft: buildPiiFreeIssueDraft(dev, app) };
            render();
            focusActiveModal();
          }
          return;
        }
        if (btn.dataset.fmBulkClear !== undefined) {
          fState.selectedDeviceIds.clear();
          fState.bulkConfirm = "";
          render();
          return;
        }
        if (btn.dataset.fmBulkAsk !== undefined) {
          fState.bulkConfirm = btn.dataset.fmBulkAsk;
          render();
          return;
        }
        if (btn.dataset.fmBulkConfirmCancel !== undefined) {
          fState.bulkConfirm = "";
          render();
          return;
        }
        if (btn.dataset.fmBulkConfirmExec !== undefined) {
          const action = btn.dataset.fmBulkConfirmExec;
          const selectedSet = new Set(fState.selectedDeviceIds);
          fState.bulkBusy = true;
          render();
          let ok = 0;
          let failed = 0;
          try {
            if (action === "stop_avds") {
              const avdNames = [...new Set(
                fState.devices
                  .filter((d) => selectedSet.has(d.id) && !isProtectedAvd(d))
                  .map((d) => String(d.details?.avd_name || d.avd_name || ""))
                  .filter((n) => n && !PROTECTED_AVDS.has(n))
                  .filter((n) => fState.avds.some((a) => (typeof a === "string" ? a : a.name) === n && (a.running || a.state === "running"))
                    || fState.devices.some((d) => selectedSet.has(d.id) && String(d.details?.avd_name || d.avd_name || "") === n && (d.availability === "ready" || d.availability === "running" || d.availability === "busy" || d.running)))
              )];
              for (const name of avdNames) {
                try {
                  await api(`farm/avds/${encodeURIComponent(name)}/stop`, {});
                  ok += 1;
                } catch { failed += 1; }
              }
              toast?.(failed ? `Stopped ${ok} AVD(s); ${failed} failed.` : `Stopped ${ok} AVD(s).`, failed > 0);
              await loadAvds({ force: true });
            } else if (action === "release_leases") {
              const leases = fState.leases.filter((l) => l.status === "active" && selectedSet.has(l.device_id));
              for (const lease of leases) {
                try {
                  await api(`farm/leases/${encodeURIComponent(lease.id)}/release`, { reason: "bulk_release" });
                  ok += 1;
                } catch { failed += 1; }
              }
              toast?.(failed ? `Released ${ok} reservation(s); ${failed} failed.` : `Released ${ok} reservation(s).`, failed > 0);
            }
            fState.selectedDeviceIds.clear();
            fState.bulkConfirm = "";
            await loadCore({ force: true });
          } finally {
            fState.bulkBusy = false;
            render();
          }
          return;
        }
        if (btn.dataset.fmCopyIssue !== undefined) {
          const ta = mount.querySelector("#fm-issue-markdown");
          if (ta) {
            try {
              await navigator.clipboard.writeText(ta.value);
              toast?.("Markdown draft copied.");
            } catch {
              ta.select();
              document.execCommand?.("copy");
              toast?.("Markdown draft copied.");
            }
          }
          return;
        }
        if (btn.dataset.fmApkToggle !== undefined) {
          fState.apkInstallOpen = !fState.apkInstallOpen;
          render();
          return;
        }
        if (btn.dataset.fmEditAccount !== undefined) {
          const key = btn.dataset.fmEditAccount;
          const acc = fState.accounts.find((a) => String(a.id || `${a.app_id}::${a.account_alias}`) === key);
          if (acc) {
            fState.editingAccountId = key;
            const opts = accountAppOptions(currentDevice());
            fState.accountCustomApp = !opts.some((o) => o.id === acc.app_id);
            render();
          }
          return;
        }
        if (btn.dataset.fmCancelEditAccount !== undefined) {
          fState.editingAccountId = "";
          fState.accountCustomApp = false;
          render();
          return;
        }
        if (btn.dataset.fmToggleAccountArchive !== undefined) {
          const dev = currentDevice();
          const key = btn.dataset.fmToggleAccountArchive;
          const acc = fState.accounts.find((a) => String(a.id || `${a.app_id}::${a.account_alias}`) === key);
          if (!dev || !acc) return;
          const curStatus = String(acc.status || "").trim().toLowerCase();
          const isArchived = curStatus === "archived";
          const storedPrev = String(acc.previous_status || fState.prevAccountStatusByKey[key] || "").trim().toLowerCase();
          const restoredStatus = (storedPrev && storedPrev !== "archived") ? storedPrev : "unprepared";
          const nextStatus = isArchived ? restoredStatus : "archived";
          const nextPayload = {
            ...acc,
            app_id: acc.app_id,
            account_alias: acc.account_alias || acc.display_name || acc.username || acc.app_id,
            status: nextStatus,
          };
          if (acc.id) nextPayload.id = acc.id;
          if (!isArchived) {
            const prior = (curStatus && curStatus !== "archived") ? curStatus : "unprepared";
            fState.prevAccountStatusByKey[key] = prior;
            nextPayload.previous_status = prior;
          }
          try {
            await api(`farm/devices/${encodeURIComponent(dev.id)}/accounts`, nextPayload);
            if (isArchived) delete fState.prevAccountStatusByKey[key];
            toast?.(nextStatus === "archived" ? "Account archived." : "Account restored.");
            await loadDeviceAccounts(dev.id);
            render();
          } catch (err) {
            toast?.(err.message || "Could not update account status.", true);
          }
          return;
        }
        if (btn.dataset.fmReconnect !== undefined) {
          const did = btn.dataset.fmReconnect;
          fState.reconnectBusyId = did;
          render();
          try {
            const res = await api(`farm/devices/${encodeURIComponent(did)}/reconnect`, {});
            toast?.(
              res.reconnected ? `Reconnected ${res.serial}.` : `Reconnect ended with state '${res.adb_state}'.`,
              !res.reconnected,
            );
            await loadCore({ force: true });
          } catch (err) {
            toast?.(err.message || "Could not reconnect device.", true);
          } finally {
            fState.reconnectBusyId = "";
            render();
          }
          return;
        }
        if (btn.dataset.fmRefreshReadiness !== undefined) {
          const dev = currentDevice();
          if (!dev) return;
          fState.refreshReadinessBusy = true;
          render();
          try {
            const resp = await api(`farm/devices/${encodeURIComponent(dev.id)}/readiness/refresh`, {
              profile_id: fState.selectedProfileId || dev.prep_profile_id || "",
              probe_adb: !state.config?.preview,
            });
            if (resp?.device) fState.devices = fState.devices.map((item) => item.id === dev.id ? resp.device : item);
            if (resp?.readiness) {
              fState.profileReport = resp.readiness;
              fState.profileReportsByDevice[dev.id] = resp.readiness;
            }
            await loadDeviceHistory(dev.id);
            toast?.(`Clock offset updated (${formatClockOffset(resp?.clock?.clock_offset_ms, "Unavailable")}).`);
          } catch (err) {
            toast?.(err.message || "Could not refresh readiness.", true);
          } finally {
            fState.refreshReadinessBusy = false;
            render();
          }
          return;
        }
        if (btn.dataset.fmRunProfile !== undefined) {
          const dev = currentDevice();
          if (!dev || !fState.selectedProfileId) return;
          try {
            fState.profileReport = await api(`farm/devices/${encodeURIComponent(dev.id)}/check-profile`, {
              profile_id: fState.selectedProfileId,
            });
            fState.profileReportsByDevice[dev.id] = fState.profileReport;
            render();
          } catch (err) {
            toast?.(err.message || "Could not run profile check.", true);
          }
          return;
        }
        if (btn.dataset.fmAssignProfile !== undefined) {
          const dev = currentDevice();
          if (!dev || !fState.selectedProfileId) return;
          try {
            await api(`farm/devices/${encodeURIComponent(dev.id)}/update`, { prep_profile_id: fState.selectedProfileId });
            toast?.("Default prep profile saved.");
            await loadCore({ force: true });
          } catch (err) {
            toast?.(err.message || "Could not save default profile.", true);
          }
          return;
        }
        if (btn.dataset.fmClearRole !== undefined) {
          const dev = currentDevice();
          if (!dev) return;
          try {
            await api(`farm/devices/${encodeURIComponent(dev.id)}/assign-role`, { role: "" });
            toast?.("Scenario role cleared.");
            onRoleAssigned?.(dev.id, "", "");
            await loadCore({ force: true });
          } catch (err) {
            toast?.(err.message || "Could not clear scenario role.", true);
          }
          return;
        }
        if (btn.dataset.fmCaptureSnap !== undefined) {
          const dev = currentDevice();
          if (!dev) return;
          try {
            await api(`farm/devices/${encodeURIComponent(dev.id)}/snapshot`, { reason: "manual" });
            toast?.("State record captured.");
            await loadDeviceSnapshots(dev.id);
            await loadDeviceHistory(dev.id);
            render();
          } catch (err) {
            toast?.(err.message || "Could not capture state record.", true);
          }
          return;
        }
        if (btn.dataset.fmRefreshAudit !== undefined) {
          const dev = currentDevice();
          if (!dev) return;
          await loadDeviceHistory(dev.id);
          render();
          return;
        }
        if (btn.dataset.fmToggleArchive !== undefined) {
          const did = btn.dataset.fmToggleArchive;
          const currentlyArchived = btn.dataset.fmArchived === "1";
          try {
            await api(`farm/devices/${encodeURIComponent(did)}/archive`, { archived: !currentlyArchived });
            toast?.(currentlyArchived ? "Device restored." : "Device archived.");
            await loadCore({ force: true });
          } catch (err) {
            toast?.(err.message || "Could not update archive status.", true);
          }
          return;
        }
        if (btn.dataset.fmReleaseLease !== undefined) {
          try {
            await api(`farm/leases/${encodeURIComponent(btn.dataset.fmReleaseLease)}/release`, { reason: "manual_release" });
            toast?.("Reservation released.");
            await loadCore({ force: true });
          } catch (err) {
            toast?.(err.message || "Could not release reservation.", true);
          }
          return;
        }
        if (btn.dataset.fmReapLeases !== undefined) {
          try {
            const resp = await api("farm/leases/reap-stale", {});
            toast?.(`Cleared ${resp?.reaped_count || 0} expired reservation(s).`);
            await loadCore({ force: true });
          } catch (err) {
            toast?.(err.message || "Could not clear expired reservations.", true);
          }
          return;
        }
        if (btn.dataset.fmProbeAppium !== undefined) {
          try {
            fState.appium = await api("farm/appium/status?probe=1");
            render();
          } catch (err) {
            toast?.(err.message || "Could not probe Appium.", true);
          }
          return;
        }
        if (btn.dataset.fmAppiumStop !== undefined) {
          const targetPort = Number(btn.dataset.fmAppiumStop);
          try {
            await api("farm/appium/stop", { port: targetPort });
            toast?.(`Stopped managed Appium on port ${targetPort}.`);
            await loadCore({ force: true });
          } catch (err) {
            toast?.(err.message || "Could not stop managed Appium.", true);
          }
          return;
        }
        if (btn.dataset.fmPopPreview !== undefined) {
          const dev = currentDevice();
          if (!dev) return;
          const bundleDir = String(fState.popBundleDirs[dev.id] || "").trim();
          if (!bundleDir) return;
          fState.popBusy = "preview";
          fState.popErrorByDevice[dev.id] = "";
          render();
          try {
            fState.popPreviewByDevice[dev.id] = await api(`farm/devices/${encodeURIComponent(dev.id)}/populate/preview`, {
              bundle_dir: bundleDir,
              include_videos: fState.popIncludeVideos,
              include_vcf: fState.popIncludeVcf,
              include_content_provider_contacts: fState.popIncludeContentContacts,
              content_origin: fState.popContentOrigins[dev.id] || "",
              confirm_disposable: true,
            });
            toast?.("Preview plan ready.");
          } catch (err) {
            fState.popErrorByDevice[dev.id] = err.message || "Preview failed.";
          } finally {
            fState.popBusy = "";
            render();
          }
          return;
        }
        if (btn.dataset.fmPopExecute !== undefined) {
          const dev = currentDevice();
          if (!dev || !fState.popDisposableConfirmed[dev.id]) return;
          const bundleDir = String(fState.popBundleDirs[dev.id] || "").trim();
          if (!bundleDir) return;
          fState.popBusy = "execute";
          fState.popErrorByDevice[dev.id] = "";
          render();
          try {
            const resp = await api(`farm/devices/${encodeURIComponent(dev.id)}/populate/execute`, {
              bundle_dir: bundleDir,
              confirm_disposable: true,
              include_videos: fState.popIncludeVideos,
              include_vcf: fState.popIncludeVcf,
              include_content_provider_contacts: fState.popIncludeContentContacts,
              content_origin: fState.popContentOrigins[dev.id] || "",
            });
            fState.popManifestByDevice[dev.id] = resp?.manifest || null;
            fState.popVerifyByDevice[dev.id] = null;
            fState.popRemoveByDevice[dev.id] = null;
            toast?.(`Populated ${resp?.manifest?.summary_counts?.verified ?? 0} verified fixture(s).`);
          } catch (err) {
            fState.popErrorByDevice[dev.id] = err.message || "Populate failed.";
          } finally {
            fState.popBusy = "";
            render();
          }
          return;
        }
        if (btn.dataset.fmPopVerify !== undefined) {
          const dev = currentDevice();
          if (!dev || !fState.popManifestByDevice[dev.id]) return;
          fState.popBusy = "verify";
          fState.popErrorByDevice[dev.id] = "";
          render();
          try {
            const resp = await api(`farm/devices/${encodeURIComponent(dev.id)}/populate/verify`, {
              manifest: fState.popManifestByDevice[dev.id],
            });
            fState.popVerifyByDevice[dev.id] = resp;
            toast?.(resp?.transfer?.transfer_verified ? "Fixtures verified." : "Verification reported issues.", !resp?.transfer?.transfer_verified);
          } catch (err) {
            fState.popErrorByDevice[dev.id] = err.message || "Verification failed.";
          } finally {
            fState.popBusy = "";
            render();
          }
          return;
        }
        if (btn.dataset.fmPopRemove !== undefined) {
          const dev = currentDevice();
          if (!dev || !fState.popManifestByDevice[dev.id] || !fState.popDisposableConfirmed[dev.id]) return;
          fState.popBusy = "remove";
          fState.popErrorByDevice[dev.id] = "";
          render();
          try {
            const resp = await api(`farm/devices/${encodeURIComponent(dev.id)}/populate/remove`, {
              manifest: fState.popManifestByDevice[dev.id],
              confirm_disposable: true,
            });
            fState.popRemoveByDevice[dev.id] = resp?.manifest || null;
            toast?.(`Removed ${resp?.manifest?.removed_count ?? 0} managed file(s).`);
          } catch (err) {
            fState.popErrorByDevice[dev.id] = err.message || "Removal failed.";
          } finally {
            fState.popBusy = "";
            render();
          }
          return;
        }
        if (btn.dataset.fmAvdRefresh !== undefined) {
          const p = loadAvds({ force: true });
          render();
          await p;
          render();
          return;
        }
        if (btn.dataset.fmAvdCreateToggle !== undefined) {
          fState.avdCreateOpen = !fState.avdCreateOpen;
          render();
          return;
        }
        if (btn.dataset.fmAvdStart !== undefined) {
          const name = btn.dataset.fmAvdStart;
          try {
            await api(`farm/avds/${encodeURIComponent(name)}/start`, {});
            toast?.(`Started ${name}.`);
            await loadAvds({ force: true });
            render();
          } catch (err) {
            toast?.(err.message || `Could not start ${name}.`, true);
          }
          return;
        }
        if (btn.dataset.fmAvdStop !== undefined) {
          const name = btn.dataset.fmAvdStop;
          try {
            await api(`farm/avds/${encodeURIComponent(name)}/stop`, {});
            toast?.(`Stopped ${name}.`);
            await loadAvds({ force: true });
            render();
          } catch (err) {
            toast?.(err.message || `Could not stop ${name}.`, true);
          }
          return;
        }
        if (btn.dataset.fmAvdSnapSave !== undefined) {
          const name = btn.dataset.fmAvdSnapSave;
          const snapName = (fState.avdSnapInputs[name] || "").trim() || "baseline";
          try {
            await api(`farm/avds/${encodeURIComponent(name)}/snapshot`, { action: "save", snapshot_name: snapName });
            toast?.(`Saved VM checkpoint '${snapName}'.`);
            const list = await api(`farm/avds/${encodeURIComponent(name)}/snapshots`);
            fState.avdSnapshots[name] = Array.isArray(list) ? list : (Array.isArray(list?.snapshots) ? list.snapshots : []);
            render();
          } catch (err) {
            toast?.(err.message || "Could not save VM checkpoint.", true);
          }
          return;
        }
        if (btn.dataset.fmAvdSnapRestore !== undefined) {
          const name = btn.dataset.fmAvdSnapRestore;
          const snapName = (fState.avdSnapInputs[name] || "").trim();
          if (!snapName) {
            toast?.("Enter a VM checkpoint name to restore.", true);
            return;
          }
          try {
            await api(`farm/avds/${encodeURIComponent(name)}/snapshot`, { action: "restore", snapshot_name: snapName });
            toast?.(`Restored VM checkpoint '${snapName}'.`);
            render();
          } catch (err) {
            toast?.(err.message || "Could not restore VM checkpoint.", true);
          }
          return;
        }
        if (btn.dataset.fmAvdSnapList !== undefined) {
          const name = btn.dataset.fmAvdSnapList;
          try {
            const list = await api(`farm/avds/${encodeURIComponent(name)}/snapshots`);
            fState.avdSnapshots[name] = Array.isArray(list) ? list : (Array.isArray(list?.snapshots) ? list.snapshots : []);
            render();
          } catch (err) {
            toast?.(err.message || "Could not list VM checkpoints.", true);
          }
          return;
        }
      }

      if (e.target.closest("[data-fm-stop-prop]")) return;
      const benchTarget = e.target.closest("[data-fm-select-bench]");
      if (benchTarget && benchTarget.dataset.fmSelectBench) {
        const did = benchTarget.dataset.fmSelectBench;
        fState.selectedDeviceId = did;
        fState.triageEditingAlias = false;
        render();
        const selDev = fState.devices.find((d) => d.id === did);
        if (selDev) void prefetchTriageDeviceData(selDev);
        return;
      }
      const row = e.target.closest("[data-fm-open-device]");
      if (row && row.dataset.fmOpenDevice) {
        openDrillIn(row.dataset.fmOpenDevice, "overview");
      }
    });
  }

  function applyRoute(target) {
    const mapped = mapSurfaceRoute(target);
    if (!mapped) return false;
    fState.surface = mapped.surface;
    if (mapped.liveSubTab) fState.liveSubTab = mapped.liveSubTab;
    if (mapped.section) {
      if (fState.selectedDeviceId) {
        fState.drillDeviceId = fState.selectedDeviceId;
        fState.drillSection = mapped.section;
      }
    } else if (mapped.surface !== "devices") {
      fState.drillDeviceId = "";
    }
    return true;
  }

  function setTab(tab) {
    if (!applyRoute(tab)) return;
    render();
    void loadActiveViewData();
  }

  function setView(view) {
    setTab(view);
  }

  async function open(opts = {}) {
    bindEvents();
    ensureThemeObserver();
    fState.opened = true;
    if (opts.deviceId) {
      fState.selectedDeviceId = opts.deviceId;
      fState.drillDeviceId = opts.deviceId;
      fState.deviceProfile = null;
      fState.profileReport = fState.profileReportsByDevice[opts.deviceId] || null;
      fState.appsReport = fState.appsByDevice[opts.deviceId] || null;
      fState.accounts = [];
      fState.history = fState.historyByDevice[opts.deviceId] || [];
      fState.snapshots = [];
      fState.envTransitions = [];
      fState.apkInstallOpen = false;
      fState.editingAccountId = "";
      fState.accountCustomApp = false;
      if (!opts.tab && !opts.view) fState.surface = "devices";
    }
    if (opts.tab || opts.view) {
      applyRoute(opts.tab || opts.view);
    }
    if (opts.section && DRILL_SECTIONS.some((s) => s.id === opts.section)) {
      fState.surface = "devices";
      if (fState.selectedDeviceId) {
        fState.drillDeviceId = fState.selectedDeviceId;
        fState.drillSection = opts.section;
      }
    }
    if (opts.stageBundle && typeof opts.stageBundle === "object" && fState.devices.length) {
      const targetVm = fState.devices.find((d) => isDisposableVirtualDevice(d))
        || fState.devices.find((d) => resolveDeviceKind(d) === "virtual" && !isProtectedAvd(d) && !d.archived)
        || null;
      if (targetVm) {
        fState.surface = "devices";
        fState.selectedDeviceId = targetVm.id;
        fState.drillDeviceId = targetVm.id;
        fState.drillSection = "provision";
        if (opts.stageBundle.localPath) {
          fState.popBundleDirs[targetVm.id] = String(opts.stageBundle.localPath);
        }
        if (opts.stageBundle.contentOrigin) {
          fState.popContentOrigins[targetVm.id] = String(opts.stageBundle.contentOrigin);
        }
      }
    }
    const mount = getMount();
    if (mount) {
      mount.hidden = false;
      mount.dataset.farmOpen = "true";
    }
    syncTheme();
    if (!fState.lastDevicesLoadedAt || opts.force || Date.now() - fState.lastDevicesLoadedAt >= REFRESH_COOLDOWN_MS) {
      await loadCore({ force: Boolean(opts.force) });
    } else {
      render();
      await loadActiveViewData();
    }
    if (opts.stageBundle && typeof opts.stageBundle === "object") {
      const targetVm = fState.devices.find((d) => isDisposableVirtualDevice(d))
        || fState.devices.find((d) => resolveDeviceKind(d) === "virtual" && !isProtectedAvd(d) && !d.archived)
        || null;
      if (targetVm) {
        if (opts.stageBundle.localPath) {
          fState.popBundleDirs[targetVm.id] = String(opts.stageBundle.localPath);
        }
        if (opts.stageBundle.contentOrigin) {
          fState.popContentOrigins[targetVm.id] = String(opts.stageBundle.contentOrigin);
        }
        if (fState.drillDeviceId !== targetVm.id || fState.drillSection !== "provision") {
          openDrillIn(targetVm.id, "provision");
        }
      } else {
        fState.surface = "virtual";
        render();
        toast?.("Select or start a disposable virtual phone to stage this dataset.", false);
      }
    }
  }

  function close() {
    fState.opened = false;
    fState.modal = null;
    fState.registerOpen = false;
    fState.registerSubmitting = false;
    fState.resetSubmitting = false;
    fState.registerDiscovery = null;
    fState.registerDiscoveryError = "";
    fState.triageEditingAlias = false;
    modalReturnFocus = null;
    modalReturnSelector = "";
    stopLiveRunPolling();
    clearLiveScreenTimer();
    const mount = getMount();
    if (mount) {
      mount.hidden = true;
      mount.dataset.farmOpen = "false";
    }
  }

  return { open, close, syncTheme, setTab, setView, refresh: refreshDevices, getDevices: () => fState.devices };
}
