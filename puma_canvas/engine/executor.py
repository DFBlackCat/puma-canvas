"""Physical adapter boundary; transport admission remains fail-closed."""

import copy
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading
import time
import zlib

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


def _supersede_previous_direct_markers(data_dir: Path, serials, attempt_id: str) -> None:
    """When NO strict bench profile is active, archive prior non-bench direct .pending markers non-blockingly."""
    from datetime import datetime, timezone
    from device_ownership import _held_claims
    from puma_canvas.normal_lifecycle import _keys, _read_small, _write, quarantine_root
    from puma_canvas.normal_owned_dispatch import _strict_bench_active
    if _strict_bench_active(data_dir):
        return
    keys = _keys(serials)
    folder = quarantine_root(data_dir) / "normal-lifecycle"
    with _held_claims(folder / "locks", keys):
        existing = [k for k in keys if (folder / (k + ".pending")).exists()]
        if not existing:
            return
        parsed = []
        for k in existing:
            mpath = folder / (k + ".pending")
            try:
                obj = json.loads(_read_small(mpath, 8192))
            except (OSError, ValueError, TypeError):
                return
            if not isinstance(obj, dict):
                return
            if (obj.get("bench_profile_sha256")
                    or obj.get("normal_bench_sha256")
                    or obj.get("strict_bench") is True
                    or obj.get("direct_local_run") is not True):
                return
            parsed.append((k, mpath, obj))
        now_iso = datetime.now(timezone.utc).isoformat()
        for k, _, obj in parsed:
            _write(folder / (k + ".jsonl"), {
                "attempt": str(obj.get("attempt") or ""),
                "device_sha256": k,
                "time": now_iso,
                "stage": "direct_previous_marker_superseded_nonblocking",
                "superseded_by_attempt": str(attempt_id or ""),
                "direct_local_run": True,
                "independent_cleanup_verified": False,
            })
        for _, mpath, _ in parsed:
            mpath.unlink(missing_ok=True)


def _retire_direct_marker_on_session_exit(data_dir: Path, keys, attempt_id: str, *,
                                          scenario_run_id: str, owned_plan_digest: str,
                                          hardware_sha256: str, clean_worker_exit: bool) -> bool:
    """Retire direct .pending markers when quit_returned and session_absent_verified are both True, even if action failed."""
    import re
    from datetime import datetime, timezone
    from device_ownership import _held_claims
    from puma_canvas.normal_lifecycle import (
        _keys, _latest_direct_session_exit, _read_marker, _write, quarantine_root,
    )
    from puma_canvas.normal_owned_dispatch import _strict_bench_active
    if _strict_bench_active(data_dir):
        return False
    norm_keys = sorted({str(k) for k in (keys or []) if isinstance(k, str) and re.fullmatch(r"[a-f0-9]{64}", k)})
    asset_key = _keys(["physical-asset:" + hardware_sha256])[0]
    if len(norm_keys) < 2 or asset_key not in norm_keys:
        return False
    folder = quarantine_root(data_dir) / "normal-lifecycle"
    with _held_claims(folder / "locks", norm_keys):
        marker = lambda k: folder / (k + ".pending")
        if not all(marker(k).exists() for k in norm_keys):
            return False
        marker_shas = {}
        try:
            for key in norm_keys:
                obj, digest, _ = _read_marker(marker(key), key)
                if (obj.get("attempt") != attempt_id
                        or obj.get("scenario_run_id") != scenario_run_id
                        or obj.get("owned_plan_digest") != owned_plan_digest
                        or obj.get("hardware_sha256") != hardware_sha256
                        or obj.get("bench_profile_sha256")
                        or obj.get("normal_bench_sha256")
                        or obj.get("strict_bench") is True
                        or not isinstance(obj.get("keys"), list) or sorted(obj["keys"]) != norm_keys):
                    return False
                marker_shas[key] = digest
            evidence = _latest_direct_session_exit(
                folder, attempt=attempt_id, marker_shas=marker_shas,
                hardware_sha256=hardware_sha256, scenario_run_id=scenario_run_id,
                owned_plan_digest=owned_plan_digest,
            )
            if not (
                evidence
                and evidence.get("quit_returned") is True
                and evidence.get("session_absent_verified") is True
                and isinstance(evidence.get("session_id_sha256"), str)
                and re.fullmatch(r"[a-f0-9]{64}", evidence["session_id_sha256"])
            ):
                return False
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            return False
        now_iso = datetime.now(timezone.utc).isoformat()
        for key in norm_keys:
            _write(folder / (key + ".jsonl"), {
                "attempt": attempt_id,
                "device_sha256": key,
                "time": now_iso,
                "stage": "direct_run_marker_retired",
                "scenario_run_id": scenario_run_id,
                "owned_plan_digest": owned_plan_digest,
                "hardware_sha256": hardware_sha256,
                "retired_marker_sha256": marker_shas[key],
                "session_id_sha256": evidence["session_id_sha256"],
                "clean_worker_exit": clean_worker_exit is True,
                "quit_returned": True,
                "action_returned_normally": evidence.get("action_returned_normally") is True,
                "session_absent_verified": True,
            })
        for key in norm_keys:
            marker(key).unlink(missing_ok=True)
        return True


def _ios_wda_port(udid: str) -> int:
    """Derive the per-UDID WebDriverAgent local port matching upstream IOSPumaDriver.wda_ports()."""
    return 8200 + (zlib.crc32(str(udid or "").encode("utf-8")) % 800)


def _ios_direct_hardware_sha256(device_id: str, serial: str, matched_target: dict | None) -> str:
    """Resolve confirmed hardware identity SHA-256 for physical iOS devices reconciled via ios_discovery."""
    from puma_canvas.normal_owned_dispatch import direct_hardware_sha256
    hw_sha = direct_hardware_sha256(device_id)
    if hw_sha:
        return hw_sha
    clean_serial = str(serial or "").strip()
    if not device_id or not clean_serial or clean_serial.casefold() in wb.GENERIC_SERIALS:
        return ""
    if not isinstance(matched_target, dict):
        return ""
    if str(matched_target.get("origin_provenance") or "").strip().lower() != "ios_discovery":
        return ""
    try:
        with wb.transaction() as db:
            row = db.execute(
                """SELECT alias_value FROM device_identifier_aliases
                   WHERE device_id = ? AND alias_type IN ('hardware_serial', 'udid', 'ios_udid')
                     AND confirmed = 1 AND alias_value = ?
                   ORDER BY last_seen DESC, rowid DESC LIMIT 1""",
                (device_id, clean_serial),
            ).fetchone()
    except (OSError, sqlite3.Error, ValueError, TypeError):
        return ""
    if row and row["alias_value"]:
        return hashlib.sha256(str(row["alias_value"]).strip().encode("utf-8")).hexdigest()
    return ""


def _verify_ios_dispatch_authorization(
    config: dict,
    serial: str,
    target_did: str,
    matched_devs: list[dict],
    *,
    owned_dispatch_verified: bool,
    pledge_verified: bool,
) -> tuple[bool, dict]:
    """Fail-closed backend authorization required before appending --allow-ios-execution.

    Ignores any caller-supplied config['allow_ios_execution'] flag.
    """
    from scenario_engine import _derive_device_origin
    if sys.platform != "darwin":
        raise PermissionError(
            f"Physical iOS dispatch blocked: requires macOS (Darwin), got '{sys.platform}'."
        )
    if not owned_dispatch_verified:
        raise PermissionError(
            "Physical iOS dispatch blocked: requires verified owned_dispatch "
            "(direct_local_run or normal_bench_sha256)."
        )
    if not pledge_verified:
        raise PermissionError(
            "Physical iOS dispatch blocked: requires a current operator test-device pledge."
        )
    clean_serial = str(serial or "").strip()
    if not clean_serial:
        raise PermissionError("Physical iOS dispatch blocked: missing target device UDID/serial.")
    matched_target = next(
        (
            d for d in matched_devs
            if (not target_did or d.get("id") == target_did)
            and str(d.get("serial") or "").strip() == clean_serial
        ),
        None,
    )
    if matched_target is None:
        raise PermissionError(
            "Physical iOS dispatch blocked: target device record missing or serial/UDID does not match."
        )
    if _derive_device_origin(matched_target) != "physical":
        raise PermissionError(
            f"Physical iOS dispatch blocked: target '{matched_target.get('alias', target_did)}' "
            "does not have verified physical origin."
        )
    dev_plat = str(matched_target.get("platform") or "").strip().lower()
    if dev_plat and dev_plat != "ios":
        raise PermissionError(
            f"Physical iOS dispatch blocked: target platform '{dev_plat}' is not 'ios'."
        )
    app_id = str(config.get("id") or "").strip()
    steps = config.get("steps") or []
    registry = action_catalog.definitions(wb.RESEARCH)
    app_def = registry.get(app_id) if isinstance(registry, dict) else None
    if isinstance(app_def, dict):
        if app_def.get("executable_on_host") is False or app_def.get("unsupported") is True:
            raise PermissionError(f"Physical iOS dispatch blocked: app '{app_id}' is marked unsupported.")
        unresolved = {str(u) for u in (app_def.get("unresolved_actions") or ())}
        actions_by_id = {
            str(a.get("id") or ""): a
            for a in (app_def.get("actions") or [])
            if isinstance(a, dict)
        }
        for step in steps:
            if not isinstance(step, dict):
                continue
            act_id = str(step.get("action") or "").strip()
            if (
                step.get("supported") is False
                or step.get("unsupported") is True
                or act_id in unresolved
            ):
                raise PermissionError(
                    f"Physical iOS dispatch blocked: action '{app_id}.{act_id}' is flagged unsupported."
                )
            act_def = actions_by_id.get(act_id)
            if actions_by_id and act_def is None:
                raise PermissionError(
                    f"Physical iOS dispatch blocked: action '{app_id}.{act_id}' is not in the catalogue."
                )
            if isinstance(act_def, dict) and (
                act_def.get("supported") is False
                or act_def.get("unsupported") is True
                or act_def.get("deprecated") is True
                or act_def.get("executable_on_host") is False
                or str(act_def.get("status") or "").strip().lower() == "unsupported"
            ):
                raise PermissionError(
                    f"Physical iOS dispatch blocked: action '{app_id}.{act_id}' is flagged unsupported."
                )
    else:
        for step in steps:
            if isinstance(step, dict) and (
                step.get("supported") is False or step.get("unsupported") is True
            ):
                raise PermissionError(
                    f"Physical iOS dispatch blocked: action '{step.get('action')}' is flagged unsupported."
                )
    return True, matched_target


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
    owned_dispatch_verified = False
    target_platform = str(config.get("platform") or snap.get("platform") or "").strip().lower()
    if is_direct and config.get("normal_bench_sha256"):
        raise PermissionError("Direct local run cannot be combined with a supervised bench profile.")
    if config.get("normal_bench_sha256"):
        from puma_canvas.normal_bench import check_compiled, is_v2_profile, load_profile, target_profile
        outer_bench = load_profile(wb.DATA, project=wb.PROJECT)
        bench = target_profile(outer_bench, config.get("device_id"))
        check_compiled(config, serial, bench)
        from puma_canvas.normal_owned_dispatch import check as check_owned_dispatch
        check_owned_dispatch(config, serial, 'executor')
        owned_dispatch_verified = True
    elif is_direct:
        if wb.PREVIEW_ONLY:
            raise PermissionError("Direct local run is not available in Demo mode.")
        from puma_canvas.normal_owned_dispatch import check as check_owned_dispatch
        check_owned_dispatch(config, serial, 'executor')
        owned_dispatch_verified = True
    else:
        wb.require_qualified_physical_transport()
    target_did = str(config.get("device_id") or snap.get("device_id") or "").strip()
    from puma_canvas.test_device_registry import require_current_pledge
    pledge_verified = False
    with wb.transaction() as db:
        require_current_pledge(db, target_did, serial=serial)
        pledge_verified = True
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
    is_ios = target_platform == "ios" or any(
        str(m.get("platform") or "").strip().lower() == "ios" for m in matched_devs
    )
    allow_ios_execution = False
    matched_ios_target: dict | None = None
    if is_ios:
        allow_ios_execution, matched_ios_target = _verify_ios_dispatch_authorization(
            config,
            serial,
            target_did,
            matched_devs,
            owned_dispatch_verified=owned_dispatch_verified,
            pledge_verified=pledge_verified,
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
        if is_ios:
            hw_sha = _ios_direct_hardware_sha256(target_did, serial, matched_ios_target)
        else:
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
    if is_direct:
        try:
            _supersede_previous_direct_markers(wb.DATA, serials, attempt)
        except (OSError, ValueError, PermissionError, DeviceBusy):
            pass
    quarantine = begin(
        wb.DATA, serials, attempt,
        scenario_run_id=_srun_id, owned_plan_digest=_owned_digest,
        allow_same_run=_allow_same_run, direct_local_run=is_direct,
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    script = output_dir / "node_runner.py"
    runner_src = (wb.PROJECT / "action_runner.py").read_text(encoding="utf-8")
    # Never persist iOS signing capabilities/Team IDs inside node_runner.py on disk;
    # action_runner reads PUMA_IOS_* env vars directly in memory inside the child process.
    config_for_disk = copy.deepcopy(config)
    _signing_cap_keys = {
        "appium:xcodeOrgId", "xcodeOrgId",
        "appium:xcodeSigningId", "xcodeSigningId",
        "appium:updatedWDABundleId", "updatedWDABundleId",
    }
    _ns_defaults = config_for_disk.get("native_session_defaults")
    if isinstance(_ns_defaults, dict) and isinstance(_ns_defaults.get("desired_capabilities"), dict):
        for _sk in list(_ns_defaults["desired_capabilities"].keys()):
            if _sk in _signing_cap_keys:
                _ns_defaults["desired_capabilities"].pop(_sk, None)
    script.write_text(
        runner_src + "\n\nif __name__ == '__main__':\n    raise SystemExit(main(json.loads(" +
        repr(json.dumps(config_for_disk, ensure_ascii=False)) + ")))\n",
        encoding="utf-8",
    )
    cmd = [str(wb.PYTHON), "-X", "utf8", "-u", str(script), "--device", serial,
           "--output", str(output_dir), "--confirm-synthetic"]
    if is_ios and allow_ios_execution:
        cmd.append("--allow-ios-execution")
    log_path = output_dir / "console.log"
    termination_reason = ""
    process_env = {**os.environ, "PUMA_WORKBENCH_DATA": str(wb.DATA)}
    from contextlib import nullcontext
    if is_ios:
        port_owner = claim_devices([f"PUMA-IOS-WDA-PORT-{_ios_wda_port(serial)}"])
    elif bench:
        port_owner = claim_devices([f"PUMA-UIA2-PORT-{bench['system_port']}"])
    else:
        port_owner = nullcontext()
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
    if is_direct and _srun_id and _owned_digest and direct_hw_sha:
        retired = False
        if clean_exit:
            try:
                retired = bool(retire_direct_marker(
                    wb.DATA, quarantine, attempt,
                    scenario_run_id=_srun_id, owned_plan_digest=_owned_digest,
                    hardware_sha256=direct_hw_sha,
                ))
            except (OSError, ValueError, PermissionError):
                retired = False
        if not retired:
            try:
                _retire_direct_marker_on_session_exit(
                    wb.DATA, quarantine, attempt,
                    scenario_run_id=_srun_id, owned_plan_digest=_owned_digest,
                    hardware_sha256=direct_hw_sha,
                    clean_worker_exit=clean_exit,
                )
            except (OSError, ValueError, PermissionError):
                pass
    return _RunnerCompletion(rc, log_text, termination_reason)


def _validate_physical_dispatch_guards(config: dict, serial: str, output_dir: Path):
    """Shared fail-closed physical containment, ownership, pledge, and iOS authorization checks."""
    from scenario_engine import _derive_device_origin, _pending_reconciliations_for_devices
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
    owned_dispatch_verified = False
    target_platform = str(config.get("platform") or snap.get("platform") or "").strip().lower()
    if is_direct and config.get("normal_bench_sha256"):
        raise PermissionError("Direct local run cannot be combined with a supervised bench profile.")
    if config.get("normal_bench_sha256"):
        from puma_canvas.normal_bench import check_compiled, load_profile, target_profile
        outer_bench = load_profile(wb.DATA, project=wb.PROJECT)
        bench = target_profile(outer_bench, config.get("device_id"))
        check_compiled(config, serial, bench)
        from puma_canvas.normal_owned_dispatch import check as check_owned_dispatch
        check_owned_dispatch(config, serial, "executor")
        owned_dispatch_verified = True
    elif is_direct:
        if wb.PREVIEW_ONLY:
            raise PermissionError("Direct local run is not available in Demo mode.")
        from puma_canvas.normal_owned_dispatch import check as check_owned_dispatch
        check_owned_dispatch(config, serial, "executor")
        owned_dispatch_verified = True
    else:
        wb.require_qualified_physical_transport()
    target_did = str(config.get("device_id") or snap.get("device_id") or "").strip()
    from puma_canvas.test_device_registry import require_current_pledge
    pledge_verified = False
    with wb.transaction() as db:
        require_current_pledge(db, target_did, serial=serial)
        pledge_verified = True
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
    is_ios = target_platform == "ios" or any(
        str(m.get("platform") or "").strip().lower() == "ios" for m in matched_devs
    )
    allow_ios_execution = False
    matched_ios_target: dict | None = None
    if is_ios:
        allow_ios_execution, matched_ios_target = _verify_ios_dispatch_authorization(
            config,
            serial,
            target_did,
            matched_devs,
            owned_dispatch_verified=owned_dispatch_verified,
            pledge_verified=pledge_verified,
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
    serials = {serial}
    direct_hw_sha = ""
    if bench and bench.get("hardware_serial_sha256"):
        serials.add("physical-asset:" + bench["hardware_serial_sha256"])
    elif is_direct:
        if is_ios:
            hw_sha = _ios_direct_hardware_sha256(target_did, serial, matched_ios_target)
        else:
            from puma_canvas.normal_owned_dispatch import direct_hardware_sha256
            hw_sha = direct_hardware_sha256(target_did)
        if not hw_sha:
            raise PermissionError("Direct local run requires confirmed hardware serial identity.")
        direct_hw_sha = hw_sha
        serials.add("physical-asset:" + hw_sha)
    if not is_direct and receiving_id and receiving_id != target_did:
        serials.add(live_by_id[receiving_id].get("serial") or "")
    attempt = str(config.get("attempt_id") or output_dir.name)
    srun_id = prov.get("scenario_run_id") or (config.get("owned_plan_dispatch") or {}).get("run")
    owned_digest = (config.get("owned_plan_dispatch") or {}).get("digest")
    allow_same_run = False
    if is_direct and srun_id and owned_digest:
        allow_same_run = True
    elif outer_bench is not None and srun_id and owned_digest:
        from puma_canvas.normal_bench import is_v2_profile
        allow_same_run = bool(is_v2_profile(outer_bench))
    return {
        "bench": bench,
        "outer_bench": outer_bench,
        "is_direct": is_direct,
        "is_ios": is_ios,
        "allow_ios_execution": allow_ios_execution,
        "target_did": target_did,
        "serials": serials,
        "direct_hw_sha": direct_hw_sha,
        "attempt": attempt,
        "srun_id": srun_id,
        "owned_digest": owned_digest,
        "allow_same_run": allow_same_run,
    }


def execute_step_via_persistent_worker(
    worker_client,
    config: dict,
    serial: str,
    output_dir: Path,
    timeout_s: int,
    cancel_event: threading.Event,
) -> _RunnerCompletion:
    """Execute one step on a scoped PersistentSessionWorkerClient with full physical containment."""
    import action_runner
    from puma_canvas.normal_lifecycle import begin, finish

    guard = _validate_physical_dispatch_guards(config, serial, output_dir)
    is_direct = guard["is_direct"]
    bench = guard["bench"]
    attempt = guard["attempt"]
    srun_id = guard["srun_id"]
    owned_digest = guard["owned_digest"]
    direct_hw_sha = guard["direct_hw_sha"]
    if is_direct:
        try:
            _supersede_previous_direct_markers(wb.DATA, guard["serials"], attempt)
        except (OSError, ValueError, PermissionError, DeviceBusy):
            pass
    quarantine = begin(
        wb.DATA, guard["serials"], attempt,
        scenario_run_id=srun_id, owned_plan_digest=owned_digest,
        allow_same_run=guard["allow_same_run"], direct_local_run=is_direct,
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    is_driver_cap = action_runner._is_driver_capability(config)
    version = ""
    observed_build = ""
    android = ""
    if not guard["is_ios"]:
        prefix = ["adb", "-s", serial, "shell"]
        expected_hw_sha = bench["hardware_serial_sha256"] if bench else direct_hw_sha
        if expected_hw_sha:
            try:
                hardware = subprocess.check_output(
                    [*prefix, "getprop", "ro.serialno"], text=True, encoding="utf-8", timeout=8,
                ).strip()
            except (OSError, UnicodeError, subprocess.SubprocessError):
                hardware = ""
            if not hardware:
                try:
                    boot_hw = subprocess.check_output(
                        [*prefix, "getprop", "ro.boot.serialno"], text=True, encoding="utf-8", timeout=8,
                    ).strip()
                except (OSError, UnicodeError, subprocess.SubprocessError):
                    boot_hw = ""
                if boot_hw and boot_hw.casefold() not in {"unknown", "0123456789abcdef", "0000000000000000", "emulator", "none", "null"}:
                    hardware = boot_hw
            if not hardware or hashlib.sha256(hardware.encode("utf-8")).hexdigest() != expected_hw_sha:
                rc = action_runner._write_preflight_rejection(
                    config, output_dir.resolve(),
                    "The selected phone no longer matches its independently reviewed hardware identity.",
                )
                finish(wb.DATA, quarantine, attempt, stage="hardware_identity_mismatch", clean_worker_exit=False)
                return _RunnerCompletion(rc, "Hardware identity mismatch before worker step.", "preflight_blocked")
        if not is_driver_cap:
            package = subprocess.check_output(
                [*prefix, "dumpsys", "package", config["package"]],
                text=True, encoding="utf-8", errors="replace", timeout=15,
            )
            from puma_canvas.observer_collector import parse_dumpsys_package_version
            parsed_pkg = parse_dumpsys_package_version(package)
            req_ver = bool((config.get("policies") or {}).get("require_app_version", True))
            version = parsed_pkg["version_name"] if parsed_pkg["found"] else ""
            observed_build = parsed_pkg["version_code"] if parsed_pkg["found"] else ""
            if not version or (req_ver and version != config["version"]):
                msg = f"Install {config['name']} {config['version']} on the selected device."
                rc = action_runner._write_preflight_rejection(
                    config, output_dir.resolve(), msg, version, observed_build=observed_build,
                )
                finish(wb.DATA, quarantine, attempt, stage="app_version_mismatch", clean_worker_exit=False)
                return _RunnerCompletion(rc, msg, "preflight_blocked")
            target = config.get("exploratory_target_installation")
            if target:
                target_package = subprocess.check_output(
                    ["adb", "-s", target["serial"], "shell", "dumpsys", "package", config["package"]],
                    text=True, encoding="utf-8", errors="replace", timeout=15,
                )
                if not action_runner._matches_exploratory_installation(target_package, target):
                    msg = "Target installation changed after exploratory authorisation."
                    rc = action_runner._write_preflight_rejection(
                        config, output_dir.resolve(), msg, version, observed_build=observed_build,
                    )
                    finish(wb.DATA, quarantine, attempt, stage="exploratory_target_mismatch", clean_worker_exit=False)
                    return _RunnerCompletion(rc, msg, "preflight_blocked")
            approved = config.get("exploratory_installation")
            if approved and not action_runner._matches_exploratory_installation(package, approved):
                msg = "Installed application changed after exploratory authorisation."
                rc = action_runner._write_preflight_rejection(
                    config, output_dir.resolve(), msg, version, observed_build=observed_build,
                )
                finish(wb.DATA, quarantine, attempt, stage="exploratory_app_mismatch", clean_worker_exit=False)
                return _RunnerCompletion(rc, msg, "preflight_blocked")
        try:
            android = subprocess.check_output(
                [*prefix, "getprop", "ro.build.version.release"], text=True, timeout=10,
            ).strip()
        except (OSError, UnicodeError, subprocess.SubprocessError):
            android = ""
    cfg_for_worker = copy.deepcopy(config)
    if bench:
        bench_json = json.loads(json.dumps(bench, default=str))
        cfg_for_worker["_private_normal_bench_context"] = bench_json
    from scenario_engine import ExecutionStop
    if isinstance(cancel_event, ExecutionStop):
        with cancel_event.dispatch_lock:
            cancel_event.check_dispatch(device_id=guard["target_did"])
            cancel_event.runner_directories.add(output_dir)
    try:
        rc, log_text, termination_reason = worker_client.run_step(
            cfg_for_worker,
            output_dir,
            timeout_s=timeout_s,
            cancel_event=cancel_event,
            version=version,
            android=android,
            direct_hw_sha=direct_hw_sha,
            observed_build=observed_build,
            allow_ios_execution=bool(guard["allow_ios_execution"]),
        )
    finally:
        if isinstance(cancel_event, ExecutionStop):
            with cancel_event.dispatch_lock:
                cancel_event.runner_directories.discard(output_dir)
    clean_exit = bool((bench or is_direct) and rc == 0 and not termination_reason and not cancel_event.is_set())
    finish(
        wb.DATA, quarantine, attempt,
        stage=termination_reason or "persistent_worker_step_returned",
        clean_worker_exit=clean_exit,
    )
    return _RunnerCompletion(rc, log_text, termination_reason)


_REAL_PHYSICAL_NODE_EXECUTOR = _default_node_executor
