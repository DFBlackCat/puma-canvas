"""Build secret-scrubbed Excel workbooks and JSON manifests from normalized PUMA Canvas records."""

import csv
import hashlib
import html
import io
import json
import logging
import mimetypes
import os
import re
import tempfile
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import action_catalog
import evidence
import farm_domain
import run_review
import workbench as wb
from puma_canvas import timezones as canvas_tz

_LOG = logging.getLogger(__name__)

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
                  "INCONCLUSIVE": "Awaiting review", "UNKNOWN": "Unreported", "RUNNING": "Started", "PENDING": "Pending"}
VERIF_LABELS = {
    "confirmed": "Confirmed", "contradicted": "Contradicted", "not_checked": "Not checked",
    "inconclusive": "Inconclusive", "not_applicable": "Not applicable",
}
GTL_STAGES = {"INTENDED", "ATTEMPTED", "OBSERVED", "VERIFIED", "FAILED", "Executing", "Executed"}


_HOST_PATH_RE = re.compile(
    r"(?:(?<![A-Za-z0-9])[A-Za-z]:\\[^\s\"',;|)]+|\\\\[^\s\"',;|)]+|(?<![A-Za-z0-9:/._-])/(?:Users|home|var|tmp|opt|Applications|Volumes|private/var)/[^\s\"',;|)]+)",
    re.I,
)
_BEARER_HEADER_RE = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}")
_KV_SECRET_RE = re.compile(
    r"(?i)(password|passcode|passwd|otp|secret|bearer|token|api_?key|authorization|cookie|credential|private_?key|access_?token|refresh_?token|xcode_?org_?id|development_?team|team_?id|appium:xcodeOrgId)\s*[:=]"
)
_IOS_MODERN_UDID_RE = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{8}-[0-9A-Fa-f]{16}(?![0-9A-Fa-f])")
_IOS_LEGACY_UDID_RE = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{40}(?![0-9A-Fa-f])")
_UUID_RE = re.compile(
    r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}(?![0-9A-Fa-f])"
)
_IPV4_OCTET = r"(?:25[0-5]|2[0-4]\d|1?\d?\d)"
_LAN_IPV4_RE = re.compile(
    rf"(?<![0-9.])(?:10\.{_IPV4_OCTET}\.{_IPV4_OCTET}\.{_IPV4_OCTET}|"
    rf"172\.(?:1[6-9]|2\d|3[01])\.{_IPV4_OCTET}\.{_IPV4_OCTET}|"
    rf"192\.168\.{_IPV4_OCTET}\.{_IPV4_OCTET}|"
    rf"169\.254\.{_IPV4_OCTET}\.{_IPV4_OCTET})(?![0-9.])"
)
_IMEI_CANDIDATE_RE = re.compile(r"(?<!\d)(\d{15})(?!\d)")
_IMEI_KV_RE = re.compile(r"""(?i)\b(imei(?:_?2)?)\s*([:=]\s*)["']?\d{14,16}["']?""")
_PHONE_KV_RE = re.compile(
    r"""(?i)\b(phone[_ -]?number(?:_?2)?|msisdn|mobile[_ -]?number)\s*([:=]\s*)["']?\+?[0-9][0-9 ()-]{6,20}[0-9]["']?"""
)
_HW_SERIAL_KV_RE = re.compile(
    r"""(?i)\b(hardware[_ -]?serial|serial[_ -]?number)\s*([:=]\s*)["']?[A-Za-z0-9._-]{4,40}["']?"""
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_TEAM_ID_KV_RE = re.compile(
    r"""(?i)\b(DEVELOPMENT_TEAM|team[_ -]?id|team|xcode[_ -]?org[_ -]?id|appium:xcodeOrgId)\s*([:=]\s*|\s+)["']?(?=[A-Z0-9]{6,}\b)[A-Z0-9]{6,16}["']?"""
)
_SIGNING_IDENTITY_RE = re.compile(
    r"(?i)\b(?:Apple\s+(?:Development|Distribution)|iPhone\s+(?:Developer|Distribution))\s*:[^\r\n\"';]*(?:\([A-Z0-9]{10}\))?"
)
_HASH_LIKE_KEY_RE = re.compile(r"(?:sha256|digest|hash|commit|revision|fingerprint|ledger)", re.I)
_IDENTITY_KEY_SKIP_UUID_RE = re.compile(
    r"^(?:id|entry_id|root_entry_id|supersedes_entry_id|amends_entry_id|related_entry_id|"
    r"scenario_id|scenario_run_id|parent_scenario_run_id|run_id|native_run_id|attempt_id|"
    r"native_attempt_id|session_id|correlation_id|device_id|counterparty_device_id|"
    r"device_epoch_id|epoch_id|farm_device_id|canvas_device_id|intervention_id|node_id|"
    r"recovery_of_node_id|skipped_by_node_id|observation_id|root_observation_id|review_id|"
    r"checkpoint_id|target_id|snapshot_id|event_id|remembered_exception_id)$",
    re.I,
)


def _is_luhn_valid(digits: str) -> bool:
    if len(digits) != 15 or not digits.isdigit():
        return False
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        num = ord(ch) - 48
        if idx % 2 == 1:
            num *= 2
            if num > 9:
                num -= 9
        total += num
    return total % 10 == 0


def _redact_luhn_imei(match: re.Match[str]) -> str:
    candidate = match.group(1)
    return "<IMEI_REDACTED>" if _is_luhn_valid(candidate) else candidate


def _scrub_text(value: object, *, _skip_legacy_udid: bool = False, _skip_uuid: bool = False) -> str:
    if value is None or value == "":
        return ""
    text = value if isinstance(value, str) else str(value)
    if not text:
        return ""
    env_team = str(os.environ.get("PUMA_IOS_XCODE_ORG_ID") or "").strip()
    has_env_team = bool(len(env_team) >= 6 and env_team.lower() in text.lower())
    has_sep = (":" in text) or ("=" in text)
    has_slash = ("\\" in text) or ("/" in text)
    has_dot = "." in text
    has_dash = "-" in text
    has_digits = any(ch.isdigit() for ch in text)
    has_udid_hint = (has_dash and len(text) >= 25) or (not _skip_legacy_udid and len(text) >= 40)
    has_ip_hint = has_dot and has_digits and len(text) >= 7
    has_imei_hint = has_digits and len(text) >= 15
    if not has_sep and not has_slash and not has_env_team and not has_udid_hint and not has_ip_hint and not has_imei_hint:
        if " " not in text:
            return text
        low = text.lower()
        if "bearer" not in low and "PRIVATE KEY" not in text and "apple " not in low and "iphone " not in low and "team" not in low:
            return text
    if (has_sep and _KV_SECRET_RE.search(text)) or ("PRIVATE KEY" in text and ("BEGIN PRIVATE KEY" in text or "BEGIN RSA PRIVATE KEY" in text)):
        return "[REDACTED]"
    if has_env_team:
        text = re.sub(re.escape(env_team), "<TEAM_ID>", text, flags=re.I)
    if "bearer" in text.lower():
        text = _BEARER_HEADER_RE.sub("Bearer [REDACTED]", text)
    if "apple " in text.lower() or "iphone " in text.lower():
        text = _SIGNING_IDENTITY_RE.sub("<SIGNING_IDENTITY>", text)
    if "team" in text.lower() or "xcode" in text.lower():
        text = _TEAM_ID_KV_RE.sub(r"\1\2<TEAM_ID>", text)
    if has_sep:
        text = _IMEI_KV_RE.sub(r"\1\2[REDACTED]", text)
        text = _PHONE_KV_RE.sub(r"\1\2[REDACTED]", text)
        text = _HW_SERIAL_KV_RE.sub(r"\1\2[REDACTED]", text)
    if has_dash:
        text = _IOS_MODERN_UDID_RE.sub("<DEVICE_ID>", text)
        if not _skip_uuid and len(text) >= 36:
            text = _UUID_RE.sub("<DEVICE_ID>", text)
    if not _skip_legacy_udid and len(text) >= 40:
        text = _IOS_LEGACY_UDID_RE.sub("<DEVICE_ID>", text)
    if has_imei_hint and not _skip_legacy_udid:
        text = _IMEI_CANDIDATE_RE.sub(_redact_luhn_imei, text)
    if has_ip_hint:
        text = _LAN_IPV4_RE.sub("<LAN_IP>", text)
    if has_slash:
        text = _HOST_PATH_RE.sub("[PATH_REDACTED]", text)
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
            else "Awaiting review" if other or not run["cases"]
            else "All checks confirmed" if obs_st == "confirmed"
            else "Returned (unconfirmed)"
        )
        version = _version(run["app_version"]) or "Version unrecorded"
        if _version(run["app_build"]):
            version += "\nBuild " + _version(run["app_build"])
        meta_obj = run.get("metadata") if isinstance(run.get("metadata"), dict) else {}
        raw_plat = str(
            run.get("platform")
            or run.get("device_platform")
            or meta_obj.get("platform")
            or meta_obj.get("device_platform")
            or ("android" if _version(run.get("android")) else "")
        ).strip().lower()
        os_ver = _version(
            run.get("device_os_version")
            or meta_obj.get("device_os_version")
            or run.get("os_version")
            or meta_obj.get("os_version")
            or ("" if raw_plat == "ios" else run.get("android") or "")
        )
        plat_names = {
            "android": "Android",
            "ios": "iOS",
            "ipados": "iPadOS",
            "macos": "macOS",
            "windows": "Windows",
            "linux": "Linux",
        }
        plat_disp = plat_names.get(raw_plat, raw_plat.capitalize() if raw_plat else "OS")
        if os_ver:
            platform = f"{plat_disp} {os_ver}"
        elif raw_plat:
            platform = f"{plat_disp} version unrecorded"
        else:
            platform = "OS version unrecorded"
        if _version(run.get("api")):
            platform += " · API " + _version(run["api"])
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
         "subtitle": f"Normalised checkpoints and recognised PUMA actions. Line numbers refer to local sources.{tz_note}",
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
    dev_platform = str(dev.get("platform") or ("synthetic" if is_syn_dev else "android")).strip().lower()
    os_ver_val = str(
        dev.get("os_version") or (dev.get("android") if dev_platform == "android" else "") or dev.get("android") or ""
    ).strip()
    if dev_platform == "android":
        os_build_val = str(dev.get("android_build") or dev.get("os_build") or "").strip()
        sec_patch_val = str(dev.get("security_patch") or "").strip()
        os_row = [
            "OS / Build / Security patch",
            f"{os_ver_val or 'Unknown'} / {os_build_val or '—'} / {sec_patch_val or '—'}",
        ]
    elif dev_platform == "ios":
        os_build_val = str(dev.get("os_build") or dev.get("build") or "").strip()
        os_row = [
            "OS / Build",
            f"{('iOS ' + os_ver_val) if os_ver_val else 'iOS version unrecorded'} / {os_build_val or '—'}",
        ]
    else:
        os_build_val = str(dev.get("os_build") or dev.get("build") or "").strip()
        os_disp = f"{dev_platform.capitalize()} {os_ver_val}" if os_ver_val else "Unrecorded"
        os_row = [
            "OS / Build",
            f"{os_disp} / {os_build_val or '—'}",
        ]
    passport_rows = [
        ["Asset ID", dev["id"]],
        ["Asset tag", dev.get("asset_tag", "")],
        ["Device label", dev.get("alias", "")],
        ["Manufacturer", dev.get("manufacturer", "") or "Unknown"],
        ["Model", dev.get("model", "") or "Unknown"],
        ["Platform", dev.get("platform") or ("synthetic" if is_syn_dev else "android")],
        ["Physical / virtual", phys_virtual_lbl],
        os_row,
        ["Connection status", dev.get("state", "unknown")],
        ["Selected lifecycle epoch", f"Lifecycle {sel_ep.get('epoch_number', 1)}: {sel_ep.get('label', '')}"],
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
        {"name": "Evidence Manifest", "subtitle": "Indexed artefacts, SHA-256 digests, and local integrity state.",
         "columns": ["Artefact ID", "Source", "Reference", "Type", "Filename / relative path",
                     "Bytes", "SHA-256", "Integrity", "Recorded UTC"],
         "widths": [130, 110, 120, 130, 220, 90, 480, 120, 190], "rows": ev_manifest_rows,
         "dateColumns": ["Recorded UTC"], "numberColumns": ["Bytes"]},
        {"name": "Changes and History", "subtitle": "Lifecycle epochs and review/regression tasks.",
         "columns": ["Category", "Title", "Detail", "Started / Created UTC", "State / Ended"],
         "widths": [120, 260, 320, 190, 220], "rows": history_rows,
         "dateColumns": ["Started / Created UTC"]},
    ]


_FORMULA_PREFIX_RE = re.compile(r"^[\s\u0009\u000a\u000d]*(?:[=+\-@]|[\uff1d\uff0b\uff0d\uff20])")
_NEWLINE_RE = re.compile(r"\r\n|\r|\n")
_SAFE_FIRST_SKIP = frozenset("=+-@\t\r\n \uff1d\uff0b\uff0d\uff20")


def _sanitize_formula_text(value: object) -> object:
    if not isinstance(value, str):
        return value
    if not value:
        return value
    ch = value[0]
    if ch.isascii() and ch not in _SAFE_FIRST_SKIP:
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
    if value is None or value == "":
        return ""
    text = value if isinstance(value, str) else str(value)
    if "\n" in text or "\r" in text:
        text = _NEWLINE_RE.sub(" | ", text)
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
        "needs review", "review here or in journal", "needs_review", "inconclusive", "review required",
        "completed_with_review", "interrupted · review required", "interrupted",
        "degraded", "partial", "blocked", "warning", "mismatch",
        "uncertain_outcome", "awaiting review", "awaiting_intervention", "awaiting intervention",
    } or "review" in raw or "degraded" in raw or "inconclusive" in raw or "intervention" in raw:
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
        "operator_skipped", "dependency_skipped", "operator_unresolved",
    }:
        return ("FFF1F5F9", "FF475569")
    return None


def _render_sheets_to_xlsx_xlsxwriter(sheets: list[dict], tz_name: str = "UTC") -> bytes:
    """Fallback styled multi-sheet XLSX renderer using xlsxwriter when openpyxl is unavailable."""
    try:
        import xlsxwriter
    except ImportError as exc:
        raise RuntimeError(
            "XLSX export requires optional dependency 'openpyxl' or 'xlsxwriter'; "
            "CSV, JSONL, HTML dossier, and manifest exports work without Excel libraries."
        ) from exc

    canonical_tz = canvas_tz.normalize_timezone(tz_name, default="UTC")
    date_num_fmt = canvas_tz.excel_date_number_format(canonical_tz)
    font_name = "Segoe UI"
    border_color = "#CBD5E1"
    base_b = {"border": 1, "border_color": border_color, "font_name": font_name, "font_size": 10, "font_color": "#0F172A"}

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
            return "#1E3A8A"
        if "activit" in low:
            return "#2563EB"
        if "marker" in low:
            return "#0F766E"
        return "#475569"

    def safe_str(val: object) -> str:
        txt = str(_sanitize_formula_text("" if val is None else str(val)))
        if len(txt) > _XLSX_MAX_CELL_CHARS:
            return txt[: _XLSX_MAX_CELL_CHARS - len(_XLSX_TRUNC_SUFFIX)] + _XLSX_TRUNC_SUFFIX
        return txt

    output = io.BytesIO()
    book = xlsxwriter.Workbook(
        output,
        {
            "in_memory": True,
            "strings_to_formulas": False,
            "strings_to_urls": False,
            "strings_to_numbers": False,
            "nan_inf_to_errors": True,
        },
    )
    fmt_title = book.add_format({
        "font_name": font_name, "font_size": 14, "bold": True, "font_color": "#FFFFFF",
        "bg_color": "#0F172A", "align": "left", "valign": "vcenter", "indent": 1,
    })
    fmt_caption = book.add_format({
        "font_name": font_name, "font_size": 10, "italic": True, "font_color": "#334155",
        "bg_color": "#EFF6FF", "align": "left", "valign": "vcenter", "indent": 1,
        "text_wrap": True, "bottom": 2, "bottom_color": "#2563EB",
    })
    fmt_hdr = book.add_format({
        "font_name": font_name, "font_size": 10.5, "bold": True, "font_color": "#FFFFFF",
        "bg_color": "#1E3A5F", "align": "left", "valign": "vcenter", "text_wrap": True,
        "left": 1, "right": 1, "top": 1, "bottom": 2, "border_color": border_color,
        "bottom_color": "#0F172A",
    })
    fmt_hdr2 = book.add_format({
        "font_name": font_name, "font_size": 10.5, "bold": True, "font_color": "#FFFFFF",
        "bg_color": "#334155", "align": "left", "valign": "vcenter", "text_wrap": True,
        "left": 1, "right": 1, "top": 1, "bottom": 2, "border_color": border_color,
        "bottom_color": "#0F172A",
    })
    fmt_key = book.add_format({
        **base_b, "bold": True, "font_color": "#1E293B", "bg_color": "#F1F5F9",
        "align": "left", "valign": "vcenter", "text_wrap": True,
    })
    fmt_text = (
        book.add_format({**base_b, "bg_color": "#FFFFFF", "align": "left", "valign": "vcenter", "text_wrap": True, "num_format": "@"}),
        book.add_format({**base_b, "bg_color": "#F8FAFC", "align": "left", "valign": "vcenter", "text_wrap": True, "num_format": "@"}),
    )
    fmt_date = (
        book.add_format({**base_b, "bg_color": "#FFFFFF", "align": "left", "valign": "vcenter", "num_format": date_num_fmt}),
        book.add_format({**base_b, "bg_color": "#F8FAFC", "align": "left", "valign": "vcenter", "num_format": date_num_fmt}),
    )
    fmt_num = (
        book.add_format({**base_b, "bg_color": "#FFFFFF", "align": "right", "valign": "vcenter", "num_format": "#,##0"}),
        book.add_format({**base_b, "bg_color": "#F8FAFC", "align": "right", "valign": "vcenter", "num_format": "#,##0"}),
    )
    badge_cache: dict[tuple[str, str, bool], object] = {}

    def get_badge_fmt(bg_argb: str, fg_argb: str, centered: bool):
        bg_hex = _xlsx_argb_to_rgb(bg_argb)
        fg_hex = _xlsx_argb_to_rgb(fg_argb)
        ck = (bg_hex, fg_hex, centered)
        fmt = badge_cache.get(ck)
        if fmt is None:
            fmt = book.add_format({
                **base_b, "bold": True, "bg_color": bg_hex, "font_color": fg_hex,
                "align": "center" if centered else "left", "valign": "vcenter",
                "text_wrap": True, "num_format": "@",
            })
            badge_cache[ck] = fmt
        return fmt

    for sheet in sheets:
        spec = _typed_sheet(sheet, tz_name=canonical_tz)
        ws = book.add_worksheet(spec["name"][:31])
        ws.set_tab_color(sheet_tab_color(spec["name"]))
        cols = spec["columns"]
        numbers = set(spec["numberColumns"])
        date_col_set = set(spec["dateColumns"])
        color_column = spec.get("colorColumn")
        is_summary = spec["name"].lower() == "execution summary"
        is_activities = spec["name"].lower() == "activities & attempts"

        ws.freeze_panes(4, 0)
        ws.hide_gridlines(2)
        ws.set_row(0, 32)
        ws.set_row(1, 24)
        ws.set_row(2, 8)
        ws.set_row(3, 28)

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

        for idx, width_chars in enumerate(col_widths):
            ws.set_column(idx, idx, width_chars)

        if cols:
            last_col = len(cols) - 1
            title_val = safe_str(spec.get("title") or f"PUMA Canvas · {spec['name']}")
            sub_val = safe_str(spec["subtitle"])
            if last_col == 0:
                ws.write_string(0, 0, title_val, fmt_title)
                ws.write_string(1, 0, sub_val, fmt_caption)
            else:
                ws.merge_range(0, 0, 0, last_col, title_val, fmt_title)
                ws.merge_range(1, 0, 1, last_col, sub_val, fmt_caption)

        for idx, name in enumerate(cols):
            ws.write_string(3, idx, safe_str(name), fmt_hdr2 if (is_activities and idx > 11) else fmt_hdr)

        for row_offset, (values, dates) in enumerate(zip(spec["rows"], spec["dateCells"])):
            r_no = 4 + row_offset
            z = row_offset % 2
            est_lines = 1
            row_key = str(values[0] or "") if is_summary and values else ""

            for c_idx, (name, value, is_date) in enumerate(zip(cols, values, dates)):
                cell_fmt = fmt_text[z]
                is_badge = False
                if is_summary and c_idx == 0:
                    cell_fmt = fmt_key
                else:
                    check_badge = (
                        name == color_column
                        or name in status_columns
                        or (is_summary and c_idx == 1 and row_key in summary_status_keys)
                    )
                    if check_badge and value is not None:
                        pal = _status_badge_palette(value)
                        if pal:
                            cell_fmt = get_badge_fmt(pal[0], pal[1], centered=not is_summary)
                            is_badge = True

                if is_date and isinstance(value, (int, float)) and not isinstance(value, bool):
                    ws.write_number(r_no, c_idx, value, cell_fmt if is_badge else fmt_date[z])
                elif name in numbers and isinstance(value, (int, float)) and not isinstance(value, bool):
                    ws.write_number(r_no, c_idx, value, cell_fmt if is_badge else fmt_num[z])
                elif value is None:
                    ws.write_blank(r_no, c_idx, None, cell_fmt)
                else:
                    ws.write_string(r_no, c_idx, safe_str(value), cell_fmt)
                    s_val = str(value)
                    w_chars = max(col_widths[c_idx] - 2, 10)
                    for part in s_val.splitlines() or [""]:
                        est_lines = max(est_lines, int((len(part) + w_chars - 1) // w_chars))
                    est_lines = max(est_lines, s_val.count("\n") + 1)

            ws.set_row(r_no, min(max(est_lines * 15 + 6, 22), 78))

        if spec["rows"] and cols:
            ws.autofilter(3, 0, 3 + len(spec["rows"]), len(cols) - 1)
        ws.set_landscape()
        ws.set_paper(9)
        ws.fit_to_pages(1, 0)
        ws.repeat_rows(0, 3)

    book.close()
    return output.getvalue()


def _render_sheets_to_xlsx(sheets: list[dict], tz_name: str = "UTC") -> bytes:
    """Build a styled, print-ready multi-sheet Excel workbook without Node or scratch files."""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        from openpyxl.utils import get_column_letter
    except ImportError:
        return _render_sheets_to_xlsx_xlsxwriter(sheets, tz_name=tz_name)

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
_EXPORT_FORMAT_KEYS = ("csv", "xlsx", "jsonl", "manifest", "html_dossier", "jsonld", "package")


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
    r"(?:^|[_-])(password|passcode|passwd|otp|secret|bearer|token|api_?key|authorization|cookie|credential|private_?key|pin|xcode_?org_?id|xcode_?signing_?id|updated_?wda_?bundle_?id|development_?team|team_?id|signing_?identity)(?:$|[_-])|accessToken|refreshToken|apiKey|privateKey|xcodeOrgId|xcodeSigningId|updatedWDABundleId",
    re.I,
)


def _is_sensitive_field_name(name: object) -> bool:
    norm = re.sub(r"\s+", "_", str(name or "").strip().lower())
    return bool(norm and _SENSITIVE_KEY_RE.search(norm))


_DIFF_PII_RE = re.compile(
    r"(?:^|[_-])(hardware_?serial|serial_?number|phone_?number(?:_?2)?|imei(?:_?2)?|imsi|iccid|msisdn|udid|device_?udid|primary_?account_?email|mobile_?number)(?:$|[_-])",
    re.I,
)


def _is_sensitive_diff_field(name: object) -> bool:
    norm = re.sub(r"[^a-z0-9]+", "_", str(name or "").strip().lower()).strip("_")
    if not norm:
        return False
    return bool(
        _is_sensitive_field_name(norm)
        or _DIFF_PII_RE.search(norm)
        or norm in {"path", "file_path", "absolute_path", "screenshot_path", "ui_hierarchy_path", "serial"}
    )


def _scrub_json_value(value: object, *, _redact_scalars: bool = False, _key_name: str = "") -> object:
    """Recursively scrub host paths and secrets out of arbitrary JSON-serializable payloads."""
    if isinstance(value, str):
        return "[REDACTED]" if (_redact_scalars and value) else _scrub_text(
            value,
            _skip_legacy_udid=bool(_HASH_LIKE_KEY_RE.search(_key_name)),
            _skip_uuid=bool(_IDENTITY_KEY_SKIP_UUID_RE.match(_key_name)),
        )
    if isinstance(value, list):
        return [_scrub_json_value(item, _redact_scalars=_redact_scalars, _key_name=_key_name) for item in value]
    if isinstance(value, dict):
        diff_label = value.get("field") or value.get("label")
        redact_diff_vals = False
        _diff_val_keys = ("old", "old_value", "before", "from", "new", "new_value", "after", "to")
        if isinstance(diff_label, str) and any(k in value for k in _diff_val_keys):
            if _is_sensitive_diff_field(diff_label):
                redact_diff_vals = True
        scrubbed: dict = {}
        for k, v in value.items():
            kl = str(k).lower()
            if kl in {"path", "file_path", "absolute_path", "screenshot_path", "ui_hierarchy_path", "serial"}:
                continue
            redact_child = _redact_scalars or (redact_diff_vals and kl in _diff_val_keys) or _is_sensitive_field_name(kl)
            if redact_child:
                if isinstance(v, (dict, list)):
                    scrubbed[str(k)] = _scrub_json_value(v, _redact_scalars=True, _key_name=str(k))
                elif v not in (None, ""):
                    scrubbed[str(k)] = "[REDACTED]"
                else:
                    scrubbed[str(k)] = v
                continue
            scrubbed[str(k)] = _scrub_json_value(v, _key_name=str(k))
        return scrubbed
    return "[REDACTED]" if (_redact_scalars and value is not None) else value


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
            kind = str(art.get("kind") or "Artefact")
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
                    "intervention_kind": str(rep.get("intervention_kind") or ""),
                    "intervention_id": str(rep.get("intervention_id") or ""),
                    "skip_reason": str(rep.get("skip_reason") or ""),
                    "skipped_by_node_id": str(rep.get("skipped_by_node_id") or ""),
                    "intervention_operator": _scrub_text(rep.get("intervention_operator") or ""),
                    "intervention_note": _scrub_text(rep.get("intervention_note") or ""),
                    "recovery_of_node_id": str(rep.get("recovery_of_node_id") or ""),
                    "prior_hard_blocked_reason": _scrub_text(rep.get("prior_hard_blocked_reason") or ""),
                    "operator_reported": bool(rep.get("operator_reported", False)),
                    "independently_verified": bool(rep.get("independently_verified", indep_ver)),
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
                "practitioner_review": "Awaiting review" if unknown else "Not reviewed",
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
    fit_syn_prov = fit.get("synthetic_provenance") if isinstance(fit.get("synthetic_provenance"), dict) and fit["synthetic_provenance"].get("is_synthetic") is True else None
    if fit_syn_prov is None and isinstance(rev_snapshot, dict):
        rs_sp = rev_snapshot.get("synthetic_provenance")
        if isinstance(rs_sp, dict) and rs_sp.get("is_synthetic") is True:
            fit_syn_prov = rs_sp
    fit_dev_snaps = fit.get("device_snapshots") if isinstance(fit.get("device_snapshots"), dict) else {}
    fit_dev_epochs = fit.get("device_epochs") if isinstance(fit.get("device_epochs"), dict) else {}
    fit_int_meta = fit.get("intervention_node_meta") if isinstance(fit.get("intervention_node_meta"), dict) else {}
    raw_interventions = [
        _scrub_json_value(item)
        for item in (srun.get("interventions") or [])
        if isinstance(item, dict)
    ]
    for row in activity_rows:
        row_nid = str(row.get("node_id") or "")
        row_nr = nodes_map.get(row_nid) if isinstance(nodes_map.get(row_nid), dict) else {}
        row_did = str(row_nr.get("device_id") or (node_meta.get(row_nid) or {}).get("device_id") or "")
        row.setdefault("device_epoch_id", str(fit_dev_epochs.get(row_did) or ""))
        row.setdefault("device_snapshot", _format_device_snapshot_cell(fit_dev_snaps.get(row_did)))
        row.setdefault("synthetic_provenance", _format_synthetic_provenance_cell(fit_syn_prov))
        node_int_sum = row_nr.get("intervention_summary") if isinstance(row_nr.get("intervention_summary"), dict) else {}
        node_int_m = fit_int_meta.get(row_nid) if isinstance(fit_int_meta.get(row_nid), dict) else {}
        if not row.get("intervention_kind"):
            row["intervention_kind"] = str(node_int_m.get("intervention_kind") or node_int_sum.get("intervention_kind") or "")
        if not row.get("intervention_id"):
            row["intervention_id"] = str(row_nr.get("intervention_id") or node_int_m.get("intervention_id") or node_int_sum.get("latest_intervention_id") or "")
        if not row.get("skip_reason"):
            row["skip_reason"] = str(row_nr.get("skip_reason") or node_int_m.get("skip_reason") or node_int_sum.get("skip_reason") or "")
        if not row.get("skipped_by_node_id"):
            row["skipped_by_node_id"] = str(row_nr.get("skipped_by_node_id") or node_int_m.get("skipped_by_node_id") or node_int_sum.get("skipped_by_node_id") or "")
        if not row.get("intervention_operator"):
            row["intervention_operator"] = _scrub_text(node_int_m.get("intervention_operator") or node_int_sum.get("operator") or "")
        if not row.get("intervention_note"):
            row["intervention_note"] = _scrub_text(node_int_m.get("intervention_note") or node_int_sum.get("note") or "")
        if not row.get("recovery_of_node_id"):
            row["recovery_of_node_id"] = str(node_int_m.get("recovery_of_node_id") or node_int_sum.get("recovery_of_node_id") or "")
        if not row.get("related_entry_id"):
            row["related_entry_id"] = str(node_int_m.get("related_entry_id") or node_int_sum.get("related_entry_id") or "")
        if not row.get("execution_policy"):
            row["execution_policy"] = str(
                node_int_m.get("execution_policy")
                or node_int_sum.get("execution_policy")
                or fit.get("execution_policy")
                or srun.get("execution_policy")
                or ""
            )
        if not row.get("prior_hard_blocked_reason"):
            row["prior_hard_blocked_reason"] = _scrub_text(
                node_int_m.get("prior_hard_blocked_reason")
                or node_int_sum.get("prior_hard_blocked_reason")
                or ""
            )
        has_int = bool(row.get("intervention_id") or row.get("intervention_kind") or row.get("skip_reason"))
        if "operator_reported" not in row:
            if "operator_reported" in node_int_m:
                row["operator_reported"] = bool(node_int_m["operator_reported"])
            elif str(row.get("intervention_kind") or "").strip().lower() == "best_effort_skipped":
                row["operator_reported"] = False
            else:
                row["operator_reported"] = has_int
        if "independently_verified" not in row:
            row["independently_verified"] = (
                False
                if has_int and not node_int_m.get("independently_verified")
                else (str(row.get("independent_verification") or "").lower() == "independently verified")
            )
    return {
        "srun_id": sid,
        "srun": srun,
        "stem": stem,
        "scenario_name": scn_name,
        "scenario_revision": scn_rev,
        "is_synthetic": is_syn,
        "synthetic_provenance": _scrub_json_value(fit_syn_prov) if fit_syn_prov is not None else None,
        "device_snapshots": _scrub_json_value(fit_dev_snaps) if fit_dev_snaps else {},
        "device_epochs": _scrub_json_value(fit_dev_epochs) if fit_dev_epochs else {},
        "interventions": raw_interventions,
        "execution_policy": str(fit.get("execution_policy") or srun.get("execution_policy") or "").strip(),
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
    ("device_epoch_id", "Device epoch ID"),
    ("device_snapshot", "Device snapshot"),
    ("synthetic_provenance", "Synthetic provenance"),
    ("intervention_kind", "Intervention kind"),
    ("intervention_id", "Intervention ID"),
    ("skip_reason", "Skip reason"),
    ("skipped_by_node_id", "Skipped by step ID"),
    ("intervention_operator", "Intervention operator"),
    ("intervention_note", "Intervention note"),
    ("recovery_of_node_id", "Recovery of step ID"),
    ("operator_reported", "Operator reported"),
    ("independently_verified", "Independently verified"),
    ("related_entry_id", "Related entry ID"),
    ("execution_policy", "Execution policy"),
    ("prior_hard_blocked_reason", "Prior hard blocked reason"),
    ("observation_or_error", "Observation / error"),
    ("planned_test_markers", "Planned test markers"),
]

# Excel workbook places the most important operational columns directly in Columns A-K,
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
    ("device_epoch_id", "Device epoch ID"),
    ("device_snapshot", "Device snapshot"),
    ("synthetic_provenance", "Synthetic provenance"),
    ("intervention_kind", "Intervention kind"),
    ("intervention_id", "Intervention ID"),
    ("skip_reason", "Skip reason"),
    ("skipped_by_node_id", "Skipped by step ID"),
    ("intervention_operator", "Intervention operator"),
    ("intervention_note", "Intervention note"),
    ("recovery_of_node_id", "Recovery of step ID"),
    ("operator_reported", "Operator reported"),
    ("independently_verified", "Independently verified"),
    ("related_entry_id", "Related entry ID"),
    ("execution_policy", "Execution policy"),
    ("prior_hard_blocked_reason", "Prior hard blocked reason"),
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
        *([("Interventions", len(ctx.get("interventions") or []))] if ctx.get("interventions") else []),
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
        *([("Synthetic provenance", _format_synthetic_provenance_cell(ctx.get("synthetic_provenance")))] if ctx.get("synthetic_provenance") else []),
        *([("Device epochs", "; ".join(f"{k}={v}" for k, v in sorted((ctx.get("device_epochs") or {}).items())))] if ctx.get("device_epochs") else []),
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
    if ctx.get("interventions"):
        int_rows = []
        for iv in ctx["interventions"]:
            if not isinstance(iv, dict):
                continue
            int_rows.append([
                _sanitize_formula_text(str(iv.get("intervention_id") or "")),
                _sanitize_formula_text(str(iv.get("node_id") or "")),
                _sanitize_formula_text(str(iv.get("status") or "")),
                _sanitize_formula_text(str(iv.get("decision") or "")),
                _sanitize_formula_text(str(iv.get("failure_category") or "")),
                "Yes" if iv.get("fast_missing_element") else "No",
                "Yes" if iv.get("uncertain_physical_effect") else "No",
                _sanitize_formula_text(_scrub_text(iv.get("headline") or "")),
                _sanitize_formula_text(_scrub_text(iv.get("operator") or "")),
                _sanitize_formula_text(_scrub_text(iv.get("note") or "")),
                _sanitize_formula_text(str(iv.get("outcome") or "")),
                _sanitize_formula_text(", ".join(str(x) for x in (iv.get("skipped_node_ids") or []))),
                _sanitize_formula_text(", ".join(str(x) for x in (iv.get("dependency_skipped_node_ids") or []))),
                _sanitize_formula_text(str(iv.get("journal_entry_id") or "")),
                _sanitize_formula_text(str(iv.get("related_entry_id") or "")),
                _sanitize_formula_text(str(iv.get("execution_policy") or "")),
                _sanitize_formula_text(_scrub_text(
                    (iv.get("technical_details") or {}).get("prior_hard_blocked_reason")
                    if isinstance(iv.get("technical_details"), dict)
                    else ""
                ) or _scrub_text(iv.get("prior_hard_blocked_reason") or "")),
                str(iv.get("created_at") or ""),
                str(iv.get("resolved_at") or ""),
            ])
        sheets.append({
            "name": "Interventions",
            "subtitle": f"Interactive failure interventions and operator recovery decisions ({tz_caption}).",
            "columns": [
                "Intervention ID",
                "Step ID",
                "Status",
                "Decision",
                "Failure category",
                "Fast missing element",
                "Uncertain physical effect",
                "Headline",
                "Intervention operator",
                "Intervention note",
                "Manual outcome",
                "Skipped step IDs",
                "Dependency-skipped step IDs",
                "Journal entry ID",
                "Related entry ID",
                "Execution policy",
                "Prior hard blocked reason",
                "Created UTC",
                "Resolved UTC",
            ],
            "widths": [160, 140, 110, 140, 150, 110, 120, 280, 140, 260, 120, 180, 220, 160, 160, 140, 180, 190, 190],
            "dateColumns": ["Created UTC", "Resolved UTC"],
            "rows": int_rows,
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
            **({"synthetic_provenance": ctx["synthetic_provenance"]} if ctx.get("synthetic_provenance") else {}),
            **({"device_snapshots": ctx["device_snapshots"]} if ctx.get("device_snapshots") else {}),
            **({"device_epochs": ctx["device_epochs"]} if ctx.get("device_epochs") else {}),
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
            "interactive_recovery": bool(srun.get("interactive_recovery", False)),
            **({"execution_policy": ctx["execution_policy"]} if ctx.get("execution_policy") else {}),
        },
        "effective_configuration": ctx["effective_configs"],
        "scenario_definition_snapshot": ctx["rev_snapshot"],
        "activities": ctx["activity_rows"],
        "interventions": ctx.get("interventions") or [],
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
    """Write a ZIP archive with safe POSIX paths and SHA256SUMS.txt via a temp file so errors never emit partials."""
    import tempfile

    fd, tmp_name = tempfile.mkstemp(prefix="puma-zip-", suffix=".zip")
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        sha_lines: list[str] = []
        with zipfile.ZipFile(tmp_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            for arc_path, payload in sorted(entries, key=lambda pair: pair[0]):
                clean_arc = arc_path.replace("\\", "/").lstrip("/")
                if ".." in clean_arc.split("/") or ":" in clean_arc:
                    raise ValueError(f"Unsafe archive path rejected: {arc_path}")
                zf.writestr(clean_arc, payload)
                digest = hashlib.sha256(payload).hexdigest().lower()
                sha_lines.append(f"{digest}  {clean_arc}")
            zf.writestr("SHA256SUMS.txt", ("\n".join(sha_lines) + ("\n" if sha_lines else "")).encode("utf-8"))
        return tmp_path.read_bytes()
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass


def _scenario_ctx_to_journal_ctx(ctx: dict, *, tz_name: str = "UTC") -> dict:
    """Adapt a scenario run export context into the journal export context shape for HTML/JSON-LD."""
    canonical_tz = canvas_tz.normalize_timezone(tz_name, default="UTC")
    srun_id = str(ctx.get("srun_id") or "").strip()
    try:
        j_ctx = _collect_journal_export_context(scope="run", scenario_run_id=srun_id, tz_name=canonical_tz)
        if j_ctx.get("entries"):
            if ctx.get("execution_policy") and not j_ctx.get("execution_policy"):
                j_ctx["execution_policy"] = ctx["execution_policy"]
            return j_ctx
    except Exception:
        _LOG.warning("Falling back to scenario activity rows for HTML/JSON-LD export of run %r.", srun_id, exc_info=True)

    pseudo_entries: list[dict] = []
    phones_seen: dict[str, dict] = {}
    for idx, row in enumerate(ctx.get("activity_rows") or [], start=1):
        eid = str(row.get("native_attempt_id") or row.get("attempt_id") or f"{srun_id}-seq-{row.get('sequence') or idx}")
        dev_label = str(row.get("device") or "").strip()
        dev_key = dev_label or "unassigned"
        if dev_key not in phones_seen:
            phones_seen[dev_key] = {
                "device_id": dev_key,
                "device_label": dev_label or "Unassigned",
                "total_actions": 0,
                "outbound": 0,
                "inbound": 0,
                "bidirectional": 0,
                "local": 0,
                "system": 0,
                "returned": 0,
                "partial": 0,
                "failed": 0,
                "first_seen": str(row.get("started_utc") or ""),
                "last_seen": str(row.get("ended_utc") or row.get("started_utc") or ""),
            }
        phones_seen[dev_key]["total_actions"] += 1
        phones_seen[dev_key]["local"] += 1
        pseudo_entries.append({
            "id": eid,
            "seq": int(row.get("sequence") or idx),
            "entry_kind": "manual_activity" if str(row.get("intervention_kind") or "") == "manual_substitution" else "automated_action",
            "device_id": dev_key,
            "device_label": dev_label or "Unassigned",
            "app_name": str(row.get("application") or ""),
            "action_label": str(row.get("activity") or ""),
            "intended_activity": str(row.get("intended_activity") or row.get("activity") or ""),
            "started_at": str(row.get("started_utc") or ""),
            "finished_at": str(row.get("ended_utc") or ""),
            "duration_ms": int(row.get("elapsed_ms") or 0),
            "run_outcome": str(row.get("execution_outcome") or ""),
            "practitioner_outcome": str(row.get("practitioner_review") or "unreviewed"),
            "practitioner_note": str(row.get("review_note") or ""),
            "scenario_name": str(ctx.get("scenario_name") or ""),
            "scenario_run_id": srun_id,
            "node_id": str(row.get("node_id") or ""),
            "intervention_kind": str(row.get("intervention_kind") or ""),
            "intervention_id": str(row.get("intervention_id") or ""),
            "skip_reason": str(row.get("skip_reason") or ""),
            "skipped_by_node_id": str(row.get("skipped_by_node_id") or ""),
            "intervention_operator": str(row.get("intervention_operator") or ""),
            "intervention_note": str(row.get("intervention_note") or ""),
            "recovery_of_node_id": str(row.get("recovery_of_node_id") or ""),
            "related_entry_id": str(row.get("related_entry_id") or ""),
            "execution_policy": str(row.get("execution_policy") or ctx.get("execution_policy") or ""),
            "prior_hard_blocked_reason": _scrub_text(row.get("prior_hard_blocked_reason") or ""),
            "operator_reported": bool(row.get("operator_reported", False)),
            "independently_verified": bool(row.get("independently_verified", False)),
        })
    return {
        "scope": "run",
        "scope_label": "Scenario run",
        "scope_detail": f"{ctx.get('scenario_name') or 'Scenario'} ({srun_id})",
        "scope_params": {"scenario_run_id": srun_id},
        "included_count": len(pseudo_entries),
        "excluded_count": 0,
        "total_matching_dataset": len(pseudo_entries),
        "active_filters": {},
        "selected_devices": list(phones_seen.keys()),
        "selected_sessions": [],
        "export_version": str(wb.CANVAS_BUILD),
        "tz_name": canonical_tz,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "stem": str(ctx.get("stem") or srun_id),
        "execution_policy": str(ctx.get("execution_policy") or ""),
        "entries": pseudo_entries,
        "amendment_rows": [],
        "summary": {
            "total": len(pseudo_entries),
            "returned": sum(1 for r in pseudo_entries if r["run_outcome"] in {"returned", "passed", "runner_report_recorded"}),
            "failed": sum(1 for r in pseudo_entries if r["run_outcome"] == "failed"),
            "partial": sum(1 for r in pseudo_entries if r["run_outcome"] == "partial"),
            "unreviewed": len(pseudo_entries),
            "manual": sum(1 for r in pseudo_entries if r["entry_kind"] == "manual_activity"),
            "amendments": 0,
        },
        "phones": list(phones_seen.values()),
        "directions": [],
        "phone_profiles": [],
    }


def _scenario_interventions_csv_bytes_from_ctx(ctx: dict) -> bytes | None:
    rows = [
        r for r in (ctx.get("activity_rows") or [])
        if r.get("intervention_kind") or r.get("intervention_id") or r.get("skip_reason")
    ]
    if not rows and not ctx.get("interventions"):
        return None
    headers = [
        "Execution ID", "Step ID", "Sequence", "Activity", "Run Outcome",
        "Intervention Kind", "Intervention ID", "Skip Reason", "Skipped By Step ID",
        "Intervention Operator", "Intervention Note", "Recovery Of Step ID",
        "Related Entry ID", "Execution Policy", "Prior Hard Blocked Reason",
        "Operator Reported", "Independently Verified",
    ]
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(headers)
    for r in rows:
        writer.writerow([
            _clean_csv_text(r.get("execution_id") or ctx.get("srun_id") or ""),
            _clean_csv_text(r.get("node_id") or ""),
            r.get("sequence") or 0,
            _clean_csv_text(r.get("activity") or ""),
            _clean_csv_text(r.get("execution_outcome") or ""),
            _clean_csv_text(r.get("intervention_kind") or ""),
            _clean_csv_text(r.get("intervention_id") or ""),
            _clean_csv_text(r.get("skip_reason") or ""),
            _clean_csv_text(r.get("skipped_by_node_id") or ""),
            _clean_csv_text(r.get("intervention_operator") or ""),
            _clean_csv_text(r.get("intervention_note") or ""),
            _clean_csv_text(r.get("recovery_of_node_id") or ""),
            _clean_csv_text(r.get("related_entry_id") or ""),
            _clean_csv_text(r.get("execution_policy") or ""),
            _clean_csv_text(_scrub_text(r.get("prior_hard_blocked_reason") or "")),
            "Yes" if r.get("operator_reported") else "No",
            "Yes" if r.get("independently_verified") else "No",
        ])
    return buf.getvalue().encode("utf-8-sig")


def _package_entries_from_ctx(ctx: dict, *, include_csv: bool = True, include_xlsx: bool = True,
                              include_jsonl: bool = True, include_manifest: bool = True,
                              include_html_dossier: bool = False,
                              include_jsonld: bool = False,
                              include_interventions_csv: bool = False,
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
        if include_interventions_csv:
            scn_int_csv = _scenario_interventions_csv_bytes_from_ctx(ctx)
            if scn_int_csv is not None:
                entries.append(("interventions.csv", scn_int_csv))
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
    if include_html_dossier or include_jsonld:
        j_ctx = _scenario_ctx_to_journal_ctx(ctx, tz_name=canonical_tz)
        if include_html_dossier:
            entries.append(("gtd-dossier.html", _render_journal_gtd_dossier_html(j_ctx, [])))
        if include_jsonld:
            entries.append(("gtd-provenance.jsonld", _journal_case_uco_jsonld_bytes_from_ctx(j_ctx, [])))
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
        if fmt == "html_dossier":
            j_ctx = _scenario_ctx_to_journal_ctx(ctx, tz_name=canonical_tz)
            return f"{ctx['stem']}-gtd-dossier.html", "text/html; charset=utf-8", _render_journal_gtd_dossier_html(j_ctx, [])
        if fmt == "jsonld":
            j_ctx = _scenario_ctx_to_journal_ctx(ctx, tz_name=canonical_tz)
            return f"{ctx['stem']}-gtd-provenance.jsonld", "application/ld+json; charset=utf-8", _journal_case_uco_jsonld_bytes_from_ctx(j_ctx, [])
        entries = _package_entries_from_ctx(ctx, tz_name=canonical_tz)
        return f"{ctx['stem']}-evidence-package.zip", "application/zip", _write_deterministic_zip(entries)

    has_pkg = "package" in deduped
    want_dossier = "html_dossier" in deduped
    want_jsonld = "jsonld" in deduped
    entries = _package_entries_from_ctx(
        ctx,
        include_csv=has_pkg or ("csv" in deduped),
        include_xlsx=has_pkg or ("xlsx" in deduped),
        include_jsonl=has_pkg or ("jsonl" in deduped),
        include_manifest=has_pkg or ("manifest" in deduped),
        include_html_dossier=want_dossier,
        include_jsonld=want_jsonld,
        include_interventions_csv=want_dossier or want_jsonld,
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


# --- Wave 10+ Run Journal 7-Scope Export Engine ---

_JOURNAL_SCOPES = frozenset({"phone", "run", "selected", "page", "date_range", "session", "all_phones", "filtered"})
_JOURNAL_SCOPE_LABELS = {
    "phone": "Single phone",
    "run": "Scenario run",
    "selected": "Selected entries",
    "page": "Current visible page",
    "date_range": "Date range",
    "session": "Named session",
    "all_phones": "All phones",
    "filtered": "Filtered view",
}
_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_JOURNAL_EVIDENCE_KINDS = frozenset({
    "screenshot", "image", "ui_hierarchy", "log", "gtl", "evidence", "file", "artifact", "artefact",
})
_JOURNAL_EVIDENCE_SUFFIXES = frozenset({
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".xml", ".log", ".txt", ".gtl", ".json", ".jsonl", ".csv", ".pdf",
})


def _local_bound_to_utc_iso(raw_val: object, tz_name: str, *, is_end: bool = False) -> str:
    """Parse an ISO/date-only bound, interpreting naive values in ``tz_name``, and return UTC ISO."""
    if raw_val is None:
        return ""
    if not isinstance(raw_val, str):
        raise ValueError("Date range bounds must be strings.")
    text = raw_val.strip()
    if not text:
        return ""
    canonical = canvas_tz.normalize_timezone(tz_name, default="Europe/London")
    if _DATE_ONLY_RE.fullmatch(text):
        try:
            d_obj = datetime.fromisoformat(text)
        except ValueError as err:
            raise ValueError(f"Invalid date bound: {text!r}") from err
        dt = d_obj.replace(hour=23, minute=59, second=59, microsecond=999000) if is_end else d_obj.replace(
            hour=0, minute=0, second=0, microsecond=0
        )
    else:
        candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
        try:
            dt = datetime.fromisoformat(candidate)
        except ValueError as err:
            raise ValueError(f"Invalid date/time bound: {text!r}") from err
    if dt.tzinfo is not None:
        dt_utc = dt.astimezone(timezone.utc)
    elif canonical == "UTC":
        dt_utc = dt.replace(tzinfo=timezone.utc)
    else:
        zi = canvas_tz._resolve_zoneinfo(canonical)
        if zi is not None:
            dt_utc = dt.replace(tzinfo=zi).astimezone(timezone.utc)
        else:
            guess_utc = dt.replace(tzinfo=timezone.utc)
            _, _, off_min = canvas_tz._lookup_bundled(guess_utc, canonical)
            cand_utc = (dt - timedelta(minutes=off_min)).replace(tzinfo=timezone.utc)
            _, _, off_min2 = canvas_tz._lookup_bundled(cand_utc, canonical)
            if off_min2 != off_min:
                cand_utc = (dt - timedelta(minutes=off_min2)).replace(tzinfo=timezone.utc)
            dt_utc = cand_utc
    return dt_utc.isoformat(timespec="milliseconds")


def _safe_journal_stem(scope_key: str, *, device_id: str = "", device_count: int = 0, scenario_run_id: str = "",
                       session_id: str = "", entry_count: int = 0, from_iso: str = "", to_iso: str = "") -> str:
    if scope_key == "phone":
        if device_count > 1:
            return "puma-journal-phones"
        return f"puma-journal-phone-{_safe_archive_component(device_id[:16], fallback='device', max_len=24).lower()}"
    if scope_key == "run":
        return f"puma-journal-run-{_safe_archive_component(scenario_run_id.replace('srun-', '')[:16], fallback='run', max_len=24).lower()}"
    if scope_key == "selected":
        return f"puma-journal-selected-{entry_count}-entries"
    if scope_key == "date_range":
        f_part = re.sub(r"[^0-9]", "", from_iso[:10]) or "start"
        t_part = re.sub(r"[^0-9]", "", to_iso[:10]) or "end"
        return f"puma-journal-range-{f_part}-to-{t_part}"
    if scope_key == "session":
        return f"puma-journal-session-{_safe_archive_component(session_id[:16], fallback='session', max_len=24).lower()}"
    if scope_key == "filtered":
        return f"puma-journal-filtered-{entry_count}-entries"
    return "puma-journal-all-phones"


def _journal_badge_palette(value: object) -> tuple[str, str] | None:
    raw = str(value or "").strip().lower()
    if not raw:
        return None
    if raw == "manual":
        return ("FFDBEAFE", "FF1D4ED8")
    if raw == "unable_to_confirm":
        return ("FFFFEDD5", "FFC2410C")
    if raw == "unreviewed":
        return ("FFF1F5F9", "FF475569")
    return _status_badge_palette(value)


def _scrub_journal_evidence_refs(refs: object) -> list[dict]:
    if not isinstance(refs, list):
        return []
    out: list[dict] = []
    for ref in refs:
        if isinstance(ref, dict):
            item: dict = {}
            for k, v in ref.items():
                kl = str(k).lower()
                if kl in {"path", "absolute_path", "screenshot_path", "ui_hierarchy_path", "file_path"}:
                    if v:
                        item["filename"] = _scrub_text(Path(str(v)).name)
                    continue
                if kl == "serial":
                    continue
                if _SENSITIVE_KEY_RE.search(kl):
                    item[str(k)] = "[REDACTED]" if v not in (None, "") else v
                    continue
                item[str(k)] = _scrub_json_value(v)
            out.append(item)
        elif ref is not None:
            out.append({"value": _scrub_text(str(ref))})
    return out


def _format_device_snapshot_cell(snap: object) -> str:
    if not isinstance(snap, dict) or not snap:
        return ""
    scrubbed = _scrub_json_value(snap)
    if not isinstance(scrubbed, dict):
        return ""
    parts: list[str] = []
    alias = str(scrubbed.get("alias") or "").strip()
    model = str(scrubbed.get("model") or "").strip()
    if alias:
        parts.append(alias)
    if model and model != alias:
        parts.append(model)
    android_v = str(scrubbed.get("android_version") or "").strip()
    os_v = str(scrubbed.get("os_version") or "").strip()
    plat_v = str(scrubbed.get("platform") or scrubbed.get("device_platform") or "").strip().lower()
    if android_v or os_v:
        ver_txt = os_v or android_v
        if plat_v == "ios":
            parts.append(f"iOS {ver_txt}")
        elif plat_v == "android" or (not plat_v and android_v):
            parts.append(f"Android {ver_txt}")
        elif plat_v:
            parts.append(f"{plat_v.capitalize()} {ver_txt}")
        else:
            parts.append(ver_txt)
    tz_v = str(scrubbed.get("timezone") or "").strip()
    if tz_v:
        parts.append(f"tz={tz_v}")
    off_ms = scrubbed.get("clock_offset_ms")
    if isinstance(off_ms, (int, float)) and not isinstance(off_ms, bool):
        parts.append(f"offset={int(off_ms)}ms")
    cap_at = str(scrubbed.get("captured_at") or "").strip()
    if cap_at:
        parts.append(f"captured={cap_at}")
    return _scrub_text(" | ".join(parts))


def _format_synthetic_provenance_cell(sp: object) -> str:
    if not isinstance(sp, dict) or sp.get("is_synthetic") is not True:
        return ""
    parts = ["SYNTHETIC"]
    gen = str(sp.get("generator") or "").strip()
    if gen:
        parts.append(f"generator={gen}")
    ver = str(sp.get("version") or "").strip()
    if ver:
        parts.append(f"version={ver}")
    seed = sp.get("seed")
    if seed is not None and seed != "":
        parts.append(f"seed={seed}")
    stage = str(sp.get("provenance_stage") or "").strip()
    if stage:
        parts.append(f"stage={stage}")
    sha = str(sp.get("manifest_sha256") or "").strip()
    if sha:
        parts.append(f"sha256={sha}")
    return _scrub_text(" | ".join(parts))


def _format_evidence_refs_cell(refs: object) -> str:
    cleaned = _scrub_journal_evidence_refs(refs)
    if not cleaned:
        return ""
    parts: list[str] = []
    for ref in cleaned:
        kind = str(ref.get("kind") or "").strip()
        label = (
            str(ref.get("filename") or "").strip()
            or str(ref.get("receipt_id") or "").strip()
            or str(ref.get("run_id") or "").strip()
            or str(ref.get("text") or "").strip()
            or str(ref.get("value") or "").strip()
        )
        if kind in {"device_file_receipt", "verified_file_binding"} and ref.get("sha256"):
            sha_short = str(ref["sha256"])[:12]
            label = f"{label} [sha256:{sha_short}]" if label else f"sha256:{sha_short}"
        if kind and label:
            parts.append(f"{kind}: {label}")
        elif label:
            parts.append(label)
        elif kind:
            parts.append(kind)
    return _scrub_text("; ".join(parts))


def _format_activity_cell(entry: dict) -> str:
    action = str(entry.get("effective_action_label") or entry.get("action_label") or entry.get("action_id") or "").strip()
    intended = str(entry.get("effective_intended_activity") or entry.get("intended_activity") or "").strip()
    if action and intended and action.lower() != intended.lower():
        return _scrub_text(f"{action} — {intended}")
    return _scrub_text(action or intended or "")


def _format_params_cell(params: object) -> str:
    if not isinstance(params, dict) or not params:
        return ""
    scrubbed = _scrub_json_value(params)
    return json.dumps(scrubbed, ensure_ascii=False, sort_keys=True, default=str) if scrubbed else ""


_ENTRY_ORIGIN_FALLBACKS = {
    "automated_action": "automated_synthesis",
    "manual_activity": "manual_observation",
    "lifecycle_event": "system_audit",
    "amendment": "system_audit",
}
_ENTRY_TRUTH_DOMAIN_FALLBACKS = {
    "automated_action": "execution_reported",
    "manual_activity": "observed",
    "lifecycle_event": "execution_reported",
    "amendment": "reviewed",
}
_DATASET_PURPOSE_LABELS = {
    "actions_exploratory": "Actions Exploratory",
    "tool_validation": "Tool Validation",
    "ground_truth_validation": "Ground Truth Validation",
    "scenario": "Scenario",
    "synthetic_demo": "Synthetic Demo",
    "rehearsal": "Rehearsal",
}
_INLINE_IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp"})
_ANOMALOUS_RUN_OUTCOMES = frozenset({"failed", "partial", "error", "blocked", "timeout", "inconclusive"})
_ANOMALOUS_PRACTITIONER_OUTCOMES = frozenset({"failed", "partial", "unable_to_confirm"})
_ACCOUNT_PARAM_KEYS = (
    "account", "account_id", "account_label", "sender_account", "target_account",
    "handle", "target_handle", "email", "email_to", "phone_number", "contact",
)


def _format_structured_field(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        if not value:
            return ""
        scrubbed = _scrub_json_value(value)
        return json.dumps(scrubbed, ensure_ascii=False, sort_keys=True, default=str) if scrubbed else ""
    return _scrub_text(str(value).strip())


def _entry_origin_class(entry: dict) -> str:
    raw = str(entry.get("origin_class") or "").strip()
    if raw:
        return _scrub_text(raw)
    kind = str(entry.get("entry_kind") or "").strip().lower()
    return _scrub_text(_ENTRY_ORIGIN_FALLBACKS.get(kind, kind or "unknown"))


def _entry_truth_domain(entry: dict) -> str:
    raw = str(entry.get("truth_domain") or "").strip()
    if raw:
        return _scrub_text(raw)
    kind = str(entry.get("entry_kind") or "").strip().lower()
    return _scrub_text(_ENTRY_TRUTH_DOMAIN_FALLBACKS.get(kind, "unclassified"))


def _entry_expected_artefact(entry: dict) -> str:
    val = entry.get("expected_artifact")
    if val in (None, "", {}, []):
        val = entry.get("expected_artefact")
    return _format_structured_field(val)


def _entry_media_descriptor(entry: dict) -> str:
    return _format_structured_field(entry.get("media_descriptor"))


def _parse_bool_flag(raw: object) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return raw != 0
    if isinstance(raw, str):
        return raw.strip().lower() in {"1", "true", "yes", "retracted"}
    return False


def _entry_is_retracted(entry: dict) -> bool:
    for key in ("effective_retracted", "retracted", "is_retracted"):
        if key in entry and entry.get(key) is not None:
            return _parse_bool_flag(entry.get(key))
    if str(entry.get("amendment_kind") or "").strip().lower() == "retraction":
        return True
    if str(entry.get("entry_kind") or "").strip().lower() == "retraction":
        return True
    return False


def _entry_retraction_reason(entry: dict) -> str:
    for key in ("effective_retraction_reason", "retraction_reason"):
        raw = str(entry.get(key) or "").strip()
        if raw:
            return _scrub_text(raw)
    if _entry_is_retracted(entry):
        amendments = entry.get("amendments")
        if isinstance(amendments, list):
            for am in reversed(amendments):
                if not isinstance(am, dict):
                    continue
                if (
                    _entry_is_retracted(am)
                    or str(am.get("amendment_kind") or "").strip().lower() == "retraction"
                ):
                    reason = str(am.get("retraction_reason") or am.get("amendment_reason") or "").strip()
                    if reason:
                        return _scrub_text(reason)
    return ""


def _resolve_dataset_purpose(ctx: dict) -> str:
    for cand in (
        ctx.get("dataset_purpose"),
        (ctx.get("scope_params") or {}).get("dataset_purpose") if isinstance(ctx.get("scope_params"), dict) else None,
    ):
        txt = str(cand or "").strip()
        if txt:
            return _scrub_text(txt)
    for entry in ctx.get("entries") or []:
        if isinstance(entry, dict):
            txt = str(entry.get("dataset_purpose") or "").strip()
            if txt:
                return _scrub_text(txt)
    return "scenario" if str(ctx.get("scope") or "").strip().lower() == "run" else "actions_exploratory"


def _safe_rel_evidence_path(raw_path: object) -> str:
    raw = str(raw_path or "").replace("\\", "/").strip()
    if not raw or raw.startswith("/") or raw.startswith("//") or ":" in raw:
        return ""
    if any(ord(ch) < 32 for ch in raw):
        return ""
    parts = [p for p in raw.split("/") if p]
    if not parts or any(p in {".", ".."} for p in parts):
        return ""
    return "/".join(parts)


def _safe_evidence_filename(item: dict) -> str:
    raw = str(item.get("filename") or item.get("archive_path") or "").replace("\\", "/").strip()
    base = raw.split("/")[-1] if raw else ""
    return _scrub_text(base) or "evidence"


def _safe_urn_token(value: object, fallback: str = "item") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value or "").strip()).strip("-")
    return cleaned[:120] or fallback


def _to_xsd_datetime(raw_val: object) -> str:
    raw = str(raw_val or "").strip()
    if not raw:
        return ""
    candidate = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        return ""
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    else:
        parsed = parsed.astimezone(timezone.utc)
    return parsed.isoformat(timespec="milliseconds")


def _effective_note(entry: dict) -> str:
    if "effective_note" in entry and entry["effective_note"] is not None:
        return str(entry["effective_note"])
    return str(entry.get("practitioner_note") or "")


def _effective_parameters(entry: dict):
    if "effective_parameters" in entry and entry["effective_parameters"] is not None:
        return entry["effective_parameters"]
    return entry.get("parameters")


def _extract_entry_accounts(entry: dict) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()

    def add_val(raw: object) -> None:
        txt = _scrub_text(str(raw or "").strip())
        if not txt or txt == "[REDACTED]" or txt == "[PATH_REDACTED]":
            return
        if txt not in seen:
            seen.add(txt)
            found.append(txt)

    for key in ("account_label", "account_id", "sender_account", "target_account"):
        if entry.get(key):
            add_val(entry.get(key))
    params = _effective_parameters(entry)
    if isinstance(params, dict):
        for key in _ACCOUNT_PARAM_KEYS:
            val = params.get(key)
            if isinstance(val, str) and val.strip():
                add_val(f"{key}={val.strip()}")
    return found


def _split_display_datetime(raw_ts: object, canonical_tz: str) -> tuple[str, str]:
    formatted = _format_csv_timestamp(raw_ts, canonical_tz)
    if not formatted:
        return ("—", "—")
    parts = formatted.split(None, 1)
    if len(parts) == 2:
        return (parts[0], parts[1])
    if "T" in formatted:
        d_part, t_part = formatted.split("T", 1)
        return (d_part, t_part)
    return (formatted, "—")


def _ledger_chain_summary(entries: list[dict], amendment_rows: list[dict]) -> dict:
    all_rows = list(entries) + list(amendment_rows)
    hashed_rows = [
        (int(r.get("seq") or 0), str(r.get("ledger_hash") or "").strip())
        for r in all_rows
        if str(r.get("ledger_hash") or "").strip()
    ]
    hashed_rows.sort(key=lambda pair: pair[0])
    return {
        "total_rows": len(all_rows),
        "hashed_count": len(hashed_rows),
        "first_seq": hashed_rows[0][0] if hashed_rows else None,
        "first_hash": hashed_rows[0][1] if hashed_rows else "",
        "last_seq": hashed_rows[-1][0] if hashed_rows else None,
        "last_hash": hashed_rows[-1][1] if hashed_rows else "",
    }


_HEX_BINARY_RE = re.compile(r"^[0-9a-f]+$")
_COMPLIANCE_DISCLAIMER = (
    "Informative provenance metadata only; PUMA Canvas does not claim automatic "
    "compliance with UK FSR Code v2 or ISO/IEC 17025."
)
_VALIDATION_RECORD_NOTE = (
    "These records support validation workflows and provenance review only; "
    "they do not constitute ISO/IEC 17025 accreditation or compliance claims."
)


def _entry_epistemic_stages(entry: dict) -> dict:
    import journal_store
    return journal_store.derive_epistemic_stages(entry)


def _is_entry_partial(entry: dict) -> bool:
    if not isinstance(entry, dict):
        return False
    params = entry.get("effective_parameters") if isinstance(entry.get("effective_parameters"), dict) else (
        entry.get("parameters") if isinstance(entry.get("parameters"), dict) else {}
    )
    ro = str(entry.get("run_outcome") or "").strip().lower()
    return bool(entry.get("partial_completion") or params.get("partial_completion") or ro in {"partial", "partial_completion"})


def _is_entry_cancelled(entry: dict) -> bool:
    if not isinstance(entry, dict):
        return False
    params = entry.get("effective_parameters") if isinstance(entry.get("effective_parameters"), dict) else (
        entry.get("parameters") if isinstance(entry.get("parameters"), dict) else {}
    )
    ro = str(entry.get("run_outcome") or "").strip().lower()
    return bool(entry.get("cancelled") or params.get("cancelled") or ro in {"cancelled", "canceled"})


def _parse_optional_int(value: object) -> int | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _format_epistemic_summary(entry: dict) -> str:
    stages = _entry_epistemic_stages(entry)
    keys = (
        "intended",
        "dispatched",
        "reported_successful",
        "independently_observed",
        "artefact_independently_verified",
    )
    return "|".join(f"{k}={'true' if stages.get(k) else 'false'}" for k in keys)


def _entry_mission_sha256(entry: dict) -> str:
    raw = str(entry.get("mission_sha256") or "").strip()
    if not raw:
        params = entry.get("parameters") if isinstance(entry.get("parameters"), dict) else {}
        raw = str(params.get("mission_sha256") or "").strip()
    return _scrub_text(raw)


def _entry_runtime_identity(entry: dict) -> dict | None:
    raw = entry.get("runtime_identity")
    if isinstance(raw, dict) and raw:
        scrubbed = _scrub_json_value(raw)
        return scrubbed if isinstance(scrubbed, dict) else None
    return None


def _resolve_entry_provenance_dimensions(entry: dict) -> dict:
    import journal_store
    return journal_store.normalise_provenance_dimensions(entry)


def _is_synthetic_journal_entry(entry: dict) -> bool:
    """Return True when a journal entry carries explicit synthetic attribution."""
    if not isinstance(entry, dict):
        return False
    sp = entry.get("synthetic_provenance")
    if isinstance(sp, dict) and sp.get("is_synthetic") is True:
        return True
    origin = str(entry.get("effective_origin_class") or entry.get("origin_class") or "").strip().lower()
    truth = str(entry.get("effective_truth_domain") or entry.get("truth_domain") or "").strip().lower()
    return origin == "synthetic" or truth == "synthetic"


def _compute_journal_manifest_counts(entries, amendment_rows) -> dict:
    """Compute manifest summary counts in a single streaming pass with O(1) memory."""
    entry_count = 0
    synthetic_count = 0
    entries_with_evidence = 0
    content_origin_counts: dict[str, int] = {}
    execution_method_counts: dict[str, int] = {}
    device_environment_counts: dict[str, int] = {}
    activity_outcome_counts: dict[str, int] = {}
    practitioner_verdict_counts: dict[str, int] = {}
    evidence_status_counts: dict[str, int] = {}
    channel_counts: dict[str, int] = {}
    outcome_counts: dict[str, int] = {}

    for entry in entries or ():
        if not isinstance(entry, dict):
            continue
        entry_count += 1
        if _is_synthetic_journal_entry(entry):
            synthetic_count += 1
        dims = _resolve_entry_provenance_dimensions(entry)
        co = dims["content_origin"]
        em = dims["execution_method"]
        de = dims["device_environment"]
        ao = dims["activity_outcome"]
        pv = dims["practitioner_verdict"]
        ev = dims["observed_evidence"]
        ev_status = str(ev.get("status") or "none")
        content_origin_counts[co] = content_origin_counts.get(co, 0) + 1
        execution_method_counts[em] = execution_method_counts.get(em, 0) + 1
        device_environment_counts[de] = device_environment_counts.get(de, 0) + 1
        activity_outcome_counts[ao] = activity_outcome_counts.get(ao, 0) + 1
        practitioner_verdict_counts[pv] = practitioner_verdict_counts.get(pv, 0) + 1
        evidence_status_counts[ev_status] = evidence_status_counts.get(ev_status, 0) + 1
        if int(ev.get("count") or 0) > 0:
            entries_with_evidence += 1
        params = _effective_parameters(entry)
        chan_raw = entry.get("channel") or (params.get("channel") if isinstance(params, dict) else "") or entry.get("entry_kind") or "unknown"
        chan_key = _scrub_text(str(chan_raw).strip().lower()) or "unknown"
        channel_counts[chan_key] = channel_counts.get(chan_key, 0) + 1
        ro_key = _scrub_text(str(entry.get("run_outcome") or "not_attempted").strip().lower()) or "not_attempted"
        outcome_counts[ro_key] = outcome_counts.get(ro_key, 0) + 1

    amendment_count = 0
    for am in amendment_rows or ():
        if isinstance(am, dict):
            amendment_count += 1

    prov_summary = {
        "has_synthetic_entries": synthetic_count > 0,
        "synthetic_entry_count": synthetic_count,
        "content_origin_counts": dict(sorted(content_origin_counts.items())),
        "execution_method_counts": dict(sorted(execution_method_counts.items())),
        "device_environment_counts": dict(sorted(device_environment_counts.items())),
        "activity_outcome_counts": dict(sorted(activity_outcome_counts.items())),
        "practitioner_verdict_counts": dict(sorted(practitioner_verdict_counts.items())),
        "observed_evidence_status_counts": dict(sorted(evidence_status_counts.items())),
        "entries_with_evidence_count": entries_with_evidence,
    }
    return {
        "entry_count": entry_count,
        "amendment_count": amendment_count,
        "has_synthetic_entries": synthetic_count > 0,
        "synthetic_entry_count": synthetic_count,
        "content_origin_counts": prov_summary["content_origin_counts"],
        "execution_method_counts": prov_summary["execution_method_counts"],
        "device_environment_counts": prov_summary["device_environment_counts"],
        "activity_outcome_counts": prov_summary["activity_outcome_counts"],
        "practitioner_verdict_counts": prov_summary["practitioner_verdict_counts"],
        "channel_counts": dict(sorted(channel_counts.items())),
        "outcome_counts": dict(sorted(outcome_counts.items())),
        "provenance_summary": prov_summary,
    }


def _scrub_journal_entry(entry: dict) -> dict:
    clean: dict = {}
    for k, v in entry.items():
        if k == "evidence_refs":
            clean[k] = _scrub_journal_evidence_refs(v)
        elif k == "amendments" and isinstance(v, list):
            clean[k] = [_scrub_journal_entry(a) if isinstance(a, dict) else _scrub_json_value(a) for a in v]
        elif k in {"parameters", "effective_parameters"}:
            clean[k] = _scrub_json_value(v)
        elif k in {"source_key"}:
            continue
        elif isinstance(v, str):
            clean[k] = _scrub_text(
                v,
                _skip_legacy_udid=bool(_HASH_LIKE_KEY_RE.search(str(k))),
                _skip_uuid=bool(_IDENTITY_KEY_SKIP_UUID_RE.match(str(k))),
            )
        else:
            clean[k] = _scrub_json_value(v, _key_name=str(k))
    if "provenance_dimensions" not in clean:
        clean["provenance_dimensions"] = _scrub_json_value(_resolve_entry_provenance_dimensions(entry))
    clean["epistemic_stages"] = _scrub_json_value(_entry_epistemic_stages(entry))
    int_fields = _entry_intervention_fields(entry)
    for ikey, ival in int_fields.items():
        if ikey in {"skip_reason", "prior_hard_blocked_reason"} and ival and not clean.get(ikey):
            clean[ikey] = ival
        else:
            clean.setdefault(ikey, ival)
    manual_mode = _entry_manual_mode(entry)
    if manual_mode or "manual_mode" not in clean:
        clean["manual_mode"] = manual_mode
    return clean


def _allowed_journal_evidence_roots() -> list[Path]:
    roots: list[Path] = []
    try:
        roots.append(wb.DATA.resolve())
    except OSError:
        pass
    try:
        res = wb.RESEARCH.resolve()
        if res.is_dir() and len(res.parts) > 2:
            roots.append(res)
    except OSError:
        pass
    return roots


def _is_within_allowed_roots(resolved: Path, roots: list[Path]) -> bool:
    for root in roots:
        try:
            resolved.relative_to(root)
            return True
        except ValueError:
            continue
    return False


def _journal_evidence_integrity_notes_bytes(skipped_items: list[dict]) -> bytes | None:
    if not skipped_items:
        return None
    lines = [
        "PUMA Canvas Journal Evidence Integrity Notice",
        f"Exported UTC: {wb.now()}",
        f"Skipped / excluded evidence references: {len(skipped_items)}",
        "",
        "Limit: 64 MiB per artefact and 256 MiB combined. Only verified files inside workspace roots are packaged.",
        "Skipped evidence files (never packaged as verified evidence):",
    ]
    for it in skipped_items:
        lines.append(
            f"- [{it['status']}] entry={it['entry_id'] or 'unknown'} file={it['filename']} "
            f"expected={it['expected_sha256'] or 'none'} actual={it['actual_sha256'] or 'unavailable'} "
            f"reason={it['reason']}"
        )
    return ("\n".join(lines) + "\n").encode("utf-8")


def _collect_journal_evidence_files(
    entries: list[dict],
    *,
    skipped_out: list[dict] | None = None,
) -> tuple[list[tuple[str, bytes]], list[dict]]:
    """Collect existing local screenshot/evidence files confined to workspace roots."""
    files: list[tuple[str, bytes]] = []
    index_items: list[dict] = []
    seen_paths: set[str] = set()
    used_arc: set[str] = set()
    remaining_budget = 256 * 1024 * 1024
    allowed_roots = _allowed_journal_evidence_roots()
    counter = 0

    def _record_skip(entry_id: str, filename: str, status: str, reason: str, expected_sha: str = "", actual_sha: str = "") -> None:
        if skipped_out is not None:
            skipped_out.append({
                "entry_id": entry_id,
                "filename": _safe_archive_component(filename, fallback="evidence"),
                "status": status,
                "reason": reason,
                "expected_sha256": expected_sha,
                "actual_sha256": actual_sha,
            })

    for entry in entries:
        entry_id = str(entry.get("id") or "")
        refs = entry.get("evidence_refs")
        if not isinstance(refs, list):
            continue
        for ref in refs:
            if not isinstance(ref, dict):
                continue
            raw_path = ""
            for pk in ("path", "absolute_path", "screenshot_path", "file_path"):
                cand = ref.get(pk)
                if isinstance(cand, str) and cand.strip():
                    raw_path = cand.strip()
                    break
            if not raw_path:
                continue
            kind = str(ref.get("kind") or "evidence").strip().lower()
            fpath = Path(raw_path)
            suffix = fpath.suffix.lower()
            if kind not in _JOURNAL_EVIDENCE_KINDS and suffix not in _JOURNAL_EVIDENCE_SUFFIXES:
                continue
            expected_sha = str(ref.get("sha256") or "").strip().lower()
            disp_name = fpath.name or "evidence"
            if fpath.is_symlink():
                try:
                    resolved_sym = fpath.resolve()
                except OSError:
                    _record_skip(entry_id, disp_name, "outside_workspace", "symlink could not be resolved", expected_sha)
                    continue
                if not _is_within_allowed_roots(resolved_sym, allowed_roots):
                    _record_skip(entry_id, disp_name, "outside_workspace", "symlink target escapes workspace roots", expected_sha)
                    continue
            try:
                resolved_path = fpath.resolve()
            except OSError:
                _record_skip(entry_id, disp_name, "unreadable", "path could not be resolved", expected_sha)
                continue
            if not _is_within_allowed_roots(resolved_path, allowed_roots):
                _record_skip(entry_id, disp_name, "outside_workspace", "path is outside allowed workspace roots", expected_sha)
                continue
            if not resolved_path.is_file():
                _record_skip(entry_id, disp_name, "missing", "referenced file was not found on disk", expected_sha)
                continue
            resolved = str(resolved_path)
            if resolved in seen_paths:
                continue
            try:
                with resolved_path.open("rb") as fh:
                    data = fh.read(min(_ARCHIVE_MAX_FILE_BYTES, remaining_budget) + 1)
            except OSError:
                _record_skip(entry_id, disp_name, "unreadable", "file could not be read", expected_sha)
                continue
            if len(data) > min(_ARCHIVE_MAX_FILE_BYTES, remaining_budget):
                _record_skip(entry_id, disp_name, "oversized", "file exceeds archive size limit", expected_sha)
                continue
            digest = hashlib.sha256(data).hexdigest().lower()
            if expected_sha and digest != expected_sha:
                _record_skip(entry_id, disp_name, "hash_mismatch", "SHA-256 digest does not match recorded digest", expected_sha, digest)
                continue
            seen_paths.add(resolved)
            counter += 1
            safe_name = _safe_archive_component(resolved_path.name, fallback=f"evidence-{counter}")
            arc_path = f"evidence/{counter:03d}_{safe_name}"
            bump = 1
            while arc_path in used_arc:
                bump += 1
                arc_path = f"evidence/{counter:03d}_{bump}_{safe_name}"
            used_arc.add(arc_path)
            files.append((arc_path, data))
            remaining_budget -= len(data)
            index_items.append({
                "archive_path": arc_path,
                "filename": safe_name,
                "kind": kind or "evidence",
                "entry_id": entry_id,
                "bytes": len(data),
                "sha256": digest,
            })
    return files, index_items


def _format_offset_duration(offset_ms: int) -> str:
    sign = "+" if offset_ms >= 0 else "-"
    total_s = abs(int(round(offset_ms / 1000.0)))
    if total_s < 60:
        return f"{sign}{total_s}s"
    hours, rem = divmod(total_s, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{sign}{hours}h {minutes:02d}m" + (f" {secs:02d}s" if secs else "")
    return f"{sign}{minutes}m" + (f" {secs:02d}s" if secs else "")


def _format_phone_time_columns(entry: dict) -> tuple[str, str]:
    """Return (phone_datetime_display, phone_tz_offset_display) for side-by-side journal exports."""
    reported_raw = str(entry.get("device_reported_at") or "").strip()
    dev_tz = str(entry.get("device_timezone") or "").strip()
    raw_off = entry.get("device_clock_offset_ms")
    source = str(entry.get("device_clock_source") or "").strip().lower()
    has_off = isinstance(raw_off, (int, float)) and not isinstance(raw_off, bool)
    off_str = _format_offset_duration(int(raw_off)) if has_off else ""

    if dev_tz and off_str:
        if source == "manual":
            tz_disp = f"Manual: {dev_tz} ({off_str})"
        elif source == "adb":
            tz_disp = f"ADB: {dev_tz} ({off_str})"
        else:
            tz_disp = f"Source not recorded: {dev_tz} ({off_str})"
    elif off_str:
        if source == "manual":
            tz_disp = f"Manual: {off_str}"
        elif source == "adb":
            tz_disp = f"ADB: {off_str}"
        else:
            tz_disp = f"Source not recorded: {off_str}"
    elif dev_tz:
        if source == "manual":
            tz_disp = f"Manual: {dev_tz}"
        elif source == "adb":
            tz_disp = f"ADB: {dev_tz}"
        else:
            tz_disp = f"Source not recorded: {dev_tz}"
    else:
        tz_disp = ""

    if not reported_raw:
        return "", tz_disp

    target_tz = "UTC"
    if dev_tz:
        try:
            target_tz = canvas_tz.normalize_timezone(dev_tz, default="UTC")
        except Exception:
            target_tz = "UTC"
    dt_disp = _format_csv_timestamp(reported_raw, target_tz)
    if not dt_disp:
        dt_disp = reported_raw
    if dt_disp:
        if source == "manual":
            dt_disp = f"{dt_disp} (manual)"
        elif source == "adb":
            dt_disp = f"{dt_disp} (ADB)"
        else:
            dt_disp = f"{dt_disp} (source not recorded)"
    return dt_disp, tz_disp


def _clean_id_list(values: list[str] | None, field_name: str) -> list[str]:
    if values is None:
        return []
    if not isinstance(values, list):
        raise ValueError(f"{field_name} must be a list of strings.")
    deduped: list[str] = []
    for raw in values:
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError(f"Every {field_name} entry must be a non-empty string.")
        item = raw.strip()
        if item not in deduped:
            deduped.append(item)
    return deduped


def _format_active_filters_text(active_filters: dict | None) -> str:
    if not isinstance(active_filters, dict) or not active_filters:
        return "None (full scope)"
    parts: list[str] = []
    for k, v in active_filters.items():
        if v is None or v == "" or v == [] or v == {}:
            continue
        if isinstance(v, (list, tuple, set)):
            joined = ", ".join(str(x) for x in v if str(x).strip())
            if joined:
                parts.append(f"{k}: {joined}")
        elif isinstance(v, dict):
            nested = ", ".join(f"{nk}={nv}" for nk, nv in v.items() if nv not in (None, "", [], {}))
            if nested:
                parts.append(f"{k}: {nested}")
        else:
            parts.append(f"{k}: {v}")
    return _scrub_text(" | ".join(parts)) if parts else "None (full scope)"


def _format_id_list_text(values: list[str] | None, empty_label: str) -> str:
    clean = [str(v).strip() for v in (values or []) if str(v).strip()]
    return _scrub_text(", ".join(clean)) if clean else empty_label


def _journal_exec_state_key(entry: dict) -> str:
    ro = str(entry.get("run_outcome") or "").strip().lower()
    if entry.get("effective_retracted") or entry.get("retracted"):
        return "retracted"
    if _is_entry_cancelled(entry) or ro in {"skipped", "not executed", "not_executed"}:
        return "skipped"
    if ro in {"failed", "error"}:
        return "failed"
    if _is_entry_partial(entry):
        return "partial"
    if ro in {"passed", "ok", "success", "completed"}:
        return "passed"
    if ro == "manual" or entry.get("entry_kind") == "manual_activity":
        return "manual"
    return "inconclusive"


def _entry_matches_export_filters(
    entry: dict,
    *,
    app_filter: set[str],
    outcomes_filter: set[str],
    triage_key: str,
    col_filters: dict | None,
) -> bool:
    if app_filter:
        e_app_id = str(entry.get("app_id") or "").strip().lower()
        e_app_name = str(entry.get("app_name") or "").strip().lower()
        if e_app_id not in app_filter and e_app_name not in app_filter:
            return False
    po = str(entry.get("effective_practitioner_outcome") or entry.get("practitioner_outcome") or "unreviewed").strip().lower()
    ro = str(entry.get("run_outcome") or "").strip().lower()
    ek = _journal_exec_state_key(entry)
    if outcomes_filter and po not in outcomes_filter and ro not in outcomes_filter and ek not in outcomes_filter:
        return False
    if triage_key:
        if triage_key == "confirmed" and po != "confirmed":
            return False
        if triage_key == "partial" and po != "partial" and not _is_entry_partial(entry):
            return False
        if triage_key == "failed" and po != "failed" and ro != "failed":
            return False
        if triage_key == "unable" and po != "unable_to_confirm":
            return False
        if triage_key == "unreviewed" and po != "unreviewed":
            return False
        if triage_key == "manual" and entry.get("entry_kind") != "manual_activity":
            return False
        if triage_key == "amendments" and int(entry.get("amendment_count") or 0) <= 0 and entry.get("entry_kind") != "amendment":
            return False
        if triage_key == "retracted" and not _entry_is_retracted(entry):
            return False
    if isinstance(col_filters, dict) and col_filters:
        if col_filters.get("hide_skipped") and ro in {"skipped", "not executed", "not_executed", "cancelled"}:
            return False
        if col_filters.get("clock_skew_only") and not entry.get("clock_discrepancy"):
            return False
        exec_states = {str(x).strip().lower() for x in (col_filters.get("exec_states") or []) if str(x).strip()}
        if exec_states and ek not in exec_states:
            return False
        verdicts = {str(x).strip().lower() for x in (col_filters.get("verdicts") or []) if str(x).strip()}
        if verdicts and po not in verdicts:
            return False
        ev_mode = str(col_filters.get("evidence_mode") or "").strip().lower()
        refs = entry.get("evidence_refs") if isinstance(entry.get("evidence_refs"), list) else []
        if ev_mode == "screenshot":
            has_shot = any(
                isinstance(r, dict) and (
                    str(r.get("kind") or "").strip().lower() == "screenshot"
                    or Path(str(r.get("path") or r.get("filename") or "")).suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".gif"}
                )
                for r in refs
            )
            if not has_shot:
                return False
        elif ev_mode == "any" and not refs:
            return False
        elif ev_mode == "none" and refs:
            return False
        id_q = str(col_filters.get("id") or "").strip().lower()
        if id_q:
            seq_val = int(entry.get("seq") or 0)
            disp_id = f"jrn-{seq_val:04d}" if seq_val > 0 else str(entry.get("id") or "").lower()
            if id_q not in disp_id and id_q not in str(entry.get("id") or "").lower():
                return False
        act_q = str(col_filters.get("activity") or "").strip().lower()
        if act_q:
            hay = " ".join([
                str(entry.get("effective_action_label") or ""),
                str(entry.get("effective_intended_activity") or ""),
                str(entry.get("action_label") or ""),
                str(entry.get("action_id") or ""),
                str(entry.get("effective_session_name") or ""),
                str(entry.get("scenario_name") or ""),
                json.dumps(_effective_parameters(entry) or {}, ensure_ascii=False, default=str),
            ]).lower()
            if act_q not in hay:
                return False
        notes_q = str(col_filters.get("notes") or "").strip().lower()
        if notes_q:
            note_val = _effective_note(entry).lower()
            if notes_q not in note_val:
                return False
    return True


def _scrub_diff_value(field_label: str, raw_val: object) -> str:
    """Scrub a single audit-diff value, redacting sensitive field names even without key=value syntax."""
    kl = re.sub(r"[^a-z0-9]+", "_", str(field_label or "").strip().lower()).strip("_")
    if _is_sensitive_diff_field(kl):
        if isinstance(raw_val, (dict, list)):
            return json.dumps(_scrub_json_value(raw_val, _redact_scalars=True), ensure_ascii=False, sort_keys=True, default=str)
        return "[REDACTED]" if raw_val not in (None, "") else ""
    if isinstance(raw_val, (dict, list)):
        return json.dumps(_scrub_json_value(raw_val), ensure_ascii=False, sort_keys=True, default=str)
    return _scrub_text(raw_val)


def _extract_diff_pair(entry: dict) -> tuple[object, object]:
    for ok in ("old", "old_value", "before", "from"):
        if ok in entry:
            old_raw = entry.get(ok)
            break
    else:
        old_raw = ""
    for nk in ("new", "new_value", "after", "to"):
        if nk in entry:
            new_raw = entry.get(nk)
            break
    else:
        new_raw = ""
    return old_raw, new_raw


def _format_audit_diff_summary(record: dict) -> str:
    """Format a compact, scrubbed human-readable summary and field diff for an audit event."""
    parts: list[str] = []
    summary = _scrub_text(record.get("summary") or "")
    if summary:
        parts.append(summary)
    details = record.get("details")
    if isinstance(details, dict):
        changes = details.get("changes") or details.get("diff") or details.get("field_diffs")
        if isinstance(changes, list) and changes:
            diff_bits: list[str] = []
            for ch in changes:
                if not isinstance(ch, dict):
                    continue
                raw_lbl = str(ch.get("label") or ch.get("field") or "")
                lbl = _scrub_text(raw_lbl)
                old_raw, new_raw = _extract_diff_pair(ch)
                old_v = _scrub_diff_value(raw_lbl, old_raw)
                new_v = _scrub_diff_value(raw_lbl, new_raw)
                if lbl:
                    diff_bits.append(f"{lbl}: {old_v!r} -> {new_v!r}")
            if diff_bits:
                parts.append("; ".join(diff_bits))
        elif isinstance(changes, dict) and changes:
            diff_bits = []
            for k, v in changes.items():
                if isinstance(v, dict) and any(ak in v for ak in ("old", "old_value", "before", "from", "new", "new_value", "after", "to")):
                    old_raw, new_raw = _extract_diff_pair(v)
                    old_v = _scrub_diff_value(k, old_raw)
                    new_v = _scrub_diff_value(k, new_raw)
                    diff_bits.append(f"{_scrub_text(k)}: {old_v!r} -> {new_v!r}")
                else:
                    diff_bits.append(f"{_scrub_text(k)}: {_scrub_diff_value(k, v)}")
            if diff_bits:
                parts.append("; ".join(diff_bits))
        if not parts:
            scrubbed_det = _scrub_json_value(details)
            if scrubbed_det:
                parts.append(json.dumps(scrubbed_det, ensure_ascii=False, sort_keys=True, default=str))
    return " | ".join(p for p in parts if p)


def _combined_phone_audit_rows(pp: dict) -> list[dict]:
    """Merge and sort scrubbed audit events and environment transitions for a phone profile."""
    rows: list[dict] = []
    for ev in pp.get("audit_logs") or []:
        if not isinstance(ev, dict):
            continue
        ts_raw = str(ev.get("occurred_at") or "")
        rows.append({
            "id": _scrub_text(ev.get("id") or ""),
            "occurred_at": ts_raw,
            "event_type": _scrub_text(ev.get("event_type") or ""),
            "actor": _scrub_text(ev.get("actor") or ""),
            "summary": _format_audit_diff_summary(ev),
        })
    for tr in pp.get("environment_transitions") or []:
        if not isinstance(tr, dict):
            continue
        ts_raw = str(tr.get("transition_at") or "")
        tr_bits = [f"Epoch {tr.get('previous_epoch_id') or 'none'} -> {tr.get('environment_epoch_id') or ''}"]
        if tr.get("snapshot_name"):
            tr_bits.append(f"snapshot={tr.get('snapshot_name')}")
        if tr.get("clock_offset_ms") is not None:
            tr_bits.append(f"clock_offset_ms={tr.get('clock_offset_ms')}")
        rows.append({
            "id": _scrub_text(tr.get("id") or ""),
            "occurred_at": ts_raw,
            "event_type": _scrub_text(f"transition:{tr.get('event_type') or ''}"),
            "actor": _scrub_text(tr.get("actor") or ""),
            "summary": _scrub_text(" | ".join(tr_bits)),
        })
    rows.sort(key=lambda item: item["occurred_at"], reverse=True)
    return rows


_PHONE_PROFILE_REDACT_KEYS = frozenset({
    "hardware_serial",
    "phone_number",
    "phone_number_2",
    "imei",
    "imei_2",
    "primary_account_email",
    "imsi",
    "iccid",
    "msisdn",
    "udid",
    "device_udid",
})


def _redact_profile_scalar(val: object) -> str:
    txt = str(val or "").strip()
    return "[REDACTED]" if txt else ""


def _redact_phone_profile_dict(obj: object) -> object:
    if isinstance(obj, list):
        return [_redact_phone_profile_dict(item) for item in obj]
    if not isinstance(obj, dict):
        return obj
    out: dict = {}
    for k, v in obj.items():
        kl = str(k).lower()
        if kl in _PHONE_PROFILE_REDACT_KEYS:
            out[str(k)] = "[REDACTED]" if v not in (None, "") else v
        elif kl == "primary_account" and isinstance(v, dict):
            pa = dict(v)
            if pa.get("email") not in (None, ""):
                pa["email"] = "[REDACTED]"
            out[str(k)] = _scrub_json_value(pa)
        elif kl == "email" and isinstance(v, str) and v.strip():
            out[str(k)] = _EMAIL_RE.sub("[EMAIL_REDACTED]", v)
        elif isinstance(v, (dict, list)):
            out[str(k)] = _redact_phone_profile_dict(v)
        else:
            out[str(k)] = v
    return out


def _extract_primary_account_label(rec: dict) -> str:
    """Format a compact display string for a phone profile's primary account with email redacted."""
    pa = rec.get("primary_account")
    if isinstance(pa, dict):
        email_redacted = "[REDACTED]" if str(pa.get("email") or "").strip() else ""
        bits = [
            _scrub_text(pa.get("display_name") or ""),
            email_redacted,
        ]
        acct_type = _scrub_text(pa.get("type") or "")
        main = " / ".join(b for b in bits if b)
        if main and acct_type:
            return f"{main} ({acct_type})"
        if main:
            return main
        if acct_type:
            return acct_type
    return ""


def _collect_journal_phone_profiles(
    selected_devices: list[str] | None,
    entries: list[dict] | None,
    phones_out: list[dict] | None,
) -> list[dict]:
    """Collect scrubbed Device Manager metadata, apps, accounts, snapshots, and audit logs for Journal phones."""
    try:
        from puma_canvas import farm_service
    except Exception:
        farm_service = None  # type: ignore[assignment]

    farm_devices: list[dict] = []
    if farm_service is not None:
        try:
            # Read farm_devices directly without calling reap_stale_leases() during read-only export.
            with wb.transaction() as db:
                has_tbl = db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'farm_devices'"
                ).fetchone()
                if has_tbl:
                    rows = db.execute(
                        "SELECT * FROM farm_devices ORDER BY archived ASC, last_seen_at DESC, friendly_name ASC"
                    ).fetchall()
                    farm_devices = [farm_service._row_to_device(r) for r in rows]
        except Exception:
            _LOG.warning("Failed to read farm_devices for journal phone profiles.", exc_info=True)
            farm_devices = []

    label_by_id: dict[str, str] = {}
    for p in phones_out or []:
        if not isinstance(p, dict):
            continue
        pid = str(p.get("device_id") or "").strip()
        plbl = str(p.get("device_label") or "").strip()
        if pid and plbl and pid not in label_by_id:
            label_by_id[pid] = plbl
    for e in entries or []:
        if not isinstance(e, dict):
            continue
        did = str(e.get("device_id") or "").strip()
        dlbl = str(e.get("device_label") or "").strip()
        if did and dlbl and did not in label_by_id:
            label_by_id[did] = dlbl
        cid = str(e.get("counterparty_device_id") or "").strip()
        clbl = str(e.get("counterparty_device_label") or "").strip()
        if cid and clbl and cid not in label_by_id:
            label_by_id[cid] = clbl

    target_ids: list[str] = []
    seen_targets: set[str] = set()

    def _add_target(raw_id: object) -> None:
        tid = str(raw_id or "").strip()
        if tid and tid not in seen_targets:
            seen_targets.add(tid)
            target_ids.append(tid)

    clean_selected = [str(x or "").strip() for x in (selected_devices or []) if str(x or "").strip()]
    if clean_selected:
        for sid in clean_selected:
            _add_target(sid)
    else:
        for e in entries or []:
            if not isinstance(e, dict):
                continue
            _add_target(e.get("device_id"))
            _add_target(e.get("counterparty_device_id"))
        for p in phones_out or []:
            if not isinstance(p, dict):
                continue
            _add_target(p.get("device_id"))

    if not target_ids:
        return []

    by_id: dict[str, dict] = {}
    by_canvas_id: dict[str, dict] = {}
    by_serial: dict[str, dict] = {}
    by_hw_serial: dict[str, dict] = {}
    for d in farm_devices:
        if not isinstance(d, dict):
            continue
        prof = d.get("profile") if isinstance(d.get("profile"), dict) else {}
        det = d.get("details") if isinstance(d.get("details"), dict) else {}
        did = str(d.get("id") or "").strip()
        cid = str(d.get("canvas_device_id") or det.get("canvas_device_id") or "").strip()
        ser = str(d.get("serial") or "").strip()
        hw = str(prof.get("hardware_serial") or "").strip()
        if did and did not in by_id:
            by_id[did] = d
        if cid and cid not in by_canvas_id:
            by_canvas_id[cid] = d
        if ser and ser not in by_serial:
            by_serial[ser] = d
        if hw and hw not in by_hw_serial:
            by_hw_serial[hw] = d

    results: list[dict] = []
    for tid in target_ids:
        dev = by_id.get(tid) or by_canvas_id.get(tid) or by_serial.get(tid) or by_hw_serial.get(tid)
        if not dev:
            results.append({
                "device_id": _scrub_text(tid),
                "matched_in_device_manager": False,
                "label": _scrub_text(label_by_id.get(tid) or tid),
                "accounts": [],
                "installed_apps": [],
                "state_records": [],
                "audit_logs": [],
                "environment_transitions": [],
            })
            continue

        farm_id = str(dev.get("id") or "").strip()
        raw_profile = dev.get("profile") if isinstance(dev.get("profile"), dict) else {}
        raw_details = dev.get("details") if isinstance(dev.get("details"), dict) else {}
        raw_serial = str(dev.get("serial") or "")
        adb_endpoint = raw_serial if ":" in raw_serial else ""
        canvas_dev_id = str(dev.get("canvas_device_id") or raw_details.get("canvas_device_id") or "")
        hardware_serial = str(raw_profile.get("hardware_serial") or "")
        friendly_name = str(dev.get("friendly_name") or "")
        label = friendly_name or label_by_id.get(tid) or tid
        make = str(raw_profile.get("make") or dev.get("manufacturer") or "")
        manufacturer = str(dev.get("manufacturer") or raw_profile.get("make") or "")
        model = str(dev.get("model") or "")
        os_version = str(raw_profile.get("os_version") or dev.get("android_version") or "")
        os_build = str(raw_profile.get("os_build") or dev.get("build_fingerprint") or "")
        primary_account = _scrub_json_value({
            "type": raw_profile.get("primary_account_type") or "",
            "email": _redact_profile_scalar(raw_profile.get("primary_account_email")),
            "display_name": raw_profile.get("primary_account_display_name") or "",
            "added_at": raw_profile.get("primary_account_added_at") or "",
        })

        accounts: list[dict] = []
        state_records: list[dict] = []
        audit_logs: list[dict] = []
        environment_transitions: list[dict] = []
        if farm_service is not None and farm_id:
            try:
                raw_accounts = farm_service.list_account_aliases(farm_id) or []
                accounts = _redact_phone_profile_dict(_scrub_json_value(raw_accounts))
            except Exception:
                accounts = []
            try:
                raw_snaps = farm_service.list_snapshots(farm_id, limit=100) or []
                state_records = _redact_phone_profile_dict(_scrub_json_value(raw_snaps))
            except Exception:
                state_records = []
            try:
                raw_events = farm_service.list_device_events(farm_id, limit=200) or []
                audit_logs = _redact_phone_profile_dict(_scrub_json_value(raw_events))
            except Exception:
                audit_logs = []
            try:
                raw_trans = farm_service.list_environment_transitions(farm_id, limit=100) or []
                environment_transitions = _redact_phone_profile_dict(_scrub_json_value(raw_trans))
            except Exception:
                environment_transitions = []

        raw_apps: list = []
        for candidate in (
            raw_profile.get("installed_apps"),
            dev.get("installed_apps"),
            dev.get("packages"),
        ):
            if isinstance(candidate, list) and candidate:
                raw_apps = candidate
                break
        if not raw_apps and state_records and isinstance(state_records[0], dict):
            snap_payload = state_records[0].get("snapshot") if isinstance(state_records[0].get("snapshot"), dict) else state_records[0]
            for skey in ("installed_apps", "apps", "packages"):
                scand = snap_payload.get(skey)
                if isinstance(scand, list) and scand:
                    raw_apps = scand
                    break
        installed_apps = _scrub_json_value(raw_apps)

        profile_scrubbed = _redact_phone_profile_dict(_scrub_json_value(raw_profile))
        identity = _redact_phone_profile_dict(_scrub_json_value({
            "device_id": tid,
            "farm_device_id": farm_id,
            "canvas_device_id": canvas_dev_id,
            "friendly_name": friendly_name,
            "label": label,
            "manufacturer": manufacturer,
            "make": make,
            "model": model,
            "model_variant": raw_profile.get("model_variant") or "",
            "platform": raw_profile.get("platform") or "",
            "os_version": os_version,
            "os_build": os_build,
            "security_patch": raw_profile.get("security_patch") or "",
            "hardware_serial": _redact_profile_scalar(hardware_serial),
            "adb_endpoint": adb_endpoint,
            "environment_kind": dev.get("environment_kind") or "",
            "phone_number": _redact_profile_scalar(raw_profile.get("phone_number")),
            "phone_number_2": _redact_profile_scalar(raw_profile.get("phone_number_2")),
            "imei": _redact_profile_scalar(raw_profile.get("imei")),
            "imei_2": _redact_profile_scalar(raw_profile.get("imei_2")),
            "carrier": raw_profile.get("carrier") or "",
            "carrier_2": raw_profile.get("carrier_2") or "",
            "timezone": dev.get("timezone") or "",
            "locale": dev.get("locale") or "",
            "availability": dev.get("availability") or "",
            "operational_state": dev.get("operational_state") or "",
            "primary_account": primary_account,
            "last_seen_at": dev.get("last_seen_at") or "",
            "archived": bool(dev.get("archived")),
        }))

        results.append({
            "device_id": _scrub_text(tid),
            "farm_device_id": _scrub_text(farm_id),
            "canvas_device_id": _scrub_text(canvas_dev_id),
            "matched_in_device_manager": True,
            "label": _scrub_text(label),
            "friendly_name": _scrub_text(friendly_name),
            "manufacturer": _scrub_text(manufacturer),
            "make": _scrub_text(make),
            "model": _scrub_text(model),
            "os_version": _scrub_text(os_version),
            "os_build": _scrub_text(os_build),
            "hardware_serial": _redact_profile_scalar(hardware_serial),
            "adb_endpoint": _scrub_text(adb_endpoint),
            "environment_kind": _scrub_text(dev.get("environment_kind") or ""),
            "phone_number": _redact_profile_scalar(raw_profile.get("phone_number")),
            "phone_number_2": _redact_profile_scalar(raw_profile.get("phone_number_2")),
            "imei": _redact_profile_scalar(raw_profile.get("imei")),
            "imei_2": _redact_profile_scalar(raw_profile.get("imei_2")),
            "timezone": _scrub_text(dev.get("timezone") or ""),
            "locale": _scrub_text(dev.get("locale") or ""),
            "availability": _scrub_text(dev.get("availability") or ""),
            "operational_state": _scrub_text(dev.get("operational_state") or ""),
            "primary_account": primary_account,
            "identity": identity,
            "profile": profile_scrubbed,
            "accounts": accounts if isinstance(accounts, list) else [],
            "installed_apps": installed_apps if isinstance(installed_apps, list) else [],
            "state_records": state_records if isinstance(state_records, list) else [],
            "audit_logs": audit_logs if isinstance(audit_logs, list) else [],
            "environment_transitions": environment_transitions if isinstance(environment_transitions, list) else [],
        })
    return results


def _collect_journal_export_context(
    *,
    scope: str,
    tz_name: str = "Europe/London",
    device_id: str = "",
    device_ids: list[str] | None = None,
    scenario_run_id: str = "",
    scenario_run_ids: list[str] | None = None,
    session_id: str = "",
    entry_ids: list[str] | None = None,
    from_iso: str = "",
    to_iso: str = "",
    search: str = "",
    where_clause: str = "",
    record_scope: str = "effective_only",
    outcome: str = "",
    outcomes: list[str] | None = None,
    entry_kind: str = "",
    origin_class: str = "",
    has_screenshot: bool = False,
    include_system_audit: bool = True,
    include_retracted: bool = True,
    include_archived_epochs: bool = True,
    app_id: str = "",
    app_ids: list[str] | None = None,
    triage: str = "",
    evidence_mode: str = "",
    col_filters: dict | None = None,
    active_filters: dict | None = None,
    sort_mode: str = "physical",
) -> dict:
    import journal_query
    import journal_store

    canonical_tz = canvas_tz.normalize_timezone(tz_name, default="Europe/London")
    scope_key = str(scope or "").strip().lower() if isinstance(scope, str) else ""
    if scope_key not in _JOURNAL_SCOPES:
        raise ValueError(
            f"Unsupported journal export scope: {scope!r}. Choose one of: {', '.join(sorted(_JOURNAL_SCOPES))}."
        )

    dev_id = str(device_id or "").strip()
    clean_dev_ids = _clean_id_list(device_ids, "device_ids")
    srun_id = str(scenario_run_id or "").strip()
    clean_srun_ids = _clean_id_list(scenario_run_ids, "scenario_run_ids")
    sess_id = str(session_id or "").strip()
    clean_app_ids = _clean_id_list(app_ids, "app_ids")
    clean_outcomes = _clean_id_list(outcomes, "outcomes")
    norm_record_scope = str(record_scope or "effective_only").strip()
    if norm_record_scope not in journal_query.RECORD_SCOPES:
        norm_record_scope = "effective_only"
    norm_search = str(search or "").strip()
    norm_where = str(where_clause or "").strip()
    norm_outcome = str(outcome or "").strip().lower()
    norm_kind = str(entry_kind or "").strip().lower()
    norm_origin = str(origin_class or "").strip().lower()
    norm_app_id = str(app_id or "").strip()
    norm_triage = str(triage or "").strip().lower()
    norm_sort = str(sort_mode or "physical").strip().lower()
    if norm_sort not in {"physical", "causal"}:
        norm_sort = "physical"

    clean_ids: list[str] | None = None
    from_utc = ""
    to_utc = ""
    scope_params: dict = {}
    scope_detail = "All participating phones and recorded journal entries"
    selected_devices: list[str] = list(dict.fromkeys([*([dev_id] if dev_id else []), *clean_dev_ids]))
    selected_sessions: list[str] = [sess_id] if sess_id else []

    if scope_key == "phone":
        merged_devs = list(dict.fromkeys([*([dev_id] if dev_id else []), *clean_dev_ids]))
        if not merged_devs:
            raise ValueError("device_id or device_ids is required for 'phone' scope.")
        if len(merged_devs) == 1:
            dev_id = merged_devs[0]
            scope_params = {"device_id": dev_id}
            scope_detail = f"Phone ID: {dev_id}"
            query_kwargs: dict = {"device_id": dev_id}
        else:
            scope_params = {"device_ids": merged_devs}
            scope_detail = f"{len(merged_devs)} selected phones"
            query_kwargs = {"device_ids": merged_devs}
    elif scope_key == "run":
        merged_sruns = list(dict.fromkeys([*([srun_id] if srun_id else []), *clean_srun_ids]))
        if not merged_sruns:
            raise ValueError("scenario_run_id or scenario_run_ids is required for 'run' scope.")
        if len(merged_sruns) == 1:
            srun_id = merged_sruns[0]
            scope_params = {"scenario_run_id": srun_id}
            scope_detail = f"Scenario run ID: {srun_id}"
            query_kwargs = {"scenario_run_id": srun_id}
        else:
            scope_params = {"scenario_run_ids": merged_sruns}
            scope_detail = f"{len(merged_sruns)} selected runs"
            query_kwargs = {"scenario_run_ids": merged_sruns}
    elif scope_key in ("selected", "page"):
        if not isinstance(entry_ids, list) or not entry_ids:
            raise ValueError(f"entry_ids must be a non-empty list for '{scope_key}' scope.")
        deduped_ids = _clean_id_list(entry_ids, "entry_ids")
        if not deduped_ids:
            raise ValueError(f"entry_ids must be a non-empty list for '{scope_key}' scope.")
        clean_ids = deduped_ids
        scope_params = {"entry_ids": clean_ids}
        if scope_key == "page":
            scope_detail = f"Visible page ({len(clean_ids)} entr{'y' if len(clean_ids) == 1 else 'ies'})"
        else:
            scope_detail = f"{len(clean_ids)} selected entr{'y' if len(clean_ids) == 1 else 'ies'}"
        query_kwargs = {"entry_ids": clean_ids}
    elif scope_key == "date_range":
        from_raw = str(from_iso or "").strip()
        to_raw = str(to_iso or "").strip()
        if not from_raw and not to_raw:
            raise ValueError("Provide at least one bound (from_iso or to_iso) for 'date_range' scope.")
        from_utc = _local_bound_to_utc_iso(from_raw, canonical_tz, is_end=False) if from_raw else ""
        to_utc = _local_bound_to_utc_iso(to_raw, canonical_tz, is_end=True) if to_raw else ""
        if from_utc and to_utc and from_utc > to_utc:
            raise ValueError("Start date/time must be on or before end date/time.")
        scope_params = {
            "from_iso_input": from_raw,
            "to_iso_input": to_raw,
            "from_iso_utc": from_utc,
            "to_iso_utc": to_utc,
            "timezone": canonical_tz,
        }
        f_disp = canvas_tz.format_timestamp(from_utc, canonical_tz) if from_utc else "Beginning"
        t_disp = canvas_tz.format_timestamp(to_utc, canonical_tz) if to_utc else "Latest"
        scope_detail = f"{f_disp} to {t_disp}"
        query_kwargs = {"from_iso": from_utc, "to_iso": to_utc}
    elif scope_key == "session":
        if not sess_id:
            raise ValueError("session_id is required for 'session' scope.")
        scope_params = {"session_id": sess_id}
        scope_detail = f"Session ID: {sess_id}"
        query_kwargs = {"session_id": sess_id}
    elif scope_key == "filtered":
        query_kwargs = {
            "record_scope": norm_record_scope,
            "include_system_audit": bool(include_system_audit),
            "include_retracted": bool(include_retracted),
            "include_archived_epochs": bool(include_archived_epochs),
            "sort_mode": norm_sort,
        }
        from_raw = str(from_iso or "").strip()
        to_raw = str(to_iso or "").strip()
        if from_raw:
            from_utc = _local_bound_to_utc_iso(from_raw, canonical_tz, is_end=False)
            query_kwargs["from_iso"] = from_utc
        if to_raw:
            to_utc = _local_bound_to_utc_iso(to_raw, canonical_tz, is_end=True)
            query_kwargs["to_iso"] = to_utc
        if from_utc and to_utc and from_utc > to_utc:
            raise ValueError("Start date/time must be on or before end date/time.")
        if dev_id:
            query_kwargs["device_id"] = dev_id
        if clean_dev_ids:
            query_kwargs["device_ids"] = clean_dev_ids
        if srun_id:
            query_kwargs["scenario_run_id"] = srun_id
        if clean_srun_ids:
            query_kwargs["scenario_run_ids"] = clean_srun_ids
        if sess_id:
            query_kwargs["session_id"] = sess_id
        if norm_search:
            query_kwargs["search"] = norm_search
        if norm_where:
            query_kwargs["where_clause"] = norm_where
        if norm_outcome:
            query_kwargs["outcome"] = norm_outcome
        if norm_kind:
            query_kwargs["entry_kind"] = norm_kind
        if norm_origin:
            query_kwargs["origin_class"] = norm_origin
        if has_screenshot:
            query_kwargs["has_screenshot"] = True
        if str(evidence_mode or "").strip():
            query_kwargs["evidence_mode"] = str(evidence_mode).strip().lower()
        if isinstance(entry_ids, list) and entry_ids:
            clean_ids = _clean_id_list(entry_ids, "entry_ids")
            if clean_ids:
                query_kwargs["entry_ids"] = clean_ids
        scope_params = {"record_scope": norm_record_scope}
    else:
        scope_params = {}
        query_kwargs = {}

    if selected_devices and "device_ids" not in query_kwargs and "device_id" not in query_kwargs:
        query_kwargs["device_ids"] = selected_devices
        scope_params["device_ids"] = selected_devices
    if clean_srun_ids and "scenario_run_ids" not in query_kwargs and "scenario_run_id" not in query_kwargs:
        query_kwargs["scenario_run_ids"] = clean_srun_ids
        scope_params["scenario_run_ids"] = clean_srun_ids

    # Count total dataset size in SQL without double-hydrating all rows in Python.
    total_matching_dataset = journal_store.count_entries(
        record_scope=norm_record_scope,
        include_system_audit=True,
        include_retracted=True,
        include_archived_epochs=True,
    )

    data = journal_store.list_entries(include_amendments=True, limit=0, **query_kwargs)
    raw_entries = sorted(
        list(data.get("entries") or []),
        key=lambda r: (str(r.get("started_at") or r.get("recorded_at") or ""), int(r.get("seq") or 0), str(r.get("id") or "")),
    )
    raw_amendments = sorted(
        list(data.get("amendment_rows") or []),
        key=lambda r: (int(r.get("seq") or 0), str(r.get("recorded_at") or ""), str(r.get("id") or "")),
    )

    app_filter = {x.lower() for x in [*([norm_app_id] if norm_app_id else []), *clean_app_ids] if x}
    outcomes_filter = {x.lower() for x in clean_outcomes if x}
    has_post_filter = bool(
        app_filter
        or outcomes_filter
        or norm_triage
        or (isinstance(col_filters, dict) and any(bool(v) for v in col_filters.values()))
    )
    if has_post_filter:
        raw_entries = [
            e for e in raw_entries
            if _entry_matches_export_filters(
                e,
                app_filter=app_filter,
                outcomes_filter=outcomes_filter,
                triage_key=norm_triage,
                col_filters=col_filters,
            )
        ]
        included_ids = {str(e.get("id") or "") for e in raw_entries}
        raw_amendments = [a for a in raw_amendments if str(a.get("amends_entry_id") or "") in included_ids]
        summary_out = {
            "total": len(raw_entries),
            "returned": sum(1 for e in raw_entries if str(e.get("run_outcome") or "").strip().casefold() == "returned" and not _is_entry_partial(e) and not _is_entry_cancelled(e)),
            "partial": sum(1 for e in raw_entries if _is_entry_partial(e) or e.get("effective_practitioner_outcome") == "partial"),
            "cancelled": sum(1 for e in raw_entries if _is_entry_cancelled(e)),
            "failed": sum(1 for e in raw_entries if e.get("run_outcome") == "failed" or e.get("effective_practitioner_outcome") == "failed"),
            "confirmed": sum(1 for e in raw_entries if e.get("effective_practitioner_outcome") == "confirmed"),
            "unable": sum(1 for e in raw_entries if e.get("effective_practitioner_outcome") == "unable_to_confirm"),
            "unreviewed": sum(1 for e in raw_entries if e.get("effective_practitioner_outcome") == "unreviewed"),
            "retracted": sum(1 for e in raw_entries if e.get("effective_retracted")),
            "manual": sum(1 for e in raw_entries if e.get("entry_kind") == "manual_activity"),
            "amendments": sum(int(e.get("amendment_count") or 0) for e in raw_entries),
        }
        pnd = journal_store.participating_phones_and_directions(raw_entries)
        phones_out = pnd["phones"]
        directions_out = pnd["directions"]
    else:
        summary_out = dict(data.get("summary") or {})
        summary_out["returned"] = sum(
            1 for e in raw_entries
            if str(e.get("run_outcome") or "").strip().casefold() == "returned" and not _is_entry_partial(e) and not _is_entry_cancelled(e)
        )
        summary_out["partial"] = sum(
            1 for e in raw_entries
            if _is_entry_partial(e) or e.get("effective_practitioner_outcome") == "partial"
        )
        summary_out["cancelled"] = sum(
            1 for e in raw_entries
            if _is_entry_cancelled(e)
        )
        phones_out = list(data.get("phones") or [])
        directions_out = list(data.get("directions") or [])

    derived_filters: dict = {}
    if isinstance(active_filters, dict):
        for k, v in active_filters.items():
            if v not in (None, "", [], {}):
                derived_filters[str(k)] = v
    if norm_search and "search" not in derived_filters:
        derived_filters["search"] = norm_search
    if norm_where and "where_clause" not in derived_filters:
        derived_filters["where_clause"] = norm_where
    if norm_record_scope != "effective_only" and "record_scope" not in derived_filters:
        derived_filters["record_scope"] = norm_record_scope
    if selected_devices and "devices" not in derived_filters and "device_ids" not in derived_filters:
        derived_filters["device_ids"] = selected_devices
    if selected_sessions and "session_id" not in derived_filters:
        derived_filters["session_id"] = selected_sessions[0]
    if app_filter and "apps" not in derived_filters and "app_ids" not in derived_filters:
        derived_filters["app_ids"] = sorted(app_filter)
    if norm_triage and "triage" not in derived_filters:
        derived_filters["triage"] = norm_triage
    if norm_outcome and "outcome" not in derived_filters:
        derived_filters["outcome"] = norm_outcome
    if outcomes_filter and "outcomes" not in derived_filters:
        derived_filters["outcomes"] = sorted(outcomes_filter)
    if norm_kind and "entry_kind" not in derived_filters:
        derived_filters["entry_kind"] = norm_kind
    if norm_origin and "origin_class" not in derived_filters:
        derived_filters["origin_class"] = norm_origin
    if has_screenshot and "has_screenshot" not in derived_filters:
        derived_filters["has_screenshot"] = True
    if from_utc and "from_iso" not in derived_filters:
        derived_filters["from_iso"] = from_utc
    if to_utc and "to_iso" not in derived_filters:
        derived_filters["to_iso"] = to_utc
    if not include_system_audit:
        derived_filters["include_system_audit"] = False
    if not include_retracted:
        derived_filters["include_retracted"] = False
    if not include_archived_epochs:
        derived_filters["include_archived_epochs"] = False
    if isinstance(col_filters, dict):
        compact_cf = {k: v for k, v in col_filters.items() if v not in (None, "", [], {}, False)}
        if compact_cf and "col_filters" not in derived_filters:
            derived_filters["col_filters"] = compact_cf
    scrubbed_active_filters = _scrub_json_value(derived_filters) if derived_filters else {}

    if scope_key == "filtered":
        filter_summary_txt = _format_active_filters_text(scrubbed_active_filters)
        scope_detail = f"{len(raw_entries)} matching entr{'y' if len(raw_entries) == 1 else 'ies'} ({filter_summary_txt})"
        scope_params["active_filters"] = scrubbed_active_filters
    elif scope_key == "phone" and dev_id and len(clean_dev_ids) <= 1:
        dev_match = next((d for d in data.get("known_devices") or [] if d.get("id") == dev_id), None)
        if dev_match and dev_match.get("label"):
            scope_detail = f"{dev_match['label']} ({dev_id})"
    elif scope_key == "session":
        sess_match = next((s for s in data.get("known_sessions") or [] if s.get("id") == sess_id), None)
        if sess_match and sess_match.get("name"):
            scope_detail = f"{sess_match['name']} ({sess_id})"

    included_count = len(raw_entries)
    excluded_count = max(0, total_matching_dataset - included_count)
    export_version = str(wb.CANVAS_BUILD)

    explicit_sruns = list(dict.fromkeys([*([srun_id] if srun_id else []), *clean_srun_ids]))
    generated_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    is_multi_phone = scope_key == "phone" and len(clean_dev_ids) > 1
    stem = _safe_journal_stem(
        scope_key,
        device_id=dev_id,
        device_count=len(clean_dev_ids),
        scenario_run_id=srun_id or (explicit_sruns[0] if len(explicit_sruns) == 1 else ""),
        session_id=sess_id,
        entry_count=len(clean_ids) if (scope_key in ("selected", "page") and clean_ids) else included_count,
        from_iso=from_utc or from_iso,
        to_iso=to_utc or to_iso,
    )
    scope_label = f"Selected phones ({len(clean_dev_ids)})" if is_multi_phone else _JOURNAL_SCOPE_LABELS[scope_key]
    entry_sruns = list(dict.fromkeys(
        str(e.get("scenario_run_id") or e.get("run_id") or "").strip()
        for e in raw_entries
        if str(e.get("scenario_run_id") or e.get("run_id") or "").strip()
    ))
    target_eo_runs = explicit_sruns if explicit_sruns else entry_sruns
    lifecycle_events: list[dict] = []
    try:
        if target_eo_runs:
            lifecycle_events = journal_store.list_environment_lifecycle_events(run_ids=target_eo_runs)
        elif selected_devices:
            for sdev in selected_devices:
                lifecycle_events.extend(journal_store.list_environment_lifecycle_events(device_id=sdev))
    except Exception:
        lifecycle_events = []

    expected_outcomes_summary: dict | None = None
    if target_eo_runs:
        try:
            from puma_canvas.expected_outcomes import summarize_expected_outcomes
            eo_rows_by_run = journal_store.get_expected_outcomes_batch(target_eo_runs)
            eo_runs: dict[str, dict] = {}
            for rid in target_eo_runs:
                eo_row = eo_rows_by_run.get(rid)
                if not eo_row:
                    continue
                eo_sum = summarize_expected_outcomes(
                    eo_row.get("expected_outcomes_json") or {"run_id": rid, "manifest_sha256": eo_row["manifest_sha256"], "steps": []},
                    negative_space=eo_row.get("negative_space_json") or None,
                )
                eo_sum["manifest_sha256"] = eo_row["manifest_sha256"]
                if eo_row.get("expected_outcomes_path"):
                    eo_sum["expected_outcomes_path"] = _scrub_text(eo_row["expected_outcomes_path"])
                eo_runs[rid] = eo_sum
            if eo_runs:
                expected_outcomes_summary = {
                    "run_count": len(eo_runs),
                    "runs": eo_runs,
                    **({"manifest_sha256": next(iter(eo_runs.values()))["manifest_sha256"]} if len(eo_runs) == 1 else {}),
                }
        except Exception:
            expected_outcomes_summary = None

    phone_profiles = _collect_journal_phone_profiles(selected_devices, raw_entries, phones_out)

    obs_devices = list(dict.fromkeys([
        *selected_devices,
        *(str(e.get("device_id") or "").strip() for e in raw_entries if str(e.get("device_id") or "").strip()),
    ]))
    obs_sruns = list(dict.fromkeys([*explicit_sruns, *entry_sruns]))
    environmental_observations = _load_observer_export_data(
        scope_key=scope_key,
        device_ids=obs_devices,
        scenario_run_ids=obs_sruns,
        from_utc=from_utc,
        to_utc=to_utc,
    )

    return {
        "scope": scope_key,
        "scope_label": scope_label,
        "scope_detail": _scrub_text(scope_detail),
        "scope_params": _scrub_json_value(scope_params),
        "included_count": included_count,
        "excluded_count": excluded_count,
        "total_matching_dataset": total_matching_dataset,
        "active_filters": scrubbed_active_filters,
        "selected_devices": selected_devices,
        "selected_sessions": selected_sessions,
        "export_version": export_version,
        "tz_name": canonical_tz,
        "generated_at": generated_at,
        "stem": stem,
        "explicit_scenario_run_ids": explicit_sruns,
        "entries": raw_entries,
        "amendment_rows": raw_amendments,
        "summary": summary_out,
        "phones": phones_out,
        "directions": directions_out,
        "phone_profiles": phone_profiles,
        **({"environment_lifecycle_events": lifecycle_events} if lifecycle_events else {}),
        **({"expected_outcomes_summary": expected_outcomes_summary} if expected_outcomes_summary else {}),
        **({"environmental_observations": environmental_observations} if environmental_observations else {}),
    }


_SIMULATED_LOCATION_LABEL_FALLBACK = "Simulated location (not physical travel)"


def _entry_simulated_location_fields(entry: dict) -> tuple[bool, str, bool, dict | None]:
    """Return (is_simulated, label, residual_possible, location_provenance) for a journal entry."""
    if not isinstance(entry, dict):
        return False, "", False, None
    raw_lp = entry.get("location_provenance")
    lp = raw_lp if isinstance(raw_lp, dict) else None
    sim = bool(entry.get("simulated_location") or (lp and lp.get("simulated_location")))
    residual = bool(
        entry.get("residual_location_state_possible")
        or (lp and lp.get("residual_location_state_possible"))
    )
    if sim:
        label = str(
            entry.get("simulated_location_label")
            or (lp.get("label") if lp else "")
            or _SIMULATED_LOCATION_LABEL_FALLBACK
        ).strip() or _SIMULATED_LOCATION_LABEL_FALLBACK
    else:
        label = ""
    return sim, label, residual, lp


def _format_location_provenance_cell(entry: dict) -> str:
    sim, label, residual, lp = _entry_simulated_location_fields(entry)
    if not sim and not residual and lp is None:
        return ""
    parts: list[str] = []
    if label:
        parts.append(label)
    if lp:
        if lp.get("planned_source"):
            parts.append(f"source={lp['planned_source']}")
        if lp.get("worker_pid"):
            parts.append(f"worker_pid={lp['worker_pid']}")
        if lp.get("session_uid"):
            parts.append(f"session_uid={lp['session_uid']}")
        if lp.get("physical_travel_claim") is False:
            parts.append("physical_travel_claim=false")
        obs_ds = lp.get("observed_driver_status")
        if obs_ds not in (None, "", {}):
            if isinstance(obs_ds, dict):
                parts.append("driver_status=" + json.dumps(_scrub_json_value(obs_ds), ensure_ascii=False, sort_keys=True))
            else:
                parts.append(f"driver_status={obs_ds}")
        cleanup_ev = lp.get("cleanup_evidence")
        if cleanup_ev not in (None, "", {}):
            if isinstance(cleanup_ev, dict):
                parts.append("cleanup=" + json.dumps(_scrub_json_value(cleanup_ev), ensure_ascii=False, sort_keys=True))
            else:
                parts.append(f"cleanup={cleanup_ev}")
        req_p = lp.get("requested_parameters")
        if isinstance(req_p, dict) and req_p:
            parts.append("requested=" + json.dumps(_scrub_json_value(req_p), ensure_ascii=False, sort_keys=True))
    if residual:
        parts.append("WARNING: Residual simulated location state possible until reset is verified")
    return _scrub_text(" | ".join(parts))


_CSV_IMPORT_NOTE = (
    "Numeric-looking IDs with leading zeros (for example '0004829') are stored as text in XLSX "
    "(strings_to_numbers=False). When opening CSV files in Apple Numbers or Microsoft Excel, "
    "import identifier columns as Text to prevent automatic leading-zero stripping."
)


def _entry_manual_mode(entry: dict) -> str:
    """Distinguish planned manual checkpoints from unplanned manual interventions."""
    if not isinstance(entry, dict):
        return ""
    explicit = str(entry.get("manual_mode") or "").strip().lower()
    if explicit in {"planned_manual_checkpoint", "unplanned_manual_intervention"}:
        return explicit
    iv = entry.get("intervention") if isinstance(entry.get("intervention"), dict) else {}
    params = _effective_parameters(entry)
    p = params if isinstance(params, dict) else {}
    aid = str(entry.get("action_id") or "").strip().lower()
    ev_type = str(p.get("event_type") or "").strip().lower()
    iv_kind = str(entry.get("intervention_kind") or iv.get("intervention_kind") or "").strip().lower()
    if (
        aid == "manual_checkpoint"
        or str(p.get("kind") or "").strip().lower() == "manual_checkpoint"
        or bool(p.get("manual_checkpoint"))
        or ev_type == "manual_checkpoint"
        or iv_kind == "manual_checkpoint"
    ):
        return "planned_manual_checkpoint"
    if (
        aid == "manual_intervention"
        or ev_type == "manual_intervention"
        or iv_kind in {
            "manual_substitution",
            "assisted_recovery",
            "operator_skipped",
            "dependency_skipped",
            "retry_attempt",
            "stop_run",
        }
    ):
        return "unplanned_manual_intervention"
    return ""


def _format_manual_mode_label(mode: str) -> str:
    return {
        "planned_manual_checkpoint": "Planned manual checkpoint",
        "unplanned_manual_intervention": "Unplanned manual intervention",
    }.get(str(mode or "").strip().lower(), "")


def _has_intervention_data(ivf: dict) -> bool:
    return bool(
        ivf.get("intervention_kind")
        or ivf.get("intervention_id")
        or ivf.get("skip_reason")
        or ivf.get("skipped_by_node_id")
        or ivf.get("recovery_of_node_id")
        or ivf.get("related_entry_id")
        or ivf.get("execution_policy")
        or ivf.get("prior_hard_blocked_reason")
    )


def _entry_intervention_fields(entry: dict) -> dict:
    """Return scrubbed intervention provenance fields for a journal entry."""
    if not isinstance(entry, dict):
        return {
            "intervention_kind": "",
            "intervention_id": "",
            "skip_reason": "",
            "skipped_by_node_id": "",
            "intervention_operator": "",
            "intervention_note": "",
            "recovery_of_node_id": "",
            "related_entry_id": "",
            "execution_policy": "",
            "prior_hard_blocked_reason": "",
            "operator_reported": False,
            "independently_verified": False,
        }
    iv = entry.get("intervention") if isinstance(entry.get("intervention"), dict) else {}
    params = entry.get("parameters") if isinstance(entry.get("parameters"), dict) else {}
    kind = str(entry.get("intervention_kind") or iv.get("intervention_kind") or "").strip()
    int_id = str(entry.get("intervention_id") or iv.get("intervention_id") or "").strip()
    skip_reason = str(entry.get("skip_reason") or iv.get("skip_reason") or "").strip()
    if not skip_reason and kind.lower() == "best_effort_skipped":
        skip_reason = "best_effort_skipped"
    skipped_by = str(entry.get("skipped_by_node_id") or iv.get("skipped_by_node_id") or "").strip()
    operator = _scrub_text(entry.get("intervention_operator") or iv.get("operator") or "")
    note = _scrub_text(entry.get("intervention_note") or iv.get("note") or "")
    rec_of = str(entry.get("recovery_of_node_id") or iv.get("recovery_of_node_id") or "").strip()
    related_id = str(entry.get("related_entry_id") or iv.get("related_entry_id") or "").strip()
    exec_policy = str(
        entry.get("execution_policy")
        or iv.get("execution_policy")
        or params.get("execution_policy")
        or ""
    ).strip()
    prior_hb = _scrub_text(
        entry.get("prior_hard_blocked_reason")
        or iv.get("prior_hard_blocked_reason")
        or ""
    ).strip()
    has_iv = bool(kind or int_id or skip_reason or prior_hb or iv)
    if "operator_reported" in entry and entry.get("operator_reported") is not None:
        op_rep = bool(entry.get("operator_reported"))
    elif "operator_reported" in iv and iv.get("operator_reported") is not None:
        op_rep = bool(iv.get("operator_reported"))
    elif kind.lower() == "best_effort_skipped":
        op_rep = False
    else:
        op_rep = has_iv
    if "independently_verified" in entry and entry.get("independently_verified") is not None:
        indep_ver = bool(entry.get("independently_verified"))
    else:
        indep_ver = bool(iv.get("independently_verified", False))
    return {
        "intervention_kind": kind,
        "intervention_id": int_id,
        "skip_reason": skip_reason,
        "skipped_by_node_id": skipped_by,
        "intervention_operator": operator,
        "intervention_note": note,
        "recovery_of_node_id": rec_of,
        "related_entry_id": related_id,
        "execution_policy": exec_policy,
        "prior_hard_blocked_reason": prior_hb,
        "operator_reported": op_rep,
        "independently_verified": indep_ver,
    }


def _resolve_ctx_execution_policy(ctx: dict) -> str:
    explicit = str(ctx.get("execution_policy") or "").strip()
    if explicit:
        return explicit
    scope_params = ctx.get("scope_params") if isinstance(ctx.get("scope_params"), dict) else {}
    sp_pol = str(scope_params.get("execution_policy") or "").strip()
    if sp_pol:
        return sp_pol
    vals = list(dict.fromkeys(
        _entry_intervention_fields(e)["execution_policy"]
        for e in (ctx.get("entries") or [])
        if _entry_intervention_fields(e)["execution_policy"]
    ))
    return ",".join(sorted(vals)) if vals else ""


def _journal_csv_bytes_from_ctx(ctx: dict) -> bytes:
    canonical_tz = ctx["tz_name"]
    finished_hdr = "Finished UTC" if canonical_tz == "UTC" else f"Finished ({canonical_tz})"
    headers = [
        "Seq", "Entry ID", "Entry Kind",
        "Date & time (Journal)", "Phone date & time", "Phone timezone / offset",
        finished_hdr, "Duration (s)",
        "Phone", "Device ID", "Direction", "Counterparty", "Counterparty ID",
        "App", "Action / Intended Activity", "Run Outcome", "Practitioner Outcome",
        "Note", "Scenario", "Run ID", "Session", "Parameters",
        "Evidence Refs", "Amendments", "Ledger Hash",
        "Device Epoch ID", "Device Snapshot", "Synthetic Provenance",
        "Execution Host", "Platform",
        "Device OS Version", "Device OS Version Source",
        "Observed App Version", "Observed App Version Source",
        "Observed At (UTC)", "Android Release",
        "Version Decision Mode", "Observation Label",
        "Remembered Exception ID", "Parent Scenario Run ID",
        "Correlation ID",
        "Source Time (UTC)", "Controller Receipt (UTC)", "Node Seq",
        "Clock Offset (ms)", "Clock Uncertainty (ms)",
        "Payload SHA-256", "Mission SHA-256", "Epistemic Summary",
        "Simulated Location", "Simulated Location Label",
        "Residual Location State Possible", "Location Provenance",
        "Intervention Kind", "Intervention ID", "Skip Reason",
        "Skipped By Step ID", "Intervention Operator", "Intervention Note",
        "Recovery Of Step ID", "Operator Reported", "Independently Verified",
        "Related Entry ID", "Execution Policy", "Prior Hard Blocked Reason", "Manual Mode",
        "Origin", "Truth Domain", "Expected Artefact", "Media Descriptor", "Retracted",
    ]
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(headers)
    for entry in ctx["entries"]:
        dur_s = round(max(0, int(entry.get("duration_ms") or 0)) / 1000.0, 3)
        started_str = _format_csv_timestamp(entry.get("started_at") or "", canonical_tz)
        phone_dt_str, phone_tz_str = _format_phone_time_columns(entry)
        finished_str = _format_csv_timestamp(entry.get("finished_at") or "", canonical_tz)
        sim_loc, sim_loc_label, residual_loc, _ = _entry_simulated_location_fields(entry)
        ivf = _entry_intervention_fields(entry)
        writer.writerow([
            int(entry.get("seq") or 0),
            _clean_csv_text(entry.get("id") or ""),
            _clean_csv_text(entry.get("entry_kind") or ""),
            _clean_csv_text(started_str),
            _clean_csv_text(phone_dt_str),
            _clean_csv_text(phone_tz_str),
            _clean_csv_text(finished_str),
            dur_s,
            _clean_csv_text(_scrub_text(entry.get("device_label") or entry.get("device_id") or "")),
            _clean_csv_text(entry.get("device_id") or ""),
            _clean_csv_text(entry.get("data_direction") or ""),
            _clean_csv_text(_scrub_text(entry.get("counterparty_device_label") or entry.get("counterparty_device_id") or "")),
            _clean_csv_text(entry.get("counterparty_device_id") or ""),
            _clean_csv_text(_scrub_text(entry.get("app_name") or entry.get("app_id") or "")),
            _clean_csv_text(_scrub_text(_format_activity_cell(entry))),
            _clean_csv_text(entry.get("run_outcome") or ""),
            _clean_csv_text(entry.get("effective_practitioner_outcome") or entry.get("practitioner_outcome") or "unreviewed"),
            _clean_csv_text(_scrub_text(_effective_note(entry))),
            _clean_csv_text(_scrub_text(entry.get("scenario_name") or entry.get("scenario_id") or "")),
            _clean_csv_text(entry.get("scenario_run_id") or entry.get("run_id") or ""),
            _clean_csv_text(_scrub_text(entry.get("session_name") or entry.get("session_id") or "")),
            _clean_csv_text(_scrub_text(_format_params_cell(_effective_parameters(entry)))),
            _clean_csv_text(_format_evidence_refs_cell(entry.get("evidence_refs"))),
            int(entry.get("amendment_count") or 0),
            _clean_csv_text(entry.get("ledger_hash") or ""),
            _clean_csv_text(entry.get("device_epoch_id") or entry.get("epoch_id") or ""),
            _clean_csv_text(_format_device_snapshot_cell(entry.get("device_snapshot"))),
            _clean_csv_text(_format_synthetic_provenance_cell(entry.get("synthetic_provenance"))),
            _clean_csv_text(entry.get("execution_host_id") or ""),
            _clean_csv_text(entry.get("device_platform") or ""),
            _clean_csv_text(entry.get("device_os_version") or ""),
            _clean_csv_text(entry.get("device_os_version_source") or ""),
            _clean_csv_text(entry.get("observed_app_version") or entry.get("app_version") or ""),
            _clean_csv_text(entry.get("observed_app_version_source") or ""),
            _clean_csv_text(entry.get("observed_at_utc") or ""),
            _clean_csv_text("" if str(entry.get("device_platform") or "").strip().lower() == "ios" else (entry.get("android_release") or "")),
            _clean_csv_text(entry.get("version_decision_mode") or ""),
            _clean_csv_text(_scrub_text(entry.get("observation_label") or "")),
            _clean_csv_text(entry.get("remembered_exception_id") or ""),
            _clean_csv_text(entry.get("parent_scenario_run_id") or ""),
            _clean_csv_text(entry.get("correlation_id") or ""),
            _clean_csv_text(entry.get("source_occurred_at") or ""),
            _clean_csv_text(entry.get("controller_received_at") or ""),
            "" if (seq_val := _parse_optional_int(entry.get("source_monotonic_seq"))) is None else seq_val,
            "" if (off_val := _parse_optional_int(entry.get("clock_offset_ms"))) is None else off_val,
            "" if (unc_val := _parse_optional_int(entry.get("clock_uncertainty_ms"))) is None else unc_val,
            _clean_csv_text(entry.get("payload_sha256") or ""),
            _clean_csv_text(_entry_mission_sha256(entry)),
            _clean_csv_text(_format_epistemic_summary(entry)),
            _clean_csv_text("Yes" if sim_loc else "No"),
            _clean_csv_text(sim_loc_label),
            _clean_csv_text("Yes" if residual_loc else "No"),
            _clean_csv_text(_format_location_provenance_cell(entry)),
            _clean_csv_text(ivf["intervention_kind"]),
            _clean_csv_text(ivf["intervention_id"]),
            _clean_csv_text(ivf["skip_reason"]),
            _clean_csv_text(ivf["skipped_by_node_id"]),
            _clean_csv_text(ivf["intervention_operator"]),
            _clean_csv_text(ivf["intervention_note"]),
            _clean_csv_text(ivf["recovery_of_node_id"]),
            _clean_csv_text("Yes" if ivf["operator_reported"] else "No"),
            _clean_csv_text("Yes" if ivf["independently_verified"] else "No"),
            _clean_csv_text(ivf["related_entry_id"]),
            _clean_csv_text(ivf["execution_policy"]),
            _clean_csv_text(ivf["prior_hard_blocked_reason"]),
            _clean_csv_text(_format_manual_mode_label(_entry_manual_mode(entry))),
            _clean_csv_text(_entry_origin_class(entry)),
            _clean_csv_text(_entry_truth_domain(entry)),
            _clean_csv_text(_entry_expected_artefact(entry)),
            _clean_csv_text(_entry_media_descriptor(entry)),
            _clean_csv_text("Yes" if _entry_is_retracted(entry) else "No"),
        ])
    return buf.getvalue().encode("utf-8-sig")


def _journal_interventions_csv_bytes_from_ctx(ctx: dict) -> bytes | None:
    """Build a companion interventions.csv when the export context contains intervention rows."""
    canonical_tz = ctx["tz_name"]
    rows_out: list[tuple[dict, dict]] = []
    for entry in ctx.get("entries") or []:
        ivf = _entry_intervention_fields(entry)
        if _has_intervention_data(ivf) or _entry_manual_mode(entry) == "unplanned_manual_intervention":
            rows_out.append((entry, ivf))
    if not rows_out:
        return None
    headers = [
        "Seq", "Entry ID", "Date & time (Journal)", "Device ID", "App",
        "Action / Intended Activity", "Run Outcome", "Execution Method", "Manual Mode",
        "Intervention Kind", "Intervention ID", "Skip Reason", "Skipped By Step ID",
        "Intervention Operator", "Intervention Note", "Recovery Of Step ID",
        "Related Entry ID", "Execution Policy", "Prior Hard Blocked Reason", "Operator Reported",
        "Independently Verified", "Ledger Hash",
    ]
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(headers)
    for entry, ivf in rows_out:
        dims = _resolve_entry_provenance_dimensions(entry)
        writer.writerow([
            int(entry.get("seq") or 0),
            _clean_csv_text(entry.get("id") or ""),
            _clean_csv_text(_format_csv_timestamp(entry.get("started_at") or "", canonical_tz)),
            _clean_csv_text(entry.get("device_id") or ""),
            _clean_csv_text(_scrub_text(entry.get("app_name") or entry.get("app_id") or "")),
            _clean_csv_text(_scrub_text(_format_activity_cell(entry))),
            _clean_csv_text(entry.get("run_outcome") or ""),
            _clean_csv_text(dims.get("execution_method") or ""),
            _clean_csv_text(_format_manual_mode_label(_entry_manual_mode(entry))),
            _clean_csv_text(ivf["intervention_kind"]),
            _clean_csv_text(ivf["intervention_id"]),
            _clean_csv_text(ivf["skip_reason"]),
            _clean_csv_text(ivf["skipped_by_node_id"]),
            _clean_csv_text(ivf["intervention_operator"]),
            _clean_csv_text(ivf["intervention_note"]),
            _clean_csv_text(ivf["recovery_of_node_id"]),
            _clean_csv_text(ivf["related_entry_id"]),
            _clean_csv_text(ivf["execution_policy"]),
            _clean_csv_text(ivf["prior_hard_blocked_reason"]),
            "Yes" if ivf["operator_reported"] else "No",
            "Yes" if ivf["independently_verified"] else "No",
            _clean_csv_text(entry.get("ledger_hash") or ""),
        ])
    return buf.getvalue().encode("utf-8-sig")


def _journal_jsonl_bytes_from_ctx(ctx: dict) -> bytes:
    lines: list[str] = []
    for entry in ctx["entries"]:
        record = {
            "schema_version": "puma-canvas-journal-record-v1",
            "display_timezone": ctx["tz_name"],
            **_scrub_journal_entry(entry),
        }
        lines.append(json.dumps(record, ensure_ascii=False, allow_nan=False, default=str) + "\n")
    return "".join(lines).encode("utf-8")


def _journal_manifest_dict_from_ctx(
    ctx: dict,
    *,
    packaged_evidence: list[dict] | None = None,
    counts_override: dict | None = None,
) -> dict:
    counts = (
        dict(counts_override)
        if isinstance(counts_override, dict)
        else _compute_journal_manifest_counts(ctx.get("entries") or (), ctx.get("amendment_rows") or ())
    )
    eo_summary = ctx.get("expected_outcomes_summary")
    lifecycle_events = ctx.get("environment_lifecycle_events")
    env_obs = ctx.get("environmental_observations")
    int_count = int(counts.get("intervention_count", 0))
    if "intervention_count" not in counts:
        int_count = sum(1 for e in (ctx.get("entries") or ()) if _has_intervention_data(_entry_intervention_fields(e)))
    ctx_exec_policy = _resolve_ctx_execution_policy(ctx)
    return {
        "schema_version": "puma-canvas-journal-manifest-v1",
        "export_version": ctx.get("export_version") or str(wb.CANVAS_BUILD),
        "export_build": wb.CANVAS_BUILD,
        "export_source_commit": wb.CANVAS_SOURCE_COMMIT,
        "exported_at": ctx["generated_at"],
        "display_timezone": ctx["tz_name"],
        "timezone": ctx["tz_name"],
        "scope": ctx["scope"],
        "scope_label": ctx["scope_label"],
        "scope_detail": ctx["scope_detail"],
        "scope_params": ctx["scope_params"],
        "entry_count": int(counts.get("entry_count", 0)),
        "amendment_count": int(counts.get("amendment_count", 0)),
        "intervention_count": int_count,
        "included_count": int(ctx.get("included_count", counts.get("entry_count", 0))),
        "excluded_count": int(ctx.get("excluded_count", 0)),
        "total_matching_dataset": int(ctx.get("total_matching_dataset", counts.get("entry_count", 0))),
        **({"execution_policy": ctx_exec_policy} if ctx_exec_policy else {}),
        "has_synthetic_entries": bool(counts.get("has_synthetic_entries", False)),
        "synthetic_entry_count": int(counts.get("synthetic_entry_count", 0)),
        "content_origin_counts": dict(counts.get("content_origin_counts") or {}),
        "execution_method_counts": dict(counts.get("execution_method_counts") or {}),
        "device_environment_counts": dict(counts.get("device_environment_counts") or {}),
        "activity_outcome_counts": dict(counts.get("activity_outcome_counts") or {}),
        "practitioner_verdict_counts": dict(counts.get("practitioner_verdict_counts") or {}),
        "channel_counts": dict(counts.get("channel_counts") or {}),
        "outcome_counts": dict(counts.get("outcome_counts") or {}),
        "provenance_summary": dict(counts.get("provenance_summary") or {}),
        "compliance_note": _COMPLIANCE_DISCLAIMER,
        "validation_record_note": _VALIDATION_RECORD_NOTE,
        "csv_import_note": _CSV_IMPORT_NOTE,
        "active_filters": dict(ctx.get("active_filters") or {}),
        "selected_devices": list(ctx.get("selected_devices") or []),
        "selected_sessions": list(ctx.get("selected_sessions") or []),
        "summary": ctx["summary"],
        "phones": _scrub_json_value(ctx["phones"]),
        "directions": _scrub_json_value(ctx["directions"]),
        "phone_profiles": _scrub_json_value(ctx.get("phone_profiles") or []),
        **({"expected_outcomes_summary": _scrub_json_value(eo_summary)} if eo_summary else {}),
        **({"environment_lifecycle_events": _scrub_json_value(lifecycle_events)} if lifecycle_events else {}),
        **({"environmental_observations": _scrub_json_value(env_obs)} if env_obs else {}),
        "entries": [_scrub_journal_entry(e) for e in ctx["entries"]],
        "amendments": [_scrub_journal_entry(a) for a in ctx["amendment_rows"]],
        **({"packaged_evidence": packaged_evidence} if packaged_evidence is not None else {}),
    }


_XLSX_MAX_CELL_CHARS = 32767
_XLSX_TRUNC_SUFFIX = "… [truncated in XLSX; full value preserved in CSV/JSONL/HTML/package]"


def _xlsx_argb_to_rgb(color: str) -> str:
    raw = str(color or "").strip().lstrip("#")
    if len(raw) == 8:
        return "#" + raw[2:]
    if len(raw) == 6:
        return "#" + raw
    return "#000000"


def _journal_xlsx_bytes_from_ctx(ctx: dict) -> bytes:
    """Build the 4-sheet Run Journal workbook via streaming xlsxwriter (constant_memory=True).

    Preserves sheets Overview, Journal Activities, Phones & Directions, Amendments,
    headers at row 4, Unicode, multiline text, leading zeros, exact IDs, and formula-injection
    protection. Text exceeding Excel's 32,767-character cell limit is transparently truncated
    with an explicit notice recorded on the Overview sheet (full text remains in CSV/JSONL/HTML/ZIP).
    """
    import tempfile
    try:
        import xlsxwriter
    except ImportError as exc:
        raise RuntimeError(
            "XLSX export requires optional dependency 'openpyxl' or 'xlsxwriter'; "
            "CSV, JSONL, HTML dossier, and manifest exports work without Excel libraries."
        ) from exc

    canonical_tz = ctx["tz_name"]
    date_num_fmt = canvas_tz.excel_date_number_format(canonical_tz)
    tz_caption = "Host clock UTC" if canonical_tz == "UTC" else f"Displayed in {canonical_tz} · source Host clock UTC"

    def safe_text(value: object, trunc_counter: list[int] | None = None) -> str:
        raw = "" if value is None else str(value)
        sanitized = str(_sanitize_formula_text(raw))
        if len(sanitized) > _XLSX_MAX_CELL_CHARS:
            if trunc_counter is not None:
                trunc_counter[0] += 1
            keep = _XLSX_MAX_CELL_CHARS - len(_XLSX_TRUNC_SUFFIX)
            return sanitized[:keep] + _XLSX_TRUNC_SUFFIX
        return sanitized

    def est_row_height(row_texts: list[str], col_widths: list[float]) -> float:
        max_lines = 1
        for txt, width in zip(row_texts, col_widths):
            if not txt:
                continue
            if "\n" not in txt and len(txt) <= width:
                continue
            eff = max(int(width) - 2, 10)
            for part in txt.splitlines() or [""]:
                max_lines = max(max_lines, int((len(part) + eff - 1) // eff))
            max_lines = max(max_lines, txt.count("\n") + 1)
            if max_lines >= 5:
                return 78.0
        return float(min(max(max_lines * 15 + 6, 22), 78))

    def _entry_row_values(entry: dict) -> list:
        phone_dt_str, phone_tz_str = _format_phone_time_columns(entry)
        return [
            int(entry.get("seq") or 0),
            str(entry.get("id") or ""),
            entry.get("started_at") or "",
            phone_dt_str,
            phone_tz_str,
            entry.get("finished_at") or "",
            round(max(0, int(entry.get("duration_ms") or 0)) / 1000.0, 3),
            _scrub_text(entry.get("device_label") or entry.get("device_id") or ""),
            str(entry.get("data_direction") or ""),
            _scrub_text(entry.get("counterparty_device_label") or entry.get("counterparty_device_id") or ""),
            _scrub_text(entry.get("app_name") or entry.get("app_id") or ""),
            _scrub_text(_format_activity_cell(entry)),
            str(entry.get("run_outcome") or ""),
            str(entry.get("effective_practitioner_outcome") or entry.get("practitioner_outcome") or "unreviewed"),
            _scrub_text(_effective_note(entry)),
            _scrub_text(entry.get("scenario_name") or entry.get("scenario_id") or ""),
            str(entry.get("scenario_run_id") or entry.get("run_id") or ""),
            _scrub_text(entry.get("session_name") or entry.get("session_id") or ""),
            _scrub_text(_format_params_cell(_effective_parameters(entry))),
            _format_evidence_refs_cell(entry.get("evidence_refs")),
            int(entry.get("amendment_count") or 0),
            str(entry.get("ledger_hash") or ""),
            str(entry.get("device_epoch_id") or entry.get("epoch_id") or ""),
            _format_device_snapshot_cell(entry.get("device_snapshot")),
            _format_synthetic_provenance_cell(entry.get("synthetic_provenance")),
            str(entry.get("execution_host_id") or ""),
            str(entry.get("device_platform") or ""),
            str(entry.get("device_os_version") or ""),
            str(entry.get("device_os_version_source") or ""),
            str(entry.get("observed_app_version") or entry.get("app_version") or ""),
            str(entry.get("observed_app_version_source") or ""),
            str(entry.get("observed_at_utc") or ""),
            "" if str(entry.get("device_platform") or "").strip().lower() == "ios" else str(entry.get("android_release") or ""),
            str(entry.get("version_decision_mode") or ""),
            _scrub_text(entry.get("observation_label") or ""),
            str(entry.get("remembered_exception_id") or ""),
            str(entry.get("parent_scenario_run_id") or ""),
            str(entry.get("correlation_id") or ""),
            str(entry.get("source_occurred_at") or ""),
            str(entry.get("controller_received_at") or ""),
            "" if (seq_val := _parse_optional_int(entry.get("source_monotonic_seq"))) is None else seq_val,
            "" if (off_val := _parse_optional_int(entry.get("clock_offset_ms"))) is None else off_val,
            "" if (unc_val := _parse_optional_int(entry.get("clock_uncertainty_ms"))) is None else unc_val,
            str(entry.get("payload_sha256") or ""),
            _entry_mission_sha256(entry),
            _format_epistemic_summary(entry),
            (ivf := _entry_intervention_fields(entry))["intervention_kind"],
            ivf["intervention_id"],
            ivf["skip_reason"],
            ivf["skipped_by_node_id"],
            ivf["intervention_operator"],
            ivf["intervention_note"],
            ivf["recovery_of_node_id"],
            "Yes" if ivf["operator_reported"] else "No",
            "Yes" if ivf["independently_verified"] else "No",
            ivf["related_entry_id"],
            ivf["execution_policy"],
            ivf["prior_hard_blocked_reason"],
            _format_manual_mode_label(_entry_manual_mode(entry)),
            _entry_origin_class(entry),
            _entry_truth_domain(entry),
            _entry_expected_artefact(entry),
            _entry_media_descriptor(entry),
            "Yes" if _entry_is_retracted(entry) else "No",
        ]

    # Fast pre-scan only checks long-string truncation count & sample widths (constant memory).
    entries = list(ctx.get("entries") or [])
    amendment_rows = list(ctx.get("amendment_rows") or [])
    ja_cols = [
        "Seq", "Entry ID",
        "Date & time (Journal)", "Phone date & time", "Phone timezone / offset",
        "Finished", "Duration (s)",
        "Phone", "Direction", "Counterparty", "App", "Action / Intended Activity", "Run Outcome",
        "Practitioner Outcome", "Note", "Scenario", "Run ID", "Session",
        "Parameters", "Evidence Refs", "Amendments", "Ledger Hash",
        "Device Epoch ID", "Device Snapshot", "Synthetic Provenance",
        "Execution Host", "Platform",
        "Device OS Version", "Device OS Version Source",
        "Observed App Version", "Observed App Version Source",
        "Observed At (UTC)", "Android Release",
        "Version Decision Mode", "Observation Label",
        "Remembered Exception ID", "Parent Scenario Run ID",
        "Correlation ID",
        "Source Time (UTC)", "Controller Receipt (UTC)", "Node Seq",
        "Clock Offset (ms)", "Clock Uncertainty (ms)",
        "Payload SHA-256", "Mission SHA-256", "Epistemic Summary",
        "Intervention Kind", "Intervention ID", "Skip Reason",
        "Skipped By Step ID", "Intervention Operator", "Intervention Note",
        "Recovery Of Step ID", "Operator Reported", "Independently Verified",
        "Related Entry ID", "Execution Policy", "Prior Hard Blocked Reason", "Manual Mode",
        "Origin", "Truth Domain", "Expected Artefact", "Media Descriptor", "Retracted",
    ]
    ja_date_cols = {2, 5}
    ja_max_lens = [len(h) for h in ja_cols]
    ja_sample = entries[:400]
    for entry in ja_sample:
        rv = _entry_row_values(entry)
        for c_idx, val in enumerate(rv):
            if c_idx in ja_date_cols:
                continue
            s = "" if val is None else str(val)
            longest = max((len(p) for p in s.splitlines()), default=0) if "\n" in s else len(s)
            if longest > ja_max_lens[c_idx]:
                ja_max_lens[c_idx] = longest
    ja_widths: list[float] = []
    for c_idx in range(len(ja_cols)):
        if c_idx in ja_date_cols or c_idx == 3:
            ja_widths.append(29.0)
        elif c_idx == 4:
            ja_widths.append(26.0)
        else:
            cap = 52 if c_idx in {11, 14, 18, 19, 23, 24, 34, 37, 38, 43, 44, 45} else 44
            ja_widths.append(float(min(max(ja_max_lens[c_idx] + 4, 12), cap)))

    # Pre-count cells exceeding Excel's 32,767-char limit across long text columns so Overview can disclose accurately.
    trunc_estimate = 0
    for entry in entries:
        for raw_cand in (
            _effective_note(entry),
            entry.get("effective_action_label") or entry.get("action_label") or "",
            entry.get("effective_intended_activity") or entry.get("intended_activity") or "",
            entry.get("effective_expected_artifact") or entry.get("expected_artifact") or "",
            entry.get("effective_media_descriptor") or entry.get("media_descriptor") or "",
        ):
            if len(str(raw_cand)) >= _XLSX_MAX_CELL_CHARS - 2:
                trunc_estimate += 1
        params_obj = _effective_parameters(entry)
        if params_obj and len(str(params_obj)) >= _XLSX_MAX_CELL_CHARS - 2:
            if len(str(_format_params_cell(params_obj))) > _XLSX_MAX_CELL_CHARS:
                trunc_estimate += 1
    for am in amendment_rows:
        for raw_cand in (am.get("amendment_reason") or "", am.get("practitioner_note") or ""):
            if len(str(raw_cand)) >= _XLSX_MAX_CELL_CHARS - 2:
                trunc_estimate += 1

    # Write workbook to temp file in constant_memory mode so peak RAM stays tiny and errors never emit partials.
    fd, tmp_name = tempfile.mkstemp(prefix="puma-xlsx-", suffix=".xlsx")
    os.close(fd)
    tmp_path = Path(tmp_name)
    trunc_actual = [0]
    try:
        book = xlsxwriter.Workbook(
            str(tmp_path),
            {
                "constant_memory": True,
                "strings_to_formulas": False,
                "strings_to_urls": False,
                "strings_to_numbers": False,
                "nan_inf_to_errors": True,
            },
        )
        font_name = "Segoe UI"
        border_color = "#CBD5E1"
        base_b = {"border": 1, "border_color": border_color, "font_name": font_name, "font_size": 10, "font_color": "#0F172A"}

        fmt_title = book.add_format({"font_name": font_name, "font_size": 14, "bold": True, "font_color": "#FFFFFF", "bg_color": "#0F172A", "align": "left", "valign": "vcenter", "indent": 1})
        fmt_caption = book.add_format({"font_name": font_name, "font_size": 10, "italic": True, "font_color": "#334155", "bg_color": "#EFF6FF", "align": "left", "valign": "vcenter", "indent": 1, "text_wrap": True, "bottom": 2, "bottom_color": "#2563EB"})
        fmt_hdr = book.add_format({"font_name": font_name, "font_size": 10.5, "bold": True, "font_color": "#FFFFFF", "bg_color": "#1E3A5F", "align": "left", "valign": "vcenter", "text_wrap": True, "left": 1, "right": 1, "top": 1, "bottom": 2, "border_color": border_color, "bottom_color": "#0F172A"})
        fmt_hdr2 = book.add_format({"font_name": font_name, "font_size": 10.5, "bold": True, "font_color": "#FFFFFF", "bg_color": "#334155", "align": "left", "valign": "vcenter", "text_wrap": True, "left": 1, "right": 1, "top": 1, "bottom": 2, "border_color": border_color, "bottom_color": "#0F172A"})
        fmt_section = book.add_format({"font_name": font_name, "font_size": 10.5, "bold": True, "font_color": "#1E3A5F", "bg_color": "#E2E8F0", "align": "left", "valign": "vcenter", "indent": 1, "border": 1, "border_color": border_color})
        fmt_key = book.add_format({**base_b, "bold": True, "font_color": "#1E293B", "bg_color": "#F1F5F9", "align": "left", "valign": "vcenter", "text_wrap": True})

        fmt_text = (
            book.add_format({**base_b, "bg_color": "#FFFFFF", "align": "left", "valign": "vcenter", "text_wrap": True, "num_format": "@"}),
            book.add_format({**base_b, "bg_color": "#F8FAFC", "align": "left", "valign": "vcenter", "text_wrap": True, "num_format": "@"}),
        )
        fmt_int = (
            book.add_format({**base_b, "bg_color": "#FFFFFF", "align": "right", "valign": "vcenter", "num_format": "#,##0"}),
            book.add_format({**base_b, "bg_color": "#F8FAFC", "align": "right", "valign": "vcenter", "num_format": "#,##0"}),
        )
        fmt_float = (
            book.add_format({**base_b, "bg_color": "#FFFFFF", "align": "right", "valign": "vcenter", "num_format": "#,##0.000"}),
            book.add_format({**base_b, "bg_color": "#F8FAFC", "align": "right", "valign": "vcenter", "num_format": "#,##0.000"}),
        )
        fmt_date = (
            book.add_format({**base_b, "bg_color": "#FFFFFF", "align": "left", "valign": "vcenter", "num_format": date_num_fmt}),
            book.add_format({**base_b, "bg_color": "#F8FAFC", "align": "left", "valign": "vcenter", "num_format": date_num_fmt}),
        )
        badge_fmt_cache: dict[tuple[str, str], object] = {}

        def get_badge_fmt(val: object, zebra_idx: int):
            pal = _journal_badge_palette(val)
            if not pal:
                return fmt_text[zebra_idx]
            bg_hex, fg_hex = _xlsx_argb_to_rgb(pal[0]), _xlsx_argb_to_rgb(pal[1])
            ck = (bg_hex, fg_hex)
            existing = badge_fmt_cache.get(ck)
            if existing is None:
                existing = book.add_format({
                    **base_b,
                    "bold": True,
                    "bg_color": bg_hex,
                    "font_color": fg_hex,
                    "align": "center",
                    "valign": "vcenter",
                    "text_wrap": True,
                    "num_format": "@",
                })
                badge_fmt_cache[ck] = existing
            return existing

        def apply_banner(ws, col_count: int, title: str, subtitle: str) -> None:
            ws.hide_gridlines(2)
            ws.set_row(0, 32)
            ws.set_row(1, 24)
            ws.set_row(2, 8)
            ws.merge_range(0, 0, 0, col_count - 1, safe_text(title), fmt_title)
            ws.merge_range(1, 0, 1, col_count - 1, safe_text(subtitle), fmt_caption)

        def configure_print(ws, repeat_end_row: int = 3) -> None:
            ws.set_landscape()
            ws.set_paper(9)  # A4
            ws.fit_to_pages(1, 0)
            ws.repeat_rows(0, repeat_end_row)

        def write_date_cell(ws, r: int, c: int, raw_ts: object, z: int) -> None:
            serial = _excel_serial(raw_ts, tz_name=canonical_tz)
            if serial is not None:
                ws.write_number(r, c, serial, fmt_date[z])
            else:
                ws.write_string(r, c, safe_text("" if raw_ts is None else raw_ts, trunc_actual), fmt_text[z])

        # --- Sheet 1: Overview ---
        summary = ctx["summary"]
        ws_ov = book.add_worksheet("Overview")
        ws_ov.set_tab_color("#1E3A8A")
        ws_ov.set_column(0, 0, 32.0)
        ws_ov.set_column(1, 1, 56.0)
        ov_rows = [
            ("Scope", f"{ctx['scope_label']} ({ctx['scope']})", "text"),
            ("Scope detail", ctx["scope_detail"], "text"),
            ("Export version", str(ctx.get("export_version") or wb.CANVAS_BUILD), "text"),
            ("Included count", int(ctx.get("included_count", len(entries))), "int"),
            ("Excluded count", int(ctx.get("excluded_count", 0)), "int"),
            ("Total matching dataset", int(ctx.get("total_matching_dataset", len(entries))), "int"),
            ("Active filters", _format_active_filters_text(ctx.get("active_filters")), "text"),
            ("Selected devices", _format_id_list_text(ctx.get("selected_devices"), "All devices"), "text"),
            ("Selected sessions", _format_id_list_text(ctx.get("selected_sessions"), "All sessions"), "text"),
            ("Timezone", canonical_tz, "text"),
            ("Generated", ctx["generated_at"], "date"),
            ("Participating phones", len(ctx["phones"]), "int"),
            ("Directed interaction rows", len(ctx["directions"]), "int"),
            ("Total", int(summary.get("total") or 0), "int"),
            ("Returned", int(summary.get("returned") or 0), "int"),
            ("Confirmed", int(summary.get("confirmed") or 0), "int"),
            ("Partial", int(summary.get("partial") or 0), "int"),
            ("Failed", int(summary.get("failed") or 0), "int"),
            ("Unreviewed", int(summary.get("unreviewed") or 0), "int"),
            ("Manual", int(summary.get("manual") or 0), "int"),
            ("Amendments", int(summary.get("amendments") or 0), "int"),
        ]
        syn_entries_ov = [e for e in entries if _is_synthetic_journal_entry(e)]
        if syn_entries_ov:
            ov_rows.append(("Synthetic entries", len(syn_entries_ov), "int"))
            syn_summaries = list(dict.fromkeys(_format_synthetic_provenance_cell(e.get("synthetic_provenance")) for e in syn_entries_ov))
            ov_rows.append(("Synthetic provenance", "; ".join(s for s in syn_summaries if s), "text"))
        int_ov_count = sum(1 for e in entries if _has_intervention_data(_entry_intervention_fields(e)))
        if int_ov_count:
            ov_rows.append(("Intervention entries", int_ov_count, "int"))
        ov_exec_policy = _resolve_ctx_execution_policy(ctx)
        if ov_exec_policy:
            ov_rows.append(("Execution policy", ov_exec_policy, "text"))
        ov_rows.append(("Spreadsheet import note", _CSV_IMPORT_NOTE, "text"))
        if trunc_estimate > 0:
            ov_rows.append(("XLSX truncated cells (est.)", trunc_estimate, "int"))
            ov_rows.append((
                "XLSX text truncation notice",
                f"One or more cells exceed Excel's {_XLSX_MAX_CELL_CHARS:,}-character limit and are truncated with a notice. Full text is preserved in CSV, JSONL, HTML dossier, and ZIP package exports.",
                "text",
            ))
        apply_banner(ws_ov, 2, "PUMA Canvas · Run Journal Overview", f"Scope: {ctx['scope_label']} · {ctx['scope_detail']} · {tz_caption}")
        ws_ov.set_row(3, 28)
        ws_ov.freeze_panes(4, 0)
        ws_ov.write_string(3, 0, "Field", fmt_hdr)
        ws_ov.write_string(3, 1, "Value", fmt_hdr)
        for r_off, (k_label, val, kind) in enumerate(ov_rows):
            r_no = 4 + r_off
            z = r_off % 2
            ws_ov.set_row(r_no, est_row_height([k_label, str(val)], [32.0, 56.0]))
            ws_ov.write_string(r_no, 0, safe_text(k_label), fmt_key)
            if kind == "date":
                write_date_cell(ws_ov, r_no, 1, val, z)
            elif kind == "int":
                ws_ov.write_number(r_no, 1, int(val), fmt_int[z])
            else:
                ws_ov.write_string(r_no, 1, safe_text(val, trunc_actual), fmt_text[z])
        ws_ov.autofilter(3, 0, 3 + len(ov_rows), 1)
        configure_print(ws_ov)

        # --- Sheet 2: Journal Activities ---
        ws_ja = book.add_worksheet("Journal Activities")
        ws_ja.set_tab_color("#2563EB")
        for c_idx, w in enumerate(ja_widths):
            ws_ja.set_column(c_idx, c_idx, w)
        apply_banner(
            ws_ja,
            len(ja_cols),
            "PUMA Canvas · Journal Activities",
            f"{len(entries)} entr{'y' if len(entries) == 1 else 'ies'} · Primary columns A–M highlighted in navy · {tz_caption}",
        )
        ws_ja.set_row(3, 28)
        ws_ja.freeze_panes(4, 0)
        for c_idx, hdr in enumerate(ja_cols):
            ws_ja.write_string(3, c_idx, hdr, fmt_hdr if c_idx < 13 else fmt_hdr2)
        for r_off, entry in enumerate(entries):
            r_no = 4 + r_off
            z = r_off % 2
            row_vals = _entry_row_values(entry)
            ws_ja.set_row(r_no, 22)
            for c_idx, val in enumerate(row_vals):
                if c_idx in ja_date_cols:
                    write_date_cell(ws_ja, r_no, c_idx, val, z)
                elif c_idx in {0, 20}:
                    ws_ja.write_number(r_no, c_idx, int(val), fmt_int[z])
                elif c_idx == 6:
                    ws_ja.write_number(r_no, c_idx, float(val), fmt_float[z])
                elif c_idx in {12, 13}:
                    ws_ja.write_string(r_no, c_idx, safe_text(val, trunc_actual), get_badge_fmt(val, z))
                else:
                    ws_ja.write_string(r_no, c_idx, safe_text(val, trunc_actual), fmt_text[z])
        if entries:
            ws_ja.autofilter(3, 0, 3 + len(entries), len(ja_cols) - 1)
        configure_print(ws_ja)

        # --- Sheet 3: Phones & Directions ---
        ws_pd = book.add_worksheet("Phones & Directions")
        ws_pd.set_tab_color("#0F766E")
        phone_cols = [
            "Phone", "Device ID", "Total Actions", "Outbound", "Inbound", "Bidirectional",
            "Local", "System", "Returned", "Partial", "Failed", "First Seen", "Last Seen",
        ]
        dir_cols = [
            "Source Phone → Target Phone", "Direction", "App", "Count",
            "Returned", "Partial", "Failed", "First Seen", "Last Seen",
        ]
        total_pd_cols = len(phone_cols)
        phone_rows_data = [
            [
                str(p.get("device_label") or p.get("device_id") or "Unassigned"),
                str(p.get("device_id") or ""),
                int(p.get("total_actions") or 0),
                int(p.get("outbound") or 0),
                int(p.get("inbound") or 0),
                int(p.get("bidirectional") or 0),
                int(p.get("local") or 0),
                int(p.get("system") or 0),
                int(p.get("returned") or 0),
                int(p.get("partial") or 0),
                int(p.get("failed") or 0),
                p.get("first_seen") or "",
                p.get("last_seen") or "",
            ]
            for p in ctx["phones"]
        ]
        dir_rows_data = [
            [
                f"{d.get('source_label') or d.get('source_device_id') or 'Unassigned'} → {d.get('target_label') or d.get('target_device_id') or 'External / Local'}",
                str(d.get("data_direction") or ""),
                str(d.get("app_name") or ""),
                int(d.get("action_count") or 0),
                int(d.get("returned") or 0),
                int(d.get("partial") or 0),
                int(d.get("failed") or 0),
                d.get("first_at") or "",
                d.get("last_at") or "",
            ]
            for d in ctx["directions"]
        ]
        pd_widths = [12.0] * total_pd_cols
        for c_idx in range(total_pd_cols):
            w = len(phone_cols[c_idx]) + 4
            if c_idx in {11, 12}:
                w = max(w, 29)
            for rv in phone_rows_data:
                if c_idx not in {11, 12}:
                    w = max(w, len(str(rv[c_idx])) + 4)
            if c_idx < len(dir_cols):
                w = max(w, len(dir_cols[c_idx]) + 4)
                if c_idx in {7, 8}:
                    w = max(w, 29)
                for rv in dir_rows_data:
                    if c_idx not in {7, 8}:
                        w = max(w, len(str(rv[c_idx])) + 4)
            pd_widths[c_idx] = float(min(max(w, 12.0), 46.0))
        for c_idx, w in enumerate(pd_widths):
            ws_pd.set_column(c_idx, c_idx, w)
        apply_banner(
            ws_pd,
            total_pd_cols,
            "PUMA Canvas · Phones & Directions",
            f"{len(phone_rows_data)} participating phone(s) · {len(dir_rows_data)} directed interaction row(s) · {tz_caption}",
        )
        ws_pd.freeze_panes(5, 0)
        ws_pd.set_row(3, 24)
        ws_pd.merge_range(3, 0, 3, total_pd_cols - 1, "Participating Phones", fmt_section)
        ws_pd.set_row(4, 28)
        for c_idx, hdr in enumerate(phone_cols):
            ws_pd.write_string(4, c_idx, hdr, fmt_hdr)
        cur_row = 5
        if phone_rows_data:
            for r_off, rv in enumerate(phone_rows_data):
                z = r_off % 2
                ws_pd.set_row(cur_row, est_row_height([str(rv[0]), str(rv[1])], pd_widths[:2]))
                for c_idx, val in enumerate(rv):
                    if c_idx in {11, 12}:
                        write_date_cell(ws_pd, cur_row, c_idx, val, z)
                    elif 2 <= c_idx <= 10:
                        ws_pd.write_number(cur_row, c_idx, int(val), fmt_int[z])
                    else:
                        ws_pd.write_string(cur_row, c_idx, safe_text(val, trunc_actual), fmt_text[z])
                cur_row += 1
            ws_pd.autofilter(4, 0, cur_row - 1, total_pd_cols - 1)
        else:
            ws_pd.set_row(cur_row, 24)
            ws_pd.merge_range(cur_row, 0, cur_row, total_pd_cols - 1, "No participating phones in this scope.", fmt_text[0])
            cur_row += 1
        ws_pd.set_row(cur_row, 14)
        cur_row += 1
        ws_pd.set_row(cur_row, 24)
        ws_pd.merge_range(cur_row, 0, cur_row, len(dir_cols) - 1, "Directed Interactions Matrix (Source Phone → Target Phone)", fmt_section)
        cur_row += 1
        ws_pd.set_row(cur_row, 28)
        for c_idx, hdr in enumerate(dir_cols):
            ws_pd.write_string(cur_row, c_idx, hdr, fmt_hdr2)
        cur_row += 1
        if dir_rows_data:
            for r_off, rv in enumerate(dir_rows_data):
                z = r_off % 2
                ws_pd.set_row(cur_row, est_row_height([str(rv[0]), str(rv[2])], [pd_widths[0], pd_widths[2]]))
                for c_idx, val in enumerate(rv):
                    if c_idx in {7, 8}:
                        write_date_cell(ws_pd, cur_row, c_idx, val, z)
                    elif 3 <= c_idx <= 6:
                        ws_pd.write_number(cur_row, c_idx, int(val), fmt_int[z])
                    else:
                        ws_pd.write_string(cur_row, c_idx, safe_text(val, trunc_actual), fmt_text[z])
                cur_row += 1
        else:
            ws_pd.set_row(cur_row, 24)
            ws_pd.merge_range(cur_row, 0, cur_row, len(dir_cols) - 1, "No directed interactions in this scope.", fmt_text[0])
        configure_print(ws_pd, repeat_end_row=2)

        # --- Sheet 4: Amendments ---
        ws_am = book.add_worksheet("Amendments")
        ws_am.set_tab_color("#475569")
        am_cols = [
            "Seq", "Amendment ID", "Amends Entry ID", "Phone", "Reason",
            "Updated Outcome", "Updated Note", "Amended At", "Ledger Hash",
        ]
        am_widths = [12.0, 22.0, 22.0, 20.0, 32.0, 18.0, 36.0, 29.0, 44.0]
        for c_idx, w in enumerate(am_widths):
            ws_am.set_column(c_idx, c_idx, w)
        apply_banner(
            ws_am,
            len(am_cols),
            "PUMA Canvas · Amendments Audit Log",
            f"{len(amendment_rows)} append-only amendment row(s) · Original journal entries are never overwritten · {tz_caption}",
        )
        ws_am.set_row(3, 28)
        ws_am.freeze_panes(4, 0)
        for c_idx, hdr in enumerate(am_cols):
            ws_am.write_string(3, c_idx, hdr, fmt_hdr)
        for r_off, a in enumerate(amendment_rows):
            r_no = 4 + r_off
            z = r_off % 2
            ws_am.set_row(r_no, 22)
            ws_am.write_number(r_no, 0, int(a.get("seq") or 0), fmt_int[z])
            ws_am.write_string(r_no, 1, safe_text(a.get("id") or "", trunc_actual), fmt_text[z])
            ws_am.write_string(r_no, 2, safe_text(a.get("amends_entry_id") or "", trunc_actual), fmt_text[z])
            ws_am.write_string(r_no, 3, safe_text(a.get("device_label") or a.get("device_id") or "", trunc_actual), fmt_text[z])
            ws_am.write_string(r_no, 4, safe_text(_scrub_text(a.get("amendment_reason") or ""), trunc_actual), fmt_text[z])
            u_out = str(a.get("practitioner_outcome") or "unreviewed")
            ws_am.write_string(r_no, 5, safe_text(u_out, trunc_actual), get_badge_fmt(u_out, z))
            ws_am.write_string(r_no, 6, safe_text(_scrub_text(a.get("practitioner_note") or ""), trunc_actual), fmt_text[z])
            write_date_cell(ws_am, r_no, 7, a.get("recorded_at") or "", z)
            ws_am.write_string(r_no, 8, safe_text(a.get("ledger_hash") or "", trunc_actual), fmt_text[z])
        if amendment_rows:
            ws_am.autofilter(3, 0, 3 + len(amendment_rows), len(am_cols) - 1)
        configure_print(ws_am)

        phone_profiles = list(ctx.get("phone_profiles") or [])

        # --- Sheet 5: Phone Profiles ---
        ws_pp = book.add_worksheet("Phone Profiles")
        ws_pp.set_tab_color("#1D4ED8")
        pp_cols = [
            "Device ID", "Friendly Name", "Make", "Model", "OS Version", "Build",
            "Hardware Serial", "ADB Endpoint", "Primary Account", "Phone Number(s)",
            "IMEI(s)", "Timezone", "Locale", "Environment", "Status", "Matched in Device Manager",
        ]
        pp_widths = [20.0, 22.0, 16.0, 20.0, 14.0, 28.0, 22.0, 24.0, 30.0, 24.0, 26.0, 18.0, 12.0, 14.0, 14.0, 22.0]
        for c_idx, w in enumerate(pp_widths):
            ws_pp.set_column(c_idx, c_idx, w)
        apply_banner(
            ws_pp,
            len(pp_cols),
            "PUMA Canvas · Phone Profiles",
            f"{len(phone_profiles)} participating/selected phone profile(s) · {tz_caption}",
        )
        ws_pp.set_row(3, 28)
        ws_pp.freeze_panes(4, 0)
        for c_idx, hdr in enumerate(pp_cols):
            ws_pp.write_string(3, c_idx, hdr, fmt_hdr)
        if phone_profiles:
            for r_off, pp in enumerate(phone_profiles):
                r_no = 4 + r_off
                z = r_off % 2
                prof = pp.get("profile") if isinstance(pp.get("profile"), dict) else {}
                matched = bool(pp.get("matched_in_device_manager"))
                nums = " / ".join(x for x in (_redact_profile_scalar(pp.get("phone_number") or prof.get("phone_number")), _redact_profile_scalar(pp.get("phone_number_2") or prof.get("phone_number_2"))) if x)
                imeis = " / ".join(x for x in (_redact_profile_scalar(pp.get("imei") or prof.get("imei")), _redact_profile_scalar(pp.get("imei_2") or prof.get("imei_2"))) if x)
                vals = [
                    pp.get("device_id") or "",
                    pp.get("friendly_name") or pp.get("label") or "",
                    pp.get("make") or pp.get("manufacturer") or "",
                    pp.get("model") or "",
                    pp.get("os_version") or "",
                    pp.get("os_build") or "",
                    _redact_profile_scalar(pp.get("hardware_serial")),
                    pp.get("adb_endpoint") or "",
                    _extract_primary_account_label(pp),
                    nums,
                    imeis,
                    pp.get("timezone") or "",
                    pp.get("locale") or "",
                    pp.get("environment_kind") or "",
                    pp.get("operational_state") or pp.get("availability") or "",
                    "Yes" if matched else "No",
                ]
                ws_pp.set_row(r_no, est_row_height([str(v) for v in vals], pp_widths))
                for c_idx, val in enumerate(vals):
                    ws_pp.write_string(r_no, c_idx, safe_text(_scrub_text(val), trunc_actual), fmt_text[z])
            ws_pp.autofilter(3, 0, 3 + len(phone_profiles), len(pp_cols) - 1)
        else:
            ws_pp.set_row(4, 24)
            ws_pp.merge_range(4, 0, 4, len(pp_cols) - 1, "No participating phone profiles in this scope.", fmt_text[0])
        configure_print(ws_pp)

        # --- Sheet 6: Installed Apps ---
        ws_ia = book.add_worksheet("Installed Apps")
        ws_ia.set_tab_color("#0369A1")
        ia_cols = [
            "Device ID", "Friendly Name", "App Name", "Package", "Version",
            "Install Date/Time", "Username / Display Name",
        ]
        ia_widths = [20.0, 22.0, 24.0, 34.0, 16.0, 26.0, 30.0]
        for c_idx, w in enumerate(ia_widths):
            ws_ia.set_column(c_idx, c_idx, w)
        ia_rows: list[list[str]] = []
        for pp in phone_profiles:
            did = str(pp.get("device_id") or "")
            fname = str(pp.get("friendly_name") or pp.get("label") or did)
            for app in pp.get("installed_apps") or []:
                if not isinstance(app, dict):
                    continue
                app_name = str(app.get("name") or app.get("app_name") or app.get("label") or app.get("package") or "")
                pkg = str(app.get("package") or app.get("package_name") or app.get("app_id") or "")
                ver = str(app.get("app_version") or app.get("version") or app.get("version_name") or "")
                inst = str(app.get("manual_install_at") or app.get("install_date") or app.get("install_time") or app.get("first_install_at") or app.get("installed_at") or "")
                u_parts: list[str] = []
                for uk in ("account_username", "username", "account_display_name", "display_name"):
                    uv = str(app.get(uk) or "").strip()
                    if uv and uv not in u_parts:
                        u_parts.append(uv)
                ia_rows.append([did, fname, app_name, pkg, ver, inst, " / ".join(u_parts)])
        apply_banner(
            ws_ia,
            len(ia_cols),
            "PUMA Canvas · Installed Apps",
            f"{len(ia_rows)} installed app record(s) across {len(phone_profiles)} phone(s) · {tz_caption}",
        )
        ws_ia.set_row(3, 28)
        ws_ia.freeze_panes(4, 0)
        for c_idx, hdr in enumerate(ia_cols):
            ws_ia.write_string(3, c_idx, hdr, fmt_hdr)
        if ia_rows:
            for r_off, rv in enumerate(ia_rows):
                r_no = 4 + r_off
                z = r_off % 2
                ws_ia.set_row(r_no, est_row_height(rv, ia_widths))
                for c_idx, val in enumerate(rv):
                    ws_ia.write_string(r_no, c_idx, safe_text(_scrub_text(val), trunc_actual), fmt_text[z])
            ws_ia.autofilter(3, 0, 3 + len(ia_rows), len(ia_cols) - 1)
        else:
            ws_ia.set_row(4, 24)
            ws_ia.merge_range(4, 0, 4, len(ia_cols) - 1, "No installed app records found for participating phones.", fmt_text[0])
        configure_print(ws_ia)

        # --- Sheet 7: Accounts ---
        ws_ac = book.add_worksheet("Accounts")
        ws_ac.set_tab_color("#7C3AED")
        ac_cols = [
            "Device ID", "Friendly Name", "App ID / Name", "Display Name",
            "Username / Handle", "Is Primary", "Status", "Notes",
        ]
        ac_widths = [20.0, 22.0, 26.0, 24.0, 28.0, 12.0, 14.0, 34.0]
        for c_idx, w in enumerate(ac_widths):
            ws_ac.set_column(c_idx, c_idx, w)
        ac_rows: list[list[str]] = []
        for pp in phone_profiles:
            did = str(pp.get("device_id") or "")
            fname = str(pp.get("friendly_name") or pp.get("label") or did)
            pa = pp.get("primary_account") if isinstance(pp.get("primary_account"), dict) else {}
            if any(str(pa.get(k) or "").strip() for k in ("type", "email", "display_name")):
                ac_rows.append([
                    did,
                    fname,
                    str(pa.get("type") or "Primary Device Account"),
                    str(pa.get("display_name") or ""),
                    _redact_profile_scalar(pa.get("email")),
                    "Yes",
                    "primary",
                    f"Added: {pa.get('added_at')}" if pa.get("added_at") else "",
                ])
            for acc in pp.get("accounts") or []:
                if not isinstance(acc, dict):
                    continue
                app_ref = " / ".join(x for x in (str(acc.get("app_id") or "").strip(), str(acc.get("app_name") or "").strip()) if x)
                handle = str(acc.get("username") or acc.get("account_alias") or acc.get("handle") or acc.get("email") or "")
                is_prim = "Yes" if bool(acc.get("is_primary")) or str(acc.get("role") or "").strip().lower() == "primary" else "No"
                status = str(acc.get("preparation_status") or acc.get("status") or "")
                ac_rows.append([
                    did,
                    fname,
                    app_ref,
                    str(acc.get("display_name") or ""),
                    handle,
                    is_prim,
                    status,
                    str(acc.get("notes") or ""),
                ])
        apply_banner(
            ws_ac,
            len(ac_cols),
            "PUMA Canvas · Accounts & Aliases",
            f"{len(ac_rows)} scrubbed account record(s) across {len(phone_profiles)} phone(s) · Credentials and secrets excluded",
        )
        ws_ac.set_row(3, 28)
        ws_ac.freeze_panes(4, 0)
        for c_idx, hdr in enumerate(ac_cols):
            ws_ac.write_string(3, c_idx, hdr, fmt_hdr)
        if ac_rows:
            for r_off, rv in enumerate(ac_rows):
                r_no = 4 + r_off
                z = r_off % 2
                ws_ac.set_row(r_no, est_row_height(rv, ac_widths))
                for c_idx, val in enumerate(rv):
                    ws_ac.write_string(r_no, c_idx, safe_text(_scrub_text(val), trunc_actual), fmt_text[z])
            ws_ac.autofilter(3, 0, 3 + len(ac_rows), len(ac_cols) - 1)
        else:
            ws_ac.set_row(4, 24)
            ws_ac.merge_range(4, 0, 4, len(ac_cols) - 1, "No account records found for participating phones.", fmt_text[0])
        configure_print(ws_ac)

        # --- Sheet 8: State Records ---
        ws_sr = book.add_worksheet("State Records")
        ws_sr.set_tab_color("#0F766E")
        sr_cols = [
            "Device ID", "Friendly Name", "Snapshot ID", "Recorded At", "SHA-256",
            "OS Version", "Build", "Timezone", "Locale", "Summary JSON",
        ]
        sr_widths = [20.0, 22.0, 22.0, 28.0, 44.0, 14.0, 26.0, 18.0, 12.0, 48.0]
        for c_idx, w in enumerate(sr_widths):
            ws_sr.set_column(c_idx, c_idx, w)
        sr_rows: list[list] = []
        for pp in phone_profiles:
            did = str(pp.get("device_id") or "")
            fname = str(pp.get("friendly_name") or pp.get("label") or did)
            for snap in pp.get("state_records") or []:
                if not isinstance(snap, dict):
                    continue
                payload = snap.get("snapshot") if isinstance(snap.get("snapshot"), dict) else {}
                sprof = payload.get("profile") if isinstance(payload.get("profile"), dict) else {}
                os_v = str(sprof.get("os_version") or payload.get("android_version") or "")
                os_b = str(sprof.get("os_build") or payload.get("build_fingerprint") or "")
                sum_obj = {
                    "reason": snap.get("reason") or payload.get("reason") or "",
                    "environment_kind": payload.get("environment_kind") or "",
                    "availability": payload.get("availability") or "",
                    "model": payload.get("model") or "",
                    "package_count": len(payload.get("packages") or payload.get("installed_apps") or payload.get("apps") or []),
                }
                sr_rows.append([
                    did,
                    fname,
                    str(snap.get("id") or ""),
                    snap.get("captured_at") or "",
                    str(snap.get("sha256") or ""),
                    os_v,
                    os_b,
                    str(payload.get("timezone") or ""),
                    str(payload.get("locale") or ""),
                    json.dumps(_scrub_json_value(sum_obj), ensure_ascii=False, sort_keys=True, default=str),
                ])
        apply_banner(
            ws_sr,
            len(sr_cols),
            "PUMA Canvas · State Records (Snapshots)",
            f"{len(sr_rows)} immutable SHA-256 environment snapshot(s) · {tz_caption}",
        )
        ws_sr.set_row(3, 28)
        ws_sr.freeze_panes(4, 0)
        for c_idx, hdr in enumerate(sr_cols):
            ws_sr.write_string(3, c_idx, hdr, fmt_hdr)
        if sr_rows:
            for r_off, rv in enumerate(sr_rows):
                r_no = 4 + r_off
                z = r_off % 2
                ws_sr.set_row(r_no, est_row_height([str(v) for v in rv], sr_widths))
                for c_idx, val in enumerate(rv):
                    if c_idx == 3:
                        write_date_cell(ws_sr, r_no, c_idx, val, z)
                    else:
                        ws_sr.write_string(r_no, c_idx, safe_text(_scrub_text(val), trunc_actual), fmt_text[z])
            ws_sr.autofilter(3, 0, 3 + len(sr_rows), len(sr_cols) - 1)
        else:
            ws_sr.set_row(4, 24)
            ws_sr.merge_range(4, 0, 4, len(sr_cols) - 1, "No state record snapshots found for participating phones.", fmt_text[0])
        configure_print(ws_sr)

        # --- Sheet 9: Phone Audit Logs ---
        ws_al = book.add_worksheet("Phone Audit Logs")
        ws_al.set_tab_color("#475569")
        al_cols = [
            "Device ID", "Friendly Name", "Event ID", "Timestamp", "Event Type",
            "Actor", "Summary / Field Diff",
        ]
        al_widths = [20.0, 22.0, 22.0, 28.0, 24.0, 18.0, 56.0]
        for c_idx, w in enumerate(al_widths):
            ws_al.set_column(c_idx, c_idx, w)
        al_rows: list[list] = []
        for pp in phone_profiles:
            did = str(pp.get("device_id") or "")
            fname = str(pp.get("friendly_name") or pp.get("label") or did)
            for row in _combined_phone_audit_rows(pp):
                al_rows.append([
                    did,
                    fname,
                    row["id"],
                    row["occurred_at"],
                    row["event_type"],
                    row["actor"],
                    row["summary"],
                ])
        apply_banner(
            ws_al,
            len(al_cols),
            "PUMA Canvas · Phone Audit Logs & Transitions",
            f"{len(al_rows)} scrubbed audit event / environment transition row(s) · {tz_caption}",
        )
        ws_al.set_row(3, 28)
        ws_al.freeze_panes(4, 0)
        for c_idx, hdr in enumerate(al_cols):
            ws_al.write_string(3, c_idx, hdr, fmt_hdr)
        if al_rows:
            for r_off, rv in enumerate(al_rows):
                r_no = 4 + r_off
                z = r_off % 2
                ws_al.set_row(r_no, est_row_height([str(v) for v in rv], al_widths))
                for c_idx, val in enumerate(rv):
                    if c_idx == 3:
                        write_date_cell(ws_al, r_no, c_idx, val, z)
                    elif c_idx == 6:
                        # Summary/diff cells are already scrubbed per-field by _combined_phone_audit_rows;
                        # re-running _scrub_text would collapse safe diffs alongside redacted labels.
                        ws_al.write_string(r_no, c_idx, safe_text(val, trunc_actual), fmt_text[z])
                    else:
                        ws_al.write_string(r_no, c_idx, safe_text(_scrub_text(val), trunc_actual), fmt_text[z])
            ws_al.autofilter(3, 0, 3 + len(al_rows), len(al_cols) - 1)
        else:
            ws_al.set_row(4, 24)
            ws_al.merge_range(4, 0, 4, len(al_cols) - 1, "No audit events or environment transitions found for participating phones.", fmt_text[0])
        configure_print(ws_al)

        env_obs = ctx.get("environmental_observations")
        if isinstance(env_obs, dict):
            obs_rows_data = list(env_obs.get("observations") or [])
            if obs_rows_data:
                ws_eo = book.add_worksheet("Environmental Observations")
                ws_eo.set_tab_color("#B45309")
                eo_cols = [
                    "Seq", "Observation ID", "Revision", "Retracted", "Category",
                    "Event Source", "Recorder Type", "Recorder", "Review State",
                    "Device ID", "Device Epoch ID", "Scenario Run ID",
                    "Observed UTC", "Observed Offset", "Occurred Start UTC",
                    "Occurred End UTC", "Occurred Offset", "Time Basis",
                    "Recorded UTC", "Description", "Details JSON", "Ledger Hash",
                ]
                eo_widths = [
                    8.0, 22.0, 10.0, 10.0, 22.0, 22.0, 14.0, 16.0, 22.0,
                    20.0, 20.0, 20.0, 26.0, 12.0, 26.0, 26.0, 12.0, 20.0,
                    26.0, 48.0, 44.0, 44.0,
                ]
                for c_idx, w in enumerate(eo_widths):
                    ws_eo.set_column(c_idx, c_idx, w)
                apply_banner(
                    ws_eo,
                    len(eo_cols),
                    "PUMA Canvas · Environmental Observations (Unsolicited)",
                    f"{len(obs_rows_data)} unsolicited environmental observation(s) · Excluded from journal entry counts · {tz_caption}",
                )
                ws_eo.set_row(3, 28)
                ws_eo.freeze_panes(4, 0)
                for c_idx, hdr in enumerate(eo_cols):
                    ws_eo.write_string(3, c_idx, hdr, fmt_hdr)
                for r_off, ob in enumerate(obs_rows_data):
                    r_no = 4 + r_off
                    z = r_off % 2
                    rv = [
                        int(ob.get("seq") or 0),
                        ob.get("id") or "",
                        int(ob.get("revision_n") or 1),
                        "Yes" if ob.get("retracted") else "No",
                        ob.get("category") or "",
                        ob.get("event_source") or "",
                        ob.get("recorder_type") or "",
                        ob.get("recorder_name") or "",
                        ob.get("review_state") or "",
                        ob.get("device_id") or "",
                        ob.get("device_epoch_id") or "",
                        ob.get("scenario_run_id") or "",
                        ob.get("observed_at_utc") or "",
                        ob.get("observed_tz_offset") or "",
                        ob.get("occurred_start_utc") or "",
                        ob.get("occurred_end_utc") or "",
                        ob.get("occurred_tz_offset") or "",
                        ob.get("time_basis") or "",
                        ob.get("recorded_at_utc") or "",
                        ob.get("description") or "",
                        json.dumps(_scrub_json_value(ob.get("details") or {}), ensure_ascii=False, sort_keys=True, default=str),
                        ob.get("ledger_hash") or "",
                    ]
                    ws_eo.set_row(r_no, est_row_height([str(v) for v in rv], eo_widths))
                    for c_idx, val in enumerate(rv):
                        if c_idx in (0, 2):
                            ws_eo.write_number(r_no, c_idx, int(val), fmt_int[z])
                        elif c_idx in (12, 14, 15, 18):
                            write_date_cell(ws_eo, r_no, c_idx, val, z)
                        elif c_idx == 20:
                            ws_eo.write_string(r_no, c_idx, safe_text(val, trunc_actual), fmt_text[z])
                        else:
                            ws_eo.write_string(r_no, c_idx, safe_text(_scrub_text(val), trunc_actual), fmt_text[z])
                ws_eo.autofilter(3, 0, 3 + len(obs_rows_data), len(eo_cols) - 1)
                configure_print(ws_eo)

            chk_rows_data = list(env_obs.get("checkpoints") or [])
            if chk_rows_data:
                ws_vc = book.add_worksheet("Version Checkpoints")
                ws_vc.set_tab_color("#0D9488")
                vc_cols = [
                    "Seq", "Checkpoint ID", "Group ID", "Kind", "Device ID",
                    "Epoch ID", "Platform", "Target Kind", "Target Identifier",
                    "Field", "Value", "Status", "Collection Method", "OS Derived",
                    "Observed UTC", "Observed Offset", "Recorded UTC",
                    "Scenario Run ID", "Detail Code", "Error Summary",
                    "Serial SHA-256", "Ledger Hash",
                ]
                vc_widths = [
                    8.0, 22.0, 22.0, 18.0, 20.0, 20.0, 12.0, 12.0, 30.0,
                    18.0, 24.0, 18.0, 22.0, 12.0, 26.0, 12.0, 26.0,
                    20.0, 18.0, 40.0, 44.0, 44.0,
                ]
                for c_idx, w in enumerate(vc_widths):
                    ws_vc.set_column(c_idx, c_idx, w)
                apply_banner(
                    ws_vc,
                    len(vc_cols),
                    "PUMA Canvas · Version Checkpoints",
                    f"{len(chk_rows_data)} device/app version checkpoint row(s) · Raw serials excluded (SHA-256 only) · {tz_caption}",
                )
                ws_vc.set_row(3, 28)
                ws_vc.freeze_panes(4, 0)
                for c_idx, hdr in enumerate(vc_cols):
                    ws_vc.write_string(3, c_idx, hdr, fmt_hdr)
                for r_off, ck in enumerate(chk_rows_data):
                    r_no = 4 + r_off
                    z = r_off % 2
                    rv = [
                        int(ck.get("seq") or 0),
                        ck.get("id") or "",
                        ck.get("checkpoint_group_id") or "",
                        ck.get("checkpoint_kind") or "",
                        ck.get("device_id") or "",
                        ck.get("device_epoch_id") or "",
                        ck.get("platform") or "",
                        ck.get("target_kind") or "",
                        ck.get("target_identifier") or "",
                        ck.get("field") or "",
                        ck.get("value") or "",
                        ck.get("status") or "",
                        ck.get("collection_method") or "",
                        "Yes" if ck.get("is_os_derived") else "No",
                        ck.get("observed_at_utc") or "",
                        ck.get("observed_tz_offset") or "",
                        ck.get("recorded_at_utc") or "",
                        ck.get("scenario_run_id") or "",
                        ck.get("detail_code") or "",
                        ck.get("error_summary") or "",
                        ck.get("hardware_serial_sha256") or "",
                        ck.get("ledger_hash") or "",
                    ]
                    ws_vc.set_row(r_no, est_row_height([str(v) for v in rv], vc_widths))
                    for c_idx, val in enumerate(rv):
                        if c_idx == 0:
                            ws_vc.write_number(r_no, c_idx, int(val), fmt_int[z])
                        elif c_idx in (14, 16):
                            write_date_cell(ws_vc, r_no, c_idx, val, z)
                        else:
                            ws_vc.write_string(r_no, c_idx, safe_text(_scrub_text(val), trunc_actual), fmt_text[z])
                ws_vc.autofilter(3, 0, 3 + len(chk_rows_data), len(vc_cols) - 1)
                configure_print(ws_vc)

        j_int_rows = [
            (e, _entry_intervention_fields(e))
            for e in entries
            if _has_intervention_data(_entry_intervention_fields(e)) or _entry_manual_mode(e) == "unplanned_manual_intervention"
        ]
        if j_int_rows:
            ws_iv = book.add_worksheet("Interventions")
            ws_iv.set_tab_color("#7C3AED")
            iv_cols = [
                "Seq", "Entry ID", "Date & time (Journal)", "Manual Mode",
                "Intervention Kind", "Intervention ID", "Skip Reason",
                "Skipped By Step ID", "Intervention Operator", "Intervention Note",
                "Recovery Of Step ID", "Related Entry ID", "Execution Policy",
                "Prior Hard Blocked Reason",
                "Operator Reported", "Independently Verified",
            ]
            iv_widths = [10.0, 22.0, 28.0, 26.0, 22.0, 22.0, 22.0, 20.0, 20.0, 42.0, 20.0, 22.0, 18.0, 24.0, 18.0, 22.0]
            for c_idx, w in enumerate(iv_widths):
                ws_iv.set_column(c_idx, c_idx, w)
            apply_banner(
                ws_iv,
                len(iv_cols),
                "PUMA Canvas - Interventions & Policy Skips",
                f"{len(j_int_rows)} intervention/skip entry row(s) - {tz_caption}",
            )
            ws_iv.set_row(3, 28)
            ws_iv.freeze_panes(4, 0)
            for c_idx, hdr in enumerate(iv_cols):
                ws_iv.write_string(3, c_idx, hdr, fmt_hdr)
            for r_off, (je, ivf) in enumerate(j_int_rows):
                r_no = 4 + r_off
                z = r_off % 2
                rv = [
                    int(je.get("seq") or 0),
                    str(je.get("id") or ""),
                    je.get("started_at") or "",
                    _format_manual_mode_label(_entry_manual_mode(je)),
                    ivf["intervention_kind"],
                    ivf["intervention_id"],
                    ivf["skip_reason"],
                    ivf["skipped_by_node_id"],
                    ivf["intervention_operator"],
                    ivf["intervention_note"],
                    ivf["recovery_of_node_id"],
                    ivf["related_entry_id"],
                    ivf["execution_policy"],
                    ivf["prior_hard_blocked_reason"],
                    "Yes" if ivf["operator_reported"] else "No",
                    "Yes" if ivf["independently_verified"] else "No",
                ]
                ws_iv.set_row(r_no, est_row_height([str(v) for v in rv], iv_widths))
                for c_idx, val in enumerate(rv):
                    if c_idx == 0:
                        ws_iv.write_number(r_no, c_idx, int(val), fmt_int[z])
                    elif c_idx == 2:
                        write_date_cell(ws_iv, r_no, c_idx, val, z)
                    else:
                        ws_iv.write_string(r_no, c_idx, safe_text(_scrub_text(val, _skip_uuid=(c_idx in {1, 5, 11})), trunc_actual), fmt_text[z])
            ws_iv.autofilter(3, 0, 3 + len(j_int_rows), len(iv_cols) - 1)
            configure_print(ws_iv)

        book.close()
        return tmp_path.read_bytes()
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass


def _render_journal_open_first_html(ctx: dict, included_files: list[str], evidence_items: list[dict]) -> bytes:
    """Render a self-contained, escaped OPEN-FIRST.html index for a Journal export package."""
    esc = html.escape
    tz_name = ctx["tz_name"]
    summary = ctx["summary"]

    def fmt_ts(val: object) -> str:
        return esc(_format_csv_timestamp(val, tz_name) or "-")

    kpi_cards = "".join(
        f'<div class="kpi"><span class="kpi-val">{int(summary.get(k) or 0)}</span>'
        f'<span class="kpi-lbl">{esc(lbl)}</span></div>'
        for k, lbl in (
            ("total", "Total"),
            ("returned", "Returned"),
            ("confirmed", "Confirmed"),
            ("partial", "Partial"),
            ("failed", "Failed"),
            ("unreviewed", "Unreviewed"),
            ("manual", "Manual"),
            ("amendments", "Amendments"),
        )
    )
    phone_rows_html = "".join(
        "<tr>"
        f"<td>{esc(str(p.get('device_label') or p.get('device_id') or 'Unassigned'))}</td>"
        f"<td>{int(p.get('total_actions') or 0)}</td>"
        f"<td>{int(p.get('outbound') or 0)}</td>"
        f"<td>{int(p.get('inbound') or 0)}</td>"
        f"<td>{int(p.get('bidirectional') or 0)}</td>"
        f"<td>{int(p.get('local') or 0)}</td>"
        f"<td>{int(p.get('system') or 0)}</td>"
        f"<td>{fmt_ts(p.get('first_seen'))}</td>"
        f"<td>{fmt_ts(p.get('last_seen'))}</td>"
        "</tr>"
        for p in ctx["phones"]
    ) or '<tr><td colspan="9" class="muted">No participating phones in this scope.</td></tr>'

    dir_rows_html = "".join(
        "<tr>"
        f"<td>{esc(str(d.get('source_label') or 'Unassigned'))} &rarr; {esc(str(d.get('target_label') or 'External / Local'))}</td>"
        f"<td>{esc(str(d.get('data_direction') or ''))}</td>"
        f"<td>{esc(str(d.get('app_name') or '—'))}</td>"
        f"<td>{int(d.get('action_count') or 0)}</td>"
        f"<td>{int(d.get('returned') or 0)}</td>"
        f"<td>{int(d.get('partial') or 0)}</td>"
        f"<td>{int(d.get('failed') or 0)}</td>"
        "</tr>"
        for d in ctx["directions"]
    ) or '<tr><td colspan="7" class="muted">No directed interactions in this scope.</td></tr>'

    entry_row_parts: list[str] = []
    for e in ctx["entries"]:
        ep_val = str(e.get("device_epoch_id") or "")
        ep_html = f"<br><small><code>{esc(ep_val)}</code></small>" if ep_val else ""
        snap_txt = _format_device_snapshot_cell(e.get("device_snapshot"))
        snap_html = f"<br><small>{esc(snap_txt)}</small>" if snap_txt else ""
        syn_txt = _format_synthetic_provenance_cell(e.get("synthetic_provenance"))
        syn_html = (
            ' <span class="badge" style="background:#fef3c7;color:#92400e;">SYNTHETIC</span>'
            f"<br><small>{esc(syn_txt)}</small>"
            if syn_txt
            else ""
        )
        mm_lbl = _format_manual_mode_label(_entry_manual_mode(e))
        mm_html = f' <span class="badge" style="background:#e0e7ff;color:#3730a3;">{esc(mm_lbl)}</span>' if mm_lbl else ""
        ivf_of = _entry_intervention_fields(e)
        iv_html = (
            f'<br><small><code>{esc(ivf_of["intervention_kind"] or ivf_of["skip_reason"] or "intervention")}</code>'
            f'{(" (" + esc(ivf_of["intervention_id"]) + ")") if ivf_of["intervention_id"] else ""}'
            f'{(" policy=" + esc(ivf_of["execution_policy"])) if ivf_of["execution_policy"] else ""}'
            f'{(" prior_hard_blocked=" + esc(ivf_of["prior_hard_blocked_reason"])) if ivf_of["prior_hard_blocked_reason"] else ""}</small>'
            if _has_intervention_data(ivf_of)
            else ""
        )
        entry_row_parts.append(
            "<tr>"
            f"<td>{int(e.get('seq') or 0)}</td>"
            f"<td>{fmt_ts(e.get('started_at'))}</td>"
            f"<td>{esc(str(e.get('device_label') or e.get('device_id') or ''))}{ep_html}{snap_html}</td>"
            f"<td>{esc(str(e.get('data_direction') or ''))}</td>"
            f"<td>{esc(str(e.get('app_name') or e.get('app_id') or '-'))}</td>"
            f"<td>{esc(_format_activity_cell(e))}{mm_html}{syn_html}{iv_html}</td>"
            f"<td><span class=\"badge\">{esc(str(e.get('run_outcome') or ''))}</span></td>"
            f"<td><span class=\"badge\">{esc(str(e.get('effective_practitioner_outcome') or 'unreviewed'))}</span></td>"
            f"<td>{esc(_scrub_text(e.get('effective_note') or ''))}</td>"
            "</tr>"
        )
    entry_rows_html = "".join(entry_row_parts) or '<tr><td colspan="9" class="muted">No journal entries match this scope.</td></tr>'
    syn_entries_html = [e for e in (ctx.get("entries") or []) if _is_synthetic_journal_entry(e)]
    syn_banner_html = ""
    if syn_entries_html:
        syn_items_html = "".join(
            f"<li><code>{esc(s)}</code></li>"
            for s in dict.fromkeys(_format_synthetic_provenance_cell(e.get("synthetic_provenance")) for e in syn_entries_html)
            if s
        )
        syn_noun = "entry" if len(syn_entries_html) == 1 else "entries"
        syn_banner_html = (
            '<section style="border-left:4px solid #d97706;background:#fffbeb;">'
            f"<h2>Synthetic Provenance Notice ({len(syn_entries_html)} synthetic {syn_noun})</h2>"
            '<p>Entries marked <strong>SYNTHETIC</strong> were generated or imported from synthetic bundles and are strictly separated from organic or human-performed handset activity.</p>'
            f"<ul>{syn_items_html}</ul>"
            "</section>"
        )
    of_sim_entries = [e for e in (ctx.get("entries") or []) if _entry_simulated_location_fields(e)[0]]
    of_res_entries = [e for e in (ctx.get("entries") or []) if _entry_simulated_location_fields(e)[2]]
    sim_loc_of_parts: list[str] = []
    if of_sim_entries:
        of_sim_items = "".join(
            f"<li><code>{esc(s)}</code></li>"
            for s in dict.fromkeys(_format_location_provenance_cell(e) for e in of_sim_entries)
            if s
        )
        sim_loc_of_parts.append(
            '<section style="border-left:4px solid #2563eb;background:#eff6ff;">'
            f'<h2>{_SIMULATED_LOCATION_LABEL_FALLBACK} ({len(of_sim_entries)} entr{"y" if len(of_sim_entries) == 1 else "ies"})</h2>'
            '<p>GPS coordinates and routes recorded by these actions were spoofed or simulated inputs and are NOT physical travel.</p>'
            f'<ul>{of_sim_items}</ul></section>'
        )
    if of_res_entries:
        of_res_refs = ", ".join(
            f"seq {int(e.get('seq') or 0)} ({esc(_scrub_text(e.get('id') or 'unknown', _skip_uuid=True))})"
            for e in of_res_entries
        )
        sim_loc_of_parts.append(
            '<section style="border-left:4px solid #c2410c;background:#fff7ed;">'
            f'<h2>Residual Location State Warning ({len(of_res_entries)} entr{"y" if len(of_res_entries) == 1 else "ies"})</h2>'
            f'<p>Residual simulated location state is possible until location reset is independently verified. Affected entries: {of_res_refs}.</p>'
            '</section>'
        )
    sim_loc_of_banner_html = "".join(sim_loc_of_parts)
    of_int_entries = [e for e in (ctx.get("entries") or []) if _has_intervention_data(_entry_intervention_fields(e))]
    int_of_banner_html = ""
    if of_int_entries:
        of_int_items = "".join(
            f"<li><code>{esc(iv['intervention_kind'] or 'intervention')}</code> "
            f"(ID: <code>{esc(iv['intervention_id'] or 'unrecorded')}</code>, "
            f"operator: {esc(iv['intervention_operator'] or 'operator')}, "
            f"operator_reported={'Yes' if iv['operator_reported'] else 'No'}, "
            f"independently_verified={'Yes' if iv['independently_verified'] else 'No'}"
            f"{(', skip_reason=' + esc(iv['skip_reason'])) if iv['skip_reason'] else ''}"
            f"{(', skipped_by=' + esc(iv['skipped_by_node_id'])) if iv['skipped_by_node_id'] else ''}"
            f"{(', related_entry_id=' + esc(iv['related_entry_id'])) if iv['related_entry_id'] else ''}"
            f"{(', execution_policy=' + esc(iv['execution_policy'])) if iv['execution_policy'] else ''}"
            f"{(', prior_hard_blocked_reason=' + esc(iv['prior_hard_blocked_reason'])) if iv['prior_hard_blocked_reason'] else ''}"
            f"{(', note: ' + esc(iv['intervention_note'])) if iv['intervention_note'] else ''})</li>"
            for iv in (_entry_intervention_fields(e) for e in of_int_entries)
        )
        int_of_banner_html = (
            '<section style="border-left:4px solid #7c3aed;background:#f5f3ff;">'
            f'<h2>Interactive Intervention Provenance ({len(of_int_entries)} entr{"y" if len(of_int_entries) == 1 else "ies"})</h2>'
            '<p>Operator recovery decisions, manual substitutions, policy skips, and skipped branches are recorded separately from automated pass results and independent forensic verification.</p>'
            f'<ul>{of_int_items}</ul></section>'
        )

    am_rows_html = "".join(
        "<tr>"
        f"<td>{int(a.get('seq') or 0)}</td>"
        f"<td>{esc(str(a.get('amends_entry_id') or ''))}</td>"
        f"<td>{esc(_scrub_text(a.get('amendment_reason') or ''))}</td>"
        f"<td>{esc(str(a.get('practitioner_outcome') or 'unreviewed'))}</td>"
        f"<td>{esc(_scrub_text(a.get('practitioner_note') or ''))}</td>"
        f"<td>{fmt_ts(a.get('recorded_at'))}</td>"
        "</tr>"
        for a in ctx["amendment_rows"]
    ) or '<tr><td colspan="6" class="muted">No amendments recorded for entries in this scope.</td></tr>'

    ev_rows_html = "".join(
        "<tr>"
        f"<td><a href=\"{esc(it['archive_path'])}\">{esc(it['archive_path'])}</a></td>"
        f"<td>{esc(it['kind'])}</td>"
        f"<td>{esc(it['entry_id'])}</td>"
        f"<td>{int(it['bytes'])}</td>"
        f"<td><code>{esc(it['sha256'])}</code></td>"
        "</tr>"
        for it in evidence_items
    ) or '<tr><td colspan="5" class="muted">No local evidence files were packaged.</td></tr>'

    files_html = "".join(f"<li><code>{esc(fn)}</code></li>" for fn in sorted(set(included_files + ["SHA256SUMS.txt"])))

    doc = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>PUMA Canvas - Run Journal Package</title>
<style>
  body {{ font-family: "Segoe UI", system-ui, -apple-system, sans-serif; margin: 0; color: #0f172a; background: #f8fafc; }}
  header {{ background: #0f172a; color: #fff; padding: 20px 28px; border-bottom: 4px solid #2563eb; }}
  header h1 {{ margin: 0 0 6px; font-size: 20px; }}
  header p {{ margin: 0; color: #cbd5e1; font-size: 13px; }}
  main {{ max-width: 1280px; margin: 0 auto; padding: 20px 28px 40px; }}
  .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 10px; margin: 16px 0 24px; }}
  .kpi {{ background: #fff; border: 1px solid #cbd5e1; border-radius: 6px; padding: 12px; }}
  .kpi-val {{ display: block; font-size: 22px; font-weight: 700; color: #1e3a5f; }}
  .kpi-lbl {{ font-size: 12px; color: #475569; }}
  section {{ background: #fff; border: 1px solid #cbd5e1; border-radius: 6px; padding: 16px 18px; margin-bottom: 18px; }}
  h2 {{ margin: 0 0 12px; font-size: 15px; color: #1e3a5f; border-bottom: 1px solid #e2e8f0; padding-bottom: 6px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
  th {{ background: #1e3a5f; color: #fff; text-align: left; padding: 7px 8px; border: 1px solid #cbd5e1; }}
  td {{ padding: 6px 8px; border: 1px solid #cbd5e1; vertical-align: top; }}
  tr:nth-child(even) td {{ background: #f8fafc; }}
  .badge {{ display: inline-block; padding: 2px 7px; border-radius: 10px; background: #e2e8f0; font-size: 11.5px; font-weight: 600; }}
  .muted {{ color: #64748b; font-style: italic; }}
  code {{ font-family: Consolas, monospace; font-size: 11.5px; }}
  .print-banner {{ margin: 14px 0 16px; padding: 10px 14px; background: #eff6ff; border: 1px solid #bfdbfe; border-left: 4px solid #1e3a5f; border-radius: 4px; font-size: 12.5px; color: #0f172a; }}
  @page {{ size: A4 landscape; margin: 11mm; }}
  @media print {{ .no-print {{ display: none !important; }} body {{ background: #fff; }} }}
</style>
</head>
<body>
<header>
  <h1>PUMA Canvas | Run Journal Export Package</h1>
  <p>Scope: {esc(ctx['scope_label'])} - {esc(ctx['scope_detail'])} | {int(ctx.get('included_count', len(ctx.get('entries') or [])))} included / {int(ctx.get('excluded_count', 0))} excluded of {int(ctx.get('total_matching_dataset', len(ctx.get('entries') or [])))} | Version: {esc(str(ctx.get('export_version') or wb.CANVAS_BUILD))} | Timezone: {esc(tz_name)} | Generated: {fmt_ts(ctx['generated_at'])}</p>
</header>
<main>
  <div class="print-banner no-print"><strong>Print / Save as PDF (macOS Safari or any browser, no Excel required):</strong> Use <code>File &gt; Print</code> (<code>Cmd+P</code> on macOS, <code>Ctrl+P</code> on Windows), select <em>Landscape</em> A4, enable background graphics, then choose <em>Save as PDF</em>. This package is completely offline with zero scripts or external network calls.</div>
  <div class="kpis">{kpi_cards}</div>
  {syn_banner_html}
  {sim_loc_of_banner_html}
  {int_of_banner_html}
  <section>
    <h2>Included Files</h2>
    <ul>{files_html}</ul>
    <p class="muted" style="margin-top:8px;">{esc(_CSV_IMPORT_NOTE)}</p>
  </section>
  <section>
    <h2>Participating Phones</h2>
    <table>
      <thead><tr><th>Phone</th><th>Total</th><th>Outbound</th><th>Inbound</th><th>Bidirectional</th><th>Local</th><th>System</th><th>First Seen</th><th>Last Seen</th></tr></thead>
      <tbody>{phone_rows_html}</tbody>
    </table>
  </section>
  <section>
    <h2>Directed Interactions Matrix</h2>
    <table>
      <thead><tr><th>Source Phone → Target Phone</th><th>Direction</th><th>App</th><th>Count</th><th>Returned</th><th>Partial</th><th>Failed</th></tr></thead>
      <tbody>{dir_rows_html}</tbody>
    </table>
  </section>
  <section>
    <h2>Journal Activities</h2>
    <table>
      <thead><tr><th>Seq</th><th>Date &amp; time (Journal)</th><th>Phone</th><th>Direction</th><th>App</th><th>Action / Intended Activity</th><th>Run Outcome</th><th>Practitioner Outcome</th><th>Note</th></tr></thead>
      <tbody>{entry_rows_html}</tbody>
    </table>
  </section>
  <section>
    <h2>Amendments</h2>
    <table>
      <thead><tr><th>Seq</th><th>Amends Entry ID</th><th>Reason</th><th>Updated Outcome</th><th>Updated Note</th><th>Amended At</th></tr></thead>
      <tbody>{am_rows_html}</tbody>
    </table>
  </section>
  <section>
    <h2>Packaged Evidence Files</h2>
    <table>
      <thead><tr><th>Archive Path</th><th>Kind</th><th>Entry ID</th><th>Bytes</th><th>SHA-256</th></tr></thead>
      <tbody>{ev_rows_html}</tbody>
    </table>
  </section>
{_render_observer_html_section(ctx.get("environmental_observations"), tz_name=tz_name, heading="Environmental Observations (Unsolicited)")}
</main>
</body>
</html>
"""
    return doc.encode("utf-8")


def _render_journal_gtd_dossier_html(ctx: dict, evidence_items: list[dict]) -> bytes:
    """Render a self-contained, print-ready Ground Truth Dataset dossier (gtd-dossier.html)."""
    esc = lambda v: html.escape(str(v), quote=True)
    tz_name = str(ctx.get("tz_name") or "Europe/London")
    entries = list(ctx.get("entries") or [])
    amendment_rows = list(ctx.get("amendment_rows") or [])
    phones = list(ctx.get("phones") or [])
    directions = list(ctx.get("directions") or [])
    summary = dict(ctx.get("summary") or {})
    ev_list = list(evidence_items or [])

    purpose_key = _resolve_dataset_purpose(ctx)
    purpose_label = _DATASET_PURPOSE_LABELS.get(purpose_key, purpose_key.replace("_", " ").title())
    purpose_display = f"{purpose_label} ({purpose_key})" if purpose_key in _DATASET_PURPOSE_LABELS else purpose_key

    retracted_entries = [e for e in entries if _entry_is_retracted(e)]
    anomalous_entries = [
        e for e in entries
        if str(e.get("run_outcome") or "").strip().lower() in (_ANOMALOUS_RUN_OUTCOMES | {"cancelled", "canceled", "uncertain", "uncertain_outcome"})
        or _is_entry_partial(e)
        or _is_entry_cancelled(e)
        or str(e.get("effective_practitioner_outcome") or e.get("practitioner_outcome") or "").strip().lower()
        in _ANOMALOUS_PRACTITIONER_OUTCOMES
    ]
    chain = _ledger_chain_summary(entries, amendment_rows)
    syn_dossier_entries = [e for e in entries if _is_synthetic_journal_entry(e)]
    syn_dossier_banner_html = ""
    if syn_dossier_entries:
        syn_dossier_items = "".join(
            f"<li><code>{esc(s)}</code></li>"
            for s in dict.fromkeys(_format_synthetic_provenance_cell(e.get("synthetic_provenance")) for e in syn_dossier_entries)
            if s
        )
        syn_dossier_banner_html = (
            '<div class="chain-box" style="border-left:4px solid #d97706;background:#fffbeb;margin-top:10px;">'
            f'<strong>Synthetic provenance notice ({len(syn_dossier_entries)} synthetic entr{"y" if len(syn_dossier_entries) == 1 else "ies"}):</strong> '
            'Synthetic-attributed entries are never conflated with organic or human activity.'
            f'<ul>{syn_dossier_items}</ul></div>'
        )
    sim_loc_entries = [e for e in entries if _entry_simulated_location_fields(e)[0]]
    residual_loc_entries = [e for e in entries if _entry_simulated_location_fields(e)[2]]
    sim_loc_banner_parts: list[str] = []
    if sim_loc_entries:
        sim_loc_items = "".join(
            f"<li><code>{esc(s)}</code></li>"
            for s in dict.fromkeys(_format_location_provenance_cell(e) for e in sim_loc_entries)
            if s
        )
        sim_loc_banner_parts.append(
            '<div class="chain-box" style="border-left:4px solid #2563eb;background:#eff6ff;margin-top:10px;">'
            f'<strong>{_SIMULATED_LOCATION_LABEL_FALLBACK} ({len(sim_loc_entries)} entr{"y" if len(sim_loc_entries) == 1 else "ies"}):</strong> '
            'GPS coordinates and routes recorded by these actions were spoofed or simulated inputs and are NOT physical travel.'
            f'<ul>{sim_loc_items}</ul></div>'
        )
    if residual_loc_entries:
        res_refs = ", ".join(
            f"seq {int(e.get('seq') or 0)} ({esc(_scrub_text(e.get('id') or 'unknown'))})"
            for e in residual_loc_entries
        )
        sim_loc_banner_parts.append(
            '<div class="chain-box" style="border-left:4px solid #c2410c;background:#fff7ed;margin-top:10px;">'
            f'<strong>Residual location state warning ({len(residual_loc_entries)} entr{"y" if len(residual_loc_entries) == 1 else "ies"}):</strong> '
            'Residual simulated location state is possible on the device until location reset is independently verified. '
            f'Affected entries: {res_refs}.</div>'
        )
    sim_loc_banner_html = "".join(sim_loc_banner_parts)
    int_dossier_entries = [
        e for e in entries
        if _has_intervention_data(_entry_intervention_fields(e))
    ]
    int_banner_html = ""
    if int_dossier_entries:
        int_items_html = "".join(
            f"<li><code>{esc(iv['intervention_kind'] or 'intervention')}</code> "
            f"(ID: <code>{esc(iv['intervention_id'] or 'unrecorded')}</code>, "
            f"operator: {esc(iv['intervention_operator'] or 'operator')}, "
            f"operator_reported={'Yes' if iv['operator_reported'] else 'No'}, "
            f"independently_verified={'Yes' if iv['independently_verified'] else 'No'}"
            f"{(', skip_reason=' + esc(iv['skip_reason'])) if iv['skip_reason'] else ''}"
            f"{(', skipped_by=' + esc(iv['skipped_by_node_id'])) if iv['skipped_by_node_id'] else ''}"
            f"{(', related_entry_id=' + esc(iv['related_entry_id'])) if iv['related_entry_id'] else ''}"
            f"{(', execution_policy=' + esc(iv['execution_policy'])) if iv['execution_policy'] else ''}"
            f"{(', prior_hard_blocked_reason=' + esc(iv['prior_hard_blocked_reason'])) if iv['prior_hard_blocked_reason'] else ''}"
            f"{(', note: ' + esc(iv['intervention_note'])) if iv['intervention_note'] else ''})</li>"
            for iv in (_entry_intervention_fields(e) for e in int_dossier_entries)
        )
        int_banner_html = (
            '<div class="chain-box" style="border-left:4px solid #7c3aed;background:#f5f3ff;margin-top:10px;">'
            f'<strong>Interactive intervention provenance ({len(int_dossier_entries)} entr{"y" if len(int_dossier_entries) == 1 else "ies"}):</strong> '
            'Operator recovery decisions, manual substitutions, policy skips, and skipped branches are recorded separately from automated pass results and independent forensic verification.'
            f'<ul>{int_items_html}</ul></div>'
        )
    planned_cp_entries = [e for e in entries if _entry_manual_mode(e) == "planned_manual_checkpoint"]
    unplanned_mi_entries = [e for e in entries if _entry_manual_mode(e) == "unplanned_manual_intervention"]
    manual_mode_banner_html = ""
    if planned_cp_entries or unplanned_mi_entries:
        manual_mode_banner_html = (
            '<div class="chain-box" style="border-left:4px solid #4338ca;background:#eef2ff;margin-top:10px;">'
            f'<strong>Manual activity classification:</strong> '
            f'{len(planned_cp_entries)} planned manual checkpoint(s) '
            f'(authored scenario checkpoints) and '
            f'{len(unplanned_mi_entries)} unplanned manual intervention(s) '
            '(reactive recovery or skip actions during execution).</div>'
        )

    ev_by_entry: dict[str, list[dict]] = {}
    for item in ev_list:
        if not isinstance(item, dict):
            continue
        eid = str(item.get("entry_id") or "")
        ev_by_entry.setdefault(eid, []).append(item)

    def fmt_ts(val: object) -> str:
        return esc(_format_csv_timestamp(val, tz_name) or "-")

    def fmt_utc_sub(val: object) -> str:
        if tz_name == "UTC":
            return ""
        utc_iso = _to_xsd_datetime(val)
        if not utc_iso:
            return ""
        return f'<div class="utc-sub">UTC: {esc(utc_iso)}</div>'

    def render_evidence_cell(entry: dict) -> str:
        eid = str(entry.get("id") or "")
        linked = ev_by_entry.get(eid) or []
        parts: list[str] = []
        linked_names: set[str] = set()
        for item in linked:
            rel_path = _safe_rel_evidence_path(item.get("archive_path"))
            fname = _safe_evidence_filename(item)
            linked_names.add(fname.lower())
            if rel_path:
                parts.append(
                    f'<div class="ev-item"><a href="{esc(rel_path)}">{esc(fname)}</a>'
                    f'<span class="ev-kind"> ({esc(str(item.get("kind") or "evidence"))})</span></div>'
                )
                suffix = Path(rel_path).suffix.lower()
                if rel_path.startswith("evidence/") and suffix in _INLINE_IMAGE_SUFFIXES:
                    parts.append(
                        f'<div class="thumb-wrap"><a href="{esc(rel_path)}">'
                        f'<img class="thumb" src="{esc(rel_path)}" alt="{esc(fname)}" loading="lazy"></a></div>'
                    )
            else:
                parts.append(f'<div class="ev-item">{esc(fname)}</div>')
        refs_text = _format_evidence_refs_cell(entry.get("evidence_refs"))
        if refs_text and not linked:
            parts.append(f'<div class="ev-ref">{esc(refs_text)}</div>')
        elif refs_text and linked:
            extra_refs = [
                r for r in _scrub_journal_evidence_refs(entry.get("evidence_refs"))
                if str(r.get("filename") or "").strip().lower() not in linked_names
            ]
            if extra_refs:
                extra_txt = _format_evidence_refs_cell(extra_refs)
                if extra_txt:
                    parts.append(f'<div class="ev-ref muted">{esc(extra_txt)}</div>')
        return "".join(parts) or '<span class="muted">-</span>'

    def render_outcome_badge(val: object) -> str:
        raw = str(val or "").strip() or "-"
        norm = raw.lower()
        cls = "badge"
        if norm in {"confirmed", "returned", "pass", "passed"}:
            cls += " badge-ok"
        elif norm in {"failed", "error"}:
            cls += " badge-err"
        elif norm in {"partial", "unable_to_confirm", "inconclusive", "blocked", "timeout"}:
            cls += " badge-warn"
        elif norm in {"manual", "manual_observation", "manual_human"}:
            cls += " badge-info"
        return f'<span class="{cls}">{esc(raw)}</span>'

    # --- Section 1: Overview & KPIs ---
    total_count = int(summary.get("total") if summary.get("total") is not None else len(entries))
    am_count = int(summary.get("amendments") if summary.get("amendments") is not None else len(amendment_rows))
    kpis = [
        ("Journal Entries", total_count),
        ("Amendments", am_count),
        ("Retractions", len(retracted_entries)),
        ("Unsuccessful / Anomalous", len(anomalous_entries)),
        ("Packaged Evidence", len(ev_list)),
        ("Participating Devices", len(phones)),
    ]
    kpi_html = "".join(
        f'<div class="kpi"><div class="kpi-val">{val}</div><div class="kpi-lbl">{esc(lbl)}</div></div>'
        for lbl, val in kpis
    )
    if chain["hashed_count"]:
        chain_html = (
            f'{chain["hashed_count"]} of {chain["total_rows"]} exported rows carry SHA-256 ledger hashes '
            f'(seq {chain["first_seq"]} &#8594; seq {chain["last_seq"]}). '
            f'First hash: <code class="hash">{esc(chain["first_hash"])}</code> &middot; '
            f'Head hash: <code class="hash">{esc(chain["last_hash"])}</code>'
        )
    else:
        chain_html = "No SHA-256 ledger hashes were present on exported rows."

    # --- Section 2: Epistemic Integrity Notice (8-Stage Separation) ---
    epistemic_stages = (
        ("1", "Intended", "Planned action or authored scenario step before execution."),
        ("2", "Attempted", "Dispatch issued by the harness, script, or operator."),
        ("3", "Executed", "Invocation returned a completion state from the target layer."),
        ("4", "Observed", "Contemporaneous UI, screenshot, log, or operator note captured."),
        ("5", "Expected Artefact", "Anticipated on-device or network residue recorded for reference."),
        ("6", "Confirmed Source Artefact", "Artefact directly corroborated from the acquired source image."),
        ("7", "Forensic Tool Interpretation", "Parsing and timeline claims produced by external analysis tools."),
        ("8", "Practitioner Verdict", "Final human-reviewed determination linking activity to evidence."),
    )
    stages_html = "".join(
        f'<div class="stage-card"><div class="stage-num">Stage {esc(n)}</div>'
        f'<div class="stage-title">{esc(t)}</div><div class="stage-desc">{esc(d)}</div></div>'
        for n, t, d in epistemic_stages
    )

    # --- Section 3: Device, Epoch & Account Inventory ---
    dev_meta: dict[str, dict] = {}

    def touch_dev(did: str, dlabel: str) -> dict:
        key = did or dlabel or "unassigned"
        if key not in dev_meta:
            dev_meta[key] = {
                "device_id": did,
                "device_label": dlabel or did or "Unassigned",
                "epochs": set(),
                "accounts": set(),
                "total_actions": 0,
                "outbound": 0,
                "inbound": 0,
                "bidirectional": 0,
                "local": 0,
                "system": 0,
                "first_seen": "",
                "last_seen": "",
            }
        return dev_meta[key]

    for p in phones:
        rec = touch_dev(str(p.get("device_id") or ""), str(p.get("device_label") or ""))
        rec["total_actions"] = int(p.get("total_actions") or 0)
        for dk in ("outbound", "inbound", "bidirectional", "local", "system"):
            rec[dk] = int(p.get(dk) or 0)
        rec["first_seen"] = str(p.get("first_seen") or "")
        rec["last_seen"] = str(p.get("last_seen") or "")

    for ep in ctx.get("device_epochs") or []:
        if isinstance(ep, dict):
            did = str(ep.get("device_id") or "")
            eid_val = str(ep.get("id") or ep.get("epoch_id") or "").strip()
            if did and eid_val:
                touch_dev(did, str(ep.get("device_label") or did))["epochs"].add(_scrub_text(eid_val))

    for acc in ctx.get("accounts") or []:
        if isinstance(acc, dict):
            did = str(acc.get("device_id") or "")
            label = str(acc.get("label") or acc.get("handle") or acc.get("account_id") or acc.get("id") or "").strip()
            if label:
                touch_dev(did, str(acc.get("device_label") or did))["accounts"].add(_scrub_text(label))

    for e in entries:
        did = str(e.get("device_id") or "")
        dlabel = str(e.get("device_label") or did or "Unassigned")
        rec = touch_dev(did, dlabel)
        ep_id = str(e.get("device_epoch_id") or e.get("epoch_id") or "").strip()
        if ep_id:
            rec["epochs"].add(_scrub_text(ep_id))
        for acc_txt in _extract_entry_accounts(e):
            rec["accounts"].add(acc_txt)
        if not phones:
            rec["total_actions"] += 1
            dd = str(e.get("data_direction") or "local").strip().lower()
            if dd in rec:
                rec[dd] += 1
            ts_val = str(e.get("started_at") or e.get("recorded_at") or "")
            if ts_val:
                if not rec["first_seen"] or ts_val < rec["first_seen"]:
                    rec["first_seen"] = ts_val
                if not rec["last_seen"] or ts_val > rec["last_seen"]:
                    rec["last_seen"] = ts_val

    dev_rows_sorted = sorted(dev_meta.values(), key=lambda r: (-r["total_actions"], r["device_label"].lower(), r["device_id"]))
    dev_rows_html = "".join(
        "<tr>"
        f"<td><strong>{esc(_scrub_text(d['device_label']))}</strong></td>"
        f"<td><code>{esc(_scrub_text(d['device_id'] or '-'))}</code></td>"
        f"<td>{esc(', '.join(sorted(d['epochs'])) or '-')}</td>"
        f"<td>{esc(', '.join(sorted(d['accounts'])) or '-')}</td>"
        f"<td class=\"num\">{d['total_actions']}</td>"
        f"<td>{d['outbound']} / {d['inbound']} / {d['bidirectional']} / {d['local']} / {d['system']}</td>"
        f"<td>{fmt_ts(d['first_seen'])}{fmt_utc_sub(d['first_seen'])}</td>"
        f"<td>{fmt_ts(d['last_seen'])}{fmt_utc_sub(d['last_seen'])}</td>"
        "</tr>"
        for d in dev_rows_sorted
    ) or '<tr><td colspan="8" class="muted">No participating devices recorded in this scope.</td></tr>'

    dir_section_html = ""
    if directions:
        dir_rows_html = "".join(
            "<tr>"
            f"<td>{esc(_scrub_text(d.get('source_label') or d.get('source_device_id') or 'Unassigned'))} "
            f"&rarr; {esc(_scrub_text(d.get('target_label') or d.get('target_device_id') or 'External / Local'))}</td>"
            f"<td>{esc(str(d.get('data_direction') or ''))}</td>"
            f"<td>{esc(_scrub_text(d.get('app_name') or '-'))}</td>"
            f"<td class=\"num\">{int(d.get('action_count') or 0)}</td>"
            f"<td class=\"num\">{int(d.get('returned') or 0)}</td>"
            f"<td class=\"num\">{int(d.get('partial') or 0)}</td>"
            f"<td class=\"num\">{int(d.get('failed') or 0)}</td>"
            "</tr>"
            for d in directions
        )
        dir_section_html = (
            '<h3>Directed Interactions Matrix</h3>'
            '<table><thead><tr><th>Source &rarr; Target</th><th>Direction</th><th>Application</th>'
            '<th>Count</th><th>Returned</th><th>Partial</th><th>Failed</th></tr></thead>'
            f'<tbody>{dir_rows_html}</tbody></table>'
        )

    # --- Section 4 & 5: Application Grouping ---
    app_groups: dict[str, dict] = {}
    for e in entries:
        app_name = str(e.get("app_name") or e.get("app_id") or e.get("app_package") or "Unassigned / System").strip()
        gkey = app_name.lower()
        if gkey not in app_groups:
            app_groups[gkey] = {
                "name": app_name,
                "packages": set(),
                "versions": set(),
                "entries": [],
                "returned": 0,
                "partial": 0,
                "failed": 0,
                "confirmed": 0,
                "manual": 0,
                "retracted": 0,
            }
        grp = app_groups[gkey]
        pkg = str(e.get("app_package") or "").strip()
        ver = str(e.get("app_version") or "").strip()
        if pkg:
            grp["packages"].add(_scrub_text(pkg))
        if ver:
            grp["versions"].add(_scrub_text(ver))
        grp["entries"].append(e)
        ro = str(e.get("run_outcome") or "").strip().lower()
        po = str(e.get("effective_practitioner_outcome") or e.get("practitioner_outcome") or "").strip().lower()
        if ro == "returned" and not _is_entry_partial(e) and not _is_entry_cancelled(e):
            grp["returned"] += 1
        if _is_entry_partial(e) or po == "partial":
            grp["partial"] += 1
        if ro == "failed" or po == "failed":
            grp["failed"] += 1
        if po == "confirmed":
            grp["confirmed"] += 1
        if str(e.get("entry_kind") or "").strip().lower() == "manual_activity":
            grp["manual"] += 1
        if _entry_is_retracted(e):
            grp["retracted"] += 1

    sorted_apps = sorted(app_groups.values(), key=lambda g: g["name"].lower())
    app_inv_html = "".join(
        "<tr>"
        f"<td><strong>{esc(_scrub_text(g['name']))}</strong></td>"
        f"<td><code>{esc(', '.join(sorted(g['packages'])) or '-')}</code></td>"
        f"<td>{esc(', '.join(sorted(g['versions'])) or '-')}</td>"
        f"<td class=\"num\">{len(g['entries'])}</td>"
        f"<td class=\"num\">{g['returned']}</td>"
        f"<td class=\"num\">{g['partial']}</td>"
        f"<td class=\"num\">{g['failed']}</td>"
        f"<td class=\"num\">{g['confirmed']}</td>"
        f"<td class=\"num\">{g['manual']}</td>"
        f"<td class=\"num\">{g['retracted']}</td>"
        "</tr>"
        for g in sorted_apps
    ) or '<tr><td colspan="10" class="muted">No applications recorded in this scope.</td></tr>'

    # --- Section 5: Hickman-Style App-Grouped Activity Tables ---
    app_blocks: list[str] = []
    for g in sorted_apps:
        pkg_str = ", ".join(sorted(g["packages"])) or "package not recorded"
        ver_str = ", ".join(sorted(g["versions"])) or "version not recorded"
        rows_html_parts: list[str] = []
        sorted_grp_entries = sorted(
            g["entries"],
            key=lambda r: (str(r.get("started_at") or r.get("recorded_at") or ""), int(r.get("seq") or 0), str(r.get("id") or "")),
        )
        for e in sorted_grp_entries:
            retracted = _entry_is_retracted(e)
            row_cls = ' class="row-retracted"' if retracted else ""
            d_part, t_part = _split_display_datetime(e.get("started_at") or e.get("recorded_at"), tz_name)
            params_txt = _format_params_cell(_effective_parameters(e))
            media_txt = _entry_media_descriptor(e)
            pm_parts: list[str] = []
            if params_txt:
                pm_parts.append(f'<div class="kv-block"><span class="sub-lbl">Params:</span> <code>{esc(params_txt)}</code></div>')
            if media_txt:
                pm_parts.append(f'<div class="kv-block"><span class="sub-lbl">Media:</span> <code>{esc(media_txt)}</code></div>')
            pm_html = "".join(pm_parts) or '<span class="muted">-</span>'
            exp_art = _entry_expected_artefact(e)
            exp_html = f'<div class="wrap-text">{esc(exp_art)}</div>' if exp_art else '<span class="muted">-</span>'
            ro = str(e.get("run_outcome") or "")
            po = str(e.get("effective_practitioner_outcome") or e.get("practitioner_outcome") or "unreviewed")
            note = _scrub_text(_effective_note(e))
            reason = _entry_retraction_reason(e)
            origin_lbl = _entry_origin_class(e)
            truth_lbl = _entry_truth_domain(e)
            review_bits = [
                f'<div>{render_outcome_badge(ro)} {render_outcome_badge(po)}</div>',
                f'<div class="meta-sub">{esc(origin_lbl)} &middot; {esc(truth_lbl)}</div>',
            ]
            if isinstance(e.get("synthetic_provenance"), dict) and e["synthetic_provenance"].get("is_synthetic") is True:
                review_bits.append(f'<div class="meta-sub"><strong>SYNTHETIC:</strong> <code>{esc(_format_synthetic_provenance_cell(e["synthetic_provenance"]))}</code></div>')
            sim_loc, sim_loc_label, residual_loc, _ = _entry_simulated_location_fields(e)
            if sim_loc:
                review_bits.append(
                    f'<div class="meta-sub"><span class="badge badge-info">{esc(sim_loc_label)}</span> '
                    f'<code>{esc(_format_location_provenance_cell(e))}</code></div>'
                )
            elif residual_loc:
                review_bits.append(
                    f'<div class="meta-sub"><code>{esc(_format_location_provenance_cell(e))}</code></div>'
                )
            if residual_loc:
                review_bits.append(
                    '<div class="meta-sub" style="color:#9a3412;font-weight:700;">'
                    'WARNING: Residual simulated location state possible until reset is verified.'
                    '</div>'
                )
            if isinstance(e.get("device_snapshot"), dict) and e["device_snapshot"]:
                review_bits.append(f'<div class="meta-sub">Snapshot: {esc(_format_device_snapshot_cell(e["device_snapshot"]))}</div>')
            mm_app_lbl = _format_manual_mode_label(_entry_manual_mode(e))
            if mm_app_lbl:
                review_bits.append(f'<div class="meta-sub"><span class="badge badge-info">{esc(mm_app_lbl)}</span></div>')
            ivf_app = _entry_intervention_fields(e)
            if _has_intervention_data(ivf_app):
                iv_parts = [
                    f'<span class="badge badge-warn">{esc(ivf_app["intervention_kind"] or ivf_app["skip_reason"] or "intervention")}</span>'
                ]
                if ivf_app["intervention_id"]:
                    iv_parts.append(f'<code>{esc(ivf_app["intervention_id"])}</code>')
                if ivf_app["intervention_operator"]:
                    iv_parts.append(f'operator={esc(ivf_app["intervention_operator"])}')
                if ivf_app["skip_reason"]:
                    iv_parts.append(f'skip_reason={esc(ivf_app["skip_reason"])}')
                if ivf_app["skipped_by_node_id"]:
                    iv_parts.append(f'skipped_by={esc(ivf_app["skipped_by_node_id"])}')
                if ivf_app["recovery_of_node_id"]:
                    iv_parts.append(f'recovery_of={esc(ivf_app["recovery_of_node_id"])}')
                if ivf_app["related_entry_id"]:
                    iv_parts.append(f'related_entry_id={esc(ivf_app["related_entry_id"])}')
                if ivf_app["execution_policy"]:
                    iv_parts.append(f'execution_policy={esc(ivf_app["execution_policy"])}')
                if ivf_app["prior_hard_blocked_reason"]:
                    iv_parts.append(f'prior_hard_blocked_reason={esc(ivf_app["prior_hard_blocked_reason"])}')
                iv_parts.append(f'operator_reported={"Yes" if ivf_app["operator_reported"] else "No"}')
                iv_parts.append(f'independently_verified={"Yes" if ivf_app["independently_verified"] else "No"}')
                review_bits.append(f'<div class="meta-sub">{" &middot; ".join(iv_parts)}</div>')
                if ivf_app["intervention_note"]:
                    review_bits.append(f'<div class="note-sub">Intervention note: {esc(ivf_app["intervention_note"])}</div>')
            if note:
                review_bits.append(f'<div class="note-sub">{esc(note)}</div>')
            if retracted:
                r_txt = f"RETRACTED: {reason}" if reason else "RETRACTED (soft tombstone)"
                review_bits.append(f'<div class="retract-tag">{esc(r_txt)}</div>')
            rows_html_parts.append(
                f"<tr{row_cls}>"
                f"<td class=\"nowrap\">{esc(d_part)}</td>"
                f"<td class=\"nowrap\">{esc(t_part)}{fmt_utc_sub(e.get('started_at') or e.get('recorded_at'))}</td>"
                f"<td><strong>{esc(_format_activity_cell(e) or '-')}</strong>"
                f"<div class=\"meta-sub\">seq {int(e.get('seq') or 0)} &middot; {esc(_scrub_text(e.get('device_label') or e.get('device_id') or ''))}"
                f" ({esc(str(e.get('data_direction') or 'local'))})</div></td>"
                f"<td>{pm_html}</td>"
                f"<td>{exp_html}</td>"
                f"<td>{''.join(review_bits)}</td>"
                f"<td>{render_evidence_cell(e)}</td>"
                "</tr>"
            )
        app_blocks.append(
            '<div class="app-block">'
            f'<h3>{esc(_scrub_text(g["name"]))} '
            f'<span class="app-meta">({esc(pkg_str)} &middot; {esc(ver_str)} &middot; {len(g["entries"])} entr{"y" if len(g["entries"]) == 1 else "ies"})</span></h3>'
            '<table><thead><tr>'
            '<th>Date</th><th>Time</th><th>Action</th><th>Parameters &amp; Media Descriptor</th>'
            '<th>Expected Artefact</th><th>Outcome / Review</th><th>Evidence</th>'
            f'</tr></thead><tbody>{"".join(rows_html_parts)}</tbody></table>'
            '</div>'
        )
    app_grouped_html = "".join(app_blocks) or '<p class="muted">No application activity entries in this scope.</p>'

    # --- Section 6: Global Chronological Activity Ledger ---
    chrono_entries = sorted(
        entries,
        key=lambda r: (str(r.get("started_at") or r.get("recorded_at") or ""), int(r.get("seq") or 0), str(r.get("id") or "")),
    )
    chrono_rows_html = "".join(
        f'<tr{" class=\"row-retracted\"" if _entry_is_retracted(e) else ""}>'
        f"<td class=\"num\">{int(e.get('seq') or 0)}</td>"
        f"<td class=\"nowrap\">{fmt_ts(e.get('started_at') or e.get('recorded_at'))}{fmt_utc_sub(e.get('started_at') or e.get('recorded_at'))}</td>"
        f"<td>{esc(_scrub_text(e.get('device_label') or e.get('device_id') or '-'))}</td>"
        f"<td>{esc(str(e.get('data_direction') or 'local'))}</td>"
        f"<td>{esc(_scrub_text(e.get('counterparty_device_label') or e.get('counterparty_device_id') or '-'))}</td>"
        f"<td>{esc(_scrub_text(e.get('app_name') or e.get('app_id') or '-'))}</td>"
        f"<td>{esc(_format_activity_cell(e) or '-')}"
        f"{'<div class=\"retract-tag\">RETRACTED</div>' if _entry_is_retracted(e) else ''}"
        f"{('<div class=\"meta-sub\"><strong>' + esc(_entry_simulated_location_fields(e)[1]) + '</strong></div>') if _entry_simulated_location_fields(e)[0] else ''}"
        f"{'<div class=\"meta-sub\" style=\"color:#9a3412;font-weight:700;\">Residual simulated location state possible</div>' if _entry_simulated_location_fields(e)[2] else ''}"
        f"{('<div class=\"meta-sub\"><strong>' + esc(_format_manual_mode_label(_entry_manual_mode(e))) + '</strong></div>') if _format_manual_mode_label(_entry_manual_mode(e)) else ''}"
        f"{('<div class=\"meta-sub\"><strong>Intervention:</strong> ' + esc(_entry_intervention_fields(e)['intervention_kind'] or _entry_intervention_fields(e)['skip_reason']) + ((' (' + esc(_entry_intervention_fields(e)['intervention_operator']) + ')') if _entry_intervention_fields(e)['intervention_operator'] else '') + ((' &middot; skipped_by=' + esc(_entry_intervention_fields(e)['skipped_by_node_id'])) if _entry_intervention_fields(e)['skipped_by_node_id'] else '') + ((' &middot; policy=' + esc(_entry_intervention_fields(e)['execution_policy'])) if _entry_intervention_fields(e)['execution_policy'] else '') + ((' &middot; prior_hard_blocked=' + esc(_entry_intervention_fields(e)['prior_hard_blocked_reason'])) if _entry_intervention_fields(e)['prior_hard_blocked_reason'] else '') + ((' &middot; related=' + esc(_entry_intervention_fields(e)['related_entry_id'])) if _entry_intervention_fields(e)['related_entry_id'] else '') + '</div>') if _has_intervention_data(_entry_intervention_fields(e)) else ''}</td>"
        f"<td class=\"num\">{round(max(0, int(e.get('duration_ms') or 0)) / 1000.0, 3):.3f}s</td>"
        f"<td><div class=\"meta-sub\">{esc(_scrub_text(e.get('session_name') or e.get('session_id') or '-'))}</div>"
        f"<div class=\"meta-sub\"><code>{esc(_scrub_text(e.get('scenario_run_id') or e.get('run_id') or ''))}</code></div></td>"
        f"<td><div class=\"meta-sub\">{esc(_entry_origin_class(e))}</div>"
        f"<div class=\"meta-sub\">{esc(_entry_truth_domain(e))}</div></td>"
        f"<td>{render_outcome_badge(e.get('run_outcome'))} {render_outcome_badge(e.get('effective_practitioner_outcome') or e.get('practitioner_outcome') or 'unreviewed')}</td>"
        f"<td>{render_evidence_cell(e)}</td>"
        "</tr>"
        for e in chrono_entries
    ) or '<tr><td colspan="12" class="muted">No journal entries match this scope.</td></tr>'

    # --- Section 7: Amendments, Retractions & Unsuccessful / Anomalous ---
    am_rows_html = "".join(
        "<tr>"
        f"<td class=\"num\">{int(a.get('seq') or 0)}</td>"
        f"<td><code>{esc(_scrub_text(a.get('id') or ''))}</code></td>"
        f"<td><code>{esc(_scrub_text(a.get('amends_entry_id') or ''))}</code></td>"
        f"<td>{esc(_scrub_text(a.get('amendment_reason') or '-'))}</td>"
        f"<td>{render_outcome_badge(a.get('practitioner_outcome') or 'unreviewed')}</td>"
        f"<td>{esc(_scrub_text(a.get('practitioner_note') or '-'))}</td>"
        f"<td class=\"nowrap\">{fmt_ts(a.get('recorded_at'))}{fmt_utc_sub(a.get('recorded_at'))}</td>"
        f"<td><code class=\"hash\">{esc(_scrub_text(a.get('ledger_hash') or '-'))}</code></td>"
        "</tr>"
        for a in amendment_rows
    ) or '<tr><td colspan="8" class="muted">No amendments recorded for entries in this scope.</td></tr>'

    retract_rows_html = "".join(
        "<tr>"
        f"<td class=\"num\">{int(e.get('seq') or 0)}</td>"
        f"<td><code>{esc(_scrub_text(e.get('id') or ''))}</code></td>"
        f"<td class=\"nowrap\">{fmt_ts(e.get('started_at') or e.get('recorded_at'))}{fmt_utc_sub(e.get('started_at') or e.get('recorded_at'))}</td>"
        f"<td>{esc(_scrub_text(e.get('device_label') or e.get('device_id') or '-'))}</td>"
        f"<td>{esc(_scrub_text(e.get('app_name') or e.get('app_id') or '-'))}</td>"
        f"<td>{esc(_format_activity_cell(e) or '-')}</td>"
        f"<td>{esc(_entry_retraction_reason(e) or 'Reason not recorded')}</td>"
        f"<td><code class=\"hash\">{esc(_scrub_text(e.get('ledger_hash') or '-'))}</code></td>"
        "</tr>"
        for e in retracted_entries
    ) or '<tr><td colspan="8" class="muted">No soft-tombstone retractions in this scope.</td></tr>'

    anom_rows_html = "".join(
        "<tr>"
        f"<td class=\"num\">{int(e.get('seq') or 0)}</td>"
        f"<td><code>{esc(_scrub_text(e.get('id') or ''))}</code></td>"
        f"<td class=\"nowrap\">{fmt_ts(e.get('started_at') or e.get('recorded_at'))}{fmt_utc_sub(e.get('started_at') or e.get('recorded_at'))}</td>"
        f"<td>{esc(_scrub_text(e.get('device_label') or e.get('device_id') or '-'))}</td>"
        f"<td>{esc(_scrub_text(e.get('app_name') or e.get('app_id') or '-'))}</td>"
        f"<td>{esc(_format_activity_cell(e) or '-')}</td>"
        f"<td>{render_outcome_badge(e.get('run_outcome'))}</td>"
        f"<td>{render_outcome_badge(e.get('effective_practitioner_outcome') or e.get('practitioner_outcome') or 'unreviewed')}</td>"
        f"<td>{esc(_scrub_text(_effective_note(e) or '-'))}</td>"
        f"<td><code class=\"hash\">{esc(_scrub_text(e.get('ledger_hash') or '-'))}</code></td>"
        "</tr>"
        for e in anomalous_entries
    ) or '<tr><td colspan="10" class="muted">No unsuccessful or anomalous actions in this scope.</td></tr>'

    # --- Section 8: Evidence & Integrity Manifest ---
    ev_rows_html = "".join(
        (
            "<tr>"
            f"<td>{esc(_safe_evidence_filename(it))}</td>"
            f"<td>{f'<a href=\"{esc(rp)}\"><code>{esc(rp)}</code></a>' if (rp := _safe_rel_evidence_path(it.get('archive_path'))) else '<span class=\"muted\">-</span>'}</td>"
            f"<td>{esc(_scrub_text(it.get('kind') or 'evidence'))}</td>"
            f"<td><code>{esc(_scrub_text(it.get('entry_id') or '-'))}</code></td>"
            f"<td class=\"num\">{int(it.get('bytes') or 0):,}</td>"
            f"<td><code class=\"hash\">{esc(_scrub_text(it.get('sha256') or '-'))}</code></td>"
            "</tr>"
        )
        for it in sorted(ev_list, key=lambda x: str(x.get("archive_path") or x.get("filename") or ""))
    ) or '<tr><td colspan="6" class="muted">No local evidence files were packaged with this dossier.</td></tr>'

    # --- Section 9: Phone Profiles, Apps, State Records & Audit Logs ---
    phone_profiles = list(ctx.get("phone_profiles") or [])
    pp_blocks_html: list[str] = []
    for pp in phone_profiles:
        if not isinstance(pp, dict):
            continue
        pp_did = _scrub_text(pp.get("device_id") or "")
        pp_label = _scrub_text(pp.get("friendly_name") or pp.get("label") or pp_did)
        matched = bool(pp.get("matched_in_device_manager"))
        prof = pp.get("profile") if isinstance(pp.get("profile"), dict) else {}
        nums = " / ".join(x for x in (_redact_profile_scalar(pp.get("phone_number") or prof.get("phone_number")), _redact_profile_scalar(pp.get("phone_number_2") or prof.get("phone_number_2"))) if x) or "-"
        imeis = " / ".join(x for x in (_redact_profile_scalar(pp.get("imei") or prof.get("imei")), _redact_profile_scalar(pp.get("imei_2") or prof.get("imei_2"))) if x) or "-"
        prim_acct = _extract_primary_account_label(pp) or "-"
        mk_mod = " ".join(x for x in (_scrub_text(pp.get("make") or pp.get("manufacturer") or ""), _scrub_text(pp.get("model") or "")) if x) or "-"
        os_str = " / ".join(x for x in (_scrub_text(pp.get("os_version") or ""), _scrub_text(pp.get("os_build") or "")) if x) or "-"
        pp_apps = [a for a in (pp.get("installed_apps") or []) if isinstance(a, dict)]
        pp_accts = [a for a in (pp.get("accounts") or []) if isinstance(a, dict)]
        pp_snaps = [s for s in (pp.get("state_records") or []) if isinstance(s, dict)]
        pp_events = [ev for ev in (pp.get("audit_logs") or []) if isinstance(ev, dict)]
        pp_trans = [tr for tr in (pp.get("environment_transitions") or []) if isinstance(tr, dict)]

        acct_rows = "".join(
            "<tr>"
            f"<td>{esc(' / '.join(x for x in (_scrub_text(a.get('app_id') or ''), _scrub_text(a.get('app_name') or '')) if x) or '-')}</td>"
            f"<td>{esc(_scrub_text(a.get('display_name') or '-'))}</td>"
            f"<td>{esc(_scrub_text(a.get('username') or a.get('account_alias') or a.get('handle') or a.get('email') or '-'))}</td>"
            f"<td>{esc('Yes' if bool(a.get('is_primary')) or str(a.get('role') or '').strip().lower() == 'primary' else 'No')}</td>"
            f"<td>{esc(_scrub_text(a.get('preparation_status') or a.get('status') or '-'))}</td>"
            "</tr>"
            for a in pp_accts
        ) or '<tr><td colspan="5" class="muted">No linked account aliases recorded.</td></tr>'

        app_rows = "".join(
            "<tr>"
            f"<td>{esc(_scrub_text(a.get('name') or a.get('app_name') or a.get('label') or a.get('package') or '-'))}</td>"
            f"<td><code>{esc(_scrub_text(a.get('package') or a.get('package_name') or a.get('app_id') or '-'))}</code></td>"
            f"<td>{esc(_scrub_text(a.get('app_version') or a.get('version') or a.get('version_name') or '-'))}</td>"
            f"<td>{esc(_scrub_text(a.get('manual_install_at') or a.get('install_date') or a.get('install_time') or a.get('first_install_at') or a.get('installed_at') or '-'))}</td>"
            f"<td>{esc(_scrub_text(' / '.join(dict.fromkeys(str(a.get(uk) or '').strip() for uk in ('account_username', 'username', 'account_display_name', 'display_name') if str(a.get(uk) or '').strip())) or '-'))}</td>"
            "</tr>"
            for a in pp_apps
        ) or '<tr><td colspan="5" class="muted">No installed app records found.</td></tr>'

        snap_rows_list: list[str] = []
        for s in pp_snaps:
            snap_obj = s.get("snapshot") if isinstance(s.get("snapshot"), dict) else {}
            s_prof = snap_obj.get("profile") if isinstance(snap_obj.get("profile"), dict) else {}
            s_os = _scrub_text(s_prof.get("os_version") or snap_obj.get("android_version") or "-")
            s_reason = _scrub_text(s.get("reason") or snap_obj.get("reason") or "-")
            snap_rows_list.append(
                "<tr>"
                f"<td><code>{esc(_scrub_text(s.get('id') or '-'))}</code></td>"
                f"<td class=\"nowrap\">{fmt_ts(s.get('captured_at'))}{fmt_utc_sub(s.get('captured_at'))}</td>"
                f"<td><code class=\"hash\">{esc(_scrub_text(s.get('sha256') or '-'))}</code></td>"
                f"<td>{esc(s_os)}</td>"
                f"<td>{esc(s_reason)}</td>"
                "</tr>"
            )
        snap_rows = "".join(snap_rows_list) or '<tr><td colspan="5" class="muted">No state record snapshots found.</td></tr>'

        combined_audit = _combined_phone_audit_rows(pp)
        audit_rows = "".join(
            "<tr>"
            f"<td><code>{esc(row['id'] or '-')}</code></td>"
            f"<td class=\"nowrap\">{fmt_ts(row['occurred_at'])}{fmt_utc_sub(row['occurred_at'])}</td>"
            f"<td>{esc(row['event_type'] or '-')}</td>"
            f"<td>{esc(row['actor'] or '-')}</td>"
            f"<td>{esc(row['summary'] or '-')}</td>"
            "</tr>"
            for row in combined_audit
        ) or '<tr><td colspan="5" class="muted">No audit events or environment transitions recorded.</td></tr>'

        match_badge = (
            '<span class="badge badge-ok">Matched in Device Manager</span>'
            if matched
            else '<span class="badge badge-warn">Not matched in Device Manager</span>'
        )
        pp_blocks_html.append(
            '<div class="app-block">'
            f'<h3>{esc(pp_label)} <span class="app-meta">(<code>{esc(pp_did)}</code>)</span> {match_badge}</h3>'
            '<dl class="meta-grid">'
            f'<div><dt>Make / Model</dt><dd>{esc(mk_mod)}</dd></div>'
            f'<div><dt>OS Version / Build</dt><dd>{esc(os_str)}</dd></div>'
            f'<div><dt>Hardware Serial</dt><dd><code>{esc(_redact_profile_scalar(pp.get("hardware_serial")) or "-")}</code></dd></div>'
            f'<div><dt>Wireless ADB Endpoint</dt><dd><code>{esc(_scrub_text(pp.get("adb_endpoint") or "-"))}</code></dd></div>'
            f'<div><dt>Environment / Status</dt><dd>{esc(_scrub_text(pp.get("environment_kind") or "-"))} &middot; {esc(_scrub_text(pp.get("operational_state") or pp.get("availability") or "-"))}</dd></div>'
            f'<div><dt>Phone Number(s)</dt><dd>{esc(nums)}</dd></div>'
            f'<div><dt>IMEI(s)</dt><dd>{esc(imeis)}</dd></div>'
            f'<div><dt>Timezone / Locale</dt><dd>{esc(_scrub_text(pp.get("timezone") or "-"))} &middot; {esc(_scrub_text(pp.get("locale") or "-"))}</dd></div>'
            f'<div><dt>Primary Account</dt><dd>{esc(prim_acct)}</dd></div>'
            f'<div><dt>Canvas Device ID</dt><dd><code>{esc(_scrub_text(pp.get("canvas_device_id") or "-"))}</code></dd></div>'
            '</dl>'
            f'<h3>Linked Accounts ({len(pp_accts)})</h3>'
            '<table><thead><tr><th>App ID / Name</th><th>Display Name</th><th>Username / Handle</th><th>Primary</th><th>Status</th></tr></thead>'
            f'<tbody>{acct_rows}</tbody></table>'
            f'<h3>Installed Apps ({len(pp_apps)})</h3>'
            '<table><thead><tr><th>App Name</th><th>Package</th><th>Version</th><th>Install Date/Time</th><th>Username / Display Name</th></tr></thead>'
            f'<tbody>{app_rows}</tbody></table>'
            f'<h3>State Records / SHA-256 Snapshots ({len(pp_snaps)})</h3>'
            '<table><thead><tr><th>Snapshot ID</th><th>Recorded At</th><th>SHA-256</th><th>OS Version</th><th>Reason</th></tr></thead>'
            f'<tbody>{snap_rows}</tbody></table>'
            f'<h3>Audit Logs &amp; Environment Transitions ({len(combined_audit)})</h3>'
            '<table><thead><tr><th>Event ID</th><th>Timestamp</th><th>Event Type</th><th>Actor</th><th>Summary / Field Diff</th></tr></thead>'
            f'<tbody>{audit_rows}</tbody></table>'
            '</div>'
        )
    phone_profiles_html = "".join(pp_blocks_html) or '<p class="muted">No participating phone profiles were recorded for this export scope.</p>'

    doc = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PUMA Canvas - Ground Truth Dataset Dossier</title>
<style>
  :root {{
    --ink: #0f172a;
    --ink-muted: #475569;
    --border: #cbd5e1;
    --border-soft: #e2e8f0;
    --accent: #1e3a5f;
    --accent-soft: #eff6ff;
    --surface: #ffffff;
    --zebra: #f8fafc;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
    font-size: 13px;
    line-height: 1.42;
    color: var(--ink);
    background: #f1f5f9;
  }}
  header {{
    background: var(--surface);
    color: var(--ink);
    border-top: 5px solid var(--accent);
    border-bottom: 1px solid var(--border);
    padding: 20px 28px 16px;
  }}
  header .eyebrow {{
    font-size: 11px;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    font-weight: 700;
    color: var(--accent);
    margin-bottom: 4px;
  }}
  header h1 {{ margin: 0 0 6px; font-size: 22px; font-weight: 700; color: var(--ink); }}
  header p {{ margin: 0; color: var(--ink-muted); font-size: 12.5px; }}
  main {{ max-width: 1440px; margin: 0 auto; padding: 18px 24px 40px; }}
  section {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 16px 18px;
    margin-bottom: 16px;
  }}
  h2 {{
    margin: 0 0 12px;
    font-size: 15px;
    color: var(--accent);
    border-bottom: 2px solid var(--accent);
    padding-bottom: 5px;
  }}
  h3 {{ margin: 14px 0 8px; font-size: 13.5px; color: var(--ink); }}
  .app-meta {{ font-weight: 400; font-size: 11.5px; color: var(--ink-muted); }}
  .meta-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 10px 18px;
    margin-bottom: 12px;
    padding: 10px 12px;
    background: var(--zebra);
    border: 1px solid var(--border-soft);
    border-radius: 3px;
    font-size: 12px;
  }}
  .meta-grid dt {{ font-weight: 700; color: var(--ink-muted); font-size: 11px; text-transform: uppercase; letter-spacing: 0.04em; }}
  .meta-grid dd {{ margin: 2px 0 0; color: var(--ink); }}
  .tz-notice, .chain-box {{
    margin: 10px 0 0;
    padding: 8px 11px;
    background: var(--accent-soft);
    border-left: 3px solid var(--accent);
    font-size: 12px;
    color: var(--ink);
  }}
  .chain-box {{ background: var(--zebra); border-left-color: #334155; }}
  .kpis {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(135px, 1fr));
    gap: 10px;
    margin: 12px 0;
  }}
  .kpi {{
    border: 1px solid var(--border);
    border-radius: 3px;
    padding: 9px 11px;
    background: var(--surface);
  }}
  .kpi-val {{ font-size: 20px; font-weight: 700; color: var(--accent); }}
  .kpi-lbl {{ font-size: 11px; color: var(--ink-muted); text-transform: uppercase; letter-spacing: 0.03em; }}
  .stage-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
    gap: 8px;
  }}
  .stage-card {{
    border: 1px solid var(--border);
    border-top: 3px solid var(--accent);
    border-radius: 3px;
    padding: 8px 10px;
    background: var(--zebra);
    break-inside: avoid;
    page-break-inside: avoid;
  }}
  .stage-num {{ font-size: 10px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: var(--accent); }}
  .stage-title {{ font-size: 12.5px; font-weight: 700; margin: 2px 0; }}
  .stage-desc {{ font-size: 11.5px; color: var(--ink-muted); }}
  table {{ width: 100%; border-collapse: collapse; font-size: 11.5px; margin-top: 6px; }}
  thead {{ display: table-header-group; }}
  th {{
    background: #1e3a5f;
    color: #fff;
    text-align: left;
    padding: 6px 7px;
    border: 1px solid var(--border);
    font-weight: 600;
    vertical-align: bottom;
  }}
  td {{ padding: 5px 7px; border: 1px solid var(--border); vertical-align: top; word-break: break-word; }}
  tr:nth-child(even) td {{ background: var(--zebra); }}
  tr {{ break-inside: avoid; page-break-inside: avoid; }}
  tr.row-retracted td {{ background: #fef2f2 !important; color: #7f1d1d; }}
  .app-block {{ margin-top: 12px; break-inside: avoid-page; }}
  .num {{ text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .nowrap {{ white-space: nowrap; }}
  .muted {{ color: #64748b; font-style: italic; }}
  .meta-sub {{ font-size: 10.5px; color: var(--ink-muted); margin-top: 2px; }}
  .utc-sub {{ font-size: 10px; color: #64748b; font-family: Consolas, monospace; margin-top: 2px; }}
  .note-sub {{ font-size: 11px; color: var(--ink); margin-top: 3px; }}
  .retract-tag {{
    display: inline-block;
    margin-top: 3px;
    padding: 1px 5px;
    border: 1px solid #b91c1c;
    border-radius: 2px;
    background: #fee2e2;
    color: #991b1b;
    font-size: 10px;
    font-weight: 700;
  }}
  .sub-lbl {{ font-weight: 700; color: var(--ink-muted); font-size: 10.5px; }}
  .kv-block {{ margin-bottom: 3px; font-size: 11px; }}
  .wrap-text {{ white-space: pre-wrap; }}
  code {{ font-family: Consolas, "Courier New", monospace; font-size: 10.5px; word-break: break-all; }}
  code.hash {{ font-size: 9.5px; }}
  .badge {{
    display: inline-block;
    padding: 1px 6px;
    border-radius: 3px;
    border: 1px solid #cbd5e1;
    background: #f1f5f9;
    color: #334155;
    font-size: 10.5px;
    font-weight: 600;
    margin-bottom: 2px;
  }}
  .badge-ok {{ background: #dcfce7; border-color: #86efac; color: #166534; }}
  .badge-err {{ background: #fee2e2; border-color: #fca5a5; color: #991b1b; }}
  .badge-warn {{ background: #ffedd5; border-color: #fdba74; color: #9a3412; }}
  .badge-info {{ background: #dbeafe; border-color: #93c5fd; color: #1e40af; }}
  .ev-item {{ margin-bottom: 2px; font-size: 11px; }}
  .ev-kind {{ color: var(--ink-muted); font-size: 10px; }}
  .ev-ref {{ font-size: 10.5px; }}
  .thumb-wrap {{ margin: 4px 0 6px; }}
  .thumb {{
    max-width: 150px;
    max-height: 110px;
    border: 1px solid var(--border);
    border-radius: 2px;
    display: block;
    background: #fff;
  }}
  a {{ color: #1d4ed8; text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}
  footer {{
    margin-top: 12px;
    padding: 10px 4px;
    font-size: 11px;
    color: var(--ink-muted);
    text-align: center;
  }}
  .print-banner {{
    margin: 0 0 14px;
    padding: 10px 14px;
    background: var(--accent-soft);
    border: 1px solid #bfdbfe;
    border-left: 4px solid var(--accent);
    border-radius: 3px;
    font-size: 12px;
    color: var(--ink);
  }}
  @page {{ size: A4 landscape; margin: 11mm; }}
  @media print {{
    .no-print {{ display: none !important; }}
    body {{
      background: #fff;
      font-size: 9pt;
      print-color-adjust: exact;
      -webkit-print-color-adjust: exact;
    }}
    header {{ padding: 8px 0 10px; border-top: 3px solid var(--accent); }}
    main {{ max-width: none; padding: 8px 0 0; }}
    section {{
      border: 1px solid #cbd5e1;
      border-radius: 0;
      padding: 10px 12px;
      margin-bottom: 10px;
      box-shadow: none;
    }}
    table {{ font-size: 7.5pt; }}
    th, td {{ padding: 3.5px 4.5px; }}
    .thumb {{ max-width: 110px; max-height: 82px; }}
    a {{ color: var(--ink); text-decoration: underline; }}
    .page-break {{ page-break-before: always; break-before: page; }}
  }}
</style>
</head>
<body>
<header>
  <div class="eyebrow">PUMA Canvas &middot; Ground Truth Dataset Dossier</div>
  <h1>{esc(ctx.get('scope_label') or 'Run Journal')} - {esc(ctx.get('scope_detail') or '')}</h1>
  <p>Dataset purpose: <strong>{esc(purpose_display)}</strong> &middot; Display timezone: <strong>{esc(tz_name)}</strong> &middot; Generated: {fmt_ts(ctx.get('generated_at'))}</p>
</header>
<main>
  <div class="print-banner no-print"><strong>Print / Save as PDF (macOS Safari or any browser, no Excel required):</strong> Use <code>File &gt; Print</code> (<code>Cmd+P</code> on macOS, <code>Ctrl+P</code> on Windows), select <em>Landscape</em> A4, enable background graphics, then choose <em>Save as PDF</em>. {esc(_CSV_IMPORT_NOTE)}</div>
  <section id="overview">
    <h2>1. Dataset Overview &amp; Purpose</h2>
    <dl class="meta-grid">
      <div><dt>Dataset Purpose</dt><dd>{esc(purpose_display)}</dd></div>
      <div><dt>Export Scope</dt><dd>{esc(ctx.get('scope_label') or '')} (<code>{esc(ctx.get('scope') or '')}</code>)</dd></div>
      <div><dt>Scope Detail</dt><dd>{esc(ctx.get('scope_detail') or '-')}</dd></div>
      <div><dt>Included / Excluded</dt><dd>{int(ctx.get('included_count', len(entries)))} included &middot; {int(ctx.get('excluded_count', 0))} excluded (of {int(ctx.get('total_matching_dataset', len(entries)))} total matching dataset)</dd></div>
      <div><dt>Active Filters</dt><dd>{esc(_format_active_filters_text(ctx.get('active_filters')))}</dd></div>
      <div><dt>Selected Devices</dt><dd>{esc(_format_id_list_text(ctx.get('selected_devices'), 'All devices'))}</dd></div>
      <div><dt>Selected Sessions</dt><dd>{esc(_format_id_list_text(ctx.get('selected_sessions'), 'All sessions'))}</dd></div>
      <div><dt>Export Version</dt><dd><code>{esc(str(ctx.get('export_version') or wb.CANVAS_BUILD))}</code></dd></div>
      <div><dt>Generated Timestamp</dt><dd>{fmt_ts(ctx.get('generated_at'))}{fmt_utc_sub(ctx.get('generated_at'))}</dd></div>
      <div><dt>Build / Commit</dt><dd><code>{esc(str(wb.CANVAS_BUILD))}</code> / <code>{esc(str(wb.CANVAS_SOURCE_COMMIT))}</code></dd></div>
      <div><dt>Display Timezone</dt><dd><code>{esc(tz_name)}</code></dd></div>
    </dl>
    <div class="kpis">{kpi_html}</div>
    <div class="tz-notice"><strong>Timezone notice:</strong> Human-readable dates and times in this dossier are displayed in <strong>{esc(tz_name)}</strong>. Canonical machine-readable timestamps remain stored and exported in UTC (ISO 8601).</div>
    <div class="chain-box"><strong>SHA-256 ledger chain summary:</strong> {chain_html}</div>
    {syn_dossier_banner_html}
    {sim_loc_banner_html}
    {int_banner_html}
    {manual_mode_banner_html}
  </section>

  <section id="epistemic-notice">
    <h2>2. Epistemic Integrity Notice</h2>
    <p class="meta-sub" style="margin-bottom:8px;">Activities, expectations, tool interpretations, and practitioner verdicts remain distinct evidentiary layers throughout this dossier.</p>
    <div class="stage-grid">{stages_html}</div>
  </section>

  <section id="device-inventory">
    <h2>3. Participating Device, Epoch &amp; Account Inventory</h2>
    <table>
      <thead>
        <tr>
          <th>Device / Label</th><th>Device ID</th><th>Epoch ID(s)</th><th>Observed Accounts / Handles</th>
          <th>Actions</th><th>Out / In / Bi / Loc / Sys</th><th>First Seen</th><th>Last Seen</th>
        </tr>
      </thead>
      <tbody>{dev_rows_html}</tbody>
    </table>
    {dir_section_html}
  </section>

  <section id="app-inventory">
    <h2>4. Application Inventory</h2>
    <table>
      <thead>
        <tr>
          <th>Application</th><th>Package</th><th>Version(s)</th><th>Actions</th>
          <th>Returned</th><th>Partial</th><th>Failed</th><th>Confirmed</th><th>Manual</th><th>Retracted</th>
        </tr>
      </thead>
      <tbody>{app_inv_html}</tbody>
    </table>
  </section>

  <section id="app-activities" class="page-break">
    <h2>5. Application-Grouped Activity Tables</h2>
    <p class="meta-sub">Grouped alphabetically by application name for side-by-side forensic examination. Soft-tombstoned retractions remain visible and flagged.</p>
    {app_grouped_html}
  </section>

  <section id="global-ledger" class="page-break">
    <h2>6. Global Chronological Activity Ledger</h2>
    <table>
      <thead>
        <tr>
          <th>Seq</th><th>Date &amp; time (Journal)</th><th>Device</th><th>Direction</th><th>Counterparty</th>
          <th>App</th><th>Action</th><th>Duration</th><th>Session / Run</th>
          <th>Origin / Truth Domain</th><th>Outcome / Review</th><th>Evidence</th>
        </tr>
      </thead>
      <tbody>{chrono_rows_html}</tbody>
    </table>
  </section>

  <section id="amendments-anomalies" class="page-break">
    <h2>7. Amendments, Soft-Tombstone Retractions &amp; Unsuccessful / Anomalous Actions</h2>
    <h3>7.1 Append-Only Amendments ({len(amendment_rows)})</h3>
    <table>
      <thead>
        <tr>
          <th>Seq</th><th>Amendment ID</th><th>Amends Entry ID</th><th>Reason</th>
          <th>Updated Outcome</th><th>Updated Note</th><th>Amended At</th><th>Ledger Hash</th>
        </tr>
      </thead>
      <tbody>{am_rows_html}</tbody>
    </table>
    <h3>7.2 Soft-Tombstone Retractions ({len(retracted_entries)})</h3>
    <table>
      <thead>
        <tr>
          <th>Seq</th><th>Entry ID</th><th>Date &amp; time (Journal)</th><th>Device</th>
          <th>App</th><th>Action</th><th>Retraction Reason</th><th>Ledger Hash</th>
        </tr>
      </thead>
      <tbody>{retract_rows_html}</tbody>
    </table>
    <h3>7.3 Unsuccessful &amp; Anomalous Actions ({len(anomalous_entries)})</h3>
    <table>
      <thead>
        <tr>
          <th>Seq</th><th>Entry ID</th><th>Date &amp; time (Journal)</th><th>Device</th><th>App</th>
          <th>Action</th><th>Run Outcome</th><th>Practitioner Outcome</th><th>Note</th><th>Ledger Hash</th>
        </tr>
      </thead>
      <tbody>{anom_rows_html}</tbody>
    </table>
  </section>

  <section id="evidence-manifest">
    <h2>8. Evidence &amp; Integrity Manifest</h2>
    <table>
      <thead>
        <tr>
          <th>Filename</th><th>Relative Path</th><th>Kind</th><th>Linked Entry ID</th><th>Bytes</th><th>SHA-256</th>
        </tr>
      </thead>
      <tbody>{ev_rows_html}</tbody>
    </table>
    <p class="meta-sub" style="margin-top:8px;">When delivered inside a ZIP export package, all files including this dossier and any packaged evidence are checksummed in <code>SHA256SUMS.txt</code>.</p>
  </section>

  <section id="phone-profiles" class="page-break">
    <h2>9. Phone Profiles, Apps, State Records &amp; Audit Logs</h2>
    <p class="meta-sub" style="margin-bottom:8px;">Device Manager identity metadata, installed apps, scrubbed account aliases, immutable SHA-256 state snapshots, and audit/transition history for selected and participating phones. Credentials and secrets are excluded.</p>
    {phone_profiles_html}
  </section>
{_render_observer_html_section(ctx.get("environmental_observations"), tz_name=tz_name, heading="10. Environmental Observations (Unsolicited)", section_class="page-break")}
</main>
<footer>PUMA Canvas Ground Truth Dataset Dossier &middot; Self-contained offline document (no external network resources)</footer>
</body>
</html>
"""
    return doc.encode("utf-8")


def _journal_case_uco_jsonld_bytes_from_ctx(ctx: dict, evidence_items: list[dict]) -> bytes:
    """Serialize exported Run Journal context into deterministic UTF-8 CASE/UCO/PROV/DCAT JSON-LD."""
    entries = list(ctx.get("entries") or [])
    amendment_rows = list(ctx.get("amendment_rows") or [])
    phones = list(ctx.get("phones") or [])
    ev_list = list(evidence_items or [])

    stem_tok = _safe_urn_token(ctx.get("stem") or "journal", fallback="journal")
    dataset_uri = f"urn:puma:dataset:{stem_tok}"
    purpose_key = _resolve_dataset_purpose(ctx)
    tz_name = str(ctx.get("tz_name") or "Europe/London")

    syn_jsonld_count = sum(1 for e in entries if _is_synthetic_journal_entry(e))
    int_jsonld_count = sum(1 for e in entries if _has_intervention_data(_entry_intervention_fields(e)))
    ctx_exec_policy_ld = _resolve_ctx_execution_policy(ctx)
    counts_ld = _compute_journal_manifest_counts(entries, amendment_rows)
    dataset_node: dict = {
        "@id": dataset_uri,
        "@type": "dcat:Dataset",
        "dcat:title": _scrub_text(
            f"PUMA Canvas Ground Truth Dataset - {ctx.get('scope_label') or 'Run Journal'} ({ctx.get('scope_detail') or ''})"
        ),
        "puma:scope": _scrub_text(str(ctx.get("scope") or "")),
        "puma:datasetPurpose": purpose_key,
        "puma:displayTimezone": tz_name,
        "puma:entryCount": len(entries),
        "puma:amendmentCount": len(amendment_rows),
        "puma:interventionCount": int_jsonld_count,
        "puma:includedCount": int(ctx.get("included_count", len(entries))),
        "puma:excludedCount": int(ctx.get("excluded_count", 0)),
        "puma:totalMatchingDataset": int(ctx.get("total_matching_dataset", len(entries))),
        "puma:evidenceCount": len(ev_list),
        "puma:hasSyntheticEntries": bool(syn_jsonld_count),
        "puma:syntheticEntryCount": syn_jsonld_count,
        "puma:provenanceSummary": counts_ld["provenance_summary"],
    }
    if ctx_exec_policy_ld:
        dataset_node["puma:executionPolicy"] = _scrub_text(ctx_exec_policy_ld)
    eo_summary_ld = ctx.get("expected_outcomes_summary")
    if isinstance(eo_summary_ld, dict) and eo_summary_ld.get("manifest_sha256"):
        dataset_node["puma:expectedOutcomesManifestSha256"] = str(eo_summary_ld["manifest_sha256"]).lower()
    lifecycle_ld = ctx.get("environment_lifecycle_events")
    if isinstance(lifecycle_ld, list) and lifecycle_ld:
        dataset_node["puma:environmentLifecycleEventCount"] = len(lifecycle_ld)
    gen_utc = _to_xsd_datetime(ctx.get("generated_at"))
    if gen_utc:
        dataset_node["prov:generatedAtTime"] = {"@type": "xsd:dateTime", "@value": gen_utc}

    # --- Agents / Software performers (kept distinct from MobileDevice instruments) ---
    agent_map: dict[str, dict] = {}

    def register_performer(execution_method: str, entry_kind: str = "") -> str:
        em = str(execution_method or "").strip().lower()
        ek = str(entry_kind or "").strip().lower()
        if em == "not_executed":
            return ""
        if ek == "amendment" or em == "manual_user":
            uri = "urn:puma:agent:practitioner"
            types: list[str] = ["uco-core:Identity", "prov:Agent"]
            name = "Practitioner"
        elif em == "assisted_hybrid":
            uri = "urn:puma:agent:practitioner-assisted"
            types = ["uco-core:Identity", "prov:Agent"]
            name = "Practitioner (PUMA-Assisted)"
        elif em == "farm_provisioned":
            uri = "urn:puma:agent:puma-farm-provisioner"
            types = ["uco-core:Identity", "uco-observable:Software", "prov:SoftwareAgent"]
            name = "PUMA Farm Provisioner"
        elif em == "service_api":
            uri = "urn:puma:agent:puma-service-api"
            types = ["uco-core:Identity", "uco-observable:Software", "prov:SoftwareAgent"]
            name = "PUMA Canvas Service API"
        else:
            uri = "urn:puma:agent:puma-canvas-automation"
            types = ["uco-core:Identity", "uco-observable:Software", "prov:SoftwareAgent"]
            name = "PUMA Canvas Automation"
        if uri not in agent_map:
            agent_map[uri] = {
                "@id": uri,
                "@type": types,
                "uco-core:name": name,
                "puma:executionMethod": em or ("manual_user" if ek == "amendment" else "puma_behavioural"),
            }
        return uri

    # --- Devices (modelled exclusively as uco-action:instrument, never performer) ---
    device_map: dict[str, dict] = {}

    def register_device(dev_id: str, dev_label: str, epoch_id: str = "", dev_env: str = "") -> str:
        clean_id = _scrub_text(str(dev_id or "").strip())
        clean_label = _scrub_text(str(dev_label or clean_id or "Unassigned").strip())
        key = clean_id or clean_label
        if not key:
            return ""
        uri = f"urn:puma:device:{_safe_urn_token(key, fallback='device')}"
        if uri not in device_map:
            device_map[uri] = {
                "@id": uri,
                "@type": "uco-observable:MobileDevice",
                "uco-core:name": clean_label,
                "puma:deviceId": clean_id,
                "_epochs": set(),
                "_envs": set(),
            }
        elif clean_label and device_map[uri]["uco-core:name"] == clean_id and clean_label != clean_id:
            device_map[uri]["uco-core:name"] = clean_label
        if epoch_id:
            device_map[uri]["_epochs"].add(_scrub_text(epoch_id))
        if dev_env and dev_env != "unknown":
            device_map[uri]["_envs"].add(_scrub_text(dev_env))
        return uri

    for p in phones:
        register_device(str(p.get("device_id") or ""), str(p.get("device_label") or ""))
    for e in entries:
        e_dims = _resolve_entry_provenance_dimensions(e)
        if e.get("device_id") or e.get("device_label"):
            register_device(
                str(e.get("device_id") or ""),
                str(e.get("device_label") or ""),
                str(e.get("device_epoch_id") or e.get("epoch_id") or ""),
                str(e_dims.get("device_environment") or ""),
            )
        if e.get("counterparty_device_id") or e.get("counterparty_device_label"):
            register_device(
                str(e.get("counterparty_device_id") or ""),
                str(e.get("counterparty_device_label") or ""),
            )
    for a in amendment_rows:
        a_dims = _resolve_entry_provenance_dimensions(a)
        if a.get("device_id") or a.get("device_label"):
            register_device(
                str(a.get("device_id") or ""),
                str(a.get("device_label") or ""),
                dev_env=str(a_dims.get("device_environment") or ""),
            )

    device_nodes: list[dict] = []
    for uri in sorted(device_map):
        rec = dict(device_map[uri])
        epochs = sorted(rec.pop("_epochs"))
        envs = sorted(rec.pop("_envs"))
        if epochs:
            rec["puma:epochIds"] = epochs
        if "virtual" in envs:
            rec["puma:deviceEnvironment"] = "virtual"
        elif envs:
            rec["puma:deviceEnvironment"] = envs[0]
        device_nodes.append(rec)

    # --- Packaged evidence uco-observable:File nodes ---
    file_nodes: list[dict] = []
    file_uris_by_entry: dict[str, list[str]] = {}
    for item in sorted(ev_list, key=lambda x: str(x.get("archive_path") or x.get("filename") or "")):
        if not isinstance(item, dict):
            continue
        rel_path = _safe_rel_evidence_path(item.get("archive_path"))
        safe_name = _safe_evidence_filename(item)
        digest = str(item.get("sha256") or "").strip().lower()
        size_bytes = max(0, int(item.get("bytes") or 0))
        entry_id = str(item.get("entry_id") or "").strip()
        file_tok = _safe_urn_token(rel_path or safe_name or digest, fallback="file")
        file_uri = f"urn:puma:evidence:{file_tok}"
        facets: list[dict] = [
            {
                "@type": "uco-observable:FileFacet",
                "uco-observable:fileName": safe_name,
                "uco-observable:sizeInBytes": size_bytes,
            }
        ]
        if digest and _HEX_BINARY_RE.fullmatch(digest) and len(digest) % 2 == 0:
            facets.append({
                "@type": "uco-observable:ContentDataFacet",
                "uco-observable:sizeInBytes": size_bytes,
                "uco-observable:hash": [
                    {
                        "@type": "uco-types:Hash",
                        "uco-types:hashMethod": "SHA-256",
                        "uco-types:hashValue": {
                            "@type": "xsd:hexBinary",
                            "@value": digest,
                        },
                    }
                ],
            })
        file_node: dict = {
            "@id": file_uri,
            "@type": "uco-observable:File",
            "uco-core:name": safe_name,
            "puma:evidenceKind": _scrub_text(str(item.get("kind") or "evidence")),
            "uco-core:hasFacet": facets,
        }
        if rel_path:
            file_node["puma:packagedPath"] = rel_path
        if entry_id:
            file_uris_by_entry.setdefault(entry_id, []).append(file_uri)
        file_nodes.append(file_node)

    # --- Journal Entry InvestigativeAction + prov:Activity nodes ---
    action_nodes: list[dict] = []
    sorted_entries = sorted(
        entries,
        key=lambda r: (str(r.get("started_at") or r.get("recorded_at") or ""), int(r.get("seq") or 0), str(r.get("id") or "")),
    )
    for e in sorted_entries:
        eid = str(e.get("id") or f"seq-{int(e.get('seq') or 0)}").strip()
        entry_uri = f"urn:puma:journal:{_safe_urn_token(eid, fallback='entry')}"
        dims = _resolve_entry_provenance_dimensions(e)
        ev_meta = dims["observed_evidence"]
        node: dict = {
            "@id": entry_uri,
            "@type": ["case-investigation:InvestigativeAction", "prov:Activity"],
            "uco-core:name": _format_activity_cell(e) or _scrub_text(str(e.get("entry_kind") or "journal_entry")),
            "puma:dataset": {"@id": dataset_uri},
            "puma:seq": int(e.get("seq") or 0),
            "puma:entryId": _scrub_text(eid, _skip_uuid=True),
            "puma:entryKind": _scrub_text(str(e.get("entry_kind") or "")),
            "puma:originClass": _entry_origin_class(e),
            "puma:truthDomain": _entry_truth_domain(e),
            "puma:dataDirection": _scrub_text(str(e.get("data_direction") or "local")),
            "puma:runOutcome": _scrub_text(str(e.get("run_outcome") or "")),
            "puma:practitionerOutcome": _scrub_text(
                str(e.get("effective_practitioner_outcome") or e.get("practitioner_outcome") or "unreviewed")
            ),
            "puma:contentOrigin": dims["content_origin"],
            "puma:executionMethod": dims["execution_method"],
            "puma:deviceEnvironment": dims["device_environment"],
            "puma:activityOutcome": dims["activity_outcome"],
            "puma:observedEvidenceCount": int(ev_meta.get("count") or 0),
            "puma:practitionerVerdict": dims["practitioner_verdict"],
            "puma:expectedArtifact": _entry_expected_artefact(e),
            "puma:mediaDescriptor": _entry_media_descriptor(e),
            "puma:retracted": bool(_entry_is_retracted(e)),
            "puma:retractionReason": _entry_retraction_reason(e),
            "puma:ledgerHash": _scrub_text(str(e.get("ledger_hash") or "")),
        }
        start_utc = _to_xsd_datetime(e.get("started_at") or e.get("recorded_at"))
        if start_utc:
            node["uco-action:startTime"] = {"@type": "xsd:dateTime", "@value": start_utc}
        end_utc = _to_xsd_datetime(e.get("finished_at"))
        if end_utc:
            node["uco-action:endTime"] = {"@type": "xsd:dateTime", "@value": end_utc}
        perf_uri = register_performer(dims["execution_method"], str(e.get("entry_kind") or ""))
        if perf_uri:
            node["uco-action:performer"] = {"@id": perf_uri}
        dev_key = str(e.get("device_id") or e.get("device_label") or "").strip()
        if dev_key:
            dev_uri = register_device(
                str(e.get("device_id") or ""),
                str(e.get("device_label") or ""),
                dev_env=str(dims.get("device_environment") or ""),
            )
            if dev_uri:
                node["uco-action:instrument"] = {"@id": dev_uri}
        cp_key = str(e.get("counterparty_device_id") or e.get("counterparty_device_label") or "").strip()
        if cp_key:
            cp_uri = register_device(str(e.get("counterparty_device_id") or ""), str(e.get("counterparty_device_label") or ""))
            if cp_uri:
                node["puma:counterpartyDevice"] = {"@id": cp_uri}
        app_name = _scrub_text(str(e.get("app_name") or e.get("app_id") or ""))
        if app_name:
            node["puma:appName"] = app_name
        app_pkg = _scrub_text(str(e.get("app_package") or ""))
        if app_pkg:
            node["puma:appPackage"] = app_pkg
        ep_id = _scrub_text(str(e.get("device_epoch_id") or e.get("epoch_id") or ""))
        if ep_id:
            node["puma:deviceEpochId"] = ep_id
        if isinstance(e.get("device_snapshot"), dict) and e["device_snapshot"]:
            node["puma:deviceSnapshot"] = _scrub_json_value(e["device_snapshot"])
        if isinstance(e.get("synthetic_provenance"), dict) and e["synthetic_provenance"].get("is_synthetic") is True:
            node["puma:syntheticProvenance"] = _scrub_json_value(e["synthetic_provenance"])
        exec_host = _scrub_text(str(e.get("execution_host_id") or ""))
        if exec_host:
            node["puma:executionHostId"] = exec_host
        dev_plat = _scrub_text(str(e.get("device_platform") or ""))
        if dev_plat:
            node["puma:devicePlatform"] = dev_plat
        corr_id = _scrub_text(str(e.get("correlation_id") or ""))
        if corr_id:
            node["puma:correlationId"] = corr_id
        src_ts = _scrub_text(str(e.get("source_occurred_at") or ""))
        if src_ts:
            node["puma:sourceOccurredAt"] = src_ts
        recv_ts = _scrub_text(str(e.get("controller_received_at") or ""))
        if recv_ts:
            node["puma:controllerReceivedAt"] = recv_ts
        if (seq_val := _parse_optional_int(e.get("source_monotonic_seq"))) is not None:
            node["puma:sourceMonotonicSeq"] = seq_val
        if (off_val := _parse_optional_int(e.get("clock_offset_ms"))) is not None:
            node["puma:clockOffsetMs"] = off_val
        if (unc_val := _parse_optional_int(e.get("clock_uncertainty_ms"))) is not None:
            node["puma:clockUncertaintyMs"] = unc_val
        node["puma:partialCompletion"] = _is_entry_partial(e)
        node["puma:cancelled"] = _is_entry_cancelled(e)
        app_ver = _scrub_text(str(e.get("app_version") or ""))
        if app_ver:
            node["puma:appVersion"] = app_ver
        dev_os_ver = _scrub_text(str(e.get("device_os_version") or ""))
        if dev_os_ver:
            node["puma:deviceOsVersion"] = dev_os_ver
        dev_os_src = _scrub_text(str(e.get("device_os_version_source") or ""))
        if dev_os_src:
            node["puma:deviceOsVersionSource"] = dev_os_src
        obs_app_ver = _scrub_text(str(e.get("observed_app_version") or e.get("app_version") or ""))
        if obs_app_ver:
            node["puma:observedAppVersion"] = obs_app_ver
        obs_app_src = _scrub_text(str(e.get("observed_app_version_source") or ""))
        if obs_app_src:
            node["puma:observedAppVersionSource"] = obs_app_src
        obs_at = _scrub_text(str(e.get("observed_at_utc") or ""))
        if obs_at:
            node["puma:observedAtUtc"] = obs_at
        if str(e.get("device_platform") or "").strip().lower() == "ios":
            node["puma:androidRelease"] = ""
        vd_mode = _scrub_text(str(e.get("version_decision_mode") or ""))
        if vd_mode:
            node["puma:versionDecisionMode"] = vd_mode
        obs_lbl = _scrub_text(str(e.get("observation_label") or ""))
        if obs_lbl:
            node["puma:observationLabel"] = obs_lbl
        if e.get("is_os_derived") is True:
            node["puma:isOsDerived"] = True
        rem_exc_id = _scrub_text(str(e.get("remembered_exception_id") or ""))
        if rem_exc_id:
            node["puma:rememberedExceptionId"] = rem_exc_id
        parent_srun = _scrub_text(str(e.get("parent_scenario_run_id") or ""))
        if parent_srun:
            node["puma:parentScenarioRunId"] = parent_srun
        exp_scope = _scrub_text(str(e.get("exploratory_exception_scope") or ""))
        if exp_scope:
            node["puma:exploratoryExceptionScope"] = exp_scope
        if vd_mode in {"exploratory_once", "exploratory_remembered"}:
            node["puma:exploratoryVersionDrift"] = True
            node["puma:artefactVerificationClaim"] = "none_exploratory_only"
        pl_sha = _scrub_text(str(e.get("payload_sha256") or ""))
        if pl_sha:
            node["puma:payloadSha256"] = pl_sha
        ms_sha = _entry_mission_sha256(e)
        if ms_sha:
            node["puma:missionSha256"] = ms_sha
        rt_id = _entry_runtime_identity(e)
        if rt_id:
            node["puma:runtimeIdentity"] = rt_id
        node["puma:epistemicStages"] = _entry_epistemic_stages(e)
        node["puma:automationSuccessIsArtefactProof"] = False
        manual_mode_ld = _entry_manual_mode(e)
        if manual_mode_ld:
            node["puma:manualMode"] = manual_mode_ld
            node["puma:manualModeLabel"] = _format_manual_mode_label(manual_mode_ld)
        ivf_ld = _entry_intervention_fields(e)
        if _has_intervention_data(ivf_ld):
            node["puma:interventionId"] = _scrub_text(ivf_ld["intervention_id"], _skip_uuid=True)
            node["puma:interventionKind"] = ivf_ld["intervention_kind"]
            node["puma:recoveryOfNodeId"] = _scrub_text(ivf_ld["recovery_of_node_id"], _skip_uuid=True)
            node["puma:interventionOperator"] = ivf_ld["intervention_operator"]
            node["puma:interventionNote"] = ivf_ld["intervention_note"]
            node["puma:skipReason"] = ivf_ld["skip_reason"]
            node["puma:skippedByNodeId"] = _scrub_text(ivf_ld["skipped_by_node_id"], _skip_uuid=True)
            node["puma:operatorReported"] = bool(ivf_ld["operator_reported"])
            node["puma:independentlyVerified"] = bool(ivf_ld["independently_verified"])
            node["puma:relatedEntryId"] = _scrub_text(ivf_ld["related_entry_id"], _skip_uuid=True)
            node["puma:executionPolicy"] = _scrub_text(ivf_ld["execution_policy"])
            node["puma:priorHardBlockedReason"] = ivf_ld["prior_hard_blocked_reason"]
            if ivf_ld["related_entry_id"]:
                node["prov:wasInformedBy"] = {
                    "@id": f"urn:puma:journal:{_safe_urn_token(ivf_ld['related_entry_id'], fallback='entry')}"
                }
        sess_id = _scrub_text(str(e.get("session_id") or ""))
        if sess_id:
            node["puma:sessionId"] = sess_id
        srun_id = _scrub_text(str(e.get("scenario_run_id") or e.get("run_id") or ""))
        if srun_id:
            node["puma:scenarioRunId"] = srun_id
        note = _scrub_text(_effective_note(e))
        if note:
            node["puma:note"] = note
        params = _effective_parameters(e)
        if isinstance(params, dict) and params:
            node["puma:parameters"] = _scrub_json_value(params)
        scrubbed_refs = _scrub_journal_evidence_refs(e.get("evidence_refs"))
        if scrubbed_refs:
            node["puma:evidenceRefs"] = scrubbed_refs
        linked_files = file_uris_by_entry.get(eid) or []
        if linked_files:
            node["uco-action:result"] = [{"@id": u} for u in linked_files]
        action_nodes.append(node)

    # --- Amendment nodes ---
    amendment_nodes: list[dict] = []
    sorted_amendments = sorted(
        amendment_rows,
        key=lambda r: (int(r.get("seq") or 0), str(r.get("recorded_at") or ""), str(r.get("id") or "")),
    )
    for a in sorted_amendments:
        am_id = str(a.get("id") or f"am-{int(a.get('seq') or 0)}").strip()
        amends_id = str(a.get("amends_entry_id") or "").strip()
        a_dims = _resolve_entry_provenance_dimensions(a)
        a_ev = a_dims["observed_evidence"]
        am_node: dict = {
            "@id": f"urn:puma:journal:{_safe_urn_token(am_id, fallback='amendment')}",
            "@type": ["case-investigation:InvestigativeAction", "prov:Activity"],
            "uco-core:name": _scrub_text(f"Amendment: {a.get('amendment_reason') or am_id}"),
            "puma:dataset": {"@id": dataset_uri},
            "puma:seq": int(a.get("seq") or 0),
            "puma:entryId": _scrub_text(am_id),
            "puma:entryKind": "amendment",
            "puma:originClass": _entry_origin_class(a),
            "puma:truthDomain": _entry_truth_domain(a),
            "puma:contentOrigin": a_dims["content_origin"],
            "puma:executionMethod": a_dims["execution_method"],
            "puma:deviceEnvironment": a_dims["device_environment"],
            "puma:activityOutcome": a_dims["activity_outcome"],
            "puma:observedEvidenceCount": int(a_ev.get("count") or 0),
            "puma:practitionerVerdict": a_dims["practitioner_verdict"],
            "puma:amendmentReason": _scrub_text(str(a.get("amendment_reason") or "")),
            "puma:practitionerOutcome": _scrub_text(str(a.get("practitioner_outcome") or "unreviewed")),
            "puma:retracted": bool(_entry_is_retracted(a)),
            "puma:retractionReason": _entry_retraction_reason(a),
            "puma:ledgerHash": _scrub_text(str(a.get("ledger_hash") or "")),
            "puma:epistemicStages": _entry_epistemic_stages(a),
            "puma:automationSuccessIsArtefactProof": False,
        }
        if amends_id:
            am_node["prov:wasRevisionOf"] = {"@id": f"urn:puma:journal:{_safe_urn_token(amends_id, fallback='entry')}"}
        rec_utc = _to_xsd_datetime(a.get("recorded_at"))
        if rec_utc:
            am_node["uco-action:startTime"] = {"@type": "xsd:dateTime", "@value": rec_utc}
        am_perf_uri = register_performer(a_dims["execution_method"], "amendment")
        if am_perf_uri:
            am_node["uco-action:performer"] = {"@id": am_perf_uri}
        dev_key = str(a.get("device_id") or a.get("device_label") or "").strip()
        if dev_key:
            dev_uri = register_device(
                str(a.get("device_id") or ""),
                str(a.get("device_label") or ""),
                dev_env=str(a_dims.get("device_environment") or ""),
            )
            if dev_uri:
                am_node["uco-action:instrument"] = {"@id": dev_uri}
        note = _scrub_text(str(a.get("practitioner_note") or ""))
        if note:
            am_node["puma:note"] = note
        amendment_nodes.append(am_node)

    observer_nodes: list[dict] = []
    env_obs_ld = ctx.get("environmental_observations")
    if isinstance(env_obs_ld, dict):
        for ob in env_obs_ld.get("observations") or []:
            oid = str(ob.get("id") or f"seq-{int(ob.get('seq') or 0)}").strip()
            obs_node: dict = {
                "@id": f"urn:puma:observer:obs:{_safe_urn_token(oid, fallback='obs')}",
                "@type": ["prov:Entity", "puma:EnvironmentalObservation"],
                "uco-core:name": _scrub_text(str(ob.get("description") or ob.get("category") or oid)),
                "puma:dataset": {"@id": dataset_uri},
                "puma:observationId": _scrub_text(oid),
                "puma:rootObservationId": _scrub_text(str(ob.get("root_observation_id") or oid)),
                "puma:revision": int(ob.get("revision_n") or 1),
                "puma:truthDomain": "observed",
                "puma:isUnsolicited": True,
                "puma:category": _scrub_text(str(ob.get("category") or "other")),
                "puma:eventSource": _scrub_text(str(ob.get("event_source") or "unknown")),
                "puma:recorderType": _scrub_text(str(ob.get("recorder_type") or "practitioner")),
                "puma:reviewState": _scrub_text(str(ob.get("review_state") or "unreviewed")),
                "puma:deviceId": _scrub_text(str(ob.get("device_id") or "")),
                "puma:deviceEpochId": _scrub_text(str(ob.get("device_epoch_id") or "")),
                "puma:scenarioRunId": _scrub_text(str(ob.get("scenario_run_id") or "")),
                "puma:retracted": bool(ob.get("retracted")),
                "puma:epistemicStages": {
                    "intended": False,
                    "dispatched": False,
                    "observed": True,
                    "unsolicited": True,
                },
                "puma:ledgerHash": _scrub_text(str(ob.get("ledger_hash") or "")),
            }
            if ob.get("observed_at_utc"):
                obs_node["puma:observedAtUtc"] = _scrub_text(str(ob["observed_at_utc"]))
            if ob.get("observed_tz_offset"):
                obs_node["puma:observedTzOffset"] = _scrub_text(str(ob["observed_tz_offset"]))
            if ob.get("occurred_start_utc"):
                obs_node["puma:occurredStartUtc"] = _scrub_text(str(ob["occurred_start_utc"]))
            if ob.get("occurred_end_utc"):
                obs_node["puma:occurredEndUtc"] = _scrub_text(str(ob["occurred_end_utc"]))
            if ob.get("occurred_tz_offset"):
                obs_node["puma:occurredTzOffset"] = _scrub_text(str(ob["occurred_tz_offset"]))
            if ob.get("time_basis"):
                obs_node["puma:timeBasis"] = _scrub_text(str(ob["time_basis"]))
            observer_nodes.append(obs_node)

        for rv in env_obs_ld.get("reviews") or []:
            rid = str(rv.get("id") or f"seq-{int(rv.get('seq') or 0)}").strip()
            tgt_kind = str(rv.get("target_kind") or "")
            tgt_id = str(rv.get("target_id") or "")
            rev_node: dict = {
                "@id": f"urn:puma:observer:rev:{_safe_urn_token(rid, fallback='rev')}",
                "@type": ["prov:Activity", "puma:ObserverReview"],
                "uco-core:name": _scrub_text(f"Observer review: {rv.get('disposition') or rid}"),
                "puma:dataset": {"@id": dataset_uri},
                "puma:reviewId": _scrub_text(rid),
                "puma:targetKind": _scrub_text(tgt_kind),
                "puma:targetId": _scrub_text(tgt_id),
                "puma:disposition": _scrub_text(str(rv.get("disposition") or "")),
                "puma:reviewer": _scrub_text(str(rv.get("reviewer") or "practitioner")),
                "puma:rationale": _scrub_text(str(rv.get("rationale") or "")),
                "puma:ledgerHash": _scrub_text(str(rv.get("ledger_hash") or "")),
            }
            if tgt_kind == "observation" and tgt_id:
                rev_node["prov:used"] = {"@id": f"urn:puma:observer:obs:{_safe_urn_token(tgt_id, fallback='obs')}"}
            if rv.get("reviewed_at_utc"):
                rev_node["puma:reviewedAtUtc"] = _scrub_text(str(rv["reviewed_at_utc"]))
            observer_nodes.append(rev_node)

    agent_nodes = [agent_map[uri] for uri in sorted(agent_map)]
    payload = {
        "@context": {
            "case-investigation": "https://ontology.caseontology.org/case/investigation/",
            "uco-core": "https://ontology.unifiedcyberontology.org/uco/core/",
            "uco-action": "https://ontology.unifiedcyberontology.org/uco/action/",
            "uco-observable": "https://ontology.unifiedcyberontology.org/uco/observable/",
            "uco-types": "https://ontology.unifiedcyberontology.org/uco/types/",
            "prov": "http://www.w3.org/ns/prov#",
            "dcat": "http://www.w3.org/ns/dcat#",
            "xsd": "http://www.w3.org/2001/XMLSchema#",
            "puma": "https://puma.local/ontology/gtd#",
        },
        "puma:conformanceNote": (
            "Informative vocabulary mapping aligned with CASE/UCO 1.4.0, PROV, and DCAT concepts. "
            "Formal SHACL schema validation and automatic UK FSR Code v2 or ISO/IEC 17025 compliance are not claimed."
        ),
        "puma:validationRecordNote": _VALIDATION_RECORD_NOTE,
        "@graph": [
            dataset_node,
            *agent_nodes,
            *device_nodes,
            *action_nodes,
            *amendment_nodes,
            *file_nodes,
            *observer_nodes,
        ],
    }
    return json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8")


def export_journal_bundle(
    *,
    scope: str,
    formats: list[str],
    tz_name: str = "Europe/London",
    device_id: str = "",
    device_ids: list[str] | None = None,
    scenario_run_id: str = "",
    scenario_run_ids: list[str] | None = None,
    session_id: str = "",
    entry_ids: list[str] | None = None,
    from_iso: str = "",
    to_iso: str = "",
    search: str = "",
    where_clause: str = "",
    record_scope: str = "effective_only",
    outcome: str = "",
    outcomes: list[str] | None = None,
    entry_kind: str = "",
    origin_class: str = "",
    has_screenshot: bool = False,
    include_system_audit: bool = True,
    include_retracted: bool = True,
    include_archived_epochs: bool = True,
    app_id: str = "",
    app_ids: list[str] | None = None,
    triage: str = "",
    evidence_mode: str = "",
    col_filters: dict | None = None,
    active_filters: dict | None = None,
    sort_mode: str = "physical",
) -> tuple[str, str, bytes]:
    """Export the Run Journal for one of 7 scopes in a single format or SHA-256 ZIP package."""
    if not isinstance(formats, list) or not formats:
        raise ValueError("Select at least one export format.")
    deduped: list[str] = []
    for raw in formats:
        if not isinstance(raw, str) or raw.strip().lower() not in _EXPORT_FORMAT_KEYS:
            raise ValueError(f"Unsupported export format: {raw!r}")
        key = raw.strip().lower()
        if key not in deduped:
            deduped.append(key)

    ctx = _collect_journal_export_context(
        scope=scope,
        tz_name=tz_name,
        device_id=device_id,
        device_ids=device_ids,
        scenario_run_id=scenario_run_id,
        scenario_run_ids=scenario_run_ids,
        session_id=session_id,
        entry_ids=entry_ids,
        from_iso=from_iso,
        to_iso=to_iso,
        search=search,
        where_clause=where_clause,
        record_scope=record_scope,
        outcome=outcome,
        outcomes=outcomes,
        entry_kind=entry_kind,
        origin_class=origin_class,
        has_screenshot=has_screenshot,
        include_system_audit=include_system_audit,
        include_retracted=include_retracted,
        include_archived_epochs=include_archived_epochs,
        app_id=app_id,
        app_ids=app_ids,
        triage=triage,
        evidence_mode=evidence_mode,
        col_filters=col_filters,
        active_filters=active_filters,
        sort_mode=sort_mode,
    )

    if len(deduped) == 1 and deduped[0] != "package":
        fmt = deduped[0]
        if fmt == "xlsx":
            return (
                f"{ctx['stem']}.xlsx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                _journal_xlsx_bytes_from_ctx(ctx),
            )
        if fmt == "csv":
            return f"{ctx['stem']}.csv", "text/csv; charset=utf-8", _journal_csv_bytes_from_ctx(ctx)
        if fmt == "jsonl":
            return f"{ctx['stem']}.jsonl", "application/x-ndjson; charset=utf-8", _journal_jsonl_bytes_from_ctx(ctx)
        if fmt == "html_dossier":
            return (
                f"{ctx['stem']}-gtd-dossier.html",
                "text/html; charset=utf-8",
                _render_journal_gtd_dossier_html(ctx, []),
            )
        if fmt == "jsonld":
            return (
                f"{ctx['stem']}-gtd-provenance.jsonld",
                "application/ld+json; charset=utf-8",
                _journal_case_uco_jsonld_bytes_from_ctx(ctx, []),
            )
        manifest_bytes = json.dumps(
            _journal_manifest_dict_from_ctx(ctx), indent=2, ensure_ascii=False, allow_nan=False, default=str
        ).encode("utf-8")
        return f"{ctx['stem']}-manifest.json", "application/json; charset=utf-8", manifest_bytes

    has_pkg = "package" in deduped
    only_pkg = has_pkg and len(deduped) == 1
    include_xlsx = only_pkg or ("xlsx" in deduped)
    include_csv = only_pkg or ("csv" in deduped)
    include_jsonl = only_pkg or ("jsonl" in deduped)
    include_manifest = only_pkg or ("manifest" in deduped)
    include_html_dossier = only_pkg or ("html_dossier" in deduped)
    include_jsonld = only_pkg or ("jsonld" in deduped)

    # Write ZIP directly to temp file, streaming each member one at a time so peak RAM stays bounded
    # and failed/cancelled exports never emit a partial archive.
    fd, tmp_zip_name = tempfile.mkstemp(prefix="puma-pkg-", suffix=".zip")
    os.close(fd)
    tmp_zip_path = Path(tmp_zip_name)
    used_arc_names: set[str] = set()
    sha_entries: list[tuple[str, str]] = []
    evidence_items: list[dict] = []
    try:
        with zipfile.ZipFile(tmp_zip_path, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
            def _stream_bytes(arc_name: str, payload: bytes) -> None:
                clean_arc = arc_name.replace("\\", "/").lstrip("/")
                if ".." in clean_arc.split("/") or ":" in clean_arc:
                    raise ValueError(f"Unsafe archive path rejected: {arc_name}")
                if clean_arc in used_arc_names:
                    return
                used_arc_names.add(clean_arc)
                zf.writestr(clean_arc, payload)
                sha_entries.append((clean_arc, hashlib.sha256(payload).hexdigest().lower()))

            def _stream_writer(arc_name: str, write_fn) -> None:
                clean_arc = arc_name.replace("\\", "/").lstrip("/")
                if ".." in clean_arc.split("/") or ":" in clean_arc:
                    raise ValueError(f"Unsafe archive path rejected: {arc_name}")
                if clean_arc in used_arc_names:
                    return
                used_arc_names.add(clean_arc)
                h = hashlib.sha256()

                class _HashWrap:
                    def __init__(self, inner) -> None:
                        self._inner = inner

                    def write(self, data: bytes) -> int:
                        if data:
                            h.update(data)
                            return self._inner.write(data)
                        return 0

                with zf.open(clean_arc, "w", force_zip64=True) as member_fh:
                    write_fn(_HashWrap(member_fh))
                sha_entries.append((clean_arc, h.hexdigest().lower()))

            explicit_sruns = list(ctx.get("explicit_scenario_run_ids") or [])
            entry_sruns = list(dict.fromkeys(
                str(e.get("scenario_run_id") or "").strip()
                for e in ctx["entries"]
                if str(e.get("scenario_run_id") or "").strip()
            ))
            target_run_ids = explicit_sruns if explicit_sruns else entry_sruns
            single_run_parity = bool(has_pkg and len(explicit_sruns) == 1)

            if has_pkg:
                skipped_evidence: list[dict] = []
                ev_files, evidence_items = _collect_journal_evidence_files(
                    ctx["entries"], skipped_out=skipped_evidence
                )
                journal_notes_bytes = _journal_evidence_integrity_notes_bytes(skipped_evidence)
                if single_run_parity:
                    try:
                        run_ctx = _collect_scenario_run_export_context(explicit_sruns[0])
                        for r_name, r_bytes in _package_entries_from_ctx(
                            run_ctx,
                            include_html_dossier=False,
                            include_jsonld=False,
                            tz_name=ctx["tz_name"],
                        ):
                            if r_name == "interventions.csv" and include_csv:
                                continue
                            if r_name == "INTEGRITY_NOTES.txt" and journal_notes_bytes is not None:
                                r_bytes = r_bytes + b"\n" + journal_notes_bytes
                                journal_notes_bytes = None
                            _stream_bytes(r_name, r_bytes)
                    except (LookupError, ValueError, KeyError, OSError):
                        single_run_parity = False
                for ev_name, ev_bytes in ev_files:
                    _stream_bytes(ev_name, ev_bytes)
                del ev_files
                if journal_notes_bytes is not None:
                    _stream_bytes("INTEGRITY_NOTES.txt", journal_notes_bytes)
                if not single_run_parity and target_run_ids:
                    for rid in target_run_ids:
                        try:
                            run_ctx = _collect_scenario_run_export_context(rid)
                        except (LookupError, ValueError, KeyError, OSError):
                            continue
                        prefix = f"runs/{_safe_archive_component(rid, fallback='run')}/"
                        if run_ctx.get("rev_snapshot") is not None:
                            _stream_bytes(
                                f"{prefix}scenario-revision.json",
                                json.dumps(run_ctx["rev_snapshot"], indent=2, ensure_ascii=False).encode("utf-8"),
                            )
                        host_attempts = _host_attempt_receipts(run_ctx["srun"])
                        if host_attempts:
                            ha_lines = [
                                json.dumps({"schema_version": "puma-canvas-host-attempt-v1", **rec}, ensure_ascii=False, allow_nan=False) + "\n"
                                for rec in host_attempts
                            ]
                            _stream_bytes(f"{prefix}host-attempts.jsonl", "".join(ha_lines).encode("utf-8"))
                        phone_obs = _phone_observation_rows(run_ctx["srun"])
                        if phone_obs:
                            po_lines = [
                                json.dumps({"schema_version": "canvas.phone-observation/1", **rec}, ensure_ascii=False, allow_nan=False) + "\n"
                                for rec in phone_obs
                            ]
                            _stream_bytes(f"{prefix}phone-observations.jsonl", "".join(po_lines).encode("utf-8"))
                        notes = _integrity_notes_bytes(run_ctx)
                        if notes is not None:
                            _stream_bytes(f"{prefix}INTEGRITY_NOTES.txt", notes)

            scrubbed_entries_cache: list[dict] | None = [] if (include_jsonl and include_manifest) else None
            if include_csv:
                def _write_csv(out) -> None:
                    out.write(_journal_csv_bytes_from_ctx(ctx))
                _stream_writer("journal.csv", _write_csv)
                j_int_csv = _journal_interventions_csv_bytes_from_ctx(ctx)
                if j_int_csv is not None:
                    _stream_bytes("interventions.csv", j_int_csv)
            if include_jsonl:
                def _write_jsonl(out) -> None:
                    tz_val = ctx["tz_name"]
                    for entry in ctx["entries"]:
                        scrubbed = _scrub_journal_entry(entry)
                        if scrubbed_entries_cache is not None:
                            scrubbed_entries_cache.append(scrubbed)
                        rec = {
                            "schema_version": "puma-canvas-journal-record-v1",
                            "display_timezone": tz_val,
                            **scrubbed,
                        }
                        out.write((json.dumps(rec, ensure_ascii=False, allow_nan=False, default=str) + "\n").encode("utf-8"))
                _stream_writer("journal.jsonl", _write_jsonl)
            if include_xlsx:
                _stream_bytes("journal.xlsx", _journal_xlsx_bytes_from_ctx(ctx))
            if include_manifest:
                man_arc = "journal-manifest.json" if single_run_parity else "manifest.json"

                def _write_manifest(out) -> None:
                    counts = _compute_journal_manifest_counts(ctx["entries"], ctx["amendment_rows"])
                    man = _journal_manifest_dict_from_ctx(
                        {**ctx, "entries": [], "amendment_rows": []},
                        packaged_evidence=evidence_items if has_pkg else None,
                        counts_override=counts,
                    )
                    man["intervention_count"] = sum(
                        1 for e in ctx["entries"] if _has_intervention_data(_entry_intervention_fields(e))
                    )
                    ctx_pol = _resolve_ctx_execution_policy(ctx)
                    if ctx_pol:
                        man["execution_policy"] = ctx_pol
                    head_items = []
                    for k, v in man.items():
                        if k in ("entries", "amendments"):
                            continue
                        head_items.append(f'  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False, allow_nan=False, default=str)}')
                    out.write(("{\n" + ",\n".join(head_items) + ',\n  "entries": [\n').encode("utf-8"))
                    first = True
                    iter_entries = scrubbed_entries_cache if scrubbed_entries_cache is not None else (_scrub_journal_entry(e) for e in ctx["entries"])
                    for scrubbed in iter_entries:
                        prefix = "" if first else ",\n"
                        first = False
                        out.write((prefix + "    " + json.dumps(scrubbed, ensure_ascii=False, allow_nan=False, default=str)).encode("utf-8"))
                    out.write(b'\n  ],\n  "amendments": [\n')
                    first = True
                    for am in ctx["amendment_rows"]:
                        prefix = "" if first else ",\n"
                        first = False
                        out.write((prefix + "    " + json.dumps(_scrub_journal_entry(am), ensure_ascii=False, allow_nan=False, default=str)).encode("utf-8"))
                    out.write(b"\n  ]\n}\n")

                _stream_writer(man_arc, _write_manifest)
            if include_html_dossier:
                _stream_bytes("gtd-dossier.html", _render_journal_gtd_dossier_html(ctx, evidence_items))
            if include_jsonld:
                _stream_bytes("gtd-provenance.jsonld", _journal_case_uco_jsonld_bytes_from_ctx(ctx, evidence_items))
            if has_pkg:
                pp_bytes = json.dumps(
                    _scrub_json_value(ctx.get("phone_profiles") or []),
                    indent=2,
                    ensure_ascii=False,
                    allow_nan=False,
                    default=str,
                ).encode("utf-8")
                _stream_bytes("phone-profiles.json", pp_bytes)
            if has_pkg and not single_run_parity:
                included_names = sorted(used_arc_names | {"OPEN-FIRST.html"})
                _stream_bytes("OPEN-FIRST.html", _render_journal_open_first_html(ctx, included_names, evidence_items))
            sha_lines = [f"{digest}  {name}" for name, digest in sorted(sha_entries, key=lambda p: p[0])]
            zf.writestr("SHA256SUMS.txt", ("\n".join(sha_lines) + ("\n" if sha_lines else "")).encode("utf-8"))

        suffix = "package" if only_pkg else "export-bundle"
        return f"{ctx['stem']}-{suffix}.zip", "application/zip", tmp_zip_path.read_bytes()
    finally:
        try:
            tmp_zip_path.unlink(missing_ok=True)
        except OSError:
            pass


def _observer_row_in_range(row: dict, from_utc: str, to_utc: str, ts_keys: tuple[str, ...]) -> bool:
    if not (from_utc or to_utc):
        return True
    ts_val = ""
    for k in ts_keys:
        cand = str(row.get(k) or "").strip()
        if cand:
            ts_val = cand
            break
    if not ts_val:
        return True
    if from_utc and ts_val < from_utc:
        return False
    if to_utc and ts_val > to_utc:
        return False
    return True


def _load_observer_export_data(
    *,
    scope_key: str = "all_phones",
    device_ids: list[str] | None = None,
    scenario_run_ids: list[str] | None = None,
    epoch_id: str = "",
    from_utc: str = "",
    to_utc: str = "",
) -> dict | None:
    """Load scoped observer observations/checkpoints/reviews without breaking empty or legacy DBs."""
    try:
        from puma_canvas import observer_store

        dev_set = {str(d).strip() for d in (device_ids or []) if str(d).strip()}
        srun_set = {str(s).strip() for s in (scenario_run_ids or []) if str(s).strip()}
        ep = str(epoch_id or "").strip() or None

        all_obs = observer_store.list_observations(
            epoch_id=ep, include_history=True, include_retracted=True
        )
        all_chk = observer_store.list_checkpoints(epoch_id=ep, limit=0)
        all_rev = observer_store.list_reviews(epoch_id=ep)
    except Exception:
        _LOG.warning("Failed to load observer export data for scope %r.", scope_key, exc_info=True)
        return None

    def _matches_scope(row: dict) -> bool:
        if scope_key in ("all_phones", "all"):
            return True
        r_dev = str(row.get("device_id") or "").strip()
        r_srun = str(row.get("scenario_run_id") or "").strip()
        if scope_key == "phone":
            return bool(dev_set and r_dev in dev_set)
        if not dev_set and not srun_set:
            return False
        if srun_set and r_srun in srun_set:
            return True
        # Include runless between-run observations for participating devices.
        if dev_set and r_dev in dev_set and r_srun == "":
            return True
        return False

    obs_out = [
        r for r in all_obs
        if _matches_scope(r)
        and _observer_row_in_range(r, from_utc, to_utc, ("occurred_start_utc", "observed_at_utc", "recorded_at_utc"))
    ]
    chk_out = [
        r for r in all_chk
        if _matches_scope(r)
        and _observer_row_in_range(r, from_utc, to_utc, ("observed_at_utc", "recorded_at_utc"))
    ]
    rev_out = [
        r for r in all_rev
        if _matches_scope(r)
        and _observer_row_in_range(r, from_utc, to_utc, ("reviewed_at_utc",))
    ]
    if not obs_out and not chk_out and not rev_out:
        return None
    return {
        "schema_version": "canvas.observer/1",
        "observation_count": len(obs_out),
        "checkpoint_count": len(chk_out),
        "review_count": len(rev_out),
        "note": (
            "Unsolicited environmental observations, version checkpoints, and observer reviews "
            "are recorded separately and excluded from journal entry counts and summaries."
        ),
        "observations": obs_out,
        "checkpoints": chk_out,
        "reviews": rev_out,
    }


def _render_observer_html_section(
    env_obs: dict | None,
    *,
    tz_name: str,
    heading: str = "Environmental Observations (Unsolicited)",
    section_class: str = "",
) -> str:
    if not isinstance(env_obs, dict):
        return ""
    obs_list = list(env_obs.get("observations") or [])
    chk_list = list(env_obs.get("checkpoints") or [])
    rev_list = list(env_obs.get("reviews") or [])
    if not obs_list and not chk_list and not rev_list:
        return ""
    esc = lambda v: html.escape(str(v), quote=True)

    def fmt_ts(val: object) -> str:
        return esc(_format_csv_timestamp(val, tz_name) or "-")

    cls_attr = f' class="{esc(section_class)}"' if section_class else ""
    parts = [
        f'  <section id="environmental-observations"{cls_attr}>',
        f"    <h2>{esc(heading)}</h2>",
        '    <p class="meta-sub">Unsolicited environmental observations and version checkpoints are kept strictly separate from automated and manual journal entry counts.</p>',
    ]
    if obs_list:
        rows_html = "".join(
            "<tr>"
            f"<td>{int(o.get('seq') or 0)}</td>"
            f"<td><code>{esc(str(o.get('id') or ''))}</code></td>"
            f"<td>r{int(o.get('revision_n') or 1)}{' (RETRACTED)' if o.get('retracted') else ''}</td>"
            f"<td>{esc(str(o.get('category') or ''))}</td>"
            f"<td>{esc(str(o.get('event_source') or ''))}</td>"
            f"<td>{esc(str(o.get('device_id') or ''))}</td>"
            f"<td>{esc(str(o.get('scenario_run_id') or 'between-run'))}</td>"
            f"<td>{fmt_ts(o.get('observed_at_utc') or o.get('occurred_start_utc'))}"
            f"{(' (' + esc(str(o.get('observed_tz_offset') or o.get('occurred_tz_offset'))) + ')') if (o.get('observed_tz_offset') or o.get('occurred_tz_offset')) else ''}</td>"
            f"<td>{esc(_scrub_text(str(o.get('description') or '')))}</td>"
            "</tr>"
            for o in obs_list
        )
        parts.append(
            f"    <h3>Unsolicited Observations ({len(obs_list)})</h3>"
            "    <table><thead><tr><th>Seq</th><th>ID</th><th>Rev</th><th>Category</th>"
            "<th>Source</th><th>Device</th><th>Run Context</th><th>Observed</th><th>Description</th></tr></thead>"
            f"<tbody>{rows_html}</tbody></table>"
        )
    if chk_list:
        chk_html = "".join(
            "<tr>"
            f"<td><code>{esc(str(c.get('id') or ''))}</code></td>"
            f"<td>{esc(str(c.get('checkpoint_kind') or ''))}</td>"
            f"<td>{esc(str(c.get('device_id') or ''))}</td>"
            f"<td>{esc(str(c.get('target_kind') or ''))}: {esc(str(c.get('target_identifier') or 'os'))}</td>"
            f"<td>{esc(str(c.get('field') or ''))}</td>"
            f"<td>{esc(_scrub_text(str(c.get('value') or '—')))}</td>"
            f"<td>{esc(str(c.get('status') or ''))}</td>"
            f"<td>{fmt_ts(c.get('observed_at_utc'))}</td>"
            "</tr>"
            for c in chk_list
        )
        parts.append(
            f"    <h3>Version Checkpoints ({len(chk_list)})</h3>"
            "    <table><thead><tr><th>ID</th><th>Kind</th><th>Device</th><th>Target</th>"
            "<th>Field</th><th>Value</th><th>Status</th><th>Observed</th></tr></thead>"
            f"<tbody>{chk_html}</tbody></table>"
        )
    if rev_list:
        rev_html = "".join(
            "<tr>"
            f"<td><code>{esc(str(r.get('id') or ''))}</code></td>"
            f"<td>{esc(str(r.get('target_kind') or ''))}: <code>{esc(str(r.get('target_id') or ''))}</code></td>"
            f"<td>{esc(str(r.get('disposition') or ''))}</td>"
            f"<td>{esc(str(r.get('reviewer') or 'practitioner'))}</td>"
            f"<td>{fmt_ts(r.get('reviewed_at_utc'))}</td>"
            f"<td>{esc(_scrub_text(str(r.get('rationale') or '')))}</td>"
            "</tr>"
            for r in rev_list
        )
        parts.append(
            f"    <h3>Observer Reviews ({len(rev_list)})</h3>"
            "    <table><thead><tr><th>ID</th><th>Target</th><th>Disposition</th>"
            "<th>Reviewer</th><th>Reviewed</th><th>Rationale</th></tr></thead>"
            f"<tbody>{rev_html}</tbody></table>"
        )
    parts.append("  </section>")
    return "\n".join(parts)


def _observer_fallback_analysis(checkpoints: list[dict]) -> dict:
    status_counts: dict[str, int] = {}
    grouped: dict[tuple[str, str, str, str, str], list[dict]] = {}
    for ck in checkpoints:
        st = str(ck.get("status") or "unavailable")
        status_counts[st] = status_counts.get(st, 0) + 1
        key = (
            str(ck.get("device_id") or ""),
            str(ck.get("device_epoch_id") or ""),
            str(ck.get("target_kind") or "os"),
            str(ck.get("target_identifier") or ""),
            str(ck.get("field") or ""),
        )
        grouped.setdefault(key, []).append(ck)

    transitions: list[dict] = []
    groups_summary: list[dict] = []
    for (dev_id, ep_id, t_kind, t_id, fld), rows in sorted(grouped.items()):
        ordered = sorted(rows, key=lambda r: (str(r.get("observed_at_utc") or ""), int(r.get("seq") or 0)))
        observed = [r for r in ordered if r.get("status") == "observed" and str(r.get("value") or "") != ""]
        prev = None
        for cur in observed:
            if prev is not None and str(cur.get("value")) != str(prev.get("value")):
                transitions.append({
                    "device_id": dev_id,
                    "device_epoch_id": ep_id,
                    "target_kind": t_kind,
                    "target_identifier": t_id,
                    "field": fld,
                    "previous_value": _scrub_text(str(prev.get("value") or "")),
                    "current_value": _scrub_text(str(cur.get("value") or "")),
                    "previous_checkpoint_id": str(prev.get("id") or ""),
                    "current_checkpoint_id": str(cur.get("id") or ""),
                    "previous_observed_at_utc": str(prev.get("observed_at_utc") or ""),
                    "current_observed_at_utc": str(cur.get("observed_at_utc") or ""),
                })
            prev = cur
        groups_summary.append({
            "device_id": dev_id,
            "device_epoch_id": ep_id,
            "target_kind": t_kind,
            "target_identifier": t_id,
            "field": fld,
            "checkpoint_count": len(ordered),
            "observed_count": len(observed),
        })
    return {
        "schema_version": "canvas.observer/1",
        "analyser": "builtin_fallback",
        "checkpoint_count": len(checkpoints),
        "status_counts": status_counts,
        "transition_count": len(transitions),
        "transitions": transitions,
        "groups": groups_summary,
    }


def export_observer_companion_package(
    *,
    device_id: str = "",
    device_ids: list[str] | None = None,
    scenario_run_id: str = "",
    scenario_run_ids: list[str] | None = None,
    epoch_id: str = "",
    tz_name: str = "Europe/London",
    stem: str = "observer",
) -> tuple[str, str, bytes]:
    """Build a deterministic SHA-256 companion ZIP of observer records and checkpoint analysis."""
    import journal_store
    from puma_canvas import observer_store

    canonical_tz = canvas_tz.normalize_timezone(tz_name, default="Europe/London")
    clean_devs = list(dict.fromkeys([*([str(device_id).strip()] if str(device_id or "").strip() else []), *_clean_id_list(device_ids, "device_ids")]))
    clean_sruns = list(dict.fromkeys([*([str(scenario_run_id).strip()] if str(scenario_run_id or "").strip() else []), *_clean_id_list(scenario_run_ids, "scenario_run_ids")]))
    ep = str(epoch_id or "").strip() or None

    all_obs = observer_store.list_observations(epoch_id=ep, include_history=True, include_retracted=True)
    all_chk = observer_store.list_checkpoints(epoch_id=ep, limit=0)
    all_rev = observer_store.list_reviews(epoch_id=ep)

    # Restrict runless (between-run) rows to devices participating in the requested scenario runs.
    allowed_devs = set(clean_devs)
    if clean_sruns and not allowed_devs:
        for row in (*all_obs, *all_chk, *all_rev):
            if str(row.get("scenario_run_id") or "").strip() in clean_sruns:
                r_dev = str(row.get("device_id") or "").strip()
                if r_dev:
                    allowed_devs.add(r_dev)
        try:
            for srid in clean_sruns:
                j_res = journal_store.list_entries(scenario_run_id=srid, limit=5000)
                for je in (j_res.get("entries") or []):
                    jd = str(je.get("device_id") or "").strip()
                    if jd:
                        allowed_devs.add(jd)
        except Exception:
            _LOG.warning("Failed to list journal entries for scenario runs during observer export.", exc_info=True)

    def _keep(row: dict) -> bool:
        r_dev = str(row.get("device_id") or "").strip()
        r_srun = str(row.get("scenario_run_id") or "").strip()
        if allowed_devs and r_dev not in allowed_devs:
            return False
        if clean_sruns:
            if r_srun in clean_sruns:
                return True
            if r_srun == "" and r_dev in allowed_devs:
                return True
            return False
        return True

    obs_rows = [_scrub_json_value(r) for r in all_obs if _keep(r)]
    chk_rows = [_scrub_json_value(r) for r in all_chk if _keep(r)]
    rev_rows = [_scrub_json_value(r) for r in all_rev if _keep(r)]

    def _load_journal_entries_for_device(did: str) -> list[dict]:
        try:
            return list((journal_store.list_entries(device_id=did, limit=5000) or {}).get("entries") or [])
        except Exception:
            _LOG.warning("Failed to list journal entries for device %r during observer export.", did, exc_info=True)
            return []

    analysis: dict
    try:
        from puma_canvas import observer_collector

        analyse_fn = getattr(observer_collector, "analyse_device_checkpoints", None)
        if callable(analyse_fn):
            target_devs = clean_devs or sorted({
                str(r.get("device_id") or "").strip()
                for r in chk_rows
                if str(r.get("device_id") or "").strip()
            })
            # Load journal entries BEFORE opening wb.transaction() to avoid nested BEGIN IMMEDIATE locks.
            journal_entries_by_dev = {did: _load_journal_entries_for_device(did) for did in target_devs}
            with wb.transaction() as db:
                if len(target_devs) == 1:
                    did0 = target_devs[0]
                    raw_analysis = analyse_fn(db, did0, epoch_id=ep, journal_entries=journal_entries_by_dev.get(did0, []))
                    analysis = (
                        _scrub_json_value(raw_analysis)
                        if isinstance(raw_analysis, dict)
                        else _observer_fallback_analysis(chk_rows)
                    )
                else:
                    per_device = {
                        did: _scrub_json_value(
                            analyse_fn(db, did, epoch_id=ep, journal_entries=journal_entries_by_dev.get(did, []))
                        )
                        for did in target_devs
                    }
                    analysis = {
                        "schema_version": "canvas.observer/1",
                        "analyser": "observer_collector.analyse_device_checkpoints",
                        "stability_proven": False,
                        "observation_basis": "discrete_point_readings_only",
                        "devices": per_device,
                        "differences": [d for a in per_device.values() for d in (a.get("differences") or [])],
                        "coverage_warnings": [w for a in per_device.values() for w in (a.get("coverage_warnings") or [])],
                        "gaps": [g for a in per_device.values() for g in (a.get("gaps") or [])],
                        "potentially_affected_actions": [
                            p for a in per_device.values() for p in (a.get("potentially_affected_actions") or [])
                        ],
                    }
        else:
            analysis = _observer_fallback_analysis(chk_rows)
    except ImportError:
        analysis = _observer_fallback_analysis(chk_rows)

    ledger_check = observer_store.verify_observer_ledger()
    safe_stem = _safe_archive_component(stem or "observer", fallback="observer", max_len=64)
    generated_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")

    def _jsonl_bytes(rows: list[dict]) -> bytes:
        return "".join(
            json.dumps(row, ensure_ascii=False, allow_nan=False, sort_keys=True, default=str) + "\n"
            for row in rows
        ).encode("utf-8")

    manifest = {
        "schema_version": "canvas.observer/1",
        "package_kind": "observer_companion",
        "export_build": wb.CANVAS_BUILD,
        "exported_at": generated_at,
        "display_timezone": canonical_tz,
        "scope": {
            "device_ids": clean_devs,
            "scenario_run_ids": clean_sruns,
            "epoch_id": ep or "",
        },
        "counts": {
            "observations": len(obs_rows),
            "checkpoints": len(chk_rows),
            "reviews": len(rev_rows),
        },
        "ledger_verification": _scrub_json_value(ledger_check),
        "files": [
            "environment-observations.jsonl",
            "observer-checkpoints.jsonl",
            "observer-analysis.json",
            "observer-reviews.jsonl",
            "environment-manifest.json",
            "SHA256SUMS.txt",
        ],
    }

    entries = [
        ("environment-observations.jsonl", _jsonl_bytes(obs_rows)),
        ("observer-checkpoints.jsonl", _jsonl_bytes(chk_rows)),
        ("observer-analysis.json", json.dumps(_scrub_json_value(analysis), indent=2, ensure_ascii=False, allow_nan=False, sort_keys=True, default=str).encode("utf-8")),
        ("observer-reviews.jsonl", _jsonl_bytes(rev_rows)),
        ("environment-manifest.json", json.dumps(_scrub_json_value(manifest), indent=2, ensure_ascii=False, allow_nan=False, sort_keys=True, default=str).encode("utf-8")),
    ]
    zip_bytes = _write_deterministic_zip(entries)
    return f"{safe_stem}-environment-observations.zip", "application/zip", zip_bytes
