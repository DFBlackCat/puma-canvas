"""Normalize run folders while leaving originals in their existing evidence locations."""

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

APPS = {
    "firefox": ("Firefox", "org.mozilla.firefox"),
    "duckduckgo": ("DuckDuckGo", "com.duckduckgo.mobile.android"),
    "files_by_google": ("Files by Google", "com.google.android.apps.nbu.files"),
}
OUTCOMES = {"PASS", "FAIL", "BLOCKED", "SKIPPED", "INCONCLUSIVE"}
ALIASES = {
    "PASSED": "PASS", "SUCCESS": "PASS", "FAILED": "FAIL", "ERROR": "FAIL",
    "SKIP": "SKIPPED", "NOT_RUN": "SKIPPED", "STARTED": "RUNNING", "START": "RUNNING",
}
RESULT_NAMES = {"results.json", "events.jsonl"}
MANIFEST_NAMES = ("manifest.private.json", "manifest.json")
SUFFIX_KINDS = {".png": "Screenshot", ".jpg": "Screenshot", ".xml": "UI hierarchy",
                ".log": "Log", ".json": "JSON", ".jsonl": "JSONL", ".txt": "Text"}
ID_PATTERN = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}\Z")
HASH_PATTERN = re.compile(r"[0-9a-fA-F]{64}\Z")
GTL_PATTERN = re.compile(r"^(\S+(?: \d\d:\d\d:\d\d,\d+)?) \[(\w+)\] (.*)$", re.ASCII)
NAMED_CASE = re.compile(r"(?:DDG|FILES|DIS|FF)-[A-Z0-9]+\Z")
GTL_ACTION = re.compile(r"\baction_id=(ff-\d+) stage=([A-Z_]+) action=([a-z_][a-z0-9_]*)\b")
GTL_EXECUTION = re.compile(r"^(?:Executing|Executed) action '([a-z_][a-z0-9_]*)'")
MAX_STRUCTURED_SIZE = 32 * 1024 * 1024


def timestamp(value: object) -> str:
    """Return an unambiguous UTC timestamp, or the empty string."""
    if not isinstance(value, str):
        return ""
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.astimezone(timezone.utc).isoformat(timespec="milliseconds") if parsed.tzinfo else ""
    except (ValueError, OverflowError):
        return ""


def source_time(value: object) -> str:
    """Keep the reported text/precision separate from any normalized clock."""
    if not isinstance(value, str) or len(value) > 80:
        return ""
    try:
        datetime.fromisoformat(value)
    except (ValueError, OverflowError):
        return ""
    return value


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def status(value: object) -> str:
    label = str(value or "").strip().upper()
    label = ALIASES.get(label, label)
    return label if label in OUTCOMES | {"RUNNING", "PENDING"} else "UNKNOWN"


def safe_id(value: object) -> str:
    return value if isinstance(value, str) and ID_PATTERN.fullmatch(value) else ""


def sha256(value: object) -> str:
    return value.lower() if isinstance(value, str) and HASH_PATTERN.fullmatch(value) else ""


def _strings(path: Path, *, legacy_log: bool = False) -> list[str]:
    if path.stat().st_size > MAX_STRUCTURED_SIZE:
        raise ValueError(f"{path.name} exceeds the 32 MiB structured input limit.")
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8-sig").splitlines()
    except UnicodeDecodeError:
        if not legacy_log:
            raise
        return raw.decode("cp1252", errors="replace").splitlines()


def _json(path: Path) -> dict[str, Any]:
    value = json.loads("\n".join(_strings(path)))
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} must contain a JSON object.")
    return value


def discover(source: Path) -> list[Path]:
    """Find individual run folders, or accept a selected JSON or JSONL file."""
    if source.is_file():
        if source.suffix.lower() not in {".json", ".jsonl"}:
            raise ValueError("Select a JSON report, a JSONL event log, or a run folder.")
        return [source]
    if not source.is_dir():
        raise ValueError("The import path does not exist.")
    return sorted({p.parent for p in source.rglob("*") if p.is_file() and p.name in RESULT_NAMES})


def _app_id(folder: Path, metadata: dict[str, Any], override: str) -> str:
    if override:
        return override
    package = metadata.get("app_package") or metadata.get("package")
    for app_id, (_, app_package) in APPS.items():
        if app_package == package:
            return app_id
    for app_id in APPS:
        if app_id in folder.parts:
            return app_id
    return safe_id(metadata.get("app_id")) or safe_id(package) or "unknown"


def _event(line: str, filename: str, number: int) -> tuple[dict[str, Any], bool] | None:
    obj = json.loads(line)
    if not isinstance(obj, dict):
        return None
    stage = safe_id(obj.get("stage") or obj.get("action") or obj.get("event"))
    case = safe_id(obj.get("scenario") or obj.get("case") or obj.get("case_id"))
    if not case and stage:
        case = stage if NAMED_CASE.fullmatch(stage) else ""
    outcome = status(obj.get("status"))
    final = bool(case and (case == stage or not stage or stage in {"scenario", "result", "scenario-result"}))
    return {
        "at": timestamp(obj.get("utc") or obj.get("timestamp") or obj.get("started_utc")),
        "timestamp_raw": str(obj.get("utc") or obj.get("timestamp") or "")[:80],
        "kind": "Filesystem check" if stage == "filesystem-check" else "Checkpoint",
        "case": case, "stage": stage or "event", "status": outcome, "action": "", "action_id": "",
        "raw_status": str(obj.get("status") or "")[:80],
        "expected_hash": sha256(obj.get("expected_sha256")),
        "observed_hash": sha256(obj.get("observed_sha256") or obj.get("sha256")),
        "source": filename, "line": number,
    }, final


def _gtl(line: str, filename: str, number: int) -> dict[str, Any] | None:
    match = GTL_PATTERN.match(line)
    if not match:
        return None
    raw_at, level, message = match.groups()
    action = GTL_ACTION.search(message)
    execution = GTL_EXECUTION.match(message)
    action_id, stage, action_name = action.groups() if action else ("", level.lower(), "")
    if execution:
        action_name = execution.group(1)
        stage = "Executing" if message.startswith("Executing") else "Executed"
    return {
        "at": timestamp(raw_at), "timestamp_raw": raw_at, "kind": "GTL",
        "case": "", "stage": stage, "action": action_name, "action_id": action_id,
        "status": "FAIL" if stage == "FAILED" else "UNKNOWN",
        "raw_status": level, "expected_hash": "", "observed_hash": "",
        "source": filename, "line": number,
    }


def normalize(source: Path, override: str = "", *, active: dict[str, Any] | None = None) -> dict[str, Any]:
    """Read Firefox envelopes, per-case summaries, and JSONL scenario events."""
    folder = source if source.is_dir() else source.parent
    report = source if source.is_file() and source.suffix.lower() == ".json" else folder / "results.json"
    log = source if source.is_file() and source.suffix.lower() == ".jsonl" else folder / "events.jsonl"
    if not report.exists() and not log.exists():
        raise ValueError("No result report or event log was found.")
    raw = _json(report) if report.exists() else {}
    metadata = {}
    warnings = []
    for name in MANIFEST_NAMES:
        file = folder / name
        if file.is_file():
            try:
                metadata.update(_json(file))
            except ValueError as err:
                warnings.append(f"{name}: {err}")
    if isinstance(raw.get("metadata"), dict):
        metadata.update(raw["metadata"])
    if active:
        metadata.update({key: value for key, value in active.items() if value})
    app_id = _app_id(folder.resolve(), metadata, override)
    name, package = APPS.get(app_id, (app_id.replace("_", " ").title(), ""))
    if active and active.get("app_name"):
        name = active["app_name"]
    cases = {}
    events = []
    results = next((raw[key] for key in ("scenarios", "cases", "results") if key in raw), raw)
    if not isinstance(results, dict):
        raise ValueError("The scenario results must be a JSON object.")
    for key, value in results.items():
        if not safe_id(key) or key in {"metadata", "warnings", "schema_version", "manifest"}:
            continue
        obj = value if isinstance(value, dict) else {"status": value}
        raw_status = obj.get("status")
        if not isinstance(raw_status, str):
            if results is raw:
                continue
            # Explicit case collections must retain incomplete entries. Dropping
            # one could turn a partially reported execution into a clean pass.
            raw_status = ""
        observed = obj.get("observed")
        check = obj | observed if isinstance(observed, dict) else obj
        cases[key] = {
            "id": key, "status": status(raw_status), "raw_status": raw_status[:80],
            "expected_hash": sha256(check.get("expected_sha256")),
            "observed_hash": sha256(check.get("observed_sha256") or check.get("sha256")),
            "source": report.name, "source_ref": key,
            "at": timestamp(obj.get("utc") or obj.get("timestamp")),
            "source_time_raw": source_time(obj.get("utc") or obj.get("timestamp")),
            "action": str(obj.get("action") or "")[:80], "expected": str(obj.get("expected") or "")[:600],
            "observation": str(obj.get("observation_code") or "")[:180], "capture": str(obj.get("capture") or "")[:80],
        }
    summary_ids = set(cases)
    if log.exists():
        for number, line in enumerate(_strings(log), 1):
            if not line.strip():
                continue
            try:
                parsed = _event(line, log.name, number)
            except (ValueError, TypeError):
                warnings.append(f"Invalid JSONL row at {log.name}:{number}")
                continue
            if not parsed:
                continue
            event, final = parsed
            events.append(event)
            key = event["case"]
            if final and event["status"] in OUTCOMES:
                if key in summary_ids:
                    if not cases[key]["at"] and event["status"] == cases[key]["status"]:
                        cases[key]["at"] = event["at"]
                        if event["at"] and not cases[key].get("source_time_raw"):
                            cases[key]["source_time_raw"] = source_time(event.get("timestamp_raw"))
                else:
                    cases[key] = {
                        "id": key, "status": event["status"], "raw_status": event["raw_status"],
                        "expected_hash": event["expected_hash"], "observed_hash": event["observed_hash"],
                        "source": log.name, "source_ref": str(number), "at": event["at"],
                        "source_time_raw": source_time(event.get("timestamp_raw")),
                    }
    for file in sorted(folder.glob("*gtl*.log")):
        for number, line in enumerate(_strings(file, legacy_log=True), 1):
            event = _gtl(line, file.name, number)
            if event:
                events.append(event)
    events.sort(key=lambda event: event["at"] or event["timestamp_raw"] or "\uffff")
    artifacts = []
    for file in sorted(folder.iterdir()):
        if not file.is_file() or file.suffix.lower() not in SUFFIX_KINDS:
            continue
        st = file.stat()
        mtime_utc = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(timespec="milliseconds")
        artifacts.append({"name": file.name, "kind": SUFFIX_KINDS[file.suffix.lower()],
                          "path": str(file.resolve()), "size": st.st_size, "sha256": digest(file),
                          "mtime_utc": mtime_utc, "timestamp_provenance": "host_filesystem_mtime"})
    parent_console = folder.parent / "console.log"
    if parent_console.is_file() and not any(row["name"] == "console.log" for row in artifacts):
        st = parent_console.stat()
        mtime_utc = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(timespec="milliseconds")
        artifacts.append({"name": "console.log", "kind": "Log", "path": str(parent_console.resolve()),
                          "size": st.st_size, "sha256": digest(parent_console),
                          "mtime_utc": mtime_utc, "timestamp_provenance": "host_filesystem_mtime"})
    source_key = str(folder.resolve()) if source.is_dir() or source.name in RESULT_NAMES else str(source.resolve())
    app_package = safe_id(metadata.get("app_package") or metadata.get("package")) or package
    started = timestamp(metadata.get("started_utc"))
    event_dates = [event["at"] for event in events if event["at"]]
    ledger_check = {}
    if (folder / "ledger.jsonl").is_file():
        try:
            import execution_ledger
            ledger_check = execution_ledger.verify_ledger(folder)
        except Exception:
            ledger_check = {}
    return {
        "source": source_key, "app_id": app_id, "app_name": name, "app_package": app_package,
        "ledger_integrity": ledger_check,
        "run_label": safe_id(metadata.get("run_id")) or safe_id(folder.name),
        "started": started or min(event_dates, default=""), "ended": max(event_dates, default=""),
        "source_started_raw": source_time(metadata.get("started_utc")),
        "declared_execution_channel": (
            str(metadata["execution_channel"]) if metadata.get("execution_channel") in ("physical", "synthetic") else ""
        ),
        "app_version": safe_id(metadata.get("observed_app_version") or metadata.get("versionName")
                               or metadata.get("version")),
        "app_build": safe_id(str(metadata.get("build") or metadata.get("versionCode") or "")),
        "pinned_version": safe_id(metadata.get("supported_version")),
        "android": safe_id(str(metadata.get("android_release") or metadata.get("android") or "")),
        "api": safe_id(str(metadata.get("android_sdk") or metadata.get("api") or "")),
        "model": str(metadata.get("model") or metadata.get("device_model") or "")[:100],
        "locale": safe_id(metadata.get("locale")),
        "serial": str(metadata.get("serial") or "")[:200],
        "device_id": (active or {}).get("device_id", ""), "device_label": (active or {}).get("device_label", ""),
        "epoch_id": (active or {}).get("epoch_id", ""),
        "template_id": (active or {}).get("template_id", ""),
        "template_revision": (active or {}).get("template_revision", 0),
        "scope": str(metadata.get("evidence_scope") or "")[:600],
        "commit": safe_id(metadata.get("commit")),
        "case_rows": list(cases.values()), "events": events, "artifacts": artifacts, "warnings": warnings,
    }


PRIVATE_FIELD = re.compile(r"(?i)(password|passcode|cookie|secret|token|(^|_)pin($|_)|credential)")


def _projection(value, depth: int = 0):
    if depth >= 4:
        return "…"
    if isinstance(value, dict):
        return {str(key)[:100]: _projection(item, depth + 1)
                for key, item in list(value.items())[:30] if not PRIVATE_FIELD.search(str(key))}
    if isinstance(value, list):
        return [_projection(item, depth + 1) for item in value[:30]]
    if isinstance(value, str):
        return value[:650]
    return value


def populate_observations(record: dict) -> None:
    """Project structured observations from a checked, indexed source without changing it."""
    sources, unavailable = {}, {}
    used = {case["source"] for case in record.get("case_rows", [])}
    for artifact in record.get("artifacts", []):
        name = artifact["name"]
        if name in used and name.endswith((".json", ".jsonl")):
            path = Path(artifact["path"])
            try:
                if path.stat().st_size > MAX_STRUCTURED_SIZE:
                    unavailable[name] = "Source exceeds the preview limit"
                    continue
                if digest(path) != artifact["sha256"]:
                    unavailable[name] = "Source has changed since import"
                    continue
                sources[name] = _strings(path) if name.endswith(".jsonl") else _json(path)
            except (OSError, ValueError):
                unavailable[name] = "Indexed source unavailable"
    for case in record.get("case_rows", []):
        source = sources.get(case["source"])
        if case["source"] in unavailable:
            case["recorded_details_state"] = unavailable[case["source"]]
        ref = case["source_ref"]
        if isinstance(source, list) and ref.isdigit():
            index = int(ref) - 1
            if not 0 <= index < len(source):
                continue
            try:
                row = json.loads(source[index])
            except (ValueError, TypeError):
                continue
        elif isinstance(source, dict):
            entries = next((source[key] for key in ("scenarios", "cases", "results") if key in source), source)
            row = entries.get(ref) if isinstance(entries, dict) else None
        else:
            continue
        if not isinstance(row, dict):
            continue
        details = row.get("observed")
        if details is None:
            details = {key: value for key, value in row.items() if key not in {
                "status", "utc", "timestamp", "stage", "scenario", "case", "case_id", "action",
                "expected", "capture", "error", "traceback", "observation_code", "parameters",
            }}
        if details not in (None, "", [], {}):
            case["recorded_details"] = _projection(details)

