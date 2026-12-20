"""Unit and benchmark tests for the isolated pairwise coverage prototype.

Uses only the Python standard library ``unittest`` framework and zero imports
from ``puma_canvas`` or third-party packages. Run via:

    python -m unittest research_prototypes/pairwise_coverage/test_pairwise_prototype.py -v
"""

from __future__ import annotations

import ast
import csv
import io
import json
from pathlib import Path
import sys
import unittest

PROTOTYPE_DIR = Path(__file__).resolve().parent
WORKTREE_ROOT = PROTOTYPE_DIR.parent.parent
if str(WORKTREE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKTREE_ROOT))

from research_prototypes.pairwise_coverage.browser_campaign import (  # noqa: E402
    build_browser_campaign_spec,
    build_forensic_17d_benchmark_spec,
    derive_expected_witness_route,
    generate_browser_campaign,
    map_row_to_harness_spec,
    run_forensic_17d_benchmark,
)
from research_prototypes.pairwise_coverage.generator import (  # noqa: E402
    Constraint,
    Dimension,
    compute_cartesian_size,
    compute_valid_pair_universe,
    export_rows_csv,
    export_rows_json,
    forbid_combination,
    generate_pairwise_covering_array,
    require_value_if,
    verify_covering_array,
)


class TestPairwiseGenerator(unittest.TestCase):
    def test_hand_checkable_three_dimensions_unconstrained(self) -> None:
        dims = (
            Dimension("a", (0, 1)),
            Dimension("b", (0, 1)),
            Dimension("c", (0, 1)),
        )
        result = generate_pairwise_covering_array(dims, (), seed=7, candidates_per_row=12)
        self.assertEqual(result.cartesian_size, 8)
        self.assertEqual(result.total_raw_pairs, 12)
        self.assertEqual(result.excluded_impossible_pairs, 0)
        self.assertEqual(result.total_valid_pairs, 12)
        self.assertEqual(result.covered_pairs, 12)
        self.assertEqual(result.constraint_violations, 0)
        self.assertTrue(result.verification.passed)
        # Canonical 3x2 pairwise covering array requires exactly 4 rows.
        self.assertEqual(len(result.rows), 4)
        self.assertAlmostEqual(result.compression_ratio, 2.0)

    def test_hand_checkable_four_dimensions_with_explicit_constraints(self) -> None:
        dims = (
            Dimension("incognito", (False, True)),
            Dimension("sync_enabled", (False, True)),
            Dimension("protocol", ("http", "file")),
            Dimension("status_code", (200, 302)),
        )
        constraints = (
            forbid_combination(
                "incognito_no_sync",
                "Incognito cannot be combined with sync_enabled.",
                incognito=True,
                sync_enabled=True,
            ),
            forbid_combination(
                "file_no_302",
                "file:// protocol has no HTTP 302 status.",
                protocol="file",
                status_code=302,
            ),
        )
        result = generate_pairwise_covering_array(
            dims, constraints, seed=11, candidates_per_row=16
        )
        # 6 dimension pairs * 4 value pairs = 24 raw pairs; 2 directly forbidden.
        self.assertEqual(result.cartesian_size, 16)
        self.assertEqual(result.total_raw_pairs, 24)
        self.assertEqual(result.excluded_impossible_pairs, 2)
        self.assertEqual(result.total_valid_pairs, 22)
        self.assertEqual(result.covered_pairs, 22)
        self.assertEqual(result.constraint_violations, 0)
        self.assertTrue(result.verification.passed)

        for row in result.rows:
            self.assertFalse(row["incognito"] and row["sync_enabled"])
            self.assertFalse(row["protocol"] == "file" and row["status_code"] == 302)

        # Negative test: dropping a row from a minimal array must break coverage.
        dropped_report = verify_covering_array(result.rows[:-1], dims, constraints)
        self.assertFalse(dropped_report.passed)
        self.assertGreater(len(dropped_report.missing_pairs), 0)

    def test_download_mime_and_implicit_ternary_exclusion(self) -> None:
        dims = (
            Dimension("download", (False, True)),
            Dimension("mime", ("pdf", "none")),
            Dimension("cached", (False, True)),
        )
        constraints = (
            forbid_combination(
                "download_requires_mime",
                "download=True & mime=none is forbidden.",
                download=True,
                mime="none",
            ),
            Constraint(
                name="cached_download_needs_none_mime",
                dimensions=("download", "mime", "cached"),
                predicate=lambda a: (
                    a["download"] is True and a["mime"] == "pdf" and a["cached"] is True
                ),
                description="Forces (download=True, cached=True) to become unextendable.",
            ),
        )
        universe = compute_valid_pair_universe(dims, constraints)
        # Raw pairs = 3 * 4 = 12.
        # Excluded directly: (download=True, mime=none).
        # Excluded implicitly: (download=True, cached=True) because neither mime value extends it.
        self.assertEqual(universe.total_raw_pairs, 12)
        self.assertEqual(len(universe.excluded_pairs), 2)
        self.assertEqual(len(universe.valid_pairs), 10)

        result = generate_pairwise_covering_array(dims, constraints, seed=3)
        self.assertTrue(result.verification.passed)
        self.assertEqual(result.covered_pairs, 10)
        self.assertEqual(result.constraint_violations, 0)
        for row in result.rows:
            self.assertFalse(row["download"] is True and row["mime"] == "none")
            self.assertFalse(row["download"] is True and row["cached"] is True)

    def test_verify_detects_violations_and_missing_pairs(self) -> None:
        dims = (
            Dimension("mode", ("normal", "incognito")),
            Dimension("sync", (False, True)),
        )
        constraints = (
            forbid_combination("incognito_sync", "", mode="incognito", sync=True),
        )
        bad_rows = (
            {"mode": "incognito", "sync": True},
            {"mode": "normal", "sync": False},
        )
        report = verify_covering_array(bad_rows, dims, constraints)
        self.assertFalse(report.passed)
        self.assertEqual(report.constraint_violations, ((0, "incognito_sync"),))
        self.assertGreater(len(report.missing_pairs), 0)

    def test_unsatisfiable_constraints_raise_value_error(self) -> None:
        dims = (Dimension("x", (0, 1)), Dimension("y", (0, 1)))
        constraints = (
            require_value_if("x0_y0", {"x": 0}, "y", (0,)),
            forbid_combination("no_x0_y0", "", x=0, y=0),
            forbid_combination("no_x1", "", x=1),
        )
        with self.assertRaises(ValueError):
            generate_pairwise_covering_array(dims, constraints, seed=0)

    def test_determinism_across_repeated_runs(self) -> None:
        dims, constraints = build_browser_campaign_spec()
        first = generate_pairwise_covering_array(dims, constraints, seed=123)
        second = generate_pairwise_covering_array(dims, constraints, seed=123)
        self.assertEqual(first.rows, second.rows)
        self.assertEqual(first.total_valid_pairs, second.total_valid_pairs)
        self.assertEqual(first.covered_pairs, second.covered_pairs)

    def test_json_and_csv_export_helpers(self) -> None:
        dims = (Dimension("a", ("x", "y")), Dimension("b", (1, 2)))
        result = generate_pairwise_covering_array(dims, (), seed=5)
        parsed = json.loads(export_rows_json(result))
        self.assertEqual(parsed["summary"]["row_count"], len(result.rows))
        self.assertEqual(parsed["rows"], list(result.rows))

        csv_text = export_rows_csv(result)
        reader = list(csv.DictReader(io.StringIO(csv_text)))
        self.assertEqual(len(reader), len(result.rows))
        self.assertEqual(set(reader[0].keys()), {"a", "b"})


class TestBrowserCampaignAndBenchmark(unittest.TestCase):
    def test_browser_campaign_coverage_and_harness_mapping(self) -> None:
        result, specs = generate_browser_campaign(seed=42, candidates_per_row=24)
        self.assertTrue(result.verification.passed)
        self.assertEqual(result.constraint_violations, 0)
        self.assertEqual(result.covered_pairs, result.total_valid_pairs)
        self.assertEqual(len(specs), len(result.rows))
        self.assertLess(len(result.rows), result.cartesian_size)

        expected_routes = {
            "direct_ok": ("/s/<nonce>/ok", "/s/<nonce>/ok", 200),
            "redirect_302": ("/s/<nonce>/redir", "/s/<nonce>/ok", 302),
            "http_404": ("/s/<nonce>/missing", "/s/<nonce>/missing", 404),
            "download": ("/s/<nonce>/download", "/s/<nonce>/download", 200),
        }
        seen_navs: set[str] = set()
        for row, spec in zip(result.rows, specs):
            route, witness, status = expected_routes[row["navigation"]]
            self.assertEqual(spec["route_template"], route)
            self.assertEqual(spec["expected_witness_route"], witness)
            self.assertEqual(
                derive_expected_witness_route(row["navigation"]), witness
            )
            self.assertEqual(spec["expected_http_status"], status)
            self.assertEqual(spec["visits"], 2 if row["repeat_visit"] == "twice" else 1)
            self.assertEqual(
                spec["request_headers"]["referer_expected"],
                row["referrer"] == "present",
            )
            # Ensure specs are purely JSON-serialisable.
            roundtrip = json.loads(json.dumps(spec))
            self.assertEqual(roundtrip, spec)
            seen_navs.add(row["navigation"])

        self.assertEqual(seen_navs, set(expected_routes.keys()))
        # Spot-check route mapping helper rejects unknown navigation values.
        bad_row = dict(result.rows[0], navigation="ftp_unknown")
        with self.assertRaises(ValueError):
            map_row_to_harness_spec(bad_row, 99)

        # Negative test: dropping any single row breaks 100% coverage if minimal;
        # verify that at least one single-row removal fails coverage.
        dims, constraints = build_browser_campaign_spec()
        any_failed = any(
            not verify_covering_array(
                result.rows[:idx] + result.rows[idx + 1 :], dims, constraints
            ).passed
            for idx in range(len(result.rows))
        )
        self.assertTrue(any_failed)

    def test_17d_forensic_benchmark_compression_and_verification(self) -> None:
        dims, constraints = build_forensic_17d_benchmark_spec()
        self.assertEqual(len(dims), 17)
        self.assertGreater(compute_cartesian_size(dims), 1_000_000_000)

        result = run_forensic_17d_benchmark(seed=42, candidates_per_row=24)
        self.assertTrue(result.verification.passed)
        self.assertGreater(result.cartesian_size, 1_000_000_000)
        self.assertLess(len(result.rows), 60)
        self.assertEqual(result.covered_pairs, result.total_valid_pairs)
        self.assertEqual(result.constraint_violations, 0)
        self.assertGreater(result.excluded_impossible_pairs, 0)
        self.assertLess(result.runtime_ms, 5000.0)

        # Negative test: dropping one row must break coverage (compaction keeps no redundant rows).
        dropped = verify_covering_array(result.rows[:-1], dims, constraints)
        self.assertFalse(dropped.passed)
        self.assertGreater(len(dropped.missing_pairs), 0)

        print(
            f"\n[BENCHMARK 17D] dims={len(dims)} cartesian={result.cartesian_size:,} "
            f"rows={len(result.rows)} ratio={result.compression_ratio:,.2f}x "
            f"pairs={result.covered_pairs:,}/{result.total_valid_pairs:,} "
            f"excluded={result.excluded_impossible_pairs:,} "
            f"violations={result.constraint_violations} "
            f"runtime={result.runtime_ms:.2f}ms"
        )

    def test_no_puma_canvas_or_third_party_imports(self) -> None:
        stdlib = set(sys.stdlib_module_names)
        for py_file in sorted(PROTOTYPE_DIR.glob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        self.assertNotEqual(top, "puma_canvas")
                        self.assertIn(top, stdlib | {"research_prototypes"})
                elif isinstance(node, ast.ImportFrom):
                    if node.level > 0:
                        continue
                    assert node.module is not None
                    top = node.module.split(".")[0]
                    self.assertNotEqual(top, "puma_canvas")
                    self.assertIn(top, stdlib | {"research_prototypes"})


if __name__ == "__main__":
    unittest.main()
