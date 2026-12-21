import { esc as defaultEsc } from "/modules/text.js";

export const SHOW_HOME_KEY = "puma_show_home_on_launch";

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
  if (loading && (value === null || value === undefined)) return "—";
  if (unavailable && (value === null || value === undefined)) return "—";
  const num = Number(value);
  return Number.isFinite(num) ? String(Math.max(0, Math.trunc(num))) : "0";
}

function iconFarmSvg() {
  return `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <rect x="3" y="3.5" width="9" height="17" rx="2"></rect>
    <circle cx="7.5" cy="17.5" r="0.8" fill="currentColor" stroke="none"></circle>
    <rect x="14.5" y="6.5" width="6.5" height="14" rx="1.6" stroke-dasharray="2 1.8"></rect>
    <circle cx="17.75" cy="17.7" r="0.7" fill="currentColor" stroke="none"></circle>
  </svg>`;
}

function iconCanvasSvg() {
  return `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <rect x="3" y="4.5" width="6.5" height="5.5" rx="1.5"></rect>
    <rect x="14.5" y="4.5" width="6.5" height="5.5" rx="1.5"></rect>
    <rect x="8.75" y="14.5" width="6.5" height="5.5" rx="1.5"></rect>
    <path d="M9.5 7.25h5M6.25 10v2.25A2.25 2.25 0 0 0 8.5 14.5h1.5M17.75 10v2.25a2.25 2.25 0 0 1-2.25 2.25h-.25"></path>
  </svg>`;
}

function iconLibrarySvg() {
  return `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <rect x="4" y="4.5" width="5" height="15" rx="1.2"></rect>
    <rect x="10" y="6.5" width="4.5" height="13" rx="1.2"></rect>
    <path d="M15.8 5.8 20.5 18.8l-3.8 1.2L12 7z"></path>
  </svg>`;
}

function iconJournalSvg() {
  return `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <rect x="4" y="3.5" width="16" height="17" rx="2"></rect>
    <path d="M8 8.5h8M8 12.25h8M8 16h5"></path>
  </svg>`;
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
  let librarySummary = null;
  let journalSummary = null;
  let loadingStats = false;
  let farmError = false;
  let libraryError = false;
  let journalError = false;
  let isOpen = false;
  let refreshInFlight = false;
  let listenersBound = false;
  let lastRendered = false;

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
    const eff = event?.detail?.effective || "";
    syncTheme(eff);
  }

  function bindGlobalListeners() {
    if (listenersBound || typeof window === "undefined") return;
    listenersBound = true;
    window.addEventListener("puma:appearance-changed", handleAppearanceChanged);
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
    const savedPlans = Array.isArray(state.savedScenarios) ? state.savedScenarios.length : 0;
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
    const avdStatus = virtualTotal > 0
      ? `${virtualTotal} virtual`
      : loadingStats
        ? "Checking"
        : "Optional";

    const appiumDone = appiumCount > 0;
    const appiumStatus = appiumCount > 0
      ? `${appiumCount} active`
      : loadingStats
        ? "Checking"
        : "Not running";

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
    const doneCount = steps.filter((s) => s.done).length;
    return { steps, doneCount };
  }

  function render() {
    const mount = getMount();
    if (!mount) return;
    syncTheme();

    const showHome = readShowHomePreference();
    const version = String(state.config?.app_version || "").trim();
    const isPreview = Boolean(state.config?.preview);

    const savedScenariosCount = Array.isArray(state.savedScenarios) ? state.savedScenarios.length : 0;
    const blueprintsCount = Array.isArray(state.blueprints) ? state.blueprints.length : 0;
    const draftStepsCount = Array.isArray(state.scenario?.nodes) ? state.scenario.nodes.length : 0;

    const farmOpts = { loading: loadingStats, unavailable: farmError };
    const libOpts = { loading: loadingStats, unavailable: libraryError };
    const jrnOpts = { loading: loadingStats, unavailable: journalError };

    const farmDevicesVal = formatCount(farmSummary?.total, farmOpts);
    const farmReadyVal = formatCount(farmSummary?.ready, farmOpts);
    const farmVirtualVal = formatCount(farmSummary?.virtual, farmOpts);

    const libScenariosVal = formatCount(librarySummary?.scenarios ?? savedScenariosCount, libOpts);
    const libBlueprintsVal = formatCount(librarySummary?.blueprints ?? blueprintsCount, libOpts);
    const libDatasetsVal = formatCount(librarySummary?.datasets ?? 0, libOpts);

    const jrnTotalVal = formatCount(journalSummary?.total, jrnOpts);
    const jrnUnreviewedVal = formatCount(journalSummary?.unreviewed, jrnOpts);
    const jrnConfirmedVal = formatCount(journalSummary?.confirmed, jrnOpts);

    const { steps, doneCount } = computeChecklist();

    const versionPill = version
      ? `<span class="hm-meta-pill">${esc(version.startsWith("v") ? version : `v${version}`)}</span>`
      : "";
    const previewPill = isPreview
      ? `<span class="hm-meta-pill is-warn">${esc(state.config?.rehearsal_available ? "Demo mode" : "Preview mode")}</span>`
      : "";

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
            <p class="hm-eyebrow">PUMA Workbench</p>
            <h1 class="hm-title">Where would you like to start?</h1>
            <p class="hm-subtitle">Prepare phones, build visual plans, and review run records in one local workspace.</p>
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

        <div class="hm-grid" role="group" aria-label="PUMA tools" style="grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));">
          <article class="hm-card is-recommended">
            <div class="hm-card-top">
              <span class="hm-card-icon">${iconFarmSvg()}</span>
              <span class="hm-pill is-accent">Recommended first step</span>
            </div>
            <div class="hm-card-body">
              <h2 class="hm-card-title">Device Manager</h2>
              <p class="hm-card-desc">Inspect connected phones, manage availability and quarantine status, and control virtual devices.</p>
              <p class="hm-card-note">Set up your phone first for reliable automation and complete app, account, and hardware records in Journal.</p>
            </div>
            <div class="hm-stats" aria-label="Device Manager summary">
              <div class="hm-stat">
                <span class="hm-stat-val" data-hm-stat="farm-total">${esc(farmDevicesVal)}</span>
                <span class="hm-stat-lbl">Devices</span>
              </div>
              <div class="hm-stat">
                <span class="hm-stat-val" data-hm-stat="farm-ready">${esc(farmReadyVal)}</span>
                <span class="hm-stat-lbl">Ready</span>
              </div>
              <div class="hm-stat">
                <span class="hm-stat-val" data-hm-stat="farm-virtual">${esc(farmVirtualVal)}</span>
                <span class="hm-stat-lbl">Virtual</span>
              </div>
            </div>
            <button type="button" class="hm-card-btn is-primary" data-hm-action="open-farm">
              <span>Open Device Manager</span>
              <span class="hm-card-arrow" aria-hidden="true">&#8594;</span>
            </button>
          </article>

          <article class="hm-card">
            <div class="hm-card-top">
              <span class="hm-card-icon">${iconLibrarySvg()}</span>
              <span class="hm-pill">Scenarios &amp; data</span>
            </div>
            <div class="hm-card-body">
              <h2 class="hm-card-title">Library</h2>
              <p class="hm-card-desc">Browse saved scenarios, reusable blueprints, and generated or imported test datasets in one place.</p>
              <p class="hm-card-note">Filter by device readiness, organise collections, and launch workflows directly into Build or a virtual phone.</p>
            </div>
            <div class="hm-stats" aria-label="Library summary">
              <div class="hm-stat">
                <span class="hm-stat-val" data-hm-stat="library-scenarios">${esc(libScenariosVal)}</span>
                <span class="hm-stat-lbl">Scenarios</span>
              </div>
              <div class="hm-stat">
                <span class="hm-stat-val" data-hm-stat="library-blueprints">${esc(libBlueprintsVal)}</span>
                <span class="hm-stat-lbl">Blueprints</span>
              </div>
              <div class="hm-stat">
                <span class="hm-stat-val" data-hm-stat="library-datasets">${esc(libDatasetsVal)}</span>
                <span class="hm-stat-lbl">Datasets</span>
              </div>
            </div>
            <button type="button" class="hm-card-btn" data-hm-action="open-library">
              <span>Open Library</span>
              <span class="hm-card-arrow" aria-hidden="true">&#8594;</span>
            </button>
          </article>

          <article class="hm-card">
            <div class="hm-card-top">
              <span class="hm-card-icon">${iconCanvasSvg()}</span>
              <span class="hm-pill">Plan builder</span>
            </div>
            <div class="hm-card-body">
              <h2 class="hm-card-title">Build</h2>
              <p class="hm-card-desc">Assemble visual plans from actions and blueprints, assign phones, and run steps when ready.</p>
              <p class="hm-card-note">Draft plans and explore examples at any time. No phone is required until you choose to run.</p>
            </div>
            <div class="hm-stats" aria-label="Build summary">
              <div class="hm-stat">
                <span class="hm-stat-val" data-hm-stat="canvas-plans">${esc(String(savedScenariosCount))}</span>
                <span class="hm-stat-lbl">Saved plans</span>
              </div>
              <div class="hm-stat">
                <span class="hm-stat-val" data-hm-stat="canvas-blueprints">${esc(String(blueprintsCount))}</span>
                <span class="hm-stat-lbl">Blueprints</span>
              </div>
              <div class="hm-stat">
                <span class="hm-stat-val" data-hm-stat="canvas-draft">${esc(String(draftStepsCount))}</span>
                <span class="hm-stat-lbl">Draft steps</span>
              </div>
            </div>
            <button type="button" class="hm-card-btn" data-hm-action="open-canvas">
              <span>Open Build</span>
              <span class="hm-card-arrow" aria-hidden="true">&#8594;</span>
            </button>
          </article>

          <article class="hm-card">
            <div class="hm-card-top">
              <span class="hm-card-icon">${iconJournalSvg()}</span>
              <span class="hm-pill">Review &amp; exports</span>
            </div>
            <div class="hm-card-body">
              <h2 class="hm-card-title">Journal</h2>
              <p class="hm-card-desc">Browse recorded actions, screenshots, and manual notes across runs and phones, then export reports.</p>
              <p class="hm-card-note">Entries are append-only and keep automated records distinct from practitioner notes and outcomes.</p>
            </div>
            <div class="hm-stats" aria-label="Journal summary">
              <div class="hm-stat">
                <span class="hm-stat-val" data-hm-stat="journal-total">${esc(jrnTotalVal)}</span>
                <span class="hm-stat-lbl">Entries</span>
              </div>
              <div class="hm-stat">
                <span class="hm-stat-val" data-hm-stat="journal-unreviewed">${esc(jrnUnreviewedVal)}</span>
                <span class="hm-stat-lbl">Unreviewed</span>
              </div>
              <div class="hm-stat">
                <span class="hm-stat-val" data-hm-stat="journal-confirmed">${esc(jrnConfirmedVal)}</span>
                <span class="hm-stat-lbl">Confirmed</span>
              </div>
            </div>
            <button type="button" class="hm-card-btn" data-hm-action="open-journal">
              <span>Open Journal</span>
              <span class="hm-card-arrow" aria-hidden="true">&#8594;</span>
            </button>
          </article>
        </div>

        <section class="hm-setup" aria-labelledby="hm-setup-heading">
          <div class="hm-setup-head">
            <div class="hm-setup-title-row">
              <h2 id="hm-setup-heading" class="hm-setup-title">Optional setup</h2>
              <span class="hm-pill">${esc(`${doneCount} of ${steps.length} ready`)}</span>
            </div>
            <p class="hm-setup-hint">Every workspace opens directly. Follow these steps when preparing a phone for automation.</p>
          </div>
          <div class="hm-checklist">
            ${checklistHtml}
          </div>
        </section>

        <div class="hm-footer">
          <span>Local workspace only. Your plans, device records, and logs stay on this computer.</span>
          <div class="hm-footer-links">
            ${settingsLink}
            <a class="hm-text-link" href="/help.html" target="_blank" rel="noopener">Help guide</a>
          </div>
        </div>
      </div>
    `;

    bindMountEvents(mount);
    lastRendered = true;
  }

  function bindMountEvents(mount) {
    if (mount.dataset.hmBound === "1") return;
    mount.dataset.hmBound = "1";
    mount.addEventListener("click", (event) => {
      const btn = event.target.closest("[data-hm-action]");
      if (!btn) return;
      const action = btn.dataset.hmAction;
      if (action === "open-farm") {
        onOpenWorkspace("farm");
      } else if (action === "open-library") {
        onOpenLibrary();
      } else if (action === "open-canvas") {
        onOpenCanvas();
      } else if (action === "open-journal") {
        onOpenJournal();
      } else if (action === "farm-readiness") {
        onOpenFarmTab("readiness");
      } else if (action === "farm-avds") {
        onOpenFarmTab("avds");
      } else if (action === "farm-appium") {
        onOpenFarmTab("appium");
      } else if (action === "open-settings") {
        onOpenSettings?.();
      }
    });
    mount.addEventListener("change", (event) => {
      const input = event.target;
      if (input && input.id === "hm-show-home-toggle") {
        writeShowHomePreference(Boolean(input.checked));
      }
    });
  }

  async function refreshStats() {
    if (refreshInFlight || typeof api !== "function") return;
    refreshInFlight = true;
    loadingStats = true;
    farmError = false;
    libraryError = false;
    journalError = false;
    if (isOpen && !lastRendered) render();

    try {
      const [farmRes, libraryRes, journalRes] = await Promise.allSettled([
        api("farm/summary"),
        api("library/bootstrap"),
        api("journal?limit=1"),
      ]);

      if (farmRes.status === "fulfilled" && farmRes.value && typeof farmRes.value === "object") {
        farmSummary = farmRes.value;
        farmError = false;
      } else {
        farmError = true;
      }

      if (libraryRes.status === "fulfilled" && libraryRes.value && typeof libraryRes.value === "object") {
        librarySummary = libraryRes.value.counts || null;
        libraryError = false;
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
      } else {
        journalError = true;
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
    syncTheme,
    render,
    readShowHomePreference,
    writeShowHomePreference,
  };
}
