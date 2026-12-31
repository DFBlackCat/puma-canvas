"""Headless Chrome CDP end-to-end test for Operation OBSERVER.

Exercises the rendered PUMA Canvas UI in headless Chrome against a live loopback
``server.py`` process using clearly labelled CONTROLLED_TEST_DOUBLE Android and
iOS doubles (never physical hardware, never ADB subprocesses, never real UDIDs).

Environment variables:
- ``PUMA_RESEARCH_ROOT``: directory containing ``docs/puma_app_capabilities.json``
  and pinned ``puma/`` (defaults to ``REPO_ROOT.parent``; test skips cleanly if
  absent).
- ``PUMA_OBSERVER_SCREENSHOT_DIR``: optional directory where screenshots and
  ``observer_e2e_evidence.json`` are written (defaults to a temporary directory).
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import tempfile
import time
from typing import Any
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

SYNTH_ANDROID_ID = "dev-obs-android"
SYNTH_ANDROID_ALIAS = "Synthetic Pixel A"
SYNTH_ANDROID_SERIAL = "SYNTH-OBS-A-0001"
SYNTH_ANDROID_EPOCH = "ep-obs-a-1"

SYNTH_IOS_ID = "dev-obs-ios"
SYNTH_IOS_ALIAS = "Synthetic iPhone B"
SYNTH_IOS_UDID = "00008110-0000000000000009"
SYNTH_IOS_COREDEVICE = "00000000-0000-4000-8000-000000000009"
SYNTH_IOS_EPOCH = "ep-obs-b-1"

DEFAULT_CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")

_WRAPPER_SOURCE = r'''"""CONTROLLED_TEST_DOUBLE launcher wrapper for Operation OBSERVER Chrome E2E."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import traceback

EVENT_LOCK = threading.Lock()
EVENT_LOG = Path(os.environ["PUMA_OBS_E2E_EVENT_LOG"])
STATE_FILE = Path(os.environ["PUMA_OBS_E2E_DOUBLE_STATE"])
SYNTH_IOS_ALIAS = os.environ["PUMA_OBS_E2E_IOS_ALIAS"]
SYNTH_IOS_UDID = os.environ["PUMA_OBS_E2E_IOS_UDID"]
SYNTH_IOS_COREDEVICE = os.environ["PUMA_OBS_E2E_IOS_COREDEVICE"]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _record(kind: str, payload: dict) -> None:
    entry = {"kind": kind, "utc": _utc_now(), "mode": "CONTROLLED_TEST_DOUBLE", **payload}
    with EVENT_LOCK:
        with EVENT_LOG.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _read_double_state() -> dict:
    if not STATE_FILE.is_file():
        return {"android_phase": "v130", "now_iso": ""}
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"android_phase": "v130", "now_iso": ""}
    except Exception:
        return {"android_phase": "v130", "now_iso": ""}


print(
    "CONTROLLED_TEST_DOUBLE: OBSERVER Android/iOS test doubles active (not physical hardware).",
    file=sys.stderr,
    flush=True,
)

repo_root = os.environ["PUMA_OBS_E2E_REPO_ROOT"]
if repo_root not in sys.path:
    sys.path.insert(0, repo_root)

import server
import workbench as wb
from puma_canvas import ios_discovery
from puma_canvas import observer_collector


def _blocked_wb_adb(*args, **kwargs):
    _record("adb_wb_blocked", {"args": [str(a) for a in args]})
    raise FileNotFoundError("adb blocked in CONTROLLED_TEST_DOUBLE OBSERVER E2E test")


wb._adb = _blocked_wb_adb  # type: ignore[assignment]


def _fake_appium_health(endpoint=None) -> dict:
    return {
        "reachable": False,
        "ready": False,
        "version": "",
        "checked": _utc_now(),
        "url": str(endpoint or os.environ.get("PUMA_APPIUM_URL") or "http://127.0.0.1:4723"),
        "message": "CONTROLLED_TEST_DOUBLE Appium not started",
    }


wb.appium_health = _fake_appium_health  # type: ignore[assignment]


def _fake_discover_ios_devices(*, timeout_s: float = 10.0, run_cmd=None, platform_override=None) -> dict:
    _record("ios_discovery_called", {"timeout_s": timeout_s})
    return {
        "status": "ok",
        "devices": [
            {
                "udid": SYNTH_IOS_UDID,
                "coredevice_id": SYNTH_IOS_COREDEVICE,
                "name": SYNTH_IOS_ALIAS,
                "kind": "physical_candidate",
                "platform": "ios",
                "ios_platform": "iOS",
                "device_type": "iPhone",
                "model": "iPhone 15 Test",
                "product_type": "iPhone15,4",
                "manufacturer": "Apple",
                "os_version": "18.2",
                "os_build": "22C152",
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
                "source": "devicectl",
            }
        ],
        "offline_devices": [],
        "excluded_count": 0,
        "source": "devicectl",
        "error": "",
        "checked_utc": _utc_now(),
    }


ios_discovery.discover_ios_devices = _fake_discover_ios_devices  # type: ignore[assignment]

_ANDROID_PROPS = "\n".join([
    "__OBS_REL__",
    "15",
    "__OBS_DISP__",
    "AP4A.250105.002",
    "__OBS_FP__",
    "google/panther_test/panther:15/AP4A.250105.002/12345678:user/release-keys",
    "__OBS_SYS_FP__",
    "",
    "__OBS_PATCH__",
    "2025-01-05",
    "__OBS_SDK__",
    "35",
    "__OBS_END__",
]) + "\n"


def _fake_default_adb_runner(timeout_s: float):
    def _runner(args: list[str]):
        state = _read_double_state()
        phase = str(state.get("android_phase") or "v130")
        _record("observer_android_adb_called", {"args": [str(a) for a in args], "phase": phase})
        if "get-state" in args:
            return (0, "device\n", "")
        if "dumpsys" in args and "package" in args:
            pkg = str(args[-1])
            if phase == "fail":
                raise subprocess.TimeoutExpired(cmd=["adb", *args], timeout=timeout_s)
            if pkg == "com.android.chrome":
                if phase == "v131":
                    return (
                        0,
                        "Packages:\n  Package [com.android.chrome]\n"
                        "    versionCode=677803900 minSdk=29 targetSdk=35\n"
                        "    versionName=131.0.6778.39\n",
                        "",
                    )
                return (
                    0,
                    "Packages:\n  Package [com.android.chrome]\n"
                    "    versionCode=672305800 minSdk=29 targetSdk=35\n"
                    "    versionName=130.0.6723.58\n",
                    "",
                )
            return (0, "", "")
        if "shell" in args:
            return (0, _ANDROID_PROPS, "")
        return (1, "", "unexpected controlled double command")

    return _runner


observer_collector._default_adb_runner = _fake_default_adb_runner  # type: ignore[assignment]

_orig_collect_ios = observer_collector.collect_ios_checkpoint


def _fake_collect_ios_checkpoint(device, target_apps=(), *, host_os=None, ios_discover_fn=None, now_iso=None):
    _record("observer_ios_collect_called", {"device_id": str(device.get("id") or "")})
    return _orig_collect_ios(
        device,
        target_apps,
        host_os="darwin",
        ios_discover_fn=ios_discover_fn or _fake_discover_ios_devices,
        now_iso=now_iso,
    )


observer_collector.collect_ios_checkpoint = _fake_collect_ios_checkpoint  # type: ignore[assignment]

_orig_collect_checkpoint = observer_collector.collect_checkpoint


def _wrapped_collect_checkpoint(device, target_apps=(), **kwargs):
    state = _read_double_state()
    if not kwargs.get("now_iso") and state.get("now_iso"):
        kwargs["now_iso"] = str(state["now_iso"])
    _record(
        "observer_collect_checkpoint_called",
        {
            "device_id": str(device.get("id") or ""),
            "checkpoint_kind": str(kwargs.get("checkpoint_kind") or ""),
            "now_iso": str(kwargs.get("now_iso") or ""),
        },
    )
    return _orig_collect_checkpoint(device, target_apps, **kwargs)


observer_collector.collect_checkpoint = _wrapped_collect_checkpoint  # type: ignore[assignment]

_orig_popen = subprocess.Popen
_orig_run = subprocess.run


def _is_adb_cmd(cmd) -> bool:
    if isinstance(cmd, (list, tuple)) and cmd:
        head = Path(str(cmd[0])).name.lower()
        return head in {"adb", "adb.exe"}
    if isinstance(cmd, str):
        parts = cmd.strip().split()
        return bool(parts and Path(parts[0]).name.lower() in {"adb", "adb.exe"})
    return False


def _blocked_popen(cmd, *args, **kwargs):
    if _is_adb_cmd(cmd):
        cmd_list = [str(x) for x in cmd] if isinstance(cmd, (list, tuple)) else [str(cmd)]
        _record("adb_call_blocked", {"cmd": cmd_list})
        raise FileNotFoundError("adb blocked in CONTROLLED_TEST_DOUBLE OBSERVER E2E test")
    return _orig_popen(cmd, *args, **kwargs)


def _blocked_run(cmd, *args, **kwargs):
    if _is_adb_cmd(cmd):
        cmd_str = " ".join(str(x) for x in cmd) if isinstance(cmd, (list, tuple)) else str(cmd)
        stack_txt = "".join(traceback.format_stack(limit=10))
        if cmd_str.strip() == "adb --version" and "adb_pywrapper" in stack_txt:
            _record("adb_pywrapper_import_probe_blocked", {"cmd": [cmd_str]})
            raise FileNotFoundError("adb blocked during adb_pywrapper import probe in CONTROLLED_TEST_DOUBLE")
        _record("adb_call_blocked", {"cmd": [cmd_str]})
        raise FileNotFoundError("adb blocked in CONTROLLED_TEST_DOUBLE OBSERVER E2E test")
    return _orig_run(cmd, *args, **kwargs)


subprocess.Popen = _blocked_popen  # type: ignore[assignment]
subprocess.run = _blocked_run  # type: ignore[assignment]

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

    def __init__(self, ws_url: str, timeout: float = 25.0) -> None:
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


def _seed_baseline_data(data_dir: Path) -> None:
    """Seed two synthetic phones, 10 scripted actions, 1 genuine manual action, and 1 amendment."""
    import journal_store
    import workbench as wb
    from puma_canvas import farm_service, observer_store

    prev_data = wb.DATA
    prev_preview = wb.PREVIEW_ONLY
    wb.DATA = data_dir
    wb.PREVIEW_ONLY = False
    try:
        wb.setup()
        with wb.transaction() as db:
            journal_store.ensure_schema(db)
            observer_store.ensure_schema(db)
            db.execute(
                "INSERT INTO devices(id, serial, alias, last_seen, details) VALUES(?, ?, ?, ?, ?)",
                (
                    SYNTH_ANDROID_ID,
                    SYNTH_ANDROID_SERIAL,
                    SYNTH_ANDROID_ALIAS,
                    "2026-12-31T09:00:00Z",
                    json.dumps({
                        "platform": "android",
                        "os_version": "15",
                        "model": "Pixel Test A",
                        "manufacturer": "Google",
                        "active_epoch_id": SYNTH_ANDROID_EPOCH,
                        "device_origin": "physical",
                        "origin_provenance": "adb_discovery",
                        "form_factor": "physical",
                        "is_synthetic": False,
                        "state": "device",
                    }),
                ),
            )
            db.execute(
                "INSERT INTO devices(id, serial, alias, last_seen, details) VALUES(?, ?, ?, ?, ?)",
                (
                    SYNTH_IOS_ID,
                    SYNTH_IOS_UDID,
                    SYNTH_IOS_ALIAS,
                    "2026-12-31T09:00:00Z",
                    json.dumps({
                        "platform": "ios",
                        "ios_platform": "iOS",
                        "os_version": "18.2",
                        "os_build": "22C152",
                        "model": "iPhone 15 Test",
                        "manufacturer": "Apple",
                        "udid": SYNTH_IOS_UDID,
                        "coredevice_id": SYNTH_IOS_COREDEVICE,
                        "active_epoch_id": SYNTH_IOS_EPOCH,
                        "device_origin": "physical",
                        "origin_provenance": "ios_discovery",
                        "form_factor": "physical",
                        "is_synthetic": False,
                        "state": "device",
                        "pairing_state": "paired",
                    }),
                ),
            )

        farm_service.register_device({
            "id": SYNTH_ANDROID_ID,
            "friendly_name": SYNTH_ANDROID_ALIAS,
            "serial": SYNTH_ANDROID_SERIAL,
            "platform": "android",
            "environment_kind": "physical",
            "availability": "ready",
            "manufacturer": "Google",
            "model": "Pixel Test A",
            "android_version": "15",
            "connection_type": "USB",
        })
        farm_service.register_device({
            "id": SYNTH_IOS_ID,
            "friendly_name": SYNTH_IOS_ALIAS,
            "serial": SYNTH_IOS_UDID,
            "platform": "ios",
            "environment_kind": "physical",
            "availability": "ready",
            "manufacturer": "Apple",
            "model": "iPhone 15 Test",
            "connection_type": "USB",
            "details": {"os_version": "18.2", "os_build": "22C152", "udid": SYNTH_IOS_UDID},
        })

        first_entry = None
        for idx in range(1, 11):
            entry = journal_store.record_automated_action(
                scenario_run_id="srun-obs-e2e-base",
                run_id=f"run-obs-e2e-{idx:02d}",
                node_id=f"msg-{idx:02d}",
                attempt_index=1,
                source_key=f"obs-e2e:script:{idx:02d}",
                device_id=SYNTH_ANDROID_ID,
                device_label=SYNTH_ANDROID_ALIAS,
                device_epoch_id=SYNTH_ANDROID_EPOCH,
                device_platform="android",
                scenario_id="scn-obs-e2e",
                scenario_name="Ten-message baseline",
                scenario_revision=1,
                app_id="android_messages",
                app_name="Messages",
                app_package="com.google.android.apps.messaging",
                app_version="20261201_00",
                action_id="send_message",
                action_label=f"Send message {idx}",
                intended_activity=f"Send synthetic message {idx}",
                started_at=f"2026-12-31T09:01:{idx:02d}Z",
                finished_at=f"2026-12-31T09:01:{idx:02d}Z",
                state="passed",
                execution_outcome="returned",
                exit_code=0,
            )
            if first_entry is None:
                first_entry = entry

        assert first_entry is not None
        journal_store.add_manual_entry(
            {
                "device_id": SYNTH_ANDROID_ID,
                "device_epoch_id": SYNTH_ANDROID_EPOCH,
                "app_name": "Settings",
                "activity": "Disabled aeroplane mode before baseline run",
                "occurred_at": "2026-12-31T09:00:30+00:00",
                "practitioner_outcome": "confirmed",
            },
            source_key="obs-e2e:genuine-manual",
        )
        journal_store.amend_entry(
            first_entry["id"],
            {
                "reason": "Clarified message sequence label",
                "practitioner_note": "Confirmed message 1 visible.",
                "practitioner_outcome": "confirmed",
                "expected_revision": 1,
            },
            source_key="obs-e2e:prior-amendment",
        )
    finally:
        wb.DATA = prev_data
        wb.PREVIEW_ONLY = prev_preview


def _seed_overlapping_chrome_action(data_dir: Path) -> str:
    """Insert one synthetic automated Chrome step strictly inside [10:00:00Z, 10:05:00Z]."""
    import journal_store
    import workbench as wb

    prev_data = wb.DATA
    prev_preview = wb.PREVIEW_ONLY
    wb.DATA = data_dir
    wb.PREVIEW_ONLY = False
    try:
        wb.setup()
        entry = journal_store.record_automated_action(
            scenario_run_id="srun-obs-e2e-chrome",
            run_id="run-obs-e2e-chrome-01",
            node_id="chrome-visit-01",
            attempt_index=1,
            source_key="obs-e2e:chrome-overlap-01",
            device_id=SYNTH_ANDROID_ID,
            device_label=SYNTH_ANDROID_ALIAS,
            device_epoch_id=SYNTH_ANDROID_EPOCH,
            device_platform="android",
            scenario_id="scn-obs-e2e-chrome",
            scenario_name="Chrome overlap check",
            scenario_revision=1,
            app_id="android_chrome",
            app_name="Chrome",
            app_package="com.android.chrome",
            app_version="130.0.6723.58",
            action_id="visit_url_new_tab",
            action_label="Visit synthetic test page",
            intended_activity="Open https://example.test/observer-check",
            started_at="2026-12-31T10:02:00Z",
            finished_at="2026-12-31T10:02:05Z",
            state="passed",
            execution_outcome="returned",
            exit_code=0,
        )
        return str(entry["id"])
    finally:
        wb.DATA = prev_data
        wb.PREVIEW_ONLY = prev_preview


def _verify_ledger_offline(data_dir: Path) -> dict[str, Any]:
    import workbench as wb
    from puma_canvas import observer_store

    prev_data = wb.DATA
    prev_preview = wb.PREVIEW_ONLY
    wb.DATA = data_dir
    wb.PREVIEW_ONLY = False
    try:
        return observer_store.verify_observer_ledger()
    finally:
        wb.DATA = prev_data
        wb.PREVIEW_ONLY = prev_preview


class TestObserverBrowserE2E(unittest.TestCase):
    def test_observer_full_browser_workflow_with_controlled_doubles(self) -> None:
        chrome_path = _find_chrome_path()
        if chrome_path is None:
            self.skipTest("Google Chrome binary not installed on this host.")
        research_root = _find_staged_research()
        if research_root is None:
            self.skipTest("Staged pinned puma checkout absent; cannot start full Canvas server.")

        shot_env = os.environ.get("PUMA_OBSERVER_SCREENSHOT_DIR", "").strip()
        shot_tmp: tempfile.TemporaryDirectory[str] | None = None
        if shot_env:
            shot_dir = Path(shot_env)
            shot_dir.mkdir(parents=True, exist_ok=True)
        else:
            shot_tmp = tempfile.TemporaryDirectory(prefix="puma-observer-shots-")
            shot_dir = Path(shot_tmp.name)
            self.addCleanup(shot_tmp.cleanup)

        tmp_root = tempfile.TemporaryDirectory(prefix="puma-observer-e2e-")
        tmp_dir = Path(tmp_root.name)
        data_dir = tmp_dir / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        chrome_profile = tmp_dir / "chrome-profile"
        chrome_profile.mkdir(parents=True, exist_ok=True)
        event_log = tmp_dir / "events.jsonl"
        double_state_file = tmp_dir / "double_state.json"
        wrapper_py = tmp_dir / "controlled_observer_wrapper.py"
        wrapper_py.write_text(_WRAPPER_SOURCE, encoding="utf-8")
        chrome_log_path = tmp_dir / "chrome.log"

        server_proc: subprocess.Popen | None = None
        chrome_proc: subprocess.Popen | None = None
        cdp: _MinimalCDPClient | None = None

        def _set_double_state(phase: str, now_iso: str) -> None:
            double_state_file.write_text(
                json.dumps({"android_phase": phase, "now_iso": now_iso}),
                encoding="utf-8",
            )

        def _read_events() -> list[dict[str, Any]]:
            if not event_log.is_file():
                return []
            return [
                json.loads(line)
                for line in event_log.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]

        def _start_server(log_name: str) -> tuple[subprocess.Popen, str, dict[str, Any]]:
            env = {
                **os.environ,
                "PUMA_MAP_OFFLINE": "1",
                "PUMA_RUN_PHYSICAL_ACCEPTANCE": "0",
                "PUMA_RESEARCH_ROOT": str(research_root),
                "PUMA_OBS_E2E_REPO_ROOT": str(REPO_ROOT),
                "PUMA_OBS_E2E_EVENT_LOG": str(event_log),
                "PUMA_OBS_E2E_DOUBLE_STATE": str(double_state_file),
                "PUMA_OBS_E2E_IOS_ALIAS": SYNTH_IOS_ALIAS,
                "PUMA_OBS_E2E_IOS_UDID": SYNTH_IOS_UDID,
                "PUMA_OBS_E2E_IOS_COREDEVICE": SYNTH_IOS_COREDEVICE,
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

        def _switch_suite(mode: str) -> None:
            cdp.eval_js("document.querySelector('#suite-switcher-btn').click(); true;")
            _wait_until(
                lambda: cdp.eval_js(
                    f"Boolean(document.querySelector('#suite-switcher-pop [data-suite-mode=\"{mode}\"]'))"
                ),
                f"Suite switcher item '{mode}'",
                timeout=12.0,
            )
            cdp.eval_js(
                f"document.querySelector('#suite-switcher-pop [data-suite-mode=\"{mode}\"]').click(); true;"
            )

        def _set_viewport(width: int, height: int) -> None:
            cdp.call(
                "Emulation.setDeviceMetricsOverride",
                {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False},
            )
            time.sleep(0.2)

        def _check_dialog_fit(dialog_selector: str = "dialog.obs-dialog") -> dict[str, Any]:
            return cdp.eval_js(
                f"""(() => {{
                    const dlg = document.querySelector({json.dumps(dialog_selector)});
                    if (!dlg || !dlg.open) return {{ open: false }};
                    const dr = dlg.getBoundingClientRect();
                    const cancelBtn = dlg.querySelector('.obs-dlg-foot [data-obs-cancel]');
                    const submitBtn = dlg.querySelector('button[type="submit"]');
                    const cr = cancelBtn ? cancelBtn.getBoundingClientRect() : {{width: 0, height: 0, right: 0, bottom: 0}};
                    const sr = submitBtn ? submitBtn.getBoundingClientRect() : {{width: 0, height: 0, right: 0, bottom: 0}};
                    return {{
                        open: true,
                        viewport_w: window.innerWidth,
                        viewport_h: window.innerHeight,
                        doc_overflow_x: document.documentElement.scrollWidth > window.innerWidth + 2,
                        dialog_clipped_x: dr.right > window.innerWidth + 2 || dr.left < -1,
                        dialog_clipped_y: dr.bottom > window.innerHeight + 2 || dr.top < -1,
                        dialog_overflow_x: dlg.scrollWidth > dlg.clientWidth + 2,
                        cancel_visible: cr.width > 20 && cr.height > 18 && cr.right <= window.innerWidth + 1 && cr.bottom <= window.innerHeight + 1,
                        submit_visible: sr.width > 20 && sr.height > 18 && sr.right <= window.innerWidth + 1 && sr.bottom <= window.innerHeight + 1,
                        cancel_focused: Boolean(document.activeElement && document.activeElement.hasAttribute('data-obs-cancel')),
                    }};
                }})()"""
            )

        def _check_env_fit() -> dict[str, Any]:
            return cdp.eval_js(
                """(() => {
                    const pane = document.querySelector('#ov-env-pane');
                    const panel = document.querySelector('[data-obs-env-panel="1"]');
                    const header = document.querySelector('.ic-workbench-header');
                    if (!pane || !panel) return { present: false };
                    const cards = Array.from(panel.querySelectorAll('.obs-item, .obs-summary-card, .obs-env-toolbar'));
                    const clippedCards = cards.filter((el) => {
                        const r = el.getBoundingClientRect();
                        return r.width > 0 && r.right > window.innerWidth + 2;
                    }).length;
                    return {
                        present: true,
                        viewport_w: window.innerWidth,
                        viewport_h: window.innerHeight,
                        doc_overflow_x: document.documentElement.scrollWidth > window.innerWidth + 2,
                        header_overflow_x: header ? header.scrollWidth > header.clientWidth + 2 : false,
                        pane_overflow_x: pane.scrollWidth > pane.clientWidth + 2,
                        panel_overflow_x: panel.scrollWidth > panel.clientWidth + 2,
                        clipped_cards: clippedCards,
                    };
                })()"""
            )

        def _navigate_and_wait_boot(url: str) -> None:
            nav = cdp.call("Page.navigate", {"url": url})
            self.assertFalse(nav.get("errorText"), f"Navigation failed: {nav}")
            _wait_until(
                lambda: cdp.eval_js(
                    "Boolean(document.querySelector('#suite-switcher-btn') && document.querySelector('#about-btn'))"
                ),
                "Canvas UI boot",
                timeout=25.0,
            )

        def _open_journal_environment() -> None:
            _switch_suite("journal")
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('[data-ov-subview=\"environment\"]'))"),
                "Journal Environment subview tab",
                timeout=20.0,
            )
            cdp.eval_js("document.querySelector('[data-ov-subview=\"environment\"]').click(); true;")
            _wait_until(
                lambda: cdp.eval_js(
                    "Boolean(document.querySelector('#ov-env-pane') && !document.querySelector('#ov-env-pane').hidden "
                    "&& document.querySelector('[data-obs-env-panel=\"1\"]'))"
                ),
                "Journal Environment panel rendered",
                timeout=20.0,
            )
            time.sleep(0.25)

        try:
            # Initialise fresh native data-dir marker via server.py before seeding fixtures.
            init_proc, _init_url, _init_boot = _start_server("server_init.log")
            _terminate_proc(init_proc)
            _seed_baseline_data(data_dir)
            _set_double_state("v130", "2026-12-31T10:00:00.000+00:00")
            server_proc, base_url, bootstrap = _start_server("server_1.log")
            auth_headers = {"X-PUMA-Token": bootstrap["token"]}
            self.assertIs(bootstrap.get("preview"), False)
            self.assertIs((bootstrap.get("observer") or {}).get("checkpoints_enabled"), False)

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
            _set_viewport(1366, 768)
            _navigate_and_wait_boot(base_url)

            # ------------------------------------------------------------------
            # 1. Case 11: Feature disabled baseline parity
            # ------------------------------------------------------------------
            cdp.eval_js("document.querySelector('#about-btn').click(); true;")
            _wait_until(
                lambda: cdp.eval_js(
                    "Boolean(document.querySelector('[data-settings-card=\"observer\"] #settings-observer-checkpoints'))"
                ),
                "Settings Observer card loaded",
                timeout=12.0,
            )
            settings_off_state = cdp.eval_js(
                """(() => {
                    const card = document.querySelector('[data-settings-card="observer"]');
                    if (card) card.scrollIntoView({block: 'center'});
                    const chk = document.querySelector('#settings-observer-checkpoints');
                    const status = document.querySelector('#settings-observer-status');
                    return {
                        checked: Boolean(chk && chk.checked),
                        status_text: status ? status.innerText : '',
                        card_text: card ? card.innerText : '',
                    };
                })()"""
            )
            self.assertIs(settings_off_state["checked"], False)
            self.assertIn("Off by default", settings_off_state["status_text"])
            time.sleep(0.2)
            shot_settings_off = shot_dir / "observer_settings_off_1366x768.png"
            cdp.screenshot_png(shot_settings_off)
            cdp.eval_js("document.querySelector('#aux-dialog')?.close(); true;")

            _, journal_before = _http_json(base_url + "api/journal?limit=100", headers=auth_headers)
            summary_before = journal_before["summary"]
            self.assertEqual(summary_before["total"], 11)
            self.assertEqual(summary_before["manual"], 1)

            off_events = _read_events()
            self.assertEqual([e for e in off_events if e["kind"] == "observer_collect_checkpoint_called"], [])
            self.assertEqual([e for e in off_events if e["kind"] == "observer_android_adb_called"], [])
            self.assertEqual([e for e in off_events if e["kind"] == "observer_ios_collect_called"], [])
            self.assertEqual([e for e in off_events if e["kind"] == "adb_call_blocked"], [])

            # ------------------------------------------------------------------
            # 2. Record carrier SMS observation (between runs) from Device Manager
            # ------------------------------------------------------------------
            _switch_suite("farm")
            _wait_until(
                lambda: cdp.eval_js(
                    f"Boolean(document.querySelector('[data-fm-select-bench=\"{SYNTH_ANDROID_ID}\"]'))"
                ),
                "Synthetic Android phone visible in Device Manager",
                timeout=20.0,
            )
            cdp.eval_js(
                f"document.querySelector('[data-fm-select-bench=\"{SYNTH_ANDROID_ID}\"]').click(); true;"
            )
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('[data-fm-triage-tab=\"actions\"]'))"),
                "Actions tab in Device Manager inspector",
                timeout=12.0,
            )
            cdp.eval_js("document.querySelector('[data-fm-triage-tab=\"actions\"]').click(); true;")
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('[data-fm-record-obs]'))"),
                "Record observation button in Device Manager inspector",
                timeout=12.0,
            )
            cdp.eval_js("document.querySelector('[data-fm-record-obs]').click(); true;")
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('dialog.obs-dialog[open] #obs-rec-desc'))"),
                "Record external observation modal open",
                timeout=12.0,
            )
            cdp.eval_js(
                """(() => {
                    document.querySelector('#obs-rec-category').value = 'incoming_sms';
                    document.querySelector('#obs-rec-source').value = 'carrier_sms_banner';
                    document.querySelector('#obs-rec-recorder').value = 'Analyst A';
                    document.querySelector('#obs-rec-observed').value = '2026-12-31T09:01:05+01:00';
                    document.querySelector('#obs-rec-time-basis').value = 'reported_local';
                    document.querySelector('#obs-rec-desc').value = 'Unexpected carrier SMS banner received outside scenario.';
                    return true;
                })()"""
            )
            rec_fit_1366 = _check_dialog_fit()
            self.assertTrue(rec_fit_1366["open"])
            self.assertTrue(rec_fit_1366["cancel_focused"], "Cancel must hold default focus in Record modal")
            self.assertFalse(rec_fit_1366["doc_overflow_x"], f"Record modal doc overflow 1366: {rec_fit_1366}")
            self.assertFalse(rec_fit_1366["dialog_clipped_x"], f"Record modal X clip 1366: {rec_fit_1366}")
            self.assertFalse(rec_fit_1366["dialog_overflow_x"], f"Record modal X overflow 1366: {rec_fit_1366}")
            self.assertTrue(rec_fit_1366["cancel_visible"] and rec_fit_1366["submit_visible"], f"Record buttons clipped 1366: {rec_fit_1366}")
            shot_rec_1366 = shot_dir / "observer_record_modal_1366x768.png"
            cdp.screenshot_png(shot_rec_1366)

            _set_viewport(1280, 720)
            rec_fit_1280 = _check_dialog_fit()
            self.assertFalse(rec_fit_1280["doc_overflow_x"], f"Record modal doc overflow 1280: {rec_fit_1280}")
            self.assertFalse(rec_fit_1280["dialog_clipped_x"], f"Record modal X clip 1280: {rec_fit_1280}")
            self.assertFalse(rec_fit_1280["dialog_overflow_x"], f"Record modal X overflow 1280: {rec_fit_1280}")
            self.assertTrue(rec_fit_1280["cancel_visible"] and rec_fit_1280["submit_visible"], f"Record buttons clipped 1280: {rec_fit_1280}")
            shot_rec_1280 = shot_dir / "observer_record_modal_1280x720.png"
            cdp.screenshot_png(shot_rec_1280)

            _set_viewport(1366, 768)
            cdp.eval_js("document.querySelector('#obs-rec-submit').click(); true;")
            _wait_until(
                lambda: not cdp.eval_js("Boolean(document.querySelector('dialog.obs-dialog[open]'))"),
                "Record observation modal closed after save",
                timeout=15.0,
            )

            _, journal_after_obs = _http_json(base_url + "api/journal?limit=100", headers=auth_headers)
            summary_after_obs = journal_after_obs["summary"]
            self.assertEqual(summary_after_obs["total"], 11)
            self.assertEqual(summary_after_obs["manual"], 1)

            # ------------------------------------------------------------------
            # 3. Amend observation in Journal > Environment + server restart + reload
            # ------------------------------------------------------------------
            _open_journal_environment()
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('[data-obs-amend]'))"),
                "Carrier SMS observation card rendered with Amend button",
                timeout=15.0,
            )
            env_initial_text = cdp.eval_js("document.querySelector('[data-obs-env-panel=\"1\"]').innerText")
            self.assertIn("Unexpected carrier SMS banner received outside scenario.", env_initial_text)
            self.assertIn("+01:00", env_initial_text)
            self.assertIn("Between runs", env_initial_text)

            cdp.eval_js("document.querySelector('[data-obs-amend]').click(); true;")
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('dialog.obs-dialog[open] #obs-am-reason'))"),
                "Amend observation modal open",
                timeout=12.0,
            )
            amend_fit = _check_dialog_fit()
            self.assertTrue(amend_fit["cancel_focused"], "Cancel must hold default focus in Amend modal")
            cdp.eval_js(
                """(() => {
                    document.querySelector('#obs-am-desc').value = 'Unexpected carrier SMS banner received outside scenario (verified against handset screenshot).';
                    document.querySelector('#obs-am-reason').value = 'Added cross-check note after inspecting banner screenshot.';
                    return true;
                })()"""
            )
            cdp.eval_js("document.querySelector('#obs-am-submit').click(); true;")
            _wait_until(
                lambda: not cdp.eval_js("Boolean(document.querySelector('dialog.obs-dialog[open]'))"),
                "Amend modal closed after save",
                timeout=15.0,
            )
            _wait_until(
                lambda: "Revision history (2 versions)" in (
                    cdp.eval_js("document.querySelector('[data-obs-env-panel=\"1\"]')?.innerText || ''")
                ),
                "Revision history (2 versions) visible before restart",
                timeout=15.0,
            )

            # Restart server against the exact same data directory and reload UI.
            _terminate_proc(server_proc)
            server_proc = None
            server_proc, base_url, bootstrap = _start_server("server_2.log")
            auth_headers = {"X-PUMA-Token": bootstrap["token"]}
            _navigate_and_wait_boot(base_url)
            _open_journal_environment()
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('details.obs-rev-details'))"),
                "Revision history preserved after restart",
                timeout=15.0,
            )
            cdp.eval_js("document.querySelector('details.obs-rev-details').open = true; true;")
            env_after_restart = cdp.eval_js("document.querySelector('[data-obs-env-panel=\"1\"]').innerText")
            self.assertIn("Original (Rev 1)", env_after_restart)
            self.assertIn("Unexpected carrier SMS banner received outside scenario.", env_after_restart)
            self.assertIn("Current (Rev 2)", env_after_restart)
            self.assertIn("verified against handset screenshot", env_after_restart)
            self.assertIn("+01:00", env_after_restart)

            _, status_after_restart = _http_json(base_url + "api/observer/status", headers=auth_headers)
            self.assertIs((status_after_restart.get("ledger_verification") or {}).get("valid"), True)

            # ------------------------------------------------------------------
            # 4. Enable checkpoints, collect controlled Android/iOS checkpoints, review diff
            # ------------------------------------------------------------------
            cdp.eval_js("document.querySelector('#about-btn').click(); true;")
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('#settings-observer-checkpoints'))"),
                "Settings Observer toggle ready",
                timeout=12.0,
            )
            cdp.eval_js(
                """(() => {
                    const chk = document.querySelector('#settings-observer-checkpoints');
                    chk.click();
                    return true;
                })()"""
            )
            _wait_until(
                lambda: "Enabled." in (
                    cdp.eval_js("document.querySelector('#settings-observer-status')?.innerText || ''")
                ),
                "Observer checkpoints enabled in Settings",
                timeout=12.0,
            )
            cdp.eval_js("document.querySelector('#aux-dialog')?.close(); true;")

            # Briefly stop server to seed one overlapping Chrome action cleanly on disk.
            _terminate_proc(server_proc)
            server_proc = None
            chrome_entry_id = _seed_overlapping_chrome_action(data_dir)
            server_proc, base_url, bootstrap = _start_server("server_3.log")
            auth_headers = {"X-PUMA-Token": bootstrap["token"]}
            self.assertIs((bootstrap.get("observer") or {}).get("checkpoints_enabled"), True)

            # Phase 1: Android Chrome 130.0.6723.58 at 10:00:00Z
            _set_double_state("v130", "2026-12-31T10:00:00.000+00:00")
            _http_json(
                base_url + "api/observer/checkpoints/collect",
                method="POST",
                payload={
                    "device_id": SYNTH_ANDROID_ID,
                    "checkpoint_kind": "explicit_refresh",
                    "target_apps": ["com.android.chrome"],
                },
                headers=auth_headers,
            )
            # Phase 2: Android Chrome intermediate failed check at 10:02:30Z
            _set_double_state("fail", "2026-12-31T10:02:30.000+00:00")
            _http_json(
                base_url + "api/observer/checkpoints/collect",
                method="POST",
                payload={
                    "device_id": SYNTH_ANDROID_ID,
                    "checkpoint_kind": "explicit_refresh",
                    "target_apps": ["com.android.chrome"],
                },
                headers=auth_headers,
            )
            # Phase 3: Android Chrome 131.0.6778.39 at 10:05:00Z
            _set_double_state("v131", "2026-12-31T10:05:00.000+00:00")
            _http_json(
                base_url + "api/observer/checkpoints/collect",
                method="POST",
                payload={
                    "device_id": SYNTH_ANDROID_ID,
                    "checkpoint_kind": "explicit_refresh",
                    "target_apps": ["com.android.chrome"],
                },
                headers=auth_headers,
            )
            # iOS third-party WhatsApp unsupported check at 10:06:00Z
            _set_double_state("v131", "2026-12-31T10:06:00.000+00:00")
            _http_json(
                base_url + "api/observer/checkpoints/collect",
                method="POST",
                payload={
                    "device_id": SYNTH_IOS_ID,
                    "checkpoint_kind": "explicit_refresh",
                    "target_apps": [{"app_id": "ios_whatsapp", "package": "net.whatsapp.WhatsApp"}],
                },
                headers=auth_headers,
            )

            _navigate_and_wait_boot(base_url)
            _open_journal_environment()
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('[data-obs-review-diff]'))"),
                "Version diff card rendered in Environment tab",
                timeout=15.0,
            )
            # Expand both device detail cards so iOS unsupported check is visible too.
            cdp.eval_js(
                "document.querySelectorAll('details.obs-dev-card').forEach((d) => { d.open = true; }); "
                "document.querySelectorAll('details.obs-rev-details').forEach((d) => { d.open = true; }); true;"
            )
            time.sleep(0.2)

            env_full_text = cdp.eval_js("document.querySelector('[data-obs-env-panel=\"1\"]').innerText")
            for expected_tok in (
                "130.0.6723.58",
                "131.0.6778.39",
                "Observed difference only",
                "Equal endpoints do not prove uninterrupted stability",
                "Intermediate failures: 1",
                "third_party_ios_requires_session",
                "unsupported",
                "failed",
                "Observer ledger valid",
            ):
                self.assertIn(expected_tok, env_full_text, f"Missing '{expected_tok}' in Environment panel")

            jump_ids = cdp.eval_js(
                "Array.from(document.querySelectorAll('[data-obs-jump-entry]')).map((el) => el.dataset.obsJumpEntry)"
            )
            self.assertIn(chrome_entry_id, jump_ids, f"Expected overlapping Chrome entry {chrome_entry_id} in {jump_ids}")

            env_fit_1366 = _check_env_fit()
            self.assertTrue(env_fit_1366["present"])
            self.assertFalse(env_fit_1366["doc_overflow_x"], f"Environment doc overflow 1366: {env_fit_1366}")
            self.assertFalse(env_fit_1366["header_overflow_x"], f"Header overflow 1366: {env_fit_1366}")
            self.assertFalse(env_fit_1366["pane_overflow_x"], f"Environment pane overflow 1366: {env_fit_1366}")
            self.assertFalse(env_fit_1366["panel_overflow_x"], f"Environment panel overflow 1366: {env_fit_1366}")
            self.assertEqual(env_fit_1366["clipped_cards"], 0, f"Clipped Environment cards 1366: {env_fit_1366}")
            shot_env_1366 = shot_dir / "observer_environment_tab_1366x768.png"
            cdp.screenshot_png(shot_env_1366)

            _set_viewport(1280, 720)
            env_fit_1280 = _check_env_fit()
            self.assertFalse(env_fit_1280["doc_overflow_x"], f"Environment doc overflow 1280: {env_fit_1280}")
            self.assertFalse(env_fit_1280["header_overflow_x"], f"Header overflow 1280: {env_fit_1280}")
            self.assertFalse(env_fit_1280["pane_overflow_x"], f"Environment pane overflow 1280: {env_fit_1280}")
            self.assertFalse(env_fit_1280["panel_overflow_x"], f"Environment panel overflow 1280: {env_fit_1280}")
            self.assertEqual(env_fit_1280["clipped_cards"], 0, f"Clipped Environment cards 1280: {env_fit_1280}")
            shot_env_1280 = shot_dir / "observer_environment_tab_1280x720.png"
            cdp.screenshot_png(shot_env_1280)

            # Record append-only practitioner review decision via [data-obs-review-diff].
            _set_viewport(1366, 768)
            cdp.eval_js("document.querySelector('[data-obs-review-diff]').click(); true;")
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('dialog.obs-dialog[open] #obs-rv-disp'))"),
                "Review modal open",
                timeout=12.0,
            )
            cdp.eval_js(
                """(() => {
                    document.querySelector('#obs-rv-disp').value = 'repeat_test';
                    document.querySelector('#obs-rv-reviewer').value = 'Analyst A';
                    document.querySelector('#obs-rv-rationale').value = 'Chrome version differed across the overlapping action interval; repeat test on controlled build.';
                    return true;
                })()"""
            )
            rev_fit = _check_dialog_fit()
            self.assertTrue(rev_fit["open"])
            self.assertTrue(rev_fit["cancel_focused"], "Cancel must hold default focus in Review modal")
            self.assertFalse(rev_fit["dialog_clipped_x"], f"Review modal clipped X: {rev_fit}")
            self.assertFalse(rev_fit["dialog_overflow_x"], f"Review modal overflow X: {rev_fit}")
            self.assertTrue(rev_fit["cancel_visible"] and rev_fit["submit_visible"], f"Review buttons clipped: {rev_fit}")
            shot_rev_1366 = shot_dir / "observer_review_modal_1366x768.png"
            cdp.screenshot_png(shot_rev_1366)

            cdp.eval_js("document.querySelector('#obs-rv-submit').click(); true;")
            _wait_until(
                lambda: not cdp.eval_js("Boolean(document.querySelector('dialog.obs-dialog[open]'))"),
                "Review modal closed after save",
                timeout=15.0,
            )
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('[data-obs-review-id]'))"),
                "Recorded review card visible in Environment tab",
                timeout=15.0,
            )
            env_after_review = cdp.eval_js("document.querySelector('[data-obs-env-panel=\"1\"]').innerText")
            self.assertIn("Repeat test", env_after_review)
            self.assertIn("Chrome version differed across the overlapping action interval", env_after_review)

            # ------------------------------------------------------------------
            # 5. Companion export via UI button + journal manifest check + hygiene checks
            # ------------------------------------------------------------------
            cdp.eval_js(
                """(() => {
                    window.__obsExportProbe = { done: false, status: 0, contentType: '', b64: '', filename: '' };
                    const origFetch = window.fetch;
                    window.fetch = async function(...args) {
                        const url = String(args[0] || '');
                        const resp = await origFetch.apply(this, args);
                        if (url.includes('/api/observer/export')) {
                            const clone = resp.clone();
                            const buf = await clone.arrayBuffer();
                            const bytes = new Uint8Array(buf);
                            let bin = '';
                            for (let i = 0; i < bytes.length; i += 0x8000) {
                                bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
                            }
                            window.__obsExportProbe = {
                                done: true,
                                status: resp.status,
                                contentType: resp.headers.get('Content-Type') || '',
                                disposition: resp.headers.get('Content-Disposition') || '',
                                b64: btoa(bin),
                            };
                            window.fetch = origFetch;
                        }
                        return resp;
                    };
                    document.querySelector('[data-obs-env-export]').click();
                    return true;
                })()"""
            )
            export_probe = _wait_until(
                lambda: (lambda p: p if p and p.get("done") else None)(
                    cdp.eval_js("window.__obsExportProbe")
                ),
                "Companion export button POST /api/observer/export completed",
                timeout=20.0,
            )
            self.assertEqual(export_probe["status"], 200)
            self.assertIn("application/zip", export_probe["contentType"])
            zip_bytes = base64.b64decode(export_probe["b64"])
            expected_members = {
                "environment-observations.jsonl",
                "observer-checkpoints.jsonl",
                "observer-analysis.json",
                "observer-reviews.jsonl",
                "environment-manifest.json",
                "SHA256SUMS.txt",
            }
            with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
                names = set(zf.namelist())
                self.assertTrue(expected_members.issubset(names), f"Unexpected ZIP members: {sorted(names)}")
                sha_lines = zf.read("SHA256SUMS.txt").decode("utf-8").splitlines()
                sha_map: dict[str, str] = {}
                for line in sha_lines:
                    if not line.strip():
                        continue
                    digest, _, fname = line.partition("  ")
                    sha_map[fname.strip()] = digest.strip().lower()
                self.assertEqual(set(sha_map.keys()), expected_members - {"SHA256SUMS.txt"})
                for fname, expected_digest in sha_map.items():
                    actual_digest = hashlib.sha256(zf.read(fname)).hexdigest().lower()
                    self.assertEqual(actual_digest, expected_digest, f"SHA-256 mismatch for {fname}")

                obs_jsonl = zf.read("environment-observations.jsonl").decode("utf-8")
                chk_jsonl = zf.read("observer-checkpoints.jsonl").decode("utf-8")
                rev_jsonl = zf.read("observer-reviews.jsonl").decode("utf-8")
                ana_json = zf.read("observer-analysis.json").decode("utf-8")
                man_json = zf.read("environment-manifest.json").decode("utf-8")

            self.assertIn("+01:00", obs_jsonl)
            self.assertIn("carrier_sms_banner", obs_jsonl)
            self.assertIn("third_party_ios_requires_session", chk_jsonl)
            self.assertIn("repeat_test", rev_jsonl)
            self.assertIn("130.0.6723.58", ana_json)
            self.assertIn("131.0.6778.39", ana_json)

            combined_exports = "\n".join((obs_jsonl, chk_jsonl, rev_jsonl, ana_json, man_json))
            self.assertNotIn(SYNTH_ANDROID_SERIAL, combined_exports)
            self.assertNotIn(SYNTH_IOS_UDID, combined_exports)
            private_re = re.compile(
                r"(?:C:\\Users\\|C:\\Dev\\Canvas-|Team\s*ID\s*[:=]\s*[A-Z0-9]{10})",
                re.IGNORECASE,
            )
            self.assertIsNone(private_re.search(combined_exports))

            # Verify journal_bundle manifest excludes carrier SMS from summary counts.
            _, _, manifest_bytes = _http_bytes(
                base_url + "api/journal/export",
                method="POST",
                payload={"scope": "all_phones", "formats": ["manifest"], "tz_name": "Europe/London"},
                headers=auth_headers,
            )
            manifest_obj = json.loads(manifest_bytes.decode("utf-8"))
            # 10 baseline scripted + 1 genuine manual + 1 overlapping Chrome scripted = 12 total, 1 manual.
            self.assertEqual(manifest_obj["summary"]["total"], 12)
            self.assertEqual(manifest_obj["summary"]["manual"], 1)
            self.assertIn("environmental_observations", manifest_obj)
            self.assertGreaterEqual(manifest_obj["environmental_observations"]["observation_count"], 1)
            self.assertGreaterEqual(manifest_obj["environmental_observations"]["checkpoint_count"], 1)
            self.assertGreaterEqual(manifest_obj["environmental_observations"]["review_count"], 1)

            # Check zero unexpected console or page errors and zero real ADB calls.
            all_events = _read_events()
            adb_sub = [e for e in all_events if e["kind"] == "adb_call_blocked"]
            self.assertEqual(adb_sub, [], f"Unexpected ADB subprocess calls: {adb_sub}")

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

            # Stop server and verify observer ledger offline as well.
            _terminate_proc(server_proc)
            server_proc = None
            offline_ledger = _verify_ledger_offline(data_dir)
            self.assertIs(offline_ledger["valid"], True, f"Offline ledger invalid: {offline_ledger}")

            shot_paths = (
                shot_settings_off,
                shot_rec_1366,
                shot_rec_1280,
                shot_env_1366,
                shot_env_1280,
                shot_rev_1366,
            )
            shots_meta = []
            for p in shot_paths:
                raw = p.read_bytes()
                shots_meta.append({
                    "filename": p.name,
                    "bytes": len(raw),
                    "sha256": hashlib.sha256(raw).hexdigest(),
                })

            evidence = {
                "suite": "operation_observer",
                "mode": "controlled_test_doubles",
                "hardware_tested": False,
                "baseline_summary_before_sms": {
                    "total": summary_before["total"],
                    "manual": summary_before["manual"],
                },
                "summary_after_sms_between_runs": {
                    "total": summary_after_obs["total"],
                    "manual": summary_after_obs["manual"],
                },
                "manifest_summary_final": {
                    "total": manifest_obj["summary"]["total"],
                    "manual": manifest_obj["summary"]["manual"],
                },
                "off_state_calls": {
                    "observer_collect_checkpoint_called": len([e for e in off_events if e["kind"] == "observer_collect_checkpoint_called"]),
                    "observer_android_adb_called": len([e for e in off_events if e["kind"] == "observer_android_adb_called"]),
                    "observer_ios_collect_called": len([e for e in off_events if e["kind"] == "observer_ios_collect_called"]),
                    "adb_call_blocked": len([e for e in off_events if e["kind"] == "adb_call_blocked"]),
                    "adb_pywrapper_import_probe_blocked": len([e for e in off_events if e["kind"] == "adb_pywrapper_import_probe_blocked"]),
                },
                "total_adb_subprocess_blocked": len(adb_sub),
                "total_adb_pywrapper_import_probes_blocked": len([e for e in all_events if e["kind"] == "adb_pywrapper_import_probe_blocked"]),
                "restart_revision_persistence_verified": True,
                "checkpoint_enabled_restart_persistence_verified": True,
                "fit_checks": {
                    "record_modal_1366x768": rec_fit_1366,
                    "record_modal_1280x720": rec_fit_1280,
                    "environment_tab_1366x768": env_fit_1366,
                    "environment_tab_1280x720": env_fit_1280,
                    "review_modal_1366x768": rev_fit,
                },
                "companion_zip_members": sorted(expected_members),
                "offline_ledger_verification": {
                    "valid": offline_ledger["valid"],
                    "entry_count": offline_ledger["entry_count"],
                    "checked_rows": offline_ledger["checked_rows"],
                },
                "console_errors": console_errors,
                "ignored_favicon_404": ignored_favicon,
                "page_exceptions": page_exceptions,
                "screenshots": shots_meta,
            }
            (shot_dir / "observer_e2e_evidence.json").write_text(
                json.dumps(evidence, indent=2), encoding="utf-8"
            )
        finally:
            if cdp is not None:
                cdp.close()
            _terminate_proc(chrome_proc)
            _terminate_proc(server_proc)
            time.sleep(0.3)
            tmp_root.cleanup()


if __name__ == "__main__":
    unittest.main()
