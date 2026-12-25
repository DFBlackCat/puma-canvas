"""CLI runner for the PUMA Canvas autonomous virtual regression lab.

Supports:
  - ``--mode synthetic``: deterministic regression pipeline against real
    temporary SQLite Farm + Journal persistence, hash-locked expected outcomes,
    epoch/clock transitions, genuine ``verify_journal_records`` verification,
    and ZIP dataset export checking real ``has_synthetic_entries`` /
    ``synthetic_entry_count`` counts.
  - ``--mode live``: repeatable iterations against an already-booted isolated
    disposable AVD (never ``Medium_Phone_API_35``) executed through the
    retained authorised ``disposable_emulator`` route (``action_runner.py`` /
    ``scenario_engine.py``), with optional ``--persistent-appium`` reuse,
    per-phase timings, fresh epoch/clock per snapshot restore, genuine Journal
    verification, and streaming ZIP export verification.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from typing import Any
from urllib.error import URLError
from urllib.request import urlopen
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from puma_canvas import avd_manager as am
from puma_canvas import virtual_regression_lab as vrl

_PROTECTED_AVDS_FOLDED = frozenset({"medium_phone_api_35"})


def _probe_appium(port: int) -> dict[str, Any]:
    url = f"http://127.0.0.1:{port}/status"
    try:
        with urlopen(url, timeout=2.0) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
        value = payload.get("value") if isinstance(payload, dict) else {}
        ready = isinstance(value, dict) and value.get("ready") is True
        return {"ok": ready, "url": url, "value": value}
    except (URLError, OSError, ValueError) as exc:
        raise RuntimeError(f"Appium /status probe failed on {url}: {exc}") from exc


def _refuse_protected_avd(avd_name: str) -> None:
    clean = str(avd_name or "").strip()
    if not clean or clean.casefold() in _PROTECTED_AVDS_FOLDED or "medium_phone_api_35" in clean.casefold():
        raise PermissionError(
            f"Refused protected AVD {avd_name!r}: Medium_Phone_API_35 may never be targeted by the regression lab."
        )


def _export_and_inspect_zip(
    *,
    scenario_run_id: str,
    export_dir: Path,
    filename: str,
) -> dict[str, Any]:
    import export as exp

    fname, ctype, raw_bytes = exp.export_journal_bundle(
        scope="run",
        formats=["jsonl", "manifest"],
        scenario_run_id=scenario_run_id,
    )
    out_file = export_dir / (filename or fname)
    out_file.write_bytes(raw_bytes)
    manifest: dict[str, Any] = {}
    if raw_bytes[:2] == b"PK" or "zip" in ctype.lower():
        with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
            for member in zf.namelist():
                if member.endswith("manifest.json"):
                    manifest = json.loads(zf.read(member).decode("utf-8"))
                    break
    else:
        parsed = json.loads(raw_bytes.decode("utf-8"))
        manifest = parsed.get("manifest") if isinstance(parsed, dict) and isinstance(parsed.get("manifest"), dict) else (
            parsed if isinstance(parsed, dict) else {}
        )
    has_syn = bool(manifest.get("has_synthetic_entries", False))
    syn_cnt = int(manifest.get("synthetic_entry_count", 0) or 0)
    return {
        "ok": True,
        "export_path": str(out_file),
        "content_type": ctype,
        "bytes": len(raw_bytes),
        "has_synthetic_entries": has_syn,
        "synthetic_entry_count": syn_cnt,
        "manifest": manifest,
    }


def _build_live_settings_node(device_id: str) -> dict[str, Any]:
    """Build a compiler-valid Android Settings action node for live regression runs."""
    return {
        "id": "step-brightness",
        "kind": "action",
        "device_id": device_id,
        "app_id": "settings",
        "action_id": "get_brightness",
        "label": "Read Settings brightness via PUMA",
        "inputs": {},
        "assertions": {
            "check": "manual",
            "target": "",
            "expected": "Brightness percentage returned",
        },
        "preconditions": {
            "require_app_version": False,
            "require_logged_in": False,
        },
        "overrides": ["require_app_version"],
    }


def _find_runner_results_file(iter_dir: Path) -> Path:
    """Locate results.json written by action_runner inside iter_dir or WB-*/."""
    direct = iter_dir / "results.json"
    if direct.is_file():
        return direct
    nested = sorted(
        iter_dir.glob("WB-*/results.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return nested[0] if nested else direct


def _extract_timing_metrics(report_obj: dict[str, Any]) -> dict[str, Any]:
    timing: dict[str, Any] = {}
    scenarios = report_obj.get("scenarios") if isinstance(report_obj.get("scenarios"), dict) else {}
    for row in scenarios.values():
        if isinstance(row, dict) and isinstance(row.get("timing"), dict):
            rt = row["timing"]
            timing = {
                "session_reused": bool(rt.get("session_reused", False)),
                "new_session_ms": rt.get("new_session_ms"),
                "action_dispatch_ms": rt.get("action_dispatch_ms"),
                "total_step_ms": rt.get("total_step_ms"),
            }
            break
    return timing


def run_synthetic(iterations: int, output_path: Path) -> dict[str, Any]:
    """Run deterministic regression iterations against real temp SQLite Farm + Journal."""
    orig_env = os.environ.get("PUMA_WORKBENCH_DATA")
    with tempfile.TemporaryDirectory(prefix="puma_vreg_") as tmp:
        data_dir = Path(tmp) / "data"
        export_dir = Path(tmp) / "exports"
        export_dir.mkdir(parents=True, exist_ok=True)
        os.environ["PUMA_WORKBENCH_DATA"] = str(data_dir)

        import journal_store as js
        import workbench as wb
        from puma_canvas import expected_outcomes as eo
        from puma_canvas import farm_service as fs

        orig_data = wb.DATA
        orig_preview = wb.PREVIEW_ONLY
        wb.DATA = data_dir
        wb.PREVIEW_ONLY = False
        seen_epochs: set[str] = set()
        try:
            wb.setup()
            fs.ensure_schema()
            dev = fs.register_device({
                "id": "virt-lab-emulator-5556",
                "friendly_name": "Regression Lab AVD",
                "environment_kind": "virtual",
                "serial": "emulator-5556",
                "availability": "ready",
                "locale": "en-GB",
                "timezone": "Europe/London",
                "clock_offset_ms": 0,
            })

            def _fresh_clock(offset_ms: int):
                def _measure():
                    now_utc = datetime.now(timezone.utc)
                    return {
                        "device_time_utc": now_utc.isoformat(timespec="milliseconds"),
                        "host_time_utc": now_utc.isoformat(timespec="milliseconds"),
                        "clock_offset_ms": offset_ms,
                        "clock_source": "synthetic_lab_probe",
                        "clock_measurement_error": "",
                    }
                return _measure

            def restore_baseline(ctx: dict[str, Any]) -> dict[str, Any]:
                tr = fs.record_environment_transition(
                    dev["id"],
                    "snapshot_restored",
                    snapshot_name=ctx["baseline_snapshot"],
                    measure_clock_fn=_fresh_clock(10 + int(ctx["iteration"])),
                    details={"iteration": ctx["iteration"]},
                )
                return {
                    "ok": True,
                    "snapshot": ctx["baseline_snapshot"],
                    "mode": "synthetic",
                    "environment_epoch_id": tr["environment_epoch_id"],
                    "previous_epoch_id": tr["previous_epoch_id"],
                    "clock_offset_ms": tr["clock_offset_ms"],
                    "device_time_utc": tr["device_time_utc"],
                    "host_time_utc": tr["host_time_utc"],
                }

            def wait_ready(ctx: dict[str, Any]) -> dict[str, Any]:
                return {"ok": True, "sys_boot_completed": "1", "iteration": ctx["iteration"]}

            def verify_appium(ctx: dict[str, Any]) -> dict[str, Any]:
                return {"ok": True, "endpoint": f"http://127.0.0.1:{ctx['appium_port'] or 4725}", "ready": True}

            def run_scenario(ctx: dict[str, Any]) -> dict[str, Any]:
                run_id = f"srun-vlab-syn-{ctx['iteration']:03d}"
                restore = ctx["artifacts"]["restore_baseline"]
                ep_id = restore["environment_epoch_id"]
                manifest = eo.build_expected_outcomes_manifest(
                    run_id,
                    "vlab-synthetic-reference",
                    [
                        eo.ExpectedOutcome(
                            step_id="step-brightness",
                            action_id="get_brightness",
                            label="Read brightness",
                            check_mode="automated_state",
                            expected_state="passed",
                            device_id=dev["id"],
                            app_id="settings",
                        )
                    ],
                )
                eo_path = data_dir / "runs" / run_id / "expected_outcomes.json"
                eo.write_expected_outcomes_json(manifest, eo_path)
                js.attach_expected_outcomes(
                    run_id,
                    manifest_sha256=manifest.manifest_sha256,
                    scenario_id="vlab-synthetic-reference",
                    expected_outcomes_path=str(eo_path),
                    expected_outcomes_json=manifest.to_dict(),
                )
                js.append_environment_lifecycle_event(
                    event_type="snapshot_restored",
                    run_id=run_id,
                    device_id=dev["id"],
                    device_serial=dev["serial"],
                    device_environment="virtual",
                    previous_epoch_id=restore["previous_epoch_id"],
                    environment_epoch_id=ep_id,
                    clock_offset_ms=restore["clock_offset_ms"],
                    device_time_utc=restore["device_time_utc"],
                    host_time_utc=restore["host_time_utc"],
                    snapshot_name=ctx["baseline_snapshot"],
                    details={"fresh_clock_measurement": True},
                )
                t0 = time.perf_counter()
                syn_prov = {
                    "is_synthetic": True,
                    "generator": "puma-virtual-regression-lab",
                    "version": "1.0",
                    "seed": int(ctx["iteration"]),
                    "manifest_sha256": manifest.manifest_sha256,
                    "provenance_stage": "generated",
                    "description": "Synthetic virtual regression lab pipeline entry",
                }
                entry = js.record_automated_action(
                    scenario_run_id=run_id,
                    node_id="step-brightness",
                    device_id=dev["id"],
                    device_label=dev["friendly_name"],
                    device_epoch_id=ep_id,
                    device_serial=dev["serial"],
                    device_environment="virtual",
                    app_id="settings",
                    app_name="Settings",
                    action_id="get_brightness",
                    action_label="Read brightness",
                    state="passed",
                    execution_outcome="succeeded",
                    synthetic_provenance=syn_prov,
                    provenance_dimensions={
                        "content_origin": "generated",
                        "device_environment": "virtual",
                    },
                    parameters={
                        "environment_kind": "virtual",
                        "iteration": ctx["iteration"],
                        "baseline_snapshot": ctx["baseline_snapshot"],
                    },
                )
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                return {
                    "ok": True,
                    "run_id": run_id,
                    "entry_id": entry["id"],
                    "seq": entry["seq"],
                    "environment_epoch_id": ep_id,
                    "expected_outcomes_manifest_sha256": manifest.manifest_sha256,
                    "expected_outcomes_path": str(eo_path),
                    "activity_outcome": "succeeded",
                    "session_reused": False,
                    "new_session_ms": 0.0,
                    "action_dispatch_ms": elapsed_ms,
                    "total_step_ms": elapsed_ms,
                }

            def verify_journal(ctx: dict[str, Any]) -> dict[str, Any]:
                sc = ctx["artifacts"]["execute_scenario"]
                result = vrl.verify_journal_records(
                    ctx,
                    expected_manifest=sc["expected_outcomes_path"],
                    expected_sha256=sc["expected_outcomes_manifest_sha256"],
                    previous_epochs=seen_epochs,
                    check_db=True,
                    require_lifecycle_events=True,
                )
                if result.get("environment_epoch_id"):
                    seen_epochs.add(result["environment_epoch_id"])
                return result

            def export_dataset(ctx: dict[str, Any]) -> dict[str, Any]:
                sc = ctx["artifacts"]["execute_scenario"]
                return _export_and_inspect_zip(
                    scenario_run_id=sc["run_id"],
                    export_dir=export_dir,
                    filename=f"iter_{ctx['iteration']:03d}.zip",
                )

            return vrl.run_regression_lab(
                iterations=iterations,
                avd_name="PUMA_Farm_Disposable_API35",
                serial="emulator-5556",
                appium_port=4725,
                baseline_snapshot="clean_baseline",
                environment_kind="virtual",
                restore_baseline_fn=restore_baseline,
                wait_ready_fn=wait_ready,
                verify_appium_fn=verify_appium,
                run_scenario_fn=run_scenario,
                verify_journal_fn=verify_journal,
                export_dataset_fn=export_dataset,
                output_path=output_path,
            )
        finally:
            wb.DATA = orig_data
            wb.PREVIEW_ONLY = orig_preview
            if orig_env is None:
                os.environ.pop("PUMA_WORKBENCH_DATA", None)
            else:
                os.environ["PUMA_WORKBENCH_DATA"] = orig_env


def run_live(args: argparse.Namespace, output_path: Path) -> dict[str, Any]:
    """Run live regression iterations through the authorised ``disposable_emulator`` route."""
    _refuse_protected_avd(args.avd_name)
    import action_runner
    import journal_store as js
    import workbench as wb
    from puma_canvas import expected_outcomes as eo
    from puma_canvas import farm_service as fs

    port = int(args.port)
    serial = f"emulator-{port}"
    appium_url = f"http://127.0.0.1:{int(args.appium_port)}"
    iterations = int(args.runs if args.runs is not None else args.iterations)
    export_dir = output_path.parent / "exports"
    export_dir.mkdir(parents=True, exist_ok=True)
    run_root = output_path.parent / "live_runs"
    run_root.mkdir(parents=True, exist_ok=True)

    wb.setup()
    fs.ensure_schema()
    dev_id = f"virt-live-{serial}"
    existing_devs = {d["id"]: d for d in fs.list_devices(include_archived=True)}
    if dev_id in existing_devs:
        dev = existing_devs[dev_id]
    else:
        dev = fs.register_device({
            "id": dev_id,
            "friendly_name": args.avd_name,
            "environment_kind": "virtual",
            "serial": serial,
            "availability": "ready",
            "details": {"avd_name": args.avd_name, "disposable": True},
        })

    seen_epochs: set[str] = set()
    persistent_enabled = bool(getattr(args, "persistent_appium", False))

    def restore_baseline(ctx: dict[str, Any]) -> dict[str, Any]:
        res = am.load_snapshot(ctx["baseline_snapshot"], port=port, avd_name=args.avd_name, disposable=True)
        return {
            "ok": True,
            **res,
        }

    def wait_ready(ctx: dict[str, Any]) -> dict[str, Any]:
        sdk = am.discover_sdk(probe_tools=False)
        adb_path = sdk.get("adb_path") or "adb"
        deadline = time.monotonic() + 30.0
        booted = False
        while time.monotonic() < deadline:
            proc = am._run_subprocess(
                am.build_adb_command(["shell", "getprop", "sys.boot_completed"], port=port, adb_path=adb_path),
                timeout=5.0,
            )
            if proc.returncode == 0 and proc.stdout.strip() == "1":
                booted = True
                break
            time.sleep(1.0)
        if not booted:
            raise RuntimeError(f"Emulator {serial} sys.boot_completed did not return 1 within 30s.")
        # Measure clock and mint epoch strictly after sys.boot_completed == 1 so ADB shell responds.
        tr = fs.record_environment_transition(
            dev["id"],
            "snapshot_restored",
            snapshot_name=ctx["baseline_snapshot"],
            details={"iteration": ctx["iteration"], "avd_name": args.avd_name},
        )
        return {
            "ok": True,
            "sys_boot_completed": "1",
            "environment_epoch_id": tr["environment_epoch_id"],
            "previous_epoch_id": tr["previous_epoch_id"],
            "clock_offset_ms": tr["clock_offset_ms"],
            "clock_source": tr["clock_source"],
            "clock_measurement_error": tr["clock_measurement_error"],
            "device_time_utc": tr["device_time_utc"],
            "host_time_utc": tr["host_time_utc"],
        }

    def verify_appium(ctx: dict[str, Any]) -> dict[str, Any]:
        return _probe_appium(int(ctx["appium_port"] or args.appium_port))

    def run_scenario(ctx: dict[str, Any]) -> dict[str, Any]:
        # Compile through scenario_engine + action_runner's authorised disposable_emulator route
        # (never direct ADB state mutations masquerading as PUMA execution).
        import scenario_engine as se

        run_id = f"srun-vlab-live-{ctx['iteration']:03d}"
        iter_dir = run_root / run_id
        iter_dir.mkdir(parents=True, exist_ok=True)
        ready = ctx["artifacts"]["wait_boot_readiness"]
        ep_id = ready["environment_epoch_id"]

        node = _build_live_settings_node(dev["id"])
        scn = {
            "id": "vlab-live-disposable",
            "name": "Virtual Regression Lab Live Check",
            "seed": 1,
            "nodes": [node],
            "edges": [],
            "allow_disposable_emulator": True,
            "disposable_emulator_authorised": True,
            "execution_route": "disposable_emulator",
            "avd_name": args.avd_name,
            "disposable_avd_name": args.avd_name,
        }
        persist_cfg = (
            {
                "enabled": True,
                "server_url": appium_url,
                "reservation_owner": run_id,
                "environment_epoch_id": ep_id,
            }
            if persistent_enabled
            else None
        )
        runner_cfg = se.compile_node_config(
            node,
            scn,
            {dev["id"]: dev},
            seq=int(ctx["iteration"]),
            allow_disposable_emulator=True,
            disposable_emulator_authorised=True,
            avd_name=args.avd_name,
            disposable_avd_name=args.avd_name,
            persistent_appium_session=persist_cfg,
        )
        runner_cfg["appium"] = appium_url
        runner_cfg.setdefault("research", str(wb.RESEARCH))
        runner_cfg["environment_epoch_id"] = ep_id
        runner_cfg["environment_kind"] = "virtual"
        runner_cfg["workbench_dir"] = str(REPO_ROOT)

        route_info = action_runner.validate_disposable_emulator_route(runner_cfg, serial)
        runner_cfg.update(route_info)

        manifest = eo.build_expected_outcomes_manifest(
            run_id,
            "vlab-live-disposable",
            [
                eo.ExpectedOutcome(
                    step_id="step-brightness",
                    action_id="get_brightness",
                    label="Read Settings brightness via PUMA",
                    check_mode="automated_state",
                    expected_state="passed",
                    device_id=dev["id"],
                    app_id="settings",
                )
            ],
        )
        eo_path = iter_dir / "expected_outcomes.json"
        eo.write_expected_outcomes_json(manifest, eo_path)
        js.attach_expected_outcomes(
            run_id,
            manifest_sha256=manifest.manifest_sha256,
            scenario_id="vlab-live-disposable",
            expected_outcomes_path=str(eo_path),
            expected_outcomes_json=manifest.to_dict(),
        )
        js.append_environment_lifecycle_event(
            event_type="snapshot_restored",
            run_id=run_id,
            device_id=dev["id"],
            device_serial=serial,
            device_environment="virtual",
            previous_epoch_id=ready["previous_epoch_id"],
            environment_epoch_id=ep_id,
            clock_offset_ms=ready["clock_offset_ms"],
            device_time_utc=ready["device_time_utc"],
            host_time_utc=ready["host_time_utc"],
            snapshot_name=ctx["baseline_snapshot"],
            details={"fresh_clock_measurement": ready["clock_offset_ms"] is not None},
        )

        t0 = time.perf_counter()
        if (
            getattr(action_runner.main, "__module__", "") == "action_runner"
            and hasattr(action_runner.main, "__code__")
        ):
            # Isolate each live iteration in a fresh Python process so puma_gtl's
            # module-level driver cache never reuses a closed session from iter N-1.
            cfg_path = iter_dir / "runner_cfg.json"
            cfg_path.write_text(json.dumps(runner_cfg, default=str), encoding="utf-8")
            child_env = os.environ.copy()
            child_env["PUMA_RESEARCH_ROOT"] = str(runner_cfg.get("research") or wb.RESEARCH)
            child_env["PUMA_CANVAS_DATA_DIR"] = str(wb.DATA)
            child_code = (
                "import json, sys; from pathlib import Path; "
                "sys.path.insert(0, sys.argv[1]); "
                "import action_runner; "
                "cfg = json.loads(Path(sys.argv[2]).read_text(encoding='utf-8')); "
                "sys.argv = ['action_runner.py', '--device', sys.argv[3], '--output', sys.argv[4], '--confirm-synthetic']; "
                "raise SystemExit(int(action_runner.main(cfg) or 0))"
            )
            proc = subprocess.run(
                [sys.executable, "-c", child_code, str(runner_cfg["workbench_dir"]), str(cfg_path), serial, str(iter_dir)],
                cwd=str(runner_cfg["workbench_dir"]),
                env=child_env,
                capture_output=True,
                text=True,
                timeout=180,
            )
            rc = proc.returncode
            (iter_dir / "runner_stdout.log").write_text(proc.stdout or "", encoding="utf-8")
            (iter_dir / "runner_stderr.log").write_text(proc.stderr or "", encoding="utf-8")
        else:
            orig_argv = sys.argv
            try:
                sys.argv = [
                    "action_runner.py",
                    "--device", serial,
                    "--output", str(iter_dir),
                    "--confirm-synthetic",
                ]
                rc = action_runner.main(runner_cfg)
            finally:
                sys.argv = orig_argv
        wall_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        report_file = _find_runner_results_file(iter_dir)
        runner_report = json.loads(report_file.read_text(encoding="utf-8")) if report_file.is_file() else {}
        timing = _extract_timing_metrics(runner_report)
        adapters_applied = list(
            ((runner_report.get("metadata") or {}).get("compatibility_adapters_applied") or [])
        )
        passed = (rc == 0)
        entry = js.record_automated_action(
            scenario_run_id=run_id,
            node_id="step-brightness",
            device_id=dev["id"],
            device_label=dev["friendly_name"],
            device_epoch_id=ep_id,
            device_serial=serial,
            device_environment="virtual",
            app_id="settings",
            app_name="Settings",
            action_id="get_brightness",
            action_label="Read Settings brightness via PUMA",
            state="passed" if passed else "failed",
            execution_outcome="succeeded" if passed else "failed",
            exit_code=int(rc or 0),
            parameters={
                "environment_kind": "virtual",
                "execution_route": "disposable_emulator",
                "persistent_appium": persistent_enabled,
                "timing": timing,
            },
        )
        return {
            "ok": passed,
            "run_id": run_id,
            "entry_id": entry["id"],
            "environment_epoch_id": ep_id,
            "expected_outcomes_path": str(eo_path),
            "expected_outcomes_manifest_sha256": manifest.manifest_sha256,
            "activity_outcome": "succeeded" if passed else "failed",
            "session_reused": timing.get("session_reused", False),
            "new_session_ms": timing.get("new_session_ms"),
            "action_dispatch_ms": timing.get("action_dispatch_ms"),
            "total_step_ms": timing.get("total_step_ms") if timing.get("total_step_ms") is not None else wall_ms,
            "compatibility_adapters_applied": adapters_applied,
        }

    def verify_journal(ctx: dict[str, Any]) -> dict[str, Any]:
        sc = ctx["artifacts"].get("execute_scenario") or {}
        result = vrl.verify_journal_records(
            ctx,
            expected_manifest=sc.get("expected_outcomes_path"),
            expected_sha256=str(sc.get("expected_outcomes_manifest_sha256") or ""),
            previous_epochs=seen_epochs,
            check_db=True,
            require_lifecycle_events=True,
        )
        if result.get("environment_epoch_id"):
            seen_epochs.add(result["environment_epoch_id"])
        return result

    def export_dataset(ctx: dict[str, Any]) -> dict[str, Any]:
        sc = ctx["artifacts"]["execute_scenario"]
        return _export_and_inspect_zip(
            scenario_run_id=sc["run_id"],
            export_dir=export_dir,
            filename=f"live_iter_{ctx['iteration']:03d}.zip",
        )

    return vrl.run_regression_lab(
        iterations=iterations,
        avd_name=args.avd_name,
        serial=serial,
        appium_port=int(args.appium_port),
        baseline_snapshot=args.snapshot,
        environment_kind="virtual",
        restore_baseline_fn=restore_baseline,
        wait_ready_fn=wait_ready,
        verify_appium_fn=verify_appium,
        run_scenario_fn=run_scenario,
        verify_journal_fn=verify_journal,
        export_dataset_fn=export_dataset,
        output_path=output_path,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("synthetic", "live"), default="synthetic")
    parser.add_argument("--iterations", type=int, default=10)
    parser.add_argument("--runs", type=int, default=None, help="Alias overriding --iterations.")
    parser.add_argument("--avd-name", default="PUMA_Farm_Disposable_API35")
    parser.add_argument("--port", type=int, default=5556)
    parser.add_argument("--appium-port", type=int, default=4723)
    parser.add_argument("--snapshot", default="clean_baseline")
    parser.add_argument("--persistent-appium", action="store_true", help="Reuse persistent Appium session per epoch.")
    parser.add_argument("--output", type=Path, default=Path("virtual_regression_report.json"))
    args = parser.parse_args()

    effective_iterations = int(args.runs if args.runs is not None else args.iterations)
    if args.mode == "synthetic":
        report = run_synthetic(effective_iterations, args.output)
    else:
        report = run_live(args, args.output)

    print(json.dumps({
        "status": "passed" if report["failed_count"] == 0 else "failed",
        "iterations_completed": report["iterations_completed"],
        "passed_count": report["passed_count"],
        "failed_count": report["failed_count"],
        "pass_rate_pct": report["pass_rate_pct"],
        "failure_counts": report["failure_counts"],
        "report_path": report.get("report_path", str(args.output)),
    }, indent=2))
    return 0 if report["failed_count"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
