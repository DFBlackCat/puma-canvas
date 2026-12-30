"""Reproducible two-process cross-platform synthetic demo for PUMA Canvas (experimental).

Runs:
  - Process 1 (Controller): this Python process hosting isolated SQLite Journal + scenario scheduler.
  - Process 2 (Remote Node): independent OS subprocess ``python -m puma_canvas.remote_node`` on loopback.

Scenario: Alice (Android, local) <-> Bob (iOS, remote node) 6-step synthetic exchange
including a negative control where Alice's send returns while transport drops CORR-DROP-003
and Bob's independent observation fails honestly.

Usage:
    python scripts/run_distributed_demo.py [--keep-data-dir <path>] [--serve-port <port>]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _start_remote_node(workdir: Path, exchange_file: Path, *, node_id: str = "host-mac-sim-demo", token: str = "") -> tuple[subprocess.Popen, dict]:
    env = dict(os.environ)
    if token:
        env["PUMA_NODE_TOKEN"] = token
    proc = subprocess.Popen(
        [
            sys.executable, "-m", "puma_canvas.remote_node",
            "--host", "127.0.0.1", "--port", "0",
            "--node-id", node_id,
            "--platform", "ios",
            "--workdir", str(workdir),
            "--exchange-file", str(exchange_file),
        ],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdout is not None
    ready_line = proc.stdout.readline().strip()
    if not ready_line:
        err = proc.stderr.read() if proc.stderr else ""
        proc.kill()
        raise RuntimeError(f"Remote node failed to start: {err}")
    return proc, json.loads(ready_line)


def run_demo(data_dir: Path, *, keep: bool = False, serve_port: int | None = None) -> dict:
    import export
    import journal_store
    import scenario_engine
    import workbench as wb
    from puma_canvas import farm_service

    data_dir = data_dir.resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    wb.DATA = data_dir
    wb.PREVIEW_ONLY = False
    wb.setup()
    farm_service.ensure_schema()

    node_work = data_dir / "_remote_node_work"
    exch_file = data_dir / "_synthetic_exchange.json"
    token = "demo-ephemeral-token-local"
    os.environ["PUMA_NODE_TOKEN"] = token

    node_proc, node_info = _start_remote_node(node_work, exch_file, token=token)
    controller_pid = os.getpid()
    remote_pid = int(node_info["pid"])
    assert remote_pid != controller_pid, "Expected distinct OS PIDs for controller and remote node."

    try:
        farm_service.upsert_host({
            "id": "host-mac-sim-demo",
            "name": "Mac mini iOS Node (Loopback Demo)",
            "platform": "ios",
            "endpoint_url": node_info["url"],
            "status": "offline",
            "notes": "Independent loopback OS process simulating macOS/iOS execution boundary.",
        })
        probe = farm_service.probe_host("host-mac-sim-demo")
        assert probe["reachable"] is True

        alice = farm_service.register_device({
            "id": "dev-alice-android",
            "friendly_name": "Alice (Android · Local)",
            "environment_kind": "virtual",
            "platform": "android",
            "serial": "synthetic-alice-001",
            "connection_type": "Simulated fixture",
            "manufacturer": "Synthetic",
            "model": "Demo Android 14",
            "android_version": "14",
            "availability": "ready",
            "host_id": "local",
            "details": {"is_synthetic": True, "device_origin": "synthetic"},
        })
        bob = farm_service.register_device({
            "id": "dev-bob-ios",
            "friendly_name": "Bob (iOS · Remote Node)",
            "environment_kind": "virtual",
            "platform": "ios",
            "serial": "synthetic-bob-ios-001",
            "connection_type": "Simulated fixture",
            "manufacturer": "Synthetic",
            "model": "Demo iPhone Sim",
            "android_version": "",
            "availability": "ready",
            "host_id": "host-mac-sim-demo",
            "details": {"is_synthetic": True, "device_origin": "synthetic"},
        })

        # Ensure devices table mirrors Alice & Bob for scenario_engine/Journal lookup
        ts = wb.now()
        with wb.transaction() as db:
            for d, plat, model in (
                (alice, "android", "Demo Android 14"),
                (bob, "ios", "Demo iPhone Sim"),
            ):
                det = {
                    "state": "device", "platform": plat, "form_factor": "virtual",
                    "is_synthetic": True, "device_origin": "synthetic",
                    "model": model, "transport": "Synthetic fixture",
                    "host_id": d["host_id"],
                }
                db.execute(
                    "INSERT OR REPLACE INTO devices VALUES (?, ?, ?, ?, ?)",
                    (d["id"], d["serial"], d["friendly_name"], ts, json.dumps(det)),
                )

        scn = scenario_engine.save_scenario({
            "id": "scn-distributed-demo",
            "name": "Alice ↔ Bob Cross-Platform Synthetic Exchange",
            "seed": 42,
            "exchange_file": str(exch_file),
            "nodes": [
                {
                    "id": "s1_alice_send", "kind": "action", "app_id": "synthetic",
                    "action_id": "synthetic.exchange_send", "label": "Alice sends CORR-001",
                    "device_id": "dev-alice-android", "target_device_id": "dev-bob-ios",
                    "x": 80, "y": 120,
                    "inputs": {"correlation_id": "CORR-001", "message": "Hello Bob from Alice (local Android)", "exchange_file": str(exch_file)},
                },
                {
                    "id": "s2_bob_observe", "kind": "action", "app_id": "synthetic",
                    "action_id": "synthetic.exchange_observe", "label": "Bob observes CORR-001",
                    "device_id": "dev-bob-ios",
                    "x": 340, "y": 320,
                    "inputs": {"correlation_id": "CORR-001", "wait_s": 3.0, "artifact_filename": "bob-observation.txt"},
                },
                {
                    "id": "s3_bob_reply", "kind": "action", "app_id": "synthetic",
                    "action_id": "synthetic.exchange_send", "label": "Bob replies CORR-002",
                    "device_id": "dev-bob-ios", "target_device_id": "dev-alice-android",
                    "x": 600, "y": 320,
                    "inputs": {"correlation_id": "CORR-002", "message": "Hello Alice from Bob (remote iOS node)"},
                },
                {
                    "id": "s4_alice_observe", "kind": "action", "app_id": "synthetic",
                    "action_id": "synthetic.exchange_observe", "label": "Alice observes CORR-002",
                    "device_id": "dev-alice-android",
                    "x": 860, "y": 120,
                    "inputs": {"correlation_id": "CORR-002", "wait_s": 3.0, "exchange_file": str(exch_file)},
                },
                {
                    "id": "s5_alice_send_dropped", "kind": "action", "app_id": "synthetic",
                    "action_id": "synthetic.exchange_send", "label": "Alice sends CORR-DROP-003 (dropped)",
                    "device_id": "dev-alice-android", "target_device_id": "dev-bob-ios",
                    "x": 1120, "y": 120,
                    "inputs": {"correlation_id": "CORR-DROP-003", "message": "Dropped negative control", "drop_message": True, "exchange_file": str(exch_file)},
                },
                {
                    "id": "s6_bob_observe_dropped", "kind": "action", "app_id": "synthetic",
                    "action_id": "synthetic.exchange_observe", "label": "Bob expects CORR-DROP-003 (neg control)",
                    "device_id": "dev-bob-ios",
                    "x": 1380, "y": 320,
                    "inputs": {"correlation_id": "CORR-DROP-003", "wait_s": 0.4},
                },
            ],
            "edges": [
                {"id": "e1", "from": "s1_alice_send", "to": "s2_bob_observe", "condition": "on_success"},
                {"id": "e2", "from": "s2_bob_observe", "to": "s3_bob_reply", "condition": "on_success"},
                {"id": "e3", "from": "s3_bob_reply", "to": "s4_alice_observe", "condition": "on_success"},
                {"id": "e4", "from": "s4_alice_observe", "to": "s5_alice_send_dropped", "condition": "always"},
                {"id": "e5", "from": "s5_alice_send_dropped", "to": "s6_bob_observe_dropped", "condition": "always"},
            ],
        })

        # Ensure exchange_file is passed straight into scheduler scenario dict
        scn["exchange_file"] = str(exch_file)
        run_info = scenario_engine.start_scenario_execution(
            scn,
            mode="complete",
            confirmed_physical_artifacts=True,
            skip_live_check=True,
        )
        srun_id = run_info["id"]
        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            cur = scenario_engine.get_scenario_run(srun_id)
            if cur and cur["state"] not in {"queued", "running"}:
                break
            time.sleep(0.1)

        final_run = scenario_engine.get_scenario_run(srun_id)
        entries = journal_store.list_entries(limit=50, scenario_run_id=srun_id)["entries"]
        by_step = {e["node_id"]: e for e in entries}

        # Verify restart durability in a completely fresh subprocess reading workbench.sqlite3
        verify_code = (
            f"import json, sys; sys.path.insert(0, {str(REPO_ROOT)!r}); "
            f"import workbench as wb, journal_store; from pathlib import Path; "
            f"wb.DATA = Path({str(data_dir)!r}); "
            f"rows = journal_store.list_entries(limit=50, scenario_run_id={srun_id!r})['entries']; "
            f"print(json.dumps([{{'step': r['node_id'], 'host': r['execution_host_id'], 'platform': r['device_platform'], "
            f"'corr': r['correlation_id'], 'outcome': r['run_outcome'], 'po': r['practitioner_outcome'], "
            f"'src_ts': r['source_occurred_at'], 'recv_ts': r['controller_received_at'], 'seq': r['source_monotonic_seq']}} for r in rows]))"
        )
        chk = subprocess.run([sys.executable, "-c", verify_code], capture_output=True, text=True, check=True)
        persisted = json.loads(chk.stdout)

        # Export combined ZIP bundle and verify SHA256SUMS.txt
        _, _, zip_bytes = export.export_journal_bundle(scope="run", scenario_run_id=srun_id, formats=["package"])
        zip_path = data_dir / f"distributed-demo-{srun_id}.zip"
        zip_path.write_bytes(zip_bytes)
        with zipfile.ZipFile(zip_path, "r") as zf:
            sha_lines = zf.read("SHA256SUMS.txt").decode("utf-8").strip().splitlines()
            for line in sha_lines:
                exp_sha, rel_name = line.split(None, 1)
                act_sha = hashlib.sha256(zf.read(rel_name.strip())).hexdigest()
                assert act_sha == exp_sha, f"Checksum mismatch for {rel_name}"

        summary = {
            "controller_pid": controller_pid,
            "remote_node_pid": remote_pid,
            "distinct_os_processes": controller_pid != remote_pid,
            "remote_node_url": node_info["url"],
            "scenario_run_id": srun_id,
            "scenario_state": final_run["state"] if final_run else "unknown",
            "entry_count": len(entries),
            "persisted_after_restart_count": len(persisted),
            "zip_path": str(zip_path),
            "zip_sha256": hashlib.sha256(zip_bytes).hexdigest(),
            "steps": persisted,
            "missing_macos_prereqs": (probe.get("capabilities") or {}).get("missing_prerequisites", []),
            "data_dir": str(data_dir),
        }
        print(json.dumps(summary, indent=2))
        return summary
    finally:
        if serve_port is None and node_proc.poll() is None:
            node_proc.terminate()
            try:
                node_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                node_proc.kill()
        if serve_port is not None:
            # Keep node alive while controller HTTP server serves UI inspection
            srv_proc = subprocess.Popen(
                [sys.executable, "server.py", "--preview", "--port", str(serve_port), "--data-dir", str(data_dir), "--no-browser"],
                cwd=str(REPO_ROOT),
            )
            print(f"SERVING UI AT http://127.0.0.1:{serve_port}/ (Ctrl+C to stop)", flush=True)
            try:
                srv_proc.wait()
            except KeyboardInterrupt:
                srv_proc.terminate()
            finally:
                node_proc.terminate()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--serve-port", type=int, default=None)
    args = parser.parse_args()
    if args.data_dir:
        run_demo(args.data_dir, keep=True, serve_port=args.serve_port)
    else:
        with tempfile.TemporaryDirectory(prefix="puma-dist-demo-") as td:
            run_demo(Path(td), serve_port=args.serve_port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
