"""Operation BRIDGE v2 (BR-01): failing reproduction suite for RC2 iOS gaps.

Uses synthetic device identifiers only (never real UDIDs or host identities).
Against unmodified RC2 (3306441), all three tests fail:
1. discover_devices() ignores Xcode/iOS discovery and returns zero connected phones.
2. Manual iOS registration fabricates last_seen == registration timestamp and
   remains unverified/offline after discovery.
3. Apple Maps (S1 Enderby, S2 Warwick) and Safari are unconditionally blocked by
   IOS_HOST_MESSAGE / executable_on_host=False even on a simulated macOS host
   with Appium ready, and executor omits --allow-ios-execution.
"""

from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

import action_catalog
import farm_domain
import workbench as wb
from puma_canvas.engine import executor, validator


SYNTH_UDID = "00008110-0011223344556677"
SYNTH_COREDEVICE_ID = "11111111-2222-3333-4444-555555555555"
MIXED_XCTRACE_SAMPLE = f"""== Devices ==
Synthetic Lab Mac (26.2) (AABBCCDD-1122-3344-5566-778899AABBCC)
DFU Phone 6 (26.6.1) ({SYNTH_UDID})

== Devices Offline ==
Offline Test iPhone (18.4) (00008110-9999888877776666)

== Simulators ==
iPhone 16 Simulator (18.2) (22222222-3333-4444-5555-666666666666)
"""


def _make_ios_maps_scenario(device_id: str) -> dict:
    return {
        "id": "scn-br01-maps",
        "name": "Apple Maps RC2 repro",
        "revision": 1,
        "seed": 1,
        "nodes": [
            {
                "id": "n1",
                "kind": "action",
                "app_id": "ios_apple_maps",
                "action_id": "search_place",
                "label": "S1 Search place Enderby",
                "device_id": device_id,
                "inputs": {"search_string": "Enderby"},
                "assertions": {"check": "none", "target": "", "expected": ""},
                "policies": {"require_app_version": False},
            },
            {
                "id": "n2",
                "kind": "action",
                "app_id": "ios_apple_maps",
                "action_id": "get_directions",
                "label": "S2 Get directions Warwick",
                "device_id": device_id,
                "inputs": {"search_string": "Warwick", "transport_type": "CAR"},
                "assertions": {"check": "none", "target": "", "expected": ""},
                "policies": {"require_app_version": False},
            },
        ],
        "edges": [{"from": "n1", "to": "n2", "condition": "on_pass"}],
    }


def _make_fake_ios_defs() -> dict:
    return {
        "ios_safari": {
            "id": "ios_safari",
            "name": "Safari",
            "package": "com.apple.mobilesafari",
            "platform": "ios",
            "version": "26.2",
            "module": "puma.apps.ios.safari.safari",
            "class_name": "Safari",
            "commit": "2692ddc896c624d12ea8f8c877948992375cb877",
            "actions": [
                {
                    "id": "visit_url_new_tab",
                    "label": "Visit URL in new tab",
                    "fields": [{"name": "url_string", "type": "str", "kind": "text", "required": True, "label": "URL"}],
                }
            ],
            "session_fields": [],
            "needs_journal": False,
            "requires_account": False,
            "executable_on_host": sys.platform == "darwin",
        },
        "ios_apple_maps": {
            "id": "ios_apple_maps",
            "name": "Apple Maps",
            "package": "com.apple.Maps",
            "platform": "ios",
            "version": "26.2",
            "module": "puma.apps.ios.apple_maps.apple_maps",
            "class_name": "AppleMaps",
            "commit": "2692ddc896c624d12ea8f8c877948992375cb877",
            "actions": [
                {
                    "id": "search_place",
                    "label": "Search place",
                    "fields": [{"name": "search_string", "type": "str", "kind": "text", "required": True, "label": "Place"}],
                },
                {
                    "id": "get_directions",
                    "label": "Get directions",
                    "fields": [
                        {"name": "search_string", "type": "str", "kind": "text", "required": True, "label": "Destination"},
                        {
                            "name": "transport_type",
                            "type": "enum",
                            "kind": "choice",
                            "required": False,
                            "default": "CAR",
                            "choices": [
                                {"value": "CAR", "label": "Driving"},
                                {"value": "WALK", "label": "Walking"},
                                {"value": "TRANSIT", "label": "Transit"},
                                {"value": "BIKE", "label": "Cycling"},
                            ],
                            "enum_class": "TransportType",
                            "label": "Transport",
                        },
                    ],
                },
            ],
            "session_fields": [],
            "needs_journal": False,
            "requires_account": False,
            "executable_on_host": sys.platform == "darwin",
        },
    }


class TestBridgeRC2Repro(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="puma-br01-")
        self._orig_data = wb.DATA
        self._orig_preview = wb.PREVIEW_ONLY
        wb.DATA = Path(self._tmp.name)
        wb.PREVIEW_ONLY = False
        wb.setup()

    def tearDown(self) -> None:
        wb.DATA = self._orig_data
        wb.PREVIEW_ONLY = self._orig_preview
        self._tmp.cleanup()

    def test_br01_manual_ios_registration_must_not_fabricate_last_seen(self) -> None:
        rec = farm_domain.register_device({
            "alias": "DFU Phone 6",
            "platform": "ios",
            "form_factor": "physical",
            "serial": SYNTH_UDID,
        })
        did = rec.get("device", {}).get("id") or rec.get("device_id") or rec.get("id")
        stored = next(d for d in wb.devices() if d["id"] == did)
        # RC2 defect: manual registration sets last_seen to current timestamp ("Last seen just now").
        self.assertEqual(
            stored.get("last_seen", ""),
            "",
            "Manual iOS registration must not fabricate a physical last_seen timestamp.",
        )

    def test_br01_discover_devices_must_find_connected_iphone_without_adb(self) -> None:
        farm_domain.register_device({
            "alias": "DFU Phone 6",
            "platform": "ios",
            "form_factor": "physical",
            "serial": SYNTH_UDID,
        })
        with (
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch.object(wb, "_adb", side_effect=FileNotFoundError("adb not installed")),
            mock.patch("subprocess.run") as mock_run,
        ):
            mock_run.return_value = mock.Mock(returncode=0, stdout=MIXED_XCTRACE_SAMPLE, stderr="")
            found = wb.discover_devices(force=True)
        connected_ios = [
            d for d in found
            if d.get("platform") == "ios" and d.get("state") == "device"
        ]
        self.assertEqual(
            len(connected_ios),
            1,
            f"Expected 1 connected iOS device (DFU Phone 6), got: {connected_ios!r}",
        )
        self.assertEqual(connected_ios[0]["alias"], "DFU Phone 6")

    def test_br01_macos_ios_maps_not_blocked_by_unconditional_windows_message(self) -> None:
        rec = farm_domain.register_device({
            "alias": "DFU Phone 6",
            "platform": "ios",
            "form_factor": "physical",
            "serial": SYNTH_UDID,
        })
        did = rec.get("device", {}).get("id") or rec.get("device_id") or rec.get("id")
        with wb.transaction() as db:
            db.execute(
                "UPDATE devices SET last_seen=?, details=? WHERE id=?",
                (
                    wb.now(),
                    '{"state":"device","transport":"USB","platform":"ios","form_factor":"physical",'
                    '"is_synthetic":false,"device_origin":"physical","origin_provenance":"ios_discovery",'
                    '"model":"iPhone","os_version":"26.6.1","packages":[]}',
                    did,
                ),
            )
        scn = _make_ios_maps_scenario(did)
        with (
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch("shutil.which", side_effect=lambda name: f"/usr/bin/{name}" if name in {"xcrun", "xcodebuild"} else None),
            mock.patch.object(wb, "appium_health", return_value={
                "reachable": True, "ready": True, "version": "3.9.1", "checked": wb.now(),
            }),
            mock.patch.object(action_catalog, "definitions", return_value=_make_fake_ios_defs()),
        ):
            val = validator.validate_scenario(scn, require_live_devices=True)
        err_texts = " | ".join(
            str(e.get("message") or "")
            for e in (val.get("layers", {}).get("operational", {}).get("errors") or val.get("errors") or [])
        )
        self.assertNotIn(
            "require a macOS host",
            err_texts,
            f"RC2 unconditionally blocked iOS on simulated macOS: {err_texts}",
        )
        self.assertNotIn(
            "ios_host",
            (val.get("normal_run_readiness") or {}).get("quick_run_blocker_codes") or [],
            "RC2 emitted Windows-only ios_host blocker on simulated macOS.",
        )


if __name__ == "__main__":
    unittest.main()
