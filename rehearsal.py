"""Small, explicit Native demo fixture. Never opens a device, a URL or an app.

The Canvas scheduler compiles and persists a real run. Only its last adapter is
substituted, and only in the separately marked demonstration profile. The two
fixtures test reporting and failure handling, NOT NFI PUMA or the Android apps.
"""
from __future__ import annotations

import re
import uuid

import action_catalog
import action_runner
from execution_ledger import AppendOnlyLedger
import workbench as wb

HANDSETS = {"pf-demo-001": "SYNTH-DEMO-001", "pf-demo-002": "SYNTH-DEMO-002"}
BRIGHTNESS = ("settings", "get_brightness")
CHROME = ("google_chrome", "visit_url_new_tab")
FIXTURE = "native-demo-1"
EXAMPLE = "https://example.test/synthetic-specimen"
MISSING = "https://example.test/missing"


def _check_action(key, inputs):
    if key == BRIGHTNESS and not inputs:
        return
    if key == CHROME:
        url = inputs.get("url_string")
        if (set(inputs) == {"url_string"} and isinstance(url, str)
                and re.fullmatch(r"https://example\.test(?:/[a-zA-Z0-9_./-]{0,150})?", url)):
            return
        raise ValueError(f"Use a reserved test address such as {EXAMPLE}. "
                         f"Try {MISSING} for a simulated failure. No website is contacted.")
    raise ValueError("Rehearsal supports Get brightness and Chrome: Visit URL new tab only. "
                     "Other actions can be saved and checked, but not rehearsed.")


def check_plan(nodes, devices):
    if not wb.PREVIEW_ONLY or not action_catalog.native_distribution(wb.RESEARCH):
        raise PermissionError("Rehearsal is available only in the isolated Native demonstration.")
    if not 1 <= len(nodes) <= 12:
        raise ValueError("Choose one to twelve actions for an offline rehearsal.")
    for n in nodes:
        dev_id = n.get("device_id")
        if (dev_id not in HANDSETS or devices.get(dev_id, {}).get("serial") != HANDSETS[dev_id]
                or n.get("target_device_id")):
            raise PermissionError("Assign only the supplied synthetic handsets for a rehearsal.")
        if (n.get("kind") != "action" or n["repeat"]["count"] != 1
                or n["retry"]["max_attempts"] != 1 or n["timing"]["delay_before_ms"]
                or n["assertions"]["check"] != "manual" or n.get("session_inputs")
                or n.get("overrides") or n.get("advanced")):
            raise ValueError("Use single actions with manual review, no overrides, waits or retries in rehearsal.")
        _check_action((n["app_id"], n["action_id"]), n["inputs"])


def execute(cfg, serial, output, timeout, cancel):
    """Dispatch *only* to local static values; no shell, socket or physical fallback."""
    prov = cfg["provenance"]
    dev_id = prov["configuration_snapshot"]["device_id"]
    if (not wb.PREVIEW_ONLY or dev_id not in HANDSETS or serial != HANDSETS[dev_id]
            or cfg.get("execution_channel") != "synthetic" or prov.get("device_origin") != "synthetic"
            or len(cfg["steps"]) != 1):
        raise PermissionError("This action is not an isolated rehearsal.")
    step = cfg["steps"][0]
    key = (cfg["id"], step["action"])
    arguments = step["arguments"]
    _check_action(key, arguments)
    if cancel.is_set():
        return 1, "Stopped before running the fixture."
    output.mkdir(parents=True, exist_ok=False)
    metadata = {
        "run_id": "rehearsal-" + uuid.uuid4().hex,
        "app_id": cfg["id"], "app_package": cfg["package"],
        "catalogue_commit": cfg["commit"], "supported_version": cfg["version"],
        "execution_channel": "synthetic", "is_synthetic_simulation": True,
        "fixture": FIXTURE, "started_utc": wb.now(), "model": "Synthetic fixture",
    }
    ledger = AppendOnlyLedger(output, metadata, durable=True)
    ledger.append("fixture_started", {"node_id": prov["node_id"], "action": step["action"],
                                      "arguments": arguments})
    absent = key == CHROME and arguments["url_string"] == MISSING
    if key == BRIGHTNESS:
        returned, description = 45, "Fixture brightness: 45. No device was read."
    elif absent:
        returned, description = None, "Fixture page not found. No network request was made."
    else:
        returned, description = arguments["url_string"], "Fixture accepted the address. No website was opened."
    entry = {
        "action": step["label"], "parameters": arguments, "expected": step["expected"],
        "status": "FAIL" if absent else "INCONCLUSIVE", "observation_code": "[SIMULATION] " + description,
        "execution_stage": "activity_returned", "retry_eligible": False,
        "outcome_status": "reported_result" if absent else "activity_returned",
        "observed": {"returned": returned, "fixture": FIXTURE, "device_observed": False},
    }
    # One event, one clock read. The journal owns its timestamp; a separate
    # wb.now() can tick into another millisecond and contradict the result.
    entry["utc"] = ledger.append("fixture_returned", entry)["utc"]
    metadata["finished_utc"] = wb.now()
    action_runner._write_report(output, metadata, {"step-01-" + step["action"]: entry})
    ledger.write_manifest()
    return (1 if absent else 0), entry["observation_code"]
