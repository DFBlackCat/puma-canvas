"""Exact, short-lived isolated Windows bench profile for the first Normal proof.

This is not a general driver approval. The operator owns each pinned Appium listener
and independently records the before-state of each dedicated test handset. No setting, package or handset command lives in this module.
"""
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess

SCHEMA = "canvas.windows-normal-bench/1"
DUAL_SCHEMA = "canvas.windows-normal-bench-pair/1"
V2_SCHEMA = "canvas.windows-normal-bench/2"
APPROVED_PORT_RANGE = range(4723, 4800)
ACTION = ("settings", "get_brightness")
CHROME = ("google_chrome", "visit_url_new_tab")
REVIEWABLE_CHROME = {
    "usb": ("152.0.7977.75", "797707504"),
    "wifi": ("159.0.8154.58", "815405804"),
}
_UNIQUE_TARGET_KEYS = (
    "target_id",
    "hardware_serial_sha256",
    "target_serial",
    "appium_pid",
    "appium_port",
    "system_port",
    "before_state_receipt_sha256",
)
_COMMIT_HEX = re.compile(r"[a-f0-9]{40}")
_BEFORE_BASENAME = re.compile(r"normal-bench-before(?:-[A-Za-z0-9_-]{1,64})?\.json")
_V2_TOP_REQUIRED = {
    "schema",
    "data_dir",
    "operator_approved_standard_lifecycle",
    "expires_utc",
    "runtime_lock_sha256",
    "puma_ref",
    "targets",
}
_V2_TOP_OPTIONAL = {
    "allowed_actions",
    "owned_plan_digest",
    "allow_edges",
    "allow_blueprint",
    "allow_capture_screenshot",
    "allow_recipient_scope",
    "allowed_recipient_scopes",
    "exploratory_chrome",
}
_V2_TARGET_REQUIRED = {
    "target_id",
    "target_serial",
    "target_epoch",
    "hardware_serial_sha256",
    "appium_pid",
    "appium_port",
    "appium_command_sha256",
    "appium_cli_sha256",
    "host_files",
    "system_port",
    "before_state_receipt_sha256",
}
_V2_TARGET_OPTIONAL = {
    "before_state_file",
    "profile_sha256",
    "exploratory_chrome",
    "reviewed_chrome_build",
}
_V2_ACTION_REQUIRED = {"app_id", "action_id", "package", "version", "commit"}
_V2_ACTION_OPTIONAL = {
    "module",
    "class_name",
    "inputs",
    "capture_screenshot",
    "recipient_scope",
    "device_id",
    "app_build",
    "require_app_version",
}
_MAX_V1_PROFILE_BYTES = 16_384
_MAX_V2_PROFILE_BYTES = 131_072


def _reviewable_chrome(profile):
    return REVIEWABLE_CHROME["wifi" if ":" in profile["target_serial"] else "usb"]

SUPPORTED = {ACTION: ("com.android.settings", "16", {}), CHROME: ("com.android.chrome", "157.0.8103.80", {"url_string": "about:blank"})}
ENTRYPOINTS = {
    ACTION: ("puma.apps.android.settings.settings", "AndroidSettings"),
    CHROME: ("puma.apps.android.google_chrome.google_chrome", "GoogleChrome"),
}
PUMA_PIN = "2692ddc896c624d12ea8f8c877948992375cb877"
DIGEST = re.compile(r"[a-f0-9]{64}")
EXPECTED_VERSIONS = {"appium": "3.6.0", "uiautomator2": "8.5.0", "node": "24.19.0"}
HOST_SCRIPT = """
$ErrorActionPreference='Stop'
$proc=Get-CimInstance Win32_Process -Filter 'ProcessId = {pid}'
$listen=@(Get-NetTCPConnection -State Listen -LocalPort {port})
if (!$proc -or $listen.Count -ne 1 -or $listen[0].OwningProcess -ne {pid} -or
    $listen[0].LocalAddress -ne '127.0.0.1') {{ throw 'Dedicated loopback listener not verified' }}
@{{exe=$proc.ExecutablePath; argv=$proc.CommandLine}} | ConvertTo-Json -Compress
"""


def _digest(path):
    with path.open("rb") as f:
        result = sha256()
        while block := f.read(1 << 20):
            result.update(block)
    return result.hexdigest()


def is_v2_profile(profile):
    """Return True only when profile explicitly declares the versioned v2 bench schema."""
    return isinstance(profile, dict) and profile.get("schema") == V2_SCHEMA


def _canonical_sha(obj):
    return sha256(
        json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()


def _check_approved_port(port):
    if type(port) is not int or port not in APPROVED_PORT_RANGE:
        raise PermissionError("The Appium loopback port is outside the approved 4723..4799 range.")


def _check_expiry(expires_utc, now=None):
    if not isinstance(expires_utc, str) or not expires_utc.strip():
        raise ValueError("Timezone-aware expires_utc is required.")
    deadline = datetime.fromisoformat(expires_utc)
    if deadline.tzinfo is None:
        raise ValueError("Timezone-aware expires_utc is required.")
    current = now or datetime.now(timezone.utc)
    if not timedelta(0) < deadline - current <= timedelta(minutes=35):
        raise ValueError("Dedicated bench permission is expired or overlong.")


def _nonempty_clean_str(value):
    return isinstance(value, str) and bool(value.strip()) and "\r" not in value and "\n" not in value and "\x00" not in value


def _normalize_allowed_action(item, *, puma_ref):
    if isinstance(item, (list, tuple)):
        if len(item) != 5:
            raise ValueError("Pinned action tuple must contain (app_id, action_id, package, version, commit).")
        entry = {
            "app_id": item[0],
            "action_id": item[1],
            "package": item[2],
            "version": item[3],
            "commit": item[4],
        }
    elif isinstance(item, dict):
        keys = set(item)
        if not (_V2_ACTION_REQUIRED <= keys <= (_V2_ACTION_REQUIRED | _V2_ACTION_OPTIONAL)):
            raise ValueError("Pinned action entry contains missing or unknown fields.")
        entry = dict(item)
    else:
        raise ValueError("Pinned action entry must be a 5-tuple or object.")
    for key in ("app_id", "action_id", "package", "version"):
        if not _nonempty_clean_str(entry[key]):
            raise ValueError(f"Pinned action {key} must be a non-empty string.")
    if not isinstance(entry["commit"], str) or not _COMMIT_HEX.fullmatch(entry["commit"]) or entry["commit"] != puma_ref:
        raise ValueError("Pinned action commit must match the reviewed bench puma_ref.")
    has_module = "module" in entry
    has_class = "class_name" in entry
    if has_module != has_class:
        raise ValueError("Pinned action module and class_name must be provided together.")
    if has_module and not (_nonempty_clean_str(entry["module"]) and _nonempty_clean_str(entry["class_name"])):
        raise ValueError("Pinned action module and class_name must be non-empty strings.")
    if "inputs" in entry and not isinstance(entry["inputs"], dict):
        raise ValueError("Pinned action inputs must be an object.")
    if "capture_screenshot" in entry and type(entry["capture_screenshot"]) is not bool:
        raise ValueError("Pinned action capture_screenshot must be a boolean.")
    if "require_app_version" in entry and type(entry["require_app_version"]) is not bool:
        raise ValueError("Pinned action require_app_version must be a boolean.")
    if "app_build" in entry and not isinstance(entry["app_build"], str):
        raise ValueError("Pinned action app_build must be a string.")
    if "device_id" in entry and (not isinstance(entry["device_id"], str) or not DIGEST.fullmatch(entry["device_id"])):
        raise ValueError("Pinned action device_id must be a 64-hex SHA-256 identity.")
    if "recipient_scope" in entry:
        rs = entry["recipient_scope"]
        if not (type(rs) is bool or _nonempty_clean_str(rs) or isinstance(rs, dict)):
            raise ValueError("Pinned action recipient_scope is invalid.")
    return entry


def _verify_host_files(files):
    if not isinstance(files, dict) or set(files) != set(EXPECTED_VERSIONS):
        raise ValueError("Exact Node/Appium/UiAutomator2 pins are required.")
    for name, item in files.items():
        if not isinstance(item, dict) or not {"path", "sha256", "version"} <= set(item):
            raise ValueError("A reviewed host runtime pin is incomplete.")
        binary = Path(item["path"])
        if (not binary.is_absolute() or _digest(binary) != item["sha256"]
                or item["version"] != EXPECTED_VERSIONS[name]):
            raise ValueError("A reviewed host runtime or version changed.")
        if name != "node":
            package = json.loads(binary.read_text(encoding="utf-8"))
            expected_name = "appium" if name == "appium" else "appium-uiautomator2-driver"
            if package.get("version") != item["version"] or package.get("name") != expected_name:
                raise ValueError("A reviewed Node package manifest does not match.")


def _validate_target_serial(target_serial, hardware_sha256):
    from ipaddress import IPv4Address
    if not _nonempty_clean_str(target_serial):
        raise ValueError("Target serial is required.")
    if ":" in target_serial:
        ip, sep, port = target_serial.partition(":")
        if not sep or str(IPv4Address(ip)) != ip or not port.isascii() or not port.isdecimal() or not 1024 <= int(port) <= 65535:
            raise ValueError("Target Wi-Fi endpoint is invalid.")
    else:
        if sha256(target_serial.encode("utf-8")).hexdigest() != hardware_sha256:
            raise ValueError("The USB phone serial does not match the recorded hardware identity.")


def _single_process(pid, port=4723):
    if type(pid) is not int or not 1 <= pid <= 2**31-1:
        raise PermissionError("The reviewed Appium listener PID is absent.")
    _check_approved_port(port)
    command = HOST_SCRIPT.format(pid=pid, port=port)
    try:
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                                check=True, capture_output=True, text=True, timeout=6)
        return json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise PermissionError("The reviewed Appium loopback listener could not be verified.") from error


def _read_scope(path, token, *, max_bytes=_MAX_V1_PROFILE_BYTES):
    with path.open("rb") as f:
        raw = f.read(max_bytes + 1)
    if len(raw) > max_bytes or sha256(raw).hexdigest() != token:
        raise ValueError("Profile digest mismatch.")
    return json.loads(raw.decode("utf-8")), len(raw)


def _load_v2_profile(data, *, project, now=None, token, source, raw):
    if not (_V2_TOP_REQUIRED <= set(raw) <= (_V2_TOP_REQUIRED | _V2_TOP_OPTIONAL)):
        raise ValueError("Wrong v2 dedicated bench schema.")
    if (Path(raw["data_dir"]).resolve() != Path(data).resolve()
            or raw["operator_approved_standard_lifecycle"] is not True
            or not isinstance(raw["puma_ref"], str) or not _COMMIT_HEX.fullmatch(raw["puma_ref"])
            or not isinstance(raw["runtime_lock_sha256"], str) or not DIGEST.fullmatch(raw["runtime_lock_sha256"])):
        raise ValueError("v2 bench scope, data_dir, approval or puma_ref is invalid.")
    _check_expiry(raw["expires_utc"], now=now)
    lock = Path(project) / "requirements-canvas-native-win-amd64-py312.lock"
    if _digest(lock) != raw["runtime_lock_sha256"]:
        raise ValueError("Windows runtime lock changed.")
    flags = {}
    for flag in ("allow_edges", "allow_blueprint", "allow_capture_screenshot", "allow_recipient_scope", "exploratory_chrome"):
        val = raw.get(flag, False)
        if type(val) is not bool:
            raise ValueError(f"v2 bench flag {flag} must be a boolean.")
        flags[flag] = val
    allowed_recipient_scopes = None
    if "allowed_recipient_scopes" in raw:
        scopes = raw["allowed_recipient_scopes"]
        if not isinstance(scopes, list) or not scopes or any(not _nonempty_clean_str(s) for s in scopes):
            raise ValueError("allowed_recipient_scopes must be a non-empty list of strings.")
        allowed_recipient_scopes = list(scopes)
    owned_plan_digest = ""
    if "owned_plan_digest" in raw and raw["owned_plan_digest"] != "":
        opd = raw["owned_plan_digest"]
        if not isinstance(opd, str) or not DIGEST.fullmatch(opd):
            raise ValueError("owned_plan_digest must be a 64-hex SHA-256 digest.")
        owned_plan_digest = opd
    allowed_actions = []
    if "allowed_actions" in raw:
        if not isinstance(raw["allowed_actions"], list) or not raw["allowed_actions"]:
            raise ValueError("allowed_actions must be a non-empty list when supplied.")
        allowed_actions = [_normalize_allowed_action(item, puma_ref=raw["puma_ref"]) for item in raw["allowed_actions"]]
    if not allowed_actions and not owned_plan_digest:
        raise ValueError("v2 bench profile requires an explicit allowed_actions allowlist or owned_plan_digest.")
    raw_targets = raw["targets"]
    if not isinstance(raw_targets, list) or not raw_targets:
        raise ValueError("v2 bench profile requires a non-empty targets list.")
    source_root = Path(source).resolve()
    validated = []
    from .normal_observation import verify_canonical_appium_command
    for entry in raw_targets:
        if not isinstance(entry, dict) or not (_V2_TARGET_REQUIRED <= set(entry) <= (_V2_TARGET_REQUIRED | _V2_TARGET_OPTIONAL)):
            raise ValueError("v2 target entry contains missing or unknown fields.")
        tid = entry["target_id"]
        hw = entry["hardware_serial_sha256"]
        if (not isinstance(tid, str) or not DIGEST.fullmatch(tid)
                or not isinstance(hw, str) or not DIGEST.fullmatch(hw) or tid != hw):
            raise ValueError("The bench target ID must match its 64-character hardware identity hash.")
        if not _nonempty_clean_str(entry["target_epoch"]):
            raise ValueError("v2 target_epoch is required.")
        _validate_target_serial(entry["target_serial"], hw)
        port = entry["appium_port"]
        if type(port) is not int or port not in APPROVED_PORT_RANGE:
            raise ValueError("v2 appium_port is outside the approved 4723..4799 range.")
        if type(entry["system_port"]) is not int or not 8200 <= entry["system_port"] <= 8299:
            raise ValueError("v2 system_port is outside 8200..8299.")
        for dkey in ("appium_command_sha256", "appium_cli_sha256", "before_state_receipt_sha256"):
            if not isinstance(entry[dkey], str) or not DIGEST.fullmatch(entry[dkey]):
                raise ValueError(f"v2 target {dkey} must be a 64-hex SHA-256 digest.")
        if "profile_sha256" in entry:
            if not isinstance(entry["profile_sha256"], str) or not DIGEST.fullmatch(entry["profile_sha256"]):
                raise ValueError("v2 target profile_sha256 must be a 64-hex SHA-256 digest.")
            ind_sha = entry["profile_sha256"]
        else:
            ind_sha = _canonical_sha(entry)
        before_name = entry.get("before_state_file", f"normal-bench-before-{tid}.json")
        if not isinstance(before_name, str) or not _BEFORE_BASENAME.fullmatch(before_name):
            raise ValueError("v2 before_state_file name is invalid.")
        baseline = (source_root / before_name).resolve()
        if baseline.parent != source_root or baseline.stat().st_size > 16_384 or _digest(baseline) != entry["before_state_receipt_sha256"]:
            raise ValueError("Independent exact baseline receipt is missing or has changed.")
        observed_before = json.loads(baseline.read_text(encoding="utf-8"))
        if (not isinstance(observed_before, dict)
                or observed_before.get("serial_sha256") != hw
                or not isinstance(observed_before.get("protected_policy"), dict)
                or not observed_before["protected_policy"]
                or not isinstance(observed_before.get("versioned_helpers"), dict)
                or not observed_before["versioned_helpers"]):
            raise ValueError("The v2 baseline receipt does not cover this exact device.")
        _verify_host_files(entry["host_files"])
        observed = _single_process(entry["appium_pid"], port)
        if (Path(observed["exe"]).resolve() != Path(entry["host_files"]["node"]["path"]).resolve()
                or sha256(observed["argv"].encode("utf-8")).hexdigest() != entry["appium_command_sha256"]):
            raise ValueError("Live Appium listener does not match the reviewed local process.")
        verify_canonical_appium_command(
            argv=observed["argv"],
            node=entry["host_files"]["node"]["path"],
            appium_manifest=entry["host_files"]["appium"]["path"],
            reviewed_cli_sha256=entry["appium_cli_sha256"],
            port=port,
        )
        t_record = {
            **entry,
            "schema": V2_SCHEMA,
            "profile_sha256": ind_sha,
            "data_dir": str(Path(raw["data_dir"]).resolve()),
            "operator_approved_standard_lifecycle": True,
            "expires_utc": raw["expires_utc"],
            "runtime_lock_sha256": raw["runtime_lock_sha256"],
            "puma_ref": raw["puma_ref"],
            "allowed_actions": allowed_actions,
            "owned_plan_digest": owned_plan_digest,
            "allowed_recipient_scopes": allowed_recipient_scopes,
            **flags,
            "exploratory_chrome": entry.get("exploratory_chrome", flags["exploratory_chrome"]) is True,
            "reviewed_chrome_build": str(entry.get("reviewed_chrome_build") or observed_before.get("chrome_build") or ""),
            "reviewed_machine_before": observed_before.get("machine_observation"),
        }
        validated.append(t_record)
    check_v2_targets(validated)
    env_usb = os.environ.get("PUMA_NORMAL_PROBE_USB")
    env_wifi = os.environ.get("PUMA_NORMAL_PROBE_WIFI")
    env_hw = os.environ.get("PUMA_NORMAL_PROBE_HARDWARE")
    if env_usb:
        usb_sha = sha256(env_usb.encode("utf-8")).hexdigest()
        if not any(":" not in t["target_serial"] and t["target_serial"] == env_usb and t["hardware_serial_sha256"] == usb_sha for t in validated):
            raise ValueError("PUMA_NORMAL_PROBE_USB does not match any reviewed v2 target.")
    if env_wifi:
        matches = [t for t in validated if t["target_serial"] == env_wifi]
        if not matches:
            raise ValueError("PUMA_NORMAL_PROBE_WIFI does not match any reviewed v2 target.")
        if env_hw and sha256(env_hw.encode("utf-8")).hexdigest() != matches[0]["hardware_serial_sha256"]:
            raise ValueError("PUMA_NORMAL_PROBE_HARDWARE does not match the reviewed Wi-Fi v2 target.")
    elif env_hw:
        hw_sha = sha256(env_hw.encode("utf-8")).hexdigest()
        if not any(t["hardware_serial_sha256"] == hw_sha for t in validated):
            raise ValueError("PUMA_NORMAL_PROBE_HARDWARE does not match any reviewed v2 target.")
    return {
        "schema": V2_SCHEMA,
        "profile_sha256": token,
        "data_dir": str(Path(raw["data_dir"]).resolve()),
        "operator_approved_standard_lifecycle": True,
        "expires_utc": raw["expires_utc"],
        "runtime_lock_sha256": raw["runtime_lock_sha256"],
        "puma_ref": raw["puma_ref"],
        "allowed_actions": allowed_actions,
        "owned_plan_digest": owned_plan_digest,
        "allowed_recipient_scopes": allowed_recipient_scopes,
        **flags,
        "targets": {t["target_id"]: t for t in validated},
    }


def load_profile(data, *, project, now=None):
    if os.name != "nt":
        raise PermissionError("Windows Normal bench profile is not active on this host.")
    token = os.environ.get("PUMA_NORMAL_BENCH_PROFILE_SHA256", "")
    if not DIGEST.fullmatch(token):
        raise PermissionError("No reviewed dedicated Windows Normal bench profile is active.")
    data = Path(data)
    try:
        source = input_directory(data)
        raw, raw_size = _read_scope(source / "normal-bench-profile.json", token, max_bytes=_MAX_V2_PROFILE_BYTES)
        if not isinstance(raw, dict):
            raise ValueError("Wrong profile format.")
        if raw.get("schema") == V2_SCHEMA:
            return _load_v2_profile(data, project=project, now=now, token=token, source=source, raw=raw)
        if raw_size > _MAX_V1_PROFILE_BYTES:
            raise ValueError("Profile digest mismatch.")
        both_endpoints = bool(os.environ.get("PUMA_NORMAL_PROBE_USB") and os.environ.get("PUMA_NORMAL_PROBE_WIFI"))
        if raw.get("schema") != DUAL_SCHEMA:
            if both_endpoints:
                raise ValueError("Paired transport scope requires the reviewed pair manifest.")
            return _load_target(data, project=project, now=now, token=token, source=source)
        if not both_endpoints or set(raw) != {"schema", "usb_sha256", "wifi_sha256"} or not all(
            isinstance(raw[k], str) and DIGEST.fullmatch(raw[k]) for k in ("usb_sha256", "wifi_sha256")
        ):
            raise ValueError("Both exact independent target profiles are required.")
        pair = [_load_target(data, project=project, now=now, token=raw[role + "_sha256"], role=role,
                             appium_port=port, source=source) for role, port in (("usb", 4723), ("wifi", 4725))]
        check_pair(pair)
        return {"profile_sha256": token, "targets": {p["target_id"]: p for p in pair},
                "exploratory_chrome": True}
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise PermissionError("Normal bench identity, runtime, baseline or approval could not be verified.") from error


def check_v2_targets(targets):
    if not isinstance(targets, list) or not targets:
        raise PermissionError("v2 bench requires at least one independently reviewed target.")
    seen = {key: set() for key in _UNIQUE_TARGET_KEYS}
    for target in targets:
        if not isinstance(target, dict):
            raise PermissionError("v2 bench target entry must be an object.")
        port = target.get("appium_port")
        if type(port) is not int or port not in APPROVED_PORT_RANGE:
            raise PermissionError("v2 bench requires appium_port within 4723..4799.")
        sys_port = target.get("system_port")
        if type(sys_port) is not int or not 8200 <= sys_port <= 8299:
            raise PermissionError("v2 bench requires system_port within 8200..8299.")
        pid = target.get("appium_pid")
        if type(pid) is not int or not 1 <= pid <= 2**31 - 1:
            raise PermissionError("v2 bench requires a valid appium_pid.")
        if target.get("target_id") != target.get("hardware_serial_sha256"):
            raise PermissionError("The bench target ID must match its recorded hardware identity hash.")
        for key in _UNIQUE_TARGET_KEYS:
            value = target.get(key)
            if not value or value in seen[key]:
                raise PermissionError(f"v2 bench requires pairwise distinct independently reviewed {key} values.")
            seen[key].add(value)


def _targets_map(bench):
    raw_targets = bench.get("targets")
    if isinstance(raw_targets, dict) and raw_targets:
        for did, target in raw_targets.items():
            if not isinstance(target, dict) or target.get("target_id") != did:
                raise PermissionError("Each bench target entry must be keyed by its matching phone ID.")
        return raw_targets
    if isinstance(raw_targets, list) and raw_targets:
        mapping = {}
        for target in raw_targets:
            if not isinstance(target, dict) or not target.get("target_id"):
                raise PermissionError("A bench target entry is missing its phone ID.")
            did = target["target_id"]
            if did in mapping:
                raise PermissionError("Each bench target must have a distinct reviewed phone ID.")
            mapping[did] = target
        return mapping
    if bench.get("target_id"):
        return {bench["target_id"]: bench}
    raise PermissionError("v2 bench has no reviewed targets.")


def check_pair(targets):
    if len(targets) != 2 or any(tuple(p.get("action") or ()) != CHROME or not p.get("exploratory_chrome") for p in targets):
        raise PermissionError("The paired bench requires two individually reviewed Chrome actions.")
    for key in _UNIQUE_TARGET_KEYS:
        first, second = (target.get(key) for target in targets)
        if not first or not second or first == second:
            raise PermissionError(f"Paired bench requires distinct independently reviewed {key} values.")


def target_profile(bench, device_id):
    if not isinstance(bench, dict):
        raise PermissionError("No reviewed dedicated Windows Normal bench profile is active.")
    if is_v2_profile(bench):
        if "targets" not in bench:
            if bench.get("target_id") != device_id:
                raise PermissionError("No independently reviewed v2 profile matches the exact assigned role.")
            return bench
        targets = _targets_map(bench)
        target = targets.get(device_id)
        if target is None:
            raise PermissionError("No independently reviewed v2 profile matches the exact assigned role.")
        ind_sha = target.get("individual_profile_sha256") or target.get("profile_sha256") or _canonical_sha(target)
        return {
            **bench,
            **target,
            "schema": V2_SCHEMA,
            "profile_sha256": bench["profile_sha256"],
            "individual_profile_sha256": ind_sha,
        }
    if "targets" not in bench:
        return bench
    target = bench["targets"].get(device_id)
    if target is None:
        raise PermissionError("No independently reviewed profile matches the exact assigned role.")
    return {**target, "profile_sha256": bench["profile_sha256"], "individual_profile_sha256": target["profile_sha256"]}


def bind_compiled(config, bench_sha, data, project):
    bench = load_profile(data, project=project)
    if bench["profile_sha256"] != bench_sha:
        raise PermissionError("The exact supervised bench profile changed.")
    target = target_profile(bench, config.get("device_id"))
    config["normal_bench_sha256"] = bench_sha
    if "individual_profile_sha256" in target:
        config["normal_target_profile_sha256"] = target["individual_profile_sha256"]
        config["appium"] = appium_url(target)


def appium_url(target):
    port = target.get("appium_port", 4723)
    _check_approved_port(port)
    return "http://127.0.0.1:" + str(port)


def input_directory(data):
    source=os.environ.get("PUMA_NORMAL_REVIEWED_INPUT_DIRECTORY")
    if not source:
        return Path(data)
    home=(Path(data).resolve()/"reviewed-inputs").resolve()
    path=Path(source)
    if not DIGEST.fullmatch(path.name) or not path.is_dir() or path.is_symlink() or path.resolve().parent!=home:
        raise PermissionError("The exact staged reviewed input directory is not within the dedicated workspace.")
    return path.resolve()


def _load_target(data, *, project, now=None, token, role="", appium_port=4723, source=None):
    """Read the explicitly scoped, separately hashed local profile; fail closed otherwise."""
    suffix = "-" + role if role else ""
    path = Path(source or data) / f"normal-bench-profile{suffix}.json"
    try:
        profile, _ = _read_scope(path, token)
        keys = {"schema", "data_dir", "operator_approved_standard_lifecycle", "expires_utc", "action", "target_id",
                "target_serial", "target_epoch", "hardware_serial_sha256", "appium_pid", "appium_command_sha256", "appium_cli_sha256", "host_files", "system_port",
                "before_state_receipt_sha256", "runtime_lock_sha256", "puma_ref", "exploratory_chrome"}
        if set(profile) != keys or profile["schema"] != SCHEMA:
            raise ValueError("Wrong dedicated bench schema.")
        endpoint = os.environ.get("PUMA_NORMAL_PROBE_WIFI") or os.environ.get("PUMA_NORMAL_PROBE_USB")
        hardware = os.environ.get("PUMA_NORMAL_PROBE_HARDWARE") or os.environ.get("PUMA_NORMAL_PROBE_USB")
        if role == "usb":
            endpoint = hardware = os.environ.get("PUMA_NORMAL_PROBE_USB")
        elif role == "wifi":
            endpoint, hardware = os.environ.get("PUMA_NORMAL_PROBE_WIFI"), os.environ.get("PUMA_NORMAL_PROBE_HARDWARE")
        if (not hardware or sha256(hardware.encode("utf-8")).hexdigest() != profile["hardware_serial_sha256"]
                or Path(profile["data_dir"]).resolve() != Path(data).resolve()
                or profile["operator_approved_standard_lifecycle"] is not True
                or tuple(profile["action"]) not in SUPPORTED or profile["puma_ref"] != PUMA_PIN
                or not all(isinstance(profile[k], str) and profile[k].strip()
                           for k in ("target_id", "target_serial", "target_epoch"))
                or profile["target_serial"] != endpoint
                or type(profile["system_port"]) is not int or not 8200 <= profile["system_port"] <= 8299
                or not DIGEST.fullmatch(profile["before_state_receipt_sha256"])):
            raise ValueError("Scope, single target, approved baseline or pinned PUMA does not match.")
        deadline = datetime.fromisoformat(profile["expires_utc"])
        now = now or datetime.now(timezone.utc)
        if not timedelta(0) < deadline - now <= timedelta(minutes=35):
            raise ValueError("Dedicated bench permission is expired or overlong.")
        baseline = Path(source or data) / f"normal-bench-before{suffix}.json"
        if baseline.stat().st_size > 16_384 or _digest(baseline) != profile["before_state_receipt_sha256"]:
            raise ValueError("Independent exact baseline receipt is missing or has changed.")
        observed_before = json.loads(baseline.read_text(encoding="utf-8"))
        action = tuple(profile["action"])
        experiment = profile["exploratory_chrome"]
        if type(experiment) is not bool or (experiment and action != CHROME):
            raise ValueError("An exploratory profile must explicitly scope the review to the single Chrome action.")
        expected_chrome, expected_build = _reviewable_chrome(profile) if experiment else (SUPPORTED[CHROME][1], "")

        if action == ACTION and (str(observed_before.get("manufacturer") or "").casefold() != "google"
                or not str(observed_before.get("model") or "").casefold().startswith("pixel")
                or observed_before.get("settings_version") != "16"):
            raise ValueError("Independent baseline must identify a supported Pixel with Settings 16.")
        if action == CHROME and (
                observed_before.get("chrome_version") != expected_chrome
                or (experiment and str(observed_before.get("chrome_build") or "") != expected_build)
                or observed_before.get("chrome_signed_out_clean_test_profile") is not True
                or observed_before.get("chrome_ready_no_prompts") is not True
                or observed_before.get("chrome_offline_test_scope") is not True):
            raise ValueError("Independent baseline must show exact Chrome and an initialized, offline clean test profile with no prompts.")
        if (observed_before.get("serial_sha256") != profile["hardware_serial_sha256"]
                or observed_before.get("expected_action") != profile["action"]
                or not isinstance(observed_before.get("protected_policy"), dict)
                or not observed_before["protected_policy"]
                or not isinstance(observed_before.get("versioned_helpers"), dict)
                or not observed_before["versioned_helpers"]):
            raise ValueError("The baseline receipt does not cover this exact device and action.")
        lock = Path(project) / "requirements-canvas-native-win-amd64-py312.lock"
        if _digest(lock) != profile["runtime_lock_sha256"]:
            raise ValueError("Windows runtime lock changed.")
        files = profile["host_files"]
        if set(files) != set(EXPECTED_VERSIONS):
            raise ValueError("Exact Node/Appium/UiAutomator2 pins are required.")
        for name, item in files.items():
            binary = Path(item["path"])
            if (not binary.is_absolute() or _digest(binary) != item["sha256"]
                    or item["version"] != EXPECTED_VERSIONS[name]):
                raise ValueError("A reviewed host runtime or version changed.")
            if name != "node":
                package = json.loads(binary.read_text(encoding="utf-8"))
                expected_name = "appium" if name == "appium" else "appium-uiautomator2-driver"
                if package.get("version") != item["version"] or package.get("name") != expected_name:
                    raise ValueError("A reviewed Node package manifest does not match.")
        observed = _single_process(profile["appium_pid"], appium_port)
        if (Path(observed["exe"]).resolve() != Path(files["node"]["path"]).resolve()
                or sha256(observed["argv"].encode("utf-8")).hexdigest() != profile["appium_command_sha256"]):
            raise ValueError("Live Appium listener does not match the reviewed local process.")
        from .normal_observation import verify_canonical_appium_command
        verify_canonical_appium_command(argv=observed["argv"],node=files["node"]["path"],
                                        appium_manifest=files["appium"]["path"],
                                        reviewed_cli_sha256=profile["appium_cli_sha256"],port=appium_port)
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise PermissionError("Normal bench identity, runtime, baseline or approval could not be verified.") from error
    return {**profile, "profile_sha256": token, "appium_port": appium_port,
            "reviewed_chrome_build": str(observed_before.get("chrome_build") or ""),
            "reviewed_machine_before": observed_before.get("machine_observation")}


def _match_v2_allowed_action(bench, app_id, action_id, device_id=None):
    puma_ref = bench.get("puma_ref")
    if not isinstance(puma_ref, str) or not _COMMIT_HEX.fullmatch(puma_ref):
        raise PermissionError("v2 bench profile requires a pinned 40-hex puma_ref commit.")
    raw_allowed = bench.get("allowed_actions")
    if raw_allowed:
        if not isinstance(raw_allowed, list):
            raise PermissionError("v2 bench allowed_actions must be a list.")
        candidates = []
        for raw_entry in raw_allowed:
            try:
                entry = _normalize_allowed_action(raw_entry, puma_ref=puma_ref)
            except (ValueError, TypeError, KeyError) as error:
                raise PermissionError("v2 bench allowed_actions contains an invalid pinned entry.") from error
            if entry["app_id"] != app_id or entry["action_id"] != action_id:
                continue
            if "device_id" in entry and device_id and entry["device_id"] != device_id:
                continue
            candidates.append(entry)
        if not candidates:
            raise PermissionError("Action is not explicitly allowlisted by the reviewed v2 bench profile.")
        return candidates
    if bench.get("owned_plan_digest") and (app_id, action_id) in SUPPORTED:
        pkg, ver, inputs = SUPPORTED[(app_id, action_id)]
        if puma_ref != PUMA_PIN:
            raise PermissionError("Built-in action pin requires the reviewed PUMA_PIN commit or explicit allowed_actions.")
        return [{"app_id": app_id, "action_id": action_id, "package": pkg, "version": ver, "commit": PUMA_PIN, "inputs": inputs}]
    raise PermissionError("Action is missing explicit v2 pinned allowlist coverage.")


def _check_recipient_scope(bench, scope):
    if bench.get("allow_recipient_scope") is not True:
        raise PermissionError("recipient_scope is not permitted by this reviewed v2 bench profile.")
    allowed_scopes = bench.get("allowed_recipient_scopes")
    if allowed_scopes is not None:
        if not isinstance(allowed_scopes, list) or not allowed_scopes:
            raise PermissionError("Invalid allowed_recipient_scopes on v2 bench profile.")
        if scope not in allowed_scopes:
            raise PermissionError("Requested recipient_scope is outside the reviewed v2 bench allowlist.")


def _check_v2_plan(plan, devices, bench, *, plan_digest=None, now=None):
    if bench.get("operator_approved_standard_lifecycle") is not True:
        raise PermissionError("v2 bench profile lacks explicit operator lifecycle approval.")
    try:
        _check_expiry(bench.get("expires_utc"), now=now)
    except (ValueError, TypeError) as error:
        raise PermissionError("v2 bench permission is expired, missing or overlong.") from error
    targets = _targets_map(bench)
    check_v2_targets(list(targets.values()))
    owned_digest = bench.get("owned_plan_digest") or ""
    if owned_digest and (not isinstance(owned_digest, str) or not DIGEST.fullmatch(owned_digest)):
        raise PermissionError("v2 bench owned_plan_digest is invalid.")
    if not bench.get("allowed_actions") and not owned_digest:
        raise PermissionError("v2 bench profile requires allowed_actions or owned_plan_digest.")
    if owned_digest:
        supplied = plan_digest if plan_digest is not None else plan.get("owned_plan_digest")
        if not isinstance(supplied, str) or supplied != owned_digest:
            raise PermissionError("Plan digest does not match the reviewed v2 bench owned_plan_digest.")
    nodes = plan.get("nodes") or []
    edges = plan.get("edges") or []
    if not nodes:
        raise PermissionError("v2 bench plan contains no actions.")
    node_ids = [n.get("id") for n in nodes]
    if any(not isinstance(nid, str) or not nid for nid in node_ids) or len(node_ids) != len(set(node_ids)):
        raise PermissionError("v2 bench plan contains missing or duplicate step IDs.")
    node_id_set = set(node_ids)
    if edges:
        if bench.get("allow_edges") is not True:
            raise PermissionError("Dependency edges are not permitted by this reviewed v2 bench profile.")
        for edge in edges:
            if not isinstance(edge, dict) or edge.get("from") not in node_id_set or edge.get("to") not in node_id_set:
                raise PermissionError("v2 bench plan contains an unresolved edge.")
    for node in nodes:
        if node.get("kind") != "action":
            raise PermissionError("v2 bench plan only permits resolved action nodes.")
        if (node.get("repeat") or {}).get("count", 1) != 1:
            raise PermissionError("v2 bench plan permits repeat count 1 per expanded step.")
        did = node.get("device_id")
        if did not in targets:
            raise PermissionError("Action targets a device outside the reviewed v2 bench targets.")
        target = targets[did]
        phone = devices.get(did) or {}
        if (phone.get("serial") != target["target_serial"]
                or phone.get("active_epoch_id") != target["target_epoch"]
                or target.get("target_id") != target.get("hardware_serial_sha256")
                or phone.get("device_origin") != "physical"
                or phone.get("is_synthetic")):
            raise PermissionError("The registered physical phone differs from the reviewed v2 bench target.")
        if node.get("blueprint_provenance") and bench.get("allow_blueprint") is not True:
            raise PermissionError("Blueprint-expanded steps are not permitted by this reviewed v2 bench profile.")
        recording = node.get("ground_truth") or {}
        capture = bool(recording.get("capture_screenshot", False))
        if capture and bench.get("allow_capture_screenshot") is not True:
            raise PermissionError("Screenshot capture is not permitted by this reviewed v2 bench profile.")
        target_did = node.get("target_device_id") or ""
        rscope = node.get("recipient_scope")
        if target_did:
            if bench.get("allow_recipient_scope") is not True:
                raise PermissionError("Cross-device recipient targets are not permitted by this reviewed v2 bench profile.")
            if target_did not in targets:
                raise PermissionError("Target device is outside the reviewed v2 bench targets.")
            rtgt = targets[target_did]
            rphone = devices.get(target_did) or {}
            if (rphone.get("serial") != rtgt["target_serial"]
                    or rphone.get("active_epoch_id") != rtgt["target_epoch"]
                    or rtgt.get("target_id") != rtgt.get("hardware_serial_sha256")
                    or rphone.get("device_origin") != "physical"
                    or rphone.get("is_synthetic")):
                raise PermissionError("The registered recipient phone differs from the reviewed v2 bench target.")
        if rscope:
            _check_recipient_scope(bench, rscope)
        app_id, action_id = node.get("app_id"), node.get("action_id")
        candidates = _match_v2_allowed_action(bench, app_id, action_id, device_id=did)
        node_inputs = node.get("inputs") or {}
        matched = None
        for entry in candidates:
            if "inputs" in entry and node_inputs != entry["inputs"]:
                continue
            if entry.get("capture_screenshot") is False and capture:
                continue
            if "recipient_scope" in entry and rscope != entry["recipient_scope"]:
                continue
            matched = entry
            break
        if matched is None:
            raise PermissionError("Action arguments, capture policy or recipient scope differ from the reviewed v2 allowlist.")
        observed = next((pkg for pkg in phone.get("packages", []) if pkg.get("package") == matched["package"]), {})
        req_ver = matched.get("require_app_version", True)
        if req_ver:
            if observed.get("app_version") != matched["version"]:
                raise PermissionError("Installed package version differs from the reviewed v2 bench pin.")
        elif "app_build" in matched and str(observed.get("app_build") or "") != matched["app_build"]:
            raise PermissionError("Installed package build differs from the reviewed v2 bench pin.")


def _check_v2_compiled(config, serial, bench, *, now=None):
    if bench.get("operator_approved_standard_lifecycle") is not True:
        raise PermissionError("v2 bench profile lacks explicit operator lifecycle approval.")
    try:
        _check_expiry(bench.get("expires_utc"), now=now)
    except (ValueError, TypeError) as error:
        raise PermissionError("v2 bench permission is expired, missing or overlong.") from error
    target = target_profile(bench, config.get("device_id")) if "targets" in bench else bench
    if target.get("target_id") != config.get("device_id"):
        raise PermissionError("Compiled action targets a different device than the reviewed v2 target.")
    _check_approved_port(target.get("appium_port"))
    ind_sha = target.get("individual_profile_sha256") or target.get("profile_sha256")
    if (config.get("normal_bench_sha256") != bench["profile_sha256"]
            or config.get("normal_target_profile_sha256") != ind_sha
            or serial != target["target_serial"]
            or config.get("device_id") != target["target_id"]
            or config.get("platform") != "android"
            or config.get("appium") != appium_url(target)):
        raise PermissionError("The compiled action differs from the exact reviewed v2 target binding.")
    owned_digest = bench.get("owned_plan_digest") or ""
    if owned_digest:
        dispatch = config.get("owned_plan_dispatch") or {}
        if dispatch.get("digest") != owned_digest:
            raise PermissionError("Compiled action dispatch digest differs from the reviewed v2 owned_plan_digest.")
    steps = config.get("steps") or []
    if (len(steps) != 1 or (config.get("repeat") or {}).get("count", 1) != 1
            or config.get("native_session_defaults") or (config.get("session") or {}) or config.get("bundle_path")):
        raise PermissionError("The compiled action violates the supervised v2 execution boundary.")
    step = steps[0]
    capture = bool(step.get("screenshot"))
    if capture and bench.get("allow_capture_screenshot") is not True:
        raise PermissionError("Screenshot capture is not permitted by this reviewed v2 bench profile.")
    rscope = config.get("recipient_scope")
    if rscope:
        _check_recipient_scope(bench, rscope)
    app_id, action_id = config.get("id"), step.get("action")
    candidates = _match_v2_allowed_action(bench, app_id, action_id, device_id=target["target_id"])
    args = step.get("arguments") or {}
    installed = config.get("exploratory_installation") or {}
    required_policy = (config.get("policies") or {}).get("require_app_version")
    matched = None
    for entry in candidates:
        if (config.get("package") != entry["package"]
                or config.get("version") != entry["version"]
                or config.get("commit") != entry["commit"]):
            continue
        expected_entry = (entry["module"], entry["class_name"]) if "module" in entry else ENTRYPOINTS.get((app_id, action_id))
        if not expected_entry or (config.get("module"), config.get("class_name")) != expected_entry:
            continue
        if "inputs" in entry and args != entry["inputs"]:
            continue
        if entry.get("capture_screenshot") is False and capture:
            continue
        if "recipient_scope" in entry and rscope != entry["recipient_scope"]:
            continue
        req_ver = entry.get("require_app_version", True)
        if req_ver:
            if required_policy is not True or installed:
                continue
        else:
            if required_policy is not False:
                continue
            if "app_build" in entry and installed.get("build") != entry["app_build"]:
                continue
        matched = entry
        break
    if "device_file_bindings" in config and config["device_file_bindings"] is not None:
        dfb = config["device_file_bindings"]
        if not isinstance(dfb, list):
            raise PermissionError("Compiled device_file_bindings must be a list.")
        for item in dfb:
            if (not isinstance(item, dict)
                    or not all(isinstance(item.get(k), str) and item[k].strip() for k in ("receipt_id", "field"))):
                raise PermissionError("Compiled device_file_bindings entry is missing receipt_id or field.")
    if matched is None:
        raise PermissionError("The compiled action differs from the exact reviewed v2 PUMA scope.")


def check_plan(plan, devices, bench, *, plan_digest=None, now=None):
    if not isinstance(bench, dict) or not bench:
        raise PermissionError("No reviewed dedicated Windows Normal bench profile is active.")
    if is_v2_profile(bench):
        _check_v2_plan(plan, devices, bench, plan_digest=plan_digest, now=now)
        return
    if "targets" in bench:
        nodes = plan["nodes"]
        assigned = {node.get("device_id") for node in nodes}
        if len(nodes) != 2 or assigned != set(bench["targets"]) or plan.get("edges"):
            raise PermissionError("The paired proof requires exactly two independent steps, one per reviewed phone.")
        for node in nodes:
            check_plan({"nodes": [node]}, devices, target_profile(bench, node["device_id"]))
        return
    if len(plan["nodes"]) != 1 or plan.get("edges"):
        raise PermissionError("This bench proof permits one reviewed action, not another scenario.")
    node = plan["nodes"][0]
    action = tuple(bench.get("action") or ACTION)
    if action not in SUPPORTED:
        raise PermissionError("The scoped proof does not support that provider and action.")
    package, version, inputs = SUPPORTED[action]
    experiment = action == CHROME and bench.get("exploratory_chrome") is True
    if (node.get("kind") != "action" or (node.get("app_id"), node.get("action_id")) != action
            or node.get("device_id") != bench["target_id"] or node.get("target_device_id")
            or (node.get("inputs") or {}) != inputs or node.get("blueprint_provenance")
            or (node.get("repeat") or {}).get("count", 1) != 1):
        raise PermissionError("The reviewed action, exact arguments or assigned test phone differ from the bench scope.")
    phone = devices.get(bench["target_id"], {})
    if (phone.get("serial") != bench["target_serial"] or phone.get("active_epoch_id") != bench["target_epoch"]
            or (bench.get("hardware_serial_sha256") and bench["target_id"] != bench["hardware_serial_sha256"])
            or phone.get("device_origin") != "physical" or phone.get("is_synthetic")):
        raise PermissionError("The registered physical phone differs from the reviewed bench baseline.")
    observed = next((pkg for pkg in phone.get("packages", []) if pkg.get("package") == package), {})
    if action == ACTION and (str(phone.get("manufacturer") or "").casefold() != "google"
            or not str(phone.get("model") or "").casefold().startswith("pixel")
            or observed.get("app_version") != version):
        raise PermissionError("The pinned PUMA Settings brightness action requires Settings 16 on a supported Pixel layout.")
    if action == CHROME:
        expected = _reviewable_chrome(bench)[0] if experiment else version
        if (observed.get("app_version") != expected or
                experiment and str(observed.get("app_build") or "") != bench.get("reviewed_chrome_build")):
            raise PermissionError(f"Chrome was recorded as {observed.get('app_version') or 'not recorded'}; this supervised scope requires {expected} and its bound build.")
        recording = node.get("ground_truth") or {}
        if recording.get("capture_screenshot") is not False:
            raise PermissionError("The Chrome blank-tab proof does not capture the screen. Review the action settings.")


def check_compiled(config, serial, bench, *, now=None):
    if not isinstance(bench, dict) or not bench:
        raise PermissionError("No reviewed dedicated Windows Normal bench profile is active.")
    if is_v2_profile(bench):
        _check_v2_compiled(config, serial, bench, now=now)
        return
    steps = config.get("steps") or []
    action = tuple(bench["action"])
    package, version, inputs = SUPPORTED[action]
    experiment = action == CHROME and bench.get("exploratory_chrome") is True
    installed = config.get("exploratory_installation") or {}
    required_policy = (config.get("policies") or {}).get("require_app_version")
    if experiment:
        version_observed, build_observed = _reviewable_chrome(bench)
        exact_version = (required_policy is False and installed == {"version": version_observed, "build": build_observed}
                         and bench.get("reviewed_chrome_build") == build_observed)
    else:
        exact_version = required_policy is True and not installed
    if (config.get("normal_bench_sha256") != bench["profile_sha256"]
            or config.get("normal_target_profile_sha256") != bench.get("individual_profile_sha256")
            or serial != bench["target_serial"] or config.get("device_id") != bench["target_id"]
            or config.get("id") != action[0] or config.get("package") != package
            or config.get("version") != version or config.get("commit") != PUMA_PIN
            or config.get("platform") != "android"
            or (config.get("module"), config.get("class_name")) != ENTRYPOINTS[action]
            or config.get("appium") != appium_url(bench) or len(steps) != 1
            or steps[0].get("action") != action[1] or (steps[0].get("arguments") or {}) != inputs
            or (config.get("repeat") or {}).get("count", 1) != 1
            or not exact_version
            or steps[0].get("screenshot") or config.get("native_session_defaults")
            or (config.get("session") or {}) or config.get("bundle_path") or config.get("recipient_scope")):
        raise PermissionError("The compiled action differs from the exact supervised PUMA scope.")
