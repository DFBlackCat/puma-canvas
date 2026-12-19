"""Unified, zero-mock-API Windows Normal QA harness for an installed PUMA Canvas candidate.

Runs against the ACTUAL installed Windows Normal server (Start-PUMA-Canvas.ps1 -NoBrowser
-Port 0 -DataDir <isolated_profile>) using isolated LOCALAPPDATA/APPDATA/TEMP/USERPROFILE
and a sanitized PATH without ADB or Appium. Never intercepts, mocks, or stubs Canvas's
own /api/* HTTP endpoints; synthetic fixtures are seeded directly into the isolated fresh
profile's workbench.sqlite3 using Canvas's own schema before launching the live server.

Covers milestones M1-M5 and all 27 workbook rows (UX-01..UX-27) at both 1366x768 (light)
and 1024x720 (dark) via real Windows Chrome CDP on 127.0.0.1 port 0.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import traceback
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http.client import HTTPConnection
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import websocket

FORBIDDEN_PORTS = frozenset({4723, 4725, 5037})
ACTION_MIME = "application/x-puma-action"
POWERSHELL_EXE = Path(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
NETSTAT_EXE = Path(r"C:\Windows\System32\netstat.exe")

VIEWPORTS: tuple[tuple[int, int, str], ...] = (
    (1366, 768, "light"),
    (1024, 720, "dark"),
)

# Exact workbook IDs in canonical order.
ALL_UX_ROWS: tuple[str, ...] = tuple(f"UX-{i:02d}" for i in range(1, 28))
ALL_MILESTONES: tuple[str, ...] = ("M1", "M2", "M3", "M4", "M5")

# Stable synthetic device identities for isolated seeded workbench.sqlite3.
DEV_USB_ID = "qa-moto-usb-a1b2c3"
DEV_WIFI_ID = "qa-moto-wifi-d4e5f6"
DEV_EMU_ID = "qa-emulator-123abc"
DEV_UNK_ID = "qa-unknown-999xyz"
DEV_SYN_ID = "qa-synthetic-880def"
SAME_MODEL_ALIAS = "Bench Moto"
SAME_MODEL_NAME = "Moto G32"

SETTINGS_PKG = "com.android.settings"
SETTINGS_RECORDED_VER = "13"
SETTINGS_EXPECTED_PIN = "16"
UNSUPPORTED_PKG_COUNT = 80
UNSUPPORTED_SEARCH_INDEX = 77

CHROME_URL_1 = "https://example.test/qa-candidate-step-one"
CHROME_URL_2 = "https://example.test/qa-candidate-step-two"
STARTER_URL_1 = "https://example.test/starter-first"
STARTER_URL_2 = "https://example.test/starter-second"

SEEDED_SCENARIO_MIXED = "scn-qamixed01"
SEEDED_SCENARIO_TWO_PHONE = "scn-qatwo0001"
SEEDED_SCENARIO_SETTINGS = "scn-qasett001"
SEEDED_SCENARIO_UNASSIGNED = "scn-qaunass01"
SEEDED_RUN_OLDER = "srun-qaolder01"
SEEDED_RUN_SELECTED = "srun-qasel0001"
SEEDED_RUN_NATIVE_OLDER = "run-qaolder01"
SEEDED_RUN_NATIVE_SELECTED = "run-qasel0001"

KEY_MAP: dict[str, tuple[str, str, int]] = {
    "Enter": ("Enter", "Enter", 13),
    "Space": (" ", "Space", 32),
    "Escape": ("Escape", "Escape", 27),
    "Tab": ("Tab", "Tab", 9),
    "ArrowUp": ("ArrowUp", "ArrowUp", 38),
    "ArrowDown": ("ArrowDown", "ArrowDown", 40),
    "Home": ("Home", "Home", 36),
    "End": ("End", "End", 35),
}

# Routes that must never be forwarded from the browser during software QA.
BLOCKED_MUTATION_PATHS = frozenset({
    "/api/scenarios/execute",
    "/api/scenarios/normal-approval",
    "/api/scenarios/exploratory-authorisation",
    "/api/scenarios/rehearse",
    "/api/scenarios/test/start",
})


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def expected_phone_display_name(phone: dict[str, Any], roster: list[dict[str, Any]]) -> str:
    """Python mirror of ui/modules/text.js phoneDisplayName() for dynamic suffix checks."""
    def base_label(p: dict[str, Any]) -> str:
        for k in ("nickname", "alias", "model", "id"):
            val = str(p.get(k) or "").strip()
            if val:
                return re.sub(r" \[SIMULATION\]$", "", val)
        return "Test phone"

    label = base_label(phone)
    pid = str(phone.get("id") or "")
    if not pid:
        return label
    others = [
        c for c in roster
        if c.get("id") != pid and base_label(c).lower() == label.lower()
    ]
    transport = str(phone.get("transport") or "").strip()
    physical = phone.get("device_origin") == "physical" or (
        not phone.get("is_synthetic")
        and transport.lower() in {"usb", "usb adb", "wi-fi", "wi fi", "wireless adb", "adb"}
    )
    if not others and not physical:
        return label
    suffix_size = min(6, len(pid))
    while suffix_size < len(pid) and any(
        str(d.get("id") or "")[-suffix_size:] == pid[-suffix_size:] for d in others
    ):
        suffix_size += 1
    suffix = pid[-suffix_size:]
    model = str(phone.get("model") or "").strip()
    parts = [
        (model or "Test phone") if label == pid else label,
        model if model and model.lower() != label.lower() and label != pid else "",
        transport or ("Transport unknown" if physical else ""),
        f"ID {'…' if suffix_size < len(pid) else ''}{suffix}",
    ]
    return " · ".join(p for p in parts if p)


def sanitized_child_env(base_dir: Path, home_dir: Path) -> dict[str, str]:
    """Return an isolated Windows environment with no ADB, Appium, proxies, or PUMA overrides."""
    windir = os.environ.get("WINDIR", r"C:\Windows")
    env: dict[str, str] = {}
    for k, v in os.environ.items():
        if re.match(r"^(ADB|ANDROID|APPIUM|HTTP_PROXY|HTTPS_PROXY|ALL_PROXY|NO_PROXY|PUMA_|PYTHON|GIT_|QA_CHROME_HOST_)", k, re.I):
            continue
        env[k] = v
    local_app = base_dir / "PrivateLocalAppData"
    app_data = base_dir / "PrivateAppData"
    temp_dir = base_dir / "PrivateTemp"
    for d in (local_app, app_data, temp_dir, home_dir):
        d.mkdir(parents=True, exist_ok=True)
    env["LOCALAPPDATA"] = str(local_app)
    env["APPDATA"] = str(app_data)
    env["TEMP"] = str(temp_dir)
    env["TMP"] = str(temp_dir)
    env["USERPROFILE"] = str(home_dir)
    env["HOME"] = str(home_dir)
    path_parts = [f"{windir}\\System32", windir, f"{windir}\\System32\\WindowsPowerShell\\v1.0"]
    git_exe = shutil.which("git")
    if git_exe:
        git_dir = str(Path(git_exe).resolve().parent)
        if not (Path(git_dir) / "adb.exe").exists() and not (Path(git_dir) / "appium.cmd").exists():
            path_parts.append(git_dir)
    env["PATH"] = ";".join(path_parts)
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONUTF8"] = "1"
    return env


def net_listeners(port: int) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    if not port:
        return out
    proc = subprocess.run(
        [str(NETSTAT_EXE), "-ano", "-p", "tcp"],
        text=True,
        capture_output=True,
        check=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    for line in proc.stdout.splitlines():
        m = re.match(r"^\s*TCP\s+(\S+):(\d+)\s+\S+\s+LISTENING\s+(\d+)\s*$", line)
        if m and int(m.group(2)) == port:
            out.append((m.group(1), int(m.group(3))))
    return out


def process_record(pid: int) -> dict[str, Any] | None:
    cmd = (
        f"$p = Get-CimInstance -Class Win32_Process -Filter \"ProcessId = {int(pid)}\" "
        f"-ErrorAction SilentlyContinue; "
        f"if ($p) {{ [ordered]@{{pid=[int]$p.ProcessId;parent=[int]$p.ParentProcessId;"
        f"cmd=[string]$p.CommandLine;name=[string]$p.Name;"
        f"created=$p.CreationDate.ToUniversalTime().ToString('o')}} | ConvertTo-Json -Compress }}"
    )
    res = subprocess.run(
        [str(POWERSHELL_EXE), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", cmd],
        text=True,
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    txt = res.stdout.strip()
    if not txt:
        return None
    try:
        return json.loads(txt)
    except ValueError:
        return None


def owned_chain(leaf_pid: int, root_pid: int) -> list[dict[str, Any]]:
    chain: list[dict[str, Any]] = []
    cur = leaf_pid
    for _ in range(10):
        rec = process_record(cur)
        if not rec:
            raise RuntimeError(f"Process {cur} exited during ownership verification.")
        chain.append(rec)
        if cur == root_pid:
            return chain
        parent = int(rec["parent"])
        if parent < 1 or parent == cur:
            break
        cur = parent
    raise RuntimeError(f"Listener PID {leaf_pid} does not descend from owned launcher PID {root_pid}.")


def kill_owned_pid_tree(pid: int) -> None:
    """Terminate only the exact process tree owned by this harness."""
    subprocess.run(
        [str(Path(os.environ.get("WINDIR", r"C:\Windows")) / "System32" / "taskkill.exe"),
         "/PID", str(int(pid)), "/T", "/F"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def http_json(port: int, method: str, path: str, *, body: Any = None, token: str = "", timeout: int = 10) -> tuple[int, Any, dict[str, str]]:
    conn = HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        headers = {
            "Host": f"127.0.0.1:{port}",
            "Origin": f"http://127.0.0.1:{port}",
            "Accept": "application/json",
        }
        raw_body = None
        if body is not None:
            raw_body = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if token:
            headers["X-PUMA-Token"] = token
        conn.request(method, path, body=raw_body, headers=headers)
        resp = conn.getresponse()
        data = resp.read()
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        ctype = resp_headers.get("content-type", "")
        if "json" in ctype:
            return resp.status, json.loads(data.decode("utf-8")), resp_headers
        return resp.status, data, resp_headers
    finally:
        conn.close()


class LiveCanvasServer:
    """Manages one owned Start-PUMA-Canvas.ps1 Normal process against an isolated DataDir."""

    def __init__(self, install_dir: Path, data_dir: Path, work_dir: Path, label: str) -> None:
        self.install_dir = install_dir
        self.launcher = install_dir / "canvas" / "Start-PUMA-Canvas.ps1"
        self.data_dir = data_dir
        self.work_dir = work_dir
        self.label = label
        self.stdout_log = work_dir / f"server-{label}.stdout.log"
        self.stderr_log = work_dir / f"server-{label}.stderr.log"
        self.proc: subprocess.Popen[bytes] | None = None
        self.port: int = 0
        self.owner_pid: int = 0
        self.chain: list[dict[str, Any]] = []
        self.token: str = ""
        self.bootstrap: dict[str, Any] = {}

    def start(self, timeout_s: float = 35.0) -> dict[str, Any]:
        if not self.launcher.is_file():
            raise FileNotFoundError(f"Launcher missing: {self.launcher}")
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        env = sanitized_child_env(self.work_dir / f"env-{self.label}", self.work_dir / f"home-{self.label}")
        args = [
            str(POWERSHELL_EXE), "-NoLogo", "-NoProfile", "-NonInteractive",
            "-File", str(self.launcher),
            "-NoBrowser", "-Port", "0",
            "-DataDir", str(self.data_dir),
        ]
        out_f = self.stdout_log.open("wb")
        err_f = self.stderr_log.open("wb")
        try:
            self.proc = subprocess.Popen(
                args,
                cwd=str(self.work_dir),
                env=env,
                stdout=out_f,
                stderr=err_f,
                stdin=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        finally:
            out_f.close()
            err_f.close()

        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                stderr_tail = self.stderr_log.read_text(encoding="utf-8", errors="replace")[-1200:]
                stdout_tail = self.stdout_log.read_text(encoding="utf-8", errors="replace")[-800:]
                raise RuntimeError(
                    f"Start-PUMA-Canvas.ps1 ({self.label}) exited early with {self.proc.returncode}.\n"
                    f"STDOUT: {stdout_tail}\nSTDERR: {stderr_tail}"
                )
            text = self.stdout_log.read_text(encoding="utf-8", errors="replace")
            m = re.search(r"NORMAL WORKBENCH \(PHYSICAL TRANSPORT NOT QUALIFIED\) \| http://127\.0\.0\.1:(\d+)/", text)
            if m:
                self.port = int(m.group(1))
                break
            time.sleep(0.2)

        if not self.port:
            raise RuntimeError(f"Live server ({self.label}) did not bind within {timeout_s}s.")
        if self.port in FORBIDDEN_PORTS:
            raise RuntimeError(f"Refusing forbidden port {self.port}.")

        owners = net_listeners(self.port)
        if len(owners) != 1 or owners[0][0] != "127.0.0.1":
            raise RuntimeError(f"Unexpected listener owners for port {self.port}: {owners}")
        self.owner_pid = owners[0][1]
        self.chain = owned_chain(self.owner_pid, self.proc.pid)

        status, boot, _ = http_json(self.port, "GET", "/api/bootstrap")
        if status != 200 or not isinstance(boot, dict):
            raise RuntimeError(f"/api/bootstrap failed: HTTP {status}")
        self.bootstrap = boot
        self.token = str(boot.get("token") or "")
        return {
            "label": self.label,
            "port": self.port,
            "launcher_pid": self.proc.pid,
            "owner_pid": self.owner_pid,
            "chain": self.chain,
            "data_dir": str(self.data_dir),
            "mode": boot.get("mode"),
            "preview": boot.get("preview"),
            "canvas_source_commit": boot.get("canvas_source_commit"),
            "app_version": boot.get("app_version"),
            "release_stage": boot.get("release_stage"),
            "devices_count": len(boot.get("devices") or []),
            "scenarios_count": len(boot.get("scenarios") or []),
        }

    def stop(self) -> dict[str, Any]:
        result: dict[str, Any] = {"label": self.label, "port": self.port, "leftover_listeners": []}
        if self.proc is not None:
            try:
                if self.proc.poll() is None:
                    kill_owned_pid_tree(self.proc.pid)
                    try:
                        self.proc.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        pass
                if self.owner_pid:
                    rec = process_record(self.owner_pid)
                    if rec and str(self.data_dir).lower() in str(rec.get("cmd") or "").lower():
                        kill_owned_pid_tree(self.owner_pid)
            finally:
                result["launcher_exited"] = self.proc.poll() is not None
                if self.port:
                    for _ in range(15):
                        rem = net_listeners(self.port)
                        if not rem:
                            break
                        time.sleep(0.15)
                    result["leftover_listeners"] = net_listeners(self.port)
        return result


class _DragObserverSocket:
    """Thin WebSocket wrapper capturing Input.dragIntercepted events from Chromium."""

    def __init__(self, inner: websocket.WebSocket) -> None:
        self.inner = inner
        self.drag_data: list[dict[str, Any]] = []

    def send(self, *args: Any, **kwargs: Any) -> Any:
        return self.inner.send(*args, **kwargs)

    def recv(self) -> str:
        raw = self.inner.recv()
        try:
            msg = json.loads(raw)
        except ValueError:
            return raw
        if msg.get("method") == "Input.dragIntercepted":
            self.drag_data.append(msg["params"]["data"])
        return raw

    def close(self) -> Any:
        return self.inner.close()


class DevToolsClient:
    """CDP client that forwards ALL Canvas /api/* traffic to the live server (zero mocks)."""

    def __init__(self, ws: websocket.WebSocket, allowed_port: int, allow_discover: bool = False) -> None:
        self.ws: Any = ws
        self.seq = 0
        self.allowed_port = allowed_port
        self.origin = f"http://127.0.0.1:{allowed_port}"
        self.allow_discover = allow_discover
        self.requests: list[list[str]] = []
        self.blocked: list[list[str]] = []
        self.exceptions: list[str] = []
        self.dialogs: list[str] = []
        self.last_response_status: dict[str, int] = {}

    def send(self, method: str, params: dict[str, Any] | None = None) -> int:
        self.seq += 1
        ident = self.seq
        self.ws.send(json.dumps({"id": ident, "method": method, "params": params or {}}))
        return ident

    def _is_allowed_request(self, req: dict[str, Any]) -> bool:
        url = str(req.get("url") or "")
        method = str(req.get("method") or "").upper()
        parts = urlsplit(url)
        if method == "GET" and parts.scheme == "blob" and parts.path.startswith(self.origin + "/"):
            return True
        if parts.scheme == "data" and method == "GET":
            return True
        if parts.scheme != "http" or parts.netloc != f"127.0.0.1:{self.allowed_port}":
            return False
        path = parts.path.rstrip("/") or "/"
        if path in BLOCKED_MUTATION_PATHS:
            return False
        if path == "/api/discover" and not self.allow_discover:
            return False
        return method in {"GET", "POST", "HEAD"}

    def _handle_event(self, msg: dict[str, Any]) -> None:
        ev = msg.get("method")
        if ev == "Fetch.requestPaused":
            params = msg["params"]
            req = params["request"]
            method = str(req.get("method") or "")
            path = urlsplit(str(req.get("url") or "")).path
            if self._is_allowed_request(req):
                if path.startswith("/api/"):
                    self.requests.append([method, path])
                self.send("Fetch.continueRequest", {"requestId": params["requestId"]})
            else:
                self.blocked.append([method, urlsplit(str(req.get("url") or "")).netloc + path])
                self.send("Fetch.failRequest", {"requestId": params["requestId"], "errorReason": "BlockedByClient"})
        elif ev == "Network.responseReceived":
            resp = msg.get("params", {}).get("response", {})
            u = urlsplit(str(resp.get("url") or ""))
            if u.netloc == f"127.0.0.1:{self.allowed_port}" and u.path.startswith("/api/"):
                self.last_response_status[u.path] = int(resp.get("status") or 0)
        elif ev == "Runtime.exceptionThrown":
            details = msg.get("params", {}).get("exceptionDetails", {})
            text = str(details.get("exception", {}).get("description") or details.get("text") or "JS exception")
            self.exceptions.append(text[:400])
        elif ev == "Page.javascriptDialogOpening":
            dmsg = str(msg.get("params", {}).get("message") or "")
            self.dialogs.append(dmsg)
            self.send("Page.handleJavaScriptDialog", {"accept": False})

    def call(self, method: str, params: dict[str, Any] | None = None, timeout_s: float = 25.0) -> dict[str, Any]:
        ident = self.send(method, params)
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            msg = json.loads(self.ws.recv())
            if msg.get("method"):
                self._handle_event(msg)
            if msg.get("id") == ident:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method}: {msg['error'].get('message')}")
                return msg.get("result", {})
        raise TimeoutError(f"Timed out waiting for CDP response to {method}")

    def ev(self, expr: str) -> Any:
        res = self.call("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
        if "exceptionDetails" in res:
            exc = res["exceptionDetails"]
            raise RuntimeError(str(exc.get("exception", {}).get("description") or exc.get("text"))[:400])
        return res.get("result", {}).get("value")

    def pump(self, seconds: float = 0.08) -> None:
        self.ev("new Promise(r => setTimeout(r, " + str(int(seconds * 1000)) + "))")

    def close(self) -> None:
        try:
            self.ws.close()
        except Exception:
            pass


class OwnedChrome:
    """Real Windows Chrome browser bound to 127.0.0.1 ephemeral CDP port with retry logic."""

    def __init__(
        self,
        chrome_path: Path,
        profile_dir: Path,
        download_dir: Path,
        log_path: Path,
        server_port: int,
        *,
        mode: str = "headless",
        allow_discover: bool = False,
    ) -> None:
        self.chrome_path = chrome_path
        self.profile_dir = profile_dir
        self.download_dir = download_dir
        self.log_path = log_path
        self.server_port = server_port
        self.mode = mode
        self.allow_discover = allow_discover
        self.proc: subprocess.Popen[bytes] | None = None
        self.cdp_port: int = 0
        self.browser_ws_path: str = ""
        self.cdp: DevToolsClient | None = None

    def _assert_cdp_owner(self) -> None:
        if not self.proc or self.proc.poll() is not None:
            raise RuntimeError("Owned Chrome process is not running.")
        owners = net_listeners(self.cdp_port)
        if not owners or not all(addr in ("127.0.0.1", "[::1]") and pid == self.proc.pid for addr, pid in owners):
            raise RuntimeError(f"CDP port {self.cdp_port} ownership mismatch (pid={self.proc.pid}): {owners}")

    def _guarded_ws(self, url: str, scope: str) -> websocket.WebSocket:
        u = urlsplit(url)
        if u.scheme != "ws" or u.hostname != "127.0.0.1" or u.port != self.cdp_port:
            raise RuntimeError(f"Refusing non-local WS URL: {url}")
        if not u.path.startswith(f"/devtools/{scope}/"):
            raise RuntimeError(f"Unexpected CDP WS scope: {u.path}")
        self._assert_cdp_owner()
        return websocket.create_connection(
            url,
            timeout=15,
            suppress_origin=True,
            http_proxy_host=None,
            http_no_proxy=["127.0.0.1", "localhost"],
        )

    def start(self, width: int = 1366, height: int = 768, theme: str = "light") -> DevToolsClient:
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        self.download_dir.mkdir(parents=True, exist_ok=True)
        prefs_path = self.profile_dir / "Default" / "Preferences"
        prefs_path.parent.mkdir(parents=True, exist_ok=True)
        prefs_path.write_text(
            json.dumps({
                "download": {
                    "default_directory": str(self.download_dir),
                    "prompt_for_download": False,
                    "directory_upgrade": True,
                }
            }),
            encoding="utf-8",
        )
        mode_flags = ["--headless=new"] if self.mode == "headless" else ["--window-position=-3200,-3200"]
        argv = [
            str(self.chrome_path),
            *mode_flags,
            "--force-renderer-accessibility",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-default-apps",
            "--disable-extensions",
            "--disable-sync",
            "--dns-prefetch-disable",
            "--disable-background-mode",
            "--metrics-recording-only",
            "--remote-debugging-port=0",
            "--remote-debugging-address=127.0.0.1",
            f"--window-size={width},{height}",
            "--no-proxy-server",
            "--host-resolver-rules=EXCLUDE 127.0.0.1, EXCLUDE localhost, MAP * ~NOTFOUND",
            f"--user-data-dir={self.profile_dir}",
            "about:blank",
        ]
        chrome_env = dict(os.environ)
        host_local = os.environ.get("QA_CHROME_HOST_LOCALAPPDATA")
        host_user = os.environ.get("QA_CHROME_HOST_USERPROFILE")
        if host_local:
            chrome_env["LOCALAPPDATA"] = host_local
        if host_user:
            chrome_env["USERPROFILE"] = host_user
        log_fh = self.log_path.open("wb")
        try:
            self.proc = subprocess.Popen(
                argv,
                stdout=log_fh,
                stderr=log_fh,
                stdin=subprocess.DEVNULL,
                env=chrome_env,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        finally:
            log_fh.close()

        active_port_file = self.profile_dir / "DevToolsActivePort"
        lines: list[str] = []
        for _ in range(120):
            if self.proc.poll() is not None:
                raise RuntimeError(f"Owned Chrome exited before writing DevToolsActivePort (rc={self.proc.returncode}).")
            if active_port_file.is_file():
                try:
                    raw = active_port_file.read_text(encoding="ascii").splitlines()
                    if len(raw) >= 2 and raw[0].strip().isdigit() and raw[1].startswith("/devtools/browser/"):
                        lines = raw
                        break
                except OSError:
                    pass
            time.sleep(0.15)
        if not lines:
            raise RuntimeError("DevToolsActivePort retry timed out.")
        self.cdp_port = int(lines[0].strip())
        self.browser_ws_path = lines[1].strip()
        if self.cdp_port == self.server_port or self.cdp_port in FORBIDDEN_PORTS:
            raise RuntimeError(f"Invalid CDP port {self.cdp_port}.")

        # Retry /json/list until page target appears.
        pages: list[dict[str, Any]] = []
        for _ in range(40):
            try:
                self._assert_cdp_owner()
                st, data, _ = http_json(self.cdp_port, "GET", "/json/list", timeout=5)
                if st == 200 and isinstance(data, list):
                    pages = [p for p in data if p.get("type") == "page"]
                    if pages:
                        break
            except Exception:
                pass
            time.sleep(0.15)
        if len(pages) < 1:
            raise RuntimeError("Owned Chrome did not expose a page target.")

        self.cdp = DevToolsClient(
            self._guarded_ws(pages[0]["webSocketDebuggerUrl"], "page"),
            self.server_port,
            allow_discover=self.allow_discover,
        )
        self.cdp.call("Page.enable")
        self.cdp.call("Runtime.enable")
        self.cdp.call("Network.enable")
        self.cdp.call("Accessibility.enable")
        self.cdp.call("Fetch.enable", {"patterns": [{"urlPattern": "*", "requestStage": "Request"}]})
        self.set_viewport(width, height, theme)
        self.set_download_behavior()
        nav = self.cdp.call("Page.navigate", {"url": f"http://127.0.0.1:{self.server_port}/"})
        if nav.get("errorText"):
            raise RuntimeError(f"Navigation failed: {nav['errorText']}")
        wait_js(self.cdp, "Normal UI boot", f"{visible('#load-btn')} && !document.querySelector('#load-btn').disabled", 25.0)
        return self.cdp

    def set_viewport(self, width: int, height: int, theme: str) -> None:
        assert self.cdp is not None
        self.cdp.call("Emulation.setDeviceMetricsOverride", {
            "width": width, "height": height, "deviceScaleFactor": 1, "mobile": False,
        })
        self.cdp.call("Emulation.setEmulatedMedia", {
            "features": [{"name": "prefers-color-scheme", "value": theme}],
        })

    def set_download_behavior(self) -> None:
        assert self.cdp is not None
        bws = self._guarded_ws(f"ws://127.0.0.1:{self.cdp_port}{self.browser_ws_path}", "browser")
        bclient = DevToolsClient(bws, self.server_port, allow_discover=self.allow_discover)
        try:
            bclient.call("Browser.setDownloadBehavior", {
                "behavior": "allow", "downloadPath": str(self.download_dir), "eventsEnabled": True,
            })
        finally:
            bclient.close()
        try:
            self.cdp.call("Page.setDownloadBehavior", {"behavior": "allow", "downloadPath": str(self.download_dir)})
        except RuntimeError:
            pass

    def close(self) -> dict[str, Any]:
        out: dict[str, Any] = {"pid": self.proc.pid if self.proc else None, "cdp_port": self.cdp_port, "leftover_cdp_listeners": []}
        if self.cdp:
            self.cdp.close()
            self.cdp = None
        if self.proc and self.proc.poll() is None:
            if self.cdp_port and self.browser_ws_path:
                try:
                    self._assert_cdp_owner()
                    bws = self._guarded_ws(f"ws://127.0.0.1:{self.cdp_port}{self.browser_ws_path}", "browser")
                    bws.send(json.dumps({"id": 1, "method": "Browser.close", "params": {}}))
                    bws.close()
                    self.proc.wait(timeout=8)
                except Exception:
                    pass
            if self.proc.poll() is None:
                kill_owned_pid_tree(self.proc.pid)
                try:
                    self.proc.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    pass
        if self.proc:
            out["exited"] = self.proc.poll() is not None
        if self.cdp_port:
            out["leftover_cdp_listeners"] = net_listeners(self.cdp_port)
        return out


# ---------- DOM / Input / AXTree Helpers ----------

def qs(sel: str) -> str:
    return "document.querySelector(" + json.dumps(sel) + ")"


def visible(sel: str) -> str:
    return (
        "(e=>!!e && !!e.getClientRects().length && getComputedStyle(e).visibility!=='hidden' "
        "&& !e.closest('[hidden]'))(" + qs(sel) + ")"
    )


def wait_js(cdp: DevToolsClient, label: str, expr: str, timeout_s: float = 12.0) -> Any:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        val = cdp.ev(expr)
        if val:
            return val
        time.sleep(0.1)
    snap = cdp.ev(
        "({title:document.title, dialogs:[...document.querySelectorAll('dialog[open]')].map(d=>d.id),"
        "auxTitle:document.querySelector('#aux-dialog-title')?.innerText||'',"
        "status:document.querySelector('#status-pill')?.innerText||''})"
    )
    raise AssertionError(f"Timed out waiting for {label}; DOM={snap}")


def physical_click_at(cdp: DevToolsClient, x: float, y: float) -> None:
    cdp.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
    cdp.call("Input.dispatchMouseEvent", {"type": "mousePressed", "button": "left", "x": x, "y": y, "clickCount": 1})
    cdp.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "button": "left", "x": x, "y": y, "clickCount": 1})


def click(cdp: DevToolsClient, sel: str, timeout_s: float = 10.0) -> None:
    wait_js(cdp, f"visible {sel}", visible(sel), timeout_s)
    pt = cdp.ev(
        "(e=>{e.scrollIntoView({block:'center',inline:'nearest'});"
        "const r=e.getBoundingClientRect();const x=r.x+r.width/2,y=r.y+r.height/2;"
        "return {x,y,hit:e.contains(document.elementFromPoint(x,y)),disabled:!!e.disabled};})(" + qs(sel) + ")"
    )
    assert pt and pt["hit"] and not pt["disabled"], (sel, pt)
    physical_click_at(cdp, pt["x"], pt["y"])
    cdp.pump(0.06)


def fill(cdp: DevToolsClient, sel: str, text: str) -> None:
    wait_js(cdp, f"visible {sel}", visible(sel), 10.0)
    ok = cdp.ev(
        "(e=>{e.scrollIntoView({block:'center',inline:'nearest'});e.focus();"
        "if(e.select)e.select();return e===document.activeElement;})(" + qs(sel) + ")"
    )
    assert ok, f"Could not focus {sel}"
    # Clear existing content cleanly even for search/url inputs where select() may leave chars.
    cdp.ev(
        "(e=>{const proto=e instanceof HTMLTextAreaElement?HTMLTextAreaElement.prototype:HTMLInputElement.prototype;"
        "Object.getOwnPropertyDescriptor(proto,'value').set.call(e,'');"
        "e.dispatchEvent(new Event('input',{bubbles:true}));})(" + qs(sel) + ")"
    )
    if text:
        cdp.call("Input.insertText", {"text": text})
    actual = cdp.ev(qs(sel) + ".value")
    assert actual == text, (sel, actual, text)


def press_key(cdp: DevToolsClient, action: str) -> None:
    reverse = action == "Shift+Tab"
    key, code, vk = KEY_MAP["Tab" if reverse else action]
    args: dict[str, Any] = {
        "key": key, "code": code, "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk,
    }
    if reverse:
        args["modifiers"] = 8
    if action == "Space":
        args.update(text=" ", unmodifiedText=" ")
    elif action == "Enter":
        args.update(text="\r", unmodifiedText="\r")
    for kind in ("keyDown", "keyUp"):
        payload = args if kind == "keyDown" else {k: v for k, v in args.items() if k not in {"text", "unmodifiedText"}}
        cdp.call("Input.dispatchKeyEvent", {"type": kind, **payload})
    cdp.pump(0.04)


def assert_active(cdp: DevToolsClient, sel: str, ring: bool = False) -> None:
    cond = f"document.activeElement==={qs(sel)}"
    if ring:
        cond += (
            " && (e=>{const s=e.matches('.ic-switch input')?e.parentElement.querySelector('.ic-switch-ui'):"
            "(e.matches('#run-mode-popover [data-run-mode]')?(e.closest('.ic-run-mode-choice')||e):e);"
            "const css=getComputedStyle(s);return e.matches(':focus-visible')&&"
            "parseFloat(css.outlineWidth)>=2&&css.outlineStyle!=='none'})(" + qs(sel) + ")"
        )
    wait_js(cdp, f"focus {sel}", cond, 8.0)


def tab_to(cdp: DevToolsClient, sel: str, max_steps: int = 18, direction: str = "Tab") -> list[str]:
    visited: list[str] = []
    for _ in range(max_steps):
        cur = cdp.ev(
            f"({{id:document.activeElement?.id||document.activeElement?.dataset?.pickDevice||document.activeElement?.dataset?.configureDevice||document.activeElement?.tagName||'',hit:document.activeElement==={qs(sel)}}})"
        )
        if cur["hit"]:
            return visited
        visited.append(cur["id"])
        press_key(cdp, direction)
    raise AssertionError(f"Keyboard focus did not reach {sel}; visited={visited}")


def ax_node(cdp: DevToolsClient, sel: str) -> dict[str, Any]:
    for attempt in range(12):
        root = cdp.call("DOM.getDocument", {"depth": 0})["root"]["nodeId"]
        nid = cdp.call("DOM.querySelector", {"nodeId": root, "selector": sel})["nodeId"]
        if nid:
            backend_id = cdp.call("DOM.describeNode", {"nodeId": nid})["node"]["backendNodeId"]
            nodes = cdp.call("Accessibility.getPartialAXTree", {"backendNodeId": backend_id, "fetchRelatives": False})["nodes"]
            hits = [n for n in nodes if n.get("backendDOMNodeId") == backend_id and not n.get("ignored")]
            if len(hits) == 1:
                ax = hits[0]
                return {
                    "role": ax.get("role", {}).get("value", ""),
                    "name": " ".join(str(ax.get("name", {}).get("value", "")).split()),
                    "value": ax.get("value", {}).get("value"),
                    "states": {
                        p["name"]: p.get("value", {}).get("value")
                        for p in ax.get("properties", [])
                        if p["name"] in {"pressed", "focused", "focusable", "checked", "expanded", "hasPopup"}
                    },
                }
        if attempt < 11:
            time.sleep(0.12)
    raise AssertionError(f"AX node not found for {sel}")


def wait_has_text(cdp: DevToolsClient, sel: str, expected: str, timeout_s: float = 10.0) -> str:
    wait_js(cdp, f"{sel} contains {expected!r}", f"{visible(sel)} && {qs(sel)}.innerText.includes({json.dumps(expected)})", timeout_s)
    return str(cdp.ev(qs(sel) + ".innerText"))


def close_aux_modal(cdp: DevToolsClient, sel: str = "#aux-dialog") -> None:
    if cdp.ev(visible(sel + "[open]")):
        press_key(cdp, "Escape")
        try:
            wait_js(cdp, f"modal closed {sel}", f"!{visible(sel + '[open]')}", 3.0)
        except AssertionError:
            # Chromium's first Escape inside <input type="search"> clears text instead of cancelling <dialog>
            if cdp.ev(visible(sel + "[open]")):
                press_key(cdp, "Escape")
                wait_js(cdp, f"modal closed {sel} (2nd Esc)", f"!{visible(sel + '[open]')}", 4.0)


def ensure_complete_run_mode(cdp: DevToolsClient) -> None:
    """Restore run mode to 'complete' via real UI control if an earlier test changed it."""
    if cdp.ev(visible("#run-mode-popover")):
        press_key(cdp, "Escape")
        wait_js(cdp, "run-mode closed", f"!{visible('#run-mode-popover')}", 4.0)
    is_complete = bool(cdp.ev("!!document.querySelector('[data-run-mode=\"complete\"]')?.checked"))
    if not is_complete and cdp.ev("!!document.querySelector('#run-mode-btn')"):
        click(cdp, "#run-mode-btn")
        wait_js(cdp, "run-mode open for reset", visible("#run-mode-popover"), 6.0)
        if not cdp.ev("document.querySelector('[data-run-mode=\"complete\"]')?.disabled"):
            cdp.ev(
                "(()=>{const r=document.querySelector('[data-run-mode=\"complete\"]');"
                "if(r){r.checked=true;r.dispatchEvent(new Event('change',{bubbles:true}));}})()"
            )
        press_key(cdp, "Escape")
        wait_js(cdp, "run-mode closed after reset", f"!{visible('#run-mode-popover')}", 4.0)


def reset_to_blank(cdp: DevToolsClient) -> None:
    close_aux_modal(cdp, "#export-run-dialog")
    close_aux_modal(cdp, "#aux-dialog")
    if cdp.ev(visible("#unsaved-discard-btn")):
        click(cdp, "#unsaved-discard-btn")
        wait_js(cdp, "unsaved dismissed", f"!{visible('#aux-dialog[open]')}", 6.0)
    press_key(cdp, "Escape")
    close_aux_modal(cdp, "#aux-dialog")
    if cdp.ev("document.querySelector('#node-card') && !document.querySelector('#node-card').hidden"):
        click(cdp, "#node-card-close")
    if cdp.ev("document.querySelectorAll('#node-layer [data-node-id]').length > 0"):
        click(cdp, "#clear-btn")
        wait_js(cdp, "clear confirm modal", visible("#clear-confirm-btn"), 6.0)
        click(cdp, "#clear-confirm-btn")
        wait_js(cdp, "canvas cleared", "document.querySelectorAll('#node-layer [data-node-id]').length === 0", 6.0)
    if cdp.ev("document.querySelector('[data-plan-view=\"\"]')?.getAttribute('aria-pressed') !== 'true'"):
        click(cdp, '[data-plan-view=""]')
    cdp.ev("(()=>{if(document.querySelector('#inv-tab-actions')?.getAttribute('aria-selected')!=='true'){document.querySelector('#inv-tab-actions')?.click();}})()")
    ensure_complete_run_mode(cdp)


def _element_center(cdp: DevToolsClient, sel: str) -> dict[str, float]:
    pt = cdp.ev(
        "(s=>{const e=document.querySelector(s);if(!e||!e.getClientRects().length)return null;"
        "e.scrollIntoView({block:'center',inline:'nearest'});"
        "const r=e.getBoundingClientRect();"
        "const x=Math.min(innerWidth-2,Math.max(2,r.left+r.width/2));"
        "const y=Math.min(innerHeight-2,Math.max(2,r.top+r.height/2));"
        "const h=document.elementFromPoint(x,y);"
        "if(!h||!e.contains(h))return null;"
        "return {x,y};})(" + json.dumps(sel) + ")"
    )
    if not pt:
        raise AssertionError(f"Drag endpoint missing or obscured: {sel}")
    return pt


def trusted_drag_drop(
    cdp: DevToolsClient,
    source_sel: str,
    target_sel: str,
    *,
    expected_action: tuple[str, str],
) -> dict[str, Any]:
    """Perform a trusted Chromium drag-and-drop and verify pointerdown/dragstart/drop MIME."""
    start = _element_center(cdp, source_sel)
    end = _element_center(cdp, target_sel)
    assert abs(start["x"] - end["x"]) + abs(start["y"] - end["y"]) > 24, (start, end)
    tracked = _DragObserverSocket(cdp.ws)
    cdp.ws = tracked
    pressed = False
    drag_data = None
    dropped = False
    try:
        cdp.ev(
            "((source,target)=>{const c=[source,target].map(s=>document.querySelector(s));"
            "const events=[];let chip=null;"
            "function obs(e){if(e.type==='pointerdown'){const h=e.target.closest(source);"
            "chip=(h&&h===document.querySelector(source))?h:null;}"
            "if(e.type==='pointerdown'||e.type==='dragstart'||e.type==='drop'){"
            "events.push({type:e.type,trusted:e.isTrusted,"
            "action:e.target.closest('[data-drag-action]')?.dataset.dragAction||null,"
            "inSource:!!chip&&chip.isConnected&&chip.contains(e.target),"
            "inTarget:!!c[1]&&c[1].contains(e.target)});}}"
            "document.addEventListener('pointerdown',obs,true);"
            "document.addEventListener('dragstart',obs,true);"
            "document.addEventListener('drop',obs,true);"
            "window.__qaDrag={events,dispose:()=>{"
            "document.removeEventListener('pointerdown',obs,true);"
            "document.removeEventListener('dragstart',obs,true);"
            "document.removeEventListener('drop',obs,true);}};})("
            + json.dumps(source_sel) + "," + json.dumps(target_sel) + ")"
        )
        cdp.call("Input.setInterceptDrags", {"enabled": True})
        cdp.call("Input.dispatchMouseEvent", {"type": "mouseMoved", **start})
        start = _element_center(cdp, source_sel)
        cdp.call("Input.dispatchMouseEvent", {"type": "mousePressed", "button": "left", "buttons": 1, "clickCount": 1, **start})
        pressed = True
        for i in range(1, 8):
            pt = {axis: start[axis] + (end[axis] - start[axis]) * i / 8 for axis in ("x", "y")}
            cdp.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "button": "left", "buttons": 1, **pt})
            if tracked.drag_data:
                break
        for _ in range(25):
            if tracked.drag_data:
                break
            time.sleep(0.05)
            cdp.ev("true")
        assert len(tracked.drag_data) == 1, f"Expected 1 dragIntercepted event, got {len(tracked.drag_data)}"
        drag_data = tracked.drag_data[0]
        items = [it for it in drag_data.get("items", []) if it.get("mimeType") == ACTION_MIME]
        assert len(items) == 1, f"Expected {ACTION_MIME} item in drag payload."
        payload = json.loads(items[0]["data"])
        assert (payload.get("appId"), payload.get("actionId")) == expected_action, payload
        for ev_type in ("dragEnter", "dragOver", "drop"):
            cdp.call("Input.dispatchDragEvent", {"type": ev_type, "data": drag_data, **end})
        dropped = True
        events = cdp.ev("window.__qaDrag.events")
        assert [e["type"] for e in events] == ["pointerdown", "dragstart", "drop"], events
        assert all(e["trusted"] for e in events) and events[0]["inSource"] and events[1]["inSource"] and events[2]["inTarget"], events
        return {"source": source_sel, "target": target_sel, "payload": payload, "events": events}
    finally:
        if drag_data and not dropped:
            try:
                cdp.call("Input.dispatchDragEvent", {"type": "dragCancel", "data": drag_data, **end})
            except Exception:
                pass
        if pressed:
            try:
                cdp.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "button": "left", "buttons": 0, "clickCount": 1, **end})
            except Exception:
                pass
        try:
            cdp.call("Input.setInterceptDrags", {"enabled": False})
            cdp.ev("window.__qaDrag?.dispose(); delete window.__qaDrag")
        except Exception:
            pass
        cdp.ws = tracked.inner


def wait_download(cdp: DevToolsClient, download_dir: Path, pattern: str, timeout_s: float = 14.0) -> Path:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        matches = [p for p in download_dir.glob(pattern) if p.is_file() and p.stat().st_size > 0]
        partial = list(download_dir.glob("*.crdownload"))
        if len(matches) == 1 and not partial:
            return matches[0]
        cdp.ev("true")
        time.sleep(0.1)
    raise AssertionError(f"Download matching {pattern} did not finish; dir={[p.name for p in download_dir.glob('*')]}")


def inspect_windows_uia(chrome_pid: int, expected_suffixes: list[str]) -> dict[str, Any]:
    """Read-only Windows UI Automation inspection via PowerShell UIAutomationClient."""
    clean_suffixes = [s.lstrip("…").strip() for s in expected_suffixes if s.strip()]
    suffix_json = json.dumps(clean_suffixes, ensure_ascii=True)
    script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$targetPid = {int(chrome_pid)}
$suffixes = ConvertFrom-Json '{suffix_json}'
$root = [System.Windows.Automation.AutomationElement]::RootElement
$pidCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ProcessIdProperty, $targetPid)
$wins = $root.FindAll([System.Windows.Automation.TreeScope]::Children, $pidCond)
$names = New-Object System.Collections.Generic.List[string]
$docFound = $false
foreach ($w in $wins) {{
    $desc = $w.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
    foreach ($el in $desc) {{
        $ct = $el.Current.ControlType.ProgrammaticName
        if ($ct -eq 'ControlType.Document') {{ $docFound = $true }}
        $nm = [string]$el.Current.Name
        if ($nm -and $nm.Length -le 240 -and $names.Count -lt 250) {{
            if ($nm -match 'Bench Moto|Moto G32|USB ADB|Wireless ADB|ID ') {{ $names.Add($nm) }}
        }}
    }}
}}
$matched = @()
foreach ($s in $suffixes) {{
    if (@($names | Where-Object {{ $_ -like "*$s*" }}).Count -gt 0) {{ $matched += $s }}
}}
[ordered]@{{
    window_count = $wins.Count
    document_element_found = $docFound
    matching_uia_names = @($names | Select-Object -Unique)
    matched_suffixes = $matched
}} | ConvertTo-Json -Depth 5 -Compress
"""
    res = subprocess.run(
        [str(POWERSHELL_EXE), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script],
        text=True,
        capture_output=True,
        timeout=20,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if res.returncode != 0:
        return {
            "uia_invoked": True,
            "uia_error": (res.stderr or res.stdout).strip()[:400],
            "window_count": 0,
            "document_element_found": False,
            "matched_suffixes": [],
        }
    try:
        parsed = json.loads(res.stdout.strip())
        parsed["uia_invoked"] = True
        return parsed
    except ValueError:
        return {
            "uia_invoked": True,
            "uia_error": res.stdout.strip()[:400],
            "window_count": 0,
            "document_element_found": False,
            "matched_suffixes": [],
        }


# ---------- Isolated SQLite Fixture Seeding (Zero API Mocking) ----------

def seed_roster() -> list[dict[str, Any]]:
    return [
        {
            "id": DEV_USB_ID, "alias": SAME_MODEL_ALIAS, "model": SAME_MODEL_NAME,
            "transport": "USB ADB", "state": "device", "platform": "android",
            "origin_provenance": "adb_discovery", "device_origin": "physical",
            "is_synthetic": False, "physical_identity_observed": True,
            "serial": "QAUSB0001A1B2C3",
        },
        {
            "id": DEV_WIFI_ID, "alias": SAME_MODEL_ALIAS, "model": SAME_MODEL_NAME,
            "transport": "Wireless ADB", "state": "device", "platform": "android",
            "origin_provenance": "adb_discovery", "device_origin": "physical",
            "is_synthetic": False, "physical_identity_observed": True,
            "serial": "192.0.2.10:5555",
        },
        {
            "id": DEV_EMU_ID, "alias": "Saved Android VM", "model": "SDK test device",
            "transport": "Emulator", "state": "device", "platform": "android",
            "origin_provenance": "adb_discovery", "device_origin": "physical",
            "is_synthetic": False, "physical_identity_observed": False,
            "serial": "emulator-5554",
        },
        {
            "id": DEV_UNK_ID, "alias": "Emulator", "model": "Unknown test model",
            "transport": "ADB", "state": "device", "platform": "android",
            "origin_provenance": "manual_registration", "device_origin": "unknown",
            "is_synthetic": False, "physical_identity_observed": False,
            "serial": "QAUNK000999XYZ",
        },
        {
            "id": DEV_SYN_ID, "alias": "Example account", "model": "Demo test model",
            "transport": "Simulated fixture", "state": "device", "platform": "android",
            "origin_provenance": "synthetic_fixture", "device_origin": "synthetic",
            "is_synthetic": True, "physical_identity_observed": False,
            "serial": "SYN-QA-880DEF",
        },
    ]


def seed_isolated_sqlite(install_dir: Path, data_dir: Path, chrome_version: str) -> dict[str, Any]:
    """Initialize workbench.sqlite3 using Canvas's own migrations & insert synthetic QA fixtures."""
    ts = utc_now()
    # First run migrations via the installed candidate's own Python/migrations.py (no server mock).
    init_code = (
        "import os, sys; from pathlib import Path; "
        f"sys.path.insert(0, {json.dumps(str(install_dir / 'canvas'))}); "
        f"os.environ['PUMA_WORKBENCH_DATA'] = {json.dumps(str(data_dir))}; "
        f"os.environ['PUMA_RESEARCH_ROOT'] = {json.dumps(str(install_dir))}; "
        "import workbench as wb; wb.setup()"
    )
    init_py = install_dir / "puma" / ".venv" / "Scripts" / "python.exe"
    init_env = sanitized_child_env(data_dir.parent / "seed-env", data_dir.parent / "seed-home")
    res = subprocess.run(
        [str(init_py), "-I", "-B", "-c", init_code],
        env=init_env,
        text=True,
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if res.returncode != 0:
        raise RuntimeError(f"Schema init failed: {res.stderr or res.stdout}")

    db_path = data_dir / "workbench.sqlite3"
    roster = seed_roster()
    packages_for_usb = [
        {
            "package": SETTINGS_PKG, "name": "Android Settings",
            "app_version": SETTINGS_RECORDED_VER, "app_build": "33",
            "kind": "system", "observed_at": ts,
        },
        {
            "package": "com.android.chrome", "name": "Google Chrome",
            "app_version": chrome_version, "app_build": "8103",
            "kind": "user", "observed_at": ts,
        },
    ] + [
        {
            "package": f"com.example.qa.pkg{i:03d}",
            "name": f"QA Unsupported App {i:03d}",
            "app_version": f"1.{i}.0",
            "app_build": str(100 + i),
            "kind": "user",
            "observed_at": ts,
        }
        for i in range(1, UNSUPPORTED_PKG_COUNT + 1)
    ]

    with sqlite3.connect(str(db_path)) as db:
        db.execute("PRAGMA foreign_keys = OFF")
        for idx, dev in enumerate(roster, start=1):
            details = {
                "model": dev["model"],
                "manufacturer": "QA Fixture",
                "transport": dev["transport"],
                "state": dev["state"],
                "platform": dev["platform"],
                "android": "13" if dev["id"] == DEV_USB_ID else "14",
                "api": "33" if dev["id"] == DEV_USB_ID else "34",
                "origin_provenance": dev["origin_provenance"],
                "device_origin": dev["device_origin"],
                "is_synthetic": dev["is_synthetic"],
                "physical_identity_observed": dev["physical_identity_observed"],
            }
            if dev["id"] == DEV_USB_ID:
                details["packages"] = packages_for_usb
                details["package_scan"] = ts
            elif dev["id"] == DEV_WIFI_ID:
                details["packages"] = [
                    {
                        "package": "com.android.chrome", "name": "Google Chrome",
                        "app_version": chrome_version, "app_build": "8103",
                        "kind": "user", "observed_at": ts,
                    }
                ]
                details["package_scan"] = ts
            db.execute(
                "INSERT INTO devices(id, serial, alias, last_seen, details) VALUES(?, ?, ?, ?, ?)",
                (dev["id"], dev["serial"], dev["alias"], ts, json.dumps(details)),
            )
            ep_id = f"ep-qa-{idx:04d}"
            db.execute(
                """INSERT INTO device_epochs(
                    id, device_id, epoch_number, label, reason, started_at, ended_at,
                    is_active, os_version, os_build, security_patch, created_by, notes
                ) VALUES(?, ?, 1, 'Lifecycle 1 — QA Seed', 'Seeded isolated fixture', ?, '', 1, ?, '', '', 'qa_seed', '')""",
                (ep_id, dev["id"], ts, details["android"]),
            )
            db.execute(
                "INSERT INTO entity_versions(entity_type, entity_id, version, updated_at) VALUES('device', ?, 1, ?)",
                (dev["id"], ts),
            )
            for pkg in details.get("packages") or []:
                db.execute(
                    """INSERT INTO app_installations(
                        id, device_id, epoch_id, package, app_name, kind, version_name, version_code,
                        installed_at, updated_at, first_observed_at, last_observed_at,
                        previous_version, previous_build, change_detected_at, compatibility_state, regression_state
                    ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, '', '', ?, ?, '', '', '', 'unknown', 'none')""",
                    (
                        f"ai-{uuid.uuid4().hex[:12]}", dev["id"], ep_id,
                        pkg["package"], pkg["name"], pkg["kind"],
                        pkg["app_version"], pkg["app_build"], ts, ts,
                    ),
                )

        def make_action_node(nid: str, app_id: str, action_id: str, label: str, did: str, inputs: dict[str, Any], x: int, y: int) -> dict[str, Any]:
            return {
                "id": nid, "kind": "action", "app_id": app_id, "action_id": action_id,
                "label": label, "device_id": did, "target_device_id": "",
                "inputs": inputs, "x": x, "y": y,
                "ground_truth": {}, "preconditions": {}, "repeat": {"count": 1}, "overrides": [],
            }

        scenarios = [
            {
                "id": SEEDED_SCENARIO_MIXED, "name": "QA Mixed Targets Plan", "revision": 1, "seed": 1,
                "defaults": {}, "metadata": {}, "groups": [], "edges": [], "phone_roles": [],
                "nodes": [
                    make_action_node("mx-1", "google_chrome", "visit_url_new_tab", "VM browser action", DEV_EMU_ID, {"url_string": "https://example.test/mix-1"}, 120, 160),
                    make_action_node("mx-2", "google_chrome", "visit_url_new_tab", "USB browser action", DEV_USB_ID, {"url_string": "https://example.test/mix-2"}, 340, 160),
                    make_action_node("mx-3", "google_chrome", "visit_url_new_tab", "Unconfirmed browser action", DEV_UNK_ID, {"url_string": "https://example.test/mix-3"}, 560, 160),
                    make_action_node("mx-4", "google_chrome", "visit_url_new_tab", "Demo browser action", DEV_SYN_ID, {"url_string": "https://example.test/mix-4"}, 780, 160),
                ],
            },
            {
                "id": SEEDED_SCENARIO_TWO_PHONE, "name": "QA Two-Phone Roles Plan", "revision": 2, "seed": 1,
                "defaults": {}, "metadata": {}, "groups": [], "edges": [],
                "phone_roles": [
                    {"role_id": "r-sender", "label": "Sender", "device_id": DEV_USB_ID, "platform": "android"},
                    {"role_id": "r-receiver", "label": "Receiver", "device_id": DEV_WIFI_ID, "platform": "android"},
                ],
                "nodes": [
                    {**make_action_node("tp-1", "google_chrome", "visit_url_new_tab", "Sender browser step", DEV_USB_ID, {"url_string": CHROME_URL_1}, 120, 160), "device_role_id": "r-sender"},
                    {**make_action_node("tp-2", "google_chrome", "visit_url_new_tab", "Receiver browser step", DEV_WIFI_ID, {"url_string": CHROME_URL_2}, 420, 160), "device_role_id": "r-receiver"},
                ],
            },
            {
                "id": SEEDED_SCENARIO_SETTINGS, "name": "QA Settings Version Drift Plan", "revision": 1, "seed": 1,
                "defaults": {"require_app_version": True}, "metadata": {}, "groups": [], "edges": [],
                "phone_roles": [],
                "nodes": [
                    make_action_node("st-1", "settings", "get_brightness", "Read brightness on Android 13", DEV_USB_ID, {}, 180, 160),
                ],
            },
            {
                "id": SEEDED_SCENARIO_UNASSIGNED, "name": "QA Unassigned Role Plan", "revision": 1, "seed": 1,
                "defaults": {}, "metadata": {}, "groups": [], "edges": [],
                "phone_roles": [
                    {"role_id": "r-alpha", "label": "Role Alpha", "device_id": DEV_USB_ID, "platform": "android"},
                    {"role_id": "r-beta", "label": "Role Beta", "device_id": "", "platform": "android"},
                ],
                "nodes": [
                    {**make_action_node("ua-1", "google_chrome", "visit_url_new_tab", "Alpha step", DEV_USB_ID, {"url_string": "https://example.test/alpha"}, 140, 160), "device_role_id": "r-alpha"},
                    {**make_action_node("ua-2", "google_chrome", "visit_url_new_tab", "Beta unassigned step", "", {"url_string": "https://example.test/beta"}, 420, 160), "device_role_id": "r-beta"},
                ],
            },
        ]
        for scn in scenarios:
            body_json = json.dumps(scn)
            # Give each seeded scenario a distinct monotonic timestamp so menu ordering is deterministic.
            scn_ts = datetime.fromtimestamp(
                datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
                + (10 if scn["id"] == SEEDED_SCENARIO_TWO_PHONE else 0),
                tz=timezone.utc,
            ).isoformat(timespec="milliseconds")
            db.execute(
                "INSERT INTO scenarios(id, name, revision, seed, body, updated_at, created_at) VALUES(?, ?, ?, ?, ?, ?, ?)",
                (scn["id"], scn["name"], scn["revision"], scn["seed"], body_json, scn_ts, scn_ts),
            )
            if scn["id"] == SEEDED_SCENARIO_TWO_PHONE:
                rev1 = {**scn, "revision": 1, "name": "QA Two-Phone Roles Plan (r1)"}
                db.execute(
                    "INSERT INTO scenario_revisions(scenario_id, revision, name, body, saved_at) VALUES(?, 1, ?, ?, ?)",
                    (scn["id"], rev1["name"], json.dumps(rev1), scn_ts),
                )
            db.execute(
                "INSERT INTO scenario_revisions(scenario_id, revision, name, body, saved_at) VALUES(?, ?, ?, ?, ?)",
                (scn["id"], scn["revision"], scn["name"], body_json, scn_ts),
            )

        # Two synthetic scenario runs (r1 older, r2 selected) for UX-13 & M5 real run-export!
        for srun_id, nrun_id, rev, label_summary in (
            (SEEDED_RUN_OLDER, SEEDED_RUN_NATIVE_OLDER, 1, "Earlier QA synthetic run"),
            (SEEDED_RUN_SELECTED, SEEDED_RUN_NATIVE_SELECTED, 2, "Selected QA synthetic run"),
        ):
            native_run = {
                "id": nrun_id,
                "attempt_id": f"att-{srun_id}",
                "app_id": "google_chrome",
                "app_name": "Google Chrome",
                "app_version": chrome_version,
                "app_build": "8103",
                "android": "13",
                "api": "33",
                "started": ts,
                "ended": ts,
                "execution_state": "passed",
                "observation_state": "not_checked",
                "review_state": "pending",
                "is_synthetic_simulation": True,
                "execution_channel": "synthetic",
                "record_origin": "canvas_run",
                "device_id": DEV_SYN_ID,
                "device_label": "Example account",
                "counts": {"PASS": 1, "FAIL": 0, "BLOCKED": 0, "SKIPPED": 0, "INCONCLUSIVE": 0, "UNKNOWN": 0},
                "cases": 1,
                "case_rows": [
                    {
                        "id": f"step-{srun_id}-1", "status": "PASS", "source": "synthetic",
                        "source_ref": "qa-seed", "at": ts, "action": "visit_url_new_tab",
                        "expected": "Synthetic step record only",
                        "observation": "Synthetic fixture return — no device touched.",
                    }
                ],
                "events": [],
                "artifacts": [],
                "metadata": {"execution_channel": "synthetic", "is_synthetic_simulation": True},
            }
            db.execute(
                "INSERT INTO runs(id, source, imported, body) VALUES(?, ?, ?, ?)",
                (nrun_id, f"qa-seed://{nrun_id}", ts, json.dumps(native_run)),
            )
            fitness = {
                "fingerprint": sha256_bytes(srun_id.encode()),
                "execution_channel": "synthetic",
                "is_synthetic_simulation": True,
                "attempt_history": [
                    {
                        "node_id": "tp-1", "iteration": 1, "sequence": 1,
                        "action_iteration": 1, "action_iteration_total": 1,
                        "attempt": 1, "state": "passed", "started_at": ts, "ended_at": ts,
                        "outcome": "Synthetic fixture return", "error": "",
                        "run_id": nrun_id, "device_id": DEV_SYN_ID,
                    }
                ],
            }
            db.execute(
                """INSERT INTO scenario_runs(
                    id, scenario_id, scenario_revision, state, started_at, ended_at,
                    summary, validation_json, log_text, fitness_json, run_ids_json
                ) VALUES(?, ?, ?, 'completed', ?, ?, ?, ?, '', ?, ?)""",
                (
                    srun_id, SEEDED_SCENARIO_TWO_PHONE, rev, ts, ts, label_summary,
                    json.dumps({"logical_valid": True}), json.dumps(fitness), json.dumps([nrun_id]),
                ),
            )
            db.execute(
                """INSERT INTO scenario_node_runs(
                    scenario_run_id, node_id, device_id, attempt, state, started_at, ended_at,
                    outcome, error, run_id, gtl_log, screenshot_path
                ) VALUES(?, 'tp-1', ?, 1, 'passed', ?, ?, 'Synthetic fixture return', '', ?, '', '')""",
                (srun_id, DEV_SYN_ID, ts, ts, nrun_id),
            )
        db.commit()
    return {
        "db_path": str(db_path),
        "devices_seeded": len(roster),
        "unsupported_packages_seeded": UNSUPPORTED_PKG_COUNT,
        "scenarios_seeded": [s["id"] for s in scenarios],
        "runs_seeded": [SEEDED_RUN_OLDER, SEEDED_RUN_SELECTED],
    }


def sqlite_quick_check(db_path: Path) -> dict[str, Any]:
    with sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True) as db:
        qc = db.execute("PRAGMA quick_check").fetchone()
        scenarios = db.execute("SELECT id, name, revision FROM scenarios ORDER BY id").fetchall()
        counts = {
            tbl: db.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
            for tbl in ("devices", "scenarios", "scenario_revisions", "scenario_runs", "runs", "app_installations")
        }
        return {"quick_check": qc[0] if qc else "error", "scenarios": scenarios, "counts": counts}


# ---------- Row Result Recording ----------

@dataclass
class QAContext:
    install_dir: Path
    output_dir: Path
    source_commit: str
    chrome_path: Path
    chrome_mode: str
    m1_receipt: dict[str, Any]
    selected_targets: set[str]
    rows: dict[str, dict[str, Any]] = field(default_factory=dict)
    milestones: dict[str, dict[str, Any]] = field(default_factory=dict)
    exported_portable_path: Path | None = None
    roster: list[dict[str, Any]] = field(default_factory=seed_roster)

    def wanted(self, key: str) -> bool:
        return key in self.selected_targets

    def record_row(self, row_id: str, status: str, observations: dict[str, Any], *, viewport_results: dict[str, Any] | None = None, limits: list[str] | None = None) -> None:
        entry = {
            "id": row_id,
            "status": status,
            "source_commit": self.source_commit,
            "recorded_utc": utc_now(),
            "viewport_results": viewport_results or {},
            "observations": observations,
            "limits": limits or [],
        }
        self.rows[row_id] = entry
        ev_dir = self.output_dir / "evidence"
        ev_dir.mkdir(parents=True, exist_ok=True)
        p = ev_dir / f"{row_id}.json"
        raw = (json.dumps(entry, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        p.write_bytes(raw)
        entry["evidence_file"] = str(p)
        entry["evidence_sha256"] = sha256_bytes(raw)
        print(json.dumps({"row": row_id, "status": status, "sha256": entry["evidence_sha256"]}), flush=True)

    def record_milestone(self, mid: str, status: str, observations: dict[str, Any], limits: list[str] | None = None) -> None:
        entry = {
            "id": mid,
            "status": status,
            "source_commit": self.source_commit,
            "recorded_utc": utc_now(),
            "observations": observations,
            "limits": limits or [],
        }
        self.milestones[mid] = entry
        ev_dir = self.output_dir / "evidence"
        ev_dir.mkdir(parents=True, exist_ok=True)
        p = ev_dir / f"{mid}.json"
        raw = (json.dumps(entry, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        p.write_bytes(raw)
        entry["evidence_file"] = str(p)
        entry["evidence_sha256"] = sha256_bytes(raw)
        print(json.dumps({"milestone": mid, "status": status, "sha256": entry["evidence_sha256"]}), flush=True)


def run_row_safely(ctx: QAContext, row_id: str, fn: Any, cdp: DevToolsClient | None = None) -> None:
    if not ctx.wanted(row_id):
        return
    try:
        fn()
    except Exception as exc:
        ctx.record_row(
            row_id,
            "fail",
            {"error": str(exc), "traceback": traceback.format_exc(limit=6)},
            limits=["Unhandled assertion or runtime failure during live Windows Normal check."],
        )
    finally:
        if cdp is not None:
            try:
                close_aux_modal(cdp, "#export-run-dialog")
                close_aux_modal(cdp, "#aux-dialog")
                press_key(cdp, "Escape")
                close_aux_modal(cdp, "#aux-dialog")
                if cdp.ev("document.querySelector('#node-card') && !document.querySelector('#node-card').hidden"):
                    click(cdp, "#node-card-close")
                ensure_complete_run_mode(cdp)
            except Exception:
                pass


def load_saved_scenario(cdp: DevToolsClient, sid: str, expected_name: str) -> None:
    close_aux_modal(cdp, "#export-run-dialog")
    close_aux_modal(cdp, "#aux-dialog")
    press_key(cdp, "Escape")
    if cdp.ev(visible("#unsaved-discard-btn")):
        click(cdp, "#unsaved-discard-btn")
        wait_js(cdp, "unsaved dismissed before load", f"!{visible('#aux-dialog[open]')}", 6.0)
    click(cdp, "#load-btn")
    wait_js(cdp, "load popover open", visible("#load-popover"), 6.0)
    click(cdp, f'[data-load-scenario="{sid}"]')
    deadline = time.monotonic() + 10.0
    settled = False
    while time.monotonic() < deadline:
        if cdp.ev(visible("#unsaved-discard-btn")):
            click(cdp, "#unsaved-discard-btn")
            cdp.pump(0.2)
            continue
        ready = bool(cdp.ev(
            f"!{visible('#load-popover')} && !{visible('#aux-dialog[open]')} "
            f"&& {qs('#scenario-name')}.value === {json.dumps(expected_name)} "
            f"&& (!document.querySelector('#save-dirty-dot') || document.querySelector('#save-dirty-dot').hidden)"
        ))
        if ready:
            if settled:
                cdp.pump(0.15)
                return
            settled = True
        else:
            settled = False
        cdp.pump(0.15)
    wait_js(cdp, f"loaded scenario {sid}", f"!{visible('#aux-dialog[open]')} && {qs('#scenario-name')}.value === {json.dumps(expected_name)}", 2.0)
    cdp.pump(0.2)


def add_chrome_node_via_search(cdp: DevToolsClient, url: str | None = None) -> None:
    cdp.ev("(()=>{if(document.querySelector('#inv-tab-actions')?.getAttribute('aria-selected')!=='true'){document.querySelector('#inv-tab-actions')?.click();}})()")
    fill(cdp, "#inv-search", "visit url")
    chip_sel = '#action-chips [data-drag-app="google_chrome"][data-drag-action="visit_url_new_tab"]'
    before_n = int(cdp.ev("document.querySelectorAll('#node-layer [data-node-id]').length"))
    click(cdp, chip_sel)
    wait_js(cdp, "node added", f"document.querySelectorAll('#node-layer [data-node-id]').length === {before_n + 1}", 8.0)
    if url is not None:
        wait_js(cdp, "edit selected enabled", f"!!{qs('#edit-selected-node')} && !{qs('#edit-selected-node')}.disabled", 6.0)
        click(cdp, "#edit-selected-node")
        wait_js(cdp, "url input visible", visible("#node-config-form input[name='in:url_string']"), 8.0)
        fill(cdp, "#node-config-form input[name='in:url_string']", url)
        click(cdp, "#node-config-form button[type='submit']")
        wait_js(cdp, "editor closed", f"!{visible('#node-config-form input[name=\"in:url_string\"]')}", 8.0)


# ---------- Phase A: Clean 0-Device Normal Profile ----------

def run_phase_clean(ctx: QAContext) -> dict[str, Any]:
    data_dir = ctx.output_dir / "profiles" / "profile-clean-a"
    srv = LiveCanvasServer(ctx.install_dir, data_dir, ctx.output_dir / "logs", "clean-a")
    chrome: OwnedChrome | None = None
    phase_log: dict[str, Any] = {}
    try:
        info = srv.start()
        phase_log["server_start"] = info
        assert info["mode"] == "normal" and info["preview"] is False
        assert info["canvas_source_commit"] == ctx.source_commit
        assert info["devices_count"] == 0 and info["scenarios_count"] == 0

        chrome = OwnedChrome(
            ctx.chrome_path,
            ctx.output_dir / "chrome-profiles" / "clean-a",
            ctx.output_dir / "downloads" / "clean-a",
            ctx.output_dir / "logs" / "chrome-clean-a.log",
            srv.port,
            mode=ctx.chrome_mode,
        )
        cdp = chrome.start(1366, 768, "light")

        # Record M1 (combining PS integrity/negative checks + live -Port 0 launch)
        if ctx.wanted("M1"):
            ps_m1 = ctx.m1_receipt or {}
            ok = (
                bool(ps_m1.get("integrity_ok"))
                and bool(ps_m1.get("occupied_port_refused"))
                and bool(ps_m1.get("missing_dependency_refused"))
                and info["port"] not in FORBIDDEN_PORTS
                and info["mode"] == "normal"
                and info["preview"] is False
                and info["canvas_source_commit"] == ctx.source_commit
            )
            ctx.record_milestone(
                "M1",
                "pass_live_windows_normal" if ok else "fail",
                {"ps_checks": ps_m1, "live_port0_launch": info},
            )

        # UX-26: Empty canvas cue + keyboard Enter adds exactly one action
        def check_ux26() -> None:
            vp_res: dict[str, Any] = {}
            for w, h, theme in VIEWPORTS:
                chrome.set_viewport(w, h, theme)
                reset_to_blank(cdp)
                cap = wait_has_text(cdp, "#board-caption", "Click or drag an action to add it.")
                assert "Enter or Space" in cap, cap
                fill(cdp, "#inv-search", "visit url")
                chip_sel = '#action-chips [data-drag-app="google_chrome"][data-drag-action="visit_url_new_tab"]'
                wait_js(cdp, "chip visible", visible(chip_sel), 8.0)
                cdp.ev(f"({qs(chip_sel)}.focus(), document.activeElement==={qs(chip_sel)})")
                press_key(cdp, "Enter")
                wait_js(cdp, "exactly 1 node added by Enter", "document.querySelectorAll('#node-layer [data-node-id]').length === 1", 8.0)
                cdp.pump(0.2)
                count = int(cdp.ev("document.querySelectorAll('#node-layer [data-node-id]').length"))
                assert count == 1, count
                vp_res[f"{w}x{h}-{theme}"] = {"caption": cap, "nodes_after_enter": count}
            ctx.record_row("UX-26", "pass_live_windows_normal", {"keyboard_single_add": True}, viewport_results=vp_res)

        run_row_safely(ctx, "UX-26", check_ux26)

        # UX-23: Chrome starter preview reads 1 blueprint & 2 actions, review lists both
        def check_ux23() -> None:
            vp_res: dict[str, Any] = {}
            for w, h, theme in VIEWPORTS:
                chrome.set_viewport(w, h, theme)
                reset_to_blank(cdp)
                click(cdp, "#inv-tab-blueprints")
                wait_js(cdp, "starter button visible", visible("#browser-starter-btn"), 8.0)
                click(cdp, "#browser-starter-btn")
                wait_js(cdp, "starter inspect open", visible("#insp-bp-place-btn"), 8.0)
                modal_text = str(cdp.ev(qs("#aux-dialog-body") + ".innerText"))
                assert "Open initial URL" in modal_text and "Visit follow-up URL" in modal_text, modal_text[:400]
                click(cdp, "#insp-bp-place-btn")
                wait_js(cdp, "blueprint node placed", "document.querySelectorAll('#node-layer [data-node-id]').length === 1", 8.0)
                caption = wait_has_text(cdp, "#plan-caption", "1 blueprint · 2 actions")
                click(cdp, "#run-btn")
                wait_js(cdp, "review modal opened", visible("#aux-dialog[open]"), 10.0)
                rev_text = str(cdp.ev(qs("#aux-dialog-body") + ".innerText"))
                assert "1 blueprint · 2 actions" in rev_text, rev_text[:500]
                assert "Open initial URL" in rev_text and "Visit follow-up URL" in rev_text, rev_text[:500]
                close_aux_modal(cdp)
                vp_res[f"{w}x{h}-{theme}"] = {"caption": caption, "both_actions_in_review": True}
            ctx.record_row("UX-23", "pass_live_windows_normal", {"starter_id": "bp-builtin-browser-activity"}, viewport_results=vp_res)

        run_row_safely(ctx, "UX-23", check_ux23)

        # UX-06: Board, input editor, and review agree on both exact URLs; required blanks get inline errors
        def check_ux06() -> None:
            vp_res: dict[str, Any] = {}
            for w, h, theme in VIEWPORTS:
                chrome.set_viewport(w, h, theme)
                reset_to_blank(cdp)
                # 1. Negative URL inline rejection on plain Chrome action
                add_chrome_node_via_search(cdp)
                click(cdp, "#edit-selected-node")
                wait_js(cdp, "node url field", visible("#node-config-form input[name='in:url_string']"), 8.0)
                fill(cdp, "#node-config-form input[name='in:url_string']", "javascript:void(0)")
                click(cdp, "#node-config-form button[type='submit']")
                err_txt = wait_has_text(cdp, "#node-form-error", "HTTP(S) URL")
                click(cdp, "#node-card-close")
                # 2. Chrome starter blueprint: blank required URL error + exact two-URL agreement
                reset_to_blank(cdp)
                click(cdp, "#inv-tab-blueprints")
                click(cdp, "#browser-starter-btn")
                click(cdp, "#insp-bp-place-btn")
                wait_js(cdp, "bp placed", "document.querySelectorAll('#node-layer [data-node-id]').length === 1", 8.0)
                bp_nid = str(cdp.ev("document.querySelector('#node-layer [data-node-id]').dataset.nodeId"))
                click(cdp, f'[data-node-id="{bp_nid}"]')
                click(cdp, "#edit-selected-node")
                wait_js(cdp, "bp url param 1", visible("input[name='bp_param:url']"), 8.0)
                fill(cdp, "input[name='bp_param:url']", "")
                wait_js(cdp, "inline blank URL error", "document.querySelector('input[name=\"bp_param:url\"]').getAttribute('aria-invalid') === 'true'", 6.0)
                inline_err = wait_has_text(cdp, "#bp-required-url-0", "Enter a URL before running.")
                fill(cdp, "input[name='bp_param:url']", STARTER_URL_1)
                fill(cdp, "input[name='bp_param:second_url']", STARTER_URL_2)
                click(cdp, "#node-config-form button[type='submit']")
                wait_js(cdp, "bp editor closed", f"!{visible('#node-config-form input[name=\"bp_param:url\"]')}", 8.0)
                board_txt = str(cdp.ev(qs(f'[data-node-id="{bp_nid}"]') + ".innerText"))
                # Reopen editor to confirm editor retains both exact URLs
                click(cdp, "#edit-selected-node")
                wait_js(cdp, "reopened url input", visible("input[name='bp_param:url']"), 8.0)
                ed_u1 = str(cdp.ev("document.querySelector('input[name=\"bp_param:url\"]').value"))
                ed_u2 = str(cdp.ev("document.querySelector('input[name=\"bp_param:second_url\"]').value"))
                assert ed_u1 == STARTER_URL_1 and ed_u2 == STARTER_URL_2, (ed_u1, ed_u2)
                click(cdp, "#node-card-close")
                # Check review modal agrees on both exact URLs
                click(cdp, "#run-btn")
                wait_js(cdp, "review modal", visible("#aux-dialog[open]"), 10.0)
                rev_txt = str(cdp.ev(qs("#aux-dialog-body") + ".innerText"))
                assert STARTER_URL_1 in rev_txt and STARTER_URL_2 in rev_txt, rev_txt[:600]
                close_aux_modal(cdp)
                vp_res[f"{w}x{h}-{theme}"] = {
                    "js_url_rejected": err_txt,
                    "blank_inline_error": inline_err,
                    "editor_urls": [ed_u1, ed_u2],
                    "board_mentions_urls": [STARTER_URL_1 in board_txt, STARTER_URL_2 in board_txt],
                    "review_mentions_both_urls": True,
                }
            ctx.record_row("UX-06", "pass_live_windows_normal", {"exact_urls": [STARTER_URL_1, STARTER_URL_2]}, viewport_results=vp_res)

        run_row_safely(ctx, "UX-06", check_ux06)

        # UX-08 + UX-22 + M2 (Clear Canvas trusted drag + live POST /api/scenarios/validate 0 devices + Save r1 -> Edit -> Cancel -> r1 -> Save r2 -> Restart!)
        draft_name = "QA Live Clean Draft"
        saved_sid = ""
        m2_clear_drag: dict[str, Any] = {}

        if ctx.wanted("UX-08") or ctx.wanted("UX-22") or ctx.wanted("M2"):
            chrome.set_viewport(1366, 768, "light")
            reset_to_blank(cdp)
            st0, scns0, _ = http_json(srv.port, "GET", "/api/scenarios")
            assert st0 == 200 and scns0 == [], scns0

            # Node 1 via click + edit URL
            add_chrome_node_via_search(cdp, CHROME_URL_1)

            # Check UX-22 unqualified pre-review & post-prepareRun Cancel against #status-pill (live W1 fix!)
            ux22_vp: dict[str, Any] = {}
            if ctx.wanted("UX-22"):
                try:
                    for w, h, theme in VIEWPORTS:
                        chrome.set_viewport(w, h, theme)
                        before_btn = str(cdp.ev(qs("#run-btn") + ".innerText")).strip()
                        before_pill = str(wait_js(
                            cdp,
                            "#status-pill shows unqualified state",
                            f"{visible('#status-pill')} && /Live|attention/i.test({qs('#status-pill')}.innerText)",
                            10.0,
                        )).strip()
                        assert "Start run" not in before_btn, before_btn
                        assert "Live setup checks passed" not in before_pill, before_pill
                        click(cdp, "#run-btn")
                        wait_js(cdp, "UX-22 review dialog", visible("#aux-dialog[open]"), 10.0)
                        assert not cdp.ev("!!document.querySelector('#confirm-live-btn, #test-begin-btn')")
                        dlg_title = str(cdp.ev(qs("#aux-dialog-title") + ".innerText"))
                        close_btn = "#run-readiness-close" if cdp.ev(visible("#run-readiness-close")) else "#aux-dialog-close"
                        click(cdp, close_btn)
                        wait_js(cdp, "UX-22 review closed", f"!{visible('#aux-dialog[open]')}", 6.0)
                        after_pill = str(cdp.ev(qs("#status-pill") + ".innerText")).strip()
                        assert "Live setup checks passed" not in after_pill, after_pill
                        assert "Live readiness not checked" not in after_pill or "not reviewed" in after_pill.lower() or "attention" in after_pill.lower()
                        # Step mode check
                        click(cdp, "#run-mode-btn")
                        click(cdp, '[data-run-mode="step"]')
                        press_key(cdp, "Escape")
                        step_pill = wait_has_text(cdp, "#status-pill", "Live runs use Complete")
                        click(cdp, "#run-mode-btn")
                        click(cdp, '[data-run-mode="complete"]')
                        press_key(cdp, "Escape")
                        ux22_vp[f"{w}x{h}-{theme}"] = {
                            "run_btn": before_btn,
                            "pill_before_review": before_pill,
                            "review_title": dlg_title,
                            "pill_after_cancel": after_pill,
                            "step_mode_pill": step_pill,
                            "no_confirm_live_btn": True,
                        }
                    chrome.set_viewport(1366, 768, "light")
                    ctx.record_row(
                        "UX-22",
                        "partial_requires_bench_profile",
                        {
                            "unqualified_path_verified_live": True,
                            "prepare_run_cancel_status_pill_synced": True,
                            "qualified_admitted_state": "not_reachable_without_reviewed_bench_profile",
                        },
                        viewport_results=ux22_vp,
                        limits=["Live 0-device Normal without a reviewed bench profile cannot enter the admitted 'Run on real phones?' state."],
                    )
                except Exception as exc:
                    ctx.record_row("UX-22", "fail", {"error": str(exc), "traceback": traceback.format_exc(limit=5)})

            # Node 2 via TRUSTED POINTER DRAG-AND-DROP onto Clear Canvas (#canvas-viewport)
            fill(cdp, "#inv-search", "visit url")
            chip_sel = '#action-chips [data-drag-app="google_chrome"][data-drag-action="visit_url_new_tab"]'
            m2_clear_drag = trusted_drag_drop(
                cdp, chip_sel, "#canvas-viewport",
                expected_action=("google_chrome", "visit_url_new_tab"),
            )
            wait_js(cdp, "two nodes after clear canvas drag", "document.querySelectorAll('#node-layer [data-node-id]').length === 2", 8.0)
            click(cdp, "#edit-selected-node")
            wait_js(cdp, "node 2 url field", visible("#node-config-form input[name='in:url_string']"), 8.0)
            fill(cdp, "#node-config-form input[name='in:url_string']", CHROME_URL_2)
            click(cdp, "#node-config-form button[type='submit']")
            wait_js(cdp, "node 2 editor closed", f"!{visible('#node-config-form input[name=\"in:url_string\"]')}", 8.0)

            # Confirm UX-08 live zero-interception persistence cycle:
            # 0 -> open/cancel Review -> 0 -> explicit Save (r1) -> edit -> open/cancel Review -> still r1 -> explicit Save (r2)
            if ctx.wanted("UX-08"):
                try:
                    val_count_before = sum(1 for m, p in cdp.requests if m == "POST" and p == "/api/scenarios/validate")
                    click(cdp, "#run-btn")
                    wait_js(cdp, "UX-08 unsaved review opens", visible("#aux-dialog[open]"), 10.0)
                    _, scns_during, _ = http_json(srv.port, "GET", "/api/scenarios")
                    close_btn = "#run-readiness-close" if cdp.ev(visible("#run-readiness-close")) else "#aux-dialog-close"
                    click(cdp, close_btn)
                    wait_js(cdp, "UX-08 unsaved review closes", f"!{visible('#aux-dialog[open]')}", 6.0)
                    _, scns_after0, _ = http_json(srv.port, "GET", "/api/scenarios")
                    val_count_after = sum(1 for m, p in cdp.requests if m == "POST" and p == "/api/scenarios/validate")
                    assert val_count_after > val_count_before, "Expected REAL POST /api/scenarios/validate to fire."
                    assert scns_during == [] and scns_after0 == [], (scns_during, scns_after0)

                    # Explicit Save -> r1
                    fill(cdp, "#scenario-name", draft_name)
                    click(cdp, "#save-btn")
                    deadline_r1 = time.monotonic() + 10.0
                    scns_r1: list[dict[str, Any]] = []
                    while time.monotonic() < deadline_r1:
                        _, scns_r1, _ = http_json(srv.port, "GET", "/api/scenarios")
                        if len(scns_r1) == 1 and scns_r1[0]["name"] == draft_name:
                            break
                        cdp.pump(0.12)
                    assert len(scns_r1) == 1 and scns_r1[0]["name"] == draft_name, scns_r1
                    saved_sid = scns_r1[0]["id"]
                    _, rec_r1, _ = http_json(srv.port, "GET", f"/api/scenarios/{saved_sid}")
                    assert rec_r1["revision"] == 1, rec_r1["revision"]

                    # Edit node 2 URL -> open/cancel Review (1024x720 dark too!) -> STILL r1!
                    chrome.set_viewport(1024, 720, "dark")
                    node2_id = rec_r1["nodes"][1]["id"]
                    click(cdp, f'[data-node-id="{node2_id}"]')
                    click(cdp, "#edit-selected-node")
                    wait_js(cdp, "edit node 2", visible("#node-config-form input[name='in:url_string']"), 8.0)
                    edited_url_2 = "https://example.test/qa-candidate-step-two-rev2"
                    fill(cdp, "#node-config-form input[name='in:url_string']", edited_url_2)
                    click(cdp, "#node-config-form button[type='submit']")
                    wait_js(cdp, "editor closed rev2", f"!{visible('#node-config-form input[name=\"in:url_string\"]')}", 8.0)

                    click(cdp, "#run-btn")
                    wait_js(cdp, "UX-08 edited review opens", visible("#aux-dialog[open]"), 10.0)
                    close_btn = "#run-readiness-close" if cdp.ev(visible("#run-readiness-close")) else "#aux-dialog-close"
                    click(cdp, close_btn)
                    wait_js(cdp, "UX-08 edited review closes", f"!{visible('#aux-dialog[open]')}", 6.0)
                    _, rec_still_r1, _ = http_json(srv.port, "GET", f"/api/scenarios/{saved_sid}")
                    assert rec_still_r1["revision"] == 1, f"Cancel review bumped revision: {rec_still_r1['revision']}"

                    # Explicit Save -> r2
                    click(cdp, "#save-btn")
                    deadline_r2 = time.monotonic() + 10.0
                    rec_r2: dict[str, Any] = {}
                    while time.monotonic() < deadline_r2:
                        _, rec_r2, _ = http_json(srv.port, "GET", f"/api/scenarios/{saved_sid}")
                        if rec_r2.get("revision") == 2:
                            break
                        cdp.pump(0.12)
                    assert rec_r2["revision"] == 2, rec_r2["revision"]
                    assert rec_r2["nodes"][1]["inputs"]["url_string"] == edited_url_2

                    phase_log["ux08_saved_sid"] = saved_sid
                    phase_log["ux08_edited_url_2"] = edited_url_2
                    phase_log["ux08_validate_calls_forwarded_real"] = val_count_after
                    phase_log["ux08_pre_restart"] = {
                        "before_count": 0, "after_unsaved_review_cancel": 0,
                        "after_first_save_rev": 1, "after_edit_review_cancel_rev": 1,
                        "after_second_save_rev": 2,
                    }
                    phase_log["resolve_node_calls_via_ui"] = sum(
                        1 for m, p in cdp.requests if m == "POST" and p == "/api/scenarios/resolve-node"
                    )
                except Exception as exc:
                    ctx.record_row("UX-08", "fail", {"error": str(exc), "traceback": traceback.format_exc(limit=5)})

        phase_log["clear_canvas_drag"] = m2_clear_drag
        phase_log["requests_count"] = len(cdp.requests)
        phase_log["blocked_requests"] = cdp.blocked
        phase_log["browser_exceptions"] = cdp.exceptions
        assert not cdp.exceptions, cdp.exceptions
        assert not cdp.blocked, cdp.blocked
        phase_log["chrome_close"] = chrome.close()
        chrome = None
    finally:
        if chrome:
            phase_log["chrome_close"] = chrome.close()
        phase_log["server_stop"] = srv.stop()

    # Restart clean-a server to verify persistence across server restart (UX-08 + M2)!
    if saved_sid and "ux08_pre_restart" in phase_log:
        srv2 = LiveCanvasServer(ctx.install_dir, data_dir, ctx.output_dir / "logs", "clean-a-restart")
        chrome2: OwnedChrome | None = None
        try:
            srv2.start()
            chrome2 = OwnedChrome(
                ctx.chrome_path,
                ctx.output_dir / "chrome-profiles" / "clean-a-restart",
                ctx.output_dir / "downloads" / "clean-a-restart",
                ctx.output_dir / "logs" / "chrome-clean-a-restart.log",
                srv2.port,
                mode=ctx.chrome_mode,
            )
            cdp2 = chrome2.start(1366, 768, "light")
            load_saved_scenario(cdp2, saved_sid, draft_name)
            _, rec_disk, _ = http_json(srv2.port, "GET", f"/api/scenarios/{saved_sid}")
            assert rec_disk["revision"] == 2
            assert rec_disk["nodes"][1]["inputs"]["url_string"] == phase_log["ux08_edited_url_2"]
            qc = sqlite_quick_check(data_dir / "workbench.sqlite3")
            assert qc["quick_check"] == "ok" and qc["counts"]["scenarios"] == 1
            phase_log["restart_sqlite_check"] = qc
            ctx.record_row(
                "UX-08",
                "pass_live_windows_normal",
                {
                    **phase_log["ux08_pre_restart"],
                    "real_validate_posts_forwarded": phase_log["ux08_validate_calls_forwarded_real"],
                    "zero_api_mocks": True,
                    "restart_persisted_revision": 2,
                    "sqlite_quick_check": qc["quick_check"],
                },
                viewport_results={"1366x768-light": "0->review->0->save r1", "1024x720-dark": "edit->review->r1->save r2->restart r2"},
            )
            phase_log["chrome2_close"] = chrome2.close()
            chrome2 = None
        finally:
            if chrome2:
                phase_log["chrome2_close"] = chrome2.close()
            phase_log["server2_stop"] = srv2.stop()

    return phase_log


# ---------- Phase B: Seeded Multi-Device Normal Profile ----------

def run_phase_seeded(ctx: QAContext) -> dict[str, Any]:
    data_dir = ctx.output_dir / "profiles" / "profile-seeded-c"
    init_srv = LiveCanvasServer(ctx.install_dir, data_dir, ctx.output_dir / "logs", "seeded-init")
    init_info = init_srv.start()
    init_srv.stop()
    seed_info = seed_isolated_sqlite(ctx.install_dir, data_dir, "157.0.8103.80")
    srv = LiveCanvasServer(ctx.install_dir, data_dir, ctx.output_dir / "logs", "seeded-c")
    chrome: OwnedChrome | None = None
    phase_log: dict[str, Any] = {"init_server": init_info, "seed": seed_info}
    try:
        info = srv.start()
        phase_log["server_start"] = info
        assert info["devices_count"] == 5, info

        chrome = OwnedChrome(
            ctx.chrome_path,
            ctx.output_dir / "chrome-profiles" / "seeded-c",
            ctx.output_dir / "downloads" / "seeded-c",
            ctx.output_dir / "logs" / "chrome-seeded-c.log",
            srv.port,
            mode=ctx.chrome_mode,
        )
        cdp = chrome.start(1366, 768, "light")

        # Verify live /api/devices reflects real seeded DB records & classifications
        st_dev, live_devices, _ = http_json(srv.port, "GET", "/api/devices")
        assert st_dev == 200 and len(live_devices) == 5
        dev_by_id = {d["id"]: d for d in live_devices}
        phase_log["live_device_kinds"] = {k: v.get("recorded_device_kind") for k, v in dev_by_id.items()}

        disp_usb = expected_phone_display_name(dev_by_id[DEV_USB_ID], live_devices)
        disp_wifi = expected_phone_display_name(dev_by_id[DEV_WIFI_ID], live_devices)
        usb_suffix = disp_usb.split("ID ")[-1]
        wifi_suffix = disp_wifi.split("ID ")[-1]

        # UX-01: Keyboard + Chromium AXTree + Windows UIA (honest Narrator limit)
        def check_ux01() -> None:
            vp_res: dict[str, Any] = {}
            for w, h, theme in VIEWPORTS:
                chrome.set_viewport(w, h, theme)
                reset_to_blank(cdp)
                trigger, panel = "#device-pill", "#device-popover"
                p_usb = f'#device-list [data-pick-device="{DEV_USB_ID}"]'
                p_wifi = f'#device-list [data-pick-device="{DEV_WIFI_ID}"]'
                cdp.ev(f"({qs(trigger)}.focus(), document.activeElement==={qs(trigger)})")
                press_key(cdp, "Enter")
                wait_js(cdp, "device popover open", visible(panel), 6.0)
                wait_js(cdp, "device row rendered", visible(p_usb), 6.0)
                wait_js(cdp, "device list settled", "document.querySelector('#device-list')?.getAttribute('aria-busy') === 'false'", 6.0)
                cdp.pump(0.5)
                cdp.ev(f"{qs('#discover-btn')}.focus()")
                tab_to(cdp, p_usb, max_steps=28)
                ax_usb = ax_node(cdp, p_usb)
                assert SAME_MODEL_ALIAS in ax_usb["name"] and SAME_MODEL_NAME in ax_usb["name"], ax_usb
                assert "USB ADB" in ax_usb["name"] and usb_suffix in ax_usb["name"], (ax_usb, disp_usb)
                press_key(cdp, "Enter")
                wait_js(cdp, "popover closed after USB pick", f"!{visible(panel)}", 6.0)
                wait_has_text(cdp, "#active-device-label", usb_suffix)
                assert_active(cdp, trigger)

                press_key(cdp, "Space")
                wait_js(cdp, "popover reopened", visible(panel), 6.0)
                wait_js(cdp, "device row rendered reopen", visible(p_usb), 6.0)
                wait_js(cdp, "device list settled reopen", "document.querySelector('#device-list')?.getAttribute('aria-busy') === 'false'", 6.0)
                cdp.pump(0.5)
                assert cdp.ev(qs(p_usb) + ".getAttribute('aria-pressed')") == "true"
                cdp.ev(f"{qs('#discover-btn')}.focus()")
                tab_to(cdp, p_wifi, max_steps=28)
                ax_wifi = ax_node(cdp, p_wifi)
                assert "Wireless ADB" in ax_wifi["name"] and wifi_suffix in ax_wifi["name"], (ax_wifi, disp_wifi)
                assert ax_usb["name"] != ax_wifi["name"]
                press_key(cdp, "Space")
                wait_js(cdp, "popover closed after Wi-Fi pick", f"!{visible(panel)}", 6.0)
                wait_has_text(cdp, "#active-device-label", wifi_suffix)
                assert_active(cdp, trigger)

                # Inspect role comboboxes inside Phone roles dialog
                load_saved_scenario(cdp, SEEDED_SCENARIO_TWO_PHONE, "QA Two-Phone Roles Plan")
                cdp.ev(f"({qs(trigger)}.focus(), document.activeElement==={qs(trigger)})")
                press_key(cdp, "Enter")
                wait_js(cdp, "popover open for roles", visible(panel), 6.0)
                tab_to(cdp, "#plan-phone-roles", direction="Shift+Tab")
                press_key(cdp, "Enter")
                wait_has_text(cdp, "#aux-dialog-title", "Phone roles")
                sel1 = "#plan-role-rows > :nth-child(1) [data-bind-role]"
                sel2 = "#plan-role-rows > :nth-child(2) [data-bind-role]"
                tab_to(cdp, sel1)
                ax_r1 = ax_node(cdp, sel1)
                tab_to(cdp, sel2)
                ax_r2 = ax_node(cdp, sel2)
                assert ax_r1["role"] == "combobox" and "Sender" in ax_r1["name"], ax_r1
                assert ax_r2["role"] == "combobox" and "Receiver" in ax_r2["name"], ax_r2
                click(cdp, "#plan-role-cancel")

                uia_info: dict[str, Any] = {}
                if w == 1366:
                    # Open popover once more for live Windows UIA scan
                    click(cdp, trigger)
                    wait_js(cdp, "popover open for UIA", visible(panel), 6.0)
                    uia_info = inspect_windows_uia(chrome.proc.pid, [usb_suffix, wifi_suffix])
                    press_key(cdp, "Escape")
                    wait_js(cdp, "popover closed after UIA", f"!{visible(panel)}", 6.0)

                vp_res[f"{w}x{h}-{theme}"] = {
                    "expected_display_names": [disp_usb, disp_wifi],
                    "chromium_ax_buttons": [ax_usb, ax_wifi],
                    "chromium_ax_role_comboboxes": [ax_r1, ax_r2],
                    **({"windows_uia": uia_info} if uia_info else {}),
                }

            ctx.record_row(
                "UX-01",
                "partial_pending_human_narrator",
                {
                    "phoneDisplayName_suffixes": [usb_suffix, wifi_suffix],
                    "keyboard_distinguished_and_routed_by_id": True,
                    "human_narrator_audio": "pending_human_screen_reader_check",
                },
                viewport_results=vp_res,
                limits=["Real Windows Narrator/NVDA audio announcements require a human screen-reader check."],
            )

        run_row_safely(ctx, "UX-01", check_ux01, cdp)
        close_aux_modal(cdp, "#aux-dialog")
        press_key(cdp, "Escape")

        # UX-02: Emulator reads Emulator from saved inventory; mixed targets summary (real /api/scenarios/preview-bindings!)
        def check_ux02() -> None:
            vp_res: dict[str, Any] = {}
            for w, h, theme in VIEWPORTS:
                chrome.set_viewport(w, h, theme)
                reset_to_blank(cdp)
                click(cdp, "#device-pill")
                emu_sel = f'[data-pick-device="{DEV_EMU_ID}"]'
                emu_txt = wait_has_text(cdp, emu_sel, "Emulator")
                assert "Connected · USB ADB" not in emu_txt, emu_txt
                press_key(cdp, "Escape")

                load_saved_scenario(cdp, SEEDED_SCENARIO_MIXED, "QA Mixed Targets Plan")
                wait_js(cdp, "mixed nodes rendered", "document.querySelectorAll('#node-layer [data-node-id]').length === 4", 6.0)
                wait_js(cdp, "mixed plan disables Review run", f"{qs('#run-btn')}.disabled === true && {qs('#run-btn')}.title.includes('mixes Demo fixtures')", 6.0)
                run_title = str(cdp.ev(qs("#run-btn") + ".title"))
                assert "mixes Demo fixtures" in run_title, run_title
                click(cdp, "#status-pill")
                wait_has_text(cdp, "#aux-dialog-title", "Scenario checks")
                click(cdp, "#preview-bindings-btn")
                wait_has_text(cdp, "#aux-dialog-title", "Planned phone bindings")
                summary_txt = wait_has_text(cdp, "#binding-review-result", "Mixed recorded device types")
                body_txt = str(cdp.ev(qs("#aux-dialog-body") + ".innerText"))
                assert "These recorded device types cannot share one execution channel." in body_txt, body_txt[:400]
                rows = cdp.ev(
                    "[...document.querySelectorAll('#aux-dialog-body .ic-runtime-table tbody tr')]"
                    ".map(r=>[r.cells[0].innerText.trim(),r.cells[3].innerText.trim()])"
                )
                assert len(rows) == 4, rows
                expected_suffixes = ("(Emulator)", "(Physical handset)", "(Device type not established)", "(Demo fixture)")
                for (lbl, txt), suf in zip(rows, expected_suffixes):
                    assert txt.endswith(suf), (lbl, txt, suf)
                assert not cdp.ev("!!document.querySelector('#confirm-live-btn, #test-begin-btn')")
                close_aux_modal(cdp)
                vp_res[f"{w}x{h}-{theme}"] = {"emulator_badge": emu_txt, "summary": summary_txt, "rows": rows}
            ctx.record_row("UX-02", "pass_live_windows_normal", {"real_preview_bindings_called": True}, viewport_results=vp_res)

        run_row_safely(ctx, "UX-02", check_ux02, cdp)

        # UX-03: First-time user sees blocker without opening menu; Start run absent when unadmitted
        def check_ux03() -> None:
            vp_res: dict[str, Any] = {}
            for w, h, theme in VIEWPORTS:
                chrome.set_viewport(w, h, theme)
                load_saved_scenario(cdp, SEEDED_SCENARIO_TWO_PHONE, "QA Two-Phone Roles Plan")
                pill_vis = bool(cdp.ev(visible("#status-pill")))
                pill_txt = str(cdp.ev(qs("#status-pill") + ".innerText")).strip()
                btn_txt = str(cdp.ev(qs("#run-btn") + ".innerText")).strip()
                assert pill_vis and len(pill_txt) > 0, (pill_vis, pill_txt)
                assert btn_txt == "Review run" and "Start run" not in btn_txt, btn_txt
                vp_res[f"{w}x{h}-{theme}"] = {"status_pill": pill_txt, "run_btn": btn_txt}
            ctx.record_row("UX-03", "pass_live_windows_normal", {"start_run_absent_when_unadmitted": True}, viewport_results=vp_res)

        run_row_safely(ctx, "UX-03", check_ux03, cdp)

        # UX-04: One missing role qualification names the role and returns after fix
        def check_ux04() -> None:
            vp_res: dict[str, Any] = {}
            for w, h, theme in VIEWPORTS:
                chrome.set_viewport(w, h, theme)
                load_saved_scenario(cdp, SEEDED_SCENARIO_UNASSIGNED, "QA Unassigned Role Plan")
                click(cdp, "#run-btn")
                wait_js(cdp, "UX-04 blocker dialog", visible("#aux-dialog[open]"), 10.0)
                body_txt = str(cdp.ev(qs("#aux-dialog-body") + ".innerText"))
                title_txt = str(cdp.ev(qs("#aux-dialog-title") + ".innerText"))
                repair_vis = bool(cdp.ev(visible("#run-readiness-repair")))
                repair_lbl = str(cdp.ev(qs("#run-readiness-repair") + ".innerText")) if repair_vis else ""
                if repair_vis:
                    click(cdp, "#run-readiness-repair")
                    wait_js(cdp, "returned to node editor or devices", f"{visible('#node-card')} || {visible('#device-popover')}", 6.0)
                    press_key(cdp, "Escape")
                    if cdp.ev(visible("#node-card")):
                        click(cdp, "#node-card-close")
                else:
                    close_aux_modal(cdp)
                _, persisted, _ = http_json(srv.port, "GET", f"/api/scenarios/{SEEDED_SCENARIO_UNASSIGNED}")
                assert persisted["revision"] == 1
                assert persisted["phone_roles"][0]["device_id"] == DEV_USB_ID
                vp_res[f"{w}x{h}-{theme}"] = {
                    "dialog_title": title_txt,
                    "repair_button": repair_lbl,
                    "unaffected_role_persisted": True,
                    "body_excerpt": body_txt[:300],
                }
            ctx.record_row(
                "UX-04",
                "partial_requires_bench_profile",
                {"missing_role_binding_verified_live": True, "unaffected_role_preserved": True},
                viewport_results=vp_res,
                limits=["Full physical role qualification requires a reviewed bench profile."],
            )

        run_row_safely(ctx, "UX-04", check_ux04, cdp)

        # UX-05: Saved Settings 13 vs pin 16 observation has consistent language & states blocking status
        def check_ux05() -> None:
            vp_res: dict[str, Any] = {}
            for w, h, theme in VIEWPORTS:
                chrome.set_viewport(w, h, theme)
                load_saved_scenario(cdp, SEEDED_SCENARIO_SETTINGS, "QA Settings Version Drift Plan")
                # 1. Live validate response
                st_v, val_json, _ = http_json(
                    srv.port, "POST", "/api/scenarios/validate",
                    body={**http_json(srv.port, "GET", f"/api/scenarios/{SEEDED_SCENARIO_SETTINGS}")[1], "require_live_devices": True},
                    token=srv.token,
                )
                assert st_v == 200, st_v
                # 2. Run review dialog UI
                click(cdp, "#run-btn")
                wait_js(cdp, "UX-05 review dialog", visible("#aux-dialog[open]"), 10.0)
                rev_txt = str(cdp.ev(qs("#aux-dialog-body") + ".innerText"))
                assert "App version differs from pin" in rev_txt, rev_txt[:500]
                assert f"Recorded version: {SETTINGS_RECORDED_VER}" in rev_txt, rev_txt[:500]
                assert f"PUMA pin: {SETTINGS_EXPECTED_PIN}" in rev_txt, rev_txt[:500]
                has_block_copy = ("Blocks a standard run" in rev_txt) or ("Version warning" in rev_txt)
                assert has_block_copy, rev_txt[:600]
                close_aux_modal(cdp)
                # 3. Preview bindings modal
                click(cdp, "#status-pill")
                wait_has_text(cdp, "#aux-dialog-title", "Scenario checks")
                click(cdp, "#preview-bindings-btn")
                pb_txt = wait_has_text(cdp, "#aux-dialog-body", "App version differs from pin")
                assert f"Recorded version: {SETTINGS_RECORDED_VER}" in pb_txt and f"PUMA pin: {SETTINGS_EXPECTED_PIN}" in pb_txt
                close_aux_modal(cdp)
                vp_res[f"{w}x{h}-{theme}"] = {
                    "validate_saved_versions": val_json.get("layers", {}).get("operational", {}).get("saved_app_versions", []),
                    "consistent_label_in_review_and_bindings": True,
                    "states_blocking_or_warning": has_block_copy,
                }
            ctx.record_row("UX-05", "pass_live_windows_normal", {"recorded": SETTINGS_RECORDED_VER, "pin": SETTINGS_EXPECTED_PIN}, viewport_results=vp_res)

        run_row_safely(ctx, "UX-05", check_ux05, cdp)

        # UX-07: Keyboard reaches all modes & iterations; Escape restores focus; ARIA roles match
        def check_ux07() -> None:
            vp_res: dict[str, Any] = {}
            for w, h, theme in VIEWPORTS:
                chrome.set_viewport(w, h, theme)
                load_saved_scenario(cdp, SEEDED_SCENARIO_TWO_PHONE, "QA Two-Phone Roles Plan")
                ensure_complete_run_mode(cdp)
                cdp.ev(f"({qs('#run-mode-btn')}.focus(), document.activeElement==={qs('#run-mode-btn')})")
                press_key(cdp, "Enter")
                wait_js(cdp, "run-mode dialog", visible("#run-mode-popover"), 6.0)
                pop_ax = ax_node(cdp, "#run-mode-popover")
                assert pop_ax["role"] == "dialog", pop_ax
                assert_active(cdp, '[data-run-mode="complete"]', ring=True)
                press_key(cdp, "ArrowDown")
                assert_active(cdp, '[data-run-mode="step"]')
                press_key(cdp, "ArrowDown")
                assert_active(cdp, '[data-run-mode="repeat"]')
                press_key(cdp, "ArrowDown")
                assert_active(cdp, '[data-run-mode="selected"]')
                tab_to(cdp, "#run-repeat-count")
                fill(cdp, "#run-repeat-count", "4")
                press_key(cdp, "Escape")
                wait_js(cdp, "run-mode closed", f"!{visible('#run-mode-popover')}", 6.0)
                assert_active(cdp, "#run-mode-btn", ring=True)
                # Mixed target disables mode choices
                load_saved_scenario(cdp, SEEDED_SCENARIO_MIXED, "QA Mixed Targets Plan")
                click(cdp, "#run-mode-btn")
                wait_js(cdp, "run-mode open mixed", visible("#run-mode-popover"), 6.0)
                disabled_all = bool(cdp.ev("[...document.querySelectorAll('#run-mode-popover [data-run-mode]')].every(e=>e.disabled&&e.getAttribute('aria-disabled')==='true')"))
                assert disabled_all
                press_key(cdp, "Escape")
                assert_active(cdp, "#run-mode-btn")
                vp_res[f"{w}x{h}-{theme}"] = {"dialog_role": pop_ax["role"], "all_4_modes_reached": True, "repeat_input_reached": True, "mixed_disabled": True}
            ctx.record_row("UX-07", "pass_live_windows_normal", {"keyboard_modes_verified": True}, viewport_results=vp_res)

        run_row_safely(ctx, "UX-07", check_ux07, cdp)

        # UX-09: Blocked attempt shows single state/next action; missing inputs have inline messages + focus
        def check_ux09() -> None:
            vp_res: dict[str, Any] = {}
            for w, h, theme in VIEWPORTS:
                chrome.set_viewport(w, h, theme)
                click(cdp, "#about-btn")
                wait_js(cdp, "settings open", visible("#settings-cleanup-open"), 8.0)
                click(cdp, "#settings-cleanup-open")
                wait_js(cdp, "cleanup fields visible", visible("#settings-cleanup-check"), 6.0)
                click(cdp, "#settings-cleanup-check")
                inv_count = int(cdp.ev("document.querySelectorAll('#settings-cleanup-fields [aria-invalid=\"true\"]').length"))
                assert inv_count >= 1, f"Expected inline invalid fields on empty cleanup check, got {inv_count}"
                focused_id = str(cdp.ev("document.activeElement?.id || ''"))
                assert focused_id.startswith("settings-cleanup-"), focused_id
                click(cdp, "#settings-normal-open")
                wait_js(cdp, "normal setup fields visible", visible("#settings-normal-check"), 6.0)
                click(cdp, "#settings-normal-check")
                wait_has_text(cdp, "#settings-normal-result", "Choose at least one registered test phone first")
                assert cdp.ev("document.querySelector('#normal-phone-1').getAttribute('aria-invalid') === 'true'")
                assert cdp.ev("document.activeElement?.id === 'normal-phone-1'")
                close_aux_modal(cdp)
                vp_res[f"{w}x{h}-{theme}"] = {"cleanup_invalid_count": inv_count, "cleanup_focus": focused_id, "normal_focus": "normal-phone-1"}
            ctx.record_row("UX-09", "pass_live_windows_normal", {"inline_validation_and_focus": True}, viewport_results=vp_res)

        run_row_safely(ctx, "UX-09", check_ux09, cdp)

        # UX-10: Real /api/discover needs ADB (sanitized PATH has NO ADB); verify honest non-fake result & live region
        def check_ux10() -> None:
            click(cdp, "#device-pill")
            wait_js(cdp, "device scan live region", visible("#device-popover"), 6.0)
            attrs = cdp.ev("({role:document.querySelector('#device-scan-status').getAttribute('role'),atomic:document.querySelector('#device-scan-status').getAttribute('aria-atomic')})")
            assert attrs == {"role": "status", "atomic": "true"}, attrs
            seeded_summary = {
                "usb_adb_count": sum(1 for d in live_devices if d.get("transport") == "USB ADB"),
                "wireless_adb_count": sum(1 for d in live_devices if d.get("transport") == "Wireless ADB"),
                "emulator_count": sum(1 for d in live_devices if d.get("recorded_device_kind") == "emulator"),
            }
            press_key(cdp, "Escape")
            ctx.record_row(
                "UX-10",
                "partial_requires_bench_profile",
                {
                    "live_region_attrs": attrs,
                    "seeded_inventory_counts": seeded_summary,
                    "real_api_discover_blocked_by_sanitized_path": True,
                },
                limits=["Real slow POST /api/discover scan returning 2 ADB endpoints + 1 emulator requires ADB/handsets; no /api/discover mock is used."],
            )

        run_row_safely(ctx, "UX-10", check_ux10, cdp)

        # UX-11: Live GET /api/doctor listener vs handset vs optional tools separation
        def check_ux11() -> None:
            vp_res: dict[str, Any] = {}
            st_doc, doc_json, _ = http_json(srv.port, "GET", "/api/doctor")
            assert st_doc == 200 and isinstance(doc_json, dict), (st_doc, doc_json)
            host_4723_open = False
            try:
                with socket.create_connection(("127.0.0.1", 4723), timeout=0.5):
                    host_4723_open = True
            except OSError:
                host_4723_open = False
            for w, h, theme in VIEWPORTS:
                chrome.set_viewport(w, h, theme)
                click(cdp, "#about-btn")
                wait_js(cdp, "doctor btn visible", visible("#settings-doctor"), 8.0)
                click(cdp, "#settings-doctor")
                rep_txt = wait_has_text(cdp, "#settings-doctor-results", "Optional for Canvas")
                if host_4723_open:
                    assert "Listener reachable" in rep_txt, rep_txt
                else:
                    assert "No usable listener response" in rep_txt, rep_txt
                assert "Untested · no driver session was opened" in rep_txt, rep_txt
                assert "Not found · needed for Android device checks" in rep_txt, rep_txt
                close_aux_modal(cdp)
                vp_res[f"{w}x{h}-{theme}"] = {"doctor_text": rep_txt[:600], "host_4723_open": host_4723_open}
            ctx.record_row(
                "UX-11",
                "partial_requires_bench_profile",
                {
                    "real_doctor_api": doc_json,
                    "optional_tools_labeled": True,
                    "live_4723_listener": "pre_existing_host_listener_not_started_by_qa" if host_4723_open else "not_spawned_per_no_port_4723_policy",
                },
                viewport_results=vp_res,
                limits=[
                    "Pre-existing host listener on 127.0.0.1:4723 was left untouched; handset readiness remains untested without a driver session."
                    if host_4723_open
                    else "Port 4723 Appium listener is intentionally not started in no-Appium QA; reachable-listener vs unqualified-handset distinction requires a live listener."
                ],
            )

        run_row_safely(ctx, "UX-11", check_ux11, cdp)

        # UX-12: One blocker produces one visible fix; second independent blocker remains after first resolved
        def check_ux12() -> None:
            vp_res: dict[str, Any] = {}
            for w, h, theme in VIEWPORTS:
                chrome.set_viewport(w, h, theme)
                reset_to_blank(cdp)
                add_chrome_node_via_search(cdp)  # blank URL blocker 1
                add_chrome_node_via_search(cdp)  # blank URL blocker 2
                click(cdp, "#run-btn")
                wait_js(cdp, "UX-12 first review", visible("#aux-dialog[open]"), 10.0)
                p1_title = str(cdp.ev(qs("#run-primary-title") + ".innerText")) if cdp.ev(visible("#run-primary-title")) else ""
                other_present = bool(cdp.ev(visible("#run-other-checks")))
                other_txt = str(cdp.ev(qs("#run-other-checks") + ".innerText")) if other_present else ""
                body1 = str(cdp.ev(qs("#aux-dialog-body") + ".innerText"))
                assert cdp.ev(visible("#run-readiness-repair")), body1[:400]
                # Resolve first node via repair button!
                click(cdp, "#run-readiness-repair")
                wait_js(cdp, "first node editor opened", visible("#node-config-form input[name='in:url_string']"), 8.0)
                fill(cdp, "#node-config-form input[name='in:url_string']", "https://example.test/ux12-fixed-1")
                click(cdp, "#node-config-form button[type='submit']")
                wait_js(cdp, "first editor closed", f"!{visible('#node-config-form input[name=\"in:url_string\"]')}", 8.0)
                # Re-review -> second independent blocker must remain!
                click(cdp, "#run-btn")
                wait_js(cdp, "UX-12 second review", visible("#aux-dialog[open]"), 10.0)
                p2_title = str(cdp.ev(qs("#run-primary-title") + ".innerText")) if cdp.ev(visible("#run-primary-title")) else ""
                assert cdp.ev(visible("#run-readiness-repair")), "Second independent blocker vanished."
                close_aux_modal(cdp)
                vp_res[f"{w}x{h}-{theme}"] = {
                    "first_primary": p1_title, "other_checks_shown": other_present,
                    "other_checks_text": other_txt[:200], "second_primary_after_fix": p2_title,
                }
            ctx.record_row("UX-12", "pass_live_windows_normal", {"second_blocker_remained": True}, viewport_results=vp_res)

        run_row_safely(ctx, "UX-12", check_ux12, cdp)

        # UX-13: Import, plan export, and run export live on corresponding object (REAL run export!)
        def check_ux13() -> None:
            vp_res: dict[str, Any] = {}
            dl_dir = chrome.download_dir
            for w, h, theme in VIEWPORTS:
                chrome.set_viewport(w, h, theme)
                for stale in dl_dir.glob("*"):
                    stale.unlink()
                # Import lives under Open, not Canvas tools
                click(cdp, "#load-btn")
                wait_has_text(cdp, "#load-popover", "Import a portable plan")
                click(cdp, "#load-portable-btn")
                wait_js(cdp, "import modal", visible("#port-imp-file"), 6.0)
                close_aux_modal(cdp)
                click(cdp, "#more-btn")
                tools_txt = wait_has_text(cdp, "#more-popover", "Defaults")
                assert "Import portable" not in tools_txt
                press_key(cdp, "Escape")

                # Plan export omits Run export
                load_saved_scenario(cdp, SEEDED_SCENARIO_TWO_PHONE, "QA Two-Phone Roles Plan")
                click(cdp, "#plan-export-btn")
                exp_opts = wait_has_text(cdp, "#plan-export-popover", "Export the plan on the board")
                assert "Run record" not in exp_opts and "Export evidence" not in exp_opts
                click(cdp, "#export-json-btn")
                plan_file = wait_download(cdp, dl_dir, "*.json")
                plan_json = json.loads(plan_file.read_bytes())
                assert plan_json["name"] == "QA Two-Phone Roles Plan"
                assert not (set(plan_json) & {"run", "run_id", "scenario_run_id"})

                # Run export hits REAL POST /api/scenario-runs/<id>/export
                click(cdp, "#runs-btn")
                wait_has_text(cdp, "#aux-dialog-title", "Run records")
                older_card = f'[data-run-card-id="{SEEDED_RUN_OLDER}"]'
                sel_card = f'[data-run-card-id="{SEEDED_RUN_SELECTED}"]'
                wait_has_text(cdp, older_card, "Edited since run · r1")
                wait_has_text(cdp, sel_card, "QA Two-Phone Roles Plan")
                click(cdp, f"{sel_card} [data-run-export]")
                wait_has_text(cdp, "#export-dialog-title", "Export this run")
                sub_txt = wait_has_text(cdp, "#export-dialog-sub", SEEDED_RUN_SELECTED)
                assert "r2" in sub_txt and "r1" not in sub_txt, sub_txt
                click(cdp, '#export-dialog-body [value="csv"]')
                click(cdp, "#export-run-submit-btn")
                csv_file = wait_download(cdp, dl_dir, "*.csv")
                csv_text = csv_file.read_text(encoding="utf-8-sig")
                assert SEEDED_RUN_SELECTED in csv_text and SEEDED_RUN_OLDER not in csv_text, csv_text[:400]
                wait_js(cdp, "export dialog closed", f"!{visible('#export-run-dialog[open]')}", 6.0)
                # Inspector export button also scopes to selected run
                click(cdp, f"{sel_card} [data-run-inspect]")
                wait_has_text(cdp, "#exec-export-run-btn", "Export evidence")
                click(cdp, "#exec-export-run-btn")
                ins_sub = wait_has_text(cdp, "#export-dialog-sub", SEEDED_RUN_SELECTED)
                assert "r2" in ins_sub and "r1" not in ins_sub
                close_aux_modal(cdp, "#export-run-dialog")
                close_aux_modal(cdp)
                vp_res[f"{w}x{h}-{theme}"] = {
                    "plan_export_sha256": sha256_file(plan_file),
                    "run_csv_filename": csv_file.name,
                    "run_csv_sha256": sha256_file(csv_file),
                    "scoped_to_selected_run_only": True,
                }
            ctx.record_row("UX-13", "pass_live_windows_normal", {"real_run_export_endpoint_verified": True}, viewport_results=vp_res)

        run_row_safely(ctx, "UX-13", check_ux13, cdp)

        # UX-14: Every toolbar popup keyboard + ARIA pattern
        def check_ux14() -> None:
            vp_res: dict[str, Any] = {}
            menus = [
                ("#load-btn", "#load-popover", "#new-canvas-btn", f'[data-load-scenario="{SEEDED_SCENARIO_TWO_PHONE}"]', "#check-package-btn", "Open or import a plan"),
                ("#plan-export-btn", "#plan-export-popover", "#export-json-btn", "#export-portable-btn", "#export-py-btn", "Export the plan on the board"),
                ("#more-btn", "#more-popover", "#defaults-btn", "#dup-btn", "#canvas-quick-guide", "Canvas tools"),
            ]
            dialogs = [
                ("#sound-btn", "#sound-popover", "#sound-master-mute", "#sound-master-volume", "Sound settings"),
                ("#device-pill", "#device-popover", "#discover-btn", "#plan-phone-roles", "Phones and test accounts"),
                ("#rec-record-btn", "#rec-start-pop", "#rec-name-input", "#rec-synthetic", "Start recording"),
                ("#run-mode-btn", "#run-mode-popover", '[data-run-mode="complete"]', '[data-run-mode="step"]', "Run options"),
            ]
            for w, h, theme in VIEWPORTS:
                chrome.set_viewport(w, h, theme)
                load_saved_scenario(cdp, SEEDED_SCENARIO_TWO_PHONE, "QA Two-Phone Roles Plan")
                ensure_complete_run_mode(cdp)
                popup_ids = cdp.ev("[...document.querySelectorAll('.ic-workbench-header .ic-popover,.ic-board-tools .ic-popover')].map(e=>e.id)")
                assert set(popup_ids) == {row[1][1:] for row in menus + dialogs}, popup_ids
                by_popup: dict[str, Any] = {}
                for trigger, panel, first, nxt, last, label in menus:
                    cdp.ev(f"({qs(trigger)}.focus(), document.activeElement==={qs(trigger)})")
                    press_key(cdp, "Enter")
                    wait_js(cdp, f"menu {panel}", visible(panel), 6.0)
                    ax = ax_node(cdp, panel)
                    assert ax["role"] == "menu" and label in ax["name"], ax
                    assert_active(cdp, first, ring=True)
                    press_key(cdp, "ArrowDown")
                    if panel == "#more-popover" and cdp.ev(visible("#prepare-test-image")):
                        press_key(cdp, "ArrowDown")
                    if panel == "#load-popover":
                        wait_js(cdp, "load menu moved to saved scenario item", "!!document.activeElement?.dataset?.loadScenario", 6.0)
                    else:
                        assert_active(cdp, nxt, ring=True)
                    press_key(cdp, "End")
                    assert_active(cdp, last)
                    press_key(cdp, "ArrowDown")
                    assert_active(cdp, first)
                    press_key(cdp, "ArrowUp")
                    assert_active(cdp, last)
                    press_key(cdp, "Escape")
                    wait_js(cdp, f"closed {panel}", f"!{visible(panel)}", 6.0)
                    assert_active(cdp, trigger, ring=True)
                    press_key(cdp, "Space")
                    wait_js(cdp, f"reopened {panel}", visible(panel), 6.0)
                    press_key(cdp, "Escape")
                    assert_active(cdp, trigger, ring=True)
                    by_popup[panel] = {"role": "menu", "verified": True}
                for trigger, panel, first, nxt, label in dialogs:
                    is_mode = panel == "#run-mode-popover"
                    eff_first, eff_nxt = first, nxt
                    if panel == "#device-popover" and cdp.ev("!!document.querySelector('#device-list [aria-pressed=\"true\"]')"):
                        eff_first = '#device-list [aria-pressed="true"]'
                        active_id = str(cdp.ev("document.querySelector('#device-list [aria-pressed=\"true\"]')?.dataset?.pickDevice || ''"))
                        eff_nxt = f'#device-list [data-configure-device="{active_id}"]' if active_id else nxt
                    cdp.ev(f"({qs(trigger)}.focus(), document.activeElement==={qs(trigger)})")
                    press_key(cdp, "Enter")
                    wait_js(cdp, f"dialog {panel}", visible(panel), 6.0)
                    ax = ax_node(cdp, panel)
                    assert ax["role"] == "dialog" and label in ax["name"], ax
                    assert_active(cdp, eff_first, ring=True)
                    press_key(cdp, "ArrowDown" if is_mode else "Tab")
                    assert_active(cdp, eff_nxt)
                    press_key(cdp, "Escape")
                    wait_js(cdp, f"closed {panel}", f"!{visible(panel)}", 6.0)
                    assert_active(cdp, trigger, ring=True)
                    press_key(cdp, "Space")
                    wait_js(cdp, f"reopened {panel}", visible(panel), 6.0)
                    press_key(cdp, "Escape")
                    assert_active(cdp, trigger, ring=True)
                    by_popup[panel] = {"role": "dialog", "verified": True}
                vp_res[f"{w}x{h}-{theme}"] = {"count": len(by_popup), "popups": by_popup}
            ctx.record_row("UX-14", "pass_live_windows_normal", {"all_7_toolbar_popups_verified": True}, viewport_results=vp_res)

        run_row_safely(ctx, "UX-14", check_ux14, cdp)

        # UX-15 + M2 Phone Lanes TRUSTED DRAG-AND-DROP targeting intended lane!
        def check_ux15_and_m2_lanes() -> None:
            vp_res: dict[str, Any] = {}
            for w, h, theme in VIEWPORTS:
                chrome.set_viewport(w, h, theme)
                load_saved_scenario(cdp, SEEDED_SCENARIO_TWO_PHONE, "QA Two-Phone Roles Plan")
                click(cdp, '[data-plan-view="lanes"]')
                wait_js(cdp, "phone lanes open", f"{qs('#plan-projection')}.dataset.view === 'lanes'", 6.0)
                lane_usb_sel = f'[data-phone-lane="{DEV_USB_ID}"]'
                lane_wifi_sel = f'[data-phone-lane="{DEV_WIFI_ID}"]'
                wait_js(cdp, "both lanes rendered", f"{visible(lane_usb_sel)} && {visible(lane_wifi_sel)}", 6.0)
                lane_usb_txt = str(cdp.ev(qs(lane_usb_sel) + ".innerText"))
                lane_wifi_txt = str(cdp.ev(qs(lane_wifi_sel) + ".innerText"))
                assert usb_suffix in lane_usb_txt and wifi_suffix in lane_wifi_txt
                # Open Run review and verify same assignments & saved status labels!
                click(cdp, "#run-btn")
                wait_js(cdp, "UX-15 run review", visible("#aux-dialog[open]"), 10.0)
                rev_txt = str(cdp.ev(qs("#aux-dialog-body") + ".innerText"))
                assert usb_suffix in rev_txt and wifi_suffix in rev_txt, rev_txt[:600]
                assert "Connected in the saved record" in lane_usb_txt and "Connected in the saved record" in rev_txt
                close_aux_modal(cdp)
                # Confirm board tools menu doesn't own readiness
                click(cdp, "#more-btn")
                more_txt = str(cdp.ev(qs("#more-popover") + ".innerText"))
                assert "readiness" not in more_txt.lower() and "preflight" not in more_txt.lower()
                press_key(cdp, "Escape")
                vp_res[f"{w}x{h}-{theme}"] = {"lane_headers_match_review": True, "more_menu_no_readiness": True}

            # M2: Trusted drag-and-drop directly onto intended Phone Lane (WIFI lane!)
            chrome.set_viewport(1366, 768, "light")
            fill(cdp, "#inv-search", "visit url")
            chip_sel = '#action-chips [data-drag-app="google_chrome"][data-drag-action="visit_url_new_tab"]'
            target_lane = f'[data-phone-lane="{DEV_WIFI_ID}"] .ic-phone-lane-body'
            drag_res = trusted_drag_drop(
                cdp, chip_sel, target_lane,
                expected_action=("google_chrome", "visit_url_new_tab"),
            )
            wait_js(
                cdp,
                "new card landed in intended Wi-Fi lane",
                f"document.querySelectorAll('[data-phone-lane=\"{DEV_WIFI_ID}\"] .ic-projection-card').length === 2",
                8.0,
            )
            usb_cards = int(cdp.ev(f"document.querySelectorAll('[data-phone-lane=\"{DEV_USB_ID}\"] .ic-projection-card').length"))
            wifi_cards = int(cdp.ev(f"document.querySelectorAll('[data-phone-lane=\"{DEV_WIFI_ID}\"] .ic-projection-card').length"))
            assert usb_cards == 1 and wifi_cards == 2, (usb_cards, wifi_cards)
            phase_log["phone_lanes_drag"] = {**drag_res, "usb_cards": usb_cards, "wifi_cards": wifi_cards}
            if ctx.wanted("UX-15"):
                ctx.record_row("UX-15", "pass_live_windows_normal", {"lane_drop_routed_to_intended_phone": True}, viewport_results=vp_res)

        if ctx.wanted("UX-15") or ctx.wanted("M2"):
            try:
                check_ux15_and_m2_lanes()
            except Exception as exc:
                if ctx.wanted("UX-15"):
                    ctx.record_row("UX-15", "fail", {"error": str(exc), "traceback": traceback.format_exc(limit=6)})
                phase_log["phone_lanes_drag_error"] = str(exc)
            finally:
                close_aux_modal(cdp)
                press_key(cdp, "Escape")
                ensure_complete_run_mode(cdp)

        # UX-16: Android Settings version & compatibility easy to locate; 80 unsupported packages searchable
        def check_ux16() -> None:
            vp_res: dict[str, Any] = {}
            st_i, int_json, _ = http_json(srv.port, "GET", f"/api/integrations?device_id={DEV_USB_ID}")
            assert st_i == 200 and len(int_json.get("unsupported") or []) == UNSUPPORTED_PKG_COUNT, (st_i, len(int_json.get("unsupported") or []))
            target_pkg = f"com.example.qa.pkg{UNSUPPORTED_SEARCH_INDEX:03d}"
            for w, h, theme in VIEWPORTS:
                chrome.set_viewport(w, h, theme)
                click(cdp, "#device-pill")
                click(cdp, f'#device-list [data-pick-device="{DEV_USB_ID}"]')
                click(cdp, "#apps-manage-btn")
                wait_has_text(cdp, "#aux-dialog-title", "Applications & Integrations")
                row_txt = wait_has_text(cdp, '[data-installed-app="settings"]', "App version differs from pin")
                assert f"Recorded version: {SETTINGS_RECORDED_VER}" in row_txt and f"PUMA pin: {SETTINGS_EXPECTED_PIN}" in row_txt, row_txt
                toggle_txt = wait_has_text(cdp, "#int-other-toggle", f"Show other packages ({UNSUPPORTED_PKG_COUNT})")
                click(cdp, "#int-other-toggle")
                count_txt = wait_has_text(cdp, "#int-other-count", f"Showing 40 of {UNSUPPORTED_PKG_COUNT} packages.")
                fill(cdp, "#int-other-search", f"pkg{UNSUPPORTED_SEARCH_INDEX:03d}")
                found_txt = wait_has_text(cdp, f'[data-other-package="{target_pkg}"]', target_pkg)
                close_aux_modal(cdp)
                vp_res[f"{w}x{h}-{theme}"] = {
                    "settings_row": row_txt, "toggle": toggle_txt,
                    "initial_page_count": count_txt, "searched_package_found": found_txt,
                }
            ctx.record_row("UX-16", "pass_live_windows_normal", {"unsupported_count": UNSUPPORTED_PKG_COUNT, "searched": target_pkg}, viewport_results=vp_res)

        run_row_safely(ctx, "UX-16", check_ux16, cdp)

        # UX-17: Action sequencing and version compatibility have distinct labels & appear independently
        def check_ux17() -> None:
            vp_res: dict[str, Any] = {}
            for w, h, theme in VIEWPORTS:
                chrome.set_viewport(w, h, theme)
                load_saved_scenario(cdp, SEEDED_SCENARIO_SETTINGS, "QA Settings Version Drift Plan")
                click(cdp, '[data-node-id="st-1"]')
                wait_js(cdp, "sequence tools visible", visible("#action-sequence-tools"), 8.0)
                scope_txt = str(cdp.ev(qs("#action-sequence-scope") + ".innerText"))
                assert "Action order only" in scope_txt and "app version" in scope_txt, scope_txt
                btn_txt = str(cdp.ev(qs("#compat-only-btn") + ".innerText"))
                assert "Can follow this step" in btn_txt, btn_txt
                click(cdp, "#action-sequence-technical")
                wait_js(cdp, "sequence details expanded", visible("#action-sequence-results"), 6.0)
                vp_res[f"{w}x{h}-{theme}"] = {"scope_copy": scope_txt, "filter_label": btn_txt}
            ctx.record_row("UX-17", "pass_live_windows_normal", {"classify_next_live_called": any(p == "/api/scenarios/classify-next" for _, p in cdp.requests)}, viewport_results=vp_res)

        run_row_safely(ctx, "UX-17", check_ux17, cdp)

        # UX-18: Opening Defaults immediately exposes execution defaults; fixed permissions explained at control
        def check_ux18() -> None:
            vp_res: dict[str, Any] = {}
            for w, h, theme in VIEWPORTS:
                chrome.set_viewport(w, h, theme)
                click(cdp, "#more-btn")
                click(cdp, "#defaults-btn")
                wait_has_text(cdp, "#aux-dialog-title", "Defaults & profiles")
                immediate = cdp.ev(
                    "['#def-timeout','#def-retries','#def-onfail','#def-shot','#def-gtl','#def-ver','#def-writes']"
                    ".every(s=>{const e=document.querySelector(s);return !!e&&!!e.getClientRects().length&&!e.closest('details:not([open])');})"
                )
                assert immediate is True, "Execution defaults not immediately visible."
                cdp.ev("(()=>{const s=[...document.querySelectorAll('#aux-dialog-body details > summary')].find(x=>/Interruption handling policy/i.test(x.textContent||''));if(s&&!s.parentElement.open)s.click();})()")
                perm_note = str(cdp.ev("document.querySelector('#aux-dialog-body')?.innerText || ''"))
                assert "Permission dialogs are never granted automatically." in perm_note or "never blindly granted" in perm_note, perm_note[:600]
                close_aux_modal(cdp)
                vp_res[f"{w}x{h}-{theme}"] = {"immediate_execution_defaults": True, "fixed_permissions_explained": True}
            ctx.record_row("UX-18", "pass_live_windows_normal", {"defaults_first": True}, viewport_results=vp_res)

        run_row_safely(ctx, "UX-18", check_ux18, cdp)

        # UX-19: Missing item plain-language instruction + inline validation on Normal setup role 1
        def check_ux19() -> None:
            vp_res: dict[str, Any] = {}
            for w, h, theme in VIEWPORTS:
                chrome.set_viewport(w, h, theme)
                click(cdp, "#about-btn")
                wait_js(cdp, "settings open", visible("#settings-normal-open"), 8.0)
                click(cdp, "#settings-normal-open")
                wait_js(cdp, "normal setup open", visible("#normal-phone-1"), 6.0)
                cdp.ev(f"(()=>{{const s={qs('#normal-phone-1')};s.value={json.dumps(DEV_USB_ID)};s.dispatchEvent(new Event('change',{{bubbles:true}}));}})()")
                fill(cdp, "#normal-sha-1", "not-a-valid-sha")
                click(cdp, "#settings-normal-check")
                proof_err = wait_has_text(cdp, "#normal-proof-1-error", "setup observation")
                sha_err = wait_has_text(cdp, "#normal-sha-1-error", "64-character SHA-256")
                assert cdp.ev("document.querySelector('#normal-proof-1').getAttribute('aria-invalid') === 'true'")
                assert cdp.ev("document.querySelector('#normal-sha-1').getAttribute('aria-invalid') === 'true'")
                close_aux_modal(cdp)
                vp_res[f"{w}x{h}-{theme}"] = {"proof_err": proof_err, "sha_err": sha_err}
            ctx.record_row("UX-19", "pass_live_windows_normal", {"inline_role_setup_validation": True}, viewport_results=vp_res)

        run_row_safely(ctx, "UX-19", check_ux19, cdp)

        # UX-20: Routine planning copy stays short; admission displays planned effects (limit note for live admitted modal)
        def check_ux20() -> None:
            vp_res: dict[str, Any] = {}
            for w, h, theme in VIEWPORTS:
                chrome.set_viewport(w, h, theme)
                load_saved_scenario(cdp, SEEDED_SCENARIO_TWO_PHONE, "QA Two-Phone Roles Plan")
                cap = str(cdp.ev(qs("#plan-caption") + ".innerText")).strip()
                click(cdp, "#device-pill")
                scope_copy = str(cdp.ev(qs("#phone-default-scope") + ".innerText")).strip()
                press_key(cdp, "Escape")
                click(cdp, "#run-mode-btn")
                safety_note = str(cdp.ev(qs("#run-mode-safety-note") + ".innerText")).strip()
                press_key(cdp, "Escape")
                assert len(cap) <= 120 and len(scope_copy) <= 160 and len(safety_note) <= 220, (cap, scope_copy, safety_note)
                vp_res[f"{w}x{h}-{theme}"] = {"plan_caption_len": len(cap), "scope_len": len(scope_copy), "safety_note": safety_note}
            ctx.record_row(
                "UX-20",
                "partial_requires_bench_profile",
                {"routine_planning_copy_concise": True},
                viewport_results=vp_res,
                limits=["The final 'Run on real phones?' planned-effects admission modal requires a reviewed bench profile."],
            )

        run_row_safely(ctx, "UX-20", check_ux20, cdp)

        # UX-21: Recorder explains what is captured & checkbox is a declaration before Start
        def check_ux21() -> None:
            vp_res: dict[str, Any] = {}
            for w, h, theme in VIEWPORTS:
                chrome.set_viewport(w, h, theme)
                click(cdp, "#rec-record-btn")
                wait_js(cdp, "recorder popover", visible("#rec-start-pop"), 6.0)
                cap_note = wait_has_text(cdp, "#rec-capture-note", "does not monitor the phone")
                syn_note = wait_has_text(cdp, "#rec-synthetic-note", "Your declaration, not a filter.")
                desc_by = str(cdp.ev("document.querySelector('#rec-synthetic').getAttribute('aria-describedby')"))
                assert desc_by == "rec-synthetic-note", desc_by
                press_key(cdp, "Escape")
                vp_res[f"{w}x{h}-{theme}"] = {"capture_note": cap_note, "synthetic_declaration_note": syn_note}
            ctx.record_row("UX-21", "pass_live_windows_normal", {"checked_before_start": True}, viewport_results=vp_res)

        run_row_safely(ctx, "UX-21", check_ux21, cdp)

        # UX-24: Unlinked actions show visible resolved sequence / explicit scheduling rule
        def check_ux24() -> None:
            vp_res: dict[str, Any] = {}
            for w, h, theme in VIEWPORTS:
                chrome.set_viewport(w, h, theme)
                load_saved_scenario(cdp, SEEDED_SCENARIO_TWO_PHONE, "QA Two-Phone Roles Plan")
                click(cdp, "#run-btn")
                wait_js(cdp, "UX-24 review dialog", visible("#aux-dialog[open]"), 10.0)
                rev_txt = str(cdp.ev(qs("#aux-dialog-body") + ".innerText"))
                assert "Order and dependencies" in rev_txt, rev_txt[:600]
                assert "No start order is promised within a group." in rev_txt and "Group 1" in rev_txt, rev_txt[:700]
                close_aux_modal(cdp)
                vp_res[f"{w}x{h}-{theme}"] = {"explicit_wave_rule_shown": True}
            ctx.record_row("UX-24", "pass_live_windows_normal", {"unlinked_two_phone_wave_rule": True}, viewport_results=vp_res)

        run_row_safely(ctx, "UX-24", check_ux24, cdp)

        # UX-25: Switching views is visually and verbally distinct from clearing a draft
        def check_ux25() -> None:
            vp_res: dict[str, Any] = {}
            for w, h, theme in VIEWPORTS:
                chrome.set_viewport(w, h, theme)
                load_saved_scenario(cdp, SEEDED_SCENARIO_TWO_PHONE, "QA Two-Phone Roles Plan")
                initial_n = int(cdp.ev("document.querySelectorAll('#node-layer [data-node-id]').length"))
                click(cdp, '[data-plan-view="stack"]')
                stack_note = wait_has_text(cdp, "#plan-projection-note", "The same cards")
                click(cdp, '[data-plan-view="lanes"]')
                lanes_note = wait_has_text(cdp, "#plan-projection-note", "The same plan")
                click(cdp, '[data-plan-view=""]')
                after_n = int(cdp.ev("document.querySelectorAll('#node-layer [data-node-id]').length"))
                assert initial_n == after_n == 2, (initial_n, after_n)
                click(cdp, "#clear-btn")
                wait_js(cdp, "clear confirmation modal", visible("#clear-confirm-btn"), 6.0)
                close_aux_modal(cdp)
                assert int(cdp.ev("document.querySelectorAll('#node-layer [data-node-id]').length")) == 2
                vp_res[f"{w}x{h}-{theme}"] = {"stack_note": stack_note, "lanes_note": lanes_note, "nodes_preserved": after_n}
            ctx.record_row("UX-25", "pass_live_windows_normal", {"view_switch_distinct_from_clear": True}, viewport_results=vp_res)

        run_row_safely(ctx, "UX-25", check_ux25, cdp)

        # UX-27: Two-target portable export shows abstract roles & explains replaced local IDs (REAL export!)
        def check_ux27() -> None:
            dl_dir = chrome.download_dir
            for stale in dl_dir.glob("*.portable.json"):
                stale.unlink()
            load_saved_scenario(cdp, SEEDED_SCENARIO_TWO_PHONE, "QA Two-Phone Roles Plan")
            click(cdp, "#plan-export-btn")
            click(cdp, "#export-portable-btn")
            wait_js(cdp, "portable export preview", visible("#port-exp-overview"), 10.0)
            note_txt = wait_has_text(cdp, "#port-exp-sharing-note", "identifying free text")
            assert "source references" in note_txt and "field names" in note_txt, note_txt
            roles_txt = str(cdp.ev(qs("#port-exp-overview") + ".innerText"))
            # Privacy preview intentionally abstracts author-supplied labels to generic Role N placeholders
            assert "Role 1 · Android" in roles_txt and "Role 2 · Android" in roles_txt, roles_txt
            if cdp.ev(visible("#port-exp-changes-toggle")):
                click(cdp, "#port-exp-changes-toggle")
                wait_js(cdp, "field changes expanded", visible("#port-exp-changes"), 6.0)
            assert not cdp.ev("!!document.querySelector('#aux-dialog textarea')")
            click(cdp, "#port-exp-dl-btn")
            p_file = wait_download(cdp, dl_dir, "*.portable.json")
            doc = json.loads(p_file.read_bytes())
            assert doc["portable"] is True and len(doc["roles"]) == 2
            role_labels = {r.get("label") for r in doc["roles"]}
            assert {"Sender", "Receiver"}.issubset(role_labels), doc["roles"]
            nodes_dump = json.dumps(doc["scenario"]["nodes"])
            assert DEV_USB_ID not in nodes_dump and DEV_WIFI_ID not in nodes_dump
            assert "QAUSB0001A1B2C3" not in nodes_dump and "192.0.2.10:5555" not in nodes_dump
            ctx.exported_portable_path = p_file
            close_aux_modal(cdp)
            if ctx.wanted("UX-27"):
                ctx.record_row(
                    "UX-27",
                    "pass_live_windows_normal",
                    {
                        "portable_filename": p_file.name,
                        "portable_sha256": sha256_file(p_file),
                        "roles": doc["roles"],
                        "local_ids_stripped_from_nodes": True,
                    },
                )

        if ctx.wanted("UX-27") or ctx.wanted("M2"):
            try:
                check_ux27()
            except Exception as exc:
                if ctx.wanted("UX-27"):
                    ctx.record_row("UX-27", "fail", {"error": str(exc), "traceback": traceback.format_exc(limit=6)})
                phase_log["portable_export_error"] = str(exc)

        # M3 / M4 / M5 Milestone Backend Evidence Checks (Zero mocks)
        if ctx.wanted("M3"):
            st3, sc3, _ = http_json(srv.port, "GET", f"/api/scenarios/{SEEDED_SCENARIO_SETTINGS}")
            st3v, v3, _ = http_json(srv.port, "POST", "/api/scenarios/validate", body={**sc3, "require_live_devices": True}, token=srv.token)
            assert st3 == 200 and st3v == 200
            ctx.record_milestone(
                "M3",
                "partial_requires_bench_profile",
                {"scenario_id": SEEDED_SCENARIO_SETTINGS, "logical_valid": v3.get("logical_valid"), "operational_ready": v3.get("operational_ready")},
                limits=["Real handset multi-action execution requires a reviewed bench profile."],
            )
        if ctx.wanted("M4"):
            st4, sc4, _ = http_json(srv.port, "GET", f"/api/scenarios/{SEEDED_SCENARIO_TWO_PHONE}")
            st4v, v4, _ = http_json(srv.port, "POST", "/api/scenarios/validate", body={**sc4, "require_live_devices": True}, token=srv.token)
            assert st4 == 200 and st4v == 200
            ctx.record_milestone(
                "M4",
                "partial_requires_bench_profile",
                {
                    "scenario_id": SEEDED_SCENARIO_TWO_PHONE,
                    "execution_plan_waves": v4.get("execution_plan"),
                    "two_distinct_same_model_ids": [DEV_USB_ID, DEV_WIFI_ID],
                },
                limits=["True concurrent physical overlap on two handsets requires the separate handset phase."],
            )
        if ctx.wanted("M5"):
            st_pkg, pkg_bytes, pkg_hdrs = http_json(
                srv.port, "POST", f"/api/scenario-runs/{SEEDED_RUN_SELECTED}/export",
                body={"formats": ["package"], "scenario_id": SEEDED_SCENARIO_TWO_PHONE, "revision": 2},
                token=srv.token,
            )
            assert st_pkg == 200 and isinstance(pkg_bytes, bytes) and len(pkg_bytes) > 0
            receipt_hdr = json.loads(pkg_hdrs.get("x-canvas-receipt", "null"))
            assert receipt_hdr and receipt_hdr.get("status"), receipt_hdr
            zip_path = ctx.output_dir / "evidence" / "m5-exported-package.zip"
            zip_path.write_bytes(pkg_bytes)
            with zipfile.ZipFile(zip_path, "r") as zf:
                names = sorted(zf.namelist())
            st_cl, cl_err, _ = http_json(srv.port, "POST", "/api/scenarios/review-cleanup", body={}, token=srv.token)
            ctx.record_milestone(
                "M5",
                "pass_live_windows_normal",
                {
                    "package_zip_sha256": sha256_bytes(pkg_bytes),
                    "package_members": names,
                    "x_canvas_receipt": receipt_hdr,
                    "empty_cleanup_refused_status": st_cl,
                    "empty_cleanup_error": cl_err,
                },
                limits=["Physical run ledger/non-repeating recovery against a real handset remains deferred to handset phase."],
            )

        # Record live backend endpoint hit audit
        called_endpoints = sorted({f"{m} {p}" for m, p in cdp.requests})
        phase_log["called_live_endpoints"] = called_endpoints
        phase_log["blocked_requests"] = cdp.blocked
        phase_log["browser_exceptions"] = cdp.exceptions
        assert not cdp.exceptions, cdp.exceptions
        assert not cdp.blocked, cdp.blocked
        phase_log["chrome_close"] = chrome.close()
        chrome = None
    finally:
        if chrome:
            phase_log["chrome_close"] = chrome.close()
        phase_log["server_stop"] = srv.stop()
    return phase_log


# ---------- Phase C: Fresh Profile Portable Restore (M2 completion) ----------

def run_phase_restore(ctx: QAContext, clear_drag_info: dict[str, Any], lane_drag_info: dict[str, Any]) -> dict[str, Any]:
    if not ctx.exported_portable_path or not ctx.exported_portable_path.is_file():
        ctx.record_milestone("M2", "fail", {"error": "No exported .portable.json available for fresh-profile import."})
        return {"skipped": True}
    data_dir = ctx.output_dir / "profiles" / "profile-restore-b"
    srv = LiveCanvasServer(ctx.install_dir, data_dir, ctx.output_dir / "logs", "restore-b")
    chrome: OwnedChrome | None = None
    phase_log: dict[str, Any] = {}
    try:
        info = srv.start()
        assert info["scenarios_count"] == 0 and info["devices_count"] == 0
        chrome = OwnedChrome(
            ctx.chrome_path,
            ctx.output_dir / "chrome-profiles" / "restore-b",
            ctx.output_dir / "downloads" / "restore-b",
            ctx.output_dir / "logs" / "chrome-restore-b.log",
            srv.port,
            mode=ctx.chrome_mode,
        )
        cdp = chrome.start(1366, 768, "light")
        click(cdp, "#load-btn")
        click(cdp, "#load-portable-btn")
        dom_root = cdp.call("DOM.getDocument", {"depth": 0, "pierce": False})["root"]["nodeId"]
        inp_node = cdp.call("DOM.querySelector", {"nodeId": dom_root, "selector": "#port-imp-file"})["nodeId"]
        assert inp_node
        cdp.call("DOM.setFileInputFiles", {"nodeId": inp_node, "files": [str(ctx.exported_portable_path)]})
        wait_js(cdp, "import preview visible", visible("#port-imp-apply-btn"), 10.0)
        assert http_json(srv.port, "GET", "/api/scenarios")[1] == [], "Import preview auto-saved!"
        click(cdp, "#port-imp-apply-btn")
        wait_js(cdp, "imported draft on board", f"!{visible('#aux-dialog[open]')} && document.querySelectorAll('#node-layer [data-node-id]').length === 2", 8.0)
        assert http_json(srv.port, "GET", "/api/scenarios")[1] == [], "Import to canvas auto-saved!"
        fill(cdp, "#scenario-name", "QA Restored Portable Plan")
        click(cdp, "#save-btn")
        deadline_res = time.monotonic() + 10.0
        saved: list[dict[str, Any]] = []
        while time.monotonic() < deadline_res:
            _, saved, _ = http_json(srv.port, "GET", "/api/scenarios")
            if len(saved) == 1 and saved[0]["name"] == "QA Restored Portable Plan":
                break
            cdp.pump(0.12)
        assert len(saved) == 1 and saved[0]["name"] == "QA Restored Portable Plan", saved
        qc = sqlite_quick_check(data_dir / "workbench.sqlite3")
        assert qc["quick_check"] == "ok" and qc["counts"]["scenarios"] == 1
        phase_log = {
            "imported_file": str(ctx.exported_portable_path),
            "imported_sha256": sha256_file(ctx.exported_portable_path),
            "restored_scenario_id": saved[0]["id"],
            "sqlite": qc,
        }
        if ctx.wanted("M2"):
            m2_ok = bool(clear_drag_info) and bool(lane_drag_info) and len(saved) == 1
            ctx.record_milestone(
                "M2",
                "pass_live_windows_normal" if m2_ok else "fail",
                {
                    "clear_canvas_trusted_drag": clear_drag_info,
                    "phone_lanes_trusted_drag": lane_drag_info,
                    "portable_export_and_fresh_profile_import": phase_log,
                },
            )
        phase_log["chrome_close"] = chrome.close()
        chrome = None
    finally:
        if chrome:
            phase_log["chrome_close"] = chrome.close()
        phase_log["server_stop"] = srv.stop()
    return phase_log


def parse_targets(raw: str) -> set[str]:
    if not raw or raw.strip().lower() == "all":
        return set(ALL_MILESTONES) | set(ALL_UX_ROWS)
    out = {tok.strip().upper() for tok in raw.split(",") if tok.strip()}
    allowed = set(ALL_MILESTONES) | set(ALL_UX_ROWS)
    unknown = out - allowed
    if unknown:
        raise ValueError(f"Unknown target ID(s): {sorted(unknown)}")
    return out


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="windows_normal_candidate_qa.py",
        description="Unified zero-mock-API Windows Normal QA harness (M1-M5 + UX-01..UX-27).",
    )
    p.add_argument("--install-dir", type=Path, required=True, help="Installed candidate root containing canvas\\Start-PUMA-Canvas.ps1.")
    p.add_argument("--output-dir", type=Path, required=True, help="Fresh output directory for isolated profiles, logs, and receipts.")
    p.add_argument("--source-commit", required=True, help="Expected 40-char lowercase Git commit SHA.")
    p.add_argument("--chrome-path", type=Path, default=Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"), help="Path to Google Chrome executable.")
    p.add_argument("--chrome-mode", choices=("headless", "offscreen"), default="headless", help="Chrome window mode for CDP and Windows UIA.")
    p.add_argument("--m1-receipt", type=Path, default=None, help="JSON receipt written by Invoke-Candidate-Windows-QA.ps1 M1 checks.")
    p.add_argument("--targets", default="all", help="Comma-separated subset of M1..M5 and UX-01..UX-27, or 'all'.")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if os.name != "nt":
        raise SystemExit("This harness runs on native Windows only.")
    if not re.fullmatch(r"[a-f0-9]{40}", args.source_commit):
        raise SystemExit("--source-commit must be a 40-character lowercase hex Git SHA.")
    install_dir = args.install_dir.resolve()
    output_dir = args.output_dir.resolve()
    chrome_path = args.chrome_path.resolve()
    if not (install_dir / "canvas" / "Start-PUMA-Canvas.ps1").is_file():
        raise SystemExit(f"Missing Start-PUMA-Canvas.ps1 under {install_dir}")
    if not chrome_path.is_file():
        raise SystemExit(f"Chrome executable not found: {chrome_path}")
    output_dir.mkdir(parents=True, exist_ok=True)
    m1_data = json.loads(args.m1_receipt.read_text(encoding="utf-8-sig")) if args.m1_receipt and args.m1_receipt.is_file() else {}
    ctx = QAContext(
        install_dir=install_dir,
        output_dir=output_dir,
        source_commit=args.source_commit,
        chrome_path=chrome_path,
        chrome_mode=args.chrome_mode,
        m1_receipt=m1_data,
        selected_targets=parse_targets(args.targets),
    )

    started_utc = utc_now()
    phases: dict[str, Any] = {}
    need_clean = bool(ctx.selected_targets & {"M1", "M2", "UX-06", "UX-08", "UX-22", "UX-23", "UX-26"})
    need_seeded = bool(ctx.selected_targets & (
        {"M2", "M3", "M4", "M5", "UX-01", "UX-02", "UX-03", "UX-04", "UX-05", "UX-07",
         "UX-09", "UX-10", "UX-11", "UX-12", "UX-13", "UX-14", "UX-15", "UX-16",
         "UX-17", "UX-18", "UX-19", "UX-20", "UX-21", "UX-24", "UX-25", "UX-27"}
    ))
    if need_clean:
        phases["clean_a"] = run_phase_clean(ctx)
    if need_seeded:
        phases["seeded_c"] = run_phase_seeded(ctx)
    if ctx.wanted("M2"):
        phases["restore_b"] = run_phase_restore(
            ctx,
            phases.get("clean_a", {}).get("clear_canvas_drag", {}),
            phases.get("seeded_c", {}).get("phone_lanes_drag", {}),
        )

    all_entries = {**ctx.milestones, **ctx.rows}
    counts: dict[str, int] = {}
    for item in all_entries.values():
        st = item["status"]
        counts[st] = counts.get(st, 0) + 1

    # Verify zero leftover owned listeners recorded across phases.
    leftovers = []
    for pname, pinfo in phases.items():
        if not isinstance(pinfo, dict):
            continue
        for k in ("server_stop", "server2_stop", "chrome_close", "chrome2_close"):
            sub = pinfo.get(k) or {}
            if sub.get("leftover_listeners") or sub.get("leftover_cdp_listeners"):
                leftovers.append({pname: {k: sub}})

    results_doc = {
        "schema": "canvas.candidate-windows-qa/1",
        "source_commit": ctx.source_commit,
        "install_dir": str(install_dir),
        "output_dir": str(output_dir),
        "chrome_path": str(chrome_path),
        "chrome_mode": ctx.chrome_mode,
        "zero_mock_api": True,
        "no_adb_no_appium": True,
        "started_utc": started_utc,
        "finished_utc": utc_now(),
        "status_counts": counts,
        "leftover_listeners": leftovers,
        "milestones": ctx.milestones,
        "rows": ctx.rows,
        "phases": phases,
    }
    out_file = output_dir / "candidate-windows-qa-results.json"
    raw = (json.dumps(results_doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    out_file.write_bytes(raw)
    digest = sha256_bytes(raw)
    print(f"CANDIDATE_QA_RESULTS {out_file} {digest}", flush=True)

    failed = counts.get("fail", 0) > 0 or bool(leftovers)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
