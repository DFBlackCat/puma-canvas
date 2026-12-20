"""Hash-locked expected outcomes manifests, outcome evaluation, and negative-space ledger.

Before a run starts, ``build_expected_outcomes_manifest`` locks the declared
expectations to a deterministic SHA-256 digest over canonical UTF-8 JSON.
After execution, ``verify_manifest_integrity`` detects any post-run edit,
``evaluate_outcome`` compares observed results strictly under each step's
declared ``check_mode`` without silently downgrading failed automated checks,
and ``NegativeSpaceLedger`` keeps expected-absent negative controls separate
from attempted failures and unattempted steps.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import tempfile
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

SCHEMA_VERSION = "puma-expected-outcomes-v1"
NEGATIVE_SPACE_SCHEMA_VERSION = "puma-negative-space-v1"

VALID_CHECK_MODES = frozenset({
    "automated_state",
    "witness_http",
    "evidence_hash",
    "manual_review",
    "negative_control",
})

VALID_NEGATIVE_SPACE_STATUSES = frozenset({
    "attempted_and_failed",
    "not_attempted",
    "negative_control_absent",
    "negative_control_violated",
})

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


class ManifestIntegrityError(ValueError):
    """Raised when an expected-outcomes manifest fails SHA-256 integrity verification."""


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _canonical_json_bytes(payload: Any) -> bytes:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def _validate_hex64(value: Any, *, field_name: str, allow_empty: bool = True) -> str:
    cleaned = str(value or "").strip().lower()
    if not cleaned:
        if allow_empty:
            return ""
        raise ValueError(f"{field_name} must be a 64-character lowercase hexadecimal SHA-256 digest.")
    if not _HEX64_RE.fullmatch(cleaned):
        raise ValueError(f"{field_name} must be a 64-character lowercase hexadecimal SHA-256 digest.")
    return cleaned


def _copy_json_obj(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        return {}
    return json.loads(json.dumps(dict(value), ensure_ascii=False, allow_nan=False, default=str))


@dataclass(frozen=True)
class ExpectedOutcome:
    """Declared expectation for a single scenario step or negative control."""

    step_id: str
    action_id: str = ""
    label: str = ""
    check_mode: str = "automated_state"
    expected_state: str = ""
    expected_value: Any = None
    expected_sha256: str = ""
    expected_http_status: int | None = None
    target_url: str = ""
    device_id: str = ""
    app_id: str = ""
    is_negative_control: bool = False
    description: str = ""
    parameters: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        step_id = str(self.step_id or "").strip()
        if not step_id:
            raise ValueError("ExpectedOutcome.step_id must be a non-empty string.")
        mode = str(self.check_mode or "").strip().lower()
        if mode not in VALID_CHECK_MODES:
            raise ValueError(
                f"Unsupported check_mode {self.check_mode!r}. "
                f"Choose one of: {', '.join(sorted(VALID_CHECK_MODES))}."
            )
        norm_sha = _validate_hex64(self.expected_sha256, field_name="expected_sha256", allow_empty=True)
        if mode == "evidence_hash" and not norm_sha:
            raise ValueError("ExpectedOutcome with check_mode='evidence_hash' requires expected_sha256.")
        status_val: int | None = None
        if self.expected_http_status is not None:
            if isinstance(self.expected_http_status, bool):
                raise ValueError("expected_http_status must be an integer HTTP status code or None.")
            status_val = int(self.expected_http_status)
        object.__setattr__(self, "step_id", step_id)
        object.__setattr__(self, "action_id", str(self.action_id or "").strip())
        object.__setattr__(self, "label", str(self.label or "").strip())
        object.__setattr__(self, "check_mode", mode)
        object.__setattr__(self, "expected_state", str(self.expected_state or "").strip())
        object.__setattr__(self, "expected_sha256", norm_sha)
        object.__setattr__(self, "expected_http_status", status_val)
        object.__setattr__(self, "target_url", str(self.target_url or "").strip())
        object.__setattr__(self, "device_id", str(self.device_id or "").strip())
        object.__setattr__(self, "app_id", str(self.app_id or "").strip())
        object.__setattr__(self, "is_negative_control", bool(self.is_negative_control or mode == "negative_control"))
        object.__setattr__(self, "description", str(self.description or "").strip())
        object.__setattr__(self, "parameters", _copy_json_obj(self.parameters))
        object.__setattr__(self, "metadata", _copy_json_obj(self.metadata))

    def to_dict(self) -> dict[str, Any]:
        return {
            "step_id": self.step_id,
            "action_id": self.action_id,
            "label": self.label,
            "check_mode": self.check_mode,
            "expected_state": self.expected_state,
            "expected_value": self.expected_value,
            "expected_sha256": self.expected_sha256,
            "expected_http_status": self.expected_http_status,
            "target_url": self.target_url,
            "device_id": self.device_id,
            "app_id": self.app_id,
            "is_negative_control": self.is_negative_control,
            "description": self.description,
            "parameters": _copy_json_obj(self.parameters),
            "metadata": _copy_json_obj(self.metadata),
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> ExpectedOutcome:
        if not isinstance(raw, Mapping):
            raise ValueError("Each expected outcome step must be a mapping or ExpectedOutcome.")
        return cls(
            step_id=str(raw.get("step_id") or raw.get("node_id") or raw.get("id") or ""),
            action_id=str(raw.get("action_id") or ""),
            label=str(raw.get("label") or raw.get("name") or ""),
            check_mode=str(raw.get("check_mode") or "automated_state"),
            expected_state=str(raw.get("expected_state") or ""),
            expected_value=raw.get("expected_value"),
            expected_sha256=str(raw.get("expected_sha256") or ""),
            expected_http_status=raw.get("expected_http_status"),
            target_url=str(raw.get("target_url") or ""),
            device_id=str(raw.get("device_id") or ""),
            app_id=str(raw.get("app_id") or ""),
            is_negative_control=bool(raw.get("is_negative_control", False)),
            description=str(raw.get("description") or raw.get("expected") or ""),
            parameters=dict(raw.get("parameters") or {}) if isinstance(raw.get("parameters"), Mapping) else {},
            metadata=dict(raw.get("metadata") or {}) if isinstance(raw.get("metadata"), Mapping) else {},
        )


def _manifest_body_from_mapping(data: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in data.items() if k != "manifest_sha256"}


def compute_manifest_sha256(manifest_or_dict: ExpectedOutcomesManifest | Mapping[str, Any]) -> str:
    """Compute the canonical SHA-256 hash lock over a manifest body (excluding ``manifest_sha256``)."""
    if isinstance(manifest_or_dict, ExpectedOutcomesManifest):
        body = manifest_or_dict.canonical_body_dict()
    elif isinstance(manifest_or_dict, Mapping):
        body = _manifest_body_from_mapping(manifest_or_dict)
    else:
        raise ValueError("manifest_or_dict must be an ExpectedOutcomesManifest or mapping.")
    return hashlib.sha256(_canonical_json_bytes(body)).hexdigest().lower()


@dataclass(frozen=True)
class ExpectedOutcomesManifest:
    """Immutable pre-run manifest binding declared expectations to a SHA-256 hash lock."""

    run_id: str
    scenario_id: str
    created_at: str
    steps: tuple[ExpectedOutcome, ...]
    manifest_sha256: str
    author: str = ""
    schema_version: str = SCHEMA_VERSION
    metadata: dict[str, Any] = field(default_factory=dict)

    def canonical_body_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "run_id": self.run_id,
            "scenario_id": self.scenario_id,
            "created_at": self.created_at,
            "author": self.author,
            "metadata": _copy_json_obj(self.metadata),
            "steps": [step.to_dict() for step in self.steps],
        }

    def to_dict(self) -> dict[str, Any]:
        out = self.canonical_body_dict()
        out["manifest_sha256"] = self.manifest_sha256
        return out

    def canonical_json(self) -> str:
        return _canonical_json_bytes(self.to_dict()).decode("utf-8")

    def verify(self, expected_sha256: str = "", *, raise_on_mismatch: bool = False) -> dict[str, Any]:
        target_sha = expected_sha256 or self.manifest_sha256
        return verify_manifest_integrity(self.to_dict(), target_sha, raise_on_mismatch=raise_on_mismatch)

    @classmethod
    def from_dict(
        cls,
        raw: Mapping[str, Any],
        *,
        expected_sha256: str = "",
        verify: bool = True,
    ) -> ExpectedOutcomesManifest:
        if not isinstance(raw, Mapping):
            raise ValueError("Expected outcomes manifest payload must be a JSON object.")
        embedded_sha = str(raw.get("manifest_sha256") or "").strip().lower()
        target_sha = str(expected_sha256 or embedded_sha).strip().lower()
        if verify:
            verify_manifest_integrity(raw, target_sha, raise_on_mismatch=True)
        raw_steps = raw.get("steps")
        if not isinstance(raw_steps, Sequence) or isinstance(raw_steps, (str, bytes)):
            raise ValueError("Expected outcomes manifest 'steps' must be a list.")
        steps = tuple(
            s if isinstance(s, ExpectedOutcome) else ExpectedOutcome.from_dict(s)
            for s in raw_steps
        )
        run_id = str(raw.get("run_id") or "").strip()
        scenario_id = str(raw.get("scenario_id") or "").strip()
        created_at = str(raw.get("created_at") or "").strip()
        if not run_id:
            raise ValueError("Expected outcomes manifest requires a non-empty run_id.")
        computed = compute_manifest_sha256(_manifest_body_from_mapping(raw))
        return cls(
            run_id=run_id,
            scenario_id=scenario_id,
            created_at=created_at,
            steps=steps,
            manifest_sha256=embedded_sha or computed,
            author=str(raw.get("author") or "").strip(),
            schema_version=str(raw.get("schema_version") or SCHEMA_VERSION).strip() or SCHEMA_VERSION,
            metadata=_copy_json_obj(raw.get("metadata")),
        )


def build_expected_outcomes_manifest(
    run_id: str,
    scenario_id: str,
    steps: Sequence[ExpectedOutcome | Mapping[str, Any]],
    *,
    created_at: str | None = None,
    author: str = "",
    metadata: Mapping[str, Any] | None = None,
) -> ExpectedOutcomesManifest:
    """Build and hash-lock an expected-outcomes manifest before run execution."""
    clean_run_id = str(run_id or "").strip()
    if not clean_run_id:
        raise ValueError("run_id must be a non-empty string.")
    clean_scenario_id = str(scenario_id or "").strip()
    if not isinstance(steps, Sequence) or isinstance(steps, (str, bytes)):
        raise ValueError("steps must be a sequence of ExpectedOutcome objects or dicts.")
    normalised_steps: list[ExpectedOutcome] = []
    seen_ids: set[str] = set()
    for raw in steps:
        step = raw if isinstance(raw, ExpectedOutcome) else ExpectedOutcome.from_dict(raw)
        if step.step_id in seen_ids:
            raise ValueError(f"Duplicate step_id {step.step_id!r} in expected-outcomes manifest.")
        seen_ids.add(step.step_id)
        normalised_steps.append(step)
    ts = str(created_at or _now_utc_iso()).strip()
    clean_author = str(author or "").strip()
    clean_meta = _copy_json_obj(metadata)
    body = {
        "schema_version": SCHEMA_VERSION,
        "run_id": clean_run_id,
        "scenario_id": clean_scenario_id,
        "created_at": ts,
        "author": clean_author,
        "metadata": clean_meta,
        "steps": [step.to_dict() for step in normalised_steps],
    }
    digest = hashlib.sha256(_canonical_json_bytes(body)).hexdigest().lower()
    return ExpectedOutcomesManifest(
        run_id=clean_run_id,
        scenario_id=clean_scenario_id,
        created_at=ts,
        steps=tuple(normalised_steps),
        manifest_sha256=digest,
        author=clean_author,
        schema_version=SCHEMA_VERSION,
        metadata=clean_meta,
    )


def verify_manifest_integrity(
    manifest_dict: ExpectedOutcomesManifest | Mapping[str, Any],
    expected_sha256: str,
    *,
    raise_on_mismatch: bool = False,
) -> dict[str, Any]:
    """Verify that a manifest matches its pre-run SHA-256 hash lock.

    Detects modifications both to any body field and to an embedded
    ``manifest_sha256`` value.
    """
    if isinstance(manifest_dict, ExpectedOutcomesManifest):
        raw_map = manifest_dict.to_dict()
    elif isinstance(manifest_dict, Mapping):
        raw_map = dict(manifest_dict)
    else:
        reason = "Manifest must be a mapping or ExpectedOutcomesManifest."
        if raise_on_mismatch:
            raise ManifestIntegrityError(reason)
        return {
            "ok": False,
            "tampered": True,
            "expected_sha256": str(expected_sha256 or "").strip().lower(),
            "computed_sha256": "",
            "embedded_sha256": "",
            "reason": reason,
        }

    expected = str(expected_sha256 or "").strip().lower()
    embedded = str(raw_map.get("manifest_sha256") or "").strip().lower()
    if not _HEX64_RE.fullmatch(expected):
        reason = "Expected SHA-256 hash lock is missing or not a valid 64-character lowercase hex digest."
        if raise_on_mismatch:
            raise ManifestIntegrityError(reason)
        return {
            "ok": False,
            "tampered": True,
            "expected_sha256": expected,
            "computed_sha256": "",
            "embedded_sha256": embedded,
            "reason": reason,
        }

    computed = compute_manifest_sha256(_manifest_body_from_mapping(raw_map))
    if not hmac.compare_digest(computed, expected):
        reason = (
            "Expected-outcomes manifest integrity check failed: computed SHA-256 "
            f"{computed} does not match expected hash lock {expected}."
        )
        if raise_on_mismatch:
            raise ManifestIntegrityError(reason)
        return {
            "ok": False,
            "tampered": True,
            "expected_sha256": expected,
            "computed_sha256": computed,
            "embedded_sha256": embedded,
            "reason": reason,
        }

    if embedded and not hmac.compare_digest(embedded, expected):
        reason = (
            "Expected-outcomes manifest embedded hash does not match expected hash lock: "
            f"{embedded} != {expected}."
        )
        if raise_on_mismatch:
            raise ManifestIntegrityError(reason)
        return {
            "ok": False,
            "tampered": True,
            "expected_sha256": expected,
            "computed_sha256": computed,
            "embedded_sha256": embedded,
            "reason": reason,
        }

    return {
        "ok": True,
        "tampered": False,
        "expected_sha256": expected,
        "computed_sha256": computed,
        "embedded_sha256": embedded or computed,
        "reason": "Manifest matches its pre-run SHA-256 hash lock.",
    }


def evaluate_outcome(
    expected: ExpectedOutcome | Mapping[str, Any],
    observed: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Evaluate observed execution results strictly under ``expected.check_mode``.

    Automated checks (``automated_state``, ``witness_http``, ``evidence_hash``)
    are never silently downgraded to ``manual_review`` or ``passed`` on failure,
    even if the observed payload requests a manual override.
    """
    exp = expected if isinstance(expected, ExpectedOutcome) else ExpectedOutcome.from_dict(expected)
    obs = dict(observed) if isinstance(observed, Mapping) else {}
    mode = exp.check_mode

    downgrade_requested = bool(
        obs.get("fallback_to_manual")
        or obs.get("manual_override")
        or str(obs.get("check_mode") or "").strip().lower() == "manual_review"
    )
    obs_state = str(obs.get("state") or "").strip().lower()
    obs_error = str(obs.get("error") or "").strip()
    attempted = obs.get("attempted")

    def _result(
        *,
        status: str,
        passed: bool,
        activity_outcome: str,
        automated_verified: bool,
        reason: str,
        downgrade_prevented: bool = False,
    ) -> dict[str, Any]:
        return {
            "step_id": exp.step_id,
            "check_mode": mode,
            "status": status,
            "passed": passed,
            "activity_outcome": activity_outcome,
            "automated_verified": automated_verified,
            "downgrade_prevented": downgrade_prevented,
            "reason": reason,
            "expected": exp.to_dict(),
            "observed": _copy_json_obj(obs),
        }

    if mode == "automated_state":
        if attempted is False or obs_state in {"not_attempted", "skipped"}:
            return _result(
                status="not_attempted",
                passed=False,
                activity_outcome="skipped" if obs_state == "skipped" else "not_attempted",
                automated_verified=False,
                reason="Step was not attempted; automated state check could not run.",
                downgrade_prevented=downgrade_requested,
            )
        if obs_error:
            return _result(
                status="failed",
                passed=False,
                activity_outcome="failed",
                automated_verified=True,
                reason=f"Automated state check failed with error: {obs_error}",
                downgrade_prevented=downgrade_requested,
            )
        if obs.get("passed") is False:
            return _result(
                status="failed",
                passed=False,
                activity_outcome="failed",
                automated_verified=True,
                reason="Automated state check explicitly reported failure.",
                downgrade_prevented=downgrade_requested,
            )
        exp_state = exp.expected_state.strip().lower()
        state_ok = (obs_state == exp_state) if exp_state else bool(obs.get("passed") is True or obs_state in {"passed", "succeeded", "ok"})
        value_ok = True
        if exp.expected_value is not None:
            value_ok = ("value" in obs) and (obs.get("value") == exp.expected_value)
        if state_ok and value_ok:
            return _result(
                status="passed",
                passed=True,
                activity_outcome="succeeded",
                automated_verified=True,
                reason="Observed state matched the declared automated expectation.",
                downgrade_prevented=False,
            )
        mismatch_bits: list[str] = []
        if not state_ok:
            mismatch_bits.append(f"state {obs_state or '<missing>'!r} != {exp_state or 'passed'!r}")
        if not value_ok:
            mismatch_bits.append(f"value {obs.get('value')!r} != {exp.expected_value!r}")
        return _result(
            status="failed",
            passed=False,
            activity_outcome="failed",
            automated_verified=True,
            reason="Automated state check failed (" + "; ".join(mismatch_bits) + ").",
            downgrade_prevented=downgrade_requested,
        )

    if mode == "witness_http":
        if attempted is False or obs_state in {"not_attempted", "skipped"}:
            return _result(
                status="not_attempted",
                passed=False,
                activity_outcome="skipped" if obs_state == "skipped" else "not_attempted",
                automated_verified=False,
                reason="Step was not attempted; HTTP witness check did not run.",
                downgrade_prevented=downgrade_requested,
            )
        if obs_error:
            return _result(
                status="failed",
                passed=False,
                activity_outcome="failed",
                automated_verified=True,
                reason=f"HTTP witness check failed with error: {obs_error}",
                downgrade_prevented=downgrade_requested,
            )
        witness_seen = obs.get("request_seen") is True or obs.get("witness_matched") is True
        obs_status = obs.get("http_status")
        status_ok = True
        if exp.expected_http_status is not None:
            status_ok = (not isinstance(obs_status, bool)) and obs_status == exp.expected_http_status
        url_ok = True
        if exp.target_url:
            obs_url = str(obs.get("url") or obs.get("target_url") or "").strip()
            if obs_url:
                url_ok = obs_url == exp.target_url
            elif obs.get("witness_matched") is not True:
                url_ok = False
        explicit_fail = obs.get("witness_matched") is False or obs.get("passed") is False
        if witness_seen and status_ok and url_ok and not explicit_fail:
            return _result(
                status="passed",
                passed=True,
                activity_outcome="succeeded",
                automated_verified=True,
                reason="Independent HTTP witness matched the expected request.",
                downgrade_prevented=False,
            )
        return _result(
            status="failed",
            passed=False,
            activity_outcome="failed",
            automated_verified=True,
            reason="Independent HTTP witness did not confirm the expected request.",
            downgrade_prevented=downgrade_requested,
        )

    if mode == "evidence_hash":
        if attempted is False or obs_state in {"not_attempted", "skipped"}:
            return _result(
                status="not_attempted",
                passed=False,
                activity_outcome="skipped" if obs_state == "skipped" else "not_attempted",
                automated_verified=False,
                reason="Step was not attempted; evidence hash check did not run.",
                downgrade_prevented=downgrade_requested,
            )
        obs_sha = str(obs.get("sha256") or obs.get("observed_sha256") or "").strip().lower()
        if not _HEX64_RE.fullmatch(obs_sha):
            return _result(
                status="failed",
                passed=False,
                activity_outcome="failed",
                automated_verified=True,
                reason="Evidence hash check failed: observed SHA-256 is missing or invalid.",
                downgrade_prevented=downgrade_requested,
            )
        if hmac.compare_digest(obs_sha, exp.expected_sha256):
            return _result(
                status="passed",
                passed=True,
                activity_outcome="succeeded",
                automated_verified=True,
                reason="Observed evidence SHA-256 matched the declared hash lock.",
                downgrade_prevented=False,
            )
        return _result(
            status="failed",
            passed=False,
            activity_outcome="failed",
            automated_verified=True,
            reason=f"Evidence hash check failed: {obs_sha} != {exp.expected_sha256}.",
            downgrade_prevented=downgrade_requested,
        )

    if mode == "negative_control":
        if obs.get("checked") is False or (attempted is False and "present" not in obs and "visited" not in obs and "observed_count" not in obs):
            return _result(
                status="not_attempted",
                passed=False,
                activity_outcome="not_attempted",
                automated_verified=False,
                reason="Negative control check was not performed.",
            )
        obs_count = obs.get("observed_count")
        present = (
            obs.get("present") is True
            or obs.get("visited") is True
            or (isinstance(obs_count, (int, float)) and not isinstance(obs_count, bool) and obs_count > 0)
        )
        if present:
            return _result(
                status="negative_control_violated",
                passed=False,
                activity_outcome="failed",
                automated_verified=True,
                reason="Negative control was violated: expected-absent item was observed.",
            )
        if obs_error:
            return _result(
                status="failed",
                passed=False,
                activity_outcome="failed",
                automated_verified=True,
                reason=f"Negative control check failed with error: {obs_error}",
            )
        return _result(
            status="negative_control_absent",
            passed=True,
            activity_outcome="succeeded",
            automated_verified=True,
            reason="Negative control confirmed absent as expected.",
        )

    # check_mode == "manual_review"
    verdict = str(obs.get("practitioner_verdict") or obs.get("practitioner_outcome") or obs_state or "unreviewed").strip().lower()
    if verdict == "confirmed":
        return _result(
            status="passed",
            passed=True,
            activity_outcome="succeeded",
            automated_verified=False,
            reason="Practitioner confirmed the manual-review expectation.",
        )
    if verdict in {"discrepancy", "failed"}:
        return _result(
            status="failed",
            passed=False,
            activity_outcome="failed",
            automated_verified=False,
            reason="Practitioner recorded a discrepancy or failure during manual review.",
        )
    if verdict == "partial":
        return _result(
            status="partial",
            passed=False,
            activity_outcome="partial",
            automated_verified=False,
            reason="Practitioner recorded a partial result during manual review.",
        )
    if verdict in {"inconclusive", "unable_to_confirm"}:
        return _result(
            status="inconclusive",
            passed=False,
            activity_outcome="uncertain",
            automated_verified=False,
            reason="Practitioner could not confirm the manual-review expectation.",
        )
    return _result(
        status="manual_review",
        passed=False,
        activity_outcome="uncertain",
        automated_verified=False,
        reason="Awaiting practitioner manual review.",
    )


@dataclass(frozen=True)
class NegativeSpaceRecord:
    """Explicit entry distinguishing negative controls, unattempted steps, and failed attempts."""

    record_id: str
    category: str
    target: str
    status: str
    step_id: str = ""
    device_id: str = ""
    reason: str = ""
    observed_evidence: dict[str, Any] = field(default_factory=dict)
    recorded_at: str = field(default_factory=_now_utc_iso)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        status = str(self.status or "").strip().lower()
        if status not in VALID_NEGATIVE_SPACE_STATUSES:
            raise ValueError(
                f"Unsupported negative-space status {self.status!r}. "
                f"Choose one of: {', '.join(sorted(VALID_NEGATIVE_SPACE_STATUSES))}."
            )
        target = str(self.target or "").strip()
        if not target:
            raise ValueError("NegativeSpaceRecord.target must be a non-empty string.")
        rid = str(self.record_id or f"ns-{uuid.uuid4().hex[:12]}").strip()
        object.__setattr__(self, "record_id", rid)
        object.__setattr__(self, "category", str(self.category or "other").strip() or "other")
        object.__setattr__(self, "target", target)
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "step_id", str(self.step_id or "").strip())
        object.__setattr__(self, "device_id", str(self.device_id or "").strip())
        object.__setattr__(self, "reason", str(self.reason or "").strip())
        object.__setattr__(self, "observed_evidence", _copy_json_obj(self.observed_evidence))
        object.__setattr__(self, "recorded_at", str(self.recorded_at or _now_utc_iso()).strip())
        object.__setattr__(self, "metadata", _copy_json_obj(self.metadata))

    def to_dict(self) -> dict[str, Any]:
        return {
            "record_id": self.record_id,
            "category": self.category,
            "target": self.target,
            "status": self.status,
            "step_id": self.step_id,
            "device_id": self.device_id,
            "reason": self.reason,
            "observed_evidence": _copy_json_obj(self.observed_evidence),
            "recorded_at": self.recorded_at,
            "metadata": _copy_json_obj(self.metadata),
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> NegativeSpaceRecord:
        if not isinstance(raw, Mapping):
            raise ValueError("NegativeSpaceRecord payload must be a mapping.")
        return cls(
            record_id=str(raw.get("record_id") or f"ns-{uuid.uuid4().hex[:12]}"),
            category=str(raw.get("category") or "other"),
            target=str(raw.get("target") or ""),
            status=str(raw.get("status") or ""),
            step_id=str(raw.get("step_id") or ""),
            device_id=str(raw.get("device_id") or ""),
            reason=str(raw.get("reason") or ""),
            observed_evidence=dict(raw.get("observed_evidence") or {}) if isinstance(raw.get("observed_evidence"), Mapping) else {},
            recorded_at=str(raw.get("recorded_at") or _now_utc_iso()),
            metadata=dict(raw.get("metadata") or {}) if isinstance(raw.get("metadata"), Mapping) else {},
        )


class NegativeSpaceLedger:
    """Append-only ledger of expected-absent items, unattempted steps, and failed attempts."""

    def __init__(self, run_id: str, records: Sequence[NegativeSpaceRecord] | None = None) -> None:
        clean_run_id = str(run_id or "").strip()
        if not clean_run_id:
            raise ValueError("NegativeSpaceLedger requires a non-empty run_id.")
        self.run_id = clean_run_id
        self.schema_version = NEGATIVE_SPACE_SCHEMA_VERSION
        self._records: list[NegativeSpaceRecord] = []
        for rec in records or ():
            self.add(rec)

    @property
    def records(self) -> tuple[NegativeSpaceRecord, ...]:
        return tuple(self._records)

    def add(self, record: NegativeSpaceRecord) -> NegativeSpaceRecord:
        if not isinstance(record, NegativeSpaceRecord):
            raise ValueError("record must be a NegativeSpaceRecord instance.")
        self._records.append(record)
        return record

    def record(
        self,
        *,
        category: str,
        target: str,
        status: str,
        step_id: str = "",
        device_id: str = "",
        reason: str = "",
        observed_evidence: Mapping[str, Any] | None = None,
        recorded_at: str | None = None,
        metadata: Mapping[str, Any] | None = None,
        record_id: str = "",
    ) -> NegativeSpaceRecord:
        rec = NegativeSpaceRecord(
            record_id=record_id or f"ns-{uuid.uuid4().hex[:12]}",
            category=category,
            target=target,
            status=status,
            step_id=step_id,
            device_id=device_id,
            reason=reason,
            observed_evidence=dict(observed_evidence or {}),
            recorded_at=recorded_at or _now_utc_iso(),
            metadata=dict(metadata or {}),
        )
        return self.add(rec)

    def record_negative_control(
        self,
        target: str,
        *,
        absent: bool,
        step_id: str = "",
        device_id: str = "",
        category: str = "negative_control",
        reason: str = "",
        observed_evidence: Mapping[str, Any] | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> NegativeSpaceRecord:
        """Record an expected-absent negative control outcome."""
        status = "negative_control_absent" if bool(absent) else "negative_control_violated"
        default_reason = (
            "Expected-absent control confirmed absent."
            if absent
            else "Expected-absent control was observed (violated)."
        )
        return self.record(
            category=category,
            target=target,
            status=status,
            step_id=step_id,
            device_id=device_id,
            reason=reason or default_reason,
            observed_evidence=observed_evidence,
            metadata=metadata,
        )

    def record_not_attempted(
        self,
        target: str,
        *,
        step_id: str = "",
        device_id: str = "",
        category: str = "unattempted_step",
        reason: str = "",
        metadata: Mapping[str, Any] | None = None,
    ) -> NegativeSpaceRecord:
        """Record a step or item intentionally skipped or never attempted."""
        return self.record(
            category=category,
            target=target,
            status="not_attempted",
            step_id=step_id,
            device_id=device_id,
            reason=reason or "Step was not attempted.",
            metadata=metadata,
        )

    def record_attempted_failure(
        self,
        target: str,
        *,
        step_id: str = "",
        device_id: str = "",
        category: str = "failed_attempt",
        reason: str = "",
        observed_evidence: Mapping[str, Any] | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> NegativeSpaceRecord:
        """Record an attempted action that failed (kept distinct from unattempted or negative controls)."""
        return self.record(
            category=category,
            target=target,
            status="attempted_and_failed",
            step_id=step_id,
            device_id=device_id,
            reason=reason or "Attempted action failed.",
            observed_evidence=observed_evidence,
            metadata=metadata,
        )

    def by_status(self, status: str) -> list[NegativeSpaceRecord]:
        norm = str(status or "").strip().lower()
        if norm not in VALID_NEGATIVE_SPACE_STATUSES:
            raise ValueError(f"Unsupported negative-space status {status!r}.")
        return [r for r in self._records if r.status == norm]

    def summary(self) -> dict[str, Any]:
        counts = {s: 0 for s in sorted(VALID_NEGATIVE_SPACE_STATUSES)}
        by_category: dict[str, int] = {}
        for rec in self._records:
            counts[rec.status] = counts.get(rec.status, 0) + 1
            by_category[rec.category] = by_category.get(rec.category, 0) + 1
        return {
            "total": len(self._records),
            **counts,
            "by_category": dict(sorted(by_category.items())),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "run_id": self.run_id,
            "summary": self.summary(),
            "records": [r.to_dict() for r in self._records],
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> NegativeSpaceLedger:
        if not isinstance(raw, Mapping):
            raise ValueError("NegativeSpaceLedger payload must be a mapping.")
        raw_recs = raw.get("records") or []
        if not isinstance(raw_recs, Sequence) or isinstance(raw_recs, (str, bytes)):
            raise ValueError("NegativeSpaceLedger 'records' must be a list.")
        return cls(
            run_id=str(raw.get("run_id") or ""),
            records=[r if isinstance(r, NegativeSpaceRecord) else NegativeSpaceRecord.from_dict(r) for r in raw_recs],
        )


def summarize_expected_outcomes(
    manifest: ExpectedOutcomesManifest | Mapping[str, Any] | None,
    *,
    evaluations: Sequence[Mapping[str, Any]] | None = None,
    negative_space: NegativeSpaceLedger | Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a compact summary suitable for Journal Inspector and manifest.json."""
    out: dict[str, Any] = {}
    if manifest is not None:
        raw_m = manifest.to_dict() if isinstance(manifest, ExpectedOutcomesManifest) else dict(manifest)
        steps = raw_m.get("steps") if isinstance(raw_m.get("steps"), list) else []
        mode_counts: dict[str, int] = {}
        neg_ctrl_count = 0
        for s in steps:
            if not isinstance(s, Mapping):
                continue
            mode = str(s.get("check_mode") or "automated_state").strip().lower()
            mode_counts[mode] = mode_counts.get(mode, 0) + 1
            if s.get("is_negative_control") or mode == "negative_control":
                neg_ctrl_count += 1
        out.update({
            "schema_version": str(raw_m.get("schema_version") or SCHEMA_VERSION),
            "run_id": str(raw_m.get("run_id") or ""),
            "scenario_id": str(raw_m.get("scenario_id") or ""),
            "manifest_sha256": str(raw_m.get("manifest_sha256") or "").strip().lower(),
            "step_count": len(steps),
            "negative_control_count": neg_ctrl_count,
            "check_mode_counts": dict(sorted(mode_counts.items())),
        })
    if evaluations is not None:
        eval_counts: dict[str, int] = {}
        downgrades_prevented = 0
        for ev in evaluations:
            if not isinstance(ev, Mapping):
                continue
            st = str(ev.get("status") or "unknown").strip().lower()
            eval_counts[st] = eval_counts.get(st, 0) + 1
            if ev.get("downgrade_prevented"):
                downgrades_prevented += 1
        out["evaluation_counts"] = dict(sorted(eval_counts.items()))
        out["downgrades_prevented"] = downgrades_prevented
    if negative_space is not None:
        if isinstance(negative_space, NegativeSpaceLedger):
            out["negative_space_summary"] = negative_space.summary()
        elif isinstance(negative_space, Mapping):
            if isinstance(negative_space.get("summary"), Mapping):
                out["negative_space_summary"] = dict(negative_space["summary"])
            elif isinstance(negative_space.get("records"), list):
                out["negative_space_summary"] = NegativeSpaceLedger.from_dict(negative_space).summary()
    return out


def write_expected_outcomes_json(
    manifest: ExpectedOutcomesManifest | Mapping[str, Any],
    path: Path | str,
) -> Path:
    """Persist an expected-outcomes manifest atomically using canonical UTF-8 JSON."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = manifest.to_dict() if isinstance(manifest, ExpectedOutcomesManifest) else dict(manifest)
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"
    raw = text.encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=".expected-outcomes-", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return target


def load_expected_outcomes_json(
    path: Path | str,
    *,
    expected_sha256: str = "",
    verify: bool = True,
) -> ExpectedOutcomesManifest:
    """Load an expected-outcomes manifest from canonical UTF-8 JSON and verify integrity."""
    target = Path(path)
    raw = json.loads(target.read_text(encoding="utf-8"))
    return ExpectedOutcomesManifest.from_dict(raw, expected_sha256=expected_sha256, verify=verify)
