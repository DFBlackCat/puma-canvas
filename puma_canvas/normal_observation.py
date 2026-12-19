"""Operator-invoked, targeted readback for a dedicated Normal bench.

No command runs on import. Machine readings and operator visual statements are
separate, and neither supplies Canvas's independent run/cleanup approval.
"""
from datetime import datetime, timezone
from hashlib import sha256
from ipaddress import IPv4Address
from pathlib import Path
import json
import re
import subprocess

from puma_canvas.normal_bench import APPROVED_PORT_RANGE, CHROME, EXPECTED_VERSIONS

HELPERS = ("io.appium.settings", "io.appium.uiautomator2.server", "io.appium.uiautomator2.server.test")
POLICY = ("hidden_api_policy", "hidden_api_policy_pre_p_apps", "hidden_api_policy_p_apps")


def target(registered, did, serial, hardware):
    if (not all(isinstance(value, str) for value in (did,serial,hardware))
            or not re.fullmatch(r"[A-Za-z0-9]{6,40}", hardware)
            or sha256(hardware.encode()).hexdigest() != did or registered.get("id") != did
            or registered.get("serial") != serial or not registered.get("active_epoch_id")
            or registered.get("device_origin") != "physical" or registered.get("is_synthetic")):
        raise PermissionError("The requested endpoint does not match the exact registered phone and its current epoch.")
    if serial != hardware:
        ip, sep, port = serial.partition(":")
        try:
            valid = sep and str(IPv4Address(ip)) == ip and port.isascii() and port.isdecimal() and 1024 <= int(port) <= 65535
        except ValueError:
            valid = False
        if not valid:
            raise PermissionError("The requested endpoint is not that registered USB or exact local Wi-Fi transport.")


class WindowsReadback:
    """Restricts release readbacks to named commands; caller owns exact Windows ADB path."""
    def __init__(self, adb, expected_sha256):
        import os
        if os.name != "nt":
            raise PermissionError("Use the intended Windows bench only.")
        self.binary = Path(adb)
        if (not self.binary.is_absolute() or self.binary.name.casefold() != "adb.exe"
                or not isinstance(expected_sha256,str) or not re.fullmatch(r"[a-f0-9]{64}",expected_sha256)
                or sha256(self.binary.read_bytes()).hexdigest() != expected_sha256):
            raise PermissionError("The existing ADB executable must match its separately retained digest.")
        self.adb_sha256 = expected_sha256

    def __call__(self, serial, *command):
        allowed = {("get-state",), ("shell","getprop","ro.serialno"), ("shell","getprop","ro.product.model"),
                   ("shell","getprop","ro.build.version.release")}
        allowed.update(("shell","dumpsys","package",p) for p in (*HELPERS,"com.android.chrome"))
        allowed.update(("shell","settings","get","global",p) for p in POLICY)
        if command not in allowed:
            raise PermissionError("An unrelated readback is not permitted.")
        result = subprocess.run([str(self.binary),"-s",serial,*command], check=True, encoding="utf-8",
                                errors="strict", stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10)
        if len(result.stdout) > 1_000_000:
            raise ValueError("Unsupported readback size.")
        return result.stdout.strip()


def collect_machine_readback(*, registered, did, serial, hardware, reader, now=None):
    """Run limited selected metadata reads through the injected, scoped reader."""
    target(registered,did,serial,hardware)
    if reader(serial,"get-state") != "device" or reader(serial,"shell","getprop","ro.serialno") != hardware:
        raise PermissionError("Exact handset identity was not independently read back. No other endpoint was used.")
    model = reader(serial,"shell","getprop","ro.product.model")
    android = reader(serial,"shell","getprop","ro.build.version.release")
    if model.casefold().replace("_"," ") != "moto g32" or android != "13":
        raise PermissionError("This collector is limited to the reviewed Moto G32 Android 13 lab targets.")
    def pkg(name):
        text = reader(serial,"shell","dumpsys","package",name)
        # Installed active package only, not stale factory/system package metadata.
        active = re.split(r"(?mi)^\s*(?:Hidden system packages|Disabled system packages|Dexopt state)\s*:",text,maxsplit=1)[0]
        m = re.search(r"(?m)^\s*versionName=([^\r\n]+)$",active)
        b = re.search(r"(?m)^\s*versionCode=(\d+)(?:\s|$)",active)
        if not m or not b:
            raise ValueError(f"The installed version of {name} was not established.")
        return {"version":m[1].strip(),"build":b[1]}
    apps = {name:pkg(name) for name in ("com.android.chrome", *HELPERS)}
    policy = {key:reader(serial,"shell","settings","get","global",key) for key in POLICY}
    if hardware != reader(serial,"shell","getprop","ro.serialno") or any(
        not (value == "null" or re.fullmatch("-?[0-9]+",value)) for value in policy.values()
    ):
        raise ValueError("Endpoint identity changed or policy readback was incomplete.")
    return {"schema":"canvas.normal-machine-readback/1","hardware_sha256":did,
            "active_epoch_id":registered["active_epoch_id"],"endpoint_sha256":sha256(serial.encode()).hexdigest(),
            "model":model,"android":android,"observed_utc":(now or datetime.now(timezone.utc)).isoformat(),
            "chrome":apps.pop("com.android.chrome"),"helpers":apps,"protected_policy":policy,
            "source":"Selected Android platform-tools metadata readback; no Appium session started."}


def build_setup_records(*, machine, host, visual, hardware):
    """Assemble checked inputs without attributing human visual confirmation to ADB."""
    did = sha256(hardware.encode()).hexdigest()
    if (machine.get("schema") != "canvas.normal-machine-readback/1" or machine.get("hardware_sha256") != did
            or host.get("runtime_versions") != EXPECTED_VERSIONS):
        raise ValueError("The supplied independent machine or host readback is not the exact setup record.")
    if (visual.get("scope_hardware_sha256") != did or visual.get("source") != "operator_visual_observation"
            or not visual.get("reference") or not all(visual.get(key) is True for key in ("signed_out","clean","offline","no_prompts"))):
        raise ValueError("A separately identified operator must observe the exact clean offline app state.")
    before = {"serial_sha256":did, "expected_action":list(CHROME),"chrome_version":machine["chrome"]["version"],
              "chrome_build":machine["chrome"]["build"],"chrome_signed_out_clean_test_profile":True,
              "chrome_ready_no_prompts":True,"chrome_offline_test_scope":True,
              "protected_policy":machine["protected_policy"],"versioned_helpers":machine["helpers"],
              "machine_observation":machine,"operator_visual_observation":visual}
    raw = (json.dumps(before, sort_keys=True, separators=(",",":"))+"\n").encode()
    observation = {**host,"schema":"canvas.normal-setup-observation/1","device_id":did,"hardware_serial":hardware,
                   "active_epoch_id":machine["active_epoch_id"],"action":list(CHROME),"url":"about:blank",
                   "observed_utc":machine["observed_utc"],"before_state_sha256":sha256(raw).hexdigest(),
                   "chrome_version":machine["chrome"]["version"],"chrome_build":machine["chrome"]["build"],
                   "signed_out_clean_offline_no_prompts":True,"visual_source":"operator_visual_observation"}
    return raw, (json.dumps(observation, sort_keys=True, separators=(",",":"))+"\n").encode()


def compare_cleanup_machine(before, after):
    """Return observed parity only; no inference from process exit or mutable pledges."""
    if (not isinstance(before,dict) or not isinstance(after,dict) or
            before.get("schema") != "canvas.normal-machine-readback/1" or after.get("schema") != before["schema"]
            or any(not before.get(k) or before.get(k) != after.get(k) for k in ("hardware_sha256","active_epoch_id","endpoint_sha256"))):
        raise ValueError("The two readings do not belong to the same exact endpoint and handset enrollment.")
    if datetime.fromisoformat(after["observed_utc"]) <= datetime.fromisoformat(before["observed_utc"]):
        raise ValueError("The second observation must follow the first.")
    groups = ("protected_policy","helpers","chrome")
    delta = [k for k in groups if not before.get(k) or before.get(k) != after.get(k)]
    return {"differences":delta,"machine_readback_matches":not delta,"session_cleanup_independently_verified":False,
            "app_outcome_independently_verified":False,"reuse_authorized":False}


def observe_existing_host(*, runtime_files, port, pid, system_port, locator, reviewed_cli_sha256):
    """Compare separately retained file digests with one already-established listener."""
    if (set(runtime_files) != set(EXPECTED_VERSIONS) or type(pid) is not int or not 1 <= pid < 2**31
            or type(port) is not int or port not in APPROVED_PORT_RANGE
            or type(system_port) is not int or not 8200 <= system_port <= 8299):
        raise ValueError("Use exact reviewed host identities and an approved bench loopback listener/driver port (4723..4799).")
    observed = {}
    for name, entry in runtime_files.items():
        path = Path(entry["path"])
        expected = entry["sha256"]
        if not path.is_absolute() or not re.fullmatch(r"[a-f0-9]{64}",expected):
            raise ValueError("Use existing absolute known executable or package manifest and retained SHA-256.")
        with path.open("rb") as stream:
            hasher=sha256()
            while block := stream.read(1024*1024):
                hasher.update(block)
        if hasher.hexdigest() != expected:
            raise ValueError("An existing host executable or manifest changed.")
        if name != "node":
            entrypoint = json.loads(path.read_text(encoding="utf-8"))
            pkg = "appium" if name == "appium" else "appium-uiautomator2-driver"
            if entrypoint.get("name") != pkg or entrypoint.get("version") != EXPECTED_VERSIONS[name]:
                raise ValueError("The existing reviewed host package version differs.")
        observed[name] = {"path":str(path.resolve()),"version":EXPECTED_VERSIONS[name],"sha256":expected}
    proc = locator(pid,port)
    if (not isinstance(proc,dict) or Path(proc.get("exe") or "").resolve() != Path(observed["node"]["path"])
            or not isinstance(proc.get("argv"),str) or not proc["argv"].strip()):
        raise ValueError("The observed owner of the existing loopback listener differs.")
    command_check = verify_canonical_appium_command(argv=proc["argv"],node=observed["node"]["path"],
                         appium_manifest=observed["appium"]["path"],reviewed_cli_sha256=reviewed_cli_sha256,port=port)
    return {"runtime_versions":dict(EXPECTED_VERSIONS),"host_files":observed,"loopback_port":port,
            "appium_cli_sha256":command_check["cli_sha256"],"explicit_driver":command_check["explicit_driver"],
            "driver_runtime_independently_verified":False,
            "appium_pid":pid,"system_port":system_port,
            "appium_command_sha256":sha256(proc["argv"].encode()).hexdigest(),
            "source":"Independently retained file digests and existing loopback listener process readback.",
            "opened_driver_session":False}


def registered_from_workspace(data, did):
    """Read the current exact registry and pledge without initializing any workspace."""
    import sqlite3
    from contextlib import closing
    from puma_canvas.test_device_registry import require_current_pledge
    target_db = Path(data).resolve() / "workbench.sqlite3"
    if not target_db.is_file() or not isinstance(did, str) or not re.fullmatch(r"[a-f0-9]{64}",did):
        raise ValueError("Use the intended isolated Canvas profile and an exact registered phone ID.")
    with closing(sqlite3.connect(target_db.as_uri()+"?mode=ro",uri=True,timeout=3)) as db:
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT id,serial,details FROM devices WHERE id=?",(did,)).fetchone()
        if not row:
            raise LookupError("The selected phone is not registered.")
        require_current_pledge(db,did,serial=row["serial"])
        epoch = db.execute("SELECT id FROM device_epochs WHERE device_id=? AND is_active=1",(did,)).fetchone()
        detail = json.loads(row["details"])
    return {**detail,"id":did,"serial":row["serial"],"active_epoch_id":epoch["id"]}


def verify_canonical_appium_command(*, argv, node, appium_manifest, reviewed_cli_sha256, port):
    """Bind the existing process command to an exact local Appium CLI, not merely Node.

    This cannot prove which UiAutomator2 code the process loaded. An independently
    retained driver configuration/loaded-runtime proof is still needed.
    """
    if not isinstance(argv,str) or not re.fullmatch(r"[a-f0-9]{64}",reviewed_cli_sha256 or ""):
        raise ValueError("An independently retained Appium CLI digest is required.")
    if type(port) is not int or port not in APPROVED_PORT_RANGE:
        raise ValueError("The process does not have an approved loopback port.")
    node = Path(node).resolve(strict=True)
    manifest = Path(appium_manifest).resolve(strict=True)
    pkg = json.loads(manifest.read_text(encoding="utf-8"))
    entry = pkg.get("bin")
    entry = entry.get("appium") if isinstance(entry,dict) else entry
    if (pkg.get("name")!="appium" or pkg.get("version")!=EXPECTED_VERSIONS["appium"]
            or not isinstance(entry,str) or Path(entry).is_absolute() or ".." in Path(entry).parts):
        raise ValueError("The approved Appium package did not declare one supported local entrypoint.")
    cli = (manifest.parent / entry).resolve(strict=True)
    if not cli.is_relative_to(manifest.parent):
        raise ValueError("The Appium CLI is not within the reviewed package.")
    with cli.open("rb") as f:
        data = f.read(2_000_001)
    if len(data)>2_000_000 or sha256(data).hexdigest()!=reviewed_cli_sha256:
        raise ValueError("The Appium CLI bytes differ from the separately retained digest.")
    arguments = [str(node),str(cli),"--address","127.0.0.1","--port",str(port),"--use-drivers","uiautomator2"]
    canonical = subprocess.list2cmdline(arguments)
    # Windows may quote both executable paths even when no space requires it;
    # the remaining arguments must still match exactly with no extra flags.
    if any('"' in token or '\r' in token or '\n' in token for token in arguments[:2]):
        raise ValueError("Ambiguous executable path.")
    fully_quoted = '"' + arguments[0] + '" "' + arguments[1] + '" ' + subprocess.list2cmdline(arguments[2:])
    if argv not in {canonical,fully_quoted}:
        raise ValueError("The observed process is not the canonical reviewed Appium command.")
    return {"cli_sha256":reviewed_cli_sha256,"explicit_driver":"uiautomator2",
            "driver_runtime_independently_verified":False}


def installed_pin_inventory(*, adb, node, appium_manifest, driver_manifest, node_version_reader, ports=(4723, 4725)):
    """Observe exact approved existing files only; never start ADB, Node or Appium."""
    if not ports or any(type(port) is not int or port not in APPROVED_PORT_RANGE for port in ports):
        raise ValueError("All requested Appium loopback ports must be within 4723..4799.")
    p = {key:Path(value).resolve(strict=True) for key,value in
         (("adb",adb),("node",node),("appium",appium_manifest),("uiautomator2",driver_manifest))}
    if p["adb"].name.casefold()!="adb.exe" or p["node"].name.casefold()!="node.exe":
        raise ValueError("Select existing Android platform-tools adb.exe and the Node executable used by Appium.")
    sdk = p["adb"].parent/"source.properties"
    sdk_text=sdk.read_text(encoding="utf-8")
    version=re.search(r"(?m)^Pkg\.Revision\s*=\s*([0-9.]+)\s*$",sdk_text)
    if not version:
        raise ValueError("Installed platform-tools identity is missing beside the selected ADB.")
    observed_node=node_version_reader(p["node"])
    if observed_node!=EXPECTED_VERSIONS["node"]:
        raise ValueError("The selected Node version differs from the reviewed Windows bench.")
    files={}
    packages={}
    for key in ("appium","uiautomator2"):
        raw=p[key].read_bytes()
        record=json.loads(raw)
        required="appium" if key=="appium" else "appium-uiautomator2-driver"
        if (p[key].name!="package.json" or record.get("name")!=required
                or record.get("version")!=EXPECTED_VERSIONS[key]):
            raise ValueError("Use the package manifests from the existing reviewed Appium and UiAutomator2 installations.")
        packages[key]=record
        files[key]={"path":str(p[key]),"sha256":sha256(raw).hexdigest(),"version":record["version"]}
    bin_path=packages["appium"].get("bin")
    bin_path=bin_path.get("appium") if isinstance(bin_path,dict) else bin_path
    if not isinstance(bin_path,str) or Path(bin_path).is_absolute() or ".." in Path(bin_path).parts:
        raise ValueError("The installed Appium CLI entrypoint cannot be identified.")
    cli=(p["appium"].parent/bin_path).resolve(strict=True)
    if not cli.is_relative_to(p["appium"].parent) or not cli.is_file():
        raise ValueError("The configured Appium CLI is outside the selected package.")
    files["node"]={"path":str(p["node"]),"sha256":sha256(p["node"].read_bytes()).hexdigest(),"version":observed_node}
    owner_fmt=[p["node"],cli]
    launch={str(port):subprocess.list2cmdline([*map(str,owner_fmt),"--address","127.0.0.1","--port",str(port),
                                              "--use-drivers","uiautomator2"]) for port in ports}
    return {"schema":"canvas.windows-installed-pin-inventory/1","host_files":files,
            "adb":{"path":str(p["adb"]),"sha256":sha256(p["adb"].read_bytes()).hexdigest(),
                   "platform_tools_version":version[1]},
            "appium_cli":{"path":str(cli),"sha256":sha256(cli.read_bytes()).hexdigest()},
            "canonical_appium_argv":launch,
            "scope":"Read existing local file bytes and versions only; trust and running driver identity not inferred."}


def windows_pe_version(path):
    import os
    if os.name!="nt":
        raise PermissionError("Inspect the exact existing Windows installation only.")
    system_root=Path(os.environ.get("SystemRoot",""))
    powershell=system_root/"System32/WindowsPowerShell/v1.0/powershell.exe"
    if not powershell.is_absolute() or not powershell.is_file():
        raise PermissionError("The known local Windows PowerShell executable was not found.")
    env={**os.environ,"CANVAS_INSPECTED_NODE_FILE":str(path)}
    output=subprocess.run([str(powershell),"-NoProfile","-NonInteractive","-Command",
                "(Get-Item -LiteralPath $env:CANVAS_INSPECTED_NODE_FILE).VersionInfo.ProductVersion"],
                env=env,text=True,capture_output=True,check=True,timeout=8)
    return output.stdout.strip().removeprefix("v")


def read_runtime_pin_inventory(path, digest):
    with Path(path).open("rb") as stream:
        raw=stream.read(32769)
    if len(raw)>32768 or not isinstance(digest,str) or sha256(raw).hexdigest()!=digest:
        raise ValueError("The operator-approved inventory is missing or its separately retained SHA-256 differs.")
    result=json.loads(raw)
    if result.get("schema")!="canvas.windows-installed-pin-inventory/1":
        raise ValueError("Choose a retained Canvas Windows runtime inventory.")
    return result
