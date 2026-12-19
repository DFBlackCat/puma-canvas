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
        if (len(infos)!=len(names) or names not in (single,dual) or any(e.is_dir() or stat.S_ISLNK(e.external_attr>>16)
                or not 1<=e.file_size<=16384 for e in infos)):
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
    params=item("reviewed-launch-parameters.json")
    expected_fields={"DataDir","ReviewedBenchProfileSha256"}
    root=item("normal-bench-profile.json")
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
