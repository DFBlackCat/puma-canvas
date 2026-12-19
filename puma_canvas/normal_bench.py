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
ACTION = ("settings", "get_brightness")
CHROME = ("google_chrome", "visit_url_new_tab")
REVIEWABLE_CHROME = {
    "usb": ("152.0.7977.75", "797707504"),
    "wifi": ("159.0.8154.58", "815405804"),
}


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


def _single_process(pid, port=4723):
    if type(pid) is not int or not 1 <= pid <= 2**31-1:
        raise PermissionError("The reviewed Appium listener PID is absent.")
    command = HOST_SCRIPT.format(pid=pid, port=port)
    try:
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                                check=True, capture_output=True, text=True, timeout=6)
        return json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise PermissionError("The reviewed Appium loopback listener could not be verified.") from error


def _read_scope(path, token):
    with path.open("rb") as f:
        raw = f.read(16_385)
    if len(raw) > 16_384 or sha256(raw).hexdigest() != token:
        raise ValueError("Profile digest mismatch.")
    return json.loads(raw.decode("utf-8"))


def load_profile(data, *, project, now=None):
    if os.name != "nt":
        raise PermissionError("Windows Normal bench profile is not active on this host.")
    token = os.environ.get("PUMA_NORMAL_BENCH_PROFILE_SHA256", "")
    if not DIGEST.fullmatch(token):
        raise PermissionError("No reviewed dedicated Windows Normal bench profile is active.")
    data = Path(data)
    try:
        source = input_directory(data)
        raw = _read_scope(source / "normal-bench-profile.json", token)
        if not isinstance(raw, dict):
            raise ValueError("Wrong profile format.")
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


def check_pair(targets):
    if len(targets) != 2 or any(tuple(p.get("action") or ()) != CHROME or not p.get("exploratory_chrome") for p in targets):
        raise PermissionError("The paired bench requires two individually reviewed Chrome actions.")
    for key in ("target_id", "hardware_serial_sha256", "target_serial", "appium_pid", "appium_port", "system_port",
                "before_state_receipt_sha256"):
        first, second = (target.get(key) for target in targets)
        if not first or not second or first == second:
            raise PermissionError(f"Paired bench requires distinct independently reviewed {key} values.")


def target_profile(bench, device_id):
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
    return "http://127.0.0.1:" + str(target.get("appium_port", 4723))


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
        profile = _read_scope(path, token)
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


def check_plan(plan, devices, bench):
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


def check_compiled(config, serial, bench):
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
