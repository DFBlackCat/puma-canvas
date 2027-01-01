"""Cycle 5 tests for 6-dimension journal provenance, append-only environment
lifecycle events, hash-locked expected outcomes, streaming ZIP manifest counts,
and CASE/UCO 1.4.0 JSON-LD export fixes.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path

from openpyxl import load_workbook

import export
import journal_store
import workbench as wb
from puma_canvas.expected_outcomes import (
    ExpectedOutcome,
    ManifestIntegrityError,
    NegativeSpaceLedger,
    build_expected_outcomes_manifest,
    evaluate_outcome,
    load_expected_outcomes_json,
    verify_manifest_integrity,
    write_expected_outcomes_json,
)


def _make_isolated_data(tc: unittest.TestCase) -> Path:
    tmp = tempfile.TemporaryDirectory(prefix="puma-c5-prov-test-")
    old_data = wb.DATA
    wb.DATA = Path(tmp.name).resolve()
    wb.setup()

    def _cleanup() -> None:
        journal_store.clear_dataset_meta_cache()
        wb.DATA = old_data
        tmp.cleanup()

    tc.addCleanup(_cleanup)
    return wb.DATA


def _seed_device(
    device_id: str,
    serial: str,
    alias: str,
    *,
    transport: str = "usb",
    model: str = "Moto G32",
    is_emulator: bool | None = None,
) -> None:
    details: dict = {
        "platform": "android",
        "model": model,
        "manufacturer": "Google" if is_emulator else "Motorola",
        "android_version": "13",
        "timezone": "Europe/London",
        "clock_offset_ms": 0,
        "transport": transport,
    }
    if is_emulator is not None:
        details["is_emulator"] = is_emulator
    with wb.transaction() as db:
        db.execute(
            "INSERT OR REPLACE INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
            (device_id, serial, alias, "2026-12-20T09:00:00.000Z", json.dumps(details)),
        )
        db.execute(
            """INSERT OR REPLACE INTO device_epochs (
                 id, device_id, epoch_number, label, reason, started_at, is_active,
                 os_version, os_build, security_patch, created_by
               ) VALUES (?, ?, 1, 'Initial', 'Test seed', '2026-12-20T09:00:00.000Z', 1, '13', '', '', 'practitioner')""",
            (f"ep-{device_id[:8]}-1", device_id),
        )


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().lower()


class TestExpectedOutcomesAndNegativeSpace(unittest.TestCase):
    def test_manifest_hash_lock_round_trip_and_tamper_detection(self) -> None:
        file_sha = _sha256_bytes(b"fixture-payload")
        steps = [
            ExpectedOutcome(
                step_id="step-01",
                action_id="open_url",
                label="Visit witness URL",
                check_mode="witness_http",
                expected_http_status=200,
                target_url="https://witness.local/hit/01",
            ),
            ExpectedOutcome(
                step_id="step-02",
                action_id="save_file",
                label="Save fixture file",
                check_mode="evidence_hash",
                expected_sha256=file_sha,
            ),
            ExpectedOutcome(
                step_id="step-03",
                action_id="decoy_url",
                label="Decoy URL stays unvisited",
                check_mode="negative_control",
                target_url="https://witness.local/decoy/99",
            ),
        ]
        manifest = build_expected_outcomes_manifest(
            "run-c5-001",
            "scen-c5-001",
            steps,
            created_at="2026-12-20T10:00:00.000Z",
            author="practitioner",
        )
        ok_res = verify_manifest_integrity(manifest.to_dict(), manifest.manifest_sha256)
        self.assertTrue(ok_res["ok"])
        self.assertFalse(ok_res["tampered"])

        with tempfile.TemporaryDirectory(prefix="puma-eo-") as tmp_dir:
            out_path = Path(tmp_dir) / "expected-outcomes.json"
            written = write_expected_outcomes_json(manifest, out_path)
            loaded = load_expected_outcomes_json(written, expected_sha256=manifest.manifest_sha256)
            self.assertEqual(loaded.manifest_sha256, manifest.manifest_sha256)
            self.assertEqual(len(loaded.steps), 3)

            # Single-character body tamper must be caught.
            tampered = json.loads(written.read_text(encoding="utf-8"))
            tampered["steps"][0]["label"] = "Visit witness URX"
            bad_res = verify_manifest_integrity(tampered, manifest.manifest_sha256)
            self.assertFalse(bad_res["ok"])
            self.assertTrue(bad_res["tampered"])
            with self.assertRaises(ManifestIntegrityError):
                verify_manifest_integrity(tampered, manifest.manifest_sha256, raise_on_mismatch=True)

            # Single-character embedded hash tamper must also be caught.
            tampered_hash = manifest.to_dict()
            last_ch = "0" if tampered_hash["manifest_sha256"][-1] != "0" else "1"
            tampered_hash["manifest_sha256"] = tampered_hash["manifest_sha256"][:-1] + last_ch
            bad_emb = verify_manifest_integrity(tampered_hash, manifest.manifest_sha256)
            self.assertFalse(bad_emb["ok"])
            self.assertTrue(bad_emb["tampered"])

    def test_evaluate_outcome_never_downgrades_failed_automated_checks(self) -> None:
        exp_state = ExpectedOutcome(
            step_id="s-auto",
            check_mode="automated_state",
            expected_state="completed",
            expected_value="ok",
        )
        res_state = evaluate_outcome(
            exp_state,
            {
                "state": "failed",
                "value": "bad",
                "manual_override": True,
                "fallback_to_manual": True,
                "check_mode": "manual_review",
                "practitioner_verdict": "confirmed",
            },
        )
        self.assertEqual(res_state["status"], "failed")
        self.assertFalse(res_state["passed"])
        self.assertEqual(res_state["activity_outcome"], "failed")
        self.assertTrue(res_state["automated_verified"])
        self.assertTrue(res_state["downgrade_prevented"])

        exp_http = ExpectedOutcome(
            step_id="s-http",
            check_mode="witness_http",
            expected_http_status=200,
            target_url="https://witness.local/expected",
        )
        res_http = evaluate_outcome(
            exp_http,
            {
                "request_seen": False,
                "fallback_to_manual": True,
                "practitioner_outcome": "confirmed",
            },
        )
        self.assertEqual(res_http["status"], "failed")
        self.assertFalse(res_http["passed"])
        self.assertTrue(res_http["downgrade_prevented"])

        exp_hash = ExpectedOutcome(
            step_id="s-hash",
            check_mode="evidence_hash",
            expected_sha256=_sha256_bytes(b"expected"),
        )
        res_hash = evaluate_outcome(
            exp_hash,
            {
                "sha256": _sha256_bytes(b"different"),
                "manual_override": True,
            },
        )
        self.assertEqual(res_hash["status"], "failed")
        self.assertFalse(res_hash["passed"])
        self.assertTrue(res_hash["downgrade_prevented"])

        # Manual review and negative control modes behave explicitly.
        exp_manual = ExpectedOutcome(step_id="s-man", check_mode="manual_review")
        self.assertEqual(evaluate_outcome(exp_manual, {})["status"], "manual_review")
        self.assertFalse(evaluate_outcome(exp_manual, {"practitioner_verdict": "confirmed"})["automated_verified"])

        exp_neg = ExpectedOutcome(step_id="s-neg", check_mode="negative_control")
        neg_ok = evaluate_outcome(exp_neg, {"visited": False, "observed_count": 0})
        self.assertEqual(neg_ok["status"], "negative_control_absent")
        self.assertTrue(neg_ok["passed"])
        neg_bad = evaluate_outcome(exp_neg, {"visited": True, "observed_count": 1})
        self.assertEqual(neg_bad["status"], "negative_control_violated")
        self.assertFalse(neg_bad["passed"])
        neg_skip = evaluate_outcome(exp_neg, {"checked": False})
        self.assertEqual(neg_skip["status"], "not_attempted")

    def test_negative_space_ledger_distinguishes_all_four_categories(self) -> None:
        ledger = NegativeSpaceLedger("run-ns-01")
        ledger.record_negative_control("https://decoy.local/unvisited", absent=True, category="unvisited_decoy_url")
        ledger.record_negative_control("/sdcard/Download/should-be-deleted.bin", absent=False, category="deleted_synthetic_file")
        ledger.record_not_attempted("step-07-optional-share", category="skipped_step")
        ledger.record_attempted_failure("step-04-send-message", category="failed_attempt", reason="Timeout")
        summary = ledger.summary()
        self.assertEqual(summary["total"], 4)
        self.assertEqual(summary["negative_control_absent"], 1)
        self.assertEqual(summary["negative_control_violated"], 1)
        self.assertEqual(summary["not_attempted"], 1)
        self.assertEqual(summary["attempted_and_failed"], 1)
        round_trip = NegativeSpaceLedger.from_dict(ledger.to_dict())
        self.assertEqual(round_trip.summary(), summary)


class TestJournalProvenanceLifecycleAndExports(unittest.TestCase):
    def setUp(self) -> None:
        self.data_dir = _make_isolated_data(self)
        _seed_device("dev-phys-01", "ZY22REAL01", "Moto Physical", transport="usb", is_emulator=False)
        _seed_device("dev-emu-01", "emulator-5554", "AVD Pixel", transport="adb", model="sdk_gphone64_x86_64")

    def test_emulator_serial_never_inferred_as_physical(self) -> None:
        self.assertEqual(
            journal_store.infer_device_environment(serial="emulator-5554", explicit="physical"),
            "virtual",
        )
        self.assertEqual(
            journal_store.infer_device_environment(serial="emulator-5556", transport="usb"),
            "virtual",
        )
        entry = journal_store.record_automated_action(
            scenario_run_id="run-emu-01",
            node_id="n1",
            device_id="dev-emu-01",
            device_serial="emulator-5554",
            provenance_dimensions={"device_environment": "physical"},
            app_name="Chrome",
            action_id="open_url",
            action_label="Open URL",
            state="passed",
        )
        self.assertEqual(entry["device_snapshot"]["device_environment"], "virtual")
        self.assertTrue(entry["device_snapshot"]["is_emulator"])
        self.assertEqual(entry["provenance_dimensions"]["device_environment"], "virtual")

        ev = journal_store.append_environment_lifecycle_event(
            event_type="epoch_started",
            run_id="run-emu-01",
            device_id="dev-emu-01",
            device_serial="emulator-5554",
            device_environment="physical",
            environment_epoch_id="ep-emu-v2",
        )
        self.assertEqual(ev["device_environment"], "virtual")

        listed = journal_store.list_entries(scenario_run_id="run-emu-01")["entries"]
        self.assertEqual(listed[0]["provenance_dimensions"]["device_environment"], "virtual")

    def test_environment_lifecycle_events_append_only_and_guards(self) -> None:
        ev1 = journal_store.append_environment_lifecycle_event(
            event_type="epoch_started",
            run_id="run-ep-01",
            device_id="dev-emu-01",
            device_serial="emulator-5554",
            environment_epoch_id="ep-001",
            clock_offset_ms=1200,
            device_time_utc="2026-12-20T10:00:01.200Z",
            host_time_utc="2026-12-20T10:00:00.000Z",
            created_at="2026-12-20T10:00:00.000Z",
        )
        self.assertEqual(ev1["environment_epoch_id"], "ep-001")

        # SQLite triggers enforce append-only immutability.
        with self.assertRaises(sqlite3.IntegrityError):
            with wb.transaction() as db:
                db.execute(
                    "UPDATE environment_lifecycle_events SET snapshot_name = 'tamper' WHERE event_id = ?",
                    (ev1["event_id"],),
                )
        with self.assertRaises(sqlite3.IntegrityError):
            with wb.transaction() as db:
                db.execute(
                    "DELETE FROM environment_lifecycle_events WHERE event_id = ?",
                    (ev1["event_id"],),
                )

        # Reusing previous_epoch_id explicitly or implicitly on snapshot_restored must fail.
        with self.assertRaises(ValueError):
            journal_store.append_environment_lifecycle_event(
                event_type="snapshot_restored",
                run_id="run-ep-01",
                device_id="dev-emu-01",
                previous_epoch_id="ep-001",
                environment_epoch_id="ep-001",
                clock_offset_ms=150,
                device_time_utc="2026-12-20T10:05:00.150Z",
                snapshot_name="clean-base",
            )
        with self.assertRaises(ValueError):
            journal_store.append_environment_lifecycle_event(
                event_type="snapshot_restored",
                run_id="run-ep-01",
                device_id="dev-emu-01",
                environment_epoch_id="ep-001",
                clock_offset_ms=150,
                device_time_utc="2026-12-20T10:05:00.150Z",
                snapshot_name="clean-base",
            )

        # Copying stale clock_offset_ms without fresh measurement must fail.
        with self.assertRaises(ValueError):
            journal_store.append_environment_lifecycle_event(
                event_type="snapshot_restored",
                run_id="run-ep-01",
                device_id="dev-emu-01",
                previous_epoch_id="ep-001",
                environment_epoch_id="ep-002",
                clock_offset_ms=1200,
                snapshot_name="clean-base",
            )
        with self.assertRaises(ValueError):
            journal_store.append_environment_lifecycle_event(
                event_type="snapshot_restored",
                run_id="run-ep-01",
                device_id="dev-emu-01",
                previous_epoch_id="ep-001",
                environment_epoch_id="ep-002",
                clock_offset_ms=150,
                details={"copied_clock_offset": True},
                snapshot_name="clean-base",
            )

        # Valid restore bumps epoch and records new measured clock_offset_ms.
        ev2 = journal_store.append_environment_lifecycle_event(
            event_type="snapshot_restored",
            run_id="run-ep-02",
            device_id="dev-emu-01",
            previous_epoch_id="ep-001",
            environment_epoch_id="ep-002",
            clock_offset_ms=-340,
            device_time_utc="2026-12-20T10:10:00.000Z",
            host_time_utc="2026-12-20T10:10:00.340Z",
            snapshot_name="clean-base",
            created_at="2026-12-20T10:10:00.340Z",
        )
        self.assertEqual(ev2["previous_epoch_id"], "ep-001")
        self.assertEqual(ev2["environment_epoch_id"], "ep-002")
        self.assertEqual(ev2["clock_offset_ms"], -340)

        # Re-measurement yielding the exact same offset with a fresh device_time_utc succeeds.
        ev3 = journal_store.append_environment_lifecycle_event(
            event_type="snapshot_restored",
            run_id="run-ep-03",
            device_id="dev-emu-01",
            environment_epoch_id="ep-003",
            clock_offset_ms=-340,
            device_time_utc="2026-12-20T10:20:00.000Z",
            host_time_utc="2026-12-20T10:20:00.340Z",
            snapshot_name="clean-base",
            created_at="2026-12-20T10:20:00.340Z",
        )
        self.assertEqual(ev3["previous_epoch_id"], "ep-002")
        all_emu = journal_store.list_environment_lifecycle_events(device_id="dev-emu-01")
        self.assertEqual([r["environment_epoch_id"] for r in all_emu], ["ep-001", "ep-002", "ep-003"])

    def test_streaming_zip_manifest_jsonld_expected_outcomes_and_legacy_rows(self) -> None:
        # Prepare a real evidence screenshot file inside DATA for packaging + hashValue typing.
        shot_dir = self.data_dir / "runs" / "run-mix-01"
        shot_dir.mkdir(parents=True, exist_ok=True)
        shot_path = shot_dir / "step-01.png"
        png_bytes = b"\x89PNG\r\n\x1a\nfake-png-payload-for-c5-test"
        shot_path.write_bytes(png_bytes)
        shot_sha = _sha256_bytes(png_bytes)

        syn_prov = {
            "is_synthetic": True,
            "generator": "puma-synthetic-c5",
            "version": "1.0",
            "seed": 42,
            "manifest_sha256": _sha256_bytes(b"syn-manifest"),
            "provenance_stage": "generated",
        }
        e_syn = journal_store.record_automated_action(
            scenario_run_id="run-mix-01",
            node_id="n1",
            device_id="dev-emu-01",
            app_name="WhatsApp",
            action_id="send_message",
            action_label="Send synthetic message",
            state="passed",
            synthetic_provenance=syn_prov,
            evidence_refs=[{"kind": "screenshot", "path": str(shot_path), "sha256": shot_sha}],
        )
        e_farm_fail = journal_store.record_automated_action(
            scenario_run_id="run-mix-01",
            node_id="n2",
            device_id="dev-phys-01",
            app_name="Files",
            action_id="provision_file",
            action_label="Provision fixture file",
            state="failed",
            parameters={"channel": "farm", "provisioned": True},
            synthetic_provenance={**syn_prov, "provenance_stage": "template_derived"},
        )
        journal_store.record_automated_action(
            scenario_run_id="run-mix-01",
            node_id="n3",
            device_id="dev-phys-01",
            app_name="Chrome",
            action_id="open_decoy",
            action_label="Unattempted decoy check",
            state="not_attempted",
        )
        journal_store.add_manual_entry({
            "scenario_run_id": "run-mix-01",
            "device_id": "dev-phys-01",
            "app_name": "Notes",
            "activity": "Manual practitioner note",
            "practitioner_outcome": "confirmed",
        })
        journal_store.amend_entry(
            e_syn["id"],
            {"reason": "Practitioner confirmed screenshot", "practitioner_outcome": "confirmed"},
        )
        journal_store.amend_entry(
            e_farm_fail["id"],
            {"reason": "Missing file on device", "practitioner_outcome": "failed"},
        )

        # Attach hash-locked expected outcomes + negative space + lifecycle event.
        manifest_eo = build_expected_outcomes_manifest(
            "run-mix-01",
            "scen-mix",
            [
                {"step_id": "n1", "check_mode": "automated_state", "expected_state": "passed"},
                {"step_id": "n3", "check_mode": "negative_control"},
            ],
            created_at="2026-12-20T10:00:00.000Z",
        )
        neg_ledger = NegativeSpaceLedger("run-mix-01")
        neg_ledger.record_negative_control("https://decoy.local/never", absent=True, step_id="n3")
        neg_ledger.record_attempted_failure("provision_file", step_id="n2", reason="Transfer failed")
        journal_store.attach_expected_outcomes(
            "run-mix-01",
            manifest_sha256=manifest_eo.manifest_sha256,
            scenario_id="scen-mix",
            expected_outcomes_path="expected-outcomes.json",
            expected_outcomes_json=manifest_eo.to_dict(),
            negative_space_json=neg_ledger.to_dict(),
        )
        with self.assertRaises(journal_store.ConflictError):
            journal_store.attach_expected_outcomes(
                "run-mix-01",
                manifest_sha256=_sha256_bytes(b"different-lock"),
            )
        journal_store.append_environment_lifecycle_event(
            event_type="run_started",
            run_id="run-mix-01",
            device_id="dev-emu-01",
            device_serial="emulator-5554",
            environment_epoch_id="ep-mix-1",
            clock_offset_ms=50,
            device_time_utc="2026-12-20T10:01:00.050Z",
            host_time_utc="2026-12-20T10:01:00.000Z",
        )

        # Inspector convenience helper returns entry + provenance + expected outcomes + lifecycle events.
        insp = journal_store.get_entry_inspector_metadata(e_syn["id"])
        self.assertEqual(insp["provenance_dimensions"]["device_environment"], "virtual")
        self.assertEqual(insp["provenance_dimensions"]["practitioner_verdict"], "confirmed")
        self.assertEqual(insp["expected_outcomes"]["manifest_sha256"], manifest_eo.manifest_sha256)
        self.assertEqual(len(insp["environment_lifecycle_events"]), 1)

        # Standalone manifest and streaming ZIP manifest.json must agree 100%!
        _, _, man_raw = export.export_journal_bundle(scope="all_phones", formats=["manifest"])
        man_standalone = json.loads(man_raw.decode("utf-8"))

        _, _, zip_raw = export.export_journal_bundle(scope="all_phones", formats=["package"])
        with zipfile.ZipFile(io.BytesIO(zip_raw), "r") as zf:
            names = set(zf.namelist())
            self.assertIn("manifest.json", names)
            self.assertIn("gtd-provenance.jsonld", names)
            self.assertIn("SHA256SUMS.txt", names)

            man_zip = json.loads(zf.read("manifest.json").decode("utf-8"))
            self.assertTrue(man_zip["has_synthetic_entries"])
            self.assertEqual(man_zip["synthetic_entry_count"], 2)
            self.assertEqual(man_zip["entry_count"], 4)
            self.assertEqual(man_zip["amendment_count"], 2)
            self.assertEqual(man_zip["device_environment_counts"], {"physical": 3, "virtual": 1})
            self.assertEqual(man_zip["content_origin_counts"], {"generated": 2, "template_derived": 1, "user_supplied": 1})
            self.assertEqual(
                man_zip["execution_method_counts"],
                {"assisted_hybrid": 1, "farm_provisioned": 1, "not_executed": 1, "puma_behavioural": 1},
            )
            self.assertEqual(
                man_zip["activity_outcome_counts"],
                {"failed": 1, "not_attempted": 1, "succeeded": 2},
            )
            self.assertEqual(
                man_zip["practitioner_verdict_counts"],
                {"confirmed": 2, "discrepancy": 1, "unreviewed": 1},
            )
            self.assertEqual(man_zip["expected_outcomes_summary"]["manifest_sha256"], manifest_eo.manifest_sha256)
            self.assertEqual(len(man_zip["environment_lifecycle_events"]), 1)
            self.assertIn("does not claim automatic compliance", man_zip["compliance_note"].lower())

            for key in (
                "has_synthetic_entries",
                "synthetic_entry_count",
                "entry_count",
                "amendment_count",
                "content_origin_counts",
                "execution_method_counts",
                "device_environment_counts",
                "activity_outcome_counts",
                "practitioner_verdict_counts",
                "channel_counts",
                "outcome_counts",
                "provenance_summary",
            ):
                self.assertEqual(man_zip[key], man_standalone[key], msg=key)

            # Verify JSON-LD CASE/UCO 1.4.0 fixes inside the packaged ZIP.
            ld_doc = json.loads(zf.read("gtd-provenance.jsonld").decode("utf-8"))
            self.assertIn("does not claim", ld_doc["puma:conformanceNote"].lower().replace("are not claimed", "does not claim"))
            nodes_by_id = {n["@id"]: n for n in ld_doc["@graph"] if "@id" in n}
            device_ids = {
                n["@id"] for n in ld_doc["@graph"]
                if n.get("@type") == "uco-observable:MobileDevice"
            }
            self.assertTrue(device_ids)

            file_nodes = [n for n in ld_doc["@graph"] if n.get("@type") == "uco-observable:File"]
            self.assertTrue(file_nodes)
            hash_vals = []
            for fn in file_nodes:
                for facet in fn.get("uco-core:hasFacet") or []:
                    for h in facet.get("uco-observable:hash") or []:
                        hash_vals.append(h.get("uco-types:hashValue"))
            self.assertTrue(hash_vals)
            for hv in hash_vals:
                self.assertIsInstance(hv, dict)
                self.assertEqual(hv.get("@type"), "xsd:hexBinary")
                self.assertEqual(hv.get("@value"), shot_sha)

            action_nodes = [
                n for n in ld_doc["@graph"]
                if isinstance(n.get("@type"), list) and "case-investigation:InvestigativeAction" in n["@type"]
            ]
            self.assertEqual(len(action_nodes), 6)  # 4 entries + 2 amendments
            for an in action_nodes:
                for req_prop in (
                    "puma:contentOrigin",
                    "puma:executionMethod",
                    "puma:deviceEnvironment",
                    "puma:activityOutcome",
                    "puma:observedEvidenceCount",
                    "puma:practitionerVerdict",
                ):
                    self.assertIn(req_prop, an, msg=f"{req_prop} missing on {an['@id']}")
                inst_ref = (an.get("uco-action:instrument") or {}).get("@id")
                perf_ref = (an.get("uco-action:performer") or {}).get("@id")
                if inst_ref:
                    self.assertIn(inst_ref, device_ids)
                if perf_ref:
                    self.assertNotIn(perf_ref, device_ids, msg="MobileDevice must not be conflated with performer")
                    perf_node = nodes_by_id[perf_ref]
                    perf_types = perf_node["@type"] if isinstance(perf_node["@type"], list) else [perf_node["@type"]]
                    self.assertTrue(
                        "prov:Agent" in perf_types or "prov:SoftwareAgent" in perf_types,
                        msg=f"Unexpected performer types: {perf_types}",
                    )
                if an["puma:executionMethod"] == "not_executed":
                    self.assertNotIn("uco-action:performer", an)

            # Verify SHA256SUMS.txt covers every file accurately.
            for line in zf.read("SHA256SUMS.txt").decode("utf-8").strip().splitlines():
                expected_sha, rel_name = line.split(None, 1)
                self.assertEqual(_sha256_bytes(zf.read(rel_name.strip())), expected_sha, msg=rel_name)

        # CSV and XLSX keep exact 5 trailing GTD columns for backward compatibility.
        expected_tail = ["Origin", "Truth Domain", "Expected Artefact", "Media Descriptor", "Retracted"]
        _, _, csv_raw = export.export_journal_bundle(scope="all_phones", formats=["csv"])
        csv_rows = list(csv.reader(io.StringIO(csv_raw.decode("utf-8-sig"))))
        self.assertEqual(csv_rows[0][-5:], expected_tail)

        _, _, xlsx_raw = export.export_journal_bundle(scope="all_phones", formats=["xlsx"])
        book = load_workbook(io.BytesIO(xlsx_raw), data_only=True)
        ws = book["Journal Activities"]
        hdr = next(r for r in ws.iter_rows(values_only=True) if list(r[-5:]) == expected_tail)
        self.assertEqual(list(hdr[-5:]), expected_tail)

    def test_legacy_row_without_provenance_dimensions_normalises_on_read(self) -> None:
        with wb.transaction() as db:
            journal_store.ensure_schema(db)
            db.execute(
                """INSERT INTO journal_entries (
                     id, seq, entry_kind, device_id, device_label,
                     app_id, app_name, action_id, action_label, intended_activity,
                     parameters_json, started_at, finished_at, duration_ms,
                     run_outcome, practitioner_outcome, recorded_at,
                     root_entry_id, origin_class, truth_domain
                   ) VALUES (
                     'je-legacy-01', 1, 'manual_activity', 'dev-emu-01', 'AVD Pixel',
                     'chrome', 'Chrome', 'manual_activity', 'Legacy note', 'Legacy note',
                     '{}', '2026-12-20T08:00:00.000Z', '2026-12-20T08:00:00.000Z', 0,
                     'manual', 'unreviewed', '2026-12-20T08:00:00.000Z',
                     'je-legacy-01', 'manual_observation', 'observed'
                   )"""
            )
            db.execute(
                "INSERT INTO journal_entry_time_index(entry_id, occurred_at_us) VALUES ('je-legacy-01', 1766217600000000)"
            )
        rows = journal_store.list_entries()["entries"]
        self.assertEqual(len(rows), 1)
        pd = rows[0]["provenance_dimensions"]
        self.assertEqual(pd["content_origin"], "user_supplied")
        self.assertEqual(pd["execution_method"], "manual_user")
        self.assertEqual(pd["device_environment"], "virtual")
        self.assertEqual(pd["activity_outcome"], "uncertain")
        self.assertEqual(pd["observed_evidence"], {"count": 0, "types": [], "status": "none"})
        self.assertEqual(pd["practitioner_verdict"], "unreviewed")

    def test_synthetic_attribution_consistency_and_no_false_positive_on_automated(self) -> None:
        from tests import run_virtual_regression_lab as rvrl

        # Non-synthetic automated entry (no synthetic_provenance, valid automated_synthesis origin)
        # must NOT be inflated as synthetic in manifest or JSON-LD counts.
        real_auto = {
            "id": "je-auto-real-01",
            "seq": 1,
            "entry_kind": "automated_action",
            "origin_class": "automated_synthesis",
            "truth_domain": "execution_reported",
            "run_outcome": "returned",
            "synthetic_provenance": None,
        }
        counts_real = export._compute_journal_manifest_counts([real_auto], [])
        self.assertFalse(counts_real["has_synthetic_entries"])
        self.assertEqual(counts_real["synthetic_entry_count"], 0)

        ld_real = json.loads(
            export._journal_case_uco_jsonld_bytes_from_ctx(
                {"stem": "real-only", "entries": [real_auto], "amendment_rows": [], "phones": []},
                [],
            ).decode("utf-8")
        )
        ds_real = next(n for n in ld_real["@graph"] if n.get("@type") == "dcat:Dataset")
        self.assertFalse(ds_real["puma:hasSyntheticEntries"])
        self.assertEqual(ds_real["puma:syntheticEntryCount"], 0)

        # Explicit synthetic flags via synthetic_provenance, origin_class, or truth_domain MUST count.
        mixed = [
            real_auto,
            {
                "id": "je-syn-sp",
                "seq": 2,
                "entry_kind": "automated_action",
                "origin_class": "automated_synthesis",
                "truth_domain": "execution_reported",
                "run_outcome": "returned",
                "synthetic_provenance": {"is_synthetic": True, "generator": "unit-test", "provenance_stage": "generated"},
            },
            {
                "id": "je-syn-origin",
                "seq": 3,
                "entry_kind": "automated_action",
                "origin_class": "synthetic",
                "truth_domain": "execution_reported",
                "run_outcome": "returned",
            },
            {
                "id": "je-syn-truth",
                "seq": 4,
                "entry_kind": "automated_action",
                "effective_origin_class": "automated_synthesis",
                "effective_truth_domain": "synthetic",
                "run_outcome": "returned",
            },
        ]
        counts_mix = export._compute_journal_manifest_counts(mixed, [])
        self.assertTrue(counts_mix["has_synthetic_entries"])
        self.assertEqual(counts_mix["synthetic_entry_count"], 3)
        self.assertEqual(counts_mix["provenance_summary"]["synthetic_entry_count"], 3)

        ld_mix = json.loads(
            export._journal_case_uco_jsonld_bytes_from_ctx(
                {"stem": "mix-syn", "entries": mixed, "amendment_rows": [], "phones": []},
                [],
            ).decode("utf-8")
        )
        ds_mix = next(n for n in ld_mix["@graph"] if n.get("@type") == "dcat:Dataset")
        self.assertTrue(ds_mix["puma:hasSyntheticEntries"])
        self.assertEqual(ds_mix["puma:syntheticEntryCount"], 3)

        # End-to-end synthetic regression lab export emits consistent synthetic counts.
        with tempfile.TemporaryDirectory(prefix="puma-c5-syn-d3-") as tmp:
            rep = rvrl.run_synthetic(1, Path(tmp) / "rep.json")
            self.assertEqual(rep["failed_count"], 0, msg=rep["iterations"])
            exp_ds = rep["iterations"][0]["details"]["export_dataset"]
            self.assertTrue(exp_ds["has_synthetic_entries"])
            self.assertEqual(exp_ds["synthetic_entry_count"], 1)
            self.assertEqual(exp_ds["manifest"]["content_origin_counts"], {"generated": 1})
            self.assertTrue(exp_ds["manifest"]["provenance_summary"]["has_synthetic_entries"])
            self.assertEqual(exp_ds["manifest"]["provenance_summary"]["synthetic_entry_count"], 1)


if __name__ == "__main__":
    unittest.main()
