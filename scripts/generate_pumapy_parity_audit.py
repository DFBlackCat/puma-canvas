"""CLI for generating and checking NFI PUMA (pumapy) parity artefacts."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from puma_canvas.parity.audit import (
    DEFAULT_OUT_DIR,
    build_parity_artifacts,
    evaluate_parity_gate,
    load_committed_artifacts,
    resolve_research_root,
    scan_upstream_source,
    write_parity_artifacts,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate or verify PUMA Canvas upstream pumapy parity inventory artefacts.",
    )
    parser.add_argument(
        "--research-root",
        type=Path,
        default=None,
        help="Path to read-only staging/research root containing puma/ (falls back to PUMA_RESEARCH_ROOT or sibling puma/).",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=DEFAULT_OUT_DIR,
        help="Directory for PUMAPY_API_INVENTORY.json, PUMAPY_PARAMETER_MATRIX.csv, and PUMAPY_WORKFLOW_MATRIX.csv.",
    )
    parser.add_argument(
        "--starter-csv",
        type=Path,
        default=None,
        help="Optional read-only starter inventory CSV to cross-check during --write.",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="Regenerate the JSON and CSV parity artefacts.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Run the CI parity gate against committed artefacts and upstream AST.",
    )
    parser.add_argument(
        "--allow-unresolved",
        action="store_true",
        help="Allow disposition=='unresolved' entries during --check (for baseline reporting only).",
    )
    parser.add_argument(
        "--skip-installed-check",
        action="store_true",
        help="Skip comparing against installed pumapy site-packages.",
    )
    args = parser.parse_args(argv)

    if not args.write and not args.check:
        parser.error("Specify --write, --check, or both.")

    research_root = resolve_research_root(args.research_root)
    if args.write:
        inv, params, wfs = build_parity_artifacts(
            research_root,
            starter_csv=args.starter_csv,
            compare_installed=not args.skip_installed_check,
        )
        written = write_parity_artifacts(inv, params, wfs, out_dir=args.out_dir)
        denom = inv["denominators"]
        print(
            json.dumps(
                {
                    "mode": "write",
                    "out_dir": str(Path(args.out_dir)),
                    "written": {k: str(v) for k, v in written.items()},
                    "py_file_count": inv["pinned_upstream"]["py_file_count"],
                    "byte_identical_installed": inv["pinned_upstream"]["installed_pumapy_check"].get("byte_identical"),
                    "raw_operations": denom["raw_total_operations"],
                    "eligible_operations": denom["eligible_total_operations"],
                    "eligible_covered": denom["eligible_covered"],
                    "eligible_unresolved": denom["eligible_unresolved"],
                    "parameter_rows": len(params),
                    "workflow_rows": len(wfs),
                    "starter_csv_cross_check": inv["starter_csv_cross_check"],
                },
                indent=2,
            )
        )

    if args.check:
        import action_catalog
        inv, params, _wfs = load_committed_artifacts(args.out_dir)
        scan = scan_upstream_source(research_root / "puma", compare_installed=not args.skip_installed_check)
        canvas_defs = action_catalog.definitions(research_root)
        result = evaluate_parity_gate(
            scan,
            inv,
            params,
            canvas_defs=canvas_defs,
            allow_unresolved=args.allow_unresolved,
        )
        print(json.dumps({"mode": "check", **result["summary"], "sample_failures": result["failures"][:25]}, indent=2))
        if not result["ok"]:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
