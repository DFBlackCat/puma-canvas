"""Headless Chrome CDP end-to-end test for Operation DRIFT (DR-08).

Exercises the real rendered PUMA Canvas UI in headless Chrome against a live
``server.py`` loopback process with clearly-labelled CONTROLLED_TEST_DOUBLE
macOS/iOS doubles (never physical hardware, never ADB, never real UDIDs).

Environment variables:
- ``PUMA_RESEARCH_ROOT``: directory containing ``docs/puma_app_capabilities.json``
  and pinned ``puma/`` (defaults to ``REPO_ROOT.parent``; test skips cleanly
  if absent).
- ``PUMA_DRIFT_SCREENSHOT_DIR``: optional directory where screenshots and
  ``drift_e2e_evidence.json`` are written (defaults to a temporary directory).
"""

from __future__ import annotations

import ast
import base64
import contextlib
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

REPO_ROOT = Path(__file__).resolve().parents[1]
SYNTH_ALIAS = "DFU Phone 6"
SYNTH_UDID = "00008110-0000000000000006"
SYNTH_COREDEVICE_UUID = "00000000-0000-4000-8000-000000000006"
PINNED_COMMIT = "2692ddc896c624d12ea8f8c877948992375cb877"
DEFAULT_CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")

_WRAPPER_SOURCE = r'''"""CONTROLLED_TEST_DOUBLE launcher wrapper for DR-08 headless Chrome E2E."""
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
import traceback

EVENT_LOCK = threading.Lock()
EVENT_LOG = Path(os.environ["PUMA_E2E_EVENT_LOG"])
SYNTH_ALIAS = os.environ["PUMA_E2E_SYNTH_ALIAS"]
SYNTH_UDID = os.environ["PUMA_E2E_SYNTH_UDID"]
SYNTH_COREDEVICE_UUID = os.environ["PUMA_E2E_SYNTH_COREDEVICE"]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _record(kind: str, payload: dict) -> None:
    entry = {"kind": kind, "utc": _utc_now(), "mode": "CONTROLLED_TEST_DOUBLE", **payload}
    with EVENT_LOCK:
        with EVENT_LOG.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


print(
    "CONTROLLED_TEST_DOUBLE: macOS/iOS DRIFT E2E test doubles active (not physical hardware).",
    file=sys.stderr,
    flush=True,
)

# Import modules before switching sys.platform so Windows urllib does not load _scproxy.
repo_root = os.environ["PUMA_E2E_REPO_ROOT"]
if repo_root not in sys.path:
    sys.path.insert(0, repo_root)

import action_catalog
import server
import workbench as wb
from puma_canvas import ios_discovery
from puma_canvas.engine import executor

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


def _blocked_adb(*args, **kwargs):
    _record("adb_discovery_probe_blocked", {"args": [str(a) for a in args]})
    raise FileNotFoundError("adb not installed on macOS host")


wb._adb = _blocked_adb  # type: ignore[assignment]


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


def _fake_discover_ios_devices(*, timeout_s: float = 10.0, run_cmd=None, platform_override=None) -> dict:
    _record("ios_discovery_called", {"timeout_s": timeout_s})
    return {
        "status": "ok",
        "devices": [
            {
                "udid": SYNTH_UDID,
                "coredevice_id": SYNTH_COREDEVICE_UUID,
                "name": SYNTH_ALIAS,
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
                "packages": [],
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

_orig_global_popen = subprocess.Popen
_orig_global_run = subprocess.run


class _CompletedDoubleProc:
    def __init__(self, rc: int = 0) -> None:
        self.returncode = rc
        self.pid = 990002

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
    run_id = f"WB-drift-{config.get('attempt_id') or first_action[:12]}"
    run_dir = output_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    obs_utc = _utc_now()
    vd_mode = str(config.get("version_decision_mode") or "")
    rem_exc_id = str(config.get("remembered_exception_id") or "")
    parent_srun_id = str(
        config.get("parent_scenario_run_id")
        or (config.get("provenance") or {}).get("parent_scenario_run_id")
        or ""
    )
    is_os_derived = bool(config.get("is_os_derived", True))
    obs_src = str(config.get("observation_source") or "ios_os_derived_bundled_app")
    obs_label = str(
        config.get("observation_label")
        or "iOS 26.6.1 reported for Safari (OS-derived; Safari is bundled with iOS)"
    )
    vd_payload = {
        "version_decision_mode": vd_mode,
        "observation_label": obs_label,
        "is_os_derived": is_os_derived,
        "remembered_exception_id": rem_exc_id,
        "parent_scenario_run_id": parent_srun_id,
    }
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
            "observed_app_version": "26.6.1",
            "observed_app_version_source": obs_src,
            "observed_at_utc": obs_utc,
            "app_version": "26.6.1",
            "supported_version": str(config.get("version") or "26.2"),
            "commit": str(config.get("commit") or ""),
            "parameters": args,
            "duration_ms": 180,
            "execution_stage": "activity_returned",
            "outcome_status": "activity_returned",
            "retry_eligible": False,
            "reconciliation_reason": "",
            "version_decision": vd_payload,
            "version_decision_mode": vd_mode,
            "observation_label": obs_label,
            "is_os_derived": is_os_derived,
            "remembered_exception_id": rem_exc_id,
            "parent_scenario_run_id": parent_srun_id,
            "diagnostics": {
                "execution_stage": "activity_returned",
                "outcome_status": "activity_returned",
                "platform": "ios",
                "device_os_version": "26.6.1",
                "device_os_version_source": "ios_session_capabilities",
                "observed_app_version": "26.6.1",
                "observed_app_version_source": obs_src,
                "observed_at_utc": obs_utc,
                "android_release": "",
                "control_mode": "CONTROLLED_TEST_DOUBLE",
                "version_decision_mode": vd_mode,
                "observation_label": obs_label,
                "is_os_derived": is_os_derived,
                "remembered_exception_id": rem_exc_id,
                "parent_scenario_run_id": parent_srun_id,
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
            "observed_app_version": "26.6.1",
            "observed_app_version_source": obs_src,
            "observed_at_utc": obs_utc,
            "supported_version": str(config.get("version") or "26.2"),
            "android_release": "",
            "version_mode": vd_mode or "exploratory_once",
            "version_decision": vd_payload,
            "version_decision_mode": vd_mode,
            "observation_label": obs_label,
            "is_os_derived": is_os_derived,
            "remembered_exception_id": rem_exc_id,
            "parent_scenario_run_id": parent_srun_id,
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
        raise FileNotFoundError("adb blocked in CONTROLLED_TEST_DOUBLE DRIFT E2E test")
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
                "node_id": (config.get("provenance") or {}).get("node_id"),
                "actions": [s.get("action") for s in (config.get("steps") or [])],
                "require_app_version": (config.get("policies") or {}).get("require_app_version"),
                "exploratory_installation": config.get("exploratory_installation"),
                "version_decision_mode": config.get("version_decision_mode"),
                "remembered_exception_id": config.get("remembered_exception_id"),
                "parent_scenario_run_id": (
                    config.get("parent_scenario_run_id")
                    or (config.get("provenance") or {}).get("parent_scenario_run_id")
                    or ""
                ),
                "results_file": res_path.name,
            },
        )
        stdout_fh = kwargs.get("stdout")
        if stdout_fh is not None and hasattr(stdout_fh, "write"):
            try:
                stdout_fh.write(b"CONTROLLED_TEST_DOUBLE: synthetic iOS DRIFT run completed.\n")
                stdout_fh.flush()
            except Exception:
                pass
        return _CompletedDoubleProc(0)
    return _orig_global_popen(cmd, *args, **kwargs)


def _fake_run(cmd, *args, **kwargs):
    if _is_adb_cmd(cmd):
        cmd_str = " ".join(str(x) for x in cmd) if isinstance(cmd, (list, tuple)) else str(cmd)
        stack_txt = "".join(traceback.format_stack(limit=10))
        if cmd_str.strip() == "adb --version" and "adb_pywrapper" in stack_txt:
            _record("adb_pywrapper_import_probe_blocked", {"cmd": [cmd_str]})
            raise FileNotFoundError("adb not installed on macOS host")
        _record("adb_call_blocked", {"cmd": [cmd_str]})
        raise FileNotFoundError("adb blocked in CONTROLLED_TEST_DOUBLE DRIFT E2E test")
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


def _http_bytes(
    url: str,
    method: str = "POST",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 20.0,
) -> tuple[int, str, bytes]:
    hdrs = dict(headers or {})
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = Request(url, data=data, headers=hdrs, method=method)
    try:
        with urlopen(req, timeout=timeout) as resp:
            return resp.status, str(resp.headers.get("Content-Type") or ""), resp.read()
    except HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {err.code} for {method} {url}: {raw}") from err


class _MinimalCDPClient:
    """Minimal RFC 6455 WebSocket CDP client using Python stdlib only."""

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


def _seed_prior_failed_run(db_path: Path, *, scenario_id: str, scenario_name: str, device_id: str, epoch_id: str) -> str:
    """Seed one historical failed VersionMismatchError run plus 2 skipped node_failed rows."""
    prior_run_id = "srun-dr03-prior"
    ts_start = "2026-12-31T10:00:00.000+00:00"
    ts_end = "2026-12-31T10:00:13.000+00:00"
    err_msg = (
        "Observed iOS app version '26.6.1' does not match pinned version '26.2' "
        "(require_app_version=True)."
    )
    fitness = {
        "attempt_history": [
            {
                "node_id": "n1",
                "device_id": device_id,
                "iteration": 1,
                "sequence": 1,
                "state": "failed",
                "outcome_status": "pre_activity_not_started",
                "exception_type": "VersionMismatchError",
                "error": err_msg,
            }
        ],
        "node_diagnostics": {
            "n1": {
                "execution_stage": "pre_activity_not_started",
                "outcome_status": "pre_activity_not_started",
                "exception_type": "VersionMismatchError",
                "exception_message": err_msg,
                "platform": "ios",
                "device_os_version": "26.6.1",
                "observed_app_version": "26.6.1",
                "supported_version": "26.2",
            }
        },
        "node_repetition_outcomes": {},
    }
    conn = sqlite3.connect(db_path, timeout=15)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute(
            """INSERT INTO scenario_runs
               (id, scenario_id, scenario_revision, state, started_at, ended_at, summary, validation_json, fitness_json)
               VALUES (?, ?, 1, 'failed', ?, ?, ?, '{}', ?)""",
            (
                prior_run_id,
                scenario_id,
                ts_start,
                ts_end,
                "Version mismatch halted step n1 before activity started.",
                json.dumps(fitness),
            ),
        )
        conn.executemany(
            """INSERT INTO scenario_node_runs
               (scenario_run_id, node_id, device_id, attempt, state, started_at, ended_at, outcome, error, run_id)
               VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?, ?)""",
            [
                (prior_run_id, "n1", device_id, "failed", ts_start, ts_end, "VersionMismatchError", err_msg, "WB-dr03-prior-n1"),
                (prior_run_id, "n2", device_id, "skipped", ts_end, ts_end, "node_failed", "", ""),
                (prior_run_id, "n3", device_id, "skipped", ts_end, ts_end, "node_failed", "", ""),
            ],
        )
        seq_row = conn.execute("SELECT COALESCE(MAX(seq), 0) AS m FROM journal_entries").fetchone()
        base_seq = int(seq_row["m"] if seq_row else 0)
        rows = [
            (
                "je-dr03-prior-n1",
                base_seq + 1,
                "n1",
                "Visit drift-1",
                "failed",
                2,
                json.dumps({
                    "url_string": "https://example.org/drift-1",
                    "platform": "ios",
                    "device_os_version": "26.6.1",
                    "device_os_version_source": "ios_session_capabilities",
                    "observed_app_version": "26.6.1",
                    "observed_app_version_source": "ios_os_derived_bundled_app",
                    "supported_version": "26.2",
                    "android_release": "",
                    "exception_type": "VersionMismatchError",
                    "error_message": err_msg,
                    "execution_stage": "pre_activity_not_started",
                    "outcome_status": "pre_activity_not_started",
                    "is_os_derived": True,
                    "observation_label": "iOS 26.6.1 reported for Safari (OS-derived; Safari is bundled with iOS)",
                }),
                "WB-dr03-prior-n1",
                "sk-dr03-prior-n1",
            ),
            (
                "je-dr03-prior-n2",
                base_seq + 2,
                "n2",
                "Visit drift-2",
                "skipped",
                None,
                json.dumps({
                    "url_string": "https://example.org/drift-2",
                    "platform": "ios",
                    "android_release": "",
                    "outcome_status": "node_failed",
                    "reconciliation_reason": "node_failed",
                }),
                "",
                "sk-dr03-prior-n2",
            ),
            (
                "je-dr03-prior-n3",
                base_seq + 3,
                "n3",
                "Visit drift-3",
                "skipped",
                None,
                json.dumps({
                    "url_string": "https://example.org/drift-3",
                    "platform": "ios",
                    "android_release": "",
                    "outcome_status": "node_failed",
                    "reconciliation_reason": "node_failed",
                }),
                "",
                "sk-dr03-prior-n3",
            ),
        ]
        for je_id, seq_n, nid, label, outcome, exit_code, params_json, run_id, sk in rows:
            conn.execute(
                """INSERT INTO journal_entries (
                     id, seq, entry_kind, device_id, device_label, device_epoch_id,
                     scenario_id, scenario_name, scenario_revision, scenario_run_id,
                     run_id, node_id, attempt_index, app_id, app_name, app_package,
                     app_version, action_id, action_label, intended_activity,
                     parameters_json, data_direction, started_at, finished_at,
                     duration_ms, run_outcome, exit_code, source_key, recorded_at,
                     root_entry_id, device_platform
                   ) VALUES (
                     ?, ?, 'automated_action', ?, ?, ?,
                     ?, ?, 1, ?,
                     ?, ?, 1, 'ios_safari', 'Safari', 'com.apple.mobilesafari',
                     '26.6.1', 'visit_url_new_tab', 'Visit URL in new tab', ?,
                     ?, 'local', ?, ?,
                     ?, ?, ?, ?, ?,
                     ?, 'ios'
                   )""",
                (
                    je_id,
                    seq_n,
                    device_id,
                    SYNTH_ALIAS,
                    epoch_id,
                    scenario_id,
                    scenario_name,
                    prior_run_id,
                    run_id,
                    nid,
                    label,
                    params_json,
                    ts_start,
                    ts_end,
                    13000 if nid == "n1" else 0,
                    outcome,
                    exit_code,
                    sk,
                    ts_end,
                    je_id,
                ),
            )
        conn.commit()
    finally:
        conn.close()
    return prior_run_id


def _snapshot_prior_rows(db_path: Path, prior_run_id: str) -> tuple[list[tuple], list[tuple]]:
    conn = sqlite3.connect(db_path, timeout=15)
    try:
        nr = conn.execute(
            """SELECT node_id, device_id, attempt, state, outcome, error, run_id
               FROM scenario_node_runs
               WHERE scenario_run_id = ?
               ORDER BY node_id""",
            (prior_run_id,),
        ).fetchall()
        je = conn.execute(
            """SELECT id, node_id, run_outcome, exit_code, parameters_json
               FROM journal_entries
               WHERE scenario_run_id = ?
               ORDER BY id""",
            (prior_run_id,),
        ).fetchall()
        return [tuple(r) for r in nr], [tuple(r) for r in je]
    finally:
        conn.close()


class TestDriftBrowserE2E(unittest.TestCase):
    def test_dr08_headless_chrome_version_mismatch_recovery_remember_and_exports(self) -> None:
        chrome_path = _find_chrome_path()
        if chrome_path is None:
            self.skipTest("Google Chrome binary not installed on this host.")
        research_root = _find_staged_research()
        if research_root is None:
            self.skipTest("Staged pinned puma checkout absent; cannot start full Canvas server.")

        shot_env = os.environ.get("PUMA_DRIFT_SCREENSHOT_DIR", "").strip()
        shot_tmp: tempfile.TemporaryDirectory[str] | None = None
        if shot_env:
            shot_dir = Path(shot_env)
            shot_dir.mkdir(parents=True, exist_ok=True)
        else:
            shot_tmp = tempfile.TemporaryDirectory(prefix="puma-dr08-shots-")
            shot_dir = Path(shot_tmp.name)
            self.addCleanup(shot_tmp.cleanup)

        tmp_root = tempfile.TemporaryDirectory(prefix="puma-dr08-e2e-")
        server_proc: subprocess.Popen | None = None
        chrome_proc: subprocess.Popen | None = None
        cdp: _MinimalCDPClient | None = None
        tmp_dir = Path(tmp_root.name)
        data_dir = tmp_dir / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        chrome_profile = tmp_dir / "chrome-profile"
        chrome_profile.mkdir(parents=True, exist_ok=True)
        event_log = tmp_dir / "events.jsonl"
        wrapper_py = tmp_dir / "controlled_drift_wrapper.py"
        wrapper_py.write_text(_WRAPPER_SOURCE, encoding="utf-8")
        server_log_path = tmp_dir / "server.log"
        chrome_log_path = tmp_dir / "chrome.log"

        def _start_server(log_name: str = "server.log") -> tuple[subprocess.Popen, str, dict[str, Any]]:
            env = {
                **os.environ,
                "PUMA_MAP_OFFLINE": "1",
                "PUMA_RUN_PHYSICAL_ACCEPTANCE": "0",
                "PUMA_RESEARCH_ROOT": str(research_root),
                "PUMA_E2E_REPO_ROOT": str(REPO_ROOT),
                "PUMA_E2E_EVENT_LOG": str(event_log),
                "PUMA_E2E_SYNTH_ALIAS": SYNTH_ALIAS,
                "PUMA_E2E_SYNTH_UDID": SYNTH_UDID,
                "PUMA_E2E_SYNTH_COREDEVICE": SYNTH_COREDEVICE_UUID,
                "PYTHONUNBUFFERED": "1",
            }
            cur_log = tmp_dir / log_name
            srv_fh = cur_log.open("wb")
            proc = subprocess.Popen(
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
            srv_fh.close()
            try:
                def _read_url() -> str:
                    if proc.poll() is not None:
                        log_txt = cur_log.read_text(encoding="utf-8", errors="replace")
                        self.fail(f"Server exited early (rc={proc.returncode}):\n{log_txt}")
                    if not cur_log.is_file():
                        return ""
                    txt = cur_log.read_text(encoding="utf-8", errors="replace")
                    matches = re.findall(r"http://127\.0\.0\.1:(\d+)/", txt)
                    return f"http://127.0.0.1:{matches[-1]}/" if matches else ""

                url = _wait_until(_read_url, "server loopback URL", timeout=30.0)
                _, boot = _http_json(url + "api/bootstrap")
                return proc, url, boot
            except Exception:
                _terminate_proc(proc)
                raise

        def _read_events() -> list[dict[str, Any]]:
            if not event_log.is_file():
                return []
            return [json.loads(line) for line in event_log.read_text(encoding="utf-8").splitlines() if line.strip()]

        def _read_aux_modal() -> dict[str, Any]:
            return cdp.eval_js(
                """(() => {
                    const dlg = document.querySelector('#aux-dialog');
                    return {
                        open: Boolean(dlg && dlg.open),
                        title: document.querySelector('#aux-dialog-title')?.innerText || '',
                        text: document.querySelector('#aux-dialog-body')?.innerText || '',
                        html: document.querySelector('#aux-dialog-body')?.innerHTML || '',
                    };
                })()"""
            )

        def _check_modal_viewport_fit() -> dict[str, Any]:
            return cdp.eval_js(
                """(() => {
                    const dlg = document.querySelector('#aux-dialog');
                    const header = document.querySelector('.ic-workbench-header');
                    const topBar = document.querySelector('#scenario-top-controls');
                    const runBtn = document.querySelector('#run-btn');
                    const cancelBtn = document.querySelector('#qr-cancel-btn');
                    const qrRunBtn = document.querySelector('#qr-run-btn');
                    const reviewSec = document.querySelector('[aria-label="Version mismatch review"]');
                    const dr = dlg.getBoundingClientRect();
                    const cr = cancelBtn ? cancelBtn.getBoundingClientRect() : {width: 0, height: 0, right: 0, bottom: 0};
                    const qr = qrRunBtn ? qrRunBtn.getBoundingClientRect() : {width: 0, height: 0, right: 0, bottom: 0};
                    const rr = runBtn ? runBtn.getBoundingClientRect() : {width: 0, height: 0, right: 0, bottom: 0};
                    return {
                        viewport_w: window.innerWidth,
                        viewport_h: window.innerHeight,
                        doc_scroll_w: document.documentElement.scrollWidth,
                        header_overflow: header.scrollWidth > header.clientWidth + 2,
                        top_overflow: topBar.scrollWidth > topBar.clientWidth + 2,
                        run_clipped: rr.right > window.innerWidth + 1 || rr.width < 20,
                        dialog_clipped_x: dr.right > window.innerWidth + 2 || dr.left < -1,
                        dialog_overflow_x: dlg.scrollWidth > dlg.clientWidth + 2,
                        review_present: Boolean(reviewSec),
                        cancel_visible: cr.width > 20 && cr.height > 20 && cr.right <= window.innerWidth + 1 && cr.bottom <= window.innerHeight + 1,
                        qr_run_visible: qr.width > 20 && qr.height > 20 && qr.right <= window.innerWidth + 1 && qr.bottom <= window.innerHeight + 1,
                    };
                })()"""
            )

        def _open_saved_scenario(scn_id: str) -> None:
            cdp.eval_js("document.querySelector('#load-btn').click(); true;")
            _wait_until(
                lambda: cdp.eval_js(f"Boolean(document.querySelector('[data-load-scenario=\"{scn_id}\"]'))"),
                "saved scenario in Open menu",
                timeout=15.0,
            )
            cdp.eval_js(
                f"(() => {{ window.__dr08_loaded = false; "
                f"const el = document.querySelector('[data-load-scenario=\"{scn_id}\"]'); "
                f"const origFetch = window.fetch; "
                f"window.fetch = function(...args) {{ "
                f"  const u = String(args[0] || ''); "
                f"  const p = origFetch.apply(this, args); "
                f"  if (u.includes('/api/scenarios/{scn_id}')) p.finally(() => {{ window.__dr08_loaded = true; window.fetch = origFetch; }}); "
                f"  return p; "
                f"}}; "
                f"el.click(); return true; }})()"
            )
            _wait_until(
                lambda: cdp.eval_js("Boolean(window.__dr08_loaded)"),
                "saved scenario fetch completed",
                timeout=15.0,
            )
            _wait_until(
                lambda: cdp.eval_js("document.querySelectorAll('#node-layer .ic-node').length === 3"),
                "3 Safari nodes loaded on Build canvas",
                timeout=15.0,
            )
            time.sleep(0.2)

        def _open_settings_exceptions() -> str:
            cdp.eval_js("document.querySelector('#about-btn').click(); true;")
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('#settings-tab-runtime'))"),
                "Settings Runtime tab",
                timeout=10.0,
            )
            cdp.eval_js("document.querySelector('#settings-tab-runtime').click(); true;")
            return _wait_until(
                lambda: (lambda txt: txt if "Saved version exceptions" in txt and "Loading saved" not in txt else "")(
                    cdp.eval_js(
                        "(() => { const card = document.querySelector('[data-settings-card=\"version-exceptions\"]'); "
                        "if (card) card.scrollIntoView({block:'center'}); return card?.innerText || ''; })()"
                    )
                    or ""
                ),
                "Saved version exceptions list loaded in Settings",
                timeout=15.0,
            )

        try:
            server_proc, base_url, bootstrap = _start_server()
            self.assertEqual(bootstrap.get("host_platform"), "darwin")
            auth_headers = {"X-PUMA-Token": bootstrap["token"]}

            # Discover synthetic DFU Phone 6 over real iOS discovery path (packages=[]).
            _http_json(base_url + "api/discover", method="POST", payload={}, headers=auth_headers)
            _, all_devs = _http_json(base_url + "api/devices", headers=auth_headers)
            self.assertIsInstance(all_devs, list)
            phone = next(d for d in all_devs if d.get("alias") == SYNTH_ALIAS)
            device_id = str(phone["id"])
            self.assertEqual(phone.get("origin_provenance"), "ios_discovery", f"phone={phone!r}")
            self.assertEqual((phone.get("details") or {}).get("device_origin"), "physical", f"phone={phone!r}")
            self.assertEqual(phone.get("os_version"), "26.6.1", f"phone={phone!r}")
            self.assertEqual(phone.get("packages") or [], [], f"phone={phone!r}")
            db_path = data_dir / "workbench.sqlite3"
            with contextlib.closing(sqlite3.connect(db_path, timeout=15)) as _conn:
                _ep_row = _conn.execute(
                    "SELECT id FROM device_epochs WHERE device_id = ? AND is_active = 1 LIMIT 1",
                    (device_id,),
                ).fetchone()
            epoch_id = str(_ep_row[0]) if _ep_row else ""
            self.assertTrue(epoch_id, f"Expected active device_epoch in SQLite for {device_id}")

            # Pledge dedicated test device so mismatch modal stays compact and Remember scope binds cleanly.
            _http_json(
                base_url + f"api/devices/{device_id}/test-device-pledge",
                method="POST",
                payload={"confirmed_serial": SYNTH_UDID, "pledge": "TEST DEVICE ONLY"},
                headers=auth_headers,
            )

            # Save 3-step Safari scenario (pinned 26.2, default strict require_app_version).
            scenario_id = "scn-drift-dr08"
            scenario_name = "DRIFT Safari 3-step E2E"
            scenario_payload = {
                "id": scenario_id,
                "name": scenario_name,
                "defaults": {
                    "timeout_s": 120,
                    "max_attempts": 1,
                    "on_failure": "stop",
                    "capture_screenshot": False,
                    "record_gtl": True,
                    "require_app_version": True,
                    "writes_authorized": False,
                },
                "nodes": [
                    {
                        "id": f"n{idx}",
                        "kind": "action",
                        "app_id": "ios_safari",
                        "action_id": "visit_url_new_tab",
                        "label": f"Visit drift-{idx}",
                        "device_id": device_id,
                        "inputs": {"url_string": f"https://example.org/drift-{idx}"},
                        "assertions": {"check": "manual", "target": "", "expected": ""},
                        "x": 140 + (idx - 1) * 280,
                        "y": 140,
                    }
                    for idx in (1, 2, 3)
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
            self.assertEqual(saved_scn["id"], scenario_id)

            # Launch headless Chrome against loopback server.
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
            cdp_port = _wait_until(
                lambda: int(active_port_file.read_text(encoding="ascii").splitlines()[0].strip())
                if active_port_file.is_file()
                and active_port_file.read_text(encoding="ascii").splitlines()
                and active_port_file.read_text(encoding="ascii").splitlines()[0].strip().isdigit()
                else 0,
                "Chrome DevToolsActivePort",
                timeout=20.0,
            )
            ws_url = _wait_until(
                lambda: next(
                    (
                        str(t["webSocketDebuggerUrl"])
                        for t in (_http_json(f"http://127.0.0.1:{cdp_port}/json/list", timeout=5.0)[1] or [])
                        if t.get("type") == "page" and t.get("webSocketDebuggerUrl")
                    ),
                    "",
                ),
                "Chrome page target",
                timeout=15.0,
            )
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

            # ------------------------------------------------------------------
            # 1. Preflight version mismatch review & Cancel (DR-02)
            # ------------------------------------------------------------------
            _open_saved_scenario(scenario_id)
            cdp.eval_js("document.querySelector('#run-btn').click(); true;")
            modal_1366 = _wait_until(
                lambda: (lambda m: m if m["open"] and "Version mismatch review" in m["text"] else None)(_read_aux_modal()),
                "Version mismatch review modal open",
                timeout=20.0,
            )
            for token in (SYNTH_ALIAS, "Safari", "26.2", "26.6.1", "OS-derived", "3 steps", "Cancel", "Run once", "Remember for this configuration"):
                self.assertIn(token, modal_1366["text"], f"Missing '{token}' in mismatch modal: {modal_1366['text']!r}")

            cdp.eval_js("document.querySelector('#qr-run-btn')?.scrollIntoView({block:'end'}); true;")
            time.sleep(0.15)
            fit_1366 = _check_modal_viewport_fit()
            self.assertFalse(fit_1366["header_overflow"], f"Header overflow at 1366x768: {fit_1366}")
            self.assertFalse(fit_1366["top_overflow"], f"Top bar overflow at 1366x768: {fit_1366}")
            self.assertFalse(fit_1366["run_clipped"], f"Run button clipped at 1366x768: {fit_1366}")
            self.assertFalse(fit_1366["dialog_overflow_x"], f"Dialog horizontal overflow at 1366x768: {fit_1366}")
            self.assertTrue(fit_1366["cancel_visible"] and fit_1366["qr_run_visible"], f"Decision buttons clipped at 1366x768: {fit_1366}")
            shot_1 = shot_dir / "drift_mismatch_modal_1366x768.png"
            cdp.screenshot_png(shot_1)

            cdp.call(
                "Emulation.setDeviceMetricsOverride",
                {"width": 1280, "height": 720, "deviceScaleFactor": 1, "mobile": False},
            )
            cdp.eval_js("document.querySelector('#qr-run-btn')?.scrollIntoView({block:'end'}); true;")
            time.sleep(0.2)
            fit_1280 = _check_modal_viewport_fit()
            self.assertFalse(fit_1280["header_overflow"], f"Header overflow at 1280x720: {fit_1280}")
            self.assertFalse(fit_1280["top_overflow"], f"Top bar overflow at 1280x720: {fit_1280}")
            self.assertFalse(fit_1280["run_clipped"], f"Run button clipped at 1280x720: {fit_1280}")
            self.assertFalse(fit_1280["dialog_overflow_x"], f"Dialog horizontal overflow at 1280x720: {fit_1280}")
            self.assertTrue(fit_1280["cancel_visible"] and fit_1280["qr_run_visible"], f"Decision buttons clipped at 1280x720: {fit_1280}")
            shot_2 = shot_dir / "drift_mismatch_modal_1280x720.png"
            cdp.screenshot_png(shot_2)

            # Cancel -> verify 0 dispatches and plan stays intact.
            cdp.eval_js("document.querySelector('#qr-cancel-btn').click(); true;")
            _wait_until(lambda: not cdp.eval_js("Boolean(document.querySelector('#aux-dialog')?.open)"), "mismatch modal closed")
            self.assertEqual([e for e in _read_events() if e["kind"] == "runner_dispatched"], [])
            self.assertEqual(cdp.eval_js("document.querySelectorAll('#node-layer .ic-node').length"), 3)

            cdp.call(
                "Emulation.setDeviceMetricsOverride",
                {"width": 1366, "height": 768, "deviceScaleFactor": 1, "mobile": False},
            )

            # ------------------------------------------------------------------
            # 2. Late drift failure -> Journal Review mismatch -> linked Run once (DR-03 + DR-04)
            # ------------------------------------------------------------------
            prior_run_id = _seed_prior_failed_run(
                db_path,
                scenario_id=scenario_id,
                scenario_name=scenario_name,
                device_id=device_id,
                epoch_id=epoch_id,
            )
            prior_nr_before, prior_je_before = _snapshot_prior_rows(db_path, prior_run_id)
            self.assertEqual(len(prior_nr_before), 3)
            self.assertEqual(len(prior_je_before), 3)

            cdp.eval_js("document.querySelector('#suite-switcher-btn').click(); true;")
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('#suite-switcher-pop [data-suite-mode=\"journal\"]'))"),
                "Suite switcher Journal item",
                timeout=10.0,
            )
            cdp.eval_js("document.querySelector('#suite-switcher-pop [data-suite-mode=\"journal\"]').click(); true;")
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('[data-ov-row=\"je-dr03-prior-n1\"]'))"),
                "seeded failed Journal row rendered",
                timeout=20.0,
            )
            cdp.eval_js(
                "(() => { const r = document.querySelector('[data-ov-row=\"je-dr03-prior-n1\"]'); "
                "r.click(); r.dispatchEvent(new MouseEvent('dblclick', {bubbles: true})); return true; })()"
            )
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('[data-ov-review-mismatch]'))"),
                "Review mismatch button in Journal inspector",
                timeout=15.0,
            )
            shot_3 = shot_dir / "drift_journal_review_mismatch_1366x768.png"
            cdp.screenshot_png(shot_3)

            cdp.eval_js("document.querySelector('[data-ov-review-mismatch]').click(); true;")
            rec_modal = _wait_until(
                lambda: (
                    lambda m: m
                    if m["open"] and "Review version mismatch" in m["title"] and not cdp.eval_js("Boolean(document.querySelector('#mismatch-rec-loading'))")
                    else None
                )(_read_aux_modal()),
                "Review version mismatch recovery modal loaded",
                timeout=15.0,
            )
            # Assert real breakdown counts (Completed 0, Failed 1, Uncertain 0, Skipped 2) and selectable safe steps.
            rec_text = rec_modal["text"]
            self.assertIn("Failed", rec_text)
            self.assertIn("Skipped", rec_text)
            rec_counts = cdp.eval_js(
                """(() => {
                    const out = {};
                    const boxes = document.querySelectorAll('#aux-dialog-body [data-rec-node]');
                    out.selectable_count = boxes.length;
                    for (const el of document.querySelectorAll('#aux-dialog-body strong')) {
                        const key = (el.textContent || '').trim();
                        if (['Completed', 'Failed', 'Uncertain', 'Skipped'].includes(key)) {
                            const pill = el.parentElement?.querySelector('.ic-badge-pill');
                            out[key] = pill ? pill.textContent.trim() : '';
                        }
                    }
                    return out;
                })()"""
            )
            self.assertEqual(rec_counts.get("Completed"), "0", f"Unexpected recovery breakdown: {rec_counts!r}")
            self.assertEqual(rec_counts.get("Failed"), "1", f"Unexpected recovery breakdown: {rec_counts!r}")
            self.assertEqual(rec_counts.get("Uncertain"), "0", f"Unexpected recovery breakdown: {rec_counts!r}")
            self.assertEqual(rec_counts.get("Skipped"), "2", f"Unexpected recovery breakdown: {rec_counts!r}")
            self.assertGreaterEqual(rec_counts.get("selectable_count", 0), 2, f"Expected safe recovery checkboxes: {rec_counts!r}")

            cdp.eval_js("document.querySelector('#mismatch-rec-continue').click(); true;")
            linked_qr = _wait_until(
                lambda: (lambda m: m if m["open"] and "Confirm phone run" in m["title"] else None)(_read_aux_modal()),
                "linked Quick Run modal after mismatch recovery",
                timeout=20.0,
            )
            self.assertIn(prior_run_id, linked_qr["text"], f"Expected parent_scenario_run_id in modal: {linked_qr['text']!r}")
            cdp.eval_js("document.querySelector('#qr-drift-once').click(); true;")
            cdp.eval_js("document.querySelector('#qr-run-btn').click(); true;")

            first_dispatches = _wait_until(
                lambda: (lambda evs: evs if len([e for e in evs if e["kind"] == "runner_dispatched"]) >= 3 else [])(_read_events()),
                "3 linked Run once dispatches",
                timeout=35.0,
            )
            once_events = [e for e in first_dispatches if e["kind"] == "runner_dispatched"]
            for ev in once_events:
                self.assertTrue(ev["has_allow_ios_execution"])
                self.assertIs(ev["require_app_version"], False)
                self.assertEqual((ev.get("exploratory_installation") or {}).get("version"), "26.6.1")
                self.assertEqual(ev.get("version_decision_mode"), "exploratory_once")
                self.assertEqual(ev.get("parent_scenario_run_id"), prior_run_id)

            # Wait for the linked scenario run to reach a terminal state before switching back to Build.
            def _no_active_run() -> bool:
                with contextlib.closing(sqlite3.connect(db_path, timeout=15)) as _c:
                    cnt = _c.execute(
                        "SELECT COUNT(*) FROM scenario_runs WHERE state IN ('running', 'cancelling', 'pending')"
                    ).fetchone()[0]
                return cnt == 0

            _wait_until(_no_active_run, "linked Run once scenario run finished", timeout=25.0)

            # Confirm original 3 rows remain untouched and new linked exploratory Journal row exists.
            prior_nr_after, prior_je_after = _snapshot_prior_rows(db_path, prior_run_id)
            self.assertEqual(prior_nr_before, prior_nr_after)
            self.assertEqual(prior_je_before, prior_je_after)

            exp_entry = _wait_until(
                lambda: next(
                    (
                        e
                        for e in ((_http_json(base_url + "api/journal?limit=100")[1] or {}).get("entries") or [])
                        if e.get("version_decision_mode") == "exploratory_once"
                        and e.get("parent_scenario_run_id") == prior_run_id
                    ),
                    None,
                ),
                "linked exploratory_once Journal entry",
                timeout=20.0,
            )
            self.assertEqual(str(exp_entry.get("android_release") or ""), "")
            exp_id = str(exp_entry["id"])

            cdp.eval_js("document.querySelector('#suite-switcher-btn').click(); true;")
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('#suite-switcher-pop [data-suite-mode=\"journal\"]'))"),
                "Suite switcher Journal item (2)",
                timeout=10.0,
            )
            cdp.eval_js("document.querySelector('#suite-switcher-pop [data-suite-mode=\"journal\"]').click(); true;")
            _wait_until(
                lambda: cdp.eval_js(f"Boolean(document.querySelector('[data-ov-row=\"{exp_id}\"]'))"),
                "linked exploratory Journal row rendered",
                timeout=20.0,
            )
            cdp.eval_js(
                f"(() => {{ const r = document.querySelector('[data-ov-row=\"{exp_id}\"]'); "
                "r.click(); r.dispatchEvent(new MouseEvent('dblclick', {bubbles: true})); return true; })()"
            )
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('[data-ov-exploratory-badge=\"exploratory_once\"]'))"),
                "Exploratory badge in Journal inspector",
                timeout=15.0,
            )
            shot_4 = shot_dir / "drift_journal_exploratory_1366x768.png"
            cdp.screenshot_png(shot_4)

            # Confirm a second Run after Run once prompts again (not silently remembered).
            cdp.eval_js("document.querySelector('#suite-switcher-btn').click(); true;")
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('#suite-switcher-pop [data-suite-mode=\"build\"]'))"),
                "Suite switcher Build item",
                timeout=10.0,
            )
            cdp.eval_js("document.querySelector('#suite-switcher-pop [data-suite-mode=\"build\"]').click(); true;")
            _open_saved_scenario(scenario_id)
            _wait_until(
                lambda: cdp.eval_js(
                    "Boolean(document.querySelector('#run-btn') && !document.querySelector('#run-btn').disabled && document.querySelector('#run-btn').getAttribute('aria-busy') !== 'true')"
                ),
                "Run button ready for second Run",
                timeout=15.0,
            )
            # Switch Run options back to Complete so all 3 steps are evaluated for Run 2 and Remember.
            cdp.eval_js("document.querySelector('#run-mode-btn').click(); true;")
            _wait_until(
                lambda: cdp.eval_js(
                    "Boolean(document.querySelector('#run-mode-popover') && !document.querySelector('#run-mode-popover').hidden "
                    "&& document.querySelector('#run-mode-popover input[data-run-mode=\"complete\"]'))"
                ),
                "Run options popover open",
                timeout=10.0,
            )
            cdp.eval_js(
                "(() => { const inp = document.querySelector('#run-mode-popover input[data-run-mode=\"complete\"]'); "
                "inp.click(); inp.dispatchEvent(new Event('change', {bubbles: true})); "
                "document.querySelector('#run-mode-close')?.click(); return true; })()"
            )
            _wait_until(
                lambda: cdp.eval_js(
                    "Boolean(document.querySelector('#run-btn') && document.querySelector('#run-btn').innerText.trim() === 'Run' "
                    "&& !document.querySelector('#run-btn').disabled)"
                ),
                "Run button shows Complete mode ('Run')",
                timeout=10.0,
            )
            cdp.eval_js("document.querySelector('#run-btn').click(); true;")
            try:
                second_modal = _wait_until(
                    lambda: (lambda m: m if m["open"] and "Version mismatch review" in m["text"] else None)(_read_aux_modal()),
                    "second Run still prompts for version mismatch",
                    timeout=20.0,
                )
            except AssertionError as exc:
                diag_state = cdp.eval_js(
                    "({runText: document.querySelector('#run-btn')?.innerText || '', "
                    "runDisabled: Boolean(document.querySelector('#run-btn')?.disabled), "
                    "toast: document.querySelector('#toast')?.innerText || '', "
                    "modalTitle: document.querySelector('#aux-dialog-title')?.innerText || '', "
                    "modalOpen: Boolean(document.querySelector('#aux-dialog')?.open), "
                    "modalText: (document.querySelector('#aux-dialog-body')?.innerText || '').slice(0, 400)})"
                )
                raise AssertionError(f"{exc} diag={diag_state!r}") from exc
            self.assertIn("Run once", second_modal["text"])
            self.assertIn("Remember for this configuration", second_modal["text"])

            # ------------------------------------------------------------------
            # 3. Remember for this configuration -> restart survival -> Settings Forget (DR-05)
            # ------------------------------------------------------------------
            cdp.eval_js("document.querySelector('#qr-drift-remember').click(); true;")
            disclosure_visible = _wait_until(
                lambda: cdp.eval_js(
                    "(() => { const w = document.querySelector('#qr-remember-scope-wrap'); return Boolean(w && !w.hidden && w.innerText.includes('Remember scope disclosure')); })()"
                ),
                "Remember scope disclosure visible",
                timeout=10.0,
            )
            self.assertTrue(disclosure_visible)
            pre_rem_count = len([e for e in _read_events() if e["kind"] == "runner_dispatched"])
            cdp.eval_js("document.querySelector('#qr-run-btn').click(); true;")
            _wait_until(
                lambda: len([e for e in _read_events() if e["kind"] == "runner_dispatched"]) >= pre_rem_count + 3,
                "3 remembered exploratory dispatches",
                timeout=35.0,
            )
            rem_events = [e for e in _read_events() if e["kind"] == "runner_dispatched"][pre_rem_count:]
            for ev in rem_events:
                self.assertTrue(ev["has_allow_ios_execution"])
                self.assertIs(ev["require_app_version"], False)
                self.assertEqual(ev.get("version_decision_mode"), "exploratory_remembered")
                self.assertTrue(ev.get("remembered_exception_id"))

            _wait_until(_no_active_run, "remembered exploratory run finished", timeout=25.0)
            _wait_until(
                lambda: cdp.eval_js(
                    "Boolean(document.querySelector('#run-btn') && !document.querySelector('#run-btn').disabled && document.querySelector('#run-btn').getAttribute('aria-busy') !== 'true')"
                ),
                "Run button ready to confirm active remembered exception badge",
                timeout=15.0,
            )

            # Confirm active exception badge in Run dialog before restart.
            cdp.eval_js("document.querySelector('#run-btn').click(); true;")
            active_run_modal = _wait_until(
                lambda: (lambda m: m if m["open"] and "Confirm phone run" in m["title"] else None)(_read_aux_modal()),
                "Run dialog with active remembered exception badge",
                timeout=20.0,
            )
            self.assertIn("Exploratory version exception active", active_run_modal["text"])
            cdp.eval_js("document.querySelector('#qr-cancel-btn').click(); true;")
            _wait_until(lambda: not cdp.eval_js("Boolean(document.querySelector('#aux-dialog')?.open)"), "Run dialog closed")

            # Confirm Saved version exceptions appears in Settings and capture screenshot.
            exc_settings_text = _open_settings_exceptions()
            self.assertIn("Safari", exc_settings_text)
            self.assertIn(SYNTH_ALIAS, exc_settings_text)
            self.assertIn("26.6.1", exc_settings_text)
            shot_5 = shot_dir / "drift_settings_exceptions_1366x768.png"
            cdp.screenshot_png(shot_5)

            # Restart server against the exact same data_dir and verify exception survival.
            _terminate_proc(server_proc)
            server_proc = None
            server_proc, base_url, bootstrap = _start_server(log_name="server_restart.log")
            auth_headers = {"X-PUMA-Token": bootstrap["token"]}
            _, exc_resp = _http_json(base_url + "api/version-exceptions", headers=auth_headers)
            active_excs = [ex for ex in (exc_resp.get("exceptions") or []) if ex.get("active")]
            self.assertEqual(len(active_excs), 1, f"Expected 1 remembered exception after restart: {exc_resp!r}")

            _, persisted_scn = _http_json(base_url + f"api/scenarios/{scenario_id}", headers=auth_headers)
            _, val_after_restart = _http_json(
                base_url + "api/scenarios/validate",
                method="POST",
                payload={**persisted_scn, "require_live_devices": True},
                headers=auth_headers,
            )
            vds_after = ((val_after_restart.get("normal_run_readiness") or {}).get("version_drift_summary") or {})
            self.assertEqual(len(vds_after.get("active_remembered_exceptions") or []), 1)

            # Reload browser onto restarted server, forget exception in Settings, confirm next Run prompts again.
            nav2 = cdp.call("Page.navigate", {"url": base_url})
            self.assertFalse(nav2.get("errorText"), f"Navigation after restart failed: {nav2}")
            _wait_until(
                lambda: cdp.eval_js(
                    "Boolean(document.querySelector('#load-btn') && !document.querySelector('#load-btn').disabled)"
                ),
                "Canvas UI boot after restart",
                timeout=25.0,
            )
            _open_saved_scenario(scenario_id)
            _open_settings_exceptions()
            cdp.eval_js("document.querySelector('[data-forget-version-exception]').click(); true;")
            forgotten_text = _wait_until(
                lambda: (lambda txt: txt if "No saved local version exceptions." in txt else "")(
                    cdp.eval_js("document.querySelector('#settings-version-exceptions-list')?.innerText || ''") or ""
                ),
                "Settings shows no saved local version exceptions after Forget",
                timeout=15.0,
            )
            self.assertIn("No saved local version exceptions.", forgotten_text)
            cdp.eval_js("document.querySelector('#aux-dialog').close(); true;")

            cdp.eval_js("document.querySelector('#run-btn').click(); true;")
            after_forget_modal = _wait_until(
                lambda: (lambda m: m if m["open"] and "Version mismatch review" in m["text"] else None)(_read_aux_modal()),
                "Run prompts again after Forget",
                timeout=20.0,
            )
            self.assertIn("Run once", after_forget_modal["text"])
            self.assertNotIn("Exploratory version exception active", after_forget_modal["text"])
            cdp.eval_js("document.querySelector('#qr-cancel-btn').click(); true;")

            # ------------------------------------------------------------------
            # 4. CSV / JSON-LD / XLSX export inspection
            # ------------------------------------------------------------------
            _, _, csv_bytes = _http_bytes(
                base_url + "api/journal/export",
                payload={"scope": "all_phones", "formats": ["csv"], "tz_name": "Europe/London"},
                headers=auth_headers,
            )
            csv_text = csv_bytes.decode("utf-8-sig", errors="replace")
            rows = list(csv.DictReader(io.StringIO(csv_text)))
            self.assertTrue(rows, "CSV export returned no rows")
            for col in ("Version Decision Mode", "Observation Label", "Remembered Exception ID", "Parent Scenario Run ID"):
                self.assertIn(col, rows[0], f"Missing CSV column '{col}'")
            once_csv_rows = [r for r in rows if r.get("Version Decision Mode") == "exploratory_once"]
            self.assertTrue(once_csv_rows, "Expected exploratory_once row in CSV export")
            self.assertTrue(any("OS-derived" in str(r.get("Observation Label") or "") for r in once_csv_rows))
            self.assertTrue(any(str(r.get("Parent Scenario Run ID") or "") == prior_run_id for r in once_csv_rows))
            self.assertNotIn("local_version_exceptions", csv_text)

            _, _, jsonld_bytes = _http_bytes(
                base_url + "api/journal/export",
                payload={"scope": "all_phones", "formats": ["jsonld"], "tz_name": "Europe/London"},
                headers=auth_headers,
            )
            jsonld_text = jsonld_bytes.decode("utf-8")
            jsonld_obj = json.loads(jsonld_text)
            self.assertIn("none_exploratory_only", jsonld_text)
            self.assertNotIn("local_version_exceptions", jsonld_text)
            graph = jsonld_obj.get("@graph") or []
            self.assertTrue(
                any(
                    isinstance(node, dict)
                    and node.get("puma:versionDecisionMode") == "exploratory_once"
                    and node.get("puma:artefactVerificationClaim") == "none_exploratory_only"
                    for node in graph
                ),
                "Expected exploratory_once node with none_exploratory_only claim in JSON-LD export",
            )

            _, _, xlsx_bytes = _http_bytes(
                base_url + "api/journal/export",
                payload={"scope": "all_phones", "formats": ["xlsx"], "tz_name": "Europe/London"},
                headers=auth_headers,
            )
            from openpyxl import load_workbook

            wb_xlsx = load_workbook(io.BytesIO(xlsx_bytes), read_only=True, data_only=True)
            try:
                all_xlsx_text = []
                header_found = False
                once_found = False
                for sname in wb_xlsx.sheetnames:
                    ws = wb_xlsx[sname]
                    for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
                        vals = [str(v) if v is not None else "" for v in row]
                        all_xlsx_text.append(" ".join(vals))
                        if "Version Decision Mode" in vals and "Observation Label" in vals and "Remembered Exception ID" in vals and "Parent Scenario Run ID" in vals:
                            header_found = True
                        if "exploratory_once" in vals and any("OS-derived" in v for v in vals):
                            once_found = True
                joined_xlsx = "\n".join(all_xlsx_text)
                self.assertTrue(header_found, "Missing exploratory columns in XLSX export")
                self.assertTrue(once_found, "Missing exploratory_once OS-derived row in XLSX export")
                self.assertNotIn("local_version_exceptions", joined_xlsx)
            finally:
                wb_xlsx.close()

            private_re = re.compile(r"(?:C:\\Users\\|C:\\Dev\\Canvas-|Team\s*ID\s*[:=]\s*[A-Z0-9]{10})", re.IGNORECASE)
            for label, content in (("csv", csv_text), ("jsonld", jsonld_text), ("xlsx", joined_xlsx)):
                self.assertIsNone(private_re.search(content), f"Sensitive path or Team ID leaked into {label} export")

            # Verify zero ADB subprocess invocations and zero console/page errors.
            all_events = _read_events()
            adb_sub = [e for e in all_events if e["kind"] == "adb_call_blocked"]
            self.assertEqual(adb_sub, [], f"Unexpected ADB subprocess invocations: {adb_sub}")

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
                "test_id": "DR-08",
                "mode": "controlled_macos_ios_test_doubles",
                "hardware_tested": False,
                "synthetic_device_alias": SYNTH_ALIAS,
                "synthetic_udid": SYNTH_UDID,
                "synthetic_coredevice_uuid": SYNTH_COREDEVICE_UUID,
                "ios_discovery_calls": len([e for e in all_events if e["kind"] == "ios_discovery_called"]),
                "runner_dispatch_count": len([e for e in all_events if e["kind"] == "runner_dispatched"]),
                "once_dispatches": len(once_events),
                "remembered_dispatches": len(rem_events),
                "adb_subprocess_invocations": len(adb_sub),
                "adb_discovery_probes_blocked": len([e for e in all_events if e["kind"] == "adb_discovery_probe_blocked"]),
                "adb_pywrapper_import_probes_blocked": len([e for e in all_events if e["kind"] == "adb_pywrapper_import_probe_blocked"]),
                "fit_1366x768": fit_1366,
                "fit_1280x720": fit_1280,
                "recovery_counts": rec_counts,
                "restart_exception_survived": True,
                "exports_checked": ["csv", "jsonld", "xlsx"],
                "console_errors": console_errors,
                "ignored_favicon_404": ignored_favicon,
                "page_exceptions": page_exceptions,
                "screenshots": shots_meta,
            }
            (shot_dir / "drift_e2e_evidence.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
        finally:
            if cdp is not None:
                cdp.close()
            _terminate_proc(chrome_proc)
            _terminate_proc(server_proc)
            time.sleep(0.3)
            tmp_root.cleanup()


if __name__ == "__main__":
    unittest.main()
