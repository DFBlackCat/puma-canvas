const MAX_TYPED_FILE = 1024 * 1024;
const ROLES = ["expected", "decoded", "source", "mapping", "scope"];

function base64(bytes) {
  let binary = "";
  const array = new Uint8Array(bytes);
  for (let i = 0; i < array.length; i += 0x4000) {
    binary += String.fromCharCode(...array.subarray(i, i + 0x4000));
  }
  return btoa(binary);
}

function downloadFile(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.download = filename;
  a.href = url;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 30_000);
}

function fileRowHtml(id, label, accept) {
  return `<div class="puma-file-row">
    <div class="puma-file-row-head">
      <label class="puma-label" for="${id}">${label}</label>
      <span class="puma-file-meta" data-file-meta="${id}">No file selected</span>
    </div>
    <input id="${id}" class="puma-file-input" type="file" accept="${accept}">
  </div>`;
}

function formatFileSize(bytes) {
  const n = Number(bytes || 0);
  if (n < 1024) return `${n} B`;
  return `${(n / 1024).toFixed(1)} KiB`;
}

function epistemicForVerifyStatus(status) {
  const key = String(status || "").toLowerCase();
  if (key.includes("match") && !key.includes("mismatch") && !key.includes("un")) return "verified_observed";
  if (key.includes("mismatch") || key.includes("diff") || key.includes("conflict")) return "discrepancy";
  if (key.includes("missing") || key.includes("fail") || key.includes("error")) return "failed";
  if (key.includes("unexpected") || key.includes("extra")) return "partial";
  if (key.includes("not_assessed") || key.includes("inconclusive") || key.includes("unresolved")) return "inconclusive";
  return "unreviewed";
}

export function openVerifyWorkspace({ $, api }) {
  const dialog = $("#aux-dialog");
  const body = $("#aux-dialog-body");
  dialog.classList.add("puma-dialog");
  dialog.classList.remove("ic-dialog-wide-bp", "ic-dialog-wide-exec", "ic-dialog-wide-runs");
  body.dataset.runInspector = "";
  $("#aux-dialog-title").textContent = "Verify and compare";
  body.innerHTML = `
    <section id="typed-verification-view" class="puma-verify-view" aria-label="Typed record comparison">
      <div class="puma-banner">
        <span>Compare explicit expectations with decoder rows for one test specimen. Use typed JSON or an explicit CSV/TSV/JSON mapping. A Canvas run or .pumax is not automatically treated as ground truth.</span>
      </div>
      <div class="puma-verify-card">
        <h3>1. Select comparison inputs</h3>
        <div class="puma-verify-grid">
          ${fileRowHtml("typed-expected", "Expected records", ".json,application/json")}
          ${fileRowHtml("typed-scope", "Comparison scope", ".json,application/json")}
        </div>
        <div class="puma-field">
          <label class="puma-label" for="typed-source-mode">Decoder input type</label>
          <select id="typed-source-mode" class="puma-select">
            <option value="typed">Canvas typed JSON</option>
            <option value="mapped">Mapped CSV, TSV or JSON</option>
          </select>
        </div>
        <div id="typed-direct">
          ${fileRowHtml("typed-decoded", "Decoder report rows", ".json,application/json")}
        </div>
        <div id="typed-mapped" class="puma-verify-view" hidden>
          <div class="puma-verify-grid">
            ${fileRowHtml("typed-source", "Original report CSV, TSV or JSON", ".csv,.tsv,.json,text/csv,text/tab-separated-values,application/json")}
            ${fileRowHtml("typed-mapping", "Explicit mapping JSON", ".json,application/json")}
          </div>
          <p class="ic-muted">A mapping names exact CSV/TSV headers or JSON object members, types and a shared ID. JSON inputs must be a top-level array of records. Header preview works on CSV/TSV only. No vendor mapping is inferred.</p>
          <div class="puma-verify-actions">
            <button id="typed-preview-mapping" type="button" class="puma-btn-secondary" disabled>Preview current headers and mapping</button>
          </div>
          <div id="typed-mapping-preview" class="puma-verify-results" aria-live="polite"></div>
        </div>
        <p class="ic-muted">Files up to 1 MiB; mapping up to 128 KiB. Read only, on this computer. No phone or PUMA action runs.</p>
        <div class="puma-verify-actions">
          <button type="button" id="typed-compare" class="puma-btn-primary" disabled>Compare selected files</button>
        </div>
      </div>
      <details><summary>Typed JSON format</summary><p>The expectation and decoder files declare the same experiment and specimen,
      with schemas <code>canvas.verification.expected/1</code> and <code>canvas.verification.decoded/1</code>.
      Both files and the comparison scope declare the same supplied <code>identity_namespace</code>. Each record needs its ID, kind, shared source identity, explicit UTC timestamp and fields to check.
      The scope sets compared kinds, clock offset and tolerance in milliseconds. Repeated identities need independent occurrence keys and a declared basis.
      If you previously converted a report with a build that did not record mapping coverage, select the original report and mapping again. Plain typed files do not say whether omitted fields were excluded by a mapping. Vendor formats are not accepted directly here.</p></details>
      <div id="typed-results" class="puma-verify-results" aria-live="polite"></div>
      <details id="typed-version-compare"><summary>Compare earlier and later typed reports</summary>
        <div class="puma-verify-view">
          <p class="ic-muted">Reuse the same expected records and scope above. Supply two typed JSON reports and distinguish their versions by name. This does not run the tools or verify their versions.</p>
          <div class="puma-verify-grid">
            ${fileRowHtml("compare-previous", "Earlier typed report", ".json,application/json")}
            ${fileRowHtml("compare-current", "Later typed report", ".json,application/json")}
            <div class="puma-field"><label class="puma-label" for="previous-version">Earlier version label</label><input id="previous-version" class="puma-input" type="text" maxlength="100"></div>
            <div class="puma-field"><label class="puma-label" for="current-version">Later version label</label><input id="current-version" class="puma-input" type="text" maxlength="100"></div>
          </div>
          <div class="puma-verify-actions">
            <button type="button" class="puma-btn-secondary" id="compare-versions-button">Compare these versions</button>
          </div>
          <div id="compare-versions-results" class="puma-verify-results" aria-live="polite"></div>
        </div>
      </details>
    </section>`;
  const view = $("#typed-verification-view");
  const fields = Object.fromEntries(ROLES.map(key => [key, $(`#typed-${key}`, view)]));
  const sourceType = $("#typed-source-mode", view);
  const activeKeys = () => sourceType.value === "typed" ? ["expected", "decoded", "scope"]
                                                       : ["expected", "source", "mapping", "scope"];
  const button = $("#typed-compare", view);
  const results = $("#typed-results", view);
  const preview = $("#typed-mapping-preview", view);
  const previewButton = $("#typed-preview-mapping", view);
  let generation = 0;
  let previewGeneration = 0;
  const updateFileMeta = (input) => {
    if (!input?.id) return;
    const meta = view.querySelector(`[data-file-meta="${input.id}"]`);
    if (!meta) return;
    const f = input.files?.[0];
    if (f) {
      meta.textContent = `${f.name} (${formatFileSize(f.size)})`;
      meta.classList.add("is-selected");
    } else {
      meta.textContent = "No file selected";
      meta.classList.remove("is-selected");
    }
  };
  const reset = () => {
    ++generation;
    ++previewGeneration;
    for (const input of Object.values(fields)) updateFileMeta(input);
    results.replaceChildren();
    preview.replaceChildren();
    previewButton.disabled = !(/\.(csv|tsv)$/i.test(fields.source.files[0]?.name || "") && fields.mapping.files[0]);
    button.disabled = !activeKeys().every(key => fields[key].files[0]);
  };
  for (const input of Object.values(fields)) input.onchange = reset;
  sourceType.onchange = () => {
    const typed = sourceType.value === "typed";
    $("#typed-direct", view).hidden = !typed;
    $("#typed-mapped", view).hidden = typed;
    reset();
  };
  const add = (parent, tag, text, cls = "") => {
    const child = document.createElement(tag);
    if (cls) child.className = cls;
    child.textContent = String(text);
    parent.append(child);
    return child;
  };
  const addBadge = (parent, text, epistemic) => {
    const badge = add(parent, "span", text, "puma-ep-badge");
    badge.dataset.epistemic = epistemic;
    return badge;
  };
  previewButton.onclick = async () => {
    const current = ++previewGeneration;
    const fresh = () => dialog.open && view.isConnected && current === previewGeneration;
    const source = fields.source.files[0];
    const recipe = fields.mapping.files[0];
    preview.replaceChildren();
    if (!source || !recipe || source.size > MAX_TYPED_FILE || recipe.size > 128*1024 ||
        !/\.(csv|tsv)$/i.test(source.name) || !/\.json$/i.test(recipe.name)) {
      add(preview, "p", "Choose a CSV/TSV and mapping JSON in the indicated size limits.");
      return;
    }
    previewButton.disabled = true;
    try {
      const payload = {source: base64(await source.arrayBuffer()), mapping: base64(await recipe.arrayBuffer()),
                       source_format: source.name.split(".").at(-1).toLowerCase()};
      if (!fresh()) return;
      const data = await api("verification/preview-mapping", payload);
      if (!fresh()) return;
      add(preview, "p", `Headers only: ${source.name}. Record values have not been checked.`, "ic-muted");
      add(preview, "p", `Current mapping SHA-256: ${data.mapping_sha256}`, "puma-mono");
      add(preview, "p", `Current source SHA-256: ${data.source_sha256}`, "puma-mono");
      const list = add(preview, "ul", "");
      for (const row of [...data.identity_and_time_columns, ...data.mapped_content])
        add(list, "li", `${row.column} → ${row.role} (${row.type})`);
      if (data.unmapped_source_columns.length)
        add(preview, "p", `Source columns not selected: ${data.unmapped_source_columns.join(", ")}`, "ic-muted");
    } catch (error) {
      if (fresh()) add(preview, "p", "Mapping preview refused. " + error.message, "puma-banner is-bad");
    } finally {
      if (fresh()) previewButton.disabled = false;
    }
  };
  button.onclick = async () => {
    const current = ++generation;
    const fresh = () => dialog.open && view.isConnected && current === generation;
    const keys = activeKeys();
    const files = Object.fromEntries(keys.map(key => [key, fields[key].files[0]]));
    results.replaceChildren();
    if (keys.some(key => !files[key] || files[key].size > (key === "mapping" ? 128 * 1024 : MAX_TYPED_FILE)
      || !(key === "source" ? /\.(csv|tsv|json)$/i : /\.json$/i).test(files[key].name))) {
      add(results, "p", "Choose all required files in the indicated format and size limits.");
      return;
    }
    button.disabled = true;
    add(results, "p", "Comparing the explicitly selected records…");
    try {
      const input = Object.fromEntries(await Promise.all(keys.map(async key => [key, base64(await files[key].arrayBuffer())])));
      if (files.source) input.source_format = files.source.name.split(".").at(-1).toLowerCase();
      if (!fresh()) return;
      const out = await api("verification/compare-typed", input);
      if (!fresh()) return;
      results.replaceChildren();
      const card = add(results, "div", "", "puma-verify-card");
      add(card, "div", "Comparison complete. Review required.", "puma-banner is-warn");
      add(card, "p", `Experiment: ${out.experiment} · Specimen: ${out.specimen}`);
      add(card, "p", `Using supplied IDs: ${out.scope.supplied_identity_namespace}. Kinds: ${out.scope.kinds.join(", ")} · Tol. ${out.scope.tolerance_ms} ms · Clock correction: ${out.scope.clock_offset_ms} ms`, "ic-muted");
      const d = out.denominator;
      add(card, "p", `Source rows: ${d.expected_source_rows} expected / ${d.decoded_source_rows} decoded · ${d.paired_rows} pairs, ${d.all_expected_fields_assessed_pairs} with all expected fields assessed, ${d.expected_fields_not_assessed} expected fields not assessed · ${d.unresolved_groups} unresolved groups holding ${d.unresolved_expected_rows} expected / ${d.unresolved_decoded_rows} decoded rows.`);
      if (out.mapped_ingress) {
        const ingress = add(card, "details", "");
        add(ingress, "summary", "Original report and mapping identifiers");
        add(ingress, "p", `Original ${out.mapped_ingress.source_format.toUpperCase()} SHA-256: ${out.mapped_ingress.source_sha256}`, "puma-mono");
        add(ingress, "p", `Mapping SHA-256: ${out.mapped_ingress.mapping_sha256}. The full report includes ${out.mapped_ingress.source_rows.length} original row locations.`, "puma-mono");
      }
      const counts = add(card, "ul", "", "puma-verify-summary-list");
      for (const [status, count] of Object.entries(out.summary)) {
        const li = add(counts, "li", "");
        addBadge(li, `${status.replaceAll("_", " ")}: ${count}`, epistemicForVerifyStatus(status));
      }
      const detail = add(card, "details", "");
      add(detail, "summary", `Review results (${out.results.length} of ${out.total_result_rows} shown here)`);
      const list = add(detail, "ul", "");
      for (const row of out.results) {
        const item = add(list, "li", "");
        addBadge(item, row.status.replaceAll("_", " "), epistemicForVerifyStatus(row.status));
        add(item, "span", ` ${row.kind} · ${row.identity}`);
        add(item, "p", `Expected IDs: ${row.expected_ids.join(", ") || "None"} · Decoded IDs: ${row.decoded_ids.join(", ") || "None"}`, "ic-muted");
        if (row.occurrence) add(item, "p", `Independent occurrence (as supplied): ${row.occurrence}`);
        if (row.timing) add(item, "p", `Time: ${row.timing.expected_utc} expected; ${row.timing.reported_utc} reported; residual ${row.timing.delta_after_correction_ms} ms after correction.`, "puma-num");
        if (row.content) {
          add(item, "p", row.content.assessed ? `Fields checked: ${row.content.checked_fields.join(", ")}.` : "Content not assessed.");
          if (row.content.not_assessed_fields.length)
            add(item, "p", `Not assessed (not selected in mapping): ${row.content.not_assessed_fields.join(", ")}.`);
        }
        if (row.differences.length) add(item, "pre", JSON.stringify(row.differences, null, 2), "puma-verify-pre");
      }
      for (const note of out.limitations) add(card, "p", note, "ic-muted");
      const actions = add(card, "div", "", "puma-verify-actions");
      const download = add(actions, "button", "Download standalone HTML report", "puma-btn-secondary");
      download.type = "button";
      const excel = add(actions, "button", "Download Excel comparison", "puma-btn-secondary");
      excel.type = "button";
      excel.onclick = async () => {
        if (!fresh()) return;
        excel.disabled = true;
        const notice = add(card, "p", "Preparing Excel…", "ic-muted");
        try {
          const cfg = await api("bootstrap");
          if (!fresh()) return;
          const response = await fetch("/api/verification/compare-typed?format=xlsx", {
            method: "POST", headers: { "Content-Type": "application/json", "X-PUMA-Token": cfg.token || "" },
            body: JSON.stringify(input),
          });
          if (!response.ok) throw new Error((await response.json()).error || "Excel export refused.");
          const bytes = await response.blob();
          if (!fresh()) return;
          downloadFile(bytes, "canvas-typed-comparison.xlsx");
          notice.className = "puma-banner is-good";
          notice.textContent = "Excel comparison downloaded.";
        } catch (error) {
          if (fresh()) {
            notice.className = "puma-banner is-bad";
            notice.textContent = "Excel export refused. " + error.message;
          }
        } finally {
          if (fresh()) excel.disabled = false;
        }
      };
      download.onclick = () => {
        if (!fresh()) return;
        downloadFile(new Blob([out.standalone_html], { type: "text/html; charset=utf-8" }),
                     "canvas-typed-comparison.html");
      };
    } catch (error) {
      if (fresh()) {
        results.replaceChildren();
        add(results, "p", "Comparison refused. " + error.message, "puma-banner is-bad");
      }
    } finally {
      if (fresh()) button.disabled = false;
    }
  };
  const versionFields = { expected: fields.expected, scope: fields.scope,
    previous: $("#compare-previous", view), current: $("#compare-current", view) };
  const versionLabels = { previous_label: $("#previous-version", view), current_label: $("#current-version", view) };
  const versionResults = $("#compare-versions-results", view);
  const versionButton = $("#compare-versions-button", view);
  let versionGeneration = 0;
  for (const input of Object.values({...versionFields, ...versionLabels})) {
    input.addEventListener("input", () => {
      updateFileMeta(input);
      ++versionGeneration;
      versionResults.replaceChildren();
      versionButton.disabled = false;
    });
    if (input.type === "file") {
      input.addEventListener("change", () => updateFileMeta(input));
    }
  }
  versionButton.onclick = async () => {
    const version = ++versionGeneration;
    const live = () => dialog.open && view.isConnected && version === versionGeneration;
    const files = Object.entries(versionFields).map(([key, input]) => [key, input.files[0]]);
    const labels = Object.fromEntries(Object.entries(versionLabels).map(([key,input]) => [key,input.value.trim()]));
    versionResults.replaceChildren();
    if (files.some(([,file]) => !file || file.size > MAX_TYPED_FILE || !/\.json$/i.test(file.name)) ||
        !labels.previous_label || !labels.current_label || labels.previous_label === labels.current_label) {
      add(versionResults, "p", "Choose four exact typed JSON files and two distinct version labels.");
      return;
    }
    versionButton.disabled = true;
    add(versionResults, "p", "Comparing both reports against the same expected records…");
    try {
      const payload = Object.fromEntries(await Promise.all(files.map(async ([key,file]) => [key,base64(await file.arrayBuffer())])));
      if (!live()) return;
      const result = await api("verification/compare-versions", {...payload, ...labels});
      if (!live()) return;
      versionResults.replaceChildren();
      const vCard = add(versionResults, "div", "", "puma-verify-card");
      add(vCard, "div", "Version comparison ready", "puma-banner is-good");
      add(vCard, "p", result.previous.supplied_label + " → " + result.current.supplied_label);
      const vList = add(vCard, "ul", "", "puma-verify-summary-list");
      for (const [status, count] of Object.entries(result.summary)) {
        const li = add(vList, "li", "");
        addBadge(li, status.replaceAll("_", " ") + ": " + count, epistemicForVerifyStatus(status));
      }
      add(vCard, "p", `Unexpected output rows: ${result.previous.unexpected_report_rows} earlier / ${result.current.unexpected_report_rows} later; not paired across versions.`, "ic-muted");
      for (const limit of result.limitations) add(vCard, "p", limit, "ic-muted");
      const vActions = add(vCard, "div", "", "puma-verify-actions");
      const save = add(vActions, "button", "Download version comparison JSON", "puma-btn-secondary");
      save.type = "button";
      save.onclick = () => {
        if (live()) downloadFile(new Blob([JSON.stringify(result, null, 2)], {type:"application/json"}), "canvas-version-comparison.json");
      };
    } catch (error) {
      if (live()) {
        versionResults.replaceChildren();
        add(versionResults, "p", "Version comparison refused. " + error.message, "puma-banner is-bad");
      }
    } finally {
      if (live()) versionButton.disabled = false;
    }
  };
  if (!dialog.open) dialog.showModal();
  fields.expected.focus();
}
