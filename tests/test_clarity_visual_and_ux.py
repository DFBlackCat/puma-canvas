"""Headless Chrome CDP visual and UX audit test for Operation CLARITY (0.9.0-rc.6).

Drives Google Chrome directly via loopback RFC 6455 CDP WebSockets (stdlib only,
no Playwright dependency) against a live loopback ``server.py`` instance backed
by a temporary data directory and the read-only pinned ``puma`` checkout.

Environment variables:
- ``PUMA_RESEARCH_ROOT``: optional path to a staged pinned ``puma`` checkout.
  When unset or invalid, the test skips cleanly.
- ``PUMA_CLARITY_SCREENSHOT_DIR``: optional output directory for captured PNGs.
  When unset, screenshots are written into a temporary directory and cleaned up
  in ``finally:``.
"""

from __future__ import annotations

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
import time
from typing import Any
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

DEFAULT_CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")

SYNTH_ANDROID_ID = "dev-clarity-android"
SYNTH_ANDROID_SERIAL = "SYNTH-CLARITY-A-0001"
SYNTH_ANDROID_ALIAS = "Pixel 8 Pro Lab Primary Test Handset A"
SYNTH_IOS_ID = "dev-clarity-ios"
SYNTH_IOS_UDID = "00008110-0000000000000066"
SYNTH_IOS_ALIAS = "Alex Persona iPhone 15"
CLARITY_SCENARIO_ID = "clarity-lanes-scn"

VIEWPORTS: tuple[tuple[int, int], ...] = (
    (1280, 720),
    (1366, 768),
    (1440, 900),
    (1920, 1080),
    (2560, 1440),
)

_WRAPPER_SOURCE = r'''"""Controlled loopback server wrapper for Operation CLARITY Chrome E2E."""
from __future__ import annotations

import os
import sys

repo_root = os.environ["PUMA_CLARITY_E2E_REPO_ROOT"]
if repo_root not in sys.path:
    sys.path.insert(0, repo_root)

import server
import workbench as wb


def _blocked_adb(*args, **kwargs):
    raise FileNotFoundError("adb blocked in Operation CLARITY browser E2E")


wb._adb = _blocked_adb  # type: ignore[assignment]
wb.appium_health = lambda endpoint=None: {  # type: ignore[assignment]
    "reachable": False,
    "ready": False,
    "version": "",
    "checked": "2027-01-01T00:00:00Z",
    "url": str(endpoint or "http://127.0.0.1:4723"),
    "message": "CONTROLLED_TEST_DOUBLE Appium offline",
}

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
    if not env:
        return None
    root = Path(env)
    if (root / "puma" / ".git").exists() and (root / "docs" / "puma_app_capabilities.json").is_file():
        return root
    return None


def _http_json(url: str, timeout: float = 15.0) -> tuple[int, Any]:
    req = Request(url, method="GET")
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw) if raw.strip() else None
    except HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {err.code} for GET {url}: {raw}") from err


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


def _relative_luminance(rgb_css: str) -> float:
    m = re.match(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)", str(rgb_css or "").strip())
    if not m:
        raise ValueError(f"Unparseable CSS colour: {rgb_css!r}")

    def _chan(val: int) -> float:
        c = val / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = int(m.group(1)), int(m.group(2)), int(m.group(3))
    return 0.2126 * _chan(r) + 0.7152 * _chan(g) + 0.0722 * _chan(b)


class _MinimalCDPClient:
    """Minimal RFC 6455 loopback WebSocket CDP client using stdlib only."""

    def __init__(self, ws_url: str, timeout: float = 25.0) -> None:
        if not ws_url.startswith("ws://"):
            raise ValueError(f"Only ws:// loopback CDP URLs supported: {ws_url}")
        host_port, _, path = ws_url[5:].partition("/")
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
            {"expression": expression, "returnByValue": True, "awaitPromise": await_promise},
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


def _seed_clarity_data(data_dir: Path) -> dict[str, str]:
    """Seed realistic devices, multi-lane Build scenario, Journal entries, and observation."""
    import journal_store
    import scenario_engine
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
                    "2027-01-01T00:00:00Z",
                    json.dumps({
                        "platform": "android",
                        "os_version": "15",
                        "model": "Pixel 8 Pro",
                        "manufacturer": "Google",
                        "active_epoch_id": "ep-clarity-a1",
                        "device_origin": "physical",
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
                    "2027-01-01T00:00:00Z",
                    json.dumps({
                        "platform": "ios",
                        "ios_platform": "iOS",
                        "os_version": "18.2",
                        "model": "iPhone 15",
                        "manufacturer": "Apple",
                        "udid": SYNTH_IOS_UDID,
                        "active_epoch_id": "ep-clarity-i1",
                        "device_origin": "physical",
                        "is_synthetic": False,
                        "state": "device",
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
            "model": "Pixel 8 Pro",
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
            "model": "iPhone 15",
            "connection_type": "USB",
            "details": {"os_version": "18.2", "udid": SYNTH_IOS_UDID},
        })

        scenario_engine.save_scenario({
            "id": CLARITY_SCENARIO_ID,
            "name": "Clarity Multi-Lane Verification",
            "seed": 42,
            "nodes": [
                {
                    "id": "n-oc-1",
                    "app_id": "open_camera",
                    "action_id": "take_picture",
                    "label": "Open Camera photo",
                    "device_id": SYNTH_ANDROID_ID,
                    "x": 220,
                    "y": 90,
                    "inputs": {"zoom_amount": 0.5, "front_camera": False},
                },
                {
                    "id": "n-rt-1",
                    "app_id": "device_location",
                    "action_id": "start_route_with_queries",
                    "label": "Android simulated route",
                    "device_id": SYNTH_ANDROID_ID,
                    "x": 540,
                    "y": 90,
                    "inputs": {
                        "origin_query": "Leicester railway station",
                        "destination_query": "Warwick Castle",
                        "speed": 35,
                    },
                },
                {
                    "id": "n-ios-1",
                    "app_id": "ios_apple_maps",
                    "action_id": "start_route",
                    "label": "Apple Maps route",
                    "device_id": SYNTH_IOS_ID,
                    "x": 220,
                    "y": 310,
                    "inputs": {
                        "origin": "Oxford Circus",
                        "destination": "Waterloo",
                        "transport_type": "CAR",
                        "speed": 25,
                    },
                },
                {
                    "id": "n-role-1",
                    "app_id": "open_camera",
                    "action_id": "take_picture",
                    "label": "Unassigned lane capture",
                    "device_id": "role:phone-c",
                    "x": 220,
                    "y": 530,
                    "inputs": {"zoom_amount": 0.0},
                },
            ],
            "edges": [
                {"id": "e-1", "from": "n-oc-1", "to": "n-rt-1", "condition": "always"},
            ],
        })

        e_failed = journal_store.record_automated_action(
            scenario_run_id="srun-clarity-ui",
            run_id="run-clarity-fail",
            node_id="n-rt-1",
            device_id=SYNTH_ANDROID_ID,
            device_label=SYNTH_ANDROID_ALIAS,
            device_epoch_id="ep-clarity-a1",
            device_platform="android",
            scenario_id=CLARITY_SCENARIO_ID,
            scenario_name="Clarity Multi-Lane Verification",
            app_id="device_location",
            app_name="Location & Route (Android)",
            action_id="start_route_with_queries",
            action_label="Start route with queries",
            intended_activity="Simulated route interrupted before location reset confirmation",
            started_at="2027-01-01T00:01:00Z",
            finished_at="2027-01-01T00:01:28Z",
            state="failed",
            execution_outcome="error",
            exit_code=1,
            error=(
                "Route simulator worker process exited unexpectedly before reset_location "
                "could confirm coordinate restoration on the target handset. Check device "
                "location provider state manually before running the next scenario."
            ),
            simulated_location=True,
            location_provenance={
                "planned_source": "osrm_query_route",
                "physical_travel_claim": False,
                "worker_pid": 5100,
                "cleanup_evidence": {
                    "route_active_at_end": True,
                    "route_stopped": False,
                    "location_reset_attempted": False,
                    "location_reset_confirmed": False,
                    "residual_location_state_possible": True,
                    "driver_quit_returned": False,
                    "error": "worker_exited_before_cleanup_confirmation",
                },
            },
            residual_location_state_possible=True,
            source_key="clarity:e2e:failed",
        )

        e_passed_loc = journal_store.record_automated_action(
            scenario_run_id="srun-clarity-ui",
            run_id="run-clarity-loc-ok",
            node_id="n-rt-1",
            device_id=SYNTH_ANDROID_ID,
            device_label=SYNTH_ANDROID_ALIAS,
            device_epoch_id="ep-clarity-a1",
            device_platform="android",
            scenario_id=CLARITY_SCENARIO_ID,
            scenario_name="Clarity Multi-Lane Verification",
            app_id="device_location",
            app_name="Location & Route (Android)",
            action_id="start_route_with_queries",
            action_label="Start route with queries",
            intended_activity="Simulated route clean stop verified",
            started_at="2027-01-01T00:02:00Z",
            finished_at="2027-01-01T00:02:45Z",
            state="passed",
            execution_outcome="returned",
            exit_code=0,
            simulated_location=True,
            location_provenance={
                "planned_source": "osrm_query_route",
                "physical_travel_claim": False,
                "worker_pid": 5101,
                "cleanup_evidence": {
                    "route_active_at_end": False,
                    "route_stopped": True,
                    "location_reset_attempted": True,
                    "location_reset_confirmed": True,
                    "residual_location_state_possible": False,
                    "driver_quit_returned": True,
                },
            },
            source_key="clarity:e2e:loc_ok",
        )

        e_camera = journal_store.record_automated_action(
            scenario_run_id="srun-clarity-ui",
            run_id="run-clarity-cam",
            node_id="n-oc-1",
            device_id=SYNTH_ANDROID_ID,
            device_label=SYNTH_ANDROID_ALIAS,
            device_epoch_id="ep-clarity-a1",
            device_platform="android",
            scenario_id=CLARITY_SCENARIO_ID,
            scenario_name="Clarity Multi-Lane Verification",
            app_id="open_camera",
            app_name="Open Camera",
            action_id="take_picture",
            action_label="Take picture",
            intended_activity="Capture rear camera reference frame at 0.5 zoom fraction",
            parameters={"zoom_amount": 0.5, "front_camera": False},
            started_at="2027-01-01T00:03:00Z",
            finished_at="2027-01-01T00:03:09Z",
            state="passed",
            execution_outcome="returned",
            exit_code=0,
            source_key="clarity:e2e:camera",
        )

        e_noted = journal_store.record_automated_action(
            scenario_run_id="srun-clarity-ui",
            run_id="run-clarity-noted",
            node_id="n-oc-1",
            device_id=SYNTH_IOS_ID,
            device_label=SYNTH_IOS_ALIAS,
            device_epoch_id="ep-clarity-i1",
            device_platform="ios",
            scenario_id=CLARITY_SCENARIO_ID,
            scenario_name="Clarity Multi-Lane Verification",
            app_id="ios_apple_maps",
            app_name="Apple Maps (iOS)",
            action_id="start_route",
            action_label="Start route",
            intended_activity="Apple Maps simulated car route check",
            started_at="2027-01-01T00:04:00Z",
            finished_at="2027-01-01T00:04:22Z",
            state="passed",
            execution_outcome="returned",
            exit_code=0,
            source_key="clarity:e2e:noted",
        )
        journal_store.set_practitioner_outcome(
            e_noted["id"],
            {
                "practitioner_outcome": "confirmed",
                "practitioner_note": "Verified simulated route label and frame alignment on test handset.",
                "reason": "Seeded existing practitioner note for auto-expand verification",
            },
        )

        obs = observer_store.record_observation(
            {
                "device_id": SYNTH_ANDROID_ID,
                "device_label": SYNTH_ANDROID_ALIAS,
                "device_platform": "android",
                "category": "incoming_sms",
                "event_source": "carrier_sms_banner",
                "recorder_type": "practitioner",
                "recorder_name": "Lab Operator",
                "observed_at_utc": "2027-01-01T00:01:12Z",
                "occurred_start_utc": "2027-01-01T00:01:10Z",
                "time_basis": "exact_host_clock",
                "summary": "Unexpected carrier network maintenance SMS banner appeared during route check.",
                "details": {"channel": "carrier_broadcast", "dismissed_by_operator": True},
            },
            source_key="clarity:e2e:obs-sms",
        )

        return {
            "failed_id": e_failed["id"],
            "passed_loc_id": e_passed_loc["id"],
            "camera_id": e_camera["id"],
            "noted_id": e_noted["id"],
            "obs_id": obs["id"],
        }
    finally:
        wb.DATA = prev_data
        wb.PREVIEW_ONLY = prev_preview


class TestClarityVisualAndUX(unittest.TestCase):
    def test_clarity_multi_viewport_theme_and_ux_audit(self) -> None:
        chrome_path = _find_chrome_path()
        if chrome_path is None:
            self.skipTest("Google Chrome binary not installed on this host.")
        research_root = _find_staged_research()
        if research_root is None:
            self.skipTest("PUMA_RESEARCH_ROOT unset or missing pinned puma checkout.")

        shot_env = os.environ.get("PUMA_CLARITY_SCREENSHOT_DIR", "").strip()
        shot_tmp: tempfile.TemporaryDirectory[str] | None = None
        if shot_env:
            shot_dir = Path(shot_env)
            shot_dir.mkdir(parents=True, exist_ok=True)
        else:
            shot_tmp = tempfile.TemporaryDirectory(prefix="puma-clarity-shots-")
            shot_dir = Path(shot_tmp.name)

        tmp_root = tempfile.TemporaryDirectory(prefix="puma-clarity-e2e-")
        tmp_dir = Path(tmp_root.name)
        data_dir = tmp_dir / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        chrome_profile = tmp_dir / "chrome-profile"
        chrome_profile.mkdir(parents=True, exist_ok=True)
        wrapper_py = tmp_dir / "controlled_clarity_wrapper.py"
        wrapper_py.write_text(_WRAPPER_SOURCE, encoding="utf-8")
        chrome_log_path = tmp_dir / "chrome.log"

        server_proc: subprocess.Popen | None = None
        chrome_proc: subprocess.Popen | None = None
        cdp: _MinimalCDPClient | None = None

        def _start_server(log_name: str) -> tuple[subprocess.Popen, str]:
            env = {
                **os.environ,
                "PUMA_MAP_OFFLINE": "1",
                "PUMA_RUN_PHYSICAL_ACCEPTANCE": "0",
                "PUMA_RESEARCH_ROOT": str(research_root),
                "PUMA_CLARITY_E2E_REPO_ROOT": str(REPO_ROOT),
                "PYTHONUNBUFFERED": "1",
            }
            cur_log = tmp_dir / log_name
            srv_fh = cur_log.open("wb")
            proc = subprocess.Popen(
                [sys.executable, "-X", "utf8", str(wrapper_py), "--port", "0", "--data-dir", str(data_dir), "--no-browser"],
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
                    txt = cur_log.read_text(encoding="utf-8", errors="replace") if cur_log.is_file() else ""
                    matches = re.findall(r"http://127\.0\.0\.1:(\d+)/", txt)
                    return f"http://127.0.0.1:{matches[-1]}/" if matches else ""

                url = _wait_until(_read_url, "server loopback URL", timeout=30.0)
                _http_json(url + "api/bootstrap")
                return proc, url
            except Exception:
                _terminate_proc(proc)
                raise

        def _set_viewport(width: int, height: int, scale: float = 1.0) -> None:
            cdp.call(
                "Emulation.setDeviceMetricsOverride",
                {"width": width, "height": height, "deviceScaleFactor": scale, "mobile": False},
            )
            time.sleep(0.2)

        def _set_theme(mode: str) -> None:
            cdp.eval_js(
                f"""(() => {{
                    const m = {json.dumps(mode)};
                    localStorage.setItem('puma.appearance.v1', m);
                    document.documentElement.dataset.theme = m;
                    document.documentElement.dataset.appearance = m;
                    const app = document.getElementById('app');
                    if (app) {{ app.dataset.theme = m; app.dataset.appearance = m; }}
                    const map = {{
                        'home-workspace': 'homeTheme',
                        'farm-workspace': 'farmTheme',
                        'library-workspace': 'libraryTheme',
                        'journal-workspace': 'journalTheme',
                    }};
                    for (const [id, attr] of Object.entries(map)) {{
                        const el = document.getElementById(id);
                        if (el) el.dataset[attr] = m;
                    }}
                    window.dispatchEvent(new CustomEvent('puma:appearance-changed', {{ detail: {{ appearance: m, effective: m }} }}));
                    return true;
                }})()"""
            )
            time.sleep(0.25)

        def _switch_workspace(mode: str) -> None:
            cdp.eval_js(
                """(() => {
                    const btn = document.querySelector('#suite-switcher-btn');
                    if (btn) btn.click();
                    return true;
                })()"""
            )
            _wait_until(
                lambda: cdp.eval_js(f"Boolean(document.querySelector('#suite-switcher-pop [data-suite-mode={json.dumps(mode)}]'))"),
                f"suite switcher option {mode}",
                timeout=10.0,
            )
            cdp.eval_js(f"document.querySelector('#suite-switcher-pop [data-suite-mode={json.dumps(mode)}]').click(); true;")
            time.sleep(0.35)

        def _open_seeded_scenario() -> None:
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('#load-btn') && !document.querySelector('#load-btn').disabled)"),
                "Open menu enabled",
                timeout=20.0,
            )
            cdp.eval_js("document.querySelector('#load-btn').click(); true;")
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('#load-list button, #load-list [role=\"menuitem\"]'))"),
                "Seeded scenario item listed in Open menu",
                timeout=10.0,
            )
            cdp.eval_js(
                """(() => {
                    const items = Array.from(document.querySelectorAll('#load-list button, #load-list [role="menuitem"]'));
                    const match = items.find((el) => (el.textContent || '').includes('Clarity Multi-Lane Verification')) || items[0];
                    if (!match) throw new Error('Seeded scenario button missing');
                    match.click();
                    return true;
                })()"""
            )
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('.ic-node[data-node-id=\"n-oc-1\"]'))"),
                "Seeded Build scenario nodes loaded",
                timeout=20.0,
            )
            time.sleep(0.3)

        def _open_node_editor(node_id: str) -> None:
            cdp.eval_js(
                f"""(() => {{
                    const el = document.querySelector('.ic-node[data-node-id={json.dumps(node_id)}]');
                    if (!el) throw new Error('Node element missing: ' + {json.dumps(node_id)});
                    el.dispatchEvent(new MouseEvent('dblclick', {{ bubbles: true, cancelable: true }}));
                    return true;
                }})()"""
            )
            _wait_until(
                lambda: cdp.eval_js(
                    f"""(() => {{
                        const f = document.querySelector('#node-config-form');
                        return Boolean(f && f.dataset.nodeId === {json.dumps(node_id)});
                    }})()"""
                ),
                f"node editor opened for {node_id}",
                timeout=10.0,
            )
            time.sleep(0.2)

        def _close_node_editor() -> None:
            cdp.eval_js(
                """(() => {
                    const btn = document.querySelector('#node-card-close');
                    if (btn) btn.click();
                    return true;
                })()"""
            )
            time.sleep(0.2)

        def _check_inspector_layout(label: str) -> dict[str, Any]:
            info = cdp.eval_js(
                """(() => {
                    const pane = document.querySelector('#ov-inspector-pane');
                    if (!pane || pane.hidden) return { visible: false };
                    const head = pane.querySelector('.ov-insp-head');
                    const body = pane.querySelector('.ov-insp-body');
                    const footer = pane.querySelector('.ov-insp-footer');
                    const rHead = head ? head.getBoundingClientRect() : null;
                    const rBody = body ? body.getBoundingClientRect() : null;
                    const rFoot = footer ? footer.getBoundingClientRect() : null;
                    const overlaps = (a, b) => {
                        if (!a || !b || a.width <= 0 || b.width <= 0 || a.height <= 0 || b.height <= 0) return false;
                        return a.left < b.right - 1 && a.right > b.left + 1 && a.top < b.bottom - 1 && a.bottom > b.top + 1;
                    };
                    const kvOverlaps = [];
                    for (const row of pane.querySelectorAll('.ov-kv-row')) {
                        const style = getComputedStyle(row);
                        if (style.display === 'none' || style.visibility === 'hidden') continue;
                        const k = row.querySelector('.ov-kv-key');
                        const v = row.querySelector('.ov-kv-val');
                        if (!k || !v) continue;
                        const rk = k.getBoundingClientRect();
                        const rv = v.getBoundingClientRect();
                        if (rk.width > 0 && rv.width > 0 && overlaps(rk, rv)) {
                            kvOverlaps.push((k.textContent || '').trim());
                        }
                    }
                    const buildInHead = Boolean(pane.querySelector('.ov-insp-head-actions [data-ov-action="jump-canvas-step"]'));
                    const notesWrap = pane.querySelector('[data-ov-review-notes-wrap]');
                    const simPanel = pane.querySelector('.ic-sim-loc-panel');
                    const warnEl = pane.querySelector('.ic-residual-loc-warn');
                    return {
                        visible: true,
                        scrollWidth: pane.scrollWidth,
                        clientWidth: pane.clientWidth,
                        paneWidth: Math.round(pane.getBoundingClientRect().width),
                        bodyHeight: rBody ? Math.round(rBody.height) : 0,
                        headBodyOverlap: overlaps(rHead, rBody),
                        headFooterOverlap: overlaps(rHead, rFoot),
                        kvOverlaps,
                        buildInHead,
                        notesHidden: notesWrap ? Boolean(notesWrap.hidden) : null,
                        simPanelBg: simPanel ? getComputedStyle(simPanel).backgroundColor : '',
                        warnBorderLeft: warnEl ? getComputedStyle(warnEl).borderLeftColor : '',
                    };
                })()"""
            )
            self.assertTrue(info["visible"], f"Inspector hidden at {label}")
            self.assertLessEqual(
                info["scrollWidth"],
                info["clientWidth"] + 2,
                f"Inspector horizontal overflow at {label}: scrollWidth={info['scrollWidth']} clientWidth={info['clientWidth']}",
            )
            self.assertFalse(info["headBodyOverlap"], f"Inspector header overlaps body at {label}")
            self.assertFalse(info["headFooterOverlap"], f"Inspector header overlaps footer at {label}")
            self.assertEqual(info["kvOverlaps"], [], f"KV key/value overlap at {label}: {info['kvOverlaps']}")
            self.assertTrue(info["buildInHead"], f"Build button missing inside .ov-insp-head-actions at {label}")
            return info

        def _assert_no_runtime_errors(stage: str) -> None:
            bad: list[str] = []
            for ev in cdp.events:
                m = ev.get("method")
                p = ev.get("params") or {}
                if m == "Runtime.exceptionThrown":
                    bad.append(f"exceptionThrown: {p.get('exceptionDetails')}")
                elif m == "Runtime.consoleAPICalled" and p.get("type") == "error":
                    args = [str(a.get("value") or a.get("description") or "") for a in (p.get("args") or [])]
                    bad.append(f"console.error: {' '.join(args)}")
                elif m == "Log.entryAdded":
                    entry = p.get("entry") or {}
                    if entry.get("level") == "error":
                        text = str(entry.get("text") or "")
                        if "favicon.ico" not in text:
                            bad.append(f"log.error: {text} ({entry.get('url') or ''})")
            self.assertEqual(bad, [], f"Browser errors at stage '{stage}':\n" + "\n".join(bad))

        try:
            init_proc, _ = _start_server("server_init.log")
            _terminate_proc(init_proc)
            seeded = _seed_clarity_data(data_dir)
            server_proc, base_url = _start_server("server_main.log")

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
            _, targets = _http_json(f"http://127.0.0.1:{cdp_port}/json/list")
            page_target = next(t for t in targets if t.get("type") == "page")
            cdp = _MinimalCDPClient(page_target["webSocketDebuggerUrl"])
            cdp.call("Page.enable")
            cdp.call("Runtime.enable")
            cdp.call("Log.enable")
            _set_viewport(1366, 768)

            cdp.call("Page.navigate", {"url": base_url})
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('#inv-catalogue') && !document.querySelector('#inv-catalogue').hidden)"),
                "Action catalogue loaded",
                timeout=30.0,
            )

            # Spot check manual activity chip is wired in DOM.
            manual_chip_exists = cdp.eval_js("Boolean(document.querySelector('#manual-activity-chip'))")
            self.assertTrue(manual_chip_exists, "Expected #manual-activity-chip entry point in DOM.")

            # --- 1. Build workspace: Canvas swimlanes, Phone lanes, PARITY controls & Toast ---
            _set_theme("light")
            _open_seeded_scenario()
            cdp.eval_js(
                """(() => {
                    const proj = document.querySelector('#plan-projection');
                    if (proj && !proj.hidden) {
                        const cv = document.querySelector('[data-plan-view=""]');
                        if (cv) cv.click();
                    }
                    return true;
                })()"""
            )
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('#plan-projection')?.hidden)"),
                "Canvas view active (plan projection hidden)",
                timeout=10.0,
            )
            _wait_until(
                lambda: int(cdp.eval_js("document.querySelectorAll('#group-layer .ic-canvas-swimlane-head').length")) >= 3,
                "Three Canvas swimlane device-frame headers rendered",
                timeout=15.0,
            )
            time.sleep(0.2)
            lane_info = cdp.eval_js(
                """(() => {
                    const heads = Array.from(document.querySelectorAll('#group-layer .ic-canvas-swimlane-head'));
                    return heads.map((h) => ({
                        bg: getComputedStyle(h).backgroundColor,
                        platform: (h.querySelector('.ic-lane-platform-lbl')?.textContent || '').trim(),
                        alias: (h.querySelector('.ic-canvas-swimlane-alias')?.textContent || '').trim(),
                        status: (h.querySelector('.ic-lane-status-text')?.textContent || '').trim(),
                        hasAssign: Boolean(h.querySelector('.ic-lane-assign-name')),
                        assignText: (h.querySelector('.ic-lane-assign-name')?.textContent || '').trim(),
                    }));
                })()"""
            )
            self.assertGreaterEqual(len(lane_info), 3)
            for head in lane_info:
                self.assertNotEqual(head["bg"], "rgb(28, 66, 134)", "Swimlane header must not use solid #1C4286 background.")
                self.assertTrue(head["platform"], f"Missing platform eyebrow: {head}")
                self.assertTrue(head["alias"], f"Missing lane alias: {head}")
                self.assertTrue(head["status"], f"Missing connection status: {head}")
            platforms = {h["platform"] for h in lane_info}
            self.assertIn("Android", platforms)
            self.assertIn("iOS", platforms)
            self.assertTrue(any(h["hasAssign"] and h["assignText"] == "Assign name" for h in lane_info), f"Missing Assign name button: {lane_info}")
            cdp.screenshot_png(shot_dir / "build_canvas_lanes_light_1366x768.png")

            _set_theme("dark")
            cdp.screenshot_png(shot_dir / "build_canvas_lanes_dark_1366x768.png")
            _set_theme("light")

            # Open Phone lanes view.
            cdp.eval_js("document.querySelector('[data-plan-view=\"lanes\"]').click(); true;")
            _wait_until(
                lambda: int(cdp.eval_js("document.querySelectorAll('#plan-projection-content .ic-phone-lane-head').length")) >= 2,
                "Phone lanes headers rendered",
                timeout=10.0,
            )
            phone_lane_info = cdp.eval_js(
                """(() => {
                    const heads = Array.from(document.querySelectorAll('#plan-projection-content .ic-phone-lane-head'));
                    return heads.map((h) => ({
                        platform: (h.querySelector('.ic-lane-platform-lbl')?.textContent || '').trim(),
                        status: (h.querySelector('.ic-lane-status-text')?.textContent || '').trim(),
                        hasAssign: Boolean(h.querySelector('.ic-lane-assign-name')),
                    }));
                })()"""
            )
            self.assertTrue(any(h["hasAssign"] for h in phone_lane_info), f"Expected Assign name inside Phone lanes: {phone_lane_info}")
            cdp.screenshot_png(shot_dir / "build_phone_lanes_light_1366x768.png")
            cdp.eval_js("document.querySelector('#plan-projection-close').click(); true;")
            time.sleep(0.2)

            # Open Camera zoom slider node editor overflow check.
            _open_node_editor("n-oc-1")
            cdp.eval_js("const d = document.querySelector('#node-config-form details.ic-sc-more-options'); if (d) d.open = true; true;")
            time.sleep(0.15)
            oc_form = cdp.eval_js(
                """(() => {
                    const f = document.querySelector('#node-config-form');
                    const cap = f.querySelector('.ic-sc-zoom-caption');
                    return {
                        scrollWidth: f.scrollWidth,
                        clientWidth: f.clientWidth,
                        hasRange: Boolean(f.querySelector('input.ic-sc-zoom-range')),
                        caption: cap ? cap.textContent : '',
                    };
                })()"""
            )
            self.assertLessEqual(oc_form["scrollWidth"], oc_form["clientWidth"] + 2, f"Open Camera editor overflow: {oc_form}")
            self.assertTrue(oc_form["hasRange"])
            self.assertIn("not 2x optical magnification", oc_form["caption"])
            cdp.screenshot_png(shot_dir / "build_open_camera_zoom_light_1366x768.png")
            _close_node_editor()

            # Location route node editor overflow check.
            _open_node_editor("n-rt-1")
            rt_form = cdp.eval_js(
                """(() => {
                    const f = document.querySelector('#node-config-form');
                    return {
                        scrollWidth: f.scrollWidth,
                        clientWidth: f.clientWidth,
                        limText: f.querySelector('.ic-sc-limitations')?.textContent || '',
                    };
                })()"""
            )
            self.assertLessEqual(rt_form["scrollWidth"], rt_form["clientWidth"] + 2, f"Route editor overflow: {rt_form}")
            self.assertIn("Simulated location (not physical travel)", rt_form["limText"])
            cdp.screenshot_png(shot_dir / "build_route_inspector_light_1366x768.png")
            _close_node_editor()

            # Trigger a benign Save toast and verify unified styling.
            cdp.eval_js("document.querySelector('#save-btn').click(); true;")
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('#toast') && !document.querySelector('#toast').hidden)"),
                "Unified toast visible",
                timeout=10.0,
            )
            toast_info = cdp.eval_js(
                """(() => {
                    const el = document.querySelector('#toast');
                    const cs = getComputedStyle(el);
                    const rect = el.getBoundingClientRect();
                    return {
                        text: el.textContent.trim(),
                        borderRadius: cs.borderRadius,
                        borderLeftWidth: cs.borderLeftWidth,
                        rightGap: Math.round(window.innerWidth - rect.right),
                        bottomGap: Math.round(window.innerHeight - rect.bottom),
                    };
                })()"""
            )
            self.assertNotEqual(toast_info["borderRadius"], "999px")
            self.assertEqual(toast_info["borderLeftWidth"], "3px")
            self.assertLessEqual(toast_info["rightGap"], 40)
            self.assertLessEqual(toast_info["bottomGap"], 120)
            print(f"[CLARITY METRIC] toast={toast_info}")
            cdp.screenshot_png(shot_dir / "toast_notice_light_1366x768.png")

            _assert_no_runtime_errors("build_workspace")

            # --- 2. Home, Device Manager, Library (Light & Dark at 1366x768) ---
            for mode, prefix, wait_sel in (
                ("home", "home", "#home-workspace"),
                ("farm", "device_manager", "#farm-workspace"),
                ("library", "library", "#library-workspace"),
            ):
                _switch_workspace(mode)
                _wait_until(
                    lambda s=wait_sel: cdp.eval_js(f"Boolean(document.querySelector({json.dumps(s)}) && !document.querySelector({json.dumps(s)}).hidden)"),
                    f"{mode} workspace visible",
                    timeout=15.0,
                )
                time.sleep(0.3)
                _set_theme("light")
                cdp.screenshot_png(shot_dir / f"{prefix}_light_1366x768.png")
                _set_theme("dark")
                cdp.screenshot_png(shot_dir / f"{prefix}_dark_1366x768.png")
            _set_theme("light")
            _assert_no_runtime_errors("suite_workspaces")

            # --- 3. Journal Inspector, Resizer, Collapsible Review, Dark Mode & Zoom ---
            _switch_workspace("journal")
            _wait_until(
                lambda: cdp.eval_js(f"Boolean(document.querySelector('[data-ov-row={json.dumps(seeded['failed_id'])}]'))"),
                "Seeded failed Journal row rendered",
                timeout=20.0,
            )
            # Click failed entry (no note -> review notes default collapsed).
            cdp.eval_js(
                f"""(() => {{
                    const row = document.querySelector('[data-ov-row={json.dumps(seeded['failed_id'])}]');
                    row.click();
                    row.dispatchEvent(new MouseEvent('dblclick', {{ bubbles: true, cancelable: true }}));
                    return true;
                }})()"""
            )
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('#ov-inspector-pane') && !document.querySelector('#ov-inspector-pane').hidden && document.querySelector('.ic-residual-loc-warn'))"),
                "Journal inspector opened on failed simulated-location entry",
                timeout=12.0,
            )

            # Check default collapsed review notes + expand/collapse height reclaim.
            collapsed_state = _check_inspector_layout("light_1366x768_collapsed")
            self.assertTrue(collapsed_state["notesHidden"], "Review notes should default collapsed when entry has no note.")
            self.assertEqual(collapsed_state["warnBorderLeft"], "rgb(221, 64, 39)")
            cdp.screenshot_png(shot_dir / "journal_inspector_light_1366x768.png")

            cdp.eval_js("document.querySelector('[data-ov-action=\"toggle-review-notes\"]').click(); true;")
            time.sleep(0.2)
            expanded_state = _check_inspector_layout("light_1366x768_expanded")
            self.assertFalse(expanded_state["notesHidden"], "Review notes should expand on toggle click.")
            cdp.screenshot_png(shot_dir / "journal_inspector_expanded_notes_1366x768.png")

            cdp.eval_js("document.querySelector('[data-ov-action=\"toggle-review-notes\"]').click(); true;")
            time.sleep(0.2)
            recollapsed_state = _check_inspector_layout("light_1366x768_recollapsed")
            self.assertTrue(recollapsed_state["notesHidden"])
            reclaimed_px = recollapsed_state["bodyHeight"] - expanded_state["bodyHeight"]
            print(f"[CLARITY METRIC] bodyHeight collapsed={recollapsed_state['bodyHeight']}px expanded={expanded_state['bodyHeight']}px reclaimed={reclaimed_px}px")
            self.assertGreaterEqual(reclaimed_px, 48, f"Collapsing review notes reclaimed only {reclaimed_px}px (expected >= 48px).")

            # Verify existing practitioner note auto-expands review notes.
            cdp.eval_js(
                f"""(() => {{
                    const row = document.querySelector('[data-ov-row={json.dumps(seeded['noted_id'])}]');
                    row.click();
                    return true;
                }})()"""
            )
            time.sleep(0.25)
            noted_state = _check_inspector_layout("light_1366x768_existing_note")
            self.assertFalse(noted_state["notesHidden"], "Review notes should auto-expand for entries with an existing note.")

            # Return to failed simulated-location entry for viewport, theme, zoom, and resize checks.
            cdp.eval_js(
                f"""(() => {{
                    const row = document.querySelector('[data-ov-row={json.dumps(seeded['failed_id'])}]');
                    row.click();
                    return true;
                }})()"""
            )
            time.sleep(0.25)

            # Check all 5 viewports in Light theme + capture screenshots.
            for vw, vh in VIEWPORTS:
                _set_viewport(vw, vh)
                _set_theme("light")
                _check_inspector_layout(f"light_{vw}x{vh}")
                cdp.screenshot_png(shot_dir / f"journal_inspector_light_{vw}x{vh}.png")

            # Check all 5 viewports in Dark theme + verify dark luminance on .ic-sim-loc-panel.
            for vw, vh in VIEWPORTS:
                _set_viewport(vw, vh)
                _set_theme("dark")
                dark_info = _check_inspector_layout(f"dark_{vw}x{vh}")
                self.assertTrue(dark_info["simPanelBg"], f"Missing .ic-sim-loc-panel bg at dark {vw}x{vh}")
                lum = _relative_luminance(dark_info["simPanelBg"])
                self.assertLess(lum, 0.15, f".ic-sim-loc-panel is too bright in Dark mode ({dark_info['simPanelBg']}, lum={lum:.3f})")
                # Dark Lab theme calibrates --puma-bad-graphic to #EB5A42 (rgb(235, 90, 66)).
                self.assertEqual(dark_info["warnBorderLeft"], "rgb(235, 90, 66)")
                if (vw, vh) == (1366, 768):
                    print(f"[CLARITY METRIC] dark sim-loc-panel bg={dark_info['simPanelBg']} lum={lum:.4f} warnLeft={dark_info['warnBorderLeft']}")
                    cdp.screenshot_png(shot_dir / "journal_inspector_dark_1366x768.png")

            # Check CSS zoom 125% and 150% (plus narrower logical viewport & deviceScaleFactor).
            _set_theme("light")
            for zoom_pct, log_w, log_h, dsf in (
                ("125%", 1093, 614, 1.25),
                ("150%", 911, 512, 1.5),
            ):
                _set_viewport(log_w, log_h, scale=dsf)
                cdp.eval_js(f"document.documentElement.style.zoom = {json.dumps(zoom_pct)}; true;")
                time.sleep(0.2)
                _check_inspector_layout(f"zoom_{zoom_pct}_{log_w}x{log_h}")
            cdp.eval_js("document.documentElement.style.zoom = ''; true;")
            _set_viewport(1366, 768, scale=1.0)

            # Check resizer via keyboard ArrowLeft, persist across reload, and double-click reset.
            before_w = int(cdp.eval_js("Math.round(document.querySelector('#ov-inspector-pane').getBoundingClientRect().width)"))
            cdp.eval_js(
                """(() => {
                    const r = document.querySelector('#ov-insp-resizer');
                    r.focus();
                    for (let i = 0; i < 4; i++) {
                        r.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true, cancelable: true }));
                    }
                    return true;
                })()"""
            )
            time.sleep(0.2)
            after_w = int(cdp.eval_js("Math.round(document.querySelector('#ov-inspector-pane').getBoundingClientRect().width)"))
            stored_w = cdp.eval_js("localStorage.getItem('puma.journal.inspectorWidthPx')")
            self.assertGreater(after_w, before_w, f"Expected resizer ArrowLeft to widen inspector ({before_w} -> {after_w})")
            self.assertIsNotNone(stored_w)

            # Reload page and verify persisted width survives.
            cdp.call("Page.navigate", {"url": base_url})
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('#inv-catalogue') && !document.querySelector('#inv-catalogue').hidden && !document.querySelector('#app')?.hasAttribute('inert'))"),
                "Reloaded workbench shell ready",
                timeout=30.0,
            )
            _switch_workspace("journal")
            _wait_until(
                lambda: cdp.eval_js(f"Boolean(document.querySelector('[data-ov-row={json.dumps(seeded['failed_id'])}]'))"),
                "Seeded Journal row after reload",
                timeout=20.0,
            )
            cdp.eval_js(f"document.querySelector('[data-ov-row={json.dumps(seeded['failed_id'])}]').click(); true;")
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('#ov-inspector-pane') && !document.querySelector('#ov-inspector-pane').hidden)"),
                "Inspector reopened after reload",
                timeout=12.0,
            )
            reloaded_w = int(cdp.eval_js("Math.round(document.querySelector('#ov-inspector-pane').getBoundingClientRect().width)"))
            self.assertAlmostEqual(reloaded_w, after_w, delta=4, msg="Inspector width did not survive reload.")

            # Double-click resets width cleanly.
            cdp.eval_js("document.querySelector('#ov-insp-resizer').dispatchEvent(new MouseEvent('dblclick', { bubbles: true, cancelable: true })); true;")
            time.sleep(0.2)
            cleared_w = cdp.eval_js("localStorage.getItem('puma.journal.inspectorWidthPx')")
            self.assertIsNone(cleared_w, "Double-click on resizer should clear persisted width.")
            print(f"[CLARITY METRIC] resizer before={before_w}px after={after_w}px stored={stored_w!r} reloaded={reloaded_w}px cleared={cleared_w!r}")

            # --- 4. OBSERVER Environment tab spot check ---
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('[data-ov-subview=\"environment\"]'))"),
                "Journal Environment tab button",
                timeout=10.0,
            )
            cdp.eval_js("document.querySelector('[data-ov-subview=\"environment\"]').click(); true;")
            _wait_until(
                lambda: cdp.eval_js(
                    "Boolean(document.querySelector('#ov-env-pane') && !document.querySelector('#ov-env-pane').hidden && "
                    "document.querySelector('#ov-env-pane').textContent.includes('carrier network maintenance SMS'))"
                ),
                "Seeded carrier SMS observation rendered in Environment tab",
                timeout=15.0,
            )
            _set_theme("light")
            cdp.screenshot_png(shot_dir / "journal_environment_observer_light_1366x768.png")

            _assert_no_runtime_errors("journal_and_environment")
        finally:
            if cdp is not None:
                cdp.close()
            _terminate_proc(chrome_proc)
            _terminate_proc(server_proc)
            tmp_root.cleanup()
            if shot_tmp is not None:
                shot_tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
