"""Describe why the saved Normal plan can or cannot reach its existing admission path."""

QUALIFICATION_PLACEHOLDER_ERROR = "Driver session is not qualified on this build."

_QUICK_RUN_BLOCKER_LABELS = {
    "offline": "Selected phone is offline or not connected.",
    "appium_not_ready": "Appium responded but is not ready.",
    "appium_unreachable": "Appium is not reachable.",
    "appium_not_found": "Appium not found on PATH.",
    "cleanup_required": "Previous run needs cleanup review.",
    "hardware_identity_missing": "Phone hardware identity is not recorded. Re-scan the connected phone in Phones.",
    "ios_host": "iOS execution is unavailable on this Windows host.",
    "missing_app": "Required app was not found on the selected phone.",
    "unscanned": "Apps have not been scanned on the selected phone.",
    "reconciliation_pending": "Selected phone has an unresolved identity conflict.",
    "origin_invalid": "Selected phone origin is not verified as physical.",
    "mixed_origins": "Cannot mix synthetic and physical phones in one plan.",
    "discovery_only": "This launch is configured for discovery only.",
}


def describe(*, logical_valid, errors, physical_targets, reviewed, rejected, discovery_scope,
             profile_configured, health, appium_command, pledges, pins, cleanup, online,
             exploratory_chrome=False, extra_blockers=None, appium_url=""):
    by_code = []
    def add(code, title, text, action):
        by_code.append({"code":code,"title":title,"detail":text,"action":action})
    url_str = str(appium_url or "")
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
        add("pledge_required","Confirm the selected test phone","Confirm the dedicated test phone pledge in Phones before running.","review_phones")
    has_hw_missing = any(cleanup.get(did,{}).get("state") == "hardware_identity_missing" for did in physical_targets)
    has_cleanup = any(
        cleanup.get(did,{}).get("quarantine_pending") and cleanup.get(did,{}).get("state") != "hardware_identity_missing"
        for did in physical_targets
    )
    if has_hw_missing:
        add("hardware_identity_missing","Phone hardware identity missing",_QUICK_RUN_BLOCKER_LABELS["hardware_identity_missing"],"review_phones")
    if has_cleanup:
        add("cleanup_required","Previous run needs cleanup review","The pending run block cannot be bypassed by retrying, changing the app version or choosing another profile.","review_cleanup")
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
        text = _QUICK_RUN_BLOCKER_LABELS.get(item, str(item))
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
        if err.get("code") == "version_drift":
            continue
        msg = str(err.get("message") or "")
        if msg == QUALIFICATION_PLACEHOLDER_ERROR:
            continue
        if "Appium" in msg and any(k in b.lower() for b in quick_blockers for k in ("appium",)):
            continue
        if ("offline" in msg.lower() or "unauthorized" in msg.lower()) and any("offline" in b.lower() for b in quick_blockers):
            continue
        if "not observed" in msg and _QUICK_RUN_BLOCKER_LABELS["missing_app"] in quick_blockers:
            continue
        if "iOS" in msg and _QUICK_RUN_BLOCKER_LABELS["ios_host"] in quick_blockers:
            continue
        if "unresolved identity ambiguity" in msg and _QUICK_RUN_BLOCKER_LABELS["reconciliation_pending"] in quick_blockers:
            continue
        if "cleanup review" in msg and _QUICK_RUN_BLOCKER_LABELS["cleanup_required"] in quick_blockers:
            continue
        if msg:
            add_blocker(msg)
    if not logical_valid and not quick_blockers:
        add_blocker("Plan has validation errors that must be fixed first.")
    quick_drift = bool(versions) or any(item.get("code") == "version_drift" for item in (errors or ()))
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
            by_code.insert(0, {"code":"quick_run_ready","title":"Quick Run ready","detail":"Connected Android phone and Appium are ready. Click Run to confirm and start.","action":"review_run"})
        else:
            by_code.insert(0, {"code":"unreviewed","title":"Live scope not reviewed","detail":"No reviewed bench profile is attached to this Normal launch. Quick Run is available for pledged local Android test phones when Appium is ready.","action":"review_setup"})
    elif not reviewed:
        by_code.insert(0, {"code":"scope_refused","title":"Reviewed scope does not match","detail":rejected or "The exact plan or reviewed launch evidence could not be verified.","action":"review_setup"})
    allowed = (logical_valid and drift_only and reviewed and exploratory_chrome and not by_code and bool(versions)
               and health is not None and health["ready"])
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
    }
