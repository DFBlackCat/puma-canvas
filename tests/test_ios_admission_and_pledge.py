"""Tests for iOS pledge verification, normal admission, origin, dispatch hash, and journal provenance.

Strictly isolated: uses temp data directories, synthetic identifiers only, and mocked macOS/Appium probes.
Never invokes live devices, ADB, or xcodebuild.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import action_catalog
import journal_store
from puma_canvas import (
    normal_admission,
    normal_owned_dispatch,
    normal_saved_plan,
    test_device_registry,
)
import scenario_engine as se
import workbench as wb

SYNTH_UDID = "00008110-0011223344556677"
SYNTH_COREDEVICE_ID = "11111111-2222-3333-4444-555555555555"


def _sha_text(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def _ready_health() -> dict:
    return {"reachable": True, "ready": True, "version": "3.9.1", "checked": wb.now(), "message": "ready"}


def _fake_ios_defs(*, executable_on_host: bool = True) -> dict:
    note = action_catalog.IOS_MACOS_NOTE if executable_on_host else action_catalog.IOS_HOST_MESSAGE
    commit = "2692ddc896c624d12ea8f8c877948992375cb877"
    return {
        "ios_safari": {
            "id": "ios_safari",
            "name": "Safari",
            "package": "com.apple.mobilesafari",
            "platform": "ios",
            "version": "26.2",
            "module": "puma.apps.ios.safari.safari",
            "class_name": "Safari",
            "commit": commit,
            "actions": [
                {
                    "id": "visit_url_new_tab",
                    "label": "Visit URL in new tab",
                    "fields": [{"name": "url_string", "type": "str", "kind": "url", "required": True, "label": "URL"}],
                }
            ],
            "session_fields": [],
            "needs_journal": False,
            "requires_account": False,
            "executable_on_host": executable_on_host,
            "execution_note": note,
        },
        "ios_apple_maps": {
            "id": "ios_apple_maps",
            "name": "Apple Maps",
            "package": "com.apple.Maps",
            "platform": "ios",
            "version": "26.2",
            "module": "puma.apps.ios.apple_maps.apple_maps",
            "class_name": "AppleMaps",
            "commit": commit,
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
            "executable_on_host": executable_on_host,
            "execution_note": note,
        },
    }


def _seed_ios_device(
    db: sqlite3.Connection,
    *,
    device_id: str = "",
    alias: str = "DFU Phone 6",
    serial: str = SYNTH_UDID,
    epoch_id: str = "ep-ios-6",
    state: str = "device",
    snapshot_state: str | None = None,
    device_origin: str = "physical",
    origin_provenance: str = "ios_discovery",
    snapshot_source: str = "ios_discovery",
    is_synthetic: bool = False,
    observed_delta_s: int = -10,
    selected_endpoint_sha256: str | None = None,
    include_selected_endpoint: bool = True,
    hw_alias_type: str | None = "hardware_serial",
    hw_alias_value: str | None = None,
    hw_confirmed: int = 1,
    pledge: bool = False,
    last_seen_override: str | None = None,
) -> str:
    did = device_id or _sha_text(serial)
    now_dt = datetime.now(timezone.utc)
    obs_iso = (now_dt + timedelta(seconds=observed_delta_s)).isoformat()
    details = {
        "serial": serial,
        "state": state,
        "transport": "USB",
        "platform": "ios",
        "form_factor": "physical" if device_origin == "physical" else device_origin,
        "model": "iPhone 15 Pro",
        "manufacturer": "Apple",
        "os_version": "26.6.1",
        "coredevice_id": SYNTH_COREDEVICE_ID,
        "device_origin": device_origin,
        "origin_provenance": origin_provenance,
        "is_synthetic": is_synthetic,
        "packages": [],
    }
    db.execute(
        "INSERT OR REPLACE INTO devices(id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
        (did, serial, alias, obs_iso if last_seen_override is None else last_seen_override, json.dumps(details)),
    )
    db.execute(
        "INSERT OR REPLACE INTO device_epochs(id, device_id, epoch_number, label, started_at, is_active) VALUES (?, ?, 1, ?, ?, 1)",
        (epoch_id, did, epoch_id, obs_iso),
    )
    if hw_alias_type:
        val = serial if hw_alias_value is None else hw_alias_value
        db.execute(
            """INSERT OR REPLACE INTO device_identifier_aliases
               (id, device_id, alias_type, alias_value, confirmed, first_seen, last_seen, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'test')""",
            (f"al-{did[:8]}-{hw_alias_type}", did, hw_alias_type, val, hw_confirmed, obs_iso, obs_iso),
        )
    snap_id = f"snap-{did[:8]}-{abs(observed_delta_s)}"
    summary: dict[str, str] = {"coredevice_id": SYNTH_COREDEVICE_ID}
    if include_selected_endpoint:
        summary["selected_endpoint_sha256"] = (
            _sha_text(serial) if selected_endpoint_sha256 is None else selected_endpoint_sha256
        )
    db.execute(
        """INSERT OR REPLACE INTO discovery_snapshots
           (id, device_id, epoch_id, observed_at, source, connection_state, summary_json)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (snap_id, did, epoch_id, obs_iso, snapshot_source, state if snapshot_state is None else snapshot_state, json.dumps(summary)),
    )
    if pledge:
        test_device_registry.record_pledge(
            db, did, confirmed_serial=serial, pledge=test_device_registry.PLEDGE, now=now_dt,
        )
    return did


def _save_ios_scenario(scn_id: str, did: str, *, extra_action: str = "") -> dict:
    nodes = [
        {
            "id": "n1",
            "kind": "action",
            "label": "Open Safari",
            "app_id": "ios_safari",
            "action_id": "visit_url_new_tab",
            "device_id": did,
            "target_device_id": "",
            "inputs": {"url_string": "https://example.org"},
            "assertions": {"check": "none", "target": "", "expected": ""},
            "policies": {"require_app_version": False},
            "ground_truth": {"capture_screenshot": False, "record_gtl": False},
            "repeat": {"count": 1},
        },
        {
            "id": "n2",
            "kind": "action",
            "label": "S1 Search Enderby",
            "app_id": "ios_apple_maps",
            "action_id": extra_action or "search_place",
            "device_id": did,
            "target_device_id": "",
            "inputs": {"search_string": "Enderby"},
            "assertions": {"check": "none", "target": "", "expected": ""},
            "policies": {"require_app_version": False},
            "ground_truth": {"capture_screenshot": False, "record_gtl": False},
            "repeat": {"count": 1},
        },
        {
            "id": "n3",
            "kind": "action",
            "label": "S2 Directions Warwick",
            "app_id": "ios_apple_maps",
            "action_id": "get_directions",
            "device_id": did,
            "target_device_id": "",
            "inputs": {"search_string": "Warwick", "transport_type": "CAR"},
            "assertions": {"check": "none", "target": "", "expected": ""},
            "policies": {"require_app_version": False},
            "ground_truth": {"capture_screenshot": False, "record_gtl": False},
            "repeat": {"count": 1},
        },
    ]
    edges = [
        {"from": "n1", "to": "n2", "condition": "on_success"},
        {"from": "n2", "to": "n3", "condition": "on_success"},
    ]
    scn = se.normalize_scenario({
        "id": scn_id,
        "name": f"iOS Admission {scn_id}",
        "revision": 1,
        "seed": 1,
        "nodes": nodes,
        "edges": edges,
        "groups": [],
        "defaults": {"max_attempts": 1, "retry_backoff_ms": 0},
        "metadata": {},
    })
    ts = wb.now()
    with wb.transaction() as db:
        db.execute(
            "INSERT OR REPLACE INTO scenarios(id,name,revision,seed,body,updated_at,created_at) VALUES (?,?,?,?,?,?,?)",
            (scn["id"], scn["name"], scn["revision"], 1, json.dumps(scn), ts, ts),
        )
        db.execute(
            "INSERT OR REPLACE INTO scenario_revisions(scenario_id,revision,name,body,saved_at) VALUES (?,?,?,?,?)",
            (scn["id"], scn["revision"], scn["name"], json.dumps(scn), ts),
        )
    return scn


def _build_direct_payload(scn: dict, *, devs: dict | None = None, defs: dict | None = None) -> dict:
    dev_map = devs if devs is not None else {d["id"]: d for d in wb.devices()}
    fp = se.scenario_fingerprint(scn, devs=dev_map, defs=defs, already_expanded=True)
    contract = normal_saved_plan.describe(scn, scn, dev_map, fp, direct_local_run=True)
    return {
        "confirmed_physical_artifacts": True,
        "direct_local_run": True,
        "scenario": scn,
        "checked_fingerprint": fp,
        "owned_plan_digest": contract["digest"],
        "mode": "complete",
    }


class TestIOSAdmissionAndPledge(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = Path(tempfile.mkdtemp(prefix="puma_ios_adm_"))
        self._orig_data = wb.DATA
        self._orig_preview = wb.PREVIEW_ONLY
        wb.DATA = (self._tmp / "wb_data").resolve()
        wb.DATA.mkdir(parents=True, exist_ok=True)
        wb.PREVIEW_ONLY = False
        wb.setup()

    def tearDown(self) -> None:
        wb.DATA = self._orig_data
        wb.PREVIEW_ONLY = self._orig_preview
        shutil.rmtree(self._tmp, ignore_errors=True)

    # --- test_device_registry ---

    def test_ios_pledge_accepts_fresh_ios_discovery_physical_iphone(self) -> None:
        with wb.transaction() as db:
            did = _seed_ios_device(db, pledge=False)
            res = test_device_registry.record_pledge(
                db, did, confirmed_serial=SYNTH_UDID, pledge=test_device_registry.PLEDGE,
            )
            self.assertTrue(res["test_device_pledged"])
            pledge_id = test_device_registry.require_current_pledge(db, did, serial=SYNTH_UDID)
            self.assertGreaterEqual(pledge_id, 1)

    def test_ios_pledge_rejects_unverified_offline_stale_missing_hash_pending_and_dup(self) -> None:
        with wb.transaction() as db:
            manual_id = _seed_ios_device(
                db, device_id="dev-manual", serial="00008110-0000000000000001",
                epoch_id="ep-m", device_origin="unknown", origin_provenance="manual_registration",
            )
            synth_id = _seed_ios_device(
                db, device_id="dev-synth", serial="synth-ios-001",
                epoch_id="ep-s", is_synthetic=True, device_origin="synthetic",
            )
            offline_id = _seed_ios_device(
                db, device_id="dev-off", serial="00008110-0000000000000002",
                epoch_id="ep-o", state="offline",
            )
            stale_id = _seed_ios_device(
                db, device_id="dev-stale", serial="00008110-0000000000000003",
                epoch_id="ep-st", observed_delta_s=-16 * 60,
            )
            no_ep_hash_id = _seed_ios_device(
                db, device_id="dev-nohash", serial="00008110-0000000000000004",
                epoch_id="ep-nh", include_selected_endpoint=False,
            )
            bad_ep_hash_id = _seed_ios_device(
                db, device_id="dev-badhash", serial="00008110-0000000000000005",
                epoch_id="ep-bh", selected_endpoint_sha256="0" * 64,
            )
            cross_src_id = _seed_ios_device(
                db, device_id="dev-xsrc", serial="00008110-0000000000000006",
                epoch_id="ep-xs", snapshot_source="adb_discovery",
            )
            pend_id = _seed_ios_device(
                db, device_id="dev-pend", serial="00008110-0000000000000007",
                epoch_id="ep-p",
            )
            db.execute(
                """INSERT INTO device_reconciliations
                   (id, candidate_serial, candidate_transport, candidate_model, candidate_props_json,
                    matched_device_ids_json, status, created_at)
                   VALUES ('rec-1', '00008110-0000000000000007', 'USB', 'iPhone', '{}', ?, 'pending', ?)""",
                (json.dumps([pend_id]), wb.now()),
            )
            dup_a = _seed_ios_device(
                db, device_id="dev-dup-a", serial="00008110-0000000000000008", epoch_id="ep-da",
            )
            _seed_ios_device(
                db, device_id="dev-dup-b", serial="00008110-0000000000000008", epoch_id="ep-db",
            )

            cases = [
                (manual_id, "00008110-0000000000000001"),
                (synth_id, "synth-ios-001"),
                (offline_id, "00008110-0000000000000002"),
                (stale_id, "00008110-0000000000000003"),
                (no_ep_hash_id, "00008110-0000000000000004"),
                (bad_ep_hash_id, "00008110-0000000000000005"),
                (cross_src_id, "00008110-0000000000000006"),
                (pend_id, "00008110-0000000000000007"),
                (dup_a, "00008110-0000000000000008"),
            ]
            for did, ser in cases:
                with self.subTest(device_id=did):
                    with self.assertRaises(test_device_registry.UnregisteredTestDeviceError):
                        test_device_registry.record_pledge(
                            db, did, confirmed_serial=ser, pledge=test_device_registry.PLEDGE,
                        )

    # --- normal_admission ---

    def _macos_env_patches(self, *, defs=None, health=None, which_map=None):
        eff_defs = defs if defs is not None else _fake_ios_defs(executable_on_host=True)
        eff_health = health if health is not None else _ready_health()
        eff_which = which_map if which_map is not None else {
            "xcrun": "/usr/bin/xcrun",
            "xcodebuild": "/usr/bin/xcodebuild",
        }
        return (
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch.object(action_catalog, "definitions", return_value=eff_defs),
            mock.patch.object(wb, "appium_health", return_value=eff_health),
            mock.patch("shutil.which", side_effect=lambda name: eff_which.get(name)),
            mock.patch.dict(os.environ, {
                k: v for k, v in os.environ.items()
                if k not in {"PUMA_NORMAL_BENCH_PROFILE_SHA256", "PUMA_NORMAL_PROBE_USB", "PUMA_NORMAL_PROBE_WIFI"}
            }, clear=True),
        )

    def test_direct_local_run_approved_on_qualified_macos_for_safari_and_maps(self) -> None:
        with wb.transaction() as db:
            did = _seed_ios_device(db, pledge=True)
        scn = _save_ios_scenario("scn-ios-ok", did)
        defs = _fake_ios_defs(executable_on_host=True)
        p1, p2, p3, p4, p5 = self._macos_env_patches(defs=defs)
        with p1, p2, p3, p4, p5:
            req = _build_direct_payload(scn, defs=defs)
            binding, bench_sha, owned, perms, is_direct = normal_admission.describe_request(req)
            self.assertEqual(len(binding), 64)
            self.assertEqual(bench_sha, "")
            self.assertEqual(owned, req["owned_plan_digest"])
            self.assertTrue(is_direct)
            self.assertIn(normal_saved_plan._sha(did), perms)

            token = normal_admission.issue(req)
            c_bench, c_owned, c_perms, c_direct = normal_admission.consume_execution_scope_v2(
                {**req, "normal_approval": token},
            )
            self.assertEqual(c_bench, "")
            self.assertEqual(c_owned, owned)
            self.assertEqual(set(c_perms.keys()), {normal_saved_plan._sha(did)})
            self.assertTrue(c_direct)

    def test_direct_local_run_blocked_on_windows_and_linux(self) -> None:
        with wb.transaction() as db:
            did = _seed_ios_device(db, pledge=True)
        scn = _save_ios_scenario("scn-ios-win", did)
        defs = _fake_ios_defs(executable_on_host=False)
        for plat in ("win32", "linux"):
            with self.subTest(platform=plat):
                with (
                    mock.patch.object(sys, "platform", plat),
                    mock.patch.object(action_catalog, "definitions", return_value=defs),
                    mock.patch.object(wb, "appium_health", return_value=_ready_health()),
                ):
                    req = _build_direct_payload(scn, defs=defs)
                    with self.assertRaises(PermissionError) as ctx:
                        normal_admission.describe_request(req)
                    self.assertEqual(str(ctx.exception), action_catalog.IOS_HOST_MESSAGE)

    def test_direct_local_run_blocked_on_macos_missing_prereqs_and_bad_state(self) -> None:
        with wb.transaction() as db:
            did = _seed_ios_device(db, pledge=True)
        scn = _save_ios_scenario("scn-ios-blk", did)
        defs = _fake_ios_defs(executable_on_host=True)

        # Appium unreachable
        p1, p2, p3, p4, p5 = self._macos_env_patches(
            defs=defs, health={"reachable": False, "ready": False, "version": "", "checked": wb.now()},
        )
        with p1, p2, p3, p4, p5:
            req = _build_direct_payload(scn, defs=defs)
            with self.assertRaises(PermissionError) as ctx:
                normal_admission.describe_request(req)
            self.assertIn("ios_appium_unreachable", str(ctx.exception))

        # Appium reachable but not ready
        p1, p2, p3, p4, p5 = self._macos_env_patches(
            defs=defs, health={"reachable": True, "ready": False, "version": "3.9.1", "checked": wb.now()},
        )
        with p1, p2, p3, p4, p5:
            req = _build_direct_payload(scn, defs=defs)
            with self.assertRaises(PermissionError) as ctx:
                normal_admission.describe_request(req)
            self.assertIn("ios_appium_not_ready", str(ctx.exception))

        # xcrun missing
        p1, p2, p3, p4, p5 = self._macos_env_patches(
            defs=defs, which_map={"xcodebuild": "/usr/bin/xcodebuild"},
        )
        with p1, p2, p3, p4, p5:
            req = _build_direct_payload(scn, defs=defs)
            with self.assertRaises(PermissionError) as ctx:
                normal_admission.describe_request(req)
            self.assertIn("ios_xcrun_missing", str(ctx.exception))

        # xcodebuild missing
        p1, p2, p3, p4, p5 = self._macos_env_patches(
            defs=defs, which_map={"xcrun": "/usr/bin/xcrun"},
        )
        with p1, p2, p3, p4, p5:
            req = _build_direct_payload(scn, defs=defs)
            with self.assertRaises(PermissionError) as ctx:
                normal_admission.describe_request(req)
            self.assertIn("ios_xcodebuild_missing", str(ctx.exception))

        # executable_on_host=False
        bad_defs = _fake_ios_defs(executable_on_host=False)
        p1, p2, p3, p4, p5 = self._macos_env_patches(defs=bad_defs)
        with p1, p2, p3, p4, p5:
            req = _build_direct_payload(scn, defs=bad_defs)
            with self.assertRaises(PermissionError) as ctx:
                normal_admission.describe_request(req)
            self.assertIn("ios_action_unsupported", str(ctx.exception))

        # Unknown catalogue action
        bad_scn = _save_ios_scenario("scn-ios-badact", did, extra_action="nonexistent_action")
        p1, p2, p3, p4, p5 = self._macos_env_patches(defs=defs)
        with p1, p2, p3, p4, p5:
            req = _build_direct_payload(bad_scn, defs=defs)
            with self.assertRaises(PermissionError) as ctx:
                normal_admission.describe_request(req)
            self.assertIn("ios_action_unsupported", str(ctx.exception))

        # Stale fingerprint & wrong owned_plan_digest
        p1, p2, p3, p4, p5 = self._macos_env_patches(defs=defs)
        with p1, p2, p3, p4, p5:
            req = _build_direct_payload(scn, defs=defs)
            with self.assertRaises(wb.ConflictError):
                normal_admission.describe_request({**req, "checked_fingerprint": "a" * 64})
            with self.assertRaises(PermissionError):
                normal_admission.describe_request({**req, "owned_plan_digest": "f" * 64})

    def test_direct_local_run_blocked_for_manual_offline_and_unpledged_ios_devices(self) -> None:
        defs = _fake_ios_defs(executable_on_host=True)
        with wb.transaction() as db:
            manual_did = _seed_ios_device(
                db, device_id="dev-m2", serial="00008110-1000000000000001",
                epoch_id="ep-m2", device_origin="unknown", origin_provenance="manual_registration",
            )
            offline_did = _seed_ios_device(
                db, device_id="dev-o2", serial="00008110-1000000000000002",
                epoch_id="ep-o2", state="offline",
            )
            unpledged_did = _seed_ios_device(
                db, device_id="dev-u2", serial="00008110-1000000000000003",
                epoch_id="ep-u2", pledge=False,
            )
        for label, did in (("manual", manual_did), ("offline", offline_did), ("unpledged", unpledged_did)):
            with self.subTest(case=label):
                scn = _save_ios_scenario(f"scn-ios-{label}", did)
                p1, p2, p3, p4, p5 = self._macos_env_patches(defs=defs)
                with p1, p2, p3, p4, p5:
                    req = _build_direct_payload(scn, defs=defs)
                    with self.assertRaises(PermissionError):
                        normal_admission.describe_request(req)

    # --- scenario_engine & journal_store ---

    def test_derive_device_origin_and_journal_env_for_ios_discovery(self) -> None:
        phys_ios = {
            "serial": SYNTH_UDID,
            "platform": "ios",
            "transport": "USB",
            "is_synthetic": False,
            "device_origin": "physical",
            "origin_provenance": "ios_discovery",
        }
        manual_ios = {**phys_ios, "device_origin": "unknown", "origin_provenance": "manual_registration"}
        sim_ios = {**phys_ios, "device_origin": "simulator", "is_simulator": True}
        synth_ios = {**phys_ios, "is_synthetic": True, "device_origin": "synthetic"}

        self.assertEqual(se._derive_device_origin(phys_ios), "physical")
        self.assertEqual(se._derive_device_origin(manual_ios), "unknown")
        self.assertEqual(se._derive_device_origin(sim_ios), "unknown")
        self.assertEqual(se._derive_device_origin(synth_ios), "synthetic")

        self.assertEqual(
            journal_store.infer_device_environment(
                serial=SYNTH_UDID,
                origin_provenance="ios_discovery",
                device_origin="physical",
                transport="USB",
            ),
            "physical",
        )
        self.assertEqual(
            journal_store.infer_device_environment(
                serial=SYNTH_UDID,
                origin_provenance="manual_registration",
                device_origin="unknown",
                transport="USB",
            ),
            "unknown",
        )
        self.assertEqual(
            journal_store.infer_device_environment(
                serial=SYNTH_UDID,
                origin_provenance="ios_discovery",
                device_origin="synthetic",
                is_synthetic=True,
                transport="USB",
            ),
            "unknown",
        )

    def test_record_automated_action_with_provenance_passes_ios_fields_and_clears_android_release(self) -> None:
        ios_dev = {
            "id": "dev-ios-j1",
            "alias": "DFU Phone 6",
            "serial": SYNTH_UDID,
            "platform": "ios",
            "transport": "USB",
            "device_origin": "physical",
            "origin_provenance": "ios_discovery",
        }
        entry = se.record_automated_action_with_provenance(
            device=ios_dev,
            device_id=ios_dev["id"],
            device_label=ios_dev["alias"],
            app_id="ios_apple_maps",
            app_name="Apple Maps",
            app_package="com.apple.Maps",
            action_id="search_place",
            action_label="Search place",
            intended_activity="Search Enderby",
            parameters={"search_string": "Enderby", "android_release": "SHOULD_BE_CLEARED"},
            started_at=wb.now(),
            finished_at=wb.now(),
            state="passed",
            device_os_version="26.6.1",
            device_os_version_source="ios_session_capabilities",
            observed_app_version="26.2",
            observed_app_version_source="ios_bundle_info",
            observed_at_utc="2026-12-31T09:00:00+00:00",
            android_release="16",
        )
        self.assertEqual(entry["device_platform"], "ios")
        self.assertEqual(entry["device_os_version"], "26.6.1")
        self.assertEqual(entry["device_os_version_source"], "ios_session_capabilities")
        self.assertEqual(entry["observed_app_version"], "26.2")
        self.assertEqual(entry["observed_app_version_source"], "ios_bundle_info")
        self.assertEqual(entry["observed_at_utc"], "2026-12-31T09:00:00+00:00")
        self.assertEqual(entry["android_release"], "")

    # --- normal_owned_dispatch.direct_hardware_sha256 ---

    def test_direct_hardware_sha256_confirmed_udid_and_ios_udid_fallbacks(self) -> None:
        with wb.transaction() as db:
            d_hw = _seed_ios_device(
                db, device_id="d-hw", serial="00008110-1111111111111111", epoch_id="ep-h1",
                hw_alias_type="hardware_serial", hw_confirmed=1,
            )
            d_udid = _seed_ios_device(
                db, device_id="d-udid", serial="00008110-2222222222222222", epoch_id="ep-h2",
                hw_alias_type="udid", hw_confirmed=1,
            )
            d_iudid = _seed_ios_device(
                db, device_id="d-iudid", serial="00008110-3333333333333333", epoch_id="ep-h3",
                hw_alias_type="ios_udid", hw_confirmed=1,
            )
            d_unconf = _seed_ios_device(
                db, device_id="d-unconf", serial="00008110-4444444444444444", epoch_id="ep-h4",
                hw_alias_type="udid", hw_confirmed=0,
            )
            d_generic = _seed_ios_device(
                db, device_id="d-gen", serial="unknown", epoch_id="ep-h5",
                hw_alias_type="ios_udid", hw_alias_value="unknown", hw_confirmed=1,
            )
            d_cd_only = _seed_ios_device(
                db, device_id="d-cd", serial="00008110-5555555555555555", epoch_id="ep-h6",
                hw_alias_type="coredevice_id", hw_alias_value=SYNTH_COREDEVICE_ID, hw_confirmed=1,
            )
            self.assertEqual(
                normal_owned_dispatch.direct_hardware_sha256(d_hw, db=db),
                _sha_text("00008110-1111111111111111"),
            )
            self.assertEqual(
                normal_owned_dispatch.direct_hardware_sha256(d_udid, db=db),
                _sha_text("00008110-2222222222222222"),
            )
            self.assertEqual(
                normal_owned_dispatch.direct_hardware_sha256(d_iudid, db=db),
                _sha_text("00008110-3333333333333333"),
            )
            self.assertEqual(normal_owned_dispatch.direct_hardware_sha256(d_unconf, db=db), "")
            self.assertEqual(normal_owned_dispatch.direct_hardware_sha256(d_generic, db=db), "")
            self.assertEqual(normal_owned_dispatch.direct_hardware_sha256(d_cd_only, db=db), "")

    def test_direct_local_run_darwin_lockfile_preference_and_missing_error(self) -> None:
        with wb.transaction() as db:
            did = _seed_ios_device(db, pledge=True)
        scn = _save_ios_scenario("scn-ios-lock", did)
        defs = _fake_ios_defs(executable_on_host=True)
        proj_dir = self._tmp / "proj"
        proj_dir.mkdir(parents=True, exist_ok=True)
        darwin_lock = proj_dir / "requirements-canvas-native-darwin-arm64-py312.lock"
        darwin_lock.write_text("# synthetic darwin lock\n", encoding="utf-8")
        p1, p2, p3, p4, p5 = self._macos_env_patches(defs=defs)
        with p1, p2, p3, p4, p5, mock.patch.object(wb, "PROJECT", proj_dir):
            req = _build_direct_payload(scn, defs=defs)
            binding, bench_sha, owned, perms, is_direct = normal_admission.describe_request(req)
            self.assertEqual(len(binding), 64)
            self.assertTrue(is_direct)
        darwin_lock.unlink()
        with p1, p2, p3, p4, p5, mock.patch.object(wb, "PROJECT", proj_dir):
            req = _build_direct_payload(scn, defs=defs)
            with self.assertRaises(PermissionError) as ctx:
                normal_admission.describe_request(req)
            self.assertIn("macOS", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
