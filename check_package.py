"""Check a full PUMA Canvas candidate package offline using Python alone.

This reader is deliberately independent of Canvas and never extracts, executes
or follows the contents of an archive. Exit 0 = linked files agree, 2 = conflicts,
3 = material gaps. None of those results establishes what a handset did.
"""
from __future__ import annotations

import argparse
from contextlib import nullcontext
import io
import hashlib
import json
from pathlib import Path
import re
import stat
import sys
import zipfile
import zlib

_MIB = 1024 * 1024
_MAX_ARCHIVE = 384 * _MIB
_MAX_MEMBER = 64 * _MIB
_MAX_INDEX = 16 * _MIB
_MAX_FILES = 4096
_REQUIRED = {"manifest.json", "activities.jsonl", "activities.csv", "execution-report.xlsx",
             "OPEN-FIRST.html", "SHA256SUMS.txt"}


class Inconsistent(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise Inconsistent(message)


def _unique_map(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj, "Repeated property in a JSON object.")
        obj[key] = value
    return obj


def _invalid_number(_):
    raise Inconsistent("A JSON number is not finite.")


def _object(data):
    obj = json.loads(data, object_pairs_hook=_unique_map, parse_constant=_invalid_number)
    require(isinstance(obj, dict), "Expected a JSON object.")
    return obj


def _index(z):
    """Reject aliases and ambiguous members, including Windows-equivalent paths."""
    members = {}
    seen = set()
    size = 0
    require(0 < len(z.infolist()) <= _MAX_FILES, "Unsupported member count.")
    for info in z.infolist():
        name = info.filename
        require(name == info.orig_filename and name.casefold() not in seen,
                "Duplicate or ambiguous ZIP member.")
        seen.add(name.casefold())
        legal = (len(name) <= 255 and all(
            re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9._-]*", part) and not part.endswith(".")
            for part in name.split("/")
        ))
        require(legal and not stat.S_ISLNK(info.external_attr >> 16), "Unsupported ZIP path or link.")
        require(not info.flag_bits & 1 and info.compress_type in (0, 8), "Unsupported compression or encryption.")
        size += info.file_size
        require(0 <= info.file_size <= _MAX_MEMBER and size <= _MAX_ARCHIVE, "ZIP exceeds review limits.")
        members[name] = info.file_size
    require(_REQUIRED <= members.keys(), "Select the full candidate package, not a partial format export.")
    return members


def _read(z, name, maximum=_MAX_INDEX):
    with z.open(name) as stream:
        data = stream.read(maximum + 1)
    require(len(data) <= maximum, "Record too large for the offline checker.")
    return data


def _hashes(z, members):
    index = {}
    for line in _read(z, "SHA256SUMS.txt", 2 * _MIB).decode("utf-8").splitlines():
        digest, delim, name = line.partition("  ")
        require(delim and re.fullmatch("[0-9a-f]{64}", digest) and name not in index, "Invalid file hash list.")
        index[name] = digest
    require(index.keys() == members.keys() - {"SHA256SUMS.txt"}, "Extra, omitted or unlisted member.")
    for name, digest in index.items():
        with z.open(name) as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        require(actual == digest, f"File hash conflict: {name}.")
    return index


def _check_fixture(manifest, native, row, started, meta, step):
    """Independent, intentionally narrow known answers for native-demo-1 only."""
    plan = manifest["scenario_definition_snapshot"]
    if plan is not None:
        matching = [n for n in plan["nodes"] if n["id"] == row["node_id"]]
        require(len(matching) == 1, "Rehearsal activity not in the plan.")
        node = matching[0]
        require((node["app_id"], node["action_id"], node["device_id"], node["inputs"]) ==
                (native["app_id"], started["action"], native["device_id"], started["arguments"]),
                "The attempted rehearsal differs from the saved plan.")
    configs = [c for c in manifest["effective_configuration"] if c["node_id"] == row["node_id"]]
    require(len(configs) == 1, "Expected a single configuration for each rehearsal step.")
    cfg = configs[0]
    require(cfg["execution_channel"] == "synthetic" and cfg["is_synthetic_simulation"] is True
            and cfg["device_id"] == native["device_id"] and cfg["epoch_id"] == native["epoch_id"]
            and cfg["app_id"] == meta["app_id"] and cfg["package"] == meta["app_package"]
            and cfg["integration_revision"] == meta["catalogue_commit"]
            and cfg["supported_version"] == meta["supported_version"],
            "The configuration and rehearsal result do not agree.")
    pair = (native["app_id"], started["action"])
    args = started["arguments"]
    if pair == ("settings", "get_brightness"):
        require(args == {}, "Unexpected brightness parameters.")
        expected = 45
    elif pair == ("google_chrome", "visit_url_new_tab"):
        require(set(args) == {"url_string"} and
                re.fullmatch(r"https://example\.test(?:/[a-zA-Z0-9_./-]{0,150})?", args["url_string"]),
                "Unexpected rehearsal URL.")
        expected = None if args["url_string"] == "https://example.test/missing" else args["url_string"]
    else:
        raise Inconsistent("Unsupported rehearsal action.")
    require(step["observed"]["returned"] == expected
            and step["status"] == ("FAIL" if expected is None else "INCONCLUSIVE")
            and native["execution_state"] == row["execution_outcome"]
            and native["counts"][step["status"]] == 1,
            "The recorded result differs from this exercise's known answer.")


def _check_chain(z, by_name, digests, run, gaps, *, manifest, activities=()):
    fixture = manifest["execution"].get("rehearsal_fixture")
    # Recompute the local sequence, all links, count and recorded head.
    seq_name = by_name.get("ledger.jsonl")
    descriptor = by_name.get("ledger_manifest.json")
    if not seq_name or not descriptor:
        gaps.add("A result lacks a complete event log and head.")
        return 0
    head = _object(_read(z, descriptor))
    require(head.get("storage_kind") == "append_only_hash_chained_jsonl" and head.get("schema_version") == 1,
            "Unsupported event log format.")
    require(head.get("app_id") == run["app_id"], "Event log belongs to a different application.")
    previous = "0" * 64
    events = []
    count = 0
    with z.open(seq_name) as stream:
        while line := stream.readline(4 * _MIB + 1):
            require(len(line) <= 4 * _MIB, "Event row too large.")
            count += 1
            row = _object(line)
            digest = row.pop("entry_sha256", "")
            if fixture == "native-demo-1" and count <= 2:
                events.append(row)
            require(type(row["seq"]) is int and row["seq"] == count and row["prev_sha256"] == previous,
                    "Event sequence or previous hash does not match.")
            canonical = json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
            previous = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            require(digest == previous, "Event content does not match its hash.")
    require(count > 0 and count == head["entry_count"] and head["head_sha256"] == previous,
            "Event count or final hash does not match.")
    for key, digest in head["artifact_sha256"].items():
        if key not in by_name:
            gaps.add("A file listed in a log manifest is not in this package.")
        else:
            require(digests[by_name[key]] == digest, "An event-log file digest conflicts with its package digest.")
    if "results.json" in by_name:
        result = _object(_read(z, by_name["results.json"]))
        meta = result["metadata"]
        require(meta["run_id"] == head["run_id"], "Result and ledger have different run IDs.")
        if fixture == "native-demo-1":
            # The two bundled exercises have one deterministic action per run.
            # Never apply this contract to real or unfamiliar result formats.
            require(count == 2 and len(activities) == 1, "Missing or duplicate rehearsal activity.")
            started, returned = events
            item = activities[0]
            require(meta.get("fixture") == fixture and meta.get("is_synthetic_simulation") is True
                    and meta.get("execution_channel") == "synthetic"
                    and meta.get("app_id") == run["app_id"], "Unrecognised rehearsal result.")
            require(started["event_type"] == "fixture_started" and returned["event_type"] == "fixture_returned"
                    and started["node_id"] == item["node_id"], "Rehearsal activity and its log differ.")
            key = "step-01-" + started["action"]
            require(set(result["scenarios"]) == {key}, "Unrecognised rehearsal action.")
            step = result["scenarios"][key]
            require({k: v for k,v in returned.items() if k not in {"seq", "event_type", "prev_sha256"}} == step
                    and step["parameters"] == started["arguments"], "Rehearsal result and its log differ.")
            require(step["observed"]["device_observed"] is False and step["status"] in {"FAIL", "INCONCLUSIVE"}
                    and item["execution_outcome"] == ("failed" if step["status"] == "FAIL" else "inconclusive")
                    and item["observation_or_error"] == step["observation_code"],
                    "The timeline overstates or contradicts the rehearsal observation.")
            _check_fixture(manifest, run, item, started, meta, step)
    else:
        gaps.add("A result file is unavailable.")
    return 1


def _verify(z, run_id, scenario_id, revision, digest, anchored):
    members = _index(z)
    hashes = _hashes(z, members)
    manifest = _object(_read(z, "manifest.json"))
    require(manifest["schema_version"] == "puma-canvas-execution-manifest-v1" and manifest["scope"] == "scenario_run",
            "Unsupported record type.")
    run = manifest["execution"]
    ident = run["id"]
    plan_id = run["scenario_id"]
    rev = run["scenario_revision"]
    require(isinstance(ident, str) and ident and isinstance(plan_id, str) and plan_id and type(rev) is int and rev > 0,
            "Missing execution identity.")
    require(run_id is None or ident == run_id, "Not the requested run.")
    require(scenario_id is None or plan_id == scenario_id, "Not the requested scenario.")
    require(revision is None or rev == revision, "Not the requested revision.")
    synthetic = run["is_synthetic_simulation"]
    require(synthetic is (run["execution_channel"] == "synthetic"), "Inconsistent execution channel.")
    gaps = set()
    if run.get("rehearsal_fixture") == "native-demo-1":
        require(synthetic and run["outcome_counts"]["passed"] == 0
                and run["verification_status"] not in {"verified", "passed", "independently_verified"}
                and not any(run["review_counts"].values()),
                "A rehearsal cannot certify a device outcome.")
    if run["execution_channel"] not in {"synthetic", "physical"}:
        gaps.add("Execution origin is not recorded.")
    if not run.get("ended_at") or run.get("state") in {"paused", "running", "cancelling", "cancelled"}:
        gaps.add("Interrupted, provisional or unfinished run.")
    if not run.get("fingerprint"):
        gaps.add("No recorded plan fingerprint.")
    if not run.get("canvas_build"):
        gaps.add("No recorded Canvas build.")
    plan = manifest["scenario_definition_snapshot"]
    if plan is None:
        require("scenario-revision.json" not in members, "Unreferenced scenario file.")
        gaps.add("No recorded plan revision.")
    else:
        require(_object(_read(z, "scenario-revision.json")) == plan and plan["id"] == plan_id
                and plan["revision"] == rev, "Plan revision differs from manifest.")
    records = _read(z, "activities.jsonl").splitlines()
    require(len(records) == len(manifest["activities"]), "Missing or extra activity records.")
    if not records:
        gaps.add("No activity records.")
    native = {}
    for result in manifest["native_runs"]:
        rid = result["id"]
        require(rid and rid not in native, "Duplicate result identifier.")
        require(result["is_synthetic_simulation"] is synthetic, "Result and manifest disagree about simulation.")
        native[rid] = result
    # Optional v1 extension: host-only admissions are not timeline observations.
    # Accept the additional file only when its full content binds the manifest.
    host_claims = manifest.get("host_attempt_receipts", [])
    require(isinstance(host_claims, list), "Invalid host attempt receipt index.")
    require(bool(host_claims) == ("host-attempts.jsonl" in members),
            "Missing or unreferenced host attempt receipt stream.")
    host_receipts = {}
    if host_claims:
        host_records = _read(z, "host-attempts.jsonl").splitlines()
        require(len(host_records) == len(host_claims), "Missing or extra host attempt receipts.")
        host_ids = set()
        for line, claim in zip(host_records, host_claims, strict=True):
            record = _object(line)
            require(record.pop("schema_version", None) == "puma-canvas-host-attempt-v1" and record == claim,
                    "Host attempt stream differs from its manifest.")
            require(record.get("scenario_run_id") == ident and record.get("execution_channel") == run["execution_channel"],
                    "Host attempt receipt belongs to another run.")
            require("output_key" not in record and isinstance(record.get("receipt_id"), str),
                    "Invalid portable host attempt receipt.")
            key = [record.get(k) for k in ("scenario_run_id", "node_id", "iteration", "repetition", "attempt")]
            require(isinstance(key[1], str) and bool(key[1]) and all(type(k) is int and k > 0 for k in key[2:]),
                    "Invalid host attempt coordinates.")
            expected_id = "cr-" + hashlib.sha256(json.dumps(key, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()
            require(record["receipt_id"] == expected_id and expected_id not in host_ids,
                    "Duplicate or mismatched host attempt receipt identity.")
            host_ids.add(expected_id)
            host_receipts[expected_id] = record
            if record.get("disposition") == "outcome_unknown":
                require(not record.get("finished_at") and not record.get("run_id") and record.get("outcome_unknown") == 1,
                        "A recovered unknown receipt cannot report a finish or linked result.")
                gaps.add("An admitted host attempt has unknown outcome after interruption.")
            elif not record.get("disposition"):
                gaps.add("An admitted host attempt has no terminal report.")
            reported = record.get("run_id")
            if reported and reported not in native:
                gaps.add("A host attempt references a missing result.")
            elif reported and record.get("native_attempt_id"):
                require(record["native_attempt_id"] == native[reported]["attempt_id"],
                        "The host receipt refers to a different native attempt.")
    # Optional v1 extension: practitioner phone observations on physical runs.
    # Accept the stream only when every row strictly matches the manifest and host receipt.
    phone_obs = manifest.get("phone_observations", [])
    require(isinstance(phone_obs, list), "Invalid phone observation index.")
    require(bool(phone_obs) == ("phone-observations.jsonl" in members),
            "Missing or unreferenced phone observation stream.")
    if phone_obs:
        require(run["execution_channel"] == "physical",
                "Phone observations require a physical execution channel.")
        phone_records = _read(z, "phone-observations.jsonl").splitlines()
        require(len(phone_records) == len(phone_obs), "Missing or extra phone observation records.")
        seen_phone_roles = set()
        subject_keys = ("receipt_id", "scenario_run_id", "node_id", "iteration", "repetition", "attempt",
                        "configuration_sha256", "admitted_at", "execution_channel", "actor_device_id",
                        "actor_epoch_id", "target_device_id", "target_epoch_id")
        for line, claim in zip(phone_records, phone_obs, strict=True):
            record = _object(line)
            require(record.pop("schema_version", None) == "canvas.phone-observation/1" and record == claim,
                    "Phone observation stream differs from its manifest.")
            require(record.get("scenario_run_id") == ident, "Phone observation belongs to another run.")
            require("can_record" not in record and "previous_id" not in record,
                    "Invalid portable phone observation record.")
            rid = record.get("receipt_id")
            role = record.get("role")
            require(isinstance(rid, str) and rid in host_receipts and role in {"actor", "target"},
                    "Phone observation references an unknown receipt or role.")
            require((rid, role) not in seen_phone_roles, "Duplicate phone observation for receipt and role.")
            seen_phone_roles.add((rid, role))
            receipt = host_receipts[rid]
            require(all(record.get(k) == receipt.get(k) for k in ("node_id", "iteration", "repetition", "attempt")),
                    "Phone observation coordinates differ from its host receipt.")
            did = record.get("device_id")
            epoch = record.get("epoch_id")
            require(isinstance(did, str) and bool(did) and isinstance(epoch, str)
                    and did == receipt.get(f"{role}_device_id") and epoch == receipt.get(f"{role}_epoch_id"),
                    "Phone observation device or epoch differs from its host receipt.")
            require(all(k in receipt for k in subject_keys),
                    "Host receipt lacks phone observation binding fields.")
            expected_subject = hashlib.sha256(
                json.dumps([*(receipt[k] for k in subject_keys), role, did, epoch],
                           ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            ).hexdigest()
            require(record.get("subject_sha256") == expected_subject,
                    "Phone observation subject hash mismatch.")
            outcome = record.get("outcome")
            history_status = record.get("history_status")
            unreadable = record.get("unreadable_entry_count")
            history = record.get("history")
            require(outcome in {"not_checked", "seen", "not_seen", "unclear"},
                    "Invalid phone observation outcome.")
            require(history_status in {"bound", "unbound", "scope_unavailable"},
                    "Invalid phone observation history status.")
            require(type(unreadable) is int and unreadable >= 0,
                    "Invalid unreadable phone observation count.")
            require(isinstance(history, list) and all(isinstance(h, dict) for h in history),
                    "Invalid phone observation history.")
            for h in history:
                require(h.get("role") == role and h.get("outcome") in {"seen", "not_seen", "unclear"},
                        "Invalid phone observation history entry.")
            if history_status == "bound":
                require(bool(epoch) and unreadable == 0,
                        "Bound phone observation lacks epoch or has unreadable entries.")
                seen_hist_ids = set()
                for idx, h in enumerate(history):
                    hid = h.get("id")
                    require(isinstance(hid, str) and bool(hid.strip()) and hid not in seen_hist_ids,
                            "Bound phone observation history requires non-empty unique entry IDs.")
                    seen_hist_ids.add(hid)
                    expected_prev = history[idx - 1].get("id") if idx else ""
                    require(h.get("device_id") == did and h.get("epoch_id") == epoch
                            and h.get("subject_sha256") == expected_subject and h.get("node_id") == record["node_id"]
                            and h.get("corrects") == expected_prev,
                            "Bound phone observation history does not match its attempt.")
                require(outcome == (history[-1]["outcome"] if history else "not_checked"),
                        "Phone observation outcome differs from its history.")
            elif history_status == "scope_unavailable":
                require(not history and unreadable == 0 and outcome == "not_checked",
                        "Unscoped phone observation cannot carry an outcome or history.")
            else:
                require((bool(history) or unreadable > 0) and outcome == "not_checked",
                        "Unbound phone observation cannot carry an outcome.")
    by_result = {rid: {} for rid in native}
    used = set()
    for line, row in zip(records, manifest["activities"], strict=True):
        entry = _object(line)
        require(entry.pop("schema_version") == "puma-canvas-execution-record-v1" and entry == row,
                "Timeline does not match the manifest.")
        require(row["execution_id"] == ident and row["scenario_revision"] == rev
                and row["is_synthetic_simulation"] is synthetic, "Activity belongs to another run.")
        rid = row.get("native_run_id")
        if rid in native:
            require(row["native_attempt_id"] == native[rid]["attempt_id"], "Activity refers to a different attempt.")
            used.add(rid)
        elif rid or row["record_kind"] == "attempt":
            gaps.add("An activity has no corresponding result.")
    if used != native.keys():
        gaps.add("A result has no corresponding activity.")
    integ = manifest["evidence_integrity"]
    require(len(integ["items"]) == integ["total_artefacts"], "File count differs from manifest.")
    attached = set()
    for item in integ["items"]:
        datafile = item["archive_path"]
        if item["status"] != "verified":
            require(not datafile, "Unverified file references included data.")
            gaps.add("One or more files were withheld at export.")
            continue
        require(item["is_synthetic_simulation"] is synthetic, "File origin differs from run.")
        rid = item["native_run_id"]
        require(rid in native and datafile not in attached and datafile.startswith("artefacts/"),
                "Missing or ambiguous result for an included file.")
        require(item["filename"] not in by_result[rid], "Duplicate result filename.")
        attached.add(datafile)
        by_result[rid][item["filename"]] = datafile
        require(hashes[datafile] == item["expected_sha256"] == item["actual_sha256"]
                and members[datafile] == item["bytes"], "Included file conflicts with its recorded digest or size.")
    require(attached == {name for name in members if name.startswith("artefacts/")}
            and len(attached) == integ["verified_count"], "Unlisted or missing files.")
    require(set(members) <= _REQUIRED | {"scenario-revision.json", "INTEGRITY_NOTES.txt", "host-attempts.jsonl", "phone-observations.jsonl"} | attached,
            "Unexpected file in a full package.")
    if integ["status"] != "verified" or not attached or integ.get("issues"):
        gaps.add("The export flags missing or incomplete material.")
    linked_rows = {rid: [] for rid in native}
    for row in manifest["activities"]:
        if row.get("native_run_id") in linked_rows:
            linked_rows[row["native_run_id"]].append(row)
    chain_count = sum(_check_chain(z, by_result[rid], hashes, result, gaps,
                                   manifest=manifest, activities=linked_rows[rid])
                      for rid, result in native.items())
    return {"status": "incomplete" if gaps else "consistent", "run_id": ident, "scenario_id": plan_id,
            "revision": rev, "origin": run["execution_channel"], "run_state": run["state"],
            "run_verification": run["verification_status"], "timeline_entries": len(records),
            "listed_files": len(hashes), "linked_artefacts": len(attached), "chains_checked": chain_count,
            "package_sha256": digest, "matches_supplied_digest": anchored, "gaps": sorted(gaps)}


def check(path, *, run_id=None, scenario_id=None, revision=None, sha256=None):
    """Return machine-readable package results or raise Inconsistent; do not extract files."""
    try:
        handle = nullcontext(io.BytesIO(path)) if isinstance(path, bytes) else Path(path).open("rb")
        with handle as stream:
            stream.seek(0, 2)
            require(stream.tell() <= _MAX_ARCHIVE, "Archive too large for the offline checker.")
            stream.seek(0)
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if sha256 is not None:
                require(digest == sha256.lower(), "ZIP digest differs from the supplied value.")
            stream.seek(0)
            with zipfile.ZipFile(stream, "r") as z:
                return _verify(z, run_id, scenario_id, revision, digest, sha256 is not None)
    except Inconsistent:
        raise
    except (OSError, ValueError, zipfile.BadZipFile, RuntimeError, KeyError, TypeError, AttributeError,
            IndexError, OverflowError, EOFError, zlib.error) as exc:
        raise Inconsistent(f"Cannot check this package ({type(exc).__name__}).") from exc


def main():
    parser = argparse.ArgumentParser(description="Check a full Canvas rehearsal or run ZIP without extracting it.")
    parser.add_argument("package", type=Path)
    parser.add_argument("--run-id", help="Expected run ID from the operator's record")
    parser.add_argument("--scenario-id")
    parser.add_argument("--revision", type=int)
    parser.add_argument("--sha256", help="ZIP hash from a separately trusted record")
    args = parser.parse_args()
    try:
        result = check(args.package, run_id=args.run_id, scenario_id=args.scenario_id,
                       revision=args.revision, sha256=args.sha256)
    except Inconsistent as exc:
        print(json.dumps({"status": "invalid", "reason": str(exc)}))
        return 2
    print(json.dumps(result, indent=2))
    print("File agreement does not prove authenticity, completeness or an action on a phone.", file=sys.stderr)
    return 3 if result["gaps"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
