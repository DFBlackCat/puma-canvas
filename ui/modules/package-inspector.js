// Passive integrity checker; no scenario, run or device mutation.
export function createPackageInspector({ $, esc }) {
  function receiptHtml(receipt) {
    const incomplete = receipt.status !== "consistent";
    return `<section class="ic-receipt" role="status" data-package-status="${esc(receipt.status)}">
      <strong>${incomplete ? "Some checks need a closer look." : "Package files match."}</strong>
      <p>${Number(receipt.listed_files)} files checked · ${Number(receipt.linked_artefacts)} linked files · ${Number(receipt.chains_checked)} event logs</p>
      <p>This checks the files inside the archive — it doesn't confirm what actually happened on a phone.</p>
      <label>ZIP SHA-256 <textarea aria-label="ZIP SHA-256" rows="2" readonly>${esc(receipt.package_sha256)}</textarea></label>
      <button class="ic-btn-xs" type="button" data-copy-digest>Copy SHA-256</button>
    </section>`;
  }

  function bindDigestCopy(root) {
    $("[data-copy-digest]", root).onclick = async (e) => {
      const button = e.currentTarget;
      const digest = $('textarea[aria-label="ZIP SHA-256"]', root);
      try {
        await navigator.clipboard.writeText(digest.value);
        button.textContent = "Copied";
      } catch {
        digest.select();
        button.textContent = "Selected · copy manually";
      }
    };
  }

  function openPackageCheck(token) {
    const dlg = $("#export-run-dialog");
    const body = $("#export-dialog-body");
    $("#export-dialog-title").textContent = "Check a saved package";
    $("#export-dialog-sub").textContent = "Read-only check on this PC";
    body.innerHTML = `
      <section id="package-source-controls">
      <p>Pick a Canvas run ZIP or a .pumax package. Nothing is extracted or added to your workspace.</p>
      <label class="ic-check-file">Package file (up to 24 MiB)
        <input id="package-file" type="file" accept=".zip,.pumax,application/zip">
      </label>
      <label class="ic-check-file">Original archive SHA-256 (optional, if saved separately)
        <input id="package-digest" type="text" maxlength="64" autocomplete="off" spellcheck="false">
      </label>
      <p class="ic-muted">No separate checksum? That's fine — Canvas will still check the archive is consistent inside, though it can't verify whether the file was altered after export or confirm what happened on a phone.</p>
      <button type="button" id="package-check-start" class="ic-pill ic-pill-run">Check package</button>
      <button type="button" id="package-list-attempts" class="ic-pill">Export a single run attempt</button>
      </section>
      <div id="package-result" aria-live="polite"></div>`;
    const result = $("#package-result");
    const controls = $("#package-source-controls");
    const button = $("#package-check-start");
    const input = $("#package-file");
    const hash = $("#package-digest");
    const list = $("#package-list-attempts");
    const setBusy = (busy) => { button.disabled = list.disabled = input.disabled = hash.disabled = busy; };
    for (const control of [input, hash]) control.oninput = () => result.replaceChildren();
    list.onclick = async () => {
      const file = input.files[0];
      const expected = hash.value.trim();
      result.replaceChildren();
      if (!file || !/\.zip$/i.test(file.name) || file.size > 24 * 1024 * 1024 ||
            !/^[a-f0-9]{64}$/i.test(expected)) {
        result.textContent = "Choose a Canvas run ZIP and enter the SHA-256 checksum saved separately when it was exported.";
        return;
      }
      const request = { method: "POST", body: file, headers: { "Content-Type": "application/zip",
        "X-PUMA-Token": token || "", "X-Canvas-SHA256": expected } };
      setBusy(true);
      try {
        const response = await fetch("/api/pumax/attempts", request);
        const data = await response.json();
        if (!dlg.open || !result.isConnected) return;
        if (!response.ok) throw new Error(data.error || "The saved run could not be checked.");
        if (!data.attempts.length) {
          result.textContent = "No direct attempt in this revision has an exact action and saved phone role.";
          return;
        }
        controls.hidden = true;
        result.innerHTML = `<section class="ic-attempt-inspector"><p>Source run <code>${esc(data.execution)}</code> · saved revision r${Number(data.revision)}
          · recorded origin: ${esc(data.origin)}</p>
          <details><summary>Source ZIP SHA-256 matches</summary><code>${esc(data.archive_sha256)}</code></details>
          <label class="ic-attempt-picker">Direct attempt <select id="package-attempt"><option value="">Select an attempt</option>
          ${data.attempts.map((item, index) => `<option value="${index}">${index+1}. ${esc(item.app)} · ${esc(item.action)}</option>`).join("")}
          </select></label>
          <dl id="package-attempt-components" class="ic-attempt-components" hidden></dl>
          <p class="ic-muted">Original ledger only. No screenshots or view trees. Digests do not establish phone activity.</p>
          <div class="ic-attempt-command">
            <button id="package-export-attempt" type="button" class="ic-pill" disabled>Download attempt .pumax</button>
            <button id="package-change-source" type="button" class="ic-pill">Choose another file</button>
          </div>
          <div id="package-attempt-result" role="status"></div>
          ${data.attempts.length < 2 ? "" : `<details><summary>Export several attempts from this run</summary>
            <p>Choose up to 24 attempts. Clock alignment was not checked. Each attempt keeps its own ledger order; there is no shared chronology.</p>
            <div>${data.attempts.map((item, index) => `<label class="ic-field-inline"><input type="checkbox" data-stream-index="${index}"><span>${index+1}. ${esc(item.app)} · ${esc(item.action)} · ${esc(item.role)}</span></label>`).join("")}</div>
            <button id="package-export-streams" type="button" class="ic-pill" disabled>Download selected attempts .pumax</button>
          </details>`}
          </section>`;
        const picker = $("#package-attempt", result);
        const download = $("#package-export-attempt", result);
        const status = $("#package-attempt-result", result);
        const components = $("#package-attempt-components", result);
        const change = $("#package-change-source", result);
        const multi = $("#package-export-streams", result);
        const checks = [...result.querySelectorAll("[data-stream-index]")];
        const selected = () => checks.filter(box => box.checked).map(box => box.dataset.streamIndex);
        const updateMulti = () => { if (multi) multi.disabled = selected().length < 2 || selected().length > 24; };
        for (const box of checks) box.onchange = () => { status.replaceChildren(); updateMulti(); };

        change.onclick = () => {
          result.replaceChildren();
          controls.hidden = false;
          input.value = hash.value = "";
          input.focus();
        };
        picker.onchange = () => {
          status.replaceChildren();
          const item = picker.value === "" ? null : data.attempts[Number(picker.value)];
          download.disabled = components.hidden = !item;
          components.innerHTML = item ? `<dt>Step</dt><dd>${esc(item.node)}</dd>
            <dt>Saved phone role</dt><dd>${esc(item.role)}</dd><dt>Attempt</dt><dd>${esc(item.attempt)}</dd>` : "";
        };
        picker.focus();
        const exportSelected = async (mode, selection) => {
          const many = mode === "streams";
          if (!result.contains(download)) return;
          status.replaceChildren();
          setBusy(true);
          picker.disabled = download.disabled = change.disabled = true;
          if (multi) multi.disabled = true;
          for (const box of checks) box.disabled = true;
          try {
            const exported = await fetch("/api/pumax/export-" + mode + "?selection=" + encodeURIComponent(selection), request);
            if (!exported.ok) throw new Error((await exported.json()).error || "Could not export this attempt.");
            const bytes = await exported.arrayBuffer();
            if (!dlg.open || !result.isConnected) return;
            const digest = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)),
              byte => byte.toString(16).padStart(2, "0")).join("");
            const objectUrl = URL.createObjectURL(new Blob([bytes], { type: "application/zip" }));
            const link = document.createElement("a");
            link.href = objectUrl;
            link.download = (many ? "run-streams-" : "attempt-") + digest.slice(0, 12) + ".pumax";
            if (dlg.open && result.isConnected) link.click();
            setTimeout(() => URL.revokeObjectURL(objectUrl), 30000);
            status.innerHTML = `<p>${many ? "Downloaded selected attempts with separate ledger order." : "Downloaded one attempt."}</p><label for="package-new-digest">New archive SHA-256</label>
              <div class="ic-attempt-command"><textarea id="package-new-digest" aria-label="ZIP SHA-256" rows="2" readonly>${esc(digest)}</textarea>
              <button class="ic-btn-xs" type="button" data-copy-digest>Copy SHA-256</button></div>`;
            bindDigestCopy(status);
          } catch (err) {
            status.textContent = "Export refused. " + err.message;
          } finally {
            setBusy(false);
            picker.disabled = change.disabled = false;
            download.disabled = picker.value === "";
            for (const box of checks) box.disabled = false;
            updateMulti();
          }
        };
        download.onclick = () => { if (picker.value !== "") return exportSelected("attempt", picker.value); };
        if (multi) multi.onclick = () => { if (!multi.disabled) return exportSelected("streams", selected().join(",")); };
      } catch (err) {
        result.textContent = "Could not list attempts. " + err.message;
      } finally {
        setBusy(false);
      }
    };
    button.onclick = async () => {
      const file = input.files[0];
      const expected = hash.value.trim();
      result.textContent = "";
      if (!file || file.size > 24 * 1024 * 1024) {
        result.textContent = "Select a complete Canvas archive no larger than 24 MiB.";
        return;
      }
      if (expected && !/^[a-fA-F0-9]{64}$/.test(expected)) {
        result.textContent = "Enter the 64 hexadecimal characters from the original SHA-256.";
        return;
      }
      setBusy(true);
      result.textContent = "Checking archive…";
      try {
        const isPumax = /\.pumax$/i.test(file.name);
        const resp = await fetch(isPumax ? "/api/pumax/check" : "/api/packages/check", { method: "POST", body: file,
          headers: { "Content-Type": "application/zip", "X-PUMA-Token": token || "",
            "X-Canvas-SHA256": expected } });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.error || "Cannot check this file.");
        if (isPumax) {
          const summary = data.valid ? (data.matches_archive_sha256 === true ? "Archive integrity checks passed." : "Internal consistency checks passed.") :
            (data.matches_archive_sha256 === false ? "Archive does not match the supplied SHA-256." : "Package checks failed.");
          const digest = data.matches_archive_sha256 === true ? "Archive matches the separately supplied SHA-256." :
            (data.matches_archive_sha256 === false ? "" : "No separate archive hash supplied.");
          const unavailable = data.source_provenance?.unavailable_fields?.length || 0;
          const selected = data.selected_source_claim;
          const scope = selected ? `<p>Package states: one direct attempt in saved revision r${Number(selected.scenario_revision)}.
            Step <code>${esc(selected.node_id)}</code> · phone role <code>${esc(selected.saved_phone_role)}</code> · attempt <code>${esc(selected.native_attempt_id)}</code></p>
            <p>Claimed source run <code>${esc(selected.execution_id)}</code><br>
            Source ZIP SHA-256 recorded in the package: <code>${esc(selected.source_archive_sha256 || "Not recorded")}</code></p>` : "";
          const parent = data.parent_source_claim;
          const runScope = parent ? `<p>Package states: ${data.attempts.length} selected attempts from saved revision r${Number(parent.scenario_revision)}.</p>
            <p>Claimed source run <code>${esc(parent.execution_id)}</code><br>Source ZIP SHA-256 recorded in the package: <code>${esc(parent.source_archive_sha256)}</code></p>
            <p>Each ledger preserves its own order. Clock alignment and a combined device chronology were not established.</p>
            <ul>${data.attempts.map(part => `<li>Step <code>${esc(part.node_id)}</code> · phone role <code>${esc(part.saved_phone_role)}</code> · attempt <code>${esc(part.native_attempt_id)}</code> · ${Number(part.entry_count)} rows</li>`).join("")}</ul>` : "";
          result.innerHTML = `<p><strong>${esc(summary)}</strong></p><p>${esc(digest)}</p>${scope}${runScope}
            ${data.internally_consistent ? `<p>${Number(data.entry_count)} ledger rows checked.${unavailable ? ` ${unavailable} version or clock fields not recorded.` : ""}</p>` : ""}
            ${(data.errors || []).map(error => `<p>${esc(error)}</p>`).join("")}
            <p class="ic-muted">Source details, authorship, versions, and clock values weren't independently verified. Passing these checks confirms file structure only — not that an action ran or was seen on a phone.</p>`;
          return;
        }
        result.innerHTML = `<p><strong>${esc(data.run_id)}</strong> · r${Number(data.revision)} · ${esc(data.origin)}</p>
          <p>${data.matches_supplied_digest ? "Matches the supplied SHA-256 checksum." : "No separate checksum supplied — internal consistency checked only."}</p>
          ${receiptHtml(data)}${data.gaps.map(gap => "<p>" + esc(gap) + "</p>").join("")}`;
        bindDigestCopy(result);
      } catch (err) {
        result.textContent = "Check failed. " + err.message;
      } finally {
        setBusy(false);
      }
    };
    dlg.classList.remove("ic-dialog-wide-exec", "ic-dialog-wide-runs");
    if (!dlg.open) dlg.showModal();
  }
  return { receiptHtml, bindDigestCopy, openPackageCheck };
}
