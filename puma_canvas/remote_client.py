"""Controller-side HTTP client and local/remote synthetic node executors (experimental).

Contract: ``canvas.remote-node/2`` (backward-compatible with ``canvas.remote-node/1``)

Keeps ``workbench.sqlite3`` exclusively on the controller. Remote nodes never open
or write the controller database; they receive allowlisted job envelopes and return
structured observations and SHA-256-verified artifact bytes.
"""
from __future__ import annotations

import hashlib
import hmac
import http.client
import ipaddress
import json
import os
import re
import ssl
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from puma_canvas.engine.executor import _RunnerCompletion
from puma_canvas.remote_node import (
    ALLOWLISTED_ACTIONS,
    CONTRACT_VERSION,
    SAFE_FILENAME_RE,
    SHA256_HEX_RE,
    SUPPORTED_CONTRACTS,
)

_DISALLOWED_OUTCOMES = frozenset({"", "unknown", "disconnected", "timed_out", "transport_lost"})
_MAX_JSON_RESPONSE_BYTES = 2 * 1024 * 1024
_MAX_ARTIFACT_RESPONSE_BYTES = 16 * 1024 * 1024
_MAX_ERROR_RESPONSE_BYTES = 65_536
_PLAINTEXT_HTTP_MIGRATION_MSG = (
    "Plaintext HTTP is permitted only for loopback (127.0.0.1, ::1, localhost). "
    "Migration: switch to https:// with SHA-256 certificate pinning "
    "(tls_fingerprint_sha256 or tls_ca_file), or forward the remote node port "
    "over an SSH local tunnel to 127.0.0.1."
)
_LINK_LOCAL_V4 = ipaddress.ip_network("169.254.0.0/16")
_LINK_LOCAL_V6 = ipaddress.ip_network("fe80::/10")
_THIS_NETWORK_V4 = ipaddress.ip_network("0.0.0.0/8")
_NUMERIC_OR_HEX_HOST_RE = re.compile(r"^(?:0x[0-9a-f]+|[0-9]+)$")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def validate_remote_endpoint_url(endpoint_url: str, *, allow_empty: bool = False) -> str:
    """Authoritative endpoint URL policy shared across controller persistence and client dispatch."""
    url = str(endpoint_url or "").strip().rstrip("/")
    if not url:
        if allow_empty:
            return ""
        raise ValueError("Remote node endpoint_url is required.")
    if len(url) > 300:
        raise ValueError("endpoint_url must be 300 characters or fewer.")
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in url):
        raise ValueError("endpoint_url must not contain whitespace or control characters.")
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValueError(
            f"Unsupported endpoint_url scheme {scheme!r}. Allowed schemes: http (loopback only), https."
        )
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise ValueError("Embedded credentials (userinfo) are not permitted in endpoint_url.")
    # Touch port to ensure invalid ports raise ValueError early.
    port = parsed.port
    if port is not None and (port < 1 or port > 65535):
        raise ValueError(f"Invalid endpoint_url port: {port!r}.")
    host = str(parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise ValueError("endpoint_url must include a valid host.")
    if "%" in host:
        raise ValueError("IPv6 zone identifiers are not permitted in endpoint_url.")
    if host == "metadata.google.internal" or host.endswith(".metadata.google.internal"):
        raise ValueError("Link-local/cloud metadata endpoints are not permitted in endpoint_url.")

    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address | None = None
    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        if _NUMERIC_OR_HEX_HOST_RE.match(host):
            raise ValueError(f"Ambiguous numeric host notation is not permitted in endpoint_url: {host!r}.")

    is_exact_loopback = host == "localhost"
    if ip_obj is not None:
        check_ip = ip_obj.ipv4_mapped if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None else ip_obj
        if check_ip.is_unspecified or (isinstance(check_ip, ipaddress.IPv4Address) and check_ip in _THIS_NETWORK_V4):
            raise ValueError(f"Wildcard or unspecified host is not permitted in endpoint_url: {host!r}.")
        if (
            check_ip.is_link_local
            or (isinstance(check_ip, ipaddress.IPv4Address) and check_ip in _LINK_LOCAL_V4)
            or (isinstance(check_ip, ipaddress.IPv6Address) and check_ip in _LINK_LOCAL_V6)
        ):
            raise ValueError(f"Link-local/cloud metadata address is not permitted in endpoint_url: {host!r}.")
        is_exact_loopback = (
            (isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj == ipaddress.IPv4Address("127.0.0.1"))
            or (isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj == ipaddress.IPv6Address("::1"))
        )

    if scheme == "http" and not is_exact_loopback:
        raise ValueError(_PLAINTEXT_HTTP_MIGRATION_MSG)
    return url


def _validate_base_url(endpoint_url: str) -> str:
    return validate_remote_endpoint_url(endpoint_url, allow_empty=False)


class _NoRedirectHandler(HTTPRedirectHandler):
    """Fail closed on all HTTP 3xx redirects so tokens and requests never leave the pinned endpoint."""

    def _reject(self, code: int, headers: Any = None) -> None:
        loc = ""
        if headers is not None:
            loc = str(headers.get("Location") or "").strip().replace("\r", "").replace("\n", "")[:200]
        detail = f" to {loc!r}" if loc else ""
        raise ValueError(
            f"Remote node returned disallowed HTTP redirect (HTTP {code}){detail}; "
            "redirects are rejected by endpoint security policy."
        )

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        self._reject(int(code), headers)

    def http_error_301(self, req: Any, fp: Any, code: int, msg: str, headers: Any) -> Any:
        self._reject(int(code), headers)

    def http_error_302(self, req: Any, fp: Any, code: int, msg: str, headers: Any) -> Any:
        self._reject(int(code), headers)

    def http_error_303(self, req: Any, fp: Any, code: int, msg: str, headers: Any) -> Any:
        self._reject(int(code), headers)

    def http_error_307(self, req: Any, fp: Any, code: int, msg: str, headers: Any) -> Any:
        self._reject(int(code), headers)

    def http_error_308(self, req: Any, fp: Any, code: int, msg: str, headers: Any) -> Any:
        self._reject(int(code), headers)


def _write_result_bundle(
    output_dir: Path,
    *,
    run_id: str,
    app_id: str,
    app_name: str,
    action_id: str,
    action_label: str,
    status: str,
    expected: str,
    observed: dict[str, Any],
    observation_code: str,
    error: str,
    metadata: dict[str, Any],
    artifacts_written: list[str] | None = None,
) -> Path:
    """Write a standard ``results.json`` folder consumable by ``evidence.normalize``."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    case_key = f"step-01-{action_id}"
    case_obj: dict[str, Any] = {
        "action": action_label or action_id,
        "expected": expected or "Synthetic distributed execution step.",
        "status": status,
        "utc": str(metadata.get("source_occurred_at") or _utc_now()),
        "observed": observed,
        "observation_code": observation_code,
    }
    if error:
        case_obj["error"] = error
    if artifacts_written:
        case_obj["artifacts"] = list(artifacts_written)
    payload = {
        "metadata": {
            "run_id": run_id,
            "app_id": app_id,
            "observed_app_version": str(metadata.get("observed_app_version") or "synthetic-1"),
            "supported_version": str(metadata.get("supported_version") or "synthetic-1"),
            "android_release": str(metadata.get("os_version") or ""),
            "model": str(metadata.get("device_model") or "Synthetic Node Device"),
            "started_utc": str(metadata.get("source_occurred_at") or _utc_now()),
            **metadata,
        },
        "scenarios": {case_key: case_obj},
    }
    report_path = out_dir / "results.json"
    report_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return report_path


def _normalize_tls_fingerprint(raw: str) -> str:
    cleaned = str(raw or "").strip().replace(":", "").replace(" ", "").lower()
    if not cleaned:
        return ""
    if not SHA256_HEX_RE.match(cleaned):
        raise ValueError("tls_fingerprint_sha256 must be a 64-character hexadecimal SHA-256 digest.")
    return cleaned


def _build_client_ssl_context(tls_ca_file: str | Path | None = None) -> ssl.SSLContext:
    """Create a strict TLS 1.2+ client context (never disables certificate or hostname checks)."""
    cafile = str(tls_ca_file).strip() if tls_ca_file else None
    if cafile and not Path(cafile).is_file():
        raise FileNotFoundError(f"TLS CA file not found: {cafile}")
    ctx = ssl.create_default_context(cafile=cafile)
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


def validate_node_contract(payload: Any) -> str:
    """Validate that a node response declares a supported remote-node contract version."""
    if not isinstance(payload, dict):
        raise RuntimeError("Node response was not a JSON object.")
    contract = str(payload.get("contract") or "").strip()
    if contract not in SUPPORTED_CONTRACTS:
        raise RuntimeError(
            f"Incompatible remote node contract: {contract!r}. "
            f"Supported: {', '.join(SUPPORTED_CONTRACTS)}."
        )
    return contract


class RemoteNodeClient:
    """Minimal stdlib HTTP/HTTPS client for ``canvas.remote-node/2`` and ``canvas.remote-node/1``."""

    def __init__(
        self,
        endpoint_url: str,
        *,
        token: str = "",
        timeout_s: float = 5.0,
        tls_ca_file: str | Path | None = None,
        tls_fingerprint_sha256: str = "",
    ) -> None:
        self.base_url = validate_remote_endpoint_url(endpoint_url, allow_empty=False)
        self._parsed = urlparse(self.base_url)
        self.token = str(token or "").strip()
        self.timeout_s = max(0.5, float(timeout_s))
        self.tls_ca_file = str(tls_ca_file).strip() if tls_ca_file else None
        self.tls_fingerprint_sha256 = _normalize_tls_fingerprint(tls_fingerprint_sha256)
        self._ssl_context: ssl.SSLContext | None = (
            _build_client_ssl_context(self.tls_ca_file)
            if self._parsed.scheme == "https"
            else None
        )
        self._http_opener = build_opener(_NoRedirectHandler())

    def _headers(self, *, json_body: bool = False) -> dict[str, str]:
        hdrs: dict[str, str] = {"Accept": "application/json"}
        if self.token:
            hdrs["Authorization"] = f"Bearer {self.token}"
        if json_body:
            hdrs["Content-Type"] = "application/json; charset=utf-8"
        return hdrs

    def _https_request(
        self,
        method: str,
        path: str,
        *,
        data: bytes | None,
        headers: dict[str, str],
        max_bytes: int,
        timeout_s: float,
    ) -> tuple[int, bytes]:
        assert self._ssl_context is not None
        host = self._parsed.hostname or ""
        port = self._parsed.port or 443
        full_path = (self._parsed.path.rstrip("/") + path) if self._parsed.path else path
        conn = http.client.HTTPSConnection(host, port=port, timeout=timeout_s, context=self._ssl_context)
        try:
            conn.connect()
            if self.tls_fingerprint_sha256:
                sock = conn.sock
                der_cert = sock.getpeercert(binary_form=True) if sock is not None else None
                if not der_cert:
                    raise ssl.SSLError("Peer did not present a TLS certificate for fingerprint verification.")
                actual_fp = hashlib.sha256(der_cert).hexdigest().lower()
                if not hmac.compare_digest(actual_fp, self.tls_fingerprint_sha256):
                    raise ssl.SSLError(
                        f"TLS certificate SHA-256 fingerprint mismatch: "
                        f"expected {self.tls_fingerprint_sha256[:12]}..., got {actual_fp[:12]}..."
                    )
            conn.request(method, full_path, body=data, headers=headers)
            resp = conn.getresponse()
            status = int(resp.status)
            if 300 <= status < 400:
                loc = str(resp.getheader("Location") or "").strip().replace("\r", "").replace("\n", "")[:200]
                detail = f" to {loc!r}" if loc else ""
                raise ValueError(
                    f"Remote node returned disallowed HTTP redirect (HTTP {status}){detail}; "
                    "redirects are rejected by endpoint security policy."
                )
            raw = resp.read(max_bytes + 1)
            return status, raw
        finally:
            conn.close()

    def _request_json(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        timeout_s: float | None = None,
    ) -> tuple[int, dict[str, Any]]:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        headers = self._headers(json_body=data is not None)
        eff_timeout = timeout_s or self.timeout_s
        if self._parsed.scheme == "https":
            status, raw = self._https_request(
                method,
                path,
                data=data,
                headers=headers,
                max_bytes=_MAX_JSON_RESPONSE_BYTES,
                timeout_s=eff_timeout,
            )
            if status >= 400:
                err_raw = raw[:_MAX_ERROR_RESPONSE_BYTES]
                try:
                    parsed = json.loads(err_raw.decode("utf-8")) if err_raw else {"error": f"HTTP {status}"}
                except (ValueError, UnicodeDecodeError):
                    parsed = {"error": err_raw.decode("utf-8", errors="replace")[:400]}
                return status, parsed
            if len(raw) > _MAX_JSON_RESPONSE_BYTES:
                raise ValueError(f"Remote JSON response exceeded {_MAX_JSON_RESPONSE_BYTES} byte limit.")
            return status, json.loads(raw.decode("utf-8"))

        req = Request(
            self.base_url + path,
            data=data,
            headers=headers,
            method=method,
        )
        try:
            with self._http_opener.open(req, timeout=eff_timeout) as resp:
                status = int(resp.status)
                if 300 <= status < 400:
                    raise ValueError(
                        f"Remote node returned disallowed HTTP redirect (HTTP {status}); "
                        "redirects are rejected by endpoint security policy."
                    )
                raw = resp.read(_MAX_JSON_RESPONSE_BYTES + 1)
                if len(raw) > _MAX_JSON_RESPONSE_BYTES:
                    raise ValueError(f"Remote JSON response exceeded {_MAX_JSON_RESPONSE_BYTES} byte limit.")
                return status, json.loads(raw.decode("utf-8"))
        except HTTPError as exc:
            if 300 <= int(exc.code) < 400:
                raise ValueError(
                    f"Remote node returned disallowed HTTP redirect (HTTP {int(exc.code)}); "
                    "redirects are rejected by endpoint security policy."
                ) from exc
            raw = exc.read(_MAX_ERROR_RESPONSE_BYTES)
            try:
                parsed = json.loads(raw.decode("utf-8")) if raw else {"error": str(exc)}
            except (ValueError, UnicodeDecodeError):
                parsed = {"error": raw.decode("utf-8", errors="replace")[:400]}
            return int(exc.code), parsed

    def health(self) -> dict[str, Any]:
        code, obj = self._request_json("GET", "/health")
        if code != 200:
            raise RuntimeError(f"Health probe failed (HTTP {code}): {obj.get('error', obj)}")
        validate_node_contract(obj)
        return obj

    def capabilities(self) -> dict[str, Any]:
        code, obj = self._request_json("GET", "/capabilities")
        if code != 200:
            raise RuntimeError(f"Capability probe failed (HTTP {code}): {obj.get('error', obj)}")
        return obj

    def qualify(self, *, platform_filter: str = "") -> dict[str, Any]:
        body = {"platform_filter": platform_filter} if platform_filter else {}
        code, obj = self._request_json("POST", "/qualify", body)
        if code != 200:
            raise RuntimeError(f"Qualification failed (HTTP {code}): {obj.get('error', obj)}")
        return obj

    def events(self, *, limit: int = 200, since_seq: int = 0) -> dict[str, Any]:
        qs = urlencode({"limit": int(limit), "since_seq": int(since_seq)})
        code, obj = self._request_json("GET", f"/v1/events?{qs}")
        if code != 200:
            raise RuntimeError(f"Event query failed (HTTP {code}): {obj.get('error', obj)}")
        return obj

    def acquire_lease(
        self,
        device_id: str,
        *,
        client_id: str,
        scenario_run_id: str = "",
        ttl_s: int = 120,
    ) -> tuple[int, dict[str, Any]]:
        payload: dict[str, Any] = {
            "device_id": device_id,
            "client_id": client_id,
            "ttl_s": int(ttl_s),
        }
        if scenario_run_id:
            payload["scenario_run_id"] = scenario_run_id
        return self._request_json("POST", "/v1/leases", payload)

    def reconcile_lease(
        self,
        lease_id: str,
        *,
        client_id: str,
        resolution: str,
        note: str = "",
    ) -> tuple[int, dict[str, Any]]:
        payload: dict[str, Any] = {
            "client_id": str(client_id or "").strip(),
            "resolution": str(resolution or "").strip(),
            "note": str(note or "").strip(),
        }
        return self._request_json("POST", f"/v1/leases/{quote(lease_id, safe='')}/reconcile", payload)

    def release_lease(self, lease_id: str) -> tuple[int, dict[str, Any]]:
        return self._request_json("DELETE", f"/v1/leases/{quote(lease_id, safe='')}")

    def submit_job(
        self,
        payload: dict[str, Any],
        *,
        lease_id: str | None = None,
        mission_sha256: str | None = None,
    ) -> tuple[int, dict[str, Any]]:
        envelope = dict(payload)
        if lease_id is not None and str(lease_id).strip():
            envelope["lease_id"] = str(lease_id).strip()
        if mission_sha256 is not None and str(mission_sha256).strip():
            envelope["mission_sha256"] = str(mission_sha256).strip()
        return self._request_json("POST", "/v1/jobs", envelope)

    def get_job(self, job_id: str) -> tuple[int, dict[str, Any]]:
        return self._request_json("GET", f"/v1/jobs/{quote(job_id, safe='')}")

    def cancel_job(self, job_id: str) -> tuple[int, dict[str, Any]]:
        return self._request_json("POST", f"/v1/jobs/{quote(job_id, safe='')}/cancel", {})

    def download_artifact(self, job_id: str, filename: str) -> bytes:
        if not SAFE_FILENAME_RE.match(filename):
            raise ValueError(f"Unsafe artifact filename: {filename!r}")
        path = f"/v1/jobs/{quote(job_id, safe='')}/artifacts/{quote(filename, safe='')}"
        if self._parsed.scheme == "https":
            status, data = self._https_request(
                "GET",
                path,
                data=None,
                headers=self._headers(),
                max_bytes=_MAX_ARTIFACT_RESPONSE_BYTES,
                timeout_s=self.timeout_s,
            )
            if status != 200:
                raise HTTPError(self.base_url + path, status, f"HTTP {status}", hdrs=None, fp=None)  # type: ignore[arg-type]
            if len(data) > _MAX_ARTIFACT_RESPONSE_BYTES:
                raise ValueError(f"Remote artifact '{filename}' exceeded {_MAX_ARTIFACT_RESPONSE_BYTES} byte limit.")
            return data
        req = Request(
            self.base_url + path,
            headers=self._headers(),
            method="GET",
        )
        with self._http_opener.open(req, timeout=self.timeout_s) as resp:
            status = int(resp.status)
            if 300 <= status < 400:
                raise ValueError(
                    f"Remote node returned disallowed HTTP redirect (HTTP {status}); "
                    "redirects are rejected by endpoint security policy."
                )
            data = resp.read(_MAX_ARTIFACT_RESPONSE_BYTES + 1)
            if len(data) > _MAX_ARTIFACT_RESPONSE_BYTES:
                raise ValueError(f"Remote artifact '{filename}' exceeded {_MAX_ARTIFACT_RESPONSE_BYTES} byte limit.")
            return data


def resolve_node_token(host_id: str, explicit_token: str = "") -> str:
    """Resolve optional per-host or shared bearer token strictly from env (never stored in SQLite)."""
    if explicit_token:
        return explicit_token.strip()
    safe_suffix = re.sub(r"[^A-Za-z0-9]", "_", str(host_id or "")).upper()
    return str(
        os.environ.get(f"PUMA_NODE_TOKEN_{safe_suffix}")
        or os.environ.get("PUMA_NODE_TOKEN")
        or ""
    ).strip()


def make_remote_node_executor(
    host_record: dict[str, Any],
    *,
    token: str = "",
    poll_interval_s: float = 0.05,
    tls_ca_file: str | Path | None = None,
    tls_fingerprint_sha256: str = "",
):
    """Build a ``node_executor`` matching ``_default_node_executor``'s ``_RunnerCompletion`` contract."""
    host_id = str(host_record.get("id") or "").strip()
    endpoint_url = str(host_record.get("endpoint_url") or "").strip()
    resolved_token = resolve_node_token(host_id, token)
    resolved_ca = tls_ca_file if tls_ca_file is not None else (host_record.get("tls_ca_file") or None)
    resolved_fp = tls_fingerprint_sha256 or str(host_record.get("tls_fingerprint_sha256") or "")

    def _remote_node_executor(cfg: dict[str, Any], serial: str, output_dir: Path, timeout_s: float, cancel_event: Any) -> _RunnerCompletion:
        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        step = (cfg.get("steps") or [{}])[0]
        action_id = str(step.get("action") or cfg.get("action_id") or "").strip()
        params = dict(step.get("inputs") or {})
        app_id = str(cfg.get("id") or "synthetic")
        app_name = str(cfg.get("name") or app_id)
        raw_channel = str(cfg.get("execution_channel") or "").strip().lower()
        is_syn = (app_id == "synthetic") or (raw_channel == "synthetic")
        exec_channel = raw_channel or ("synthetic" if is_syn else "remote_node")
        label = str(step.get("label") or action_id)
        expected = str(step.get("expected") or "Synthetic remote execution step.")
        srun_id = str(cfg.get("scenario_run_id") or cfg.get("run_id") or "remote-run")
        step_id = str(cfg.get("node_id") or cfg.get("attempt_receipt_id") or "step-1")
        attempt_index = int(cfg.get("attempt_index") or 1)
        device_id = str(cfg.get("device_id") or serial or host_id)
        platform = str(cfg.get("platform") or host_record.get("platform") or "ios").strip().lower()
        correlation_id = str(cfg.get("correlation_id") or params.get("correlation_id") or "").strip()
        receipt_id = str(cfg.get("attempt_receipt_id") or "")
        idem_key = str(cfg.get("idempotency_key") or receipt_id or f"{srun_id}:{step_id}:a{attempt_index}")
        lease_id = str(cfg.get("lease_id") or "").strip()
        mission_sha256 = str(cfg.get("mission_sha256") or "").strip()
        fault = str(cfg.get("fault") or params.pop("_fault", "") or "").strip()
        clock_offset_ms = params.pop("_clock_offset_ms", cfg.get("clock_offset_ms"))
        forge_po = cfg.get("forge_practitioner_outcome")
        run_tag = f"REM-{uuid.uuid4().hex[:8].upper()}"

        def _uncertain(reason: str, term: str, *, job_id: str = "", source_ts: str = "", seq: int | None = None) -> _RunnerCompletion:
            meta: dict[str, Any] = {
                "execution_host_id": host_id,
                "device_platform": platform,
                "correlation_id": correlation_id,
                "source_occurred_at": source_ts,
                "controller_received_at": _utc_now(),
                "source_monotonic_seq": seq,
                "clock_offset_ms": None,
                "clock_uncertainty_ms": None,
                "remote_job_id": job_id,
                "is_synthetic_simulation": is_syn,
                "execution_channel": exec_channel,
                "evidence_scope": "Remote execution outcome is uncertain; controller will not auto-retry.",
            }
            if mission_sha256:
                meta["mission_sha256"] = mission_sha256
            _write_result_bundle(
                out_dir,
                run_id=run_tag,
                app_id=app_id,
                app_name=app_name,
                action_id=action_id,
                action_label=label,
                status="INCONCLUSIVE",
                expected=expected,
                observed={"returned": None, "uncertain_outcome": True},
                observation_code="Remote execution outcome could not be confirmed; no automatic retry performed.",
                error=reason,
                metadata=meta,
            )
            return _RunnerCompletion(1, reason, term)

        if not endpoint_url:
            return _uncertain(f"Host '{host_id}' has no endpoint_url configured.", "remote_unavailable")

        client = RemoteNodeClient(
            endpoint_url,
            token=resolved_token,
            timeout_s=min(10.0, max(1.0, float(timeout_s))),
            tls_ca_file=resolved_ca,
            tls_fingerprint_sha256=resolved_fp,
        )
        job_payload: dict[str, Any] = {
            "contract": CONTRACT_VERSION,
            "node_id": host_id,
            "scenario_run_id": srun_id,
            "step_id": step_id,
            "attempt_index": attempt_index,
            "idempotency_key": idem_key,
            "device_id": device_id,
            "platform": platform,
            "action_id": action_id,
            "correlation_id": correlation_id,
            "parameters": params,
        }
        if lease_id:
            job_payload["lease_id"] = lease_id
        if mission_sha256:
            job_payload["mission_sha256"] = mission_sha256
        if fault:
            job_payload["fault"] = fault
        if clock_offset_ms is not None:
            job_payload["clock_offset_ms"] = clock_offset_ms
        if forge_po:
            job_payload["forge_practitioner_outcome"] = forge_po

        # Pre-dispatch health probe: fail closed as pre_activity_not_started if unreachable or TLS fails.
        probe_rtt_ms: int | None = None
        try:
            _p0 = time.monotonic()
            client.health()
            probe_rtt_ms = int((time.monotonic() - _p0) * 1000)
        except (URLError, OSError, TimeoutError, ssl.SSLError) as exc:
            meta = {
                "execution_host_id": host_id,
                "device_platform": platform,
                "correlation_id": correlation_id,
                "controller_received_at": _utc_now(),
                "is_synthetic_simulation": is_syn,
                "execution_channel": exec_channel,
                "evidence_scope": "Remote node unreachable or TLS check failed before job dispatch.",
            }
            _write_result_bundle(
                out_dir,
                run_id=run_tag,
                app_id=app_id,
                app_name=app_name,
                action_id=action_id,
                action_label=label,
                status="FAIL",
                expected=expected,
                observed={"returned": False, "outcome_status": "pre_activity_not_started"},
                observation_code="Remote node unavailable before dispatch; no remote action started.",
                error=f"Remote node '{host_id}' unreachable: {exc}",
                metadata=meta,
            )
            return _RunnerCompletion(1, f"Remote node unreachable before dispatch: {exc}", "remote_unavailable")
        except ValueError:
            raise
        except Exception:
            probe_rtt_ms = None

        dispatch_t0 = time.monotonic()
        try:
            submit_code, submit_obj = client.submit_job(job_payload)
        except (URLError, OSError, TimeoutError, ssl.SSLError) as exc:
            reason_obj = getattr(exc, "reason", exc)
            definitely_not_sent = (
                isinstance(exc, ssl.SSLError)
                or isinstance(reason_obj, ConnectionRefusedError)
                or (getattr(reason_obj, "errno", None) in {61, 111, 10061, 11001, -2})
            )
            if not definitely_not_sent:
                return _uncertain(
                    f"Submit to remote node '{host_id}' timed out or dropped after send; outcome uncertain: {exc}",
                    "remote_disconnect",
                )
            meta = {
                "execution_host_id": host_id,
                "device_platform": platform,
                "correlation_id": correlation_id,
                "controller_received_at": _utc_now(),
                "is_synthetic_simulation": is_syn,
                "execution_channel": exec_channel,
                "evidence_scope": "Remote node unreachable before job dispatch.",
            }
            _write_result_bundle(
                out_dir,
                run_id=run_tag,
                app_id=app_id,
                app_name=app_name,
                action_id=action_id,
                action_label=label,
                status="FAIL",
                expected=expected,
                observed={"returned": False, "outcome_status": "pre_activity_not_started"},
                observation_code="Remote node unavailable before dispatch; no remote action started.",
                error=f"Remote node '{host_id}' unreachable: {exc}",
                metadata=meta,
            )
            return _RunnerCompletion(1, f"Remote node unreachable before dispatch: {exc}", "remote_unavailable")

        if submit_code not in {200, 202}:
            err_text = str(submit_obj.get("error") or f"HTTP {submit_code}")
            meta = {
                "execution_host_id": host_id,
                "device_platform": platform,
                "correlation_id": correlation_id,
                "controller_received_at": _utc_now(),
                "is_synthetic_simulation": is_syn,
                "execution_channel": exec_channel,
            }
            _write_result_bundle(
                out_dir,
                run_id=run_tag,
                app_id=app_id,
                app_name=app_name,
                action_id=action_id,
                action_label=label,
                status="FAIL",
                expected=expected,
                observed={"returned": False, "outcome_status": "pre_activity_not_started"},
                observation_code=f"Remote node rejected dispatch (HTTP {submit_code}).",
                error=err_text,
                metadata=meta,
            )
            return _RunnerCompletion(1, f"Remote dispatch rejected ({submit_code}): {err_text}", "remote_rejected")

        job_id = str(submit_obj.get("job_id") or "")
        deadline = dispatch_t0 + max(1.0, float(timeout_s))
        rec: dict[str, Any] = submit_obj
        cancel_sent = False

        while rec.get("state") in {"pending", "running"}:
            if cancel_event is not None and cancel_event.is_set() and not cancel_sent:
                cancel_sent = True
                try:
                    _, c_obj = client.cancel_job(job_id)
                    if isinstance(c_obj, dict) and c_obj.get("state"):
                        rec = c_obj
                        continue
                except Exception:
                    pass
            if time.monotonic() >= deadline:
                try:
                    client.cancel_job(job_id)
                except Exception:
                    pass
                return _uncertain(
                    f"Remote job '{job_id}' on '{host_id}' timed out after {timeout_s}s.",
                    "host_timeout",
                    job_id=job_id,
                    source_ts=str(rec.get("source_occurred_at") or ""),
                    seq=rec.get("source_monotonic_seq"),
                )
            time.sleep(poll_interval_s)
            try:
                poll_code, poll_obj = client.get_job(job_id)
            except (URLError, OSError, TimeoutError) as exc:
                return _uncertain(
                    f"Lost contact with remote node '{host_id}' while waiting for job '{job_id}': {exc}",
                    "remote_disconnect",
                    job_id=job_id,
                    source_ts=str(rec.get("source_occurred_at") or ""),
                    seq=rec.get("source_monotonic_seq"),
                )
            if poll_code != 200:
                return _uncertain(
                    f"Remote node '{host_id}' returned HTTP {poll_code} polling job '{job_id}'.",
                    "remote_disconnect",
                    job_id=job_id,
                    source_ts=str(rec.get("source_occurred_at") or ""),
                    seq=rec.get("source_monotonic_seq"),
                )
            rec = poll_obj

        received_at = _utc_now()
        rtt_ms = int((time.monotonic() - dispatch_t0) * 1000)
        # Verify and fetch every declared artifact strictly by basename and SHA-256.
        artifact_names: list[str] = []
        verified_artifacts: list[dict[str, Any]] = []
        artifact_error = ""
        for art in rec.get("artifacts") or []:
            if not isinstance(art, dict):
                continue
            fname = str(art.get("name") or "").strip()
            exp_sha = str(art.get("sha256") or "").strip().lower()
            if not SAFE_FILENAME_RE.match(fname):
                artifact_error = f"Rejected unsafe remote artifact filename: {fname!r}"
                break
            if not re.fullmatch(r"[a-f0-9]{64}", exp_sha):
                artifact_error = f"Remote artifact '{fname}' is missing a valid SHA-256 digest."
                break
            try:
                blob = client.download_artifact(job_id, fname)
            except Exception as exc:
                artifact_error = f"Failed to transfer remote artifact '{fname}': {exc}"
                break
            actual_sha = _sha256_bytes(blob)
            if actual_sha != exp_sha:
                artifact_error = f"SHA-256 mismatch for remote artifact '{fname}': expected {exp_sha[:12]}, got {actual_sha[:12]}."
                break
            dest = (out_dir / fname).resolve()
            if not dest.is_relative_to(out_dir.resolve()):
                artifact_error = f"Remote artifact path escaped output directory: {fname!r}"
                break
            dest.write_bytes(blob)
            artifact_names.append(fname)
            # Also copy under wb.DATA/remote_evidence/<host>/<run>/ when inside executions/ so Journal serves it cleanly.
            ev_path_str = str(dest)
            if out_dir.parent.name == "executions":
                safe_h = re.sub(r"[^A-Za-z0-9._-]", "_", host_id)[:64] or "remote"
                safe_r = re.sub(r"[^A-Za-z0-9._-]", "_", srun_id)[:64] or "run"
                ev_dir = (out_dir.parent.parent / "remote_evidence" / safe_h / safe_r).resolve()
                ev_dir.mkdir(parents=True, exist_ok=True)
                ev_dest = (ev_dir / fname).resolve()
                if ev_dest.is_relative_to(ev_dir):
                    ev_dest.write_bytes(blob)
                    ev_path_str = ev_dest.relative_to(out_dir.parent.parent.resolve()).as_posix()
            verified_artifacts.append({
                "kind": str(art.get("kind") or "log").lower(),
                "path": ev_path_str,
                "filename": fname,
                "sha256": actual_sha,
                "byte_size": len(blob),
                "source": "remote_node",
                "execution_host_id": host_id,
            })

        raw_state = str(rec.get("state") or "").strip().lower()
        raw_out = str(rec.get("execution_outcome") or "").strip().lower()
        uncertain_tokens = _DISALLOWED_OUTCOMES | {"uncertain", "uncertain_outcome", "inconclusive"}
        if artifact_error:
            case_status = "INCONCLUSIVE"
            rc = 1
            term = "artifact_transfer_failed"
            obs_code = "Remote artifact integrity verification failed."
            err_msg = artifact_error
        elif raw_state in uncertain_tokens or raw_out in uncertain_tokens:
            case_status = "INCONCLUSIVE"
            rc = 1
            term = "remote_uncertain"
            obs_code = "Remote node reported uncertain execution outcome."
            err_msg = str(rec.get("error") or "Uncertain outcome reported by remote node.")
        elif raw_state == "cancelled" or raw_out == "cancelled":
            case_status = "FAIL"
            rc = 130
            term = "stop_requested"
            obs_code = "Cancelled cooperatively on remote node."
            err_msg = str(rec.get("error") or "Cancelled.")
        elif raw_state == "failed" or raw_out == "failed":
            case_status = "FAIL"
            rc = int(rec.get("exit_code") or 1)
            # Clean terminal failure returned by remote node (not a host interruption).
            term = ""
            obs_code = "Remote action reported failure."
            err_msg = str(rec.get("error") or "Remote action failed.")
        elif raw_state == "passed" and raw_out == "returned":
            case_status = "PASS"
            rc = 0
            term = ""
            obs_code = "Remote synthetic action completed and returned structured observation."
            err_msg = ""
        else:
            case_status = "INCONCLUSIVE"
            rc = 1
            term = "remote_uncertain"
            obs_code = f"Unrecognised remote state/outcome '{raw_state}/{raw_out}'; treated as uncertain."
            err_msg = str(rec.get("error") or "")

        # Estimate clock uncertainty from actual HTTP /health probe RTT (never total job duration).
        clock_uncertainty_ms: int | None = max(1, probe_rtt_ms // 2) if probe_rtt_ms is not None else None
        clock_offset_est: int | None = None
        src_fin = str(rec.get("source_finished_at") or rec.get("source_occurred_at") or "")
        if src_fin:
            try:
                node_dt = datetime.fromisoformat(src_fin.replace("Z", "+00:00"))
                ctrl_dt = datetime.fromisoformat(received_at.replace("Z", "+00:00"))
                clock_offset_est = int((node_dt - ctrl_dt).total_seconds() * 1000)
            except ValueError:
                clock_offset_est = None

        meta: dict[str, Any] = {
            "execution_host_id": str(rec.get("node_id") or host_id),
            "remote_pid": rec.get("pid"),
            "host_boot_id": str(rec.get("host_boot_id") or ""),
            "host_os": str(rec.get("host_os") or ""),
            "device_platform": str(rec.get("platform") or platform),
            "correlation_id": str(rec.get("correlation_id") or correlation_id),
            "source_occurred_at": str(rec.get("source_occurred_at") or ""),
            "source_finished_at": str(rec.get("source_finished_at") or ""),
            "controller_received_at": received_at,
            "source_monotonic_seq": rec.get("source_monotonic_seq"),
            "clock_offset_ms": clock_offset_est,
            "clock_uncertainty_ms": clock_uncertainty_ms,
            "payload_sha256": str(rec.get("payload_sha256") or ""),
            "remote_job_id": job_id,
            "deduplicated": bool(rec.get("deduplicated")),
            "verified_artifacts": verified_artifacts,
            "is_synthetic_simulation": is_syn,
            "execution_channel": exec_channel,
            "mission_sha256": str(rec.get("mission_sha256") or mission_sha256),
            "lease_id": str(rec.get("lease_id") or lease_id),
            "evidence_scope": (
                f"Remote node '{host_id}' (PID {rec.get('pid')}) "
                f"{'synthetic' if is_syn else exec_channel} execution over {rec.get('contract') or CONTRACT_VERSION}."
            ),
        }
        observed = dict(rec.get("observation") or {})
        observed["remote_node_id"] = meta["execution_host_id"]
        observed["remote_pid"] = meta["remote_pid"]
        _write_result_bundle(
            out_dir,
            run_id=run_tag,
            app_id=app_id,
            app_name=app_name,
            action_id=action_id,
            action_label=label,
            status=case_status,
            expected=expected,
            observed=observed,
            observation_code=obs_code,
            error=err_msg,
            metadata=meta,
            artifacts_written=artifact_names,
        )
        summary = (
            f"remote host={meta['execution_host_id']} pid={meta['remote_pid']} "
            f"job={job_id} seq={meta['source_monotonic_seq']} status={case_status}"
        )
        if err_msg:
            summary += f" error={err_msg}"
        return _RunnerCompletion(rc, summary, term)

    return _remote_node_executor


def execute_local_synthetic_step(
    cfg: dict[str, Any],
    serial: str,
    output_dir: Path,
    timeout_s: float,
    cancel_event: Any,
    *,
    exchange_file: Path | None = None,
) -> _RunnerCompletion:
    """Execute an allowlisted ``synthetic.*`` step in the controller's local OS process."""
    from puma_canvas.remote_node import RemoteNodeRuntime

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    step = (cfg.get("steps") or [{}])[0]
    action_id = str(step.get("action") or cfg.get("action_id") or "").strip()
    if action_id not in ALLOWLISTED_ACTIONS:
        return _RunnerCompletion(1, f"Unsupported local synthetic action: {action_id!r}", "unsupported")

    params = dict(step.get("inputs") or {})
    app_id = str(cfg.get("id") or "synthetic")
    app_name = str(cfg.get("name") or app_id)
    label = str(step.get("label") or action_id)
    expected = str(step.get("expected") or "Local synthetic step.")
    srun_id = str(cfg.get("scenario_run_id") or cfg.get("run_id") or "local-run")
    step_id = str(cfg.get("node_id") or "step-1")
    device_id = str(cfg.get("device_id") or serial or "local-dev")
    platform = str(cfg.get("platform") or "android").strip().lower()
    correlation_id = str(cfg.get("correlation_id") or params.get("correlation_id") or "").strip()
    exch = Path(exchange_file) if exchange_file else (Path(str(cfg.get("exchange_file"))) if cfg.get("exchange_file") else None)
    work = out_dir.parent.parent / "local_node_work" if out_dir.parent.name == "executions" else (out_dir / "_local_syn_work")
    local_rt = RemoteNodeRuntime(
        node_id="local",
        platform_target=platform,
        workdir=work,
        exchange_file=exch,
    )
    rec, _dedup, code = local_rt.submit_job({
        "node_id": "local",
        "scenario_run_id": srun_id,
        "step_id": step_id,
        "attempt_index": int(cfg.get("attempt_index") or 1),
        "idempotency_key": str(cfg.get("idempotency_key") or f"local:{srun_id}:{step_id}:a{int(cfg.get('attempt_index') or 1)}"),
        "device_id": device_id,
        "platform": platform,
        "action_id": action_id,
        "correlation_id": correlation_id,
        "parameters": params,
    })
    if code not in {200, 202}:
        return _RunnerCompletion(1, str(rec.get("error") or "Local synthetic submit failed."), "failed")
    jid = rec["job_id"]
    deadline = time.monotonic() + max(1.0, float(timeout_s))
    while rec.get("state") in {"pending", "running"}:
        if cancel_event is not None and cancel_event.is_set():
            rec = local_rt.cancel_job(jid) or rec
            break
        if time.monotonic() >= deadline:
            rec = local_rt.cancel_job(jid) or rec
            break
        time.sleep(0.02)
        rec = local_rt.get_job(jid) or rec

    artifact_names: list[str] = []
    for art in rec.get("artifacts") or []:
        fname = str(art.get("name") or "")
        got = local_rt.read_artifact(jid, fname)
        if got is not None:
            (out_dir / fname).write_bytes(got[0])
            artifact_names.append(fname)

    state = str(rec.get("state") or "")
    case_status = "PASS" if state == "passed" else ("FAIL" if state in {"failed", "cancelled"} else "INCONCLUSIVE")
    rc = 0 if state == "passed" else (130 if state == "cancelled" else 1)
    now_ts = _utc_now()
    meta: dict[str, Any] = {
        "execution_host_id": "local",
        "controller_pid": os.getpid(),
        "host_boot_id": local_rt.host_boot_id,
        "device_platform": platform,
        "correlation_id": str(rec.get("correlation_id") or correlation_id),
        "source_occurred_at": str(rec.get("source_occurred_at") or now_ts),
        "source_finished_at": str(rec.get("source_finished_at") or now_ts),
        "controller_received_at": now_ts,
        "source_monotonic_seq": rec.get("source_monotonic_seq"),
        "clock_offset_ms": 0,
        "clock_uncertainty_ms": 0,
        "payload_sha256": str(rec.get("payload_sha256") or ""),
        "is_synthetic_simulation": True,
        "execution_channel": "synthetic",
        "evidence_scope": f"Local controller (PID {os.getpid()}) synthetic execution.",
    }
    observed = dict(rec.get("observation") or {})
    observed["controller_pid"] = os.getpid()
    _write_result_bundle(
        out_dir,
        run_id=f"LOC-{uuid.uuid4().hex[:8].upper()}",
        app_id=app_id,
        app_name=app_name,
        action_id=action_id,
        action_label=label,
        status=case_status,
        expected=expected,
        observed=observed,
        observation_code="Local synthetic action completed." if state == "passed" else str(rec.get("error") or "Local synthetic action failed."),
        error=str(rec.get("error") or ""),
        metadata=meta,
        artifacts_written=artifact_names,
    )
    return _RunnerCompletion(rc, f"local host=local pid={os.getpid()} status={case_status}", "" if rc == 0 else state)
