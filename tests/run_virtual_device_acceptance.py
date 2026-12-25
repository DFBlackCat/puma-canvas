"""Live Virtual-Device Acceptance runner for PUMA Canvas Farm AVDs.

Executes strictly against an isolated disposable AVD under ``--avd-home``
(default ``C:\\Dev\\Canvas-v1-Candidate-Staging\\AVD-Farm-Test``) and leaves
host AVDs such as ``Medium_Phone_API_35`` completely untouched.

All outcomes produced by this script represent **Virtual-Device Acceptance**
only and carry ``environment_kind: "virtual"`` provenance.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from puma_canvas import avd_manager as am


DEFAULT_AVD_HOME = Path(r"C:\Dev\Canvas-v1-Candidate-Staging\AVD-Farm-Test")
DEFAULT_AVD_NAME = "PUMA_Farm_Disposable_API35"
DEFAULT_SNAPSHOT_NAME = "clean_baseline"
DEFAULT_URL = "https://example.org"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _file_fingerprint(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"exists": False, "path": str(path)}
    raw = path.read_bytes()
    stat = path.stat()
    return {
        "exists": True,
        "path": str(path),
        "size_bytes": len(raw),
        "mtime_ns": stat.st_mtime_ns,
        "sha256": hashlib.sha256(raw).hexdigest(),
    }


def _snapshot_host_avd_state(host_avd_home: Path, name: str = "Medium_Phone_API_35") -> dict[str, Any]:
    avd_dir = host_avd_home / f"{name}.avd"
    return {
        "name": name,
        "ini": _file_fingerprint(host_avd_home / f"{name}.ini"),
        "config_ini": _file_fingerprint(avd_dir / "config.ini"),
        "userdata_qemu": _file_fingerprint(avd_dir / "userdata-qemu.img"),
    }


def _run_adb(adb_path: str, port: int, args: list[str], *, timeout: float = 20.0) -> subprocess.CompletedProcess[str]:
    cmd = am.build_adb_command(args, port=port, adb_path=adb_path)
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def _capture_screencap_png(adb_path: str, port: int, output_path: Path, *, timeout: float = 30.0) -> dict[str, Any]:
    cmd = am.build_adb_command(["exec-out", "screencap", "-p"], port=port, adb_path=adb_path)
    proc = subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"screencap failed (exit {proc.returncode}): "
            f"{proc.stderr.decode('utf-8', errors='replace').strip()}"
        )
    data = proc.stdout
    if not data.startswith(PNG_SIGNATURE):
        raise RuntimeError(
            f"screencap did not return a valid PNG stream (got {len(data)} bytes, head={data[:16]!r})."
        )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(data)
    return {
        "path": str(output_path),
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def _record_virtual_journal_entry(
    journal_data_dir: Path,
    *,
    avd_name: str,
    serial: str,
    identity: dict[str, Any],
    screenshot_path: Path,
    screenshot_info: dict[str, Any],
    target_url: str,
    brightness_after: str,
) -> dict[str, Any]:
    journal_data_dir.mkdir(parents=True, exist_ok=True)
    os.environ["PUMA_WORKBENCH_DATA"] = str(journal_data_dir)

    import importlib
    import workbench as wb
    import journal_store as js

    if Path(wb.DATA).resolve() != journal_data_dir.resolve():
        importlib.reload(wb)
        importlib.reload(js)

    wb.setup()

    evidence_dir = Path(wb.DATA) / "journal" / "evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    staged_png = evidence_dir / screenshot_path.name
    shutil.copy2(screenshot_path, staged_png)
    rel_evidence = str(staged_png.relative_to(Path(wb.DATA))).replace("\\", "/")

    device_id = f"virt-{serial}"
    with wb.transaction() as db:
        js.ensure_schema(db)
        db.execute(
            """INSERT OR IGNORE INTO devices (id, serial, alias, last_seen, details)
               VALUES (?, ?, ?, ?, ?)""",
            (
                device_id,
                serial,
                f"{avd_name} (Virtual)",
                _utc_now(),
                json.dumps({
                    "state": "device",
                    "transport": "Emulator",
                    "platform": "android",
                    "form_factor": "virtual",
                    "environment_kind": "virtual",
                    "manufacturer": identity.get("manufacturer", ""),
                    "model": identity.get("model", ""),
                    "android_release": identity.get("android_release", ""),
                }),
            ),
        )

    entry = js.add_manual_entry({
        "activity": f"Virtual-device acceptance check: brightness=120 and open {target_url}",
        "note": (
            "Executed on disposable isolated AVD. Recorded strictly as Virtual-Device Acceptance "
            "(environment_kind=virtual), never physical device acceptance."
        ),
        "device_id": device_id,
        "device_label": f"{avd_name} (Virtual)",
        "app_name": "Browser",
        "practitioner_outcome": "confirmed",
        "origin_class": "system_audit",
        "truth_domain": "observed",
        "parameters": {
            "environment_kind": "virtual",
            "acceptance_scope": "virtual_device_acceptance",
            "avd_name": avd_name,
            "serial": serial,
            "kernel_qemu": identity.get("kernel_qemu", ""),
            "build_fingerprint": identity.get("build_fingerprint", ""),
            "brightness_after_set": brightness_after,
            "target_url": target_url,
            "screenshot_sha256": screenshot_info["sha256"],
            "screenshot_size_bytes": screenshot_info["size_bytes"],
        },
        "evidence_refs": [{
            "kind": "screenshot",
            "label": "Virtual-device acceptance screenshot",
            "path": rel_evidence,
            "sha256": screenshot_info["sha256"],
            "size_bytes": screenshot_info["size_bytes"],
            "environment_kind": "virtual",
        }],
    })

    db_path = Path(wb.DATA) / "workbench.sqlite3"
    with wb.transaction() as db:
        row = db.execute(
            "SELECT id, seq, parameters_json, evidence_refs_json FROM journal_entries WHERE id = ?",
            (entry["id"],),
        ).fetchone()
    verified_params = json.loads(row["parameters_json"]) if row else {}
    return {
        "journal_data_dir": str(wb.DATA),
        "sqlite_path": str(db_path),
        "entry_id": entry["id"],
        "entry_seq": entry["seq"],
        "persisted_in_sqlite": bool(row),
        "persisted_environment_kind": verified_params.get("environment_kind", ""),
        "ledger_hash": entry.get("ledger_hash", ""),
        "staged_evidence_path": str(staged_png),
        "evidence_rel_path": rel_evidence,
        "environment_kind": "virtual",
    }


def _wait_for_adb_responsive(adb_path: str, port: int, *, timeout_s: float = 45.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        proc = _run_adb(adb_path, port, ["shell", "getprop", "sys.boot_completed"], timeout=10.0)
        if proc.returncode == 0 and proc.stdout.strip() == "1":
            return True
        time.sleep(1.5)
    return False


def run_acceptance(
    *,
    avd_home: Path,
    avd_name: str,
    port: int,
    ram_mb: int,
    cpu_cores: int,
    timeout_s: float,
    gpu_mode: str,
    target_url: str,
    snapshot_name: str,
    keep_avd: bool,
    screenshot_copy: Path | None,
) -> dict[str, Any]:
    receipt_path = avd_home / "acceptance_receipt.json"
    avd_home.mkdir(parents=True, exist_ok=True)
    host_avd_home = am.discover_host_avd_home()
    host_before = _snapshot_host_avd_state(host_avd_home)
    started_at = _utc_now()
    receipt: dict[str, Any] = {
        "acceptance_scope": "virtual_device_acceptance",
        "label": "Virtual-Device Acceptance (not physical device acceptance)",
        "environment_kind": "virtual",
        "status": "running",
        "started_at": started_at,
        "avd_name": avd_name,
        "avd_home": str(avd_home),
        "port": port,
        "serial": f"emulator-{port}",
        "ram_mb": ram_mb,
        "cpu_cores": cpu_cores,
        "gpu_mode": gpu_mode,
        "target_url": target_url,
        "snapshot_name": snapshot_name,
        "host_avd_before": host_before,
        "steps": {},
        "errors": [],
    }

    emu_pid: int | None = None
    emulator_started = False
    try:
        resources = am.get_host_resources()
        receipt["host_resources_before"] = resources
        sdk = am.discover_sdk(probe_tools=True, probe_accel=True)
        receipt["sdk"] = {
            "sdk_root": sdk["sdk_root"],
            "emulator_version": sdk["emulator_version"],
            "emulator_build_id": sdk["emulator_build_id"],
            "adb_version": sdk["adb_version"],
            "avdmanager_available": sdk["avdmanager_available"],
            "acceleration": sdk["acceleration"],
            "system_images": [img["id"] for img in sdk["system_images"]],
        }
        if not sdk["emulator_available"] or not sdk["adb_available"]:
            raise am.AvdError("Android emulator or adb executable is unavailable.")
        adb_path = sdk["adb_path"]

        print(f"[1/8] Creating disposable AVD '{avd_name}' under '{avd_home}'...")
        created = am.create_disposable_avd(
            avd_name,
            am.DEFAULT_SYSTEM_IMAGE_ID,
            avd_home,
            display_name="PUMA Farm Disposable API 35",
            ram_mb=ram_mb,
            cpu_cores=cpu_cores,
            gpu_mode=gpu_mode,
            overwrite=True,
        )
        receipt["steps"]["create_avd"] = {"ok": True, "avd": created}

        print(f"[2/8] Booting headless on port {port} (timeout {timeout_s:.0f}s)...")
        boot = am.start_avd(
            avd_name,
            avd_home,
            port=port,
            headless=True,
            timeout_s=timeout_s,
            gpu_mode=gpu_mode,
            no_snapshot_load=True,
        )
        emulator_started = True
        emu_pid = int(boot["pid"])
        receipt["steps"]["boot"] = {"ok": True, **boot}

        print("[3/8] Reading virtual device identity...")
        identity = am.get_virtual_device_identity(port=port)
        assert identity["environment_kind"] == "virtual"
        receipt["steps"]["identity"] = {"ok": True, **identity}

        initial_brightness_proc = _run_adb(adb_path, port, ["shell", "settings", "get", "system", "screen_brightness"])
        initial_brightness = initial_brightness_proc.stdout.strip()
        receipt["steps"]["initial_brightness"] = {
            "ok": initial_brightness_proc.returncode == 0,
            "value": initial_brightness,
        }

        print(f"[4/8] Saving baseline snapshot '{snapshot_name}'...")
        snap_save = am.save_snapshot(snapshot_name, port=port, timeout_s=120.0, avd_name=avd_name, disposable=True)
        raw_list_proc = _run_adb(adb_path, port, ["emu", "avd", "snapshot", "list"], timeout=30.0)
        snap_list_raw = f"{raw_list_proc.stdout}\n{raw_list_proc.stderr}".strip()
        snap_list = am.parse_snapshot_list(snap_list_raw)
        snap_found = any(item["tag"] == snapshot_name for item in snap_list)
        receipt["steps"]["save_snapshot"] = {
            "ok": snap_found,
            "result": snap_save,
            "snapshots_after_save": snap_list,
            "snapshot_list_raw": snap_list_raw,
        }

        print("[5/8] Running real Android actions (brightness=120 + open URL)...")
        set_proc = _run_adb(adb_path, port, ["shell", "settings", "put", "system", "screen_brightness", "120"])
        get_proc = _run_adb(adb_path, port, ["shell", "settings", "get", "system", "screen_brightness"])
        brightness_after = get_proc.stdout.strip()
        url_proc = _run_adb(
            adb_path,
            port,
            ["shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", target_url],
            timeout=30.0,
        )
        time.sleep(8.0)
        receipt["steps"]["android_actions"] = {
            "ok": set_proc.returncode == 0 and brightness_after == "120" and url_proc.returncode == 0,
            "brightness_set_rc": set_proc.returncode,
            "brightness_after_set": brightness_after,
            "open_url_rc": url_proc.returncode,
            "open_url_stdout": url_proc.stdout.strip(),
            "open_url_stderr": url_proc.stderr.strip(),
        }

        print("[6/8] Capturing real PNG screenshot and recording into disposable Journal SQLite...")
        screenshot_path = avd_home / "virtual_acceptance_screenshot.png"
        screenshot_info = _capture_screencap_png(adb_path, port, screenshot_path)
        if screenshot_copy is not None:
            screenshot_copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(screenshot_path, screenshot_copy)
            screenshot_info["copied_to"] = str(screenshot_copy)
        journal_dir = avd_home / "journal_data"
        journal_record = _record_virtual_journal_entry(
            journal_dir,
            avd_name=avd_name,
            serial=f"emulator-{port}",
            identity=identity,
            screenshot_path=screenshot_path,
            screenshot_info=screenshot_info,
            target_url=target_url,
            brightness_after=brightness_after,
        )
        receipt["steps"]["screenshot"] = {"ok": True, **screenshot_info}
        receipt["steps"]["journal"] = {"ok": True, **journal_record}

        print(f"[7/8] Restoring snapshot '{snapshot_name}' and verifying reset...")
        snap_load = am.load_snapshot(snapshot_name, port=port, timeout_s=120.0, avd_name=avd_name, disposable=True)
        adb_ready = _wait_for_adb_responsive(adb_path, port, timeout_s=60.0)
        reset_proc = _run_adb(adb_path, port, ["shell", "settings", "get", "system", "screen_brightness"])
        brightness_after_restore = reset_proc.stdout.strip()
        receipt["steps"]["restore_snapshot"] = {
            "ok": adb_ready and brightness_after_restore == initial_brightness,
            "result": snap_load,
            "adb_responsive_after_restore": adb_ready,
            "brightness_before_mutation": initial_brightness,
            "brightness_after_restore": brightness_after_restore,
        }

        all_ok = all(step.get("ok") for step in receipt["steps"].values())
        receipt["status"] = "passed" if all_ok else "partial"
    except am.AvdStartError as exc:
        receipt["status"] = (
            "blocked_virtualisation"
            if exc.diagnosis.get("category") == "virtualisation"
            else "failed_boot"
        )
        receipt["errors"].append({
            "type": type(exc).__name__,
            "message": str(exc),
            "diagnosis": exc.diagnosis,
            "log_path": exc.log_path,
            "log_excerpt": exc.log_excerpt,
        })
        print(f"[ERROR] {exc}", file=sys.stderr)
    except Exception as exc:
        receipt["status"] = "failed"
        receipt["errors"].append({
            "type": type(exc).__name__,
            "message": str(exc),
        })
        print(f"[ERROR] {exc}", file=sys.stderr)
    finally:
        print("[8/8] Stopping emulator cleanly...")
        if emulator_started or emu_pid is not None:
            try:
                stop_result = am.stop_avd(
                    port=port,
                    timeout_s=30.0,
                    pid=emu_pid,
                    avd_home=avd_home,
                    name=avd_name,
                )
                receipt["steps"]["stop"] = {"ok": bool(stop_result["process_exited"]), **stop_result}
            except Exception as exc:
                receipt["steps"]["stop"] = {"ok": False, "error": str(exc)}
        else:
            receipt["steps"]["stop"] = {"ok": True, "skipped": True, "reason": "emulator_not_started"}

        if not keep_avd and avd_home.exists():
            try:
                receipt["cleanup_avd"] = am.delete_disposable_avd(avd_name, avd_home)
            except Exception as exc:
                receipt["cleanup_avd"] = {"deleted": False, "error": str(exc)}

        host_after = _snapshot_host_avd_state(host_avd_home)
        receipt["host_avd_after"] = host_after
        receipt["host_avd_untouched"] = (host_before == host_after)
        receipt["finished_at"] = _utc_now()
        receipt_path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
        print(f"Receipt written to {receipt_path} (status={receipt['status']})")

    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description="Run live Virtual-Device Acceptance on a disposable AVD.")
    parser.add_argument("--avd-home", type=Path, default=DEFAULT_AVD_HOME)
    parser.add_argument("--avd-name", default=DEFAULT_AVD_NAME)
    parser.add_argument("--port", type=int, default=am.DEFAULT_EMULATOR_PORT)
    parser.add_argument("--ram-mb", type=int, default=2048)
    parser.add_argument("--cpu-cores", type=int, default=4)
    parser.add_argument("--timeout-s", type=float, default=240.0)
    parser.add_argument("--gpu-mode", default="swiftshader_indirect")
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--snapshot-name", default=DEFAULT_SNAPSHOT_NAME)
    parser.add_argument("--keep-avd", action="store_true", default=False)
    parser.add_argument("--screenshot-copy", type=Path, default=None)
    args = parser.parse_args()

    receipt = run_acceptance(
        avd_home=args.avd_home,
        avd_name=args.avd_name,
        port=args.port,
        ram_mb=args.ram_mb,
        cpu_cores=args.cpu_cores,
        timeout_s=args.timeout_s,
        gpu_mode=args.gpu_mode,
        target_url=args.url,
        snapshot_name=args.snapshot_name,
        keep_avd=args.keep_avd,
        screenshot_copy=args.screenshot_copy,
    )
    return 0 if receipt["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
