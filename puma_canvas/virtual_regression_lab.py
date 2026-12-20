"""Local autonomous virtual regression lab harness for PUMA Canvas Farm.

Executes repeatable virtual-device regression cycles against injectable hooks
or live isolated AVDs, classifies failures into a fixed 7-value taxonomy, and
emits concise machine-readable JSON reports (``virtual_regression_report.json``).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
import json
from pathlib import Path
import time
from typing import Any


FAILURE_TAXONOMY: tuple[str, ...] = (
    "emulator_failure",
    "appium_failure",
    "upstream_puma_failure",
    "app_compatibility_failure",
    "canvas_execution_failure",
    "journal_persistence_failure",
    "environmental_failure",
)

_STAGE_TO_DEFAULT_CATEGORY: dict[str, str] = {
    "restore_baseline": "emulator_failure",
    "wait_boot_readiness": "emulator_failure",
    "verify_appium_session": "appium_failure",
    "execute_scenario": "canvas_execution_failure",
    "verify_journal": "journal_persistence_failure",
    "export_dataset": "journal_persistence_failure",
    "restore_baseline_post": "emulator_failure",
}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def classify_failure(
    stage: str,
    error_text: str,
    metadata: dict[str, Any] | None = None,
) -> str:
    """Classify a regression lab failure into one of the 7 taxonomy values."""
    meta = metadata if isinstance(metadata, dict) else {}
    explicit = str(meta.get("failure_category") or "").strip().lower()
    if explicit in FAILURE_TAXONOMY:
        return explicit

    stage_low = str(stage or "").strip().lower()
    text_low = str(error_text or "").strip().lower()
    combined = f"{stage_low} {text_low}"

    # 1. App compatibility signals (package pins, missing APKs, version drift).
    if any(
        tok in combined
        for tok in (
            "app_compatibility",
            "version mismatch",
            "version difference",
            "pin mismatch",
            "incompatible app",
            "unsupported app",
            "package not installed",
            "install_failed",
            "minsdkversion",
            "activity not found",
            "unable to resolve intent",
        )
    ):
        return "app_compatibility_failure"

    # 2. Upstream PUMA library / GTL / selector contract signals.
    if any(
        tok in combined
        for tok in (
            "upstream_puma",
            "pumapy",
            "puma_gtl",
            "action_catalog",
            "upstream",
            "xpath",
            "selector not found",
            "ui element not found",
            "gtl contract",
        )
    ):
        return "upstream_puma_failure"

    # 3. Journal persistence / reconciliation / ledger / export signals.
    if any(
        tok in combined
        for tok in (
            "journal_persistence",
            "journal",
            "sqlite",
            "database is locked",
            "ledger_hash",
            "reconcil",
            "evidence_ref",
            "integrity check",
            "export_dataset",
            "corrupt export",
            "xlsx",
        )
    ):
        return "journal_persistence_failure"

    # 4. Environmental / host resource / OS constraints.
    if any(
        tok in combined
        for tok in (
            "environmental",
            "out of memory",
            "insufficient available host ram",
            "insufficient ram",
            "cannot allocate memory",
            "paging file",
            "disk full",
            "no space left",
            "permission denied",
            "address already in use",
            "port_in_use",
            "whpx",
            "hyper-v",
            "virtualisation",
            "virtualization",
            "acceleration",
            "network unreachable",
            "dns",
            "host resource",
        )
    ):
        return "environmental_failure"

    # 5. Appium / WebDriver / UiAutomator2 signals.
    if any(
        tok in combined
        for tok in (
            "appium",
            "uiautomator2",
            "webdriver",
            "session not created",
            "chromedriver",
            "instrumentation process",
            "invalid session id",
            "could not proxy",
            "127.0.0.1:47",
            "/wd/hub",
        )
    ):
        return "appium_failure"

    # 6. Emulator / AVD / snapshot / ADB signals.
    if any(
        tok in combined
        for tok in (
            "emulator",
            "avd",
            "qemu",
            "sys.boot_completed",
            "snapshot",
            "adb emu",
            "device offline",
            "device not found",
            "no devices/emulators",
            "adb_responsive",
            "boot timeout",
            "did not finish booting",
        )
    ):
        return "emulator_failure"

    # 7. Canvas execution signals or stage-based fallback.
    if any(
        tok in combined
        for tok in (
            "canvas_execution",
            "canvas",
            "scenario",
            "workflow",
            "step_id",
            "node_id",
            "plan validation",
        )
    ):
        return "canvas_execution_failure"

    return _STAGE_TO_DEFAULT_CATEGORY.get(stage_low, "canvas_execution_failure")


def _default_noop(_ctx: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True}


def run_regression_lab(
    *,
    iterations: int = 10,
    avd_name: str = "",
    serial: str = "",
    appium_port: int | None = None,
    baseline_snapshot: str = "clean_baseline",
    environment_kind: str = "virtual",
    restore_baseline_fn: Callable[[dict[str, Any]], Any] | None = None,
    wait_ready_fn: Callable[[dict[str, Any]], Any] | None = None,
    verify_appium_fn: Callable[[dict[str, Any]], Any] | None = None,
    run_scenario_fn: Callable[[dict[str, Any]], Any] | None = None,
    verify_journal_fn: Callable[[dict[str, Any]], Any] | None = None,
    export_dataset_fn: Callable[[dict[str, Any]], Any] | None = None,
    cleanup_restore_fn: Callable[[dict[str, Any]], Any] | None = None,
    output_path: str | Path | None = None,
    stop_on_failure: bool = False,
) -> dict[str, Any]:
    """Run repeatable virtual regression cycles and emit a structured JSON report.

    Pipeline per iteration:
      restore_baseline -> wait_boot_readiness -> verify_appium_session
      -> execute_scenario -> verify_journal -> export_dataset -> restore_baseline_post
    """
    count = int(iterations)
    if count < 1 or count > 500:
        raise ValueError("iterations must be between 1 and 500.")

    restore_fn = restore_baseline_fn or _default_noop
    ready_fn = wait_ready_fn or _default_noop
    appium_fn = verify_appium_fn or _default_noop
    scenario_fn = run_scenario_fn or _default_noop
    journal_fn = verify_journal_fn or _default_noop
    export_fn = export_dataset_fn or _default_noop
    post_restore_fn = cleanup_restore_fn or restore_fn

    stages: tuple[tuple[str, Callable[[dict[str, Any]], Any]], ...] = (
        ("restore_baseline", restore_fn),
        ("wait_boot_readiness", ready_fn),
        ("verify_appium_session", appium_fn),
        ("execute_scenario", scenario_fn),
        ("verify_journal", journal_fn),
        ("export_dataset", export_fn),
    )

    started_at = _utc_now_iso()
    run_t0 = time.monotonic()
    failure_counts: dict[str, int] = {key: 0 for key in FAILURE_TAXONOMY}
    iteration_results: list[dict[str, Any]] = []
    passed_count = 0
    failed_count = 0

    for idx in range(1, count + 1):
        ctx: dict[str, Any] = {
            "iteration": idx,
            "iterations_total": count,
            "avd_name": avd_name,
            "serial": serial,
            "appium_port": appium_port,
            "baseline_snapshot": baseline_snapshot,
            "environment_kind": environment_kind,
            "artifacts": {},
        }
        iter_t0 = time.monotonic()
        stage_timings_ms: dict[str, float] = {}
        stage_details: dict[str, Any] = {}
        failed_stage = ""
        failure_category = ""
        error_text = ""
        error_meta: dict[str, Any] = {}

        for stage_name, fn in stages:
            st0 = time.monotonic()
            try:
                res = fn(ctx)
                stage_timings_ms[stage_name] = round((time.monotonic() - st0) * 1000.0, 2)
                if isinstance(res, dict):
                    stage_details[stage_name] = res
                    if res.get("ok") is False:
                        failed_stage = stage_name
                        error_text = str(res.get("error") or f"Stage '{stage_name}' returned ok=False.")
                        error_meta = res
                        break
                    ctx["artifacts"][stage_name] = res
            except Exception as exc:
                stage_timings_ms[stage_name] = round((time.monotonic() - st0) * 1000.0, 2)
                failed_stage = stage_name
                error_text = f"{type(exc).__name__}: {exc}"
                extra = getattr(exc, "metadata", None)
                if isinstance(extra, dict):
                    error_meta = extra
                break

        # Always attempt post-iteration baseline restore cleanly.
        post_t0 = time.monotonic()
        try:
            post_res = post_restore_fn(ctx)
            stage_timings_ms["restore_baseline_post"] = round((time.monotonic() - post_t0) * 1000.0, 2)
            if isinstance(post_res, dict):
                stage_details["restore_baseline_post"] = post_res
                if post_res.get("ok") is False and not failed_stage:
                    failed_stage = "restore_baseline_post"
                    error_text = str(post_res.get("error") or "Post-iteration baseline restore returned ok=False.")
                    error_meta = post_res
        except Exception as exc:
            stage_timings_ms["restore_baseline_post"] = round((time.monotonic() - post_t0) * 1000.0, 2)
            if not failed_stage:
                failed_stage = "restore_baseline_post"
                error_text = f"{type(exc).__name__}: {exc}"
                extra = getattr(exc, "metadata", None)
                if isinstance(extra, dict):
                    error_meta = extra

        passed = not failed_stage
        if passed:
            passed_count += 1
        else:
            failed_count += 1
            failure_category = classify_failure(failed_stage, error_text, error_meta)
            failure_counts[failure_category] += 1

        iteration_results.append({
            "iteration": idx,
            "passed": passed,
            "failed_stage": failed_stage,
            "failure_category": failure_category,
            "error": error_text,
            "duration_ms": round((time.monotonic() - iter_t0) * 1000.0, 2),
            "stage_timings_ms": stage_timings_ms,
            "details": stage_details,
        })

        if not passed and stop_on_failure:
            break

    total_duration_ms = round((time.monotonic() - run_t0) * 1000.0, 2)
    completed = len(iteration_results)
    pass_rate = round(passed_count / completed, 4) if completed else 0.0
    avg_ms = round(total_duration_ms / completed, 2) if completed else 0.0

    report: dict[str, Any] = {
        "schema_version": "1.0",
        "lab_name": "PUMA Virtual Regression Lab",
        "environment_kind": environment_kind,
        "avd_name": avd_name,
        "serial": serial,
        "appium_port": appium_port,
        "baseline_snapshot": baseline_snapshot,
        "iterations_requested": count,
        "iterations_completed": completed,
        "passed_count": passed_count,
        "failed_count": failed_count,
        "pass_rate": pass_rate,
        "pass_rate_pct": round(pass_rate * 100.0, 2),
        "total_duration_ms": total_duration_ms,
        "avg_iteration_ms": avg_ms,
        "failure_taxonomy": list(FAILURE_TAXONOMY),
        "failure_counts": failure_counts,
        "iterations": iteration_results,
        "started_at": started_at,
        "finished_at": _utc_now_iso(),
    }

    if output_path is not None:
        out = Path(output_path).expanduser().resolve(strict=False)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2), encoding="utf-8")
        report["report_path"] = str(out)

    return report


__all__ = [
    "FAILURE_TAXONOMY",
    "classify_failure",
    "run_regression_lab",
]
