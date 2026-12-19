"""Derive one bound attempt from an independently anchored Canvas run ZIP."""
from hashlib import sha256
import io
import json
from pathlib import PurePosixPath
from zipfile import ZipFile

import check_package
from puma_canvas.pumax import DIGEST, MAX_MEMBER, MAX_TOTAL, write_package


def _single(items, label):
    matches = list(items)
    if len(matches) != 1:
        raise ValueError(f"Cannot establish one {label} for the requested attempt.")
    return matches[0]


def _attach_capture_media(files, head, read, *, reviewed):
    """Only copy bytes linked by the selected child's independently checked ledger manifest."""
    source_refs = []
    media = {}
    for name, item in sorted(files.items()):
        suffix = PurePosixPath(name).suffix.lower()
        if suffix not in {".png", ".xml"}:
            continue
        digest = head.get("artifact_sha256", {}).get(name)
        linkable = bool(digest and digest == item["expected_sha256"] == item["actual_sha256"])
        entry = {"source_name": name, "source_sha256": item["actual_sha256"],
                 "link": "same_attempt_ledger_manifest" if linkable else "no_ledger_link"}
        if linkable and reviewed:
            target = f"media/{'screenshots' if suffix == '.png' else 'view_trees'}/{len(media)+1}{suffix}"
            data = read(item["archive_path"])
            if sha256(data).hexdigest() != digest:
                raise ValueError("Media digest does not match this attempt.")
            media[target] = data
            entry["included_as"] = target
            raw_time = item.get("captured_utc") or None
            provenance = item.get("timestamp_provenance") or None
            entry["source_timestamp_raw"] = raw_time
            entry["timestamp_provenance"] = provenance
            if provenance == "host_filesystem_mtime":
                entry["file_modified_utc"] = raw_time
            elif provenance in {"capture_metadata", "host_capture_utc", "device_capture_utc"}:
                entry["recorded_capture_utc"] = raw_time
        source_refs.append(entry)
    return media, source_refs


def list_direct_attempts(raw: bytes, *, expected_archive_sha256: str) -> dict:
    """List claims in a complete anchored source, never query the current profile."""
    if not isinstance(raw, bytes) or len(raw) > MAX_TOTAL:
        raise ValueError("Source exceeds the bounded selected-attempt input limit.")
    if not DIGEST.fullmatch(expected_archive_sha256.lower()):
        raise ValueError("Supply the separately retained source archive SHA-256.")
    receipt = check_package.check(raw, sha256=expected_archive_sha256.lower())
    if receipt["status"] != "consistent":
        raise ValueError("Source run package is incomplete; inspect its gaps before deriving an attempt.")
    with ZipFile(io.BytesIO(raw)) as archive:
        if archive.getinfo("manifest.json").file_size > MAX_MEMBER:
            raise ValueError("Selected source manifest exceeds the per-member limit.")
        manifest = json.loads(archive.read("manifest.json"))
    nodes = {node["id"]: node for node in manifest["scenario_definition_snapshot"]["nodes"]}
    native = {run["id"]: run for run in manifest["native_runs"]}
    entries = []
    counts = {}
    for item in manifest["activities"]:
        key = (item.get("node_id"), item.get("native_attempt_id"))
        if item["record_kind"] == "attempt" and item.get("native_run_id"):
            counts[key] = counts.get(key, 0) + 1
    for item in manifest["activities"]:
        nid, aid = item.get("node_id"), item.get("native_attempt_id")
        run = native.get(item.get("native_run_id"), {})
        node = nodes.get(nid, {})
        if (item["record_kind"] == "attempt" and aid and counts.get((nid, aid)) == 1
                and run.get("attempt_id") == aid and run.get("record_origin") == "canvas_run"
                and node.get("device_id") and node.get("kind") == "action"
                and run.get("device_id") == node["device_id"]
                and run.get("app_id") == node.get("app_id")):
            entries.append({"node": nid, "attempt": aid, "role": node["device_id"],
                            "app": node["app_id"], "action": node["action_id"]})
    return {"execution": receipt["run_id"], "revision": receipt["revision"],
            "origin": receipt["origin"], "archive_sha256": receipt["package_sha256"],
            "attempts": entries}


def package_selected_attempt(source, output, *, expected_archive_sha256, execution_id, revision,
                             node_id, native_attempt_id, confirm_media_reviewed=False):
    """Do not accept caller-supplied plan, clock, role or media as selected-run provenance."""
    if not all((execution_id, node_id, native_attempt_id)) or type(revision) is not int or revision < 1:
        raise ValueError("Supply the exact execution, revision, node and native attempt identifiers.")
    digest = expected_archive_sha256.lower()
    if not DIGEST.fullmatch(digest):
        raise ValueError("Supply the separately retained source archive SHA-256.")
    if isinstance(source, bytes):
        raw = source
    else:
        with open(source, "rb") as stream:
            raw = stream.read(MAX_TOTAL + 1)
    if len(raw) > MAX_TOTAL:
        raise ValueError("Source exceeds the bounded selected-attempt input limit.")
    receipt = check_package.check(raw, run_id=execution_id, revision=revision, sha256=digest)
    if receipt["status"] != "consistent":
        raise ValueError("Source run package is incomplete; inspect its gaps before deriving an attempt.")
    with ZipFile(io.BytesIO(raw)) as archive:
        def read(name):
            if archive.getinfo(name).file_size > MAX_MEMBER:
                raise ValueError("Selected source file exceeds the per-member limit.")
            return archive.read(name)
        manifest = json.loads(read("manifest.json"))
        step = _single((item for item in manifest["activities"]
                        if item["node_id"] == node_id and item["native_attempt_id"] == native_attempt_id
                        and item["record_kind"] == "attempt" and item["native_run_id"]), "recorded activity")
        rid = step["native_run_id"]
        native = _single((item for item in manifest["native_runs"]
                          if item["id"] == rid and item["attempt_id"] == native_attempt_id), "native attempt")
        plan = manifest["scenario_definition_snapshot"]
        node = _single((item for item in plan["nodes"] if item["id"] == node_id), "direct saved plan node")
        if not node.get("device_id") or node.get("kind") != "action" or node.get("app_id") != native.get("app_id"):
            raise ValueError("Only a direct action with an exact saved phone role is supported.")
        if native.get("record_origin") != "canvas_run" or native.get("device_id") != node["device_id"]:
            raise ValueError("Cannot bind the result's recorded phone and origin to the saved action role.")
        files = {item["filename"]: item for item in manifest["evidence_integrity"]["items"]
                 if item["native_run_id"] == rid and item["status"] == "verified"}
        head = json.loads(read(files["ledger_manifest.json"]["archive_path"]))
        source_ledger = read(files["ledger.jsonl"]["archive_path"])
        started = _single((event for event in map(json.loads, source_ledger.splitlines())
                           if event["event_type"] in {"fixture_started", "attempt_started"}), "source start event")
        if started.get("action") != node.get("action_id"):
            raise ValueError("Source ledger action differs from the exact saved action.")
        if (started["event_type"] == "fixture_started" and started.get("node_id") != node_id
                or started["event_type"] == "attempt_started" and started.get("attempt_id") != native_attempt_id):
            raise ValueError("Source ledger start does not identify the selected attempt.")
        media, source_refs = _attach_capture_media(files, head, read, reviewed=confirm_media_reviewed)
    # Retain a portion of the exact immutable plan and links to the archive with
    # the rest. Do not assert a full scenario or turn file linkage into observation.
    metadata = {
        "@type": "CanvasExperiment", "scope": "one_direct_canvas_attempt",
        "execution_channel": receipt["origin"],
        "selected_source": {
            "archive_sha256": receipt["package_sha256"], "execution_id": execution_id,
            "scenario_id": plan["id"], "scenario_revision": revision, "node_id": node_id,
            "saved_phone_role": node["device_id"], "native_result_id": rid,
            "native_attempt_id": native_attempt_id, "recorded_puma_timestamp": step.get("native_puma_utc") or None,
            "host_started_utc": step.get("started_utc") or None,
            "host_ended_utc": step.get("ended_utc") or None,
            "source_media": source_refs,
        },
        "os_build": None, "apk_version": None, "apk_sha256": None, "pumapy_version": None,
        "pre_clock_skew_ms": None, "post_clock_skew_ms": None,
    }
    workflow = {"scope": "direct_action_subset", "steps": [node], "parent_scenario": plan["id"],
                "parent_revision": revision}
    result = write_package(output, metadata=metadata, workflow=workflow, original_ledger=source_ledger,
                           media=media, expect_hash=head["head_sha256"])
    result["scope"] = metadata["scope"]
    result["selected_source"] = metadata["selected_source"]
    return result


def package_selected_streams(source, output, *, expected_archive_sha256, execution_id, revision, attempt_keys):
    """Preserve separately verified source attempts, with no cross-device sort or media copy."""
    from puma_canvas.pumax_run import MAX_STREAMS, write_stream_collection
    if not 2 <= len(attempt_keys) <= MAX_STREAMS or len(set(attempt_keys)) != len(attempt_keys):
        raise ValueError("Choose 2–24 distinct saved node/attempt pairs.")
    if isinstance(source, bytes):
        raw = source
    else:
        with open(source, "rb") as handle:
            raw = handle.read(MAX_TOTAL + 1)
    parts, total = [], 0
    for node, attempt in sorted(attempt_keys):
        buffer = io.BytesIO()
        package_selected_attempt(raw, buffer, expected_archive_sha256=expected_archive_sha256,
                                 execution_id=execution_id, revision=revision, node_id=node,
                                 native_attempt_id=attempt)
        part = buffer.getvalue()
        total += len(part)
        if total > MAX_TOTAL:
            raise ValueError("Selected attempts exceed the collection payload limit.")
        parts.append(part)
    return write_stream_collection(output, parts)
