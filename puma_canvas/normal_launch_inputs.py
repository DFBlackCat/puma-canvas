"""Validate and stage an explicitly retained Normal launch ZIP; never starts a service."""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import zipfile


from puma_canvas.normal_bench import APPROVED_PORT_RANGE, DIGEST, V2_SCHEMA

_BEFORE_NAME = re.compile(r"normal-bench-before(?:-[A-Za-z0-9_-]{1,64})?\.json")
_V2_UNIQUE_KEYS = (
    "target_id",
    "hardware_serial_sha256",
    "target_serial",
    "appium_pid",
    "appium_port",
    "system_port",
    "before_state_receipt_sha256",
)


def _stage_v2_launch_inputs(data, contents, digest, item):
    root = item("normal-bench-profile.json")
    if root.get("schema") != V2_SCHEMA or Path(root.get("data_dir", "")).resolve() != data:
        raise ValueError("The selected workspace or v2 bench schema does not match the reviewed package.")
    targets = root.get("targets")
    if not isinstance(targets, list) or not targets:
        raise ValueError("The v2 bench package must contain at least one reviewed target.")
    expected_before = set()
    seen = {k: set() for k in _V2_UNIQUE_KEYS}
    usb_targets = {}
    wifi_targets = {}
    for entry in targets:
        if not isinstance(entry, dict):
            raise ValueError("Invalid v2 target entry.")
        tid = entry.get("target_id")
        hw = entry.get("hardware_serial_sha256")
        if (not isinstance(tid, str) or not DIGEST.fullmatch(tid)
                or not isinstance(hw, str) or not DIGEST.fullmatch(hw) or tid != hw):
            raise ValueError("The bench target ID must match its 64-character hardware identity hash.")
        port = entry.get("appium_port")
        sys_port = entry.get("system_port")
        pid = entry.get("appium_pid")
        if (type(port) is not int or port not in APPROVED_PORT_RANGE
                or type(sys_port) is not int or not 8200 <= sys_port <= 8299
                or type(pid) is not int or not 1 <= pid <= 2**31 - 1):
            raise ValueError("v2 target ports or PID are outside the approved bench bounds.")
        for key in _V2_UNIQUE_KEYS:
            value = entry.get(key)
            if not value or value in seen[key]:
                raise ValueError(f"v2 package requires distinct {key} values across all targets.")
            seen[key].add(value)
        before_name = entry.get("before_state_file", f"normal-bench-before-{tid}.json")
        if not isinstance(before_name, str) or not _BEFORE_NAME.fullmatch(before_name) or before_name in expected_before:
            raise ValueError("v2 before-state member name is invalid or duplicated.")
        expected_before.add(before_name)
        if before_name not in contents or entry.get("before_state_receipt_sha256") != digest(before_name):
            raise ValueError("The original before-state does not match the reviewed v2 target.")
        endpoint = entry.get("target_serial", "")
        if ":" in endpoint:
            wifi_targets[endpoint] = hw
        else:
            usb_targets[endpoint] = hw
    if set(contents) != {"normal-bench-profile.json", "reviewed-launch-parameters.json", *expected_before}:
        raise ValueError("Unsupported or ambiguous v2 launch input members.")
    params = item("reviewed-launch-parameters.json")
    allowed_fields = {"DataDir", "ReviewedBenchProfileSha256", "ReviewedProbeUsbSerial",
                      "ReviewedProbeWifiEndpoint", "ReviewedProbeHardwareSerial"}
    if (not {"DataDir", "ReviewedBenchProfileSha256"} <= set(params)
            or not set(params) <= allowed_fields
            or Path(params["DataDir"]).resolve() != data
            or params["ReviewedBenchProfileSha256"] != digest("normal-bench-profile.json")):
        raise ValueError("The launch scope and review digest do not match the v2 package.")
    if "ReviewedProbeUsbSerial" in params and params["ReviewedProbeUsbSerial"] not in usb_targets:
        raise ValueError("The supplied USB phone serial does not match any reviewed bench target.")
    if "ReviewedProbeWifiEndpoint" in params:
        ep = params["ReviewedProbeWifiEndpoint"]
        if ep not in wifi_targets:
            raise ValueError("The supplied Wi-Fi endpoint does not match any reviewed bench target.")
        if "ReviewedProbeHardwareSerial" in params:
            hw_sha = hashlib.sha256(str(params["ReviewedProbeHardwareSerial"]).encode()).hexdigest()
            if hw_sha != wifi_targets[ep]:
                raise ValueError("The supplied hardware serial does not match the reviewed Wi-Fi bench target.")
    elif "ReviewedProbeHardwareSerial" in params:
        hw_sha = hashlib.sha256(str(params["ReviewedProbeHardwareSerial"]).encode()).hexdigest()
        if hw_sha not in set(usb_targets.values()) | set(wifi_targets.values()):
            raise ValueError("The supplied hardware serial does not match any reviewed bench target.")
    return params


def stage_launch_inputs(data, raw, expected):
    if not isinstance(raw,bytes) or len(raw)>200000 or not re.fullmatch("[a-f0-9]{64}",expected or "") or hashlib.sha256(raw).hexdigest()!=expected:
        raise ValueError("The exact retained reviewed-input ZIP SHA-256 differs.")
    data=Path(data).resolve(strict=True)
    if not (data/"workbench.sqlite3").is_file():
        raise ValueError("Select the very same dedicated workspace where the test phones were registered.")
    single={"normal-bench-profile.json","normal-bench-before.json","reviewed-launch-parameters.json"}
    dual={"normal-bench-profile.json","normal-bench-before-usb.json","normal-bench-profile-usb.json",
          "normal-bench-before-wifi.json","normal-bench-profile-wifi.json","reviewed-launch-parameters.json"}
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        infos=z.infolist()
        names={e.filename for e in infos}
        is_v1 = names in (single, dual)
        if len(infos) != len(names) or any(e.is_dir() or stat.S_ISLNK(e.external_attr>>16) for e in infos):
            raise ValueError("Unsupported or ambiguous launch input members.")
        if is_v1:
            if any(not 1<=e.file_size<=16384 for e in infos):
                raise ValueError("Unsupported or ambiguous launch input members.")
        else:
            if (not {"normal-bench-profile.json","reviewed-launch-parameters.json"} <= names
                    or any(e.filename not in ("normal-bench-profile.json","reviewed-launch-parameters.json")
                           and not _BEFORE_NAME.fullmatch(e.filename) for e in infos)
                    or any(not 1<=e.file_size<=(131072 if e.filename=="normal-bench-profile.json" else 16384) for e in infos)):
                raise ValueError("Unsupported or ambiguous launch input members.")
        contents={name:z.read(name) for name in names}
    def digest(name):
        return hashlib.sha256(contents[name]).hexdigest()
    def item(name):
        def unique(pairs):
            obj={}
            for k,v in pairs:
                if k in obj:
                    raise ValueError("Ambiguous launch input field.")
                obj[k]=v
            return obj
        parsed=json.loads(contents[name],object_pairs_hook=unique)
        if not isinstance(parsed,dict):
            raise ValueError("Expected a launch input object.")
        return parsed
    if not is_v1 or item("normal-bench-profile.json").get("schema") == V2_SCHEMA:
        params = _stage_v2_launch_inputs(data, contents, digest, item)
    else:
        params=item("reviewed-launch-parameters.json")
        expected_fields={"DataDir","ReviewedBenchProfileSha256"}
        root=item("normal-bench-profile.json")
        if len(contents["normal-bench-profile.json"])>16384:
            raise ValueError("Unsupported or ambiguous launch input members.")
        roles=("",) if names==single else ("-usb","-wifi")
        if len(roles)==2 and (root.get("schema")!="canvas.windows-normal-bench-pair/1"
                or any(root.get(kind+"_sha256")!=digest("normal-bench-profile-"+kind+".json") for kind in ("usb","wifi"))):
            raise ValueError("The reviewed pair manifest does not match both exact profiles.")
        for role in roles:
            entry=item("normal-bench-profile"+role+".json")
            if (entry.get("schema")!="canvas.windows-normal-bench/1" or Path(entry.get("data_dir","")).resolve()!=data
                    or entry.get("before_state_receipt_sha256")!=digest("normal-bench-before"+role+".json")):
                raise ValueError("The selected workspace or original before-state does not match the reviewed profile.")
            endpoint=entry.get("target_serial","")
            if ":" in endpoint:
                expected_fields |= {"ReviewedProbeWifiEndpoint","ReviewedProbeHardwareSerial"}
                same=(params.get("ReviewedProbeWifiEndpoint")==endpoint
                      and hashlib.sha256(str(params.get("ReviewedProbeHardwareSerial","")).encode()).hexdigest()==entry["hardware_serial_sha256"])
            else:
                expected_fields.add("ReviewedProbeUsbSerial")
                same=params.get("ReviewedProbeUsbSerial")==endpoint
            if not same:
                raise ValueError("The supplied launch parameters do not match the exact reviewed endpoint.")
        if (set(params)!=expected_fields or Path(params["DataDir"]).resolve()!=data
                or params["ReviewedBenchProfileSha256"]!=digest("normal-bench-profile.json")):
            raise ValueError("The launch scope and review digest do not match the package.")
    home=data/"reviewed-inputs"
    home.mkdir(exist_ok=True)
    if home.is_symlink() or not home.resolve().is_relative_to(data):
        raise ValueError("The private launch input folder cannot resolve outside its workspace.")
    destination=home/expected
    if destination.exists():
        if destination.is_symlink() or not destination.is_dir() or any(
            not (destination/name).is_file() or (destination/name).is_symlink()
            or (destination/name).read_bytes()!=value for name,value in contents.items()
        ):
            raise ValueError("A previous staged input differs; the existing files were not changed.")
    else:
        with tempfile.TemporaryDirectory(dir=home) as tmp:
            pending=Path(tmp)/"complete"; pending.mkdir()
            for name,value in contents.items():
                with (pending/name).open("xb") as f:
                    f.write(value);f.flush();os.fsync(f.fileno())
            os.rename(pending,destination)
    return {**params,"ReviewedInputDirectory":str(destination)}
