import {phoneChoices,readChoice,setNodeChoice} from "/modules/phone-roles.js";
import { blueprintActionCount, esc, phoneDisplayName } from "/modules/text.js";
import { appLogo } from "/icons.js";

// Lightweight module-level account cache shared across blueprint node card renders.
const _bpAccountsCache = { accounts: null, promise: null, fetchedAt: 0 };

async function ensureBpAccountsLoaded(api, force = false) {
  if (!force && Array.isArray(_bpAccountsCache.accounts)) return _bpAccountsCache.accounts;
  if (!force && _bpAccountsCache.promise) return _bpAccountsCache.promise;
  _bpAccountsCache.promise = (async () => {
    try {
      const list = await api("accounts");
      _bpAccountsCache.accounts = Array.isArray(list) ? list : [];
      _bpAccountsCache.fetchedAt = Date.now();
      return _bpAccountsCache.accounts;
    } catch {
      return Array.isArray(_bpAccountsCache.accounts) ? _bpAccountsCache.accounts : [];
    } finally {
      _bpAccountsCache.promise = null;
    }
  })();
  return _bpAccountsCache.promise;
}

function isSyntheticDevice(d) {
  return Boolean(d?.is_synthetic || d?.device_origin === "synthetic" || d?.transport === "Simulated fixture");
}

function bpStepAppPackages(snap, apps) {
  const pkgs = new Set();
  for (const st of snap?.steps || []) {
    const pkg = apps?.[st.app_id]?.package;
    if (pkg) pkgs.add(String(pkg));
  }
  return pkgs;
}

function findUnconfirmedBpAccounts(accounts, roleBindings, snap, apps) {
  if (!Array.isArray(accounts) || !accounts.length) return [];
  const boundIds = new Set(Object.values(roleBindings || {}).filter(Boolean));
  if (!boundIds.size) return [];
  const stepPkgs = bpStepAppPackages(snap, apps);
  const seen = new Set();
  const out = [];
  for (const a of accounts) {
    if (!a?.id || seen.has(a.id)) continue;
    if (!boundIds.has(a.device_id)) continue;
    if (stepPkgs.size > 0 && (!a.app_package || !stepPkgs.has(String(a.app_package)))) continue;
    const stLow = String(a.status || "").trim().toLowerCase();
    if (stLow === "retired" || stLow === "locked" || stLow === "disabled" || stLow === "inactive") continue;
    if (stLow !== "login_confirmed") {
      seen.add(a.id);
      out.push(a);
    }
  }
  return out;
}

function isContactOrRecipientParam(p, recipientFields) {
  const name = String(p?.name || "");
  if (/(contact|recipient)/i.test(name)) return true;
  if (recipientFields?.has(name)) return true;
  for (const b of p?.bindings || []) {
    const fld = String(b?.field || "");
    if (/(conversation|recipient)/i.test(fld) || recipientFields?.has(fld)) return true;
  }
  return false;
}

function matchRolesToPhones(roles, devices, accounts) {
  const all = Array.isArray(devices) ? devices : [];
  const onlinePhysical = all.filter((d) => d?.state === "device" && !isSyntheticDevice(d));
  const fallbackPool = all.filter((d) => !isSyntheticDevice(d));
  const pool = onlinePhysical.length ? onlinePhysical : (fallbackPool.length ? fallbackPool : all);
  if (!pool.length || !roles.length) return {};

  const acctsByDev = new Map();
  for (const a of Array.isArray(accounts) ? accounts : []) {
    if (!a?.device_id || !a.display_name) continue;
    if (!acctsByDev.has(a.device_id)) acctsByDev.set(a.device_id, []);
    acctsByDev.get(a.device_id).push(String(a.display_name));
  }

  const devLabels = (d) => [
    d?.alias,
    d?.persona_name,
    d?.persona?.name,
    ...(acctsByDev.get(d?.id) || []),
  ].map((s) => String(s || "").trim().toLowerCase()).filter((s) => s.length >= 2);

  const roleTokens = (r) => [r?.id, r?.label]
    .map((s) => String(s || "").trim().toLowerCase())
    .filter((s) => s.length >= 2);

  const used = new Set();
  const bindings = {};
  for (const r of roles) {
    const tokens = roleTokens(r);
    let match = null;
    if (tokens.length) {
      match = pool.find((d) => {
        if (used.has(d.id)) return false;
        const labels = devLabels(d);
        return tokens.some((tok) => labels.some((lbl) => lbl.includes(tok) || tok.includes(lbl)));
      }) || null;
    }
    if (match) {
      bindings[r.id] = match.id;
      used.add(match.id);
    }
  }
  for (const r of roles) {
    if (bindings[r.id]) continue;
    const nextFree = pool.find((d) => !used.has(d.id));
    if (nextFree) {
      bindings[r.id] = nextFree.id;
      used.add(nextFree.id);
    } else if (pool.length) {
      bindings[r.id] = pool[0].id;
    }
  }
  return bindings;
}

export function createNodeEditor({
  $, $$, state, api, IDENTITY_SESSION_FIELDS, RECIPIENT_FIELDS, actionOrigin, autosizeTokenInput,
  captureNodeCardCleanSnapshot, closeNodeCard, closePopovers, deleteSelected, describeFieldSource,
  deviceById, formatMagicVarInfo, openManualActivity, inventoryAppName, isNodeCardDirty, openDefaultsModal,
  openExportBlueprintModal, originBadge, positionInspectorPopover, renderCanvas, requestCloseNodeCard,
  revealEditedNode, scheduleValidation, syncMagicVarDisplay, syncNodeCardDirtyIndicator
}) {
  function showAuxDialog() {
    const dlg = $("#aux-dialog");
    if (!dlg) return null;
    dlg.classList.remove("ic-dialog-wide-exec", "ic-dialog-wide-runs");
    if (!dlg.open) dlg.showModal();
    return dlg;
  }

  function getBlueprintParamMeta(p, snap) {
    const pm = p?.presentation || {};
    let choices = (Array.isArray(p?.choices) && p.choices.length ? p.choices : (Array.isArray(pm.choices) ? pm.choices : [])) || [];
    let minimum = p?.minimum;
    let maximum = p?.maximum;
    const steps = snap?.steps || [];
    if ((!choices.length || minimum === undefined || maximum === undefined) && Array.isArray(p?.bindings)) {
      for (const b of p.bindings) {
        const st = steps.find((s) => s.id === b.step_id);
        if (!st) continue;
        const act = state.apps[st.app_id]?.actions?.find((a) => a.id === st.action_id);
        const fld = act?.fields?.find((f) => f.name === b.field);
        if (!fld) continue;
        if (!choices.length) {
          choices = (Array.isArray(fld.choices) && fld.choices.length ? fld.choices : fld.presentation?.choices) || [];
        }
        if (minimum === undefined && fld.minimum !== undefined) minimum = fld.minimum;
        if (maximum === undefined && fld.maximum !== undefined) maximum = fld.maximum;
      }
    }
    return { choices, minimum, maximum };
  }

  const SENSITIVE_PARAM_RE = /(password|passcode|cookie|secret|token|credential|auth|(^|_)pin($|_)|(^|_)key($|_))/i;
  const APP_PACKAGE_FIELDS = new Set(["package", "app_package", "package_name", "target_package", "bundle_id", "app_id_package"]);

  function hasValue(val) {
    return val !== "" && val !== null && val !== undefined;
  }

  function rawInputValue(obj, key) {
    if (!obj || !Object.prototype.hasOwnProperty.call(obj, key)) return "";
    const v = obj[key];
    if (v === null) return "null";
    if (v === undefined) return "";
    return String(v);
  }

  function rawDefaultValue(val) {
    if (val === undefined || val === null) return "";
    const s = String(val);
    if (s === "" || s === "None") return "";
    return s.replace(/^['"]|['"]$/g, "");
  }

  function isNullableField(fieldDef) {
    return Boolean(fieldDef?.nullable || fieldDef?.presentation?.nullable || fieldDef?.default === "None");
  }

  function isWaypointField(fieldDef) {
    return fieldDef?.json_schema_kind === "waypoints";
  }

  function isGpxFileField(fieldDef) {
    return fieldDef?.format === "gpx_file" || fieldDef?.presentation?.picker?.type === "gpx_file";
  }

  function isDatetimeField(fieldDef) {
    return fieldDef?.format === "datetime";
  }

  function formatSliderValue(raw) {
    const num = Number(raw);
    if (!Number.isFinite(num)) return "";
    const s = String(num);
    return s.includes(".") ? s : `${s}.0`;
  }

  function isOptionalFieldSet(fieldDef, rawStr) {
    if (!hasValue(rawStr)) return false;
    const pm = fieldDef?.presentation || {};
    const defDisp = pm.default_display !== undefined && pm.default_display !== null ? String(pm.default_display) : "";
    const cleanDef = rawDefaultValue(fieldDef?.default);
    const isBool = fieldDef?.kind === "boolean";
    const norm = (s) => (isBool ? String(s).trim().toLowerCase() : String(s).trim());
    const cur = norm(rawStr);
    const defCand = norm(defDisp || cleanDef);
    if ((fieldDef?.kind === "number" || fieldDef?.kind === "integer") && cur !== "null" && defCand !== "" && defCand !== "null") {
      const curNum = Number(cur);
      const defNum = Number(defCand);
      if (Number.isFinite(curNum) && Number.isFinite(defNum)) return curNum !== defNum;
    }
    if (defCand !== "" && cur === defCand) return false;
    return true;
  }

  function isAppPackageField(fieldName, fieldDef = null) {
    const name = String(fieldName || "").trim();
    if (!name) return false;
    if (APP_PACKAGE_FIELDS.has(name) || /^app_package$|^package(_name)?$|^bundle_id$/i.test(name)) return true;
    return fieldDef?.presentation?.picker?.type === "package";
  }

  function collectAppPackageChoices() {
    const byPkg = new Map();
    const addEntry = (rawPkg, rawName = "") => {
      const pkg = String(rawPkg || "").trim();
      if (!pkg) return;
      const name = String(rawName || "").trim();
      const existing = byPkg.get(pkg);
      if (!existing || (!existing.name && name && name !== pkg)) {
        byPkg.set(pkg, { pkg, name: name && name !== pkg ? name : (existing?.name || "") });
      }
    };
    for (const aid of state.appIds || []) {
      const app = state.apps?.[aid];
      if (!app?.package) continue;
      addEntry(app.package, inventoryAppName(app));
    }
    for (const dev of state.devices || []) {
      if (dev?.state !== "device") continue;
      const pkgs = Array.isArray(dev.packages) ? dev.packages : (Array.isArray(dev.installed_packages) ? dev.installed_packages : []);
      for (const item of pkgs) {
        if (typeof item === "string") {
          addEntry(item, "");
        } else if (item && typeof item === "object") {
          addEntry(item.package || item.package_name || item.id, item.friendly_name || item.app_name || item.name || item.label || "");
        }
      }
      if (Array.isArray(dev.applications)) {
        for (const item of dev.applications) {
          if (item && typeof item === "object") {
            addEntry(item.package, item.friendly_name || item.app_name || item.name || "");
          }
        }
      }
    }
    return Array.from(byPkg.values()).sort((a, b) => (a.name || a.pkg).localeCompare(b.name || b.pkg));
  }

  function renderAppPackageDatalistHtml(id = "ic-app-package-suggestions") {
    const choices = collectAppPackageChoices();
    if (!choices.length) return "";
    return `<datalist id="${esc(id)}">${choices.map((c) => {
      const lbl = c.name ? `${c.name} — ${c.pkg}` : c.pkg;
      return `<option value="${esc(c.pkg)}" label="${esc(lbl)}">${esc(lbl)}</option>`;
    }).join("")}</datalist>`;
  }

  function isJsonListField(fieldDef, fieldName, rawVal = "") {
    if (!fieldDef || fieldDef.kind !== "json") return false;
    if (isWaypointField(fieldDef)) return false;
    const name = String(fieldName || "").trim();
    if (name === "recipients" || RECIPIENT_FIELDS.has(name)) return true;
    const typeHint = [
      fieldDef.type,
      fieldDef.json_type,
      fieldDef.value_type,
      fieldDef.annotation,
      fieldDef.raw_type,
      fieldDef.schema?.type,
      fieldDef.presentation?.type,
    ].map((x) => String(x || "")).join(" ");
    if (/\barray\b|\blist\b/i.test(typeHint)) return true;
    if (Array.isArray(fieldDef.default)) return true;
    if (typeof fieldDef.default === "string") {
      const defTrim = fieldDef.default.trim();
      if (defTrim.startsWith("[") && defTrim.endsWith("]")) {
        try {
          const parsed = JSON.parse(defTrim);
          if (Array.isArray(parsed) && parsed.every((x) => typeof x === "string" || typeof x === "number")) return true;
        } catch { /* ignore */ }
      }
    }
    if (Array.isArray(rawVal)) return true;
    if (typeof rawVal === "string") {
      const vTrim = rawVal.trim();
      if (vTrim.startsWith("[") && vTrim.endsWith("]")) {
        try {
          const parsed = JSON.parse(vTrim);
          if (Array.isArray(parsed) && parsed.every((x) => typeof x === "string" || typeof x === "number")) return true;
        } catch { /* ignore */ }
      }
    }
    return false;
  }

  function formatJsonListForDisplay(raw) {
    if (raw === null || raw === undefined || raw === "") return "";
    if (Array.isArray(raw)) {
      return raw.map((x) => String(x ?? "").trim()).filter(Boolean).join(", ");
    }
    const text = String(raw);
    const trimmed = text.trim();
    if (!trimmed) return "";
    if (/^\{\{[a-zA-Z0-9_.-]+\}\}$/.test(trimmed)) return trimmed;
    if (trimmed.startsWith("[") && trimmed.endsWith("]")) {
      try {
        const parsed = JSON.parse(trimmed);
        if (Array.isArray(parsed) && parsed.every((x) => typeof x === "string" || typeof x === "number")) {
          return parsed.map((x) => String(x ?? "").trim()).filter(Boolean).join(", ");
        }
      } catch { /* leave as-is */ }
    }
    return text;
  }

  function renderSuggestionChipsHtml(targetName, suggestions, maxCount = 6) {
    const items = (suggestions || []).filter((s) => s?.value).slice(0, maxCount);
    if (!items.length) return "";
    return `<div class="ic-sc-suggest-chips" style="display:flex;flex-wrap:wrap;gap:4px;margin-top:4px;" aria-label="Saved recipient suggestions">` +
      items.map((s) => {
        const lbl = s.label && s.label !== s.value ? s.label : s.value;
        return `<button type="button" class="ic-btn-xs" data-suggest-chip-target="${esc(targetName)}" data-suggest-chip-val="${esc(s.value)}" title="${esc(s.source_label || s.kind || "Use suggestion")}">${esc(lbl)}</button>`;
      }).join("") +
    `</div>`;
  }

  function _clonePreservedValue(val) {
    if (val === null || typeof val !== "object") return val;
    try {
      return JSON.parse(JSON.stringify(val));
    } catch {
      return val;
    }
  }

  function _formatPreservedParamValue(name, val) {
    if (SENSITIVE_PARAM_RE.test(String(name || ""))) return "[REDACTED]";
    if (typeof val === "string") return val;
    try {
      return JSON.stringify(val);
    } catch {
      return String(val);
    }
  }

  function renderUnavailableParamsHtml(entries) {
    if (!Array.isArray(entries) || !entries.length) return "";
    const rows = entries.map((item) => {
      const token = `${item.bucket}:${item.key}`;
      const shownVal = _formatPreservedParamValue(item.key, item.value);
      const scopeTag = item.bucket === "sess"
        ? `<span class="ic-unavail-scope">Session</span>`
        : (item.bucket === "bp_param" ? `<span class="ic-unavail-scope">Blueprint</span>` : "");
      return `<div class="ic-unavail-row" data-unavail-row="${esc(token)}">` +
        `<div class="ic-unavail-main">` +
          `<div class="ic-unavail-key"><code>${esc(item.key)}</code>${scopeTag}</div>` +
          `<div class="ic-unavail-val" title="${esc(shownVal)}">${esc(shownVal)}</div>` +
        `</div>` +
        `<button type="button" class="ic-btn-xs ic-unavail-rm" data-remove-unavail="${esc(token)}" aria-label="Remove unavailable parameter ${esc(item.key)}">Remove</button>` +
      `</div>`;
    }).join("");
    return `<div class="ic-unavail-params" role="region" aria-label="Unavailable parameters">` +
      `<div class="ic-unavail-head">Unavailable parameters</div>` +
      `<div class="ic-unavail-note">This parameter is not supported by the current action catalogue. Its saved value has been preserved.</div>` +
      `<div class="ic-unavail-list">${rows}</div>` +
    `</div>`;
  }

  function confirmUnavailableParamRemoval(keyName, openerEl = null) {
    return new Promise((resolve) => {
      let dlg = document.getElementById("unavail-param-confirm-dialog");
      if (!dlg) {
        dlg = document.createElement("dialog");
        dlg.id = "unavail-param-confirm-dialog";
        dlg.className = "puma-dialog ic-unavail-confirm-dialog";
        dlg.setAttribute("aria-labelledby", "unavail-param-dlg-title");
        document.body.appendChild(dlg);
      }
      dlg.innerHTML =
        `<div class="puma-dialog-head">` +
          `<h2 id="unavail-param-dlg-title">Remove unavailable parameter?</h2>` +
          `<button type="button" class="puma-dialog-close" data-dlg-cancel aria-label="Close">×</button>` +
        `</div>` +
        `<div class="puma-dialog-body">` +
          `<p style="margin:0 0 8px;">Remove unavailable parameter <code class="puma-mono">${esc(keyName)}</code>?</p>` +
          `<p class="ic-muted" style="margin:0;font-size:12px;">Its preserved value will be permanently deleted when you click Apply.</p>` +
        `</div>` +
        `<div class="puma-dialog-foot">` +
          `<button type="button" class="puma-btn" data-dlg-cancel>Cancel</button>` +
          `<button type="button" class="puma-btn-danger-solid" data-dlg-confirm>Remove parameter</button>` +
        `</div>`;

      let settled = false;
      const finish = (confirmed) => {
        if (settled) return;
        settled = true;
        dlg.removeEventListener("cancel", onCancel);
        if (dlg.open) dlg.close();
        openerEl?.focus?.({ preventScroll: true });
        resolve(confirmed);
      };
      const onCancel = (ev) => {
        ev.preventDefault();
        finish(false);
      };
      dlg.addEventListener("cancel", onCancel);
      for (const el of dlg.querySelectorAll("[data-dlg-cancel]")) {
        el.addEventListener("click", () => finish(false));
      }
      dlg.querySelector("[data-dlg-confirm]")?.addEventListener("click", () => finish(true));
      if (!dlg.open) dlg.showModal();
      dlg.querySelector("[data-dlg-cancel]")?.focus?.({ preventScroll: true });
    });
  }

  function buildStepJournalSectionHtml(node) {
    if (!node) return "";
    const activeRun = state.activeRun || null;
    const latestExec = state.lastValidation?.latest_execution || null;
    const runId = String(activeRun?.id || latestExec?.id || state.activeRunId || state.lastRunId || "").trim();
    if (!runId) return "";

    let stepState = "";
    let nodeRunId = "";
    let reviewOutcome = "";
    if (activeRun?.nodes) {
      if (node.kind === "blueprint") {
        const prefix = `${node.id}__`;
        const entries = Object.entries(activeRun.nodes).filter(([k]) =>
          k === node.id || k.startsWith(prefix) || activeRun.node_meta?.[k]?.blueprint_node_id === node.id
        );
        const failEntry = entries.find(([, v]) => v?.state === "failed");
        const revEntry = entries.find(([, v]) => v?.state === "inconclusive" || v?.review?.practitioner_review?.verification_outcome === "contradicted");
        const pick = failEntry || revEntry || entries[entries.length - 1];
        if (pick) {
          stepState = pick[1]?.state || "";
          nodeRunId = pick[1]?.run_id || "";
          reviewOutcome = pick[1]?.review?.practitioner_review?.verification_outcome || "";
        }
      } else if (activeRun.nodes[node.id]) {
        const rn = activeRun.nodes[node.id];
        stepState = rn?.state || "";
        nodeRunId = rn?.run_id || "";
        reviewOutcome = rn?.review?.practitioner_review?.verification_outcome || "";
      }
    }
    if (!stepState && latestExec) {
      stepState = latestExec.node_states?.[node.id] || latestExec.state || "";
      reviewOutcome = latestExec.node_review_outcomes?.[node.id] || "";
    }

    const seqNum = activeRun?.run_number ?? latestExec?.run_number ?? "";
    const shortRunTag = seqNum !== "" && seqNum !== null && seqNum !== undefined
      ? String(seqNum).padStart(3, "0")
      : (runId.length > 10 ? runId.slice(-6) : runId);

    let toneCls = "is-neutral";
    let statusLabel = "Recorded";
    if (reviewOutcome === "contradicted") {
      toneCls = "is-bad";
      statusLabel = "Rejected";
    } else if (stepState === "failed" || state.lastValidation?.verification_status === "failed") {
      toneCls = "is-bad";
      statusLabel = "Failed";
    } else if (stepState === "running") {
      toneCls = "is-accent";
      statusLabel = "Running";
    } else if (stepState === "inconclusive" || reviewOutcome === "inconclusive" || state.lastValidation?.verification_status === "needs_review") {
      toneCls = "is-warn";
      statusLabel = "Review";
    } else if (reviewOutcome === "confirmed" || state.lastValidation?.verification_status === "verified_passed" || state.lastValidation?.verification_status === "confirmed_passed") {
      toneCls = "is-good";
      statusLabel = state.lastValidation?.verification_status === "verified_passed" ? "Verified" : "Passed";
    } else if (stepState === "passed" || stepState === "completed") {
      toneCls = "is-good";
      statusLabel = "Passed";
    } else if (stepState === "skipped" || stepState === "cancelled") {
      toneCls = "is-neutral";
      statusLabel = stepState === "cancelled" ? "Cancelled" : "Skipped";
    }

    const pillText = `${shortRunTag} · ${statusLabel}`;
    const extIcon = `<svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9.5 2.5h4v4"/><path d="M13.5 2.5 7.5 8.5"/><path d="M12 9v3.5a1 1 0 0 1-1 1H3.5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1H7"/></svg>`;
    return `<div class="ic-sc-last-run-section" data-step-last-run="${esc(node.id)}">` +
      `<div class="ic-sc-last-run-row">` +
        `<span class="ic-sc-last-run-lbl">Last run</span>` +
        `<span class="puma-pill ${toneCls} puma-num">${esc(pillText)}</span>` +
      `</div>` +
      `<button type="button" class="ic-sc-journal-cta puma-btn-primary" data-open-step-journal="${esc(node.id)}" data-journal-run-id="${esc(runId)}" data-journal-node-run-id="${esc(nodeRunId)}"><span>View in Journal</span>${extIcon}</button>` +
    `</div>`;
  }

  function bindUnavailableParamRemoval(form) {
    form._removedUnavailable = new Set();
    for (const btn of $$("[data-remove-unavail]", form)) {
      btn.addEventListener("click", async () => {
        const token = btn.dataset.removeUnavail || "";
        if (!token) return;
        const keyName = token.replace(/^(in|sess|bp_param):/, "");
        const ok = await confirmUnavailableParamRemoval(keyName, btn);
        if (!ok) return;
        form._removedUnavailable.add(token);
        btn.closest("[data-unavail-row]")?.remove();
        const box = $(".ic-unavail-params", form);
        if (box && !$$("[data-unavail-row]", box).length) {
          box.remove();
        }
        syncNodeCardDirtyIndicator();
      });
    }
  }

  function autoFillBlueprintContactParams(node, snap, accounts) {
    if (!Array.isArray(accounts) || !accounts.length) return false;
    const bp = node.blueprint || {};
    const roles = snap.roles || [];
    const roleBindings = bp.role_bindings || {};
    const steps = snap.steps || [];
    const exposedParams = snap.exposed_params || [];
    const pvals = { ...(bp.param_values || {}) };
    const stepPkgs = bpStepAppPackages(snap, state.apps);
    let changed = false;

    const acctsById = new Map(accounts.map((a) => [a.id, a]));
    const findContactForRole = (senderDid, peerDids, pkgs) => {
      const ownerAccts = accounts.filter((a) =>
        a?.device_id === senderDid && (!pkgs.size || (a.app_package && pkgs.has(String(a.app_package))))
      );
      const peerSet = new Set(peerDids.filter(Boolean));
      const peerAccts = accounts.filter((a) =>
        peerSet.has(a?.device_id) && (!pkgs.size || (a.app_package && pkgs.has(String(a.app_package))))
      );
      const peerNames = new Set(peerAccts.map((a) => String(a.display_name || "").trim().toLowerCase()).filter(Boolean));

      for (const owner of ownerAccts) {
        const contacts = Array.isArray(owner.contacts) ? owner.contacts : [];
        const linkedPeer = contacts.find((c) => {
          const nm = String(c?.exact_display_name || "").trim();
          if (!nm) return false;
          const target = c.target_account_id ? acctsById.get(c.target_account_id) : null;
          if (target && peerSet.has(target.device_id)) return true;
          return peerNames.has(nm.toLowerCase());
        });
        if (linkedPeer?.exact_display_name) return String(linkedPeer.exact_display_name).trim();
      }
      for (const owner of ownerAccts) {
        const contacts = Array.isArray(owner.contacts) ? owner.contacts : [];
        const firstNamed = contacts.find((c) => String(c?.exact_display_name || "").trim());
        if (firstNamed?.exact_display_name) return String(firstNamed.exact_display_name).trim();
      }
      const peerWithName = peerAccts.find((a) => String(a?.display_name || a?.login_identifier || "").trim());
      return peerWithName ? String(peerWithName.display_name || peerWithName.login_identifier).trim() : "";
    };

    for (const p of exposedParams) {
      if (!isContactOrRecipientParam(p, RECIPIENT_FIELDS)) continue;
      const bindings = Array.isArray(p.bindings) ? p.bindings : [];
      const paramPkgs = new Set();
      let senderRoleId = "";
      for (const b of bindings) {
        const st = steps.find((s) => s.id === b.step_id);
        if (!st) continue;
        if (st.role_id && !senderRoleId) senderRoleId = st.role_id;
        const pkg = state.apps[st.app_id]?.package;
        if (pkg) paramPkgs.add(String(pkg));
      }
      if (!senderRoleId) senderRoleId = roles[0]?.id || "";
      const senderDid = roleBindings[senderRoleId] || Object.values(roleBindings).find(Boolean) || "";
      const peerDids = roles.filter((r) => r.id !== senderRoleId).map((r) => roleBindings[r.id]).filter((id) => id && id !== senderDid);
      if (!senderDid) continue;
      const resolvedName = findContactForRole(senderDid, peerDids, paramPkgs.size ? paramPkgs : stepPkgs);
      if (!resolvedName) continue;
      const isList = isJsonListField(p, p.name, pvals[p.name] ?? p.default);
      const nextVal = isList ? JSON.stringify([resolvedName]) : resolvedName;
      if (pvals[p.name] !== nextVal) {
        pvals[p.name] = nextVal;
        changed = true;
      }
    }
    if (changed) {
      bp.param_values = pvals;
      node.blueprint = bp;
    }
    return changed;
  }

  async function refreshBpValidationAndCard(node, resolved, opts) {
    if (typeof scheduleValidation === "function") {
      scheduleValidation(20);
      return;
    }
    try {
      const val = await api("scenarios/validate", { ...state.scenario, require_live_devices: false });
      state.lastValidation = val;
      state.nodeIssues = val?.node_issues || {};
      state.nodeFixes = val?.node_fixes || {};
      const card = $("#node-card");
      const form = $("#node-config-form");
      if (card && !card.hidden && form?.dataset.nodeId === node.id) {
        renderBlueprintNodeConfigCard(node, resolved, opts);
      }
    } catch { /* leave current state intact if validation endpoint unavailable */ }
  }

  function renderUnconfirmedAccountsStripHtml(accounts, roleBindings, snap) {
    const unconfirmed = findUnconfirmedBpAccounts(accounts, roleBindings, snap, state.apps);
    if (!unconfirmed.length) return "";
    return `<div id="bp-unconfirmed-acct-strip" style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;margin-top:8px;padding:7px 10px;border-radius:7px;background:var(--ic-warn-wash);border:1px solid var(--ic-warn-border);color:var(--ic-warn-ink);font-size:12px;">` +
      `<span>Login not yet confirmed on ${unconfirmed.length} account${unconfirmed.length === 1 ? "" : "s"} for this blueprint.</span>` +
      `<button type="button" id="bp-confirm-accounts-btn" class="ic-btn-xs">Confirm login now</button>` +
      `</div>`;
  }

  function renderBlueprintNodeConfigCard(node, resolved, opts = {}) {
    const bp = node.blueprint || {};
    const snap = bp.pinned_snapshot || {};
    const steps = snap.steps || [];
    const roles = snap.roles || [];
    const exposedParams = snap.exposed_params || [];
    const roleBindings = bp.role_bindings || {};
    const pvals = bp.param_values || {};
    const scnDef = state.scenario.defaults || {};
    const pol = resolved?.policies || {};
    const ver = bp.version || snap.version || "1.0";
    const rev = Number(bp.revision || snap.revision || 1);
    const reps = Math.max(1, Number(bp.repetitions || 1));
    const updateInfo = state.lastValidation?.blueprint_updates?.[node.id];

    const formatBpActionCount = (rCount) => {
      const { actions, repetitions } = blueprintActionCount(bp, rCount);
      return `${actions} action${actions === 1 ? "" : "s"}${repetitions > 1 ? ` · ${repetitions} repetitions` : ""}`;
    };

    $("#node-card-badge").innerHTML = `<span class="ic-with-logo">${appLogo("blueprint", 20)}<span>Blueprint v${esc(ver)} · r${rev}</span></span>`;
    $("#node-card-title").textContent = node.label;
    const outPill = $("#node-card-out-pill");
    if (outPill) {
      outPill.textContent = formatBpActionCount(reps);
      outPill.className = "ic-sc-out-pill ic-sc-out-none";
      outPill.hidden = false;
    }

    const rolesHtml = roles.map((r) => {
      const curDid = roleBindings[r.id] || "";
      const curDev = deviceById(curDid);
      const devOpts = phoneChoices(state.scenario.phone_roles, state.devices, bp.scenario_role_ids?.[r.id], curDid, "Map role or phone…");
      const dotCls = curDev?.state === "device" ? "ic-dot-ok" : "ic-dot-off";
      return `<div class="ic-sc-token-row">` +
        `<span class="ic-sc-token-lbl" title="${esc((r.required_apps || []).join(", "))}">${esc(r.label || r.id)}</span>` +
        `<span class="ic-sc-phone-pill"><span class="ic-node-dot ${dotCls}"></span><select name="bp_role:${esc(r.id)}" aria-label="Role ${esc(r.label || r.id)}">${devOpts}</select></span>` +
        `</div>`;
    }).join("");

    const deriveParamScopeLabel = (p) => {
      if (p.scope_label) return String(p.scope_label);
      const bindings = Array.isArray(p.bindings) ? p.bindings : [];
      const seen = new Set();
      const labels = [];
      for (const b of bindings) {
        const idx = steps.findIndex((s) => s.id === b.step_id);
        if (idx < 0) continue;
        const st = steps[idx];
        const app = state.apps[st.app_id];
        const appName = app ? inventoryAppName(app) : (st.app_id || "");
        const actObj = app?.actions?.find((a) => a.id === st.action_id);
        const stepLbl = st.label || actObj?.label || st.action_id || "";
        const txt = [`Step ${idx + 1}`, appName, stepLbl].filter(Boolean).join(" · ");
        if (txt && !seen.has(txt)) {
          seen.add(txt);
          labels.push(txt);
        }
      }
      if (!labels.length) return { short: "", full: "" };
      if (labels.length === 1) return { short: labels[0], full: labels[0] };
      return {
        short: `${labels[0]} (+${labels.length - 1})`,
        full: labels.join(" · "),
      };
    };

    const bpSuggestions = resolved?.recipient_suggestions || [];
    const bpAppPackageDatalist = renderAppPackageDatalistHtml();
    const useProgressiveDisclosure = exposedParams.length > 4;
    const primaryParamRows = [];
    const optionalParamRows = [];
    for (let index = 0; index < exposedParams.length; index++) {
      const p = exposedParams[index];
      const rawCurVal = Object.prototype.hasOwnProperty.call(pvals, p.name) ? rawInputValue(pvals, p.name) : rawDefaultValue(p.default);
      const fkind = p.kind || "text";
      const isListJson = isJsonListField(p, p.name, rawCurVal);
      const isPkgField = isAppPackageField(p.name, p);
      const curVal = isListJson ? formatJsonListForDisplay(rawCurVal) : String(rawCurVal);
      const { choices } = getBlueprintParamMeta(p, snap);
      const scopeInfo = deriveParamScopeLabel(p);
      const scopeHtml = scopeInfo.short ? `<span class="ic-bp-param-scope" title="${esc(scopeInfo.full)}">${esc(scopeInfo.short)}</span>` : "";
      const defValAttr = rawDefaultValue(p.default);
      let rowHtml = "";
      if (fkind === "choice" || choices.length > 0) {
        const cleanDef = defValAttr;
        const defChoice = choices.find((c) => String(c.value) === cleanDef || String(c.label) === cleanDef);
        const unsetLabel = defChoice ? `${defChoice.label} (default)` : (cleanDef || "Select…");
        const hasCustomCur = hasValue(curVal) && !choices.some((c) => String(c.value) === String(curVal));
        const optsHtml = `<option value="">${esc(unsetLabel)}</option>` +
          choices.map((c) => `<option value="${esc(c.value)}"${String(curVal) === String(c.value) ? " selected" : ""}>${esc(c.label)}</option>`).join("") +
          (hasCustomCur ? `<option value="${esc(curVal)}" selected>${esc(curVal)}</option>` : "");
        rowHtml = `<div class="ic-sc-token-row">` +
          `<span class="ic-sc-token-lbl">${esc(p.label || p.name)}${p.required ? " *" : ""}${scopeHtml}</span>` +
          `<span class="ic-sc-token-wrap${hasValue(curVal) ? "" : " ic-sc-token-empty"}" data-field-wrap="bp_param:${esc(p.name)}" data-field-kind="${esc(fkind)}" data-default-val="${esc(defValAttr)}">` +
          `<select class="ic-sc-token-select" name="bp_param:${esc(p.name)}" aria-label="${esc(p.label || p.name)}">${optsHtml}</select>` +
          `</span></div>`;
      } else {
        const mode = fkind === "url" ? "url" : fkind === "integer" ? "numeric" : fkind === "number" ? "decimal" : "text";
        const requiredUrl = fkind === "url" && p.required;
        const missingUrl = requiredUrl && !curVal.trim();
        const urlErrorId = `bp-required-url-${index}`;
        const urlAttrs = requiredUrl ? ` data-bp-url-error="${urlErrorId}" aria-required="true" aria-invalid="${missingUrl}"${missingUrl ? ' aria-describedby="' + urlErrorId + '"' : ""}` : "";
        const ph = requiredUrl
          ? "Enter a URL"
          : isListJson
            ? "e.g. Alice, Bob"
            : isPkgField
              ? (p.placeholder || "Search app name or package ID…")
              : (p.placeholder || `Enter ${String(p.label || p.name).toLowerCase()}`);
        const listAttr = isPkgField && bpAppPackageDatalist
          ? ` list="ic-app-package-suggestions"`
          : (bpSuggestions.length && (RECIPIENT_FIELDS.has(p.name) || isListJson) ? ` list="ic-recipient-suggestions"` : "");
        const jsonListAttr = isListJson ? ` data-json-list="1"` : "";
        const chipsHtml = isListJson && bpSuggestions.length && RECIPIENT_FIELDS.has(p.name)
          ? renderSuggestionChipsHtml(`bp_param:${p.name}`, bpSuggestions)
          : "";
        rowHtml = `<div class="ic-sc-token-row">` +
          `<span class="ic-sc-token-lbl">${esc(p.label || p.name)}${p.required ? " *" : ""}${scopeHtml}</span>` +
          `<div style="flex:1;min-width:0;">` +
          `<span class="ic-sc-token-wrap${hasValue(curVal) ? "" : " ic-sc-token-empty"}" data-field-wrap="bp_param:${esc(p.name)}" data-field-kind="${esc(fkind)}" data-default-val="${esc(defValAttr)}">` +
          `<input type="text" class="ic-sc-token-input" inputmode="${mode}" name="bp_param:${esc(p.name)}" value="${esc(curVal)}" placeholder="${esc(ph)}"${listAttr}${jsonListAttr}${urlAttrs} aria-label="${esc(p.label || p.name)}">` +
          `<span class="ic-sc-var-badge" hidden><span class="ic-sc-var-kind-tag"></span><span class="ic-sc-var-text"></span><button type="button" class="ic-sc-var-clear" data-clear-var="bp_param:${esc(p.name)}" title="Remove variable">×</button></span>` +
          `<button type="button" class="ic-sc-var-btn" data-open-var="bp_param:${esc(p.name)}" data-var-kind="${esc(fkind)}" title="Insert Magic Variable">{x}</button>` +
          `</span>${chipsHtml}${requiredUrl ? `<span id="${urlErrorId}" class="ic-bp-param-error"${missingUrl ? "" : " hidden"}>Enter a URL before running.</span>` : ""}</div></div>`;
      }
      const isPrimary = !useProgressiveDisclosure
        || isContactOrRecipientParam(p, RECIPIENT_FIELDS)
        || (Boolean(p.required) && !curVal.trim());
      if (isPrimary) primaryParamRows.push(rowHtml);
      else optionalParamRows.push(rowHtml);
    }
    const paramsSectionInnerHtml = optionalParamRows.length
      ? `${primaryParamRows.length ? `<div class="ic-sc-token-rows">${primaryParamRows.join("")}</div>` : ""}` +
        `<details class="ic-bp-optional-params"${opts.optionalParamsOpen ? " open" : ""} style="margin-top:${primaryParamRows.length ? "8" : "2"}px;">` +
        `<summary style="cursor:pointer;font-size:12px;color:var(--ic-text-muted);user-select:none;padding:4px 0;">Customise messages, URLs &amp; defaults (${optionalParamRows.length})</summary>` +
        `<div class="ic-sc-token-rows" style="margin-top:6px;">${optionalParamRows.join("")}</div>` +
        `</details>`
      : `<div class="ic-sc-token-rows">${primaryParamRows.join("")}</div>`;

    const needsWriteAuth = (snap.steps || []).some((st) => {
      const appDef = state.apps[st.app_id];
      return (appDef?.session_fields || []).some((f) => f.name === "writes_authorized");
    }) && !scnDef.writes_authorized;

    const activeOverrides = new Set(node.overrides || []);
    const ovrCount = activeOverrides.size;
    const delayMs = Math.max(0, Number(bp.delay_between_ms || 0));

    // Missing saved role bindings are visible from the placed snapshot immediately.
    // Do not wait on a background check or mistake its unavailability for readiness.
    const missingRoles = roles.filter(r => r.required !== false && !deviceById(roleBindings[r.id]))
      .map(r => `Select a connected phone for '${r.label || r.id}'.`);
    const forBlueprintMode = message => {
      const normalized = String(message).replace(/^Assign a physical device to role /, "Select a connected phone for ");
      return state.config?.rehearsal_available
        ? normalized.replace(/^Select a connected phone for /, "Choose a demo fixture for ")
        : normalized;
    };
    const rawBpIssues = [...missingRoles, ...(state.nodeIssues?.[node.id] || [])];
    const bpIssueCounts = new Map();
    for (const rawMsg of rawBpIssues) {
      const text = forBlueprintMode(rawMsg).trim();
      if (!text) continue;
      bpIssueCounts.set(text, (bpIssueCounts.get(text) || 0) + 1);
    }
    const bpIssueEntries = Array.from(bpIssueCounts.entries());
    const bpStepStates = state.lastValidation?.blueprint_step_states?.[node.id] || [];
    const driftStepNotes = [];
    const otherStepGroups = new Map();
    for (const s of bpStepStates) {
      const hasIssue = (s.issues || []).length || (s.operational_status && s.operational_status !== "ready");
      if (!hasIssue) continue;
      const note = String(s.short_badge || (s.issues || [])[0] || (s.operational_issues || [])[0] || "needs attention").trim();
      if (/version[_\s]drift/i.test(note)) {
        driftStepNotes.push({ label: s.label || "Step", note });
      } else {
        if (!otherStepGroups.has(note)) otherStepGroups.set(note, []);
        otherStepGroups.get(note).push(s.label || "Step");
      }
    }
    const groupedStepNotesHtml = Array.from(otherStepGroups.entries()).map(([note, labels]) =>
      labels.length > 1
        ? `<div>• ${esc(note)} <span class="ic-muted">(${labels.length} steps)</span></div>`
        : `<div>• ${esc(labels[0])}: ${esc(note)}</div>`
    ).join("");
    const driftCollapseHtml = driftStepNotes.length
      ? `<details style="margin-top:4px;font-size:12px;">` +
        `<summary style="cursor:pointer;color:var(--ic-text-muted);user-select:none;">• Version drift notices: ${driftStepNotes.length} step${driftStepNotes.length === 1 ? "" : "s"} (non-blocking)</summary>` +
        `<div style="margin:4px 0 0 12px;color:var(--ic-text-muted);">${driftStepNotes.map((d) => `<div>• ${esc(d.label)}: ${esc(d.note)}</div>`).join("")}</div>` +
        `</details>`
      : "";
    const bpIssueBanner = bpIssueEntries.length
      ? `<div class="ic-bp-card-issues"><strong>${bpIssueEntries.length} validation issue${bpIssueEntries.length === 1 ? "" : "s"}:</strong>` +
        bpIssueEntries.map(([m, count]) => `<div>• ${esc(m)}${count > 1 ? ` <span class="ic-muted">(${count} steps)</span>` : ""}</div>`).join("") +
        (groupedStepNotesHtml ? `<div class="ic-muted" style="margin-top:3px;">${groupedStepNotesHtml}</div>` : "") +
        driftCollapseHtml +
        `</div>`
      : (driftCollapseHtml ? `<div style="margin-bottom:8px;padding:6px 10px;border-radius:7px;background:var(--ic-surface-subtle);border:1px solid var(--ic-border);color:var(--ic-text-muted);">${driftCollapseHtml}</div>` : "");

    const showSwapPhones = roles.length === 2 && Boolean(roleBindings[roles[0].id] || roleBindings[roles[1].id]);
    const quickSetupBarHtml = roles.length
      ? `<div class="ic-bp-quick-setup" style="display:flex;align-items:center;flex-wrap:wrap;gap:6px;margin-bottom:8px;">` +
        `<button type="button" id="bp-auto-assign-phones" class="ic-btn-xs">Auto-assign connected phones</button>` +
        (showSwapPhones ? `<button type="button" id="bp-swap-phones" class="ic-btn-xs">Swap phones</button>` : "") +
        `</div>`
      : "";
    const unconfirmedInitialHtml = Array.isArray(_bpAccountsCache.accounts)
      ? renderUnconfirmedAccountsStripHtml(_bpAccountsCache.accounts, roleBindings, snap)
      : "";

    const bpSuggestionList = bpSuggestions.length
      ? `<datalist id="ic-recipient-suggestions">${bpSuggestions.map((s) => `<option value="${esc(s.value)}"></option>`).join("")}</datalist>`
      : "";
    const exposedNameSet = new Set(exposedParams.map((p) => p.name));
    const bpUnavailableEntries = Object.entries(pvals)
      .filter(([k, v]) => !exposedNameSet.has(k) && v !== undefined)
      .map(([k, v]) => ({ bucket: "bp_param", key: k, value: v }));
    const bpUnavailableHtml = renderUnavailableParamsHtml(bpUnavailableEntries);
    $("#node-config-form").innerHTML = `
      <div class="ic-sc-body">
        <div id="node-form-error" class="ic-form-error" hidden role="alert"></div>
        <p class="ic-inspector-help">Choose the test phone and edit the inputs for this copy. The library blueprint stays unchanged.</p>
        ${bpSuggestionList}
        ${bpAppPackageDatalist}
        ${bpIssueBanner}
        ${needsWriteAuth ? `<div class="ic-sc-safety-bar"><span>Some actions inside this blueprint change data or send messages.</span><button type="button" id="bp-card-auth-writes-btn" class="ic-btn-xs">Allow for this plan</button></div>` : ""}
        <div class="ic-bp-card-section">
          <div class="ic-bp-card-section-title">Phones for this group</div>
          ${quickSetupBarHtml}
          <div class="ic-sc-token-rows">${rolesHtml || `<div class="ic-muted">No external roles declared.</div>`}</div>
          <div id="bp-unconfirmed-acct-wrap">${unconfirmedInitialHtml}</div>
        </div>
        ${exposedParams.length ? `<div class="ic-bp-card-section"><div class="ic-bp-card-section-title">Inputs for this copy</div>${paramsSectionInnerHtml}</div>` : ""}
        ${bpUnavailableHtml}
        <div class="ic-sc-sentence"><div class="ic-sc-row">
          <span class="ic-sc-word">Repeat</span>
          <span class="ic-sc-token-wrap"><input type="number" class="ic-sc-token-input" min="1" max="50" name="bp_reps" value="${reps}" aria-label="Repetitions"></span>
          <span class="ic-sc-word">time(s), wait</span>
          <span class="ic-sc-token-wrap"><input type="number" class="ic-sc-token-input" min="0" step="250" name="bp_delay_ms" value="${delayMs}" aria-label="Delay ms"></span>
          <span class="ic-sc-word">ms between.</span>
        </div></div>
        <div class="ic-bp-actions-row">
          <button type="button" id="bp-card-inspect-btn" class="ic-btn-xs">${bp.expanded ? "Collapse actions" : "Inspect actions"} (${(snap.steps || []).length})</button>
          <button type="button" id="bp-card-unlink-btn" class="ic-btn-xs" title="Convert this block into independent editable actions in this scenario">Unlink copy</button>
          ${updateInfo?.has_update ? `<button type="button" id="bp-card-diff-btn" class="ic-btn-xs">Update v${esc(updateInfo.latest_version)}</button>` : ""}
        </div>
        <details class="ic-sc-details"${opts.expandAdvanced ? " open" : ""}>
          <summary class="ic-sc-details-sum">
            <span class="ic-sc-sum-left">Run settings &amp; overrides</span>
            <span class="ic-sc-sum-right" id="sc-ovr-summary-badge">${ovrCount ? `${ovrCount} override(s)` : "Using defaults"}</span>
          </summary>
          <div class="ic-sc-ovr-list">
            <label class="ic-field-inline"><input type="checkbox" name="bp_require_ver"${(activeOverrides.has("require_app_version") ? node.preconditions?.require_app_version !== false : Boolean(scnDef.require_app_version ?? true)) ? " checked" : ""}> Enforce pinned app version</label>
            <div class="ic-sc-token-row"><span class="ic-sc-token-lbl">On failure</span>
              <select name="on_failure" class="ic-sc-token-select">
                <option value="stop"${(pol.on_failure || "stop") === "stop" ? " selected" : ""}>Stop scenario</option>
                <option value="continue"${pol.on_failure === "continue" ? " selected" : ""}>Continue branches</option>
                <option value="skip_dependents"${pol.on_failure === "skip_dependents" ? " selected" : ""}>Skip dependents</option>
              </select>
            </div>
          </div>
        </details>
        ${buildStepJournalSectionHtml(node)}
      </div>
      <div class="ic-sc-actions">
        <span id="sc-foot-status" class="ic-sc-foot-note">${bp.instance_mode === "independent" ? "Unlinked snapshot" : `Blueprint v${esc(ver)} (rev ${rev})`}</span>
        <div class="ic-sc-actions-right">
          <button type="button" id="node-cancel-btn" class="ic-btn-xs">Cancel</button>
          <button type="submit" class="ic-pill ic-pill-run">Apply</button>
        </div>
      </div>
    `;

    const form = $("#node-config-form");
    $(`[name="bp_reps"]`, form)?.addEventListener("input", (ev) => {
      if (outPill) outPill.textContent = formatBpActionCount(ev.target.value);
    });
    form.dataset.nodeId = node.id;
    form._resolvedContext = resolved;
    form._activeOverrides = activeOverrides;
    form._bindTokenWrap = (wrap) => {
      syncMagicVarDisplay(wrap, resolved?.variables);
      const inp = $(".ic-sc-token-input", wrap);
      if (inp) {
        const updateUrlError = () => {
          const errorId = inp.dataset.bpUrlError;
          if (!errorId) return;
          const missing = !inp.value.trim();
          inp.setAttribute("aria-invalid", String(missing));
          if (missing) inp.setAttribute("aria-describedby", errorId);
          else inp.removeAttribute("aria-describedby");
          const error = document.getElementById(errorId);
          if (error) error.hidden = !missing;
        };
        inp.addEventListener("input", () => {
          autosizeTokenInput(inp);
          syncMagicVarDisplay(wrap, resolved?.variables);
          updateUrlError();
        });
        inp.addEventListener("blur", () => {
          syncMagicVarDisplay(wrap, resolved?.variables);
          updateUrlError();
        });
      }
      const badge = $(".ic-sc-var-badge", wrap);
      if (badge && inp) {
        badge.addEventListener("click", (ev) => {
          if (ev.target.closest("[data-clear-var]")) return;
          badge.hidden = true;
          inp.hidden = false;
          inp.focus();
        });
      }
    };
    for (const w of $$(".ic-sc-token-wrap", form)) form._bindTokenWrap(w);
    bindUnavailableParamRemoval(form);
    for (const sel of $$(".ic-sc-token-select", form)) {
      sel.addEventListener("change", () => {
        sel.closest(".ic-sc-token-wrap")?.classList.toggle("ic-sc-token-empty", sel.value === "");
      });
    }
    const preserveUiAndRerender = (focusId = "") => {
      const optOpen = Boolean(form.querySelector(".ic-bp-optional-params")?.open);
      renderBlueprintNodeConfigCard(node, resolved, { ...opts, optionalParamsOpen: optOpen });
      if (focusId) $(`#${focusId}`, $("#node-config-form"))?.focus?.({ preventScroll: true });
    };
    const wireConfirmAccountsBtn = () => {
      const confirmBtn = $("#bp-confirm-accounts-btn", form);
      if (!confirmBtn) return;
      confirmBtn.addEventListener("click", async () => {
        const unconfirmed = findUnconfirmedBpAccounts(_bpAccountsCache.accounts, node.blueprint?.role_bindings || {}, snap, state.apps);
        if (!unconfirmed.length) return;
        confirmBtn.disabled = true;
        confirmBtn.textContent = "Confirming…";
        try {
          for (const acct of unconfirmed) {
            await api(`accounts/${encodeURIComponent(acct.id)}/confirm`, { actor: "practitioner" });
          }
          await ensureBpAccountsLoaded(api, true);
          preserveUiAndRerender("bp-auto-assign-phones");
          void refreshBpValidationAndCard(node, resolved, opts);
        } catch (err) {
          confirmBtn.disabled = false;
          confirmBtn.textContent = "Confirm login now";
          const errEl = $("#node-form-error", form);
          if (errEl) {
            errEl.textContent = err?.message || "Could not confirm account login.";
            errEl.hidden = false;
          }
        }
      });
    };
    wireConfirmAccountsBtn();

    const boundPhoneIds = Object.values(roleBindings).filter(Boolean);
    if (boundPhoneIds.length && _bpAccountsCache.accounts === null) {
      void ensureBpAccountsLoaded(api).then((accts) => {
        const activeCard = $("#node-card");
        const activeForm = $("#node-config-form");
        if (!activeCard || activeCard.hidden || activeForm?.dataset.nodeId !== node.id) return;
        const wrap = $("#bp-unconfirmed-acct-wrap", activeForm);
        if (wrap) {
          wrap.innerHTML = renderUnconfirmedAccountsStripHtml(accts, node.blueprint?.role_bindings || {}, snap);
          wireConfirmAccountsBtn();
        }
      });
    }

    $("#bp-auto-assign-phones", form)?.addEventListener("click", async () => {
      const autoBtn = $("#bp-auto-assign-phones", form);
      if (autoBtn) {
        autoBtn.disabled = true;
        autoBtn.textContent = "Assigning…";
      }
      const accts = await ensureBpAccountsLoaded(api);
      const activeCard = $("#node-card");
      const activeForm = $("#node-config-form");
      if (!activeCard || activeCard.hidden || activeForm?.dataset.nodeId !== node.id) return;
      const nextBindings = { ...(node.blueprint?.role_bindings || {}) };
      const matched = matchRolesToPhones(roles, state.devices, accts);
      const nextRoleRefs = { ...(node.blueprint?.scenario_role_ids || {}) };
      for (const r of roles) {
        if (matched[r.id]) {
          if (nextBindings[r.id] !== matched[r.id]) {
            delete nextRoleRefs[r.id];
          }
          nextBindings[r.id] = matched[r.id];
        }
      }
      const bpCfg = { ...(node.blueprint || {}), role_bindings: nextBindings };
      if (Object.keys(nextRoleRefs).length) bpCfg.scenario_role_ids = nextRoleRefs;
      else delete bpCfg.scenario_role_ids;
      node.blueprint = bpCfg;
      node.device_id = Object.values(nextBindings).find(Boolean) || "";
      autoFillBlueprintContactParams(node, snap, accts);
      preserveUiAndRerender("bp-auto-assign-phones");
      renderCanvas?.();
      void refreshBpValidationAndCard(node, resolved, opts);
    });

    $("#bp-swap-phones", form)?.addEventListener("click", () => {
      if (roles.length !== 2) return;
      const r0 = roles[0].id;
      const r1 = roles[1].id;
      const nextBindings = { ...(node.blueprint?.role_bindings || {}) };
      const tmp = nextBindings[r0] || "";
      nextBindings[r0] = nextBindings[r1] || "";
      nextBindings[r1] = tmp;
      const nextRoleRefs = { ...(node.blueprint?.scenario_role_ids || {}) };
      const tmpRef = nextRoleRefs[r0];
      if (nextRoleRefs[r1]) nextRoleRefs[r0] = nextRoleRefs[r1]; else delete nextRoleRefs[r0];
      if (tmpRef) nextRoleRefs[r1] = tmpRef; else delete nextRoleRefs[r1];
      const bpCfg = { ...(node.blueprint || {}), role_bindings: nextBindings };
      if (Object.keys(nextRoleRefs).length) bpCfg.scenario_role_ids = nextRoleRefs;
      else delete bpCfg.scenario_role_ids;
      node.blueprint = bpCfg;
      node.device_id = nextBindings[r0] || Object.values(nextBindings).find(Boolean) || "";
      if (Array.isArray(_bpAccountsCache.accounts)) {
        autoFillBlueprintContactParams(node, snap, _bpAccountsCache.accounts);
      }
      preserveUiAndRerender("bp-swap-phones");
      renderCanvas?.();
      void refreshBpValidationAndCard(node, resolved, opts);
    });
    const card = $("#node-card");
    if (card) card.hidden = false;
    state.activeConfigNodeId = node.id;
    captureNodeCardCleanSnapshot();
    if (opts.focusField && !opts.preserveNewerFocus) {
      const f = String(opts.focusField);
      const bare = f.replace(/^(bp_param:|param:|bp_role:|role:)/, "");
      const targetInput =
        $(`[name="${CSS.escape(f)}"]`, form) ||
        $(`[name="bp_param:${CSS.escape(bare)}"]`, form) ||
        $(`[name="bp_role:${CSS.escape(bare)}"]`, form);
      if (targetInput) {
        const wrap = targetInput.closest(".ic-sc-token-wrap");
        if (wrap) {
          const b = $(".ic-sc-var-badge", wrap);
          if (b) b.hidden = true;
          targetInput.hidden = false;
        }
        targetInput.focus();
        targetInput.select?.();
      }
    }
  }

  async function openNodeConfig(nodeId, opts = {}) {
    const node = state.scenario.nodes.find((n) => n.id === nodeId);
    if (!node) return;
    if (!opts._forceSwitch && !$("#node-card")?.hidden && state.activeConfigNodeId && isNodeCardDirty()) {
      if (state.activeConfigNodeId === nodeId) {
        requestCloseNodeCard(null, { restoreFocus: opts.projectionLane !== undefined });
        return;
      }
      requestCloseNodeCard(() => void openNodeConfig(nodeId, { ...opts, _forceSwitch: true }));
      return;
    }
    if (node.action_id === "manual_checkpoint") {
      openManualActivity(node, opts);
      return;
    }
    closePopovers();
    const request = ++state.nodeConfigRequest;
    const card = $("#node-card");
    const hostNote = $("#node-card-host");
    const pendingForm = $("#node-config-form");
    state.activeConfigNodeId = nodeId;
    $("#node-card-title").textContent = node.label;
    $("#node-card-badge").textContent = "";
    hostNote.hidden = true;
    pendingForm.replaceChildren();
    pendingForm.dataset.nodeId = "";
    const loading = document.createElement("div");
    loading.className = "ic-muted";
    loading.setAttribute("role", "status");
    loading.textContent = "Resolving action settings…";
    pendingForm.append(loading);
    card.hidden = false;
    if (opts.projectionLane !== undefined) {
      card.dataset.projectionLane = opts.projectionLane;
      $("#node-card-title").focus();
    } else {
      delete card.dataset.projectionLane;
      revealEditedNode(nodeId);
    }
    captureNodeCardCleanSnapshot();
    const focusWhenRequested = document.activeElement;
    let resolved = null;
    try {
      resolved = await api("scenarios/resolve-node", { scenario: state.scenario, node_id: nodeId });
    } catch { /* the existing local editor remains available */ }
    if (request !== state.nodeConfigRequest || card.hidden) return;
    // Keep the resolved form available, but do not steal focus back from a
    // newer toolbar, popup, or dialog command while its lookup was pending.
    const focusedNow = document.activeElement;
    if (opts.focusField && focusedNow !== focusWhenRequested && focusedNow?.closest(
        "dialog[open], .ic-popover:not([hidden]), .ic-workbench-header, .ic-board-tools")) {
      opts = { ...opts, preserveNewerFocus: true };
    }
    if (node.kind === "blueprint") {
      if (hostNote) hostNote.hidden = true;
      renderBlueprintNodeConfigCard(node, resolved, opts);
      return;
    }
    const app = state.apps[node.app_id];
    const act = app?.actions.find((a) => a.id === node.action_id);
    const stSpec = state.stateModels?.[node.app_id]?.actions?.[node.action_id];
    $("#node-card-badge").innerHTML = app
      ? `<span class="ic-with-logo">${appLogo(node.app_id, 16)}<span>${esc(inventoryAppName(app))}</span>${act ? originBadge(actionOrigin(app, act)) : ""}</span>`
      : esc(node.kind);
    $("#node-card-title").textContent = node.label;
    if (hostNote) {
      if (app?.platform === "ios") {
        hostNote.hidden = false;
        hostNote.textContent = [app.execution_note, app.device_note].filter(Boolean).join(" ");
      } else {
        hostNote.hidden = true;
        hostNote.textContent = "";
      }
    }
    // Technical return-type badges omitted on normal editing; outputs are exposed cleanly in Variable Picker & Details.
    const outPill = $("#node-card-out-pill");
    if (outPill) outPill.hidden = true;

    const devOpts = phoneChoices(state.scenario.phone_roles, state.devices, node.device_role_id, node.device_id, "Pick role or phone…");
    const tgtOpts = phoneChoices(state.scenario.phone_roles, state.devices, node.target_device_role_id, node.target_device_id, "None / Explicit recipient");

    const suggestions = resolved?.recipient_suggestions || [];
    const contactsDatalist = suggestions.length
      ? `<datalist id="ic-recipient-suggestions">${suggestions.map((s) => `<option value="${esc(s.value)}"></option>`).join("")}</datalist>`
      : "";
    const appPackageDatalist = renderAppPackageDatalistHtml();

    const selDev = state.devices.find((d) => d.id === node.device_id);
    const devTitle = selDev ? `${phoneDisplayName(selDev, state.devices)} · ${selDev.state === "device" ? "online" : "offline"} · ${selDev.platform === "ios" ? "UDID" : "Serial"}: ${selDev.serial || "—"}` : "Select executing phone";
    const phoneDot = `<span class="ic-node-dot ${selDev?.state === "device" ? "ic-dot-ok" : "ic-dot-off"}" title="${esc(devTitle)}"></span>`;
    const phoneTokenHtml = `<span class="ic-sc-phone-pill" data-field-wrap="device_id" title="${esc(devTitle)}">${phoneDot}<select name="device_id" aria-label="Executing phone">${devOpts}</select></span>`;

    const fields = act?.fields || [];
    const fieldMap = Object.fromEntries(fields.map((f) => [f.name, f]));
    const inputMode = (kind) => ({ url: "url", integer: "numeric", number: "decimal" }[kind] || "text");
    const fieldAttributes = (field, name, label) =>
      `name="${esc(name)}" data-value-kind="${esc(field.kind)}" aria-label="${esc(label)}"${field.required ? ' aria-required="true"' : ""}`;

    const renderInlineField = (f) => {
      const pm = f.presentation || {};
      const rawVal = rawInputValue(node.inputs, f.name);
      const effVal = Object.prototype.hasOwnProperty.call(resolved?.inputs || {}, f.name) ? rawInputValue(resolved.inputs, f.name) : rawVal;
      const defDisp = pm.default_display !== undefined && pm.default_display !== null ? String(pm.default_display) : "";
      const src = resolved?.sources?.[`in:${f.name}`];
      const isInherited = !hasValue(rawVal) && src && ["app_profile", "device_profile", "persona", "device_default", "scenario_default", "schema_default"].includes(src.source);
      const isWaypoint = isWaypointField(f);
      const isGpx = isGpxFileField(f);
      const isDt = isDatetimeField(f);
      const isSlider = pm.widget === "range_slider" || f.widget === "range_slider";
      const isNullable = isNullableField(f);
      const isListJson = isJsonListField(f, f.name, hasValue(rawVal) ? rawVal : effVal);
      const isPkgField = isAppPackageField(f.name, f);
      const rawDisplayedVal = hasValue(rawVal) ? rawVal : (isInherited ? effVal : defDisp);
      const displayedVal = isListJson ? formatJsonListForDisplay(rawDisplayedVal) : rawDisplayedVal;
      const listAttr = isPkgField && appPackageDatalist
        ? ` list="ic-app-package-suggestions"`
        : (suggestions.length && (RECIPIENT_FIELDS.has(f.name) || isListJson) ? ` list="ic-recipient-suggestions"` : "");
      const rawPh = pm.placeholder || "";
      const ph = isGpx
        ? "Path to .gpx file (e.g. routes/sample.gpx)"
        : isWaypoint
          ? '[{"latitude": 52.583, "longitude": -1.213}, {"latitude": 52.282, "longitude": -1.584}]'
          : isDt
            ? "YYYY-MM-DDTHH:MM:SS"
            : isListJson
              ? ((!rawPh || /\[|\bjson\b/i.test(rawPh)) ? "e.g. Alice, Bob" : rawPh)
              : isPkgField
                ? (rawPh || "Search app name or package ID…")
                : (rawPh || `Enter ${(pm.display_name || f.label).toLowerCase()}`);
      const provHint = hasValue(rawVal) && defDisp !== "" && rawVal !== defDisp
        ? `Custom value (default: ${isListJson ? formatJsonListForDisplay(defDisp) : defDisp})`
        : (isInherited ? `${src.label}: ${isListJson ? formatJsonListForDisplay(effVal) : effVal}. Edit to override.` : (defDisp !== "" ? `Default: ${isListJson ? formatJsonListForDisplay(defDisp) : defDisp}` : ""));
      const fullTip = [pm.help, provHint].filter(Boolean).join(" · ");
      const attrs = fieldAttributes(f, `in:${f.name}`, pm.display_name || f.label);

      if (f.kind === "boolean") {
        if (isNullable) {
          const isFrontCam = f.name === "front_camera";
          const trueLbl = isFrontCam ? "Front camera (true)" : "True";
          const falseLbl = isFrontCam ? "Rear camera (false)" : "False";
          const explicitNullOpt = rawVal === "null" ? `<option value="null" selected>Null (keep current)</option>` : "";
          return `<span class="ic-sc-token-wrap${hasValue(rawVal) ? "" : " ic-sc-token-empty"}" data-field-wrap="in:${esc(f.name)}" data-field-kind="boolean" data-default-val="${esc(defDisp)}" title="${esc(fullTip)}"><select class="ic-sc-token-select" ${attrs}>` +
            `<option value="">Default (keep current)</option>` +
            `<option value="true"${rawVal === "true" ? " selected" : ""}>${esc(trueLbl)}</option>` +
            `<option value="false"${rawVal === "false" ? " selected" : ""}>${esc(falseLbl)}</option>` +
            `${explicitNullOpt}</select></span>`;
        }
        return `<span class="ic-sc-token-wrap${hasValue(rawVal) ? "" : " ic-sc-token-empty"}" data-field-wrap="in:${esc(f.name)}" data-field-kind="boolean" data-default-val="${esc(defDisp)}" title="${esc(fullTip)}"><select class="ic-sc-token-select" ${attrs}>` +
          `<option value="">${defDisp !== "" ? `Default (${esc(defDisp)})` : (isInherited ? esc(effVal) : "Select…")}</option>` +
          `<option value="true"${rawVal === "true" ? " selected" : ""}>true</option>` +
          `<option value="false"${rawVal === "false" ? " selected" : ""}>false</option></select></span>`;
      }
      const choices = (Array.isArray(f.choices) && f.choices.length ? f.choices : (Array.isArray(pm.choices) ? pm.choices : []));
      if (f.kind === "choice" || choices.length > 0) {
        const cleanDef = rawDefaultValue(f.default);
        const defChoice = choices.find((c) => String(c.value) === cleanDef || String(c.value) === String(effVal) || String(c.label) === defDisp);
        const unsetLabel = defChoice
          ? `${defChoice.label} (default)`
          : (defDisp !== "" ? defDisp : (isInherited ? effVal : "Select…"));
        const hasCustomRaw = hasValue(rawVal) && !choices.some((c) => String(c.value) === String(rawVal));
        const optsHtml = `<option value="">${esc(unsetLabel)}</option>` +
          choices.map((c) => `<option value="${esc(c.value)}"${String(rawVal) === String(c.value) ? " selected" : ""}>${esc(c.label)}</option>`).join("") +
          (hasCustomRaw ? `<option value="${esc(rawVal)}" selected>${esc(rawVal)}</option>` : "");
        return `<span class="ic-sc-token-wrap${hasValue(rawVal) ? "" : " ic-sc-token-empty"}" data-field-wrap="in:${esc(f.name)}" data-field-kind="${esc(f.kind)}" data-default-val="${esc(defChoice?.value ?? defDisp)}" title="${esc(fullTip)}"><select class="ic-sc-token-select" ${attrs}>${optsHtml}</select></span>`;
      }
      if (isSlider) {
        const min = f.minimum !== undefined && f.minimum !== null ? Number(f.minimum) : 0;
        const max = f.maximum !== undefined && f.maximum !== null ? Number(f.maximum) : 1;
        const step = pm.step !== undefined && pm.step !== null ? Number(pm.step) : (f.step !== undefined && f.step !== null ? Number(f.step) : 0.05);
        const rLabels = pm.range_labels || f.range_labels || {};
        const minLbl = rLabels.min || `${min.toFixed(1)} (Min)`;
        const maxLbl = rLabels.max || `${max.toFixed(1)} (Max)`;
        const resetTarget = defDisp !== "" ? defDisp : formatSliderValue(min);
        const numRaw = hasValue(rawVal) ? rawVal : (isInherited ? effVal : resetTarget);
        const parsedNum = Number(numRaw);
        const sliderVal = Number.isFinite(parsedNum) ? Math.max(min, Math.min(max, parsedNum)) : min;
        const srcOrigin = describeFieldSource(f.name, numRaw, resolved, Boolean(f.required));
        const srcChipHtml = `<button type="button" class="ic-src-chip ${srcOrigin.cls}" data-open-var="in:${esc(f.name)}" data-var-kind="${esc(f.kind)}" title="${esc(srcOrigin.title)} - click to choose value source">` +
          `<span aria-hidden="true">${srcOrigin.icon}</span><span>${esc(srcOrigin.label)}</span></button>`;
        return `<div class="ic-sc-zoom-slider" data-zoom-slider="in:${esc(f.name)}" data-zoom-default="${esc(resetTarget)}" data-zoom-min="${esc(String(min))}" data-zoom-max="${esc(String(max))}">` +
          `<div class="ic-sc-zoom-row">` +
            `<input type="range" class="ic-sc-zoom-range" data-range-for="in:${esc(f.name)}" min="${esc(String(min))}" max="${esc(String(max))}" step="${esc(String(step))}" value="${esc(String(sliderVal))}" aria-label="${esc(pm.display_name || f.label)} slider">` +
            `<span class="ic-sc-token-wrap ic-sc-zoom-num-wrap${hasValue(numRaw) ? "" : " ic-sc-token-empty"}" data-field-wrap="in:${esc(f.name)}" data-field-kind="${esc(f.kind)}" data-field-req="${f.required ? "1" : "0"}" data-default-val="${esc(defDisp)}" data-inherited-val="${isInherited ? esc(effVal) : ""}" title="${esc(fullTip)}">` +
              `<input type="text" class="ic-sc-token-input ic-sc-zoom-num" inputmode="decimal" ${attrs} value="${esc(numRaw)}" placeholder="${esc(ph || resetTarget)}">` +
              `<span class="ic-sc-var-badge" hidden><span class="ic-sc-var-kind-tag"></span><span class="ic-sc-var-text"></span><button type="button" class="ic-sc-var-clear" data-clear-var="in:${esc(f.name)}" title="Remove variable" aria-label="Remove variable">×</button></span>` +
            `</span>` +
            `<button type="button" class="ic-btn-xs ic-sc-zoom-reset" data-zoom-reset="in:${esc(f.name)}" title="Reset to default (${esc(resetTarget)})">Reset</button>` +
          `</div>` +
          `<div class="ic-sc-zoom-labels"><span>${esc(minLbl)}</span><span>${esc(maxLbl)}</span></div>` +
          `<div class="ic-sc-zoom-meta">${srcChipHtml}<button type="button" class="ic-sc-var-btn" data-open-var="in:${esc(f.name)}" data-var-kind="${esc(f.kind)}" title="Choose value source or Magic Variable" aria-label="Insert variable">{x}</button></div>` +
          `<div class="ic-sc-zoom-caption">Normalised control bar fraction (0.0 to 1.0). 0.5 is halfway through the bar, not 2x optical magnification.</div>` +
        `</div>`;
      }
      const pickerSpec = pm.picker;
      const hasPicker = Boolean(pickerSpec && window.PumaPickers?.has(pickerSpec.type));
      const pickerSvg = `<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M8 14.5s4.5-4.3 4.5-8A4.5 4.5 0 1 0 3.5 6.5c0 3.7 4.5 8 4.5 8Z"/><circle cx="8" cy="6.5" r="1.5"/></svg>`;
      const pickerBtnHtml = hasPicker
        ? `<button type="button" class="ic-sc-picker-btn" data-open-picker="in:${esc(f.name)}" data-picker-type="${esc(pickerSpec.type)}" title="${esc(pickerSpec.label || "Open picker")}" aria-label="${esc(pickerSpec.label || "Open picker")}">${pickerSvg}</button>`
        : "";
      const srcOrigin = describeFieldSource(f.name, displayedVal, resolved, Boolean(f.required));
      const srcChipHtml = `<button type="button" class="ic-src-chip ${srcOrigin.cls}" data-open-var="in:${esc(f.name)}" data-var-kind="${esc(f.kind)}" title="${esc(srcOrigin.title)} — click to choose value source">` +
        `<span aria-hidden="true">${srcOrigin.icon}</span><span>${esc(srcOrigin.label)}</span></button>`;
      const isSecretInp = /(password|passcode|secret|token|pin|cookie)/i.test(f.name) && !/^\{\{[^}]+\}\}$/.test(String(displayedVal || ""));
      const jsonListAttr = isListJson ? ` data-json-list="1"` : "";
      const isTextarea = f.kind === "multiline" || isWaypoint || (f.kind === "json" && !isListJson);
      const inp = isTextarea
        ? `<textarea class="ic-sc-token-input ic-sc-token-area" ${attrs} rows="${isWaypoint ? "3" : "1"}" placeholder="${esc(ph)}">${esc(displayedVal)}</textarea>`
        : `<input type="${isSecretInp ? "password" : "text"}" class="ic-sc-token-input" inputmode="${inputMode(f.kind)}" ${attrs}${jsonListAttr} value="${esc(displayedVal)}" placeholder="${esc(ph)}"${listAttr}>`;
      const chipsHtml = isListJson && suggestions.length && RECIPIENT_FIELDS.has(f.name)
        ? renderSuggestionChipsHtml(`in:${f.name}`, suggestions)
        : "";
      const gpxExtraHtml = isGpx
        ? `<button type="button" class="ic-btn-xs ic-sc-gpx-browse" data-gpx-browse="in:${esc(f.name)}">Browse .gpx</button>` +
          `<input type="file" accept=".gpx" data-gpx-file-for="in:${esc(f.name)}" hidden>` +
          `<div class="ic-sc-field-hint" data-gpx-hint="in:${esc(f.name)}">.gpx track file on the test host. Browser selection supplies filename only.</div>`
        : "";
      const waypointHintHtml = isWaypoint
        ? `<div class="ic-sc-field-hint">&gt;= 2 waypoints, lat -90..90, lon -180..180</div>`
        : "";
      const dtHintHtml = isDt
        ? `<div class="ic-sc-field-hint">ISO-8601 date/time (e.g. 2026-12-31T10:00:00)</div>`
        : "";
      const routePauseHintHtml = f.name === "speed" && /^(start_route|update_route_speed)/.test(act?.id || "")
        ? `<div class="ic-sc-field-hint">Unit: km/h. 0 = paused at the current simulated location.</div>`
        : "";
      return `<span class="ic-sc-token-wrap${hasValue(displayedVal) ? "" : " ic-sc-token-empty"}" data-field-wrap="in:${esc(f.name)}" data-field-kind="${esc(f.kind)}" data-field-req="${f.required ? "1" : "0"}" data-default-val="${esc(isListJson ? formatJsonListForDisplay(defDisp) : defDisp)}" data-inherited-val="${isInherited ? esc(String(isListJson ? formatJsonListForDisplay(effVal) : effVal)) : ""}" title="${esc(fullTip)}">` +
        `${inp}` +
        `<span class="ic-sc-var-badge" hidden><span class="ic-sc-var-kind-tag"></span><span class="ic-sc-var-text"></span><button type="button" class="ic-sc-var-clear" data-clear-var="in:${esc(f.name)}" title="Remove variable" aria-label="Remove variable">×</button></span>` +
        `${pickerBtnHtml}` +
        `${srcChipHtml}` +
        `<button type="button" class="ic-sc-var-btn" data-open-var="in:${esc(f.name)}" data-var-kind="${esc(f.kind)}" title="Choose value source or Magic Variable" aria-label="Insert variable">{x}</button>` +
        `</span>${gpxExtraHtml}${waypointHintHtml}${dtHintHtml}${routePauseHintHtml}${chipsHtml}`;
    };

    const sentSpec = act?.presentation?.sentence || act?.sentence;
    let primaryHtml = "";
    const shownFieldNames = new Set();
    const renderRowHtml = (row, rowIdx = 0) => {
      const chunks = [];
      for (let i = 0; i < row.length; i++) {
        const seg = row[i];
        const next = row[i + 1];
        const nextText = next && next.kind === "text" ? String(next.text || "") : "";
        const nextLeadMatch = nextText.match(/^\s*([.,?!:;])(?:\s+(.*))?$/);
        const isNextPunct = Boolean(nextLeadMatch);
        let segHtml = "";
        if (seg.kind === "text") {
          let txt = String(seg.text || "");
          if (rowIdx > 0 && chunks.length === 0) txt = txt.replace(/^[.,;:]\s*/, "");
          if (txt.trim()) segHtml = `<span class="ic-sc-word">${esc(txt)}</span>`;
        } else if (seg.kind === "phone") {
          segHtml = phoneTokenHtml;
        } else if (seg.kind === "field" && fieldMap[seg.name] && !shownFieldNames.has(seg.name)) {
          shownFieldNames.add(seg.name);
          segHtml = renderInlineField(fieldMap[seg.name]) + (seg.unit ? `<span class="ic-sc-word">${esc(seg.unit)}</span>` : "");
        }
        if (!segHtml) continue;
        if (isNextPunct && nextLeadMatch) {
          const punct = nextLeadMatch[1];
          const rem = String(nextLeadMatch[2] || "").trim();
          const suppressTrailingPhonePeriod = seg.kind === "phone" && punct === ".";
          if (suppressTrailingPhonePeriod) {
            chunks.push(segHtml);
          } else {
            chunks.push(`<span class="ic-sc-tail">${segHtml}<span class="ic-sc-punct">${esc(punct)}</span></span>`);
          }
          if (rem) chunks.push(`<span class="ic-sc-word">${esc(rem)}</span>`);
          i++;
        } else {
          chunks.push(segHtml);
        }
      }
      return `<div class="ic-sc-row">${chunks.join("")}</div>`;
    };

    if (node.kind === "loop") {
      primaryHtml = `<div class="ic-sc-sentence"><div class="ic-sc-row"><span class="ic-sc-word">Repeat</span>` +
        `<span class="ic-sc-token-wrap" data-field-wrap="ctrl:count"><input type="number" class="ic-sc-token-input" min="1" max="50" name="ctrl:count" value="${Number(node.control?.count || 2)}"></span>` +
        `<span class="ic-sc-word">times.</span></div></div>`;
    } else if (node.kind === "condition") {
      primaryHtml = `<div class="ic-sc-sentence"><div class="ic-sc-row"><span class="ic-sc-word">Continue when</span>` +
        `<span class="ic-sc-token-wrap" data-field-wrap="ctrl:expression"><input type="text" class="ic-sc-token-input" name="ctrl:expression" value="${esc(node.control?.expression || "on_success")}"></span>.</div></div>`;
    } else {
      const rows = sentSpec?.rows?.length ? sentSpec.rows : sentSpec?.segments?.length ? [sentSpec.segments]
        : [[{ kind: "text", text: `${node.label} on` }, { kind: "phone" }, { kind: "text", text: "." }]];
      primaryHtml = `<div class="ic-sc-sentence">` + rows.map(renderRowHtml).join("") + `</div>`;
      const extraPrimaryNames = [...new Set([
        ...(sentSpec?.extra_primary || []),
        ...fields.filter((f) => f.required || (f.presentation?.placement || "primary") === "primary").map((f) => f.name),
      ])].filter((fn) => fieldMap[fn] && !shownFieldNames.has(fn));
      const ungroupedNames = extraPrimaryNames.filter((fn) => fieldMap[fn].presentation?.group !== "route_matching");
      const routeMatchNames = extraPrimaryNames.filter((fn) => fieldMap[fn]?.presentation?.group === "route_matching");
      const renderExtraRow = (fn) => {
        const f = fieldMap[fn];
        if (!f) return "";
        shownFieldNames.add(fn);
        const pm = f.presentation || {};
        return `<div class="ic-sc-token-row" data-primary-row="in:${esc(fn)}">` +
          `<span class="ic-sc-token-lbl" title="${esc(pm.help || "")}">${esc(pm.display_name || f.label)}</span>` +
          `${renderInlineField(f)}` +
          (pm.unit ? `<span class="ic-sc-word">${esc(pm.unit)}</span>` : "") +
          `</div>`;
      };
      if (ungroupedNames.length) {
        primaryHtml += `<div class="ic-sc-token-rows">` + ungroupedNames.map(renderExtraRow).join("") + `</div>`;
      }
      if (routeMatchNames.length) {
        const missingMatchCount = routeMatchNames.filter((fn) => !rawInputValue(node.inputs, fn).trim()).length;
        primaryHtml += `<details class="ic-sc-subgrp" data-field-group="route_matching" open>` +
          `<summary class="ic-sc-subgrp-sum">` +
          `<span>Android UI matching (required)</span>` +
          `<span id="sc-subgrp-badge" class="ic-subgrp-badge ${missingMatchCount ? "ic-subgrp-warn" : "ic-subgrp-ok"}">${missingMatchCount ? `${missingMatchCount} missing` : "Matched"}</span>` +
          `</summary>` +
          `<div class="ic-sc-subgrp-hint">` +
          `<span>Use the exact place names shown in Google Maps.</span>` +
          `<button type="button" id="sc-match-endpoints-btn" class="ic-btn-xs">Match endpoints</button>` +
          `</div>` +
          `<div class="ic-sc-token-rows">` + routeMatchNames.map(renderExtraRow).join("") + `</div>` +
          `</details>`;
      }
    }

    const remainingFields = fields.filter((f) => !shownFieldNames.has(f.name));
    const allSessFields = (app?.session_fields || []).filter(
      (field) => !resolved?.session_inputs || Object.hasOwn(resolved.session_inputs, field.name)
    );
    const missingReqSessFields = allSessFields.filter((f) =>
      f.required && f.name !== "writes_authorized" &&
      !String(Object.prototype.hasOwnProperty.call(resolved?.session_inputs || {}, f.name) ? rawInputValue(resolved.session_inputs, f.name) : rawInputValue(node.session_inputs, f.name)).trim()
    );
    const missingReqSessNames = new Set(missingReqSessFields.map((f) => f.name));
    const renderSessCtrl = (f) => {
      const rawVal = rawInputValue(node.session_inputs, f.name);
      const effVal = Object.prototype.hasOwnProperty.call(resolved?.session_inputs || {}, f.name) ? rawInputValue(resolved.session_inputs, f.name) : rawVal;
      const src = resolved?.sources?.[`session:${f.name}`];
      const isInherited = !hasValue(rawVal) && hasValue(effVal);
      const isListJson = isJsonListField(f, f.name, hasValue(rawVal) ? rawVal : effVal);
      const isPkgField = isAppPackageField(f.name, f);
      const rawShown = hasValue(rawVal) ? rawVal : (isInherited ? effVal : "");
      const shown = isListJson ? formatJsonListForDisplay(rawShown) : rawShown;
      const badge = isInherited
        ? `<span class="ic-inherit-badge">${esc(src?.label || "Inherited")}</span>`
        : "";
      const listAttr = isPkgField && appPackageDatalist
        ? ` list="ic-app-package-suggestions"`
        : (suggestions.length && (RECIPIENT_FIELDS.has(f.name) || isListJson) ? ` list="ic-recipient-suggestions"` : "");
      const jsonListAttr = isListJson ? ` data-json-list="1"` : "";
      const attrs = fieldAttributes(f, `sess:${f.name}`, f.label);
      const inheritedAttr = `data-inherited-val="${isInherited ? esc(String(isListJson ? formatJsonListForDisplay(effVal) : effVal)) : ""}"`;
      const placeholder = esc(isInherited ? "Edit to override" : (isListJson ? "e.g. Alice, Bob" : isPkgField ? "Search app name or package ID…" : `Enter ${f.label.toLowerCase()}`));
      const ctrl = f.kind === "boolean"
        ? `<select class="ic-sc-token-select" ${attrs}><option value="">${isInherited ? `Inherited (${esc(effVal)})` : "Select…"}</option>` +
          `<option value="false"${rawVal === "false" ? " selected" : ""}>false</option><option value="true"${rawVal === "true" ? " selected" : ""}>true</option></select>`
        : (f.kind === "multiline" || (f.kind === "json" && !isListJson))
          ? `<textarea class="ic-sc-token-input ic-sc-token-area" ${attrs} ${inheritedAttr} rows="1" placeholder="${placeholder}">${esc(shown)}</textarea>`
          : `<input type="text" class="ic-sc-token-input" inputmode="${inputMode(f.kind)}" ${attrs}${jsonListAttr} ${inheritedAttr} value="${esc(shown)}"${listAttr} placeholder="${placeholder}">`;
      return { badge, ctrl, isInherited };
    };
    const requiredSessHtml = missingReqSessFields.map((f) => {
      const { badge, ctrl } = renderSessCtrl(f);
      return `<div class="ic-field" data-field-wrap="sess:${esc(f.name)}"><label>${esc(f.label)} * ${badge}</label>${ctrl}</div>`;
    }).join("");
    const configuredSessFields = allSessFields
      .filter((f) =>
        !missingReqSessNames.has(f.name) &&
        ((f.required && f.name !== "writes_authorized") || (IDENTITY_SESSION_FIELDS.includes(f.name) && !fieldMap[f.name]))
      )
      .filter((f) => String(resolved?.session_inputs?.[f.name] || node.session_inputs?.[f.name] || "").trim());
    const identitySessHtml = configuredSessFields
      .map((f) => {
        const { badge, ctrl } = renderSessCtrl(f);
        return `<div class="ic-sc-token-row" data-field-wrap="sess:${esc(f.name)}"><span class="ic-sc-token-lbl">${esc(f.label)}</span><span class="ic-sc-token-wrap">${ctrl}</span>${badge}</div>`;
      }).join("");

    const needsWriteAuth = allSessFields.some((f) => f.name === "writes_authorized") &&
      String(resolved?.session_inputs?.writes_authorized || "").toLowerCase() !== "true";

    const scnDef = state.scenario.defaults || {};
    const pol = resolved?.policies || {};
    const checks = [["manual", "Operator review"], ["true", "Returns true"], ["false", "Returns false"], ["contains", "Contains text"], ["equals", "Equals text"]];

    // Determine exception-based active overrides cleanly (run policies & session only; optional action params live in More options)
    const legacyInOverrides = new Set((node.overrides || []).filter((k) => String(k).startsWith("in:")));
    const activeOverrides = new Set((node.overrides || []).filter((k) => !String(k).startsWith("in:")));
    if ((Number(node.repeat?.count || 1) > 1) || (Number(node.repeat?.delay_ms || 0) > 0)) {
      activeOverrides.add("repeat");
    }
    if (node.assertions && (node.assertions.check !== "manual" || node.assertions.target || node.assertions.expected)) {
      activeOverrides.add("assertions");
    }
    if (node.ground_truth?.tag) activeOverrides.add("gt_tag");
    if (node.target_device_id || node.target_device_role_id) activeOverrides.add("target_device_id");
    if (node.advanced?.notes) activeOverrides.add("notes");
    const identityShown = new Set(configuredSessFields.map((f) => f.name));
    const shownSessNames = new Set([...missingReqSessNames, ...identityShown]);
    for (const k of Object.keys(node.session_inputs || {})) {
      if (!shownSessNames.has(k) && hasValue(rawInputValue(node.session_inputs, k))) {
        activeOverrides.add(`sess:${k}`);
      }
    }

    const moreFieldsSetCount = remainingFields.filter((f) =>
      isOptionalFieldSet(f, rawInputValue(node.inputs, f.name))
    ).length;
    const hasLegacyMoreOverride = remainingFields.some((f) => legacyInOverrides.has(`in:${f.name}`));
    const openMoreOptions = Boolean(
      opts.expandMoreOptions
      || moreFieldsSetCount > 0
      || hasLegacyMoreOverride
      || (opts.focusField && remainingFields.some((f) => f.name === opts.focusField || `in:${f.name}` === opts.focusField)),
    );
    const moreSummaryText = moreFieldsSetCount > 0
      ? `More options · ${moreFieldsSetCount} set`
      : `More options (${remainingFields.length})`;
    const moreRowsHtml = remainingFields.map((f) => {
      const pm = f.presentation || {};
      const rawVal = rawInputValue(node.inputs, f.name);
      const isSet = isOptionalFieldSet(f, rawVal);
      const showCompactHelp = Boolean(pm.help && pm.widget !== "range_slider" && f.widget !== "range_slider" && !isGpxFileField(f) && !isWaypointField(f) && !isDatetimeField(f) && !(f.name === "speed" && /^(start_route|update_route_speed)/.test(act?.id || "")));
      return `<div class="ic-sc-more-row" data-more-row="in:${esc(f.name)}" data-field-name="${esc(f.name)}">` +
        `<div class="ic-sc-more-row-main">` +
          `<span class="ic-sc-token-lbl" title="${esc(pm.help || "")}">${esc(pm.display_name || f.label)}</span>` +
          `${renderInlineField(f)}` +
          (pm.unit ? `<span class="ic-sc-word">${esc(pm.unit)}</span>` : "") +
          `<button type="button" class="ic-btn-xs ic-sc-field-reset" data-reset-field="in:${esc(f.name)}"${isSet ? "" : " hidden"} title="Reset to default">Reset</button>` +
        `</div>` +
        (showCompactHelp ? `<div class="ic-sc-field-hint">${esc(pm.help)}</div>` : "") +
      `</div>`;
    }).join("");
    const moreOptionsHtml = remainingFields.length
      ? `<details class="ic-sc-more-options"${openMoreOptions ? " open" : ""}>` +
          `<summary id="sc-more-summary">` +
            `<span class="ic-sc-sum-left" id="sc-more-summary-text">${esc(moreSummaryText)}</span>` +
          `</summary>` +
          `<div class="ic-sc-more-list">${moreRowsHtml}</div>` +
        `</details>`
      : "";

    const buildOverrideCatalog = () => {
      const defMs = Number(scnDef.delay_before_ms ?? 0);
      const defTo = Number(scnDef.timeout_s ?? 120);
      const defAtt = Number(scnDef.max_attempts ?? 1);
      const defBack = Number(scnDef.backoff_ms ?? 500);
      const defFail = String(scnDef.on_failure || "stop");
      const defShot = Boolean(scnDef.capture_screenshot ?? true);
      const defGtl = Boolean(scnDef.record_gtl ?? true);
      const defVer = Boolean(scnDef.require_app_version ?? true);
      const failLabels = { stop: "Stop scenario", continue: "Continue other branches", skip_dependents: "Skip dependents" };
      const items = [
        { key: "delay_before_ms", group: "Timing & execution", label: "Wait before starting", inherited: `${(defMs / 1000)}s` },
        { key: "timeout_s", group: "Timing & execution", label: "Timeout", inherited: `${defTo}s` },
        { key: "max_attempts", group: "Timing & execution", label: "Retry count", inherited: `${defAtt} attempt${defAtt === 1 ? "" : "s"}` },
        { key: "backoff_ms", group: "Timing & execution", label: "Retry delay", inherited: `${defBack}ms` },
        { key: "repeat", group: "Timing & execution", label: "Repeat action", inherited: "1 time" },
        { key: "on_failure", group: "Timing & execution", label: "Failure behaviour", inherited: failLabels[defFail] || defFail },
        { key: "assertions", group: "Evidence & verification", label: "Outcome check", inherited: "Operator review" },
        { key: "capture_screenshot", group: "Evidence & verification", label: "Capture screenshot", inherited: defShot ? "Yes" : "No" },
        { key: "record_gtl", group: "Evidence & verification", label: "Record GTL log", inherited: defGtl ? "Yes" : "No" },
        { key: "gt_tag", group: "Evidence & verification", label: "Evidence tag", inherited: "None" },
        { key: "require_app_version", group: "Safety & version", label: "Enforce pinned app version", inherited: defVer ? "Yes" : "No" },
        ...(act?.requires_recipient || node.target_device_id || node.target_device_role_id ? [{ key: "target_device_id", group: "Context & profile", label: "Target phone profile", inherited: "Explicit / profile" }] : []),
        ...allSessFields.filter((f) => !missingReqSessNames.has(f.name)).map((f) => ({
          key: `sess:${f.name}`,
          group: "Account & session",
          label: f.label,
          inherited: resolved?.session_inputs?.[f.name] || "Unset",
        })),
        { key: "notes", group: "Execution notes", label: "Selector override / notes", inherited: "None" },
      ];
      return items;
    };
    const overrideCatalog = buildOverrideCatalog();

    const renderOverrideRow = (key) => {
      const removeBtn = `<button type="button" class="ic-sc-ovr-remove" data-remove-override="${esc(key)}" title="Remove override and restore inherited default" aria-label="Remove override">×</button>`;
      if (key === "delay_before_ms") {
        const curMs = activeOverrides.has("delay_before_ms") ? (node.timing?.delay_before_ms ?? pol.delay_before_ms ?? 0) : (scnDef.delay_before_ms ?? 0);
        const curSec = Math.round((Number(curMs) / 1000) * 100) / 100;
        return `<div class="ic-sc-ovr-row" data-ovr-row="delay_before_ms"><div class="ic-sc-ovr-content"><div class="ic-sc-ovr-sent">` +
          `<span>Wait</span><span class="ic-sc-token-wrap"><input type="text" class="ic-sc-token-input" inputmode="decimal" name="ovr:delay_before_s" value="${esc(String(curSec))}" aria-label="Wait seconds before starting"></span><span>seconds before starting.</span>` +
          `</div></div>${removeBtn}</div>`;
      }
      if (key === "timeout_s") {
        const curTo = activeOverrides.has("timeout_s") ? (node.timing?.timeout_s ?? pol.timeout_s ?? 120) : (scnDef.timeout_s ?? 120);
        return `<div class="ic-sc-ovr-row" data-ovr-row="timeout_s"><div class="ic-sc-ovr-content"><div class="ic-sc-ovr-sent">` +
          `<span>Allow up to</span><span class="ic-sc-token-wrap"><input type="text" class="ic-sc-token-input" inputmode="numeric" name="timeout_s" value="${esc(String(curTo))}" aria-label="Timeout seconds"></span><span>seconds.</span>` +
          `</div></div>${removeBtn}</div>`;
      }
      if (key === "max_attempts") {
        const curAtt = activeOverrides.has("max_attempts") ? (node.retry?.max_attempts ?? pol.max_attempts ?? 1) : (scnDef.max_attempts ?? 1);
        return `<div class="ic-sc-ovr-row" data-ovr-row="max_attempts"><div class="ic-sc-ovr-content"><div class="ic-sc-ovr-sent">` +
          `<span>Retry</span><span class="ic-sc-token-wrap"><input type="text" class="ic-sc-token-input" inputmode="numeric" name="max_attempts" value="${esc(String(curAtt))}" aria-label="Max retries"></span><span>time${Number(curAtt) === 1 ? "" : "s"} if unsuccessful.</span>` +
          `</div></div>${removeBtn}</div>`;
      }
      if (key === "backoff_ms") {
        const curBack = activeOverrides.has("backoff_ms") ? (node.retry?.backoff_ms ?? pol.backoff_ms ?? 500) : (scnDef.backoff_ms ?? 500);
        return `<div class="ic-sc-ovr-row" data-ovr-row="backoff_ms"><div class="ic-sc-ovr-content"><div class="ic-sc-ovr-sent">` +
          `<span>Wait</span><span class="ic-sc-token-wrap"><input type="text" class="ic-sc-token-input" inputmode="numeric" name="backoff_ms" value="${esc(String(curBack))}" aria-label="Retry backoff ms"></span><span>ms between retries.</span>` +
          `</div></div>${removeBtn}</div>`;
      }
      if (key === "repeat") {
        const curCount = activeOverrides.has("repeat") ? Math.max(1, Math.min(50, Number(node.repeat?.count ?? 1))) : 1;
        const curDelay = activeOverrides.has("repeat") ? Math.max(0, Number(node.repeat?.delay_ms ?? 0)) : 0;
        return `<div class="ic-sc-ovr-row" data-ovr-row="repeat"><div class="ic-sc-ovr-content"><div class="ic-sc-ovr-sent">` +
          `<span>Repeat</span>` +
          `<span class="ic-sc-token-wrap" data-field-wrap="repeat_count"><input type="number" class="ic-sc-token-input" min="1" max="50" inputmode="numeric" name="repeat_count" value="${esc(String(curCount))}" aria-label="Repetition count"></span>` +
          `<span>time(s), wait</span>` +
          `<span class="ic-sc-token-wrap" data-field-wrap="repeat_delay_ms"><input type="number" class="ic-sc-token-input" min="0" step="250" inputmode="numeric" name="repeat_delay_ms" value="${esc(String(curDelay))}" aria-label="Delay between repetitions (ms)"></span>` +
          `<span>ms between repetitions.</span>` +
          `</div><div class="ic-muted">Repeats this step 1–50 times. Separate from failure retries.</div>` +
          `</div>${removeBtn}</div>`;
      }
      if (key === "on_failure") {
        const curFail = activeOverrides.has("on_failure") ? (node.on_failure || pol.on_failure || "stop") : (scnDef.on_failure || "stop");
        return `<div class="ic-sc-ovr-row" data-ovr-row="on_failure"><div class="ic-sc-ovr-content"><div class="ic-sc-ovr-sent">` +
          `<span>On failure,</span><span class="ic-sc-phone-pill"><select name="on_failure" aria-label="On failure">` +
          `<option value="stop"${curFail === "stop" ? " selected" : ""}>Stop scenario</option>` +
          `<option value="continue"${curFail === "continue" ? " selected" : ""}>Continue other branches</option>` +
          `<option value="skip_dependents"${curFail === "skip_dependents" ? " selected" : ""}>Skip dependents</option>` +
          `</select></span><span>.</span>` +
          `</div></div>${removeBtn}</div>`;
      }
      if (key === "assertions") {
        const curChk = node.assertions?.check || "manual";
        const curTgt = node.assertions?.target || "";
        const curExp = node.assertions?.expected || "";
        return `<div class="ic-sc-ovr-row" data-ovr-row="assertions"><div class="ic-sc-ovr-content"><div class="ic-sc-ovr-sent">` +
          `<span>Verify using</span><span class="ic-sc-phone-pill"><select name="check" aria-label="Outcome check">${checks.map(([k, l]) => `<option value="${k}"${curChk === k ? " selected" : ""}>${esc(l)}</option>`).join("")}</select></span><span>.</span>` +
          `</div>` +
          `<div class="ic-sc-ovr-subrow" id="sc-assert-target-wrap" data-field-wrap="target"${["contains", "equals"].includes(curChk) ? "" : " hidden"}><span id="sc-assert-target-lbl">${curChk === "equals" ? "Require equals" : "Require contains"}</span>` +
          `<span class="ic-sc-token-wrap"><input type="text" class="ic-sc-token-input" name="target" value="${esc(curTgt)}" placeholder="Enter expected text"></span></div>` +
          `<div class="ic-sc-ovr-subrow" id="sc-assert-expected-wrap"><span>Note:</span>` +
          `<span class="ic-sc-token-wrap"><input type="text" class="ic-sc-token-input" name="expected" value="${esc(curExp)}" placeholder="Describe expected evidence (optional)"></span></div>` +
          `<div id="sc-check-note" class="ic-muted"></div>` +
          `</div>${removeBtn}</div>`;
      }
      if (key === "capture_screenshot") {
        const curShot = activeOverrides.has("capture_screenshot") ? Boolean(node.ground_truth?.capture_screenshot) : Boolean(scnDef.capture_screenshot ?? true);
        return `<div class="ic-sc-ovr-row" data-ovr-row="capture_screenshot"><div class="ic-sc-ovr-content"><label class="ic-field-inline"><input type="checkbox" name="capture_screenshot"${curShot ? " checked" : ""}> Capture screenshot after action</label></div>${removeBtn}</div>`;
      }
      if (key === "record_gtl") {
        const curGtl = activeOverrides.has("record_gtl") ? Boolean(node.ground_truth?.record_gtl) : Boolean(scnDef.record_gtl ?? true);
        return `<div class="ic-sc-ovr-row" data-ovr-row="record_gtl"><div class="ic-sc-ovr-content"><label class="ic-field-inline"><input type="checkbox" name="record_gtl"${curGtl ? " checked" : ""}> Record ground-truth log (GTL)</label></div>${removeBtn}</div>`;
      }
      if (key === "gt_tag") {
        return `<div class="ic-sc-ovr-row" data-ovr-row="gt_tag"><div class="ic-sc-ovr-content"><div class="ic-sc-ovr-sent"><span>Tag evidence as</span>` +
          `<span class="ic-sc-token-wrap"><input type="text" class="ic-sc-token-input" name="gt_tag" value="${esc(node.ground_truth?.tag || "")}" placeholder="Enter evidence tag"></span><span>.</span>` +
          `</div></div>${removeBtn}</div>`;
      }
      if (key === "require_app_version") {
        const curVer = activeOverrides.has("require_app_version") ? (node.preconditions?.require_app_version !== false) : Boolean(scnDef.require_app_version ?? true);
        return `<div class="ic-sc-ovr-row" data-ovr-row="require_app_version"><div class="ic-sc-ovr-content"><label class="ic-field-inline"><input type="checkbox" name="require_app_version"${curVer ? " checked" : ""}> Enforce pinned app version</label></div>${removeBtn}</div>`;
      }
      if (key === "target_device_id") {
        return `<div class="ic-sc-ovr-row" data-ovr-row="target_device_id"><div class="ic-sc-ovr-content"><div class="ic-sc-ovr-sent"><span>Recipient profile from</span>` +
          `<span class="ic-sc-phone-pill"><select name="target_device_id" aria-label="Target phone">${tgtOpts}</select></span><span>.</span>` +
          `</div></div>${removeBtn}</div>`;
      }
      if (key === "notes") {
        return `<div class="ic-sc-ovr-row" data-ovr-row="notes"><div class="ic-sc-ovr-content"><div class="ic-field"><label>Selector override / execution notes</label><textarea name="notes" rows="2" placeholder="Enter selector notes or execution override">${esc(node.advanced?.notes || "")}</textarea></div></div>${removeBtn}</div>`;
      }
      if (key.startsWith("in:")) {
        const fn = key.slice(3);
        const f = fieldMap[fn];
        if (!f) return "";
        const pm = f.presentation || {};
        return `<div class="ic-sc-ovr-row" data-ovr-row="${esc(key)}"><div class="ic-sc-ovr-content"><div class="ic-sc-ovr-sent">` +
          `<span>${esc(pm.display_name || f.label)}:</span>${renderInlineField(f)}${pm.unit ? `<span>${esc(pm.unit)}</span>` : ""}<span>.</span>` +
          `</div></div>${removeBtn}</div>`;
      }
      if (key.startsWith("sess:")) {
        const sn = key.slice(5);
        const sf = allSessFields.find((item) => item.name === sn);
        if (!sf) return "";
        const { ctrl } = renderSessCtrl(sf);
        return `<div class="ic-sc-ovr-row" data-ovr-row="${esc(key)}"><div class="ic-sc-ovr-content"><div class="ic-sc-ovr-sent">` +
          `<span>${esc(sf.label)}:</span><span class="ic-sc-token-wrap">${ctrl}</span>` +
          `</div></div>${removeBtn}</div>`;
      }
      return "";
    };

    const inheritedNotes = [];
    if (resolved?.profile?.account_login) {
      inheritedNotes.push(`<span class="ic-inherit-badge">Account</span> ${esc(resolved.profile.account_login)}`);
    }
    if (suggestions.some((s) => s.kind !== "approved_contact")) {
      inheritedNotes.push(`<span class="ic-inherit-badge">Recipients</span> other phones`);
    }

    const ovrCount = activeOverrides.size;
    const openAdvanced = Boolean(opts.expandAdvanced || (opts.focusField && activeOverrides.has(opts.focusField)));
    const activeOvrHtml = Array.from(activeOverrides).map(renderOverrideRow).filter(Boolean).join("");

    const buildAccountStripHtml = (resCtx) => {
      const ac = resCtx?.account_context;
      if (!ac) return "";
      const showStrip = Boolean(
        app?.requires_account || act?.requires_recipient ||
        ac.account_identifier || ac.account_display || ac.persona_name ||
        fields.some((f) => RECIPIENT_FIELDS.has(f.name))
      );
      if (!showStrip) return "";
      const acctText = ac.account_display && ac.account_identifier && ac.account_display !== ac.account_identifier
        ? `${ac.account_display} (${ac.account_identifier})`
        : (ac.account_display || ac.account_identifier || "No account configured");
      const statusPill = ac.is_login_confirmed
        ? `<span class="ic-dev-badge ic-dev-badge-online">Login confirmed</span>`
        : (ac.account_identifier || ac.account_display)
          ? `<span class="ic-dev-badge ic-dev-badge-warn">Login unconfirmed</span>`
          : `<span class="ic-dev-badge ic-dev-badge-offline">No account</span>`;
      return `<div class="ic-sc-acct-strip" id="sc-acct-strip">` +
        `<div class="ic-sc-acct-row">` +
          `<span>From</span>` +
          (ac.persona_name ? `<span class="ic-dev-badge ic-dev-badge-persona">Persona: ${esc(ac.persona_name)}</span>` : "") +
          `<span class="ic-dev-badge ic-dev-badge-ok">${esc(acctText)}</span>` +
          statusPill +
          `<span>on <strong>${esc(ac.device_alias || "selected device")}</strong></span>` +
          (node.device_id ? `<button type="button" class="ic-sc-link-btn" data-open-dev-modal="${esc(node.device_id)}">Profile</button>` : "") +
        `</div>` +
        `<div class="ic-muted">Account and recipient suggestions inherited from ${esc(ac.device_alias || "device")} profile. ${esc(ac.non_auth_notice || "")}</div>` +
      `</div>`;
    };

    const buildRecipWarningHtml = (resCtx) => {
      const rw = resCtx?.recipient_warning;
      if (!rw) return "";
      const sug = (resCtx?.recipient_suggestions || [])[0];
      const inh = resCtx?.available_sources?.[rw.field]?.inherited;
      return `<div class="ic-sc-recip-warn" id="sc-recipient-warning" role="status">` +
        `<div><strong>Manual recipient check:</strong> ${esc(rw.message)}</div>` +
        `<div class="ic-sc-recip-warn-actions">` +
          `<button type="button" class="ic-btn-xs" data-rw-keep="1">Keep manual value</button>` +
          (sug ? `<button type="button" class="ic-btn-xs ic-btn-primary-xs" data-rw-use="${esc(rw.field)}" data-rw-val="${esc(sug.value)}">Use suggestion (${esc(sug.value)})</button>` : "") +
          (inh?.available && inh.preview ? `<button type="button" class="ic-btn-xs" data-rw-use="${esc(rw.field)}" data-rw-val="${esc(inh.preview)}">Restore inherited (${esc(inh.preview)})</button>` : "") +
        `</div>` +
      `</div>`;
    };

    const knownSessNameSet = new Set(allSessFields.map((f) => f.name));
    const actionUnavailableEntries = [
      ...Object.entries(node.inputs || {})
        .filter(([k, v]) => !Object.prototype.hasOwnProperty.call(fieldMap, k) && v !== undefined)
        .map(([k, v]) => ({ bucket: "in", key: k, value: v })),
      ...Object.entries(node.session_inputs || {})
        .filter(([k, v]) => !knownSessNameSet.has(k) && v !== undefined)
        .map(([k, v]) => ({ bucket: "sess", key: k, value: v })),
    ];
    const actionUnavailableHtml = renderUnavailableParamsHtml(actionUnavailableEntries);

    const stepDescText = String(act?.description || act?.summary || "").trim();
    const stepDescHtml = stepDescText
      ? `<p class="ic-sc-step-desc">${esc(stepDescText)}</p>`
      : "";
    const rawLimitations = Array.isArray(act?.presentation?.limitations)
      ? act.presentation.limitations
      : (Array.isArray(act?.limitations) ? act.limitations : []);
    const isSimulatedLoc = act?.simulated_location === true;
    const limitationsHtml = (isSimulatedLoc || rawLimitations.length)
      ? `<div class="ic-sc-limitations" role="note">` +
          (isSimulatedLoc ? `<div><span class="ic-sim-loc-badge" title="Simulated location (not physical travel)">Simulated location (not physical travel)</span></div>` : "") +
          (rawLimitations.length === 1
            ? `<p>${esc(rawLimitations[0])}</p>`
            : (rawLimitations.length > 1 ? `<ul>${rawLimitations.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>` : "")) +
        `</div>`
      : "";
    const rawFollowOns = Array.isArray(act?.presentation?.follow_on_actions)
      ? act.presentation.follow_on_actions
      : (Array.isArray(act?.follow_on_actions) ? act.follow_on_actions : []);
    const validFollowOns = rawFollowOns.filter((fo) =>
      fo?.app_id && fo?.action_id && state.apps[fo.app_id]?.actions?.some((a) => a.id === fo.action_id),
    );
    const followOnsHtml = validFollowOns.length
      ? `<div class="ic-sc-follow-ons" role="group" aria-label="Follow-on actions">` +
          `<span class="ic-sc-follow-ons-lbl">Next steps</span>` +
          `<div class="ic-sc-follow-ons-list">` +
            validFollowOns.map((fo) =>
              `<button type="button" class="ic-btn-xs ic-sc-follow-chip" data-follow-app="${esc(fo.app_id)}" data-follow-action="${esc(fo.action_id)}" title="${esc(fo.reason || fo.label)}">+ ${esc(fo.label)}</button>`,
            ).join("") +
          `</div>` +
        `</div>`
      : "";
    $("#node-config-form").innerHTML = `
      <div class="ic-sc-body">
        <div id="node-form-error" class="ic-form-error" hidden role="alert"></div>
        ${stepDescHtml}
        ${limitationsHtml}
        <p class="ic-inspector-help">Edit this step’s inputs, then select Apply.</p>
        <div id="sc-acct-strip-wrap">${buildAccountStripHtml(resolved)}</div>
        <div id="sc-recip-warn-wrap">${buildRecipWarningHtml(resolved)}</div>
        ${contactsDatalist}
        ${appPackageDatalist}
        ${needsWriteAuth ? `<div class="ic-sc-safety-bar" id="sc-write-auth-bar"><span>Sending to test recipients needs permission for this plan.</span><button type="button" id="sc-auth-writes-btn" class="ic-btn-xs">Allow sending</button></div><input type="hidden" id="sc-write-auth-hidden" name="sess:writes_authorized" value="">` : ""}
        ${primaryHtml}
        ${identitySessHtml ? `<div class="ic-sc-token-rows">${identitySessHtml}</div>` : ""}
        ${requiredSessHtml ? `<div class="ic-sc-req-sess">${requiredSessHtml}</div>` : ""}
        ${moreOptionsHtml}
        ${inheritedNotes.length ? `<div class="ic-sc-inherit-note">${inheritedNotes.join(" · ")} <span class="ic-muted">Edit a value to override it. Type any recipient; suggestions are optional.</span></div>` : ""}
        ${actionUnavailableHtml}
        ${node.app_id === "whatsapp" && node.action_id === "send_message" && node.target_device_id ?
          '<button type="button" id="sc-draft-reply" class="ic-btn-xs">Draft a reply</button>' : ""}
        ${followOnsHtml}

        <details class="ic-sc-details"${openAdvanced ? " open" : ""}>
          <summary class="ic-sc-details-sum">
            <span class="ic-sc-sum-left">Execution &amp; overrides</span>
            <span class="ic-sc-sum-right" id="sc-ovr-summary-badge">${ovrCount ? `<span class="ic-inherit-badge ic-override-badge">${ovrCount} override${ovrCount > 1 ? "s" : ""}</span>` : "Using defaults"}</span>
          </summary>
          <div class="ic-sc-ovr-intro">
            <span>All other settings are inherited from scenario &amp; profiles.</span>
            <button type="button" id="sc-view-inherited-btn" class="ic-sc-link-btn">View inherited</button>
          </div>
          <div id="sc-ovr-list" class="ic-sc-ovr-list">${activeOvrHtml}</div>
          <div class="ic-sc-ovr-controls">
            <button type="button" id="sc-add-ovr-btn" class="ic-sc-add-ovr-btn">+ Add override</button>
          </div>
        </details>
        ${buildStepJournalSectionHtml(node)}
      </div>

      <div class="ic-sc-actions">
        <span id="sc-foot-status" class="ic-sc-foot-note" title="Click to inspect inherited settings">${ovrCount ? `${ovrCount} override${ovrCount > 1 ? "s" : ""} active` : "Scenario defaults inherited"}</span>
        <div class="ic-sc-actions-right">
          <button type="button" id="node-cancel-btn" class="ic-btn-xs">Cancel</button>
          <button type="submit" class="ic-pill ic-pill-run">Apply</button>
        </div>
      </div>
    `;

    const form = $("#node-config-form");
    form.dataset.nodeId = nodeId;
    form._resolvedContext = resolved;
    form._activeOverrides = activeOverrides;
    form._overrideCatalog = overrideCatalog;
    form._renderOverrideRow = renderOverrideRow;
    const syncAllSourceChips = () => {
      for (const wrap of $$(".ic-sc-token-wrap[data-field-wrap^='in:']", form)) {
        const fkey = wrap.dataset.fieldWrap || "";
        const bare = fkey.slice(3);
        const inp = $(`[name="${CSS.escape(fkey)}"]`, wrap);
        const chip = $(`.ic-src-chip`, wrap) || wrap.closest("[data-zoom-slider]")?.querySelector(".ic-src-chip");
        if (!inp || !chip) continue;
        const isReq = wrap.dataset.fieldReq === "1";
        const srcOrigin = describeFieldSource(bare, inp.value, form._resolvedContext, isReq);
        const nextKey = `${srcOrigin.cls}|${srcOrigin.icon}|${srcOrigin.label}`;
        if (chip.dataset.srcKey === nextKey) continue;
        chip.dataset.srcKey = nextKey;
        chip.className = `ic-src-chip ${srcOrigin.cls}`;
        chip.title = `${srcOrigin.title} - click to choose value source`;
        const spans = chip.querySelectorAll("span");
        if (spans.length === 2) {
          spans[0].textContent = srcOrigin.icon;
          spans[1].textContent = srcOrigin.label;
        } else {
          chip.innerHTML = `<span aria-hidden="true">${srcOrigin.icon}</span><span>${esc(srcOrigin.label)}</span>`;
        }
      }
    };
    form._syncAllSourceChips = syncAllSourceChips;

    form.querySelector(`[name="device_id"]`)?.addEventListener("change", () => {
      for (const el of form.querySelectorAll("[data-inherited-val]")) {
        const inherited = el.dataset.inheritedVal || "";
        if (!inherited) continue;
        const input = el.matches("input, textarea, select") ? el : el.querySelector("input, textarea, select");
        const fname = input?.name?.replace(/^(in:|sess:)/, "") || "";
        if (RECIPIENT_FIELDS.has(fname)) continue; // Never silently alter manual/selected recipients
        if (input && input.value === inherited) {
          input.value = "";
          input.placeholder = "Uses the selected phone's account";
          delete el.dataset.inheritedVal;
        }
      }
    });

    const syncAssertionVisibility = () => {
      const checkSel = $(`[name="check"]`, form);
      if (!checkSel) return;
      const mode = checkSel.value || "manual";
      const tWrap = $("#sc-assert-target-wrap", form);
      const tLbl = $("#sc-assert-target-lbl", form);
      const note = $("#sc-check-note", form);
      if (tWrap) tWrap.hidden = !["contains", "equals"].includes(mode);
      if (tLbl) tLbl.textContent = mode === "equals" ? "Require equals" : "Require contains";
      if (note) {
        note.textContent = mode === "manual"
          ? "Completing without error marks outcome as requiring operator review."
          : (mode === "true" || mode === "false")
            ? `Outcome is verified automatically only when action returns ${mode}.`
            : `Outcome is verified automatically against the returned value.`;
      }
    };
    const syncOverrideCounters = () => {
      const count = form._activeOverrides.size;
      const badge = $("#sc-ovr-summary-badge", form);
      const foot = $("#sc-foot-status", form);
      if (badge) {
        badge.innerHTML = count
          ? `<span class="ic-inherit-badge ic-override-badge">${count} override${count > 1 ? "s" : ""}</span>`
          : "Using defaults";
      }
      if (foot) {
        foot.textContent = count ? `${count} override${count > 1 ? "s" : ""} active` : "Scenario defaults inherited";
      }
    };
    bindUnavailableParamRemoval(form);
    const bindTokenWrap = (wrap) => {
      syncMagicVarDisplay(wrap, form._resolvedContext?.variables);
      const inp = $(".ic-sc-token-input", wrap);
      if (inp) {
        inp.addEventListener("input", () => {
          const val = inp.value.trim();
          const defVal = wrap.dataset.defaultVal ?? "";
          const info = formatMagicVarInfo(val, form._resolvedContext?.variables);
          wrap.classList.toggle("ic-sc-token-empty", val === "");
          wrap.classList.toggle("ic-sc-token-override", Boolean(val && defVal !== "" && val !== defVal && !info));
          wrap.classList.remove("ic-sc-token-var", "ic-sc-token-gen");
          if (info) wrap.classList.add(info.cssClass);
          autosizeTokenInput(inp);
          form._syncAllSourceChips?.();
        });
        inp.addEventListener("blur", () => {
          syncMagicVarDisplay(wrap, form._resolvedContext?.variables);
          form._syncAllSourceChips?.();
        });
        inp.addEventListener("keydown", (kev) => {
          if (kev.key === "Enter" && inp.tagName === "INPUT") {
            kev.preventDefault();
            form.requestSubmit();
          }
        });
      }
      const badge = $(".ic-sc-var-badge", wrap);
      if (badge && inp) {
        badge.addEventListener("click", (ev) => {
          if (ev.target.closest("[data-clear-var]")) return;
          badge.hidden = true;
          inp.hidden = false;
          inp.focus();
        });
      }
    };
    form._syncAssertionVisibility = syncAssertionVisibility;
    form._syncOverrideCounters = syncOverrideCounters;
    form._bindTokenWrap = bindTokenWrap;
    form._fieldMap = fieldMap;
    form._syncRouteSubgroupBadge = () => {
      const grp = $(`details.ic-sc-subgrp[data-field-group="route_matching"]`, form);
      const badgeEl = $("#sc-subgrp-badge", form);
      if (!grp || !badgeEl) return;
      const inps = $$(".ic-sc-token-input", grp);
      const miss = inps.filter((el) => !String(el.value || "").trim()).length;
      badgeEl.className = `ic-subgrp-badge ${miss ? "ic-subgrp-warn" : "ic-subgrp-ok"}`;
      badgeEl.textContent = miss ? `${miss} missing` : "Matched";
    };
    syncAssertionVisibility();

    const syncMoreOptionsCount = () => {
      const moreRows = $$("[data-more-row]", form);
      if (!moreRows.length) return;
      let setCount = 0;
      for (const row of moreRows) {
        const fname = row.dataset.fieldName || "";
        const fdef = fieldMap[fname];
        const ctrl = $(`[name="in:${CSS.escape(fname)}"]`, row);
        const curVal = ctrl ? String(ctrl.value ?? "") : "";
        const isSet = isOptionalFieldSet(fdef, curVal);
        if (isSet) setCount += 1;
        const resetBtn = $(`[data-reset-field="in:${CSS.escape(fname)}"]`, row);
        if (resetBtn) resetBtn.hidden = !isSet;
      }
      const sumText = $("#sc-more-summary-text", form);
      if (sumText) {
        sumText.textContent = setCount > 0
          ? `More options · ${setCount} set`
          : `More options (${moreRows.length})`;
      }
    };
    form._syncMoreOptionsCount = syncMoreOptionsCount;
    form._isOptionalFieldSet = isOptionalFieldSet;
    form._rawDefaultValue = rawDefaultValue;

    const syncConditionalParams = () => {
      for (const f of fields) {
        const vw = f.presentation?.visible_when;
        if (f.required || !vw || !Array.isArray(vw.all)) continue;
        const rows = $$(`[data-primary-row="in:${CSS.escape(f.name)}"], [data-more-row="in:${CSS.escape(f.name)}"]`, form);
        if (!rows.length) continue;
        const show = vw.all.every((cond) => {
          const ctrl = $(`[name="in:${CSS.escape(cond.field)}"]`, form);
          const cur = ctrl ? String(ctrl.value ?? "") : "";
          if ("not_equals" in cond) return cur !== String(cond.not_equals);
          if ("equals" in cond) return cur === String(cond.equals);
          return true;
        });
        for (const row of rows) row.hidden = !show;
      }
    };
    syncConditionalParams();
    syncMoreOptionsCount();
    const markUserEdited = (el) => {
      if (el && el.name && el.name.startsWith("in:")) {
        el.dataset.userEdited = "1";
        delete el.dataset.resetToDefault;
      }
    };
    form.addEventListener("input", (ev) => {
      const target = ev.target;
      if (target?.dataset?.rangeFor) {
        const fkey = target.dataset.rangeFor;
        const numInp = $(`[name="${CSS.escape(fkey)}"]`, form);
        if (numInp) {
          numInp.value = formatSliderValue(target.value);
          markUserEdited(numInp);
          numInp.dispatchEvent(new Event("input", { bubbles: true }));
        }
        return;
      }
      if (target?.classList?.contains("ic-sc-zoom-num")) {
        const sliderBox = target.closest("[data-zoom-slider]");
        const rangeEl = sliderBox ? $(".ic-sc-zoom-range", sliderBox) : null;
        if (rangeEl) {
          const num = Number(target.value);
          const min = Number(sliderBox.dataset.zoomMin ?? 0);
          const max = Number(sliderBox.dataset.zoomMax ?? 1);
          if (target.value.trim() !== "" && Number.isFinite(num)) {
            rangeEl.value = String(Math.max(min, Math.min(max, num)));
          }
        }
      }
      if (ev.isTrusted) markUserEdited(target);
      syncConditionalParams();
      syncMoreOptionsCount();
    });
    form.addEventListener("change", (ev) => {
      const target = ev.target;
      if (target?.dataset?.gpxFileFor) {
        const fkey = target.dataset.gpxFileFor;
        const file = target.files?.[0];
        if (file) {
          const pathInp = $(`[name="${CSS.escape(fkey)}"]`, form);
          if (pathInp) {
            pathInp.value = file.name;
            markUserEdited(pathInp);
            pathInp.dispatchEvent(new Event("input", { bubbles: true }));
          }
          const hintEl = $(`[data-gpx-hint="${CSS.escape(fkey)}"]`, form);
          if (hintEl) {
            hintEl.textContent = `Selected "${file.name}" — browser only supplies the filename; enter the full path on the test host if needed.`;
          }
        }
        return;
      }
      if (target?.dataset?.rangeFor) {
        const fkey = target.dataset.rangeFor;
        const numInp = $(`[name="${CSS.escape(fkey)}"]`, form);
        if (numInp) {
          numInp.value = formatSliderValue(target.value);
          markUserEdited(numInp);
          numInp.dispatchEvent(new Event("change", { bubbles: true }));
        }
        return;
      }
      if (target?.name === "check") syncAssertionVisibility();
      if (target?.classList?.contains("ic-sc-token-select")) {
        target.closest(".ic-sc-token-wrap")?.classList.toggle("ic-sc-token-empty", target.value === "");
      }
      if (ev.isTrusted) markUserEdited(target);
      syncConditionalParams();
      syncMoreOptionsCount();
    });

    const devSel = $(`[name="device_id"]`, form);
    if (devSel) {
      devSel.addEventListener("change", async () => {
        const choice = readChoice(devSel, state.scenario.phone_roles);
        const devObj = state.devices.find((d) => d.id === choice.deviceId);
        const dot = $(`.ic-sc-phone-pill .ic-node-dot`, form);
        const pill = $(`.ic-sc-phone-pill`, form);
        const tip = devObj ? `${phoneDisplayName(devObj, state.devices)} · ${devObj.state === "device" ? "online" : "offline"} · ${devObj.platform === "ios" ? "UDID" : "Serial"}: ${devObj.serial || "—"}` : "Select executing phone";
        if (dot) {
          dot.className = `ic-node-dot ${devObj?.state === "device" ? "ic-dot-ok" : "ic-dot-off"}`;
          dot.title = tip;
        }
        if (pill) pill.title = tip;
        const liveInputs = {};
        for (const [k, v] of new FormData(form).entries()) {
          if (k.startsWith("in:") && String(v).trim() !== "") liveInputs[k.slice(3)] = String(v);
        }
        const clone = {...node,inputs:liveInputs};
        setNodeChoice(clone,false,choice);
        const cloneScn = {
          ...state.scenario,
          nodes: state.scenario.nodes.map((n) => (n.id === nodeId ? clone : n)),
        };
        try {
          form._resolvedContext = await api("scenarios/resolve-node", { scenario: cloneScn, node_id: nodeId });
          const stripWrap = $("#sc-acct-strip-wrap", form);
          if (stripWrap) stripWrap.innerHTML = buildAccountStripHtml(form._resolvedContext);
          const warnWrap = $("#sc-recip-warn-wrap", form);
          if (warnWrap) warnWrap.innerHTML = buildRecipWarningHtml(form._resolvedContext);
          const dl = $("#ic-recipient-suggestions", form);
          if (dl && form._resolvedContext?.recipient_suggestions) {
            dl.innerHTML = form._resolvedContext.recipient_suggestions.map((s) => `<option value="${esc(s.value)}"></option>`).join("");
          }
          form._syncAllSourceChips?.();
        } catch { /* keep previous context on network error */ }
      });
    }
    for (const wrap of $$(".ic-sc-token-wrap", form)) {
      bindTokenWrap(wrap);
    }

    card.hidden = false;
    captureNodeCardCleanSnapshot();
    const routeSubgrp = $(`details.ic-sc-subgrp[data-field-group="route_matching"]`, form);
    if (routeSubgrp) {
      form.addEventListener("input", (ev) => {
        if (routeSubgrp.contains(ev.target)) form._syncRouteSubgroupBadge?.();
      });
    }
    if (opts.focusField && !opts.preserveNewerFocus) {
      const targetInput = $(`[name="in:${CSS.escape(opts.focusField)}"]`, form) ||
        $(`[name="sess:${CSS.escape(opts.focusField)}"]`, form) ||
        $(`[name="${CSS.escape(opts.focusField)}"]`, form);
      if (targetInput) {
        const detailsParent = targetInput.closest("details.ic-sc-more-options");
        if (detailsParent) detailsParent.open = true;
        const wrap = targetInput.closest(".ic-sc-token-wrap");
        if (wrap) {
          const b = $(".ic-sc-var-badge", wrap);
          if (b) b.hidden = true;
          targetInput.hidden = false;
        }
        targetInput.focus();
      }
    }
  }

  function openOverridePicker(anchorBtn) {
    const opop = $("#override-picker-pop");
    const vp = $("#canvas-viewport");
    const form = $("#node-config-form");
    if (!opop || !vp || !form) return;
    closePopovers("override-picker-pop");

    const cat = form._overrideCatalog || [];
    const active = form._activeOverrides || new Set();
    const avail = cat.filter((item) => !active.has(item.key));

    const renderList = (query = "") => {
      const q = query.trim().toLowerCase();
      const filtered = avail.filter((item) =>
        !q || item.label.toLowerCase().includes(q) || item.group.toLowerCase().includes(q) || item.key.toLowerCase().includes(q)
      );
      const listEl = $("#ovr-picker-list", opop);
      if (!listEl) return;
      if (!filtered.length) {
        listEl.innerHTML = `<div class="ic-muted" style="padding:6px;">${avail.length ? "No matching settings." : "All settings are already overridden."}</div>`;
        return;
      }
      let lastGrp = "";
      listEl.innerHTML = filtered.map((item) => {
        const hdr = item.group !== lastGrp ? `<div class="ic-var-sec-title">${esc(item.group)}</div>` : "";
        lastGrp = item.group;
        return `${hdr}<button type="button" class="ic-var-item" data-pick-override="${esc(item.key)}">` +
          `<div class="ic-var-item-top"><strong>${esc(item.label)}</strong><span class="ic-var-type">${esc(item.inherited)}</span></div>` +
          `</button>`;
      }).join("");
    };

    opop.innerHTML = `<input type="search" id="ovr-picker-search" class="ic-ovr-search" placeholder="Search settings to override…" aria-label="Search settings to override"><div id="ovr-picker-list"></div>`;
    renderList("");
    $("#ovr-picker-search", opop)?.addEventListener("input", (ev) => renderList(ev.target.value));
    opop.onclick = (ev) => {
      const pick = ev.target.closest("[data-pick-override]");
      if (!pick) return;
      const key = pick.dataset.pickOverride;
      form._activeOverrides.add(key);
      const html = form._renderOverrideRow(key);
      const list = $("#sc-ovr-list", form);
      if (html && list) {
        list.insertAdjacentHTML("beforeend", html);
        const newRow = list.lastElementChild;
        for (const w of $$(".ic-sc-token-wrap", newRow)) form._bindTokenWrap(w);
        if (key === "assertions") form._syncAssertionVisibility();
        form._syncOverrideCounters();
        syncNodeCardDirtyIndicator();
        const firstInp = $("input,select,textarea", newRow);
        firstInp?.focus();
      }
      opop.hidden = true;
    };

    positionInspectorPopover(opop, anchorBtn);
    $("#ovr-picker-search", opop)?.focus();
  }

  function openInheritedSettingsModal(nodeId) {
    const node = state.scenario.nodes.find((n) => n.id === nodeId);
    const form = $("#node-config-form");
    const resolved = form?._resolvedContext;
    if (!node || !resolved) return;
    const app = state.apps[node.app_id];
    const pol = resolved.policies || {};
    const src = resolved.sources || {};
    const failLabels = { stop: "Stop scenario", continue: "Continue other branches", skip_dependents: "Skip dependents" };

    const rows = [
      ["Wait before starting", `${(Number(pol.delay_before_ms || 0) / 1000)} seconds`, src.delay_before_ms?.label || "Scenario default"],
      ["Timeout", `${pol.timeout_s ?? 120} seconds`, src.timeout_s?.label || "Scenario default"],
      ["Retries", `${pol.max_attempts ?? 1} attempt${pol.max_attempts === 1 ? "" : "s"} (${pol.backoff_ms ?? 500}ms interval)`, src.max_attempts?.label || "Scenario default"],
      ["On failure", failLabels[pol.on_failure] || pol.on_failure, src.on_failure?.label || "Scenario default"],
      ["Outcome check", node.assertions?.check === "manual" ? "Operator review" : (node.assertions?.check || "Operator review"), node.assertions?.check !== "manual" ? "Action override" : "Default"],
      ["Capture screenshot", pol.capture_screenshot ? "Yes" : "No", src.capture_screenshot?.label || "Scenario default"],
      ["Record GTL log", pol.record_gtl ? "Yes" : "No", src.record_gtl?.label || "Scenario default"],
      ["Enforce pinned app version", pol.require_app_version ? "Yes" : "No", src.require_app_version?.label || "Scenario default"],
    ];
    for (const sf of app?.session_fields || []) {
      const val = resolved.session_inputs?.[sf.name] || "—";
      const s = src[`session:${sf.name}`]?.label || "Profile";
      rows.push([sf.label, val, s]);
    }
    const act = app?.actions.find((a) => a.id === node.action_id);
    for (const f of act?.fields || []) {
      const pm = f.presentation || {};
      const rawInh = resolved.inputs?.[f.name] || pm.default_display || "—";
      const val = isJsonListField(f, f.name, rawInh) ? formatJsonListForDisplay(rawInh) : rawInh;
      const s = src[`in:${f.name}`]?.label || (pm.default_display ? "PUMA default" : "Unset");
      rows.push([pm.display_name || f.label, val + (pm.unit ? ` ${pm.unit}` : ""), s]);
    }

    $("#aux-dialog-title").textContent = `${node.label} — Inherited and effective settings`;
    $("#aux-dialog-body").innerHTML = `
      <p class="ic-muted">All effective values evaluated across scenario defaults, device/app profiles, and explicit action overrides.</p>
      <table class="ic-inh-table">
        <thead><tr><th>Setting</th><th>Effective value</th><th>Source</th></tr></thead>
        <tbody>${rows.map(([k, v, s]) => `<tr><td><strong>${esc(k)}</strong></td><td>${esc(v)}</td><td><span class="ic-inherit-badge">${esc(s)}</span></td></tr>`).join("")}</tbody>
      </table>
      <div class="ic-dialog-actions">
        <button type="button" id="inh-edit-defaults-btn" class="ic-btn-xs">Edit scenario &amp; profile defaults</button>
      </div>
    `;
    showAuxDialog();
    $("#inh-edit-defaults-btn")?.addEventListener("click", () => {
      closeNodeCard();
      void openDefaultsModal("", "", { backLabel: "Back to step settings", onBack: () => openInheritedSettingsModal(nodeId) });
    });
  }

  function openTechnicalInfoModal(nodeId) {
    const node = state.scenario.nodes.find((n) => n.id === nodeId);
    if (!node) return;
    if (node.kind === "blueprint") {
      const bp = node.blueprint || {};
      const snap = bp.pinned_snapshot || {};
      const stepRows = (snap.steps || []).map((st, idx) =>
        `<tr><td>${idx + 1}</td><td>${esc(st.label || st.action_id)}</td><td><span class="ic-with-logo">${appLogo(st.app_id, 14)}<code>${esc(st.app_id)}.${esc(st.action_id)}</code></span></td><td>${esc(st.role_id || "primary")}</td></tr>`
      ).join("");
      $("#aux-dialog-title").textContent = `${node.label} — Blueprint specification`;
      $("#aux-dialog-body").innerHTML = `
        <div class="ic-field"><label>Blueprint provenance &amp; version pinning</label>
          <div>Blueprint ID: <code>${esc(bp.blueprint_id || snap.id || "—")}</code> · Instance mode: <code>${esc(bp.instance_mode || "linked")}</code></div>
          <div>Version: <code>v${esc(bp.version || snap.version || "1.0")}</code> (rev ${bp.revision || snap.revision || 1})</div>
          <div>Content SHA-256: <code>${esc(bp.content_hash || snap.content_hash || "—")}</code></div>
          <div>Required capabilities: <code>${esc((snap.required_capabilities || []).join(", ") || "—")}</code></div>
        </div>
        <div class="ic-field"><label>Constituent steps (${(snap.steps || []).length})</label>
          <table class="ic-inh-table"><thead><tr><th>#</th><th>Step</th><th>PUMA Action</th><th>Role</th></tr></thead><tbody>${stepRows}</tbody></table>
        </div>
        <div class="ic-dialog-actions">
          <button type="button" id="bp-tech-export-btn" class="ic-pill">Export PUMABP1 / JSON</button>
        </div>
      `;
      showAuxDialog();
      $("#bp-tech-export-btn")?.addEventListener("click", () => {
        void openExportBlueprintModal(bp.blueprint_id || snap.id, bp.revision || 0);
      });
      return;
    }
    const app = state.apps[node.app_id];
    const act = app?.actions.find((a) => a.id === node.action_id);
    const stSpec = state.stateModels?.[node.app_id]?.actions?.[node.action_id];
    const dev = state.devices.find((d) => d.id === node.device_id);
    const out = act?.output;

    const fieldRows = (act?.fields || []).map((f) => {
      const pm = f.presentation || {};
      return `<tr><td><code>${esc(f.name)}</code></td><td>${esc(f.kind)}${f.required ? " *" : ""}</td><td>${esc(pm.category || "behavioural")} / ${esc(pm.placement || "primary")}</td><td><code>${esc(f.default ?? "—")}</code></td></tr>`;
    }).join("");

    $("#aux-dialog-title").textContent = `${node.label} — Technical information`;
    $("#aux-dialog-body").innerHTML = `
      <div class="ic-field"><label>Implementation</label>
        <div>Module: <code>${esc(app?.module || "—")}.${esc(app?.class_name || "")}</code></div>
        <div>Action ID: <code>${esc(node.action_id)}</code> · Node ID: <code>${esc(node.id)}</code></div>
        <div>Commit: <code>${esc((app?.commit || "").slice(0, 12) || "—")}</code> · App version: <code>${esc(app?.version || "—")}</code></div>
        <div>Phone: ${esc(dev?.alias || "Unassigned")} (<code>${esc(dev?.serial || "—")}</code>)</div>
      </div>
      <div class="ic-field"><label>StateGraph contract</label>
        <div>${stSpec ? `<code>${esc(stSpec.entry_state || stSpec.navigation_mode)}</code> → <code>${esc(stSpec.end_state || "—")}</code> (effect: <code>${esc(stSpec.effect)}</code>)` : "No StateGraph metadata"}</div>
      </div>
      <div class="ic-field"><label>Return / Output contract</label>
        <div>${out?.has_output ? `<strong>${esc(out.label)}</strong> (<code>${esc(out.return_type)}</code>) — ${esc(out.description || "")}` : `No typed output (<code>${esc(act?.return_type || "unknown")}</code>)`}</div>
      </div>
      ${fieldRows ? `<div class="ic-field"><label>Parameter schema</label><table class="ic-inh-table"><thead><tr><th>Python arg</th><th>Type</th><th>Presentation</th><th>Default</th></tr></thead><tbody>${fieldRows}</tbody></table></div>` : ""}
      ${node.advanced?.notes ? `<div class="ic-field"><label>Selector / execution notes</label><pre class="ic-log-pre" style="max-height:140px;">${esc(node.advanced.notes)}</pre></div>` : ""}
    `;
    showAuxDialog();
  }

  function openCardMoreMenu(anchorEl, nodeId) {
    const pop = $("#card-more-pop");
    const vp = $("#canvas-viewport");
    if (!pop || !vp) return;
    const willOpen = pop.hidden;
    closePopovers(willOpen ? "card-more-pop" : "");
    if (!willOpen) {
      $("#node-card-more")?.setAttribute("aria-expanded", "false");
      return;
    }
    pop.innerHTML = `
      <button type="button" class="ic-menu-item" data-cm-action="inherited">View inherited settings</button>
      <button type="button" class="ic-menu-item" data-cm-action="defaults">Edit scenario &amp; profile defaults</button>
      <button type="button" class="ic-menu-item" data-cm-action="tech">Technical information</button>
      <div class="ic-menu-sep"></div>
      <button type="button" class="ic-menu-item ic-menu-danger" data-cm-action="delete">Delete action</button>
    `;
    pop.onclick = (ev) => {
      const btn = ev.target.closest("[data-cm-action]");
      if (!btn) return;
      pop.hidden = true;
      $("#node-card-more")?.setAttribute("aria-expanded", "false");
      const actName = btn.dataset.cmAction;
      if (actName === "inherited") {
        openInheritedSettingsModal(nodeId);
      } else if (actName === "defaults") {
        requestCloseNodeCard(() => void openDefaultsModal());
      } else if (actName === "tech") {
        openTechnicalInfoModal(nodeId);
      } else if (actName === "delete") {
        state.selectedNodes = new Set([nodeId]);
        deleteSelected();
        closeNodeCard();
      }
    };
    positionInspectorPopover(pop, anchorEl);
    $("#node-card-more")?.setAttribute("aria-expanded", "true");
    $("button", pop)?.focus();
  }

  return { getBlueprintParamMeta, _clonePreservedValue, openNodeConfig, openOverridePicker,
    openInheritedSettingsModal, openCardMoreMenu };
}
