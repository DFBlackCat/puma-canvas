"""Compatibility classification matrix enforcing strict honesty rules."""

from __future__ import annotations

from typing import Any, Iterable

CLASSIFICATIONS: tuple[str, ...] = (
    "demonstrated_compatible",
    "partially_compatible",
    "known_incompatible",
    "preparation_required",
    "untested",
    "version_difference",
    "unavailable",
)

CLASSIFICATION_META: dict[str, dict[str, str]] = {
    "demonstrated_compatible": {
        "label": "Demonstrated compatible",
        "tone": "good",
        "description": "Every supported action has passed on this device configuration without unresolved failures.",
    },
    "partially_compatible": {
        "label": "Partially compatible",
        "tone": "accent",
        "description": "At least one action passed, but coverage is incomplete or some actions failed.",
    },
    "known_incompatible": {
        "label": "Known incompatible",
        "tone": "bad",
        "description": "Execution demonstrated a verified incompatibility with this app, OS, or OEM interface.",
    },
    "preparation_required": {
        "label": "Preparation required",
        "tone": "warn",
        "description": "First-run setup, permissions, sign-in, or locale configuration must be completed before running.",
    },
    "untested": {
        "label": "Untested",
        "tone": "slate",
        "description": "Installed on the device, but no action has yet demonstrated a pass on this configuration.",
    },
    "version_difference": {
        "label": "Version difference",
        "tone": "warn",
        "description": "Installed version differs from the reference version. Compatibility has not been ruled out or proven yet.",
    },
    "unavailable": {
        "label": "Unavailable",
        "tone": "muted",
        "description": "Not present in this device's saved package inventory.",
    },
}

_PREP_CATEGORIES = frozenset({
    "first_run_preparation",
    "missing_permissions",
    "authentication_required",
    "locale_difference",
})

_INCOMPAT_CATEGORIES = frozenset({
    "app_version_incompatibility",
    "android_os_incompatibility",
    "oem_interface_difference",
})


def normalize_classification(value: str) -> str:
    """Validate and normalise a compatibility classification badge."""
    cleaned = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    if cleaned not in CLASSIFICATIONS:
        raise ValueError(
            f"Unsupported compatibility classification {value!r}. "
            f"Expected one of: {', '.join(CLASSIFICATIONS)}."
        )
    return cleaned


def _norm_version(value: str) -> str:
    return str(value or "").strip()


def _extract_action_sets(
    supported_actions: Iterable[str] | None,
    tested_actions: dict[str, Any] | None,
) -> tuple[list[str], list[str], list[str]]:
    supported = []
    seen_sup: set[str] = set()
    for act in supported_actions or ():
        name = str(act or "").strip()
        if name and not name.startswith("_") and name not in seen_sup:
            supported.append(name)
            seen_sup.add(name)

    passed: list[str] = []
    failed: list[str] = []
    for raw_name, entry in (tested_actions or {}).items():
        name = str(raw_name or "").strip()
        if not name or name.startswith("_"):
            continue
        if isinstance(entry, dict):
            status = str(entry.get("status") or "").strip().lower()
            p_count = int(entry.get("passed_count") or 0)
            f_count = int(entry.get("failed_count") or 0)
            if status in {"pass", "passed", "ok", "demonstrated"} or (p_count > 0 and f_count == 0):
                passed.append(name)
            elif status in {"fail", "failed", "error", "incompatible"} or f_count > 0:
                failed.append(name)
        elif isinstance(entry, bool):
            (passed if entry else failed).append(name)
        elif isinstance(entry, str):
            low = entry.strip().lower()
            if low in {"pass", "passed", "ok"}:
                passed.append(name)
            elif low in {"fail", "failed", "error"}:
                failed.append(name)
    return supported, sorted(set(passed)), sorted(set(failed))


def versions_differ(installed_version: str, reference_version: str) -> bool:
    """Return True only when both versions are known and meaningfully differ."""
    inst = _norm_version(installed_version)
    ref = _norm_version(reference_version)
    if not inst or not ref:
        return False
    return inst.casefold() != ref.casefold()


def classify_compatibility(
    *,
    installed: bool = True,
    installed_version: str = "",
    reference_version: str = "",
    supported_actions: Iterable[str] | None = None,
    tested_actions: dict[str, Any] | None = None,
    success_count: int = 0,
    failure_count: int = 0,
    prep_requirements: Iterable[str] | None = None,
    diagnostic_category: str = "",
    verified_incompatibility: bool = False,
    explicit_classification: str = "",
) -> dict[str, Any]:
    """Compute an honest compatibility classification and rationale.

    Enforces two core invariants:
    1. A version difference alone NEVER yields ``known_incompatible``.
    2. A single passing action NEVER yields ``demonstrated_compatible`` when
       multiple actions exist or full supported action coverage is unproven.
    """
    sup_list, passed_actions, failed_actions = _extract_action_sets(supported_actions, tested_actions)
    version_diff = versions_differ(installed_version, reference_version)
    prep_list = [str(p).strip() for p in (prep_requirements or ()) if str(p).strip()]
    diag_cat = str(diagnostic_category or "").strip().lower()
    s_count = max(0, int(success_count or 0), len(passed_actions))
    f_count = max(0, int(failure_count or 0), len(failed_actions))
    notes: list[str] = []

    if version_diff:
        notes.append(
            f"Installed version ({_norm_version(installed_version)}) differs from "
            f"reference version ({_norm_version(reference_version)})."
        )

    explicit = ""
    if explicit_classification:
        explicit = normalize_classification(explicit_classification)

    # Guard against caller requesting known_incompatible without evidence.
    if explicit == "known_incompatible" and not verified_incompatibility and f_count == 0:
        explicit = "version_difference" if version_diff else "untested"
        notes.append(
            "Version difference or unverified report alone does not establish known incompatibility."
        )

    # Guard against caller claiming demonstrated_compatible without full action coverage.
    if explicit == "demonstrated_compatible":
        has_full_coverage = bool(sup_list) and set(sup_list).issubset(set(passed_actions))
        if not has_full_coverage or f_count > 0:
            explicit = "partially_compatible" if s_count > 0 else ("version_difference" if version_diff else "untested")
            notes.append(
                "Full compatibility requires passing every supported action without unresolved failures."
            )

    if explicit and installed:
        chosen = explicit
        reason = "Explicitly classified with honesty checks applied."
    elif not installed:
        chosen = "unavailable"
        reason = "Package is not installed on this device."
    elif diag_cat in _PREP_CATEGORIES or (prep_list and s_count == 0 and f_count == 0 and not version_diff):
        chosen = "preparation_required"
        if diag_cat == "locale_difference":
            reason = "Device locale must match the app automation label language before running."
        elif diag_cat:
            reason = f"Preparation required ({diag_cat.replace('_', ' ')})."
        else:
            reason = f"Preparation required: {prep_list[0]}."
    elif prep_list and s_count == 0 and f_count > 0 and diag_cat not in _INCOMPAT_CATEGORIES:
        chosen = "preparation_required"
        reason = f"Preparation required: {prep_list[0]}."
    elif verified_incompatibility and (f_count > 0 or diag_cat in _INCOMPAT_CATEGORIES):
        chosen = "known_incompatible"
        reason = "Verified incompatibility observed during execution."
    elif s_count > 0:
        full_coverage = bool(sup_list) and set(sup_list).issubset(set(passed_actions))
        if full_coverage and f_count == 0 and not prep_list:
            chosen = "demonstrated_compatible"
            reason = f"All {len(sup_list)} supported action(s) passed on this device configuration."
        else:
            chosen = "partially_compatible"
            if f_count > 0:
                reason = (
                    f"{len(passed_actions) or s_count} action(s) passed, "
                    f"but {len(failed_actions) or f_count} failure(s) were recorded."
                )
            elif sup_list:
                reason = (
                    f"{len(passed_actions)} of {len(sup_list)} supported action(s) demonstrated; "
                    "remaining actions are not yet tested."
                )
            else:
                reason = (
                    f"{len(passed_actions) or s_count} action(s) passed; "
                    "full supported action coverage has not been established."
                )
    elif f_count > 0 and diag_cat in _INCOMPAT_CATEGORIES:
        chosen = "known_incompatible"
        reason = f"Execution failed with {diag_cat.replace('_', ' ')}."
    elif version_diff:
        chosen = "version_difference"
        reason = (
            f"Installed version ({_norm_version(installed_version)}) differs from "
            f"reference ({_norm_version(reference_version)}); not yet proven compatible or incompatible."
        )
    elif f_count > 0:
        chosen = "untested"
        reason = "No passing action recorded yet; latest failure requires review or retest."
    else:
        chosen = "untested"
        reason = "Installed on the device, with no recorded execution outcomes yet."

    meta = CLASSIFICATION_META[chosen]
    return {
        "classification": chosen,
        "label": meta["label"],
        "tone": meta["tone"],
        "description": meta["description"],
        "reason": reason,
        "version_differs": version_diff,
        "supported_actions": sup_list,
        "passed_actions": passed_actions,
        "failed_actions": failed_actions,
        "supported_action_count": len(sup_list),
        "tested_action_count": len(set(passed_actions) | set(failed_actions)),
        "passed_action_count": len(passed_actions),
        "failed_action_count": len(failed_actions),
        "notes": notes,
    }


CAPABILITY_LEVELS: tuple[str, ...] = (
    "declared",
    "available",
    "operational",
    "demonstrated",
)


def evaluate_capability_levels(
    *,
    declared: bool = False,
    available: bool = False,
    operational: bool = False,
    demonstrated: bool = False,
    notes: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Evaluate the 4-level capability distinction without conflating levels.

    Levels:
    1. ``declared`` — Android or an application advertises support.
    2. ``available`` — Underlying hardware/resource actually exists.
    3. ``operational`` — Application can open and access it without crash or setup block.
    4. ``demonstrated`` — Intended automated action succeeded under this configuration.
    """
    flags = {
        "declared": bool(declared),
        "available": bool(available),
        "operational": bool(operational),
        "demonstrated": bool(demonstrated),
    }
    highest = "none"
    for level in CAPABILITY_LEVELS:
        if flags[level]:
            highest = level
    level_notes = [str(n).strip() for n in (notes or ()) if str(n).strip()]
    if flags["declared"] and not flags["available"]:
        level_notes.append("Declared by platform metadata, but the underlying resource is unavailable.")
    if flags["available"] and not flags["operational"]:
        level_notes.append("Resource exists, but the application cannot yet operate it cleanly.")
    if flags["demonstrated"] and not (flags["available"] and flags["operational"]):
        level_notes.append("Demonstrated flag recorded while lower capability level is unconfirmed.")
    return {
        **flags,
        "levels": list(CAPABILITY_LEVELS),
        "highest_level": highest,
        "notes": level_notes,
    }


def summarize_classifications(entries: Iterable[dict[str, Any]]) -> dict[str, int]:
    """Return a complete 7-key count dictionary across compatibility entries."""
    counts = {key: 0 for key in CLASSIFICATIONS}
    for entry in entries:
        raw = str(entry.get("classification") or "untested").strip().lower()
        if raw in counts:
            counts[raw] += 1
        else:
            counts["untested"] += 1
    return counts


MEDIASTORE_SCAN_FILE_COMPATIBILITY_NOTES: dict[str, Any] = {
    "id": "mediastore_scan_file_api_level",
    "title": "MediaStore scan_file indexing",
    "primary_api_level": 29,
    "primary_method": "content call --uri content://media --method scan_file --arg <remote_path>",
    "fallback_method": "am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE -d file://<remote_path>",
    "verification": "Query content://media/external/file for matching _data path and confirm is_pending=0.",
    "owner_package_caveat": (
        "Files pushed via ADB shell typically record owner_package_name as NULL or com.android.shell "
        "rather than the target application; MediaStore visibility does not prove app-internal DB import."
    ),
    "summary": (
        "Use content call scan_file as the primary MediaStore indexer on API 29+ (including Android 15); "
        "fall back to MEDIA_SCANNER_SCAN_FILE only when content call fails or on API < 29."
    ),
}

ANDROID15_CONTACTS_EMPTY_STDOUT_NOTES: dict[str, Any] = {
    "id": "android15_contacts_empty_stdout",
    "title": "Android 15 raw_contacts insert returns empty stdout",
    "affected_os_major": "15",
    "symptom": (
        "content insert --uri content://com.android.contacts/raw_contacts exits with rc=0 "
        "and empty stdout, omitting raw_contacts/<id>."
    ),
    "mitigation": (
        "Query existing raw_contacts _id values before insert and diff after insert when stdout "
        "lacks raw_contacts/<id>; fail explicitly if no unique new _id appears rather than guessing _id=1."
    ),
}

CHROME_124_UA_MASKING_NOTE: dict[str, Any] = {
    "id": "chrome_124_ua_masking",
    "title": "Chrome 124 reduced User-Agent masking",
    "app_version": "124.0.6367.219",
    "masked_token": "Android 10; K",
    "summary": (
        "Chrome 124 emits the reduced User-Agent token 'Android 10; K' regardless of the actual OS version. "
        "Do not infer Android version from the browser User-Agent; read ro.build.version.release and "
        "ro.build.version.sdk via ADB instead."
    ),
}

PREPARATION_COMPATIBILITY_ENTRIES: tuple[dict[str, Any], ...] = (
    MEDIASTORE_SCAN_FILE_COMPATIBILITY_NOTES,
    ANDROID15_CONTACTS_EMPTY_STDOUT_NOTES,
    CHROME_124_UA_MASKING_NOTE,
)


def get_preparation_compatibility_entries(
    *,
    os_version: str = "",
    api_level: int | None = None,
    app_version: str = "",
) -> list[dict[str, Any]]:
    """Return concise preparation/compatibility status entries relevant to a target environment."""
    os_raw = str(os_version or "").strip()
    os_major = os_raw.split(".", 1)[0].strip() if os_raw else ""
    app_raw = str(app_version or "").strip()
    entries: list[dict[str, Any]] = []
    for item in PREPARATION_COMPATIBILITY_ENTRIES:
        entry = dict(item)
        status = "advisory"
        if entry["id"] == "mediastore_scan_file_api_level":
            if api_level is not None:
                status = "active_primary_scan_file" if int(api_level) >= 29 else "legacy_broadcast_fallback"
            elif os_major.isdigit():
                status = "active_primary_scan_file" if int(os_major) >= 10 else "legacy_broadcast_fallback"
            else:
                status = "active_primary_scan_file"
        elif entry["id"] == "android15_contacts_empty_stdout":
            status = "active_workaround" if (os_major == "15" or api_level == 35) else "advisory"
        elif entry["id"] == "chrome_124_ua_masking":
            status = "active_caveat" if app_raw.startswith("124.") else "advisory"
        entry["status"] = status
        entries.append(entry)
    return entries


__all__ = [
    "ANDROID15_CONTACTS_EMPTY_STDOUT_NOTES",
    "CAPABILITY_LEVELS",
    "CHROME_124_UA_MASKING_NOTE",
    "CLASSIFICATIONS",
    "CLASSIFICATION_META",
    "MEDIASTORE_SCAN_FILE_COMPATIBILITY_NOTES",
    "PREPARATION_COMPATIBILITY_ENTRIES",
    "classify_compatibility",
    "evaluate_capability_levels",
    "get_preparation_compatibility_entries",
    "normalize_classification",
    "summarize_classifications",
    "versions_differ",
]
