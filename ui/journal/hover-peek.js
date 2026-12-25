// PUMA Canvas × OpenVAL Journal — Evidence Hover Peek popover.
// Pure ESM · zero side effects on import · zero new tabs · zero eval.

const PEEK_OPEN_DELAY_MS = 200;
const PEEK_CLOSE_DELAY_MS = 120;
const VIEWPORT_MARGIN_PX = 12;
const PEEK_OFFSET_PX = 8;
const PEEK_MAX_LINES = 24;
const PEEK_MAX_BYTES = 4096;
const STYLE_ID = "ov-journal-hover-peek-styles";

const IMAGE_EXT_RE = /\.(png|jpe?g|webp|gif|bmp)$/i;
const TEXT_EXT_RE = /\.(log|txt|xml|json|jsonl|csv|gtl)$/i;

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

function isImagePath(raw) {
  const clean = String(raw || "").trim().split(/[?#]/)[0];
  return Boolean(clean && IMAGE_EXT_RE.test(clean));
}

function defaultResolveImageUrl(ev) {
  if (!ev) return "";
  const urlCandidate = String(ev.url || "").trim();
  if (isAllowedImageUrl(urlCandidate)) return urlCandidate;
  const pathCandidate = String(ev.path || "").trim();
  if (isAllowedImageUrl(pathCandidate)) return pathCandidate;
  if (isSafeRawPath(pathCandidate) && (isImagePath(pathCandidate) || String(ev.kind || "").toLowerCase().includes("screenshot") || String(ev.kind || "").toLowerCase().includes("image"))) {
    return `/api/journal/evidence-file?path=${encodeURIComponent(pathCandidate)}`;
  }
  return "";
}

function normalisePeekItem(raw) {
  if (!raw || typeof raw !== "object") {
    return {
      raw,
      entry: null,
      evidence: {
        kind: "file",
        path: "",
        url: "",
        filename: "Evidence",
        label: "Evidence",
        text: "",
        isImage: false,
        isText: false,
      },
      entryId: "",
      deviceAlias: "",
      timestamp: "",
    };
  }

  const hasNestedEvidence = raw.evidence && typeof raw.evidence === "object";
  const ev = hasNestedEvidence ? raw.evidence : raw;
  const entry = raw.entry && typeof raw.entry === "object" ? raw.entry : null;

  const path = String(ev.path || "").trim();
  const url = String(ev.url || "").trim();
  const filename = String(
    ev.filename || ev.name || (path || url).split(/[\\/]/).pop() || ev.label || "Evidence"
  ).trim();
  const label = String(ev.label || filename || "Evidence").trim();
  const kind = String(ev.kind || "file").trim().toLowerCase();
  const text = String(ev.text || ev.excerpt || ev.preview || "");
  const cleanFilename = filename.split(/[?#]/)[0];
  const cleanPath = path.split(/[?#]/)[0];
  const cleanUrl = url.split(/[?#]/)[0];
  const hasImageExt = IMAGE_EXT_RE.test(cleanFilename) || IMAGE_EXT_RE.test(cleanPath) || IMAGE_EXT_RE.test(cleanUrl);
  const hasTextExt = TEXT_EXT_RE.test(cleanFilename) || TEXT_EXT_RE.test(cleanPath) || TEXT_EXT_RE.test(cleanUrl);
  const isImage = typeof ev.isImage === "boolean"
    ? ev.isImage
    : (kind.includes("screenshot") || kind.includes("image") || kind.includes("photo") || hasImageExt);
  const isText = typeof ev.isText === "boolean"
    ? (ev.isText || (!isImage && hasTextExt))
    : (!isImage && (Boolean(text) || kind.includes("gtl") || kind.includes("log") || kind.includes("xml") || kind.includes("text") || kind.includes("json") || hasTextExt));

  const entryId = String(
    entry?.display_id || entry?.id || raw.display_id || raw.entry_id || raw.entryId || ""
  ).trim();
  const activityLabel = String(
    entry?.effective_action_label || entry?.effective_intended_activity || entry?.action_label || entry?.intended_activity
    || raw.activity_label || raw.activity || ev.activity || ""
  ).trim();
  const appName = String(
    entry?.app_name || entry?.app_id || raw.app_name || raw.app_id || ev.app_name || ""
  ).trim();
  const deviceAlias = String(
    entry?.device_display_label || entry?.device_alias || entry?.device_label || entry?.device_id
    || raw.device_display_label || raw.device_alias || raw.device_label || raw.device_id
    || ev.device_display_label || ev.device_alias || ev.device_label || ev.device_id || ""
  ).trim();
  const timestamp = String(
    entry?.started_at || entry?.timestamp || raw.started_at || raw.timestamp || ev.timestamp || ev.captured_at || ""
  ).trim();

  return {
    raw,
    entry,
    evidence: {
      ...ev,
      kind,
      path,
      url,
      filename,
      label,
      text,
      isImage,
      isText,
    },
    entryId,
    activityLabel,
    appName,
    deviceAlias,
    timestamp,
  };
}

function formatKindLabel(kind) {
  const k = String(kind || "").trim().toLowerCase();
  if (!k || k === "file" || k === "artifact" || k === "artefact") return "Artefact";
  if (k.includes("screenshot") || k.includes("image") || k.includes("photo")) return "Screenshot";
  if (k.includes("gtl")) return "GTL log";
  if (k.includes("xml") || k.includes("hierarchy")) return "UI layout (XML)";
  if (k.includes("jsonl") || k.includes("json")) return "JSON data";
  if (k.includes("csv")) return "CSV table";
  if (k.includes("log") || k.includes("text") || k.includes("txt")) return "Log excerpt";
  const cleaned = k.replace(/[_-]+/g, " ").trim();
  return cleaned ? `${cleaned.charAt(0).toUpperCase()}${cleaned.slice(1)}` : "Artefact";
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

function syncThemeFromWorkspace(el) {
  if (!el || typeof document === "undefined") return;
  const ws = document.getElementById("journal-workspace");
  const theme = ws?.getAttribute("data-journal-theme") || "";
  if (theme) el.setAttribute("data-journal-theme", theme);
  else el.removeAttribute("data-journal-theme");
}

function injectPeekStylesOnce() {
  if (typeof document === "undefined" || document.getElementById(STYLE_ID)) return;
  const style = document.createElement("style");
  style.id = STYLE_ID;
  style.textContent = `
.ov-peek-popover {
  pointer-events: auto;
  z-index: 9400;
  font-family: var(--ov-font-sans, var(--puma-font-sans, system-ui, -apple-system, sans-serif));
}
:where(.ov-peek-popover) {
  position: fixed;
  z-index: 9400;
  width: 380px;
  max-width: min(420px, calc(100vw - 24px));
  max-height: min(580px, calc(100vh - 24px));
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 11px 12px;
  border-radius: var(--puma-radius-panel, 10px);
  background: var(--ov-bg-surface, var(--puma-bg-surface, #FFFFFF));
  color: var(--ov-text-primary, var(--puma-text-primary, #14243B));
  border: 1px solid var(--ov-border-strong, var(--puma-border-strong, #B8C7DC));
  box-shadow: var(--ov-shadow-lg, var(--puma-shadow-lg, 0 14px 36px rgba(20, 36, 59, 0.16)));
  cursor: pointer;
  overflow: hidden;
  font: 12px/1.4 var(--ov-font-sans, var(--puma-font-sans, system-ui, -apple-system, sans-serif));
  box-sizing: border-box;
}
:where(.ov-peek-popover[data-journal-theme="dark"]) {
  background: var(--ov-bg-elevated, var(--puma-bg-elevated, #1C2B42));
  color: var(--ov-text-primary, var(--puma-text-primary, #EAF0F8));
  border-color: var(--ov-border-strong, var(--puma-border-strong, #3B5274));
  box-shadow: var(--ov-shadow-lg, var(--puma-shadow-lg, 0 16px 40px rgba(0, 0, 0, 0.62)));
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
  font: 600 12px/1.3 var(--ov-font-sans, var(--puma-font-sans, system-ui, -apple-system, sans-serif));
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
:where(.ov-peek-dims) {
  flex: 0 0 auto;
  padding: 1px 7px;
  border-radius: var(--puma-radius-pill, 999px);
  font: 600 11px/1.25 var(--ov-font-mono, var(--puma-font-mono, monospace));
  font-variant-numeric: tabular-nums lining-nums;
  white-space: nowrap;
  background: var(--ov-bg-subtle, var(--puma-bg-subtle, #ECF2F9));
  color: var(--ov-text-secondary, var(--puma-text-secondary, #42546D));
  border: 1px solid var(--ov-border, var(--puma-border, #D4DFEE));
}
:where(.ov-peek-meta) {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 8px;
  font: 500 11.5px/1.3 var(--ov-font-sans, var(--puma-font-sans, system-ui, -apple-system, sans-serif));
  color: var(--ov-text-muted, var(--puma-text-muted, #5E6F87));
}
:where(.ov-peek-pill) {
  display: inline-flex;
  align-items: center;
  padding: 1px 7px;
  border-radius: var(--puma-radius-pill, 999px);
  font: 600 11px/1.3 var(--ov-font-mono, var(--puma-font-mono, monospace));
  font-variant-numeric: tabular-nums lining-nums;
  white-space: nowrap;
  background: var(--ov-accent-pill-bg, var(--puma-accent-pill-bg, #E9F0FA));
  color: var(--ov-accent, var(--puma-accent, #1C4286));
  border: 1px solid var(--ov-accent-border, var(--puma-accent-border, #8AA9D6));
}
:where(.ov-peek-caption) {
  font: 600 12px/1.35 var(--ov-font-sans, var(--puma-font-sans, system-ui, -apple-system, sans-serif));
  color: var(--ov-text-primary, var(--puma-text-primary, #14243B));
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  overflow-wrap: anywhere;
}
:where(.ov-peek-body) {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 96px;
  max-height: min(454px, calc(100vh - 126px));
  overflow: auto;
  border-radius: var(--puma-radius-card, 8px);
  background: var(--ov-bg-subtle, var(--puma-bg-subtle, #ECF2F9));
  border: 1px solid var(--ov-border, var(--puma-border, #D4DFEE));
}
.ov-peek-popover .ov-peek-body.is-image,
.ov-peek-popover[data-journal-theme="light"] .ov-peek-body.is-image {
  background: var(--puma-wada-lyons-blue-deep, #112A58);
  border-color: var(--puma-border-strong, #B8C7DC);
  padding: 6px;
}
.ov-peek-popover .ov-peek-body.is-image .ov-peek-img {
  background: var(--puma-wada-lyons-blue-deep, #112A58);
  border-color: var(--puma-border, #D4DFEE);
}
.ov-peek-popover .ov-peek-body.is-image .ov-peek-status {
  color: var(--puma-nav-ink-muted, rgba(255, 255, 255, 0.86));
}
:where(.ov-peek-img) {
  display: block;
  max-width: 100%;
  max-height: min(440px, calc(100vh - 140px));
  object-fit: contain;
  border-radius: var(--puma-radius-sm, 6px);
}
:where(.ov-peek-code) {
  margin: 0;
  width: 100%;
  max-height: min(430px, calc(100vh - 150px));
  padding: 8px 10px;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-word;
  font: 11.5px/1.45 var(--ov-font-mono, var(--puma-font-mono, monospace));
  font-variant-ligatures: none;
  color: var(--ov-text-primary, var(--puma-text-primary, #14243B));
  box-sizing: border-box;
}
:where(.ov-peek-status) {
  padding: 18px 12px;
  color: var(--ov-text-muted, var(--puma-text-muted, #5E6F87));
  font: 500 12px/1.4 var(--ov-font-sans, var(--puma-font-sans, system-ui, -apple-system, sans-serif));
  text-align: center;
}
:where(.ov-peek-foot) {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font: 500 11px/1.3 var(--ov-font-sans, var(--puma-font-sans, system-ui, -apple-system, sans-serif));
  color: var(--ov-text-muted, var(--puma-text-muted, #5E6F87));
  border-top: 1px solid var(--ov-border, var(--puma-border, #D4DFEE));
  padding-top: 6px;
}
:where(.ov-peek-verdicts) {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
}
:where(.ov-peek-vbtn) {
  appearance: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 22px;
  padding: 0 7px;
  border-radius: var(--puma-radius-pill, 999px);
  border: 1px solid var(--ov-border-strong, var(--puma-border-strong, #B8C7DC));
  background: var(--ov-bg-surface, var(--puma-bg-surface, #FFFFFF));
  color: var(--ov-text-primary, var(--puma-text-primary, #14243B));
  font: 600 11px/1 var(--ov-font-sans, var(--puma-font-sans, system-ui, -apple-system, sans-serif));
  cursor: pointer;
}
:where(.ov-peek-vbtn[data-tone="good"]) {
  border-color: var(--ov-green-border, var(--puma-good-border, #9AD1B3));
  color: var(--ov-good, var(--puma-good, #1F7A4C));
  background: var(--ov-green-pill-bg, var(--puma-good-pill-bg, #E6F4EC));
}
:where(.ov-peek-vbtn[data-tone="warn"]) {
  border-color: var(--ov-amber-border, var(--puma-warn-border, #DF9A4E));
  color: var(--ov-warn, var(--puma-warn, #8A4F08));
  background: var(--ov-amber-pill-bg, var(--puma-warn-pill-bg, #FEF4E2));
}
:where(.ov-peek-vbtn[data-tone="bad"]) {
  border-color: var(--ov-red-border, var(--puma-bad-border, #E8998B));
  color: var(--ov-bad, var(--puma-bad, #B32B16));
  background: var(--ov-red-pill-bg, var(--puma-bad-pill-bg, #FDECE9));
}
:where(.ov-peek-hint) {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
`;
  document.head.appendChild(style);
}

export function createHoverPeek({
  esc = fallbackEsc,
  resolveImageUrl,
  fetchSnippet,
  formatTimestamp,
  getHoverEnabled,
  onPromoteToLightbox,
  onQuickOutcome,
} = {}) {
  const safeEsc = typeof esc === "function" ? esc : fallbackEsc;
  const imgResolver = typeof resolveImageUrl === "function" ? resolveImageUrl : defaultResolveImageUrl;
  const snippetFetcher = typeof fetchSnippet === "function" ? fetchSnippet : null;
  const tsFormatter = typeof formatTimestamp === "function" ? formatTimestamp : ((v) => String(v || ""));
  const hoverEnabledFn = typeof getHoverEnabled === "function" ? getHoverEnabled : (() => true);
  const promoteFn = typeof onPromoteToLightbox === "function" ? onPromoteToLightbox : null;
  const quickOutcomeFn = typeof onQuickOutcome === "function" ? onQuickOutcome : null;

  const snippetCache = new Map();

  let peekEl = null;
  let openTimer = null;
  let closeTimer = null;
  let activeAnchorEl = null;
  let activeItem = null;
  let activeIdentity = "";
  let activeNormalised = null;
  let pendingAnchorEl = null;
  let pendingIdentity = "";
  let reqSeq = 0;
  let keyListenerBound = false;

  function peekIdentity(item, targetEl) {
    const entryId = item?.entry?.id ?? item?.entry_id ?? item?.entryId ?? targetEl?.dataset?.jEntryId ?? "";
    const evIdx = item?.evidenceIndex ?? item?.evidence_index ?? targetEl?.dataset?.jEvIndex ?? 0;
    return `${entryId || ""}:${evIdx ?? 0}`;
  }

  function clearTimers() {
    if (openTimer) {
      clearTimeout(openTimer);
      openTimer = null;
    }
    pendingAnchorEl = null;
    pendingIdentity = "";
    if (closeTimer) {
      clearTimeout(closeTimer);
      closeTimer = null;
    }
  }

  function isOpen() {
    return Boolean(peekEl && !peekEl.hidden);
  }

  function safeResolveImg(ev) {
    const candidate = String(imgResolver(ev) || "").trim();
    if (isAllowedImageUrl(candidate)) return candidate;
    return defaultResolveImageUrl(ev);
  }

  function handleDocKeydown(e) {
    if (e.key !== "Escape") return;
    if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey) return;
    if (!isOpen()) return;
    e.preventDefault();
    hide();
  }

  function ensureKeyListener() {
    if (keyListenerBound || typeof document === "undefined") return;
    document.addEventListener("keydown", handleDocKeydown);
    keyListenerBound = true;
  }

  function ensurePeekEl() {
    if (typeof document === "undefined") return null;
    if (peekEl) return peekEl;
    injectPeekStylesOnce();
    peekEl = document.createElement("div");
    peekEl.className = "ov-peek-popover";
    peekEl.hidden = true;
    peekEl.setAttribute("role", "dialog");
    peekEl.setAttribute("aria-label", "Evidence preview");
    peekEl.setAttribute("aria-live", "off");

    peekEl.addEventListener("pointerenter", () => {
      if (closeTimer) {
        clearTimeout(closeTimer);
        closeTimer = null;
      }
    });

    peekEl.addEventListener("pointerleave", () => {
      scheduleHide();
    });

    peekEl.addEventListener("click", (e) => {
      const verdictBtn = e.target.closest?.("[data-ov-peek-verdict]");
      if (verdictBtn) {
        e.preventDefault();
        e.stopPropagation();
        const eid = verdictBtn.dataset.ovPeekEntry || activeItem?.entry?.id || "";
        const verdict = verdictBtn.dataset.ovPeekVerdict || "";
        hide();
        if (eid && verdict && quickOutcomeFn) quickOutcomeFn(eid, verdict);
        return;
      }
      e.preventDefault();
      e.stopPropagation();
      if (!activeItem) return;
      const promoted = activeItem;
      hide();
      if (promoteFn) promoteFn(promoted);
    });

    document.body.appendChild(peekEl);
    ensureKeyListener();
    return peekEl;
  }

  function positionPopover(anchorEl) {
    if (!peekEl || peekEl.hidden || !anchorEl || typeof window === "undefined") return;
    if (typeof anchorEl.getBoundingClientRect !== "function") return;

    const vw = window.innerWidth || 1366;
    const vh = window.innerHeight || 768;
    const aRect = anchorEl.getBoundingClientRect();
    const pRect = peekEl.getBoundingClientRect();

    const maxW = Math.max(120, vw - VIEWPORT_MARGIN_PX * 2);
    const maxH = Math.max(100, vh - VIEWPORT_MARGIN_PX * 2);
    const pw = Math.min(pRect.width || 380, maxW);
    const ph = Math.min(pRect.height || 420, maxH);

    let left = aRect.left;
    let top = aRect.bottom + PEEK_OFFSET_PX;

    if (top + ph > vh - VIEWPORT_MARGIN_PX) {
      const above = aRect.top - ph - PEEK_OFFSET_PX;
      if (above >= VIEWPORT_MARGIN_PX) {
        top = above;
      } else {
        const rightRoom = vw - aRect.right - PEEK_OFFSET_PX - VIEWPORT_MARGIN_PX;
        const leftRoom = aRect.left - PEEK_OFFSET_PX - VIEWPORT_MARGIN_PX;
        if (rightRoom >= pw) {
          left = aRect.right + PEEK_OFFSET_PX;
          top = aRect.top;
        } else if (leftRoom >= pw) {
          left = aRect.left - pw - PEEK_OFFSET_PX;
          top = aRect.top;
        } else {
          top = vh - VIEWPORT_MARGIN_PX - ph;
        }
      }
    }

    if (left + pw > vw - VIEWPORT_MARGIN_PX) {
      left = vw - VIEWPORT_MARGIN_PX - pw;
    }
    left = Math.min(vw - VIEWPORT_MARGIN_PX - pw, Math.max(VIEWPORT_MARGIN_PX, left));
    top = Math.min(vh - VIEWPORT_MARGIN_PX - ph, Math.max(VIEWPORT_MARGIN_PX, top));

    peekEl.style.left = `${Math.round(left)}px`;
    peekEl.style.top = `${Math.round(top)}px`;
  }

  function renderContent(norm, bodyHtml, dimsText = "") {
    const el = ensurePeekEl();
    if (!el) return;
    const ev = norm.evidence;
    const title = ev.filename || ev.label || "Evidence";
    const formattedTs = norm.timestamp ? String(tsFormatter(norm.timestamp) || "").trim() : "";
    const metaParts = [];
    if (norm.entryId) {
      metaParts.push(`<span class="ov-peek-pill">${safeEsc(norm.entryId)}</span>`);
    }
    if (norm.appName) {
      metaParts.push(`<span class="ov-peek-meta-item" title="App">${safeEsc(norm.appName)}</span>`);
    }
    if (norm.deviceAlias) {
      metaParts.push(`<span class="ov-peek-meta-item" title="Phone">${safeEsc(norm.deviceAlias)}</span>`);
    }
    if (formattedTs) {
      metaParts.push(`<span class="ov-peek-meta-item" title="Timestamp">${safeEsc(formattedTs)}</span>`);
    }

    const rawEntryId = String(activeItem?.entry?.id || activeItem?.entry_id || norm.entryId || "").trim();
    const isRetracted = Boolean(activeItem?.entry?.effective_retracted || activeItem?.entry?.retracted);
    const quickBtnsHtml = (quickOutcomeFn && rawEntryId && !isRetracted)
      ? `<div class="ov-peek-verdicts" role="group" aria-label="Quick verdict">
          <button type="button" class="ov-peek-vbtn" data-tone="good" data-ov-peek-verdict="confirmed" data-ov-peek-entry="${safeEsc(rawEntryId)}" title="Mark Confirmed">Confirm</button>
          <button type="button" class="ov-peek-vbtn" data-tone="warn" data-ov-peek-verdict="partial" data-ov-peek-entry="${safeEsc(rawEntryId)}" title="Mark Partial">Partial</button>
          <button type="button" class="ov-peek-vbtn" data-tone="bad" data-ov-peek-verdict="failed" data-ov-peek-entry="${safeEsc(rawEntryId)}" title="Mark Failed">Fail</button>
        </div>`
      : `<span>${safeEsc(formatKindLabel(ev.kind))}</span>`;

    el.innerHTML = `
      <div class="ov-peek-head">
        <span class="ov-peek-title" title="${safeEsc(title)}">${safeEsc(title)}</span>
        <span class="ov-peek-dims"${dimsText ? "" : " hidden"}>${safeEsc(dimsText)}</span>
      </div>
      ${norm.activityLabel ? `<div class="ov-peek-caption" title="${safeEsc(norm.activityLabel)}">${safeEsc(norm.activityLabel)}</div>` : ""}
      ${metaParts.length ? `<div class="ov-peek-meta">${metaParts.join("")}</div>` : ""}
      <div class="ov-peek-body${ev.isImage ? " is-image" : ""}">${bodyHtml}</div>
      <div class="ov-peek-foot">
        <span class="ov-peek-hint">Click preview for full viewer</span>
        ${quickBtnsHtml}
      </div>
    `;
  }

  async function loadSnippetCached(path) {
    if (!snippetFetcher || !path) return null;
    const key = `${path}|${PEEK_MAX_LINES}|${PEEK_MAX_BYTES}`;
    if (snippetCache.has(key)) return snippetCache.get(key);
    const res = await snippetFetcher(path, PEEK_MAX_LINES, PEEK_MAX_BYTES);
    snippetCache.set(key, res);
    return res;
  }

  function renderAndDisplay(targetEl, rawItem) {
    if (hoverEnabledFn() === false) return;
    const el = ensurePeekEl();
    if (!el) return;
    syncThemeFromWorkspace(el);

    const norm = normalisePeekItem(rawItem);
    const ev = norm.evidence;
    activeAnchorEl = targetEl;
    activeItem = rawItem;
    activeIdentity = peekIdentity(rawItem, targetEl);
    activeNormalised = norm;
    const mySeq = ++reqSeq;

    if (ev.isImage) {
      const imgUrl = safeResolveImg(ev);
      if (imgUrl) {
        renderContent(
          norm,
          `<img class="ov-peek-img" src="${safeEsc(imgUrl)}" alt="${safeEsc(ev.label || ev.filename || "Evidence preview")}" />`
        );
        const img = el.querySelector(".ov-peek-img");
        const dimsEl = el.querySelector(".ov-peek-dims");
        if (img) {
          img.addEventListener("load", () => {
            if (mySeq !== reqSeq || el.hidden) return;
            if (dimsEl && img.naturalWidth && img.naturalHeight) {
              dimsEl.textContent = `${img.naturalWidth}×${img.naturalHeight}`;
              dimsEl.hidden = false;
            }
            positionPopover(targetEl);
          }, { once: true });
          img.addEventListener("error", () => {
            if (mySeq !== reqSeq || el.hidden) return;
            const body = el.querySelector(".ov-peek-body");
            if (body) body.innerHTML = `<div class="ov-peek-status">Image preview unavailable</div>`;
            positionPopover(targetEl);
          }, { once: true });
        }
      } else {
        renderContent(norm, `<div class="ov-peek-status">Image preview unavailable</div>`);
      }
      el.hidden = false;
      positionPopover(targetEl);
      return;
    }

    if (ev.isText && ev.text) {
      const clamped = clampTextSnippet(ev.text, PEEK_MAX_LINES, PEEK_MAX_BYTES);
      renderContent(
        norm,
        `<pre class="ov-peek-code">${safeEsc(clamped.text)}</pre>`,
        clamped.truncated ? `${clamped.lineCount}+ lines` : `${clamped.lineCount} lines`
      );
      el.hidden = false;
      positionPopover(targetEl);
      return;
    }

    if (ev.isText && ev.path && snippetFetcher) {
      renderContent(norm, `<div class="ov-peek-status">Loading preview…</div>`);
      el.hidden = false;
      positionPopover(targetEl);
      loadSnippetCached(ev.path)
        .then((res) => {
          if (mySeq !== reqSeq || el.hidden) return;
          const text = typeof res === "string" ? res : String(res?.snippet || "");
          if (!text) {
            renderContent(norm, `<div class="ov-peek-status">No text preview available</div>`);
          } else {
            const clamped = clampTextSnippet(text, PEEK_MAX_LINES, PEEK_MAX_BYTES);
            const lineCount = res && typeof res === "object" && res.line_count !== undefined
              ? res.line_count
              : clamped.lineCount;
            const truncated = res && typeof res === "object" && typeof res.truncated === "boolean"
              ? res.truncated
              : clamped.truncated;
            const label = truncated ? `${lineCount}+ lines` : `${lineCount} lines`;
            renderContent(norm, `<pre class="ov-peek-code">${safeEsc(clamped.text)}</pre>`, label);
          }
          positionPopover(targetEl);
        })
        .catch(() => {
          if (mySeq !== reqSeq || el.hidden) return;
          renderContent(norm, `<div class="ov-peek-status">Text preview unavailable</div>`);
          positionPopover(targetEl);
        });
      return;
    }

    renderContent(
      norm,
      `<div class="ov-peek-status">${safeEsc(ev.label || ev.filename || "Evidence artefact")}</div>`
    );
    el.hidden = false;
    positionPopover(targetEl);
  }

  function show(targetEl, item) {
    if (!targetEl || !item) return;
    if (hoverEnabledFn() === false) return;
    if (closeTimer) {
      clearTimeout(closeTimer);
      closeTimer = null;
    }
    const nextIdentity = peekIdentity(item, targetEl);
    if (isOpen() && activeAnchorEl === targetEl && activeIdentity === nextIdentity) {
      return;
    }
    if (openTimer && pendingAnchorEl === targetEl && pendingIdentity === nextIdentity) {
      return;
    }
    if (openTimer) {
      clearTimeout(openTimer);
      openTimer = null;
    }
    pendingAnchorEl = targetEl;
    pendingIdentity = nextIdentity;
    openTimer = setTimeout(() => {
      openTimer = null;
      pendingAnchorEl = null;
      pendingIdentity = "";
      renderAndDisplay(targetEl, item);
    }, PEEK_OPEN_DELAY_MS);
  }

  function scheduleHide() {
    if (openTimer) {
      clearTimeout(openTimer);
      openTimer = null;
    }
    pendingAnchorEl = null;
    pendingIdentity = "";
    if (closeTimer) {
      clearTimeout(closeTimer);
    }
    closeTimer = setTimeout(() => {
      closeTimer = null;
      hide();
    }, PEEK_CLOSE_DELAY_MS);
  }

  function hide() {
    clearTimers();
    reqSeq += 1;
    activeAnchorEl = null;
    activeItem = null;
    activeIdentity = "";
    activeNormalised = null;
    if (peekEl) {
      peekEl.hidden = true;
    }
  }

  function destroy() {
    hide();
    if (keyListenerBound && typeof document !== "undefined") {
      document.removeEventListener("keydown", handleDocKeydown);
      keyListenerBound = false;
    }
    if (peekEl) {
      peekEl.remove();
      peekEl = null;
    }
    snippetCache.clear();
  }

  return {
    show,
    scheduleHide,
    hide,
    isOpen,
    destroy,
  };
}
