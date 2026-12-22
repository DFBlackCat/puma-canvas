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

  function toCount(value) {
    const num = Number(value);
    return Number.isFinite(num) ? Math.max(0, Math.trunc(num)) : null;
  }

  function renderStats({ sectionId, ariaLabel, infoLabel, primary = null, details = [] }) {
    const detailRows = details.map((item) => `
      <div class="hm-info-row">
        <span class="hm-info-lbl">${esc(item.label)}</span>
        <span class="hm-info-val" data-hm-stat="${esc(item.key)}">${esc(item.value)}</span>
      </div>`).join("");
    const primaryHtml = primary
      ? `<div class="hm-stat">
          <span class="hm-stat-val" data-hm-stat="${esc(primary.key)}">${esc(primary.value)}</span>
          <span class="hm-stat-lbl">${esc(primary.label)}</span>
        </div>`
      : "";
    const moreHtml = details.length
      ? `<div class="hm-stat-more">
          <button type="button" class="hm-info-btn" data-hm-info="${esc(sectionId)}" aria-expanded="false" aria-controls="hm-info-${esc(sectionId)}" aria-label="More ${esc(infoLabel)} counts" title="More ${esc(infoLabel)} counts">
            <span class="hm-info-glyph" aria-hidden="true">i</span>
          </button>
          <div class="hm-info-pop" id="hm-info-${esc(sectionId)}" role="group" aria-label="${esc(infoLabel)} details" hidden>
            ${detailRows}
          </div>
        </div>`
      : "";
    if (!primaryHtml && !moreHtml) return "";
    return `<div class="hm-stats" aria-label="${esc(ariaLabel)}">
      ${primaryHtml}
      ${moreHtml}
    </div>`;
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

    const libraryBlueprintCount = toCount(librarySummary?.blueprints ?? blueprintsCount);
    const journalUnreviewedCount = toCount(journalSummary?.unreviewed);

    const deviceStats = renderStats({
      sectionId: "farm",
      ariaLabel: "Device Manager summary",
      infoLabel: "Device Manager",
      primary: { key: "farm-ready", label: "Ready", value: farmReadyVal },
      details: [
        { key: "farm-total", label: "Phones", value: farmDevicesVal },
        { key: "farm-virtual", label: "Virtual", value: farmVirtualVal },
      ],
    });

    const libraryStats = renderStats({
      sectionId: "library",
      ariaLabel: "Library summary",
      infoLabel: "Library",
      primary: libraryBlueprintCount && libraryBlueprintCount > 0
        ? { key: "library-blueprints", label: "Blueprints", value: libBlueprintsVal }
        : null,
      details: [
        { key: "library-scenarios", label: "Scenarios", value: libScenariosVal },
        { key: "library-datasets", label: "Datasets", value: libDatasetsVal },
      ],
    });

    let buildPrimary = null;
    if (draftStepsCount > 0) {
      buildPrimary = { key: "canvas-draft", label: "Draft steps", value: String(draftStepsCount) };
    } else if (savedScenariosCount > 0) {
      buildPrimary = { key: "canvas-plans", label: "Saved plans", value: String(savedScenariosCount) };
    }
    const buildStats = renderStats({
      sectionId: "build",
      ariaLabel: "Build summary",
      infoLabel: "Build",
      primary: buildPrimary,
      details: [
        { key: "canvas-plans", label: "Saved plans", value: String(savedScenariosCount) },
        { key: "canvas-draft", label: "Draft steps", value: String(draftStepsCount) },
      ].filter((item) => item.key !== buildPrimary?.key),
    });

    const journalStats = renderStats({
      sectionId: "journal",
      ariaLabel: "Journal summary",
      infoLabel: "Journal",
      primary: journalUnreviewedCount && journalUnreviewedCount > 0
        ? { key: "journal-unreviewed", label: "Unreviewed", value: jrnUnreviewedVal }
        : null,
      details: [
        { key: "journal-total", label: "Entries", value: jrnTotalVal },
        { key: "journal-confirmed", label: "Confirmed", value: jrnConfirmedVal },
      ],
    });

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
            <img class="hm-header-logo" src="/assets/home-mark.png" alt="PUMA Home" width="268" height="112">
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
              <img class="hm-card-logo" src="/assets/device-manager-mark.png" alt="" width="231" height="96">
              <span class="hm-pill is-accent">Recommended first step</span>
            </div>
            <div class="hm-card-body">
              <h2 class="hm-card-title">Device Manager</h2>
              <p class="hm-card-desc">Inspect connected phones, manage availability and quarantine status, and control virtual devices.</p>
              <p class="hm-card-note">Set up your phone first for reliable automation and complete app, account, and hardware records in Journal.</p>
            </div>
            ${deviceStats}
            <button type="button" class="hm-card-btn is-primary" data-hm-action="open-farm">
              <span>Open Device Manager</span>
              <span class="hm-card-arrow" aria-hidden="true">&#8594;</span>
            </button>
          </article>

          <article class="hm-card">
            <div class="hm-card-top">
              <img class="hm-card-logo" src="/assets/library-mark.png" alt="" width="230" height="96">
              <span class="hm-pill">Scenarios &amp; data</span>
            </div>
            <div class="hm-card-body">
              <h2 class="hm-card-title">Library</h2>
              <p class="hm-card-desc">Browse saved scenarios, reusable blueprints, and generated or imported test datasets in one place.</p>
              <p class="hm-card-note">Filter by device readiness, organise collections, and launch workflows directly into Build or a virtual phone.</p>
            </div>
            ${libraryStats}
            <button type="button" class="hm-card-btn" data-hm-action="open-library">
              <span>Open Library</span>
              <span class="hm-card-arrow" aria-hidden="true">&#8594;</span>
            </button>
          </article>

          <article class="hm-card">
            <div class="hm-card-top">
              <img class="hm-card-logo" src="/assets/canvas-mark.png" alt="" width="178" height="96">
              <span class="hm-pill">Plan builder</span>
            </div>
            <div class="hm-card-body">
              <h2 class="hm-card-title">Build</h2>
              <p class="hm-card-desc">Assemble visual plans from actions and blueprints, assign phones, and run steps when ready.</p>
              <p class="hm-card-note">Draft plans and explore examples at any time. No phone is required until you choose to run.</p>
            </div>
            ${buildStats}
            <button type="button" class="hm-card-btn" data-hm-action="open-canvas">
              <span>Open Build</span>
              <span class="hm-card-arrow" aria-hidden="true">&#8594;</span>
            </button>
          </article>

          <article class="hm-card">
            <div class="hm-card-top">
              <img class="hm-card-logo" src="/assets/journal-mark.png" alt="" width="229" height="96">
              <span class="hm-pill">Review &amp; exports</span>
            </div>
            <div class="hm-card-body">
              <h2 class="hm-card-title">Journal</h2>
              <p class="hm-card-desc">Browse recorded actions, screenshots, and manual notes across runs and phones, then export reports.</p>
              <p class="hm-card-note">Entries are append-only and keep automated records distinct from practitioner notes and outcomes.</p>
            </div>
            ${journalStats}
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
    mount.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      const openBtn = mount.querySelector('.hm-info-btn[aria-expanded="true"]');
      if (!openBtn) return;
      closeInfoPopovers(mount, { restoreFocus: true });
      event.stopPropagation();
    });
    mount.addEventListener("change", (event) => {
      const input = event.target;
      if (input && input.id === "hm-show-home-toggle") {
        writeShowHomePreference(Boolean(input.checked));
      }
    });
  }

  const SUMMARY_TTL_MS = 15000;
  let lastStatsAt = 0;
  let statsDirty = true;

  async function refreshStats({ force = false } = {}) {
    if (refreshInFlight || typeof api !== "function") return;
    if (!force && !statsDirty && lastStatsAt > 0 && (Date.now() - lastStatsAt) < SUMMARY_TTL_MS) {
      return;
    }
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

      let anyOk = false;
      if (farmRes.status === "fulfilled" && farmRes.value && typeof farmRes.value === "object") {
        farmSummary = farmRes.value;
        farmError = false;
        anyOk = true;
      } else {
        farmError = true;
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
      if (anyOk && !farmError && !libraryError && !journalError) {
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
    invalidateCache: () => { statsDirty = true; },
    syncTheme,
    render,
    readShowHomePreference,
    writeShowHomePreference,
  };
}
