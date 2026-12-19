"""Read/write the inert Canvas .pumax/1 baseline; no replay or extraction."""
from hashlib import sha256
from io import BytesIO
import json
import re
from zipfile import ZIP_STORED, BadZipFile, ZipFile, ZipInfo

FORMAT = "puma.canvas.pumax/1"
SOURCE_LEDGER = "ledger.source.jsonl"
CORE = {"experiment-metadata.json", "workflow.yaml", "ledger.jsonl", SOURCE_LEDGER}
MANIFEST = "integrity.json"
MEDIA = re.compile(r"media/(?:screenshots/[A-Za-z0-9_-]{1,80}\.png|view_trees/[A-Za-z0-9_-]{1,80}\.xml)")
DIGEST = re.compile(r"[a-f0-9]{64}")
PII = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|(?<!\w)\+\d[\d ()-]{7,}\d")
MAX_MEMBER = 8 * 1024 * 1024
MAX_TOTAL = 32 * 1024 * 1024
MAX_FILES = 128


def _sha(data):
    return sha256(data).hexdigest()


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf8")


def _object_pairs(items):
    obj = {}
    for key, value in items:
        if key in obj:
            raise ValueError("duplicate JSON key")
        obj[key] = value
    return obj


def _strict(raw):
    value = json.loads(raw.decode("utf8"), object_pairs_hook=_object_pairs)
    if _json(value) != raw:
        raise ValueError("noncanonical JSON")
    return value


def _chain(raw):
    head = "0" * 64
    if not raw or not raw.endswith(b"\n"):
        raise ValueError("missing ledger or final LF")
    lines = raw[:-1].split(b"\n")
    for seq, line in enumerate(lines, 1):
        row = _strict(line)
        if not isinstance(row, dict):
            raise ValueError("ledger row is not an object")
        recorded = row.pop("entry_sha256", None)
        if (type(row.get("seq")) is not int or row["seq"] != seq
                or row.get("prev_sha256") != head or recorded != _sha(_json(row))):
            raise ValueError(f"ledger chain mismatch at row {seq}")
        if not isinstance(row.get("event_type"), str):
            raise ValueError("ledger event type missing")
        head = recorded
    return len(lines), head


def _canonical_source(raw):
    if not isinstance(raw, bytes) or not raw or not raw.endswith(b"\n"):
        raise ValueError("source ledger is missing its final LF; incomplete source is not packaged")
    lines = raw[:-1].split(b"\n")
    return b"".join(_json(json.loads(line.removesuffix(b"\r"), object_pairs_hook=_object_pairs)) + b"\n"
                    for line in lines)


def _provenance_fields(metadata):
    fields = ("os_build", "apk_version", "apk_sha256", "pumapy_version",
              "pre_clock_skew_ms", "post_clock_skew_ms")
    unavailable = []
    for key in fields:
        value = metadata.get(key)
        if value is None or value == "":
            unavailable.append(key)
            continue
        if key.endswith("_ms"):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"metadata {key} must be a number or null")
        elif not isinstance(value, str) or (key == "apk_sha256" and not DIGEST.fullmatch(value)):
            raise ValueError(f"metadata {key} is not a recorded text value or digest")
    return {"unavailable_fields": unavailable, "independently_verified": False}


def _selected_scope(metadata):
    """Bounded projection; archive-supplied metadata is not authentication."""
    selected = metadata.get("selected_source")
    if metadata.get("scope") != "one_direct_canvas_attempt" or not isinstance(selected, dict):
        return None
    keys = ("execution_id", "scenario_id", "node_id", "saved_phone_role", "native_attempt_id")
    if not all(isinstance(selected.get(k), str) and 0 < len(selected[k]) <= 200 for k in keys):
        return None
    revision = selected.get("scenario_revision")
    if type(revision) is not int or revision < 1:
        return None
    source_sha = selected.get("archive_sha256")
    return {"scope": "one_direct_canvas_attempt", "scenario_revision": revision,
            "source_archive_sha256": source_sha if isinstance(source_sha, str) and DIGEST.fullmatch(source_sha)
            else None, **{k: selected[k] for k in keys}}


def _manifest(files):
    _validate_names(files)
    count, head = _chain(files["ledger.jsonl"])
    if _canonical_source(files[SOURCE_LEDGER]) != files["ledger.jsonl"]:
        raise ValueError("canonical ledger does not match preserved source ledger")
    metadata = _strict(files["experiment-metadata.json"])
    workflow = _strict(files["workflow.yaml"])
    if not isinstance(metadata, dict) or metadata.get("@type") != "CanvasExperiment":
        raise ValueError("experiment metadata type missing")
    if not isinstance(workflow, dict):
        raise ValueError("workflow must be a data object")
    _provenance_fields(metadata)
    return {"format": FORMAT, "entry_count": count, "head_sha256": head,
            "members": {name: _sha(raw) for name, raw in files.items()}}


def _validate_names(files, *, archived=False):
    required = CORE | ({MANIFEST} if archived else set())
    names = set(files)
    if (not required <= names or len(names) != len(files) or len(names) > MAX_FILES
            or any(not MEDIA.fullmatch(n) for n in names - required)):
        raise ValueError("unexpected, duplicate, or missing archive members")
    if len({name.casefold() for name in names}) != len(names):
        raise ValueError("ambiguous archive member names")


def _archive_digest(path):
    digest = sha256()
    with open(path, "rb") as stream:
        while block := stream.read(65536):
            digest.update(block)
    return digest.hexdigest()


def write_package(path, *, metadata, workflow, original_ledger, media=None, expect_hash=None):
    """Package original rows without re-authoring them; fail if output already exists."""
    files = {"experiment-metadata.json": _json(metadata), "workflow.yaml": _json(workflow),
             "ledger.jsonl": _canonical_source(original_ledger), SOURCE_LEDGER: original_ledger}
    for name, raw in (media or {}).items():
        if not MEDIA.fullmatch(name) or not isinstance(raw, bytes):
            raise ValueError("unsupported evidence member")
        files[name] = raw
    if any(len(v) > MAX_MEMBER for v in files.values()) or sum(map(len, files.values())) > MAX_TOTAL - MAX_MEMBER:
        raise ValueError("package exceeds size limit")
    manifest = _manifest(files)
    if expect_hash is not None and (not DIGEST.fullmatch(expect_hash) or expect_hash != manifest["head_sha256"]):
        raise ValueError("source ledger does not match the independently supplied expected head")
    # A text preflight signal, not anonymisation; screenshots require human inspection.
    for name, raw in files.items():
        if name.endswith(".png"):
            continue
        if PII.search(raw.decode("utf8")):
            raise ValueError(f"possible personal content in {name}; review before packaging")
    encoded = _json(manifest)
    if isinstance(path, BytesIO) and (path.tell() or path.getbuffer().nbytes):
        raise ValueError("Choose an empty output buffer.")
    with ZipFile(path, "x", compression=ZIP_STORED) as out:
        for name, raw in sorted({**files, MANIFEST: encoded}.items()):
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            out.writestr(entry, raw)
    return {**manifest, "manifest_sha256": _sha(encoded), "archive_sha256": _sha(path.getvalue()) if isinstance(path, BytesIO) else _archive_digest(path)}


def verify_package(path, *, expect_hash=None, expect_manifest=None):
    """Independently supplied digest is a separate claim from internal consistency."""
    try:
        for value in (expect_hash, expect_manifest):
            if value is not None and not DIGEST.fullmatch(value):
                raise ValueError("expected hash must be 64 lowercase hex characters")
        with ZipFile(path) as archive:
            if "run-streams.json" in archive.namelist():
                from .pumax_run import verify_stream_collection
                return verify_stream_collection(archive, expect_hash=expect_hash, expect_manifest=expect_manifest)
            entries = archive.infolist()
            _validate_names([e.filename for e in entries], archived=True)
            if any(e.file_size > MAX_MEMBER or e.file_size < 0 for e in entries) or sum(
                    e.file_size for e in entries) > MAX_TOTAL:
                raise ValueError("archive exceeds size limit")
            files = {e.filename: archive.read(e) for e in entries}
        raw_manifest = files.pop(MANIFEST)
        parsed = _strict(raw_manifest)
        expected = _manifest(files)
        if _json(parsed) != _json(expected):
            raise ValueError("manifest, file digests, or ledger count/head do not match")
        manifest_sha256 = _sha(raw_manifest)
        recorded_metadata = _strict(files["experiment-metadata.json"])
        head_ok = None if expect_hash is None else expect_hash == expected["head_sha256"]
        manifest_ok = None if expect_manifest is None else expect_manifest == manifest_sha256
        return {"valid": head_ok is not False and manifest_ok is not False,
                "internally_consistent": True, "matches_expected_head": head_ok,
                "matches_expected_manifest": manifest_ok, "manifest_sha256": manifest_sha256,
                "source_ledger_sha256": expected["members"][SOURCE_LEDGER],
                "source_provenance": _provenance_fields(recorded_metadata),
                "selected_source_claim": _selected_scope(recorded_metadata),
                "entry_count": expected["entry_count"], "head_sha256": expected["head_sha256"],
                "limitations": "Integrity only. Not proof of capture, application state, or authorship."}
    except (OSError, ValueError, TypeError, RecursionError, RuntimeError, NotImplementedError, BadZipFile) as exc:
        return {"valid": False, "internally_consistent": False, "errors": [str(exc)]}
