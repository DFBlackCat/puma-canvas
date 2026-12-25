# PUMA Portfolio — Cross-Project Compatibility & Interoperability Evidence

**Convergence Reference Experiment:** `CONVERGENCE-REF-EXP-001` (`convergence/run_reference_experiment.py`)  
**Scope:** Executable offline interoperability across all six active portfolio projects using existing compatible schemas (zero second incompatible ground-truth formats introduced).

---

## 1. Cross-Project Schema & Contract Matrix

| Producer | Consumer | Shared Contract / Schema | Direction | Verification Basis |
|---|---|---|---|---|
| **PUMA Canvas** | **PUMA Quest (v3/v4)** | `hybrid-gt-v1` (rev `1.0`/`1.1`), `quest-bridge-v2`, `quest-candidate-action-v02`, `quest-replay-plan-v1`, `PUMABP1:` | Bidirectional | `tests/test_quest_v3_interop.py` + `desktop/test_desktop_bridge.py` (`36/36`) + `CONVERGENCE-REF-EXP-001` |
| **PUMA Canvas** | **OpenVAL** | `openval-dataset-v0.2`, `hybrid-gt-v1`, portable scenario ZIP, read-only SQLite ingestion (`mode=ro`) | Canvas → OpenVAL | OpenVAL `CanvasAdapter` (`80` scenarios read-only) + `CONVERGENCE-REF-EXP-001` |
| **PUMA Canvas** | **SYNOD (`1.0.0`)** | `experiment_definition`, `finding_lineage`, `verification_receipt`, `reconciliation_result` (`synod.protocol.v1`) | Canvas → SYNOD | `tests/test_scientific_integrity_and_xplat.py` + live `synod_kernel.protocols.validate_document` |
| **PUMA Quest (v4)** | **SYNOD & OpenVAL** | `observation_record`, `examination_manifest`, `verification_receipt`, `coverage_declaration`, `hybrid-gt-v1` | Quest → SYNOD/OpenVAL | `desktop/test_synod_openval_interop.py` (`4/4` against live SYNOD Draft 2020-12 schemas) |
| **OpenVAL** | **VERDICT / Genesis Killa** | `openval-dataset-v0.2` ground-truth evaluation (`OV-SYNTH-ANDROID-001`) | OpenVAL → VERDICT | `verdict` OpenVAL real evaluator (`7/7` matched, FAT16/PUMA honestly marked `unsupported`) |
| **VERDICT / Genesis Killa** | **SYNOD (`1.0.0`)** | `CoverageAuditor` byte-conservation trees, `synod-hash-verify` receipts, read-only Hickman iOS 17 Biome SEGB + SQLite WAL | VERDICT ↔ SYNOD | `SYNOD/tests/test_integration_proving_ground.py` + `CONVERGENCE-REF-EXP-001` |
| **Ten-Heads (Ring-0)** | **All Portfolio Outputs** | Deterministic invariant interlock (`assurance_plane/interlock_verifier.py`), formal decision science (`ted_core/decision_science.py`) | Verifier over outputs | `ten-head/benchmarks/run_portfolio_benchmarks.py` + `CONVERGENCE-REF-EXP-001` |
| **Technical Atlas (`openval-corkami`)** | **All Portfolio Research** | Corkami Astro Markdown plates (`DEX-001..005`, `EXP-001..003`) + public hygiene gate (`check_public_hygiene.py`) | Research → Publication | `npm run build` (`EXIT=0`) + zero path/EXIF/script leaks |

---

## 2. Shared Epistemic Non-Negotiables Enforced Across Every Boundary

1. **No Single Blindly Authoritative Source:** Reconciling expected ground truth against parser outputs always sets `authoritative_source: null` and classifies differences explicitly (`GENUINE_OMISSION`, `TIMESTAMP_CONVERSION_DIFF`, `REPRESENTATION_DIFF`, etc.).
2. **Hash Verification ≠ Semantic Correctness:** Every cryptographic verification receipt across Canvas, Quest, OpenVAL, VERDICT, and SYNOD permanently separates `byte_integrity` and `manifest_integrity` from `semantic_correctness` (`NOT_ESTABLISHED_BY_HASH`).
3. **Synthetic Fixtures ≠ Physical Forensic Acceptance:** Synthetic datasets (`OV-SYNTH-ANDROID-001`, synthetic PA/AXIOM XML, emulated Quest runs) carry explicit `synthetic_fixture` / `vendor_verified: false` / `candidate_unverified_physically` flags.
4. **No Courtroom Likelihood Ratios or Legal Conclusions:** Both SYNOD `ach` and Quest `synod_openval_interop` fail closed on `likelihood_ratio`, `posterior_probability`, `guilt_score`, and legal-verdict prose.
5. **Verbatim Timestamps + Separate Measured Offset:** Raw device timestamps are never overwritten; clock skew is always recorded as a separate `device_minus_host_ms` field alongside `host_ntp_verified`.
