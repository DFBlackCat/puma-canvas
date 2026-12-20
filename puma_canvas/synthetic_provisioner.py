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
import json
import posixpath
import re
import shlex
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

OPENLY_SYNTHETIC_TAG = "OPENLY_SYNTHETIC"
PROVISIONING_MANIFEST_SCHEMA = "puma-synthetic-provisioning-v1"
PROVISIONING_MANIFEST_FILENAME = "provisioning_manifest.json"
SYNTHETIC_ACCOUNT_TYPE = "example.puma.synthetic"

REMOTE_PICTURES_ROOT = "/sdcard/Pictures/PUMA_SYNTHETIC"
REMOTE_DOCUMENTS_ROOT = "/sdcard/Documents/PUMA_SYNTHETIC"
REMOTE_MOVIES_ROOT = "/sdcard/Movies/PUMA_SYNTHETIC"
ALLOWED_REMOTE_ROOTS: tuple[str, ...] = (
    REMOTE_PICTURES_ROOT,
    REMOTE_DOCUMENTS_ROOT,
    REMOTE_MOVIES_ROOT,
)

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

AdbRunner = Callable[[list[str]], tuple[int, str, str]]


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
    if normalised != remote_path.rstrip("/") and not (allow_root and remote_path in ALLOWED_REMOTE_ROOTS):
        if normalised != remote_path:
            raise ProvisioningSafetyError(f"Non-canonical remote path rejected: {remote_path!r}")

    for root in ALLOWED_REMOTE_ROOTS:
        if allow_root and normalised == root:
            return normalised
        if normalised.startswith(root + "/"):
            return normalised

    raise ProvisioningSafetyError(
        f"Refusing remote path {remote_path!r}: outside allowed PUMA_SYNTHETIC directories."
    )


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
    rid = str(raw_contact_id) if raw_contact_id is not None else "1"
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
) -> tuple[int, list[dict[str, Any]], bytes | None, bytes | None]:
    root = bundle_dir.resolve()
    manifest_path = root / "synthetic_ground_truth_manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"synthetic_ground_truth_manifest.json not found in {root}")
    gt_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if gt_manifest.get("is_synthetic") is not True:
        raise ProvisioningSafetyError("Refusing to provision a bundle without explicit is_synthetic: true.")
    seed = int(gt_manifest["seed"])
    serial = target_info["serial"]

    items: list[dict[str, Any]] = []

    def _add_dir(rid: str, remote_dir: str) -> None:
        safe_dir = _validate_safe_remote_path(remote_dir, allow_root=True)
        items.append(
            {
                "resource_id": rid,
                "seed": seed,
                "resource_type": "directory",
                "local_source": "",
                "original_sha256": "",
                "target_environment": serial,
                "destination": safe_dir,
                "method": "adb_mkdir",
                "provisioned_at": "",
                "verification_method": "adb_test_d",
                "readback_sha256": "",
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
                "local_source": rel_src,
                "original_sha256": sha256,
                "target_environment": serial,
                "destination": safe_dest,
                "method": "adb_push",
                "provisioned_at": "",
                "verification_method": "adb_sha256sum_readback",
                "readback_sha256": "",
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
                    "local_source": "",
                    "original_sha256": "",
                    "target_environment": serial,
                    "destination": f"content://com.android.contacts/raw_contacts#account_name={account_name}&persona={p.get('persona_id', pidx)}",
                    "method": "adb_content_insert",
                    "provisioned_at": "",
                    "verification_method": "adb_content_query",
                    "readback_sha256": "",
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

    return seed, items, vcf_bytes, fallback_avi_bytes


def _build_manifest_envelope(
    *,
    seed: int,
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
        "provisioning_is_forensic_extraction": False,
        "layer_note": (
            "Controlled synthetic fixture provisioning on an explicitly disposable emulator. "
            "Provisioning is not forensic extraction and never conceals synthetic origin."
        ),
        "dry_run": dry_run,
        "target_environment": target_info,
        "created_at": _utc_now_iso(),
        "summary_counts": _summarise_resources(sanitised_resources),
        "resources": sanitised_resources,
    }


def plan_provisioning(
    bundle_dir: str | Path,
    target: dict[str, Any] | None,
    *,
    include_videos: bool = True,
    include_vcf: bool = True,
    include_content_provider_contacts: bool = False,
    allow_disposable_only: bool = True,
) -> dict[str, Any]:
    """Build a dry-run provisioning manifest without running any ADB command."""
    target_info = _assert_disposable_target(target, allow_disposable_only=allow_disposable_only)
    seed, items, _, _ = _collect_bundle_plan(
        Path(bundle_dir),
        target_info,
        include_videos=include_videos,
        include_vcf=include_vcf,
        include_content_provider_contacts=include_content_provider_contacts,
    )
    return _build_manifest_envelope(seed=seed, target_info=target_info, resources=items, dry_run=True)


def provision_studio_bundle(
    bundle_dir: str | Path,
    target: dict[str, Any] | None,
    *,
    adb_runner: AdbRunner | None = None,
    adb_path: str = "adb",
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
    seed, items, vcf_bytes, fallback_avi_bytes = _collect_bundle_plan(
        broot,
        target_info,
        include_videos=include_videos,
        include_vcf=include_vcf,
        include_content_provider_contacts=include_content_provider_contacts,
    )

    if dry_run:
        manifest = _build_manifest_envelope(seed=seed, target_info=target_info, resources=items, dry_run=True)
    else:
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

            for item in items:
                method = item["method"]
                dest = item["destination"]
                if method == "adb_mkdir":
                    safe_dir = _validate_safe_remote_path(dest, allow_root=True)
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

                elif method == "adb_push":
                    safe_dest = _validate_safe_remote_path(dest)
                    if item["resource_type"] == "contacts_vcf":
                        if vcf_temp_path is None:
                            item["result"] = "skipped"
                            continue
                        local_path = vcf_temp_path
                    elif item["resource_type"] == "video" and not item["local_source"]:
                        if fallback_avi_path is None:
                            item["result"] = "skipped"
                            continue
                        local_path = fallback_avi_path
                    else:
                        local_path = (broot / Path(item["local_source"])).resolve()
                        if broot not in local_path.parents or not local_path.is_file():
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

                elif method == "adb_content_insert":
                    snap = item.get("persona_snapshot") or {}
                    raw_cmd, data_cmds = _build_content_insert_commands(serial, snap, seed=seed)
                    rc, out, err = runner(raw_cmd)
                    item["provisioned_at"] = _utc_now_iso()
                    if rc != 0:
                        item["result"] = "failed"
                        item["removal_status"] = "not_applicable"
                        item["error"] = (err or f"raw_contacts insert failed with rc={rc}").strip()
                        continue
                    m_id = re.search(r"raw_contacts/(\d+)", out or "")
                    if m_id:
                        _, data_cmds = _build_content_insert_commands(
                            serial, snap, seed=seed, raw_contact_id=m_id.group(1)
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
                    account_name = f"PUMA_SYNTHETIC_S{abs(seed)}"
                    qrc, qout, qerr = runner(
                        [
                            "-s", serial, "shell", "content", "query",
                            "--uri", "content://com.android.contacts/raw_contacts",
                            "--projection", "_id:account_name",
                            "--where", shlex.quote(
                                f"account_type='{SYNTHETIC_ACCOUNT_TYPE}' AND account_name='{account_name}'"
                            ),
                        ]
                    )
                    if qrc == 0 and account_name in (qout or ""):
                        item["result"] = "verified"
                        item["readback_sha256"] = _sha256_bytes(qout.encode("utf-8"))
                    else:
                        item["result"] = "failed"
                        item["error"] = (qerr or "content query read-back did not confirm inserted contact").strip()

        manifest = _build_manifest_envelope(seed=seed, target_info=target_info, resources=items, dry_run=False)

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
        elif item.get("method") == "adb_mkdir":
            safe_dir = _validate_safe_remote_path(str(item.get("destination") or ""), allow_root=True)
            vrc, _, verr = runner(["-s", serial, "shell", "test", "-d", safe_dir])
            item["result"] = "verified" if vrc == 0 else "failed"
            item["error"] = "" if vrc == 0 else (verr or "directory missing").strip()

    updated["summary_counts"] = _summarise_resources(updated.get("resources", []))
    return updated


def remove_provisioned_resources(
    manifest: dict[str, Any],
    *,
    adb_runner: AdbRunner | None = None,
    adb_path: str = "adb",
    dry_run: bool = False,
    allow_disposable_only: bool = True,
    manifest_out_path: str | Path | None = None,
    timeout_s: int = 60,
) -> dict[str, Any]:
    """Remove only manifested synthetic fixtures strictly inside ``PUMA_SYNTHETIC``.

    Validates every path upfront before issuing any delete command so a tampered
    manifest cannot touch files outside ``PUMA_SYNTHETIC`` even partially.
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
        return updated

    runner = adb_runner or _default_adb_runner(adb_path, timeout_s)
    serial = target_info["serial"]

    # 1. Remove files first.
    for item in resources:
        if item.get("method") != "adb_push":
            continue
        safe_dest = _validate_safe_remote_path(str(item["destination"]), allow_root=False)
        rc, _, err = runner(["-s", serial, "shell", "rm", "-f", safe_dest])
        if rc == 0:
            item["removal_status"] = "removed"
            item["error"] = ""
        else:
            item["removal_status"] = "removal_failed"
            item["error"] = (err or f"rm failed with rc={rc}").strip()

    # 2. Remove explicitly tagged synthetic contacts-provider entries once per seed.
    contact_items = [r for r in resources if r.get("method") == "adb_content_insert"]
    if contact_items:
        seed = int(updated["seed"])
        account_name = f"PUMA_SYNTHETIC_S{abs(seed)}"
        rc, _, err = runner(
            [
                "-s", serial, "shell", "content", "delete",
                "--uri", "content://com.android.contacts/raw_contacts",
                "--where", shlex.quote(
                    f"account_type='{SYNTHETIC_ACCOUNT_TYPE}' AND account_name='{account_name}'"
                ),
            ]
        )
        for item in contact_items:
            if rc == 0:
                item["removal_status"] = "removed"
                item["error"] = ""
            else:
                item["removal_status"] = "removal_failed"
                item["error"] = (err or f"content delete failed with rc={rc}").strip()

    # 3. Remove empty PUMA_SYNTHETIC directories deepest-first.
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
            item["error"] = ""
        else:
            item["removal_status"] = "removal_failed"
            item["error"] = (err or f"rmdir failed with rc={rc}").strip()

    updated["summary_counts"] = _summarise_resources(resources)
    if manifest_out_path is not None:
        out_p = Path(manifest_out_path).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(updated, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")

    return updated
