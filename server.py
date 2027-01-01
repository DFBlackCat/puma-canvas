"""Local HTTP entry point for PUMA Canvas."""

import argparse
import errno
import gzip
import hashlib
import hmac
import html as html_mod
import io
import json
import logging
import os
import re
import secrets
import signal
import sqlite3
import subprocess
import sys
import threading
import webbrowser
from contextlib import ExitStack, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import metadata
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

_PROJECT_ROOT = str(Path(__file__).resolve().parent)
if not sys.path or sys.path[0] != _PROJECT_ROOT:
    while _PROJECT_ROOT in sys.path:
        sys.path.remove(_PROJECT_ROOT)
    sys.path.insert(0, _PROJECT_ROOT)

import action_catalog
import compatibility_execution
import check_package
import blueprints
import export
import farm_domain
import integration_hub
import journal_query
import journal_store
import location_provider
import presentation_catalog
import puma_canvas
from puma_canvas.app_artwork import read_asset as read_app_artwork
from puma_canvas import farm_routes
from puma_canvas import farm_service
from puma_canvas import library_service
from puma_canvas import synthetic_studio
from puma_canvas import timezones as canvas_tz

import preview_seed
import scenario_engine
import session_recorder
import trial_queue
import upstream_updates
import workbench as wb

_LOG = logging.getLogger(__name__)
TOKEN = secrets.token_urlsafe(32)
_LOCAL_PATH_RE = re.compile(
    r"(?:[A-Za-z]:\\(?:[^\\/:*?\"<>|\r\n]+\\)*[^\\/:*?\"<>|\r\n]*|\\\\[A-Za-z0-9._-]+\\[^\s:'\"]+|/(?:Users|home|var|etc|tmp|private|opt|root|Volumes|Applications)/[^\s:'\"]+)"
)


def _public_error_message(err: BaseException) -> str:
    """Return a concise client-facing error message without raw local paths or tracebacks."""
    if isinstance(err, OSError) and not isinstance(err, PermissionError):
        msg = err.strerror or "A local file or device operation failed."
    elif isinstance(err, subprocess.SubprocessError):
        msg = "A local helper command failed."
    else:
        msg = str(err) or type(err).__name__
    if "Traceback (most recent call last):" in msg:
        msg = msg.splitlines()[-1].strip() or "The request could not be completed."
    msg = _LOCAL_PATH_RE.sub("[local path]", msg)
    return msg[:600]
STATIC = wb.PROJECT / "ui"
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; "
       "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")

SOFT_SOUND_NAME = re.compile(r"[a-z0-9-]{1,48}\.(?:mp3|ogg)")
DEVICE_SVG_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}\.svg")
GTL_LOG_NAMES = frozenset({"puma_gtl.log", "puma_native_gtl.log"})
CAPTURE_MAX_BYTES = 24 * 1024 * 1024
UPLOAD_DATASET_MAX_BODY_BYTES = 140 * 1024 * 1024
_CAPTURE_URL_RE = re.compile(r"^/api/capture/([A-Za-z0-9_-]+)/(\d+)$")
_CAPTURE_SNIPPET_SUFFIXES = frozenset({".log", ".txt", ".xml", ".json", ".jsonl", ".csv", ".gtl"})
_RESULTS_FALLBACK_MAX_BYTES = 2 * 1024 * 1024

_COMPRESSIBLE_PREFIXES = ("text/",)
_COMPRESSIBLE_EXACT = frozenset({
    "application/json",
    "application/javascript",
    "text/javascript",
    "image/svg+xml",
    "application/xml",
})
_GZIP_MIN_BYTES = 256
_STATIC_CACHE: dict[Path, dict] = {}
_STATIC_CACHE_LOCK = threading.Lock()
_LAZY_ASSET_ROUTES = (
    "/vendor/leaflet/leaflet.js",
    "/vendor/leaflet/leaflet.css",
    "/farm/farm.css",
    "/library/library.css",
    "/home/home.css",
    "/journal/tokens.css",
)
_HTML_ROUTES = frozenset({"/", "/help.html", "/help"})


def _accepts_gzip(header: str) -> bool:
    """Return True when gzip (or a wildcard) is acceptable with q > 0."""
    gzip_q: float | None = None
    star_q: float | None = None
    for item in (header or "").split(","):
        token = item.strip()
        if not token:
            continue
        name, _, params = token.partition(";")
        name = name.strip().lower()
        if name not in {"gzip", "*"}:
            continue
        q = 1.0
        for param in params.split(";"):
            key, _, value = param.partition("=")
            if key.strip().lower() == "q":
                try:
                    q = float(value.strip())
                except ValueError:
                    q = 0.0
        if name == "gzip":
            gzip_q = q if gzip_q is None else max(gzip_q, q)
        else:
            star_q = q if star_q is None else max(star_q, q)
    if gzip_q is not None:
        return gzip_q > 0
    return star_q is not None and star_q > 0


def _is_compressible(media: str) -> bool:
    base = media.split(";", 1)[0].strip().lower()
    return base.startswith(_COMPRESSIBLE_PREFIXES) or base in _COMPRESSIBLE_EXACT


def _read_static_cached(file_path: Path, media: str) -> dict:
    """Cache raw bytes, hashes, and precompressed payload keyed by path and media."""
    stat = file_path.stat()
    signature = (stat.st_mtime_ns, stat.st_size)
    with _STATIC_CACHE_LOCK:
        entry = _STATIC_CACHE.get(file_path)
        if entry and entry["signature"] == signature and entry["media"] == media:
            return entry
    raw = file_path.read_bytes()
    sha1 = hashlib.sha1(raw).hexdigest()
    gzip_bytes = None
    if _is_compressible(media) and len(raw) >= _GZIP_MIN_BYTES:
        gzip_bytes = gzip.compress(raw, compresslevel=6)
    entry = {
        "signature": signature,
        "media": media,
        "raw": raw,
        "sha1": sha1,
        "hash10": sha1[:10],
        "etag": f'"{sha1[:16]}"',
        "gzip": gzip_bytes,
    }
    with _STATIC_CACHE_LOCK:
        _STATIC_CACHE[file_path] = entry
    return entry


def _etag_matches(if_none_match: str, etag: str) -> bool:
    """Match If-None-Match against an ETag per RFC 9110 section 8.8.3.2."""
    header = (if_none_match or "").strip()
    if not header:
        return False
    if header == "*":
        return True
    target = etag[2:] if etag.startswith("W/") else etag
    for tag in header.split(","):
        candidate = tag.strip()
        if not candidate:
            continue
        if candidate == "*":
            return True
        if candidate.startswith("W/"):
            candidate = candidate[2:]
        if candidate == target:
            return True
    return False


def _static_cache_control(query: dict, hash10: str) -> str:
    if str(query.get("v") or "") == hash10:
        return "private, max-age=31536000, immutable"
    return "private, no-cache"


def _build_asset_version_map() -> tuple[dict[str, str], str]:
    """Map each non-HTML static route to a content hash and derive a combined signature."""
    versions: dict[str, str] = {}
    for route, (filename, media) in SERVE.items():
        if route in _HTML_ROUTES:
            continue
        file_path = STATIC / filename
        if not file_path.is_file():
            continue
        versions[route] = _read_static_cached(file_path, media)["hash10"]
    digest = hashlib.sha1(
        "\n".join(f"{route}={versions[route]}" for route in sorted(versions)).encode("utf-8")
    ).hexdigest()[:16]
    return versions, digest


def _version_html_urls(html: str, versions: dict[str, str]) -> str:
    for route, version in versions.items():
        for attribute in ("href", "src"):
            html = html.replace(f'{attribute}="{route}"', f'{attribute}="{route}?v={version}"')
    return html


SERVE = {
    "/": ("canvas.html", "text/html"),
    "/help.html": ("help.html", "text/html"),
    "/help": ("help.html", "text/html"),
    "/design-tokens.css": ("design-tokens.css", "text/css"),
    "/canvas.css": ("canvas.css", "text/css"),
    "/concept-shell.css": ("concept-shell.css", "text/css"),
    "/canvas.js": ("canvas.js", "text/javascript"),
    "/modules/phone-roles.js": ("modules/phone-roles.js", "text/javascript"),
    "/modules/text.js": ("modules/text.js", "text/javascript"),
    "/modules/blueprint-library.js": ("modules/blueprint-library.js", "text/javascript"),
    "/modules/blueprint-glyph.js": ("modules/blueprint-glyph.js", "text/javascript"),
    "/modules/node-draft-and-variables.js": ("modules/node-draft-and-variables.js", "text/javascript"),
    "/modules/node-editor.js": ("modules/node-editor.js", "text/javascript"),
    "/modules/board-interactions.js": ("modules/board-interactions.js", "text/javascript"),
    "/modules/execution-diagnostics.js": ("modules/execution-diagnostics.js", "text/javascript"),
    "/modules/toolbar-interactions.js": ("modules/toolbar-interactions.js", "text/javascript"),
    "/modules/dialog-interactions.js": ("modules/dialog-interactions.js", "text/javascript"),
    "/modules/inventory-interactions.js": ("modules/inventory-interactions.js", "text/javascript"),
    "/modules/node-editor-interactions.js": ("modules/node-editor-interactions.js", "text/javascript"),
    "/modules/device-workspace-actions.js": ("modules/device-workspace-actions.js", "text/javascript"),
    "/modules/device-workspace.js": ("modules/device-workspace.js", "text/javascript"),
    "/modules/action-catalogue.js": ("modules/action-catalogue.js", "text/javascript"),
    "/modules/plan-authoring.js": ("modules/plan-authoring.js", "text/javascript"),
    "/modules/verify-workspace.js": ("modules/verify-workspace.js", "text/javascript"),
    "/modules/run-status.js": ("modules/run-status.js", "text/javascript"),
    "/modules/run-overlay.js": ("modules/run-overlay.js", "text/javascript"),
    "/modules/run-controls.js": ("modules/run-controls.js", "text/javascript"),
    "/modules/run-review.js": ("modules/run-review.js", "text/javascript"),
    "/modules/run-history.js": ("modules/run-history.js", "text/javascript"),
    "/modules/run-inspector.js": ("modules/run-inspector.js", "text/javascript"),
    "/modules/graph-renderer.js": ("modules/graph-renderer.js", "text/javascript"),
    "/modules/recorder-controls.js": ("modules/recorder-controls.js", "text/javascript"),
    "/modules/recorder-panel.js": ("modules/recorder-panel.js", "text/javascript"),
    "/modules/recording-clock.js": ("modules/recording-clock.js", "text/javascript"),
    "/modules/workbench-settings.js": ("modules/workbench-settings.js", "text/javascript"),
    "/modules/settings-dock.js": ("modules/settings-dock.js", "text/javascript"),
    "/modules/readiness-panel.js": ("modules/readiness-panel.js", "text/javascript"),
    "/modules/trace-inspector.js": ("modules/trace-inspector.js", "text/javascript"),
    "/modules/prepared-file-chain.js": ("modules/prepared-file-chain.js", "text/javascript"),
    "/modules/manual-activity.js": ("modules/manual-activity.js", "text/javascript"),
    "/modules/observer-panel.js": ("modules/observer-panel.js", "text/javascript"),
    "/modules/intervention-panel.js": ("modules/intervention-panel.js", "text/javascript"),
    "/modules/synthetic-drawer.js": ("modules/synthetic-drawer.js", "text/javascript"),
    "/intervention.css": ("intervention.css", "text/css"),
    "/modules/journal-workspace.js": ("modules/journal-workspace.js", "text/javascript"),
    "/modules/journal-where.js": ("modules/journal-where.js", "text/javascript"),
    "/modules/journal-evidence.js": ("modules/journal-evidence.js", "text/javascript"),
    "/modules/farm-workspace.js": ("modules/farm-workspace.js", "text/javascript"),
    "/modules/library-workspace.js": ("modules/library-workspace.js", "text/javascript"),
    "/modules/home-launchpad.js": ("modules/home-launchpad.js", "text/javascript"),
    "/home/home.css": ("home/home.css", "text/css"),
    "/farm/farm.css": ("farm/farm.css", "text/css"),
    "/library/library.css": ("library/library.css", "text/css"),
    "/journal/tokens.css": ("journal/tokens.css", "text/css"),
    "/journal/journal-ui-contract.json": ("journal/journal-ui-contract.json", "application/json"),
    "/journal/shell.js": ("journal/shell.js", "text/javascript"),
    "/journal/toolbar.js": ("journal/toolbar.js", "text/javascript"),
    "/journal/grid.js": ("journal/grid.js", "text/javascript"),
    "/journal/row.js": ("journal/row.js", "text/javascript"),
    "/journal/batch-bar.js": ("journal/batch-bar.js", "text/javascript"),
    "/journal/session-tree.js": ("journal/session-tree.js", "text/javascript"),
    "/journal/session-bind.js": ("journal/session-bind.js", "text/javascript"),
    "/journal/hover-peek.js": ("journal/hover-peek.js", "text/javascript"),
    "/journal/lightbox.js": ("journal/lightbox.js", "text/javascript"),
    "/journal/inspector.js": ("journal/inspector.js", "text/javascript"),
    "/journal/shortcuts.js": ("journal/shortcuts.js", "text/javascript"),
    "/journal/quick-record.js": ("journal/quick-record.js", "text/javascript"),
    "/modules/package-inspector.js": ("modules/package-inspector.js", "text/javascript"),
    "/modules/app-colors.js": ("modules/app-colors.js", "text/javascript"),
    "/modules/plan-sequence.js": ("modules/plan-sequence.js", "text/javascript"),
    "/upstream-updates.js": ("upstream-updates.js", "text/javascript"),
    "/pickers.js": ("pickers.js", "text/javascript"),
    "/uisfx-soft.js": ("uisfx-soft.js", "text/javascript"),
    "/vendor/leaflet/leaflet.js": ("vendor/leaflet/leaflet.js", "text/javascript"),
    "/vendor/leaflet/leaflet.css": ("vendor/leaflet/leaflet.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
    "/components.js": ("components.js", "text/javascript"),
    "/icons.js": ("icons.js", "text/javascript"),
    "/views-devices.js": ("views-devices.js", "text/javascript"),
    "/views-automation.js": ("views-automation.js", "text/javascript"),
    "/puma-classic.css": ("puma-classic.css", "text/css"),
    "/styles.css": ("puma-classic.css", "text/css"),
    "/classic.css": ("puma-classic.css", "text/css"),
    "/assets/mascot.png": ("assets/mascot.png", "image/png"),
    "/assets/home-mark.png": ("assets/home-mark.png", "image/png"),
    "/assets/library-mark.png": ("assets/library-mark.png", "image/png"),
    "/assets/canvas-mark.png": ("assets/canvas-mark.png", "image/png"),
    "/assets/journal-mark.png": ("assets/journal-mark.png", "image/png"),
    "/assets/device-manager-mark.png": ("assets/device-manager-mark.png", "image/png"),
    "/favicon.ico": ("assets/mascot.png", "image/png"),
    "/assets/puma-classic.tokens.json": ("assets/puma-classic.tokens.json", "application/json"),
}


_WIN_LOCK = "requirements-canvas-native-win-amd64-py312.lock"


def _installed_pin_deltas(lock_path):
    """Read exactly the native installer lock shape; compare metadata, not installed bytes."""
    rows = {}
    pending = None
    try:
        for line in lock_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if pending:
                if not re.fullmatch(r"--hash=sha256:[0-9a-f]{64}", line):
                    raise ValueError("Unsupported lock line")
                package, version = pending
                if package in rows:
                    raise ValueError("Duplicate pin")
                rows[package] = version
                pending = None
            else:
                match = re.fullmatch(r"([a-z0-9][a-z0-9_-]*)==([0-9][a-zA-Z0-9.!+_-]*) *\\", line)
                if not match:
                    raise ValueError("Unsupported lock line")
                pending = match.groups()
        if pending or not rows:
            raise ValueError("Incomplete lock")
    except (OSError, ValueError):
        return {"status": "unavailable", "matched": 0, "total": 0, "deltas": []}
    deltas = []
    for package, expected in rows.items():
        try:
            installed = metadata.version(package)
        except metadata.PackageNotFoundError:
            installed = None
        if installed != expected:
            deltas.append({"package": package, "expected": expected, "installed": installed,
                          "status": "missing" if not installed else "differs"})
    return {"status": "differs" if deltas else "matches", "matched": len(rows) - len(deltas),
            "total": len(rows), "deltas": deltas}


def runtime_preflight(research):
    """Inspect this process and its configured pin; never download or activate."""
    pin = action_catalog.native_distribution(research)
    try:
        installed = metadata.version("pumapy")
    except metadata.PackageNotFoundError:
        installed = ""
    expected = str(pin.get("version") or "")
    comparison = ("not_configured" if not expected else "missing" if not installed
                  else "matches" if installed == expected else "differs")
    return {
        "canvas_build": wb.CANVAS_BUILD,
        "canvas_source_commit": wb.CANVAS_SOURCE_COMMIT,
        "release_stage": wb.CANVAS_RELEASE_STAGE,
        "python": ".".join(map(str, sys.version_info[:3])),
        "python_matches_windows_requirement": sys.version_info[:2] == (3, 12),
        "puma_expected": expected,
        "puma_installed_distribution": installed,
        "puma_comparison": comparison,
        "puma_required_revision": str(pin.get("revision") or ""),
        "puma_required_tree": str(pin.get("tree") or ""),
        "windows_lock": _installed_pin_deltas(wb.PROJECT / _WIN_LOCK) if expected else
            {"status":"not_configured","matched":0,"total":0,"deltas":[]},
        "scope": "Local version inspection only. Not a package integrity or handset check.",
    }


def _read_sibling_results_fallback(log_file: Path, run_id: str) -> dict | None:
    """Read structured pre-driver diagnostics from sibling results.json within the same run folder."""
    run_dir = log_file.resolve().parent
    results_path = run_dir / "results.json"
    try:
        if results_path.is_symlink() or not results_path.is_file():
            return None
        resolved = results_path.resolve()
        if resolved.parent != run_dir:
            return None
        if resolved.stat().st_size > _RESULTS_FALLBACK_MAX_BYTES:
            return None
        parsed = json.loads(resolved.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(parsed, dict):
        return None
    scenarios = parsed.get("scenarios")
    if not isinstance(scenarios, dict) or not scenarios:
        return None
    row = scenarios.get("driver-start")
    if not isinstance(row, dict):
        row = next(
            (v for v in scenarios.values() if isinstance(v, dict) and isinstance(v.get("diagnostics"), dict) and v.get("diagnostics")),
            None,
        )
    if not isinstance(row, dict):
        row = next((v for v in scenarios.values() if isinstance(v, dict)), None)
    if not isinstance(row, dict):
        return None
    diag = row.get("diagnostics") if isinstance(row.get("diagnostics"), dict) else {}
    return {
        "run_id": run_id,
        "exception_type": str(diag.get("exception_type") or ""),
        "exception_message": str(diag.get("exception_message") or ""),
        "execution_stage": str(diag.get("execution_stage") or row.get("execution_stage") or ""),
        "outcome_status": str(diag.get("outcome_status") or row.get("outcome_status") or ""),
        "reconciliation_reason": str(diag.get("reconciliation_reason") or row.get("reconciliation_reason") or ""),
    }


def _is_reparse_point(path: Path) -> bool:
    if path.is_symlink():
        return True
    if os.name == "nt" and path.exists():
        try:
            st = os.lstat(path)
            return bool(getattr(st, "st_file_attributes", 0) & 0x0400)
        except OSError:
            return False
    return False


def _validate_capture_artifact_path(file: Path) -> Path:
    """Confine a capture artefact strictly beneath authorised data/exploration roots and reject symlinks."""
    raw = str(file)
    if not raw or "\x00" in raw:
        raise ValueError("Invalid capture artefact path.")
    if _is_reparse_point(file):
        raise PermissionError("Symlinked capture artefacts are not permitted.")
    roots = [wb.DATA.resolve()]
    if wb.RESEARCH is not None:
        roots.append((wb.RESEARCH / "exploration").resolve())
    abs_cand = file if file.is_absolute() else (wb.DATA / file)
    resolved = abs_cand.resolve(strict=False)
    matched_root = next((r for r in roots if resolved.is_relative_to(r)), None)
    if matched_root is None:
        raise PermissionError("Capture artefact escapes authorised workspace roots.")
    # Check every path component inside the authorised root (and candidate itself) for symlinks/reparse points.
    cur = abs_cand
    while True:
        if _is_reparse_point(cur):
            raise PermissionError("Capture artefact path must not traverse symlinks.")
        if cur.resolve(strict=False) == matched_root:
            break
        parent = cur.parent
        if parent == cur:
            break
        cur = parent
    return resolved


def _read_capture_snippet(capture_url: str, *, max_bytes: int = 65536, max_lines: int = 400) -> dict:
    """Read a bounded text preview for an allowlisted /api/capture/<run_id>/<idx> artefact."""
    cleaned_url = str(capture_url or "").strip()
    match = _CAPTURE_URL_RE.fullmatch(cleaned_url)
    if not match:
        raise ValueError("Invalid capture URL; expected /api/capture/<run_id>/<index>.")
    run_id, idx_str = match.groups()
    index = int(idx_str)
    artifacts = wb.get_run(run_id)["artifacts"]
    if not 0 <= index < len(artifacts):
        raise LookupError("Capture not found.")
    artifact = artifacts[index]
    file = _validate_capture_artifact_path(Path(artifact["path"]))
    name = file.name
    suffix = file.suffix.lower()
    is_gtl_log = artifact["kind"] == "Log" and (
        name in GTL_LOG_NAMES
        or suffix == ".gtl"
        or ("gtl" in name.lower() and suffix in {".log", ".txt", ".gtl"})
    )
    if not (is_gtl_log or suffix in _CAPTURE_SNIPPET_SUFFIXES):
        raise ValueError(
            f"Unsupported capture snippet extension '{suffix or '<none>'}'. "
            f"Allowed: {', '.join(sorted(_CAPTURE_SNIPPET_SUFFIXES))}."
        )
    if not file.is_file():
        raise LookupError("The registered capture file is unavailable.")
    byte_cap = max(1, min(131072, int(max_bytes)))
    line_cap = max(1, min(500, int(max_lines)))
    byte_size = file.stat().st_size
    if byte_size > CAPTURE_MAX_BYTES:
        raise ValueError("This capture exceeds the inline preview limit.")

    expected_sha = str(artifact.get("sha256") or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", expected_sha):
        raise ValueError("The capture lacks a valid integrity digest.")
    hasher = hashlib.sha256()
    preview_chunks: list[bytes] = []
    preview_len = 0
    total_read = 0
    with file.open("rb") as handle:
        while True:
            chunk = handle.read(65536)
            if not chunk:
                break
            total_read += len(chunk)
            if total_read > CAPTURE_MAX_BYTES:
                raise ValueError("This capture exceeds the inline preview limit.")
            hasher.update(chunk)
            if preview_len < byte_cap + 1:
                need = (byte_cap + 1) - preview_len
                preview_chunks.append(chunk[:need])
                preview_len += min(len(chunk), need)
    if hasher.hexdigest() != expected_sha:
        raise ValueError("The capture changed since import.")
    raw_bytes = b"".join(preview_chunks)
    byte_size = total_read

    truncated = len(raw_bytes) > byte_cap
    if truncated:
        raw_bytes = raw_bytes[:byte_cap]
    text = raw_bytes.decode("utf-8", errors="replace")
    all_lines = text.splitlines()
    if len(all_lines) > line_cap:
        all_lines = all_lines[:line_cap]
        truncated = True
    is_empty = (byte_size == 0) or (not text.strip())
    if is_empty:
        empty_reason = (
            "GTL log is empty — execution stopped before the driver started."
            if is_gtl_log
            else "Capture file is empty — no output was recorded."
        )
        diagnostic_fallback = _read_sibling_results_fallback(file, run_id)
    else:
        empty_reason = ""
        diagnostic_fallback = None
    return {
        "ok": True,
        "url": cleaned_url,
        "run_id": run_id,
        "artifact_index": index,
        "filename": name,
        "suffix": suffix,
        "byte_size": byte_size,
        "truncated": truncated,
        "line_count": len(all_lines),
        "snippet": "\n".join(all_lines),
        "is_empty": is_empty,
        "empty_reason": empty_reason,
        "diagnostic_fallback": diagnostic_fallback,
    }


def _handle_upload_dataset(body: dict) -> dict:
    """Safely decode and persist browser file-picker dataset uploads as user_supplied packs."""
    import base64
    import binascii
    import shutil
    import uuid
    from puma_canvas import synthetic_core

    if not isinstance(body, dict):
        raise ValueError("Dataset upload payload must be a JSON object.")
    synthetic_core.reject_secret_keys(body)

    raw_kind = str(body.get("kind") or "auto").strip().lower()
    if raw_kind not in synthetic_core.SUPPORTED_KINDS:
        raise ValueError(
            f"Unsupported dataset kind {raw_kind!r}; expected one of {list(synthetic_core.SUPPORTED_KINDS)}."
        )
    target_role = str(body.get("target_role") or "device_a").strip() or "device_a"

    if "files" in body and body.get("files") is not None:
        raw_files = body.get("files")
        if not isinstance(raw_files, list) or not raw_files:
            raise ValueError("files must be a non-empty list of { filename, content_base64 } objects.")
    else:
        raw_files = [{"filename": body.get("filename"), "content_base64": body.get("content_base64")}]

    if len(raw_files) > synthetic_core.MAX_DIR_FILES:
        raise ValueError(f"Upload cannot contain more than {synthetic_core.MAX_DIR_FILES} files.")

    text_exts = frozenset({".csv", ".json", ".jsonl", ".ndjson"}) | synthetic_core.TEXT_EXTENSIONS
    allowed_exts = text_exts | synthetic_core.MEDIA_EXTENSIONS

    decoded_entries: list[tuple[str, bytes, str]] = []
    used_names: set[str] = set()
    for idx, entry in enumerate(raw_files):
        if not isinstance(entry, dict):
            raise ValueError(f"files[{idx}] must be an object.")
        synthetic_core.reject_secret_keys(entry)
        raw_name = entry.get("filename")
        raw_b64 = entry.get("content_base64")
        if not isinstance(raw_name, str) or not raw_name.strip():
            raise ValueError(f"files[{idx}].filename must be a non-empty string.")
        if "\x00" in raw_name or "/" in raw_name or "\\" in raw_name or ".." in raw_name or ":" in raw_name:
            raise ValueError(f"Unsafe upload filename rejected: {raw_name!r}.")
        ext = Path(raw_name).suffix.lower()
        if ext not in allowed_exts:
            raise ValueError(
                f"Unsupported upload extension {ext!r} for {raw_name!r}. "
                f"Allowed: {', '.join(sorted(allowed_exts))}."
            )
        if not isinstance(raw_b64, str):
            raise ValueError(f"files[{idx}].content_base64 must be a base64 string.")
        limit = synthetic_core.MAX_TEXT_BYTES if ext in text_exts else synthetic_core.MAX_MEDIA_BYTES
        max_b64_len = ((limit + 2) // 3) * 4 + 16
        compact_b64 = "".join(raw_b64.split())
        if len(compact_b64) > max_b64_len:
            raise ValueError(f"Uploaded file {raw_name!r} exceeds the {limit} byte size limit.")
        try:
            raw_bytes = base64.b64decode(compact_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError(f"Invalid base64 payload for {raw_name!r}.") from exc
        if len(raw_bytes) > limit:
            raise ValueError(f"Uploaded file {raw_name!r} ({len(raw_bytes)} bytes) exceeds the {limit} byte limit.")
        safe_name = synthetic_core.sanitise_filename(raw_name, fallback=f"upload_{idx + 1:03d}{ext}")
        if not safe_name.lower().endswith(ext):
            safe_name = f"{safe_name}{ext}"
        folded = safe_name.casefold()
        if folded in used_names:
            stem = Path(safe_name).stem
            counter = 2
            while f"{stem}_{counter}{ext}".casefold() in used_names:
                counter += 1
            safe_name = f"{stem}_{counter}{ext}"
            folded = safe_name.casefold()
        used_names.add(folded)
        decoded_entries.append((safe_name, raw_bytes, ext))

    import_id = f"import_{uuid.uuid4().hex[:12]}"
    imports_root = (wb.DATA / "synthetic_imports").resolve()
    import_dir = (imports_root / import_id).resolve()
    source_dir = (import_dir / "source").resolve()
    source_dir.mkdir(parents=True, exist_ok=True)
    try:
        saved_paths: list[Path] = []
        source_names: list[str] = []
        for safe_name, raw_bytes, _ext in decoded_entries:
            dest = synthetic_core.ensure_within_directory(source_dir, source_dir / safe_name)
            dest.write_bytes(raw_bytes)
            saved_paths.append(dest)
            source_names.append(safe_name)

        all_media_or_text = all(ext in (synthetic_core.MEDIA_EXTENSIONS | synthetic_core.TEXT_EXTENSIONS) for _, _, ext in decoded_entries)
        if len(saved_paths) == 1:
            dataset = synthetic_core.import_dataset(
                saved_paths[0],
                output_dir=import_dir,
                kind=raw_kind,
                copy_files=True,
                allowed_root=source_dir,
                target_role=target_role,
            )
            agg_items = list(dataset.imported_items)
            agg_actions = list(dataset.suggested_actions)
            agg_warnings = list(dataset.warnings)
            agg_files = len(dataset.files)
            detected_kind = dataset.detected_kind
            manifest_dict = dataset.manifest.to_dict() if dataset.manifest is not None else None
        elif all_media_or_text and raw_kind in {"auto", "media"}:
            dataset = synthetic_core.import_dataset(
                source_dir,
                output_dir=import_dir,
                kind="media",
                copy_files=True,
                allowed_root=source_dir,
                target_role=target_role,
            )
            agg_items = list(dataset.imported_items)
            agg_actions = list(dataset.suggested_actions)
            agg_warnings = list(dataset.warnings)
            agg_files = len(dataset.files)
            detected_kind = dataset.detected_kind
            manifest_dict = dataset.manifest.to_dict() if dataset.manifest is not None else None
        else:
            agg_items = []
            agg_actions = []
            agg_warnings = []
            agg_files = 0
            kinds_seen: set[str] = set()
            manifest_dict = None
            for idx, sp in enumerate(saved_paths, start=1):
                part_dir = import_dir / "parts" / f"{idx:03d}_{sp.stem}"
                part_ds = synthetic_core.import_dataset(
                    sp,
                    output_dir=part_dir,
                    kind=raw_kind,
                    copy_files=True,
                    allowed_root=source_dir,
                    target_role=target_role,
                )
                kinds_seen.add(part_ds.detected_kind)
                agg_items.extend(part_ds.imported_items)
                agg_actions.extend(part_ds.suggested_actions)
                agg_warnings.extend(part_ds.warnings)
                agg_files += len(part_ds.files)
                if manifest_dict is None and part_ds.manifest is not None:
                    manifest_dict = part_ds.manifest.to_dict()
            detected_kind = next(iter(kinds_seen)) if len(kinds_seen) == 1 else "mixed"

        summary = synthetic_studio.persist_import_summary(
            import_dir,
            import_id=import_id,
            detected_kind=detected_kind,
            imported_items=agg_items,
            suggested_actions=agg_actions,
            warnings=agg_warnings,
            source_filenames=source_names,
            file_count=agg_files,
            manifest_dict=manifest_dict,
        )
    except Exception:
        shutil.rmtree(import_dir, ignore_errors=True)
        raise

    return {
        "import_id": import_id,
        "content_origin": "user_supplied",
        "detected_kind": detected_kind,
        "is_synthetic": False,
        "output_dir": str(import_dir),
        "items": agg_items,
        "suggested_actions": agg_actions,
        "warnings": agg_warnings,
        "counts": summary["counts"],
        "manifest_sha256": summary["manifest_sha256"],
        "download_url": summary["download_url"],
        "manifest": manifest_dict,
        "summary": summary,
    }


class FarmHTTPServer(ThreadingHTTPServer):
    # On Windows, SO_REUSEADDR lets a second process bind an already-listening port silently.
    allow_reuse_address = os.name != "nt"
    request_queue_size = 64

    def __init__(self, *args, **kwargs):
        self.upstream_checker = upstream_updates.build_checker()
        super().__init__(*args, **kwargs)


def _discovery_status_header_value(status: dict | None) -> str:
    """Serialize a bounded, ASCII-safe JSON summary for X-PUMA-Discovery-Status."""
    src = status if isinstance(status, dict) else {}

    def _clean(val: object, limit: int = 240) -> str:
        text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(val or "")).strip()
        return text[:limit]

    compact: dict[str, dict[str, object]] = {}
    adb = src.get("adb")
    if isinstance(adb, dict):
        compact["adb"] = {
            "status": _clean(adb.get("status"), 32),
            "error": _clean(adb.get("error"), 240),
            "checked_utc": _clean(adb.get("checked_utc"), 40),
        }
    ios = src.get("ios")
    if isinstance(ios, dict):
        compact["ios"] = {
            "status": _clean(ios.get("status"), 32),
            "source": _clean(ios.get("source"), 32),
            "error": _clean(ios.get("error"), 240),
            "excluded_count": int(ios.get("excluded_count") or 0),
            "checked_utc": _clean(ios.get("checked_utc"), 40),
        }
    return json.dumps(compact, ensure_ascii=True, separators=(",", ":"))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send(self, body: bytes, media: str, status: int = 200, filename: str = "", cache: str = "no-store",
              *, receipt: dict | None = None, csp: str = CSP, etag: str | None = None,
              gzip_body: bytes | None = None, vary_encoding: bool | None = None,
              headers: dict[str, str] | None = None) -> None:
        compressible = _is_compressible(media)
        payload = body
        encoding: str | None = None
        if status not in (204, 304) and compressible and len(body) >= _GZIP_MIN_BYTES:
            if _accepts_gzip(self.headers.get("Accept-Encoding", "")):
                candidate = gzip_body if gzip_body is not None else gzip.compress(body, compresslevel=6)
                if len(candidate) < len(body):
                    payload = candidate
                    encoding = "gzip"
        self.send_response(status)
        self.send_header("Content-Type", media)
        if status not in (204, 304):
            self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", cache)
        if encoding:
            self.send_header("Content-Encoding", encoding)
        if etag:
            self.send_header("ETag", etag)
        if compressible or vary_encoding:
            self.send_header("Vary", "Accept-Encoding")
        if status >= 400 and self.command in {"POST", "PUT", "PATCH", "DELETE"}:
            # Avoid keep-alive desync or TCP RST when rejecting a request before draining its body.
            self.close_connection = True
            self.send_header("Connection", "close")
        self.send_header("Content-Security-Policy", csp)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        if receipt:
            fields = ("status", "package_sha256", "listed_files", "linked_artefacts", "chains_checked")
            self.send_header("X-Canvas-Receipt", json.dumps({k: receipt[k] for k in fields}))
        if headers:
            for hdr_name, hdr_val in headers.items():
                clean_name = re.sub(r"[\x00-\x1f\x7f:]+", "", str(hdr_name or "")).strip()
                clean_val = re.sub(r"[\x00-\x1f\x7f]+", " ", str(hdr_val or "")).strip()
                if clean_name:
                    self.send_header(clean_name, clean_val)
        if filename:
            safe_filename = re.sub(r'[\x00-\x1f\x7f"\\/;]+', "_", str(filename)).strip(" .") or "download"
            self.send_header("Content-Disposition", f'attachment; filename="{safe_filename}"')
        try:
            self.end_headers()
            if status not in (204, 304) and self.command != "HEAD":
                self.wfile.write(payload)
        except ConnectionError:
            # A browser may cancel pending requests when it switches views or closes.
            self.close_connection = True

    def _send_not_modified(self, etag: str, cache: str, csp: str | None = CSP, vary_encoding: bool = False) -> None:
        self.send_response(304)
        self.send_header("ETag", etag)
        self.send_header("Cache-Control", cache)
        if vary_encoding:
            self.send_header("Vary", "Accept-Encoding")
        if csp:
            self.send_header("Content-Security-Policy", csp)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        try:
            self.end_headers()
        except ConnectionError:
            self.close_connection = True

    def _json(self, payload: object, status: int = 200, *, headers: dict[str, str] | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self._send(body, "application/json; charset=utf-8", status, headers=headers)

    def _catalog_payload(self) -> dict:
        return {
            "action_apps": action_catalog.definitions(wb.RESEARCH),
            "state_models": action_catalog.app_state_models(wb.RESEARCH),
            "blueprint_library": blueprints.list_books_and_blueprints(),
        }

    def _bootstrap_shell_payload(self, devs: list, native: dict) -> dict:
        try:
            from puma_canvas import observer_store
            obs_enabled, obs_source = observer_store.get_checkpoint_collection_setting()
        except Exception:
            obs_enabled, obs_source = False, "default"
        return {
            "token": TOKEN,
            "product_name": "PUMA Canvas",
            "cases": [] if native else [{"id": key, "name": name, "expected": expected}
                                         for key, (name, expected) in wb.CASES.items()],
            "pin": native.get("version", wb.PIN),
            "app_version": wb.CANVAS_BUILD,
            "host_platform": sys.platform,
            "runtime_module_path": str(Path(puma_canvas.__file__).resolve()),
            "server_path": str(Path(__file__).resolve()),
            "canvas_source_commit": wb.CANVAS_SOURCE_COMMIT,
            "release_stage": wb.CANVAS_RELEASE_STAGE,
            "rehearsal_available": bool(self.server.preview and native),
            "mode": "demonstration" if self.server.preview else "normal",
            "supported_platforms": [
                "Host: Windows 10/11 (x64, Python 3.12)",
                "Android: prior alpha exercised on a Moto G32, Android 13. This candidate still needs physical acceptance",
                "iOS: Action catalogue included; physical-device execution has not been tested for this release",
            ],
            "default_import": "" if native else str(wb.RESEARCH / "exploration"),
            "appium_url": wb.APPIUM,
            "runner_commit": native.get("revision", wb.DEMO_COMMIT),
            "native_distribution": native,
            "runtime_preflight": runtime_preflight(wb.RESEARCH),
            "activity_types": [{"id": k, "label": v} for k, v in farm_domain.ACTIVITY_TYPES],
            "devices": devs,
            "personas": farm_domain.list_personas(),
            "scenarios": scenario_engine.list_scenarios(devs={d["id"]: d for d in devs}),
            "preview": self.server.preview,
            "data_dir": str(wb.DATA),
            "recording_session": session_recorder.active_session(),
            "owned_compatibility_batch": compatibility_execution.owned_batch(),
            "active_scenario_runs": scenario_engine.list_active_scenario_runs(),
            "observer": {
                "checkpoints_enabled": bool(obs_enabled),
                "source": str(obs_source),
                "live_capture_allowed": not bool(self.server.preview),
            },
        }

    def _serve_html(self, route: str, entry: dict, media: str) -> None:
        versions, versions_sig = _build_asset_version_map()
        html_etag = f'"{hashlib.sha1((entry["etag"] + versions_sig).encode("utf-8")).hexdigest()[:16]}"'
        if route == "/":
            if _etag_matches(self.headers.get("If-None-Match", ""), html_etag):
                # Omit CSP on 304 so cached response retains its matching importmap nonce.
                self._send_not_modified(html_etag, "private, no-cache", csp=None, vary_encoding=True)
                return
            import_map = {r: f"{r}?v={v}" for r, v in versions.items() if r.endswith(".js")}
            lazy_map = {r: f"{r}?v={versions[r]}" for r in _LAZY_ASSET_ROUTES if r in versions}
            nonce = secrets.token_urlsafe(16)
            page_csp = (
                f"default-src 'self'; script-src 'self' 'nonce-{nonce}'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' blob: data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
            )
            html = _version_html_urls(entry["raw"].decode("utf-8"), versions)
            injection = (
                f'<meta name="puma-asset-versions" '
                f'content="{html_mod.escape(json.dumps(lazy_map, separators=(",", ":")), quote=True)}">'
                f'<script type="importmap" nonce="{nonce}">'
                f'{json.dumps({"imports": import_map}, separators=(",", ":"))}</script>'
            )
            marker = html.find("<script")
            if marker == -1:
                html = html.replace("</head>", injection + "</head>", 1)
            else:
                html = html[:marker] + injection + html[marker:]
            self._send(html.encode("utf-8"), f"{media}; charset=utf-8", cache="private, no-cache",
                       csp=page_csp, etag=html_etag, vary_encoding=True)
            return
        nonce = secrets.token_urlsafe(16)
        help_csp = (
            f"default-src 'self'; script-src 'nonce-{nonce}'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' blob: data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        if _etag_matches(self.headers.get("If-None-Match", ""), html_etag):
            self._send_not_modified(html_etag, "private, no-cache", csp=None, vary_encoding=True)
            return
        html = _version_html_urls(entry["raw"].decode("utf-8"), versions)
        html = html.replace("<script>", f'<script nonce="{nonce}">', 1)
        self._send(html.encode("utf-8"), f"{media}; charset=utf-8", cache="private, no-cache",
                   csp=help_csp, etag=html_etag, vary_encoding=True)

    def _trusted(self) -> bool:
        host = f"127.0.0.1:{self.server.server_port}"
        return self.headers.get("Host") == host and self.headers.get("Origin", f"http://{host}") == f"http://{host}"

    def _handle(self, action) -> None:
        if not self._trusted():
            self._json({"error": "Open PUMA Canvas using its 127.0.0.1 address."}, 403)
            return
        parsed = urlsplit(self.path)
        route = parsed.path.rstrip("/") or "/"
        query = {k: v[0] if len(v) == 1 else v for k, v in parse_qs(parsed.query).items()}
        try:
            action(route, query)
        except (wb.ConflictError, journal_store.ConflictError) as err:
            self._json({"error": str(err), "current": err.current}, 409)
        except journal_query.FilterSyntaxError as err:
            self._json({"error": err.message, "position": err.position, "hint": err.hint}, 400)
        except PermissionError as err:
            self._json({"error": str(err)}, 403)
        except LookupError as err:
            self._json({"error": str(err)}, 404)
        except sqlite3.OperationalError as err:
            msg = str(err).lower()
            if "locked" in msg or "busy" in msg:
                self._json(
                    {"error": "The workspace database is temporarily busy. Wait a moment and try again."},
                    503,
                )
            else:
                self._json({"error": "A database operation failed."}, 500)
        except sqlite3.DatabaseError:
            self._json({"error": "A database error occurred."}, 500)
        except (ValueError, TypeError, OSError, subprocess.SubprocessError) as err:
            self._json({"error": _public_error_message(err)}, 400)

    def do_GET(self) -> None:
        self._handle(self._get)

    def do_HEAD(self) -> None:
        self._handle(self._get)

    def _upstream_checker(self):
        checker = getattr(self.server, "upstream_checker", None)
        if checker is None:
            checker = upstream_updates.build_checker()
            self.server.upstream_checker = checker
        return checker

    def _get(self, route: str, query: dict) -> None:
        if route == "/api/trial-queues" or re.fullmatch(r"/api/trial-queues/[0-9a-f]{32}", route):
            if not self.server.preview:
                raise PermissionError("Trial rehearsal queues are available only in Demo.")
            self._json(trial_queue.list_queues() if route == "/api/trial-queues" else trial_queue.read(route.rsplit("/", 1)[1]))
            return
        if route == "/api/runtime-preflight":
            self._json(runtime_preflight(wb.RESEARCH))
            return
        if route == "/api/version-exceptions":
            if not self._check_token():
                return
            include_inactive = str(query.get("include_inactive") or "").strip().lower() in {"1", "true", "yes"}
            self._json({"exceptions": scenario_engine.list_version_exceptions(include_inactive=include_inactive)})
            return
        if route.startswith("/api/observer/"):
            if not self._check_token():
                return
            from puma_canvas import observer_collector, observer_store
            if route == "/api/observer/status":
                enabled, source = observer_store.get_checkpoint_collection_setting()
                self._json({
                    "schema_version": observer_store.SCHEMA_VERSION,
                    "checkpoints_enabled": bool(enabled),
                    "setting_source": str(source),
                    "live_capture_allowed": not bool(self.server.preview),
                    "ledger_verification": observer_store.verify_observer_ledger(),
                })
                return
            if route == "/api/observer/observations":
                dev_filter = str(query.get("device_id") or "").strip() or None
                ep_filter = str(query.get("epoch_id") or "").strip() or None
                srun_filter = str(query.get("scenario_run_id") or "").strip() or None
                inc_hist = str(query.get("include_history") or "").strip().lower() in {"1", "true", "yes"}
                inc_ret = str(query.get("include_retracted") or "").strip().lower() in {"1", "true", "yes"}
                rows = observer_store.list_observations(
                    device_id=dev_filter,
                    epoch_id=ep_filter,
                    scenario_run_id=srun_filter,
                    include_history=inc_hist,
                    include_retracted=inc_ret,
                )
                self._json({"schema_version": observer_store.SCHEMA_VERSION, "observations": rows})
                return
            if route == "/api/observer/checkpoints":
                dev_filter = str(query.get("device_id") or "").strip() or None
                ep_filter = str(query.get("epoch_id") or "").strip() or None
                srun_filter = str(query.get("scenario_run_id") or "").strip() or None
                grp_filter = str(query.get("checkpoint_group_id") or "").strip() or None
                tgt_filter = str(query.get("target_identifier") or "").strip() or None
                st_filter = str(query.get("status") or "").strip() or None
                raw_limit = query.get("limit")
                limit = 500
                if raw_limit not in (None, ""):
                    if isinstance(raw_limit, bool):
                        raise ValueError("limit must be an integer.")
                    limit = int(raw_limit)
                    if limit < 0 or limit > 10000:
                        raise ValueError("limit must be between 0 and 10000.")
                rows = observer_store.list_checkpoints(
                    device_id=dev_filter,
                    epoch_id=ep_filter,
                    scenario_run_id=srun_filter,
                    checkpoint_group_id=grp_filter,
                    target_identifier=tgt_filter,
                    status=st_filter,
                    limit=limit,
                )
                self._json({"schema_version": observer_store.SCHEMA_VERSION, "checkpoints": rows})
                return
            if route == "/api/observer/analysis":
                dev_filter = str(query.get("device_id") or "").strip()
                if not dev_filter:
                    raise ValueError("device_id query parameter is required.")
                ep_filter = str(query.get("epoch_id") or "").strip() or None
                je_res = journal_store.list_entries(device_id=dev_filter, limit=500)
                je_rows = je_res.get("entries") or [] if isinstance(je_res, dict) else []
                with wb.transaction() as db:
                    analysis = observer_collector.analyse_device_checkpoints(
                        db,
                        dev_filter,
                        epoch_id=ep_filter,
                        journal_entries=je_rows,
                    )
                self._json({"schema_version": observer_store.SCHEMA_VERSION, "analysis": analysis})
                return
            if route == "/api/observer/reviews":
                dev_filter = str(query.get("device_id") or "").strip() or None
                ep_filter = str(query.get("epoch_id") or "").strip() or None
                srun_filter = str(query.get("scenario_run_id") or "").strip() or None
                tgt_filter = str(query.get("target_id") or "").strip() or None
                rows = observer_store.list_reviews(
                    device_id=dev_filter,
                    epoch_id=ep_filter,
                    scenario_run_id=srun_filter,
                    target_id=tgt_filter,
                )
                self._json({"schema_version": observer_store.SCHEMA_VERSION, "reviews": rows})
                return
            self._json({"error": "Observer endpoint not found."}, 404)
            return
        if route == "/api/upstream-updates":
            self._json(self._upstream_checker().status())
            return
        if route.startswith("/assets/app-icons/"):
            name = route.removeprefix("/assets/app-icons/")
            asset = read_app_artwork(STATIC / "assets" / "app-icons", name)
            if not asset:
                if name == "registry.json":
                    self._json({"packages": {}})
                else:
                    self._json({"error": "Asset not found."}, 404)
                return
            data, media = asset
            sha1 = hashlib.sha1(data).hexdigest()
            etag = f'"{sha1[:16]}"'
            cache = _static_cache_control(query, sha1[:10])
            compressible = _is_compressible(media)
            if _etag_matches(self.headers.get("If-None-Match", ""), etag):
                self._send_not_modified(etag, cache, vary_encoding=compressible)
                return
            gz = gzip.compress(data, compresslevel=6) if compressible and len(data) >= _GZIP_MIN_BYTES else None
            self._send(data, media, cache=cache, etag=etag, gzip_body=gz, vary_encoding=compressible)
            return
        if route.startswith("/assets/sounds/soft/"):
            # Local-only uisfx.com CC0 Soft pack audio assets: whitelisted filenames, zero path traversal.
            name = route[len("/assets/sounds/soft/"):]
            if not SOFT_SOUND_NAME.fullmatch(name):
                self._json({"error": "Asset not found."}, 404)
                return
            file_path = STATIC / "assets" / "sounds" / "soft" / name
            if not file_path.is_file():
                self._json({"error": "Asset not found."}, 404)
                return
            media = "audio/ogg" if name.endswith(".ogg") else "audio/mpeg"
            entry = _read_static_cached(file_path, media)
            cache = _static_cache_control(query, entry["hash10"])
            if _etag_matches(self.headers.get("If-None-Match", ""), entry["etag"]):
                self._send_not_modified(entry["etag"], cache, vary_encoding=_is_compressible(media))
                return
            self._send(entry["raw"], media, cache=cache, etag=entry["etag"],
                       gzip_body=entry["gzip"], vary_encoding=_is_compressible(media))
            return
        if route.startswith("/assets/devices/"):
            # Local-only device silhouette SVG assets: whitelisted filenames, zero path traversal.
            name = route[len("/assets/devices/"):]
            if not DEVICE_SVG_NAME.fullmatch(name) or ".." in name:
                self._json({"error": "Asset not found."}, 404)
                return
            devices_root = (STATIC / "assets" / "devices").resolve()
            file_path = (devices_root / name).resolve()
            if file_path.parent != devices_root or not file_path.is_file():
                self._json({"error": "Asset not found."}, 404)
                return
            media = "image/svg+xml"
            entry = _read_static_cached(file_path, media)
            cache = _static_cache_control(query, entry["hash10"])
            if _etag_matches(self.headers.get("If-None-Match", ""), entry["etag"]):
                self._send_not_modified(entry["etag"], cache, vary_encoding=_is_compressible(media))
                return
            self._send(entry["raw"], media, cache=cache, etag=entry["etag"],
                       gzip_body=entry["gzip"], vary_encoding=_is_compressible(media))
            return
        if route == "/index.html":
            self.send_response(302)
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            return
        if route in SERVE:
            filename, media = SERVE[route]
            file_path = STATIC / filename
            if not file_path.is_file():
                self._json({"error": "Asset not found."}, 404)
                return
            entry = _read_static_cached(file_path, media)
            if route in _HTML_ROUTES:
                self._serve_html(route, entry, media)
                return
            content_media = media if media.startswith("image/") else f"{media}; charset=utf-8"
            cache = _static_cache_control(query, entry["hash10"])
            compressible = _is_compressible(content_media)
            if _etag_matches(self.headers.get("If-None-Match", ""), entry["etag"]):
                self._send_not_modified(entry["etag"], cache, vary_encoding=compressible)
                return
            self._send(entry["raw"], content_media, cache=cache, etag=entry["etag"],
                       gzip_body=entry["gzip"], vary_encoding=compressible)
            return

        if route == "/api/bootstrap":
            devs = [{**d, "color": scenario_engine.device_color(d["id"])} for d in wb.devices()]
            native = action_catalog.native_distribution(wb.RESEARCH)
            shell = self._bootstrap_shell_payload(devs, native)
            if str(query.get("part") or "").strip().lower() == "shell":
                self._json(shell)
            else:
                self._json({**shell, **self._catalog_payload()})
            return

        if route == "/api/catalog":
            self._json(self._catalog_payload())
            return

        if route == "/api/overview":
            self._json(farm_domain.overview_summary())
            return

        if route == "/api/ecosystem/summary":
            from puma_canvas.ecosystem import build_capability_maturity_matrix
            from puma_canvas.ecosystem.blueprint_library import summarize_blueprint_library
            from puma_canvas.interop import CANVAS_INTEROP_CAPABILITIES
            self._json({
                "app_maturity_matrix": build_capability_maturity_matrix(),
                "blueprint_library": summarize_blueprint_library(),
                "quest_v3_interop": CANVAS_INTEROP_CAPABILITIES,
            })
            return

        if route == "/api/ecosystem/apps":
            from puma_canvas.ecosystem import list_application_audits, list_candidate_integrations
            self._json({
                "applications": list_application_audits(
                    category=str(query.get("category") or "") or None,
                    tier=str(query.get("tier") or "") or None,
                ),
                "candidate_integrations": list_candidate_integrations(),
            })
            return

        if route == "/api/ecosystem/blueprints":
            from puma_canvas.ecosystem.blueprint_library import list_research_blueprints, summarize_blueprint_library
            self._json({
                "summary": summarize_blueprint_library(),
                "blueprints": list_research_blueprints(
                    domain=str(query.get("domain") or "") or None,
                    maturity_state=str(query.get("maturity_state") or "") or None,
                ),
            })
            return

        m_diag_trace = re.fullmatch(r"/api/runs/([^/]+)/diagnostics-trace", route)
        if m_diag_trace:
            from puma_canvas.engine.diagnostics_bundle import build_execution_diagnostics_trace
            run_id = unquote(m_diag_trace.group(1))
            srun = scenario_engine.get_scenario_run(run_id)
            if not srun:
                raise LookupError(f"Scenario run '{run_id}' not found.")
            je_res = journal_store.list_entries(scenario_run_id=run_id, limit=500)
            self._json(build_execution_diagnostics_trace(srun, journal_entries=je_res.get("entries") or []))
            return

        m_fail_bundle = re.fullmatch(r"/api/runs/([^/]+)/failure-bundle", route)
        if m_fail_bundle:
            from puma_canvas.engine.diagnostics_bundle import export_reproducible_failure_bundle
            run_id = unquote(m_fail_bundle.group(1))
            srun = scenario_engine.get_scenario_run(run_id)
            if not srun:
                raise LookupError(f"Scenario run '{run_id}' not found.")
            je_res = journal_store.list_entries(scenario_run_id=run_id, limit=500)
            fname, zbytes = export_reproducible_failure_bundle(srun, journal_entries=je_res.get("entries") or [])
            self._send(zbytes, "application/zip", filename=fname)
            return

        if route == "/api/farm/summary":
            self._json(farm_service.get_summary())
            return

        if route == "/api/farm/devices":
            inc_arch = str(query.get("include_archived") or "").strip().lower() in {"1", "true", "yes"}
            self._json({
                "devices": farm_service.list_devices(
                    include_archived=inc_arch,
                    environment_kind=str(query.get("kind") or query.get("environment_kind") or ""),
                    availability=str(query.get("availability") or ""),
                    search=str(query.get("q") or ""),
                )
            })
            return

        if route == "/api/farm/profiles":
            self._json({"profiles": farm_service.list_profiles()})
            return

        if route == "/api/farm/leases":
            self._json({"leases": farm_service.list_leases(status=str(query.get("status") or "active"))})
            return

        if route == "/api/farm/appium/status":
            raw_probe = str(query.get("probe") if query.get("probe") is not None else "1").strip().lower()
            want_probe = raw_probe not in {"0", "false", "no"} and not self.server.preview
            self._json(farm_service.appium_status(probe=want_probe))
            return

        if route == "/api/farm/avds/sdk":
            self._call_avd_manager("get_sdk_status")
            return

        if route == "/api/farm/avds":
            self._call_avd_manager_list()
            return

        m_avd_snaps = re.fullmatch(r"/api/farm/avds/([^/]+)/snapshots", route)
        if m_avd_snaps:
            avd_name = unquote(m_avd_snaps.group(1))
            if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", avd_name):
                raise ValueError("Invalid AVD name.")
            raw_port = query.get("port")
            kwargs = {}
            if raw_port not in (None, ""):
                kwargs["port"] = int(raw_port)
            else:
                try:
                    avd_home = self._resolve_farm_avd_home(avd_name)
                    resolved_port = self._resolve_disposable_avd_port(avd_name, avd_home, port=None)
                    if resolved_port is not None:
                        kwargs["port"] = resolved_port
                except Exception:
                    pass
            self._call_avd_manager("list_snapshots", **kwargs)
            return

        m_farm_history = re.fullmatch(r"/api/farm/devices/([^/]+)/history", route)
        if m_farm_history:
            dev_id = unquote(m_farm_history.group(1))
            raw_limit = query.get("limit")
            limit = 100 if raw_limit in (None, "") else int(raw_limit)
            event_type = str(query.get("event_type") or "").strip()
            self._json({
                "device_id": dev_id,
                "events": farm_service.list_device_events(dev_id, limit=limit, event_type=event_type),
            })
            return

        m_farm_accounts = re.fullmatch(r"/api/farm/devices/([^/]+)/accounts", route)
        if m_farm_accounts:
            dev_id = unquote(m_farm_accounts.group(1))
            self._json({
                "device_id": dev_id,
                "accounts": farm_service.list_account_aliases(dev_id),
            })
            return

        m_farm_apps = re.fullmatch(r"/api/farm/devices/([^/]+)/apps", route)
        if m_farm_apps:
            dev_id = unquote(m_farm_apps.group(1))
            self._json(farm_service.get_app_compatibility(dev_id))
            return

        m_farm_snaps = re.fullmatch(r"/api/farm/devices/([^/]+)/snapshots", route)
        if m_farm_snaps:
            dev_id = unquote(m_farm_snaps.group(1))
            raw_limit = query.get("limit")
            limit = 50 if raw_limit in (None, "") else int(raw_limit)
            self._json({"snapshots": farm_service.list_snapshots(dev_id, limit=limit)})
            return

        m_farm_reset = re.fullmatch(r"/api/farm/devices/([^/]+)/reset-readiness", route)
        if m_farm_reset:
            dev_id = unquote(m_farm_reset.group(1))
            self._json(farm_service.get_reset_readiness(dev_id))
            return

        if route == "/api/library/bootstrap":
            self._json(library_service.build_bootstrap())
            return

        if route == "/api/library/items":
            col_id = str(query.get("collection_id") or query.get("collection") or "").strip()
            ready_raw = str(query.get("ready_only") or "").strip().lower()
            ready_only = ready_raw in {"1", "true", "yes"}
            self._json(library_service.query_items(
                collection_id=col_id,
                kind=str(query.get("kind") or ""),
                q=str(query.get("q") or ""),
                ready_only=ready_only,
                sort=str(query.get("sort") or "recent_desc"),
            ))
            return

        m_lib_item = re.fullmatch(r"/api/library/items/([^/]+)", route)
        if m_lib_item:
            item_key = unquote(m_lib_item.group(1))
            self._json(library_service.get_item_detail(item_key))
            return

        if route == "/api/library/operations":
            raw_limit = query.get("limit")
            limit = 50 if raw_limit in (None, "") else int(raw_limit)
            self._json(library_service.get_operations(limit=limit))
            return

        if farm_routes.handle_get(self, route, query):
            return

        if route.startswith("/api/synthetic-studio/"):
            status, payload, ctype = synthetic_studio.handle_synthetic_studio_route(
                "GET",
                route,
                query=query,
                output_root=wb.DATA / "synthetic_studio",
                imports_root=wb.DATA / "synthetic_imports",
                import_fn=scenario_engine.import_synthetic_bundle,
            )
            if isinstance(payload, (bytes, bytearray)):
                dl_name = ""
                if ctype == "application/zip":
                    m_dl = re.fullmatch(r"/api/synthetic-studio/(?:bundles|imports)/([^/]+)/download", route)
                    if m_dl:
                        dl_name = f"{m_dl.group(1)}.zip"
                self._send(bytes(payload), ctype, status, filename=dl_name)
            else:
                self._json(payload, status)
            return

        if route == "/api/journal/summary":
            self._json(journal_store.get_summary())
            return

        m_journal_inspector = re.fullmatch(r"/api/journal/entries/([^/]+)/inspector", route)
        if m_journal_inspector:
            entry_id = unquote(m_journal_inspector.group(1))
            self._json(journal_store.get_entry_inspector_metadata(entry_id))
            return

        m_journal_eo = re.fullmatch(r"/api/journal/runs/([^/]+)/expected-outcomes", route)
        if m_journal_eo:
            srun_id = unquote(m_journal_eo.group(1))
            self._json({"run_id": srun_id, "expected_outcomes": journal_store.get_expected_outcomes(srun_id)})
            return

        m_journal_lc = re.fullmatch(r"/api/journal/runs/([^/]+)/lifecycle-events", route)
        if m_journal_lc:
            srun_id = unquote(m_journal_lc.group(1))
            self._json({"run_id": srun_id, "events": journal_store.list_environment_lifecycle_events(run_id=srun_id)})
            return

        if re.fullmatch(r"/api/journal/runs/([^/]+)/logs", route):
            srun_id = route.split("/")[4]
            self._json(journal_store.get_run_logs(srun_id))
            return

        if route == "/api/journal/workspace":
            self._json(journal_store.get_workspace_state())
            return

        if route == "/api/journal/saved-filters":
            self._json({"saved_filters": journal_store.list_saved_filters()})
            return

        if route == "/api/journal/history":
            raw_limit = query.get("limit")
            limit = 20 if raw_limit in (None, "") else int(raw_limit)
            self._json({"history": journal_store.list_query_history(limit=limit)})
            return

        if route == "/api/journal/capture-snippet":
            raw_max_bytes = query.get("max_bytes")
            raw_max_lines = query.get("max_lines")
            max_bytes = 65536 if raw_max_bytes in (None, "") else int(raw_max_bytes)
            max_lines = 400 if raw_max_lines in (None, "") else int(raw_max_lines)
            self._json(_read_capture_snippet(
                str(query.get("url") or ""),
                max_bytes=max_bytes,
                max_lines=max_lines,
            ))
            return

        if route == "/api/journal/evidence-snippet":
            raw_max_bytes = query.get("max_bytes")
            raw_max_lines = query.get("max_lines")
            max_bytes = 16384 if raw_max_bytes in (None, "") else int(raw_max_bytes)
            max_lines = 80 if raw_max_lines in (None, "") else int(raw_max_lines)
            self._json(journal_store.read_evidence_snippet(
                str(query.get("path") or ""),
                max_bytes=max_bytes,
                max_lines=max_lines,
            ))
            return

        if route == "/api/journal/evidence-file":
            download = str(query.get("download") or "").strip().lower() in {"1", "true", "yes"}
            data, media, name = journal_store.read_evidence_image(str(query.get("path") or ""))
            safe_dl = re.sub(r"[^A-Za-z0-9._-]+", "_", name) if download else ""
            self._send(data, media, filename=safe_dl)
            return

        if route == "/api/journal":
            raw_limit = query.get("limit")
            limit = 500 if raw_limit in (None, "") else int(raw_limit)
            raw_offset = query.get("offset")
            offset = 0 if raw_offset in (None, "") else max(0, int(raw_offset))
            raw_max_seq = query.get("max_seq")
            max_seq = None if raw_max_seq in (None, "") else max(0, int(raw_max_seq))
            include_am = str(query.get("include_amendments") or "").strip().lower() in {"1", "true", "yes"}
            raw_audit = str(query.get("include_system_audit") if query.get("include_system_audit") is not None else "").strip().lower()
            include_audit = raw_audit not in {"0", "false", "no"} if raw_audit else True
            raw_ret = str(query.get("include_retracted") if query.get("include_retracted") is not None else "").strip().lower()
            include_ret = raw_ret not in {"0", "false", "no"} if raw_ret else True
            raw_arch = str(query.get("include_archived_epochs") if query.get("include_archived_epochs") is not None else "").strip().lower()
            include_arch = raw_arch not in {"0", "false", "no"} if raw_arch else True
            has_shot = str(query.get("has_screenshot") or "").strip().lower() in {"1", "true", "yes"}
            raw_dids = str(query.get("device_ids") or "").strip()
            raw_srids = str(query.get("scenario_run_ids") or "").strip()
            raw_aids = str(query.get("app_ids") or "").strip()
            raw_outs = str(query.get("outcomes") or "").strip()
            raw_cf = str(query.get("col_filters") or "").strip()
            col_filters_obj = None
            if raw_cf:
                try:
                    parsed_cf = json.loads(raw_cf)
                    if isinstance(parsed_cf, dict):
                        col_filters_obj = parsed_cf
                except ValueError as err:
                    raise ValueError(f"Invalid col_filters JSON: {err}") from err
            self._json(journal_store.list_entries(
                device_id=str(query.get("device_id") or ""),
                device_ids=[x.strip() for x in raw_dids.split(",") if x.strip()] if raw_dids else None,
                scenario_run_id=str(query.get("scenario_run_id") or ""),
                scenario_run_ids=[x.strip() for x in raw_srids.split(",") if x.strip()] if raw_srids else None,
                session_id=str(query.get("session_id") or ""),
                app_id=str(query.get("app_id") or ""),
                app_ids=[x.strip() for x in raw_aids.split(",") if x.strip()] if raw_aids else None,
                from_iso=str(query.get("from") or ""),
                to_iso=str(query.get("to") or ""),
                outcome=str(query.get("outcome") or ""),
                outcomes=[x.strip() for x in raw_outs.split(",") if x.strip()] if raw_outs else None,
                triage=str(query.get("triage") or ""),
                evidence_mode=str(query.get("evidence_mode") or ""),
                col_filters=col_filters_obj,
                entry_kind=str(query.get("entry_kind") or ""),
                search=str(query.get("search") or ""),
                include_amendments=include_am,
                limit=limit,
                offset=offset,
                sort_col=str(query.get("sort_col") or ""),
                sort_dir=str(query.get("sort_dir") or ""),
                max_seq=max_seq,
                include_system_audit=include_audit,
                include_retracted=include_ret,
                include_archived_epochs=include_arch,
                record_scope=str(query.get("record_scope") or "effective_only"),
                where_clause=str(query.get("where") or ""),
                origin_class=str(query.get("origin_class") or ""),
                has_screenshot=has_shot,
                sort_mode=str(query.get("sort_mode") or "physical"),
            ))
            return

        def _list_api_devices():
            from puma_canvas import device_provider
            provider = device_provider.get_device_provider()
            if type(provider) is device_provider.LocalAdbDeviceProvider:
                rows = wb.devices()
            elif callable(getattr(provider, "list_devices", None)):
                rows = provider.list_devices()
            else:
                rows = provider.discover_devices()
            return [{**d, "color": scenario_engine.device_color(d["id"])} for d in rows]

        getters = {
            "/api/runs": wb.runs,
            "/api/devices": _list_api_devices,
            "/api/discovery-status": wb.last_discovery_status,
            "/api/personas": farm_domain.list_personas,
            "/api/apps": wb.catalog,
            "/api/catalogue": lambda: action_catalog.full_registry(wb.RESEARCH),
            "/api/doctor": lambda: __import__("puma_canvas.doctor", fromlist=["diagnose"]).diagnose(research_root=wb.RESEARCH),
            "/api/state-models": lambda: action_catalog.app_state_models(wb.RESEARCH),
            "/api/templates": wb.templates,
            "/api/scenarios": scenario_engine.list_scenarios,
            "/api/jobs": wb.jobs,
            "/api/appium": wb.appium_health,
            "/api/fixtures": farm_domain.list_fixtures,
            "/api/timezones": lambda: {"default": canvas_tz.DEFAULT_TIMEZONE, "timezones": canvas_tz.list_timezones()},
        }
        if route in ("/api/doctor/full", "/api/runtime/status"):
            if not hmac.compare_digest(self.headers.get("X-PUMA-Token", "").encode(), TOKEN.encode()):
                self._json({"error": "Refresh PUMA Canvas and try again."}, 403)
                return
            if route == "/api/doctor/full":
                from puma_canvas import doctor as _doctor
                self._json(_doctor.run_full_doctor(
                    research_root=wb.RESEARCH,
                    recorded_locale=(query.get("recorded_locale") or None),
                    data_dir=wb.DATA,
                    platform_filter=str(query.get("platform") or "all"),
                ))
            else:
                from puma_canvas import runtime_manager as _rm
                self._json(_rm.diagnose_runtime(project_root=Path(__file__).resolve().parent))
        elif route in getters:
            self._json(getters[route]())
        elif route == "/api/reconciliations":
            self._json(farm_domain.list_reconciliations(str(query.get("status", "pending"))))
        elif route == "/api/review-tasks":
            self._json(farm_domain.list_review_tasks(str(query.get("status", "pending"))))
        elif route == "/api/accounts":
            if query.get("search_app"):
                self._json(farm_domain.search_accounts_across_phones(
                    str(query["search_app"]),
                    str(query.get("q") or ""),
                ))
            elif query.get("recipient_app"):
                with wb.transaction() as db:
                    peers = farm_domain.recipient_accounts(db, str(query["recipient_app"]), str(query.get("exclude_device") or ""))
                self._json([r for r in peers if r["status"] == "login_confirmed"])
            else:
                self._json(farm_domain.list_accounts(query.get("device_id"), query.get("epoch_id")))
        elif route == "/api/recording-sessions":
            self._json(session_recorder.list_sessions())
        elif route == "/api/recording-sessions/active":
            self._json({"session": session_recorder.active_session()})
        elif re.fullmatch(r"/api/recording-sessions/[^/]+/export\.unresolved\.json", route):
            filename, payload = session_recorder.session_unresolved_json(route.split("/")[3])
            self._send(payload, "application/json; charset=utf-8", filename=filename)
        elif route.startswith("/api/recording-sessions/") and route.endswith("/export.xlsx"):
            if not self._check_export_access():
                return
            tz_name = str(query.get("tz") or "UTC")
            filename, payload = session_recorder.session_xlsx(route.split("/")[3], tz_name=tz_name)
            self._send(payload, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", filename=filename)
        elif route.startswith("/api/recording-sessions/") and route.endswith("/export.jsonl"):
            if not self._check_export_access():
                return
            filename, payload = session_recorder.session_jsonl(route.split("/")[3])
            self._send(payload, "application/x-ndjson; charset=utf-8", filename=filename)
        elif route.startswith("/api/recording-sessions/") and route.endswith("/export.csv"):
            if not self._check_export_access():
                return
            tz_name = str(query.get("tz") or "UTC")
            filename, payload = session_recorder.session_csv(route.split("/")[3], tz_name=tz_name)
            self._send(payload, "text/csv; charset=utf-8", filename=filename)
        elif route.startswith("/api/recording-sessions/"):
            self._json(session_recorder.get_session(route.split("/")[3]))
        elif route == "/api/preflight":
            self._json(farm_domain.compute_preflight(
                str(query.get("device_id") or ""),
                str(query.get("template_id") or ""),
                int(query.get("revision") or 0),
            ))
        elif route.startswith("/api/devices/"):
            parts = route.split("/")
            dev_id = parts[3] if len(parts) >= 4 else ""
            if len(parts) == 4:
                self._json(farm_domain.get_device_workspace(
                    dev_id, str(query.get("epoch_id") or ""),
                    profile_only=query.get("view") == "canvas-profile",
                ))
            elif len(parts) == 5 and parts[4] == "activities":
                self._json(farm_domain.list_activities(
                    dev_id,
                    epoch_id=str(query.get("epoch_id") or ""),
                    activity_type=str(query.get("activity_type") or ""),
                    app_package=str(query.get("app_package") or ""),
                    source=str(query.get("source") or ""),
                    q=str(query.get("q") or ""),
                    limit=int(query.get("limit") or 50),
                    offset=int(query.get("offset") or 0),
                ))
            else:
                self._json({"error": "Device resource not found."}, 404)
        elif route == "/api/integrations":
            self._json(integration_hub.discover_device_apps(str(query.get("device_id") or "")))
        elif route == "/api/interruptions/rules":
            import interruption_registry
            self._json(interruption_registry.load_registry())
        elif route.startswith("/api/integrations/") and route.endswith("/export"):
            app_id = route.split("/")[3]
            self._json(integration_hub.export_integration_bundle(app_id, wb.RESEARCH))
        elif route.startswith("/api/integrations/") and route.endswith("/history"):
            app_id = route.split("/")[3]
            self._json({"app_id": app_id, "history": integration_hub.list_compatibility_history(app_id)})
        elif re.fullmatch(r"/api/blueprint-books/[^/]+/export", route):
            self._json(blueprints.export_blueprint_book(route.split("/")[3]))
        elif route == "/api/blueprints":
            self._json(blueprints.list_books_and_blueprints(
                search=str(query.get("q") or ""),
                book_id=str(query.get("book_id") or ""),
                category=str(query.get("category") or ""),
            ))
        elif route.startswith("/api/blueprints/") and route.endswith("/export"):
            self._json(blueprints.export_blueprint_package(
                route.split("/")[3],
                revision=int(query.get("revision") or 0),
            ))
        elif route.startswith("/api/blueprints/") and route.endswith("/campaign-contract"):
            self._json(blueprints.blueprint_campaign_contract(
                route.split("/")[3],
                revision=int(query.get("revision") or 0),
            ))
        elif route.startswith("/api/blueprints/"):
            self._json(blueprints.get_blueprint(
                route.split("/")[3],
                revision=int(query.get("revision") or 0),
            ))
        elif route.startswith("/api/scenarios/from-template/"):
            tpl_id = route.split("/")[-1]
            self._json(scenario_engine.template_to_scenario(tpl_id))
        elif route.startswith("/api/scenarios/") and route.endswith("/script.py"):
            scn_id = route.split("/")[3]
            self._send(scenario_engine.compile_scenario_to_python(scn_id).encode(), "text/x-python; charset=utf-8",
                       filename=f"puma-scenario-{scn_id[:10]}.py")
        elif route.startswith("/api/scenarios/") and route.endswith("/runs"):
            self._json(scenario_engine.list_scenario_runs(route.split("/")[3]))
        elif route.startswith("/api/scenarios/"):
            self._json(scenario_engine.get_scenario(route.split("/")[-1]))
        elif route == "/api/scenario-runs":
            self._json(scenario_engine.list_all_scenario_runs(
                q=str(query.get("q") or ""),
                status=str(query.get("status") or ""),
                review=str(query.get("review") or ""),
                channel=str(query.get("channel") or ""),
                scenario_id=str(query.get("scenario_id") or ""),
                limit=int(query.get("limit") or 200),
            ))
        elif route.startswith("/api/scenario-runs/"):
            parts = route.split("/")
            if len(parts) == 4:
                run_obj = scenario_engine.get_scenario_run(parts[3])
                notes = []
                with wb.transaction() as db:
                    has_tbl = db.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='scenario_run_operator_notes'"
                    ).fetchone()
                    if has_tbl:
                        for nrow in db.execute(
                            """SELECT id, scenario_run_id, node_id, prompt_kind, prompt_text,
                                      action_taken, recorded_utc, operator_reported, independently_observed
                                 FROM scenario_run_operator_notes
                                WHERE scenario_run_id = ?
                                ORDER BY recorded_utc ASC, rowid ASC""",
                            (parts[3],),
                        ).fetchall():
                            notes.append({
                                "id": nrow["id"],
                                "scenario_run_id": nrow["scenario_run_id"],
                                "node_id": nrow["node_id"],
                                "prompt_kind": nrow["prompt_kind"],
                                "prompt_text": nrow["prompt_text"],
                                "action_taken": nrow["action_taken"],
                                "recorded_utc": nrow["recorded_utc"],
                                "operator_reported": True,
                                "independently_observed": False,
                            })
                run_obj["operator_notes"] = notes
                self._json(run_obj)
            elif len(parts) == 5 and parts[4] == "intervention":
                self._json(scenario_engine.get_run_intervention_state(parts[3]))
            elif len(parts) == 5 and parts[4] == "export.csv":
                tz_name = str(query.get("tz") or "UTC")
                fname, data = export.make_scenario_run_csv(parts[3], tz_name=tz_name)
                self._send(data, "text/csv; charset=utf-8", filename=fname)
            elif len(parts) == 5 and parts[4] == "export.jsonl":
                fname, data = export.make_scenario_run_jsonl(parts[3])
                self._send(data, "application/x-ndjson; charset=utf-8", filename=fname)
            elif len(parts) == 5 and parts[4] == "export.xlsx":
                tz_name = str(query.get("tz") or "UTC")
                fname, data = export.make_scenario_run_workbook(parts[3], tz_name=tz_name)
                self._send(
                    data,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    filename=fname,
                )
            elif len(parts) == 5 and parts[4] == "export.json":
                fname, manifest = export.make_scenario_run_manifest(parts[3])
                self._send(
                    json.dumps(manifest, indent=2, ensure_ascii=False).encode(),
                    "application/json; charset=utf-8",
                    filename=fname,
                )
            elif len(parts) == 5 and parts[4] == "export-package.zip":
                tz_name = str(query.get("tz") or "UTC")
                fname, data = export.make_scenario_run_evidence_package(parts[3], tz_name=tz_name)
                self._send(data, "application/zip", filename=fname)
            else:
                self._json({"error": "Execution action not found."}, 404)
        elif re.fullmatch(r"/api/compatibility-runs/compat-[0-9a-f]{32}", route):
            self._json(compatibility_execution.get(route.split("/")[3]))
        elif route.startswith("/api/scenario-tests/"):
            self._json(scenario_engine.get_scenario_test(route.split("/")[-1]))
        elif route.startswith("/api/templates/") and route.endswith("/revisions"):
            parts = route.split("/")
            if len(parts) != 5:
                raise ValueError("Invalid template ID.")
            self._json(farm_domain.list_template_revisions(parts[3]))
        elif route.startswith("/api/app-profile/"):
            parts = route.split("/")
            if len(parts) != 5:
                raise ValueError("Invalid app profile.")
            self._json(wb.device_app_profile(parts[3], parts[4]))
        elif re.fullmatch(r"/api/runs/([^/]+)/artifacts/(\d+)/download", route):
            parts = route.split("/")
            fname, mime, data = export.make_native_artifact_download(parts[3], int(parts[5]))
            self._send(data, mime, filename=fname)
        elif route.startswith("/api/runs/"):
            self._json(wb.get_run(route.split("/")[-1]))
        elif route.startswith("/api/capture/"):
            parts = route.split("/")
            if len(parts) != 5 or not parts[-1].isdigit():
                raise ValueError("Invalid capture reference.")
            artifacts = wb.get_run(parts[3])["artifacts"]
            index = int(parts[4])
            if not 0 <= index < len(artifacts):
                raise LookupError("Capture not found.")
            artifact = artifacts[index]
            file = Path(artifact["path"])
            name = file.name
            is_gtl_log = artifact["kind"] == "Log" and (
                name in GTL_LOG_NAMES
                or file.suffix.lower() == ".gtl"
                or ("gtl" in name.lower() and file.suffix.lower() in {".log", ".txt", ".gtl"})
            )
            is_ui_xml = artifact["kind"] == "UI hierarchy" and file.suffix.lower() == ".xml"
            media = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}.get(file.suffix.lower())
            is_screenshot = artifact["kind"] == "Screenshot" and bool(media)
            if not (is_gtl_log or is_ui_xml or is_screenshot):
                raise ValueError("This capture cannot be previewed.")
            if not file.is_file():
                raise LookupError("The registered capture file is unavailable.")
            with file.open("rb") as handle:
                # Bound the read as the file may grow after it is selected.
                data = handle.read(CAPTURE_MAX_BYTES + 1)
            if len(data) > CAPTURE_MAX_BYTES:
                raise ValueError("This capture cannot be previewed.")
            if not artifact.get("sha256") or hashlib.sha256(data).hexdigest() != artifact["sha256"]:
                raise ValueError("The capture changed since import.")
            download = query.get("download") == "1"
            if is_gtl_log:
                self._send(data, "text/plain; charset=utf-8", filename=name if download else "")
            elif is_ui_xml:
                self._send(data, "application/xml; charset=utf-8", filename=name if download else "")
            else:
                self._send(data, media, filename=name if download else "")
        elif route.startswith("/api/evidence-preview/"):
            evd_id = route.split("/")[-1]
            with wb.transaction() as db:
                row = db.execute("SELECT * FROM evidence_artifacts WHERE id = ?", (evd_id,)).fetchone()
            if not row:
                raise LookupError("Evidence artifact not found.")
            file = Path(row["absolute_path"])
            media = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}.get(file.suffix.lower())
            if not file.is_file() or not media or file.stat().st_size > 24 * 1024 * 1024:
                raise ValueError("This evidence file cannot be previewed.")
            data = file.read_bytes()
            if not row["sha256"] or hashlib.sha256(data).hexdigest() != row["sha256"]:
                raise ValueError("Evidence SHA-256 mismatch detected.")
            self._send(data, media)
        elif route.startswith("/api/console/"):
            self._json({"console": wb.console(route.split("/")[-1])})
        elif route == "/api/export.xlsx" or route.startswith("/api/export.xlsx/"):
            run_id = route.split("/")[-1] if route.startswith("/api/export.xlsx/") else None
            tz_name = str(query.get("tz") or "UTC")
            wb_bytes = (
                export.make_workbook(run_id=run_id, tz_name=tz_name)
                if run_id is not None
                else export.make_workbook(allow_all_runs=True, tz_name=tz_name)
            )
            self._send(wb_bytes,
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       filename=f"PUMA-run-{run_id[:8]}.xlsx" if run_id else "PUMA-results.xlsx")
        elif route.startswith("/api/export/device/"):
            tail = route.split("/")[-1]
            if tail.endswith(".xlsx"):
                dev_id = tail[:-5]
                tz_name = str(query.get("tz") or "UTC")
                self._send(export.make_device_workbook(dev_id, epoch_id=str(query.get("epoch_id") or ""), tz_name=tz_name),
                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           filename=f"PUMA-device-{dev_id[:10]}.xlsx")
            elif tail.endswith(".json"):
                dev_id = tail[:-5]
                manifest = export.make_json_manifest("device", dev_id, epoch_id=str(query.get("epoch_id") or ""))
                self._send(json.dumps(manifest, indent=2, ensure_ascii=False).encode(),
                           "application/json; charset=utf-8",
                           filename=f"PUMA-device-{dev_id[:10]}-manifest.json")
            else:
                self._json({"error": "Unsupported export format."}, 404)
        elif route.startswith("/api/export/run/") and route.endswith(".json"):
            run_id = route.split("/")[-1][:-5]
            manifest = export.make_json_manifest("run", run_id)
            self._send(json.dumps(manifest, indent=2, ensure_ascii=False).encode(),
                       "application/json; charset=utf-8",
                       filename=f"PUMA-run-{run_id[:10]}-manifest.json")
        elif route == "/api/catalog/audit":
            defs = action_catalog.definitions(wb.RESEARCH)
            self._json(presentation_catalog.audit_catalog(defs))
        elif route == "/api/pickers/location/config":
            self._json(location_provider.get_location_config())
        elif route == "/api/pickers/location/search":
            self._json(location_provider.search_places(str(query.get("q") or ""), int(query.get("limit") or 6)))
        elif route == "/api/pickers/location/reverse":
            lat = float(query.get("lat") or 0)
            lon = float(query.get("lon") or 0)
            self._json(location_provider.reverse_geocode(lat, lon))
        elif route.startswith("/api/pickers/location/tile/"):
            parts = route.split("/")
            if len(parts) == 8 and parts[7].endswith(".png"):
                try:
                    z = int(parts[5])
                    x = int(parts[6])
                    y = int(parts[7][:-4])
                except ValueError:
                    self._json({"error": "Invalid tile coordinates."}, 400)
                    return
                png = location_provider.fetch_tile(z, x, y)
                if png is not None:
                    self._send(png, "image/png")
                else:
                    self._send(b"", "image/png", 204)
            else:
                self._json({"error": "Tile not found."}, 404)
        elif route.startswith("/api/script/"):
            parts = route.split("/")
            if len(parts) != 5:
                raise ValueError("Invalid template revision.")
            template = wb.get_template(parts[3], int(parts[4]))
            self._send(wb.python_script(template).encode(), "text/x-python; charset=utf-8",
                       filename=f"puma-{template.get('app_id', 'template')}-r{template['revision']}.py")
        else:
            self._json({"error": "Page not found."}, 404)

    def do_POST(self) -> None:
        self._handle(self._post)

    def do_DELETE(self) -> None:
        self._handle(self._delete)

    def _check_token(self) -> bool:
        if not hmac.compare_digest(self.headers.get("X-PUMA-Token", "").encode(), TOKEN.encode()):
            self._json({"error": "Refresh PUMA Canvas and try again."}, 403)
            return False
        return True

    def _check_export_access(self) -> bool:
        """Require X-PUMA-Token and block cross-site browser export requests."""
        fetch_site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if fetch_site and fetch_site != "same-origin":
            self._json({"error": "Cross-site export requests are not permitted."}, 403)
            return False
        return self._check_token()

    def _delete(self, route: str, query: dict) -> None:
        if not self._check_token():
            return
        m_ver_exc = re.fullmatch(r"/api/version-exceptions/([^/]+)", route)
        if m_ver_exc:
            self._require_live("Forget saved version exception")
            exc_id = unquote(m_ver_exc.group(1)).strip()
            revoked = scenario_engine.forget_version_exception(exc_id, reason="operator_forgot")
            revoked_flag = bool(revoked.get("revoked", False)) if isinstance(revoked, dict) else bool(revoked)
            self._json({"ok": True, "id": exc_id, "revoked": revoked_flag}, 200)
            return
        if re.fullmatch(r"/api/journal/saved-filters/([^/]+)", route):
            filter_id = route.split("/")[4]
            self._json({"saved_filters": journal_store.delete_saved_filter(filter_id)}, 200)
            return
        if route.startswith("/api/synthetic-studio/"):
            status, payload, ctype = synthetic_studio.handle_synthetic_studio_route(
                "DELETE",
                route,
                query=query,
                output_root=wb.DATA / "synthetic_studio",
                imports_root=wb.DATA / "synthetic_imports",
            )
            if isinstance(payload, (bytes, bytearray)):
                self._send(bytes(payload), ctype, status)
            else:
                self._json(payload, status)
            return
        m_lib_col_item = re.fullmatch(r"/api/library/collections/([^/]+)/items/([^/]+)", route)
        if m_lib_col_item:
            cid = unquote(m_lib_col_item.group(1))
            item_key = unquote(m_lib_col_item.group(2))
            self._json(library_service.remove_item_from_collection(cid, item_key), 200)
            return
        m_lib_col = re.fullmatch(r"/api/library/collections/([^/]+)", route)
        if m_lib_col:
            cid = unquote(m_lib_col.group(1))
            self._json(library_service.delete_collection(cid), 200)
            return
        self._json({"error": "Resource not found."}, 404)

    def _require_live(self, action_name: str) -> None:
        if self.server.preview:
            raise PermissionError(
                f"Preview mode is isolated and execution-disabled: '{action_name}' cannot run on devices in preview mode."
            )

    def _call_avd_manager_list(self) -> None:
        import importlib
        import inspect
        try:
            avd_manager = importlib.import_module("puma_canvas.avd_manager")
        except ImportError:
            self._json({"error": "AVD manager module is not available in this build.", "available": False}, 501)
            return
        fn = getattr(avd_manager, "list_all_avds", None)
        kwargs: dict = {"avd_home": wb.DATA / "farm-avds", "include_host": True}
        if callable(fn):
            try:
                sig = inspect.signature(fn)
                if "registry_path" in sig.parameters:
                    kwargs["registry_path"] = wb.DATA / "farm_avd_roots.json"
            except (TypeError, ValueError):
                pass
        self._call_avd_manager("list_all_avds", **kwargs)

    def _resolve_disposable_avd_port(self, avd_name: str, avd_home: Path, *, port: int | None = None) -> int | None:
        try:
            import importlib
            avd_manager = importlib.import_module("puma_canvas.avd_manager")
        except ImportError:
            self._json(
                {
                    "error": "AVD manager module is not available in this build.",
                    "available": False,
                },
                501,
            )
            return None
        resolver = getattr(avd_manager, "resolve_running_disposable_avd_port", None)
        if not callable(resolver):
            self._json(
                {
                    "error": "AVD manager does not support verified running port resolution.",
                    "available": False,
                },
                501,
            )
            return None
        safety_exc = getattr(avd_manager, "AvdSafetyError", PermissionError)
        avd_exc = getattr(avd_manager, "AvdError", RuntimeError)
        try:
            return int(resolver(avd_name, avd_home, port=port))
        except safety_exc as err:
            self._json({"error": str(err)}, 403)
            return None
        except avd_exc as err:
            self._json({"error": str(err)}, 400)
            return None

    def _resolve_farm_avd_home(self, avd_name: str) -> Path:
        default_home = wb.DATA / "farm-avds"
        try:
            import importlib
            avd_manager = importlib.import_module("puma_canvas.avd_manager")
        except ImportError:
            return default_home
        resolver = getattr(avd_manager, "resolve_farm_avd_home", None)
        if callable(resolver):
            safety_exc = getattr(avd_manager, "AvdSafetyError", PermissionError)
            try:
                return resolver(
                    avd_name,
                    default_home,
                    registry_path=wb.DATA / "farm_avd_roots.json",
                )
            except safety_exc as err:
                raise PermissionError(str(err)) from err
            except (ValueError, RuntimeError):
                pass
        return default_home

    def _call_avd_manager(self, func_name: str, *args, status: int = 200, **kwargs) -> bool:
        try:
            import importlib
            avd_manager = importlib.import_module("puma_canvas.avd_manager")
        except ImportError:
            self._json(
                {
                    "error": "AVD manager module is not available in this build.",
                    "available": False,
                },
                501,
            )
            return False
        fn = getattr(avd_manager, func_name, None)
        if not callable(fn):
            self._json(
                {
                    "error": f"AVD manager does not implement '{func_name}'.",
                    "available": False,
                },
                501,
            )
            return False
        safety_exc = getattr(avd_manager, "AvdSafetyError", PermissionError)
        avd_exc = getattr(avd_manager, "AvdError", RuntimeError)
        try:
            result = fn(*args, **kwargs)
        except safety_exc as err:
            self._json({"error": str(err)}, 403)
            return False
        except avd_exc as err:
            self._json({"error": str(err)}, 400)
            return False
        if isinstance(result, list) and func_name == "list_snapshots":
            result = {"snapshots": result}
        self._json(result, status)
        return True

    def _post(self, route: str, query: dict) -> None:
        if not hmac.compare_digest(self.headers.get("X-PUMA-Token", "").encode(), TOKEN.encode()):
            self._json({"error": "Refresh PUMA Canvas and try again."}, 403)
            return
        if self.headers.get("Transfer-Encoding") and "Content-Length" not in self.headers:
            self._json({"error": "Content-Length header is required."}, 411)
            return
        raw_cl = self.headers.get("Content-Length")
        if raw_cl is None or not str(raw_cl).strip():
            self._json({"error": "Content-Length header is required."}, 400)
            return
        raw_cl_s = str(raw_cl).strip()
        if not re.fullmatch(r"\d+", raw_cl_s):
            self._json({"error": "Invalid Content-Length header."}, 400)
            return
        size = int(raw_cl_s)
        _is_control_route = (
            (route.startswith("/api/scenario-runs/") and route.endswith(("/intervention/decide", "/cancel", "/operator-note")))
            or (route.startswith("/api/jobs/") and route.endswith("/cancel"))
            or route == "/api/cancel"
        )
        if route == "/api/synthetic/upload-dataset":
            max_body = UPLOAD_DATASET_MAX_BODY_BYTES
        elif _is_control_route:
            max_body = 256 * 1024
        else:
            max_body = 24 * 1024 * 1024
        if size > max_body:
            self._json({"error": "Request body exceeds the maximum permitted size."}, 413)
            return
        if route in {"/api/prepared-files/create", "/api/prepared-files/list", "/api/prepared-files/pack"}:
            if self.server.preview:
                raise PermissionError("Prepared test files belong to a Normal local workspace.")
            if self.headers.get_content_type() != "application/json" or size > 4096:
                raise ValueError("Supply only the small saved reference, not a file or path.")
            def unique(pairs):
                result=dict(pairs)
                if len(result)!=len(pairs):
                    raise ValueError("An image selector cannot contain duplicate keys.")
                return result
            raw=self.rfile.read(size)
            if len(raw)!=size:
                raise ValueError("Incomplete saved reference.")
            request=json.loads(raw, object_pairs_hook=unique)
            from puma_canvas import prepared_file_chain as files
            with wb.transaction() as db:
                if route.endswith("/create"):
                    self._json(files.produce(db, request))
                elif route.endswith("/list"):
                    self._json(files.available(db, request))
                else:
                    package=files.consume(db, request)
                    name="prepared-image-" + package.manifest["preparation_id"][:12] + ".zip"
                    self._send(package.data,"application/zip",filename=name)
            return
        if route in {"/api/packages/check", "/api/pumax/check", "/api/pumax/attempts", "/api/pumax/export-attempt", "/api/pumax/export-streams"}:
            if self.headers.get_content_type() != "application/zip":
                raise ValueError("Choose a Canvas run ZIP or .pumax.")
            data = self.rfile.read(size)
            if len(data) != size:
                raise ValueError("The package could not be read in full.")
            expected = self.headers.get("X-Canvas-SHA256") or None
            if route in {"/api/pumax/attempts", "/api/pumax/export-attempt", "/api/pumax/export-streams"}:
                from pumax_selected import list_direct_attempts, package_selected_attempt, package_selected_streams
                selection = list_direct_attempts(data, expected_archive_sha256=expected or "")
                if route == "/api/pumax/attempts":
                    self._json(selection)
                    return
                if route == "/api/pumax/export-streams":
                    request = query.get("selection")
                    if not isinstance(request, str) or not re.fullmatch(r"[0-9]{1,7}(,[0-9]{1,7}){1,23}", request):
                        raise ValueError("Choose 2–24 exact attempt indexes from the checked source.")
                    indexes = [int(value) for value in request.split(",")]
                    if len(set(indexes)) != len(indexes) or max(indexes) >= len(selection["attempts"]):
                        raise ValueError("Select distinct recorded direct attempts from this exact source.")
                    keys = [(selection["attempts"][i]["node"], selection["attempts"][i]["attempt"]) for i in indexes]
                    output = io.BytesIO()
                    result = package_selected_streams(data, output, expected_archive_sha256=expected,
                        execution_id=selection["execution"], revision=selection["revision"], attempt_keys=keys)
                    if output.getbuffer().nbytes > 24 * 1024 * 1024:
                        raise ValueError("This selection is too large to check in Canvas. Select fewer attempts or use the CLI.")
                    self._send(output.getvalue(), "application/zip",
                               filename=f"run-streams-{result['archive_sha256'][:12]}.pumax")
                    return
                requested = query.get("selection")
                if not isinstance(requested, str) or not re.fullmatch(r"[0-9]{1,7}", requested):
                    raise ValueError("Select one direct attempt from the checked source.")
                index = int(requested)
                if index >= len(selection["attempts"]):
                    raise ValueError("That direct attempt is not in the checked source.")
                item = selection["attempts"][index]
                output = io.BytesIO()
                result = package_selected_attempt(data, output, expected_archive_sha256=expected,
                    execution_id=selection["execution"], revision=selection["revision"],
                    node_id=item["node"], native_attempt_id=item["attempt"])
                self._send(output.getvalue(), "application/zip",
                           filename=f"attempt-{result['archive_sha256'][:12]}.pumax")
            elif route == "/api/pumax/check":
                from puma_canvas.pumax import verify_package
                if expected and not re.fullmatch(r"[a-fA-F0-9]{64}", expected):
                    raise ValueError("The original archive SHA-256 must be 64 hexadecimal characters.")
                result = verify_package(io.BytesIO(data))
                archive_digest = hashlib.sha256(data).hexdigest()
                matched = archive_digest == expected.lower() if expected else None
                result.update(archive_sha256=archive_digest, matches_archive_sha256=matched)
                if matched is False:
                    result["valid"] = False
                    result["selected_source_claim"] = None
                    result.pop("parent_source_claim", None)
                    result.pop("attempts", None)
                self._json(result)
            else:
                self._json(check_package.check(data, sha256=expected))
            return
        body = json.loads(self.rfile.read(size))
        if not isinstance(body, dict):
            raise ValueError("Expected an object.")

        if route in {"/api/scenarios/review-normal-setup", "/api/scenarios/generate-normal-profile"}:
            self._require_live("Offline Normal setup review")
            import base64
            from puma_canvas.normal_lifecycle import review_status
            from puma_canvas.normal_setup import decode_proof, generate_launch_profiles, review_binding
            from puma_canvas.test_device_registry import require_current_pledge
            generate = route.endswith("generate-normal-profile")
            expected = {"roles","evidence","baselines","approve_lifecycle"} if generate else {"roles","evidence"}
            if set(body) != expected or size > (360_000 if generate else 180_000) or not isinstance(body["roles"], list) or not isinstance(body["evidence"], dict):
                raise ValueError("Choose up to two existing test phones and optionally supply one proof per phone.")
            if len(body["roles"]) not in (1, 2) or len(body["evidence"]) > 2:
                raise ValueError("Select one or two distinct test phones.")
            proofs = {}
            for did, item in body["evidence"].items():
                if not isinstance(item, dict) or set(item) != {"record","retained_sha256"} or not all(isinstance(v,str) for v in item.values()):
                    raise ValueError("Supply one observation and a separately retained digest.")
                proofs[did] = decode_proof(base64.b64decode(item["record"], validate=True), item["retained_sha256"])
            devices = {d["id"]:d for d in wb.devices()}
            registered, cleanup = set(), {}
            ids = {r["device_id"] for r in body["roles"] if isinstance(r, dict) and isinstance(r.get("device_id"), str)
                   and re.fullmatch("[a-f0-9]{64}", r["device_id"])}
            with wb.transaction() as db:
                for did in ids & devices.keys():
                    phone = devices[did]
                    try:
                        require_current_pledge(db, did, serial=phone["serial"])
                        registered.add(did)
                    except (LookupError, PermissionError):
                        continue
                    cleanup[did] = review_status(wb.DATA, serial=phone["serial"], hardware_sha256=did)["quarantine_pending"]
            pre = runtime_preflight(wb.RESEARCH)
            reviewed = dict(roles=body["roles"], devices=devices, proofs=proofs, registered=registered,
                            cleanup=cleanup, runtime={
                                "lock_matches":pre["windows_lock"]["status"]=="matches",
                                "puma_pin_matches":pre["puma_comparison"]=="matches",
                            })
            if generate:
                from datetime import datetime, timezone
                if os.name != "nt":
                    raise PermissionError("Generate launch inputs from the intended isolated Windows installation.")
                baselines = body["baselines"]
                if (not isinstance(baselines, dict) or len(baselines) not in (1,2)
                        or not all(isinstance(data,str) for data in baselines.values())):
                    raise ValueError("Select one exact original before-state file for each selected phone.")
                parsed = generate_launch_profiles(
                    **reviewed,
                    baselines={did:base64.b64decode(encoded, validate=True) for did,encoded in baselines.items()},
                    data_directory=str(wb.DATA.resolve()),
                    runtime_lock_sha256=hashlib.sha256((wb.PROJECT / _WIN_LOCK).read_bytes()).hexdigest(),
                    now=datetime.now(timezone.utc), operator_approved_standard_lifecycle=body["approve_lifecycle"],
                )
                import zipfile
                out = io.BytesIO()
                with zipfile.ZipFile(out,"w",compression=zipfile.ZIP_DEFLATED) as archive:
                    for leaf, raw in parsed["profiles"].items():
                        archive.writestr(leaf,raw)
                    archive.writestr("reviewed-launch-parameters.json",json.dumps(parsed["launch_parameters"],indent=2))
                archive_bytes=out.getvalue()
                self._json({"launch_zip":base64.b64encode(archive_bytes).decode("ascii"),
                            "archive_sha256":hashlib.sha256(archive_bytes).hexdigest(),
                            "run_authorized":False, "physical_readback_verified":False})
            else:
                self._json(review_binding(**reviewed))
        elif route == "/api/scenarios/review-cleanup":
            self._require_live("Offline cleanup review")
            import base64
            from puma_canvas.normal_lifecycle import historical_cleanup_attempt, review_cleanup_receipt, review_status
            fields = {"device_id", "baseline", "baseline_sha256", "observation", "observation_sha256"}
            historical = fields | {"scenario_run_id", "receipt_id"}
            scoped = set(body) == historical
            if (set(body) != fields and not scoped) or size > 180_000:
                raise ValueError("Choose the two small cleanup records and their separately retained SHA-256 values.")
            if not all(isinstance(value, str) for value in body.values()):
                raise ValueError("Enter the exact selected test phone and both retained digests.")
            def unknown_history():
                self._json({"status": "historical_scope_unknown", "marker_changed": False, "reuse_authorized": False,
                            "message": "Current cleanup status for this attempt is unknown. Keep any hold in place and use the approved local cleanup procedure with the exact original records."})

            try:
                phone = next((phone for phone in wb.devices() if phone["id"] == body["device_id"]), None)
            except sqlite3.Error:
                if not scoped:
                    raise
                unknown_history()
                return
            if not phone or phone.get("device_origin") != "physical" or phone.get("is_synthetic"):
                if scoped:
                    unknown_history()
                    return
                raise ValueError("Choose an existing registered physical test phone.")
            if scoped:
                try:
                    with wb.transaction() as db:
                        attempt = historical_cleanup_attempt(db, scenario_run_id=body["scenario_run_id"],
                                                             receipt_id=body["receipt_id"], device=phone)
                except sqlite3.Error:
                    unknown_history()
                    return
                if not attempt:
                    unknown_history()
                    return
            try:
                status = review_status(wb.DATA, serial=phone["serial"], hardware_sha256=phone["id"])
            except (OSError, ValueError, PermissionError):
                if not scoped:
                    raise
                unknown_history()
                return
            if scoped and (status.get("state") != "needs_independent_cleanup_review"
                           or status.get("admission", {}).get("attempt") != attempt):
                unknown_history()
                return
            try:
                before, observation = (base64.b64decode(body[k], validate=True) for k in ("baseline", "observation"))
            except ValueError as error:
                raise ValueError("One of the selected records could not be read.") from error
            result = review_cleanup_receipt(
                status, baseline_bytes=before, baseline_sha256=body["baseline_sha256"],
                post_bytes=observation, independently_retained_sha256=body["observation_sha256"],
            )
            if scoped:
                result["historical_scope"] = {"scenario_run_id": body["scenario_run_id"], "receipt_id": body["receipt_id"],
                                              "device_id": phone["id"], "attempt": attempt}
            self._json(result)
        elif route == "/api/verification/preview-mapping":
            import base64
            from puma_canvas.verification.adapters.csv_generic import preview_mapping
            if set(body) != {"source", "mapping", "source_format"} or size > 1_580_000:
                raise ValueError("Select the original CSV/TSV and one explicit mapping.")
            if body["source_format"] not in ("csv", "tsv") or any(not isinstance(body[k], str) for k in ("source","mapping")):
                raise ValueError("Choose explicit delimited text inputs.")
            source, mapping = (base64.b64decode(body[key], validate=True) for key in ("source","mapping"))
            if len(source) > 1024 * 1024 or len(mapping) > 128 * 1024:
                raise ValueError("A mapping preview file exceeds the browser limit.")
            try:
                self._json(preview_mapping(source, mapping, body["source_format"]))
            except RecursionError as error:
                raise ValueError("A mapping document is nested too deeply.") from error
        elif route == "/api/verification/compare-versions":
            import base64
            from puma_canvas.regression.diff import compare_versions
            files = ("expected", "previous", "current", "scope")
            labels = ("previous_label", "current_label")
            if set(body) != set(files + labels) or size > 5_620_000:
                raise ValueError("Choose both typed reports and the same frozen expectation and scope.")
            if any(not isinstance(body[k], str) for k in files + labels):
                raise ValueError("Supply exact typed files and explicit version labels.")
            blobs = {key: base64.b64decode(body[key], validate=True) for key in files}
            if any(len(value) > 1_048_576 for value in blobs.values()):
                raise ValueError("A version comparison file exceeds the browser limit.")
            try:
                result = compare_versions(**blobs, **{key: body[key] for key in labels})
            except RecursionError as error:
                raise ValueError("A version comparison document is nested too deeply.") from error
            self._json(result)
        elif route == "/api/verification/compare-typed":
            import base64
            from puma_canvas.verification.report import compare_blobs, html_report, xlsx_report
            direct = set(body) == {"expected", "decoded", "scope"}
            mapped = set(body) == {"expected", "source", "mapping", "source_format", "scope"}
            if not (direct or mapped) or size > 4_390_000:
                raise ValueError("Choose the exact typed comparison files or a CSV/TSV/JSON plus its mapping.")
            blobs = {}
            for role, received in body.items():
                if role == "source_format":
                    continue
                if not isinstance(received, str) or len(received) > 1_398_104:
                    raise ValueError("A comparison file exceeds the browser limit.")
                value = base64.b64decode(received, validate=True)
                if len(value) > (128 * 1024 if role == "mapping" else 1024 * 1024):
                    raise ValueError("A comparison file exceeds the browser limit.")
                blobs[role] = value
            try:
                if direct:
                    result = compare_blobs(blobs, max_input_bytes=1_048_576)
                else:
                    from puma_canvas.verification.adapters.csv_generic import compare_mapped_blobs
                    if body["source_format"] not in ("csv", "tsv", "json"):
                        raise ValueError("Select the exact original report format.")
                    result = compare_mapped_blobs(blobs, body["source_format"], max_input_bytes=2_097_152)
            except RecursionError as error:
                raise ValueError("A comparison document is nested too deeply.") from error
            format_option = query.get("format")
            if format_option == "xlsx":
                workbook = xlsx_report(result)
                self._send(workbook, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           filename="canvas-typed-comparison.xlsx")
                return
            if format_option is not None:
                raise ValueError("Select the supported comparison report format.")
            report = html_report(result)
            if len(report.encode()) > 12 * 1024 * 1024:
                raise ValueError("This browser result is too large. Compare one declared kind at a time.")
            rows = result.pop("results")
            self._json({**result, "results": rows[:150], "total_result_rows": len(rows), "standalone_html": report})
        elif route == "/api/upstream-updates/check":
            checker = self._upstream_checker()
            checker.request()
            self._json(checker.status())
        elif route == "/api/upstream-updates/settings":
            checker = self._upstream_checker()
            checker.configure(body.get("automatic"))
            self._json(checker.status())
        elif route == "/api/upstream-updates/acknowledge":
            checker = self._upstream_checker()
            checker.acknowledge(body.get("key"), body.get("disposition"))
            self._json(checker.status())
        elif route == "/api/import":
            self._require_live("Import external runs")
            raw_path = str(body.get("path", "")).strip().strip('"')
            if not raw_path:
                raise ValueError("Enter a local folder or result file path.")
            path = Path(raw_path).expanduser()
            if not path.is_absolute():
                raise ValueError("Use an absolute local path.")
            resolved_path = path.resolve(strict=False)
            allowed_roots = [wb.DATA.resolve(), wb.PROJECT.resolve()]
            if wb.RESEARCH is not None:
                allowed_roots.append(wb.RESEARCH.resolve())
            if not any(resolved_path.is_relative_to(root) for root in allowed_roots):
                raise PermissionError(
                    "Import path must be inside the workspace, data directory, or configured research directory."
                )
            self._json(wb.import_runs(resolved_path, str(body.get("app_id") or "")))
        elif route == "/api/import-history":
            self._json(wb.import_history())
        elif route in {"/api/discover", "/api/devices/discover"}:
            from puma_canvas import device_provider
            provider = device_provider.get_device_provider()
            if type(provider) is not device_provider.LocalAdbDeviceProvider:
                found = provider.discover_devices()
            else:
                self._require_live("ADB discovery")
                reviewed = [os.environ[key] for key in ("PUMA_NORMAL_PROBE_USB", "PUMA_NORMAL_PROBE_WIFI") if os.environ.get(key)]
                for endpoint in reviewed:
                    wb.discover_reviewed_usb(endpoint)
                found = wb.devices() if reviewed else wb.discover_devices()
            disc_hdr = _discovery_status_header_value(wb.last_discovery_status())
            self._json(found, headers={"X-PUMA-Discovery-Status": disc_hdr})
        elif route == "/api/devices":
            self._json(farm_domain.register_device(body), 201)
        elif re.fullmatch(r"/api/devices/[0-9a-f]{64}/clear-direct-hold", route):
            self._require_live("Clear Quick Run phone hold")
            dev_id = route.split("/")[3]
            if not isinstance(body, dict) or body.get("confirm") is not True:
                raise ValueError("Confirm that you have checked this phone before clearing the hold.")
            if os.environ.get("PUMA_NORMAL_BENCH_PROFILE_SHA256"):
                raise PermissionError("Strict bench holds cannot be cleared through Quick Run.")
            from puma_canvas.normal_bench import load_profile as _load_bench
            try:
                _active_bench = _load_bench(wb.DATA, project=wb.PROJECT)
            except PermissionError:
                _active_bench = None
            if _active_bench is not None:
                raise PermissionError("Strict bench holds cannot be cleared through Quick Run.")
            dev = next((d for d in wb.devices() if d.get("id") == dev_id), None)
            if not dev:
                raise LookupError("Phone not found.")
            if dev.get("is_synthetic") or dev.get("device_origin") != "physical":
                raise PermissionError("Only registered physical test phones have Quick Run holds.")
            from device_ownership import DeviceBusy
            from puma_canvas.normal_lifecycle import clear_direct_cleanup_hold
            from puma_canvas.normal_owned_dispatch import direct_hardware_sha256
            with wb.transaction() as db:
                db.execute("BEGIN IMMEDIATE")
                active_run = db.execute(
                    """SELECT r.id FROM scenario_runs r
                       JOIN scenario_node_runs n ON n.scenario_run_id = r.id
                       WHERE r.state IN ('running', 'cancelling') AND n.device_id = ?
                       LIMIT 1""",
                    (dev_id,),
                ).fetchone()
                if active_run:
                    raise wb.ConflictError("Cannot clear the hold while a run involving this phone is still active.")
                hw_sha = direct_hardware_sha256(dev_id, db=db)
                if not hw_sha:
                    raise PermissionError("This phone has no confirmed hardware identity. Re-scan it in Phones first.")
                try:
                    cleared = clear_direct_cleanup_hold(
                        wb.DATA,
                        serial=dev.get("serial") or "",
                        hardware_sha256=hw_sha,
                        reason=str(body.get("reason") or ""),
                    )
                except DeviceBusy as err:
                    raise wb.ConflictError(str(err)) from err
            self._json({"cleared": True, "device_id": dev_id, **cleared})
        elif route.startswith("/api/devices/"):
            parts = route.split("/")
            dev_id = parts[3] if len(parts) >= 4 else ""
            if len(parts) == 5 and parts[4] == "update":
                self._json(farm_domain.update_device_config(dev_id, body))
            elif len(parts) == 5 and parts[4] == "test-device-pledge":
                self._require_live("Record test-phone pledge")
                from puma_canvas.test_device_registry import record_pledge
                if set(body) != {"confirmed_serial", "pledge"}:
                    raise ValueError("Enter the identifier and test-device pledge.")
                with wb.transaction() as db:
                    db.execute("BEGIN IMMEDIATE")
                    result = record_pledge(db, dev_id, **body)
                self._json(result, 201)
            elif len(parts) == 5 and parts[4] == "revoke-test-device-pledge":
                self._require_live("Remove test-phone pledge")
                from puma_canvas.test_device_registry import revoke_pledge
                if set(body) != {"confirm"} or body["confirm"] is not True:
                    raise ValueError("Confirm removal of the test-device pledge.")
                with wb.transaction() as db:
                    db.execute("BEGIN IMMEDIATE")
                    result = revoke_pledge(db, dev_id)
                self._json(result, 201)
            elif len(parts) == 5 and parts[4] == "discover-or-reconcile":
                discovery_result = None
                if body.get("discover") is True:
                    self._require_live("ADB discovery")
                    reviewed = [os.environ[key] for key in ("PUMA_NORMAL_PROBE_USB", "PUMA_NORMAL_PROBE_WIFI") if os.environ.get(key)]
                    for endpoint in reviewed:
                        wb.discover_reviewed_usb(endpoint)
                    discovery_result = wb.devices() if reviewed else wb.discover_devices()
                if body.get("reconciliation_id"):
                    farm_domain.resolve_reconciliation(str(body["reconciliation_id"]), body)
                self._json({
                    "discovery": discovery_result,
                    "device": farm_domain.get_device_workspace(dev_id),
                    "pending_reconciliations": farm_domain.list_reconciliations("pending"),
                })
            elif len(parts) == 5 and parts[4] == "epochs":
                self._json(farm_domain.start_device_epoch(dev_id, body), 201)
            elif len(parts) == 5 and parts[4] == "version-changes":
                self._json(farm_domain.confirm_version_change_to_journal(dev_id, body), 201)
            elif len(parts) == 5 and parts[4] == "activities":
                self._json(farm_domain.log_activity(dev_id, body), 201)
            elif len(parts) == 5 and parts[4] == "clock":
                self._json(wb.set_device_clock(dev_id, body))
            elif len(parts) == 5 and parts[4] == "evidence":
                self._json(farm_domain.attach_device_evidence(dev_id, body), 201)
            else:
                self._json({"error": "Device action not found."}, 404)
        elif route == "/api/personas":
            self._json(farm_domain.save_persona(body), 201)
        elif route.startswith("/api/personas/") and route.endswith("/delete"):
            self._json(farm_domain.delete_persona(route.split("/")[3]))
        elif route.startswith("/api/activities/") and route.endswith("/correct"):
            ev_id = route.split("/")[3]
            self._json(farm_domain.correct_activity(ev_id, body), 201)
        elif route.startswith("/api/reconciliations/") and route.endswith("/resolve"):
            rec_id = route.split("/")[3]
            self._json(farm_domain.resolve_reconciliation(rec_id, body))
        elif route == "/api/accounts":
            self._json(farm_domain.save_account(body), 201)
        elif route == "/api/recording-sessions":
            self._json(session_recorder.start_session(
                str(body.get("name") or ""), classification=str(body.get("classification") or ""),
            ), 201)
        elif (route.startswith("/api/recording-sessions/") and
              route.endswith(("/export.csv", "/export.xlsx", "/export.jsonl"))):
            if body.get("mode") != "synthetic" or body.get("authorised") is not True:
                raise PermissionError("Synthetic export requires mode=synthetic and authorised=true.")
            session_id = route.split("/")[3]
            tz_name = str(body.get("timezone") or "UTC")
            if route.endswith("/export.xlsx"):
                filename, payload = session_recorder.session_xlsx(
                    session_id, mode="synthetic", authorised=True, tz_name=tz_name,
                )
                media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            elif route.endswith("/export.jsonl"):
                filename, payload = session_recorder.session_jsonl(
                    session_id, mode="synthetic", authorised=True,
                )
                media = "application/x-ndjson; charset=utf-8"
            else:
                filename, payload = session_recorder.session_csv(
                    session_id, mode="synthetic", authorised=True, tz_name=tz_name,
                )
                media = "text/csv; charset=utf-8"
            self._send(payload, media, filename=filename)
        elif route.startswith("/api/recording-sessions/") and route.endswith("/stop"):
            self._json(session_recorder.stop_session(route.split("/")[3]))
        elif re.fullmatch(r"/api/recording-sessions/[^/]+/checkpoint", route):
            self._json(session_recorder.add_manual_checkpoint(route.split("/")[3], body), 201)
        elif route.startswith("/api/recording-sessions/") and route.endswith("/manual"):
            self._json(session_recorder.add_manual_activity(route.split("/")[3], body), 201)
        elif "/activities/" in route and route.endswith("/correct") and route.startswith("/api/recording-sessions/"):
            parts = route.split("/")
            self._json(session_recorder.correct_activity(parts[3], parts[5], body), 201)
        elif route.startswith("/api/accounts/") and route.endswith("/contacts"):
            acct_id = route.split("/")[3]
            self._json(farm_domain.add_account_contact(acct_id, body), 201)
        elif route.startswith("/api/accounts/") and route.endswith("/confirm"):
            acct_id = route.split("/")[3]
            self._json(farm_domain.confirm_account_login(acct_id, body))
        elif route.startswith("/api/accounts/") and route.endswith("/delete"):
            acct_id = route.split("/")[3]
            self._json(farm_domain.delete_account(acct_id))
        elif route == "/api/scenarios/reciprocal-draft":
            self._json(scenario_engine.reciprocal_message_draft(body))
        elif route == "/api/contacts":
            self._json(farm_domain.save_contact_binding(body), 201)
        elif route.startswith("/api/contacts/") and route.endswith("/delete"):
            farm_domain.delete_contact_binding(route.split("/")[3])
            self._json({"ok": True})
        elif route == "/api/device-label":
            wb.label_device(str(body.get("id") or ""), str(body.get("alias") or ""),
                            category=str(body["category"]) if "category" in body else None,
                            notes=str(body["notes"]) if "notes" in body else None, profile=body.get("profile"))
            self._json({"ok": True})
        elif route == "/api/app-profile":
            wb.save_app_profile(str(body.get("device_id") or ""), str(body.get("package") or ""), body.get("profile"))
            self._json({"ok": True})
        elif route == "/api/link-run":
            wb.link_run_asset(str(body.get("run_id") or ""), str(body.get("device_id") or ""),
                              reason=str(body.get("reason") or ""), epoch_id=str(body.get("epoch_id") or ""))
            self._json({"ok": True})
        elif route == "/api/pickers/location/config":
            self._json(location_provider.save_location_config(body))
        elif route == "/api/scenarios":
            self._json(scenario_engine.save_scenario(body), 201)
        elif route == "/api/scenarios/export-portable":
            target = body.get("scenario") if isinstance(body.get("scenario"), dict) else str(body.get("scenario_id") or "")
            self._json(scenario_engine.export_portable_scenario(target))
        elif route == "/api/scenarios/import-portable":
            rb = body.get("role_bindings")
            if type(body.get("save", False)) is not bool:
                raise ValueError("Choose whether to save this import.")
            save_flag = body.get("save", False)
            payload = body.get("payload") if isinstance(body.get("payload"), dict) else body
            self._json(scenario_engine.import_portable_scenario(payload, role_bindings=rb, save=save_flag), 201 if save_flag else 200)
        elif route == "/api/scenarios/phone-scope":
            from puma_canvas.engine.phone_roles import review_scope
            self._json(review_scope(body["scenario"], body.get("selected_node_ids") or []))
        elif route == "/api/scenarios/owned-plan-review":
            if self.server.preview:
                raise PermissionError("Open the saved scenario in Normal to review its handset scope.")
            from puma_canvas.normal_saved_plan import current
            from puma_canvas.normal_bench import load_profile as _load_bench
            _bp = None
            try:
                _bp = _load_bench(wb.DATA, project=wb.PROJECT)
            except PermissionError:
                _bp = None
            self._json(current(body.get("scenario_id"), body.get("revision"), bench_profile=_bp))
        elif route == "/api/scenarios/preview-bindings":
            self._json(scenario_engine.preview_run_bindings(body))
        elif route == "/api/scenarios/validate":
            check_live = bool(body.get("require_live_devices"))
            if check_live:
                self._require_live("Live device checks")
            val = scenario_engine.validate_scenario(body, require_live_devices=check_live)
            if check_live and not self.server.preview and body.get("id") and type(body.get("revision")) is int:
                from puma_canvas.normal_saved_plan import current
                from puma_canvas.normal_bench import load_profile as _load_bench
                _bp = None
                try:
                    _bp = _load_bench(wb.DATA, project=wb.PROJECT)
                except PermissionError:
                    _bp = None
                try:
                    val["owned_plan"] = current(body["id"], body["revision"], candidate=body,
                                                checked_fingerprint=val.get("fingerprint"), bench_profile=_bp)
                except (LookupError, ValueError, wb.ConflictError):
                    # Editing or invalid topology cannot produce a seal for the last saved body.
                    pass
            self._json(val)
        elif route == "/api/scenarios/rehearse":
            if not self.server.preview:
                raise PermissionError("Use the separate Native demonstration profile.")
            self._json(scenario_engine.rehearse_saved_plan(body), 201)
        elif route == "/api/scenarios/classify-next":
            self._json(scenario_engine.classify_next_actions(body.get("scenario") or body, str(body.get("selected_node_id") or "")))
        elif route == "/api/scenarios/resolve-node":
            scn = scenario_engine.normalize_scenario(body.get("scenario") or body)
            nid = str(body.get("node_id") or "")
            node = next((n for n in scn["nodes"] if n["id"] == nid), None)
            if not node:
                raise LookupError("Node not found.")
            devs = {d["id"]: d for d in wb.devices()}
            res = scenario_engine.resolve_node_configuration(node, scn, devs)
            res["variables"] = scenario_engine.available_node_variables(scn, nid)
            self._json(res)
        elif route == "/api/scenarios/variables":
            scn = scenario_engine.normalize_scenario(body.get("scenario") or body)
            nid = str(body.get("node_id") or "")
            self._json(scenario_engine.available_node_variables(scn, nid))
        elif route == "/api/observer/settings":
            from puma_canvas import observer_store
            if "checkpoints_enabled" not in body or not isinstance(body["checkpoints_enabled"], bool):
                raise ValueError("checkpoints_enabled must be a boolean (true or false).")
            res = observer_store.set_checkpoint_collection_enabled(
                body["checkpoints_enabled"],
                updated_by="practitioner",
            )
            self._json({
                "ok": True,
                "schema_version": observer_store.SCHEMA_VERSION,
                "checkpoints_enabled": bool(res["enabled"]),
                "setting_source": str(res["source"]),
                "live_capture_allowed": not bool(self.server.preview),
                **res,
            })
        elif route == "/api/observer/observations":
            from puma_canvas import observer_store
            source_key = str(body.get("source_key") or "").strip()
            obs = observer_store.record_observation(body, source_key=source_key)
            self._json({"ok": True, "observation": obs}, 200 if obs.get("deduplicated") else 201)
        elif re.fullmatch(r"/api/observer/observations/([^/]+)/amend", route):
            from puma_canvas import observer_store
            obs_id = unquote(route.split("/")[4]).strip()
            source_key = str(body.get("source_key") or "").strip()
            obs = observer_store.amend_observation(obs_id, body, source_key=source_key)
            self._json({"ok": True, "observation": obs}, 200)
        elif route == "/api/observer/checkpoints/collect":
            self._require_live("Collect environment checkpoint")
            from puma_canvas import observer_collector, observer_store
            kind = str(body.get("checkpoint_kind") or "explicit_refresh").strip()
            if kind not in {"explicit_refresh", "pre_acquisition"}:
                raise ValueError(
                    "checkpoint_kind must be 'explicit_refresh' or 'pre_acquisition'."
                )
            dev_id = str(body.get("device_id") or "").strip()
            if not dev_id:
                raise ValueError("device_id is required.")
            device = next((d for d in wb.devices() if d.get("id") == dev_id), None)
            if device is None:
                raise LookupError(f"Device not found: {dev_id}")
            if "target_apps" in body and body["target_apps"] is not None:
                if not isinstance(body["target_apps"], list):
                    raise ValueError("target_apps must be a list.")
                target_apps = body["target_apps"]
            else:
                defs = action_catalog.definitions(wb.RESEARCH) or {}
                dev_plat = str(device.get("platform") or "").strip().lower()
                if not dev_plat:
                    dev_plat = "ios" if (device.get("ios_platform") or device.get("udid") or device.get("coredevice_id")) else "android"
                target_apps = []
                for app_id, info in defs.items():
                    if not isinstance(info, dict):
                        continue
                    info_plat = str(info.get("platform") or "android").strip().lower()
                    if info_plat != dev_plat:
                        continue
                    pkg = str(info.get("package") or "").strip()
                    if dev_plat == "android":
                        if pkg:
                            target_apps.append(pkg)
                    else:
                        target_apps.append({"app_id": str(info.get("id") or app_id), "package": pkg})
            ckpt = observer_collector.collect_checkpoint(
                device,
                target_apps,
                checkpoint_kind=kind,
                scenario_run_id=str(body.get("scenario_run_id") or "").strip(),
                run_id=str(body.get("run_id") or "").strip(),
                node_id=str(body.get("node_id") or "").strip(),
            )
            je_res = journal_store.list_entries(device_id=dev_id, limit=500)
            je_rows = je_res.get("entries") or [] if isinstance(je_res, dict) else []
            with wb.transaction() as db:
                analysis = observer_collector.analyse_device_checkpoints(
                    db,
                    dev_id,
                    epoch_id=(str(device.get("active_epoch_id") or "").strip() or None),
                    journal_entries=je_rows,
                )
            self._json({
                "ok": True,
                "checkpoint_group_id": ckpt["checkpoint_group_id"],
                "checkpoint_kind": ckpt["checkpoint_kind"],
                "readings": ckpt["readings"],
                "status_counts": ckpt.get("status_counts", {}),
                "analysis": analysis,
            })
        elif route == "/api/observer/reviews":
            from puma_canvas import observer_store
            # Never permit client-supplied caller_kind override.
            rev = observer_store.record_review(body, caller_kind="practitioner")
            self._json({"ok": True, "review": rev}, 200 if rev.get("deduplicated") else 201)
        elif route == "/api/observer/export":
            raw_dev_ids = body.get("device_ids")
            raw_srun_ids = body.get("scenario_run_ids")
            if raw_dev_ids is not None and not isinstance(raw_dev_ids, list):
                raise ValueError("device_ids must be a list.")
            if raw_srun_ids is not None and not isinstance(raw_srun_ids, list):
                raise ValueError("scenario_run_ids must be a list.")
            fname, _ctype, zip_bytes = export.export_observer_companion_package(
                device_id=str(body.get("device_id") or "").strip(),
                device_ids=raw_dev_ids,
                scenario_run_id=str(body.get("scenario_run_id") or "").strip(),
                scenario_run_ids=raw_srun_ids,
                epoch_id=str(body.get("epoch_id") or "").strip(),
                tz_name=str(body.get("tz_name") or "Europe/London").strip(),
                stem=str(body.get("stem") or "observer").strip(),
            )
            safe_fname = re.sub(r'[\x00-\x1f\x7f"\\/;]+', "_", str(fname or "observer-environment-observations.zip")).strip(" .") or "observer-environment-observations.zip"
            self._send(zip_bytes, "application/zip", filename=safe_fname)
        elif route == "/api/version-exceptions":
            self._require_live("Remember version exception")
            raw_ttl = body.get("ttl_days")
            if isinstance(raw_ttl, bool):
                raise ValueError("ttl_days must be an integer, not a boolean.")
            ttl_days = 30 if raw_ttl is None or raw_ttl == "" else int(raw_ttl)
            exc = scenario_engine.create_version_exception(
                body.get("scenario") or {},
                node_ids=list(body.get("node_ids") or []) or None,
                device_id=str(body.get("device_id") or ""),
                app_id=str(body.get("app_id") or ""),
                action_ids=list(body.get("action_ids") or []) or None,
                ttl_days=ttl_days,
                direct_local_run=(body.get("direct_local_run") is True),
            )
            self._json({"exception": exc}, 201)
        elif re.fullmatch(r"/api/version-exceptions/([^/]+)/forget", route):
            self._require_live("Forget saved version exception")
            exc_id = unquote(route.split("/")[3]).strip()
            reason = str(body.get("reason") or "operator_forgot")
            revoked = scenario_engine.forget_version_exception(exc_id, reason=reason)
            revoked_flag = bool(revoked.get("revoked", False)) if isinstance(revoked, dict) else bool(revoked)
            self._json({"ok": True, "id": exc_id, "revoked": revoked_flag}, 200)
        elif route == "/api/scenarios/prepare-mismatch-recovery":
            self._json(scenario_engine.prepare_mismatch_recovery(
                scenario_run_id=str(body.get("scenario_run_id") or ""),
                journal_entry_id=str(body.get("journal_entry_id") or ""),
            ), 200)
        elif route == "/api/scenarios/normal-approval":
            self._require_live("Confirm an exact physical scenario")
            from puma_canvas.engine import intervention as _int_mod
            req_defaults = (
                body["scenario"].get("defaults")
                if isinstance(body.get("scenario"), dict) and isinstance(body["scenario"].get("defaults"), dict)
                else (body.get("defaults") if isinstance(body.get("defaults"), dict) else None)
            )
            _int_mod.parse_execution_policy_request(body, defaults=req_defaults)
            from puma_canvas.normal_admission import issue
            approval_req = {**body}
            if body.get("parent_scenario_run_id"):
                approval_req["parent_scenario_run_id"] = str(body.get("parent_scenario_run_id") or "")
            if body.get("remembered_exception_ids") is not None:
                approval_req["remembered_exception_ids"] = list(body.get("remembered_exception_ids") or []) or None
            self._json({"approval": issue(approval_req)}, 201)
        elif route == "/api/scenarios/exploratory-authorisation":
            self._require_live("Authorise exploratory execution")
            if body.get("confirmed_physical_artifacts") is not True:
                raise PermissionError("Confirm physical execution and review the version drift first.")
            self._json({"grant": scenario_engine.authorise_exploratory_execution(
                body["scenario"], str(body.get("fingerprint") or ""),
                mode=str(body.get("mode") or "complete"), iterations=int(body.get("iterations") or 1),
                selected_node_ids=list(body.get("selected_node_ids") or []) or None,
                direct_local_run=(body.get("direct_local_run") is True),
                exception_scope=str(body.get("exception_scope") or "once"),
            )}, 201)
        elif route == "/api/scenarios/test/start":
            self._require_live("Physical device test")
            from puma_canvas.engine import intervention as _int_mod
            req_defaults = (
                body["scenario"].get("defaults")
                if isinstance(body.get("scenario"), dict) and isinstance(body["scenario"].get("defaults"), dict)
                else (body.get("defaults") if isinstance(body.get("defaults"), dict) else None)
            )
            has_ep = "execution_policy" in body and body["execution_policy"] is not None
            has_ir = "interactive_recovery" in body and body["interactive_recovery"] is not None
            parsed_policy, parsed_interactive = _int_mod.parse_execution_policy_request(body, defaults=req_defaults)
            req_policy = parsed_policy if (has_ep or has_ir) else None
            req_interactive = parsed_interactive if (has_ep or has_ir) else None
            from puma_canvas.normal_admission import consume
            consume({**body, "mode": "step"})
            self._json(scenario_engine.start_scenario_test(
                body.get("scenario") or body,
                checked_fingerprint=str(body.get("checked_fingerprint") or ""),
                confirmed_physical_artifacts=body.get("confirmed_physical_artifacts") is True,
                recording_session_id=str(body.get("recording_session_id") or ""),
                exploratory_grant=str(body.get("exploratory_grant") or ""),
                marker_replay=body.get("marker_replay"),
                parent_scenario_run_id=str(body.get("parent_scenario_run_id") or ""),
                remembered_exception_ids=list(body.get("remembered_exception_ids") or []) or None,
                interactive_recovery=req_interactive,
                execution_policy=req_policy,
            ), 201)
        elif route.startswith("/api/scenario-tests/") and route.endswith("/step"):
            self._require_live("Step physical test")
            self._json(scenario_engine.step_scenario_test(route.split("/")[3]))
        elif route.startswith("/api/scenario-tests/") and route.endswith("/pause"):
            self._json(scenario_engine.pause_scenario_test(route.split("/")[3]))
        elif route.startswith("/api/scenario-tests/") and route.endswith("/abort"):
            self._json(scenario_engine.abort_scenario_test(route.split("/")[3]))
        elif route == "/api/scenarios/execute":
            self._require_live("Execute scenario")
            from puma_canvas.engine import intervention as _int_mod
            req_defaults = (
                body["scenario"].get("defaults")
                if isinstance(body.get("scenario"), dict) and isinstance(body["scenario"].get("defaults"), dict)
                else (body.get("defaults") if isinstance(body.get("defaults"), dict) else None)
            )
            has_ep = "execution_policy" in body and body["execution_policy"] is not None
            has_ir = "interactive_recovery" in body and body["interactive_recovery"] is not None
            parsed_policy, parsed_interactive = _int_mod.parse_execution_policy_request(body, defaults=req_defaults)
            req_policy = parsed_policy if (has_ep or has_ir) else None
            req_interactive = parsed_interactive if (has_ep or has_ir) else None
            from puma_canvas.normal_admission import consume_execution_scope_v2
            bench_approval, owned_digest, scoped_permissions, direct_local_run = consume_execution_scope_v2(body)
            scn_payload = body.get("scenario") if isinstance(body.get("scenario"), dict) else body
            res = scenario_engine.start_scenario_execution(
                scn_payload,
                checked_fingerprint=str(body.get("checked_fingerprint") or ""),
                mode=str(body.get("mode") or "complete"),
                iterations=int(body.get("iterations") or 1),
                selected_node_ids=list(body.get("selected_node_ids") or []) or None,
                confirmed_physical_artifacts=body.get("confirmed_physical_artifacts") is True,
                recording_session_id=str(body.get("recording_session_id") or ""),
                exploratory_grant=str(body.get("exploratory_grant") or ""),
                normal_bench_sha256=bench_approval, normal_plan_digest=owned_digest,
                normal_device_permissions=scoped_permissions,
                direct_local_run=direct_local_run,
                marker_replay=body.get("marker_replay"),
                parent_scenario_run_id=str(body.get("parent_scenario_run_id") or ""),
                remembered_exception_ids=list(body.get("remembered_exception_ids") or []) or None,
                interactive_recovery=req_interactive,
                execution_policy=req_policy,
            )
            self._json(res, 202)
        elif route == "/api/scenarios/validate-subset":
            self._json(scenario_engine.validate_selected_subset(
                body.get("scenario") or body,
                list(body.get("selected_node_ids") or []),
            ))
        elif route == "/api/integrations/import-preview":
            self._json(integration_hub.preview_integration_bundle(body))
        elif route == "/api/integrations/import":
            review = str(body.get("review_digest") or "")
            if not review or not isinstance(body.get("bundle"), dict):
                raise PermissionError("Review and approve this exact bundle before registration.")
            self._json(integration_hub.import_integration_bundle(body["bundle"], review_digest=review), 201)
        elif route == "/api/integrations/scaffold":
            self._json(integration_hub.scaffold_onboarding_kit(
                str(body.get("package") or ""),
                name=str(body.get("name") or ""),
                app_version=str(body.get("app_version") or ""),
                device_id=str(body.get("device_id") or ""),
            ))
        elif route.startswith("/api/integrations/") and route.endswith("/remove-preview"):
            self._json(integration_hub.preview_integration_removal(route.split("/")[3]))
        elif route.startswith("/api/integrations/") and route.endswith("/remove"):
            review = str(body.get("review_digest") or "")
            if not review:
                raise PermissionError("Confirm the exact Custom revision before retirement.")
            self._json(integration_hub.remove_integration_bundle(route.split("/")[3], review_digest=review))
        elif route.startswith("/api/integrations/") and route.endswith("/regression"):
            self._json(integration_hub.run_integration_regression(
                route.split("/")[3],
                device_id=str(body.get("device_id") or ""),
                mode=str(body.get("mode") or "offline"),
            ))
        elif re.fullmatch(r"/api/compatibility-runs/compat-[0-9a-f]{32}/cancel", route):
            self._json(compatibility_execution.cancel(route.split("/")[3]))
        elif route.startswith("/api/integrations/") and route.endswith("/compatibility-test"):
            self._require_live("Physical compatibility test")
            self._json(compatibility_execution.start(
                route.split("/")[3],
                device_id=str(body.get("device_id") or ""),
                scope=str(body.get("scope") or "scenario"),
                action_id=str(body.get("action_id") or ""),
                scenario=body.get("scenario") if isinstance(body.get("scenario"), dict) else None,
                confirm_artefacts=bool(body.get("confirm_artefacts")),
                allow_drifted=bool(body.get("allow_drifted")),
                allow_state_changing=bool(body.get("allow_state_changing")),
                inputs_override=body.get("inputs_override") if isinstance(body.get("inputs_override"), dict) else None,
            ))
        elif route.startswith("/api/integrations/") and route.endswith("/repair-commission"):
            self._json(integration_hub.generate_repair_commission(
                route.split("/")[3],
                device_id=str(body.get("device_id") or ""),
            ))
        elif route == "/api/interruptions/rules":
            import interruption_registry
            saved = interruption_registry.upsert_rule(
                body.get("rule") or body,
                actor=str(body.get("actor") or "operator"),
                reason=str(body.get("reason") or "Operator created/updated rule"),
            )
            self._json({"rule": saved, "registry": interruption_registry.load_registry()})
        elif route.startswith("/api/interruptions/rules/") and route.endswith("/approve"):
            import interruption_registry
            rule_id = route.split("/")[4]
            approved = interruption_registry.approve_rule(
                rule_id,
                actor=str(body.get("actor") or "operator"),
                authorisation_ref=str(body.get("authorisation_ref") or ""),
                notes=str(body.get("notes") or ""),
            )
            self._json({"rule": approved})
        elif route.startswith("/api/interruptions/rules/") and route.endswith("/rollback"):
            import interruption_registry
            rule_id = route.split("/")[4]
            rolled = interruption_registry.rollback_rule(
                rule_id,
                target_version=int(body.get("target_version") or 1),
                actor=str(body.get("actor") or "operator"),
            )
            self._json({"rule": rolled})
        elif route == "/api/interruptions/classify":
            import interruption_classifier
            self._json(interruption_classifier.classify_interruption(
                str(body.get("ui_hierarchy_xml") or ""),
                app_id=str(body.get("app_id") or ""),
                app_version=str(body.get("app_version") or ""),
            ))
        elif route == "/api/interruptions/resolve":
            import interruption_registry
            decision = str(body.get("decision") or "stop").strip().lower()
            remember = bool(body.get("remember"))
            saved_rule = None
            if remember:
                raw_rule = body.get("rule") or {}
                saved_rule = interruption_registry.upsert_rule(
                    raw_rule,
                    actor=str(body.get("actor") or "operator"),
                    reason=f"Remembered from step inspector ({decision})",
                )
            self._json({
                "ok": True,
                "decision": decision,
                "remembered_rule": saved_rule,
                "recorded_at": wb.now(),
            })
        elif route == "/api/scenarios/generate":
            self._json(scenario_engine.generate_seeded_scenario(
                list(body.get("app_ids") or []), list(body.get("device_ids") or []),
                seed=int(body.get("seed") or 1), length=int(body.get("length") or 3),
            ))
        elif route == "/api/scenarios/mutate":
            self._json(scenario_engine.mutate_scenario(body.get("scenario") or body, seed=body.get("seed")))
        elif route == "/api/scenarios/crossover":
            self._json(scenario_engine.crossover_scenarios(body.get("a") or {}, body.get("b") or {}, seed=int(body.get("seed") or 1)))
        elif route == "/api/blueprints":
            self._json(blueprints.save_blueprint(
                body.get("blueprint") or body,
                bump=str(body.get("bump") or "minor"),
                change_note=str(body.get("change_note") or ""),
                check_name_collision=bool(body.get("check_name_collision", False)),
                confirm_overwrite=bool(body.get("confirm_overwrite", False)),
                overwrite_existing_id=str(body.get("overwrite_existing_id") or "").strip(),
            ), 201)
        elif route == "/api/blueprints/from-scenario":
            save_bp = bool(body.get("save", True))
            check_name_collision = bool(body.get("check_name_collision", False))
            confirm_overwrite = bool(body.get("confirm_overwrite", False))
            overwrite_existing_id = str(body.get("overwrite_existing_id") or "").strip()
            if save_bp and check_name_collision and not confirm_overwrite:
                blueprints.ensure_builtin_books_and_blueprints()
                dup_bp = blueprints.find_blueprint_name_collision(str(body.get("name") or ""))
                if dup_bp is not None:
                    raise wb.ConflictError(
                        f"A blueprint named '{dup_bp['name']}' already exists in Library. Are you sure you want to overwrite it?",
                        current={
                            "conflict_type": "name_collision",
                            "kind": "blueprint",
                            "existing": dup_bp,
                        },
                    )
            book_id = str(body.get("book_id") or "").strip()
            new_book = body.get("new_book")
            if isinstance(new_book, dict) and str(new_book.get("name") or "").strip():
                created_bk = blueprints.save_book(new_book)
                book_id = created_bk["id"]
            extracted = blueprints.extract_blueprint_from_scenario(
                body.get("scenario") or body,
                selected_node_ids=list(body.get("selected_node_ids") or []) or None,
                name=str(body.get("name") or ""),
                description=str(body.get("description") or ""),
                book_id=book_id,
                icons=list(body.get("icons") or []) or None,
                version=str(body.get("version") or "1.0"),
                exposed_field_keys=list(body.get("exposed_param_keys") or body.get("exposed_field_keys") or []) or None,
                exposed_output_node_ids=list(body.get("exposed_output_node_ids") or []) or None,
                role_names=(body.get("role_names") or body.get("role_labels")) if isinstance(body.get("role_names") or body.get("role_labels"), dict) else None,
            )
            result = (
                blueprints.save_blueprint(
                    extracted,
                    bump="minor",
                    change_note="Extracted from canvas",
                    check_name_collision=check_name_collision,
                    confirm_overwrite=confirm_overwrite,
                    overwrite_existing_id=overwrite_existing_id,
                )
                if save_bp else extracted
            )
            self._json(result, 201)
        elif route == "/api/blueprint-books/import":
            inspect = body.get("inspect_only", True)
            if type(inspect) is not bool:
                raise ValueError("Choose review or import explicitly.")
            self._json(blueprints.import_blueprint_book(
                body.get("package"), parent_book_id=str(body.get("parent_book_id") or ""),
                inspect_only=inspect,
            ), 200 if inspect else 201)
        elif route == "/api/blueprint-books":
            self._json(blueprints.save_book(body), 201)
        elif route.startswith("/api/blueprint-books/") and route.endswith("/move"):
            self._json(blueprints.move_book(
                route.split("/")[3],
                str(body.get("parent_book_id") or ""),
            ))
        elif route.startswith("/api/blueprint-books/") and route.endswith("/delete"):
            self._json(blueprints.delete_book(
                route.split("/")[3],
                mode=str(body.get("mode") or "move_children"),
            ))
        elif route.startswith("/api/blueprints/") and route.endswith("/move"):
            self._json(blueprints.move_blueprint(
                route.split("/")[3],
                str(body.get("book_id") or ""),
            ))
        elif route.startswith("/api/blueprints/") and route.endswith("/meta"):
            self._json(blueprints.update_blueprint_metadata(
                route.split("/")[3],
                name=body.get("name"),
                description=body.get("description"),
                icons=body.get("icons"),
            ))
        elif route == "/api/blueprints/import":
            self._json(blueprints.import_blueprint_package(
                body.get("payload") or body.get("blueprint_string") or body,
                book_id=str(body.get("book_id") or ""),
            ), 201)
        elif route == "/api/blueprints/classify":
            if body.get("target_node_id"):
                self._json(scenario_engine.classify_placed_blueprint_link(
                    body.get("scenario") or body,
                    str(body.get("selected_node_id") or ""),
                    str(body["target_node_id"]),
                ))
            else:
                self._json(scenario_engine.classify_blueprints_next(
                    body.get("scenario") or body,
                    str(body.get("selected_node_id") or ""),
                ))
        elif route.startswith("/api/blueprints/") and route.endswith("/duplicate"):
            self._json(blueprints.duplicate_blueprint(
                route.split("/")[3],
                new_name=str(body.get("name") or ""),
            ), 201)
        elif route.startswith("/api/blueprints/") and route.endswith("/diff"):
            bp_id = route.split("/")[3]
            pinned = body.get("pinned_snapshot") if isinstance(body.get("pinned_snapshot"), dict) else {}
            latest = blueprints.get_blueprint(bp_id, revision=int(body.get("revision") or 0))
            self._json(blueprints.compare_blueprint_versions(pinned, latest))
        elif route.startswith("/api/blueprints/") and route.endswith("/delete"):
            blueprints.delete_blueprint(route.split("/")[3])
            self._json({"ok": True})
        elif route == "/api/synthetic/import-bundle":
            self._json(scenario_engine.import_synthetic_bundle(body), 201)
        elif route == "/api/synthetic/upload-dataset":
            self._json(_handle_upload_dataset(body), 201)
        elif route == "/api/synthetic/import-dataset":
            import uuid
            from puma_canvas import synthetic_core
            if not isinstance(body, dict):
                raise ValueError("Dataset import payload must be a JSON object.")
            raw_input = body.get("input_path")
            if not isinstance(raw_input, str) or not raw_input.strip() or "\x00" in raw_input:
                raise ValueError("input_path must be a non-empty valid path string.")
            raw_kind = str(body.get("kind") or "auto").strip().lower()
            if raw_kind not in synthetic_core.SUPPORTED_KINDS:
                raise ValueError(
                    f"Unsupported dataset kind {raw_kind!r}; expected one of {list(synthetic_core.SUPPORTED_KINDS)}."
                )
            copy_files = body.get("copy_files", False)
            if not isinstance(copy_files, bool):
                raise ValueError("copy_files must be a boolean.")
            raw_allowed = body.get("allowed_root")
            allowed_root: str | None = None
            if raw_allowed is not None and str(raw_allowed).strip():
                if not isinstance(raw_allowed, str) or "\x00" in raw_allowed:
                    raise ValueError("allowed_root must be a valid path string.")
                allowed_root = raw_allowed.strip()
            imports_root = (wb.DATA / "synthetic_imports").resolve()
            raw_out = body.get("output_dir")
            import_id = f"import_{uuid.uuid4().hex[:12]}"
            output_dir: str | None = None
            if raw_out is not None and str(raw_out).strip():
                if not isinstance(raw_out, str) or "\x00" in raw_out:
                    raise ValueError("output_dir must be a valid path string.")
                cand_out = Path(raw_out.strip())
                if ".." in cand_out.parts:
                    raise ValueError("output_dir must remain strictly beneath synthetic_imports.")
                abs_out = cand_out if cand_out.is_absolute() else (imports_root / cand_out)
                resolved_out = abs_out.resolve(strict=False)
                if resolved_out == imports_root or not resolved_out.is_relative_to(imports_root):
                    raise ValueError("output_dir must remain strictly beneath synthetic_imports.")
                cur_out = abs_out
                while True:
                    if _is_reparse_point(cur_out):
                        raise ValueError("output_dir must not traverse symlinks.")
                    if cur_out.resolve(strict=False) == imports_root:
                        break
                    if cur_out.parent == cur_out:
                        break
                    cur_out = cur_out.parent
                output_dir = str(resolved_out)
            elif copy_files:
                output_dir = str((imports_root / import_id).resolve())
            target_role = str(body.get("target_role") or "device_a").strip() or "device_a"
            try:
                dataset = synthetic_core.import_dataset(
                    raw_input.strip(),
                    output_dir=output_dir,
                    kind=raw_kind,
                    copy_files=copy_files,
                    allowed_root=allowed_root,
                    target_role=target_role,
                )
            except FileNotFoundError as err:
                raise LookupError(str(err)) from err
            manifest_dict = dataset.manifest.to_dict() if dataset.manifest is not None else None
            summary_dir = Path(output_dir).resolve() if output_dir else (imports_root / import_id).resolve()
            if summary_dir == imports_root or not summary_dir.is_relative_to(imports_root):
                raise ValueError("output_dir must remain strictly beneath synthetic_imports.")
            if summary_dir.parent == imports_root and synthetic_studio.SAFE_IMPORT_ID_RE.fullmatch(summary_dir.name):
                import_id = summary_dir.name
            summary = synthetic_studio.persist_import_summary(
                summary_dir,
                import_id=import_id,
                detected_kind=dataset.detected_kind,
                imported_items=list(dataset.imported_items),
                suggested_actions=list(dataset.suggested_actions),
                warnings=list(dataset.warnings),
                source_filenames=[Path(raw_input.strip()).name],
                file_count=len(dataset.files),
                manifest_dict=manifest_dict,
            )
            self._json(
                {
                    "import_id": import_id,
                    "content_origin": dataset.content_origin,
                    "detected_kind": dataset.detected_kind,
                    "is_synthetic": False,
                    "output_dir": dataset.output_dir,
                    "items": list(dataset.imported_items),
                    "suggested_actions": list(dataset.suggested_actions),
                    "warnings": list(dataset.warnings),
                    "download_url": summary["download_url"],
                    "manifest": manifest_dict,
                },
                200,
            )
        elif route.startswith("/api/synthetic-studio/"):
            if self.server.preview and route in {"/api/synthetic-studio/provision", "/api/synthetic-studio/remove"}:
                raise PermissionError("Controlled provisioning is disabled in demonstration mode.")
            status, payload, ctype = synthetic_studio.handle_synthetic_studio_route(
                "POST",
                route,
                body,
                query=query,
                output_root=wb.DATA / "synthetic_studio",
                imports_root=wb.DATA / "synthetic_imports",
                import_fn=scenario_engine.import_synthetic_bundle,
            )
            if isinstance(payload, (bytes, bytearray)):
                self._send(bytes(payload), ctype, status)
            else:
                self._json(payload, status)
        elif re.fullmatch(r"/api/library/items/([^/]+)/favorite", route):
            item_key = unquote(route.split("/")[4])
            fav_val = body.get("is_favorite") if "is_favorite" in body else None
            self._json(library_service.set_favorite(item_key, is_favorite=fav_val))
        elif re.fullmatch(r"/api/library/items/([^/]+)/notes", route):
            item_key = unquote(route.split("/")[4])
            notes_val = body.get("notes") if "notes" in body else None
            tags_val = body.get("tags") if "tags" in body else None
            self._json(library_service.save_notes(item_key, notes=notes_val, tags=tags_val))
        elif route == "/api/library/collections":
            self._json(library_service.create_collection(str(body.get("name") or "")), 201)
        elif re.fullmatch(r"/api/library/collections/([^/]+)/items", route):
            cid = unquote(route.split("/")[4])
            self._json(library_service.add_item_to_collection(cid, str(body.get("item_key") or "")), 201)
        elif route == "/api/library/ui-state":
            self._json(library_service.update_ui_state(body))
        elif farm_routes.handle_post(self, route, body):
            return
        elif route == "/api/doctor/export":
            from puma_canvas import doctor as _doctor
            from puma_canvas import doctor_remediation as _dr
            report = _doctor.run_full_doctor(
                research_root=wb.RESEARCH,
                recorded_locale=(body.get("recorded_locale") or None),
                data_dir=wb.DATA,
                platform_filter=str(body.get("platform") or "all"),
            )
            self._json(_dr.export_sanitised_bundle(report))
        elif route == "/api/doctor/remediate":
            from puma_canvas import doctor as _doctor
            from puma_canvas import doctor_remediation as _dr
            remediation_id = str(body.get("remediation_id") or "").strip()
            if not remediation_id:
                raise ValueError("remediation_id is required.")
            is_dry_run = body.get("dry_run") is True
            is_guidance = remediation_id.startswith("guidance_")
            if self.server.preview and not is_dry_run and not is_guidance:
                raise PermissionError(
                    "Mutating Doctor remediations are disabled in Demo mode. "
                    "Use dry_run=True to preview planned changes safely."
                )
            rem_ctx = {"data_dir": str(wb.DATA), "research_root": str(wb.RESEARCH)}
            if remediation_id == "export_diagnostics":
                rem_ctx["report"] = _doctor.run_full_doctor(research_root=wb.RESEARCH, data_dir=wb.DATA)
            res = _dr.apply_remediation(
                remediation_id,
                authorize=body.get("authorize") is True,
                dry_run=is_dry_run,
                log_path=(None if is_dry_run else wb.DATA / "doctor_remediation.jsonl"),
                context=rem_ctx,
                approval_token=str(body.get("approval_token") or ""),
                require_approval_token=(not is_dry_run and not is_guidance),
            )
            self._json(res)
        elif route == "/api/capability/preflight":
            from puma_canvas import capability_model as _cm
            mission = body.get("mission") if isinstance(body.get("mission"), dict) else (
                body.get("scenario") if isinstance(body.get("scenario"), dict) else body
            )
            self._json(_cm.preflight_mission(
                mission,
                target_platform=str(body.get("target_platform") or body.get("platform") or "android"),
                node_capabilities=body.get("node_capabilities") if isinstance(body.get("node_capabilities"), list) else None,
                device_info=body.get("device_info") if isinstance(body.get("device_info"), dict) else None,
                puma_version=body.get("puma_version"),
            ))
        elif route == "/api/scenarios/unlink-blueprint":
            self._json(scenario_engine.unlink_blueprint_node(
                body.get("scenario") or body,
                str(body.get("node_id") or ""),
            ))
        elif route == "/api/scenarios/upgrade-blueprint":
            self._json(scenario_engine.upgrade_blueprint_node(
                body.get("scenario") or body,
                str(body.get("node_id") or ""),
            ))
        elif route == "/api/trial-queues" or re.fullmatch(r"/api/trial-queues/[0-9a-f]{32}", route):
            if not self.server.preview:
                raise PermissionError("Trial rehearsal queues are available only in Demo.")
            if route == "/api/trial-queues":
                self._json(trial_queue.stage(body.get("request"), body.get("fingerprint")), 201)
            else:
                self._json(trial_queue.control(route.rsplit("/", 1)[1], body.get("command"), body.get("expected_event"),
                    delay=body.get("delay"), spacing=body.get("spacing"), authority=(self.server.trial_authority if getattr(self.server,"trial_scheduler",None) and self.server.trial_scheduler.is_alive() else None)))
        elif route == "/api/campaigns/preview-rows":
            self._json(blueprints.preview_blueprint_campaign(body))
        elif route == "/api/scenarios/expand-campaign-row":
            self._json(blueprints.expand_blueprint_for_campaign_row(
                str(body.get("blueprint_id") or ""),
                role_bindings=dict(body.get("role_bindings") or {}),
                param_values=dict(body.get("param_values") or {}),
                revision=int(body.get("revision") or 0),
                trial_index=int(body.get("trial_index") or 1),
            ))
        elif route.startswith("/api/scenarios/") and route.endswith("/rename"):
            if not isinstance(body, dict):
                raise ValueError("Rename request body must be a JSON object.")
            self._json(scenario_engine.rename_scenario(route.split("/")[3], str(body.get("name") or "")))
        elif route.startswith("/api/scenarios/") and route.endswith("/delete"):
            scenario_engine.delete_scenario(route.split("/")[3])
            self._json({"ok": True})
        elif re.fullmatch(r"/api/scenario-runs/srun-[0-9a-f]{12}/operator-note", route):
            if not isinstance(body, dict):
                raise ValueError("Operator note request body must be a JSON object.")
            srun_id = route.split("/")[3]
            node_id = str(body.get("node_id") or "").strip()[:120]
            prompt_kind = str(body.get("prompt_kind") or "").strip()[:120]
            prompt_text = str(body.get("prompt_text") or "").strip()[:1000]
            action_taken = str(body.get("action_taken") or "").strip()[:500]
            if not (prompt_kind or prompt_text or action_taken):
                raise ValueError("Provide prompt_kind, prompt_text, or action_taken for the operator note.")
            note_id = f"opn-{secrets.token_hex(6)}"
            recorded_utc = wb.now()
            with wb.transaction() as db:
                if not db.execute("SELECT 1 FROM scenario_runs WHERE id = ?", (srun_id,)).fetchone():
                    raise LookupError("Scenario run not found.")
                db.execute("""CREATE TABLE IF NOT EXISTS scenario_run_operator_notes (
                    id TEXT PRIMARY KEY,
                    scenario_run_id TEXT NOT NULL,
                    node_id TEXT NOT NULL DEFAULT '',
                    prompt_kind TEXT NOT NULL DEFAULT '',
                    prompt_text TEXT NOT NULL DEFAULT '',
                    action_taken TEXT NOT NULL DEFAULT '',
                    recorded_utc TEXT NOT NULL,
                    operator_reported INTEGER NOT NULL DEFAULT 1,
                    independently_observed INTEGER NOT NULL DEFAULT 0,
                    CHECK (operator_reported = 1 AND independently_observed = 0)
                )""")
                db.execute(
                    """INSERT INTO scenario_run_operator_notes
                       (id, scenario_run_id, node_id, prompt_kind, prompt_text, action_taken,
                        recorded_utc, operator_reported, independently_observed)
                       VALUES (?, ?, ?, ?, ?, ?, ?, 1, 0)""",
                    (note_id, srun_id, node_id, prompt_kind, prompt_text, action_taken, recorded_utc),
                )
            self._json({
                "id": note_id,
                "scenario_run_id": srun_id,
                "node_id": node_id,
                "prompt_kind": prompt_kind,
                "prompt_text": prompt_text,
                "action_taken": action_taken,
                "recorded_utc": recorded_utc,
                "operator_reported": True,
                "independently_observed": False,
            }, 201)
        elif re.fullmatch(r"/api/scenario-runs/[^/]+/phone-observations", route):
            import observations
            self._json(observations.append_phone_check(route.split("/")[3], body), 201)
        elif route.startswith("/api/scenario-runs/") and route.endswith("/manual-boundary/verify"):
            self._require_live("Verify paused manual boundary")
            parts = route.split("/")
            if len(parts) != 6 or not isinstance(body, dict):
                raise ValueError("Invalid manual boundary verification path.")
            supplied_epoch = str(body.get("device_epoch_id") or "")
            from puma_canvas.engine.manual_checkpoint import list_boundaries, verify_boundary_and_authorize_resume
            with wb.transaction() as db:
                b_node_id = str(body.get("node_id") or "")
                b_row = next((b for b in list_boundaries(db, parts[3]) if b["node_id"] == b_node_id), None)
                if b_row and b_row.get("device_id"):
                    live_dev = next((d for d in wb.devices() if d["id"] == b_row["device_id"]), None)
                    live_epoch = str((live_dev or {}).get("active_epoch_id") or "")
                    if not live_dev or not live_epoch or live_epoch != supplied_epoch:
                        raise PermissionError("The active device epoch changed or is unavailable; re-establish phone identity before resuming.")
                result = verify_boundary_and_authorize_resume(
                    db,
                    scenario_run_id=parts[3],
                    node_id=b_node_id,
                    operator=str(body.get("operator") or ""),
                    outcome=str(body.get("outcome") or ""),
                    note=str(body.get("note") or ""),
                    fresh_state_check=str(body.get("fresh_state_check") or ""),
                    fresh_state_sha256=str(body.get("fresh_state_sha256") or ""),
                    device_epoch_id=supplied_epoch,
                )
            self._json(result)
        elif route.startswith("/api/scenario-runs/") and route.endswith("/resume"):
            self._require_live("Resume paused mixed plan")
            parts = route.split("/")
            if len(parts) != 5 or not isinstance(body, dict):
                raise ValueError("Invalid mixed-plan resume path.")
            raw_entered = body.get("entered_or_completed_node_ids")
            if raw_entered is None:
                entered_ids = []
            elif isinstance(raw_entered, list) and all(isinstance(x, str) for x in raw_entered):
                entered_ids = list(raw_entered)
            else:
                raise ValueError("entered_or_completed_node_ids must be a list of node ID strings.")
            raw_fresh_sha = body.get("fresh_state_sha256")
            if raw_fresh_sha is not None and not isinstance(raw_fresh_sha, str):
                raise ValueError("fresh_state_sha256 must be a string when supplied.")
            raw_epoch_id = body.get("device_epoch_id")
            if raw_epoch_id is not None and not isinstance(raw_epoch_id, str):
                raise ValueError("device_epoch_id must be a string when supplied.")
            res = scenario_engine.resume_mixed_plan(
                parts[3],
                str(body.get("node_id") or ""),
                str(body.get("resume_token") or ""),
                entered_or_completed_node_ids=entered_ids,
                fresh_state_sha256=raw_fresh_sha,
                device_epoch_id=raw_epoch_id,
            )
            self._json(res, 202)
        elif route.startswith("/api/scenario-runs/") and route.endswith("/intervention/decide"):
            self._require_live("Decide intervention")
            parts = route.split("/")
            if len(parts) != 6 or not isinstance(body, dict):
                raise ValueError("Invalid intervention decision request.")
            self._json(scenario_engine.decide_run_intervention(parts[3], body))
        elif route.startswith("/api/scenario-runs/") and route.endswith("/cancel"):
            self._json(scenario_engine.cancel_scenario_run(route.split("/")[3]))
        elif route.startswith("/api/scenario-runs/") and route.endswith("/untouched-draft"):
            from puma_canvas.engine.continuation import create_draft
            parts = route.split("/")
            if len(parts) != 5 or not isinstance(body, dict) or set(body) != {"basis_sha256"}:
                raise ValueError("Reopen the exact interruption record to create its untouched draft.")
            self._json(create_draft(parts[3], body["basis_sha256"]), 201)
        elif route.startswith("/api/scenario-runs/") and route.endswith("/duplicate-scenario"):
            parts = route.split("/")
            if len(parts) != 5:
                raise ValueError("Invalid scenario execution duplication path.")
            if body is not None and not isinstance(body, dict):
                raise ValueError("Request body must be a JSON object.")
            new_name = str((body or {}).get("name") or "")
            self._json(scenario_engine.duplicate_historical_scenario(parts[3], new_name=new_name), 201)
        elif route.startswith("/api/scenario-runs/") and route.endswith("/export"):
            parts = route.split("/")
            if len(parts) != 5:
                raise ValueError("Invalid scenario execution export path.")
            if not isinstance(body, dict):
                raise ValueError("Export request body must be a JSON object.")
            formats = body.get("formats")
            tz_name = body.get("timezone", "UTC")
            fname, mime, data = export.make_scenario_run_export_bundle(parts[3], formats, tz_name=tz_name)
            receipt = None
            if any(fmt.lower().strip() == "package" for fmt in formats):
                # Re-open the actual finished bytes through a separate, read-only implementation.
                # A conflict stops delivery. An incomplete package remains available with warnings.
                receipt = check_package.check(data, run_id=parts[3], scenario_id=body.get("scenario_id"),
                                              revision=body.get("revision"))
            self._send(data, mime, filename=fname, receipt=receipt)
        elif route == "/api/templates":
            self._json(wb.save_template(body), 201)
        elif route == "/api/templates/preview-bindings":
            self._json(farm_domain.resolve_template_preview(
                str(body.get("template_id") or ""), int(body.get("revision") or 0), str(body.get("device_id") or "")
            ))
        elif route.startswith("/api/templates/") and route.endswith("/clone"):
            tpl_id = route.split("/")[3]
            self._json(farm_domain.clone_template(tpl_id, int(body.get("revision") or 1), str(body.get("name") or "")), 201)
        elif route == "/api/batch":
            self._require_live("Queue batch runs")
            self._json({
                "ids": wb.queue_jobs(body.get("assignments"), body.get("confirmed"),
                                     idempotency_key=str(body.get("idempotency_key") or ""))
            }, 202)
        elif route == "/api/jobs":
            self._require_live("Queue run")
            self._json({"id": wb.queue_job(body)}, 202)
        elif route.startswith("/api/jobs/") and route.endswith("/cancel"):
            self._json(farm_domain.request_cancel(route.split("/")[3]))
        elif route == "/api/cancel":
            wb.cancel_queued(str(body.get("id") or ""))
            self._json({"ok": True})
        elif route == "/api/runs/verify-steps-batch":
            items = body.get("items") if "items" in body else body
            self._json(farm_domain.verify_run_steps_batch(items))
        elif route.startswith("/api/runs/") and route.endswith("/verify-step"):
            run_id = route.split("/")[3]
            self._json(farm_domain.verify_run_step(run_id, str(body.get("step_id") or ""), body))
        elif route.startswith("/api/runs/") and route.endswith("/retry"):
            self._require_live("Retry run")
            run_id = route.split("/")[3]
            new_id = farm_domain.retry_run_attempt(
                run_id, confirmed=body.get("confirmed") is True,
                idempotency_key=str(body.get("idempotency_key") or ""),
            )
            self._json({"id": new_id}, 202)
        elif route == "/api/evidence/verify":
            self._json(farm_domain.verify_evidence_integrity(
                device_id=str(body.get("device_id") or ""), run_id=str(body.get("run_id") or "")
            ))
        elif route == "/api/fixtures":
            self._json(farm_domain.save_fixture(body), 201)
        elif route.startswith("/api/review-tasks/") and route.endswith("/resolve"):
            self._json(farm_domain.resolve_review_task(route.split("/")[3], body))
        elif route == "/api/preflight/confirm":
            acct_id = str(body.get("account_id") or "").strip()
            if acct_id:
                self._json(farm_domain.confirm_account_login(acct_id, body))
            else:
                self._json(farm_domain.log_activity(str(body.get("device_id") or ""), body), 201)
        elif route == "/api/journal/manual":
            self._json(journal_store.add_manual_entry(body), 201)
        elif route == "/api/journal/capture-screenshot":
            self._require_live("Capture phone screenshot")
            if not isinstance(body, dict):
                raise ValueError("Provide a JSON object with device_id.")
            raw_did = body.get("device_id")
            if not isinstance(raw_did, str) or not raw_did.strip():
                self._json({"error": "Provide a registered device_id."}, 400)
                return
            try:
                att = journal_store.capture_phone_screenshot(raw_did.strip())
            except journal_store.ScreenshotCaptureError as err:
                self._json({"error": str(err)}, err.status_code)
                return
            self._json(att, 201)
        elif route == "/api/journal/query":
            self._json(journal_store.query_entries(body), 200)
        elif route == "/api/journal/bind-session":
            self._json(journal_store.bind_entries_to_session(
                body.get("entry_ids") or [],
                str(body.get("session_id") or ""),
                str(body.get("reason") or ""),
            ), 201)
        elif re.fullmatch(r"/api/journal/sessions/([^/]+)/gtd", route):
            session_id = route.split("/")[4]
            self._json(journal_store.update_session_gtd_metadata(session_id, body), 200)
        elif route == "/api/journal/workspace":
            self._json(journal_store.update_workspace_state(body), 200)
        elif route == "/api/journal/saved-filters":
            self._json(journal_store.save_filter(body), 201)
        elif route == "/api/journal/evidence/verify":
            self._json(journal_store.verify_evidence_file(
                str(body.get("path") or ""),
                str(body.get("expected_sha256") or body.get("sha256") or ""),
            ), 200)
        elif re.fullmatch(r"/api/journal/entries/([^/]+)/amend", route):
            entry_id = route.split("/")[4]
            self._json(journal_store.amend_entry(entry_id, body), 201)
        elif re.fullmatch(r"/api/journal/entries/([^/]+)/outcome", route):
            entry_id = route.split("/")[4]
            self._json(journal_store.set_practitioner_outcome(entry_id, body), 201)
        elif re.fullmatch(r"/api/journal/entries/([^/]+)/retract", route):
            entry_id = route.split("/")[4]
            self._json(journal_store.retract_entry(entry_id, body), 201)
        elif re.fullmatch(r"/api/journal/entries/([^/]+)/link", route):
            entry_id = route.split("/")[4]
            self._json(journal_store.link_entries(
                entry_id,
                str(body.get("to_entry_id") or ""),
                str(body.get("relation_type") or ""),
                note=str(body.get("note") or ""),
                actor=str(body.get("actor") or "practitioner"),
            ), 201)
        elif route == "/api/journal/export":
            def _opt_str(val: object) -> str:
                if val is None:
                    return ""
                if not isinstance(val, str):
                    raise ValueError("Journal export filter fields must be strings.")
                return val

            def _opt_str_list(val: object, name: str) -> list[str] | None:
                if val is None:
                    return None
                if not isinstance(val, list) or any(not isinstance(x, str) for x in val):
                    raise ValueError(f"Journal export field '{name}' must be a list of strings.")
                return val

            def _opt_bool(val: object, default: bool = True) -> bool:
                if val is None:
                    return default
                if isinstance(val, bool):
                    return val
                if isinstance(val, (int, str)):
                    norm = str(val).strip().lower()
                    if norm in {"1", "true", "yes"}:
                        return True
                    if norm in {"0", "false", "no"}:
                        return False
                raise ValueError("Journal export boolean filter fields must be true or false.")

            def _opt_dict(val: object, name: str) -> dict | None:
                if val is None:
                    return None
                if not isinstance(val, dict):
                    raise ValueError(f"Journal export field '{name}' must be a JSON object.")
                return val

            tz_raw = (
                body.get("tz_name") if "tz_name" in body
                else body.get("timezone") if "timezone" in body
                else body.get("tz", "Europe/London")
            )
            from_raw = body.get("from_iso") if "from_iso" in body else body.get("from")
            to_raw = body.get("to_iso") if "to_iso" in body else body.get("to")
            where_raw = body.get("where_clause") if "where_clause" in body else body.get("where")
            req_srun = _opt_str(body.get("scenario_run_id"))
            req_sruns = _opt_str_list(body.get("scenario_run_ids"), "scenario_run_ids")
            req_devs = _opt_str_list(body.get("device_ids"), "device_ids")
            req_apps = _opt_str_list(body.get("app_ids"), "app_ids")
            req_outcomes = _opt_str_list(body.get("outcomes"), "outcomes")
            req_formats = body.get("formats")
            fname, mime, data = export.export_journal_bundle(
                scope=_opt_str(body.get("scope")),
                formats=req_formats,
                tz_name="Europe/London" if tz_raw is None else tz_raw,
                device_id=_opt_str(body.get("device_id")),
                device_ids=req_devs,
                scenario_run_id=req_srun,
                scenario_run_ids=req_sruns,
                session_id=_opt_str(body.get("session_id")),
                entry_ids=body.get("entry_ids"),
                from_iso=_opt_str(from_raw),
                to_iso=_opt_str(to_raw),
                search=_opt_str(body.get("search")),
                where_clause=_opt_str(where_raw),
                record_scope=_opt_str(body.get("record_scope")) or "effective_only",
                outcome=_opt_str(body.get("outcome")),
                outcomes=req_outcomes,
                entry_kind=_opt_str(body.get("entry_kind")),
                origin_class=_opt_str(body.get("origin_class")),
                has_screenshot=_opt_bool(body.get("has_screenshot"), default=False),
                include_system_audit=_opt_bool(body.get("include_system_audit"), default=True),
                include_retracted=_opt_bool(body.get("include_retracted"), default=True),
                include_archived_epochs=_opt_bool(body.get("include_archived_epochs"), default=True),
                app_id=_opt_str(body.get("app_id")),
                app_ids=req_apps,
                triage=_opt_str(body.get("triage")),
                col_filters=_opt_dict(body.get("col_filters"), "col_filters"),
                active_filters=_opt_dict(body.get("active_filters"), "active_filters"),
                sort_mode=_opt_str(body.get("sort_mode")) or "physical",
                evidence_mode=_opt_str(body.get("evidence_mode")),
            )
            receipt = None
            if isinstance(req_formats, list) and any(
                isinstance(fmt, str) and fmt.lower().strip() == "package" for fmt in req_formats
            ):
                merged_sruns = list(dict.fromkeys([
                    *([req_srun.strip()] if req_srun.strip() else []),
                    *([x.strip() for x in (req_sruns or []) if x.strip()]),
                ]))
                try:
                    if len(merged_sruns) == 1:
                        receipt = check_package.check(data, run_id=merged_sruns[0])
                    else:
                        receipt = check_package.check(data)
                except check_package.Inconsistent:
                    import zipfile as _zf
                    listed_n = 0
                    try:
                        with _zf.ZipFile(io.BytesIO(data), "r") as _archive:
                            if "SHA256SUMS.txt" in _archive.namelist():
                                listed_n = len(_archive.read("SHA256SUMS.txt").decode("utf-8").splitlines())
                    except Exception:
                        listed_n = 0
                    receipt = {
                        "status": "journal_package",
                        "package_sha256": hashlib.sha256(data).hexdigest(),
                        "listed_files": listed_n,
                        "linked_artefacts": 0,
                        "chains_checked": 0,
                    }
            self._send(data, mime, filename=fname, receipt=receipt)
        elif route == "/api/export/runs.xlsx":
            if not isinstance(body, dict):
                raise ValueError("Export request body must be a JSON object.")
            if "all_runs" in body and not isinstance(body.get("all_runs"), bool):
                raise ValueError("all_runs must be a boolean.")
            all_runs = body.get("all_runs") is True
            has_run_ids = "run_ids" in body and body.get("run_ids") is not None
            if all_runs and has_run_ids:
                raise ValueError("Provide either run_ids or all_runs=true, not both.")
            tz_name = str(body.get("timezone") or "UTC")
            if all_runs:
                wb_bytes = export.make_workbook(allow_all_runs=True, tz_name=tz_name)
                fname = "PUMA-all-runs.xlsx"
            elif has_run_ids:
                wb_bytes = export.make_workbook(run_ids=body.get("run_ids"), tz_name=tz_name)
                fname = "PUMA-selected-runs.xlsx"
            else:
                raise ValueError("Provide a non-empty run_ids list, or explicitly set all_runs=true.")
            self._send(wb_bytes,
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       filename=fname)
        elif route == "/api/farm/devices/register":
            self._json(farm_service.register_device(body), 201)
        elif route == "/api/farm/devices/refresh":
            probe_adb = (body.get("probe_adb", True) is not False) and not self.server.preview
            create_snaps = body.get("create_snapshots", True) is not False
            self._json(farm_service.refresh_inventory(probe_adb=probe_adb, create_snapshots=create_snaps))
        elif re.fullmatch(r"/api/farm/devices/([^/]+)/update", route):
            dev_id = unquote(route.split("/")[4])
            self._json(farm_service.update_device(dev_id, body))
        elif re.fullmatch(r"/api/farm/devices/([^/]+)/operational-state", route):
            dev_id = unquote(route.split("/")[4])
            self._json(farm_service.set_operational_state(
                dev_id,
                str(body.get("operational_state") or ""),
                reason=str(body.get("reason") or ""),
                actor=str(body.get("actor") or "practitioner"),
            ))
        elif re.fullmatch(r"/api/farm/devices/([^/]+)/archive", route):
            dev_id = unquote(route.split("/")[4])
            archived_flag = body.get("archived", True) is not False
            force_flag = body.get("force") is True
            self._json(farm_service.archive_device(dev_id, archived=archived_flag, force=force_flag))
        elif re.fullmatch(r"/api/farm/devices/([^/]+)/snapshot", route):
            dev_id = unquote(route.split("/")[4])
            self._json(farm_service.capture_snapshot(dev_id, reason=str(body.get("reason") or "manual")), 201)
        elif re.fullmatch(r"/api/farm/devices/([^/]+)/check-profile", route):
            dev_id = unquote(route.split("/")[4])
            self._json(farm_service.evaluate_prep_profile(dev_id, str(body.get("profile_id") or "")))
        elif re.fullmatch(r"/api/farm/devices/([^/]+)/accounts", route):
            dev_id = unquote(route.split("/")[4])
            record, created = farm_service.upsert_account_alias(dev_id, body)
            self._json({"account": record, "created": created}, 201 if created else 200)
        elif re.fullmatch(r"/api/farm/devices/([^/]+)/assign-role", route):
            dev_id = unquote(route.split("/")[4])
            self._json(
                farm_service.assign_device_role(
                    dev_id,
                    str(body.get("role") or ""),
                    scenario_id=str(body.get("scenario_id") or ""),
                    actor=str(body.get("actor") or "practitioner"),
                    replace=body.get("replace", True) is not False,
                )
            )
        elif route == "/api/farm/appium/start":
            if self.server.preview:
                raise PermissionError("Managed Appium servers cannot be started in demonstration mode.")
            raw_port = body.get("port")
            port_val = None if raw_port in (None, "") else int(raw_port)
            raw_wait = body.get("wait_ready_s")
            wait_s = 0.0 if raw_wait in (None, "") else float(raw_wait)
            self._json(
                farm_service.start_managed_appium(
                    port=port_val,
                    device_id=str(body.get("device_id") or ""),
                    use_drivers=str(body.get("use_drivers") or ""),
                    wait_ready_s=wait_s,
                ),
                201,
            )
        elif route == "/api/farm/appium/stop":
            self._require_live("Stop managed Appium")
            raw_port = body.get("port")
            if raw_port in (None, ""):
                raise ValueError("Provide the managed Appium port to stop.")
            self._json(farm_service.stop_managed_appium(int(raw_port)))
        elif route == "/api/farm/leases/acquire":
            ttl = body.get("ttl_seconds")
            pref_port = body.get("preferred_port")
            kwargs: dict = {}
            if ttl not in (None, ""):
                kwargs["ttl_seconds"] = int(ttl)
            if pref_port not in (None, ""):
                kwargs["preferred_port"] = int(pref_port)
            self._json(
                farm_service.acquire_lease(
                    str(body.get("device_id") or ""),
                    str(body.get("owner") or "practitioner"),
                    **kwargs,
                ),
                201,
            )
        elif route == "/api/farm/leases/reap-stale":
            self._json(farm_service.reap_stale_leases(now_iso=str(body.get("now_iso") or "")))
        elif re.fullmatch(r"/api/farm/leases/([^/]+)/release", route):
            lease_id = unquote(route.split("/")[4])
            self._json(farm_service.release_lease(lease_id, reason=str(body.get("reason") or "released")))
        elif route == "/api/farm/avds/create":
            self._require_live("Create disposable AVD")
            avd_home = wb.DATA / "farm-avds"
            name = str(body.get("name") or "").strip()
            system_image = str(body.get("system_image") or "").strip()
            if not name or not system_image:
                raise ValueError("Provide both an AVD name and a system image.")
            kwargs = {}
            if body.get("display_name"):
                kwargs["display_name"] = str(body["display_name"]).strip()
            if body.get("ram_mb") not in (None, ""):
                kwargs["ram_mb"] = int(body["ram_mb"])
            if body.get("cpu_cores") not in (None, ""):
                kwargs["cpu_cores"] = int(body["cpu_cores"])
            self._call_avd_manager("create_disposable_avd", name, system_image, avd_home, status=201, **kwargs)
        elif re.fullmatch(r"/api/farm/avds/([^/]+)/start", route):
            self._require_live("Start disposable AVD")
            avd_name = unquote(route.split("/")[4])
            if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", avd_name):
                raise ValueError("Invalid AVD name.")
            kwargs = {}
            if body.get("port") not in (None, ""):
                kwargs["port"] = int(body["port"])
            else:
                # Allocate a free even emulator console port (starting at 5556) to avoid multi-AVD collisions.
                from puma_canvas import avd_manager as _am
                used_ports = {
                    int(item["port"])
                    for item in _am.list_avds(probe_live=True)
                    if item.get("running") and item.get("port")
                }
                for cand in range(5556, 5680, 2):
                    if cand not in used_ports:
                        kwargs["port"] = cand
                        break
            if isinstance(body.get("headless"), bool):
                kwargs["headless"] = body["headless"]
            avd_home = self._resolve_farm_avd_home(avd_name)
            if self._call_avd_manager("start_avd", avd_name, avd_home, **kwargs):
                farm_service.record_device_event(
                    avd_name,
                    "avd_started",
                    summary=f"Started AVD '{avd_name}' from '{avd_home}'.",
                    details={"avd_name": avd_name, "avd_home": str(avd_home), "port": kwargs.get("port")},
                    allow_missing=True,
                )
        elif re.fullmatch(r"/api/farm/avds/([^/]+)/stop", route):
            self._require_live("Stop disposable AVD")
            avd_name = unquote(route.split("/")[4])
            if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", avd_name):
                raise ValueError("Invalid AVD name.")
            avd_home = self._resolve_farm_avd_home(avd_name)
            requested_port = int(body["port"]) if body.get("port") not in (None, "") else None
            verified_port = self._resolve_disposable_avd_port(avd_name, avd_home, port=requested_port)
            if verified_port is not None:
                kwargs = {"avd_home": avd_home, "name": avd_name, "port": verified_port}
                if self._call_avd_manager("stop_avd", **kwargs):
                    farm_service.record_device_event(
                        avd_name,
                        "avd_stopped",
                        summary=f"Stopped AVD '{avd_name}'.",
                        details={"avd_name": avd_name, "avd_home": str(avd_home), "port": verified_port},
                        allow_missing=True,
                    )
        elif route == "/api/ecosystem/scenarios/rehearse":
            from puma_canvas.engine.authoring_advanced import rehearse_scenario
            scn_in = body.get("scenario") if isinstance(body.get("scenario"), dict) else body
            devs = {d["id"]: d for d in wb.devices()}
            self._json(rehearse_scenario(
                scn_in,
                param_values=body.get("param_values") if isinstance(body.get("param_values"), dict) else None,
                device_map=devs,
            ))
        elif route == "/api/ecosystem/scenarios/diff":
            from puma_canvas.engine.authoring_advanced import diff_scenario_revisions
            rev_a = body.get("from_revision") if isinstance(body.get("from_revision"), dict) else body.get("rev_a")
            rev_b = body.get("to_revision") if isinstance(body.get("to_revision"), dict) else body.get("rev_b")
            if not isinstance(rev_a, dict) or not isinstance(rev_b, dict):
                raise ValueError("Provide both 'from_revision' and 'to_revision' scenario objects.")
            self._json(diff_scenario_revisions(rev_a, rev_b))
        elif re.fullmatch(r"/api/farm/avds/([^/]+)/snapshot", route):
            self._require_live("Manage AVD snapshot")
            avd_name = unquote(route.split("/")[4])
            if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", avd_name):
                raise ValueError("Invalid AVD name.")
            action = str(body.get("action") or "save").strip().lower()
            if action not in {"save", "restore"}:
                raise ValueError("Unsupported snapshot action. Choose 'save' or 'restore'.")
            snap_name = str(body.get("snapshot_name") or body.get("name") or "").strip()
            avd_home = self._resolve_farm_avd_home(avd_name)
            requested_port = int(body["port"]) if body.get("port") not in (None, "") else None
            verified_port = self._resolve_disposable_avd_port(avd_name, avd_home, port=requested_port)
            if verified_port is not None:
                kwargs = {"port": verified_port, "avd_name": avd_name, "disposable": True}
                if action == "restore":
                    if self._call_avd_manager("load_snapshot", snap_name, **kwargs):
                        farm_service.record_device_event(
                            avd_name,
                            "snapshot_restored",
                            summary=f"Restored AVD snapshot '{snap_name}' on '{avd_name}'.",
                            details={"avd_name": avd_name, "snapshot_name": snap_name, "port": verified_port},
                            allow_missing=True,
                        )
                        try:
                            farm_service.record_environment_transition(
                                avd_name,
                                "snapshot_restored",
                                snapshot_name=snap_name,
                                details={"avd_name": avd_name, "port": verified_port},
                            )
                        except Exception as err:
                            _LOG.warning(
                                "Failed to record snapshot_restored transition for '%s' (%s): %s",
                                avd_name, snap_name, err,
                            )
                else:
                    if self._call_avd_manager("save_snapshot", snap_name, status=201, **kwargs):
                        farm_service.record_device_event(
                            avd_name,
                            "snapshot_saved",
                            summary=f"Saved AVD snapshot '{snap_name}' on '{avd_name}'.",
                            details={"avd_name": avd_name, "snapshot_name": snap_name, "port": verified_port},
                            allow_missing=True,
                        )
        else:
            self._json({"error": "Action not found."}, 404)


def _prepare_native_startup(parser, args):
    native = action_catalog.native_distribution(wb.RESEARCH)
    if not native:
        if args.native_only:
            parser.error("Generate the verified public PUMA catalogue before starting the native installation.")
        return False
    if not args.native_only and not (wb.RESEARCH / "puma" / ".git").exists():
        return False
    from native_catalogue import build_register
    try:
        expected = build_register(wb.RESEARCH)
    except (OSError, ValueError) as error:
        parser.error(f"Cannot verify public PUMA source: {error}")
    register = wb.RESEARCH / "docs" / "puma_app_capabilities.json"
    if json.loads(register.read_text(encoding="utf-8-sig")) != expected:
        parser.error("The installed catalogue does not match the pinned public PUMA source.")
    if not args.data_dir:
        parser.error("Supply a dedicated native installation data directory.")
    identity = dict(native, demo_only=bool(args.preview), canvas_build=wb.CANVAS_BUILD,
                    canvas_source_commit=wb.CANVAS_SOURCE_COMMIT)
    marker = wb.DATA / ".canvas-native-profile.json"
    if marker.is_file():
        profile = json.loads(marker.read_text(encoding="utf-8"))
        if profile != identity:
            parser.error("Different pin, historical profile or wrong mode. Leave this profile untouched. "
                         "Start the candidate in a new directory and import portable plans.")
    else:
        if wb.DATA.exists() and any(wb.DATA.iterdir()):
            parser.error("Choose an empty data directory for a fresh native installation.")
        wb.DATA.mkdir(parents=True, exist_ok=True)
        with marker.open("x", encoding="utf-8") as file:
            json.dump(identity, file)
    os.environ["PUMA_MAP_OFFLINE"] = "1"
    return True


def _port_error(error: OSError, port: int, preview: bool) -> str:
    """Explain an unsuccessful bind without claiming ownership of the other service."""
    winerror = getattr(error, "winerror", None)
    if winerror == 10048 or error.errno in {errno.EADDRINUSE, 10048}:
        detail = "address already in use (port is occupied)"
    elif winerror == 10013 or error.errno in {errno.EACCES, errno.EPERM, 10013}:
        detail = "the operating system denied the bind (the port may be reserved)"
    else:
        detail = f"cannot bind the loopback listener ({error.strerror or error})"
    kind = "Demo" if preview else "Normal"
    launcher = "Start-PUMA-Canvas-Demo.ps1" if preview else "Start-PUMA-Canvas.ps1"
    target = f"127.0.0.1:{port}" if port else "an OS-assigned loopback port"
    result = (
        f"PUMA Canvas {wb.CANVAS_BUILD} | {kind} | Not started: {target}, {detail}.\n"
        "No browser was opened, no profile was initialised, and no other service was stopped."
    )
    if port:
        result += (
            f"\nTo let Windows choose a free port, rerun {launcher} with -Port 0 "
            "(--port 0 when using Python directly). Open only the newly printed address."
        )
    return result


def configure_device_provider(*, preview: bool = False, disable_farm_provider: bool = False) -> str:
    """Register FarmDeviceProvider when Farm is enabled, or keep LocalAdbDeviceProvider for standalone mode."""
    from puma_canvas import device_provider as dp
    env_off = os.environ.get("PUMA_DISABLE_FARM_PROVIDER", "").strip().lower() in {"1", "true", "yes", "on"}
    if preview or disable_farm_provider or env_off:
        dp.reset_device_provider()
        return "local_adb"
    try:
        from puma_canvas import farm_provider
        farm_service.ensure_schema()
        farm_provider.install_farm_provider(service=farm_service)
        return "farm"
    except Exception:
        dp.reset_device_provider()
        return "local_adb"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=None,
                        help="Loopback port (0: let the operating system choose a free port)")
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--preview", action="store_true", help="Run an isolated demo with physical execution disabled")
    parser.add_argument("--native-only", action="store_true", help="Require a verified public Native installation")
    parser.add_argument("--standalone-provider", action="store_true",
                        help="Use LocalAdbDeviceProvider instead of registering FarmDeviceProvider")
    args = parser.parse_args()
    if wb.CANVAS_RELEASE_STAGE == "offline_v1" and not args.preview:
        parser.error("This Canvas release is offline only. Use the Demo launcher. Physical execution is deferred.")

    if args.data_dir is not None:
        wb.DATA = args.data_dir.expanduser().resolve()
    elif args.preview:
        wb.DATA = (wb.PROJECT / "local-data" / "preview").resolve()

    # Safety guard: preview mode must never write to the main production data directory.
    prod_dir = (wb.PROJECT / "local-data").resolve()
    if args.preview and wb.DATA == prod_dir:
        wb.DATA = (prod_dir / "preview").resolve()

    wb.PREVIEW_ONLY = args.preview
    try:
        port = args.port if args.port is not None else int(os.environ.get("PUMA_WORKBENCH_PORT", 8643 if args.preview else 8642))
        if not 0 <= port <= 65535:
            raise ValueError
    except ValueError:
        parser.error("Choose a port from 0 to 65535. Use 0 to let the operating system choose.")

    # Acquire the exact listener before any profile marker, migration or browser work.
    # Port 0 is resolved by bind itself, not by probing and racing another local app.
    try:
        server = FarmHTTPServer(("127.0.0.1", port), Handler)
    except OSError as error:
        print(_port_error(error, port, args.preview), file=sys.stderr, flush=True)
        raise SystemExit(2) from None

    with server, ExitStack() as stack:
        server.preview = args.preview
        native = _prepare_native_startup(parser, args)
        if native:
            # A printed URL means the authored action map is ready for the first
            # browser. Build it only after the register and profile are checked,
            # before any worker, browser, or listener loop can use the cache.
            # This is the same pin-checked in-memory map bootstrap reads; it
            # opens no driver session and does not mark any phone compatible.
            print("Preparing the local action catalogue…", file=sys.stderr, flush=True)
            # Some upstream imports print SDK diagnostics. Keep stdout's first
            # line the actual URL for shell launchers; preserve diagnostics on stderr.
            with redirect_stdout(sys.stderr):
                action_catalog.app_state_models(wb.RESEARCH)
        if args.preview:
            if native:
                preview_seed.ensure_native_demo_db()
            else:
                preview_seed.ensure_preview_db()
            trial_queue.initialize()
            try:
                stack.enter_context(wb.claim_scenario_owner(wb.DATA,"trial-scheduler-profile"))
            except wb.DeviceBusy:
                # Another Demo server on this profile owns timed scheduling.
                server.trial_authority = None
            else:
                server.trial_authority = secrets.token_hex(24)
                trial_queue.disarm_foreign_schedules(server.trial_authority)
                scheduled_stop = threading.Event()
                scheduler = threading.Thread(target=trial_queue.run_scheduler,
                    args=(server.trial_authority,scheduled_stop),name="canvas-demo-trial-scheduler",daemon=True)
                server.trial_scheduler = scheduler
                scheduler.start()
                stack.callback(scheduler.join)
                stack.callback(scheduled_stop.set)
        else:
            # wb.setup() invokes recover_scenario_owners(), which acquires claim_scenario_owner()
            # before expiring any orphaned awaiting_intervention runs.
            wb.setup()
        active_provider = configure_device_provider(
            preview=args.preview,
            disable_farm_provider=args.standalone_provider,
        )
        server.active_provider = active_provider
        worker = None
        if not args.preview:
            worker = threading.Thread(target=wb.worker, name="puma-worker")
            worker.start()
        if not args.preview:
            threading.Thread(target=server.upstream_checker.request, kwargs={"automatic": True},
                             name="canvas-upstream-startup", daemon=True).start()
        address = f"http://127.0.0.1:{server.server_port}/"
        if args.preview:
            mode = "DEMONSTRATION MODE (ISOLATED SYNTHETIC / PHYSICAL EXECUTION DISABLED)"
        else:
            mode = "NORMAL WORKBENCH (PHYSICAL TRANSPORT NOT QUALIFIED)"
        print(f"PUMA Canvas {wb.CANVAS_BUILD} | {mode} | {address}", flush=True)
        print(f"Local data | {wb.DATA}", flush=True)
        if not args.no_browser:
            try:
                opened = webbrowser.open(address)
            except (OSError, webbrowser.Error):
                opened = False
            if not opened:
                print("Browser did not open. Copy the new address above into your browser.", flush=True)
        prev_handlers = {}
        shutdown_started = threading.Event()

        def _handle_shutdown_signal(_signum, _frame):
            if not shutdown_started.is_set():
                shutdown_started.set()
                threading.Thread(target=server.shutdown, name="canvas-signal-shutdown", daemon=True).start()

        for sig_name in ("SIGTERM", "SIGBREAK"):
            sig = getattr(signal, sig_name, None)
            if sig is not None and threading.current_thread() is threading.main_thread():
                try:
                    prev_handlers[sig] = signal.getsignal(sig)
                    signal.signal(sig, _handle_shutdown_signal)
                except (ValueError, OSError):
                    pass
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            for sig, prev in prev_handlers.items():
                try:
                    signal.signal(sig, prev)
                except (ValueError, OSError):
                    pass
            wb.STOP.set()
            wb.WAKE.set()
            worker_finished = True
            if worker:
                if worker.is_alive():
                    print("Closing PUMA Canvas. Active scripts finish cleanup before shutdown.", flush=True)
                worker.join(timeout=15)
                if worker.is_alive():
                    worker_finished = False
                    print("Shutdown wait elapsed (15s); background worker is still finishing cleanup.", flush=True)
            if not args.preview and worker_finished:
                try:
                    conn = wb.connect()
                    try:
                        conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
                    finally:
                        conn.close()
                except (sqlite3.Error, OSError):
                    pass


if __name__ == "__main__":
    main()
