"""Controlled synthetic fixture provisioner for explicitly disposable emulators.

Pure Python standard library only. Strictly refuses physical devices,
non-disposable targets, protected AVDs (including ``Medium_Phone_API_35``),
and any remote filesystem path outside the three ``PUMA_SYNTHETIC`` roots:

- ``/sdcard/Pictures/PUMA_SYNTHETIC``
- ``/sdcard/Documents/PUMA_SYNTHETIC``
- ``/sdcard/Movies/PUMA_SYNTHETIC``

Provisioning is strictly distinct from forensic extraction and never attempts
to conceal synthetic origin: every image, document, video, vCard, and optional
contacts-provider record carries explicit ``OPENLY_SYNTHETIC`` attribution.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import posixpath
import re
import shlex
import subprocess
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

OPENLY_SYNTHETIC_TAG = "OPENLY_SYNTHETIC"
PROVISIONING_MANIFEST_SCHEMA = "puma-synthetic-provisioning-v1"
PROVISIONING_MANIFEST_FILENAME = "provisioning_manifest.json"
SYNTHETIC_ACCOUNT_TYPE = "example.puma.synthetic"
EXECUTION_METHOD_FARM_PROVISIONED = "farm_provisioned"
VALID_CONTENT_ORIGINS: frozenset[str] = frozenset({"generated", "user_supplied"})
OWNER_PACKAGE_CAVEAT = (
    "Files staged over ADB shell typically show owner_package_name as NULL or com.android.shell "
    "in MediaStore rather than a camera or messaging app. MediaStore indexing does not prove "
    "that a target application imported the fixture into its internal database."
)

REMOTE_PICTURES_ROOT = "/sdcard/Pictures/PUMA_SYNTHETIC"
REMOTE_DOCUMENTS_ROOT = "/sdcard/Documents/PUMA_SYNTHETIC"
REMOTE_MOVIES_ROOT = "/sdcard/Movies/PUMA_SYNTHETIC"
REMOTE_DOWNLOAD_ROOT = "/sdcard/Download/PUMA_SYNTHETIC"
ALLOWED_REMOTE_ROOTS: tuple[str, ...] = (
    REMOTE_PICTURES_ROOT,
    REMOTE_DOCUMENTS_ROOT,
    REMOTE_MOVIES_ROOT,
    REMOTE_DOWNLOAD_ROOT,
)
_ALLOWED_REMOTE_ROOTS_FOLDED: tuple[str, ...] = tuple(r.casefold() for r in ALLOWED_REMOTE_ROOTS)

CONTROLLED_DOCUMENT_SUBDIRS: tuple[str, ...] = (
    "briefs",
    "notes",
    "web",
    "contacts",
    "fixtures",
)

PROTECTED_AVD_NAMES_FOLDED = frozenset({"medium_phone_api_35"})
EMULATOR_SERIAL_RE = re.compile(r"^emulator-\d{4,5}$")
SHA256_HEX_RE = re.compile(r"\b([0-9a-fA-F]{64})\b")
SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
SHELL_UNSAFE_RE = re.compile(r"[;&|`$()<>\n\r\"'\\]")
DRAMA_PHONE_RE = re.compile(r"^07700 900\d{3}$")
EXAMPLE_EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.example$")
RAW_CONTACT_ID_RE = re.compile(r"(?:^|[\s,])_id=(\d+)\b")
RAW_CONTACT_DELETED_RE = re.compile(r"(?:^|[\s,])deleted=(\d+)\b")
MEDIA_ROW_PENDING_RE = re.compile(r"(?:^|[\s,])is_pending=(\d+)\b")
MEDIA_ROW_OWNER_RE = re.compile(r"(?:^|[\s,])owner_package_name=([^\s,]+)")

AdbRunner = Callable[[list[str]], tuple[int, str, str]]
TarStreamRunner = Callable[[list[str], bytes], tuple[int, str, str]]


class ProvisioningSafetyError(PermissionError):
    """Raised when provisioning or removal violates disposable/path guardrails."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _assert_disposable_target(
    target: dict[str, Any] | None,
    *,
    allow_disposable_only: bool = True,
) -> dict[str, Any]:
    """Fail-closed validation ensuring target is an explicitly disposable emulator."""
    if allow_disposable_only is not True:
        raise ProvisioningSafetyError(
            "Non-disposable provisioning is permanently disabled; allow_disposable_only must be True."
        )
    if not isinstance(target, dict):
        raise ProvisioningSafetyError("Provisioning target must be a JSON object describing a disposable emulator.")

    serial = str(target.get("serial") or "").strip()
    if not EMULATOR_SERIAL_RE.fullmatch(serial):
        raise ProvisioningSafetyError(
            f"Refusing target serial {serial!r}: only local emulator-* serials are permitted."
        )
    if target.get("disposable") is not True:
        raise ProvisioningSafetyError(
            f"Refusing target {serial!r}: explicit disposable=True confirmation is required."
        )
    if target.get("protected") is True:
        raise ProvisioningSafetyError(f"Refusing protected target {serial!r}.")
    if target.get("is_physical") is True:
        raise ProvisioningSafetyError(f"Refusing physical device target {serial!r}.")

    env_kind = str(target.get("environment_kind") or "virtual").strip().lower()
    if env_kind in ("physical", "unknown", "host", "production"):
        raise ProvisioningSafetyError(
            f"Refusing target {serial!r} with environment_kind={env_kind!r}; only virtual/disposable emulators allowed."
        )

    avd_name = str(target.get("avd_name") or "").strip()
    if avd_name and avd_name.casefold() in PROTECTED_AVD_NAMES_FOLDED:
        raise ProvisioningSafetyError(
            f"Refusing protected AVD {avd_name!r}; provisioning is restricted to disposable Farm AVDs."
        )

    return {
        "serial": serial,
        "avd_name": avd_name,
        "disposable": True,
        "protected": False,
        "environment_kind": env_kind,
    }


def _validate_safe_remote_path(remote_path: str, *, allow_root: bool = False) -> str:
    """Strictly confine remote file/directory paths within ``PUMA_SYNTHETIC`` roots."""
    if not isinstance(remote_path, str) or not remote_path:
        raise ProvisioningSafetyError(f"Remote path must be a non-empty string, got {remote_path!r}")
    if "\x00" in remote_path or "\\" in remote_path or SHELL_UNSAFE_RE.search(remote_path):
        raise ProvisioningSafetyError(f"Remote path contains disallowed characters: {remote_path!r}")
    if not remote_path.startswith("/"):
        raise ProvisioningSafetyError(f"Remote path must be absolute POSIX path: {remote_path!r}")
    raw_segments = [seg for seg in remote_path.split("/") if seg]
    if ".." in raw_segments or "." in raw_segments:
        raise ProvisioningSafetyError(f"Path traversal segment rejected in remote path: {remote_path!r}")

    normalised = posixpath.normpath(remote_path)
    norm_fold = normalised.casefold()
    if normalised != remote_path.rstrip("/") and not (allow_root and norm_fold in _ALLOWED_REMOTE_ROOTS_FOLDED):
        if normalised != remote_path:
            raise ProvisioningSafetyError(f"Non-canonical remote path rejected: {remote_path!r}")

    for root_fold in _ALLOWED_REMOTE_ROOTS_FOLDED:
        if allow_root and norm_fold == root_fold:
            return normalised
        if norm_fold.startswith(root_fold + "/"):
            return normalised

    raise ProvisioningSafetyError(
        f"Refusing remote path {remote_path!r}: outside allowed PUMA_SYNTHETIC directories."
    )


def _matching_allowed_root(remote_path: str) -> str:
    safe = _validate_safe_remote_path(remote_path, allow_root=True)
    safe_fold = safe.casefold()
    for root_fold in _ALLOWED_REMOTE_ROOTS_FOLDED:
        if safe_fold == root_fold or safe_fold.startswith(root_fold + "/"):
            return safe[: len(root_fold)]
    raise ProvisioningSafetyError(
        f"Refusing remote path {remote_path!r}: outside allowed PUMA_SYNTHETIC directories."
    )


def _resolve_content_origin(explicit: str = "", manifest: dict[str, Any] | None = None) -> str:
    if explicit:
        cleaned = str(explicit).strip().lower()
        if cleaned not in VALID_CONTENT_ORIGINS:
            raise ValueError(
                f"Unsupported content_origin {explicit!r}; expected 'generated' or 'user_supplied'."
            )
        return cleaned
    if isinstance(manifest, dict):
        raw = str(manifest.get("content_origin") or "").strip().lower()
        if raw in VALID_CONTENT_ORIGINS:
            return raw
    return "generated"


def _validate_safe_filename(name: str) -> str:
    cleaned = str(name or "").strip()
    if not SAFE_FILENAME_RE.fullmatch(cleaned) or ".." in cleaned:
        raise ProvisioningSafetyError(f"Unsafe fixture filename rejected: {name!r}")
    return cleaned


def _default_adb_runner(adb_path: str, timeout_s: int) -> AdbRunner:
    def _run(args: list[str]) -> tuple[int, str, str]:
        proc = subprocess.run(
            [adb_path, *args],
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""

    return _run


def _default_tar_stream_runner(adb_path: str, timeout_s: int) -> TarStreamRunner:
    def _run(args: list[str], payload: bytes) -> tuple[int, str, str]:
        proc = subprocess.run(
            [adb_path, *args],
            input=payload,
            capture_output=True,
            timeout=timeout_s,
            check=False,
        )
        out = (proc.stdout or b"").decode("utf-8", errors="replace")
        err = (proc.stderr or b"").decode("utf-8", errors="replace")
        return proc.returncode, out, err

    return _run


def _mediastore_data_candidates(remote_path: str) -> tuple[str, ...]:
    """Return deduplicated exact MediaStore ``_data`` variants for ``/sdcard`` and ``/storage/emulated/0``."""
    raw = str(remote_path or "").strip()
    if not raw:
        return ()
    candidates: list[str] = [raw]
    if raw == "/sdcard":
        candidates.append("/storage/emulated/0")
    elif raw.startswith("/sdcard/"):
        candidates.append("/storage/emulated/0/" + raw[len("/sdcard/") :])
    elif raw == "/storage/emulated/0":
        candidates.append("/sdcard")
    elif raw.startswith("/storage/emulated/0/"):
        candidates.append("/sdcard/" + raw[len("/storage/emulated/0/") :])
    return tuple(dict.fromkeys(candidates))


def _parse_raw_contact_ids(stdout: str) -> set[str]:
    """Parse ``_id`` values from ``raw_contacts`` query output, excluding ``deleted != 0`` tombstones."""
    ids: set[str] = set()
    for line in (stdout or "").splitlines():
        clean = line.strip()
        if not clean or clean.startswith("No result found"):
            continue
        del_match = RAW_CONTACT_DELETED_RE.search(clean)
        if del_match and del_match.group(1) != "0":
            continue
        ids.update(RAW_CONTACT_ID_RE.findall(clean))
    return ids


def _query_raw_contact_ids(
    serial: str,
    account_name: str,
    runner: AdbRunner,
) -> tuple[bool, set[str], str, str]:
    rc, out, err = runner(
        [
            "-s", serial, "shell", "content", "query",
            "--uri", "content://com.android.contacts/raw_contacts",
            "--projection", "_id:account_name:deleted",
            "--where", shlex.quote(
                f"account_type='{SYNTHETIC_ACCOUNT_TYPE}' AND account_name='{account_name}' AND deleted=0"
            ),
        ]
    )
    if rc != 0:
        return False, set(), out, err
    return True, _parse_raw_contact_ids(out), out, err


def _parse_mediastore_rows(stdout: str, exact_path: str) -> list[dict[str, str]]:
    """Parse MediaStore ``content query`` lines matching ``exact_path`` strictly."""
    rows: list[dict[str, str]] = []
    if not stdout:
        return rows
    target_token = f"_data={exact_path}"
    for line in stdout.splitlines():
        clean = line.strip()
        if not clean or clean.startswith("No result found"):
            continue
        idx = clean.find(target_token)
        if idx == -1:
            continue
        after = idx + len(target_token)
        if after < len(clean) and clean[after] not in (",", " ", "\t"):
            continue
        row_id_match = RAW_CONTACT_ID_RE.search(clean)
        pend_match = MEDIA_ROW_PENDING_RE.search(clean)
        owner_match = MEDIA_ROW_OWNER_RE.search(clean)
        rows.append(
            {
                "row_id": row_id_match.group(1) if row_id_match else "",
                "data": exact_path,
                "is_pending": pend_match.group(1) if pend_match else "",
                "owner_package_name": owner_match.group(1) if owner_match else "",
            }
        )
    return rows


def _query_mediastore_rows(
    serial: str,
    remote_path: str,
    *,
    runner: AdbRunner,
    allow_root: bool = False,
) -> tuple[bool, list[dict[str, str]], str]:
    safe_path = _validate_safe_remote_path(remote_path, allow_root=allow_root)
    candidates = _mediastore_data_candidates(safe_path)
    rows: list[dict[str, str]] = []
    seen_keys: set[tuple[str, str]] = set()
    errors: list[str] = []
    for cand in candidates:
        rc, out, err = runner(
            [
                "-s", serial, "shell", "content", "query",
                "--uri", "content://media/external/file",
                "--projection", "_id:_data:is_pending:owner_package_name",
                "--where", shlex.quote(f"_data='{cand}'"),
            ]
        )
        if rc != 0:
            errors.append((err or out or f"MediaStore query failed for {cand} with rc={rc}").strip())
            continue
        for row in _parse_mediastore_rows(out, cand):
            key = (row["row_id"], row["data"])
            if key in seen_keys:
                continue
            seen_keys.add(key)
            rows.append(row)
    if errors:
        return False, rows, "; ".join(errors)
    return True, rows, ""


def _delete_mediastore_rows(
    serial: str,
    remote_path: str,
    rows: list[dict[str, str]],
    *,
    runner: AdbRunner,
    allow_root: bool = False,
) -> None:
    """Delete only exact MediaStore candidate ``_data`` rows matching ``remote_path``."""
    safe_path = _validate_safe_remote_path(remote_path, allow_root=allow_root)
    allowed_candidates = set(_mediastore_data_candidates(safe_path))
    targets = sorted({str(row.get("data") or "") for row in rows if str(row.get("data") or "") in allowed_candidates})
    for target in targets:
        runner(
            [
                "-s", serial, "shell", "content", "delete",
                "--uri", "content://media/external/file",
                "--where", shlex.quote(f"_data='{target}'"),
            ]
        )


def scan_mediastore_file(
    serial: str,
    remote_path: str,
    *,
    runner: AdbRunner,
    api_level: int | None = None,
) -> dict[str, Any]:
    """Index a staged media file via MediaStore ``scan_file`` (API 29+) with legacy fallback."""
    safe_path = _validate_safe_remote_path(remote_path, allow_root=False)
    scan_method = "none"
    scan_ok = False
    scan_error = ""

    use_content_call = api_level is None or int(api_level) >= 29
    if use_content_call:
        rc, out, err = runner(
            [
                "-s", serial, "shell", "content", "call",
                "--uri", "content://media",
                "--method", "scan_file",
                "--arg", safe_path,
            ]
        )
        combined = f"{out}\n{err}".strip()
        if rc == 0 and "error" not in combined.lower() and "unsupported" not in combined.lower():
            scan_ok = True
            scan_method = "content_call_scan_file"
        else:
            scan_error = combined or f"content call scan_file failed with rc={rc}"

    if not scan_ok:
        brc, bout, berr = runner(
            [
                "-s", serial, "shell", "am", "broadcast",
                "-a", "android.intent.action.MEDIA_SCANNER_SCAN_FILE",
                "-d", f"file://{safe_path}",
            ]
        )
        b_combined = f"{bout}\n{berr}".strip()
        if brc == 0:
            scan_ok = True
            scan_method = "legacy_media_scanner_broadcast"
            scan_error = ""
        else:
            scan_method = "content_call_scan_file" if use_content_call else "legacy_media_scanner_broadcast"
            scan_error = "; ".join(part for part in (scan_error, b_combined or f"broadcast failed with rc={brc}") if part)

    q_ok, rows, q_err = _query_mediastore_rows(serial, safe_path, runner=runner)
    media_row_id = ""
    owner_pkg = ""
    if q_ok and rows:
        row = rows[0]
        media_row_id = row["row_id"]
        owner_pkg = row["owner_package_name"]
        if row["is_pending"] == "0":
            status = "indexed_verified"
        elif row["is_pending"] == "1":
            status = "indexed_pending"
        else:
            status = "unverified"
    elif scan_ok:
        status = "unverified"
    else:
        status = "failed"

    return {
        "destination": safe_path,
        "media_index_status": status,
        "media_scan_method": scan_method,
        "media_row_id": media_row_id,
        "owner_package_name": owner_pkg,
        "owner_package_caveat": OWNER_PACKAGE_CAVEAT,
        "scan_error": scan_error,
        "query_error": "" if q_ok else q_err,
    }


def _summarise_media_index(resources: list[dict[str, Any]]) -> dict[str, int]:
    counts = {
        "indexed_verified": 0,
        "indexed_pending": 0,
        "unverified": 0,
        "failed": 0,
        "not_applicable": 0,
    }
    for item in resources:
        st = str(item.get("media_index_status") or "not_applicable")
        if st in counts:
            counts[st] += 1
        else:
            counts["not_applicable"] += 1
    return counts


def push_batch_tar(
    files: list[tuple[Path, str]],
    target: dict[str, Any] | None,
    *,
    adb_runner: AdbRunner | None = None,
    adb_path: str = "adb",
    tar_stream_runner: TarStreamRunner | None = None,
    allow_disposable_only: bool = True,
    timeout_s: int = 120,
) -> dict[str, Any]:
    """Batch-push staged files using ``adb exec-in tar -xf - -C <dest>`` with push fallback.

    Validates every local source and remote destination upfront before issuing any ADB command,
    and verifies SHA-256 read-back for every file regardless of transport method.
    """
    target_info = _assert_disposable_target(target, allow_disposable_only=allow_disposable_only)
    serial = target_info["serial"]
    runner = adb_runner or _default_adb_runner(adb_path, timeout_s)

    validated: list[tuple[Path, str, str, str, str]] = []
    for raw_local, raw_remote in files:
        local_path = Path(raw_local).resolve()
        if not local_path.is_file():
            raise FileNotFoundError(f"Local fixture file not found: {raw_local}")
        safe_remote = _validate_safe_remote_path(str(raw_remote), allow_root=False)
        dest_root = _matching_allowed_root(safe_remote)
        rel_dest = safe_remote[len(dest_root) + 1 :]
        if not rel_dest or rel_dest.startswith("/") or ".." in rel_dest.split("/"):
            raise ProvisioningSafetyError(f"Unsafe relative tar destination rejected: {rel_dest!r}")
        validated.append((local_path, safe_remote, dest_root, rel_dest, _sha256_file(local_path)))

    groups: dict[str, list[tuple[Path, str, str, str]]] = {}
    for local_path, safe_remote, dest_root, rel_dest, digest in validated:
        groups.setdefault(dest_root, []).append((local_path, safe_remote, rel_dest, digest))

    stream_fn = tar_stream_runner
    if stream_fn is None and adb_runner is None:
        stream_fn = _default_tar_stream_runner(adb_path, timeout_s)

    fallback_used = False
    fallback_reasons: list[str] = []
    file_results: list[dict[str, Any]] = []

    for dest_root, entries in groups.items():
        used_tar_for_group = False
        if stream_fn is not None and len(entries) >= 1:
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as tf:
                for local_path, _, rel_dest, _ in entries:
                    data = local_path.read_bytes()
                    info = tarfile.TarInfo(name=rel_dest)
                    info.size = len(data)
                    info.mode = 0o644
                    tf.addfile(info, io.BytesIO(data))
            tar_bytes = buf.getvalue()
            runner(["-s", serial, "shell", "mkdir", "-p", dest_root])
            try:
                trc, _, terr = stream_fn(
                    ["-s", serial, "exec-in", "tar", "-xf", "-", "-C", dest_root],
                    tar_bytes,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                trc, terr = 1, str(exc)
            if trc == 0:
                used_tar_for_group = True
            else:
                fallback_used = True
                fallback_reasons.append(f"{dest_root}: {(terr or f'tar stream failed with rc={trc}').strip()}")
        else:
            fallback_used = True
            fallback_reasons.append(f"{dest_root}: no binary tar stream runner available")

        for local_path, safe_remote, _, expected_sha in entries:
            method_used = "adb_tar_stream" if used_tar_for_group else "adb_push_fallback"
            push_err = ""
            if not used_tar_for_group:
                prc, _, perr = runner(["-s", serial, "push", str(local_path), safe_remote])
                if prc != 0:
                    push_err = (perr or f"adb push failed with rc={prc}").strip()
                    file_results.append(
                        {
                            "destination": safe_remote,
                            "original_sha256": expected_sha,
                            "readback_sha256": "",
                            "result": "failed",
                            "transfer_method": method_used,
                            "error": push_err,
                        }
                    )
                    continue
            hrc, hout, herr = runner(["-s", serial, "shell", "sha256sum", safe_remote])
            if hrc != 0:
                file_results.append(
                    {
                        "destination": safe_remote,
                        "original_sha256": expected_sha,
                        "readback_sha256": "",
                        "result": "failed",
                        "transfer_method": method_used,
                        "error": (herr or f"sha256sum failed with rc={hrc}").strip(),
                    }
                )
                continue
            readback = _parse_sha256sum_output(hout)
            if not readback:
                res_state = "failed"
                err_msg = f"Could not parse SHA-256 from read-back output: {hout!r}"
            elif readback == expected_sha.lower():
                res_state = "verified"
                err_msg = ""
            else:
                res_state = "mismatch"
                err_msg = f"SHA-256 mismatch: expected {expected_sha}, read back {readback}"
            file_results.append(
                {
                    "destination": safe_remote,
                    "original_sha256": expected_sha,
                    "readback_sha256": readback,
                    "result": res_state,
                    "transfer_method": method_used,
                    "error": err_msg,
                }
            )

    overall_method = (
        "adb_tar_stream"
        if not fallback_used and validated
        else ("adb_push_fallback" if validated else "none")
    )
    return {
        "target_environment": target_info,
        "execution_method": EXECUTION_METHOD_FARM_PROVISIONED,
        "transfer_method": overall_method,
        "fallback_used": fallback_used,
        "fallback_reason": "; ".join(fallback_reasons),
        "verified_count": sum(1 for r in file_results if r["result"] == "verified"),
        "mismatch_count": sum(1 for r in file_results if r["result"] == "mismatch"),
        "failed_count": sum(1 for r in file_results if r["result"] == "failed"),
        "files": file_results,
    }


def _vcard_escape(value: str) -> str:
    return (
        str(value or "")
        .replace("\\", "\\\\")
        .replace("\r", " ")
        .replace("\n", "\\n")
        .replace(";", "\\;")
        .replace(",", "\\,")
    )


def render_synthetic_contacts_vcf(
    participants: list[dict[str, Any]],
    *,
    seed: int,
) -> bytes:
    """Render an explicitly tagged vCard 3.0 ``.vcf`` file containing fictional contacts."""
    if not isinstance(participants, list) or not participants:
        raise ValueError("participants must be a non-empty list")

    cards: list[str] = []
    for p in participants:
        display_name = str(p.get("display_name") or "").strip()
        phone = str(p.get("phone_number") or "").strip()
        email = str(p.get("email") or "").strip()
        org = str(p.get("organisation") or "Fictional Test Organisation").strip()
        role = str(p.get("role_label") or "synthetic_contact").strip()
        handle = str(p.get("handle") or "").strip()
        addr = p.get("address") if isinstance(p.get("address"), dict) else {}

        if not display_name:
            raise ValueError("Every contact participant must have a display_name")
        if phone and not DRAMA_PHONE_RE.fullmatch(phone):
            raise ProvisioningSafetyError(
                f"Refusing contact phone outside UK drama range 07700 900xxx: {phone!r}"
            )
        if email and not EXAMPLE_EMAIL_RE.fullmatch(email.lower()):
            raise ProvisioningSafetyError(
                f"Refusing contact email outside RFC 2606 .example domain: {email!r}"
            )

        parts = display_name.split(None, 1)
        given = parts[0]
        family = parts[1] if len(parts) > 1 else ""
        uid = f"puma-synth-s{abs(seed)}-{p.get('persona_id', given).lower()}@synthetic.example"
        note = (
            f"{OPENLY_SYNTHETIC_TAG} fixture seed={seed} role={role} handle={handle} "
            "- fictional test contact only; not real data"
        )
        street = _vcard_escape(addr.get("line1", "1 Example Quay"))
        town = _vcard_escape(addr.get("town", "Brackenbridge"))
        postcode = _vcard_escape(addr.get("postcode", "ZZ99 1AA"))
        country = _vcard_escape(addr.get("country", "United Kingdom (Fictional)"))

        lines = [
            "BEGIN:VCARD",
            "VERSION:3.0",
            f"UID:{_vcard_escape(uid)}",
            f"N:{_vcard_escape(family)};{_vcard_escape(given)};;;",
            f"FN:{_vcard_escape(display_name)} [SYNTHETIC]",
            f"ORG:{_vcard_escape(org)}",
            f"TITLE:{_vcard_escape(role)}",
        ]
        if phone:
            lines.append(f"TEL;TYPE=CELL:{_vcard_escape(phone)}")
        if email:
            lines.append(f"EMAIL;TYPE=INTERNET:{_vcard_escape(email)}")
        lines.extend(
            [
                f"ADR;TYPE=WORK:;;{street};{town};;{postcode};{country}",
                f"CATEGORIES:SYNTHETIC,PUMA_FIXTURE,SEED_{abs(seed)}",
                f"NOTE:{_vcard_escape(note)}",
                "END:VCARD",
            ]
        )
        cards.append("\r\n".join(lines))

    return ("\r\n".join(cards) + "\r\n").encode("utf-8")


def _build_content_insert_commands(
    serial: str,
    participant: dict[str, Any],
    *,
    seed: int,
    raw_contact_id: str | int | None = None,
) -> tuple[list[str], list[list[str]]]:
    """Build safe ``adb shell content insert`` commands for an openly synthetic contact."""
    account_name = f"PUMA_SYNTHETIC_S{abs(seed)}"
    display_name = f"{str(participant.get('display_name') or '').strip()} [SYNTHETIC]"
    phone = str(participant.get("phone_number") or "").strip()
    email = str(participant.get("email") or "").strip()
    note = f"{OPENLY_SYNTHETIC_TAG} fixture seed={seed} persona={participant.get('persona_id', '')}"

    if phone and not DRAMA_PHONE_RE.fullmatch(phone):
        raise ProvisioningSafetyError(f"Refusing content insert phone outside UK drama range: {phone!r}")
    if email and not EXAMPLE_EMAIL_RE.fullmatch(email.lower()):
        raise ProvisioningSafetyError(f"Refusing content insert email outside .example: {email!r}")

    raw_cmd = [
        "-s", serial, "shell", "content", "insert",
        "--uri", "content://com.android.contacts/raw_contacts",
        "--bind", f"account_type:s:{shlex.quote(SYNTHETIC_ACCOUNT_TYPE)}",
        "--bind", f"account_name:s:{shlex.quote(account_name)}",
    ]
    rid = str(raw_contact_id).strip() if raw_contact_id is not None else ""
    if not rid:
        return raw_cmd, []
    data_cmds: list[list[str]] = [
        [
            "-s", serial, "shell", "content", "insert",
            "--uri", "content://com.android.contacts/data",
            "--bind", f"raw_contact_id:i:{rid}",
            "--bind", f"mimetype:s:{shlex.quote('vnd.android.cursor.item/name')}",
            "--bind", f"data1:s:{shlex.quote(display_name)}",
        ],
        [
            "-s", serial, "shell", "content", "insert",
            "--uri", "content://com.android.contacts/data",
            "--bind", f"raw_contact_id:i:{rid}",
            "--bind", f"mimetype:s:{shlex.quote('vnd.android.cursor.item/note')}",
            "--bind", f"data1:s:{shlex.quote(note)}",
        ],
    ]
    if phone:
        data_cmds.append(
            [
                "-s", serial, "shell", "content", "insert",
                "--uri", "content://com.android.contacts/data",
                "--bind", f"raw_contact_id:i:{rid}",
                "--bind", f"mimetype:s:{shlex.quote('vnd.android.cursor.item/phone_v2')}",
                "--bind", f"data1:s:{shlex.quote(phone)}",
                "--bind", "data2:i:2",
            ]
        )
    if email:
        data_cmds.append(
            [
                "-s", serial, "shell", "content", "insert",
                "--uri", "content://com.android.contacts/data",
                "--bind", f"raw_contact_id:i:{rid}",
                "--bind", f"mimetype:s:{shlex.quote('vnd.android.cursor.item/email_v2')}",
                "--bind", f"data1:s:{shlex.quote(email)}",
                "--bind", "data2:i:2",
            ]
        )
    return raw_cmd, data_cmds


def _parse_sha256sum_output(stdout: str) -> str:
    match = SHA256_HEX_RE.search(stdout or "")
    return match.group(1).lower() if match else ""


def _summarise_resources(resources: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "total": len(resources),
        "verified": sum(1 for r in resources if r["result"] == "verified"),
        "mismatch": sum(1 for r in resources if r["result"] == "mismatch"),
        "failed": sum(1 for r in resources if r["result"] == "failed"),
        "skipped": sum(1 for r in resources if r["result"] == "skipped"),
        "present": sum(1 for r in resources if r["removal_status"] == "present"),
        "removed": sum(1 for r in resources if r["removal_status"] == "removed"),
        "removal_failed": sum(1 for r in resources if r["removal_status"] == "removal_failed"),
    }


def _collect_bundle_plan(
    bundle_dir: Path,
    target_info: dict[str, Any],
    *,
    include_videos: bool,
    include_vcf: bool,
    include_content_provider_contacts: bool,
    content_origin: str = "",
) -> tuple[int, str, list[dict[str, Any]], bytes | None, bytes | None]:
    root = bundle_dir.resolve()
    manifest_path = root / "synthetic_ground_truth_manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"synthetic_ground_truth_manifest.json not found in {root}")
    gt_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if gt_manifest.get("is_synthetic") is not True:
        raise ProvisioningSafetyError("Refusing to provision a bundle without explicit is_synthetic: true.")
    seed = int(gt_manifest["seed"])
    resolved_origin = _resolve_content_origin(content_origin, gt_manifest)
    serial = target_info["serial"]

    items: list[dict[str, Any]] = []

    def _add_dir(rid: str, remote_dir: str) -> None:
        safe_dir = _validate_safe_remote_path(remote_dir, allow_root=True)
        items.append(
            {
                "resource_id": rid,
                "seed": seed,
                "resource_type": "directory",
                "execution_method": EXECUTION_METHOD_FARM_PROVISIONED,
                "content_origin": resolved_origin,
                "local_source": "",
                "original_sha256": "",
                "target_environment": serial,
                "destination": safe_dir,
                "method": "adb_mkdir",
                "provisioned_at": "",
                "verification_method": "adb_test_d",
                "readback_sha256": "",
                "media_index_status": "not_applicable",
                "result": "skipped",
                "removal_status": "not_applicable",
                "error": "",
            }
        )

    _add_dir("dir_pictures_root", REMOTE_PICTURES_ROOT)
    _add_dir("dir_documents_root", REMOTE_DOCUMENTS_ROOT)
    if include_videos:
        _add_dir("dir_movies_root", REMOTE_MOVIES_ROOT)
    for sub in CONTROLLED_DOCUMENT_SUBDIRS:
        _add_dir(f"dir_documents_{sub}", f"{REMOTE_DOCUMENTS_ROOT}/{sub}")

    def _add_file(rid: str, rtype: str, rel_src: str, dest: str, sha256: str) -> None:
        safe_dest = _validate_safe_remote_path(dest)
        items.append(
            {
                "resource_id": rid,
                "seed": seed,
                "resource_type": rtype,
                "execution_method": EXECUTION_METHOD_FARM_PROVISIONED,
                "content_origin": resolved_origin,
                "local_source": rel_src,
                "original_sha256": sha256,
                "target_environment": serial,
                "destination": safe_dest,
                "method": "adb_push",
                "provisioned_at": "",
                "verification_method": "adb_sha256sum_readback",
                "readback_sha256": "",
                "media_index_status": "not_applicable",
                "result": "skipped",
                "removal_status": "not_applicable",
                "error": "",
            }
        )

    photo_idx = 0
    doc_idx = 0
    video_idx = 0
    for entry in gt_manifest.get("files", []):
        rel = str(entry.get("relative_path") or "").replace("\\", "/")
        role = str(entry.get("role") or "")
        src_path = (root / Path(rel)).resolve()
        if root not in src_path.parents or not src_path.is_file():
            raise ProvisioningSafetyError(f"Manifest source path missing or escapes bundle: {rel!r}")
        filename = _validate_safe_filename(src_path.name)
        actual_sha = _sha256_file(src_path)
        if role == "media_png":
            photo_idx += 1
            _add_file(f"photo_{photo_idx:02d}", "photo", rel, f"{REMOTE_PICTURES_ROOT}/{filename}", actual_sha)
        elif role == "document":
            doc_idx += 1
            _add_file(f"doc_{doc_idx:02d}", "document", rel, f"{REMOTE_DOCUMENTS_ROOT}/briefs/{filename}", actual_sha)
        elif role == "note":
            doc_idx += 1
            _add_file(f"note_{doc_idx:02d}", "document", rel, f"{REMOTE_DOCUMENTS_ROOT}/notes/{filename}", actual_sha)
        elif role == "web_evidence_page":
            doc_idx += 1
            _add_file(f"web_{doc_idx:02d}", "document", rel, f"{REMOTE_DOCUMENTS_ROOT}/web/{filename}", actual_sha)
        elif role == "media_video_avi" and include_videos:
            video_idx += 1
            _add_file(f"video_{video_idx:02d}", "video", rel, f"{REMOTE_MOVIES_ROOT}/{filename}", actual_sha)

    fallback_avi_bytes: bytes | None = None
    if include_videos and video_idx == 0:
        from puma_canvas.synthetic_studio import render_synthetic_video_avi

        fallback_avi_bytes, avi_meta = render_synthetic_video_avi(
            seed, "vid_01", 1, gt_manifest.get("represented_scenario_time", {}).get("base_utc", "2026-06-15T09:00:00Z")
        )
        vname = f"synth_s{abs(seed)}_vid_01.avi"
        _add_file("video_01", "video", "", f"{REMOTE_MOVIES_ROOT}/{vname}", avi_meta["sha256"])

    vcf_bytes: bytes | None = None
    personas_path = root / "personas.json"
    participants: list[dict[str, Any]] = []
    if personas_path.is_file():
        personas_doc = json.loads(personas_path.read_text(encoding="utf-8"))
        participants = list(personas_doc.get("personas") or [])

    if include_vcf and participants:
        vcf_bytes = render_synthetic_contacts_vcf(participants, seed=seed)
        vcf_name = f"contacts_s{abs(seed)}.vcf"
        _add_file(
            "contacts_vcf_01",
            "contacts_vcf",
            "",
            f"{REMOTE_DOCUMENTS_ROOT}/contacts/{vcf_name}",
            _sha256_bytes(vcf_bytes),
        )

    if include_content_provider_contacts and participants:
        account_name = f"PUMA_SYNTHETIC_S{abs(seed)}"
        for pidx, p in enumerate(participants, start=1):
            items.append(
                {
                    "resource_id": f"contact_rec_{pidx:02d}",
                    "seed": seed,
                    "resource_type": "contact_record",
                    "execution_method": EXECUTION_METHOD_FARM_PROVISIONED,
                    "content_origin": resolved_origin,
                    "local_source": "",
                    "original_sha256": "",
                    "target_environment": serial,
                    "destination": f"content://com.android.contacts/raw_contacts#account_name={account_name}&persona={p.get('persona_id', pidx)}",
                    "method": "adb_content_insert",
                    "provisioned_at": "",
                    "verification_method": "adb_content_query",
                    "readback_sha256": "",
                    "media_index_status": "not_applicable",
                    "result": "skipped",
                    "removal_status": "not_applicable",
                    "error": "",
                    "persona_snapshot": {
                        "persona_id": p.get("persona_id", f"p_{pidx:02d}"),
                        "display_name": p.get("display_name", ""),
                        "phone_number": p.get("phone_number", ""),
                        "email": p.get("email", ""),
                    },
                }
            )

    return seed, resolved_origin, items, vcf_bytes, fallback_avi_bytes


def _build_manifest_envelope(
    *,
    seed: int,
    content_origin: str = "generated",
    target_info: dict[str, Any],
    resources: list[dict[str, Any]],
    dry_run: bool,
) -> dict[str, Any]:
    sanitised_resources = [
        {k: v for k, v in item.items() if k != "persona_snapshot"}
        for item in resources
    ]
    return {
        "schema_version": PROVISIONING_MANIFEST_SCHEMA,
        "seed": seed,
        "is_synthetic": True,
        "synthetic": True,
        "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
        "attribution_category": "provisioned_fixture",
        "execution_method": EXECUTION_METHOD_FARM_PROVISIONED,
        "content_origin": _resolve_content_origin(content_origin),
        "provisioning_is_forensic_extraction": False,
        "owner_package_caveat": OWNER_PACKAGE_CAVEAT,
        "layer_note": (
            "Controlled synthetic fixture provisioning on an explicitly disposable emulator. "
            "Provisioning is not forensic extraction and never conceals synthetic origin."
        ),
        "dry_run": dry_run,
        "target_environment": target_info,
        "created_at": _utc_now_iso(),
        "summary_counts": _summarise_resources(sanitised_resources),
        "media_index_summary": _summarise_media_index(sanitised_resources),
        "resources": sanitised_resources,
    }


def plan_provisioning(
    bundle_dir: str | Path,
    target: dict[str, Any] | None,
    *,
    include_videos: bool = True,
    include_vcf: bool = True,
    include_content_provider_contacts: bool = False,
    content_origin: str = "",
    allow_disposable_only: bool = True,
) -> dict[str, Any]:
    """Build a dry-run provisioning manifest without running any ADB command."""
    target_info = _assert_disposable_target(target, allow_disposable_only=allow_disposable_only)
    seed, resolved_origin, items, _, _ = _collect_bundle_plan(
        Path(bundle_dir),
        target_info,
        include_videos=include_videos,
        include_vcf=include_vcf,
        include_content_provider_contacts=include_content_provider_contacts,
        content_origin=content_origin,
    )
    return _build_manifest_envelope(
        seed=seed,
        content_origin=resolved_origin,
        target_info=target_info,
        resources=items,
        dry_run=True,
    )


def preview_provisioning_plan(
    bundle_dir: str | Path,
    target: dict[str, Any] | None,
    *,
    include_videos: bool = True,
    include_vcf: bool = True,
    include_content_provider_contacts: bool = False,
    use_tar_stream: bool = False,
    content_origin: str = "",
    allow_disposable_only: bool = True,
) -> dict[str, Any]:
    """Return a read-only practitioner summary of a planned provisioning transfer."""
    broot = Path(bundle_dir).resolve()
    plan = plan_provisioning(
        broot,
        target,
        include_videos=include_videos,
        include_vcf=include_vcf,
        include_content_provider_contacts=include_content_provider_contacts,
        content_origin=content_origin,
        allow_disposable_only=allow_disposable_only,
    )
    resources = plan["resources"]
    file_items = [r for r in resources if r["method"] == "adb_push"]
    dir_items = [r for r in resources if r["method"] == "adb_mkdir"]
    contact_items = [r for r in resources if r["method"] == "adb_content_insert"]
    total_bytes = 0
    for item in file_items:
        rel = str(item.get("local_source") or "")
        if rel:
            cand = (broot / Path(rel)).resolve()
            if broot in cand.parents and cand.is_file():
                total_bytes += cand.stat().st_size
    roots_used = sorted({ _matching_allowed_root(r["destination"]) for r in file_items + dir_items })
    serial = plan["target_environment"]["serial"]
    avd_name = plan["target_environment"].get("avd_name") or serial
    transfer_mode = "adb_tar_stream_with_push_fallback" if use_tar_stream else "adb_push"
    practitioner_summary = (
        f"Ready to stage {len(file_items)} file(s), {len(dir_items)} directorie(s), and "
        f"{len(contact_items)} contact record(s) ({plan['content_origin']}) onto disposable "
        f"emulator '{avd_name}' ({serial}) via {EXECUTION_METHOD_FARM_PROVISIONED} ({transfer_mode})."
    )
    return {
        "dry_run": True,
        "execution_method": EXECUTION_METHOD_FARM_PROVISIONED,
        "content_origin": plan["content_origin"],
        "transfer_mode": transfer_mode,
        "target_environment": plan["target_environment"],
        "total_resources": len(resources),
        "file_count": len(file_items),
        "directory_count": len(dir_items),
        "contact_record_count": len(contact_items),
        "total_bytes": total_bytes,
        "allowed_roots": list(ALLOWED_REMOTE_ROOTS),
        "destination_roots": roots_used,
        "owner_package_caveat": OWNER_PACKAGE_CAVEAT,
        "practitioner_summary": practitioner_summary,
        "plan": plan,
    }


def provision_studio_bundle(
    bundle_dir: str | Path,
    target: dict[str, Any] | None,
    *,
    adb_runner: AdbRunner | None = None,
    adb_path: str = "adb",
    tar_stream_runner: TarStreamRunner | None = None,
    use_tar_stream: bool = False,
    index_media: bool = True,
    api_level: int | None = None,
    content_origin: str = "",
    dry_run: bool = False,
    include_videos: bool = True,
    include_vcf: bool = True,
    include_content_provider_contacts: bool = False,
    allow_disposable_only: bool = True,
    manifest_out_path: str | Path | None = None,
    timeout_s: int = 60,
) -> dict[str, Any]:
    """Provision synthetic fixtures onto a disposable emulator with SHA-256 read-back."""
    target_info = _assert_disposable_target(target, allow_disposable_only=allow_disposable_only)
    broot = Path(bundle_dir).resolve()
    seed, resolved_origin, items, vcf_bytes, fallback_avi_bytes = _collect_bundle_plan(
        broot,
        target_info,
        include_videos=include_videos,
        include_vcf=include_vcf,
        include_content_provider_contacts=include_content_provider_contacts,
        content_origin=content_origin,
    )

    if dry_run:
        manifest = _build_manifest_envelope(
            seed=seed,
            content_origin=resolved_origin,
            target_info=target_info,
            resources=items,
            dry_run=True,
        )
    else:
        caller_supplied_adb_runner = adb_runner is not None
        runner = adb_runner or _default_adb_runner(adb_path, timeout_s)
        serial = target_info["serial"]

        with tempfile.TemporaryDirectory(prefix="puma_synth_prov_") as tmpdir:
            vcf_temp_path: Path | None = None
            if vcf_bytes is not None:
                vcf_temp_path = Path(tmpdir) / f"contacts_s{abs(seed)}.vcf"
                vcf_temp_path.write_bytes(vcf_bytes)
            fallback_avi_path: Path | None = None
            if fallback_avi_bytes is not None:
                fallback_avi_path = Path(tmpdir) / f"synth_s{abs(seed)}_vid_01.avi"
                fallback_avi_path.write_bytes(fallback_avi_bytes)

            def _resolve_local_for_item(item: dict[str, Any]) -> Path | None:
                if item["resource_type"] == "contacts_vcf":
                    return vcf_temp_path
                if item["resource_type"] == "video" and not item["local_source"]:
                    return fallback_avi_path
                local_path = (broot / Path(item["local_source"])).resolve()
                if broot not in local_path.parents or not local_path.is_file():
                    return None
                return local_path

            # 1. Create directories first so optional tar-stream extraction finds targets.
            for item in items:
                if item["method"] != "adb_mkdir":
                    continue
                safe_dir = _validate_safe_remote_path(item["destination"], allow_root=True)
                rc, _, err = runner(["-s", serial, "shell", "mkdir", "-p", safe_dir])
                item["provisioned_at"] = _utc_now_iso()
                if rc != 0:
                    item["result"] = "failed"
                    item["removal_status"] = "not_applicable"
                    item["error"] = (err or f"mkdir failed with rc={rc}").strip()
                    continue
                vrc, _, verr = runner(["-s", serial, "shell", "test", "-d", safe_dir])
                if vrc == 0:
                    item["result"] = "verified"
                    item["removal_status"] = "present"
                else:
                    item["result"] = "failed"
                    item["removal_status"] = "not_applicable"
                    item["error"] = (verr or "directory read-back check failed").strip()

            # 2. Push files via optional tar-stream batch helper or per-file adb push.
            push_items = [item for item in items if item["method"] == "adb_push"]
            tar_handled: set[str] = set()
            if use_tar_stream and len(push_items) >= 2:
                pairs: list[tuple[Path, str]] = []
                pair_items: list[dict[str, Any]] = []
                for item in push_items:
                    local_path = _resolve_local_for_item(item)
                    if local_path is None:
                        continue
                    pairs.append((local_path, _validate_safe_remote_path(item["destination"])))
                    pair_items.append(item)
                if pairs:
                    resolved_tar_runner = tar_stream_runner
                    if resolved_tar_runner is None and not caller_supplied_adb_runner:
                        resolved_tar_runner = _default_tar_stream_runner(adb_path, max(timeout_s, 120))
                    batch = push_batch_tar(
                        pairs,
                        target_info,
                        adb_runner=runner,
                        adb_path=adb_path,
                        tar_stream_runner=resolved_tar_runner,
                        allow_disposable_only=allow_disposable_only,
                        timeout_s=max(timeout_s, 120),
                    )
                    by_dest = {r["destination"]: r for r in batch["files"]}
                    now_ts = _utc_now_iso()
                    for item in pair_items:
                        res = by_dest.get(_validate_safe_remote_path(item["destination"]))
                        if not res:
                            continue
                        tar_handled.add(item["resource_id"])
                        item["provisioned_at"] = now_ts
                        item["transfer_method"] = res["transfer_method"]
                        item["readback_sha256"] = res["readback_sha256"]
                        item["result"] = res["result"]
                        item["error"] = res["error"]
                        item["removal_status"] = "present" if res["result"] in {"verified", "mismatch"} else "not_applicable"
                        if index_media and item["resource_type"] in {"photo", "video"} and item["removal_status"] == "present":
                            scan_info = scan_mediastore_file(
                                serial,
                                item["destination"],
                                runner=runner,
                                api_level=api_level,
                            )
                            item["media_index_status"] = scan_info["media_index_status"]
                            item["media_scan_method"] = scan_info["media_scan_method"]
                            item["media_row_id"] = scan_info["media_row_id"]
                            item["owner_package_name"] = scan_info["owner_package_name"]
                            item["owner_package_caveat"] = scan_info["owner_package_caveat"]

            for item in push_items:
                if item["resource_id"] in tar_handled:
                    continue
                safe_dest = _validate_safe_remote_path(item["destination"])
                local_path = _resolve_local_for_item(item)
                if local_path is None:
                    if item["resource_type"] == "contacts_vcf" or (item["resource_type"] == "video" and not item["local_source"]):
                        item["result"] = "skipped"
                    else:
                        item["result"] = "failed"
                        item["error"] = f"Local fixture missing: {item['local_source']}"
                    continue
                rc, _, err = runner(["-s", serial, "push", str(local_path), safe_dest])
                item["provisioned_at"] = _utc_now_iso()
                if rc != 0:
                    item["result"] = "failed"
                    item["removal_status"] = "not_applicable"
                    item["error"] = (err or f"adb push failed with rc={rc}").strip()
                    continue
                item["removal_status"] = "present"
                hrc, hout, herr = runner(["-s", serial, "shell", "sha256sum", safe_dest])
                if hrc != 0:
                    item["result"] = "failed"
                    item["error"] = (herr or f"sha256sum read-back failed with rc={hrc}").strip()
                    continue
                readback_sha = _parse_sha256sum_output(hout)
                item["readback_sha256"] = readback_sha
                if not readback_sha:
                    item["result"] = "failed"
                    item["error"] = f"Could not parse SHA-256 from read-back output: {hout!r}"
                elif readback_sha == item["original_sha256"].lower():
                    item["result"] = "verified"
                else:
                    item["result"] = "mismatch"
                    item["error"] = (
                        f"SHA-256 mismatch: expected {item['original_sha256']}, read back {readback_sha}"
                    )
                if index_media and item["resource_type"] in {"photo", "video"}:
                    scan_info = scan_mediastore_file(
                        serial,
                        safe_dest,
                        runner=runner,
                        api_level=api_level,
                    )
                    item["media_index_status"] = scan_info["media_index_status"]
                    item["media_scan_method"] = scan_info["media_scan_method"]
                    item["media_row_id"] = scan_info["media_row_id"]
                    item["owner_package_name"] = scan_info["owner_package_name"]
                    item["owner_package_caveat"] = scan_info["owner_package_caveat"]

            # 3. Insert synthetic contacts with Android 15 empty-stdout pre/post _id diff.
            for item in items:
                if item["method"] != "adb_content_insert":
                    continue
                snap = item.get("persona_snapshot") or {}
                account_name = f"PUMA_SYNTHETIC_S{abs(seed)}"
                pre_ok, pre_ids, _, pre_err = _query_raw_contact_ids(serial, account_name, runner)
                raw_cmd, _ = _build_content_insert_commands(serial, snap, seed=seed)
                rc, out, err = runner(raw_cmd)
                item["provisioned_at"] = _utc_now_iso()
                if rc != 0:
                    item["result"] = "failed"
                    item["removal_status"] = "not_applicable"
                    item["error"] = (err or f"raw_contacts insert failed with rc={rc}").strip()
                    continue
                resolved_raw_id = ""
                id_source = ""
                m_id = re.search(r"raw_contacts/(\d+)", out or "")
                if m_id:
                    resolved_raw_id = m_id.group(1)
                    id_source = "insert_stdout"
                else:
                    if not pre_ok:
                        item["result"] = "failed"
                        item["removal_status"] = "unknown"
                        item["error"] = (
                            "raw_contacts insert returned empty stdout and baseline _id query failed "
                            f"({(pre_err or 'query error').strip()}); refusing to guess _id=1."
                        )
                        continue
                    post_ok, post_ids, _, post_err = _query_raw_contact_ids(serial, account_name, runner)
                    if not post_ok:
                        item["result"] = "failed"
                        item["removal_status"] = "unknown"
                        item["error"] = (
                            "raw_contacts insert returned empty stdout and post-insert _id query failed "
                            f"({(post_err or 'query error').strip()}); refusing to guess _id=1."
                        )
                        continue
                    new_ids = sorted(post_ids - pre_ids, key=int)
                    if len(new_ids) != 1:
                        item["result"] = "failed"
                        item["removal_status"] = "unknown" if new_ids else "not_applicable"
                        if not new_ids:
                            item["error"] = (
                                "raw_contacts insert returned empty stdout and no new _id appeared in "
                                "pre/post query diff; refusing to guess _id=1."
                            )
                        else:
                            item["error"] = (
                                f"Ambiguous raw_contacts insert: multiple new _ids appeared ({new_ids}); "
                                "refusing to guess."
                            )
                        continue
                    resolved_raw_id = new_ids[0]
                    id_source = "pre_post_diff"

                item["raw_contact_id"] = resolved_raw_id
                item["raw_contact_id_source"] = id_source
                _, data_cmds = _build_content_insert_commands(
                    serial,
                    snap,
                    seed=seed,
                    raw_contact_id=resolved_raw_id,
                )
                failed_err = ""
                for cmd in data_cmds:
                    drc, _, derr = runner(cmd)
                    if drc != 0:
                        failed_err = (derr or f"contacts data insert failed with rc={drc}").strip()
                        break
                if failed_err:
                    item["result"] = "failed"
                    item["removal_status"] = "present"
                    item["error"] = failed_err
                    continue
                item["removal_status"] = "present"
                q_ok, q_ids, qout, qerr = _query_raw_contact_ids(serial, account_name, runner)
                if q_ok and account_name in (qout or "") and (not q_ids or resolved_raw_id in q_ids):
                    item["result"] = "verified"
                    item["readback_sha256"] = _sha256_bytes(qout.encode("utf-8"))
                else:
                    item["result"] = "failed"
                    item["error"] = (qerr or "content query read-back did not confirm inserted contact").strip()

        manifest = _build_manifest_envelope(
            seed=seed,
            content_origin=resolved_origin,
            target_info=target_info,
            resources=items,
            dry_run=False,
        )

    if manifest_out_path is not None:
        out_p = Path(manifest_out_path).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")

    return manifest


def verify_provisioned_resources(
    manifest: dict[str, Any],
    *,
    adb_runner: AdbRunner | None = None,
    adb_path: str = "adb",
    index_media: bool = False,
    api_level: int | None = None,
    allow_disposable_only: bool = True,
    timeout_s: int = 60,
) -> dict[str, Any]:
    """Re-verify SHA-256 read-back hashes for all file resources in a provisioning manifest."""
    if not isinstance(manifest, dict):
        raise ValueError("manifest must be a JSON object")
    target_info = _assert_disposable_target(manifest.get("target_environment"), allow_disposable_only=allow_disposable_only)
    runner = adb_runner or _default_adb_runner(adb_path, timeout_s)
    serial = target_info["serial"]

    updated = copy.deepcopy(manifest)
    for item in updated.get("resources", []):
        if item.get("method") == "adb_push":
            safe_dest = _validate_safe_remote_path(str(item.get("destination") or ""))
            hrc, hout, herr = runner(["-s", serial, "shell", "sha256sum", safe_dest])
            if hrc != 0:
                item["result"] = "failed"
                item["error"] = (herr or f"sha256sum failed with rc={hrc}").strip()
                continue
            readback = _parse_sha256sum_output(hout)
            item["readback_sha256"] = readback
            expected = str(item.get("original_sha256") or "").lower()
            if readback and readback == expected:
                item["result"] = "verified"
                item["error"] = ""
            elif readback:
                item["result"] = "mismatch"
                item["error"] = f"SHA-256 mismatch: expected {expected}, read back {readback}"
            else:
                item["result"] = "failed"
                item["error"] = f"Could not parse SHA-256 from output: {hout!r}"
            if index_media and item.get("resource_type") in {"photo", "video"}:
                scan_info = scan_mediastore_file(
                    serial,
                    safe_dest,
                    runner=runner,
                    api_level=api_level,
                )
                item["media_index_status"] = scan_info["media_index_status"]
                item["media_scan_method"] = scan_info["media_scan_method"]
                item["media_row_id"] = scan_info["media_row_id"]
                item["owner_package_name"] = scan_info["owner_package_name"]
                item["owner_package_caveat"] = scan_info["owner_package_caveat"]
        elif item.get("method") == "adb_mkdir":
            safe_dir = _validate_safe_remote_path(str(item.get("destination") or ""), allow_root=True)
            vrc, _, verr = runner(["-s", serial, "shell", "test", "-d", safe_dir])
            item["result"] = "verified" if vrc == 0 else "failed"
            item["error"] = "" if vrc == 0 else (verr or "directory missing").strip()

    updated["summary_counts"] = _summarise_resources(updated.get("resources", []))
    updated["media_index_summary"] = _summarise_media_index(updated.get("resources", []))
    return updated


def verify_transfer(
    manifest: dict[str, Any],
    *,
    adb_runner: AdbRunner | None = None,
    adb_path: str = "adb",
    api_level: int | None = None,
    check_mediastore: bool = True,
    allow_disposable_only: bool = True,
    timeout_s: int = 60,
) -> dict[str, Any]:
    """Verify staged file integrity and optional MediaStore indexing status."""
    checked = verify_provisioned_resources(
        manifest,
        adb_runner=adb_runner,
        adb_path=adb_path,
        index_media=check_mediastore,
        api_level=api_level,
        allow_disposable_only=allow_disposable_only,
        timeout_s=timeout_s,
    )
    counts = checked["summary_counts"]
    media_counts = checked.get("media_index_summary") or {}
    transfer_verified = (
        counts["failed"] == 0
        and counts["mismatch"] == 0
        and counts["verified"] >= sum(1 for r in checked.get("resources", []) if r.get("method") in {"adb_push", "adb_mkdir"})
    )
    return {
        "transfer_verified": transfer_verified,
        "execution_method": checked.get("execution_method") or EXECUTION_METHOD_FARM_PROVISIONED,
        "content_origin": _resolve_content_origin("", checked),
        "verified_count": counts["verified"],
        "mismatch_count": counts["mismatch"],
        "failed_count": counts["failed"],
        "media_index_summary": media_counts,
        "owner_package_caveat": OWNER_PACKAGE_CAVEAT,
        "checked_at": _utc_now_iso(),
        "practitioner_summary": (
            f"Verified {counts['verified']} resource(s) with {counts['mismatch']} mismatch(es) and "
            f"{counts['failed']} failure(s). MediaStore verified: {media_counts.get('indexed_verified', 0)}."
        ),
        "manifest": checked,
    }


def verify_app_visibility(
    manifest: dict[str, Any],
    *,
    app_package: str = "",
    observed_in_app_db: bool = False,
    observation_evidence: str = "",
    adb_runner: AdbRunner | None = None,
    adb_path: str = "adb",
    probe_mediastore: bool = True,
    allow_disposable_only: bool = True,
    timeout_s: int = 60,
) -> dict[str, Any]:
    """Report honest MediaStore and app-internal visibility status without over-claiming.

    App-internal database visibility is never reported as ``observed`` unless the caller
    provides both ``observed_in_app_db=True`` and non-empty ``observation_evidence``.
    """
    if not isinstance(manifest, dict):
        raise ValueError("manifest must be a JSON object")
    target_info = _assert_disposable_target(manifest.get("target_environment"), allow_disposable_only=allow_disposable_only)
    serial = target_info["serial"]
    media_items = [
        r for r in manifest.get("resources", [])
        if r.get("method") == "adb_push" and r.get("resource_type") in {"photo", "video"}
    ]
    runner = (adb_runner or _default_adb_runner(adb_path, timeout_s)) if probe_mediastore else None
    item_reports: list[dict[str, Any]] = []
    visible_count = 0
    for item in media_items:
        safe_dest = _validate_safe_remote_path(str(item.get("destination") or ""), allow_root=False)
        status = str(item.get("media_index_status") or "unverified")
        owner_pkg = str(item.get("owner_package_name") or "")
        row_id = str(item.get("media_row_id") or "")
        if runner is not None:
            q_ok, rows, _ = _query_mediastore_rows(serial, safe_dest, runner=runner)
            if q_ok and rows:
                row_id = rows[0]["row_id"]
                owner_pkg = rows[0]["owner_package_name"]
                status = "indexed_verified" if rows[0]["is_pending"] == "0" else (
                    "indexed_pending" if rows[0]["is_pending"] == "1" else "unverified"
                )
            elif q_ok:
                status = "unverified"
        if status == "indexed_verified":
            visible_count += 1
        item_reports.append(
            {
                "resource_id": item.get("resource_id", ""),
                "destination": safe_dest,
                "media_index_status": status,
                "media_row_id": row_id,
                "owner_package_name": owner_pkg,
            }
        )

    evidence_text = str(observation_evidence or "").strip()
    app_db_observed = bool(observed_in_app_db and evidence_text)
    app_db_visibility = "observed" if app_db_observed else "not_observed"
    if not media_items:
        mediastore_status = "not_applicable"
    elif visible_count == len(media_items):
        mediastore_status = "indexed_verified"
    elif visible_count > 0:
        mediastore_status = "partial"
    else:
        mediastore_status = "unverified"

    honesty_note = (
        f"App-internal DB visibility observed for '{app_package or 'unspecified'}' with evidence: {evidence_text}"
        if app_db_observed
        else (
            "App-internal database visibility was not observed; filesystem transfer and MediaStore indexing "
            "do not prove that the target app has imported or displayed the fixture."
        )
    )
    return {
        "app_package": str(app_package or "").strip(),
        "execution_method": manifest.get("execution_method") or EXECUTION_METHOD_FARM_PROVISIONED,
        "content_origin": _resolve_content_origin("", manifest),
        "mediastore_visible_count": visible_count,
        "mediastore_total_media": len(media_items),
        "mediastore_status": mediastore_status,
        "app_db_visibility": app_db_visibility,
        "observation_evidence": evidence_text if app_db_observed else "",
        "owner_package_caveat": OWNER_PACKAGE_CAVEAT,
        "honesty_note": honesty_note,
        "checked_at": _utc_now_iso(),
        "items": item_reports,
    }


def remove_provisioned_resources(
    manifest: dict[str, Any],
    *,
    adb_runner: AdbRunner | None = None,
    adb_path: str = "adb",
    api_level: int | None = None,
    dry_run: bool = False,
    allow_disposable_only: bool = True,
    manifest_out_path: str | Path | None = None,
    timeout_s: int = 60,
) -> dict[str, Any]:
    """Remove only manifested synthetic fixtures strictly inside ``PUMA_SYNTHETIC``.

    Validates every path upfront before issuing any delete command so a tampered
    manifest cannot touch files outside ``PUMA_SYNTHETIC`` even partially.
    After deletion, reconciles MediaStore and reports actual ``removed_count``,
    fresh ``removed_at``, ``orphan_mediastore_rows``, and ``removal_verified``.
    """
    if not isinstance(manifest, dict):
        raise ValueError("manifest must be a JSON object")
    target_info = _assert_disposable_target(manifest.get("target_environment"), allow_disposable_only=allow_disposable_only)
    updated = copy.deepcopy(manifest)
    resources = list(updated.get("resources", []))

    # Upfront full-manifest safety validation before any device mutation.
    for item in resources:
        method = item.get("method")
        dest = str(item.get("destination") or "")
        if method == "adb_push":
            _validate_safe_remote_path(dest, allow_root=False)
        elif method == "adb_mkdir":
            _validate_safe_remote_path(dest, allow_root=True)
        elif method == "adb_content_insert":
            if not dest.startswith("content://com.android.contacts/raw_contacts#account_name=PUMA_SYNTHETIC_S"):
                raise ProvisioningSafetyError(
                    f"Refusing contact removal for untagged destination: {dest!r}"
                )
        else:
            raise ProvisioningSafetyError(f"Unknown provisioning method in manifest: {method!r}")

    if dry_run:
        updated["removed_count"] = 0
        updated["removal_failed_count"] = 0
        updated["orphan_mediastore_rows"] = 0
        updated["orphan_mediastore_file_rows"] = 0
        updated["orphan_mediastore_dir_rows"] = 0
        updated["orphan_mediastore_details"] = []
        updated["removal_verified"] = False
        return updated

    runner = adb_runner or _default_adb_runner(adb_path, timeout_s)
    serial = target_info["serial"]
    removed_count = 0
    removal_failed_count = 0
    orphan_mediastore_rows = 0
    orphan_mediastore_file_rows = 0
    orphan_mediastore_dir_rows = 0
    orphan_mediastore_details: list[dict[str, Any]] = []

    # 1. Remove files first and reconcile MediaStore rows for media resources.
    for item in resources:
        if item.get("method") != "adb_push":
            continue
        safe_dest = _validate_safe_remote_path(str(item["destination"]), allow_root=False)
        rc, _, err = runner(["-s", serial, "shell", "rm", "-f", safe_dest])
        if rc == 0:
            item["removal_status"] = "removed"
            item["removed_at"] = _utc_now_iso()
            item["error"] = ""
            removed_count += 1
            should_check_media = (
                item.get("resource_type") in {"photo", "video"}
                or item.get("media_index_status") in {"indexed_verified", "indexed_pending"}
            )
            if should_check_media:
                scan_info = scan_mediastore_file(
                    serial,
                    safe_dest,
                    runner=runner,
                    api_level=api_level,
                )
                q_ok, remaining_rows, _ = _query_mediastore_rows(serial, safe_dest, runner=runner)
                if remaining_rows:
                    _delete_mediastore_rows(serial, safe_dest, remaining_rows, runner=runner)
                    q_ok, remaining_rows, _ = _query_mediastore_rows(serial, safe_dest, runner=runner)
                orphan_count = len(remaining_rows) if (q_ok or remaining_rows) else 0
                item["orphan_mediastore_rows"] = orphan_count
                item["media_index_status"] = "unverified" if orphan_count else "not_applicable"
                item["media_scan_method"] = scan_info["media_scan_method"]
                if orphan_count > 0:
                    orphan_mediastore_file_rows += orphan_count
                    orphan_mediastore_rows += orphan_count
                    orphan_mediastore_details.append(
                        {
                            "kind": "file",
                            "resource_id": item.get("resource_id", ""),
                            "destination": safe_dest,
                            "orphan_rows": orphan_count,
                            "rows": remaining_rows,
                        }
                    )
        else:
            item["removal_status"] = "removal_failed"
            item["error"] = (err or f"rm failed with rc={rc}").strip()
            removal_failed_count += 1

    # 2. Remove explicitly tagged synthetic contacts-provider entries once per seed.
    contact_items = [r for r in resources if r.get("method") == "adb_content_insert"]
    if contact_items:
        seed = int(updated["seed"])
        account_name = f"PUMA_SYNTHETIC_S{abs(seed)}"
        where_clause = shlex.quote(
            f"account_type='{SYNTHETIC_ACCOUNT_TYPE}' AND account_name='{account_name}'"
        )

        def _content_delete_failed(d_rc: int, d_out: str, d_err: str) -> bool:
            text = f"{d_out}\n{d_err}".strip().lower()
            return d_rc != 0 or "exception" in text or "error while accessing provider" in text

        syncadapter_uri = "content://com.android.contacts/raw_contacts?caller_is_syncadapter=true"
        fallback_uri = "content://com.android.contacts/raw_contacts"
        rc, out, err = runner(
            [
                "-s", serial, "shell", "content", "delete",
                "--uri", syncadapter_uri,
                "--where", where_clause,
            ]
        )
        contact_delete_method = "content_delete_syncadapter"
        if _content_delete_failed(rc, out, err):
            fb_rc, fb_out, fb_err = runner(
                [
                    "-s", serial, "shell", "content", "delete",
                    "--uri", fallback_uri,
                    "--where", where_clause,
                ]
            )
            if not _content_delete_failed(fb_rc, fb_out, fb_err):
                rc, out, err = 0, fb_out, fb_err
                contact_delete_method = "content_delete_fallback"
            else:
                rc = fb_rc or rc or 1
                err = "; ".join(
                    part for part in ((err or out).strip(), (fb_err or fb_out).strip()) if part
                )
        else:
            rc = 0
        contact_removed_at = _utc_now_iso()
        for item in contact_items:
            item["contact_delete_method"] = contact_delete_method
            if rc == 0:
                item["removal_status"] = "removed"
                item["removed_at"] = contact_removed_at
                item["error"] = ""
                removed_count += 1
            else:
                item["removal_status"] = "removal_failed"
                item["error"] = (err or f"content delete failed with rc={rc}").strip()
                removal_failed_count += 1

    # 3. Remove empty PUMA_SYNTHETIC directories deepest-first and reconcile MediaStore directory rows.
    dir_items = sorted(
        [r for r in resources if r.get("method") == "adb_mkdir"],
        key=lambda r: len(str(r["destination"])),
        reverse=True,
    )
    for item in dir_items:
        safe_dir = _validate_safe_remote_path(str(item["destination"]), allow_root=True)
        rc, _, err = runner(["-s", serial, "shell", "rmdir", safe_dir])
        if rc == 0:
            item["removal_status"] = "removed"
            item["removed_at"] = _utc_now_iso()
            item["error"] = ""
            removed_count += 1
            dir_q_ok, remaining_dir_rows, _ = _query_mediastore_rows(
                serial,
                safe_dir,
                runner=runner,
                allow_root=True,
            )
            if remaining_dir_rows:
                _delete_mediastore_rows(
                    serial,
                    safe_dir,
                    remaining_dir_rows,
                    runner=runner,
                    allow_root=True,
                )
                dir_q_ok, remaining_dir_rows, _ = _query_mediastore_rows(
                    serial,
                    safe_dir,
                    runner=runner,
                    allow_root=True,
                )
            dir_orphan_count = len(remaining_dir_rows) if (dir_q_ok or remaining_dir_rows) else 0
            item["orphan_mediastore_rows"] = dir_orphan_count
            if dir_orphan_count > 0:
                orphan_mediastore_dir_rows += dir_orphan_count
                orphan_mediastore_rows += dir_orphan_count
                orphan_mediastore_details.append(
                    {
                        "kind": "directory",
                        "resource_id": item.get("resource_id", ""),
                        "destination": safe_dir,
                        "orphan_rows": dir_orphan_count,
                        "rows": remaining_dir_rows,
                    }
                )
        else:
            item["removal_status"] = "removal_failed"
            item["error"] = (err or f"rmdir failed with rc={rc}").strip()
            removal_failed_count += 1

    updated["removed_count"] = removed_count
    updated["removal_failed_count"] = removal_failed_count
    updated["removed_at"] = _utc_now_iso()
    updated["orphan_mediastore_rows"] = orphan_mediastore_rows
    updated["orphan_mediastore_file_rows"] = orphan_mediastore_file_rows
    updated["orphan_mediastore_dir_rows"] = orphan_mediastore_dir_rows
    updated["orphan_mediastore_details"] = orphan_mediastore_details
    updated["removal_verified"] = bool(removal_failed_count == 0 and orphan_mediastore_rows == 0)
    updated["summary_counts"] = _summarise_resources(resources)
    updated["media_index_summary"] = _summarise_media_index(resources)
    if manifest_out_path is not None:
        out_p = Path(manifest_out_path).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(updated, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")

    return updated
