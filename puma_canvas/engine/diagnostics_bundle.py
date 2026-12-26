"""Playwright Trace Viewer & Appium Inspector Grade Scenario Diagnostics Engine.

Provides:
  - Strict 3-way forensic failure categorization distinguishing:
      1. `automation_failure`      (Appium/ADB/selector/infrastructure fault)
      2. `application_behaviour`   (app UI/permission/login/crash/version drift)
      3. `forensic_interpretation` (artefact absence, unverified persistence, clock skew)
  - Selector diagnostics with fallback locator recommendations
  - Screenshot comparison metadata (before/after SHA-256 & change detection)
  - Step-by-step timing waterfall, retry history, per-device state, & Journal correlation
  - Redacted, SHA-256-verified reproducible failure bundle `.zip` export
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import farm_domain

FAILURE_DOMAINS = (
    "automation_failure",
    "application_behaviour",
    "forensic_interpretation",
    "none",
)

_AUTOMATION_PATTERNS = re.compile(
    r"(no ?such ?element|unable to locate|stale element|webdriver|appium|adb|uiautomator|"
    r"socket hang up|connection refused|session.*terminated|timed ?out waiting for selector|econnrefused)",
    re.IGNORECASE,
)
_APP_BEHAVIOUR_PATTERNS = re.compile(
    r"(permission|denied|login|captcha|checkpoint|crash|anr|stopped responding|unknown state|"
    r"version mismatch|rate limit|blocked|onboarding|popup|interruption|unexpected screen)",
    re.IGNORECASE,
)
_FORENSIC_INTERP_PATTERNS = re.compile(
    r"(artefact|artifact|not recovered|unverified|clock skew|timestamp|wal|sqlite|inconclusive|"
    r"contradicted|expected.*observed|discrepancy|missing record)",
    re.IGNORECASE,
)


def classify_failure_three_way(step_result: dict[str, Any]) -> dict[str, Any]:
    """Classify a step outcome strictly into automation_failure, application_behaviour,
    forensic_interpretation, or none.

    Crucially, an automation step that `returned` without independent forensic
    verification is tagged with `epistemic_warning` reminding operators that
    execution success does not prove artefact existence.
    """
    state = str((step_result or {}).get("state") or (step_result or {}).get("status") or "").strip().lower()
    verdict = str(
        ((step_result or {}).get("review") or {}).get("practitioner_review", {}).get("verification_outcome")
        or (step_result or {}).get("practitioner_verdict")
        or ""
    ).strip().lower()
    diag = (step_result or {}).get("diagnostics") if isinstance((step_result or {}).get("diagnostics"), dict) else {}
    msg_blob = " ".join(
        str(x) for x in (
            diag.get("exception_type"),
            diag.get("exception_message"),
            diag.get("reconciliation_reason"),
            (step_result or {}).get("error"),
            (step_result or {}).get("observation"),
            (step_result or {}).get("message"),
        )
        if x
    )

    if verdict in {"contradicted", "inconclusive"} or _FORENSIC_INTERP_PATTERNS.search(msg_blob):
        return {
            "category": "forensic_interpretation",
            "confidence": "high" if verdict in {"contradicted", "inconclusive"} else "medium",
            "rationale": "Discrepancy or uncertainty between executed action and independently observed/recovered forensic evidence.",
            "actionable_next_step": "Inspect extracted database/filesystem artefacts and recorded device clock offset rather than re-running UI automation blindly.",
        }

    if state in {"failed", "error", "timeout", "aborted"}:
        if _APP_BEHAVIOUR_PATTERNS.search(msg_blob):
            return {
                "category": "application_behaviour",
                "confidence": "high",
                "rationale": "Target application state, permission dialog, version drift, or runtime crash prevented completion.",
                "actionable_next_step": "Review before/after screenshots, app version pin, and interruption/permission policy.",
            }
        if _AUTOMATION_PATTERNS.search(msg_blob) or diag.get("selector") or state == "timeout":
            return {
                "category": "automation_failure",
                "confidence": "high",
                "rationale": "Automation transport, Appium session, or UI selector lookup failed.",
                "actionable_next_step": "Inspect selector diagnostics and Appium/ADB health; test fallback accessibility_id or UiSelector.",
            }
        return {
            "category": "automation_failure",
            "confidence": "medium",
            "rationale": "Step failed during automated dispatch without specific application-behaviour signature.",
            "actionable_next_step": "Inspect step log excerpt and screenshots in the reproducible failure bundle.",
        }

    return {
        "category": "none",
        "confidence": "high",
        "rationale": "Automation step did not fail; independent forensic verification remains separate from execution status.",
        "epistemic_warning": (
            "Execution success does not prove that a forensic artefact was created or persisted."
            if verdict != "confirmed" else ""
        ),
    }


def build_selector_diagnostics(step_result: dict[str, Any]) -> dict[str, Any]:
    """Produce Appium Inspector-style selector diagnostics and fallback hints."""
    diag = (step_result or {}).get("diagnostics") if isinstance((step_result or {}).get("diagnostics"), dict) else {}
    selector = str(diag.get("selector") or diag.get("locator") or "").strip()
    strategy = str(diag.get("locator_strategy") or ("xpath" if selector.startswith("//") else ("id" if ":id/" in selector else "unknown")))
    err = str(diag.get("exception_message") or (step_result or {}).get("error") or "")

    recommendations: list[str] = []
    if strategy == "xpath" or "//" in selector:
        recommendations.append("Prefer stable `id` (`resource-id`) or `accessibility_id` (`content-desc`) over brittle XPath.")
    if ":id/" in selector and "not found" in err.lower():
        recommendations.append("Verify APK version pin — resource-id may have changed across app updates or GMS vs AOSP builds.")
    if "stale" in err.lower():
        recommendations.append("Re-query element immediately before interaction after recycler/animation settle.")
    if not recommendations and selector:
        recommendations.append("Capture XML hierarchy snapshot at failure point to validate visible bounds and clickable state.")

    return {
        "has_selector": bool(selector),
        "strategy": strategy,
        "expression": selector,
        "compatibility_adapters_applied": list(diag.get("compatibility_adapters_applied") or []),
        "recommendations": recommendations,
    }


def build_screenshot_comparison(
    before_path: Path | str | None,
    after_path: Path | str | None,
    *,
    allowed_roots: tuple[Path, ...] | None = None,
) -> dict[str, Any]:
    """Compare before/after screenshots safely (SHA-256 hash & byte delta, zero traversal)."""
    def _inspect(raw_p: Path | str | None) -> dict[str, Any] | None:
        if not raw_p:
            return None
        p = Path(raw_p).resolve()
        if allowed_roots:
            if not any(p == r.resolve() or r.resolve() in p.parents for r in allowed_roots):
                return {"available": False, "error": "outside_allowed_roots"}
        if not p.is_file():
            return {"available": False, "error": "missing"}
        data = p.read_bytes()
        return {
            "available": True,
            "filename": p.name,
            "size_bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }

    b_info = _inspect(before_path)
    a_info = _inspect(after_path)
    visual_changed: bool | None = None
    if b_info and a_info and b_info.get("available") and a_info.get("available"):
        visual_changed = b_info["sha256"] != a_info["sha256"]
    return {
        "before": b_info,
        "after": a_info,
        "visual_changed": visual_changed,
    }


def build_execution_diagnostics_trace(
    run_record: dict[str, Any],
    *,
    journal_entries: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Assemble a Playwright Trace Viewer-grade diagnostic trace for a scenario run."""
    run_id = str(run_record.get("id") or "unknown-run")
    raw_nodes = run_record.get("nodes") or {}
    entries_by_node: dict[str, list[str]] = {}
    for je in journal_entries or []:
        nid = str((je or {}).get("node_id") or "")
        jid = str((je or {}).get("id") or "")
        if nid and jid:
            entries_by_node.setdefault(nid, []).append(jid)

    steps_trace: list[dict[str, Any]] = []
    failure_counts = {k: 0 for k in FAILURE_DOMAINS}
    device_states: dict[str, dict[str, Any]] = {}
    total_duration_ms = 0.0

    for idx, (nid, nr) in enumerate(raw_nodes.items(), 1):
        nr = nr if isinstance(nr, dict) else {}
        classification = classify_failure_three_way(nr)
        cat = classification["category"]
        failure_counts[cat] = failure_counts.get(cat, 0) + 1

        timing_raw = nr.get("timing") if isinstance(nr.get("timing"), dict) else {}
        setup_ms = float(timing_raw.get("new_session_ms") or timing_raw.get("setup_ms") or 0.0)
        dispatch_ms = float(timing_raw.get("action_dispatch_ms") or timing_raw.get("dispatch_ms") or 0.0)
        wait_ms = float(timing_raw.get("wait_ms") or 0.0)
        verify_ms = float(timing_raw.get("verify_ms") or 0.0)
        step_total_ms = float(timing_raw.get("total_step_ms") or nr.get("duration_ms") or (setup_ms + dispatch_ms + wait_ms + verify_ms))
        total_duration_ms += step_total_ms

        dev_id = str(nr.get("device_id") or "unassigned")
        dev_stat = device_states.setdefault(dev_id, {"device_id": dev_id, "steps": 0, "failed": 0, "last_state": ""})
        dev_stat["steps"] += 1
        if str(nr.get("state") or "").lower() in {"failed", "error", "timeout"}:
            dev_stat["failed"] += 1
        dev_stat["last_state"] = str(nr.get("state") or "unknown")

        attempts = nr.get("attempts_history") or nr.get("retries") or []
        steps_trace.append({
            "seq": idx,
            "node_id": str(nid),
            "label": str(nr.get("label") or nr.get("action_id") or nid),
            "device_id": dev_id,
            "app_id": str(nr.get("app_id") or ""),
            "action_id": str(nr.get("action_id") or ""),
            "state": str(nr.get("state") or "unknown"),
            "expected_outcome": str((nr.get("expected") or (nr.get("intended_activity") or {}).get("summary") or "")),
            "observed_outcome": str(nr.get("observation") or nr.get("error") or nr.get("message") or ""),
            "failure_classification": classification,
            "selector_diagnostics": build_selector_diagnostics(nr),
            "screenshot_comparison": build_screenshot_comparison(
                nr.get("before_screenshot"),
                nr.get("after_screenshot") or nr.get("screenshot"),
            ),
            "timing_waterfall_ms": {
                "setup_ms": round(setup_ms, 2),
                "dispatch_ms": round(dispatch_ms, 2),
                "wait_ms": round(wait_ms, 2),
                "verify_ms": round(verify_ms, 2),
                "total_ms": round(step_total_ms, 2),
            },
            "retry_count": int(nr.get("attempts") or max(1, len(attempts))) - 1,
            "retry_history": copy.deepcopy(attempts),
            "journal_entry_ids": entries_by_node.get(str(nid), []),
        })

    return {
        "schema_version": "puma-diagnostics-trace-v1",
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "run_id": run_id,
        "run_state": str(run_record.get("state") or "unknown"),
        "scenario_id": str(run_record.get("scenario_id") or ""),
        "scenario_revision": run_record.get("scenario_revision"),
        "total_duration_ms": round(total_duration_ms, 2),
        "failure_summary_three_way": failure_counts,
        "device_execution_states": list(device_states.values()),
        "steps": steps_trace,
        "epistemic_axiom": (
            "Automation execution status, application UI behaviour, and independent forensic "
            "artefact verification are distinct layers. Execution pass does not prove artefact persistence."
        ),
    }


_INLINE_SECRET_RE = re.compile(r"(?i)\b(password|passwd|secret|token|api[_-]?key|passphrase)\s*[:=]\s*\S+")


def _scrub_for_bundle(obj: Any) -> Any:
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if any(tok in str(k).lower() for tok in ("password", "secret", "token", "api_key", "cookie", "passphrase")):
                out[k] = "[REDACTED]"
            else:
                out[k] = _scrub_for_bundle(v)
        return out
    if isinstance(obj, list):
        return [_scrub_for_bundle(x) for x in obj]
    if isinstance(obj, str):
        return _INLINE_SECRET_RE.sub(r"\1=[REDACTED]", obj)
    return obj


def export_reproducible_failure_bundle(
    run_record: dict[str, Any],
    *,
    journal_entries: list[dict[str, Any]] | None = None,
) -> tuple[str, bytes]:
    """Build a redacted, SHA-256-verified reproducible failure bundle `.zip` in memory."""
    trace = _scrub_for_bundle(build_execution_diagnostics_trace(run_record, journal_entries=journal_entries))
    farm_domain.reject_secrets(trace)

    selector_report = {
        "run_id": trace["run_id"],
        "selectors": [
            {
                "node_id": st["node_id"],
                "state": st["state"],
                "failure_category": st["failure_classification"]["category"],
                **st["selector_diagnostics"],
            }
            for st in trace["steps"]
        ],
    }

    epistemic_txt = (
        "PUMA Canvas Reproducible Failure & Diagnostics Bundle\n"
        "=====================================================\n"
        f"Run ID: {trace['run_id']}\n"
        f"Run State: {trace['run_state']}\n"
        f"Generated UTC: {trace['generated_utc']}\n\n"
        "Epistemic Axiom:\n"
        "  1. automation_failure      = Appium/ADB/selector/infrastructure fault.\n"
        "  2. application_behaviour   = Target app UI/permission/version drift or crash.\n"
        "  3. forensic_interpretation = Discrepancy or uncertainty in recovered forensic artefacts.\n"
        "  A successful scenario execution does not prove that a forensic artefact exists\n"
        "  or has been interpreted correctly.\n"
    ).encode("utf-8")

    members: dict[str, bytes] = {
        "trace.json": json.dumps(trace, indent=2, ensure_ascii=False).encode("utf-8"),
        "selector_diagnostics.json": json.dumps(selector_report, indent=2, ensure_ascii=False).encode("utf-8"),
        "EPISTEMIC_NOTICE.txt": epistemic_txt,
    }
    sums_lines = [
        f"{hashlib.sha256(data).hexdigest()}  {name}"
        for name, data in sorted(members.items())
    ]
    members["SHA256SUMS.txt"] = ("\n".join(sums_lines) + "\n").encode("utf-8")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in sorted(members.items()):
            zf.writestr(name, data)

    safe_id = re.sub(r"[^A-Za-z0-9._-]+", "_", str(trace["run_id"]))[:48] or "run"
    return f"puma-diagnostics-{safe_id}.zip", buf.getvalue()
