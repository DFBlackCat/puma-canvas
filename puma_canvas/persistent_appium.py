"""Thread-safe, lease-aware persistent W3C/Appium session manager.

Cycle 4 Experiment D showed that ``newSession`` (2.5% of calls) accounted for
42.5-73.1% (3.3-5.3 s) of local execution latency, while ``setTimeouts`` was
62.5-65.0% of calls yet only 0.6-1.3% (54.5-62.1 ms). This module reuses
live W3C/Appium sessions strictly within matching
``(device_serial, server_url, reservation_owner)`` leases and matching
``environment_epoch_id`` values, skips redundant ``setTimeouts`` /
``appium/settings`` calls when unchanged, recovers once from stale/dead
sessions without masking application failures, and records granular per-action
phase timings.

Safety invariants:
- Never reuses a session across different ``reservation_owner`` values,
  different ``environment_epoch_id`` values, or different ``server_url``
  endpoints.
- Never sends ``DELETE /session/{id}`` for sessions it did not create (for
  example external sessions attached via :meth:`attach_external_session`).
- Uses Python standard library ``urllib.request`` by default and accepts an
  injectable ``transport`` callable for deterministic unit tests.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import threading
import time
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen


TransportResponse = tuple[int, dict[str, Any]]
TransportCallable = Callable[[str, str, dict[str, Any] | None, float], TransportResponse]
CancelCheck = Callable[[], None]

_STALE_SESSION_ERROR_TOKENS = (
    "invalid session id",
    "no such driver",
    "session not found",
    "a session is either terminated or not started",
    "session has been terminated",
    "cannot find session",
)
_NON_STALE_404_ERRORS = frozenset(
    {
        "no such element",
        "no such window",
        "no such frame",
        "no such alert",
        "no such cookie",
        "no such shadow root",
        "stale element reference",
        "invalid selector",
        "unknown command",
        "unknown method",
    }
)


class AppiumSessionError(RuntimeError):
    """Raised when a W3C/Appium session operation fails."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 0,
        webdriver_error: str = "",
        payload: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.webdriver_error = webdriver_error
        self.payload = payload if isinstance(payload, dict) else {}


class StaleAppiumSessionError(AppiumSessionError):
    """Raised when the remote Appium session is dead, missing, or disconnected."""

    def __init__(
        self,
        message: str,
        *,
        reason: str = "invalid_session_id",
        status_code: int = 0,
        webdriver_error: str = "",
        payload: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            message,
            status_code=status_code,
            webdriver_error=webdriver_error,
            payload=payload,
        )
        self.reason = reason


class LeaseIsolationError(PermissionError):
    """Raised when an operation attempts cross-lease or cross-epoch session reuse."""


def hash_session_id(session_id: str) -> str:
    """Return the SHA-256 hex digest of an Appium session identifier."""
    return hashlib.sha256(str(session_id or "").encode("utf-8")).hexdigest()


def normalise_server_url(server_url: str) -> str:
    """Validate and normalise an HTTP(S) Appium server base URL."""
    raw = str(server_url or "").strip()
    if not raw:
        raise ValueError("Appium server URL must not be empty.")
    parsed = urlparse(raw)
    scheme = (parsed.scheme or "").lower()
    if scheme not in {"http", "https"}:
        raise ValueError(f"Unsupported Appium server URL scheme: {scheme!r}.")
    if not parsed.hostname:
        raise ValueError(f"Appium server URL is missing a host: {raw!r}.")
    if parsed.port is not None:
        netloc = f"{parsed.hostname.lower()}:{parsed.port}"
    else:
        netloc = parsed.hostname.lower()
    if ":" in parsed.hostname and not netloc.startswith("["):
        host_part = f"[{parsed.hostname.lower()}]"
        netloc = f"{host_part}:{parsed.port}" if parsed.port is not None else host_part
    path = parsed.path.rstrip("/")
    return f"{scheme}://{netloc}{path}"


normalize_server_url = normalise_server_url


def _extract_error_fields(payload: Any) -> tuple[str, str]:
    if not isinstance(payload, dict):
        return "", ""
    val = payload.get("value")
    if isinstance(val, dict):
        err = str(val.get("error") or "").strip().lower()
        msg = str(val.get("message") or "").strip()
        if err or msg:
            return err, msg
    err = str(payload.get("error") or "").strip().lower()
    msg = str(payload.get("message") or "").strip()
    return err, msg


def _extract_session_id(payload: Any) -> str:
    if not isinstance(payload, dict):
        return ""
    val = payload.get("value")
    if isinstance(val, dict):
        sid = val.get("sessionId") or val.get("session_id")
        if isinstance(sid, str) and sid.strip():
            return sid.strip()
    sid = payload.get("sessionId") or payload.get("session_id")
    if isinstance(sid, str) and sid.strip():
        return sid.strip()
    return ""


def _extract_capabilities(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    val = payload.get("value")
    if isinstance(val, dict):
        caps = val.get("capabilities")
        if isinstance(caps, dict):
            return dict(caps)
    caps = payload.get("capabilities")
    return dict(caps) if isinstance(caps, dict) else {}


def _is_connection_reset(exc: BaseException | None) -> bool:
    cur: BaseException | None = exc
    seen: set[int] = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, (ConnectionResetError, BrokenPipeError, ConnectionAbortedError, ConnectionRefusedError)):
            return True
        if isinstance(cur, URLError):
            reason = cur.reason
            if isinstance(reason, BaseException):
                cur = reason
                continue
            low = str(reason or "").lower()
            if any(tok in low for tok in ("connection reset", "connection refused", "connection aborted", "broken pipe", "winerror 10054", "winerror 10061")):
                return True
        low_msg = str(cur).lower()
        if any(tok in low_msg for tok in ("connection reset", "broken pipe", "connection aborted", "connection refused", "winerror 10054")):
            return True
        cur = getattr(cur, "__cause__", None) or getattr(cur, "__context__", None)
    return False


def is_stale_session_error(
    status_code: int = 0,
    payload: Any = None,
    exc: BaseException | None = None,
) -> tuple[bool, str]:
    """Classify whether an HTTP response or exception indicates a dead session.

    Carefully avoids treating W3C element/command 404 responses (such as
    ``no such element``) as dead sessions so real application failures are
    never retried or masked.
    """
    if isinstance(exc, StaleAppiumSessionError):
        return True, exc.reason or "invalid_session_id"
    if _is_connection_reset(exc):
        return True, "connection_reset"
    err, msg = _extract_error_fields(payload)
    combined = f"{err} {msg} {exc or ''}".lower()
    if err in _NON_STALE_404_ERRORS:
        return False, ""
    if err in {"invalid session id", "no such driver"}:
        return True, err.replace(" ", "_")
    for token in _STALE_SESSION_ERROR_TOKENS:
        if token in combined:
            return True, "invalid_session_id"
    if status_code == 404:
        # An HTTP 404 without a known non-stale W3C error (for example an empty body
        # or proxy/session-missing response) indicates the session resource is gone.
        if not err:
            return True, "http_404_session_not_found"
    return False, ""


def _default_urllib_transport(
    method: str,
    url: str,
    body: dict[str, Any] | None,
    timeout_s: float,
) -> TransportResponse:
    parsed = urlparse(url)
    if (parsed.scheme or "").lower() not in {"http", "https"}:
        raise ValueError(f"Refusing non-HTTP(S) transport URL: {url!r}.")
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = Request(url, data=data, headers=headers, method=method.upper())
    try:
        with urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read()
            status = int(getattr(resp, "status", 200))
    except HTTPError as err:
        status = int(err.code)
        try:
            raw = err.read()
        except Exception:
            raw = b""
    if not raw:
        return status, {}
    try:
        parsed_body = json.loads(raw.decode("utf-8", errors="replace"))
    except ValueError:
        return status, {"value": {"error": "invalid json", "message": raw.decode("utf-8", errors="replace")[:500]}}
    return status, parsed_body if isinstance(parsed_body, dict) else {"value": parsed_body}


def _normalise_transport_result(raw: Any) -> TransportResponse:
    if isinstance(raw, tuple) and len(raw) == 2:
        status = int(raw[0])
        body = raw[1]
        if isinstance(body, (bytes, bytearray)):
            body = json.loads(body.decode("utf-8", errors="replace") or "{}")
        elif isinstance(body, str):
            body = json.loads(body or "{}")
        return status, body if isinstance(body, dict) else {"value": body}
    if isinstance(raw, dict):
        return 200, raw
    raise TypeError(f"Unsupported transport return value: {type(raw).__name__}.")


def _normalise_timeouts(timeouts: dict[str, int] | None) -> dict[str, int] | None:
    if timeouts is None:
        return None
    if not isinstance(timeouts, dict):
        raise TypeError("timeouts must be a mapping of W3C timeout names to milliseconds.")
    normalised: dict[str, int] = {}
    for key, val in timeouts.items():
        if isinstance(val, bool) or not isinstance(val, int) or val < 0:
            raise ValueError(f"Timeout {key!r} must be a non-negative integer in milliseconds.")
        normalised[str(key)] = val
    return normalised


def _normalise_settings(
    settings: dict[str, Any] | None,
    wait_for_idle_timeout_ms: int | None,
) -> dict[str, Any] | None:
    merged: dict[str, Any] = {}
    if settings is not None:
        if not isinstance(settings, dict):
            raise TypeError("settings must be a dictionary of Appium settings.")
        merged.update(settings)
    if wait_for_idle_timeout_ms is not None:
        if (
            isinstance(wait_for_idle_timeout_ms, bool)
            or not isinstance(wait_for_idle_timeout_ms, int)
            or wait_for_idle_timeout_ms < 0
        ):
            raise ValueError("wait_for_idle_timeout_ms must be a non-negative integer.")
        merged["waitForIdleTimeout"] = wait_for_idle_timeout_ms
    return merged or None


@dataclass
class SessionRecord:
    """Metadata for a live cached or externally attached Appium session."""

    lease_key: tuple[str, str, str]
    device_serial: str
    server_url: str
    reservation_owner: str
    environment_epoch_id: str
    session_id: str
    session_id_hash: str
    capabilities: dict[str, Any] = field(default_factory=dict)
    owned: bool = True
    created_monotonic: float = 0.0
    applied_timeouts: dict[str, int] | None = None
    applied_settings: dict[str, Any] | None = None
    use_count: int = 0

    def public_summary(self) -> dict[str, Any]:
        """Return a non-secret snapshot suitable for telemetry and diagnostics."""
        return {
            "device_serial": self.device_serial,
            "server_url": self.server_url,
            "reservation_owner": self.reservation_owner,
            "environment_epoch_id": self.environment_epoch_id,
            "session_id_hash": self.session_id_hash,
            "owned": self.owned,
            "use_count": self.use_count,
            "applied_timeouts": dict(self.applied_timeouts) if self.applied_timeouts is not None else None,
            "applied_settings": dict(self.applied_settings) if self.applied_settings is not None else None,
        }


@dataclass
class SessionActionResult:
    """Result and granular phase timings returned by :meth:`execute_action`."""

    value: Any
    timing: dict[str, Any]
    session_id_hash: str
    session_reused: bool
    session_recovered: bool
    recovery_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialise metadata and timing fields without exposing raw session IDs."""
        return {
            "value": self.value,
            "timing": dict(self.timing),
            "session_id_hash": self.session_id_hash,
            "session_reused": self.session_reused,
            "session_recovered": self.session_recovered,
            "recovery_reason": self.recovery_reason,
        }


class PersistentAppiumSessionManager:
    """Manage reusable, lease-isolated W3C/Appium sessions cleanly and safely."""

    def __init__(
        self,
        *,
        transport: TransportCallable | None = None,
        request_timeout_s: float = 30.0,
        wait_for_idle_timeout_ms: int | None = None,
        default_timeouts: dict[str, int] | None = None,
        default_settings: dict[str, Any] | None = None,
    ) -> None:
        if request_timeout_s <= 0:
            raise ValueError("request_timeout_s must be positive.")
        self._transport: TransportCallable = transport if transport is not None else _default_urllib_transport
        self._request_timeout_s = float(request_timeout_s)
        self._default_wait_for_idle_timeout_ms = wait_for_idle_timeout_ms
        self._default_timeouts = _normalise_timeouts(default_timeouts)
        self._default_settings = _normalise_settings(default_settings, wait_for_idle_timeout_ms)
        self._lock = threading.RLock()
        self._lease_locks: dict[tuple[str, str, str], threading.Lock] = {}
        self._sessions: dict[tuple[str, str, str], SessionRecord] = {}
        self._closed = False
        self._stats = {
            "sessions_created": 0,
            "sessions_reused": 0,
            "sessions_recovered": 0,
            "sessions_closed": 0,
            "external_sessions_skipped": 0,
            "epoch_rotations": 0,
            "redundant_timeouts_skipped": 0,
            "redundant_settings_skipped": 0,
        }

    def __enter__(self) -> PersistentAppiumSessionManager:
        return self

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        self.close_all()

    @staticmethod
    def make_lease_key(device_serial: str, server_url: str, reservation_owner: str) -> tuple[str, str, str]:
        """Build the canonical lease key enforcing device, server, and owner isolation."""
        serial = str(device_serial or "").strip()
        owner = str(reservation_owner or "").strip()
        if not serial:
            raise ValueError("device_serial must not be empty.")
        if not owner:
            raise ValueError("reservation_owner must not be empty.")
        return (serial, normalise_server_url(server_url), owner)

    def _get_lease_lock(self, lease_key: tuple[str, str, str]) -> threading.Lock:
        with self._lock:
            lock = self._lease_locks.get(lease_key)
            if lock is None:
                lock = threading.Lock()
                self._lease_locks[lease_key] = lock
            return lock

    def _call(
        self,
        method: str,
        url: str,
        body: dict[str, Any] | None = None,
        *,
        timeout_s: float | None = None,
    ) -> TransportResponse:
        eff_timeout = self._request_timeout_s if timeout_s is None else float(timeout_s)
        try:
            raw = self._transport(method.upper(), url, body, eff_timeout)
        except Exception as exc:
            stale, reason = is_stale_session_error(exc=exc)
            if stale:
                raise StaleAppiumSessionError(
                    f"Appium session transport failed ({reason}): {exc}",
                    reason=reason,
                ) from exc
            raise
        return _normalise_transport_result(raw)

    def _check_guards(
        self,
        cancel_check: CancelCheck | None = None,
        interruption_check: CancelCheck | None = None,
    ) -> None:
        if cancel_check is not None:
            cancel_check()
        if interruption_check is not None:
            interruption_check()

    def verify_lease_reuse(
        self,
        session: SessionRecord,
        *,
        device_serial: str,
        server_url: str,
        reservation_owner: str,
        environment_epoch_id: str,
    ) -> None:
        """Refuse reuse if device, server URL, reservation owner, or epoch differ."""
        target_key = self.make_lease_key(device_serial, server_url, reservation_owner)
        target_epoch = str(environment_epoch_id or "default").strip() or "default"
        if session.lease_key != target_key:
            raise LeaseIsolationError(
                "Refused cross-lease Appium session reuse across device, server URL, or reservation owner."
            )
        if session.environment_epoch_id != target_epoch:
            raise LeaseIsolationError(
                "Refused cross-epoch Appium session reuse; environment_epoch_id changed."
            )

    def _assert_external_id_isolated(
        self,
        session_id: str,
        lease_key: tuple[str, str, str],
        epoch_id: str,
    ) -> None:
        with self._lock:
            for existing_key, existing in self._sessions.items():
                if existing.session_id == session_id:
                    if existing_key != lease_key or existing.environment_epoch_id != epoch_id:
                        raise LeaseIsolationError(
                            "Refused attaching an Appium session ID already bound to a different lease or epoch."
                        )

    def attach_external_session(
        self,
        *,
        device_serial: str,
        server_url: str,
        reservation_owner: str,
        session_id: str,
        capabilities: dict[str, Any] | None = None,
        environment_epoch_id: str = "default",
    ) -> SessionRecord:
        """Register an externally created session as unowned (never closed on shutdown)."""
        lease_key = self.make_lease_key(device_serial, server_url, reservation_owner)
        epoch_id = str(environment_epoch_id or "default").strip() or "default"
        sid = str(session_id or "").strip()
        if not sid:
            raise ValueError("session_id must not be empty.")
        self._assert_external_id_isolated(sid, lease_key, epoch_id)
        record = SessionRecord(
            lease_key=lease_key,
            device_serial=lease_key[0],
            server_url=lease_key[1],
            reservation_owner=lease_key[2],
            environment_epoch_id=epoch_id,
            session_id=sid,
            session_id_hash=hash_session_id(sid),
            capabilities=dict(capabilities or {}),
            owned=False,
            created_monotonic=time.monotonic(),
        )
        with self._lock:
            self._sessions[lease_key] = record
        return record

    def _delete_owned_session(self, record: SessionRecord) -> tuple[dict[str, Any], float]:
        t0 = time.perf_counter()
        if not record.owned:
            with self._lock:
                self._stats["external_sessions_skipped"] += 1
            return {
                "lease_key": record.lease_key,
                "session_id_hash": record.session_id_hash,
                "owned": False,
                "status": "skipped_external_session",
                "deleted": False,
            }, 0.0
        url = f"{record.server_url}/session/{quote(record.session_id, safe='')}"
        status = "deleted"
        deleted = False
        try:
            code, payload = self._call("DELETE", url)
            if 200 <= code < 300:
                deleted = True
            else:
                stale, reason = is_stale_session_error(code, payload)
                if stale:
                    status = f"already_closed:{reason}"
                    deleted = True
                else:
                    status = f"delete_http_{code}"
        except StaleAppiumSessionError as err:
            status = f"already_closed:{err.reason}"
            deleted = True
        except Exception as exc:
            status = f"delete_error:{type(exc).__name__}"
        elapsed_ms = max(0.0, (time.perf_counter() - t0) * 1000.0)
        with self._lock:
            self._stats["sessions_closed"] += 1
        return {
            "lease_key": record.lease_key,
            "session_id_hash": record.session_id_hash,
            "owned": True,
            "status": status,
            "deleted": deleted,
            "cleanup_ms": elapsed_ms,
        }, elapsed_ms

    def _create_session(
        self,
        lease_key: tuple[str, str, str],
        epoch_id: str,
        capabilities: dict[str, Any] | None,
    ) -> tuple[SessionRecord, float]:
        device_serial, server_url, owner = lease_key
        caps_match = dict(capabilities or {})
        caps_match.setdefault("platformName", "Android")
        caps_match.setdefault("appium:udid", device_serial)
        caps_match.setdefault("appium:deviceName", device_serial)
        body = {"capabilities": {"alwaysMatch": caps_match}}
        t0 = time.perf_counter()
        code, payload = self._call("POST", f"{server_url}/session", body)
        elapsed_ms = max(0.0, (time.perf_counter() - t0) * 1000.0)
        if not (200 <= code < 300):
            err, msg = _extract_error_fields(payload)
            raise AppiumSessionError(
                f"Failed to create Appium session (HTTP {code}): {msg or err or 'unknown error'}",
                status_code=code,
                webdriver_error=err,
                payload=payload,
            )
        sid = _extract_session_id(payload)
        if not sid:
            raise AppiumSessionError(
                "Appium newSession response did not include a sessionId.",
                status_code=code,
                payload=payload,
            )
        returned_caps = _extract_capabilities(payload)
        record = SessionRecord(
            lease_key=lease_key,
            device_serial=device_serial,
            server_url=server_url,
            reservation_owner=owner,
            environment_epoch_id=epoch_id,
            session_id=sid,
            session_id_hash=hash_session_id(sid),
            capabilities=returned_caps or caps_match,
            owned=True,
            created_monotonic=time.monotonic(),
        )
        with self._lock:
            self._sessions[lease_key] = record
            self._stats["sessions_created"] += 1
        return record, elapsed_ms

    def _apply_timeouts_if_needed(
        self,
        record: SessionRecord,
        timeouts: dict[str, int] | None,
    ) -> tuple[float, bool]:
        if timeouts is None:
            return 0.0, False
        if record.applied_timeouts == timeouts:
            with self._lock:
                self._stats["redundant_timeouts_skipped"] += 1
            return 0.0, False
        t0 = time.perf_counter()
        self.request_session(record, "POST", "/timeouts", dict(timeouts))
        elapsed_ms = max(0.0, (time.perf_counter() - t0) * 1000.0)
        record.applied_timeouts = dict(timeouts)
        return elapsed_ms, True

    def _apply_settings_if_needed(
        self,
        record: SessionRecord,
        settings: dict[str, Any] | None,
    ) -> tuple[float, bool]:
        if settings is None:
            return 0.0, False
        if record.applied_settings == settings:
            with self._lock:
                self._stats["redundant_settings_skipped"] += 1
            return 0.0, False
        t0 = time.perf_counter()
        self.request_session(record, "POST", "/appium/settings", {"settings": dict(settings)})
        elapsed_ms = max(0.0, (time.perf_counter() - t0) * 1000.0)
        record.applied_settings = dict(settings)
        return elapsed_ms, True

    def _resolve_desired_timeouts(self, timeouts: dict[str, int] | None) -> dict[str, int] | None:
        if timeouts is None:
            return dict(self._default_timeouts) if self._default_timeouts is not None else None
        return _normalise_timeouts(timeouts)

    def _resolve_desired_settings(
        self,
        settings: dict[str, Any] | None,
        wait_for_idle_timeout_ms: int | None,
    ) -> dict[str, Any] | None:
        if settings is None and wait_for_idle_timeout_ms is None:
            return dict(self._default_settings) if self._default_settings is not None else None
        base = dict(self._default_settings or {})
        if settings is not None:
            base.update(settings)
        eff_idle = (
            self._default_wait_for_idle_timeout_ms
            if wait_for_idle_timeout_ms is None
            else wait_for_idle_timeout_ms
        )
        return _normalise_settings(base or None, eff_idle)

    def _prepare_session_locked(
        self,
        *,
        lease_key: tuple[str, str, str],
        epoch_id: str,
        capabilities: dict[str, Any] | None,
        timeouts: dict[str, int] | None,
        settings: dict[str, Any] | None,
        external_session_id: str | None,
        force_new: bool,
    ) -> tuple[SessionRecord, dict[str, Any]]:
        cleanup_ms = 0.0
        new_session_ms = 0.0
        epoch_rotated = False
        session_reused = False

        with self._lock:
            if self._closed:
                raise AppiumSessionError("PersistentAppiumSessionManager is closed.")
            existing = self._sessions.get(lease_key)

        if external_session_id is not None and not force_new:
            ext_sid = str(external_session_id).strip()
            self._assert_external_id_isolated(ext_sid, lease_key, epoch_id)
            if existing is not None and existing.session_id == ext_sid and existing.environment_epoch_id == epoch_id:
                record = existing
                session_reused = True
            else:
                if existing is not None:
                    with self._lock:
                        self._sessions.pop(lease_key, None)
                    _, c_ms = self._delete_owned_session(existing)
                    cleanup_ms += c_ms
                record = self.attach_external_session(
                    device_serial=lease_key[0],
                    server_url=lease_key[1],
                    reservation_owner=lease_key[2],
                    session_id=ext_sid,
                    capabilities=capabilities,
                    environment_epoch_id=epoch_id,
                )
                session_reused = True
        elif existing is not None and not force_new and existing.environment_epoch_id == epoch_id:
            record = existing
            session_reused = True
        else:
            if existing is not None:
                if existing.environment_epoch_id != epoch_id:
                    epoch_rotated = True
                    with self._lock:
                        self._stats["epoch_rotations"] += 1
                with self._lock:
                    self._sessions.pop(lease_key, None)
                _, c_ms = self._delete_owned_session(existing)
                cleanup_ms += c_ms
            record, new_session_ms = self._create_session(lease_key, epoch_id, capabilities)

        if session_reused:
            with self._lock:
                self._stats["sessions_reused"] += 1

        set_timeouts_ms, timeouts_applied = self._apply_timeouts_if_needed(record, timeouts)
        settings_ms, settings_applied = self._apply_settings_if_needed(record, settings)
        record.use_count += 1
        meta = {
            "session_reused": session_reused,
            "new_session_ms": new_session_ms,
            "set_timeouts_ms": set_timeouts_ms,
            "settings_ms": settings_ms,
            "cleanup_ms": cleanup_ms,
            "timeouts_applied": timeouts_applied,
            "settings_applied": settings_applied,
            "epoch_rotated": epoch_rotated,
        }
        return record, meta

    def request_session(
        self,
        session: SessionRecord,
        method: str,
        suffix: str = "",
        body: dict[str, Any] | None = None,
        *,
        timeout_s: float | None = None,
    ) -> dict[str, Any]:
        """Send a W3C/Appium command bound to ``session`` and classify stale errors."""
        rel = str(suffix or "")
        if rel and not rel.startswith("/"):
            rel = "/" + rel
        url = f"{session.server_url}/session/{quote(session.session_id, safe='')}{rel}"
        code, payload = self._call(method, url, body, timeout_s=timeout_s)
        stale, reason = is_stale_session_error(code, payload)
        if stale:
            err, msg = _extract_error_fields(payload)
            raise StaleAppiumSessionError(
                f"Appium session is stale ({reason}, HTTP {code}): {msg or err or 'session unavailable'}",
                reason=reason,
                status_code=code,
                webdriver_error=err,
                payload=payload,
            )
        if not (200 <= code < 300):
            err, msg = _extract_error_fields(payload)
            raise AppiumSessionError(
                f"Appium command {method.upper()} {rel or '/'} failed (HTTP {code}): {msg or err or 'command error'}",
                status_code=code,
                webdriver_error=err,
                payload=payload,
            )
        return payload

    def acquire_session(
        self,
        *,
        device_serial: str,
        server_url: str,
        reservation_owner: str,
        capabilities: dict[str, Any] | None = None,
        environment_epoch_id: str = "default",
        timeouts: dict[str, int] | None = None,
        settings: dict[str, Any] | None = None,
        wait_for_idle_timeout_ms: int | None = None,
        external_session_id: str | None = None,
        cancel_check: CancelCheck | None = None,
        interruption_check: CancelCheck | None = None,
    ) -> tuple[SessionRecord, dict[str, Any]]:
        """Acquire a live lease-isolated session, reusing or rotating epochs cleanly."""
        lease_key = self.make_lease_key(device_serial, server_url, reservation_owner)
        epoch_id = str(environment_epoch_id or "default").strip() or "default"
        eff_timeouts = self._resolve_desired_timeouts(timeouts)
        eff_settings = self._resolve_desired_settings(settings, wait_for_idle_timeout_ms)
        self._check_guards(cancel_check, interruption_check)

        lease_lock = self._get_lease_lock(lease_key)
        with lease_lock:
            self._check_guards(cancel_check, interruption_check)
            t0 = time.perf_counter()
            record, meta = self._prepare_session_locked(
                lease_key=lease_key,
                epoch_id=epoch_id,
                capabilities=capabilities,
                timeouts=eff_timeouts,
                settings=eff_settings,
                external_session_id=external_session_id,
                force_new=False,
            )
            total_ms = max(0.0, (time.perf_counter() - t0) * 1000.0)
            timing = {
                "session_reused": meta["session_reused"],
                "new_session_ms": meta["new_session_ms"],
                "set_timeouts_ms": meta["set_timeouts_ms"],
                "settings_ms": meta["settings_ms"],
                "action_ms": 0.0,
                "cleanup_ms": meta["cleanup_ms"],
                "total_ms": total_ms,
                "session_id_hash": record.session_id_hash,
                "session_recovered": False,
                "recovery_reason": "",
                "epoch_rotated": meta["epoch_rotated"],
                "timeouts_applied": meta["timeouts_applied"],
                "settings_applied": meta["settings_applied"],
                "device_serial": record.device_serial,
                "server_url": record.server_url,
                "reservation_owner": record.reservation_owner,
                "environment_epoch_id": record.environment_epoch_id,
                "wait_for_idle_timeout_ms": (eff_settings or {}).get("waitForIdleTimeout"),
            }
            return record, timing

    def execute_action(
        self,
        *,
        device_serial: str,
        server_url: str,
        reservation_owner: str,
        action_fn: Callable[[SessionRecord], Any],
        capabilities: dict[str, Any] | None = None,
        environment_epoch_id: str = "default",
        timeouts: dict[str, int] | None = None,
        settings: dict[str, Any] | None = None,
        wait_for_idle_timeout_ms: int | None = None,
        external_session_id: str | None = None,
        cancel_check: CancelCheck | None = None,
        interruption_check: CancelCheck | None = None,
    ) -> SessionActionResult:
        """Execute ``action_fn(session)`` with reuse, single stale recovery, and timings."""
        lease_key = self.make_lease_key(device_serial, server_url, reservation_owner)
        epoch_id = str(environment_epoch_id or "default").strip() or "default"
        eff_timeouts = self._resolve_desired_timeouts(timeouts)
        eff_settings = self._resolve_desired_settings(settings, wait_for_idle_timeout_ms)
        self._check_guards(cancel_check, interruption_check)

        lease_lock = self._get_lease_lock(lease_key)
        with lease_lock:
            self._check_guards(cancel_check, interruption_check)
            total_t0 = time.perf_counter()
            new_session_ms = 0.0
            set_timeouts_ms = 0.0
            settings_ms = 0.0
            cleanup_ms = 0.0
            action_ms = 0.0
            session_reused = False
            session_recovered = False
            recovery_reason = ""
            epoch_rotated = False
            timeouts_applied = False
            settings_applied = False

            record: SessionRecord | None = None
            for attempt in range(2):
                force_new = attempt == 1
                self._check_guards(cancel_check, interruption_check)
                try:
                    record, meta = self._prepare_session_locked(
                        lease_key=lease_key,
                        epoch_id=epoch_id,
                        capabilities=capabilities,
                        timeouts=eff_timeouts,
                        settings=eff_settings,
                        external_session_id=(None if force_new else external_session_id),
                        force_new=force_new,
                    )
                    if attempt == 0:
                        session_reused = meta["session_reused"]
                    new_session_ms += meta["new_session_ms"]
                    set_timeouts_ms += meta["set_timeouts_ms"]
                    settings_ms += meta["settings_ms"]
                    cleanup_ms += meta["cleanup_ms"]
                    epoch_rotated = epoch_rotated or meta["epoch_rotated"]
                    timeouts_applied = timeouts_applied or meta["timeouts_applied"]
                    settings_applied = settings_applied or meta["settings_applied"]

                    self._check_guards(cancel_check, interruption_check)
                    act_t0 = time.perf_counter()
                    try:
                        value = action_fn(record)
                    finally:
                        action_ms += max(0.0, (time.perf_counter() - act_t0) * 1000.0)
                    total_ms = max(0.0, (time.perf_counter() - total_t0) * 1000.0)
                    timing = {
                        "session_reused": session_reused,
                        "new_session_ms": new_session_ms,
                        "set_timeouts_ms": set_timeouts_ms,
                        "settings_ms": settings_ms,
                        "action_ms": action_ms,
                        "cleanup_ms": cleanup_ms,
                        "total_ms": total_ms,
                        "session_id_hash": record.session_id_hash,
                        "session_recovered": session_recovered,
                        "recovery_reason": recovery_reason,
                        "epoch_rotated": epoch_rotated,
                        "timeouts_applied": timeouts_applied,
                        "settings_applied": settings_applied,
                        "device_serial": record.device_serial,
                        "server_url": record.server_url,
                        "reservation_owner": record.reservation_owner,
                        "environment_epoch_id": record.environment_epoch_id,
                        "wait_for_idle_timeout_ms": (eff_settings or {}).get("waitForIdleTimeout"),
                    }
                    return SessionActionResult(
                        value=value,
                        timing=timing,
                        session_id_hash=record.session_id_hash,
                        session_reused=session_reused,
                        session_recovered=session_recovered,
                        recovery_reason=recovery_reason,
                    )
                except StaleAppiumSessionError as err:
                    # Drop the dead cached session before deciding whether one recovery is allowed.
                    with self._lock:
                        dead = self._sessions.pop(lease_key, None)
                    if dead is not None and dead.owned:
                        # Avoid blocking recovery with a slow cleanup call if already dead.
                        _, c_ms = self._delete_owned_session(dead)
                        cleanup_ms += c_ms
                    elif dead is not None and not dead.owned:
                        with self._lock:
                            self._stats["external_sessions_skipped"] += 1
                    if attempt == 0:
                        session_recovered = True
                        recovery_reason = err.reason or "invalid_session_id"
                        with self._lock:
                            self._stats["sessions_recovered"] += 1
                        continue
                    raise

            raise AppiumSessionError("Unexpected session execution termination.")

    def close_lease(
        self,
        *,
        device_serial: str,
        server_url: str,
        reservation_owner: str,
    ) -> dict[str, Any]:
        """Close the owned session bound to a single lease (external sessions untouched)."""
        lease_key = self.make_lease_key(device_serial, server_url, reservation_owner)
        lease_lock = self._get_lease_lock(lease_key)
        with lease_lock:
            with self._lock:
                record = self._sessions.pop(lease_key, None)
            if record is None:
                return {"lease_key": lease_key, "status": "no_active_session", "deleted": False}
            summary, _ = self._delete_owned_session(record)
            return summary

    def close_all(self) -> list[dict[str, Any]]:
        """Tear down every owned session cleanly without closing external sessions."""
        with self._lock:
            self._closed = True
            records = list(self._sessions.values())
            self._sessions.clear()
        results: list[dict[str, Any]] = []
        for record in records:
            summary, _ = self._delete_owned_session(record)
            results.append(summary)
        return results

    def active_sessions(self) -> list[dict[str, Any]]:
        """Return non-secret summaries of currently cached sessions."""
        with self._lock:
            return [rec.public_summary() for rec in self._sessions.values()]

    def stats(self) -> dict[str, int]:
        """Return cumulative session lifecycle counters."""
        with self._lock:
            return dict(self._stats)
