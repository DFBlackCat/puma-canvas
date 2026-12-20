/**
 * PUMA Canvas × OpenVAL Journal — Session & Alias Modal Builders (B3-Tree)
 * Pure ESM view helpers; zero side effects on import.
 */

const IP_PORT_RE = /^\d{1,3}(?:\.\d{1,3}){3}:\d+$/;

const DEFAULT_PURPOSE_OPTIONS = [
  { value: "actions_exploratory", label: "Actions", desc: "Exploratory actions capture" },
  { value: "ground_truth_validation", label: "Validation", desc: "Reference validation set" },
  { value: "rehearsal", label: "Rehearsal", desc: "Dry-run rehearsal session" },
  { value: "synthetic_demo", label: "Demo", desc: "Example demonstration data" },
];

function fallbackEsc(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function shortDeviceId(id) {
  const s = String(id || "").trim();
  if (!s) return "";
  return s.length > 10 ? `${s.slice(0, 6)}…${s.slice(-4)}` : s;
}

/**
 * Builds the HTML for the Start Recording Session dialog form.
 * Zero premature commitment: session name is optional so capture can begin immediately.
 */
export function buildStartSessionModalHtml({ esc, purposeOptions } = {}) {
  const e = typeof esc === "function" ? esc : fallbackEsc;
  const opts = Array.isArray(purposeOptions) && purposeOptions.length
    ? purposeOptions
    : DEFAULT_PURPOSE_OPTIONS;

  return `
    <form class="ov-modal-form" id="ov-start-session-form">
      <div class="ov-form-grid">
        <div class="ov-form-field is-full">
          <label for="ov-sn-name">Session name <span class="ov-muted-cell">(optional)</span></label>
          <input class="ov-input" id="ov-sn-name" name="name" type="text" maxlength="160" placeholder="e.g. Case 2026-041 bench run">
          <span class="ov-field-hint">Leave blank to start capturing straight away and name this session later.</span>
        </div>
        <div class="ov-form-field is-full">
          <label for="ov-sn-purpose">Session purpose</label>
          <select class="ov-select" id="ov-sn-purpose" name="dataset_purpose">
            ${opts.map((opt) => {
              const val = String(opt?.value ?? "");
              const label = String(opt?.label ?? val);
              const desc = opt?.desc ? ` — ${opt.desc}` : "";
              return `<option value="${e(val)}">${e(label + desc)}</option>`;
            }).join("")}
          </select>
        </div>
        <div class="ov-form-field is-full">
          <label for="ov-sn-notes">Notes <span class="ov-muted-cell">(optional)</span></label>
          <textarea class="ov-textarea" id="ov-sn-notes" name="environment_notes" maxlength="2000" rows="3" style="font-family:var(--ov-font-sans);font-size:12.5px;line-height:1.4;" placeholder="Bench setup, cable or Wi-Fi notes, network state, phone conditions…"></textarea>
        </div>
      </div>
      <div class="ov-modal-foot">
        <button type="button" class="ov-btn" data-ov-modal-close="1">Cancel</button>
        <button type="submit" class="ov-btn ov-btn-primary">Start recording session</button>
      </div>
    </form>
  `;
}

/**
 * Builds the HTML for the retroactive Session Binding dialog form.
 * Explains append-only revision behaviour in calm British English.
 */
export function buildBindSessionModalHtml({ esc, sessions = [], selectedIds = [] } = {}) {
  const e = typeof esc === "function" ? esc : fallbackEsc;
  const sessionList = Array.isArray(sessions) ? sessions : [];
  const ids = Array.isArray(selectedIds) ? selectedIds : Array.from(selectedIds || []);
  const count = ids.length;
  const noun = count === 1 ? "entry" : "entries";

  return `
    <form class="ov-modal-form" id="ov-bind-session-form">
      <div class="ov-amend-notice" role="note">
        <strong>${e(count)} ${noun} selected.</strong>
        Adding to a recording session saves a new version — the original captured entries remain untouched.
      </div>
      <div class="ov-form-grid">
        <div class="ov-form-field is-full">
          <label for="ov-bind-sess">Recording session</label>
          <select class="ov-select" id="ov-bind-sess" name="session_id">
            <option value="">(No session — standalone)</option>
            ${sessionList.map((sess) => {
              const sid = String(sess?.id ?? "");
              const name = String(sess?.name || sid || "Unnamed session");
              const live = String(sess?.status || "").toLowerCase() === "recording" ? " (recording)" : "";
              return `<option value="${e(sid)}">${e(name + live)}</option>`;
            }).join("")}
          </select>
        </div>
        <div class="ov-form-field is-full">
          <label for="ov-bind-reason">Reason <span class="ov-muted-cell">(optional)</span></label>
          <input class="ov-input" id="ov-bind-reason" name="reason" type="text" maxlength="400" placeholder="e.g. Added to this session after bench capture">
        </div>
      </div>
      <div class="ov-modal-foot">
        <button type="button" class="ov-btn" data-ov-modal-close="1">Cancel</button>
        <button type="submit" class="ov-btn ov-btn-primary">Add to recording session</button>
      </div>
    </form>
  `;
}

/**
 * Builds the HTML for the persistent Device Alias editor dialog form.
 */
export function buildEditAliasModalHtml({ esc, device = {} } = {}) {
  const e = typeof esc === "function" ? esc : fallbackEsc;
  const dev = device && typeof device === "object" ? device : {};
  const deviceId = String(dev.id || "");
  const model = String(dev.model || dev.device_model || "").trim();
  const serial = String(dev.serial || "").trim();
  const shortId = shortDeviceId(deviceId);
  const currentAlias = String(dev.alias || dev.label || "");

  const metaItems = [];
  if (model) metaItems.push(`<div class="ov-alias-meta-item"><span class="ov-alias-meta-key">Model</span><span class="ov-alias-meta-val">${e(model)}</span></div>`);
  if (serial) {
    const serialLabel = IP_PORT_RE.test(serial) ? "Endpoint" : "Serial";
    metaItems.push(`<div class="ov-alias-meta-item"><span class="ov-alias-meta-key">${serialLabel}</span><span class="ov-alias-meta-val ov-mono" style="font-family:var(--ov-font-mono);">${e(serial)}</span></div>`);
  }
  if (shortId) metaItems.push(`<div class="ov-alias-meta-item"><span class="ov-alias-meta-key">Phone ID</span><span class="ov-alias-meta-val ov-mono" style="font-family:var(--ov-font-mono);" title="${e(deviceId)}">${e(shortId)}</span></div>`);

  return `
    <form class="ov-modal-form" id="ov-edit-alias-form" data-device-id="${e(deviceId)}">
      ${metaItems.length ? `<div class="ov-alias-meta-box" aria-label="Phone details">${metaItems.join("")}</div>` : ""}
      <div class="ov-form-grid">
        <div class="ov-form-field is-full">
          <label for="ov-alias-input">Phone alias</label>
          <input class="ov-input" id="ov-alias-input" name="alias" type="text" maxlength="80" value="${e(currentAlias)}" aria-label="Phone alias" placeholder="e.g. Exhibit A — bench phone" required>
          <span class="ov-field-hint">Saved permanently to this phone across Canvas and Journal.</span>
        </div>
      </div>
      <div class="ov-modal-foot">
        <button type="button" class="ov-btn" data-ov-modal-close="1">Cancel</button>
        <button type="submit" class="ov-btn ov-btn-primary">Save alias</button>
      </div>
    </form>
  `;
}
