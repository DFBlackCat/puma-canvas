// PUMA Canvas × OpenVAL Journal — Evidence Lightbox & Docked Split Viewer.
// Pure ESM · zero side effects on import · zero new tabs · zero eval.

const LIGHTBOX_MAX_LINES = 200;
const LIGHTBOX_MAX_BYTES = 65536;
const AUTO_SAVE_DEBOUNCE_MS = 1500;
const STYLE_ID = "ov-journal-lightbox-styles";
const TITLE_ID = "ov-lightbox-title";

const IMAGE_EXT_RE = /\.(png|jpe?g|webp|gif|bmp)$/i;
const TEXT_EXT_RE = /\.(log|txt|xml|json|jsonl|csv|gtl)$/i;
const JSON_EXT_RE = /\.json$/i;
const CAPTURE_TEXT_URL_RE = /^\/api\/capture\/[A-Za-z0-9_-]+\/\d+(?:\?.*)?$/;
const SIDE_LOG_MIN_WIDTH_PX = 900;

function cleanCaptureSnippetUrl(raw) {
  const s = String(raw || "").trim();
  if (!CAPTURE_TEXT_URL_RE.test(s)) return "";
  return s.split("?")[0];
}

function isCaptureTextUrl(rawUrl, ev = null) {
  const clean = cleanCaptureSnippetUrl(rawUrl);
  if (!clean) return false;
  if (!ev) return true;
  const kind = String(ev.kind || "").toLowerCase();
  const ext = getFileExtension(ev);
  return Boolean(
    ev.isText
    || kind === "gtl"
    || kind.includes("gtl")
    || kind.includes("log")
    || kind.includes("hierarchy")
    || TEXT_EXT_RE.test(ext)
  );
}

function resolveSnippetSource(ev) {
  if (!ev) return "";
  const p = String(ev.path || "").trim();
  if (p) return p;
  if (isCaptureTextUrl(ev.url, ev)) return cleanCaptureSnippetUrl(ev.url);
  return "";
}

function isGtlEvidence(ev) {
  if (!ev) return false;
  const kind = String(ev.kind || "").toLowerCase();
  return Boolean(
    kind === "gtl"
    || kind.includes("gtl")
    || getFileExtension(ev) === ".gtl"
    || /\bgtl\b/i.test(String(ev.label || ev.filename || ""))
  );
}

function formatEmptySnippetText(res) {
  const lines = [String(res?.empty_reason || "No text output was recorded for this file.")];
  const fb = res?.diagnostic_fallback;
  if (fb && typeof fb === "object") {
    const details = [];
    if (fb.exception_type || fb.exception_message) {
      details.push(`Exception: ${[fb.exception_type, fb.exception_message].filter(Boolean).join(": ")}`);
    }
    if (fb.execution_stage) details.push(`Stage: ${fb.execution_stage}`);
    if (fb.outcome_status) details.push(`Outcome: ${fb.outcome_status}`);
    if (fb.reconciliation_reason) details.push(`Reason: ${fb.reconciliation_reason}`);
    if (details.length) {
      lines.push("", "Failure diagnostics (results.json):", ...details);
    }
  }
  return lines.join("\n");
}

function formatEmptySnippetMeta(res) {
  const sizePart = (res?.byte_size !== undefined && res?.byte_size !== null) ? formatByteSize(res.byte_size) : "0 B";
  return /stopped before/i.test(String(res?.empty_reason || ""))
    ? `${sizePart} · Stopped before driver start`
    : `${sizePart} · Empty file`;
}

const OUTCOME_OPTIONS = Object.freeze([
  Object.freeze({ key: "confirmed", label: "Confirmed", tone: "good", shortcut: "1" }),
  Object.freeze({ key: "partial", label: "Partial", tone: "warn", shortcut: "2" }),
  Object.freeze({ key: "failed", label: "Failed", tone: "bad", shortcut: "3" }),
  Object.freeze({ key: "unable_to_confirm", label: "Unable", tone: "muted", shortcut: "4" }),
]);

const VALID_REVIEW_KEYS = new Set(OUTCOME_OPTIONS.map((o) => o.key));

function fallbackEsc(val) {
  return String(val ?? "").replace(/[&<>"']/g, (ch) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]
  );
}

function isSafeRawPath(raw) {
  const s = String(raw || "").trim();
  if (!s) return false;
  if (s.startsWith("//")) return false;
  if (/[\r\n\0]/.test(s)) return false;
  if (/^[a-z][a-z0-9+.-]*:\/\//i.test(s)) return false;
  if (/^(?:javascript|data|vbscript|blob|about):/i.test(s)) return false;
  if (/^[a-z]:/i.test(s)) return /^[a-z]:[\\/]/i.test(s);
  if (/^[a-z][a-z0-9+.-]*:/i.test(s)) return false;
  return true;
}

function isAllowedImageUrl(url) {
  const s = String(url || "").trim();
  if (!s) return false;
  if (s.startsWith("//")) return false;
  if (/^[a-z][a-z0-9+.-]*:/i.test(s)) return false;
  if (/[\r\n\0\\]/.test(s)) return false;
  if (/(?:^|[?&])(?:https?|ftp|file|javascript|data):/i.test(s)) return false;
  return /^\/api\/capture\/[\w-]+(?:\/[\w.-]+)?(?:\?[\w=&%-]*)?$/.test(s)
    || /^\/api\/journal\/evidence-file\?path=[^#\s]+$/.test(s);
}

function isAllowedDownloadUrl(url) {
  const s = String(url || "").trim();
  if (!s) return false;
  if (s.startsWith("//")) return false;
  if (/^[a-z][a-z0-9+.-]*:/i.test(s)) return false;
  if (/[\r\n\0\\]/.test(s)) return false;
  if (/(?:^|[?&])(?:https?|ftp|file|javascript|data):/i.test(s)) return false;
  return /^\/api\/runs\/[A-Za-z0-9_-]+\/artifacts\/\d+\/download$/.test(s)
    || /^\/api\/capture\/[\w-]+(?:\/[\w.-]+)?(?:\?[\w=&%-]*)?$/.test(s)
    || /^\/api\/journal\/evidence-file\?path=[^#\s]+(?:&download=1)?$/.test(s);
}

function stripQueryAndHash(raw) {
  return String(raw || "").trim().split(/[?#]/)[0];
}

function getFileExtension(ev) {
  const candidates = [ev?.filename, ev?.path, ev?.url];
  for (const raw of candidates) {
    const clean = stripQueryAndHash(raw);
    const base = clean.split(/[\\/]/).pop() || "";
    const dot = base.lastIndexOf(".");
    if (dot > 0 && dot < base.length - 1) {
      return base.slice(dot).toLowerCase();
    }
  }
  return "";
}

function isJsonArtefact(ev) {
  return JSON_EXT_RE.test(getFileExtension(ev));
}

function maybePrettyJson(text, ev) {
  const raw = String(text ?? "");
  if (!raw || !isJsonArtefact(ev)) return raw;
  const trimmed = raw.trim();
  if (!trimmed || (trimmed[0] !== "{" && trimmed[0] !== "[")) return raw;
  try {
    return JSON.stringify(JSON.parse(trimmed), null, 2);
  } catch {
    return raw;
  }
}

function detectFriendlyType(ev) {
  const ext = getFileExtension(ev);
  const k = String(ev?.kind || "").trim().toLowerCase();
  if (ext === ".png") return "PNG image";
  if (ext === ".jpg" || ext === ".jpeg") return "JPEG image";
  if (ext === ".webp") return "WebP image";
  if (ext === ".gif") return "GIF image";
  if (ext === ".bmp") return "BMP image";
  if (ext === ".gtl" || k.includes("gtl")) return "GTL log";
  if (ext === ".log") return "Log file";
  if (ext === ".txt") return "Text file";
  if (ext === ".json") return "JSON document";
  if (ext === ".jsonl") return "JSON Lines log";
  if (ext === ".xml") return "XML hierarchy";
  if (ext === ".csv") return "CSV table";
  if (ext === ".pdf") return "PDF document";
  if (ext === ".zip" || ext === ".tar" || ext === ".gz") return "Archive";
  if (ext === ".db" || ext === ".sqlite" || ext === ".sqlite3") return "SQLite database";
  if (ev?.isImage) return "Image";
  if (ev?.isText) return "Text / Log";
  if (ext) return `${ext.slice(1).toUpperCase()} file`;
  if (k && k !== "file" && k !== "evidence") return k.replace(/[_-]+/g, " ").replace(/^\w/, (c) => c.toUpperCase());
  return "Binary artefact";
}

function logPriorityScore(ev) {
  const ext = getFileExtension(ev);
  const k = String(ev?.kind || "").trim().toLowerCase();
  const name = String(ev?.filename || "").toLowerCase();
  if (name.includes("gtl") || ext === ".gtl" || k.includes("gtl")) return 0;
  if (ext === ".log" || k.includes("log")) return 1;
  if (ext === ".xml" || k.includes("xml") || k.includes("hierarchy")) return 2;
  if (ext === ".json" || ext === ".jsonl" || k.includes("json")) return 3;
  if (ext === ".txt" || ext === ".csv") return 4;
  return 5;
}

function isBareMetadataStub(ev) {
  if (!ev || typeof ev !== "object") return true;
  const k = String(ev.kind || ev.type || "").trim().toLowerCase();
  if (k !== "run" && k !== "ledger") return false;
  if (String(ev.path || ev.file_path || "").trim()) return false;
  if (String(ev.text || ev.excerpt || ev.preview || "").trim()) return false;
  const url = String(ev.url || "").trim();
  const dl = String(ev.downloadUrl || ev.download_url || "").trim();
  if (url && (isAllowedImageUrl(url) || isAllowedDownloadUrl(url))) return false;
  if (dl && isAllowedDownloadUrl(dl)) return false;
  return true;
}

function isImagePath(raw) {
  const clean = stripQueryAndHash(raw);
  return Boolean(clean && IMAGE_EXT_RE.test(clean));
}

function defaultResolveImageUrl(ev) {
  if (!ev) return "";
  const fromUrl = String(ev.url || "").trim();
  if (isAllowedImageUrl(fromUrl)) return fromUrl;
  const fromPath = String(ev.path || "").trim();
  if (isAllowedImageUrl(fromPath)) return fromPath;
  if (isSafeRawPath(fromPath) && (isImagePath(fromPath) || String(ev.kind || "").toLowerCase().includes("screenshot") || String(ev.kind || "").toLowerCase().includes("image"))) {
    return `/api/journal/evidence-file?path=${encodeURIComponent(fromPath)}`;
  }
  return "";
}

function defaultResolveDownloadUrl(ev) {
  if (!ev) return "";
  const candidates = [ev.downloadUrl, ev.download_url, ev.url, ev.path].filter(Boolean);
  for (const raw of candidates) {
    const s = String(raw).trim();
    if (/^\/api\/runs\/[A-Za-z0-9_-]+\/artifacts\/\d+\/download$/.test(s)) return s;
    if (/^\/api\/capture\/[\w-]+\/\d+(?:\?download=1)?$/.test(s)) {
      return s.includes("?download=1") ? s : `${s}?download=1`;
    }
    if (isAllowedDownloadUrl(s)) return s;
  }
  const rawPath = String(ev.path || "").trim();
  if (isSafeRawPath(rawPath) && (isImagePath(rawPath) || TEXT_EXT_RE.test(rawPath.split(/[?#]/)[0]))) {
    return `/api/journal/evidence-file?path=${encodeURIComponent(rawPath)}&download=1`;
  }
  return "";
}

function isEditableTarget(target) {
  if (!target) return false;
  const tag = String(target.tagName || "").toUpperCase();
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || Boolean(target.isContentEditable);
}

function isNativeActivatable(target) {
  if (!target) return false;
  const tag = String(target.tagName || "").toUpperCase();
  return tag === "BUTTON" || tag === "A" || tag === "SUMMARY";
}

function normaliseEvItem(ev) {
  if (!ev || typeof ev !== "object") {
    return {
      kind: "file",
      path: "",
      filename: "Evidence",
      label: "Evidence",
      url: "",
      downloadUrl: "",
      text: "",
      sha256: "",
      run_id: "",
      head: "",
      valid: null,
      byteSize: null,
      isImage: false,
      isText: false,
    };
  }
  const path = String(ev.path || "").trim();
  const url = String(ev.url || "").trim();
  const downloadUrl = String(ev.downloadUrl || ev.download_url || "").trim();
  const kind = String(ev.kind || "file").trim().toLowerCase();
  const run_id = String(ev.run_id || "").trim();
  const head = String(ev.head || "").trim();
  const valid = typeof ev.valid === "boolean" ? ev.valid : null;
  let derivedName = String(ev.filename || ev.name || "").trim();
  if (!derivedName) {
    if (path) {
      derivedName = path.split(/[\\/]/).pop() || "";
    } else if (kind === "gtl") {
      derivedName = "GTL log";
    } else if (kind === "run") {
      derivedName = run_id ? `Run ${run_id.slice(0, 8)}…` : "Run record";
    } else if (kind === "ledger") {
      derivedName = head ? `Ledger ${head.slice(0, 8)}…` : "Ledger proof";
    } else if (ev.label) {
      derivedName = String(ev.label).trim();
    } else if (url) {
      const urlBase = stripQueryAndHash(url).split(/[\\/]/).pop() || "";
      derivedName = urlBase && !/^\d+$/.test(urlBase)
        ? urlBase
        : detectFriendlyType({ kind, path, url });
    }
  }
  const filename = derivedName || "Evidence";
  const label = String(ev.label || filename || "Evidence").trim();
  const text = String(ev.text || ev.excerpt || ev.preview || "");
  const sha256 = String(ev.sha256 || "").trim();
  const rawSize = ev.byte_size ?? ev.byteSize ?? ev.size_bytes ?? ev.size;
  const parsedSize = rawSize !== undefined && rawSize !== null && rawSize !== "" ? Number(rawSize) : NaN;
  const byteSize = Number.isFinite(parsedSize) && parsedSize >= 0 ? parsedSize : null;
  const cleanFilename = stripQueryAndHash(filename);
  const cleanPath = stripQueryAndHash(path);
  const cleanUrl = stripQueryAndHash(url);
  const hasImageExt = IMAGE_EXT_RE.test(cleanFilename) || IMAGE_EXT_RE.test(cleanPath) || IMAGE_EXT_RE.test(cleanUrl);
  const hasTextExt = TEXT_EXT_RE.test(cleanFilename) || TEXT_EXT_RE.test(cleanPath) || TEXT_EXT_RE.test(cleanUrl);
  const isImage = typeof ev.isImage === "boolean"
    ? ev.isImage
    : (kind.includes("screenshot") || kind.includes("image") || kind.includes("photo") || hasImageExt);
  const isText = typeof ev.isText === "boolean"
    ? (ev.isText || (!isImage && hasTextExt))
    : (!isImage && (Boolean(text) || kind.includes("gtl") || kind.includes("log") || kind.includes("xml") || kind.includes("text") || kind.includes("json") || hasTextExt));
  return { kind, path, filename, label, url, downloadUrl, text, sha256, run_id, head, valid, byteSize, isImage, isText };
}

function defaultGetEvidenceList(entry) {
  const refs = Array.isArray(entry?.evidence_refs) ? entry.evidence_refs : [];
  return refs.map((ref) => {
    if (typeof ref === "string") {
      const s = ref.trim();
      const base = s.split(/[\\/]/).pop() || "Evidence";
      return normaliseEvItem({ path: s, url: s, filename: base, label: base });
    }
    return normaliseEvItem(ref);
  });
}

function entryDisplayBadge(entry) {
  if (!entry) return "";
  return String(entry.display_id || entry.id || "").trim();
}

function entryDeviceAlias(entry) {
  if (!entry) return "";
  return String(entry.device_display_label || entry.device_alias || entry.device_label || entry.device_id || "").trim();
}

function entryReviewOutcome(entry) {
  const val = String(entry?.effective_practitioner_outcome || entry?.practitioner_outcome || "").trim().toLowerCase();
  return VALID_REVIEW_KEYS.has(val) ? val : "";
}

function entryNoteText(entry) {
  return String(entry?.effective_note || entry?.practitioner_note || "");
}

function shortDigest(hex) {
  const s = String(hex || "").trim();
  return s.length > 12 ? `${s.slice(0, 12)}…` : s;
}

function formatByteSize(bytes) {
  const n = Number(bytes);
  if (!Number.isFinite(n) || n < 0) return "";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(2)} MB`;
}

async function copyTextSafe(text) {
  if (typeof navigator !== "undefined" && navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
    await navigator.clipboard.writeText(text);
    return true;
  }
  if (typeof document !== "undefined") {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.left = "-9999px";
    document.body.appendChild(ta);
    ta.select();
    try {
      return document.execCommand("copy");
    } finally {
      ta.remove();
    }
  }
  return false;
}

async function callApi(api, route, body) {
  if (typeof api !== "function") {
    throw new Error("API client unavailable.");
  }
  return body === undefined ? api(route) : api(route, body);
}

function syncThemeFromWorkspace(el) {
  if (!el || typeof document === "undefined") return;
  const ws = document.getElementById("journal-workspace");
  const docTheme = document.documentElement?.getAttribute("data-theme") || "";
  const theme = (docTheme === "dark" || docTheme === "light")
    ? docTheme
    : (ws?.getAttribute("data-journal-theme") || "");
  if (theme) el.setAttribute("data-journal-theme", theme);
  else el.removeAttribute("data-journal-theme");
}

function injectLightboxStylesOnce() {
  if (typeof document === "undefined" || document.getElementById(STYLE_ID)) return;
  const style = document.createElement("style");
  style.id = STYLE_ID;
  style.textContent = `
:where(.ov-lightbox-backdrop) {
  position: fixed;
  inset: 0;
  z-index: 9500;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 18px;
  background: rgba(9, 13, 20, 0.72);
  box-sizing: border-box;
}
:where(.ov-lightbox-backdrop[data-journal-theme="light"]) {
  background: rgba(15, 23, 42, 0.56);
}
:where(.ov-lightbox-backdrop[hidden]) { display: none !important; }
:where(.ov-lightbox-backdrop.is-split) {
  inset: 0 0 0 auto;
  width: min(760px, 56vw);
  min-width: min(660px, 100vw);
  padding: 0;
  background: transparent;
  pointer-events: none;
  justify-content: flex-end;
}
:where(.ov-lightbox-dialog) {
  pointer-events: auto;
  width: min(1240px, 100%);
  height: min(92vh, 940px);
  display: flex;
  flex-direction: column;
  border-radius: 10px;
  overflow: hidden;
  background: var(--ov-bg-surface, #151b23);
  color: var(--ov-text-primary, #f0f4f8);
  border: 1px solid var(--ov-border-strong, #435066);
  box-shadow: 0 28px 68px rgba(0, 0, 0, 0.48);
  font: 13px/1.4 var(--ov-font-sans, system-ui, -apple-system, sans-serif);
  box-sizing: border-box;
}
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-lightbox-dialog) {
  background: var(--ov-bg-surface, #ffffff);
  color: var(--ov-text-primary, #17202a);
  border-color: var(--ov-border-strong, #9aa5b4);
  box-shadow: 0 28px 64px rgba(15, 23, 42, 0.28);
}
:where(.ov-lightbox-backdrop.is-split .ov-lightbox-dialog) {
  width: 100%;
  height: 100vh;
  border-radius: 0;
  border-right: 0;
  border-top: 0;
  border-bottom: 0;
}
:where(.ov-lightbox-dialog:focus) { outline: none; }
:where(.ov-lightbox-header) {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: nowrap;
  min-height: 46px;
  padding: 8px 12px;
  border-bottom: 1px solid var(--ov-border, #2d3748);
  background: var(--ov-bg-elevated, #1c2430);
  box-sizing: border-box;
}
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-lightbox-header) {
  border-bottom-color: var(--ov-border, #d0d7de);
  background: var(--ov-bg-elevated, #f8fafc);
}
@media (min-width: 1800px) {
  .ov-lightbox-backdrop.is-split .ov-lightbox-header {
    flex-wrap: nowrap;
  }
  .ov-lightbox-backdrop.is-split .ov-lightbox-id-group {
    flex: 1 1 0;
  }
}
:where(.ov-lightbox-id-group) {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
  flex: 1 1 0;
  overflow: hidden;
}
:where(.ov-lightbox-filename) {
  margin: 0;
  min-width: 0;
  font: 700 13.5px/1.25 var(--ov-font-sans, system-ui, -apple-system, sans-serif);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
:where(.ov-lightbox-id-counter) {
  flex: 0 0 auto;
  font: 600 12px/1.2 var(--ov-font-mono, monospace);
  font-variant-numeric: tabular-nums;
  color: var(--ov-text-muted, #9aa8ba);
  white-space: nowrap;
}
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-lightbox-id-counter) {
  color: var(--ov-text-muted, #4f5d70);
}
:where(.ov-lightbox-badge) {
  flex: 0 0 auto;
  padding: 2px 8px;
  border-radius: 999px;
  font: 600 11px/1.3 var(--ov-font-mono, monospace);
  white-space: nowrap;
  background: var(--ov-bg-subtle, rgba(121, 184, 255, 0.14));
  color: var(--ov-accent, #79b8ff);
  border: 1px solid var(--ov-border, rgba(121, 184, 255, 0.28));
}
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-lightbox-badge) {
  background: rgba(29, 78, 216, 0.08);
  color: var(--ov-accent, #1d4ed8);
  border-color: rgba(29, 78, 216, 0.24);
}
:where(.ov-lb-strip) {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  overflow-x: auto;
  overflow-y: hidden;
  scrollbar-width: thin;
  border-bottom: 1px solid var(--ov-border, #2d3748);
  background: var(--ov-bg-surface, #151b23);
  box-sizing: border-box;
}
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-lb-strip) {
  border-bottom-color: var(--ov-border, #d0d7de);
  background: var(--ov-bg-subtle, #eef2f6);
}
:where(.ov-lb-pill) {
  appearance: none;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 24px;
  max-width: 240px;
  padding: 0 10px;
  border-radius: 999px;
  border: 1px solid var(--ov-border, #2d3748);
  background: var(--ov-bg-elevated, #1c2430);
  color: var(--ov-text-secondary, #c3cedc);
  font: 500 11.5px/1 var(--ov-font-sans, system-ui, -apple-system, sans-serif);
  white-space: nowrap;
  flex-shrink: 0;
  cursor: pointer;
  overflow: hidden;
  box-sizing: border-box;
}
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-lb-pill) {
  border-color: var(--ov-border, #cbd5e1);
  background: #ffffff;
  color: var(--ov-text-secondary, #334155);
}
:where(.ov-lb-pill:hover) {
  background: var(--ov-bg-hover, #232d3b);
  border-color: var(--ov-border-strong, #435066);
  color: var(--ov-text-primary, #f0f4f8);
}
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-lb-pill:hover) {
  background: var(--ov-bg-hover, #e6ecf3);
  border-color: var(--ov-border-strong, #9aa5b4);
  color: var(--ov-text-primary, #17202a);
}
:where(.ov-lb-pill.is-active) {
  background: rgba(37, 99, 235, 0.22);
  border-color: #60a5fa;
  color: #dbeafe;
  font-weight: 700;
}
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-lb-pill.is-active) {
  background: #dbeafe;
  border-color: #2563eb;
  color: #1e3a8a;
  font-weight: 700;
}
:where(.ov-lb-pill-num) {
  font-family: var(--ov-font-mono, monospace);
  font-variant-numeric: tabular-nums;
  opacity: 0.78;
  flex: 0 0 auto;
}
:where(.ov-lb-pill-name) {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
}
:where(.ov-lightbox-controls) {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: nowrap;
  box-sizing: border-box;
}
:where(.ov-lightbox-nav-group) {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: nowrap;
  box-sizing: border-box;
}
:where(.ov-lightbox-btn) {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  min-height: 29px;
  padding: 3px 10px;
  border-radius: 999px;
  border: 1px solid var(--ov-border, #2d3748);
  background: var(--ov-bg-surface, #151b23);
  color: var(--ov-text-primary, #f0f4f8);
  font: 600 11.5px/1.2 var(--ov-font-sans, system-ui, -apple-system, sans-serif);
  text-decoration: none;
  white-space: nowrap;
  flex-shrink: 0;
  cursor: pointer;
  box-sizing: border-box;
}
:where(.ov-lightbox-controls .ov-lightbox-btn) {
  height: 29px;
  padding: 3px 6px;
  text-align: center;
  overflow: hidden;
}
:where(.ov-lightbox-controls .ov-lb-verify) {
  width: 112px;
  flex: 0 0 112px;
  text-align: center;
  justify-content: center;
}
:where(.ov-lightbox-controls .ov-lb-download) {
  width: 84px;
  flex: 0 0 84px;
  text-align: center;
  justify-content: center;
}
:where(.ov-lightbox-controls .ov-lb-prev),
:where(.ov-lightbox-controls .ov-lb-next) {
  width: 74px;
  flex: 0 0 74px;
  justify-content: center;
}
:where(.ov-lightbox-controls .ov-lb-split) {
  width: 92px;
  flex: 0 0 92px;
  justify-content: center;
}
:where(.ov-lightbox-controls .ov-lb-close) {
  width: 32px;
  flex: 0 0 32px;
  padding: 0;
  justify-content: center;
}
.ov-lightbox-backdrop .ov-lightbox-controls .ov-lightbox-btn.is-close-split,
.ov-lightbox-backdrop[data-journal-theme="light"] .ov-lightbox-controls .ov-lightbox-btn.is-close-split {
  width: 112px;
  flex: 0 0 112px;
  padding: 3px 8px;
  justify-content: center;
  background: #dc2626;
  color: #ffffff;
  border-color: #b91c1c;
  font-weight: 700;
}
.ov-lightbox-backdrop .ov-lightbox-controls .ov-lightbox-btn.is-close-split:hover:not(:disabled),
.ov-lightbox-backdrop[data-journal-theme="light"] .ov-lightbox-controls .ov-lightbox-btn.is-close-split:hover:not(:disabled) {
  background: #b91c1c;
  color: #ffffff;
  border-color: #991b1b;
}
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-lightbox-btn) {
  border-color: var(--ov-border, #d0d7de);
  background: var(--ov-bg-surface, #ffffff);
  color: var(--ov-text-primary, #17202a);
}
:where(.ov-lightbox-btn:hover:not(:disabled)) {
  background: var(--ov-bg-hover, #232d3b);
  border-color: var(--ov-border-strong, #435066);
}
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-lightbox-btn:hover:not(:disabled)) {
  background: var(--ov-bg-hover, #e6ecf3);
  border-color: var(--ov-border-strong, #9aa5b4);
}
:where(.ov-lightbox-btn:disabled) {
  opacity: 1;
  color: var(--ov-text-disabled, #576577);
  background: var(--ov-bg-subtle, #eef2f6);
  border-color: var(--ov-border, #d0d7de);
  cursor: not-allowed;
}
:where(.ov-lightbox-btn[aria-pressed="true"]) {
  background: rgba(59, 130, 246, 0.22);
  border-color: var(--ov-accent, #79b8ff);
  color: var(--ov-accent, #79b8ff);
}
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-lightbox-btn[aria-pressed="true"]) {
  background: rgba(37, 99, 235, 0.12);
  border-color: var(--ov-accent, #1d4ed8);
  color: var(--ov-accent, #1d4ed8);
}
:where(.ov-lightbox-btn.is-primary) {
  background: var(--ov-accent-btn-bg, #2563eb);
  border-color: var(--ov-accent-btn-bg, #2563eb);
  color: #ffffff;
}
:where(.ov-lightbox-btn.is-primary:hover:not(:disabled)) {
  filter: brightness(1.08);
}
:where(.ov-lightbox-btn.is-primary:disabled) {
  opacity: 1;
  color: var(--ov-text-disabled, #576577);
  background: var(--ov-bg-subtle, #eef2f6);
  border-color: var(--ov-border, #d0d7de);
  cursor: not-allowed;
}
:where(.ov-lightbox-zoom-pct), :where(.ov-lightbox-counter) {
  font: 600 11.5px/1.2 var(--ov-font-mono, monospace);
  color: var(--ov-text-secondary, #c3cedc);
  min-width: 40px;
  text-align: center;
  white-space: nowrap;
  box-sizing: border-box;
}
:where(.ov-lightbox-counter) {
  width: 56px;
  flex: 0 0 56px;
  font-variant-numeric: tabular-nums;
}
.ov-lightbox-backdrop .ov-stage-zoom-bar,
.ov-lightbox-backdrop[data-journal-theme="light"] .ov-stage-zoom-bar {
  position: absolute;
  top: 10px;
  left: 12px;
  z-index: 4;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 6px;
  border-radius: 999px;
  border: 1px solid rgba(148, 163, 184, 0.3);
  background: rgba(15, 23, 42, 0.88);
  backdrop-filter: blur(8px);
  box-shadow: 0 6px 20px rgba(0, 0, 0, 0.38);
  box-sizing: border-box;
}
.ov-lightbox-backdrop .ov-stage-zoom-bar .ov-lightbox-btn,
.ov-lightbox-backdrop[data-journal-theme="light"] .ov-stage-zoom-bar .ov-lightbox-btn {
  min-height: 24px;
  height: 24px;
  padding: 2px 8px;
  font-size: 11px;
  background: rgba(30, 41, 59, 0.9);
  border-color: rgba(148, 163, 184, 0.32);
  color: #e2e8f0;
}
.ov-lightbox-backdrop .ov-stage-zoom-bar .ov-lightbox-btn:hover:not(:disabled),
.ov-lightbox-backdrop[data-journal-theme="light"] .ov-stage-zoom-bar .ov-lightbox-btn:hover:not(:disabled) {
  background: rgba(51, 65, 85, 0.95);
  border-color: rgba(148, 163, 184, 0.55);
  color: #ffffff;
}
.ov-lightbox-backdrop .ov-stage-zoom-bar .ov-lightbox-btn[aria-pressed="true"],
.ov-lightbox-backdrop[data-journal-theme="light"] .ov-stage-zoom-bar .ov-lightbox-btn[aria-pressed="true"] {
  background: rgba(37, 99, 235, 0.34);
  border-color: #60a5fa;
  color: #dbeafe;
}
.ov-lightbox-backdrop .ov-stage-zoom-bar .ov-lightbox-zoom-pct,
.ov-lightbox-backdrop[data-journal-theme="light"] .ov-stage-zoom-bar .ov-lightbox-zoom-pct {
  min-width: 38px;
  font-size: 11px;
  font-variant-numeric: tabular-nums;
  color: #cbd5e1;
}
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-lightbox-counter) {
  color: var(--ov-text-secondary, #334155);
}
:where(.ov-sha-banner) {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 12px;
  padding: 6px 14px;
  border-bottom: 1px solid var(--ov-border, #2d3748);
  background: var(--ov-bg-subtle, #11161d);
  font: 500 12px/1.35 var(--ov-font-sans, system-ui, -apple-system, sans-serif);
}
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-sha-banner) {
  border-bottom-color: var(--ov-border, #d0d7de);
  background: var(--ov-bg-subtle, #eef2f6);
}
:where(.ov-sha-badge) {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 9px;
  border-radius: 999px;
  font: 700 11px/1.2 var(--ov-font-sans, system-ui, -apple-system, sans-serif);
  white-space: nowrap;
  background: var(--ov-bg-elevated, #1c2430);
  color: var(--ov-text-secondary, #c3cedc);
  border: 1px solid var(--ov-border, #2d3748);
}
:where(.ov-sha-badge[data-tone="good"]) { background: rgba(86, 211, 100, 0.16); color: #56d364; border-color: rgba(86, 211, 100, 0.45); }
:where(.ov-sha-badge[data-tone="bad"]) { background: rgba(255, 123, 114, 0.16); color: #ff7b72; border-color: rgba(255, 123, 114, 0.45); }
:where(.ov-sha-badge[data-tone="warn"]) { background: rgba(227, 179, 65, 0.16); color: #e3b341; border-color: rgba(227, 179, 65, 0.45); }
:where(.ov-sha-badge[data-tone="info"]) { background: rgba(121, 184, 255, 0.16); color: #79b8ff; border-color: rgba(121, 184, 255, 0.45); }
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-sha-badge[data-tone="good"]) { background: #dcfce7; color: #166534; border-color: #86efac; }
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-sha-badge[data-tone="bad"]) { background: #fee2e2; color: #991b1b; border-color: #fca5a5; }
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-sha-badge[data-tone="warn"]) { background: #fef3c7; color: #92400e; border-color: #fcd34d; }
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-sha-badge[data-tone="info"]) { background: #dbeafe; color: #1d4ed8; border-color: #93c5fd; }
:where(.ov-sha-hash) {
  font: 12px/1.3 var(--ov-font-mono, monospace);
  color: var(--ov-text-secondary, #c3cedc);
  word-break: break-all;
  user-select: all;
}
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-sha-hash) {
  color: var(--ov-text-secondary, #334155);
}
/* Dark neutral slate media stage in BOTH Light and Dark themes */
.ov-lightbox-backdrop .ov-lightbox-stage,
.ov-lightbox-backdrop[data-journal-theme="light"] .ov-lightbox-stage {
  position: relative;
  flex: 1 1 auto;
  min-height: 180px;
  min-width: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  padding: 0;
  background: #0f172a;
  color: #e2e8f0;
}
.ov-lightbox-backdrop .ov-lb-split-stage {
  flex: 1 1 auto;
  min-height: 0;
  min-width: 0;
  display: grid;
  grid-template-columns: minmax(0, 1.35fr) minmax(260px, 1fr);
  overflow: hidden;
}
.ov-lightbox-backdrop .ov-lb-media-col {
  position: relative;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: #0f172a;
}
.ov-lightbox-backdrop .ov-lb-log-col {
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: #111c33;
  border-left: 1px solid rgba(148, 163, 184, 0.22);
  color: #e2e8f0;
}
.ov-lightbox-backdrop .ov-lb-log-head {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 7px 10px;
  background: #0b1324;
  border-bottom: 1px solid rgba(148, 163, 184, 0.2);
  min-width: 0;
}
.ov-lightbox-backdrop .ov-lb-log-title {
  min-width: 0;
  font: 600 11.5px/1.25 var(--ov-font-mono, monospace);
  color: #e2e8f0;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.ov-lightbox-backdrop .ov-lb-log-meta {
  font: 500 11px/1.2 var(--ov-font-mono, monospace);
  color: #94a3b8;
  white-space: nowrap;
  flex: 0 0 auto;
}
.ov-lightbox-backdrop .ov-lb-log-actions {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex: 0 0 auto;
}
.ov-lightbox-backdrop .ov-lb-stage-btn,
.ov-lightbox-backdrop[data-journal-theme="light"] .ov-lb-stage-btn {
  min-height: 24px;
  height: 24px;
  padding: 2px 9px;
  font-size: 11px;
  background: rgba(30, 41, 59, 0.92);
  border-color: rgba(148, 163, 184, 0.3);
  color: #e2e8f0;
}
.ov-lightbox-backdrop .ov-lb-stage-btn:hover:not(:disabled),
.ov-lightbox-backdrop[data-journal-theme="light"] .ov-lb-stage-btn:hover:not(:disabled) {
  background: rgba(51, 65, 85, 0.96);
  border-color: rgba(148, 163, 184, 0.55);
  color: #ffffff;
}
.ov-lightbox-backdrop .ov-lb-log-pre {
  margin: 0;
  flex: 1 1 auto;
  min-height: 0;
  overflow: auto;
  scrollbar-width: thin;
  -webkit-overflow-scrolling: touch;
  padding: 10px 12px;
  white-space: pre;
  font: 11.5px/1.5 var(--ov-font-mono, monospace);
  color: #e2e8f0;
  background: #111c33;
}
.ov-lightbox-backdrop .ov-lb-log-pre.is-wrapped {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  word-break: break-word;
}
.ov-lightbox-backdrop .ov-lb-stage-btn[aria-pressed="true"],
.ov-lightbox-backdrop[data-journal-theme="light"] .ov-lb-stage-btn[aria-pressed="true"] {
  background: rgba(37, 99, 235, 0.34);
  border-color: #60a5fa;
  color: #dbeafe;
}
:where(.ov-lightbox-img-wrap) {
  position: relative;
  flex: 1 1 auto;
  width: 100%;
  height: 100%;
  min-height: 0;
  box-sizing: border-box;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 12px;
  padding-top: 48px;
  overflow: hidden;
  touch-action: none;
  user-select: none;
}
:where(.ov-lightbox-img-wrap.is-pannable) { cursor: grab; }
:where(.ov-lightbox-img-wrap.is-panning) { cursor: grabbing; }
:where(.ov-lightbox-img) {
  display: block;
  transform-origin: center center;
}
.ov-lightbox-backdrop .ov-lightbox-stage .ov-lightbox-img.is-fit {
  width: auto;
  height: auto;
  max-width: 100%;
  max-height: 100%;
  object-fit: contain;
  border-radius: 6px;
  border: 1px solid rgba(148, 163, 184, 0.22);
  box-shadow: 0 12px 32px rgba(0, 0, 0, 0.44);
}
.ov-lightbox-backdrop .ov-lightbox-stage .ov-lightbox-img.is-loading {
  opacity: 0;
  border-color: transparent;
  box-shadow: none;
}
:where(.ov-lightbox-stage-dims) {
  position: absolute;
  top: 10px;
  right: 12px;
  z-index: 2;
  padding: 2px 8px;
  border-radius: 999px;
  font: 600 11px/1.3 var(--ov-font-mono, monospace);
  background: rgba(15, 23, 42, 0.86);
  border: 1px solid rgba(148, 163, 184, 0.28);
  color: #e2e8f0;
  pointer-events: none;
}
.ov-lightbox-backdrop .ov-lightbox-code-wrap,
.ov-lightbox-backdrop[data-journal-theme="light"] .ov-lightbox-code-wrap {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: #0f172a;
  color: #e2e8f0;
}
.ov-lightbox-backdrop .ov-lightbox-code-bar,
.ov-lightbox-backdrop[data-journal-theme="light"] .ov-lightbox-code-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 7px 12px;
  border-bottom: 1px solid rgba(148, 163, 184, 0.2);
  background: #0b1324;
  font: 500 11.5px/1.3 var(--ov-font-mono, monospace);
  color: #cbd5e1;
}
.ov-lightbox-backdrop .ov-lightbox-code,
.ov-lightbox-backdrop[data-journal-theme="light"] .ov-lightbox-code {
  margin: 0;
  flex: 1 1 auto;
  min-height: 0;
  overflow: auto;
  scrollbar-width: thin;
  -webkit-overflow-scrolling: touch;
  padding: 12px 14px;
  white-space: pre;
  font: 12px/1.5 var(--ov-font-mono, monospace);
  color: #e2e8f0;
  background: #111c33;
}
.ov-lightbox-backdrop .ov-lightbox-code.is-wrapped,
.ov-lightbox-backdrop[data-journal-theme="light"] .ov-lightbox-code.is-wrapped {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  word-break: break-word;
}
.ov-lightbox-backdrop .ov-lb-meta-card {
  margin: auto;
  width: min(560px, calc(100% - 32px));
  padding: 20px 22px;
  border-radius: 10px;
  background: #111c33;
  border: 1px solid rgba(148, 163, 184, 0.24);
  color: #e2e8f0;
  display: flex;
  flex-direction: column;
  gap: 12px;
  box-shadow: 0 18px 42px rgba(0, 0, 0, 0.36);
  box-sizing: border-box;
}
.ov-lightbox-backdrop .ov-lb-meta-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  min-width: 0;
}
.ov-lightbox-backdrop .ov-lb-meta-title {
  margin: 0;
  font: 700 14.5px/1.3 var(--ov-font-sans, system-ui, -apple-system, sans-serif);
  color: #f8fafc;
  word-break: break-all;
}
.ov-lightbox-backdrop .ov-lb-meta-type {
  flex: 0 0 auto;
  padding: 2px 9px;
  border-radius: 999px;
  background: rgba(59, 130, 246, 0.2);
  border: 1px solid rgba(96, 165, 250, 0.45);
  color: #bfdbfe;
  font: 600 11px/1.3 var(--ov-font-mono, monospace);
  white-space: nowrap;
}
.ov-lightbox-backdrop .ov-lb-meta-msg {
  margin: 0;
  font: 12.5px/1.45 var(--ov-font-sans, system-ui, -apple-system, sans-serif);
  color: #cbd5e1;
}
.ov-lightbox-backdrop .ov-lb-meta-grid {
  margin: 0;
  display: grid;
  grid-template-columns: 96px minmax(0, 1fr);
  gap: 6px 12px;
  font-size: 12px;
}
.ov-lightbox-backdrop .ov-lb-meta-grid dt {
  color: #94a3b8;
  font-weight: 600;
}
.ov-lightbox-backdrop .ov-lb-meta-grid dd {
  margin: 0;
  color: #e2e8f0;
  font-family: var(--ov-font-mono, monospace);
  word-break: break-all;
}
.ov-lightbox-backdrop .ov-lb-meta-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding-top: 4px;
}
:where(.ov-lightbox-empty) {
  margin: auto;
  padding: 24px;
  text-align: center;
  color: #cbd5e1;
}
:where(.ov-lightbox-review) {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 14px 12px;
  border-top: 1px solid var(--ov-border, #2d3748);
  background: var(--ov-bg-elevated, #1c2430);
}
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-lightbox-review) {
  border-top-color: var(--ov-border, #d0d7de);
  background: var(--ov-bg-elevated, #f8fafc);
}
.ov-lightbox-backdrop .ov-review-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: nowrap;
  min-width: 0;
}
.ov-lightbox-backdrop .ov-review-heading-group {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex: 0 0 auto;
  min-width: 0;
}
.ov-lightbox-backdrop .ov-review-heading {
  font: 700 12px/1.25 var(--ov-font-sans, system-ui, -apple-system, sans-serif);
  flex: 0 0 auto;
  white-space: nowrap;
}
.ov-lightbox-backdrop .ov-review-meta {
  font: 500 12px/1.25 var(--ov-font-sans, system-ui, -apple-system, sans-serif);
  color: var(--ov-text-muted, #9aa8ba);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
  max-width: 55%;
  flex: 0 1 auto;
}
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-review-meta) {
  color: var(--ov-text-muted, #4f5d70);
}
:where(.ov-review-verdicts) {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
:where(.ov-verdict-btn) {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 28px;
  min-height: 28px;
  padding: 0 12px;
  border-radius: 999px;
  border: 1px solid var(--ov-border, #2d3748);
  background: var(--ov-bg-surface, #151b23);
  color: var(--ov-text-primary, #f0f4f8);
  font: 600 12px/1 var(--ov-font-sans, system-ui, -apple-system, sans-serif);
  white-space: nowrap;
  cursor: pointer;
  box-sizing: border-box;
}
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-verdict-btn) {
  border-color: var(--ov-border, #d0d7de);
  background: var(--ov-bg-surface, #ffffff);
  color: var(--ov-text-primary, #17202a);
}
:where(.ov-verdict-btn[aria-pressed="true"][data-tone="good"]) { background: rgba(86, 211, 100, 0.2); border-color: #56d364; color: #56d364; }
:where(.ov-verdict-btn[aria-pressed="true"][data-tone="warn"]) { background: rgba(227, 179, 65, 0.2); border-color: #e3b341; color: #e3b341; }
:where(.ov-verdict-btn[aria-pressed="true"][data-tone="bad"]) { background: rgba(255, 123, 114, 0.16); border-color: #ff9e96; color: #ff9e96; }
:where(.ov-verdict-btn[aria-pressed="true"][data-tone="muted"]) { background: rgba(154, 168, 186, 0.2); border-color: #9aa8ba; color: #f0f4f8; }
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-verdict-btn[aria-pressed="true"][data-tone="good"]) { background: #dcfce7; border-color: #16a34a; color: #166534; }
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-verdict-btn[aria-pressed="true"][data-tone="warn"]) { background: #fef3c7; border-color: #d97706; color: #92400e; }
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-verdict-btn[aria-pressed="true"][data-tone="bad"]) { background: #fee2e2; border-color: #dc2626; color: #991b1b; }
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-verdict-btn[aria-pressed="true"][data-tone="muted"]) { background: #e2e8f0; border-color: #64748b; color: #334155; }
:where(.ov-review-form-row) {
  display: flex;
  align-items: stretch;
  gap: 8px;
  flex-wrap: wrap;
}
:where(.ov-review-note) {
  flex: 1 1 240px;
  min-height: 40px;
  max-height: 96px;
  resize: vertical;
  padding: 6px 10px;
  border-radius: 8px;
  border: 1px solid var(--ov-border, #2d3748);
  background: var(--ov-bg-surface, #151b23);
  color: var(--ov-text-primary, #f0f4f8);
  font: 400 12.5px/1.4 var(--ov-font-sans, system-ui, -apple-system, sans-serif);
  box-sizing: border-box;
}
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-review-note) {
  border-color: var(--ov-border, #d0d7de);
  background: var(--ov-bg-surface, #ffffff);
  color: var(--ov-text-primary, #17202a);
}
:where(.ov-review-actions) {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
:where(.ov-review-saved-badge) {
  font: 600 11.5px/1.25 var(--ov-font-sans, system-ui, -apple-system, sans-serif);
  color: var(--ov-good, #56d364);
  flex: 0 0 auto;
  white-space: nowrap;
}
:where(.ov-review-saved-badge[hidden]) { display: none !important; }
:where(.ov-review-saved-badge[data-status="saving"]) {
  color: var(--ov-text-muted, #9aa8ba);
}
:where(.ov-review-saved-badge[data-status="error"]) {
  color: var(--ov-bad, #ff7b72);
}
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-review-saved-badge) {
  color: var(--ov-good, #166534);
}
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-review-saved-badge[data-status="saving"]) {
  color: var(--ov-text-muted, #4f5d70);
}
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-review-saved-badge[data-status="error"]) {
  color: var(--ov-bad, #b91c1c);
}
:where(.ov-review-hint) {
  font: 500 11.5px/1.25 var(--ov-font-sans, system-ui, -apple-system, sans-serif);
  color: var(--ov-text-muted, #9aa8ba);
}
:where(.ov-lightbox-backdrop[data-journal-theme="light"] .ov-review-hint) {
  color: var(--ov-text-muted, #4f5d70);
}
`;
  document.head.appendChild(style);
}

export function createEvidenceLightbox({
  esc = fallbackEsc,
  api,
  resolveImageUrl,
  resolveDownloadUrl,
  fetchSnippet,
  formatTimestamp,
  onReviewSaved,
  onAutoSave,
  onAmendRequested,
  onRetractRequested,
  onStateChange,
  playSound,
  toast,
  isPeekOpen,
  hidePeek,
} = {}) {
  const safeEsc = typeof esc === "function" ? esc : fallbackEsc;
  const imgResolver = typeof resolveImageUrl === "function" ? resolveImageUrl : defaultResolveImageUrl;
  const dlResolver = typeof resolveDownloadUrl === "function" ? resolveDownloadUrl : defaultResolveDownloadUrl;
  const externalFetchSnippet = typeof fetchSnippet === "function" ? fetchSnippet : null;
  const tsFormatter = typeof formatTimestamp === "function" ? formatTimestamp : ((v) => String(v || ""));
  const reviewSavedCb = typeof onReviewSaved === "function" ? onReviewSaved : null;
  const autoSaveCb = typeof onAutoSave === "function" ? onAutoSave : null;
  const amendCb = typeof onAmendRequested === "function" ? onAmendRequested : null;
  const retractCb = typeof onRetractRequested === "function" ? onRetractRequested : null;
  const stateChangeCb = typeof onStateChange === "function" ? onStateChange : null;
  const soundCb = typeof playSound === "function" ? playSound : (() => {});
  const toastCb = typeof toast === "function" ? toast : (() => {});
  const isPeekOpenFn = typeof isPeekOpen === "function" ? isPeekOpen : null;
  const hidePeekFn = typeof hidePeek === "function" ? hidePeek : null;

  const snippetCache = new Map();
  const shaCache = new Map();

  let backdropEl = null;
  let dialogEl = null;
  let lightboxOpen = false;
  let splitMode = false;
  let lastTriggerEl = null;
  let lastTriggerMeta = null;
  let lightboxItems = [];
  let activeItemIdx = 0;
  let lightboxReqSeq = 0;
  let verifyReqSeq = 0;
  let currentSnippetText = "";
  let currentSideLogText = "";
  let showSideLog = null; // null = auto (ON in modal >= 900px, OFF in split view)
  let wrapLogs = false;
  let zoomMode = "fit";
  let zoomScale = 1;
  let panX = 0;
  let panY = 0;
  let dragState = null;
  // Single tiny bounded draft slot for the active entry (zero unbounded cache growth).
  let activeDraftEntryId = "";
  let savedOutcome = "";
  let selectedOutcome = "";
  let savedNote = "";
  let draftNote = "";
  let noteDirty = false;
  let savingReview = false;
  let verifyingSha = false;
  let autoSaveTimer = null;
  let autoSaveStatus = ""; // "", "saving", "saved", "error"
  let docKeyHandlerBound = false;
  let docPointerHandlerBound = false;

  function safeResolveImg(ev) {
    const candidate = String(imgResolver(ev) || "").trim();
    if (isAllowedImageUrl(candidate)) return candidate;
    return defaultResolveImageUrl(ev);
  }

  function safeResolveDl(ev) {
    const candidate = String(dlResolver(ev) || "").trim();
    if (isAllowedDownloadUrl(candidate)) return candidate;
    return defaultResolveDownloadUrl(ev);
  }

  async function loadSnippet(pathOrUrl, maxLines, maxBytes) {
    const raw = String(pathOrUrl || "").trim();
    if (!raw) return null;
    const capUrl = cleanCaptureSnippetUrl(raw);
    const cleanTarget = capUrl || raw;
    const key = `${cleanTarget}|${maxLines}|${maxBytes}`;
    if (snippetCache.has(key)) return snippetCache.get(key);
    let res = null;
    if (externalFetchSnippet) {
      res = await externalFetchSnippet(cleanTarget, maxLines, maxBytes);
    } else if (capUrl) {
      const qs = `url=${encodeURIComponent(capUrl)}&max_lines=${encodeURIComponent(String(maxLines))}&max_bytes=${encodeURIComponent(String(maxBytes))}`;
      res = await callApi(api, `journal/capture-snippet?${qs}`);
    } else {
      const qs = `path=${encodeURIComponent(cleanTarget)}&max_lines=${encodeURIComponent(String(maxLines))}&max_bytes=${encodeURIComponent(String(maxBytes))}`;
      res = await callApi(api, `journal/evidence-snippet?${qs}`);
    }
    snippetCache.set(key, res);
    return res;
  }

  function normaliseOpenArgs({ entry, evidenceIndex = 0, items } = {}) {
    const flat = [];

    if (Array.isArray(items) && items.length) {
      for (let i = 0; i < items.length; i += 1) {
        const it = items[i];
        if (it && typeof it === "object" && "evidence" in it && "entry" in it) {
          flat.push({
            entry: it.entry,
            evidence: normaliseEvItem(it.evidence),
            evidenceIndex: Number.isFinite(Number(it.evidenceIndex)) ? Number(it.evidenceIndex) : i,
          });
        } else if (it && typeof it === "object" && (Array.isArray(it.evidence_refs) || "entry_kind" in it || "started_at" in it)) {
          const evs = defaultGetEvidenceList(it);
          evs.forEach((ev, idx) => {
            flat.push({ entry: it, evidence: ev, evidenceIndex: idx });
          });
        } else if (entry) {
          flat.push({ entry, evidence: normaliseEvItem(it), evidenceIndex: i });
        } else if (it && typeof it === "object") {
          flat.push({ entry: null, evidence: normaliseEvItem(it), evidenceIndex: i });
        }
      }
    } else if (entry) {
      const evs = defaultGetEvidenceList(entry);
      evs.forEach((ev, idx) => {
        flat.push({ entry, evidence: ev, evidenceIndex: idx });
      });
    }

    // Filter out bare non-file metadata stubs (kind "run" / "ledger" with no previewable/downloadable file).
    const inspectable = flat.filter((item) => !isBareMetadataStub(item?.evidence));
    if (!inspectable.length) return { flat: [], startIdx: 0 };

    const targetId = entry?.id !== undefined ? String(entry.id) : "";
    const targetEvIdx = Math.max(0, Number(evidenceIndex) || 0);
    let startIdx = -1;
    if (targetId) {
      startIdx = inspectable.findIndex((x) => String(x.entry?.id) === targetId && x.evidenceIndex === targetEvIdx);
      if (startIdx < 0) startIdx = inspectable.findIndex((x) => String(x.entry?.id) === targetId);
    }
    if (startIdx < 0) {
      startIdx = Math.min(inspectable.length - 1, targetEvIdx);
    }
    return { flat: inspectable, startIdx };
  }

  function currentItem() {
    return lightboxItems[activeItemIdx] || null;
  }

  function getEntryItems(entry) {
    if (!lightboxItems.length) return [];
    const hasId = hasValidEntryId(entry);
    const idStr = hasId ? String(entry.id) : "";
    const list = [];
    for (let i = 0; i < lightboxItems.length; i += 1) {
      const it = lightboxItems[i];
      const matches = hasId ? (String(it.entry?.id ?? "") === idStr) : (it.entry === entry);
      if (matches) {
        list.push({ flatIdx: i, item: it });
      }
    }
    return list;
  }

  function findPairedLogItem(entryItems, currentFlatIdx) {
    const candidates = entryItems.filter(
      (x) => x.flatIdx !== currentFlatIdx
        && x.item.evidence?.isText
        && (x.item.evidence.text || x.item.evidence.path || isCaptureTextUrl(x.item.evidence.url, x.item.evidence))
    );
    if (!candidates.length) return null;
    candidates.sort((a, b) => {
      const pa = logPriorityScore(a.item.evidence);
      const pb = logPriorityScore(b.item.evidence);
      if (pa !== pb) return pa - pb;
      return a.flatIdx - b.flatIdx;
    });
    return candidates[0];
  }

  function isSideLogEnabled() {
    if (showSideLog !== null) return Boolean(showSideLog);
    if (splitMode) return false;
    const vw = typeof window !== "undefined" ? (window.innerWidth || 1366) : 1366;
    return vw >= SIDE_LOG_MIN_WIDTH_PX;
  }

  function formatSnippetMeta(res, fallback) {
    if (res && typeof res === "object") {
      const parts = [];
      if (res.line_count !== undefined) parts.push(`${res.line_count}${res.truncated ? "+" : ""} lines`);
      if (res.byte_size !== undefined) parts.push(formatByteSize(res.byte_size));
      if (res.truncated) parts.push("truncated");
      if (parts.length) return parts.join(" · ");
    }
    return fallback;
  }

  function renderMetadataCardHtml(ev, dlUrl, canVerify, message = "") {
    const fname = ev.filename || ev.label || "Evidence";
    const typeLabel = detectFriendlyType(ev);
    const shaRes = shaCache.get(shaCacheKey(ev));
    const byteSize = ev.byteSize ?? shaRes?.byte_size ?? shaRes?.size_bytes ?? null;
    const sizeText = byteSize !== null && byteSize !== undefined ? formatByteSize(byteSize) : "";
    const shaText = String(shaRes?.sha256_actual || ev.sha256 || "").trim();
    const pathText = String(ev.path || ev.url || "").trim();
    const dlHtml = dlUrl
      ? `<a class="ov-lightbox-btn ov-lb-stage-btn" href="${safeEsc(dlUrl)}" download>Download</a>`
      : `<button type="button" class="ov-lightbox-btn ov-lb-stage-btn" disabled>Download</button>`;
    const msg = message || (dlUrl
      ? "No inline preview available for this artefact type. Use Download to inspect a local copy."
      : "No inline preview available for this artefact.");
    return `
      <div class="ov-lb-meta-card">
        <div class="ov-lb-meta-head">
          <h3 class="ov-lb-meta-title">${safeEsc(fname)}</h3>
          <span class="ov-lb-meta-type">${safeEsc(typeLabel)}</span>
        </div>
        <p class="ov-lb-meta-msg">${safeEsc(msg)}</p>
        <dl class="ov-lb-meta-grid">
          <dt>Filename</dt>
          <dd>${safeEsc(fname)}</dd>
          <dt>Type</dt>
          <dd>${safeEsc(typeLabel)}</dd>
          ${pathText ? `<dt>Path</dt><dd>${safeEsc(pathText)}</dd>` : ""}
          ${ev.run_id ? `<dt>Run ID</dt><dd>${safeEsc(ev.run_id)}</dd>` : ""}
          ${ev.head ? `<dt>Ledger head</dt><dd>${safeEsc(ev.head)}</dd>` : ""}
          ${ev.valid !== null && ev.valid !== undefined ? `<dt>Integrity</dt><dd>${ev.valid ? "Valid" : "Invalid"}</dd>` : ""}
          ${sizeText ? `<dt>Size</dt><dd>${safeEsc(sizeText)}</dd>` : ""}
          ${shaText ? `<dt>SHA-256</dt><dd>${safeEsc(shaText)}</dd>` : ""}
        </dl>
        <div class="ov-lb-meta-actions">
          <button type="button" class="ov-lightbox-btn ov-lb-stage-btn" data-ov-action="verify-sha" ${(!canVerify || verifyingSha) ? "disabled" : ""}>${verifyingSha ? "Verifying…" : "Verify SHA-256"}</button>
          ${dlHtml}
        </div>
      </div>
    `;
  }

  function renderArtefactStripHtml(entryItems) {
    const visibleItems = entryItems.filter((entryItem) => !isBareMetadataStub(entryItem?.item?.evidence));
    if (!visibleItems.length) return "";
    return `
      <div class="ov-lb-strip" role="tablist" aria-label="Artefacts for current entry">
        ${visibleItems.map((entryItem, idx) => {
          const evItem = entryItem.item.evidence;
          const isActive = entryItem.flatIdx === activeItemIdx;
          const label = evItem.filename || evItem.label || `Artefact ${idx + 1}`;
          return `<button type="button" class="ov-lb-pill${isActive ? " is-active" : ""}" data-ov-lb-jump="${entryItem.flatIdx}" title="${safeEsc(label)}"${isActive ? ' aria-current="true"' : ""}><span class="ov-lb-pill-num">${idx + 1}.</span><span class="ov-lb-pill-name">${safeEsc(label)}</span></button>`;
        }).join("")}
      </div>
    `;
  }

  function resetZoomState() {
    zoomMode = "fit";
    zoomScale = 1;
    panX = 0;
    panY = 0;
    dragState = null;
  }

  function applyImageTransform() {
    if (!dialogEl) return;
    const img = dialogEl.querySelector(".ov-lightbox-img");
    const wrap = dialogEl.querySelector(".ov-lightbox-img-wrap");
    const pctEl = dialogEl.querySelector(".ov-lightbox-zoom-pct");
    if (!img) return;
    if (zoomMode === "fit") {
      img.classList.add("is-fit");
      img.style.transform = "";
      if (wrap) wrap.classList.remove("is-pannable", "is-panning");
      if (pctEl) pctEl.textContent = "Fit";
    } else {
      img.classList.remove("is-fit");
      img.style.transform = `translate(${panX}px, ${panY}px) scale(${zoomScale})`;
      if (wrap) wrap.classList.toggle("is-pannable", zoomScale > 1);
      if (pctEl) pctEl.textContent = `${Math.round(zoomScale * 100)}%`;
    }
  }

  function setCustomZoom(nextScale) {
    const clamped = Math.max(0.25, Math.min(5, Math.round(nextScale * 100) / 100));
    zoomMode = "custom";
    zoomScale = clamped;
    if (zoomScale <= 1) {
      panX = 0;
      panY = 0;
    }
    applyImageTransform();
  }

  function shaCacheKey(ev) {
    return `${ev?.path || ev?.url || ""}|${String(ev?.sha256 || "").toLowerCase()}`;
  }

  function shaBannerHtml(ev) {
    if (verifyingSha) {
      return `
        <div class="ov-sha-banner" role="status" aria-live="polite">
          <span class="ov-sha-badge" data-tone="info">VERIFYING</span>
          <span class="ov-sha-hash">Computing SHA-256 digest…</span>
        </div>
      `;
    }
    const res = shaCache.get(shaCacheKey(ev));
    if (!res) return "";
    if (res.error) {
      return `
        <div class="ov-sha-banner" role="status" aria-live="polite">
          <span class="ov-sha-badge" data-tone="bad">ERROR</span>
          <span class="ov-sha-hash">${safeEsc(res.error)}</span>
        </div>
      `;
    }
    if (res.present_on_disk === false) {
      return `
        <div class="ov-sha-banner" role="status" aria-live="polite">
          <span class="ov-sha-badge" data-tone="warn">MISSING</span>
          <span class="ov-sha-hash">Evidence file is missing on disk.</span>
        </div>
      `;
    }
    const actual = String(res.sha256_actual || "").trim();
    const expected = String(res.sha256_expected || ev.sha256 || "").trim();
    if (res.hash_match === true) {
      return `
        <div class="ov-sha-banner" role="status" aria-live="polite">
          <span class="ov-sha-badge" data-tone="good">MATCH</span>
          <span class="ov-sha-hash" title="Actual SHA-256 (${safeEsc(shortDigest(actual))})">${safeEsc(actual)}</span>
        </div>
      `;
    }
    if (res.hash_match === false) {
      return `
        <div class="ov-sha-banner" role="status" aria-live="polite">
          <span class="ov-sha-badge" data-tone="bad">MISMATCH</span>
          <span class="ov-sha-hash">Actual: ${safeEsc(actual)}${expected ? ` · Expected: ${safeEsc(expected)}` : ""}</span>
        </div>
      `;
    }
    return `
      <div class="ov-sha-banner" role="status" aria-live="polite">
        <span class="ov-sha-badge" data-tone="info">COMPUTED</span>
        <span class="ov-sha-hash">${safeEsc(actual)}</span>
      </div>
    `;
  }

  function clearAutoSaveTimer() {
    if (autoSaveTimer !== null) {
      clearTimeout(autoSaveTimer);
      autoSaveTimer = null;
    }
  }

  function statusLabelText() {
    if (savingReview || autoSaveStatus === "saving") return "Saving…";
    if (autoSaveStatus === "saved") return "Saved";
    if (autoSaveStatus === "error") return "Save failed";
    return "";
  }

  function updateSaveStatusUi() {
    if (!dialogEl) return;
    const statusEl = dialogEl.querySelector("[data-ov-save-status]");
    if (!statusEl) return;
    const text = statusLabelText();
    const state = (savingReview || autoSaveStatus === "saving") ? "saving" : autoSaveStatus;
    statusEl.setAttribute("data-status", state || "");
    statusEl.textContent = text;
    statusEl.hidden = !text;
  }

  function seedReviewDraftFromCurrent() {
    const item = currentItem();
    const entry = item?.entry;
    activeDraftEntryId = hasValidEntryId(entry) ? String(entry.id) : "";
    savedOutcome = entryReviewOutcome(entry);
    selectedOutcome = savedOutcome;
    savedNote = entryNoteText(entry);
    draftNote = savedNote;
    noteDirty = false;
    autoSaveStatus = "";
  }

  function hasValidEntryId(entry) {
    return Boolean(entry?.id !== undefined && entry?.id !== null && String(entry.id).trim() !== "");
  }

  function hasUnsavedChanges() {
    return draftNote !== savedNote || selectedOutcome !== savedOutcome;
  }

  function isSaveDisabled(entry) {
    if (savingReview || !hasValidEntryId(entry)) return true;
    return !selectedOutcome && !noteDirty;
  }

  function scheduleAutoSave() {
    clearAutoSaveTimer();
    const entry = currentItem()?.entry;
    if (!hasValidEntryId(entry)) return;
    if (!hasUnsavedChanges()) {
      noteDirty = false;
      updateSaveButtonsUi();
      return;
    }
    autoSaveStatus = "";
    updateSaveStatusUi();
    autoSaveTimer = setTimeout(() => {
      autoSaveTimer = null;
      void flushAutoSave({ fromTimer: true });
    }, AUTO_SAVE_DEBOUNCE_MS);
  }

  function updateWrapLogsUi() {
    if (!dialogEl) return;
    dialogEl.querySelectorAll(".ov-lb-log-pre, .ov-lightbox-code").forEach((pre) => {
      pre.classList.toggle("is-wrapped", wrapLogs);
    });
    dialogEl.querySelectorAll('[data-ov-action="toggle-wrap-log"]').forEach((btn) => {
      btn.setAttribute("aria-pressed", wrapLogs ? "true" : "false");
    });
  }

  function updateSaveButtonsUi() {
    if (!dialogEl) return;
    const entry = currentItem()?.entry;
    const disabled = isSaveDisabled(entry);
    const saveBtn = dialogEl.querySelector('[data-ov-action="save"]');
    const saveExitBtn = dialogEl.querySelector('[data-ov-action="save-exit"]');
    const saveNextBtn = dialogEl.querySelector('[data-ov-action="save-next"]');
    const hintEl = dialogEl.querySelector(".ov-review-hint");
    if (saveBtn) saveBtn.disabled = disabled;
    if (saveExitBtn) saveExitBtn.disabled = disabled;
    if (saveNextBtn) saveNextBtn.disabled = disabled;
    if (hintEl) hintEl.hidden = !(hasValidEntryId(entry) && !selectedOutcome && !noteDirty);
    updateSaveStatusUi();
  }

  function handleDocPointerDown(e) {
    if (!lightboxOpen || !splitMode) return;
    const target = e.target;
    if (!target || typeof target.closest !== "function") return;
    // Ignore clicks inside Split View dialog itself.
    if (dialogEl && dialogEl.contains(target)) return;
    // Ignore clicks inside any Journal modal / palette / hover peek / popovers / verdict dropdown layered above.
    if (target.closest("#ov-modal-root, .ov-modal-backdrop, .ov-palette-backdrop, .ov-cmd-backdrop, .ov-peek-popover, .ov-verdict-select, [data-ov-verdict-select], .ov-verdict-wrap, #ov-filters-btn, .ov-filters-pop, .ov-settings-popover, .ov-col-filter-pop, .ov-multi-pop, [data-ov-action=\"toggle-filters-pop\"], [data-ov-action=\"toggle-settings\"], [data-ov-action=\"open-manual\"]")) return;
    const otherDialog = target.closest('[role="dialog"]');
    if (otherDialog && otherDialog !== dialogEl) return;
    // Ignore clicking another evidence chip (swaps directly to that artefact).
    if (target.closest("[data-j-ev-chip]")) return;
    // Flush auto-save immediately and cleanly close Split View.
    void flushAutoSave();
    close({ skipFlush: true });
  }

  function ensureDocPointerListener() {
    if (docPointerHandlerBound || typeof document === "undefined") return;
    document.addEventListener("pointerdown", handleDocPointerDown, true);
    docPointerHandlerBound = true;
  }

  function ensureLightboxEl() {
    if (typeof document === "undefined") return null;
    if (backdropEl && dialogEl) return backdropEl;
    injectLightboxStylesOnce();

    backdropEl = document.createElement("div");
    backdropEl.className = "ov-lightbox-backdrop";
    backdropEl.hidden = true;

    dialogEl = document.createElement("div");
    dialogEl.className = "ov-lightbox-dialog";
    dialogEl.setAttribute("role", "dialog");
    dialogEl.setAttribute("aria-modal", "true");
    dialogEl.setAttribute("aria-labelledby", TITLE_ID);
    dialogEl.setAttribute("tabindex", "-1");

    backdropEl.appendChild(dialogEl);

    backdropEl.addEventListener("click", (e) => {
      if (!splitMode && e.target === backdropEl) {
        close();
      }
    });

    dialogEl.addEventListener("click", handleDialogClick);
    dialogEl.addEventListener("input", (e) => {
      if (e.target && e.target.classList && e.target.classList.contains("ov-review-note")) {
        draftNote = String(e.target.value || "");
        noteDirty = hasUnsavedChanges();
        scheduleAutoSave();
        updateSaveButtonsUi();
      }
    });
    dialogEl.addEventListener("focusout", (e) => {
      if (e.target && e.target.classList && e.target.classList.contains("ov-review-note")) {
        void flushAutoSave();
      }
    });

    document.body.appendChild(backdropEl);
    return backdropEl;
  }

  function ensureDocKeyListener() {
    if (docKeyHandlerBound || typeof document === "undefined") return;
    document.addEventListener("keydown", handleGlobalKeydown);
    docKeyHandlerBound = true;
  }

  function renderLightbox() {
    const el = ensureLightboxEl();
    const item = currentItem();
    if (!el || !dialogEl || !item) return;

    syncThemeFromWorkspace(el);
    el.classList.toggle("is-split", splitMode);
    dialogEl.setAttribute("aria-modal", splitMode ? "false" : "true");

    const { entry, evidence: ev } = item;
    const badge = entryDisplayBadge(entry);
    const filename = ev.filename || ev.label || "Evidence";
    const total = lightboxItems.length;
    const hasPrev = activeItemIdx > 0;
    const hasNext = activeItemIdx < total - 1;
    const dlUrl = safeResolveDl(ev);
    const imgUrl = ev.isImage ? safeResolveImg(ev) : "";
    const tsLabel = entry?.started_at ? tsFormatter(entry.started_at) : "";
    const deviceAlias = entryDeviceAlias(entry);
    const zoomDisabled = !ev.isImage || !imgUrl;
    const canVerify = Boolean(ev.path || ev.url);
    const hasEntryId = hasValidEntryId(entry);
    const saveDisabled = isSaveDisabled(entry);
    const showHint = hasEntryId && !selectedOutcome && !noteDirty;
    const reqId = ++lightboxReqSeq;
    const entryItems = getEntryItems(entry);
    const pairedLog = (ev.isImage && imgUrl) ? findPairedLogItem(entryItems, activeItemIdx) : null;
    const sideLogVisible = Boolean(pairedLog && isSideLogEnabled());

    const zoomBarHtml = (ev.isImage && imgUrl) ? `
      <div class="ov-stage-zoom-bar" role="group" aria-label="Image zoom controls">
        <button type="button" class="ov-lightbox-btn" data-ov-action="zoom-fit" ${zoomDisabled ? "disabled" : ""}>Fit</button>
        <button type="button" class="ov-lightbox-btn" data-ov-action="zoom-100" ${zoomDisabled ? "disabled" : ""}>100%</button>
        <button type="button" class="ov-lightbox-btn" data-ov-action="zoom-out" aria-label="Zoom out" ${zoomDisabled ? "disabled" : ""}>−</button>
        <span class="ov-lightbox-zoom-pct">Fit</span>
        <button type="button" class="ov-lightbox-btn" data-ov-action="zoom-in" aria-label="Zoom in" ${zoomDisabled ? "disabled" : ""}>+</button>
        ${pairedLog ? `<button type="button" class="ov-lightbox-btn" data-ov-action="toggle-side-log" aria-pressed="${sideLogVisible ? "true" : "false"}">${sideLogVisible ? "Hide log" : "Show log"}</button>` : ""}
      </div>
    ` : "";

    let stageHtml = "";
    currentSideLogText = "";
    if (ev.isImage && imgUrl) {
      const dimsHtml = `<span class="ov-lightbox-stage-dims" hidden></span>`;
      const mediaHtml = `
        <div class="ov-lightbox-img-wrap">
          <img class="ov-lightbox-img is-fit is-loading" src="${safeEsc(imgUrl)}" alt="${safeEsc(ev.label || filename)}" draggable="false" />
        </div>
        ${zoomBarHtml}
        ${dimsHtml}
      `;
      if (sideLogVisible && pairedLog) {
        const logEv = pairedLog.item.evidence;
        const logSrc = resolveSnippetSource(logEv);
        const logName = logEv.filename || logEv.label || "Log";
        const initialLogText = logEv.text ? maybePrettyJson(logEv.text, logEv) : "";
        currentSideLogText = initialLogText;
        stageHtml = `
          <div class="ov-lb-split-stage">
            <div class="ov-lb-media-col">${mediaHtml}</div>
            <aside class="ov-lb-log-col" aria-label="Attached log preview">
              <div class="ov-lb-log-head">
                <span class="ov-lb-log-title" title="${safeEsc(logName)}">${safeEsc(logName)}</span>
                <span class="ov-lb-log-meta">${initialLogText ? "Inline" : (logSrc ? "Loading…" : "Empty")}</span>
                <div class="ov-lb-log-actions">
                  <button type="button" class="ov-lightbox-btn ov-lb-stage-btn" data-ov-action="toggle-wrap-log" aria-pressed="${wrapLogs ? "true" : "false"}" title="Toggle line wrapping">Wrap</button>
                  <button type="button" class="ov-lightbox-btn ov-lb-stage-btn" data-ov-action="copy-side-log">Copy</button>
                  <button type="button" class="ov-lightbox-btn ov-lb-stage-btn" data-ov-lb-jump="${pairedLog.flatIdx}" title="Open full log view">Open</button>
                </div>
              </div>
              <pre class="ov-lb-log-pre${wrapLogs ? " is-wrapped" : ""}"><code>${safeEsc(initialLogText || (logSrc ? "Loading…" : "No text preview available."))}</code></pre>
            </aside>
          </div>
        `;
      } else {
        stageHtml = mediaHtml;
      }
    } else if (ev.isText && (ev.text || resolveSnippetSource(ev))) {
      const initialCode = ev.text ? maybePrettyJson(ev.text, ev) : "";
      const isGtlEv = isGtlEvidence(ev);
      currentSnippetText = initialCode;
      stageHtml = `
        <div class="ov-lightbox-code-wrap">
          <div class="ov-lightbox-code-bar">
            <span class="ov-lightbox-code-meta">${initialCode ? (isJsonArtefact(ev) ? "Formatted JSON excerpt" : (isGtlEv ? "GTL log" : "Inline excerpt")) : (isGtlEv ? "Loading GTL log…" : "Loading snippet…")}</span>
            <div class="ov-lb-log-actions">
              <button type="button" class="ov-lightbox-btn ov-lb-stage-btn" data-ov-action="toggle-wrap-log" aria-pressed="${wrapLogs ? "true" : "false"}" title="Toggle line wrapping">Wrap</button>
              <button type="button" class="ov-lightbox-btn ov-lb-stage-btn" data-ov-action="copy-code">Copy</button>
            </div>
          </div>
          <pre class="ov-lightbox-code${wrapLogs ? " is-wrapped" : ""}"><code>${safeEsc(initialCode || "Loading…")}</code></pre>
        </div>
      `;
    } else {
      currentSnippetText = "";
      const fallbackMsg = ev.isImage
        ? "Image preview path is unavailable for this artefact."
        : (ev.isText ? "No text content or readable file path recorded for this artefact." : "");
      stageHtml = renderMetadataCardHtml(ev, dlUrl, canVerify, fallbackMsg);
    }

    const reviewMeta = [deviceAlias, entry?.action_label || entry?.intended_activity, tsLabel]
      .filter(Boolean)
      .join(" · ");
    const downloadHtml = dlUrl
      ? `<a class="ov-lightbox-btn ov-lb-download" href="${safeEsc(dlUrl)}" download>Download</a>`
      : `<button type="button" class="ov-lightbox-btn ov-lb-download" disabled>Download</button>`;

    dialogEl.innerHTML = `
      <header class="ov-lightbox-header">
        <div class="ov-lightbox-id-group">
          <h2 id="${TITLE_ID}" class="ov-lightbox-filename" title="${safeEsc(filename)}">${safeEsc(filename)}</h2>
          <span class="ov-lightbox-id-counter">· ${activeItemIdx + 1} / ${total}</span>
          ${isGtlEvidence(ev) ? `<span class="ov-lightbox-badge">GTL log</span>` : ""}
          ${badge ? `<span class="ov-lightbox-badge">${safeEsc(badge)}</span>` : ""}
        </div>
        <div class="ov-lightbox-controls">
          <button type="button" class="ov-lightbox-btn ov-lb-verify" data-ov-action="verify-sha" ${(!canVerify || verifyingSha) ? "disabled" : ""}>${verifyingSha ? "Verifying…" : "Verify SHA-256"}</button>
          ${downloadHtml}
          <div class="ov-lightbox-nav-group">
            <button type="button" class="ov-lightbox-btn ov-lb-prev" data-ov-action="prev" ${hasPrev ? "" : "disabled"}>← Prev</button>
            <span class="ov-lightbox-counter">${activeItemIdx + 1} / ${total}</span>
            <button type="button" class="ov-lightbox-btn ov-lb-next" data-ov-action="next" ${hasNext ? "" : "disabled"}>Next →</button>
          </div>
          <button type="button" class="ov-lightbox-btn ov-lb-split" data-ov-action="toggle-split" aria-pressed="${splitMode ? "true" : "false"}">${splitMode ? "Full view" : "Split view"}</button>
          <button type="button" class="ov-lightbox-btn ov-lb-close${splitMode ? " is-close-split" : ""}" data-ov-action="close" aria-label="${splitMode ? "Close split evidence viewer" : "Close evidence viewer"}">${splitMode ? "Close split ×" : "×"}</button>
        </div>
      </header>
      ${renderArtefactStripHtml(entryItems)}
      ${shaBannerHtml(ev)}
      <div class="ov-lightbox-stage">${stageHtml}</div>
      <section class="ov-lightbox-review" aria-label="Review verdict">
        <div class="ov-review-top">
          <div class="ov-review-heading-group">
            <span class="ov-review-heading">Review verdict</span>
            <span class="ov-review-saved-badge" data-ov-save-status="1" data-status="${safeEsc((savingReview || autoSaveStatus === "saving") ? "saving" : autoSaveStatus)}"${statusLabelText() ? "" : " hidden"}>${safeEsc(statusLabelText())}</span>
          </div>
          ${reviewMeta ? `<span class="ov-review-meta" title="${safeEsc(reviewMeta)}">${safeEsc(reviewMeta)}</span>` : ""}
        </div>
        <div class="ov-review-verdicts" role="group" aria-label="Review verdict">
          ${OUTCOME_OPTIONS.map((opt) => `
            <button type="button" class="ov-verdict-btn" data-ov-outcome="${safeEsc(opt.key)}" data-tone="${safeEsc(opt.tone)}" aria-pressed="${selectedOutcome === opt.key ? "true" : "false"}" title="Shortcut: ${safeEsc(opt.shortcut)}">${safeEsc(opt.label)}</button>
          `).join("")}
        </div>
        <div class="ov-review-form-row">
          <textarea class="ov-review-note" maxlength="4000" placeholder="Review notes…">${safeEsc(draftNote)}</textarea>
          <div class="ov-review-actions">
            <span class="ov-review-hint"${showHint ? "" : " hidden"}>Select a verdict to save.</span>
            <button type="button" class="ov-lightbox-btn" data-ov-action="save" ${saveDisabled ? "disabled" : ""}>${savingReview ? "Saving…" : "Save"}</button>
            <button type="button" class="ov-lightbox-btn is-primary" data-ov-action="save-exit" ${saveDisabled ? "disabled" : ""}>${savingReview ? "Saving…" : "Save &amp; exit"}</button>
            <button type="button" class="ov-lightbox-btn" data-ov-action="amend" title="Save an updated version while keeping the original" ${hasEntryId ? "" : "disabled"}>Edit…</button>
            <button type="button" class="ov-lightbox-btn" data-ov-action="retract" title="Mark this entry invalid while keeping it for audit" ${hasEntryId ? "" : "disabled"}>Mark invalid…</button>
          </div>
        </div>
      </section>
    `;

    bindStageInteractions(ev, reqId, sideLogVisible ? pairedLog : null, dlUrl, canVerify);
    applyImageTransform();
  }

  function bindStageInteractions(ev, reqId, pairedLog = null, dlUrl = "", canVerify = false) {
    if (!dialogEl) return;

    if (ev.isImage) {
      const wrap = dialogEl.querySelector(".ov-lightbox-img-wrap");
      const img = dialogEl.querySelector(".ov-lightbox-img");
      const dims = dialogEl.querySelector(".ov-lightbox-stage-dims");
      if (img) {
        const markImgLoaded = () => {
          img.classList.remove("is-loading");
          if (dims && img.naturalWidth && img.naturalHeight) {
            dims.textContent = `${img.naturalWidth}×${img.naturalHeight}`;
            dims.hidden = false;
          }
        };
        if (img.complete && img.naturalWidth > 0) {
          markImgLoaded();
        } else {
          img.addEventListener("load", () => {
            if (reqId !== lightboxReqSeq || !lightboxOpen) return;
            markImgLoaded();
          }, { once: true });
        }
        img.addEventListener("error", () => {
          if (reqId !== lightboxReqSeq || !lightboxOpen) return;
          img.classList.remove("is-loading");
          if (wrap) {
            wrap.innerHTML = renderMetadataCardHtml(ev, dlUrl, canVerify, "Image could not be loaded (file missing or unreadable).");
          }
        }, { once: true });
        img.addEventListener("dblclick", (e) => {
          e.preventDefault();
          if (zoomMode === "fit") setCustomZoom(1);
          else {
            resetZoomState();
            applyImageTransform();
          }
        });
      }
      if (wrap) {
        wrap.addEventListener("wheel", (e) => {
          e.preventDefault();
          const factor = e.deltaY < 0 ? 1.18 : 1 / 1.18;
          const base = zoomMode === "fit" ? 1 : zoomScale;
          setCustomZoom(base * factor);
        }, { passive: false });
        wrap.addEventListener("pointerdown", (e) => {
          if (zoomMode !== "custom" || zoomScale <= 1 || e.button !== 0) return;
          dragState = { id: e.pointerId, startX: e.clientX - panX, startY: e.clientY - panY };
          wrap.classList.add("is-panning");
          try { wrap.setPointerCapture(e.pointerId); } catch {}
        });
        wrap.addEventListener("pointermove", (e) => {
          if (!dragState || e.pointerId !== dragState.id) return;
          panX = e.clientX - dragState.startX;
          panY = e.clientY - dragState.startY;
          applyImageTransform();
        });
        const endDrag = (e) => {
          if (!dragState || (e && e.pointerId !== dragState.id)) return;
          dragState = null;
          wrap.classList.remove("is-panning");
        };
        wrap.addEventListener("pointerup", endDrag);
        wrap.addEventListener("pointercancel", endDrag);
      }

      if (pairedLog) {
        const logEv = pairedLog.item.evidence;
        const logSrc = resolveSnippetSource(logEv);
        if (!logEv.text && logSrc) {
          loadSnippet(logSrc, LIGHTBOX_MAX_LINES, LIGHTBOX_MAX_BYTES)
            .then((res) => {
              if (reqId !== lightboxReqSeq || !lightboxOpen || !dialogEl) return;
              const codeEl = dialogEl.querySelector(".ov-lb-log-pre code");
              const metaEl = dialogEl.querySelector(".ov-lb-log-meta");
              if (res?.is_empty === true) {
                const emptyText = formatEmptySnippetText(res);
                currentSideLogText = emptyText;
                if (codeEl) codeEl.textContent = emptyText;
                if (metaEl) metaEl.textContent = formatEmptySnippetMeta(res);
                return;
              }
              if (res && res.ok === false) {
                currentSideLogText = "";
                if (codeEl) codeEl.textContent = res.error || "Unable to load log snippet.";
                if (metaEl) metaEl.textContent = "Unavailable";
                return;
              }
              const rawSnippet = typeof res === "string" ? res : res?.snippet;
              if (typeof rawSnippet === "string" && rawSnippet.length > 0) {
                const formatted = maybePrettyJson(rawSnippet, logEv);
                currentSideLogText = formatted;
                if (codeEl) codeEl.textContent = formatted;
                if (metaEl) metaEl.textContent = formatSnippetMeta(res, "Loaded");
              } else {
                currentSideLogText = "";
                if (codeEl) codeEl.textContent = "No text preview available.";
                if (metaEl) metaEl.textContent = "Empty";
              }
            })
            .catch((err) => {
              if (reqId !== lightboxReqSeq || !lightboxOpen || !dialogEl) return;
              const codeEl = dialogEl.querySelector(".ov-lb-log-pre code");
              const metaEl = dialogEl.querySelector(".ov-lb-log-meta");
              currentSideLogText = "";
              if (codeEl) codeEl.textContent = err?.message || "Unable to load log snippet.";
              if (metaEl) metaEl.textContent = "Unavailable";
            });
        }
      }
      return;
    }

    const evSrc = resolveSnippetSource(ev);
    if (ev.isText && !ev.text && evSrc) {
      loadSnippet(evSrc, LIGHTBOX_MAX_LINES, LIGHTBOX_MAX_BYTES)
        .then((res) => {
          if (reqId !== lightboxReqSeq || !lightboxOpen || !dialogEl) return;
          const codeEl = dialogEl.querySelector(".ov-lightbox-code code");
          const metaEl = dialogEl.querySelector(".ov-lightbox-code-meta");
          if (res?.is_empty === true) {
            const emptyText = formatEmptySnippetText(res);
            currentSnippetText = emptyText;
            if (codeEl) codeEl.textContent = emptyText;
            if (metaEl) metaEl.textContent = formatEmptySnippetMeta(res);
            return;
          }
          if (res && res.ok === false) {
            currentSnippetText = "";
            if (codeEl) codeEl.textContent = res.error || "Unable to load evidence snippet.";
            if (metaEl) metaEl.textContent = "Snippet unavailable";
            return;
          }
          const rawSnippet = typeof res === "string" ? res : res?.snippet;
          if (typeof rawSnippet === "string" && rawSnippet.length > 0) {
            const formatted = maybePrettyJson(rawSnippet, ev);
            currentSnippetText = formatted;
            if (codeEl) codeEl.textContent = formatted;
            if (metaEl) metaEl.textContent = formatSnippetMeta(res, "Snippet loaded");
          } else {
            currentSnippetText = "";
            if (codeEl) codeEl.textContent = "No text preview available.";
            if (metaEl) metaEl.textContent = "Empty preview";
          }
        })
        .catch((err) => {
          if (reqId !== lightboxReqSeq || !lightboxOpen || !dialogEl) return;
          const codeEl = dialogEl.querySelector(".ov-lightbox-code code");
          const metaEl = dialogEl.querySelector(".ov-lightbox-code-meta");
          currentSnippetText = "";
          if (codeEl) codeEl.textContent = err?.message || "Unable to load evidence snippet.";
          if (metaEl) metaEl.textContent = "Snippet unavailable";
        });
    }
  }

  function updateVerdictButtonsUi() {
    if (!dialogEl) return;
    dialogEl.querySelectorAll(".ov-verdict-btn").forEach((btn) => {
      const k = btn.getAttribute("data-ov-outcome") || "";
      btn.setAttribute("aria-pressed", k === selectedOutcome ? "true" : "false");
    });
    updateSaveButtonsUi();
  }

  function jumpToItem(nextIdx) {
    if (!lightboxItems.length) return;
    if (!Number.isInteger(nextIdx) || nextIdx < 0 || nextIdx >= lightboxItems.length) return;
    if (nextIdx === activeItemIdx) return;
    const prevEntry = currentItem()?.entry;
    const nextEntry = lightboxItems[nextIdx]?.entry;
    const sameEntry = hasValidEntryId(prevEntry) && hasValidEntryId(nextEntry)
      && String(prevEntry.id) === String(nextEntry.id);
    if (!sameEntry) {
      void flushAutoSave();
    }
    activeItemIdx = nextIdx;
    verifyReqSeq += 1;
    verifyingSha = false;
    resetZoomState();
    if (!sameEntry) {
      seedReviewDraftFromCurrent();
    }
    renderLightbox();
  }

  function stepItem(delta) {
    if (!lightboxItems.length) return;
    jumpToItem(activeItemIdx + delta);
  }

  async function verifyCurrentSha() {
    const item = currentItem();
    if (!item || verifyingSha) return;
    const ev = item.evidence;
    const targetPath = ev.path || ev.url || "";
    if (!targetPath) return;
    const myVerifyId = ++verifyReqSeq;
    verifyingSha = true;
    const key = shaCacheKey(ev);
    renderLightbox();
    try {
      const res = await callApi(api, "journal/evidence/verify", {
        path: targetPath,
        expected_sha256: ev.sha256 || "",
      });
      if (myVerifyId !== verifyReqSeq || !lightboxOpen) return;
      shaCache.set(key, res || { ok: false, error: "Empty verification response." });
      if (res?.present_on_disk === false) {
        toastCb("Evidence file is missing on disk.", true);
      } else if (res?.hash_match === true) {
        soundCb("ui", "success");
        toastCb("SHA-256 verified (MATCH).");
      } else if (res?.hash_match === false) {
        toastCb("SHA-256 differs from recorded digest.", true);
      } else if (res?.sha256_actual) {
        toastCb("SHA-256 computed.");
      }
    } catch (err) {
      if (myVerifyId !== verifyReqSeq || !lightboxOpen) return;
      shaCache.set(key, { ok: false, error: err?.message || "Verification failed." });
      toastCb(err?.message || "SHA-256 verification failed.", true);
    } finally {
      if (myVerifyId === verifyReqSeq) {
        verifyingSha = false;
        if (lightboxOpen) {
          renderLightbox();
        }
      }
    }
  }

  async function flushAutoSave({ fromTimer = false } = {}) {
    clearAutoSaveTimer();
    const item = currentItem();
    const originalEntry = item?.entry;
    if (!originalEntry || !hasValidEntryId(originalEntry)) return false;
    if (savingReview) return false;
    const noteEl = dialogEl?.querySelector(".ov-review-note");
    const noteText = (noteEl && activeDraftEntryId === String(originalEntry.id))
      ? String(noteEl.value || "")
      : draftNote;
    draftNote = noteText;
    // Skip no-op writes if text + verdict match already-saved values.
    if (noteText === savedNote && selectedOutcome === savedOutcome) {
      noteDirty = false;
      return false;
    }
    // Only auto-save if we have an explicit onAutoSave hook or a valid verdict to send to outcome endpoint.
    if (!autoSaveCb && !VALID_REVIEW_KEYS.has(selectedOutcome)) {
      return false;
    }
    const entryId = String(originalEntry.id);
    const outcomeToSave = selectedOutcome;
    const revRaw = Number(originalEntry?.latest_revision_n || originalEntry?.revision_n || 1);
    const expectedRevision = Math.max(1, Number.isFinite(revRaw) ? revRaw : 1);

    savingReview = true;
    autoSaveStatus = "saving";
    updateSaveStatusUi();

    try {
      let savedEntry = null;
      if (autoSaveCb) {
        savedEntry = await autoSaveCb({
          entry: originalEntry,
          entryId,
          outcome: outcomeToSave,
          note: noteText,
          expectedRevision,
          isAuto: true,
          fromTimer,
        });
      } else {
        savedEntry = await callApi(api, `journal/entries/${encodeURIComponent(entryId)}/outcome`, {
          practitioner_outcome: outcomeToSave,
          practitioner_note: noteText,
          reason: `Evidence review: ${outcomeToSave}`,
          expected_revision: expectedRevision,
        });
      }
      const updated = savedEntry && typeof savedEntry === "object"
        ? { ...originalEntry, ...savedEntry, id: originalEntry.id }
        : { ...originalEntry, practitioner_outcome: outcomeToSave, practitioner_note: noteText };
      const matchRoot = String(originalEntry.root_entry_id || originalEntry.id);
      for (let i = 0; i < lightboxItems.length; i += 1) {
        const itEntry = lightboxItems[i].entry;
        if (String(itEntry?.id) === entryId || (matchRoot && String(itEntry?.root_entry_id || itEntry?.id) === matchRoot)) {
          lightboxItems[i] = { ...lightboxItems[i], entry: updated };
        }
      }
      if (activeDraftEntryId === entryId) {
        savedOutcome = outcomeToSave;
        savedNote = noteText;
        noteDirty = draftNote !== savedNote || selectedOutcome !== savedOutcome;
        autoSaveStatus = "saved";
      }
      if (reviewSavedCb && !fromTimer) reviewSavedCb(updated, originalEntry);
      savingReview = false;
      updateSaveButtonsUi();
      return true;
    } catch (err) {
      savingReview = false;
      if (activeDraftEntryId === entryId) {
        autoSaveStatus = "error";
      }
      if (Number(err?.status) === 409 || err?.code === "revision_conflict") {
        toastCb("Entry updated elsewhere — reloaded latest.", true);
        if (reviewSavedCb) {
          if (err?.current && typeof err.current === "object") reviewSavedCb(err.current, originalEntry);
          else reviewSavedCb();
        }
      }
      updateSaveButtonsUi();
      return false;
    }
  }

  async function saveReview({ outcome, exit = false, advance = false, immediateVerdict = false } = {}) {
    clearAutoSaveTimer();
    const item = currentItem();
    if (!item) return;
    if (savingReview) {
      await new Promise((r) => setTimeout(r, 80));
      if (savingReview) return;
    }
    if (outcome !== undefined && VALID_REVIEW_KEYS.has(outcome)) {
      selectedOutcome = outcome;
      updateVerdictButtonsUi();
    }
    if (!VALID_REVIEW_KEYS.has(selectedOutcome) && !(autoSaveCb && (exit || advance))) {
      toastCb("Select Confirmed, Partial, Failed, or Unable before saving.", true);
      dialogEl?.querySelector('.ov-verdict-btn[data-ov-outcome="confirmed"]')?.focus();
      return;
    }
    const originalEntry = item.entry;
    const entryId = originalEntry?.id;
    if (entryId === undefined || entryId === null || String(entryId).trim() === "") {
      toastCb("Cannot save review: entry has no ID.", true);
      return;
    }
    const noteEl = dialogEl?.querySelector(".ov-review-note");
    const noteText = noteEl ? String(noteEl.value || "") : draftNote;
    draftNote = noteText;
    const shouldExit = Boolean(exit || advance);

    // Skip no-op API write when verdict + note match already-saved values.
    if (selectedOutcome === savedOutcome && noteText === savedNote) {
      noteDirty = false;
      autoSaveStatus = "saved";
      updateSaveButtonsUi();
      if (shouldExit) {
        close({ skipFlush: true });
      }
      return;
    }

    const revRaw = Number(originalEntry?.latest_revision_n || originalEntry?.revision_n || 1);
    const expectedRevision = Math.max(1, Number.isFinite(revRaw) ? revRaw : 1);
    savingReview = true;
    autoSaveStatus = "saving";
    updateSaveStatusUi();

    const saveBtn = dialogEl?.querySelector('[data-ov-action="save"]');
    const saveExitBtn = dialogEl?.querySelector('[data-ov-action="save-exit"]');
    if (saveBtn) {
      saveBtn.disabled = true;
      saveBtn.textContent = "Saving…";
    }
    if (saveExitBtn) {
      saveExitBtn.disabled = true;
      saveExitBtn.textContent = "Saving…";
    }

    try {
      let savedEntry = null;
      if (autoSaveCb) {
        savedEntry = await autoSaveCb({
          entry: originalEntry,
          entryId: String(entryId),
          outcome: selectedOutcome,
          note: noteText,
          expectedRevision,
          isAuto: false,
        });
      } else {
        savedEntry = await callApi(api, `journal/entries/${encodeURIComponent(String(entryId))}/outcome`, {
          practitioner_outcome: selectedOutcome,
          practitioner_note: noteText,
          reason: `Evidence review: ${selectedOutcome}`,
          expected_revision: expectedRevision,
        });
      }
      const updated = savedEntry && typeof savedEntry === "object"
        ? savedEntry
        : { ...originalEntry, practitioner_outcome: selectedOutcome, practitioner_note: noteText };
      for (let i = 0; i < lightboxItems.length; i += 1) {
        if (String(lightboxItems[i].entry?.id) === String(entryId)) {
          lightboxItems[i] = { ...lightboxItems[i], entry: updated };
        }
      }
      savedOutcome = selectedOutcome;
      savedNote = noteText;
      noteDirty = false;
      autoSaveStatus = "saved";
      soundCb("ui", "success");
      const label = OUTCOME_OPTIONS.find((o) => o.key === selectedOutcome)?.label || selectedOutcome;
      const badge = entryDisplayBadge(updated) || entryDisplayBadge(originalEntry);
      if (immediateVerdict) {
        toastCb(badge ? `Marked ${badge} ${label}` : `Marked ${label}`);
      } else {
        toastCb(`Saved as ${label}.`);
      }
      if (reviewSavedCb) reviewSavedCb(updated, originalEntry);
      savingReview = false;
      if (shouldExit) {
        close({ skipFlush: true });
      } else if (lightboxOpen) {
        renderLightbox();
      }
    } catch (err) {
      savingReview = false;
      autoSaveStatus = "error";
      if (Number(err?.status) === 409 || err?.code === "revision_conflict") {
        toastCb("Entry updated elsewhere — reloaded latest.", true);
        if (reviewSavedCb) {
          if (err?.current && typeof err.current === "object") reviewSavedCb(err.current, originalEntry);
          else reviewSavedCb();
        }
      } else {
        toastCb(err?.message || "Could not save review.", true);
      }
      if (lightboxOpen) renderLightbox();
    }
  }

  function handleDialogClick(e) {
    const jumpEl = e.target.closest("[data-ov-lb-jump]");
    if (jumpEl) {
      const idx = Number(jumpEl.getAttribute("data-ov-lb-jump"));
      if (Number.isInteger(idx)) jumpToItem(idx);
      return;
    }

    const outcomeBtn = e.target.closest("[data-ov-outcome]");
    if (outcomeBtn) {
      const val = outcomeBtn.getAttribute("data-ov-outcome") || "";
      if (VALID_REVIEW_KEYS.has(val)) {
        selectedOutcome = val;
        updateVerdictButtonsUi();
        if (hasValidEntryId(currentItem()?.entry) && !savingReview) {
          if (!noteDirty) {
            saveReview({ outcome: val, exit: false, immediateVerdict: true });
          } else {
            scheduleAutoSave();
          }
        }
      }
      return;
    }

    const actionEl = e.target.closest("[data-ov-action]");
    if (!actionEl) return;
    const action = actionEl.getAttribute("data-ov-action");
    if (action === "close") close();
    else if (action === "prev") stepItem(-1);
    else if (action === "next") stepItem(1);
    else if (action === "zoom-fit") {
      resetZoomState();
      applyImageTransform();
    } else if (action === "zoom-100") setCustomZoom(1);
    else if (action === "zoom-in") setCustomZoom((zoomMode === "fit" ? 1 : zoomScale) * 1.25);
    else if (action === "zoom-out") setCustomZoom((zoomMode === "fit" ? 1 : zoomScale) / 1.25);
    else if (action === "toggle-side-log") {
      showSideLog = !isSideLogEnabled();
      renderLightbox();
    } else if (action === "toggle-wrap-log") {
      wrapLogs = !wrapLogs;
      updateWrapLogsUi();
    } else if (action === "verify-sha") verifyCurrentSha();
    else if (action === "toggle-split") toggleSplit();
    else if (action === "save") saveReview({ exit: false });
    else if (action === "save-exit" || action === "save-next") saveReview({ exit: true });
    else if (action === "copy-code") {
      copyTextSafe(currentSnippetText)
        .then((ok) => toastCb(ok ? "Snippet copied." : "Could not copy snippet.", !ok))
        .catch(() => toastCb("Could not copy snippet.", true));
    } else if (action === "copy-side-log") {
      copyTextSafe(currentSideLogText)
        .then((ok) => toastCb(ok ? "Log copied." : "Could not copy log.", !ok))
        .catch(() => toastCb("Could not copy log.", true));
    } else if (action === "amend") {
      const entry = currentItem()?.entry;
      if (entry && amendCb) {
        const noteEl = dialogEl?.querySelector(".ov-review-note");
        const liveNote = noteEl ? String(noteEl.value || "") : draftNote;
        const patchedEntry = {
          ...entry,
          effective_note: liveNote,
          practitioner_note: liveNote,
        };
        void (async () => {
          try { await flushAutoSave(); } catch { /* ignore save error so modal still opens with live draft */ }
          amendCb(patchedEntry);
        })();
      }
    } else if (action === "retract") {
      const entry = currentItem()?.entry;
      if (entry && retractCb) retractCb(entry);
    }
  }

  function trapFocus(e) {
    if (!dialogEl || splitMode || e.key !== "Tab") return;
    const focusables = Array.from(
      dialogEl.querySelectorAll(
        'button:not([disabled]), a[href], textarea:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])'
      )
    );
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

  function handleGlobalKeydown(e) {
    if (e.key === "Escape") {
      if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey) return;
      if (isPeekOpenFn && isPeekOpenFn()) {
        e.preventDefault();
        if (hidePeekFn) hidePeekFn();
        return;
      }
      if (!lightboxOpen) return;
      e.preventDefault();
      close();
      return;
    }

    if (!lightboxOpen) return;

    if (e.key === "Tab") {
      trapFocus(e);
      return;
    }
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      saveReview({ exit: true });
      return;
    }
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (isEditableTarget(e.target)) return;

    if (e.key === "ArrowLeft") {
      e.preventDefault();
      stepItem(-1);
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      stepItem(1);
    } else if (e.key === "1") {
      selectedOutcome = "confirmed";
      noteDirty = hasUnsavedChanges();
      updateVerdictButtonsUi();
      scheduleAutoSave();
    } else if (e.key === "2") {
      selectedOutcome = "partial";
      noteDirty = hasUnsavedChanges();
      updateVerdictButtonsUi();
      scheduleAutoSave();
    } else if (e.key === "3") {
      selectedOutcome = "failed";
      noteDirty = hasUnsavedChanges();
      updateVerdictButtonsUi();
      scheduleAutoSave();
    } else if (e.key === "4") {
      selectedOutcome = "unable_to_confirm";
      noteDirty = hasUnsavedChanges();
      updateVerdictButtonsUi();
      scheduleAutoSave();
    } else if (e.key === "+" || e.key === "=") {
      if (currentItem()?.evidence?.isImage) {
        e.preventDefault();
        setCustomZoom((zoomMode === "fit" ? 1 : zoomScale) * 1.25);
      }
    } else if (e.key === "-") {
      if (currentItem()?.evidence?.isImage) {
        e.preventDefault();
        setCustomZoom((zoomMode === "fit" ? 1 : zoomScale) / 1.25);
      }
    } else if (e.key === "0") {
      if (currentItem()?.evidence?.isImage) {
        e.preventDefault();
        resetZoomState();
        applyImageTransform();
      }
    } else if (e.key === "Enter" && !isNativeActivatable(e.target)) {
      e.preventDefault();
      saveReview({ exit: true });
    }
  }

  function notifyStateChange() {
    if (stateChangeCb) stateChangeCb({ open: lightboxOpen, split: splitMode });
  }

  function open(args = {}) {
    if (hidePeekFn) hidePeekFn();
    const { flat, startIdx } = normaliseOpenArgs(args);
    if (!flat.length) return false;
    if (lightboxOpen) {
      const prevEntry = currentItem()?.entry;
      const nextEntry = flat[startIdx]?.entry;
      const sameEntry = hasValidEntryId(prevEntry) && hasValidEntryId(nextEntry)
        && String(prevEntry.id) === String(nextEntry.id);
      if (!sameEntry) {
        void flushAutoSave();
      }
    }
    ensureDocKeyListener();
    ensureDocPointerListener();
    const el = ensureLightboxEl();
    if (!el || !dialogEl) return false;

    if (!lightboxOpen) {
      const triggerEl = args.triggerEl || (typeof document !== "undefined" ? document.activeElement : null);
      lastTriggerEl = triggerEl;
      lastTriggerMeta = {
        entryId: triggerEl?.dataset?.jEntryId || "",
        evIdx: triggerEl?.dataset?.jEvIndex || "",
      };
    }
    if (typeof args.split === "boolean") {
      splitMode = args.split;
    }
    lightboxItems = flat;
    activeItemIdx = startIdx;
    verifyReqSeq += 1;
    verifyingSha = false;
    savingReview = false;
    resetZoomState();
    seedReviewDraftFromCurrent();
    lightboxOpen = true;
    el.hidden = false;
    renderLightbox();
    dialogEl.focus();
    notifyStateChange();
    return true;
  }

  function close({ force = false, skipFlush = false } = {}) {
    if (!lightboxOpen) return false;
    if (!force && !skipFlush) {
      void flushAutoSave();
    } else {
      clearAutoSaveTimer();
    }
    lightboxOpen = false;
    lightboxReqSeq += 1;
    verifyReqSeq += 1;
    verifyingSha = false;
    savingReview = false;
    noteDirty = false;
    autoSaveStatus = "";
    dragState = null;
    if (backdropEl) backdropEl.hidden = true;
    let toRestore = lastTriggerEl;
    const meta = lastTriggerMeta;
    lastTriggerEl = null;
    lastTriggerMeta = null;
    if ((!toRestore || toRestore.isConnected === false) && meta?.entryId && typeof document !== "undefined" && typeof document.querySelector === "function") {
      const escAttr = (v) => String(v).replace(/["\\]/g, "\\$&");
      const selector = meta.evIdx !== ""
        ? `[data-j-ev-chip][data-j-entry-id="${escAttr(meta.entryId)}"][data-j-ev-index="${escAttr(meta.evIdx)}"]`
        : `[data-j-ev-chip][data-j-entry-id="${escAttr(meta.entryId)}"]`;
      toRestore = document.querySelector(selector);
    }
    if (toRestore && typeof toRestore.focus === "function" && toRestore.isConnected !== false) {
      try { toRestore.focus(); } catch {}
    }
    notifyStateChange();
    return true;
  }

  function toggleSplit() {
    splitMode = !splitMode;
    if (backdropEl) backdropEl.classList.toggle("is-split", splitMode);
    if (dialogEl) {
      dialogEl.setAttribute("aria-modal", splitMode ? "false" : "true");
    }
    if (lightboxOpen) {
      renderLightbox();
    }
    notifyStateChange();
    return splitMode;
  }

  function destroy() {
    clearAutoSaveTimer();
    close({ force: true, skipFlush: true });
    if (docKeyHandlerBound && typeof document !== "undefined") {
      document.removeEventListener("keydown", handleGlobalKeydown);
      docKeyHandlerBound = false;
    }
    if (docPointerHandlerBound && typeof document !== "undefined") {
      document.removeEventListener("pointerdown", handleDocPointerDown, true);
      docPointerHandlerBound = false;
    }
    if (backdropEl) {
      backdropEl.remove();
      backdropEl = null;
      dialogEl = null;
    }
    snippetCache.clear();
    shaCache.clear();
    lightboxItems = [];
  }

  return {
    open,
    close,
    flushAutoSave,
    isOpen: () => lightboxOpen,
    isLightboxOpen: () => lightboxOpen,
    isSplitOpen: () => lightboxOpen && splitMode,
    toggleSplit,
    destroy,
  };
}
