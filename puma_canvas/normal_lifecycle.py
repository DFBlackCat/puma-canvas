"""Durable blocks for unattended reuse after a physical driver lifecycle begins."""
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import json
import os

from device_ownership import DeviceBusy, _held_claims


def _keys(serials):
    keys = sorted({sha256(serial.encode("utf-8")).hexdigest() for serial in serials if serial})
    if not keys:
        raise ValueError("No exact physical target for reconciliation.")
    return keys


def _write(path, value):
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(value, sort_keys=True, ensure_ascii=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def quarantine_root(profile):
    """Physical markers survive a candidate/profile swap in the current Windows account."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        if not base or not Path(base).is_absolute():
            raise PermissionError("The shared Windows phone quarantine directory is unavailable.")
        return Path(base) / "PumaCanvasPhysicalGuard"
    return Path(profile)


def _read_small(path, limit=65536):
    with path.open("rb") as handle:
        raw = handle.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Lifecycle record too large.")
    return raw


def _read_marker(path, expected_key):
    raw = _read_small(path, 8192)
    obj = json.loads(raw)
    if (not isinstance(obj, dict) or obj.get("device_sha256") != expected_key
            or not isinstance(obj.get("attempt"), str) or not obj["attempt"]
            or obj.get("stage") != "host_admitted_runner"
            or datetime.fromisoformat(obj.get("time", "")).tzinfo is None):
        raise ValueError("Incomplete marker")
    return obj, sha256(raw).hexdigest(), raw


def _read_absence_records(folder, asset_key):
    """Read legacy single .session-absence.json and append-only .session-absence.jsonl."""
    by_attempt = {}
    ordered = []
    legacy_path = folder / (asset_key + ".session-absence.json")
    log_path = folder / (asset_key + ".session-absence.jsonl")
    raw_records = []
    if legacy_path.is_file():
        obj = json.loads(_read_small(legacy_path, 16384))
        if not isinstance(obj, dict):
            raise ValueError("Malformed legacy session absence record.")
        raw_records.append(obj)
    if log_path.is_file():
        data = _read_small(log_path, 1_048_576)
        for line in data.splitlines():
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise ValueError("Malformed session absence journal record.")
            raw_records.append(obj)
    for rec in raw_records:
        attempt = rec.get("attempt")
        if not isinstance(attempt, str) or not attempt:
            raise ValueError("Session absence record is missing attempt.")
        if attempt in by_attempt:
            if by_attempt[attempt] != rec:
                raise ValueError("Conflicting session absence records for the same attempt.")
            continue
        by_attempt[attempt] = rec
        ordered.append(rec)
    return ordered, by_attempt


def _latest_session_absence(folder, asset_key, *, attempt=None):
    ordered, by_attempt = _read_absence_records(folder, asset_key)
    if attempt is not None:
        if attempt not in by_attempt:
            raise FileNotFoundError("No verified session absence record for the requested attempt.")
        return by_attempt[attempt]
    if not ordered:
        raise FileNotFoundError("No verified session absence record found.")
    return ordered[-1]


def _replace_marker(path, item):
    from secrets import token_hex
    tmp = path.parent / (path.name + "." + token_hex(8) + ".tmp")
    try:
        with tmp.open("xb") as out:
            out.write((json.dumps(item, sort_keys=True) + "\n").encode("ascii"))
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _direct_exit_log_path(folder):
    return folder / "direct-session-exit.jsonl"


def _read_direct_exit_records(folder):
    path = _direct_exit_log_path(folder)
    if not path.is_file():
        return []
    data = _read_small(path, 1_048_576)
    records = []
    for line in data.splitlines():
        if not line.strip():
            continue
        obj = json.loads(line)
        if not isinstance(obj, dict):
            raise ValueError("Malformed direct session exit record.")
        records.append(obj)
    return records


def _latest_direct_session_exit(folder, *, attempt, marker_shas, hardware_sha256, scenario_run_id, owned_plan_digest):
    matching = [
        rec for rec in _read_direct_exit_records(folder)
        if (rec.get("attempt") == attempt
            and rec.get("hardware_sha256") == hardware_sha256
            and rec.get("scenario_run_id") == scenario_run_id
            and rec.get("owned_plan_digest") == owned_plan_digest
            and rec.get("markers") == marker_shas)
    ]
    return matching[-1] if matching else None


def record_direct_session_exit(profile, *, serial, hardware_sha256, attempt, scenario_run_id,
                               owned_plan_digest, session_id_sha256, quit_returned,
                               action_returned_normally, session_absent_verified):
    """Append direct-local-run teardown observation bound to exact active .pending marker SHAs."""
    import re
    if (not isinstance(serial, str) or not serial
            or not isinstance(hardware_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", hardware_sha256)
            or not isinstance(attempt, str) or not attempt.strip()
            or not isinstance(scenario_run_id, str) or not scenario_run_id.strip()
            or not isinstance(owned_plan_digest, str) or not re.fullmatch(r"[a-f0-9]{64}", owned_plan_digest)):
        raise ValueError("Exact direct session exit identity fields are required.")
    sid_sha = str(session_id_sha256 or "")
    if sid_sha and not re.fullmatch(r"[a-f0-9]{64}", sid_sha):
        raise ValueError("session_id_sha256 must be a lowercase 64-hex SHA-256 or empty.")
    if session_absent_verified is True and not sid_sha:
        raise ValueError("Verified session absence requires session_id_sha256.")
    keys = _keys([serial, "physical-asset:" + hardware_sha256])
    folder = quarantine_root(profile) / "normal-lifecycle"
    with _held_claims(folder / "locks", keys):
        markers = {}
        for key in keys:
            obj, digest, _ = _read_marker(folder / (key + ".pending"), key)
            if (obj.get("attempt") != attempt
                    or obj.get("scenario_run_id") != scenario_run_id
                    or obj.get("owned_plan_digest") != owned_plan_digest
                    or obj.get("hardware_sha256") != hardware_sha256
                    or not isinstance(obj.get("keys"), list) or sorted(obj["keys"]) != keys):
                raise ValueError("Pending marker does not match this exact direct run attempt.")
            markers[key] = digest
        payload = {
            "schema": "canvas.direct-session-exit/1",
            "attempt": attempt,
            "scenario_run_id": scenario_run_id,
            "owned_plan_digest": owned_plan_digest,
            "hardware_sha256": hardware_sha256,
            "session_id_sha256": sid_sha,
            "markers": markers,
            "quit_returned": quit_returned is True,
            "action_returned_normally": action_returned_normally is True,
            "session_absent_verified": session_absent_verified is True,
            "recorded_utc": datetime.now(timezone.utc).isoformat(),
        }
        _write(_direct_exit_log_path(folder), payload)
        return payload


def direct_step_ready_to_continue(profile, *, serial, hardware_sha256, scenario_run_id, owned_plan_digest):
    """Return True iff no .pending markers exist or the exact same direct run exited cleanly with verified absence."""
    import re
    if (not isinstance(serial, str) or not serial
            or not isinstance(hardware_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", hardware_sha256)):
        return False
    folder = quarantine_root(profile) / "normal-lifecycle"
    keys = _keys([serial, "physical-asset:" + hardware_sha256])
    marker = lambda k: folder / (k + ".pending")
    existing = [k for k in keys if marker(k).exists()]
    if not existing:
        return True
    if (len(existing) != len(keys)
            or not isinstance(scenario_run_id, str) or not scenario_run_id.strip()
            or not isinstance(owned_plan_digest, str) or not re.fullmatch(r"[a-f0-9]{64}", owned_plan_digest)):
        return False
    try:
        prev_shas = {}
        prev_attempts = set()
        for key in keys:
            obj, digest, _ = _read_marker(marker(key), key)
            if (obj.get("scenario_run_id") != scenario_run_id
                    or obj.get("owned_plan_digest") != owned_plan_digest
                    or obj.get("hardware_sha256") != hardware_sha256
                    or not isinstance(obj.get("keys"), list) or sorted(obj["keys"]) != keys):
                return False
            prev_shas[key] = digest
            prev_attempts.add(obj["attempt"])
        if len(prev_attempts) != 1:
            return False
        prev_attempt = next(iter(prev_attempts))
        for key in keys:
            rows = [json.loads(line) for line in _read_small(folder / (key + ".jsonl"), 1_048_576).splitlines() if line.strip()]
            if not rows or rows[-1].get("attempt") != prev_attempt:
                return False
            prev_rows = [row for row in rows if row.get("attempt") == prev_attempt]
            if (prev_rows[-1].get("stage") != "host_runner_returned"
                    or prev_rows[-1].get("clean_worker_exit") is not True
                    or any(row.get("stage") != "host_admitted_runner" and row.get("clean_worker_exit") is not True for row in prev_rows)):
                return False
        evidence = _latest_direct_session_exit(
            folder, attempt=prev_attempt, marker_shas=prev_shas,
            hardware_sha256=hardware_sha256, scenario_run_id=scenario_run_id,
            owned_plan_digest=owned_plan_digest,
        )
        return bool(
            evidence
            and evidence.get("session_absent_verified") is True
            and evidence.get("quit_returned") is True
            and isinstance(evidence.get("session_id_sha256"), str)
            and re.fullmatch(r"[a-f0-9]{64}", evidence["session_id_sha256"])
        )
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        return False


def retire_direct_marker(profile, keys, attempt_id, *, scenario_run_id, owned_plan_digest, hardware_sha256):
    """Retire direct-local-run .pending markers only on fully verified clean exit; never for strict bench runs."""
    import re
    if (not isinstance(attempt_id, str) or not attempt_id.strip()
            or not isinstance(scenario_run_id, str) or not scenario_run_id.strip()
            or not isinstance(owned_plan_digest, str) or not re.fullmatch(r"[a-f0-9]{64}", owned_plan_digest)
            or not isinstance(hardware_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", hardware_sha256)):
        return False
    norm_keys = sorted({str(k) for k in (keys or []) if isinstance(k, str) and re.fullmatch(r"[a-f0-9]{64}", k)})
    asset_key = _keys(["physical-asset:" + hardware_sha256])[0]
    if len(norm_keys) < 2 or asset_key not in norm_keys:
        return False
    folder = quarantine_root(profile) / "normal-lifecycle"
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
                        or not isinstance(obj.get("keys"), list) or sorted(obj["keys"]) != norm_keys):
                    return False
                marker_shas[key] = digest
                rows = [json.loads(line) for line in _read_small(folder / (key + ".jsonl"), 1_048_576).splitlines() if line.strip()]
                if not rows or rows[-1].get("attempt") != attempt_id:
                    return False
                att_rows = [row for row in rows if row.get("attempt") == attempt_id]
                if (att_rows[-1].get("stage") != "host_runner_returned"
                        or att_rows[-1].get("clean_worker_exit") is not True
                        or any(row.get("stage") != "host_admitted_runner" and row.get("clean_worker_exit") is not True for row in att_rows)):
                    return False
            evidence = _latest_direct_session_exit(
                folder, attempt=attempt_id, marker_shas=marker_shas,
                hardware_sha256=hardware_sha256, scenario_run_id=scenario_run_id,
                owned_plan_digest=owned_plan_digest,
            )
            if not (
                evidence
                and evidence.get("quit_returned") is True
                and evidence.get("action_returned_normally") is True
                and evidence.get("session_absent_verified") is True
                and isinstance(evidence.get("session_id_sha256"), str)
                and re.fullmatch(r"[a-f0-9]{64}", evidence["session_id_sha256"])
            ):
                return False
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            return False
        now = datetime.now(timezone.utc).isoformat()
        for key in norm_keys:
            _write(folder / (key + ".jsonl"), {
                "attempt": attempt_id,
                "device_sha256": key,
                "time": now,
                "stage": "direct_run_marker_retired",
                "scenario_run_id": scenario_run_id,
                "owned_plan_digest": owned_plan_digest,
                "hardware_sha256": hardware_sha256,
                "retired_marker_sha256": marker_shas[key],
                "session_id_sha256": evidence["session_id_sha256"],
                "clean_worker_exit": True,
                "quit_returned": True,
                "action_returned_normally": True,
                "session_absent_verified": True,
            })
        for key in norm_keys:
            marker(key).unlink()
        return True


def direct_child_attempt_active(profile, *, serial, hardware_sha256, attempt, scenario_run_id, owned_plan_digest) -> bool:
    """Return True iff both endpoint and asset markers match this exact active direct attempt with no return row yet."""
    import re
    if (not isinstance(serial, str) or not serial
            or not isinstance(hardware_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", hardware_sha256)
            or not isinstance(attempt, str) or not attempt.strip()
            or not isinstance(scenario_run_id, str) or not scenario_run_id.strip()
            or not isinstance(owned_plan_digest, str) or not re.fullmatch(r"[a-f0-9]{64}", owned_plan_digest)):
        return False
    try:
        keys = _keys([serial, "physical-asset:" + hardware_sha256])
        if len(keys) != 2:
            return False
        folder = quarantine_root(profile) / "normal-lifecycle"
        for key in keys:
            marker_path = folder / (key + ".pending")
            if not marker_path.is_file():
                return False
            obj, _, _ = _read_marker(marker_path, key)
            if (obj.get("direct_local_run") is not True
                    or obj.get("attempt") != attempt
                    or obj.get("scenario_run_id") != scenario_run_id
                    or obj.get("owned_plan_digest") != owned_plan_digest
                    or obj.get("hardware_sha256") != hardware_sha256
                    or obj.get("stage") != "host_admitted_runner"
                    or not isinstance(obj.get("keys"), list)
                    or sorted(obj["keys"]) != keys):
                return False
            rows = [
                json.loads(line)
                for line in _read_small(folder / (key + ".jsonl"), 1_048_576).splitlines()
                if line.strip()
            ]
            att_rows = [row for row in rows if isinstance(row, dict) and row.get("attempt") == attempt]
            if (not att_rows
                    or not rows
                    or rows[-1].get("attempt") != attempt
                    or any(row.get("stage") != "host_admitted_runner" for row in att_rows)):
                return False
        return True
    except (OSError, ValueError, TypeError, AttributeError, KeyError, PermissionError):
        return False


def clear_direct_cleanup_hold(profile, *, serial, hardware_sha256, reason=""):
    """Clear non-bench Quick Run hold markers after operator acknowledgement, appending an audit event first."""
    import re
    if (not isinstance(serial, str) or not serial
            or not isinstance(hardware_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", hardware_sha256)):
        raise ValueError("An exact enrolled test phone is required.")
    if os.environ.get("PUMA_NORMAL_BENCH_PROFILE_SHA256"):
        raise PermissionError("Strict bench holds cannot be cleared through Quick Run.")
    loaded_bench = None
    try:
        from puma_canvas.normal_bench import load_profile
        import workbench as _wb
        loaded_bench = load_profile(profile, project=_wb.PROJECT)
    except PermissionError:
        loaded_bench = None
    except Exception:
        loaded_bench = None
    if loaded_bench is not None:
        raise PermissionError("Strict bench holds cannot be cleared through Quick Run.")
    keys = _keys([serial, "physical-asset:" + hardware_sha256])
    folder = quarantine_root(profile) / "normal-lifecycle"
    now = datetime.now(timezone.utc).isoformat()
    clean_reason = str(reason or "").strip()[:300] or "Operator acknowledged phone state"
    with _held_claims(folder / "locks", keys):
        pending_entries = []
        for key in keys:
            marker_path = folder / (key + ".pending")
            if not marker_path.exists():
                continue
            try:
                raw = _read_small(marker_path, 8192)
                obj = json.loads(raw)
            except (OSError, ValueError, TypeError) as error:
                raise ValueError("An existing hold marker is unreadable; refusing to clear it automatically.") from error
            if not isinstance(obj, dict):
                raise ValueError("An existing hold marker is invalid; refusing to clear it automatically.")
            if (obj.get("bench_profile_sha256")
                    or obj.get("normal_bench_sha256")
                    or obj.get("strict_bench") is True):
                raise PermissionError("Strict bench holds cannot be cleared through Quick Run.")
            prev_attempt = str(obj.get("attempt") or "")
            pending_entries.append((key, marker_path, prev_attempt))
        for key, marker_path, prev_attempt in pending_entries:
            _write(folder / (key + ".jsonl"), {
                "attempt": prev_attempt,
                "device_sha256": key,
                "time": now,
                "stage": "direct_hold_cleared_by_operator",
                "reason": clean_reason,
                "operator_reported": True,
                "independently_observed": False,
            })
        for _, marker_path, _ in pending_entries:
            marker_path.unlink()
    return {
        "cleared_keys": len(pending_entries),
        "serial_sha256": _keys([serial])[0],
        "hardware_sha256": hardware_sha256,
        "cleared_utc": now,
    }


def _verify_same_run_step(folder, keys, serials, *, scenario_run_id, owned_plan_digest, attempt_id, marker,
                          direct_local_run=False):
    import re
    if (not isinstance(scenario_run_id, str) or not scenario_run_id.strip()
            or not isinstance(owned_plan_digest, str) or not re.fullmatch(r"[a-f0-9]{64}", owned_plan_digest)):
        raise DeviceBusy("Same-run continuation requires an exact scenario_run_id and owned_plan_digest.")
    explicit_assets = [s for s in serials if isinstance(s, str) and s.startswith("physical-asset:")]
    if (len(explicit_assets) != 1 or not re.fullmatch(r"physical-asset:[a-f0-9]{64}", explicit_assets[0])
            or len(keys) < 2):
        raise DeviceBusy("Same-run continuation requires dual endpoint and physical-asset markers.")
    hw_sha = explicit_assets[0].split(":", 1)[1]
    asset_key = _keys([explicit_assets[0]])[0]
    if asset_key not in keys:
        raise DeviceBusy("Same-run continuation asset marker mismatch.")
    if not all(marker(k).exists() for k in keys):
        raise DeviceBusy("Incomplete existing pending markers; reconcile the test phone before another step.")
    prev_markers = {}
    prev_shas = {}
    prev_attempts = set()
    for key in keys:
        try:
            obj, digest, _ = _read_marker(marker(key), key)
        except (OSError, ValueError, TypeError, AttributeError) as error:
            raise DeviceBusy("Existing pending marker is unreadable or corrupt; quarantine remains.") from error
        if (obj.get("scenario_run_id") != scenario_run_id
                or obj.get("owned_plan_digest") != owned_plan_digest):
            raise DeviceBusy("A previous physical lifecycle has a different run or plan digest. Reconcile the test phone before another run.")
        if obj.get("hardware_sha256") != hw_sha:
            raise DeviceBusy("Existing pending marker belongs to a different physical asset.")
        if not isinstance(obj.get("keys"), list) or sorted(obj["keys"]) != keys:
            raise DeviceBusy("Existing pending marker endpoint binding is missing or differs from this step.")
        prev_markers[key] = obj
        prev_shas[key] = digest
        prev_attempts.add(obj["attempt"])
    if len(prev_attempts) != 1:
        raise DeviceBusy("Conflicting pending markers across endpoint and asset; quarantine remains.")
    prev_attempt = next(iter(prev_attempts))
    if attempt_id == prev_attempt:
        raise DeviceBusy("Duplicate attempt ID cannot reuse an active step marker.")
    for key in keys:
        try:
            rows = [json.loads(line) for line in _read_small(folder / (key + ".jsonl"), 1_048_576).splitlines() if line.strip()]
        except (OSError, ValueError, TypeError) as error:
            raise DeviceBusy("Previous lifecycle journal could not be verified; quarantine remains.") from error
        if not rows or rows[-1].get("attempt") != prev_attempt:
            raise DeviceBusy("Previous step journal does not match the active pending marker.")
        prev_rows = [row for row in rows if row.get("attempt") == prev_attempt]
        if (prev_rows[-1].get("stage") != "host_runner_returned"
                or prev_rows[-1].get("clean_worker_exit") is not True
                or any(row.get("stage") != "host_admitted_runner" and row.get("clean_worker_exit") is not True for row in prev_rows)):
            raise DeviceBusy("The previous step on this phone did not exit cleanly; quarantine remains.")
    if direct_local_run:
        try:
            evidence = _latest_direct_session_exit(
                folder, attempt=prev_attempt, marker_shas=prev_shas,
                hardware_sha256=hw_sha, scenario_run_id=scenario_run_id,
                owned_plan_digest=owned_plan_digest,
            )
        except (OSError, ValueError, TypeError) as error:
            raise DeviceBusy("Direct session exit record for the previous step is unreadable; quarantine remains.") from error
        if (not evidence
                or evidence.get("session_absent_verified") is not True
                or evidence.get("quit_returned") is not True
                or not isinstance(evidence.get("session_id_sha256"), str)
                or not re.fullmatch(r"[a-f0-9]{64}", evidence["session_id_sha256"])):
            raise DeviceBusy("Verified direct session absence for the previous step is missing; quarantine remains.")
        return prev_attempt, prev_shas, hw_sha
    try:
        evidence = _latest_session_absence(folder, asset_key, attempt=prev_attempt)
    except (OSError, ValueError, TypeError) as error:
        raise DeviceBusy("Verified session absence for the previous step is missing or conflicting.") from error
    if (evidence.get("status") != "invalid_session_id"
            or evidence.get("source") != "exact_owned_webdriver_session_readback"
            or evidence.get("same_listener_verified") is not True
            or evidence.get("hardware_sha256") != hw_sha
            or evidence.get("attempt") != prev_attempt
            or not isinstance(evidence.get("markers"), dict)
            or any(evidence["markers"].get(k) != prev_shas[k] for k in keys)):
        raise DeviceBusy("Verified session absence does not bind the previous step's exact pending markers.")
    return prev_attempt, prev_shas, hw_sha


def begin(profile, serials, attempt_id, *, scenario_run_id=None, owned_plan_digest=None, allow_same_run=False,
          direct_local_run=False):
    import re
    if not isinstance(attempt_id, str) or not attempt_id.strip():
        raise ValueError("An exact attempt identifier is required.")
    folder = quarantine_root(profile) / "normal-lifecycle"
    keys = _keys(serials)
    explicit_assets = [s for s in serials if isinstance(s, str) and s.startswith("physical-asset:")]
    hw_sha = (explicit_assets[0].split(":", 1)[1]
              if len(explicit_assets) == 1 and re.fullmatch(r"physical-asset:[a-f0-9]{64}", explicit_assets[0])
              else None)
    bench_token = os.environ.get("PUMA_NORMAL_BENCH_PROFILE_SHA256", "") if not direct_local_run else ""
    with _held_claims(folder / "locks", keys):
        marker = lambda k: folder / (k + ".pending")
        existing = [key for key in keys if marker(key).exists()]
        now = datetime.now(timezone.utc).isoformat()
        if existing:
            if not allow_same_run:
                raise DeviceBusy("This phone is on hold because an earlier run has no verified cleanup record. Check the phone before running again.")
            prev_attempt, prev_shas, verified_hw = _verify_same_run_step(
                folder, keys, serials,
                scenario_run_id=scenario_run_id,
                owned_plan_digest=owned_plan_digest,
                attempt_id=attempt_id,
                marker=marker,
                direct_local_run=bool(direct_local_run),
            )
            for key in keys:
                item = {
                    "attempt": attempt_id,
                    "device_sha256": key,
                    "time": now,
                    "stage": "host_admitted_runner",
                    "direct_local_run": bool(direct_local_run),
                    "scenario_run_id": scenario_run_id,
                    "owned_plan_digest": owned_plan_digest,
                    "hardware_sha256": verified_hw,
                    "keys": keys,
                    "previous_attempt": prev_attempt,
                    "previous_marker_sha256": prev_shas[key],
                }
                if bench_token:
                    item["strict_bench"] = True
                    item["bench_profile_sha256"] = bench_token
                _replace_marker(marker(key), item)
                _write(folder / (key + ".jsonl"), item)
            return keys
        if allow_same_run and (
            not isinstance(scenario_run_id, str) or not scenario_run_id.strip()
            or not isinstance(owned_plan_digest, str) or not re.fullmatch(r"[a-f0-9]{64}", owned_plan_digest)
        ):
            raise ValueError("Same-run lifecycle requires an exact scenario_run_id and owned_plan_digest.")
        for key in keys:
            item = {
                "attempt": attempt_id,
                "device_sha256": key,
                "time": now,
                "stage": "host_admitted_runner",
                "direct_local_run": bool(direct_local_run),
            }
            if bench_token:
                item["strict_bench"] = True
                item["bench_profile_sha256"] = bench_token
            if scenario_run_id is not None:
                item["scenario_run_id"] = scenario_run_id
            if owned_plan_digest is not None:
                item["owned_plan_digest"] = owned_plan_digest
            if scenario_run_id is not None and owned_plan_digest is not None and hw_sha is not None:
                item["hardware_sha256"] = hw_sha
                item["keys"] = keys
            with marker(key).open("xb") as out:
                out.write((json.dumps(item, sort_keys=True) + "\n").encode("ascii"))
                out.flush()
                os.fsync(out.fileno())
            _write(folder / (key + ".jsonl"), item)
    return keys


def finish(profile, keys, attempt_id, *, stage, clean_worker_exit=False):
    folder = quarantine_root(profile) / "normal-lifecycle"
    for key in keys:
        _write(folder / (key + ".jsonl"), {"attempt": attempt_id, "device_sha256": key,
            "time": datetime.now(timezone.utc).isoformat(), "stage": stage,
            "independent_cleanup_verified": False, "clean_worker_exit":clean_worker_exit is True})
    # Intentionally no unlock here. A process result or remote quit reply does
    # not establish exact post-session handset state.


def review_status(profile, *, serial, hardware_sha256):
    """Read selected endpoint and stable asset markers; never clear or contact either."""
    import re
    if not serial or not re.fullmatch(r"[a-f0-9]{64}", hardware_sha256):
        raise ValueError("An exact enrolled test phone is required.")
    folder = quarantine_root(profile) / "normal-lifecycle"
    asset = "physical-asset:" + hardware_sha256
    stable = _keys([asset])[0]
    items = {}
    for key in _keys([serial, asset]):
        try:
            with (folder / (key + ".pending")).open("rb") as record:
                raw = record.read(8193)
            obj = json.loads(raw) if len(raw) <= 8192 else {}
            if (obj.get("device_sha256") != key or not isinstance(obj.get("attempt"), str)
                    or not obj["attempt"] or obj.get("stage") != "host_admitted_runner"
                    or datetime.fromisoformat(obj.get("time", "")).tzinfo is None):
                raise ValueError("Incomplete marker")
            items[key] = {"attempt":obj["attempt"], "admitted_utc":obj["time"],
                          "marker_sha256":sha256(raw).hexdigest()}
        except FileNotFoundError:
            continue
        except (OSError, ValueError, TypeError, AttributeError):
            return {"state":"conflicting_or_unreadable", "quarantine_pending":True, "reuse_authorized":False}
    if not items:
        return {"state":"no_marker_found", "quarantine_pending":False, "reuse_authorized":False}
    if stable not in items or any(value["attempt"] != items[stable]["attempt"] for value in items.values()):
        return {"state":"conflicting_or_unreadable", "quarantine_pending":True, "reuse_authorized":False}
    return {"state":"needs_independent_cleanup_review", "quarantine_pending":True,
            "reuse_authorized":False, "admission":items[stable], "hardware_sha256":hardware_sha256}


def historical_cleanup_attempt(db, *, scenario_run_id, receipt_id, device):
    """Join existing history only. No handset, lifecycle files or inferred attempt."""
    import re

    from .engine.run_history import _recorded_execution_channel

    if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,239}", scenario_run_id)
            or not re.fullmatch(r"cr-[a-f0-9]{64}", receipt_id)
            or device.get("recorded_device_kind") != "physical"
            or device.get("pending_reconciliation_count")):
        return None
    row = db.execute("""
        SELECT r.state, r.fitness_json, a.execution_channel, a.actor_device_id,
               a.actor_epoch_id, n.device_id, a.output_key,
               (SELECT count(*) FROM canvas_execution_receipts b
                WHERE b.scenario_run_id=a.scenario_run_id AND b.node_id=a.node_id),
               EXISTS (SELECT 1 FROM canvas_execution_receipts b
                       WHERE b.scenario_run_id=a.scenario_run_id AND b.execution_channel <> 'physical'),
               EXISTS (SELECT 1 FROM canvas_execution_receipts b
                       WHERE b.receipt_id <> a.receipt_id AND b.actor_device_id=a.actor_device_id
                         AND b.output_key=a.output_key)
        FROM canvas_execution_receipts a
        JOIN scenario_runs r ON r.id=a.scenario_run_id
        JOIN scenario_node_runs n ON n.scenario_run_id=r.id AND n.node_id=a.node_id
        WHERE a.scenario_run_id=? AND a.receipt_id=?
    """, (scenario_run_id, receipt_id)).fetchone()
    if not row:
        return None
    state, raw_fit, channel, actor, epoch, node_actor, attempt, count, mixed, duplicate = row
    if (state not in {"completed", "completed_with_review", "failed", "cancelled"}
            or channel != "physical" or count != 1 or mixed or duplicate
            or not re.fullmatch(r"[a-f0-9]{64}", actor)
            or actor != node_actor or actor != device["id"]
            or not epoch or epoch != device.get("active_epoch_id")
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,239}", attempt)):
        return None
    try:
        fit = json.loads(raw_fit)
    except (TypeError, ValueError):
        return None
    if (not isinstance(fit, dict) or fit.get("rehearsal_fixture")
            or _recorded_execution_channel(fit) != "physical"):
        return None
    # For the pinned scheduler this retained output key is the exact host lifecycle
    # attempt. A caller still has to match the current marker, never the native result ID.
    return attempt


def review_cleanup_receipt(status, *, baseline_bytes, baseline_sha256, post_bytes, independently_retained_sha256):
    """Review supplied bytes only. A match is not proof of observer identity or permission to unlock."""
    import re
    closed = {"status": "not_matched", "reuse_authorized": False, "marker_changed": False}

    def checked(raw, digest):
        if (not isinstance(raw, bytes) or len(raw) > 65536 or not isinstance(digest, str)
                or not re.fullmatch(r"[a-f0-9]{64}", digest) or sha256(raw).hexdigest() != digest):
            raise ValueError("A separately retained exact SHA-256 is required.")
        def unique(items):
            seen = {}
            for key, value in items:
                if key in seen:
                    raise ValueError("Receipt repeats a property.")
                seen[key] = value
            return seen
        obj = json.loads(raw, object_pairs_hook=unique)
        if not isinstance(obj, dict):
            raise ValueError("Expected a structured receipt.")
        return obj

    try:
        if status.get("state") != "needs_independent_cleanup_review":
            raise ValueError("An exact, intact pending review is required.")
        pending = status["admission"]
        before = checked(baseline_bytes, baseline_sha256)
        after = checked(post_bytes, independently_retained_sha256)
        for actual, expected in (
            (after["schema"], "canvas.normal-cleanup-observation/1"),
            (after["hardware_sha256"], status["hardware_sha256"]),
            (before["serial_sha256"], status["hardware_sha256"]),
            (after["attempt"], pending["attempt"]),
            (after["marker_sha256"], pending["marker_sha256"]),
            (after["before_sha256"], baseline_sha256),
        ):
            if actual != expected:
                raise ValueError("The cleanup evidence does not identify this exact attempt and handset.")
        observed = datetime.fromisoformat(after["observed_utc"])
        if observed <= datetime.fromisoformat(pending["admitted_utc"]):
            raise ValueError("The cleanup observation must follow the actual host admission.")
        if after["owned_session_absent"] is not True or after["unplanned_activity_absent"] is not True:
            raise ValueError("Unresolved session or unexpected activity remains.")
        for key in ("protected_policy", "versioned_helpers"):
            value = before[key]
            if not isinstance(value, dict) or not value or after[key] != value:
                raise ValueError("Captured post-run policy or helper versions differ from the baseline.")
        refs = [after[k] for k in ("observer_reference", "reviewer_reference", "app_outcome_reference")]
        if (any(not isinstance(item, str) or not item.strip() or len(item) > 256 for item in refs)
                or refs[0].strip().casefold() == refs[1].strip().casefold()):
            raise ValueError("Distinct observer/reviewer references and the app observation are required.")
    except (ValueError, TypeError, KeyError, AttributeError):
        return closed | {"message":"Missing, changed, unrelated or inconclusive cleanup records. Existing quarantine remains."}
    return closed | {"status":"matching_records_need_independent_confirmation",
                     "message":"The submitted records match. Verify the independent observation and reviewer before reuse; quarantine remains."}


def record_session_absence(profile, *, serial, hardware_sha256, attempt, cleanup, quit_returned_utc, machine_before):
    """Persist only hashes and the observed boundary to append-only JSONL, outside run/export trees."""
    import re
    if (cleanup.get("status") != "invalid_session_id"
            or cleanup.get("source") != "exact_owned_webdriver_session_readback"
            or cleanup.get("same_listener_verified") is not True
            or any(not re.fullmatch(r"[a-f0-9]{64}",cleanup.get(key) or "")
                   for key in ("session_sha256","listener_identity_sha256"))):
        raise ValueError("Exact owned session absence was not established.")
    if (not isinstance(machine_before,dict) or machine_before.get("schema")!="canvas.normal-machine-readback/1"
            or machine_before.get("hardware_sha256")!=hardware_sha256
            or machine_before.get("endpoint_sha256")!=sha256(serial.encode()).hexdigest()
            or not machine_before.get("active_epoch_id")):
        raise ValueError("A genuinely retained exact initial machine observation is required.")
    machine_sha=sha256(json.dumps(machine_before,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    keys=_keys([serial,"physical-asset:"+hardware_sha256])
    folder=quarantine_root(profile)/"normal-lifecycle"
    with _held_claims(folder/"locks",keys):
        markers={}
        for key in keys:
            with (folder/(key+".pending")).open("rb") as f:
                raw=f.read(8193)
            row=json.loads(raw) if len(raw)<=8192 else {}
            if row.get("attempt")!=attempt or row.get("device_sha256")!=key:
                raise ValueError("Pending session is not for this exact host-owned attempt.")
            markers[key]=sha256(raw).hexdigest()
        asset_key=_keys(["physical-asset:"+hardware_sha256])[0]
        payload={k:cleanup[k] for k in ("status","source","same_listener_verified","session_sha256","listener_identity_sha256","observed_utc")}
        payload.update(attempt=attempt,hardware_sha256=hardware_sha256,markers=markers,
                       quit_returned_utc=quit_returned_utc,machine_before_sha256=machine_sha)
        _, by_attempt = _read_absence_records(folder, asset_key)
        if attempt in by_attempt:
            if by_attempt[attempt] == payload:
                return payload
            raise ValueError("Conflicting session absence evidence already exists for this attempt.")
        log_path = folder / (asset_key + ".session-absence.jsonl")
        _write(log_path, payload)
        return payload


def retire_routine_marker(profile, *, serial, hardware_sha256, machine_before, read_machine_state,
                          operator_review, now):
    """Retire exact markers only after explicit review of normal machine-backed cleanup.

    Caller must supply separately collected machine observation records from the
    same enrollment, never an operator's assertion. This is not auto-invoked.
    """
    from puma_canvas.normal_reuse import verify_routine_cleanup
    import sqlite3
    from contextlib import closing
    if not serial or not isinstance(hardware_sha256,str) or len(hardware_sha256)!=64:
        raise ValueError("An exact physical identity is required.")
    folder=quarantine_root(profile)/"normal-lifecycle"
    asset_key=_keys(["physical-asset:"+hardware_sha256])[0]
    keys=_keys([serial,"physical-asset:"+hardware_sha256])
    with _held_claims(folder/"locks",keys):
        def small(path,limit=65536):
            with path.open("rb") as f:
                raw=f.read(limit+1)
            if len(raw)>limit:
                raise ValueError("Lifecycle record too large.")
            return raw
        evidence = _latest_session_absence(folder, asset_key)
        before_sha=sha256(json.dumps(machine_before,sort_keys=True,separators=(",",":")).encode()).hexdigest()
        if evidence.get("hardware_sha256")!=hardware_sha256 or evidence.get("machine_before_sha256")!=before_sha:
            raise ValueError("The private session observation belongs to another handset or exact initial machine state.")
        current={}
        for key in keys:
            raw=small(folder/(key+".pending"),8192)
            obj=json.loads(raw)
            if (evidence["markers"].get(key)!=sha256(raw).hexdigest() or obj.get("attempt")!=evidence["attempt"]
                    or obj.get("device_sha256")!=key):
                raise ValueError("Current pending marker differs from the independent session readback.")
            # A host process exit code cannot prove device cleanup, but must
            # corroborate an already independently observed exact session end.
            rows=[json.loads(line) for line in small(folder/(key+".jsonl")).splitlines() if line]
            late=[row for row in rows if row.get("attempt")==evidence["attempt"]]
            if (not late or late[-1].get("stage")!="host_runner_returned"
                    or late[-1].get("clean_worker_exit") is not True):
                raise ValueError("Host runner was interrupted or did not finish normally.")
            current[key]=raw
        prior={"attempt":evidence["attempt"],"hardware_sha256":hardware_sha256,
               "marker_sha256":evidence["markers"][asset_key],"session_sha256":evidence["session_sha256"],
               "listener_identity_sha256":evidence["listener_identity_sha256"],"epoch":machine_before.get("active_epoch_id"),
               "machine_before":machine_before,"driver_quit_returned":True,"interrupted":False,"owned_worker_ended":True,
               "last_session_evidence_utc":evidence["quit_returned_utc"]}
        result=verify_routine_cleanup(prior=prior,expected_hardware=hardware_sha256,
            expected_marker_sha256=prior["marker_sha256"],read_session_state=lambda:evidence,
            read_machine_state=read_machine_state,operator_review=operator_review,now=now)
        if result["status"]!="routine_cleanup_evidence_reviewed":
            return result
        # Audit first. Exact current marker bytes cannot change while both owner
        # locks are held. A crash after commit but during file retirement is
        # fail-closed: any marker left in place still blocks a later begin.
        with closing(sqlite3.connect(folder/"cleanup-audit.sqlite3")) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS retired (site_marker_sha256 TEXT PRIMARY KEY,
                       attempt TEXT NOT NULL, reviewed_utc TEXT NOT NULL, evidence TEXT NOT NULL, marker_bytes TEXT NOT NULL)""")
            db.execute("INSERT INTO retired VALUES(?,?,?,?,?)",
                       (prior["marker_sha256"],prior["attempt"],operator_review["reviewed_utc"],
                        json.dumps(evidence,sort_keys=True),json.dumps({k:v.hex() for k,v in current.items()},sort_keys=True)))
        for key in keys:
            (folder/(key+".pending")).unlink()
        (folder/(asset_key+".session-absence.json")).unlink(missing_ok=True)
        (folder/(asset_key+".session-absence.jsonl")).unlink(missing_ok=True)
        return result | {"status":"routine_cleanup_markers_retired","marker_changed":True,"reuse_authorized":False}


def routine_review_inputs(profile, *, serial, hardware_sha256):
    """Read bound private evidence for a local operator preview, not authorization."""
    import re
    if not isinstance(hardware_sha256,str) or not re.fullmatch(r"[a-f0-9]{64}",hardware_sha256):
        raise ValueError("Use a currently enrolled exact physical phone.")
    folder=quarantine_root(profile)/"normal-lifecycle"
    stable=_keys(["physical-asset:"+hardware_sha256])[0]
    keys=_keys([serial,"physical-asset:"+hardware_sha256])
    def read(path, maximum):
        with path.open("rb") as f:
            raw=f.read(maximum+1)
        if len(raw)>maximum:
            raise ValueError("Private cleanup record too large.")
        return raw
    with _held_claims(folder/"locks",keys):
        evidence = _latest_session_absence(folder, stable)
        if evidence.get("hardware_sha256")!=hardware_sha256 or evidence.get("status")!="invalid_session_id":
            raise ValueError("No exact owned driver-session absence was recorded; retain quarantine.")
        for key in keys:
            raw=read(folder/(key+".pending"),8192)
            obj=json.loads(raw)
            if obj.get("attempt")!=evidence.get("attempt") or obj.get("device_sha256")!=key or sha256(raw).hexdigest()!=evidence.get("markers",{}).get(key):
                raise ValueError("The same pending phone and attempt cannot be established.")
            rows=[json.loads(line) for line in read(folder/(key+".jsonl"),65536).splitlines() if line]
            recent=[row for row in rows if row.get("attempt")==evidence["attempt"]]
            if (not recent or recent[-1].get("stage")!="host_runner_returned" or recent[-1].get("clean_worker_exit") is not True):
                raise ValueError("The owned worker did not exit normally; retain quarantine.")
        roots=[Path(profile)]
        versions=Path(profile)/"reviewed-inputs"
        if versions.is_dir() and not versions.is_symlink():
            staged=[folder for folder in versions.iterdir() if folder.is_dir() and not folder.is_symlink()
                    and re.fullmatch(r"[a-f0-9]{64}",folder.name)]
            if len(staged)>128:
                raise ValueError("Too many staged input revisions to qualify the original baseline.")
            roots.extend(staged)
        options=[root/name for root in roots for name in (
            "normal-bench-before.json", "normal-bench-before-usb.json", "normal-bench-before-wifi.json")]
        before=None
        for item in options:
            if not item.is_file():
                continue
            candidate=json.loads(read(item,16384)).get("machine_observation")
            if not isinstance(candidate,dict):
                continue
            canonical=json.dumps(candidate,sort_keys=True,separators=(",",":")).encode()
            if (candidate.get("hardware_sha256")==hardware_sha256 and sha256(canonical).hexdigest()==evidence.get("machine_before_sha256")):
                if before is not None and before != candidate:
                    raise ValueError("Conflicting matching initial observation; retain quarantine.")
                before=candidate
        if before is None:
            raise ValueError("The original reviewed machine observation is not available; retain quarantine.")
    return before,evidence,evidence["markers"][stable]
