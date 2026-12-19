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

export function openVerifyWorkspace({ $, api }) {
  const dialog = $("#aux-dialog");
  const body = $("#aux-dialog-body");
  dialog.classList.remove("ic-dialog-wide-bp", "ic-dialog-wide-exec", "ic-dialog-wide-runs");
  body.dataset.runInspector = "";
  $("#aux-dialog-title").textContent = "Verify and compare";
  body.innerHTML = `
    <section id="typed-verification-view" aria-label="Typed record comparison">
      <p>Compare explicit expectations with decoder rows for one test specimen. Use typed JSON or an explicit CSV/TSV/JSON mapping. A Canvas run or .pumax is not automatically treated as ground truth.</p>
      <div class="ic-field"><label for="typed-expected">Expected records</label><input id="typed-expected" type="file" accept=".json,application/json"></div>
      <div class="ic-field"><label for="typed-source-mode">Decoder input type</label>
        <select id="typed-source-mode"><option value="typed">Canvas typed JSON</option>
          <option value="mapped">Mapped CSV, TSV or JSON</option></select></div>
      <div class="ic-field" id="typed-direct"><label for="typed-decoded">Decoder report rows</label><input id="typed-decoded" type="file" accept=".json,application/json"></div>
      <div id="typed-mapped" hidden>
        <div class="ic-field"><label for="typed-source">Original report CSV, TSV or JSON</label><input id="typed-source" type="file" accept=".csv,.tsv,.json,text/csv,text/tab-separated-values,application/json"></div>
        <div class="ic-field"><label for="typed-mapping">Explicit mapping JSON</label><input id="typed-mapping" type="file" accept=".json,application/json"></div>
        <p class="ic-muted">A mapping names exact CSV/TSV headers or JSON object members, types and a shared ID. JSON inputs must be a top-level array of records. Header preview works on CSV/TSV only. No vendor mapping is inferred.</p>
        <button id="typed-preview-mapping" type="button" class="ic-pill" disabled>Preview current headers and mapping</button>
        <div id="typed-mapping-preview" aria-live="polite"></div>
      </div>
      <div class="ic-field"><label for="typed-scope">Comparison scope</label><input id="typed-scope" type="file" accept=".json,application/json"></div>
      <p class="ic-muted">Files up to 1 MiB; mapping up to 128 KiB. Read only, on this computer. No phone or PUMA action runs.</p>
      <details><summary>Typed JSON format</summary><p>The expectation and decoder files declare the same experiment and specimen,
      with schemas <code>canvas.verification.expected/1</code> and <code>canvas.verification.decoded/1</code>.
      Both files and the comparison scope declare the same supplied <code>identity_namespace</code>. Each record needs its ID, kind, shared source identity, explicit UTC timestamp and fields to check.
      The scope sets compared kinds, clock offset and tolerance in milliseconds. Repeated identities need independent occurrence keys and a declared basis.
      If you previously converted a report with a build that did not record mapping coverage, select the original report and mapping again. Plain typed files do not say whether omitted fields were excluded by a mapping. Vendor formats are not accepted directly here.</p></details>
      <button type="button" id="typed-compare" class="ic-pill ic-pill-run" disabled>Compare selected files</button>
      <div id="typed-results" aria-live="polite"></div>
      <details id="typed-version-compare"><summary>Compare earlier and later typed reports</summary>
        <p>Reuse the same expected records and scope above. Supply two typed JSON reports and distinguish their versions by name. This does not run the tools or verify their versions.</p>
        <div class="ic-field"><label for="compare-previous">Earlier typed report</label><input type="file" id="compare-previous" accept=".json,application/json"></div>
        <div class="ic-field"><label for="compare-current">Later typed report</label><input type="file" id="compare-current" accept=".json,application/json"></div>
        <div class="ic-field"><label for="previous-version">Earlier version label</label><input type="text" id="previous-version" maxlength="100"></div>
        <div class="ic-field"><label for="current-version">Later version label</label><input type="text" id="current-version" maxlength="100"></div>
        <button type="button" class="ic-pill" id="compare-versions-button">Compare these versions</button>
        <div id="compare-versions-results" aria-live="polite"></div>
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
  const reset = () => {
    ++generation;
    ++previewGeneration;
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
  const add = (parent, tag, text) => {
    const child = document.createElement(tag);
    child.textContent = String(text);
    parent.append(child);
    return child;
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
      add(preview, "p", `Headers only: ${source.name}. Record values have not been checked.`);
      add(preview, "p", `Current mapping SHA-256: ${data.mapping_sha256}`);
      add(preview, "p", `Current source SHA-256: ${data.source_sha256}`);
      const list = add(preview, "ul", "");
      for (const row of [...data.identity_and_time_columns, ...data.mapped_content])
        add(list, "li", `${row.column} → ${row.role} (${row.type})`);
      if (data.unmapped_source_columns.length)
        add(preview, "p", `Source columns not selected: ${data.unmapped_source_columns.join(", ")}`);
    } catch (error) {
      if (fresh()) add(preview, "p", "Mapping preview refused. " + error.message);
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
      add(results, "h3", "Comparison complete. Review required.");
      add(results, "p", `Experiment: ${out.experiment} · Specimen: ${out.specimen}`);
      add(results, "p", `Using supplied IDs: ${out.scope.supplied_identity_namespace}. Kinds: ${out.scope.kinds.join(", ")} · Tol. ${out.scope.tolerance_ms} ms · Clock correction: ${out.scope.clock_offset_ms} ms`);
      const d = out.denominator;
      add(results, "p", `Source rows: ${d.expected_source_rows} expected / ${d.decoded_source_rows} decoded · ${d.paired_rows} pairs, ${d.all_expected_fields_assessed_pairs} with all expected fields assessed, ${d.expected_fields_not_assessed} expected fields not assessed · ${d.unresolved_groups} unresolved groups holding ${d.unresolved_expected_rows} expected / ${d.unresolved_decoded_rows} decoded rows.`);
      if (out.mapped_ingress) {
        const ingress = add(results, "details", "");
        add(ingress, "summary", "Original report and mapping identifiers");
        add(ingress, "p", `Original ${out.mapped_ingress.source_format.toUpperCase()} SHA-256: ${out.mapped_ingress.source_sha256}`);
        add(ingress, "p", `Mapping SHA-256: ${out.mapped_ingress.mapping_sha256}. The full report includes ${out.mapped_ingress.source_rows.length} original row locations.`);
      }
      const counts = add(results, "ul", "");
      for (const [status, count] of Object.entries(out.summary)) add(counts, "li", `${status.replaceAll("_", " ")}: ${count}`);
      const detail = add(results, "details", "");
      add(detail, "summary", `Review results (${out.results.length} of ${out.total_result_rows} shown here)`);
      const list = add(detail, "ul", "");
      for (const row of out.results) {
        const item = add(list, "li", `${row.status.replaceAll("_", " ")} · ${row.kind} · ${row.identity}`);
        add(item, "p", `Expected IDs: ${row.expected_ids.join(", ") || "None"} · Decoded IDs: ${row.decoded_ids.join(", ") || "None"}`);
        if (row.occurrence) add(item, "p", `Independent occurrence (as supplied): ${row.occurrence}`);
        if (row.timing) add(item, "p", `Time: ${row.timing.expected_utc} expected; ${row.timing.reported_utc} reported; residual ${row.timing.delta_after_correction_ms} ms after correction.`);
        if (row.content) {
          add(item, "p", row.content.assessed ? `Fields checked: ${row.content.checked_fields.join(", ")}.` : "Content not assessed.");
          if (row.content.not_assessed_fields.length)
            add(item, "p", `Not assessed (not selected in mapping): ${row.content.not_assessed_fields.join(", ")}.`);
        }
        if (row.differences.length) add(item, "pre", JSON.stringify(row.differences, null, 2));
      }
      for (const note of out.limitations) add(results, "p", note);
      const download = add(results, "button", "Download standalone HTML report");
      download.type = "button";
      download.className = "ic-pill";
      const excel = add(results, "button", "Download Excel comparison");
      excel.type = "button";
      excel.className = "ic-pill";
      excel.onclick = async () => {
        if (!fresh()) return;
        excel.disabled = true;
        const notice = add(results, "p", "Preparing Excel…");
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
          notice.textContent = "Excel comparison downloaded.";
        } catch (error) {
          if (fresh()) notice.textContent = "Excel export refused. " + error.message;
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
        add(results, "p", "Comparison refused. " + error.message);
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
      ++versionGeneration;
      versionResults.replaceChildren();
      versionButton.disabled = false;
    });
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
      add(versionResults, "h3", "Version comparison ready");
      add(versionResults, "p", result.previous.supplied_label + " → " + result.current.supplied_label);
      for (const [status, count] of Object.entries(result.summary))
        add(versionResults, "p", status.replaceAll("_", " ") + ": " + count);
      add(versionResults, "p", `Unexpected output rows: ${result.previous.unexpected_report_rows} earlier / ${result.current.unexpected_report_rows} later; not paired across versions.`);
      for (const limit of result.limitations) add(versionResults, "p", limit);
      const save = add(versionResults, "button", "Download version comparison JSON");
      save.type = "button";
      save.className = "ic-pill";
      save.onclick = () => {
        if (live()) downloadFile(new Blob([JSON.stringify(result, null, 2)], {type:"application/json"}), "canvas-version-comparison.json");
      };
    } catch (error) {
      if (live()) {
        versionResults.replaceChildren();
        add(versionResults, "p", "Version comparison refused. " + error.message);
      }
    } finally {
      if (live()) versionButton.disabled = false;
    }
  };
  if (!dialog.open) dialog.showModal();
  fields.expected.focus();
}
