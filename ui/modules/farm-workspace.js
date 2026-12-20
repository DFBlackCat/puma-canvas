import { esc as defaultEsc } from "/modules/text.js";

const INSPECTOR_TABS = [
  { id: "readiness", label: "Readiness" },
  { id: "apps", label: "Apps" },
  { id: "accounts", label: "Accounts" },
  { id: "snapshots", label: "Snapshots" },
  { id: "history", label: "History" },
  { id: "appium", label: "Appium" },
  { id: "avds", label: "AVDs" },
];

const KIND_FILTERS = [
  { id: "all", label: "All" },
  { id: "physical", label: "Physical" },
  { id: "virtual", label: "Virtual" },
  { id: "synthetic", label: "Synthetic" },
  { id: "unknown", label: "Unknown" },
];

const PROTECTED_AVDS = new Set(["Medium_Phone_API_35"]);

const DEFAULT_PREPARATION_NOTES = [
  {
    id: "mediastore_scan_file_api_level",
    title: "MediaStore scan_file indexing",
    status: "active_primary_scan_file",
    summary: "Uses content call scan_file as the primary MediaStore indexer on API 29+ (including Android 15); falls back to MEDIA_SCANNER_SCAN_FILE only when content call fails or on API < 29.",
    owner_package_caveat: "Files pushed via ADB shell typically show owner_package_name as NULL or com.android.shell rather than the target app; MediaStore visibility does not prove app-internal DB import.",
  },
  {
    id: "android15_contacts_empty_stdout",
    title: "Android 15 raw_contacts insert empty stdout",
    status: "advisory",
    summary: "On Android 15 (API 35), content insert into raw_contacts may exit 0 with empty stdout. PUMA diffs raw_contacts _id values before and after insert rather than guessing _id=1.",
  },
  {
    id: "chrome_124_ua_masking",
    title: "Chrome 124 reduced User-Agent masking",
    status: "advisory",
    summary: "Chrome 124 emits 'Android 10; K' in its reduced User-Agent regardless of actual OS version. Read ro.build.version.release and ro.build.version.sdk via ADB instead.",
  },
];

function formatClockOffset(ms, missingLabel = "Unavailable") {
  if (ms === null || ms === undefined || ms === "") return missingLabel;
  const num = Number(ms);
  if (!Number.isFinite(num)) return missingLabel;
  const abs = Math.abs(num);
  if (abs < 1000) return `${num >= 0 ? "+" : "-"}${Math.round(abs)} ms`;
  const sec = (num / 1000).toFixed(1);
  return `${num >= 0 ? "+" : ""}${sec} s`;
}

function formatBytes(bytes) {
  const n = Number(bytes);
  if (!Number.isFinite(n) || n < 0) return "0 B";
  if (n < 1024) return `${Math.round(n)} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(2)} MB`;
}

function resolveDeviceKind(devOrKind) {
  if (typeof devOrKind === "string") {
    const val = devOrKind.trim().toLowerCase();
    if (val === "synthetic") return "synthetic";
    if (val === "virtual" || val === "emulator") return "virtual";
    if (val === "physical") return "physical";
    return "unknown";
  }
  const dev = devOrKind;
  if (!dev || typeof dev !== "object") return "unknown";
  const details = dev.details && typeof dev.details === "object" ? dev.details : {};
  const serial = String(dev.serial || "").trim().toLowerCase();
  const envRaw = String(dev.device_environment || dev.environment_kind || "").trim().toLowerCase();
  if (details.is_synthetic || dev.is_synthetic || envRaw === "synthetic") return "synthetic";
  if (/^emulator-\d{4,5}$/.test(serial) || serial.startsWith("emulator-")) return "virtual";
  if (envRaw === "virtual" || envRaw === "emulator") return "virtual";
  if (envRaw === "physical") return "physical";
  return "unknown";
}

function isDisposableEmulatorDevice(dev) {
  if (!dev || typeof dev !== "object") return false;
  const kind = resolveDeviceKind(dev);
  const serial = String(dev.serial || "").trim();
  const isProtected = PROTECTED_AVDS.has(dev.friendly_name) || PROTECTED_AVDS.has(dev.details?.avd_name) || Boolean(dev.details?.protected);
  return kind === "virtual" && /^emulator-\d{4,5}$/i.test(serial) && !isProtected && !dev.archived;
}

function populateBlockedMessage(dev, isPreviewMode) {
  if (!dev) return "Select a device first.";
  if (isPreviewMode) return "Disabled in preview mode — device writes are turned off.";
  const kind = resolveDeviceKind(dev);
  if (kind === "physical") return "Disabled on physical phones. Populate & Prepare only runs on disposable virtual emulators.";
  if (kind === "synthetic") return "Disabled for simulated fixtures without a live emulator serial.";
  const isProtected = PROTECTED_AVDS.has(dev.friendly_name) || PROTECTED_AVDS.has(dev.details?.avd_name) || Boolean(dev.details?.protected);
  if (isProtected) return "Disabled on protected baseline AVD (Medium_Phone_API_35).";
  if (dev.archived) return "Disabled for archived devices.";
  if (!/^emulator-\d{4,5}$/i.test(String(dev.serial || "").trim())) {
    return "Requires an active disposable local emulator serial (emulator-XXXX).";
  }
  return "";
}

function formatShortIso(iso) {
  const raw = String(iso || "").trim();
  if (!raw) return "—";
  const dt = new Date(raw);
  if (Number.isNaN(dt.getTime())) return raw.slice(0, 19);
  return dt.toLocaleString("en-GB", {
    year: "numeric",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function originPillHtml(origin, esc) {
  const val = String(origin || "unknown").trim().toLowerCase();
  if (val === "generated") return `<span class="fm-pill is-accent">Generated</span>`;
  if (val === "user_supplied") return `<span class="fm-pill is-violet">User-supplied</span>`;
  if (val === "template_derived") return `<span class="fm-pill is-warn">Template-derived</span>`;
  if (val === "real_observed") return `<span class="fm-pill is-good">Real observed</span>`;
  return `<span class="fm-pill">${esc(val.replaceAll("_", " ") || "Unknown")}</span>`;
}

function kindPillHtml(devOrKind, esc) {
  const val = resolveDeviceKind(devOrKind);
  if (val === "physical") return `<span class="fm-pill is-accent">Physical</span>`;
  if (val === "virtual") return `<span class="fm-pill is-violet">Virtual</span>`;
  if (val === "synthetic") return `<span class="fm-pill is-warn">Synthetic</span>`;
  return `<span class="fm-pill">${esc("Unknown")}</span>`;
}

function availabilityPillHtml(avail, esc) {
  const val = String(avail || "offline").toLowerCase();
  const labels = {
    ready: ["Ready", "is-good"],
    busy: ["Busy", "is-warn"],
    needs_prep: ["Needs prep", "is-bad"],
    offline: ["Offline", ""],
    archived: ["Archived", ""],
  };
  const [label, cls] = labels[val] || [val, ""];
  return `<span class="fm-pill ${cls}">${esc(label)}</span>`;
}

function checkStatusPillHtml(status, esc) {
  const val = String(status || "unknown").toLowerCase();
  const map = {
    pass: ["Pass", "is-good"],
    fail: ["Fail", "is-bad"],
    warn: ["Warn", "is-warn"],
    unknown: ["Unknown", ""],
  };
  const [label, cls] = map[val] || [val, ""];
  return `<span class="fm-pill ${cls}">${esc(label)}</span>`;
}

const COMPAT_CLASSIFICATIONS = [
  { id: "demonstrated_compatible", label: "Demonstrated compatible", cls: "is-good" },
  { id: "partially_compatible", label: "Partially compatible", cls: "is-accent" },
  { id: "version_difference", label: "Version difference", cls: "is-warn" },
  { id: "preparation_required", label: "Preparation required", cls: "is-warn" },
  { id: "known_incompatible", label: "Known incompatible", cls: "is-bad" },
  { id: "untested", label: "Untested", cls: "" },
  { id: "unavailable", label: "Unavailable", cls: "is-muted" },
];

const COMPAT_META = Object.fromEntries(COMPAT_CLASSIFICATIONS.map((c) => [c.id, c]));

function compatClassPillHtml(classification, esc) {
  const raw = String(classification || "untested").toLowerCase();
  const meta = COMPAT_META[raw] || { label: raw.replaceAll("_", " "), cls: "" };
  return `<span class="fm-pill ${meta.cls}">${esc(meta.label)}</span>`;
}

function legacyStatusToClassification(status) {
  const map = {
    Installed: "untested",
    "Version difference": "version_difference",
    Untested: "untested",
    Unavailable: "unavailable",
  };
  return map[status] || "untested";
}

function normalizeAppsCompatibility(raw, dev) {
  if (!raw || typeof raw !== "object") return null;
  if (raw.classifications && raw.summary && typeof raw.summary.demonstrated_compatible === "number") {
    return raw;
  }
  const apps = (raw.apps || []).map((a) => {
    const cls = a.classification || legacyStatusToClassification(a.status);
    return {
      ...a,
      package_name: a.package_name || a.package || "",
      reference_version: a.reference_version || (a.pins || [])[0] || "",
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
  const summary = Object.fromEntries(COMPAT_CLASSIFICATIONS.map((c) => [c.id, 0]));
  for (const row of apps) {
    if (summary[row.classification] !== undefined) summary[row.classification] += 1;
    else summary.untested += 1;
  }
  return {
    device_id: raw.device_id || dev?.id || "",
    device_name: raw.device_name || dev?.friendly_name || "",
    environment_kind: dev?.environment_kind || "unknown",
    classifications: COMPAT_CLASSIFICATIONS,
    summary,
    total_apps: apps.length,
    apps,
    other_installed: raw.other_installed || [],
  };
}

function accountStatusPillHtml(status, esc) {
  const val = String(status || "unprepared").toLowerCase();
  const map = {
    ready: ["Ready", "is-good"],
    pending: ["Pending", "is-warn"],
    needs_attention: ["Needs attention", "is-bad"],
    unprepared: ["Unprepared", ""],
  };
  const [label, cls] = map[val] || [val, ""];
  return `<span class="fm-pill ${cls}">${esc(label)}</span>`;
}

function eventTypePillHtml(eventType, esc) {
  const val = String(eventType || "updated").toLowerCase();
  let cls = "";
  if (
    val === "registered" || val === "discovered" || val === "lease_acquired" ||
    val === "avd_started" || val === "appium_started" ||
    val === "device_reconnected" || val === "apk_installed"
  ) {
    cls = "is-accent";
  } else if (
    val === "role_assigned" || val === "snapshot_saved" ||
    val === "snapshot_restored" || val === "account_updated" ||
    val === "compatibility_recorded"
  ) {
    cls = "is-violet";
  } else if (val === "lease_reaped" || val === "archived" || val === "readiness_changed") {
    cls = "is-warn";
  } else if (val === "apk_install_failed" || val === "device_reconnect_failed") {
    cls = "is-bad";
  }
  return `<span class="fm-pill ${cls}">${esc(val.replaceAll("_", " "))}</span>`;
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

export function createFarmWorkspace({
  $, state, api, esc = defaultEsc, toast,
  onUseInCanvas, onViewInJournal, onDevicesChanged, onRoleAssigned, onOpenSyntheticStudio,
}) {
  const fState = {
    opened: false,
    loading: false,
    error: "",
    warnings: [],
    summary: null,
    devices: [],
    profiles: [],
    leases: [],
    appium: null,
    selectedDeviceId: "",
    activeTab: "readiness",
    kindFilter: "all",
    showArchived: false,
    search: "",
    renameDeviceId: "",
    renameDraft: "",
    registerOpen: false,
    appFilter: "all",
    apkInstallOpen: false,
    apkBusy: false,
    reconnectBusyId: "",
    selectedProfileId: "",
    profileReport: null,
    appsReport: null,
    accounts: [],
    history: [],
    snapshots: [],
    avdAvailable: true,
    avdMessage: "",
    avdSdk: null,
    avds: [],
    avdSnapshots: {},
    avdCreateOpen: false,
    avdSnapInputs: {},
    envTransitions: [],
    prepNotes: [],
    readinessClock: null,
    readinessRefreshedAt: "",
    refreshReadinessBusy: false,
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

  function selectedDevice() {
    return fState.devices.find((d) => d.id === fState.selectedDeviceId) || null;
  }

  function filteredDevices() {
    const q = fState.search.trim().toLowerCase();
    return fState.devices.filter((d) => {
      if (!fState.showArchived && d.archived) return false;
      if (fState.kindFilter !== "all" && resolveDeviceKind(d) !== fState.kindFilter) return false;
      if (!q) return true;
      return [d.id, d.friendly_name, d.serial, d.model, d.manufacturer, d.android_version, d.connection_type, d.notes]
        .some((v) => String(v || "").toLowerCase().includes(q));
    });
  }

  function updateTopbarBadge() {
    const badge = $("#farm-count-badge");
    if (!badge) return;
    const count = Number(fState.summary?.active_leases || 0);
    badge.textContent = String(count);
    badge.hidden = !Number.isFinite(count) || count <= 0;
  }

  async function loadCore() {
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
      ]);
      fState.summary = summary || null;
      fState.devices = Array.isArray(devResp?.devices) ? devResp.devices : [];
      fState.profiles = Array.isArray(profResp?.profiles) ? profResp.profiles : [];
      fState.leases = Array.isArray(leaseResp?.leases) ? leaseResp.leases : [];
      fState.appium = appiumResp || null;
      if (!fState.selectedDeviceId || !fState.devices.some((d) => d.id === fState.selectedDeviceId)) {
        const firstActive = fState.devices.find((d) => !d.archived) || fState.devices[0] || null;
        fState.selectedDeviceId = firstActive ? firstActive.id : "";
      }
      const dev = selectedDevice();
      if (dev && !fState.selectedProfileId) {
        fState.selectedProfileId = dev.prep_profile_id || fState.profiles[0]?.id || "";
      }
      updateTopbarBadge();
    } catch (err) {
      fState.error = err.message || "Could not load PUMA Farm inventory.";
    } finally {
      fState.loading = false;
    }
    render();
    await loadInspectorData();
  }

  async function loadEnvironmentTransitions(deviceId) {
    if (!deviceId) {
      fState.envTransitions = [];
      return;
    }
    try {
      const resp = await api(`farm/devices/${encodeURIComponent(deviceId)}/environment-transitions?limit=30`);
      if (fState.selectedDeviceId === deviceId) {
        fState.envTransitions = Array.isArray(resp?.transitions) ? resp.transitions : [];
      }
    } catch {
      if (fState.selectedDeviceId === deviceId) {
        fState.envTransitions = [];
      }
    }
  }

  async function loadInspectorData() {
    const dev = selectedDevice();
    if (fState.activeTab === "avds") {
      await loadAvds();
      render();
      return;
    }
    if (fState.activeTab === "appium") {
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
      render();
      return;
    }
    if (!dev) {
      fState.profileReport = null;
      fState.appsReport = null;
      fState.accounts = [];
      fState.history = [];
      fState.snapshots = [];
      fState.envTransitions = [];
      render();
      return;
    }
    try {
      if (fState.activeTab === "readiness") {
        const pid = fState.selectedProfileId || dev.prep_profile_id || fState.profiles[0]?.id || "";
        const tasks = [loadEnvironmentTransitions(dev.id)];
        if (pid) {
          fState.selectedProfileId = pid;
          tasks.push(
            api(`farm/devices/${encodeURIComponent(dev.id)}/check-profile`, { profile_id: pid })
              .then((rep) => {
                if (fState.selectedDeviceId === dev.id) fState.profileReport = rep;
              })
          );
        } else {
          fState.profileReport = null;
        }
        await Promise.all(tasks);
      } else if (fState.activeTab === "apps") {
        let matrix = null;
        try {
          matrix = await api(`farm/devices/${encodeURIComponent(dev.id)}/compatibility`);
        } catch (compatErr) {
          if (compatErr.status === 404 || compatErr.status === 501) {
            matrix = await api(`farm/devices/${encodeURIComponent(dev.id)}/apps`);
          } else {
            throw compatErr;
          }
        }
        fState.appsReport = normalizeAppsCompatibility(matrix, dev);
      } else if (fState.activeTab === "accounts") {
        const resp = await api(`farm/devices/${encodeURIComponent(dev.id)}/accounts`);
        fState.accounts = Array.isArray(resp?.accounts) ? resp.accounts : [];
      } else if (fState.activeTab === "history") {
        const [resp] = await Promise.all([
          api(`farm/devices/${encodeURIComponent(dev.id)}/history?limit=150`),
          loadEnvironmentTransitions(dev.id),
        ]);
        fState.history = Array.isArray(resp?.events) ? resp.events : [];
      } else if (fState.activeTab === "snapshots") {
        const resp = await api(`farm/devices/${encodeURIComponent(dev.id)}/snapshots`);
        fState.snapshots = Array.isArray(resp?.snapshots) ? resp.snapshots : [];
      }
    } catch (err) {
      toast?.(err.message || "Could not load device details.", true);
    }
    render();
  }

  async function loadAvds() {
    try {
      const [sdkResp, listResp] = await Promise.all([
        api("farm/avds/sdk"),
        api("farm/avds"),
      ]);
      fState.avdAvailable = true;
      fState.avdMessage = "";
      fState.avdSdk = sdkResp || null;
      fState.avds = Array.isArray(listResp) ? listResp : (Array.isArray(listResp?.avds) ? listResp.avds : []);
    } catch (err) {
      if (err.status === 501) {
        fState.avdAvailable = false;
        fState.avdMessage = err.message || "AVD management is not enabled in this build yet.";
        fState.avdSdk = null;
        fState.avds = [];
      } else {
        fState.avdAvailable = true;
        fState.avdMessage = err.message || "Could not load virtual devices.";
      }
    }
  }

  function renderStatusLine() {
    const s = fState.summary;
    if (!s) return "Loading inventory…";
    const parts = [
      `${s.total} device${s.total === 1 ? "" : "s"}`,
      `${s.ready} ready`,
    ];
    if (s.active_leases > 0) parts.push(`${s.active_leases} leased`);
    if (s.archived > 0) parts.push(`${s.archived} archived`);
    const appiumLabel = fState.appium?.preview_mode
      ? "Appium off (demo)"
      : fState.appium?.any_reachable
        ? "Appium online"
        : "Appium offline";
    parts.push(appiumLabel);
    return parts.join(" · ");
  }

  function renderRegisterDrawerHtml() {
    if (!fState.registerOpen) return "";
    return `
      <form id="fm-register-form" class="fm-register-drawer" autocomplete="off">
        <div class="fm-register-head">
          <strong>Register device</strong>
          <button type="button" class="fm-btn fm-btn-xs" data-fm-close-register>Cancel</button>
        </div>
        <div class="fm-form-grid">
          <label class="fm-field">Friendly name
            <input name="friendly_name" class="fm-input" required maxlength="100" placeholder="Lab Pixel 8">
          </label>
          <label class="fm-field">Kind
            <select name="environment_kind" class="fm-select">
              <option value="physical">Physical</option>
              <option value="virtual">Virtual</option>
              <option value="unknown">Unknown</option>
            </select>
          </label>
          <label class="fm-field">Serial / Endpoint
            <input name="serial" class="fm-input" maxlength="120" placeholder="emulator-5554">
          </label>
          <label class="fm-field">Manufacturer
            <input name="manufacturer" class="fm-input" maxlength="80" placeholder="Google">
          </label>
          <label class="fm-field">Model
            <input name="model" class="fm-input" maxlength="120" placeholder="Pixel 8">
          </label>
          <label class="fm-field">Android version
            <input name="android_version" class="fm-input" maxlength="40" placeholder="14">
          </label>
          <label class="fm-field">Availability
            <select name="availability" class="fm-select">
              <option value="offline">Offline</option>
              <option value="ready">Ready</option>
              <option value="needs_prep">Needs prep</option>
            </select>
          </label>
          <label class="fm-field">Battery %
            <input name="battery_pct" type="number" min="0" max="100" class="fm-input" placeholder="85">
          </label>
          <label class="fm-field">Free storage (MB)
            <input name="storage_free_mb" type="number" min="0" class="fm-input" placeholder="4096">
          </label>
          <label class="fm-field">Locale
            <input name="locale" class="fm-input" maxlength="40" placeholder="en-GB">
          </label>
          <label class="fm-field">Timezone
            <input name="timezone" class="fm-input" maxlength="80" placeholder="Europe/London">
          </label>
          <label class="fm-field fm-field-wide">Notes
            <input name="notes" class="fm-input" maxlength="1200" placeholder="Optional lab notes">
          </label>
        </div>
        <div class="fm-form-actions">
          <button type="button" class="fm-btn" data-fm-close-register>Cancel</button>
          <button type="submit" class="fm-btn fm-btn-primary">Save device</button>
        </div>
      </form>`;
  }

  function renderDeviceRowsHtml() {
    const rows = filteredDevices();
    if (fState.loading && !fState.devices.length) {
      return `<tr><td colspan="8" class="fm-empty">Loading farm inventory…</td></tr>`;
    }
    if (!rows.length) {
      return `<tr><td colspan="8" class="fm-empty">No devices match the current filter. Refresh inventory to scan ADB, or register a device manually.</td></tr>`;
    }
    return rows.map((d) => {
      const selected = d.id === fState.selectedDeviceId;
      const renaming = d.id === fState.renameDeviceId;
      const modelLine = [d.android_version ? `Android ${d.android_version}` : "", d.model || d.manufacturer].filter(Boolean).join(" · ") || "—";
      const battText = d.battery_pct === null || d.battery_pct === undefined ? "—" : `${d.battery_pct}%${d.charging ? " ⚡" : ""}`;
      const leasePort = d.active_lease_id
        ? `<span class="fm-mono">${esc(d.appium_port ? `:${d.appium_port}` : "leased")}</span>`
        : `<span class="fm-muted">—</span>`;
      const nameCell = renaming
        ? `<div class="fm-rename-inline" data-fm-stop-prop>
             <input type="text" class="fm-input" data-fm-rename-input value="${esc(fState.renameDraft)}" maxlength="100" aria-label="New device name">
             <button type="button" class="fm-btn fm-btn-xs fm-btn-primary" data-fm-rename-save="${esc(d.id)}">Save</button>
             <button type="button" class="fm-btn fm-btn-xs" data-fm-rename-cancel>Cancel</button>
           </div>`
        : `<div class="fm-dev-primary">
             <span class="fm-dev-name">${esc(d.friendly_name || d.model || d.id)}${d.canvas_role ? ` <span class="fm-pill is-violet" style="margin-left:4px;">${esc(d.canvas_role)}</span>` : ""}</span>
             <span class="fm-dev-meta">${esc(d.serial || d.id)}</span>
           </div>`;
      return `
        <tr class="fm-device-row${selected ? " is-selected" : ""}${d.archived ? " is-archived" : ""}" data-fm-select-device="${esc(d.id)}">
          <td>${nameCell}</td>
          <td>${kindPillHtml(d, esc)}</td>
          <td>${availabilityPillHtml(d.availability, esc)}</td>
          <td>${esc(modelLine)}</td>
          <td class="fm-mono">${esc(battText)}</td>
          <td class="fm-mono" title="${esc(d.details?.clock_measurement_error || (d.clock_offset_ms === null || d.clock_offset_ms === undefined ? "Clock offset unavailable" : "Host-to-device clock offset"))}">${esc(formatClockOffset(d.clock_offset_ms))}</td>
          <td>${leasePort}</td>
          <td>
            <div class="fm-row-actions" data-fm-stop-prop>
              <button type="button" class="fm-btn fm-btn-xs" data-fm-reconnect="${esc(d.id)}" title="Recover ADB connectivity for this serial"${d.archived || !d.serial || state.config?.preview || fState.reconnectBusyId === d.id ? " disabled" : ""}>${fState.reconnectBusyId === d.id ? "Reconnecting…" : "Reconnect"}</button>
              <button type="button" class="fm-btn fm-btn-xs" data-fm-rename-start="${esc(d.id)}" title="Rename device">Rename</button>
              <button type="button" class="fm-btn fm-btn-xs" data-fm-use-canvas="${esc(d.id)}" title="Switch to Build and select this device">Use in Canvas</button>
              <button type="button" class="fm-btn fm-btn-xs" data-fm-view-journal="${esc(d.id)}" title="Open Journal filtered to this device">View in Journal</button>
              <button type="button" class="fm-btn fm-btn-xs${d.archived ? "" : " fm-btn-danger"}" data-fm-toggle-archive="${esc(d.id)}" data-fm-archived="${d.archived ? "1" : "0"}">${d.archived ? "Restore" : "Archive"}</button>
            </div>
          </td>
        </tr>`;
    }).join("");
  }

  function renderEpochSectionHtml(dev, transitions) {
    const latest = Array.isArray(transitions) && transitions.length ? transitions[0] : null;
    const epochId = String(latest?.environment_epoch_id || dev?.details?.environment_epoch_id || "").trim();
    const clockObj = fState.readinessClock;
    const offsetRaw = clockObj && Object.prototype.hasOwnProperty.call(clockObj, "clock_offset_ms")
      ? clockObj.clock_offset_ms
      : (latest ? latest.clock_offset_ms : dev?.clock_offset_ms);
    const hasOffset = offsetRaw !== null && offsetRaw !== undefined && offsetRaw !== "" && Number.isFinite(Number(offsetRaw));
    const offsetText = formatClockOffset(offsetRaw, "Unavailable");
    const clockErr = String(clockObj?.clock_measurement_error || latest?.clock_measurement_error || dev?.details?.clock_measurement_error || "").trim();
    const clockSrc = String(clockObj?.clock_source || latest?.clock_source || dev?.details?.clock_source || "").trim();

    const rowsHtml = (transitions || []).slice(0, 6).map((t) => {
      const tEpoch = String(t.environment_epoch_id || "");
      const tOffset = formatClockOffset(t.clock_offset_ms, "Unavailable");
      const tHasOffset = t.clock_offset_ms !== null && t.clock_offset_ms !== undefined && t.clock_offset_ms !== "" && Number.isFinite(Number(t.clock_offset_ms));
      return `
        <div class="fm-epoch-item">
          <div class="fm-epoch-item-head">
            ${eventTypePillHtml(t.event_type, esc)}
            <span class="fm-mono" title="${esc(tEpoch)}">${esc(tEpoch ? tEpoch.slice(0, 18) : "—")}${tEpoch.length > 18 ? "…" : ""}</span>
            <span class="fm-pill ${tHasOffset ? "is-good" : "is-warn"}" title="${esc(t.clock_measurement_error || (t.clock_source ? `Source: ${t.clock_source}` : "Clock offset status"))}">${esc(tOffset)}</span>
          </div>
          <div class="fm-muted">${esc(formatShortIso(t.transition_at))}${t.snapshot_name ? ` · snapshot <span class="fm-mono">${esc(t.snapshot_name)}</span>` : ""}</div>
        </div>`;
    }).join("");

    return `
      <div class="fm-card">
        <div class="fm-card-head">
          <h3>Environment Epoch &amp; Clock</h3>
          <button type="button" class="fm-btn fm-btn-xs" data-fm-refresh-readiness${dev.archived || fState.refreshReadinessBusy ? " disabled" : ""}>${fState.refreshReadinessBusy ? "Refreshing…" : "Refresh readiness"}</button>
        </div>
        <div class="fm-epoch-strip">
          <div class="fm-epoch-chip">
            <span class="fm-epoch-lbl">Epoch</span>
            <span class="fm-mono" title="${esc(epochId || "No epoch transition recorded yet")}">${esc(epochId || "None recorded")}</span>
          </div>
          <div class="fm-epoch-chip">
            <span class="fm-epoch-lbl">Clock offset</span>
            <span class="fm-pill ${hasOffset ? "is-good" : "is-warn"}" title="${esc(clockErr || (clockSrc ? `Source: ${clockSrc}` : "Fresh clock offset measurement"))}">${esc(offsetText)}</span>
          </div>
          ${clockSrc ? `<span class="fm-muted">src: <span class="fm-mono">${esc(clockSrc)}</span></span>` : ""}
          ${fState.readinessRefreshedAt ? `<span class="fm-muted">refreshed ${esc(formatShortIso(fState.readinessRefreshedAt))}</span>` : ""}
        </div>
        ${!hasOffset && clockErr ? `<p class="fm-muted">Clock probe unavailable: ${esc(clockErr)}</p>` : ""}
        ${rowsHtml
          ? `<details class="fm-details"><summary>Recent transitions (${esc((transitions || []).length)})</summary><div class="fm-epoch-list">${rowsHtml}</div></details>`
          : `<p class="fm-muted">No environment transitions recorded yet for this device.</p>`}
      </div>`;
  }

  function renderPreparationNotesDetailsHtml(dev) {
    const notes = Array.isArray(fState.prepNotes) && fState.prepNotes.length ? fState.prepNotes : DEFAULT_PREPARATION_NOTES;
    const osMajor = String(dev?.android_version || "").split(".")[0].trim();
    const itemsHtml = notes.map((n) => {
      const id = String(n.id || "");
      const status = String(n.status || "advisory");
      const active = status.startsWith("active") || (id === "android15_contacts_empty_stdout" && osMajor === "15");
      const text = n.summary || n.symptom || "";
      const mitigation = n.mitigation ? ` Mitigation: ${n.mitigation}` : "";
      const caveat = n.owner_package_caveat ? ` ${n.owner_package_caveat}` : "";
      return `
        <div class="fm-note-item">
          <div class="fm-inline-row" style="justify-content:space-between;">
            <strong>${esc(n.title || id)}</strong>
            <span class="fm-pill ${active ? "is-warn" : ""}">${esc(active ? "Active note" : "Advisory")}</span>
          </div>
          <p class="fm-muted">${esc(`${text}${mitigation}${caveat}`.trim())}</p>
        </div>`;
    }).join("");
    return `
      <details class="fm-details fm-prep-notes">
        <summary>Compatibility &amp; preparation notes (${esc(notes.length)})</summary>
        <div class="fm-note-list">${itemsHtml}</div>
      </details>`;
  }

  function renderPopulatePrepareCardHtml(dev) {
    const isPreviewMode = Boolean(state.config?.preview);
    const blockedReason = populateBlockedMessage(dev, isPreviewMode);
    const bundleDir = fState.popBundleDirs[dev.id] || "";
    const contentOrigin = fState.popContentOrigins[dev.id] || "";
    const confirmed = Boolean(fState.popDisposableConfirmed[dev.id]);
    const preview = fState.popPreviewByDevice[dev.id] || null;
    const manifest = fState.popManifestByDevice[dev.id] || null;
    const verifyRes = fState.popVerifyByDevice[dev.id] || null;
    const removeRes = fState.popRemoveByDevice[dev.id] || null;
    const popErr = fState.popErrorByDevice[dev.id] || "";
    const busy = fState.popBusy;
    const canPreview = Boolean(!blockedReason && bundleDir.trim() && !busy);
    const canExecute = Boolean(!blockedReason && bundleDir.trim() && confirmed && !busy);
    const canVerify = Boolean(!blockedReason && manifest && !busy);
    const canRemove = Boolean(!blockedReason && manifest && confirmed && !busy);

    const previewHtml = preview ? `
      <div class="fm-pop-status">
        <div class="fm-inline-row" style="justify-content:space-between;">
          <strong>Preview plan</strong>
          ${originPillHtml(preview.content_origin, esc)}
        </div>
        <div class="fm-muted">${esc(preview.practitioner_summary || "")}</div>
        <div class="fm-inline-row">
          <span class="fm-pill">${esc(preview.file_count ?? 0)} file${(preview.file_count ?? 0) === 1 ? "" : "s"}</span>
          <span class="fm-pill">${esc(preview.directory_count ?? 0)} dir${(preview.directory_count ?? 0) === 1 ? "" : "s"}</span>
          <span class="fm-pill">${esc(formatBytes(preview.total_bytes || 0))}</span>
          <span class="fm-pill is-warn">Disposable only</span>
        </div>
        ${Array.isArray(preview.destination_roots) && preview.destination_roots.length
          ? `<div class="fm-muted">Targets: ${preview.destination_roots.map((r) => `<code class="fm-mono">${esc(r)}</code>`).join(" · ")}</div>`
          : `<div class="fm-muted">Allowed roots: <code class="fm-mono">/sdcard/Download/PUMA_SYNTHETIC</code> · <code class="fm-mono">/sdcard/Pictures/PUMA_SYNTHETIC</code></div>`}
        ${Array.isArray(preview.plan?.resources) && preview.plan.resources.length ? `
          <details class="fm-details">
            <summary>Planned resources (${esc(preview.plan.resources.length)})</summary>
            <div class="fm-table-scroll" style="max-height:170px;">
              <table class="fm-table">
                <thead><tr><th>Type</th><th>Destination</th><th>Method</th></tr></thead>
                <tbody>
                  ${preview.plan.resources.slice(0, 20).map((r) => `
                    <tr>
                      <td>${esc(r.resource_type || "—")}</td>
                      <td class="fm-mono" style="overflow-wrap:anywhere;">${esc(r.destination || "—")}</td>
                      <td class="fm-mono">${esc(r.method || "—")}</td>
                    </tr>`).join("")}
                </tbody>
              </table>
            </div>
          </details>` : ""}
      </div>` : "";

    const manifestHtml = manifest && !removeRes ? `
      <div class="fm-pop-status">
        <div class="fm-inline-row" style="justify-content:space-between;">
          <strong>Staged manifest ready</strong>
          ${originPillHtml(manifest.content_origin, esc)}
        </div>
        <div class="fm-inline-row">
          <span class="fm-pill is-good">${esc(manifest.summary_counts?.verified ?? 0)} verified</span>
          ${(manifest.summary_counts?.mismatch || 0) > 0 ? `<span class="fm-pill is-bad">${esc(manifest.summary_counts.mismatch)} mismatch</span>` : ""}
          ${(manifest.summary_counts?.failed || 0) > 0 ? `<span class="fm-pill is-bad">${esc(manifest.summary_counts.failed)} failed</span>` : ""}
          <span class="fm-pill">Method: ${esc(manifest.execution_method || "farm_provisioned")}</span>
        </div>
      </div>` : "";

    const verifyHtml = verifyRes ? (() => {
      const tr = verifyRes.transfer || {};
      const av = verifyRes.app_visibility || {};
      const msSummary = tr.media_index_summary || {};
      const msStatus = String(av.mediastore_status || "unverified").toLowerCase();
      const msTone = msStatus === "indexed_verified" ? "is-good" : msStatus === "indexed_pending" || msStatus === "partial" ? "is-warn" : msStatus === "failed" ? "is-bad" : "";
      const ownerRows = Array.isArray(av.items) ? av.items.slice(0, 8) : [];
      return `
        <div class="fm-pop-status">
          <div class="fm-inline-row" style="justify-content:space-between;">
            <strong>Verification report</strong>
            <span class="fm-pill ${tr.transfer_verified ? "is-good" : "is-bad"}">${tr.transfer_verified ? "SHA-256 Verified" : "Transfer Unverified"}</span>
          </div>
          <div class="fm-inline-row">
            <span class="fm-pill ${msTone}">MediaStore: ${esc(msStatus)}</span>
            <span class="fm-pill">indexed_verified: ${esc(msSummary.indexed_verified ?? 0)}</span>
            ${(msSummary.indexed_pending || 0) > 0 ? `<span class="fm-pill is-warn">indexed_pending: ${esc(msSummary.indexed_pending)}</span>` : ""}
            <span class="fm-pill ${av.app_db_visibility === "observed" ? "is-good" : "is-warn"}">App DB: ${esc(av.app_db_visibility || "not_observed")}</span>
          </div>
          ${av.honesty_note ? `<div class="fm-pop-caveat">${esc(av.honesty_note)}</div>` : ""}
          ${ownerRows.length ? `
            <div class="fm-table-scroll" style="max-height:150px;">
              <table class="fm-table">
                <thead><tr><th>Destination</th><th>MediaStore</th><th>owner_package_name</th></tr></thead>
                <tbody>
                  ${ownerRows.map((it) => `
                    <tr>
                      <td class="fm-mono" style="overflow-wrap:anywhere;">${esc(it.destination || "—")}</td>
                      <td>${esc(it.media_index_status || "unverified")}</td>
                      <td class="fm-mono">${esc(it.owner_package_name || "NULL")}</td>
                    </tr>`).join("")}
                </tbody>
              </table>
            </div>` : ""}
        </div>`;
    })() : "";

    const removeHtml = removeRes ? `
      <div class="fm-pop-status">
        <div class="fm-inline-row" style="justify-content:space-between;">
          <strong>Removal complete</strong>
          <span class="fm-pill ${removeRes.removal_verified ? "is-good" : "is-warn"}">${removeRes.removal_verified ? "Removal verified" : "Review required"}</span>
        </div>
        <div class="fm-inline-row">
          <span class="fm-pill">removed_count: ${esc(removeRes.removed_count ?? 0)}</span>
          <span class="fm-pill">removed_at: ${esc(formatShortIso(removeRes.removed_at))}</span>
          ${(removeRes.orphan_mediastore_rows || 0) > 0
            ? `<span class="fm-pill is-warn fm-orphan-warn">Orphan MediaStore rows: ${esc(removeRes.orphan_mediastore_rows)}</span>`
            : `<span class="fm-pill is-good">0 orphan rows</span>`}
        </div>
        ${(removeRes.orphan_mediastore_rows || 0) > 0
          ? `<div class="fm-pop-caveat">Stale MediaStore rows remain after deleting files. Re-run media scan or restore the emulator baseline snapshot before the next run.</div>`
          : ""}
      </div>` : "";

    return `
      <div class="fm-card">
        <div class="fm-card-head">
          <h3>Populate &amp; Prepare</h3>
          ${kindPillHtml(dev, esc)}
        </div>
        <p class="fm-muted">Stages fixtures strictly under <code class="fm-mono">/sdcard/Download/PUMA_SYNTHETIC</code> or <code class="fm-mono">/sdcard/Pictures/PUMA_SYNTHETIC</code> on disposable emulators only. Provisioning is distinct from forensic extraction.</p>
        ${blockedReason ? `<div class="fm-banner is-warn" style="border-radius:var(--fm-radius-sm);border:1px solid var(--fm-warn-border);">${esc(blockedReason)}</div>` : ""}
        ${popErr ? `<div class="fm-banner is-bad" style="border-radius:var(--fm-radius-sm);border:1px solid var(--fm-bad-border);">${esc(popErr)}</div>` : ""}
        <div class="fm-pop-grid">
          <label class="fm-field fm-field-wide">Local bundle directory
            <input type="text" class="fm-input fm-mono" data-fm-pop-bundle value="${esc(bundleDir)}" placeholder="C:\\path\\to\\generated_or_imported_bundle"${blockedReason ? " disabled" : ""}>
          </label>
          <label class="fm-field">Content origin override
            <select class="fm-select" data-fm-pop-origin${blockedReason ? " disabled" : ""}>
              <option value=""${contentOrigin === "" ? " selected" : ""}>Auto from manifest</option>
              <option value="generated"${contentOrigin === "generated" ? " selected" : ""}>Generated</option>
              <option value="user_supplied"${contentOrigin === "user_supplied" ? " selected" : ""}>User-supplied</option>
              <option value="template_derived"${contentOrigin === "template_derived" ? " selected" : ""}>Template-derived</option>
            </select>
          </label>
        </div>
        <div class="fm-inline-row" style="gap:12px;">
          <label class="fm-toggle-label"><input type="checkbox" data-fm-pop-bool="popIncludeVideos"${fState.popIncludeVideos ? " checked" : ""}${blockedReason ? " disabled" : ""}><span>Videos</span></label>
          <label class="fm-toggle-label"><input type="checkbox" data-fm-pop-bool="popIncludeVcf"${fState.popIncludeVcf ? " checked" : ""}${blockedReason ? " disabled" : ""}><span>.vcf contacts</span></label>
          <label class="fm-toggle-label"><input type="checkbox" data-fm-pop-bool="popIncludeContentContacts"${fState.popIncludeContentContacts ? " checked" : ""}${blockedReason ? " disabled" : ""}><span>Contacts provider (opt-in)</span></label>
        </div>
        <label class="fm-toggle-label fm-pop-confirm">
          <input type="checkbox" data-fm-pop-confirm${confirmed ? " checked" : ""}${blockedReason ? " disabled" : ""}>
          <span>I confirm this emulator is disposable and authorised for managed fixture writes/removal.</span>
        </label>
        <div class="fm-inline-row">
          <button type="button" class="fm-btn fm-btn-xs" data-fm-pop-preview${canPreview ? "" : " disabled"}>${busy === "preview" ? "Previewing…" : "Preview"}</button>
          <button type="button" class="fm-btn fm-btn-xs fm-btn-primary" data-fm-pop-execute${canExecute ? "" : " disabled"}>${busy === "execute" ? "Populating…" : "Populate"}</button>
          <button type="button" class="fm-btn fm-btn-xs" data-fm-pop-verify${canVerify ? "" : " disabled"}>${busy === "verify" ? "Verifying…" : "Verify"}</button>
          <button type="button" class="fm-btn fm-btn-xs fm-btn-danger" data-fm-pop-remove${canRemove ? "" : " disabled"}>${busy === "remove" ? "Removing…" : "Remove managed files"}</button>
        </div>
        ${previewHtml}
        ${manifestHtml}
        ${verifyHtml}
        ${removeHtml}
      </div>`;
  }

  function renderReadinessTab(dev) {
    if (!dev) {
      return `<div class="fm-empty">Select a device from the table to inspect readiness and prep profiles.</div>`;
    }
    const profileOpts = fState.profiles.map((p) =>
      `<option value="${esc(p.id)}"${p.id === fState.selectedProfileId ? " selected" : ""}>${esc(p.name)}</option>`
    ).join("");
    const report = fState.profileReport;
    const checksHtml = report?.checks?.length
      ? report.checks.map((c) => `
          <div class="fm-check-row">
            <span class="fm-check-label">${esc(c.label)}${c.required ? "" : " (optional)"}</span>
            ${checkStatusPillHtml(c.status, esc)}
            <span class="fm-check-detail">Expected: ${esc(c.expected)} · Actual: ${esc(c.actual)} — ${esc(c.detail)}</span>
          </div>`).join("")
      : `<p class="fm-muted">Select a profile and click Check profile.</p>`;
    return `
      <div class="fm-card">
        <div class="fm-card-head">
          <h3>${esc(dev.friendly_name || dev.id)}</h3>
          <div class="fm-inline-row">
            ${kindPillHtml(dev, esc)}
            <button type="button" class="fm-btn fm-btn-xs" data-fm-reconnect="${esc(dev.id)}"${dev.archived || !dev.serial || state.config?.preview || fState.reconnectBusyId === dev.id ? " disabled" : ""}>${fState.reconnectBusyId === dev.id ? "Reconnecting…" : "Reconnect"}</button>
            ${availabilityPillHtml(dev.availability, esc)}
          </div>
        </div>
        <div class="fm-kv-grid">
          <div class="fm-kv"><span>Serial</span><span class="fm-mono">${esc(dev.serial || "—")}</span></div>
          <div class="fm-kv"><span>Connection</span><span>${esc(dev.connection_type || "—")}</span></div>
          <div class="fm-kv"><span>Storage free</span><span class="fm-mono">${dev.storage_free_mb !== null && dev.storage_free_mb !== undefined ? `${esc(dev.storage_free_mb)} MB` : "—"}</span></div>
          <div class="fm-kv"><span>Resolution</span><span class="fm-mono">${esc(dev.resolution || "—")}</span></div>
          <div class="fm-kv"><span>Locale / TZ</span><span>${esc([dev.locale, dev.timezone].filter(Boolean).join(" · ") || "—")}</span></div>
          <div class="fm-kv"><span>Last seen</span><span>${esc(formatShortIso(dev.last_seen_at))}</span></div>
          <div class="fm-kv"><span>Canvas role</span><span>${dev.canvas_role ? `<span class="fm-pill is-violet">${esc(dev.canvas_role)}</span>` : "Unassigned"}</span></div>
          <div class="fm-kv"><span>Scenario scope</span><span class="fm-mono">${esc(dev.canvas_role_meta?.scenario_id || "—")}</span></div>
        </div>
        ${renderPreparationNotesDetailsHtml(dev)}
      </div>

      ${renderEpochSectionHtml(dev, fState.envTransitions)}
      ${renderPopulatePrepareCardHtml(dev)}

      <form id="fm-role-form" class="fm-card">
        <div class="fm-card-head">
          <h3>Assign to Canvas role</h3>
          ${dev.canvas_role ? `<button type="button" class="fm-btn fm-btn-xs" data-fm-clear-role>Clear role</button>` : ""}
        </div>
        <p class="fm-muted">Feeds this authoritative Farm device record into Canvas scenarios without duplicating inventory.</p>
        <div class="fm-inline-row">
          <input name="role" list="fm-role-suggestions" class="fm-input" style="flex:1 1 130px;" maxlength="80" placeholder="Sender, Receiver, Observer…" value="${esc(dev.canvas_role || "")}" aria-label="Canvas role name">
          <datalist id="fm-role-suggestions">
            <option value="Sender"></option>
            <option value="Receiver"></option>
            <option value="Observer"></option>
            <option value="Baseline"></option>
          </datalist>
          <input name="scenario_id" class="fm-input" style="flex:1 1 120px;" maxlength="120" placeholder="Scenario ID (optional)" value="${esc(dev.canvas_role_meta?.scenario_id || "")}" aria-label="Scenario ID">
          <button type="submit" class="fm-btn fm-btn-primary fm-btn-xs"${dev.archived ? " disabled" : ""}>Assign role</button>
        </div>
      </form>

      <div class="fm-card">
        <div class="fm-card-head">
          <h3>Prep profile check</h3>
          ${report ? availabilityPillHtml(report.overall, esc) : ""}
        </div>
        <div class="fm-inline-row">
          <select id="fm-profile-select" class="fm-select" style="flex:1 1 180px;">${profileOpts}</select>
          <button type="button" class="fm-btn fm-btn-primary" data-fm-run-profile>Check profile</button>
          <button type="button" class="fm-btn" data-fm-assign-profile>Save default</button>
        </div>
        ${report?.profile_description ? `<p class="fm-muted">${esc(report.profile_description)}</p>` : ""}
        <div class="fm-check-list">${checksHtml}</div>
      </div>

      <form id="fm-notes-form" class="fm-card">
        <div class="fm-card-head">
          <h3>Device notes &amp; metadata</h3>
          <button type="submit" class="fm-btn fm-btn-xs fm-btn-primary">Save metadata</button>
        </div>
        <div class="fm-form-grid" style="grid-template-columns:repeat(2,minmax(0,1fr));">
          <label class="fm-field">Kind
            <select name="environment_kind" class="fm-select">
              <option value="physical"${resolveDeviceKind(dev) === "physical" ? " selected" : ""}>Physical</option>
              <option value="virtual"${resolveDeviceKind(dev) === "virtual" ? " selected" : ""}>Virtual</option>
              <option value="unknown"${resolveDeviceKind(dev) === "unknown" ? " selected" : ""}>Unknown</option>
            </select>
          </label>
          <label class="fm-field">Timezone
            <input name="timezone" class="fm-input" value="${esc(dev.timezone || "")}" placeholder="Europe/London">
          </label>
          <label class="fm-field">Locale
            <input name="locale" class="fm-input" value="${esc(dev.locale || "")}" placeholder="en-GB">
          </label>
          <label class="fm-field">Free storage (MB)
            <input name="storage_free_mb" type="number" min="0" class="fm-input" value="${dev.storage_free_mb ?? ""}">
          </label>
        </div>
        <label class="fm-field">Notes
          <textarea name="notes" class="fm-textarea" rows="2" maxlength="1200">${esc(dev.notes || "")}</textarea>
        </label>
      </form>`;
  }

  function renderAppsTab(dev) {
    if (!dev) return `<div class="fm-empty">Select a device to inspect app compatibility, diagnostics, and APK controls.</div>`;
    const report = fState.appsReport;
    if (!report) return `<div class="fm-empty">Loading app compatibility…</div>`;
    const sum = report.summary || {};
    const isProtected = PROTECTED_AVDS.has(dev.friendly_name) || PROTECTED_AVDS.has(dev.details?.avd_name) || Boolean(dev.details?.protected);
    const isPhysical = dev.environment_kind === "physical";
    const isVirtual = dev.environment_kind === "virtual";
    const apkDisabled = Boolean(dev.archived || state.config?.preview || isProtected || fState.apkBusy);

    const filterBtns = [
      `<button type="button" class="fm-seg-btn" data-fm-app-filter="all" aria-pressed="${fState.appFilter === "all"}">All (${esc(report.total_apps ?? (report.apps || []).length)})</button>`,
      ...COMPAT_CLASSIFICATIONS.map((c) => {
        const count = Number(sum[c.id] || 0);
        const toneCls = c.cls ? ` ${c.cls}` : "";
        return `<button type="button" class="fm-seg-btn fm-compat-chip${toneCls}" data-fm-app-filter="${esc(c.id)}" aria-pressed="${fState.appFilter === c.id}">${esc(c.label)}: ${esc(count)}</button>`;
      }),
    ].join("");

    const apps = (report.apps || []).filter((a) => fState.appFilter === "all" || a.classification === fState.appFilter);
    const cardsHtml = apps.length
      ? apps.map((a) => {
          const supCount = Number(a.supported_action_count ?? (a.supported_actions || []).length ?? 0);
          const testedCount = Number(a.tested_action_count ?? Object.keys(a.tested_actions || {}).length ?? 0);
          const passedCount = Number(a.passed_action_count ?? 0);
          const pct = supCount > 0 ? Math.min(100, Math.round((passedCount / supCount) * 100)) : 0;
          const verDiff = a.installed_version && a.reference_version && a.installed_version.toLowerCase() !== a.reference_version.toLowerCase();
          const testedEntries = Object.entries(a.tested_actions || {});
          const prepList = Array.isArray(a.prep_requirements) ? a.prep_requirements : [];
          const hasTech = Boolean(a.last_diagnostic_technical || testedEntries.length || prepList.length || a.limitations || (a.last_tested_config && Object.keys(a.last_tested_config).length));
          const actionRows = testedEntries.map(([actName, info]) => {
            const st = String(info?.status || "untested");
            const pillCls = st === "pass" ? "is-good" : st === "fail" ? "is-bad" : "";
            const adapters = Array.isArray(info?.adapters_applied) && info.adapters_applied.length
              ? ` · adapters: ${info.adapters_applied.join(", ")}`
              : "";
            return `<div class="fm-compat-act"><span class="fm-mono">${esc(actName)}</span><span class="fm-pill ${pillCls}">${esc(st)}</span><span class="fm-muted">${esc(`pass ${info?.passed_count || 0} / fail ${info?.failed_count || 0}${adapters}`)}</span></div>`;
          }).join("");

          const techBlock = hasTech
            ? `<details class="fm-details">
                 <summary>Technical diagnostics</summary>
                 ${a.last_diagnostic_technical ? `<pre class="fm-pre">${esc(a.last_diagnostic_technical)}</pre>` : ""}
                 ${actionRows ? `<div class="fm-compat-acts">${actionRows}</div>` : ""}
                 ${prepList.length ? `<div class="fm-muted" style="margin-top:6px;"><strong>Preparation:</strong> ${esc(prepList.join(" · "))}</div>` : ""}
                 ${a.limitations ? `<div class="fm-muted" style="margin-top:4px;"><strong>Limitations:</strong> ${esc(a.limitations)}</div>` : ""}
                 ${a.last_tested_config && Object.keys(a.last_tested_config).length ? `<pre class="fm-pre">${esc(JSON.stringify(a.last_tested_config, null, 2))}</pre>` : ""}
               </details>`
            : "";

          return `
            <article class="fm-compat-card" data-fm-compat-cls="${esc(a.classification)}">
              <div class="fm-card-head">
                <div>
                  <strong>${esc(a.name || a.app_id)}</strong>
                  <div class="fm-dev-meta">${esc(a.package_name || a.app_id || "—")}</div>
                </div>
                ${compatClassPillHtml(a.classification, esc)}
              </div>
              <div class="fm-compat-meta">
                <div><span class="fm-compat-lbl">Installed</span> <span class="fm-mono">${esc(a.installed_version || "—")}</span></div>
                <div><span class="fm-compat-lbl">Ref</span> <span class="fm-mono">${esc(a.reference_version || "—")}</span>${verDiff ? ` <span class="fm-pill is-warn" style="height:17px;font-size:10px;">diff</span>` : ""}</div>
                <div><span class="fm-compat-lbl">Actions</span> <span class="fm-mono">${esc(`${testedCount} tested / ${supCount} supported`)}</span></div>
              </div>
              ${supCount > 0 ? `<div class="fm-progress" title="${esc(`${passedCount} of ${supCount} supported actions passed`)}"><span style="width:${pct}%"></span></div>` : ""}
              ${a.last_diagnostic_summary ? `<p class="fm-compat-summary">${esc(a.last_diagnostic_summary)}</p>` : ""}
              ${techBlock}
            </article>`;
        }).join("")
      : `<div class="fm-empty" style="padding:16px;">No apps match this compatibility classification filter.</div>`;

    const apkDrawerHtml = fState.apkInstallOpen
      ? `<form id="fm-apk-form" class="fm-apk-drawer" autocomplete="off">
           <div class="fm-card-head">
             <strong>Install local APK</strong>
             <button type="button" class="fm-btn fm-btn-xs" data-fm-apk-toggle>Cancel</button>
           </div>
           <p class="fm-muted">${
             isProtected
               ? "This device is protected (Medium_Phone_API_35). Local APK installation is refused."
               : isVirtual
                 ? "Installs a local .apk onto this disposable virtual device only, recording its SHA-256 hash in device history."
                 : "This is a non-disposable device. APK installation is blocked by default unless explicitly overridden below."
           }</p>
           <label class="fm-field">Local APK path
             <input name="apk_path" class="fm-input" required placeholder="C:\\path\\to\\app.apk"${apkDisabled ? " disabled" : ""}>
           </label>
           <label class="fm-toggle-label">
             <input type="checkbox" name="replace" checked${apkDisabled ? " disabled" : ""}>
             <span>Replace existing installation (<code>adb install -r</code>)</span>
           </label>
           ${isPhysical ? `<label class="fm-toggle-label"><input type="checkbox" name="allow_physical"${apkDisabled ? " disabled" : ""}><span>Allow installation on this physical device (explicit override)</span></label>` : ""}
           <div class="fm-form-actions">
             <button type="button" class="fm-btn fm-btn-xs" data-fm-apk-toggle>Cancel</button>
             <button type="submit" class="fm-btn fm-btn-xs fm-btn-primary"${apkDisabled ? " disabled" : ""}>${fState.apkBusy ? "Installing…" : "Install APK"}</button>
           </div>
         </form>`
      : "";

    const other = report.other_installed || [];
    const otherHtml = other.length
      ? `<details class="fm-details">
           <summary>Other installed packages (${other.length})</summary>
           <table class="fm-table" style="margin-top:6px;">
             <thead><tr><th>Package</th><th>Version</th></tr></thead>
             <tbody>${other.slice(0, 60).map((o) => `<tr><td class="fm-mono">${esc(o.package)}</td><td class="fm-mono">${esc(o.app_version || "—")}</td></tr>`).join("")}</tbody>
           </table>
         </details>`
      : "";

    return `
      <div class="fm-card">
        <div class="fm-card-head">
          <h3>App compatibility matrix</h3>
          <div class="fm-inline-row">
            <button type="button" class="fm-btn fm-btn-xs" data-fm-reconnect="${esc(dev.id)}"${dev.archived || !dev.serial || state.config?.preview || fState.reconnectBusyId === dev.id ? " disabled" : ""}>${fState.reconnectBusyId === dev.id ? "Reconnecting…" : "Reconnect"}</button>
            <button type="button" class="fm-btn fm-btn-xs fm-btn-primary" data-fm-apk-toggle${dev.archived || state.config?.preview ? " disabled" : ""}>Install local APK…</button>
          </div>
        </div>
        ${apkDrawerHtml}
        <div class="fm-seg fm-seg-wrap fm-compat-filters" role="group" aria-label="Compatibility classification filter">${filterBtns}</div>
        <div class="fm-compat-list">${cardsHtml}</div>
        ${otherHtml}
      </div>`;
  }

  function renderAccountsTab(dev) {
    if (!dev) return `<div class="fm-empty">Select a device to manage account aliases and preparation status.</div>`;
    const rowsHtml = fState.accounts.length
      ? fState.accounts.map((a) => `
          <tr>
            <td><strong>${esc(a.account_alias)}</strong><div class="fm-dev-meta">${esc(a.app_id)}</div></td>
            <td>${accountStatusPillHtml(a.status, esc)}</td>
            <td>${esc(a.notes || "—")}</td>
            <td class="fm-muted">${esc(formatShortIso(a.updated_at))}</td>
          </tr>`).join("")
      : `<tr><td colspan="4" class="fm-empty" style="padding:14px;">No account aliases recorded for this device yet.</td></tr>`;
    return `
      <form id="fm-account-form" class="fm-card" autocomplete="off">
        <div class="fm-card-head">
          <h3>Add or update account alias</h3>
          <button type="submit" class="fm-btn fm-btn-primary fm-btn-xs">Save account</button>
        </div>
        <div class="fm-form-grid" style="grid-template-columns:repeat(2,minmax(0,1fr));">
          <label class="fm-field">App ID
            <input name="app_id" class="fm-input" required maxlength="120" placeholder="signal">
          </label>
          <label class="fm-field">Account alias
            <input name="account_alias" class="fm-input" required maxlength="120" placeholder="Lab Account A">
          </label>
          <label class="fm-field">Preparation status
            <select name="status" class="fm-select">
              <option value="unprepared">Unprepared</option>
              <option value="pending">Pending</option>
              <option value="ready">Ready</option>
              <option value="needs_attention">Needs attention</option>
            </select>
          </label>
          <label class="fm-field">Notes
            <input name="notes" class="fm-input" maxlength="1000" placeholder="Optional setup notes">
          </label>
        </div>
      </form>
      <div class="fm-card">
        <div class="fm-card-head">
          <h3>Accounts &amp; preparation status</h3>
          <span class="fm-muted">${esc(fState.accounts.length)} recorded</span>
        </div>
        <div class="fm-table-scroll" style="max-height:360px;">
          <table class="fm-table">
            <thead><tr><th>Alias / App</th><th>Status</th><th>Notes</th><th>Updated</th></tr></thead>
            <tbody>${rowsHtml}</tbody>
          </table>
        </div>
      </div>`;
  }

  function renderHistoryTab(dev) {
    if (!dev) return `<div class="fm-empty">Select a device to inspect persistent state history.</div>`;
    const listHtml = fState.history.length
      ? fState.history.map((ev) => `
          <div class="fm-snap-item">
            <div class="fm-snap-head">
              <div class="fm-inline-row">
                ${eventTypePillHtml(ev.event_type, esc)}
                <strong>${esc(formatShortIso(ev.occurred_at))}</strong>
              </div>
              ${ev.actor ? `<span class="fm-muted">by ${esc(ev.actor)}</span>` : ""}
            </div>
            <div>${esc(ev.summary || ev.event_type)}</div>
            ${ev.details && Object.keys(ev.details).length ? `<details class="fm-details"><summary>Event details</summary><pre class="fm-pre">${esc(JSON.stringify(ev.details, null, 2))}</pre></details>` : ""}
          </div>`).join("")
      : `<p class="fm-muted">No lifecycle events recorded for this device yet.</p>`;
    return `
      ${renderEpochSectionHtml(dev, fState.envTransitions)}
      <div class="fm-card">
        <div class="fm-card-head">
          <h3>Device state history</h3>
          <button type="button" class="fm-btn fm-btn-xs" data-fm-refresh-history>Refresh</button>
        </div>
        <p class="fm-muted">Persistent log of registration, discovery, renames, readiness changes, leases, snapshots, AVD events, archive actions, and Canvas role assignments.</p>
        <div class="fm-snap-list">${listHtml}</div>
      </div>`;
  }

  function renderSnapshotsTab(dev) {
    if (!dev) return `<div class="fm-empty">Select a device to view immutable environment snapshots.</div>`;
    const listHtml = fState.snapshots.length
      ? fState.snapshots.map((s) => {
          const body = s.snapshot || {};
          return `
            <div class="fm-snap-item">
              <div class="fm-snap-head">
                <strong>${esc(formatShortIso(s.captured_at))}</strong>
                <div class="fm-inline-row">
                  <span class="fm-pill">${esc(s.reason)}</span>
                  ${availabilityPillHtml(body.availability || "offline", esc)}
                </div>
              </div>
              <div class="fm-muted">
                SHA-256 <span class="fm-mono">${esc(String(s.sha256 || "").slice(0, 12))}</span> ·
                Battery ${body.battery_pct !== null && body.battery_pct !== undefined ? `${esc(body.battery_pct)}%` : "—"} ·
                Clock ${esc(formatClockOffset(body.clock_offset_ms))} ·
                ${esc((body.packages || []).length)} apps
              </div>
              <details class="fm-details">
                <summary>View snapshot JSON</summary>
                <pre class="fm-pre">${esc(JSON.stringify(body, null, 2))}</pre>
              </details>
            </div>`;
        }).join("")
      : `<p class="fm-muted">No snapshots recorded for this device yet.</p>`;
    return `
      <div class="fm-card">
        <div class="fm-card-head">
          <h3>Immutable snapshots</h3>
          <button type="button" class="fm-btn fm-btn-primary fm-btn-xs" data-fm-capture-snap>Capture snapshot</button>
        </div>
        <p class="fm-muted">Each snapshot preserves device state independently from subsequent updates.</p>
        <div class="fm-snap-list">${listHtml}</div>
      </div>`;
  }

  function renderAppiumTab(dev) {
    const devLease = dev ? fState.leases.find((l) => l.device_id === dev.id && l.status === "active") : null;
    const leaseControlHtml = !dev
      ? `<p class="fm-muted">Select a device to acquire or release a reservation lease.</p>`
      : devLease
        ? `<div class="fm-inline-row" style="justify-content:space-between;">
             <span>Leased by <strong>${esc(devLease.owner)}</strong> on port <span class="fm-mono">${esc(devLease.appium_port ?? "—")}</span> until ${esc(formatShortIso(devLease.expires_at))}</span>
             <button type="button" class="fm-btn fm-btn-danger fm-btn-xs" data-fm-release-lease="${esc(devLease.id)}">Release lease</button>
           </div>`
        : `<form id="fm-lease-form" class="fm-inline-row">
             <input name="owner" class="fm-input" style="flex:1 1 130px;" placeholder="Owner" value="practitioner">
             <input name="ttl_seconds" type="number" min="30" max="86400" class="fm-input" style="width:90px;" value="900" title="TTL seconds">
             <button type="submit" class="fm-btn fm-btn-primary fm-btn-xs"${dev.archived ? " disabled" : ""}>Acquire lease</button>
           </form>`;
    const leasesRows = fState.leases.length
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
      : `<tr><td colspan="5" class="fm-empty" style="padding:12px;">No active leases.</td></tr>`;
    const ports = fState.appium?.ports || [];
    const managedRange = fState.appium?.managed_port_range || { start: 4725, end: 4799 };
    const portsRows = ports.length
      ? ports.map((p) => {
          const ownership = p.ownership || (p.state === "managed" ? "managed" : p.state === "external" ? "external" : "none");
          const isManaged = ownership === "managed";
          const ownerPill = isManaged
            ? `<span class="fm-pill is-accent">managed${p.managed_pid ? ` #${esc(p.managed_pid)}` : ""}</span>`
            : ownership === "external"
              ? `<span class="fm-pill is-warn">external</span>`
              : ownership === "external_reserved"
                ? `<span class="fm-pill">reserved</span>`
                : `<span class="fm-pill">—</span>`;
          const actionCell = isManaged
            ? `<button type="button" class="fm-btn fm-btn-xs fm-btn-danger" data-fm-appium-stop="${esc(p.port)}">Stop</button>`
            : ownership === "external"
              ? `<span class="fm-muted" title="External Appium instances are protected and never stopped by PUMA Farm">Protected</span>`
              : `<span class="fm-muted">—</span>`;
          return `
            <tr>
              <td class="fm-mono">${esc(p.port)}</td>
              <td>${ownerPill}</td>
              <td>${p.reachable ? (p.ready ? `<span class="fm-pill is-good">Ready</span>` : `<span class="fm-pill is-warn">Reachable</span>`) : `<span class="fm-pill">Not responding</span>`}</td>
              <td class="fm-mono">${esc(p.version || "—")}</td>
              <td>${actionCell}</td>
            </tr>`;
        }).join("")
      : `<tr><td colspan="5" class="fm-empty" style="padding:12px;">No Appium pool records yet.</td></tr>`;
    return `
      <div class="fm-card">
        <div class="fm-card-head">
          <h3>Selected device lease</h3>
          <button type="button" class="fm-btn fm-btn-xs" data-fm-reap-leases>Reap stale leases</button>
        </div>
        ${leaseControlHtml}
      </div>
      <div class="fm-card">
        <div class="fm-card-head"><h3>Active leases</h3></div>
        <table class="fm-table">
          <thead><tr><th>Device</th><th>Owner</th><th>Port</th><th>Expires</th><th></th></tr></thead>
          <tbody>${leasesRows}</tbody>
        </table>
      </div>
      <div class="fm-card">
        <div class="fm-card-head">
          <h3>Appium port pool (${esc(fState.appium?.port_range?.start ?? 4723)}–${esc(fState.appium?.port_range?.end ?? 4799)})</h3>
          <button type="button" class="fm-btn fm-btn-xs" data-fm-probe-appium>Probe status</button>
        </div>
        <p class="fm-muted">Managed servers allocate strictly from ports ${esc(managedRange.start)}–${esc(managedRange.end)}. External Appium processes (such as port 4723) are protected and never stopped by PUMA Farm.</p>
        <form id="fm-appium-start-form" class="fm-inline-row">
          <input name="port" type="number" min="${esc(managedRange.start)}" max="${esc(managedRange.end)}" class="fm-input" style="width:158px;" placeholder="Auto (${esc(managedRange.start)}–${esc(managedRange.end)})" aria-label="Managed Appium port">
          <button type="submit" class="fm-btn fm-btn-primary fm-btn-xs"${state.config?.preview ? " disabled" : ""}>Start managed Appium</button>
        </form>
        <table class="fm-table">
          <thead><tr><th>Port</th><th>Ownership</th><th>HTTP /status</th><th>Version</th><th>Control</th></tr></thead>
          <tbody>${portsRows}</tbody>
        </table>
      </div>`;
  }

  function renderAvdsTab() {
    if (!fState.avdAvailable) {
      return `
        <div class="fm-card">
          <div class="fm-card-head">
            <h3>Virtual Devices (AVDs)</h3>
            <span class="fm-pill">Unavailable</span>
          </div>
          <p class="fm-muted">${esc(fState.avdMessage || "AVD management is not enabled in this build yet.")}</p>
        </div>`;
    }
    const rawSdk = fState.avdSdk || {};
    const sdk = rawSdk.sdk && typeof rawSdk.sdk === "object" ? rawSdk.sdk : rawSdk;
    const rawImages = Array.isArray(sdk.system_images) ? sdk.system_images : [];
    const sysImages = rawImages
      .map((img) => (typeof img === "string" ? img : String(img?.id || img?.package || img?.path || "")))
      .filter(Boolean);
    const sdkRow = `
      <div class="fm-kv-grid">
        <div class="fm-kv"><span>Android SDK</span><span>${sdk.sdk_root ? esc(sdk.sdk_root) : (sdk.found || sdk.installed ? "Detected" : "Not detected")}</span></div>
        <div class="fm-kv"><span>Emulator binary</span><span>${sdk.emulator_available || sdk.emulator ? "Available" : "Missing"}</span></div>
        <div class="fm-kv"><span>avdmanager</span><span>${sdk.avdmanager_available || sdk.avdmanager ? "Available" : "Missing"}</span></div>
        <div class="fm-kv"><span>System images</span><span>${esc(sysImages.length)}</span></div>
      </div>`;
    const createForm = fState.avdCreateOpen
      ? `<form id="fm-avd-create-form" class="fm-avd-row">
           <strong>Create disposable AVD</strong>
           <div class="fm-form-grid" style="grid-template-columns:repeat(2,minmax(0,1fr));">
             <label class="fm-field">Name
               <input name="name" class="fm-input" required pattern="[A-Za-z0-9._-]{1,64}" placeholder="puma_disposable_35">
             </label>
             <label class="fm-field">System image
               <input name="system_image" class="fm-input" placeholder="system-images;android-35;google_apis;x86_64" value="${esc(sysImages[0] || "")}">
             </label>
           </div>
           <div class="fm-form-actions">
             <button type="button" class="fm-btn fm-btn-xs" data-fm-avd-create-toggle>Cancel</button>
             <button type="submit" class="fm-btn fm-btn-xs fm-btn-primary">Create AVD</button>
           </div>
         </form>`
      : "";
    const avdList = fState.avds.length
      ? fState.avds.map((avd) => {
          const name = typeof avd === "string" ? avd : String(avd.name || "");
          const isProtected = PROTECTED_AVDS.has(name) || Boolean(avd?.protected);
          const running = Boolean(avd?.running || avd?.state === "running");
          const snapVal = fState.avdSnapInputs[name] || "";
          const snaps = Array.isArray(fState.avdSnapshots[name]) ? fState.avdSnapshots[name] : null;
          return `
            <div class="fm-avd-row${isProtected ? " is-protected" : ""}">
              <div class="fm-card-head">
                <div class="fm-inline-row">
                  <strong class="fm-mono">${esc(name)}</strong>
                  ${isProtected ? `<span class="fm-pill is-warn" title="Protected baseline AVD — excluded from disposable cleanup">Protected</span>` : `<span class="fm-pill">Disposable</span>`}
                  ${running ? `<span class="fm-pill is-good">Running</span>` : `<span class="fm-pill">Stopped</span>`}
                </div>
                <div class="fm-inline-row">
                  <button type="button" class="fm-btn fm-btn-xs${running ? "" : " fm-btn-primary"}" data-fm-avd-start="${esc(name)}"${running ? " disabled" : ""}>Start</button>
                  <button type="button" class="fm-btn fm-btn-xs fm-btn-danger" data-fm-avd-stop="${esc(name)}"${running ? "" : " disabled"}>Stop</button>
                </div>
              </div>
              ${avd?.target || avd?.api_level || avd?.source ? `<span class="fm-muted">${esc([avd.target, avd.api_level ? `API ${avd.api_level}` : "", avd.serial, avd.source === "farm_extra" ? "Extra root" : ""].filter(Boolean).join(" · "))}</span>` : ""}
              ${avd?.avd_home ? `<span class="fm-dev-meta">${esc(avd.avd_home)}</span>` : ""}
              <div class="fm-inline-row">
                <input type="text" class="fm-input" style="flex:1 1 130px;height:24px;" data-fm-avd-snap-input="${esc(name)}" value="${esc(snapVal)}" placeholder="Snapshot name">
                <button type="button" class="fm-btn fm-btn-xs" data-fm-avd-snap-save="${esc(name)}">Save snapshot</button>
                <button type="button" class="fm-btn fm-btn-xs" data-fm-avd-snap-restore="${esc(name)}">Restore</button>
                <button type="button" class="fm-btn fm-btn-xs" data-fm-avd-snap-list="${esc(name)}">List</button>
              </div>
              ${snaps ? `<div class="fm-muted">Snapshots: ${snaps.length ? esc(snaps.map((x) => (typeof x === "string" ? x : x.name)).join(", ")) : "None saved"}</div>` : ""}
            </div>`;
        }).join("")
      : `<p class="fm-muted">${fState.avdMessage ? esc(fState.avdMessage) : "No Android Virtual Devices reported."}</p>`;
    return `
      <div class="fm-card">
        <div class="fm-card-head">
          <h3>Android SDK &amp; emulator tooling</h3>
          <button type="button" class="fm-btn fm-btn-xs" data-fm-avd-refresh>Refresh</button>
        </div>
        ${sdkRow}
        ${sysImages.length ? `<details class="fm-details"><summary>Installed system images (${sysImages.length})</summary><pre class="fm-pre">${esc(sysImages.join("\n"))}</pre></details>` : ""}
      </div>
      <div class="fm-card">
        <div class="fm-card-head">
          <h3>Virtual devices</h3>
          <button type="button" class="fm-btn fm-btn-xs fm-btn-primary" data-fm-avd-create-toggle>+ Create disposable AVD</button>
        </div>
        <p class="fm-muted"><code>Medium_Phone_API_35</code> is protected from disposable cleanup and reset actions.</p>
        ${createForm}
        ${avdList}
      </div>`;
  }

  function renderInspectorBody() {
    const dev = selectedDevice();
    if (fState.activeTab === "readiness") return renderReadinessTab(dev);
    if (fState.activeTab === "apps") return renderAppsTab(dev);
    if (fState.activeTab === "accounts") return renderAccountsTab(dev);
    if (fState.activeTab === "snapshots") return renderSnapshotsTab(dev);
    if (fState.activeTab === "history") return renderHistoryTab(dev);
    if (fState.activeTab === "appium") return renderAppiumTab(dev);
    if (fState.activeTab === "avds") return renderAvdsTab();
    return "";
  }

  function render() {
    const mount = getMount();
    if (!mount) return;
    syncTheme();
    const activeKindBtns = KIND_FILTERS.map((k) =>
      `<button type="button" class="fm-seg-btn" data-fm-kind="${k.id}" aria-pressed="${fState.kindFilter === k.id}">${esc(k.label)}</button>`
    ).join("");
    const tabBtns = INSPECTOR_TABS.map((t) =>
      `<button type="button" class="fm-tab-btn" role="tab" data-fm-tab="${t.id}" aria-selected="${fState.activeTab === t.id}">${esc(t.label)}</button>`
    ).join("");
    const bannerHtml = fState.error
      ? `<div class="fm-banner is-bad" role="alert"><span>${esc(fState.error)}</span><button type="button" class="fm-btn fm-btn-xs" data-fm-dismiss-error>Dismiss</button></div>`
      : fState.warnings.length
        ? `<div class="fm-banner is-warn" role="status"><span>${esc(fState.warnings.join(" · "))}</span><button type="button" class="fm-btn fm-btn-xs" data-fm-dismiss-warnings>Dismiss</button></div>`
        : "";
    const devCount = filteredDevices().length;

    mount.innerHTML = `
      <div class="fm-topbar">
        <div class="fm-topbar-left">
          <input id="fm-search" class="fm-search" type="search" placeholder="Search devices…" value="${esc(fState.search)}" aria-label="Search farm devices">
          <div class="fm-seg" role="group" aria-label="Device kind filter">${activeKindBtns}</div>
          <label class="fm-toggle-label">
            <input type="checkbox" id="fm-show-archived"${fState.showArchived ? " checked" : ""}>
            <span>Show archived</span>
          </label>
        </div>
        <span class="fm-status-line">${esc(renderStatusLine())}</span>
        <div class="fm-topbar-right">
          ${onOpenSyntheticStudio ? `<button type="button" class="fm-btn" data-fm-open-synthetic>Generate / Import</button>` : ""}
          <button type="button" class="fm-btn" data-fm-refresh>Refresh</button>
          <button type="button" class="fm-btn fm-btn-primary" data-fm-open-register>+ Register device</button>
        </div>
      </div>
      ${bannerHtml}
      ${renderRegisterDrawerHtml()}
      <div class="fm-body">
        <section class="fm-inventory-pane" aria-label="Physical and virtual devices">
          <div class="fm-pane-head">
            <h2>Physical &amp; Virtual Devices</h2>
            <span class="fm-muted">${esc(devCount)} shown</span>
          </div>
          <div class="fm-table-scroll">
            <table class="fm-table">
              <thead>
                <tr>
                  <th>Device</th>
                  <th>Kind</th>
                  <th>Availability</th>
                  <th>OS / Model</th>
                  <th>Battery</th>
                  <th>Clock</th>
                  <th>Port</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>${renderDeviceRowsHtml()}</tbody>
            </table>
          </div>
        </section>
        <aside class="fm-inspector-pane" aria-label="Device details">
          <div class="fm-tabs" role="tablist" aria-label="Farm inspector tabs">${tabBtns}</div>
          <div class="fm-inspector-scroll">${renderInspectorBody()}</div>
        </aside>
      </div>`;
  }

  function bindEvents() {
    const mount = getMount();
    if (!mount || mount.dataset.farmBound === "true") return;
    mount.dataset.farmBound = "true";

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
      if (e.target.dataset?.fmRenameInput !== undefined) {
        fState.renameDraft = e.target.value;
        return;
      }
      if (e.target.dataset?.fmPopBundle !== undefined) {
        const dev = selectedDevice();
        if (dev) {
          fState.popBundleDirs[dev.id] = e.target.value;
          const blocked = populateBlockedMessage(dev, Boolean(state.config?.preview));
          const hasDir = Boolean(e.target.value.trim());
          const prevBtn = mount.querySelector("[data-fm-pop-preview]");
          if (prevBtn) prevBtn.disabled = Boolean(blocked || !hasDir || fState.popBusy);
          const execBtn = mount.querySelector("[data-fm-pop-execute]");
          if (execBtn) execBtn.disabled = Boolean(blocked || !hasDir || !fState.popDisposableConfirmed[dev.id] || fState.popBusy);
        }
        return;
      }
      const avdInput = e.target.dataset?.fmAvdSnapInput;
      if (avdInput !== undefined) {
        fState.avdSnapInputs[avdInput] = e.target.value;
      }
    });

    mount.addEventListener("change", (e) => {
      if (e.target.id === "fm-show-archived") {
        fState.showArchived = Boolean(e.target.checked);
        render();
        return;
      }
      if (e.target.id === "fm-profile-select") {
        fState.selectedProfileId = e.target.value;
        void loadInspectorData();
        return;
      }
      if (e.target.dataset?.fmPopOrigin !== undefined) {
        const dev = selectedDevice();
        if (dev) fState.popContentOrigins[dev.id] = e.target.value;
        return;
      }
      if (e.target.dataset?.fmPopBool !== undefined) {
        fState[e.target.dataset.fmPopBool] = Boolean(e.target.checked);
        return;
      }
      if (e.target.dataset?.fmPopConfirm !== undefined) {
        const dev = selectedDevice();
        if (dev) {
          fState.popDisposableConfirmed[dev.id] = Boolean(e.target.checked);
          render();
        }
      }
    });

    mount.addEventListener("submit", async (e) => {
      e.preventDefault();
      const form = e.target;
      if (form.id === "fm-register-form") {
        const fd = new FormData(form);
        const payload = {
          friendly_name: String(fd.get("friendly_name") || "").trim(),
          environment_kind: String(fd.get("environment_kind") || "unknown"),
          serial: String(fd.get("serial") || "").trim(),
          manufacturer: String(fd.get("manufacturer") || "").trim(),
          model: String(fd.get("model") || "").trim(),
          android_version: String(fd.get("android_version") || "").trim(),
          availability: String(fd.get("availability") || "offline"),
          locale: String(fd.get("locale") || "").trim(),
          timezone: String(fd.get("timezone") || "").trim(),
          notes: String(fd.get("notes") || "").trim(),
        };
        const battRaw = String(fd.get("battery_pct") || "").trim();
        if (battRaw !== "") payload.battery_pct = Number(battRaw);
        const storRaw = String(fd.get("storage_free_mb") || "").trim();
        if (storRaw !== "") payload.storage_free_mb = Number(storRaw);
        try {
          const created = await api("farm/devices/register", payload);
          fState.registerOpen = false;
          fState.selectedDeviceId = created.id;
          toast?.(`Registered ${created.friendly_name || created.id}.`);
          await loadCore();
        } catch (err) {
          toast?.(err.message || "Could not register device.", true);
        }
        return;
      }
      if (form.id === "fm-notes-form") {
        const dev = selectedDevice();
        if (!dev) return;
        const fd = new FormData(form);
        const payload = {
          environment_kind: String(fd.get("environment_kind") || dev.environment_kind),
          timezone: String(fd.get("timezone") || "").trim(),
          locale: String(fd.get("locale") || "").trim(),
          notes: String(fd.get("notes") || "").trim(),
        };
        const storRaw = String(fd.get("storage_free_mb") || "").trim();
        payload.storage_free_mb = storRaw === "" ? null : Number(storRaw);
        try {
          await api(`farm/devices/${encodeURIComponent(dev.id)}/update`, payload);
          toast?.("Device metadata updated.");
          await loadCore();
        } catch (err) {
          toast?.(err.message || "Could not save metadata.", true);
        }
        return;
      }
      if (form.id === "fm-role-form") {
        const dev = selectedDevice();
        if (!dev) return;
        const fd = new FormData(form);
        const role = String(fd.get("role") || "").trim();
        const scenario_id = String(fd.get("scenario_id") || "").trim();
        try {
          await api(`farm/devices/${encodeURIComponent(dev.id)}/assign-role`, { role, scenario_id });
          toast?.(role ? `Assigned ${dev.friendly_name || dev.id} to role '${role}'.` : "Cleared Canvas role.");
          onRoleAssigned?.(dev.id, role, scenario_id);
          await loadCore();
        } catch (err) {
          toast?.(err.message || "Could not assign Canvas role.", true);
        }
        return;
      }
      if (form.id === "fm-account-form") {
        const dev = selectedDevice();
        if (!dev) return;
        const fd = new FormData(form);
        try {
          await api(`farm/devices/${encodeURIComponent(dev.id)}/accounts`, {
            app_id: String(fd.get("app_id") || "").trim(),
            account_alias: String(fd.get("account_alias") || "").trim(),
            status: String(fd.get("status") || "unprepared"),
            notes: String(fd.get("notes") || "").trim(),
          });
          toast?.("Account alias saved.");
          await loadInspectorData();
        } catch (err) {
          toast?.(err.message || "Could not save account alias.", true);
        }
        return;
      }
      if (form.id === "fm-appium-start-form") {
        const dev = selectedDevice();
        const fd = new FormData(form);
        const portRaw = String(fd.get("port") || "").trim();
        const payload = { device_id: dev?.id || "", wait_ready_s: 12 };
        if (portRaw !== "") payload.port = Number(portRaw);
        try {
          const started = await api("farm/appium/start", payload);
          toast?.(`Started managed Appium on port ${started.port}.`);
          await loadCore();
        } catch (err) {
          toast?.(err.message || "Could not start managed Appium.", true);
        }
        return;
      }
      if (form.id === "fm-lease-form") {
        const dev = selectedDevice();
        if (!dev) return;
        const fd = new FormData(form);
        try {
          const lease = await api("farm/leases/acquire", {
            device_id: dev.id,
            owner: String(fd.get("owner") || "practitioner").trim() || "practitioner",
            ttl_seconds: Number(fd.get("ttl_seconds") || 900),
          });
          toast?.(`Lease acquired on port ${lease.appium_port}.`);
          await loadCore();
        } catch (err) {
          toast?.(err.message || "Could not acquire lease.", true);
        }
        return;
      }
      if (form.id === "fm-apk-form") {
        const dev = selectedDevice();
        if (!dev) return;
        const fd = new FormData(form);
        const apkPath = String(fd.get("apk_path") || "").trim();
        if (!apkPath) {
          toast?.("Enter a local .apk file path.", true);
          return;
        }
        const payload = {
          apk_path: apkPath,
          replace: fd.get("replace") === "on",
          allow_physical: fd.get("allow_physical") === "on",
        };
        fState.apkBusy = true;
        render();
        try {
          const res = await api(`farm/devices/${encodeURIComponent(dev.id)}/install-apk`, payload);
          fState.apkInstallOpen = false;
          toast?.(`Installed ${res.apk_name || "APK"} (SHA-256 ${String(res.sha256 || "").slice(0, 10)}).`);
          await loadCore();
        } catch (err) {
          toast?.(err.message || "Could not install local APK.", true);
        } finally {
          fState.apkBusy = false;
          render();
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
          toast?.("Disposable AVD created.");
          await loadAvds();
          render();
        } catch (err) {
          toast?.(err.message || "Could not create AVD.", true);
        }
      }
    });

    mount.addEventListener("click", async (e) => {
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
        if (btn.dataset.fmKind !== undefined) {
          fState.kindFilter = btn.dataset.fmKind;
          render();
          return;
        }
        if (btn.dataset.fmTab !== undefined) {
          fState.activeTab = btn.dataset.fmTab;
          render();
          await loadInspectorData();
          return;
        }
        if (btn.dataset.fmAppFilter !== undefined) {
          fState.appFilter = btn.dataset.fmAppFilter;
          render();
          return;
        }
        if (btn.dataset.fmApkToggle !== undefined) {
          fState.apkInstallOpen = !fState.apkInstallOpen;
          render();
          return;
        }
        if (btn.dataset.fmReconnect !== undefined) {
          const did = btn.dataset.fmReconnect;
          fState.reconnectBusyId = did;
          render();
          try {
            const res = await api(`farm/devices/${encodeURIComponent(did)}/reconnect`, {});
            toast?.(
              res.reconnected
                ? `Reconnected ${res.serial} (state: ${res.adb_state}).`
                : `Reconnect finished with state '${res.adb_state}' for ${res.serial}.`,
              !res.reconnected,
            );
            await loadCore();
          } catch (err) {
            toast?.(err.message || "Could not reconnect device.", true);
          } finally {
            fState.reconnectBusyId = "";
            render();
          }
          return;
        }
        if (btn.dataset.fmRefreshReadiness !== undefined) {
          const dev = selectedDevice();
          if (!dev) return;
          fState.refreshReadinessBusy = true;
          render();
          try {
            const resp = await api(`farm/devices/${encodeURIComponent(dev.id)}/readiness/refresh`, {
              profile_id: fState.selectedProfileId || dev.prep_profile_id || "",
              probe_adb: !state.config?.preview,
            });
            if (resp?.device) {
              fState.devices = fState.devices.map((item) => item.id === dev.id ? resp.device : item);
            }
            if (resp?.readiness) fState.profileReport = resp.readiness;
            fState.readinessClock = resp?.clock || null;
            fState.prepNotes = Array.isArray(resp?.preparation_notes) ? resp.preparation_notes : fState.prepNotes;
            fState.readinessRefreshedAt = resp?.refreshed_at || "";
            await loadEnvironmentTransitions(dev.id);
            const clockStr = formatClockOffset(resp?.clock?.clock_offset_ms, "Unavailable");
            toast?.(`Readiness refreshed (clock offset: ${clockStr}).`);
          } catch (err) {
            toast?.(err.message || "Could not refresh device readiness.", true);
          } finally {
            fState.refreshReadinessBusy = false;
            render();
          }
          return;
        }
        if (btn.dataset.fmPopPreview !== undefined) {
          const dev = selectedDevice();
          if (!dev) return;
          const bundleDir = String(fState.popBundleDirs[dev.id] || "").trim();
          if (!bundleDir) return;
          fState.popBusy = "preview";
          fState.popErrorByDevice[dev.id] = "";
          render();
          try {
            const resp = await api(`farm/devices/${encodeURIComponent(dev.id)}/populate/preview`, {
              bundle_dir: bundleDir,
              include_videos: fState.popIncludeVideos,
              include_vcf: fState.popIncludeVcf,
              include_content_provider_contacts: fState.popIncludeContentContacts,
              content_origin: fState.popContentOrigins[dev.id] || "",
              confirm_disposable: Boolean(fState.popDisposableConfirmed[dev.id] || isDisposableEmulatorDevice(dev)),
            });
            fState.popPreviewByDevice[dev.id] = resp;
            if (Array.isArray(resp?.preparation_notes) && resp.preparation_notes.length) {
              fState.prepNotes = resp.preparation_notes;
            }
            toast?.("Populate preview ready (no files transferred).");
          } catch (err) {
            fState.popErrorByDevice[dev.id] = err.message || "Populate preview failed.";
          } finally {
            fState.popBusy = "";
            render();
          }
          return;
        }
        if (btn.dataset.fmPopExecute !== undefined) {
          const dev = selectedDevice();
          if (!dev) return;
          const bundleDir = String(fState.popBundleDirs[dev.id] || "").trim();
          if (!bundleDir || !fState.popDisposableConfirmed[dev.id]) return;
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
            await loadEnvironmentTransitions(dev.id);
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
          const dev = selectedDevice();
          if (!dev || !fState.popManifestByDevice[dev.id]) return;
          fState.popBusy = "verify";
          fState.popErrorByDevice[dev.id] = "";
          render();
          try {
            const resp = await api(`farm/devices/${encodeURIComponent(dev.id)}/populate/verify`, {
              manifest: fState.popManifestByDevice[dev.id],
            });
            fState.popVerifyByDevice[dev.id] = resp;
            if (resp?.transfer?.manifest) {
              fState.popManifestByDevice[dev.id] = resp.transfer.manifest;
            }
            toast?.(resp?.transfer?.transfer_verified ? "Managed fixtures verified." : "Verification reported issues.", !resp?.transfer?.transfer_verified);
          } catch (err) {
            fState.popErrorByDevice[dev.id] = err.message || "Verification failed.";
          } finally {
            fState.popBusy = "";
            render();
          }
          return;
        }
        if (btn.dataset.fmPopRemove !== undefined) {
          const dev = selectedDevice();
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
            if (resp?.manifest) {
              fState.popManifestByDevice[dev.id] = resp.manifest;
            }
            await loadEnvironmentTransitions(dev.id);
            const orphans = Number(resp?.manifest?.orphan_mediastore_rows || 0);
            toast?.(
              `Removed ${resp?.manifest?.removed_count ?? 0} managed file(s)${orphans > 0 ? ` (${orphans} orphan MediaStore row(s))` : ""}.`,
              orphans > 0,
            );
          } catch (err) {
            fState.popErrorByDevice[dev.id] = err.message || "Removal failed.";
          } finally {
            fState.popBusy = "";
            render();
          }
          return;
        }
        if (btn.dataset.fmOpenSynthetic !== undefined) {
          onOpenSyntheticStudio?.();
          return;
        }
        if (btn.dataset.fmOpenRegister !== undefined) {
          fState.registerOpen = !fState.registerOpen;
          render();
          return;
        }
        if (btn.dataset.fmCloseRegister !== undefined) {
          fState.registerOpen = false;
          render();
          return;
        }
        if (btn.dataset.fmRefresh !== undefined) {
          try {
            const resp = await api("farm/devices/refresh", { probe_adb: !state.config?.preview, create_snapshots: true });
            fState.warnings = Array.isArray(resp?.warnings) ? resp.warnings : [];
            toast?.(`Inventory refreshed (${resp?.refreshed_count || 0} synced).`);
            await onDevicesChanged?.();
            await loadCore();
          } catch (err) {
            toast?.(err.message || "Refresh failed.", true);
          }
          return;
        }
        if (btn.dataset.fmRenameStart !== undefined) {
          const did = btn.dataset.fmRenameStart;
          const target = fState.devices.find((d) => d.id === did);
          fState.renameDeviceId = did;
          fState.renameDraft = target?.friendly_name || target?.model || did;
          render();
          mount.querySelector("[data-fm-rename-input]")?.focus();
          return;
        }
        if (btn.dataset.fmRenameCancel !== undefined) {
          fState.renameDeviceId = "";
          fState.renameDraft = "";
          render();
          return;
        }
        if (btn.dataset.fmRenameSave !== undefined) {
          const did = btn.dataset.fmRenameSave;
          const name = fState.renameDraft.trim();
          if (!name) {
            toast?.("Enter a device name.", true);
            return;
          }
          try {
            await api(`farm/devices/${encodeURIComponent(did)}/update`, { friendly_name: name });
            fState.renameDeviceId = "";
            fState.renameDraft = "";
            toast?.("Device renamed.");
            await loadCore();
          } catch (err) {
            toast?.(err.message || "Rename failed.", true);
          }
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
        if (btn.dataset.fmToggleArchive !== undefined) {
          const did = btn.dataset.fmToggleArchive;
          const currentlyArchived = btn.dataset.fmArchived === "1";
          try {
            await api(`farm/devices/${encodeURIComponent(did)}/archive`, { archived: !currentlyArchived });
            toast?.(currentlyArchived ? "Device restored." : "Device archived.");
            await loadCore();
          } catch (err) {
            toast?.(err.message || "Could not update archive state.", true);
          }
          return;
        }
        if (btn.dataset.fmRunProfile !== undefined) {
          await loadInspectorData();
          return;
        }
        if (btn.dataset.fmAssignProfile !== undefined) {
          const dev = selectedDevice();
          if (!dev || !fState.selectedProfileId) return;
          try {
            await api(`farm/devices/${encodeURIComponent(dev.id)}/update`, { prep_profile_id: fState.selectedProfileId });
            toast?.("Default prep profile saved.");
            await loadCore();
          } catch (err) {
            toast?.(err.message || "Could not save default profile.", true);
          }
          return;
        }
        if (btn.dataset.fmCaptureSnap !== undefined) {
          const dev = selectedDevice();
          if (!dev) return;
          try {
            await api(`farm/devices/${encodeURIComponent(dev.id)}/snapshot`, { reason: "manual" });
            toast?.("Snapshot captured.");
            await loadInspectorData();
          } catch (err) {
            toast?.(err.message || "Could not capture snapshot.", true);
          }
          return;
        }
        if (btn.dataset.fmReleaseLease !== undefined) {
          try {
            await api(`farm/leases/${encodeURIComponent(btn.dataset.fmReleaseLease)}/release`, { reason: "manual_release" });
            toast?.("Lease released.");
            await loadCore();
          } catch (err) {
            toast?.(err.message || "Could not release lease.", true);
          }
          return;
        }
        if (btn.dataset.fmReapLeases !== undefined) {
          try {
            const resp = await api("farm/leases/reap-stale", {});
            toast?.(`Reaped ${resp?.reaped_count || 0} stale lease(s).`);
            await loadCore();
          } catch (err) {
            toast?.(err.message || "Could not reap stale leases.", true);
          }
          return;
        }
        if (btn.dataset.fmClearRole !== undefined) {
          const dev = selectedDevice();
          if (!dev) return;
          try {
            await api(`farm/devices/${encodeURIComponent(dev.id)}/assign-role`, { role: "" });
            toast?.("Cleared Canvas role.");
            onRoleAssigned?.(dev.id, "", "");
            await loadCore();
          } catch (err) {
            toast?.(err.message || "Could not clear Canvas role.", true);
          }
          return;
        }
        if (btn.dataset.fmRefreshHistory !== undefined) {
          await loadInspectorData();
          return;
        }
        if (btn.dataset.fmAppiumStop !== undefined) {
          const targetPort = Number(btn.dataset.fmAppiumStop);
          try {
            await api("farm/appium/stop", { port: targetPort });
            toast?.(`Stopped managed Appium on port ${targetPort}.`);
            await loadCore();
          } catch (err) {
            toast?.(err.message || "Could not stop managed Appium.", true);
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
        if (btn.dataset.fmAvdRefresh !== undefined) {
          await loadAvds();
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
            await loadAvds();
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
            await loadAvds();
            render();
          } catch (err) {
            toast?.(err.message || `Could not stop ${name}.`, true);
          }
          return;
        }
        if (btn.dataset.fmAvdSnapSave !== undefined) {
          const name = btn.dataset.fmAvdSnapSave;
          const snapName = (fState.avdSnapInputs[name] || "").trim() || "manual";
          try {
            await api(`farm/avds/${encodeURIComponent(name)}/snapshot`, { action: "save", snapshot_name: snapName });
            toast?.(`Saved snapshot '${snapName}' for ${name}.`);
            const list = await api(`farm/avds/${encodeURIComponent(name)}/snapshots`);
            fState.avdSnapshots[name] = Array.isArray(list) ? list : (Array.isArray(list?.snapshots) ? list.snapshots : []);
            render();
          } catch (err) {
            toast?.(err.message || "Could not save AVD snapshot.", true);
          }
          return;
        }
        if (btn.dataset.fmAvdSnapRestore !== undefined) {
          const name = btn.dataset.fmAvdSnapRestore;
          const snapName = (fState.avdSnapInputs[name] || "").trim();
          if (!snapName) {
            toast?.("Enter a snapshot name to restore.", true);
            return;
          }
          try {
            await api(`farm/avds/${encodeURIComponent(name)}/snapshot`, { action: "restore", snapshot_name: snapName });
            toast?.(`Restored snapshot '${snapName}' on ${name}.`);
            render();
          } catch (err) {
            toast?.(err.message || "Could not restore AVD snapshot.", true);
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
            toast?.(err.message || "Could not list AVD snapshots.", true);
          }
          return;
        }
      }

      if (e.target.closest("[data-fm-stop-prop]")) return;
      const row = e.target.closest("[data-fm-select-device]");
      if (row) {
        const nextId = row.dataset.fmSelectDevice;
        if (nextId !== fState.selectedDeviceId) {
          fState.selectedDeviceId = nextId;
          const nextDev = selectedDevice();
          fState.selectedProfileId = nextDev?.prep_profile_id || fState.profiles[0]?.id || "";
          fState.profileReport = null;
          fState.appsReport = null;
          fState.accounts = [];
          fState.history = [];
          fState.snapshots = [];
          fState.envTransitions = [];
          fState.readinessClock = null;
          fState.readinessRefreshedAt = "";
          fState.prepNotes = [];
          render();
          await loadInspectorData();
        }
      }
    });
  }

  async function open(opts = {}) {
    bindEvents();
    ensureThemeObserver();
    fState.opened = true;
    if (opts.tab && INSPECTOR_TABS.some((t) => t.id === opts.tab)) {
      fState.activeTab = opts.tab;
    }
    if (opts.deviceId) {
      fState.selectedDeviceId = opts.deviceId;
    }
    const mount = getMount();
    if (mount) {
      mount.hidden = false;
      mount.dataset.farmOpen = "true";
    }
    syncTheme();
    await loadCore();
  }

  function close() {
    fState.opened = false;
    const mount = getMount();
    if (mount) {
      mount.hidden = true;
      mount.dataset.farmOpen = "false";
    }
  }

  return { open, close, syncTheme, getDevices: () => fState.devices };
}
