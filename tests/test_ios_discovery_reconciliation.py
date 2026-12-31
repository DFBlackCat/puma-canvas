"""Tests for Operation BRIDGE v2: macOS iOS discovery, UDID reconciliation, and remote_node audit.

Uses synthetic device identifiers exclusively (never real UDIDs, hostnames, or accounts).
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import farm_domain
from puma_canvas import farm_service as fs
from puma_canvas import ios_discovery
from puma_canvas.normal_owned_dispatch import direct_hardware_sha256
from puma_canvas import remote_node
from puma_canvas.remote_node import RemoteNodeRuntime
import workbench as wb

UDID_A = "00008110-0011223344556677"
UDID_B = "00008110-0099887766554433"
UDID_OFFLINE = "00008110-0000111122223333"
LEGACY_UDID_C = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"
COREDEVICE_UUID_A = "11111111-2222-3333-4444-555555555555"
COREDEVICE_UUID_B = "66666666-7777-8888-9999-AAAAAAAAAAAA"
MAC_UUID_1 = "AABBCCDD-1122-3344-5566-778899AABBCC"
MAC_UUID_2 = "DDEEFF00-1122-3344-5566-778899DDEEFF"
SIM_UUID_1 = "22222222-3333-4444-5555-666666666666"
SIM_UUID_2 = "33333333-4444-5555-6666-777777777777"
WATCH_UDID = "00008301-0011223344556677"
TV_UDID = "00008020-0011223344556677"


MIXED_XCTRACE = f"""== Devices ==
Synthetic Lab Mac ({MAC_UUID_1})
Studio Mac Mini (26.2) ({MAC_UUID_2})
Apple Watch Ultra 2 (11.2) ({WATCH_UDID})
Lab Apple TV (18.2) ({TV_UDID})
Vision Pro (2.2) (00008112-0011223344556677)
Unknown Host Entry (00008110-1234123412341234)
DFU Phone 6 (26.6.1) ({UDID_A})

== Devices Offline ==
Offline Test iPhone (18.4) ({UDID_OFFLINE})

== Simulators ==
iPhone 16 Simulator (18.2) ({SIM_UUID_1})
iPhone 16 Pro (18.2) ({SIM_UUID_2})
"""


def _devicectl_payload(entries: list[dict]) -> dict:
    return {"info": {"jsonVersion": 2}, "result": {"devices": entries}}


def _make_devicectl_entry(
    *,
    udid: str | None,
    identifier: str,
    name: str,
    platform: str = "iOS",
    device_type: str = "iPhone",
    reality: str = "physical",
    marketing_name: str = "iPhone 15 Pro",
    product_type: str = "iPhone16,1",
    os_version: str = "26.6.1",
    os_build: str = "23G100",
    tunnel_state: str = "connected",
    transport_type: str | None = "wired",
    pairing_state: str = "paired",
) -> dict:
    hw: dict = {
        "platform": platform,
        "deviceType": device_type,
        "reality": reality,
        "marketingName": marketing_name,
        "productType": product_type,
    }
    if udid is not None:
        hw["udid"] = udid
    conn: dict = {"pairingState": pairing_state, "tunnelState": tunnel_state}
    if transport_type is not None:
        conn["transportType"] = transport_type
    return {
        "identifier": identifier,
        "hardwareProperties": hw,
        "deviceProperties": {
            "name": name,
            "osVersionNumber": os_version,
            "osBuildUpdate": os_build,
        },
        "connectionProperties": conn,
    }


def _fake_runner_for(devicectl_obj: dict | None, xctrace_stdout: str = "", *, devicectl_rc: int = 0, xctrace_rc: int = 0):
    def _run(cmd: list[str], timeout_s: float):
        if "devicectl" in cmd:
            if devicectl_rc != 0 or devicectl_obj is None:
                return subprocess.CompletedProcess(cmd, devicectl_rc or 1, "", "devicectl failed")
            out_idx = cmd.index("--json-output") + 1
            Path(cmd[out_idx]).write_text(json.dumps(devicectl_obj), encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if "xctrace" in cmd:
            return subprocess.CompletedProcess(cmd, xctrace_rc, xctrace_stdout, "" if xctrace_rc == 0 else "xctrace failed")
        raise AssertionError(f"Unexpected command: {cmd}")

    return _run


def _fake_doctor_passed(**_kw) -> dict:
    return {
        "schema_version": "canvas.doctor/2",
        "overall_status": "passed",
        "physical_transport_qualified": False,
        "host_arch": "arm64",
        "runtime_metadata": {"python_version": "3.12.0", "in_venv": True, "source": "test"},
        "summary": {"total_checks": 1, "blocking_failed_count": 0, "blocking_unknown_count": 0},
        "readiness": {},
        "checks": [{"id": "C1", "domain": "ios", "status": "passed", "blocking": True, "severity": "info"}],
    }


class TestIosDiscoveryParserAndMerge(unittest.TestCase):
    def test_non_darwin_returns_not_applicable_without_running_xcrun(self) -> None:
        called = False

        def _should_not_run(cmd: list[str], timeout_s: float):
            nonlocal called
            called = True
            raise AssertionError("xcrun must not run on non-Darwin")

        res = ios_discovery.discover_ios_devices(run_cmd=_should_not_run, platform_override="win32")
        self.assertEqual(res["status"], "not_applicable")
        self.assertEqual(res["source"], "none")
        self.assertEqual(res["devices"], [])
        self.assertFalse(called)

    def test_br02_mixed_devicectl_and_xctrace_counts_only_one_connected_physical_iphone(self) -> None:
        dc = _devicectl_payload([
            _make_devicectl_entry(
                udid=UDID_A,
                identifier=COREDEVICE_UUID_A,
                name="DFU Phone 6",
                transport_type="wired",
                tunnel_state="connected",
            ),
            _make_devicectl_entry(
                udid=UDID_OFFLINE,
                identifier="77777777-8888-9999-AAAA-BBBBBBBBBBBB",
                name="Offline Test iPhone",
                transport_type="localNetwork",
                tunnel_state="disconnected",
            ),
            _make_devicectl_entry(
                udid=WATCH_UDID,
                identifier="88888888-8888-9999-AAAA-BBBBBBBBBBBB",
                name="Apple Watch",
                platform="watchOS",
                device_type="appleWatch",
                marketing_name="Apple Watch Series 10",
                product_type="Watch7,5",
            ),
            _make_devicectl_entry(
                udid=TV_UDID,
                identifier="99999999-8888-9999-AAAA-BBBBBBBBBBBB",
                name="Apple TV",
                platform="tvOS",
                device_type="appleTV",
                marketing_name="Apple TV 4K",
                product_type="AppleTV14,1",
            ),
            _make_devicectl_entry(
                udid=SIM_UUID_1,
                identifier=SIM_UUID_1,
                name="iPhone 16 Simulator",
                reality="simulated",
            ),
            _make_devicectl_entry(
                udid=None,
                identifier=COREDEVICE_UUID_B,
                name="No-UDID CoreDevice Only",
                transport_type="wired",
            ),
        ])
        res = ios_discovery.discover_ios_devices(
            run_cmd=_fake_runner_for(dc, MIXED_XCTRACE),
            platform_override="darwin",
        )
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["source"], "devicectl")
        self.assertEqual(len(res["devices"]), 1)
        dev = res["devices"][0]
        self.assertEqual(dev["udid"], UDID_A)
        self.assertEqual(dev["coredevice_id"], COREDEVICE_UUID_A)
        self.assertNotEqual(dev["udid"], dev["coredevice_id"])
        self.assertEqual(dev["transport"], "USB")
        self.assertTrue(dev["transport_verified"])
        self.assertEqual(dev["os_version"], "26.6.1")
        self.assertEqual(dev["os_build"], "23G100")
        self.assertEqual(len(res["offline_devices"]), 1)
        self.assertEqual(res["offline_devices"][0]["udid"], UDID_OFFLINE)
        # Watch, TV, Simulator, and missing-UDID entry all excluded (4)
        self.assertEqual(res["excluded_count"], 4)

    def test_xctrace_fallback_excludes_macs_watch_tv_vision_simulators_and_unknown_host(self) -> None:
        res = ios_discovery.discover_ios_devices(
            run_cmd=_fake_runner_for(None, MIXED_XCTRACE, devicectl_rc=1),
            platform_override="darwin",
        )
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["source"], "xctrace")
        self.assertEqual(len(res["devices"]), 1)
        dev = res["devices"][0]
        self.assertEqual(dev["udid"], UDID_A)
        self.assertEqual(dev["name"], "DFU Phone 6")
        self.assertEqual(dev["transport"], "Connected (transport unverified)")
        self.assertFalse(dev["transport_verified"])
        self.assertEqual(dev["coredevice_id"], "")
        self.assertEqual(len(res["offline_devices"]), 1)
        self.assertEqual(res["offline_devices"][0]["udid"], UDID_OFFLINE)
        self.assertEqual(res["excluded_count"], 6)

    def test_duplicate_labels_and_usb_wireless_dedup_and_unicode_names(self) -> None:
        dc = _devicectl_payload([
            _make_devicectl_entry(
                udid=UDID_A,
                identifier=COREDEVICE_UUID_A,
                name="Lab iPhone",
                transport_type="localNetwork",
                tunnel_state="connected",
            ),
            _make_devicectl_entry(
                udid=UDID_A,
                identifier=COREDEVICE_UUID_A,
                name="Lab iPhone",
                transport_type="wired",
                tunnel_state="connected",
            ),
            _make_devicectl_entry(
                udid=UDID_B,
                identifier=COREDEVICE_UUID_B,
                name="Lab iPhone",
                transport_type="localNetwork",
                tunnel_state="connected",
            ),
            _make_devicectl_entry(
                udid=LEGACY_UDID_C,
                identifier="CCCCCCCC-1111-2222-3333-444444444444",
                name="Café’s iPhone (2)",
                transport_type=None,
                tunnel_state="connected",
            ),
        ])
        res = ios_discovery.discover_ios_devices(
            run_cmd=_fake_runner_for(dc, "", xctrace_rc=1),
            platform_override="darwin",
        )
        self.assertEqual(res["status"], "ok")
        self.assertEqual(len(res["devices"]), 3)
        by_udid = {d["udid"]: d for d in res["devices"]}
        # Same UDID over wireless + wired -> deduplicated to USB
        self.assertEqual(by_udid[UDID_A]["transport"], "USB")
        self.assertTrue(by_udid[UDID_A]["transport_verified"])
        # Distinct UDID with identical display name -> kept separate as Wireless
        self.assertEqual(by_udid[UDID_B]["transport"], "Wireless")
        self.assertTrue(by_udid[UDID_B]["transport_verified"])
        # Connected with missing transportType -> honest unverified transport
        self.assertEqual(by_udid[LEGACY_UDID_C]["transport"], "Connected (transport unverified)")
        self.assertFalse(by_udid[LEGACY_UDID_C]["transport_verified"])
        self.assertEqual(by_udid[LEGACY_UDID_C]["name"], "Café’s iPhone (2)")

    def test_host_only_xctrace_output_and_temp_file_cleanup_on_timeout(self) -> None:
        host_only = f"""== Devices ==
Synthetic Lab Mac (26.2) ({MAC_UUID_1})
Other MacBook Pro (15.4) ({MAC_UUID_2})
"""
        res = ios_discovery.discover_ios_devices(
            run_cmd=_fake_runner_for(None, host_only, devicectl_rc=1),
            platform_override="darwin",
        )
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["devices"], [])
        self.assertEqual(res["excluded_count"], 2)

        seen_tmp_paths: list[Path] = []

        def _timeout_runner(cmd: list[str], timeout_s: float):
            if "devicectl" in cmd:
                seen_tmp_paths.append(Path(cmd[cmd.index("--json-output") + 1]))
            raise subprocess.TimeoutExpired(cmd, timeout_s)

        err_res = ios_discovery.discover_ios_devices(run_cmd=_timeout_runner, platform_override="darwin")
        self.assertEqual(err_res["status"], "error")
        self.assertTrue(seen_tmp_paths)
        self.assertFalse(seen_tmp_paths[0].exists(), "Temp devicectl JSON must be deleted in finally")

    def test_missing_xcrun_returns_unavailable(self) -> None:
        def _missing(cmd: list[str], timeout_s: float):
            raise FileNotFoundError("xcrun not found")

        res = ios_discovery.discover_ios_devices(run_cmd=_missing, platform_override="darwin")
        self.assertEqual(res["status"], "unavailable")
        self.assertEqual(res["source"], "none")


class TestReconciliationAndWorkbench(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="puma-ios-rec-")
        self._orig_data = wb.DATA
        self._orig_preview = wb.PREVIEW_ONLY
        wb.DATA = Path(self._tmp.name)
        wb.PREVIEW_ONLY = False
        wb.setup()
        fs.ensure_schema()

    def tearDown(self) -> None:
        wb.DATA = self._orig_data
        wb.PREVIEW_ONLY = self._orig_preview
        self._tmp.cleanup()

    def test_python_resolution_priority(self) -> None:
        tmp_path = Path(self._tmp.name)
        custom_py = tmp_path / "custom_python"
        custom_py.write_text("", encoding="utf-8")
        with mock.patch.dict(os.environ, {"PUMA_PYTHON": str(custom_py)}):
            self.assertEqual(wb._resolve_python(), custom_py)
        with mock.patch.dict(os.environ, {"PUMA_PYTHON": str(tmp_path / "does_not_exist")}):
            resolved = wb._resolve_python()
            self.assertIsInstance(resolved, Path)
            self.assertTrue(resolved.name.startswith("python"))

    def test_manual_registration_rejects_forged_provenance_and_keeps_blank_last_seen(self) -> None:
        for forged in ("adb_discovery", "ios_discovery", "xcrun_discovery"):
            with self.assertRaises(PermissionError):
                farm_domain.register_device({
                    "alias": "Forged",
                    "platform": "ios",
                    "origin_provenance": forged,
                })
        rec = farm_domain.register_device({
            "alias": "DFU Phone 6",
            "platform": "ios",
            "form_factor": "physical",
            "serial": UDID_A,
        })
        did = rec["device"]["id"]
        stored = next(d for d in wb.devices() if d["id"] == did)
        self.assertEqual(stored["last_seen"], "")
        self.assertEqual(stored["device_origin"], "unknown")
        self.assertEqual(stored["origin_provenance"], "manual_registration")
        # Manual serial must NOT satisfy direct_hardware_sha256 before live discovery
        self.assertEqual(direct_hardware_sha256(did), "")

    def test_br03_reconciles_by_udid_preserves_metadata_and_survives_offline_reconnect(self) -> None:
        persona = farm_domain.save_persona({"name": "DFU Persona"})
        rec = farm_domain.register_device({
            "alias": "DFU Phone 6",
            "platform": "ios",
            "form_factor": "physical",
            "serial": UDID_A,
            "persona_id": persona["id"],
            "purpose": "BR-03 lane alpha",
            "notes": "Keep me across reconnect",
        })
        did = rec["device"]["id"]
        with wb.transaction() as db:
            db.execute(
                """INSERT INTO scenarios(id, name, revision, seed, body, updated_at, created_at)
                   VALUES ('scn-link', 'Linked Scenario', 1, 0, ?, ?, ?)""",
                (json.dumps({"nodes": [{"id": "n1", "device_id": did}]}), wb.now(), wb.now()),
            )
            db.execute(
                """INSERT INTO activity_events
                   (id, device_id, epoch_id, occurred_at, occurred_tz_offset, recorded_at,
                    source, actor, activity_type, summary, details_json)
                   VALUES ('ev-keep', ?, ?, ?, '+00:00', ?, 'manual', 'tester', 'other', 'Pre-discovery note', '{}')""",
                (did, rec["active_epoch_id"], wb.now(), wb.now()),
            )

        online_res = {
            "status": "ok",
            "source": "devicectl",
            "error": "",
            "excluded_count": 0,
            "checked_utc": wb.now(),
            "devices": [{
                "udid": UDID_A,
                "coredevice_id": COREDEVICE_UUID_A,
                "name": "iPhone (Xcode Name)",
                "platform": "ios",
                "ios_platform": "iOS",
                "device_type": "iPhone",
                "model": "iPhone 15 Pro",
                "product_type": "iPhone16,1",
                "manufacturer": "Apple",
                "os_version": "26.6.1",
                "os_build": "23G100",
                "state": "device",
                "transport": "USB",
                "transport_verified": True,
                "pairing_state": "paired",
                "tunnel_state": "connected",
                "source": "devicectl",
            }],
            "offline_devices": [],
        }

        with (
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch.object(wb, "_adb", side_effect=FileNotFoundError("adb missing")),
            mock.patch.object(ios_discovery, "discover_ios_devices", return_value=online_res),
        ):
            found = wb.discover_devices(force=True)

        self.assertEqual(len(found), 1)
        dev = found[0]
        self.assertEqual(dev["id"], did)
        self.assertEqual(dev["alias"], "DFU Phone 6")
        self.assertEqual(dev["serial"], UDID_A)
        self.assertEqual(dev["coredevice_id"], COREDEVICE_UUID_A)
        self.assertNotEqual(dev["serial"], COREDEVICE_UUID_A)
        self.assertEqual(dev["state"], "device")
        self.assertEqual(dev["device_origin"], "physical")
        self.assertEqual(dev["origin_provenance"], "ios_discovery")
        self.assertEqual(dev["platform"], "ios")
        self.assertEqual(dev["transport"], "USB")
        self.assertEqual(dev["persona_id"], persona["id"])
        self.assertEqual(dev["purpose"], "BR-03 lane alpha")
        self.assertEqual(dev["notes"], "Keep me across reconnect")
        self.assertTrue(dev["last_seen"])
        first_seen_ts = dev["last_seen"]

        # Confirmed hardware_serial matches UDID (NOT CoreDevice UUID)
        expected_sha = hashlib.sha256(UDID_A.encode("utf-8")).hexdigest()
        self.assertEqual(direct_hardware_sha256(did), expected_sha)
        with wb.transaction() as db:
            aliases = {
                (r["alias_type"], r["alias_value"]): r["confirmed"]
                for r in db.execute("SELECT alias_type, alias_value, confirmed FROM device_identifier_aliases WHERE device_id=?", (did,)).fetchall()
            }
            self.assertEqual(aliases[("hardware_serial", UDID_A)], 1)
            self.assertEqual(aliases[("coredevice_id", COREDEVICE_UUID_A)], 1)
            self.assertTrue(db.execute("SELECT 1 FROM activity_events WHERE id='ev-keep'").fetchone())
            self.assertTrue(db.execute("SELECT 1 FROM scenarios WHERE id='scn-link'").fetchone())

        # Disconnect during refresh -> offline, last_seen preserved, metadata preserved
        offline_res = {**online_res, "devices": [], "offline_devices": []}
        with (
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch.object(wb, "_adb", side_effect=FileNotFoundError("adb missing")),
            mock.patch.object(ios_discovery, "discover_ios_devices", return_value=offline_res),
        ):
            after_off = wb.discover_devices(force=True)
        self.assertEqual(after_off[0]["id"], did)
        self.assertEqual(after_off[0]["state"], "offline")
        self.assertEqual(after_off[0]["last_seen"], first_seen_ts)
        self.assertEqual(after_off[0]["alias"], "DFU Phone 6")

        # Reconnect over xctrace-only -> keeps saved coredevice_id and alias, honest transport
        xt_only = {
            **online_res,
            "source": "xctrace",
            "devices": [{
                **online_res["devices"][0],
                "coredevice_id": "",
                "model": "iPhone",
                "transport": "Connected (transport unverified)",
                "transport_verified": False,
                "source": "xctrace",
            }],
        }
        with (
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch.object(wb, "_adb", side_effect=FileNotFoundError("adb missing")),
            mock.patch.object(ios_discovery, "discover_ios_devices", return_value=xt_only),
        ):
            after_re = wb.discover_devices(force=True)
        self.assertEqual(after_re[0]["id"], did)
        self.assertEqual(after_re[0]["state"], "device")
        self.assertEqual(after_re[0]["alias"], "DFU Phone 6")
        self.assertEqual(after_re[0]["coredevice_id"], COREDEVICE_UUID_A)
        self.assertEqual(after_re[0]["model"], "iPhone 15 Pro")
        self.assertEqual(after_re[0]["transport"], "Connected (transport unverified)")

    def test_never_matches_by_display_alias_and_detects_duplicate_udid_conflict(self) -> None:
        rec1 = farm_domain.register_device({
            "alias": "Lab iPhone",
            "platform": "ios",
            "form_factor": "physical",
            "serial": UDID_A,
        })
        did1 = rec1["device"]["id"]

        # Discovered phone shares display alias "Lab iPhone" but has UDID_B -> must be separate device!
        scan_b = {
            "status": "ok",
            "source": "devicectl",
            "error": "",
            "excluded_count": 0,
            "checked_utc": wb.now(),
            "devices": [{
                "udid": UDID_B,
                "coredevice_id": COREDEVICE_UUID_B,
                "name": "Lab iPhone",
                "platform": "ios",
                "model": "iPhone 16",
                "os_version": "26.6.1",
                "state": "device",
                "transport": "Wireless",
                "transport_verified": True,
                "source": "devicectl",
            }],
            "offline_devices": [],
        }
        with (
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch.object(wb, "_adb", side_effect=FileNotFoundError("adb missing")),
            mock.patch.object(ios_discovery, "discover_ios_devices", return_value=scan_b),
        ):
            found = wb.discover_devices(force=True)
        self.assertEqual(len(found), 2)
        by_serial = {d["serial"]: d for d in found}
        self.assertEqual(by_serial[UDID_A]["id"], did1)
        self.assertEqual(by_serial[UDID_A]["state"], "unknown")
        self.assertNotEqual(by_serial[UDID_B]["id"], did1)

        # Two saved records claiming UDID_A via alias -> reconciliation ambiguity emitted
        rec_dup = farm_domain.register_device({
            "alias": "Duplicate Claim",
            "platform": "ios",
            "form_factor": "physical",
            "serial": "",
        })
        with wb.transaction() as db:
            db.execute(
                """INSERT INTO device_identifier_aliases
                   (id, device_id, alias_type, alias_value, confirmed, first_seen, last_seen, notes)
                   VALUES ('al-dup', ?, 'hardware_serial', ?, 1, ?, ?, 'Conflict fixture')""",
                (rec_dup["device"]["id"], UDID_A, wb.now(), wb.now()),
            )
        scan_a = {**scan_b, "devices": [{**scan_b["devices"][0], "udid": UDID_A, "name": "DFU Phone 6"}]}
        with (
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch.object(wb, "_adb", side_effect=FileNotFoundError("adb missing")),
            mock.patch.object(ios_discovery, "discover_ios_devices", return_value=scan_a),
        ):
            wb.discover_devices(force=True)
        with wb.transaction() as db:
            amb = db.execute(
                "SELECT candidate_serial, matched_device_ids_json FROM device_reconciliations WHERE status='pending'"
            ).fetchall()
        matched_rows = [r for r in amb if r["candidate_serial"] == UDID_A]
        self.assertEqual(len(matched_rows), 1)
        self.assertEqual(set(json.loads(matched_rows[0]["matched_device_ids_json"])), {did1, rec_dup["device"]["id"]})

    def test_stale_discovery_generation_cannot_resurrect_disconnected_phone(self) -> None:
        gate_enter = threading.Event()
        gate_release = threading.Event()
        call_count = {"n": 0}

        def _ios_probe():
            call_count["n"] += 1
            if call_count["n"] == 1:
                gate_enter.set()
                gate_release.wait(timeout=5.0)
                return {
                    "status": "ok",
                    "source": "devicectl",
                    "error": "",
                    "excluded_count": 0,
                    "checked_utc": wb.now(),
                    "devices": [{
                        "udid": UDID_A,
                        "coredevice_id": COREDEVICE_UUID_A,
                        "name": "DFU Phone 6",
                        "platform": "ios",
                        "model": "iPhone 15 Pro",
                        "os_version": "26.6.1",
                        "state": "device",
                        "transport": "USB",
                        "transport_verified": True,
                        "source": "devicectl",
                    }],
                    "offline_devices": [],
                }
            return {
                "status": "ok",
                "source": "devicectl",
                "error": "",
                "excluded_count": 0,
                "checked_utc": wb.now(),
                "devices": [],
                "offline_devices": [],
            }

        # Seed previously discovered phone so gen 2 marks it offline.
        farm_domain.register_device({"alias": "DFU Phone 6", "platform": "ios", "serial": UDID_A})
        with wb.transaction() as db:
            db.execute(
                "UPDATE devices SET last_seen=?, details=? WHERE serial=?",
                (wb.now(), json.dumps({"state": "device", "platform": "ios", "device_origin": "physical", "origin_provenance": "ios_discovery", "transport": "USB", "model": "iPhone 15 Pro"}), UDID_A),
            )

        with (
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch.object(wb, "_adb", side_effect=FileNotFoundError("adb missing")),
            mock.patch.object(ios_discovery, "discover_ios_devices", side_effect=_ios_probe),
        ):
            t1 = threading.Thread(target=lambda: wb.discover_devices(force=True))
            t1.start()
            self.assertTrue(gate_enter.wait(timeout=3.0))
            # Newer forced scan runs and sees zero connected devices -> marks offline
            after_gen2 = wb.discover_devices(force=True)
            self.assertEqual(after_gen2[0]["state"], "offline")
            # Now release stale scan 1 -> must NOT resurrect the disconnected phone!
            gate_release.set()
            t1.join(timeout=3.0)

        final_devs = wb.devices()
        self.assertEqual(final_devs[0]["state"], "offline")

    def test_mixed_android_and_ios_in_both_orders_and_failed_xcrun_preserves_unavailable(self) -> None:
        ios_online = {
            "status": "ok",
            "source": "devicectl",
            "error": "",
            "excluded_count": 0,
            "checked_utc": wb.now(),
            "devices": [{
                "udid": UDID_A,
                "coredevice_id": COREDEVICE_UUID_A,
                "name": "DFU Phone 6",
                "platform": "ios",
                "model": "iPhone 15 Pro",
                "os_version": "26.6.1",
                "state": "device",
                "transport": "USB",
                "transport_verified": True,
                "source": "devicectl",
            }],
            "offline_devices": [],
        }

        def _fake_adb_online(*args, timeout=15):
            if args[:2] == ("devices", "-l"):
                return "List of devices attached\nANDROID001\tdevice model:Pixel_8\n"
            raise subprocess.TimeoutExpired(args, timeout)

        # Order 1: iOS discovered first (ADB missing)
        with (
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch.object(wb, "_adb", side_effect=FileNotFoundError("adb missing")),
            mock.patch.object(ios_discovery, "discover_ios_devices", return_value=ios_online),
        ):
            r1 = wb.discover_devices(force=True)
        self.assertEqual([d["platform"] for d in r1], ["ios"])

        # Order 2: Android added while iOS stays online -> both visible
        with (
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch.object(wb, "_adb", side_effect=_fake_adb_online),
            mock.patch.object(ios_discovery, "discover_ios_devices", return_value=ios_online),
        ):
            r2 = wb.discover_devices(force=True)
        self.assertEqual({d["platform"] for d in r2}, {"android", "ios"})

        # Failed xcrun marks iOS device 'unavailable' (never fakes online, never erases it), Android untouched
        ios_err = {**ios_online, "status": "error", "devices": [], "error": "xcrun exited with code 72"}
        with (
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch.object(wb, "_adb", side_effect=_fake_adb_online),
            mock.patch.object(ios_discovery, "discover_ios_devices", return_value=ios_err),
        ):
            r3 = wb.discover_devices(force=True)
        by_plat = {d["platform"]: d for d in r3}
        self.assertEqual(by_plat["ios"]["state"], "unavailable")
        self.assertEqual(by_plat["ios"]["discovery_status"], "error")
        self.assertIn("72", by_plat["ios"]["discovery_error"])
        self.assertEqual(wb.last_discovery_status()["ios"]["status"], "error")
        self.assertIn("android", by_plat)

    def test_farm_service_refresh_inventory_preserves_ios_fields_without_adb(self) -> None:
        ios_online = {
            "status": "ok",
            "source": "devicectl",
            "error": "",
            "excluded_count": 0,
            "checked_utc": wb.now(),
            "devices": [{
                "udid": UDID_A,
                "coredevice_id": COREDEVICE_UUID_A,
                "name": "DFU Phone 6",
                "platform": "ios",
                "model": "iPhone 15 Pro",
                "os_version": "26.6.1",
                "os_build": "23G100",
                "state": "device",
                "transport": "USB",
                "transport_verified": True,
                "source": "devicectl",
            }],
            "offline_devices": [],
        }
        with (
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch.object(fs.shutil, "which", return_value=None),
            mock.patch.object(wb, "_adb", side_effect=FileNotFoundError("adb missing")),
            mock.patch.object(ios_discovery, "discover_ios_devices", return_value=ios_online),
        ):
            res = fs.refresh_inventory(probe_adb=True, create_snapshots=False, force=True)
        self.assertFalse(res["adb_probed"])
        self.assertTrue(res["ios_probed"])
        self.assertEqual(len(res["devices"]), 1)
        dev = res["devices"][0]
        self.assertEqual(dev["platform"], "ios")
        self.assertEqual(dev["os_version"], "26.6.1")
        self.assertEqual(dev["coredevice_id"], COREDEVICE_UUID_A)
        self.assertEqual(dev["transport"], "USB")
        self.assertEqual(dev["origin_provenance"], "ios_discovery")
        self.assertEqual(dev["availability"], "ready")


class TestRemoteNodeAudit(unittest.TestCase):
    def test_remote_node_reuses_strict_xctrace_parser(self) -> None:
        parsed = remote_node._parse_xctrace_devices(MIXED_XCTRACE)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["udid"], UDID_A)
        self.assertEqual(parsed[0]["kind"], "physical_candidate")

    def test_remote_node_suppresses_ios_native_and_reports_unsupported_reason(self) -> None:
        with tempfile.TemporaryDirectory(prefix="puma-rn-ios-") as tmpdir:
            rt = RemoteNodeRuntime(
                node_id="node-ios-audit",
                platform_target="ios",
                workdir=Path(tmpdir),
                enable_native_ios=True,
                host_os_override="Darwin",
                doctor_runner=_fake_doctor_passed,
            )
            self.assertTrue(rt.native_ios_enabled)
            pkt = rt.qualify(platform_filter="ios")
            self.assertNotIn("ios_native", pkt["action_families"])
            self.assertFalse(pkt["native_ios_executor_wired"])
            self.assertTrue(any("unsupported_remote_native_ios" in c for c in pkt["constraints"]))

            body, _dedup, status = rt.submit_job({
                "node_id": "node-ios-audit",
                "scenario_run_id": "run-1",
                "step_id": "s1",
                "device_id": "dev-1",
                "idempotency_key": "k-ios-1",
                "action_id": "ios.safari.open",
                "execution_channel": "ios_native",
            })
            self.assertEqual(status, 400)
            self.assertEqual(body.get("reason"), "unsupported_remote_native_ios")
            self.assertEqual(body.get("error_code"), "unsupported_remote_native_ios")


if __name__ == "__main__":
    unittest.main()
