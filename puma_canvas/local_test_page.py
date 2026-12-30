"""Loopback-first deterministic HTTP test page server for PUMA Canvas smoke checks.

Uses pure Python 3.12 standard-library imports at module load time.

Design invariants:
- Never assumes RFC 2606 domains such as ``example.test`` resolve.
- Never assumes host ``localhost`` / ``127.0.0.1`` is reachable from a physical
  USB or Wi-Fi handset; reachability assessments always report
  ``reachable_from_device_assumed = False``.
- Binds to ``127.0.0.1:0`` by default; non-loopback lab interfaces require an
  explicit ``--bind`` argument and emit a clear operator warning to stop the
  server immediately after the run.
- Records HTTP hit receipts with ``remote_addr_class`` (``loopback`` or
  ``non_loopback``) rather than raw LAN IP addresses so receipt output remains
  safe for shareable evidence bundles.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import http.server
import ipaddress
import json
import re
import secrets
import sys
import threading
import urllib.parse
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "canvas.local-test-page/1"
DEFAULT_BIND_HOST = "127.0.0.1"
DEFAULT_PORT = 0

_MARKER_RE = re.compile(r"^[A-Za-z0-9._-]{4,80}$")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]+")
_PRIVATE_IPV4_RE = re.compile(
    r"(?<!\d)(?:192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})(?!\d)"
)
_INLINE_SECRET_RE = re.compile(
    r"""(?i)(^|[\s,;"'&?(\[/_-])([A-Za-z0-9_.-]*(?:token|password|passwd|passphrase|secret|api[_-]?key|cookie|credential|authorization|private[_-]?key|session[_-]?id))\s*([:=])\s*(?:"[^"]*"|'[^']*'|[^\s,;"'&)\]]+)"""
)
_RESERVED_SUFFIXES = (".test", ".invalid", ".localhost")
_RESERVED_HOSTS = frozenset({"example.test", "localhost.localdomain"})


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def generate_run_marker(prefix: str = "PUMA") -> str:
    """Generate a unique deterministic-format run marker such as ``PUMA-A1B2C3D4E5F6``."""
    safe_prefix = re.sub(r"[^A-Za-z0-9._-]+", "-", str(prefix or "PUMA")).strip("-.") or "PUMA"
    candidate = f"{safe_prefix}-{secrets.token_hex(6).upper()}"
    return validate_run_marker(candidate)


def validate_run_marker(marker: str) -> str:
    """Validate that a run marker is a safe ASCII token free of path/HTML/control characters."""
    cleaned = str(marker or "").strip()
    if not _MARKER_RE.fullmatch(cleaned):
        raise ValueError(
            "run_marker must be 4-80 characters containing only ASCII letters, digits, '.', '_', or '-'."
        )
    return cleaned


def _scrub_receipt_text(value: str, *, max_len: int = 256) -> str:
    text = _CTRL_RE.sub(" ", str(value or "")).strip()
    text = _INLINE_SECRET_RE.sub(r"\1\2\3[REDACTED]", text)
    text = _PRIVATE_IPV4_RE.sub("<LAN_IP>", text)
    return text[:max_len]


def _parse_ip(raw_host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    cleaned = str(raw_host or "").strip().strip("[]")
    if "%" in cleaned:
        cleaned = cleaned.split("%", 1)[0]
    if not cleaned:
        return None
    try:
        ip = ipaddress.ip_address(cleaned)
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def classify_remote_addr(remote_addr: str) -> str:
    """Classify a client address strictly as ``loopback`` or ``non_loopback`` without exposing raw IPs."""
    ip = _parse_ip(remote_addr)
    if ip is not None and ip.is_loopback:
        return "loopback"
    return "non_loopback"


def _is_loopback_host(host: str) -> bool:
    low = str(host or "").strip().lower().strip("[]")
    if low == "localhost" or low.endswith(".localhost"):
        return True
    ip = _parse_ip(low)
    return bool(ip is not None and ip.is_loopback)


def _is_non_routable_reserved(host: str) -> bool:
    low = str(host or "").strip().lower().rstrip(".")
    if low in _RESERVED_HOSTS:
        return True
    return any(low.endswith(suffix) for suffix in _RESERVED_SUFFIXES if suffix != ".localhost")


def _safe_url_summary(url: str) -> str:
    parsed = urllib.parse.urlsplit(str(url or "").strip())
    if not parsed.scheme or not parsed.hostname:
        return "invalid-url"
    host = parsed.hostname
    if ":" in host:
        host_disp = f"[{host}]"
    else:
        host_disp = host
    port = f":{parsed.port}" if parsed.port else ""
    path = _scrub_receipt_text(parsed.path or "/", max_len=160)
    return f"{parsed.scheme}://{host_disp}{port}{path}"


def assess_url_reachability(
    url: str,
    *,
    target_is_physical_device: bool = False,
    target_is_simulator: bool = False,
) -> dict[str, Any]:
    """Assess URL reachability honestly without assuming DNS, internet, or phone-to-host loopback."""
    cleaned = str(url or "").strip()
    parsed = urllib.parse.urlsplit(cleaned)
    hostname = (parsed.hostname or "").strip().lower()
    scheme = (parsed.scheme or "").strip().lower()
    try:
        port = parsed.port
    except ValueError:
        port = None

    if target_is_physical_device:
        target_context = "physical_device"
    elif target_is_simulator:
        target_context = "simulator"
    else:
        target_context = "unspecified"

    warnings: list[str] = []
    if scheme not in {"http", "https"} or not hostname:
        return {
            "url": "invalid-url",
            "scheme": scheme,
            "hostname": hostname,
            "port": port,
            "address_class": "invalid",
            "target_context": target_context,
            "reachable_from_host": False,
            "reachable_from_device_assumed": False,
            "internet_required": False,
            "warnings": ["Target URL must be a valid http:// or https:// URL with a hostname."],
        }

    ip = _parse_ip(hostname)
    if _is_non_routable_reserved(hostname):
        address_class = "reserved_non_routable"
        reachable_from_host: bool | None = False
        internet_required = False
        warnings.append(
            f"Hostname '{hostname}' is an RFC 2606/6761 reserved domain and must not be assumed to resolve on the host or handset."
        )
    elif _is_loopback_host(hostname):
        address_class = "loopback"
        reachable_from_host = None
        internet_required = False
        if target_is_physical_device:
            warnings.append(
                "Host loopback ('localhost' / '127.0.0.1' / '::1') is NOT reachable from a physical USB or Wi-Fi iPhone; "
                "from the phone it points to the phone itself. Bind to an operator-supplied reachable lab interface IP and stop the server after the run."
            )
        elif target_is_simulator:
            warnings.append(
                "Simulator loopback may reach the host Mac on macOS, but device reachability is not assumed until confirmed by an HTTP hit receipt."
            )
        else:
            warnings.append(
                "Loopback URLs ('localhost' / '127.0.0.1' / '::1') are only valid on the same host (or possibly a local Simulator); "
                "they are NOT reachable from physical handsets without a reachable lab address."
            )
    elif ip is not None and (ip.is_private or ip.is_link_local or ip.is_unspecified):
        address_class = "private_lan"
        reachable_from_host = None
        internet_required = False
        if ip.is_unspecified:
            warnings.append(
                f"Address '{hostname}' is an unspecified wildcard bind address; use a concrete operator-supplied lab interface IP as the handset URL and stop the server after the run."
            )
        else:
            warnings.append(
                "Private lab network reachability depends on Wi-Fi, subnet isolation, and host firewall rules; "
                "do not assume the handset can reach this address until an HTTP hit receipt confirms it. Stop the test server after the run."
            )
    else:
        address_class = "public_or_dns"
        reachable_from_host = None
        internet_required = True
        warnings.append(
            "Internet connectivity is optional for local smoke tests; public DNS/TLS reachability from the target device is not assumed without verification."
        )

    safe_hostname = "<LAN_IP>" if address_class == "private_lan" and ip is not None and not ip.is_unspecified else hostname
    safe_url = _safe_url_summary(cleaned)
    if address_class == "private_lan" and ip is not None and not ip.is_unspecified:
        port_part = f":{port}" if port else ""
        safe_url = f"{scheme}://<LAN_IP>{port_part}{_scrub_receipt_text(parsed.path or '/', max_len=160)}"

    return {
        "url": safe_url,
        "scheme": scheme,
        "hostname": safe_hostname,
        "port": port,
        "address_class": address_class,
        "target_context": target_context,
        "reachable_from_host": reachable_from_host,
        "reachable_from_device_assumed": False,
        "internet_required": internet_required,
        "warnings": warnings,
    }


def _render_html_page(*, run_marker: str, request_path: str, marker_matched: bool) -> bytes:
    esc_marker = html.escape(run_marker, quote=True)
    esc_path = html.escape(request_path, quote=True)
    badge = "MARKER MATCHED" if marker_matched else "MARKER LANDING PAGE"
    body = f"""<!doctype html>
<html lang="en-GB">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="puma-run-marker" content="{esc_marker}">
  <meta name="puma-marker-matched" content="{'true' if marker_matched else 'false'}">
  <title>PUMA Canvas Test Page — {esc_marker}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 24px; color: #0f172a; background: #f8fafc; }}
    .card {{ max-width: 640px; margin: 0 auto; background: #fff; border: 1px solid #cbd5e1; border-radius: 8px; padding: 20px; }}
    code {{ background: #e2e8f0; padding: 2px 6px; border-radius: 4px; font-size: 1rem; }}
    .badge {{ display: inline-block; font-size: 0.75rem; font-weight: 700; padding: 3px 8px; border-radius: 4px; background: #dbeafe; color: #1e3a8a; }}
  </style>
</head>
<body>
  <main class="card">
    <span class="badge">{badge}</span>
    <h1>PUMA Canvas Deterministic Test Page</h1>
    <p>Run marker: <code id="run-marker">{esc_marker}</code></p>
    <p>Requested path: <code>{esc_path}</code></p>
    <p>Direct marker link: <a href="/marker/{esc_marker}">/marker/{esc_marker}</a></p>
    <p>This benign local page verifies HTTP reachability only. It is not a substitute for independent artefact verification.</p>
  </main>
</body>
</html>
"""
    return body.encode("utf-8")


class _TestPageHTTPServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_class: type[http.server.BaseHTTPRequestHandler],
        *,
        owner: LocalTestPageServer,
    ) -> None:
        self.owner = owner
        super().__init__(server_address, handler_class)


class _TestPageHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Suppress default stderr logging (which prints raw client IP addresses).
        return

    def _handle(self, *, send_body: bool) -> None:
        owner: LocalTestPageServer = self.server.owner  # type: ignore[attr-defined]
        parsed = urllib.parse.urlsplit(self.path or "/")
        raw_path = parsed.path or "/"
        query = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)

        status_code = 200
        marker_matched = False
        content_type = "text/html; charset=utf-8"
        body = b""

        if raw_path == "/health":
            content_type = "application/json; charset=utf-8"
            payload = {
                "ok": True,
                "status": "ready",
                "schema": SCHEMA_VERSION,
                "marker_path": f"/marker/{owner.run_marker}",
            }
            body = (json.dumps(payload, sort_keys=True) + "\n").encode("utf-8")
        elif raw_path.startswith("/marker/"):
            supplied = urllib.parse.unquote(raw_path[len("/marker/") :])
            if supplied == owner.run_marker:
                marker_matched = True
                body = _render_html_page(
                    run_marker=owner.run_marker,
                    request_path=f"/marker/{owner.run_marker}",
                    marker_matched=True,
                )
            else:
                status_code = 404
                body = _render_html_page(
                    run_marker=owner.run_marker,
                    request_path="/marker/<mismatch>",
                    marker_matched=False,
                )
        elif raw_path == "/":
            supplied_q = query.get("marker", [""])[0]
            marker_matched = bool(supplied_q == owner.run_marker)
            body = _render_html_page(
                run_marker=owner.run_marker,
                request_path="/",
                marker_matched=marker_matched,
            )
        else:
            status_code = 404
            content_type = "text/plain; charset=utf-8"
            body = b"Not Found\n"

        safe_path = f"/marker/{owner.run_marker}" if marker_matched and raw_path.startswith("/marker/") else (
            "/marker/<mismatch>" if raw_path.startswith("/marker/") else _scrub_receipt_text(raw_path, max_len=160)
        )
        remote_ip = self.client_address[0] if self.client_address else ""
        owner._record_hit(
            path=safe_path,
            marker_matched=marker_matched,
            method=self.command,
            user_agent=str(self.headers.get("User-Agent") or ""),
            remote_addr=remote_ip,
            status_code=status_code,
        )

        self.send_response(status_code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if marker_matched:
            self.send_header("X-PUMA-Run-Marker", owner.run_marker)
        self.send_header("Connection", "close")
        self.end_headers()
        if send_body:
            self.wfile.write(body)

    def do_GET(self) -> None:
        self._handle(send_body=True)

    def do_HEAD(self) -> None:
        self._handle(send_body=False)


class LocalTestPageServer:
    """Managed threaded HTTP server recording sanitised marker hit receipts."""

    def __init__(
        self,
        run_marker: str | None = None,
        *,
        bind_host: str = DEFAULT_BIND_HOST,
        port: int = DEFAULT_PORT,
        receipts_path: str | Path | None = None,
    ) -> None:
        self.run_marker = validate_run_marker(run_marker) if run_marker is not None else generate_run_marker()
        self.bind_host = str(bind_host or DEFAULT_BIND_HOST).strip() or DEFAULT_BIND_HOST
        self.requested_port = int(port)
        self.receipts_path = Path(receipts_path).resolve() if receipts_path is not None else None

        ip = _parse_ip(self.bind_host)
        self.bound_non_loopback = not _is_loopback_host(self.bind_host)
        self.warnings: list[str] = []
        if self.bound_non_loopback:
            if ip is not None and ip.is_unspecified:
                self.warnings.append(
                    f"Binding to wildcard interface '{self.bind_host}' exposes the test server on all interfaces; "
                    "prefer a specific operator-supplied lab interface IP and stop the server immediately after the run."
                )
            else:
                self.warnings.append(
                    "Non-loopback bind enabled: supply an operator-controlled reachable lab address to the device and stop this server immediately after the run."
                )

        self._lock = threading.Lock()
        self._receipts: list[dict[str, Any]] = []
        self._hit_seq = 0
        self._server: _TestPageHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._bound_port: int | None = None

    @property
    def host(self) -> str:
        return self.bind_host

    @property
    def port(self) -> int:
        if self._bound_port is None:
            raise RuntimeError("LocalTestPageServer has not been started.")
        return self._bound_port

    @property
    def base_url(self) -> str:
        display_host = f"[{self.bind_host}]" if ":" in self.bind_host and not self.bind_host.startswith("[") else self.bind_host
        return f"http://{display_host}:{self.port}"

    def url_for_marker(self) -> str:
        return f"{self.base_url}/marker/{self.run_marker}"

    def safe_display_url(self) -> str:
        if self.bound_non_loopback:
            return f"http://<LAB_INTERFACE>:{self.port}/marker/{self.run_marker}"
        return self.url_for_marker()

    def start(self) -> LocalTestPageServer:
        if self._server is not None:
            return self
        if self.receipts_path is not None:
            self.receipts_path.parent.mkdir(parents=True, exist_ok=True)
        server = _TestPageHTTPServer((self.bind_host, self.requested_port), _TestPageHandler, owner=self)
        self._server = server
        self._bound_port = int(server.server_address[1])
        thread = threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": 0.1},
            name=f"puma-test-page-{self._bound_port}",
            daemon=True,
        )
        self._thread = thread
        thread.start()
        return self

    def stop(self) -> None:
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

    def __enter__(self) -> LocalTestPageServer:
        return self.start()

    def __exit__(self, *_exc_info: Any) -> None:
        self.stop()

    def _record_hit(
        self,
        *,
        path: str,
        marker_matched: bool,
        method: str,
        user_agent: str,
        remote_addr: str,
        status_code: int,
    ) -> dict[str, Any]:
        with self._lock:
            self._hit_seq += 1
            receipt: dict[str, Any] = {
                "hit_id": f"hit-{self._hit_seq:04d}-{uuid.uuid4().hex[:8]}",
                "received_at_utc": _utc_now(),
                "path": path,
                "marker_matched": bool(marker_matched),
                "method": _scrub_receipt_text(method, max_len=16).upper(),
                "user_agent": _scrub_receipt_text(user_agent, max_len=256),
                "remote_addr_class": classify_remote_addr(remote_addr),
                "status_code": int(status_code),
            }
            self._receipts.append(receipt)
            if self.receipts_path is not None:
                line = json.dumps(receipt, sort_keys=True, ensure_ascii=False) + "\n"
                with self.receipts_path.open("a", encoding="utf-8") as fh:
                    fh.write(line)
            return dict(receipt)

    def get_receipts(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._receipts]

    def matched_receipts(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._receipts if item.get("marker_matched") is True]

    def receipts_sha256(self) -> str | None:
        if self.receipts_path is None or not self.receipts_path.is_file():
            return None
        return hashlib.sha256(self.receipts_path.read_bytes()).hexdigest()

    def summary(self) -> dict[str, Any]:
        receipts = self.get_receipts()
        matched = [r for r in receipts if r.get("marker_matched") is True]
        return {
            "schema": SCHEMA_VERSION,
            "run_marker": self.run_marker,
            "bind_class": "non_loopback" if self.bound_non_loopback else "loopback",
            "port": self._bound_port,
            "marker_path": f"/marker/{self.run_marker}",
            "display_url": self.safe_display_url() if self._bound_port is not None else "",
            "total_hits": len(receipts),
            "matched_hits": len(matched),
            "receipts": receipts,
            "warnings": list(self.warnings),
            "receipts_sha256": self.receipts_sha256(),
        }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m puma_canvas.local_test_page",
        description="Serve a benign deterministic marker page and record sanitised HTTP hit receipts.",
    )
    parser.add_argument(
        "--marker",
        default=None,
        help="Unique run marker (4-80 ASCII token chars). Auto-generated if omitted.",
    )
    parser.add_argument(
        "--bind",
        default=DEFAULT_BIND_HOST,
        help="Interface to bind (default: 127.0.0.1). Non-loopback binds emit an operator warning.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help="TCP port to bind (default: 0 for an ephemeral port).",
    )
    parser.add_argument(
        "--receipts",
        type=Path,
        default=None,
        help="Optional JSONL path to append sanitised HTTP hit receipts.",
    )
    parser.add_argument(
        "--duration-s",
        type=float,
        default=0.0,
        help="Optional run duration in seconds (0 runs until Ctrl+C).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.duration_s < 0:
        parser.error("--duration-s must be >= 0.")
    server = LocalTestPageServer(
        run_marker=args.marker,
        bind_host=args.bind,
        port=args.port,
        receipts_path=args.receipts,
    )
    server.start()
    try:
        for warn in server.warnings:
            print(f"WARNING: {warn}", file=sys.stderr, flush=True)
        startup = {
            "schema": SCHEMA_VERSION,
            "status": "listening",
            "run_marker": server.run_marker,
            "bind_class": "non_loopback" if server.bound_non_loopback else "loopback",
            "port": server.port,
            "marker_path": f"/marker/{server.run_marker}",
            "display_url": server.safe_display_url(),
            "warnings": list(server.warnings),
            "receipts_path": server.receipts_path.name if server.receipts_path else None,
        }
        print(json.dumps(startup, ensure_ascii=False), flush=True)
        stop_event = threading.Event()
        if args.duration_s > 0:
            stop_event.wait(timeout=args.duration_s)
        else:
            try:
                while not stop_event.is_set():
                    stop_event.wait(timeout=1.0)
            except KeyboardInterrupt:
                pass
    finally:
        server.stop()
    print(json.dumps(server.summary(), ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
