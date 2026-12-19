// Journal zero-new-tab evidence hover peek popover & in-app lightbox viewer.
// Plain ES module — zero eval / zero new Function / zero new browser tabs.

const PEEK_OPEN_DELAY_MS = 220;
const PEEK_CLOSE_DELAY_MS = 120;
const VIEWPORT_MARGIN_PX = 12;
const PEEK_MAX_LINES = 24;
const PEEK_MAX_BYTES = 4096;
const LIGHTBOX_MAX_LINES = 200;
const LIGHTBOX_MAX_BYTES = 65536;
const STYLE_ID = "ov-evidence-viewer-base-styles";
const TITLE_ID = "ov-lightbox-title";

const IMAGE_EXT_RE = /\.(png|jpe?g|webp|gif|bmp)$/i;
const TEXT_EXT_RE = /\.(log|txt|xml|json|jsonl|csv|gtl)$/i;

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

function fallbackSafeCaptureUrl(url) {
  const s = String(url || "").trim();
  return /^\/api\/capture\/[\w-]+\/\d+(?:\?download=1)?$/.test(s) ? s : "";
}

function fallbackSafeArtifactDownloadUrl(url) {
  return typeof url === "string" && /^\/api\/runs\/[A-Za-z0-9_-]+\/artifacts\/\d+\/download$/.test(url) ? url : "";
}

function injectBaseStylesOnce() {
  if (typeof document === "undefined" || document.getElementById(STYLE_ID)) return;
  const style = document.createElement("style");
  style.id = STYLE_ID;
  style.textContent = `
:where(.ov-peek-popover) {
  position: fixed;
  z-index: 9200;
  width: min(360px, calc(100vw - 24px));
  max-height: min(440px, calc(100vh - 24px));
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px;
  border-radius: 10px;
  background: var(--ov-surface, var(--studio-shell, #ffffff));
  color: var(--ov-ink, var(--ic-text, #0f172a));
  border: 1px solid var(--ov-line, var(--studio-line, #cbd5e1));
  box-shadow: var(--ov-shadow, 0 18px 42px rgba(15, 23, 42, 0.22));
  cursor: pointer;
  overflow: hidden;
  font: 12px/1.4 var(--ic-font-sans, system-ui, sans-serif);
}
:where(.ov-peek-popover[hidden]) { display: none !important; }
:where(.ov-peek-head) {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-width: 0;
}
:where(.ov-peek-title) {
  font-weight: 600;
  font-size: 12px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
:where(.ov-peek-dims) {
  flex: 0 0 auto;
  padding: 1px 6px;
  border-radius: 999px;
  font-size: 10.5px;
  font-weight: 600;
  background: var(--ov-surface-muted, rgba(15, 23, 42, 0.06));
  color: var(--ov-ink-muted, #475569);
}
:where(.ov-peek-body) {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 84px;
  max-height: 330px;
  overflow: auto;
  border-radius: 7px;
  background: var(--ov-stage-bg, #0f172a0a);
}
:where(.ov-peek-img) {
  display: block;
  max-width: 100%;
  max-height: 320px;
  object-fit: contain;
  border-radius: 5px;
}
:where(.ov-peek-code) {
  margin: 0;
  width: 100%;
  max-height: 310px;
  padding: 8px 10px;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-word;
  font: 11px/1.45 var(--ic-font-mono, ui-monospace, SFMono-Regular, Menlo, monospace);
  color: var(--ov-ink, #0f172a);
}
:where(.ov-peek-status) {
  padding: 16px 12px;
  color: var(--ov-ink-muted, #64748b);
  font-size: 11.5px;
  text-align: center;
}
:where(.ov-peek-foot) {
  font-size: 10.5px;
  color: var(--ov-ink-muted, #64748b);
  border-top: 1px solid var(--ov-line-soft, rgba(15, 23, 42, 0.08));
  padding-top: 6px;
}
:where(.ov-lightbox-backdrop) {
  position: fixed;
  inset: 0;
  z-index: 9500;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 18px;
  background: var(--ov-backdrop, rgba(15, 23, 42, 0.62));
}
:where(.ov-lightbox-backdrop[hidden]) { display: none !important; }
:where(.ov-lightbox-backdrop.is-split) {
  inset: 0 0 0 auto;
  width: min(560px, 52vw);
  min-width: 340px;
  padding: 0;
  background: transparent;
  pointer-events: none;
  justify-content: flex-end;
}
:where(.ov-lightbox-dialog) {
  pointer-events: auto;
  width: min(1180px, 100%);
  height: min(92vh, 920px);
  display: flex;
  flex-direction: column;
  border-radius: 12px;
  overflow: hidden;
  background: var(--ov-surface, var(--studio-shell, #ffffff));
  color: var(--ov-ink, var(--ic-text, #0f172a));
  border: 1px solid var(--ov-line, var(--studio-line, #cbd5e1));
  box-shadow: var(--ov-shadow-lg, 0 28px 64px rgba(15, 23, 42, 0.36));
  font: 12.5px/1.4 var(--ic-font-sans, system-ui, sans-serif);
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
  gap: 8px 12px;
  flex-wrap: wrap;
  padding: 10px 14px;
  border-bottom: 1px solid var(--ov-line, rgba(15, 23, 42, 0.12));
  background: var(--ov-header-bg, var(--ov-surface, #f8fafc));
}
:where(.ov-lightbox-id-group) {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  flex: 1 1 200px;
}
:where(.ov-lightbox-filename) {
  margin: 0;
  font-size: 13.5px;
  font-weight: 700;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
:where(.ov-lightbox-badge) {
  flex: 0 0 auto;
  padding: 2px 7px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  background: var(--ov-accent-soft, rgba(37, 99, 235, 0.12));
  color: var(--ov-accent, #1d4ed8);
}
:where(.ov-lightbox-controls) {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
:where(.ov-lightbox-btn) {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  min-height: 28px;
  padding: 3px 9px;
  border-radius: 6px;
  border: 1px solid var(--ov-line, #cbd5e1);
  background: var(--ov-btn-bg, var(--ov-surface, #ffffff));
  color: var(--ov-ink, #0f172a);
  font: 600 11.5px/1.2 var(--ic-font-sans, system-ui, sans-serif);
  text-decoration: none;
  cursor: pointer;
}
:where(.ov-lightbox-btn:disabled) { opacity: 0.45; cursor: not-allowed; }
:where(.ov-lightbox-btn[aria-pressed="true"]) {
  background: var(--ov-accent-soft, rgba(37, 99, 235, 0.14));
  border-color: var(--ov-accent, #2563eb);
  color: var(--ov-accent, #1d4ed8);
}
:where(.ov-lightbox-zoom-pct), :where(.ov-lightbox-counter) {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--ov-ink-muted, #475569);
  min-width: 38px;
  text-align: center;
}
:where(.ov-sha-badge) {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  background: var(--ov-surface-muted, rgba(15, 23, 42, 0.06));
  color: var(--ov-ink-muted, #475569);
}
:where(.ov-sha-badge[data-tone="good"]) { background: #dcfce7; color: #166534; }
:where(.ov-sha-badge[data-tone="bad"]) { background: #fee2e2; color: #991b1b; }
:where(.ov-sha-badge[data-tone="warn"]) { background: #fef3c7; color: #92400e; }
:where(.ov-sha-badge[data-tone="info"]) { background: #dbeafe; color: #1e40af; }
:where(.ov-lightbox-stage) {
  position: relative;
  flex: 1 1 auto;
  min-height: 180px;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  background: var(--ov-stage-bg, #0f172a14);
}
:where(.ov-lightbox-img-wrap) {
  position: relative;
  flex: 1 1 auto;
  display: flex;
  align-items: center;
  justify-content: center;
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
:where(.ov-lightbox-img.is-fit) {
  max-width: 100%;
  max-height: 100%;
  object-fit: contain;
}
:where(.ov-lightbox-stage-dims) {
  position: absolute;
  right: 10px;
  bottom: 10px;
  padding: 2px 7px;
  border-radius: 6px;
  font-size: 11px;
  font-weight: 600;
  background: rgba(15, 23, 42, 0.72);
  color: #ffffff;
  pointer-events: none;
}
:where(.ov-lightbox-code-wrap) {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
:where(.ov-lightbox-code-bar) {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 12px;
  border-bottom: 1px solid var(--ov-line-soft, rgba(15, 23, 42, 0.1));
  background: var(--ov-header-bg, rgba(15, 23, 42, 0.03));
  font-size: 11.5px;
  color: var(--ov-ink-muted, #475569);
}
:where(.ov-lightbox-code) {
  margin: 0;
  flex: 1 1 auto;
  min-height: 0;
  overflow: auto;
  padding: 12px 14px;
  white-space: pre;
  font: 12px/1.5 var(--ic-font-mono, ui-monospace, SFMono-Regular, Menlo, monospace);
  color: var(--ov-ink, #0f172a);
}
:where(.ov-lightbox-empty) {
  margin: auto;
  padding: 24px;
  text-align: center;
  color: var(--ov-ink-muted, #64748b);
}
:where(.ov-lightbox-review) {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 14px 12px;
  border-top: 1px solid var(--ov-line, rgba(15, 23, 42, 0.12));
  background: var(--ov-review-bg, var(--ov-surface, #f8fafc));
}
:where(.ov-review-top) {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
:where(.ov-review-heading) {
  font-size: 12px;
  font-weight: 700;
}
:where(.ov-review-meta) {
  font-size: 11px;
  color: var(--ov-ink-muted, #64748b);
}
:where(.ov-review-verdicts) {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
:where(.ov-verdict-btn) {
  min-height: 29px;
  padding: 3px 10px;
  border-radius: 6px;
  border: 1px solid var(--ov-line, #cbd5e1);
  background: var(--ov-btn-bg, var(--ov-surface, #ffffff));
  color: var(--ov-ink, #0f172a);
  font: 600 12px/1.2 var(--ic-font-sans, system-ui, sans-serif);
  cursor: pointer;
}
:where(.ov-verdict-btn[aria-pressed="true"][data-tone="good"]) { background: #dcfce7; border-color: #16a34a; color: #166534; }
:where(.ov-verdict-btn[aria-pressed="true"][data-tone="warn"]) { background: #fef3c7; border-color: #d97706; color: #92400e; }
:where(.ov-verdict-btn[aria-pressed="true"][data-tone="bad"]) { background: #fee2e2; border-color: #dc2626; color: #991b1b; }
:where(.ov-verdict-btn[aria-pressed="true"][data-tone="muted"]) { background: #e2e8f0; border-color: #64748b; color: #334155; }
:where(.ov-review-form-row) {
  display: flex;
  align-items: stretch;
  gap: 8px;
  flex-wrap: wrap;
}
:where(.ov-review-note) {
  flex: 1 1 240px;
  min-height: 38px;
  max-height: 92px;
  resize: vertical;
  padding: 6px 9px;
  border-radius: 6px;
  border: 1px solid var(--ov-line, #cbd5e1);
  background: var(--ov-input-bg, #ffffff);
  color: var(--ov-ink, #0f172a);
  font: 12px/1.35 var(--ic-font-sans, system-ui, sans-serif);
}
:where(.ov-review-actions) {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
:where(.ov-lightbox-btn.is-primary) {
  background: var(--ov-accent, #2563eb);
  border-color: var(--ov-accent, #2563eb);
  color: #ffffff;
}
:where(.ov-review-saved-badge) {
  font-size: 11px;
  font-weight: 600;
  color: #166534;
}
`;
  document.head.appendChild(style);
}

function syncThemeFromWorkspace(el) {
  if (!el || typeof document === "undefined") return;
  const ws = document.getElementById("journal-workspace");
  const theme = ws?.getAttribute("data-journal-theme") || "";
  if (theme) el.setAttribute("data-journal-theme", theme);
  else el.removeAttribute("data-journal-theme");
}

function clampTextSnippet(text, maxLines, maxBytes) {
  const raw = String(text ?? "");
  let truncated = false;
  let sliced = raw;
  if (raw.length > maxBytes) {
    sliced = raw.slice(0, maxBytes);
    truncated = true;
  }
  const lines = sliced.split(/\r?\n/);
  if (lines.length > maxLines) {
    return { text: lines.slice(0, maxLines).join("\n"), lineCount: maxLines, truncated: true };
  }
  return { text: lines.join("\n"), lineCount: lines.length, truncated };
}

function isTypingTarget(target) {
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
    return { kind: "file", path: "", filename: "Evidence", label: "Evidence", url: "", downloadUrl: "", text: "", sha256: "", isImage: false, isText: false };
  }
  const path = String(ev.path || "").trim();
  const url = String(ev.url || "").trim();
  const downloadUrl = String(ev.downloadUrl || ev.download_url || "").trim();
  const filename = String(ev.filename || ev.name || (path || url).split(/[\\/]/).pop() || ev.label || "Evidence").trim();
  const label = String(ev.label || filename || "Evidence").trim();
  const kind = String(ev.kind || "file").trim().toLowerCase();
  const text = String(ev.text || ev.excerpt || ev.preview || "");
  const sha256 = String(ev.sha256 || "").trim();
  const probe = `${filename} ${path} ${url}`;
  const isImage = typeof ev.isImage === "boolean"
    ? ev.isImage
    : (kind.includes("screenshot") || kind.includes("image") || kind.includes("photo") || IMAGE_EXT_RE.test(probe));
  const isText = typeof ev.isText === "boolean"
    ? ev.isText
    : (!isImage && (Boolean(text) || kind.includes("gtl") || kind.includes("log") || kind.includes("xml") || kind.includes("text") || kind.includes("json") || TEXT_EXT_RE.test(probe)));
  return { kind, path, filename, label, url, downloadUrl, text, sha256, isImage, isText };
}

function defaultGetEvidenceList(entry) {
  const refs = Array.isArray(entry?.evidence_refs) ? entry.evidence_refs : [];
  return refs.map((ref) => {
    if (typeof ref === "string") {
      const s = ref.trim();
      return normaliseEvItem({ path: s, url: s, filename: s.split(/[\\/]/).pop() || "Evidence", label: s.split(/[\\/]/).pop() || "Evidence" });
    }
    return normaliseEvItem(ref);
  });
}

function entryDisplayBadge(entry) {
  if (!entry) return "";
  return String(entry.display_id || entry.id || "").trim();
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

export function createEvidenceViewer(deps = {}) {
  const esc = typeof deps.esc === "function" ? deps.esc : fallbackEsc;
  const api = deps.api;
  const safeCaptureUrl = typeof deps.safeCaptureUrl === "function" ? deps.safeCaptureUrl : fallbackSafeCaptureUrl;
  const safeArtifactDownloadUrl = typeof deps.safeArtifactDownloadUrl === "function"
    ? deps.safeArtifactDownloadUrl
    : fallbackSafeArtifactDownloadUrl;
  const formatTimestamp = typeof deps.formatTimestamp === "function" ? deps.formatTimestamp : ((v) => String(v || ""));
  const onReviewSaved = typeof deps.onReviewSaved === "function" ? deps.onReviewSaved : null;
  const onAmendRequested = typeof deps.onAmendRequested === "function" ? deps.onAmendRequested : null;
  const onRetractRequested = typeof deps.onRetractRequested === "function" ? deps.onRetractRequested : null;
  const toast = typeof deps.toast === "function" ? deps.toast : () => {};
  const playSound = typeof deps.playSound === "function" ? deps.playSound : () => {};
  const getHoverEnabled = typeof deps.getHoverEnabled === "function" ? deps.getHoverEnabled : (() => true);

  injectBaseStylesOnce();

  const snippetCache = new Map();
  const shaCache = new Map();
  const boundRoots = new Map();

  let activeContextFn = null;
  let peekEl = null;
  let peekOpenTimer = null;
  let peekCloseTimer = null;
  let peekAnchorEl = null;
  let peekTarget = null;
  let peekReqSeq = 0;

  let backdropEl = null;
  let dialogEl = null;
  let lightboxOpen = false;
  let splitMode = false;
  let lastTriggerEl = null;
  let lightboxItems = [];
  let activeItemIdx = 0;
  let lightboxReqSeq = 0;
  let currentSnippetText = "";
  let zoomMode = "fit";
  let zoomScale = 1;
  let panX = 0;
  let panY = 0;
  let dragState = null;
  let selectedOutcome = "";
  let draftNote = "";
  let savingReview = false;
  let verifyingSha = false;
  let lastSavedFlash = "";
  let docKeyHandlerBound = false;

  const IMAGE_EXT_RE = /\.(png|jpe?g|webp|gif)$/i;

  function isImagePath(raw) {
    const clean = String(raw || "").trim().split(/[?#]/)[0];
    return Boolean(clean && IMAGE_EXT_RE.test(clean));
  }

  function resolveImageUrl(ev) {
    if (!ev) return "";
    const fromPath = ev.path ? safeCaptureUrl(ev.path) : "";
    if (fromPath) return fromPath;
    const fromUrl = ev.url ? safeCaptureUrl(ev.url) : "";
    if (fromUrl) return fromUrl;
    const rawPath = String(ev.path || "").trim();
    if (rawPath && !/^[a-z]+:\/\//i.test(rawPath) && !rawPath.startsWith("//") && (isImagePath(rawPath) || String(ev.kind || "").toLowerCase() === "screenshot")) {
      return `/api/journal/evidence-file?path=${encodeURIComponent(rawPath)}`;
    }
    return "";
  }

  function resolveDownloadUrl(ev) {
    if (!ev) return "";
    const candidates = [ev.downloadUrl, ev.url, ev.path].filter(Boolean);
    for (const raw of candidates) {
      const art = safeArtifactDownloadUrl(raw);
      if (art) return art;
      const cap = safeCaptureUrl(raw);
      if (cap) {
        return cap.includes("?download=1") ? cap : safeCaptureUrl(`${cap}?download=1`) || cap;
      }
    }
    const rawPath = String(ev.path || "").trim();
    if (rawPath && isImagePath(rawPath)) {
      return `/api/journal/evidence-file?path=${encodeURIComponent(rawPath)}&download=1`;
    }
    return "";
  }

  async function fetchSnippet(path, maxLines, maxBytes) {
    const cleanPath = String(path || "").trim();
    if (!cleanPath) return null;
    const key = `${cleanPath}|${maxLines}|${maxBytes}`;
    if (snippetCache.has(key)) return snippetCache.get(key);
    const qs = `path=${encodeURIComponent(cleanPath)}&max_lines=${encodeURIComponent(String(maxLines))}&max_bytes=${encodeURIComponent(String(maxBytes))}`;
    const res = await callApi(api, `journal/evidence-snippet?${qs}`);
    snippetCache.set(key, res);
    return res;
  }

  function buildFlatItemsFromContext(ctxFn) {
    const ctx = typeof ctxFn === "function" ? (ctxFn() || {}) : {};
    const entries = Array.isArray(ctx.entries) ? ctx.entries : [];
    const getList = typeof ctx.getEvidenceList === "function" ? ctx.getEvidenceList : defaultGetEvidenceList;
    const items = [];
    for (const entry of entries) {
      const evs = Array.isArray(getList(entry)) ? getList(entry) : [];
      evs.forEach((rawEv, idx) => {
        items.push({ entry, evidence: normaliseEvItem(rawEv), evidenceIndex: idx });
      });
    }
    return { entries, getList, items };
  }

  function normaliseOpenArgs({ entry, evidenceIndex = 0, items } = {}) {
    const ctxFn = activeContextFn;
    const ctx = typeof ctxFn === "function" ? (ctxFn() || {}) : {};
    const getList = typeof ctx.getEvidenceList === "function" ? ctx.getEvidenceList : defaultGetEvidenceList;
    let flat = [];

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
          const evs = Array.isArray(getList(it)) ? getList(it) : [];
          evs.forEach((rawEv, idx) => {
            flat.push({ entry: it, evidence: normaliseEvItem(rawEv), evidenceIndex: idx });
          });
        } else if (entry) {
          flat.push({ entry, evidence: normaliseEvItem(it), evidenceIndex: i });
        }
      }
    } else if (entry) {
      const built = buildFlatItemsFromContext(ctxFn);
      const foundInCtx = built.items.some((x) => String(x.entry?.id) === String(entry?.id));
      if (foundInCtx) {
        flat = built.items;
      } else {
        const evs = Array.isArray(getList(entry)) ? getList(entry) : [];
        evs.forEach((rawEv, idx) => {
          flat.push({ entry, evidence: normaliseEvItem(rawEv), evidenceIndex: idx });
        });
      }
    }

    if (!flat.length) return { flat: [], startIdx: 0 };

    const targetId = entry?.id !== undefined ? String(entry.id) : "";
    const targetEvIdx = Math.max(0, Number(evidenceIndex) || 0);
    let startIdx = -1;
    if (targetId) {
      startIdx = flat.findIndex((x) => String(x.entry?.id) === targetId && x.evidenceIndex === targetEvIdx);
      if (startIdx < 0) startIdx = flat.findIndex((x) => String(x.entry?.id) === targetId);
    }
    if (startIdx < 0) {
      startIdx = Math.min(flat.length - 1, targetEvIdx);
    }
    return { flat, startIdx };
  }

  function clearPeekTimers() {
    if (peekOpenTimer) {
      clearTimeout(peekOpenTimer);
      peekOpenTimer = null;
    }
    if (peekCloseTimer) {
      clearTimeout(peekCloseTimer);
      peekCloseTimer = null;
    }
  }

  function ensurePeekEl() {
    if (typeof document === "undefined") return null;
    if (peekEl) return peekEl;
    peekEl = document.createElement("div");
    peekEl.className = "ov-peek-popover";
    peekEl.hidden = true;
    peekEl.setAttribute("role", "tooltip");
    peekEl.addEventListener("pointerenter", () => {
      if (peekCloseTimer) {
        clearTimeout(peekCloseTimer);
        peekCloseTimer = null;
      }
    });
    peekEl.addEventListener("pointerleave", () => {
      schedulePeekClose();
    });
    peekEl.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      if (!peekTarget) return;
      const savedTarget = peekTarget;
      const savedAnchor = peekAnchorEl;
      hidePeek();
      openLightbox({
        entry: savedTarget.entry,
        evidenceIndex: savedTarget.evidenceIndex,
        items: savedTarget.items,
        triggerEl: savedAnchor,
      });
    });
    document.body.appendChild(peekEl);
    return peekEl;
  }

  function positionPeek(anchorEl) {
    if (!peekEl || peekEl.hidden || !anchorEl || typeof window === "undefined") return;
    const vw = window.innerWidth || 1280;
    const vh = window.innerHeight || 720;
    const aRect = anchorEl.getBoundingClientRect();
    const pRect = peekEl.getBoundingClientRect();
    const pw = Math.min(pRect.width || 340, vw - VIEWPORT_MARGIN_PX * 2);
    const ph = Math.min(pRect.height || 240, vh - VIEWPORT_MARGIN_PX * 2);

    let left = aRect.left;
    if (left + pw > vw - VIEWPORT_MARGIN_PX) {
      left = vw - VIEWPORT_MARGIN_PX - pw;
    }
    if (left < VIEWPORT_MARGIN_PX) left = VIEWPORT_MARGIN_PX;

    let top = aRect.bottom + 8;
    if (top + ph > vh - VIEWPORT_MARGIN_PX) {
      const above = aRect.top - ph - 8;
      top = above >= VIEWPORT_MARGIN_PX ? above : Math.max(VIEWPORT_MARGIN_PX, vh - VIEWPORT_MARGIN_PX - ph);
    }

    peekEl.style.left = `${Math.round(left)}px`;
    peekEl.style.top = `${Math.round(top)}px`;
  }

  function renderPeekContent(target, bodyHtml, dimsText = "") {
    const el = ensurePeekEl();
    if (!el) return;
    const ev = target.evidence;
    const title = ev.filename || ev.label || "Evidence";
    el.innerHTML = `
      <div class="ov-peek-head">
        <span class="ov-peek-title" title="${esc(title)}">${esc(title)}</span>
        <span class="ov-peek-dims" ${dimsText ? "" : "hidden"}>${esc(dimsText)}</span>
      </div>
      <div class="ov-peek-body">${bodyHtml}</div>
      <div class="ov-peek-foot">Hover to preview · Click to expand (no new tab)</div>
    `;
  }

  function showPeek(anchorEl, target) {
    if (lightboxOpen || getHoverEnabled() === false) return;
    const el = ensurePeekEl();
    if (!el) return;
    syncThemeFromWorkspace(el);
    peekAnchorEl = anchorEl;
    peekTarget = target;
    const reqId = ++peekReqSeq;
    const ev = target.evidence;

    if (ev.isImage) {
      const imgUrl = resolveImageUrl(ev);
      if (imgUrl) {
        renderPeekContent(
          target,
          `<img class="ov-peek-img" src="${esc(imgUrl)}" alt="${esc(ev.label || ev.filename || "Evidence preview")}" />`
        );
        const img = el.querySelector(".ov-peek-img");
        const dimsEl = el.querySelector(".ov-peek-dims");
        if (img) {
          img.addEventListener("load", () => {
            if (reqId !== peekReqSeq || el.hidden) return;
            if (dimsEl && img.naturalWidth && img.naturalHeight) {
              dimsEl.textContent = `${img.naturalWidth}×${img.naturalHeight}`;
              dimsEl.hidden = false;
            }
            positionPeek(anchorEl);
          }, { once: true });
          img.addEventListener("error", () => {
            if (reqId !== peekReqSeq || el.hidden) return;
            const body = el.querySelector(".ov-peek-body");
            if (body) body.innerHTML = `<div class="ov-peek-status">Preview unavailable</div>`;
            positionPeek(anchorEl);
          }, { once: true });
        }
      } else {
        renderPeekContent(target, `<div class="ov-peek-status">Preview unavailable</div>`);
      }
      el.hidden = false;
      positionPeek(anchorEl);
      return;
    }

    if (ev.isText && ev.text) {
      const clamped = clampTextSnippet(ev.text, PEEK_MAX_LINES, PEEK_MAX_BYTES);
      renderPeekContent(
        target,
        `<pre class="ov-peek-code">${esc(clamped.text)}</pre>`,
        clamped.truncated ? `${clamped.lineCount}+ lines` : `${clamped.lineCount} lines`
      );
      el.hidden = false;
      positionPeek(anchorEl);
      return;
    }

    if (ev.isText && ev.path) {
      renderPeekContent(target, `<div class="ov-peek-status">Loading snippet…</div>`);
      el.hidden = false;
      positionPeek(anchorEl);
      fetchSnippet(ev.path, PEEK_MAX_LINES, PEEK_MAX_BYTES)
        .then((res) => {
          if (reqId !== peekReqSeq || el.hidden) return;
          if (!res || !res.snippet) {
            renderPeekContent(target, `<div class="ov-peek-status">No text preview available</div>`);
          } else {
            const label = res.truncated ? `${res.line_count || 0}+ lines` : `${res.line_count || 0} lines`;
            renderPeekContent(target, `<pre class="ov-peek-code">${esc(res.snippet)}</pre>`, label);
          }
          positionPeek(anchorEl);
        })
        .catch(() => {
          if (reqId !== peekReqSeq || el.hidden) return;
          renderPeekContent(target, `<div class="ov-peek-status">Snippet unavailable</div>`);
          positionPeek(anchorEl);
        });
      return;
    }

    renderPeekContent(
      target,
      `<div class="ov-peek-status">${esc(ev.label || ev.filename || "Evidence file")}</div>`
    );
    el.hidden = false;
    positionPeek(anchorEl);
  }

  function hidePeek() {
    clearPeekTimers();
    peekReqSeq += 1;
    peekTarget = null;
    peekAnchorEl = null;
    if (peekEl) peekEl.hidden = true;
  }

  function schedulePeekClose() {
    if (peekOpenTimer) {
      clearTimeout(peekOpenTimer);
      peekOpenTimer = null;
    }
    if (peekCloseTimer) clearTimeout(peekCloseTimer);
    peekCloseTimer = setTimeout(() => {
      peekCloseTimer = null;
      hidePeek();
    }, PEEK_CLOSE_DELAY_MS);
  }

  function resolveChipTarget(chipEl, ctxFn) {
    const entryId = chipEl.getAttribute("data-j-entry-id") || "";
    const evIdx = Math.max(0, Number(chipEl.getAttribute("data-j-ev-index") || 0));
    const built = buildFlatItemsFromContext(ctxFn);
    const entry = built.entries.find((e) => String(e?.id) === String(entryId));
    if (!entry) return null;
    const evs = Array.isArray(built.getList(entry)) ? built.getList(entry) : [];
    const rawEv = evs[evIdx] || evs[0];
    if (!rawEv) return null;
    return {
      entry,
      evidence: normaliseEvItem(rawEv),
      evidenceIndex: evs[evIdx] ? evIdx : 0,
      items: built.items,
    };
  }

  function ensureDocKeyListener() {
    if (docKeyHandlerBound || typeof document === "undefined") return;
    document.addEventListener("keydown", handleGlobalKeydown);
    docKeyHandlerBound = true;
  }

  function ensureLightboxEl() {
    if (typeof document === "undefined") return null;
    if (backdropEl && dialogEl) return backdropEl;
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
        closeLightbox();
      }
    });

    dialogEl.addEventListener("click", handleDialogClick);
    dialogEl.addEventListener("input", (e) => {
      if (e.target && e.target.classList && e.target.classList.contains("ov-review-note")) {
        draftNote = String(e.target.value || "");
      }
    });

    document.body.appendChild(backdropEl);
    return backdropEl;
  }

  function currentItem() {
    return lightboxItems[activeItemIdx] || null;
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

  function shaBadgeHtml(ev) {
    const res = shaCache.get(shaCacheKey(ev));
    if (verifyingSha) {
      return `<span class="ov-sha-badge" data-tone="muted">Verifying…</span>`;
    }
    if (!res) return "";
    if (res.error) {
      return `<span class="ov-sha-badge" data-tone="bad" title="${esc(res.error)}">Verify failed</span>`;
    }
    if (res.present_on_disk === false) {
      return `<span class="ov-sha-badge" data-tone="warn">Missing on disk</span>`;
    }
    const digest = shortDigest(res.sha256_actual);
    if (res.hash_match === true) {
      return `<span class="ov-sha-badge" data-tone="good" title="${esc(res.sha256_actual)}">SHA-256 verified · ${esc(digest)}</span>`;
    }
    if (res.hash_match === false) {
      return `<span class="ov-sha-badge" data-tone="bad" title="Actual: ${esc(res.sha256_actual)} | Expected: ${esc(res.sha256_expected)}">Mismatch · ${esc(digest)}</span>`;
    }
    return `<span class="ov-sha-badge" data-tone="info" title="${esc(res.sha256_actual)}">SHA-256 · ${esc(digest)}</span>`;
  }

  function seedReviewDraftFromCurrent() {
    const item = currentItem();
    selectedOutcome = entryReviewOutcome(item?.entry);
    draftNote = entryNoteText(item?.entry);
    lastSavedFlash = "";
  }

  function renderLightbox() {
    const el = ensureLightboxEl();
    const item = currentItem();
    if (!el || !dialogEl || !item) return;

    syncThemeFromWorkspace(el);
    el.classList.toggle("is-split", splitMode);

    const { entry, evidence: ev } = item;
    const badge = entryDisplayBadge(entry);
    const filename = ev.filename || ev.label || "Evidence";
    const total = lightboxItems.length;
    const hasPrev = activeItemIdx > 0;
    const hasNext = activeItemIdx < total - 1;
    const dlUrl = resolveDownloadUrl(ev);
    const imgUrl = ev.isImage ? resolveImageUrl(ev) : "";
    const tsLabel = entry?.started_at ? formatTimestamp(entry.started_at) : "";
    const zoomDisabled = !ev.isImage || !imgUrl;
    const canVerify = Boolean(ev.path || ev.url);
    const reqId = ++lightboxReqSeq;

    let stageHtml = "";
    if (ev.isImage && imgUrl) {
      stageHtml = `
        <div class="ov-lightbox-img-wrap">
          <img class="ov-lightbox-img is-fit" src="${esc(imgUrl)}" alt="${esc(ev.label || filename)}" draggable="false" />
          <span class="ov-lightbox-stage-dims" hidden></span>
        </div>
      `;
    } else if (ev.isText) {
      const initialCode = ev.text || "";
      currentSnippetText = initialCode;
      stageHtml = `
        <div class="ov-lightbox-code-wrap">
          <div class="ov-lightbox-code-bar">
            <span class="ov-lightbox-code-meta">${initialCode ? "Inline excerpt" : (ev.path ? "Loading snippet…" : "No text content")}</span>
            <button type="button" class="ov-lightbox-btn" data-ov-action="copy-code">Copy</button>
          </div>
          <pre class="ov-lightbox-code"><code>${esc(initialCode || (ev.path ? "Loading…" : ""))}</code></pre>
        </div>
      `;
    } else {
      currentSnippetText = "";
      stageHtml = `<div class="ov-lightbox-empty">No inline preview available for <strong>${esc(filename)}</strong>.${dlUrl ? " Use Download above to save a copy." : ""}</div>`;
    }

    dialogEl.innerHTML = `
      <header class="ov-lightbox-header">
        <div class="ov-lightbox-id-group">
          <h2 id="${TITLE_ID}" class="ov-lightbox-filename" title="${esc(filename)}">${esc(filename)}</h2>
          ${badge ? `<span class="ov-lightbox-badge">${esc(badge)}</span>` : ""}
        </div>
        <div class="ov-lightbox-controls">
          ${ev.isImage ? `
            <button type="button" class="ov-lightbox-btn" data-ov-action="zoom-fit" ${zoomDisabled ? "disabled" : ""}>Fit</button>
            <button type="button" class="ov-lightbox-btn" data-ov-action="zoom-100" ${zoomDisabled ? "disabled" : ""}>100%</button>
            <button type="button" class="ov-lightbox-btn" data-ov-action="zoom-out" aria-label="Zoom out" ${zoomDisabled ? "disabled" : ""}>−</button>
            <span class="ov-lightbox-zoom-pct">Fit</span>
            <button type="button" class="ov-lightbox-btn" data-ov-action="zoom-in" aria-label="Zoom in" ${zoomDisabled ? "disabled" : ""}>+</button>
          ` : ""}
          <button type="button" class="ov-lightbox-btn" data-ov-action="prev" ${hasPrev ? "" : "disabled"}>← Prev</button>
          <span class="ov-lightbox-counter">${activeItemIdx + 1} / ${total}</span>
          <button type="button" class="ov-lightbox-btn" data-ov-action="next" ${hasNext ? "" : "disabled"}>Next →</button>
          <button type="button" class="ov-lightbox-btn" data-ov-action="verify-sha" ${(!canVerify || verifyingSha) ? "disabled" : ""}>Verify SHA-256</button>
          <span class="ov-sha-slot">${shaBadgeHtml(ev)}</span>
          ${dlUrl ? `<a class="ov-lightbox-btn" href="${esc(dlUrl)}" download>Download</a>` : ""}
          <button type="button" class="ov-lightbox-btn" data-ov-action="toggle-split" aria-pressed="${splitMode ? "true" : "false"}">Split Pane</button>
          <button type="button" class="ov-lightbox-btn" data-ov-action="close" aria-label="Close evidence viewer">×</button>
        </div>
      </header>
      <div class="ov-lightbox-stage">${stageHtml}</div>
      <section class="ov-lightbox-review" aria-label="Confirm entry and run step">
        <div class="ov-review-top">
          <span class="ov-review-heading">Confirm entry &amp; run step</span>
          <span class="ov-review-meta">${esc([entry?.device_label, entry?.action_label || entry?.intended_activity, tsLabel].filter(Boolean).join(" · "))}</span>
          ${lastSavedFlash ? `<span class="ov-review-saved-badge">${esc(lastSavedFlash)}</span>` : ""}
        </div>
        <div class="ov-review-verdicts" role="group" aria-label="Practitioner outcome">
          ${OUTCOME_OPTIONS.map((opt) => `
            <button type="button" class="ov-verdict-btn" data-ov-outcome="${esc(opt.key)}" data-tone="${esc(opt.tone)}" aria-pressed="${selectedOutcome === opt.key ? "true" : "false"}" title="Shortcut: ${esc(opt.shortcut)}">${esc(opt.label)}</button>
          `).join("")}
        </div>
        <div class="ov-review-form-row">
          <textarea class="ov-review-note" maxlength="4000" placeholder="Notes / secondary notation…">${esc(draftNote)}</textarea>
          <div class="ov-review-actions">
            <button type="button" class="ov-lightbox-btn is-primary" data-ov-action="save-next" ${savingReview ? "disabled" : ""}>${savingReview ? "Saving…" : "Save & Next (Enter)"}</button>
            <button type="button" class="ov-lightbox-btn" data-ov-action="amend">Amend…</button>
            <button type="button" class="ov-lightbox-btn" data-ov-action="retract">Retract…</button>
          </div>
        </div>
      </section>
    `;

    bindStageInteractions(ev, reqId);
    applyImageTransform();
  }

  function bindStageInteractions(ev, reqId) {
    if (!dialogEl) return;

    if (ev.isImage) {
      const wrap = dialogEl.querySelector(".ov-lightbox-img-wrap");
      const img = dialogEl.querySelector(".ov-lightbox-img");
      const dims = dialogEl.querySelector(".ov-lightbox-stage-dims");
      if (img) {
        img.addEventListener("load", () => {
          if (reqId !== lightboxReqSeq || !lightboxOpen) return;
          if (dims && img.naturalWidth && img.naturalHeight) {
            dims.textContent = `${img.naturalWidth}×${img.naturalHeight}`;
            dims.hidden = false;
          }
        }, { once: true });
        img.addEventListener("error", () => {
          if (reqId !== lightboxReqSeq || !lightboxOpen) return;
          if (wrap) wrap.innerHTML = `<div class="ov-lightbox-empty">Image preview unavailable.</div>`;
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
      return;
    }

    if (ev.isText && !ev.text && ev.path) {
      fetchSnippet(ev.path, LIGHTBOX_MAX_LINES, LIGHTBOX_MAX_BYTES)
        .then((res) => {
          if (reqId !== lightboxReqSeq || !lightboxOpen || !dialogEl) return;
          const codeEl = dialogEl.querySelector(".ov-lightbox-code code");
          const metaEl = dialogEl.querySelector(".ov-lightbox-code-meta");
          if (res && typeof res.snippet === "string") {
            currentSnippetText = res.snippet;
            if (codeEl) codeEl.textContent = res.snippet;
            if (metaEl) {
              const parts = [];
              if (res.line_count !== undefined) parts.push(`${res.line_count}${res.truncated ? "+" : ""} lines`);
              if (res.byte_size !== undefined) parts.push(formatByteSize(res.byte_size));
              if (res.truncated) parts.push("truncated");
              metaEl.textContent = parts.join(" · ") || "Snippet loaded";
            }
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
  }

  function stepItem(delta) {
    if (!lightboxItems.length) return;
    const nextIdx = activeItemIdx + delta;
    if (nextIdx < 0 || nextIdx >= lightboxItems.length) return;
    activeItemIdx = nextIdx;
    verifyingSha = false;
    resetZoomState();
    seedReviewDraftFromCurrent();
    renderLightbox();
  }

  async function verifyCurrentSha() {
    const item = currentItem();
    if (!item || verifyingSha) return;
    const ev = item.evidence;
    const targetPath = ev.path || ev.url || "";
    if (!targetPath) return;
    verifyingSha = true;
    const key = shaCacheKey(ev);
    const reqId = lightboxReqSeq;
    renderLightbox();
    try {
      const res = await callApi(api, "journal/evidence/verify", {
        path: targetPath,
        expected_sha256: ev.sha256 || "",
      });
      shaCache.set(key, res || { ok: false, error: "Empty verification response." });
      if (res?.present_on_disk === false) {
        toast("Evidence file is missing on disk.", true);
      } else if (res?.hash_match === true) {
        playSound("ui", "success");
        toast("SHA-256 verified.");
      } else if (res?.hash_match === false) {
        toast("SHA-256 mismatch detected!", true);
      }
    } catch (err) {
      shaCache.set(key, { ok: false, error: err?.message || "Verification failed." });
      toast(err?.message || "SHA-256 verification failed.", true);
    } finally {
      verifyingSha = false;
      if (lightboxOpen && reqId === lightboxReqSeq) {
        renderLightbox();
      }
    }
  }

  async function saveReviewAndNext() {
    const item = currentItem();
    if (!item || savingReview) return;
    if (!VALID_REVIEW_KEYS.has(selectedOutcome)) {
      toast("Select Confirmed, Partial, Failed, or Unable before saving.", true);
      dialogEl?.querySelector('.ov-verdict-btn[data-ov-outcome="confirmed"]')?.focus();
      return;
    }
    const originalEntry = item.entry;
    const entryId = originalEntry?.id;
    if (!entryId) {
      toast("Cannot save review: entry has no ID.", true);
      return;
    }
    const noteEl = dialogEl?.querySelector(".ov-review-note");
    const noteText = noteEl ? String(noteEl.value || "") : draftNote;
    draftNote = noteText;
    savingReview = true;
    const saveBtn = dialogEl?.querySelector('[data-ov-action="save-next"]');
    if (saveBtn) {
      saveBtn.disabled = true;
      saveBtn.textContent = "Saving…";
    }
    try {
      const savedEntry = await callApi(api, `journal/entries/${encodeURIComponent(String(entryId))}/outcome`, {
        practitioner_outcome: selectedOutcome,
        practitioner_note: noteText,
        reason: `Evidence review: ${selectedOutcome}`,
      });
      const updated = savedEntry && typeof savedEntry === "object"
        ? savedEntry
        : { ...originalEntry, practitioner_outcome: selectedOutcome, practitioner_note: noteText };
      for (let i = 0; i < lightboxItems.length; i += 1) {
        if (String(lightboxItems[i].entry?.id) === String(entryId)) {
          lightboxItems[i] = { ...lightboxItems[i], entry: updated };
        }
      }
      playSound("ui", "success");
      toast(`Saved as ${OUTCOME_OPTIONS.find((o) => o.key === selectedOutcome)?.label || selectedOutcome}.`);
      if (onReviewSaved) onReviewSaved(updated, originalEntry);
      savingReview = false;
      if (activeItemIdx < lightboxItems.length - 1) {
        stepItem(1);
      } else {
        lastSavedFlash = "Saved";
        renderLightbox();
      }
    } catch (err) {
      savingReview = false;
      toast(err?.message || "Could not save review.", true);
      if (lightboxOpen) renderLightbox();
    }
  }

  function handleDialogClick(e) {
    const outcomeBtn = e.target.closest("[data-ov-outcome]");
    if (outcomeBtn) {
      const val = outcomeBtn.getAttribute("data-ov-outcome") || "";
      if (VALID_REVIEW_KEYS.has(val)) {
        selectedOutcome = val;
        updateVerdictButtonsUi();
      }
      return;
    }

    const actionEl = e.target.closest("[data-ov-action]");
    if (!actionEl) return;
    const action = actionEl.getAttribute("data-ov-action");
    if (action === "close") closeLightbox();
    else if (action === "prev") stepItem(-1);
    else if (action === "next") stepItem(1);
    else if (action === "zoom-fit") {
      resetZoomState();
      applyImageTransform();
    } else if (action === "zoom-100") setCustomZoom(1);
    else if (action === "zoom-in") setCustomZoom((zoomMode === "fit" ? 1 : zoomScale) * 1.25);
    else if (action === "zoom-out") setCustomZoom((zoomMode === "fit" ? 1 : zoomScale) / 1.25);
    else if (action === "verify-sha") verifyCurrentSha();
    else if (action === "toggle-split") setSplitMode(!splitMode);
    else if (action === "save-next") saveReviewAndNext();
    else if (action === "copy-code") {
      copyTextSafe(currentSnippetText)
        .then((ok) => toast(ok ? "Snippet copied." : "Could not copy snippet.", !ok))
        .catch(() => toast("Could not copy snippet.", true));
    } else if (action === "amend") {
      const entry = currentItem()?.entry;
      if (entry && onAmendRequested) onAmendRequested(entry);
    } else if (action === "retract") {
      const entry = currentItem()?.entry;
      if (entry && onRetractRequested) onRetractRequested(entry);
    }
  }

  function trapFocus(e) {
    if (!dialogEl || splitMode || e.key !== "Tab") return;
    const focusables = Array.from(
      dialogEl.querySelectorAll('button:not([disabled]), a[href], textarea:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])')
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
    if (!lightboxOpen) {
      if (e.key === "Escape" && peekEl && !peekEl.hidden) {
        e.preventDefault();
        hidePeek();
      }
      return;
    }
    if (e.key === "Escape") {
      e.preventDefault();
      closeLightbox();
      return;
    }
    if (e.key === "Tab") {
      trapFocus(e);
      return;
    }
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      saveReviewAndNext();
      return;
    }
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (isTypingTarget(e.target)) return;

    if (e.key === "ArrowLeft") {
      e.preventDefault();
      stepItem(-1);
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      stepItem(1);
    } else if (e.key === "1") {
      selectedOutcome = "confirmed";
      updateVerdictButtonsUi();
    } else if (e.key === "2") {
      selectedOutcome = "partial";
      updateVerdictButtonsUi();
    } else if (e.key === "3") {
      selectedOutcome = "failed";
      updateVerdictButtonsUi();
    } else if (e.key === "4") {
      selectedOutcome = "unable_to_confirm";
      updateVerdictButtonsUi();
    } else if (e.key === "Enter" && !isNativeActivatable(e.target)) {
      e.preventDefault();
      saveReviewAndNext();
    }
  }

  function openLightbox({ entry, evidenceIndex = 0, items, triggerEl } = {}) {
    hidePeek();
    const { flat, startIdx } = normaliseOpenArgs({ entry, evidenceIndex, items });
    if (!flat.length) return false;
    ensureDocKeyListener();
    const el = ensureLightboxEl();
    if (!el || !dialogEl) return false;

    if (!lightboxOpen) {
      lastTriggerEl = triggerEl || (typeof document !== "undefined" ? document.activeElement : null);
    }
    lightboxItems = flat;
    activeItemIdx = startIdx;
    verifyingSha = false;
    savingReview = false;
    resetZoomState();
    seedReviewDraftFromCurrent();
    lightboxOpen = true;
    el.hidden = false;
    renderLightbox();
    dialogEl.focus();
    return true;
  }

  function closeLightbox() {
    if (!lightboxOpen) return;
    lightboxOpen = false;
    lightboxReqSeq += 1;
    verifyingSha = false;
    savingReview = false;
    dragState = null;
    if (backdropEl) backdropEl.hidden = true;
    const toRestore = lastTriggerEl;
    lastTriggerEl = null;
    if (toRestore && typeof toRestore.focus === "function" && toRestore.isConnected !== false) {
      try { toRestore.focus(); } catch {}
    }
  }

  function setSplitMode(enabled) {
    splitMode = Boolean(enabled);
    if (backdropEl) backdropEl.classList.toggle("is-split", splitMode);
    if (dialogEl) {
      const btn = dialogEl.querySelector('[data-ov-action="toggle-split"]');
      if (btn) btn.setAttribute("aria-pressed", splitMode ? "true" : "false");
    }
  }

  function unbindRoot(rootEl) {
    const rec = boundRoots.get(rootEl);
    if (!rec) return;
    rootEl.removeEventListener("pointerover", rec.onPointerOver);
    rootEl.removeEventListener("pointerout", rec.onPointerOut);
    rootEl.removeEventListener("click", rec.onClick);
    rootEl.removeEventListener("keydown", rec.onKeydown);
    boundRoots.delete(rootEl);
  }

  function bindContainer(rootEl, getContextFn) {
    if (!rootEl || typeof rootEl.addEventListener !== "function") return;
    ensureDocKeyListener();
    activeContextFn = getContextFn;
    if (boundRoots.has(rootEl)) unbindRoot(rootEl);

    const onPointerOver = (e) => {
      const chip = e.target?.closest?.("[data-j-ev-chip]");
      if (!chip || !rootEl.contains(chip)) return;
      if (e.relatedTarget && chip.contains(e.relatedTarget)) return;
      if (lightboxOpen || getHoverEnabled() === false) return;
      if (peekCloseTimer) {
        clearTimeout(peekCloseTimer);
        peekCloseTimer = null;
      }
      if (peekEl && !peekEl.hidden && peekAnchorEl === chip) return;
      if (peekOpenTimer) {
        clearTimeout(peekOpenTimer);
        peekOpenTimer = null;
      }
      peekOpenTimer = setTimeout(() => {
        peekOpenTimer = null;
        if (lightboxOpen || getHoverEnabled() === false) return;
        const target = resolveChipTarget(chip, getContextFn);
        if (target) showPeek(chip, target);
      }, PEEK_OPEN_DELAY_MS);
    };

    const onPointerOut = (e) => {
      const chip = e.target?.closest?.("[data-j-ev-chip]");
      if (!chip || !rootEl.contains(chip)) return;
      if (e.relatedTarget && (chip.contains(e.relatedTarget) || peekEl?.contains(e.relatedTarget))) return;
      schedulePeekClose();
    };

    const onClick = (e) => {
      const chip = e.target?.closest?.("[data-j-ev-chip]");
      if (!chip || !rootEl.contains(chip)) return;
      e.preventDefault();
      const target = resolveChipTarget(chip, getContextFn);
      if (!target) return;
      openLightbox({
        entry: target.entry,
        evidenceIndex: target.evidenceIndex,
        items: target.items,
        triggerEl: chip,
      });
    };

    const onKeydown = (e) => {
      if (e.key !== "Enter" && e.key !== " ") return;
      const chip = e.target?.closest?.("[data-j-ev-chip]");
      if (!chip || !rootEl.contains(chip) || chip !== e.target) return;
      if (isNativeActivatable(chip)) return;
      e.preventDefault();
      const target = resolveChipTarget(chip, getContextFn);
      if (!target) return;
      openLightbox({
        entry: target.entry,
        evidenceIndex: target.evidenceIndex,
        items: target.items,
        triggerEl: chip,
      });
    };

    rootEl.addEventListener("pointerover", onPointerOver);
    rootEl.addEventListener("pointerout", onPointerOut);
    rootEl.addEventListener("click", onClick);
    rootEl.addEventListener("keydown", onKeydown);
    boundRoots.set(rootEl, { onPointerOver, onPointerOut, onClick, onKeydown });
  }

  function destroy() {
    hidePeek();
    closeLightbox();
    for (const rootEl of Array.from(boundRoots.keys())) {
      unbindRoot(rootEl);
    }
    if (docKeyHandlerBound && typeof document !== "undefined") {
      document.removeEventListener("keydown", handleGlobalKeydown);
      docKeyHandlerBound = false;
    }
    if (peekEl) {
      peekEl.remove();
      peekEl = null;
    }
    if (backdropEl) {
      backdropEl.remove();
      backdropEl = null;
      dialogEl = null;
    }
    snippetCache.clear();
    shaCache.clear();
    activeContextFn = null;
    lightboxItems = [];
  }

  return {
    bindContainer,
    openLightbox,
    closeLightbox,
    hidePeek,
    isLightboxOpen: () => lightboxOpen,
    setSplitMode,
    destroy,
  };
}
