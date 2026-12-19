"""Bounded, deliberately host-only timing for a pair of supervised attempts."""
from hashlib import sha256
import json
import re

_SCOPE = re.compile(r"srun-[a-f0-9]{12}")
_DIGEST = re.compile(r"[a-f0-9]{64}")


def _hex(v):
    return isinstance(v, str) and bool(_DIGEST.fullmatch(v))


def read_interval(report, cfg, ledger):
    scope = cfg.get("supervised_clock_scope")
    if (not isinstance(scope, str) or not _SCOPE.fullmatch(scope)
            or not _hex(cfg.get("normal_target_profile_sha256"))
            or ledger.get("valid") is not True or not report):
        return {}
    source = report.parent / "ledger.jsonl"
    manifest = report.parent / "ledger_manifest.json"
    try:
        if not manifest.is_file() or source.stat().st_size > 2_000_000:
            return {}
        raw = source.read_bytes()
        stamp = json.loads(manifest.read_text(encoding="utf-8"))
        if (len(raw) > 2_000_000 or not isinstance(stamp, dict)
                or (stamp.get("artifact_sha256") or {}).get("ledger.jsonl") != sha256(raw).hexdigest()
                or stamp.get("head_sha256") != ledger.get("head_sha256")):
            return {}
        rows = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line]
        if not all(isinstance(row, dict) for row in rows):
            return {}
    except (OSError, ValueError, AttributeError):
        return {}
    kinds = ("driver_session_opened", "activity_attempted", "supervised_activity_returned")
    events = [[row for row in rows if row.get("event_type") == kind] for kind in kinds]
    if any(len(group) != 1 for group in events):
        return {}
    opened, started, returned = (group[0] for group in events)
    binding = opened.get("session_sha256"), opened.get("endpoint_sha256")
    expected_action = (cfg.get("steps") or [{}])[0].get("action")
    if (not all(_hex(v) for v in binding)
            or any((row.get("session_sha256"), row.get("endpoint_sha256")) != binding
                   or row.get("clock_scope") != scope for row in (opened, started, returned))
            or any(row.get("action") != expected_action for row in (started, returned))
            or returned.get("independently_observed") is not False):
        return {}
    ticks = [event.get("host_monotonic_ns") for event in (opened, started, returned)]
    if any(type(tick) is not int or tick < 0 for tick in ticks) or not ticks[0] <= ticks[1] < ticks[2]:
        return {}
    if not all(_hex(row.get("entry_sha256")) for row in (opened, started, returned)):
        return {}
    return {"scope": scope, "session_sha256": binding[0], "endpoint_sha256": binding[1],
            "started_ns": ticks[1], "returned_ns": ticks[2], "start_event_sha256": started["entry_sha256"],
            "return_event_sha256": returned["entry_sha256"], "ledger_head_sha256": ledger["head_sha256"]}


def compare_intervals(scope, intervals):
    """Report overlap of host-observed return boundaries, never device state or delivery."""
    available = dict(intervals)
    out = {"status": "not_established", "observation_scope": "PUMA action call intervals on this host only; not independent handset observation."}
    if len(available) != 2 or not all(event and event.get("scope") == scope for event in available.values()):
        return out
    left, right = available.values()
    if (left["session_sha256"] == right["session_sha256"] or left["endpoint_sha256"] == right["endpoint_sha256"]):
        return out
    overlap = max(0, min(left["returned_ns"], right["returned_ns"]) - max(left["started_ns"], right["started_ns"]))
    return {**out, "status": "overlap_recorded" if overlap else "no_overlap_recorded",
            "overlap_ns": overlap, "intervals": available}
