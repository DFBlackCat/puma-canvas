"""End-to-end runtime integration tests for PUMA Canvas 0.7.0-beta.3.

Exercises complete call paths:
  HTTP route / API -> scenario_engine / action_runner -> SQLite / Journal -> Exports
against isolated temporary profiles and mocked device/ADB boundaries (no physical handsets).
"""
from __future__ import annotations

import copy
import csv
from hashlib import sha256
from http.server import ThreadingHTTPServer
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.error
import urllib.request
import zipfile

from openpyxl import load_workbook

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import action_catalog
import action_runner
import export
import journal_store
from puma_canvas import device_provider as dp
from puma_canvas.engine import device_file_chain, manual_checkpoint, recovery
from puma_canvas.engine.executor import _RunnerCompletion
import scenario_engine as se
import server
import workbench as wb


def _hex(label: str) -> str:
    return sha256(label.encode("utf-8")).hexdigest()


def _write_step_report(
    node_out: Path,
    *,
    action_id: str,
    step_label: str,
    returned: object = "ok",
    status: str = "PASS",
    produced_file_receipts: list[dict] | None = None,
    consumed_file_verifications: list[dict] | None = None,
) -> Path:
    report_dir = node_out / "WB-SYNTH"
    report_dir.mkdir(parents=True, exist_ok=True)
    case_id = f"step-01-{action_id}"
    row: dict = {
        "action": step_label,
        "expected": "ok",
        "status": status,
        "utc": wb.now(),
        "observed": {"returned": returned},
        "execution_stage": "activity_returned",
        "outcome_status": "activity_returned",
        "retry_eligible": False,
        "reconciliation_reason": "Completed cleanly.",
        "duration_ms": 25,
    }
    if produced_file_receipts is not None:
        row["produced_file_receipts"] = produced_file_receipts
        row["observed"]["produced_file_receipts"] = produced_file_receipts
    if consumed_file_verifications is not None:
        row["consumed_file_verifications"] = consumed_file_verifications
        row["observed"]["consumed_file_verifications"] = consumed_file_verifications
    payload = {
        "metadata": {
            "attempt_id": f"att-{case_id}",
            "observed_app_version": "1.0.0",
            "supported_version": "1.0.0",
            "commit": "a" * 40,
            "registry_version": 1,
        },
        "scenarios": {case_id: row},
    }
    report_path = report_dir / "results.json"
    report_path.write_text(json.dumps(payload), encoding="utf-8")
    return report_path


def _fake_action_definitions() -> dict[str, dict]:
    return {
        "demo_files": {
            "id": "demo_files",
            "name": "Demo Files",
            "package": "org.example.files",
            "platform": "android",
            "version": "1.0.0",
            "commit": "a" * 40,
            "session_fields": [],
            "actions": [
                {
                    "id": "create_file",
                    "label": "Create file",
                    "return_type": "str",
                    "fields": [{"name": "filename", "kind": "text", "type": "str", "required": False}],
                    "output": {"has_output": True, "type": "string", "device_local_file": True},
                },
                {
                    "id": "attach_file",
                    "label": "Attach file",
                    "return_type": "bool",
                    "fields": [{"name": "attachment_path", "kind": "text", "type": "str", "required": False}],
                    "output": {"has_output": True, "type": "boolean", "device_local_file": False},
                },
                {
                    "id": "noop",
                    "label": "No-op",
                    "return_type": "bool",
                    "fields": [],
                    "output": {"has_output": True, "type": "boolean", "device_local_file": False},
                },
            ],
        }
    }


def _fake_validate_scenario(scn: dict, **_kwargs) -> dict:
    return {
        "valid": True,
        "errors": [],
        "warnings": [],
        "fingerprint": _hex(f"fp-{scn.get('id', '')}-{scn.get('revision', 1)}"),
    }


class _TrackingDeviceProvider(dp.DeviceProvider):
    def __init__(self, devices: list[dict], snapshots: dict[str, dict]) -> None:
        self.devices = copy.deepcopy(devices)
        self.snapshots = copy.deepcopy(snapshots)
        self.discover_calls = 0
        self.acquired: list[dp.ReservationLease] = []
        self.released: list[str] = []
        self.active_leases: set[str] = set()
        self.snapshot_calls: list[str] = []

    def discover_devices(self) -> list[dict]:
        self.discover_calls += 1
        return copy.deepcopy(self.devices)

    def resolve_identity(self, device_ref: str) -> dict:
        for d in self.devices:
            if d["id"] == device_ref or d.get("serial") == device_ref:
                return copy.deepcopy(d)
        raise LookupError(f"Unknown device '{device_ref}'.")

    def check_readiness(self, device_ids):
        return {"overall": "ready", "ready": True, "devices": {d: {"ready": True} for d in device_ids}}

    def get_app_inventory(self, device_id: str) -> list[dict]:
        return copy.deepcopy(self.snapshots.get(device_id, {}).get("apps", []))

    def acquire_reservation(self, device_ids, owner: str = "") -> dp.ReservationLease:
        lease = dp.ReservationLease(
            lease_id=f"custom-lease-{len(self.acquired) + 1}",
            owner=owner,
            device_ids=tuple(device_ids),
            serials=tuple(d.get("serial", "") for d in self.devices if d["id"] in device_ids),
            fences={},
            acquired_at=wb.now(),
            provider="custom_test_farm",
        )
        self.acquired.append(lease)
        self.active_leases.add(lease.lease_id)
        return lease

    def release_reservation(self, lease: dp.ReservationLease) -> None:
        self.released.append(lease.lease_id)
        self.active_leases.discard(lease.lease_id)

    def capture_environment_snapshot(self, device_id: str) -> dict:
        self.snapshot_calls.append(device_id)
        # Return live reference intentionally to verify caller deep-copies for isolation.
        return self.snapshots[device_id]

    def get_capabilities(self, device_id: str) -> dict:
        return {"device_id": device_id, "environment_kind": "virtual", "transport": "farm"}


class RuntimeIntegrationB3Tests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name).resolve()
        self.ownership_dir = self.data_dir / "ownership"
        self.ownership_dir.mkdir(parents=True, exist_ok=True)

        p_data = mock.patch.object(wb, "DATA", self.data_dir)
        p_prev = mock.patch.object(wb, "PREVIEW_ONLY", False)
        p_env = mock.patch.dict("os.environ", {"PUMA_DEVICE_OWNERSHIP_DIR": str(self.ownership_dir)}, clear=False)
        for p in (p_data, p_prev, p_env):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(dp.reset_device_provider)
        wb.setup()

        self.dev_id = "dev-synth-alpha"
        self.dev_serial = "SYNTH-ALPHA-001"
        self.dev_epoch = "epoch-alpha-v1"
        self.dev_record = {
            "id": self.dev_id,
            "alias": "Alice Synth",
            "serial": self.dev_serial,
            "state": "device",
            "transport": "Simulated fixture",
            "device_origin": "synthetic",
            "origin_provenance": "synthetic_fixture",
            "is_synthetic": True,
            "recorded_device_kind": "synthetic",
            "manufacturer": "Google",
            "model": "Pixel 8 Synth",
            "android": "14",
            "timezone": "Europe/London",
            "clock_offset_ms": 125,
            "active_epoch_id": self.dev_epoch,
            "packages": [{"package": "org.example.files", "app_version": "1.0.0"}],
        }
        with wb.transaction() as db:
            db.execute(
                "INSERT INTO devices(id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
                (self.dev_id, self.dev_serial, self.dev_record["alias"], wb.now(), json.dumps(self.dev_record)),
            )
            db.execute(
                "INSERT OR IGNORE INTO device_epochs(id, device_id, epoch_number, label, reason, started_at, ended_at, is_active) VALUES (?, ?, 1, ?, '', ?, '', 1)",
                (self.dev_epoch, self.dev_id, "Initial Epoch", wb.now()),
            )

        p_devs = mock.patch.object(wb, "devices", side_effect=lambda: [copy.deepcopy(self.dev_record)])
        p_defs = mock.patch.object(action_catalog, "definitions", return_value=_fake_action_definitions())
        p_val = mock.patch.object(se, "validate_scenario", side_effect=_fake_validate_scenario)
        p_models = mock.patch.object(action_catalog, "app_state_models", return_value={})
        for p in (p_devs, p_defs, p_val, p_models):
            p.start()
            self.addCleanup(p.stop)

        class _TestServer(ThreadingHTTPServer):
            preview = False

        self.httpd = _TestServer(("127.0.0.1", 0), server.Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop_server)

    def _stop_server(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    def _http(self, method: str, path: str, body: dict | None = None):
        headers = {"X-PUMA-Token": server.TOKEN}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    def _single_node_scenario(self, name: str = "B3 Test Scenario") -> dict:
        return se.save_scenario({
            "name": name,
            "seed": 7,
            "nodes": [
                {
                    "id": "n1",
                    "kind": "action",
                    "app_id": "demo_files",
                    "action_id": "noop",
                    "label": "Run noop",
                    "device_id": self.dev_id,
                    "inputs": {},
                    "preconditions": {"require_app_version": False},
                    "ground_truth": {"capture_screenshot": False, "record_gtl": False},
                }
            ],
            "edges": [],
        })

    def test_custom_device_provider_end_to_end_and_release_on_error_and_cancel(self) -> None:
        live_snap = {
            "device_id": self.dev_id,
            "serial": self.dev_serial,
            "alias": "Alice Historical Name",
            "manufacturer": "Google",
            "model": "Pixel 8 Farm",
            "android_version": "14",
            "build_fingerprint": "farm/fp/1",
            "clock_offset_ms": 275,
            "timezone": "Europe/London",
            "clock_measured_at": "2026-12-20T10:00:00.000+00:00",
            "device_epoch_id": "epoch-farm-snap-9",
            "apps": [{"package": "org.example.files", "app_version": "1.0.0"}],
            "captured_at": "2026-12-20T10:01:00.000+00:00",
        }
        farm_device = {**copy.deepcopy(self.dev_record), "alias": "Farm Discovered Alice"}
        provider = _TrackingDeviceProvider([farm_device], {self.dev_id: live_snap})
        dp.set_device_provider(provider)

        # 1) HTTP API routes consult the custom DeviceProvider.
        st_get, devs_get = self._http("GET", "/api/devices")
        self.assertEqual(st_get, 200)
        self.assertEqual(devs_get[0]["alias"], "Farm Discovered Alice")
        self.assertIn("color", devs_get[0])

        st_disc1, disc1 = self._http("POST", "/api/discover", {})
        self.assertEqual(st_disc1, 200)
        self.assertEqual(disc1[0]["alias"], "Farm Discovered Alice")

        st_disc2, disc2 = self._http("POST", "/api/devices/discover", {})
        self.assertEqual(st_disc2, 200)
        self.assertEqual(disc2[0]["alias"], "Farm Discovered Alice")
        self.assertEqual(provider.discover_calls, 3)

        # 2) Success run acquires lease, captures immutable snapshot, releases lease.
        scn = self._single_node_scenario("Provider E2E")

        def ok_exec(cfg, _serial, node_out, _timeout_s, _cancel):
            _write_step_report(node_out, action_id="noop", step_label="Run noop", returned=True)
            return _RunnerCompletion(0, "ok")

        run_ok = se.start_scenario_execution(scn, synchronous=True, node_executor=ok_exec, skip_live_check=True)
        self.assertEqual(run_ok["state"], "completed")
        self.assertEqual(len(provider.acquired), 1)
        self.assertEqual(len(provider.released), 1)
        self.assertEqual(provider.active_leases, set())
        self.assertEqual(provider.snapshot_calls, [self.dev_id])

        # Mutate provider's live snapshot AFTER the run; persisted history must stay immutable.
        provider.snapshots[self.dev_id]["alias"] = "MUTATED LATER"
        provider.snapshots[self.dev_id]["clock_offset_ms"] = -9999

        j_rows = [
            e for e in journal_store.list_entries(scenario_run_id=run_ok["id"])["entries"]
            if e.get("node_id") == "n1"
        ]
        self.assertTrue(j_rows)
        j_entry = j_rows[0]
        self.assertEqual(j_entry["device_epoch_id"], "epoch-farm-snap-9")
        self.assertEqual(j_entry["device_snapshot"]["alias"], "Alice Historical Name")
        self.assertEqual(j_entry["device_snapshot"]["clock_offset_ms"], 275)

        # Verify Journal CSV, HTML, JSON manifest, and ZIP package preserve snapshot + epoch.
        _, _, csv_b = export.export_journal_bundle(scope="run", scenario_run_id=run_ok["id"], formats=["csv"])
        csv_text = csv_b.decode("utf-8-sig")
        self.assertIn("epoch-farm-snap-9", csv_text)
        self.assertIn("Alice Historical Name", csv_text)
        csv_rows = list(csv.reader(io.StringIO(csv_text)))
        self.assertEqual(csv_rows[0][-5:], ["Origin", "Truth Domain", "Expected Artefact", "Media Descriptor", "Retracted"])

        _, _, man_b = export.export_journal_bundle(scope="run", scenario_run_id=run_ok["id"], formats=["manifest"])
        man_obj = json.loads(man_b.decode("utf-8"))
        self.assertEqual(man_obj["entries"][0]["device_epoch_id"], "epoch-farm-snap-9")
        self.assertEqual(man_obj["entries"][0]["device_snapshot"]["alias"], "Alice Historical Name")

        _, _, html_b = export.export_journal_bundle(scope="run", scenario_run_id=run_ok["id"], formats=["html_dossier"])
        html_text = html_b.decode("utf-8")
        self.assertIn("epoch-farm-snap-9", html_text)
        self.assertIn("Alice Historical Name", html_text)

        _, _, zip_b = export.export_journal_bundle(scope="run", scenario_run_id=run_ok["id"], formats=["package"])
        with zipfile.ZipFile(io.BytesIO(zip_b), "r") as zf:
            open_first = zf.read("OPEN-FIRST.html").decode("utf-8")
            self.assertIn("epoch-farm-snap-9", open_first)
            self.assertIn("Alice Historical Name", open_first)

        # 3) Failure run still releases reservation.
        def boom_exec(_cfg, _serial, _node_out, _timeout_s, _cancel):
            raise RuntimeError("boom during execution")

        run_fail = se.start_scenario_execution(scn, synchronous=True, node_executor=boom_exec, skip_live_check=True)
        self.assertIn(run_fail["state"], {"failed", "completed_with_review"})
        self.assertEqual(len(provider.acquired), 2)
        self.assertEqual(len(provider.released), 2)
        self.assertEqual(provider.active_leases, set())

        # 4) Cancellation during execution still releases reservation.
        def cancel_exec(_cfg, _serial, _node_out, _timeout_s, cancel_ev):
            cancel_ev.set()
            return _RunnerCompletion(1, "cancelled")

        run_cancel = se.start_scenario_execution(scn, synchronous=True, node_executor=cancel_exec, skip_live_check=True)
        self.assertIn(run_cancel["state"], {"cancelled", "failed", "completed_with_review"})
        self.assertEqual(len(provider.acquired), 3)
        self.assertEqual(len(provider.released), 3)
        self.assertEqual(provider.active_leases, set())

        # 5) Default LocalAdbDeviceProvider path does NOT deadlock and restores wb.devices() on GET.
        dp.reset_device_provider()
        st_def, devs_def = self._http("GET", "/api/devices")
        self.assertEqual(st_def, 200)
        self.assertEqual(devs_def[0]["alias"], "Alice Synth")
        run_local = se.start_scenario_execution(scn, synchronous=True, node_executor=ok_exec, skip_live_check=True)
        self.assertEqual(run_local["state"], "completed")

    def test_dynamic_file_chain_producer_receipt_to_consumer_verify_journal_and_export(self) -> None:
        produced_path = "/sdcard/DCIM/Camera/b3_photo_001.jpg"
        file_bytes = b"fake-jpeg-bytes-for-b3-file-chain"
        file_sha = sha256(file_bytes).hexdigest()
        file_size = len(file_bytes)

        scn = se.save_scenario({
            "name": "Dynamic File Chain E2E",
            "seed": 11,
            "nodes": [
                {
                    "id": "producer",
                    "kind": "action",
                    "app_id": "demo_files",
                    "action_id": "create_file",
                    "label": "Create photo",
                    "device_id": self.dev_id,
                    "inputs": {"filename": "b3_photo_001.jpg"},
                    "preconditions": {"require_app_version": False},
                    "ground_truth": {"capture_screenshot": False, "record_gtl": False},
                },
                {
                    "id": "consumer",
                    "kind": "action",
                    "app_id": "demo_files",
                    "action_id": "attach_file",
                    "label": "Attach photo",
                    "device_id": self.dev_id,
                    "inputs": {},
                    "device_file_bindings": [
                        {"field": "attachment_path", "from_step": "producer", "port": "output"},
                    ],
                    "preconditions": {"require_app_version": False},
                    "ground_truth": {"capture_screenshot": False, "record_gtl": False},
                },
            ],
            "edges": [{"id": "e1", "from": "producer", "to": "consumer", "condition": "on_success"}],
        })

        observed_consumer_bindings: list[list[dict]] = []

        def fake_probe(_serial: str, dev_path: str, _content_uri: str = ""):
            if dev_path == produced_path:
                return {"size_bytes": file_size, "sha256": file_sha}
            return None

        def chain_exec(cfg, serial, node_out, _timeout_s, _cancel):
            action_id = cfg["steps"][0]["action"]
            row: dict = {"observed": {}, "status": "PASS", "outcome_status": "activity_returned"}
            if action_id == "create_file":
                receipts = action_runner._record_step_produced_files(
                    result={"device_path": produced_path, "mime": "image/jpeg"},
                    config=cfg,
                    step=cfg["steps"][0],
                    device=serial,
                    scoped_bench=None,
                    direct_hw_sha="",
                    metadata={"attempt_id": "att-producer"},
                    row=row,
                    ledger=None,
                    name="step-01-create_file",
                )
                self.assertEqual(len(receipts), 1)
                _write_step_report(
                    node_out,
                    action_id="create_file",
                    step_label="Create photo",
                    returned={"device_path": produced_path},
                    produced_file_receipts=row["produced_file_receipts"],
                )
                return _RunnerCompletion(0, "produced")
            else:
                observed_consumer_bindings.append(copy.deepcopy(cfg.get("device_file_bindings") or []))
                verified = action_runner._verify_consumer_file_bindings(
                    config=cfg,
                    step=cfg["steps"][0],
                    device=serial,
                    scoped_bench=None,
                    direct_hw_sha="",
                    row=row,
                    ledger=None,
                    name="step-01-attach_file",
                )
                self.assertEqual(len(verified), 1)
                self.assertTrue(verified[0]["verified"])
                _write_step_report(
                    node_out,
                    action_id="attach_file",
                    step_label="Attach photo",
                    returned=True,
                    consumed_file_verifications=row["consumed_file_verifications"],
                )
                return _RunnerCompletion(0, "consumed")

        with mock.patch.object(device_file_chain, "probe_device_file_adb", side_effect=fake_probe):
            run = se.start_scenario_execution(scn, synchronous=True, node_executor=chain_exec, skip_live_check=True)

        self.assertEqual(run["state"], "completed", msg=json.dumps({"summary": run.get("summary"), "log": run.get("log_text"), "nodes": run.get("nodes")}, indent=2))
        with wb.transaction() as db:
            db_receipts = device_file_chain.list_produced_files(db, run["id"], "producer")
        self.assertEqual(len(db_receipts), 1)
        receipt_id = db_receipts[0]["receipt_id"]
        self.assertEqual(db_receipts[0]["sha256"], file_sha)
        self.assertEqual(observed_consumer_bindings[0][0]["receipt_id"], receipt_id)

        # Journal entries attribute producer receipt and consumer verified binding.
        entries = journal_store.list_entries(scenario_run_id=run["id"])["entries"]
        by_node = {e["node_id"]: e for e in entries}
        prod_refs = by_node["producer"]["evidence_refs"]
        cons_refs = by_node["consumer"]["evidence_refs"]
        self.assertTrue(any(r.get("kind") == "device_file_receipt" and r.get("receipt_id") == receipt_id for r in prod_refs))
        self.assertTrue(any(r.get("kind") == "verified_file_binding" and r.get("receipt_id") == receipt_id for r in cons_refs))

        # Exports retain receipt attribution.
        _, _, csv_b = export.export_journal_bundle(scope="run", scenario_run_id=run["id"], formats=["csv"])
        csv_text = csv_b.decode("utf-8-sig")
        self.assertIn(receipt_id, csv_text)
        self.assertIn("device_file_receipt", csv_text)
        self.assertIn("verified_file_binding", csv_text)

        # Fail-closed check: drifted live SHA-256 on consumer rejects without dispatch.
        drifted_cfg = {
            "id": "demo_files",
            "device_id": self.dev_id,
            "device_file_bindings": [{"field": "attachment_path", "receipt_id": receipt_id}],
        }
        with mock.patch.object(
            device_file_chain,
            "probe_device_file_adb",
            return_value={"size_bytes": file_size, "sha256": _hex("drifted")},
        ):
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                action_runner._verify_consumer_file_bindings(
                    config=drifted_cfg,
                    step={"action": "attach_file"},
                    device=self.dev_serial,
                    scoped_bench=None,
                    direct_hw_sha="",
                    row={"observed": {}},
                    ledger=None,
                    name="step-01-attach_file",
                )

    def test_manual_checkpoint_resume_forwards_fresh_sha_and_epoch_fail_closed(self) -> None:
        scn = se.save_scenario({
            "name": "Manual Boundary Resume E2E",
            "seed": 3,
            "nodes": [
                {
                    "id": "upstream",
                    "kind": "action",
                    "app_id": "demo_files",
                    "action_id": "noop",
                    "label": "Before manual",
                    "device_id": self.dev_id,
                    "preconditions": {"require_app_version": False},
                },
                {
                    "id": "manual_step",
                    "kind": "action",
                    "app_id": "manual",
                    "action_id": "manual_checkpoint",
                    "label": "Operator checks screen",
                    "device_id": self.dev_id,
                    "inputs": {"instruction": "Confirm message visible"},
                },
                {
                    "id": "downstream",
                    "kind": "action",
                    "app_id": "demo_files",
                    "action_id": "noop",
                    "label": "After manual",
                    "device_id": self.dev_id,
                    "preconditions": {"require_app_version": False},
                },
            ],
            "edges": [
                {"id": "e1", "from": "upstream", "to": "manual_step", "condition": "on_success"},
                {"id": "e2", "from": "manual_step", "to": "downstream", "condition": "on_success"},
            ],
        })
        srun_id = "srun-b30000000001"
        fresh_sha = _hex("verified-fresh-state")
        ts = wb.now()
        with wb.transaction() as db:
            recovery.ensure_schema(db)
            manual_checkpoint.ensure_schema(db)
            db.execute(
                """INSERT INTO scenario_runs
                   (id, scenario_id, scenario_revision, state, started_at, summary, validation_json, fitness_json)
                   VALUES (?, ?, ?, 'paused', ?, 'Paused at manual boundary', '{}', ?)""",
                (
                    srun_id,
                    scn["id"],
                    scn["revision"],
                    ts,
                    json.dumps({"execution_channel": "synthetic", "is_synthetic_simulation": True}),
                ),
            )
            for nid in ("upstream", "manual_step", "downstream"):
                db.execute(
                    "INSERT INTO scenario_node_runs(scenario_run_id, node_id, device_id, attempt, state) VALUES (?, ?, ?, 1, ?)",
                    (srun_id, nid, self.dev_id, "passed" if nid == "upstream" else "pending"),
                )
            # Mark upstream as already entered so replay is impossible.
            recovery.prepare(
                db,
                srun_id=srun_id,
                node_id="upstream",
                iteration=1,
                repetition=1,
                attempt=1,
                actor_device_id=self.dev_id,
                target_device_id="",
                admitted_at=ts,
                configuration_sha256=_hex("up-cfg"),
                execution_channel="synthetic",
                sequence=1,
                actor_epoch_id=self.dev_epoch,
                target_epoch_id="",
                output_key="up-out",
            )
            manual_checkpoint.pause_at_boundary(
                db,
                scenario_run_id=srun_id,
                node_id="manual_step",
                device_id=self.dev_id,
                epoch_id=self.dev_epoch,
                completed_node_ids=["upstream"],
                remaining_node_ids=["downstream"],
                session_released=True,
                session_absence_sha256=_hex("session-absent"),
            )
            auth = manual_checkpoint.verify_boundary_and_authorize_resume(
                db,
                scenario_run_id=srun_id,
                node_id="manual_step",
                operator="Alice",
                outcome="observed",
                note="Observed clean screen",
                fresh_state_check="Screenshot matches expected",
                fresh_state_sha256=fresh_sha,
                device_epoch_id=self.dev_epoch,
            )
        token = auth["resume_token"]

        # Mismatched SHA-256 fails closed without burning the token.
        st_bad_sha, _ = self._http(
            "POST",
            f"/api/scenario-runs/{srun_id}/resume",
            {
                "node_id": "manual_step",
                "resume_token": token,
                "fresh_state_sha256": _hex("wrong-state"),
                "device_epoch_id": self.dev_epoch,
            },
        )
        self.assertEqual(st_bad_sha, 400)
        with wb.transaction() as db:
            b = manual_checkpoint.list_boundaries(db, srun_id)[0]
            self.assertFalse(b["token_consumed"])
            self.assertEqual(b["state"], "post_manual_verified")

        # Mismatched epoch fails closed without burning the token.
        st_bad_ep, _ = self._http(
            "POST",
            f"/api/scenario-runs/{srun_id}/resume",
            {
                "node_id": "manual_step",
                "resume_token": token,
                "fresh_state_sha256": fresh_sha,
                "device_epoch_id": "epoch-stale",
            },
        )
        self.assertEqual(st_bad_ep, 400)
        with wb.transaction() as db:
            b = manual_checkpoint.list_boundaries(db, srun_id)[0]
            self.assertFalse(b["token_consumed"])

        # Non-string SHA fails closed without burning the token.
        st_type, _ = self._http(
            "POST",
            f"/api/scenario-runs/{srun_id}/resume",
            {
                "node_id": "manual_step",
                "resume_token": token,
                "fresh_state_sha256": 12345,
            },
        )
        self.assertEqual(st_type, 400)

        # Matching SHA + epoch consumes the token and resumes ONLY downstream (never replays upstream).
        executed_nodes: list[str] = []

        def resume_exec(cfg, _serial, node_out, _timeout_s, _cancel):
            nid = cfg["provenance"]["node_id"]
            executed_nodes.append(nid)
            _write_step_report(node_out, action_id="noop", step_label="After manual", returned=True)
            return _RunnerCompletion(0, "ok")

        real_resume = se.resume_mixed_plan

        def sync_resume(*args, **kwargs):
            kwargs["node_executor"] = resume_exec
            kwargs["skip_live_check"] = True
            kwargs["synchronous"] = True
            return real_resume(*args, **kwargs)

        with mock.patch.object(se, "resume_mixed_plan", side_effect=sync_resume):
            st_ok, body_ok = self._http(
                "POST",
                f"/api/scenario-runs/{srun_id}/resume",
                {
                    "node_id": "manual_step",
                    "resume_token": token,
                    "fresh_state_sha256": fresh_sha,
                    "device_epoch_id": self.dev_epoch,
                },
            )
        self.assertEqual(st_ok, 202, msg=body_ok)
        self.assertEqual(executed_nodes, ["downstream"])
        self.assertEqual(body_ok["state"], "completed")

        with wb.transaction() as db:
            b = manual_checkpoint.list_boundaries(db, srun_id)[0]
            self.assertTrue(b["token_consumed"])
            self.assertEqual(b["state"], "resuming_remaining")

        # Single-use replay must fail closed.
        st_replay, _ = self._http(
            "POST",
            f"/api/scenario-runs/{srun_id}/resume",
            {
                "node_id": "manual_step",
                "resume_token": token,
                "fresh_state_sha256": fresh_sha,
                "device_epoch_id": self.dev_epoch,
            },
        )
        self.assertEqual(st_replay, 400)

    def test_synthetic_bundle_import_run_journal_and_exports_preserve_attribution(self) -> None:
        # Missing explicit is_synthetic: true fails closed.
        st_missing, _ = self._http(
            "POST",
            "/api/synthetic/import-bundle",
            {"manifest": {"generator": "puma-synthetic-090", "seed": 42}},
        )
        self.assertEqual(st_missing, 400)

        # Explicit is_synthetic: false fails closed.
        st_false, _ = self._http(
            "POST",
            "/api/synthetic/import-bundle",
            {"manifest": {"is_synthetic": False, "generator": "puma-synthetic-090"}},
        )
        self.assertEqual(st_false, 400)

        manifest = {
            "is_synthetic": True,
            "generator": "puma-synthetic-090",
            "version": "0.9.0-alpha.1",
            "seed": 4242,
            "provenance_stage": "generated",
            "bundle_name": "Operation Synth Alpha",
            "device_claims": {"device_role": "fictional_alice", "is_real_handset": False},
        }
        canonical_sha = sha256(
            json.dumps(manifest, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        ).hexdigest()

        # Mismatched manifest_sha256 fails closed.
        st_bad_sha, _ = self._http(
            "POST",
            "/api/synthetic/import-bundle",
            {"manifest": manifest, "manifest_sha256": _hex("wrong-manifest")},
        )
        self.assertEqual(st_bad_sha, 400)

        # Valid import creates editable scenario preserving synthetic_provenance.
        bundle = {
            "manifest": manifest,
            "manifest_sha256": canonical_sha,
            "scenario": {
                "name": "Imported Synthetic Scenario",
                "seed": 4242,
                "nodes": [
                    {
                        "id": "s1",
                        "kind": "action",
                        "app_id": "demo_files",
                        "action_id": "noop",
                        "label": "Synthetic noop",
                        "device_id": self.dev_id,
                        "inputs": {},
                        "preconditions": {"require_app_version": False},
                        "ground_truth": {"capture_screenshot": False, "record_gtl": False},
                    }
                ],
                "edges": [],
            },
        }
        st_imp, imported = self._http("POST", "/api/synthetic/import-bundle", bundle)
        self.assertEqual(st_imp, 201, msg=imported)
        scn = imported["scenario"]
        self.assertEqual(imported["manifest_sha256"], canonical_sha)
        self.assertTrue(scn["synthetic_provenance"]["is_synthetic"])
        self.assertEqual(scn["synthetic_provenance"]["generator"], "puma-synthetic-090")
        self.assertEqual(scn["synthetic_provenance"]["seed"], 4242)
        self.assertEqual(scn["synthetic_provenance"]["manifest_sha256"], canonical_sha)

        # Run imported scenario and verify provenance flows through run -> Journal -> amendment -> exports.
        def ok_exec(_cfg, _serial, node_out, _timeout_s, _cancel):
            _write_step_report(node_out, action_id="noop", step_label="Synthetic noop", returned=True)
            return _RunnerCompletion(0, "ok")

        run = se.start_scenario_execution(scn["id"], synchronous=True, node_executor=ok_exec, skip_live_check=True)
        self.assertEqual(run["state"], "completed", msg=json.dumps({"summary": run.get("summary"), "log": run.get("log_text"), "nodes": run.get("nodes")}, indent=2))
        self.assertEqual(run["fitness"]["synthetic_provenance"]["manifest_sha256"], canonical_sha)

        entries = journal_store.list_entries(scenario_run_id=run["id"])["entries"]
        self.assertTrue(entries)
        j_entry = entries[0]
        self.assertTrue(j_entry["synthetic_provenance"]["is_synthetic"])
        self.assertEqual(j_entry["synthetic_provenance"]["generator"], "puma-synthetic-090")
        self.assertEqual(j_entry["synthetic_provenance"]["manifest_sha256"], canonical_sha)

        # Amendment keeps synthetic_provenance intact.
        amended = journal_store.amend_entry(j_entry["id"], {"reason": "Reviewer note", "practitioner_note": "Checked synthetic"})
        self.assertTrue(amended["synthetic_provenance"]["is_synthetic"])
        self.assertEqual(amended["synthetic_provenance"]["manifest_sha256"], canonical_sha)

        # Scenario run exports preserve synthetic attribution.
        _, sc_csv = export.make_scenario_run_csv(run["id"])
        sc_rows = list(csv.reader(io.StringIO(sc_csv.decode("utf-8-sig"))))
        self.assertEqual(sc_rows[0][-1], "Planned test markers")
        self.assertIn("puma-synthetic-090", sc_csv.decode("utf-8-sig"))
        _, sc_man = export.make_scenario_run_manifest(run["id"])
        self.assertTrue(sc_man["execution"]["synthetic_provenance"]["is_synthetic"])
        _, sc_zip = export.make_scenario_run_evidence_package(run["id"])
        with zipfile.ZipFile(io.BytesIO(sc_zip), "r") as zf:
            open_first = zf.read("OPEN-FIRST.html").decode("utf-8")
            self.assertIn("SYNTHETIC PROVENANCE", open_first)
            self.assertIn("puma-synthetic-090", open_first)

        # Journal exports (CSV, XLSX, HTML dossier, JSON manifest, JSON-LD, ZIP) preserve synthetic attribution.
        _, _, j_csv = export.export_journal_bundle(scope="run", scenario_run_id=run["id"], formats=["csv"])
        j_csv_rows = list(csv.reader(io.StringIO(j_csv.decode("utf-8-sig"))))
        self.assertEqual(j_csv_rows[0][-5:], ["Origin", "Truth Domain", "Expected Artefact", "Media Descriptor", "Retracted"])
        self.assertIn("SYNTHETIC", j_csv.decode("utf-8-sig"))
        self.assertIn(canonical_sha, j_csv.decode("utf-8-sig"))

        _, _, j_xlsx = export.export_journal_bundle(scope="run", scenario_run_id=run["id"], formats=["xlsx"])
        book = load_workbook(io.BytesIO(j_xlsx), data_only=True)
        ov_map = {str(r[0]): r[1] for r in book["Overview"].iter_rows(min_row=5, values_only=True) if r[0]}
        self.assertGreaterEqual(int(ov_map["Synthetic entries"]), 1)
        self.assertIn("puma-synthetic-090", str(ov_map["Synthetic provenance"]))

        _, _, j_html = export.export_journal_bundle(scope="run", scenario_run_id=run["id"], formats=["html_dossier"])
        self.assertIn("Synthetic provenance notice", j_html.decode("utf-8"))
        self.assertIn("puma-synthetic-090", j_html.decode("utf-8"))

        _, _, j_man = export.export_journal_bundle(scope="run", scenario_run_id=run["id"], formats=["manifest"])
        man_obj = json.loads(j_man.decode("utf-8"))
        self.assertTrue(man_obj["has_synthetic_entries"])
        self.assertGreaterEqual(man_obj["synthetic_entry_count"], 1)

        _, _, j_ld = export.export_journal_bundle(scope="run", scenario_run_id=run["id"], formats=["jsonld"])
        ld_text = j_ld.decode("utf-8")
        self.assertIn('"puma:hasSyntheticEntries": true', ld_text)
        self.assertIn('"puma:syntheticProvenance"', ld_text)

        _, _, j_zip = export.export_journal_bundle(scope="run", scenario_run_id=run["id"], formats=["package"])
        with zipfile.ZipFile(io.BytesIO(j_zip), "r") as zf:
            names = set(zf.namelist())
            self.assertIn("SHA256SUMS.txt", names)
            self.assertIn("OPEN-FIRST.html", names)
            self.assertIn("SYNTHETIC", zf.read("OPEN-FIRST.html").decode("utf-8"))
            for line in zf.read("SHA256SUMS.txt").decode("utf-8").strip().splitlines():
                exp_sha, rel = line.split(None, 1)
                self.assertEqual(sha256(zf.read(rel.strip())).hexdigest(), exp_sha, msg=rel)


if __name__ == "__main__":
    unittest.main()
