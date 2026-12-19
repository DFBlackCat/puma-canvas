"""Build secret-scrubbed Excel workbooks and JSON manifests from normalized PUMA Canvas records."""

import csv
import hashlib
import io
import json
import mimetypes
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import action_catalog
import evidence
import farm_domain
import run_review
import workbench as wb
from puma_canvas import timezones as canvas_tz

VERSION = re.compile(r"\d+(?:[.-][0-9A-Za-z]+){0,12}\Z")
CASE_ID = re.compile(r"(?:DDG|FILES|DIS|FF)-[A-Z0-9]{1,15}\Z")
STEP_ID = re.compile(r"step-\d{2}-([a-z0-9_]+)\Z")
SAFE_ACTION = re.compile(r"[a-z_][a-z0-9_]{0,60}\Z")
CASE_GUIDE = {
    "DDG-001": ("Browse and restore history", "Check exact fixture destinations and restored back history."),
    "DDG-002": ("Bookmark and download", "Check that the bookmark and file persist after restart."),
    "DDG-TABS": ("Switch tabs", "Check that the selected tab shows the expected URL."),
    "DDG-SEARCH": ("Search", "Check the synthetic query and the search results surface."),
    "FILES-001": ("Browse, rename and search files", "Check exact names and file persistence after restart."),
    "FILES-002": ("Copy and move files", "Check source and destination paths and matching file bytes."),
    "FILES-003": ("Sort, select and archive files", "Check exact selection, archive contents and extraction."),
    "FILES-004": ("Move to Bin and restore", "Check that the original path and file bytes are restored."),
}
REPORTED_OBSERVATIONS = {
    "The action returned false.", "The action returned. The expected result needs operator review.",
    "The selected return-value check matched.", "The selected return-value check did not match.",
    "The action raised an error.",
}
OUTCOME_LABELS = {"PASS": "Passed", "FAIL": "Failed", "BLOCKED": "Blocked", "SKIPPED": "Skipped",
                  "INCONCLUSIVE": "Needs review", "UNKNOWN": "Unreported", "RUNNING": "Started", "PENDING": "Pending"}
VERIF_LABELS = {
    "confirmed": "Confirmed", "contradicted": "Contradicted", "not_checked": "Not checked",
    "inconclusive": "Inconclusive", "not_applicable": "Not applicable",
}
GTL_STAGES = {"INTENDED", "ATTEMPTED", "OBSERVED", "VERIFIED", "FAILED", "Executing", "Executed"}


def _scrub_text(value: object) -> str:
    text = str(value or "")
    if re.search(r"(?i)(password|passcode|otp|secret|bearer|token)\s*[:=]", text):
        return "[REDACTED]"
    return text


def _version(value: str) -> str:
    return value if len(value) <= 75 and VERSION.fullmatch(value) else ""


def _safe_scope(run: dict, applications: dict) -> str:
    if run["app_id"] in applications:
        return applications[run["app_id"]]["name"]
    scope = evidence.APPS.get(run["app_id"])
    if scope:
        return scope[0]
    app_name = str(run.get("app_name") or "").strip()
    return app_name if app_name else "Other app"


def _step_review(case: dict, actions: dict, case_id: str) -> tuple[str, str, str]:
    key = case["id"]
    title, expected = wb.CASES.get(key, CASE_GUIDE.get(key, (case_id, "Expectation not recorded")))
    match = STEP_ID.fullmatch(key)
    if match:
        title = actions.get(match.group(1), case.get("action") or "Authored action")
        expected = case.get("expected") or "Review the action against its configured expectation."
    outcome = case["status"]
    observed = {
        "PASS": "Runner reported that its checkpoint passed.",
        "FAIL": "Runner reported a failed checkpoint. Inspect the local run for details.",
        "INCONCLUSIVE": "Operator review is required.",
    }.get(outcome, f"Runner outcome: {OUTCOME_LABELS[outcome].lower()}.")
    recorded = case.get("observation")
    if match and recorded in REPORTED_OBSERVATIONS:
        observed = recorded
    if case.get("expected_hash") and case.get("observed_hash"):
        observed = f"Downloaded SHA-256: {_comparison(case).lower()}."
    if case.get("capture") in {"Screenshot taken", "Screenshot failed"}:
        observed += " " + case["capture"] + "."
    return title, _scrub_text(expected), _scrub_text(observed)


def _case_id(value: str) -> str:
    return value if value in wb.CASES or CASE_ID.fullmatch(value) else "Other scenario"


def _comparison(row: dict) -> str:
    expected, observed = row.get("expected_hash", ""), row.get("observed_hash", "")
    if not (expected and observed):
        return "Single digest"
    return "Match" if expected == observed else "Mismatch"


EXCEL_EPOCH = datetime(1899, 12, 30, tzinfo=timezone.utc)


def _excel_serial(value: object, tz_name: str = "UTC") -> float | None:
    """Return the Excel serial for a real timestamp (converted to ``tz_name`` wall time), or None."""
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value or "").strip()
        if not text or ":" not in text:
            return None
        candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
        try:
            parsed = datetime.fromisoformat(candidate)
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    else:
        parsed = parsed.astimezone(timezone.utc)
    if tz_name and tz_name != "UTC":
        converted, _, _ = canvas_tz.convert_utc_datetime(parsed, tz_name)
        parsed = converted.replace(tzinfo=timezone.utc)
    delta = parsed - EXCEL_EPOCH
    return delta.days + delta.seconds / 86400 + delta.microseconds / 86_400_000_000


def _typed_sheet(spec: dict, tz_name: str = "UTC") -> dict:
    """Apply the declared workbook type contract before any writer sees the rows.

    Declared time columns only receive real timestamps; placeholders stay text.
    Declared number columns keep numeric values. Every other cell is user-facing
    text, so Unicode and numeric-looking identifiers remain textual.
    """
    columns = spec["columns"]
    dates = set(spec.get("dateColumns", ()))
    numbers = set(spec.get("numberColumns", ()))
    date_fields = spec.get("dateFields", ())
    rows, date_cells = [], []
    for row in spec["rows"]:
        by_name = dict(zip(columns, row))
        cells, flags = [], []
        for name, value in zip(columns, row):
            typed_date = name in dates or any(
                rule["column"] == name
                and by_name.get(rule["when"]["column"]) in rule["when"]["in"]
                for rule in date_fields
            )
            serial = _excel_serial(value, tz_name=tz_name) if typed_date else None
            flags.append(serial is not None)
            if value is None or value == "":
                cells.append(None)
            elif serial is not None:
                cells.append(serial)
            elif typed_date:
                cells.append(str(value))
            elif name in numbers:
                cells.append(value)
            else:
                cells.append(str(value))
        rows.append(cells)
        date_cells.append(flags)
    return {**spec, "rows": rows, "dateCells": date_cells, "dateColumns": sorted(dates),
            "numberColumns": sorted(numbers), "dateFields": list(date_fields)}


def sheets_for(runs: list[dict], tz_name: str = "UTC") -> list[dict]:
    """Build standard 5-sheet run export tables with key columns leftmost and strict privacy projection."""
    canonical_tz = canvas_tz.normalize_timezone(tz_name, default="UTC")
    started_col = "Started UTC" if canonical_tz == "UTC" else f"Started ({canonical_tz})"
    observed_col = "Observed UTC" if canonical_tz == "UTC" else f"Observed ({canonical_tz})"
    tz_note = "" if canonical_tz == "UTC" else f" · Times shown in {canonical_tz} (source Host clock UTC)."
    metadata, cases, timeline, checks, artifacts = [], [], [], [], []
    applications = action_catalog.definitions(wb.RESEARCH)
    for run in runs:
        run_ref = "R-" + run["id"][:10].upper()
        counts = run["counts"]
        app_name = _safe_scope(run, applications)
        other = run["cases"] - counts["PASS"] - counts["FAIL"]
        rev_label = VERIF_LABELS.get(run.get("observation_state", "not_checked"), "Not checked")
        obs_st = str(run.get("observation_state") or "not_checked").lower()
        status = (
            "Failed checks" if counts["FAIL"]
            else "Needs review" if other or not run["cases"]
            else "All checks confirmed" if obs_st == "confirmed"
            else "Returned (unconfirmed)"
        )
        version = _version(run["app_version"]) or "Version unrecorded"
        if _version(run["app_build"]):
            version += "\nBuild " + _version(run["app_build"])
        platform = "Android " + _version(run["android"]) if _version(run["android"]) else "Android version unrecorded"
        if _version(run["api"]):
            platform += " · API " + _version(run["api"])
        meta_obj = run.get("metadata") if isinstance(run.get("metadata"), dict) else {}
        is_syn_sim = bool(
            run.get("is_synthetic_simulation")
            or str(run.get("execution_channel") or "").lower() == "synthetic"
            or meta_obj.get("is_synthetic_simulation")
            or str(meta_obj.get("execution_channel") or "").lower() == "synthetic"
        )
        exec_label = f"Simulated ({status.lower()})" if is_syn_sim else status
        disp_ref = f"{run_ref} (Synthetic)" if is_syn_sim else run_ref
        metadata.append([app_name, exec_label, rev_label, run["started"], counts["PASS"],
                         counts["FAIL"], other, version, platform, disp_ref])
        actions = {action["id"]: action["label"] for action in applications.get(run["app_id"], {}).get("actions", [])}
        for case in run["case_rows"]:
            case_id = _case_id(case["id"])
            title, expected, observed = _step_review(case, actions, case_id)
            if is_syn_sim and not observed.startswith("[Synthetic simulation]"):
                observed = f"[Synthetic simulation] {observed}"
            source = "Event log · line " if case["source"].endswith(".jsonl") else "Result report · "
            source += case["source_ref"] if case["source_ref"].isdigit() else (case["id"] if STEP_ID.fullmatch(case["id"]) else case_id)
            ver_out = VERIF_LABELS.get((case.get("verification") or {}).get("verification_outcome", "not_checked"), "Not checked")
            cases.append([app_name, title, OUTCOME_LABELS[case["status"]], ver_out,
                          case["at"], observed, expected, source, disp_ref])
            if case.get("expected_hash") or case.get("observed_hash"):
                checks.append([disp_ref, "Scenario result", case_id, case["at"], case["expected_hash"],
                               case["observed_hash"], _comparison(case)])
        for event in run["events"]:
            action = event.get("action") or ""
            safe_action = bool(action and SAFE_ACTION.fullmatch(action))
            scenario = _case_id(event["case"]) if event["case"] else ""
            if event["kind"] != "GTL" or safe_action:
                timeline.append([
                    event["status"], event["at"], action if safe_action else "",
                    event["stage"] if event["stage"] in GTL_STAGES else "",
                    scenario, event["kind"], event.get("action_id", "") if safe_action else "",
                    event["line"], disp_ref,
                ])
            if event.get("expected_hash") or event.get("observed_hash"):
                checks.append([disp_ref, event["kind"], _case_id(event["case"]) if event["case"] else "",
                               event["at"], event["expected_hash"], event["observed_hash"], _comparison(event)])
        for number, artifact in enumerate(run["artifacts"], 1):
            artifacts.append([
                disp_ref,
                number,
                artifact["kind"],
                artifact["size"],
                artifact["sha256"],
                artifact.get("name") or "",
            ])
    return [
        {"name": "Run summary",
         "subtitle": f"{len(runs)} runs · {len(cases)} recorded results · Execution status is distinct from operator verification.{tz_note}",
         "columns": ["Application", "Execution", "Verification", started_col, "Passed", "Failed", "Other",
                     "App version / build", "Device OS", "Run"],
         "widths": [152, 140, 130, 198, 72, 68, 61, 220, 160, 128], "rows": metadata,
         "wrap": True, "rowHeight": 37, "colorColumn": "Execution",
         "dateColumns": [started_col], "numberColumns": ["Passed", "Failed", "Other"]},
        {"name": "Step review",
         "subtitle": f"Compare execution outcome, operator verification, recorded observation, and planned check.{tz_note}",
         "columns": ["Application", "Action", "Execution", "Verification", observed_col,
                     "Observed", "Expected", "Source reference", "Run"],
         "widths": [140, 187, 110, 115, 197, 305, 295, 200, 128], "rows": cases,
         "wrap": True, "rowHeight": 39, "colorColumn": "Execution",
         "dateColumns": [observed_col]},
        {"name": "Timeline",
         "subtitle": f"Normalized checkpoints and recognized PUMA actions. Line numbers refer to local sources.{tz_note}",
         "columns": ["Outcome", observed_col, "Action", "Stage", "Scenario", "Source type", "Action ID", "Line", "Run"],
         "widths": [120, 232, 220, 120, 170, 155, 100, 75, 131], "rows": timeline,
         "dateColumns": [observed_col], "numberColumns": ["Line"]},
        {"name": "Hash checks",
         "subtitle": f"Only a recorded expected and observed pair can be compared.{tz_note}",
         "columns": ["Run", "Observation", "Scenario", observed_col, "Expected SHA-256",
                     "Observed SHA-256", "Comparison"],
         "widths": [131, 155, 175, 232, 510, 510, 130], "rows": checks,
         "dateColumns": [observed_col]},
        {"name": "Evidence index", "subtitle": "SHA-256 of the indexed source files at import. File contents stay local.",
         "columns": ["Run", "File #", "Type", "Bytes", "Source SHA-256", "Filename"],
         "widths": [131, 92, 150, 110, 510, 260], "rows": artifacts,
         "numberColumns": ["File #", "Bytes"]},
    ]


def device_workbook_sheets(device_id: str, epoch_id: str = "", tz_name: str = "UTC") -> list[dict]:
    """Build 9-sheet Device Passport & History workbook (secrets excluded)."""
    canonical_tz = canvas_tz.normalize_timezone(tz_name, default="UTC")
    last_act_col = "Last activity UTC" if canonical_tz == "UTC" else f"Last activity ({canonical_tz})"
    ws = farm_domain.get_device_workspace(device_id, epoch_id=epoch_id)
    dev = ws["device"]
    sel_ep = next((e for e in ws["epochs"] if e["id"] == ws["selected_epoch_id"]), {})

    is_syn_dev = bool(
        dev.get("is_synthetic")
        or str(dev.get("device_origin") or "").strip().lower() == "synthetic"
        or dev.get("transport") == "Simulated fixture"
    )
    phys_virtual_lbl = (
        "Synthetic (Simulated fixture)"
        if is_syn_dev
        else ("Virtual (Emulator)" if dev.get("transport") == "Emulator" else (dev.get("form_factor") or "Physical"))
    )
    passport_rows = [
        ["Asset ID", dev["id"]],
        ["Asset tag", dev.get("asset_tag", "")],
        ["Device label", dev.get("alias", "")],
        ["Manufacturer", dev.get("manufacturer", "") or "Unknown"],
        ["Model", dev.get("model", "") or "Unknown"],
        ["Platform", dev.get("platform", "android")],
        ["Physical / virtual", phys_virtual_lbl],
        ["OS / Build / Security patch", f"{dev.get('android') or dev.get('os_version') or 'Unknown'} / {dev.get('android_build') or '—'} / {dev.get('security_patch') or '—'}"],
        ["Connection status", dev.get("state", "unknown")],
        ["Selected lifecycle epoch", f"Lifecycle {sel_ep.get('epoch_number', 1)}: {sel_ep.get('label', '')}"],
        ["Custodian / Bench location", f"{(dev.get('profile') or {}).get('custodian', '—')} / {(dev.get('profile') or {}).get('location', '—')}"],
        ["Purpose", (dev.get("profile") or {}).get("purpose", "—")],
        ["Primary account", dev.get("primary_account", "Unrecorded")],
        ["Readiness summary", ws["preflight"]["overall"]],
        [last_act_col, dev.get("last_activity_at", "")],
    ]
    config_rows = [
        [c["label"], c["observed_value"] or "Unknown", c["observed_at"] or "—",
         c["manual_value"] or "—", c["manual_updated_at"] or "—", c["conflict_state"]]
        for c in ws["config_fields"]
    ]
    account_rows = [
        [a["scope"], a["platform"], a["app_package"] or "Device-level", a["display_name"] or "—",
         a["login_identifier"] or "—", a["vault_reference"] or "None", a["status"],
         a["last_confirmed_at"] or "Not confirmed",
         "; ".join(c["exact_display_name"] for c in a.get("contacts", [])) or "—"]
        for a in ws["accounts"]
    ]
    app_rows = [
        [a["app_name"], a["package"], a["kind"] or "—", a["version_name"] or "Unknown",
         a["version_code"] or "—", a["supported_version"] or "Unsupported in PUMA",
         a["compatibility_state"], a["previous_version"] or "—", a["change_detected_at"] or "—",
         a["regression_state"]]
        for a in ws["apps"]
    ]
    acts = farm_domain.list_activities(device_id, epoch_id=ws["selected_epoch_id"], limit=200, offset=0)["items"]
    activity_rows = [
        [ev["occurred_at"], ev["occurred_tz_offset"], ev["recorded_at"], ev["source"], ev["actor"],
         ev["activity_label"], ev["app_package"] or "Device", _scrub_text(ev["summary"]),
         _scrub_text(ev["expected_result"]), _scrub_text(ev["observed_result"]), ev["correction_of"] or "—"]
        for ev in acts
    ]
    run_details = [wb.get_run(r["id"]) for r in ws["runs"]]
    run_sheets = sheets_for(run_details, tz_name=canonical_tz)
    run_summary_sheet = run_sheets[0]
    step_review_sheet = run_sheets[1]

    ev_manifest_rows = [
        [e["id"], e["source"], e["run_id"][:10] if e["run_id"] else (e["activity_event_id"][:10] if e["activity_event_id"] else "Device"),
         e["evidence_type"], e["relative_path"] or e["filename"], e["file_size"], e["sha256"],
         e["integrity_status"], e["recorded_at"]]
        for e in ws["evidence"]
    ]
    history_rows = [
        ["Epoch", f"Lifecycle {ep['epoch_number']}: {ep['label']}", ep["reason"], ep["started_at"], ep["ended_at"] or "Active"]
        for ep in ws["epochs"]
    ] + [
        ["Review task", rt["task_type"], rt["title"], rt["created_at"], f"{rt['status']} ({rt['resolution_note'] or 'Pending'})"]
        for rt in ws["review_tasks"]
    ]

    return [
        {"name": "Device Passport", "subtitle": "Persistent asset identity and summary (secrets excluded).",
         "columns": ["Field", "Value"], "widths": [240, 520], "rows": passport_rows,
         "dateFields": [{"column": "Value", "when": {"column": "Field", "in": [last_act_col]}}]},
        {"name": "Configuration", "subtitle": "Observed vs practitioner-entered configuration for the selected epoch.",
         "columns": ["Field", "Observed value", "Observed UTC", "Practitioner value", "Updated UTC", "Conflict"],
         "widths": [200, 220, 190, 220, 190, 110], "rows": config_rows,
         "dateColumns": ["Observed UTC", "Updated UTC"]},
        {"name": "Accounts", "subtitle": "Device and application test accounts & contact bindings (vault references only).",
         "columns": ["Scope", "Platform", "App package", "Display name", "Login identifier",
                     "Vault reference", "Status", "Last confirmed UTC", "Test contacts"],
         "widths": [130, 90, 210, 160, 180, 150, 120, 190, 240], "rows": account_rows,
         "dateColumns": ["Last confirmed UTC"]},
        {"name": "Applications", "subtitle": "Installed packages, PUMA version pins, compatibility, and drift.",
         "columns": ["Application", "Package", "Type", "Installed version", "Build", "Expected pin",
                     "Compatibility", "Previous version", "Changed UTC", "Regression"],
         "widths": [160, 220, 100, 150, 95, 150, 120, 140, 190, 130], "rows": app_rows,
         "dateColumns": ["Changed UTC"]},
        {"name": "Manual Activities", "subtitle": "Chronological practitioner & discovery events (occurred vs recorded times).",
         "columns": ["Occurred UTC", "Offset", "Recorded UTC", "Source", "Actor", "Activity",
                     "App", "Summary", "Expected", "Observed", "Correction of"],
         "widths": [190, 70, 190, 95, 110, 150, 170, 260, 200, 200, 120], "rows": activity_rows,
         "dateColumns": ["Occurred UTC", "Recorded UTC"]},
        run_summary_sheet,
        step_review_sheet,
        {"name": "Evidence Manifest", "subtitle": "Indexed artifacts, SHA-256 digests, and local integrity state.",
         "columns": ["Artifact ID", "Source", "Reference", "Type", "Filename / relative path",
                     "Bytes", "SHA-256", "Integrity", "Recorded UTC"],
         "widths": [130, 110, 120, 130, 220, 90, 480, 120, 190], "rows": ev_manifest_rows,
         "dateColumns": ["Recorded UTC"], "numberColumns": ["Bytes"]},
        {"name": "Changes and History", "subtitle": "Lifecycle epochs and review/regression tasks.",
         "columns": ["Category", "Title", "Detail", "Started / Created UTC", "State / Ended"],
         "widths": [120, 260, 320, 190, 220], "rows": history_rows,
         "dateColumns": ["Started / Created UTC"]},
    ]


_FORMULA_PREFIX_RE = re.compile(r"^[\s\u0009\u000a\u000d]*(?:[=+\-@]|[\uff1d\uff0b\uff0d\uff20])")


def _sanitize_formula_text(value: object) -> object:
    if not isinstance(value, str):
        return value
    return ("'" + value) if _FORMULA_PREFIX_RE.match(value) else value


_CSV_TIMESTAMP_KEYS = frozenset({
    "started_utc",
    "ended_utc",
    "screenshot_captured_utc",
    "native_puma_utc",
    "reviewed_utc",
})


def _clean_csv_text(value: object) -> str:
    text = str(value or "")
    text = re.sub(r"\r\n|\r|\n", " | ", text)
    return _sanitize_formula_text(text)


def _scenario_headers_for_tz(tz_name: str, *, base: list[tuple[str, str]] | None = None) -> list[tuple[str, str]]:
    canonical = canvas_tz.normalize_timezone(tz_name, default="UTC")
    source = base if base is not None else _SCENARIO_CSV_HEADERS
    if canonical == "UTC":
        return list(source)
    out: list[tuple[str, str]] = []
    for key, hdr in source:
        if key in _CSV_TIMESTAMP_KEYS:
            out.append((key, hdr.replace(" UTC", f" ({canonical})")))
        else:
            out.append((key, hdr))
    return out


def _status_badge_palette(value: object) -> tuple[str, str] | None:
    """Traffic-light badge colours matching Canvas UI (green, orange, red, blue, slate)."""
    raw = str(value or "").strip().lower()
    if not raw:
        return None
    if raw in {
        "passed", "pass", "ok", "all checks passed", "all checks confirmed", "completed",
        "confirmed", "confirmed_passed", "verified", "verified_passed",
        "independently verified", "activity_observed_completed", "activity_returned",
        "returned", "returned_unconfirmed", "returned (unconfirmed)",
        "runner_report_recorded", "match", "consistent", "none reported",
    }:
        return ("FFDCFCE7", "FF166534")
    if raw in {
        "needs review", "needs_review", "inconclusive", "review required",
        "completed_with_review", "interrupted · review required", "interrupted",
        "degraded", "partial", "blocked", "warning", "mismatch",
        "uncertain_outcome", "awaiting review",
    } or "review" in raw or "degraded" in raw or "inconclusive" in raw:
        return ("FFFFEDD5", "FFC2410C")
    if raw in {
        "failed", "fail", "failed checks", "rejected", "contradicted", "error",
        "corrupted", "hash_mismatch",
    } or "fail" in raw or "contradict" in raw or "mismatch" in raw or "corrupt" in raw:
        return ("FFFEE2E2", "FF991B1B")
    if raw in {"running", "started", "in progress", "cancelling"}:
        return ("FFDBEAFE", "FF1D4ED8")
    if raw in {
        "skipped", "cancelled", "not attempted", "not checked", "not applicable",
        "not reviewed", "not recorded", "pending", "queued", "unreported",
    }:
        return ("FFF1F5F9", "FF475569")
    return None


def _render_sheets_to_xlsx(sheets: list[dict], tz_name: str = "UTC") -> bytes:
    """Build a styled, print-ready multi-sheet Excel workbook without Node or scratch files."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    canonical_tz = canvas_tz.normalize_timezone(tz_name, default="UTC")

    def write_text(cell, value):
        if value is not None:
            cell.value = _sanitize_formula_text(str(value))
            # Explicit string cells preserve identifiers and never become Excel formulas.
            cell.data_type = "s"

    thin_side = Side(style="thin", color="FFCBD5E1")
    header_bottom = Side(style="medium", color="FF0F172A")
    caption_bottom = Side(style="medium", color="FF2563EB")
    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    header_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=header_bottom)
    caption_border = Border(bottom=caption_bottom)

    font_name = "Segoe UI"
    body_font = Font(name=font_name, size=10, color="FF0F172A")
    key_font = Font(name=font_name, size=10, bold=True, color="FF1E293B")
    title_font = Font(name=font_name, size=14, bold=True, color="FFFFFFFF")
    caption_font = Font(name=font_name, size=10, italic=True, color="FF334155")
    header_font = Font(name=font_name, size=10.5, bold=True, color="FFFFFFFF")

    title_fill = PatternFill("solid", fgColor="FF0F172A")
    caption_fill = PatternFill("solid", fgColor="FFEFF6FF")
    header_fill = PatternFill("solid", fgColor="FF1E3A5F")
    header_fill_secondary = PatternFill("solid", fgColor="FF334155")
    zebra_fill = PatternFill("solid", fgColor="FFF8FAFC")
    white_fill = PatternFill("solid", fgColor="FFFFFFFF")
    summary_key_fill = PatternFill("solid", fgColor="FFF1F5F9")

    title_align = Alignment(horizontal="left", vertical="center", indent=1)
    caption_align = Alignment(horizontal="left", vertical="center", indent=1, wrap_text=True)
    header_align = Alignment(horizontal="left", vertical="center", wrap_text=True)
    date_align = Alignment(horizontal="left", vertical="center")
    num_align = Alignment(horizontal="right", vertical="center")
    wrap_align = Alignment(horizontal="left", vertical="center", wrap_text=True)
    badge_align = Alignment(horizontal="center", vertical="center", wrap_text=True)

    status_columns = {
        "Execution outcome",
        "Outcome detail",
        "Practitioner review",
        "Independent verification",
        "Result",
        "Status",
        "State",
        "Evidence integrity",
        "Execution",
        "Verification",
        "Outcome",
        "Comparison",
        "Integrity",
    }
    summary_status_keys = {
        "Execution state",
        "Verification status",
        "Evidence integrity",
        "Integrity exceptions",
    }

    def sheet_tab_color(name: str) -> str:
        low = name.lower()
        if "summary" in low:
            return "1E3A8A"
        if "activit" in low:
            return "2563EB"
        if "marker" in low:
            return "0F766E"
        return "475569"

    book = Workbook()
    book.remove(book.active)
    for sheet in sheets:
        spec = _typed_sheet(sheet, tz_name=canonical_tz)
        ws = book.create_sheet(title=spec["name"][:31])
        ws.sheet_properties.tabColor = sheet_tab_color(spec["name"])
        cols = spec["columns"]
        numbers = set(spec["numberColumns"])
        date_col_set = set(spec["dateColumns"])
        end = get_column_letter(len(cols))
        color_column = spec.get("colorColumn")
        is_summary = spec["name"].lower() == "execution summary"
        is_activities = spec["name"].lower() == "activities & attempts"

        ws.freeze_panes = "A5"
        ws.sheet_view.showGridLines = False
        ws.row_dimensions[1].height = 32
        ws.row_dimensions[2].height = 24
        ws.row_dimensions[3].height = 8
        ws.row_dimensions[4].height = 28

        # Content-aware auto-fit widths with guaranteed room for full date/time values (no ######).
        col_widths: list[float] = []
        for col_idx, name in enumerate(cols):
            max_len = len(str(name))
            is_date_col = name in date_col_set
            for row in spec["rows"]:
                val = row[col_idx] if col_idx < len(row) else None
                if val is None:
                    continue
                if is_date_col:
                    max_len = max(max_len, 27)
                else:
                    s = str(val)
                    longest_line = max((len(part) for part in s.splitlines()), default=0)
                    max_len = max(max_len, longest_line)
            if is_date_col:
                col_widths.append(min(max(max_len + 2, 27), 36))
            elif is_summary and col_idx == 0:
                col_widths.append(min(max(max_len + 4, 26), 42))
            elif is_summary and col_idx == 1:
                col_widths.append(min(max(max_len + 4, 48), 76))
            else:
                col_widths.append(min(max(max_len + 4, 12), 52))

        for idx, width_chars in enumerate(col_widths, 1):
            ws.column_dimensions[get_column_letter(idx)].width = width_chars

        for number, value, row_font, row_fill, row_align, row_border in (
            (1, spec.get("title") or f"PUMA Canvas · {spec['name']}", title_font, title_fill, title_align, None),
            (2, spec["subtitle"], caption_font, caption_fill, caption_align, caption_border),
        ):
            for col_idx in range(1, len(cols) + 1):
                bc = ws.cell(number, col_idx)
                bc.fill = row_fill
                if row_border is not None:
                    bc.border = row_border
            ws.merge_cells(f"A{number}:{end}{number}")
            cell = ws.cell(number, 1)
            write_text(cell, value)
            cell.font = row_font
            cell.alignment = row_align

        for idx, name in enumerate(cols, 1):
            cell = ws.cell(4, idx)
            write_text(cell, name)
            cell.font = header_font
            cell.fill = header_fill_secondary if (is_activities and idx > 11) else header_fill
            cell.alignment = header_align
            cell.border = header_border

        for row_offset, (values, dates) in enumerate(zip(spec["rows"], spec["dateCells"])):
            row_no = 5 + row_offset
            row_fill = zebra_fill if row_offset % 2 == 1 else white_fill
            est_lines = 1
            row_key = str(values[0] or "") if is_summary and values else ""

            for col_no, (name, value, is_date) in enumerate(zip(cols, values, dates), 1):
                cell = ws.cell(row_no, col_no)
                cell.font = body_font
                cell.fill = row_fill
                cell.border = cell_border
                cell.alignment = wrap_align

                if is_date:
                    cell.value = value
                    cell.number_format = canvas_tz.excel_date_number_format(canonical_tz)
                    cell.alignment = date_align
                elif name in numbers and isinstance(value, (int, float)) and not isinstance(value, bool):
                    cell.value = value
                    cell.number_format = "#,##0"
                    cell.alignment = num_align
                else:
                    write_text(cell, value)
                    cell.number_format = "@"
                    if value is not None:
                        s_val = str(value)
                        w_chars = max(col_widths[col_no - 1] - 2, 10)
                        for part in s_val.splitlines() or [""]:
                            est_lines = max(est_lines, int((len(part) + w_chars - 1) // w_chars))
                        est_lines = max(est_lines, s_val.count("\n") + 1)

                if is_summary and col_no == 1:
                    cell.fill = summary_key_fill
                    cell.font = key_font
                else:
                    check_badge = (
                        name == color_column
                        or name in status_columns
                        or (is_summary and col_no == 2 and row_key in summary_status_keys)
                    )
                    if check_badge and value is not None:
                        pal = _status_badge_palette(value)
                        if pal:
                            bg, fg = pal
                            cell.fill = PatternFill("solid", fgColor=bg)
                            cell.font = Font(name=font_name, size=10, bold=True, color=fg)
                            cell.alignment = badge_align if not is_summary else wrap_align

            ws.row_dimensions[row_no].height = min(max(est_lines * 15 + 6, 22), 78)

        # Autofilter preserves 100% of custom cell fills, borders, and status badges
        # (unlike TableStyleLight9 which overrides custom Excel formatting).
        if spec["rows"]:
            ws.auto_filter.ref = f"A4:{end}{4 + len(spec['rows'])}"

        ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.print_title_rows = "1:4"

    output = io.BytesIO()
    book.save(output)
    return output.getvalue()


def make_workbook(
    *,
    run_id: str | None = None,
    run_ids: list[str] | None = None,
    allow_all_runs: bool = False,
    tz_name: str = "UTC",
) -> bytes:
    """Render selected run(s) to an XLSX workbook, failing closed on empty or invalid selection."""
    canonical_tz = canvas_tz.normalize_timezone(tz_name, default="UTC")
    if run_id is not None and run_ids is not None:
        raise ValueError("Provide either run_id or run_ids, not both.")
    if allow_all_runs and (run_id is not None or run_ids is not None):
        raise ValueError("Cannot combine specific run_id/run_ids selection with allow_all_runs=True.")
    if run_id is not None:
        rid = str(run_id or "").strip() if isinstance(run_id, str) else ""
        if not rid:
            raise ValueError("Run ID must be a non-empty string.")
        runs = [wb.get_run(rid)]
    elif run_ids is not None:
        if not isinstance(run_ids, list) or not run_ids:
            raise ValueError("Provide a non-empty list of valid run IDs, or set allow_all_runs=True.")
        cleaned: list[str] = []
        for raw in run_ids:
            if not isinstance(raw, str) or not raw.strip():
                raise ValueError("Every run_ids entry must be a non-empty string.")
            cleaned.append(raw.strip())
        deduped = list(dict.fromkeys(cleaned))
        runs = [wb.get_run(rid) for rid in deduped]
    elif allow_all_runs:
        runs = wb.all_run_details()
    else:
        raise ValueError("Explicit run_ids selection or allow_all_runs=True is required.")
    return _render_sheets_to_xlsx(sheets_for(runs, tz_name=canonical_tz), tz_name=canonical_tz)


def make_device_workbook(device_id: str, epoch_id: str = "", tz_name: str = "UTC") -> bytes:
    canonical_tz = canvas_tz.normalize_timezone(tz_name, default="UTC")
    return _render_sheets_to_xlsx(device_workbook_sheets(device_id, epoch_id=epoch_id, tz_name=canonical_tz), tz_name=canonical_tz)


def _recorded_run_fields(run: dict) -> dict:
    """Project a single frozen read. Never refetch by ID midway through an export."""
    meta_obj = run.get("metadata") if isinstance(run.get("metadata"), dict) else {}
    is_syn_sim = bool(
        run.get("is_synthetic_simulation")
        or str(run.get("execution_channel") or "").lower() == "synthetic"
        or meta_obj.get("is_synthetic_simulation")
        or str(meta_obj.get("execution_channel") or "").lower() == "synthetic"
    )
    exec_ch = str(
        run.get("execution_channel")
        or meta_obj.get("execution_channel")
        or ("synthetic" if is_syn_sim else "unknown")
    )
    return {
        "run": {
            "id": run["id"], "attempt_id": run.get("attempt_id", ""), "app_id": run["app_id"], "app_name": run["app_name"],
            "app_version": run["app_version"], "app_build": run["app_build"],
            "android": run["android"], "started": run["started"], "ended": run["ended"],
            "execution_state": run.get("execution_state"),
            "observation_state": run.get("observation_state"),
            "review_state": run.get("review_state"),
            "is_synthetic_simulation": is_syn_sim,
            "execution_channel": exec_ch,
            "record_origin": run.get("record_origin") or "historical_unclassified",
            "declared_execution_channel": run.get("declared_execution_channel") or "",
            "source_started_raw": run.get("source_started_raw") or "",
            "device_id": run.get("device_id") or "",
            "device_label": run.get("device_label") or "",
            "epoch_id": run.get("epoch_id") or "",
            "ledger_integrity": run.get("ledger_integrity") or {},
            "partial_exception": bool(meta_obj.get("partial_exception")),
            "counts": run["counts"],
            "case_rows": _scrub_json_value(run["case_rows"]),
            "artifacts": [{k: v for k, v in a.items() if k != "path"} for a in run["artifacts"]],
        }
    }


def make_json_manifest(scope: str, target_id: str = "", epoch_id: str = "") -> dict:
    """Produce a secret-scrubbed JSON manifest for device, run, or all runs."""
    base = {"schema_version": "puma-farm-manifest-v1", "exported_at": wb.now(), "scope": scope}
    if scope == "device":
        ws = farm_domain.get_device_workspace(target_id, epoch_id=epoch_id)
        dev = dict(ws["device"])
        dev.pop("serial", None)
        dev.pop("packages", None)
        return base | {
            "device": evidence._projection(dev),
            "epochs": ws["epochs"],
            "config_fields": ws["config_fields"],
            "accounts": [{k: v for k, v in a.items() if k not in {"notes"}} for a in ws["accounts"]],
            "apps": ws["apps"],
            "activities": farm_domain.list_activities(target_id, epoch_id=ws["selected_epoch_id"], limit=200)["items"],
            "evidence": [{k: v for k, v in e.items() if k != "absolute_path"} for e in ws["evidence"]],
            "runs": [r["id"] for r in ws["runs"]],
        }
    if scope == "run":
        run = wb.get_run(target_id)
        return base | _recorded_run_fields(run)
    return base | {"runs": [{"id": r["id"], "app_id": r["app_id"], "app_name": r["app_name"],
                             "started": r["started"], "counts": r["counts"],
                             "record_origin": r["record_origin"],
                             "execution_channel": r["execution_channel"]} for r in wb.runs()]}


_SAFE_ARCHIVE_CHARS = re.compile(r"[^A-Za-z0-9._-]+")
_ARCHIVE_MAX_FILE_BYTES = 64 * 1024 * 1024
_EXPORT_FORMAT_KEYS = ("csv", "xlsx", "jsonl", "manifest", "package")


def _safe_archive_component(value: object, fallback: str = "item", *, max_len: int = 80) -> str:
    """Return a single path-safe filename component without traversal or shell characters."""
    raw = str(value or "").replace("\\", "/").split("/")[-1]
    raw = _scrub_text(raw)
    cleaned = _SAFE_ARCHIVE_CHARS.sub("-", raw).strip(".-")
    cleaned = re.sub(r"-{2,}", "-", cleaned)
    if not cleaned or cleaned in {".", ".."}:
        return fallback
    return cleaned[:max_len].rstrip(".-") or fallback


def _safe_export_stem(scenario_name: str, started_at: str, srun_id: str, *, is_synthetic: bool = False) -> str:
    date_part = re.sub(r"[^0-9]", "", str(started_at or "")[:10]) or "undated"
    slug = _safe_archive_component(scenario_name or "scenario", fallback="scenario", max_len=40).lower()
    sid_tail = _safe_archive_component(str(srun_id or "").replace("srun-", ""), fallback="run", max_len=12).lower()
    suffix = "-synthetic" if is_synthetic else ""
    return f"puma-execution-{date_part}-{slug}-{sid_tail}{suffix}"


_SENSITIVE_KEY_RE = re.compile(
    r"(?:^|[_-])(password|passcode|passwd|otp|secret|bearer|token|api_?key|cookie|credential|pin)(?:$|[_-])",
    re.I,
)


def _scrub_json_value(value: object) -> object:
    """Recursively scrub host paths and secrets out of arbitrary JSON-serializable payloads."""
    if isinstance(value, str):
        return _scrub_text(value)
    if isinstance(value, list):
        return [_scrub_json_value(item) for item in value]
    if isinstance(value, dict):
        scrubbed: dict = {}
        for k, v in value.items():
            kl = str(k).lower()
            if kl in {"path", "absolute_path", "screenshot_path", "ui_hierarchy_path", "serial"}:
                continue
            if _SENSITIVE_KEY_RE.search(kl):
                if isinstance(v, (dict, list)):
                    scrubbed[str(k)] = _scrub_json_value(v)
                elif v not in (None, ""):
                    scrubbed[str(k)] = "[REDACTED]"
                else:
                    scrubbed[str(k)] = v
                continue
            scrubbed[str(k)] = _scrub_json_value(v)
        return scrubbed
    return value


def _practitioner_review_label(review_obj: dict | None, *, state: str) -> tuple[str, str, str, str]:
    """Return (verdict_label, actor, reviewed_at, note) from a step review payload."""
    if not isinstance(review_obj, dict):
        if state in {"skipped", "cancelled", "not_attempted", "excluded"}:
            return "Not applicable", "", "", ""
        return "Not recorded", "", "", ""
    pr = review_obj.get("practitioner_review")
    if isinstance(pr, dict):
        vo = str(pr.get("verification_outcome") or "")
        lbl = {
            "confirmed": "Confirmed",
            "contradicted": "Rejected (did not occur)",
            "inconclusive": "Unable to confirm",
        }.get(vo, vo or "Recorded")
        return (
            lbl,
            _scrub_text(pr.get("actor") or ""),
            str(pr.get("recorded_at") or ""),
            _scrub_text(pr.get("observed_note") or ""),
        )
    if review_obj.get("available") and review_obj.get("subject_sha256"):
        return "Awaiting review", "", "", ""
    return "Not applicable", "", "", ""


def _collect_scenario_run_export_context(srun_id: str) -> dict:
    """Load strictly scoped execution records, verified native artefacts, and snapshot data."""
    if not isinstance(srun_id, str) or not srun_id.strip():
        raise ValueError("Execution run ID must be a non-empty string.")
    sid = srun_id.strip()
    import scenario_engine

    srun = scenario_engine.get_scenario_run(sid)
    channel = srun["execution_channel"]
    is_syn = channel == "synthetic"
    fit = srun.get("fitness") or {}
    interruption = srun.get("interruption_review")
    channel_label = {"synthetic": "Synthetic (Simulated fixture)", "physical": "Physical handset",
                     "unknown": "Not recorded"}[channel]
    scn_name = _scrub_text(srun.get("scenario_name") or "Untitled scenario")
    issues: list[str] = []
    if channel == "unknown":
        issues.append("No execution channel was recorded.")
    if srun.get("state") in {"paused", "running", "cancelling", "cancelled"} or not srun.get("ended_at"):
        issues.append("A final, uninterrupted run was not recorded.")
    if fit.get("recovery_state") == "interrupted":
        issues.append("Recovered after an interruption; check what happened before restarting.")
    scn_rev = int(srun.get("scenario_revision") or 1)
    stem = _safe_export_stem(scn_name, str(srun.get("started_at") or ""), sid, is_synthetic=is_syn)

    from puma_canvas.engine import test_markers
    with wb.transaction() as db:
        rev_row = db.execute(
            "SELECT name, body, saved_at FROM scenario_revisions WHERE scenario_id = ? AND revision = ?",
            (srun["scenario_id"], scn_rev),
        ).fetchone()
        raw_markers = test_markers.retained(db, sid)
    planned_test_markers = _scrub_json_value(raw_markers) if isinstance(raw_markers, dict) else None
    rev_snapshot: dict | None = None
    if rev_row and rev_row["body"]:
        try:
            parsed_rev = json.loads(rev_row["body"])
            if isinstance(parsed_rev, dict):
                rev_snapshot = _scrub_json_value(parsed_rev)
        except (ValueError, TypeError):
            rev_snapshot = None

    if interruption and not srun["scenario_revision_available"]:
        # Preserve raw host receipts when the purported plan cannot be trusted.
        issues.append("The original plan revision was unavailable or inconsistent. No current plan was substituted.")
        rev_snapshot = None
    elif rev_snapshot is None:
        issues.append("The saved plan revision was unavailable. No current plan was substituted.")
        scn_name = "Original plan name unavailable"
    elif rev_snapshot.get("id") != srun["scenario_id"] or rev_snapshot.get("revision") != scn_rev:
        raise ValueError("The saved plan does not match this run. Its export has been stopped.")
    if interruption and interruption["plan_scope"] == "not_established":
        issues.append("The exact execution scope could not be established from the saved plan and receipts.")
    raw_rids: list[str] = [str(x or "") for x in (srun.get("run_ids") or [])]
    nodes_map = srun.get("nodes") or {}
    ordered_ids = list(srun.get("ordered_node_ids") or nodes_map.keys())
    for nid in ordered_ids:
        nr = nodes_map.get(nid) or {}
        if nr.get("run_id"):
            raw_rids.append(str(nr["run_id"]))
        for rep in nr.get("attempts") or nr.get("repetition_outcomes") or []:
            if isinstance(rep, dict) and rep.get("run_id"):
                raw_rids.append(str(rep["run_id"]))
    for att in (srun.get("fitness") or {}).get("attempt_history") or []:
        if isinstance(att, dict) and att.get("run_id"):
            raw_rids.append(str(att["run_id"]))

    unique_rids = list(dict.fromkeys(r.strip() for r in raw_rids if r and r.strip()))
    native_runs: list[dict] = []
    native_runs_by_id: dict[str, dict] = {}
    for rid in unique_rids:
        try:
            robj = wb.get_run(rid)
            native_runs.append(robj)
            native_runs_by_id[rid] = robj
        except LookupError:
            issues.append(f"Result {rid} is unavailable.")

    artefact_items: list[dict] = []
    verified_files: list[tuple[str, bytes, str]] = []
    used_arc_paths: set[str] = set()
    archive_budget = 256 * 1024 * 1024
    verified_cnt = 0
    missing_cnt = 0
    mismatch_cnt = 0
    unhashed_cnt = 0
    oversized_cnt = 0
    unreadable_cnt = 0

    for robj in native_runs:
        rid = str(robj["id"])
        meta_obj = robj.get("metadata") if isinstance(robj.get("metadata"), dict) else {}
        run_is_syn = bool(
            is_syn
            or robj.get("is_synthetic_simulation")
            or str(robj.get("execution_channel") or "").lower() == "synthetic"
            or meta_obj.get("is_synthetic_simulation")
        )
        if run_is_syn and channel == "physical":
            raise ValueError("A synthetic result cannot be included under a physical run.")
        if not robj.get("artifacts"):
            issues.append(f"No files were registered for result {rid}.")
        run_ref = f"R-{rid[:10].upper()}" + (" (Synthetic)" if run_is_syn else "")
        run_dir = _safe_archive_component(f"run-{rid[:10]}" + ("-synthetic" if run_is_syn else ""), fallback="run")
        for idx_a, art in enumerate(robj.get("artifacts") or []):
            if not isinstance(art, dict):
                continue
            fpath = Path(str(art.get("path") or ""))
            expected_sha = str(art.get("sha256") or "").strip().lower()
            raw_name = str(art.get("name") or fpath.name or f"artefact-{idx_a}")
            safe_name = _safe_archive_component(raw_name, fallback=f"artefact-{idx_a}")
            kind = str(art.get("kind") or "Artifact")
            actual_sha = ""
            arc_path = ""
            byte_len = int(art.get("size") if art.get("size") is not None else (art.get("bytes") or 0))

            if not expected_sha:
                art_status = "unhashed"
                unhashed_cnt += 1
            elif not fpath.is_file():
                art_status = "missing"
                missing_cnt += 1
            else:
                try:
                    with fpath.open("rb") as fh:
                        data = fh.read(min(_ARCHIVE_MAX_FILE_BYTES, archive_budget) + 1)
                except OSError:
                    art_status = "unreadable"
                    unreadable_cnt += 1
                else:
                    if len(data) > min(_ARCHIVE_MAX_FILE_BYTES, archive_budget):
                        art_status = "oversized"
                        oversized_cnt += 1
                    else:
                        byte_len = len(data)
                        actual_sha = hashlib.sha256(data).hexdigest().lower()
                        if actual_sha == expected_sha:
                            art_status = "verified"
                            verified_cnt += 1
                            cand_path = f"artefacts/{run_dir}/{idx_a:02d}_{safe_name}"
                            n_coll = 1
                            while cand_path in used_arc_paths:
                                n_coll += 1
                                cand_path = f"artefacts/{run_dir}/{idx_a:02d}_{n_coll}_{safe_name}"
                            used_arc_paths.add(cand_path)
                            arc_path = cand_path
                            verified_files.append((cand_path, data, actual_sha))
                            archive_budget -= len(data)
                        else:
                            art_status = "hash_mismatch"
                            mismatch_cnt += 1

            art_captured_utc = str(art.get("captured_at") or art.get("mtime_utc") or "").strip()
            art_ts_prov = str(art.get("timestamp_provenance") or "").strip()
            if not art_captured_utc and fpath.is_file():
                try:
                    art_captured_utc = datetime.fromtimestamp(
                        fpath.stat().st_mtime, tz=timezone.utc
                    ).isoformat(timespec="milliseconds")
                    art_ts_prov = art_ts_prov or "host_filesystem_mtime"
                except OSError:
                    pass
            if not art_captured_utc:
                art_ts_prov = "unavailable"
            elif not art_ts_prov:
                art_ts_prov = "host_filesystem_mtime"

            artefact_items.append({
                "run_ref": run_ref,
                "native_run_id": rid,
                "index": idx_a,
                "kind": kind,
                "filename": safe_name,
                "bytes": byte_len,
                "expected_sha256": expected_sha,
                "actual_sha256": actual_sha,
                "status": art_status,
                "archive_path": arc_path,
                "captured_utc": art_captured_utc,
                "timestamp_provenance": art_ts_prov,
                "is_synthetic_simulation": run_is_syn,
            })

    total_arts = len(artefact_items)
    if total_arts == 0:
        integrity_status = "no_artefacts"
    elif missing_cnt == 0 and mismatch_cnt == 0 and unhashed_cnt == 0 and oversized_cnt == 0 and unreadable_cnt == 0:
        integrity_status = "verified"
    else:
        integrity_status = "degraded"

    integrity_report = {
        "status": integrity_status,
        "total_artefacts": total_arts,
        "verified_count": verified_cnt,
        "missing_count": missing_cnt,
        "hash_mismatch_count": mismatch_cnt,
        "unhashed_count": unhashed_cnt,
        "oversized_count": oversized_cnt,
        "unreadable_count": unreadable_cnt,
        "items": artefact_items,
    }

    node_meta = srun.get("node_meta") or {}
    effective_configs: list[dict] = []
    activity_rows: list[dict] = []

    def _device_label_for(nid: str, nr: dict, snap: dict | None) -> str:
        did = str(nr.get("device_id") or (snap.get("device_id") if isinstance(snap, dict) else "") or "")
        return str(
            nr.get("device_label_snapshot")
            or (snap.get("device_alias") if isinstance(snap, dict) else "")
            or (snap.get("device_label") if isinstance(snap, dict) else "")
            or did
        )

    for seq_idx, nid in enumerate(ordered_ids, 1):
        nr = nodes_map.get(nid)
        meta = node_meta.get(nid) if isinstance(node_meta.get(nid), dict) else {}
        if not isinstance(nr, dict):
            unatt_state = "pending" if str(srun.get("state") or "") in {"paused", "running", "cancelling"} else "not_attempted"
            activity_rows.append({
                "execution_id": sid,
                "scenario_name": scn_name,
                "scenario_revision": scn_rev,
                "execution_channel": channel_label,
                "is_synthetic_simulation": is_syn,
                "record_kind": "unattempted",
                "sequence": seq_idx,
                "node_id": nid,
                "activity": str(meta.get("label") or meta.get("action_id") or nid),
                "intended_activity": "",
                "application": str(meta.get("app_name") or meta.get("app_id") or ""),
                "device": str(meta.get("device_id") or ""),
                "iteration": 1,
                "repetition": 1,
                "attempt": 0,
                "attempt_id": "",
                "execution_outcome": unatt_state,
                "outcome_status": "paused_pending_step" if unatt_state == "pending" else "not_attempted",
                "stage": "Pre-activity (not started)",
                "expected_end_state": "",
                "started_utc": "",
                "ended_utc": "",
                "screenshot_captured_utc": "",
                "screenshot_timestamp_provenance": "",
                "timestamp_source": "Host workstation clock (UTC)",
                "native_puma_utc": "",
                "elapsed_ms": None,
                "runner_duration_ms": None,
                "practitioner_review": "Not applicable",
                "reviewed_by": "",
                "reviewed_utc": "",
                "review_note": "",
                "independent_verification": "Not independently verified",
                "partial_exception": False,
                "artefact_count": 0,
                "native_run_ref": "Synthetic" if is_syn else "",
                "observation_or_error": "Pending step-through execution." if unatt_state == "pending" else "Activity was not executed.",
            })
            continue
        diag = nr.get("diagnostic_summary") if isinstance(nr.get("diagnostic_summary"), dict) else {}
        snap = nr.get("configuration_snapshot") if isinstance(nr.get("configuration_snapshot"), dict) else None
        app_id = str(diag.get("app_id") or meta.get("app_id") or "")
        app_name = str(diag.get("app_name") or meta.get("app_name") or app_id or "")
        label = str(meta.get("label") or nr.get("label") or meta.get("action_id") or nid)
        dev_label = _device_label_for(nid, nr, snap)
        timing = nr.get("timing") if isinstance(nr.get("timing"), dict) else {}
        if snap:
            effective_configs.append(_scrub_json_value({
                "node_id": nid,
                "activity": label,
                "app_id": app_id,
                "app_name": app_name,
                "device_id": snap.get("device_id") or nr.get("device_id") or "",
                "device_label": dev_label,
                "platform": snap.get("platform") or "",
                "android": snap.get("android") or "",
                "app_version": "" if is_syn else (snap.get("app_version_installed") or snap.get("app_version") or ""),
                "fixture_version": (snap.get("fixture_version") or snap.get("app_version_installed") or "") if is_syn else "",
                "supported_version": snap.get("supported_version") or "",
                "profile_revision": snap.get("device_profile_revision", snap.get("profile_revision")),
                "integration_revision": snap.get("integration_revision") or "",
                "captured_at": snap.get("captured_at") or "",
                "package": snap.get("app_package") or "",
                "epoch_id": snap.get("epoch_id") or "",
                "account": snap.get("account_label") or snap.get("account") or "",
                "execution_channel": channel,
                "is_synthetic_simulation": is_syn,
            }))

        reps = list(nr.get("attempts") or nr.get("repetition_outcomes") or [])
        if reps:
            node_rid = str(nr.get("run_id") or "")
            for r_idx, rep in enumerate(reps, 1):
                if not isinstance(rep, dict):
                    continue
                rep_rid = str(rep.get("run_id") or "")
                rep_robj = native_runs_by_id.get(rep_rid) if rep_rid else None
                rep_meta = rep_robj.get("metadata") if rep_robj and isinstance(rep_robj.get("metadata"), dict) else {}
                rep_state = str(rep.get("state") or nr.get("state") or "")
                rep_review = rep.get("review") if isinstance(rep.get("review"), dict) else None
                rev_lbl, rev_actor, rev_ts, rev_note = _practitioner_review_label(rep_review, state=rep_state)
                indep_ver = bool((rep_review or {}).get("independently_verified"))
                rep_arts = [a for a in artefact_items if a["native_run_id"] == rep_rid] if rep_rid else []
                run_ref = (
                    (f"R-{rep_rid[:10].upper()}" + (" (Synthetic)" if is_syn else ""))
                    if rep_rid else ("Synthetic" if is_syn else "")
                )
                rep_timing = rep.get("timing") if isinstance(rep.get("timing"), dict) else {}
                rep_ia = rep.get("intended_activity") if isinstance(rep.get("intended_activity"), dict) else (nr.get("intended_activity") if isinstance(nr.get("intended_activity"), dict) else {})
                rep_ia_summary = _scrub_text(rep_ia.get("summary") or "") if rep_ia.get("available") else ""
                rep_start = str(rep.get("started_at") or "")
                rep_end = str(rep.get("ended_at") or "")
                rep_elapsed = scenario_engine._elapsed_ms(rep_start, rep_end, active=(rep_state == "running"))
                is_single_matched = bool(len(reps) == 1 and rep_rid and rep_rid == node_rid)
                rep_stage = str(rep.get("stage") or (diag.get("execution_stage_label") or diag.get("execution_stage") or "" if is_single_matched else ""))
                rep_runner_dur = timing.get("runner_duration_ms") if is_single_matched else None
                activity_rows.append({
                    "execution_id": sid,
                    "scenario_name": scn_name,
                    "scenario_revision": scn_rev,
                    "execution_channel": channel_label,
                    "is_synthetic_simulation": is_syn,
                    "record_kind": "unattempted" if rep_state in {"not_attempted", "skipped", "cancelled", "pending"} else "attempt",
                    "sequence": seq_idx,
                    "node_id": nid,
                    "activity": label,
                    "intended_activity": rep_ia_summary,
                    "application": app_name,
                    "device": dev_label,
                    "iteration": int(rep.get("iteration") or 1),
                    "repetition": int(rep.get("action_iteration") or r_idx),
                    "attempt": int(rep.get("attempt") or (0 if rep_state in {"not_attempted", "skipped", "cancelled", "pending"} else 1)),
                    "attempt_id": str(rep_timing.get("attempt_id") or rep.get("action_iteration_id") or (rep_review or {}).get("attempt_id") or ""),
                    "execution_outcome": rep_state,
                    "outcome_status": str(rep.get("outcome_status") or (diag.get("outcome_status") or "" if is_single_matched else "")),
                    "stage": rep_stage,
                    "expected_end_state": str(diag.get("expected_end_state") or ""),
                    "started_utc": rep_start,
                    "ended_utc": rep_end,
                    "screenshot_captured_utc": str(rep_timing.get("screenshot_captured_at") or (timing.get("screenshot_captured_at") if is_single_matched else "") or ""),
                    "screenshot_timestamp_provenance": str(rep_timing.get("screenshot_timestamp_provenance_label") or (timing.get("screenshot_timestamp_provenance_label") if is_single_matched else "") or ""),
                    "timestamp_source": "Host workstation clock (UTC)",
                    "native_puma_utc": str(rep_timing.get("native_puma_started_at") or (timing.get("native_puma_started_at") if is_single_matched else "") or ""),
                    "elapsed_ms": rep_elapsed if rep_elapsed is not None else (timing.get("total_elapsed_ms") if is_single_matched else None),
                    "runner_duration_ms": rep_runner_dur,
                    "practitioner_review": rev_lbl,
                    "reviewed_by": rev_actor,
                    "reviewed_utc": rev_ts,
                    "review_note": rev_note,
                    "independent_verification": "Independently verified" if indep_ver else "Not independently verified",
                    "partial_exception": bool(rep_meta.get("partial_exception")),
                    "artefact_count": len(rep_arts),
                    "native_run_ref": run_ref,
                    "native_run_id": rep_rid,
                    "native_attempt_id": str((rep_robj or {}).get("attempt_id") or ""),
                    "observation_or_error": _scrub_text(rep.get("outcome") or rep.get("error") or ""),
                })
        else:
            st = str(nr.get("state") or "")
            rev_lbl, rev_actor, rev_ts, rev_note = _practitioner_review_label(nr.get("review"), state=st)
            indep_ver = bool((nr.get("review") or {}).get("independently_verified"))
            rid = str(nr.get("run_id") or "")
            robj = native_runs_by_id.get(rid)
            r_meta = robj.get("metadata") if robj and isinstance(robj.get("metadata"), dict) else {}
            r_arts = [a for a in artefact_items if a["native_run_id"] == rid] if rid else []
            run_ref = (
                (f"R-{rid[:10].upper()}" + (" (Synthetic)" if is_syn else ""))
                if rid else ("Synthetic" if is_syn else "")
            )
            node_ia = nr.get("intended_activity") if isinstance(nr.get("intended_activity"), dict) else {}
            node_ia_summary = _scrub_text(node_ia.get("summary") or "") if node_ia.get("available") else ""
            activity_rows.append({
                "execution_id": sid,
                "scenario_name": scn_name,
                "scenario_revision": scn_rev,
                "execution_channel": channel_label,
                "is_synthetic_simulation": is_syn,
                "record_kind": "unattempted" if st in {"not_attempted", "skipped", "cancelled", "pending"} else "step",
                "sequence": seq_idx,
                "node_id": nid,
                "activity": label,
                "intended_activity": node_ia_summary,
                "application": app_name,
                "device": dev_label,
                "iteration": 1,
                "repetition": 1,
                "attempt": 0 if st in {"not_attempted", "skipped", "cancelled", "pending"} else 1,
                "attempt_id": str(timing.get("attempt_id") or (nr.get("review") or {}).get("attempt_id") or ""),
                "execution_outcome": st,
                "outcome_status": str(diag.get("outcome_status") or nr.get("outcome_status") or ""),
                "stage": str(diag.get("execution_stage_label") or diag.get("execution_stage") or ""),
                "expected_end_state": str(diag.get("expected_end_state") or ""),
                "started_utc": str(nr.get("started_at") or ""),
                "ended_utc": str(nr.get("ended_at") or ""),
                "screenshot_captured_utc": str(timing.get("screenshot_captured_at") or ""),
                "screenshot_timestamp_provenance": str(timing.get("screenshot_timestamp_provenance_label") or ""),
                "timestamp_source": "Host workstation clock (UTC)",
                "native_puma_utc": str(timing.get("native_puma_started_at") or ""),
                "elapsed_ms": timing.get("total_elapsed_ms"),
                "runner_duration_ms": timing.get("runner_duration_ms"),
                "practitioner_review": rev_lbl,
                "reviewed_by": rev_actor,
                "reviewed_utc": rev_ts,
                "review_note": rev_note,
                "independent_verification": "Independently verified" if indep_ver else "Not independently verified",
                "partial_exception": bool(r_meta.get("partial_exception")),
                "artefact_count": len(r_arts),
                "native_run_ref": run_ref,
                "native_run_id": rid,
                "native_attempt_id": str((robj or {}).get("attempt_id") or ""),
                "observation_or_error": _scrub_text(nr.get("outcome") or nr.get("error") or ""),
            })

    for exc_idx, ex in enumerate(srun.get("excluded_nodes") or [], 1):
        if not isinstance(ex, dict):
            continue
        activity_rows.append({
            "execution_id": sid,
            "scenario_name": scn_name,
            "scenario_revision": scn_rev,
            "execution_channel": channel_label,
            "is_synthetic_simulation": is_syn,
            "record_kind": "excluded",
            "sequence": len(ordered_ids) + exc_idx,
            "node_id": str(ex.get("node_id") or ex.get("id") or ""),
            "activity": str(ex.get("label") or ex.get("action_id") or ex.get("id") or ""),
            "intended_activity": "",
            "application": str(ex.get("app_id") or ""),
            "device": str(ex.get("device_id") or ""),
            "iteration": 0,
            "repetition": 0,
            "attempt": 0,
            "attempt_id": "",
            "execution_outcome": "excluded",
            "outcome_status": str(ex.get("reason") or "excluded_by_selection"),
            "stage": "Outside saved selection" if interruption else "Excluded by selection",
            "expected_end_state": "",
            "started_utc": "",
            "ended_utc": "",
            "screenshot_captured_utc": "",
            "screenshot_timestamp_provenance": "",
            "timestamp_source": "Host workstation clock (UTC)",
            "native_puma_utc": "",
            "elapsed_ms": None,
            "runner_duration_ms": None,
            "practitioner_review": "Not applicable",
            "reviewed_by": "",
            "reviewed_utc": "",
            "review_note": "",
            "independent_verification": "Not independently verified",
            "partial_exception": False,
            "artefact_count": 0,
            "native_run_ref": "Synthetic" if is_syn else "",
            "observation_or_error": ("Outside the saved selection. This is not an execution finding."
                                     if interruption else "Excluded from selected-actions execution."),
        })

    if interruption:
        # Recovery survives loss of in-memory scheduler summaries. Backfill only
        # rows with a durable scope and avoid counting a legacy fallback twice.
        receipts = srun.get("attempt_receipts") or []
        by_node = {str(item["node_id"]) for item in receipts}
        activity_rows = [row for row in activity_rows
                         if not (row["record_kind"] in {"step", "unattempted"} and not row.get("native_run_id")
                                 and row["node_id"] in by_node)]
        for row in activity_rows:
            if row["record_kind"] == "unattempted" and not row.get("native_run_id"):
                # Recovery changes the stored state at reopen, not any action time.
                row.update(started_utc="", ended_utc="", elapsed_ms=None,
                           timestamp_source="No action time recorded")
        def slot(r, result_id):
            return result_id, r["node_id"], r["iteration"], r["repetition"], r["attempt"]

        represented = {slot(row, row["native_run_id"]) for row in activity_rows if row.get("native_run_id")}
        for item in receipts:
            rid = item["run_id"]
            if slot(item, rid) in represented:
                continue
            nid = item["node_id"]
            node = nodes_map.get(nid) or {}
            meta = node_meta.get(nid) or {}
            robj = native_runs_by_id.get(rid) or {}
            unknown = bool(item["outcome_unknown"])
            activity_rows.append({
                "execution_id": sid, "scenario_name": scn_name, "scenario_revision": scn_rev,
                "execution_channel": channel_label, "is_synthetic_simulation": is_syn,
                "record_kind": "host_attempt_receipt", "sequence": item["sequence"], "node_id": nid,
                "activity": str(meta.get("label") or node.get("label") or nid), "intended_activity": "",
                "application": str(meta.get("app_name") or meta.get("app_id") or ""),
                "device": (srun.get("device_labels") or {}).get(item["actor_device_id"], item["actor_device_id"]),
                "iteration": item["iteration"], "repetition": item["repetition"], "attempt": item["attempt"],
                "attempt_id": item["receipt_id"], "execution_outcome": "inconclusive" if unknown else "runner_report_recorded",
                "outcome_status": item["disposition"], "stage": "Host admission receipt",
                "expected_end_state": "", "started_utc": item["admitted_at"], "ended_utc": item["finished_at"],
                "screenshot_captured_utc": "", "screenshot_timestamp_provenance": "",
                "timestamp_source": "Host admission and report receipt (UTC); not device action time",
                "native_puma_utc": "", "elapsed_ms": None, "runner_duration_ms": item["runner_duration_ms"],
                "practitioner_review": "Needs review" if unknown else "Not reviewed",
                "reviewed_by": "", "reviewed_utc": "", "review_note": "",
                "independent_verification": "Not independently verified",
                "partial_exception": unknown and bool(rid),
                "artefact_count": sum(1 for artefact in artefact_items if artefact["native_run_id"] == rid),
                "native_run_ref": f"R-{rid[:10].upper()}" if rid else "", "native_run_id": rid,
                "native_attempt_id": str(robj.get("attempt_id") or item["native_attempt_id"]),
                "observation_or_error": ("Execution was interrupted after admission; activity outcome is unknown."
                                         if unknown else "The saved host receipt records a runner disposition, not an independent observation."),
            })

        # Preserve activity columns, separate immutable raw receipts and linked
        # artefacts. An aggregate row is not a receipt for a particular repeat.
        summary = {e["receipt_id"]: e for g in interruption["groups"]
                   for e in g["entries"] if e["receipt_id"]}
        by_result_slot = {slot(item, item["run_id"]): item["receipt_id"] for item in receipts if item["run_id"]}
        for row in activity_rows:
            if row["record_kind"] == "excluded":
                continue
            key = (row.get("attempt_id") if row["record_kind"] == "host_attempt_receipt"
                   else by_result_slot.get(slot(row, row.get("native_run_id"))))
            entry = summary.get(key) or {}
            state = entry.get("status")
            if state not in {"returned", "stopped", "possible"}:
                unreceipted = not entry
                if row["record_kind"] == "unattempted":
                    row["record_kind"] = "step"
                if unreceipted and not row.get("native_run_id") and row["record_kind"] == "step":
                    row.update(attempt=0, attempt_id="")
                if row["practitioner_review"] == "Not applicable":
                    row["practitioner_review"] = "Not recorded"
                row.update(execution_outcome="inconclusive", outcome_status="outcome_unknown",
                           stage="No conclusive host receipt",
                           observation_or_error=entry.get("reason") or "No conclusive receipt establishes what happened in this slot.",
                           started_utc="", ended_utc="", native_puma_utc="", elapsed_ms=None, runner_duration_ms=None,
                           timestamp_source="No action time recorded")
                continue
            row.update(ended_utc=entry["reported_at"], elapsed_ms=None, runner_duration_ms=entry["runner_duration_ms"])
            if state == "possible":
                row.update(execution_outcome="inconclusive", outcome_status="outcome_unknown",
                           observation_or_error="Activity may have happened; no action outcome is established.")
            elif state == "stopped":
                row.update(execution_outcome="not_attempted", outcome_status="pre_activity_not_started",
                           observation_or_error="The host recorded a stop before dispatch.")
            else:
                row.update(execution_outcome="runner_report_recorded")
    rev_nodes = (rev_snapshot or {}).get("nodes", [])
    expectations = {
        n["id"]: str(n["assertions"].get("expected") or "")
        for n in rev_nodes if isinstance(n, dict) and isinstance(n.get("id"), str)
        and isinstance(n.get("assertions"), dict)
    } if isinstance(rev_nodes, list) and not (interruption and interruption["plan_scope"] == "not_established") else {}
    markers_by_slot: dict[tuple[str, int, int], list[dict]] = {}
    for entry in (planned_test_markers or {}).get("entries") or []:
        if not isinstance(entry, dict):
            continue
        key = (
            str(entry.get("node_id") or ""),
            int(entry.get("scenario_iteration") or 0),
            int(entry.get("action_repetition") or 0),
        )
        markers_by_slot.setdefault(key, []).append(entry)
    for row in activity_rows:
        if not row.get("expected_end_state") and row.get("node_id") in expectations:
            row["expected_end_state"] = _scrub_json_value(expectations[row["node_id"]])
        row.setdefault("native_run_id", "")
        row.setdefault("native_attempt_id", "")
        if planned_test_markers:
            matched_markers = markers_by_slot.get((
                str(row.get("node_id") or ""),
                int(row.get("iteration") or 0),
                int(row.get("repetition") or 0),
            ), [])
            row["planned_test_markers"] = "; ".join(
                f"{_scrub_text(m.get('field') or '')}: {_scrub_text(m.get('value') or '')}"
                if m.get("field") else _scrub_text(m.get("value") or "")
                for m in matched_markers
            )
        if is_syn:
            row["native_puma_utc"] = ""
            if row["record_kind"] != "host_attempt_receipt" and row["timestamp_source"] != "No action time recorded":
                row["timestamp_source"] = "Simulation host (UTC)"
            row["independent_verification"] = "Not applicable to handset outcomes"
            if fit.get("rehearsal_fixture"):
                row["practitioner_review"] = "Simulation only"
        if row["record_kind"] == "attempt" and not row["native_run_id"]:
            issues.append(f"No result was attached to attempt {row.get('attempt_id') or row['node_id']}.")
    if total_arts != verified_cnt:
        issues.append(f"{total_arts - verified_cnt} listed file(s) could not be included. See file checks.")
    if not total_arts:
        issues.append("No artefacts were available.")
    if issues and integrity_report["status"] == "verified":
        integrity_report["status"] = "degraded"
    integrity_report["issues"] = issues
    return {
        "srun_id": sid,
        "srun": srun,
        "stem": stem,
        "scenario_name": scn_name,
        "scenario_revision": scn_rev,
        "is_synthetic": is_syn,
        "channel": channel,
        "channel_label": channel_label,
        "rev_snapshot": rev_snapshot,
        "rev_saved_at": str(rev_row["saved_at"]) if rev_row else "",
        "native_runs": native_runs,
        "effective_configs": effective_configs,
        "activity_rows": activity_rows,
        "integrity_report": integrity_report,
        "verified_files": verified_files,
        "planned_test_markers": planned_test_markers,
        "markers_by_slot": markers_by_slot,
    }


_SCENARIO_CSV_HEADERS = [
    ("execution_id", "Execution ID"),
    ("sequence", "Sequence"),
    ("activity", "Activity"),
    ("application", "Application"),
    ("device", "Device"),
    ("execution_outcome", "Execution outcome"),
    ("practitioner_review", "Practitioner review"),
    ("started_utc", "Started UTC"),
    ("ended_utc", "Ended UTC"),
    ("elapsed_ms", "Total elapsed (ms)"),
    ("intended_activity", "Intended activity"),
    ("outcome_status", "Outcome detail"),
    ("stage", "Execution stage"),
    ("artefact_count", "Artefacts"),
    ("screenshot_captured_utc", "Screenshot captured UTC"),
    ("review_note", "Review note"),
    ("reviewed_by", "Reviewed by"),
    ("reviewed_utc", "Reviewed UTC"),
    ("independent_verification", "Independent verification"),
    ("scenario_name", "Scenario"),
    ("scenario_revision", "Revision"),
    ("execution_channel", "Execution channel"),
    ("is_synthetic_simulation", "Synthetic simulation"),
    ("record_kind", "Record type"),
    ("node_id", "Step ID"),
    ("iteration", "Iteration"),
    ("repetition", "Repetition"),
    ("attempt", "Attempt"),
    ("attempt_id", "Attempt ID"),
    ("expected_end_state", "Expected end state"),
    ("screenshot_timestamp_provenance", "Screenshot timestamp provenance"),
    ("timestamp_source", "Timestamp source"),
    ("native_puma_utc", "Native PUMA UTC"),
    ("runner_duration_ms", "Runner duration (ms)"),
    ("partial_exception", "Partial exception"),
    ("native_run_ref", "Run"),
    ("native_run_id", "Full result ID"),
    ("native_attempt_id", "Result attempt ID"),
    ("observation_or_error", "Observation / error"),
    ("planned_test_markers", "Planned test markers"),
]

# Excel workbook places the most important operational columns directly in Columns A–K,
# keeping "Planned test markers" last for consistent cross-format indexing.
_SCENARIO_XLSX_HEADERS = [
    ("sequence", "Sequence"),
    ("activity", "Activity"),
    ("application", "Application"),
    ("device", "Device"),
    ("execution_outcome", "Execution outcome"),
    ("practitioner_review", "Practitioner review"),
    ("started_utc", "Started UTC"),
    ("ended_utc", "Ended UTC"),
    ("elapsed_ms", "Total elapsed (ms)"),
    ("observation_or_error", "Observation / error"),
    ("intended_activity", "Intended activity"),
    ("outcome_status", "Outcome detail"),
    ("stage", "Execution stage"),
    ("artefact_count", "Artefacts"),
    ("screenshot_captured_utc", "Screenshot captured UTC"),
    ("review_note", "Review note"),
    ("reviewed_by", "Reviewed by"),
    ("reviewed_utc", "Reviewed UTC"),
    ("independent_verification", "Independent verification"),
    ("execution_id", "Execution ID"),
    ("scenario_name", "Scenario"),
    ("scenario_revision", "Revision"),
    ("execution_channel", "Execution channel"),
    ("is_synthetic_simulation", "Synthetic simulation"),
    ("record_kind", "Record type"),
    ("node_id", "Step ID"),
    ("iteration", "Iteration"),
    ("repetition", "Repetition"),
    ("attempt", "Attempt"),
    ("attempt_id", "Attempt ID"),
    ("expected_end_state", "Expected end state"),
    ("screenshot_timestamp_provenance", "Screenshot timestamp provenance"),
    ("timestamp_source", "Timestamp source"),
    ("native_puma_utc", "Native PUMA UTC"),
    ("runner_duration_ms", "Runner duration (ms)"),
    ("partial_exception", "Partial exception"),
    ("native_run_ref", "Run"),
    ("native_run_id", "Full result ID"),
    ("native_attempt_id", "Result attempt ID"),
    ("planned_test_markers", "Planned test markers"),
]


def _format_marker_cell(row: dict, markers_by_slot: dict[tuple[str, int, int], list[dict]] | None) -> str:
    if markers_by_slot:
        matched = markers_by_slot.get((
            str(row.get("node_id") or ""),
            int(row.get("iteration") or 0),
            int(row.get("repetition") or 0),
        ), [])
        if matched:
            parts = [
                f"{_sanitize_formula_text(_scrub_text(m.get('field') or ''))}: {_sanitize_formula_text(_scrub_text(m.get('value') or ''))}"
                if m.get("field") else str(_sanitize_formula_text(_scrub_text(m.get("value") or "")))
                for m in matched
            ]
            return str(_sanitize_formula_text("; ".join(parts)))
    raw = row.get("planned_test_markers")
    return str(_sanitize_formula_text(_scrub_text(raw))) if isinstance(raw, str) and raw else ""


def _format_csv_timestamp(raw_val: object, canonical_tz: str) -> str:
    raw = str(raw_val or "").strip()
    if not raw:
        return ""
    if canonical_tz != "UTC":
        return canvas_tz.format_timestamp(raw, canonical_tz)
    candidate = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        return raw
    converted, _, _ = canvas_tz.convert_utc_datetime(parsed, "UTC")
    return f"{converted.strftime('%d/%m/%Y %H:%M:%S')}.{converted.microsecond // 1000:03d} UTC"


def _scenario_csv_bytes_from_ctx(ctx: dict, tz_name: str = "UTC") -> bytes:
    canonical_tz = canvas_tz.normalize_timezone(tz_name, default="UTC")
    headers = _scenario_headers_for_tz(canonical_tz)
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow([hdr for _, hdr in headers])
    markers_by_slot = ctx.get("markers_by_slot")
    for row in ctx["activity_rows"]:
        vals = []
        for key, _ in headers:
            if key == "planned_test_markers":
                vals.append(_clean_csv_text(_format_marker_cell(row, markers_by_slot)))
                continue
            v = row.get(key)
            if isinstance(v, bool):
                vals.append("Yes" if v else "No")
            elif v is None:
                vals.append("")
            elif isinstance(v, (int, float)):
                vals.append(v)
            elif key in _CSV_TIMESTAMP_KEYS and str(v).strip():
                vals.append(_clean_csv_text(_format_csv_timestamp(v, canonical_tz)))
            else:
                vals.append(_clean_csv_text(v))
        writer.writerow(vals)
    return buf.getvalue().encode("utf-8-sig")


def make_scenario_run_csv(srun_id: str, tz_name: str = "UTC") -> tuple[str, bytes]:
    """Export all activities, attempts, reviews, and exclusions for one scenario execution as CSV."""
    canonical_tz = canvas_tz.normalize_timezone(tz_name, default="UTC")
    ctx = _collect_scenario_run_export_context(srun_id)
    return f"{ctx['stem']}-activities.csv", _scenario_csv_bytes_from_ctx(ctx, tz_name=canonical_tz)


def _host_attempt_receipts(srun: dict) -> list[dict]:
    """Separate admission records from claimed observations; omit local file locators."""
    return [{key: value for key, value in receipt.items() if key not in {"output_key", "handset_checks"}}
            for receipt in srun.get("attempt_receipts", [])]


def _phone_observation_rows(srun: dict) -> list[dict]:
    """One row per observed phone and exact host receipt, including explicit unknowns."""
    if srun.get("execution_channel") != "physical":
        return []
    out = []
    for receipt in srun.get("attempt_receipts", ()):
        fields = ("receipt_id", "node_id", "iteration", "repetition", "attempt")
        for check in receipt.get("handset_checks", ()):
            out.append({**{k:receipt[k] for k in fields}, "scenario_run_id":srun["id"],
                        **_scrub_json_value({k:v for k,v in check.items() if k not in {"can_record","previous_id"}})})
    return out


def _scenario_jsonl_bytes_from_ctx(ctx: dict) -> bytes:
    lines = []
    for row in ctx["activity_rows"]:
        payload = {"schema_version": "puma-canvas-execution-record-v1", **row}
        lines.append(json.dumps(payload, ensure_ascii=False, allow_nan=False) + "\n")
    return "".join(lines).encode("utf-8")


def make_scenario_run_jsonl(srun_id: str) -> tuple[str, bytes]:
    """Export all activities, attempts, reviews, and exclusions for one scenario execution as JSONL."""
    ctx = _collect_scenario_run_export_context(srun_id)
    return f"{ctx['stem']}-activities.jsonl", _scenario_jsonl_bytes_from_ctx(ctx)


def _scenario_xlsx_bytes_from_ctx(ctx: dict, tz_name: str = "UTC") -> bytes:
    canonical_tz = canvas_tz.normalize_timezone(tz_name, default="UTC")
    headers = _scenario_headers_for_tz(canonical_tz, base=_SCENARIO_XLSX_HEADERS)
    date_headers = [hdr for key, hdr in headers if key in _CSV_TIMESTAMP_KEYS]
    srun = ctx["srun"]
    rc = srun.get("review_counts") or {}
    oc = srun.get("outcome_counts") or {}
    view = srun.get("interruption_review")
    integ = ctx["integrity_report"]
    planned_markers = ctx.get("planned_test_markers") if isinstance(ctx.get("planned_test_markers"), dict) else None
    marker_entries = [m for m in (planned_markers or {}).get("entries") or [] if isinstance(m, dict)]
    markers_by_slot = ctx.get("markers_by_slot")
    started_display = canvas_tz.format_timestamp(str(srun.get("started_at") or ""), canonical_tz)
    ended_display = canvas_tz.format_timestamp(str(srun.get("ended_at") or ""), canonical_tz)
    summary_rows = [
        ("Scenario", ctx["scenario_name"]),
        ("Execution state", "Interrupted · review required" if view else str(srun.get("state") or "")),
        ("Verification status", str(srun.get("verification_status") or "")),
        ("Review summary", str(srun.get("review_summary") or "")),
        *([("Display timezone", canonical_tz)] if canonical_tz != "UTC" else []),
        ("Started UTC" if canonical_tz == "UTC" else f"Started ({canonical_tz})", started_display),
        ("Ended UTC" if canonical_tz == "UTC" else f"Ended ({canonical_tz})", ended_display),
        *([
            ("Interruption detected UTC" if canonical_tz == "UTC" else f"Interruption detected ({canonical_tz})",
             canvas_tz.format_timestamp(str(view["recovery_detected_at"]), canonical_tz)),
            ("Summary basis", "Host receipts only. Detection does not show when an action ended or whether it ran."),
            ("Host receipts: runner returned", view["summary"]["receipt_outcomes"]["returned"]),
            ("Host receipts: stopped before dispatch", view["summary"]["receipt_outcomes"]["stopped"]),
            ("Host receipts: activity may have happened", view["summary"]["receipt_outcomes"]["possible"]),
            ("Host receipts: outcome unknown", view["summary"]["receipt_outcomes"]["unknown"]),
            ("Planned slots without a matching receipt", (gaps if (gaps := view["summary"]["planned_slots_without_receipt"]) is not None
                                                else "Plan scope not established")),
        ] if view else [
            ("Planned steps", int(srun.get("planned_total") or 0)),
            ("Passed steps", int(oc.get("passed") or 0)),
            ("Failed steps", int(oc.get("failed") or 0)),
            ("Inconclusive steps", int(oc.get("inconclusive") or 0)),
            ("Not attempted / skipped", int(oc.get("not_attempted", 0) + oc.get("skipped", 0) + oc.get("cancelled", 0))),
            ("Pending / in progress", int(oc.get("pending", 0) + oc.get("running", 0))),
            ("Excluded steps", len(srun.get("excluded_nodes") or [])),
        ]),
        ("Practitioner confirmed", int(rc.get("confirmed") or 0)),
        ("Practitioner rejected", int(rc.get("contradicted") or 0)),
        ("Practitioner awaiting review", int(rc.get("awaiting_review") or 0)),
        ("Independently verified", int(rc.get("independently_verified") or 0)),
        ("Evidence integrity", str(integ["status"])),
        ("Verified artefacts", int(integ["verified_count"])),
        ("Missing artefacts", int(integ["missing_count"])),
        ("Corrupted / mismatched artefacts", int(integ["hash_mismatch_count"])),
        ("Integrity exceptions", "; ".join(integ.get("issues", [])) or "None reported"),
        *([("Planned test markers", len(marker_entries))] if planned_markers else []),
        ("Execution ID", ctx["srun_id"]),
        ("Scenario revision", f"r{ctx['scenario_revision']}"),
        ("Historical scenario state", (
            "Deleted after run" if srun.get("scenario_deleted")
            else ("Modified since run" if srun.get("is_historical_revision") else "Current revision")
        )),
        ("Execution mode", str(srun.get("execution_mode") or "complete")),
        ("Execution channel", ctx["channel_label"]),
        ("Timestamp source", "Host clock (UTC)" if canonical_tz == "UTC" else f"Host clock (UTC, displayed in {canonical_tz})"),
        ("Synthetic simulation", "Yes" if ctx["is_synthetic"] else "No"),
        ("Canvas at execution", str((srun.get("fitness") or {}).get("canvas_build") or "Not recorded")),
        ("Canvas source at execution", str((srun.get("fitness") or {}).get("canvas_source_commit") or "Not recorded")),
    ]
    tz_caption = "Host clock UTC" if canonical_tz == "UTC" else f"Displayed in {canonical_tz} · source Host clock UTC"
    sheets: list[dict] = [
        {
            "name": "Execution summary",
            "subtitle": f"{ctx['scenario_name']} (r{ctx['scenario_revision']}) · {ctx['channel_label']} · {tz_caption}",
            "columns": ["Field", "Value"],
            "widths": [220, 420],
            "rows": [[_sanitize_formula_text(k), _sanitize_formula_text(v)] for k, v in summary_rows],
        },
        {
            "name": "Activities & attempts",
            "subtitle": f"Per-activity attempts, repetitions, practitioner reviews, and exclusions ({tz_caption}).",
            "columns": [hdr for _, hdr in headers],
            "widths": [150] * len(headers),
            "numberColumns": [
                "Revision",
                "Sequence",
                "Iteration",
                "Repetition",
                "Attempt",
                "Total elapsed (ms)",
                "Runner duration (ms)",
                "Artefacts",
            ],
            "dateColumns": date_headers,
            "rows": [
                [
                    _format_marker_cell(row, markers_by_slot) if k == "planned_test_markers"
                    else (("Yes" if row.get(k) else "No") if isinstance(row.get(k), bool)
                          else ("" if row.get(k) is None else (row.get(k) if isinstance(row.get(k), (int, float)) else _sanitize_formula_text(row.get(k)))))
                    for k, _ in headers
                ]
                for row in ctx["activity_rows"]
            ],
        },
    ]
    if marker_entries:
        replay_of = planned_markers.get("replay_of") if isinstance(planned_markers.get("replay_of"), dict) else {}
        plan_sha = _sanitize_formula_text(_scrub_text(planned_markers.get("plan_sha256") or ""))
        replay_run = _sanitize_formula_text(_scrub_text(replay_of.get("run_id") or ""))
        manifest_sha = _sanitize_formula_text(_scrub_text(planned_markers.get("manifest_sha256") or ""))
        sheets.append({
            "name": "Planned test markers",
            "subtitle": "Planned inputs, not evidence of execution, observation, delivery, or recovery.",
            "columns": [
                "Node ID",
                "Iteration",
                "Repetition",
                "Field",
                "Kind",
                "Planned marker value",
                "Plan SHA-256",
                "Replay of run ID",
                "Manifest SHA-256",
            ],
            "widths": [160, 90, 95, 140, 100, 260, 320, 180, 320],
            "numberColumns": ["Iteration", "Repetition"],
            "rows": [
                [
                    _sanitize_formula_text(_scrub_text(m.get("node_id") or "")),
                    int(m.get("scenario_iteration") or 0),
                    int(m.get("action_repetition") or 0),
                    _sanitize_formula_text(_scrub_text(m.get("field") or "")),
                    _sanitize_formula_text(_scrub_text(m.get("kind") or "")),
                    _sanitize_formula_text(_scrub_text(m.get("value") or "")),
                    plan_sha,
                    replay_run,
                    manifest_sha,
                ]
                for m in marker_entries
            ],
        })
    if ctx["native_runs"]:
        sheets.extend(sheets_for(ctx["native_runs"], tz_name=canonical_tz))
    return _render_sheets_to_xlsx(sheets, tz_name=canonical_tz)


def make_scenario_run_workbook(srun_id: str, tz_name: str = "UTC") -> tuple[str, bytes]:
    """Export one scenario execution as a multi-sheet XLSX workbook without requiring Recorder."""
    canonical_tz = canvas_tz.normalize_timezone(tz_name, default="UTC")
    ctx = _collect_scenario_run_export_context(srun_id)
    return f"{ctx['stem']}-report.xlsx", _scenario_xlsx_bytes_from_ctx(ctx, tz_name=canonical_tz)


def _scenario_manifest_dict_from_ctx(ctx: dict) -> dict:
    srun = ctx["srun"]
    native_manifests = [_scrub_json_value(_recorded_run_fields(robj)["run"]) for robj in ctx["native_runs"]]
    reserved_markers = ctx.get("planned_test_markers")
    fit = srun.get("fitness") or {}
    return {
        "schema_version": "puma-canvas-execution-manifest-v1",
        **({"planned_test_markers": reserved_markers} if reserved_markers else {}),
        "export_build": wb.CANVAS_BUILD,
        "export_source_commit": wb.CANVAS_SOURCE_COMMIT,
        "exported_at": wb.now(),
        "scope": "scenario_run",
        "execution": {
            "id": ctx["srun_id"],
            "canvas_build": fit.get("canvas_build") or "",
            "canvas_source_commit": fit.get("canvas_source_commit") or "",
            "rehearsal_fixture": fit.get("rehearsal_fixture") or "",
            "fingerprint": fit.get("fingerprint") or "",
            "scenario_id": srun["scenario_id"],
            "scenario_name": ctx["scenario_name"],
            "scenario_revision": ctx["scenario_revision"],
            "scenario_current_revision": srun.get("scenario_current_revision"),
            "scenario_deleted": bool(srun.get("scenario_deleted")),
            "is_historical_revision": bool(srun.get("is_historical_revision")),
            "scenario_revision_saved_at": ctx["rev_saved_at"],
            "execution_mode": str(srun.get("execution_mode") or "complete"),
            "execution_channel": ctx["channel"],
            "is_synthetic_simulation": ctx["is_synthetic"],
            "state": str(srun.get("state") or ""),
            "verification_status": str(srun.get("verification_status") or ""),
            "review_status": str(srun.get("review_status") or ""),
            "review_summary": str(srun.get("review_summary") or ""),
            "review_counts": srun.get("review_counts") or {},
            "outcome_counts": srun.get("outcome_counts") or {},
            **({
                "outcome_counts_scope": srun["outcome_counts_scope"],
                "recovery_state": "interrupted",
                "recovery_detected_at": srun["recovery_detected_at"],
            } if srun.get("interruption_review") else {}),
            "started_at": str(srun.get("started_at") or ""),
            "ended_at": str(srun.get("ended_at") or ""),
            "total_elapsed_ms": srun.get("total_elapsed_ms"),
            "timestamp_source": "Host clock (UTC)",
            "summary": _scrub_text(srun.get("summary") or ""),
            "excluded_node_ids": srun.get("excluded_node_ids") or [],
            "unattempted_node_ids": srun.get("unattempted_node_ids") or [],
        },
        "effective_configuration": ctx["effective_configs"],
        "scenario_definition_snapshot": ctx["rev_snapshot"],
        "activities": ctx["activity_rows"],
        "phone_observations": _phone_observation_rows(srun),
        **({"interruption_review": _scrub_json_value(srun["interruption_review"])} if srun.get("interruption_review") else {}),
        "host_attempt_receipts": _host_attempt_receipts(srun),
        "host_attempt_receipt_scope": srun.get("attempt_receipt_scope", ""),
        "parallel_host_timing": (srun.get("fitness") or {}).get("parallel_timing"),
        "native_runs": native_manifests,
        "evidence_integrity": ctx["integrity_report"],
    }


def make_scenario_run_manifest(srun_id: str) -> tuple[str, dict]:
    """Export a secret-scrubbed, recorder-independent JSON execution manifest for one run."""
    ctx = _collect_scenario_run_export_context(srun_id)
    return f"{ctx['stem']}-manifest.json", _scenario_manifest_dict_from_ctx(ctx)


def _integrity_notes_bytes(ctx: dict) -> bytes | None:
    integ = ctx["integrity_report"]
    issues = [it for it in integ["items"] if it["status"] != "verified"]
    if not issues and not integ.get("issues"):
        return None
    lines = [
        f"PUMA Canvas Evidence Integrity Notice ({ctx['srun_id']})",
        f"Exported UTC: {wb.now()}",
        f"Status: {integ['status']}",
        f"Verified artefacts included: {integ['verified_count']} / {integ['total_artefacts']}",
        "",
        *integ.get("issues", []),
        "Limit: 64 MiB per artefact and 256 MiB combined. Larger files stay at source.",
        "Withheld or degraded artefacts (never packaged as verified evidence):",
    ]
    for it in issues:
        lines.append(
            f"- [{it['status']}] {it['run_ref']} artefact #{it['index']} ({it['kind']}: {it['filename']}) "
            f"expected={it['expected_sha256'] or 'none'} actual={it['actual_sha256'] or 'unavailable'}"
        )
    return ("\n".join(lines) + "\n").encode("utf-8")


def _write_deterministic_zip(entries: list[tuple[str, bytes]]) -> bytes:
    """Write a ZIP archive with safe POSIX paths and SHA256SUMS.txt covering every file."""
    buf = io.BytesIO()
    sha_lines: list[str] = []
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arc_path, payload in sorted(entries, key=lambda pair: pair[0]):
            clean_arc = arc_path.replace("\\", "/").lstrip("/")
            if ".." in clean_arc.split("/") or ":" in clean_arc:
                raise ValueError(f"Unsafe archive path rejected: {arc_path}")
            zf.writestr(clean_arc, payload)
            digest = hashlib.sha256(payload).hexdigest().lower()
            sha_lines.append(f"{digest}  {clean_arc}")
        zf.writestr("SHA256SUMS.txt", ("\n".join(sha_lines) + ("\n" if sha_lines else "")).encode("utf-8"))
    return buf.getvalue()


def _package_entries_from_ctx(ctx: dict, *, include_csv: bool = True, include_xlsx: bool = True,
                              include_jsonl: bool = True, include_manifest: bool = True,
                              include_artefacts: bool = True, tz_name: str = "UTC") -> list[tuple[str, bytes]]:
    canonical_tz = canvas_tz.normalize_timezone(tz_name, default="UTC")
    entries: list[tuple[str, bytes]] = []
    if include_manifest:
        manifest = _scenario_manifest_dict_from_ctx(ctx)
        manifest_bytes = json.dumps(manifest, indent=2, ensure_ascii=False, allow_nan=False).encode("utf-8")
        entries.append(("manifest.json", manifest_bytes))
        if include_artefacts:
            entries.append(("OPEN-FIRST.html", run_review.render(manifest, tz_name=canonical_tz)))
    if include_csv:
        entries.append(("activities.csv", _scenario_csv_bytes_from_ctx(ctx, tz_name=canonical_tz)))
    if include_jsonl:
        entries.append(("activities.jsonl", _scenario_jsonl_bytes_from_ctx(ctx)))
        host_attempts = _host_attempt_receipts(ctx["srun"])
        if host_attempts:
            lines = [json.dumps({"schema_version": "puma-canvas-host-attempt-v1", **receipt},
                                ensure_ascii=False, allow_nan=False) + "\n" for receipt in host_attempts]
            entries.append(("host-attempts.jsonl", "".join(lines).encode("utf-8")))
        checks = _phone_observation_rows(ctx["srun"])
        if checks:
            rows = [json.dumps({"schema_version":"canvas.phone-observation/1",**check},
                               ensure_ascii=False,allow_nan=False)+"\n" for check in checks]
            entries.append(("phone-observations.jsonl","".join(rows).encode("utf-8")))
    if include_xlsx:
        entries.append(("execution-report.xlsx", _scenario_xlsx_bytes_from_ctx(ctx, tz_name=canonical_tz)))
    if include_artefacts:
        if ctx["rev_snapshot"] is not None:
            entries.append(("scenario-revision.json", json.dumps(ctx["rev_snapshot"], indent=2, ensure_ascii=False).encode("utf-8")))
        for arc_path, data, _digest in ctx["verified_files"]:
            entries.append((arc_path, data))
        notes = _integrity_notes_bytes(ctx)
        if notes is not None:
            entries.append(("INTEGRITY_NOTES.txt", notes))
    return entries


def make_scenario_run_evidence_package(srun_id: str, tz_name: str = "UTC") -> tuple[str, bytes]:
    """Build a self-contained ZIP evidence package with SHA256SUMS.txt for one execution."""
    canonical_tz = canvas_tz.normalize_timezone(tz_name, default="UTC")
    ctx = _collect_scenario_run_export_context(srun_id)
    entries = _package_entries_from_ctx(ctx, tz_name=canonical_tz)
    return f"{ctx['stem']}-evidence-package.zip", _write_deterministic_zip(entries)


def make_scenario_run_export_bundle(srun_id: str, formats: list[str], tz_name: str = "UTC") -> tuple[str, str, bytes]:
    """Export one selected execution in 1 requested format or a multi-format SHA-256 ZIP bundle."""
    canonical_tz = canvas_tz.normalize_timezone(tz_name, default="UTC")
    if not isinstance(formats, list) or not formats:
        raise ValueError("Select at least one export format.")
    deduped: list[str] = []
    for raw in formats:
        if not isinstance(raw, str) or raw.strip().lower() not in _EXPORT_FORMAT_KEYS:
            raise ValueError(f"Unsupported export format: {raw!r}")
        key = raw.strip().lower()
        if key not in deduped:
            deduped.append(key)

    ctx = _collect_scenario_run_export_context(srun_id)
    if len(deduped) == 1:
        fmt = deduped[0]
        if fmt == "csv":
            return f"{ctx['stem']}-activities.csv", "text/csv; charset=utf-8", _scenario_csv_bytes_from_ctx(ctx, tz_name=canonical_tz)
        if fmt == "jsonl":
            return f"{ctx['stem']}-activities.jsonl", "application/x-ndjson; charset=utf-8", _scenario_jsonl_bytes_from_ctx(ctx)
        if fmt == "xlsx":
            return (
                f"{ctx['stem']}-report.xlsx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                _scenario_xlsx_bytes_from_ctx(ctx, tz_name=canonical_tz),
            )
        if fmt == "manifest":
            manifest_bytes = json.dumps(_scenario_manifest_dict_from_ctx(ctx), indent=2, ensure_ascii=False).encode("utf-8")
            return f"{ctx['stem']}-manifest.json", "application/json; charset=utf-8", manifest_bytes
        entries = _package_entries_from_ctx(ctx, tz_name=canonical_tz)
        return f"{ctx['stem']}-evidence-package.zip", "application/zip", _write_deterministic_zip(entries)

    has_pkg = "package" in deduped
    entries = _package_entries_from_ctx(
        ctx,
        include_csv=has_pkg or ("csv" in deduped),
        include_xlsx=has_pkg or ("xlsx" in deduped),
        include_jsonl=has_pkg or ("jsonl" in deduped),
        include_manifest=has_pkg or ("manifest" in deduped),
        include_artefacts=has_pkg,
        tz_name=canonical_tz,
    )
    return f"{ctx['stem']}-export-bundle.zip", "application/zip", _write_deterministic_zip(entries)


def make_native_artifact_download(run_id: str, index: int) -> tuple[str, str, bytes]:
    """Load and SHA-256-verify a single registered native artefact for safe download."""
    if not isinstance(run_id, str) or not run_id.strip():
        raise ValueError("Run ID is required.")
    if index < 0:
        raise ValueError("Invalid artefact index.")
    artifacts = wb.get_run(run_id.strip()).get("artifacts") or []
    if not 0 <= index < len(artifacts):
        raise LookupError("Artefact not found.")
    art = artifacts[index]
    fpath = Path(str(art.get("path") or ""))
    if not fpath.is_file():
        raise LookupError("The registered artefact file is unavailable on disk.")
    if fpath.stat().st_size > _ARCHIVE_MAX_FILE_BYTES:
        raise ValueError("Artefact exceeds maximum downloadable size.")
    data = fpath.read_bytes()
    expected_sha = str(art.get("sha256") or "").strip().lower()
    if not expected_sha or hashlib.sha256(data).hexdigest().lower() != expected_sha:
        raise ValueError("Artefact SHA-256 integrity verification failed.")
    safe_name = _safe_archive_component(art.get("name") or fpath.name, fallback=f"artefact-{index}")
    guessed, _ = mimetypes.guess_type(safe_name)
    mime = guessed or "application/octet-stream"
    if mime.startswith("text/"):
        mime = f"{mime}; charset=utf-8"
    return safe_name, mime, data
