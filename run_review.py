"""Offline, static execution review generated only from the frozen export context."""
from __future__ import annotations

from collections import defaultdict
from html import escape
from urllib.parse import quote
from puma_canvas import timezones as canvas_tz

_STYLES = """
:root{color-scheme:light dark;--ink:#132234;--sub:#45586b;--bg:#fff;--panel:#f2f6fa;--line:#ccd7e2;
--blue:#164f96;--caution:#834209;--caution-bg:#fff1d6;--bad:#9d2432;--bad-bg:#ffeaec}
@media(prefers-color-scheme:dark){:root{--ink:#edf3fb;--sub:#bbc9db;--bg:#101720;--panel:#192536;--line:#35475e;
--blue:#8ec1ff;--caution:#ffdb9f;--caution-bg:#392d19;--bad:#ffb9c1;--bad-bg:#41202b}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.45 system-ui,sans-serif}
main{max-width:1140px;margin:auto;padding:38px 5% 56px}h1,h2,p,ul{margin:0}h1{font-size:clamp(1.35rem,3vw,2rem);letter-spacing:-.03em}
h2{font-size:1.14rem;margin:28px 0 8px}p,li{margin:6px 0}a{color:var(--blue);text-underline-offset:3px}a:focus-visible,summary:focus-visible{outline:3px solid var(--blue)}
small,dt,.sub,footer{color:var(--sub);font-size:.85rem}code,.stamp{font:13px/1.45 ui-monospace,monospace}
.lane{display:flex;gap:8px 15px;align-items:center;justify-content:space-between;flex-wrap:wrap;margin-bottom:15px;border-top:4px solid var(--blue);padding-top:14px}
.strap,dt{letter-spacing:.06em;font-weight:700;text-transform:uppercase;font-size:.72rem}
.tag{font-weight:650;border-radius:5px;background:var(--caution-bg);color:var(--caution);padding:4px 9px}
.bad{color:var(--bad);background:var(--bad-bg)}.note{padding:13px 18px;border-left:3px solid var(--caution);margin:18px 0;background:var(--caution-bg);color:var(--caution)}
dl{display:grid;gap:12px;grid-template-columns:repeat(4,1fr);padding:14px;border-radius:7px;background:var(--panel)}dd{margin:4px 0 0;font-weight:600}
th{text-align:left;background:var(--panel);font-size:.8rem}td,th{padding:12px 10px;vertical-align:top;border-bottom:1px solid var(--line)}
table{width:100%;border-collapse:collapse;font-size:.89rem}td:first-child{width:17%}td:nth-child(2){width:29%}td:last-child{width:20%}td small{display:block;margin-top:5px}
summary{font-weight:600;color:var(--blue);cursor:pointer}details{padding:13px 0;border-bottom:1px solid var(--line)}
h1,h2,td,li,code,dd,p{overflow-wrap:anywhere}ul{padding-left:19px}footer{margin-top:24px;border-top:1px solid var(--line);padding-top:12px}
@media(max-width:720px){dl{grid-template-columns:1fr 1fr}main{padding:18px}table,tbody,tr,td{display:block}thead{position:absolute;clip-path:inset(50%);height:1px;overflow:hidden}tr{padding:14px 0;border-bottom:1px solid var(--line)}
td,td:first-child,td:nth-child(2),td:last-child{width:100%;border:0;padding:5px 0}td:before{display:block;content:attr(data-label);font-weight:700;color:var(--sub);font-size:.78rem;margin-bottom:2px}}
@media print{*{color:#111!important;background:white!important}main{padding:0}tr,details,dl{break-inside:avoid}details>*{display:block}}
"""


def _text(value, fallback="Not recorded"):
    return escape(str(value if value not in ("", None) else fallback), quote=True)


def _file_link(item):
    name = _text(item["filename"])
    # A reviewer can navigate to passive text and images only. Never turn an
    # arbitrary file name or a URL from the test into a link to executable content.
    path = str(item.get("archive_path") or "")
    if (item.get("status") == "verified" and path.startswith("artefacts/")
            and path.lower().endswith((".json", ".jsonl", ".txt", ".log", ".png", ".jpg", ".jpeg"))
            and not any(p in {"", ".", ".."} for p in path.split("/"))):
        return f'<a href="./{quote(path, safe="/")}">{name}</a>'
    return f"{name} ({_text(item['status'])})"


def _status(row):
    state = row.get("execution_outcome")
    kind = row.get("record_kind")
    if kind == "excluded":
        return "Outside selection"
    if kind == "unattempted":
        return "Not attempted"
    if row.get("outcome_status") == "outcome_unknown":
        return "Outcome unknown"
    if state == "runner_report_recorded":
        return "Runner returned"
    if state == "not_attempted" and row.get("outcome_status") == "pre_activity_not_started":
        return "Stopped before dispatch"
    if state == "failed":
        return "Failed"
    if row.get("outcome_status") in {"uncertain_outcome", "partial_completion"}:
        return "Outcome unknown"
    if state in {"pending", "running", "cancelled", "skipped"}:
        return state.capitalize()
    if row.get("is_synthetic_simulation"):
        return "Fixture response" if row.get("stage") else "Simulation"
    if state in {"passed", "inconclusive"}:
        return "Runner check passed" if state == "passed" else "Needs review"
    return "Not established"


def render(manifest: dict, tz_name: str = "UTC") -> bytes:
    """Build a portable report with no executable script or external resources."""
    canonical_tz = canvas_tz.normalize_timezone(tz_name, default="UTC")
    tz_label = "host UTC" if canonical_tz == "UTC" else canonical_tz
    run = manifest["execution"]
    syn = run["is_synthetic_simulation"]
    fixture = run.get("rehearsal_fixture")
    integ = manifest["evidence_integrity"]
    rows = manifest["activities"]
    plans = manifest["scenario_definition_snapshot"] or {}
    files = defaultdict(list)
    for item in integ["items"]:
        files[item["native_run_id"]].append(item)
    plan_nodes = plans.get("nodes", [])
    by_node = {n["id"]: n for n in plan_nodes if isinstance(n, dict) and isinstance(n.get("id"), str)} \
        if isinstance(plan_nodes, list) else {}
    origin = ("Offline rehearsal" if fixture else "Synthetic example") if syn else (
        "Physical run reported" if run.get("execution_channel") == "physical" else "Origin unknown"
    )
    limitation = (
        "Canvas ran a local fixture. No phone, browser or website was used. "
        "The results describe the fixture, not an observation of the phone."
        if fixture else
        "This is a synthetic example, not a record of activity on a phone."
        if syn else
        "A runner returning is not proof that the requested change occurred. "
        "A visible change alone does not establish storage, delivery, acquisition or decoding."
    )
    raw_started = str(run.get("started_at") or "")
    started = (
        raw_started.replace("T", " ", 1).removesuffix("+00:00")
        if canonical_tz == "UTC"
        else canvas_tz.format_timestamp(raw_started, canonical_tz)
    )
    state = str(run.get("state") or "unknown").replace("_", " ").capitalize()
    if manifest.get("interruption_review"):
        state = "Interrupted · review required"
    elif state == "Completed with review":
        state = "Review required"
    count = f'{integ["verified_count"]} / {integ["total_artefacts"]}'
    label = "Files matched at export"
    problems = integ.get("issues") or []
    first = '<!doctype html><html lang="en"><head><meta charset="utf-8">'
    policy = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
    out = [first, f'<meta http-equiv="Content-Security-Policy" content="{policy}">',
           '<meta name="viewport" content="width=device-width,initial-scale=1">',
           f'<title>{_text(run["scenario_name"])} · Run review</title><style>{_STYLES}</style></head><body><main>',
           f'<div class="lane"><span class="strap">PUMA Canvas &nbsp; / &nbsp; Run review</span><span class="tag">{origin}</span></div>',
           f'<h1>{_text(run["scenario_name"])}</h1>',
           f'<p class="sub">Revision {run["scenario_revision"]} · <code>{_text(run["id"])}</code></p>',
           f'<p class="note">{limitation}</p><dl>']
    for key, value in [("Run status", state), ("Timeline entries", len(rows)),
                       (label, count), (f"Started · {tz_label}", started)]:
        out.append(f"<div><dt>{_text(key)}</dt><dd>{_text(value)}</dd></div>")
    out.append('</dl>')
    syn_prov = run.get("synthetic_provenance") if isinstance(run.get("synthetic_provenance"), dict) else None
    if syn_prov and syn_prov.get("is_synthetic") is True:
        sp_bits = [
            f"generator={syn_prov.get('generator') or 'unknown'}",
            f"version={syn_prov.get('version')}" if syn_prov.get("version") else "",
            f"seed={syn_prov.get('seed')}" if syn_prov.get("seed") is not None else "",
            f"stage={syn_prov.get('provenance_stage') or 'generated'}",
            f"manifest_sha256={syn_prov.get('manifest_sha256')}" if syn_prov.get("manifest_sha256") else "",
        ]
        out.append(
            '<p class="note"><strong>SYNTHETIC PROVENANCE:</strong> '
            + _text(" | ".join(b for b in sp_bits if b))
            + " — distinctly synthetic; not organic or human-performed activity.</p>"
        )
    if problems or integ["status"] != "verified":
        out.append('<p class="tag bad">Incomplete record. Check the exceptions before using these files.</p>')
        out.append('<ul>' + ''.join(f'<li>{_text(p)}</li>' for p in problems) + '</ul>')
    if not run.get("ended_at") or run.get("state") in {"running", "cancelling", "cancelled", "paused"}:
        out.append('<p class="tag bad">This is not a finished run. Some actions may not have returned.</p>')
    if view := manifest.get("interruption_review"):
        out.append("<h2>Interruption review by phone</h2><p>" + _text(view["scope_note"]) + "</p>")
        out.append("<p>Interruption detected: " + _text(view["recovery_detected_at"])
                   + ". This is not a finish time or evidence of overlap.</p>")
        if view["plan_scope"] == "not_established":
            out.append("<p>Plan scope not established. The current draft was not substituted.</p>")
        elif view["plan_scope"] == "frozen_step_plan":
            out.append("<p>Saved step list. Dependency links are unavailable.</p>")
        if checkpoint := view.get("worker_queue"):
            rows = checkpoint["entries"]
            untouched = sum(r["state"] == "queued" for r in rows)
            transferable = sum(r["can_copy_to_new_unassigned_plan"] for r in rows)
            out.append(f"<p><strong>Host worker checkpoint:</strong> {untouched} action(s) never entered the worker. "
                       f"{transferable} could be copied to a separate unassigned draft. "
                       "This is not a handset observation or permission to resume.</p>")
        for group in view["groups"]:
            out.append("<h3>" + _text(" · ".join(x for x in [group["role_id"], group["actor_device_id"]] if x),
                                      "Executing phone not established") + "</h3><ul>")
            for r in group["entries"]:
                slot = f'Cycle {r["iteration"]} · repeat {r["repetition"]}'
                if r["last_repetition"] > r["repetition"]:
                    slot += f'–{r["last_repetition"]}'
                if r["attempt"] is not None:
                    slot += f' · attempt {r["attempt"]}'
                detail = [slot, "Recipient only: " + r["recipient_device_id"] if r["recipient_device_id"] else "",
                          r["reason"], "Host report: " + r["reported_at"] if r["reported_at"] else ""]
                out.append("<li><strong>" + _text(r["label"]) + " · " + _text(r["hold_label"] or r["status_label"])
                           + "</strong><br>" + _text(" · ".join(x for x in detail if x)) + "</li>")
            out.append("</ul>")
        if not view["groups"]:
            out.append("<p>No identifiable attempt or planned slot was preserved.</p>")
    out.extend(['<h2>What happened</h2><p class="sub">Listed in plan order. Times are from the host clock, not the handset. ',
                'Extract the full folder before opening linked files.</p>',
                f'<table><thead><tr><th>Step · { _text(tz_label) }</th><th>Intended activity</th>',
                '<th>Recorded response</th><th>Review and files</th></tr></thead><tbody>'])
    for row in rows:
        index = _text(row.get("sequence"))
        when = str(row.get("started_utc") or "")
        if canonical_tz != "UTC" and when:
            fmt_when = canvas_tz.format_timestamp(when, canonical_tz)
            clock = fmt_when[11:23] if len(fmt_when) >= 23 else fmt_when
        else:
            clock = when[11:23] if len(when) >= 19 else "No start time"
        status = _status(row)
        badge = "tag bad" if status in {"Failed", "Outcome unknown"} else "tag"
        display = ("No handset observation" if syn else
                   _text(row.get("practitioner_review")) + '<br>' + _text(row.get('independent_verification')))
        count_desc = " · ".join(f"{name} {row[k]}" for name,k in (
            ("Cycle","iteration"), ("Repeat","repetition"), ("Attempt","attempt")) if (row.get(k) or 0) > 1)
        aid = row.get("native_run_id")
        links = ' · '.join(_file_link(item) for item in files.get(aid, [])) or 'No linked files'
        assertions = (by_node.get(row["node_id"]) or {}).get("assertions")
        expected = assertions.get("expected") if isinstance(assertions, dict) and not (
            view and view["plan_scope"] == "not_established") else ""
        if not expected:
            expected = row.get("expected_end_state")
        out.append(f'<tr><td data-label="Step · {_text(tz_label)}"><strong>' + index + '</strong> <span class="stamp">' +
                   _text(clock) + '</span><small>' + _text(row.get("device")) + '</small>' +
                   (f'<small>{_text(count_desc)}</small>' if count_desc else '') + '</td>')
        out.append(f'<td data-label="Intended"><strong>{_text(row.get("activity"))}</strong>'
                   f'<p>{_text(row.get("intended_activity"), "No saved intention.")}</p>'
                   + (f'<small>Expected: {_text(expected)}</small>' if expected else '') + '</td>')
        out.append(f'<td data-label="Recorded"><span class="{badge}">{_text(status)}</span>'
                   f'<p>{_text(row.get("observation_or_error"), "No recorded response.")}</p></td>')
        out.append(f'<td data-label="Review and files">{display}<small>{links}</small></td></tr>')
    out.append('</tbody></table>')
    if not syn and manifest.get("phone_observations"):
        out.append("<h2>Phone observations</h2><p>Practitioner observations are separate from the runner report. Reference labels are not attached or independently checked files.</p>")
        states = {"seen":"Seen by practitioner","not_seen":"Not seen during check","unclear":"Could not tell","not_checked":"Not checked"}
        grouped = defaultdict(list)
        for check in manifest["phone_observations"]:
            grouped[check["receipt_id"]].append(check)
        for group in grouped.values():
            receipt = group[0]
            out.append(f'<h3>{_text(receipt["node_id"])} · cycle {_text(receipt["iteration"])} · repetition {_text(receipt["repetition"])} · attempt {_text(receipt["attempt"])}</h3>')
            for c in group:
                out.append(f'<p>{_text(c["role"])} · {_text(c["device_id"])}: <strong>{_text(states.get(c["outcome"]))}</strong></p>')
                if c["history_status"] == "unbound":
                    out.append("<p>Saved check no longer matches this attempt; not counted.</p>")
                for h in c["history"]:
                    out.append(f'<p>{_text(states.get(h["outcome"]))}: {_text(h["what"])} · {_text(h["observer"])} · Observed: {_text(h["observed_at"],"Time unknown")} · Recorded: {_text(h["recorded_at"])}' +
                               (f' · Source label: {_text(h["reference"])}' if h["reference"] else "") +
                               (f' · Correction: {_text(h["reason"])}' if h["corrects"] else "") + '</p>')
    markers = manifest.get("planned_test_markers") or {}
    if markers:
        out.append('<h2>Searchable test markers</h2><p>These values were planned. A match in this list is not proof that an action happened.</p><ul>')
        for entry in markers.get("entries", []):
            out.append(f'<li><code>{_text(entry["value"])}</code> · {_text(entry["node_id"])} · iteration {_text(entry["scenario_iteration"])} / repetition {_text(entry["action_repetition"])}</li>')
        out.append('</ul>')
    out.append('<h2>Record and limitations</h2>')
    out.append('<details><summary>Versions and identifiers</summary>')
    out.append(f'<p>Scenario <code>{_text(run["scenario_id"])}</code><br>Canvas at run: {_text(run.get("canvas_build"))}'
               f'<br>Canvas at export: {_text(manifest.get("export_build"))}<br>Plan fingerprint: '
               f'<code>{_text(run.get("fingerprint"))}</code></p>')
    for cfg in manifest["effective_configuration"]:
        version_kind = "Example app version" if syn else "Recorded app version"
        version = cfg.get("fixture_version") if syn else cfg.get("app_version")
        out.append(f'<p><strong>{_text(cfg.get("node_id"))}</strong> · {_text(cfg.get("app_name"))} · '
                   f'{version_kind}: {_text(version)}<br>Catalogue revision: '
                   f'<code>{_text(cfg.get("integration_revision"))}</code></p>')
    out.append('</details>')
    dev_epochs = run.get("device_epochs") if isinstance(run.get("device_epochs"), dict) else {}
    dev_snaps = run.get("device_snapshots") if isinstance(run.get("device_snapshots"), dict) else {}
    if dev_epochs or dev_snaps:
        out.append('<details><summary>Device epochs and environment snapshots</summary><ul>')
        for did in sorted(set(dev_epochs.keys()) | set(dev_snaps.keys())):
            ep = str(dev_epochs.get(did) or "")
            snap = dev_snaps.get(did) if isinstance(dev_snaps.get(did), dict) else {}
            bits = []
            if ep:
                bits.append(f"epoch=<code>{_text(ep)}</code>")
            if snap.get("alias"):
                bits.append(f"alias={_text(snap['alias'])}")
            if snap.get("model"):
                bits.append(f"model={_text(snap['model'])}")
            if snap.get("android_version"):
                bits.append(f"Android {_text(snap['android_version'])}")
            if snap.get("timezone"):
                bits.append(f"tz={_text(snap['timezone'])}")
            if isinstance(snap.get("clock_offset_ms"), (int, float)) and not isinstance(snap.get("clock_offset_ms"), bool):
                bits.append(f"offset={int(snap['clock_offset_ms'])}ms")
            if snap.get("captured_at"):
                bits.append(f"captured={_text(snap['captured_at'])}")
            out.append(f"<li><code>{_text(did)}</code>" + (" · " + " | ".join(bits) if bits else "") + "</li>")
        out.append('</ul></details>')
    out.append('<details><summary>File checks at export</summary><ul>')
    for item in integ["items"]:
        out.append(f'<li>{_file_link(item)} · {_text(item["status"])} · '
                   f'<code>{_text(item.get("actual_sha256"), "No digest")}</code></li>')
    out.append('</ul></details><p>A matching hash means that file matched its recorded digest at export. '
               'It does not establish completeness, authenticity, or the effect of an action.</p>')
    out.append('<p>Nothing in this record establishes what an acquisition or decoder recovered. '
               'Keep the original ZIP and store its SHA-256 separately.</p>')
    out.append('<footer><a href="./manifest.json">Manifest</a> · <a href="./activities.jsonl">Timeline JSONL</a> · '
               '<a href="./activities.csv">CSV</a> · <a href="./execution-report.xlsx">Workbook</a> · '
               '<a href="./SHA256SUMS.txt">File hashes</a></footer></main></body></html>')
    return ''.join(out).encode("utf-8")
