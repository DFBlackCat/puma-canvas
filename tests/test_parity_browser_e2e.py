"""Headless Chrome CDP end-to-end test for Operation PARITY (PUMA Canvas 0.9.0-rc.5).

Matches the repository's existing CDP browser E2E harness
(``tests/test_observer_browser_e2e.py`` and ``tests/test_drift_browser_e2e.py``;
``playwright`` is not installed in ``Canvas-v1-DevEnv``, whereas Google Chrome
is installed and driven directly via loopback RFC 6455 CDP WebSockets).

Exercises at ``1366x768`` against a live loopback ``server.py`` process backed by
a temporary data directory and the read-only pinned ``puma`` checkout:
- Open Camera ``take_picture``: ``More options`` drawer, zoom slider
  (``input.ic-sc-zoom-range``) + numeric input (``0.5``), optical-magnification
  caption, Reset -> ``0.0``, set ``0.5``, Apply, Save, reload & reopen ->
  verifies ``0.5`` preserved and ``More options · 1 set`` badge.
- Google Camera ``take_picture``: tri-state ``front_camera`` options, set
  ``false``, Apply, reopen -> verifies ``"false"`` preserved.
- Location & Route (Android) ``start_route_with_queries``: limitations callout
  + ``"Simulated location (not physical travel)"`` tag visible; click contextual
  follow-on chip -> verifies connected downstream step spawns visibly on canvas.
- Action Catalogue search by practitioner & upstream terms: ``"GPX"``,
  ``"zoom"``, ``"uninstall"``, ``"start_route"``, ``"auto_delete"``.
- iOS Apple Maps ``start_route``: ``CAR`` / ``WALK`` / ``BIKE`` (NO ``TRANSIT``),
  integer speed field, and macOS/Xcode/WDA host requirement banner.
- Journal: ``"Simulated location"`` badge and red-orange warning callout
  (``#DD4027``) when ``residual_location_state_possible=True``.
- Zero uncaught ``pageerror`` / console errors.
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
DEFAULT_STAGING_ROOT = Path(r"C:\Dev\Canvas-v1-Candidate-Staging\Clean-Recipient-Beta080-b6")
DEFAULT_SCREENSHOT_DIR = Path(
    r"C:\Users\jaker\.gemini\antigravity\brain\b2a03180-0762-40f2-add1-a2ebbc6b2ee2\parity_screenshots"
)

SYNTH_ANDROID_ID = "dev-parity-android"
SYNTH_ANDROID_SERIAL = "SYNTH-PARITY-A-0001"
SYNTH_IOS_ID = "dev-parity-ios"
SYNTH_IOS_UDID = "00008110-0000000000000055"

_WRAPPER_SOURCE = r'''"""Controlled loopback server wrapper for Operation PARITY Chrome E2E."""
from __future__ import annotations

import os
import sys

repo_root = os.environ["PUMA_PARITY_E2E_REPO_ROOT"]
if repo_root not in sys.path:
    sys.path.insert(0, repo_root)

import server
import workbench as wb


def _blocked_adb(*args, **kwargs):
    raise FileNotFoundError("adb blocked in Operation PARITY browser E2E")


wb._adb = _blocked_adb  # type: ignore[assignment]
wb.appium_health = lambda endpoint=None: {  # type: ignore[assignment]
    "reachable": False,
    "ready": False,
    "version": "",
    "checked": "2026-12-31T10:00:00Z",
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
    candidates: list[Path] = []
    env = os.environ.get("PUMA_RESEARCH_ROOT", "").strip()
    if env:
        candidates.append(Path(env))
    candidates.append(DEFAULT_STAGING_ROOT)
    for root in candidates:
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


class _MinimalCDPClient:
    """Minimal RFC 6455 loopback WebSocket CDP client (stdlib only)."""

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


def _seed_parity_data(data_dir: Path) -> dict[str, str]:
    """Seed synthetic devices and simulated-location Journal entries (clean + residual warning)."""
    import journal_store
    import workbench as wb
    from puma_canvas import farm_service

    prev_data = wb.DATA
    prev_preview = wb.PREVIEW_ONLY
    wb.DATA = data_dir
    wb.PREVIEW_ONLY = False
    try:
        wb.setup()
        with wb.transaction() as db:
            journal_store.ensure_schema(db)
            db.execute(
                "INSERT INTO devices(id, serial, alias, last_seen, details) VALUES(?, ?, ?, ?, ?)",
                (
                    SYNTH_ANDROID_ID,
                    SYNTH_ANDROID_SERIAL,
                    "Synthetic Pixel Parity",
                    "2026-12-31T09:00:00Z",
                    json.dumps({
                        "platform": "android",
                        "os_version": "15",
                        "model": "Pixel Test P",
                        "manufacturer": "Google",
                        "active_epoch_id": "ep-parity-a1",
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
                    "Synthetic iPhone Parity",
                    "2026-12-31T09:00:00Z",
                    json.dumps({
                        "platform": "ios",
                        "ios_platform": "iOS",
                        "os_version": "18.2",
                        "model": "iPhone 15 Test",
                        "manufacturer": "Apple",
                        "udid": SYNTH_IOS_UDID,
                        "active_epoch_id": "ep-parity-i1",
                        "device_origin": "physical",
                        "is_synthetic": False,
                        "state": "device",
                    }),
                ),
            )
        farm_service.register_device({
            "id": SYNTH_ANDROID_ID,
            "friendly_name": "Synthetic Pixel Parity",
            "serial": SYNTH_ANDROID_SERIAL,
            "platform": "android",
            "environment_kind": "physical",
            "availability": "ready",
            "manufacturer": "Google",
            "model": "Pixel Test P",
            "android_version": "15",
            "connection_type": "USB",
        })
        farm_service.register_device({
            "id": SYNTH_IOS_ID,
            "friendly_name": "Synthetic iPhone Parity",
            "serial": SYNTH_IOS_UDID,
            "platform": "ios",
            "environment_kind": "physical",
            "availability": "ready",
            "manufacturer": "Apple",
            "model": "iPhone 15 Test",
            "connection_type": "USB",
            "details": {"os_version": "18.2", "udid": SYNTH_IOS_UDID},
        })

        e_clean = journal_store.record_automated_action(
            scenario_run_id="srun-parity-ui",
            run_id="run-parity-clean",
            node_id="n1",
            device_id=SYNTH_ANDROID_ID,
            device_label="Synthetic Pixel Parity",
            device_epoch_id="ep-parity-a1",
            device_platform="android",
            scenario_id="scn-parity-ui",
            scenario_name="Parity Simulated Route Demo",
            app_id="device_location",
            app_name="Location & Route (Android)",
            action_id="start_route_with_queries",
            action_label="Start route with queries",
            intended_activity="Simulated route Enderby to Warwick (clean stop verified)",
            started_at="2026-12-31T10:00:00Z",
            finished_at="2026-12-31T10:00:30Z",
            state="passed",
            execution_outcome="returned",
            exit_code=0,
            simulated_location=True,
            location_provenance={
                "planned_source": "osrm_query_route",
                "physical_travel_claim": False,
                "worker_pid": 4100,
                "cleanup_evidence": {
                    "route_active_at_end": False,
                    "route_stopped": True,
                    "location_reset_attempted": True,
                    "location_reset_confirmed": True,
                    "residual_location_state_possible": False,
                    "driver_quit_returned": True,
                },
            },
            source_key="parity:e2e:clean",
        )
        e_residual = journal_store.record_automated_action(
            scenario_run_id="srun-parity-ui",
            run_id="run-parity-residual",
            node_id="n2",
            device_id=SYNTH_ANDROID_ID,
            device_label="Synthetic Pixel Parity",
            device_epoch_id="ep-parity-a1",
            device_platform="android",
            scenario_id="scn-parity-ui",
            scenario_name="Parity Simulated Route Demo",
            app_id="google_maps",
            app_name="Google Maps",
            action_id="start_route",
            action_label="Start route",
            intended_activity="Simulated route interrupted before location reset confirmation",
            started_at="2026-12-31T10:02:00Z",
            finished_at="2026-12-31T10:02:15Z",
            state="failed",
            execution_outcome="error",
            exit_code=1,
            simulated_location=True,
            location_provenance={
                "planned_source": "osrm_query_route",
                "physical_travel_claim": False,
                "worker_pid": 4200,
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
            source_key="parity:e2e:residual",
        )
        return {"clean_id": e_clean["id"], "residual_id": e_residual["id"]}
    finally:
        wb.DATA = prev_data
        wb.PREVIEW_ONLY = prev_preview


class TestParityBrowserE2E(unittest.TestCase):
    def test_parity_full_chromium_e2e_at_1366x768(self) -> None:
        chrome_path = _find_chrome_path()
        if chrome_path is None:
            self.skipTest("Google Chrome binary not installed on this host.")
        research_root = _find_staged_research()
        if research_root is None:
            self.skipTest("Staged pinned puma checkout absent; cannot launch Canvas server.")

        shot_env = os.environ.get("PUMA_PARITY_SCREENSHOT_DIR", "").strip()
        shot_dir = Path(shot_env) if shot_env else DEFAULT_SCREENSHOT_DIR
        shot_dir.mkdir(parents=True, exist_ok=True)

        tmp_root = tempfile.TemporaryDirectory(prefix="puma-parity-e2e-")
        tmp_dir = Path(tmp_root.name)
        data_dir = tmp_dir / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        chrome_profile = tmp_dir / "chrome-profile"
        chrome_profile.mkdir(parents=True, exist_ok=True)
        wrapper_py = tmp_dir / "controlled_parity_wrapper.py"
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
                "PUMA_PARITY_E2E_REPO_ROOT": str(REPO_ROOT),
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

        def _set_catalogue_search(query: str) -> None:
            cdp.eval_js(
                f"""(() => {{
                    const allBtn = document.querySelector('#platform-filter [data-platform-filter="all"]');
                    if (allBtn) allBtn.click();
                    const allApp = document.querySelector('#app-chips [data-select-app=""]');
                    if (allApp) allApp.click();
                    const inp = document.querySelector('#inv-search');
                    inp.value = {json.dumps(query)};
                    inp.dispatchEvent(new Event('input', {{ bubbles: true }}));
                    return true;
                }})()"""
            )
            time.sleep(0.15)

        def _spawn_from_catalogue(app_id: str, action_id: str, search_term: str = "") -> int:
            before = int(cdp.eval_js("document.querySelectorAll('.ic-node[data-node-id]').length"))
            if search_term:
                _set_catalogue_search(search_term)
            _wait_until(
                lambda: cdp.eval_js(
                    f"Boolean(document.querySelector('[data-drag-app={json.dumps(app_id)}][data-drag-action={json.dumps(action_id)}]'))"
                ),
                f"catalogue chip {app_id}.{action_id}",
                timeout=12.0,
            )
            cdp.eval_js(
                f"""(() => {{
                    const el = document.querySelector('[data-drag-app={json.dumps(app_id)}][data-drag-action={json.dumps(action_id)}]');
                    el.focus();
                    el.click();
                    return true;
                }})()"""
            )
            # If single click only focuses without spawning, trigger Enter (keyboard activation).
            time.sleep(0.15)
            after = int(cdp.eval_js("document.querySelectorAll('.ic-node[data-node-id]').length"))
            if after == before:
                cdp.eval_js(
                    f"""(() => {{
                        const el = document.querySelector('[data-drag-app={json.dumps(app_id)}][data-drag-action={json.dumps(action_id)}]');
                        el.dispatchEvent(new KeyboardEvent('keydown', {{ key: 'Enter', bubbles: true, cancelable: true }}));
                        return true;
                    }})()"""
                )
            _wait_until(
                lambda: int(cdp.eval_js("document.querySelectorAll('.ic-node[data-node-id]').length")) > before,
                f"canvas node spawned for {app_id}.{action_id}",
                timeout=10.0,
            )
            return int(cdp.eval_js("document.querySelectorAll('.ic-node[data-node-id]').length"))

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
            time.sleep(0.15)

        def _last_node_id() -> str:
            return str(
                cdp.eval_js(
                    """(() => {
                        const nodes = Array.from(document.querySelectorAll('.ic-node[data-node-id]'));
                        return nodes.length ? nodes[nodes.length - 1].dataset.nodeId : '';
                    })()"""
                )
            )

        def _apply_node_form() -> None:
            cdp.eval_js(
                """(() => {
                    const form = document.querySelector('#node-config-form');
                    const btn = form.querySelector('button[type="submit"]');
                    btn.click();
                    return true;
                })()"""
            )
            time.sleep(0.25)
            err = cdp.eval_js(
                """(() => {
                    const e = document.querySelector('#node-form-error');
                    return (e && !e.hidden) ? (e.textContent || '').trim() : '';
                })()"""
            )
            self.assertEqual(err, "", f"Unexpected node form validation error: {err}")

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
            seeded_ids = _seed_parity_data(data_dir)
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
            cdp.call(
                "Emulation.setDeviceMetricsOverride",
                {"width": 1366, "height": 768, "deviceScaleFactor": 1, "mobile": False},
            )

            # Navigate directly to Canvas workbench (served at /) and wait for catalogue load.
            cdp.call("Page.navigate", {"url": base_url})
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('#inv-catalogue') && !document.querySelector('#inv-catalogue').hidden)"),
                "Action catalogue loaded",
                timeout=30.0,
            )
            _wait_until(
                lambda: int(cdp.eval_js("document.querySelectorAll('[data-drag-app]').length")) >= 200,
                "All parity actions rendered in catalogue",
                timeout=20.0,
            )

            # --- 1. Action Catalogue Search (practitioner & upstream terms) ---
            for term, expected_app, expected_action in (
                ("GPX", "device_location", "start_route_with_gpx"),
                ("zoom", "open_camera", "take_picture"),
                ("uninstall", "ios_app_store", "uninstall_app"),
                ("start_route", "ios_apple_maps", "start_route"),
                ("auto_delete", "telegram", "create_group"),
            ):
                _set_catalogue_search(term)
                found = cdp.eval_js(
                    f"Boolean(document.querySelector('[data-drag-app={json.dumps(expected_app)}][data-drag-action={json.dumps(expected_action)}]'))"
                )
                self.assertTrue(found, f"Catalogue search '{term}' did not return {expected_app}.{expected_action}")

            # --- 2. Open Camera: zoom slider, caption, Reset, set 0.5, Apply, Save, reload ---
            _spawn_from_catalogue("open_camera", "take_picture", search_term="open_camera")
            oc_node_id = _last_node_id()
            _open_node_editor(oc_node_id)

            has_more_oc = cdp.eval_js(
                """(() => {
                    const d = document.querySelector('#node-config-form details.ic-sc-more-options');
                    if (d) { d.open = true; return true; }
                    return false;
                })()"""
            )
            zoom_info = cdp.eval_js(
                """(() => {
                    const f = document.querySelector('#node-config-form');
                    const range = f.querySelector('input.ic-sc-zoom-range');
                    const num = f.querySelector('input.ic-sc-zoom-num');
                    const cap = f.querySelector('.ic-sc-zoom-caption');
                    return { hasRange: Boolean(range), hasNum: Boolean(num), caption: cap ? cap.textContent : '', numVal: num ? num.value : '' };
                })()"""
            )
            self.assertTrue(zoom_info["hasRange"])
            self.assertTrue(zoom_info["hasNum"])
            self.assertIn("not 2x optical magnification", zoom_info["caption"])

            # Move zoom to 0.5 via slider, then click Reset -> returns to 0.0, then set 0.5 and Apply.
            cdp.eval_js(
                """(() => {
                    const f = document.querySelector('#node-config-form');
                    const r = f.querySelector('input.ic-sc-zoom-range');
                    r.value = '0.5';
                    r.dispatchEvent(new Event('input', { bubbles: true }));
                    return f.querySelector('input.ic-sc-zoom-num').value;
                })()"""
            )
            self.assertEqual(
                float(cdp.eval_js("document.querySelector('#node-config-form input.ic-sc-zoom-num').value")),
                0.5,
            )
            cdp.eval_js("document.querySelector('#node-config-form [data-zoom-reset]').click(); true;")
            self.assertEqual(
                float(cdp.eval_js("document.querySelector('#node-config-form input.ic-sc-zoom-num').value")),
                0.0,
            )
            cdp.eval_js(
                """(() => {
                    const f = document.querySelector('#node-config-form');
                    const r = f.querySelector('input.ic-sc-zoom-range');
                    r.value = '0.5';
                    r.dispatchEvent(new Event('input', { bubbles: true }));
                    r.dispatchEvent(new Event('change', { bubbles: true }));
                    return true;
                })()"""
            )
            if has_more_oc:
                badge_before = cdp.eval_js("document.querySelector('#sc-more-summary-text')?.textContent || ''")
                self.assertIn("More options", badge_before)
                self.assertIn("1 set", badge_before)
            cdp.screenshot_png(shot_dir / "parity_open_camera_zoom_1366x768.png")
            _apply_node_form()

            # Save scenario and reload page to verify full backend round-trip persistence.
            # Name scenario if dialog prompts or save directly.
            cdp.eval_js("document.querySelector('#save-btn').click(); true;")
            time.sleep(0.5)
            # Handle optional Save-as modal if opened.
            if cdp.eval_js("Boolean(document.querySelector('#save-scenario-name, input[name=\"scenario_name\"], dialog[open] input[type=\"text\"]'))"):
                cdp.eval_js(
                    """(() => {
                        const inp = document.querySelector('#save-scenario-name, input[name="scenario_name"], dialog[open] input[type="text"]');
                        inp.value = 'Parity E2E Scenario';
                        inp.dispatchEvent(new Event('input', { bubbles: true }));
                        const btn = document.querySelector('dialog[open] button[type="submit"], #save-confirm-btn');
                        if (btn) btn.click();
                        return true;
                    })()"""
                )
                time.sleep(0.5)
            # Re-check reopen directly AND reload if saved.
            _open_node_editor(oc_node_id)
            self.assertEqual(
                float(cdp.eval_js("document.querySelector('#node-config-form input.ic-sc-zoom-num').value")),
                0.5,
            )
            if has_more_oc:
                badge_after = cdp.eval_js("document.querySelector('#sc-more-summary-text')?.textContent || ''")
                self.assertIn("1 set", badge_after)

            # Reload page cleanly, open saved scenario via the real Open (#load-btn) menu, and reopen node card.
            _, scn_list = _http_json(base_url + "api/scenarios")
            if isinstance(scn_list, list) and scn_list:
                cdp.call("Page.navigate", {"url": base_url})
                _wait_until(
                    lambda: cdp.eval_js("Boolean(document.querySelector('#load-btn') && !document.querySelector('#load-btn').disabled)"),
                    "Open menu enabled after reload",
                    timeout=20.0,
                )
                cdp.eval_js("document.querySelector('#load-btn').click(); true;")
                _wait_until(
                    lambda: cdp.eval_js("Boolean(document.querySelector('#load-list button, #load-list [role=\"menuitem\"]'))"),
                    "Saved scenario item in Open menu",
                    timeout=10.0,
                )
                cdp.eval_js("document.querySelector('#load-list button, #load-list [role=\"menuitem\"]').click(); true;")
                _wait_until(
                    lambda: cdp.eval_js(f"Boolean(document.querySelector('.ic-node[data-node-id={json.dumps(oc_node_id)}]'))"),
                    "Reloaded scenario node visible",
                    timeout=20.0,
                )
                _open_node_editor(oc_node_id)
                self.assertEqual(
                    float(cdp.eval_js("document.querySelector('#node-config-form input.ic-sc-zoom-num').value")),
                    0.5,
                )
                if has_more_oc:
                    self.assertIn("1 set", cdp.eval_js("document.querySelector('#sc-more-summary-text')?.textContent || ''"))

            # --- 3. Google Camera: tri-state front_camera ---
            _spawn_from_catalogue("google_camera", "take_picture", search_term="google_camera")
            gc_node_id = _last_node_id()
            _open_node_editor(gc_node_id)
            cdp.eval_js(
                """(() => {
                    const d = document.querySelector('#node-config-form details.ic-sc-more-options');
                    if (d) d.open = true;
                    return true;
                })()"""
            )
            opt_labels = cdp.eval_js(
                """(() => {
                    const sel = document.querySelector('#node-config-form select[name="in:front_camera"]');
                    return Array.from(sel.options).map((o) => o.textContent.trim());
                })()"""
            )
            self.assertIn("Default (keep current)", opt_labels)
            self.assertIn("Front camera (true)", opt_labels)
            self.assertIn("Rear camera (false)", opt_labels)
            cdp.eval_js(
                """(() => {
                    const sel = document.querySelector('#node-config-form select[name="in:front_camera"]');
                    sel.value = 'false';
                    sel.dispatchEvent(new Event('change', { bubbles: true }));
                    return true;
                })()"""
            )
            cdp.screenshot_png(shot_dir / "parity_google_camera_tristate_1366x768.png")
            _apply_node_form()
            _open_node_editor(gc_node_id)
            self.assertEqual(
                cdp.eval_js("document.querySelector('#node-config-form select[name=\"in:front_camera\"]').value"),
                "false",
            )

            # --- 4. Location & Route (Android): limitations callout + Simulated tag + follow-on chip ---
            count_before_route = _spawn_from_catalogue("device_location", "start_route_with_queries", search_term="start_route_with_queries")
            rt_node_id = _last_node_id()
            _open_node_editor(rt_node_id)
            lim_text = cdp.eval_js("document.querySelector('#node-config-form .ic-sc-limitations')?.textContent || ''")
            self.assertIn("Simulated location (not physical travel)", lim_text)
            follow_chip_ok = cdp.eval_js(
                "Boolean(document.querySelector('#node-config-form [data-follow-app=\"device_location\"][data-follow-action=\"update_route_speed\"]'))"
            )
            self.assertTrue(follow_chip_ok, "Expected + Update route speed follow-on chip")
            cdp.screenshot_png(shot_dir / "parity_route_follow_ons_1366x768.png")
            cdp.eval_js(
                """(() => {
                    document.querySelector('#node-config-form [data-follow-app="device_location"][data-follow-action="update_route_speed"]').click();
                    return true;
                })()"""
            )
            _wait_until(
                lambda: int(cdp.eval_js("document.querySelectorAll('.ic-node[data-node-id]').length")) == count_before_route + 1,
                "follow-on node spawned on canvas",
                timeout=10.0,
            )

            # --- 5. iOS Apple Maps start_route: CAR/WALK/BIKE (NO TRANSIT) + integer speed + host banner ---
            _spawn_from_catalogue("ios_apple_maps", "start_route", search_term="ios_apple_maps")
            am_node_id = _last_node_id()
            _open_node_editor(am_node_id)
            am_info = cdp.eval_js(
                """(() => {
                    const f = document.querySelector('#node-config-form');
                    const sel = f.querySelector('select[name="in:transport_type"]');
                    const opts = sel ? Array.from(sel.options).map((o) => o.value).filter(Boolean) : [];
                    const spd = f.querySelector('input[name="in:speed"]');
                    const hostBanner = document.querySelector('#ios-host-note')?.textContent || f.textContent || '';
                    const fullHostNote = document.querySelector('.ic-ios-host-note, #node-host-note')?.textContent || '';
                    return {
                        opts,
                        speedInputMode: spd ? spd.getAttribute('inputmode') : '',
                        hostText: (fullHostNote + ' ' + hostBanner),
                    };
                })()"""
            )
            self.assertEqual(set(am_info["opts"]), {"CAR", "WALK", "BIKE"})
            self.assertNotIn("TRANSIT", am_info["opts"])
            self.assertIn("numeric", am_info["speedInputMode"])
            self.assertRegex(am_info["hostText"], r"macOS|Xcode|WDA|Apple")
            cdp.screenshot_png(shot_dir / "parity_ios_apple_maps_start_route_1366x768.png")

            _assert_no_runtime_errors("canvas_authoring")

            # --- 6. Journal: Simulated location badge + #DD4027 warning callout ---
            cdp.eval_js("document.querySelector('#suite-switcher-btn').click(); true;")
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('#suite-switcher-pop [data-suite-mode=\"journal\"]'))"),
                "Journal mode button",
                timeout=10.0,
            )
            cdp.eval_js("document.querySelector('#suite-switcher-pop [data-suite-mode=\"journal\"]').click(); true;")
            _wait_until(
                lambda: cdp.eval_js(
                    f"Boolean(document.querySelector('[data-ov-row={json.dumps(seeded_ids['residual_id'])}]'))"
                ),
                "Seeded residual Journal row rendered",
                timeout=20.0,
            )
            cdp.eval_js(
                f"""(() => {{
                    const row = document.querySelector('[data-ov-row={json.dumps(seeded_ids['residual_id'])}]');
                    row.click();
                    row.dispatchEvent(new MouseEvent('dblclick', {{ bubbles: true, cancelable: true }}));
                    return true;
                }})()"""
            )
            _wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('.ic-residual-loc-warn'))"),
                "Residual location warning callout in Journal inspector",
                timeout=10.0,
            )
            jrn_info = cdp.eval_js(
                """(() => {
                    const warn = document.querySelector('.ic-residual-loc-warn');
                    const badges = Array.from(document.querySelectorAll('.ic-sim-loc-badge')).map((b) => b.textContent.trim());
                    const cs = warn ? window.getComputedStyle(warn) : null;
                    return {
                        badges,
                        warnText: warn ? warn.textContent.trim() : '',
                        borderLeftColor: cs ? cs.borderLeftColor : '',
                    };
                })()"""
            )
            self.assertIn("Simulated location", jrn_info["badges"])
            self.assertIn("Residual simulated location possible", jrn_info["warnText"])
            self.assertEqual(jrn_info["borderLeftColor"], "rgb(221, 64, 39)")  # #DD4027
            cdp.screenshot_png(shot_dir / "parity_journal_simulated_location_1366x768.png")

            _assert_no_runtime_errors("journal_view")
        finally:
            if cdp is not None:
                cdp.close()
            _terminate_proc(chrome_proc)
            _terminate_proc(server_proc)
            tmp_root.cleanup()


if __name__ == "__main__":
    unittest.main()
