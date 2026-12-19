"""Describe why the saved Normal plan can or cannot reach its existing admission path."""


def describe(*, logical_valid, errors, physical_targets, reviewed, rejected, discovery_scope,
             profile_configured, health, appium_command, pledges, pins, cleanup, online,
             exploratory_chrome=False):
    by_code = []
    def add(code, title, text, action):
        by_code.append({"code":code,"title":title,"detail":text,"action":action})
    if not physical_targets:
        return {"issues":by_code,"can_request_one_drift_run":False,"versions":[]}
    if discovery_scope and not profile_configured:
        add("discovery_only","Discovery only","This launch can register test phones. It cannot open a driver session. Prepare the exact reviewed launch for this plan.","review_setup")
    elif not profile_configured:
        add("unreviewed","Live scope not reviewed","Test phones may be visible, but this Normal launch has no reviewed profile for their roles.","review_setup")
    elif not reviewed:
        add("scope_refused","Reviewed scope does not match",rejected or "The exact plan or reviewed launch evidence could not be verified.","review_setup")
    if health is not None and not health["ready"]:
        if health["reachable"]:
            add("appium_not_ready","Appium responded but is not ready","Check the existing approved loopback listener and pinned driver. No session was opened.","review_setup")
        elif appium_command:
            add("appium_unreachable","Appium is not reachable","An Appium launcher is visible, but the expected loopback listener did not answer. Check the existing runtime; Canvas did not start it.","review_setup")
        else:
            add("appium_not_found","Appium not found by this setup","The expected listener did not answer and this process did not find an Appium launcher. An installation outside PATH may still exist; inspect the existing runtime before installing anything.","review_setup")
    if any(pledges.get(did)!="recorded" for did in physical_targets):
        add("pledge_required","Confirm the selected test phone","Refresh the existing dedicated phone registration and pledge for the exact connection.","review_phones")
    if any(cleanup.get(did,{}).get("quarantine_pending") for did in physical_targets):
        add("cleanup_required","Previous run needs cleanup review","The pending run block cannot be bypassed by retrying, changing the app version or choosing another profile.","review_cleanup")
    if not online:
        add("offline","Selected phone not ready","Check the actual registered connection and the saved phone assignment.","review_phones")
    versions = [row for row in pins if row.get("status")=="version_mismatch"]
    drift_only = bool(errors) and all(item.get("code")=="version_drift" for item in errors)
    allowed = (logical_valid and drift_only and reviewed and exploratory_chrome and not by_code and bool(versions)
               and health is not None and health["ready"])
    server_status = ("not_checked" if health is None else "ready" if health["ready"] else
                     "responded_not_ready" if health["reachable"] else "not_reachable")
    return {"issues":by_code, "can_request_one_drift_run":bool(allowed),"versions":versions,
            "server_status":server_status}
