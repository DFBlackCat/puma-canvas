"""PUMA Quest v3 Interoperability & Compatibility Negotiation for PUMA Canvas.

Aligns strictly with the published PUMA Quest v3 schemas without introducing a
second incompatible ground-truth format:
  - hybrid-gt-v1 (rev 1.0 / 1.1, OpenVAL-compatible)
  - quest-bridge-v2
  - quest-candidate-action-v02
  - quest-replay-plan-v1
  - known-data-logger (KDL) schema v4
  - puma-blueprint-v1 (PUMABP1:)

Strictly read-only toward Quest; refuses tampered digests, broken hash chains,
and incompatible major schema versions.
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import json
import re
from datetime import datetime, timezone
from typing import Any

import blueprints as bp_mod
import farm_domain

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

CANVAS_INTEROP_CAPABILITIES: dict[str, Any] = {
    "product": "puma-canvas",
    "interop_protocol": "puma-ecosystem-interop-v1",
    "supported_schemas": {
        "hybrid-gt-v1": {"major": 1, "min_minor": 0, "max_minor": 1},
        "quest-bridge-v2": {"major": 2, "min_minor": 0, "max_minor": 0},
        "quest-candidate-action-v02": {"major": 0, "min_minor": 2, "max_minor": 2},
        "quest-replay-plan-v1": {"major": 1, "min_minor": 0, "max_minor": 0},
        "known-data-logger": {"major": 4, "min_minor": 0, "max_minor": 0},
        "puma-blueprint-v1": {"major": 1, "min_minor": 0, "max_minor": 0},
    },
    "supported_surfaces": [
        "quest_datasets",
        "synthetic_personas",
        "signed_execution_receipts",
        "codegen_candidate_actions",
        "portable_blueprints",
        "device_metadata",
        "research_missions",
        "hybrid_ground_truth_manifests",
        "observed_outcomes",
    ],
}


def _canonical_sha256(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def negotiate_compatibility(peer_capabilities: dict[str, Any]) -> dict[str, Any]:
    """Negotiate schema and surface compatibility between Canvas and a Quest v3 peer.

    Fails closed when a requested schema has an incompatible major version;
    tolerates newer minor versions with an explicit forward-compatibility warning.
    """
    if not isinstance(peer_capabilities, dict):
        raise ValueError("Peer capabilities payload must be a JSON object.")
    peer_schemas = peer_capabilities.get("supported_schemas")
    if not isinstance(peer_schemas, dict) or not peer_schemas:
        raise ValueError("Peer capabilities must declare a non-empty 'supported_schemas' map.")

    agreed: dict[str, dict[str, Any]] = {}
    incompatible: list[dict[str, Any]] = []
    warnings: list[str] = []

    for schema_name, peer_spec in peer_schemas.items():
        local_spec = CANVAS_INTEROP_CAPABILITIES["supported_schemas"].get(schema_name)
        if not local_spec:
            warnings.append(f"Unknown peer schema '{schema_name}' ignored.")
            continue
        p_major = int((peer_spec or {}).get("major", -1))
        p_minor = int((peer_spec or {}).get("minor", (peer_spec or {}).get("max_minor", 0)))
        if p_major != local_spec["major"]:
            incompatible.append({
                "schema": schema_name,
                "local_major": local_spec["major"],
                "peer_major": p_major,
                "reason": "major_version_mismatch",
            })
            continue
        if p_minor > local_spec["max_minor"]:
            warnings.append(
                f"Schema '{schema_name}' peer minor {p_minor} > local max {local_spec['max_minor']}; "
                "unknown extension fields will be preserved without interpretation."
            )
        agreed[schema_name] = {
            "major": local_spec["major"],
            "negotiated_minor": min(p_minor, local_spec["max_minor"]),
        }

    peer_surfaces = set(peer_capabilities.get("supported_surfaces") or [])
    local_surfaces = set(CANVAS_INTEROP_CAPABILITIES["supported_surfaces"])
    shared_surfaces = sorted(peer_surfaces & local_surfaces) if peer_surfaces else sorted(local_surfaces)

    return {
        "compatible": len(incompatible) == 0 and len(agreed) > 0,
        "local_product": CANVAS_INTEROP_CAPABILITIES["product"],
        "peer_product": str(peer_capabilities.get("product") or "unknown"),
        "agreed_schemas": agreed,
        "incompatible_schemas": incompatible,
        "shared_surfaces": shared_surfaces,
        "warnings": warnings,
    }


def parse_quest_dataset_manifest(
    manifest: dict[str, Any],
    *,
    file_bytes_map: dict[str, bytes] | None = None,
) -> dict[str, Any]:
    """Validate and normalize a Quest export dataset manifest (`quest_export_manifest.json`)."""
    if not isinstance(manifest, dict):
        raise ValueError("Quest dataset manifest must be a JSON object.")
    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        raise ValueError("Quest dataset manifest must contain a non-empty 'files' list.")
    bundle_sha = str(manifest.get("bundle_sha256") or "").lower()
    if not _SHA256_RE.fullmatch(bundle_sha):
        raise ValueError("Quest dataset manifest has missing or invalid 'bundle_sha256'.")
    if "file_count" in manifest and int(manifest["file_count"]) != len(files):
        raise ValueError("Quest dataset manifest 'file_count' does not match len(files).")

    verified_files: list[dict[str, Any]] = []
    for item in files:
        rel = str((item or {}).get("path") or "").strip()
        fsha = str((item or {}).get("sha256") or "").lower()
        size = int((item or {}).get("size_bytes") or 0)
        if not rel or ".." in rel.split("/") or rel.startswith("/") or not _SHA256_RE.fullmatch(fsha):
            raise ValueError(f"Invalid dataset file entry: {rel!r}")
        content_verified = False
        if file_bytes_map is not None and rel in file_bytes_map:
            actual = hashlib.sha256(file_bytes_map[rel]).hexdigest().lower()
            if actual != fsha:
                raise ValueError(f"SHA-256 mismatch for Quest dataset file '{rel}'.")
            if len(file_bytes_map[rel]) != size:
                raise ValueError(f"Byte-size mismatch for Quest dataset file '{rel}'.")
            content_verified = True
        verified_files.append({
            "path": rel,
            "size_bytes": size,
            "sha256": fsha,
            "content_verified": content_verified,
        })

    return {
        "origin": "quest_generated_dataset",
        "bundle_sha256": bundle_sha,
        "file_count": len(verified_files),
        "files": verified_files,
        "all_supplied_files_verified": all(
            f["content_verified"] for f in verified_files if file_bytes_map and f["path"] in file_bytes_map
        ),
    }


def normalize_synthetic_persona(persona: dict[str, Any]) -> dict[str, Any]:
    """Normalize a Quest synthetic persona into Canvas persona fields with strict secret rejection."""
    if not isinstance(persona, dict):
        raise ValueError("Persona payload must be a JSON object.")
    farm_domain.reject_secrets(persona)
    name = str(persona.get("display_name") or persona.get("name") or "").strip()
    if not name:
        raise ValueError("Synthetic persona requires 'display_name' or 'name'.")
    return {
        "id": str(persona.get("id") or f"qper-{_canonical_sha256(name)[:12]}"),
        "name": name[:120],
        "role": str(persona.get("role") or "participant").strip()[:64],
        "handles": copy.deepcopy(persona.get("handles") if isinstance(persona.get("handles"), dict) else {}),
        "is_synthetic": True,
        "origin": "quest_synthetic_persona",
        "seed": int(persona.get("seed") or 1),
    }


def verify_signed_execution_receipt(
    receipt: dict[str, Any],
    *,
    hmac_key: bytes | None = None,
) -> dict[str, Any]:
    """Verify integrity of a Quest execution receipt / KDL hash chain manifest.

    Checks:
      - KDL `hash_chain.first_break_seq` is `None` (fails closed on chain break)
      - Optional HMAC-SHA256 signature verification when `signature_hmac_sha256` & `hmac_key` supplied
      - Optional `receipt_sha256` content digest check
    """
    if not isinstance(receipt, dict):
        raise ValueError("Receipt must be a JSON object.")

    hash_chain = receipt.get("hash_chain")
    if isinstance(hash_chain, dict):
        if hash_chain.get("first_break_seq") is not None:
            raise ValueError(f"Quest KDL hash chain broken at seq {hash_chain.get('first_break_seq')}.")
        last_hash = str(hash_chain.get("last_row_hash") or "").lower()
        if not _SHA256_RE.fullmatch(last_hash):
            raise ValueError("Quest KDL hash_chain missing valid 'last_row_hash'.")

    expected_digest = str(receipt.get("receipt_sha256") or "").lower()
    body_for_hash = {k: v for k, v in receipt.items() if k not in {"receipt_sha256", "signature_hmac_sha256"}}
    computed_digest = _canonical_sha256(body_for_hash)
    if expected_digest:
        if not _SHA256_RE.fullmatch(expected_digest) or not hmac.compare_digest(expected_digest, computed_digest):
            raise ValueError("Execution receipt 'receipt_sha256' does not match canonical payload.")

    sig_verified = False
    supplied_sig = str(receipt.get("signature_hmac_sha256") or "").lower()
    if supplied_sig or hmac_key is not None:
        if not hmac_key:
            raise ValueError("HMAC key required to verify signed execution receipt.")
        if not _SHA256_RE.fullmatch(supplied_sig):
            raise ValueError("Invalid 'signature_hmac_sha256' format.")
        expected_sig = hmac.new(hmac_key, computed_digest.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(supplied_sig, expected_sig):
            raise ValueError("Execution receipt HMAC signature verification failed.")
        sig_verified = True

    return {
        "verified": True,
        "computed_sha256": computed_digest,
        "signature_verified": sig_verified,
        "hash_chain_intact": isinstance(hash_chain, dict) and hash_chain.get("first_break_seq") is None,
        "rows": int((hash_chain or {}).get("rows") or 0),
    }


def import_codegen_candidate_action(payload: dict[str, Any]) -> dict[str, Any]:
    """Import a Quest v3 `quest-candidate-action-v02` or `quest-replay-plan-v1` candidate into Canvas."""
    if not isinstance(payload, dict):
        raise ValueError("Candidate action payload must be a JSON object.")
    farm_domain.reject_secrets(payload)
    sv = str(payload.get("schema_version") or "").strip()
    if sv == "quest-replay-plan-v1":
        required = (
            "action_id", "app_package", "platform", "status",
            "replay_verified", "approved", "source_session_id",
            "source_recording_sha256", "steps",
        )
        missing = [k for k in required if k not in payload]
        if missing:
            raise ValueError(f"quest-replay-plan-v1 missing required fields: {missing}")
        src_sha = str(payload["source_recording_sha256"]).lower()
        if not _SHA256_RE.fullmatch(src_sha):
            raise ValueError("Invalid 'source_recording_sha256' in quest-replay-plan-v1.")
        return {
            "source_schema": sv,
            "action_id": str(payload["action_id"]),
            "app_package": str(payload["app_package"]),
            "platform": str(payload["platform"]),
            "status": str(payload["status"]),
            "replay_verified": bool(payload["replay_verified"]),
            "approved": bool(payload["approved"]),
            "physical_acceptance_claimed": False,
            "step_count": len(payload.get("steps") or []),
            "steps": copy.deepcopy(payload.get("steps") or []),
            "expected_post_state_assertions": copy.deepcopy(payload.get("expected_post_state_assertions") or []),
            "limitations": list(payload.get("limitations") or []),
            "source_recording_sha256": src_sha,
        }

    # quest-candidate-action-v02 dossier / projection
    action_id = str(payload.get("action_id") or "").strip()
    app_pkg = str(payload.get("app_package") or payload.get("package_name") or "").strip()
    steps = payload.get("steps") or (payload.get("strict_projection") or {}).get("steps") or []
    if not action_id or not app_pkg or not isinstance(steps, list) or not steps:
        raise ValueError("Candidate action requires 'action_id', 'app_package', and non-empty 'steps'.")
    return {
        "source_schema": sv or "quest-candidate-action-v02",
        "action_id": action_id,
        "app_package": app_pkg,
        "platform": str(payload.get("platform") or "android"),
        "status": str(payload.get("status") or "candidate"),
        "replay_verified": bool(payload.get("replay_verified", False)),
        "approved": bool(payload.get("approved", False)),
        "physical_acceptance_claimed": False,
        "step_count": len(steps),
        "steps": copy.deepcopy(steps),
        "limitations": list(payload.get("limitations") or ["Imported Quest codegen candidate requires independent replay verification."]),
    }


def exchange_portable_blueprint(raw_or_string: dict[str, Any] | str) -> dict[str, Any]:
    """Decode and validate a `PUMABP1:` portable blueprint exchanged between Quest and Canvas."""
    decoded = bp_mod.decode_blueprint_payload(raw_or_string)
    if not isinstance(decoded, dict) or not decoded.get("name"):
        raise ValueError("Decoded portable blueprint missing required 'name'.")
    farm_domain.reject_secrets(decoded)
    return {
        "compatible": True,
        "id": str(decoded.get("id") or ""),
        "name": str(decoded["name"]),
        "version": str(decoded.get("version") or "1.0"),
        "role_count": len(decoded.get("roles") or []),
        "step_count": len(decoded.get("steps") or []),
        "blueprint": decoded,
    }


def normalize_quest_device_metadata(device: dict[str, Any], clock: dict[str, Any] | None = None) -> dict[str, Any]:
    """Normalize Quest `deviceIdentity` and `clockSnapshot` into Canvas device metadata."""
    if not isinstance(device, dict):
        raise ValueError("Device metadata must be a JSON object.")
    farm_domain.reject_secrets(device)
    serial = str(device.get("serial") or device.get("adb_serial") or device.get("device_id") or "").strip()
    if not serial:
        raise ValueError("Quest device metadata requires 'serial' or 'device_id'.")
    env_kind = str(device.get("environment_kind") or ("virtual" if serial.startswith("emulator-") else "physical"))
    out = {
        "serial": serial,
        "model": str(device.get("model") or "Unknown"),
        "manufacturer": str(device.get("manufacturer") or ""),
        "android_version": str(device.get("release") or device.get("android_version") or ""),
        "api_level": device.get("sdk_int") or device.get("api_level"),
        "platform": str(device.get("platform") or "android").lower(),
        "environment_kind": env_kind,
        "boot_count": device.get("boot_count"),
        "timezone": str(device.get("timezone") or (clock or {}).get("timezone") or "UTC"),
    }
    if isinstance(clock, dict):
        out["clock_offset_ms"] = clock.get("clock_offset_ms")
        out["clock_utc_ms"] = clock.get("utc_ms")
    return out


def normalize_research_mission(quest_meta: dict[str, Any]) -> dict[str, Any]:
    """Normalize a Quest `quest_meta.json` mission descriptor into Canvas session metadata."""
    if not isinstance(quest_meta, dict):
        raise ValueError("Research mission metadata must be a JSON object.")
    sid = str(quest_meta.get("session_id") or "").strip()
    if not sid:
        raise ValueError("Quest research mission requires 'session_id'.")
    return {
        "session_id": sid,
        "quest_meta_version": str(quest_meta.get("quest_meta_version") or "1.0"),
        "objective": str(quest_meta.get("objective") or "RECORD").upper(),
        "lifecycle_final_state": str(quest_meta.get("lifecycle_final_state") or "UNKNOWN"),
        "capture_gaps": list(quest_meta.get("capture_gaps") or []),
        "has_capture_gaps": bool(quest_meta.get("capture_gaps")),
    }


def build_hybrid_gt_manifest(
    *,
    manifest_id: str,
    device: dict[str, Any],
    clock: dict[str, Any],
    events: list[dict[str, Any]],
    schema_minor_version: str = "1.1",
    epistemic_notice: str = (
        "Hybrid ground truth manifest records automated and/or observed activity. "
        "Execution or UI observation does not independently prove forensic artefact persistence."
    ),
    extra_fields: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a canonical `hybrid-gt-v1` manifest with verified `content_sha256`."""
    method_counts: dict[str, int] = {}
    for ev in events:
        m = str((ev or {}).get("method") or (ev or {}).get("source") or "automated")
        method_counts[m] = method_counts.get(m, 0) + 1
    body: dict[str, Any] = {
        "schema_version": "hybrid-gt-v1",
        "schema_minor_version": str(schema_minor_version),
        "manifest_id": str(manifest_id),
        "created_utc_iso": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "device": copy.deepcopy(device),
        "clock": copy.deepcopy(clock),
        "method_counts": method_counts,
        "epistemic_notice": epistemic_notice,
        "events": copy.deepcopy(events),
    }
    if extra_fields:
        for k, v in extra_fields.items():
            if k not in body and k != "content_sha256":
                body[k] = copy.deepcopy(v)
    body["content_sha256"] = _canonical_sha256(body)
    return body


def parse_hybrid_gt_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    """Validate and parse a `hybrid-gt-v1` manifest (rev 1.0 / 1.1), preserving OpenVAL parity."""
    if not isinstance(manifest, dict):
        raise ValueError("Hybrid GT manifest must be a JSON object.")
    if manifest.get("schema_version") != "hybrid-gt-v1":
        raise ValueError(f"Unsupported hybrid GT schema_version: {manifest.get('schema_version')!r}")
    required = (
        "schema_version", "manifest_id", "created_utc_iso", "device",
        "clock", "method_counts", "epistemic_notice", "events", "content_sha256",
    )
    missing = [k for k in required if k not in manifest or manifest[k] in (None, "")]
    if missing:
        raise ValueError(f"hybrid-gt-v1 manifest missing required fields: {missing}")

    supplied_sha = str(manifest["content_sha256"]).lower()
    if not _SHA256_RE.fullmatch(supplied_sha):
        raise ValueError("hybrid-gt-v1 manifest has invalid 'content_sha256'.")
    body_without_hash = {k: v for k, v in manifest.items() if k != "content_sha256"}
    computed = _canonical_sha256(body_without_hash)
    if not hmac.compare_digest(supplied_sha, computed):
        raise ValueError("hybrid-gt-v1 manifest 'content_sha256' integrity check failed (tampered payload).")

    if not isinstance(manifest["events"], list):
        raise ValueError("hybrid-gt-v1 'events' must be a list.")

    known_keys = set(required) | {
        "schema_minor_version", "clock_diagnostics", "cross_session_references",
        "artifact_hashes", "capture_honesty",
    }
    extension_keys = sorted(k for k in manifest if k not in known_keys)
    return {
        "valid": True,
        "schema_version": "hybrid-gt-v1",
        "schema_minor_version": str(manifest.get("schema_minor_version") or "1.0"),
        "manifest_id": str(manifest["manifest_id"]),
        "event_count": len(manifest["events"]),
        "method_counts": dict(manifest["method_counts"]),
        "content_sha256": computed,
        "epistemic_notice": str(manifest["epistemic_notice"]),
        "preserved_extension_keys": extension_keys,
    }


def map_observed_outcomes(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Map Quest observed events onto Canvas epistemic outcome states without fabricating verification."""
    status_map = {
        "passed": ("returned", "unreviewed"),
        "succeeded": ("returned", "unreviewed"),
        "observed": ("manual", "unreviewed"),
        "failed": ("failed", "unreviewed"),
        "timeout": ("failed", "unreviewed"),
        "skipped": ("skipped", "unreviewed"),
        "inconclusive": ("inconclusive", "unreviewed"),
    }
    mapped: list[dict[str, Any]] = []
    for idx, ev in enumerate(events or [], 1):
        raw_status = str((ev or {}).get("status") or (ev or {}).get("outcome") or "observed").strip().lower()
        exec_state, verdict = status_map.get(raw_status, ("inconclusive", "unreviewed"))
        # Only preserve an explicit independent verification verdict if an independent artefact ref is present.
        if (ev or {}).get("independent_verification_ref") and str((ev or {}).get("practitioner_verdict") or "") == "confirmed":
            verdict = "confirmed"
        mapped.append({
            "seq": idx,
            "event_id": str((ev or {}).get("event_id") or (ev or {}).get("id") or f"qev-{idx}"),
            "execution_state": exec_state,
            "practitioner_verdict": verdict,
            "artefact_proven": verdict == "confirmed",
            "source_method": str((ev or {}).get("method") or "quest_observed"),
        })
    return mapped
