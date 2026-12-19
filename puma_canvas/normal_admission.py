"""One-use Windows Normal launch approvals, incapable of qualifying a driver."""
import hashlib
import json
import secrets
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
    from puma_canvas.normal_bench import check_plan, load_profile
    bench = None
    try:
        bench = load_profile(wb.DATA, project=wb.PROJECT)
    except PermissionError:
        wb.require_qualified_physical_transport()
    lock = wb.PROJECT / "requirements-canvas-native-win-amd64-py312.lock"
    if not lock.is_file():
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
                raise PermissionError("A selected test phone needs independent cleanup review before it can be reused.")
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
    binding, _ = engine._grant_binding(saved, check, mode=mode, iterations=iterations, selected_node_ids=selected)
    material = [engine.normalize_scenario(saved), binding, lock_digest, pledges, sorted(selected),
                recording, payload.get("exploratory_grant") or ""]
    bench_sha = bench["profile_sha256"] if bench else ""
    binding = hashlib.sha256(json.dumps([material, bench_sha, owned], sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return binding, bench_sha, owned, permissions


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
    if stored[1] != current:
        raise PermissionError("The saved revision, target devices, runtime or run scope changed after confirmation.")
    return current


def consume(payload):
    current = _consume_checked(payload)
    return current[1] if isinstance(current, tuple) else ""


def consume_execution_scope(payload):
    """Return only server checks consumed from the exact one-use operator approval."""
    current = _consume_checked(payload)
    if not isinstance(current, tuple):
        return "", "", {}
    return current[1], current[2], current[3]
