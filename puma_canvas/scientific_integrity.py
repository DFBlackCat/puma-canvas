"""SYNOD-Aligned Scientific Integrity Kernel for PUMA Canvas.

Aligns PUMA Canvas provenance, receipts, execution lineage, reconciliation, and
uncertainty reporting with SYNOD's open protocols (`schema_version: "1.0.0"`):
  - `experiment_definition`
  - `finding_lineage`
  - `verification_receipt` (strictly separating `execution_integrity` vs `semantic_intent`)
  - `reconciliation_result` (expected vs independently recovered artefacts)

Core Forensic Axiom (enforced in code):
  "A successful scenario execution does not prove that a forensic artefact exists
   or has been interpreted correctly."
"""

from __future__ import annotations

import copy
import hashlib
import json
from datetime import datetime, timezone
from typing import Any

SYNOD_PROTOCOL_NAME = "synod-open-protocol"
SYNOD_SCHEMA_VERSION = "1.0.0"

EPISTEMIC_LAYERS = (
    "automation_executed",
    "ui_observed",
    "artefact_expected",
    "independently_recovered",
)

FORENSIC_AXIOM = (
    "A successful scenario execution does not prove that a forensic artefact exists "
    "or has been interpreted correctly."
)


def _sha256_canonical(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def build_synod_experiment_definition(
    scenario: dict[str, Any],
    *,
    research_question: str,
    hypothesis: str,
    data_class: str = "synthetic_ground_truth",
    positive_controls: list[str] | None = None,
    negative_controls: list[str] | None = None,
) -> dict[str, Any]:
    """Emit a SYNOD `experiment_definition` (1.0.0) anchored to a Canvas scenario hash."""
    if not research_question.strip() or not hypothesis.strip():
        raise ValueError("SYNOD experiment_definition requires non-empty research_question and hypothesis.")
    scn_sha = _sha256_canonical(scenario)
    exp_id = f"exp-{scn_sha[:12]}"
    return {
        "protocol": SYNOD_PROTOCOL_NAME,
        "schema_id": "experiment_definition",
        "schema_version": SYNOD_SCHEMA_VERSION,
        "experiment_id": exp_id,
        "title": str(scenario.get("name") or "PUMA Canvas Experiment"),
        "version": str(scenario.get("revision") or 1),
        "created_utc": _utc_now(),
        "data_class": data_class,
        "epistemic_scope": {
            "automation_layer": "puma_canvas_orchestration",
            "independent_recovery_required": True,
            "axiom": FORENSIC_AXIOM,
        },
        "research_question": research_question.strip(),
        "hypothesis": hypothesis.strip(),
        "scenario_ref": {
            "scenario_id": str(scenario.get("id") or ""),
            "scenario_sha256": scn_sha,
            "seed": int(scenario.get("seed") or 1),
            "node_count": len(scenario.get("nodes") or []),
        },
        "positive_controls": list(positive_controls or ["Baseline device clock offset measured before T0."]),
        "negative_controls": list(negative_controls or ["Control app/folder untouched by scenario must show zero unexpected writes."]),
    }


def build_execution_lineage_dag(
    run_record: dict[str, Any],
    *,
    scenario_sha256: str,
    engine_sha256: str,
    journal_entries: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Emit a SYNOD `finding_lineage` (1.0.0) cryptographic DAG linking scenario -> run -> journal entries."""
    run_id = str(run_record.get("id") or "run-unknown")
    nodes: list[dict[str, Any]] = [
        {"id": "scenario", "kind": "scenario_definition", "sha256": scenario_sha256},
        {"id": f"run:{run_id}", "kind": "execution_run", "sha256": _sha256_canonical(run_record), "state": str(run_record.get("state") or "unknown")},
    ]
    edges: list[dict[str, str]] = [
        {"from": "scenario", "to": f"run:{run_id}", "relation": "executed_as"},
    ]
    for je in journal_entries or []:
        jid = str((je or {}).get("id") or "")
        if not jid:
            continue
        nodes.append({
            "id": f"journal:{jid}",
            "kind": "activity_receipt",
            "sha256": _sha256_canonical(je),
            "epistemic_layer": "ui_observed" if je.get("evidence_refs") else "automation_executed",
        })
        edges.append({"from": f"run:{run_id}", "to": f"journal:{jid}", "relation": "recorded_activity"})

    lineage_core = {
        "protocol": SYNOD_PROTOCOL_NAME,
        "schema_id": "finding_lineage",
        "schema_version": SYNOD_SCHEMA_VERSION,
        "lineage_id": f"lin-{run_id}",
        "finding_id": f"run-finding-{run_id}",
        "manifest_sha256": scenario_sha256,
        "engine_sha256": engine_sha256,
        "root_exhibit_sha256": _sha256_canonical({"scenario_sha256": scenario_sha256, "run_id": run_id}),
        "claim_text": (
            f"PUMA Canvas executed run {run_id} (state={run_record.get('state', 'unknown')}). "
            f"{FORENSIC_AXIOM}"
        ),
        "claim_class": "activity_execution_lineage",
        "nodes": nodes,
        "edges": edges,
    }
    lineage_core["lineage_sha256"] = _sha256_canonical(lineage_core)
    return lineage_core


def verify_execution_lineage_dag(lineage: dict[str, Any]) -> bool:
    """Verify cryptographic integrity of a `finding_lineage` DAG."""
    if not isinstance(lineage, dict) or not lineage.get("lineage_sha256"):
        return False
    supplied = str(lineage["lineage_sha256"])
    body = {k: v for k, v in lineage.items() if k != "lineage_sha256"}
    return _sha256_canonical(body) == supplied


def build_synod_verification_receipt(
    subject_ref: str,
    *,
    automation_succeeded: bool,
    independent_artefact_verified: bool,
    checks: list[dict[str, Any]] | None = None,
    limitations: list[str] | None = None,
) -> dict[str, Any]:
    """Emit a SYNOD `verification_receipt` (1.0.0) cleanly separating execution integrity vs semantic intent."""
    if not str(subject_ref or "").strip():
        raise ValueError("subject_ref is required.")
    receipt = {
        "protocol": SYNOD_PROTOCOL_NAME,
        "schema_id": "verification_receipt",
        "schema_version": SYNOD_SCHEMA_VERSION,
        "receipt_id": f"vrc-{_sha256_canonical({'subject': subject_ref, 't': _utc_now()})[:12]}",
        "verified_utc": _utc_now(),
        "verification_scope": "canvas_execution_and_ground_truth",
        "subject_ref": str(subject_ref),
        "execution_integrity": {
            "automation_succeeded": bool(automation_succeeded),
            "deterministic_seed_recorded": True,
        },
        "semantic_intent": {
            "independent_artefact_verified": bool(independent_artefact_verified),
            "artefact_existence_proven": bool(independent_artefact_verified),
            "axiom": FORENSIC_AXIOM,
        },
        "checks": copy.deepcopy(checks or []),
        "limitations": list(limitations or (
            [] if independent_artefact_verified else ["No independent post-acquisition forensic artefact recovery linked yet."]
        )),
    }
    receipt["receipt_sha256"] = _sha256_canonical(receipt)
    return receipt


def reconcile_expected_vs_recovered(
    expected_artefacts: list[dict[str, Any]],
    recovered_artefacts: list[dict[str, Any]],
    *,
    clock_offset_ms: int = 0,
    tolerance_ms: int = 5000,
) -> dict[str, Any]:
    """Reconcile expected scenario artefacts against independently recovered forensic artefacts.

    Outputs a SYNOD `reconciliation_result` (1.0.0) with explicit uncertainty reporting.
    """
    rec_by_key = {
        str(r.get("artefact_key") or r.get("id") or ""): r
        for r in (recovered_artefacts or [])
        if isinstance(r, dict) and (r.get("artefact_key") or r.get("id"))
    }
    seen_rec: set[str] = set()
    records: list[dict[str, Any]] = []
    counts = {
        "matched": 0,
        "timestamp_outside_tolerance": 0,
        "value_discrepancy": 0,
        "missing_artefact": 0,
        "unexpected_artefact": 0,
    }
    uncertainties: list[dict[str, Any]] = []

    if abs(int(clock_offset_ms)) > int(tolerance_ms):
        uncertainties.append({
            "kind": "clock_offset_exceeds_tolerance",
            "clock_offset_ms": int(clock_offset_ms),
            "tolerance_ms": int(tolerance_ms),
            "impact": "Timestamp correlations require explicit offset adjustment and wider confidence intervals.",
        })

    for exp in expected_artefacts or []:
        key = str(exp.get("artefact_key") or exp.get("id") or "")
        rec = rec_by_key.get(key)
        if not rec:
            counts["missing_artefact"] += 1
            records.append({
                "artefact_key": key,
                "status": "missing_artefact",
                "epistemic_note": "Expected artefact was NOT found in independent recovery despite automation execution.",
                "expected": copy.deepcopy(exp),
                "recovered": None,
            })
            uncertainties.append({
                "kind": "unrecovered_expected_artefact",
                "artefact_key": key,
                "impact": "Could reflect parser gap, uncheckpointed SQLite WAL, app retention policy, or unpersisted UI state.",
            })
            continue

        seen_rec.add(key)
        exp_val = exp.get("expected_value")
        rec_val = rec.get("recovered_value")
        exp_ts = exp.get("expected_utc_ms")
        rec_ts = rec.get("recovered_utc_ms")
        ts_delta = None
        if exp_ts is not None and rec_ts is not None:
            ts_delta = int(rec_ts) - (int(exp_ts) + int(clock_offset_ms))

        if exp_val is not None and rec_val != exp_val:
            status = "value_discrepancy"
        elif ts_delta is not None and abs(ts_delta) > int(tolerance_ms):
            status = "timestamp_outside_tolerance"
        else:
            status = "matched"
        counts[status] += 1
        records.append({
            "artefact_key": key,
            "status": status,
            "timestamp_delta_ms": ts_delta,
            "expected": copy.deepcopy(exp),
            "recovered": copy.deepcopy(rec),
        })

    for key, rec in sorted(rec_by_key.items()):
        if key not in seen_rec:
            counts["unexpected_artefact"] += 1
            records.append({
                "artefact_key": key,
                "status": "unexpected_artefact",
                "expected": None,
                "recovered": copy.deepcopy(rec),
            })

    total_exp = len(expected_artefacts or [])
    recovery_rate = round(counts["matched"] / total_exp, 4) if total_exp else None
    return {
        "protocol": SYNOD_PROTOCOL_NAME,
        "schema_id": "reconciliation_result",
        "schema_version": SYNOD_SCHEMA_VERSION,
        "reconciliation_id": f"rec-{_sha256_canonical({'exp': len(expected_artefacts or []), 'rec': len(recovered_artefacts or []), 't': _utc_now()})[:12]}",
        "generated_utc": _utc_now(),
        "comparison_mode": "expected_vs_independently_recovered",
        "authoritative_source": "independent_forensic_recovery",
        "epistemic_axiom": FORENSIC_AXIOM,
        "config": {"clock_offset_ms": int(clock_offset_ms), "tolerance_ms": int(tolerance_ms)},
        "summary": {
            "expected_count": total_exp,
            "recovered_count": len(recovered_artefacts or []),
            "recovery_match_rate": recovery_rate,
            **counts,
        },
        "uncertainty_report": {
            "has_uncertainties": len(uncertainties) > 0,
            "uncertainty_count": len(uncertainties),
            "items": uncertainties,
        },
        "records": records,
    }
