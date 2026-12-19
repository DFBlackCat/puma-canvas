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
    """Report overlap of host-observed return boundaries across 2..N devices, never device state or delivery."""
    available = dict(intervals)
    out = {
        "status": "not_established",
        "observation_scope": "PUMA action call intervals on this host only; not independent handset observation.",
    }
    if len(available) < 2:
        return out
    items = list(available.items())
    for _key, event in items:
        if (not isinstance(event, dict)
                or event.get("scope") != scope
                or not _hex(event.get("session_sha256"))
                or not _hex(event.get("endpoint_sha256"))
                or type(event.get("started_ns")) is not int
                or type(event.get("returned_ns")) is not int
                or not 0 <= event["started_ns"] < event["returned_ns"]):
            return out
    seen_sessions: set[str] = set()
    seen_endpoints: set[str] = set()
    for _key, event in items:
        if event["session_sha256"] in seen_sessions:
            return {**out, "reason": "duplicate_session_sha256"}
        if event["endpoint_sha256"] in seen_endpoints:
            return {**out, "reason": "duplicate_endpoint_sha256"}
        seen_sessions.add(event["session_sha256"])
        seen_endpoints.add(event["endpoint_sha256"])

    pair_overlaps = []
    for idx in range(len(items)):
        left_id, left = items[idx]
        for jdx in range(idx + 1, len(items)):
            right_id, right = items[jdx]
            ov_start = max(left["started_ns"], right["started_ns"])
            ov_end = min(left["returned_ns"], right["returned_ns"])
            ov_ns = max(0, ov_end - ov_start)
            pair_overlaps.append({
                "left": left_id,
                "right": right_id,
                "overlap_start_ns": ov_start if ov_ns else None,
                "overlap_end_ns": ov_end if ov_ns else None,
                "overlap_ns": ov_ns,
            })

    # Half-open sweep-line: sort end events (-1) before start events (+1) at equal timestamps.
    boundaries: list[tuple[int, int]] = []
    for _key, event in items:
        boundaries.append((event["started_ns"], 1))
        boundaries.append((event["returned_ns"], -1))
    boundaries.sort(key=lambda pair: (pair[0], pair[1]))
    active = 0
    peak_concurrent = 0
    overlap_ns = 0
    prev_t: int | None = None
    for tick, delta in boundaries:
        if prev_t is not None and active >= 2 and tick > prev_t:
            overlap_ns += tick - prev_t
        active += delta
        if active > peak_concurrent:
            peak_concurrent = active
        prev_t = tick

    return {
        **out,
        "status": "overlap_recorded" if overlap_ns else "no_overlap_recorded",
        "overlap_ns": overlap_ns,
        "concurrent_device_count": peak_concurrent,
        "device_count": len(items),
        "pair_overlaps": pair_overlaps,
        "intervals": available,
    }
