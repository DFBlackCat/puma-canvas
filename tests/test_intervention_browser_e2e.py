"""Headless Chrome CDP browser E2E suite for Operation INTERVENTION and CLARITY CLR-L01..CLR-L07.

Drives Google Chrome directly via loopback RFC 6455 CDP WebSockets (stdlib only,
zero Playwright dependency) against an in-process loopback ``FarmHTTPServer``
backed by a temporary ``PUMA_WORKBENCH_DATA`` directory, real SQLite persistence,
real scheduler and intervention state machine, real Journal, real export
endpoints, and a deterministic controlled test double ``node_executor``.

Environment variables:
- ``PUMA_RESEARCH_ROOT``: optional path to a staged pinned ``puma`` checkout.
  When unset or invalid, tests that rely on ``action_catalog`` skip cleanly.
- ``PUMA_INTERVENTION_SCREENSHOT_DIR``: optional output directory for captured
  PNG screenshots. When unset, a temporary directory is created and removed in
  teardown.
"""

from __future__ import annotations

import base64
import csv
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
import threading
import time
from typing import Any
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

DEFAULT_CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")

SYNTH_IOS_ID = "dev-int-ios-77"
SYNTH_IOS_UDID = "00008110-0000000000000077"
SYNTH_IOS_ALIAS = "Alex Persona iPhone 15"
SYNTH_ANDROID_ID = "dev-int-android-01"
SYNTH_ANDROID_SERIAL = "SYNTH-INT-A-0001"
SYNTH_ANDROID_ALIAS = "Pixel 8 Pro Lab Handset"

INTERVENTION_SCENARIO_ID = "int-apple-maps-searchcell-scn"
CLARITY_SCENARIO_ID = "clarity-rc7-lanes-scn"

SEARCHCELL_ERROR = (
    'NoSuchElementException: Unable to locate '
    '(//XCUIElementTypeTable[@name="ResultsViewTable"]'
    '//XCUIElementTypeButton[@name="SearchCell"])[1]'
)

VIEWPORT_EXPECTED_INSP_WIDTH: tuple[tuple[int, int, int], ...] = (
    (1280, 720, 360),
    (1366, 768, 360),
    (1440, 900, 380),
    (1920, 1080, 420),
    (2560, 1440, 460),
)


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


def _http_request(
    url: str,
    *,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 20.0,
) -> tuple[int, dict[str, str], bytes]:
    req_headers = dict(headers or {})
    data: bytes | None = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    req = Request(url, data=data, headers=req_headers, method=method)
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, resp_headers, raw
    except HTTPError as err:
        raw = err.read()
        txt = raw.decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {err.code} for {method} {url}: {txt}") from err


def _http_json(url: str, timeout: float = 15.0) -> tuple[int, Any]:
    status, _, raw = _http_request(url, method="GET", timeout=timeout)
    text = raw.decode("utf-8", errors="replace")
    return status, json.loads(text) if text.strip() else None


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


def _parse_px(val: str) -> float:
    m = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)px\s*$", str(val or ""))
    return float(m.group(1)) if m else -1.0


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


def _write_results_json(node_out: Path, case_id: str, case_body: dict[str, Any]) -> None:
    node_out.mkdir(parents=True, exist_ok=True)
    payload = {
        "metadata": {
            "platform": "ios",
            "device_os_version": "18.2",
            "device_os_version_source": "controlled_test_double",
        },
        "scenarios": {case_id: case_body},
    }
    (node_out / "results.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _extract_step_action_and_inputs(cfg: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    steps = cfg.get("steps") if isinstance(cfg.get("steps"), list) else []
    if steps and isinstance(steps[0], dict):
        act = str(steps[0].get("action") or "")
        params = steps[0].get("arguments")
        if not isinstance(params, dict):
            params = steps[0].get("parameters")
        if isinstance(params, dict):
            return act, dict(params)
        return act, {}
    return "", {}


class TestInterventionAndClarityBrowserE2E(unittest.TestCase):
    """Real headless Chrome E2E verification for Operation INTERVENTION and CLARITY CLR-L01..CLR-L07."""

    _tmp_root: tempfile.TemporaryDirectory[str] | None = None
    _shot_tmp: tempfile.TemporaryDirectory[str] | None = None
    _shot_dir: Path | None = None
    _server: Any = None
    _server_thread: threading.Thread | None = None
    _chrome_proc: subprocess.Popen | None = None
    _cdp: _MinimalCDPClient | None = None
    _base_url: str = ""
    _csrf_token: str = ""
    _seeded_clarity: dict[str, str] = {}
    _saved_globals: dict[str, Any] = {}

    @classmethod
    def setUpClass(cls) -> None:
        chrome_path = _find_chrome_path()
        if chrome_path is None:
            raise unittest.SkipTest("Google Chrome binary is not installed on this host.")
        research_root = _find_staged_research()
        if research_root is None:
            raise unittest.SkipTest("PUMA_RESEARCH_ROOT is unset or missing pinned puma checkout.")

        os.environ["PUMA_MAP_OFFLINE"] = "1"
        os.environ["PUMA_RUN_PHYSICAL_ACCEPTANCE"] = "0"

        shot_env = os.environ.get("PUMA_INTERVENTION_SCREENSHOT_DIR", "").strip()
        if shot_env:
            cls._shot_dir = Path(shot_env)
            cls._shot_dir.mkdir(parents=True, exist_ok=True)
            cls._shot_tmp = None
        else:
            cls._shot_tmp = tempfile.TemporaryDirectory(prefix="puma-intervention-shots-")
            cls._shot_dir = Path(cls._shot_tmp.name)

        cls._tmp_root = tempfile.TemporaryDirectory(prefix="puma-intervention-e2e-")
        tmp_dir = Path(cls._tmp_root.name)
        data_dir = tmp_dir / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        chrome_profile = tmp_dir / "chrome-profile"
        chrome_profile.mkdir(parents=True, exist_ok=True)
        chrome_log_path = tmp_dir / "chrome.log"

        import action_catalog
        import journal_store
        import scenario_engine
        import server
        import workbench as wb
        from puma_canvas import device_provider as dp
        from puma_canvas import farm_service, observer_store
        from puma_canvas.engine import intervention as int_mod

        cls._saved_globals = {
            "DATA": wb.DATA,
            "RESEARCH": wb.RESEARCH,
            "PREVIEW_ONLY": wb.PREVIEW_ONLY,
            "_adb": wb._adb,
            "appium_health": wb.appium_health,
            "PUMA_WORKBENCH_DATA": os.environ.get("PUMA_WORKBENCH_DATA"),
        }

        os.environ["PUMA_WORKBENCH_DATA"] = str(data_dir)
        wb.DATA = data_dir
        wb.RESEARCH = research_root
        wb.PREVIEW_ONLY = False

        def _blocked_adb(*_args, **_kwargs):
            raise FileNotFoundError("adb blocked in Operation INTERVENTION browser E2E")

        wb._adb = _blocked_adb  # type: ignore[assignment]
        wb.appium_health = lambda endpoint=None: {  # type: ignore[assignment]
            "reachable": False,
            "ready": False,
            "version": "",
            "checked": "2027-01-01T00:00:00Z",
            "url": str(endpoint or "http://127.0.0.1:4723"),
            "message": "CONTROLLED_TEST_DOUBLE Appium offline",
        }

        try:
            wb.setup()
            with wb.transaction() as db:
                journal_store.ensure_schema(db)
                observer_store.ensure_schema(db)
                int_mod.ensure_schema(db)
            active_provider = server.configure_device_provider(preview=False, disable_farm_provider=False)
            action_catalog.app_state_models(wb.RESEARCH)

            cls._seeded_clarity = cls._seed_devices_scenarios_and_journal(
                wb=wb,
                journal_store=journal_store,
                observer_store=observer_store,
                farm_service=farm_service,
                scenario_engine=scenario_engine,
            )

            srv = server.FarmHTTPServer(("127.0.0.1", 0), server.Handler)
            srv.preview = False
            srv.active_provider = active_provider
            cls._server = srv
            cls._csrf_token = server.TOKEN
            cls._base_url = f"http://127.0.0.1:{srv.server_port}/"
            cls._server_thread = threading.Thread(
                target=srv.serve_forever,
                kwargs={"poll_interval": 0.1},
                name="puma-intervention-e2e-http",
                daemon=True,
            )
            cls._server_thread.start()

            _wait_until(
                lambda: _http_json(cls._base_url + "api/bootstrap")[0] == 200,
                "in-process loopback server bootstrap",
                timeout=20.0,
            )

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
                cls._chrome_proc = subprocess.Popen(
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
            cls._cdp = _MinimalCDPClient(page_target["webSocketDebuggerUrl"])
            cls._cdp.call("Page.enable")
            cls._cdp.call("Runtime.enable")
            cls._cdp.call("Log.enable")
            cls._set_viewport(1366, 768)
            cls._cdp.call("Page.navigate", {"url": cls._base_url})
            _wait_until(
                lambda: cls._cdp.eval_js(
                    "Boolean(document.querySelector('#inv-catalogue') && !document.querySelector('#inv-catalogue').hidden)"
                ),
                "Action catalogue loaded",
                timeout=30.0,
            )
        except Exception:
            dp.reset_device_provider()
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            import scenario_engine
            for active in scenario_engine.list_active_scenario_runs():
                try:
                    scenario_engine.cancel_scenario_run(active["id"])
                except Exception:
                    pass
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline and scenario_engine.list_active_scenario_runs():
                time.sleep(0.1)
        except Exception:
            pass
        if cls._cdp is not None:
            try:
                cls._cdp.close()
            except Exception:
                pass
            cls._cdp = None
        _terminate_proc(cls._chrome_proc)
        cls._chrome_proc = None
        if cls._server is not None:
            try:
                cls._server.shutdown()
                cls._server.server_close()
            except Exception:
                pass
            cls._server = None
        if cls._server_thread is not None:
            try:
                cls._server_thread.join(timeout=5.0)
            except Exception:
                pass
            cls._server_thread = None

        try:
            import workbench as wb
            from puma_canvas import device_provider as dp

            dp.reset_device_provider()
            if cls._saved_globals:
                wb.DATA = cls._saved_globals["DATA"]
                wb.RESEARCH = cls._saved_globals["RESEARCH"]
                wb.PREVIEW_ONLY = cls._saved_globals["PREVIEW_ONLY"]
                wb._adb = cls._saved_globals["_adb"]
                wb.appium_health = cls._saved_globals["appium_health"]
                prev_env = cls._saved_globals.get("PUMA_WORKBENCH_DATA")
                if prev_env is None:
                    os.environ.pop("PUMA_WORKBENCH_DATA", None)
                else:
                    os.environ["PUMA_WORKBENCH_DATA"] = prev_env
        except Exception:
            pass

        if cls._tmp_root is not None:
            try:
                cls._tmp_root.cleanup()
            except Exception:
                pass
            cls._tmp_root = None
        if cls._shot_tmp is not None:
            try:
                cls._shot_tmp.cleanup()
            except Exception:
                pass
            cls._shot_tmp = None

    @classmethod
    def _seed_devices_scenarios_and_journal(
        cls,
        *,
        wb: Any,
        journal_store: Any,
        observer_store: Any,
        farm_service: Any,
        scenario_engine: Any,
    ) -> dict[str, str]:
        with wb.transaction() as db:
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
                        "active_epoch_id": "ep-int-ios-77",
                        "device_origin": "physical",
                        "is_synthetic": False,
                        "state": "device",
                    }),
                ),
            )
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
                        "active_epoch_id": "ep-int-android-01",
                        "device_origin": "physical",
                        "is_synthetic": False,
                        "state": "device",
                    }),
                ),
            )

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

        # Part A scenario: Apple Maps Search -> dependent Directions to Warwick, plus independent Safari Visit URL.
        scenario_engine.save_scenario({
            "id": INTERVENTION_SCENARIO_ID,
            "name": "Apple Maps SearchCell Recovery Journey",
            "seed": 77,
            "nodes": [
                {
                    "id": "step-1-search",
                    "app_id": "ios_apple_maps",
                    "action_id": "search_place",
                    "label": "Apple Maps Search",
                    "device_id": SYNTH_IOS_ID,
                    "x": 220,
                    "y": 100,
                    "inputs": {"search_string": "Warwick Castle"},
                },
                {
                    "id": "step-2-directions",
                    "app_id": "ios_apple_maps",
                    "action_id": "get_directions",
                    "label": "Apple Maps Directions to Warwick",
                    "device_id": SYNTH_IOS_ID,
                    "x": 540,
                    "y": 100,
                    "inputs": {"search_string": "Warwick Castle", "transport_type": "CAR"},
                },
                {
                    "id": "step-3-safari",
                    "app_id": "ios_safari",
                    "action_id": "visit_url_new_tab",
                    "label": "Safari Visit Reference URL",
                    "device_id": SYNTH_IOS_ID,
                    "x": 220,
                    "y": 320,
                    "inputs": {"url_string": "https://example.org/warwick-check"},
                },
            ],
            "edges": [
                {
                    "id": "edge-search-to-directions",
                    "from": "step-1-search",
                    "to": "step-2-directions",
                    "condition": "on_success",
                },
            ],
        })

        # Part B CLARITY scenario: Alex Persona iPhone 15 + Pixel 8 Pro + unassigned role:phone-c lane.
        scenario_engine.save_scenario({
            "id": CLARITY_SCENARIO_ID,
            "name": "Clarity RC7 Multi-Lane Template",
            "seed": 42,
            "nodes": [
                {
                    "id": "clr-ios-maps",
                    "app_id": "ios_apple_maps",
                    "action_id": "search_place",
                    "label": "Apple Maps place check",
                    "device_id": SYNTH_IOS_ID,
                    "x": 220,
                    "y": 90,
                    "inputs": {"search_string": "Leicester"},
                },
                {
                    "id": "clr-cam-1",
                    "app_id": "open_camera",
                    "action_id": "take_picture",
                    "label": "Open Camera capture",
                    "device_id": SYNTH_ANDROID_ID,
                    "x": 220,
                    "y": 300,
                    "inputs": {"zoom_amount": 0.5, "front_camera": False},
                },
                {
                    "id": "clr-role-c",
                    "app_id": "open_camera",
                    "action_id": "take_picture",
                    "label": "Unassigned role phone capture with descriptive title",
                    "device_id": "role:phone-c",
                    "x": 220,
                    "y": 510,
                    "inputs": {"zoom_amount": 0.0, "front_camera": False},
                },
            ],
            "edges": [],
        })

        e_maps = journal_store.record_automated_action(
            scenario_run_id="srun-clarity-rc7",
            run_id="run-clarity-maps",
            node_id="clr-ios-maps",
            device_id=SYNTH_IOS_ID,
            device_label=SYNTH_IOS_ALIAS,
            device_epoch_id="ep-int-ios-77",
            device_platform="ios",
            scenario_id=CLARITY_SCENARIO_ID,
            scenario_name="Clarity RC7 Multi-Lane Template",
            app_id="ios_apple_maps",
            app_name="Apple Maps (iOS)",
            action_id="search_place",
            action_label="Search place",
            intended_activity="Search place in Apple Maps on iPhone 15",
            started_at="2027-01-01T00:01:00Z",
            finished_at="2027-01-01T00:01:12Z",
            state="passed",
            execution_outcome="returned",
            exit_code=0,
            source_key="clarity:rc7:apple_maps",
        )

        e_cam = journal_store.record_automated_action(
            scenario_run_id="srun-clarity-rc7",
            run_id="run-clarity-cam",
            node_id="clr-cam-1",
            device_id=SYNTH_ANDROID_ID,
            device_label=SYNTH_ANDROID_ALIAS,
            device_epoch_id="ep-int-android-01",
            device_platform="android",
            scenario_id=CLARITY_SCENARIO_ID,
            scenario_name="Clarity RC7 Multi-Lane Template",
            app_id="open_camera",
            app_name="Open Camera (Android)",
            action_id="take_picture",
            action_label="Take picture",
            intended_activity="Capture reference frame on Pixel 8 Pro",
            started_at="2027-01-01T00:02:00Z",
            finished_at="2027-01-01T00:02:08Z",
            state="passed",
            execution_outcome="returned",
            exit_code=0,
            source_key="clarity:rc7:camera",
        )

        obs = observer_store.record_observation(
            {
                "device_id": SYNTH_IOS_ID,
                "device_label": SYNTH_IOS_ALIAS,
                "device_platform": "ios",
                "category": "incoming_sms",
                "event_source": "carrier_sms_banner",
                "recorder_type": "practitioner",
                "recorder_name": "Lab Operator",
                "observed_at_utc": "2027-01-01T00:01:30Z",
                "occurred_start_utc": "2027-01-01T00:01:28Z",
                "time_basis": "exact_host_clock",
                "summary": "Carrier notification banner observed during Apple Maps verification.",
                "details": {"channel": "carrier_sms"},
            },
            source_key="clarity:rc7:obs",
        )

        return {
            "maps_entry_id": e_maps["id"],
            "cam_entry_id": e_cam["id"],
            "obs_id": obs["id"],
        }

    @classmethod
    def _set_viewport(cls, width: int, height: int, scale: float = 1.0) -> None:
        cls._cdp.call(
            "Emulation.setDeviceMetricsOverride",
            {"width": width, "height": height, "deviceScaleFactor": scale, "mobile": False},
        )
        time.sleep(0.2)

    @classmethod
    def _set_theme(cls, mode: str) -> None:
        cls._cdp.eval_js(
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

    @classmethod
    def _switch_workspace(cls, mode: str) -> None:
        cls._cdp.eval_js(
            """(() => {
                const btn = document.querySelector('#suite-switcher-btn');
                if (btn) btn.click();
                return true;
            })()"""
        )
        _wait_until(
            lambda: cls._cdp.eval_js(
                f"Boolean(document.querySelector('#suite-switcher-pop [data-suite-mode={json.dumps(mode)}]'))"
            ),
            f"suite switcher option {mode}",
            timeout=10.0,
        )
        cls._cdp.eval_js(
            f"document.querySelector('#suite-switcher-pop [data-suite-mode={json.dumps(mode)}]').click(); true;"
        )
        time.sleep(0.35)

    @classmethod
    def _open_scenario_by_name(cls, name_fragment: str, wait_node_id: str) -> None:
        _wait_until(
            lambda: cls._cdp.eval_js(
                "Boolean(document.querySelector('#load-btn') && !document.querySelector('#load-btn').disabled)"
            ),
            "Open scenario menu enabled",
            timeout=20.0,
        )
        cls._cdp.eval_js("document.querySelector('#load-btn').click(); true;")
        _wait_until(
            lambda: cls._cdp.eval_js(
                "Boolean(document.querySelector('#load-list button, #load-list [role=\"menuitem\"]'))"
            ),
            "Scenario items listed in Open menu",
            timeout=10.0,
        )
        cls._cdp.eval_js(
            f"""(() => {{
                const items = Array.from(document.querySelectorAll('#load-list button, #load-list [role="menuitem"]'));
                const match = items.find((el) => (el.textContent || '').includes({json.dumps(name_fragment)}));
                if (!match) throw new Error('Scenario menu item not found: ' + {json.dumps(name_fragment)});
                match.click();
                return true;
            }})()"""
        )
        _wait_until(
            lambda: cls._cdp.eval_js(
                f"Boolean(document.querySelector('.ic-node[data-node-id={json.dumps(wait_node_id)}]'))"
            ),
            f"Scenario node {wait_node_id} rendered",
            timeout=20.0,
        )
        time.sleep(0.3)

    @classmethod
    def _navigate_fresh(cls) -> None:
        cls._cdp.call("Page.navigate", {"url": cls._base_url})
        _wait_until(
            lambda: cls._cdp.eval_js(
                "Boolean(document.querySelector('#inv-catalogue') && !document.querySelector('#inv-catalogue').hidden)"
            ),
            "Workbench shell ready after navigation",
            timeout=30.0,
        )
        time.sleep(0.35)

    def _assert_no_runtime_errors(self, stage: str) -> None:
        bad: list[str] = []
        for ev in self._cdp.events:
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

    # ------------------------------------------------------------------
    # Part B: All 7 CLARITY fixes (CLR-L01..CLR-L07)
    # ------------------------------------------------------------------

    def test_01_clarity_l01_to_l07_multi_viewport_and_themes(self) -> None:
        cdp = self._cdp
        shot_dir = self._shot_dir
        assert cdp is not None and shot_dir is not None
        cdp.events.clear()

        self._set_viewport(1366, 768)
        self._set_theme("light")

        # --- CLR-L03 & CLR-L04: Build lanes, unassigned role label, camera node editor ---
        self._open_scenario_by_name("Clarity RC7 Multi-Lane Template", "clr-ios-maps")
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
            lambda: int(cdp.eval_js("document.querySelectorAll('#group-layer .ic-canvas-swimlane-head').length")) >= 3,
            "Three Build Canvas swimlane headers rendered",
            timeout=15.0,
        )
        time.sleep(0.25)

        canvas_lane_metrics = cdp.eval_js(
            """(() => {
                const heads = Array.from(document.querySelectorAll('#group-layer .ic-canvas-swimlane-head'));
                const bodyText = document.querySelector('#group-layer')?.textContent || '';
                const unassignedCard = document.querySelector('.ic-node[data-node-id="clr-role-c"]');
                const uTitle = unassignedCard ? unassignedCard.querySelector('.ic-node-title') : null;
                return {
                    widths: heads.map((h) => Math.round(h.offsetWidth)),
                    cssWidths: heads.map((h) => getComputedStyle(h).width),
                    aliases: heads.map((h) => (h.querySelector('.ic-canvas-swimlane-alias')?.textContent || '').trim()),
                    platforms: heads.map((h) => (h.querySelector('.ic-lane-platform-lbl')?.textContent || '').trim()),
                    hasRawRole: bodyText.includes('role:phone-c'),
                    unassignedTitleOverflow: uTitle
                        ? (uTitle.scrollWidth > uTitle.clientWidth + 2)
                        : null,
                    unassignedTitleScrollWidth: uTitle ? uTitle.scrollWidth : 0,
                    unassignedTitleClientWidth: uTitle ? uTitle.clientWidth : 0,
                };
            })()"""
        )
        for w in canvas_lane_metrics["widths"]:
            self.assertEqual(w, 164, f"CLR-L03 expected 164px swimlane head width, got {canvas_lane_metrics}")
        for cw in canvas_lane_metrics["cssWidths"]:
            self.assertEqual(cw, "164px", f"CLR-L03 expected 164px CSS swimlane head width, got {canvas_lane_metrics}")
        self.assertFalse(canvas_lane_metrics["hasRawRole"], f"CLR-L03 raw role:phone-c leaked on canvas: {canvas_lane_metrics}")
        for plat, alias in zip(canvas_lane_metrics["platforms"], canvas_lane_metrics["aliases"]):
            if plat.lower() == "ios":
                self.assertNotIn("· iOS", alias, f"CLR-L03 duplicate iOS suffix in alias: {alias}")
        self.assertFalse(
            canvas_lane_metrics["unassignedTitleOverflow"],
            f"CLR-L07 unassigned Build card title overflowed horizontally: {canvas_lane_metrics}",
        )

        # Open Build Phone lanes view.
        cdp.eval_js("document.querySelector('[data-plan-view=\"lanes\"]').click(); true;")
        _wait_until(
            lambda: int(cdp.eval_js("document.querySelectorAll('#plan-projection-content .ic-phone-lane-head').length")) >= 2,
            "Phone lanes headers rendered",
            timeout=10.0,
        )
        time.sleep(0.25)
        phone_lanes_info = cdp.eval_js(
            """(() => {
                const title = (document.querySelector('#plan-projection-title')?.textContent || '').trim();
                const content = document.querySelector('#plan-projection-content');
                const heads = Array.from(document.querySelectorAll('#plan-projection-content .ic-phone-lane-head'));
                return {
                    title,
                    hasRawRole: (content?.textContent || '').includes('role:phone-c'),
                    heads: heads.map((h) => ({
                        platform: (h.querySelector('.ic-lane-platform-lbl')?.textContent || '').trim(),
                        alias: (h.querySelector('.ic-phone-lane-alias')?.textContent || '').trim(),
                    })),
                };
            })()"""
        )
        self.assertEqual(phone_lanes_info["title"], "Phone lanes", f"CLR-L03 heading mismatch: {phone_lanes_info}")
        self.assertFalse(phone_lanes_info["hasRawRole"], f"CLR-L03 raw role:phone-c leaked in Phone lanes: {phone_lanes_info}")
        for h in phone_lanes_info["heads"]:
            if h["platform"].lower() == "ios":
                self.assertNotIn("· iOS", h["alias"], f"CLR-L03 duplicate iOS suffix in Phone lanes: {h}")
        cdp.screenshot_png(shot_dir / "clarity_build_lanes_1366x768.png")
        cdp.eval_js("document.querySelector('#plan-projection-close').click(); true;")
        time.sleep(0.2)

        # --- CLR-L04: Build node editor for "Take a photograph on" (Open Camera) ---
        cdp.eval_js(
            """(() => {
                const el = document.querySelector('.ic-node[data-node-id="clr-cam-1"]');
                if (!el) throw new Error('Camera node missing');
                el.dispatchEvent(new MouseEvent('dblclick', { bubbles: true, cancelable: true }));
                return true;
            })()"""
        )
        _wait_until(
            lambda: cdp.eval_js(
                "Boolean(document.querySelector('#node-config-form') && document.querySelector('#node-config-form').dataset.nodeId === 'clr-cam-1')"
            ),
            "Camera node editor opened",
            timeout=10.0,
        )
        time.sleep(0.2)
        cam_editor = cdp.eval_js(
            """(() => {
                const form = document.querySelector('#node-config-form');
                const sentenceText = (form.querySelector('.ic-sc-sentence')?.textContent || '').trim();
                const phonePill = form.querySelector('.ic-sc-phone-pill[data-field-wrap="device_id"]');
                const parentTail = phonePill ? phonePill.closest('.ic-sc-tail') : null;
                const strayPunct = parentTail ? parentTail.querySelector('.ic-sc-punct') : null;
                const nextSib = phonePill ? phonePill.nextElementSibling : null;
                const nextIsPeriod = Boolean(nextSib && nextSib.classList.contains('ic-sc-punct') && (nextSib.textContent || '').trim() === '.');
                return {
                    sentenceText,
                    hasPhonePill: Boolean(phonePill),
                    strayPunctInTail: strayPunct ? (strayPunct.textContent || '').trim() : '',
                    nextIsPeriod,
                };
            })()"""
        )
        with self.subTest("CLR-L04_camera_node_editor_punctuation"):
            self.assertTrue(cam_editor["hasPhonePill"], f"CLR-L04 missing .ic-sc-phone-pill: {cam_editor}")
            self.assertNotEqual(cam_editor["strayPunctInTail"], ".", f"CLR-L04 stray period beside phone pill: {cam_editor}")
            self.assertFalse(cam_editor["nextIsPeriod"], f"CLR-L04 stray period sibling beside phone pill: {cam_editor}")
        cdp.screenshot_png(shot_dir / "clarity_node_editor_camera_1366x768.png")
        cdp.eval_js("document.querySelector('#node-card-close')?.click(); true;")
        time.sleep(0.2)

        # --- CLR-L06 check on Synthetic drawer (.syn-pill) stylesheet rule (module deprecated; replaced by Library) ---
        syn_radii = cdp.eval_js(
            """(async () => {
                const mod = await import('/modules/synthetic-drawer.js');
                const probe = document.createElement('div');
                probe.className = 'syn-pill';
                probe.textContent = 'Seed 1';
                document.body.appendChild(probe);
                const tmp = mod.createSyntheticDrawer({ api: async () => ({}) });
                tmp.open?.({});
                const els = Array.from(document.querySelectorAll('.syn-pill'));
                const radii = els.map((el) => getComputedStyle(el).borderRadius);
                tmp.close?.();
                probe.remove();
                return radii;
            })()"""
        )
        self.assertTrue(syn_radii, "Expected at least one .syn-pill element.")
        for r in syn_radii:
            self.assertNotEqual(r, "999px", f"CLR-L06 .syn-pill must not use 999px pill radius: {syn_radii}")
            px = _parse_px(r)
            self.assertGreaterEqual(px, 0, f"Unparseable .syn-pill borderRadius: {r}")
            self.assertLessEqual(px, 8.0, f"CLR-L06 .syn-pill borderRadius too large: {r}")

        # --- CLR-L03 & CLR-L05: Library detail pane single-scroll + no raw role:phone-c ---
        self._switch_workspace("library")
        _wait_until(
            lambda: cdp.eval_js(
                "Boolean(document.querySelector('#library-workspace') && !document.querySelector('#library-workspace').hidden)"
            ),
            "Library workspace visible",
            timeout=15.0,
        )
        _wait_until(
            lambda: cdp.eval_js(
                """(() => {
                    const cards = Array.from(document.querySelectorAll('#library-workspace [data-lib-open-item], #library-workspace .lib-wf-card'));
                    return cards.length > 0;
                })()"""
            ),
            "Library scenario items rendered",
            timeout=15.0,
        )
        cdp.eval_js(
            """(() => {
                const items = Array.from(document.querySelectorAll('#library-workspace [data-lib-open-item], #library-workspace .lib-wf-card'));
                const match = items.find((el) => (el.textContent || '').includes('Clarity RC7 Multi-Lane Template')) || items[0];
                if (match) match.click();
                return true;
            })()"""
        )
        _wait_until(
            lambda: cdp.eval_js(
                "Boolean(document.querySelector('#library-workspace .lib-insp-scroll .lib-insp-section'))"
            ),
            "Library inspector detail sections rendered",
            timeout=12.0,
        )
        time.sleep(0.25)
        lib_info = cdp.eval_js(
            """(() => {
                const insp = document.querySelector('#library-workspace .lib-insp-scroll');
                const sections = Array.from(document.querySelectorAll('#library-workspace .lib-insp-section'));
                const nestedScrollSections = [];
                const sectionNames = [];
                for (const sec of sections) {
                    const heading = (sec.querySelector('.lib-insp-section-title, h3, h4')?.textContent || sec.textContent || '').trim().slice(0, 40);
                    sectionNames.push(heading);
                    const cs = getComputedStyle(sec);
                    const isScrollableY = cs.overflowY === 'auto' || cs.overflowY === 'scroll';
                    if (isScrollableY && sec.scrollHeight > sec.clientHeight + 2) {
                        nestedScrollSections.push({
                            heading,
                            overflowY: cs.overflowY,
                            scrollHeight: sec.scrollHeight,
                            clientHeight: sec.clientHeight,
                        });
                    }
                }
                const inspCs = insp ? getComputedStyle(insp) : null;
                return {
                    hasOuterScroll: Boolean(insp && (inspCs.overflowY === 'auto' || inspCs.overflowY === 'scroll')),
                    sectionCount: sections.length,
                    sectionNames,
                    nestedScrollSections,
                    hasRawRole: (document.querySelector('#library-workspace')?.textContent || '').includes('role:phone-c'),
                };
            })()"""
        )
        self.assertTrue(lib_info["hasOuterScroll"], f"CLR-L05 outer .lib-insp-scroll not scrollable: {lib_info}")
        self.assertGreaterEqual(lib_info["sectionCount"], 2, f"CLR-L05 expected Library detail sections: {lib_info}")
        self.assertEqual(
            lib_info["nestedScrollSections"],
            [],
            f"CLR-L05 nested inner scrollbars detected in Library sections: {lib_info}",
        )
        self.assertFalse(lib_info["hasRawRole"], f"CLR-L03 raw role:phone-c leaked in Library detail pane: {lib_info}")
        cdp.screenshot_png(shot_dir / "clarity_library_light_1366x768.png")

        # --- CLR-L01, CLR-L06, CLR-L07: Journal inspector responsive widths, pill radii, resizer a11y, APP label ---
        self._switch_workspace("journal")
        _wait_until(
            lambda: cdp.eval_js(
                f"Boolean(document.querySelector('[data-ov-row={json.dumps(self._seeded_clarity['maps_entry_id'])}]'))"
            ),
            "Seeded Apple Maps Journal row rendered",
            timeout=20.0,
        )

        # Ensure NO persisted localStorage width override before CLR-L01 checks.
        cdp.eval_js(
            """(() => {
                localStorage.removeItem('puma.journal.inspectorWidthPx');
                const jw = document.getElementById('journal-workspace');
                if (jw) jw.style.removeProperty('--ov-insp-width');
                return true;
            })()"""
        )
        cdp.eval_js(
            f"""(() => {{
                const row = document.querySelector('[data-ov-row={json.dumps(self._seeded_clarity['maps_entry_id'])}]');
                const btn = row?.querySelector('[data-ov-action="inspect-row"]');
                if (btn) btn.click();
                else row.click();
                return true;
            }})()"""
        )
        _wait_until(
            lambda: cdp.eval_js(
                "Boolean(document.querySelector('#ov-inspector-pane') && !document.querySelector('#ov-inspector-pane').hidden)"
            ),
            "Journal inspector opened",
            timeout=12.0,
        )
        # Double-click resizer once to guarantee default responsive width (no inline override).
        cdp.eval_js(
            "document.querySelector('#ov-insp-resizer')?.dispatchEvent(new MouseEvent('dblclick', { bubbles: true, cancelable: true })); true;"
        )
        time.sleep(0.2)

        # CLR-L07: Apple Maps cell in 1366x768 Journal APP column must not show clipped "(iOS)".
        self._set_viewport(1366, 768)
        self._set_theme("light")
        app_cell_info = cdp.eval_js(
            f"""(() => {{
                const row = document.querySelector('[data-ov-row={json.dumps(self._seeded_clarity['maps_entry_id'])}]');
                const cell = row ? row.querySelector('td.is-app') : null;
                const lbl = cell ? cell.querySelector('.ov-app-label') : null;
                return {{
                    exists: Boolean(cell),
                    text: lbl ? lbl.textContent.trim() : '',
                    title: cell ? (cell.getAttribute('title') || '') : '',
                    scrollWidth: lbl ? lbl.scrollWidth : 0,
                    clientWidth: lbl ? lbl.clientWidth : 0,
                }};
            }})()"""
        )
        self.assertTrue(app_cell_info["exists"], f"CLR-L07 Apple Maps APP cell missing: {app_cell_info}")
        self.assertEqual(app_cell_info["text"], "Apple Maps", f"CLR-L07 expected compact Apple Maps label without (iOS): {app_cell_info}")
        self.assertLessEqual(
            app_cell_info["scrollWidth"],
            app_cell_info["clientWidth"] + 2,
            f"CLR-L07 Apple Maps APP label clipped at 1366x768: {app_cell_info}",
        )

        # CLR-L01 across all 5 viewports in BOTH Light and Dark themes.
        for vw, vh, expected_w in VIEWPORT_EXPECTED_INSP_WIDTH:
            self._set_viewport(vw, vh)
            for theme in ("light", "dark"):
                self._set_theme(theme)
                actual_w = int(
                    cdp.eval_js(
                        "Math.round(document.querySelector('#ov-inspector-pane').getBoundingClientRect().width)"
                    )
                )
                self.assertEqual(
                    actual_w,
                    expected_w,
                    f"CLR-L01 default Journal Inspector width mismatch at {vw}x{vh} ({theme}): expected {expected_w}px, got {actual_w}px",
                )
                if theme == "light" and (vw, vh) in {(1280, 720), (1366, 768), (1920, 1080), (2560, 1440)}:
                    cdp.screenshot_png(shot_dir / f"clarity_journal_light_{vw}x{vh}.png")
                if theme == "dark" and (vw, vh) == (1366, 768):
                    cdp.screenshot_png(shot_dir / "clarity_journal_dark_1366x768.png")

        self._set_viewport(1366, 768)
        self._set_theme("light")

        # CLR-L06: .ov-subview-tab and .obs-badge radii must not be 999px (<= 8px).
        subview_radii = cdp.eval_js(
            "Array.from(document.querySelectorAll('.ov-subview-tab')).map((el) => getComputedStyle(el).borderRadius)"
        )
        self.assertTrue(subview_radii, "Expected .ov-subview-tab elements in Journal.")
        for r in subview_radii:
            self.assertNotEqual(r, "999px", f"CLR-L06 .ov-subview-tab used 999px radius: {subview_radii}")
            self.assertLessEqual(_parse_px(r), 8.0, f"CLR-L06 .ov-subview-tab radius too large: {r}")

        # CLR-L07: Focus #ov-insp-resizer, ArrowLeft / ArrowRight announce pixel width in #ov-live-announcer, dblclick resets.
        cdp.eval_js(
            """(() => {
                const r = document.querySelector('#ov-insp-resizer');
                r.focus();
                r.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true, cancelable: true }));
                return true;
            })()"""
        )
        left_announce = _wait_until(
            lambda: cdp.eval_js("(document.querySelector('#ov-live-announcer')?.textContent || '').trim()"),
            "CLR-L07 ArrowLeft live announcement",
            timeout=5.0,
        )
        self.assertIn("pixels", left_announce.lower(), f"CLR-L07 expected pixel width announcement after ArrowLeft: {left_announce!r}")

        cdp.eval_js(
            """(() => {
                const r = document.querySelector('#ov-insp-resizer');
                r.focus();
                r.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true, cancelable: true }));
                return true;
            })()"""
        )
        right_announce = _wait_until(
            lambda: (
                val := cdp.eval_js("(document.querySelector('#ov-live-announcer')?.textContent || '').trim()"),
                val if (val and val != left_announce and "pixels" in val.lower()) else "",
            )[1],
            "CLR-L07 ArrowRight live announcement",
            timeout=5.0,
        )
        self.assertIn("pixels", right_announce.lower())

        cdp.eval_js(
            """(() => {
                const r = document.querySelector('#ov-insp-resizer');
                r.dispatchEvent(new MouseEvent('dblclick', { bubbles: true, cancelable: true }));
                return true;
            })()"""
        )
        reset_announce = _wait_until(
            lambda: (
                val := cdp.eval_js("(document.querySelector('#ov-live-announcer')?.textContent || '').trim()"),
                val if (val and "reset" in val.lower()) else "",
            )[1],
            "CLR-L07 double-click reset live announcement",
            timeout=5.0,
        )
        self.assertIn("reset", reset_announce.lower(), f"CLR-L07 expected reset announcement: {reset_announce!r}")

        # Switch to Environment subview to verify .obs-badge borderRadius.
        cdp.eval_js("document.querySelector('[data-ov-subview=\"environment\"]').click(); true;")
        _wait_until(
            lambda: cdp.eval_js("Boolean(document.querySelector('#ov-env-pane .obs-badge'))"),
            "Environment tab .obs-badge rendered",
            timeout=15.0,
        )
        obs_radii = cdp.eval_js(
            "Array.from(document.querySelectorAll('#ov-env-pane .obs-badge')).map((el) => getComputedStyle(el).borderRadius)"
        )
        self.assertTrue(obs_radii, "Expected .obs-badge elements in Environment tab.")
        for r in obs_radii:
            self.assertNotEqual(r, "999px", f"CLR-L06 .obs-badge used 999px radius: {obs_radii}")
            self.assertLessEqual(_parse_px(r), 8.0, f"CLR-L06 .obs-badge radius too large: {r}")

        # Switch back to Timeline subview for clean subsequent tests.
        cdp.eval_js("document.querySelector('[data-ov-subview=\"timeline\"]')?.click(); true;")
        time.sleep(0.2)

        self._assert_no_runtime_errors("clarity_l01_to_l07")

    # ------------------------------------------------------------------
    # Part A: Original Apple Maps SearchCell Recovery Journeys
    # ------------------------------------------------------------------

    def test_02_intervention_searchcell_recovery_journeys(self) -> None:
        import scenario_engine

        cdp = self._cdp
        shot_dir = self._shot_dir
        assert cdp is not None and shot_dir is not None
        cdp.events.clear()

        self._set_viewport(1366, 768)
        self._set_theme("light")

        def _wait_run_state(srun_id: str, target_states: set[str], timeout: float = 20.0) -> dict[str, Any]:
            def _probe() -> dict[str, Any] | None:
                sr = scenario_engine.get_scenario_run(srun_id)
                st = str(sr.get("run_state") or sr.get("state") or "")
                return sr if st in target_states else None
            return _wait_until(_probe, f"run {srun_id} state in {sorted(target_states)}", timeout=timeout)

        def _attach_browser_to_active_run() -> None:
            self._navigate_fresh()
            _wait_until(
                lambda: cdp.eval_js(
                    "Boolean(document.querySelector('#intervention-panel-root .ic-int-panel'))"
                ),
                "Focal intervention modal rendered",
                timeout=20.0,
            )
            time.sleep(0.25)

        # ==============================================================
        # Journey 1 & 2: Pause & Diagnosis + Assisted retry (two-step)
        # ==============================================================
        j1_calls: list[dict[str, Any]] = []

        def _exec_assisted(cfg: dict[str, Any], _serial: str, node_out: Path, _timeout_s: float, _cancel: Any):
            act, params = _extract_step_action_and_inputs(cfg)
            attempt = int(cfg.get("attempt") or 1)
            j1_calls.append({"action": act, "attempt": attempt, "params": params})
            if act == "search_place" and attempt == 1:
                _write_results_json(node_out, f"step-01-{act}", {
                    "status": "FAIL",
                    "observation": SEARCHCELL_ERROR,
                    "error": SEARCHCELL_ERROR,
                    "duration_ms": 13000,
                    "diagnostics": {
                        "exception_type": "NoSuchElementException",
                        "exception_message": SEARCHCELL_ERROR,
                        "execution_stage": "activity_attempted",
                        "outcome_status": "reported_result",
                        "duration_ms": 13000,
                    },
                })
                return (1, SEARCHCELL_ERROR)
            _write_results_json(node_out, f"step-01-{act}", {
                "status": "PASS",
                "observation": f"{act} succeeded with params {json.dumps(params, sort_keys=True)}",
                "duration_ms": 900,
            })
            return (0, f"PASS {act}")

        run1 = scenario_engine.start_scenario_execution(
            INTERVENTION_SCENARIO_ID,
            mode="complete",
            confirmed_physical_artifacts=True,
            skip_live_check=True,
            node_executor=_exec_assisted,
            interactive_recovery=True,
        )
        run1_id = run1["id"]
        _wait_run_state(run1_id, {"awaiting_intervention"})
        _attach_browser_to_active_run()

        # Verify Pause & Diagnosis UI state in Light theme.
        diag_info = cdp.eval_js(
            """(() => {
                const pill = document.querySelector('#status-pill');
                const panel = document.querySelector('#intervention-panel-root .ic-int-panel');
                const title = panel?.querySelector('#ic-int-title')?.textContent?.trim() || '';
                const badges = Array.from(panel?.querySelectorAll('.ic-int-badge') || []).map((el) => el.textContent.trim());
                const details = panel?.querySelector('details.ic-int-tech-details');
                const visiblePrimaryCtas = Array.from(panel?.querySelectorAll('.ic-int-btn-primary') || [])
                    .filter((el) => el.offsetParent !== null);
                const primaryBg = visiblePrimaryCtas[0] ? getComputedStyle(visiblePrimaryCtas[0]).backgroundColor : '';
                const stepCard = document.querySelector('.ic-node[data-node-id="step-1-search"]');
                const stepCardText = stepCard ? stepCard.textContent : '';
                const hasLongRunBanner = Boolean(document.querySelector('.ic-long-run-float'));
                const panelVisibleTextWithoutDetails = (() => {
                    if (!panel) return '';
                    const clone = panel.cloneNode(true);
                    clone.querySelectorAll('details').forEach((d) => d.remove());
                    return clone.textContent || '';
                })();
                return {
                    pillText: pill ? pill.textContent.trim() : '',
                    title,
                    badges,
                    detailsOpen: details ? Boolean(details.open) : null,
                    rawXpathHiddenOutsideDetails: !panelVisibleTextWithoutDetails.includes('//XCUIElementTypeTable'),
                    primaryCtaCount: visiblePrimaryCtas.length,
                    primaryBg,
                    stepCardText,
                    hasLongRunBanner,
                };
            })()"""
        )
        self.assertEqual(diag_info["pillText"], "Intervention required", f"Unexpected #status-pill: {diag_info}")
        self.assertIn("Intervention needed", diag_info["stepCardText"], f"Expected Intervention needed on node card: {diag_info}")
        self.assertFalse(diag_info["hasLongRunBanner"], "60s long-run banner must not show during fast missing-element pause.")
        self.assertTrue(
            "SearchCell" in diag_info["title"] or "Apple Maps" in diag_info["title"],
            f"Headline should reference SearchCell or Apple Maps: {diag_info}",
        )
        self.assertIn("Fast missing-element failure", diag_info["badges"], f"Missing fast-failure badge: {diag_info}")
        self.assertFalse(diag_info["detailsOpen"], "Technical diagnostics <details> must default collapsed.")
        with self.subTest("PartA_J1_raw_xpath_hidden_outside_details"):
            self.assertTrue(
                diag_info["rawXpathHiddenOutsideDetails"],
                f"Raw XPath must be hidden until <details> is expanded; headline={diag_info['title']!r}",
            )
        self.assertEqual(diag_info["primaryCtaCount"], 1, f"Expected single solid primary CTA: {diag_info}")
        self.assertEqual(diag_info["primaryBg"], "rgb(28, 66, 134)", f"Primary CTA must be Deep Lyons Blue #1C4286: {diag_info}")

        cdp.screenshot_png(shot_dir / "intervention_searchcell_light_1366x768.png")

        self._set_theme("dark")
        cdp.screenshot_png(shot_dir / "intervention_searchcell_dark_1366x768.png")
        self._set_theme("light")

        # Expand technical diagnostics <details> and verify raw XPath appears cleanly.
        cdp.eval_js("document.querySelector('#intervention-panel-root details.ic-int-tech-details summary').click(); true;")
        time.sleep(0.15)
        expanded_tech = cdp.eval_js(
            """(() => {
                const d = document.querySelector('#intervention-panel-root details.ic-int-tech-details');
                return { open: Boolean(d?.open), text: d ? d.textContent : '' };
            })()"""
        )
        self.assertTrue(expanded_tech["open"])
        self.assertIn("//XCUIElementTypeTable", expanded_tech["text"])
        cdp.screenshot_png(shot_dir / "intervention_searchcell_details_light_1366x768.png")
        cdp.eval_js("document.querySelector('#intervention-panel-root details.ic-int-tech-details summary').click(); true;")
        time.sleep(0.1)

        # Journey 2: Assisted retry (two-step preview -> confirm).
        cdp.eval_js("document.querySelector('#ic-int-tab-assisted_execute').click(); true;")
        _wait_until(
            lambda: cdp.eval_js("Boolean(document.querySelector('#ic-int-pane-assisted_execute'))"),
            "Assisted retry tab pane rendered",
            timeout=8.0,
        )
        # Verify Step 1 has no direct submit button (two-step preview gate).
        has_direct_submit_step1 = cdp.eval_js(
            "Boolean(document.querySelector('#ic-int-pane-assisted_execute [data-int-submit=\"assisted_execute\"]'))"
        )
        self.assertFalse(has_direct_submit_step1, "Assisted retry Step 1 must not allow direct submit before preview.")

        cdp.eval_js(
            """(() => {
                const setVal = (sel, val) => {
                    const el = document.querySelector(sel);
                    if (!el) throw new Error('Missing input: ' + sel);
                    el.value = val;
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                };
                setVal('[data-int-override="search_string"]', 'Warwick Castle Gatehouse');
                setVal('#ic-int-operator', 'Dr. A. Reid');
                setVal('#ic-int-note', 'Cleared Apple Maps welcome sheet and refined search query.');
                const chk = document.querySelector('[data-int-check="screenReadyConfirmed"]');
                if (chk && !chk.checked) {
                    chk.checked = true;
                    chk.dispatchEvent(new Event('change', { bubbles: true }));
                }
                document.querySelector('[data-int-assisted-step="preview"]').click();
                return true;
            })()"""
        )
        _wait_until(
            lambda: cdp.eval_js("Boolean(document.querySelector('[data-int-submit=\"assisted_execute\"]'))"),
            "Assisted retry Step 2 preview rendered",
            timeout=8.0,
        )
        preview_gate_disabled = cdp.eval_js(
            "Boolean(document.querySelector('[data-int-submit=\"assisted_execute\"]').disabled)"
        )
        self.assertTrue(preview_gate_disabled, "Preview confirmed gate must disable submit until checkbox is ticked.")
        cdp.screenshot_png(shot_dir / "intervention_assisted_preview_1366x768.png")

        # Tick previewConfirmed and submit assisted retry.
        cdp.eval_js(
            """(() => {
                const chk = document.querySelector('[data-int-check="previewConfirmed"]');
                chk.checked = true;
                chk.dispatchEvent(new Event('change', { bubbles: true }));
                return true;
            })()"""
        )
        time.sleep(0.1)
        self.assertFalse(
            cdp.eval_js("Boolean(document.querySelector('[data-int-submit=\"assisted_execute\"]').disabled)"),
            "Approve assisted retry button should enable after ticking previewConfirmed.",
        )
        cdp.eval_js("document.querySelector('[data-int-submit=\"assisted_execute\"]').click(); true;")

        # Wait for panel to close cleanly (fail fast if panel shows an inline error).
        def _assisted_resolved_or_err() -> str:
            err = cdp.eval_js("(document.querySelector('#intervention-panel-root .ic-int-error')?.textContent || '').trim()")
            if err:
                raise AssertionError(f"Assisted retry submission failed in UI: {err}")
            closed = cdp.eval_js("!document.querySelector('#intervention-panel-root .ic-int-panel')")
            return "closed" if closed else ""

        _wait_until(_assisted_resolved_or_err, "Assisted retry submitted and panel closed", timeout=15.0)
        run1_done = _wait_run_state(run1_id, {"completed", "completed_with_review", "failed"})
        self.assertIn(run1_done["state"], {"completed", "completed_with_review"}, f"Run 1 did not finish cleanly: {run1_done}")

        assisted_search_calls = [c for c in j1_calls if c["action"] == "search_place" and c["attempt"] == 2]
        self.assertEqual(len(assisted_search_calls), 1, f"Expected second search_place call with override: {j1_calls}")
        self.assertEqual(
            assisted_search_calls[0]["params"].get("search_string"),
            "Warwick Castle Gatehouse",
            f"Controlled double did not receive validated override: {assisted_search_calls}",
        )

        # Verify Journal Inspector shows Assisted recovery provenance.
        self._switch_workspace("journal")
        def _select_journal_row_with_provenance(needle: str) -> str:
            cdp.eval_js("document.querySelector('[data-ov-action=\"refresh\"], [data-ov-refresh]')?.click(); true;")
            time.sleep(0.3)
            row_ids = cdp.eval_js(
                "Array.from(document.querySelectorAll('[data-ov-row]')).map((r) => r.getAttribute('data-ov-row') || '').filter(Boolean)"
            ) or []
            for rid in row_ids:
                cdp.eval_js(
                    f"""(() => {{
                        const row = document.querySelector('[data-ov-row="{rid}"]');
                        const btn = row?.querySelector('[data-ov-action="inspect-row"]');
                        if (btn) btn.click();
                        else if (row) row.click();
                        return true;
                    }})()"""
                )
                time.sleep(0.14)
                txt = cdp.eval_js(
                    "(document.querySelector('#ov-inspector-pane [data-ov-intervention-provenance]')?.textContent || '').trim()"
                ) or ""
                if needle in txt:
                    return txt
            return ""

        assisted_prov_text = _wait_until(
            lambda: _select_journal_row_with_provenance("Assisted recovery"),
            "Journal Inspector intervention provenance card rendered for Assisted recovery",
            timeout=20.0,
            interval=0.5,
        )
        self.assertIn("Assisted recovery", assisted_prov_text)

        # ==============================================================
        # Journey 3: Skip step & dependents (Blast-Radius Preview)
        # ==============================================================
        j3_executed_actions: list[str] = []

        def _exec_always_fail_search(cfg: dict[str, Any], _serial: str, node_out: Path, _timeout_s: float, _cancel: Any):
            act, params = _extract_step_action_and_inputs(cfg)
            j3_executed_actions.append(act)
            if act == "search_place":
                _write_results_json(node_out, f"step-01-{act}", {
                    "status": "FAIL",
                    "observation": SEARCHCELL_ERROR,
                    "error": SEARCHCELL_ERROR,
                    "duration_ms": 13000,
                    "diagnostics": {
                        "exception_type": "NoSuchElementException",
                        "exception_message": SEARCHCELL_ERROR,
                        "execution_stage": "activity_attempted",
                        "outcome_status": "reported_result",
                        "duration_ms": 13000,
                    },
                })
                return (1, SEARCHCELL_ERROR)
            _write_results_json(node_out, f"step-01-{act}", {
                "status": "PASS",
                "observation": f"{act} succeeded",
                "duration_ms": 700,
            })
            return (0, f"PASS {act}")

        run2 = scenario_engine.start_scenario_execution(
            INTERVENTION_SCENARIO_ID,
            mode="complete",
            confirmed_physical_artifacts=True,
            skip_live_check=True,
            node_executor=_exec_always_fail_search,
            interactive_recovery=True,
        )
        run2_id = run2["id"]
        _wait_run_state(run2_id, {"awaiting_intervention"})
        _attach_browser_to_active_run()

        cdp.eval_js("document.querySelector('#ic-int-tab-skip_with_dependents').click(); true;")
        _wait_until(
            lambda: cdp.eval_js("Boolean(document.querySelector('#ic-int-pane-skip_with_dependents .ic-int-blast-grid'))"),
            "Blast-radius preview rendered",
            timeout=8.0,
        )
        blast_info = cdp.eval_js(
            """(() => {
                const cols = Array.from(document.querySelectorAll('#ic-int-pane-skip_with_dependents .ic-int-blast-col'));
                return {
                    affectedText: cols[0] ? cols[0].textContent : '',
                    continuingText: cols[1] ? cols[1].textContent : '',
                    submitDisabled: Boolean(document.querySelector('[data-int-submit="skip_with_dependents"]')?.disabled),
                };
            })()"""
        )
        self.assertIn("Apple Maps Directions to Warwick", blast_info["affectedText"], f"Step 2 missing from affected list: {blast_info}")
        self.assertIn("Skipped (dependency)", blast_info["affectedText"])
        self.assertIn("Safari Visit Reference URL", blast_info["continuingText"], f"Step 3 missing from continuing list: {blast_info}")
        self.assertTrue(blast_info["submitDisabled"], "Skip submit must be disabled until blast-radius checkbox is confirmed.")
        cdp.screenshot_png(shot_dir / "intervention_blast_radius_1366x768.png")

        cdp.eval_js(
            """(() => {
                const note = document.querySelector('#ic-int-note');
                if (note) {
                    note.value = 'Skipping Maps branch so independent Safari step continues.';
                    note.dispatchEvent(new Event('input', { bubbles: true }));
                }
                const chk = document.querySelector('[data-int-check="blastConfirmed"]');
                chk.checked = true;
                chk.dispatchEvent(new Event('change', { bubbles: true }));
                document.querySelector('[data-int-submit="skip_with_dependents"]').click();
                return true;
            })()"""
        )
        _wait_until(
            lambda: cdp.eval_js("!document.querySelector('#intervention-panel-root .ic-int-panel')"),
            "Skip decision submitted and panel closed",
            timeout=15.0,
        )
        run2_done = _wait_run_state(run2_id, {"completed", "completed_with_review", "failed"})
        n1 = run2_done["nodes"]["step-1-search"]
        n2 = run2_done["nodes"]["step-2-directions"]
        n3 = run2_done["nodes"]["step-3-safari"]
        self.assertEqual(n1["state"], "skipped")
        self.assertEqual(n1["skip_reason"], "operator_skipped")
        self.assertIn("SearchCell", n1["error"], "Step 1 must preserve its original SearchCell failure error.")
        self.assertEqual(n2["state"], "skipped")
        self.assertEqual(n2["skip_reason"], "dependency_skipped")
        self.assertEqual(n3["state"], "passed", f"Independent Step 3 must execute and pass: {n3}")
        self.assertIn("visit_url_new_tab", j3_executed_actions)
        self.assertNotIn("get_directions", j3_executed_actions)

        # ==============================================================
        # Journey 4: Manual substitution (epistemic provenance)
        # ==============================================================
        run3 = scenario_engine.start_scenario_execution(
            INTERVENTION_SCENARIO_ID,
            mode="complete",
            confirmed_physical_artifacts=True,
            skip_live_check=True,
            node_executor=_exec_always_fail_search,
            interactive_recovery=True,
        )
        run3_id = run3["id"]
        _wait_run_state(run3_id, {"awaiting_intervention"})
        _attach_browser_to_active_run()

        cdp.eval_js("document.querySelector('#ic-int-tab-manual_substitute').click(); true;")
        _wait_until(
            lambda: cdp.eval_js("Boolean(document.querySelector('#ic-int-pane-manual_substitute .ic-int-epistemic-banner'))"),
            "Manual substitution pane and epistemic notice rendered",
            timeout=8.0,
        )
        epistemic_text = cdp.eval_js(
            "(document.querySelector('#ic-int-pane-manual_substitute .ic-int-epistemic-banner')?.textContent || '').trim()"
        )
        self.assertIn(
            "Recorded as operator-reported manual activity. Canvas did not run or independently verify this step.",
            epistemic_text,
        )

        cdp.eval_js(
            """(() => {
                const setVal = (sel, val, evName = 'input') => {
                    const el = document.querySelector(sel);
                    if (!el) throw new Error('Missing control: ' + sel);
                    el.value = val;
                    el.dispatchEvent(new Event(evName, { bubbles: true }));
                };
                setVal('#ic-int-operator', 'Dr. A. Reid');
                setVal('#ic-int-manual-outcome', 'observed', 'change');
                setVal('#ic-int-note', 'Typed Warwick Castle manually in Apple Maps and verified results list on handset.');
                setVal('#ic-int-evidence-ref', 'CAM-BENCH-2027-01-01-004.jpg');
                const chk = document.querySelector('[data-int-check="acknowledgedOperatorReported"]');
                chk.checked = true;
                chk.dispatchEvent(new Event('change', { bubbles: true }));
                document.querySelector('[data-int-submit="manual_substitute"]').click();
                return true;
            })()"""
        )
        _wait_until(
            lambda: cdp.eval_js("!document.querySelector('#intervention-panel-root .ic-int-panel')"),
            "Manual substitution submitted and panel closed",
            timeout=15.0,
        )
        run3_done = _wait_run_state(run3_id, {"completed", "completed_with_review", "failed"})
        self.assertIn(run3_done["state"], {"completed", "completed_with_review"})

        # Open Journal, select substituted entry, inspect provenance in Light and Dark themes.
        self._switch_workspace("journal")
        manual_prov_text = _wait_until(
            lambda: _select_journal_row_with_provenance("Manual substitution (operator-reported)"),
            "Journal Inspector intervention provenance rendered for Manual substitution",
            timeout=20.0,
            interval=0.5,
        )
        self.assertIn("Manual substitution (operator-reported)", manual_prov_text)
        self.assertIn("Not independently verified", manual_prov_text)

        self._set_theme("light")
        cdp.screenshot_png(shot_dir / "journal_intervention_provenance_light_1366x768.png")
        self._set_theme("dark")
        cdp.screenshot_png(shot_dir / "journal_intervention_provenance_dark_1366x768.png")
        self._set_theme("light")

        # ==============================================================
        # Journey 5: Uncertain physical effect replay guard + Stop run
        # ==============================================================
        def _exec_uncertain(cfg: dict[str, Any], _serial: str, node_out: Path, _timeout_s: float, _cancel: Any):
            act, _ = _extract_step_action_and_inputs(cfg)
            if act == "search_place":
                msg = "WDA session disconnected after tap dispatch; physical effect on handset uncertain."
                _write_results_json(node_out, f"step-01-{act}", {
                    "status": "INCONCLUSIVE",
                    "observation": msg,
                    "error": msg,
                    "duration_ms": 4200,
                    "diagnostics": {
                        "exception_type": "TransportLostError",
                        "exception_message": msg,
                        "execution_stage": "activity_observed_completed",
                        "outcome_status": "uncertain_outcome",
                        "uncertain_physical_effect": True,
                        "duration_ms": 4200,
                    },
                })
                return (1, msg)
            _write_results_json(node_out, f"step-01-{act}", {"status": "PASS", "observation": "ok", "duration_ms": 500})
            return (0, "PASS")

        run4 = scenario_engine.start_scenario_execution(
            INTERVENTION_SCENARIO_ID,
            mode="complete",
            confirmed_physical_artifacts=True,
            skip_live_check=True,
            node_executor=_exec_uncertain,
            interactive_recovery=True,
        )
        run4_id = run4["id"]
        _wait_run_state(run4_id, {"awaiting_intervention"})
        _attach_browser_to_active_run()

        uncertain_ui = cdp.eval_js(
            """(() => {
                const panel = document.querySelector('#intervention-panel-root .ic-int-panel');
                const badges = Array.from(panel?.querySelectorAll('.ic-int-badge') || []).map((el) => el.textContent.trim());
                const retryTab = document.querySelector('#ic-int-tab-retry_step');
                const retryTabDisabled = Boolean(retryTab?.disabled || retryTab?.getAttribute('aria-disabled') === 'true');
                retryTab?.click();
                const retryNotice = (document.querySelector('#ic-int-pane-retry_step .ic-int-notice-blocked')?.textContent || '').trim();
                const retrySubmit = document.querySelector('#ic-int-pane-retry_step [data-int-submit="retry_step"]');
                const retrySubmitDisabledOrAbsent = !retrySubmit || Boolean(retrySubmit.disabled);
                const assistedTab = document.querySelector('#ic-int-tab-assisted_execute');
                const assistedTabDisabled = Boolean(assistedTab?.disabled || assistedTab?.getAttribute('aria-disabled') === 'true');
                assistedTab?.click();
                const assistedNotice = (document.querySelector('#ic-int-pane-assisted_execute .ic-int-notice-blocked')?.textContent || '').trim();
                const assistedSubmit = document.querySelector('#ic-int-pane-assisted_execute [data-int-submit="assisted_execute"]');
                const assistedSubmitDisabledOrAbsent = !assistedSubmit || Boolean(assistedSubmit.disabled);
                return {
                    badges,
                    retryTabDisabled,
                    assistedTabDisabled,
                    retrySubmitDisabledOrAbsent,
                    assistedSubmitDisabledOrAbsent,
                    retryNotice,
                    assistedNotice,
                };
            })()"""
        )
        self.assertIn("Uncertain physical effect", uncertain_ui["badges"], f"Missing uncertain badge: {uncertain_ui}")
        self.assertTrue(uncertain_ui["retrySubmitDisabledOrAbsent"], f"Retry must be blocked on uncertain effect: {uncertain_ui}")
        self.assertTrue(uncertain_ui["assistedSubmitDisabledOrAbsent"], f"Assisted retry must be blocked on uncertain effect: {uncertain_ui}")
        self.assertTrue(uncertain_ui["retryNotice"], f"Expected visible explanation for blocked retry: {uncertain_ui}")
        self.assertTrue(uncertain_ui["assistedNotice"], f"Expected visible explanation for blocked assisted retry: {uncertain_ui}")

        # Click Stop run with confirm and verify run ends cleanly as cancelled.
        cdp.eval_js("document.querySelector('#ic-int-tab-stop_run').click(); true;")
        _wait_until(
            lambda: cdp.eval_js("Boolean(document.querySelector('[data-int-submit=\"stop_run\"]'))"),
            "Stop run tab rendered",
            timeout=8.0,
        )
        self.assertTrue(
            cdp.eval_js("Boolean(document.querySelector('[data-int-submit=\"stop_run\"]').disabled)"),
            "Stop run button must require confirmation checkbox.",
        )
        cdp.eval_js(
            """(() => {
                const chk = document.querySelector('[data-int-check="stopConfirmed"]');
                chk.checked = true;
                chk.dispatchEvent(new Event('change', { bubbles: true }));
                document.querySelector('[data-int-submit="stop_run"]').click();
                return true;
            })()"""
        )
        _wait_until(
            lambda: cdp.eval_js("!document.querySelector('#intervention-panel-root .ic-int-panel')"),
            "Stop run submitted and panel closed",
            timeout=15.0,
        )
        run4_done = _wait_run_state(run4_id, {"cancelled", "failed", "completed_with_review"})
        # Conservative safety invariant: cancelling after an uncertain_outcome step yields
        # completed_with_review with stop_requested=True so operators never mistake it for zero side effects.
        self.assertEqual(run4_done["state"], "completed_with_review", f"Expected conservative completed_with_review after uncertain stop_run: {run4_done}")
        self.assertTrue(run4_done.get("fitness", {}).get("stop_requested"), f"Expected stop_requested=True: {run4_done}")
        self.assertIsNone(run4_done.get("pending_intervention"))
        self.assertEqual(run4_done["interventions"][0]["decision"], "stop_run")
        self.assertEqual(set(run4_done.get("unattempted_node_ids") or []), {"step-2-directions", "step-3-safari"})

        # ==============================================================
        # Journey 6: Excel-independent export check (csv, jsonl, html, manifest, package)
        # ==============================================================
        auth_headers = {"X-PUMA-Token": self._csrf_token}

        st_csv, _, raw_csv = _http_request(
            f"{self._base_url}api/scenario-runs/{run2_id}/export.csv",
            headers=auth_headers,
        )
        self.assertEqual(st_csv, 200)
        csv_rows = list(csv.DictReader(io.StringIO(raw_csv.decode("utf-8"))))
        self.assertTrue(csv_rows, "Scenario run CSV export returned no rows.")
        csv_blob = raw_csv.decode("utf-8")
        self.assertIn("operator_skipped", csv_blob)
        self.assertIn("dependency_skipped", csv_blob)

        st_jsonl, _, raw_jsonl = _http_request(
            f"{self._base_url}api/scenario-runs/{run3_id}/export.jsonl",
            headers=auth_headers,
        )
        self.assertEqual(st_jsonl, 200)
        jsonl_text = raw_jsonl.decode("utf-8")
        self.assertIn("manual_substitution", jsonl_text)
        self.assertIn("Dr. A. Reid", jsonl_text)

        st_manifest, _, raw_manifest = _http_request(
            f"{self._base_url}api/scenario-runs/{run3_id}/export.json",
            headers=auth_headers,
        )
        self.assertEqual(st_manifest, 200)
        manifest_obj = json.loads(raw_manifest.decode("utf-8"))
        self.assertTrue(manifest_obj.get("interventions"), f"Manifest missing interventions list: {manifest_obj.keys()}")

        st_html, _, raw_html = _http_request(
            f"{self._base_url}api/journal/export",
            method="POST",
            body={"scope": "all_phones", "formats": ["html_dossier"]},
            headers=auth_headers,
        )
        self.assertEqual(st_html, 200)
        html_text = raw_html.decode("utf-8", errors="replace")
        self.assertIn("Interactive intervention provenance", html_text)
        self.assertIn("manual_substitution", html_text)
        self.assertIn("assisted_recovery", html_text)
        self.assertIn("dependency_skipped", html_text)

        st_pkg, _, raw_pkg = _http_request(
            f"{self._base_url}api/journal/export",
            method="POST",
            body={"scope": "all_phones", "formats": ["package"]},
            headers=auth_headers,
        )
        self.assertEqual(st_pkg, 200)
        with zipfile.ZipFile(io.BytesIO(raw_pkg), "r") as zf:
            names = set(zf.namelist())
            self.assertIn("SHA256SUMS.txt", names)
            joined = ""
            for nm in names:
                if nm.endswith((".csv", ".jsonl", ".json", ".html")):
                    joined += zf.read(nm).decode("utf-8", errors="replace")
            self.assertIn("manual_substitution", joined)
            self.assertIn("assisted_recovery", joined)
            self.assertIn("operator_skipped", joined)

        self._assert_no_runtime_errors("intervention_recovery_journeys")


if __name__ == "__main__":
    unittest.main()
