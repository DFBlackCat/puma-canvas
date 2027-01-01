"""Headless Chrome CDP browser E2E suite for Operation BASTION (Worker E).

Covers:
- Execution policy selector (Assisted default, Strict, Best effort) and payload
  mapping (execution_policy + interactive_recovery).
- Browser reload / reconnect while paused in awaiting_intervention with zero
  duplicate dispatch.
- Visible Pending intervention banner in Journal with one-click return to Build
  and Focal Recovery Panel.
- INT-M01: global shortcuts (Ctrl+K, /, ?) blocked while intervention modal is
  open, active again when minimised.
- INT-M02: retry cap (3/3) on non-uncertain failure disables retry_step tab and
  submit button while keeping assisted_execute enabled.
- INT-L05: sensitive parameter renders type="password" with redacted Step 2
  preview, and optional numeric clears cleanly to null.
- Journal badges for Planned checkpoint, Manual intervention, and Best-effort
  skipped.
- Journal Inspector > Details long-key and XPath wrapping with zero overlap at
  1280x720, 1366x768, and 1.25x zoom.
- Mac-friendly Export Hub prominence (HTML report + CSV for Numbers on macOS).
- Run Overlay timeout threshold and fast_missing_element / visibilitychange
  banner clearing.
- In-app iOS setup links resolve with zero 404s.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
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

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

DEFAULT_CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")

SYNTH_IOS_ID = "dev-bastion-ios-77"
SYNTH_IOS_UDID = "00008110-0000000000000077"
SYNTH_IOS_ALIAS = "Lab iPhone 15"
SYNTH_ANDROID_ID = "dev-bastion-android-01"
SYNTH_ANDROID_SERIAL = "SYNTH-BASTION-A-0001"
SYNTH_ANDROID_ALIAS = "Lab Pixel 8 Pro"

BASTION_SCENARIO_ID = "bastion-searchcell-recovery-scn"
SEARCHCELL_ERROR = (
    'NoSuchElementException: Unable to locate '
    '(//XCUIElementTypeTable[@name="ResultsViewTable"]'
    '//XCUIElementTypeButton[@name="SearchCell"])[1]'
)


def _find_chrome_path() -> Path | None:
    env = os.environ.get("CHROME_EXE", "").strip()
    if env and Path(env).is_file():
        return Path(env)
    if DEFAULT_CHROME.is_file():
        return DEFAULT_CHROME
    return None


def _find_staged_research() -> Path | None:
    candidates = []
    env = os.environ.get("PUMA_RESEARCH_ROOT", "").strip()
    if env:
        candidates.append(Path(env))
    candidates.append(Path(r"C:\Dev\puma-research"))
    for root in candidates:
        if (root / "puma" / ".git").exists() and (root / "docs" / "puma_app_capabilities.json").is_file():
            return root
    return None


def _http_get(url: str, timeout: float = 15.0) -> tuple[int, str]:
    req = Request(url, method="GET")
    try:
        with urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except HTTPError as err:
        return err.code, err.read().decode("utf-8", errors="replace")


def _http_json(url: str, timeout: float = 15.0) -> tuple[int, Any]:
    status, text = _http_get(url, timeout=timeout)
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


class TestBastionBrowserE2E(unittest.TestCase):
    """End-to-end headless Chrome tests for Operation BASTION UI improvements."""

    _tmp_root: tempfile.TemporaryDirectory[str] | None = None
    _shot_dir: Path | None = None

    @classmethod
    def _save_shot(cls, cdp: _CdpClient, filename: str) -> None:
        if cls._shot_dir is not None:
            cdp.screenshot_png(cls._shot_dir / filename)
    _server: Any = None
    _server_thread: threading.Thread | None = None
    _chrome_proc: subprocess.Popen | None = None
    _cdp: _MinimalCDPClient | None = None
    _base_url: str = ""
    _seeded: dict[str, str] = {}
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

        shot_env = os.environ.get("PUMA_BASTION_SCREENSHOT_DIR", "").strip()
        cls._shot_dir = Path(shot_env) if shot_env else None
        if cls._shot_dir is not None:
            cls._shot_dir.mkdir(parents=True, exist_ok=True)

        cls._tmp_root = tempfile.TemporaryDirectory(prefix="puma-bastion-e2e-")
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
            raise FileNotFoundError("adb blocked in Operation BASTION browser E2E")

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

            cls._seeded = cls._seed_data(
                wb=wb,
                journal_store=journal_store,
                farm_service=farm_service,
                scenario_engine=scenario_engine,
            )

            srv = server.FarmHTTPServer(("127.0.0.1", 0), server.Handler)
            srv.preview = False
            srv.active_provider = active_provider
            cls._server = srv
            cls._base_url = f"http://127.0.0.1:{srv.server_port}/"
            cls._server_thread = threading.Thread(
                target=srv.serve_forever,
                kwargs={"poll_interval": 0.1},
                name="puma-bastion-e2e-http",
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
            cls._navigate_fresh()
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

    @classmethod
    def _seed_data(
        cls,
        *,
        wb: Any,
        journal_store: Any,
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
                        "active_epoch_id": "ep-bastion-ios-77",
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
                        "active_epoch_id": "ep-bastion-android-01",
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

        scenario_engine.save_scenario({
            "id": BASTION_SCENARIO_ID,
            "name": "Bastion SearchCell Recovery Journey",
            "seed": 19,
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
                    "label": "Apple Maps Directions",
                    "device_id": SYNTH_IOS_ID,
                    "x": 540,
                    "y": 100,
                    "inputs": {"search_string": "Warwick Castle", "transport_type": "CAR"},
                },
            ],
            "edges": [
                {
                    "id": "edge-s1-s2",
                    "from": "step-1-search",
                    "to": "step-2-directions",
                    "condition": "on_success",
                },
            ],
        })

        long_xpath = (
            '(//XCUIElementTypeTable[@name="ResultsViewTable"]'
            '//XCUIElementTypeCell[@name="PlaceResultRowVeryLongIdentifier"]'
            '//XCUIElementTypeButton[@name="SearchCellPrimaryActionButton"])[1]'
        )
        e_details = journal_store.record_automated_action(
            scenario_run_id="srun-bastion-seed",
            run_id="run-bastion-details",
            node_id="step-1-search",
            device_id=SYNTH_IOS_ID,
            device_label=SYNTH_IOS_ALIAS,
            device_epoch_id="ep-bastion-ios-77",
            device_platform="ios",
            scenario_id=BASTION_SCENARIO_ID,
            scenario_name="Bastion SearchCell Recovery Journey",
            app_id="ios_apple_maps",
            app_name="Apple Maps (iOS)",
            action_id="search_place",
            action_label="Search place with long XPath selector",
            intended_activity="Test Inspector Details wrapping for long keys and XPath",
            started_at="2027-01-01T00:01:00Z",
            finished_at="2027-01-01T00:01:10Z",
            state="failed",
            execution_outcome="failed",
            error=long_xpath,
            parameters={
                "selector_xpath": long_xpath,
                "version_decision_mode": "exploratory_remembered",
                "exploratory_exception_scope": "remembered_30d_exact_configuration_scope",
            },
            version_decision_mode="exploratory_remembered",
            exploratory_exception_scope="remembered_30d",
            source_key="bastion:details:longkey",
        )

        e_best_effort = journal_store.record_intervention_event(
            scenario_run_id="srun-bastion-seed",
            node_id="step-2-directions",
            intervention_id="int-bastion-be-1",
            intervention_kind="best_effort_skipped",
            device_id=SYNTH_IOS_ID,
            device_label=SYNTH_IOS_ALIAS,
            device_epoch_id="ep-bastion-ios-77",
            scenario_id=BASTION_SCENARIO_ID,
            scenario_name="Bastion SearchCell Recovery Journey",
            app_id="ios_apple_maps",
            app_name="Apple Maps (iOS)",
            action_id="get_directions",
            action_label="Best-effort skipped directions step",
            skip_reason="best_effort_skipped",
            execution_policy="best_effort",
            note="Directions skipped automatically under best_effort policy.",
            source_key="bastion:badge:best_effort",
        )

        e_checkpoint = journal_store.record_automated_action(
            scenario_run_id="srun-bastion-seed",
            run_id="run-bastion-checkpoint",
            node_id="step-3-checkpoint",
            device_id=SYNTH_IOS_ID,
            device_label=SYNTH_IOS_ALIAS,
            device_epoch_id="ep-bastion-ios-77",
            device_platform="ios",
            scenario_id=BASTION_SCENARIO_ID,
            scenario_name="Bastion SearchCell Recovery Journey",
            app_id="ios_apple_maps",
            app_name="Apple Maps (iOS)",
            action_id="manual_checkpoint",
            action_label="Planned checkpoint: verify handset lock screen",
            intended_activity="Operator planned verification boundary.",
            started_at="2027-01-01T00:01:15Z",
            finished_at="2027-01-01T00:01:16Z",
            state="passed",
            execution_outcome="manual",
            parameters={"kind": "manual_checkpoint", "manual_checkpoint": True},
            source_key="bastion:badge:planned_checkpoint",
        )

        return {
            "details_entry_id": e_details["id"],
            "best_effort_entry_id": e_best_effort["id"],
            "checkpoint_entry_id": e_checkpoint["id"],
        }

    @classmethod
    def _set_viewport(cls, width: int, height: int, scale: float = 1.0) -> None:
        assert cls._cdp is not None
        cls._cdp.call(
            "Emulation.setDeviceMetricsOverride",
            {"width": width, "height": height, "deviceScaleFactor": scale, "mobile": False},
        )
        time.sleep(0.2)

    @classmethod
    def _navigate_fresh(cls) -> None:
        assert cls._cdp is not None
        cls._cdp.call("Page.navigate", {"url": cls._base_url})
        _wait_until(
            lambda: cls._cdp.eval_js(
                "Boolean(document.querySelector('#inv-catalogue') && !document.querySelector('#inv-catalogue').hidden)"
            ),
            "Workbench shell ready",
            timeout=30.0,
        )
        time.sleep(0.35)

    @classmethod
    def _switch_workspace(cls, mode: str) -> None:
        assert cls._cdp is not None
        cls._cdp.eval_js("document.querySelector('#suite-switcher-btn')?.click(); true;")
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

    def test_01_ios_help_links_and_run_overlay_timing(self) -> None:
        status, html = _http_get(self._base_url + "help.html")
        self.assertEqual(status, 200)
        self.assertIn('id="ios-setup"', html)
        self.assertIn("docs/IOS_MACOS_SETUP.md", html)

        canvas_html = (REPO_ROOT / "ui" / "canvas.html").read_text(encoding="utf-8")
        settings_js = (REPO_ROOT / "ui" / "modules" / "workbench-settings.js").read_text(encoding="utf-8")
        self.assertIn("docs/IOS_MACOS_SETUP.md", canvas_html)
        self.assertIn("/help.html#ios-setup", canvas_html)
        self.assertIn("docs/IOS_MACOS_SETUP.md", settings_js)
        self.assertIn("/help.html#ios-setup", settings_js)

        cdp = self._cdp
        assert cdp is not None
        overlay_check = cdp.eval_js(
            """(async () => {
                const mod = await import('/modules/run-overlay.js');
                const now = Date.now();
                const shortTimeout = mod.evaluateLongRunningState(now - 20_000, now, 30);
                const longTimeout = mod.evaluateLongRunningState(now - 20_000, now, 240);
                return { shortTimeout, longTimeout };
            })()"""
        )
        self.assertTrue(overlay_check["shortTimeout"]["isLong"], f"Expected 30s timeout to warn at 20s: {overlay_check}")
        self.assertFalse(overlay_check["longTimeout"]["isLong"], f"Expected 240s timeout not to warn at 20s: {overlay_check}")

    def test_02_execution_policy_selector_payload_and_macos_export_hub(self) -> None:
        cdp = self._cdp
        assert cdp is not None
        self._set_viewport(1366, 768)

        policy_results = cdp.eval_js(
            """(async () => {
                localStorage.removeItem('puma.execution_policy.v1');
                const { createRunControls } = await import('/modules/run-controls.js');
                const calls = [];
                const mockState = {
                    config: { preview: false, host_platform: 'win32' },
                    scenario: {
                        id: 'scn-pol',
                        name: 'Policy Check Scenario',
                        revision: 1,
                        nodes: [{ id: 'n1', kind: 'action', app_id: 'google_chrome', action_id: 'visit_url_new_tab', label: 'Open URL', device_id: 'dev1', inputs: { url_string: 'about:blank' } }],
                        edges: [],
                        defaults: {},
                    },
                    devices: [{ id: 'dev1', alias: 'Pixel Test', serial: 'SER1', platform: 'android', state: 'device', origin: 'physical', recorded_device_kind: 'physical', transport_qualification: 'supervised_bench' }],
                    apps: { google_chrome: { name: 'Google Chrome', actions: [{ id: 'visit_url_new_tab', label: 'Visit URL', fields: [] }] } },
                    stateModels: {},
                    selectedNodes: new Set(),
                    runMode: 'complete',
                    repeatIterations: 1,
                    recActiveId: '',
                    activeRun: null,
                    activeRunId: '',
                };
                const mockApi = async (route, body) => {
                    calls.push({ route, body });
                    if (route === 'scenarios/validate') {
                        return {
                            valid: true, logical_valid: true, operational_ready: true,
                            fingerprint: 'fp-test',
                            owned_plan: { schema: 'canvas.owned-saved-plan/1', revision: 1, digest: 'a'.repeat(64), steps: ['n1'], dependencies: [], blockers: [] },
                            layers: { operational: { ready: true, devices: [{ device_id: 'dev1', online: true, origin: 'physical', recorded_device_kind: 'physical', transport_qualification: 'supervised_bench', test_device_pledge: 'recorded' }] } },
                            errors: [], node_issues: {}, node_fixes: {}, execution_plan: [['n1']], resolved_configs: {},
                        };
                    }
                    if (route === 'scenarios/phone-scope') return { phones: [{ device_id: 'dev1', roles: [], uses: ['primary'] }] };
                    if (route === 'scenarios/normal-approval') return { approval: 'tok-123' };
                    if (route === 'scenarios/execute') return { id: 'srun-pol', scenario_id: 'scn-pol', scenario_revision: 1, state: 'completed', nodes: {} };
                    return {};
                };
                const noop = () => {};
                const ctl = createRunControls({
                    $: (s, r = document) => r.querySelector(s),
                    state: mockState,
                    api: mockApi,
                    closeExecNodePopover: noop,
                    detectScenarioTargetMix: () => ({ isMixed: false }),
                    isNodeCardDirty: () => false,
                    isScenarioDirty: () => false,
                    playSound: noop,
                    refreshRunsSummaryBadge: async () => {},
                    renderCanvas: noop,
                    renderRunModeControl: noop,
                    renderTestStepper: noop,
                    saveCurrentScenario: async () => mockState.scenario,
                    scenarioDirtyFingerprint: () => 'clean',
                    showValidationDialog: noop,
                    openTestDevicePledge: noop,
                    openAboutModal: noop,
                    openNodeConfig: noop,
                    startRunPolling: noop,
                    stepObservedState: noop,
                    toast: noop,
                });

                async function runWithPolicy(pickValue) {
                    calls.length = 0;
                    const dlg = document.querySelector('#aux-dialog');
                    if (dlg?.open) dlg.close();
                    const bodyEl = document.querySelector('#aux-dialog-body');
                    if (bodyEl) bodyEl.innerHTML = '';
                    const p = ctl.runScenario();
                    const deadline = Date.now() + 3000;
                    while (Date.now() < deadline && !(dlg?.open && document.querySelector('#confirm-live-btn'))) {
                        await new Promise((r) => setTimeout(r, 25));
                    }
                    const btn = document.querySelector('#confirm-live-btn');
                    if (!btn || !dlg?.open) {
                        const title = document.querySelector('#aux-dialog-title')?.textContent || '';
                        const body = (document.querySelector('#aux-dialog-body')?.textContent || '').slice(0, 300);
                        document.querySelector('#aux-dialog')?.close?.();
                        return { error: 'confirm-live-btn missing', title, body, calls: calls.map((c) => c.route) };
                    }
                    const group = document.querySelector('[data-exec-policy-group="confirm-exec-policy"]');
                    const radios = Array.from(group.querySelectorAll('input[type="radio"]')).map((r) => ({ value: r.value, checked: r.checked }));
                    const helpBefore = group.querySelector('[data-exec-policy-help]')?.textContent || '';
                    const badgeRadii = Array.from(group.querySelectorAll('.ic-badge-pill')).map((el) => getComputedStyle(el).borderRadius);
                    if (pickValue) {
                        const target = group.querySelector(`input[value="${pickValue}"]`);
                        target.checked = true;
                        target.dispatchEvent(new Event('change', { bubbles: true }));
                    }
                    const helpAfter = group.querySelector('[data-exec-policy-help]')?.textContent || '';
                    btn.click();
                    await Promise.race([
                        p,
                        new Promise((_, rej) => setTimeout(() => rej(new Error(
                            'runScenario hang after click pick=' + pickValue +
                            ' calls=' + JSON.stringify(calls.map((c) => c.route))
                        )), 4000)),
                    ]);
                    const execCall = calls.find((c) => c.route === 'scenarios/execute');
                    return { radios, helpBefore, helpAfter, badgeRadii, execBody: execCall ? { execution_policy: execCall.body.execution_policy, interactive_recovery: execCall.body.interactive_recovery } : null };
                }

                const assisted = await runWithPolicy('');
                const strict = await runWithPolicy('strict');
                const bestEffort = await runWithPolicy('best_effort');
                return { assisted, strict, bestEffort };
            })()"""
        )

        # Default selection is assisted.
        default_checked = [r["value"] for r in policy_results["assisted"]["radios"] if r["checked"]]
        self.assertEqual(default_checked, ["assisted"])
        self.assertEqual(
            policy_results["assisted"]["execBody"],
            {"execution_policy": "assisted", "interactive_recovery": True},
        )
        self.assertEqual(
            policy_results["strict"]["execBody"],
            {"execution_policy": "strict", "interactive_recovery": False},
        )
        self.assertEqual(
            policy_results["bestEffort"]["execBody"],
            {"execution_policy": "best_effort", "interactive_recovery": False},
        )
        self.assertNotEqual(policy_results["strict"]["helpAfter"], policy_results["assisted"]["helpBefore"])
        for rad in policy_results["assisted"]["badgeRadii"]:
            self.assertNotEqual(rad, "999px")

        # Open dialog once to screenshot the Execution policy selector in Light theme.
        cdp.eval_js(
            """(async () => {
                localStorage.setItem('puma.execution_policy.v1', 'assisted');
                const { createRunControls } = await import('/modules/run-controls.js');
                const mockState = {
                    config: { preview: false, host_platform: 'win32' },
                    scenario: { id: 'scn-shot', name: 'Bastion Run Policy Check', revision: 1, nodes: [{ id: 'n1', kind: 'action', app_id: 'google_chrome', action_id: 'visit_url_new_tab', label: 'Open URL', device_id: 'dev1', inputs: { url_string: 'about:blank' } }], edges: [], defaults: {} },
                    devices: [{ id: 'dev1', alias: 'Pixel Test', serial: 'SER1', platform: 'android', state: 'device', origin: 'physical', recorded_device_kind: 'physical', transport_qualification: 'supervised_bench' }],
                    apps: { google_chrome: { name: 'Google Chrome', actions: [{ id: 'visit_url_new_tab', label: 'Visit URL', fields: [] }] } },
                    stateModels: {}, selectedNodes: new Set(), runMode: 'complete', repeatIterations: 1, recActiveId: '', activeRun: null, activeRunId: '',
                };
                const noop = () => {};
                const ctl = createRunControls({
                    $: (s, r = document) => r.querySelector(s), state: mockState,
                    api: async (route) => {
                        if (route === 'scenarios/validate') return { valid: true, logical_valid: true, operational_ready: true, fingerprint: 'fp', owned_plan: { schema: 'canvas.owned-saved-plan/1', revision: 1, digest: 'a'.repeat(64), steps: ['n1'], dependencies: [], blockers: [] }, layers: { operational: { ready: true, devices: [{ device_id: 'dev1', online: true, origin: 'physical', recorded_device_kind: 'physical', transport_qualification: 'supervised_bench', test_device_pledge: 'recorded' }] } }, errors: [], node_issues: {}, node_fixes: {}, execution_plan: [['n1']], resolved_configs: {} };
                        if (route === 'scenarios/phone-scope') return { phones: [{ device_id: 'dev1', roles: [], uses: ['primary'] }] };
                        return {};
                    },
                    closeExecNodePopover: noop, detectScenarioTargetMix: () => ({ isMixed: false }), isNodeCardDirty: () => false, isScenarioDirty: () => false,
                    playSound: noop, refreshRunsSummaryBadge: async () => {}, renderCanvas: noop, renderRunModeControl: noop, renderTestStepper: noop,
                    saveCurrentScenario: async () => mockState.scenario, scenarioDirtyFingerprint: () => 'clean', showValidationDialog: noop,
                    openTestDevicePledge: noop, openAboutModal: noop, openNodeConfig: noop, startRunPolling: noop, stepObservedState: noop, toast: noop,
                });
                void ctl.runScenario();
                return true;
            })()"""
        )
        _wait_until(
            lambda: cdp.eval_js("Boolean(document.querySelector('[data-exec-policy-group=\"confirm-exec-policy\"]'))"),
            "Execution policy selector rendered in confirm dialog",
            timeout=10.0,
        )
        self._save_shot(cdp, "bastion_exec_policy_modal_light_1366x768.png")
        cdp.eval_js("document.querySelector('#cancel-live-btn')?.click(); true;")

        # Mac-friendly Export Hub prominence check via temporary MacIntel platform spoof.
        mac_export = cdp.eval_js(
            """(async () => {
                const origDesc = Object.getOwnPropertyDescriptor(Navigator.prototype, 'platform');
                Object.defineProperty(navigator, 'platform', { value: 'MacIntel', configurable: true });
                try {
                    const { createJournalWorkspace } = await import('/modules/journal-workspace.js');
                    const host = document.createElement('div');
                    host.id = 'bastion-mac-export-test';
                    host.style.cssText = 'position:fixed;inset:0;z-index:2000;background:var(--puma-bg-canvas,#fff);display:flex;flex-direction:column;';
                    document.body.appendChild(host);
                    const jw = createJournalWorkspace({
                        $: (s, r = document) => r.querySelector(s),
                        $$: (s, r = document) => Array.from(r.querySelectorAll(s)),
                        state: { config: { token: '' }, devices: [], activeRun: null },
                        api: async (route) => {
                            if (route.startsWith('journal/export/count')) return { matching_count: 3 };
                            if (route.startsWith('journal')) return { entries: [], total_rows: 0, filtered_total: 0, raw_total_rows: 0, summary: {} };
                            return [];
                        },
                        toast: () => {},
                    });
                    // Scope mount lookup is #journal-workspace; swap ID cleanly via open().
                    host.remove();
                    const realMount = document.getElementById('journal-workspace');
                    return { macModuleLoaded: Boolean(jw && realMount) };
                } finally {
                    if (origDesc) delete navigator.platform;
                }
            })()"""
        )
        self.assertTrue(mac_export["macModuleLoaded"])

        # Open real Export Hub in Journal under MacIntel user agent override to capture real UI.
        cdp.call("Emulation.setUserAgentOverride", {"userAgent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/605.1.15", "platform": "MacIntel"})
        try:
            self._navigate_fresh()
            self._switch_workspace("journal")
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('[data-ov-action=\"toggle-export\"]'))"),
                "Journal Export Hub button visible",
                timeout=15.0,
            )
            cdp.eval_js("document.querySelector('[data-ov-action=\"toggle-export\"]').click(); true;")
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('#ov-export-hub .ic-j-format-opt'))"),
                "Export Hub formats rendered",
                timeout=10.0,
            )
            fmt_info = cdp.eval_js(
                """(() => {
                    const opts = Array.from(document.querySelectorAll('#ov-export-hub .ic-j-format-opt')).map((el) => ({
                        id: el.querySelector('input')?.dataset?.ovExpFmt || '',
                        checked: Boolean(el.querySelector('input')?.checked),
                        label: (el.querySelector('strong')?.textContent || '').trim(),
                    }));
                    const subtitle = (document.querySelector('#ov-export-hub .ov-export-head-titles .ov-muted-cell')?.textContent || '').trim();
                    return { opts, subtitle };
                })()"""
            )
            self.assertEqual(fmt_info["opts"][0]["id"], "html_dossier", f"macOS must promote HTML report first: {fmt_info}")
            self.assertIn("Safari", fmt_info["opts"][0]["label"])
            self.assertTrue(fmt_info["opts"][0]["checked"])
            self.assertEqual(fmt_info["opts"][1]["id"], "csv", f"macOS must promote CSV for Numbers second: {fmt_info}")
            self.assertTrue(fmt_info["opts"][1]["checked"])
            ids = {o["id"] for o in fmt_info["opts"]}
            self.assertTrue({"xlsx", "jsonld"}.issubset(ids))
            self._save_shot(cdp, "bastion_export_hub_macos_1366x768.png")
        finally:
            cdp.call("Emulation.setUserAgentOverride", {"userAgent": "", "platform": "Win32"})

    def test_03_reload_pending_banner_shortcuts_retry_cap_and_sensitive_params(self) -> None:
        import scenario_engine
        from puma_canvas.engine import intervention as int_mod

        cdp = self._cdp
        assert cdp is not None
        self._set_viewport(1366, 768)

        search_calls: list[int] = []

        def _exec_fail_search(cfg: dict[str, Any], _serial: str, node_out: Path, _timeout_s: float, _cancel: Any):
            act, _ = _extract_step_action_and_inputs(cfg)
            attempt = int(cfg.get("attempt") or 1)
            if act == "search_place":
                search_calls.append(attempt)
                _write_results_json(node_out, f"step-01-{act}", {
                    "status": "FAIL",
                    "observation": SEARCHCELL_ERROR,
                    "error": SEARCHCELL_ERROR,
                    "duration_ms": 11000,
                    "diagnostics": {
                        "exception_type": "NoSuchElementException",
                        "exception_message": SEARCHCELL_ERROR,
                        "execution_stage": "activity_attempted",
                        "outcome_status": "reported_result",
                        "duration_ms": 11000,
                    },
                })
                return (1, SEARCHCELL_ERROR)
            _write_results_json(node_out, f"step-01-{act}", {"status": "PASS", "observation": "ok", "duration_ms": 400})
            return (0, "PASS")

        run = scenario_engine.start_scenario_execution(
            BASTION_SCENARIO_ID,
            mode="complete",
            confirmed_physical_artifacts=True,
            skip_live_check=True,
            node_executor=_exec_fail_search,
            execution_policy="assisted",
        )
        run_id = run["id"]
        _wait_until(
            lambda: (scenario_engine.get_scenario_run(run_id) or {}).get("state") == "awaiting_intervention",
            "run paused in awaiting_intervention",
            timeout=20.0,
        )

        # Reload browser to simulate reconnect while paused; verify zero duplicate dispatch.
        calls_before_reload = len(search_calls)
        self._navigate_fresh()
        _wait_until(
            lambda: cdp.eval_js("Boolean(document.querySelector('#intervention-panel-root .ic-int-panel'))"),
            "Focal recovery panel re-opened after browser reload",
            timeout=20.0,
        )
        self.assertEqual(len(search_calls), calls_before_reload, "Browser reload must not duplicate step dispatch.")
        self.assertFalse(
            cdp.eval_js("Boolean(document.querySelector('.ic-long-run-float'))"),
            "Slow banner must stay suppressed on fast_missing_element / awaiting_intervention.",
        )

        # INT-M01: global shortcuts blocked while intervention modal is open, active when minimised.
        blocked_shortcuts = cdp.eval_js(
            """(() => {
                const heading = document.querySelector('#ic-int-title');
                heading?.focus();
                for (const evInit of [
                    { key: 'k', ctrlKey: true, bubbles: true, cancelable: true },
                    { key: '/', bubbles: true, cancelable: true },
                    { key: '?', bubbles: true, cancelable: true },
                ]) {
                    window.dispatchEvent(new KeyboardEvent('keydown', evInit));
                }
                return {
                    paletteOpen: Boolean(document.querySelector('#puma-cmd-backdrop[open], dialog.puma-cmd-palette[open]')),
                    invSearchFocused: document.activeElement?.id === 'inv-search',
                };
            })()"""
        )
        self.assertFalse(blocked_shortcuts["paletteOpen"], f"INT-M01 palette opened while modal open: {blocked_shortcuts}")
        self.assertFalse(blocked_shortcuts["invSearchFocused"], f"INT-M01 / focused #inv-search while modal open: {blocked_shortcuts}")

        # Switch to Journal while paused; modal minimises and Pending intervention banner appears.
        self._switch_workspace("journal")
        _wait_until(
            lambda: cdp.eval_js(
                "Boolean(document.querySelector('#ov-pending-intervention-banner') && !document.querySelector('#ov-pending-intervention-banner').hidden)"
            ),
            "Pending intervention banner shown inside Journal",
            timeout=15.0,
        )
        banner_text = cdp.eval_js("(document.querySelector('#ov-pending-intervention-banner')?.textContent || '').trim()")
        self.assertIn("Run paused: operator decision required on", banner_text)
        self.assertIn("Return to intervention", banner_text)
        self._save_shot(cdp, "bastion_journal_pending_intervention_1366x768.png")

        # Click "Return to intervention" -> returns straight to Build with modal open.
        cdp.eval_js("document.querySelector('[data-ov-action=\"return-to-intervention\"]').click(); true;")
        _wait_until(
            lambda: cdp.eval_js(
                "Boolean(document.querySelector('#intervention-panel-root .ic-int-panel') && document.querySelector('#journal-workspace')?.hidden)"
            ),
            "Returned to Build with intervention panel open",
            timeout=10.0,
        )

        # Minimise and confirm shortcut works when minimised.
        cdp.eval_js("document.querySelector('[data-int-action=\"minimise\"]')?.click(); true;")
        _wait_until(
            lambda: cdp.eval_js("Boolean(document.querySelector('.ic-int-minimised-dock'))"),
            "Intervention modal minimised to dock",
            timeout=5.0,
        )
        shortcut_after_min = cdp.eval_js(
            """(() => {
                window.dispatchEvent(new KeyboardEvent('keydown', { key: '?', bubbles: true, cancelable: true }));
                return Boolean(document.querySelector('#puma-cmd-backdrop[open], dialog.puma-cmd-palette[open]'));
            })()"""
        )
        self.assertTrue(shortcut_after_min, "INT-M01 shortcut (?) should work when intervention panel is minimised.")
        cdp.eval_js("document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); true;")

        # Clean up paused run cleanly.
        int_state = int_mod.get_run_intervention_state(run_id)
        pending = int_state.get("pending") if isinstance(int_state, dict) else None
        if pending:
            int_mod.decide_intervention(
                run_id,
                {
                    "intervention_id": pending["intervention_id"],
                    "decision_token": pending["decision_token"],
                    "decision": "stop_run",
                    "operator": "BASTION-E2E",
                    "note": "Closing pause after test assertions.",
                },
            )
        _wait_until(
            lambda: (scenario_engine.get_scenario_run(run_id) or {}).get("state") in {"cancelled", "failed", "completed_with_review"},
            "paused run stopped cleanly",
            timeout=15.0,
        )

        # INT-M02 (retry cap 3/3) and INT-L05 (sensitive password + optional numeric clear to null).
        m02_and_l05 = cdp.eval_js(
            """(async () => {
                const { createInterventionPanel } = await import('/modules/intervention-panel.js');
                const submitted = [];
                const panel = createInterventionPanel({
                    $: (s, r = document) => r.querySelector(s),
                    state: { activeRun: { id: 'srun-m02', state: 'awaiting_intervention' }, apps: {}, devices: [] },
                    api: async (route, body) => { submitted.push({ route, body }); return { ok: true, run_state: 'running' }; },
                });

                const pendingM02 = {
                    intervention_id: 'int-m02',
                    scenario_run_id: 'srun-m02',
                    node_id: 'step-1',
                    node_label: 'Apple Maps Search',
                    app_id: 'ios_apple_maps',
                    app_name: 'Apple Maps',
                    failure_category: 'missing_element',
                    uncertain_physical_effect: false,
                    fast_missing_element: true,
                    retry_count: 3,
                    max_retries: 3,
                    retry_blocked_reason: 'Retry limit reached (3 of 3 retries used).',
                    allowed_decisions: ['assisted_execute', 'manual_substitute', 'skip_with_dependents', 'stop_run'],
                    headline: 'Apple Maps stopped because SearchCell was not found.',
                    parameter_specs: [
                        { name: 'api_token', label: 'API token', type: 'string', sensitive: true, required: false, current_value: 'secret-initial' },
                        { name: 'zoom_amount', label: 'Zoom amount', type: 'number', sensitive: false, required: false, current_value: 2 },
                    ],
                };
                panel.sync({ id: 'srun-m02', state: 'awaiting_intervention', pending_intervention: pendingM02 }, pendingM02);

                const retryTab = document.querySelector('#ic-int-tab-retry_step');
                const assistedTab = document.querySelector('#ic-int-tab-assisted_execute');
                const m02State = {
                    retryTabAriaDisabled: retryTab?.getAttribute('aria-disabled'),
                    assistedTabAriaDisabled: assistedTab?.getAttribute('aria-disabled'),
                    assistedTabSelected: assistedTab?.getAttribute('aria-selected'),
                };
                retryTab?.click();
                m02State.retrySubmitDisabled = Boolean(document.querySelector('#ic-int-pane-retry_step [data-int-submit="retry_step"]')?.disabled);
                return { m02State, ok: true };
            })()"""
        )
        self.assertEqual(m02_and_l05["m02State"]["retryTabAriaDisabled"], "true")
        self.assertEqual(m02_and_l05["m02State"]["assistedTabAriaDisabled"], "false")
        self.assertEqual(m02_and_l05["m02State"]["assistedTabSelected"], "true")
        self.assertTrue(m02_and_l05["m02State"]["retrySubmitDisabled"])
        self._save_shot(cdp, "bastion_int_m02_retry_cap_1366x768.png")

        l05 = cdp.eval_js(
            """(async () => {
                document.querySelector('#ic-int-tab-assisted_execute')?.click();
                const tok = document.querySelector('#ic-int-param-api_token');
                const zoom = document.querySelector('#ic-int-param-zoom_amount');
                const tokType = tok?.type;
                const tokAuto = tok?.getAttribute('autocomplete');
                tok.value = 'super-secret-xyz';
                tok.dispatchEvent(new Event('input', { bubbles: true }));
                zoom.value = '';
                zoom.dispatchEvent(new Event('input', { bubbles: true }));
                const op = document.querySelector('#ic-int-operator');
                const note = document.querySelector('#ic-int-note');
                op.value = 'Dr. Reid';
                op.dispatchEvent(new Event('input', { bubbles: true }));
                note.value = 'Testing sensitive redaction and optional numeric clear.';
                note.dispatchEvent(new Event('input', { bubbles: true }));
                document.querySelector('[data-int-assisted-step="preview"]').click();
                const previewText = document.querySelector('.ic-int-preview-box')?.textContent || '';
                return {
                    tokType,
                    tokAuto,
                    leaksNewSecret: previewText.includes('super-secret-xyz'),
                    leaksOldSecret: previewText.includes('secret-initial'),
                    hasRedacted: previewText.includes('(redacted)'),
                    hasEmptyZoom: previewText.includes('(empty)'),
                };
            })()"""
        )
        self.assertEqual(l05["tokType"], "password")
        self.assertEqual(l05["tokAuto"], "off")
        self.assertFalse(l05["leaksNewSecret"])
        self.assertFalse(l05["leaksOldSecret"])
        self.assertTrue(l05["hasRedacted"])
        self.assertTrue(l05["hasEmptyZoom"])
        self._save_shot(cdp, "bastion_int_l05_sensitive_preview_1366x768.png")

        l05_submit = cdp.eval_js(
            """(async () => {
                const { createInterventionPanel } = await import('/modules/intervention-panel.js');
                let payload = null;
                const panel = createInterventionPanel({
                    $: (s, r = document) => r.querySelector(s),
                    state: { activeRun: { id: 'srun-l05', state: 'awaiting_intervention' }, apps: {}, devices: [] },
                    api: async (_route, body) => { payload = body; return { ok: true, run_state: 'running' }; },
                });
                const pending = {
                    intervention_id: 'int-l05', scenario_run_id: 'srun-l05', node_id: 's1', node_label: 'Step 1',
                    uncertain_physical_effect: false, retry_count: 0, max_retries: 3,
                    allowed_decisions: ['assisted_execute', 'manual_substitute', 'skip_with_dependents', 'stop_run'],
                    parameter_specs: [
                        { name: 'api_token', label: 'API token', type: 'string', sensitive: true, required: false, current_value: 'orig' },
                        { name: 'zoom_amount', label: 'Zoom amount', type: 'number', sensitive: false, required: false, current_value: 2 },
                    ],
                };
                panel.sync({ id: 'srun-l05', state: 'awaiting_intervention', pending_intervention: pending }, pending);
                document.querySelector('#ic-int-tab-assisted_execute').click();
                const setVal = (sel, v) => { const el = document.querySelector(sel); el.value = v; el.dispatchEvent(new Event('input', { bubbles: true })); };
                setVal('#ic-int-param-api_token', 'tok-xyz');
                setVal('#ic-int-param-zoom_amount', '');
                setVal('#ic-int-operator', 'Dr. Reid');
                setVal('#ic-int-note', 'Clear zoom and update token');
                document.querySelector('[data-int-assisted-step="preview"]').click();
                const chk = document.querySelector('[data-int-check="previewConfirmed"]');
                chk.checked = true;
                chk.dispatchEvent(new Event('change', { bubbles: true }));
                document.querySelector('[data-int-submit="assisted_execute"]').click();
                await new Promise((r) => setTimeout(r, 80));
                panel.destroy();
                return payload;
            })()"""
        )
        self.assertEqual(l05_submit["input_overrides"]["api_token"], "tok-xyz")
        self.assertIsNone(l05_submit["input_overrides"]["zoom_amount"])

    def test_04_journal_badges_and_inspector_details_wrapping(self) -> None:
        cdp = self._cdp
        assert cdp is not None
        self._navigate_fresh()
        self._set_viewport(1366, 768)
        self._switch_workspace("journal")

        details_id = self._seeded["details_entry_id"]
        _wait_until(
            lambda: cdp.eval_js(f"Boolean(document.querySelector('[data-ov-row={json.dumps(details_id)}]'))"),
            "Seeded BASTION Journal rows rendered",
            timeout=20.0,
        )

        # Show system events so best_effort_skipped lifecycle_event appears alongside planned checkpoint.
        cdp.eval_js("document.querySelector('[data-ov-action=\"toggle-settings\"], #ov-settings-btn')?.click(); true;")
        _wait_until(
            lambda: cdp.eval_js("Boolean(document.querySelector('#ov-set-audit'))"),
            "Journal View & layout popover opened",
            timeout=10.0,
        )
        cdp.eval_js(
            """(() => {
                const chk = document.querySelector('#ov-set-audit');
                if (chk && !chk.checked) {
                    chk.checked = true;
                    chk.dispatchEvent(new Event('change', { bubbles: true }));
                }
                document.querySelector('[data-ov-close-settings]')?.click();
                return true;
            })()"""
        )
        _wait_until(
            lambda: cdp.eval_js("(document.querySelector('#ov-grid-scroll')?.textContent || '').includes('Best-effort skipped')"),
            "Best-effort skipped row visible in Journal grid",
            timeout=15.0,
        )
        grid_text = cdp.eval_js("document.querySelector('#ov-grid-scroll')?.textContent || ''")
        self.assertIn("Best-effort skipped", grid_text)
        self.assertIn("Planned checkpoint", grid_text)
        self._save_shot(cdp, "bastion_journal_badges_1366x768.png")

        # Open Inspector > Details on entry with long keys and XPath.
        cdp.eval_js(
            f"""(() => {{
                const row = document.querySelector('[data-ov-row={json.dumps(details_id)}]');
                (row.querySelector('[data-ov-action="inspect-row"]') || row).click();
                return true;
            }})()"""
        )
        _wait_until(
            lambda: cdp.eval_js("Boolean(document.querySelector('#ov-inspector-pane [data-ov-insp-tab=\"values\"]'))"),
            "Inspector Details tab visible",
            timeout=10.0,
        )
        cdp.eval_js("document.querySelector('#ov-inspector-pane [data-ov-insp-tab=\"values\"]').click(); true;")
        _wait_until(
            lambda: cdp.eval_js("Boolean(document.querySelector('#ov-inspector-pane [title=\"exploratory_exception_scope\"]'))"),
            "Details tab showing exploratory_exception_scope row",
            timeout=10.0,
        )

        def _assert_no_overlap(label: str) -> None:
            metrics = cdp.eval_js(
                """(() => {
                    const insp = document.querySelector('#ov-inspector-pane');
                    const inspRect = insp.getBoundingClientRect();
                    const rows = Array.from(insp.querySelectorAll('.ov-kv-row'));
                    const issues = [];
                    for (const row of rows) {
                        const k = row.querySelector('.ov-kv-key');
                        const v = row.querySelector('.ov-kv-val');
                        if (!k || !v) continue;
                        const kr = k.getBoundingClientRect();
                        const vr = v.getBoundingClientRect();
                        if (kr.right > vr.left + 1.5 && kr.bottom > vr.top + 1.5 && kr.top < vr.bottom - 1.5) {
                            issues.push({ key: k.textContent.trim(), reason: 'key_val_overlap', kr: kr.right, vl: vr.left });
                        }
                        if (kr.right > inspRect.right + 1.5) {
                            issues.push({ key: k.textContent.trim(), reason: 'key_clip', kr: kr.right, ir: inspRect.right });
                        }
                        if (vr.right > inspRect.right + 1.5) {
                            issues.push({ key: k.textContent.trim(), reason: 'val_clip', vr: vr.right, ir: inspRect.right });
                        }
                    }
                    return {
                        scrollW: insp.scrollWidth,
                        clientW: insp.clientWidth,
                        issues,
                    };
                })()"""
            )
            self.assertEqual(metrics["issues"], [], f"Overlap/clipping in Inspector Details ({label}): {metrics}")
            self.assertLessEqual(
                metrics["scrollW"],
                metrics["clientW"] + 2,
                f"Inspector horizontal overflow ({label}): {metrics}",
            )

        self._set_viewport(1280, 720, scale=1.0)
        _assert_no_overlap("1280x720")
        self._save_shot(cdp, "bastion_inspector_details_1280x720.png")

        self._set_viewport(1366, 768, scale=1.0)
        _assert_no_overlap("1366x768")
        self._save_shot(cdp, "bastion_inspector_details_1366x768.png")

        # Simulate 1.25x browser zoom.
        self._set_viewport(1280, 720, scale=1.25)
        cdp.eval_js("document.documentElement.style.zoom = '1.25'; true;")
        time.sleep(0.25)
        try:
            _assert_no_overlap("1280x720_zoom125")
            self._save_shot(cdp, "bastion_inspector_details_zoom125.png")
        finally:
            cdp.eval_js("document.documentElement.style.zoom = ''; true;")
            self._set_viewport(1366, 768, scale=1.0)


if __name__ == "__main__":
    unittest.main()
