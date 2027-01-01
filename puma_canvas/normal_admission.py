"""One-use Windows Normal launch approvals, incapable of qualifying a driver."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
import secrets
import shutil
import sys
import threading
import time

from puma_canvas.test_device_registry import require_current_pledge

_lock = threading.Lock()
_pending = {}
TTL_SECONDS = 90
MAX_PENDING = 64


def describe_request(payload):
    """Separate approval material from network metadata; never put secrets in receipts."""
    import scenario_engine as engine
    import workbench as wb

    if payload.get("confirmed_physical_artifacts") is not True:
        raise PermissionError("Confirm the authorised test phones and exact plan first.")
    direct_requested = payload.get("direct_local_run") is True
    from puma_canvas.normal_bench import check_plan, load_profile
    bench = None
    try:
        bench = load_profile(wb.DATA, project=wb.PROJECT)
    except PermissionError:
        if direct_requested and not wb.PREVIEW_ONLY:
            bench = None
        else:
            wb.require_qualified_physical_transport()
    if direct_requested and bench is not None:
        raise PermissionError("Direct local run cannot be combined with a supervised bench profile.")
    if direct_requested and wb.PREVIEW_ONLY:
        raise PermissionError("Direct local run is not available in Demo mode.")
    direct_local_run = bool(direct_requested and bench is None and not wb.PREVIEW_ONLY)
    lock_candidates = (
        (
            wb.PROJECT / "requirements-canvas-native-darwin-arm64-py312.lock",
            wb.PROJECT / "requirements-canvas-native-win-amd64-py312.lock",
        )
        if sys.platform == "darwin"
        else (wb.PROJECT / "requirements-canvas-native-win-amd64-py312.lock",)
    )
    lock = next((path for path in lock_candidates if path.is_file()), None)
    if lock is None:
        if sys.platform == "darwin":
            raise PermissionError("The installed macOS or runtime dependency lock is missing; recheck this installation.")
        raise PermissionError("The installed Windows runtime lock is missing; recheck this installation.")
    lock_digest = hashlib.sha256(lock.read_bytes()).hexdigest()
    plan = payload.get("scenario")
    if not isinstance(plan, dict) or not isinstance(plan.get("id"), str) or type(plan.get("revision")) is not int:
        raise ValueError("Save the exact plan revision before confirming a physical run.")
    saved = engine.get_scenario(plan["id"])
    if engine.normalize_scenario(plan) != engine.normalize_scenario(saved):
        raise PermissionError("The approved plan differs from the current saved revision.")
    check = payload.get("checked_fingerprint")
    if not isinstance(check, str) or len(check) != 64:
        raise ValueError("Check the saved scenario before requesting a physical run.")
    mode = payload.get("mode") or "complete"
    iterations = payload.get("iterations", 1)
    selected = payload.get("selected_node_ids") or []
    recording = payload.get("recording_session_id") or ""
    if mode not in ("complete", "step", "repeat", "selected") or type(iterations) is not int or not 1 <= iterations <= 50:
        raise ValueError("Check the requested run mode and run count.")
    if not isinstance(selected, list) or any(not isinstance(value, str) for value in selected):
        raise ValueError("Select exact saved step IDs.")
    if (mode == "selected") != bool(selected) or len(set(selected)) != len(selected) or (mode != "repeat" and iterations != 1) or (mode == "repeat" and iterations < 2):
        raise ValueError("Selection and repetitions must match the reviewed run mode.")
    if selected and not engine.validate_selected_subset(saved, selected)["valid"]:
        raise ValueError("The selected actions no longer form an admitted portion of the plan.")
    expanded = engine.expand_scenario_blueprints(saved)
    from puma_canvas.engine.phone_roles import expanded_scope
    ids = {row["device_id"] for row in expanded_scope(expanded, selected)}
    devices = {device["id"]: device for device in wb.devices()}
    if not ids or not ids <= devices.keys():
        raise PermissionError("Every active action needs its exact registered physical phone.")
    owned = ""
    if bench is not None:
        from puma_canvas.normal_bench import is_v2_profile
        _v2 = is_v2_profile(bench)
        if (not _v2 and (mode != "complete" or recording)) or (
                _v2 and (mode not in ("complete", "selected") or iterations != 1)) or (
                _v2 and recording and bench.get("allow_recording") is not True) or (
                (bench.get("exploratory_chrome") is True) != bool(payload.get("exploratory_grant"))):
            raise PermissionError("Use the reviewed complete bench plan with matching explicit version authorisation and no attached recorder.")
        from puma_canvas.normal_saved_plan import describe, require_match
        actual = engine.scenario_fingerprint(expanded, devs=devices, already_expanded=True)
        if actual != check:
            raise wb.ConflictError("The saved plan or its phone assignment changed. Check it again.")
        contract = describe(saved, expanded, devices, actual, bench_profile=bench)
        check_plan(expanded, devices, bench, plan_digest=contract["digest"])
        require_match(payload.get("owned_plan_digest"), contract)
        owned = contract["digest"]
        from puma_canvas.normal_bench import target_profile
        from puma_canvas.normal_lifecycle import review_status
        for did in sorted(ids):
            target = target_profile(bench, did)
            if review_status(wb.DATA, serial=target["target_serial"],
                             hardware_sha256=target["hardware_serial_sha256"])["quarantine_pending"]:
                raise PermissionError("Check the previous run's cleanup status on this phone before starting another run.")
    elif direct_local_run:
        if (os.environ.get("PUMA_NORMAL_BENCH_PROFILE_SHA256")
                or os.environ.get("PUMA_NORMAL_PROBE_USB")
                or os.environ.get("PUMA_NORMAL_PROBE_WIFI")):
            raise PermissionError("Direct local run is unavailable under a discovery-only or bench-pinned launch.")
        if mode not in ("complete", "selected", "repeat"):
            raise PermissionError("Direct local Quick Run supports complete, selected, and repeat modes.")
        import action_catalog
        from puma_canvas import ios_readiness
        from puma_canvas.normal_owned_dispatch import direct_quarantine_status
        from puma_canvas.normal_saved_plan import describe, require_match
        defs = action_catalog.definitions(wb.RESEARCH)
        active_sel = set(engine._expand_selected_node_ids(expanded, selected)) if selected else None
        ios_nodes = [
            node for node in (expanded.get("nodes") or [])
            if (active_sel is None or node.get("id") in active_sel)
            and node.get("kind") == "action"
            and (defs.get(node.get("app_id") or "") or {}).get("platform") == "ios"
        ]
        if ios_nodes and not ios_readiness.host_ios_executable(sys.platform):
            raise PermissionError(action_catalog.IOS_HOST_MESSAGE)
        actual = engine.scenario_fingerprint(expanded, devs=devices, already_expanded=True)
        if actual != check:
            raise wb.ConflictError("The saved plan or its phone assignment changed. Check it again.")
        contract = describe(saved, expanded, devices, actual, direct_local_run=True)
        if contract["blockers"]:
            raise PermissionError("This saved plan is not eligible for direct local run: " + ", ".join(contract["blockers"]))
        require_match(payload.get("owned_plan_digest"), contract)
        owned = contract["digest"]
        pending_ids = set()
        q_status_by_id = {}
        for did in sorted(ids):
            phone = devices[did]
            if phone.get("is_synthetic") or phone.get("device_origin") != "physical":
                raise PermissionError("Direct local run requires registered physical test phones.")
            if phone.get("state") != "device":
                raise PermissionError(f"Phone '{phone.get('alias', did)}' is offline or unavailable.")
            if engine._pending_reconciliations_for_devices({did: phone}):
                pending_ids.add(did)
                raise PermissionError(f"Connect '{phone.get('alias', did)}' via USB and select Find connected phones to verify it before running.")
            q_status = direct_quarantine_status(wb.DATA, did, phone.get("serial") or "")
            q_status_by_id[did] = q_status
            if q_status.get("quarantine_pending"):
                if q_status.get("state") == "hardware_identity_missing":
                    raise PermissionError("Phone hardware identity is not recorded. Re-scan the connected phone in Phones.")
                raise PermissionError("Check the previous run's cleanup status on this phone before starting another run.")
        health = wb.appium_health()
        if ios_nodes:
            xcrun_bin = shutil.which("xcrun")
            xcodebuild_bin = shutil.which("xcodebuild")
            resolved_appium = ios_readiness.resolve_appium_url(str(getattr(wb, "APPIUM", "") or ""))
            for node in ios_nodes:
                did = str(node.get("device_id") or "")
                phone = devices.get(did)
                app_def = defs.get(node.get("app_id") or "") or {}
                act_id = str(node.get("action_id") or "")
                if app_def.get("executable_on_host") is False:
                    raise PermissionError(
                        f"Action '{act_id or node.get('id') or ''}' for "
                        f"'{app_def.get('name') or node.get('app_id') or 'iOS app'}' "
                        "is not executable on this host (ios_action_unsupported). "
                        "Choose a supported iOS app/action compatible with the target device."
                    )
                ev = ios_readiness.evaluate_ios_readiness(
                    host_platform=sys.platform,
                    appium_url=resolved_appium,
                    appium_status=health,
                    device=phone,
                    app_def=app_def,
                    action_id=act_id,
                    require_consent=True,
                    consent_recorded=(payload.get("confirmed_physical_artifacts") is True),
                    run_state=("quarantine" if (q_status_by_id.get(did) or {}).get("quarantine_pending") else "idle"),
                    xcrun_path=xcrun_bin,
                    xcodebuild_path=xcodebuild_bin,
                    active_python_ok=True,
                    allow_simulator=False,
                    device_ambiguous=bool(did and did in pending_ids),
                )
                if not ev.get("ready_for_dispatch"):
                    reasons = "; ".join(b["message"] for b in (ev.get("blockers") or []) if b.get("message"))
                    codes = ", ".join(ev.get("blocking_codes") or [])
                    remediation = str(ev.get("remediation") or "").strip()
                    detail = reasons or "iOS readiness check did not pass."
                    if codes:
                        detail = f"{detail} [{codes}]"
                    if remediation:
                        detail = f"{detail} {remediation}"
                    raise PermissionError(detail)
        elif not health.get("ready"):
            raise PermissionError(f"Appium is not ready on {wb.APPIUM}.")
    pledges, permissions = {}, {}
    with wb.transaction() as db:
        for device_id in sorted(ids):
            phone = devices[device_id]
            serial = phone.get("serial") or ""
            pledge = require_current_pledge(db, device_id, serial=serial)
            pledges[device_id] = {"serial": serial, "epoch": phone.get("active_epoch_id"), "pledge": pledge}
            if bench is not None:
                from puma_canvas.normal_saved_plan import _sha
                from puma_canvas.normal_owned_dispatch import check_permission
                record = {"pledge_id": pledge, "expires_utc": target_profile(bench, device_id).get("expires_utc")}
                check_permission(record)
                permissions[_sha(device_id)] = record
            elif direct_local_run:
                from puma_canvas.normal_saved_plan import _sha
                from puma_canvas.normal_owned_dispatch import check_permission
                record = {"pledge_id": pledge, "expires_utc": (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat()}
                check_permission(record)
                permissions[_sha(device_id)] = record
    rem_exc_raw = payload.get("remembered_exception_ids")
    if rem_exc_raw is not None:
        if not isinstance(rem_exc_raw, list) or any(not isinstance(x, str) for x in rem_exc_raw):
            raise ValueError("remembered_exception_ids must be a list of string exception IDs.")
        rem_exc_ids = sorted({x.strip() for x in rem_exc_raw if x.strip()})
    else:
        rem_exc_ids = []
    parent_srun_raw = payload.get("parent_scenario_run_id")
    if parent_srun_raw is not None and not isinstance(parent_srun_raw, str):
        raise ValueError("parent_scenario_run_id must be a string.")
    parent_srun_id = str(parent_srun_raw or "").strip()
    from puma_canvas.engine import intervention as _int_mod
    effective_policy, _effective_ir = _int_mod.parse_execution_policy_request(
        payload,
        defaults=saved.get("defaults") if isinstance(saved.get("defaults"), dict) else None,
    )
    binding, _ = engine._grant_binding(
        saved, check, mode=mode, iterations=iterations, selected_node_ids=selected,
        direct_local_run=direct_local_run,
    )
    material = [engine.normalize_scenario(saved), binding, lock_digest, pledges, sorted(selected),
                recording, payload.get("exploratory_grant") or ""]
    if rem_exc_ids or parent_srun_id:
        material.append({"remembered_exception_ids": rem_exc_ids, "parent_scenario_run_id": parent_srun_id})
    material.append({"execution_policy": effective_policy})
    bench_sha = bench["profile_sha256"] if bench else ""
    binding = hashlib.sha256(json.dumps([material, bench_sha, owned, direct_local_run], sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return binding, bench_sha, owned, permissions, direct_local_run


def issue(payload):
    binding = describe_request(payload)
    token = secrets.token_urlsafe(32)
    now = time.monotonic()
    with _lock:
        expired = [k for k, (deadline, _) in _pending.items() if deadline <= now]
        for k in expired:
            del _pending[k]
        if len(_pending) >= MAX_PENDING:
            raise PermissionError("Too many physical approvals are pending. Wait and check again.")
        _pending[token] = (now + TTL_SECONDS, binding)
    return token


def _consume_checked(payload):
    token = payload.get("normal_approval")
    if not isinstance(token, str) or not token:
        raise PermissionError("Confirm this exact physical run before starting it.")
    with _lock:
        stored = _pending.pop(token, None)
    if not stored or stored[0] <= time.monotonic():
        raise PermissionError("The physical run approval has expired or was already used.")
    current = describe_request(payload)
    expected = stored[1]
    if (isinstance(expected, tuple) and isinstance(current, tuple)
            and len(expected) == 5 and len(current) == 5 and expected[4] is True and current[4] is True):
        # Direct local runs mint a fresh 30m window at issue() time; preserve the original
        # issued deadline (never extend it) while strictly matching binding, scope, and pledges.
        expected_pledges = {k: v.get("pledge_id") for k, v in (expected[3] or {}).items()}
        current_pledges = {k: v.get("pledge_id") for k, v in (current[3] or {}).items()}
        if (expected[0], expected[1], expected[2], expected[4], expected_pledges) != (
                current[0], current[1], current[2], current[4], current_pledges):
            raise PermissionError("The saved revision, target devices, runtime or run scope changed after confirmation.")
        from puma_canvas.normal_owned_dispatch import check_permission
        for permit in (expected[3] or {}).values():
            check_permission(permit)
        return expected
    if expected != current:
        raise PermissionError("The saved revision, target devices, runtime or run scope changed after confirmation.")
    return current


def consume(payload):
    current = _consume_checked(payload)
    if isinstance(current, tuple) and len(current) > 4 and current[4]:
        raise PermissionError("Direct local run is not supported on this endpoint.")
    return current[1] if isinstance(current, tuple) else ""


def consume_execution_scope(payload):
    """Return only server checks consumed from the exact one-use operator approval."""
    current = _consume_checked(payload)
    if not isinstance(current, tuple):
        return "", "", {}
    if len(current) > 4 and current[4]:
        raise PermissionError("Direct local run requires consume_execution_scope_v2.")
    return current[1], current[2], current[3]


def consume_execution_scope_v2(payload):
    """Return (bench_sha, owned_digest, permissions, direct_local_run) from the one-use approval."""
    current = _consume_checked(payload)
    if not isinstance(current, tuple):
        return "", "", {}, False
    return current[1], current[2], current[3], bool(len(current) > 4 and current[4])
