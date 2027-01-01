"""Interactive failure intervention, DAG blast-radius analysis, and operator recovery decisions.

Provides append-only SQLite persistence with monotonic state transitions,
fast missing-element versus uncertain-physical-effect classification,
authoritative dependency blast-radius calculation, strict parameter override
validation against action_catalog definitions, and a thread-safe in-process
waiter registry for pausing and resuming active scenario runs.
"""

from __future__ import annotations

import copy
from datetime import datetime, timezone
from hashlib import sha256
import hmac
import inspect
import json
import logging
import math
import os
import re
import secrets
import sqlite3
import threading
from typing import Any

import action_catalog
import workbench as wb
from . import diagnostics_bundle
from .provenance import _is_sensitive_param
from .validator import _topological_waves

_LOG = logging.getLogger(__name__)

DEFAULT_MAX_RETRIES = 3

VALID_EXECUTION_POLICIES: tuple[str, ...] = ("strict", "assisted", "best_effort")

VALID_STATUSES = frozenset({"pending", "resolved", "cancelled", "expired"})
VALID_DECISIONS = frozenset({
    "retry_step",
    "assisted_execute",
    "manual_substitute",
    "skip_with_dependents",
    "stop_run",
})
VALID_MANUAL_OUTCOMES = frozenset({"observed", "unresolved"})

UNCERTAIN_OUTCOME_STATUSES = frozenset({
    "uncertain_outcome",
    "partial_completion",
    "digest_mismatch",
    "outcome_unknown",
    "transport_unavailable",
    "host_timeout",
    "execution_interrupted",
})
_UNCERTAIN_OUTCOME_STATUSES = UNCERTAIN_OUTCOME_STATUSES
_UNCERTAIN_STAGES = frozenset({
    "activity_observed_completed",
    "post_activity",
})
_UNCERTAIN_TERMINATION_REASONS = frozenset({
    "host_timeout",
    "stop_requested",
    "owner_lost",
    "transport_failure",
})

_MISSING_ELEMENT_RE = re.compile(
    r"(no\s*such\s*element|nosuchelementexception|searchcell|elementnotfound|"
    r"unable to locate element|unable to locate|element could not be located|"
    r"could not find.*element|locator|xpath|resource[-_]id|accessibility[-_ ]id|"
    r"resultsviewtable)",
    re.IGNORECASE,
)
_CLEAR_SELECTOR_EXCEPTION_RE = re.compile(
    r"(nosuchelementexception|elementnotfound|unable to locate element|"
    r"element could not be located|no such element)",
    re.IGNORECASE,
)
_SELECTOR_EXTRACT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?:accessibility[_ ]id|resource[-_]id|xpath|selector|locator|with value)\s*[:=]\s*['\"`]?([^'\"`,;\r\n]{2,120})['\"`]?",
        re.IGNORECASE,
    ),
    re.compile(
        r"using\s+[a-z0-9_ -]{2,32}\s+with\s+value\s+['\"`]([^'\"`\r\n]{2,120})['\"`]",
        re.IGNORECASE,
    ),
    re.compile(r"\b([a-z][a-z0-9_.]*:id/[A-Za-z0-9_.-]{2,80})\b"),
    re.compile(r"(\(?//XCUIElementType[^\r\n]{2,140}\)\[\d+\]|//XCUIElementType[A-Za-z0-9_\[\]@='\" .:/-]+)"),
    re.compile(
        r"\b([A-Z][a-zA-Z0-9]*(?:Cell|Table|View|Button|Field|Bar|Row|Item|List|Input|Sheet|Alert|Banner|Card|Tab|Header|Footer))\b"
    ),
)

_INTERVENTION_COLS: tuple[str, ...] = (
    "intervention_id",
    "scenario_run_id",
    "node_id",
    "device_id",
    "status",
    "attempt_number",
    "retry_count",
    "max_retries",
    "failure_category",
    "fast_missing_element",
    "selector_hint",
    "uncertain_physical_effect",
    "headline",
    "plain_explanation",
    "technical_details_json",
    "screenshot_path",
    "progress_json",
    "blast_radius_json",
    "allowed_decisions_json",
    "retry_blocked_reason",
    "parameter_specs_json",
    "created_at",
    "resolved_at",
    "decision",
    "decision_token_sha256",
    "operator",
    "note",
    "outcome",
    "evidence_ref",
    "input_overrides_json",
    "journal_entry_id",
    "skipped_node_ids_json",
    "dependency_skipped_node_ids_json",
)

_WAITER_LOCK = threading.Lock()
_WAITERS: dict[tuple[str, str], dict[str, Any]] = {}
_SCHEMA_LOCK = threading.Lock()
_SCHEMA_READY_KEYS: set[tuple[str, int, int]] = set()

_VALIDATION_ERROR_RE = re.compile(
    r"(missing\s+(?:required|mandatory)|required\s+(?:input|parameter|field)|"
    r"parameter\s+schema|invalid\s+parameter|pre[- ]run\s+validation|"
    r"validation\s+error|input\s+validation|mandatory\s+input)",
    re.IGNORECASE,
)
_VALIDATION_EXC_TYPES = frozenset({"ValueError", "TypeError", "KeyError"})
_VALIDATION_OUTCOME_STATUSES = frozenset({
    "missing_input",
    "validation_error",
    "schema_error",
    "invalid_parameter",
    "invalid_input",
})
_VERSION_BLOCKER_EXC_TYPES = frozenset({"VersionMismatchError"})
_VERSION_BLOCKER_OUTCOME_STATUSES = frozenset({
    "approval_version_changed",
    "version_mismatch",
    "version_drift_blocked",
})
_VERSION_BLOCKER_RE = re.compile(
    r"(approval_version_changed|versionmismatcherror|version\s+drift\s+blocked)",
    re.IGNORECASE,
)
_SECURITY_EXC_TYPES = frozenset({"PermissionError", "DeviceBusy", "ReceiptConflict"})
_REQUIRED_NODE_RUN_COLS: tuple[str, ...] = (
    "skip_reason",
    "skipped_by_node_id",
    "intervention_id",
)
_REQUIRED_TRIGGERS: frozenset[str] = frozenset({
    "trg_scenario_run_interventions_no_delete",
    "trg_scenario_run_interventions_monotonic",
})
_SCHEMA_READY_CACHE_CAP = 256


def _validate_execution_policy_str(value: Any, label: str = "execution_policy") -> str:
    if not isinstance(value, str):
        raise ValueError(
            f"Invalid {label} type {type(value).__name__}. Expected a non-empty string."
        )
    norm = value.strip().lower()
    if not norm:
        raise ValueError(
            f"{label} cannot be empty or whitespace-only. "
            f"Choose one of: {', '.join(VALID_EXECUTION_POLICIES)}."
        )
    if norm not in VALID_EXECUTION_POLICIES:
        raise ValueError(
            f"Invalid {label} {value!r}. "
            f"Choose one of: {', '.join(VALID_EXECUTION_POLICIES)}."
        )
    return norm


def parse_execution_policy_request(
    payload: dict[str, Any],
    defaults: dict[str, Any] | None = None,
) -> tuple[str, bool]:
    """Strictly validate and resolve execution policy settings from a request payload.

    Returns ``(effective_policy, effective_interactive_recovery_bool)``.
    """
    if not isinstance(payload, dict):
        raise ValueError("Request payload must be a JSON object.")

    if isinstance(defaults, dict) and "execution_policy" in defaults and defaults["execution_policy"] is not None:
        _validate_execution_policy_str(defaults["execution_policy"], "scenario default execution_policy")

    raw_ep: str | None = None
    if "execution_policy" in payload and payload["execution_policy"] is not None:
        raw_ep = _validate_execution_policy_str(payload["execution_policy"], "execution_policy")

    raw_ir: bool | None = None
    if "interactive_recovery" in payload and payload["interactive_recovery"] is not None:
        ir_val = payload["interactive_recovery"]
        if not isinstance(ir_val, bool):
            raise ValueError(
                f"Invalid interactive_recovery value {ir_val!r}. Expected a boolean (true or false)."
            )
        raw_ir = ir_val

    if raw_ep is not None and raw_ir is not None:
        if raw_ep in ("strict", "best_effort") and raw_ir is True:
            raise ValueError(
                f"Contradictory execution policy request: execution_policy={raw_ep!r} "
                "cannot be combined with interactive_recovery=true."
            )
        if raw_ep == "assisted" and raw_ir is False:
            raise ValueError(
                "Contradictory execution policy request: execution_policy='assisted' "
                "cannot be combined with interactive_recovery=false."
            )

    effective_policy = resolve_execution_policy(
        execution_policy=raw_ep,
        interactive_recovery=raw_ir,
        scenario_defaults=defaults,
    )
    return effective_policy, (effective_policy == "assisted")


def resolve_execution_policy(
    execution_policy: Any = None,
    interactive_recovery: bool | None = None,
    scenario_defaults: dict[str, Any] | None = None,
) -> str:
    """Resolve the authoritative execution policy for a scenario run.

    Priority:
    1. Explicit non-empty ``execution_policy`` (validated strictly).
    2. ``interactive_recovery=True`` -> ``"assisted"``.
    3. ``interactive_recovery=False`` -> ``"strict"``.
    4. ``scenario_defaults["execution_policy"]`` (validated strictly).
    5. Default ``"strict"``.
    """
    def_policy: str | None = None
    if isinstance(scenario_defaults, dict) and "execution_policy" in scenario_defaults and scenario_defaults["execution_policy"] is not None:
        def_policy = _validate_execution_policy_str(
            scenario_defaults["execution_policy"],
            "scenario default execution_policy",
        )
    if execution_policy is not None:
        return _validate_execution_policy_str(execution_policy, "execution_policy")
    if interactive_recovery is not None and not isinstance(interactive_recovery, bool):
        raise ValueError(
            f"Invalid interactive_recovery value {interactive_recovery!r}. Expected a boolean (true or false)."
        )
    if interactive_recovery is True:
        return "assisted"
    if interactive_recovery is False:
        return "strict"
    if def_policy is not None:
        return def_policy
    return "strict"


def _policy_from_fitness(fit: dict[str, Any] | None) -> str:
    if not isinstance(fit, dict):
        return "strict"
    raw = str(fit.get("execution_policy") or "").strip().lower()
    if raw in VALID_EXECUTION_POLICIES:
        return raw
    return "assisted" if fit.get("interactive_recovery") else "strict"


def reset_schema_cache() -> None:
    """Clear memoised schema-readiness entries (used after schema resets or missing-table recovery)."""
    with _SCHEMA_LOCK:
        _SCHEMA_READY_KEYS.clear()


def _db_schema_cache_key(db: sqlite3.Connection) -> tuple[str, int, int] | None:
    try:
        rows = db.execute("PRAGMA database_list").fetchall()
        main_file = ""
        for r in rows:
            if str(r[1]) == "main":
                main_file = str(r[2] or "")
                break
        if not main_file:
            return None
        abs_path = os.path.abspath(main_file)
        st = os.stat(abs_path)
        return (os.path.normcase(abs_path), int(st.st_ino), int(st.st_ctime_ns))
    except OSError:
        return None


def _is_missing_schema_error(err: sqlite3.OperationalError) -> bool:
    msg = str(err).lower()
    return "no such table" in msg or "no such column" in msg


def best_effort_block_reason(
    *,
    node: dict[str, Any],
    diag: dict[str, Any] | None = None,
    error: str = "",
    outcome: str = "",
    outcome_status: str = "",
    state: str = "failed",
    classification: dict[str, Any] | None = None,
    dispatched: bool = True,
) -> str:
    """Return a non-empty block reason when best_effort must NOT auto-skip a step failure."""
    diag_dict = diag if isinstance(diag, dict) else {}
    cls = classification if isinstance(classification, dict) else classify_step_failure(
        node=node,
        diag=diag_dict,
        error=error,
        outcome=outcome,
        outcome_status=outcome_status,
        state=state,
    )
    out_st = str(outcome_status or diag_dict.get("outcome_status") or "").strip().lower()
    exc_type = str(diag_dict.get("exception_type") or "").strip()
    if not exc_type and ":" in str(error or ""):
        prefix = str(error).split(":", 1)[0].strip()
        if prefix.isidentifier():
            exc_type = prefix
    blob = " ".join(
        str(part)
        for part in (
            exc_type,
            diag_dict.get("exception_message"),
            diag_dict.get("appium_error"),
            error,
            outcome,
        )
        if part
    )

    if cls.get("uncertain_physical_effect") or out_st in _UNCERTAIN_OUTCOME_STATUSES or str(state or "").lower() == "inconclusive":
        return "uncertain_physical_effect"
    if exc_type in _VERSION_BLOCKER_EXC_TYPES or out_st in _VERSION_BLOCKER_OUTCOME_STATUSES or _VERSION_BLOCKER_RE.search(blob):
        return "version_drift_blocker"
    if exc_type in _SECURITY_EXC_TYPES:
        return "security_or_admission_blocker"
    if (
        exc_type in _VALIDATION_EXC_TYPES
        or out_st in _VALIDATION_OUTCOME_STATUSES
        or _VALIDATION_ERROR_RE.search(blob)
        or (not dispatched and out_st == "pre_activity_not_started")
    ):
        return "validation_or_missing_input"
    return ""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _safe_json_loads(raw: Any, default: Any) -> Any:
    if not raw or not isinstance(raw, str):
        return copy.deepcopy(default)
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, type(default)) else copy.deepcopy(default)
    except (ValueError, TypeError):
        return copy.deepcopy(default)


def _token_sha256(token: str) -> str:
    return sha256(token.encode("utf-8")).hexdigest()


def _table_exists(db: sqlite3.Connection, table_name: str) -> bool:
    row = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone()
    return row is not None


def ensure_schema(db: sqlite3.Connection, *, force: bool = False) -> None:
    """Create scenario_run_interventions table, triggers, and additive node columns without implicit commit."""
    cache_key = None if force else _db_schema_cache_key(db)
    if cache_key is not None:
        with _SCHEMA_LOCK:
            cached = cache_key in _SCHEMA_READY_KEYS
        if cached:
            try:
                if _table_exists(db, "scenario_run_interventions"):
                    node_cols = {r[1] for r in db.execute("PRAGMA table_info(scenario_node_runs)").fetchall()}
                    triggers = {
                        r[0]
                        for r in db.execute(
                            "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='scenario_run_interventions'"
                        ).fetchall()
                    }
                    if (
                        set(_REQUIRED_NODE_RUN_COLS).issubset(node_cols)
                        and _REQUIRED_TRIGGERS.issubset(triggers)
                    ):
                        return
            except sqlite3.Error:
                pass
            with _SCHEMA_LOCK:
                _SCHEMA_READY_KEYS.discard(cache_key)
    db.execute("""
        CREATE TABLE IF NOT EXISTS scenario_run_interventions (
            intervention_id TEXT PRIMARY KEY,
            scenario_run_id TEXT NOT NULL,
            node_id TEXT NOT NULL,
            device_id TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL CHECK(status IN ('pending','resolved','cancelled','expired')),
            attempt_number INTEGER NOT NULL DEFAULT 1,
            retry_count INTEGER NOT NULL DEFAULT 0,
            max_retries INTEGER NOT NULL DEFAULT 3,
            failure_category TEXT NOT NULL DEFAULT 'automation_failure',
            fast_missing_element INTEGER NOT NULL DEFAULT 0 CHECK(fast_missing_element IN (0, 1)),
            selector_hint TEXT NOT NULL DEFAULT '',
            uncertain_physical_effect INTEGER NOT NULL DEFAULT 0 CHECK(uncertain_physical_effect IN (0, 1)),
            headline TEXT NOT NULL DEFAULT '',
            plain_explanation TEXT NOT NULL DEFAULT '',
            technical_details_json TEXT NOT NULL DEFAULT '{}',
            screenshot_path TEXT NOT NULL DEFAULT '',
            progress_json TEXT NOT NULL DEFAULT '{}',
            blast_radius_json TEXT NOT NULL DEFAULT '{}',
            allowed_decisions_json TEXT NOT NULL DEFAULT '[]',
            retry_blocked_reason TEXT NOT NULL DEFAULT '',
            parameter_specs_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            resolved_at TEXT NOT NULL DEFAULT '',
            decision TEXT NOT NULL DEFAULT '',
            decision_token_sha256 TEXT NOT NULL DEFAULT '',
            operator TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT '',
            outcome TEXT NOT NULL DEFAULT '',
            evidence_ref TEXT NOT NULL DEFAULT '',
            input_overrides_json TEXT NOT NULL DEFAULT '{}',
            journal_entry_id TEXT NOT NULL DEFAULT '',
            skipped_node_ids_json TEXT NOT NULL DEFAULT '[]',
            dependency_skipped_node_ids_json TEXT NOT NULL DEFAULT '[]'
        )
    """)
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_scenario_run_interventions_run "
        "ON scenario_run_interventions(scenario_run_id, created_at ASC)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_scenario_run_interventions_status "
        "ON scenario_run_interventions(scenario_run_id, status)"
    )
    db.execute("""
        CREATE TRIGGER IF NOT EXISTS trg_scenario_run_interventions_no_delete
        BEFORE DELETE ON scenario_run_interventions
        BEGIN
            SELECT RAISE(ABORT, 'Scenario run intervention records cannot be deleted');
        END
    """)
    db.execute("""
        CREATE TRIGGER IF NOT EXISTS trg_scenario_run_interventions_monotonic
        BEFORE UPDATE ON scenario_run_interventions
        WHEN NOT (
            OLD.status = 'pending'
            AND NEW.status IN ('resolved', 'cancelled', 'expired')
            AND NEW.resolved_at != ''
            AND NEW.intervention_id = OLD.intervention_id
            AND NEW.scenario_run_id = OLD.scenario_run_id
            AND NEW.node_id = OLD.node_id
            AND NEW.device_id = OLD.device_id
            AND NEW.attempt_number = OLD.attempt_number
            AND NEW.retry_count = OLD.retry_count
            AND NEW.max_retries = OLD.max_retries
            AND NEW.failure_category = OLD.failure_category
            AND NEW.fast_missing_element = OLD.fast_missing_element
            AND NEW.selector_hint = OLD.selector_hint
            AND NEW.uncertain_physical_effect = OLD.uncertain_physical_effect
            AND NEW.headline = OLD.headline
            AND NEW.plain_explanation = OLD.plain_explanation
            AND NEW.technical_details_json = OLD.technical_details_json
            AND NEW.screenshot_path = OLD.screenshot_path
            AND NEW.progress_json = OLD.progress_json
            AND NEW.blast_radius_json = OLD.blast_radius_json
            AND NEW.allowed_decisions_json = OLD.allowed_decisions_json
            AND NEW.retry_blocked_reason = OLD.retry_blocked_reason
            AND NEW.parameter_specs_json = OLD.parameter_specs_json
            AND NEW.created_at = OLD.created_at
            AND NEW.decision_token_sha256 = OLD.decision_token_sha256
            AND (
                NEW.status != 'resolved'
                OR NEW.decision IN (
                    'retry_step',
                    'assisted_execute',
                    'manual_substitute',
                    'skip_with_dependents',
                    'stop_run'
                )
            )
        )
        BEGIN
            SELECT RAISE(ABORT, 'Intervention transition is not permitted or modifies immutable diagnosis fields');
        END
    """)
    node_runs_ready = False
    if _table_exists(db, "scenario_node_runs"):
        existing_cols = {row[1] for row in db.execute("PRAGMA table_info(scenario_node_runs)").fetchall()}
        for col_name, col_def in (
            ("skip_reason", "TEXT NOT NULL DEFAULT ''"),
            ("skipped_by_node_id", "TEXT NOT NULL DEFAULT ''"),
            ("intervention_id", "TEXT NOT NULL DEFAULT ''"),
        ):
            if col_name not in existing_cols:
                db.execute(f"ALTER TABLE scenario_node_runs ADD COLUMN {col_name} {col_def}")
        node_runs_ready = True
    if cache_key is not None and node_runs_ready:
        with _SCHEMA_LOCK:
            if len(_SCHEMA_READY_KEYS) >= _SCHEMA_READY_CACHE_CAP:
                _SCHEMA_READY_KEYS.clear()
            _SCHEMA_READY_KEYS.add(cache_key)
    elif force:
        refresh_key = _db_schema_cache_key(db)
        if refresh_key is not None and node_runs_ready:
            with _SCHEMA_LOCK:
                if len(_SCHEMA_READY_KEYS) >= _SCHEMA_READY_CACHE_CAP:
                    _SCHEMA_READY_KEYS.clear()
                _SCHEMA_READY_KEYS.add(refresh_key)


def _short_selector_label(selector_hint: str) -> str:
    """Return a concise element identifier for plain-English headlines without leaking raw XPath."""
    raw = str(selector_hint or "").strip()
    if not raw:
        return ""
    if "/" not in raw and "[" not in raw and len(raw) <= 48:
        return raw
    attr_matches = re.findall(r"@(?:name|label|resource-id|content-desc|id)\s*=\s*['\"]([^'\"\]]+)", raw)
    if attr_matches:
        return str(attr_matches[-1]).strip()[:48]
    rid = re.search(r":id/([A-Za-z0-9_.-]+)", raw)
    if rid:
        return rid.group(1)[:48]
    named = re.search(
        r"\b([A-Z][a-zA-Z0-9]*(?:Cell|Table|View|Button|Field|Bar|Row|Item|List|Input|Sheet|Alert|Banner|Card|Tab|Header|Footer))\b",
        raw,
    )
    if named:
        return named.group(1)[:48]
    return ""


def _extract_selector_hint(diag: dict[str, Any], error_text: str, outcome_text: str) -> str:
    for key in ("selector", "locator", "missing_element", "selector_hint"):
        val = str(diag.get(key) or "").strip()
        if val:
            return val[:160]
    sel_diag = diagnostics_bundle.build_selector_diagnostics({"diagnostics": diag, "error": error_text})
    if sel_diag.get("expression"):
        return str(sel_diag["expression"]).strip()[:160]
    blob = " ".join(
        str(part)
        for part in (
            diag.get("exception_message"),
            diag.get("appium_error"),
            error_text,
            outcome_text,
        )
        if part
    )
    if not blob:
        return ""
    for pat in _SELECTOR_EXTRACT_PATTERNS:
        m = pat.search(blob)
        if m:
            raw_cand = str(m.group(1) or "").strip()
            if raw_cand.startswith(("//", "(//")):
                candidate = raw_cand.strip("'\"`.,;:")
            else:
                candidate = raw_cand.strip("'\"`()[].,;:")
            if candidate and candidate.lower() not in {"element", "locator", "selector", "exception", "error"}:
                return candidate[:160]
    return ""


def classify_step_failure(
    *,
    node: dict[str, Any],
    diag: dict[str, Any] | None = None,
    error: str = "",
    outcome: str = "",
    outcome_status: str = "",
    state: str = "failed",
    elapsed_ms: int | None = None,
    app_name: str = "",
    action_label: str = "",
    retry_count: int = 0,
    max_retries: int = DEFAULT_MAX_RETRIES,
) -> dict[str, Any]:
    """Classify a failed or uncertain step into practitioner-readable diagnosis and allowed decisions."""
    diag_dict = dict(diag) if isinstance(diag, dict) else {}
    step_payload = {
        "state": state,
        "status": state,
        "error": error,
        "observation": outcome,
        "message": outcome,
        "diagnostics": diag_dict,
    }
    three_way = diagnostics_bundle.classify_failure_three_way(step_payload)
    failure_category = str(three_way.get("category") or "automation_failure")
    if failure_category == "none":
        failure_category = "automation_failure"

    text_blob = " ".join(
        str(part)
        for part in (
            diag_dict.get("exception_type"),
            diag_dict.get("exception_message"),
            diag_dict.get("appium_error"),
            diag_dict.get("reconciliation_reason"),
            error,
            outcome,
        )
        if part
    )
    dur = elapsed_ms
    diag_dur = diag_dict.get("duration_ms")
    if (dur is None or dur == 0) and isinstance(diag_dur, (int, float)) and not isinstance(diag_dur, bool) and diag_dur > 0:
        dur = int(diag_dur)

    has_selector_pattern = bool(
        _MISSING_ELEMENT_RE.search(text_blob)
        or diag_dict.get("selector")
        or diag_dict.get("locator")
    )
    is_clear_selector_exc = bool(_CLEAR_SELECTOR_EXCEPTION_RE.search(text_blob))
    fast_missing_element = bool(
        has_selector_pattern
        and (is_clear_selector_exc or dur is None or dur < 60_000)
    )
    selector_hint = _extract_selector_hint(diag_dict, error, outcome)

    out_st = str(outcome_status or diag_dict.get("outcome_status") or "").strip().lower()
    stage = str(diag_dict.get("execution_stage") or "").strip().lower()
    term_reason = str(diag_dict.get("termination_reason") or "").strip().lower()
    st_low = str(state or "").strip().lower()

    uncertain_physical_effect = bool(
        diag_dict.get("uncertain_physical_effect") is True
        or out_st in _UNCERTAIN_OUTCOME_STATUSES
        or diag_dict.get("transport_failure") is True
        or stage in _UNCERTAIN_STAGES
        or term_reason in _UNCERTAIN_TERMINATION_REASONS
        or st_low == "inconclusive"
        or failure_category == "forensic_interpretation"
    )

    display_app = str(app_name or node.get("app_id") or "the application").strip()
    display_action = str(action_label or node.get("label") or node.get("action_id") or node.get("id") or "This step").strip()

    if uncertain_physical_effect:
        headline = f"The outcome of {display_action} in {display_app} could not be confirmed."
        plain_explanation = (
            "The action was already dispatched or lost contact before a clear result returned, "
            "so it may have taken effect on the device. Automatic retry and assisted re-execution "
            "are disabled to prevent duplicate side effects. Inspect the device screen or evidence, "
            "then record a manual substitution, skip this step with its dependents, or stop the run."
        )
    elif fast_missing_element:
        headline_hint = (
            _short_selector_label(text_blob)
            if ("/" in text_blob or "[" in text_blob)
            else ""
        ) or _short_selector_label(selector_hint)
        if headline_hint:
            headline = f"{display_app} could not find the expected {headline_hint} result on screen."
        else:
            headline = f"{display_app} could not find an expected screen element during {display_action}."
        dur_note = (
            f" in {dur / 1000.0:.1f} seconds"
            if isinstance(dur, (int, float)) and dur >= 100
            else " quickly"
        )
        plain_explanation = (
            f"Automation stopped{dur_note} because the expected interface element was not present "
            "on screen, rather than stalling on a 60-second wait. No unintended action was performed. "
            "You can retry the step, adjust its input parameters or prepare the screen for an assisted "
            "re-execution, perform the action manually, skip this step and its dependent steps, or stop the run."
        )
    elif failure_category == "application_behaviour":
        headline = f"{display_app} showed an unexpected screen or blocked {display_action}."
        plain_explanation = (
            "The target application displayed a prompt, permission request, or unexpected screen "
            "that prevented automation from finishing. Check the phone screen, then retry, run an "
            "assisted re-execution, record a manual substitution, skip dependent steps, or stop the run."
        )
    elif isinstance(dur, (int, float)) and dur >= 60_000:
        headline = f"{display_action} timed out after {dur / 1000.0:.1f} seconds in {display_app}."
        plain_explanation = (
            "The step waited for a long time without reaching the expected state. Inspect the phone "
            "screen to confirm whether the app is still loading or stuck, then choose how to proceed."
        )
    else:
        headline = f"{display_action} did not complete in {display_app}."
        plain_explanation = (
            "The automated step returned an error before reaching its expected state. Review the "
            "captured screenshot and technical details, then choose whether to retry, run with "
            "adjusted inputs, substitute manually, skip dependent steps, or stop the run."
        )

    allowed_decisions: list[str] = []
    retry_blocked_reason = ""
    if uncertain_physical_effect:
        retry_blocked_reason = (
            "Retry and assisted re-execution are disabled because the previous attempt may have "
            "already caused a physical or on-device effect."
        )
    else:
        if retry_count < max_retries:
            allowed_decisions.append("retry_step")
        else:
            retry_blocked_reason = (
                f"Maximum retry limit ({max_retries}) has been reached for this step."
            )
        allowed_decisions.append("assisted_execute")
    allowed_decisions.extend(["manual_substitute", "skip_with_dependents", "stop_run"])

    technical_details = {
        "exception_type": str(diag_dict.get("exception_type") or ""),
        "exception_message": str(diag_dict.get("exception_message") or error or "")[:1200],
        "appium_error": str(diag_dict.get("appium_error") or "")[:1200],
        "execution_stage": stage,
        "outcome_status": out_st,
        "termination_reason": term_reason,
        "exit_code": diag_dict.get("exit_code"),
        "duration_ms": dur,
        "failure_classification": three_way,
        "selector_diagnostics": diagnostics_bundle.build_selector_diagnostics(step_payload),
        "error": str(error or "")[:1200],
        "outcome": str(outcome or "")[:1200],
        "raw_outcome": str(outcome or "")[:1200],
    }

    return {
        "failure_category": failure_category,
        "fast_missing_element": fast_missing_element,
        "selector_hint": selector_hint,
        "uncertain_physical_effect": uncertain_physical_effect,
        "headline": headline,
        "plain_explanation": plain_explanation,
        "allowed_decisions": allowed_decisions,
        "retry_blocked_reason": retry_blocked_reason,
        "technical_details": technical_details,
    }


def compute_dependency_blast_radius(
    scn: dict[str, Any],
    failed_node_id: str,
    completed_ids: set[str] | list[str] | tuple[str, ...] | None = None,
    already_terminal_ids: set[str] | list[str] | tuple[str, ...] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Compute authoritative downstream dependent nodes and unaffected pending nodes.

    Traverses outgoing edges recursively from failed_node_id along required flow edges
    ('always', 'on_success', 'if_contains:*'), excluding 'on_failure' fallback edges.
    Deterministic order, cycle-safe, excluding completed and already-terminal nodes.
    """
    nodes_list = list(scn.get("nodes") or [])
    edges_list = list(scn.get("edges") or [])
    node_map = {str(n["id"]): n for n in nodes_list if isinstance(n, dict) and n.get("id")}
    failed_id = str(failed_node_id or "").strip()
    done_set = {str(x) for x in (completed_ids or ())}
    term_set = {str(x) for x in (already_terminal_ids or ())}
    excluded = done_set | term_set | {failed_id}

    try:
        waves, _ = _topological_waves(nodes_list, edges_list)
        ordered_ids = [nid for wave in waves for nid in wave if nid in node_map]
    except Exception:
        ordered_ids = list(node_map.keys())
    for nid in node_map:
        if nid not in ordered_ids:
            ordered_ids.append(nid)
    order_rank = {nid: idx for idx, nid in enumerate(ordered_ids)}

    outgoing: dict[str, list[dict[str, Any]]] = {nid: [] for nid in node_map}
    for edge in edges_list:
        if not isinstance(edge, dict):
            continue
        src = str(edge.get("from") or "")
        dst = str(edge.get("to") or "")
        cond = str(edge.get("condition") or "always").strip()
        if src not in node_map or dst not in node_map:
            continue
        if cond == "on_failure":
            continue
        if cond == "always" or cond == "on_success" or cond.startswith("if_contains:"):
            outgoing[src].append({"to": dst, "condition": cond})

    # Cycle-safe deterministic traversal from failed_id.
    visited: set[str] = {failed_id}
    dep_cond_by_id: dict[str, str] = {}
    queue: list[str] = [failed_id]
    while queue:
        cur = queue.pop(0)
        next_edges = sorted(outgoing.get(cur, []), key=lambda e: (order_rank.get(e["to"], 10**9), e["to"]))
        for edge in next_edges:
            dst = edge["to"]
            if dst in visited:
                continue
            visited.add(dst)
            if dst not in excluded:
                dep_cond_by_id[dst] = edge["condition"]
            queue.append(dst)

    dependent_ids_sorted = sorted(dep_cond_by_id.keys(), key=lambda nid: (order_rank.get(nid, 10**9), nid))
    dependent_set = set(dependent_ids_sorted)

    def _node_entry(nid: str, edge_condition: str | None = None) -> dict[str, Any]:
        n = node_map[nid]
        entry: dict[str, Any] = {
            "node_id": nid,
            "label": str(n.get("label") or n.get("action_id") or nid),
            "app_id": str(n.get("app_id") or ""),
            "action_id": str(n.get("action_id") or ""),
            "device_id": str(n.get("device_id") or ""),
        }
        if edge_condition is not None:
            entry["edge_condition"] = edge_condition
        return entry

    dependent_nodes = [_node_entry(nid, dep_cond_by_id[nid]) for nid in dependent_ids_sorted]
    unaffected_pending_nodes = [
        _node_entry(nid)
        for nid in ordered_ids
        if nid not in excluded and nid not in dependent_set
    ]
    return {
        "dependent_nodes": dependent_nodes,
        "unaffected_pending_nodes": unaffected_pending_nodes,
    }


def _find_action_def(node: dict[str, Any], defs: dict[str, dict[str, Any]] | None = None) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    catalog_defs = defs if isinstance(defs, dict) else action_catalog.definitions(wb.RESEARCH)
    app_id = str(node.get("app_id") or "").strip()
    action_id = str(node.get("action_id") or "").strip()
    app_def = catalog_defs.get(app_id)
    if not isinstance(app_def, dict):
        return None, None
    act_def = next(
        (a for a in (app_def.get("actions") or []) if isinstance(a, dict) and a.get("id") == action_id),
        None,
    )
    return app_def, act_def


def build_parameter_specs(
    node: dict[str, Any],
    *,
    defs: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Derive editable parameter specifications strictly from action_catalog.definitions."""
    _, act_def = _find_action_def(node, defs=defs)
    if not isinstance(act_def, dict):
        return []
    current_inputs = node.get("inputs") if isinstance(node.get("inputs"), dict) else {}
    specs: list[dict[str, Any]] = []
    for field in act_def.get("fields") or []:
        if not isinstance(field, dict) or not field.get("name"):
            continue
        fname = str(field["name"])
        sensitive = _is_sensitive_param(fname, field)
        pres = field.get("presentation") if isinstance(field.get("presentation"), dict) else {}
        label = str(pres.get("display_name") or field.get("label") or fname)
        ftype = str(field.get("kind") or field.get("type") or "string")
        raw_cur = current_inputs.get(fname, "")
        cur_val = "" if sensitive else ("" if raw_cur is None else str(raw_cur))
        spec: dict[str, Any] = {
            "name": fname,
            "label": label,
            "type": ftype,
            "required": bool(field.get("required")),
            "current_value": cur_val,
            "sensitive": sensitive,
        }
        raw_choices = field.get("choices")
        if isinstance(raw_choices, list) and raw_choices:
            norm_choices: list[dict[str, str]] = []
            for ch in raw_choices:
                if isinstance(ch, dict):
                    norm_choices.append({
                        "value": str(ch.get("value", "")),
                        "label": str(ch.get("label") or ch.get("value") or ""),
                    })
                else:
                    norm_choices.append({"value": str(ch), "label": str(ch)})
            spec["choices"] = norm_choices
        for bound_key in ("minimum", "maximum", "exclusive_minimum", "placeholder"):
            if field.get(bound_key) is not None:
                spec[bound_key] = field[bound_key]
        specs.append(spec)
    return specs


def validate_input_overrides(
    node: dict[str, Any],
    input_overrides: Any,
    *,
    defs: dict[str, dict[str, Any]] | None = None,
) -> dict[str, str]:
    """Strictly validate assisted_execute input_overrides against the action_catalog field schema."""
    if input_overrides is None:
        return {}
    if not isinstance(input_overrides, dict):
        raise ValueError("input_overrides must be a JSON object mapping parameter names to values.")
    if not input_overrides:
        return {}

    _, act_def = _find_action_def(node, defs=defs)
    if not isinstance(act_def, dict):
        raise ValueError("Cannot apply input overrides because the action schema was not found.")
    fields_by_name = {
        str(f["name"]): f
        for f in (act_def.get("fields") or [])
        if isinstance(f, dict) and f.get("name")
    }
    unknown = sorted(k for k in input_overrides if str(k) not in fields_by_name)
    if unknown:
        raise ValueError(f"Unknown parameter override key(s): {', '.join(unknown)}.")

    validated: dict[str, str] = {}
    for raw_key, raw_val in input_overrides.items():
        key = str(raw_key)
        field = fields_by_name[key]
        kind = str(field.get("kind") or field.get("type") or "string")
        label = str(field.get("label") or key)

        if raw_val is None:
            if field.get("required"):
                raise ValueError(f"Parameter '{label}' is required and cannot be null.")
            validated[key] = ""
            continue

        # Convert accepted Python primitives into string form while rejecting mismatched types.
        if kind == "boolean":
            if isinstance(raw_val, bool):
                str_val = "true" if raw_val else "false"
            elif isinstance(raw_val, str) and raw_val.strip().lower() in {"true", "false"}:
                str_val = raw_val.strip().lower()
            else:
                raise ValueError(f"Parameter '{label}' must be a boolean.")
        elif kind == "integer":
            if isinstance(raw_val, bool):
                raise ValueError(f"Parameter '{label}' must be a whole number, not a boolean.")
            if isinstance(raw_val, int):
                str_val = str(raw_val)
            elif isinstance(raw_val, str) and re.fullmatch(r"\s*-?[0-9]+\s*", raw_val):
                str_val = raw_val.strip()
            else:
                raise ValueError(f"Parameter '{label}' must be a valid integer.")
        elif kind == "number":
            if isinstance(raw_val, bool):
                raise ValueError(f"Parameter '{label}' must be a number, not a boolean.")
            if isinstance(raw_val, (int, float)):
                if not math.isfinite(float(raw_val)):
                    raise ValueError(f"Parameter '{label}' must be a finite number.")
                str_val = str(raw_val)
            elif isinstance(raw_val, str):
                try:
                    num = float(raw_val.strip())
                except ValueError as err:
                    raise ValueError(f"Parameter '{label}' must be a valid number.") from err
                if not math.isfinite(num):
                    raise ValueError(f"Parameter '{label}' must be a finite number.")
                str_val = raw_val.strip()
            else:
                raise ValueError(f"Parameter '{label}' must be a valid number.")
        elif kind == "json":
            if isinstance(raw_val, (dict, list, int, float, bool)):
                str_val = json.dumps(raw_val, ensure_ascii=False)
            elif isinstance(raw_val, str):
                str_val = raw_val
            else:
                raise ValueError(f"Parameter '{label}' must be valid JSON.")
        else:
            if not isinstance(raw_val, str):
                raise ValueError(f"Parameter '{label}' must be a string.")
            str_val = raw_val

        if len(str_val) > 6000:
            raise ValueError(f"Parameter '{label}' must be at most 6,000 characters.")

        if not str_val.strip():
            if field.get("required"):
                raise ValueError(f"Parameter '{label}' is required and cannot be empty.")
            validated[key] = ""
            continue

        raw_choices = field.get("choices")
        if isinstance(raw_choices, list) and raw_choices:
            allowed_vals = {
                str(ch["value"]) if isinstance(ch, dict) else str(ch)
                for ch in raw_choices
            }
            if str_val.strip() not in allowed_vals:
                raise ValueError(
                    f"Parameter '{label}' must be one of: {', '.join(sorted(allowed_vals))}."
                )

        # Delegate to action_catalog._value for full bounds, URL, waypoint, and JSON checks.
        coerced = action_catalog._value(field, str_val, allow_vars=False)
        if kind == "url" and isinstance(coerced, str):
            validated[key] = coerced
        else:
            validated[key] = str_val
    return validated


def _resolve_app_name(app_id: str, defs: dict[str, dict[str, Any]] | None = None) -> str:
    clean_id = str(app_id or "").strip()
    if not clean_id:
        return ""
    catalog_defs = defs
    if not isinstance(catalog_defs, dict):
        try:
            catalog_defs = action_catalog.definitions(wb.RESEARCH)
        except Exception:
            catalog_defs = None
    if isinstance(catalog_defs, dict):
        app_def = catalog_defs.get(clean_id)
        if isinstance(app_def, dict) and str(app_def.get("name") or "").strip():
            return str(app_def["name"]).strip()
    return clean_id


def _row_to_dict(row: sqlite3.Row | tuple, *, include_live_token: bool = False) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        rec = {c: row[c] for c in _INTERVENTION_COLS}
    else:
        rec = {c: row[i] for i, c in enumerate(_INTERVENTION_COLS)}
    srun_id = str(rec["scenario_run_id"])
    int_id = str(rec["intervention_id"])
    status = str(rec["status"])
    tech = _safe_json_loads(rec["technical_details_json"], {})
    if not isinstance(tech, dict):
        tech = {}
    raw_prog = _safe_json_loads(rec["progress_json"], {})
    if not isinstance(raw_prog, dict):
        raw_prog = {}
    prog = dict(raw_prog)
    if "completed" in prog and "completed_count" not in prog:
        prog["completed_count"] = prog["completed"]
    if "pending" in prog and "remaining_count" not in prog:
        prog["remaining_count"] = prog["pending"]
    if "failed" in prog and "failed_count" not in prog:
        prog["failed_count"] = prog["failed"]
    out: dict[str, Any] = {
        "intervention_id": int_id,
        "scenario_run_id": srun_id,
        "node_id": str(rec["node_id"]),
        "node_label": str(tech.get("node_label") or rec["node_id"]),
        "app_id": str(tech.get("app_id") or ""),
        "app_name": str(tech.get("app_name") or tech.get("app_id") or ""),
        "action_id": str(tech.get("action_id") or ""),
        "device_id": str(rec["device_id"]),
        "status": status,
        "attempt_number": int(rec["attempt_number"] or 1),
        "retry_count": int(rec["retry_count"] or 0),
        "max_retries": int(rec["max_retries"] or DEFAULT_MAX_RETRIES),
        "failure_category": str(rec["failure_category"] or "automation_failure"),
        "fast_missing_element": bool(rec["fast_missing_element"]),
        "selector_hint": str(rec["selector_hint"] or ""),
        "uncertain_physical_effect": bool(rec["uncertain_physical_effect"]),
        "headline": str(rec["headline"] or ""),
        "plain_explanation": str(rec["plain_explanation"] or ""),
        "technical_details": tech,
        "screenshot_path": str(rec["screenshot_path"] or ""),
        "progress": prog,
        "blast_radius": _safe_json_loads(rec["blast_radius_json"], {"dependent_nodes": [], "unaffected_pending_nodes": []}),
        "allowed_decisions": _safe_json_loads(rec["allowed_decisions_json"], []),
        "retry_blocked_reason": str(rec["retry_blocked_reason"] or ""),
        "parameter_specs": _safe_json_loads(rec["parameter_specs_json"], []),
        "created_at": str(rec["created_at"] or ""),
        "resolved_at": str(rec["resolved_at"] or ""),
        "decision": str(rec["decision"] or ""),
        "operator": str(rec["operator"] or ""),
        "note": str(rec["note"] or ""),
        "outcome": str(rec["outcome"] or ""),
        "evidence_ref": str(rec["evidence_ref"] or ""),
        "input_overrides": _safe_json_loads(rec["input_overrides_json"], {}),
        "journal_entry_id": str(rec["journal_entry_id"] or ""),
        "skipped_node_ids": _safe_json_loads(rec["skipped_node_ids_json"], []),
        "dependency_skipped_node_ids": _safe_json_loads(rec["dependency_skipped_node_ids_json"], []),
    }
    if include_live_token and status == "pending":
        with _WAITER_LOCK:
            waiter = _WAITERS.get((srun_id, int_id))
            if waiter and waiter.get("decision_token"):
                out["decision_token"] = str(waiter["decision_token"])
    return out


def register_waiter(scenario_run_id: str, intervention_id: str, decision_token: str) -> threading.Event:
    ev = threading.Event()
    with _WAITER_LOCK:
        _WAITERS[(scenario_run_id, intervention_id)] = {
            "event": ev,
            "decision_token": decision_token,
            "decision_payload": None,
            "cancelled": False,
        }
    return ev


def signal_decision(scenario_run_id: str, intervention_id: str, decision_payload: dict[str, Any]) -> bool:
    with _WAITER_LOCK:
        entry = _WAITERS.get((scenario_run_id, intervention_id))
        if not entry:
            return False
        entry["decision_payload"] = copy.deepcopy(decision_payload)
        entry["event"].set()
        return True


def wait_for_decision(
    scenario_run_id: str,
    intervention_id: str,
    cancel_event: threading.Event,
) -> dict[str, Any] | None:
    """Block the paused scheduler worker until an operator decision arrives or cancel_event fires."""
    key = (scenario_run_id, intervention_id)
    with _WAITER_LOCK:
        entry = _WAITERS.get(key)
        if not entry:
            return None
        ev: threading.Event = entry["event"]

    def _on_cancel() -> None:
        with _WAITER_LOCK:
            w = _WAITERS.get(key)
            if w is not None:
                w["cancelled"] = True
                w["event"].set()

    reg_fn = getattr(cancel_event, "register_cancel_hook", None)
    unreg_fn = getattr(cancel_event, "unregister_cancel_hook", None)
    if callable(reg_fn):
        reg_fn(_on_cancel)
    try:
        while not ev.is_set() and not cancel_event.is_set():
            ev.wait(timeout=0.05)
        with _WAITER_LOCK:
            cur = _WAITERS.get(key)
            if cur is None:
                return None
            if cur.get("decision_payload") is not None:
                return copy.deepcopy(cur["decision_payload"])
            return None
    finally:
        if callable(unreg_fn):
            unreg_fn(_on_cancel)
        with _WAITER_LOCK:
            _WAITERS.pop(key, None)


def wake_run_waiters(scenario_run_id: str, *, reason: str = "cancelled") -> int:
    """Wake all in-process intervention waiters for a run and close stale pending rows safely."""
    srun_id = str(scenario_run_id or "").strip()
    if not srun_id:
        return 0
    woken = 0
    with _WAITER_LOCK:
        for key, entry in list(_WAITERS.items()):
            if key[0] == srun_id:
                entry["cancelled"] = True
                entry["event"].set()
                woken += 1
    target_status = "expired" if reason == "expired" else "cancelled"
    try:
        with wb.transaction() as db:
            ensure_schema(db)
            db.execute(
                """UPDATE scenario_run_interventions
                      SET status = ?, resolved_at = ?
                    WHERE scenario_run_id = ? AND status = 'pending'""",
                (target_status, _utc_now(), srun_id),
            )
    except Exception as err:
        _LOG.warning("Failed to close pending interventions for run %s: %s", srun_id, err)
    return woken


def expire_orphaned_interventions(db: sqlite3.Connection, scenario_run_id: str | None = None) -> int:
    """Atomically and idempotently reconcile orphaned awaiting_intervention runs without auto-replay."""
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    ensure_schema(db)
    with _WAITER_LOCK:
        live_keys = set(_WAITERS.keys())
    live_runs = {sid for sid, _ in live_keys}

    if scenario_run_id:
        rows = db.execute(
            "SELECT scenario_run_id, intervention_id FROM scenario_run_interventions "
            "WHERE scenario_run_id = ? AND status = 'pending'",
            (scenario_run_id,),
        ).fetchall()
    else:
        rows = db.execute(
            "SELECT scenario_run_id, intervention_id FROM scenario_run_interventions WHERE status = 'pending'"
        ).fetchall()

    expired_runs: set[str] = set()
    expired_count = 0
    ts = _utc_now()
    for r in rows:
        sid = str(r["scenario_run_id"])
        iid = str(r["intervention_id"])
        if (sid, iid) in live_keys:
            continue
        changed = db.execute(
            """UPDATE scenario_run_interventions
                  SET status = 'expired', resolved_at = ?
                WHERE intervention_id = ? AND status = 'pending'""",
            (ts, iid),
        ).rowcount
        if changed:
            expired_count += changed
            expired_runs.add(sid)

    # Also catch runs stranded in awaiting_intervention after a crash between decision commit and worker ack.
    if _table_exists(db, "scenario_runs"):
        if scenario_run_id:
            awaiting_rows = db.execute(
                "SELECT id FROM scenario_runs WHERE id = ? AND state = 'awaiting_intervention'",
                (scenario_run_id,),
            ).fetchall()
        else:
            awaiting_rows = db.execute(
                "SELECT id FROM scenario_runs WHERE state = 'awaiting_intervention'"
            ).fetchall()
        for r in awaiting_rows:
            sid = str(r["id"])
            if sid not in live_runs:
                expired_runs.add(sid)

    has_node_runs = _table_exists(db, "scenario_node_runs")
    has_receipts = _table_exists(db, "canvas_execution_receipts")
    summary_text = "Pending intervention expired after listener restart. Inspect device evidence before restarting."
    for sid in sorted(expired_runs):
        run_row = db.execute(
            "SELECT state, fitness_json FROM scenario_runs WHERE id = ?",
            (sid,),
        ).fetchone()
        if run_row is not None and str(run_row["state"] or "") == "awaiting_intervention":
            fit = _safe_json_loads(run_row["fitness_json"], {})
            if not isinstance(fit, dict):
                fit = {}
            fit["recovery_state"] = "interrupted"
            fit["verification_status"] = "needs_review"
            fit["interrupted_during_intervention"] = True
            db.execute(
                """UPDATE scenario_runs
                      SET state = 'completed_with_review',
                          ended_at = CASE WHEN ended_at = '' THEN ? ELSE ended_at END,
                          summary = ?,
                          fitness_json = ?
                    WHERE id = ? AND state = 'awaiting_intervention'""",
                (ts, summary_text, json.dumps(fit), sid),
            )
            if has_node_runs:
                db.execute(
                    """UPDATE scenario_node_runs
                          SET state = 'inconclusive',
                              ended_at = CASE WHEN ended_at = '' THEN ? ELSE ended_at END,
                              outcome = CASE WHEN outcome = '' THEN 'Interrupted before step outcome was confirmed.' ELSE outcome END
                        WHERE scenario_run_id = ? AND state IN ('awaiting_intervention', 'running')""",
                    (ts, sid),
                )
                db.execute(
                    """UPDATE scenario_node_runs
                          SET state = 'skipped',
                              ended_at = CASE WHEN ended_at = '' THEN ? ELSE ended_at END,
                              skip_reason = 'run_interrupted',
                              outcome = CASE WHEN outcome = '' THEN 'Skipped because run was interrupted.' ELSE outcome END
                        WHERE scenario_run_id = ? AND state = 'pending'""",
                    (ts, sid),
                )
        if has_receipts:
            from .recovery import recover_lost
            recover_lost(db, sid, recovered_at=ts)
    return expired_count


def _record_journal_intervention_event(
    journal_store_mod: Any,
    *,
    prior_hard_blocked_reason: str = "",
    **kwargs: Any,
) -> dict[str, Any]:
    """Append an intervention Journal entry preserving prior_hard_blocked_reason immutably."""
    clean_prior = str(prior_hard_blocked_reason or "").strip()[:120]
    if not clean_prior:
        return journal_store_mod.record_intervention_event(**kwargs)
    sig = inspect.signature(journal_store_mod.record_intervention_event)
    if "prior_hard_blocked_reason" in sig.parameters:
        return journal_store_mod.record_intervention_event(
            prior_hard_blocked_reason=clean_prior,
            **kwargs,
        )

    kind = str(kwargs.get("intervention_kind") or "").strip().lower()
    if kind not in journal_store_mod.VALID_INTERVENTION_KINDS:
        raise ValueError(
            f"Unsupported intervention_kind {kwargs.get('intervention_kind')!r}. "
            f"Choose one of: {', '.join(sorted(journal_store_mod.VALID_INTERVENTION_KINDS))}."
        )
    srun_id = str(kwargs.get("scenario_run_id") or "").strip()
    nid = str(kwargs.get("node_id") or "").strip()
    int_id = str(kwargs.get("intervention_id") or "").strip()
    if not srun_id or not nid or not int_id:
        raise ValueError("scenario_run_id, node_id, and intervention_id are required.")

    outcome = str(kwargs.get("outcome") or "").strip().lower()
    if kind == "manual_substitution":
        entry_kind = "manual_activity"
        origin_class = "manual_observation"
        truth_domain = "observed"
        exec_method = "manual_user"
        run_outcome = "manual" if outcome != "unresolved" else "skipped"
    elif kind == "assisted_recovery":
        entry_kind = "lifecycle_event"
        origin_class = "system_audit"
        truth_domain = "execution_reported"
        exec_method = "assisted_hybrid"
        run_outcome = "pending"
    elif kind == "retry_attempt":
        entry_kind = "lifecycle_event"
        origin_class = "system_audit"
        truth_domain = "execution_reported"
        exec_method = "puma_behavioural"
        run_outcome = "pending"
    elif kind in {"operator_skipped", "dependency_skipped", "best_effort_skipped"}:
        entry_kind = "lifecycle_event"
        origin_class = "system_audit"
        truth_domain = "observed"
        exec_method = "not_executed"
        run_outcome = "skipped"
    else:
        entry_kind = "lifecycle_event"
        origin_class = "system_audit"
        truth_domain = "observed"
        exec_method = "not_executed"
        run_outcome = "cancelled"

    clean_operator = str(kwargs.get("operator") or "operator").strip()[:120]
    clean_note = str(kwargs.get("note") or "").strip()[:2000]
    clean_reason = str(kwargs.get("reason") or kind).strip()[:240]
    clean_skip_reason = str(
        kwargs.get("skip_reason")
        or (kind if kind in {"operator_skipped", "dependency_skipped", "best_effort_skipped"} else "")
    ).strip()[:80]
    clean_skipped_by = str(kwargs.get("skipped_by_node_id") or "").strip()[:120]
    clean_recovery_of = str(kwargs.get("recovery_of_node_id") or nid).strip()[:120]
    clean_related = str(kwargs.get("related_entry_id") or "").strip()[:120]
    clean_policy = str(kwargs.get("execution_policy") or "").strip()[:64]
    clean_evidence_ref = str(kwargs.get("evidence_ref") or "").strip()[:500]
    raw_overrides = kwargs.get("input_overrides")
    clean_overrides = (
        journal_store_mod._scrub_ios_signing_params(dict(raw_overrides))
        if isinstance(raw_overrides, dict) and raw_overrides
        else {}
    )
    indep_verified = bool(kwargs.get("independently_verified", False))
    op_reported_arg = kwargs.get("operator_reported")
    eff_operator_reported = (kind != "best_effort_skipped") if op_reported_arg is None else bool(op_reported_arg)

    intervention_meta: dict[str, Any] = {
        "intervention_id": int_id,
        "intervention_kind": kind,
        "recovery_of_node_id": clean_recovery_of,
        "related_entry_id": clean_related,
        "operator": clean_operator,
        "note": clean_note,
        "reason": clean_reason,
        "skip_reason": clean_skip_reason,
        "skipped_by_node_id": clean_skipped_by,
        "independently_verified": indep_verified,
        "operator_reported": eff_operator_reported,
        "prior_hard_blocked_reason": clean_prior,
    }
    if clean_policy:
        intervention_meta["execution_policy"] = clean_policy
    if outcome:
        intervention_meta["outcome"] = outcome
    if clean_evidence_ref:
        intervention_meta["evidence_ref"] = clean_evidence_ref
    if clean_overrides:
        intervention_meta["input_overrides"] = clean_overrides

    evidence_refs: list[dict[str, Any]] = []
    if clean_evidence_ref:
        evidence_refs.append({
            "kind": "operator_evidence_ref",
            "label": clean_evidence_ref[:160],
            "reference": clean_evidence_ref,
            "source": "manual_observation" if kind == "manual_substitution" else "system_audit",
            "operator_reported": eff_operator_reported,
            "independently_verified": indep_verified,
        })

    ts = journal_store_mod._now()
    eff_source_key = str(kwargs.get("source_key") or f"int:{srun_id}:{int_id}:{kind}:{nid}").strip()
    action_id = str(kwargs.get("action_id") or "")
    action_label = str(kwargs.get("action_label") or "")
    intended_text = str(action_label or action_id or nid).strip()
    if kind == "manual_substitution":
        intended_text = f"Manual substitution for {intended_text} ({outcome or 'observed'})"
    elif kind == "assisted_recovery":
        intended_text = f"Assisted recovery requested for {intended_text}"
    elif kind == "operator_skipped":
        intended_text = f"Operator skipped {intended_text}"
    elif kind == "dependency_skipped":
        intended_text = f"Dependency-skipped {intended_text} (after {clean_skipped_by or clean_recovery_of})"
    elif kind == "best_effort_skipped":
        intended_text = f"Best-effort skipped {intended_text}"
    elif kind == "retry_attempt":
        intended_text = f"Operator retry requested for {intended_text}"
    elif kind == "stop_run":
        intended_text = f"Operator stopped run at {intended_text}"

    def _do_insert(conn: sqlite3.Connection) -> dict[str, Any]:
        s_id = str(kwargs.get("scenario_id") or "")
        s_name = str(kwargs.get("scenario_name") or "")
        s_rev = int(kwargs.get("scenario_revision") or 0)
        if not s_name and srun_id:
            meta = journal_store_mod._lookup_scenario_meta(conn, srun_id)
            s_id = s_id or meta.get("scenario_id", "")
            s_name = s_name or meta.get("scenario_name", "")
            s_rev = s_rev or int(meta.get("scenario_revision") or 0)
        device_id = str(kwargs.get("device_id") or "")
        d_lbl = str(kwargs.get("device_label") or "") or (
            journal_store_mod._lookup_device_label(conn, device_id) if device_id else ""
        )
        d_ep = str(kwargs.get("device_epoch_id") or "") or (
            journal_store_mod._lookup_active_epoch(conn, device_id) if device_id else ""
        )
        sess_id = str(kwargs.get("session_id") or "")
        sess_name = str(kwargs.get("session_name") or "")
        if not sess_id:
            sess_id, sess_name = journal_store_mod._active_session_info(conn)
        elif not sess_name:
            sess_name = journal_store_mod._lookup_session_name(conn, sess_id)
        app_id = str(kwargs.get("app_id") or "")
        app_name = str(kwargs.get("app_name") or "")
        entry = journal_store_mod._insert_entry_row(conn, {
            "entry_kind": entry_kind,
            "device_id": device_id,
            "device_label": d_lbl,
            "device_epoch_id": d_ep,
            "scenario_id": s_id,
            "scenario_name": s_name,
            "scenario_revision": s_rev,
            "scenario_run_id": srun_id,
            "run_id": "",
            "node_id": nid,
            "attempt_index": 0,
            "session_id": sess_id,
            "session_name": sess_name,
            "app_id": journal_store_mod.infer_app_id(app_name, app_id),
            "app_name": app_name or app_id,
            "action_id": action_id or kind,
            "action_label": action_label or intended_text,
            "intended_activity": intended_text,
            "parameters": {
                "intervention_operator": clean_operator,
                "intervention_reason": clean_reason,
                "prior_hard_blocked_reason": clean_prior,
                **({"input_overrides": clean_overrides} if clean_overrides else {}),
            },
            "intervention": intervention_meta,
            "started_at": ts,
            "finished_at": ts,
            "run_outcome": run_outcome,
            "practitioner_outcome": "unreviewed",
            "practitioner_note": clean_note,
            "evidence_refs": evidence_refs,
            "source_key": eff_source_key,
            "origin_class": origin_class,
            "truth_domain": truth_domain,
            "provenance_dimensions": {"execution_method": exec_method},
        })
        if clean_related and entry.get("id") and clean_related != entry["id"]:
            try:
                has_rel = conn.execute(
                    "SELECT 1 FROM journal_entries WHERE id = ?",
                    (clean_related,),
                ).fetchone()
                if has_rel:
                    conn.execute(
                        """INSERT OR IGNORE INTO journal_relationships
                           (id, from_entry_id, to_entry_id, relation_type, note, created_by, created_at)
                           VALUES (?, ?, ?, 'caused_by', ?, ?, ?)""",
                        (
                            f"jrel-{secrets.token_hex(6)}",
                            str(entry["id"]),
                            clean_related,
                            f"{kind} ({int_id})",
                            clean_operator,
                            ts,
                        ),
                    )
            except sqlite3.Error:
                pass
        return entry

    conn_arg = kwargs.get("db")
    if conn_arg is not None:
        return _do_insert(conn_arg)
    with wb.transaction() as conn:
        journal_store_mod.ensure_schema(conn)
        return _do_insert(conn)


def create_intervention(
    *,
    scenario_run_id: str,
    node: dict[str, Any],
    device_id: str = "",
    attempt_number: int = 1,
    retry_count: int = 0,
    max_retries: int = DEFAULT_MAX_RETRIES,
    classification: dict[str, Any],
    screenshot_path: str = "",
    progress: dict[str, Any] | None = None,
    blast_radius: dict[str, Any] | None = None,
    parameter_specs: list[dict[str, Any]] | None = None,
    related_journal_entry_id: str = "",
    app_name: str = "",
    prior_hard_blocked_reason: str = "",
) -> dict[str, Any]:
    """Persist a new pending intervention, mark run and node awaiting_intervention, and register waiter."""
    srun_id = str(scenario_run_id or "").strip()
    node_id = str(node.get("id") or "").strip()
    if not srun_id or not node_id:
        raise ValueError("scenario_run_id and node_id are required to create an intervention.")

    int_id = f"int-{secrets.token_hex(8)}"
    decision_token = secrets.token_urlsafe(32)
    token_hash = _token_sha256(decision_token)
    created_at = _utc_now()

    tech = copy.deepcopy(classification.get("technical_details") or {})
    if related_journal_entry_id:
        tech["original_failed_journal_entry_id"] = str(related_journal_entry_id)
    clean_prior_hb = str(prior_hard_blocked_reason or tech.get("prior_hard_blocked_reason") or "").strip()[:120]
    if clean_prior_hb:
        tech["prior_hard_blocked_reason"] = clean_prior_hb
    app_id_str = str(node.get("app_id") or "")
    tech["app_id"] = app_id_str
    tech["app_name"] = str(app_name or tech.get("app_name") or "").strip() or _resolve_app_name(app_id_str)
    tech["action_id"] = str(node.get("action_id") or "")
    tech["node_label"] = str(node.get("label") or node.get("action_id") or node_id)

    prog_obj = dict(progress or {})
    br_obj = dict(blast_radius or {"dependent_nodes": [], "unaffected_pending_nodes": []})
    allowed = list(classification.get("allowed_decisions") or ["manual_substitute", "skip_with_dependents", "stop_run"])
    specs = list(parameter_specs or [])

    register_waiter(srun_id, int_id, decision_token)
    try:
        with wb.transaction() as db:
            ensure_schema(db)
            db.execute(
                """INSERT INTO scenario_run_interventions (
                    intervention_id, scenario_run_id, node_id, device_id, status,
                    attempt_number, retry_count, max_retries, failure_category,
                    fast_missing_element, selector_hint, uncertain_physical_effect,
                    headline, plain_explanation, technical_details_json,
                    screenshot_path, progress_json, blast_radius_json,
                    allowed_decisions_json, retry_blocked_reason, parameter_specs_json,
                    created_at, decision_token_sha256
                ) VALUES (
                    ?, ?, ?, ?, 'pending',
                    ?, ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?,
                    ?, ?
                )""",
                (
                    int_id,
                    srun_id,
                    node_id,
                    str(device_id or node.get("device_id") or ""),
                    int(attempt_number or 1),
                    int(retry_count or 0),
                    int(max_retries or DEFAULT_MAX_RETRIES),
                    str(classification.get("failure_category") or "automation_failure"),
                    1 if classification.get("fast_missing_element") else 0,
                    str(classification.get("selector_hint") or ""),
                    1 if classification.get("uncertain_physical_effect") else 0,
                    str(classification.get("headline") or ""),
                    str(classification.get("plain_explanation") or ""),
                    json.dumps(tech, ensure_ascii=False, sort_keys=True, default=str),
                    str(screenshot_path or ""),
                    json.dumps(prog_obj, ensure_ascii=False, sort_keys=True, default=str),
                    json.dumps(br_obj, ensure_ascii=False, sort_keys=True, default=str),
                    json.dumps(allowed, ensure_ascii=False),
                    str(classification.get("retry_blocked_reason") or ""),
                    json.dumps(specs, ensure_ascii=False),
                    created_at,
                    token_hash,
                ),
            )
            db.execute(
                "UPDATE scenario_runs SET state = 'awaiting_intervention' WHERE id = ? AND state = 'running'",
                (srun_id,),
            )
            db.execute(
                """UPDATE scenario_node_runs
                      SET state = 'awaiting_intervention', intervention_id = ?
                    WHERE scenario_run_id = ? AND node_id = ?""",
                (int_id, srun_id, node_id),
            )
            saved = db.execute(
                f"SELECT {','.join(_INTERVENTION_COLS)} FROM scenario_run_interventions WHERE intervention_id = ?",
                (int_id,),
            ).fetchone()
    except Exception:
        with _WAITER_LOCK:
            _WAITERS.pop((srun_id, int_id), None)
        raise

    out = _row_to_dict(saved, include_live_token=True)
    out["decision_token"] = decision_token
    return out


def list_interventions(db: sqlite3.Connection, scenario_run_id: str, *, include_live_token: bool = True) -> list[dict[str, Any]]:
    """Return all recorded interventions for a scenario run in chronological order."""
    if not _table_exists(db, "scenario_run_interventions"):
        return []
    rows = db.execute(
        f"SELECT {','.join(_INTERVENTION_COLS)} FROM scenario_run_interventions "
        "WHERE scenario_run_id = ? ORDER BY created_at ASC, rowid ASC",
        (str(scenario_run_id or "").strip(),),
    ).fetchall()
    return [_row_to_dict(r, include_live_token=include_live_token) for r in rows]


def get_run_intervention_state(scenario_run_id: str) -> dict[str, Any]:
    """Return current pending intervention (if any) and full intervention history for a run."""
    srun_id = str(scenario_run_id or "").strip()
    if not srun_id:
        raise ValueError("scenario_run_id is required.")
    with wb.transaction() as db:
        ensure_schema(db)
        try:
            run_row = db.execute("SELECT id, state, fitness_json FROM scenario_runs WHERE id = ?", (srun_id,)).fetchone()
        except sqlite3.OperationalError as err:
            if not _is_missing_schema_error(err):
                raise
            reset_schema_cache()
            ensure_schema(db, force=True)
            run_row = db.execute("SELECT id, state, fitness_json FROM scenario_runs WHERE id = ?", (srun_id,)).fetchone()
        if not run_row:
            raise LookupError(f"Scenario run '{srun_id}' not found.")
        try:
            history = list_interventions(db, srun_id, include_live_token=True)
        except sqlite3.OperationalError as err:
            if not _is_missing_schema_error(err):
                raise
            reset_schema_cache()
            ensure_schema(db, force=True)
            history = list_interventions(db, srun_id, include_live_token=True)
        pending = next((item for item in reversed(history) if item["status"] == "pending"), None)
        run_state = "awaiting_intervention" if pending is not None else str(run_row["state"] or "")
        fit = _safe_json_loads(run_row["fitness_json"], {})
        exec_policy = _policy_from_fitness(fit)
    return {
        "scenario_run_id": srun_id,
        "run_state": run_state,
        "execution_policy": exec_policy,
        "pending": pending,
        "history": history,
    }


def _load_frozen_node_for_run(db: sqlite3.Connection, scenario_id: str, scenario_revision: int, node_id: str) -> dict[str, Any]:
    from .blueprint_compiler import expand_scenario_blueprints
    rev_row = db.execute(
        "SELECT body FROM scenario_revisions WHERE scenario_id = ? AND revision = ?",
        (scenario_id, scenario_revision),
    ).fetchone()
    body_text = rev_row["body"] if rev_row else None
    if not body_text:
        scn_row = db.execute("SELECT body FROM scenarios WHERE id = ?", (scenario_id,)).fetchone()
        body_text = scn_row["body"] if scn_row else None
    if not body_text:
        return {"id": node_id}
    try:
        scn = expand_scenario_blueprints(json.loads(body_text))
    except Exception:
        try:
            scn = json.loads(body_text)
        except Exception:
            return {"id": node_id}
    for n in scn.get("nodes") or []:
        if isinstance(n, dict) and str(n.get("id") or "") == node_id:
            return n
    return {"id": node_id}


def decide_intervention(scenario_run_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Validate and atomically record an operator intervention decision, then wake the paused worker."""
    srun_id = str(scenario_run_id or "").strip()
    if not srun_id:
        raise ValueError("scenario_run_id is required.")
    if not isinstance(payload, dict):
        raise ValueError("Intervention decision payload must be a JSON object.")

    int_id = str(payload.get("intervention_id") or "").strip()
    if not int_id:
        raise ValueError("intervention_id is required.")
    decision = str(payload.get("decision") or "").strip()
    if decision not in VALID_DECISIONS:
        raise ValueError(
            f"Unsupported decision '{decision}'. Choose one of: {', '.join(sorted(VALID_DECISIONS))}."
        )
    raw_token = payload.get("decision_token")
    if not isinstance(raw_token, str) or not raw_token.strip():
        raise ValueError("decision_token is required.")
    token = raw_token.strip()

    operator = str(payload.get("operator") or "").strip()[:120]
    note = str(payload.get("note") or "").strip()[:2000]
    evidence_ref = str(payload.get("evidence_ref") or "").strip()[:500]
    manual_outcome = str(payload.get("outcome") or "").strip().lower()

    try:
        import journal_store
        with wb.transaction() as prep_db:
            journal_store.ensure_schema(prep_db)
    except Exception:
        journal_store = None  # type: ignore[assignment]

    journal_entry_id = ""
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        ensure_schema(db)
        run_row = db.execute(
            "SELECT id, scenario_id, scenario_revision, state, fitness_json FROM scenario_runs WHERE id = ?",
            (srun_id,),
        ).fetchone()
        if not run_row:
            raise LookupError(f"Scenario run '{srun_id}' not found.")
        run_fit = _safe_json_loads(run_row["fitness_json"], {})
        run_exec_policy = _policy_from_fitness(run_fit)

        row = db.execute(
            f"SELECT {','.join(_INTERVENTION_COLS)} FROM scenario_run_interventions WHERE intervention_id = ?",
            (int_id,),
        ).fetchone()
        if not row or str(row["scenario_run_id"]) != srun_id:
            raise LookupError(f"Intervention '{int_id}' was not found for run '{srun_id}'.")

        rec = _row_to_dict(row, include_live_token=False)
        if rec["status"] != "pending":
            raise wb.ConflictError(
                f"Intervention '{int_id}' is already {rec['status']} and cannot be decided again.",
                current=rec,
            )

        stored_hash = str(row["decision_token_sha256"] or "")
        if not stored_hash or not hmac.compare_digest(stored_hash, _token_sha256(token)):
            raise wb.ConflictError("Invalid or stale decision_token for this intervention.", current=rec)

        allowed = list(rec["allowed_decisions"] or [])
        if decision in {"retry_step", "assisted_execute"} and rec["uncertain_physical_effect"]:
            raise wb.ConflictError(
                rec["retry_blocked_reason"]
                or "Replay is disabled because the previous attempt has an uncertain physical effect.",
                current=rec,
            )
        if decision == "retry_step" and rec["retry_count"] >= rec["max_retries"]:
            raise wb.ConflictError(
                f"Maximum retry limit ({rec['max_retries']}) has been reached for this step.",
                current=rec,
            )
        if decision not in allowed:
            raise wb.ConflictError(
                f"Decision '{decision}' is not permitted for this intervention.",
                current=rec,
            )

        node_id = rec["node_id"]
        device_id = rec["device_id"]
        blast_radius = rec["blast_radius"] if isinstance(rec["blast_radius"], dict) else {}
        expected_dep_nodes = list(blast_radius.get("dependent_nodes") or [])
        expected_dep_ids = [str(d["node_id"]) for d in expected_dep_nodes if isinstance(d, dict) and d.get("node_id")]
        tech = rec["technical_details"] if isinstance(rec["technical_details"], dict) else {}
        orig_journal_id = str(tech.get("original_failed_journal_entry_id") or "")
        prior_hard_blocked = str(tech.get("prior_hard_blocked_reason") or "").strip()[:120]

        validated_overrides: dict[str, str] = {}
        skipped_node_ids: list[str] = []
        dep_skipped_node_ids: list[str] = []

        if decision == "retry_step":
            operator = operator or "operator"
        elif decision == "assisted_execute":
            if payload.get("preview_confirmed") is not True:
                raise ValueError("assisted_execute requires preview_confirmed=true.")
            if not operator:
                raise ValueError("assisted_execute requires a non-empty operator name.")
            if not note:
                raise ValueError("assisted_execute requires a non-empty operator note.")
            raw_overrides = payload.get("input_overrides")
            node_obj = _load_frozen_node_for_run(
                db, str(run_row["scenario_id"]), int(run_row["scenario_revision"] or 1), node_id,
            )
            if not node_obj.get("app_id") and tech.get("app_id"):
                node_obj = {
                    **node_obj,
                    "app_id": tech.get("app_id", ""),
                    "action_id": tech.get("action_id", ""),
                }
            validated_overrides = validate_input_overrides(node_obj, raw_overrides)
            screen_ready = payload.get("screen_ready_confirmed") is True
            if not validated_overrides and not screen_ready:
                raise ValueError(
                    "assisted_execute requires at least one validated input override or screen_ready_confirmed=true."
                )
        elif decision == "manual_substitute":
            if not operator:
                raise ValueError("manual_substitute requires a non-empty operator name.")
            if not note:
                raise ValueError("manual_substitute requires a non-empty operator note.")
            if manual_outcome not in VALID_MANUAL_OUTCOMES:
                raise ValueError(
                    f"manual_substitute requires outcome in {', '.join(sorted(VALID_MANUAL_OUTCOMES))}."
                )
            if manual_outcome == "unresolved":
                skipped_node_ids = [node_id]
                dep_skipped_node_ids = list(expected_dep_ids)
        elif decision == "skip_with_dependents":
            operator = operator or "operator"
            raw_confirmed = payload.get("confirmed_blast_radius_node_ids")
            if not isinstance(raw_confirmed, list) or any(not isinstance(x, str) for x in raw_confirmed):
                raise ValueError("skip_with_dependents requires confirmed_blast_radius_node_ids as a list of node IDs.")
            confirmed_list = [x.strip() for x in raw_confirmed if x.strip()]
            if len(confirmed_list) != len(set(confirmed_list)) or set(confirmed_list) != set(expected_dep_ids):
                raise wb.ConflictError(
                    "Confirmed blast radius node IDs do not match the server-computed dependent steps.",
                    current={
                        "expected_dependent_node_ids": expected_dep_ids,
                        "supplied_node_ids": confirmed_list,
                    },
                )
            skipped_node_ids = [node_id]
            dep_skipped_node_ids = list(expected_dep_ids)
        elif decision == "stop_run":
            operator = operator or "operator"

        # Record immutable append-only Journal provenance inside the same atomic transaction.
        # Do not swallow write failures so the intervention decision rolls back atomically.
        if journal_store is not None:
            try:
                catalog_defs = action_catalog.definitions(wb.RESEARCH)
            except Exception:
                catalog_defs = None
            app_id = str(tech.get("app_id") or "")
            app_name_resolved = str(tech.get("app_name") or "").strip() or _resolve_app_name(app_id, catalog_defs)
            action_id = str(tech.get("action_id") or "")
            node_label = str(tech.get("node_label") or node_id)

            if decision == "manual_substitute":
                je = _record_journal_intervention_event(
                    journal_store,
                    prior_hard_blocked_reason=prior_hard_blocked,
                    scenario_run_id=srun_id,
                    node_id=node_id,
                    device_id=device_id,
                    intervention_id=int_id,
                    intervention_kind="manual_substitution",
                    recovery_of_node_id=node_id,
                    related_entry_id=orig_journal_id,
                    operator=operator,
                    note=note,
                    reason=f"Manual substitution ({manual_outcome})",
                    outcome=manual_outcome,
                    evidence_ref=evidence_ref,
                    app_id=app_id,
                    app_name=app_name_resolved,
                    action_id=action_id,
                    action_label=node_label,
                    skip_reason="operator_unresolved" if manual_outcome == "unresolved" else "",
                    independently_verified=False,
                    operator_reported=True,
                    execution_policy=run_exec_policy,
                    source_key=f"int:{srun_id}:{int_id}:manual_sub",
                    db=db,
                )
                journal_entry_id = str(je.get("id") or "")
                if manual_outcome == "unresolved":
                    for dep_node in expected_dep_nodes:
                        dep_nid = str(dep_node.get("node_id") or "")
                        if not dep_nid:
                            continue
                        dep_app_id = str(dep_node.get("app_id") or "")
                        dep_app_name = str(dep_node.get("app_name") or "").strip() or _resolve_app_name(dep_app_id, catalog_defs)
                        _record_journal_intervention_event(
                            journal_store,
                            prior_hard_blocked_reason=prior_hard_blocked,
                            scenario_run_id=srun_id,
                            node_id=dep_nid,
                            device_id=str(dep_node.get("device_id") or ""),
                            intervention_id=int_id,
                            intervention_kind="dependency_skipped",
                            recovery_of_node_id=node_id,
                            related_entry_id=journal_entry_id or orig_journal_id,
                            operator=operator,
                            note=note or f"Skipped because prerequisite step '{node_label}' was unresolved.",
                            reason="dependency_skipped",
                            skip_reason="dependency_skipped",
                            skipped_by_node_id=node_id,
                            app_id=dep_app_id,
                            app_name=dep_app_name,
                            action_id=str(dep_node.get("action_id") or ""),
                            action_label=str(dep_node.get("label") or dep_nid),
                            independently_verified=False,
                            operator_reported=True,
                            execution_policy=run_exec_policy,
                            source_key=f"int:{srun_id}:{int_id}:depskip:{dep_nid}",
                            db=db,
                        )
            elif decision == "skip_with_dependents":
                je = _record_journal_intervention_event(
                    journal_store,
                    prior_hard_blocked_reason=prior_hard_blocked,
                    scenario_run_id=srun_id,
                    node_id=node_id,
                    device_id=device_id,
                    intervention_id=int_id,
                    intervention_kind="operator_skipped",
                    recovery_of_node_id=node_id,
                    related_entry_id=orig_journal_id,
                    operator=operator,
                    note=note or "Operator skipped failed step and its dependent steps.",
                    reason="operator_skipped",
                    skip_reason="operator_skipped",
                    app_id=app_id,
                    app_name=app_name_resolved,
                    action_id=action_id,
                    action_label=node_label,
                    independently_verified=False,
                    operator_reported=True,
                    execution_policy=run_exec_policy,
                    source_key=f"int:{srun_id}:{int_id}:opskip:{node_id}",
                    db=db,
                )
                journal_entry_id = str(je.get("id") or "")
                for dep_node in expected_dep_nodes:
                    dep_nid = str(dep_node.get("node_id") or "")
                    if not dep_nid:
                        continue
                    dep_app_id = str(dep_node.get("app_id") or "")
                    dep_app_name = str(dep_node.get("app_name") or "").strip() or _resolve_app_name(dep_app_id, catalog_defs)
                    _record_journal_intervention_event(
                        journal_store,
                        prior_hard_blocked_reason=prior_hard_blocked,
                        scenario_run_id=srun_id,
                        node_id=dep_nid,
                        device_id=str(dep_node.get("device_id") or ""),
                        intervention_id=int_id,
                        intervention_kind="dependency_skipped",
                        recovery_of_node_id=node_id,
                        related_entry_id=journal_entry_id or orig_journal_id,
                        operator=operator,
                        note=note or f"Skipped because prerequisite step '{node_label}' was skipped by operator.",
                        reason="dependency_skipped",
                        skip_reason="dependency_skipped",
                        skipped_by_node_id=node_id,
                        app_id=dep_app_id,
                        app_name=dep_app_name,
                        action_id=str(dep_node.get("action_id") or ""),
                        action_label=str(dep_node.get("label") or dep_nid),
                        independently_verified=False,
                        operator_reported=True,
                        execution_policy=run_exec_policy,
                        source_key=f"int:{srun_id}:{int_id}:depskip:{dep_nid}",
                        db=db,
                    )
            elif decision == "retry_step":
                je = _record_journal_intervention_event(
                    journal_store,
                    prior_hard_blocked_reason=prior_hard_blocked,
                    scenario_run_id=srun_id,
                    node_id=node_id,
                    device_id=device_id,
                    intervention_id=int_id,
                    intervention_kind="retry_attempt",
                    recovery_of_node_id=node_id,
                    related_entry_id=orig_journal_id,
                    operator=operator,
                    note=note or f"Operator requested retry attempt {rec['retry_count'] + 1} of {rec['max_retries']}.",
                    reason="retry_step",
                    app_id=app_id,
                    app_name=app_name_resolved,
                    action_id=action_id,
                    action_label=node_label,
                    independently_verified=False,
                    operator_reported=True,
                    execution_policy=run_exec_policy,
                    source_key=f"int:{srun_id}:{int_id}:retry",
                    db=db,
                )
                journal_entry_id = str(je.get("id") or "")
            elif decision == "assisted_execute":
                je = _record_journal_intervention_event(
                    journal_store,
                    prior_hard_blocked_reason=prior_hard_blocked,
                    scenario_run_id=srun_id,
                    node_id=node_id,
                    device_id=device_id,
                    intervention_id=int_id,
                    intervention_kind="assisted_recovery",
                    recovery_of_node_id=node_id,
                    related_entry_id=orig_journal_id,
                    operator=operator,
                    note=note,
                    reason="assisted_execute",
                    input_overrides=validated_overrides,
                    app_id=app_id,
                    app_name=app_name_resolved,
                    action_id=action_id,
                    action_label=node_label,
                    independently_verified=False,
                    operator_reported=True,
                    execution_policy=run_exec_policy,
                    source_key=f"int:{srun_id}:{int_id}:assisted",
                    db=db,
                )
                journal_entry_id = str(je.get("id") or "")
            elif decision == "stop_run":
                je = _record_journal_intervention_event(
                    journal_store,
                    prior_hard_blocked_reason=prior_hard_blocked,
                    scenario_run_id=srun_id,
                    node_id=node_id,
                    device_id=device_id,
                    intervention_id=int_id,
                    intervention_kind="stop_run",
                    recovery_of_node_id=node_id,
                    related_entry_id=orig_journal_id,
                    operator=operator,
                    note=note or "Operator stopped the scenario run from the intervention panel.",
                    reason="stop_run",
                    app_id=app_id,
                    app_name=app_name_resolved,
                    action_id=action_id,
                    action_label=node_label,
                    independently_verified=False,
                    operator_reported=True,
                    execution_policy=run_exec_policy,
                    source_key=f"int:{srun_id}:{int_id}:stop",
                    db=db,
                )
                journal_entry_id = str(je.get("id") or "")

        resolved_at = _utc_now()
        new_run_state = "cancelling" if decision == "stop_run" else "running"

        changed = db.execute(
            """UPDATE scenario_run_interventions
                  SET status = 'resolved',
                      resolved_at = ?,
                      decision = ?,
                      operator = ?,
                      note = ?,
                      outcome = ?,
                      evidence_ref = ?,
                      input_overrides_json = ?,
                      journal_entry_id = ?,
                      skipped_node_ids_json = ?,
                      dependency_skipped_node_ids_json = ?
                WHERE intervention_id = ? AND status = 'pending'""",
            (
                resolved_at,
                decision,
                operator,
                note,
                manual_outcome if decision == "manual_substitute" else "",
                evidence_ref,
                json.dumps(validated_overrides, ensure_ascii=False, sort_keys=True),
                journal_entry_id,
                json.dumps(skipped_node_ids, ensure_ascii=False),
                json.dumps(dep_skipped_node_ids, ensure_ascii=False),
                int_id,
            ),
        ).rowcount
        if changed != 1:
            raise wb.ConflictError("Intervention was already resolved by a concurrent request.", current=rec)

        if decision == "stop_run":
            db.execute(
                "UPDATE scenario_runs SET state = 'cancelling' WHERE id = ? AND state IN ('awaiting_intervention', 'running')",
                (srun_id,),
            )
        else:
            db.execute(
                "UPDATE scenario_runs SET state = 'running' WHERE id = ? AND state = 'awaiting_intervention'",
                (srun_id,),
            )

    if journal_store is not None:
        try:
            journal_store.append_environment_lifecycle_event(
                event_type="manual_intervention",
                run_id=srun_id,
                device_id=device_id,
                details={
                    "intervention_id": int_id,
                    "node_id": node_id,
                    "decision": decision,
                    "operator": operator,
                    "note": note,
                    "outcome": manual_outcome,
                    "journal_entry_id": journal_entry_id,
                    "skipped_node_ids": skipped_node_ids,
                    "dependency_skipped_node_ids": dep_skipped_node_ids,
                    **({"prior_hard_blocked_reason": prior_hard_blocked} if prior_hard_blocked else {}),
                },
            )
        except Exception:
            pass

    # Wake the paused scheduler worker (or trigger cancel for stop_run).
    decision_envelope = {
        "intervention_id": int_id,
        "decision": decision,
        "operator": operator,
        "note": note,
        "outcome": manual_outcome,
        "evidence_ref": evidence_ref,
        "input_overrides": validated_overrides,
        "journal_entry_id": journal_entry_id,
        "skipped_node_ids": skipped_node_ids,
        "dependency_skipped_node_ids": dep_skipped_node_ids,
        "resolved_at": resolved_at,
        **({"prior_hard_blocked_reason": prior_hard_blocked} if prior_hard_blocked else {}),
    }
    signal_decision(srun_id, int_id, decision_envelope)

    if decision == "stop_run":
        try:
            import scenario_engine
            with scenario_engine._SCENARIO_LOCK:
                active = scenario_engine._ACTIVE_SCENARIO_RUNS.get(srun_id)
            if active and active.get("cancel"):
                active["cancel"].set()
        except Exception:
            pass

    return {
        "ok": True,
        "intervention_id": int_id,
        "decision": decision,
        "status": "resolved",
        "run_state": new_run_state,
        "journal_entry_id": journal_entry_id,
        "skipped_node_ids": skipped_node_ids,
        "dependency_skipped_node_ids": dep_skipped_node_ids,
    }
