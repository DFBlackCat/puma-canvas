/** Move a modal without losing native focus containment or Escape handling. */
export function boundedOffset(x, y, rect, viewport, padding = 8) {
  const fit = (n, lower, upper) => lower > upper ? 0 : Math.min(upper, Math.max(lower, n));
  return { x: fit(x, padding - rect.left, viewport.width - padding - rect.right),
    y: fit(y, padding - rect.top, viewport.height - padding - rect.bottom) };
}

export function mountSettingsDock(dialog) {
  const header = dialog.querySelector(".ic-dialog-head");
  const title = header.querySelector("h2");
  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "ic-btn-xs ic-settings-move";
  toggle.textContent = "Move";
  toggle.setAttribute("aria-label", "Move settings dialog: drag or use arrow keys; Home recentres");
  header.insertBefore(toggle, header.lastElementChild);
  const oldFocus = document.activeElement;
  const controller = new AbortController();
  const {signal} = controller;
  let offset = {x: 0, y: 0};
  let drag = null;
  const set = (x, y) => {
    const rect = dialog.getBoundingClientRect();
    offset = boundedOffset(x, y, {
      left: rect.left - offset.x, right: rect.right - offset.x,
      top: rect.top - offset.y, bottom: rect.bottom - offset.y,
    }, {width: document.documentElement.clientWidth, height: document.documentElement.clientHeight});
    dialog.style.setProperty("--settings-dock-x", offset.x + "px");
    dialog.style.setProperty("--settings-dock-y", offset.y + "px");
  };
  dialog.classList.add("ic-settings-dock");
  title.tabIndex = -1;
  window.addEventListener("resize", () => set(offset.x, offset.y), {signal});
  toggle.addEventListener("pointerdown", e => {
    if (e.button !== 0 || drag) return;
    drag = {id: e.pointerId, x: e.clientX, y: e.clientY, offset};
    toggle.setPointerCapture(e.pointerId);
  }, {signal});
  toggle.addEventListener("pointermove", e => {
    if (drag?.id !== e.pointerId) return;
    set(drag.offset.x + e.clientX - drag.x, drag.offset.y + e.clientY - drag.y);
  }, {signal});
  toggle.addEventListener("lostpointercapture", () => { drag = null; }, {signal});
  toggle.addEventListener("keydown", e => {
    const distance = e.shiftKey ? 48 : 12;
    const vector = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]}[e.key];
    if (!vector && e.key !== "Home") return;
    e.preventDefault();
    if (e.key === "Home") set(0, 0);
    else set(offset.x + vector[0] * distance, offset.y + vector[1] * distance);
  }, {signal});
  const unmount = () => {
    controller.abort();
    toggle.remove();
    title.removeAttribute("tabindex");
    dialog.classList.remove("ic-settings-dock");
    dialog.style.removeProperty("--settings-dock-x");
    dialog.style.removeProperty("--settings-dock-y");
    if (document.activeElement === document.body && oldFocus?.isConnected) oldFocus.focus();
  };
  dialog.addEventListener("close", () => {
    // Ignore an asynchronous close event from a previous purpose on this shared modal.
    if (!dialog.open) unmount();
  }, {signal});
  return {unmount, focus: () => title.focus({preventScroll: true})};
}
