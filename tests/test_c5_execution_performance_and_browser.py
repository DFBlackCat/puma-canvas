"""Unit tests for Cycle 5 Pod C5-07: disposable-AVD route, persistent Appium, and browser harness.

Strictly offline and isolated: mocks Appium/ADB/workbench gates, never boots an AVD,
never touches ``Medium_Phone_API_35`` or ``:4723``, and binds the browser witness
harness exclusively to ``127.0.0.1:0`` (ephemeral port).
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.cookiejar
import json
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener, urlopen

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import action_runner
from puma_canvas.controlled_browser_harness import (
    ControlledBrowserHarness,
    SERVER_RECEIPT_ONLY_DISCLAIMER,
    build_download_payload,
    summarise_witness_log,
)
from puma_canvas.persistent_appium import (
    AppiumSessionError,
    LeaseIsolationError,
    PersistentAppiumSessionManager,
    StaleAppiumSessionError,
    hash_session_id,
    is_stale_session_error,
)


def _base_config(**overrides) -> dict:
    cfg = {
        "id": "settings",
        "name": "Settings",
        "package": "com.android.settings",
        "version": "15",
        "revision": 1,
        "commit": "2692ddc896c624d12ea8f8c877948992375cb877",
        "appium": "http://127.0.0.1:59991",
        "device_id": "virt-disp-1",
        "attempt_id": "att-c5-07",
        "workbench_dir": str(REPO_ROOT),
        "research": str(REPO_ROOT),
        "steps": [
            {
                "action": "ping",
                "label": "Ping step 1",
                "expected": "pong",
                "arguments": {},
                "check": "manual",
            },
            {
                "action": "ping",
                "label": "Ping step 2",
                "expected": "pong",
                "arguments": {},
                "check": "manual",
            },
        ],
    }
    cfg.update(overrides)
    return cfg


class _FakeTransport:
    """Deterministic in-memory W3C/Appium HTTP transport for unit tests."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict | None]] = []
        self._counter = 0
        self.live_sessions: set[str] = set()
        self.fail_next_actions: list[tuple[int, dict] | Exception] = []
        self.delete_404_sessions: set[str] = set()

    def __call__(self, method: str, url: str, body: dict | None, timeout_s: float) -> tuple[int, dict]:
        self.calls.append((method, url, body))
        if method == "POST" and url.endswith("/session"):
            self._counter += 1
            sid = f"sess-{self._counter:03d}"
            self.live_sessions.add(sid)
            caps = dict(((body or {}).get("capabilities") or {}).get("alwaysMatch") or {})
            return 200, {"value": {"sessionId": sid, "capabilities": caps}}
        if "/session/" in url:
            tail = url.split("/session/", 1)[1]
            parts = tail.split("/", 1)
            sid = parts[0]
            suffix = "/" + parts[1] if len(parts) > 1 else ""
            if method == "DELETE" and suffix == "":
                self.live_sessions.discard(sid)
                if sid in self.delete_404_sessions:
                    return 404, {"value": {"error": "invalid session id", "message": "already closed"}}
                return 200, {"value": None}
            if method == "POST" and suffix == "/timeouts":
                if sid not in self.live_sessions:
                    return 404, {"value": {"error": "invalid session id", "message": "session missing"}}
                return 200, {"value": None}
            if method == "POST" and suffix == "/appium/settings":
                if sid not in self.live_sessions:
                    return 404, {"value": {"error": "invalid session id", "message": "session missing"}}
                return 200, {"value": None}
            if self.fail_next_actions:
                nxt = self.fail_next_actions.pop(0)
                if isinstance(nxt, Exception):
                    raise nxt
                return nxt
            if sid not in self.live_sessions:
                return 404, {"value": {"error": "invalid session id", "message": "stale"}}
            return 200, {"value": {"ok": True, "session": sid, "suffix": suffix}}
        return 404, {"value": {"error": "unknown command", "message": url}}


class TestDisposableEmulatorRoute(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.out_root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_validate_disposable_route_allows_authorised_non_protected_avd(self) -> None:
        cfg = _base_config(
            allow_disposable_emulator=True,
            disposable_emulator_authorised=True,
            disposable_avd_name="puma_disposable_api35",
        )
        route = action_runner.validate_disposable_emulator_route(cfg, "emulator-5556")
        self.assertEqual(route["execution_route"], "disposable_emulator")
        self.assertEqual(route["device_environment"], "virtual")
        self.assertEqual(route["execution_method"], "puma_behavioural")
        self.assertEqual(route["avd_name"], "puma_disposable_api35")

    def test_validate_disposable_route_allows_virtual_environment_flag(self) -> None:
        cfg = _base_config(
            allow_disposable_emulator=True,
            device_environment="virtual",
            avd_name="ci_disposable_api35",
        )
        route = action_runner.validate_disposable_emulator_route(cfg, "emulator-5560")
        self.assertEqual(route["execution_route"], "disposable_emulator")
        self.assertEqual(route["device_environment"], "virtual")

    def test_validate_disposable_route_refuses_physical_serial(self) -> None:
        cfg = _base_config(
            allow_disposable_emulator=True,
            disposable_emulator_authorised=True,
            avd_name="puma_disposable_api35",
        )
        with self.assertRaises(PermissionError):
            action_runner.validate_disposable_emulator_route(cfg, "ZY22ABC123")

    def test_validate_disposable_route_refuses_protected_avd_case_insensitive(self) -> None:
        for payload in (
            {"avd_name": "Medium_Phone_API_35"},
            {"avd_name": "medium_phone_api_35"},
            {"disposable_avd_name": "MEDIUM_PHONE_API_35"},
            {"target_avd": r"C:\Users\op\.android\avd\Medium_Phone_API_35.avd"},
            {"virtual_environment": {"avd_name": "medium_phone_api_35"}},
        ):
            cfg = _base_config(
                allow_disposable_emulator=True,
                disposable_emulator_authorised=True,
                **payload,
            )
            with self.subTest(payload=payload):
                with self.assertRaises(PermissionError):
                    action_runner.validate_disposable_emulator_route(cfg, "emulator-5556")

    def test_validate_disposable_route_refuses_combining_strict_or_direct_paths(self) -> None:
        with self.assertRaises(PermissionError):
            action_runner.validate_disposable_emulator_route(
                _base_config(
                    allow_disposable_emulator=True,
                    disposable_emulator_authorised=True,
                    normal_bench_sha256="a" * 64,
                ),
                "emulator-5556",
            )
        with self.assertRaises(PermissionError):
            action_runner.validate_disposable_emulator_route(
                _base_config(
                    allow_disposable_emulator=True,
                    disposable_emulator_authorised=True,
                    direct_local_run=True,
                ),
                "emulator-5556",
            )

    def test_validate_disposable_route_refuses_missing_authorisation_or_virtual_env(self) -> None:
        cfg = _base_config(
            allow_disposable_emulator=True,
            avd_name="puma_disposable_api35",
        )
        with self.assertRaises(PermissionError):
            action_runner.validate_disposable_emulator_route(cfg, "emulator-5556")

    def test_execute_records_disposable_metadata_and_step_phase_timings(self) -> None:
        class _FakeRemote:
            current_package = "com.android.settings"
            page_source = "<hierarchy/>"

            def __init__(self) -> None:
                self.quit_calls = 0

            def quit(self) -> None:
                self.quit_calls += 1

        class _FakeApp:
            def __init__(self, device, appium_server="", **_kw) -> None:
                self.driver = _FakeRemote()
                self.app_popups = []
                self.states = []

            def ping(self) -> str:
                return "pong"

        cfg = _base_config(
            allow_disposable_emulator=True,
            disposable_emulator_authorised=True,
            disposable_avd_name="puma_disposable_api35",
            persistent_appium_session=True,
        )
        code = action_runner._execute(cfg, _FakeApp, {}, "emulator-5556", self.out_root, "15", "15")
        self.assertEqual(code, 0)
        report_path = next(self.out_root.glob("WB-*/results.json"))
        report = json.loads(report_path.read_text(encoding="utf-8"))
        meta = report["metadata"]
        self.assertEqual(meta["execution_route"], "disposable_emulator")
        self.assertEqual(meta["device_environment"], "virtual")
        self.assertEqual(meta["execution_method"], "puma_behavioural")
        self.assertEqual(meta["disposable_avd_name"], "puma_disposable_api35")
        self.assertEqual(
            meta["persistent_appium"]["fallback_reason"],
            "driver_class_does_not_support_session_reuse",
        )

        step1 = report["scenarios"]["step-01-ping"]
        step2 = report["scenarios"]["step-02-ping"]
        for row in (step1, step2):
            self.assertEqual(row["execution_route"], "disposable_emulator")
            self.assertEqual(row["device_environment"], "virtual")
            self.assertEqual(row["execution_method"], "puma_behavioural")
            timing = row["timing"]
            for key in (
                "session_reused",
                "new_session_ms",
                "set_timeouts_ms",
                "action_dispatch_ms",
                "evidence_ms",
                "total_step_ms",
            ):
                self.assertIn(key, timing)
        self.assertFalse(step1["timing"]["session_reused"])
        self.assertGreater(step1["timing"]["new_session_ms"], 0.0)
        self.assertTrue(step2["timing"]["session_reused"])
        self.assertEqual(step2["timing"]["new_session_ms"], 0.0)

    def test_execute_reuses_external_persistent_session_without_quitting_it(self) -> None:
        transport = _FakeTransport()
        mgr = PersistentAppiumSessionManager(transport=transport)
        mgr.attach_external_session(
            device_serial="emulator-5556",
            server_url="http://127.0.0.1:59991",
            reservation_owner="att-c5-07",
            session_id="ext-sess-99",
            environment_epoch_id="epoch-a",
        )
        quit_counter = {"count": 0}
        seen_sids: list[str] = []

        class _ReuseApp:
            def __init__(self, device, appium_server="", persistent_session=None, **_kw) -> None:
                seen_sids.append(persistent_session.session_id)

                class _R:
                    current_package = "com.android.settings"
                    page_source = "<hierarchy/>"

                    def quit(self_inner) -> None:
                        quit_counter["count"] += 1

                self.driver = _R()
                self.app_popups = []
                self.states = []

            def ping(self) -> str:
                return "pong"

        cfg = _base_config(
            allow_disposable_emulator=True,
            disposable_emulator_authorised=True,
            disposable_avd_name="puma_disposable_api35",
            reusable_session_id="ext-sess-99",
            reusable_session_endpoint="http://127.0.0.1:59991",
            environment_epoch_id="epoch-a",
            _private_persistent_appium_manager=mgr,
        )
        code = action_runner._execute(cfg, _ReuseApp, {}, "emulator-5556", self.out_root, "15", "15")
        self.assertEqual(code, 0)
        self.assertEqual(seen_sids, ["ext-sess-99"])
        self.assertEqual(quit_counter["count"], 0)
        delete_calls = [c for c in transport.calls if c[0] == "DELETE"]
        self.assertEqual(delete_calls, [])

        report_path = next(self.out_root.glob("WB-*/results.json"))
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertTrue(report["scenarios"]["step-01-ping"]["timing"]["session_reused"])
        self.assertEqual(report["scenarios"]["step-01-ping"]["timing"]["new_session_ms"], 0.0)
        self.assertEqual(
            report["scenarios"]["step-01-ping"]["timing"]["session_id_hash"],
            hash_session_id("ext-sess-99"),
        )
        self.assertEqual(report["metadata"]["driver_lifecycle"]["teardown"], "persistent_session_retained_for_owner")

    def test_execute_blocks_cross_lease_external_session_reuse(self) -> None:
        transport = _FakeTransport()
        mgr = PersistentAppiumSessionManager(transport=transport)
        mgr.attach_external_session(
            device_serial="emulator-5556",
            server_url="http://127.0.0.1:59991",
            reservation_owner="other-owner",
            session_id="ext-sess-locked",
            environment_epoch_id="epoch-a",
        )
        instantiated = {"count": 0}

        class _ReuseApp:
            def __init__(self, device, appium_server="", persistent_session=None, **_kw) -> None:
                instantiated["count"] += 1

            def ping(self) -> str:
                return "pong"

        cfg = _base_config(
            allow_disposable_emulator=True,
            disposable_emulator_authorised=True,
            disposable_avd_name="puma_disposable_api35",
            reusable_session_id="ext-sess-locked",
            reusable_session_endpoint="http://127.0.0.1:59991",
            environment_epoch_id="epoch-a",
            reservation_owner="att-c5-07",
            _private_persistent_appium_manager=mgr,
        )
        code = action_runner._execute(cfg, _ReuseApp, {}, "emulator-5556", self.out_root, "15", "15")
        self.assertEqual(code, 2)
        self.assertEqual(instantiated["count"], 0)
        report_path = next(self.out_root.glob("WB-*/results.json"))
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(
            report["scenarios"]["driver-start"]["diagnostics"]["exception_type"],
            "LeaseIsolationError",
        )

    def test_execute_falls_back_when_persistent_session_endpoint_unhealthy(self) -> None:
        def _broken_transport(_m, _u, _b, _t):
            raise OSError("simulated endpoint unreachable")

        mgr = PersistentAppiumSessionManager(transport=_broken_transport)

        class _ReuseApp:
            def __init__(self, device, appium_server="", persistent_session=None, **_kw) -> None:
                self.used_persistent = persistent_session is not None

                class _R:
                    current_package = "com.android.settings"
                    page_source = "<hierarchy/>"

                    def quit(self_inner) -> None:
                        pass

                self.driver = _R()
                self.app_popups = []
                self.states = []

            def ping(self) -> str:
                return "pong" if not self.used_persistent else "reused"

        cfg = _base_config(
            allow_disposable_emulator=True,
            disposable_emulator_authorised=True,
            disposable_avd_name="puma_disposable_api35",
            persistent_appium_session=True,
            _private_persistent_appium_manager=mgr,
        )
        code = action_runner._execute(cfg, _ReuseApp, {}, "emulator-5556", self.out_root, "15", "15")
        self.assertEqual(code, 0)
        report_path = next(self.out_root.glob("WB-*/results.json"))
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertIn("OSError", report["metadata"]["persistent_appium"]["fallback_reason"])
        self.assertFalse(report["scenarios"]["step-01-ping"]["timing"]["session_reused"])
        self.assertGreater(report["scenarios"]["step-01-ping"]["timing"]["new_session_ms"], 0.0)

    def test_main_default_and_strict_gates_remain_intact(self) -> None:
        cfg = _base_config(steps=[])
        fake_args = mock.MagicMock(
            validate=False,
            device="ZY22ABC123",
            output=self.out_root,
            research_root=REPO_ROOT,
            confirm_synthetic=True,
        )
        fake_do = mock.MagicMock()
        fake_wb = mock.MagicMock()
        fake_wb.transaction.return_value.__enter__ = mock.MagicMock(return_value=mock.MagicMock())
        fake_wb.transaction.return_value.__exit__ = mock.MagicMock(return_value=False)
        fake_reg = mock.MagicMock()
        fake_do.require_qualified_physical_transport.side_effect = PermissionError("physical gate active")
        with mock.patch("argparse.ArgumentParser.parse_args", return_value=fake_args), mock.patch.dict(
            sys.modules,
            {
                "device_ownership": fake_do,
                "workbench": fake_wb,
                "puma_canvas.test_device_registry": fake_reg,
            },
        ):
            with self.assertRaises(SystemExit) as ctx:
                action_runner.main(cfg)
            self.assertEqual(ctx.exception.code, 2)
            fake_do.require_qualified_physical_transport.assert_called_once()
            fake_reg.require_current_pledge.assert_not_called()

        # Disposable route skips physical transport & pledge checks only when all 3 guards pass.
        disp_cfg = _base_config(
            allow_disposable_emulator=True,
            disposable_emulator_authorised=True,
            disposable_avd_name="puma_disposable_api35",
            steps=[],
        )
        disp_args = mock.MagicMock(
            validate=False,
            device="emulator-5556",
            output=self.out_root,
            research_root=REPO_ROOT,
            confirm_synthetic=True,
        )
        fake_do.reset_mock()
        fake_reg.reset_mock()
        with mock.patch("argparse.ArgumentParser.parse_args", return_value=disp_args), mock.patch.dict(
            sys.modules,
            {
                "device_ownership": fake_do,
                "workbench": fake_wb,
                "puma_canvas.test_device_registry": fake_reg,
            },
        ), mock.patch.object(action_runner, "_write_preflight_rejection", return_value=2), mock.patch.object(
            action_runner, "_native_parameter_bounds_error", return_value="stop-here-after-gates"
        ):
            rc = action_runner.main(disp_cfg)
            self.assertEqual(rc, 2)
            fake_do.require_qualified_physical_transport.assert_not_called()
            fake_reg.require_current_pledge.assert_not_called()

        # Normal bench + direct_local_run combination remains rejected.
        combo_cfg = _base_config(normal_bench_sha256="b" * 64, direct_local_run=True)
        with mock.patch("argparse.ArgumentParser.parse_args", return_value=fake_args), mock.patch.dict(
            sys.modules,
            {"device_ownership": fake_do, "workbench": fake_wb},
        ):
            with self.assertRaises(SystemExit) as ctx:
                action_runner.main(combo_cfg)
            self.assertEqual(ctx.exception.code, 2)


class TestPersistentAppiumSessionManager(unittest.TestCase):
    def test_reuse_and_skip_redundant_timeouts_and_settings(self) -> None:
        transport = _FakeTransport()
        with PersistentAppiumSessionManager(
            transport=transport,
            default_timeouts={"implicit": 5000},
            wait_for_idle_timeout_ms=100,
        ) as mgr:
            r1 = mgr.execute_action(
                device_serial="emulator-5556",
                server_url="http://127.0.0.1:59991",
                reservation_owner="lease-a",
                environment_epoch_id="epoch-1",
                action_fn=lambda s: mgr.request_session(s, "GET", "/source"),
            )
            self.assertFalse(r1.session_reused)
            self.assertFalse(r1.session_recovered)
            self.assertGreater(r1.timing["new_session_ms"], 0.0)
            self.assertGreater(r1.timing["set_timeouts_ms"], 0.0)
            self.assertGreater(r1.timing["settings_ms"], 0.0)
            self.assertEqual(r1.timing["wait_for_idle_timeout_ms"], 100)

            r2 = mgr.execute_action(
                device_serial="emulator-5556",
                server_url="http://127.0.0.1:59991/",
                reservation_owner="lease-a",
                environment_epoch_id="epoch-1",
                action_fn=lambda s: mgr.request_session(s, "GET", "/source"),
            )
            self.assertTrue(r2.session_reused)
            self.assertEqual(r2.timing["new_session_ms"], 0.0)
            self.assertEqual(r2.timing["set_timeouts_ms"], 0.0)
            self.assertEqual(r2.timing["settings_ms"], 0.0)
            self.assertEqual(r1.session_id_hash, r2.session_id_hash)

            create_calls = [c for c in transport.calls if c[0] == "POST" and c[1].endswith("/session")]
            timeout_calls = [c for c in transport.calls if c[1].endswith("/timeouts")]
            settings_calls = [c for c in transport.calls if c[1].endswith("/appium/settings")]
            self.assertEqual(len(create_calls), 1)
            self.assertEqual(len(timeout_calls), 1)
            self.assertEqual(len(settings_calls), 1)
            self.assertEqual(settings_calls[0][2], {"settings": {"waitForIdleTimeout": 100}})

        delete_calls = [c for c in transport.calls if c[0] == "DELETE"]
        self.assertEqual(len(delete_calls), 1)

    def test_lease_owner_server_and_epoch_isolation(self) -> None:
        transport = _FakeTransport()
        with PersistentAppiumSessionManager(transport=transport) as mgr:
            s_owner1, _ = mgr.acquire_session(
                device_serial="emulator-5556",
                server_url="http://127.0.0.1:59991",
                reservation_owner="owner-1",
                environment_epoch_id="epoch-1",
            )
            s_owner2, t2 = mgr.acquire_session(
                device_serial="emulator-5556",
                server_url="http://127.0.0.1:59991",
                reservation_owner="owner-2",
                environment_epoch_id="epoch-1",
            )
            self.assertFalse(t2["session_reused"])
            self.assertNotEqual(s_owner1.session_id, s_owner2.session_id)

            s_server2, t3 = mgr.acquire_session(
                device_serial="emulator-5556",
                server_url="http://127.0.0.1:59992",
                reservation_owner="owner-1",
                environment_epoch_id="epoch-1",
            )
            self.assertFalse(t3["session_reused"])
            self.assertNotEqual(s_owner1.session_id, s_server2.session_id)

            # verify_lease_reuse strictly rejects every mismatch axis.
            with self.assertRaises(LeaseIsolationError):
                mgr.verify_lease_reuse(
                    s_owner1,
                    device_serial="emulator-5556",
                    server_url="http://127.0.0.1:59991",
                    reservation_owner="owner-2",
                    environment_epoch_id="epoch-1",
                )
            with self.assertRaises(LeaseIsolationError):
                mgr.verify_lease_reuse(
                    s_owner1,
                    device_serial="emulator-5556",
                    server_url="http://127.0.0.1:59991",
                    reservation_owner="owner-1",
                    environment_epoch_id="epoch-2",
                )
            with self.assertRaises(LeaseIsolationError):
                mgr.verify_lease_reuse(
                    s_owner1,
                    device_serial="emulator-5556",
                    server_url="http://127.0.0.1:59992",
                    reservation_owner="owner-1",
                    environment_epoch_id="epoch-1",
                )

            # Epoch change rotates cleanly (deletes old session and creates a fresh one).
            s_epoch2, t4 = mgr.acquire_session(
                device_serial="emulator-5556",
                server_url="http://127.0.0.1:59991",
                reservation_owner="owner-1",
                environment_epoch_id="epoch-2",
            )
            self.assertFalse(t4["session_reused"])
            self.assertTrue(t4["epoch_rotated"])
            self.assertNotEqual(s_owner1.session_id, s_epoch2.session_id)
            self.assertNotIn(s_owner1.session_id, transport.live_sessions)

            # External session ID bound to owner-1 cannot be attached by owner-2.
            with self.assertRaises(LeaseIsolationError):
                mgr.attach_external_session(
                    device_serial="emulator-5556",
                    server_url="http://127.0.0.1:59991",
                    reservation_owner="owner-2",
                    session_id=s_epoch2.session_id,
                    environment_epoch_id="epoch-2",
                )

    def test_stale_session_recovers_once_only_and_real_app_errors_are_not_retried(self) -> None:
        transport = _FakeTransport()
        with PersistentAppiumSessionManager(transport=transport) as mgr:
            first = mgr.execute_action(
                device_serial="emulator-5556",
                server_url="http://127.0.0.1:59991",
                reservation_owner="lease-r",
                action_fn=lambda s: mgr.request_session(s, "GET", "/source"),
            )
            # Simulate stale session on the next call.
            transport.fail_next_actions.append(
                (404, {"value": {"error": "invalid session id", "message": "Session terminated"}})
            )
            recovered = mgr.execute_action(
                device_serial="emulator-5556",
                server_url="http://127.0.0.1:59991",
                reservation_owner="lease-r",
                action_fn=lambda s: mgr.request_session(s, "GET", "/source"),
            )
            self.assertTrue(recovered.session_recovered)
            self.assertEqual(recovered.recovery_reason, "invalid_session_id")
            self.assertNotEqual(first.session_id_hash, recovered.session_id_hash)

            # Persistent stale failure fails after exactly 1 recovery attempt.
            transport.fail_next_actions.extend(
                [ConnectionResetError("reset 1"), ConnectionResetError("reset 2")]
            )
            calls_before = len([c for c in transport.calls if c[1].endswith("/source")])
            with self.assertRaises(StaleAppiumSessionError):
                mgr.execute_action(
                    device_serial="emulator-5556",
                    server_url="http://127.0.0.1:59991",
                    reservation_owner="lease-r",
                    action_fn=lambda s: mgr.request_session(s, "GET", "/source"),
                )
            calls_after = len([c for c in transport.calls if c[1].endswith("/source")])
            self.assertEqual(calls_after - calls_before, 2)

            # W3C 404 "no such element" is an app failure, NOT a stale session!
            stale_flag, _ = is_stale_session_error(
                404, {"value": {"error": "no such element", "message": "button missing"}}
            )
            self.assertFalse(stale_flag)
            transport.fail_next_actions.append(
                (404, {"value": {"error": "no such element", "message": "button missing"}})
            )
            attempts = {"n": 0}

            def _missing_el(s):
                attempts["n"] += 1
                return mgr.request_session(s, "POST", "/element", {"using": "id", "value": "missing"})

            with self.assertRaises(AppiumSessionError) as err_ctx:
                mgr.execute_action(
                    device_serial="emulator-5556",
                    server_url="http://127.0.0.1:59991",
                    reservation_owner="lease-r",
                    action_fn=_missing_el,
                )
            self.assertEqual(attempts["n"], 1)
            self.assertEqual(err_ctx.exception.webdriver_error, "no such element")

    def test_close_all_deletes_only_owned_sessions_and_ignores_already_closed(self) -> None:
        transport = _FakeTransport()
        mgr = PersistentAppiumSessionManager(transport=transport)
        owned, _ = mgr.acquire_session(
            device_serial="emulator-5556",
            server_url="http://127.0.0.1:59991",
            reservation_owner="owned-lease",
        )
        transport.delete_404_sessions.add(owned.session_id)
        external = mgr.attach_external_session(
            device_serial="emulator-5558",
            server_url="http://127.0.0.1:4723",
            reservation_owner="external-lease",
            session_id="ext-never-delete",
        )
        results = mgr.close_all()
        deleted_urls = [c[1] for c in transport.calls if c[0] == "DELETE"]
        self.assertEqual(deleted_urls, [f"http://127.0.0.1:59991/session/{owned.session_id}"])
        self.assertNotIn(external.session_id, " ".join(deleted_urls))
        by_hash = {r["session_id_hash"]: r for r in results}
        self.assertTrue(by_hash[owned.session_id_hash]["deleted"])
        self.assertEqual(by_hash[external.session_id_hash]["status"], "skipped_external_session")

    def test_cancel_check_prevents_action_and_thread_safety(self) -> None:
        transport = _FakeTransport()
        with PersistentAppiumSessionManager(transport=transport) as mgr:
            with self.assertRaises(RuntimeError):
                mgr.execute_action(
                    device_serial="emulator-5556",
                    server_url="http://127.0.0.1:59991",
                    reservation_owner="cancel-lease",
                    cancel_check=lambda: (_ for _ in ()).throw(RuntimeError("cancelled")),
                    action_fn=lambda _s: "never",
                )

            def _worker(idx: int) -> str:
                res = mgr.execute_action(
                    device_serial=f"emulator-{5560 + (idx % 2)}",
                    server_url="http://127.0.0.1:59991",
                    reservation_owner=f"owner-{idx % 2}",
                    action_fn=lambda s: mgr.request_session(s, "GET", "/source")["value"]["session"],
                )
                return res.session_id_hash

            with ThreadPoolExecutor(max_workers=4) as pool:
                hashes = list(pool.map(_worker, range(8)))
            self.assertEqual(len(set(hashes)), 2)
            self.assertEqual(mgr.stats()["sessions_created"], 2)


class TestControlledBrowserHarness(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.log_path = Path(self._tmp.name) / "witness.jsonl"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_refuses_non_loopback_bind_hosts(self) -> None:
        for bad_host in ("0.0.0.0", "::", "192.168.1.5", "localhost"):
            with self.subTest(host=bad_host):
                with self.assertRaises(ValueError):
                    ControlledBrowserHarness(self.log_path, host=bad_host, port=0)

    def test_witness_routes_logging_summary_and_clean_shutdown(self) -> None:
        chrome124_ua = (
            "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.6367.82 Mobile Safari/537.36"
        )
        nonce = "0123456789abcdef"
        bound_port = 0

        with ControlledBrowserHarness(self.log_path, host="127.0.0.1", port=0, nonce=nonce) as h:
            bound_port = h.port
            self.assertGreater(bound_port, 0)
            jar = http.cookiejar.CookieJar()
            opener = build_opener(HTTPCookieProcessor(jar))

            # 1. /ok
            req_ok = Request(h.url_for("ok"), headers={"User-Agent": chrome124_ua})
            with opener.open(req_ok, timeout=5) as resp:
                ok_body = resp.read().decode("utf-8")
                self.assertEqual(resp.status, 200)
                self.assertIn(f"PUMA_WITNESS_OK:{nonce}", ok_body)

            # 2. /redir (follows 302 to /ok?from=redir and echoes cookies)
            req_redir = Request(h.url_for("redir"), headers={"User-Agent": chrome124_ua})
            with opener.open(req_redir, timeout=5) as resp:
                redir_body = resp.read().decode("utf-8")
                self.assertEqual(resp.status, 200)
                self.assertIn('data-origin="redir"', redir_body)
                self.assertIn(f"PUMA_WITNESS_OK:{nonce}", redir_body)

            # 3. /missing (expected 404 negative status route)
            req_missing = Request(h.url_for("missing"), headers={"User-Agent": chrome124_ua})
            with self.assertRaises(HTTPError) as http_err:
                opener.open(req_missing, timeout=5)
            self.assertEqual(http_err.exception.code, 404)
            missing_body = http_err.exception.read().decode("utf-8")
            self.assertIn(f"PUMA_WITNESS_MISSING:{nonce}", missing_body)

            # 4. /download (deterministic payload + SHA-256)
            req_dl = Request(h.url_for("download"), headers={"User-Agent": chrome124_ua})
            with opener.open(req_dl, timeout=5) as resp:
                dl_bytes = resp.read()
                self.assertEqual(resp.status, 200)
                self.assertIn(f'filename="witness-{nonce}.txt"', resp.headers.get("Content-Disposition", ""))
                self.assertEqual(dl_bytes, build_download_payload(nonce))
                self.assertEqual(hashlib.sha256(dl_bytes).hexdigest(), h.expected_download_sha256)

            summary = h.summarise()

        # Verify socket is closed cleanly after exiting context manager.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.5)
            with self.assertRaises(OSError):
                sock.connect(("127.0.0.1", bound_port))

        # Verify JSONL schema completeness.
        entries = [
            json.loads(line)
            for line in self.log_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        # /ok, /redir, /ok?from=redir, /missing, /download = 5 receipts
        self.assertEqual(len(entries), 5)
        required_keys = {
            "timestamp_utc",
            "nonce",
            "route",
            "method",
            "status_code",
            "user_agent",
            "cookie_present",
            "remote_addr",
            "bytes_sent",
            "payload_sha256",
            "elapsed_ms",
        }
        for entry in entries:
            self.assertTrue(required_keys.issubset(entry.keys()))
            self.assertEqual(entry["nonce"], nonce)
            self.assertEqual(entry["remote_addr"], "127.0.0.1")

        # Verify summary counts, UA reduction note, cookie echo, and disclaimer.
        self.assertEqual(summary["total_requests"], 5)
        self.assertEqual(summary["route_counts"][f"/s/{nonce}/ok"], 2)
        self.assertEqual(summary["route_counts"][f"/s/{nonce}/redir"], 1)
        self.assertEqual(summary["route_counts"][f"/s/{nonce}/missing"], 1)
        self.assertEqual(summary["route_counts"][f"/s/{nonce}/download"], 1)
        self.assertEqual(summary["missing_expected_routes"], [])
        self.assertEqual(summary["negative_control_violations"], [])
        self.assertEqual(summary["observed_user_agents"], [chrome124_ua])
        self.assertTrue(any("Android 10; K" in note for note in summary["user_agent_notes"]))
        self.assertGreaterEqual(summary["cookie_echo_evidence"]["cookie_present_count"], 1)
        self.assertGreaterEqual(summary["cookie_echo_evidence"]["redir_cookie_echoed_count"], 1)
        self.assertEqual(summary["download_hashes"][0]["payload_sha256"], hashlib.sha256(build_download_payload(nonce)).hexdigest())
        self.assertEqual(summary["evidence_scope"], "server_receipt_only")
        self.assertFalse(summary["establishes_device_persistence"])
        self.assertEqual(summary["persistence_disclaimer"], SERVER_RECEIPT_ONLY_DISCLAIMER)
        self.assertIn("server receipt only", summary["persistence_disclaimer"].lower())
        self.assertIn("sqlite", summary["persistence_disclaimer"].lower())

    def test_negative_control_violation_detected(self) -> None:
        nonce = "fedcba9876543210"
        with ControlledBrowserHarness(self.log_path, host="127.0.0.1", port=0, nonce=nonce) as h:
            with urlopen(h.url_for("control"), timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn(f"PUMA_WITNESS_CONTROL:{nonce}", resp.read().decode("utf-8"))
        summary = summarise_witness_log(
            self.log_path,
            expected_routes=[f"/s/{nonce}/ok"],
            negative_control_routes=[f"/s/{nonce}/control"],
        )
        self.assertEqual(len(summary["negative_control_violations"]), 1)
        self.assertEqual(summary["negative_control_violations"][0]["route"], f"/s/{nonce}/control")
        self.assertEqual(summary["missing_expected_routes"], [f"/s/{nonce}/ok"])


if __name__ == "__main__":
    unittest.main()
