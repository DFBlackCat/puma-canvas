"""Describe why the saved Normal plan can or cannot reach its existing admission path."""

import sys

from puma_canvas import version_policy

QUALIFICATION_PLACEHOLDER_ERROR = "No locked bench profile is attached (Quick Run is available when Appium is ready)."

_QUICK_RUN_BLOCKER_LABELS = {
    "offline": "Selected phone is offline or not connected.",
    "appium_not_ready": "Appium responded but is not ready.",
    "appium_unreachable": "Appium is not reachable.",
    "appium_not_found": "Appium not found on PATH.",
    "cleanup_required": "Previous run needs cleanup review.",
    "hardware_identity_missing": "Phone hardware identity is not recorded. Re-scan the connected phone in Phones.",
    "ios_host": "iOS execution is unavailable on this Windows host.",
    "ios_host_not_macos": "iOS execution requires a macOS host with Xcode and Appium XCUITest.",
    "ios_xcrun_missing": "Required macOS tool 'xcrun' was not found on PATH.",
    "ios_xcodebuild_missing": "Required macOS tool 'xcodebuild' was not found on PATH.",
    "ios_appium_unreachable": "Appium server is not reachable at the configured URL.",
    "ios_appium_not_ready": "Appium responded but is not ready for iOS sessions.",
    "ios_xcuitest_missing": "Appium XCUITest driver is not installed.",
    "ios_python_unhealthy": "Active managed Python environment is unhealthy for iOS execution.",
    "ios_device_offline": "Selected iPhone is offline or not connected.",
    "ios_device_origin_unverified": "Selected iPhone origin is not verified via iOS discovery.",
    "ios_device_ambiguous": "Selected iPhone has an unresolved identity conflict.",
    "ios_action_unsupported": "Selected iOS action is not supported on this app or device.",
    "ios_consent_required": "Operator confirmation is required before iOS dispatch.",
    "ios_signing_unconfigured": "WebDriverAgent signing is not configured for physical iOS cold start.",
    "ios_run_state_not_idle": "Selected iPhone is not idle (busy, quarantined, or cancelled).",
    "missing_app": "Required app was not found on the selected phone.",
    "unscanned": "Apps have not been scanned on the selected phone.",
    "reconciliation_pending": "Selected phone has an unresolved identity conflict.",
    "origin_invalid": "Selected phone origin is not verified as physical.",
    "mixed_origins": "Cannot mix synthetic and physical phones in one plan.",
    "discovery_only": "This launch is configured for discovery only.",
}


def _blocker_label(code: str, platform_name: str | None = None) -> str:
    """Return platform-aware copy for blocker reason codes."""
    if code == "ios_host":
        plat = (sys.platform if platform_name is None else str(platform_name)).strip().lower()
        if plat == "darwin":
            return "macOS iOS prerequisites are incomplete (Xcode, Appium XCUITest, and a connected iPhone are required)."
        if plat == "win32":
            return "iOS execution is unavailable on this Windows host."
        return "iOS execution is unavailable on this non-macOS host."
    return _QUICK_RUN_BLOCKER_LABELS.get(code, str(code))


def collect_teardown_warnings(physical_targets, *, data_dir=None):
    """Return non-blocking teardown warnings for phones whose last direct exit failed quit or absence verification."""
    if not physical_targets:
        return []
    try:
        import workbench as wb
        from puma_canvas.normal_owned_dispatch import latest_direct_teardown_warning
        base = data_dir if data_dir is not None else wb.DATA
    except Exception:
        return []
    warnings = []
    for did in physical_targets:
        try:
            warn = latest_direct_teardown_warning(base, did)
            if warn:
                warnings.append(warn)
        except Exception:
            continue
    return warnings


def _empty_version_drift_summary(decisions=None, *, blocking_other_reasons=None, strict_profile=False):
    decs = [dict(d) for d in (decisions or ()) if isinstance(d, dict)]
    return {
        "status": "none",
        "has_drift": False,
        "has_unapproved_drift": False,
        "has_unknown_or_conflicting": False,
        "has_stale": False,
        "decisions": decs,
        "grouped_items": version_policy.group_version_decisions(decs) if decs else [],
        "exception_eligible": False,
        "remember_eligible": False,
        "remember_ineligible_reason": (
            "Strict bench profiles do not allow remembered version exceptions."
            if strict_profile else ""
        ),
        "active_remembered_exceptions": [],
        "blocking_other_reasons": list(blocking_other_reasons or ()),
    }


def _build_version_drift_summary(
    *,
    version_decisions,
    versions,
    errors,
    logical_valid,
    quick_blockers,
    strict_effective,
):
    decs = [dict(d) for d in (version_decisions or ()) if isinstance(d, dict)]
    if not decs:
        legacy_drift = bool(versions) or any(item.get("code") == "version_drift" for item in (errors or ()))
        return {
            "status": "known_mismatch" if legacy_drift else "none",
            "has_drift": legacy_drift,
            "has_unapproved_drift": legacy_drift,
            "has_unknown_or_conflicting": False,
            "has_stale": False,
            "decisions": [],
            "grouped_items": [],
            "exception_eligible": False,
            "remember_eligible": False,
            "remember_ineligible_reason": (
                "Strict bench profiles do not allow remembered version exceptions."
                if (strict_effective and legacy_drift) else ""
            ),
            "active_remembered_exceptions": [],
            "blocking_other_reasons": list(quick_blockers),
        }

    grouped = version_policy.group_version_decisions(decs)
    has_conflicting = any(d.get("status") == version_policy.STATUS_CONFLICTING for d in decs)
    has_stale = any(d.get("status") == version_policy.STATUS_STALE for d in decs)
    has_unknown = any(d.get("status") == version_policy.STATUS_UNKNOWN for d in decs)
    unapproved_mismatches = [
        d for d in decs
        if d.get("status") == version_policy.STATUS_KNOWN_MISMATCH
        and not (d.get("remembered_exception_active") and not strict_effective)
    ]
    remembered_mismatches = [
        d for d in decs
        if d.get("status") == version_policy.STATUS_KNOWN_MISMATCH
        and d.get("remembered_exception_active")
        and not strict_effective
    ]
    has_unapproved_drift = bool(unapproved_mismatches)
    has_unknown_or_conflicting = bool(has_unknown or has_conflicting)
    has_drift = bool(unapproved_mismatches or remembered_mismatches or has_stale or has_conflicting)

    if has_conflicting:
        status = version_policy.STATUS_CONFLICTING
    elif has_stale:
        status = version_policy.STATUS_STALE
    elif unapproved_mismatches:
        status = version_policy.STATUS_KNOWN_MISMATCH
    elif has_unknown:
        status = version_policy.STATUS_UNKNOWN
    elif remembered_mismatches:
        status = "remembered"
    elif all(d.get("status") == version_policy.STATUS_EXACT_MATCH for d in decs):
        status = version_policy.STATUS_EXACT_MATCH
    else:
        status = "none"

    active_exc_map = {}
    for dec in remembered_mismatches:
        eid = str(dec.get("remembered_exception_id") or "").strip()
        if not eid:
            continue
        bucket = active_exc_map.setdefault(eid, {
            "id": eid,
            "device_id": str(dec.get("device_id") or ""),
            "device_alias": str(dec.get("device_alias") or ""),
            "app_id": str(dec.get("app_id") or ""),
            "app_name": str(dec.get("app_name") or ""),
            "package_name": str(dec.get("package_name") or ""),
            "pinned_version": str(dec.get("pinned_version") or ""),
            "observed_version": str(dec.get("observed_version") or ""),
            "observation_label": str(dec.get("observation_label") or ""),
            "is_os_derived": bool(dec.get("is_os_derived")),
            "action_ids": [],
        })
        aid = str(dec.get("action_id") or "").strip()
        if aid and aid not in bucket["action_ids"]:
            bucket["action_ids"].append(aid)
    active_remembered_exceptions = list(active_exc_map.values())
    for item in active_remembered_exceptions:
        item["action_ids"].sort()

    exc_eligible = bool(
        not strict_effective
        and logical_valid
        and not quick_blockers
        and not has_conflicting
        and not has_stale
        and has_unapproved_drift
        and all(bool(d.get("exception_eligible")) for d in unapproved_mismatches)
    )
    rem_eligible = bool(
        exc_eligible
        and all(bool(d.get("remember_eligible")) for d in unapproved_mismatches)
    )
    rem_reason = ""
    if not rem_eligible:
        if strict_effective:
            rem_reason = "Strict bench profiles do not allow remembered version exceptions."
        elif quick_blockers:
            rem_reason = "Resolve unrelated blockers before remembering a version exception."
        elif has_conflicting:
            rem_reason = "Trusted version sources disagree. Resolve the conflict before remembering an exception."
        elif has_stale:
            rem_reason = "The recorded version reading is stale. Refresh it before remembering an exception."
        elif not unapproved_mismatches:
            if remembered_mismatches:
                rem_reason = "A remembered version exception is already active."
            elif has_unknown:
                rem_reason = "No trusted version reading is available yet."
        else:
            rem_reason = next(
                (
                    str(d.get("remember_ineligible_reason") or "").strip()
                    for d in unapproved_mismatches
                    if not d.get("remember_eligible") and str(d.get("remember_ineligible_reason") or "").strip()
                ),
                "Current version mismatch is not eligible to be remembered.",
            )

    return {
        "status": status,
        "has_drift": has_drift,
        "has_unapproved_drift": has_unapproved_drift,
        "has_unknown_or_conflicting": has_unknown_or_conflicting,
        "has_stale": has_stale,
        "decisions": decs,
        "grouped_items": grouped,
        "exception_eligible": exc_eligible,
        "remember_eligible": rem_eligible,
        "remember_ineligible_reason": rem_reason,
        "active_remembered_exceptions": active_remembered_exceptions,
        "blocking_other_reasons": list(quick_blockers),
    }


def describe(*, logical_valid, errors, physical_targets, reviewed, rejected, discovery_scope,
             profile_configured, health, appium_command, pledges, pins, cleanup, online,
             exploratory_chrome=False, extra_blockers=None, appium_url="", teardown_warnings=None,
             version_decisions=None, strict_profile=False):
    by_code = []
    def add(code, title, text, action):
        by_code.append({"code":code,"title":title,"detail":text,"action":action})
    url_str = str(appium_url or "")
    strict_effective = bool(profile_configured or strict_profile)
    if not physical_targets:
        return {
            "issues": by_code,
            "can_request_one_drift_run": False,
            "versions": [],
            "quick_run_eligible": False,
            "quick_run_available_with_pledge": False,
            "quick_run_missing_pledges": [],
            "quick_run_drift": False,
            "quick_run_blockers": [],
            "quick_run_blocker_codes": [],
            "appium_url": url_str,
            "strict_bench_configured": bool(profile_configured),
            "teardown_warnings": [],
            "version_drift_summary": _empty_version_drift_summary(
                version_decisions, strict_profile=strict_effective,
            ),
        }
    if health is not None and not health["ready"]:
        if health["reachable"]:
            add("appium_not_ready","Appium responded but is not ready","Check the local Appium server and driver status. No session was opened.","review_setup")
        elif appium_command:
            add("appium_unreachable","Appium is not reachable","An Appium launcher is visible, but the local Appium server did not answer. Canvas did not start it.","review_setup")
        else:
            add("appium_not_found","Appium not found by this setup","The local Appium server did not answer and no Appium launcher was found on PATH.","review_setup")
    missing_pledges = [did for did in physical_targets if pledges.get(did) != "recorded"]
    if missing_pledges:
        add("pledge_required","Confirm the selected test phone","Confirm in Phones that this phone is dedicated to testing.","review_phones")
    has_hw_missing = any(cleanup.get(did,{}).get("state") == "hardware_identity_missing" for did in physical_targets)
    # Strict bench runs and strict-bench markers keep hard quarantine holds; direct/Quick Run markers return quarantine_pending=False.
    has_cleanup = any(
        cleanup.get(did,{}).get("quarantine_pending") and cleanup.get(did,{}).get("state") != "hardware_identity_missing"
        for did in physical_targets
    )
    resolved_teardown_warnings = []
    if not profile_configured:
        if teardown_warnings is not None:
            resolved_teardown_warnings = list(teardown_warnings)
        else:
            resolved_teardown_warnings = collect_teardown_warnings(physical_targets)
    if has_hw_missing:
        add("hardware_identity_missing","Phone hardware identity missing",_QUICK_RUN_BLOCKER_LABELS["hardware_identity_missing"],"review_phones")
    if has_cleanup:
        add("cleanup_required","Phone on hold from previous run","An earlier run on this phone did not close cleanly. Clear the hold after checking the phone.","review_cleanup")
    if not online:
        add("offline","Selected phone not ready","Check the actual registered connection and the saved phone assignment.","review_phones")
    versions = [row for row in pins if row.get("status")=="version_mismatch"]
    drift_only = bool(errors) and all(item.get("code")=="version_drift" for item in errors)
    server_status = ("not_checked" if health is None else "ready" if health["ready"] else
                     "responded_not_ready" if health["reachable"] else "not_reachable")

    quick_blockers = []
    quick_blocker_codes = []
    def add_blocker(item):
        code = str(item) if item in _QUICK_RUN_BLOCKER_LABELS else "validation_error"
        text = _blocker_label(code) if code != "validation_error" else str(item)
        if code not in quick_blocker_codes:
            quick_blocker_codes.append(code)
        if text and text not in quick_blockers:
            quick_blockers.append(text)
    if discovery_scope and not profile_configured:
        add_blocker("discovery_only")
    if not online:
        add_blocker("offline")
    if health is not None and not health["ready"]:
        if health["reachable"]:
            add_blocker("appium_not_ready")
        elif appium_command:
            add_blocker("appium_unreachable")
        else:
            add_blocker("appium_not_found")
    if has_hw_missing:
        add_blocker("hardware_identity_missing")
    if has_cleanup:
        add_blocker("cleanup_required")
    for item in (extra_blockers or ()):
        add_blocker(item)
    for err in (errors or ()):
        err_code = err.get("code")
        if err_code == "version_drift":
            v_status = str(err.get("version_status") or "").strip().lower()
            if v_status == version_policy.STATUS_CONFLICTING:
                add_blocker("Trusted version sources disagree. Resolve the conflict before running.")
            elif v_status == version_policy.STATUS_STALE:
                add_blocker("Recorded app version is stale. Refresh the version reading before running.")
            continue
        msg = str(err.get("message") or "")
        msg_low = msg.lower()
        if msg == QUALIFICATION_PLACEHOLDER_ERROR:
            continue
        if err_code in _QUICK_RUN_BLOCKER_LABELS and str(err_code).startswith("ios_"):
            if err_code in {"ios_appium_unreachable", "ios_appium_not_ready"} and any("appium" in b.lower() for b in quick_blockers):
                if err_code not in quick_blocker_codes:
                    quick_blocker_codes.append(err_code)
                continue
            add_blocker(err_code)
            continue
        if (err_code in {"appium_not_ready", "appium_unreachable", "appium_not_found"} or "appium" in msg_low) and any("appium" in b.lower() for b in quick_blockers):
            continue
        if (err_code == "offline" or "offline" in msg_low or "unauthorized" in msg_low) and any("offline" in b.lower() for b in quick_blockers):
            continue
        if (err_code == "missing_app" or "not observed" in msg_low) and _QUICK_RUN_BLOCKER_LABELS["missing_app"] in quick_blockers:
            continue
        if (err_code == "ios_host" or "require a macOS host" in msg) and _blocker_label("ios_host") in quick_blockers:
            continue
        if (err_code == "reconciliation_pending" or "unresolved identity ambiguity" in msg_low) and _QUICK_RUN_BLOCKER_LABELS["reconciliation_pending"] in quick_blockers:
            continue
        if (err_code == "cleanup_required" or "cleanup review" in msg_low or "cleanup status" in msg_low or "on hold from previous run" in msg_low):
            if not has_cleanup or _QUICK_RUN_BLOCKER_LABELS["cleanup_required"] in quick_blockers:
                continue
        if msg:
            add_blocker(msg)
    if not logical_valid and not quick_blockers:
        add_blocker("Plan has validation errors that must be fixed first.")
    drift_summary = _build_version_drift_summary(
        version_decisions=version_decisions,
        versions=versions,
        errors=errors,
        logical_valid=logical_valid,
        quick_blockers=quick_blockers,
        strict_effective=strict_effective,
    )
    if drift_summary["status"] == version_policy.STATUS_CONFLICTING:
        add_blocker("Trusted version sources disagree. Resolve the conflict before running.")
    elif drift_summary["status"] == version_policy.STATUS_STALE:
        add_blocker("Recorded app version is stale. Refresh the version reading before running.")
    drift_summary["blocking_other_reasons"] = list(quick_blockers)
    if quick_blockers and drift_summary["decisions"]:
        drift_summary["exception_eligible"] = False
        drift_summary["remember_eligible"] = False
        if not drift_summary["remember_ineligible_reason"]:
            drift_summary["remember_ineligible_reason"] = "Resolve unrelated blockers before remembering a version exception."

    quick_drift = bool(
        drift_summary["has_drift"]
        or versions
        or any(item.get("code") == "version_drift" for item in (errors or ()))
    )
    quick_available = bool(
        not profile_configured
        and not discovery_scope
        and logical_valid
        and not quick_blockers
        and health is not None
        and health["ready"]
    )
    quick_eligible = bool(quick_available and not missing_pledges)
    if discovery_scope and not profile_configured:
        by_code.insert(0, {"code":"discovery_only","title":"Discovery only","detail":"This launch is configured for device discovery only and cannot open a driver session.","action":"review_setup"})
    elif not profile_configured:
        if quick_available:
            by_code.insert(0, {"code":"quick_run_ready","title":"Quick Run ready","detail":"Connected phone and Appium are ready. Click Run to confirm and start.","action":"review_run"})
        else:
            by_code.insert(0, {"code":"unreviewed","title":"Quick Run mode","detail":"No locked bench profile is attached. You can run directly on confirmed test phones when Appium is ready.","action":"review_setup"})
    elif not reviewed:
        by_code.insert(0, {"code":"scope_refused","title":"Reviewed scope does not match","detail":rejected or "The exact plan or reviewed launch evidence could not be verified.","action":"review_setup"})
    if profile_configured:
        allowed = (
            logical_valid
            and drift_only
            and reviewed
            and exploratory_chrome
            and not by_code
            and bool(versions)
            and not drift_summary["has_stale"]
            and drift_summary["status"] != version_policy.STATUS_CONFLICTING
            and health is not None
            and health["ready"]
        )
    else:
        has_struct_unapproved = bool(drift_summary["decisions"] and drift_summary["has_unapproved_drift"])
        legacy_unapproved = bool(not drift_summary["decisions"] and drift_only and bool(versions))
        allowed = (
            logical_valid
            and not discovery_scope
            and not missing_pledges
            and not quick_blockers
            and not drift_summary["has_stale"]
            and drift_summary["status"] != version_policy.STATUS_CONFLICTING
            and (
                (has_struct_unapproved and drift_summary["exception_eligible"])
                or legacy_unapproved
            )
            and health is not None
            and health["ready"]
        )
    return {
        "issues": by_code,
        "can_request_one_drift_run": bool(allowed),
        "versions": versions,
        "server_status": server_status,
        "quick_run_eligible": quick_eligible,
        "quick_run_available_with_pledge": quick_available,
        "quick_run_missing_pledges": missing_pledges,
        "quick_run_drift": quick_drift,
        "quick_run_blockers": quick_blockers,
        "quick_run_blocker_codes": quick_blocker_codes,
        "appium_url": url_str,
        "strict_bench_configured": bool(profile_configured),
        "teardown_warnings": resolved_teardown_warnings,
        "version_drift_summary": drift_summary,
    }
