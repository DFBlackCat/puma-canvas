"""Local-only nonce witness HTTP harness for controlled browser experiments.

Binds strictly to ``127.0.0.1`` (ephemeral port ``0`` or an explicit local
port such as ``18992``; never ``0.0.0.0`` or external interfaces) and serves
deterministic forensic witness routes under ``/s/<nonce>/`` whilst recording
structured JSONL request receipts.

EXPLICIT NON-PERSISTENCE DISCLAIMER:
    HTTP witness logs establish **server receipt only**. They do NOT establish
    on-device browser SQLite History, Cookies, Downloads, or Cache persistence,
    which requires separate device acquisition and forensic inspection.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import threading
import time
from typing import Any
from urllib.parse import parse_qs, urlsplit


ALLOWED_BIND_HOST = "127.0.0.1"
_NONCE_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_CHROME_REDUCED_UA_RE = re.compile(r"Android\s+10;\s*K\b", re.IGNORECASE)
_CHROME_VERSION_RE = re.compile(r"Chrome/(\d+(?:\.\d+)*)")

SERVER_RECEIPT_ONLY_DISCLAIMER = (
    "HTTP witness logs establish local server receipt only. They do NOT establish "
    "on-device browser SQLite History, Cookies, Downloads, or Cache persistence, "
    "which requires separate device acquisition and forensic inspection."
)

ROUTE_NAMES = ("ok", "redir", "missing", "download", "control")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _validate_host(host: str) -> str:
    cleaned = str(host or "").strip()
    if cleaned != ALLOWED_BIND_HOST:
        raise ValueError(
            f"ControlledBrowserHarness may only bind to {ALLOWED_BIND_HOST!r}; refused {cleaned!r}."
        )
    return cleaned


def _validate_nonce(nonce: str | None) -> str:
    if nonce is None:
        return secrets.token_hex(8)
    cleaned = str(nonce).strip()
    if not _NONCE_RE.fullmatch(cleaned):
        raise ValueError("Witness nonce must match ^[A-Za-z0-9_-]{8,64}$.")
    return cleaned


def build_download_payload(nonce: str) -> bytes:
    """Build deterministic download witness payload bytes for ``nonce``."""
    text = (
        f"PUMA Controlled Browser Download Witness\n"
        f"nonce={nonce}\n"
        f"marker=PUMA_WITNESS_DOWNLOAD:{nonce}\n"
    )
    return text.encode("utf-8")


class _LocalWitnessServer(ThreadingHTTPServer):
    daemon_threads = True
    # Avoid Windows SO_REUSEADDR multi-bind ambiguity on explicit local ports.
    allow_reuse_address = False


def summarise_witness_log(
    log_path: str | Path,
    *,
    expected_routes: list[str] | tuple[str, ...] | None = None,
    negative_control_routes: list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Summarise a JSONL witness log with hit counts, UA notes, and control checks.

    The returned summary explicitly states that HTTP witness logs establish
    server receipt only and do not prove on-device browser persistence.
    """
    path = Path(log_path)
    expected = [str(r) for r in (expected_routes or [])]
    neg_controls = [str(r) for r in (negative_control_routes or [])]
    expected_set = set(expected)
    neg_set = set(neg_controls)

    route_counts: dict[str, int] = {}
    status_counts: dict[str, int] = {}
    routes_with_cookie_echo: set[str] = set()
    user_agents: list[str] = []
    seen_ua: set[str] = set()
    nonces_seen: set[str] = set()
    download_hashes: list[dict[str, Any]] = []
    negative_control_violations: list[dict[str, Any]] = []
    cookie_present_count = 0
    witness_cookie_echoed_count = 0
    redir_cookie_echoed_count = 0
    total_requests = 0
    malformed_lines = 0

    if path.is_file():
        for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                malformed_lines += 1
                continue
            if not isinstance(entry, dict):
                malformed_lines += 1
                continue
            total_requests += 1
            route = str(entry.get("route") or "")
            status = str(entry.get("status_code") or "")
            ua = str(entry.get("user_agent") or "")
            nonce = str(entry.get("nonce") or "")
            if nonce:
                nonces_seen.add(nonce)
            route_counts[route] = route_counts.get(route, 0) + 1
            if status:
                status_counts[status] = status_counts.get(status, 0) + 1
            if ua and ua not in seen_ua:
                seen_ua.add(ua)
                user_agents.append(ua)
            if entry.get("cookie_present"):
                cookie_present_count += 1
                if route:
                    routes_with_cookie_echo.add(route)
            if entry.get("witness_cookie_echoed"):
                witness_cookie_echoed_count += 1
            if entry.get("redir_cookie_echoed"):
                redir_cookie_echoed_count += 1
            if route.endswith("/download"):
                download_hashes.append(
                    {
                        "route": route,
                        "status_code": entry.get("status_code"),
                        "bytes_sent": entry.get("bytes_sent"),
                        "payload_sha256": entry.get("payload_sha256", ""),
                    }
                )
            if route in neg_set:
                negative_control_violations.append(
                    {
                        "route": route,
                        "timestamp_utc": entry.get("timestamp_utc", ""),
                        "method": entry.get("method", ""),
                        "status_code": entry.get("status_code"),
                        "user_agent": ua,
                    }
                )

    user_agent_notes: list[str] = []
    for ua in user_agents:
        if _CHROME_REDUCED_UA_RE.search(ua):
            ver_match = _CHROME_VERSION_RE.search(ua)
            chrome_label = f"Chrome {ver_match.group(1)}" if ver_match else "Chromium"
            user_agent_notes.append(
                f"Detected User-Agent reduction token 'Android 10; K' ({chrome_label}); "
                "reported OS version and device model are masked and must not be treated "
                "as observed device truth."
            )

    missing_expected = [r for r in expected if route_counts.get(r, 0) == 0]
    unexpected_routes = sorted(
        r for r in route_counts if expected_set and r not in expected_set and r not in neg_set
    )

    return {
        "log_path": str(path),
        "total_requests": total_requests,
        "malformed_lines": malformed_lines,
        "nonces_seen": sorted(nonces_seen),
        "route_counts": route_counts,
        "status_counts": status_counts,
        "expected_routes": expected,
        "missing_expected_routes": missing_expected,
        "unexpected_routes": unexpected_routes,
        "negative_control_routes": neg_controls,
        "negative_control_violations": negative_control_violations,
        "observed_user_agents": user_agents,
        "user_agent_notes": user_agent_notes,
        "cookie_echo_evidence": {
            "cookie_present_count": cookie_present_count,
            "witness_cookie_echoed_count": witness_cookie_echoed_count,
            "redir_cookie_echoed_count": redir_cookie_echoed_count,
            "routes_with_cookie_echo": sorted(routes_with_cookie_echo),
        },
        "download_hashes": download_hashes,
        "evidence_scope": "server_receipt_only",
        "establishes_device_persistence": False,
        "persistence_disclaimer": SERVER_RECEIPT_ONLY_DISCLAIMER,
    }


summarize_witness_log = summarise_witness_log


class ControlledBrowserHarness:
    """Thread-safe local-only nonce witness server for controlled browser runs."""

    def __init__(
        self,
        log_path: str | Path,
        *,
        host: str = ALLOWED_BIND_HOST,
        port: int = 0,
        nonce: str | None = None,
    ) -> None:
        self._host = _validate_host(host)
        if isinstance(port, bool) or not isinstance(port, int) or not (0 <= port <= 65535):
            raise ValueError("port must be an integer between 0 and 65535.")
        self._requested_port = port
        self._nonce = _validate_nonce(nonce)
        self._log_path = Path(log_path)
        self._log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log_lock = threading.Lock()
        self._server: _LocalWitnessServer | None = None
        self._thread: threading.Thread | None = None
        self._bound_port = 0

        self._prefix = f"/s/{self._nonce}"
        self._routes = {name: f"{self._prefix}/{name}" for name in ROUTE_NAMES}
        self._download_payload = build_download_payload(self._nonce)
        self._download_sha256 = _sha256_bytes(self._download_payload)

    @property
    def host(self) -> str:
        return self._host

    @property
    def port(self) -> int:
        return self._bound_port

    @property
    def nonce(self) -> str:
        return self._nonce

    @property
    def log_path(self) -> Path:
        return self._log_path

    @property
    def route_prefix(self) -> str:
        return self._prefix

    @property
    def routes(self) -> dict[str, str]:
        return dict(self._routes)

    @property
    def base_url(self) -> str:
        if not self._bound_port:
            raise RuntimeError("ControlledBrowserHarness has not been started.")
        return f"http://{self._host}:{self._bound_port}"

    @property
    def expected_download_payload(self) -> bytes:
        return self._download_payload

    @property
    def expected_download_sha256(self) -> str:
        return self._download_sha256

    def url_for(self, route_name: str) -> str:
        """Return the full local URL for a named witness route."""
        if route_name not in self._routes:
            raise KeyError(f"Unknown witness route name: {route_name!r}.")
        return f"{self.base_url}{self._routes[route_name]}"

    def _append_log(self, entry: dict[str, Any]) -> None:
        line = json.dumps(entry, ensure_ascii=False) + "\n"
        with self._log_lock:
            with self._log_path.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(line)
                fh.flush()

    def _parse_cookies(self, cookie_header: str) -> tuple[bool, bool, bool, list[str]]:
        if not cookie_header.strip():
            return False, False, False, []
        jar = SimpleCookie()
        try:
            jar.load(cookie_header)
        except Exception:
            names = []
            witness_echo = f"puma_witness={self._nonce}" in cookie_header
            redir_echo = f"puma_redir={self._nonce}" in cookie_header
            return True, witness_echo, redir_echo, names
        names = sorted(jar.keys())
        witness_echo = jar.get("puma_witness") is not None and jar["puma_witness"].value == self._nonce
        redir_echo = jar.get("puma_redir") is not None and jar["puma_redir"].value == self._nonce
        return True, witness_echo, redir_echo, names

    def _make_handler(self) -> type[BaseHTTPRequestHandler]:
        harness = self

        class _WitnessHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, _fmt: str, *_args: Any) -> None:
                # Silence stderr request spam; structured receipts go to JSONL log.
                return

            def do_GET(self) -> None:
                self._dispatch(send_body=True)

            def do_HEAD(self) -> None:
                self._dispatch(send_body=False)

            def _dispatch(self, *, send_body: bool) -> None:
                t0 = time.perf_counter()
                parsed = urlsplit(self.path)
                route = parsed.path
                query_params = parse_qs(parsed.query)
                ua = str(self.headers.get("User-Agent") or "")
                cookie_header = str(self.headers.get("Cookie") or "")
                cookie_present, witness_echo, redir_echo, cookie_names = harness._parse_cookies(cookie_header)
                remote_addr = str(self.client_address[0] if self.client_address else "")
                headers: list[tuple[str, str]] = []
                redirect_location = ""
                status_code = 404
                body = b""
                content_type = "text/html; charset=utf-8"

                if route == harness._routes["ok"]:
                    status_code = 200
                    origin_flag = "redir" if query_params.get("from") == ["redir"] else "direct"
                    html = (
                        "<!doctype html><html lang=\"en-GB\"><head><meta charset=\"utf-8\">"
                        f"<title>PUMA Witness OK {harness._nonce}</title></head>"
                        f"<body><h1>PUMA_WITNESS_OK:{harness._nonce}</h1>"
                        f"<p data-origin=\"{origin_flag}\">Controlled browser witness receipt only.</p>"
                        "</body></html>"
                    )
                    body = html.encode("utf-8")
                    headers.append(("Set-Cookie", f"puma_witness={harness._nonce}; Path=/; SameSite=Lax"))
                    headers.append(("Cache-Control", "no-store"))
                elif route == harness._routes["redir"]:
                    status_code = 302
                    redirect_location = f"{harness._routes['ok']}?from=redir"
                    html = (
                        "<!doctype html><html lang=\"en-GB\"><head><meta charset=\"utf-8\">"
                        f"<title>PUMA Witness Redirect {harness._nonce}</title></head>"
                        f"<body>PUMA_WITNESS_REDIR:{harness._nonce}</body></html>"
                    )
                    body = html.encode("utf-8")
                    headers.append(("Location", redirect_location))
                    headers.append(("Set-Cookie", f"puma_redir={harness._nonce}; Path=/"))
                    headers.append(("Cache-Control", "no-store"))
                elif route == harness._routes["missing"]:
                    status_code = 404
                    html = (
                        "<!doctype html><html lang=\"en-GB\"><head><meta charset=\"utf-8\">"
                        f"<title>PUMA Witness Missing {harness._nonce}</title></head>"
                        f"<body><h1>PUMA_WITNESS_MISSING:{harness._nonce}</h1>"
                        "<p>Expected 404 negative status witness.</p></body></html>"
                    )
                    body = html.encode("utf-8")
                    headers.append(("Cache-Control", "no-store"))
                elif route == harness._routes["download"]:
                    status_code = 200
                    content_type = "application/octet-stream"
                    body = harness._download_payload
                    headers.append(
                        ("Content-Disposition", f'attachment; filename="witness-{harness._nonce}.txt"')
                    )
                    headers.append(("X-Content-Type-Options", "nosniff"))
                    headers.append(("X-Witness-SHA256", harness._download_sha256))
                    headers.append(("Cache-Control", "no-store"))
                elif route == harness._routes["control"]:
                    status_code = 200
                    html = (
                        "<!doctype html><html lang=\"en-GB\"><head><meta charset=\"utf-8\">"
                        f"<title>PUMA Witness Control {harness._nonce}</title></head>"
                        f"<body><h1>PUMA_WITNESS_CONTROL:{harness._nonce}</h1>"
                        "<p>Negative-control route; unexpected hit recorded.</p></body></html>"
                    )
                    body = html.encode("utf-8")
                    headers.append(("Cache-Control", "no-store"))
                else:
                    status_code = 404
                    html = (
                        "<!doctype html><html lang=\"en-GB\"><head><meta charset=\"utf-8\">"
                        "<title>Not Found</title></head>"
                        "<body>PUMA_WITNESS_UNKNOWN_ROUTE</body></html>"
                    )
                    body = html.encode("utf-8")

                payload_to_send = body if send_body else b""
                payload_sha = _sha256_bytes(payload_to_send)

                self.send_response(status_code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                for hk, hv in headers:
                    self.send_header(hk, hv)
                self.send_header("Connection", "close")
                self.end_headers()
                if send_body and payload_to_send:
                    self.wfile.write(payload_to_send)
                    self.wfile.flush()

                elapsed_ms = max(0.0, (time.perf_counter() - t0) * 1000.0)
                logged_nonce = harness._nonce if route.startswith(harness._prefix + "/") else ""
                harness._append_log(
                    {
                        "timestamp_utc": _utc_now_iso(),
                        "nonce": logged_nonce,
                        "route": route,
                        "query": parsed.query,
                        "method": self.command,
                        "status_code": status_code,
                        "user_agent": ua,
                        "cookie_present": cookie_present,
                        "witness_cookie_echoed": witness_echo,
                        "redir_cookie_echoed": redir_echo,
                        "cookie_names": cookie_names,
                        "remote_addr": remote_addr,
                        "bytes_sent": len(payload_to_send),
                        "payload_sha256": payload_sha,
                        "elapsed_ms": elapsed_ms,
                        "redirect_location": redirect_location,
                        "from_redir": query_params.get("from") == ["redir"],
                    }
                )

        return _WitnessHandler

    def start(self) -> ControlledBrowserHarness:
        """Bind ``127.0.0.1`` and start serving witness routes in a daemon thread."""
        if self._server is not None:
            return self
        server = _LocalWitnessServer((self._host, self._requested_port), self._make_handler())
        bound_host, bound_port = server.server_address[:2]
        if bound_host != ALLOWED_BIND_HOST:
            server.server_close()
            raise RuntimeError(f"Refused non-loopback bind address {bound_host!r}.")
        self._server = server
        self._bound_port = int(bound_port)
        thread = threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": 0.05},
            name=f"puma-witness-{self._nonce[:8]}",
            daemon=True,
        )
        self._thread = thread
        thread.start()
        return self

    def stop(self) -> None:
        """Shutdown the witness server and release its socket cleanly."""
        server = self._server
        thread = self._thread
        self._server = None
        self._thread = None
        if server is not None:
            try:
                server.shutdown()
            except Exception:
                pass
            try:
                server.server_close()
            except Exception:
                pass
        if thread is not None:
            thread.join(timeout=5.0)
        self._bound_port = 0

    def summarise(
        self,
        *,
        expected_routes: list[str] | tuple[str, ...] | None = None,
        negative_control_routes: list[str] | tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        """Summarise this harness instance's JSONL log with default route expectations."""
        eff_expected = (
            [self._routes["ok"], self._routes["redir"], self._routes["missing"], self._routes["download"]]
            if expected_routes is None
            else list(expected_routes)
        )
        eff_negative = (
            [self._routes["control"]]
            if negative_control_routes is None
            else list(negative_control_routes)
        )
        return summarise_witness_log(
            self._log_path,
            expected_routes=eff_expected,
            negative_control_routes=eff_negative,
        )

    summarize = summarise

    def __enter__(self) -> ControlledBrowserHarness:
        return self.start()

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        self.stop()
