"""Portable command-line entry point for an editable Canvas source checkout."""
import argparse
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import tempfile
import threading
from urllib.request import urlopen


def _source():
    return Path(__file__).resolve().parent.parent


def _launch(cmd, args, smoke):
    project=_source()
    if not (project/"VERSION").is_file() or not (project/"ui"/"canvas.html").is_file():
        raise SystemExit("Canvas runtime assets are missing. Install from the full editable Canvas checkout.")
    env=dict(os.environ,PYTHONNOUSERSITE="1",PYTHONUTF8="1",PUMA_MAP_OFFLINE="1")
    research_root = args.research_root or Path(env.get("PUMA_RESEARCH_ROOT") or project.parent)
    env["PUMA_RESEARCH_ROOT"] = str(research_root.resolve())
    command=[sys.executable,str(project/"server.py"),"--native-only","--port",str(args.port)]
    if cmd=="demo":
        command.append("--preview")
    if args.no_browser or smoke:
        command.append("--no-browser")
    if not smoke:
        if not args.data_dir:
            raise SystemExit("Pass a separate --data-dir for this verified installation.")
        return subprocess.call([*command,"--data-dir",str(args.data_dir.resolve())],cwd=project,env=env)
    if args.data_dir:
        raise SystemExit("--smoke-check creates its own temporary profile; do not supply --data-dir.")
    with tempfile.TemporaryDirectory(prefix="puma-canvas-smoke-") as folder:
        with tempfile.TemporaryFile(mode="w+",encoding="utf-8") as errors:
            proc=subprocess.Popen([*command,"--data-dir",folder],cwd=project,env=env,text=True,
                                  encoding="utf-8",stdout=subprocess.PIPE,stderr=errors)
            lines=queue.Queue()
            def read():
                try:
                    for line in proc.stdout: lines.put(line)
                finally:
                    lines.put(None)
            threading.Thread(target=read,daemon=True).start()
            try:
                while True:
                    line=lines.get(timeout=35)
                    if line is None:
                        errors.seek(0)
                        raise RuntimeError(errors.read()[-1500:] or "Canvas did not announce a local endpoint.")
                    match=re.search(r"http://127\.0\.0\.1:\d+/",line)
                    if match:
                        with urlopen(match.group()+"api/bootstrap",timeout=10) as r:
                            result=json.load(r)
                        if not result.get("preview") or result.get("active_scenario_runs"):
                            raise RuntimeError("The expected inert Demo did not start.")
                        print(f"Canvas {result['app_version']} · isolated Demo smoke passed.")
                        return 0
            finally:
                try:
                    proc.terminate()
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=5)
                finally:
                    if proc.stdout:
                        proc.stdout.close()


def _pack_ledger(args):
    from hashlib import sha256
    from puma_canvas.pumax import CORE, DIGEST, MAX_FILES, MAX_MEMBER, MAX_TOTAL, _object_pairs, write_package
    remaining = MAX_TOTAL - MAX_MEMBER
    def read_with_limit(path):
        nonlocal remaining
        limit = min(remaining, MAX_MEMBER)
        with path.open("rb") as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise ValueError("input exceeds the member or package limit")
        remaining -= len(data)
        return data
    if args.output.suffix.lower() != ".pumax":
        raise ValueError("Choose a new output file ending in .pumax.")
    if len(args.screenshot) + len(args.view_tree) + len(CORE) + 1 > MAX_FILES:
        raise ValueError("Too many evidence files for one portable package.")
    if (args.screenshot or args.view_tree) and not args.confirm_media_reviewed:
        raise ValueError("Confirm that you reviewed the evidence contents before copying media into this package.")
    media = {}
    for kind, suffix, records in (("screenshots", ".png", args.screenshot), ("view_trees", ".xml", args.view_tree)):
        for pos, (filename, expected) in enumerate(records, 1):
            source = Path(filename)
            expected = expected.lower()
            if source.suffix.lower() != suffix or not DIGEST.fullmatch(expected):
                raise ValueError(f"Supply a {suffix} file and its previously recorded SHA-256.")
            data = read_with_limit(source)
            if sha256(data).hexdigest() != expected:
                raise ValueError(f"The supplied {suffix} evidence does not match its retained SHA-256.")
            media[f"media/{kind}/{pos}{suffix}"] = data
    metadata = json.loads(read_with_limit(args.metadata), object_pairs_hook=_object_pairs)
    workflow = json.loads(read_with_limit(args.workflow), object_pairs_hook=_object_pairs)
    result = write_package(args.output, metadata=metadata, workflow=workflow,
                           original_ledger=read_with_limit(args.source),
                           media=media, expect_hash=args.expect_hash.lower())
    print(json.dumps({"output":str(args.output),"entry_count":result["entry_count"],
                      "head_sha256":result["head_sha256"],"manifest_sha256":result["manifest_sha256"],
                      "archive_sha256":result["archive_sha256"],
                      "scope":"One supplied source ledger; file integrity only."}, indent=2))
    return 0


def _runtime_pins(args):
    from puma_canvas.normal_observation import read_runtime_pin_inventory
    if bool(args.runtime_pins)!=bool(args.expect_runtime_pins_sha256):
        raise ValueError("Choose the retained runtime pin inventory and its recorded SHA-256 together.")
    return read_runtime_pin_inventory(args.runtime_pins,args.expect_runtime_pins_sha256) if args.runtime_pins else None


def _normal_adb_reader(args):
    from puma_canvas.normal_observation import WindowsReadback
    pins=_runtime_pins(args)
    if pins is not None:
        if args.adb or args.adb_sha256:
            raise ValueError("Do not mix inventory and manually selected executable pins.")
        return WindowsReadback(pins["adb"]["path"],pins["adb"]["sha256"])
    if not args.adb or not args.adb_sha256:
        raise ValueError("Supply the retained runtime pin inventory.")
    return WindowsReadback(args.adb,args.adb_sha256)


def main():
    parser=argparse.ArgumentParser(prog="puma-canvas")
    subs=parser.add_subparsers(dest="cmd",required=True)
    for mode in ("start","demo"):
        p=subs.add_parser(mode)
        p.add_argument("--research-root",type=Path)
        p.add_argument("--data-dir",type=Path)
        p.add_argument("--port",type=int,default=0)
        p.add_argument("--no-browser",action="store_true")
        if mode=="demo":
            p.add_argument("--smoke-check",action="store_true")
    doctor = subs.add_parser("doctor")
    doctor.add_argument("--research-root", type=Path)
    doctor.add_argument("--recorded-locale", help="Classify an existing language record; do not query a phone")
    doctor.add_argument("--full", action="store_true", help="Run full canvas.doctor/2 diagnostics across all five domains")
    doctor.add_argument("--json", action="store_true", help="Print JSON output (default)")
    doctor.add_argument("--data-dir", type=Path, help="Inspect Journal and output paths inside this data directory")
    doctor.add_argument("--platform", choices=("all", "android", "ios"), default="all")
    doctor.add_argument("--export", type=Path, help="Write a sanitised diagnostic bundle JSON file")
    doctor.add_argument("--remediate", help="Apply or preview a scoped remediation action ID")
    doctor.add_argument("--authorize", action="store_true", help="Explicitly authorise a remediation action")
    doctor.add_argument("--dry-run", action="store_true", help="Preview remediation without making changes")
    rt_cmd = subs.add_parser("runtime", help="Inspect, verify, or generate SBOM for the managed runtime")
    rt_cmd.add_argument("action", choices=("status", "probe", "verify-bundle", "sbom"))
    rt_cmd.add_argument("--bundle", type=Path, help="Offline bundle directory for verify-bundle")
    rt_cmd.add_argument("--lock-file", type=Path, help="Optional lock file for status or sbom")
    rt_cmd.add_argument("--output", type=Path, help="Optional output file for generated SBOM JSON")
    smoke_cmd = subs.add_parser("ios-smoke", help="Run the native NFI PUMA Safari smoke harness or emit an honest pending packet")
    smoke_cmd.add_argument("--udid", required=True, help="Target iOS device or simulator UDID")
    smoke_cmd.add_argument("--url", default="https://example.test/", help="Benign URL to open in a new Safari tab")
    smoke_cmd.add_argument("--output", type=Path, required=True, help="Output directory for smoke_result.json and logs")
    smoke_cmd.add_argument("--appium-url", default="http://127.0.0.1:4723", help="Appium server URL")
    smoke_cmd.add_argument("--xcode-org-id", default="", help="Optional Apple Development Team ID")
    smoke_cmd.add_argument("--xcode-signing-id", default="", help="Optional signing identity label")
    smoke_cmd.add_argument("--updated-wda-bundle-id", default="", help="Optional custom WebDriverAgent bundle ID")
    smoke_cmd.add_argument("--simulator", action="store_true", help="Mark target as an iOS Simulator")
    smoke_cmd.add_argument("--compare-canvas", action="store_true", help="Include Canvas comparison block")
    smoke_cmd.add_argument("--dry-run", action="store_true", help="Emit a dry-run pending packet without contacting Appium")
    observe = subs.add_parser("observe-normal-phone", help="Explicit Windows metadata readback for one registered lab phone; never opens Appium")
    observe.add_argument("--data-dir",type=Path,required=True)
    observe.add_argument("--device-id",required=True)
    observe.add_argument("--endpoint",required=True)
    observe.add_argument("--hardware",required=True)
    observe.add_argument("--adb",type=Path)
    observe.add_argument("--adb-sha256")
    observe.add_argument("--runtime-pins",type=Path)
    observe.add_argument("--expect-runtime-pins-sha256")
    observe.add_argument("--output",type=Path,required=True)
    observe.add_argument("--confirm-dedicated-test-phone",action="store_true")
    managed = subs.add_parser("review-normal-cleanup", help="Inspect an exact owned cleanup, or explicitly confirm matching fresh readback")
    managed.add_argument("--data-dir",type=Path,required=True)
    managed.add_argument("--device-id",required=True)
    managed.add_argument("--endpoint",required=True)
    managed.add_argument("--hardware",required=True)
    managed.add_argument("--adb",type=Path)
    managed.add_argument("--adb-sha256")
    managed.add_argument("--runtime-pins",type=Path)
    managed.add_argument("--expect-runtime-pins-sha256")
    managed.add_argument("--confirm-dedicated-test-phone",action="store_true")
    managed.add_argument("--confirm",action="store_true",help="Request interactive confirmation after fresh machine readback")
    compose = subs.add_parser("compose-normal-observation", help="Bind retained machine readback to separately observed app state and an existing listener")
    compose.add_argument("--machine",type=Path,required=True)
    compose.add_argument("--expect-machine-sha256",required=True)
    compose.add_argument("--hardware",required=True)
    compose.add_argument("--visual-observation-reference",required=True)
    compose.add_argument("--observed-clean-signed-out-offline-no-prompts",action="store_true")
    compose.add_argument("--listener-pid",type=int,required=True)
    compose.add_argument("--listener-port",type=int,required=True)
    compose.add_argument("--appium-cli-sha256")
    compose.add_argument("--runtime-pins",type=Path)
    compose.add_argument("--expect-runtime-pins-sha256")
    compose.add_argument("--driver-port",type=int,required=True)
    for pin in ("node","appium","uiautomator2"):
        compose.add_argument("--"+pin,nargs=2,metavar=("EXISTING_FILE","RETAINED_SHA256"))
    compose.add_argument("--output-folder",type=Path,required=True)
    cleanup = subs.add_parser("compare-normal-readbacks", help="Compare independently retained before/after phone metadata offline; never releases quarantine")
    cleanup.add_argument("--before",type=Path,required=True)
    cleanup.add_argument("--after",type=Path,required=True)
    cleanup.add_argument("--expect-before-sha256",required=True)
    cleanup.add_argument("--expect-after-sha256",required=True)
    trust = subs.add_parser("inspect-cleanup-trust", help="Read an independently provisioned Windows cleanup trust record; no release or enrollment")
    trust.add_argument("--config",type=Path,required=True)
    trust.add_argument("--expect-sha256",required=True)
    inventory = subs.add_parser("inspect-normal-runtime", help="Create one pin inventory from installed Windows files without executing runtime tools")
    for key in ("adb","node","appium-manifest","driver-manifest","output"):
        inventory.add_argument("--"+key,type=Path,required=True)
    inventory.add_argument("--confirm-reviewed-installation",action="store_true")
    stage_reviewed = subs.add_parser("stage-normal-launch-inputs", help="Stage one exact immutable reviewed ZIP; does not start Canvas or a device")
    stage_reviewed.add_argument("--data-dir",type=Path,required=True)
    stage_reviewed.add_argument("--archive",type=Path,required=True)
    stage_reviewed.add_argument("--expect-archive-sha256",required=True)
    v=subs.add_parser("verify-chain",help="Check a Canvas run ledger or .pumax; does not prove observation")
    v.add_argument("run_dir",type=Path)
    v.add_argument("--expect-hash")
    v.add_argument("--expect-manifest")
    pack = subs.add_parser("package-ledger", help="Package one existing receipt with an independently saved ledger head")
    pack.add_argument("--source", type=Path, required=True)
    pack.add_argument("--metadata", type=Path, required=True)
    pack.add_argument("--workflow", type=Path, required=True,
                      help="Data-only plan JSON (a subset of YAML)")
    pack.add_argument("--expect-hash", required=True, help="Previously retained source ledger head")
    pack.add_argument("--output", type=Path, required=True)
    pack.add_argument("--screenshot", action="append", nargs=2, default=[], metavar=("PNG", "SHA256"))
    pack.add_argument("--view-tree", action="append", nargs=2, default=[], metavar=("XML", "SHA256"))
    pack.add_argument("--confirm-media-reviewed", action="store_true")
    selected = subs.add_parser("package-run-attempt", help="Derive one exact attempt from a saved Canvas run ZIP")
    selected.add_argument("--source", type=Path, required=True)
    selected.add_argument("--expect-archive-hash", required=True)
    selected.add_argument("--execution", required=True)
    selected.add_argument("--revision", type=int, required=True)
    selected.add_argument("--node", required=True)
    selected.add_argument("--native-attempt", required=True)
    selected.add_argument("--output", type=Path, required=True)
    selected.add_argument("--confirm-media-reviewed", action="store_true")
    comparison = subs.add_parser("compare-typed", help="Compare exact typed expectation and decoder rows without a device")
    comparison.add_argument("--expected", type=Path, required=True)
    comparison.add_argument("--decoded", type=Path, required=True)
    comparison.add_argument("--scope", type=Path, required=True)
    comparison.add_argument("--output", type=Path, required=True,
                            help="New results export (.html, .xlsx or .json)")
    mapping = subs.add_parser("map-report", help="Apply an explicit read-only CSV/TSV/JSON-to-typed decoder mapping")
    mapping.add_argument("--source", type=Path, required=True)
    mapping.add_argument("--mapping", type=Path, required=True)
    mapping.add_argument("--output", type=Path, required=True,
                         help="New typed decoder JSON; exact ingress receipt is printed on stdout")
    versions = subs.add_parser("compare-versions", help="Compare two typed reports with the same expectations and scope")
    for role in ("expected", "previous", "current", "scope", "output"):
        versions.add_argument("--" + role, type=Path, required=True)
    versions.add_argument("--previous-label", required=True)
    versions.add_argument("--current-label", required=True)
    streams = subs.add_parser("package-run-streams", help="Derive selected independent attempts from one saved Canvas run ZIP")
    streams.add_argument("--source", type=Path, required=True)
    streams.add_argument("--output", type=Path, required=True)
    streams.add_argument("--expect-archive-hash", required=True)
    streams.add_argument("--execution", required=True)
    streams.add_argument("--revision", type=int, required=True)
    streams.add_argument("--attempt", action="append", nargs=2, metavar=("NODE", "ATTEMPT"), required=True)
    kdl = subs.add_parser("check-kdl-text", help="Check original KDL actions and manifest, without importing or opening media")
    kdl.add_argument("--manifest", type=Path, required=True)
    kdl.add_argument("--actions", type=Path, required=True)
    kdl.add_argument("--expect-head")
    args=parser.parse_args()
    if args.cmd == "check-kdl-text":
        from puma_canvas.ledger.kdl_bridge import MAX_ACTIONS, MAX_MANIFEST, check_text_export
        if args.manifest.name != "manifest.json" or args.actions.name != "actions.jsonl":
            kdl.error("Choose the original KDL manifest.json and actions.jsonl files.")
        try:
            with args.manifest.open("rb") as manifest, args.actions.open("rb") as actions:
                receipt = check_text_export(manifest.read(MAX_MANIFEST + 1), actions.read(MAX_ACTIONS + 1),
                                            expected_head=args.expect_head)
        except (OSError, ValueError, TypeError, RecursionError) as error:
            kdl.error(str(error))
        print(json.dumps(receipt, indent=2))
        return 0
    if args.cmd == "map-report":
        from hashlib import sha256
        from puma_canvas.verification.adapters.csv_generic import MAX_INPUT, map_csv
        from puma_canvas.verification.adapters.json_generic import map_json
        wanted = {".csv": "csv", ".tsv": "tsv", ".json": "json"}.get(args.source.suffix.lower())
        if not wanted or args.mapping.suffix.lower() != ".json" or args.output.suffix.lower() != ".json":
            mapping.error("Choose .csv, .tsv or .json input, a .json mapping, and a new .json result path.")
        try:
            with args.source.open("rb") as source, args.mapping.open("rb") as recipe:
                adapter = map_json if wanted == "json" else map_csv
                doc, receipt = adapter(source.read(MAX_INPUT + 1), recipe.read(128 * 1024 + 1))
            if receipt["source_format"] != wanted:
                raise ValueError("The chosen file extension differs from the deliberate mapping format.")
            data = (json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
            with args.output.open("xb") as output:
                output.write(data)
        except (OSError, ValueError, TypeError, RecursionError) as error:
            mapping.error(str(error))
        print(json.dumps({**receipt, "typed_output_sha256": sha256(data).hexdigest()}, indent=2))
        return 0
    if args.cmd == "compare-versions":
        from puma_canvas.regression.diff import compare_versions
        from puma_canvas.verification.report import MAX_INPUT_BYTES
        try:
            blobs = {}
            for role in ("expected", "previous", "current", "scope"):
                source = getattr(args, role)
                if source.suffix.lower() != ".json":
                    raise ValueError("Select explicit typed JSON documents.")
                with source.open("rb") as handle:
                    blobs[role] = handle.read(MAX_INPUT_BYTES + 1)
            result = compare_versions(**blobs, previous_label=args.previous_label, current_label=args.current_label)
            if args.output.suffix.lower() != ".json":
                raise ValueError("Choose a new .json version delta path.")
            encoded = (json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
            with args.output.open("xb") as output:
                output.write(encoded)
        except (OSError, ValueError, TypeError, RecursionError) as error:
            versions.error(str(error))
        return 0
    if args.cmd == "compare-typed":
        from puma_canvas.verification.report import load_comparison, write_report
        try:
            result = load_comparison({"expected": args.expected, "decoded": args.decoded, "scope": args.scope})
            receipt = write_report(args.output, result)
        except (OSError, ValueError, TypeError, RecursionError) as error:
            comparison.error(str(error))
        print(json.dumps({**receipt, "summary": result["summary"], "review_required": True}, indent=2))
        return 0
    if args.cmd == "package-run-streams":
        if args.output.suffix.lower() != ".pumax":
            streams.error("Choose a new .pumax output path.")
        sys.path.insert(0, str(_source()))
        from pumax_selected import package_selected_streams
        from check_package import Inconsistent
        try:
            receipt = package_selected_streams(args.source, args.output,
                expected_archive_sha256=args.expect_archive_hash, execution_id=args.execution,
                revision=args.revision, attempt_keys=list(map(tuple, args.attempt)))
        except (OSError, ValueError, TypeError, KeyError, Inconsistent) as error:
            streams.error(str(error))
        print(json.dumps(receipt, indent=2))
        return 0
    if args.cmd == "package-run-attempt":
        if args.output.suffix.lower() != ".pumax":
            selected.error("Choose a new output file ending in .pumax.")
        sys.path.insert(0, str(_source()))
        from pumax_selected import package_selected_attempt
        from check_package import Inconsistent
        try:
            receipt = package_selected_attempt(args.source, args.output,
                        expected_archive_sha256=args.expect_archive_hash, execution_id=args.execution,
                        revision=args.revision, node_id=args.node, native_attempt_id=args.native_attempt,
                        confirm_media_reviewed=args.confirm_media_reviewed)
        except (OSError, TypeError, ValueError, KeyError, Inconsistent) as err:
            selected.error(str(err))
        print(json.dumps(receipt, indent=2))
        return 0
    if args.cmd == "package-ledger":
        try:
            return _pack_ledger(args)
        except (OSError, TypeError, ValueError, RecursionError) as exc:
            pack.error(str(exc))
    if args.cmd in {"start","demo"}:
        return _launch(args.cmd,args,getattr(args,"smoke_check",False))
    if args.cmd == "inspect-normal-runtime":
        if os.name!="nt" or not args.confirm_reviewed_installation:
            inventory.error("Select the existing reviewed Windows installation and explicitly confirm the selected files.")
        from hashlib import sha256
        from puma_canvas.normal_observation import installed_pin_inventory, windows_pe_version
        try:
            report=installed_pin_inventory(adb=args.adb,node=args.node,
                     appium_manifest=args.appium_manifest,driver_manifest=args.driver_manifest,node_version_reader=windows_pe_version)
            raw=(json.dumps(report,indent=2,ensure_ascii=False)+"\n").encode()
            with args.output.open("xb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            print(json.dumps({"inventory_sha256":sha256(raw).hexdigest(),"started_service":False,
                              "scope":"Retain this inventory digest; observation of local files does not establish trust."}))
            return 0
        except (OSError,ValueError,TypeError,subprocess.SubprocessError) as exc:
            inventory.error(str(exc))
    if args.cmd == "stage-normal-launch-inputs":
        import zipfile
        from puma_canvas.normal_launch_inputs import stage_launch_inputs
        try:
            with args.archive.open("rb") as stream:
                archive=stream.read(200001)
            print(json.dumps(stage_launch_inputs(args.data_dir,archive,args.expect_archive_sha256),indent=2))
            return 0
        except (OSError,ValueError,TypeError,KeyError,zipfile.BadZipFile) as exc:
            stage_reviewed.error(str(exc))
    if args.cmd == "observe-normal-phone":
        if not args.confirm_dedicated_test_phone:
            observe.error("Explicitly confirm the exact dedicated test phone before collecting metadata.")
        from puma_canvas.normal_observation import WindowsReadback, collect_machine_readback, registered_from_workspace
        try:
            if args.output.exists() or not args.output.parent.is_dir():
                raise ValueError("Choose a new observation output file, in an existing dedicated folder.")
            registered = registered_from_workspace(args.data_dir,args.device_id)
            reader = _normal_adb_reader(args)
            report = collect_machine_readback(registered=registered,did=args.device_id,serial=args.endpoint,
                                              hardware=args.hardware,reader=reader)
            report["adb_sha256"] = reader.adb_sha256
            from hashlib import sha256
            raw = (json.dumps(report,sort_keys=True,separators=(",",":"))+"\n").encode()
            with args.output.open("xb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            print(json.dumps({"observation_sha256":sha256(raw).hexdigest(),"driver_started":False,
                              "scope":"Machine metadata only. Independently observe the app and review separately."}))
            return 0
        except (OSError,ValueError,LookupError,subprocess.SubprocessError) as exc:
            observe.error(str(exc))
    if args.cmd == "review-normal-cleanup":
        if not args.confirm_dedicated_test_phone:
            managed.error("Confirm the exact dedicated test phone before selecting its metadata readback.")
        if args.confirm and not sys.stdin.isatty():
            managed.error("Cleanup confirmation requires an interactive local terminal. Nothing was retired.")
        from puma_canvas.normal_observation import WindowsReadback, registered_from_workspace
        from puma_canvas.normal_cleanup_operator import review_managed_cleanup
        def confirm_local(challenge):
            print("The exact owned driver session is absent and the fresh phone readback matches.")
            print("Confirm only after independently checking this run's expected app outcome and no unexpected change.")
            print("Retirement clears the pending marker only. It does not authorize the next run.")
            print(f"Type {challenge} to confirm, or anything else to decline.")
            return input("> ").strip()
        try:
            registered=registered_from_workspace(args.data_dir,args.device_id)
            report=review_managed_cleanup(profile=args.data_dir,registered=registered,device_id=args.device_id,
                endpoint=args.endpoint,hardware=args.hardware,reader=_normal_adb_reader(args),
                confirm=confirm_local if args.confirm else None)
        except (OSError,ValueError,KeyError,TypeError,EOFError,LookupError,subprocess.SubprocessError):
            managed.error("The exact retained evidence or selected machine state could not be established. Quarantine remains.")
        print(json.dumps(report,indent=2))
        return 0 if report["status"] in ("matches_review_needed","routine_cleanup_markers_retired") else 2
    if args.cmd == "compose-normal-observation":
        if os.name != "nt" or not args.observed_clean_signed_out_offline_no_prompts:
            compose.error("Use the isolated Windows bench and separately confirm the scope of your visual observation.")
        from hashlib import sha256
        from puma_canvas.normal_bench import _single_process
        from puma_canvas.normal_observation import observe_existing_host, build_setup_records
        try:
            raw = args.machine.read_bytes()
            if len(raw) > 65536 or sha256(raw).hexdigest() != args.expect_machine_sha256:
                raise ValueError("Keep and enter the exact digest returned by the independent machine readback.")
            machine = json.loads(raw)
            pins = _runtime_pins(args)
            if pins is None:
                if not args.appium_cli_sha256 or not all(getattr(args,key) for key in ("node","appium","uiautomator2")):
                    raise ValueError("Supply one retained reviewed runtime pin inventory.")
                files={key:dict(zip(("path","sha256"),getattr(args,key))) for key in ("node","appium","uiautomator2")}
                cli_sha=args.appium_cli_sha256
            else:
                files=pins["host_files"]
                cli_sha=pins["appium_cli"]["sha256"]
                if machine.get("adb_sha256")!=pins["adb"]["sha256"]:
                    raise ValueError("The machine readback used a different ADB executable from the retained inventory.")
            host = observe_existing_host(runtime_files=files,port=args.listener_port,pid=args.listener_pid,
                          system_port=args.driver_port,locator=_single_process,reviewed_cli_sha256=cli_sha)
            visual = {"scope_hardware_sha256":sha256(args.hardware.encode()).hexdigest(),
                      "source":"operator_visual_observation","reference":args.visual_observation_reference,
                      "signed_out":True,"clean":True,"offline":True,"no_prompts":True}
            before, observation = build_setup_records(machine=machine,host=host,visual=visual,hardware=args.hardware)
            args.output_folder.mkdir()
            records = {"before-state.json":before,"setup-observation.json":observation}
            for name,data in records.items():
                with (args.output_folder/name).open("xb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
            print(json.dumps({name:sha256(data).hexdigest() for name,data in records.items()}))
            return 0
        except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as exc:
            compose.error(str(exc))
    if args.cmd == "compare-normal-readbacks":
        from hashlib import sha256
        from puma_canvas.normal_observation import compare_cleanup_machine
        try:
            readings=[]
            for path, expected in ((args.before,args.expect_before_sha256),(args.after,args.expect_after_sha256)):
                with path.open("rb") as stream:
                    raw = stream.read(65537)
                if len(raw) > 65536 or sha256(raw).hexdigest() != expected:
                    raise ValueError("The retained SHA-256 or observation length does not match.")
                readings.append(json.loads(raw))
            report=compare_cleanup_machine(*readings)
            print(json.dumps(report,indent=2))
            return 0 if report["machine_readback_matches"] else 1
        except (OSError,ValueError,KeyError,TypeError) as exc:
            cleanup.error(str(exc))
    if args.cmd == "inspect-cleanup-trust":
        from puma_canvas.normal_trust import load_trust_config
        try:
            with args.config.open("rb") as stream:
                approved = load_trust_config(stream.read(32769), args.expect_sha256)
            print(json.dumps({"lab_scope":approved["lab_scope"],"signers":approved["signers"],
                              "runtime_enrolled":False,"reuse_authorized":False},indent=2))
            return 0
        except (OSError,ValueError,TypeError) as exc:
            trust.error(str(exc))
    if args.cmd=="doctor":
        sys.path.insert(0, str(_source()))
        from puma_canvas.doctor import diagnose, run_full_doctor
        from puma_canvas.doctor_remediation import apply_remediation, export_sanitised_bundle
        root = args.research_root or Path(os.environ.get("PUMA_RESEARCH_ROOT") or _source().parent)
        if args.remediate:
            try:
                rem = apply_remediation(
                    args.remediate,
                    authorize=args.authorize,
                    dry_run=args.dry_run,
                    context={"data_dir": str(args.data_dir) if args.data_dir else "", "research_root": str(root)},
                )
            except PermissionError as exc:
                print(json.dumps({"error": str(exc), "status": "refused"}, indent=2))
                return 4
            print(json.dumps(rem, indent=2))
            return 0 if rem.get("status") in {"applied", "dry_run", "guidance", "noop", "passed"} else 2
        if args.full or args.export:
            report = run_full_doctor(
                research_root=root,
                recorded_locale=args.recorded_locale,
                data_dir=args.data_dir,
                platform_filter=args.platform,
            )
            if args.export:
                export_sanitised_bundle(report, output_path=args.export)
            print(json.dumps(report, indent=2))
            summary = report.get("summary") or {}
            if summary.get("blocking_failed_count", 0) > 0:
                return 2
            if summary.get("blocking_unknown_count", 0) > 0:
                return 3
            return 0
        print(json.dumps(diagnose(research_root=root, recorded_locale=args.recorded_locale),indent=2))
        return 0
    if args.cmd == "runtime":
        sys.path.insert(0, str(_source()))
        from puma_canvas import runtime_manager
        if args.action == "probe":
            print(json.dumps(runtime_manager.probe_python_platform_metadata(), indent=2))
            return 0
        if args.action == "status":
            res = runtime_manager.diagnose_runtime(project_root=_source(), lock_file=args.lock_file)
            print(json.dumps(res, indent=2))
            return 0 if res.get("status") in {"ok", "ready", "passed"} else 2
        if args.action == "verify-bundle":
            if not args.bundle:
                parser.error("--bundle is required for runtime verify-bundle")
            res = runtime_manager.verify_offline_bundle(args.bundle)
            print(json.dumps(res, indent=2))
            return 0 if res.get("valid") else 2
        if args.action == "sbom":
            sbom = runtime_manager.generate_sbom(_source(), lock_file=args.lock_file)
            raw = json.dumps(sbom, indent=2)
            if args.output:
                args.output.write_text(raw + "\n", encoding="utf-8")
            print(raw)
            return 0
    if args.cmd == "ios-smoke":
        sys.path.insert(0, str(_source()))
        from puma_canvas import ios_smoke
        argv = ["--udid", args.udid, "--url", args.url, "--output", str(args.output), "--appium-url", args.appium_url]
        if args.xcode_org_id:
            argv.extend(["--xcode-org-id", args.xcode_org_id])
        if args.xcode_signing_id:
            argv.extend(["--xcode-signing-id", args.xcode_signing_id])
        if args.updated_wda_bundle_id:
            argv.extend(["--updated-wda-bundle-id", args.updated_wda_bundle_id])
        if args.simulator:
            argv.append("--simulator")
        if args.compare_canvas:
            argv.append("--compare-canvas")
        if args.dry_run:
            argv.append("--dry-run")
        return ios_smoke.main(argv)
    if args.run_dir.suffix.lower() == ".pumax":
        from puma_canvas.pumax import verify_package
        result = verify_package(args.run_dir, expect_hash=args.expect_hash,
                                expect_manifest=args.expect_manifest)
        print(json.dumps(result, indent=2))
        return 0 if result["valid"] else 2
    if args.expect_manifest is not None:
        parser.error("--expect-manifest applies only to .pumax packages")
    sys.path.insert(0,str(_source()))
    from execution_ledger import verify_ledger
    result=verify_ledger(args.run_dir)
    if args.expect_hash:
        result["matches_expected_head"]=result.get("head_sha256")==args.expect_hash.lower()
    print(json.dumps(result,indent=2))
    return 0 if result.get("valid") and result.get("matches_expected_head",True) else 2


if __name__=="__main__":
    raise SystemExit(main())
