# PUMA Canvas — Scientific Integrity & SYNOD Open Protocol Alignment

> **Core Axiom:** *A successful scenario execution does not prove that a forensic artefact exists or has been interpreted correctly.*

## 1. Epistemic Layer Separation

`puma_canvas/scientific_integrity.py` aligns PUMA Canvas ground-truth records with **SYNOD's open protocols (`schema_version: "1.0.0"`)** across four distinct epistemic layers:

1. **`automation_executed`** — Automation script dispatched to target device/emulator.
2. **`ui_observed`** — UI state, screenshot, or XML hierarchy observed during or after dispatch.
3. **`artefact_expected`** — Hypothesized database/filesystem artefact derived from the scenario contract.
4. **`independently_recovered`** — Artefact independently extracted and parsed from acquisition media, reconciled against expected values and clock-offset tolerances.

## 2. Supported SYNOD Protocol Exports

| SYNOD Schema (`1.0.0`) | Canvas Function | Guarantee |
|---|---|---|
| `experiment_definition` | `build_synod_experiment_definition()` | Anchors research question, hypothesis, positive/negative controls, and canonical `scenario_sha256`. |
| `finding_lineage` | `build_execution_lineage_dag()` / `verify_execution_lineage_dag()` | Cryptographic DAG linking scenario definition → execution run → activity receipts. |
| `verification_receipt` | `build_synod_verification_receipt()` | Strictly separates `execution_integrity.automation_succeeded` from `semantic_intent.artefact_existence_proven`. |
| `reconciliation_result` | `reconcile_expected_vs_recovered()` | Classifies `matched`, `timestamp_outside_tolerance`, `value_discrepancy`, `missing_artefact`, and `unexpected_artefact` alongside structured uncertainty items. |

Automated verification: `tests/test_scientific_integrity_and_xplat.py`.
