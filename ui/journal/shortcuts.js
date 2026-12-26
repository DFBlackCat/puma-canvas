/**
 * Keyboard shortcuts and focus guards for PUMA Canvas x OpenVAL Journal.
 * Pure ESM, zero side effects on import, British English comments.
 */

const EDITABLE_TAGS = new Set(["INPUT", "TEXTAREA", "SELECT"]);
const INTERACTIVE_SELECTOR = "button, a, select, input, textarea, summary, [role='button']";
const QUICK_VERDICTS = {
  c: "confirmed",
  p: "partial",
  f: "failed",
  u: "unable_to_confirm",
};

/**
 * Determine whether an event target accepts text editing or native form input.
 * @param {EventTarget|Element|null|undefined} el
 * @returns {boolean}
 */
export function isEditableTarget(el) {
  if (!el || typeof el !== "object") return false;
  const tag = String(el.tagName || "").toUpperCase();
  if (EDITABLE_TAGS.has(tag)) return true;
  if (el.isContentEditable) return true;
  if (typeof el.getAttribute === "function") {
    const ce = el.getAttribute("contenteditable");
    if (ce === "" || String(ce || "").toLowerCase() === "true") return true;
  }
  if (typeof el.closest === "function") {
    if (el.closest('[contenteditable="true"], [contenteditable=""]')) return true;
  }
  return false;
}

function isInteractiveControl(target) {
  if (!target || typeof target !== "object") return false;
  const tag = String(target.tagName || "").toUpperCase();
  if (tag === "BUTTON" || tag === "A" || tag === "SELECT" || tag === "INPUT" || tag === "TEXTAREA" || tag === "SUMMARY") {
    return true;
  }
  if (typeof target.getAttribute === "function" && String(target.getAttribute("role") || "").toLowerCase() === "button") {
    return true;
  }
  if (typeof target.closest === "function" && target.closest(INTERACTIVE_SELECTOR)) {
    return true;
  }
  return false;
}

function isFocusedOnRow(target) {
  if (target && typeof target.closest === "function" && target.closest("[data-ov-row]")) {
    return true;
  }
  const active = typeof document !== "undefined" ? document.activeElement : null;
  if (
    active
    && (target === document || target === document.body || target === document.documentElement)
    && typeof active.closest === "function"
    && active.closest("[data-ov-row]")
  ) {
    return true;
  }
  return false;
}

/**
 * Bind Journal keyboard shortcuts with strict modifier, editable-target,
 * interactive-control, and Escape dismissal-stack guards.
 *
 * @param {object} handlers
 * @param {() => boolean} [handlers.onClosePopovers]
 * @param {({ colId: string, delta: -1|1 }) => void} [handlers.onReorderColumn]
 * @param {() => boolean} [handlers.isAliasEditOpen]
 * @param {() => void} [handlers.closeAliasEdit]
 * @param {() => boolean} [handlers.isInspectorOpen]
 * @param {() => void} [handlers.closeInspector]
 * @param {() => boolean} [handlers.isQuickRecordOpen]
 * @param {() => void} [handlers.closeQuickRecord]
 * @param {() => void} [handlers.focusSearch]
 * @returns {() => void} unbind cleanup function
 */
export function bindJournalShortcuts(handlers = {}) {
  if (typeof document === "undefined" || typeof document.addEventListener !== "function") {
    return () => {};
  }

  const onKeyDown = (e) => {
    if (!handlers?.isActive?.()) return;

    const mod = Boolean(e.ctrlKey || e.metaKey);
    const key = String(e.key || "");
    const lower = key.toLowerCase();

    // Global command shortcuts (allowed even while editing inside an input).
    if (mod && lower === "k") {
      e.preventDefault();
      handlers.openPalette?.();
      return;
    }
    if (mod && lower === "l") {
      e.preventDefault();
      handlers.toggleWhere?.();
      return;
    }
    if (mod && !e.shiftKey && !e.altKey && lower === "c") {
      if (isEditableTarget(e.target)) return;
      if (handlers.isLightboxOpen?.() || handlers.isPaletteOpen?.() || handlers.isModalOpen?.()) return;
      const selText = typeof window !== "undefined" && window.getSelection ? String(window.getSelection()?.toString?.() || "") : "";
      if (selText) return;
      if (handlers.copyRowsTsv?.()) {
        e.preventDefault();
      }
      return;
    }

    // Strict Escape dismissal stack:
    // Popovers -> Hover -> Lightbox -> Palette -> Modal -> Quick Record -> Settings -> Alias Edit -> WHERE Drawer -> Gridcell edit exit -> Inspector
    if (key === "Escape") {
      if (handlers.onClosePopovers?.()) {
        e.preventDefault();
        return;
      }
      if (handlers.isHoverOpen?.()) {
        e.preventDefault();
        handlers.closeHover?.();
        return;
      }
      if (handlers.isLightboxOpen?.()) {
        e.preventDefault();
        handlers.closeLightbox?.();
        return;
      }
      if (handlers.isPaletteOpen?.()) {
        e.preventDefault();
        handlers.closePalette?.();
        return;
      }
      if (handlers.isModalOpen?.()) {
        e.preventDefault();
        handlers.closeModal?.();
        return;
      }
      if (handlers.isQuickRecordOpen?.()) {
        e.preventDefault();
        handlers.closeQuickRecord?.();
        return;
      }
      if (handlers.isSettingsOpen?.()) {
        e.preventDefault();
        handlers.closeSettings?.();
        return;
      }
      if (handlers.isAliasEditOpen?.()) {
        e.preventDefault();
        handlers.closeAliasEdit?.();
        return;
      }
      if (handlers.isWhereOpen?.()) {
        e.preventDefault();
        handlers.closeWhere?.();
        return;
      }
      const activeTd = e.target?.closest?.('td[role="gridcell"]');
      if (activeTd && e.target !== activeTd && isInteractiveControl(e.target)) {
        e.preventDefault();
        if (typeof e.target.setAttribute === "function") e.target.setAttribute("tabindex", "-1");
        if (typeof activeTd.focus === "function") activeTd.focus();
        return;
      }
      if (handlers.isInspectorOpen?.()) {
        e.preventDefault();
        handlers.closeInspector?.();
        return;
      }
      return;
    }

    // Accessible column reorder shortcut (Alt+ArrowLeft / Alt+ArrowRight on draggable header).
    if (e.altKey && !e.ctrlKey && !e.metaKey && (key === "ArrowLeft" || key === "ArrowRight")) {
      if (isEditableTarget(e.target)) return;
      if (handlers.isLightboxOpen?.() || handlers.isPaletteOpen?.() || handlers.isModalOpen?.()) return;
      const th = e.target?.closest?.("th[data-ov-col-drag]");
      if (th) {
        const colId = String(th.getAttribute?.("data-ov-col-drag") || th.dataset?.ovColDrag || "").trim();
        if (colId) {
          e.preventDefault();
          handlers.onReorderColumn?.({ colId, delta: key === "ArrowLeft" ? -1 : 1 });
          return;
        }
      }
      return;
    }

    const gridCellTarget = e.target?.closest?.('td[role="gridcell"]');
    const onGridCellOrRow = Boolean(gridCellTarget) || Boolean(e.target?.matches?.("tr[data-ov-row]"));
    const moveRovingCell = (nextCell) => {
      if (!nextCell || typeof nextCell.setAttribute !== "function") return;
      const table = nextCell.closest?.('table[role="grid"]') || document;
      for (const prev of table.querySelectorAll?.('td[role="gridcell"][tabindex="0"]') || []) {
        prev.setAttribute("tabindex", "-1");
      }
      nextCell.setAttribute("tabindex", "0");
      if (typeof nextCell.focus === "function") nextCell.focus();
    };
    const rowCellsOf = (tr) => Array.from(tr?.querySelectorAll?.('td[role="gridcell"]') || []);
    const allGridRowsOf = (el) => {
      const table = el?.closest?.('table[role="grid"]');
      return table ? Array.from(table.querySelectorAll("tr[data-ov-row]")) : [];
    };

    if (mod && !e.shiftKey && !e.altKey && (key === "Home" || key === "End") && onGridCellOrRow && !isEditableTarget(e.target)) {
      if (handlers.isLightboxOpen?.() || handlers.isPaletteOpen?.() || handlers.isModalOpen?.()) return;
      const rows = allGridRowsOf(gridCellTarget || e.target);
      if (rows.length) {
        const targetRow = key === "Home" ? rows[0] : rows[rows.length - 1];
        const cells = rowCellsOf(targetRow);
        const dest = key === "Home" ? cells[0] : cells[cells.length - 1];
        if (dest) {
          e.preventDefault();
          moveRovingCell(dest);
          return;
        }
      }
    }

    // Bare shortcuts are strictly blocked by modifiers, editable targets, or blocking overlays.
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (isEditableTarget(e.target)) return;
    if (handlers.isLightboxOpen?.() || handlers.isPaletteOpen?.() || handlers.isModalOpen?.()) return;

    if (!e.shiftKey && key === "/") {
      e.preventDefault();
      handlers.focusSearch?.();
      return;
    }

    if (gridCellTarget && e.target === gridCellTarget) {
      const cells = rowCellsOf(gridCellTarget.closest("tr[data-ov-row]"));
      const colIdx = Math.max(0, cells.indexOf(gridCellTarget));
      if (key === "ArrowLeft" || key === "ArrowRight") {
        const next = cells[key === "ArrowLeft" ? colIdx - 1 : colIdx + 1];
        if (next) {
          e.preventDefault();
          moveRovingCell(next);
        } else {
          e.preventDefault();
        }
        return;
      }
      if (key === "Home" || key === "End") {
        const next = key === "Home" ? cells[0] : cells[cells.length - 1];
        if (next) {
          e.preventDefault();
          moveRovingCell(next);
        }
        return;
      }
      if (key === "PageDown" || key === "PageUp") {
        const rows = allGridRowsOf(gridCellTarget);
        const curRow = gridCellTarget.closest("tr[data-ov-row]");
        const curIdx = rows.indexOf(curRow);
        if (curIdx >= 0) {
          const step = key === "PageDown" ? 10 : -10;
          const destRow = rows[Math.max(0, Math.min(rows.length - 1, curIdx + step))];
          const destCells = rowCellsOf(destRow);
          const dest = destCells[Math.min(colIdx, Math.max(0, destCells.length - 1))];
          if (dest) {
            e.preventDefault();
            moveRovingCell(dest);
            return;
          }
        }
      }
      if (key === "ArrowDown" || key === "ArrowUp") {
        const rows = allGridRowsOf(gridCellTarget);
        const curRow = gridCellTarget.closest("tr[data-ov-row]");
        const curIdx = rows.indexOf(curRow);
        if (curIdx >= 0) {
          const destRow = rows[curIdx + (key === "ArrowDown" ? 1 : -1)];
          if (destRow) {
            const destCells = rowCellsOf(destRow);
            const dest = destCells[Math.min(colIdx, Math.max(0, destCells.length - 1))];
            if (dest) {
              e.preventDefault();
              moveRovingCell(dest);
              return;
            }
          }
        }
      }
      if ((key === " " || key === "Spacebar") && gridCellTarget.classList?.contains("is-chk")) {
        e.preventDefault();
        handlers.toggleFocusedSelection?.();
        return;
      }
      if (key === "Enter") {
        const inner = gridCellTarget.querySelector?.('button:not([disabled]), select:not([disabled]), input:not([disabled]), a[href]');
        if (inner && typeof inner.focus === "function") {
          e.preventDefault();
          inner.setAttribute?.("tabindex", "0");
          inner.focus();
          return;
        }
        e.preventDefault();
        handlers.inspectFocused?.();
        return;
      }
    }

    if (e.shiftKey && lower === "m") {
      e.preventDefault();
      handlers.toggleQuickRecord?.();
      return;
    }

    if (key === "\\") {
      e.preventDefault();
      handlers.toggleInspector?.();
      return;
    }

    if (key === "ArrowDown" || (key === "j" && !e.shiftKey)) {
      e.preventDefault();
      handlers.stepRow?.(1);
      return;
    }

    if (key === "ArrowUp" || (key === "k" && !e.shiftKey)) {
      e.preventDefault();
      handlers.stepRow?.(-1);
      return;
    }

    if (key === " " || key === "Spacebar") {
      if (isInteractiveControl(e.target)) return;
      if (!isFocusedOnRow(e.target)) return;
      e.preventDefault();
      handlers.toggleFocusedSelection?.();
      return;
    }

    if (key === "Enter") {
      if (isInteractiveControl(e.target)) return;
      if (!isFocusedOnRow(e.target)) return;
      e.preventDefault();
      handlers.inspectFocused?.();
      return;
    }

    if (!e.shiftKey && Object.prototype.hasOwnProperty.call(QUICK_VERDICTS, key)) {
      if (isInteractiveControl(e.target)) return;
      const inGridOrBody = isFocusedOnRow(e.target)
        || e.target === document
        || e.target === document.body
        || e.target === document.documentElement
        || Boolean(e.target?.closest?.("#ov-grid-scroll"));
      if (!inGridOrBody) return;
      e.preventDefault();
      handlers.setFocusedVerdict?.(QUICK_VERDICTS[key]);
    }
  };

  document.addEventListener("keydown", onKeyDown);

  let active = true;
  return function unbind() {
    if (!active) return;
    active = false;
    document.removeEventListener("keydown", onKeyDown);
  };
}
