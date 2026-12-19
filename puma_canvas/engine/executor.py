"""Physical adapter boundary; transport admission remains fail-closed."""

from dataclasses import dataclass
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import threading
import time

import action_catalog
from device_ownership import DeviceBusy, claim_devices, runner_activity_gate
import workbench as wb


@dataclass
class _RunnerCompletion:
    exit_code: int
    output: str
    termination_reason: str = ""

    def __iter__(self):
        # The compatibility batch and synthetic executors share the original two-value contract.
        return iter((self.exit_code, self.output))


def _assert_admitted_recipient(expected, config):
    scope = config.get("recipient_scope") or {}
    if expected and expected != scope:
        raise PermissionError("The linked test contact changed after the plan was checked. No send was attempted.")
    if scope and (scope.get("binding") or {}).get("selection") == "configured_contact" and not expected:
        raise PermissionError("The linked test contact was not in the checked plan. No send was attempted.")


def _verify_recipient_scope(config, device_map):
    """Recheck compiled recipient identity at the live executor boundary."""
    from scenario_engine import _pending_reconciliations_for_devices, _recipient_check, _single_recipient_field
    scope = config.get("recipient_scope") or {}
    steps = config.get("steps") or []
    registry = action_catalog.definitions(wb.RESEARCH)
    app = registry.get(config.get("id"), {})
    guarded = []
    for step in steps:
        action = next((a for a in app.get("actions", []) if a["id"] == step.get("action")), None)
        if _single_recipient_field(action):
            guarded.append((step, action))
    if not guarded and not scope:
        return
    if len(guarded) != 1 or not scope:
        raise PermissionError("The test recipient was not prepared for this attempt. Review the plan again.")
    step, action = guarded[0]
    sender = config.get("device_id", "")
    target = scope.get("target_device_id", "")
    if target and (device_map.get(target, {}).get("state") != "device"):
        raise PermissionError("The selected target phone is unavailable. No send was attempted.")
    if target and _pending_reconciliations_for_devices({target: device_map[target]}):
        raise PermissionError("Confirm which target phone is connected before sending.")
    now_scope = _recipient_check({"device_id": sender, "target_device_id": target}, app, action, step["arguments"])
    if now_scope.get("error"):
        raise PermissionError(now_scope["error"])
    if now_scope != scope:
        raise PermissionError("The target account or contact changed. Review that action again before sending.")


def _default_node_executor(config: dict, serial: str, output_dir: Path, timeout_s: int,
                           cancel_event: threading.Event) -> _RunnerCompletion:
    """Execute one compiled node config via action_runner.py inside puma .venv."""
    from scenario_engine import ExecutionStop, _derive_device_origin, _pending_reconciliations_for_devices
    # Final physical dispatch containment boundary: refuse synthetic, unknown, or ambiguous targets BEFORE subprocess.Popen.
    prov = config.get("provenance") if isinstance(config.get("provenance"), dict) else {}
    snap = prov.get("configuration_snapshot") if isinstance(prov.get("configuration_snapshot"), dict) else {}
    channels = {
        str(obj.get("execution_channel") or "").strip().lower()
        for obj in (config, prov, snap)
        if obj.get("execution_channel") is not None
    }
    origins = {
        str(obj.get("device_origin") or "").strip().lower()
        for obj in (config, prov, snap)
        if obj.get("device_origin") is not None
    }
    if "synthetic" in channels or any(bool(obj.get("is_synthetic")) for obj in (config, prov, snap)):
        raise PermissionError("Physical runner dispatch blocked: synthetic fixtures cannot invoke action_runner.py.")
    if str(serial or "").strip().upper().startswith("SYNTH"):
        raise PermissionError("Physical runner dispatch blocked: synthetic serial cannot invoke action_runner.py.")
    if origins & {"synthetic", "unknown"}:
        bad = sorted(origins & {"synthetic", "unknown"})[0]
        raise PermissionError(f"Physical runner dispatch blocked: ineligible device origin '{bad}'.")
    bench = None
    outer_bench = None
    is_direct = config.get("direct_local_run") is True
    if is_direct and config.get("normal_bench_sha256"):
        raise PermissionError("Direct local run cannot be combined with a supervised bench profile.")
    if config.get("normal_bench_sha256"):
        from puma_canvas.normal_bench import check_compiled, is_v2_profile, load_profile, target_profile
        outer_bench = load_profile(wb.DATA, project=wb.PROJECT)
        bench = target_profile(outer_bench, config.get("device_id"))
        check_compiled(config, serial, bench)
        from puma_canvas.normal_owned_dispatch import check as check_owned_dispatch
        check_owned_dispatch(config, serial, 'executor')
    elif is_direct:
        if wb.PREVIEW_ONLY:
            raise PermissionError("Direct local run is not available in Demo mode.")
        from puma_canvas.normal_owned_dispatch import check as check_owned_dispatch
        check_owned_dispatch(config, serial, 'executor')
    else:
        wb.require_qualified_physical_transport()
    target_did = str(config.get("device_id") or snap.get("device_id") or "").strip()
    from puma_canvas.test_device_registry import require_current_pledge
    with wb.transaction() as db:
        require_current_pledge(db, target_did, serial=serial)
    live_devs = wb.devices()
    live_by_id = {d["id"]: d for d in live_devs}
    _verify_recipient_scope(config, live_by_id)
    receiving_id = (config.get("recipient_scope") or {}).get("target_device_id")
    if receiving_id and receiving_id != target_did:
        with wb.transaction() as db:
            require_current_pledge(db, receiving_id, serial=live_by_id[receiving_id].get("serial") or "")
    matched_devs = [
        d for d in live_devs
        if (target_did and d["id"] == target_did) or (serial and d.get("serial") == serial)
    ]
    for matched in matched_devs:
        if _derive_device_origin(matched) != "physical":
            raise PermissionError(
                f"Physical runner dispatch blocked for non-physical device '{matched.get('alias', matched['id'])}'."
            )
    if target_did in live_by_id and _pending_reconciliations_for_devices({target_did: live_by_id[target_did]}):
        raise PermissionError("Physical runner dispatch blocked: target device has unresolved identity ambiguity.")
    if serial:
        try:
            with wb.transaction() as db:
                pend = db.execute(
                    "SELECT 1 FROM device_reconciliations WHERE status = 'pending' AND candidate_serial = ? LIMIT 1",
                    (serial,),
                ).fetchone()
            if pend:
                raise PermissionError(f"Physical runner dispatch blocked: pending reconciliation for serial '{serial}'.")
        except (OSError, sqlite3.Error):
            pass

    from puma_canvas.normal_lifecycle import begin, finish, retire_direct_marker
    serials = {serial}
    direct_hw_sha = ""
    if bench and bench.get("hardware_serial_sha256"):
        serials.add("physical-asset:" + bench["hardware_serial_sha256"])
    elif is_direct:
        from puma_canvas.normal_owned_dispatch import direct_hardware_sha256
        hw_sha = direct_hardware_sha256(target_did)
        if not hw_sha:
            raise PermissionError("Direct local run requires confirmed hardware serial identity.")
        direct_hw_sha = hw_sha
        serials.add("physical-asset:" + hw_sha)
    if not is_direct and receiving_id and receiving_id != target_did:
        serials.add(live_by_id[receiving_id].get("serial") or "")
    attempt = str(config.get("attempt_id") or output_dir.name)
    _srun_id = prov.get("scenario_run_id") or (config.get("owned_plan_dispatch") or {}).get("run")
    _owned_digest = (config.get("owned_plan_dispatch") or {}).get("digest")
    _allow_same_run = False
    if is_direct and _srun_id and _owned_digest:
        _allow_same_run = True
    elif outer_bench is not None and _srun_id and _owned_digest:
        from puma_canvas.normal_bench import is_v2_profile
        _allow_same_run = bool(is_v2_profile(outer_bench))
    quarantine = begin(
        wb.DATA, serials, attempt,
        scenario_run_id=_srun_id, owned_plan_digest=_owned_digest,
        allow_same_run=_allow_same_run, direct_local_run=is_direct,
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    script = output_dir / "node_runner.py"
    runner_src = (wb.PROJECT / "action_runner.py").read_text(encoding="utf-8")
    script.write_text(
        runner_src + "\n\nif __name__ == '__main__':\n    raise SystemExit(main(json.loads(" +
        repr(json.dumps(config, ensure_ascii=False)) + ")))\n",
        encoding="utf-8",
    )
    cmd = [str(wb.PYTHON), "-X", "utf8", "-u", str(script), "--device", serial,
           "--output", str(output_dir), "--confirm-synthetic"]
    log_path = output_dir / "console.log"
    termination_reason = ""
    process_env = {**os.environ, "PUMA_WORKBENCH_DATA": str(wb.DATA)}
    from contextlib import nullcontext
    port_owner = claim_devices([f"PUMA-UIA2-PORT-{bench['system_port']}"]) if bench else nullcontext()
    with port_owner, log_path.open("wb") as log_file:
        if isinstance(cancel_event, ExecutionStop):
            with cancel_event.dispatch_lock:
                cancel_event.check_dispatch(device_id=target_did)
                proc = subprocess.Popen(cmd, cwd=wb.PROJECT, stdout=log_file, stderr=subprocess.STDOUT, env=process_env)
                cancel_event.runner_directories.add(output_dir)
        else:
            proc = subprocess.Popen(cmd, cwd=wb.PROJECT, stdout=log_file, stderr=subprocess.STDOUT, env=process_env)
        deadline = time.monotonic() + timeout_s
        while proc.poll() is None:
            if cancel_event.is_set():
                termination_reason = "stop_requested"
                try:
                    with runner_activity_gate(output_dir):
                        (output_dir / ".cancel").write_text("cancelled", encoding="utf-8")
                except (OSError, DeviceBusy):
                    pass
                try:
                    proc.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    pass
                if proc.poll() is None:
                    proc.terminate()
                break
            if time.monotonic() >= deadline:
                termination_reason = "host_timeout"
                proc.terminate()
                break
            time.sleep(0.25)
        try:
            rc = proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            rc = proc.wait()
    if isinstance(cancel_event, ExecutionStop):
        with cancel_event.dispatch_lock:
            cancel_event.runner_directories.discard(output_dir)
    log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""
    clean_exit = bool((bench or is_direct) and rc == 0 and not termination_reason and not cancel_event.is_set())
    finish(wb.DATA, quarantine, attempt, stage=termination_reason or "host_runner_returned",
           clean_worker_exit=clean_exit)
    if is_direct and clean_exit and _srun_id and _owned_digest and direct_hw_sha:
        try:
            retire_direct_marker(
                wb.DATA, quarantine, attempt,
                scenario_run_id=_srun_id, owned_plan_digest=_owned_digest,
                hardware_sha256=direct_hw_sha,
            )
        except (OSError, ValueError, PermissionError):
            pass
    return _RunnerCompletion(rc, log_text, termination_reason)


_REAL_PHYSICAL_NODE_EXECUTOR = _default_node_executor
