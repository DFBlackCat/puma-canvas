/* Read-only findings in Manage applications. No install or activation actions. */
window.PumaUpstreamUpdates = (() => {
  let callApi, poll, sequence = 0, filter = "All", installedApps = [];
  const element = (tag, label, className) => {
    const node = document.createElement(tag);
    if (label) node.textContent = label;
    if (className) node.className = className;
    return node;
  };
  const button = (label, handler) => {
    const node = element("button", label, "ic-btn-xs");
    node.type = "button";
    node.addEventListener("click", handler);
    return node;
  };

  function findingDetails(item) {
    const detail = element("details", "", "ic-int-row");
    const label = item.kinds.join(", ");
    detail.append(element("summary", label));
    detail.append(element("p", item.identity + (item.upstream_version ? " · Upstream " + item.upstream_version : ""), "ic-muted"));
      const actionLists = [["Added", item.added], ["Removed", item.removed], ["Contract changed", item.changed]];
      for (const [description, rows] of actionLists) {
        if (rows?.length) detail.append(element("p", description + ": " + rows.join(", ")));
      }
      for (const [description, rows] of [["Dependency added", item.dependency_added],
                                        ["Dependency removed", item.dependency_removed]]) {
        for (const row of rows || []) {
          detail.append(element("p", description + ": " + row[0] + " · " + row[1] + " · " + JSON.stringify(row[2])));
        }
      }
      if (item.uncertain_dependencies?.length) {
        detail.append(element("p", "Dependency review needed: " + item.uncertain_dependencies.join(", ")));
      }
      for (const affected of item.impact || []) {
        const references = affected.references.map((ref) => ref.action + " · " + (ref.pin || "binding unresolved"));
        detail.append(element("p", "Potential impact: " + affected.type + " " + affected.id +
          " revision " + affected.revision + " (" + references.join(", ") + ")"));
      }
      if (item.disposition) {
        detail.append(element("p", "Status: " + item.disposition.replaceAll("_", " "), "ic-muted"));
      } else {
        const actions = element("div", "", "ic-dialog-actions");
        for (const [label, disposition] of [["Acknowledge", "acknowledged"], ["Dismiss", "dismissed"],
                                            ["Keep local", "kept_local"]]) {
          if (disposition === "kept_local" && !item.alternatives?.some((option) => option.origin === "local bundle" || option.classification === "Custom")) continue;
          actions.append(button(label, () => void update("acknowledge", {key: item.key, disposition})));
        }
        detail.append(actions);
      }
    return detail;
  }

  function render(value) {
    const manage = document.getElementById("apps-manage-btn");
    if (manage) {
      manage.textContent = value.unread ? "Manage (" + value.unread + ")" : "Manage";
    }
    const panel = document.querySelector('[data-int-panel="upstream"]');
    if (!panel || panel.hidden) return;
    const controls = element("div", "", "ic-dialog-actions");
    const check = button("Check for updates", () => void update("check", {}));
    check.disabled = value.checking;
    controls.append(check);
    const automatic = element("input");
    automatic.type = "checkbox";
    automatic.checked = value.automatic;
    automatic.addEventListener("change", () => void update("settings", {automatic: automatic.checked}));
    const label = element("label", "", "ic-field-inline");
    label.append(automatic, document.createTextNode(" Check automatically after startup"));
    controls.append(label);
    const message = value.offline ? "Offline policy is active. No upstream connection will be made." :
      value.checking ? "Checking the upstream revision…" :
      value.error || (value.last_success ? "Last successful check: " + value.last_success :
                                          "Upstream has not been checked.");
    const status = element("p", message, "ic-muted");
    status.setAttribute("role", "status");
    panel.replaceChildren(controls, status);
    if (value.revision) panel.append(element("p", "Checked revision " + value.revision, "ic-muted"));
    if (value.unresolved_local?.length || value.unresolved_upstream?.length) {
      panel.append(element("p", "Some integration metadata could not be resolved. Review the affected sources before treating an entry as removed.", "ic-muted"));
      const coverage = element("details", "", "ic-int-row");
      coverage.append(element("summary", "Inspection coverage"));
      if (value.unresolved_upstream?.length) coverage.append(element("p", "Upstream: " + value.unresolved_upstream.join(", ")));
      if (value.unresolved_local?.length) coverage.append(element("p", "Installed: " + value.unresolved_local.join(", ")));
      panel.append(coverage);
    }
    const filters = element("div", "", "ic-dialog-actions");
    for (const name of ["All", "Native", "Custom"]) {
      const option = button(name, () => { filter = name; render(value); });
      option.setAttribute("aria-pressed", String(filter === name));
      filters.append(option);
    }
    panel.append(filters);
    const applications = value.applications.length ? value.applications : installedApps;
    for (const app of applications) {
      const options = app.options.filter((option) => filter === "All" || option.classification === filter);
      if (!options.length) continue;
      const card = element("details", "", "ic-int-row");
      card.dataset.upstreamApp = app.identity;
      const events = value.findings.filter((item) => item.identity === app.identity);
      const unread = events.filter((item) => !item.disposition).length;
      card.append(element("summary", app.label + (unread ? " (" + unread + ")" : "")));
      card.append(element("p", app.identity, "ic-muted"));
      for (const option of options) {
        const version = option.version ? " · " + option.version : "";
        card.append(element("p", option.classification + " · " + (option.installed ? "Installed" : "Available") + version));
        if (option.actions?.length) card.append(element("p", option.actions.join(", "), "ic-muted"));
      }
      for (const event of events) card.append(findingDetails(event));
      panel.append(card);
    }
    const applicationIds = new Set(applications.map((app) => app.identity));
    for (const event of value.findings.filter((item) => !applicationIds.has(item.identity))) {
      panel.append(findingDetails(event));
    }
  }

  async function update(action, data) {
    if (!callApi) return;
    const ticket = ++sequence;
    clearTimeout(poll);
    try {
      const value = await callApi(action ? "upstream-updates/" + action : "upstream-updates", data);
      if (ticket !== sequence) return;
      render(value);
      if (value.checking) poll = setTimeout(() => void update(), 1500);
    } catch (error) {
      const panel = document.querySelector('[data-int-panel="upstream"]:not([hidden])');
      if (ticket === sequence && panel) panel.append(element("p", error.message, "ic-muted"));
    }
  }

  return {
    bind(api, definitions) {
      callApi = api;
      const grouped = new Map();
      for (const item of Object.values(definitions || {})) {
        if (!item.package) continue;
        const identity = (item.platform || "android") + ":" + item.package;
        const app = grouped.get(identity) || {identity, label: item.name, options: []};
        app.options.push({classification: item.integration_class || "Custom", installed: true,
                          version: item.version, actions: (item.actions || []).map((action) => action.id)});
        grouped.set(identity, app);
      }
      installedApps = [...grouped.values()];
      void update();
    },
    refresh() { void update(); },
  };
})();
