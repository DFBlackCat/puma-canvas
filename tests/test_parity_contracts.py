"""Parity contract suite for Operation PARITY (PUMA Canvas 0.9.0-rc.5).

Runs against the read-only pinned NFI PUMA staging checkout
(pinned upstream ``puma`` checkout via ``PUMA_RESEARCH_ROOT``, commit ``2692ddc896c624d12ea8f8c877948992375cb877``)
when present; skips cleanly when absent so the offline suite stays portable.

Covers:
- All 8 baseline Wave 1B parity contract tests (``test_01`` .. ``test_08``).
- Dynamically generated contract matrix over every app (24), action (233,
  encompassing all 207 audited eligible operations), parameter, and enum member
  in ``action_catalog.definitions(staging)``.
- Pairwise parameter combinations and ``compile_node_config`` lossless round-trips.
- Full end-to-end pipeline trace with mock upstream class spies asserting exact
  Python kwargs and types delivered by ``action_runner._execute()``.
- Backwards compatibility with legacy RC4/Observer-style scenario JSON.
- Built-in parity preset validation and normalization.
"""

from __future__ import annotations

import copy
import datetime as dt
import enum
import json
import logging
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import action_catalog  # noqa: E402
import action_runner  # noqa: E402
import scenario_engine  # noqa: E402
import workbench as wb  # noqa: E402
from puma_canvas.engine import compiler  # noqa: E402
from puma_canvas.parity import presets as parity_presets  # noqa: E402

PINNED_COMMIT = "2692ddc896c624d12ea8f8c877948992375cb877"
UNICODE_SAMPLE = "Caf\u00e9 \u2603 \u6771\u4eac"

EXPECTED_UNDECORATED_IOS_METHODS = (
    ("ios_app_store", "uninstall_app"),
    ("ios_apple_maps", "end_navigation"),
    ("ios_apple_maps", "start_route"),
    ("ios_apple_maps", "stop_route"),
    ("ios_whatsapp", "group_exists"),
    ("ios_whatsapp", "in_connected_call"),
    ("ios_whatsapp", "answer_call"),
    ("ios_whatsapp", "decline_call"),
)

EXPECTED_SHARED_LOCATION_METHODS = (
    "set_location",
    "reset_location",
    "start_route_with_points",
    "start_route_with_gpx",
    "start_route_with_queries",
    "update_route_speed",
    "is_route_finished",
    "wait_until_route_finished",
    "stop_route",
)

# Fields whose upstream contract or validator requires a structured string format
# rather than arbitrary Unicode prose.
_STRUCTURED_TEXT_FIELDS = {
    "url",
    "page_url",
    "bookmark_url",
    "gpx_file",
    "package",
    "package_name",
    "app_package",
    "bundle_id",
    "file_path",
    "path",
    "datetime",
    "date",
    "start",
    "end",
    "due",
    "time",
    "phone_number",
    "number",
}


def _find_staging_root() -> Path | None:
    env_root = os.environ.get("PUMA_RESEARCH_ROOT", "").strip()
    if not env_root:
        return None
    root = Path(env_root)
    if (root / "puma" / "puma" / "apps" / "ios").is_dir() and (root / "puma" / ".git").exists():
        return root
    return None


def _action_map(app_def: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {act["id"]: act for act in app_def.get("actions") or []}


def _field_map(act_def: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {fld["name"]: fld for fld in act_def.get("fields") or []}


def _choice_values(field_def: dict[str, Any]) -> set[str]:
    return {str(c["value"]) for c in (field_def.get("choices") or []) if isinstance(c, dict) and "value" in c}


def _bounds_config(app_id: str, action_id: str, arguments: dict[str, Any], *, driver_capability: bool = False) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "id": app_id,
        "steps": [{"action": action_id, "arguments": arguments}],
    }
    if driver_capability:
        cfg["driver_capability"] = True
    return cfg


def _valid_raw_for_field(app_id: str, action_id: str, fld: dict[str, Any], *, unicode_ok: bool = False) -> str:
    """Construct a valid non-default raw string input for any catalog field definition."""
    name = str(fld["name"])
    kind = str(fld.get("kind") or "text")
    fmt = str(fld.get("format") or "")
    choices = fld.get("choices") or []
    union = str(fld.get("union_accepts") or "")
    schema_kind = str(fld.get("json_schema_kind") or "")
    min_val = fld.get("minimum")
    max_val = fld.get("maximum")
    ex_min = fld.get("exclusive_minimum")

    if fmt == "gpx_file":
        return "routes/synthetic_parity.gpx"
    if fmt == "datetime":
        return "2026-12-31T10:15:30"
    if schema_kind == "waypoints":
        return json.dumps([
            {"latitude": 52.583, "longitude": -1.213, "altitude": 80.5},
            {"latitude": 52.282, "longitude": -1.584},
        ])
    if choices:
        vals = [str(c["value"]) for c in choices if isinstance(c, dict) and "value" in c]
        non_null = [v for v in vals if v.lower() not in {"null", "none"}]
        if non_null:
            # Prefer a non-default choice when multiple choices exist.
            default_clean = str(fld.get("default") or "").strip().strip("'\"")
            for v in non_null:
                if v != default_clean:
                    return v
            return non_null[0]
        return vals[0]
    if kind == "boolean":
        return "false" if str(fld.get("default") or "").strip().lower() == "true" else "true"
    if kind == "integer":
        if min_val is not None:
            cand = int(min_val)
            if ex_min is not None and cand <= int(ex_min):
                cand = int(ex_min) + 1
        elif ex_min is not None:
            cand = int(ex_min) + 1
        else:
            cand = 2
        if max_val is not None:
            cand = min(cand, int(max_val))
            if min_val is not None and cand == int(min_val) and int(max_val) > int(min_val):
                cand = int(min_val) + 1
        return str(cand)
    if kind == "number":
        if min_val is not None:
            cand = float(min_val)
            if max_val is not None and float(max_val) > cand:
                cand = min(float(max_val), cand + 0.25 if (float(max_val) - cand) >= 0.25 else (cand + float(max_val)) / 2.0)
        elif ex_min is not None:
            cand = float(ex_min) + 1.5
        else:
            cand = 1.5
        if max_val is not None:
            cand = min(cand, float(max_val))
        return repr(cand)
    if kind == "json":
        if union == "pos_int_or_pos_int_list":
            return "[1, 2]"
        if union in {"pos_int_or_str", "str_or_pos_int"}:
            return "2"
        if union == "str_or_str_list":
            return json.dumps(["Alice", UNICODE_SAMPLE] if unicode_ok else ["Alice", "Bob"])
        min_items = int(fld.get("min_items") or 1)
        items = [f"Contact {i}" for i in range(1, max(2, min_items) + 1)]
        if unicode_ok and items:
            items[-1] = UNICODE_SAMPLE
        return json.dumps(items, ensure_ascii=False)
    if kind == "url" or name in {"url", "page_url", "bookmark_url"}:
        return "https://example.invalid/parity?q=test"
    if name in {"package", "package_name", "app_package", "bundle_id"}:
        return "com.example.parity"
    if name in {"phone_number", "number"}:
        return "+441234567890"
    if name in {"file_path", "path"}:
        return "fixtures/parity.txt"
    if name in {"date"}:
        return "2026-12-31"
    if name in {"time"}:
        return "10:15"
    if unicode_ok and name not in _STRUCTURED_TEXT_FIELDS:
        return UNICODE_SAMPLE
    return "Parity Sample"


def _minimal_valid_inputs(app_id: str, act_def: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for fld in act_def.get("fields") or []:
        if fld.get("required"):
            out[fld["name"]] = _valid_raw_for_field(app_id, act_def["id"], fld)
    # Respect Snapchat mutual-destination contract when building baseline inputs.
    if app_id == "snapchat" and act_def["id"] == "send_snap":
        if not out.get("recipients") and out.get("my_story") != "true" and out.get("public_story") != "true":
            out["recipients"] = '["Alice"]'
    return out


def _make_fake_device_dict(platform: str, device_id: str = "dev-synth-1", serial: str = "SYNTH-CONTRACT-001") -> dict[str, Any]:
    return {
        "id": device_id,
        "serial": serial,
        "alias": "Synthetic Contract Phone",
        "details": {
            "platform": platform,
            "os_version": "18.2" if platform == "ios" else "15",
            "active_epoch_id": f"ep-{device_id}",
            "device_origin": "synthetic",
            "is_synthetic": True,
        },
    }


def _make_scenario_for_node(node: dict[str, Any], app_id: str, platform: str) -> dict[str, Any]:
    return {
        "id": "scn-parity-contract",
        "name": "Parity Contract Scenario",
        "revision": 1,
        "schema_version": 2,
        "research": str(_find_staging_root() or ""),
        "appium": "http://127.0.0.1:4723",
        "defaults": {
            "timeout_s": 60,
            "delay_before_ms": 0,
            "max_attempts": 1,
            "backoff_ms": 500,
            "on_failure": "stop",
            "capture_screenshot": False,
            "record_gtl": False,
            "require_app_version": False,
            "writes_authorized": False,
        },
        "app_profiles": {},
        "device_profiles": {},
        "phone_roles": [],
        "nodes": [node],
        "edges": [],
        "groups": [],
    }


@unittest.skipUnless(_find_staging_root() is not None, "Pinned NFI PUMA staging checkout absent")
class TestParityContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.staging_root = _find_staging_root()
        assert cls.staging_root is not None
        cls._orig_wb_research = wb.RESEARCH
        cls._orig_wb_data = wb.DATA
        cls._tmpdir = tempfile.TemporaryDirectory(prefix="puma-parity-gen-")
        wb.RESEARCH = cls.staging_root
        wb.DATA = Path(cls._tmpdir.name)
        from puma_canvas.engine import intervention as _int_mod
        import journal_store as _js_mod
        _int_mod.reset_schema_cache()
        _js_mod._reset_schema_cache()
        wb.setup()
        action_catalog.clear_cache()
        cls.defs = action_catalog.definitions(cls.staging_root)

    @classmethod
    def tearDownClass(cls) -> None:
        wb.RESEARCH = cls._orig_wb_research
        wb.DATA = cls._orig_wb_data
        from puma_canvas.engine import intervention as _int_mod
        import journal_store as _js_mod
        _int_mod.reset_schema_cache()
        _js_mod._reset_schema_cache()
        action_catalog.clear_cache()
        cls._tmpdir.cleanup()

    def test_01_ios_undecorated_public_methods_present(self) -> None:
        known_apps = sorted(self.defs)
        for app_id, method_name in EXPECTED_UNDECORATED_IOS_METHODS:
            with self.subTest(app_id=app_id, method=method_name):
                self.assertIn(app_id, known_apps, f"Missing iOS app definition '{app_id}'")
                actions = sorted(_action_map(self.defs[app_id]))
                self.assertIn(
                    method_name,
                    actions,
                    f"Missing undecorated iOS public method {app_id}.{method_name}",
                )

    def test_02_shared_puma_driver_location_and_route_methods_present(self) -> None:
        known_apps = sorted(self.defs)
        for app_id in ("device_location", "ios_device_location"):
            with self.subTest(app_id=app_id):
                self.assertIn(app_id, known_apps, f"Missing shared location capability app '{app_id}'")
                actions = sorted(_action_map(self.defs[app_id]))
                for method_name in EXPECTED_SHARED_LOCATION_METHODS:
                    with self.subTest(app_id=app_id, method=method_name):
                        self.assertIn(
                            method_name,
                            actions,
                            f"Missing shared PumaDriver method {app_id}.{method_name}",
                        )

    def test_03_ios_apple_maps_start_route_integer_speed_and_no_transit(self) -> None:
        app_def = self.defs["ios_apple_maps"]
        actions = _action_map(app_def)

        for nav_action in ("get_directions", "start_navigation"):
            with self.subTest(action=nav_action):
                self.assertIn(nav_action, actions)
                t_field = _field_map(actions[nav_action])["transport_type"]
                self.assertEqual(_choice_values(t_field), {"CAR", "WALK", "TRANSIT", "BIKE"})

        self.assertIn("start_route", sorted(actions), "ios_apple_maps.start_route is missing from catalog")
        start_route = actions["start_route"]
        flds = _field_map(start_route)

        self.assertEqual(flds["speed"]["kind"], "integer")
        self.assertEqual(_choice_values(flds["transport_type"]), {"CAR", "WALK", "BIKE"})
        self.assertNotIn("TRANSIT", _choice_values(flds["transport_type"]))

        with self.assertRaises(ValueError):
            action_catalog.validate_steps(
                app_def,
                [
                    {
                        "action": "start_route",
                        "inputs": {
                            "from_query": "Louvre, Paris",
                            "to_query": "Eiffel Tower, Paris",
                            "speed": "30.5",
                            "transport_type": "CAR",
                        },
                    }
                ],
            )
        self.assertTrue(
            action_runner._native_parameter_bounds_error(
                _bounds_config(
                    "ios_apple_maps",
                    "start_route",
                    {
                        "from_query": "Louvre, Paris",
                        "to_query": "Eiffel Tower, Paris",
                        "speed": 30.5,
                        "transport_type": "CAR",
                    },
                )
            ),
            "action_runner must reject non-integer speed=30.5 on ios_apple_maps.start_route",
        )

        with self.assertRaises(ValueError):
            action_catalog.validate_steps(
                app_def,
                [
                    {
                        "action": "start_route",
                        "inputs": {
                            "from_query": "Louvre, Paris",
                            "to_query": "Eiffel Tower, Paris",
                            "speed": "30",
                            "transport_type": "TRANSIT",
                        },
                    }
                ],
            )
        self.assertTrue(
            action_runner._native_parameter_bounds_error(
                _bounds_config(
                    "ios_apple_maps",
                    "start_route",
                    {
                        "from_query": "Louvre, Paris",
                        "to_query": "Eiffel Tower, Paris",
                        "speed": 30,
                        "transport_type": "TRANSIT",
                    },
                )
            ),
            "action_runner must reject TRANSIT on ios_apple_maps.start_route",
        )

    def test_04_telegram_create_group_auto_delete_constraints(self) -> None:
        for app_id in ("telegram", "telegram_web"):
            app_def = self.defs[app_id]
            for valid_raw in ("1", "2", "3"):
                with self.subTest(app_id=app_id, valid_auto_delete=valid_raw):
                    res = action_catalog.validate_steps(
                        app_def,
                        [{"action": "create_group", "inputs": {"group_name": "Parity Group", "auto_delete": valid_raw}}],
                    )
                    self.assertEqual(res[0]["arguments"]["auto_delete"], int(valid_raw))
            for invalid_raw in ("0", "4", "-1"):
                with self.subTest(app_id=app_id, invalid_auto_delete=invalid_raw):
                    with self.assertRaises(ValueError, msg=f"{app_id}.create_group accepted auto_delete={invalid_raw!r}"):
                        action_catalog.validate_steps(
                            app_def,
                            [{"action": "create_group", "inputs": {"group_name": "Parity Group", "auto_delete": invalid_raw}}],
                        )
            for invalid_val in (0, 4):
                with self.subTest(app_id=app_id, runner_invalid_auto_delete=invalid_val):
                    self.assertTrue(
                        action_runner._native_parameter_bounds_error(
                            _bounds_config(app_id, "create_group", {"group_name": "Parity Group", "auto_delete": invalid_val})
                        ),
                        f"action_runner must reject auto_delete={invalid_val!r} for {app_id}.create_group",
                    )

    def test_05_telegram_union_fields_accept_typed_valid_values(self) -> None:
        for app_id in ("telegram", "telegram_web"):
            app_def = self.defs[app_id]

            for raw_opt, expected in (("15 min", "15 min"), ("1 hour", "1 hour"), ("1", 1), ("2", 2)):
                with self.subTest(app_id=app_id, action="send_live_location", duration_option=raw_opt):
                    res = action_catalog.validate_steps(
                        app_def,
                        [
                            {
                                "action": "send_live_location",
                                "inputs": {"conversation": "Alice", "duration_option": raw_opt},
                            }
                        ],
                    )
                    self.assertEqual(res[0]["arguments"]["duration_option"], expected)

            for raw_idx, expected_idx in (("1", 1), ("[1, 2]", [1, 2])):
                with self.subTest(app_id=app_id, action="send_media_from_gallery", media_index=raw_idx):
                    res = action_catalog.validate_steps(
                        app_def,
                        [
                            {
                                "action": "send_media_from_gallery",
                                "inputs": {"conversation": "Alice", "media_index": raw_idx},
                            }
                        ],
                    )
                    self.assertEqual(res[0]["arguments"]["media_index"], expected_idx)

            for invalid_idx in ("0", "[]", "[1, 0]", '"abc"'):
                with self.subTest(app_id=app_id, action="send_media_from_gallery", invalid_media_index=invalid_idx):
                    with self.assertRaises(ValueError, msg=f"{app_id}.send_media_from_gallery accepted media_index={invalid_idx!r}"):
                        action_catalog.validate_steps(
                            app_def,
                            [
                                {
                                    "action": "send_media_from_gallery",
                                    "inputs": {"conversation": "Alice", "media_index": invalid_idx},
                                }
                            ],
                        )

            for raw_folder, expected_folder in (("Downloads", "Downloads"), ("2", 2)):
                with self.subTest(app_id=app_id, action="send_media_from_gallery", folder=raw_folder):
                    res = action_catalog.validate_steps(
                        app_def,
                        [
                            {
                                "action": "send_media_from_gallery",
                                "inputs": {"conversation": "Alice", "media_index": "1", "folder": raw_folder},
                            }
                        ],
                    )
                    self.assertEqual(res[0]["arguments"]["folder"], expected_folder)

    def test_06_snapchat_send_snap_mutual_exclusion_and_empty_target_rejection(self) -> None:
        app_def = self.defs["snapchat"]

        for label, inputs in (
            ("my_story_only", {"my_story": "true"}),
            ("public_story_only", {"public_story": "true"}),
            ("recipient_only", {"recipients": '["Alice"]'}),
        ):
            with self.subTest(valid_case=label):
                res = action_catalog.validate_steps(app_def, [{"action": "send_snap", "inputs": inputs}])
                self.assertEqual(res[0]["action"], "send_snap")

        with self.subTest(invalid_case="both_stories_true"):
            with self.assertRaises(ValueError, msg="snapchat.send_snap accepted my_story=True AND public_story=True"):
                action_catalog.validate_steps(
                    app_def,
                    [{"action": "send_snap", "inputs": {"my_story": "true", "public_story": "true"}}],
                )
        with self.subTest(runner_invalid_case="both_stories_true"):
            self.assertTrue(
                action_runner._native_parameter_bounds_error(
                    _bounds_config("snapchat", "send_snap", {"my_story": True, "public_story": True})
                ),
                "action_runner must reject my_story=True AND public_story=True on snapchat.send_snap",
            )

        for label, inputs in (
            ("neither_story_omitted_recipients", {"my_story": "false", "public_story": "false"}),
            ("neither_story_blank_recipients", {"my_story": "false", "public_story": "false", "recipients": ""}),
            ("neither_story_empty_list", {"my_story": "false", "public_story": "false", "recipients": "[]"}),
        ):
            with self.subTest(invalid_case=label):
                with self.assertRaises(ValueError, msg=f"snapchat.send_snap accepted {inputs!r}"):
                    action_catalog.validate_steps(app_def, [{"action": "send_snap", "inputs": inputs}])
        with self.subTest(runner_invalid_case="neither_story_empty_list"):
            self.assertTrue(
                action_runner._native_parameter_bounds_error(
                    _bounds_config("snapchat", "send_snap", {"my_story": False, "public_story": False, "recipients": []})
                ),
                "action_runner must reject empty recipients with both stories False on snapchat.send_snap",
            )

    def test_07_google_camera_front_camera_tri_state_preservation(self) -> None:
        app_def = self.defs["google_camera"]
        dispatched: list[tuple[str, dict[str, Any]]] = []

        class _FakeRemote:
            current_package = app_def["package"]
            current_activity = ".MainActivity"
            page_source = "<hierarchy/>"

            def quit(self) -> None:
                pass

        class _FakeDriver:
            def __init__(self) -> None:
                self.driver = _FakeRemote()

        class _SpyGoogleCamera:
            def __init__(self, device_udid: str, appium_server: str = "", **kwargs: Any) -> None:
                self.driver = _FakeDriver()
                self.states: list[Any] = []
                self.app_popups: list[Any] = []
                self.gtl_logger = logging.getLogger("test.parity.gcam")

            def take_picture(self, **kwargs: Any) -> None:
                dispatched.append(("take_picture", dict(kwargs)))

            def record_video(self, **kwargs: Any) -> None:
                dispatched.append(("record_video", dict(kwargs)))

        with tempfile.TemporaryDirectory(prefix="puma-parity-gcam-") as tmp:
            tmp_root = Path(tmp)
            for action_id, base_inputs in (
                ("take_picture", {}),
                ("record_video", {"duration": "5"}),
            ):
                for mode, extra in (
                    ("omitted", {}),
                    ("true", {"front_camera": "true"}),
                    ("false", {"front_camera": "false"}),
                ):
                    with self.subTest(action=action_id, front_camera=mode):
                        validated = action_catalog.validate_steps(
                            app_def,
                            [{"action": action_id, "inputs": {**base_inputs, **extra}}],
                        )[0]
                        rt_step = json.loads(json.dumps(validated))
                        cfg = {
                            "id": "google_camera",
                            "name": app_def["name"],
                            "package": app_def["package"],
                            "platform": "android",
                            "version": app_def["version"],
                            "commit": app_def["commit"],
                            "revision": 1,
                            "appium": "http://127.0.0.1:4723",
                            "research": str(self.staging_root),
                            "steps": [rt_step],
                            "policies": {"require_app_version": False},
                        }
                        rc = action_runner._execute(
                            cfg,
                            _SpyGoogleCamera,
                            {},
                            "SYNTH-GCAM-001",
                            tmp_root / f"{action_id}-{mode}",
                            app_def["version"],
                            "15",
                        )
                        self.assertEqual(rc, 0)
                        got_action, got_kwargs = dispatched[-1]
                        self.assertEqual(got_action, action_id)
                        if mode == "omitted":
                            self.assertNotIn("front_camera", got_kwargs)
                        elif mode == "true":
                            self.assertIn("front_camera", got_kwargs)
                            self.assertIs(got_kwargs["front_camera"], True)
                        else:
                            self.assertIn("front_camera", got_kwargs)
                            self.assertIs(got_kwargs["front_camera"], False)

    def test_08_open_camera_parameters_preserved_through_json_roundtrip(self) -> None:
        app_def = self.defs["open_camera"]

        class _SigOpenCamera:
            def take_picture(self, front_camera: bool = False, zoom_amount: float = 0.0) -> None:
                pass

            def take_video(self, duration: int, front_camera: bool = False, zoom_amount: float = 0.0) -> None:
                pass

        for action_id, base_inputs in (
            ("take_picture", {}),
            ("take_video", {"duration": "5"}),
        ):
            for fc_raw, fc_expected in ((None, None), ("true", True), ("false", False)):
                for zoom_raw, zoom_expected in (("0.0", 0.0), ("0.5", 0.5), ("1.0", 1.0)):
                    inputs = dict(base_inputs)
                    if fc_raw is not None:
                        inputs["front_camera"] = fc_raw
                    inputs["zoom_amount"] = zoom_raw
                    with self.subTest(action=action_id, front_camera=fc_raw, zoom_amount=zoom_raw):
                        validated = action_catalog.validate_steps(
                            app_def,
                            [{"action": action_id, "inputs": inputs}],
                        )[0]
                        rt_step = json.loads(json.dumps(validated))
                        args = rt_step["arguments"]

                        if action_id == "take_video":
                            self.assertIn("duration", args)
                            self.assertIs(type(args["duration"]), int)
                            self.assertEqual(args["duration"], 5)

                        if fc_expected is None:
                            self.assertNotIn("front_camera", args)
                        else:
                            self.assertIn("front_camera", args)
                            self.assertIs(args["front_camera"], fc_expected)

                        self.assertIn("zoom_amount", args)
                        self.assertIs(type(args["zoom_amount"]), float)
                        self.assertEqual(args["zoom_amount"], zoom_expected)

                        self.assertEqual(
                            action_runner._native_parameter_bounds_error(
                                _bounds_config("open_camera", action_id, args)
                            ),
                            "",
                        )
                        action_runner._bind_action_signature(_SigOpenCamera, rt_step)


@unittest.skipUnless(_find_staging_root() is not None, "Pinned NFI PUMA staging checkout absent")
class TestParityGeneratedContracts(unittest.TestCase):
    """Dynamically generated contract, pairwise, invocation-spy, compat, and preset tests."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.staging_root = _find_staging_root()
        assert cls.staging_root is not None
        cls._orig_wb_research = wb.RESEARCH
        cls._orig_wb_data = wb.DATA
        cls._tmpdir = tempfile.TemporaryDirectory(prefix="puma-parity-gen-")
        wb.RESEARCH = cls.staging_root
        wb.DATA = Path(cls._tmpdir.name)
        from puma_canvas.engine import intervention as _int_mod
        import journal_store as _js_mod
        _int_mod.reset_schema_cache()
        _js_mod._reset_schema_cache()
        wb.setup()
        action_catalog.clear_cache()
        cls.defs = action_catalog.definitions(cls.staging_root)

    @classmethod
    def tearDownClass(cls) -> None:
        wb.RESEARCH = cls._orig_wb_research
        wb.DATA = cls._orig_wb_data
        from puma_canvas.engine import intervention as _int_mod
        import journal_store as _js_mod
        _int_mod.reset_schema_cache()
        _js_mod._reset_schema_cache()
        action_catalog.clear_cache()
        cls._tmpdir.cleanup()

    def test_09_all_operations_parameters_and_enums_contract_matrix(self) -> None:
        # Cross-check against committed inventory so all 207 eligible operations are covered.
        inv_path = REPO_ROOT / "docs" / "parity" / "PUMAPY_API_INVENTORY.json"
        self.assertTrue(inv_path.is_file(), "Missing docs/parity/PUMAPY_API_INVENTORY.json")
        inv = json.loads(inv_path.read_text(encoding="utf-8"))
        self.assertEqual(inv["denominators"]["eligible_total_operations"], 207)
        self.assertEqual(len(self.defs), 24, f"Expected 24 catalog apps (22 apps + 2 location), got {sorted(self.defs)}")

        eligible_checked = 0
        for op in inv["operations"]:
            dc = op.get("denominator_class")
            if dc in {
                "eligible_app_action",
                "eligible_verification_predicate",
            }:
                app_id = str(op.get("canvas_id") or "")
                act_id = str(op.get("method") or "")
                self.assertIn(app_id, self.defs, f"Eligible op app missing from definitions: {op}")
                self.assertIn(act_id, _action_map(self.defs[app_id]), f"Eligible op missing from definitions: {app_id}.{act_id}")
                eligible_checked += 1
            elif dc == "eligible_driver_location_route":
                act_id = str(op.get("method") or "")
                for loc_app in ("device_location", "ios_device_location"):
                    self.assertIn(act_id, _action_map(self.defs[loc_app]), f"Missing driver op {loc_app}.{act_id}")
                eligible_checked += 1
        self.assertEqual(eligible_checked, 207)  # 184 app actions + 14 predicates + 9 driver ops = 207

        total_actions = 0
        total_fields = 0
        total_enums = 0
        for app_id, app_def in sorted(self.defs.items()):
            is_driver_cap = bool(app_def.get("driver_capability"))
            for act_def in app_def.get("actions") or []:
                total_actions += 1
                action_id = act_def["id"]
                base_inputs = _minimal_valid_inputs(app_id, act_def)

                # Minimal required inputs must always validate cleanly and pass bounds checks.
                with self.subTest(app=app_id, action=action_id, case="minimal_required"):
                    validated = action_catalog.validate_steps(app_def, [{"action": action_id, "inputs": base_inputs}])[0]
                    self.assertEqual(validated["action"], action_id)
                    err = action_runner._native_parameter_bounds_error(
                        _bounds_config(app_id, action_id, validated["arguments"], driver_capability=is_driver_cap)
                    )
                    self.assertEqual(err, "", f"{app_id}.{action_id} minimal bounds error: {err}")
                    # Verify omitted optional fields are not fabricated as keys.
                    for fld in act_def.get("fields") or []:
                        if not fld.get("required") and fld["name"] not in base_inputs:
                            self.assertNotIn(fld["name"], validated["arguments"])

                for fld in act_def.get("fields") or []:
                    total_fields += 1
                    fname = fld["name"]
                    kind = str(fld.get("kind") or "text")
                    choices = fld.get("choices") or []
                    fmt = str(fld.get("format") or "")
                    min_val = fld.get("minimum")
                    max_val = fld.get("maximum")
                    ex_min = fld.get("exclusive_minimum")
                    nullable = bool(fld.get("nullable"))
                    schema_kind = str(fld.get("json_schema_kind") or "")
                    min_items = fld.get("min_items")

                    # Valid non-default (and Unicode where allowed).
                    valid_raw = _valid_raw_for_field(app_id, action_id, fld, unicode_ok=True)
                    inputs = dict(base_inputs)
                    inputs[fname] = valid_raw
                    if app_id == "snapchat" and action_id == "send_snap":
                        if fname == "my_story" and valid_raw == "true":
                            inputs.pop("public_story", None)
                        elif fname == "public_story" and valid_raw == "true":
                            inputs.pop("my_story", None)
                        elif fname in {"my_story", "public_story"} and valid_raw == "false":
                            inputs["recipients"] = '["Alice"]'
                    with self.subTest(app=app_id, action=action_id, field=fname, case="valid_unicode_or_nondefault"):
                        step = action_catalog.validate_steps(app_def, [{"action": action_id, "inputs": inputs}])[0]
                        rt = json.loads(json.dumps(step))
                        self.assertIn(fname, rt["arguments"])
                        if kind == "text" and fmt not in {"gpx_file", "datetime"} and not choices and fname not in _STRUCTURED_TEXT_FIELDS:
                            self.assertEqual(rt["arguments"][fname], UNICODE_SAMPLE)
                        self.assertEqual(
                            action_runner._native_parameter_bounds_error(
                                _bounds_config(app_id, action_id, rt["arguments"], driver_capability=is_driver_cap)
                            ),
                            "",
                        )

                    # Nullable explicit null vs omitted.
                    if nullable and not fld.get("required"):
                        with self.subTest(app=app_id, action=action_id, field=fname, case="explicit_null"):
                            null_inputs = dict(base_inputs)
                            null_inputs[fname] = "null"
                            step_null = action_catalog.validate_steps(app_def, [{"action": action_id, "inputs": null_inputs}])[0]
                            self.assertIn(fname, step_null["arguments"])
                            self.assertIsNone(step_null["arguments"][fname])

                    # Every enum/choice member accepted and invalid member rejected.
                    if kind == "choice" or choices:
                        for ch in choices:
                            total_enums += 1
                            cval = str(ch["value"])
                            c_inputs = dict(base_inputs)
                            c_inputs[fname] = cval
                            with self.subTest(app=app_id, action=action_id, field=fname, choice=cval):
                                step_c = action_catalog.validate_steps(app_def, [{"action": action_id, "inputs": c_inputs}])[0]
                                self.assertEqual(
                                    action_runner._native_parameter_bounds_error(
                                        _bounds_config(app_id, action_id, step_c["arguments"], driver_capability=is_driver_cap)
                                    ),
                                    "",
                                )
                        with self.subTest(app=app_id, action=action_id, field=fname, choice="INVALID"):
                            bad_inputs = dict(base_inputs)
                            bad_inputs[fname] = "__INVALID_ENUM_MEMBER__"
                            with self.assertRaises(ValueError):
                                action_catalog.validate_steps(app_def, [{"action": action_id, "inputs": bad_inputs}])
                        continue

                    # Boolean values and invalid token rejection.
                    if kind == "boolean":
                        for raw_b, exp_b in (("true", True), ("false", False)):
                            b_inputs = dict(base_inputs)
                            b_inputs[fname] = raw_b
                            if app_id == "snapchat" and action_id == "send_snap":
                                if fname == "my_story" and exp_b:
                                    b_inputs.pop("public_story", None)
                                elif fname == "public_story" and exp_b:
                                    b_inputs.pop("my_story", None)
                                elif not exp_b:
                                    b_inputs["recipients"] = '["Alice"]'
                            with self.subTest(app=app_id, action=action_id, field=fname, bool_val=raw_b):
                                step_b = action_catalog.validate_steps(app_def, [{"action": action_id, "inputs": b_inputs}])[0]
                                self.assertIs(step_b["arguments"][fname], exp_b)
                        with self.subTest(app=app_id, action=action_id, field=fname, bool_val="maybe"):
                            bad_b = dict(base_inputs)
                            bad_b[fname] = "maybe"
                            with self.assertRaises(ValueError):
                                action_catalog.validate_steps(app_def, [{"action": action_id, "inputs": bad_b}])

                    # Integer/number boundary checks.
                    if kind in {"integer", "number"}:
                        if min_val is not None:
                            min_raw = str(int(min_val)) if kind == "integer" else repr(float(min_val))
                            with self.subTest(app=app_id, action=action_id, field=fname, bound="exact_min"):
                                m_in = dict(base_inputs)
                                m_in[fname] = min_raw
                                step_m = action_catalog.validate_steps(app_def, [{"action": action_id, "inputs": m_in}])[0]
                                self.assertEqual(step_m["arguments"][fname], int(min_val) if kind == "integer" else float(min_val))
                                if kind == "integer":
                                    self.assertIs(type(step_m["arguments"][fname]), int)
                                else:
                                    self.assertIsInstance(step_m["arguments"][fname], (int, float))
                            below_raw = str(int(min_val) - 1) if kind == "integer" else repr(float(min_val) - 0.1)
                            with self.subTest(app=app_id, action=action_id, field=fname, bound="below_min"):
                                bad_in = dict(base_inputs)
                                bad_in[fname] = below_raw
                                with self.assertRaises(ValueError):
                                    action_catalog.validate_steps(app_def, [{"action": action_id, "inputs": bad_in}])
                        if ex_min is not None:
                            eq_raw = str(int(ex_min)) if kind == "integer" else repr(float(ex_min))
                            with self.subTest(app=app_id, action=action_id, field=fname, bound="eq_exclusive_min"):
                                bad_in = dict(base_inputs)
                                bad_in[fname] = eq_raw
                                with self.assertRaises(ValueError):
                                    action_catalog.validate_steps(app_def, [{"action": action_id, "inputs": bad_in}])
                        if max_val is not None:
                            max_raw = str(int(max_val)) if kind == "integer" else repr(float(max_val))
                            with self.subTest(app=app_id, action=action_id, field=fname, bound="exact_max"):
                                mx_in = dict(base_inputs)
                                mx_in[fname] = max_raw
                                step_mx = action_catalog.validate_steps(app_def, [{"action": action_id, "inputs": mx_in}])[0]
                                self.assertEqual(step_mx["arguments"][fname], int(max_val) if kind == "integer" else float(max_val))
                            above_raw = str(int(max_val) + 1) if kind == "integer" else repr(float(max_val) + 0.1)
                            with self.subTest(app=app_id, action=action_id, field=fname, bound="above_max"):
                                bad_in = dict(base_inputs)
                                bad_in[fname] = above_raw
                                with self.assertRaises(ValueError):
                                    action_catalog.validate_steps(app_def, [{"action": action_id, "inputs": bad_in}])

                    # Waypoint coordinate boundaries.
                    if schema_kind == "waypoints":
                        for label, raw_pts in (
                            ("boundary_coords", json.dumps([[-90.0, -180.0], [90.0, 180.0, 100.0]])),
                            ("dict_coords", json.dumps([{"latitude": 0.0, "longitude": 0.0}, {"latitude": 52.5, "longitude": -1.2}])),
                        ):
                            with self.subTest(app=app_id, action=action_id, field=fname, waypoints=label):
                                wp_in = dict(base_inputs)
                                wp_in[fname] = raw_pts
                                action_catalog.validate_steps(app_def, [{"action": action_id, "inputs": wp_in}])
                        for label, bad_pts in (
                            ("single_point", json.dumps([[52.5, -1.2]])),
                            ("lat_too_high", json.dumps([[90.1, 0.0], [52.5, -1.2]])),
                            ("lat_too_low", json.dumps([[-90.1, 0.0], [52.5, -1.2]])),
                            ("lon_too_high", json.dumps([[0.0, 180.1], [52.5, -1.2]])),
                            ("lon_too_low", json.dumps([[0.0, -180.1], [52.5, -1.2]])),
                        ):
                            with self.subTest(app=app_id, action=action_id, field=fname, invalid_waypoints=label):
                                bad_in = dict(base_inputs)
                                bad_in[fname] = bad_pts
                                with self.assertRaises(ValueError):
                                    action_catalog.validate_steps(app_def, [{"action": action_id, "inputs": bad_in}])

                    # GPX file format rejections.
                    if fmt == "gpx_file":
                        for bad_gpx in ("", "route.txt", "/.gpx", ".gpx"):
                            with self.subTest(app=app_id, action=action_id, field=fname, invalid_gpx=bad_gpx):
                                bad_in = dict(base_inputs)
                                bad_in[fname] = bad_gpx
                                with self.assertRaises(ValueError):
                                    action_catalog.validate_steps(app_def, [{"action": action_id, "inputs": bad_in}])

                    # Datetime format rejections.
                    if fmt == "datetime":
                        with self.subTest(app=app_id, action=action_id, field=fname, invalid_dt="not-a-date"):
                            bad_in = dict(base_inputs)
                            bad_in[fname] = "not-a-date"
                            with self.assertRaises(ValueError):
                                action_catalog.validate_steps(app_def, [{"action": action_id, "inputs": bad_in}])

                    # min_items list rejection.
                    if min_items and int(min_items) >= 1 and kind == "json":
                        short_list = json.dumps(["OnlyOne"] * (int(min_items) - 1))
                        with self.subTest(app=app_id, action=action_id, field=fname, invalid_min_items=min_items):
                            bad_in = dict(base_inputs)
                            bad_in[fname] = short_list
                            with self.assertRaises(ValueError):
                                action_catalog.validate_steps(app_def, [{"action": action_id, "inputs": bad_in}])

        self.assertGreaterEqual(total_actions, 233)
        self.assertGreater(total_fields, 200)
        self.assertGreater(total_enums, 20)

    def test_10_pairwise_combinations_and_compile_node_config_roundtrip(self) -> None:
        # 1. open_camera pairwise + out-of-range rejections.
        oc_def = self.defs["open_camera"]
        for action_id in ("take_picture", "take_video"):
            durations = ("1", "5") if action_id == "take_video" else (None,)
            for dur in durations:
                for fc in (None, "true", "false"):
                    for zoom in ("0.0", "0.5", "1.0"):
                        inputs: dict[str, str] = {"zoom_amount": zoom}
                        if dur is not None:
                            inputs["duration"] = dur
                        if fc is not None:
                            inputs["front_camera"] = fc
                        with self.subTest(open_camera=action_id, duration=dur, front_camera=fc, zoom=zoom):
                            step = action_catalog.validate_steps(oc_def, [{"action": action_id, "inputs": inputs}])[0]
                            self.assertEqual(step["arguments"]["zoom_amount"], float(zoom))
                            if fc is None:
                                self.assertNotIn("front_camera", step["arguments"])
                            else:
                                self.assertIs(step["arguments"]["front_camera"], fc == "true")
            for bad_zoom in ("-0.1", "1.1"):
                with self.subTest(open_camera=action_id, bad_zoom=bad_zoom):
                    bad_in = {"zoom_amount": bad_zoom}
                    if action_id == "take_video":
                        bad_in["duration"] = "5"
                    with self.assertRaises(ValueError):
                        action_catalog.validate_steps(oc_def, [{"action": action_id, "inputs": bad_in}])

        # 2. google_camera tri-state + null + duration bounds.
        gc_def = self.defs["google_camera"]
        for mode, exp in ((None, "<absent>"), ("true", True), ("false", False), ("null", None)):
            inputs = {} if mode is None else {"front_camera": mode}
            with self.subTest(google_camera="take_picture", mode=mode):
                step = action_catalog.validate_steps(gc_def, [{"action": "take_picture", "inputs": inputs}])[0]
                if exp == "<absent>":
                    self.assertNotIn("front_camera", step["arguments"])
                elif exp is None:
                    self.assertIn("front_camera", step["arguments"])
                    self.assertIsNone(step["arguments"]["front_camera"])
                else:
                    self.assertIs(step["arguments"]["front_camera"], exp)
        with self.assertRaises(ValueError):
            action_catalog.validate_steps(gc_def, [{"action": "record_video", "inputs": {"duration": "0"}}])

        # 3. whatsapp / ios_whatsapp send_broadcast min_items=2 matching upstream whatsapp.py:218.
        for wa_id in ("whatsapp", "ios_whatsapp"):
            wa_def = self.defs[wa_id]
            for bad_rx in ("[]", '["OnlyOne"]'):
                with self.subTest(app=wa_id, bad_receivers=bad_rx):
                    with self.assertRaises(ValueError):
                        action_catalog.validate_steps(
                            wa_def,
                            [{"action": "send_broadcast", "inputs": {"receivers": bad_rx, "broadcast_text": "Hi"}}],
                        )
            for good_rx in ('["Alice", "Bob"]', json.dumps(["Alice", UNICODE_SAMPLE, "Charlie"])):
                with self.subTest(app=wa_id, good_receivers=good_rx):
                    res = action_catalog.validate_steps(
                        wa_def,
                        [{"action": "send_broadcast", "inputs": {"receivers": good_rx, "broadcast_text": UNICODE_SAMPLE}}],
                    )[0]
                    self.assertGreaterEqual(len(res["arguments"]["receivers"]), 2)
                    self.assertEqual(res["arguments"]["broadcast_text"], UNICODE_SAMPLE)

        # 4. device_location.start_route_with_points lossless compile_node_config round-trip.
        pts = [{"latitude": 52.583, "longitude": -1.213}, {"latitude": 52.282, "longitude": -1.584, "altitude": 95.5}]
        for loc_app, plat in (("device_location", "android"), ("ios_device_location", "ios")):
            with self.subTest(app=loc_app, action="start_route_with_points"):
                dev = _make_fake_device_dict(plat, device_id=f"dev-{plat}")
                node = {
                    "id": "n-pts",
                    "kind": "action",
                    "app_id": loc_app,
                    "action_id": "start_route_with_points",
                    "label": "Start route with points",
                    "device_id": dev["id"],
                    "inputs": {
                        "points": copy.deepcopy(pts),
                        "speed": 30.0,
                        "variance_absolute": 2.5,
                        "variance_relative": 0.1,
                    },
                    "session_inputs": {},
                    "timing": {"delay_before_ms": 0, "timeout_s": 60},
                    "preconditions": {"require_app_version": False, "require_logged_in": False},
                    "assertions": {"check": "manual", "target": "", "expected": "Route started"},
                    "retry": {"max_attempts": 1, "backoff_ms": 500},
                    "repeat": {"count": 1, "delay_ms": 0},
                    "on_failure": "stop",
                    "ground_truth": {"capture_screenshot": False, "record_gtl": False, "tag": ""},
                }
                scn = _make_scenario_for_node(node, loc_app, plat)
                compiled = compiler.compile_node_config(node, scn, {dev["id"]: dev}, 1)
                rt_compiled = json.loads(json.dumps(compiled))
                self.assertEqual(
                    action_runner._native_parameter_bounds_error(rt_compiled),
                    "",
                    f"Bounds check rejected compiled {loc_app}.start_route_with_points",
                )
                step_out = action_runner._coerce_driver_arguments(rt_compiled, object, rt_compiled["steps"][0])
                coerced_pts = step_out["arguments"]["points"]
                self.assertEqual(len(coerced_pts), 2)
                self.assertAlmostEqual(coerced_pts[0].latitude, 52.583, places=5)
                self.assertAlmostEqual(coerced_pts[0].longitude, -1.213, places=5)
                self.assertAlmostEqual(coerced_pts[1].latitude, 52.282, places=5)
                self.assertAlmostEqual(coerced_pts[1].longitude, -1.584, places=5)
                self.assertAlmostEqual(coerced_pts[1].altitude, 95.5, places=5)

    def test_11_full_pipeline_upstream_invocation_spy(self) -> None:
        class _TransportType(enum.Enum):
            CAR = "car"
            WALK = "walk"
            BIKE = "bike"
            TRANSIT = "transit"

        class _FakeRemote:
            current_package = "com.example.parity"
            current_activity = ".MainActivity"
            page_source = "<hierarchy/>"

            def quit(self) -> None:
                pass

        class _FakeDriver:
            def __init__(self) -> None:
                self.driver = _FakeRemote()

            def is_route_finished(self) -> bool:
                return True

        dispatched: list[tuple[str, str, dict[str, Any]]] = []

        def _make_spy(label: str, methods: dict[str, Any]):
            class _Spy:
                def __init__(self, device_udid: str, appium_server: str = "", **kwargs: Any) -> None:
                    self.driver = _FakeDriver()
                    self.states: list[Any] = []
                    self.app_popups: list[Any] = []
                    self.gtl_logger = logging.getLogger(f"test.parity.spy.{label}")

            for m_name, m_fn in methods.items():
                setattr(_Spy, m_name, m_fn)
            return _Spy

        def _rec(tag: str, act: str):
            def _fn(self, *args: Any, **kwargs: Any) -> None:
                if args:
                    raise AssertionError(f"Expected kwargs only on {tag}.{act}, got positional args={args!r}")
                dispatched.append((tag, act, dict(kwargs)))
            return _fn

        # Build typed spy signatures mirroring upstream NFI PUMA classes.
        def _am_start_route(self, from_query: str, to_query: str, speed: int, transport_type: _TransportType = _TransportType.CAR) -> None:
            dispatched.append(("ios_apple_maps", "start_route", {"from_query": from_query, "to_query": to_query, "speed": speed, "transport_type": transport_type}))

        def _gm_start_route(self, from_query: str, to_query: str, speed: float, transport_type: _TransportType = _TransportType.CAR) -> None:
            dispatched.append(("google_maps", "start_route", {"from_query": from_query, "to_query": to_query, "speed": speed, "transport_type": transport_type}))

        def _cal_add_event(self, title: str, start: dt.datetime, end: dt.datetime = None, location: str = None, all_day: bool = False) -> None:
            dispatched.append(("ios_calendar", "add_event", {"title": title, "start": start, "end": end, "location": location, "all_day": all_day}))

        def _oc_take_picture(self, front_camera: bool = False, zoom_amount: float = 0.0) -> None:
            dispatched.append(("open_camera", "take_picture", {"front_camera": front_camera, "zoom_amount": zoom_amount}))

        def _gc_take_picture(self, front_camera: bool = None) -> None:
            dispatched.append(("google_camera", "take_picture", {"front_camera": front_camera}))

        def _gc_take_picture_kwonly(self, **kwargs: Any) -> None:
            dispatched.append(("google_camera", "take_picture", dict(kwargs)))

        def _tg_create_group(self, group_name: str, members: list[str] = None, auto_delete: int = None) -> None:
            dispatched.append(("telegram", "create_group", {"group_name": group_name, "members": members, "auto_delete": auto_delete}))

        def _tg_live_loc(self, conversation: str, duration_option=1) -> None:
            dispatched.append(("telegram", "send_live_location", {"conversation": conversation, "duration_option": duration_option}))

        def _tg_gallery(self, conversation: str, media_index, folder=None) -> None:
            dispatched.append(("telegram", "send_media_from_gallery", {"conversation": conversation, "media_index": media_index, "folder": folder}))

        def _wa_broadcast(self, receivers: list[str], broadcast_text: str) -> None:
            dispatched.append(("whatsapp", "send_broadcast", {"receivers": receivers, "broadcast_text": broadcast_text}))

        def _dl_set_location(self, latitude: float, longitude: float, altitude: float = None, speed: float = None) -> None:
            dispatched.append(("driver", "set_location", {"latitude": latitude, "longitude": longitude, "altitude": altitude, "speed": speed}))

        def _dl_start_pts(self, points, speed: float, variance_absolute: float = 0, variance_relative: float = 0.0) -> None:
            dispatched.append(("driver", "start_route_with_points", {"points": points, "speed": speed, "variance_absolute": variance_absolute, "variance_relative": variance_relative}))

        def _dl_start_queries(self, from_query: str, to_query: str, transport_mode: str, speed: float, variance_absolute: float = 0, variance_relative: float = 0.0) -> None:
            dispatched.append(("driver", "start_route_with_queries", {"from_query": from_query, "to_query": to_query, "transport_mode": transport_mode, "speed": speed, "variance_absolute": variance_absolute, "variance_relative": variance_relative}))

        def _ios_uninstall(self, bundle_id: str) -> None:
            dispatched.append(("ios_app_store", "uninstall_app", {"bundle_id": bundle_id}))

        def _ios_wa_answer(self, timeout: int = 0) -> None:
            dispatched.append(("ios_whatsapp", "answer_call", {"timeout": timeout}))

        cases: list[tuple[str, str, dict[str, Any], type, Any]] = [
            ("open_camera", "take_picture", {"front_camera": "false", "zoom_amount": "0.5"}, _make_spy("oc", {"take_picture": _oc_take_picture}), lambda kw: self.assertIs(kw["front_camera"], False) or self.assertEqual(kw["zoom_amount"], 0.5)),
            ("google_camera", "take_picture", {}, _make_spy("gc", {"take_picture": _gc_take_picture_kwonly}), lambda kw: self.assertNotIn("front_camera", kw)),
            ("google_camera", "take_picture", {"front_camera": "null"}, _make_spy("gc_null", {"take_picture": _gc_take_picture}), lambda kw: self.assertIsNone(kw["front_camera"])),
            ("ios_apple_maps", "start_route", {"from_query": "Enderby", "to_query": "Warwick", "speed": "30", "transport_type": "WALK"}, _make_spy("am", {"start_route": _am_start_route}), lambda kw: (self.assertIs(type(kw["speed"]), int), self.assertEqual(kw["speed"], 30), self.assertIs(kw["transport_type"], _TransportType.WALK))),
            ("google_maps", "start_route", {"from_query": "Enderby", "to_query": "Warwick", "speed": "0", "transport_type": "BIKE"}, _make_spy("gm", {"start_route": _gm_start_route}), lambda kw: (self.assertEqual(kw["speed"], 0), self.assertIs(kw["transport_type"], _TransportType.BIKE))),
            ("telegram", "create_group", {"group_name": UNICODE_SAMPLE, "auto_delete": "2"}, _make_spy("tg1", {"create_group": _tg_create_group}), lambda kw: (self.assertEqual(kw["group_name"], UNICODE_SAMPLE), self.assertIs(type(kw["auto_delete"]), int), self.assertEqual(kw["auto_delete"], 2))),
            ("telegram", "send_live_location", {"conversation": "Alice", "duration_option": "15 min"}, _make_spy("tg2", {"send_live_location": _tg_live_loc}), lambda kw: self.assertEqual(kw["duration_option"], "15 min")),
            ("telegram", "send_media_from_gallery", {"conversation": "Alice", "media_index": "[1, 3]", "folder": "2"}, _make_spy("tg3", {"send_media_from_gallery": _tg_gallery}), lambda kw: (self.assertEqual(kw["media_index"], [1, 3]), self.assertIs(type(kw["folder"]), int), self.assertEqual(kw["folder"], 2))),
            ("whatsapp", "send_broadcast", {"receivers": json.dumps(["Alice", UNICODE_SAMPLE]), "broadcast_text": UNICODE_SAMPLE}, _make_spy("wa", {"send_broadcast": _wa_broadcast}), lambda kw: (self.assertEqual(kw["receivers"], ["Alice", UNICODE_SAMPLE]), self.assertEqual(kw["broadcast_text"], UNICODE_SAMPLE))),
            ("device_location", "set_location", {"latitude": "-90.0", "longitude": "180.0", "altitude": "null", "speed": "0.0"}, _make_spy("dl1", {"set_location": _dl_set_location}), lambda kw: (self.assertEqual(kw["latitude"], -90.0), self.assertEqual(kw["longitude"], 180.0), self.assertIsNone(kw["altitude"]), self.assertEqual(kw["speed"], 0.0))),
            ("device_location", "start_route_with_points", {"points": json.dumps([{"latitude": 52.583, "longitude": -1.213}, {"latitude": 52.282, "longitude": -1.584}]), "speed": "30"}, _make_spy("dl2", {"start_route_with_points": _dl_start_pts}), lambda kw: (self.assertEqual(len(kw["points"]), 2), self.assertAlmostEqual(kw["points"][0].latitude, 52.583, places=5), self.assertAlmostEqual(kw["points"][1].longitude, -1.584, places=5))),
            ("device_location", "start_route_with_queries", {"from_query": "Enderby", "to_query": "Warwick", "transport_mode": "foot", "speed": "5", "variance_relative": "0.25"}, _make_spy("dl3", {"start_route_with_queries": _dl_start_queries}), lambda kw: (self.assertEqual(kw["transport_mode"], "foot"), self.assertEqual(kw["variance_relative"], 0.25))),
            ("ios_device_location", "start_route_with_queries", {"from_query": "Enderby", "to_query": "Warwick", "transport_mode": "bike", "speed": "15"}, _make_spy("idl3", {"start_route_with_queries": _dl_start_queries}), lambda kw: (self.assertEqual(kw["transport_mode"], "bike"), self.assertEqual(kw["speed"], 15))),
            ("ios_app_store", "uninstall_app", {"bundle_id": "com.example.parity"}, _make_spy("as", {"uninstall_app": _ios_uninstall}), lambda kw: self.assertEqual(kw["bundle_id"], "com.example.parity")),
            ("ios_whatsapp", "answer_call", {"timeout": "0"}, _make_spy("iwa", {"answer_call": _ios_wa_answer}), lambda kw: self.assertEqual(kw["timeout"], 0)),
        ]

        # Dynamically include an iOS Calendar datetime action if present.
        cal_acts = _action_map(self.defs["ios_calendar"])
        for cand_name in ("create_event", "add_event"):
            if cand_name in cal_acts:
                flds = _field_map(cal_acts[cand_name])
                if "start" in flds and flds["start"].get("format") == "datetime":
                    cal_inputs = _minimal_valid_inputs("ios_calendar", cal_acts[cand_name])
                    cal_inputs["start"] = "2026-12-31T10:15:30"
                    if "end" in flds:
                        cal_inputs["end"] = "2026-12-31T11:15:30"
                    cases.append((
                        "ios_calendar",
                        cand_name,
                        cal_inputs,
                        _make_spy("ical", {cand_name: _cal_add_event}),
                        lambda kw: (
                            self.assertIsInstance(kw["start"], dt.datetime),
                            self.assertEqual(kw["start"].year, 2026),
                        ),
                    ))
                    break

        with tempfile.TemporaryDirectory(prefix="puma-parity-spy-") as tmp:
            tmp_root = Path(tmp)
            for idx, (app_id, action_id, raw_inputs, spy_cls, check_fn) in enumerate(cases):
                app_def = self.defs[app_id]
                plat = str(app_def.get("platform") or "android")
                with self.subTest(app=app_id, action=action_id, idx=idx):
                    # 1. definitions() -> validate_steps() -> JSON save/reopen
                    validated = action_catalog.validate_steps(app_def, [{"action": action_id, "inputs": raw_inputs}])[0]
                    reopened_step = json.loads(json.dumps(validated))
                    # 2. compile_node_config() -> JSON save/reopen
                    dev = _make_fake_device_dict(plat, device_id=f"dev-{plat}-{idx}")
                    node = {
                        "id": f"n-spy-{idx}",
                        "kind": "action",
                        "app_id": app_id,
                        "action_id": action_id,
                        "label": reopened_step["label"],
                        "device_id": dev["id"],
                        "inputs": dict(raw_inputs),
                        "session_inputs": {"country": "US"} if app_id == "ios_app_store" else {},
                        "timing": {"delay_before_ms": 0, "timeout_s": 60},
                        "preconditions": {"require_app_version": False, "require_logged_in": False},
                        "assertions": {"check": "manual", "target": "", "expected": "Spy verified"},
                        "retry": {"max_attempts": 1, "backoff_ms": 500},
                        "repeat": {"count": 1, "delay_ms": 0},
                        "on_failure": "stop",
                        "ground_truth": {"capture_screenshot": False, "record_gtl": False, "tag": ""},
                    }
                    scn = _make_scenario_for_node(node, app_id, plat)
                    compiled = compiler.compile_node_config(node, scn, {dev["id"]: dev}, 1)
                    rt_cfg = json.loads(json.dumps(compiled))
                    # 3. Pre-execution bounds check -> _execute (runs _coerce_enum_arguments & _coerce_driver_arguments).
                    self.assertEqual(action_runner._native_parameter_bounds_error(rt_cfg), "")
                    before = len(dispatched)
                    rc = action_runner._execute(
                        rt_cfg,
                        spy_cls,
                        {},
                        dev["serial"],
                        tmp_root / f"spy-{idx}-{app_id}-{action_id}",
                        app_def["version"],
                        "18.2" if plat == "ios" else "15",
                    )
                    self.assertEqual(rc, 0, f"Spy execution failed for {app_id}.{action_id}")
                    self.assertEqual(len(dispatched), before + 1)
                    _tag, _act, got_kwargs = dispatched[-1]
                    check_fn(got_kwargs)

    def test_12_backwards_compatibility_legacy_rc4_scenario_json(self) -> None:
        # Realistic RC4/Observer-style scenario JSON: no presentation extras,
        # legacy "in:<param>" in node.overrides, omitted optional fields.
        legacy_raw = {
            "id": "scn-legacy-rc4",
            "name": "Legacy RC4 Camera & Maps",
            "revision": 3,
            "defaults": {
                "timeout_s": 120,
                "delay_before_ms": 0,
                "max_attempts": 1,
                "backoff_ms": 500,
                "on_failure": "stop",
                "capture_screenshot": True,
                "record_gtl": True,
                "require_app_version": False,
                "writes_authorized": False,
            },
            "nodes": [
                {
                    "id": "legacy-n1",
                    "kind": "action",
                    "app_id": "open_camera",
                    "action_id": "take_picture",
                    "label": "Take picture",
                    "device_id": "dev-android-legacy",
                    "x": 120,
                    "y": 140,
                    "inputs": {"zoom_amount": "0.5"},
                    "overrides": ["in:zoom_amount", "in:front_camera"],
                    "session_inputs": {},
                    "assertions": {"check": "manual", "target": "", "expected": "Photo captured"},
                },
                {
                    "id": "legacy-n2",
                    "kind": "action",
                    "app_id": "google_camera",
                    "action_id": "take_picture",
                    "label": "Take picture (Google Camera)",
                    "device_id": "dev-android-legacy",
                    "x": 400,
                    "y": 140,
                    "inputs": {},
                    "overrides": ["in:front_camera"],
                    "session_inputs": {},
                    "assertions": {"check": "manual", "target": "", "expected": "Photo captured"},
                },
            ],
            "edges": [{"id": "e1", "from": "legacy-n1", "to": "legacy-n2", "condition": "on_success"}],
        }
        rt_json = json.loads(json.dumps(legacy_raw))
        normalized = scenario_engine.normalize_scenario(rt_json)
        self.assertEqual(len(normalized["nodes"]), 2)
        n1, n2 = normalized["nodes"]
        self.assertEqual(n1["inputs"].get("zoom_amount"), "0.5")
        self.assertNotIn("front_camera", n1["inputs"])
        self.assertNotIn("front_camera", n2["inputs"])

        dev = _make_fake_device_dict("android", device_id="dev-android-legacy")
        c1 = compiler.compile_node_config(n1, normalized, {dev["id"]: dev}, 1)
        c2 = compiler.compile_node_config(n2, normalized, {dev["id"]: dev}, 2)
        self.assertEqual(c1["steps"][0]["arguments"]["zoom_amount"], 0.5)
        # open_camera.take_picture declares default=False, so bindings applies effective schema default False.
        self.assertIs(c1["steps"][0]["arguments"]["front_camera"], False)
        # google_camera.take_picture declares default=None, so omitted front_camera stays omitted.
        self.assertNotIn("front_camera", c2["steps"][0]["arguments"])
        self.assertEqual(action_runner._native_parameter_bounds_error(c1), "")
        self.assertEqual(action_runner._native_parameter_bounds_error(c2), "")

    def test_13_builtin_parity_presets_validate_and_normalize(self) -> None:
        all_presets = parity_presets.list_parity_presets()
        self.assertEqual(len(all_presets), 5, f"Expected 5 built-in parity presets, got {len(all_presets)}")
        seen_ids: set[str] = set()
        for preset in all_presets:
            pid = preset["id"]
            seen_ids.add(pid)
            with self.subTest(preset=pid):
                normalized = scenario_engine.normalize_scenario(copy.deepcopy(preset))
                self.assertEqual(len(normalized["nodes"]), len(preset["nodes"]))
                self.assertFalse(preset.get("physical_travel_claim"))
                if preset.get("simulated_location"):
                    self.assertIn("Simulated location", preset.get("simulated_location_label", ""))

                for node in normalized["nodes"]:
                    app_id = node["app_id"]
                    act_id = node["action_id"]
                    self.assertIn(app_id, self.defs, f"Preset {pid} references unknown app '{app_id}'")
                    app_def = self.defs[app_id]
                    self.assertIn(act_id, _action_map(app_def), f"Preset {pid} references unknown action '{app_id}.{act_id}'")

                    raw_inputs = dict(node.get("inputs") or {})
                    if pid == "preset-route-gpx-android" and act_id == "start_route_with_gpx":
                        # GPX preset intentionally leaves gpx_file blank until operator picks a track.
                        self.assertEqual(raw_inputs.get("gpx_file"), "")
                        with self.assertRaises(ValueError):
                            action_catalog.validate_steps(app_def, [{"action": act_id, "inputs": raw_inputs}])
                        raw_inputs["gpx_file"] = "routes/operator_selected.gpx"

                    step = action_catalog.validate_steps(app_def, [{"action": act_id, "inputs": raw_inputs}])[0]
                    err = action_runner._native_parameter_bounds_error(
                        _bounds_config(app_id, act_id, step["arguments"], driver_capability=bool(app_def.get("driver_capability")))
                    )
                    self.assertEqual(err, "", f"Preset {pid} node {node['id']} failed bounds check: {err}")

        self.assertEqual(len(seen_ids), 5)


if __name__ == "__main__":
    unittest.main()
