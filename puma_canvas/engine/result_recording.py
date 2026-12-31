"""Store outcomes and partial evidence without changing the meaning of attempts."""

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any

import evidence
import observations
import workbench as wb
from .diagnostics import _elapsed_ms
from .provenance import _redact_provenance

_IOS_TEAM_ID_KV_RE = re.compile(
    r"""(?i)\b(DEVELOPMENT_TEAM|team[_ -]?id|team|xcode[_ -]?org[_ -]?id|appium:xcodeOrgId)\s*([:=]\s*|\s+)["']?(?=[A-Z0-9]{6,}\b)[A-Z0-9]{6,16}["']?"""
)
_IOS_SIGNING_ID_RE = re.compile(
    r"(?i)\b(?:Apple\s+(?:Development|Distribution)|iPhone\s+(?:Developer|Distribution))\s*:[^\r\n\"';]*(?:\([A-Z0-9]{10}\))?"
)
_IOS_MODERN_UDID_RE = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{8}-[0-9A-Fa-f]{16}(?![0-9A-Fa-f])")
_IOS_SENSITIVE_KEY_RE = re.compile(
    r"(?i)(xcode_?org_?id|xcode_?signing_?id|updated_?wda_?bundle_?id|development_?team|team_?id|signing_?identity)"
)


def _scrub_signing_text(value: object) -> str:
    text = str(value or "")
    if not text:
        return ""
    env_team = str(os.environ.get("PUMA_IOS_XCODE_ORG_ID") or "").strip()
    if len(env_team) >= 6:
        text = re.sub(re.escape(env_team), "<TEAM_ID>", text, flags=re.IGNORECASE)
    text = _IOS_SIGNING_ID_RE.sub("<SIGNING_IDENTITY>", text)
    text = _IOS_TEAM_ID_KV_RE.sub(r"\1\2<TEAM_ID>", text)
    text = _IOS_MODERN_UDID_RE.sub("<DEVICE_ID>", text)
    return text


def _scrub_signing_mapping(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: ("[REDACTED]" if _IOS_SENSITIVE_KEY_RE.search(str(k)) else _scrub_signing_mapping(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_scrub_signing_mapping(item) for item in value]
    if isinstance(value, str):
        return _scrub_signing_text(value)
    return value


def _extract_step_diagnostics(report_path: Path | None, cfg: dict, prov: dict,
                              out_log: str, elapsed_ms: int) -> dict:
    """Assemble redacted failure/execution diagnostics from results.json, artifacts, and compiler provenance."""
    raw_row: dict = {}
    meta: dict = {}
    if report_path and report_path.is_file():
        try:
            payload = json.loads(report_path.read_text(encoding="utf-8", errors="replace"))
            meta = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
            sc = payload.get("scenarios") if isinstance(payload.get("scenarios"), dict) else {}
            if len(sc) == 1:
                row = next(iter(sc.values()))
                if isinstance(row, dict):
                    raw_row = row
        except (OSError, ValueError, AttributeError):
            pass
    diag = dict(raw_row.get("diagnostics") or {}) if isinstance(raw_row.get("diagnostics"), dict) else {}
    exc_type = str(diag.get("exception_type") or "")
    exc_msg = str(diag.get("exception_message") or "")
    if not exc_msg and raw_row.get("error"):
        err_s = str(raw_row["error"])
        if ":" in err_s:
            exc_type = exc_type or err_s.split(":", 1)[0].strip()
            exc_msg = err_s.split(":", 1)[1].strip()
        else:
            exc_msg = err_s
    appium_err = str(diag.get("appium_error") or "")
    if not appium_err and out_log:
        lines = [ln.strip() for ln in out_log.splitlines() if any(k in ln.lower() for k in ("webdriver", "error:", "exception", "appium", "timeout"))]
        appium_err = "\n".join(lines[-5:])[:800]
    reported_parameters = raw_row.get("parameters")
    parameters = reported_parameters if isinstance(reported_parameters, dict) else prov.get("resolved_inputs", {})
    redacted_params = _scrub_signing_mapping(
        _redact_provenance({"resolved_inputs": parameters}).get("resolved_inputs", {})
    )
    exc_msg = _scrub_signing_text(exc_msg)
    appium_err = _scrub_signing_text(appium_err)
    plat = str(
        raw_row.get("platform")
        or meta.get("platform")
        or meta.get("device_platform")
        or cfg.get("platform")
        or ""
    ).strip().lower()
    device_os_version = str(
        raw_row.get("device_os_version")
        or meta.get("device_os_version")
        or ("" if plat == "ios" else meta.get("android_release") or "")
    ).strip()
    device_os_version_source = str(
        raw_row.get("device_os_version_source")
        or meta.get("device_os_version_source")
        or ""
    ).strip()
    observed_app_version = str(
        raw_row.get("observed_app_version")
        or meta.get("observed_app_version")
        or raw_row.get("app_version")
        or ""
    ).strip()
    observed_app_build = str(
        raw_row.get("observed_app_build")
        or meta.get("observed_app_build")
        or raw_row.get("app_build")
        or ""
    ).strip()
    observed_app_version_source = str(
        raw_row.get("observed_app_version_source")
        or meta.get("observed_app_version_source")
        or ""
    ).strip()
    observed_at_utc = str(
        raw_row.get("observed_at_utc")
        or meta.get("observed_at_utc")
        or ""
    ).strip()
    android_release = "" if plat == "ios" else str(meta.get("android_release") or "").strip()
    ledger_info = {}
    if report_path and report_path.parent.is_dir():
        try:
            import execution_ledger
            ledger_info = execution_ledger.verify_ledger(report_path.parent)
        except Exception:
            ledger_info = {}
    duration = raw_row.get("duration_ms")
    raw_timing = raw_row.get("timing") if isinstance(raw_row.get("timing"), dict) else (
        diag.get("timing") if isinstance(diag.get("timing"), dict) else {}
    )
    timing = {
        "runner_duration_ms": (
            raw_timing["runner_duration_ms"] if type(raw_timing.get("runner_duration_ms")) is int
            else (duration if type(duration) is int else None)
        ),
        "navigation_ms": raw_timing["navigation_ms"] if type(raw_timing.get("navigation_ms")) is int else None,
        "activity_ms": raw_timing["activity_ms"] if type(raw_timing.get("activity_ms")) is int else None,
        "evidence_ms": raw_timing["evidence_ms"] if type(raw_timing.get("evidence_ms")) is int else None,
        "timing_source": str(raw_timing.get("timing_source") or ("monotonic_runner" if raw_timing else "")),
        "timestamp_source": str(raw_timing.get("timestamp_source") or "host_utc"),
    }
    registry_version = raw_row.get("registry_version", meta.get("registry_version"))
    observed_states = diag.get("observed_states", raw_row.get("observed_states"))
    interruptions = raw_row.get("interruptions", diag.get("interruptions"))
    raw_vd = raw_row.get("version_decision") if isinstance(raw_row.get("version_decision"), dict) else (
        meta.get("version_decision") if isinstance(meta.get("version_decision"), dict) else {}
    )
    version_decision = dict(raw_vd) if raw_vd else {}
    version_decision_mode = str(
        version_decision.get("version_decision_mode")
        or raw_row.get("version_decision_mode")
        or meta.get("version_decision_mode")
        or ""
    ).strip()
    observation_label = str(
        version_decision.get("observation_label")
        or raw_row.get("observation_label")
        or meta.get("observation_label")
        or ""
    ).strip()
    is_os_derived = bool(
        version_decision.get("is_os_derived")
        if "is_os_derived" in version_decision
        else (raw_row.get("is_os_derived") or meta.get("is_os_derived"))
    )
    remembered_exception_id = str(
        version_decision.get("remembered_exception_id")
        or raw_row.get("remembered_exception_id")
        or meta.get("remembered_exception_id")
        or ""
    ).strip()
    parent_scenario_run_id = str(
        version_decision.get("parent_scenario_run_id")
        or raw_row.get("parent_scenario_run_id")
        or meta.get("parent_scenario_run_id")
        or ""
    ).strip()
    return {
        "exception_type": exc_type,
        "exception_message": exc_msg,
        "appium_error": appium_err,
        "traceback": _scrub_signing_text(str(diag.get("traceback") or "")),
        "duration_ms": duration if type(duration) is int else elapsed_ms,
        "timing": timing,
        "parameters": redacted_params,
        "platform": plat,
        "device_os_version": device_os_version,
        "device_os_version_source": device_os_version_source,
        "observed_app_version": observed_app_version,
        "observed_app_build": observed_app_build,
        "observed_app_version_source": observed_app_version_source,
        "observed_at_utc": observed_at_utc,
        "android_release": android_release,
        "app_version": observed_app_version,
        "supported_version": str(raw_row.get("supported_version") or meta.get("supported_version") or cfg.get("version") or ""),
        "commit": str(raw_row.get("commit") or meta.get("commit") or cfg.get("commit") or ""),
        "registry_version": registry_version if type(registry_version) is int else 1,
        "version_mode": str(meta.get("version_mode") or ""),
        "version_decision_mode": version_decision_mode,
        "observation_label": observation_label,
        "is_os_derived": is_os_derived,
        "remembered_exception_id": remembered_exception_id,
        "parent_scenario_run_id": parent_scenario_run_id,
        "version_decision": version_decision,
        "execution_stage": str(diag.get("execution_stage") or raw_row.get("execution_stage") or ""),
        "outcome_status": str(diag.get("outcome_status") or raw_row.get("outcome_status") or ""),
        "retry_eligible": diag.get("retry_eligible", raw_row.get("retry_eligible")) is True,
        "reconciliation_reason": str(diag.get("reconciliation_reason") or raw_row.get("reconciliation_reason") or ""),
        "predicted_entry_state": str(diag.get("predicted_entry_state") or raw_row.get("predicted_entry_state") or cfg.get("predicted_entry_state") or ""),
        "predicted_end_state": str(diag.get("predicted_end_state") or raw_row.get("predicted_end_state") or cfg.get("predicted_end_state") or ""),
        "observed_states": observed_states if isinstance(observed_states, list) else [],
        "foreground_package": str(diag.get("foreground_package") or raw_row.get("foreground_package") or ""),
        "pending_interruption": diag.get("pending_interruption") or raw_row.get("pending_interruption"),
        "interruptions": interruptions if isinstance(interruptions, list) else [],
        "ui_hierarchy_xml": str(diag.get("ui_hierarchy_xml") or "")[:12000],
        "ui_hierarchy_url": "",
        "screenshot_url": "",
        "gtl_log_url": "",
        "ledger_integrity": ledger_info,
        "termination_reason": "",
        "produced_file_receipts": (
            list(raw_row.get("produced_file_receipts"))
            if isinstance(raw_row.get("produced_file_receipts"), list)
            else []
        ),
        "consumed_file_verifications": (
            list(raw_row.get("consumed_file_verifications"))
            if isinstance(raw_row.get("consumed_file_verifications"), list)
            else []
        ),
    }


def _resolve_runner_outcome(
    rc: int | None, cases: list[dict], diagnostics: dict, output: str, *, cancelled: bool = False,
) -> tuple[str, str, str]:
    """Return the final check verdict, execution disposition, and explanation."""
    disposition = diagnostics["outcome_status"]
    reason = diagnostics["reconciliation_reason"]
    error = diagnostics["exception_message"]
    stage = diagnostics["execution_stage"]
    host_termination = diagnostics.get("termination_reason")
    if diagnostics.get("transport_failure"):
        if disposition == "pre_activity_not_started" or stage == "pre_activity_not_started":
            return "inconclusive", "transport_unavailable", "Shared device transport failed before activity. Reconcile before restarting."
        return "inconclusive", "uncertain_outcome", "Shared device transport failed. Activity may have occurred."
    if disposition == "cancelled" and stage not in {"activity_attempted", "activity_returned", "activity_observed_completed"}:
        return "cancelled", "cancelled", reason or "Stopped before activity."
    if host_termination == "host_timeout" and not cases:
        duration = (diagnostics.get("duration_ms") or 0) / 1000
        elapsed = f" after {duration:.1f}s" if duration else ""
        return "inconclusive", "uncertain_outcome", f"Canvas timed out{elapsed} before a conclusive runner result. Activity may have occurred. Review the runner evidence before repeating."
    if disposition == "cancelled" or ((cancelled or host_termination == "stop_requested") and not cases):
        return "inconclusive", "uncertain_outcome", "Stop was requested after runner dispatch. Activity may have occurred."
    if disposition in {"uncertain_outcome", "partial_completion"}:
        return "inconclusive", disposition, reason or error or "Completion requires review."
    if disposition == "interruption_blocked" or diagnostics["exception_type"] == "InterruptionError":
        return "failed", "interruption_blocked", error or "Execution blocked by an interruption."
    if "unknown state" in error.lower() or (rc != 0 and (
        "unknown state" in output.lower() or "state mismatch" in output.lower()
    )):
        return "failed", "runtime_state_mismatch", f"Runtime UI state mismatch observed ({error or 'see runner log'})."
    if disposition in {"driver_start_failed", "pre_activity_not_started", "approval_version_changed"}:
        return "failed", disposition, reason or error or "Action could not start."
    if not cases:
        return "inconclusive", "uncertain_outcome", reason or error or f"No usable runner results (exit {rc})."

    if host_termination or cancelled:
        return "inconclusive", "uncertain_outcome", (
            "A result was written, but execution was interrupted. Check the attempt before repeating it."
        )
    if diagnostics.get("result_conflict"):
        return "inconclusive", "uncertain_outcome", diagnostics["result_conflict"]
    if any(c.get("expected_hash") and c.get("observed_hash") and
           c["expected_hash"] != c["observed_hash"] for c in cases):
        return "failed", "digest_mismatch", "The recorded and expected file digests differ."
    if any(c.get("expected_hash") and not c.get("observed_hash") for c in cases):
        return "inconclusive", "uncertain_outcome", "The expected file digest has no corresponding observation."
    statuses = [evidence.status(case.get("status")) for case in cases]
    observation = "; ".join(case.get("observation") or status for case, status in zip(cases, statuses))
    disposition = disposition or "reported_result"
    if (rc != 0 and not host_termination) or any(status in {"FAIL", "BLOCKED", "SKIPPED"} for status in statuses):
        return "failed", disposition, observation
    if all(status == "PASS" for status in statuses):
        return "passed", disposition, observation
    return "inconclusive", disposition, observation


@dataclass
class _ExecutionResult:
    verdict: str
    disposition: str
    message: str
    diagnostics: dict
    run_id: str = ""
    attempt_id: str = ""
    verification_step_id: str = ""
    verification_subject_sha256: str = ""
    returned: Any = None
    screenshot_path: str = ""
    remote_meta: dict[str, Any] = field(default_factory=dict)


def _persist_partial_evidence_on_exception(
    node_out: Path,
    node: dict,
    cfg: dict | None,
    dev: dict,
    serial: str,
    prov: dict,
    err_msg: str,
    started_at: str,
    ended_at: str,
) -> tuple[str, str, list[dict], dict, str, str, str]:
    """Persist any partial runner artifacts under node_out when an exception interrupts execution."""
    if not node_out or not node_out.is_dir():
        return "", "", [], {}, "", "", ""
    norm = None
    report_file = None
    reports = evidence.discover(node_out)
    if len(reports) == 1:
        report = reports[0]
        report_file = report / "results.json" if report.is_dir() else report
        try:
            norm = evidence.normalize(
                report,
                node["app_id"],
                active={
                    "app_name": (cfg or {}).get("name") or node.get("label") or "",
                    "device_model": dev.get("model", ""),
                    "serial": serial,
                    "commit": (cfg or {}).get("commit", ""),
                    "device_id": node.get("device_id", ""),
                    "device_label": dev.get("alias", ""),
                    "epoch_id": dev.get("active_epoch_id", ""),
                },
            )
        except (OSError, ValueError, TypeError, AttributeError):
            norm = None

    if norm is None:
        files = sorted(
            (p for p in node_out.rglob("*") if p.is_file()),
            key=lambda p: p.relative_to(node_out).as_posix(),
        )
        artifacts: list[dict] = []
        for p in files:
            try:
                artifacts.append({
                    "name": p.relative_to(node_out).as_posix(),
                    "kind": evidence.SUFFIX_KINDS.get(p.suffix.lower(), "File"),
                    "path": str(p),
                    "size": p.stat().st_size,
                    "sha256": evidence.digest(p),
                })
            except OSError:
                continue
        if not artifacts:
            return "", "", [], {}, "", "", ""
        try:
            import execution_ledger as _ex_ledger
            ledger_int = _ex_ledger.verify_ledger(node_out)
        except Exception:
            ledger_int = {}
        norm = {
            "source": str(node_out.resolve()),
            "app_id": str(node.get("app_id") or ""),
            "app_name": str((cfg or {}).get("name") or node.get("label") or node.get("app_id") or "Action"),
            "app_package": str((cfg or {}).get("package") or ""),
            "ledger_integrity": ledger_int,
            "run_label": evidence.safe_id(node_out.name) or node_out.name[:80],
            "started": started_at,
            "ended": ended_at,
            "app_version": "",
            "app_build": "",
            "pinned_version": str((cfg or {}).get("version") or (cfg or {}).get("supported_version") or ""),
            "android": str(dev.get("android") or ""),
            "api": str(dev.get("api") or ""),
            "model": str(dev.get("model") or "")[:100],
            "locale": "",
            "serial": str(serial or "")[:200],
            "device_id": str(node.get("device_id") or ""),
            "device_label": str(dev.get("alias") or ""),
            "epoch_id": str(dev.get("active_epoch_id") or ""),
            "template_id": "",
            "template_revision": 0,
            "scope": "Partial evidence preserved after execution exception",
            "commit": str((cfg or {}).get("commit") or ""),
            "case_rows": [
                {
                    "id": f"{node['id']}_partial",
                    "action": str(node.get("action_id") or node.get("label") or "action"),
                    "status": "INCONCLUSIVE",
                    "raw_status": "EXCEPTION",
                    "source": "partial_exception",
                    "source_ref": "1",
                    "observation": f"Partial evidence preserved after exception: {err_msg}",
                }
            ],
            "events": [],
            "artifacts": artifacts,
            "warnings": [
                f"Execution raised an exception after dispatch; partial artefacts preserved ({len(artifacts)} file(s))."
            ],
        }
    elif not norm.get("case_rows"):
        norm["case_rows"] = [
            {
                "id": f"{node['id']}_partial",
                "action": str(node.get("action_id") or node.get("label") or "action"),
                "status": "INCONCLUSIVE",
                "raw_status": "EXCEPTION",
                "source": "partial_exception",
                "source_ref": "1",
                "observation": f"Partial evidence preserved after exception: {err_msg}",
            }
        ]

    if not norm.get("artifacts"):
        return "", "", [], {}, "", "", ""

    exec_ch = str((cfg or {}).get("execution_channel") or "physical")
    norm.setdefault("metadata", {})
    norm["metadata"]["variable_provenance"] = prov or {}
    norm["metadata"]["execution_channel"] = exec_ch
    norm["metadata"]["is_synthetic_simulation"] = exec_ch == "synthetic"
    norm["metadata"]["partial_exception"] = True
    norm["metadata"]["exception_error"] = err_msg

    details = norm | {"case_rows": [dict(case) for case in norm.get("case_rows", ())]}
    evidence.populate_observations(details)
    norm["case_rows"] = details["case_rows"]
    run_id = wb._save_run(norm, execution_state="inconclusive")
    attempt_id = str(norm.get("attempt_id") or "")
    step_id = str(norm["case_rows"][0]["id"]) if norm.get("case_rows") else ""
    subj = observations.result_subject(norm, step_id) if (attempt_id and step_id) else ""

    elapsed = _elapsed_ms(started_at, ended_at, active=False) or 0
    diag = _extract_step_diagnostics(report_file, cfg or {}, prov or {}, err_msg, elapsed)
    diag["execution_stage"] = "activity_attempted"
    diag["outcome_status"] = "uncertain_outcome"
    diag["exception_message"] = err_msg
    diag["exception_type"] = err_msg.split(":", 1)[0].strip() if ":" in err_msg else "Exception"
    diag["retry_eligible"] = False
    shot_path = ""
    for index, artifact in enumerate(norm.get("artifacts", ())):
        url = f"/api/capture/{run_id}/{index}"
        if artifact["kind"] == "Screenshot" and not diag["screenshot_url"]:
            diag["screenshot_url"] = url
            shot_path = artifact["path"]
        elif artifact["kind"] == "UI hierarchy" and not diag["ui_hierarchy_url"]:
            diag["ui_hierarchy_url"] = url
        elif artifact["kind"] == "Log" and "gtl" in artifact["name"].lower() and not diag["gtl_log_url"]:
            diag["gtl_log_url"] = url
    return run_id, shot_path, list(norm.get("artifacts") or []), diag, attempt_id, step_id, subj


def _persist_observed_version(node: dict, cfg: dict, dev: dict, serial: str, diag: dict, run_id: str) -> None:
    """Persist trustworthy observed app versions (including VersionMismatchError exits)."""
    obs_ver = str(diag.get("observed_app_version") or "").strip()
    if not obs_ver:
        return
    did = str(node.get("device_id") or cfg.get("device_id") or "").strip()
    app_id = str(cfg.get("id") or node.get("app_id") or "").strip()
    pkg = str(cfg.get("package") or "").strip()
    plat = str(diag.get("platform") or cfg.get("platform") or dev.get("platform") or "").strip().lower()
    obs_src = str(diag.get("observed_app_version_source") or "").strip()
    if not did or not app_id or not plat or not obs_src:
        return
    try:
        from puma_canvas import version_policy
        raw_hw = str(dev.get("hardware_serial") or "").strip()
        if not raw_hw and not version_policy.is_non_hardware_serial(serial):
            raw_hw = str(serial or "").strip()
        with wb.transaction() as db:
            version_policy.record_version_observation(
                db,
                device_id=did,
                epoch_id=str(dev.get("active_epoch_id") or cfg.get("epoch_id") or "").strip(),
                hardware_serial=raw_hw,
                platform=plat,
                host_os=sys.platform,
                app_id=app_id,
                app_name=str(cfg.get("name") or app_id).strip(),
                package_name=pkg,
                observed_version=obs_ver,
                observed_build=str(diag.get("observed_app_build") or "").strip(),
                observation_source=obs_src,
                observation_label=str(diag.get("observation_label") or "").strip(),
                is_os_derived=bool(diag.get("is_os_derived")),
                observed_at=str(diag.get("observed_at_utc") or "").strip(),
                run_id=str(run_id or "").strip(),
            )
    except Exception:
        # Missing table or mock DB must never break result recording.
        pass


def _result_for_execution(node_out, node, cfg, dev, serial, prov, rc, output, elapsed_ms, *,
                          cancelled, termination_reason=""):
    """Interpret and persist the runner's result before making output consumable."""
    from scenario_engine import transport_failure
    norm = None
    report_file = None
    problem = ""
    try:
        reports = evidence.discover(node_out) if node_out.is_dir() else []
        if len(reports) == 1:
            report = reports[0]
            report_file = report / "results.json" if report.is_dir() else report
            norm = evidence.normalize(report, node["app_id"], active={
                "app_name": cfg["name"], "device_model": dev.get("model", ""),
                "serial": serial, "commit": cfg["commit"], "device_id": node["device_id"],
                "device_label": dev.get("alias", ""), "epoch_id": dev.get("active_epoch_id", ""),
            })
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        problem = f"Runner evidence could not be read ({type(exc).__name__})."
    diag = _extract_step_diagnostics(report_file, cfg, prov, output, elapsed_ms)
    diag["termination_reason"] = termination_reason
    if cfg.get("supervised_clock_scope"):
        from .parallel_timing import read_interval
        diag["supervised_interval"] = read_interval(report_file, cfg, diag.get("ledger_integrity") or {})
    cases = (norm or {}).get("case_rows", [])
    diag["transport_failure"] = bool((rc != 0 or not cases) and transport_failure(
        diag["appium_error"], diag["exception_message"], output if not cases else "",
    ))
    if diag["transport_failure"]:
        diag["retry_eligible"] = False
    # Successful Native output is one case from this exact dispatched action.
    # Do not promote an unrelated PASS, or a result with a broken local chain.
    if cfg.get("steps") and cases and not rc and (
        len(cases) != 1 or cases[0].get("id") != f"step-01-{cfg['steps'][0]['action']}"
    ):
        diag["result_conflict"] = "The result is not for the expected action. Inspect the saved files."
    ledger = diag.get("ledger_integrity") or {}
    if ledger.get("present") and ledger.get("valid") is not True:
        diag["result_conflict"] = "The recorded activity log did not pass its integrity check."
    if diag.get("result_conflict"):
        diag.update(retry_eligible=False, reconciliation_reason=diag["result_conflict"])
    verdict, disposition, message = _resolve_runner_outcome(rc, cases, diag, output, cancelled=cancelled)
    if disposition in {"uncertain_outcome", "digest_mismatch"}:
        diag.update(retry_eligible=False, outcome_status=disposition, reconciliation_reason=message)
    elif not diag.get("outcome_status") and disposition:
        diag["outcome_status"] = disposition
    result = _ExecutionResult(verdict, disposition, message, diag)
    raw_meta: dict[str, Any] = {}
    if report_file and report_file.is_file():
        try:
            _rep_obj = json.loads(report_file.read_text(encoding="utf-8", errors="replace"))
            if isinstance(_rep_obj, dict) and isinstance(_rep_obj.get("metadata"), dict):
                raw_meta = dict(_rep_obj["metadata"])
        except (OSError, ValueError, TypeError):
            raw_meta = {}
    if norm is not None and isinstance(norm.get("metadata"), dict):
        for _k, _v in norm["metadata"].items():
            raw_meta.setdefault(_k, _v)
    if raw_meta.get("execution_host_id") or raw_meta.get("payload_sha256"):
        result.remote_meta = {
            "execution_host_id": str(raw_meta.get("execution_host_id") or ""),
            "device_platform": str(raw_meta.get("device_platform") or ""),
            "correlation_id": str(raw_meta.get("correlation_id") or ""),
            "source_occurred_at": str(raw_meta.get("source_occurred_at") or ""),
            "source_finished_at": str(raw_meta.get("source_finished_at") or ""),
            "controller_received_at": str(raw_meta.get("controller_received_at") or ""),
            "source_monotonic_seq": raw_meta.get("source_monotonic_seq"),
            "clock_offset_ms": raw_meta.get("clock_offset_ms"),
            "clock_uncertainty_ms": raw_meta.get("clock_uncertainty_ms"),
            "payload_sha256": str(raw_meta.get("payload_sha256") or ""),
            "remote_pid": raw_meta.get("remote_pid"),
            "controller_pid": raw_meta.get("controller_pid"),
            "host_boot_id": str(raw_meta.get("host_boot_id") or ""),
            "remote_job_id": str(raw_meta.get("remote_job_id") or ""),
            "deduplicated": bool(raw_meta.get("deduplicated")),
            "verified_artifacts": list(raw_meta.get("verified_artifacts") or []),
            "is_synthetic_simulation": bool(raw_meta.get("is_synthetic_simulation")),
        }
    if norm is not None:
        try:
            nmeta = norm.setdefault("metadata", {})
            nmeta["variable_provenance"] = prov
            exec_ch = str(cfg.get("execution_channel") or "physical")
            nmeta["execution_channel"] = exec_ch
            nmeta["is_synthetic_simulation"] = exec_ch == "synthetic"
            if diag.get("platform"):
                nmeta["platform"] = diag["platform"]
                nmeta["device_platform"] = diag["platform"]
                norm["platform"] = diag["platform"]
            if diag.get("device_os_version"):
                nmeta["device_os_version"] = diag["device_os_version"]
                nmeta["os_version"] = diag["device_os_version"]
                norm["os_version"] = diag["device_os_version"]
            if diag.get("device_os_version_source"):
                nmeta["device_os_version_source"] = diag["device_os_version_source"]
            if diag.get("observed_app_version") is not None:
                nmeta["observed_app_version"] = diag["observed_app_version"]
                norm["app_version"] = diag["observed_app_version"]
            if diag.get("observed_app_build"):
                nmeta["observed_app_build"] = diag["observed_app_build"]
                norm["app_build"] = diag["observed_app_build"]
            if diag.get("observed_app_version_source"):
                nmeta["observed_app_version_source"] = diag["observed_app_version_source"]
            if diag.get("observed_at_utc"):
                nmeta["observed_at_utc"] = diag["observed_at_utc"]
            if diag.get("version_decision_mode"):
                nmeta["version_decision_mode"] = diag["version_decision_mode"]
            if diag.get("observation_label"):
                nmeta["observation_label"] = diag["observation_label"]
            if "is_os_derived" in diag:
                nmeta["is_os_derived"] = bool(diag["is_os_derived"])
            if diag.get("remembered_exception_id"):
                nmeta["remembered_exception_id"] = diag["remembered_exception_id"]
            if diag.get("parent_scenario_run_id"):
                nmeta["parent_scenario_run_id"] = diag["parent_scenario_run_id"]
            if isinstance(diag.get("version_decision"), dict) and diag["version_decision"]:
                nmeta["version_decision"] = dict(diag["version_decision"])
            if diag.get("platform") == "ios":
                nmeta["android_release"] = ""
                norm["android"] = ""
            details = norm | {"case_rows": [dict(case) for case in cases]}
            evidence.populate_observations(details)
            execution_state = "completed" if verdict == "passed" else verdict
            result.run_id = wb._save_run(norm, execution_state=execution_state)
            result.attempt_id = norm.get("attempt_id", "")
            cases = details["case_rows"]
        except (OSError, sqlite3.Error, ValueError, TypeError, AttributeError) as exc:
            problem = f"Runner evidence could not be published ({type(exc).__name__})."
    _persist_observed_version(node, cfg, dev, serial, diag, result.run_id)
    if problem:
        diag.update(exception_message=problem, reconciliation_reason=problem, retry_eligible=False)
        if verdict != "cancelled":
            result.verdict, result.disposition, result.message = "inconclusive", "uncertain_outcome", problem
        return result
    if result.attempt_id and len(cases) == 1:
        case = cases[0]
        result.verification_step_id = case["id"]
        result.verification_subject_sha256 = observations.result_subject(norm, case["id"])
        result.returned = (case.get("recorded_details") or {}).get("returned")
    if result.run_id:
        for index, artifact in enumerate(norm.get("artifacts", ())):
            url = f"/api/capture/{result.run_id}/{index}"
            if artifact["kind"] == "Screenshot" and not diag["screenshot_url"]:
                diag["screenshot_url"], result.screenshot_path = url, artifact["path"]
            elif artifact["kind"] == "UI hierarchy" and not diag["ui_hierarchy_url"]:
                diag["ui_hierarchy_url"] = url
            elif artifact["kind"] == "Log" and "gtl" in artifact["name"].lower() and not diag["gtl_log_url"]:
                diag["gtl_log_url"] = url
    return result
