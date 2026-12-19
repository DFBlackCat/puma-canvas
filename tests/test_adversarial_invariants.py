"""Independent adversarial & invariant review suite for Wave 1+2 (HEAD 919d004).

Strictly isolated: never touches real %LOCALAPPDATA%, real devices, network, or local-data.
Every test asserts the security/safety invariant directly; a FAIL indicates a real
invariant breach or bug in the product code under review.
"""
from __future__ import annotations

import atexit
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from http.server import ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

_SUITE_TMP = Path(tempfile.mkdtemp(prefix="puma_adv_invariants_"))
_SUITE_DATA = _SUITE_TMP / "wb_data"
_SUITE_DATA.mkdir(parents=True, exist_ok=True)
_SUITE_LOCALAPPDATA = _SUITE_TMP / "fake_localappdata"
_SUITE_LOCALAPPDATA.mkdir(parents=True, exist_ok=True)
_SUITE_OWNERSHIP = _SUITE_TMP / "ownership"
_SUITE_OWNERSHIP.mkdir(parents=True, exist_ok=True)

os.environ["PUMA_WORKBENCH_DATA"] = str(_SUITE_DATA)
os.environ["PUMA_DEVICE_OWNERSHIP_DIR"] = str(_SUITE_OWNERSHIP)
atexit.register(lambda: shutil.rmtree(_SUITE_TMP, ignore_errors=True))

import check_package
import device_ownership
from device_ownership import DeviceBusy, claim_devices, claim_scenario_owner
import export
import observations
from puma_canvas import (
    normal_admission,
    normal_bench,
    normal_lifecycle,
    normal_observation,
    normal_owned_dispatch,
    normal_saved_plan,
    normal_session_cleanup,
    test_device_registry,
)
from puma_canvas.engine import (
    continuation,
    device_file_chain,
    executor,
    file_input_contract,
    manual_checkpoint,
    recovery,
    scheduler,
)
from puma_canvas.engine.result_recording import _ExecutionResult
import scenario_engine as se
import server
import workbench as wb

wb.setup()


def _sha_text(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def _sha_bytes(data: bytes) -> str:
    return sha256(data).hexdigest()


def _future_utc(minutes: int = 20) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()


def _reset_wb_data(tmp_data: Path) -> None:
    tmp_data.mkdir(parents=True, exist_ok=True)
    wb.DATA = tmp_data.resolve()
    wb.PREVIEW_ONLY = False
    wb.setup()


def _seed_physical_device(
    db: sqlite3.Connection,
    *,
    serial: str = "SER-ADV-A",
    epoch_id: str = "ep-adv-a-1",
    observed_delta_s: int = -10,
    model: str = "Pixel 8",
    manufacturer: str = "Google",
    packages: list[dict] | None = None,
    device_origin: str = "physical",
    is_synthetic: bool = False,
    origin_provenance: str = "adb_discovery",
    state: str = "device",
    pledge: bool = True,
) -> tuple[str, int | None]:
    did = _sha_text(serial)
    now_dt = datetime.now(timezone.utc)
    obs_iso = (now_dt + timedelta(seconds=observed_delta_s)).isoformat()
    details = {
        "serial": serial,
        "state": state,
        "manufacturer": manufacturer,
        "model": model,
        "device_origin": device_origin,
        "is_synthetic": is_synthetic,
        "origin_provenance": origin_provenance,
        "packages": packages if packages is not None else [
            {"package": "com.android.settings", "app_version": "16", "app_build": "16"},
            {"package": "com.android.chrome", "app_version": "157.0.8103.80", "app_build": "8103080"},
        ],
    }
    db.execute(
        "INSERT OR REPLACE INTO devices(id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
        (did, serial, f"Phone-{serial}", obs_iso, json.dumps(details)),
    )
    db.execute(
        "INSERT OR REPLACE INTO device_epochs(id, device_id, epoch_number, label, started_at, is_active) VALUES (?, ?, ?, ?, ?, 1)",
        (epoch_id, did, 1, epoch_id, obs_iso),
    )
    snap_id = f"snap-{did[:8]}-{abs(observed_delta_s)}"
    summary = {"selected_endpoint_sha256": _sha_text(serial)}
    db.execute(
        """INSERT OR REPLACE INTO discovery_snapshots
           (id, device_id, epoch_id, observed_at, source, connection_state, summary_json)
           VALUES (?, ?, ?, ?, 'adb_discovery', ?, ?)""",
        (snap_id, did, epoch_id, obs_iso, state, json.dumps(summary)),
    )
    pledge_id = None
    if pledge:
        cur = db.execute(
            """INSERT INTO test_device_pledges
               (device_id, epoch_id, serial_sha256, discovery_snapshot_id, recorded_at, actor_kind, record_kind)
               VALUES (?, ?, ?, ?, ?, 'local_operator', 'pledge')""",
            (did, epoch_id, _sha_text(serial), snap_id, now_dt.isoformat()),
        )
        pledge_id = cur.lastrowid
    return did, pledge_id


def _make_v2_bench(
    did_a: str,
    serial_a: str,
    epoch_a: str,
    *,
    did_b: str | None = None,
    serial_b: str | None = None,
    epoch_b: str | None = None,
    port_a: int = 4723,
    port_b: int = 4725,
    allowed_actions: list | None = None,
    owned_plan_digest: str = "",
    allow_edges: bool = False,
    allow_blueprint: bool = False,
    allow_recipient_scope: bool = False,
    expires_utc: str | None = None,
) -> dict:
    targets = {
        did_a: {
            "target_id": did_a,
            "target_serial": serial_a,
            "target_epoch": epoch_a,
            "hardware_serial_sha256": did_a,
            "appium_pid": 12345,
            "appium_port": port_a,
            "system_port": 8201,
            "appium_command_sha256": _sha_text("cmd-a"),
            "appium_cli_sha256": _sha_text("cli-a"),
            "before_state_receipt_sha256": _sha_text("before-a"),
            "profile_sha256": _sha_text(f"target-a-{did_a}"),
        }
    }
    if did_b and serial_b and epoch_b:
        targets[did_b] = {
            "target_id": did_b,
            "target_serial": serial_b,
            "target_epoch": epoch_b,
            "hardware_serial_sha256": did_b,
            "appium_pid": 12346,
            "appium_port": port_b,
            "system_port": 8202,
            "appium_command_sha256": _sha_text("cmd-b"),
            "appium_cli_sha256": _sha_text("cli-b"),
            "before_state_receipt_sha256": _sha_text("before-b"),
            "profile_sha256": _sha_text(f"target-b-{did_b}"),
        }
    return {
        "schema": normal_bench.V2_SCHEMA,
        "profile_sha256": _sha_text("bench-profile-v2"),
        "data_dir": str(wb.DATA.resolve()),
        "operator_approved_standard_lifecycle": True,
        "expires_utc": expires_utc or _future_utc(25),
        "runtime_lock_sha256": _sha_text("lock"),
        "puma_ref": normal_bench.PUMA_PIN,
        "allowed_actions": allowed_actions if allowed_actions is not None else [
            {
                "app_id": "settings",
                "action_id": "get_brightness",
                "package": "com.android.settings",
                "version": "16",
                "commit": normal_bench.PUMA_PIN,
                "inputs": {},
            },
        ],
        "owned_plan_digest": owned_plan_digest,
        "allow_edges": allow_edges,
        "allow_blueprint": allow_blueprint,
        "allow_capture_screenshot": False,
        "allow_recipient_scope": allow_recipient_scope,
        "exploratory_chrome": False,
        "targets": targets,
    }


def _make_settings_scenario(scn_id: str, did: str, *, node_id: str = "n1", rev: int = 1) -> dict:
    return se.normalize_scenario({
        "id": scn_id,
        "name": "Settings Brightness Plan",
        "revision": rev,
        "seed": 1,
        "defaults": {"timeout_s": 60, "max_attempts": 1, "on_failure": "stop"},
        "nodes": [{
            "id": node_id,
            "kind": "action",
            "app_id": "settings",
            "action_id": "get_brightness",
            "label": "Get brightness",
            "device_id": did,
            "target_device_id": "",
            "inputs": {},
            "ground_truth": {"capture_screenshot": False, "record_gtl": False},
            "repeat": {"count": 1, "delay_ms": 0},
        }],
        "edges": [],
        "groups": [],
        "metadata": {},
    })


def _make_compiled_settings_config(bench: dict, did: str, *, port: int | None = None, appium_override: str | None = None) -> dict:
    target = normal_bench.target_profile(bench, did)
    return {
        "id": "settings",
        "platform": "android",
        "package": "com.android.settings",
        "version": "16",
        "commit": normal_bench.PUMA_PIN,
        "module": "puma.apps.android.settings.settings",
        "class_name": "AndroidSettings",
        "device_id": did,
        "appium": appium_override if appium_override is not None else f"http://127.0.0.1:{port if port is not None else target['appium_port']}",
        "normal_bench_sha256": bench["profile_sha256"],
        "normal_target_profile_sha256": target["individual_profile_sha256"],
        "steps": [{"action": "get_brightness", "arguments": {}, "screenshot": False}],
        "repeat": {"count": 1},
        "policies": {"require_app_version": True},
        "provenance": {"node_id": "n1"},
    }


def _rewrite_zip(
    raw: bytes,
    *,
    replacements: dict[str, bytes] | None = None,
    remove: set[str] | None = None,
    update_hashes: bool = True,
) -> bytes:
    replacements = replacements or {}
    remove = remove or set()
    entries: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(raw), "r") as zin:
        for info in zin.infolist():
            if info.filename == "SHA256SUMS.txt" and update_hashes:
                continue
            if info.filename in remove:
                continue
            entries[info.filename] = zin.read(info.filename)
    for name, payload in replacements.items():
        entries[name] = payload
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        if update_hashes:
            sha_lines = []
            for name in sorted(entries):
                zout.writestr(name, entries[name])
                sha_lines.append(f"{_sha_bytes(entries[name])}  {name}")
            zout.writestr("SHA256SUMS.txt", ("\n".join(sha_lines) + "\n").encode("utf-8"))
        else:
            for name, payload in entries.items():
                zout.writestr(name, payload)
    return buf.getvalue()


def _canonical_event(row: dict) -> str:
    return json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _seed_physical_run_for_export(base_dir: Path, *, srun_id: str, history_id: str = "obs-1") -> tuple[bytes, dict]:
    """Create a valid physical run with one phone observation and return (zip_bytes, ctx)."""
    actor_did = "a" * 64
    actor_epoch = "ep-obs-1"
    node_id = "node-1"
    run_id = f"run-{srun_id}"
    native_att = f"att-{srun_id}"
    started = "2026-12-19T01:00:00.000Z"
    ended = "2026-12-19T01:00:05.000Z"
    scn_id = f"scn-{srun_id}"
    fp = "c" * 64
    scenario_doc = {
        "id": scn_id,
        "name": "Adv Obs Plan",
        "revision": 1,
        "nodes": [{
            "id": node_id, "kind": "action", "app_id": "whatsapp", "action_id": "send_message",
            "label": "Send message", "device_id": actor_did, "inputs": {"message_text": "hi"},
            "assertions": {"expected": "Visible"},
        }],
        "edges": [], "groups": [], "defaults": {"timeout_s": 120}, "metadata": {},
    }
    art_dir = base_dir / f"art-{srun_id}"
    art_dir.mkdir(parents=True, exist_ok=True)
    e1 = {"seq": 1, "event_type": "attempt_started", "attempt_id": native_att, "node_id": node_id, "prev_sha256": "0" * 64}
    e1_h = _sha_bytes(_canonical_event(e1).encode("utf-8"))
    e1_full = {**e1, "entry_sha256": e1_h}
    e2 = {"seq": 2, "event_type": "attempt_finished", "attempt_id": native_att, "status": "PASS", "prev_sha256": e1_h}
    e2_h = _sha_bytes(_canonical_event(e2).encode("utf-8"))
    e2_full = {**e2, "entry_sha256": e2_h}
    ledger_bytes = (_canonical_event(e1_full) + "\n" + _canonical_event(e2_full) + "\n").encode("utf-8")
    ledger_path = art_dir / "ledger.jsonl"
    ledger_path.write_bytes(ledger_bytes)
    results_bytes = json.dumps({
        "metadata": {"run_id": run_id, "app_id": "whatsapp", "execution_channel": "physical", "is_synthetic_simulation": False},
        "scenarios": {"step-01-send_message": {"status": "PASS"}},
    }).encode("utf-8")
    results_path = art_dir / "results.json"
    results_path.write_bytes(results_bytes)
    ledger_manifest_bytes = json.dumps({
        "storage_kind": "append_only_hash_chained_jsonl",
        "schema_version": 1,
        "run_id": run_id,
        "app_id": "whatsapp",
        "entry_count": 2,
        "head_sha256": e2_h,
        "artifact_sha256": {"ledger.jsonl": _sha_bytes(ledger_bytes), "results.json": _sha_bytes(results_bytes)},
    }).encode("utf-8")
    lm_path = art_dir / "ledger_manifest.json"
    lm_path.write_bytes(ledger_manifest_bytes)
    artifacts = [
        {"name": "ledger.jsonl", "kind": "ledger", "path": str(ledger_path), "size": len(ledger_bytes), "sha256": _sha_bytes(ledger_bytes)},
        {"name": "results.json", "kind": "results", "path": str(results_path), "size": len(results_bytes), "sha256": _sha_bytes(results_bytes)},
        {"name": "ledger_manifest.json", "kind": "ledger_manifest", "path": str(lm_path), "size": len(ledger_manifest_bytes), "sha256": _sha_bytes(ledger_manifest_bytes)},
    ]
    native_run = {
        "id": run_id, "attempt_id": native_att, "app_id": "whatsapp", "app_name": "WhatsApp",
        "app_version": "2.25.1", "app_build": "100", "android": "14", "api": "34",
        "started": started, "ended": ended, "execution_state": "passed",
        "observation_state": "not_checked", "review_state": "pending",
        "is_synthetic_simulation": False, "execution_channel": "physical", "record_origin": "canvas_run",
        "device_id": actor_did, "device_label": "Bench Pixel", "epoch_id": actor_epoch,
        "counts": {"PASS": 1, "FAIL": 0, "BLOCKED": 0, "SKIPPED": 0, "INCONCLUSIVE": 0, "UNKNOWN": 0},
        "cases": 1,
        "case_rows": [{"id": "step-01-send_message", "status": "PASS", "source": "results.json", "source_ref": "step-01-send_message", "at": started, "action": "send_message", "expected": "Visible", "observation": "Returned"}],
        "events": [], "artifacts": artifacts,
        "metadata": {"execution_channel": "physical", "is_synthetic_simulation": False},
    }

    with wb.transaction() as db:
        db.execute(
            "INSERT OR REPLACE INTO scenarios(id, name, revision, seed, body, updated_at, created_at) VALUES (?, ?, 1, 0, ?, ?, ?)",
            (scn_id, scenario_doc["name"], json.dumps(scenario_doc), started, started),
        )
        db.execute(
            "INSERT OR REPLACE INTO scenario_revisions(scenario_id, revision, name, body, saved_at) VALUES (?, 1, ?, ?, ?)",
            (scn_id, scenario_doc["name"], json.dumps(scenario_doc), started),
        )
        db.execute(
            "INSERT OR REPLACE INTO runs(id, source, imported, body) VALUES (?, ?, ?, ?)",
            (run_id, str(results_path), ended, json.dumps(native_run)),
        )
        fit = {
            "execution_mode": "complete", "execution_channel": "physical", "is_synthetic_simulation": False,
            "canvas_build": wb.CANVAS_BUILD, "fingerprint": fp, "outcome_counts": {"passed": 1, "failed": 0, "inconclusive": 0, "skipped": 0, "cancelled": 0},
            "review_counts": {"reported_result": 0, "uncertain_outcome": 0, "partial_completion": 0},
            "verification_status": "checks_passed",
            "attempt_history": [{
                "node_id": node_id, "device_id": actor_did, "iteration": 1, "sequence": 1,
                "action_iteration": 1, "attempt": 1, "state": "passed", "attempted": True,
                "outcome_status": "passed", "started_at": started, "ended_at": ended,
                "exit_code": 0, "run_id": run_id, "evidence_persisted": True,
            }],
        }
        db.execute(
            """INSERT OR REPLACE INTO scenario_runs
               (id, scenario_id, scenario_revision, state, started_at, ended_at, summary, validation_json, fitness_json, run_ids_json)
               VALUES (?, ?, 1, 'completed', ?, ?, 'done', ?, ?, ?)""",
            (srun_id, scn_id, started, ended, json.dumps({"fingerprint": fp}), json.dumps(fit), json.dumps([run_id])),
        )
        db.execute(
            """INSERT OR REPLACE INTO scenario_node_runs
               (scenario_run_id, node_id, device_id, attempt, state, started_at, ended_at, outcome, run_id)
               VALUES (?, ?, ?, 1, 'passed', ?, ?, 'ok', ?)""",
            (srun_id, node_id, actor_did, started, ended, run_id),
        )
        adm = recovery.prepare(
            db, srun_id=srun_id, node_id=node_id, iteration=1, repetition=1, attempt=1,
            actor_device_id=actor_did, target_device_id="", admitted_at=started,
            configuration_sha256=_sha_text("cfg"), execution_channel="physical",
            sequence=1, actor_epoch_id=actor_epoch, target_epoch_id="", output_key="out1",
        )
        recovery.finish(
            db, adm.receipt_id, disposition="passed", finished_at=ended,
            run_id=run_id, native_attempt_id=native_att, runner_duration_ms=100, stage="done",
        )
        receipt = recovery.read_attempts(db, srun_id)[0]
        subject_keys = ("receipt_id", "scenario_run_id", "node_id", "iteration", "repetition", "attempt",
                        "configuration_sha256", "admitted_at", "execution_channel", "actor_device_id",
                        "actor_epoch_id", "target_device_id", "target_epoch_id")
        subj = _sha_text(json.dumps([*(receipt[k] for k in subject_keys), "actor", actor_did, actor_epoch],
                                    ensure_ascii=False, separators=(",", ":")))
        ctx = {"role": "actor", "device_id": actor_did, "epoch_id": actor_epoch, "observed_at": ended, "reference": "ref-1", "reason": ""}
        db.execute(
            """INSERT OR REPLACE INTO step_verifications
               (id, run_id, step_id, attempt_id, subject_sha256, observer_kind, observation_method,
                verification_outcome, actor, observed_note, recorded_at, correction_of, handset_context_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'seen', 'alice', 'ok', ?, '', ?)""",
            (history_id, srun_id, node_id, adm.receipt_id, subj, observations.PHONE_KIND, observations.PHONE_METHOD, ended, json.dumps(ctx)),
        )
    _, _, zip_bytes = export.make_scenario_run_export_bundle(srun_id, ["package"])
    return zip_bytes, {"srun_id": srun_id, "scn_id": scn_id, "receipt_id": adm.receipt_id, "subject_sha256": subj, "actor_did": actor_did, "actor_epoch": actor_epoch, "node_id": node_id}


class TestOwnershipFencing(unittest.TestCase):
    def test_claim_devices_blocks_concurrent_thread_and_subprocess(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"PUMA_DEVICE_OWNERSHIP_DIR": tmp}):
                with claim_devices(["SER-LOCK-1"]):
                    # Same-process thread contention
                    thread_err: list[BaseException] = []

                    def contend():
                        try:
                            with claim_devices(["SER-LOCK-1"]):
                                pass
                        except BaseException as exc:
                            thread_err.append(exc)

                    t = threading.Thread(target=contend)
                    t.start()
                    t.join(timeout=5)
                    self.assertEqual(len(thread_err), 1)
                    self.assertIsInstance(thread_err[0], DeviceBusy)

                    # Cross-process OS lock contention
                    code = (
                        "import sys; sys.path.insert(0, r'" + str(REPO_ROOT) + "'); "
                        "from device_ownership import claim_devices, DeviceBusy\n"
                        "try:\n"
                        "  with claim_devices(['SER-LOCK-1']):\n"
                        "    print('ACQUIRED')\n"
                        "except DeviceBusy:\n"
                        "  print('BUSY')\n"
                    )
                    proc = subprocess.run(
                        [sys.executable, "-c", code],
                        env={**os.environ, "PUMA_DEVICE_OWNERSHIP_DIR": tmp},
                        capture_output=True, text=True, timeout=10, check=True,
                    )
                    self.assertEqual(proc.stdout.strip(), "BUSY")

    def test_claim_devices_rotates_fence_token_and_normalizes_whitespace(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"PUMA_DEVICE_OWNERSHIP_DIR": tmp}):
                with claim_devices(["  SER-ROT  "]) as f1:
                    key = next(iter(f1))
                    tok1 = f1[key]["current"]
                with claim_devices(["SER-ROT"]) as f2:
                    self.assertIn(key, f2)
                    self.assertEqual(f2[key]["previous"], tok1)
                    self.assertNotEqual(f2[key]["current"], tok1)

    def test_synthetic_and_physical_ownership_namespaces_isolated(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof = Path(tmp) / "syn_profile"
            prof.mkdir()
            with mock.patch.dict(os.environ, {"PUMA_DEVICE_OWNERSHIP_DIR": tmp}):
                with claim_devices(["SHARED-SER"]):
                    with claim_devices(["SHARED-SER"], synthetic_profile=prof):
                        pass

    def test_claim_scenario_owner_blocks_concurrent_claim(self):
        with tempfile.TemporaryDirectory() as tmp:
            with claim_scenario_owner(tmp, "srun-abc"):
                with self.assertRaises(DeviceBusy):
                    with claim_scenario_owner(tmp, "srun-abc"):
                        pass


class TestPledgeRevocationAndStaleness(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name) / "data"
        _reset_wb_data(self.data)
        self.serial = "SER-PLEDGE-1"
        self.epoch = "ep-pledge-1"
        with wb.transaction() as db:
            self.did, self.pledge_id = _seed_physical_device(db, serial=self.serial, epoch_id=self.epoch)

    def tearDown(self):
        _reset_wb_data(_SUITE_DATA)
        self.tmp.cleanup()

    def _seed_running_owned_run(self, bench: dict, scn: dict, cfg: dict, *, pledge_expires: str | None = None, pledge_id: int | None = None, srun_id: str = "srun-own-1"):
        devs = {d["id"]: d for d in wb.devices()}
        fp = se.scenario_fingerprint(scn, devs=devs, already_expanded=True)
        contract = normal_saved_plan.describe(scn, scn, devs, fp, bench_profile=bench)
        perms = {normal_saved_plan._sha(self.did): {"pledge_id": pledge_id or self.pledge_id, "expires_utc": pledge_expires or bench["expires_utc"]}}
        val = {"fingerprint": fp, "owned_plan": contract, "owned_device_permissions": perms}
        now_iso = datetime.now(timezone.utc).isoformat()
        with wb.transaction() as db:
            db.execute("INSERT OR REPLACE INTO scenarios(id,name,revision,seed,body,updated_at,created_at) VALUES (?,?,?,?,?,?,?)",
                       (scn["id"], scn["name"], scn["revision"], 1, json.dumps(scn), now_iso, now_iso))
            db.execute("INSERT OR REPLACE INTO scenario_revisions(scenario_id,revision,name,body,saved_at) VALUES (?,?,?,?,?)",
                       (scn["id"], scn["revision"], scn["name"], json.dumps(scn), now_iso))
            db.execute("INSERT OR REPLACE INTO scenario_runs(id,scenario_id,scenario_revision,state,started_at,validation_json,fitness_json) VALUES (?,?,?,'running',?,?,?)",
                       (srun_id, scn["id"], scn["revision"], now_iso, json.dumps(val), json.dumps({"execution_channel": "physical"})))
            adm = recovery.prepare(
                db, srun_id=srun_id, node_id="n1", iteration=1, repetition=1, attempt=1,
                actor_device_id=self.did, target_device_id="", admitted_at=now_iso,
                configuration_sha256=_sha_text("cfg"), execution_channel="physical",
                sequence=1, actor_epoch_id=self.epoch, output_key="out-own",
            )
            normal_owned_dispatch.issue(
                db, run_id=srun_id, scenario_id=scn["id"], revision=scn["revision"],
                node_id="n1", receipt_id=adm.receipt_id, digest=contract["digest"],
                config=cfg, serial=self.serial,
            )
        return contract, fp

    def test_revoked_pledge_rejected_at_admission_and_owned_dispatch(self):
        bench = _make_v2_bench(self.did, self.serial, self.epoch)
        scn = _make_settings_scenario("scn-pledge-1", self.did)
        cfg = _make_compiled_settings_config(bench, self.did)
        contract, fp = self._seed_running_owned_run(bench, scn, cfg)
        # First verify baseline succeeds with valid pledge & unexpired window, then revoke!
        with mock.patch("puma_canvas.normal_bench.load_profile", return_value=bench):
            normal_owned_dispatch.check(cfg, self.serial, "executor")
        with wb.transaction() as db:
            test_device_registry.revoke_pledge(db, self.did)
        with mock.patch("puma_canvas.normal_bench.load_profile", return_value=bench), \
                mock.patch("puma_canvas.normal_lifecycle.review_status", return_value={"quarantine_pending": False}):
            with self.assertRaises(PermissionError):
                normal_admission.describe_request({
                    "confirmed_physical_artifacts": True,
                    "scenario": scn,
                    "checked_fingerprint": fp,
                    "owned_plan_digest": contract["digest"],
                })
            with self.assertRaises(normal_saved_plan.OwnedPlanChanged) as ctx:
                normal_owned_dispatch.check(cfg, self.serial, "executor")
            self.assertIn("pledge", str(ctx.exception).lower())

    def test_stale_and_future_discovery_snapshot_rejected(self):
        with wb.transaction() as db:
            did_stale, _ = _seed_physical_device(db, serial="SER-STALE", epoch_id="ep-s", observed_delta_s=-16 * 60)
            with self.assertRaises(test_device_registry.UnregisteredTestDeviceError):
                test_device_registry.require_current_pledge(db, did_stale, serial="SER-STALE")
            did_fut, _ = _seed_physical_device(db, serial="SER-FUT", epoch_id="ep-f", observed_delta_s=120)
            with self.assertRaises(test_device_registry.UnregisteredTestDeviceError):
                test_device_registry.require_current_pledge(db, did_fut, serial="SER-FUT")

    def test_wrong_serial_epoch_and_pending_reconciliation_rejected(self):
        with wb.transaction() as db:
            with self.assertRaises(test_device_registry.UnregisteredTestDeviceError):
                test_device_registry.require_current_pledge(db, self.did, serial="WRONG-SER")
            db.execute("UPDATE device_epochs SET is_active=0 WHERE device_id=?", (self.did,))
            with self.assertRaises(test_device_registry.UnregisteredTestDeviceError):
                test_device_registry.require_current_pledge(db, self.did, serial=self.serial)
            db.execute("UPDATE device_epochs SET is_active=1 WHERE device_id=?", (self.did,))
            db.execute(
                """INSERT INTO device_reconciliations
                   (id, candidate_serial, matched_device_ids_json, status, created_at)
                   VALUES ('rec-1', ?, ?, 'pending', ?)""",
                (self.serial, json.dumps([self.did]), datetime.now(timezone.utc).isoformat()),
            )
            with self.assertRaises(test_device_registry.UnregisteredTestDeviceError):
                test_device_registry.require_current_pledge(db, self.did, serial=self.serial)

    def test_owned_dispatch_rejects_expired_window_and_changed_pledge_id(self):
        bench = _make_v2_bench(self.did, self.serial, self.epoch)
        scn = _make_settings_scenario("scn-pledge-2", self.did)
        cfg = _make_compiled_settings_config(bench, self.did)
        expired_iso = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()
        self._seed_running_owned_run(bench, scn, cfg, pledge_expires=expired_iso)
        with mock.patch("puma_canvas.normal_bench.load_profile", return_value=bench):
            with self.assertRaises(normal_saved_plan.OwnedPlanChanged) as ctx:
                normal_owned_dispatch.check(cfg, self.serial, "executor")
            self.assertIn("time window", str(ctx.exception).lower())

        # Valid time window, but a newer pledge supersedes the approved pledge_id
        _reset_wb_data(self.data)
        with wb.transaction() as db:
            self.did, self.pledge_id = _seed_physical_device(db, serial=self.serial, epoch_id=self.epoch)
        cfg2 = _make_compiled_settings_config(bench, self.did)
        self._seed_running_owned_run(bench, scn, cfg2, pledge_id=self.pledge_id, srun_id="srun-own-2")
        with wb.transaction() as db:
            test_device_registry.record_pledge(db, self.did, confirmed_serial=self.serial, pledge=test_device_registry.PLEDGE)
        with mock.patch("puma_canvas.normal_bench.load_profile", return_value=bench):
            with self.assertRaises(normal_saved_plan.OwnedPlanChanged) as ctx2:
                normal_owned_dispatch.check(cfg2, self.serial, "executor")
            self.assertIn("pledge changed", str(ctx2.exception).lower())

    def test_owned_dispatch_fails_closed_when_bench_profile_disappears(self):
        """Counterexample probe for normal_owned_dispatch.py:124-131 swallowing PermissionError."""
        bench = _make_v2_bench(self.did, self.serial, self.epoch)
        scn = _make_settings_scenario("scn-vanish", self.did)
        cfg = _make_compiled_settings_config(bench, self.did)
        self._seed_running_owned_run(bench, scn, cfg, srun_id="srun-own-3")
        # Baseline: succeeds when bench profile loads normally.
        with mock.patch("puma_canvas.normal_bench.load_profile", return_value=bench):
            normal_owned_dispatch.check(cfg, self.serial, "child_start")
        # Attack: bench profile expires/vanishes between executor and child_start.
        with mock.patch("puma_canvas.normal_bench.load_profile", side_effect=PermissionError("bench expired")):
            with self.assertRaises(normal_saved_plan.OwnedPlanChanged):
                normal_owned_dispatch.check(cfg, self.serial, "child_start")


class TestSavedPlanMutationAndV2Scope(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name) / "data"
        _reset_wb_data(self.data)
        self.serial_a, self.epoch_a = "SER-SP-A", "ep-sp-a"
        self.serial_b, self.epoch_b = "SER-SP-B", "ep-sp-b"
        with wb.transaction() as db:
            self.did_a, _ = _seed_physical_device(db, serial=self.serial_a, epoch_id=self.epoch_a)
            self.did_b, _ = _seed_physical_device(db, serial=self.serial_b, epoch_id=self.epoch_b)

    def tearDown(self):
        _reset_wb_data(_SUITE_DATA)
        self.tmp.cleanup()

    def test_saved_plan_digest_changes_on_edge_input_blueprint_target_and_capture_mutation(self):
        devs = {d["id"]: d for d in wb.devices()}
        base = se.normalize_scenario({
            "id": "scn-mut",
            "name": "Mut Test",
            "revision": 1,
            "seed": 1,
            "nodes": [
                {
                    "id": "n1", "kind": "action", "app_id": "settings", "action_id": "get_brightness",
                    "device_id": self.did_a, "target_device_id": "", "inputs": {},
                    "ground_truth": {"capture_screenshot": False, "record_gtl": False},
                    "blueprint_provenance": {"source_blueprint_node_id": "bp1", "blueprint_id": "b1", "blueprint_revision": 1, "blueprint_content_hash": _sha_text("bp-v1")},
                },
                {
                    "id": "n2", "kind": "action", "app_id": "google_chrome", "action_id": "visit_url_new_tab",
                    "device_id": self.did_b, "target_device_id": "", "inputs": {"url_string": "about:blank"},
                    "ground_truth": {"capture_screenshot": False, "record_gtl": False},
                },
            ],
            "edges": [{"from": "n1", "to": "n2", "condition": "on_success"}],
            "groups": [], "defaults": {}, "metadata": {},
        })
        fp_base = se.scenario_fingerprint(base, devs=devs, already_expanded=True)
        d_base = normal_saved_plan.describe(base, base, devs, fp_base)

        def _mutated_desc(mutator):
            clone = json.loads(json.dumps(base))
            mutator(clone)
            fp = se.scenario_fingerprint(clone, devs=devs, already_expanded=True)
            return normal_saved_plan.describe(clone, clone, devs, fp)

        mutations = [
            ("edge_condition", lambda s: s["edges"][0].__setitem__("condition", "always")),
            ("edge_removed", lambda s: s["edges"].clear()),
            ("input_changed", lambda s: s["nodes"][1]["inputs"].__setitem__("url_string", "https://evil.example")),
            ("blueprint_hash_changed", lambda s: s["nodes"][0]["blueprint_provenance"].__setitem__("blueprint_content_hash", _sha_text("bp-v2"))),
            ("actor_swapped", lambda s: s["nodes"][0].__setitem__("device_id", self.did_b)),
            ("target_swapped", lambda s: s["nodes"][0].__setitem__("target_device_id", self.did_b)),
            ("capture_changed", lambda s: s["nodes"][1]["ground_truth"].__setitem__("capture_screenshot", True)),
        ]
        for label, fn in mutations:
            with self.subTest(mutation=label):
                fresh = _mutated_desc(fn)
                with self.assertRaises(normal_saved_plan.OwnedPlanChanged):
                    normal_saved_plan.require_match(d_base["digest"], fresh)

    def test_normal_admission_rejects_mutated_plan_and_digest(self):
        bench = _make_v2_bench(self.did_a, self.serial_a, self.epoch_a)
        scn = _make_settings_scenario("scn-adm-1", self.did_a)
        now_iso = datetime.now(timezone.utc).isoformat()
        with wb.transaction() as db:
            db.execute("INSERT INTO scenarios(id,name,revision,seed,body,updated_at,created_at) VALUES (?,?,?,?,?,?,?)",
                       (scn["id"], scn["name"], 1, 1, json.dumps(scn), now_iso, now_iso))
        devs = {d["id"]: d for d in wb.devices()}
        fp = se.scenario_fingerprint(scn, devs=devs, already_expanded=True)
        contract = normal_saved_plan.describe(scn, scn, devs, fp, bench_profile=bench)
        with mock.patch("puma_canvas.normal_bench.load_profile", return_value=bench), \
                mock.patch("puma_canvas.normal_lifecycle.review_status", return_value={"quarantine_pending": False}):
            # Forged digest fails
            with self.assertRaises(normal_saved_plan.OwnedPlanChanged):
                normal_admission.describe_request({
                    "confirmed_physical_artifacts": True,
                    "scenario": scn,
                    "checked_fingerprint": fp,
                    "owned_plan_digest": _sha_text("wrong-digest"),
                })
            # Mutated input fails
            mut = json.loads(json.dumps(scn))
            mut["nodes"][0]["inputs"] = {"tampered": "1"}
            with self.assertRaises(PermissionError):
                normal_admission.describe_request({
                    "confirmed_physical_artifacts": True,
                    "scenario": mut,
                    "checked_fingerprint": fp,
                    "owned_plan_digest": contract["digest"],
                })

    def test_v2_target_device_id_physical_and_epoch_bound(self):
        """Counterexample probe for normal_bench.py:722-730 & normal_saved_plan.py:97."""
        bench = _make_v2_bench(
            self.did_a, self.serial_a, self.epoch_a,
            did_b=self.did_b, serial_b=self.serial_b, epoch_b=self.epoch_b,
            allow_recipient_scope=True,
        )
        scn = se.normalize_scenario({
            "id": "scn-tgt-bind", "name": "Cross device", "revision": 1, "seed": 1,
            "nodes": [{
                "id": "n1", "kind": "action", "app_id": "settings", "action_id": "get_brightness",
                "device_id": self.did_a, "target_device_id": self.did_b, "inputs": {},
                "ground_truth": {"capture_screenshot": False}, "repeat": {"count": 1},
            }],
            "edges": [], "groups": [], "defaults": {}, "metadata": {},
        })
        devs = {d["id"]: d for d in wb.devices()}
        # Flip recipient device_b to synthetic with a mutated epoch!
        tampered_devs = json.loads(json.dumps(devs))
        tampered_devs[self.did_b]["device_origin"] = "synthetic"
        tampered_devs[self.did_b]["is_synthetic"] = True
        tampered_devs[self.did_b]["active_epoch_id"] = "ep-swapped-999"
        tampered_devs[self.did_b]["serial"] = "SYNTH-FAKE"
        with self.assertRaises(PermissionError):
            normal_bench.check_plan(scn, tampered_devs, bench)

    def test_v2_admission_rejects_repeat_mode_multiple_iterations(self):
        """Counterexample probe for normal_admission.py:64 & scenario_engine.py:1130."""
        bench = _make_v2_bench(self.did_a, self.serial_a, self.epoch_a)
        scn = _make_settings_scenario("scn-rep-v2", self.did_a)
        now_iso = datetime.now(timezone.utc).isoformat()
        with wb.transaction() as db:
            db.execute("INSERT INTO scenarios(id,name,revision,seed,body,updated_at,created_at) VALUES (?,?,?,?,?,?,?)",
                       (scn["id"], scn["name"], 1, 1, json.dumps(scn), now_iso, now_iso))
        devs = {d["id"]: d for d in wb.devices()}
        fake_defs = {"settings": {"id": "settings", "package": "com.android.settings", "version": "16", "commit": normal_bench.PUMA_PIN, "actions": [{"id": "get_brightness", "fields": []}]}}
        with mock.patch("puma_canvas.normal_bench.load_profile", return_value=bench), \
                mock.patch("puma_canvas.normal_lifecycle.review_status", return_value={"quarantine_pending": False}), \
                mock.patch("action_catalog.definitions", return_value=fake_defs):
            fp = se.scenario_fingerprint(scn, devs=devs, already_expanded=True)
            contract = normal_saved_plan.describe(scn, scn, devs, fp, bench_profile=bench)
            with self.assertRaises(PermissionError):
                normal_admission.describe_request({
                    "confirmed_physical_artifacts": True,
                    "scenario": scn,
                    "checked_fingerprint": fp,
                    "owned_plan_digest": contract["digest"],
                    "mode": "repeat",
                    "iterations": 5,
                })

    def test_v2_compiled_and_owned_dispatch_bind_device_file_bindings(self):
        """Counterexample probe: device_file_bindings omitted from _effect and _check_v2_compiled."""
        bench = _make_v2_bench(self.did_a, self.serial_a, self.epoch_a)
        cfg_clean = _make_compiled_settings_config(bench, self.did_a)
        cfg_injected = json.loads(json.dumps(cfg_clean))
        cfg_injected["device_file_bindings"] = [{"receipt_id": "dfr-" + "0" * 64, "field": "path"}]
        eff_clean = normal_owned_dispatch._effect(cfg_clean, self.serial_a)
        eff_injected = normal_owned_dispatch._effect(cfg_injected, self.serial_a)
        self.assertNotEqual(
            eff_clean, eff_injected,
            "normal_owned_dispatch._effect ignores device_file_bindings!",
        )


class TestDuplicateReceiptAndMixedPlanResume(unittest.TestCase):
    def _make_db(self) -> sqlite3.Connection:
        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE scenario_revisions (
            scenario_id TEXT NOT NULL, revision INTEGER NOT NULL, name TEXT NOT NULL,
            body TEXT NOT NULL, saved_at TEXT NOT NULL, PRIMARY KEY(scenario_id, revision))""")
        db.execute("""CREATE TABLE scenario_runs (
            id TEXT PRIMARY KEY, scenario_id TEXT NOT NULL, scenario_revision INTEGER NOT NULL,
            state TEXT NOT NULL, started_at TEXT NOT NULL, ended_at TEXT NOT NULL DEFAULT '',
            summary TEXT NOT NULL DEFAULT '', validation_json TEXT NOT NULL DEFAULT '{}',
            log_text TEXT NOT NULL DEFAULT '', fitness_json TEXT NOT NULL DEFAULT '{}')""")
        recovery.ensure_schema(db)
        continuation.ensure_schema(db)
        return db

    def test_duplicate_receipt_idempotent_and_conflict_blocked(self):
        db = self._make_db()
        ts = "2026-12-19T02:00:00.000Z"
        r1 = recovery.prepare(
            db, srun_id="srun-r1", node_id="n1", iteration=1, repetition=1, attempt=1,
            actor_device_id="a" * 64, admitted_at=ts, configuration_sha256=_sha_text("c1"),
            execution_channel="physical", sequence=1, actor_epoch_id="ep1", output_key="o1",
        )
        self.assertTrue(r1.created)
        r2 = recovery.prepare(
            db, srun_id="srun-r1", node_id="n1", iteration=1, repetition=1, attempt=1,
            actor_device_id="a" * 64, admitted_at=ts, configuration_sha256=_sha_text("c1"),
            execution_channel="physical", sequence=1, actor_epoch_id="ep1", output_key="o1",
        )
        self.assertFalse(r2.created)
        self.assertEqual(r1.receipt_id, r2.receipt_id)
        with self.assertRaises(recovery.ReceiptConflict):
            recovery.prepare(
                db, srun_id="srun-r1", node_id="n1", iteration=1, repetition=1, attempt=1,
                actor_device_id="b" * 64, admitted_at=ts, configuration_sha256=_sha_text("c1"),
                execution_channel="physical", sequence=1, actor_epoch_id="ep1", output_key="o1",
            )

    def test_terminal_and_recovered_receipts_cannot_be_rewritten(self):
        db = self._make_db()
        ts = "2026-12-19T02:00:00.000Z"
        ts2 = "2026-12-19T02:00:05.000Z"
        r1 = recovery.prepare(
            db, srun_id="srun-r2", node_id="n1", iteration=1, repetition=1, attempt=1,
            actor_device_id="a" * 64, admitted_at=ts, execution_channel="physical",
        )
        recovery.finish(db, r1.receipt_id, disposition="passed", finished_at=ts2, run_id="run1")
        with self.assertRaises(recovery.ReceiptConflict):
            recovery.finish(db, r1.receipt_id, disposition="failed", finished_at=ts2, run_id="run1")
        r2 = recovery.prepare(
            db, srun_id="srun-r3", node_id="n1", iteration=1, repetition=1, attempt=1,
            actor_device_id="a" * 64, admitted_at=ts, execution_channel="physical",
        )
        with self.assertRaises(ValueError):
            recovery.finish(db, r2.receipt_id, disposition="outcome_unknown", finished_at=ts2)
        self.assertEqual(recovery.recover_lost(db, "srun-r3", recovered_at=ts2), 1)
        with self.assertRaises(recovery.ReceiptConflict):
            recovery.finish(db, r2.receipt_id, disposition="passed", finished_at=ts2, run_id="run2")

    def test_recovery_ticket_triggers_prevent_reset_reassignment_and_unentered_receipt(self):
        db = self._make_db()
        ts = "2026-12-19T02:00:00.000Z"
        db.execute("INSERT INTO scenario_runs(id,scenario_id,scenario_revision,state,started_at) VALUES ('srun-t1','s1',1,'running',?)", (ts,))
        db.execute("INSERT INTO canvas_recovery_tickets VALUES ('srun-t1','n1',?,?,?,'queued')", ("a" * 64, "", _sha_text("snap")))
        with self.assertRaises(sqlite3.IntegrityError):
            recovery.prepare(
                db, srun_id="srun-t1", node_id="n1", iteration=1, repetition=1, attempt=1,
                actor_device_id="a" * 64, admitted_at=ts, execution_channel="physical",
            )
        db.execute("UPDATE canvas_recovery_tickets SET state='entered' WHERE scenario_run_id='srun-t1' AND node_id='n1'")
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute("UPDATE canvas_recovery_tickets SET state='queued' WHERE scenario_run_id='srun-t1' AND node_id='n1'")
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute("UPDATE canvas_recovery_tickets SET actor=? WHERE scenario_run_id='srun-t1' AND node_id='n1'", ("b" * 64,))

    def test_blueprint_ticket_binding_triggers_immutable(self):
        db = self._make_db()
        db.execute("INSERT INTO canvas_recovery_ticket_blueprints VALUES ('srun-bp','n1','bp1','bpid',1,?,'n1',?)",
                   (_sha_text("h1"), _sha_text("snap")))
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute("UPDATE canvas_recovery_ticket_blueprints SET blueprint_content_hash=? WHERE scenario_run_id='srun-bp'",
                       (_sha_text("h2"),))
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute("DELETE FROM canvas_recovery_ticket_blueprints WHERE scenario_run_id='srun-bp'")

    def test_manual_boundary_single_use_token_replay_and_tamper_blocked(self):
        db = self._make_db()
        ts = "2026-12-19T02:00:00.000Z"
        db.execute("INSERT INTO scenario_runs(id,scenario_id,scenario_revision,state,started_at) VALUES ('srun-m1','s1',1,'running',?)", (ts,))
        db.execute("INSERT INTO canvas_recovery_tickets VALUES ('srun-m1','n1',?,?,?,'entered')", ("a" * 64, "", _sha_text("snap")))
        db.execute("INSERT INTO canvas_recovery_tickets VALUES ('srun-m1','n2',?,?,?,'queued')", ("a" * 64, "", _sha_text("snap")))
        # Cannot pause with session_released=False
        with self.assertRaises(ValueError):
            manual_checkpoint.pause_at_boundary(
                db, scenario_run_id="srun-m1", node_id="m1", device_id="a" * 64, epoch_id="ep1",
                completed_node_ids=["n1"], remaining_node_ids=["n2"],
                session_released=False, session_absence_sha256=_sha_text("abs"),
            )
        # Cannot queue already-entered upstream node in remaining_node_ids
        with self.assertRaises(ValueError):
            manual_checkpoint.pause_at_boundary(
                db, scenario_run_id="srun-m1", node_id="m1", device_id="a" * 64, epoch_id="ep1",
                completed_node_ids=[], remaining_node_ids=["n1", "n2"],
                session_released=True, session_absence_sha256=_sha_text("abs"),
            )
        manual_checkpoint.pause_at_boundary(
            db, scenario_run_id="srun-m1", node_id="m1", device_id="a" * 64, epoch_id="ep1",
            completed_node_ids=["n1"], remaining_node_ids=["n2"],
            session_released=True, session_absence_sha256=_sha_text("abs"),
        )
        # Unresolved outcome or wrong epoch rejected
        with self.assertRaises(ValueError):
            manual_checkpoint.verify_boundary_and_authorize_resume(
                db, scenario_run_id="srun-m1", node_id="m1", operator="op", outcome="unresolved",
                note="unclear", fresh_state_check="screen", fresh_state_sha256=_sha_text("fs"), device_epoch_id="ep1",
            )
        with self.assertRaises(ValueError):
            manual_checkpoint.verify_boundary_and_authorize_resume(
                db, scenario_run_id="srun-m1", node_id="m1", operator="op", outcome="observed",
                note="ok", fresh_state_check="screen", fresh_state_sha256=_sha_text("fs"), device_epoch_id="ep-stale",
            )
        # Valid verify issues single-use token
        ver = manual_checkpoint.verify_boundary_and_authorize_resume(
            db, scenario_run_id="srun-m1", node_id="m1", operator="op", outcome="observed",
            note="ok", fresh_state_check="screen", fresh_state_sha256=_sha_text("fs"), device_epoch_id="ep1",
        )
        tok = ver["resume_token"]
        # Trigger blocks tampering remaining_node_ids_json or resetting token_consumed
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute("UPDATE canvas_manual_boundaries SET remaining_node_ids_json='[\"n1\"]' WHERE scenario_run_id='srun-m1'")
        # Caller reporting remaining node already entered blocks resume
        with self.assertRaises(ValueError):
            manual_checkpoint.consume_resume_authorization(
                db, scenario_run_id="srun-m1", node_id="m1", resume_token=tok, entered_or_completed_node_ids=["n2"],
            )
        # First consume succeeds for remaining only
        rem = manual_checkpoint.consume_resume_authorization(
            db, scenario_run_id="srun-m1", node_id="m1", resume_token=tok, entered_or_completed_node_ids=["n1"],
        )
        self.assertEqual(rem, ["n2"])
        # Replay fails
        with self.assertRaises(ValueError):
            manual_checkpoint.consume_resume_authorization(
                db, scenario_run_id="srun-m1", node_id="m1", resume_token=tok, entered_or_completed_node_ids=[],
            )
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute("UPDATE canvas_manual_boundaries SET token_consumed=0, state='post_manual_verified' WHERE scenario_run_id='srun-m1'")

    def test_resume_mixed_plan_runs_only_remaining_nodes_without_burning_token_on_crash(self):
        """Counterexample probe for scenario_engine.py:1374-1399 (positional arg & synthetic_profile TypeError)."""
        tmp = tempfile.TemporaryDirectory()
        try:
            _reset_wb_data(Path(tmp.name) / "data")
            with wb.transaction() as db:
                did, _ = _seed_physical_device(db, serial="SER-MIX-1", epoch_id="ep-mix-1")
            scn = se.normalize_scenario({
                "id": "scn-mix-1", "name": "Mixed", "revision": 1, "seed": 1,
                "nodes": [
                    {"id": "n1", "kind": "action", "app_id": "settings", "action_id": "get_brightness", "device_id": did, "inputs": {}, "ground_truth": {"capture_screenshot": False}},
                    {"id": "m1", "kind": "action", "app_id": "manual", "action_id": "manual_checkpoint", "device_id": did, "inputs": {"application": "A", "instruction": "Do it"}},
                    {"id": "n2", "kind": "action", "app_id": "settings", "action_id": "get_brightness", "device_id": did, "inputs": {}, "ground_truth": {"capture_screenshot": False}},
                ],
                "edges": [{"from": "n1", "to": "m1", "condition": "on_success"}, {"from": "m1", "to": "n2", "condition": "on_success"}],
                "groups": [], "defaults": {}, "metadata": {},
            })
            now_iso = datetime.now(timezone.utc).isoformat()
            with wb.transaction() as db:
                recovery.ensure_schema(db)
                continuation.ensure_schema(db)
                db.execute("INSERT INTO scenario_revisions(scenario_id,revision,name,body,saved_at) VALUES (?,?,?,?,?)",
                           (scn["id"], 1, scn["name"], json.dumps(scn), now_iso))
                db.execute("INSERT INTO scenario_runs(id,scenario_id,scenario_revision,state,started_at,validation_json,fitness_json) VALUES (?,?,?,'paused_at_manual_boundary',?,?,?)",
                           ("srun-mix-1", scn["id"], 1, now_iso, json.dumps({"fingerprint": _sha_text("fp")}), json.dumps({"execution_channel": "physical", "fingerprint": _sha_text("fp")})))
                for nid in ("n1", "m1", "n2"):
                    db.execute("INSERT INTO scenario_node_runs(scenario_run_id,node_id,device_id,attempt,state) VALUES (?,?,?,1,?)",
                               ("srun-mix-1", nid, did, "passed" if nid == "n1" else "pending"))
                manual_checkpoint.pause_at_boundary(
                    db, scenario_run_id="srun-mix-1", node_id="m1", device_id=did, epoch_id="ep-mix-1",
                    completed_node_ids=["n1"], remaining_node_ids=["n2"],
                    session_released=True, session_absence_sha256=_sha_text("abs"),
                )
                ver = manual_checkpoint.verify_boundary_and_authorize_resume(
                    db, scenario_run_id="srun-mix-1", node_id="m1", operator="alice", outcome="observed",
                    note="verified", fresh_state_check="ok", fresh_state_sha256=_sha_text("fs"), device_epoch_id="ep-mix-1",
                )
            executed = []

            def fake_exec(cfg, serial, output_dir, timeout_s, cancel_ev):
                executed.append(cfg["provenance"]["node_id"])
                return 0, "ok"

            with mock.patch.object(
                se, "compile_node_config",
                side_effect=lambda node, *_a, **_kw: {
                    "id": node["app_id"], "platform": "android", "package": "com.android.settings",
                    "version": "16", "commit": "a" * 40, "module": "puma.apps.android.settings",
                    "class_name": "Settings", "device_id": node["device_id"], "appium": "http://127.0.0.1:4723",
                    "steps": [{"action": node["action_id"], "arguments": {}, "screenshot": False}],
                    "repeat": {"count": 1}, "policies": {"require_app_version": True},
                    "provenance": {"node_id": node["id"], "execution_channel": "physical", "device_origin": "physical"},
                },
            ):
                se.resume_mixed_plan(
                    "srun-mix-1", "m1", ver["resume_token"],
                    entered_or_completed_node_ids=["n1"],
                    node_executor=fake_exec, skip_live_check=True, synchronous=True,
                )
            self.assertEqual(executed, ["n2"])
        finally:
            _reset_wb_data(_SUITE_DATA)
            tmp.cleanup()

    def test_resume_mixed_plan_empty_remaining_does_not_hang_running(self):
        """Counterexample probe for scenario_engine.py:1364-1367."""
        tmp = tempfile.TemporaryDirectory()
        try:
            _reset_wb_data(Path(tmp.name) / "data")
            with wb.transaction() as db:
                did, _ = _seed_physical_device(db, serial="SER-MIX-2", epoch_id="ep-mix-2")
            scn = _make_settings_scenario("scn-mix-2", did)
            now_iso = datetime.now(timezone.utc).isoformat()
            with wb.transaction() as db:
                recovery.ensure_schema(db)
                continuation.ensure_schema(db)
                db.execute("INSERT INTO scenario_revisions(scenario_id,revision,name,body,saved_at) VALUES (?,?,?,?,?)",
                           (scn["id"], 1, scn["name"], json.dumps(scn), now_iso))
                db.execute("INSERT INTO scenario_runs(id,scenario_id,scenario_revision,state,started_at,validation_json,fitness_json) VALUES (?,?,?,'paused_at_manual_boundary',?,?,?)",
                           ("srun-mix-2", scn["id"], 1, now_iso, "{}", json.dumps({"execution_channel": "physical"})))
                manual_checkpoint.pause_at_boundary(
                    db, scenario_run_id="srun-mix-2", node_id="m-last", device_id=did, epoch_id="ep-mix-2",
                    completed_node_ids=["n1"], remaining_node_ids=[],
                    session_released=True, session_absence_sha256=_sha_text("abs"),
                )
                ver = manual_checkpoint.verify_boundary_and_authorize_resume(
                    db, scenario_run_id="srun-mix-2", node_id="m-last", operator="alice", outcome="observed",
                    note="done", fresh_state_check="ok", fresh_state_sha256=_sha_text("fs"), device_epoch_id="ep-mix-2",
                )
            run = se.resume_mixed_plan("srun-mix-2", "m-last", ver["resume_token"], synchronous=True)
            self.assertNotEqual(run["state"], "running", "Empty remaining_node_ids left scenario_runs stuck in 'running'!")
        finally:
            _reset_wb_data(_SUITE_DATA)
            tmp.cleanup()

    def test_step_branch_selected_executes_without_typeerror(self):
        """Counterexample probe for scenario_engine.py:890-896 calling 4-arg helper with 2 args."""
        scn = {
            "nodes": [
                {"id": "n1", "kind": "action"},
                {"id": "n2", "kind": "action"},
            ],
            "edges": [{"from": "n1", "to": "n2", "condition": "on_success"}],
        }
        prior = [{"node_id": "n1", "status": "passed", "observation": "ok"}]
        self.assertTrue(se._step_branch_selected(scn, "n2", prior))


class TestLoopbackEndpointAndUnprofiledDispatch(unittest.TestCase):
    def test_appium_url_rejects_invalid_and_out_of_range_ports(self):
        self.assertEqual(normal_bench.appium_url({"appium_port": 4723}), "http://127.0.0.1:4723")
        self.assertEqual(normal_bench.appium_url({"appium_port": 4799}), "http://127.0.0.1:4799")
        for bad in (4722, 4800, 0, -1, 80, "4723", True, 4723.0, None):
            with self.subTest(port=bad):
                with self.assertRaises(PermissionError):
                    normal_bench.appium_url({"appium_port": bad})

    def test_v2_compiled_rejects_switched_port_and_non_loopback_urls(self):
        did = _sha_text("SER-EP-1")
        bench = _make_v2_bench(did, "SER-EP-1", "ep-1", port_a=4723)
        for bad_url in (
            "http://127.0.0.1:4725",
            "http://127.0.0.1:4799",
            "http://127.0.0.1:4800",
            "http://localhost:4723",
            "http://0.0.0.0:4723",
            "http://192.168.1.10:4723",
            "http://[::1]:4723",
            "https://127.0.0.1:4723",
        ):
            with self.subTest(url=bad_url):
                cfg = _make_compiled_settings_config(bench, did, appium_override=bad_url)
                with self.assertRaises(PermissionError):
                    normal_bench.check_compiled(cfg, "SER-EP-1", bench)

    def test_session_cleanup_and_observation_reject_bad_ports(self):
        for bad in (4722, 4800, "4723", True):
            with self.subTest(port=bad):
                with self.assertRaises(ValueError):
                    normal_session_cleanup.bounded_session_query(bad, "session-123456")
                with self.assertRaises(PermissionError):
                    normal_session_cleanup._identity({"appium_port": bad}, lambda p, q: {})
                with self.assertRaises(ValueError):
                    normal_observation.verify_canonical_appium_command(
                        argv="node cli", node=str(Path(__file__)), appium_manifest=str(Path(__file__)),
                        reviewed_cli_sha256=_sha_text("cli"), port=bad,
                    )
                with self.assertRaises(ValueError):
                    normal_observation.installed_pin_inventory(
                        adb="adb.exe", node="node.exe", appium_manifest="a", driver_manifest="d",
                        node_version_reader=lambda _: "24.19.0", ports=(bad,),
                    )

    def test_unprofiled_physical_dispatch_fails_closed(self):
        did = _sha_text("SER-UNPROF")
        cfg = {
            "id": "settings", "device_id": did, "steps": [{"action": "get_brightness", "arguments": {}}],
            "provenance": {"execution_channel": "physical", "device_origin": "physical"},
        }
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PUMA_NORMAL_BENCH_PROFILE_SHA256", None)
            with self.assertRaises(PermissionError):
                executor._default_node_executor(cfg, "SER-UNPROF", _SUITE_TMP / "unprof_out", 5, se.ExecutionStop())
            with self.assertRaises(PermissionError):
                normal_admission.describe_request({"confirmed_physical_artifacts": True})

    def test_resolve_execution_channel_accepts_normal_plan_digest(self):
        did = _sha_text("SER-DIGEST-1")
        dev = {
            "id": did, "alias": "Phone D", "serial": "SER-DIGEST-1", "state": "device",
            "device_origin": "physical", "is_synthetic": False, "origin_provenance": "adb_physical",
            "active_epoch_id": "ep-d", "packages": [], "pending_reconciliation_count": 0,
        }
        nodes = [{"id": "n1", "kind": "action", "app_id": "settings", "action_id": "get_brightness", "device_id": did, "inputs": {}}]
        fake_bench = {"profile_sha256": "a" * 64}
        seen: list[str | None] = []

        def fake_check_plan(plan, devs, bench, plan_digest=None):
            seen.append(plan_digest)

        with mock.patch.object(normal_bench, "load_profile", return_value=fake_bench), \
             mock.patch.object(normal_bench, "check_plan", side_effect=fake_check_plan):
            se._resolve_execution_channel_and_executor(
                nodes, {did: dev}, normal_bench_sha256="a" * 64, plan_edges=[],
            )
            se._resolve_execution_channel_and_executor(
                nodes, {did: dev}, normal_bench_sha256="a" * 64, plan_edges=[],
                normal_plan_digest="d" * 64,
            )
        self.assertEqual(seen, [None, "d" * 64])


class TestUncertainOutcomeAndDeviceTransportIsolation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        _reset_wb_data(Path(self.tmp.name) / "data")
        self.dev_a = {
            "id": _sha_text("SYNTH-A"), "alias": "Phone A", "serial": "SYNTH-A", "state": "device",
            "device_origin": "synthetic", "is_synthetic": True, "origin_provenance": "synthetic_fixture",
            "active_epoch_id": "ep-a", "packages": [], "pending_reconciliation_count": 0,
        }
        self.dev_b = {
            "id": _sha_text("SYNTH-B"), "alias": "Phone B", "serial": "SYNTH-B", "state": "device",
            "device_origin": "synthetic", "is_synthetic": True, "origin_provenance": "synthetic_fixture",
            "active_epoch_id": "ep-b", "packages": [], "pending_reconciliation_count": 0,
        }
        self.devs = {self.dev_a["id"]: self.dev_a, self.dev_b["id"]: self.dev_b}

    def tearDown(self):
        _reset_wb_data(_SUITE_DATA)
        self.tmp.cleanup()

    def _seed_run(self, srun_id: str, scn: dict):
        now_iso = datetime.now(timezone.utc).isoformat()
        with wb.transaction() as db:
            recovery.ensure_schema(db)
            db.execute("INSERT OR REPLACE INTO scenario_runs(id,scenario_id,scenario_revision,state,started_at,validation_json,fitness_json) VALUES (?,?,1,'running',?,?,?)",
                       (srun_id, scn["id"], now_iso, "{}", json.dumps({"execution_channel": "synthetic"})))
            for n in scn["nodes"]:
                db.execute("INSERT OR REPLACE INTO scenario_node_runs(scenario_run_id,node_id,device_id,attempt,state) VALUES (?,?,?,1,'pending')",
                           (srun_id, n["id"], n["device_id"]))

    def test_execution_stop_block_device_transport_isolates_sibling(self):
        stop = se.ExecutionStop()
        stop.block_device_transport("dev-a")
        self.assertFalse(stop.is_set())
        self.assertFalse(stop.transport_failed)
        with self.assertRaises(se.DispatchPrevented):
            stop.check_dispatch(device_id="dev-a")
        stop.check_dispatch(device_id="dev-b")
        stop.check_dispatch()

    def test_execution_stop_empty_device_and_set_block_all(self):
        stop1 = se.ExecutionStop()
        stop1.block_device_transport("")
        self.assertTrue(stop1.transport_failed)
        with self.assertRaises(se.DispatchPrevented):
            stop1.check_dispatch(device_id="dev-b")

        stop2 = se.ExecutionStop()
        d = Path(self.tmp.name) / "run_dir"
        d.mkdir()
        stop2.runner_directories.add(d)
        stop2.set()
        self.assertTrue((d / ".cancel").is_file())
        with self.assertRaises(se.DispatchPrevented):
            stop2.check_dispatch(device_id="dev-a")
        with self.assertRaises(se.DispatchPrevented):
            stop2.check_dispatch(device_id="dev-b")
        with self.assertRaises(se.DispatchPrevented):
            stop2.check_dispatch()

    def test_uncertain_outcome_never_auto_retries_and_halts_only_affected_phone(self):
        scn = se.normalize_scenario({
            "id": "scn-unc", "name": "Uncertain", "revision": 1, "seed": 1,
            "defaults": {"max_attempts": 3, "backoff_ms": 0, "on_failure": "continue"},
            "nodes": [
                {"id": "a1", "kind": "action", "app_id": "t", "action_id": "a", "device_id": self.dev_a["id"], "inputs": {}, "retry": {"max_attempts": 3}},
                {"id": "a2", "kind": "action", "app_id": "t", "action_id": "a", "device_id": self.dev_a["id"], "inputs": {}, "retry": {"max_attempts": 3}},
                {"id": "b1", "kind": "action", "app_id": "t", "action_id": "a", "device_id": self.dev_b["id"], "inputs": {}, "retry": {"max_attempts": 3}},
            ],
            "edges": [{"from": "a1", "to": "a2", "condition": "always"}],
            "groups": [], "metadata": {},
        })
        self._seed_run("srun-unc", scn)
        calls: list[str] = []

        def fake_exec(cfg, serial, output_dir, timeout_s, cancel_ev):
            nid = cfg["provenance"]["node_id"]
            calls.append(nid)
            if nid == "a1":
                raise RuntimeError("socket hang up after activity admission")
            return 0, "ok"

        def fake_res(node_out, node, cfg, dev, serial, prov, rc, out_log, elapsed_ms, cancelled=False, termination_reason=""):
            return _ExecutionResult(
                run_id="", screenshot_path="", attempt_id="", verification_step_id="",
                verification_subject_sha256="", returned={}, verdict="passed", disposition="passed",
                message="ok", diagnostics={"transport_failure": False, "outcome_status": "passed", "execution_stage": "done", "termination_reason": "", "retry_eligible": False, "parameters": {}},
            )

        with mock.patch("scenario_engine._resolve_execution_channel_and_executor", return_value=({"execution_channel": "synthetic", "is_synthetic_simulation": True}, fake_exec)), \
                mock.patch("scenario_engine.resolve_node_configuration", return_value={"policies": {"delay_before_ms": 0, "max_attempts": 3, "backoff_ms": 0, "timeout_s": 10, "on_failure": "continue"}}), \
                mock.patch("scenario_engine.compile_node_config", side_effect=lambda n, *a, **kw: {"id": "t", "commit": "c", "package": "p", "version": "1", "steps": [{"action": "a"}], "provenance": {"node_id": n["id"]}}), \
                mock.patch("scenario_engine._result_for_execution", side_effect=fake_res), \
                mock.patch("scenario_engine._persist_partial_evidence_on_exception", return_value=("", "", [], {}, "", "", "")):
            scheduler._execute_scenario_worker("srun-unc", scn, se.ExecutionStop(), node_executor=fake_exec, devices=self.devs, skip_live_check=True)

        self.assertEqual(calls.count("a1"), 1, "Uncertain outcome MUST NOT auto-retry!")
        self.assertNotIn("a2", calls, "Affected phone A MUST halt after uncertain outcome!")
        self.assertEqual(calls.count("b1"), 1, "Independent sibling phone B MUST complete cleanly!")
        with wb.transaction() as db:
            row = db.execute("SELECT state, fitness_json FROM scenario_runs WHERE id='srun-unc'").fetchone()
            fit = json.loads(row["fitness_json"])
        self.assertEqual(row["state"], "completed_with_review")
        self.assertTrue(fit["per_device_summary"][self.dev_a["id"]]["transport_failed"])
        self.assertFalse(fit["per_device_summary"][self.dev_b["id"]]["transport_failed"])
        self.assertEqual(fit["per_device_summary"][self.dev_b["id"]]["outcome_counts"]["passed"], 1)

    def test_transport_failure_on_phone_a_leaves_phone_b_clean(self):
        scn = se.normalize_scenario({
            "id": "scn-tr", "name": "Transport", "revision": 1, "seed": 1,
            "nodes": [
                {"id": "a1", "kind": "action", "app_id": "t", "action_id": "a", "device_id": self.dev_a["id"], "inputs": {}},
                {"id": "a2", "kind": "action", "app_id": "t", "action_id": "a", "device_id": self.dev_a["id"], "inputs": {}},
                {"id": "b1", "kind": "action", "app_id": "t", "action_id": "a", "device_id": self.dev_b["id"], "inputs": {}},
            ],
            "edges": [], "groups": [], "defaults": {}, "metadata": {},
        })
        self._seed_run("srun-tr", scn)
        stop = se.ExecutionStop()
        calls: list[str] = []

        def fake_exec(cfg, serial, output_dir, timeout_s, cancel_ev):
            nid = cfg["provenance"]["node_id"]
            calls.append(nid)
            return (1, "device offline") if nid == "a1" else (0, "ok")

        def fake_res(node_out, node, cfg, dev, serial, prov, rc, out_log, elapsed_ms, cancelled=False, termination_reason=""):
            is_a1 = prov["node_id"] == "a1"
            return _ExecutionResult(
                run_id="", screenshot_path="", attempt_id="", verification_step_id="",
                verification_subject_sha256="", returned={},
                verdict="inconclusive" if is_a1 else "passed",
                disposition="transport_unavailable" if is_a1 else "passed",
                message="device offline" if is_a1 else "ok",
                diagnostics={"transport_failure": is_a1, "outcome_status": "transport_unavailable" if is_a1 else "passed", "execution_stage": "done", "termination_reason": "", "retry_eligible": False, "parameters": {}},
            )

        with mock.patch("scenario_engine._resolve_execution_channel_and_executor", return_value=({"execution_channel": "synthetic", "is_synthetic_simulation": True}, fake_exec)), \
                mock.patch("scenario_engine.resolve_node_configuration", return_value={"policies": {"delay_before_ms": 0, "max_attempts": 1, "backoff_ms": 0, "timeout_s": 10, "on_failure": "continue"}}), \
                mock.patch("scenario_engine.compile_node_config", side_effect=lambda n, *a, **kw: {"id": "t", "commit": "c", "package": "p", "version": "1", "steps": [{"action": "a"}], "provenance": {"node_id": n["id"]}}), \
                mock.patch("scenario_engine._result_for_execution", side_effect=fake_res):
            scheduler._execute_scenario_worker("srun-tr", scn, stop, node_executor=fake_exec, devices=self.devs, skip_live_check=True)

        self.assertIn(self.dev_a["id"], stop.device_transport_failed)
        self.assertNotIn(self.dev_b["id"], stop.device_transport_failed)
        self.assertNotIn("a2", calls)
        self.assertIn("b1", calls)

    def test_scheduler_admit_dispatch_honors_block_device_transport(self):
        """Counterexample probe for scheduler.py:472 calling _admit_dispatch(cancel_event) without device_id."""
        scn = se.normalize_scenario({
            "id": "scn-adm-dt", "name": "AdmitDT", "revision": 1, "seed": 1,
            "nodes": [
                {"id": "a1", "kind": "action", "app_id": "t", "action_id": "a", "device_id": self.dev_a["id"], "inputs": {}},
                {"id": "b1", "kind": "action", "app_id": "t", "action_id": "a", "device_id": self.dev_b["id"], "inputs": {}},
            ],
            "edges": [], "groups": [], "defaults": {}, "metadata": {},
        })
        self._seed_run("srun-adm-dt", scn)
        stop = se.ExecutionStop()
        stop.block_device_transport(self.dev_a["id"])
        calls: list[str] = []

        def fake_exec(cfg, serial, output_dir, timeout_s, cancel_ev):
            calls.append(cfg["provenance"]["node_id"])
            return 0, "ok"

        def fake_res(node_out, node, cfg, dev, serial, prov, rc, out_log, elapsed_ms, cancelled=False, termination_reason=""):
            return _ExecutionResult(
                run_id="", screenshot_path="", attempt_id="", verification_step_id="",
                verification_subject_sha256="", returned={}, verdict="passed", disposition="passed",
                message="ok", diagnostics={"transport_failure": False, "outcome_status": "passed", "execution_stage": "done", "termination_reason": "", "retry_eligible": False, "parameters": {}},
            )

        with mock.patch("scenario_engine._resolve_execution_channel_and_executor", return_value=({"execution_channel": "synthetic", "is_synthetic_simulation": True}, fake_exec)), \
                mock.patch("scenario_engine.resolve_node_configuration", return_value={"policies": {"delay_before_ms": 0, "max_attempts": 1, "backoff_ms": 0, "timeout_s": 10, "on_failure": "stop"}}), \
                mock.patch("scenario_engine.compile_node_config", side_effect=lambda n, *a, **kw: {"id": "t", "commit": "c", "package": "p", "version": "1", "steps": [{"action": "a"}], "provenance": {"node_id": n["id"]}}), \
                mock.patch("scenario_engine._result_for_execution", side_effect=fake_res):
            scheduler._execute_scenario_worker("srun-adm-dt", scn, stop, node_executor=fake_exec, devices=self.devs, skip_live_check=True)

        self.assertNotIn("a1", calls, "scheduler.py:472 did not pass device_id to _admit_dispatch!")
        self.assertIn("b1", calls)


class TestStickyQuarantineMarkers(unittest.TestCase):
    def test_pending_survives_clean_exit_dirty_exit_and_profile_swap(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_la = Path(tmp) / "fake_localappdata"
            fake_la.mkdir()
            prof_a = Path(tmp) / "profile_a"
            prof_b = Path(tmp) / "profile_b"
            prof_a.mkdir()
            prof_b.mkdir()
            serial = "SER-STICKY-1"
            hw = _sha_text(serial)
            asset = f"physical-asset:{hw}"
            with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(fake_la)}):
                keys = normal_lifecycle.begin(prof_a, [serial, asset], "att-clean")
                self.assertEqual(normal_lifecycle.quarantine_root(prof_a), fake_la / "PumaCanvasPhysicalGuard")
                # Clean exit MUST NOT clear .pending
                normal_lifecycle.finish(prof_a, keys, "att-clean", stage="host_runner_returned", clean_worker_exit=True)
                self.assertTrue(normal_lifecycle.review_status(prof_a, serial=serial, hardware_sha256=hw)["quarantine_pending"])
                # Dirty exit MUST NOT clear .pending
                normal_lifecycle.finish(prof_a, keys, "att-clean", stage="host_timeout", clean_worker_exit=False)
                self.assertTrue(normal_lifecycle.review_status(prof_a, serial=serial, hardware_sha256=hw)["quarantine_pending"])
                # Profile directory swap MUST still observe .pending and block reuse
                self.assertEqual(normal_lifecycle.quarantine_root(prof_b), fake_la / "PumaCanvasPhysicalGuard")
                self.assertTrue(normal_lifecycle.review_status(prof_b, serial=serial, hardware_sha256=hw)["quarantine_pending"])
                with self.assertRaises(DeviceBusy):
                    normal_lifecycle.begin(prof_b, [serial, asset], "att-next")

    def test_missing_or_relative_localappdata_fails_closed(self):
        if os.name != "nt":
            self.skipTest("Windows LOCALAPPDATA contract")
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": ""}):
            with self.assertRaises(PermissionError):
                normal_lifecycle.quarantine_root(_SUITE_TMP / "prof")
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": "relative\\path"}):
            with self.assertRaises(PermissionError):
                normal_lifecycle.quarantine_root(_SUITE_TMP / "prof")

    def test_same_run_continuation_blocks_mismatches_dirty_tamper_and_missing_absence(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_la = Path(tmp) / "fake_la"
            fake_la.mkdir()
            prof = Path(tmp) / "prof"
            prof.mkdir()
            serial = "SER-SR-1"
            hw = _sha_text(serial)
            asset = f"physical-asset:{hw}"
            digest = _sha_text("plan-sr-1")
            machine_before = {
                "schema": "canvas.normal-machine-readback/1",
                "hardware_sha256": hw,
                "endpoint_sha256": _sha_text(serial),
                "active_epoch_id": "ep-sr-1",
            }
            cleanup = {
                "status": "invalid_session_id",
                "source": "exact_owned_webdriver_session_readback",
                "same_listener_verified": True,
                "session_sha256": _sha_text("sess1"),
                "listener_identity_sha256": _sha_text("list1"),
                "observed_utc": datetime.now(timezone.utc).isoformat(),
            }
            with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(fake_la)}):
                keys = normal_lifecycle.begin(
                    prof, [serial, asset], "att-1",
                    scenario_run_id="srun-sr-1", owned_plan_digest=digest, allow_same_run=True,
                )
                # Missing session-absence blocks
                normal_lifecycle.finish(prof, keys, "att-1", stage="host_runner_returned", clean_worker_exit=True)
                with self.assertRaises(DeviceBusy):
                    normal_lifecycle.begin(prof, [serial, asset], "att-2", scenario_run_id="srun-sr-1", owned_plan_digest=digest, allow_same_run=True)
                normal_lifecycle.record_session_absence(
                    prof, serial=serial, hardware_sha256=hw, attempt="att-1",
                    cleanup=cleanup, quit_returned_utc=datetime.now(timezone.utc).isoformat(),
                    machine_before=machine_before,
                )
                # Wrong run_id, wrong digest, duplicate attempt all blocked
                with self.assertRaises(DeviceBusy):
                    normal_lifecycle.begin(prof, [serial, asset], "att-2", scenario_run_id="srun-OTHER", owned_plan_digest=digest, allow_same_run=True)
                with self.assertRaises(DeviceBusy):
                    normal_lifecycle.begin(prof, [serial, asset], "att-2", scenario_run_id="srun-sr-1", owned_plan_digest=_sha_text("OTHER"), allow_same_run=True)
                with self.assertRaises(DeviceBusy):
                    normal_lifecycle.begin(prof, [serial, asset], "att-1", scenario_run_id="srun-sr-1", owned_plan_digest=digest, allow_same_run=True)
                # Dirty exit record blocks even after clean finish + session absence
                normal_lifecycle.finish(prof, keys, "att-1", stage="host_timeout", clean_worker_exit=False)
                with self.assertRaises(DeviceBusy):
                    normal_lifecycle.begin(prof, [serial, asset], "att-2", scenario_run_id="srun-sr-1", owned_plan_digest=digest, allow_same_run=True)

    def test_same_run_continuation_rejects_marker_missing_keys_field(self):
        """Counterexample probe for normal_lifecycle.py:140 skipping endpoint binding when keys is None."""
        with tempfile.TemporaryDirectory() as tmp:
            fake_la = Path(tmp) / "fake_la"
            fake_la.mkdir()
            prof = Path(tmp) / "prof"
            prof.mkdir()
            serial = "SER-MK-1"
            hw = _sha_text(serial)
            asset = f"physical-asset:{hw}"
            digest = _sha_text("plan-mk-1")
            folder = fake_la / "PumaCanvasPhysicalGuard" / "normal-lifecycle"
            with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(fake_la)}):
                keys = normal_lifecycle.begin(
                    prof, [serial, asset], "att-1",
                    scenario_run_id="srun-mk-1", owned_plan_digest=digest, allow_same_run=True,
                )
                normal_lifecycle.finish(prof, keys, "att-1", stage="host_runner_returned", clean_worker_exit=True)
                # Strip "keys" from each marker and write matching session absence
                markers_sha = {}
                for k in keys:
                    p = folder / f"{k}.pending"
                    obj = json.loads(p.read_text(encoding="utf-8"))
                    obj.pop("keys", None)
                    raw = (json.dumps(obj, sort_keys=True) + "\n").encode("ascii")
                    p.write_bytes(raw)
                    markers_sha[k] = _sha_bytes(raw)
                asset_key = normal_lifecycle._keys([asset])[0]
                abs_rec = {
                    "status": "invalid_session_id",
                    "source": "exact_owned_webdriver_session_readback",
                    "same_listener_verified": True,
                    "session_sha256": _sha_text("s"),
                    "listener_identity_sha256": _sha_text("l"),
                    "observed_utc": datetime.now(timezone.utc).isoformat(),
                    "attempt": "att-1",
                    "hardware_sha256": hw,
                    "markers": markers_sha,
                    "quit_returned_utc": datetime.now(timezone.utc).isoformat(),
                    "machine_before_sha256": _sha_text("m"),
                }
                (folder / f"{asset_key}.session-absence.jsonl").write_text(json.dumps(abs_rec) + "\n", encoding="utf-8")
                with self.assertRaises(DeviceBusy):
                    normal_lifecycle.begin(
                        prof, [serial, asset], "att-2",
                        scenario_run_id="srun-mk-1", owned_plan_digest=digest, allow_same_run=True,
                    )


class TestFileChainGalleryPhoneObservationsAndXSS(unittest.TestCase):
    def _record_valid(self, db: sqlite3.Connection, device_path: str = "/sdcard/DCIM/photo.jpg") -> dict:
        return device_file_chain.record_produced_file(
            db,
            scenario_run_id="srun-df-1",
            node_id="n1",
            attempt_receipt_id="cr-" + "1" * 64,
            device_id="dev-1",
            device_serial_sha256=_sha_text("SER-1"),
            epoch_id="ep-1",
            device_path=device_path,
            content_uri="",
            mime="image/jpeg",
            size_bytes=1234,
            sha256=_sha_text("payload"),
            captured_utc="2026-12-19T01:00:00Z",
        )

    def test_all_android_and_ios_gallery_position_fields_rejected_even_if_misdeclared(self):
        db = sqlite3.connect(":memory:")
        rec = self._record_valid(db)
        cases = [
            ("android", "whatsapp", "send_media", "index"),
            ("android", "whatsapp", "change_profile_picture", "index"),
            ("android", "telegram", "send_media_from_gallery", "media_index"),
            ("android", "telegram_web", "send_media_from_gallery", "media_index"),
            ("android", "slack", "send_picture", "picture_id"),
            ("android", "teleguard", "send_picture", "picture_id"),
            ("ios", "ios_whatsapp", "send_media", "index"),
            ("ios", "ios_telegram", "send_media_from_gallery", "media_index"),
            ("ios", "ios_messages", "send_media", "index"),
        ]
        for platform, app_id, action_id, field in cases:
            with self.subTest(app=app_id, action=action_id, field=field):
                misdeclared_def = {
                    "platform": platform,
                    "commit": file_input_contract.REVIEWED_COMMIT,
                    "actions": [{
                        "id": action_id,
                        "exact_file_identity_inputs": [field],
                        "fields": [{"name": field, "exact_file_identity": True}],
                    }],
                }
                self.assertEqual(
                    file_input_contract.exact_file_identity_inputs({"app_id": app_id, "action_id": action_id}, misdeclared_def),
                    [],
                )
                with self.assertRaises(ValueError):
                    device_file_chain.resolve_and_verify_consumer_input(
                        db,
                        receipt_id=rec["receipt_id"],
                        consumer_device_id="dev-1",
                        consumer_device_serial_sha256=_sha_text("SER-1"),
                        consumer_app_id=app_id,
                        consumer_action_id=action_id,
                        consumer_field=field,
                        definition=misdeclared_def,
                        live_probe=lambda p, u: {"size_bytes": 1234, "sha256": _sha_text("payload")},
                    )

    def test_workstation_origin_traversal_cross_device_and_probe_mismatch_rejected(self):
        db = sqlite3.connect(":memory:")
        for bad_path in (
            r"C:\Users\alice\photo.jpg",
            r"\\host\share\photo.jpg",
            "file:///sdcard/a.jpg",
            "/sdcard/DCIM/../secret.jpg",
            "/sdcard/workstation_preparation/a.jpg",
            "/sdcard/prepare_test_image.jpg",
        ):
            with self.subTest(bad_path=bad_path):
                with self.assertRaises(ValueError):
                    self._record_valid(db, device_path=bad_path)
        rec = self._record_valid(db)
        # Cross device_id rejected
        with self.assertRaises(ValueError):
            device_file_chain.resolve_and_verify_consumer_input(
                db, receipt_id=rec["receipt_id"], consumer_device_id="dev-2",
                consumer_device_serial_sha256=_sha_text("SER-1"),
                consumer_app_id="custom", consumer_action_id="attach_exact", consumer_field="file_ref",
                live_probe=lambda p, u: {"size_bytes": 1234, "sha256": _sha_text("payload")},
            )
        # Cross serial digest rejected
        with self.assertRaises(ValueError):
            device_file_chain.resolve_and_verify_consumer_input(
                db, receipt_id=rec["receipt_id"], consumer_device_id="dev-1",
                consumer_device_serial_sha256=_sha_text("SER-2"),
                consumer_app_id="custom", consumer_action_id="attach_exact", consumer_field="file_ref",
                live_probe=lambda p, u: {"size_bytes": 1234, "sha256": _sha_text("payload")},
            )
        # Probe drift rejected
        for bad_probe in (None, {"size_bytes": 9999, "sha256": _sha_text("payload")}, {"size_bytes": 1234, "sha256": _sha_text("other")}):
            with self.subTest(probe=bad_probe):
                with self.assertRaises(ValueError):
                    device_file_chain.resolve_and_verify_consumer_input(
                        db, receipt_id=rec["receipt_id"], consumer_device_id="dev-1",
                        consumer_device_serial_sha256=_sha_text("SER-1"),
                        consumer_app_id="custom", consumer_action_id="attach_exact", consumer_field="file_ref",
                        live_probe=lambda p, u, bp=bad_probe: bp,
                    )

    def test_device_path_rejects_shell_metacharacters_for_adb_probe(self):
        """Counterexample probe for device_file_chain.py:101-120 + action_runner.py:1042-1049."""
        db = sqlite3.connect(":memory:")
        for evil_path in (
            "/sdcard/DCIM/a.jpg;id",
            "/sdcard/DCIM/$(touch /data/local/tmp/pwn).jpg",
            "/sdcard/DCIM/`whoami`.jpg",
            "/sdcard/DCIM/a.jpg\nid",
        ):
            with self.subTest(evil_path=evil_path):
                with self.assertRaises(ValueError):
                    self._record_valid(db, device_path=evil_path)

    def test_tampered_phone_observations_jsonl_rejected_by_check_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            _reset_wb_data(Path(tmp) / "data")
            zip_bytes, _ = _seed_physical_run_for_export(Path(tmp), srun_id="srun-po-1")
            res = check_package.check(zip_bytes)
            self.assertEqual(res["status"], "consistent")

            with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zin:
                manifest = json.loads(zin.read("manifest.json").decode("utf-8"))
                po_line = json.loads(zin.read("phone-observations.jsonl").decode("utf-8").splitlines()[0])

            # 1. Missing phone-observations.jsonl when manifest lists it
            z_miss = _rewrite_zip(zip_bytes, remove={"phone-observations.jsonl"})
            with self.assertRaises(ValueError):
                check_package.check(z_miss)

            # 2. Tampered outcome without updating history
            bad_po = dict(po_line, outcome="not_seen")
            bad_claim = {k: v for k, v in bad_po.items() if k != "schema_version"}
            bad_manifest = json.loads(json.dumps(manifest))
            bad_manifest["phone_observations"] = [bad_claim]
            z_out = _rewrite_zip(zip_bytes, replacements={
                "phone-observations.jsonl": (json.dumps(bad_po) + "\n").encode("utf-8"),
                "manifest.json": json.dumps(bad_manifest).encode("utf-8"),
            })
            with self.assertRaises(ValueError):
                check_package.check(z_out)

            # 3. Tampered subject_sha256
            bad_po2 = dict(po_line, subject_sha256=_sha_text("forged"))
            bad_claim2 = {k: v for k, v in bad_po2.items() if k != "schema_version"}
            bad_manifest2 = json.loads(json.dumps(manifest))
            bad_manifest2["phone_observations"] = [bad_claim2]
            z_subj = _rewrite_zip(zip_bytes, replacements={
                "phone-observations.jsonl": (json.dumps(bad_po2) + "\n").encode("utf-8"),
                "manifest.json": json.dumps(bad_manifest2).encode("utf-8"),
            })
            with self.assertRaises(ValueError):
                check_package.check(z_subj)

            # 4. Stream differs from manifest
            z_diff = _rewrite_zip(zip_bytes, replacements={
                "phone-observations.jsonl": (json.dumps(dict(po_line, note="drift")) + "\n").encode("utf-8"),
            })
            with self.assertRaises(ValueError):
                check_package.check(z_diff)

            # 5. Forbidden field can_record
            bad_po3 = dict(po_line, can_record=True)
            bad_claim3 = {k: v for k, v in bad_po3.items() if k != "schema_version"}
            bad_manifest3 = json.loads(json.dumps(manifest))
            bad_manifest3["phone_observations"] = [bad_claim3]
            z_forb = _rewrite_zip(zip_bytes, replacements={
                "phone-observations.jsonl": (json.dumps(bad_po3) + "\n").encode("utf-8"),
                "manifest.json": json.dumps(bad_manifest3).encode("utf-8"),
            })
            with self.assertRaises(ValueError):
                check_package.check(z_forb)

            _reset_wb_data(_SUITE_DATA)

    def test_phone_observations_rejects_empty_history_id_chain(self):
        """Counterexample probe for check_package.py:354-360 allowing empty h['id'] chain."""
        with tempfile.TemporaryDirectory() as tmp:
            _reset_wb_data(Path(tmp) / "data")
            zip_bytes, _ = _seed_physical_run_for_export(Path(tmp), srun_id="srun-po-emptyid", history_id="")
            with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zin:
                manifest = json.loads(zin.read("manifest.json").decode("utf-8"))
                po_line = json.loads(zin.read("phone-observations.jsonl").decode("utf-8").splitlines()[0])
            # Append a second history entry whose corrects="" matches the empty id of entry 0
            second = dict(po_line["history"][0], id="", corrects="", outcome="not_seen")
            po_line["history"].append(second)
            po_line["outcome"] = "not_seen"
            claim = {k: v for k, v in po_line.items() if k != "schema_version"}
            manifest["phone_observations"] = [claim]
            z_empty = _rewrite_zip(zip_bytes, replacements={
                "phone-observations.jsonl": (json.dumps(po_line) + "\n").encode("utf-8"),
                "manifest.json": json.dumps(manifest).encode("utf-8"),
            })
            with self.assertRaises(ValueError):
                check_package.check(z_empty)
            _reset_wb_data(_SUITE_DATA)

    def test_manual_activity_js_xss_escaping(self):
        js_path = (REPO_ROOT / "ui" / "modules" / "manual-activity.js").resolve()
        # Execute the real ES module's renderManualBoundaryPanel with XSS payloads in node,
        # resolving the browser-root "/modules/text.js" import to an inline stub.
        script = f"""
import fs from "node:fs";
const src = fs.readFileSync({json.dumps(str(js_path))}, "utf8")
  .replace('from "/modules/text.js"', 'from "data:text/javascript,export const phoneDisplayName=()=>\\x27\\x27;"');
const mod = await import("data:text/javascript;base64," + Buffer.from(src).toString("base64"));
const el = () => ({{ hidden: false, disabled: false, textContent: "", value: "", onsubmit: null, onclick: null }});
const container = {{
  innerHTML: "",
  querySelector() {{ return el(); }},
}};
const xss = `<img src=x onerror=alert(1)>"'><script>alert(2)</script>`;
mod.renderManualBoundaryPanel(container, {{
  scenarioRunId: xss,
  boundary: {{ node_id: xss, state: xss }},
  api: async () => ({{}}),
}});
if (container.innerHTML.includes("<img") || container.innerHTML.includes("<script")) {{
  console.error("UNESCAPED_XSS:" + container.innerHTML);
  process.exit(1);
}}
console.log("ESCAPED_OK");
"""
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
        self.assertEqual(proc.stdout.strip(), "ESCAPED_OK")


class TestServerManualBoundaryEndpoints(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.data = Path(cls.tmp.name) / "data"
        _reset_wb_data(cls.data)
        with wb.transaction() as db:
            cls.did, _ = _seed_physical_device(db, serial="SER-SRV-1", epoch_id="ep-srv-1")
            recovery.ensure_schema(db)
            continuation.ensure_schema(db)
            now_iso = datetime.now(timezone.utc).isoformat()
            scn_srv = _make_settings_scenario("scn-srv", cls.did)
            db.execute("INSERT INTO scenario_revisions(scenario_id,revision,name,body,saved_at) VALUES (?,?,?,?,?)",
                       ("scn-srv", 1, scn_srv["name"], json.dumps(scn_srv), now_iso))
            db.execute("INSERT INTO scenario_runs(id,scenario_id,scenario_revision,state,started_at) VALUES ('srun-srv-1','scn-srv',1,'paused_at_manual_boundary',?)", (now_iso,))
            manual_checkpoint.pause_at_boundary(
                db, scenario_run_id="srun-srv-1", node_id="m1", device_id=cls.did, epoch_id="ep-srv-1",
                completed_node_ids=["n1"], remaining_node_ids=["n2"],
                session_released=True, session_absence_sha256=_sha_text("abs-srv"),
            )
        cls.live_srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.live_srv.preview = False
        cls.live_port = cls.live_srv.server_address[1]
        cls.live_thread = threading.Thread(target=cls.live_srv.serve_forever, daemon=True)
        cls.live_thread.start()

        cls.prev_srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.prev_srv.preview = True
        cls.prev_port = cls.prev_srv.server_address[1]
        cls.prev_thread = threading.Thread(target=cls.prev_srv.serve_forever, daemon=True)
        cls.prev_thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.live_srv.shutdown()
        cls.live_srv.server_close()
        cls.prev_srv.shutdown()
        cls.prev_srv.server_close()
        _reset_wb_data(_SUITE_DATA)
        cls.tmp.cleanup()

    def _post(self, port: int, path: str, body: bytes | dict, *, token: str | None = server.TOKEN) -> tuple[int, dict]:
        raw = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        headers = {"Content-Type": "application/json", "Content-Length": str(len(raw))}
        if token is not None:
            headers["X-PUMA-Token"] = token
        req = Request(f"http://127.0.0.1:{port}{path}", data=raw, headers=headers, method="POST")
        try:
            with urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    def test_verify_and_resume_reject_missing_and_bad_csrf(self):
        for route in ("/api/scenario-runs/srun-srv-1/manual-boundary/verify", "/api/scenario-runs/srun-srv-1/resume"):
            for tok in (None, "", "wrong-token"):
                with self.subTest(route=route, tok=tok):
                    code, _ = self._post(self.live_port, route, {"node_id": "m1"}, token=tok)
                    self.assertEqual(code, 403)

    def test_verify_and_resume_reject_preview_mode(self):
        for route in ("/api/scenario-runs/srun-srv-1/manual-boundary/verify", "/api/scenario-runs/srun-srv-1/resume"):
            with self.subTest(route=route):
                code, _ = self._post(self.prev_port, route, {"node_id": "m1"})
                self.assertEqual(code, 403)

    def test_verify_and_resume_reject_bad_body_and_extra_path(self):
        for route in ("/api/scenario-runs/srun-srv-1/manual-boundary/verify", "/api/scenario-runs/srun-srv-1/resume"):
            for bad_body in (b"{not json", b"[]", b'"string"', b"null"):
                with self.subTest(route=route, body=bad_body):
                    code, _ = self._post(self.live_port, route, bad_body)
                    self.assertGreaterEqual(code, 400)
                    self.assertLess(code, 500)
        for extra in (
            "/api/scenario-runs/srun-srv-1/extra/manual-boundary/verify",
            "/api/scenario-runs/srun-srv-1/extra/resume",
        ):
            code, _ = self._post(self.live_port, extra, {"node_id": "m1"})
            self.assertGreaterEqual(code, 400)

    def test_resume_rejects_string_entered_or_completed_node_ids(self):
        """Counterexample probe for server.py:1462 list(body.get('entered_or_completed_node_ids') or [])."""
        with wb.transaction() as db:
            now_iso = datetime.now(timezone.utc).isoformat()
            db.execute("INSERT OR REPLACE INTO scenario_runs(id,scenario_id,scenario_revision,state,started_at) VALUES ('srun-srv-str','scn-srv',1,'paused_at_manual_boundary',?)", (now_iso,))
            manual_checkpoint.pause_at_boundary(
                db, scenario_run_id="srun-srv-str", node_id="m1", device_id=self.did, epoch_id="ep-srv-1",
                completed_node_ids=["n1"], remaining_node_ids=["n2"],
                session_released=True, session_absence_sha256=_sha_text("abs-str"),
            )
            ver = manual_checkpoint.verify_boundary_and_authorize_resume(
                db, scenario_run_id="srun-srv-str", node_id="m1", operator="alice", outcome="observed",
                note="ok", fresh_state_check="ok", fresh_state_sha256=_sha_text("fs"), device_epoch_id="ep-srv-1",
            )
        code, payload = self._post(
            self.live_port,
            "/api/scenario-runs/srun-srv-str/resume",
            {"node_id": "m1", "resume_token": ver["resume_token"], "entered_or_completed_node_ids": "n2"},
        )
        self.assertEqual(code, 400)
        self.assertIn("list", payload.get("error", "").lower())

    def test_verify_endpoint_rejects_stale_live_device_epoch(self):
        """Counterexample probe for server.py:1434-1455 not checking live device epoch."""
        with wb.transaction() as db:
            db.execute("UPDATE device_epochs SET is_active=0 WHERE device_id=?", (self.did,))
            db.execute(
                "INSERT INTO device_epochs(id, device_id, epoch_number, label, started_at, is_active) VALUES ('ep-srv-NEW', ?, 2, 'new', ?, 1)",
                (self.did, datetime.now(timezone.utc).isoformat()),
            )
        try:
            code, payload = self._post(
                self.live_port,
                "/api/scenario-runs/srun-srv-1/manual-boundary/verify",
                {
                    "node_id": "m1",
                    "operator": "alice",
                    "outcome": "observed",
                    "fresh_state_check": "checked screen",
                    "fresh_state_sha256": _sha_text("screen"),
                    "device_epoch_id": "ep-srv-1",
                },
            )
            self.assertGreaterEqual(code, 400, f"Server accepted stale paused epoch after live epoch switched: {payload}")
        finally:
            with wb.transaction() as db:
                db.execute("DELETE FROM device_epochs WHERE id='ep-srv-NEW'")
                db.execute("UPDATE device_epochs SET is_active=1 WHERE id='ep-srv-1'")


if __name__ == "__main__":
    unittest.main()
