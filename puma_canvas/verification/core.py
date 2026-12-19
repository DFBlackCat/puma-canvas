"""Deterministic exact-identity matching for synthetic or practitioner-scoped inputs.

An identity is an explicit artefact correlation key, not an inferred row number.
Multiple equally supported pairings remain unresolved, not a forced pass.
"""
from collections import defaultdict

from .models import Scope, decoded_coverage, read_input

def _differences(expected, decoded, scope, checked_fields):
    result = []
    delta = decoded.timestamp_ms - scope.clock_offset_ms - expected.timestamp_ms
    if abs(delta) > scope.tolerance_ms:
        result.append({"kind": "timestamp", "expected": expected.timestamp, "decoded": decoded.timestamp,
                       "delta_after_correction_ms": delta, "tolerance_ms": scope.tolerance_ms})
    for field in checked_fields:
        wanted = expected.fields[field]
        found = decoded.fields.get(field)
        if field not in decoded.fields:
            result.append({"kind": "missing_field", "field": field, "expected": wanted})
        elif type(wanted) is not type(found) or wanted != found:
            result.append({"kind": "field_value", "field": field, "expected": wanted, "decoded": found})
    return result


def _entry(status, expected=(), decoded=(), differences=()):
    return {"status": status, "expected_ids": [r.id for r in expected],
            "decoded_ids": [r.id for r in decoded], "differences": list(differences)}


def _independent_pairs(expected, decoded, scope):
    """Do not use values under test (including time) to assign correspondence."""
    if len(expected) <= 1 and len(decoded) <= 1 and not any(r.occurrence for r in (*expected, *decoded)):
        return [(expected[0] if expected else None, decoded[0] if decoded else None)]
    if not scope.occurrence_basis or any(r.occurrence is None for r in (*expected, *decoded)):
        return None
    lhs = {r.occurrence: r for r in expected}
    rhs = {r.occurrence: r for r in decoded}
    if len(lhs) != len(expected) or len(rhs) != len(decoded):
        return None
    return [(lhs.get(key), rhs.get(key)) for key in sorted(lhs.keys() | rhs.keys())]


def compare(expected_input, decoded_input, raw_scope, *, mapped_content_fields=None):
    scope = Scope.read(raw_scope)
    expected = read_input(expected_input, role="expected", scope=scope)
    decoded = read_input(decoded_input, role="decoded", scope=scope)
    declared_coverage = decoded_coverage(decoded_input)
    if mapped_content_fields is not None and declared_coverage != mapped_content_fields:
        raise ValueError("The derivative coverage differs from the exact mapping.")
    if declared_coverage is not None:
        if any(set(row.fields).difference(declared_coverage) for row in decoded):
            raise ValueError("A typed derivative row contains fields outside its declared mapping.")
        mapped_content_fields = declared_coverage
    groups = defaultdict(lambda: ([], []))
    rows = []
    for i, items in enumerate((expected, decoded)):
        for r in items:
            if r.kind not in scope.kinds:
                row = _entry("OUTSIDE_SCOPE", (r,) if not i else (), (r,) if i else ())
                row.update(kind=r.kind, identity=r.identity)
                rows.append(row)
            else:
                groups[r.kind, r.identity][i].append(r)
    rows.sort(key=lambda row: (row["kind"], row["identity"], row["expected_ids"], row["decoded_ids"]))
    for kind, identity in sorted(groups):
        a, b = (sorted(x, key=lambda row: row.id) for x in groups[kind, identity])
        matched_rows = []
        pairs = _independent_pairs(a, b, scope)
        if pairs is None:
            reason = {"kind": "independent_occurrence_needed"}
            if not a or not b:
                reason.update(counterpart_rows=0, available_expected_rows=len(a), available_decoded_rows=len(b),
                              explanation="No corresponding identity group appeared in the other supplied file. Individual occurrences are not assigned.")
            matched_rows = [_entry("UNRESOLVED", a, b, (reason,))]
        else:
            for first, second in pairs:
                if first is None or second is None:
                    row = _entry("MISSING" if first else "UNEXPECTED",
                                 (first,) if first else (), (second,) if second else ())
                else:
                    expected_fields = set(first.fields)
                    assessed = sorted(expected_fields if mapped_content_fields is None
                                      else expected_fields.intersection(mapped_content_fields))
                    not_assessed = sorted(expected_fields.difference(assessed))
                    differences = _differences(first, second, scope, assessed)
                    status = ("MISDECODED" if differences else "TIME_ONLY" if not expected_fields else
                              "CONTENT_NOT_ASSESSED" if not assessed else "PARTIAL_CONTENT" if not_assessed else "MATCHED")
                    row = _entry(status, (first,), (second,), differences)
                    delta = second.timestamp_ms - scope.clock_offset_ms - first.timestamp_ms
                    row["timing"] = {"expected_utc": first.timestamp, "reported_utc": second.timestamp,
                                     "clock_offset_ms": scope.clock_offset_ms, "delta_after_correction_ms": delta,
                                     "tolerance_ms": scope.tolerance_ms, "within_tolerance": abs(delta) <= scope.tolerance_ms}
                    row["content"] = {"assessed": bool(assessed), "complete": bool(expected_fields) and not not_assessed,
                                      "checked_fields": assessed, "not_assessed_fields": not_assessed}
                    if not_assessed:
                        row["content"]["not_assessed_reason"] = "not_selected_in_mapping"

                occurrence = (first or second).occurrence
                if occurrence:
                    row["occurrence"] = occurrence
                matched_rows.append(row)
        for row in matched_rows:
            row.update(kind=kind, identity=identity)
        rows.extend(matched_rows)
    summary = {key: 0 for key in
               ("MATCHED", "TIME_ONLY", "PARTIAL_CONTENT", "CONTENT_NOT_ASSESSED", "MISSING", "MISDECODED", "UNEXPECTED", "UNRESOLVED", "OUTSIDE_SCOPE")}
    for row in rows:
        summary[row["status"]] += 1
    return {"schema": "canvas.verification.comparison/1", "experiment": scope.experiment,
            "specimen": scope.specimen, "scope": {"kinds": sorted(scope.kinds),
            "supplied_identity_namespace": scope.identity_namespace,
            "clock_offset_ms": scope.clock_offset_ms, "tolerance_ms": scope.tolerance_ms,
            "independent_occurrence_basis_claim": scope.occurrence_basis},
            "summary": summary, "result_counts_are_comparison_rows_not_events": True,
            "denominator": {"expected_source_rows": len(expected), "decoded_source_rows": len(decoded),
                            "paired_rows": sum(1 for row in rows if "timing" in row),
                            "content_assessed_pairs": sum(1 for row in rows if row.get("content", {}).get("assessed")),
                            "all_expected_fields_assessed_pairs": sum(1 for row in rows if row.get("content", {}).get("complete")),
                            "expected_fields_assessed": sum(len(row.get("content", {}).get("checked_fields", ())) for row in rows),
                            "expected_fields_not_assessed": sum(len(row.get("content", {}).get("not_assessed_fields", ())) for row in rows),
                            "unresolved_groups": summary["UNRESOLVED"],
                            "unresolved_expected_rows": sum(len(row["expected_ids"]) for row in rows if row["status"] == "UNRESOLVED"),
                            "unresolved_decoded_rows": sum(len(row["decoded_ids"]) for row in rows if row["status"] == "UNRESOLVED")},
            "results": rows, "review_required": True,
            "limitations": [
                "Rows are compared using supplied IDs in a declared namespace. Those IDs, provenance and supplied clock correction are not independently verified.",
                "Only the declared kinds, expected fields and record files are compared.",
                "Repeated identities require a separately supplied occurrence key and its claimed basis. Report values and timestamps never select a pair.",
                "A time-only result does not assess content. Unresolved result counts are groups, not individual record outcomes.",
                "For mapped files, a field not selected in the mapping is not assessed; it is not evidence of decoder omission.",
                *([] if mapped_content_fields is not None else [
                    "The typed decoder file did not declare mapping coverage. An older converted file may be indistinguishable from plain typed JSON. If this file came from a report mapping, compare the original report with its mapping again.",
                ]),
                "A missing decoded field is a discrepancy within a supported typed input. This does not establish support for any vendor format or parser.",
                "These results do not establish acquisition completeness, accreditation or tool fitness.",
            ]}
