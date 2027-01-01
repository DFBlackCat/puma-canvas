import {readChoice,setNodeChoice} from "/modules/phone-roles.js";
import { esc, phoneDisplayName } from "/modules/text.js";

const RECIPIENT_LIST_NAMES = new Set([
  "conversation", "recipient", "recipients", "receiver", "to", "to_chat",
  "chat_name", "chat", "contact", "peer_display", "peer_username",
  "approved_username", "username", "user", "email", "phone", "telephone",
  "phone_number", "mobile", "msisdn", "person",
]);

function isNullableField(fieldDef) {
  return Boolean(fieldDef?.nullable || fieldDef?.presentation?.nullable || fieldDef?.default === "None");
}

function isJsonListField(fieldDef, fieldName, rawVal = "") {
  if (!fieldDef || fieldDef.kind !== "json") return false;
  if (fieldDef.json_schema_kind === "waypoints") return false;
  const name = String(fieldName || "").trim();
  if (name === "recipients" || RECIPIENT_LIST_NAMES.has(name)) return true;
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

function coerceJsonListValue(raw, fieldName = "") {
  const trimmed = String(raw ?? "").trim();
  if (!trimmed) return "";
  if (/^\{\{[a-zA-Z0-9_.-]+\}\}$/.test(trimmed)) return trimmed;
  try {
    const parsed = JSON.parse(trimmed);
    if (Array.isArray(parsed)) return trimmed;
    if (parsed !== null && typeof parsed === "object") return trimmed;
    // Plain scalar literal (e.g. a phone/number) typed into a recipient list field -> wrap as string array.
    return JSON.stringify([trimmed]);
  } catch {
    const fname = String(fieldName || "");
    const items = trimmed.split(/[\n,]+/).map((s) => s.trim()).filter(Boolean)
      .map((s) => (fname.includes("index") && /^-?\d+$/.test(s)) ? Number(s) : s);
    return JSON.stringify(items);
  }
}

export function bindNodeEditorInteractions({
  $, $$, state, _clonePreservedValue, api, autosizeTokenInput, canonicalFieldNumber, closeNodeCard,
  closePopovers, getBlueprintParamMeta, openBlueprintDiffModal, openCardMoreMenu, openDeviceConfigModal,
  openInheritedSettingsModal, openOverridePicker, openVariablePicker, playSound, refreshNextCompat,
  renderCanvas, requestCloseNodeCard, scenarioDirtyFingerprint, scheduleValidation, snapshotHistory,
  spawnActionNode, syncDirtyIndicator = () => {}, syncNodeCardDirtyIndicator, toast, toggleBlueprintExpanded, validateCurrentScenario
}) {
  // Node config form submit, exception overrides, Magic Variable picker & header menu
  $("#node-card-close")?.addEventListener("click", () => requestCloseNodeCard(null, { restoreFocus: true }));
  $("#node-card").addEventListener("pointerdown", e => {
    if (!e.target.closest("[data-open-var], #sc-add-ovr-btn, #node-card-more")) closePopovers();
  });
  $("#node-card-more")?.addEventListener("click", (e) => {
    const nid = $("#node-config-form")?.dataset.nodeId;
    if (nid) openCardMoreMenu(e.currentTarget, nid);
  });
  $("#aux-dialog-close").addEventListener("click", () => {
    $("#aux-dialog")?.classList.remove("ic-dialog-wide-exec", "ic-dialog-wide-runs");
    state.inspViewLogs = false;
    const dlg = $("#aux-dialog");
    const cb = dlg?._onCancelCallback;
    if (dlg) dlg._onCancelCallback = null;
    dlg?.close();
    if (typeof cb === "function") cb();
  });
  $("#aux-dialog")?.addEventListener("cancel", (e) => {
    const dlg = $("#aux-dialog");
    const cb = dlg?._onCancelCallback;
    if (dlg) dlg._onCancelCallback = null;
    if (typeof cb === "function") {
      e.preventDefault();
      dlg.close();
      cb();
    }
  });
  $("#aux-dialog")?.addEventListener("close", () => {
    $("#aux-dialog")?.classList.remove("ic-dialog-wide-exec", "ic-dialog-wide-runs");
    state.inspViewLogs = false;
  });
  $("#export-dialog-close")?.addEventListener("click", () => {
    $("#export-run-dialog")?.close();
  });
  $("#node-config-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const form = e.target;
    const nid = form.dataset.nodeId;
    const node = state.scenario.nodes.find((n) => n.id === nid);
    if (!node) return;
    const errBox = $("#node-form-error");
    if (errBox) { errBox.hidden = true; errBox.innerHTML = ""; }
    for (const el of $$(".ic-field-error", form)) el.classList.remove("ic-field-error");

    const showFormError = (fieldName, msg, fixBtnHtml = "") => {
      delete form._afterApplyCallback;
      delete form._restoreFocusOnApply;
      if (fieldName) {
        const wrap = $(`[data-field-wrap="${CSS.escape(fieldName)}"]`, form);
        wrap?.classList.add("ic-field-error");
        const inp = $(`[name="${CSS.escape(fieldName)}"]`, form);
        if (inp) {
          const badge = wrap ? $(".ic-sc-var-badge", wrap) : null;
          if (badge) badge.hidden = true;
          inp.hidden = false;
          inp.focus();
        }
      }
      if (errBox) {
        errBox.innerHTML = `<span>${esc(msg)}</span>${fixBtnHtml}`;
        errBox.hidden = false;
      }
      playSound("alerts", "error");
    };

    const validateScalarBoundsAndChoice = (fieldKey, fdef, lbl, val, extraMeta = {}) => {
      const fkind = fdef?.kind || "text";
      const choices = extraMeta.choices ?? ((Array.isArray(fdef?.choices) && fdef.choices.length ? fdef.choices : fdef?.presentation?.choices) || []);
      const min = extraMeta.minimum !== undefined ? extraMeta.minimum : fdef?.minimum;
      const max = extraMeta.maximum !== undefined ? extraMeta.maximum : fdef?.maximum;
      if (fkind === "choice" || choices.length > 0) {
        const allowed = choices.map((c) => String(c.value)).filter(Boolean);
        if (allowed.length && !allowed.includes(val)) {
          const optLabels = choices.map((c) => `${c.label} (${c.value})`).join(", ");
          showFormError(fieldKey, `${lbl}: Choose one of: ${optLabels}.`);
          return false;
        }
      } else if (fkind === "integer") {
        if (val === "null") {
          if (isNullableField(fdef)) return true;
          showFormError(fieldKey, `${lbl}: Enter a whole number or {{variable}}.`);
          return false;
        }
        if (canonicalFieldNumber("integer", val) === null) {
          showFormError(fieldKey, `${lbl}: Enter a whole number or {{variable}}.`);
          return false;
        }
        const num = Number(val);
        const exMin = fdef?.exclusive_minimum;
        if (exMin !== undefined && exMin !== null && num <= exMin) {
          showFormError(fieldKey, `${lbl}: Enter a whole number greater than ${exMin}.`);
          return false;
        }
        if (min !== undefined && min !== null && max !== undefined && max !== null) {
          if (num < min || num > max) {
            showFormError(fieldKey, `${lbl}: Enter a whole number between ${min} and ${max}.`);
            return false;
          }
        } else if (min !== undefined && min !== null && num < min) {
          showFormError(fieldKey, `${lbl}: Enter a whole number of at least ${min}.`);
          return false;
        } else if (max !== undefined && max !== null && num > max) {
          showFormError(fieldKey, `${lbl}: Enter a whole number of at most ${max}.`);
          return false;
        }
      } else if (fkind === "number") {
        if (val === "null") {
          if (isNullableField(fdef)) return true;
          showFormError(fieldKey, `${lbl}: Enter a valid number (e.g. 1.5 or -0.12) or {{variable}}.`);
          return false;
        }
        if (canonicalFieldNumber("number", val) === null) {
          showFormError(fieldKey, `${lbl}: Enter a valid number (e.g. 1.5 or -0.12) or {{variable}}.`);
          return false;
        }
        const num = Number(val);
        const exMin = fdef?.exclusive_minimum;
        if (exMin !== undefined && exMin !== null && num <= exMin) {
          showFormError(fieldKey, `${lbl}: Enter a value greater than ${exMin}.`);
          return false;
        }
        if (min !== undefined && min !== null && max !== undefined && max !== null) {
          if (num < min || num > max) {
            showFormError(fieldKey, `${lbl}: Enter a value between ${min} and ${max}.`);
            return false;
          }
        } else if (min !== undefined && min !== null && num < min) {
          showFormError(fieldKey, `${lbl}: Enter a value of at least ${min}.`);
          return false;
        } else if (max !== undefined && max !== null && num > max) {
          showFormError(fieldKey, `${lbl}: Enter a value of at most ${max}.`);
          return false;
        }
      }
      return true;
    };

    if (node.kind === "blueprint") {
      const fdBp = new FormData(form);
      const bpCfg = node.blueprint || {};
      const snap = bpCfg.pinned_snapshot || {};
      const newRoles = { ...(bpCfg.role_bindings || {}) };
      const refs = { ...(bpCfg.scenario_role_ids || {}) };
      for (const sel of form.querySelectorAll('select[name^="bp_role:"]')) {
        const key = sel.name.slice(8), choice = readChoice(sel, state.scenario.phone_roles);
        newRoles[key] = choice.deviceId;
        if (choice.roleId) refs[key] = choice.roleId; else delete refs[key];
      }
      const newParams = {};
      const paramDefs = Object.fromEntries((snap.exposed_params || []).map((p) => [p.name, p]));
      for (const [k, raw] of fdBp.entries()) {
        if (!k.startsWith("bp_param:")) continue;
        const pname = k.slice(9);
        const val = String(raw || "").trim();
        const pdef = paramDefs[pname];
        const pLabel = pdef?.presentation?.display_name || pdef?.label || pname;
        const hasVar = /\{\{[a-zA-Z0-9_.-]+\}\}/.test(val);
        if (val !== "" && pdef && !hasVar) {
          if (pdef.kind === "url") {
            const cand = (!val.includes("://") && !/\s/.test(val)) ? `https://${val}` : val;
            try {
              const u = new URL(cand);
              if (!["http:", "https:"].includes(u.protocol) || !u.hostname) throw new Error("bad");
              newParams[pname] = cand;
            } catch {
              showFormError(k, `${pLabel}: Enter a valid HTTP(S) URL or {{variable}}.`);
              return;
            }
          } else {
            const extraMeta = getBlueprintParamMeta(pdef, snap);
            if (!validateScalarBoundsAndChoice(k, pdef, pLabel, val, extraMeta)) return;
            if (pdef.kind === "boolean" && !(val === "true" || val === "false" || (val === "null" && isNullableField(pdef)))) {
              showFormError(k, `${pLabel}: Enter true, false${isNullableField(pdef) ? ", null" : ""} or {{variable}}.`);
              return;
            }
            if (pdef.kind === "json") {
              const bpInpEl = $(`[name="${CSS.escape(k)}"]`, form);
              const isList = bpInpEl?.dataset?.jsonList === "1" || isJsonListField(pdef, pname, bpCfg.param_values?.[pname]);
              if (isList) {
                newParams[pname] = coerceJsonListValue(val, pname);
                continue;
              }
              try {
                JSON.parse(val);
              } catch {
                showFormError(k, `${pLabel}: Check the JSON format — for example, {"key": "value"} or ["item1"].`);
                return;
              }
            }
            newParams[pname] = canonicalFieldNumber(pdef.kind,val);
          }
        } else {
          newParams[pname] = val;
        }
      }
      const removedUnavail = form._removedUnavailable || new Set();
      const prevBpParams = bpCfg.param_values || {};
      const exposedParamNames = new Set((snap?.exposed_params || []).map((p) => p.name));
      const preservedBpParams = {};
      for (const [pk, pv] of Object.entries(prevBpParams)) {
        if (!exposedParamNames.has(pk) && !removedUnavail.has(`bp_param:${pk}`) && pv !== undefined) {
          preservedBpParams[pk] = _clonePreservedValue(pv);
        }
      }
      snapshotHistory();
      bpCfg.role_bindings = newRoles;
      if (Object.keys(refs).length) bpCfg.scenario_role_ids = refs; else delete bpCfg.scenario_role_ids;
      delete node.device_role_id;
      bpCfg.param_values = { ...preservedBpParams, ...newParams };
      bpCfg.repetitions = Math.max(1, Math.min(50, Number(fdBp.get("bp_reps") || 1) || 1));
      bpCfg.delay_between_ms = Math.max(0, Number(fdBp.get("bp_delay_ms") || 0) || 0);
      node.blueprint = bpCfg;
      node.device_id = newRoles[snap.roles?.[0]?.id] || "";
      const def = state.scenario.defaults || {};
      const reqVerChecked = fdBp.get("bp_require_ver") === "on";
      const onFailVal = String(fdBp.get("on_failure") || def.on_failure || "stop");
      const newOvrs = [];
      if (reqVerChecked !== Boolean(def.require_app_version ?? true)) newOvrs.push("require_app_version");
      if (onFailVal !== String(def.on_failure || "stop")) newOvrs.push("on_failure");
      node.overrides = newOvrs;
      node.preconditions = { ...(node.preconditions || {}), require_app_version: reqVerChecked };
      node.on_failure = onFailVal;
      state.lastValidation = null;
      state.nodeIssues = {};
      state.nodeFixes = {};
      const afterApply = form._afterApplyCallback;
      const restoreFoc = Boolean(form._restoreFocusOnApply);
      closeNodeCard({ restoreFocus: restoreFoc && typeof afterApply !== "function", afterApplying: typeof afterApply !== "function" });
      playSound?.("ui", "apply");
      renderCanvas();
      void validateCurrentScenario(true);
      void refreshNextCompat();
      if (typeof afterApply === "function") afterApply();
      return;
    }

    const app = state.apps[node.app_id];
    const act = app?.actions.find((a) => a.id === node.action_id);
    const fieldMap = Object.fromEntries((act?.fields || []).map((f) => [f.name, f]));
    const active = form._activeOverrides || new Set();
    const fd = new FormData(form);

    const removedUnavail = form._removedUnavailable || new Set();
    const preservedInputs = {};
    for (const [k, v] of Object.entries(node.inputs || {})) {
      if (!Object.prototype.hasOwnProperty.call(fieldMap, k) && !removedUnavail.has(`in:${k}`) && v !== undefined) {
        preservedInputs[k] = _clonePreservedValue(v);
      }
    }
    const parsedInputs = { ...preservedInputs };
    for (const [k, raw] of fd.entries()) {
      if (!k.startsWith("in:")) continue;
      const fname = k.slice(3);
      const val = String(raw).trim();
      if (val === "") continue;
      const fdef = fieldMap[fname];
      const inpEl = $(`[name="in:${CSS.escape(fname)}"]`, form);
      const isListField = Boolean(inpEl?.dataset?.jsonList === "1" || isJsonListField(fdef, fname, node.inputs?.[fname]));
      const defDisp = fdef?.presentation?.default_display !== undefined && fdef?.presentation?.default_display !== null
        ? String(fdef.presentation.default_display)
        : "";
      const wasExplicit = Object.prototype.hasOwnProperty.call(node.inputs || {}, fname);
      const userEdited = inpEl?.dataset?.userEdited === "1";
      const resetToDefault = inpEl?.dataset?.resetToDefault === "1";
      const cmpDefDisp = isListField ? formatJsonListForDisplay(defDisp) : defDisp;
      if (resetToDefault && cmpDefDisp !== "" && (val === defDisp || val === cmpDefDisp)) {
        continue;
      }
      if (!fdef?.required && !wasExplicit && !userEdited && !active.has(k) && cmpDefDisp !== "" && (val === defDisp || val === cmpDefDisp)) {
        continue;
      }
      const inheritedSrc = form._resolvedContext?.sources?.[`in:${fname}`];
      const inheritedVal = String(form._resolvedContext?.inputs?.[fname] ?? "");
      const cmpInheritedVal = isListField ? formatJsonListForDisplay(inheritedVal) : inheritedVal;
      const fromProfile = inheritedSrc && ["app_profile", "device_profile"].includes(inheritedSrc.source);
      if (!wasExplicit && !userEdited && fromProfile && (val === inheritedVal || val === cmpInheritedVal)) continue;
      const hasVar = /\{\{[a-zA-Z0-9_.-]+\}\}/.test(val);
      if (fdef && !hasVar) {
        const fLabel = fdef.presentation?.display_name || fdef.label || fname;
        if (fdef.kind === "url") {
          const pinnedBlankTab = val === "about:blank" && fname === "url_string" && node.app_id === "google_chrome"
            && node.action_id === "visit_url_new_tab" && app?.version === "157.0.8103.80"
            && app?.commit === "2692ddc896c624d12ea8f8c877948992375cb877";
          if (pinnedBlankTab) {
            parsedInputs[fname] = "about:blank";
            continue;
          }
          const cand = (!val.includes("://") && !/^(javascript|data|file|ftp|mailto|tel|about|intent|content):/i.test(val) && !/\s/.test(val))
            ? `https://${val}`
            : val;
          try {
            const u = new URL(cand);
            const host = u.hostname || "";
            if (!["http:", "https:"].includes(u.protocol) || !host || (!host.includes(".") && host !== "localhost" && !host.includes(":")) || u.username || u.password) {
              throw new Error("bad url");
            }
            if (inpEl) inpEl.value = cand;
            parsedInputs[fname] = cand;
            continue;
          } catch {
            showFormError(k, `${fLabel}: Enter an HTTP(S) URL without credentials (e.g. https://example.com or www.google.com).`);
            return;
          }
        } else if (fdef.kind === "boolean") {
          if (!(val === "true" || val === "false" || (val === "null" && isNullableField(fdef)))) {
            showFormError(k, `${fLabel}: Choose true, false${isNullableField(fdef) ? ", or null" : ""}, or {{variable}}.`);
            return;
          }
        } else if (fdef.kind === "json") {
          if (isListField) {
            parsedInputs[fname] = coerceJsonListValue(val, fname);
            continue;
          }
          try {
            JSON.parse(val);
          } catch {
            showFormError(
              k,
              `${fLabel}: Check the JSON list format — for example, ["item1"].`,
              `<button type="button" class="ic-btn-xs" data-json-fix="${esc(fname)}">Format as JSON array</button>`,
            );
            return;
          }
        } else if (!validateScalarBoundsAndChoice(k, fdef, fLabel, val)) {
          return;
        }
      }
      parsedInputs[fname] = fdef && !hasVar ? canonicalFieldNumber(fdef.kind, val) : val;
    }

    if (active.has("assertions")) {
      const assertCheck = String(fd.get("check") || "manual");
      const assertTarget = String(fd.get("target") || "").trim();
      if (["contains", "equals"].includes(assertCheck) && !assertTarget) {
        $("details.ic-sc-details", form)?.setAttribute("open", "");
        showFormError("target", `Outcome check "${assertCheck}" requires matching text.`);
        return;
      }
    }

    let repCount = 1;
    let repDelay = 0;
    if (active.has("repeat")) {
      const rawRepCount = String(fd.get("repeat_count") ?? "1").trim();
      const rawRepDelay = String(fd.get("repeat_delay_ms") ?? "0").trim();
      const parsedCount = Number(rawRepCount);
      if (!/^\d+$/.test(rawRepCount) || parsedCount < 1 || parsedCount > 50) {
        $("details.ic-sc-details", form)?.setAttribute("open", "");
        showFormError("repeat_count", "Repeat action: Enter a whole number between 1 and 50.");
        return;
      }
      const parsedDelay = Number(rawRepDelay);
      if (!/^\d+$/.test(rawRepDelay) || parsedDelay < 0) {
        $("details.ic-sc-details", form)?.setAttribute("open", "");
        showFormError("repeat_delay_ms", "Repeat delay: Enter a whole number of at least 0 ms.");
        return;
      }
      repCount = parsedCount;
      repDelay = parsedDelay;
    }

    snapshotHistory();
    setNodeChoice(node, false, readChoice(form.elements.namedItem("device_id"), state.scenario.phone_roles));
    setNodeChoice(node, true, readChoice(active.has("target_device_id") ? form.elements.namedItem("target_device_id") : null, state.scenario.phone_roles));
    node.inputs = parsedInputs;
    const previousSession = { ...(node.session_inputs || {}) };
    const knownSessNames = new Set((app?.session_fields || []).map((f) => f.name));
    node.session_inputs = {};
    for (const [sk, sv] of Object.entries(previousSession)) {
      if (!knownSessNames.has(sk) && !removedUnavail.has(`sess:${sk}`) && sv !== undefined) {
        node.session_inputs[sk] = _clonePreservedValue(sv);
      }
    }
    for (const [k, v] of fd.entries()) {
      if (k.startsWith("sess:")) {
        const name = k.slice(5);
        const val = String(v);
        if (val === "") continue;
        const src = form._resolvedContext?.sources?.[`session:${name}`];
        const inherited = String(form._resolvedContext?.session_inputs?.[name] ?? "");
        const wasExplicit = String(previousSession[name] ?? "") !== "";
        const fromProfile = src && ["app_profile", "device_profile", "scenario_default"].includes(src.source);
        if (!wasExplicit && fromProfile && val === inherited) continue;
        node.session_inputs[name] = val;
      } else if (k === "ctrl:count") {
        node.control = { ...(node.control || {}), count: Math.max(1, Number(v || 2)) };
      } else if (k === "ctrl:expression") {
        node.control = { ...(node.control || {}), expression: String(v || "on_success") };
      }
    }
    const def = state.scenario.defaults || {};
    const polKeys = ["capture_screenshot", "record_gtl", "delay_before_ms", "timeout_s", "max_attempts", "backoff_ms", "on_failure", "require_app_version"];
    node.overrides = polKeys.filter((pk) => active.has(pk));
    if (repCount > 1 || repDelay > 0) node.overrides.push("repeat");
    node.repeat = { count: repCount, delay_ms: repDelay };

    node.timing = {
      delay_before_ms: active.has("delay_before_ms")
        ? Math.max(0, Math.round((Number(fd.get("ovr:delay_before_s") || 0) || 0) * 1000))
        : Number(def.delay_before_ms ?? 0),
      timeout_s: active.has("timeout_s")
        ? Math.max(5, Math.min(600, Number(fd.get("timeout_s") || 120) || 120))
        : Number(def.timeout_s ?? 120),
    };
    node.retry = {
      max_attempts: active.has("max_attempts")
        ? Math.max(1, Math.min(5, Number(fd.get("max_attempts") || 1) || 1))
        : Number(def.max_attempts ?? 1),
      backoff_ms: active.has("backoff_ms")
        ? Math.max(0, Number(fd.get("backoff_ms") || 500) || 500)
        : Number(def.backoff_ms ?? 500),
    };
    node.on_failure = active.has("on_failure")
      ? String(fd.get("on_failure") || "stop")
      : String(def.on_failure || "stop");
    node.ground_truth = {
      capture_screenshot: active.has("capture_screenshot") ? fd.get("capture_screenshot") === "on" : Boolean(def.capture_screenshot ?? true),
      record_gtl: active.has("record_gtl") ? fd.get("record_gtl") === "on" : Boolean(def.record_gtl ?? true),
      tag: active.has("gt_tag") ? String(fd.get("gt_tag") || "") : "",
    };
    node.preconditions = {
      ...(node.preconditions || {}),
      require_app_version: active.has("require_app_version") ? fd.get("require_app_version") === "on" : Boolean(def.require_app_version ?? true),
    };
    node.assertions = active.has("assertions")
      ? {
          check: String(fd.get("check") || "manual"),
          target: String(fd.get("target") || ""),
          expected: String(fd.get("expected") || ""),
        }
      : { check: "manual", target: "", expected: "" };
    node.advanced = active.has("notes") ? { notes: String(fd.get("notes") || "") } : {};

    const afterApply = form._afterApplyCallback;
    const restoreFoc = Boolean(form._restoreFocusOnApply);
    closeNodeCard({ restoreFocus: restoreFoc && typeof afterApply !== "function", afterApplying: typeof afterApply !== "function" });
    playSound?.("ui", "apply");
    renderCanvas();
    void validateCurrentScenario(true);
    void refreshNextCompat();
    if (typeof afterApply === "function") afterApply();
  });
  $("#node-config-form").addEventListener("input", () => syncNodeCardDirtyIndicator());
  $("#node-config-form").addEventListener("change", () => syncNodeCardDirtyIndicator());
  $("#node-config-form").addEventListener("mousedown", (e) => {
    if (e.target.closest("[data-open-var]")) {
      e.preventDefault();
    }
  });
  $("#node-config-form").addEventListener("click", (e) => {
    const form = $("#node-config-form");
    if (e.target.id === "sc-draft-reply") {
      const node = state.scenario.nodes.find(n => n.id === form.dataset.nodeId);
      if (!node?.inputs?.conversation || !node.device_id || !node.target_device_id) {
        toast("Apply an exact saved contact and both test phones first.", true);
        return;
      }
      const fingerprint = scenarioDirtyFingerprint();
      const dlg = $("#aux-dialog");
      $("#aux-dialog-title").textContent = "Draft an unsent reply";
      $("#aux-dialog-body").innerHTML = '<p>Use the saved contact name on the replying phone. This adds one separate draft with no message text, sends nothing and does not assume delivery.</p>' +
        '<label for="reply-contact-label">Exact saved contact on the replying phone</label><input id="reply-contact-label" maxlength="160">' +
        '<p id="reply-draft-error" role="alert"></p><button type="button" id="reply-draft-add" class="ic-pill">Add reply to plan</button> ' +
        '<button type="button" id="reply-draft-exit" class="ic-pill">Exit</button>' +
        '<details id="thread-draft"><summary>Plan a longer thread</summary>' +
        '<p>Prepare a checklist with blank message fields and a human check after each turn. This preview cannot run and does not change the Canvas plan.</p>' +
        '<label for="thread-turns">Draft turns after the first message</label> <select id="thread-turns">' +
        '<option value="2">2</option><option value="3">3</option><option value="4">4 (maximum)</option></select> ' +
        '<button type="button" id="thread-preview" class="ic-pill">Check contacts and preview</button>' +
        '<div id="thread-preview-result" aria-live="polite"></div></details>';

      $("#reply-draft-exit").onclick = () => dlg.close();
      const threadResult = $("#thread-preview-result");
      const clearThread = () => threadResult.replaceChildren();
      $("#reply-contact-label").addEventListener("input", clearThread);
      $("#thread-turns").addEventListener("change", clearThread);
      $("#thread-preview").onclick = async (event) => {
        const button = event.currentTarget;
        const reverse = $("#reply-contact-label").value.trim();
        const turns = Number($("#thread-turns").value);
        clearThread();
        if (!reverse || !Number.isInteger(turns) || turns < 2 || turns > 4) return;
        button.disabled = true;
        try {
          const draft = await api("scenarios/reciprocal-draft", {
            sender: node.device_id, target: node.target_device_id,
            forward: node.inputs.conversation, reverse,
          });
          if (!dlg.open || !button.isConnected || !$("#thread-draft").open ||
              reverse !== $("#reply-contact-label").value.trim() ||
              turns !== Number($("#thread-turns").value)) return;
          if (fingerprint !== scenarioDirtyFingerprint()) throw new Error("The plan changed. Review the contacts again.");
          const phoneLabel = id => phoneDisplayName(state.devices.find(device => device.id === id) || {id}, state.devices);
          let rows = "";
          for (let i = 0; i < turns; i++) {
            const out = i % 2 === 0;
            const from = out ? draft.device_id : draft.target_device_id;
            const to = out ? draft.target_device_id : draft.device_id;
            const targetContact = out ? draft.inputs.conversation : node.inputs.conversation;
            rows += `<li><strong>${esc(phoneLabel(from))} → ${esc(phoneLabel(to))}</strong> · ${esc(targetContact)}
              <label for="thread-message-${i}">Draft message ${i + 1}</label>
              <input id="thread-message-${i}" maxlength="500" autocomplete="off">
              <p>Human check: Before continuing, check ${esc(phoneLabel(to))} and record what you actually observe. No outcome is assumed.</p></li>`;
          }
          const senderMarks = draft.follow_up_scope?.sender_indicators_available?.length;
          const scopeNote = senderMarks
            ? "Checks delivery/read marks shown on the sender's screen."
            : "There is no receiver check qualified for this draft.";
          threadResult.innerHTML = "<p><strong>Draft checklist only</strong> · No steps added to Canvas. Text stays here until you exit.</p><p>" +
            esc(scopeNote) + "</p><p>This thread drafts text only. The separate Send media action uses a gallery index, not a stable attachment identity.</p><ol>" + rows + '</ol><button type="button" id="thread-place" class="ic-pill">Add editable draft to Canvas</button>';
          $("#thread-place").onclick = async (event) => {
            const place = event.currentTarget;
            const messages = [...threadResult.querySelectorAll("li input")].map(el => el.value);
            place.disabled = true;
            try {
              const latest = await api("scenarios/reciprocal-draft", {
                sender: node.device_id, target: node.target_device_id, forward: node.inputs.conversation, reverse,
              });
              if (!dlg.open || !place.isConnected) return;
              if (fingerprint !== scenarioDirtyFingerprint() || !Array.isArray(draft.identity_revision) ||
                  JSON.stringify(latest.identity_revision) !== JSON.stringify(draft.identity_revision)) {
                throw new Error("The plan or a test account changed. Review the contacts again.");
              }
              const token = crypto.randomUUID();
              const pending = [], edges = [];
              let last = node.id;
              const append = (step) => {
                step.id = "n-" + crypto.randomUUID();
                step.kind = "action";
                step.app_id = "whatsapp";
                step.x = node.x + 320;
                step.y = node.y + 120 + pending.length * 116;
                step.advanced = {thread_review_only: token, thread_identity_revision: latest.identity_revision};
                edges.push({id:"e-"+crypto.randomUUID(),from:last,to:step.id,condition:"on_success"});
                last = step.id;
                pending.push(step);
              };
              const observation = (device) => append({action_id:"manual_checkpoint", device_id:device,
                label:"Check receiving phone", inputs:{instruction:"Check the receiving test phone and record what is visible. No outcome is assumed."},
                assertions:{check:"manual",expected:"Human observation required on the receiving phone."}});
              observation(node.target_device_id);
              for (let i=0;i<turns;i++) {
                const outward = i%2===0;
                const target = outward ? latest.target_device_id : latest.device_id;
                append({action_id:"send_message",label:"Draft reply",device_id:outward ? latest.device_id : latest.target_device_id,
                  target_device_id:target,inputs:{conversation:outward ? latest.inputs.conversation : node.inputs.conversation,message_text:messages[i]}});
                observation(target);
              }
              snapshotHistory();
              state.scenario.nodes.push(...pending);
              state.scenario.edges.push(...edges);
              state.scenario.groups.push({id:"grp-"+token,name:"Message thread draft",node_ids:pending.map(n=>n.id),collapsed:false});
              state.selectedNodes = new Set([pending[0].id]);
              dlg.close();
              closeNodeCard();
              renderCanvas();
              scheduleValidation(40);
            } catch (error) {
              if (place.isConnected) $("#reply-draft-error").textContent = error.message;
            } finally {
              place.disabled = false;
            }
          };
        } catch (err) {
          if (dlg.open && button.isConnected && reverse === $("#reply-contact-label").value.trim() &&
              turns === Number($("#thread-turns").value)) threadResult.textContent = err.message;
        } finally {
          button.disabled = false;
        }
      };
      $("#reply-draft-add").onclick = async () => {
        const button = $("#reply-draft-add");
        button.disabled = true;
        try {
          const draft = await api("scenarios/reciprocal-draft", {
            sender: node.device_id, target: node.target_device_id,
            forward: node.inputs.conversation, reverse: $("#reply-contact-label").value.trim(),
          });
          if (!dlg.open || !button.isConnected) return;
          if (fingerprint !== scenarioDirtyFingerprint()) throw new Error("The plan changed. Review the contacts again.");
          spawnActionNode(draft.app_id, draft.action_id, node.x + 24, node.y + 170, "", draft);
          dlg.close();
        } catch (err) {
          if (dlg.open && button.isConnected) $("#reply-draft-error").textContent = err.message;
        } finally {
          button.disabled = false;
        }
      };
      dlg.classList.remove("ic-dialog-wide-exec", "ic-dialog-wide-runs");
      if (!dlg.open) dlg.showModal();
      $("#reply-contact-label").focus();
      return;
    }
    if (e.target.id === "node-cancel-btn") {
      requestCloseNodeCard(null, { restoreFocus: true });
      return;
    }
    const openJournalBtn = e.target.closest("[data-open-step-journal]");
    if (openJournalBtn) {
      e.preventDefault();
      e.stopPropagation();
      const stepId = openJournalBtn.dataset.openStepJournal || form.dataset.nodeId || "";
      const runId = openJournalBtn.dataset.journalRunId || "";
      const nodeRunId = openJournalBtn.dataset.journalNodeRunId || "";
      window.dispatchEvent(new CustomEvent("puma:open-step-in-journal", {
        detail: { runId, stepId, nodeRunId, focusTab: "evidence" },
      }));
      return;
    }
    if (e.target.id === "sc-add-ovr-btn") {
      openOverridePicker(e.target);
      return;
    }
    if (e.target.id === "sc-view-inherited-btn" || e.target.id === "sc-foot-status") {
      if (form?.dataset.nodeId) openInheritedSettingsModal(form.dataset.nodeId);
      return;
    }
    const resetFieldBtn = e.target.closest("[data-reset-field]");
    if (resetFieldBtn) {
      const fkey = resetFieldBtn.dataset.resetField || "";
      const ctrl = fkey ? $(`[name="${CSS.escape(fkey)}"]`, form) : null;
      if (ctrl) {
        ctrl.value = "";
        delete ctrl.dataset.userEdited;
        ctrl.dataset.resetToDefault = "1";
        const sliderBox = ctrl.closest("[data-zoom-slider]");
        const rangeEl = sliderBox ? $(".ic-sc-zoom-range", sliderBox) : null;
        if (rangeEl) rangeEl.value = sliderBox.dataset.zoomMin ?? "0";
        if (ctrl.tagName === "SELECT") {
          ctrl.closest(".ic-sc-token-wrap")?.classList.add("ic-sc-token-empty");
        }
        ctrl.dispatchEvent(new Event("input", { bubbles: true }));
        ctrl.dispatchEvent(new Event("change", { bubbles: true }));
        form._syncMoreOptionsCount?.();
        form._syncAllSourceChips?.();
        syncNodeCardDirtyIndicator();
      }
      return;
    }
    const zoomResetBtn = e.target.closest("[data-zoom-reset]");
    if (zoomResetBtn) {
      const fkey = zoomResetBtn.dataset.zoomReset || "";
      const sliderBox = zoomResetBtn.closest("[data-zoom-slider]");
      const ctrl = fkey ? $(`[name="${CSS.escape(fkey)}"]`, form) : null;
      if (ctrl && sliderBox) {
        const defVal = sliderBox.dataset.zoomDefault ?? "0.0";
        const rangeEl = $(".ic-sc-zoom-range", sliderBox);
        ctrl.value = defVal;
        delete ctrl.dataset.userEdited;
        ctrl.dataset.resetToDefault = "1";
        if (rangeEl) rangeEl.value = String(Number.isFinite(Number(defVal)) ? Number(defVal) : Number(sliderBox.dataset.zoomMin ?? 0));
        ctrl.dispatchEvent(new Event("input", { bubbles: true }));
        ctrl.dispatchEvent(new Event("change", { bubbles: true }));
        form._syncMoreOptionsCount?.();
        form._syncAllSourceChips?.();
        syncNodeCardDirtyIndicator();
      }
      return;
    }
    const gpxBrowseBtn = e.target.closest("[data-gpx-browse]");
    if (gpxBrowseBtn) {
      const fkey = gpxBrowseBtn.dataset.gpxBrowse || "";
      const fileInp = fkey ? $(`[data-gpx-file-for="${CSS.escape(fkey)}"]`, form) : null;
      fileInp?.click();
      return;
    }
    const followChip = e.target.closest("[data-follow-app][data-follow-action]");
    if (followChip) {
      const curNode = state.scenario.nodes.find((n) => n.id === form.dataset.nodeId);
      const foApp = followChip.dataset.followApp || "";
      const foAct = followChip.dataset.followAction || "";
      if (curNode && foApp && foAct) {
        const devChoice = readChoice(form.elements.namedItem("device_id"), state.scenario.phone_roles);
        const outCount = (state.scenario.edges || []).filter((ed) => ed.from === curNode.id).length;
        const opts = devChoice.deviceId && devChoice.deviceId !== curNode.device_id
          ? { laneDeviceId: devChoice.deviceId }
          : {};
        const candX = Math.round(curNode.x + 340);
        let candY = Math.round(curNode.y + outCount * 124);
        const existingBoxes = (state.scenario.nodes || []).map((n) => {
          const el = $(`.ic-node[data-node-id="${CSS.escape(n.id)}"]`);
          return {
            x: Number(n.x) || 0,
            y: Number(n.y) || 0,
            w: el?.offsetWidth || 276,
            h: el?.offsetHeight || 108,
          };
        });
        const newW = 276;
        const newH = 108;
        for (let attempt = 0; attempt < 16; attempt++) {
          const collides = existingBoxes.some((b) =>
            candX < b.x + b.w + 24 &&
            candX + newW + 24 > b.x &&
            candY < b.y + b.h + 20 &&
            candY + newH + 20 > b.y
          );
          if (!collides) break;
          candY += 124;
        }
        const spawned = spawnActionNode(foApp, foAct, candX, candY, curNode.id, null, opts);
        if (spawned) {
          if (devChoice.roleId && devChoice.roleId !== spawned.device_role_id) {
            spawned.device_role_id = devChoice.roleId;
            renderCanvas();
          }
          toast(`Added "${spawned.label}" connected after this step.`);
        }
      }
      return;
    }
    const remOvr = e.target.closest("[data-remove-override]");
    if (remOvr) {
      const key = remOvr.dataset.removeOverride;
      form._activeOverrides?.delete(key);
      remOvr.closest("[data-ovr-row]")?.remove();
      form._syncOverrideCounters?.();
      syncNodeCardDirtyIndicator();
      return;
    }
    const pickerOpen = e.target.closest("[data-open-picker]");
    if (pickerOpen) {
      const fkey = pickerOpen.dataset.openPicker;
      const fname = fkey.startsWith("in:") ? fkey.slice(3) : fkey;
      const fdef = form._fieldMap?.[fname];
      const pspec = fdef?.presentation?.picker;
      const inp = $(`[name="${CSS.escape(fkey)}"]`, form);
      if (pspec && window.PumaPickers && inp) {
        const pairedValues = {};
        if (pspec.pair_fields) {
          for (const pairFname of Object.values(pspec.pair_fields)) {
            const pInp = $(`[name="in:${CSS.escape(pairFname)}"]`, form);
            pairedValues[pairFname] = pInp ? String(pInp.value || "").trim() : "";
          }
        }
        window.PumaPickers.open(pspec, {
          title: pspec.label || fdef.presentation?.display_name || fdef.label,
          initialValue: inp.value,
          pairedValues,
          api,
          esc,
          onConfirm: (res) => {
            const applyInputVal = (targetName, newVal, autoTag = false) => {
              const el = $(`[name="in:${CSS.escape(targetName)}"]`, form);
              if (!el) return;
              const wrap = el.closest(".ic-sc-token-wrap");
              const badge = wrap ? $(".ic-sc-var-badge", wrap) : null;
              if (badge) badge.hidden = true;
              el.hidden = false;
              el.value = String(newVal ?? "");
              if (autoTag) el.dataset.autoSynced = "1";
              el.dispatchEvent(new Event("input", { bubbles: true }));
            };
            const fieldsToSet = res.fields && Object.keys(res.fields).length ? res.fields : { [fname]: res.value };
            for (const [k, v] of Object.entries(fieldsToSet)) {
              applyInputVal(k, v, false);
            }
            if (pspec.sync_if_empty && res.meta) {
              for (const [targetField, metaProp] of Object.entries(pspec.sync_if_empty)) {
                const tEl = $(`[name="in:${CSS.escape(targetField)}"]`, form);
                const syncVal = String(res.meta[metaProp] || res.value || "").trim();
                if (tEl && syncVal && (!String(tEl.value || "").trim() || tEl.dataset.autoSynced === "1")) {
                  applyInputVal(targetField, syncVal, true);
                }
              }
            }
            form._syncRouteSubgroupBadge?.();
          },
        });
      }
      return;
    }
    if (e.target.id === "sc-match-endpoints-btn") {
      const orig = String($(`[name="in:origin"]`, form)?.value || "").trim();
      const dest = String($(`[name="in:destination"]`, form)?.value || "").trim();
      const fillIfEmpty = (target, val) => {
        const el = $(`[name="in:${CSS.escape(target)}"]`, form);
        if (el && val && !String(el.value || "").trim()) {
          el.value = val;
          el.dataset.autoSynced = "1";
          el.dispatchEvent(new Event("input", { bubbles: true }));
        }
      };
      fillIfEmpty("origin_suggestion", orig);
      fillIfEmpty("expected_origin", orig);
      fillIfEmpty("destination_suggestion", dest);
      fillIfEmpty("expected_destination", dest);
      form._syncRouteSubgroupBadge?.();
      return;
    }
    const varOpen = e.target.closest("[data-open-var]");
    if (varOpen) {
      e.stopPropagation();
      const curNode = state.scenario.nodes.find((n) => n.id === form.dataset.nodeId);
      openVariablePicker(varOpen, varOpen.dataset.openVar, varOpen.dataset.varKind || "text", form._resolvedContext, curNode?.app_id || "");
      return;
    }
    const openDevBtn = e.target.closest("[data-open-dev-modal]");
    if (openDevBtn) {
      e.stopPropagation();
      void openDeviceConfigModal(openDevBtn.dataset.openDevModal, "accounts");
      return;
    }
    if (e.target.closest("[data-rw-keep]")) {
      $("#sc-recipient-warning", form)?.remove();
      return;
    }
    const chipBtn = e.target.closest("[data-suggest-chip-target]");
    if (chipBtn) {
      const targetName = chipBtn.dataset.suggestChipTarget || "";
      const chipVal = formatJsonListForDisplay(chipBtn.dataset.suggestChipVal || "").trim();
      const inp = targetName ? $(`[name="${CSS.escape(targetName)}"]`, form) : null;
      if (inp && chipVal) {
        const wrap = inp.closest(".ic-sc-token-wrap");
        const badge = wrap ? $(".ic-sc-var-badge", wrap) : null;
        if (badge) badge.hidden = true;
        inp.hidden = false;
        if (inp.dataset.jsonList === "1") {
          const existing = formatJsonListForDisplay(inp.value).split(",").map((s) => s.trim()).filter(Boolean);
          if (!existing.some((x) => x.toLowerCase() === chipVal.toLowerCase())) {
            existing.push(chipVal);
          }
          inp.value = existing.join(", ");
        } else {
          inp.value = chipVal;
        }
        inp.dispatchEvent(new Event("input", { bubbles: true }));
        syncNodeCardDirtyIndicator();
      }
      return;
    }
    const rwUse = e.target.closest("[data-rw-use]");
    if (rwUse) {
      const f = rwUse.dataset.rwUse;
      const val = rwUse.dataset.rwVal || "";
      const inp = $(`[name="in:${CSS.escape(f)}"]`, form);
      if (inp) {
        inp.value = inp.dataset.jsonList === "1" ? formatJsonListForDisplay(val) : val;
        inp.dispatchEvent(new Event("input", { bubbles: true }));
      }
      $("#sc-recipient-warning", form)?.remove();
      return;
    }
    const varClear = e.target.closest("[data-clear-var]");
    if (varClear) {
      const fkey = varClear.dataset.clearVar;
      const wrap = varClear.closest(".ic-sc-token-wrap");
      const inp = wrap ? $(`[name="${CSS.escape(fkey)}"]`, wrap) : null;
      if (inp) {
        inp.value = "";
        inp.hidden = false;
        const badge = $(".ic-sc-var-badge", wrap);
        if (badge) badge.hidden = true;
        wrap.classList.remove("ic-sc-token-var", "ic-sc-token-gen");
        wrap.classList.add("ic-sc-token-empty");
        autosizeTokenInput(inp);
        inp.focus();
      }
      syncNodeCardDirtyIndicator();
      return;
    }
    if (e.target.id === "bp-card-inspect-btn") {
      toggleBlueprintExpanded(form.dataset.nodeId);
      const curNode = state.scenario.nodes.find((n) => n.id === form.dataset.nodeId);
      if (curNode?.blueprint) {
        e.target.textContent = `${curNode.blueprint.expanded ? "Collapse actions" : "Inspect actions"} (${(curNode.blueprint.pinned_snapshot?.steps || []).length})`;
      }
      return;
    }
    if (e.target.id === "bp-card-unlink-btn") {
      void (async () => {
        try {
          const unlinkedScn = await api("scenarios/unlink-blueprint", { scenario: state.scenario, node_id: form.dataset.nodeId });
          snapshotHistory();
          state.scenario = {...unlinkedScn, id: state.scenario.id, revision: state.scenario.revision};
          closeNodeCard();
          renderCanvas();
          scheduleValidation(20);
          toast("Unlinked blueprint into independent editable PUMA actions.");
        } catch (err) { toast(err.message, true); }
      })();
      return;
    }
    if (e.target.id === "bp-card-diff-btn") {
      void openBlueprintDiffModal(form.dataset.nodeId);
      return;
    }
    if (e.target.id === "bp-card-auth-writes-btn") {
      snapshotHistory();
      state.scenario.defaults = { ...(state.scenario.defaults || {}), writes_authorized: true };
      e.target.closest(".ic-sc-safety-bar")?.remove();
      syncDirtyIndicator();
      renderCanvas();
      scheduleValidation(20);
      toast("Allowed data-changing actions for this plan.");
      return;
    }
    if (e.target.id === "sc-auth-writes-btn") {
      const hid = $("#sc-write-auth-hidden", form);
      const sel = $(`[name="sess:writes_authorized"]`, form);
      if (hid) hid.value = "true";
      if (sel) sel.value = "true";
      form._activeOverrides?.add("sess:writes_authorized");
      $("#sc-write-auth-bar")?.remove();
      syncNodeCardDirtyIndicator();
      return;
    }
    const jsonFix = e.target.closest("[data-json-fix]");
    if (jsonFix) {
      const fname = jsonFix.dataset.jsonFix;
      const area = $(`[name="in:${CSS.escape(fname)}"]`, form);
      if (area) {
        area.value = coerceJsonListValue(area.value, fname);
        $("#node-form-error").hidden = true;
        syncNodeCardDirtyIndicator();
      }
    }
  });

}
