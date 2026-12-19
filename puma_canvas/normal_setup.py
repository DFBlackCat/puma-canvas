"""Offline preparation of reviewed Normal scope. No process, network or phone calls."""
from hashlib import sha256
import json
import re

from puma_canvas.normal_bench import CHROME, EXPECTED_VERSIONS, REVIEWABLE_CHROME, SUPPORTED


def has_exact_listener_fields(proof):
    return (proof.get("explicit_driver") == "uiautomator2" and all(
        isinstance(proof.get(key),str) and bool(re.fullmatch("[a-f0-9]{64}",proof[key]))
        for key in ("appium_cli_sha256","appium_command_sha256")))


def review_binding(*, roles, devices, proofs, runtime, registered, cleanup):
    """Compare independently retained imports with explicit actor roles; no run authorization."""
    if not isinstance(roles, list) or len(roles) not in (1, 2):
        raise ValueError("Choose one test phone or two distinct test phones.")
    if any(not isinstance(role, dict) or set(role) != {"label", "device_id"} for role in roles):
        raise ValueError("Each role requires its own name and selected registered phone.")
    ids = [role["device_id"] for role in roles]
    if any(not isinstance(did, str) or not re.fullmatch("[a-f0-9]{64}", did) for did in ids) or len(set(ids)) != len(ids):
        raise ValueError("Choose distinct exact registered hardware identities.")
    if any(not isinstance(role["label"], str) or not role["label"].strip() or len(role["label"]) > 80 for role in roles):
        raise ValueError("Give each role a short name.")
    if len({role["label"].strip().casefold() for role in roles}) != len(roles):
        raise ValueError("Use distinct role names.")
    if not isinstance(proofs, dict) or not set(proofs) <= set(ids):
        raise ValueError("Select only evidence for the assigned phones.")
    if not isinstance(runtime, dict):
        raise ValueError("An existing runtime record is required.")
    failures = []
    if runtime.get("lock_matches") is not True or runtime.get("puma_pin_matches") is not True:
        failures.append("The local installed PUMA pin or Windows runtime lock was not confirmed.")
    selected = []
    for role in roles:
        did = role["device_id"]
        phone = devices.get(did) or {}
        pending = cleanup.get(did)
        row = {"role":role["label"], "device":phone.get("alias") or "Selected test phone", "requirements":[]}
        req = row["requirements"]
        if phone.get("device_origin") != "physical" or phone.get("is_synthetic") or did not in registered:
            req.append("A current registered test-phone pledge is required.")
        if pending is not False:
            req.append("Independent cleanup must be resolved before this phone is reused.")
        claims = proofs.get(did)
        if not isinstance(claims, dict):
            req.append("Add an independently retained before-state and the host runtime observation.")
        else:
            if claims.get("device_id") != did or claims.get("active_epoch_id") != phone.get("active_epoch_id"):
                req.append("The supplied observation does not match this exact phone and registration.")
            if not has_exact_listener_fields(claims):
                req.append("Record the exact canonical Appium command, its CLI digest and its explicit driver scope.")
            if claims.get("runtime_versions") != EXPECTED_VERSIONS:
                req.append("The supplied existing Node, Appium and driver versions do not match the approved bench.")
            if (claims.get("action") != list(CHROME) or claims.get("url") != "about:blank"
                    or claims.get("signed_out_clean_offline_no_prompts") is not True):
                req.append("The proposed Chrome proof lacks the clean, signed-out, offline, no-prompt scope.")
            if (not isinstance(claims.get("before_state_sha256"), str)
                    or not re.fullmatch("[a-f0-9]{64}", claims["before_state_sha256"])):
                req.append("Retain and supply the exact before-state SHA-256.")
            endpoint = phone.get("serial") or ""
            transport = "wifi" if ":" in endpoint else "usb"
            expected = REVIEWABLE_CHROME[transport]
            observed = (str(claims.get("chrome_version") or ""), str(claims.get("chrome_build") or ""))
            recorded = next((p for p in phone.get("packages", []) if p.get("package") == "com.android.chrome"), {})
            if observed != (str(recorded.get("app_version") or ""), str(recorded.get("app_build") or "")):
                req.append("Recorded Chrome version or build changed or is missing; review the exact app metadata first.")
            if observed[0] != SUPPORTED[CHROME][1] and observed != expected:
                req.append("The supplied Chrome version is neither the provider pin nor this phone's scoped drift combination.")
            if (type(claims.get("appium_pid")) is not int or claims["appium_pid"] <= 0
                    or claims.get("loopback_port") != (4725 if transport == "wifi" and len(ids) == 2 else 4723)
                    or type(claims.get("system_port")) is not int or not 8200 <= claims["system_port"] <= 8299):
                req.append("Supply the existing, independently observed, isolated loopback listener and driver port.")
        selected.append(row)
    if len(ids) == 2 and all(isinstance(proofs.get(did), dict) for did in ids):
        left, right = (proofs[did] for did in ids)
        if (left.get("appium_pid") == right.get("appium_pid") or left.get("system_port") == right.get("system_port")
                or (":" in (devices.get(ids[0], {}).get("serial") or "")) == (":" in (devices.get(ids[1], {}).get("serial") or ""))):
            failures.append("The paired proof requires one distinct USB and one distinct Wi-Fi phone, with separate listeners and driver ports.")
    return {"state":"requirements_missing" if failures or any(r["requirements"] for r in selected) else "submitted_records_match",
            "run_authorized":False, "requires_independent_verification":True,
            "roles":selected, "requirements":failures}


def decode_proof(raw, retained_digest):
    if (not isinstance(raw, bytes) or len(raw) > 65536 or not isinstance(retained_digest, str)
            or not re.fullmatch("[a-f0-9]{64}", retained_digest) or sha256(raw).hexdigest() != retained_digest):
        raise ValueError("The setup observation does not match the separately retained SHA-256.")
    def unique(items):
        data = {}
        for key, value in items:
            if key in data:
                raise ValueError("The setup observation repeats a property.")
            data[key] = value
        return data
    claim = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(claim, dict) or claim.get("schema") != "canvas.normal-setup-observation/1":
        raise ValueError("Choose an independently collected Canvas Normal setup observation.")
    return claim


def generate_launch_profiles(*, roles, devices, proofs, runtime, registered, cleanup,
                             baselines, data_directory, runtime_lock_sha256, now, operator_approved_standard_lifecycle=False):
    """Produce exact existing Windows launch inputs, not driver or run authorization.

    The caller must retain/check the original independent observations. Loading
    these files still requires the ordinary host listener and handset checks.
    """
    from datetime import datetime, timedelta
    from ipaddress import IPv4Address
    from pathlib import PureWindowsPath
    from puma_canvas.normal_bench import SCHEMA, DUAL_SCHEMA, PUMA_PIN

    def require(ok, message):
        if not ok:
            raise ValueError(message)

    def digest(raw):
        return sha256(raw).hexdigest()

    def canonical(obj):
        return (json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()

    def fresh(value):
        if not isinstance(value, str):
            return False
        try:
            observed = datetime.fromisoformat(value)
            return observed.tzinfo is not None and timedelta(0) <= now - observed <= timedelta(minutes=15)
        except (ValueError, TypeError):
            return False

    def hexdigest(value):
        return isinstance(value, str) and bool(re.fullmatch("[a-f0-9]{64}", value))

    require(isinstance(now, datetime) and now.tzinfo is not None, "A qualified host review time is required.")
    review = review_binding(roles=roles, devices=devices, proofs=proofs, runtime=runtime,
                            registered=registered, cleanup=cleanup)
    require(review["state"] == "submitted_records_match", "Resolve the setup review requirements first.")
    require(isinstance(data_directory, str) and PureWindowsPath(data_directory).is_absolute()
            and not data_directory.startswith(("\\\\", "//"))
            and all(c not in data_directory for c in ('\r','\n','"','<','>','|','?','*')),
            "Choose a dedicated local Windows data folder.")
    require(hexdigest(runtime_lock_sha256), "An exact runtime lock digest is required.")
    require(operator_approved_standard_lifecycle is True,
            "Review and explicitly approve the standard lifecycle separately from the supplied observations.")
    ids = {role["device_id"] for role in roles}
    require(set(baselines) == ids and set(proofs) == ids, "Include exactly one original baseline for each reviewed phone.")
    outputs = {}
    selectors = {}
    anchors = {}
    for did in sorted(ids):
        phone, proof, raw = devices[did], proofs[did], baselines[did]
        endpoint = phone["serial"]
        kind = "wifi" if ":" in endpoint else "usb"
        suffix = "-" + kind if len(ids) == 2 else ""
        require(fresh(proof.get("observed_utc")), "The setup observation is missing or stale.")
        require(has_exact_listener_fields(proof),
                "Record the exact canonical Appium command, its CLI digest and its explicit driver scope.")
        hardware = proof.get("hardware_serial")
        require(isinstance(hardware, str) and bool(re.fullmatch("[A-Za-z0-9]{6,40}", hardware))
                and digest(hardware.encode()) == did, "The independently observed hardware identity does not match the selected role.")
        if kind == "usb":
            require(endpoint == hardware, "The USB endpoint does not match the approved hardware identity.")
            selectors["ReviewedProbeUsbSerial"] = hardware
        else:
            address, _, port = endpoint.partition(":")
            require(str(IPv4Address(address)) == address and port.isascii() and port.isdecimal()
                    and 1024 <= int(port) <= 65535, "The reviewed Wi-Fi endpoint is invalid.")
            selectors.update(ReviewedProbeWifiEndpoint=endpoint, ReviewedProbeHardwareSerial=hardware)
        require(isinstance(raw, bytes) and len(raw) <= 16384 and digest(raw) == proof["before_state_sha256"],
                "The original before-state bytes are missing or were changed.")
        before = json.loads(raw)
        require(isinstance(before, dict) and before.get("serial_sha256") == did and before.get("expected_action") == list(CHROME)
                and before.get("chrome_version") == proof.get("chrome_version")
                and str(before.get("chrome_build") or "") == proof.get("chrome_build")
                and all(before.get(key) is True for key in ("chrome_signed_out_clean_test_profile","chrome_ready_no_prompts","chrome_offline_test_scope"))
                and all(isinstance(before.get(key), dict) and before[key] for key in ("protected_policy","versioned_helpers")),
                "The retained baseline is incomplete or differs from the exact reviewed role and action.")
        files = proof.get("host_files")
        require(isinstance(files, dict) and set(files) == set(EXPECTED_VERSIONS), "Exact host runtime file evidence is required.")
        for name, record in files.items():
            require(isinstance(record, dict) and set(record) == {"path","version","sha256"}
                    and isinstance(record["path"],str) and PureWindowsPath(record["path"]).is_absolute()
                    and not record["path"].startswith(("\\\\", "//"))
                    and hexdigest(record["sha256"]) and record["version"] == EXPECTED_VERSIONS[name],
                    "An existing host runtime file record is missing or differs from the approved versions.")
        exploratory = proof["chrome_version"] != SUPPORTED[CHROME][1]
        if len(ids) == 2:
            require(exploratory, "This paired bench contract covers the two independently reviewed Chrome drift combinations only.")
        data = {"schema":SCHEMA, "data_dir":data_directory, "operator_approved_standard_lifecycle":True,
                "expires_utc":(now + timedelta(minutes=20)).isoformat(),"action":list(CHROME),
                "target_id":did,"target_serial":endpoint,"target_epoch":phone["active_epoch_id"],"hardware_serial_sha256":did,
                "appium_pid":proof["appium_pid"],"appium_command_sha256":proof["appium_command_sha256"],
                "appium_cli_sha256":proof["appium_cli_sha256"],
                "host_files":files,"system_port":proof["system_port"],"before_state_receipt_sha256":digest(raw),
                "runtime_lock_sha256":runtime_lock_sha256,"puma_ref":PUMA_PIN,"exploratory_chrome":exploratory}
        outputs[f"normal-bench-before{suffix}.json"] = raw
        outputs[f"normal-bench-profile{suffix}.json"] = canonical(data)
        anchors[kind + "_sha256"] = digest(outputs[f"normal-bench-profile{suffix}.json"])
    if len(ids) == 2:
        outputs["normal-bench-profile.json"] = canonical({"schema":DUAL_SCHEMA, **anchors})
    selectors["ReviewedBenchProfileSha256"] = digest(outputs["normal-bench-profile.json"])
    selectors["DataDir"] = data_directory
    return {"profiles":outputs, "launch_parameters":selectors, "run_authorized":False,
            "physical_readback_verified":False,
            "next_step":"Review the supplied independent observations; on launch Canvas rechecks the exact runtime, listener and scope."}
