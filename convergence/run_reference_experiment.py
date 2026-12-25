#!/usr/bin/env python3
"""Operation Convergence — Cross-Project Offline Reference Experiment (CONVERGENCE-REF-EXP-001).

Exercises REAL live code across all six active digital forensic portfolio projects
using existing compatible schemas without introducing a second incompatible
ground-truth format and without mutating any external repository or evidence file:

  Stage 1 — PUMA Canvas:
    Compile `message_lifecycle` blueprint, export `PUMABP1:`, run offline rehearsal,
    build `hybrid-gt-v1` rev 1.1 manifest + SYNOD `experiment_definition` (1.0.0).
  Stage 2 — PUMA Quest (read-only live import):
    Validate `observation_record` and `verification_receipt` against live SYNOD
    Draft 2020-12 JSON schemas (`synod_openval_interop.py`), verify zero-INTERNET &
    non-semantic-claim invariants, and execute ECDH P-256 + `device_code_proof`
    mutual authentication round-trip (`quest_desktop_bridge.py`).
  Stage 3 — OpenVAL (read-only live import into isolated temp SQLite DB):
    Initialize isolated `FarmDatabase` (31 immutability triggers), verify raw SQL
    mutation raises `sqlite3.IntegrityError`, verify `timezone_catalog` in-range &
    out-of-range warnings, export CASE/UCO 1.3 JSON-LD + deterministic ZIP bundle,
    and verify integrity with `verify_evidence_bundle_zip()`.
  Stage 4 — VERDICT / Genesis Killa (read-only live import):
    Verify pre/post SHA-256 source non-mutation on shared SQLite WAL fixture,
    real Hickman iOS 17 Biome SEGB stream (`App.InFocus`, read-only), and real
    on-disk OpenVAL v0.2 dataset (`OV-SYNTH-ANDROID-001`, if available on disk).
  Stage 5 — SYNOD (read-only live import):
    Audit byte-exact coverage (`double_counted_bytes == 0`) over the controlled
    SQLite WAL exhibit, reconcile ground truth vs `immutable=1` reader (exposing
    uncheckpointed WAL omissions with `authoritative_source: null`), run qualitative
    dependence-aware ACH, emit `examination_manifest`, and verify with standalone
    `synod-hash-verify` (`semantic_correctness == NOT_ESTABLISHED_BY_HASH`).
  Stage 6 — Ten-Heads (read-only live import):
    Run Ring-0 deterministic interlock (`TenHeadController`) over byte-conservation
    arithmetic, signed clock-offset arithmetic, and budget/contradiction checks
    (`0` external LLM calls).
  Stage 7 — Technical Atlas (`openval-corkami`):
    Verify `DEX-004` (`ios-biome-segb`), `DEX-005` (`sqlite-wal-forensics`), and
    `EXP-003` (`exp-003-portfolio-convergence-reference`) compiled HTML outputs &
    public hygiene compliance.

Explicitly separated Human / Physical / Commercial Gates (NEVER simulated):
  - Physical Moto G32 (`ZY22H6FWVS` / `ZY22HKPKHL`) acceptance (`PUMA-PHYS-ACC-v1.0`)
  - Licensed commercial forensic parsers (Cellebrite PA, Magnet AXIOM, MSAB XRY)
  - External independent laboratory replication & blinded peer review.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
from typing import Any
import warnings

CANVAS_ROOT = Path(__file__).resolve().parents[1]
QUEST_ROOT = Path(r"C:\Dev\puma-research\puma-quest-android")
OPENVAL_ROOT = Path(r"C:\Users\jaker\.gemini\antigravity\worktrees\puma-farm\openval-final-form")
VERDICT_ROOT = Path(r"C:\Users\jaker\OneDrive\Documents\Genesis Killa")
SYNOD_ROOT = Path(r"C:\Users\jaker\OneDrive\Documents\SYNOD")
TENHEAD_ROOT = Path(r"C:\Dev\cognitive-arena\ten-head")
ATLAS_ROOT = Path(r"C:\Dev\openval-corkami")
HICKMAN_BIOME_INFOCUS = Path(
    r"C:\worm_research_data\ios17_hickman\targeted_ffs\filesystem1\private\var\mobile\Library\Biome\streams\restricted\App.InFocus\local"
)
OPENVAL_ANDROID_DATASET = Path(
    r"C:\Users\jaker\OneDrive\Desktop\df-tech-manager-os\09_tools_and_apps\lambton-dfaas\openval\datasets\OV-SYNTH-ANDROID-001"
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _create_shared_wal_messaging_fixture(work_dir: Path) -> dict[str, Any]:
    """Create a deterministic SQLite 3 WAL-mode messaging DB with uncheckpointed WAL rows."""
    exhibit_dir = work_dir / "shared_exhibit"
    exhibit_dir.mkdir(parents=True, exist_ok=True)
    db_path = exhibit_dir / "msgstore.db"

    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA wal_autocheckpoint=0;")
    conn.execute(
        """
        CREATE TABLE messages (
            msg_id INTEGER PRIMARY KEY,
            sender TEXT NOT NULL,
            recipient TEXT NOT NULL,
            body TEXT NOT NULL,
            sent_utc_ms INTEGER NOT NULL,
            state TEXT NOT NULL
        )
        """
    )
    base_rows = [
        (1, "persona_a@test.local", "persona_b@test.local", "Convergence baseline msg 1", 1798187890000, "committed"),
        (2, "persona_b@test.local", "persona_a@test.local", "Convergence baseline msg 2", 1798187894000, "committed"),
        (3, "persona_a@test.local", "persona_b@test.local", "Convergence baseline msg 3", 1798187898000, "committed"),
    ]
    conn.executemany("INSERT INTO messages VALUES (?, ?, ?, ?, ?, ?)", base_rows)
    conn.commit()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")

    # Insert 2 uncheckpointed rows into -wal without checkpointing to base DB.
    wal_rows = [
        (4, "persona_a@test.local", "persona_b@test.local", "Uncheckpointed WAL msg 4 (edit test)", 1798187904000, "wal_only"),
        (5, "persona_b@test.local", "persona_a@test.local", "Uncheckpointed WAL msg 5 (revoke tombstone)", 1798187909000, "wal_only"),
    ]
    conn.executemany("INSERT INTO messages VALUES (?, ?, ?, ?, ?, ?)", wal_rows)
    conn.commit()
    # Keep a second reader open while closing writer? Wait — closing last connection
    # in SQLite auto-checkpoints WAL! Keep reader handle open while snapshotting raw bytes
    # so -wal remains uncheckpointed in the frozen exhibit copy.
    reader = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    reader.execute("SELECT COUNT(*) FROM messages").fetchone()
    conn.close()

    frozen_dir = work_dir / "frozen_exhibit"
    frozen_dir.mkdir(parents=True, exist_ok=True)
    files_copied: dict[str, dict[str, Any]] = {}
    for suffix in ("", "-wal", "-shm"):
        src = Path(f"{db_path}{suffix}")
        if src.exists():
            dst = frozen_dir / src.name
            dst.write_bytes(src.read_bytes())
            files_copied[dst.name] = {
                "path": str(dst),
                "bytes": dst.stat().st_size,
                "sha256": _sha256_file(dst),
            }
    reader.close()

    # Verify immutable=1 hides WAL rows while temp-copy WAL-aware read sees all 5 rows!
    imm_conn = sqlite3.connect(f"file:{(frozen_dir / 'msgstore.db').as_posix()}?mode=ro&immutable=1", uri=True)
    imm_rows = imm_conn.execute("SELECT msg_id, sender, body, sent_utc_ms, state FROM messages ORDER BY msg_id").fetchall()
    imm_conn.close()

    ro_copy_dir = work_dir / "wal_reader_sandbox"
    ro_copy_dir.mkdir(parents=True, exist_ok=True)
    for name, info in files_copied.items():
        (ro_copy_dir / name).write_bytes(Path(info["path"]).read_bytes())
    wal_conn = sqlite3.connect(f"file:{(ro_copy_dir / 'msgstore.db').as_posix()}?mode=ro", uri=True)
    wal_conn.execute("PRAGMA query_only=ON;")
    all_rows = wal_conn.execute("SELECT msg_id, sender, body, sent_utc_ms, state FROM messages ORDER BY msg_id").fetchall()
    wal_conn.close()

    return {
        "frozen_dir": str(frozen_dir),
        "files": files_copied,
        "expected_total_rows": len(all_rows),
        "immutable_visible_rows": len(imm_rows),
        "wal_hidden_rows": len(all_rows) - len(imm_rows),
        "all_rows": [
            {"msg_id": r[0], "sender": r[1], "body": r[2], "sent_utc_ms": r[3], "state": r[4]}
            for r in all_rows
        ],
        "immutable_rows": [
            {"msg_id": r[0], "sender": r[1], "body": r[2], "sent_utc_ms": r[3], "state": r[4]}
            for r in imm_rows
        ],
    }


def _stage1_puma_canvas(fixture: dict[str, Any]) -> dict[str, Any]:
    if str(CANVAS_ROOT) not in sys.path:
        sys.path.insert(0, str(CANVAS_ROOT))
    from puma_canvas.ecosystem.blueprint_library import (
        compile_research_blueprint,
        export_research_blueprint_portable,
    )
    from puma_canvas.engine.authoring_advanced import rehearse_scenario
    from puma_canvas.interop.quest_v3 import build_hybrid_gt_manifest, negotiate_compatibility
    from puma_canvas.scientific_integrity import build_synod_experiment_definition

    compiled = compile_research_blueprint("bp-res-message-lifecycle", seed=1)
    portable_encoded = export_research_blueprint_portable("bp-res-message-lifecycle")
    rehearsal = rehearse_scenario(compiled, param_values={"seed": 1})
    negotiation = negotiate_compatibility(
        {
            "product": "puma-quest-companion-v4",
            "supported_schemas": {
                "hybrid-gt-v1": {"major": 1, "min_minor": 0, "max_minor": 1},
                "quest-bridge-v2": {"major": 2, "min_minor": 0, "max_minor": 0},
                "quest-candidate-action-v02": {"major": 0, "min_minor": 2, "max_minor": 2},
                "quest-replay-plan-v1": {"major": 1, "min_minor": 0, "max_minor": 0},
                "known-data-logger": {"major": 4, "min_minor": 0, "max_minor": 0},
                "puma-blueprint-v1": {"major": 1, "min_minor": 0, "max_minor": 0},
            },
        },
    )
    hybrid_gt = build_hybrid_gt_manifest(
        manifest_id="conv-ref-exp-001",
        device={"serial": "SYNTHETIC-OFFLINE-001", "platform": "android", "synthetic_only": True},
        clock={"measured_clock_offset_ms": 3622, "host_ntp_verified": False},
        events=[
            {
                "event_id": f"ev-{r['msg_id']}",
                "source": "canvas_compiled_blueprint",
                "action": "send_message",
                "timestamp_utc": datetime.fromtimestamp(r["sent_utc_ms"] / 1000.0, tz=timezone.utc).isoformat(),
                "forensic_verified": False,
                "payload": {"msg_id": r["msg_id"], "state": r["state"]},
            }
            for r in fixture["all_rows"]
        ],
    )
    synod_exp = build_synod_experiment_definition(
        compiled,
        research_question="Do uncheckpointed SQLite WAL rows survive across Canvas->Quest->OpenVAL->VERDICT->SYNOD handoffs?",
        hypothesis="Temp-copy WAL-aware extraction recovers all 5 rows while immutable=1 omits 2 WAL rows.",
        positive_controls=["WAL-aware read recovers rows 1..5"],
        negative_controls=["immutable=1 read omits uncheckpointed rows 4..5"],
    )
    ok = (
        isinstance(portable_encoded, str)
        and portable_encoded.startswith("PUMABP1:")
        and bool(rehearsal.get("ready_to_execute"))
        and rehearsal.get("physical_device_touched") is False
        and bool(negotiation.get("compatible"))
        and "hybrid-gt" in str(hybrid_gt.get("schema") or hybrid_gt.get("schema_version") or "").lower()
        and synod_exp.get("schema_version") == "1.0.0"
    )
    return {
        "stage": "1_puma_canvas",
        "passed": ok,
        "blueprint_id": "bp-res-message-lifecycle",
        "maturity_tier": compiled.get("maturity_state", "compiled"),
        "pumabp1_prefix": portable_encoded[:24],
        "pumabp1_sha256": hashlib.sha256(portable_encoded.encode("utf-8")).hexdigest(),
        "rehearsal_steps": int(rehearsal.get("step_count") or 0),
        "rehearsal_ready_to_execute": bool(rehearsal.get("ready_to_execute")),
        "quest_negotiation_compatible": negotiation.get("compatible"),
        "hybrid_gt_schema": hybrid_gt.get("schema") or hybrid_gt.get("schema_version"),
        "hybrid_gt_events": len(hybrid_gt.get("events") or []),
        "synod_experiment_schema_version": synod_exp.get("schema_version"),
    }


def _stage2_puma_quest() -> dict[str, Any]:
    desktop_dir = QUEST_ROOT / "desktop"
    if str(desktop_dir) not in sys.path:
        sys.path.insert(0, str(desktop_dir))
    import quest_desktop_bridge as qdb
    import synod_openval_interop as sqi

    # 1. Validate Quest v4 sample bundle directly against live read-only SYNOD Draft 2020-12 schemas.
    bundle = sqi.build_sample_synod_bundle()
    schema_errors: dict[str, list[str]] = {}
    epistemic_errors: dict[str, list[str]] = {}
    for name, doc in bundle.items():
        schema_file = sqi.SYNOD_SCHEMAS_DIR / f"{name}.schema.json"
        if schema_file.exists():
            schema_doc = sqi.load_json(schema_file)
            schema_errors[name] = sqi.validate_against_schema(doc, schema_doc)
        epistemic_errors[name] = sqi.check_epistemic_invariants(doc, name)

    # 2. Verify live ECDH P-256 + device_code_proof mutual authentication round-trip.
    pairing_code = "482913"
    cmd_id = "cmd-conv-001"
    nonce = "a1b2c3d4e5f60718"
    ts_ms = 1798187900000
    dev_priv, dev_pub_b64 = qdb.p256_generate_keypair()
    desk_priv, desk_pub_b64 = qdb.p256_generate_keypair()
    proof = qdb.compute_device_code_proof(pairing_code, dev_pub_b64, desk_pub_b64, cmd_id, nonce, ts_ms)
    proof_ok = qdb.verify_device_code_proof(pairing_code, dev_pub_b64, desk_pub_b64, cmd_id, nonce, ts_ms, proof)
    tampered_rejected = not qdb.verify_device_code_proof("000000", dev_pub_b64, desk_pub_b64, cmd_id, nonce, ts_ms, proof)
    shared_desk = qdb.p256_ecdh_shared_secret(desk_priv, dev_pub_b64)
    shared_dev = qdb.p256_ecdh_shared_secret(dev_priv, desk_pub_b64)
    ecdh_match = shared_desk == shared_dev and len(shared_desk) == 32

    # 3. Verify epistemic rejection on forbidden courtroom overclaim.
    overclaim_errs = sqi.check_epistemic_invariants(
        {"extensions": {"likelihood_ratio": 1000.0, "semantic_correctness_established": True}},
        "verification_receipt",
    )

    all_schema_clean = all(len(v) == 0 for v in schema_errors.values()) and len(schema_errors) >= 4
    all_epistemic_clean = all(len(v) == 0 for v in epistemic_errors.values())
    ok = all_schema_clean and all_epistemic_clean and proof_ok and tampered_rejected and ecdh_match and len(overclaim_errs) >= 1

    return {
        "stage": "2_puma_quest",
        "passed": ok,
        "synod_schemas_validated": sorted(schema_errors.keys()),
        "schema_validation_clean": all_schema_clean,
        "epistemic_invariants_clean": all_epistemic_clean,
        "ecdh_p256_shared_secret_match": ecdh_match,
        "device_code_proof_mutual_auth_ok": proof_ok,
        "device_code_proof_wrong_code_rejected": tampered_rejected,
        "courtroom_overclaim_rejected_count": len(overclaim_errs),
    }


def _stage3_openval(work_dir: Path, fixture: dict[str, Any]) -> dict[str, Any]:
    if str(OPENVAL_ROOT) not in sys.path:
        sys.path.insert(0, str(OPENVAL_ROOT))
    from farm.db import FarmDatabase
    from farm.dossier_export import (
        collect_bundle_data_from_db,
        export_case_uco_jsonld,
        validate_case_uco_graph,
        verify_evidence_bundle_zip,
        write_evidence_bundle_zip,
    )
    from farm import timezone_catalog as tc

    ov_dir = work_dir / "openval_isolated"
    ov_dir.mkdir(parents=True, exist_ok=True)
    db = FarmDatabase(ov_dir / "farm.sqlite3")
    db.setup()

    # 1. Verify SQLite immutability triggers exist and block direct ledger mutation.
    from farm.ledger_service import LedgerService

    ledger = LedgerService(db)
    entry = ledger.record_entry(
        summary="Convergence reference WhatsApp message send (+3622 ms offset, host_ntp_verified=false)",
        entry_kind="Action",
        truth_domain="intended",
        actor="convergence_runner",
        occurred_at_utc="2026-12-25T08:38:10+00:00",
        structured_fields={"measured_clock_offset_ms": 3622, "host_ntp_verified": False},
    )
    with db.transaction() as conn:
        trigger_count = conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='trigger'"
        ).fetchone()[0]
        mutation_blocked = False
        try:
            conn.execute("UPDATE ledger_entries SET summary='TAMPERED' WHERE id=?", (entry["id"],))
        except sqlite3.IntegrityError:
            mutation_blocked = True

    # 2. Verify Timezone Catalog honesty: valid IANA zoneinfo or explicit out-of-range fallback warning.
    tz_in = tc.format_timestamp_in_tz("2026-12-25T08:38:10Z", "Europe/London")
    with warnings.catch_warnings(record=True) as wrec:
        warnings.simplefilter("always")
        tz_out = tc.format_timestamp_in_tz("2045-06-01T12:00:00Z", "Europe/London")
    tz_2045_honest = (
        (tz_out.get("tz_data_source") == "zoneinfo" and bool(tz_out.get("valid")))
        or (bool(tz_out.get("out_of_range")) and len(wrec) >= 1)
    )

    # 3. Export CASE/UCO 1.3 JSON-LD + deterministic ZIP evidence bundle and verify independently.
    bundle_data = collect_bundle_data_from_db(db, scope="all", scope_detail="CONVERGENCE-REF-EXP-001")
    case_graph = export_case_uco_jsonld(**{k: v for k, v in bundle_data.items() if k in {
        "scope", "scope_detail", "tz_name", "exported_at", "openval_version", "devices", "device_generations",
        "executions", "execution_manifests", "journal_entries", "ledger_relationships", "device_participations",
        "clock_discrepancies", "dex_assets", "evidence_sources", "verify_assessments", "regress_comparisons",
        "notebook_studies", "run_asset_links", "canvas_journal_links", "dataset_id",
    }})
    case_validation = validate_case_uco_graph(case_graph)
    zip_path = ov_dir / "convergence_evidence_bundle.zip"
    write_evidence_bundle_zip(zip_path, bundle_data)
    zip_verify = verify_evidence_bundle_zip(zip_path)

    ok = (
        trigger_count >= 30
        and mutation_blocked
        and bool(tz_in.get("valid"))
        and tz_2045_honest
        and bool(case_validation.get("valid"))
        and bool(zip_verify.get("valid"))
    )
    return {
        "stage": "3_openval",
        "passed": ok,
        "sqlite_immutability_triggers": trigger_count,
        "direct_sql_tamper_blocked": mutation_blocked,
        "timezone_in_range_tz": tz_in.get("timezone"),
        "timezone_2045_source": tz_out.get("tz_data_source"),
        "timezone_2045_honest": tz_2045_honest,
        "case_uco_valid": bool(case_validation.get("valid")),
        "case_uco_node_count": len(case_graph.get("@graph") or []),
        "evidence_bundle_zip_valid": bool(zip_verify.get("valid")),
        "evidence_bundle_zip_sha256": _sha256_file(zip_path),
    }


def _stage4_verdict(work_dir: Path, fixture: dict[str, Any]) -> dict[str, Any]:
    v_src = VERDICT_ROOT / "src"
    try:
        if str(v_src) not in sys.path:
            sys.path.insert(0, str(v_src))
        from verdict.forensics.biome_segb import parse_biome_segb
        from verdict.assurance.openval_real import evaluate_openval_dataset, hash_directory_files
    except ModuleNotFoundError:
        # When executed from PUMA Canvas's Python 3.12 .venv (which does not install VERDICT's
        # pydantic dependency), delegate Stage 4 cleanly to VERDICT's Python 3.13 interpreter.
        py313 = Path(r"C:\Python313\python.exe")
        if py313.is_file() and Path(sys.executable).resolve() != py313.resolve():
            helper_code = (
                "import json, pathlib, sys; "
                f"sys.path.insert(0, {str(CANVAS_ROOT)!r}); "
                "from convergence.run_reference_experiment import _stage4_verdict; "
                "fixture = json.loads(sys.argv[2]); "
                "print(json.dumps(_stage4_verdict(pathlib.Path(sys.argv[1]), fixture)))"
            )
            proc = subprocess.run(
                [str(py313), "-B", "-c", helper_code, str(work_dir), json.dumps(fixture)],
                capture_output=True,
                text=True,
                check=True,
            )
            return json.loads(proc.stdout)
        raise

    # 1. Verify read-only SHA-256 preservation on our shared SQLite WAL exhibit.
    frozen_dir = Path(fixture["frozen_dir"])
    pre_exhibit = hash_directory_files(frozen_dir)

    # 2. Decode real Hickman iOS 17 Biome SEGB stream strictly read-only (if present).
    biome_summary: dict[str, Any] = {"present": False}
    if HICKMAN_BIOME_INFOCUS.is_dir():
        seg_files = sorted(p for p in HICKMAN_BIOME_INFOCUS.iterdir() if p.is_file())
        if seg_files:
            seg_path = seg_files[0]
            pre_sha = _sha256_file(seg_path)
            parsed = parse_biome_segb(seg_path)
            post_sha = _sha256_file(seg_path)
            written_count = int(parsed.get("written_count") or 0)
            written_crc_valid = int(parsed.get("written_crc_valid_count") or 0)
            biome_summary = {
                "present": True,
                "file_name": seg_path.name,
                "segb_version": parsed.get("format_version"),
                "total_records": int(parsed.get("record_count") or 0),
                "written_records": written_count,
                "deleted_records": int(parsed.get("deleted_count") or 0),
                "written_crc_valid": written_crc_valid,
                "unique_bundle_ids": len(parsed.get("unique_bundle_id_candidates") or []),
                "source_preserved": pre_sha == post_sha,
                "sha256": pre_sha,
            }

    # 3. Evaluate real on-disk OpenVAL OV-SYNTH-ANDROID-001 dataset (if present).
    openval_eval_summary: dict[str, Any] = {"present": False}
    if OPENVAL_ANDROID_DATASET.is_dir():
        ev_work = work_dir / "verdict_openval_eval"
        ev_work.mkdir(parents=True, exist_ok=True)
        ev = evaluate_openval_dataset(OPENVAL_ANDROID_DATASET, work_dir=ev_work)
        gt_items = ev.get("ground_truth_items") or []
        matched = ev.get("matched_items") or []
        missed = ev.get("missed_items") or []
        unsupported = ev.get("unsupported_items") or []
        denom = len(matched) + len(missed)
        recall = round(len(matched) / denom, 4) if denom > 0 else None
        openval_eval_summary = {
            "present": True,
            "dataset_id": ev.get("dataset_id"),
            "source_preserved": bool(ev.get("source_preserved")),
            "manifest_hashes_all_match": bool(ev.get("manifest_hashes_all_match")),
            "matched_count": len(matched),
            "missed_count": len(missed),
            "expected_count": len(gt_items),
            "recall_on_supported": recall,
            "unsupported_count": len(unsupported),
        }

    post_exhibit = hash_directory_files(frozen_dir)
    exhibit_preserved = pre_exhibit == post_exhibit
    ok = (
        exhibit_preserved
        and (not biome_summary["present"] or (biome_summary["source_preserved"] and biome_summary["written_records"] > 0 and biome_summary["written_crc_valid"] == biome_summary["written_records"]))
        and (not openval_eval_summary["present"] or (openval_eval_summary["source_preserved"] and (openval_eval_summary["matched_count"] or 0) >= 1))
    )
    return {
        "stage": "4_verdict_genesis_killa",
        "passed": ok,
        "shared_exhibit_source_preserved": exhibit_preserved,
        "hickman_ios17_biome_segb": biome_summary,
        "openval_real_dataset_eval": openval_eval_summary,
    }


def _stage5_synod(work_dir: Path, fixture: dict[str, Any]) -> dict[str, Any]:
    if str(SYNOD_ROOT) not in sys.path:
        sys.path.insert(0, str(SYNOD_ROOT))
    from synod_kernel.coverage import CoverageAuditor, ExaminationPolicy
    from synod_kernel.reconcile import CanonicalRecord, RecordIdentity, SourceIdentity, reconcile
    from synod_kernel.ach import (
        ACHCase,
        AssessmentCategory,
        EvidenceAssessment,
        Hypothesis,
        Observation,
        evaluate_case,
    )
    from synod_kernel.exam_graph import ExaminationGraph
    from synod_kernel.hash_verify import synod_hash_verify as shv

    frozen_dir = Path(fixture["frozen_dir"])
    # 1. Byte-exact Coverage Audit (0 double-counted bytes).
    auditor = CoverageAuditor(default_policy=ExaminationPolicy.STRUCTURAL_INSPECTION)
    cov_report, span_tree = auditor.audit_directory(frozen_dir)
    proof = span_tree.verify()
    double_counted = proof.double_counted_bytes

    # 2. Non-Authoritative Reconciliation: Expected Ground Truth (5 rows) vs immutable=1 Parser (3 rows).
    src_gt = SourceIdentity(source_id="canvas_gt", tool_name="PUMA-Canvas", tool_version="0.8.0-beta.7", role="ground_truth", supports_wal=True)
    src_imm = SourceIdentity(source_id="sqlite_immutable_reader", tool_name="SQLite-Immutable-Probe", tool_version="3.x", role="candidate_parser", supports_wal=False)
    gt_recs = [
        CanonicalRecord(
            source_id="canvas_gt",
            identity=RecordIdentity(namespace="msgstore", entity_type="message", primary_key=str(r["msg_id"])),
            fields={"sender": r["sender"], "body": r["body"], "sent_utc_ms": r["sent_utc_ms"], "state": r["state"]},
            wal_origin=(r["state"] == "wal_only"),
        )
        for r in fixture["all_rows"]
    ]
    imm_recs = [
        CanonicalRecord(
            source_id="sqlite_immutable_reader",
            identity=RecordIdentity(namespace="msgstore", entity_type="message", primary_key=str(r["msg_id"])),
            fields={"sender": r["sender"], "body": r["body"], "sent_utc_ms": r["sent_utc_ms"], "state": r["state"]},
            wal_origin=False,
        )
        for r in fixture["immutable_rows"]
    ]
    rec_res = reconcile(gt_recs, imm_recs, src_gt, src_imm)
    rec_dict = rec_res if isinstance(rec_res, dict) else (rec_res.to_dict() if hasattr(rec_res, "to_dict") else {})
    diff_rows = rec_dict.get("differences") or rec_dict.get("discrepancies") or rec_dict.get("records") or []
    omissions_detected = sum(
        1 for d in diff_rows
        if "OMISSION" in str(d.get("difference_class") or d.get("classification") or d.get("class") or "").upper()
    )

    # 3. Qualitative Dependence-Aware ACH (zero numeric LR, zero guilt claims).
    hyps = (
        Hypothesis("H1", "Uncheckpointed WAL frames preserved messages 4-5", "PRIMARY", "WAL-aware extraction recovers rows 4-5.", True, "Direct contradiction in raw WAL bytes."),
        Hypothesis("H2", "Messages 4-5 were never written to SQLite", "ALT", "Only base pages contain valid records.", False, "WAL frames prove messages 4-5 exist."),
    )
    obs = (
        Observation("O1", "msgstore.db-wal", "msgstore.db-wal", fixture["files"]["msgstore.db-wal"]["sha256"], "wal:frame:1", "SQLITE_WAL", "wal_reader", "Row 4 present in uncheckpointed WAL"),
        Observation("O2", "msgstore.db-wal", "msgstore.db-wal", fixture["files"]["msgstore.db-wal"]["sha256"], "wal:frame:2", "SQLITE_WAL", "wal_reader", "Row 5 present in uncheckpointed WAL"),
    )
    asms = (
        EvidenceAssessment("A1", "O1", "H2", AssessmentCategory.HARD_CONTRADICTION, "Uncheckpointed WAL frame directly contradicts H2."),
        EvidenceAssessment("A2", "O2", "H1", AssessmentCategory.SUPPORTING, "WAL frame consistent with H1."),
    )
    ach_res = evaluate_case(ACHCase("CONV-ACH-01", "SQLite WAL Visibility", hyps, obs, asms))

    # 4. ExaminationGraph manifest + standalone synod-hash-verify receipt.
    synod_out = work_dir / "synod_manifest"
    synod_out.mkdir(parents=True, exist_ok=True)
    ex_sub = synod_out / "exhibit"
    ex_sub.mkdir(parents=True, exist_ok=True)
    eg = ExaminationGraph(case_id="CONVERGENCE-REF-EXP-001", run_id="run-conv-001")
    for idx, (name, info) in enumerate(sorted(fixture["files"].items()), start=1):
        dst = ex_sub / name
        dst.write_bytes(Path(info["path"]).read_bytes())
        sid = f"src-{idx}"
        eg.register_source(sid, dst, logical_name=f"exhibit/{name}")
        eg.sources[sid]["path"] = f"exhibit/{name}"
    manifest_path = synod_out / "examination_manifest.json"
    eg.write_manifest(manifest_path)
    verify_res = shv.verify_manifest(manifest_path, base_dir=synod_out)
    semantic_status = (verify_res.get("distinction_matrix") or {}).get("semantic_correctness")

    ok = (
        double_counted == 0
        and rec_dict.get("authoritative_source") is None
        and omissions_detected >= 2
        and bool(verify_res.get("verified"))
        and semantic_status == "NOT_ESTABLISHED_BY_HASH"
    )
    return {
        "stage": "5_synod",
        "passed": ok,
        "double_counted_bytes": double_counted,
        "authoritative_source": rec_dict.get("authoritative_source"),
        "wal_omissions_detected": omissions_detected,
        "ach_verdict": ach_res.verdict.value,
        "hash_verify_passed": bool(verify_res.get("verified")),
        "semantic_correctness_status": semantic_status,
        "manifest_sha256": _sha256_file(manifest_path),
    }


def _stage6_ten_heads(work_dir: Path, fixture: dict[str, Any]) -> dict[str, Any]:
    if str(TENHEAD_ROOT) not in sys.path:
        sys.path.insert(0, str(TENHEAD_ROOT))
    from ten_head_core.controller import TenHeadController

    total_bytes = sum(info["bytes"] for info in fixture["files"].values())
    ctrl = TenHeadController(work_dir / "tenhead_conv.sqlite")
    # 1. Verify exact byte-sum arithmetic check passes.
    bytes_expr = " + ".join(str(info["bytes"]) for info in fixture["files"].values())
    r_bytes_ok = ctrl.run(
        "conv-bytes-ok",
        f"What is {bytes_expr}?",
        {"Exact": 0.9, "Approx": 0.4},
        f"Exact exhibit size is {total_bytes} bytes.",
        stimuli={},
        auto_sense_problem=False,
    )
    # 2. Verify contradictory byte-sum is rejected by Ring-0.
    r_bytes_bad = ctrl.run(
        "conv-bytes-bad",
        f"What is {bytes_expr}?",
        {"Exact": 0.9, "Approx": 0.4},
        f"Exact exhibit size is {total_bytes + 4096} bytes (note {total_bytes}).",
        stimuli={},
        auto_sense_problem=False,
    )
    # 3. Verify signed clock-offset arithmetic (`-14802 + 3622 = -11180`).
    r_clock_ok = ctrl.run(
        "conv-clock-ok",
        "What is -14802 + 3622?",
        {"Verbatim": 0.9, "Rewritten": 0.2},
        "-11180",
        stimuli={},
        auto_sense_problem=False,
    )
    # 4. Verify undefined division (`1/0`) is rejected (DEF-CONV-TH-01).
    r_div0 = ctrl.run(
        "conv-div0",
        "What is 5/5 and 1/0?",
        {"A": 0.9, "B": 0.4},
        "1",
        stimuli={},
        auto_sense_problem=False,
    )
    ok = (
        bool(r_bytes_ok.get("artifact_accepted"))
        and not bool(r_bytes_bad.get("artifact_accepted"))
        and bool(r_clock_ok.get("artifact_accepted"))
        and not bool(r_div0.get("artifact_accepted"))
    )
    return {
        "stage": "6_ten_heads_ring0",
        "passed": ok,
        "exhibit_total_bytes_verified": total_bytes,
        "valid_byte_sum_accepted": bool(r_bytes_ok.get("artifact_accepted")),
        "contradictory_byte_sum_rejected": not bool(r_bytes_bad.get("artifact_accepted")),
        "signed_clock_offset_accepted": bool(r_clock_ok.get("artifact_accepted")),
        "undefined_div0_rejected": not bool(r_div0.get("artifact_accepted")),
        "live_llm_calls": 0,
    }


def _stage7_technical_atlas() -> dict[str, Any]:
    required_html = [
        ATLAS_ROOT / "dist" / "dex" / "ios-biome-segb" / "index.html",
        ATLAS_ROOT / "dist" / "dex" / "sqlite-wal-forensics" / "index.html",
        ATLAS_ROOT / "dist" / "writeups" / "exp-003-portfolio-convergence-reference" / "index.html",
    ]
    present = {str(p.relative_to(ATLAS_ROOT)): p.is_file() for p in required_html}
    hygiene = subprocess.run(
        [sys.executable, str(ATLAS_ROOT / "scripts" / "check_public_hygiene.py")],
        cwd=str(ATLAS_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    ok = all(present.values()) and hygiene.returncode == 0
    return {
        "stage": "7_technical_atlas",
        "passed": ok,
        "built_pages_present": present,
        "hygiene_exit_code": hygiene.returncode,
        "hygiene_stdout": hygiene.stdout.strip(),
    }


def run_reference_experiment(output_json: Path | None = None) -> dict[str, Any]:
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="convergence_ref_exp_") as tmp:
        work_dir = Path(tmp)
        fixture = _create_shared_wal_messaging_fixture(work_dir)
        stages = [
            _stage1_puma_canvas(fixture),
            _stage2_puma_quest(),
            _stage3_openval(work_dir, fixture),
            _stage4_verdict(work_dir, fixture),
            _stage5_synod(work_dir, fixture),
            _stage6_ten_heads(work_dir, fixture),
            _stage7_technical_atlas(),
        ]
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    all_offline_passed = all(s["passed"] for s in stages)
    receipt = {
        "experiment_id": "CONVERGENCE-REF-EXP-001",
        "executed_at_utc": datetime.now(timezone.utc).isoformat(),
        "elapsed_ms": elapsed_ms,
        "offline_stages_passed": sum(1 for s in stages if s["passed"]),
        "offline_stages_total": len(stages),
        "all_offline_stages_passed": all_offline_passed,
        "physical_acceptance_claimed": False,
        "commercial_parser_verified": False,
        "shared_exhibit_summary": {
            "expected_total_rows": fixture["expected_total_rows"],
            "immutable_visible_rows": fixture["immutable_visible_rows"],
            "wal_hidden_rows": fixture["wal_hidden_rows"],
            "files": {k: {"bytes": v["bytes"], "sha256": v["sha256"]} for k, v in fixture["files"].items()},
        },
        "stages": stages,
        "human_gated_stages": [
            {
                "stage": "H1_physical_moto_g32_acceptance",
                "status": "NOT_EXECUTED_HUMAN_GATE",
                "reason": "Christmas hardware freeze — zero physical handset mutations allowed; execute docs/convergence/PHYSICAL_ACCEPTANCE_PROTOCOL.md when authorized.",
            },
            {
                "stage": "H2_commercial_forensic_parsers",
                "status": "NOT_EXECUTED_HUMAN_GATE",
                "reason": "Requires licensed Cellebrite PA / Magnet AXIOM / MSAB XRY outputs from an authorized practitioner (all local commercial fixtures are vendor_verified=false).",
            },
            {
                "stage": "H3_external_independent_replication",
                "status": "NOT_EXECUTED_HUMAN_GATE",
                "reason": "Requires third-party laboratory replication and blinded peer review.",
            },
        ],
    }
    if output_json is not None:
        output_json.parent.mkdir(parents=True, exist_ok=True)
        output_json.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Operation Convergence Reference Experiment (CONVERGENCE-REF-EXP-001)")
    parser.add_argument("--output-json", default="", help="Optional path to write JSON receipt")
    args = parser.parse_args()
    out = Path(args.output_json) if args.output_json else None
    receipt = run_reference_experiment(out)
    print(json.dumps({
        "experiment_id": receipt["experiment_id"],
        "offline_stages_passed": receipt["offline_stages_passed"],
        "offline_stages_total": receipt["offline_stages_total"],
        "all_offline_stages_passed": receipt["all_offline_stages_passed"],
        "elapsed_ms": receipt["elapsed_ms"],
        "stage_results": {s["stage"]: s["passed"] for s in receipt["stages"]},
    }, indent=2))
    return 0 if receipt["all_offline_stages_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
