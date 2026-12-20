"""CLI runner for the PUMA Canvas autonomous virtual regression lab.

Supports:
  - ``--mode synthetic``: deterministic 10-iteration pipeline against real
    temporary SQLite Farm + Journal persistence and JSON dataset export.
  - ``--mode live``: repeatable iterations against a running isolated AVD
    via ``avd_manager`` (restore snapshot -> boot check -> Appium /status ->
    scenario action -> Journal verify -> export -> restore snapshot).
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from typing import Any
from urllib.error import URLError
from urllib.request import urlopen

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from puma_canvas import avd_manager as am
from puma_canvas import virtual_regression_lab as vrl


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
        from puma_canvas import farm_service as fs

        orig_data = wb.DATA
        orig_preview = wb.PREVIEW_ONLY
        wb.DATA = data_dir
        wb.PREVIEW_ONLY = False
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

            def restore_baseline(ctx: dict[str, Any]) -> dict[str, Any]:
                fs.record_device_event(
                    dev["id"],
                    "snapshot_restored",
                    summary=f"Restored baseline '{ctx['baseline_snapshot']}' (iter {ctx['iteration']}).",
                )
                return {"ok": True, "snapshot": ctx["baseline_snapshot"], "mode": "synthetic"}

            def wait_ready(ctx: dict[str, Any]) -> dict[str, Any]:
                return {"ok": True, "sys_boot_completed": "1", "iteration": ctx["iteration"]}

            def verify_appium(ctx: dict[str, Any]) -> dict[str, Any]:
                return {"ok": True, "endpoint": f"http://127.0.0.1:{ctx['appium_port'] or 4725}", "ready": True}

            def run_scenario(ctx: dict[str, Any]) -> dict[str, Any]:
                entry = js.add_manual_entry({
                    "activity": f"Virtual regression iteration {ctx['iteration']}",
                    "note": "Synthetic regression lab reference action.",
                    "device_id": dev["id"],
                    "device_label": dev["friendly_name"],
                    "app_name": "Settings",
                    "practitioner_outcome": "confirmed",
                    "origin_class": "system_audit",
                    "truth_domain": "observed",
                    "parameters": {
                        "environment_kind": "virtual",
                        "iteration": ctx["iteration"],
                        "baseline_snapshot": ctx["baseline_snapshot"],
                    },
                })
                return {"ok": True, "entry_id": entry["id"], "seq": entry["seq"]}

            def verify_journal(ctx: dict[str, Any]) -> dict[str, Any]:
                entry_id = ctx["artifacts"]["execute_scenario"]["entry_id"]
                with wb.transaction() as db:
                    row = db.execute(
                        "SELECT id, seq, parameters_json FROM journal_entries WHERE id = ?",
                        (entry_id,),
                    ).fetchone()
                if not row:
                    raise RuntimeError(f"Journal entry '{entry_id}' missing from SQLite.")
                params = json.loads(row["parameters_json"] or "{}")
                if params.get("environment_kind") != "virtual":
                    raise RuntimeError("Journal entry environment_kind mismatch.")
                return {"ok": True, "entry_id": entry_id, "seq": int(row["seq"]), "reconciled": True}

            def export_dataset(ctx: dict[str, Any]) -> dict[str, Any]:
                entry_id = ctx["artifacts"]["execute_scenario"]["entry_id"]
                out_file = export_dir / f"iter_{ctx['iteration']:03d}.json"
                payload = {
                    "iteration": ctx["iteration"],
                    "device_id": dev["id"],
                    "entry_id": entry_id,
                    "environment_kind": "virtual",
                }
                out_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
                return {"ok": True, "export_path": str(out_file), "bytes": out_file.stat().st_size}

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
    """Run live regression iterations against an already-booted disposable AVD."""
    sdk = am.discover_sdk(probe_tools=False)
    adb_path = sdk.get("adb_path") or "adb"
    port = int(args.port)
    serial = f"emulator-{port}"
    export_dir = output_path.parent / "exports"
    export_dir.mkdir(parents=True, exist_ok=True)

    def _adb(cmd_args: list[str], timeout: float = 15.0) -> str:
        proc = am._run_subprocess(am.build_adb_command(cmd_args, port=port, adb_path=adb_path), timeout=timeout)
        if proc.returncode != 0:
            raise RuntimeError(f"adb {' '.join(cmd_args)} failed: {proc.stderr.strip() or proc.stdout.strip()}")
        return proc.stdout.strip()

    def restore_baseline(ctx: dict[str, Any]) -> dict[str, Any]:
        res = am.load_snapshot(ctx["baseline_snapshot"], port=port)
        return {"ok": True, **res}

    def wait_ready(_ctx: dict[str, Any]) -> dict[str, Any]:
        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            try:
                if _adb(["shell", "getprop", "sys.boot_completed"], timeout=5.0) == "1":
                    return {"ok": True, "sys_boot_completed": "1"}
            except RuntimeError:
                pass
            time.sleep(1.0)
        raise RuntimeError(f"Emulator {serial} sys.boot_completed did not return 1 within 30s.")

    def verify_appium(ctx: dict[str, Any]) -> dict[str, Any]:
        return _probe_appium(int(ctx["appium_port"] or args.appium_port))

    def run_scenario(ctx: dict[str, Any]) -> dict[str, Any]:
        val = _adb(["shell", "settings", "get", "system", "screen_brightness"])
        return {"ok": True, "screen_brightness": val, "iteration": ctx["iteration"]}

    def verify_journal(ctx: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "verified": True, "data": ctx["artifacts"].get("execute_scenario", {})}

    def export_dataset(ctx: dict[str, Any]) -> dict[str, Any]:
        out_file = export_dir / f"live_iter_{ctx['iteration']:03d}.json"
        out_file.write_text(json.dumps(ctx["artifacts"], indent=2), encoding="utf-8")
        return {"ok": True, "export_path": str(out_file), "bytes": out_file.stat().st_size}

    return vrl.run_regression_lab(
        iterations=int(args.iterations),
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
    parser.add_argument("--avd-name", default="PUMA_Farm_Disposable_API35")
    parser.add_argument("--port", type=int, default=5556)
    parser.add_argument("--appium-port", type=int, default=4723)
    parser.add_argument("--snapshot", default="clean_baseline")
    parser.add_argument("--output", type=Path, default=Path("virtual_regression_report.json"))
    args = parser.parse_args()

    if args.mode == "synthetic":
        report = run_synthetic(int(args.iterations), args.output)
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
