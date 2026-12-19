// Trace presentation only. Planned inputs are not observations.
import { esc } from "./text.js";

export function formatRunDateHuman(iso) {
  if (!iso) return "Unknown date";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  const now = new Date();
  const sameDay = (a, b) => a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
  const yesterday = new Date(now);
  yesterday.setDate(now.getDate() - 1);
  const timeTxt = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
  if (sameDay(d, now)) return `Today, ${timeTxt}`;
  if (sameDay(d, yesterday)) return `Yesterday, ${timeTxt}`;
  const dateTxt = d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
  return `${dateTxt}, ${timeTxt}`;
}

export function formatRunDateFull(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
}

export function renderIntendedActivityCard(node, run) {
  const ia = node?.intended_activity;
  const card = document.createElement("div");
  card.className = "ic-insp-card ic-insp-intended-card";
  card.dataset.intendedAvailable = ia?.available ? "true" : "false";

  const lbl = document.createElement("div");
  lbl.className = "ic-insp-section-lbl";
  lbl.textContent = "Intended activity";
  card.append(lbl);

  if (ia?.available && ia.summary) {
    const main = document.createElement("div");
    main.className = "ic-insp-intended-main";
    main.textContent = ia.summary;
    card.append(main);

    const rev = ia.scenario_revision ?? run?.scenario_revision;
    const metaParts = [
      rev != null ? `Inherited from executed scenario revision r${rev}` : "Inherited from executed scenario revision",
      ia.blueprint_name ? `Blueprint: ${ia.blueprint_name}${ia.blueprint_revision != null ? ` (r${ia.blueprint_revision})` : ""}` : "",
      ia.account_display ? `Account: ${ia.account_display}` : "",
      ia.recipient ? `Recipient: ${ia.recipient}` : "",
    ].filter(Boolean);
    const metaEl = document.createElement("div");
    metaEl.className = "ic-insp-intended-meta";
    metaEl.textContent = metaParts.join(" · ");
    card.append(metaEl);

    if (Array.isArray(ia.parameter_resolutions) && ia.parameter_resolutions.length) {
      const resBox = document.createElement("div");
      resBox.className = "ic-insp-intended-resolutions";
      for (const pr of ia.parameter_resolutions) {
        const row = document.createElement("div");
        row.className = "ic-insp-intended-res-row";
        const kindTag = pr.source === "blueprint_parameter"
          ? "Blueprint parameter"
          : (pr.source === "magic_variable" ? "Magic variable" : "Resolved parameter");
        row.innerHTML =
          `<span class="ic-insp-intended-res-lbl">${esc(pr.label || pr.field)} (${esc(kindTag)}):</span> ` +
          `<span class="ic-muted">Planned</span> <code>${esc(pr.planned)}</code> ` +
          `<span class="ic-muted">→ Resolved</span> <code>${esc(pr.resolved)}</code>`;
        resBox.append(row);
      }
      card.append(resBox);
    }
  } else {
    const unavail = document.createElement("div");
    unavail.className = "ic-muted";
    unavail.style.fontSize = "12.5px";
    unavail.textContent = ia?.unavailable_reason || "Intended activity details are unavailable for this historical execution.";
    card.append(unavail);
  }
  return card;
}
