"""Compare two reports against the same frozen typed expectations and scope."""
from collections import Counter
import json

from ..verification.models import decoded_coverage
from ..verification.report import compare_blobs

COMPARABLE = {"MATCHED", "MISDECODED", "MISSING"}


def compare_versions(expected, previous, current, scope, *, previous_label, current_label):
    previous_label, current_label = previous_label.strip(), current_label.strip()
    if not previous_label or not current_label or previous_label == current_label or max(len(previous_label), len(current_label)) > 100:
        raise ValueError("Supply distinct previous and current version labels up to 100 characters.")
    results = [compare_blobs({"expected": expected, "decoded": source, "scope": scope})
               for source in (previous, current)]

    coverage = [decoded_coverage(json.loads(source)) for source in (previous, current)]
    same_coverage = coverage[0] == coverage[1]

    def by_expected(result):
        # Unresolved groups are exposed per expected row, but they do not
        # produce checked row-level correspondence or new/cleared credit.
        return {identity: row for row in result["results"] for identity in row["expected_ids"]}

    before, after = (by_expected(r) for r in results)
    rows = []
    for identity in sorted(set(before) | set(after)):
        a, b = before.get(identity), after.get(identity)
        if a is None or b is None:
            raise ValueError("The typed expected record scope differs between comparisons.")
        sa, sb = a["status"], b["status"]
        if (not same_coverage or sa not in COMPARABLE or sb not in COMPARABLE
                or any(row.get("content", {}).get("not_assessed_fields") for row in (a, b))):
            status = "NOT_COMPARABLE"
        elif sa == "MATCHED" and sb != "MATCHED":
            status = "NEW_DISCREPANCY"
        elif sb == "MATCHED" and sa != "MATCHED":
            status = "CLEARED_DISCREPANCY"
        elif sa == sb == "MATCHED":
            status = "AGREEMENT_IN_BOTH"
        else:
            status = "DISCREPANCY_IN_BOTH"
        rows.append({"expected_id": identity, "status": status,
                     "previous": {key: a[key] for key in ("status", "decoded_ids", "differences")},
                     "current": {key: b[key] for key in ("status", "decoded_ids", "differences")}})
    summary = Counter(row["status"] for row in rows)
    return {"schema": "canvas.verification.version-delta/1",
            "experiment": results[0]["experiment"], "specimen": results[0]["specimen"],
            "previous": {"supplied_label": previous_label, "input_files": results[0]["input_files"],
                         "unexpected_report_rows": results[0]["summary"]["UNEXPECTED"]},
            "current": {"supplied_label": current_label, "input_files": results[1]["input_files"],
                        "unexpected_report_rows": results[1]["summary"]["UNEXPECTED"]},
            "same_declared_mapping_coverage": None if coverage == [None, None] else same_coverage,
            "summary": dict(sorted(summary.items())), "rows": rows,
            "limitations": ["Versions and record identity are practitioner-supplied, not independently verified.",
                            "Each comparison recomputes against identical supplied expected and scope bytes.",
                            "Absent coverage declarations cannot establish that the original source columns agree.",
                            "Unexpected output counts remain side-specific; no cross-version pairing is inferred.",
                            "This is a typed-report delta only, not app-update execution, a multi-trial result or .pumax comparison."]}
