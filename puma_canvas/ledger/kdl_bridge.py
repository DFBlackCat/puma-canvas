"""Check the text component of a KDL v0.6 export without promoting observations.

Reference: upstream v0.6.0 docs/SPEC.md and tools/make_documentation.py.
This does not import, export, re-chain, or independently verify media.
"""
from hashlib import sha256
import json
import math

from ..verification.report import _reject_constant, _unique

MAX_ACTIONS = 8 * 1024 * 1024
MAX_MANIFEST = 512 * 1024
# Wire keys are from the upstream 0.6.0 format; projection is deliberate.
SIGNED_FIELDS = frozenset((
    "account action app_package app_version boot_count content conversation_id counterpart "
    "detail device_label direction edited_utc_ms elapsed_ms entry_id expected_artifacts "
    "gnss_time_ms kind network_time_ms prev_hash profile_id refers_to revision_n reviewed "
    "scenario_id seq source time_quality tz_id tz_offset_min utc_ms"
).split())


def _load(raw):
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_reject_constant)


def _row_digest(row):
    signed = {key: row.get(key) for key in SIGNED_FIELDS}
    window = row.get("window_s")
    if window is not None and (type(window) not in (float, int) or
                               not -10**12 <= window <= 10**12):
        raise ValueError("Unsupported KDL timing window.")
    signed["window_ms"] = None if window is None else math.floor(window * 1000 + .5)
    canonical = json.dumps(signed, ensure_ascii=True, separators=(",", ":"), sort_keys=True, allow_nan=False)
    return sha256(canonical.encode("ascii")).hexdigest()


def check_text_export(manifest_raw, actions_raw, *, expected_head=None):
    if len(manifest_raw) > MAX_MANIFEST or len(actions_raw) > MAX_ACTIONS:
        raise ValueError("KDL text components exceed their size limits.")
    manifest = _load(manifest_raw)
    if not isinstance(manifest, dict):
        raise ValueError("Expected a KDL manifest object.")
    files = manifest.get("files")
    file_link = files.get("actions.jsonl") if isinstance(files, dict) else None
    anchors = manifest.get("hash_chain")
    if not isinstance(file_link, dict) or not isinstance(anchors, dict):
        raise ValueError("The export does not declare its actions hash and chain anchors.")
    actual_file = sha256(actions_raw).hexdigest()
    if file_link.get("sha256") != actual_file:
        raise ValueError("KDL actions.jsonl does not match the manifest digest.")
    if not actions_raw or not actions_raw.endswith(b"\n"):
        raise ValueError("KDL actions are missing or the final row may be incomplete.")
    count = 0
    seq = 0
    head = ""
    rows_with_media_links = 0
    for line in actions_raw.split(b"\n")[:-1]:
        row = _load(line.removesuffix(b"\r"))
        if not isinstance(row, dict) or type(row.get("seq")) is not int or row["seq"] <= seq:
            raise ValueError("KDL sequence is not strictly in recorded source order.")
        seq = row["seq"]
        if row.get("prev_hash") != head or row.get("row_hash") != _row_digest(row):
            raise ValueError(f"KDL action chain differs at sequence {seq}.")
        head = row["row_hash"]
        count += 1
        if row.get("action") == "capture_files":
            rows_with_media_links += 1
    if (anchors.get("rows") != count or "last_seq" in anchors and anchors["last_seq"] != seq or
            anchors.get("last_row_hash") != head or anchors.get("first_break_seq") is not None):
        raise ValueError("KDL chain disagrees with manifest row count, final sequence or head.")
    if expected_head is not None and expected_head != head:
        raise ValueError("KDL did not end at the independently recorded head.")
    return {"format": "canvas.kdl-text-check/1", "manifest_sha256": sha256(manifest_raw).hexdigest(),
            "actions_sha256": actual_file, "rows": count, "final_seq": seq, "head_sha256": head,
            "matches_separately_recorded_head": True if expected_head else None,
            "rows_with_media_links": rows_with_media_links, "media_verification": "not_performed",
            "limitations": "Text integrity only. Media file bytes, captured state, author, clocks and completeness are not verified."}
