/**
 * PUMA Canvas × OpenVAL Journal — Contextual Batch Action Bar (`0.6.0-beta.2`)
 * Pure ESM, zero side effects on import.
 * Language: en-GB (artefact, colour, organise, behaviour).
 */

function fallbackEsc(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function renderBatchBar({
  esc = fallbackEsc,
  el,
  selectedCount = 0,
  totalVisible = 0,
  busy = false,
} = {}) {
  if (!el) return;
  const count = Math.max(0, Number(selectedCount) || 0);
  if (!count) {
    el.hidden = true;
    el.innerHTML = "";
    return;
  }

  const safeEsc = typeof esc === "function" ? esc : fallbackEsc;
  const total = Math.max(count, Number(totalVisible) || 0);
  const disabledAttr = busy ? " disabled" : "";

  el.hidden = false;
  el.innerHTML = `<div class="ov-batch-bar-inner" role="region" aria-label="Batch actions for selected entries"><span class="ov-batch-count"><strong>${safeEsc(count)}</strong> of ${safeEsc(total)} selected</span><div class="ov-batch-actions"><button type="button" class="ov-btn ov-btn-good" data-ov-action="batch-confirm"${disabledAttr}>Confirm selected</button><button type="button" class="ov-btn" data-ov-action="open-bind"${disabledAttr}>Add to session…</button><button type="button" class="ov-btn ov-btn-primary" data-ov-action="export-selected"${disabledAttr}>Export selected →</button><button type="button" class="ov-btn ov-btn-ghost" data-ov-action="clear-selection">Clear selection</button></div></div>`;
}
