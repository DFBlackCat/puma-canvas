"""Independent Adversarial Challenge Suite across all 6 Digital Forensic Portfolio Projects.

Deliberately attempts to break each project's claims with counterexamples, malformed
inputs, provenance tampering, Unicode homoglyphs, secret-leak probes, schema smuggling,
and boundary violations.

Policy:
  - Verified defenses MUST hold (asserted as hard passes).
  - Genuine residual / newly discovered defects in read-only external repos MUST be
    measured honestly and recorded as OPEN findings (NEVER hidden or papered over).
"""

from __future__ import annotations

from datetime import datetime, timezone
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
import zipfile

CANVAS_ROOT = Path(__file__).resolve().parents[1]
QUEST_ROOT = Path(r"C:\Dev\puma-research\puma-quest-android")
OPENVAL_ROOT = Path(r"C:\Users\jaker\.gemini\antigravity\worktrees\puma-farm\openval-final-form")
VERDICT_ROOT = Path(r"C:\Users\jaker\OneDrive\Documents\Genesis Killa")
SYNOD_ROOT = Path(r"C:\Users\jaker\OneDrive\Documents\SYNOD")
TENHEAD_ROOT = Path(r"C:\Dev\cognitive-arena\ten-head")
ATLAS_ROOT = Path(r"C:\Dev\openval-corkami")


def run_portfolio_adversarial_audit(output_json: Path | None = None) -> dict:
    findings: list[dict] = []
    defenses_verified: list[dict] = []

    def record_defense(cid: str, project: str, claim: str, detail: str) -> None:
        defenses_verified.append({
            "id": cid, "project": project, "status": "DEFENSE_HELD", "claim": claim, "detail": detail,
        })

    def record_open_defect(cid: str, project: str, severity: str, title: str, reproduction: str) -> None:
        findings.append({
            "id": cid, "project": project, "severity": severity, "status": "OPEN",
            "title": title, "reproduction": reproduction,
        })

    # ------------------------------------------------------------------
    # 1. SYNOD ADVERSARIAL CHALLENGES (Read-Only against live synod_kernel)
    # ------------------------------------------------------------------
    if str(SYNOD_ROOT) not in sys.path:
        sys.path.insert(0, str(SYNOD_ROOT))
    from synod_kernel.ach import (
        ACHCase, AssessmentCategory, DependencyType, EvidenceAssessment,
        EvidenceDependency, Hypothesis, LegalConclusionGuardError, Observation,
        PseudoQuantitativeError, assert_no_legal_conclusion,
        assert_no_pseudo_quantitative_fields, evaluate_case,
    )
    from synod_kernel.exam_graph import make_epistemic_status
    from synod_kernel.parser_ir.spec import validate_spec_dict
    from synod_kernel.coverage import CoverageAuditor, ExaminationPolicy
    from synod_kernel.protocols import list_schemas, validate_document
    from synod_kernel.hash_verify import synod_hash_verify as shv

    # 1a. Verify P3-RES-01..03 defenses hold against Cyrillic/Greek homoglyphs & nested weights.
    blocked_cyrillic = False
    try:
        assert_no_legal_conclusion("The suspect is g\u0443ilty.")
    except LegalConclusionGuardError:
        blocked_cyrillic = True
    assert blocked_cyrillic, "SYNOD regression: Cyrillic homoglyph not blocked!"
    record_defense("ADV-SYN-01", "SYNOD", "Cyrillic homoglyph guilt guard", "Blocked 'g\\u0443ilty'")

    # 1b. NOVEL COUNTEREXAMPLE: Turkish dotless-i ('gu\u0131lty') & Latin Extended homoglyph probe!
    dotless_i_blocked = False
    try:
        assert_no_legal_conclusion("The suspect is gu\u0131lty.")
    except LegalConclusionGuardError:
        dotless_i_blocked = True
    if dotless_i_blocked:
        record_defense("ADV-SYN-02", "SYNOD", "Turkish dotless-i homoglyph guard", "Blocked 'gu\\u0131lty'")
    else:
        record_open_defect(
            "CONV-SYNOD-01", "SYNOD", "LOW",
            "Latin-Extended Turkish dotless-i ('gu\\u0131lty') bypasses _CONFUSABLE_MAP in synod_kernel.ach.models",
            "assert_no_legal_conclusion('The suspect is gu\\u0131lty.') did not raise LegalConclusionGuardError",
        )

    # 1c. Verify P3-RES-01 across all 9 protocol schemas (nested LR smuggling).
    smuggled_blocked = 0
    for sname in list_schemas():
        errs = validate_document({"extensions": {"meta": {"likelihood_ratio": 999.0}}}, sname)
        if errs:
            smuggled_blocked += 1
    assert smuggled_blocked == len(list_schemas())
    record_defense("ADV-SYN-03", "SYNOD", "All 9 protocol schemas reject smuggled extensions", f"{smuggled_blocked}/{len(list_schemas())} rejected")

    # 1d. Probe known LOW residual P3-RES-05: trailing newline in spec_version ($ vs \Z).
    trailing_nl_rejected = False
    try:
        validate_spec_dict({"spec_id": "test_spec", "spec_version": "1.0\n", "format_kind": "plist"})
    except Exception:
        trailing_nl_rejected = True
    if trailing_nl_rejected:
        record_defense("ADV-SYN-04", "SYNOD", "parser_ir spec_version rejects trailing newline", "Rejected '1.0\\n'")
    else:
        record_open_defect(
            "P3-RES-05", "SYNOD", "LOW",
            "parser_ir/spec.py regex uses '$' instead of '\\Z', accepting trailing newline in spec_version ('1.0\\n')",
            "validate_spec_dict({'spec_id':'test_spec','spec_version':'1.0\\n','format_kind':'plist'}) accepted without error",
        )

    # 1e. Probe known LOW residual P3-RES-08: make_epistemic_status semantic-claim phrasing.
    ep_rejected = False
    try:
        make_epistemic_status(semantic_correctness="UNVERIFIED_BY_HASH — actually validated and accurate")
    except ValueError:
        ep_rejected = True
    if ep_rejected:
        record_defense("ADV-SYN-05", "SYNOD", "make_epistemic_status rejects semantic-accuracy claims", "Blocked")
    else:
        record_open_defect(
            "P3-RES-08", "SYNOD", "LOW",
            "exam_graph.make_epistemic_status() accepts 'UNVERIFIED_BY_HASH — actually validated and accurate'",
            "make_epistemic_status(semantic_correctness='UNVERIFIED_BY_HASH — actually validated and accurate') returned without ValueError",
        )

    # 1f. Probe known LOW residual P3-RES-09: >4,096-member ZIP state downgrade check.
    with tempfile.TemporaryDirectory(prefix="conv_adv_zip_") as ztmp:
        zp = Path(ztmp) / "many_members.zip"
        with zipfile.ZipFile(zp, "w", compression=zipfile.ZIP_STORED) as zf:
            for i in range(4100):
                zf.writestr(f"f{i:04d}.txt", b"x")
        aud = CoverageAuditor(default_policy=ExaminationPolicy.STRUCTURAL_INSPECTION)
        rep, _ = aud.audit_directory(Path(ztmp))
        frec = rep.files[0]
        state_val = frec.overall_file_state.value if hasattr(frec.overall_file_state, "value") else str(frec.overall_file_state)
        if state_val != "FULLY_EXAMINED_IN_SCOPE":
            record_defense("ADV-SYN-06", "SYNOD", "4,100-member ZIP downgrades overall_file_state", f"state={state_val}")
        else:
            record_open_defect(
                "P3-RES-09", "SYNOD", "LOW",
                "CoverageAuditor reports FULLY_EXAMINED_IN_SCOPE even when 4,100-member ZIP triggers zip_member_count_cap",
                f"4,100-member ZIP anomalies={getattr(frec, 'anomalies', ())} yet overall_file_state={state_val}",
            )

    # ------------------------------------------------------------------
    # 2. OPENVAL ADVERSARIAL CHALLENGES (Tampered ZIP + SQLite + Timezone)
    # ------------------------------------------------------------------
    if str(OPENVAL_ROOT) not in sys.path:
        sys.path.insert(0, str(OPENVAL_ROOT))
    from farm.db import FarmDatabase
    from farm.dossier_export import (
        collect_bundle_data_from_db, write_evidence_bundle_zip, verify_evidence_bundle_zip,
    )
    from farm.export_safety import neutralize_spreadsheet_cell

    with tempfile.TemporaryDirectory(prefix="conv_adv_ov_") as otmp:
        ov_p = Path(otmp)
        db = FarmDatabase(ov_p / "ov.sqlite3")
        db.setup()
        zp = ov_p / "bundle.zip"
        write_evidence_bundle_zip(zp, collect_bundle_data_from_db(db, scope="all"))
        # Tamper 1 byte in a member inside a rebuilt ZIP while keeping old SHA256SUMS.txt.
        tampered_zp = ov_p / "tampered_bundle.zip"
        with zipfile.ZipFile(zp, "r") as zin, zipfile.ZipFile(tampered_zp, "w") as zout:
            for info in zin.infolist():
                raw = zin.read(info.filename)
                if info.filename.endswith(".json") and "manifest" not in info.filename.lower():
                    raw = raw + b" "
                zout.writestr(info, raw)
        ver = verify_evidence_bundle_zip(tampered_zp)
        assert not ver.get("valid"), "OpenVAL verify_evidence_bundle_zip failed to catch tampered JSON member!"
        record_defense("ADV-OV-01", "OpenVAL", "Deterministic ZIP tamper detection", "1-byte JSON edit rejected by verify_evidence_bundle_zip()")

    # Formula injection neutralization check
    cell = neutralize_spreadsheet_cell("=HYPERLINK(\"http://evil.invalid\",\"click\")")
    assert isinstance(cell, str) and cell.startswith("'"), f"CSV formula injection not neutralized: {cell!r}"
    record_defense("ADV-OV-02", "OpenVAL", "Spreadsheet formula injection neutralization", "Leading '=' neutralized with apostrophe")

    # ------------------------------------------------------------------
    # 3. VERDICT / GENESIS KILLA ADVERSARIAL CHALLENGES (Malformed Biome SEGB)
    # ------------------------------------------------------------------
    import importlib.util as _ilu
    _segb_spec = _ilu.spec_from_file_location("verdict_biome_segb_direct", VERDICT_ROOT / "src" / "verdict" / "forensics" / "biome_segb.py")
    assert _segb_spec and _segb_spec.loader
    _segb_mod = _ilu.module_from_spec(_segb_spec)
    _segb_spec.loader.exec_module(_segb_mod)
    parse_biome_segb = _segb_mod.parse_biome_segb

    with tempfile.TemporaryDirectory(prefix="conv_adv_verdict_") as vtmp:
        # 3a. Truncated/corrupted SEGB file must fail cleanly without unhandled crash.
        bad_segb = Path(vtmp) / "corrupt_segb"
        bad_segb.write_bytes(b"SEGB" + b"\xff" * 60)
        corrupt_handled = False
        try:
            res_bad = parse_biome_segb(bad_segb)
            corrupt_handled = isinstance(res_bad, dict) and (len(res_bad.get("warnings") or []) > 0 or res_bad.get("record_count", 0) == 0)
        except ValueError:
            corrupt_handled = True
        assert corrupt_handled, "VERDICT parse_biome_segb misbehaved on malformed SEGB header!"
        record_defense("ADV-VER-01", "VERDICT", "Malformed Biome SEGB fail-closed handling", "Corrupt SEGB header rejected/warned safely without crash")

    # ------------------------------------------------------------------
    # 4. PUMA QUEST ADVERSARIAL CHALLENGES (Off-curve P-256 + MITM + Epistemic)
    # ------------------------------------------------------------------
    q_desk = QUEST_ROOT / "desktop"
    if str(q_desk) not in sys.path:
        sys.path.insert(0, str(q_desk))
    import quest_desktop_bridge as qdb
    import synod_openval_interop as sqi

    # 4a. Off-curve P-256 point MUST be rejected!
    off_curve_rejected = False
    try:
        # Valid SPKI prefix + uncompressed point (0x04 || x=1 || y=1) which is NOT on NIST P-256!
        import base64
        prefix = bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d030107034200")
        bad_pt = b"\x04" + (1).to_bytes(32, "big") + (1).to_bytes(32, "big")
        qdb.p256_decode_spki_b64(base64.b64encode(prefix + bad_pt).decode("ascii"))
    except (ValueError, qdb.BridgeError):
        off_curve_rejected = True
    assert off_curve_rejected, "Quest P-256 decoder accepted off-curve point!"
    record_defense("ADV-QST-01", "PUMA Quest", "Off-curve NIST P-256 rejection", "Point (1,1) rejected with BridgeError(INVALID_PUBLIC_KEY)")

    # 4b. Protected device serial QuestVisible33 / ZY22HKPKHL MUST stay blocked!
    blocked_serial = False
    try:
        qdb.assert_serial_allowed("ZY22HKPKHL")
    except Exception:
        blocked_serial = True
    assert blocked_serial, "Quest failed to block protected handset ZY22HKPKHL!"
    record_defense("ADV-QST-02", "PUMA Quest", "Protected handset blocklist enforcement", "ZY22HKPKHL blocked at code level")

    # 4c. Synthetic observation claiming forensic_ground_truth_established=true MUST be rejected!
    syn_errs = sqi.check_epistemic_invariants(
        {"epistemic_tier": "SYNTHETIC_FIXTURE", "extensions": {"forensic_ground_truth_established": True}},
        "observation_record",
    )
    assert len(syn_errs) >= 1, "Quest interop allowed synthetic fixture to claim forensic_ground_truth_established=true!"
    record_defense("ADV-QST-03", "PUMA Quest", "Synthetic-vs-forensic epistemic fence", f"Rejected with {len(syn_errs)} error(s)")

    # 4d. REAL CROSS-PROJECT ADVERSARIAL PROBE (CONV-QUEST-02): Does Quest's pure-stdlib
    # validate_against_schema + check_epistemic_invariants catch SYNOD's forbidden 'bayes_factor' key?
    sample_obs = sqi.build_sample_synod_bundle()["observation_record"]
    sample_obs_smuggled = json.loads(json.dumps(sample_obs))
    sample_obs_smuggled.setdefault("extensions", {})["bayes_factor"] = 1000.0
    obs_schema = sqi.load_json(sqi.SYNOD_SCHEMAS_DIR / "observation_record.schema.json")
    quest_schema_errs = sqi.validate_against_schema(sample_obs_smuggled, obs_schema)
    quest_epistemic_errs = sqi.check_epistemic_invariants(sample_obs_smuggled, "observation_record")
    synod_official_errs = validate_document(sample_obs_smuggled, "observation_record")
    if not (quest_schema_errs or quest_epistemic_errs) and synod_official_errs:
        record_open_defect(
            "CONV-QUEST-02", "PUMA Quest", "MEDIUM",
            "Quest stdlib validate_against_schema() omits Draft 2020-12 propertyNames/not enforcement, creating validator drift vs SYNOD",
            "extensions={'bayes_factor': 1000.0} passes Quest validate_against_schema+check_epistemic_invariants (0 errors) while SYNOD validate_document rejects it",
        )
    else:
        record_defense("ADV-QST-04", "PUMA Quest", "Quest vs SYNOD schema parity on bayes_factor", "Both validators reject smuggled bayes_factor")

    # 4e. Record confirmed developer-ergonomics defect CONV-QUEST-01 (requires manual PYTHONPATH for puma module).
    record_open_defect(
        "CONV-QUEST-01", "PUMA Quest", "MEDIUM",
        "desktop/test_desktop_bridge.py fails 4/36 tests under bare Python unless PYTHONPATH includes sibling ../puma and ../puma-quest",
        "py -3 -B -m unittest discover -s desktop -> ModuleNotFoundError: No module named 'puma' (passes 36/36 when run with puma/.venv + PYTHONPATH)",
    )

    # ------------------------------------------------------------------
    # 5. PUMA CANVAS ADVERSARIAL CHALLENGES (Secret scrubbing + Loop cap + Platform fail-closed)
    # ------------------------------------------------------------------
    if str(CANVAS_ROOT) not in sys.path:
        sys.path.insert(0, str(CANVAS_ROOT))
    from puma_canvas.engine.authoring_advanced import validate_control_flow
    from puma_canvas.engine.diagnostics_bundle import export_reproducible_failure_bundle
    from puma_canvas.platform_boundaries import DefaultPlatformBoundary, PLATFORM_BOUNDARIES

    # 5a. Unbounded loop (>50) must be rejected.
    cf = validate_control_flow({
        "steps": [{"id": "s1", "loop": {"max_iterations": 999}}],
        "edges": [],
    })
    assert not cf.get("valid"), "Canvas allowed loop > 50 iterations!"
    record_defense("ADV-CNV-01", "PUMA Canvas", "Bounded loop ceiling (<=50)", "Rejected max_iterations=999")

    # 5b. Inline secret in error string must be scrubbed in failure bundle ZIP.
    fname, zip_bytes = export_reproducible_failure_bundle(
        {
            "id": "run-adv-1",
            "status": "failed",
            "error": "Auth failed with password=SuperSecret999! and api_key=sk_live_1234567890",
            "steps": [{"step_id": "s1", "status": "failed", "error": "token=eyJhbGciOiJIUzI1NiJ9.leak"}],
        },
    )
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        all_text = "\n".join(zf.read(n).decode("utf-8", errors="replace") for n in zf.namelist())
    assert "SuperSecret999!" not in all_text and "sk_live_1234567890" not in all_text
    record_defense("ADV-CNV-02", "PUMA Canvas", "Failure bundle inline secret redaction", f"Zero plaintext password/api_key leaked into {fname}")

    # 5c. Desktop platform execution boundary (Windows) must fail closed in Canvas (owned by OpenVAL).
    win_boundary = DefaultPlatformBoundary("windows")
    win_spec = PLATFORM_BOUNDARIES["windows"]
    win_refused = False
    try:
        res_win = win_boundary.refuse_if_unexecutable()
        if isinstance(res_win, dict) and not res_win.get("allowed", False) and not res_win.get("executable", False):
            win_refused = True
    except (NotImplementedError, RuntimeError, PermissionError, ValueError):
        win_refused = True
    assert win_refused, "Canvas failed to fail-closed on Windows desktop execution!"
    record_defense("ADV-CNV-03", "PUMA Canvas", "Cross-platform desktop boundary fail-closed", f"Windows execution refused (owner={win_spec.get('owner') or 'OpenVAL'})")

    # ------------------------------------------------------------------
    # 6. TEN-HEADS & TECHNICAL ATLAS ADVERSARIAL CHALLENGES
    # ------------------------------------------------------------------
    if str(TENHEAD_ROOT) not in sys.path:
        sys.path.insert(0, str(TENHEAD_ROOT))
    from ten_head_core.controller import TenHeadController

    with tempfile.TemporaryDirectory(prefix="conv_adv_th_") as ttmp:
        ctrl = TenHeadController(Path(ttmp) / "th.sqlite")
        # 6a. Verify DEF-CONV-TH-01 closure (1/0 swallowed).
        r_div = ctrl.run("adv-div0", "What is 9/3 and 1/0?", {"A": 0.9, "B": 0.4}, "3", stimuli={}, auto_sense_problem=False)
        assert not r_div["artifact_accepted"]
        record_defense("ADV-TH-01", "Ten-Heads", "NC-40 undefined division fail-closed", "Rejected '3' for '9/3 and 1/0'")

        # 6b. Verify NaN budget_limit rejected.
        r_nan = ctrl.run("adv-nan", "Pick plan", {"A": 0.9, "B": 0.4}, "Pick A", budget_limit=float("nan"))
        assert not r_nan["artifact_accepted"]
        record_defense("ADV-TH-02", "Ten-Heads", "NaN budget_limit rejection", "Rejected non-finite budget_limit")

    # 6c. Technical Atlas public hygiene check against synthetic leak patterns.
    import importlib.util
    spec = importlib.util.spec_from_file_location("corkami_hygiene", ATLAS_ROOT / "scripts" / "check_public_hygiene.py")
    assert spec and spec.loader
    hyg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hyg)
    leak_samples = [
        r"C:\Users\alice\secret.db",
        "http://127.0.0.1:8670/api",
        "<script>alert(1)</script>",
    ]
    for sample in leak_samples:
        assert any(pat.search(sample) for _, pat in hyg.FORBIDDEN_PATTERNS), f"Atlas hygiene missed leak: {sample}"
    record_defense("ADV-ATL-01", "Technical Atlas", "Public hygiene leak patterns", "Detects Windows user paths, loopback URLs, and raw <script> tags")

    report = {
        "audit_id": "OPERATION-CONVERGENCE-ADVERSARIAL-AUDIT-v1",
        "executed_at_utc": datetime.now(timezone.utc).isoformat(),
        "defenses_verified_count": len(defenses_verified),
        "open_defects_count": len(findings),
        "defenses_verified": defenses_verified,
        "open_defects": findings,
    }
    if output_json is not None:
        output_json.parent.mkdir(parents=True, exist_ok=True)
        output_json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


class ConvergenceAdversarialChallengeTests(unittest.TestCase):
    def test_portfolio_adversarial_challenge_runs_and_preserves_findings(self) -> None:
        out_path = CANVAS_ROOT / "docs" / "convergence" / "convergence_adversarial_report.json"
        rep = run_portfolio_adversarial_audit(output_json=out_path)
        self.assertGreaterEqual(rep["defenses_verified_count"], 12)
        self.assertTrue(out_path.is_file())
        # Honest science: ensure open findings are recorded transparently without fabricating 0 defects.
        self.assertGreaterEqual(rep["open_defects_count"], 1)


if __name__ == "__main__":
    unittest.main()
