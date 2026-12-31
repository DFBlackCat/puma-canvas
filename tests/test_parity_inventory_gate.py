"""Unit tests for upstream pumapy parity inventory generation and CI gate checks."""

from __future__ import annotations

import copy
import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from puma_canvas.parity.audit import (
    DEFAULT_OUT_DIR,
    PARAMETER_CSV_COLUMNS,
    WORKFLOW_CSV_COLUMNS,
    build_parity_artifacts,
    evaluate_parity_gate,
    load_committed_artifacts,
    resolve_research_root,
    scan_upstream_source,
)


def _write_synthetic_puma_repo(root: Path, *, extra_method: str = "", default_override: str = "10", enum_extra: str = "", drop_param: bool = False) -> Path:
    """Create a minimal synthetic ``puma/puma`` package tree for offline AST tests."""
    puma_repo = root / "puma"
    pkg = puma_repo / "puma"
    app_dir = pkg / "apps" / "android" / "sample_maps"
    sg_dir = pkg / "state_graph"
    app_dir.mkdir(parents=True)
    sg_dir.mkdir(parents=True)

    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "version.py").write_text('version = "7.1.0"\n', encoding="utf-8")
    (sg_dir / "__init__.py").write_text("", encoding="utf-8")
    (sg_dir / "puma_driver.py").write_text(
        '''from enum import Enum

class Platform(Enum):
    ANDROID = "Android"
    IOS = "iOS"

class PumaDriver:
    def __init__(self, udid: str, app_package: str, **kwargs):
        pass

    def set_location(self, latitude: float, longitude: float, altitude: float = None, speed: float = None):
        pass
''',
        encoding="utf-8",
    )
    (pkg / "apps" / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "apps" / "android" / "__init__.py").write_text("", encoding="utf-8")
    (app_dir / "__init__.py").write_text("", encoding="utf-8")

    param_sig = "query: str" if drop_param else f"query: str, timeout: int = {default_override}, mode: TransportType = TransportType.CAR"
    extra_enum_line = f"\n    {enum_extra}" if enum_extra else ""
    extra_method_block = f"\n    {extra_method}\n" if extra_method else ""

    (app_dir / "sample_maps.py").write_text(
        f'''from enum import Enum

class TransportType(Enum):
    CAR = "car"
    BIKE = "bike"{extra_enum_line}

@supported_version("1.0")
class SampleMaps(StateGraph):
    def __init__(self, device_udid: str, **kwargs):
        pass

    @action(home_state)
    def search(self, {param_sig}):
        """Search for a place."""
        pass{extra_method_block}
''',
        encoding="utf-8",
    )
    return puma_repo


def _make_baseline_fixture() -> tuple[dict, list[dict[str, str]]]:
    inv = {
        "schema_version": 1,
        "enums": [
            {
                "enum_id": "puma.apps.android.sample_maps.sample_maps.TransportType",
                "name": "TransportType",
                "reviewed": True,
                "members": [
                    {"name": "CAR", "value": "'car'"},
                    {"name": "BIKE", "value": "'bike'"},
                ],
            },
            {
                "enum_id": "puma.state_graph.puma_driver.Platform",
                "name": "Platform",
                "reviewed": True,
                "members": [
                    {"name": "ANDROID", "value": "'Android'"},
                    {"name": "IOS", "value": "'iOS'"},
                ],
            },
        ],
        "operations": [
            {
                "operation_id": "android:sample_maps:search",
                "canvas_id": "sample_maps",
                "method": "search",
                "public_status": "state_graph_action",
                "canvas_status": "exposed_complete",
                "disposition": "covered",
                "disposition_rationale": "Covered.",
                "parameters": [
                    {"name": "query", "default_raw": "", "has_default": False},
                    {"name": "timeout", "default_raw": "10", "has_default": True},
                    {"name": "mode", "default_raw": "TransportType.CAR", "has_default": True},
                ],
            },
            {
                "operation_id": "driver:shared:set_location",
                "canvas_id": "driver",
                "method": "set_location",
                "public_status": "driver_method",
                "canvas_status": "missing_from_runner",
                "disposition": "unresolved",
                "disposition_rationale": "Driver API absent from runner.",
                "parameters": [
                    {"name": "latitude", "default_raw": "", "has_default": False},
                    {"name": "longitude", "default_raw": "", "has_default": False},
                    {"name": "altitude", "default_raw": "None", "has_default": True},
                    {"name": "speed", "default_raw": "None", "has_default": True},
                ],
            },
        ],
    }
    params = [
        {"operation_id": "android:sample_maps:search", "param_name": "query", "round_trip_status": "ok"},
        {"operation_id": "android:sample_maps:search", "param_name": "timeout", "round_trip_status": "ok"},
        {"operation_id": "android:sample_maps:search", "param_name": "mode", "round_trip_status": "ok"},
        {"operation_id": "driver:shared:set_location", "param_name": "latitude", "round_trip_status": "missing_driver_api"},
        {"operation_id": "driver:shared:set_location", "param_name": "longitude", "round_trip_status": "missing_driver_api"},
        {"operation_id": "driver:shared:set_location", "param_name": "altitude", "round_trip_status": "missing_driver_api"},
        {"operation_id": "driver:shared:set_location", "param_name": "speed", "round_trip_status": "missing_driver_api"},
    ]
    return inv, params


class TestParityGateSynthetic(unittest.TestCase):
    def setUp(self) -> None:
        self.inv, self.params = _make_baseline_fixture()
        self.canvas_defs = {
            "sample_maps": {
                "id": "sample_maps",
                "actions": [
                    {
                        "id": "search",
                        "fields": [
                            {"name": "query"},
                            {"name": "timeout"},
                            {"name": "mode"},
                        ],
                    }
                ],
            }
        }

    def test_baseline_passes_with_allow_unresolved_and_fails_strict(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _write_synthetic_puma_repo(Path(td))
            scan = scan_upstream_source(repo, compare_installed=False)
            res_allow = evaluate_parity_gate(
                scan, self.inv, self.params, canvas_defs=self.canvas_defs, allow_unresolved=True,
            )
            self.assertTrue(res_allow["ok"], res_allow["failures"])
            res_strict = evaluate_parity_gate(
                scan, self.inv, self.params, canvas_defs=self.canvas_defs, allow_unresolved=False,
            )
            self.assertFalse(res_strict["ok"])
            self.assertEqual(res_strict["summary"]["failure_counts_by_code"], {"unresolved_gap": 1})

    def test_detects_unmapped_upstream_method(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _write_synthetic_puma_repo(
                Path(td),
                extra_method="def new_public_action(self, target: str):\n        pass",
            )
            scan = scan_upstream_source(repo, compare_installed=False)
            res = evaluate_parity_gate(
                scan, self.inv, self.params, canvas_defs=self.canvas_defs, allow_unresolved=True,
            )
            self.assertFalse(res["ok"])
            codes = {f["code"] for f in res["failures"]}
            self.assertIn("unmapped_upstream_method", codes)

    def test_detects_lost_parameter(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _write_synthetic_puma_repo(Path(td))
            scan = scan_upstream_source(repo, compare_installed=False)
            inv_lost = copy.deepcopy(self.inv)
            inv_lost["operations"][0]["parameters"] = [
                p for p in inv_lost["operations"][0]["parameters"] if p["name"] != "timeout"
            ]
            res = evaluate_parity_gate(
                scan, inv_lost, self.params, canvas_defs=self.canvas_defs, allow_unresolved=True,
            )
            self.assertFalse(res["ok"])
            self.assertIn("lost_parameter", {f["code"] for f in res["failures"]})

    def test_detects_changed_default(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _write_synthetic_puma_repo(Path(td), default_override="30")
            scan = scan_upstream_source(repo, compare_installed=False)
            res = evaluate_parity_gate(
                scan, self.inv, self.params, canvas_defs=self.canvas_defs, allow_unresolved=True,
            )
            self.assertFalse(res["ok"])
            self.assertIn("changed_default", {f["code"] for f in res["failures"]})

    def test_detects_unreviewed_enum_member(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _write_synthetic_puma_repo(Path(td), enum_extra='WALK = "walk"')
            scan = scan_upstream_source(repo, compare_installed=False)
            res = evaluate_parity_gate(
                scan, self.inv, self.params, canvas_defs=self.canvas_defs, allow_unresolved=True,
            )
            self.assertFalse(res["ok"])
            self.assertIn("unreviewed_enum_member", {f["code"] for f in res["failures"]})

    def test_detects_silently_dropped_argument(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _write_synthetic_puma_repo(Path(td))
            scan = scan_upstream_source(repo, compare_installed=False)
            defs_dropped = copy.deepcopy(self.canvas_defs)
            defs_dropped["sample_maps"]["actions"][0]["fields"] = [
                f for f in defs_dropped["sample_maps"]["actions"][0]["fields"] if f["name"] != "mode"
            ]
            res = evaluate_parity_gate(
                scan, self.inv, self.params, canvas_defs=defs_dropped, allow_unresolved=True,
            )
            self.assertFalse(res["ok"])
            self.assertIn("silently_dropped_argument", {f["code"] for f in res["failures"]})

    def test_detects_unsupported_claim(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _write_synthetic_puma_repo(Path(td))
            scan = scan_upstream_source(repo, compare_installed=False)
            inv_bad = copy.deepcopy(self.inv)
            inv_bad["operations"][1]["canvas_status"] = "exposed_complete"
            inv_bad["operations"][1]["disposition"] = "covered"
            res = evaluate_parity_gate(
                scan, inv_bad, self.params, canvas_defs=self.canvas_defs, allow_unresolved=True,
            )
            self.assertFalse(res["ok"])
            self.assertIn("unsupported_claim", {f["code"] for f in res["failures"]})


class TestCommittedParityArtifacts(unittest.TestCase):
    def test_committed_artifacts_schema_and_counts(self) -> None:
        inv, params, workflows = load_committed_artifacts(DEFAULT_OUT_DIR)
        self.assertEqual(inv["pinned_upstream"]["py_file_count"], 94)
        self.assertEqual(inv["pinned_upstream"]["version"], "7.1.0")
        self.assertEqual(
            inv["pinned_upstream"]["missing_from_capability_register"],
            {"android": [], "ios": []},
        )
        self.assertEqual(inv["starter_csv_cross_check"]["missing_from_audit"], [])
        self.assertGreaterEqual(inv["denominators"]["raw_total_operations"], 500)
        self.assertGreater(inv["denominators"]["eligible_total_operations"], 150)
        self.assertTrue(params)
        self.assertTrue(workflows)

        with (DEFAULT_OUT_DIR / "PUMAPY_PARAMETER_MATRIX.csv").open("r", encoding="utf-8", newline="") as fh:
            reader = csv.reader(fh)
            self.assertEqual(tuple(next(reader)), PARAMETER_CSV_COLUMNS)
        with (DEFAULT_OUT_DIR / "PUMAPY_WORKFLOW_MATRIX.csv").open("r", encoding="utf-8", newline="") as fh:
            reader = csv.reader(fh)
            self.assertEqual(tuple(next(reader)), WORKFLOW_CSV_COLUMNS)

        op_ids = [op["operation_id"] for op in inv["operations"]]
        self.assertEqual(len(op_ids), len(set(op_ids)), "Duplicate operation_id detected.")
        for required_id in (
            "android:google_maps:start_route",
            "ios:ios_apple_maps:start_route",
            "driver:shared:set_location",
            "driver:shared:stop_route",
            "android:settings:_set_brightness",
            "android:slack:_send_picture",
        ):
            self.assertIn(required_id, op_ids)


class TestPinnedResearchRootParity(unittest.TestCase):
    def setUp(self) -> None:
        self.research_root = resolve_research_root()
        if not (self.research_root / "puma" / "puma").is_dir():
            self.skipTest("Pinned PUMA research source is not present in this environment.")

    def test_live_scan_matches_committed_inventory_with_allow_unresolved(self) -> None:
        import action_catalog
        inv, params, _wfs = load_committed_artifacts(DEFAULT_OUT_DIR)
        scan = scan_upstream_source(self.research_root / "puma", compare_installed=True)
        self.assertEqual(scan["py_file_count"], 94)
        canvas_defs = action_catalog.definitions(self.research_root)
        res = evaluate_parity_gate(
            scan, inv, params, canvas_defs=canvas_defs, allow_unresolved=True,
        )
        self.assertTrue(res["ok"], json.dumps(res["failures"][:10], indent=2))

    def test_strict_gate_flags_unresolved_pre_fix_gaps(self) -> None:
        import action_catalog
        inv, params, _wfs = load_committed_artifacts(DEFAULT_OUT_DIR)
        if inv["denominators"]["eligible_unresolved"] == 0:
            self.skipTest("All parity gaps are already resolved.")
        scan = scan_upstream_source(self.research_root / "puma", compare_installed=False)
        canvas_defs = action_catalog.definitions(self.research_root)
        res = evaluate_parity_gate(
            scan, inv, params, canvas_defs=canvas_defs, allow_unresolved=False,
        )
        self.assertFalse(res["ok"])
        self.assertEqual(
            res["summary"]["unresolved_entries"],
            inv["denominators"]["eligible_unresolved"],
        )

    def test_builder_matches_committed_denominators(self) -> None:
        committed_inv, _committed_params, _committed_wfs = load_committed_artifacts(DEFAULT_OUT_DIR)
        built_inv, _built_params, _built_wfs = build_parity_artifacts(
            self.research_root, compare_installed=True,
        )
        self.assertEqual(
            built_inv["denominators"]["raw_total_operations"],
            committed_inv["denominators"]["raw_total_operations"],
        )
        self.assertEqual(
            built_inv["denominators"]["eligible_total_operations"],
            committed_inv["denominators"]["eligible_total_operations"],
        )


if __name__ == "__main__":
    unittest.main()
