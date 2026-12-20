/**
 * Forensic Inspector renderer for PUMA Canvas x OpenVAL Journal.
 * Pure ESM, zero side effects on import, British English copy.
 */

const VALID_TABS = new Set(["record", "evidence", "values", "lineage"]);

const DEFAULT_OUTCOME_BUTTONS = [
  { key: "confirmed", label: "Confirmed", short: "Conf", tone: "good" },
  { key: "partial", label: "Partial", short: "Part", tone: "warn" },
  { key: "failed", label: "Failed", short: "Fail", tone: "bad" },
  { key: "unable_to_confirm", label: "Unable", short: "Unab", tone: "muted" },
];

const DIRECTIONS = {
  outbound: { arrow: "→", label: "Outbound", tone: "accent" },
  inbound: { arrow: "←", label: "Inbound", tone: "violet" },
  bidirectional: { arrow: "⇄", label: "Bidirectional", tone: "good" },
  local: { arrow: "●", label: "Local", tone: "slate" },
  system: { arrow: "⚙", label: "System", tone: "slate" },
};

const VERDICT_META = {
  confirmed: { label: "Confirmed", tone: "good" },
  partial: { label: "Partial", tone: "warn" },
  failed: { label: "Failed", tone: "bad" },
  unable_to_confirm: { label: "Unable", tone: "slate" },
  unreviewed: { label: "Unreviewed", tone: "accent" },
};

const TRUTH_DOMAIN_LABELS = {
  execution_reported: "Recorded by Canvas",
  observed: "Manual note",
  reviewed: "Reviewed",
  manual_observation: "Manual note",
  automated_synthesis: "Automated action",
  system_audit: "System log",
  imported_artifact: "Imported artefact",
  environmental: "Environmental",
};

const ENTRY_KIND_LABELS = {
  ...TRUTH_DOMAIN_LABELS,
  manual_activity: "Manual activity",
  lifecycle_event: "Lifecycle event",
  automated_action: "Automated action",
  entry: "Entry",
};

const RELATION_TYPE_LABELS = {
  caused_by: "Caused by",
  causes: "Causes",
  precedes: "Precedes",
  follows: "Follows",
  reply_to: "Reply to",
  supersedes: "Replaces",
  superseded_by: "Replaced by",
  amends: "Edits",
  amended_by: "Edited by",
  cites: "Cites",
  cited_by: "Cited by",
  references: "References",
  referenced_by: "Referenced by",
  linked: "Linked",
  related_to: "Related to",
  derived_from: "Derived from",
  duplicate_of: "Duplicate of",
  correlates_with: "Correlates with",
  verified_by: "Verified by",
  verifies: "Verifies",
};

function humaniseEnum(raw, labelMap, fallback) {
  const key = String(raw || "").trim().toLowerCase();
  if (!key) return fallback;
  if (Object.prototype.hasOwnProperty.call(labelMap, key)) return labelMap[key];
  const spaced = key.replace(/_/g, " ");
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

function formatTruthDomain(raw) {
  return humaniseEnum(raw, TRUTH_DOMAIN_LABELS, "Recorded by Canvas");
}

function formatCalmSource(truthDomain, origin, verdictOutcome) {
  const td = String(truthDomain || "").trim().toLowerCase();
  const verdict = String(verdictOutcome || "unreviewed").trim().toLowerCase();
  const orig = String(origin || "").trim().toLowerCase();
  // Never emit "Reviewed" when the practitioner verdict is still "unreviewed".
  if (verdict === "unreviewed" && td === "reviewed") {
    if (orig === "manual_observation") return "Manual note";
    if (orig === "system_audit") return "System log";
    if (orig === "imported_artifact") return "Imported artefact";
    if (orig === "environmental") return "Environmental";
    return "Canvas";
  }
  if (!td || td === "execution_reported") return "Canvas";
  return formatTruthDomain(td);
}

function relationDedupKey(rel, entryId) {
  if (rel?.id) return `id:${String(rel.id).trim()}`;
  const isIncoming = rel?.direction === "incoming";
  const fromId = String(rel?.from_entry_id || rel?.source_entry_id || (isIncoming ? rel?.peer_entry_id : entryId) || "").trim();
  const toId = String(rel?.to_entry_id || rel?.target_entry_id || (isIncoming ? entryId : rel?.peer_entry_id) || "").trim();
  const type = String(rel?.relation_type || "linked").trim().toLowerCase();
  return `${fromId}|${toId}|${type}`;
}

function formatEntryKind(raw) {
  return humaniseEnum(raw, ENTRY_KIND_LABELS, "Entry");
}

function formatRelationType(raw) {
  return humaniseEnum(raw, RELATION_TYPE_LABELS, "Linked");
}

const DEFAULT_SNIPPET_EXTS = new Set([".log", ".txt", ".xml", ".json", ".jsonl", ".csv"]);
const INSPECTOR_AUTO_SAVE_DEBOUNCE_MS = 1500;

const IMAGE_EXT_RE = /\.(png|jpe?g|webp|gif)$/i;
const URL_SCHEME_RE = /^[a-z][a-z0-9+.-]*:/i;
const WINDOWS_DRIVE_RE = /^[a-z]:[\\/]/i;
const SAFE_COLOR_RE = /^(?:#[0-9a-fA-F]{3,8}|rgb\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}\s*\)|rgba\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*(?:0|1|0?\.\d+)\s*\)|var\(--ov-[a-z0-9-]+\))$/;

const PENCIL_ICON_SVG = `<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11.5 2.5a1.5 1.5 0 0 1 2.12 2.12L5.5 12.74 2 13.5l.76-3.5 8.74-7.5Z"/></svg>`;

function isBareMetadataStub(ref) {
  if (!ref || typeof ref !== "object") return false;
  const k = String(ref.kind || ref.type || "").trim().toLowerCase();
  if (k !== "run" && k !== "ledger") return false;
  if (String(ref.path || ref.file_path || "").trim()) return false;
  if (String(ref.text || ref.excerpt || ref.preview || "").trim()) return false;
  const url = String(ref.url || "").trim();
  const dl = String(ref.downloadUrl || ref.download_url || "").trim();
  if (url && !isRejectedScheme(url)) return false;
  if (dl && !isRejectedScheme(dl)) return false;
  return true;
}

function formatClockOffsetLabel(offsetMs) {
  const n = Number(offsetMs);
  if (!Number.isFinite(n)) return "";
  const sign = n >= 0 ? "+" : "−";
  const abs = Math.abs(n);
  if (abs < 1000) return `${sign}${Math.round(abs)} ms`;
  if (abs < 60000) return `${sign}${(abs / 1000).toFixed(1)} s`;
  const mins = Math.floor(abs / 60000);
  const secs = Math.round((abs % 60000) / 1000);
  return `${sign}${mins}m ${secs}s`;
}

function extractRunAndLedgerMeta(entry, refs) {
  let runId = String(entry?.scenario_run_id || "").trim();
  let ledgerHead = String(entry?.ledger_head || entry?.ledger_hash || "").trim();
  let ledgerValid = null;
  if (Array.isArray(refs)) {
    for (const ref of refs) {
      if (!ref || typeof ref !== "object") continue;
      const k = String(ref.kind || ref.type || "").trim().toLowerCase();
      if (k === "run" && !runId && ref.run_id) {
        runId = String(ref.run_id).trim();
      }
      if (k === "ledger") {
        if (!ledgerHead && ref.head) ledgerHead = String(ref.head).trim();
        if (typeof ref.valid === "boolean" && ledgerValid === null) ledgerValid = ref.valid;
      }
    }
  }
  return { runId, ledgerHead, ledgerValid };
}

function saveStatusLabel(status) {
  if (status === "saving") return "Saving…";
  if (status === "saved") return "Saved";
  if (status === "error") return "Save failed";
  return "";
}

function saveStatusColorStyle(status) {
  if (status === "saved") return "color:var(--ov-good);";
  if (status === "error") return "color:var(--ov-bad);";
  return "color:var(--ov-text-muted);";
}

function fallbackEsc(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function defaultFileBasename(rawPath) {
  const parts = String(rawPath || "").split(/[\\/]/);
  return parts[parts.length - 1] || String(rawPath || "");
}

function defaultFileExt(rawPath) {
  const s = String(rawPath || "").trim().toLowerCase();
  const idx = s.lastIndexOf(".");
  return idx >= 0 ? s.slice(idx) : "";
}

function isRejectedScheme(rawPath) {
  const s = String(rawPath || "").trim();
  if (!s) return true;
  if (s.startsWith("//")) return true;
  if (URL_SCHEME_RE.test(s) && !WINDOWS_DRIVE_RE.test(s)) return true;
  return false;
}

function resolveSafeThumbUrl(rPath, safeCaptureUrl) {
  if (!rPath || isRejectedScheme(rPath)) return "";
  if (typeof safeCaptureUrl === "function") {
    try {
      const candidate = safeCaptureUrl(rPath);
      if (typeof candidate === "string" && candidate.trim()) {
        const trimmed = candidate.trim();
        if (trimmed.startsWith("/") && !trimmed.startsWith("//")) {
          return trimmed;
        }
        if (!isRejectedScheme(trimmed)) {
          return trimmed;
        }
      }
    } catch {
      // Fall back to the local journal evidence endpoint below.
    }
  }
  return `/api/journal/evidence-file?path=${encodeURIComponent(rPath)}`;
}

function safeDevColor(rawColor) {
  const s = String(rawColor || "").trim();
  return SAFE_COLOR_RE.test(s) ? s : "var(--ov-accent)";
}

function lookupMapOrObject(container, key) {
  if (!container || key === undefined || key === null || key === "") return undefined;
  if (typeof container === "function") return container(key);
  if (typeof container.get === "function") return container.get(key);
  if (typeof container === "object" && Object.prototype.hasOwnProperty.call(container, key)) {
    return container[key];
  }
  return undefined;
}

function hasInSetOrMap(container, key) {
  if (!container || key === undefined || key === null || key === "") return false;
  if (typeof container.has === "function") return Boolean(container.has(key));
  if (Array.isArray(container)) return container.includes(key);
  if (typeof container === "object" && Object.prototype.hasOwnProperty.call(container, key)) {
    return Boolean(container[key]);
  }
  return false;
}

function defaultDisplayId(entry) {
  const n = Number(entry?.seq);
  if (Number.isFinite(n) && n > 0) return `JRN-${String(Math.trunc(n)).padStart(4, "0")}`;
  const raw = String(entry?.id || "").replace(/^je-/, "");
  return `JRN-${raw.slice(0, 6).toUpperCase() || "0000"}`;
}

function defaultFormatTs(raw) {
  if (!raw) return "";
  try {
    const d = new Date(raw);
    if (Number.isNaN(d.getTime())) return String(raw);
    return d.toISOString().replace("T", " ").replace(/\.\d+Z$/, " UTC");
  } catch {
    return String(raw);
  }
}

function defaultFormatDur(ms) {
  const n = Number(ms);
  if (!Number.isFinite(n) || n <= 0) return "";
  if (n < 1000) return `${Math.round(n)} ms`;
  return `${(n / 1000).toFixed(2)} s`;
}

function executionOutcomeBadge(entry, retracted) {
  if (retracted) return { label: "Removed", tone: "bad" };
  const ro = String(entry?.run_outcome || entry?.execution_outcome || "").trim().toLowerCase();
  if (ro === "skipped" || ro === "not executed" || ro === "not_executed" || ro === "cancelled") {
    return { label: "Not run (skipped)", tone: "slate" };
  }
  if (ro === "failed" || ro === "error" || ro === "timeout") {
    return { label: "Attempted · failed", tone: "bad" };
  }
  if (ro === "inconclusive" || ro === "partial" || ro === "uncertain" || ro === "returned" || ro === "returned, unconfirmed") {
    return { label: "Ran · awaiting review", tone: "warn" };
  }
  if (ro === "passed" || ro === "completed" || ro === "succeeded" || ro === "success" || ro === "ok") {
    return { label: "Ran · passed", tone: "good" };
  }
  if (ro === "manual" || entry?.entry_kind === "manual_activity") {
    return { label: "Manual entry", tone: "violet" };
  }
  if (ro === "running" || ro === "pending") {
    return { label: "Running", tone: "accent" };
  }
  return { label: "Ran · awaiting review", tone: "warn" };
}

function practitionerVerdictBadge(outcomeKey) {
  const k = String(outcomeKey || "unreviewed").trim().toLowerCase();
  return VERDICT_META[k] || VERDICT_META.unreviewed;
}

function resolveDeviceAlias(deviceId, entry, deviceLabelById) {
  const fromMap = lookupMapOrObject(deviceLabelById, deviceId);
  if (typeof fromMap === "string" && fromMap.trim()) return fromMap.trim();
  if (fromMap && typeof fromMap === "object") {
    const objLabel = fromMap.alias || fromMap.display_label || fromMap.label || "";
    if (String(objLabel).trim()) return String(objLabel).trim();
  }
  return String(
    entry?.device_display_label
    || entry?.device_alias
    || entry?.device_label
    || deviceId
    || "",
  ).trim();
}

function collectReverseCitations(entry, entriesById) {
  const seen = new Set();
  const citations = [];
  const entryId = String(entry?.id || "");
  const rootId = String(entry?.root_entry_id || "");

  const pushUnique = (item) => {
    const peerId = String(item?.peer_entry_id || item?.source_entry_id || item?.id || "").trim();
    const relType = String(item?.relation_type || "cites").trim();
    if (!peerId || peerId === entryId) return;
    const key = `${peerId}::${relType}`;
    if (seen.has(key)) return;
    seen.add(key);
    citations.push({
      id: item?.id && item.id !== peerId ? String(item.id) : "",
      from_entry_id: String(item?.from_entry_id || item?.source_entry_id || peerId),
      to_entry_id: String(item?.to_entry_id || item?.target_entry_id || entryId),
      peer_entry_id: peerId,
      relation_type: relType,
      direction: "incoming",
      note: String(item?.note || ""),
    });
  };

  if (Array.isArray(entry?.derived_relations)) {
    for (const rel of entry.derived_relations) {
      if (rel?.direction === "incoming") pushUnique(rel);
    }
  }
  const explicit = entry?.reverse_citations || entry?.cited_by;
  if (Array.isArray(explicit)) {
    for (const c of explicit) pushUnique(c);
  }

  const iterEntries = entriesById instanceof Map
    ? entriesById.values()
    : (entriesById && typeof entriesById === "object" && typeof entriesById !== "function"
      ? Object.values(entriesById)
      : []);

  for (const other of iterEntries) {
    if (!other || typeof other !== "object") continue;
    const otherId = String(other.id || "");
    if (!otherId || otherId === entryId) continue;
    const otherRels = Array.isArray(other.derived_relations) ? other.derived_relations : [];
    for (const rel of otherRels) {
      const targetId = String(rel?.peer_entry_id || "");
      if (rel?.direction !== "incoming" && (targetId === entryId || (rootId && targetId === rootId))) {
        pushUnique({ peer_entry_id: otherId, relation_type: rel?.relation_type || "references", note: rel?.note });
      }
    }
    if (String(other.supersedes_entry_id || "") === entryId) {
      pushUnique({ peer_entry_id: otherId, relation_type: "supersedes", note: "" });
    }
  }

  return citations;
}

function normalizeEff(eff, entry) {
  const safeCall = (name, fallback) => {
    const fn = eff?.[name];
    return typeof fn === "function" ? fn(entry) : fallback;
  };
  const paramsRaw = safeCall("params", entry?.effective_parameters ?? entry?.parameters);
  const params = paramsRaw && typeof paramsRaw === "object" && !Array.isArray(paramsRaw) ? paramsRaw : {};
  return {
    outcome: String(safeCall("outcome", entry?.effective_practitioner_outcome || entry?.practitioner_outcome || "unreviewed")).toLowerCase(),
    activity: String(safeCall("activity", entry?.effective_action_label || entry?.effective_intended_activity || entry?.action_label || entry?.intended_activity || entry?.action_id || "Activity")),
    intended: String(safeCall("intended", entry?.effective_intended_activity || entry?.intended_activity || entry?.action_label || "")),
    note: String(safeCall("note", entry?.effective_note ?? entry?.practitioner_note ?? "")),
    params,
    retracted: Boolean(safeCall("retracted", entry?.effective_retracted ?? entry?.retracted)),
    retractionReason: String(safeCall("retractionReason", entry?.effective_retraction_reason || entry?.retraction_reason || "")),
    sessionId: String(safeCall("sessionId", entry?.effective_session_id ?? entry?.session_id ?? "")),
    sessionName: String(safeCall("sessionName", entry?.effective_session_name || entry?.session_name || "")),
    origin: String(safeCall("origin", entry?.effective_origin_class || entry?.origin_class || (entry?.entry_kind === "manual_activity" ? "manual_observation" : entry?.entry_kind === "lifecycle_event" ? "system_audit" : "automated_synthesis"))),
    truthDomain: String(safeCall("truthDomain", entry?.effective_truth_domain || entry?.truth_domain || "execution_reported")),
    expectedArtifact: String(safeCall("expectedArtifact", entry?.effective_expected_artifact ?? entry?.expected_artifact ?? "")),
    mediaDescriptor: String(safeCall("mediaDescriptor", entry?.effective_media_descriptor ?? entry?.media_descriptor ?? "")),
    latestRevision: Math.max(1, Number(safeCall("latestRevision", entry?.latest_revision_n || entry?.revision_n || 1))),
    displayId: String(safeCall("displayId", defaultDisplayId(entry))),
    originChip: safeCall("originChip", null),
  };
}

function originChipFromKey(originKey) {
  if (originKey === "environmental") return { label: "Env", tone: "warn" };
  if (originKey === "manual_observation") return { label: "Manual", tone: "violet" };
  if (originKey === "system_audit") return { label: "System", tone: "slate" };
  if (originKey === "imported_artifact") return { label: "Import", tone: "accent" };
  return { label: "Auto", tone: "accent" };
}

function renderNull(text = "null", esc = fallbackEsc) {
  return `<span class="ov-null-val">${esc(text)}</span>`;
}

function renderRelationButton({ esc, rel, directionArrow, entriesById, deviceLabelById, eff }) {
  const peerId = String(rel?.peer_entry_id || "").trim();
  const peer = lookupMapOrObject(entriesById, peerId);
  const peerDispId = peer
    ? (typeof eff?.displayId === "function" ? String(eff.displayId(peer)) : defaultDisplayId(peer))
    : peerId;
  const peerDevAlias = peer
    ? resolveDeviceAlias(peer.device_id, peer, deviceLabelById)
    : "";
  const relType = formatRelationType(rel?.relation_type || "linked");
  const titleParts = [relType, peerDispId];
  if (peerDevAlias) titleParts.push(peerDevAlias);
  if (rel?.note) titleParts.push(String(rel.note));
  return `
    <div class="ov-chain-item">
      <button type="button" class="ov-rel-link" data-ov-jump-entry="${esc(peerId)}" title="${esc(titleParts.join(" · "))}">
        <span class="ov-rel-arrow" aria-hidden="true">${esc(directionArrow)}</span>
        <span class="ov-pill is-violet">${esc(relType)}</span>
        <span class="ov-rel-id">${esc(peerDispId)}</span>
        ${peerDevAlias ? `<span class="ov-rel-dev">${esc(peerDevAlias)}</span>` : ""}
      </button>
      ${rel?.note ? `<div class="ov-muted-cell">${esc(rel.note)}</div>` : ""}
    </div>
  `;
}

/**
 * Choose a safe Inspector tab so an empty Evidence tab never becomes a dead default view.
 * @param {string} requestedTab
 * @param {object|null|undefined} entry
 * @returns {"record"|"evidence"|"values"|"lineage"}
 */
export function pickSmartInspectorTab(requestedTab, entry) {
  const key = String(requestedTab || "").trim().toLowerCase();
  if (!VALID_TABS.has(key)) return "record";
  if (key === "evidence") {
    const refs = Array.isArray(entry?.evidence_refs) ? entry.evidence_refs : [];
    const realRefs = refs.filter((ref) => !isBareMetadataStub(ref));
    if (realRefs.length === 0) {
      return "record";
    }
  }
  return key;
}

/**
 * Single tiny bounded auto-save controller for the active Inspector review draft.
 * Zero unbounded cache growth · zero side effects on import.
 */
export function createInspectorAutoSave({
  onAutoSave,
  debounceMs = INSPECTOR_AUTO_SAVE_DEBOUNCE_MS,
} = {}) {
  const saveFn = typeof onAutoSave === "function" ? onAutoSave : null;
  const delay = Number.isFinite(Number(debounceMs)) && Number(debounceMs) >= 0 ? Number(debounceMs) : INSPECTOR_AUTO_SAVE_DEBOUNCE_MS;

  // Bounded single-entry draft slot.
  let draft = {
    entry: null,
    entryId: "",
    outcome: "",
    note: "",
    savedOutcome: "",
    savedNote: "",
    expectedRevision: 1,
  };
  let timer = null;
  let saving = false;
  let status = ""; // "", "saving", "saved", "error"
  let boundEl = null;

  function clearTimer() {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
  }

  function paintStatus(nextStatus) {
    status = nextStatus || "";
    if (!boundEl || typeof boundEl.querySelector !== "function") return;
    const statusEl = boundEl.querySelector("[data-ov-insp-save-status]");
    if (!statusEl) return;
    const text = saveStatusLabel(status);
    statusEl.setAttribute("data-status", status);
    statusEl.textContent = text;
    statusEl.style.color = status === "saved"
      ? "var(--ov-good)"
      : (status === "error" ? "var(--ov-bad)" : "var(--ov-text-muted)");
    statusEl.hidden = !text;
  }

  let inFlightPromise = null;
  async function flush() {
    clearTimer();
    if (inFlightPromise) {
      await inFlightPromise;
    }
    if (!saveFn || !draft.entryId || saving) return false;
    // Skip no-op writes if verdict + note match already-saved values (consistent trim).
    if (draft.outcome === draft.savedOutcome && draft.note.trim() === draft.savedNote.trim()) {
      return false;
    }
    const snap = { ...draft, note: draft.note.trim() };
    saving = true;
    paintStatus("saving");
    const runPromise = (async () => {
      try {
        const saved = await saveFn({
          entry: snap.entry,
          entryId: snap.entryId,
          outcome: snap.outcome,
          note: snap.note,
          expectedRevision: snap.expectedRevision,
          isAuto: true,
        });
        if (draft.entryId === snap.entryId) {
          draft.savedOutcome = snap.outcome;
          draft.savedNote = snap.note;
          const nextRev = Number(saved?.latest_revision_n || saved?.revision_n || 0);
          if (Number.isFinite(nextRev) && nextRev >= 1) {
            draft.expectedRevision = Math.max(snap.expectedRevision, nextRev);
          } else {
            draft.expectedRevision = snap.expectedRevision + 1;
          }
          if (saved && typeof saved === "object" && String(saved.id || "") === draft.entryId) {
            draft.entry = saved;
          }
          paintStatus("saved");
        }
        return true;
      } catch {
        if (draft.entryId === snap.entryId) {
          paintStatus("error");
        }
        return false;
      } finally {
        saving = false;
        inFlightPromise = null;
      }
    })();
    inFlightPromise = runPromise;
    return runPromise;
  }

  function schedule() {
    clearTimer();
    if (!draft.entryId) return;
    if (draft.outcome === draft.savedOutcome && draft.note === draft.savedNote) {
      return;
    }
    paintStatus("");
    timer = setTimeout(() => {
      timer = null;
      void flush();
    }, delay);
  }

  function syncEntry(entry) {
    const nextId = entry?.id !== undefined && entry?.id !== null ? String(entry.id) : "";
    if (nextId !== draft.entryId) {
      if (draft.entryId) {
        void flush();
      }
      const outcome = String(entry?.effective_practitioner_outcome || entry?.practitioner_outcome || "unreviewed").toLowerCase();
      const note = String(entry?.effective_note ?? entry?.practitioner_note ?? "");
      const revRaw = Number(entry?.latest_revision_n || entry?.revision_n || 1);
      draft = {
        entry: entry || null,
        entryId: nextId,
        outcome,
        note,
        savedOutcome: outcome,
        savedNote: note,
        expectedRevision: Math.max(1, Number.isFinite(revRaw) ? revRaw : 1),
      };
      status = "";
    } else if (entry) {
      draft.entry = entry;
      const revRaw = Number(entry?.latest_revision_n || entry?.revision_n || 1);
      draft.expectedRevision = Math.max(1, Number.isFinite(revRaw) ? revRaw : 1);
    }
  }

  function onInput(e) {
    const target = e.target;
    if (!target || !target.classList || !target.classList.contains("ov-insp-review-note")) return;
    const form = target.closest?.("#ov-insp-review-form");
    if (!form || String(form.dataset?.ovEntry || "") !== draft.entryId) return;
    const hidden = form.querySelector("#ov-insp-out-val");
    if (hidden) draft.outcome = String(hidden.value || "unreviewed").toLowerCase();
    draft.note = String(target.value || "");
    schedule();
  }

  function onFocusOut(e) {
    const target = e.target;
    if (!target || !target.classList || !target.classList.contains("ov-insp-review-note")) return;
    void flush();
  }

  function onClick(e) {
    const target = e.target;
    if (!target || typeof target.closest !== "function") return;
    const outBtn = target.closest("[data-ov-insp-out]");
    if (outBtn) {
      const val = String(outBtn.getAttribute("data-ov-insp-out") || "").toLowerCase();
      if (val && draft.entryId) {
        draft.outcome = val;
        schedule();
      }
      return;
    }
    if (target.closest('[data-ov-action="toggle-inspector"]')) {
      void flush();
    }
  }

  function attach(el) {
    if (boundEl === el) return;
    if (boundEl) {
      boundEl.removeEventListener("input", onInput);
      boundEl.removeEventListener("focusout", onFocusOut);
      boundEl.removeEventListener("click", onClick);
    }
    boundEl = el || null;
    if (boundEl) {
      boundEl.addEventListener("input", onInput);
      boundEl.addEventListener("focusout", onFocusOut);
      boundEl.addEventListener("click", onClick);
    }
  }

  function destroy() {
    clearTimer();
    attach(null);
    draft = {
      entry: null,
      entryId: "",
      outcome: "",
      note: "",
      savedOutcome: "",
      savedNote: "",
      expectedRevision: 1,
    };
    status = "";
  }

  return {
    attach,
    syncEntry,
    flush,
    getStatus: () => status,
    getDraft: () => ({ entryId: draft.entryId, outcome: draft.outcome, note: draft.note }),
    destroy,
  };
}

/**
 * Render the Forensic Inspector panel.
 * Writes to `el.innerHTML` when `el` is supplied and returns the rendered HTML string.
 */
export function renderInspector(opts = {}) {
  const {
    esc = fallbackEsc,
    el = null,
    entry = null,
    tab = "record",
    moreOpen = false,
    entriesById = null,
    verifyCache = null,
    snippetCache = null,
    snippetLoading = null,
    deviceLabelById = null,
    outcomeButtons = DEFAULT_OUTCOME_BUTTONS,
    safeAppIcon = null,
    safeCaptureUrl = null,
    formatTs = defaultFormatTs,
    formatDur = defaultFormatDur,
    devColorFor = null,
    eff = null,
    snippetExts = DEFAULT_SNIPPET_EXTS,
    fileBasename = defaultFileBasename,
    fileExt = defaultFileExt,
    saveStatus = "",
    draft = null,
  } = opts;

  if (!entry) {
    const emptyHtml = `
      <div class="ov-insp-head">
        <span class="ov-insp-id">Inspector</span>
        <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-action="toggle-inspector" title="Close (\\)" aria-label="Close inspector">×</button>
      </div>
      <div class="ov-empty-state">Select a journal row to view its summary, evidence, details, and history.</div>
    `;
    if (el) el.innerHTML = emptyHtml;
    return emptyHtml;
  }

  const e = normalizeEff(eff, entry);
  const activeTab = pickSmartInspectorTab(tab, entry);
  const allRefs = Array.isArray(entry.evidence_refs) ? entry.evidence_refs : [];
  const indexedRefs = allRefs
    .map((ref, origIdx) => ({ ref, origIdx }))
    .filter(({ ref }) => !isBareMetadataStub(ref));
  const evCount = indexedRefs.length;
  const { runId: metaRunId, ledgerHead: metaLedgerHead, ledgerValid: metaLedgerValid } = extractRunAndLedgerMeta(entry, allRefs);
  const revN = e.latestRevision;
  const retracted = e.retracted;
  const buttons = Array.isArray(outcomeButtons) && outcomeButtons.length ? outcomeButtons : DEFAULT_OUTCOME_BUTTONS;
  const activeSnippetExts = snippetExts instanceof Set ? snippetExts : DEFAULT_SNIPPET_EXTS;
  const activeDraftMatches = draft && String(draft.entryId || "") === String(entry.id || "");
  const effectiveDraftOutcome = activeDraftMatches && draft.outcome ? String(draft.outcome).toLowerCase() : e.outcome;
  const effectiveDraftNote = activeDraftMatches && typeof draft.note === "string" ? draft.note : e.note;
  const currentSaveStatus = String(saveStatus || "");
  const currentSaveStatusText = saveStatusLabel(currentSaveStatus);

  let bodyHtml = "";

  if (activeTab === "record") {
    const execBadge = executionOutcomeBadge(entry, retracted);
    const verdictBadge = practitionerVerdictBadge(e.outcome);
    const sourceText = formatCalmSource(e.truthDomain, e.origin, e.outcome);
    const devId = String(entry.device_id || "");
    const devAlias = resolveDeviceAlias(devId, entry, deviceLabelById);
    const rawDevColor = typeof devColorFor === "function" ? devColorFor(devId) : "";
    const devColor = safeDevColor(rawDevColor);
    const dirKey = String(entry.data_direction || "local").toLowerCase();
    const dir = DIRECTIONS[dirKey] || DIRECTIONS.local;
    const counterpartyAlias = entry.counterparty_device_id
      ? resolveDeviceAlias(entry.counterparty_device_id, {
        device_display_label: entry.counterparty_device_label,
      }, deviceLabelById)
      : String(entry.counterparty_device_label || "");
    const appIconHtml = (typeof safeAppIcon === "function" && (entry.app_id || entry.app_name))
      ? String(safeAppIcon(entry.app_id, entry.app_name) || "")
      : "";
    const intendedText = String(e.intended || "").trim();
    const attemptedText = String(
      entry.attempted_action
      || entry.action_label
      || entry.action_id
      || e.activity
      || "",
    ).trim();
    const sameAction = Boolean(
      intendedText
      && attemptedText
      && intendedText.toLowerCase() === attemptedText.toLowerCase(),
    );
    const errorText = String(entry.error_message || "").trim();
    const observedText = String(
      entry.observed
      || entry.actual_result
      || entry.effective_observed
      || "",
    ).trim();
    const expectedText = String(e.expectedArtifact || "").trim();
    const mediaText = String(e.mediaDescriptor || "").trim();
    const hasAnyNoteField = Boolean(observedText || expectedText || mediaText);
    const startRaw = entry.started_at || entry.recorded_at || "";
    const startFormatted = startRaw ? String(formatTs(startRaw) || startRaw) : "";
    const durFormatted = entry.duration_ms > 0 ? String(formatDur(entry.duration_ms) || "") : "";
    const phoneTimeRaw = String(entry.device_reported_at || "").trim();
    const phoneTz = String(entry.device_timezone || "").trim();
    const phoneClockSrcRaw = String(entry.device_clock_source || "").trim().toLowerCase();
    const phoneClockSrcLabel = phoneClockSrcRaw === "manual" ? "manual" : (phoneClockSrcRaw === "adb" ? "ADB" : "source not recorded");
    const rawOffsetMs = entry.device_clock_offset_ms;
    const hasPhoneOffset = rawOffsetMs !== undefined && rawOffsetMs !== null && rawOffsetMs !== "" && Number.isFinite(Number(rawOffsetMs));
    const phoneOffsetMs = hasPhoneOffset ? Number(rawOffsetMs) : 0;
    const phoneOffsetLabel = hasPhoneOffset ? formatClockOffsetLabel(phoneOffsetMs) : "";
    const hasClockDrift = hasPhoneOffset && Math.abs(phoneOffsetMs) > 5000;
    const phoneTimeFormatted = (() => {
      if (!phoneTimeRaw) return "";
      if (phoneTz) {
        try {
          const dt = new Date(phoneTimeRaw);
          if (!Number.isNaN(dt.getTime())) {
            const parts = Object.fromEntries(new Intl.DateTimeFormat("en-GB", {
              timeZone: phoneTz,
              day: "2-digit", month: "2-digit", year: "numeric",
              hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
            }).formatToParts(dt).map((p) => [p.type, p.value]));
            const hh = parts.hour === "24" ? "00" : parts.hour;
            return `${parts.day}/${parts.month}/${parts.year} ${hh}:${parts.minute}:${parts.second}`;
          }
        } catch { /* fallback below */ }
      }
      return String(formatTs(phoneTimeRaw) || phoneTimeRaw);
    })();
    const showPhoneTime = Boolean(phoneTimeRaw || phoneTz || hasPhoneOffset);
    const showDirection = Boolean(counterpartyAlias || (dirKey && dirKey !== "local"));
    const shortLedgerHead = metaLedgerHead.length > 20 ? `${metaLedgerHead.slice(0, 20)}…` : metaLedgerHead;

    bodyHtml = `
      <section class="ov-kv-section">
        <div class="ov-kv-row">
          <span class="ov-kv-key">Outcome</span>
          <span class="ov-kv-val">
            <span class="ov-kv-inline">
              <span class="ov-pill is-${esc(execBadge.tone)}" data-ov-exec-outcome>${esc(execBadge.label)}</span>
              ${entry.exit_code !== null && entry.exit_code !== undefined ? `<span class="ov-kv-muted">exit ${esc(entry.exit_code)}</span>` : ""}
            </span>
            ${retracted && e.retractionReason ? `<div class="ov-insp-error-text">Reason: ${esc(e.retractionReason)}</div>` : ""}
          </span>
        </div>
        <div class="ov-kv-row">
          <span class="ov-kv-key">Verdict</span>
          <span class="ov-kv-val">
            <span class="ov-kv-inline">
              <span class="ov-pill is-${esc(verdictBadge.tone)}" data-ov-verdict-badge>${esc(verdictBadge.label)}</span>
              ${sourceText ? `<span class="ov-kv-muted" title="Source">${esc(sourceText)}</span>` : ""}
            </span>
          </span>
        </div>
        <div class="ov-kv-row">
          <span class="ov-kv-key">Phone</span>
          <span class="ov-kv-val">
            <span class="ov-kv-inline ov-insp-dev-row">
              <span class="ov-dev-dot" style="display:inline-block;width:8px;height:8px;border-radius:999px;background:${esc(devColor)};flex-shrink:0;" aria-hidden="true"></span>
              <strong class="ov-insp-dev-alias">${devAlias ? esc(devAlias) : renderNull("unknown device", esc)}</strong>
              ${devId ? `<button type="button" class="ov-btn ov-btn-ghost ov-btn-xs ov-insp-alias-btn" data-ov-edit-alias="${esc(devId)}" title="Rename device alias" aria-label="Rename device alias">${PENCIL_ICON_SVG} Rename</button>` : ""}
              ${entry.device_epoch_id ? `<span class="ov-kv-muted" title="Phone state before wipe or reset">Phone baseline</span>` : ""}
            </span>
          </span>
        </div>
        <div class="ov-kv-row">
          <span class="ov-kv-key">App</span>
          <span class="ov-kv-val">
            <span class="ov-kv-inline ov-insp-app-row">
              ${appIconHtml ? `<span class="ov-insp-app-icon" aria-hidden="true">${appIconHtml}</span>` : ""}
              <span>${entry.app_name || entry.app_id ? `${esc(entry.app_name || entry.app_id)}${entry.app_version ? ` v${esc(entry.app_version)}` : ""}` : renderNull("no app", esc)}</span>
            </span>
          </span>
        </div>
        ${showDirection ? `
        <div class="ov-kv-row">
          <span class="ov-kv-key">Direction</span>
          <span class="ov-kv-val">
            <span class="ov-kv-inline">
              <span class="ov-kv-dir">${esc(dir.arrow)} ${esc(dir.label)}</span>
              ${counterpartyAlias ? `<span class="ov-kv-muted">→ ${esc(counterpartyAlias)}</span>` : ""}
            </span>
          </span>
        </div>` : ""}
        <div class="ov-kv-row">
          <span class="ov-kv-key">Date &amp; time (Journal)</span>
          <span class="ov-kv-val is-ts"${startRaw ? ` title="${esc(startRaw)}"` : ""}>${startFormatted ? (() => {
            const sp = startFormatted.indexOf(" ");
            const parts = sp > 0
              ? [startFormatted.slice(0, sp), startFormatted.slice(sp + 1)]
              : [startFormatted];
            return `${parts.map((pt) => `<span class="ov-ts-part">${esc(pt)}</span>`).join("")}${durFormatted ? `<span class="ov-ts-part ov-kv-muted">(${esc(durFormatted)})</span>` : ""}`;
          })() : renderNull("none recorded", esc)}</span>
        </div>
        ${showPhoneTime ? `
        <div class="ov-kv-row">
          <span class="ov-kv-key">Phone date &amp; time</span>
          <span class="ov-kv-val is-ts"${phoneTimeRaw ? ` title="${esc(phoneTimeRaw)} (${esc(phoneClockSrcLabel)})"` : ""}>
            ${phoneTimeFormatted ? `<span class="ov-ts-part">${esc(phoneTimeFormatted)}</span>` : ""}
            ${phoneTz ? `<span class="ov-ts-part ov-kv-muted">${esc(phoneTz)}</span>` : ""}
            <span class="ov-ts-part ov-kv-muted">(${esc(phoneClockSrcLabel)})</span>
            ${hasPhoneOffset ? (hasClockDrift
              ? `<span class="ov-ts-part" style="font-family:var(--ov-font-sans);font-size:11.5px;font-weight:600;color:var(--ov-warn);" title="Phone clock differs from host clock by ${esc(phoneOffsetLabel)} (${esc(phoneClockSrcLabel)})">Clock drift ${esc(phoneOffsetLabel)}</span>`
              : `<span class="ov-ts-part ov-kv-muted" title="Phone clock offset relative to host clock (${esc(phoneClockSrcLabel)})">offset ${esc(phoneOffsetLabel)}</span>`) : ""}
          </span>
        </div>` : ""}
        ${sameAction || !intendedText || !attemptedText ? `
        <div class="ov-kv-row">
          <span class="ov-kv-key">Action</span>
          <span class="ov-kv-val">${(attemptedText || intendedText) ? esc(attemptedText || intendedText) : renderNull("none recorded", esc)}</span>
        </div>` : `
        <div class="ov-kv-row">
          <span class="ov-kv-key">Intended</span>
          <span class="ov-kv-val">${esc(intendedText)}</span>
        </div>
        <div class="ov-kv-row">
          <span class="ov-kv-key">Attempted</span>
          <span class="ov-kv-val">${esc(attemptedText)}</span>
        </div>`}
        ${errorText ? `
        <div class="ov-kv-row">
          <span class="ov-kv-key">Error</span>
          <span class="ov-kv-val is-error">${esc(errorText)}</span>
        </div>` : ""}
        <div class="ov-kv-row">
          <span class="ov-kv-key">Session</span>
          <span class="ov-kv-val">${e.sessionId ? `<button type="button" class="ov-pill is-clickable is-accent" data-ov-filter-session="${esc(e.sessionId)}">${esc(e.sessionName || e.sessionId)}</button>` : `<span class="ov-kv-muted">Not in a session</span>`}</span>
        </div>
        ${entry.scenario_run_id ? `
        <div class="ov-kv-row">
          <span class="ov-kv-key">Run</span>
          <span class="ov-kv-val">
            <span class="ov-kv-inline" style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
              <button type="button" class="ov-pill is-clickable" data-ov-filter-run="${esc(entry.scenario_run_id)}">${esc(entry.scenario_name || entry.scenario_run_id)}</button>
            </span>
            <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;margin-top:6px;">
              <button type="button" class="ov-btn ov-btn-xs" style="font-family:var(--ov-font-sans);" data-ov-dup-run="${esc(entry.scenario_run_id)}" title="Duplicate this run into Build">Duplicate to Build</button>
              <button type="button" class="ov-btn ov-btn-xs" style="font-family:var(--ov-font-sans);" data-ov-run-logs="${esc(entry.scenario_run_id)}" title="Open runner logs for this run">Runner logs</button>
              <button type="button" class="ov-btn ov-btn-xs" style="font-family:var(--ov-font-sans);" data-ov-copy-summary="${esc(entry.id)}" title="Copy entry summary to clipboard">Copy summary</button>
            </div>
          </span>
        </div>` : ""}
        ${metaRunId ? `
        <div class="ov-kv-row">
          <span class="ov-kv-key">Run ID</span>
          <span class="ov-kv-val ov-hash-mono" style="font-family:var(--ov-font-mono);font-size:11.5px;" title="${esc(metaRunId)}">${esc(metaRunId)}</span>
        </div>` : ""}
        ${metaLedgerHead ? `
        <div class="ov-kv-row">
          <span class="ov-kv-key">Ledger head</span>
          <span class="ov-kv-val">
            <span class="ov-hash-mono" style="font-family:var(--ov-font-mono);font-size:11.5px;" title="${esc(metaLedgerHead)}">${esc(shortLedgerHead)}</span>
            ${metaLedgerValid === true ? `<span class="ov-pill is-good" style="margin-left:5px;">Valid</span>` : (metaLedgerValid === false ? `<span class="ov-pill is-bad" style="margin-left:5px;">Invalid</span>` : "")}
          </span>
        </div>` : ""}
        ${hasAnyNoteField ? `
          ${observedText ? `
          <div class="ov-kv-row">
            <span class="ov-kv-key">Observed</span>
            <span class="ov-kv-val">${esc(observedText)}</span>
          </div>` : ""}
          ${expectedText ? `
          <div class="ov-kv-row">
            <span class="ov-kv-key">Expected artefact</span>
            <span class="ov-kv-val">${esc(expectedText)}</span>
          </div>` : ""}
          ${mediaText ? `
          <div class="ov-kv-row">
            <span class="ov-kv-key">Media note</span>
            <span class="ov-kv-val">${esc(mediaText)}</span>
          </div>` : ""}
        ` : `
        <div class="ov-kv-row ov-kv-row-add">
          <button type="button" class="ov-insp-inline-add" data-ov-action="open-amend"${retracted ? " disabled" : ""}>+ Add observation / media note</button>
        </div>`}
      </section>
    `;
  } else if (activeTab === "evidence") {
    const attachBtnHtml = `<div class="ov-ev-toolbar"><button type="button" class="ov-insp-inline-add" data-ov-action="open-amend"${retracted ? " disabled" : ""}>+ Attach file…</button></div>`;
    bodyHtml = indexedRefs.length ? `${attachBtnHtml}${indexedRefs.map(({ ref, origIdx }, displayIdx) => {
      const kind = String(ref?.kind || ref?.type || "file").toLowerCase();
      const rPath = String(ref?.path || ref?.file_path || "");
      const expectedSha = String(ref?.sha256 || ref?.expected_sha256 || "");
      const isImg = kind === "screenshot" || IMAGE_EXT_RE.test(rPath);
      const safeFilePath = Boolean(rPath && !isRejectedScheme(rPath));
      const shotUrl = isImg && safeFilePath ? resolveSafeThumbUrl(rPath, safeCaptureUrl) : "";
      const vRes = safeFilePath ? lookupMapOrObject(verifyCache, rPath) : null;
      const sRes = safeFilePath ? lookupMapOrObject(snippetCache, rPath) : null;
      const isSnip = Boolean(safeFilePath && activeSnippetExts.has(fileExt(rPath)));
      const isLoadingSnip = Boolean(safeFilePath && hasInSetOrMap(snippetLoading, rPath));

      return `
        <div class="ov-ev-card">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap;font-family:var(--ov-font-sans);">
            <strong>${esc(kind.toUpperCase())} ${displayIdx + 1}${safeFilePath ? ` · ${esc(fileBasename(rPath))}` : ""}</strong>
            <button type="button" class="ov-ev-chip" style="font-family:var(--ov-font-sans);" data-j-ev-chip data-j-entry-id="${esc(entry.id)}" data-j-ev-index="${origIdx}">Inspect</button>
          </div>
          ${shotUrl ? `
            <button type="button" class="ov-ev-thumb-btn" data-j-ev-chip data-j-entry-id="${esc(entry.id)}" data-j-ev-index="${origIdx}" title="Open in lightbox">
              <img src="${esc(shotUrl)}" alt="Evidence screenshot ${displayIdx + 1}" loading="lazy">
            </button>
          ` : ""}
          ${ref?.text ? `<pre class="ov-json-pre" style="font-family:var(--ov-font-mono);">${esc(String(ref.text))}</pre>` : ""}
          ${expectedSha ? `<details class="ov-ev-digest-details"><summary>Recorded file hash</summary><div class="ov-hash-mono" title="${esc(expectedSha)}" style="word-break:break-all;font-family:var(--ov-font-mono);">${esc(expectedSha)}</div></details>` : ""}
          ${safeFilePath ? `
            <div style="display:flex;gap:5px;flex-wrap:wrap;">
              <button type="button" class="ov-btn ov-btn-xs" style="font-family:var(--ov-font-sans);" data-ov-verify-path="${esc(rPath)}" data-ov-verify-sha="${esc(expectedSha)}">Verify SHA-256</button>
              ${isSnip ? `<button type="button" class="ov-btn ov-btn-xs" style="font-family:var(--ov-font-sans);" data-ov-snippet-path="${esc(rPath)}">${isLoadingSnip ? "Loading…" : "Preview snippet"}</button>` : ""}
            </div>
          ` : (rPath ? `<div class="ov-form-error">Blocked unsupported evidence file path.</div>` : "")}
          ${vRes ? `
            <div class="ov-hash-mono" style="font-family:var(--ov-font-mono);">
              ${vRes.hash_match === true
                ? `<span class="ov-pill is-good">SHA-256 MATCH</span>`
                : vRes.hash_match === false
                  ? `<span class="ov-pill is-bad">SHA-256 MISMATCH</span>`
                  : vRes.present_on_disk
                    ? `<span class="ov-pill is-accent">COMPUTED</span>`
                    : `<span class="ov-pill is-bad">MISSING / ERROR</span>`}
              ${vRes.sha256_actual ? `<br>${esc(vRes.sha256_actual)}` : ""}
              ${vRes.error ? `<br>${esc(vRes.error)}` : ""}
            </div>
          ` : ""}
          ${sRes ? (sRes.ok
            ? `<pre class="ov-json-pre" style="font-family:var(--ov-font-mono);">${esc(sRes.snippet || "")}</pre>`
            : `<div class="ov-form-error">${esc(sRes.error || "Preview unavailable.")}</div>`) : ""}
        </div>
      `;
    }).join("")}` : `<div class="ov-empty-state">No evidence files attached to this entry.${retracted ? "" : `<div style="margin-top:8px;"><button type="button" class="ov-insp-inline-add" data-ov-action="open-amend">+ Attach file…</button></div>`}</div>`;
  } else if (activeTab === "values") {
    const params = e.params;
    const keys = Object.keys(params);
    const prettyJson = JSON.stringify({
      id: e.displayId,
      entry_id: entry.id,
      revision_n: revN,
      device_id: entry.device_id,
      app_id: entry.app_id,
      app_version: entry.app_version,
      data_direction: entry.data_direction,
      parameters: params,
    }, null, 2);

    bodyHtml = `
      <section class="ov-kv-section">
        <div class="ov-kv-section-head">
          <span class="ov-kv-section-title">Current parameters</span>
        </div>
        ${keys.length ? keys.map((k) => {
          const v = params[k];
          const valHtml = (v === null || v === undefined || v === "")
            ? renderNull("null", esc)
            : esc(typeof v === "object" ? JSON.stringify(v) : String(v));
          return `<div class="ov-kv-row"><span class="ov-kv-key">${esc(k)}</span><span class="ov-kv-val">${valHtml}</span></div>`;
        }).join("") : `<div class="ov-kv-row"><span class="ov-kv-val">${renderNull("no parameters", esc)}</span></div>`}
      </section>
      <section class="ov-kv-section">
        <div class="ov-kv-section-head">
          <span class="ov-kv-section-title">Read-only JSON data</span>
          <button type="button" class="ov-btn ov-btn-xs" data-ov-copy-json="1">Copy JSON</button>
        </div>
        <pre class="ov-json-pre" id="ov-insp-json">${esc(prettyJson)}</pre>
      </section>
    `;
  } else if (activeTab === "lineage") {
    const derived = Array.isArray(entry.derived_relations) ? entry.derived_relations : [];
    const amendments = Array.isArray(entry.amendments) ? entry.amendments : [];
    const entryIdStr = String(entry.id || "");
    const seenRelKeys = new Set();
    const uniqueDerived = [];
    for (const rel of derived) {
      const k = relationDedupKey(rel, entryIdStr);
      if (seenRelKeys.has(k)) continue;
      seenRelKeys.add(k);
      uniqueDerived.push(rel);
    }
    const rawReverse = collectReverseCitations(entry, entriesById);
    const uniqueReverse = [];
    for (const cit of rawReverse) {
      const k = relationDedupKey(cit, entryIdStr);
      if (seenRelKeys.has(k)) continue;
      seenRelKeys.add(k);
      uniqueReverse.push(cit);
    }

    const rootEntryId = String(entry.root_entry_id || entry.amends_entry_id || entry.id || "");
    const supersedesId = String(entry.supersedes_entry_id || "");
    const ledgerHash = String(entry.ledger_hash || "");

    bodyHtml = `
      <section class="ov-kv-section">
        <p class="ov-insp-hint">Original entry ID stays fixed. Each edit adds a new version (v2, v3…) without erasing history.</p>
        <div class="ov-kv-row">
          <span class="ov-kv-key">Original entry</span>
          <span class="ov-kv-val ov-hash-mono">${rootEntryId ? esc(rootEntryId) : renderNull("none", esc)}</span>
        </div>
        <div class="ov-kv-row">
          <span class="ov-kv-key">Replaces version</span>
          <span class="ov-kv-val ov-hash-mono">${supersedesId ? `<button type="button" class="ov-rel-link" data-ov-jump-entry="${esc(supersedesId)}">${esc(supersedesId)}</button>` : renderNull("none", esc)}</span>
        </div>
        <div class="ov-kv-row">
          <span class="ov-kv-key">Version</span>
          <span class="ov-kv-val ov-hash-mono">v${esc(revN)}</span>
        </div>
        <div class="ov-kv-row">
          <span class="ov-kv-key">Chain hash</span>
          <span class="ov-kv-val ov-hash-mono"${ledgerHash ? ` title="${esc(ledgerHash)}"` : ""}>${ledgerHash ? esc(ledgerHash) : renderNull("none", esc)}</span>
        </div>
        ${entry.device_epoch_id ? `
        <div class="ov-kv-row">
          <span class="ov-kv-key" title="Phone state before wipe or reset">Phone baseline</span>
          <span class="ov-kv-val ov-hash-mono">${esc(String(entry.device_epoch_id))}</span>
        </div>` : ""}
        <div class="ov-kv-row">
          <span class="ov-kv-key">Session</span>
          <span class="ov-kv-val">${e.sessionId ? `<button type="button" class="ov-pill is-clickable is-accent" data-ov-filter-session="${esc(e.sessionId)}">${esc(e.sessionName || e.sessionId)}</button>` : `<span class="ov-kv-muted">Not in a session</span>`}</span>
        </div>
        <div class="ov-kv-row">
          <span class="ov-kv-key">Run</span>
          <span class="ov-kv-val">${entry.scenario_run_id ? `<button type="button" class="ov-pill is-clickable" data-ov-filter-run="${esc(entry.scenario_run_id)}">${esc(entry.scenario_name || entry.scenario_run_id)}</button>` : `<span class="ov-kv-muted">Standalone</span>`}</span>
        </div>
      </section>

      <section class="ov-kv-section">
        <div class="ov-kv-section-head">
          <span class="ov-kv-section-title">Linked activities</span>
          <button type="button" class="ov-btn ov-btn-xs" data-ov-action="open-link">+ Link activity</button>
        </div>
        ${entry.clock_discrepancy ? `<div class="ov-insp-error-text" style="color:var(--ov-warn);">Clock mismatch: raw timestamps put this linked activity out of order (${esc(entry.clock_discrepancy.raw_inversion_ms ?? "")} ms). Raw UTC kept.</div>` : ""}
        ${uniqueDerived.length
          ? uniqueDerived.map((rel) => renderRelationButton({
            esc,
            rel,
            directionArrow: rel?.direction === "incoming" ? "←" : "→",
            entriesById,
            deviceLabelById,
            eff,
          })).join("")
          : `<div class="ov-kv-row"><span class="ov-kv-val">${renderNull("no linked entries", esc)}</span></div>`}
      </section>

      ${uniqueReverse.length ? `
      <section class="ov-kv-section ov-reverse-citations" data-ov-reverse-citations="1">
        <div class="ov-kv-section-head">
          <span class="ov-kv-section-title">Linked from (${uniqueReverse.length})</span>
        </div>
        ${uniqueReverse.map((cit) => renderRelationButton({
          esc,
          rel: cit,
          directionArrow: "↙",
          entriesById,
          deviceLabelById,
          eff,
        })).join("")}
      </section>` : ""}

      <section class="ov-kv-section ov-change-history">
        <div class="ov-kv-section-head">
          <span class="ov-kv-section-title">Change history</span>
        </div>
        <div class="ov-chain-item">
          <div><strong>v${Number(entry.revision_n || 1)} · Original entry</strong> <span class="ov-kv-muted">(${esc(formatEntryKind(entry.entry_kind))})</span></div>
          <div class="ov-hash-mono">${esc(entry.recorded_at || "")}</div>
          ${ledgerHash ? `<div class="ov-hash-mono" title="${esc(ledgerHash)}">SHA-256: ${esc(ledgerHash.slice(0, 20))}…</div>` : ""}
        </div>
        ${amendments.map((am) => {
          const isTomb = Boolean(am?.retracted);
          const amHash = String(am?.ledger_hash || "");
          return `
            <div class="ov-chain-item${isTomb ? " is-tombstone" : ""}">
              <div><strong>v${Number(am?.revision_n || 2)} · ${isTomb ? "Marked invalid (kept for audit)" : "Edited version"}</strong>${am?.practitioner_outcome ? ` · ${esc(practitionerVerdictBadge(am.practitioner_outcome).label)}` : ""}</div>
              ${(am?.amendment_reason || am?.retraction_reason) ? `<div>${esc(am?.amendment_reason || am?.retraction_reason || "")}</div>` : ""}
              <div class="ov-hash-mono">${esc(am?.recorded_at || "")}</div>
              ${amHash ? `<div class="ov-hash-mono" title="${esc(amHash)}">SHA-256: ${esc(amHash.slice(0, 20))}…</div>` : ""}
            </div>
          `;
        }).join("")}
      </section>
    `;
  }

  const tabs = [
    { id: "record", label: "Summary", title: "Summary and review" },
    { id: "evidence", label: `Evidence (${evCount})`, title: "Attached evidence files" },
    { id: "values", label: "Details", title: "Current parameters and JSON data" },
    { id: "lineage", label: "History", title: "Record history, versions, and linked activities" },
  ];

  const footerHtml = retracted ? "" : `
    <footer class="ov-insp-footer" style="font-family:var(--ov-font-sans);">
      <form class="ov-insp-review-form" id="ov-insp-review-form" data-ov-entry="${esc(entry.id)}">
        <div class="ov-insp-footer-head" style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
          <span class="ov-insp-footer-label" style="font-family:var(--ov-font-sans);font-size:12px;font-weight:700;line-height:1.25;">Practitioner review</span>
          <span class="ov-insp-save-status" data-ov-insp-save-status="1" data-status="${esc(currentSaveStatus)}" style="font-family:var(--ov-font-sans);font-size:11.5px;font-weight:600;line-height:1.25;white-space:nowrap;${saveStatusColorStyle(currentSaveStatus)}"${currentSaveStatusText ? "" : " hidden"}>${esc(currentSaveStatusText)}</span>
        </div>
        <div class="ov-rev-actions" style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin:6px 0;">
          ${buttons.map((b) => `<button type="button" class="ov-act-btn" style="display:inline-flex;align-items:center;justify-content:center;height:28px;min-height:28px;padding:0 10px;font-family:var(--ov-font-sans);font-size:12px;font-weight:600;line-height:1;white-space:nowrap;box-sizing:border-box;" data-ov-insp-out="${esc(b.key)}" data-tone="${esc(b.tone)}" aria-pressed="${effectiveDraftOutcome === b.key ? "true" : "false"}">${esc(b.label)}</button>`).join("")}
        </div>
        <input type="hidden" name="outcome" id="ov-insp-out-val" value="${esc(effectiveDraftOutcome)}">
        <textarea class="ov-textarea ov-insp-review-note" style="font-family:var(--ov-font-sans);font-size:12.5px;font-weight:400;line-height:1.4;min-height:48px;padding:6px 10px;box-sizing:border-box;" name="note" rows="2" maxlength="4000" placeholder="Review notes…">${esc(effectiveDraftNote)}</textarea>
        <div class="ov-insp-footer-btns" style="display:flex;align-items:center;justify-content:flex-end;gap:6px;margin-top:6px;">
          <button type="submit" class="ov-btn ov-btn-xs" style="font-family:var(--ov-font-sans);">Save</button>
          <button type="button" class="ov-btn ov-btn-primary ov-btn-xs" style="font-family:var(--ov-font-sans);" data-ov-action="insp-save-exit">Save &amp; exit</button>
        </div>
      </form>
    </footer>
  `;

  const html = `
    <div class="ov-insp-head">
      <span class="ov-insp-id">
        <span>${esc(e.displayId)}</span>
        <span class="ov-pill is-violet" title="Version ${revN} of this entry">v${revN}</span>
      </span>
      <div class="ov-insp-head-actions">
        <button type="button" class="ov-btn ov-btn-xs" data-ov-action="open-bind-single" title="Link this entry to a recording session"${retracted ? " disabled" : ""}>Add to session…</button>
        <div class="ov-insp-more-wrap" style="position:relative;display:inline-flex;">
          <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs ov-insp-more-btn" data-ov-action="toggle-insp-more" aria-haspopup="menu" aria-expanded="${moreOpen ? "true" : "false"}" aria-label="More entry actions" title="More entry actions">⋯</button>
          <div class="ov-insp-more-menu" role="menu"${moreOpen ? "" : " hidden"}>
            <button type="button" class="ov-insp-more-item" role="menuitem" data-ov-copy-summary="${esc(entry.id)}" title="Copy entry summary to clipboard">Copy summary</button>
            ${entry.scenario_run_id ? `<button type="button" class="ov-insp-more-item" role="menuitem" data-ov-dup-run="${esc(entry.scenario_run_id)}" title="Duplicate this run into Build">Duplicate to Build</button>` : ""}
            ${entry.scenario_run_id ? `<button type="button" class="ov-insp-more-item" role="menuitem" data-ov-run-logs="${esc(entry.scenario_run_id)}" title="Open runner logs for this run">Runner logs</button>` : ""}
            <button type="button" class="ov-insp-more-item" role="menuitem" data-ov-action="open-amend" title="Save an updated version while keeping the original"${retracted ? " disabled" : ""}>Edit…</button>
            <button type="button" class="ov-insp-more-item is-danger" role="menuitem" data-ov-action="open-retract" title="Mark this entry invalid while keeping it for audit"${retracted ? " disabled" : ""}>Mark invalid…</button>
          </div>
        </div>
        <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-action="toggle-inspector" title="Close (\\)" aria-label="Close inspector">×</button>
      </div>
    </div>
    <div class="ov-insp-tabs" role="tablist" aria-label="Inspector sections">
      ${tabs.map((t) => {
        const selected = activeTab === t.id;
        return `<button type="button" class="ov-insp-tab" role="tab" id="ov-insp-tab-${t.id}" aria-controls="ov-insp-panel" data-ov-insp-tab="${t.id}" aria-selected="${selected ? "true" : "false"}" tabindex="${selected ? "0" : "-1"}" title="${esc(t.title)}">${esc(t.label)}</button>`;
      }).join("")}
    </div>
    <div class="ov-insp-body" role="tabpanel" id="ov-insp-panel" aria-labelledby="ov-insp-tab-${activeTab}">${bodyHtml}</div>
    ${footerHtml}
  `;

  if (el) el.innerHTML = html;
  return html;
}
