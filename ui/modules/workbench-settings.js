import { appVersionFindingHtml, esc, phoneDisplayName } from "/modules/text.js";
import { appLogo, loadAppIconRegistry } from "/icons.js";
import { mountSettingsDock } from "/modules/settings-dock.js";
import { createReadinessPanel } from "/modules/readiness-panel.js";
import { getDisplayTimezone, setDisplayTimezone, renderTimezoneOptionsHtml, formatPractitionerTimestamp } from "/modules/recording-clock.js";

const SETUP_PROCEDURE = "docs/WINDOWS-NORMAL-ELIGIBILITY.md";
const SHA256 = /^[a-f0-9]{64}$/;

function evidenceField(id, name, control, hint = "") {
  const docs = id + "-help " + id + "-error";
  return '<label class="ic-evidence-field"><span id="' + id + '-label">' + esc(name) + '</span>' +
    control.replace("ATTRS", 'id="' + id + '" aria-labelledby="' + id + '-label" aria-describedby="' + docs + '"') +
    '<small id="' + id + '-help" class="ic-muted">' + esc(hint) + '</small>' +
    '<span id="' + id + '-error" class="ic-evidence-error" hidden></span></label>';
}

function clearEvidenceField(root, field) {
  if (!field?.id) return;
  const error = root.querySelector("#" + field.id + "-error");
  if (!error) return;
  field.removeAttribute("aria-invalid");
  error.textContent = "";
  error.hidden = true;
  error.parentElement.classList.remove("ic-field-error");
}

function clearEvidenceErrors(root) {
  for (const field of root.querySelectorAll('[aria-invalid="true"]')) clearEvidenceField(root, field);
}

function showEvidenceErrors(root, errors) {
  let first;
  for (const field of root.querySelectorAll("input,select")) {
    const message = errors.get(field.id);
    if (!message) continue;
    const error = root.querySelector("#" + field.id + "-error");
    field.setAttribute("aria-invalid", "true");
    error.textContent = message;
    error.hidden = false;
    error.parentElement.classList.add("ic-field-error");
    first ||= field;
  }
  first?.focus();
}

function fileIssue(file, description, max) {
  if (!file) return "Choose " + description + ".";
  return !file.size || file.size > max * 1024 ? "Choose a non-empty JSON file no larger than " + max + " KiB." : "";
}

const JSON_FILE = '<input type="file" accept=".json,application/json" ATTRS>';
const HASH_INPUT = '<input type="text" maxlength="64" autocomplete="off" spellcheck="false" ATTRS>';
const RETAINED_DIGEST = "Paste the 64-character SHA-256 saved separately when this file was collected.";

async function encodeEvidence(file) {
  let binary = "";
  for (const byte of new Uint8Array(await file.arrayBuffer())) binary += String.fromCharCode(byte);
  return btoa(binary);
}

function cleanupEvidenceFields(choices, scoped) {
  return (scoped ? "" : evidenceField("settings-cleanup-device", "Registered test phone",
    '<select ATTRS><option value="">Choose a phone</option>' + choices + '</select>',
    "Open the affected run instead when you know which saved attempt you need.")) +
    evidenceField("settings-cleanup-before", "Original before-state JSON", JSON_FILE,
      "Use the original from before the run, not a new capture.") +
    evidenceField("settings-cleanup-before-hash", "Retained before-state SHA-256", HASH_INPUT, RETAINED_DIGEST) +
    evidenceField("settings-cleanup-after", "Independent after-state JSON", JSON_FILE,
      "Use the separate record for the same attempt: exact session closed, policy and helpers checked, app outcome observed.") +
    evidenceField("settings-cleanup-after-hash", "Retained after-state SHA-256", HASH_INPUT, RETAINED_DIGEST) +
    '<button type="button" class="ic-btn-xs" id="settings-cleanup-check">Check files only</button>' +
    '<div role="status" id="settings-cleanup-result"></div>';
}

const OPERATOR_PROCEDURE = "docs/WINDOWS-NORMAL-ELIGIBILITY.md";
const EVIDENCE_DIGEST = /^[a-f0-9]{64}$/;
const EVIDENCE_MAX = 64 * 1024;
const CLEANUP_INCONCLUSIVE = "The cleanup check is inconclusive. Keep the hold in place; this check does not authorise reuse.";

function describeCleanupFileCheck(report) {
  // Presentation only. Never show authority or marker changes from a file check.
  // Ignore the response prose, including when its status itself is recognized.
  if (report?.marker_changed !== false || report?.reuse_authorized !== false) return CLEANUP_INCONCLUSIVE;
  if (report.status === "not_matched") {
    return "The submitted files did not establish a match for the current hold. Keep the hold in place.";
  }
  if (report.status === "matching_records_need_independent_confirmation") {
    return "The files match this check. Independent confirmation is still required. Keep the hold in place.";
  }
  return CLEANUP_INCONCLUSIVE;
}

function guidedEvidenceField(id, label, help, isFile = false) {
  return `<div class="ic-field"><label for="${id}">${esc(label)}</label>
    <input id="${id}" ${isFile ? 'type="file" accept=".json,application/json"' :
      'type="text" maxlength="64" autocomplete="off" spellcheck="false"'}
      aria-describedby="${id}-hint ${id}-error">
    <small class="ic-muted" id="${id}-hint">${esc(help)}</small>
    <small class="ic-evidence-error" id="${id}-error" hidden></small></div>`;
}

async function readEvidenceFile(file, digest, fileId, digestId, errors, target = null) {
  if (!file || !file.size || file.size > EVIDENCE_MAX) errors.set(fileId, "Choose the original non-empty JSON file (up to 64 KiB).");
  if (!EVIDENCE_DIGEST.test(digest)) errors.set(digestId, "Enter the 64 hexadecimal characters retained separately when this file was collected.");
  if (errors.has(fileId) || errors.has(digestId)) return null;
  let bytes, record;
  try {
    bytes = new Uint8Array(await file.arrayBuffer());
    record = JSON.parse(new TextDecoder("utf-8", {fatal:true}).decode(bytes));
    if (!record || typeof record !== "object" || Array.isArray(record)) throw new Error();
  } catch {
    errors.set(fileId, "This file could not be read as a JSON record. Choose the original again.");
    return null;
  }
  if (target && (record.schema !== "canvas.normal-setup-observation/1" || record.device_id !== target.id)) {
    errors.set(fileId, "Choose the original Canvas setup observation for this exact phone, not another role’s file.");
    return null;
  }
  // File equality only. The original server check still owns the meaning and
  // attribution of the retained records; matching the bytes cannot approve a run.
  const actual = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)),
    byte => byte.toString(16).padStart(2, "0")).join("");
  if (actual !== digest) {
    errors.set(digestId, "This digest does not match the selected file. Use the separately retained digest or the original file.");
    return null;
  }
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary);
}

const optionalToolUse = {
  tesseract: "PUMA actions that read text from screenshots (OCR).",
  ffmpeg: "PUMA video tools and iOS screen recording on the Mac running Appium.",
  xcodebuild: "Appium’s iOS driver on macOS.",
  xcrun: "PUMA’s iOS simulator commands on macOS.",
};

function workstationReport(report) {
  const line = (label, value) => "<dt>" + esc(label) + "</dt><dd>" + esc(value) + "</dd>";
  const listener = {
    ready: "Listener reachable",
    not_ready: "Listener reachable; readiness not confirmed",
    not_reachable: "No usable listener response",
  }[report.appium.status] || "Listener status not established";
  const toolStatus = { present: "Found", missing: "Not found" };
  const optionalRows = Object.entries(report.optional_tools).map(([name, status]) =>
    line(name, (toolStatus[status] || "Not reported") + " · Optional for Canvas. Needed for " +
      (Object.hasOwn(optionalToolUse, name) ? optionalToolUse[name] : "features that use this utility."))).join("");
  return `<dl class="ic-settings-facts">
    ${line("Python", report.python.version + " · " + report.python.status)}
    ${line("PUMA", (report.pumapy.version || "Not installed") + " · " + report.pumapy.status)}
    ${line("PUMA action catalogue", report.puma_catalogue.status.replaceAll("_", " "))}
    ${line("ADB", report.adb.status === "missing" ? "Not found · needed for Android device checks" : toolStatus[report.adb.status] || "Not reported")}
    ${line("Android SDK", report.android_sdk.status === "missing" ? "No SDK path found · ADB can be installed separately" : toolStatus[report.android_sdk.status] || "Not reported")}
    ${line("Appium", listener)}
    ${line("Handset readiness", "Untested · no driver session was opened")}
    ${line("Phone language", "Untested")}
    ${line("Scope", "No device was contacted")}
    ${optionalRows}
    </dl>${report.puma_catalogue.next_step ? "<p>" + esc(report.puma_catalogue.next_step) + "</p>" : ""}`;
}

function plannedPhoneApps(plan, deviceId) {
  const assigned = new Set();
  const used = new Set();
  const add = (appId, executingPhone) => {
    if (!appId) return;
    used.add(appId);
    if (deviceId && executingPhone === deviceId) assigned.add(appId);
  };
  for (const node of plan?.nodes || []) {
    if (node.kind === "action") add(node.app_id, node.device_id);
    if (node.kind === "blueprint") {
      const blueprint = node.blueprint;
      // A blueprint can use several phones. Its parent card is not the role binding.
      for (const step of blueprint?.pinned_snapshot?.steps || []) {
        add(step.app_id, blueprint.role_bindings?.[step.role_id]);
      }
    }
  }
  return { assigned, used };
}

function versionOnFile(value) {
  const raw = String(value ?? "").trim();
  return /^(?:unknown|not recorded|n\/a|—|\*)$/i.test(raw) ? "" : raw;
}

export const STACK_LINKS_KEY = "puma-canvas-stack-links";

function readStackLinks() {
  try {
    const raw = JSON.parse(localStorage.getItem(STACK_LINKS_KEY) || "{}");
    const valid = (v) => {
      const s = String(v || "").trim();
      return /^https?:\/\/\S+$/i.test(s) ? s : "";
    };
    return { farmUrl: valid(raw?.farmUrl), libraryUrl: valid(raw?.libraryUrl) };
  } catch {
    return { farmUrl: "", libraryUrl: "" };
  }
}

function normalizeStackUrl(value) {
  const raw = String(value || "").trim();
  if (!raw) return { ok: true, url: "" };
  try {
    const parsed = new URL(raw);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return { ok: false, error: "URL must start with http:// or https://." };
    }
    return { ok: true, url: parsed.href };
  } catch {
    return { ok: false, error: "Enter a valid URL starting with http:// or https://." };
  }
}

function settingsSoundPanelHtml() {
  return `<div id="settings-sound-panel" class="ic-settings-sound-panel">
    <p class="ic-muted">Offline soft audio cues for Canvas actions, connections, phone events, and run outcomes.</p>
    <label class="ic-switch" for="sound-master-mute">
      <span>Mute all sound</span>
      <input id="sound-master-mute" type="checkbox">
      <span class="ic-switch-ui" aria-hidden="true"></span>
    </label>
    <div class="ic-field">
      <label for="sound-master-volume">Master volume <span id="sound-master-volume-value" class="ic-muted">50%</span></label>
      <input id="sound-master-volume" type="range" min="0" max="100" step="1" value="50">
    </div>
    <div class="ic-sound-presets" role="group" aria-label="Sound presets">
      <button type="button" class="ic-sound-preset-btn" data-sound-preset="studio">Studio Soft</button>
      <button type="button" class="ic-sound-preset-btn" data-sound-preset="execution">Runs &amp; alerts</button>
      <button type="button" class="ic-sound-preset-btn" data-sound-preset="mute">Mute all</button>
    </div>
    <div class="ic-sound-cat">
      <label class="ic-switch" for="sound-ui-enabled">
        <span>Subtle UI clicks</span>
        <input id="sound-ui-enabled" type="checkbox" checked>
        <span class="ic-switch-ui" aria-hidden="true"></span>
      </label>
      <div class="ic-sound-cat-row">
        <input id="sound-ui-volume" type="range" min="0" max="100" step="1" value="35" aria-label="Subtle UI clicks volume">
        <button type="button" class="ic-btn-xs" data-sound-preview="ui">Preview</button>
      </div>
    </div>
    <div class="ic-sound-cat">
      <label class="ic-switch" for="sound-flow-enabled">
        <span>Flow &amp; connections</span>
        <input id="sound-flow-enabled" type="checkbox" checked>
        <span class="ic-switch-ui" aria-hidden="true"></span>
      </label>
      <div class="ic-sound-cat-row">
        <input id="sound-flow-volume" type="range" min="0" max="100" step="1" value="45" aria-label="Flow &amp; connections volume">
        <button type="button" class="ic-btn-xs" data-sound-preview="flow">Preview</button>
      </div>
    </div>
    <div class="ic-sound-cat">
      <label class="ic-switch" for="sound-devices-enabled">
        <span>Phone events</span>
        <input id="sound-devices-enabled" type="checkbox" checked>
        <span class="ic-switch-ui" aria-hidden="true"></span>
      </label>
      <div class="ic-sound-cat-row">
        <input id="sound-devices-volume" type="range" min="0" max="100" step="1" value="55" aria-label="Phone events volume">
        <button type="button" class="ic-btn-xs" data-sound-preview="devices">Preview</button>
      </div>
    </div>
    <div class="ic-sound-cat">
      <label class="ic-switch" for="sound-execution-enabled">
        <span>Runs &amp; alerts</span>
        <input id="sound-execution-enabled" type="checkbox" checked>
        <span class="ic-switch-ui" aria-hidden="true"></span>
      </label>
      <div class="ic-sound-cat-row">
        <input id="sound-execution-volume" type="range" min="0" max="100" step="1" value="60" aria-label="Runs &amp; alerts volume">
        <button type="button" class="ic-btn-xs" data-sound-preview="execution">Preview</button>
      </div>
    </div>
    <p class="ic-muted ic-sound-note">Bundled offline Soft pack audio assets from uisfx.com (CC0 1.0).</p>
  </div>`;
}

export function createWorkbenchSettings({
  $, state, api, autoArrange, closePopovers, insertSuggestedIntermediate, installCatalog,
  onStackLinksChanged, openDefaultsModal, openNodeConfig, openQuickDevicePicker, refreshNextCompat, renderCanvas,
  renderDeviceControl, renderInventory, scenarioDirtyFingerprint, scheduleValidation, snapshotHistory,
  toast, validateCurrentScenario
}) {
  function quickGuideHtml() {
    return `<ol class="ic-quick-guide">
      <li><strong>Build a plan:</strong> Find an action in <strong>Actions</strong>. Click it to add it or drag it onto the board. Open the block to fill its inputs. <strong>Apply</strong> edits the plan; it does not run it.</li>
      <li><strong>Reuse a group:</strong> Open the <strong>Blueprints</strong> tab in the left panel, choose a book and preview a blueprint before dragging it in. Use <strong>Save as blueprint</strong> to keep your own reusable group.</li>
      <li><strong>Choose test phones when needed:</strong> Open <strong>Phones</strong> and check the intended device and test account. In Demo, <strong>Rehearse</strong> uses local fixtures only.</li>
      <li><strong>Inspect and export:</strong> <strong>Run records</strong> shows what was attempted and returned, not necessarily observed on a phone. Use <strong>Export plan</strong> for the draft or Python. Export evidence from the individual <strong>Run record</strong>.</li>
    </ol>`;
  }

  function showAuxModal(dlg = $("#aux-dialog")) {
    if (!dlg) return;
    dlg.classList.remove("ic-dialog-wide-exec", "ic-dialog-wide-runs");
    if (!dlg.open) dlg.showModal();
  }

  function hasStrictBench() {
    const val = state.lastValidation;
    return Boolean(
      val?.normal_bench_sha256 ||
      val?.normal_run_readiness?.strict_bench_configured ||
      (val?.layers?.operational?.devices || []).some(d => d.transport_qualification === "supervised_bench")
    );
  }

  function openQuickGuide() {
    $("#aux-dialog-title").textContent = "Quick guide";
    $("#aux-dialog-body").innerHTML = quickGuideHtml();
    showAuxModal();
  }

  function showStartupRuntimeReview(pre) {
    const settings = $("#about-btn");
    const review = Boolean(pre && (["missing", "differs"].includes(pre.puma_comparison) ||
      pre.python_matches_windows_requirement === false || ["differs", "unavailable"].includes(pre.windows_lock?.status)));
    settings.dataset.runtimeReview = String(review);
    settings.title = review ? "Settings · Review dependency differences" : "Settings and local help";
    if (review) settings.setAttribute("aria-description", "Review this installation’s dependency differences.");
    else settings.removeAttribute("aria-description");
  }

  function showVersionComparison(pre) {
    const result = $("#settings-runtime-result");
    const detail = $("#settings-runtime-deltas");
    const stateLabel = { matches: "matches the pin", differs: "differs from the pin",
      missing: "not installed", not_configured: "no pin configured" }[pre.puma_comparison] || "unknown";
    result.textContent = "Python " + pre.python + " (Windows requirement: 3.12); installed PUMA " +
      (pre.puma_installed_distribution || "not found") + " · " + stateLabel +
      (pre.puma_expected ? " (" + pre.puma_expected + "). " : ". ") +
      "No changes made. This is a local version check, not qualification.";
    const lock = pre.windows_lock;
    if (!lock || lock.status === "not_configured") { detail.replaceChildren(); return; }
    if (lock.status === "unavailable") {
      detail.textContent = "The Windows lock could not be read. Do not treat this as a match.";
      return;
    }
    const rows = (lock.deltas || []).map(row => `<tr><th scope="row">${esc(row.package)}</th><td>${esc(row.installed || "Not installed")}</td><td>${esc(row.expected)}</td></tr>`).join("");
    detail.innerHTML = `<p><strong>Windows dependency lock:</strong> ${Number(lock.matched)} of ${Number(lock.total)} version labels match.</p>
      ${rows ? `<table class="ic-runtime-table"><caption>Differences a fresh pinned installation would address</caption>
        <thead><tr><th scope="col">Dependency</th><th scope="col">Here now</th><th scope="col">Required version</th></tr></thead><tbody>${rows}</tbody></table>`
        : "<p>No package version differences found.</p>"}
      <p>Version labels do not verify installed file hashes or runtime compatibility.</p>
      ${pre.puma_required_revision ? `<details class="ic-rec-disclosure"><summary>Required upstream source</summary>
        <p>Revision <code>${esc(pre.puma_required_revision)}</code>; tree <code>${esc(pre.puma_required_tree || "not supplied")}</code>. These are required, not verified local values.</p></details>` : ""}`;
  }

  const BOARD_SKIN_KEY = "canvas-clear-board-skin";
  function applyBoardSkin(value, save = false) {
    const skin = value === "blueprint" ? value : "standard";
    $("#app").dataset.boardSkin = skin;
    if (save) try { localStorage.setItem(BOARD_SKIN_KEY, skin); } catch {}
  }
  function restoreBoardSkin() {
    try { applyBoardSkin(localStorage.getItem(BOARD_SKIN_KEY)); }
    catch { applyBoardSkin("standard"); }
  }

  let settingsDock = null;
  let unsubscribeSound = null;
  function cleanupSoundSubscription() {
    if (typeof unsubscribeSound === "function") {
      try { unsubscribeSound(); } catch {}
      unsubscribeSound = null;
    }
  }

  function bindSettingsSoundPanel(panel) {
    cleanupSoundSubscription();
    if (!panel) return;
    const sfx = window.PumaSound;
    const categories = ["ui", "flow", "devices", "execution"];
    const get = (sel) => panel.querySelector(sel);
    const getAll = (sel) => Array.from(panel.querySelectorAll(sel));

    const syncUi = (cfg) => {
      if (!cfg || !panel.isConnected) return;
      const muteEl = get("#sound-master-mute");
      const volEl = get("#sound-master-volume");
      const volLbl = get("#sound-master-volume-value");
      if (muteEl) muteEl.checked = Boolean(cfg.muted);
      const masterPct = Math.round(Number(cfg.masterVolume ?? 0.5) * 100);
      if (volEl) volEl.value = String(masterPct);
      if (volLbl) volLbl.textContent = `${masterPct}%`;
      for (const cat of categories) {
        const enEl = get(`#sound-${cat}-enabled`);
        const cVolEl = get(`#sound-${cat}-volume`);
        if (enEl && cfg[cat]) enEl.checked = Boolean(cfg[cat].enabled);
        if (cVolEl && cfg[cat]) cVolEl.value = String(Math.round(Number(cfg[cat].volume ?? 0.5) * 100));
      }
      const activePreset = sfx?.getActivePreset?.() || "";
      for (const presetBtn of getAll("[data-sound-preset]")) {
        const isMatch = Boolean(activePreset) && presetBtn.dataset.soundPreset === activePreset;
        presetBtn.classList.toggle("is-active", isMatch);
        presetBtn.classList.toggle("ic-sound-preset-active", isMatch);
        presetBtn.setAttribute("aria-pressed", String(isMatch));
      }
    };

    if (sfx?.subscribe) {
      unsubscribeSound = sfx.subscribe(syncUi);
    } else if (sfx?.getSettings) {
      syncUi(sfx.getSettings());
    }

    get("#sound-master-mute")?.addEventListener("change", (e) => {
      sfx?.setMuted?.(e.target.checked);
    });
    get("#sound-master-volume")?.addEventListener("input", (e) => {
      const pct = Number(e.target.value);
      const volLbl = get("#sound-master-volume-value");
      if (volLbl) volLbl.textContent = `${pct}%`;
      sfx?.setMasterVolume?.(pct / 100);
    });
    for (const cat of categories) {
      get(`#sound-${cat}-enabled`)?.addEventListener("change", (e) => {
        sfx?.setCategoryEnabled?.(cat, e.target.checked);
      });
      get(`#sound-${cat}-volume`)?.addEventListener("input", (e) => {
        sfx?.setCategoryVolume?.(cat, Number(e.target.value) / 100);
      });
    }
    for (const presetBtn of getAll("[data-sound-preset]")) {
      presetBtn.addEventListener("click", () => {
        sfx?.applyPreset?.(presetBtn.dataset.soundPreset);
      });
    }
    for (const prevBtn of getAll("[data-sound-preview]")) {
      prevBtn.addEventListener("click", () => {
        sfx?.preview?.(prevBtn.dataset.soundPreview);
      });
    }
  }
  function bindCleanupEvidence(scope = null) {
    const fields = $("#settings-cleanup-fields");
    const result = $("#settings-cleanup-result");
    const scopeLine = $("#cleanup-recorded-hold");
    const get = name => $("#settings-cleanup-" + name);
    let generation = 0;
    fields.addEventListener("input", event => {
      ++generation;
      clearEvidenceField(fields, event.target);
      result.textContent = "";
      if (scopeLine) scopeLine.textContent = "Current cleanup status: Unknown until the files are checked.";
    });
    get("check").onclick = async () => {
      const request = ++generation;
      const id = scope?.device_id || get("device")?.value || "";
      const before = get("before").files[0], after = get("after").files[0];
      const baseline_sha256 = get("before-hash").value.trim().toLowerCase();
      const observation_sha256 = get("after-hash").value.trim().toLowerCase();
      const errors = new Map();
      const issue = (name, text) => { if (text) errors.set("settings-cleanup-" + name, text); };
      clearEvidenceErrors(fields);
      if (!id) issue("device", "Choose the registered test phone for these records.");
      issue("before", fileIssue(before, "the original before-state JSON", 64));
      if (!SHA256.test(baseline_sha256)) issue("before-hash", RETAINED_DIGEST);
      issue("after", fileIssue(after, "the independent after-state JSON", 64));
      if (!SHA256.test(observation_sha256)) issue("after-hash", RETAINED_DIGEST);
      if (errors.size) {
        result.textContent = "Complete the marked fields to check the files.";
        showEvidenceErrors(fields, errors);
        return;
      }
      const current = () => request === generation && result.isConnected && $("#aux-dialog").open;
      if (scopeLine) scopeLine.textContent = "Current cleanup status: Unknown until the files are checked.";
      try {
        const [baseline, observation] = await Promise.all([encodeEvidence(before), encodeEvidence(after)]);
        if (!current()) return;
        result.textContent = "Checking the supplied files…";
        const reply = await api("scenarios/review-cleanup", {device_id:id, baseline, baseline_sha256,
          observation, observation_sha256,
          ...(scope ? {scenario_run_id:scope.scenario_run_id, receipt_id:scope.receipt_id} : {})});
        if (!current()) return;
        if (reply?.marker_changed !== false || reply?.reuse_authorized !== false)
          throw new Error("This response does not establish cleanup. Keep any hold in place.");
        if (scopeLine) {
          const binding = reply.historical_scope;
          const same = binding && ["scenario_run_id", "receipt_id", "device_id", "attempt"].every(key => binding[key] === scope[key]);
          if (!same) {
            scopeLine.textContent = "Current cleanup status for this attempt: Unknown.";
            result.textContent = "Cleanup hold remains in place. The supplied files did not match this attempt. See /help.html for cleanup review details.";
            return;
          }
          scopeLine.textContent = "At this check: a hold was recorded for this attempt.";
        }
        result.textContent = describeCleanupFileCheck(reply);
      } catch (err) {
        if (current()) {
          if (scopeLine) scopeLine.textContent = "Current cleanup status for this attempt: Unknown.";
          result.textContent = CLEANUP_INCONCLUSIVE;
        }
      }
    };
  }

  function openHistoricalCleanup(scope, returnToRun) {
    if (state.config?.preview) return;
    const dlg = $("#aux-dialog");
    dlg.classList.remove("ic-dialog-wide", "ic-dialog-wide-bp", "ic-dialog-wide-runs", "ic-dialog-wide-exec");
    $("#aux-dialog-title").textContent = "Check cleanup files for this attempt";
    $("#aux-dialog-body").innerHTML = `
      <dl class="ic-settings-facts">
        <dt>Saved run</dt><dd>${esc(scope.run_label)} · ${esc(scope.scenario_run_id)}</dd>
        <dt>Recorded test phone</dt><dd>${esc(scope.device_label)}</dd>
        <dt>Host attempt</dt><dd><code>${esc(scope.attempt)}</code></dd>
        <dt>Original before-state digest</dt><dd>Not retained with this run. Use the separately retained original digest.</dd>
      </dl>
      <p id="cleanup-recorded-hold">Current cleanup status: Unknown until the files are checked.</p>
      <p>File checking does not verify the observer or clear a hold. See the <a href="/help.html" target="_blank" rel="noopener">help guide</a> for cleanup review details.</p>
      <div id="settings-cleanup-fields">${cleanupEvidenceFields("", true)}</div>
      <button type="button" id="back-to-cleanup-run" class="ic-btn-xs">Back to this run</button>
    `;
    bindCleanupEvidence(scope);
    $("#back-to-cleanup-run").onclick = returnToRun;
    showAuxModal(dlg);
    $("#settings-cleanup-before").focus();
  }

  function openGuidedRunReview(guided) {
    const dlg = $("#aux-dialog"), body = $("#aux-dialog-body"), title = $("#aux-dialog-title");
    const back = '<button type="button" class="ic-pill" id="guided-run-return">Return to run review</button>';
    const procedure = (section) => `<p>See the <a href="/help.html" target="_blank" rel="noopener">help guide</a> or <code>${OPERATOR_PROCEDURE}</code> (“${esc(section)}”) for reference.</p>`;
    const details = '<details class="ic-run-check-details"><summary>Where to get the records</summary>';
    const digestHint = "Paste the SHA-256 retained separately when this file was collected.";
    const targets = guided.targets;
    const cleanup = guided.kind === "cleanup";
    const guide = guided.kind === "guide";
    if (guide) {
      const topic = guided.topic;
      const topics = {
        setup: ["Setup details", "This plan scope is not configured in a strict bench profile yet. See the help guide for setup details."],
        cleanup: ["Cleanup details", "A cleanup hold is active for this phone. Compare the retained before/after records for the matching attempt to review cleanup."],
        offline: ["Connection details", "Reconnect the assigned test phone via USB ADB and unlock it before running."],
        identity: ["Phone identity details", "The phone identity is unresolved. Check or reconcile the device in Phones."],
        listener: ["Appium details", "Appium must be running and reachable before starting a run. Canvas does not start Appium automatically from this dialog."],
      };
      const [heading, instruction] = topics[topic];
      title.textContent = heading;
      const phonesRoute = ["offline", "identity"].includes(topic);
      body.innerHTML = `${targets.length === 1 ? `<p><strong>${esc(targets[0].label)}</strong></p>` : ""}
        <p>${esc(instruction)}</p>
        ${procedure(topic === "cleanup" ? "Cleanup review is separate from a returned action" : "Operator-only preflight evidence tools")}
        <div class="ic-dialog-actions">${back}${phonesRoute ? '<button type="button" class="ic-pill" id="guided-open-phones">Open saved Phones list</button>' : ""}</div>
        ${phonesRoute ? '<p class="ic-muted">After updating Phones, return to the plan and choose Run again.</p>' : ""}`;
      $("#guided-run-return").onclick = guided.recheck;
      if (phonesRoute) $("#guided-open-phones").onclick = () => {
        if (!guided.current()) { guided.recheck(); return; }
        dlg.close();
        $("#device-pill").click();
        if (targets.length === 1 && targets[0].exact && targets[0].stillExact()) {
          $(`#device-list [data-pick-device="${CSS.escape(targets[0].id)}"]`)?.focus();
        }
      };
      showAuxModal(dlg);
      $("#guided-run-return").focus();
      return;
    }

    const paired = targets.length === 2;
    const roles = targets.map(t => {
      // Unique short response labels; no endpoint address or serial is printed here.
      const role = t.role.trim().slice(0, 74);
      const duplicate = targets.some(other => other.id !== t.id && other.role.trim().slice(0, 74).toLowerCase() === role.toLowerCase());
      return {device_id:t.id, label:duplicate ? (targets.indexOf(t) + 1) + ". " + role : role};
    });
    const heading = cleanup ? "Check cleanup records" : "Check setup records";
    title.textContent = targets.length === 1 ? heading + ": " + targets[0].label : heading + " for this plan";
    const primary = cleanup ? "settings-cleanup-check" : "settings-normal-check";
    const resultId = cleanup ? "settings-cleanup-result" : "settings-normal-result";
    const instructions = cleanup ?
      `<p>Compare the retained records for the current phone hold. A file match does not clear the hold or prove cleanup.</p>
       ${details}<p>Use the original before-state and the independent after-state for the same phone and attempt, with each separately retained digest. A fresh capture cannot replace the original.</p>
       ${procedure("Cleanup review is separate from a returned action")}</details>` :
      `<p>${paired ? "This is a paired check. Keep each phone’s records with its own role." : "Check files for the named role only."} Matching files do not qualify this launch.</p>
       ${details}<ol><li>Use the phone observation saved after checking the registered device and app starting state.</li>
       <li>Use the setup observation from <strong>ComposeObservation</strong> and the printed digest kept separately at collection. Do not edit the JSON or replace a missing digest by recomputing it from an unverified copy.</li>
       <li>Keep the original paired before-state and separate lifecycle approval for the operator’s launch setup. This file check does not collect those items or generate launch inputs.</li></ol>
       ${procedure("Operator-only preflight evidence tools")}</details>`;
    body.innerHTML = `${instructions}
      ${cleanup ? `<p id="guided-fixed-phone"><strong>${esc(targets[0].label)}</strong></p>
        ${guidedEvidenceField("settings-cleanup-before", "Original before-state JSON", "Keep the original from before this attempt.", true)}
        ${guidedEvidenceField("settings-cleanup-before-hash", "Retained before-state SHA-256", digestHint)}
        ${guidedEvidenceField("settings-cleanup-after", "Independent after-state JSON", "Use the separate observation for the same phone and attempt.", true)}
        ${guidedEvidenceField("settings-cleanup-after-hash", "Retained after-state SHA-256", digestHint)}` :
        targets.map((t, n) => `<fieldset class="ic-guided-role" data-guided-role="${n}">
          <legend>${esc(t.label)}</legend>
          ${guidedEvidenceField("normal-proof-" + (n+1), "Retained setup observation JSON", "Use the exact role’s observation made at setup, not a newly edited copy.", true)}
          ${guidedEvidenceField("normal-sha-" + (n+1), "Retained observation SHA-256", digestHint)}
        </fieldset>`).join("")}
      ${paired ? '<button type="button" class="ic-btn-xs" id="guided-show-all-roles" hidden>Show both roles</button>' : ""}
      <div id="${resultId}" role="status" tabindex="-1"></div>
      <div class="ic-dialog-actions">${back}<button id="${primary}" type="button" class="ic-pill ic-pill-run">Check files only</button></div>`;
    const result = $("#" + resultId), check = $("#" + primary);
    const first = cleanup ? "#settings-cleanup-before" : "#normal-proof-1";
    const allFields = [...body.querySelectorAll("input")];
    const roleRows = [...body.querySelectorAll("[data-guided-role]")];
    const showAll = $("#guided-show-all-roles");
    let generation = 0;
    const current = (request) => dlg.open && result.isConnected && request === generation;
    const field = id => $("#" + id);
    const displayErrors = (errors) => {
      for (const input of allFields) {
        const message = errors.get(input.id);
        const error = field(input.id + "-error");
        input.toggleAttribute("aria-invalid", Boolean(message));
        if (message) input.setAttribute("aria-invalid", "true");
        error.textContent = message || "";
        error.hidden = !message;
      }
    };
    const showRoles = indexes => {
      const narrowed = indexes.length === 1 && paired;
      roleRows.forEach((row, i) => { row.hidden = narrowed && i !== indexes[0]; });
      if (showAll) showAll.hidden = !narrowed;
    };
    if (showAll) showAll.onclick = () => {
      showRoles([]);
      (allFields.find(input => input.getAttribute("aria-invalid") === "true") || allFields[0])?.focus();
    };
    for (const input of allFields) input.addEventListener("input", () => {
      ++generation;
      check.disabled = false;
      input.removeAttribute("aria-invalid");
      const error = field(input.id + "-error");
      error.textContent = ""; error.hidden = true;
      result.textContent = "";
    });
    $("#guided-run-return").onclick = guided.recheck;
    check.onclick = async () => {
      if (!guided.current()) { guided.recheck(); return; }
      const request = ++generation;
      const errors = new Map();
      const read = (fileId, hashId, target) => {
        const digest = field(hashId).value.trim().toLowerCase();
        return readEvidenceFile(field(fileId).files[0], digest, fileId, hashId, errors, target)
          .then(record => ({record, digest}));
      };
      check.disabled = true;
      result.textContent = "";
      displayErrors(errors);
      try {
        const inputs = cleanup ? await Promise.all([
          read("settings-cleanup-before", "settings-cleanup-before-hash"),
          read("settings-cleanup-after", "settings-cleanup-after-hash"),
        ]) : await Promise.all(targets.map((t, i) => read("normal-proof-" + (i+1), "normal-sha-" + (i+1), t)));
        if (!current(request)) return;
        if (!guided.current()) { guided.recheck(); return; }
        if (errors.size) {
          const affected = targets.flatMap((_, i) => errors.has("normal-proof-" + (i+1)) || errors.has("normal-sha-" + (i+1)) ? [i] : []);
          showRoles(affected); displayErrors(errors);
          result.textContent = affected.length ? "Check the highlighted inputs for " + affected.map(i => targets[i].role).join(", ") + "." :
            "Check the highlighted inputs. The hold has not changed.";
          allFields.find(input => errors.has(input.id))?.focus();
          return;
        }
        result.textContent = "Checking the selected records only…";
        const report = cleanup ? await api("scenarios/review-cleanup", {
          device_id:targets[0].id, baseline:inputs[0].record, baseline_sha256:inputs[0].digest,
          observation:inputs[1].record, observation_sha256:inputs[1].digest,
        }) : await api("scenarios/review-normal-setup", {roles,
          evidence:Object.fromEntries(targets.map((t, i) => [t.id, {record:inputs[i].record, retained_sha256:inputs[i].digest}])),
        });
        if (!current(request)) return;
        if (!guided.current()) { guided.recheck(); return; }
        if (cleanup) {
          result.textContent = describeCleanupFileCheck(report);
          return;
        }
        const exactReport = Array.isArray(report.roles) && report.roles.length === roles.length &&
          roles.every(r => report.roles.filter(row => row.role === r.label && Array.isArray(row.requirements)).length === 1);
        if (report.run_authorized !== false || report.requires_independent_verification !== true || !exactReport) {
          result.textContent = "No usable result matched these roles. No launch clearance has been established.";
          return;
        }
        const issues = roles.map(r => report.roles.find(row => row.role === r.label).requirements);
        const affected = issues.flatMap((reasons, n) => reasons.length ? [n] : []);
        showRoles(affected);
        for (const n of affected) errors.set("normal-proof-" + (n+1), issues[n].join(" "));
        displayErrors(errors);
        const launchIssues = (report.requirements || []).map(message => "For this launch: " + message);
        result.textContent = [report.state === "submitted_records_match" && !affected.length && !launchIssues.length
          ? "The supplied records match this check. This is not launch approval or independent verification."
          : "The setup remains open. No launch was qualified.", ...launchIssues].join(" ");
        if (affected.length) field("normal-proof-" + (affected[0]+1)).focus();
      } catch (err) {
        if (current(request)) {
          if (!guided.current()) { guided.recheck(); return; }
          result.textContent = cleanup ? CLEANUP_INCONCLUSIVE : "Could not check these records: " + err.message;
        }
      } finally {
        if (current(request)) check.disabled = false;
      }
    };
    showAuxModal(dlg);
    (paired ? $("#guided-run-return") : $(first)).focus();
  }

  function openAboutModal(guided = null, initialTab = "general") {
    const dlg = $("#aux-dialog");
    settingsDock?.unmount();
    cleanupSoundSubscription();
    dlg?.classList.remove("ic-dialog-wide", "ic-dialog-wide-bp", "ic-dialog-wide-exec", "ic-dialog-wide-runs");
    if (guided) return openGuidedRunReview(guided);
    const tabAliases = {
      general: "general", canvas: "general", appearance: "general", timezone: "general",
      sound: "sound", audio: "sound",
      stack: "stack", connected: "stack", links: "stack",
      runtime: "runtime", versions: "runtime", setup: "runtime", cleanup: "runtime", compatibility: "runtime", about: "runtime", help: "runtime",
    };
    const activeTab = tabAliases[String(initialTab || "general").toLowerCase()] || "general";
    const cfg = state.config || {};
    const native = cfg.native_distribution || {};
    const modeLabel = cfg.preview
      ? "Demonstration mode (isolated synthetic profile; physical dispatch disabled)"
      : native.revision
        ? "Normal mode · plan and review test phone roles; live transport requires separate qualification"
        : "Workspace mode";
    const versionLabel = cfg.app_version || "0.6.0-beta.1";
    const stageLabel = cfg.release_stage === "public_beta" || !cfg.app_version
      ? " · Beta"
      : cfg.release_stage === "preliminary_v1_candidate"
        ? " · Preliminary"
        : cfg.release_stage === "offline_v1"
          ? " · Offline"
          : "";
    const pumaPin = native.version
      ? `${native.version} (${String(native.revision || "").slice(0, 8)})`
      : (cfg.pin || "Unknown");
    const platforms = Array.isArray(cfg.supported_platforms) && cfg.supported_platforms.length
      ? cfg.supported_platforms.join("; ")
      : "Windows x64 (Python 3.12)";
    const registeredChoices = state.devices.filter(d => d.recorded_device_kind === "physical" && !d.is_synthetic)
      .map(d => `<option value="${esc(d.id)}">${esc(phoneDisplayName(d, state.devices))}</option>`).join("");
    const identityNote = "If your test phone is missing, run discovery and resolve any pending identity review. An emulator or unconfirmed ADB entry is not a registered physical phone.";
    const stackLinks = readStackLinks();
    const tabMeta = [
      ["general", "General & Timezone"],
      ["sound", "Audio & Sound"],
      ["stack", "Connected Stack"],
      ["runtime", "Runtime & About"],
    ];
    $("#aux-dialog-title").textContent = "Settings";
    $("#aux-dialog-body").innerHTML = `
      <div class="ic-settings-tabs" role="tablist" aria-label="Settings sections">
        ${tabMeta.map(([key, label]) => {
          const sel = key === activeTab;
          return `<button type="button" role="tab" id="settings-tab-${key}" class="ic-settings-tab" data-settings-tab="${key}" aria-controls="settings-panel-${key}" aria-selected="${sel}" tabindex="${sel ? "0" : "-1"}">${esc(label)}</button>`;
        }).join("")}
      </div>

      <section id="settings-panel-general" class="ic-settings-tab-panel" role="tabpanel" aria-labelledby="settings-tab-general" data-settings-panel="general"${activeTab === "general" ? "" : " hidden"}>
        <div class="ic-layer-card" data-settings-card="canvas">
          <h3 id="settings-section-canvas" tabindex="-1">Appearance</h3>
          <div class="ic-field">
            <label for="settings-board-skin">Board colours</label>
            <select id="settings-board-skin"><option value="standard">Standard</option><option value="blueprint">Blueprint blue</option></select>
            <small class="ic-muted">Changes only board and action-card colours. It does not alter plans or run records.</small>
          </div>
        </div>
        <div class="ic-layer-card" data-settings-card="timezone">
          <h3 id="settings-section-timezone" tabindex="-1">Display &amp; export timezone</h3>
          <div class="ic-field">
            <label for="settings-tz-filter">Filter timezones</label>
            <input type="search" id="settings-tz-filter" placeholder="Filter timezones (e.g. London, New York, Tokyo)…" autocomplete="off">
          </div>
          <div class="ic-field">
            <label for="settings-tz-select">Active timezone</label>
            <select id="settings-tz-select">${renderTimezoneOptionsHtml(getDisplayTimezone())}</select>
            <small id="settings-tz-preview" class="ic-muted" role="status" aria-live="polite"></small>
          </div>
        </div>
      </section>

      <section id="settings-panel-sound" class="ic-settings-tab-panel" role="tabpanel" aria-labelledby="settings-tab-sound" data-settings-panel="sound"${activeTab === "sound" ? "" : " hidden"}>
        <div class="ic-layer-card" data-settings-card="sound">
          <h3 id="settings-section-sound" tabindex="-1">Audio &amp; Sound</h3>
          ${settingsSoundPanelHtml()}
        </div>
      </section>

      <section id="settings-panel-stack" class="ic-settings-tab-panel" role="tabpanel" aria-labelledby="settings-tab-stack" data-settings-panel="stack"${activeTab === "stack" ? "" : " hidden"}>
        <div class="ic-layer-card" data-settings-card="stack">
          <h3 id="settings-section-stack" tabindex="-1">Connected Stack</h3>
          <p class="ic-muted">Configure optional links shown inside the PUMA Suite switcher menu. Only <code>http://</code> and <code>https://</code> URLs are accepted.</p>
          <div class="ic-stack-links-grid">
            <div class="ic-field">
              <label for="stack-farm-url">OpenVAL Farm URL</label>
              <input id="stack-farm-url" type="url" autocomplete="off" spellcheck="false" placeholder="https://farm.example.local" value="${esc(stackLinks.farmUrl)}">
            </div>
            <div class="ic-field">
              <label for="stack-library-url">OpenVAL Library URL</label>
              <input id="stack-library-url" type="url" autocomplete="off" spellcheck="false" placeholder="https://library.example.local" value="${esc(stackLinks.libraryUrl)}">
            </div>
          </div>
          <div class="ic-stack-actions">
            <button type="button" id="stack-links-save" class="ic-pill ic-pill-run">Save links</button>
            <button type="button" id="stack-links-clear" class="ic-pill">Clear</button>
          </div>
          <p id="stack-links-status" class="ic-stack-status ic-muted" role="status" aria-live="polite"></p>
        </div>
      </section>

      <section id="settings-panel-runtime" class="ic-settings-tab-panel" role="tabpanel" aria-labelledby="settings-tab-runtime" data-settings-panel="runtime"${activeTab === "runtime" ? "" : " hidden"}>
        <div class="ic-settings-section-grid">
          <section class="ic-layer-card" data-settings-card="runtime" aria-labelledby="settings-section-runtime">
            <h3 id="settings-section-runtime" tabindex="-1">Runtime &amp; versions</h3>
            <dl class="ic-settings-facts">
              <dt>Active mode</dt><dd><strong>${esc(modeLabel)}</strong></dd>
              <dt>Canvas version</dt><dd><code>${esc(versionLabel)}</code>${esc(stageLabel)}</dd>
              <dt>Canvas source</dt><dd><code>${esc(cfg.canvas_source_commit || "Not recorded for this install")}</code></dd>
              <dt>Required PUMA</dt><dd><code>${esc(pumaPin)}</code></dd>
              <dt>Installation</dt><dd>${esc(platforms)}</dd>
            </dl>
            <p class="ic-muted">You can edit plans without a phone. Demo does not contact one.</p>
            <div class="ic-settings-btn-row">
              <button type="button" id="settings-runtime-check" class="ic-btn-xs">Check installed versions</button>
              <button type="button" id="settings-doctor" class="ic-btn-xs">Check workstation setup</button>
              <button type="button" id="settings-phones" class="ic-btn-xs">Open test phones and accounts</button>
              <button type="button" class="ic-btn-xs" id="settings-stage-review" aria-expanded="false" aria-controls="settings-stage-guide">Review a separate installation</button>
            </div>
            <p id="settings-runtime-result" role="status"></p>
            <div id="settings-runtime-deltas"></div>
            <div id="settings-doctor-results" role="status"></div>
            <div id="settings-stage-guide" hidden>
              <ol>
                <li>Keep this installation and its records where they are. Get the approved Canvas archive and its SHA-256 from a separate trusted source.</li>
                <li>Follow <code>docs/CANVAS_NATIVE_INSTALL.md</code>. Choose a new folder and run the installer first with <code>-ReviewOnly</code>. This checks the inputs without installing or changing the current profile.</li>
                <li>If you choose to install in the new folder, start its Demo, test the required workflows and retain its installation record. Continue using the original until the staged copy is approved.</li>
                <li>To go back, close the staged copy and use your original launcher. Do not copy the staged database over your original records.</li>
              </ol>
              <p>Canvas does not download or apply updates from this screen.</p>
            </div>
          </section>
          ${cfg.preview ? "" : `<section class="ic-layer-card" data-settings-card="setup" aria-labelledby="settings-section-setup">
            <h3 id="settings-section-setup" tabindex="-1">Normal setup review</h3>
            <p>Compare the selected test phones with their independently retained setup records.</p>
            <button type="button" id="settings-normal-open" class="ic-btn-xs" aria-expanded="false">Review Normal setup</button>
            <div id="settings-normal-fields" hidden><p>${esc(identityNote)}</p>
              <p>For each role, select the setup observation from <code>ComposeObservation</code>. See the <a href="/help.html#strict-bench" target="_blank" rel="noopener">help guide</a> for optional strict bench profiles.</p>
              ${[1,2].map(i => `<fieldset><legend>Phone ${i}${i === 2 ? " (optional)" : ""}</legend>
                <label>Role name <input id="normal-role-${i}" value="Phone ${i}" maxlength="80"></label>
                ${evidenceField("normal-phone-" + i, "Registered test phone", '<select ATTRS><option value="">Choose a phone</option>' + registeredChoices + '</select>',
                  "Choose the exact phone that this role’s observation covers.")}
                ${evidenceField("normal-proof-" + i, "Retained setup observation JSON", JSON_FILE,
                  "Use the observation made after independently checking the app’s starting state.")}
                ${evidenceField("normal-sha-" + i, "Retained observation SHA-256", HASH_INPUT, RETAINED_DIGEST)}
                ${evidenceField("normal-before-" + i, "Original matching before-state JSON", JSON_FILE,
                  "Keep the original paired file from ComposeObservation. Required only to download launch inputs.")}
              </fieldset>`).join("")}
              <button type="button" id="settings-normal-check" class="ic-btn-xs">Check setup requirements</button>
              <div class="ic-evidence-field"><label class="ic-field-inline"><input type="checkbox" id="settings-normal-approve" aria-describedby="settings-normal-approve-error"><span>I approve the documented standard Appium lifecycle on these exact test phones for the planned scope, including possible temporary setup and helper changes.</span></label><span id="settings-normal-approve-error" class="ic-evidence-error" hidden></span></div>
              <button type="button" id="settings-normal-generate" class="ic-btn-xs">Download reviewed launch profile</button>
              <p>Use this profile from the intended dedicated Windows Canvas installation without editing its files. Starting a run still requires separate approval.</p>
              <div role="status" id="settings-normal-result"></div>
            </div>
          </section>
          <section class="ic-layer-card" data-settings-card="cleanup" aria-labelledby="settings-section-cleanup">
            <h3 id="settings-section-cleanup" tabindex="-1">Test phone cleanup</h3>
            <p>After an interrupted or completed physical run, the phone stays on hold until cleanup is reviewed.</p>
            ${(!hasStrictBench() && registeredChoices) ? `<div class="ic-field" style="margin-bottom:8px;">
              <label for="settings-direct-hold-device">Quick Run hold</label>
              <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
                <select id="settings-direct-hold-device">${registeredChoices}</select>
                <button type="button" class="ic-btn-xs" id="settings-clear-direct-hold-btn">Clear Quick Run hold</button>
              </div>
              <p id="settings-direct-hold-result" class="ic-muted" role="status" aria-live="polite"></p>
            </div>` : ""}
            <button type="button" class="ic-btn-xs" id="settings-cleanup-open" aria-expanded="false">Review cleanup records</button>
            <div id="settings-cleanup-fields" hidden>
              <p>Only phones with a recorded physical identity are listed. Open the affected run for an attempt-specific review.</p>
              ${cleanupEvidenceFields(registeredChoices, false)}
              <p>See the <a href="/help.html" target="_blank" rel="noopener">help guide</a> for cleanup review details.</p>
            </div>
          </section>`}
          <section class="ic-layer-card" data-settings-card="compatibility" aria-labelledby="settings-section-compatibility">
            <h3 id="settings-section-compatibility" tabindex="-1">Known compatibility limitations</h3>
            <ul class="ic-settings-limitations">
              <li><strong>Android:</strong> The application catalogue is included. Physical-device acceptance of this build is still outstanding.</li>
              <li><strong>iOS:</strong> The action catalogue is included. This build has not been tested on an iPhone.</li>
              <li><strong>Google Maps:</strong> Upstream <code>pumapy 7.1.0</code> pins <code>26.47.00</code>; Google Maps <code>26.49.00</code> fails <code>home_state</code> detection.</li>
              <li><strong>Motorola Android 13 Settings &amp; messaging:</strong> Verify app version pins and test accounts locally before relying on automation.</li>
              <li><strong>Execution &amp; verification:</strong> Independent steps can be planned together. This build has not qualified simultaneous handset use.</li>
            </ul>
          </section>
          <section class="ic-layer-card" data-settings-card="help" aria-labelledby="settings-section-help">
            <h3 id="settings-section-help" tabindex="-1">About Canvas and local help</h3>
            <p class="ic-muted">Canvas is an independent tool for making test plans and recording their runs. It uses the Netherlands Forensic Institute’s PUMA runtime.</p>
            <details class="ic-rec-disclosure"><summary>Quick guide to Canvas</summary>${quickGuideHtml()}</details>
            <p class="ic-muted" style="margin:4px 0 0;"><a href="/help.html" target="_blank" rel="noopener">Open Help Guide</a> · See also <code>README.md</code>, <code>GETTING_STARTED.md</code>, <code>USER_GUIDE.md</code>, <code>KNOWN_LIMITATIONS.md</code>, <code>TROUBLESHOOTING.md</code>, and <code>SECURITY.md</code> in your Canvas installation folder.</p>
            <p class="ic-muted" style="margin:4px 0 0;">Before reporting a bug, attach Canvas version, active mode (Normal/Demo), sanitised logs, and synthetic reproduction steps — never include live case evidence, serials, or credentials.</p>
          </section>
        </div>
      </section>
    `;

    const tabButtons = Array.from(dlg.querySelectorAll("[data-settings-tab]"));
    const tabPanels = Array.from(dlg.querySelectorAll("[data-settings-panel]"));
    const activateTab = (tabKey, focusTab = false) => {
      for (const btn of tabButtons) {
        const isSelected = btn.dataset.settingsTab === tabKey;
        btn.setAttribute("aria-selected", String(isSelected));
        btn.tabIndex = isSelected ? 0 : -1;
        if (isSelected && focusTab) btn.focus();
      }
      for (const panel of tabPanels) {
        panel.hidden = panel.dataset.settingsPanel !== tabKey;
      }
    };
    tabButtons.forEach((btn, idx) => {
      btn.addEventListener("click", () => activateTab(btn.dataset.settingsTab));
      btn.addEventListener("keydown", (e) => {
        let next = -1;
        if (e.key === "ArrowRight") next = (idx + 1) % tabButtons.length;
        else if (e.key === "ArrowLeft") next = (idx - 1 + tabButtons.length) % tabButtons.length;
        else if (e.key === "Home") next = 0;
        else if (e.key === "End") next = tabButtons.length - 1;
        if (next >= 0) {
          e.preventDefault();
          activateTab(tabButtons[next].dataset.settingsTab, true);
        }
      });
    });

    bindSettingsSoundPanel($("#settings-sound-panel"));
    dlg.addEventListener("close", cleanupSoundSubscription, { once: true });

    const stackSave = $("#stack-links-save");
    const stackClear = $("#stack-links-clear");
    const stackStatus = $("#stack-links-status");
    const farmInput = $("#stack-farm-url");
    const libInput = $("#stack-library-url");
    stackSave?.addEventListener("click", () => {
      const farm = normalizeStackUrl(farmInput?.value);
      const lib = normalizeStackUrl(libInput?.value);
      if (!farm.ok) {
        if (stackStatus) {
          stackStatus.textContent = "OpenVAL Farm: " + farm.error;
          stackStatus.classList.add("is-error");
        }
        farmInput?.focus();
        return;
      }
      if (!lib.ok) {
        if (stackStatus) {
          stackStatus.textContent = "OpenVAL Library: " + lib.error;
          stackStatus.classList.add("is-error");
        }
        libInput?.focus();
        return;
      }
      try {
        localStorage.setItem(STACK_LINKS_KEY, JSON.stringify({ farmUrl: farm.url, libraryUrl: lib.url }));
      } catch {
        if (stackStatus) {
          stackStatus.textContent = "Could not save links to local browser storage.";
          stackStatus.classList.add("is-error");
        }
        return;
      }
      if (farmInput) farmInput.value = farm.url;
      if (libInput) libInput.value = lib.url;
      if (stackStatus) {
        stackStatus.textContent = "Connected stack links saved.";
        stackStatus.classList.remove("is-error");
      }
      try { onStackLinksChanged?.(); } catch {}
      toast("Connected stack links saved.");
    });
    stackClear?.addEventListener("click", () => {
      try { localStorage.removeItem(STACK_LINKS_KEY); } catch {}
      if (farmInput) farmInput.value = "";
      if (libInput) libInput.value = "";
      if (stackStatus) {
        stackStatus.textContent = "Connected stack links cleared.";
        stackStatus.classList.remove("is-error");
      }
      try { onStackLinksChanged?.(); } catch {}
    });
    const skin = $("#settings-board-skin");
    skin.value = $("#app").dataset.boardSkin || "standard";
    skin.onchange = () => applyBoardSkin(skin.value, true);
    const tzFilter = $("#settings-tz-filter");
    const tzSelect = $("#settings-tz-select");
    const tzPreview = $("#settings-tz-preview");
    const updateTzPreview = () => {
      if (!tzPreview || !tzSelect) return;
      const tz = tzSelect.value || getDisplayTimezone();
      tzPreview.textContent = `Current time in ${tz}: ${formatPractitionerTimestamp(new Date().toISOString(), tz)} (canonical UTC is preserved inside manifests & JSONL).`;
    };
    if (tzFilter && tzSelect) {
      tzFilter.oninput = () => {
        const cur = tzSelect.value || getDisplayTimezone();
        tzSelect.innerHTML = renderTimezoneOptionsHtml(cur, tzFilter.value);
        if (!tzSelect.value && tzSelect.options.length > 0) {
          tzSelect.selectedIndex = 0;
        }
        updateTzPreview();
      };
      tzSelect.onchange = () => {
        const saved = setDisplayTimezone(tzSelect.value);
        tzSelect.value = saved;
        updateTzPreview();
        renderCanvas();
        toast(`Timezone set to ${saved}.`);
      };
      updateTzPreview();
    }
    $("#settings-stage-review").onclick = (event) => {
      const guide = $("#settings-stage-guide");
      guide.hidden = !guide.hidden;
      event.currentTarget.setAttribute("aria-expanded", String(!guide.hidden));
    };
    $("#settings-runtime-check").onclick = async () => {
      const result = $("#settings-runtime-result");
      result.textContent = "Checking this Canvas process…";
      try {
        const pre = await api("runtime-preflight");
        if (!result.isConnected) return;
        cfg.runtime_preflight = pre;
        showStartupRuntimeReview(pre);
        showVersionComparison(pre);
      } catch (err) { if (result.isConnected) result.textContent = err.message; }
    };
    $("#settings-phones").onclick = () => {
      dlg.close();
      $("#device-pill").click();
    };
    $("#settings-doctor").onclick = async () => {
      const dst = $("#settings-doctor-results");
      dst.textContent = "Checking local tools…";
      try {
        const report = await api("doctor");
        if (!dst.isConnected) return;
        dst.innerHTML = workstationReport(report);
      } catch (error) { if (dst.isConnected) dst.textContent = error.message; }
    };
    if ($("#settings-normal-open")) {
      const fields = $("#settings-normal-fields");
      const dst = $("#settings-normal-result");
      let generation = 0;
      fields.addEventListener("input", event => {
        ++generation;
        clearEvidenceField(fields, event.target);
        dst.textContent = "";
      });
      $("#settings-normal-open").onclick = event => {
        fields.hidden = !fields.hidden;
        event.currentTarget.setAttribute("aria-expanded", String(!fields.hidden));
      };
      const reviewSetup = async generate => {
        const request = ++generation;
        const errors = new Map();
        clearEvidenceErrors(fields);
        try {
          const roles = [], supplied = [];
          const evidence = {}, baselines = {};
          const approve_lifecycle = $("#settings-normal-approve").checked;
          if (generate && !approve_lifecycle) errors.set("settings-normal-approve",
            "Confirm the standard lifecycle for these roles before downloading launch inputs.");
          for (const i of [1,2]) {
            const device_id = $("#normal-phone-" + i).value;
            const file = $("#normal-proof-" + i).files[0];
            const retained_sha256 = $("#normal-sha-" + i).value.trim().toLowerCase();
            const before = $("#normal-before-" + i).files[0];
            if (!device_id && !file && !retained_sha256 && !(generate && before)) continue;
            if (!device_id || roles.some(r => r.device_id === device_id))
              errors.set("normal-phone-" + i, "Choose a different registered test phone for this role.");
            roles.push({device_id, label:$("#normal-role-" + i).value});
            supplied.push({device_id, file, retained_sha256, before});
            if (generate || file || retained_sha256) {
              const missing = fileIssue(file, "the retained setup observation JSON", 64);
              if (missing) errors.set("normal-proof-" + i, missing);
              if (!SHA256.test(retained_sha256)) errors.set("normal-sha-" + i, RETAINED_DIGEST);
            }
            if (generate) {
              const missing = fileIssue(before, "the original matching before-state JSON", 16);
              if (missing) errors.set("normal-before-" + i, missing);
            }
          }
          if (!roles.length) errors.set("normal-phone-1", "Choose a registered test phone.");
          if (errors.size) {
            dst.textContent = roles.length ? "Complete the marked fields." : "Choose at least one registered test phone first.";
            showEvidenceErrors(fields, errors);
            return;
          }
          for (const {device_id, file, retained_sha256, before} of supplied) {
            if (file) evidence[device_id] = {record:await encodeEvidence(file), retained_sha256};
            if (generate) baselines[device_id] = await encodeEvidence(before);
          }
          if (request !== generation || !dst.isConnected) return;
          dst.textContent = "Checking the selected roles…";
          const report = await api(generate ? "scenarios/generate-normal-profile" : "scenarios/review-normal-setup",
            generate ? {roles,evidence,baselines,approve_lifecycle} : {roles,evidence});
          if (request !== generation || !dst.isConnected) return;
          if (generate) {
            if (report?.run_authorized !== false || typeof report.launch_zip !== "string")
              throw new Error("No reviewed launch profile was produced.");
            const bytes = Uint8Array.from(atob(report.launch_zip), ch => ch.charCodeAt(0));
            const url = URL.createObjectURL(new Blob([bytes], {type:"application/zip"}));
            const link = document.createElement("a");
            link.href = url; link.download = "Canvas-reviewed-Normal-launch-inputs.zip";
            document.body.append(link); link.click(); link.remove();
            setTimeout(() => URL.revokeObjectURL(url), 30_000);
            dst.textContent = `Launch inputs downloaded. Retain this ZIP SHA-256 for staging: ${report.archive_sha256}. No run was approved.`;
            return;
          }
          const stateLine = report.state === "submitted_records_match"
            ? "Supplied records match. Independent review is still required."
            : "Setup is not ready.";
          dst.textContent = [stateLine, ...(report.requirements || []),
            ...report.roles.flatMap(r => r.requirements.length ? [r.role + ": " + r.requirements.join(" ")] : [])].join(" ");
        } catch (err) { if (request === generation && dst.isConnected) dst.textContent = err.message; }
      };
      $("#settings-normal-check").onclick = () => reviewSetup(false);
      $("#settings-normal-generate").onclick = () => reviewSetup(true);
    }
    if ($("#settings-clear-direct-hold-btn")) {
      $("#settings-clear-direct-hold-btn").onclick = async () => {
        const btn = $("#settings-clear-direct-hold-btn");
        const did = $("#settings-direct-hold-device")?.value || "";
        const out = $("#settings-direct-hold-result");
        if (!did) {
          if (out) out.textContent = "Choose a registered physical phone first.";
          return;
        }
        btn.disabled = true;
        try {
          await api(`devices/${encodeURIComponent(did)}/clear-direct-hold`, {
            confirm: true,
            reason: "Operator confirmed phone state in Settings",
          });
          if (out) out.textContent = "Quick Run hold cleared.";
          toast("Quick Run hold cleared.");
          state.lastValidation = null;
          void validateCurrentScenario(true);
        } catch (err) {
          if (out) out.textContent = err.message || "Could not clear Quick Run hold.";
          toast(err.message || "Could not clear Quick Run hold.", true);
        } finally {
          if (btn.isConnected) btn.disabled = false;
        }
      };
    }
    if ($("#settings-cleanup-open")) {
      $("#settings-cleanup-open").onclick = (event) => {
        const fields = $("#settings-cleanup-fields");
        fields.hidden = !fields.hidden;
        event.currentTarget.setAttribute("aria-expanded", String(!fields.hidden));
      };
      bindCleanupEvidence();
    }
    if (cfg.runtime_preflight) showVersionComparison(cfg.runtime_preflight);
    settingsDock = mountSettingsDock(dlg);
    showAuxModal(dlg);
    if (activeTab !== "general") {
      activateTab(activeTab, true);
    } else {
      settingsDock.focus();
    }
  }

  async function reviewPlannedBindings(back) {
    closePopovers();
    const snapshot = scenarioDirtyFingerprint();
    const dlg = $("#aux-dialog");
    $("#aux-dialog-title").textContent = "Planned phone bindings";
    $("#aux-dialog-body").innerHTML = '<p id="binding-review-result" role="status">Reading this plan…</p>' +
      '<div class="ic-dialog-actions"><button type="button" id="binding-review-back" class="ic-pill">Back to Run review</button></div>';
    const result = $("#binding-review-result");
    $("#binding-review-back").onclick = () => {
      if (snapshot === scenarioDirtyFingerprint()) back();
      else { dlg.close(); toast("The plan changed. Check the current draft again."); }
    };
    showAuxModal(dlg);
    $("#binding-review-back").focus();
    try {
      const report = await api("scenarios/preview-bindings", state.scenario);
      if (!result.isConnected || !dlg.open) return;
      if (snapshot !== scenarioDirtyFingerprint()) { result.textContent = "The plan changed. Open the review again."; return; }
      const kind = {synthetic:"Demo fixture",physical:"Physical handset",emulator:"Emulator",unknown:"Device type not established"};
      const kinds = report.recorded_device_kinds || [];
      const channel = kinds.length > 1 ? "Mixed recorded device types" : kinds.length ? (kind[kinds[0]] || kind.unknown) : "No phone assigned";
      const phone = entry => {
        if (!entry) return "Unassigned";
        const known = state.devices.find(item => item.id === entry.id);
        const record = known || {id:entry.id, alias:entry.label || "Test phone", transport:entry.transport};
        return `${phoneDisplayName(record, state.devices)} (${kind[entry.origin] || kind.unknown})`;
      };
      const version = row => {
        const status = row.compatibility?.status;
        const limits = status === "platform_mismatch" ? "App and phone platforms differ." :
          status === "action_not_declared" ? "Action not listed in the catalogue." : "";
        const finding = row.app_version;
        const scope = finding?.provider_scope
          ? (finding.outside_provider_scope ? "Provider scope differs. " : "") + finding.provider_scope : "";
        return appVersionFindingHtml(finding) + [limits, scope].filter(Boolean).map(text => `<small>${esc(text)}</small>`).join("<br>");
      };
      const rows = (report.steps || []).map(row => `<tr><th scope="row">${esc(row.label)}</th><td>${esc(row.app)}</td>
        <td>${version(row)}</td><td>${esc(phone(row.phone))}</td><td>${row.peer ? esc(phone(row.peer)) : "—"}${row.recipient === "saved_contact_match" ? " · saved contact matches" : ""}</td></tr>`).join("");
      result.textContent = channel + ". " + report.scope;
      result.insertAdjacentHTML("afterend", `<p>${esc(report.channel_issue || "")}</p><p class="ic-muted">Shows saved app versions from the last device scan.</p>
        ${rows ? `<table class="ic-runtime-table"><caption>Planned actions and assigned phones</caption><thead><tr><th scope="col">Action</th><th scope="col">App</th><th scope="col">App version on file</th><th scope="col">On this phone</th><th scope="col">Other phone</th></tr></thead><tbody>${rows}</tbody></table>` : "<p>Add an action to review its assignments.</p>"}
        ${report.total_steps > 32 ? "<p>Only the first 32 planned actions are shown.</p>" : ""}`);
    } catch (err) { if (result.isConnected) result.textContent = err.message; }
  }

  const { showValidationDialog, openTestDevicePledge } = createReadinessPanel({ $, esc, state, api, validateCurrentScenario, reviewPlannedBindings });

  function openRegisterDeviceModal(assignNodeId = "") {
    $("#aux-dialog-title").textContent = "Add offline phone";
    $("#aux-dialog-body").innerHTML = `
      <p class="ic-muted">Add a target phone record so multi-device plans can be built offline before connecting.</p>
      <div class="ic-field"><label for="reg-dev-platform">Platform</label>
        <select id="reg-dev-platform">
          <option value="android" selected>Android</option>
          <option value="ios">iOS</option>
        </select>
      </div>
      <div class="ic-field"><label for="reg-dev-alias">Phone label / alias *</label><input id="reg-dev-alias" type="text" placeholder="e.g. Moto G32 (Bench A)"></div>
      <div class="ic-field"><label id="reg-dev-serial-label" for="reg-dev-serial">ADB serial number *</label><input id="reg-dev-serial" type="text" placeholder="e.g. ZY22G00001"></div>
      <div class="ic-field"><label for="reg-dev-model">Model</label><input id="reg-dev-model" type="text" placeholder="e.g. Moto G32"></div>
      <div class="ic-dialog-actions">
        <button type="button" id="reg-dev-save-btn" data-assign-node="${esc(assignNodeId)}" class="ic-pill ic-pill-run">Add phone</button>
      </div>
    `;
    const platSel = $("#reg-dev-platform");
    const serialLbl = $("#reg-dev-serial-label");
    const serialInp = $("#reg-dev-serial");
    const modelInp = $("#reg-dev-model");
    const aliasInp = $("#reg-dev-alias");
    platSel?.addEventListener("change", () => {
      const isIos = platSel.value === "ios";
      if (serialLbl) serialLbl.textContent = isIos ? "iOS UDID *" : "ADB serial number *";
      if (serialInp) serialInp.placeholder = isIos ? "e.g. 00008110-001234567890001E" : "e.g. ZY22G00001";
      if (modelInp) modelInp.placeholder = isIos ? "e.g. iPhone 14" : "e.g. Moto G32";
      if (aliasInp) aliasInp.placeholder = isIos ? "e.g. iPhone 14 (Bench B)" : "e.g. Moto G32 (Bench A)";
    });
    showAuxModal();
  }

  async function applyFix(fix) {
    if (!fix) return;
    if ($("#aux-dialog").open && !["register_device", "manage_apps", "repair_commission"].includes(fix.kind)) {
      $("#aux-dialog").close();
    }
    if (fix.kind === "insert_suggestion" && fix.suggestion) {
      insertSuggestedIntermediate(fix.suggestion);
    } else if (fix.kind === "configure_node" && fix.node_id) {
      await openNodeConfig(fix.node_id, { focusField: fix.field || "" });
    } else if (fix.kind === "assign_device" && fix.node_id) {
      const targetNode = state.scenario.nodes.find((n) => n.id === fix.node_id);
      if (targetNode?.kind === "blueprint") {
        await openNodeConfig(fix.node_id, { focusField: fix.field || "" });
        return;
      }
      const el = $(`[data-quick-device="${CSS.escape(fix.node_id)}"]`);
      if (state.devices.length && el) {
        openQuickDevicePicker(fix.node_id, el);
      } else {
        openRegisterDeviceModal(fix.node_id);
      }
    } else if (fix.kind === "register_device") {
      openRegisterDeviceModal(fix.node_id || "");
    } else if (fix.kind === "ios_host_guidance") {
      const dlg = $("#aux-dialog");
      $("#aux-dialog-title").textContent = "iOS requires a macOS host";
      $("#aux-dialog-body").innerHTML = `
        <p>iOS actions can be planned and exported on Windows; live iOS runs require a macOS host with Xcode and Appium XCUITest.</p>
        <div class="ic-dialog-actions">
          <button type="button" id="ios-guide-close" class="ic-pill">Close</button>
          <button type="button" id="ios-guide-export" class="ic-pill ic-pill-run">Export portable plan (.json)</button>
        </div>`;
      $("#ios-guide-close").onclick = () => dlg.close();
      $("#ios-guide-export").onclick = () => {
        dlg.close();
        ($("#export-portable-btn") || $("#export-json-btn"))?.click();
      };
      showAuxModal(dlg);
    } else if (fix.kind === "authorize_writes") {
      snapshotHistory();
      state.scenario.defaults = { ...(state.scenario.defaults || {}), writes_authorized: true };
      renderCanvas();
      await validateCurrentScenario(true);
      toast("Allowed actions that send messages or change app data for this scenario.");
    } else if (fix.kind === "edit_profile") {
      await openDefaultsModal(fix.device_id, fix.app_id);
    } else if (fix.kind === "discover_devices") {
      $("#discover-btn")?.click();
    } else if (fix.kind === "manage_apps") {
      await openIntegrationsModal(fix.device_id || state.defaultDeviceId, fix.app_id || "", "discover");
    } else if (fix.kind === "repair_commission") {
      await openIntegrationsModal(fix.device_id || state.defaultDeviceId, fix.app_id || "", "regression");
    } else if (fix.kind === "recheck_appium") {
      try {
        const st = await api("appium");
        toast(st.ready ? "Appium UiAutomator2 server is ready." : "Appium server is not reachable yet.", !st.ready);
        await validateCurrentScenario(true);
      } catch (err) { toast(err.message, true); }
    } else if (fix.kind === "arrange_canvas") {
      autoArrange();
    } else if (fix.kind === "select_node" && fix.node_id) {
      state.selectedNodes = new Set([fix.node_id]);
      renderCanvas();
      await refreshNextCompat();
    } else if (fix.kind === "focus_inventory") {
      $("#inv-search")?.focus();
    }
  }

  async function refreshBootstrapCatalog() {
    const config = await api("bootstrap");
    await loadAppIconRegistry();
    installCatalog(config);
    renderDeviceControl();
    renderInventory();
    renderCanvas();
    scheduleValidation(20);
  }

  async function openIntegrationsModal(deviceId = "", appId = "", tab = "discover") {
    const did = deviceId || state.defaultDeviceId || state.devices[0]?.id || "";
    const dialog = $("#aux-dialog");
    const body = $("#aux-dialog-body");
    $("#aux-dialog-title").textContent = "Applications and integrations";
    body.innerHTML = '<p class="ic-muted" id="int-loading" role="status">Loading saved application records…</p>';
    const pending = $("#int-loading");
    showAuxModal(dialog);

    let disc;
    let loadError = "";
    try {
      disc = await api(`integrations${did ? `?device_id=${encodeURIComponent(did)}` : ""}`);
    } catch {
      loadError = "Could not load saved app records. Close and reopen Phone apps to try again.";
    }
    if (!pending.isConnected || !dialog.open) return;

    // The service can fall back to the first phone when a requested ID is no longer present.
    // Never show those packages as the requested phone's inventory.
    const exactInventory = Boolean(did && disc?.device?.id === did &&
      Array.isArray(disc.supported) && Array.isArray(disc.unsupported));
    if (did && !exactInventory && !loadError) loadError = "No saved inventory could be confirmed for the selected phone.";
    const devOpts = state.devices.length
      ? state.devices.map((d) => `<option value="${esc(d.id)}"${d.id === did ? " selected" : ""}>${esc(phoneDisplayName(d, state.devices))} (${esc(d.state)})</option>`).join("")
      : `<option value="">No registered devices</option>`;
    const targetApp = appId && state.apps[appId] ? appId : (state.selectedAppId || state.appIds[0] || "");
    const appOpts = state.appIds.map((aid) => {
      const app = state.apps[aid];
      const origin = ["Native", "Custom"].includes(app.integration_class) ? ` · ${app.integration_class}` : "";
      return `<option value="${esc(aid)}"${aid === targetApp ? " selected" : ""}>${esc(app.name)} (${esc(app.version)})${origin}</option>`;
    }).join("");

    const nativeOnly = Boolean(state.config.native_distribution?.revision);
    const scopeNote = nativeOnly
      ? '<p class="ic-capability-note"><strong>Native-only profile.</strong> Contains pinned official NFI PUMA integrations. Custom imports require a separate research workspace. Native integrations are protected from removal.</p>'
      : '<p class="ic-capability-note"><strong>Research profile.</strong> Custom integrations are attributed separately. Native integrations are protected from removal.</p>';

    const otherPackages = exactInventory ? disc.unsupported : [];
    const renderDiscover = () => {
      const { assigned, used } = plannedPhoneApps(state.scenario, did);
      const focused = appId || state.selectedAppId;
      const rank = id => assigned.has(id) ? 0 : used.has(id) ? 1 : id === focused ? 2 : 3;
      const installed = exactInventory ? [...disc.supported].sort((a, b) =>
        rank(a.app_id) - rank(b.app_id) || String(a.name || a.package).localeCompare(String(b.name || b.package))) : [];
      const rows = installed.map(s => {
        const name = s.name || s.package;
        const observed = versionOnFile(s.installed_version);
        const pin = versionOnFile(s.pinned_version);
        const comparison = !observed || !pin ? "App version not established" :
          observed === pin ? "App version matches pin" : "App version differs from pin";
        const context = assigned.has(s.app_id) ? "Assigned to this phone in the plan" :
          used.has(s.app_id) ? "In the plan, not assigned to this phone" : "";
        return `<div class="ic-issue-row ic-phone-app-row" data-installed-app="${esc(s.app_id)}">
          <div class="ic-with-logo">${appLogo(s.app_id, 16)}
            <span><strong>${esc(name)}</strong>${context ? `<small>${esc(context)}</small>` : ""}
            <small>Recorded version: ${esc(observed || "Not recorded")} · PUMA pin: ${esc(pin || "Not recorded")}</small></span>
          </div><span class="ic-badge-pill">${esc(comparison)}</span>
        </div>`;
      }).join("");
      const empty = loadError || (!did ? "Choose a registered phone to inspect its saved apps." :
        otherPackages.length ? "None of the saved apps has a listed PUMA integration." : "No package entries are on file for this phone.");
      return `
        <div class="ic-field"><label for="int-dev-select">Inspect phone packages</label><select id="int-dev-select">${devOpts}</select></div>
        <section class="ic-layer-card" aria-labelledby="int-installed-head">
          <h3 class="ic-layer-head" id="int-installed-head">Installed apps with a PUMA integration (${installed.length})</h3>
          <p class="ic-muted">From the saved package list. Listing an app or matching its pin does not qualify it to run on this phone.</p>
          ${rows || `<p class="ic-muted" role="status">${esc(empty)}</p>`}
        </section>
        ${scopeNote}
        ${otherPackages.length ? `<section class="ic-layer-card" aria-label="Other installed packages">
          <button type="button" id="int-other-toggle" class="ic-btn-xs" aria-expanded="false" aria-controls="int-other-packages">Show other packages (${otherPackages.length})</button>
          <div id="int-other-packages" class="ic-phone-app-disclosure" hidden>
            <p class="ic-muted">These saved packages have no listed integration in this catalogue.</p>
            <div class="ic-field"><label for="int-other-search">Search other packages</label>
              <input id="int-other-search" type="search" placeholder="App name or package ID"></div>
            <p id="int-other-count" class="ic-muted" role="status"></p>
            <div id="int-other-results"></div>
            <button type="button" id="int-other-more" class="ic-btn-xs" hidden>Show more packages</button>
          </div></section>` : ""}
        <div id="int-scaffold-out"></div>
      `;
    };

    function bindOtherPackages() {
      const panel = $("#int-other-packages");
      if (!panel) return;
      const toggle = $("#int-other-toggle");
      const search = $("#int-other-search");
      const more = $("#int-other-more");
      const count = $("#int-other-count");
      const results = $("#int-other-results");
      const pageSize = 40;
      let limit = pageSize;
      const render = () => {
        const query = search.value.trim().toLocaleLowerCase();
        const matching = otherPackages.filter(row =>
          `${row.name || ""} ${row.package || ""}`.toLocaleLowerCase().includes(query));
        const visible = matching.slice(0, limit);
        count.textContent = matching.length ? `Showing ${visible.length} of ${matching.length} packages.` : "No packages match that search.";
        results.innerHTML = visible.map(u => {
          const ver = versionOnFile(u.installed_version);
          const name = u.name || u.package;
          return `<div class="ic-issue-row ic-phone-app-row" data-other-package="${esc(u.package)}">
            <div class="ic-with-logo">${appLogo(u.package, 16)}<span><strong>${esc(name)}</strong>
              <small><code>${esc(u.package)}</code> · Recorded version: ${esc(ver || "Not recorded")}</small></span></div>
            ${nativeOnly ? "" : `<button type="button" class="ic-btn-xs" data-int-scaffold="${esc(u.package)}" data-int-name="${esc(name)}" data-int-ver="${esc(u.installed_version || "")}">Scaffold</button>`}
          </div>`;
        }).join("");
        more.hidden = visible.length >= matching.length;
      };
      toggle.onclick = () => {
        panel.hidden = !panel.hidden;
        toggle.setAttribute("aria-expanded", String(!panel.hidden));
        toggle.textContent = `${panel.hidden ? "Show" : "Hide"} other packages (${otherPackages.length})`;
        if (!panel.hidden) render();
      };
      search.oninput = () => { limit = pageSize; render(); };
      more.onclick = () => {
        limit += pageSize;
        render();
        if (more.hidden) search.focus();
      };
    }

    const renderBundles = () => `
      <div class="ic-layer-card">
        <div class="ic-layer-head"><span>${nativeOnly ? "Export Native integration" : "Export or remove integration"}</span></div>
        ${scopeNote}
        <div class="ic-field"><label class="ic-with-logo"><span data-app-icon-for="int-bundle-app">${appLogo(targetApp, 16)}</span><span>Registered application</span></label><select id="int-bundle-app">${appOpts}</select></div>
        <div class="ic-dialog-actions">
          <button type="button" id="int-export-btn" class="ic-btn-xs">Export JSON bundle</button>
          <button type="button" ${nativeOnly ? "hidden" : ""} id="int-remove-btn" class="ic-btn-xs">Remove</button>
        </div>
      </div>
      <div class="ic-layer-card" ${nativeOnly ? "hidden" : ""}>
        <div class="ic-layer-head"><span>Import approved bundle (.json)</span></div>
        <textarea id="int-import-json" rows="5" placeholder='Paste exported bundle or integration manifest JSON...'></textarea>
        <div class="ic-dialog-actions">
          <button type="button" id="int-import-btn" class="ic-pill ic-pill-run">Import &amp; register</button>
        </div>
      </div>
      ${nativeOnly ? `<div class="ic-layer-card"><div class="ic-layer-head"><span>Custom integration import &amp; removal restricted</span></div><p class="ic-muted" style="margin:6px 0 0;">This Native-only profile runs pinned NFI PUMA integrations exclusively. Importing third-party bundles or removing Native integrations is disabled here.</p></div>` : ""}
    `;

    const renderRegression = () => {
      const selApp = state.apps[targetApp] || state.apps[state.appIds[0]];
      const actOpts = (selApp?.actions || []).map((a) => `<option value="${esc(a.id)}">${esc(a.label)}</option>`).join("");
      return `
        <div class="ic-layer-card">
          <div class="ic-layer-head"><span>Version alignment &amp; physical compatibility tests</span></div>
          <div class="ic-field"><label class="ic-with-logo"><span data-app-icon-for="int-reg-app">${appLogo(targetApp, 16)}</span><span>Application</span></label><select id="int-reg-app">${appOpts}</select></div>
          <div class="ic-field"><label>Device</label><select id="int-reg-dev">${devOpts}</select></div>
          <div class="ic-field"><label>Physical test scope</label>
            <select id="int-test-scope">
              <option value="scenario">Actions used in current scenario</option>
              <option value="single">Single action</option>
              <option value="all_eligible">All eligible actions (safe read-only unless allowed)</option>
            </select>
          </div>
          <div class="ic-field" id="int-test-action-wrap" hidden><label>Target action</label><select id="int-test-action">${actOpts}</select></div>
          <label class="ic-field-inline"><input id="int-allow-drift" type="checkbox"> Allow exploratory testing on drifted build (retains pin)</label>
          <label class="ic-field-inline"><input id="int-confirm-artefacts" type="checkbox"> Allow device state changes, test artefacts, and outbound writes</label>
          <div class="ic-dialog-actions">
            <button type="button" id="int-run-reg-btn" class="ic-btn-xs">Check contract &amp; drift</button>
            <button type="button" id="int-run-compat-btn" class="ic-pill ic-pill-run">Run compatibility test</button>
            <button type="button" id="int-commission-btn" class="ic-btn-xs">Generate repair commission</button>
          </div>
        </div>
        <div id="int-reg-out"></div>
      `;
    };

    $("#aux-dialog-body").innerHTML = `
      <div class="ic-tab-row">
        <button type="button" class="ic-btn-xs ic-tab-btn" data-int-tab="discover" aria-pressed="${tab === "discover"}">Phone apps</button>
        <button type="button" class="ic-btn-xs ic-tab-btn" data-int-tab="import" aria-pressed="${tab === "import"}">Import / Export</button>
        <button type="button" class="ic-btn-xs ic-tab-btn" data-int-tab="upstream" aria-pressed="false">Upstream updates</button>
        <button type="button" class="ic-btn-xs ic-tab-btn" data-int-tab="regression" aria-pressed="${tab === "regression"}">Version and regression</button>
      </div>
      <div data-int-panel="discover"${tab === "discover" ? "" : " hidden"}>${renderDiscover()}</div>
      <div data-int-panel="import"${tab === "import" ? "" : " hidden"}>${renderBundles()}</div>
      <section data-int-panel="upstream" hidden><p class="ic-muted">Loading update status…</p></section>
      <div data-int-panel="regression"${tab === "regression" ? "" : " hidden"}>${renderRegression()}</div>
    `;
    bindOtherPackages();
  }

  return { openQuickGuide, showStartupRuntimeReview, restoreBoardSkin, openAboutModal, openHistoricalCleanup,
    showValidationDialog, openTestDevicePledge, openRegisterDeviceModal, applyFix, refreshBootstrapCatalog, openIntegrationsModal };
}

export function setWorkbenchReady(ready, failure = "") {
  const app = document.getElementById("app"), notice = document.getElementById("startup-status");
  app.inert = !ready;
  app.setAttribute("aria-busy", ready || failure ? "false" : "true");
  notice.hidden = ready;
  if (failure) {
    document.getElementById("startup-message").textContent = "Canvas could not open the workspace. " + failure;
    notice.querySelector("a").hidden = false;
  }
}
