"""Bound independent attempt streams without reordering their source ledgers."""
from hashlib import sha256
from io import BytesIO
import json
from zipfile import BadZipFile, ZIP_STORED, ZipFile, ZipInfo

from .pumax import DIGEST, MAX_TOTAL, _json, _strict, verify_package

FORMAT = "puma.canvas.pumax-run/2"
MAX_STREAMS = 24
MANIFEST = "run-streams.json"


def _hash(raw):
    return sha256(raw).hexdigest()


def _checked(raw):
    if len(raw) > MAX_TOTAL:
        raise ValueError("Attempt stream exceeds the archive limit.")
    with ZipFile(BytesIO(raw)) as part:
        if "run-streams.json" in part.namelist():
            raise ValueError("Nested run collections are not supported.")
    checked = verify_package(BytesIO(raw))
    if not checked["valid"] or not checked.get("selected_source_claim"):
        raise ValueError("Each stream must be an integrity-checked, bound direct attempt.")
    source = checked["selected_source_claim"]
    if not source.get("source_archive_sha256"):
        raise ValueError("A stream lacks its parent source-archive digest claim.")
    return {
        **source, "stream_head_sha256": checked["head_sha256"],
        "source_ledger_sha256": checked["source_ledger_sha256"],
        "entry_count": checked["entry_count"], "archive_sha256": _hash(raw),
        "source_provenance": checked["source_provenance"],
    }


def _manifest(files):
    if not 2 <= len(files) <= MAX_STREAMS or sum(map(len, files.values())) > MAX_TOTAL:
        raise ValueError("A bounded collection must have 2–24 attempt streams.")
    attempts = []
    parent = None
    seen = set()
    for i, (name, raw) in enumerate(sorted(files.items()), 1):
        if name != f"streams/{i:02}.pumax":
            raise ValueError("Collection streams must be an exact numbered set.")
        checked = _checked(raw)
        scope = {k: checked[k] for k in ("source_archive_sha256", "execution_id", "scenario_id", "scenario_revision")}
        if parent is not None and scope != parent:
            raise ValueError("All selected streams must bind to the same exact source archive and saved execution.")
        parent = scope
        key = (checked["node_id"], checked["native_attempt_id"])
        if key in seen or any(x["source_ledger_sha256"] == checked["source_ledger_sha256"] for x in attempts):
            raise ValueError("A source attempt or ledger stream was reused.")
        seen.add(key)
        attempts.append({"member": name, **checked})
    return {"format": FORMAT, "scope": "selected_attempts_from_one_run", "parent_source_claim": parent,
            "chronology": "within_each_stream_only", "clock_alignment": "not_established",
            "attempts": attempts}


def write_stream_collection(output, parts):
    files = {f"streams/{index:02}.pumax": part for index, part in enumerate(parts, 1)}
    manifest = _manifest(files)
    encoded = _json(manifest)
    if len(encoded) + sum(map(len, files.values())) > MAX_TOTAL:
        raise ValueError("Collection exceeds the total payload limit.")
    if isinstance(output, BytesIO) and (output.tell() or output.getbuffer().nbytes):
        raise ValueError("Choose an empty output buffer.")
    with ZipFile(output, "x", compression=ZIP_STORED) as handle:
        for name, raw in sorted({MANIFEST: encoded, **files}.items()):
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            handle.writestr(entry, raw)
    from .pumax import _archive_digest
    digest = _hash(output.getvalue()) if isinstance(output, BytesIO) else _archive_digest(output)
    return {**manifest, "manifest_sha256": _hash(encoded), "archive_sha256": digest}


def verify_stream_collection(archive, *, expect_hash=None, expect_manifest=None):
    try:
        desc = archive.infolist()
        names = [d.filename for d in desc]
        if (len(desc) > MAX_STREAMS + 1 or len(set(names)) != len(names) or MANIFEST not in names
                or any(d.file_size < 0 or d.file_size > MAX_TOTAL for d in desc)
                or sum(d.file_size for d in desc) > MAX_TOTAL):
            raise ValueError("Invalid, duplicate or oversized collection members.")
        files = {entry.filename: archive.read(entry) for entry in desc}
        encoded = files.pop(MANIFEST)
        manifest = _manifest(files)
        if _strict(encoded) != manifest:
            raise ValueError("Run stream manifest does not match bound attempt bytes.")
        sha = _hash(encoded)
        manifest_ok = None if expect_manifest is None else expect_manifest == sha
        return {**manifest, "valid": expect_hash is None and manifest_ok is not False,
                "internally_consistent": True, "matches_expected_manifest": manifest_ok,
                "matches_expected_head": None if expect_hash is None else False,
                "manifest_sha256": sha, "head_sha256": None,
                "entry_count": sum(part["entry_count"] for part in manifest["attempts"]),
                "limitations": "Independent stream ordering only; selection, clocks, source claims, and capture completeness are not independently verified. No collection ledger head; compare the manifest digest."}
    except (OSError, ValueError, TypeError, RuntimeError, RecursionError, BadZipFile) as exc:
        return {"valid": False, "internally_consistent": False, "errors": [str(exc)]}
