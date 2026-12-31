"""Headless Chrome CDP end-to-end test for Operation BRIDGE v2 (BR-04).

Exercises the real rendered PUMA Canvas UI in headless Chrome against a live
``server.py`` loopback process with clearly-labelled CONTROLLED_TEST_DOUBLE
macOS/iOS doubles (never physical hardware, never ADB, never real UDIDs).
"""

from __future__ import annotations

import ast
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any
import unittest
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

REPO_ROOT = Path(__file__).resolve().parents[1]
SYNTH_UDID = "00008110-0000000000000006"
SYNTH_COREDEVICE_UUID = "00000000-0000-4000-8000-000000000006"
DEFAULT_CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
DEFAULT_SCREENSHOT_DIR = (
    Path(__file__).resolve().parents[1] / "local-data" / "bridge_screenshots"
)

_WRAPPER_SOURCE = r'''"""CONTROLLED_TEST_DOUBLE launcher wrapper for BR-04 headless Chrome E2E."""
from __future__ import annotations

import ast
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading

EVENT_LOCK = threading.Lock()
EVENT_LOG = Path(os.environ["PUMA_E2E_EVENT_LOG"])
SYNTH_UDID = os.environ["PUMA_E2E_SYNTH_UDID"]
SYNTH_COREDEVICE_UUID = os.environ["PUMA_E2E_SYNTH_COREDEVICE"]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _record(kind: str, payload: dict) -> None:
    entry = {"kind": kind, "utc": _utc_now(), "mode": "CONTROLLED_TEST_DOUBLE", **payload}
    with EVENT_LOCK:
        with EVENT_LOG.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


print("CONTROLLED_TEST_DOUBLE: macOS/iOS E2E test doubles active (not physical hardware).", file=sys.stderr, flush=True)

# 1. Import stdlib and Canvas modules while sys.platform is native so Windows
#    urllib.request does not attempt to import macOS-only _scproxy.
repo_root = os.environ["PUMA_E2E_REPO_ROOT"]
if repo_root not in sys.path:
    sys.path.insert(0, repo_root)

import action_catalog
import server
import workbench as wb
from puma_canvas import ios_discovery
from puma_canvas.engine import executor

# Simulate macOS host environment AFTER imports, then clear action_catalog cache.
sys.platform = "darwin"
_orig_which = shutil.which


def _fake_which(cmd: str, mode: int = os.F_OK | os.X_OK, path: str | None = None) -> str | None:
    name = str(cmd or "").strip().lower()
    if name in {"xcrun", "xcodebuild"}:
        return f"/usr/bin/{name}"
    if name == "appium":
        return "/opt/homebrew/bin/appium"
    if name in {"adb", "adb.exe"}:
        return None
    return _orig_which(cmd, mode=mode, path=path)


shutil.which = _fake_which  # type: ignore[assignment]
action_catalog.clear_cache()

# 2. Block any ADB call and record attempts so test can assert zero ADB subprocess invocations.
def _blocked_adb(*args, **kwargs):
    _record("adb_discovery_probe_blocked", {"args": [str(a) for a in args]})
    raise FileNotFoundError("adb not installed on macOS host")


wb._adb = _blocked_adb  # type: ignore[assignment]

# 3. Return ready Appium 3.9.1 health status without touching network.
def _fake_appium_health(endpoint=None) -> dict:
    return {
        "reachable": True,
        "ready": True,
        "version": "3.9.1",
        "checked": _utc_now(),
        "url": str(endpoint or os.environ.get("PUMA_APPIUM_URL") or "http://127.0.0.1:4723"),
        "message": "CONTROLLED_TEST_DOUBLE Appium ready",
    }


wb.appium_health = _fake_appium_health  # type: ignore[assignment]

# 4. Controlled iOS discovery double returning synthetic DFU Phone 6 over USB.
def _fake_discover_ios_devices(*, timeout_s: float = 10.0, run_cmd=None, platform_override=None) -> dict:
    _record("ios_discovery_called", {"timeout_s": timeout_s})
    return {
        "status": "ok",
        "devices": [
            {
                "udid": SYNTH_UDID,
                "coredevice_id": SYNTH_COREDEVICE_UUID,
                "name": "DFU Phone 6",
                "kind": "physical_candidate",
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
                "origin_provenance": "ios_discovery",
                "device_origin": "physical",
                "form_factor": "physical",
                "is_synthetic": False,
                "physical_identity_observed": True,
                "source": "CONTROLLED_TEST_DOUBLE",
            }
        ],
        "offline_devices": [],
        "excluded_count": 0,
        "source": "devicectl",
        "error": "",
        "checked_utc": _utc_now(),
    }


ios_discovery.discover_ios_devices = _fake_discover_ios_devices  # type: ignore[assignment]

# 5. Intercept executor subprocess.Popen so real _verify_ios_dispatch_authorization,
#    owned_dispatch checks, WDA port locks, and --allow-ios-execution argv construction
#    all execute verbatim without launching any physical handset session.
_orig_exec_popen = executor.subprocess.Popen
_orig_global_popen = subprocess.Popen
_orig_global_run = subprocess.run


class _CompletedDoubleProc:
    def __init__(self, rc: int = 0) -> None:
        self.returncode = rc
        self.pid = 990001

    def poll(self) -> int:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        return self.returncode

    def terminate(self) -> None:
        pass

    def kill(self) -> None:
        pass


def _extract_embedded_config(script_path: Path) -> dict:
    src = script_path.read_text(encoding="utf-8")
    m = re.search(r"raise SystemExit\(main\(json\.loads\((.*)\)\)\)", src, flags=re.DOTALL)
    if not m:
        raise ValueError(f"Could not extract embedded config from {script_path}")
    raw_json = ast.literal_eval(m.group(1))
    return json.loads(raw_json)


def _write_synthetic_ios_result(output_dir: Path, config: dict) -> Path:
    steps = list(config.get("steps") or [])
    first_action = str((steps[0] if steps else {}).get("action") or "action")
    run_id = f"WB-e2e-{first_action[:16]}"
    run_dir = output_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    obs_utc = _utc_now()
    scenarios = {}
    for idx, step in enumerate(steps, 1):
        act_id = str(step.get("action") or "action")
        key = f"step-{idx:02d}-{act_id}"
        args = dict(step.get("arguments") or {})
        scenarios[key] = {
            "action": str(step.get("label") or act_id),
            "expected": str(step.get("expected") or "Synthetic controlled double completed"),
            "status": "PASS",
            "utc": obs_utc,
            "observed": {
                "control_mode": "CONTROLLED_TEST_DOUBLE",
                "action_id": act_id,
                "arguments": args,
            },
            "attempt_id": str(config.get("attempt_id") or "att-1"),
            "platform": "ios",
            "device_os_version": "26.6.1",
            "device_os_version_source": "ios_session_capabilities",
            "observed_app_version": "26.2",
            "observed_app_version_source": "ios_bundle_info",
            "observed_at_utc": obs_utc,
            "app_version": "26.2",
            "supported_version": str(config.get("version") or "26.2"),
            "commit": str(config.get("commit") or ""),
            "parameters": args,
            "duration_ms": 250,
            "execution_stage": "activity_returned",
            "outcome_status": "activity_returned",
            "retry_eligible": False,
            "reconciliation_reason": "",
            "diagnostics": {
                "execution_stage": "activity_returned",
                "outcome_status": "activity_returned",
                "platform": "ios",
                "device_os_version": "26.6.1",
                "device_os_version_source": "ios_session_capabilities",
                "observed_app_version": "26.2",
                "observed_app_version_source": "ios_bundle_info",
                "observed_at_utc": obs_utc,
                "android_release": "",
                "control_mode": "CONTROLLED_TEST_DOUBLE",
            },
        }
    payload = {
        "metadata": {
            "run_id": run_id,
            "app_id": str(config.get("id") or ""),
            "app_package": str(config.get("package") or ""),
            "started_utc": obs_utc,
            "platform": "ios",
            "device_os_version": "26.6.1",
            "device_os_version_source": "ios_session_capabilities",
            "observed_app_version": "26.2",
            "observed_app_version_source": "ios_bundle_info",
            "observed_at_utc": obs_utc,
            "supported_version": str(config.get("version") or "26.2"),
            "android_release": "",
            "version_mode": "pinned_match",
            "commit": str(config.get("commit") or ""),
            "attempt_id": str(config.get("attempt_id") or "att-1"),
            "control_mode": "CONTROLLED_TEST_DOUBLE",
        },
        "scenarios": scenarios,
    }
    res_path = run_dir / "results.json"
    res_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return res_path


def _is_adb_cmd(cmd) -> bool:
    if isinstance(cmd, (list, tuple)) and cmd:
        head = Path(str(cmd[0])).name.lower()
        return head in {"adb", "adb.exe"}
    if isinstance(cmd, str):
        first = cmd.strip().split()[0] if cmd.strip() else ""
        return Path(first).name.lower() in {"adb", "adb.exe"}
    return False


def _fake_popen(cmd, *args, **kwargs):
    if _is_adb_cmd(cmd):
        cmd_list = [str(x) for x in cmd] if isinstance(cmd, (list, tuple)) else [str(cmd)]
        _record("adb_call_blocked", {"cmd": cmd_list})
        raise FileNotFoundError("adb blocked in CONTROLLED_TEST_DOUBLE E2E test")
    cmd_list = [str(x) for x in cmd] if isinstance(cmd, (list, tuple)) else []
    script_arg = next((Path(c) for c in cmd_list if c.endswith("node_runner.py")), None)
    if script_arg is not None and script_arg.is_file():
        config = _extract_embedded_config(script_arg)
        out_idx = cmd_list.index("--output") + 1
        out_dir = Path(cmd_list[out_idx])
        res_path = _write_synthetic_ios_result(out_dir, config)
        _record(
            "runner_dispatched",
            {
                "argv": cmd_list,
                "has_allow_ios_execution": "--allow-ios-execution" in cmd_list,
                "app_id": config.get("id"),
                "actions": [s.get("action") for s in (config.get("steps") or [])],
                "results_file": res_path.name,
            },
        )
        stdout_fh = kwargs.get("stdout")
        if stdout_fh is not None and hasattr(stdout_fh, "write"):
            try:
                stdout_fh.write(b"CONTROLLED_TEST_DOUBLE: synthetic iOS run completed.\n")
                stdout_fh.flush()
            except Exception:
                pass
        return _CompletedDoubleProc(0)
    return _orig_global_popen(cmd, *args, **kwargs)


def _fake_run(cmd, *args, **kwargs):
    if _is_adb_cmd(cmd):
        cmd_str = " ".join(str(x) for x in cmd) if isinstance(cmd, (list, tuple)) else str(cmd)
        import traceback
        stack_txt = "".join(traceback.format_stack(limit=10))
        if cmd_str.strip() == "adb --version" and "adb_pywrapper" in stack_txt:
            _record("adb_pywrapper_import_probe_blocked", {"cmd": [cmd_str]})
            raise FileNotFoundError("adb not installed on macOS host")
        _record("adb_call_blocked", {"cmd": [cmd_str]})
        raise FileNotFoundError("adb blocked in CONTROLLED_TEST_DOUBLE E2E test")
    return _orig_global_run(cmd, *args, **kwargs)


executor.subprocess.Popen = _fake_popen  # type: ignore[assignment]
subprocess.Popen = _fake_popen  # type: ignore[assignment]
subprocess.run = _fake_run  # type: ignore[assignment]

if __name__ == "__main__":
    server.main()
'''


def _find_chrome_path() -> Path | None:
    env = os.environ.get("CHROME_EXE", "").strip()
    if env and Path(env).is_file():
        return Path(env)
    if DEFAULT_CHROME.is_file():
        return DEFAULT_CHROME
    return None


def _find_staged_research() -> Path | None:
    env = os.environ.get("PUMA_RESEARCH_ROOT", "").strip()
    if env and (Path(env) / "docs" / "puma_app_capabilities.json").is_file():
        return Path(env)
    parent = REPO_ROOT.parent
    if (parent / "puma" / ".git").exists() and (parent / "docs" / "puma_app_capabilities.json").is_file():
        return parent
    return None


def _http_json(
    url: str,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 15.0,
) -> tuple[int, Any]:
    hdrs = dict(headers or {})
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = Request(url, data=data, headers=hdrs, method=method)
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw) if raw.strip() else None
    except HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw) if raw.strip() else None
        except ValueError:
            body = raw
        raise RuntimeError(f"HTTP {err.code} for {method} {url}: {body}") from err


class _MinimalCDPClient:
    """Tiny RFC 6455 WebSocket CDP client using Python stdlib only."""

    def __init__(self, ws_url: str, timeout: float = 20.0) -> None:
        if not ws_url.startswith("ws://"):
            raise ValueError(f"Only ws:// loopback CDP URLs supported: {ws_url}")
        rest = ws_url[5:]
        host_port, _, path = rest.partition("/")
        path = "/" + path
        host, _, port_s = host_port.partition(":")
        if host not in {"127.0.0.1", "localhost"}:
            raise ValueError(f"Refusing non-loopback CDP host: {host}")
        self._sock = socket.create_connection((host, int(port_s)), timeout=timeout)
        self._sock.settimeout(timeout)
        self._buf = bytearray()
        self._next_id = 0
        self.events: list[dict[str, Any]] = []
        self._handshake(host_port, path)

    def _handshake(self, host_port: str, path: str) -> None:
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host_port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        ).encode("ascii")
        self._sock.sendall(req)
        while b"\r\n\r\n" not in self._buf:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise ConnectionError("CDP WebSocket handshake closed unexpectedly.")
            self._buf.extend(chunk)
        head_end = self._buf.index(b"\r\n\r\n") + 4
        head = bytes(self._buf[:head_end]).decode("latin-1")
        del self._buf[:head_end]
        if "101" not in head.splitlines()[0]:
            raise ConnectionError(f"CDP WebSocket upgrade failed: {head.splitlines()[0]}")
        expected = base64.b64encode(
            hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
        ).decode("ascii")
        if expected.lower() not in head.lower():
            raise ConnectionError("CDP WebSocket Sec-WebSocket-Accept mismatch.")

    def _recv_exact(self, n: int) -> bytes:
        while len(self._buf) < n:
            chunk = self._sock.recv(65536)
            if not chunk:
                raise ConnectionError("CDP WebSocket closed while reading frame.")
            self._buf.extend(chunk)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        mask_key = os.urandom(4)
        length = len(payload)
        header = bytearray([0x80 | (opcode & 0x0F)])
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        header.extend(mask_key)
        masked = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))
        self._sock.sendall(bytes(header) + masked)

    def _recv_message(self) -> str:
        fragments: list[bytes] = []
        while True:
            b0, b1 = self._recv_exact(2)
            fin = bool(b0 & 0x80)
            opcode = b0 & 0x0F
            masked = bool(b1 & 0x80)
            length = b1 & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._recv_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if masked else b""
            data = self._recv_exact(length)
            if masked:
                data = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
            if opcode == 0x8:
                raise ConnectionError("CDP WebSocket received close frame.")
            if opcode == 0x9:
                self._send_frame(0xA, data)
                continue
            if opcode == 0xA:
                continue
            fragments.append(data)
            if fin:
                return b"".join(fragments).decode("utf-8", errors="replace")

    def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._next_id += 1
        call_id = self._next_id
        body = json.dumps({"id": call_id, "method": method, "params": params or {}}).encode("utf-8")
        self._send_frame(0x1, body)
        while True:
            msg = json.loads(self._recv_message())
            if msg.get("id") == call_id:
                if "error" in msg:
                    raise RuntimeError(f"CDP error for {method}: {msg['error']}")
                return msg.get("result") or {}
            if "method" in msg:
                self.events.append(msg)

    def eval_js(self, expression: str, *, await_promise: bool = True) -> Any:
        res = self.call(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": await_promise,
            },
        )
        if "exceptionDetails" in res:
            details = res["exceptionDetails"]
            raise RuntimeError(f"JS exception: {details.get('text')}: {details.get('exception')}")
        return (res.get("result") or {}).get("value")

    def screenshot_png(self, out_path: Path) -> int:
        res = self.call("Page.captureScreenshot", {"format": "png"})
        raw = base64.b64decode(res["data"])
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(raw)
        return len(raw)

    def close(self) -> None:
        try:
            self._send_frame(0x8, b"")
        except OSError:
            pass
        try:
            self._sock.close()
        except OSError:
            pass


def _wait_until(fn, description: str, timeout: float = 25.0, interval: float = 0.15):
    deadline = time.monotonic() + timeout
    last_val = None
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        try:
            val = fn()
            last_val = val
            if val:
                return val
        except AssertionError:
            raise
        except Exception as exc:
            last_err = exc
        time.sleep(interval)
    extra = f" last_val={last_val!r}" + (f" last_err={last_err!r}" if last_err else "")
    raise AssertionError(f"Timed out waiting for {description} after {timeout:.1f}s.{extra}")


def _terminate_proc(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=8)
    except Exception:
        try:
            proc.kill()
            proc.wait(timeout=5)
        except Exception:
            pass


class TestBridgeBrowserE2E(unittest.TestCase):
    def test_br04_headless_chrome_ios_discovery_run_and_journal(self) -> None:
        chrome_path = _find_chrome_path()
        if chrome_path is None:
            self.skipTest("Google Chrome binary not installed on this host.")
        research_root = _find_staged_research()
        if research_root is None:
            self.skipTest("Staged pinned puma checkout absent; cannot start full Canvas server.")

        shot_env = os.environ.get("PUMA_BRIDGE_SCREENSHOT_DIR", "").strip()
        shot_tmp: tempfile.TemporaryDirectory[str] | None = None
        if shot_env:
            shot_dir = Path(shot_env)
            shot_dir.mkdir(parents=True, exist_ok=True)
        else:
            shot_tmp = tempfile.TemporaryDirectory(prefix="puma-br04-shots-")
            shot_dir = Path(shot_tmp.name)
            self.addCleanup(shot_tmp.cleanup)

        tmp_root = tempfile.TemporaryDirectory(prefix="puma-br04-e2e-")
        server_proc: subprocess.Popen | None = None
        chrome_proc: subprocess.Popen | None = None
        cdp: _MinimalCDPClient | None = None
        server_log_path = Path(tmp_root.name) / "server.log"
        chrome_log_path = Path(tmp_root.name) / "chrome.log"
        try:
            tmp_dir = Path(tmp_root.name)
            data_dir = tmp_dir / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            chrome_profile = tmp_dir / "chrome-profile"
            chrome_profile.mkdir(parents=True, exist_ok=True)
            event_log = tmp_dir / "events.jsonl"
            wrapper_py = tmp_dir / "controlled_server_wrapper.py"
            wrapper_py.write_text(_WRAPPER_SOURCE, encoding="utf-8")

            env = {
                **os.environ,
                "PUMA_MAP_OFFLINE": "1",
                "PUMA_RUN_PHYSICAL_ACCEPTANCE": "0",
                "PUMA_RESEARCH_ROOT": str(research_root),
                "PUMA_E2E_REPO_ROOT": str(REPO_ROOT),
                "PUMA_E2E_EVENT_LOG": str(event_log),
                "PUMA_E2E_SYNTH_UDID": SYNTH_UDID,
                "PUMA_E2E_SYNTH_COREDEVICE": SYNTH_COREDEVICE_UUID,
                "PYTHONUNBUFFERED": "1",
            }
            with server_log_path.open("wb") as srv_fh:
                server_proc = subprocess.Popen(
                    [
                        sys.executable,
                        "-X",
                        "utf8",
                        str(wrapper_py),
                        "--port",
                        "0",
                        "--data-dir",
                        str(data_dir),
                        "--no-browser",
                    ],
                    cwd=str(REPO_ROOT),
                    env=env,
                    stdout=srv_fh,
                    stderr=subprocess.STDOUT,
                )

            def _read_server_url() -> str:
                if server_proc.poll() is not None:
                    log_txt = server_log_path.read_text(encoding="utf-8", errors="replace")
                    self.fail(f"Server exited early (rc={server_proc.returncode}):\n{log_txt}")
                if not server_log_path.is_file():
                    return ""
                txt = server_log_path.read_text(encoding="utf-8", errors="replace")
                m = re.search(r"http://127\.0\.0\.1:(\d+)/", txt)
                return m.group(0) if m else ""

            base_url = _wait_until(_read_server_url, "server loopback URL", timeout=30.0)
            _, bootstrap = _http_json(base_url + "api/bootstrap")
            token = bootstrap["token"]
            self.assertEqual(bootstrap.get("host_platform"), "darwin")
            auth_headers = {"X-PUMA-Token": token}

            # 1. Seed offline manually registered iPhone alias DFU Phone 6 (last_seen == "").
            _, reg_resp = _http_json(
                base_url + "api/devices",
                method="POST",
                payload={
                    "alias": "DFU Phone 6",
                    "platform": "ios",
                    "form_factor": "physical",
                    "serial": SYNTH_UDID,
                },
                headers=auth_headers,
            )
            device_id = (reg_resp.get("device") or {}).get("id") or reg_resp.get("device_id") or reg_resp.get("id")
            self.assertTrue(device_id, f"Device registration returned no id: {reg_resp!r}")

            _, devices_before = _http_json(base_url + "api/devices")
            seeded = next(d for d in devices_before if d["id"] == device_id)
            self.assertEqual(seeded.get("origin_provenance"), "manual_registration")
            self.assertEqual(seeded.get("last_seen", ""), "")

            # Save scenario containing Safari visit_url_new_tab + Apple Maps search_place + get_directions.
            scenario_payload = {
                "id": "scn-bridge-br04",
                "name": "BRIDGE Safari and Apple Maps E2E",
                "defaults": {
                    "timeout_s": 120,
                    "max_attempts": 1,
                    "on_failure": "stop",
                    "capture_screenshot": False,
                    "record_gtl": True,
                    "require_app_version": False,
                    "writes_authorized": False,
                },
                "nodes": [
                    {
                        "id": "n1",
                        "kind": "action",
                        "app_id": "ios_safari",
                        "action_id": "visit_url_new_tab",
                        "label": "Visit example.com",
                        "device_id": device_id,
                        "inputs": {"url_string": "https://example.com"},
                        "assertions": {"check": "manual", "target": "", "expected": ""},
                        "policies": {"require_app_version": False},
                        "x": 140,
                        "y": 140,
                    },
                    {
                        "id": "n2",
                        "kind": "action",
                        "app_id": "ios_apple_maps",
                        "action_id": "search_place",
                        "label": "S1 Search place Enderby",
                        "device_id": device_id,
                        "inputs": {"search_string": "Enderby"},
                        "assertions": {"check": "manual", "target": "", "expected": ""},
                        "policies": {"require_app_version": False},
                        "x": 420,
                        "y": 140,
                    },
                    {
                        "id": "n3",
                        "kind": "action",
                        "app_id": "ios_apple_maps",
                        "action_id": "get_directions",
                        "label": "S2 Get directions Warwick",
                        "device_id": device_id,
                        "inputs": {"search_string": "Warwick", "transport_type": "CAR"},
                        "assertions": {"check": "manual", "target": "", "expected": ""},
                        "policies": {"require_app_version": False},
                        "x": 700,
                        "y": 140,
                    },
                ],
                "edges": [
                    {"from": "n1", "to": "n2", "condition": "on_pass"},
                    {"from": "n2", "to": "n3", "condition": "on_pass"},
                ],
            }
            _, saved_scn = _http_json(
                base_url + "api/scenarios",
                method="POST",
                payload=scenario_payload,
                headers=auth_headers,
            )
            saved_id = saved_scn["id"]
            self.assertEqual(saved_id, "scn-bridge-br04")

            # Launch real headless Chrome with ephemeral CDP port.
            chrome_args = [
                str(chrome_path),
                "--headless=new",
                "--disable-gpu",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-background-networking",
                "--disable-component-update",
                "--disable-extensions",
                "--disable-sync",
                "--remote-debugging-port=0",
                "--remote-debugging-address=127.0.0.1",
                "--no-proxy-server",
                "--host-resolver-rules=EXCLUDE 127.0.0.1, EXCLUDE localhost, MAP * ~NOTFOUND",
                "--window-size=1366,768",
                f"--user-data-dir={chrome_profile}",
                "about:blank",
            ]
            creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            with chrome_log_path.open("wb") as chr_fh:
                chrome_proc = subprocess.Popen(
                    chrome_args,
                    stdout=chr_fh,
                    stderr=subprocess.STDOUT,
                    creationflags=creationflags,
                )

            active_port_file = chrome_profile / "DevToolsActivePort"

            def _read_cdp_port() -> int:
                if chrome_proc.poll() is not None:
                    raise RuntimeError(f"Chrome exited early (rc={chrome_proc.returncode}).")
                if not active_port_file.is_file():
                    return 0
                lines = active_port_file.read_text(encoding="ascii", errors="replace").splitlines()
                return int(lines[0].strip()) if lines and lines[0].strip().isdigit() else 0

            cdp_port = _wait_until(_read_cdp_port, "Chrome DevToolsActivePort", timeout=20.0)

            def _find_page_ws() -> str:
                _, targets = _http_json(f"http://127.0.0.1:{cdp_port}/json/list", timeout=5.0)
                if isinstance(targets, list):
                    for t in targets:
                        if t.get("type") == "page" and t.get("webSocketDebuggerUrl"):
                            return str(t["webSocketDebuggerUrl"])
                return ""

            ws_url = _wait_until(_find_page_ws, "Chrome page target", timeout=15.0)
            cdp = _MinimalCDPClient(ws_url, timeout=25.0)
            cdp.call("Page.enable")
            cdp.call("Runtime.enable")
            cdp.call("Network.enable")
            cdp.call(
                "Emulation.setDeviceMetricsOverride",
                {"width": 1366, "height": 768, "deviceScaleFactor": 1, "mobile": False},
            )
            nav = cdp.call("Page.navigate", {"url": base_url})
            self.assertFalse(nav.get("errorText"), f"Navigation failed: {nav}")

            _wait_until(
                lambda: cdp.eval_js(
                    "Boolean(document.querySelector('#load-btn') && !document.querySelector('#load-btn').disabled)"
                ),
                "Canvas UI boot",
                timeout=25.0,
            )

            # 2. Open Phones popover and verify Offline + Never connected (never 'Last seen just now').
            cdp.eval_js("document.querySelector('#device-pill').click(); true;")
            before_text = _wait_until(
                lambda: (lambda t: t if "DFU Phone 6" in t and "Never connected" in t else "")(
                    cdp.eval_js("document.querySelector('#device-popover')?.innerText || ''") or ""
                ),
                "Phones popover offline DFU Phone 6",
                timeout=15.0,
            )
            self.assertIn("Offline", before_text)
            self.assertIn("Never connected", before_text)
            self.assertNotIn("Last seen just now", before_text)
            shot_1 = shot_dir / "bridge_phones_before_discover_1366x768.png"
            size_1 = cdp.screenshot_png(shot_1)
            self.assertGreater(size_1, 0)

            # 3. Click Find connected phones and verify DFU Phone 6 updates in place to Connected · USB.
            cdp.eval_js("document.querySelector('#discover-btn').click(); true;")
            after_text = _wait_until(
                lambda: (lambda t: t if "DFU Phone 6" in t and "Connected" in t and "USB" in t else "")(
                    cdp.eval_js("document.querySelector('#device-popover')?.innerText || ''") or ""
                ),
                "Phones popover connected DFU Phone 6",
                timeout=20.0,
            )
            self.assertIn("Connected · USB", after_text)
            self.assertNotIn("Never connected", after_text)
            shot_2 = shot_dir / "bridge_phones_connected_1366x768.png"
            size_2 = cdp.screenshot_png(shot_2)
            self.assertGreater(size_2, 0)

            # Close Phones popover and open saved scenario on Build.
            cdp.eval_js("document.querySelector('#device-popover-close').click(); true;")
            cdp.eval_js("document.querySelector('#load-btn').click(); true;")
            _wait_until(
                lambda: cdp.eval_js(
                    f"Boolean(document.querySelector('[data-load-scenario=\"{saved_id}\"]'))"
                ),
                "Saved scenario entry in Open menu",
                timeout=15.0,
            )
            cdp.eval_js(f"document.querySelector('[data-load-scenario=\"{saved_id}\"]').click(); true;")
            _wait_until(
                lambda: cdp.eval_js(
                    "document.querySelectorAll('#node-layer .ic-node').length === 3"
                ),
                "3 loaded iOS scenario nodes on board",
                timeout=15.0,
            )

            # Check Run controls overflow at 1366x768 and 1280x720.
            def _check_run_controls_clipping() -> dict[str, Any]:
                return cdp.eval_js(
                    """(() => {
                        const header = document.querySelector('.ic-workbench-header');
                        const runBtn = document.querySelector('#run-btn');
                        const modeBtn = document.querySelector('#run-mode-btn');
                        const topBar = document.querySelector('#scenario-top-controls');
                        const hr = header.getBoundingClientRect();
                        const rr = runBtn.getBoundingClientRect();
                        const mr = modeBtn.getBoundingClientRect();
                        const tr = topBar.getBoundingClientRect();
                        return {
                            viewport_w: window.innerWidth,
                            viewport_h: window.innerHeight,
                            doc_scroll_w: document.documentElement.scrollWidth,
                            header_overflow: header.scrollWidth > header.clientWidth + 2,
                            top_overflow: topBar.scrollWidth > topBar.clientWidth + 2,
                            run_right: Math.round(rr.right),
                            mode_right: Math.round(mr.right),
                            header_right: Math.round(hr.right),
                            top_right: Math.round(tr.right),
                            run_clipped: rr.right > window.innerWidth + 1 || mr.right > window.innerWidth + 1 || rr.width < 20,
                        };
                    })()"""
                )

            layout_1366 = _check_run_controls_clipping()
            self.assertFalse(layout_1366["run_clipped"], f"Run controls clipped at 1366x768: {layout_1366}")
            self.assertFalse(layout_1366["top_overflow"], f"Top controls overflow at 1366x768: {layout_1366}")

            # 4. Click Run and verify Quick Run modal opens cleanly at 1366x768 and 1280x720.
            cdp.eval_js("document.querySelector('#run-btn').click(); true;")
            def _read_aux_modal() -> dict[str, Any]:
                return cdp.eval_js(
                    """(() => {
                        const dlg = document.querySelector('#aux-dialog');
                        return {
                            open: Boolean(dlg && dlg.open),
                            title: document.querySelector('#aux-dialog-title')?.innerText || '',
                            text: document.querySelector('#aux-dialog-body')?.innerText || '',
                            toast: document.querySelector('#toast')?.innerText || '',
                            run_text: document.querySelector('#run-btn')?.innerText || '',
                        };
                    })()"""
                )

            try:
                modal_text_1366 = _wait_until(
                    lambda: (
                        lambda state_obj: state_obj["text"]
                        if state_obj["open"] and "Confirm phone run" in state_obj["title"]
                        else ""
                    )(_read_aux_modal()),
                    "Quick Run modal open",
                    timeout=20.0,
                )
            except AssertionError as exc:
                snap = _read_aux_modal()
                raise AssertionError(f"{exc} modal_state={snap!r}") from exc
            self.assertNotIn("iOS requires a macOS host", modal_text_1366)
            self.assertNotIn("require a macOS host", modal_text_1366)
            self.assertIn("DFU Phone 6", modal_text_1366)
            self.assertIn("Appium", modal_text_1366)
            # Scroll dialog to top so banner, WDA note, DFU Phone 6, and pledge controls are visible.
            cdp.eval_js(
                "(() => { const d = document.querySelector('#aux-dialog'); if (d) d.scrollTop = 0; "
                "const b = document.querySelector('#aux-dialog-body'); if (b) b.scrollTop = 0; return true; })()"
            )
            time.sleep(0.15)
            shot_3 = shot_dir / "bridge_quick_run_modal_1366x768.png"
            size_3 = cdp.screenshot_png(shot_3)
            self.assertGreater(size_3, 0)

            # Check Quick Run modal & Run controls at 1280x720 (scrolled to Start run action bar).
            cdp.call(
                "Emulation.setDeviceMetricsOverride",
                {"width": 1280, "height": 720, "deviceScaleFactor": 1, "mobile": False},
            )
            cdp.eval_js(
                "(() => { document.querySelector('#qr-run-btn')?.scrollIntoView({block:'end'}); return true; })()"
            )
            time.sleep(0.25)
            layout_1280 = _check_run_controls_clipping()
            self.assertFalse(layout_1280["run_clipped"], f"Run controls clipped at 1280x720: {layout_1280}")
            modal_layout_1280 = cdp.eval_js(
                """(() => {
                    const dlg = document.querySelector('#aux-dialog');
                    const runBtn = document.querySelector('#qr-run-btn');
                    const dr = dlg.getBoundingClientRect();
                    const br = runBtn.getBoundingClientRect();
                    return {
                        dlg_right: Math.round(dr.right),
                        dlg_bottom: Math.round(dr.bottom),
                        btn_right: Math.round(br.right),
                        btn_bottom: Math.round(br.bottom),
                        btn_visible: br.width > 20 && br.height > 20 && br.right <= window.innerWidth + 1 && br.bottom <= window.innerHeight + 1,
                    };
                })()"""
            )
            self.assertTrue(modal_layout_1280["btn_visible"], f"Quick Run button clipped at 1280x720: {modal_layout_1280}")
            shot_4 = shot_dir / "bridge_quick_run_modal_1280x720.png"
            size_4 = cdp.screenshot_png(shot_4)
            self.assertGreater(size_4, 0)

            # Restore 1366x768, tick pledge checkbox if present, inspect UDID/pledge copy, and click Start run.
            cdp.call(
                "Emulation.setDeviceMetricsOverride",
                {"width": 1366, "height": 768, "deviceScaleFactor": 1, "mobile": False},
            )
            pledge_info = cdp.eval_js(
                """(() => {
                    const box = document.querySelector('#qr-pledge-all-check');
                    const driftOnce = document.querySelector('#qr-drift-once');
                    const html = document.querySelector('#aux-dialog-body')?.innerHTML || '';
                    if (box && !box.checked) box.click();
                    if (driftOnce && !driftOnce.checked) driftOnce.click();
                    return {
                        had_checkbox: Boolean(box),
                        checked: Boolean(box && box.checked),
                        had_drift_once: Boolean(driftOnce),
                        drift_checked: Boolean(driftOnce && driftOnce.checked),
                        html_has_ios_or_confirmed: /iOS UDID|Confirm below|Confirmed/.test(html),
                    };
                })()"""
            )
            self.assertTrue(pledge_info["html_has_ios_or_confirmed"], f"Unexpected pledge state: {pledge_info}")
            self.assertTrue(pledge_info["had_drift_once"] and pledge_info["drift_checked"], f"Expected RC4 Run once radio (#qr-drift-once) for 26.6.1 vs 26.2: {pledge_info}")
            cdp.eval_js("document.querySelector('#qr-run-btn').click(); true;")

            # Wait for controlled double to dispatch all 3 steps and finish scenario run.
            def _read_events() -> list[dict[str, Any]]:
                if not event_log.is_file():
                    return []
                out = []
                for line in event_log.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        out.append(json.loads(line))
                return out

            dispatches = _wait_until(
                lambda: (
                    lambda evs: evs if len([e for e in evs if e["kind"] == "runner_dispatched"]) >= 3 else []
                )(_read_events()),
                "3 controlled runner dispatches",
                timeout=35.0,
            )
            runner_events = [e for e in dispatches if e["kind"] == "runner_dispatched"]
            adb_subprocess_events = [e for e in dispatches if e["kind"] == "adb_call_blocked"]
            adb_probe_events = [e for e in dispatches if e["kind"] == "adb_discovery_probe_blocked"]
            adb_import_probe_events = [e for e in dispatches if e["kind"] == "adb_pywrapper_import_probe_blocked"]
            self.assertEqual(len(adb_subprocess_events), 0, f"Unexpected ADB subprocess invocations: {adb_subprocess_events}")
            for ev in runner_events:
                self.assertTrue(ev["has_allow_ios_execution"], f"Missing --allow-ios-execution: {ev}")
                self.assertIn("--allow-ios-execution", ev["argv"])

            # Wait until scenario run leaves active state.
            _wait_until(
                lambda: _http_json(base_url + "api/journal?limit=50")[1],
                "journal endpoint response",
                timeout=15.0,
            )
            journal_data = _wait_until(
                lambda: (
                    lambda jd: jd
                    if isinstance(jd, dict)
                    and len(jd.get("entries") or []) >= 3
                    and any("visit_url_new_tab" in json.dumps(e) for e in jd["entries"])
                    and any("Enderby" in json.dumps(e) for e in jd["entries"])
                    and any("Warwick" in json.dumps(e) for e in jd["entries"])
                    else None
                )(_http_json(base_url + "api/journal?limit=50")[1]),
                "3 persisted iOS Journal entries",
                timeout=25.0,
            )

            # Verify persisted metadata has iOS platform and blank android_release.
            target_entries = []
            for entry in journal_data["entries"]:
                blob = json.dumps(entry)
                if any(tok in blob for tok in ("visit_url_new_tab", "Enderby", "Warwick")):
                    target_entries.append(entry)
                    self.assertEqual(str(entry.get("android_release") or ""), "", f"android_release must be blank: {entry}")
                    plat = str(entry.get("platform") or (entry.get("device_platform") or "")).lower()
                    if plat:
                        self.assertEqual(plat, "ios", f"Unexpected platform metadata: {entry}")
            self.assertGreaterEqual(len(target_entries), 3)

            # 5. Navigate to Journal via Suite Switcher and verify rendered entries.
            cdp.eval_js("document.querySelector('#suite-switcher-btn').click(); true;")
            _wait_until(
                lambda: cdp.eval_js(
                    "Boolean(document.querySelector('#suite-switcher-pop [data-suite-mode=\"journal\"]'))"
                ),
                "Suite switcher Journal item",
                timeout=10.0,
            )
            cdp.eval_js("document.querySelector('#suite-switcher-pop [data-suite-mode=\"journal\"]').click(); true;")
            journal_text = _wait_until(
                lambda: (
                    lambda txt: txt
                    if all(tok in txt for tok in ("Enderby", "Warwick"))
                    and ("visit_url_new_tab" in txt or "Visit example.com" in txt or "Safari" in txt)
                    else ""
                )(cdp.eval_js("document.querySelector('#journal-workspace')?.innerText || ''") or ""),
                "Rendered Journal entries for Safari and Apple Maps",
                timeout=20.0,
            )
            self.assertIn("Enderby", journal_text)
            self.assertIn("Warwick", journal_text)
            shot_5 = shot_dir / "bridge_journal_ios_1366x768.png"
            size_5 = cdp.screenshot_png(shot_5)
            self.assertGreater(size_5, 0)

            # 6. Check console errors / uncaught page exceptions (ignoring benign favicon 404 if any).
            console_errors: list[str] = []
            page_exceptions: list[str] = []
            ignored_favicon: list[str] = []
            for ev in cdp.events:
                method = ev.get("method")
                params = ev.get("params") or {}
                if method == "Runtime.exceptionThrown":
                    details = params.get("exceptionDetails") or {}
                    page_exceptions.append(str(details.get("text") or details))
                elif method == "Runtime.consoleAPICalled" and params.get("type") == "error":
                    msg = " ".join(
                        str(arg.get("value") or arg.get("description") or "")
                        for arg in (params.get("args") or [])
                    )
                    if "favicon" in msg.lower() and "404" in msg:
                        ignored_favicon.append(msg)
                    else:
                        console_errors.append(msg)
            self.assertEqual(page_exceptions, [], f"Uncaught page exceptions: {page_exceptions}")
            self.assertEqual(console_errors, [], f"Console errors: {console_errors}")

            shots_meta = []
            for p in (shot_1, shot_2, shot_3, shot_4, shot_5):
                raw = p.read_bytes()
                shots_meta.append({
                    "filename": p.name,
                    "bytes": len(raw),
                    "sha256": hashlib.sha256(raw).hexdigest(),
                })

            receipt = {
                "test_id": "BR-04",
                "mode": "controlled_macos_ios_test_doubles",
                "hardware_tested": False,
                "synthetic_device_alias": "DFU Phone 6",
                "synthetic_udid": SYNTH_UDID,
                "synthetic_coredevice_uuid": SYNTH_COREDEVICE_UUID,
                "ios_discovery_calls": len([e for e in dispatches if e["kind"] == "ios_discovery_called"]),
                "runner_dispatch_count": len(runner_events),
                "all_dispatches_had_allow_ios_execution": all(e["has_allow_ios_execution"] for e in runner_events),
                "dispatched_actions": [a for e in runner_events for a in (e.get("actions") or [])],
                "adb_subprocess_invocations": len(adb_subprocess_events),
                "adb_discovery_probes_blocked": len(adb_probe_events),
                "adb_pywrapper_import_probes_blocked": len(adb_import_probe_events),
                "pledge_info": pledge_info,
                "layout_1366x768": layout_1366,
                "layout_1280x720": layout_1280,
                "quick_run_modal_1280x720": modal_layout_1280,
                "journal_entries_verified": len(target_entries),
                "journal_android_release_blank": True,
                "console_errors": console_errors,
                "ignored_favicon_404": ignored_favicon,
                "page_exceptions": page_exceptions,
                "screenshots": shots_meta,
            }
            (shot_dir / "bridge_e2e_evidence.json").write_text(
                json.dumps(receipt, indent=2),
                encoding="utf-8",
            )
        finally:
            if cdp is not None:
                cdp.close()
            _terminate_proc(chrome_proc)
            _terminate_proc(server_proc)
            # Small grace period for Windows file locks on Chrome profile.
            time.sleep(0.3)
            tmp_root.cleanup()


if __name__ == "__main__":
    unittest.main()
