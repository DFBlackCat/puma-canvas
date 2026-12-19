"""Summaries of existing execution, timing, and observed evidence records."""

from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import re

import evidence
import workbench as wb


_TIMING_BOUNDARIES_NOTE = (
    "Host start and runner return timestamps reflect the workstation clock and do not prove "
    "the exact moment an on-device activity occurred. total_elapsed_ms measures host step "
    "start-to-finish (including setup/import); runner_duration_ms measures in-runner execution; "
    "unmeasured phases stay null."
)

_TIMESTAMP_PROVENANCE_LABELS = {
    "host_utc": "Host workstation clock (UTC)",
    "host_filesystem_mtime": "File modification time (host filesystem)",
    "native_puma_utc": "Native PUMA recorded timestamp",
    "unspecified": "Clock source not recorded",
    "device_reported_utc": "Device-reported clock",
    "unavailable": "Not recorded",
}


def _artifact_timestamp_entry(art: dict) -> dict:
    name = str(art.get("name") or (Path(art["path"]).name if art.get("path") else "artefact"))
    kind = str(art.get("kind") or "Artifact")
    captured = str(art.get("captured_at") or "").strip()
    prov = str(art.get("timestamp_provenance") or "").strip()
    if captured:
        if not prov:
            prov = "unspecified"
    else:
        mtime_rec = str(art.get("mtime_utc") or "").strip()
        if mtime_rec:
            captured = mtime_rec
            prov = prov or "host_filesystem_mtime"
        elif art.get("path"):
            try:
                p = Path(str(art["path"]))
                if p.is_file():
                    captured = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc).isoformat(timespec="milliseconds")
                    prov = "host_filesystem_mtime"
            except OSError:
                pass
    if not captured:
        prov = "unavailable"
    return {
        "name": name,
        "kind": kind,
        "captured_at": captured,
        "provenance": prov,
        "provenance_label": _TIMESTAMP_PROVENANCE_LABELS.get(prov, prov or "Not recorded"),
    }


def _build_attempt_timing(
    *,
    started_at: str,
    ended_at: str,
    state: str,
    run_id: str = "",
    attempt_id: str = "",
    run_obj: dict | None = None,
    artifacts: list | None = None,
    diag_timing: dict | None = None,
    diag: dict | None = None,
    screenshot_path: str = "",
) -> dict:
    dt_map = diag_timing if isinstance(diag_timing, dict) else {}
    d_map = diag if isinstance(diag, dict) else {}
    raw_runner_dur = dt_map.get("runner_duration_ms")
    if type(raw_runner_dur) is not int:
        raw_runner_dur = d_map.get("duration_ms") if type(d_map.get("duration_ms")) is int else None

    art_ts_list: list[dict] = []
    seen_art_names: set[str] = set()
    for art in artifacts or []:
        if not isinstance(art, dict):
            continue
        entry = _artifact_timestamp_entry(art)
        art_ts_list.append(entry)
        seen_art_names.add(entry["name"])

    if screenshot_path and not any(a["kind"] == "Screenshot" and a["captured_at"] for a in art_ts_list):
        p = Path(str(screenshot_path))
        if p.name not in seen_art_names:
            try:
                if p.is_file():
                    captured = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc).isoformat(timespec="milliseconds")
                    art_ts_list.append({
                        "name": p.name,
                        "kind": "Screenshot",
                        "captured_at": captured,
                        "provenance": "host_filesystem_mtime",
                        "provenance_label": _TIMESTAMP_PROVENANCE_LABELS["host_filesystem_mtime"],
                    })
            except OSError:
                pass

    shot_entry = next((a for a in art_ts_list if a["kind"] == "Screenshot" and a["captured_at"]), None)
    r_meta = (run_obj.get("metadata") if isinstance(run_obj, dict) and isinstance(run_obj.get("metadata"), dict) else {})
    native_started = str((run_obj or {}).get("started") or "").strip()
    native_ended = str((run_obj or {}).get("ended") or "").strip()
    device_reported = str(r_meta.get("device_reported_utc") or "").strip()
    if wb.is_simulated_run(run_obj or {}):
        # Demo start/end come from this host, not from a handset or NFI PUMA.
        native_started = native_ended = device_reported = ""
    resolved_attempt_id = str(attempt_id or (run_obj or {}).get("attempt_id") or "").strip()

    s_at = str(started_at or "").strip()
    e_at = str(ended_at or "").strip()
    return {
        "started_at": s_at,
        "ended_at": e_at,
        "total_elapsed_ms": _elapsed_ms(s_at, e_at, active=(state == "running")),
        "runner_duration_ms": raw_runner_dur,
        "navigation_ms": dt_map.get("navigation_ms") if type(dt_map.get("navigation_ms")) is int else None,
        "activity_ms": dt_map.get("activity_ms") if type(dt_map.get("activity_ms")) is int else None,
        "evidence_ms": dt_map.get("evidence_ms") if type(dt_map.get("evidence_ms")) is int else None,
        "timestamp_source": "host_utc",
        "timestamp_source_label": _TIMESTAMP_PROVENANCE_LABELS["host_utc"],
        "timing_boundaries": _TIMING_BOUNDARIES_NOTE,
        "run_id": str(run_id or "").strip(),
        "attempt_id": resolved_attempt_id,
        "native_puma_started_at": native_started,
        "native_puma_ended_at": native_ended,
        "native_puma_provenance_label": _TIMESTAMP_PROVENANCE_LABELS["native_puma_utc"] if (native_started or native_ended) else "",
        "device_reported_at": device_reported,
        "device_reported_provenance_label": _TIMESTAMP_PROVENANCE_LABELS["device_reported_utc"] if device_reported else "",
        "screenshot_captured_at": shot_entry["captured_at"] if shot_entry else "",
        "screenshot_timestamp_provenance": shot_entry["provenance"] if shot_entry else "",
        "screenshot_timestamp_provenance_label": shot_entry["provenance_label"] if shot_entry else "",
        "artifact_timestamps": art_ts_list,
    }

_STAGE_LABELS = {
    "pre_activity_navigation": "Pre-activity navigation",
    "pre_activity_not_started": "Pre-activity (not started)",
    "activity_attempted": "Activity attempted",
    "activity_returned": "Activity returned",
    "activity_observed_completed": "Completed",
    "compile": "Compilation",
    "dispatched": "Dispatched",
}


def _execution_stage_label(stage: str, state: str = "") -> str:
    st = str(stage or "").strip()
    if st in _STAGE_LABELS:
        return _STAGE_LABELS[st]
    if st:
        return st.replace("_", " ").capitalize()
    s = str(state or "").strip().lower()
    if s in {"pending", "running", "skipped", "cancelled"}:
        return s.capitalize()
    if s == "passed":
        return "Completed"
    return "Unknown"


def _parse_utc_dt(value: str) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _elapsed_ms(started_at: str, ended_at: str = "", *, active: bool = False) -> int | None:
    start_dt = _parse_utc_dt(started_at)
    if start_dt is None:
        return None
    if ended_at:
        end_dt = _parse_utc_dt(ended_at)
        if end_dt is None:
            return None
    elif active:
        end_dt = datetime.now(timezone.utc)
    else:
        return None
    return max(0, int((end_dt - start_dt).total_seconds() * 1000))


def _resolve_app_name(app_id: str, defs: dict, fallback_name: str = "") -> str:
    aid = str(app_id or "").strip()
    if aid and isinstance(defs, dict) and aid in defs and defs[aid].get("name"):
        return str(defs[aid]["name"])
    wb_apps = getattr(wb, "APPS", None)
    if aid and isinstance(wb_apps, dict) and aid in wb_apps:
        entry = wb_apps[aid]
        if isinstance(entry, (tuple, list)) and entry:
            return str(entry[0])
        if isinstance(entry, dict) and entry.get("name"):
            return str(entry["name"])
        if isinstance(entry, str) and entry:
            return entry
    if aid and aid in evidence.APPS:
        return str(evidence.APPS[aid][0])
    if fallback_name:
        return str(fallback_name)
    if aid:
        return aid.replace("_", " ").title()
    return ""


def _build_evidence_items(diag: dict, node: dict, artifacts: list | None = None, run_id: str = "") -> list[dict]:
    items: list[dict] = []
    seen_urls: set[str] = set()

    def _add(kind: str, label: str, url: str) -> None:
        if not url or url in seen_urls:
            return
        seen_urls.add(url)
        sep = "&" if "?" in url else "?"
        items.append({
            "kind": kind,
            "label": label,
            "url": url,
            "download_url": f"{url}{sep}download=1",
        })

    if run_id and artifacts:
        for index, art in enumerate(artifacts):
            if not isinstance(art, dict):
                continue
            art_kind = str(art.get("kind") or "")
            name = str(art.get("name") or (Path(art["path"]).name if art.get("path") else ""))
            suffix = Path(name).suffix.lower() if name else ""
            url = f"/api/capture/{run_id}/{index}"
            if art_kind == "Screenshot" and suffix in {".png", ".jpg", ".jpeg"}:
                _add("screenshot", f"Screenshot ({name})" if name else "Screenshot", url)
            elif art_kind == "UI hierarchy" and suffix == ".xml":
                _add("ui_hierarchy", f"UI hierarchy ({name})" if name else "UI hierarchy", url)
            elif art_kind == "Log" and name in {"puma_gtl.log", "puma_native_gtl.log"}:
                _add("gtl", f"GTL log ({name})", url)

    shot_url = str(diag.get("screenshot_url") or node.get("screenshot_url") or "")
    if shot_url:
        _add("screenshot", "Screenshot", shot_url)
    xml_url = str(diag.get("ui_hierarchy_url") or "")
    if xml_url:
        _add("ui_hierarchy", "UI hierarchy", xml_url)
    gtl_url = str(diag.get("gtl_log_url") or "")
    if gtl_url:
        _add("gtl", "GTL log", gtl_url)
    return items


def _load_corroborating_ui_xml(artifacts: list | None, diag: dict) -> str:
    raw_xml = str(diag.get("ui_xml") or "")
    if raw_xml:
        return raw_xml[:2_000_000]
    candidates: list[Path] = []
    if diag.get("ui_hierarchy_path"):
        candidates.append(Path(str(diag["ui_hierarchy_path"])))
    for art in artifacts or []:
        if not isinstance(art, dict):
            continue
        p_str = str(art.get("path") or "")
        if not p_str:
            continue
        if Path(p_str).suffix.lower() == ".xml" or art.get("kind") == "UI hierarchy":
            candidates.append(Path(p_str))
    for path in candidates:
        try:
            if path.is_file() and path.stat().st_size <= 2_500_000:
                return path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
    return ""


def _detect_known_compatibility_issue(
    app_id: str,
    exec_stage: str,
    is_runtime_state_mismatch: bool,
    artifacts: list | None,
    diag: dict,
) -> dict | None:
    """Identify a known selector incompatibility ONLY when captured UI hierarchy corroborates it."""
    pkg = str(diag.get("package") or diag.get("foreground_package") or "")
    is_maps = (app_id == "google_maps") or (pkg == "com.google.android.apps.maps")
    if not is_maps or not is_runtime_state_mismatch:
        return None
    if exec_stage not in {"pre_activity_navigation", "pre_activity_not_started"}:
        return None

    xml_text = _load_corroborating_ui_xml(artifacts, diag)
    if not xml_text or "<!ENTITY" in xml_text:
        return None

    try:
        import xml.etree.ElementTree as ET
        root = ET.fromstring(xml_text)
    except Exception:
        return None

    has_explore_tab = False
    omnibox_nodes: list[Any] = []
    for elem in root.iter():
        rid = str(elem.attrib.get("resource-id") or "")
        if rid == "com.google.android.apps.maps:id/explore_tab_strip_button":
            has_explore_tab = True
        if rid == "com.google.android.apps.maps:id/search_omnibox_text_box":
            omnibox_nodes.append(elem)

    if not (has_explore_tab and omnibox_nodes):
        return None
    if any(str(n.attrib.get("content-desc") or "").strip() == "Search here" for n in omnibox_nodes):
        return None

    return {
        "id": "UAT-DEF-001",
        "title": "Matches known compatibility issue",
        "summary": (
            "Captured UI hierarchy confirms the Maps home search box "
            "(search_omnibox_text_box) is present without the pinned 'Search here' label."
        ),
        "detail": (
            "Automatic retry will not resolve this selector mismatch on this Google Maps build. "
            "The official Native PUMA integration remains unmodified pending candidate patch qualification."
        ),
        "retry_will_not_resolve": True,
        "corroborated_by_hierarchy": True,
    }


def build_node_diagnostic_summary(
    node: dict,
    diag: dict,
    meta: dict,
    *,
    artifacts: list | None = None,
    run_id: str = "",
) -> dict:
    """Build practitioner-oriented structured diagnostics and safe recovery guidance for a node or step."""
    node = node if isinstance(node, dict) else {}
    diag = diag if isinstance(diag, dict) else {}
    meta = meta if isinstance(meta, dict) else {}

    state = str(node.get("state") or node.get("status") or "").strip().lower()
    exec_stage = str(diag.get("execution_stage") or "").strip()
    outcome_status = str(
        diag.get("outcome_status")
        or node.get("outcome_status")
        or node.get("execution_disposition")
        or ""
    ).strip()
    exc_type = str(diag.get("exception_type") or "")
    exc_msg = str(diag.get("exception_message") or "")
    err_blob = " ".join(
        str(v or "") for v in (
            exc_type, exc_msg, node.get("error"), node.get("outcome"), node.get("observation"),
        )
    )
    err_low = err_blob.lower()
    transport_failed = bool(diag.get("transport_failure"))
    term_reason = str(diag.get("termination_reason") or "").strip().lower()

    if exec_stage in {"activity_attempted", "activity_returned", "activity_observed_completed"}:
        activity_started: bool | None = True
    elif (
        exec_stage in {"pre_activity_navigation", "pre_activity_not_started"}
        or outcome_status in {"pre_activity_not_started", "interruption_blocked", "branch_not_selected"}
        or state in {"skipped", "pending"}
    ):
        activity_started = False
    else:
        activity_started = None

    if activity_started is False:
        if state == "cancelled" or outcome_status == "cancelled":
            activity_started_text = "The intended action was not started before cancellation."
        elif state == "skipped":
            activity_started_text = "The intended action was skipped and did not start."
        elif state == "pending":
            activity_started_text = "The intended action has not started yet."
        else:
            activity_started_text = "The intended action was not started before failure."
    elif activity_started is True:
        expected_end_chk = str(diag.get("predicted_end_state") or meta.get("expected_end_state") or "").strip()
        obs_states_chk = diag.get("observed_states") or []
        has_evidence_chk = bool(
            any(
                isinstance(a, dict) and (
                    a.get("kind") in {"Screenshot", "UI hierarchy"}
                    or (a.get("kind") == "Log" and "gtl" in str(a.get("name") or "").lower())
                )
                for a in (artifacts or ())
            )
            or diag.get("screenshot_url")
            or diag.get("ui_hierarchy_url")
            or diag.get("gtl_log_url")
            or node.get("screenshot_path")
        )
        if state == "failed" or outcome_status in {"uncertain_outcome", "partial_completion"}:
            activity_started_text = "Runner dispatched the activity step, but device outcome is unconfirmed."
        elif expected_end_chk and expected_end_chk in obs_states_chk:
            activity_started_text = (
                "Runner returned from the activity step and observed the expected UI state "
                "(awaiting practitioner confirmation)."
            )
        elif has_evidence_chk:
            activity_started_text = "Runner returned from the activity step with captured artefacts (awaiting practitioner review)."
        else:
            activity_started_text = "Runner returned from the activity step; device effect not yet verified."
    else:
        activity_started_text = "Whether the intended activity started cannot be established."

    is_uncertain = outcome_status in {"uncertain_outcome", "partial_completion"} or term_reason == "host_timeout"
    is_runtime_state_mismatch = (
        outcome_status == "runtime_state_mismatch"
        or "unknown state" in err_low
        or "state mismatch" in err_low
    )

    if state == "pending":
        headline = "Pending execution"
    elif state == "running":
        headline = "Run in progress; outcome pending"
    elif state == "skipped":
        headline = "Skipped (predecessor condition not met)"
    elif state == "cancelled" or outcome_status == "cancelled":
        headline = (
            "Cancelled after action started; reconciliation required"
            if activity_started is True else "Cancelled before action started"
        )
    elif transport_failed or outcome_status == "transport_unavailable":
        headline = (
            "Device connection lost before action started"
            if activity_started is False else "Device connection lost; outcome uncertain"
        )
    elif outcome_status == "interruption_blocked" or exc_type == "InterruptionError":
        headline = (
            "Interrupted before action started"
            if activity_started is False else "Interrupted during action; outcome uncertain"
        )
    elif is_runtime_state_mismatch:
        headline = "Could not recognise application state"
    elif outcome_status == "driver_start_failed":
        headline = "Driver session did not start; action not attempted"
    elif outcome_status == "manual_checkpoint":
        headline = "Manual checkpoint awaiting practitioner confirmation"
    elif is_uncertain:
        headline = (
            "Timed out before runner reported a final result"
            if term_reason == "host_timeout"
            else "Action outcome uncertain; review evidence before retrying"
        )
    elif outcome_status == "pre_activity_not_started" or (state == "failed" and activity_started is False):
        if "install" in err_low or "version" in err_low:
            headline = "Preflight installation or version check failed"
        else:
            headline = "Failed before intended action started"
    elif state == "passed":
        headline = "Action returned; return check passed"
    elif state == "inconclusive":
        headline = "Action returned; confirmation pending"
    elif state == "failed":
        headline = "Action failed"
    else:
        headline = "Execution status recorded"

    installed_version = str(diag.get("app_version") or "")
    supported_version = str(diag.get("supported_version") or "")
    version_drift = bool(installed_version and supported_version and installed_version != supported_version)

    retry_allowed_safely = bool(
        activity_started is False
        and not is_uncertain
        and not transport_failed
        and not (is_runtime_state_mismatch and version_drift)
        and outcome_status not in {
            "interruption_blocked", "transport_unavailable", "driver_start_failed", "manual_checkpoint", "cancelled", "branch_not_selected",
        }
        and state == "failed"
        and diag.get("retry_eligible") is not False
    )

    guidance_steps: list[str] = []
    if activity_started is True or activity_started is None or is_uncertain:
        retry_allowed_safely = False
        if state in {"passed", "inconclusive"} and not is_uncertain and not transport_failed:
            guidance_summary = (
                "Do not blindly retry: the action ran on the device. Review the captured evidence and record a practitioner verdict."
            )
            guidance_steps = [
                "Inspect the captured screenshot, UI hierarchy, or GTL log to confirm what occurred on the device.",
                "Record a practitioner review verdict (confirmed, contradicted, or inconclusive) rather than re-running.",
                "Only schedule a new attempt if you have confirmed a repeat will not duplicate ground-truth artefacts.",
            ]
        else:
            guidance_summary = (
                "Do not blindly retry: device effects may have already occurred. Reconcile handset state and captured evidence first."
            )
            guidance_steps = [
                "Check the physical device screen and captured screenshot/UI hierarchy to establish whether the action took effect.",
                "Inspect the GTL log and execution ledger for partial execution, timeouts, or transport errors.",
                "Record what you observed before deciding whether a fresh attempt is safe.",
            ]
    elif is_runtime_state_mismatch or exec_stage == "pre_activity_navigation":
        guidance_summary = (
            "Navigation failed before the intended action started. Inspect the captured screen and return the app to the expected screen manually rather than relying on blind automated retries."
        )
        guidance_steps = [
            "Open the captured screenshot and UI hierarchy XML to inspect the actual screen state.",
            "Return the application on the handset manually to the expected entry screen and dismiss any unexpected overlay.",
            "If the screen layout differs from the supported build, open Appium Inspector to compare selectors instead of blindly retrying.",
        ]
        if version_drift:
            guidance_steps.append(
                f"Installed version ({installed_version}) differs from supported version ({supported_version}); verify selector compatibility."
            )
    elif outcome_status == "interruption_blocked" or exc_type == "InterruptionError":
        guidance_summary = (
            "Execution halted safely before the action started due to a prompt or interruption policy gate."
        )
        guidance_steps = [
            "Inspect the captured screenshot and pending interruption details.",
            "Resolve the prompt manually on the device or review the interruption rule policy.",
            "Start a new run once the device is back on the expected screen.",
        ]
    elif transport_failed or outcome_status == "transport_unavailable":
        guidance_summary = (
            "Device or Appium transport failed before the intended action started."
        )
        guidance_steps = [
            "Verify the USB or wireless ADB connection and confirm the device is unlocked.",
            "Confirm the Appium UiAutomator2 server is reachable and ready.",
            "Re-run device discovery before starting a fresh attempt.",
        ]
    elif state in {"cancelled", "skipped", "pending"}:
        guidance_summary = "No action was started on the device for this step."
        guidance_steps = [
            "Review upstream step outcomes or cancellation details before scheduling a new run.",
        ]
    else:
        guidance_summary = "The step stopped before the intended action started."
        guidance_steps = [
            "Review the preflight or startup error details and confirm the expected app version is installed.",
            "Verify the device is ready before starting a new attempt.",
        ]

    app_id = str(meta.get("app_id") or node.get("app_id") or "")
    app_name = str(meta.get("app_name") or _resolve_app_name(app_id, {}) or "")
    action_id = str(meta.get("action_id") or node.get("action_id") or "")
    action_label = str(meta.get("label") or node.get("label") or action_id or node.get("node_id") or "")

    known_issue = _detect_known_compatibility_issue(
        app_id,
        exec_stage,
        is_runtime_state_mismatch,
        artifacts,
        diag,
    )
    if known_issue:
        retry_allowed_safely = False
        guidance_summary = (
            "Matches known compatibility issue (UAT-DEF-001). Automatic retry or returning to the home screen "
            "will not resolve this selector incompatibility on this Google Maps build."
        )
        guidance_steps = [
            "Open the captured UI hierarchy XML and screenshot to confirm the Explore home search box selector drift.",
            "Do not blindly retry against the unmodified Native integration.",
            "Consult the isolated Google Maps candidate qualification plan or test on a supported pinned build.",
        ]

    eff_run_id = str(run_id or node.get("run_id") or "")
    evidence_items = _build_evidence_items(diag, node, artifacts=artifacts, run_id=eff_run_id)
    params = dict(diag.get("parameters") or {}) if isinstance(diag.get("parameters"), dict) else {}

    return {
        "headline": headline,
        "app_id": app_id,
        "app_name": app_name,
        "action_id": action_id,
        "action_label": action_label,
        "execution_stage": exec_stage,
        "execution_stage_label": _execution_stage_label(exec_stage, state),
        "activity_started": activity_started,
        "activity_started_text": activity_started_text,
        "installed_version": installed_version,
        "supported_version": supported_version,
        "version_drift": version_drift,
        "known_compatibility_issue": known_issue,
        "parameters": params,
        "retry_allowed_safely": retry_allowed_safely,
        "recovery_guidance": {
            "retry_allowed_safely": retry_allowed_safely,
            "summary": guidance_summary,
            "steps": guidance_steps,
        },
        "evidence": evidence_items,
        "technical": {
            "exception_type": exc_type,
            "exception_message": exc_msg,
            "appium_error": str(diag.get("appium_error") or ""),
            "traceback": str(diag.get("traceback") or ""),
            "foreground_package": str(diag.get("foreground_package") or ""),
            "observed_states": list(diag.get("observed_states") or []),
            "expected_entry_state": str(node.get("expected_entry_state") or diag.get("predicted_entry_state") or ""),
            "expected_end_state": str(node.get("expected_end_state") or diag.get("predicted_end_state") or ""),
        },
    }


def _extract_action_id_from_case_id(case_id: str) -> str:
    m = re.match(r"^step-\d+-(.+)$", str(case_id or ""))
    return m.group(1) if m else ""
