"""Wave 1 tests: phone-observations package checks, planned_test_markers exports, and UX-22 state sync."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

from openpyxl import load_workbook

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import check_package
import export
import journal_store
import observations
from puma_canvas.engine import intervention, recovery, test_markers
import pumax_selected
import workbench as wb


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_event(row: dict) -> str:
    return json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _rewrite_zip(raw: bytes, *, replacements: dict[str, bytes] | None = None,
                 remove: set[str] | None = None, update_hashes: bool = True) -> bytes:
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
                sha_lines.append(f"{_sha256_bytes(entries[name])}  {name}")
            zout.writestr("SHA256SUMS.txt", ("\n".join(sha_lines) + "\n").encode("utf-8"))
        else:
            for name, payload in entries.items():
                zout.writestr(name, payload)
    return buf.getvalue()


def _build_physical_run_fixture(
    base_dir: Path,
    *,
    srun_id: str,
    add_markers: bool = False,
    target_device: bool = False,
    actor_epoch: str = "ep-actor-1",
    add_observation: bool = True,
    unbound_observation: bool = False,
) -> dict:
    """Create a realistic physical scenario run with valid hash-chained ledger and artefacts."""
    actor_did = "a" * 64
    target_did = "b" * 64 if target_device else ""
    target_epoch = "ep-target-1" if target_device else ""
    scn_id = f"scn-{srun_id}"
    node_id = "node-1"
    run_id = f"run-{srun_id}"
    native_attempt_id = f"att-{srun_id}"
    started = "2026-12-19T01:00:00.000Z"
    ended = "2026-12-19T01:00:05.000Z"
    fingerprint = "c" * 64

    node = {
        "id": node_id,
        "kind": "action",
        "app_id": "whatsapp",
        "action_id": "send_message",
        "label": "Send message",
        "device_id": actor_did,
        **({"target_device_id": target_did} if target_did else {}),
        "inputs": {"message_text": "{{marker.message}}"} if add_markers else {"message_text": "hello"},
        "assertions": {"expected": "Message visible on actor handset"},
    }
    scenario_doc = {
        "id": scn_id,
        "name": "Physical Test Plan",
        "revision": 1,
        "nodes": [node],
        "edges": [],
        "groups": [],
        "defaults": {"timeout_s": 120},
        "metadata": {},
    }

    run_dir = base_dir / f"artefacts-{srun_id}"
    run_dir.mkdir(parents=True, exist_ok=True)

    # Build valid hash-chained ledger.jsonl, results.json, ledger_manifest.json
    e1_body = {
        "seq": 1,
        "prev_sha256": "0" * 64,
        "event_type": "attempt_started",
        "attempt_id": native_attempt_id,
        "node_id": node_id,
        "action": "send_message",
    }
    e1_sha = _sha256_bytes(_canonical_event(e1_body).encode("utf-8"))
    e1 = {**e1_body, "entry_sha256": e1_sha}

    e2_body = {
        "seq": 2,
        "prev_sha256": e1_sha,
        "event_type": "attempt_finished",
        "attempt_id": native_attempt_id,
        "status": "PASS",
    }
    e2_sha = _sha256_bytes(_canonical_event(e2_body).encode("utf-8"))
    e2 = {**e2_body, "entry_sha256": e2_sha}

    ledger_bytes = (json.dumps(e1) + "\n" + json.dumps(e2) + "\n").encode("utf-8")
    ledger_path = run_dir / "ledger.jsonl"
    ledger_path.write_bytes(ledger_bytes)

    results_bytes = json.dumps({
        "metadata": {
            "run_id": run_id,
            "app_id": "whatsapp",
            "execution_channel": "physical",
            "is_synthetic_simulation": False,
        },
        "scenarios": {"step-01-send_message": {"status": "PASS"}},
    }).encode("utf-8")
    results_path = run_dir / "results.json"
    results_path.write_bytes(results_bytes)

    ledger_manifest_bytes = json.dumps({
        "storage_kind": "append_only_hash_chained_jsonl",
        "schema_version": 1,
        "run_id": run_id,
        "app_id": "whatsapp",
        "entry_count": 2,
        "head_sha256": e2_sha,
        "artifact_sha256": {
            "ledger.jsonl": _sha256_bytes(ledger_bytes),
            "results.json": _sha256_bytes(results_bytes),
        },
    }).encode("utf-8")
    ledger_manifest_path = run_dir / "ledger_manifest.json"
    ledger_manifest_path.write_bytes(ledger_manifest_bytes)

    artifacts = [
        {"name": "ledger.jsonl", "kind": "ledger", "path": str(ledger_path),
         "size": len(ledger_bytes), "sha256": _sha256_bytes(ledger_bytes)},
        {"name": "results.json", "kind": "results", "path": str(results_path),
         "size": len(results_bytes), "sha256": _sha256_bytes(results_bytes)},
        {"name": "ledger_manifest.json", "kind": "ledger_manifest", "path": str(ledger_manifest_path),
         "size": len(ledger_manifest_bytes), "sha256": _sha256_bytes(ledger_manifest_bytes)},
    ]

    native_run = {
        "id": run_id,
        "attempt_id": native_attempt_id,
        "app_id": "whatsapp",
        "app_name": "WhatsApp",
        "app_version": "2.25.1",
        "app_build": "100",
        "android": "14",
        "api": "34",
        "started": started,
        "ended": ended,
        "execution_state": "passed",
        "observation_state": "not_checked",
        "review_state": "pending",
        "is_synthetic_simulation": False,
        "execution_channel": "physical",
        "record_origin": "canvas_run",
        "device_id": actor_did,
        "device_label": "Bench Pixel",
        "epoch_id": actor_epoch,
        "counts": {"PASS": 1, "FAIL": 0, "BLOCKED": 0, "SKIPPED": 0, "INCONCLUSIVE": 0, "UNKNOWN": 0},
        "cases": 1,
        "case_rows": [
            {"id": "step-01-send_message", "status": "PASS", "source": "results.json",
             "source_ref": "step-01-send_message", "at": started, "action": "send_message",
             "expected": "Message visible", "observation": "The action returned."},
        ],
        "events": [],
        "artifacts": artifacts,
        "metadata": {"execution_channel": "physical", "is_synthetic_simulation": False},
    }

    with wb.transaction() as db:
        db.execute(
            "INSERT INTO scenarios(id, name, revision, seed, body, updated_at, created_at) VALUES(?, ?, ?, ?, ?, ?, ?)",
            (scn_id, scenario_doc["name"], 1, 0, json.dumps(scenario_doc), started, started),
        )
        db.execute(
            "INSERT INTO scenario_revisions(scenario_id, revision, name, body, saved_at) VALUES(?, ?, ?, ?, ?)",
            (scn_id, 1, scenario_doc["name"], json.dumps(scenario_doc), started),
        )
        db.execute(
            "INSERT INTO runs(id, source, imported, body) VALUES(?, ?, ?, ?)",
            (run_id, f"src-{run_id}", started, json.dumps(native_run)),
        )
        fitness = {
            "canvas_build": wb.CANVAS_BUILD,
            "canvas_source_commit": "0" * 40,
            "fingerprint": fingerprint,
            "execution_channel": "physical",
            "is_synthetic_simulation": False,
            "attempt_history": [
                {
                    "node_id": node_id,
                    "iteration": 1,
                    "sequence": 1,
                    "action_iteration": 1,
                    "action_iteration_total": 1,
                    "attempt": 1,
                    "state": "passed",
                    "started_at": started,
                    "ended_at": ended,
                    "outcome": "Returned",
                    "error": "",
                    "run_id": run_id,
                    "device_id": actor_did,
                }
            ],
        }
        db.execute(
            """INSERT INTO scenario_runs(
                id, scenario_id, scenario_revision, state, started_at, ended_at,
                summary, validation_json, log_text, fitness_json, run_ids_json
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (srun_id, scn_id, 1, "completed", started, ended, "Completed",
             json.dumps({"logical_valid": True}), "", json.dumps(fitness), json.dumps([run_id])),
        )
        db.execute(
            """INSERT INTO scenario_node_runs(
                scenario_run_id, node_id, device_id, attempt, state, started_at, ended_at,
                outcome, error, run_id, gtl_log, screenshot_path
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (srun_id, node_id, actor_did, 1, "passed", started, ended, "Returned", "", run_id, "", ""),
        )
        recovery.ensure_schema(db)
        prep = recovery.prepare(
            db,
            srun_id=srun_id,
            node_id=node_id,
            iteration=1,
            repetition=1,
            attempt=1,
            actor_device_id=actor_did,
            target_device_id=target_did,
            admitted_at=started,
            configuration_sha256="d" * 64,
            execution_channel="physical",
            sequence=1,
            actor_epoch_id=actor_epoch,
            target_epoch_id=target_epoch,
            output_key=f"out-{srun_id}.json",
        )
        recovery.finish(
            db,
            prep.receipt_id,
            disposition="passed",
            finished_at=ended,
            run_id=run_id,
            native_attempt_id=native_attempt_id,
            runner_duration_ms=5000,
            stage="finished",
        )
        receipt = recovery.read_attempts(db, srun_id)[0]
        if add_observation and actor_epoch:
            subject = observations._phone_subject(receipt, "actor", actor_did, actor_epoch)
            obs_epoch = "ep-wrong" if unbound_observation else actor_epoch
            ctx = {
                "role": "actor",
                "device_id": actor_did,
                "epoch_id": obs_epoch,
                "observed_at": ended,
                "reference": "Frame 12",
                "reason": "",
            }
            db.execute(
                """INSERT INTO step_verifications(
                    id, run_id, step_id, attempt_id, subject_sha256, observer_kind,
                    observation_method, verification_outcome, actor, observed_note,
                    recorded_at, correction_of, handset_context_json
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (f"sv-{srun_id}", srun_id, node_id, prep.receipt_id, subject,
                 observations.PHONE_KIND, observations.PHONE_METHOD, "seen",
                 "Operator A", "Message appeared on screen", ended, "",
                 json.dumps(ctx, ensure_ascii=False)),
            )
        marker_manifest = None
        if add_markers:
            layout = test_markers.plan([node], iterations=2)
            marker_manifest = test_markers.reserve(db, srun_id, fingerprint, layout)

    return {
        "srun_id": srun_id,
        "scenario_id": scn_id,
        "node_id": node_id,
        "run_id": run_id,
        "native_attempt_id": native_attempt_id,
        "receipt_id": prep.receipt_id,
        "actor_did": actor_did,
        "target_did": target_did,
        "marker_manifest": marker_manifest,
    }


class TestWave1ExportsMarkersUx22(unittest.TestCase):
    @classmethod
    def _restore_and_cleanup(cls):
        journal_store._reset_schema_cache()
        journal_store.clear_dataset_meta_cache()
        intervention.reset_schema_cache()
        wb.DATA = cls._orig_data
        if cls._orig_env_data is None:
            os.environ.pop("PUMA_WORKBENCH_DATA", None)
        else:
            os.environ["PUMA_WORKBENCH_DATA"] = cls._orig_env_data
        cls._tmp.cleanup()

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="puma_wave1_test_")
        cls._orig_data = wb.DATA
        cls._orig_env_data = os.environ.get("PUMA_WORKBENCH_DATA")
        data_dir = Path(cls._tmp.name).resolve() / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        os.environ["PUMA_WORKBENCH_DATA"] = str(data_dir)
        wb.DATA = data_dir
        journal_store._reset_schema_cache()
        journal_store.clear_dataset_meta_cache()
        intervention.reset_schema_cache()
        cls.fixture_dir = Path(cls._tmp.name).resolve() / "fixtures"
        cls.fixture_dir.mkdir(parents=True, exist_ok=True)
        try:
            wb.setup()
            cls.physical = _build_physical_run_fixture(
                cls.fixture_dir,
                srun_id="srun-phys-ok",
                add_markers=True,
                target_device=True,
                add_observation=True,
            )
            cls.physical_scope_unavailable = _build_physical_run_fixture(
                cls.fixture_dir,
                srun_id="srun-phys-noepoch",
                actor_epoch="",
                add_observation=False,
            )
            cls.physical_unbound = _build_physical_run_fixture(
                cls.fixture_dir,
                srun_id="srun-phys-unbound",
                add_observation=True,
                unbound_observation=True,
            )
        except Exception:
            cls._restore_and_cleanup()
            raise

    @classmethod
    def tearDownClass(cls):
        cls._restore_and_cleanup()

    def test_physical_export_with_phone_observations_passes_check_package(self):
        _, zip_bytes = export.make_scenario_run_evidence_package(self.physical["srun_id"])
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            names = set(zf.namelist())
            self.assertIn("phone-observations.jsonl", names)
            self.assertIn("host-attempts.jsonl", names)
            obs_lines = [json.loads(line) for line in zf.read("phone-observations.jsonl").splitlines()]
            self.assertEqual(len(obs_lines), 2)
            self.assertEqual({row["role"] for row in obs_lines}, {"actor", "target"})
            actor_row = next(row for row in obs_lines if row["role"] == "actor")
            self.assertEqual(actor_row["schema_version"], "canvas.phone-observation/1")
            self.assertEqual(actor_row["outcome"], "seen")
            self.assertEqual(actor_row["history_status"], "bound")
        digest = _sha256_bytes(zip_bytes)
        result = check_package.check(
            zip_bytes,
            run_id=self.physical["srun_id"],
            scenario_id=self.physical["scenario_id"],
            revision=1,
            sha256=digest,
        )
        self.assertEqual(result["status"], "consistent")
        self.assertEqual(result["origin"], "physical")
        self.assertEqual(result["gaps"], [])

    def test_physical_scope_unavailable_and_unbound_observations_pass_check_package(self):
        for key, expected_status in (
            ("physical_scope_unavailable", "scope_unavailable"),
            ("physical_unbound", "unbound"),
        ):
            srun_id = getattr(self, key)["srun_id"]
            _, zip_bytes = export.make_scenario_run_evidence_package(srun_id)
            with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
                obs_lines = [json.loads(line) for line in zf.read("phone-observations.jsonl").splitlines()]
                self.assertEqual(obs_lines[0]["history_status"], expected_status)
                self.assertEqual(obs_lines[0]["outcome"], "not_checked")
            result = check_package.check(zip_bytes, run_id=srun_id)
            self.assertEqual(result["status"], "consistent", key)

    def test_tampered_phone_observations_and_unexpected_member_fail_closed(self):
        _, zip_bytes = export.make_scenario_run_evidence_package(self.physical["srun_id"])
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            orig_obs_raw = zf.read("phone-observations.jsonl")
            orig_obs = [json.loads(line) for line in orig_obs_raw.splitlines()]
            orig_manifest = json.loads(zf.read("manifest.json"))

        # 1. Bad SHA (tampered bytes without updating SHA256SUMS.txt)
        bad_sha_zip = _rewrite_zip(
            zip_bytes,
            replacements={"phone-observations.jsonl": orig_obs_raw + b" "},
            update_hashes=False,
        )
        with self.assertRaises(check_package.Inconsistent):
            check_package.check(bad_sha_zip)

        # 2. Invalid JSON with updated SHA256SUMS.txt
        bad_json_zip = _rewrite_zip(
            zip_bytes,
            replacements={"phone-observations.jsonl": b"{not-json}\n"},
        )
        with self.assertRaises(check_package.Inconsistent):
            check_package.check(bad_json_zip)

        # 3. Extra/mismatched row count with updated SHA256SUMS.txt
        bad_count_zip = _rewrite_zip(
            zip_bytes,
            replacements={"phone-observations.jsonl": orig_obs_raw + orig_obs_raw.splitlines()[0] + b"\n"},
        )
        with self.assertRaises(check_package.Inconsistent):
            check_package.check(bad_count_zip)

        # 4. Mismatched content vs manifest with updated SHA256SUMS.txt
        flipped = [dict(orig_obs[0], outcome="not_seen"), orig_obs[1]]
        bad_content_zip = _rewrite_zip(
            zip_bytes,
            replacements={
                "phone-observations.jsonl": "".join(json.dumps(r) + "\n" for r in flipped).encode("utf-8"),
            },
        )
        with self.assertRaises(check_package.Inconsistent):
            check_package.check(bad_content_zip)

        # 5. Tampered both manifest & JSONL: bad subject_sha256
        bad_subj_manifest = json.loads(json.dumps(orig_manifest))
        bad_subj_manifest["phone_observations"][0]["subject_sha256"] = "0" * 64
        bad_subj_obs = [dict(orig_obs[0], subject_sha256="0" * 64), orig_obs[1]]
        bad_subj_zip = _rewrite_zip(
            zip_bytes,
            replacements={
                "manifest.json": json.dumps(bad_subj_manifest).encode("utf-8"),
                "phone-observations.jsonl": "".join(json.dumps(r) + "\n" for r in bad_subj_obs).encode("utf-8"),
            },
        )
        with self.assertRaises(check_package.Inconsistent):
            check_package.check(bad_subj_zip)

        # 6. Tampered both manifest & JSONL: can_record leaked
        leaked_manifest = json.loads(json.dumps(orig_manifest))
        leaked_manifest["phone_observations"][0]["can_record"] = True
        leaked_obs = [dict(orig_obs[0], can_record=True), orig_obs[1]]
        leaked_zip = _rewrite_zip(
            zip_bytes,
            replacements={
                "manifest.json": json.dumps(leaked_manifest).encode("utf-8"),
                "phone-observations.jsonl": "".join(json.dumps(r) + "\n" for r in leaked_obs).encode("utf-8"),
            },
        )
        with self.assertRaises(check_package.Inconsistent):
            check_package.check(leaked_zip)

        # 7. Tampered both manifest & JSONL: duplicate (receipt_id, role)
        dup_manifest = json.loads(json.dumps(orig_manifest))
        dup_manifest["phone_observations"] = [dup_manifest["phone_observations"][0], dup_manifest["phone_observations"][0]]
        dup_obs = [orig_obs[0], orig_obs[0]]
        dup_zip = _rewrite_zip(
            zip_bytes,
            replacements={
                "manifest.json": json.dumps(dup_manifest).encode("utf-8"),
                "phone-observations.jsonl": "".join(json.dumps(r) + "\n" for r in dup_obs).encode("utf-8"),
            },
        )
        with self.assertRaises(check_package.Inconsistent):
            check_package.check(dup_zip)

        # 8. Missing phone-observations.jsonl while manifest references it
        missing_obs_zip = _rewrite_zip(zip_bytes, remove={"phone-observations.jsonl"})
        with self.assertRaises(check_package.Inconsistent):
            check_package.check(missing_obs_zip)

        # 9. Unexpected ZIP member with valid SHA256SUMS.txt
        unexpected_zip = _rewrite_zip(zip_bytes, replacements={"unexpected-extra.txt": b"rogue"})
        with self.assertRaises(check_package.Inconsistent):
            check_package.check(unexpected_zip)

    def test_pumax_selected_derivation_succeeds_on_physical_zip(self):
        _, zip_bytes = export.make_scenario_run_evidence_package(self.physical["srun_id"])
        digest = _sha256_bytes(zip_bytes)
        listed = pumax_selected.list_direct_attempts(zip_bytes, expected_archive_sha256=digest)
        self.assertEqual(listed["origin"], "physical")
        self.assertEqual(listed["execution"], self.physical["srun_id"])
        self.assertEqual(len(listed["attempts"]), 1)
        attempt = listed["attempts"][0]
        self.assertEqual(attempt["node"], self.physical["node_id"])
        self.assertEqual(attempt["attempt"], self.physical["native_attempt_id"])

        out_buf = io.BytesIO()
        derived = pumax_selected.package_selected_attempt(
            zip_bytes,
            out_buf,
            expected_archive_sha256=digest,
            execution_id=self.physical["srun_id"],
            revision=1,
            node_id=self.physical["node_id"],
            native_attempt_id=self.physical["native_attempt_id"],
        )
        self.assertEqual(derived["scope"], "one_direct_canvas_attempt")
        self.assertGreater(len(out_buf.getvalue()), 0)

    def test_planned_test_markers_projected_to_csv_jsonl_xlsx_manifest_and_html(self):
        entries = self.physical["marker_manifest"]["entries"]
        self.assertEqual(len(entries), 2)
        iter1_marker = next(e["value"] for e in entries if e["scenario_iteration"] == 1)
        iter2_marker = next(e["value"] for e in entries if e["scenario_iteration"] == 2)

        _, zip_bytes = export.make_scenario_run_evidence_package(self.physical["srun_id"])
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            manifest = json.loads(zf.read("manifest.json"))
            csv_text = zf.read("activities.csv").decode("utf-8-sig")
            jsonl_rows = [json.loads(line) for line in zf.read("activities.jsonl").splitlines()]
            xlsx_bytes = zf.read("execution-report.xlsx")
            html_text = zf.read("OPEN-FIRST.html").decode("utf-8")

        # manifest.json & OPEN-FIRST.html
        self.assertEqual(len(manifest["planned_test_markers"]["entries"]), 2)
        self.assertIn(iter1_marker, html_text)
        self.assertIn(iter2_marker, html_text)

        # activities.jsonl matches manifest and projects iteration-1 marker
        self.assertTrue(jsonl_rows)
        self.assertIn(iter1_marker, jsonl_rows[0]["planned_test_markers"])
        self.assertEqual(len(jsonl_rows), len(manifest["activities"]))

        # activities.csv preserves legacy columns and appends Planned test markers
        reader = list(csv.reader(io.StringIO(csv_text)))
        headers = reader[0]
        self.assertEqual(headers[-1], "Planned test markers")
        self.assertEqual(headers[0], "Execution ID")
        self.assertEqual(headers[-2], "Observation / error")
        self.assertIn(iter1_marker, reader[1][-1])

        # execution-report.xlsx contains Planned test markers column, summary row, and dedicated sheet
        wb_xlsx = load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
        self.assertIn("Planned test markers", wb_xlsx.sheetnames)
        summary_ws = wb_xlsx["Execution summary"]
        summary_map = {summary_ws.cell(r, 1).value: summary_ws.cell(r, 2).value for r in range(5, summary_ws.max_row + 1)}
        self.assertEqual(summary_map.get("Planned test markers"), "2")
        act_ws = wb_xlsx["Activities & attempts"]
        act_headers = [act_ws.cell(4, c).value for c in range(1, act_ws.max_column + 1)]
        self.assertEqual(act_headers[-1], "Planned test markers")
        self.assertIn(iter1_marker, str(act_ws.cell(5, act_headers.index("Planned test markers") + 1).value))
        marker_ws = wb_xlsx["Planned test markers"]
        marker_values = [marker_ws.cell(r, 6).value for r in range(5, marker_ws.max_row + 1)]
        self.assertEqual(marker_values, [iter1_marker, iter2_marker])

    def test_planned_test_markers_formula_sanitization_and_secret_scrubbing(self):
        fake_markers = {
            "schema": test_markers.SCHEMA,
            "run_id": self.physical["srun_id"],
            "plan_sha256": "e" * 64,
            "replay_of": None,
            "meaning": "Planned inputs",
            "manifest_sha256": "f" * 64,
            "entries": [
                {
                    "node_id": self.physical["node_id"],
                    "scenario_iteration": 1,
                    "action_repetition": 1,
                    "field": "message_text",
                    "kind": "message",
                    "value": "=CMD|' /C calc'!A0",
                },
                {
                    "node_id": self.physical["node_id"],
                    "scenario_iteration": 2,
                    "action_repetition": 1,
                    "field": "message_text",
                    "kind": "message",
                    "value": "secret=super-secret-value",
                },
            ],
        }
        with mock.patch.object(test_markers, "retained", return_value=fake_markers):
            _, zip_bytes = export.make_scenario_run_evidence_package(self.physical["srun_id"])
        check_res = check_package.check(zip_bytes, run_id=self.physical["srun_id"])
        self.assertEqual(check_res["status"], "consistent")

        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            manifest = json.loads(zf.read("manifest.json"))
            csv_rows = list(csv.reader(io.StringIO(zf.read("activities.csv").decode("utf-8-sig"))))
            jsonl_rows = [json.loads(line) for line in zf.read("activities.jsonl").splitlines()]
            wb_xlsx = load_workbook(io.BytesIO(zf.read("execution-report.xlsx")), data_only=False)

        self.assertNotIn("super-secret-value", json.dumps(manifest))
        self.assertNotIn("super-secret-value", json.dumps(jsonl_rows))
        self.assertEqual(manifest["planned_test_markers"]["entries"][1]["value"], "[REDACTED]")
        self.assertIn("'=CMD|' /C calc'!A0", csv_rows[1][-1])
        marker_ws = wb_xlsx["Planned test markers"]
        formula_cell = marker_ws.cell(5, 6)
        secret_cell = marker_ws.cell(6, 6)
        self.assertEqual(formula_cell.value, "'=CMD|' /C calc'!A0")
        self.assertEqual(formula_cell.data_type, "s")
        self.assertEqual(secret_cell.value, "[REDACTED]")

    def test_ux22_js_prepare_run_syncs_and_invalidates_authoring_check(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "Node.js is required to execute the real JS behavioral test.")
        canvas_src = (REPO_ROOT / "ui" / "canvas.js").read_text(encoding="utf-8")
        # Confirm canvas.js wires syncAuthoringCheck and clears latestAuthoringCheck on resets/failures
        self.assertIn("syncAuthoringCheck:", canvas_src)
        self.assertGreaterEqual(canvas_src.count("latestAuthoringCheck = null;"), 4)

        ui_root = (REPO_ROOT / "ui").resolve().as_uri()
        js_driver = f"""
import assert from "node:assert/strict";
import {{ registerHooks }} from "node:module";

const uiRoot = {json.dumps(ui_root)};
registerHooks({{
  resolve(specifier, context, nextResolve) {{
    if (specifier.startsWith("/")) {{
      return nextResolve(uiRoot + specifier, context);
    }}
    return nextResolve(specifier, context);
  }},
}});

const {{ createRunControls }} = await import(uiRoot + "/modules/run-controls.js");
const {{ captureRunStatusScope, createRunStatus, rememberRunStatusCheck }} = await import(uiRoot + "/modules/run-status.js");
const {{ createRunHistory }} = await import(uiRoot + "/modules/run-history.js");

const elements = new Map();
function makeEl(id) {{
  const el = {{
    id, hidden: false, disabled: false, textContent: "", title: "", className: "",
    innerHTML: "", open: false, isConnected: true, value: "", dataset: {{}}, attrs: {{}}, listeners: {{}},
    classList: {{ remove() {{}}, add() {{}}, toggle() {{}} }},
    setAttribute(k, v) {{ this.attrs[k] = String(v); }},
    getAttribute(k) {{ return this.attrs[k] ?? null; }},
    removeAttribute(k) {{ delete this.attrs[k]; }},
    addEventListener(type, cb) {{ (this.listeners[type] ||= []).push(cb); }},
    querySelector() {{ return null; }},
    prepend() {{}},
    append() {{}},
    focus() {{}},
    showModal() {{
      this.open = true;
      // Immediately cancel "Run on real phones?" when displayed.
      if (id === "#aux-dialog" && elements.get("#aux-dialog-title")?.textContent === "Run on real phones?") {{
        this.close();
      }}
    }},
    close() {{
      this.open = false;
      const list = this.listeners.close || [];
      this.listeners.close = [];
      for (const cb of list) cb();
    }},
  }};
  elements.set(id, el);
  return el;
}}
for (const id of [
  "#run-btn", "#status-pill", "#aux-dialog", "#aux-dialog-title", "#aux-dialog-body",
  "#cancel-live-btn", "#confirm-live-btn", "#node-card", "#edit-selected-node",
  "#run-selected-count", "#run-mode-safety-note", "#run-repeat-count", "#cancel-btn",
  "#suggestion-bar", "#test-stepper", "#run-overlay-pill", "#logs-btn", "#run-mode-btn",
  "#return-unsaved-run", "#run-readiness-close",
]) makeEl(id);
elements.get("#node-card").hidden = true;

const $ = (sel) => elements.get(sel) || makeEl(sel);
const $$ = () => [];
globalThis.document = {{ createElement: (tag) => makeEl("#created-" + tag) }};

const deviceId = "a".repeat(64);
const baseScenario = () => ({{
  id: "scn-1",
  name: "Saved Plan",
  revision: 1,
  nodes: [{{ id: "n1", kind: "action", app_id: "settings", action_id: "get_brightness", label: "Brightness", device_id: deviceId, inputs: {{}} }}],
  edges: [],
  groups: [],
  defaults: {{}},
  metadata: {{}},
}});
const dirtyFingerprint = (s = state.scenario) => JSON.stringify(s);

let latestAuthoringCheck = null;
const apiCalls = [];
let nextValidation = null;
let validateError = null;
const state = {{
  config: {{ preview: false, rehearsal_available: false }},
  apps: {{ settings: {{ name: "Settings", actions: [{{ id: "get_brightness", label: "Get brightness", fields: [] }}] }} }},
  devices: [{{ id: deviceId, alias: "Bench Phone", recorded_device_kind: "physical", is_synthetic: false, transport: "USB", active_epoch_id: "ep1", pending_reconciliation_count: 0 }}],
  scenario: baseScenario(),
  cleanScenarioSnapshot: "",
  selectedNodes: new Set(),
  selectedEdgeId: "",
  runMode: "complete",
  repeatIterations: 1,
  recActiveId: "",
  activeRun: null,
  lastValidation: null,
  runStatusCheck: null,
  nodeIssues: {{}},
  nodeFixes: {{}},
  validationUnavailable: false,
}};
state.cleanScenarioSnapshot = dirtyFingerprint(state.scenario);
const isScenarioDirty = () => dirtyFingerprint(state.scenario) !== state.cleanScenarioSnapshot;
const getCurrentPlanCheck = () => state.runStatusCheck?.current() && latestAuthoringCheck &&
  latestAuthoringCheck.validation === state.lastValidation &&
  latestAuthoringCheck.snapshot === JSON.stringify(state.scenario) ? latestAuthoringCheck.validation : null;

const runStatus = createRunStatus({{
  $, $$, state,
  deviceById: (id) => state.devices.find((d) => d.id === id) || null,
  formatExecDuration: () => "",
  isRunHistoricalAgainstCanvas: () => false,
  readDispatchPending: () => controls.dispatchState.pending,
}});

const controls = createRunControls({{
  $, state,
  api: async (route, body) => {{
    apiCalls.push({{ route, body }});
    if (route === "scenarios/validate") {{
      if (validateError) throw validateError;
      return nextValidation;
    }}
    if (route === "scenarios/phone-scope") {{
      return {{ phones: [{{ device_id: deviceId, roles: [], uses: ["Settings"] }}] }};
    }}
    throw new Error("Unexpected API call: " + route);
  }},
  closeExecNodePopover: () => {{}},
  detectScenarioTargetMix: () => ({{ isMixed: false, targets: state.devices, synCount: 0, phyCount: 1 }}),
  isNodeCardDirty: () => false,
  isScenarioDirty,
  playSound: () => {{}},
  refreshRunsSummaryBadge: async () => {{}},
  renderCanvas: () => runStatus.renderStatusIndicators(),
  renderRunModeControl: () => runStatus.renderRunModeControl(),
  renderTestStepper: () => {{}},
  saveCurrentScenario: async () => {{ throw new Error("UX-08 violated: saveCurrentScenario called"); }},
  scenarioDirtyFingerprint: dirtyFingerprint,
  showValidationDialog: () => {{}},
  openTestDevicePledge: () => {{}},
  openAboutModal: () => {{}},
  openNodeConfig: async () => {{}},
  startRunPolling: () => {{}},
  stepObservedState: () => "",
  toast: () => {{}},
  syncAuthoringCheck: (validation, snapshot = "") => {{
    latestAuthoringCheck = validation ? {{ snapshot, validation }} : null;
  }},
}});

const passingVal = () => ({{
  valid: true,
  logical_valid: true,
  operational_ready: true,
  fingerprint: "f".repeat(64),
  errors: [],
  warnings: [],
  node_issues: {{}},
  node_fixes: {{}},
  execution_plan: [["n1"]],
  resolved_configs: {{ n1: {{ policies: {{ capture_screenshot: false }} }} }},
  layers: {{
    operational: {{
      ready: true,
      devices: [{{
        device_id: deviceId,
        origin: "physical",
        recorded_device_kind: "physical",
        transport_qualification: "supervised_bench",
        test_device_pledge: "recorded",
        online: true,
        server_status: "ready",
      }}],
    }},
  }},
  normal_run_readiness: {{ server_status: "ready", issues: [] }},
  owned_plan: {{ schema: "canvas.owned-saved-plan/1", revision: 1, digest: "e".repeat(64), steps: ["n1"], dependencies: [], blockers: [] }},
}});

// 1. Passing live review followed by cancelling "Run on real phones?" keeps Run records & status pill in sync.
nextValidation = passingVal();
await controls.runScenario();
assert.equal($("#status-pill").textContent, "Live setup checks passed");
assert.equal(getCurrentPlanCheck(), nextValidation);
assert.ok(apiCalls.every((c) => !c.route.includes("execute") && !c.route.includes("save") && !c.route.includes("approval")));

// Verify actual run-history empty state offers "Review and run" (not "Review run setup").
const history = createRunHistory({{
  $, $$, state,
  api: async () => ({{ items: [], total: 0, summary_counts: {{ all: 0 }} }}),
  applyLoadedScenario: () => {{}},
  confirmUnsavedScenarioChanges: () => {{}},
  isScenarioDirty,
  getCurrentPlanCheck,
  openExecutionInspector: () => {{}},
  openTrialQueues: () => {{}},
  toast: () => {{}},
  validateCurrentScenario: async () => {{}},
}});
await history.openRunsHistoryModal();
assert.match($("#runs-list-host").innerHTML, /Review and run/);
$("#aux-dialog").close();

// 2. Editing the scenario invalidates getCurrentPlanCheck() and status pill.
state.scenario.name = "Edited Plan";
assert.equal(getCurrentPlanCheck(), null);
runStatus.renderStatusIndicators();
assert.equal($("#status-pill").textContent, "Live readiness not checked");

// 3. Unsaved dirty draft review does NOT auto-save (UX-08) and keeps latestAuthoringCheck cleared.
nextValidation = passingVal();
await controls.runScenario();
assert.equal(getCurrentPlanCheck(), null);
assert.equal(latestAuthoringCheck, null);

// 4. Reset to clean, re-establish passing check, then failing live review clears latestAuthoringCheck.
state.scenario = baseScenario();
state.cleanScenarioSnapshot = dirtyFingerprint(state.scenario);
nextValidation = passingVal();
await controls.runScenario();
assert.equal(getCurrentPlanCheck(), nextValidation);

nextValidation = {{ ...passingVal(), operational_ready: false, layers: {{ operational: {{ ready: false, devices: [] }} }}, normal_run_readiness: {{ server_status: "ready", issues: [{{ code: "offline", title: "Offline" }}] }} }};
await controls.runScenario();
assert.equal(getCurrentPlanCheck(), null);
assert.equal(latestAuthoringCheck, null);

// 5. Re-establish passing check, then network error during validate clears latestAuthoringCheck.
nextValidation = passingVal();
await controls.runScenario();
assert.equal(getCurrentPlanCheck(), nextValidation);

validateError = new Error("offline");
await assert.rejects(() => controls.runScenario(), /offline/);
assert.equal(getCurrentPlanCheck(), null);
assert.equal(latestAuthoringCheck, null);

// 6. Passive validation (no exactCompleteReview) never produces "Live setup checks passed".
const passive = passingVal();
const scope = captureRunStatusScope(state);
state.lastValidation = passive;
rememberRunStatusCheck(state, passive, scope);
latestAuthoringCheck = {{ snapshot: JSON.stringify(state.scenario), validation: passive }};
runStatus.renderStatusIndicators();
assert.notEqual($("#status-pill").textContent, "Live setup checks passed");

console.log("UX22_NODE_OK");
"""
        proc = subprocess.run(
            [node, "--input-type=module", "-e", js_driver],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}")
        self.assertIn("UX22_NODE_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
