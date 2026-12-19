"""Unit tests for Wave 3 v2 multi-action Normal bench, saved plan sealing, and same-run lifecycle."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import zipfile

from device_ownership import DeviceBusy
from puma_canvas import normal_bench
from puma_canvas import normal_launch_inputs
from puma_canvas import normal_lifecycle
from puma_canvas import normal_observation
from puma_canvas import normal_saved_plan
from puma_canvas import normal_session_cleanup
from puma_canvas import normal_setup


def _sha_text(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def _sha_bytes(data: bytes) -> str:
    return sha256(data).hexdigest()


def _canonical(obj) -> bytes:
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def _make_runtime_fixture(root: Path):
    """Create minimal offline lock, node, appium, cli, and uiautomator2 manifest files."""
    lock = root / "requirements-canvas-native-win-amd64-py312.lock"
    lock.write_text("# test lock\n", encoding="utf-8")

    node = root / "node.exe"
    node.write_bytes(b"fake-node-binary")

    appium_dir = root / "appium"
    appium_dir.mkdir()
    cli = appium_dir / "index.js"
    cli.write_bytes(b"// fake appium cli\n")
    appium_manifest = appium_dir / "package.json"
    appium_manifest.write_text(
        json.dumps({"name": "appium", "version": normal_bench.EXPECTED_VERSIONS["appium"], "bin": {"appium": "index.js"}}),
        encoding="utf-8",
    )

    driver_dir = root / "uiautomator2"
    driver_dir.mkdir()
    driver_manifest = driver_dir / "package.json"
    driver_manifest.write_text(
        json.dumps({"name": "appium-uiautomator2-driver", "version": normal_bench.EXPECTED_VERSIONS["uiautomator2"]}),
        encoding="utf-8",
    )

    host_files = {
        "node": {
            "path": str(node.resolve()),
            "version": normal_bench.EXPECTED_VERSIONS["node"],
            "sha256": _sha_bytes(node.read_bytes()),
        },
        "appium": {
            "path": str(appium_manifest.resolve()),
            "version": normal_bench.EXPECTED_VERSIONS["appium"],
            "sha256": _sha_bytes(appium_manifest.read_bytes()),
        },
        "uiautomator2": {
            "path": str(driver_manifest.resolve()),
            "version": normal_bench.EXPECTED_VERSIONS["uiautomator2"],
            "sha256": _sha_bytes(driver_manifest.read_bytes()),
        },
    }
    return {
        "lock_sha256": _sha_bytes(lock.read_bytes()),
        "node": node.resolve(),
        "appium_manifest": appium_manifest.resolve(),
        "driver_manifest": driver_manifest.resolve(),
        "cli": cli.resolve(),
        "cli_sha256": _sha_bytes(cli.read_bytes()),
        "host_files": host_files,
    }


def _canonical_argv(fixture, port: int) -> str:
    return subprocess.list2cmdline(
        [str(fixture["node"]), str(fixture["cli"]), "--address", "127.0.0.1", "--port", str(port), "--use-drivers", "uiautomator2"]
    )


def _make_machine_obs(hw_sha: str, serial: str, epoch: str, chrome_ver="152.0.7977.75", chrome_build="797707504", observed_utc=None):
    return {
        "schema": "canvas.normal-machine-readback/1",
        "hardware_sha256": hw_sha,
        "active_epoch_id": epoch,
        "endpoint_sha256": _sha_text(serial),
        "model": "moto g32",
        "android": "13",
        "observed_utc": (observed_utc or datetime.now(timezone.utc)).isoformat(),
        "chrome": {"version": chrome_ver, "build": chrome_build},
        "helpers": {
            "io.appium.settings": {"version": "5.0.0", "build": "1"},
            "io.appium.uiautomator2.server": {"version": "7.0.0", "build": "2"},
            "io.appium.uiautomator2.server.test": {"version": "7.0.0", "build": "2"},
        },
        "protected_policy": {
            "hidden_api_policy": "null",
            "hidden_api_policy_pre_p_apps": "null",
            "hidden_api_policy_p_apps": "null",
        },
    }


def _make_baseline(hw_sha: str, serial: str, epoch: str, action=None, chrome_ver="152.0.7977.75", chrome_build="797707504"):
    machine = _make_machine_obs(hw_sha, serial, epoch, chrome_ver=chrome_ver, chrome_build=chrome_build)
    obj = {
        "serial_sha256": hw_sha,
        "expected_action": list(action or normal_bench.CHROME),
        "chrome_version": chrome_ver,
        "chrome_build": chrome_build,
        "chrome_signed_out_clean_test_profile": True,
        "chrome_ready_no_prompts": True,
        "chrome_offline_test_scope": True,
        "protected_policy": machine["protected_policy"],
        "versioned_helpers": machine["helpers"],
        "machine_observation": machine,
    }
    return _canonical(obj), machine


def _make_device(hw_sha: str, serial: str, epoch: str, *, packages=None, manufacturer="Google", model="Pixel 8"):
    return {
        "id": hw_sha,
        "serial": serial,
        "active_epoch_id": epoch,
        "device_origin": "physical",
        "is_synthetic": False,
        "manufacturer": manufacturer,
        "model": model,
        "alias": f"phone-{hw_sha[:6]}",
        "packages": packages
        if packages is not None
        else [
            {"package": "com.android.settings", "app_version": "16", "app_build": "16"},
            {"package": "com.android.chrome", "app_version": "152.0.7977.75", "app_build": "797707504"},
        ],
    }


def _make_node(
    node_id: str,
    did: str,
    *,
    app_id="settings",
    action_id="get_brightness",
    inputs=None,
    capture_screenshot=False,
    blueprint_provenance=None,
    target_device_id="",
    recipient_scope=None,
):
    node = {
        "id": node_id,
        "kind": "action",
        "app_id": app_id,
        "action_id": action_id,
        "label": node_id,
        "device_id": did,
        "target_device_id": target_device_id,
        "inputs": {} if inputs is None else inputs,
        "session_inputs": {},
        "overrides": [],
        "timing": {"delay_before_ms": 0, "timeout_s": 120},
        "preconditions": {"require_app_version": True, "require_logged_in": False},
        "assertions": {"check": "manual", "target": "", "expected": ""},
        "retry": {"max_attempts": 1, "backoff_ms": 500},
        "repeat": {"count": 1, "delay_ms": 0},
        "on_failure": "stop",
        "ground_truth": {"capture_screenshot": capture_screenshot, "record_gtl": True, "tag": ""},
        "advanced": {},
        "control": {},
    }
    if blueprint_provenance is not None:
        node["blueprint_provenance"] = blueprint_provenance
    if recipient_scope is not None:
        node["recipient_scope"] = recipient_scope
    return node


def _make_scenario(nodes, edges=None, *, scn_id="scn-test", revision=1):
    return {
        "id": scn_id,
        "name": "Wave 3 test scenario",
        "revision": revision,
        "seed": 1,
        "defaults": {
            "timeout_s": 120,
            "delay_before_ms": 0,
            "max_attempts": 1,
            "backoff_ms": 500,
            "on_failure": "stop",
            "capture_screenshot": False,
            "record_gtl": True,
            "require_app_version": True,
            "writes_authorized": False,
            "interruption_policy": {},
        },
        "nodes": nodes,
        "edges": edges or [],
        "groups": [],
        "metadata": {},
    }


def _make_v2_target(fixture, data_dir: Path, *, hw_serial: str, endpoint: str, epoch: str, pid: int, port: int, sys_port: int, before_name=None, chrome_ver="152.0.7977.75", chrome_build="797707504"):
    hw_sha = _sha_text(hw_serial)
    raw_before, machine = _make_baseline(hw_sha, endpoint, epoch, chrome_ver=chrome_ver, chrome_build=chrome_build)
    fname = before_name or f"normal-bench-before-{hw_sha}.json"
    (data_dir / fname).write_bytes(raw_before)
    argv = _canonical_argv(fixture, port)
    entry = {
        "target_id": hw_sha,
        "target_serial": endpoint,
        "target_epoch": epoch,
        "hardware_serial_sha256": hw_sha,
        "appium_pid": pid,
        "appium_port": port,
        "appium_command_sha256": _sha_text(argv),
        "appium_cli_sha256": fixture["cli_sha256"],
        "host_files": fixture["host_files"],
        "system_port": sys_port,
        "before_state_receipt_sha256": _sha_bytes(raw_before),
        "before_state_file": fname,
    }
    return entry, argv, raw_before, machine


class TestNormalBenchV1AndV2(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.project = self.root / "project"
        self.project.mkdir()
        self.data = self.root / "data"
        self.data.mkdir()
        self.fixture = _make_runtime_fixture(self.project)
        self.now = datetime.now(timezone.utc)

    def tearDown(self):
        self.tmp.cleanup()

    def _write_and_load_v1_solo(self, hw_serial="USBPHONE01", epoch="ep-1"):
        hw_sha = _sha_text(hw_serial)
        raw_before, _ = _make_baseline(hw_sha, hw_serial, epoch, action=normal_bench.CHROME)
        (self.data / "normal-bench-before.json").write_bytes(raw_before)
        argv = _canonical_argv(self.fixture, 4723)
        profile = {
            "schema": normal_bench.SCHEMA,
            "data_dir": str(self.data),
            "operator_approved_standard_lifecycle": True,
            "expires_utc": (self.now + timedelta(minutes=20)).isoformat(),
            "action": list(normal_bench.CHROME),
            "target_id": hw_sha,
            "target_serial": hw_serial,
            "target_epoch": epoch,
            "hardware_serial_sha256": hw_sha,
            "appium_pid": 1111,
            "appium_command_sha256": _sha_text(argv),
            "appium_cli_sha256": self.fixture["cli_sha256"],
            "host_files": self.fixture["host_files"],
            "system_port": 8201,
            "before_state_receipt_sha256": _sha_bytes(raw_before),
            "runtime_lock_sha256": self.fixture["lock_sha256"],
            "puma_ref": normal_bench.PUMA_PIN,
            "exploratory_chrome": True,
        }
        raw_profile = _canonical(profile)
        (self.data / "normal-bench-profile.json").write_bytes(raw_profile)
        token = _sha_bytes(raw_profile)
        env = {
            "PUMA_NORMAL_BENCH_PROFILE_SHA256": token,
            "PUMA_NORMAL_PROBE_USB": hw_serial,
            "PUMA_NORMAL_PROBE_WIFI": "",
            "PUMA_NORMAL_PROBE_HARDWARE": "",
        }
        with patch.dict(os.environ, env, clear=False), patch.object(
            normal_bench, "_single_process", return_value={"exe": str(self.fixture["node"]), "argv": argv}
        ):
            return normal_bench.load_profile(self.data, project=self.project, now=self.now), token, hw_sha

    def _write_and_load_v1_dual(self):
        usb_serial = "USBPAIR01"
        wifi_hw = "WIFIPAIR02"
        wifi_ep = "192.168.1.50:5555"
        usb_sha, wifi_sha = _sha_text(usb_serial), _sha_text(wifi_hw)
        usb_before, _ = _make_baseline(usb_sha, usb_serial, "ep-u", chrome_ver="152.0.7977.75", chrome_build="797707504")
        wifi_before, _ = _make_baseline(wifi_sha, wifi_ep, "ep-w", chrome_ver="159.0.8154.58", chrome_build="815405804")
        (self.data / "normal-bench-before-usb.json").write_bytes(usb_before)
        (self.data / "normal-bench-before-wifi.json").write_bytes(wifi_before)
        argv_u = _canonical_argv(self.fixture, 4723)
        argv_w = _canonical_argv(self.fixture, 4725)

        def build(did, ep, epoch, pid, argv, sys_port, before_bytes):
            return _canonical(
                {
                    "schema": normal_bench.SCHEMA,
                    "data_dir": str(self.data),
                    "operator_approved_standard_lifecycle": True,
                    "expires_utc": (self.now + timedelta(minutes=20)).isoformat(),
                    "action": list(normal_bench.CHROME),
                    "target_id": did,
                    "target_serial": ep,
                    "target_epoch": epoch,
                    "hardware_serial_sha256": did,
                    "appium_pid": pid,
                    "appium_command_sha256": _sha_text(argv),
                    "appium_cli_sha256": self.fixture["cli_sha256"],
                    "host_files": self.fixture["host_files"],
                    "system_port": sys_port,
                    "before_state_receipt_sha256": _sha_bytes(before_bytes),
                    "runtime_lock_sha256": self.fixture["lock_sha256"],
                    "puma_ref": normal_bench.PUMA_PIN,
                    "exploratory_chrome": True,
                }
            )

        prof_u = build(usb_sha, usb_serial, "ep-u", 2001, argv_u, 8201, usb_before)
        prof_w = build(wifi_sha, wifi_ep, "ep-w", 2002, argv_w, 8202, wifi_before)
        (self.data / "normal-bench-profile-usb.json").write_bytes(prof_u)
        (self.data / "normal-bench-profile-wifi.json").write_bytes(prof_w)
        root_prof = _canonical(
            {"schema": normal_bench.DUAL_SCHEMA, "usb_sha256": _sha_bytes(prof_u), "wifi_sha256": _sha_bytes(prof_w)}
        )
        (self.data / "normal-bench-profile.json").write_bytes(root_prof)
        token = _sha_bytes(root_prof)
        procs = {
            (2001, 4723): {"exe": str(self.fixture["node"]), "argv": argv_u},
            (2002, 4725): {"exe": str(self.fixture["node"]), "argv": argv_w},
        }
        env = {
            "PUMA_NORMAL_BENCH_PROFILE_SHA256": token,
            "PUMA_NORMAL_PROBE_USB": usb_serial,
            "PUMA_NORMAL_PROBE_WIFI": wifi_ep,
            "PUMA_NORMAL_PROBE_HARDWARE": wifi_hw,
        }
        with patch.dict(os.environ, env, clear=False), patch.object(
            normal_bench, "_single_process", side_effect=lambda pid, port=4723: procs[(pid, port)]
        ):
            loaded = normal_bench.load_profile(self.data, project=self.project, now=self.now)
        return loaded, token, usb_sha, wifi_sha, usb_serial, wifi_ep

    def _build_v2_manifest(self, *, count=3, ports=(4723, 4730, 4799), allowed_actions=None, owned_plan_digest="", **flags):
        base_specs = [
            ("USBPHONE01", "USBPHONE01", "ep-1", 3001, 8210),
            ("USBPHONE02", "USBPHONE02", "ep-2", 3002, 8211),
            ("WIFIPHONE03", "192.168.1.99:5555", "ep-3", 3003, 8212),
        ][:count]
        specs = [(hw, ep, epoch, pid, ports[i], sys_port) for i, (hw, ep, epoch, pid, sys_port) in enumerate(base_specs)]
        targets = []
        procs = {}
        for hw_serial, ep, epoch, pid, port, sys_port in specs:
            entry, argv, _, _ = _make_v2_target(
                self.fixture, self.data, hw_serial=hw_serial, endpoint=ep, epoch=epoch, pid=pid, port=port, sys_port=sys_port
            )
            targets.append(entry)
            procs[(pid, port)] = {"exe": str(self.fixture["node"]), "argv": argv}
        manifest = {
            "schema": normal_bench.V2_SCHEMA,
            "data_dir": str(self.data),
            "operator_approved_standard_lifecycle": True,
            "expires_utc": (self.now + timedelta(minutes=25)).isoformat(),
            "runtime_lock_sha256": self.fixture["lock_sha256"],
            "puma_ref": normal_bench.PUMA_PIN,
            "targets": targets,
            **flags,
        }
        if allowed_actions is not None:
            manifest["allowed_actions"] = allowed_actions
        if owned_plan_digest:
            manifest["owned_plan_digest"] = owned_plan_digest
        return manifest, procs

    def _load_v2(self, manifest, procs, extra_env=None):
        raw = _canonical(manifest)
        (self.data / "normal-bench-profile.json").write_bytes(raw)
        token = _sha_bytes(raw)
        env = {
            "PUMA_NORMAL_BENCH_PROFILE_SHA256": token,
            "PUMA_NORMAL_PROBE_USB": "",
            "PUMA_NORMAL_PROBE_WIFI": "",
            "PUMA_NORMAL_PROBE_HARDWARE": "",
        }
        if extra_env:
            env.update(extra_env)
        with patch.dict(os.environ, env, clear=False), patch.object(
            normal_bench, "_single_process", side_effect=lambda pid, port=4723: procs[(pid, port)]
        ):
            return normal_bench.load_profile(self.data, project=self.project, now=self.now), token

    def test_unprofiled_defaults_fail_closed(self):
        with patch.dict(os.environ, {"PUMA_NORMAL_BENCH_PROFILE_SHA256": ""}, clear=False):
            with self.assertRaises(PermissionError):
                normal_bench.load_profile(self.data, project=self.project)
        with self.assertRaises(PermissionError):
            normal_bench.check_plan({"nodes": []}, {}, None)
        with self.assertRaises(PermissionError):
            normal_bench.check_compiled({}, "USBPHONE01", None)
        self.assertFalse(normal_bench.is_v2_profile(None))
        self.assertFalse(normal_bench.is_v2_profile({"schema": normal_bench.SCHEMA}))

    def test_v1_solo_and_dual_backwards_compatible(self):
        solo, token, hw_sha = self._write_and_load_v1_solo()
        self.assertFalse(normal_bench.is_v2_profile(solo))
        devs = {hw_sha: _make_device(hw_sha, "USBPHONE01", "ep-1")}
        node = _make_node("n1", hw_sha, app_id="google_chrome", action_id="visit_url_new_tab", inputs={"url_string": "about:blank"})
        normal_bench.check_plan({"nodes": [node], "edges": []}, devs, solo)
        cfg = {
            "normal_bench_sha256": token,
            "device_id": hw_sha,
            "id": "google_chrome",
            "package": "com.android.chrome",
            "version": "157.0.8103.80",
            "commit": normal_bench.PUMA_PIN,
            "platform": "android",
            "module": normal_bench.ENTRYPOINTS[normal_bench.CHROME][0],
            "class_name": normal_bench.ENTRYPOINTS[normal_bench.CHROME][1],
            "appium": "http://127.0.0.1:4723",
            "steps": [{"action": "visit_url_new_tab", "arguments": {"url_string": "about:blank"}}],
            "repeat": {"count": 1},
            "policies": {"require_app_version": False},
            "exploratory_installation": {"version": "152.0.7977.75", "build": "797707504"},
        }
        normal_bench.check_compiled(cfg, "USBPHONE01", solo)

        dual, dual_token, usb_sha, wifi_sha, usb_serial, wifi_ep = self._write_and_load_v1_dual()
        self.assertFalse(normal_bench.is_v2_profile(dual))
        dual_devs = {
            usb_sha: _make_device(usb_sha, usb_serial, "ep-u"),
            wifi_sha: _make_device(
                wifi_sha,
                wifi_ep,
                "ep-w",
                packages=[{"package": "com.android.chrome", "app_version": "159.0.8154.58", "app_build": "815405804"}],
            ),
        }
        n_u = _make_node("u1", usb_sha, app_id="google_chrome", action_id="visit_url_new_tab", inputs={"url_string": "about:blank"})
        n_w = _make_node("w1", wifi_sha, app_id="google_chrome", action_id="visit_url_new_tab", inputs={"url_string": "about:blank"})
        normal_bench.check_plan({"nodes": [n_u, n_w], "edges": []}, dual_devs, dual)
        with self.assertRaises(PermissionError):
            normal_bench.check_plan({"nodes": [n_u, n_w], "edges": [{"from": "u1", "to": "w1", "condition": "always"}]}, dual_devs, dual)

    def test_v2_three_targets_multiaction_edges_blueprint_and_ports(self):
        allowed = [
            ("settings", "get_brightness", "com.android.settings", "16", normal_bench.PUMA_PIN),
            {
                "app_id": "google_chrome",
                "action_id": "visit_url_new_tab",
                "package": "com.android.chrome",
                "version": "152.0.7977.75",
                "commit": normal_bench.PUMA_PIN,
                "module": normal_bench.ENTRYPOINTS[normal_bench.CHROME][0],
                "class_name": normal_bench.ENTRYPOINTS[normal_bench.CHROME][1],
                "inputs": {"url_string": "about:blank"},
            },
        ]
        manifest, procs = self._build_v2_manifest(
            count=3,
            ports=(4723, 4730, 4799),
            allowed_actions=allowed,
            allow_edges=True,
            allow_blueprint=True,
            allow_capture_screenshot=True,
            allow_recipient_scope=True,
            allowed_recipient_scopes=["lab-recipient"],
        )
        loaded, token = self._load_v2(manifest, procs)
        self.assertTrue(normal_bench.is_v2_profile(loaded))
        self.assertEqual(len(loaded["targets"]), 3)

        ids = list(loaded["targets"])
        d1, d2, d3 = ids[0], ids[1], ids[2]
        devs = {
            t["target_id"]: _make_device(t["target_id"], t["target_serial"], t["target_epoch"])
            for t in loaded["targets"].values()
        }
        nodes = [
            _make_node("s1", d1, app_id="settings", action_id="get_brightness", capture_screenshot=True),
            _make_node(
                "s2",
                d1,
                app_id="google_chrome",
                action_id="visit_url_new_tab",
                inputs={"url_string": "about:blank"},
                blueprint_provenance={"blueprint_id": "bp-1", "content_hash": "a" * 64, "role_id": "primary"},
            ),
            _make_node("s3", d3, app_id="settings", action_id="get_brightness", target_device_id=d2, recipient_scope="lab-recipient"),
        ]
        edges = [{"from": "s1", "to": "s2", "condition": "on_success"}, {"from": "s2", "to": "s3", "condition": "always"}]
        normal_bench.check_plan({"nodes": nodes, "edges": edges}, devs, loaded, now=self.now)

        # bind_compiled and check_compiled work on non-4723/4725 approved port 4799
        t3 = normal_bench.target_profile(loaded, d3)
        self.assertTrue(normal_bench.is_v2_profile(t3))
        cfg = {
            "device_id": d3,
            "id": "settings",
            "package": "com.android.settings",
            "version": "16",
            "commit": normal_bench.PUMA_PIN,
            "platform": "android",
            "module": normal_bench.ENTRYPOINTS[normal_bench.ACTION][0],
            "class_name": normal_bench.ENTRYPOINTS[normal_bench.ACTION][1],
            "steps": [{"action": "get_brightness", "arguments": {}, "screenshot": True}],
            "repeat": {"count": 1},
            "policies": {"require_app_version": True},
            "recipient_scope": "lab-recipient",
        }
        env = {
            "PUMA_NORMAL_BENCH_PROFILE_SHA256": token,
            "PUMA_NORMAL_PROBE_USB": "",
            "PUMA_NORMAL_PROBE_WIFI": "",
            "PUMA_NORMAL_PROBE_HARDWARE": "",
        }
        with patch.dict(os.environ, env, clear=False), patch.object(
            normal_bench, "_single_process", side_effect=lambda pid, port=4723: procs[(pid, port)]
        ):
            normal_bench.bind_compiled(cfg, token, self.data, self.project)
        self.assertEqual(cfg["appium"], "http://127.0.0.1:4799")
        normal_bench.check_compiled(cfg, t3["target_serial"], t3, now=self.now)

        # Disallowed recipient scope fails closed
        cfg_bad = {**cfg, "recipient_scope": "unapproved-recipient"}
        with self.assertRaises(PermissionError):
            normal_bench.check_compiled(cfg_bad, t3["target_serial"], t3, now=self.now)

        # Unreviewed action fails closed
        bad_node = _make_node("x1", d1, app_id="whatsapp", action_id="send_message", inputs={"text": "hi"})
        with self.assertRaises(PermissionError):
            normal_bench.check_plan({"nodes": [bad_node], "edges": []}, devs, loaded, now=self.now)

        # Expired TTL fails closed
        with self.assertRaises(PermissionError):
            normal_bench.check_plan({"nodes": nodes, "edges": edges}, devs, loaded, now=self.now + timedelta(minutes=30))

        # Flag off rejects edges / blueprint / screenshot / recipient_scope
        for flag in ("allow_edges", "allow_blueprint", "allow_capture_screenshot", "allow_recipient_scope"):
            restricted = {**loaded, flag: False}
            with self.assertRaises(PermissionError, msg=f"Expected rejection when {flag}=False"):
                normal_bench.check_plan({"nodes": nodes, "edges": edges}, devs, restricted, now=self.now)

    def test_v2_rejects_duplicate_fields_bad_ports_and_missing_pins(self):
        # Duplicate port
        manifest, procs = self._build_v2_manifest(
            count=2,
            ports=(4730, 4730),
            allowed_actions=[("settings", "get_brightness", "com.android.settings", "16", normal_bench.PUMA_PIN)],
        )
        with self.assertRaises(PermissionError):
            self._load_v2(manifest, procs)

        # Out-of-range ports (4722 and 4800)
        for bad_port in (4722, 4800):
            manifest, procs = self._build_v2_manifest(
                count=1,
                ports=(bad_port,),
                allowed_actions=[("settings", "get_brightness", "com.android.settings", "16", normal_bench.PUMA_PIN)],
            )
            with self.assertRaises(PermissionError):
                self._load_v2(manifest, procs)

        # Duplicate PID / system_port / before_state_receipt_sha256
        manifest, procs = self._build_v2_manifest(
            count=2,
            ports=(4730, 4731),
            allowed_actions=[("settings", "get_brightness", "com.android.settings", "16", normal_bench.PUMA_PIN)],
        )
        for dup_key in ("appium_pid", "system_port", "before_state_receipt_sha256", "target_serial", "hardware_serial_sha256"):
            bad = json.loads(json.dumps(manifest))
            bad["targets"][1][dup_key] = bad["targets"][0][dup_key]
            with self.assertRaises(PermissionError, msg=f"Expected duplicate {dup_key} rejection"):
                self._load_v2(bad, procs)

        # Missing both allowed_actions and owned_plan_digest fails closed
        manifest, procs = self._build_v2_manifest(count=1, ports=(4730,))
        with self.assertRaises(PermissionError):
            self._load_v2(manifest, procs)

        # Wrong commit pin fails closed
        manifest, procs = self._build_v2_manifest(
            count=1,
            ports=(4730,),
            allowed_actions=[("settings", "get_brightness", "com.android.settings", "16", "0" * 40)],
        )
        with self.assertRaises(PermissionError):
            self._load_v2(manifest, procs)


class TestNormalSavedPlanSealing(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.hw1 = "PHONEONE01"
        self.hw2 = "PHONETWO02"
        self.d1 = _sha_text(self.hw1)
        self.d2 = _sha_text(self.hw2)
        self.devices = {
            self.d1: _make_device(self.d1, self.hw1, "ep-1"),
            self.d2: _make_device(self.d2, self.hw2, "ep-2"),
        }

    def _v2_bench(self, *, owned_plan_digest="", allow_edges=True, allow_blueprint=True, allow_capture=True, allow_recipient=True, expires=None):
        return {
            "schema": normal_bench.V2_SCHEMA,
            "profile_sha256": "f" * 64,
            "operator_approved_standard_lifecycle": True,
            "expires_utc": (expires or (self.now + timedelta(minutes=20))).isoformat(),
            "puma_ref": normal_bench.PUMA_PIN,
            "allowed_actions": [
                ("settings", "get_brightness", "com.android.settings", "16", normal_bench.PUMA_PIN),
                {
                    "app_id": "google_chrome",
                    "action_id": "visit_url_new_tab",
                    "package": "com.android.chrome",
                    "version": "152.0.7977.75",
                    "commit": normal_bench.PUMA_PIN,
                    "inputs": {"url_string": "https://secret.invalid/token=xyz123"},
                },
            ],
            "owned_plan_digest": owned_plan_digest,
            "allow_edges": allow_edges,
            "allow_blueprint": allow_blueprint,
            "allow_capture_screenshot": allow_capture,
            "allow_recipient_scope": allow_recipient,
            "targets": {
                self.d1: {
                    "target_id": self.d1,
                    "hardware_serial_sha256": self.d1,
                    "target_serial": self.hw1,
                    "target_epoch": "ep-1",
                    "appium_pid": 4001,
                    "appium_port": 4723,
                    "system_port": 8220,
                    "before_state_receipt_sha256": "a" * 64,
                },
                self.d2: {
                    "target_id": self.d2,
                    "hardware_serial_sha256": self.d2,
                    "target_serial": self.hw2,
                    "target_epoch": "ep-2",
                    "appium_pid": 4002,
                    "appium_port": 4740,
                    "system_port": 8221,
                    "before_state_receipt_sha256": "b" * 64,
                },
            },
        }

    def test_describe_blocks_without_v2_and_unlocks_with_matching_v2(self):
        n1 = _make_node(
            "n1",
            self.d1,
            app_id="settings",
            action_id="get_brightness",
            capture_screenshot=True,
            blueprint_provenance={"blueprint_id": "bp-1", "content_hash": "c" * 64, "role_id": "actor_a"},
        )
        n2 = _make_node(
            "n2",
            self.d1,
            app_id="google_chrome",
            action_id="visit_url_new_tab",
            inputs={"url_string": "https://secret.invalid/token=xyz123"},
            target_device_id=self.d2,
            recipient_scope="secret-peer@example.test",
        )
        edges = [{"from": "n1", "to": "n2", "condition": "if_contains:secret-condition-token"}]
        scn = _make_scenario([n1, n2], edges)
        fp = "1" * 64

        # Default (no bench profile): strict v1 blockers remain
        v1_desc = normal_saved_plan.describe(scn, scn, self.devices, fp)
        self.assertEqual(v1_desc["driver_shape"], "outside_scope")
        self.assertIn("linked_physical_actions_not_qualified", v1_desc["blockers"])
        self.assertIn("blueprint_not_reviewed_by_current_driver", v1_desc["blockers"])
        self.assertIn("additional_physical_operation_not_qualified", v1_desc["blockers"])
        self.assertFalse(v1_desc["execution_authorized"])

        # UI summary redacts secrets/serials/URLs/condition text
        rendered = json.dumps(v1_desc)
        for leak in (self.hw1, self.hw2, "secret.invalid", "xyz123", "secret-condition-token", "secret-peer@example.test"):
            self.assertNotIn(leak, rendered)

        # v1 profile does NOT unlock v1 blockers
        v1_profile_desc = normal_saved_plan.describe(scn, scn, self.devices, fp, bench_profile={"schema": normal_bench.SCHEMA})
        self.assertIn("linked_physical_actions_not_qualified", v1_profile_desc["blockers"])

        # Matching v2 profile removes narrow v1 blockers
        bench = self._v2_bench(owned_plan_digest=v1_desc["digest"])
        v2_desc = normal_saved_plan.describe(scn, scn, self.devices, fp, bench_profile=bench, now=self.now)
        self.assertEqual(v2_desc["digest"], v1_desc["digest"])
        self.assertEqual(v2_desc["blockers"], [])
        self.assertEqual(v2_desc["driver_shape"], "requires_existing_bench")
        self.assertFalse(v2_desc["execution_authorized"])

        # Missing each individual v2 permission flag or expired TTL fails closed
        for kw in (
            {"allow_edges": False},
            {"allow_blueprint": False},
            {"allow_capture": False},
            {"allow_recipient": False},
            {"expires": self.now - timedelta(seconds=1)},
        ):
            bad_bench = self._v2_bench(owned_plan_digest=v1_desc["digest"], **kw)
            bad_desc = normal_saved_plan.describe(scn, scn, self.devices, fp, bench_profile=bad_bench, now=self.now)
            self.assertEqual(bad_desc["driver_shape"], "outside_scope", msg=f"Expected fail-closed for {kw}")
            self.assertIn("v2_bench_profile_does_not_cover_plan", bad_desc["blockers"])

        # Any edit changes digest and fails owned_plan_digest / require_match
        edited_nodes = [
            {**n1, "blueprint_provenance": {**n1["blueprint_provenance"], "content_hash": "d" * 64}},
            n2,
        ]
        edited_scn = _make_scenario(edited_nodes, edges)
        edited_desc = normal_saved_plan.describe(edited_scn, edited_scn, self.devices, fp, bench_profile=bench, now=self.now)
        self.assertNotEqual(edited_desc["digest"], v1_desc["digest"])
        self.assertEqual(edited_desc["driver_shape"], "outside_scope")
        self.assertIn("v2_bench_profile_does_not_cover_plan", edited_desc["blockers"])
        with self.assertRaises(normal_saved_plan.OwnedPlanChanged):
            normal_saved_plan.require_match(v1_desc["digest"], edited_desc)

        # Changing only edge condition text changes digest
        edited_edge_scn = _make_scenario([n1, n2], [{"from": "n1", "to": "n2", "condition": "if_contains:other-token"}])
        edited_edge_desc = normal_saved_plan.describe(edited_edge_scn, edited_edge_scn, self.devices, fp)
        self.assertNotEqual(edited_edge_desc["digest"], v1_desc["digest"])


class TestNormalLifecycleSameRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.local_appdata = self.root / "localappdata"
        self.local_appdata.mkdir()
        self.data = self.root / "data"
        self.data.mkdir()
        self.serial = "LIFECYCLE01"
        self.hw_sha = _sha_text(self.serial)
        self.asset = "physical-asset:" + self.hw_sha
        self.serials = [self.serial, self.asset]
        self.machine = _make_machine_obs(self.hw_sha, self.serial, "ep-1")
        self.srun = "srun-abc123"
        self.digest = "e" * 64
        self.env_patch = patch.dict(os.environ, {"LOCALAPPDATA": str(self.local_appdata)}, clear=False)
        self.env_patch.start()

    def tearDown(self):
        self.env_patch.stop()
        self.tmp.cleanup()

    def _cleanup_payload(self, session_tag: str):
        now = datetime.now(timezone.utc).isoformat()
        return {
            "status": "invalid_session_id",
            "source": "exact_owned_webdriver_session_readback",
            "same_listener_verified": True,
            "session_sha256": _sha_text(session_tag),
            "listener_identity_sha256": _sha_text("listener-1"),
            "observed_utc": now,
        }

    def _guard_folder(self):
        return self.local_appdata / "PumaCanvasPhysicalGuard" / "normal-lifecycle"

    def test_same_run_multistep_and_sticky_pending(self):
        # Step 1 admitted
        keys = normal_lifecycle.begin(
            self.data, self.serials, "att-1",
            scenario_run_id=self.srun, owned_plan_digest=self.digest, allow_same_run=True,
        )
        folder = self._guard_folder()
        for k in keys:
            self.assertTrue((folder / f"{k}.pending").is_file())

        # Cannot start step 2 while step 1 has not exited cleanly or recorded session absence
        with self.assertRaises(DeviceBusy):
            normal_lifecycle.begin(
                self.data, self.serials, "att-2",
                scenario_run_id=self.srun, owned_plan_digest=self.digest, allow_same_run=True,
            )

        # Clean exit alone (no session absence) still blocks step 2
        normal_lifecycle.finish(self.data, keys, "att-1", stage="host_runner_returned", clean_worker_exit=True)
        with self.assertRaises(DeviceBusy):
            normal_lifecycle.begin(
                self.data, self.serials, "att-2",
                scenario_run_id=self.srun, owned_plan_digest=self.digest, allow_same_run=True,
            )

        # Record session absence to append-only JSONL; verify idempotency and conflict rejection
        cleanup1 = self._cleanup_payload("sess-1")
        now = datetime.now(timezone.utc).isoformat()
        rec1 = normal_lifecycle.record_session_absence(
            self.data, serial=self.serial, hardware_sha256=self.hw_sha,
            attempt="att-1", cleanup=cleanup1, quit_returned_utc=now, machine_before=self.machine,
        )
        rec1_dup = normal_lifecycle.record_session_absence(
            self.data, serial=self.serial, hardware_sha256=self.hw_sha,
            attempt="att-1", cleanup=cleanup1, quit_returned_utc=now, machine_before=self.machine,
        )
        self.assertEqual(rec1, rec1_dup)
        asset_key = _sha_text(self.asset)
        jsonl = folder / f"{asset_key}.session-absence.jsonl"
        self.assertEqual(len([l for l in jsonl.read_text(encoding="utf-8").splitlines() if l.strip()]), 1)

        with self.assertRaises(ValueError):
            normal_lifecycle.record_session_absence(
                self.data, serial=self.serial, hardware_sha256=self.hw_sha,
                attempt="att-1", cleanup=self._cleanup_payload("sess-DIFFERENT"), quit_returned_utc=now, machine_before=self.machine,
            )

        # Sticky .pending STILL present after clean exit
        for k in keys:
            self.assertTrue((folder / f"{k}.pending").is_file())

        # Different run, different plan digest, allow_same_run=False, or duplicate attempt all raise DeviceBusy
        with self.assertRaises(DeviceBusy):
            normal_lifecycle.begin(self.data, self.serials, "att-2", scenario_run_id=self.srun, owned_plan_digest=self.digest, allow_same_run=False)
        with self.assertRaises(DeviceBusy):
            normal_lifecycle.begin(self.data, self.serials, "att-2", scenario_run_id="srun-other", owned_plan_digest=self.digest, allow_same_run=True)
        with self.assertRaises(DeviceBusy):
            normal_lifecycle.begin(self.data, self.serials, "att-2", scenario_run_id=self.srun, owned_plan_digest="9" * 64, allow_same_run=True)
        with self.assertRaises(DeviceBusy):
            normal_lifecycle.begin(self.data, self.serials, "att-1", scenario_run_id=self.srun, owned_plan_digest=self.digest, allow_same_run=True)

        # Step 2 succeeds on matching run + digest + clean exit + session absence
        normal_lifecycle.begin(
            self.data, self.serials, "att-2",
            scenario_run_id=self.srun, owned_plan_digest=self.digest, allow_same_run=True,
        )
        # Step 2 dirty exit blocks step 3 even if session absence is recorded
        normal_lifecycle.finish(self.data, keys, "att-2", stage="host_runner_returned", clean_worker_exit=False)
        normal_lifecycle.record_session_absence(
            self.data, serial=self.serial, hardware_sha256=self.hw_sha,
            attempt="att-2", cleanup=self._cleanup_payload("sess-2"), quit_returned_utc=now, machine_before=self.machine,
        )
        self.assertEqual(len([l for l in jsonl.read_text(encoding="utf-8").splitlines() if l.strip()]), 2)
        with self.assertRaises(DeviceBusy):
            normal_lifecycle.begin(
                self.data, self.serials, "att-3",
                scenario_run_id=self.srun, owned_plan_digest=self.digest, allow_same_run=True,
            )

        # Sticky .pending STILL present after failed exit; review_status stays quarantined
        for k in keys:
            self.assertTrue((folder / f"{k}.pending").is_file())
        status = normal_lifecycle.review_status(self.data, serial=self.serial, hardware_sha256=self.hw_sha)
        self.assertTrue(status["quarantine_pending"])
        self.assertFalse(status["reuse_authorized"])
        self.assertEqual(status["admission"]["attempt"], "att-2")

    def test_legacy_single_session_absence_json_backward_compat(self):
        keys = normal_lifecycle.begin(
            self.data, self.serials, "leg-1",
            scenario_run_id=self.srun, owned_plan_digest=self.digest, allow_same_run=True,
        )
        normal_lifecycle.finish(self.data, keys, "leg-1", stage="host_runner_returned", clean_worker_exit=True)
        folder = self._guard_folder()
        markers = {k: _sha_bytes((folder / f"{k}.pending").read_bytes()) for k in keys}
        asset_key = _sha_text(self.asset)
        cleanup = self._cleanup_payload("leg-sess-1")
        now = datetime.now(timezone.utc).isoformat()
        legacy = {
            **cleanup,
            "attempt": "leg-1",
            "hardware_sha256": self.hw_sha,
            "markers": markers,
            "quit_returned_utc": now,
            "machine_before_sha256": _sha_text(json.dumps(self.machine, sort_keys=True, separators=(",", ":"))),
        }
        (folder / f"{asset_key}.session-absence.json").write_text(json.dumps(legacy, sort_keys=True), encoding="utf-8")

        # Step 2 reads legacy .session-absence.json seamlessly
        normal_lifecycle.begin(
            self.data, self.serials, "leg-2",
            scenario_run_id=self.srun, owned_plan_digest=self.digest, allow_same_run=True,
        )
        normal_lifecycle.finish(self.data, keys, "leg-2", stage="host_runner_returned", clean_worker_exit=True)
        normal_lifecycle.record_session_absence(
            self.data, serial=self.serial, hardware_sha256=self.hw_sha,
            attempt="leg-2", cleanup=self._cleanup_payload("leg-sess-2"), quit_returned_utc=now, machine_before=self.machine,
        )
        self.assertTrue((folder / f"{asset_key}.session-absence.json").is_file())
        self.assertTrue((folder / f"{asset_key}.session-absence.jsonl").is_file())


class TestPortsSetupAndLaunchInputs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.project = self.root / "project"
        self.project.mkdir()
        self.data = self.root / "data"
        self.data.mkdir()
        (self.data / "workbench.sqlite3").write_bytes(b"sqlite-placeholder")
        self.fixture = _make_runtime_fixture(self.project)
        self.now = datetime.now(timezone.utc)

    def tearDown(self):
        self.tmp.cleanup()

    def test_bounded_session_query_port_range(self):
        mock_conn = MagicMock()
        mock_resp = MagicMock()
        mock_resp.status = 404
        mock_resp.read.return_value = json.dumps({"value": {"error": "invalid session id"}}).encode("utf-8")
        mock_conn.getresponse.return_value = mock_resp

        with patch.object(normal_session_cleanup, "HTTPConnection", return_value=mock_conn) as ctor:
            for port in (4723, 4725, 4742, 4799):
                self.assertEqual(normal_session_cleanup.bounded_session_query(port, "abcdef123456"), "invalid_session_id")
                ctor.assert_called_with("127.0.0.1", port, timeout=4)

        for bad_port in (4722, 4800, 8080, True, "4723"):
            with self.assertRaises(ValueError):
                normal_session_cleanup.bounded_session_query(bad_port, "abcdef123456")

    def test_verify_canonical_appium_command_port_range(self):
        for port in (4723, 4725, 4755, 4799):
            argv = _canonical_argv(self.fixture, port)
            res = normal_observation.verify_canonical_appium_command(
                argv=argv,
                node=self.fixture["node"],
                appium_manifest=self.fixture["appium_manifest"],
                reviewed_cli_sha256=self.fixture["cli_sha256"],
                port=port,
            )
            self.assertEqual(res["explicit_driver"], "uiautomator2")

        for bad_port in (4722, 4800, True):
            with self.assertRaises(ValueError):
                normal_observation.verify_canonical_appium_command(
                    argv=_canonical_argv(self.fixture, 4723),
                    node=self.fixture["node"],
                    appium_manifest=self.fixture["appium_manifest"],
                    reviewed_cli_sha256=self.fixture["cli_sha256"],
                    port=bad_port,
                )

        # Reject non-loopback address
        non_loopback = _canonical_argv(self.fixture, 4755).replace("127.0.0.1", "0.0.0.0")
        with self.assertRaises(ValueError):
            normal_observation.verify_canonical_appium_command(
                argv=non_loopback,
                node=self.fixture["node"],
                appium_manifest=self.fixture["appium_manifest"],
                reviewed_cli_sha256=self.fixture["cli_sha256"],
                port=4755,
            )

    def test_normal_setup_and_launch_inputs_v2_three_targets(self):
        specs = [
            ("r1", "SETUPUSB01", "SETUPUSB01", "ep-1", 5001, 4723, 8230, "152.0.7977.75", "797707504"),
            ("r2", "SETUPUSB02", "SETUPUSB02", "ep-2", 5002, 4735, 8231, "152.0.7977.75", "797707504"),
            ("r3", "SETUPWIFI03", "192.168.1.77:5555", "ep-3", 5003, 4799, 8232, "159.0.8154.58", "815405804"),
        ]
        roles, devices, proofs, registered, cleanup, baselines = [], {}, {}, set(), {}, {}
        for label, hw, ep, epoch, pid, port, sys_port, chrome_ver, chrome_build in specs:
            did = _sha_text(hw)
            raw_before, _ = _make_baseline(did, ep, epoch, chrome_ver=chrome_ver, chrome_build=chrome_build)
            argv = _canonical_argv(self.fixture, port)
            roles.append({"label": label, "device_id": did})
            devices[did] = _make_device(
                did, ep, epoch,
                packages=[
                    {"package": "com.android.settings", "app_version": "16", "app_build": "16"},
                    {"package": "com.android.chrome", "app_version": chrome_ver, "app_build": chrome_build},
                ],
            )
            registered.add(did)
            cleanup[did] = False
            baselines[did] = raw_before
            proofs[did] = {
                "device_id": did,
                "hardware_serial": hw,
                "active_epoch_id": epoch,
                "explicit_driver": "uiautomator2",
                "appium_cli_sha256": self.fixture["cli_sha256"],
                "appium_command_sha256": _sha_text(argv),
                "runtime_versions": dict(normal_bench.EXPECTED_VERSIONS),
                "host_files": self.fixture["host_files"],
                "action": list(normal_bench.CHROME),
                "url": "about:blank",
                "signed_out_clean_offline_no_prompts": True,
                "before_state_sha256": _sha_bytes(raw_before),
                "chrome_version": chrome_ver,
                "chrome_build": chrome_build,
                "appium_pid": pid,
                "loopback_port": port,
                "system_port": sys_port,
                "observed_utc": self.now.isoformat(),
            }
        runtime = {"lock_matches": True, "puma_pin_matches": True}

        # v1 still rejects 3 roles
        with self.assertRaises(ValueError):
            normal_setup.review_binding(roles=roles, devices=devices, proofs=proofs, runtime=runtime, registered=registered, cleanup=cleanup)

        # v2 accepts 3 targets on ports 4723, 4735, 4799
        review = normal_setup.review_binding(
            roles=roles, devices=devices, proofs=proofs, runtime=runtime, registered=registered, cleanup=cleanup, schema_version=2
        )
        self.assertEqual(review["state"], "submitted_records_match")

        # v2 rejects duplicate loopback ports
        dup_proofs = json.loads(json.dumps(proofs))
        dup_proofs[roles[1]["device_id"]]["loopback_port"] = 4723
        dup_review = normal_setup.review_binding(
            roles=roles, devices=devices, proofs=dup_proofs, runtime=runtime, registered=registered, cleanup=cleanup, schema_version=2
        )
        self.assertEqual(dup_review["state"], "requirements_missing")

        generated = normal_setup.generate_launch_profiles(
            roles=roles,
            devices=devices,
            proofs=proofs,
            runtime=runtime,
            registered=registered,
            cleanup=cleanup,
            baselines=baselines,
            data_directory=str(self.data),
            runtime_lock_sha256=self.fixture["lock_sha256"],
            now=self.now,
            operator_approved_standard_lifecycle=True,
            schema_version=2,
            allowed_actions=[("settings", "get_brightness", "com.android.settings", "16", normal_bench.PUMA_PIN)],
            allow_edges=True,
        )
        self.assertFalse(generated["run_authorized"])

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for name, content in generated["profiles"].items():
                z.writestr(name, content)
            z.writestr("reviewed-launch-parameters.json", _canonical(generated["launch_parameters"]))
        raw_zip = buf.getvalue()
        staged = normal_launch_inputs.stage_launch_inputs(self.data, raw_zip, _sha_bytes(raw_zip))
        self.assertTrue(Path(staged["ReviewedInputDirectory"]).is_dir())
        self.assertTrue((Path(staged["ReviewedInputDirectory"]) / "normal-bench-profile.json").is_file())

        # Reject tampered launch params digest
        bad_buf = io.BytesIO()
        with zipfile.ZipFile(bad_buf, "w") as z:
            for name, content in generated["profiles"].items():
                z.writestr(name, content)
            bad_params = {**generated["launch_parameters"], "ReviewedProbeUsbSerial": "WRONGUSB"}
            z.writestr("reviewed-launch-parameters.json", _canonical(bad_params))
        bad_zip = bad_buf.getvalue()
        with self.assertRaises(ValueError):
            normal_launch_inputs.stage_launch_inputs(self.data, bad_zip, _sha_bytes(bad_zip))


if __name__ == "__main__":
    unittest.main()
