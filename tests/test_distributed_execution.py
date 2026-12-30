"""Focused verification suite for PUMA Canvas distributed execution & unified Journal (experimental).

Covers:
- Genuine 2-process scenario execution (distinct OS PIDs, single scenario_run_id, restart persistence, ZIP export).
- Cross-platform synthetic Alice <-> Bob exchange + negative control (dropped message).
- Failure & recovery cases: unreachable node, mid-action disconnect (uncertain, zero auto-retry),
  exit-after-execute-before-reply (uncertain, side effect recorded once), duplicate delivery
  (identical dedup + divergent ConflictError), clock offset preserving source_occurred_at,
  cooperative cancellation, node restart recovery, auth/malformed/unsupported/shell rejection,
  corrupt artifact SHA-256 rejection, path traversal rejection, forged practitioner_outcome stripping.
- macOS capability discovery parser tests (simulated Darwin outputs + honest Windows absent-tool reporting).
- Local-only execution works without any remote node.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import export
import journal_query
import journal_store
import scenario_engine
import workbench as wb
from puma_canvas import farm_service
from puma_canvas.remote_client import RemoteNodeClient, execute_local_synthetic_step, make_remote_node_executor
from puma_canvas.remote_node import RemoteNodeRuntime, probe_host_capabilities


def _spawn_node(
    workdir: Path,
    *,
    node_id: str = "host-remote-1",
    platform: str = "ios",
    token: str = "test-secret-token",
    allow_fault_injection: bool = False,
    exchange_file: Path | None = None,
) -> tuple[subprocess.Popen, dict]:
    env = dict(os.environ)
    env["PUMA_NODE_TOKEN"] = token
    cmd = [
        sys.executable, "-m", "puma_canvas.remote_node",
        "--host", "127.0.0.1", "--port", "0",
        "--node-id", node_id,
        "--platform", platform,
        "--workdir", str(workdir),
    ]
    if allow_fault_injection:
        cmd.append("--allow-fault-injection")
    if exchange_file is not None:
        cmd.extend(["--exchange-file", str(exchange_file)])
    proc = subprocess.Popen(
        cmd, cwd=str(REPO_ROOT), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    assert proc.stdout is not None
    line = proc.stdout.readline().strip()
    if not line:
        err = proc.stderr.read() if proc.stderr else ""
        proc.kill()
        raise RuntimeError(f"Node failed to boot: {err}")
    return proc, json.loads(line)


def _stop_node(proc: subprocess.Popen | None) -> None:
    if proc is not None:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass


class TestDistributedExecution(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="puma-dist-test-")
        self.tmp_dir = Path(self._tmp.name)
        self._orig_data = wb.DATA
        self._orig_preview = wb.PREVIEW_ONLY
        self._orig_token = os.environ.get("PUMA_NODE_TOKEN")
        wb.DATA = self.tmp_dir / "controller-data"
        wb.DATA.mkdir(parents=True, exist_ok=True)
        wb.PREVIEW_ONLY = False
        wb.setup()
        farm_service.ensure_schema()
        os.environ["PUMA_NODE_TOKEN"] = "test-secret-token"
        self._procs: list[subprocess.Popen] = []

    def tearDown(self) -> None:
        for p in self._procs:
            _stop_node(p)
        wb.DATA = self._orig_data
        wb.PREVIEW_ONLY = self._orig_preview
        if self._orig_token is None:
            os.environ.pop("PUMA_NODE_TOKEN", None)
        else:
            os.environ["PUMA_NODE_TOKEN"] = self._orig_token
        self._tmp.cleanup()

    def _register_pair(self, endpoint_url: str, *, host_id: str = "host-mac-sim") -> tuple[dict, dict]:
        farm_service.upsert_host({
            "id": host_id, "name": "Test Remote Node", "platform": "ios",
            "endpoint_url": endpoint_url, "status": "offline",
        })
        alice = farm_service.register_device({
            "id": "dev-alice", "friendly_name": "Alice Android", "environment_kind": "virtual",
            "platform": "android", "serial": "synthetic-alice-001", "connection_type": "Simulated fixture",
            "availability": "ready", "host_id": "local",
            "details": {"is_synthetic": True, "device_origin": "synthetic"},
        })
        bob = farm_service.register_device({
            "id": "dev-bob", "friendly_name": "Bob iOS", "environment_kind": "virtual",
            "platform": "ios", "serial": "synthetic-bob-ios-001", "connection_type": "Simulated fixture",
            "availability": "ready", "host_id": host_id,
            "details": {"is_synthetic": True, "device_origin": "synthetic"},
        })
        ts = wb.now()
        with wb.transaction() as db:
            for d, plat in ((alice, "android"), (bob, "ios")):
                db.execute(
                    "INSERT OR REPLACE INTO devices VALUES (?, ?, ?, ?, ?)",
                    (d["id"], d["serial"], d["friendly_name"], ts, json.dumps({
                        "state": "device", "platform": plat, "form_factor": "virtual",
                        "is_synthetic": True, "device_origin": "synthetic", "host_id": d["host_id"],
                    })),
                )
        return alice, bob

    def _wait_run(self, srun_id: str, timeout_s: float = 20.0) -> dict:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            cur = scenario_engine.get_scenario_run(srun_id)
            if cur and cur["state"] not in {"queued", "running"}:
                return cur
            time.sleep(0.05)
        self.fail(f"Scenario run {srun_id} did not finish within {timeout_s}s.")

    def test_two_process_exchange_negative_control_persistence_and_export(self) -> None:
        node_work = self.tmp_dir / "node-work"
        exch_file = self.tmp_dir / "exchange.json"
        proc, info = _spawn_node(node_work, node_id="host-mac-sim", exchange_file=exch_file)
        self._procs.append(proc)
        self.assertNotEqual(int(info["pid"]), os.getpid())
        self._register_pair(info["url"], host_id="host-mac-sim")

        # Node workdir contains no SQLite controller DB
        self.assertEqual(list(node_work.rglob("*.sqlite3")), [])

        probe = farm_service.probe_host("host-mac-sim")
        self.assertTrue(probe["reachable"])
        self.assertEqual(probe["host"]["status"], "online")

        scn = scenario_engine.save_scenario({
            "id": "scn-t-exchange",
            "name": "Alice Bob Exchange Test",
            "seed": 7,
            "exchange_file": str(exch_file),
            "nodes": [
                {
                    "id": "s1_send", "kind": "action", "app_id": "synthetic",
                    "action_id": "synthetic.exchange_send", "label": "Alice send",
                    "device_id": "dev-alice", "target_device_id": "dev-bob",
                    "inputs": {"correlation_id": "CORR-100", "message": "Hi Bob", "exchange_file": str(exch_file)},
                },
                {
                    "id": "s2_bob_obs", "kind": "action", "app_id": "synthetic",
                    "action_id": "synthetic.exchange_observe", "label": "Bob observe",
                    "device_id": "dev-bob",
                    "inputs": {"correlation_id": "CORR-100", "wait_s": 3.0, "artifact_filename": "bob-obs.txt"},
                },
                {
                    "id": "s3_bob_reply", "kind": "action", "app_id": "synthetic",
                    "action_id": "synthetic.exchange_send", "label": "Bob reply",
                    "device_id": "dev-bob", "target_device_id": "dev-alice",
                    "inputs": {"correlation_id": "CORR-200", "message": "Hi Alice"},
                },
                {
                    "id": "s4_alice_obs", "kind": "action", "app_id": "synthetic",
                    "action_id": "synthetic.exchange_observe", "label": "Alice observe",
                    "device_id": "dev-alice",
                    "inputs": {"correlation_id": "CORR-200", "wait_s": 3.0, "exchange_file": str(exch_file)},
                },
                {
                    "id": "s5_drop_send", "kind": "action", "app_id": "synthetic",
                    "action_id": "synthetic.exchange_send", "label": "Alice drop send",
                    "device_id": "dev-alice", "target_device_id": "dev-bob",
                    "inputs": {"correlation_id": "CORR-DROP", "message": "Lost", "drop_message": True, "exchange_file": str(exch_file)},
                },
                {
                    "id": "s6_drop_obs", "kind": "action", "app_id": "synthetic",
                    "action_id": "synthetic.exchange_observe", "label": "Bob miss drop",
                    "device_id": "dev-bob",
                    "inputs": {"correlation_id": "CORR-DROP", "wait_s": 0.3},
                },
            ],
            "edges": [
                {"id": "e1", "from": "s1_send", "to": "s2_bob_obs", "condition": "on_success"},
                {"id": "e2", "from": "s2_bob_obs", "to": "s3_bob_reply", "condition": "on_success"},
                {"id": "e3", "from": "s3_bob_reply", "to": "s4_alice_obs", "condition": "on_success"},
                {"id": "e4", "from": "s4_alice_obs", "to": "s5_drop_send", "condition": "always"},
                {"id": "e5", "from": "s5_drop_send", "to": "s6_drop_obs", "condition": "always"},
            ],
        })
        scn["exchange_file"] = str(exch_file)
        run_info = scenario_engine.start_scenario_execution(
            scn,
            mode="complete",
            confirmed_physical_artifacts=True,
            skip_live_check=True,
        )
        final = self._wait_run(run_info["id"])
        self.assertIn(final["state"], {"failed", "completed_with_review"})

        rows = journal_store.list_entries(limit=20, scenario_run_id=run_info["id"])["entries"]
        by_step = {r["node_id"]: r for r in rows}
        self.assertEqual(set(by_step.keys()), {"s1_send", "s2_bob_obs", "s3_bob_reply", "s4_alice_obs", "s5_drop_send", "s6_drop_obs"})

        # Single authoritative scenario_run_id + distinct PIDs + accurate attribution
        self.assertEqual(by_step["s1_send"]["execution_host_id"], "local")
        self.assertEqual(by_step["s1_send"]["device_platform"], "android")
        self.assertEqual(by_step["s2_bob_obs"]["execution_host_id"], "host-mac-sim")
        self.assertEqual(by_step["s2_bob_obs"]["device_platform"], "ios")
        self.assertEqual(by_step["s2_bob_obs"]["correlation_id"], "CORR-100")
        self.assertEqual(int(by_step["s2_bob_obs"]["parameters"]["remote_pid"]), int(info["pid"]))
        self.assertEqual(int(by_step["s1_send"]["parameters"]["controller_pid"]), os.getpid())
        self.assertTrue(by_step["s2_bob_obs"]["source_occurred_at"])
        self.assertTrue(by_step["s2_bob_obs"]["controller_received_at"])
        self.assertIsNotNone(by_step["s2_bob_obs"]["source_monotonic_seq"])
        self.assertEqual(by_step["s2_bob_obs"]["practitioner_outcome"], "unreviewed")

        # H10: synthetic provenance, non-puma_behavioural execution_method, and verified remote_evidence artifact
        bob_entry = by_step["s2_bob_obs"]
        bob_params = bob_entry["parameters"]
        bob_sp = bob_entry.get("synthetic_provenance") or bob_params.get("synthetic_provenance") or {}
        self.assertTrue(bob_sp.get("is_synthetic"), f"Expected synthetic_provenance.is_synthetic=True, got: {bob_sp!r}")
        bob_pd = bob_entry.get("provenance_dimensions") or bob_params.get("provenance_dimensions") or {}
        self.assertNotEqual(bob_pd.get("execution_method"), "puma_behavioural")
        bob_refs = bob_entry.get("evidence_refs") or []
        self.assertTrue(
            any(
                isinstance(r, dict)
                and "remote_evidence/" in str(r.get("path") or "").replace("\\", "/")
                and str(r.get("filename") or "") == "bob-obs.txt"
                for r in bob_refs
            ),
            f"Expected remote_evidence bob-obs.txt ref, got: {bob_refs!r}",
        )

        # Negative control: sender returned, receiver failed honestly!
        self.assertEqual(by_step["s5_drop_send"]["run_outcome"], "returned")
        self.assertEqual(by_step["s6_drop_obs"]["run_outcome"], "failed")
        self.assertNotEqual(by_step["s5_drop_send"]["run_outcome"], by_step["s6_drop_obs"]["run_outcome"])

        # Export combined ZIP bundle and verify CSV/JSONL/JSON-LD + SHA256SUMS
        _, _, zip_raw = export.export_journal_bundle(scope="run", scenario_run_id=run_info["id"], formats=["package"])
        with zipfile.ZipFile(io.BytesIO(zip_raw), "r") as zf:
            csv_txt = zf.read("journal.csv").decode("utf-8-sig")
            self.assertIn("Execution Host", csv_txt)
            self.assertIn("host-mac-sim", csv_txt)
            self.assertIn("CORR-DROP", csv_txt)
            jsonld = json.loads(zf.read("gtd-provenance.jsonld").decode("utf-8"))
            self.assertIn("host-mac-sim", json.dumps(jsonld))
            for line in zf.read("SHA256SUMS.txt").decode("utf-8").strip().splitlines():
                exp_sha, rel_name = line.split(None, 1)
                self.assertEqual(hashlib.sha256(zf.read(rel_name.strip())).hexdigest(), exp_sha)

        # Query aliases work
        res = journal_store.query_entries({"where_clause": "host = 'host-mac-sim'"})
        self.assertEqual(len(res["entries"]), 3)

    def test_failure_modes_and_security_controls(self) -> None:
        node_work = self.tmp_dir / "fault-work"
        proc, info = _spawn_node(node_work, node_id="host-fault", allow_fault_injection=True)
        self._procs.append(proc)
        client = RemoteNodeClient(info["url"], token="test-secret-token")

        # 1. Unauthorized token rejected (401)
        bad_client = RemoteNodeClient(info["url"], token="wrong-token")
        code, _ = bad_client.submit_job({"action_id": "synthetic.echo_observation"})
        self.assertEqual(code, 401)

        # 2. Malformed JSON rejected (400)
        req = Request(
            info["url"] + "/v1/jobs", data=b"{not-json",
            headers={"Authorization": "Bearer test-secret-token", "Content-Type": "application/json"},
            method="POST",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req, timeout=3)
        self.assertEqual(ctx.exception.code, 400)

        # 3. Unsupported capability / arbitrary shell rejected (400)
        c1, _ = client.submit_job({
            "node_id": "host-fault", "scenario_run_id": "r1", "step_id": "st1",
            "device_id": "d1", "idempotency_key": "k-bad-act", "action_id": "os.system",
        })
        self.assertEqual(c1, 400)
        c2, _ = client.submit_job({
            "node_id": "host-fault", "scenario_run_id": "r1", "step_id": "st1",
            "device_id": "d1", "idempotency_key": "k-shell", "action_id": "synthetic.echo_observation",
            "command": "whoami",
        })
        self.assertEqual(c2, 400)

        # 4. Wrong node identity rejected (400)
        c3, _ = client.submit_job({
            "node_id": "wrong-node", "scenario_run_id": "r1", "step_id": "st1",
            "device_id": "d1", "idempotency_key": "k-wrong", "action_id": "synthetic.echo_observation",
        })
        self.assertEqual(c3, 400)

        # 5. Path traversal artifact request rejected (400)
        req_trav = Request(
            info["url"] + "/v1/jobs/job-abc/artifacts/..%2F..%2Fsecret.txt",
            headers={"Authorization": "Bearer test-secret-token"},
        )
        with self.assertRaises(HTTPError) as ctx2:
            urlopen(req_trav, timeout=3)
        self.assertIn(ctx2.exception.code, {400, 404})

        # 6. Duplicate idempotency_key deduplicates identical payloads (200) and rejects divergent payloads (409)
        _, sub1 = client.submit_job({
            "node_id": "host-fault", "scenario_run_id": "r1", "step_id": "dup1",
            "device_id": "d1", "idempotency_key": "k-dup-1", "action_id": "synthetic.echo_observation",
            "parameters": {"value": "once"},
        })
        time.sleep(0.2)
        code_dup, sub2 = client.submit_job({
            "node_id": "host-fault", "scenario_run_id": "r1", "step_id": "dup1",
            "device_id": "d1", "idempotency_key": "k-dup-1", "action_id": "synthetic.echo_observation",
            "parameters": {"value": "once"},
        })
        self.assertEqual(code_dup, 200)
        self.assertTrue(sub2.get("deduplicated"))
        self.assertEqual(sub1["job_id"], sub2["job_id"])

        code_conflict, _ = client.submit_job({
            "node_id": "host-fault", "scenario_run_id": "r1", "step_id": "dup1",
            "device_id": "d1", "idempotency_key": "k-dup-1", "action_id": "synthetic.echo_observation",
            "parameters": {"value": "twice"},
        })
        self.assertEqual(code_conflict, 409)

        # 6b. H9 / M2 / M3 input validation: bad attempt_index (400), non-JSON Content-Type (415), unsafe run ID (400)
        code_bad_att, _ = client.submit_job({
            "node_id": "host-fault", "scenario_run_id": "r1", "step_id": "att1",
            "device_id": "d1", "attempt_index": "abc", "idempotency_key": "k-bad-att",
            "action_id": "synthetic.echo_observation",
        })
        self.assertEqual(code_bad_att, 400)
        req_ct = Request(
            info["url"] + "/v1/jobs",
            data=json.dumps({"action_id": "synthetic.echo_observation"}).encode("utf-8"),
            headers={"Authorization": "Bearer test-secret-token", "Content-Type": "text/plain"},
            method="POST",
        )
        with self.assertRaises(HTTPError) as ctx_ct:
            urlopen(req_ct, timeout=3)
        self.assertEqual(ctx_ct.exception.code, 415)
        code_bad_run, _ = client.submit_job({
            "node_id": "host-fault", "scenario_run_id": "../../evil", "step_id": "s1",
            "device_id": "d1", "idempotency_key": "k-bad-run",
            "action_id": "synthetic.echo_observation",
        })
        self.assertEqual(code_bad_run, 400)

        # 7. Cooperative cancellation mid-delay
        _, sub_del = client.submit_job({
            "node_id": "host-fault", "scenario_run_id": "r1", "step_id": "slow1",
            "device_id": "d1", "idempotency_key": "k-slow-1", "action_id": "synthetic.delay",
            "parameters": {"delay_s": 10.0},
        })
        time.sleep(0.1)
        _, cancelled = client.cancel_job(sub_del["job_id"])
        self.assertEqual(cancelled["state"], "cancelled")

        # 7b. H7: cancelled state is never overwritten back to 'passed' on a fast job
        _, sub_fast = client.submit_job({
            "node_id": "host-fault", "scenario_run_id": "r1", "step_id": "fast1",
            "device_id": "d1", "idempotency_key": "k-fast-cancel", "action_id": "synthetic.write_artifact",
            "parameters": {"filename": "fast.txt", "content": "fast-content"},
        })
        _, fast_after_cancel = client.cancel_job(sub_fast["job_id"])
        if fast_after_cancel["state"] == "cancelled":
            time.sleep(0.15)
            _, fast_final = client.get_job(sub_fast["job_id"])
            self.assertNotEqual(fast_final["state"], "passed")

        # 8. Disconnect mid-action -> uncertain (never returned!)
        exec_fn = make_remote_node_executor({"id": "host-fault", "platform": "ios", "endpoint_url": info["url"]})
        out_disc = self.tmp_dir / "out-disc"
        comp = exec_fn({
            "id": "synthetic", "name": "Synthetic", "scenario_run_id": "r1", "node_id": "st-disc",
            "device_id": "d1", "platform": "ios", "fault": "disconnect_mid_action",
            "steps": [{"action": "synthetic.echo_observation", "inputs": {}}],
        }, "SYNTH-1", out_disc, 5.0, threading.Event())
        self.assertNotEqual(comp.exit_code, 0)
        rep = json.loads((out_disc / "results.json").read_text(encoding="utf-8"))
        self.assertEqual(next(iter(rep["scenarios"].values()))["status"], "INCONCLUSIVE")

        # 9. Corrupt artifact SHA-256 mismatch rejected honestly
        out_corr = self.tmp_dir / "out-corr"
        comp_art = exec_fn({
            "id": "synthetic", "name": "Synthetic", "scenario_run_id": "r1", "node_id": "st-art",
            "device_id": "d1", "platform": "ios", "fault": "corrupt_artifact",
            "steps": [{"action": "synthetic.write_artifact", "inputs": {"filename": "check.txt", "content": "ok"}}],
        }, "SYNTH-1", out_corr, 5.0, threading.Event())
        self.assertNotEqual(comp_art.exit_code, 0)
        self.assertIn("SHA-256", comp_art.output)

        # 10. Node unavailable before dispatch -> pre_activity_not_started
        dead_exec = make_remote_node_executor({"id": "host-dead", "platform": "ios", "endpoint_url": "http://127.0.0.1:1"})
        out_dead = self.tmp_dir / "out-dead"
        comp_dead = dead_exec({
            "id": "synthetic", "name": "Synthetic", "scenario_run_id": "r1", "node_id": "st-dead",
            "device_id": "d1", "platform": "ios",
            "steps": [{"action": "synthetic.echo_observation", "inputs": {}}],
        }, "SYNTH-1", out_dead, 2.0, threading.Event())
        self.assertEqual(comp_dead.termination_reason, "remote_unavailable")

        # 11. Exit after side effect before reply -> side effect ran ONCE, controller reports uncertain (no retry!)
        marker = "side-effect.done"
        out_exit = self.tmp_dir / "out-exit"
        comp_exit = exec_fn({
            "id": "synthetic", "name": "Synthetic", "scenario_run_id": "r1", "node_id": "st-exit",
            "device_id": "d1", "platform": "ios", "fault": "exit_after_execute_before_reply",
            "steps": [{"action": "synthetic.echo_observation", "inputs": {"side_effect_marker": marker}}],
        }, "SYNTH-1", out_exit, 5.0, threading.Event())
        self.assertNotEqual(comp_exit.exit_code, 0)
        self.assertTrue((node_work / marker).is_file())
        rep_exit = json.loads((out_exit / "results.json").read_text(encoding="utf-8"))
        self.assertEqual(next(iter(rep_exit["scenarios"].values()))["status"], "INCONCLUSIVE")

        # 12. Node restart recovers persisted durable jobs (monotonic seq continues)
        _stop_node(proc)
        rt_restarted = RemoteNodeRuntime(node_id="host-fault", platform_target="ios", workdir=node_work)
        self.assertGreaterEqual(rt_restarted.health()["monotonic_seq"], 3)

    def test_journal_ingest_dedup_conflict_verdict_strip_clock_offset_and_traversal(self) -> None:
        base_env = {
            "execution_host_id": "host-mac-1",
            "scenario_run_id": "srun-ing-1",
            "step_id": "step-a",
            "attempt_index": 1,
            "device_id": "dev-ios-1",
            "device_platform": "ios",
            "correlation_id": "CORR-ING-1",
            "source_occurred_at": "2026-12-27T01:00:00.000+00:00",
            "source_finished_at": "2026-12-27T01:00:01.000+00:00",
            "source_monotonic_seq": 10,
            "clock_offset_ms": 5000,
            "clock_uncertainty_ms": 120,
            "state": "passed",
            "practitioner_outcome": "confirmed",  # forged — must be stripped!
            "truth_domain": "reviewed",  # forged — must be downgraded!
            "payload_sha256": "a" * 64,
        }
        r1 = journal_store.ingest_remote_observation(base_env)
        self.assertEqual(r1["practitioner_outcome"], "unreviewed")
        self.assertEqual(r1["truth_domain"], "execution_reported")
        self.assertEqual(r1["source_occurred_at"], "2026-12-27T01:00:00.000+00:00")
        self.assertNotEqual(r1["controller_received_at"], r1["source_occurred_at"])
        self.assertEqual(r1["clock_offset_ms"], 5000)

        # Identical redelivery deduplicates cleanly
        r2 = journal_store.ingest_remote_observation(base_env)
        self.assertTrue(r2.get("deduplicated"))
        self.assertEqual(r1["id"], r2["id"])

        # Divergent payload_sha256 on same source_key raises ConflictError!
        conflict_env = {**base_env, "payload_sha256": "b" * 64}
        with self.assertRaises(wb.ConflictError):
            journal_store.ingest_remote_observation(conflict_env)

        # Empty/unknown/disconnected outcome MUST map to 'uncertain', NEVER 'returned'!
        r_empty = journal_store.ingest_remote_observation({
            **base_env, "source_key": "remote:empty:1", "state": "", "execution_outcome": "", "payload_sha256": "c" * 64,
        })
        self.assertEqual(r_empty["run_outcome"], "uncertain")

        # Path traversal & mismatched SHA-256 artifact blobs rejected
        good_bytes = b"verified log line\n"
        good_sha = hashlib.sha256(good_bytes).hexdigest()
        with self.assertRaises(PermissionError):
            journal_store.ingest_remote_observation(
                {**base_env, "source_key": "remote:trav:1", "payload_sha256": "d" * 64,
                 "artifacts": [{"name": "../escape.txt", "sha256": good_sha}]},
                artifact_blobs={"../escape.txt": good_bytes},
            )
        with self.assertRaises(ValueError):
            journal_store.ingest_remote_observation(
                {**base_env, "source_key": "remote:badsha:1", "payload_sha256": "e" * 64,
                 "artifacts": [{"name": "ok.txt", "sha256": "f" * 64}]},
                artifact_blobs={"ok.txt": good_bytes},
            )
        r_art = journal_store.ingest_remote_observation(
            {**base_env, "source_key": "remote:art:1", "payload_sha256": "1" * 64,
             "artifacts": [{"name": "ok.txt", "sha256": good_sha}]},
            artifact_blobs={"ok.txt": good_bytes},
        )
        self.assertEqual(len(r_art["evidence_refs"]), 1)
        art_rel = r_art["evidence_refs"][0]["path"]
        self.assertTrue((wb.DATA / art_rel).is_file())

    def test_macos_capability_probe_parser_and_windows_honesty(self) -> None:
        # Honest Windows probe reports macOS tools unavailable
        win_probe = probe_host_capabilities(platform_target="ios", host_os_override="Windows")
        self.assertFalse(win_probe["ios_simulator_ready"])
        self.assertFalse(win_probe["ios_physical_prereqs_present"])
        self.assertIn("xcodebuild", win_probe["missing_prerequisites"])
        self.assertIn("xcrun", win_probe["missing_prerequisites"])

        # Simulated macOS Darwin probe parses simctl/xctrace/codesigning accurately
        def fake_runner(cmd: list[str]) -> tuple[int, str, str]:
            key = " ".join(cmd)
            if key == "xcodebuild -version":
                return 0, "Xcode 26.1\nBuild version 17A100", ""
            if key == "xcode-select -p":
                return 0, "/Applications/Xcode.app/Contents/Developer", ""
            if key == "xcrun --version":
                return 0, "xcrun version 70.", ""
            if key == "appium --version":
                return 0, "3.6.0", ""
            if key == "node --version":
                return 0, "v24.19.0", ""
            if key == "appium driver list --installed --json":
                return 0, json.dumps({"xcuitest": {"version": "9.0.0"}}), ""
            if key == "xcrun simctl list runtimes --json":
                return 0, json.dumps({"runtimes": [{"identifier": "com.apple.CoreSimulator.SimRuntime.iOS-26-2", "name": "iOS 26.2", "version": "26.2", "platform": "iOS", "isAvailable": True}]}), ""
            if key == "xcrun simctl list devices --json":
                return 0, json.dumps({"devices": {"com.apple.CoreSimulator.SimRuntime.iOS-26-2": [{"name": "iPhone 16", "udid": "11111111-2222-3333-4444-555555555555", "state": "Booted", "isAvailable": True}]}}), ""
            if key == "xcrun xctrace list devices":
                return 0, "== Devices ==\nLab Mac mini (00001111-2222333344445555)\nSynthetic Test iPhone (26.2) (00008120-0011223344556677)\n== Simulators ==\niPhone 16 (26.2) (11111111-2222-3333-4444-555555555555)\n", ""
            if key == "security find-identity -v -p codesigning":
                return 0, '  1) ABC123 "Apple Development: Lab Tester (TEAMID1234)"\n     1 valid identities found', ""
            return 1, "", "not found"

        mac_probe = probe_host_capabilities(
            platform_target="ios",
            host_os_override="Darwin",
            command_runner=fake_runner,
            which_fn=lambda b: f"/opt/homebrew/bin/{b}" if b in {"node", "appium"} else None,
            puma_version_probe=lambda: "7.1.0",
        )
        self.assertTrue(mac_probe["ios_simulator_ready"])
        self.assertTrue(mac_probe["ios_physical_prereqs_present"])
        self.assertEqual(len(mac_probe["ios_simulators"]), 1)
        self.assertEqual(len([d for d in mac_probe["ios_physical_candidates"] if d["kind"] == "physical_candidate"]), 1)
        self.assertFalse(mac_probe["execution_evidence_claimed"])

    def test_local_only_execution_requires_no_remote_node(self) -> None:
        out_dir = self.tmp_dir / "local-only"
        comp = execute_local_synthetic_step({
            "id": "synthetic", "name": "Synthetic", "scenario_run_id": "loc-1", "node_id": "n1",
            "device_id": "dev-local", "platform": "android",
            "steps": [{"action": "synthetic.echo_observation", "inputs": {"value": "local-ok"}}],
        }, "SYNTH-LOC", out_dir, 5.0, threading.Event())
        self.assertEqual(comp.exit_code, 0)
        rep = json.loads((out_dir / "results.json").read_text(encoding="utf-8"))
        self.assertEqual(rep["metadata"]["execution_host_id"], "local")
        self.assertEqual(next(iter(rep["scenarios"].values()))["status"], "PASS")

    def test_worker_d_remediation_regressions(self) -> None:
        from puma_canvas.engine import compiler, validator

        # C1: validator and compiler reject app_id='synthetic' on non-synthetic/physical devices
        phys_dev = {
            "id": "dev-phys-1", "serial": "ZY22ABC123", "alias": "Physical Phone",
            "platform": "android", "form_factor": "physical", "is_synthetic": False,
            "device_origin": "physical", "host_id": "local", "active_epoch_id": "ep-1",
        }
        ts = wb.now()
        with wb.transaction() as db:
            db.execute(
                "INSERT OR REPLACE INTO devices VALUES (?, ?, ?, ?, ?)",
                (phys_dev["id"], phys_dev["serial"], phys_dev["alias"], ts, json.dumps({
                    "state": "device", "platform": "android", "form_factor": "physical",
                    "is_synthetic": False, "device_origin": "physical", "host_id": "local",
                })),
            )
        bad_scn = {
            "id": "scn-c1",
            "name": "C1 Containment Test",
            "nodes": [{
                "id": "n-syn", "kind": "action", "app_id": "synthetic",
                "action_id": "synthetic.echo_observation", "label": "Bad synthetic on physical",
                "device_id": "dev-phys-1", "inputs": {},
            }],
            "edges": [],
        }
        val_res = validator.validate_scenario(bad_scn, require_live_devices=False)
        self.assertFalse(val_res.get("valid", True))
        self.assertTrue(any("synthetic" in json.dumps(e).lower() for e in (val_res.get("errors") or val_res.get("semantic_errors") or [val_res])))
        with self.assertRaises(PermissionError):
            compiler.compile_node_config(bad_scn["nodes"][0], bad_scn, {"dev-phys-1": phys_dev}, 1)

        # H2: duplicate id raises IntegrityError without appending to ledger.jsonl
        ledger_path = wb.DATA / "ledger.jsonl"
        first = journal_store.ingest_remote_observation({
            "execution_host_id": "host-h2", "scenario_run_id": "srun-h2", "step_id": "s1",
            "device_id": "dev-h2", "state": "passed", "payload_sha256": "a" * 64,
        })
        lines_before = ledger_path.read_text(encoding="utf-8").splitlines() if ledger_path.is_file() else []
        conn = sqlite3.connect(str(wb.DATA / "workbench.sqlite3"))
        conn.row_factory = sqlite3.Row
        try:
            with self.assertRaises(sqlite3.IntegrityError):
                journal_store._insert_entry_row(conn, {
                    "id": first["id"], "entry_kind": "automated_action",
                    "device_id": "dev-h2", "source_key": "remote:h2:unique-dup-id",
                    "payload_sha256": "a" * 64,
                })
            conn.rollback()
        finally:
            conn.close()
        lines_after = ledger_path.read_text(encoding="utf-8").splitlines() if ledger_path.is_file() else []
        self.assertEqual(len(lines_after), len(lines_before))

        # H3: _insert_entry_row inside open caller transaction preserves rollback of prior DML
        conn2 = sqlite3.connect(str(wb.DATA / "workbench.sqlite3"))
        conn2.row_factory = sqlite3.Row
        try:
            conn2.execute("CREATE TABLE IF NOT EXISTS _h3_probe (v TEXT)")
            conn2.commit()
            conn2.execute("BEGIN")
            conn2.execute("INSERT INTO _h3_probe (v) VALUES ('should-rollback')")
            journal_store._insert_entry_row(conn2, {
                "id": "je-h3-rollback", "entry_kind": "automated_action",
                "device_id": "dev-h3", "source_key": "remote:h3:rollback",
                "execution_host_id": "host-h3", "payload_sha256": "2" * 64,
            })
            conn2.rollback()
            cnt = conn2.execute("SELECT COUNT(*) FROM _h3_probe WHERE v = 'should-rollback'").fetchone()[0]
            self.assertEqual(cnt, 0)
            je_cnt = conn2.execute("SELECT COUNT(*) FROM journal_entries WHERE id = 'je-h3-rollback'").fetchone()[0]
            self.assertEqual(je_cnt, 0)
        finally:
            conn2.close()

        # H4: duplicate source_key where one side has empty payload_sha256 and the other is non-empty raises ConflictError
        journal_store.ingest_remote_observation({
            "execution_host_id": "host-h4", "scenario_run_id": "srun-h4", "step_id": "s1",
            "device_id": "dev-h4", "source_key": "remote:h4:mixed", "state": "passed",
            "payload_sha256": "",
        })
        with self.assertRaises(wb.ConflictError):
            journal_store.ingest_remote_observation({
                "execution_host_id": "host-h4", "scenario_run_id": "srun-h4", "step_id": "s1",
                "device_id": "dev-h4", "source_key": "remote:h4:mixed", "state": "passed",
                "payload_sha256": "3" * 64,
            })

        # H5: state='passed' + execution_outcome='uncertain' -> INCONCLUSIVE (never PASS)
        fake_resp = {
            "job_id": "job-h5", "node_id": "host-h5", "state": "passed",
            "execution_outcome": "uncertain", "platform": "ios", "artifacts": [],
            "observation": {}, "source_occurred_at": "2026-12-27T01:00:00.000+00:00",
        }
        with mock.patch.object(RemoteNodeClient, "health", return_value={"contract": "canvas.remote-node/1", "node_id": "host-h5"}), \
             mock.patch.object(RemoteNodeClient, "submit_job", return_value=(200, fake_resp)):
            exec_h5 = make_remote_node_executor({"id": "host-h5", "platform": "ios", "endpoint_url": "http://127.0.0.1:9"})
            out_h5 = self.tmp_dir / "out-h5"
            comp_h5 = exec_h5({
                "id": "synthetic", "name": "Synthetic", "scenario_run_id": "r-h5", "node_id": "st-h5",
                "device_id": "d-h5", "platform": "ios",
                "steps": [{"action": "synthetic.echo_observation", "inputs": {}}],
            }, "SYNTH-H5", out_h5, 5.0, threading.Event())
        self.assertNotEqual(comp_h5.exit_code, 0)
        rep_h5 = json.loads((out_h5 / "results.json").read_text(encoding="utf-8"))
        self.assertEqual(next(iter(rep_h5["scenarios"].values()))["status"], "INCONCLUSIVE")

        # M5: built-in 'local' host endpoint_url cannot be overwritten
        with self.assertRaises(ValueError):
            farm_service.upsert_host({"id": "local", "endpoint_url": "http://127.0.0.1:9999"})

        # M6: ingest_remote_observation rejects execution_host_id='local'
        with self.assertRaises(ValueError):
            journal_store.ingest_remote_observation({
                "execution_host_id": "local", "scenario_run_id": "srun-m6",
                "step_id": "s1", "device_id": "dev-m6", "state": "passed",
            })


if __name__ == "__main__":
    unittest.main()
