"""Unit tests for puma_canvas.version_policy, runner live-version checks, and observation persistence."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import action_runner
import migrations
import workbench as wb
from puma_canvas import version_policy as vp
from puma_canvas.engine import result_recording

PINNED_COMMIT = "2692ddc896c624d12ea8f8c877948992375cb877"
SYNTH_UDID = "00008110-0000000000000006"
NOW = datetime(2026, 12, 31, 12, 0, 0, tzinfo=timezone.utc)


def _ios_safari_def() -> dict:
    return {
        "id": "ios_safari",
        "name": "Safari",
        "package": "com.apple.mobilesafari",
        "platform": "ios",
        "version": "26.2",
        "commit": PINNED_COMMIT,
        "actions": [{"id": "visit_url_new_tab", "label": "Visit URL in new tab"}],
    }


def _ios_whatsapp_def() -> dict:
    return {
        "id": "ios_whatsapp",
        "name": "WhatsApp (iOS)",
        "package": "net.whatsapp.WhatsApp",
        "platform": "ios",
        "version": "26.38.74",
        "commit": PINNED_COMMIT,
        "actions": [{"id": "send_message", "label": "Send message"}],
    }


def _ios_telegram_def() -> dict:
    return {
        "id": "ios_telegram",
        "name": "Telegram (iOS)",
        "package": "ph.telegra.Telegraph",
        "platform": "ios",
        "version": "13.0",
        "commit": PINNED_COMMIT,
        "actions": [{"id": "send_message", "label": "Send message"}],
    }


def _android_chrome_def() -> dict:
    return {
        "id": "google_chrome",
        "name": "Google Chrome",
        "package": "com.android.chrome",
        "platform": "android",
        "version": "131.0.6778.135",
        "commit": PINNED_COMMIT,
        "actions": [{"id": "visit_url_new_tab", "label": "Visit URL in new tab"}],
    }


def _ios_device(**overrides) -> dict:
    base = {
        "id": "dev-dfu-6",
        "alias": "DFU Phone 6",
        "serial": SYNTH_UDID,
        "platform": "ios",
        "device_origin": "physical",
        "origin_provenance": "ios_discovery",
        "active_epoch_id": "ep-dfu6-1",
        "os_version": "26.6.1",
        "last_seen": (NOW - timedelta(minutes=2)).isoformat(),
        "packages": [],
    }
    base.update(overrides)
    return base


class TestVersionPolicyPureLogic(unittest.TestCase):
    def test_compare_versions_preserves_patch_precision(self) -> None:
        self.assertEqual(vp.compare_versions("26.2", "26.2"), vp.STATUS_EXACT_MATCH)
        self.assertEqual(vp.compare_versions("26.2", "26.2.1"), vp.STATUS_KNOWN_MISMATCH)
        self.assertEqual(vp.compare_versions("26.2", "26.2.0"), vp.STATUS_KNOWN_MISMATCH)
        self.assertEqual(vp.compare_versions("26.6.1", "26.2"), vp.STATUS_KNOWN_MISMATCH)
        self.assertEqual(vp.compare_versions("", "26.2"), vp.STATUS_UNKNOWN)
        self.assertEqual(vp.compare_versions("26.2", ""), vp.STATUS_UNKNOWN)
        self.assertEqual(vp.compare_versions("unknown", "26.2"), vp.STATUS_UNKNOWN)

    def test_bundled_vs_third_party_ios_classification(self) -> None:
        self.assertEqual(
            set(vp.BUNDLED_IOS_APPS.keys()),
            {
                "ios_safari",
                "ios_apple_maps",
                "ios_calendar",
                "ios_contacts",
                "ios_messages",
                "ios_reminders",
                "ios_settings",
                "ios_app_store",
            },
        )
        for app_id, bundle_id in vp.BUNDLED_IOS_APPS.items():
            self.assertTrue(vp.is_bundled_ios_app(app_id, bundle_id), msg=app_id)
        for app_id, bundle_id in (
            ("ios_whatsapp", "net.whatsapp.WhatsApp"),
            ("ios_telegram", "ph.telegra.Telegraph"),
        ):
            self.assertNotIn(app_id, vp.BUNDLED_IOS_APPS)
            self.assertIn(app_id, vp.THIRD_PARTY_IOS_APPS)
            self.assertFalse(vp.is_bundled_ios_app(app_id, bundle_id))

    def test_dr01_bundled_ios_os_derived_decision_and_grouping(self) -> None:
        scn = {
            "nodes": [
                {
                    "id": f"n{i}",
                    "kind": "action",
                    "app_id": "ios_safari",
                    "action_id": "visit_url_new_tab",
                    "label": f"Step {i}",
                    "device_id": "dev-dfu-6",
                }
                for i in (1, 2, 3)
            ]
        }
        devs = {"dev-dfu-6": _ios_device()}
        defs = {"ios_safari": _ios_safari_def()}
        decisions = vp.evaluate_plan_versions(
            scn, devs, defs, host_os="darwin", strict_profile=False, profile_scope="normal", now_dt=NOW
        )
        self.assertEqual(len(decisions), 3)
        for dec in decisions:
            self.assertEqual(dec["schema_version"], vp.SCHEMA_VERSION)
            self.assertEqual(dec["status"], vp.STATUS_KNOWN_MISMATCH)
            self.assertEqual(dec["observed_version"], "26.6.1")
            self.assertEqual(dec["pinned_version"], "26.2")
            self.assertEqual(dec["observation_source"], "ios_os_derived_bundled_app")
            self.assertIs(dec["is_os_derived"], True)
            self.assertEqual(
                dec["observation_label"],
                "iOS 26.6.1 reported for Safari (OS-derived; Safari is bundled with iOS)",
            )
            self.assertIs(dec["action_eligible"], False)
            self.assertIs(dec["exception_eligible"], True)
            self.assertIs(dec["remember_eligible"], True)
            self.assertEqual(dec["remember_ineligible_reason"], "")
            self.assertIs(dec["requires_consent_to_observe"], False)
            self.assertEqual(dec["hardware_serial_sha256"], hashlib.sha256(SYNTH_UDID.encode()).hexdigest())
            self.assertNotIn(SYNTH_UDID, json.dumps(dec))

        grouped = vp.group_version_decisions(decisions)
        self.assertEqual(len(grouped), 1)
        self.assertEqual(grouped[0]["count"], 3)
        self.assertEqual(grouped[0]["action_ids"], ["visit_url_new_tab"])
        self.assertEqual(grouped[0]["node_ids"], ["n1", "n2", "n3"])
        self.assertIs(grouped[0]["exception_eligible"], True)
        self.assertIs(grouped[0]["remember_eligible"], True)

    def test_third_party_ios_never_gets_os_fallback(self) -> None:
        dev = _ios_device(os_version="26.6.1", packages=[])
        for app_def in (_ios_whatsapp_def(), _ios_telegram_def()):
            dec = vp.evaluate_node_version_decision(
                app_def=app_def,
                device=dev,
                action_id="send_message",
                host_os="darwin",
                observations=[
                    # Even a spoofed OS-derived row must be ignored for third-party apps.
                    {
                        "app_id": app_def["id"],
                        "package_name": app_def["package"],
                        "observed_version": "26.6.1",
                        "observation_source": "ios_os_derived_bundled_app",
                        "is_os_derived": True,
                        "observed_at": NOW.isoformat(),
                    }
                ],
                now_dt=NOW,
            )
            self.assertEqual(dec["status"], vp.STATUS_UNKNOWN, msg=app_def["id"])
            self.assertEqual(dec["observed_version"], "")
            self.assertIs(dec["is_os_derived"], False)
            self.assertIs(dec["action_eligible"], False)
            self.assertIs(dec["exception_eligible"], False)
            self.assertIs(dec["remember_eligible"], False)
            self.assertIs(dec["requires_consent_to_observe"], True)
            self.assertIn("XCUITest", dec["observe_effect_disclosure"])
            self.assertTrue(dec["observation_label"].startswith("No trusted version reading for "))

    def test_stale_manual_unknown_and_conflicting_states(self) -> None:
        # Manual registration with blank last_seen => unknown (never usable).
        dec_manual = vp.evaluate_node_version_decision(
            app_def=_ios_safari_def(),
            device=_ios_device(last_seen="", origin_provenance="manual_registration"),
            action_id="visit_url_new_tab",
            host_os="darwin",
            now_dt=NOW,
        )
        self.assertEqual(dec_manual["status"], vp.STATUS_UNKNOWN)
        self.assertIs(dec_manual["exception_eligible"], False)
        self.assertIs(dec_manual["remember_eligible"], False)

        # Observation older than 24h => stale.
        stale_ts = (NOW - timedelta(hours=30)).isoformat()
        dec_stale = vp.evaluate_node_version_decision(
            app_def=_ios_safari_def(),
            device=_ios_device(last_seen=stale_ts),
            action_id="visit_url_new_tab",
            host_os="darwin",
            now_dt=NOW,
        )
        self.assertEqual(dec_stale["status"], vp.STATUS_STALE)
        self.assertIs(dec_stale["action_eligible"], False)
        self.assertIs(dec_stale["exception_eligible"], False)
        self.assertIs(dec_stale["remember_eligible"], False)

        # Fresh distinct sources disagreeing (os_version 26.6.1 vs ios_session_capabilities 26.5.0) => conflicting.
        dec_conflict = vp.evaluate_node_version_decision(
            app_def=_ios_safari_def(),
            device=_ios_device(),
            action_id="visit_url_new_tab",
            host_os="darwin",
            observations=[
                {
                    "app_id": "ios_safari",
                    "package_name": "com.apple.mobilesafari",
                    "observed_version": "26.5.0",
                    "observation_source": "ios_session_capabilities",
                    "is_os_derived": False,
                    "observed_at": (NOW - timedelta(minutes=1)).isoformat(),
                }
            ],
            now_dt=NOW,
        )
        self.assertEqual(dec_conflict["status"], vp.STATUS_CONFLICTING)
        self.assertEqual(len(dec_conflict["conflicting_readings"]), 2)
        self.assertIs(dec_conflict["action_eligible"], False)
        self.assertIs(dec_conflict["exception_eligible"], False)
        self.assertIs(dec_conflict["remember_eligible"], False)

    def test_remember_eligible_rejects_weak_identity_strict_blockers_and_bundle(self) -> None:
        cases = [
            ("manual_origin", _ios_device(origin_provenance="manual_registration"), _ios_safari_def(), False, ()),
            ("synthetic_origin", _ios_device(device_origin="synthetic"), _ios_safari_def(), False, ()),
            ("missing_serial", _ios_device(serial=""), _ios_safari_def(), False, ()),
            ("generic_serial", _ios_device(serial="unknown"), _ios_safari_def(), False, ()),
            ("missing_epoch", _ios_device(active_epoch_id=""), _ios_safari_def(), False, ()),
            ("strict_profile", _ios_device(), _ios_safari_def(), True, ()),
            ("unrelated_blocker", _ios_device(), _ios_safari_def(), False, ("ios_device_offline",)),
            ("bundle_path", _ios_device(), {**_ios_safari_def(), "bundle_path": "/tmp/bundle"}, False, ()),
            ("bad_commit", _ios_device(), {**_ios_safari_def(), "commit": "not-a-commit"}, False, ()),
        ]
        for label, dev, app_def, strict_prof, blockers in cases:
            with self.subTest(case=label):
                dec = vp.evaluate_node_version_decision(
                    app_def=app_def,
                    device=dev,
                    action_id="visit_url_new_tab",
                    host_os="darwin",
                    strict_profile=strict_prof,
                    unrelated_blockers=blockers,
                    now_dt=NOW,
                )
                self.assertIs(dec["remember_eligible"], False, msg=dec)
                self.assertTrue(dec["remember_ineligible_reason"], msg=label)

    def test_android_exact_match_and_mismatch(self) -> None:
        dev_ok = {
            "id": "dev-and-1",
            "alias": "Pixel Lab",
            "serial": "ANDROID-SYNTH-0001",
            "platform": "android",
            "device_origin": "physical",
            "origin_provenance": "adb_discovery",
            "active_epoch_id": "ep-and-1",
            "android": "15",
            "last_seen": NOW.isoformat(),
            "package_scan": NOW.isoformat(),
            "packages": [{"package": "com.android.chrome", "app_version": "131.0.6778.135", "app_build": "677813533"}],
        }
        dec_ok = vp.evaluate_node_version_decision(
            app_def=_android_chrome_def(),
            device=dev_ok,
            action_id="visit_url_new_tab",
            host_os="win32",
            now_dt=NOW,
        )
        self.assertEqual(dec_ok["status"], vp.STATUS_EXACT_MATCH)
        self.assertIs(dec_ok["action_eligible"], True)
        self.assertIs(dec_ok["is_os_derived"], False)
        self.assertEqual(dec_ok["observation_label"], "Google Chrome 131.0.6778.135 (677813533)")

        dev_drift = {
            **dev_ok,
            "packages": [{"package": "com.android.chrome", "app_version": "132.0.0.1", "app_build": "683400001"}],
        }
        dec_drift = vp.evaluate_node_version_decision(
            app_def=_android_chrome_def(),
            device=dev_drift,
            action_id="visit_url_new_tab",
            host_os="win32",
            now_dt=NOW,
        )
        self.assertEqual(dec_drift["status"], vp.STATUS_KNOWN_MISMATCH)
        self.assertIs(dec_drift["exception_eligible"], True)
        self.assertIs(dec_drift["remember_eligible"], True)


class TestVersionPolicyPersistence(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="puma-vp-db-")
        self._orig_data = wb.DATA
        self._orig_preview = wb.PREVIEW_ONLY
        wb.DATA = Path(self._tmp.name).resolve()
        wb.PREVIEW_ONLY = False
        wb.setup()

    def tearDown(self) -> None:
        wb.DATA = self._orig_data
        wb.PREVIEW_ONLY = self._orig_preview
        self._tmp.cleanup()

    def test_migration_keeps_schema_version_13_and_creates_additive_tables(self) -> None:
        with wb.transaction() as db:
            ver = db.execute("PRAGMA user_version").fetchone()[0]
            self.assertEqual(ver, migrations.SCHEMA_VERSION)
            self.assertEqual(ver, 13)
            tables = {
                r[0]
                for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            self.assertIn("device_version_observations", tables)
            self.assertIn("local_version_exceptions", tables)

    def test_observation_record_hashes_serial_and_skips_third_party_os_derived(self) -> None:
        with wb.transaction() as db:
            row = vp.record_version_observation(
                db,
                device_id="dev-dfu-6",
                epoch_id="ep-dfu6-1",
                hardware_serial=SYNTH_UDID,
                platform="ios",
                host_os="darwin",
                app_id="ios_safari",
                app_name="Safari",
                package_name="com.apple.mobilesafari",
                observed_version="26.6.1",
                observation_source="ios_os_derived_bundled_app",
                is_os_derived=True,
                observed_at=NOW.isoformat(),
                run_id="WB-test01",
            )
            self.assertIsNotNone(row)
            self.assertEqual(row["hardware_serial_sha256"], hashlib.sha256(SYNTH_UDID.encode()).hexdigest())
            self.assertNotIn(SYNTH_UDID, json.dumps(row))
            # Third-party OS-derived observation refused.
            blocked = vp.record_version_observation(
                db,
                device_id="dev-dfu-6",
                platform="ios",
                app_id="ios_whatsapp",
                package_name="net.whatsapp.WhatsApp",
                observed_version="26.6.1",
                observation_source="ios_os_derived_bundled_app",
                is_os_derived=True,
            )
            self.assertIsNone(blocked)
            # Error/unavailable source refused.
            self.assertIsNone(
                vp.record_version_observation(
                    db,
                    device_id="dev-dfu-6",
                    platform="ios",
                    app_id="ios_safari",
                    package_name="com.apple.mobilesafari",
                    observed_version="26.6.1",
                    observation_source="error:RuntimeError",
                )
            )
            fetched = vp.get_latest_observations(db, "dev-dfu-6", "ios_safari", "com.apple.mobilesafari")
            self.assertEqual(len(fetched), 1)
            self.assertEqual(fetched[0]["observed_version"], "26.6.1")
            self.assertIs(fetched[0]["is_os_derived"], True)

    def test_wifi_adb_endpoint_serial_not_treated_as_hardware_serial(self) -> None:
        wifi_dev = {
            "id": "dev-wifi-1",
            "alias": "Wi-Fi Test Phone",
            "platform": "android",
            "serial": "192.0.2.55:5555",
            "hardware_serial": "",
            "os_version": "15",
            "device_origin": "adb_discovery",
            "last_seen": NOW.isoformat(),
            "package_scan": NOW.isoformat(),
            "packages": [
                {
                    "package": "com.android.chrome",
                    "app_version": "131.0.6778.104",
                    "source": "adb_dumpsys_package",
                }
            ],
        }
        chrome_app = {
            "id": "android_chrome",
            "name": "Chrome",
            "platform": "android",
            "package": "com.android.chrome",
            "version": "130.0.6723.58",
            "commit": PINNED_COMMIT,
            "actions": {"visit_url": {"id": "visit_url"}},
        }
        dec = vp.evaluate_node_version_decision(
            app_def=chrome_app,
            device=wifi_dev,
            action_id="visit_url",
            host_os="win32",
            now_dt=NOW,
            profile_scope="normal",
        )
        self.assertEqual(dec["status"], vp.STATUS_KNOWN_MISMATCH)
        self.assertEqual(dec["hardware_serial_sha256"], "")
        self.assertEqual(dec["endpoint_sha256"], hashlib.sha256(b"192.0.2.55:5555").hexdigest())
        self.assertIs(dec["remember_eligible"], False)
        self.assertTrue(vp.is_non_hardware_serial("emulator-5554"))
        self.assertTrue(vp.is_non_hardware_serial("adb-ABC123._adb-tls-connect._tcp"))
        self.assertFalse(vp.is_non_hardware_serial(SYNTH_UDID))

    def test_exception_lifecycle_and_strict_invalidation_matrix(self) -> None:
        base_dev = _ios_device()
        base_app = _ios_safari_def()
        base_dec = vp.evaluate_node_version_decision(
            app_def=base_app,
            device=base_dev,
            action_id="visit_url_new_tab",
            host_os="darwin",
            now_dt=NOW,
            profile_scope="normal",
        )
        with wb.transaction() as db:
            exc = vp.create_local_version_exception(
                db,
                base_dec,
                profile_scope="normal",
                action_ids=["visit_url_new_tab", "bookmark_page"],
                ttl_days=30,
                now_dt=NOW,
            )
            self.assertNotIn(SYNTH_UDID, json.dumps(exc))
            self.assertEqual(exc["action_ids"], ["bookmark_page", "visit_url_new_tab"])
            self.assertIs(exc["active"], True)

            # Exact match and action subset match.
            matched = vp.find_matching_exception(db, base_dec, profile_scope="normal", now_dt=NOW + timedelta(days=1))
            self.assertIsNotNone(matched)
            self.assertEqual(matched["id"], exc["id"])

            # Invalidation matrix.
            invalid_cases = [
                ("wrong_profile_scope", base_dec, "strict", NOW),
                ("expired", base_dec, "normal", NOW + timedelta(days=31)),
                ("changed_device_id", {**base_dec, "device_id": "dev-other"}, "normal", NOW),
                ("changed_epoch_id", {**base_dec, "epoch_id": "ep-dfu6-2"}, "normal", NOW),
                ("changed_hw_sha", {**base_dec, "hardware_serial_sha256": "b" * 64}, "normal", NOW),
                ("changed_endpoint_sha", {**base_dec, "endpoint_sha256": "c" * 64}, "normal", NOW),
                ("changed_host_os", {**base_dec, "host_os": "win32"}, "normal", NOW),
                ("changed_os_version", {**base_dec, "os_version": "26.7.0"}, "normal", NOW),
                ("changed_observed_version", {**base_dec, "observed_version": "26.7.0"}, "normal", NOW),
                ("changed_pinned_version", {**base_dec, "pinned_version": "26.3"}, "normal", NOW),
                ("changed_commit", {**base_dec, "integration_commit": "0" * 40}, "normal", NOW),
                ("outside_action_scope", {**base_dec, "action_id": "delete_bookmark"}, "normal", NOW),
            ]
            for label, cand, prof, check_dt in invalid_cases:
                with self.subTest(case=label):
                    self.assertIsNone(
                        vp.find_matching_exception(db, cand, profile_scope=prof, now_dt=check_dt),
                        msg=label,
                    )

            # evaluate_plan_versions attaches active exception & marks action_eligible=True.
            scn = {
                "nodes": [
                    {
                        "id": "n1",
                        "kind": "action",
                        "app_id": "ios_safari",
                        "action_id": "visit_url_new_tab",
                        "label": "Open URL",
                        "device_id": "dev-dfu-6",
                    }
                ]
            }
            eval_decs = vp.evaluate_plan_versions(
                scn,
                {"dev-dfu-6": base_dev},
                {"ios_safari": base_app},
                host_os="darwin",
                db=db,
                profile_scope="normal",
                now_dt=NOW,
            )
            self.assertEqual(eval_decs[0]["remembered_exception_id"], exc["id"])
            self.assertIs(eval_decs[0]["remembered_exception_active"], True)
            self.assertIs(eval_decs[0]["action_eligible"], True)

            # Strict profile bypasses remembered exception.
            strict_decs = vp.evaluate_plan_versions(
                scn,
                {"dev-dfu-6": base_dev},
                {"ios_safari": base_app},
                host_os="darwin",
                db=db,
                strict_profile=True,
                profile_scope="normal",
                now_dt=NOW,
            )
            self.assertIs(strict_decs[0]["remembered_exception_active"], False)
            self.assertIs(strict_decs[0]["action_eligible"], False)

            # Tampered config_digest invalidates row.
            db.execute("UPDATE local_version_exceptions SET config_digest = ? WHERE id = ?", ("d" * 64, exc["id"]))
            self.assertIsNone(vp.find_matching_exception(db, base_dec, profile_scope="normal", now_dt=NOW))
            db.execute("UPDATE local_version_exceptions SET config_digest = ? WHERE id = ?", (exc["config_digest"], exc["id"]))
            self.assertIsNotNone(vp.find_matching_exception(db, base_dec, profile_scope="normal", now_dt=NOW))

            # Forget revokes immediately.
            self.assertIs(vp.forget_local_version_exception(db, exc["id"], now_dt=NOW), True)
            self.assertIs(vp.forget_local_version_exception(db, exc["id"], now_dt=NOW), False)
            self.assertIsNone(vp.find_matching_exception(db, base_dec, profile_scope="normal", now_dt=NOW))
            self.assertEqual(vp.list_local_version_exceptions(db, profile_scope="normal", now_dt=NOW), [])
            inactive = vp.list_local_version_exceptions(db, profile_scope="normal", include_inactive=True, now_dt=NOW)
            self.assertEqual(len(inactive), 1)
            self.assertIs(inactive[0]["is_revoked"], True)


class TestRunnerAndResultRecordingVersionPolicy(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="puma-vp-run-")
        self._orig_data = wb.DATA
        self._orig_preview = wb.PREVIEW_ONLY
        wb.DATA = Path(self._tmp.name).resolve()
        wb.PREVIEW_ONLY = False
        wb.setup()

    def tearDown(self) -> None:
        wb.DATA = self._orig_data
        wb.PREVIEW_ONLY = self._orig_preview
        self._tmp.cleanup()

    def _base_cfg(self, *, require_app_version: bool, approved_version: str = "", exc_id: str = "") -> dict:
        cfg = {
            "id": "ios_safari",
            "name": "Safari",
            "platform": "ios",
            "package": "com.apple.mobilesafari",
            "version": "26.2",
            "revision": 1,
            "commit": PINNED_COMMIT,
            "device_id": "dev-dfu-6",
            "appium": "http://127.0.0.1:4723",
            "research": str(REPO_ROOT),
            "workbench_dir": str(REPO_ROOT),
            "parent_scenario_run_id": "srun-parent-001",
            "policies": {"require_app_version": require_app_version, "interruption_policy": {}},
            "steps": [
                {
                    "action": "visit_url_new_tab",
                    "label": "Open URL",
                    "arguments": {"url_string": "https://example.com/"},
                    "expected": "Opened",
                    "check": "manual",
                    "target": "",
                    "screenshot": False,
                }
            ],
        }
        if approved_version:
            cfg["exploratory_installation"] = {"version": approved_version, "build": ""}
        if exc_id:
            cfg["remembered_exception_id"] = exc_id
        return cfg

    def _make_fake_safari(self, live_app_ver: str, live_os_ver: str, calls: list):
        class _FakeRemote:
            capabilities = {"platformVersion": live_os_ver}
            page_source = "<XCUIElementTypeApplication />"

            def quit(self) -> None:
                pass

        class _FakeDriver:
            def __init__(self) -> None:
                self.driver = _FakeRemote()

            def _ios_version(self) -> str:
                return live_os_ver

            def get_app_version(self) -> str:
                return live_app_ver

        class _FakeSafari:
            def __init__(self, device, appium_server="", desired_capabilities=None) -> None:
                self.driver = _FakeDriver()
                self.app_popups = []
                self.states = []

            def visit_url_new_tab(self, url_string: str) -> None:
                calls.append(url_string)

        return _FakeSafari

    def test_live_version_changed_after_approval_refuses_exit_2_and_persists_observation(self) -> None:
        calls: list[str] = []
        app_cls = self._make_fake_safari("26.7.0", "26.7.0", calls)
        cfg = self._base_cfg(require_app_version=False, approved_version="26.6.1", exc_id="lve-123")

        out_dir = wb.DATA / "executions" / "changed_test"
        out_dir.mkdir(parents=True)
        rc = action_runner._execute(cfg, app_cls, {}, SYNTH_UDID, out_dir, "", "")
        self.assertEqual(rc, 2)
        self.assertEqual(calls, [])

        rep = json.loads(next(out_dir.rglob("results.json")).read_text(encoding="utf-8"))
        meta = rep["metadata"]
        vc = rep["scenarios"]["version-check"]
        self.assertEqual(meta["version_decision"]["version_decision_mode"], "approval_version_changed")
        self.assertEqual(meta["version_decision"]["remembered_exception_id"], "lve-123")
        self.assertEqual(meta["version_decision"]["parent_scenario_run_id"], "srun-parent-001")
        self.assertIs(meta["version_decision"]["is_os_derived"], True)
        self.assertIn("OS-derived", meta["version_decision"]["observation_label"])
        self.assertEqual(vc["outcome_status"], "approval_version_changed")
        self.assertEqual(vc["execution_stage"], "pre_activity_not_started")
        self.assertEqual(vc["diagnostics"]["exception_type"], "VersionMismatchError")

        # Feed exit 2 output through result_recording._result_for_execution and verify DB persistence.
        node = {"id": "n1", "app_id": "ios_safari", "device_id": "dev-dfu-6"}
        dev = _ios_device()
        res = result_recording._result_for_execution(
            out_dir, node, cfg, dev, SYNTH_UDID, {}, rc, "version changed", 50, cancelled=False
        )
        self.assertEqual(res.verdict, "failed")
        self.assertEqual(res.disposition, "approval_version_changed")
        self.assertEqual(res.diagnostics["version_decision_mode"], "approval_version_changed")
        self.assertEqual(res.diagnostics["remembered_exception_id"], "lve-123")
        self.assertEqual(res.diagnostics["parent_scenario_run_id"], "srun-parent-001")
        self.assertIs(res.diagnostics["is_os_derived"], True)

        with wb.transaction() as db:
            obs = vp.get_latest_observations(db, "dev-dfu-6", "ios_safari", "com.apple.mobilesafari")
            self.assertEqual(len(obs), 1)
            self.assertEqual(obs[0]["observed_version"], "26.7.0")
            self.assertIs(obs[0]["is_os_derived"], True)
            self.assertNotIn(SYNTH_UDID, json.dumps(obs[0]))

    def test_exploratory_remembered_and_once_modes_and_version_mismatch_persistence(self) -> None:
        calls: list[str] = []
        app_cls = self._make_fake_safari("26.6.1", "26.6.1", calls)

        out_rem = wb.DATA / "executions" / "rem_test"
        out_rem.mkdir(parents=True)
        cfg_rem = self._base_cfg(require_app_version=False, approved_version="26.6.1", exc_id="lve-rem-1")
        rc_rem = action_runner._execute(cfg_rem, app_cls, {}, SYNTH_UDID, out_rem, "", "")
        self.assertEqual(rc_rem, 0)
        rep_rem = json.loads(next(out_rem.rglob("results.json")).read_text(encoding="utf-8"))
        self.assertEqual(rep_rem["metadata"]["version_mode"], "exploratory_drifted")
        self.assertEqual(rep_rem["metadata"]["version_decision"]["version_decision_mode"], "exploratory_remembered")
        self.assertEqual(rep_rem["metadata"]["version_decision"]["remembered_exception_id"], "lve-rem-1")

        out_once = wb.DATA / "executions" / "once_test"
        out_once.mkdir(parents=True)
        cfg_once = self._base_cfg(require_app_version=False, approved_version="26.6.1")
        rc_once = action_runner._execute(cfg_once, app_cls, {}, SYNTH_UDID, out_once, "", "")
        self.assertEqual(rc_once, 0)
        rep_once = json.loads(next(out_once.rglob("results.json")).read_text(encoding="utf-8"))
        self.assertEqual(rep_once["metadata"]["version_decision"]["version_decision_mode"], "exploratory_once")

        # Strict pinned mismatch exit 2 persists observed version too.
        out_pin = wb.DATA / "executions" / "pin_test"
        out_pin.mkdir(parents=True)
        cfg_pin = self._base_cfg(require_app_version=True)
        rc_pin = action_runner._execute(cfg_pin, app_cls, {}, SYNTH_UDID, out_pin, "", "")
        self.assertEqual(rc_pin, 2)
        node = {"id": "n1", "app_id": "ios_safari", "device_id": "dev-dfu-6"}
        res_pin = result_recording._result_for_execution(
            out_pin, node, cfg_pin, _ios_device(), SYNTH_UDID, {}, rc_pin, "mismatch", 40, cancelled=False
        )
        self.assertEqual(res_pin.diagnostics["version_decision_mode"], "pinned_mismatch")
        with wb.transaction() as db:
            obs = vp.get_latest_observations(db, "dev-dfu-6", "ios_safari", "com.apple.mobilesafari")
            self.assertEqual(len(obs), 1)
            self.assertEqual(obs[0]["observed_version"], "26.6.1")

        # Missing observation table must never crash result recording.
        with wb.transaction() as db:
            db.execute("DROP TABLE device_version_observations")
        res_safe = result_recording._result_for_execution(
            out_pin, node, cfg_pin, _ios_device(), SYNTH_UDID, {}, rc_pin, "mismatch", 40, cancelled=False
        )
        self.assertEqual(res_safe.verdict, "failed")


if __name__ == "__main__":
    unittest.main()
