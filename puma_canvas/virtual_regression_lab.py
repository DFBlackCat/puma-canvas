"""Local autonomous virtual regression lab harness for PUMA Canvas Farm.

Executes repeatable virtual-device regression cycles against injectable hooks
or live isolated AVDs, separates infrastructure vs first-attempt application vs
eventual application success rates, classifies failures into a fixed 7-value
taxonomy, diffs baseline vs candidate reports, and emits JSON and Markdown
summaries.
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


def verify_journal_records(
    ctx: dict[str, Any],
    *,
    expected_manifest: dict[str, Any] | Any = None,
    expected_sha256: str = "",
    previous_epochs: set[str] | list[str] | None = None,
    export_manifest: dict[str, Any] | None = None,
    check_db: bool = True,
    require_lifecycle_events: bool = False,
) -> dict[str, Any]:
    """Perform genuine Journal, manifest-hash, epoch, clock, and outcome verification.

    Never blindly returns ``ok: True``: fails explicitly if a referenced entry
    is missing or failed, if an expected-outcomes manifest hash was tampered
    with, if an ``environment_epoch_id`` was reused across restores, if a clock
    offset was marked stale/copied, or if export synthetic counts conflict.
    """
    issues: list[str] = []
    artifacts = ctx.get("artifacts") if isinstance(ctx.get("artifacts"), dict) else {}
    sc_art = artifacts.get("execute_scenario") if isinstance(artifacts.get("execute_scenario"), dict) else {}
    restore_art = artifacts.get("restore_baseline") if isinstance(artifacts.get("restore_baseline"), dict) else {}

    entry_id = str(sc_art.get("entry_id") or ctx.get("entry_id") or "").strip()
    run_id = str(sc_art.get("run_id") or sc_art.get("scenario_run_id") or ctx.get("run_id") or "").strip()
    prev_ep_set = {str(e).strip() for e in (previous_epochs or ()) if str(e).strip()}

    step_outcomes: dict[str, int] = {"succeeded": 0, "failed": 0, "not_attempted": 0}
    verified_entry: dict[str, Any] | None = None
    lifecycle_events: list[dict[str, Any]] = []
    observed_epoch = str(
        restore_art.get("environment_epoch_id")
        or sc_art.get("environment_epoch_id")
        or ctx.get("environment_epoch_id")
        or ""
    ).strip()

    # 1. Check epoch reuse across iterations / snapshot restores.
    if observed_epoch and observed_epoch in prev_ep_set:
        issues.append(f"Reused environment_epoch_id {observed_epoch!r} detected after snapshot restore.")

    # 2. Check stale / copied clock offset markers.
    if restore_art.get("copied_clock_offset") is True or restore_art.get("stale_clock_offset") is True:
        issues.append("Stale copied clock_offset_ms detected after snapshot restore.")

    # 3. Verify explicit step outcome passed by execute_scenario.
    sc_outcome = str(sc_art.get("activity_outcome") or sc_art.get("outcome") or sc_art.get("state") or "").strip().lower()
    if sc_art.get("ok") is False or sc_outcome in {"failed", "error", "negative_control_violated"}:
        step_outcomes["failed"] += 1
        issues.append(f"Scenario step reported failed outcome ({sc_outcome or 'ok=False'}).")
    elif sc_outcome in {"not_attempted", "skipped", "pending", "cancelled"} or sc_art.get("attempted") is False:
        step_outcomes["not_attempted"] += 1
        issues.append(f"Scenario step was not attempted ({sc_outcome or 'attempted=False'}).")

    # 4. Query SQLite journal_store when requested and available.
    if check_db and (entry_id or run_id):
        import journal_store as js
        import workbench as wb

        if entry_id:
            with wb.transaction() as db:
                row = db.execute(
                    "SELECT id, seq, run_outcome, practitioner_outcome, device_epoch_id, parameters_json "
                    "FROM journal_entries WHERE id = ?",
                    (entry_id,),
                ).fetchone()
            if row is None:
                issues.append(f"Journal entry '{entry_id}' missing from SQLite.")
            else:
                row_dict = dict(row)
                params = json.loads(row_dict.get("parameters_json") or "{}")
                prov_dims = params.get("provenance_dimensions") if isinstance(params.get("provenance_dimensions"), dict) else {}
                dev_snap = params.get("device_snapshot") if isinstance(params.get("device_snapshot"), dict) else {}
                row_outcome = str(row_dict.get("run_outcome") or "").strip().lower()
                row_env = str(
                    prov_dims.get("device_environment")
                    or dev_snap.get("device_environment")
                    or params.get("device_environment")
                    or params.get("environment_kind")
                    or ""
                ).strip().lower()
                row_serial = str(
                    params.get("device_serial")
                    or dev_snap.get("serial")
                    or params.get("serial")
                    or ""
                ).strip().lower()
                row_epoch = str(row_dict.get("device_epoch_id") or "").strip()
                if not observed_epoch and row_epoch:
                    observed_epoch = row_epoch
                    if observed_epoch in prev_ep_set:
                        issues.append(f"Reused environment_epoch_id {observed_epoch!r} detected on Journal entry '{entry_id}'.")
                verified_entry = {
                    "id": str(row_dict["id"]),
                    "seq": int(row_dict["seq"]),
                    "run_outcome": row_outcome,
                    "practitioner_outcome": str(row_dict.get("practitioner_outcome") or ""),
                    "device_environment": row_env,
                    "device_epoch_id": row_epoch,
                }
                if row_serial.startswith("emulator-") and row_env == "physical":
                    issues.append(f"Journal entry '{entry_id}' mislabelled emulator serial as physical.")
                expected_env = str(ctx.get("environment_kind") or "").strip().lower()
                if expected_env and row_env and row_env != expected_env:
                    issues.append(
                        f"Journal entry '{entry_id}' device_environment {row_env!r} != expected {expected_env!r}."
                    )
                if row_outcome in {"failed", "error", "negative_control_violated"}:
                    step_outcomes["failed"] += 1
                    issues.append(f"Journal entry '{entry_id}' recorded failure (run_outcome={row_outcome!r}).")
                elif row_outcome in {"not_attempted", "skipped", "pending", "cancelled"}:
                    step_outcomes["not_attempted"] += 1
                    issues.append(f"Journal entry '{entry_id}' was not attempted (run_outcome={row_outcome!r}).")
                else:
                    step_outcomes["succeeded"] += 1

        if run_id:
            lifecycle_events = js.list_environment_lifecycle_events(run_id=run_id)
            if require_lifecycle_events and not lifecycle_events:
                issues.append(f"No environment lifecycle events recorded for run '{run_id}'.")
            restore_epochs: set[str] = set(prev_ep_set)
            for ev in lifecycle_events:
                if ev.get("event_type") == "snapshot_restored":
                    ep = str(ev.get("environment_epoch_id") or "").strip()
                    if not ep:
                        issues.append("snapshot_restored lifecycle event missing environment_epoch_id.")
                    elif ep in restore_epochs:
                        issues.append(f"snapshot_restored lifecycle event reused epoch {ep!r}.")
                    else:
                        restore_epochs.add(ep)
                        if not observed_epoch:
                            observed_epoch = ep
            if expected_manifest is None:
                attached_eo = js.get_expected_outcomes(run_id)
                if isinstance(attached_eo, dict) and attached_eo.get("expected_outcomes_json"):
                    expected_manifest = attached_eo["expected_outcomes_json"]
                    if not expected_sha256:
                        expected_sha256 = str(attached_eo.get("manifest_sha256") or "")
    elif not entry_id and not run_id and expected_manifest is None and export_manifest is None:
        issues.append("No Journal entry_id, run_id, expected_manifest, or export_manifest provided for verification.")

    # 5. Verify hash-locked expected outcomes manifest integrity.
    manifest_integrity: dict[str, Any] | None = None
    if expected_manifest is not None:
        from puma_canvas.expected_outcomes import verify_manifest_integrity

        if isinstance(expected_manifest, (str, Path)):
            manifest_obj = json.loads(Path(expected_manifest).read_text(encoding="utf-8"))
        elif isinstance(expected_manifest, dict):
            manifest_obj = expected_manifest
        elif hasattr(expected_manifest, "to_dict"):
            manifest_obj = expected_manifest.to_dict()
        else:
            manifest_obj = None
        lock_sha = str(expected_sha256 or (manifest_obj.get("manifest_sha256") if isinstance(manifest_obj, dict) else "") or "").strip()
        manifest_integrity = verify_manifest_integrity(manifest_obj, lock_sha, raise_on_mismatch=False)
        if not manifest_integrity.get("ok"):
            issues.append(str(manifest_integrity.get("reason") or "Expected-outcomes manifest integrity verification failed."))

    # 6. Verify exported bundle manifest synthetic entry counters if supplied.
    export_summary: dict[str, Any] | None = None
    if isinstance(export_manifest, dict):
        has_syn = export_manifest.get("has_synthetic_entries")
        syn_cnt = export_manifest.get("synthetic_entry_count")
        if has_syn is not None and syn_cnt is not None:
            if bool(has_syn) != (int(syn_cnt) > 0):
                issues.append(
                    f"Export manifest mismatch: has_synthetic_entries={has_syn!r} vs synthetic_entry_count={syn_cnt!r}."
                )
        export_summary = {
            "has_synthetic_entries": bool(has_syn) if has_syn is not None else None,
            "synthetic_entry_count": int(syn_cnt) if isinstance(syn_cnt, int) and not isinstance(syn_cnt, bool) else None,
        }

    ok = len(issues) == 0
    result: dict[str, Any] = {
        "ok": ok,
        "verified": ok,
        "reconciled": ok,
        "issues": issues,
        "entry_id": entry_id,
        "run_id": run_id,
        "environment_epoch_id": observed_epoch,
        "lifecycle_event_count": len(lifecycle_events),
        "step_outcomes": step_outcomes,
        **({"entry": verified_entry} if verified_entry is not None else {}),
        **({"manifest_integrity": manifest_integrity} if manifest_integrity is not None else {}),
        **({"export_summary": export_summary} if export_summary is not None else {}),
    }
    if not ok:
        result["error"] = "; ".join(issues)
        result["failure_category"] = "journal_persistence_failure"
    return result


def _rate(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 4) if denominator > 0 else 0.0


def _collect_str_list(value: Any) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        cleaned = value.strip()
        return [cleaned] if cleaned else []
    if isinstance(value, (list, tuple, set)):
        return [str(x).strip() for x in value if str(x).strip()]
    return [str(value).strip()]


def _collect_interventions(value: Any) -> list[str]:
    if not value:
        return []
    if isinstance(value, int) and not isinstance(value, bool):
        return [f"intervention_{i + 1}" for i in range(max(0, value))]
    return _collect_str_list(value)


def run_regression_lab(
    *,
    iterations: int = 10,
    avd_name: str = "",
    serial: str = "",
    appium_port: int | None = None,
    baseline_snapshot: str = "clean_baseline",
    environment_kind: str = "virtual",
    environment_revision: str = "",
    app_version: str = "",
    puma_version: str = "",
    canvas_version: str = "",
    scenario_revision: str = "",
    intended_action: str = "",
    max_app_attempts: int = 1,
    restore_baseline_fn: Callable[[dict[str, Any]], Any] | None = None,
    wait_ready_fn: Callable[[dict[str, Any]], Any] | None = None,
    verify_appium_fn: Callable[[dict[str, Any]], Any] | None = None,
    run_scenario_fn: Callable[[dict[str, Any]], Any] | None = None,
    verify_journal_fn: Callable[[dict[str, Any]], Any] | None = None,
    export_dataset_fn: Callable[[dict[str, Any]], Any] | None = None,
    cleanup_restore_fn: Callable[[dict[str, Any]], Any] | None = None,
    output_path: str | Path | None = None,
    output_markdown_path: str | Path | None = None,
    stop_on_failure: bool = False,
) -> dict[str, Any]:
    """Run repeatable virtual regression cycles and emit a structured JSON report.

    Pipeline per iteration:
      restore_baseline -> wait_boot_readiness -> verify_appium_session
      -> execute_scenario (up to ``max_app_attempts``) -> verify_journal
      -> export_dataset -> restore_baseline_post

    Separates:
      - ``infrastructure_success_rate``
      - ``first_attempt_application_success_rate`` (retries never count as first-attempt)
      - ``eventual_application_success_rate``
    """
    count = int(iterations)
    if count < 1 or count > 500:
        raise ValueError("iterations must be between 1 and 500.")
    app_attempt_limit = max(1, min(10, int(max_app_attempts or 1)))

    restore_fn = restore_baseline_fn or _default_noop
    ready_fn = wait_ready_fn or _default_noop
    appium_fn = verify_appium_fn or _default_noop
    scenario_fn = run_scenario_fn or _default_noop
    journal_fn = verify_journal_fn or _default_noop
    export_fn = export_dataset_fn or _default_noop
    post_restore_fn = cleanup_restore_fn or restore_fn

    pre_stages: tuple[tuple[str, Callable[[dict[str, Any]], Any]], ...] = (
        ("restore_baseline", restore_fn),
        ("wait_boot_readiness", ready_fn),
        ("verify_appium_session", appium_fn),
    )
    post_stages: tuple[tuple[str, Callable[[dict[str, Any]], Any]], ...] = (
        ("verify_journal", journal_fn),
        ("export_dataset", export_fn),
    )

    started_at = _utc_now_iso()
    run_t0 = time.monotonic()
    failure_counts: dict[str, int] = {key: 0 for key in FAILURE_TAXONOMY}
    iteration_results: list[dict[str, Any]] = []
    passed_count = 0
    failed_count = 0
    infra_passed_count = 0
    app_attempted_count = 0
    first_attempt_app_passed = 0
    eventual_app_passed = 0
    total_recovery_interventions = 0
    adapters_seen: set[str] = set()

    for idx in range(1, count + 1):
        ctx: dict[str, Any] = {
            "iteration": idx,
            "iterations_total": count,
            "avd_name": avd_name,
            "serial": serial,
            "appium_port": appium_port,
            "baseline_snapshot": baseline_snapshot,
            "environment_kind": environment_kind,
            "environment_revision": environment_revision,
            "app_version": app_version,
            "puma_version": puma_version,
            "canvas_version": canvas_version,
            "scenario_revision": scenario_revision,
            "intended_action": intended_action,
            "attempt": 1,
            "artifacts": {},
        }
        iter_t0 = time.monotonic()
        stage_timings_ms: dict[str, float] = {}
        stage_details: dict[str, Any] = {}
        failed_stage = ""
        failure_category = ""
        error_text = ""
        error_meta: dict[str, Any] = {}

        infra_ok = True
        app_attempted = False
        app_attempts = 0
        first_attempt_ok: bool | None = None
        eventual_ok: bool | None = None
        iter_adapters: list[str] = []
        iter_interventions: list[str] = []
        iter_intended_action = intended_action
        iter_actual_result = ""
        iter_evidence: list[Any] = []
        iter_app_version = app_version
        iter_env_rev = environment_revision
        iter_puma_ver = puma_version
        iter_canvas_ver = canvas_version
        iter_scenario_rev = scenario_revision

        def _absorb_meta(res_dict: dict[str, Any]) -> None:
            nonlocal iter_intended_action, iter_actual_result, iter_app_version
            nonlocal iter_env_rev, iter_puma_ver, iter_canvas_ver, iter_scenario_rev
            if res_dict.get("intended_action"):
                iter_intended_action = str(res_dict["intended_action"])
            if res_dict.get("actual_result") is not None and res_dict.get("actual_result") != "":
                iter_actual_result = str(res_dict["actual_result"])
            if res_dict.get("app_version"):
                iter_app_version = str(res_dict["app_version"])
            if res_dict.get("environment_revision"):
                iter_env_rev = str(res_dict["environment_revision"])
            if res_dict.get("puma_version"):
                iter_puma_ver = str(res_dict["puma_version"])
            if res_dict.get("canvas_version"):
                iter_canvas_ver = str(res_dict["canvas_version"])
            if res_dict.get("scenario_revision"):
                iter_scenario_rev = str(res_dict["scenario_revision"])
            for ad in _collect_str_list(res_dict.get("compatibility_adapters_applied")):
                if ad not in iter_adapters:
                    iter_adapters.append(ad)
            for iv in _collect_interventions(res_dict.get("recovery_interventions")):
                iter_interventions.append(iv)
            ev = res_dict.get("evidence")
            if isinstance(ev, list):
                iter_evidence.extend(ev)
            elif ev is not None and ev != "":
                iter_evidence.append(ev)

        # 1. Pre-scenario infrastructure stages.
        for stage_name, fn in pre_stages:
            st0 = time.monotonic()
            try:
                res = fn(ctx)
                stage_timings_ms[stage_name] = round((time.monotonic() - st0) * 1000.0, 2)
                if isinstance(res, dict):
                    stage_details[stage_name] = res
                    _absorb_meta(res)
                    if res.get("ok") is False:
                        failed_stage = stage_name
                        infra_ok = False
                        error_text = str(res.get("error") or f"Stage '{stage_name}' returned ok=False.")
                        error_meta = res
                        break
                    ctx["artifacts"][stage_name] = res
            except Exception as exc:
                stage_timings_ms[stage_name] = round((time.monotonic() - st0) * 1000.0, 2)
                failed_stage = stage_name
                infra_ok = False
                error_text = f"{type(exc).__name__}: {exc}"
                extra = getattr(exc, "metadata", None)
                if isinstance(extra, dict):
                    error_meta = extra
                break

        # 2. Application execution stage (with explicit attempt separation).
        if not failed_stage:
            app_attempted = True
            sc_t0 = time.monotonic()
            last_err = ""
            last_meta: dict[str, Any] = {}
            last_res: dict[str, Any] | None = None
            for att in range(1, app_attempt_limit + 1):
                ctx["attempt"] = att
                app_attempts = att
                try:
                    res = scenario_fn(ctx)
                    if isinstance(res, dict):
                        last_res = res
                        _absorb_meta(res)
                        if res.get("attempts") is not None:
                            try:
                                reported_attempts = int(res["attempts"])
                                if reported_attempts > app_attempts:
                                    app_attempts = reported_attempts
                            except (TypeError, ValueError):
                                pass
                        if res.get("ok") is False:
                            last_err = str(res.get("error") or "Stage 'execute_scenario' returned ok=False.")
                            last_meta = res
                            if att == 1:
                                first_attempt_ok = False
                            if att < app_attempt_limit:
                                iter_interventions.append(f"app_retry_after_attempt_{att}")
                                continue
                            break
                        # Passed!
                        if att == 1:
                            explicit_first = res.get("first_attempt_passed")
                            if isinstance(explicit_first, bool):
                                first_attempt_ok = explicit_first
                            elif app_attempts > 1:
                                # Self-reported retries never count as first-attempt success.
                                first_attempt_ok = False
                            else:
                                first_attempt_ok = True
                        eventual_ok = True
                        last_err = ""
                        ctx["artifacts"]["execute_scenario"] = res
                        if not iter_actual_result:
                            iter_actual_result = "passed"
                        break
                    else:
                        if att == 1:
                            first_attempt_ok = True
                        eventual_ok = True
                        last_err = ""
                        if not iter_actual_result:
                            iter_actual_result = "passed"
                        break
                except Exception as exc:
                    last_err = f"{type(exc).__name__}: {exc}"
                    extra = getattr(exc, "metadata", None)
                    last_meta = extra if isinstance(extra, dict) else {}
                    if att == 1:
                        first_attempt_ok = False
                    if att < app_attempt_limit:
                        iter_interventions.append(f"app_retry_after_attempt_{att}")
                        continue
                    break

            stage_timings_ms["execute_scenario"] = round((time.monotonic() - sc_t0) * 1000.0, 2)
            if last_res is not None:
                stage_details["execute_scenario"] = last_res
            if eventual_ok is not True:
                eventual_ok = False
                failed_stage = "execute_scenario"
                error_text = last_err or "Stage 'execute_scenario' failed."
                error_meta = last_meta
                if not iter_actual_result:
                    iter_actual_result = f"failed: {error_text[:160]}"

        # 3. Post-scenario infrastructure stages.
        if not failed_stage:
            for stage_name, fn in post_stages:
                st0 = time.monotonic()
                try:
                    res = fn(ctx)
                    stage_timings_ms[stage_name] = round((time.monotonic() - st0) * 1000.0, 2)
                    if isinstance(res, dict):
                        stage_details[stage_name] = res
                        _absorb_meta(res)
                        if res.get("ok") is False:
                            failed_stage = stage_name
                            infra_ok = False
                            error_text = str(res.get("error") or f"Stage '{stage_name}' returned ok=False.")
                            error_meta = res
                            break
                        ctx["artifacts"][stage_name] = res
                except Exception as exc:
                    stage_timings_ms[stage_name] = round((time.monotonic() - st0) * 1000.0, 2)
                    failed_stage = stage_name
                    infra_ok = False
                    error_text = f"{type(exc).__name__}: {exc}"
                    extra = getattr(exc, "metadata", None)
                    if isinstance(extra, dict):
                        error_meta = extra
                    break

        # 4. Always attempt post-iteration baseline restore cleanly.
        post_t0 = time.monotonic()
        try:
            post_res = post_restore_fn(ctx)
            stage_timings_ms["restore_baseline_post"] = round((time.monotonic() - post_t0) * 1000.0, 2)
            if isinstance(post_res, dict):
                stage_details["restore_baseline_post"] = post_res
                _absorb_meta(post_res)
                if post_res.get("ok") is False:
                    infra_ok = False
                    if not failed_stage:
                        failed_stage = "restore_baseline_post"
                        error_text = str(post_res.get("error") or "Post-iteration baseline restore returned ok=False.")
                        error_meta = post_res
        except Exception as exc:
            stage_timings_ms["restore_baseline_post"] = round((time.monotonic() - post_t0) * 1000.0, 2)
            infra_ok = False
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

        if infra_ok:
            infra_passed_count += 1
        if app_attempted:
            app_attempted_count += 1
            if first_attempt_ok is True:
                first_attempt_app_passed += 1
            if eventual_ok is True:
                eventual_app_passed += 1
        total_recovery_interventions += len(iter_interventions)
        adapters_seen.update(iter_adapters)

        iteration_results.append({
            "iteration": idx,
            "passed": passed,
            "infra_passed": infra_ok,
            "app_attempted": app_attempted,
            "first_attempt_passed": first_attempt_ok,
            "eventual_passed": eventual_ok,
            "attempts": app_attempts,
            "failed_stage": failed_stage,
            "failure_category": failure_category,
            "failure_classification": failure_category,
            "error": error_text,
            "environment_revision": iter_env_rev,
            "app_version": iter_app_version,
            "puma_version": iter_puma_ver,
            "canvas_version": iter_canvas_ver,
            "scenario_revision": iter_scenario_rev,
            "intended_action": iter_intended_action,
            "actual_result": iter_actual_result or ("passed" if passed else "failed"),
            "evidence": iter_evidence,
            "recovery_interventions": iter_interventions,
            "recovery_intervention_count": len(iter_interventions),
            "compatibility_adapters_applied": iter_adapters,
            "duration_ms": round((time.monotonic() - iter_t0) * 1000.0, 2),
            "stage_timings_ms": stage_timings_ms,
            "details": stage_details,
        })

        if not passed and stop_on_failure:
            break

    total_duration_ms = round((time.monotonic() - run_t0) * 1000.0, 2)
    completed = len(iteration_results)
    pass_rate = _rate(passed_count, completed)
    infra_rate = _rate(infra_passed_count, completed)
    first_app_rate = _rate(first_attempt_app_passed, app_attempted_count)
    eventual_app_rate = _rate(eventual_app_passed, app_attempted_count)
    avg_ms = round(total_duration_ms / completed, 2) if completed else 0.0

    report: dict[str, Any] = {
        "schema_version": "1.1",
        "lab_name": "PUMA Virtual Regression Lab",
        "environment_kind": environment_kind,
        "environment_revision": environment_revision,
        "avd_name": avd_name,
        "serial": serial,
        "appium_port": appium_port,
        "baseline_snapshot": baseline_snapshot,
        "app_version": app_version,
        "puma_version": puma_version,
        "canvas_version": canvas_version,
        "scenario_revision": scenario_revision,
        "intended_action": intended_action,
        "max_app_attempts": app_attempt_limit,
        "iterations_requested": count,
        "iterations_completed": completed,
        "passed_count": passed_count,
        "failed_count": failed_count,
        "pass_rate": pass_rate,
        "pass_rate_pct": round(pass_rate * 100.0, 2),
        "infrastructure_passed_count": infra_passed_count,
        "infrastructure_success_rate": infra_rate,
        "infrastructure_success_rate_pct": round(infra_rate * 100.0, 2),
        "application_attempted_count": app_attempted_count,
        "first_attempt_app_passed_count": first_attempt_app_passed,
        "first_attempt_application_success_rate": first_app_rate,
        "first_attempt_application_success_rate_pct": round(first_app_rate * 100.0, 2),
        "eventual_app_passed_count": eventual_app_passed,
        "eventual_application_success_rate": eventual_app_rate,
        "eventual_application_success_rate_pct": round(eventual_app_rate * 100.0, 2),
        "total_recovery_interventions": total_recovery_interventions,
        "compatibility_adapters_applied": sorted(adapters_seen),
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

    if output_markdown_path is not None:
        md_out = Path(output_markdown_path).expanduser().resolve(strict=False)
        md_out.parent.mkdir(parents=True, exist_ok=True)
        md_out.write_text(render_markdown_report(report), encoding="utf-8")
        report["markdown_report_path"] = str(md_out)

    return report


def diff_regression_reports(
    baseline_report: dict[str, Any],
    candidate_report: dict[str, Any],
) -> dict[str, Any]:
    """Compare baseline and candidate regression reports to detect regressions."""
    if not isinstance(baseline_report, dict) or not isinstance(candidate_report, dict):
        raise ValueError("Both baseline_report and candidate_report must be dicts.")

    version_fields = (
        "puma_version",
        "app_version",
        "canvas_version",
        "environment_revision",
        "scenario_revision",
        "baseline_snapshot",
        "avd_name",
        "environment_kind",
    )
    version_changes: dict[str, dict[str, Any]] = {}
    for field in version_fields:
        b_val = str(baseline_report.get(field) or "")
        c_val = str(candidate_report.get(field) or "")
        if b_val != c_val:
            version_changes[field] = {"baseline": b_val, "candidate": c_val}

    rate_fields = (
        ("pass_rate", "Overall pass rate"),
        ("infrastructure_success_rate", "Infrastructure success rate"),
        ("first_attempt_application_success_rate", "First-attempt application success rate"),
        ("eventual_application_success_rate", "Eventual application success rate"),
    )
    metric_deltas: dict[str, dict[str, Any]] = {}
    regressions: list[dict[str, Any]] = []
    improvements: list[dict[str, Any]] = []

    for key, label in rate_fields:
        b_raw = baseline_report.get(key) if key in baseline_report else baseline_report.get("pass_rate", 0.0)
        c_raw = candidate_report.get(key) if key in candidate_report else candidate_report.get("pass_rate", 0.0)
        b_num = float(b_raw or 0.0)
        c_num = float(c_raw or 0.0)
        delta = round(c_num - b_num, 4)
        metric_deltas[key] = {"baseline": b_num, "candidate": c_num, "delta": delta}
        if delta < 0:
            regressions.append({
                "metric": key,
                "label": label,
                "baseline": b_num,
                "candidate": c_num,
                "delta": delta,
                "severity": "major" if abs(delta) >= 0.1 else "minor",
                "summary": f"{label} dropped by {abs(delta) * 100:.2f} pp ({b_num * 100:.2f}% -> {c_num * 100:.2f}%).",
            })
        elif delta > 0:
            improvements.append({
                "metric": key,
                "label": label,
                "baseline": b_num,
                "candidate": c_num,
                "delta": delta,
                "summary": f"{label} improved by {delta * 100:.2f} pp ({b_num * 100:.2f}% -> {c_num * 100:.2f}%).",
            })

    b_fail = baseline_report.get("failure_counts") or {}
    c_fail = candidate_report.get("failure_counts") or {}
    failure_deltas: dict[str, dict[str, int]] = {}
    for cat in FAILURE_TAXONOMY:
        bv = int(b_fail.get(cat) or 0)
        cv = int(c_fail.get(cat) or 0)
        delta = cv - bv
        failure_deltas[cat] = {"baseline": bv, "candidate": cv, "delta": delta}
        if delta > 0:
            regressions.append({
                "metric": f"failure_counts.{cat}",
                "label": cat,
                "baseline": bv,
                "candidate": cv,
                "delta": delta,
                "severity": "major" if cat in {"upstream_puma_failure", "app_compatibility_failure", "journal_persistence_failure"} else "minor",
                "summary": f"Failure count for '{cat}' increased from {bv} to {cv} (+{delta}).",
            })
        elif delta < 0:
            improvements.append({
                "metric": f"failure_counts.{cat}",
                "label": cat,
                "baseline": bv,
                "candidate": cv,
                "delta": delta,
                "summary": f"Failure count for '{cat}' decreased from {bv} to {cv} ({delta}).",
            })

    b_ms = float(baseline_report.get("avg_iteration_ms") or 0.0)
    c_ms = float(candidate_report.get("avg_iteration_ms") or 0.0)
    ms_delta = round(c_ms - b_ms, 2)

    b_adapters = set(_collect_str_list(baseline_report.get("compatibility_adapters_applied")))
    c_adapters = set(_collect_str_list(candidate_report.get("compatibility_adapters_applied")))

    if regressions:
        status = "regressed"
    elif improvements:
        status = "improved"
    else:
        status = "unchanged"

    return {
        "status": status,
        "has_regressions": bool(regressions),
        "version_changes": version_changes,
        "metric_deltas": metric_deltas,
        "avg_iteration_ms": {"baseline": b_ms, "candidate": c_ms, "delta": ms_delta},
        "failure_category_deltas": failure_deltas,
        "adapters_added": sorted(c_adapters - b_adapters),
        "adapters_removed": sorted(b_adapters - c_adapters),
        "regressions": regressions,
        "improvements": improvements,
        "compared_at": _utc_now_iso(),
    }


def render_markdown_report(report: dict[str, Any]) -> str:
    """Render a concise human-readable Markdown summary for a regression lab report."""
    infra_pct = float(report.get("infrastructure_success_rate_pct") or 0.0)
    first_pct = float(report.get("first_attempt_application_success_rate_pct") or 0.0)
    eventual_pct = float(report.get("eventual_application_success_rate_pct") or 0.0)
    overall_pct = float(report.get("pass_rate_pct") or 0.0)
    adapters = _collect_str_list(report.get("compatibility_adapters_applied"))

    lines = [
        f"# {report.get('lab_name') or 'PUMA Virtual Regression Lab'}",
        "",
        f"- **Schema:** `{report.get('schema_version') or '1.1'}`",
        f"- **Environment:** `{report.get('environment_kind') or 'virtual'}` / AVD `{report.get('avd_name') or '—'}` / Snapshot `{report.get('baseline_snapshot') or '—'}`",
        f"- **Revisions:** PUMA `{report.get('puma_version') or '—'}` · Canvas `{report.get('canvas_version') or '—'}` · App `{report.get('app_version') or '—'}` · Env `{report.get('environment_revision') or '—'}` · Scenario `{report.get('scenario_revision') or '—'}`",
        f"- **Iterations:** {report.get('passed_count', 0)}/{report.get('iterations_completed', 0)} passed (overall `{overall_pct:.2f}%`, avg `{report.get('avg_iteration_ms', 0)} ms`)",
        "",
        "## Separated Success Rates",
        "",
        "| Metric | Passed / Total | Rate |",
        "| --- | --- | --- |",
        f"| Infrastructure | {report.get('infrastructure_passed_count', 0)} / {report.get('iterations_completed', 0)} | {infra_pct:.2f}% |",
        f"| Application (first attempt) | {report.get('first_attempt_app_passed_count', 0)} / {report.get('application_attempted_count', 0)} | {first_pct:.2f}% |",
        f"| Application (eventual) | {report.get('eventual_app_passed_count', 0)} / {report.get('application_attempted_count', 0)} | {eventual_pct:.2f}% |",
        "",
        f"- **Recovery interventions:** {report.get('total_recovery_interventions', 0)}",
        f"- **Compatibility adapters applied:** {', '.join(f'`{a}`' for a in adapters) if adapters else 'None'}",
        "",
        "## Failure Taxonomy",
        "",
        "| Category | Count |",
        "| --- | --- |",
    ]
    fail_counts = report.get("failure_counts") or {}
    for cat in FAILURE_TAXONOMY:
        lines.append(f"| `{cat}` | {int(fail_counts.get(cat) or 0)} |")

    iterations = report.get("iterations") or []
    if iterations:
        lines.extend([
            "",
            "## Iteration Summary",
            "",
            "| # | Result | Attempts | Infra | First-Try | Eventual | Action | Adapters | Classification | Duration |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ])
        for it in iterations:
            res_lbl = "PASS" if it.get("passed") else "FAIL"
            first_lbl = "—" if it.get("first_attempt_passed") is None else ("yes" if it.get("first_attempt_passed") else "no")
            ev_lbl = "—" if it.get("eventual_passed") is None else ("yes" if it.get("eventual_passed") else "no")
            it_adapters = ", ".join(_collect_str_list(it.get("compatibility_adapters_applied"))) or "—"
            fail_cls = str(it.get("failure_classification") or it.get("failure_category") or "—")
            action_lbl = str(it.get("intended_action") or "—")
            lines.append(
                f"| {it.get('iteration')} | {res_lbl} | {it.get('attempts', 0)} | "
                f"{'yes' if it.get('infra_passed') else 'no'} | {first_lbl} | {ev_lbl} | "
                f"{action_lbl} | {it_adapters} | `{fail_cls}` | {it.get('duration_ms', 0)} ms |"
            )

    lines.append("")
    return "\n".join(lines)


__all__ = [
    "FAILURE_TAXONOMY",
    "classify_failure",
    "diff_regression_reports",
    "render_markdown_report",
    "run_regression_lab",
    "verify_journal_records",
]
