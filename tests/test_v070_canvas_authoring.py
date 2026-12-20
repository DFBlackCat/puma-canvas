"""Tests for PUMA Canvas 0.7.0-beta.1 Workstream C: authoring, roles, manual steps, and flagship demo blueprint."""

from __future__ import annotations

import json
import re
import subprocess
import unittest
from pathlib import Path

import blueprints
import farm_domain
import workbench as wb
from puma_canvas.engine import manual_checkpoint

REPO_ROOT = Path(__file__).resolve().parents[1]
BLUEPRINT_PATH = REPO_ROOT / "blueprints" / "operation_wear_demo.yaml"
PUMA_RESEARCH_DIR = Path(r"C:\Dev\puma-research")


def _load_json_subset_yaml(path: Path) -> dict:
    def unique_fields(pairs: list[tuple[str, object]]) -> dict:
        out: dict = {}
        for k, v in pairs:
            if k in out:
                raise ValueError(f"Duplicate key in {path.name}: {k}")
            out[k] = v
        return out

    def invalid_constant(value: str) -> object:
        raise ValueError(f"Non-JSON constant in {path.name}: {value}")

    return json.loads(
        path.read_text(encoding="utf-8"),
        object_pairs_hook=unique_fields,
        parse_constant=invalid_constant,
    )


def _run_node_module(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )


class TestOperationWearDemoBlueprint(unittest.TestCase):
    def setUp(self) -> None:
        self.raw_text = BLUEPRINT_PATH.read_text(encoding="utf-8")
        self.raw = _load_json_subset_yaml(BLUEPRINT_PATH)
        self.normalised = blueprints.normalize_blueprint(self.raw, strip_authorisations=False)

    def test_schema_roles_and_required_steps(self) -> None:
        self.assertEqual(self.raw.get("schema_version"), "puma-blueprint-v1")
        self.assertEqual(self.normalised["schema_version"], "puma-blueprint-v1")
        self.assertEqual(self.normalised["id"], "bp-demo-operation-wear")
        self.assertTrue(re.fullmatch(r"[0-9a-f]{64}", self.normalised["content_hash"]))

        roles = {r["id"]: r["label"] for r in self.normalised["roles"]}
        self.assertEqual(roles, {"alice": "Alice", "bob": "Bob"})

        steps = self.normalised["steps"]
        by_action = {(s["app_id"], s["action_id"]) for s in steps}
        self.assertIn(("discord", "send_message"), by_action)
        self.assertIn(("discord", "reply_to_message"), by_action)
        self.assertIn(("open_camera", "take_picture"), by_action)
        self.assertIn(("files_by_google", "rename_file"), by_action)
        self.assertIn(("discord", "attach_file"), by_action)
        self.assertIn(("google_chrome", "visit_url_new_tab"), by_action)
        self.assertIn(("discord", "delete_message"), by_action)

        manual_steps = [s for s in steps if manual_checkpoint.is_manual(s)]
        self.assertEqual(len(manual_steps), 1)
        self.assertEqual(manual_steps[0]["role_id"], "bob")

        # Verify dynamic file-chained media send points strictly to an earlier step on the same role.
        media_step = next(s for s in steps if s["app_id"] == "discord" and s["action_id"] == "attach_file")
        stage_step = next(s for s in steps if s["app_id"] == "files_by_google" and s["action_id"] == "rename_file")
        self.assertEqual(media_step["inputs"]["filename"], f"{{{{step.{stage_step['id']}.output}}}}")
        self.assertEqual(media_step["role_id"], stage_step["role_id"])

        # Exposed params cover all {{bp_in.*}} placeholders.
        param_names = {p["name"] for p in self.normalised["exposed_params"]}
        self.assertGreaterEqual(len(param_names), 8)
        for p in self.normalised["exposed_params"]:
            self.assertTrue(p["bindings"], msg=f"Exposed param {p['name']} has no bindings")
        for s in steps:
            for val in s["inputs"].values():
                if isinstance(val, str):
                    for match in re.findall(r"\{\{bp_in\.([a-zA-Z0-9_.-]+)\}\}", val):
                        self.assertIn(match, param_names)

        # Exposed output points to the file-producing staging step.
        self.assertEqual(len(self.normalised["exposed_outputs"]), 1)
        eo = self.normalised["exposed_outputs"][0]
        self.assertEqual(eo["step_id"], stage_step["id"])
        self.assertTrue(eo["device_local_file"])

    def test_validates_against_catalog_when_present(self) -> None:
        if not PUMA_RESEARCH_DIR.is_dir():
            self.skipTest("Local PUMA catalogue checkout not present.")
        orig_research = wb.RESEARCH
        try:
            wb.RESEARCH = PUMA_RESEARCH_DIR
            result = blueprints.validate_blueprint(self.raw)
        finally:
            wb.RESEARCH = orig_research
        self.assertTrue(result["valid"], msg=f"Blueprint validation failed: {result['errors']}")
        self.assertEqual(result["errors"], [])

    def test_hygiene_no_secrets_pii_paths_or_embedded_write_auth(self) -> None:
        farm_domain.reject_secrets(self.raw)
        # No email addresses, phone numbers, local host paths, or forbidden terms.
        self.assertIsNone(re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", self.raw_text))
        self.assertIsNone(re.search(r"(?:\+\d{1,3}[\s-]?)?(?:\(\d{2,4}\)|\d{3})[\s.-]\d{3}[\s.-]\d{4}", self.raw_text))
        self.assertIsNone(re.search(r"[A-Za-z]:\\\\|file://|/Users/|/home/", self.raw_text))
        self.assertIsNone(re.search(r"\b(?:FSR|ISO|accreditation|accredited)\b", self.raw_text, re.IGNORECASE))
        self.assertNotIn("writes_authorized", self.raw_text)
        # RFC 2606 fictional URL domain only.
        url_param = next(p for p in self.normalised["exposed_params"] if p["name"] == "reference_url")
        self.assertTrue(url_param["default"].startswith("https://example.org/"))


class TestCanvasAuthoringControls(unittest.TestCase):
    def test_evolution_modal_removes_disabled_control_chips(self) -> None:
        canvas_js = (REPO_ROOT / "ui" / "canvas.js").read_text(encoding="utf-8")
        match = re.search(r"function openEvolutionModal\(\)\s*\{(.*?)\n\}", canvas_js, re.DOTALL)
        self.assertIsNotNone(match)
        body = match.group(1)
        self.assertNotIn('data-ctrl="loop"', body)
        self.assertNotIn('data-ctrl="condition"', body)
        self.assertNotIn('data-ctrl="parallel"', body)
        self.assertNotIn("is-unsupported", body)
        self.assertIn("Repeat", body)
        self.assertIn("Phone Lanes", body)
        self.assertIn("Edge Conditions", body)
        self.assertIn("on_success", body)
        self.assertIn("on_failure", body)
        self.assertIn("if_contains:", body)

    def test_spawn_control_node_has_no_dead_toast(self) -> None:
        pa_path = (REPO_ROOT / "ui" / "modules" / "plan-authoring.js").resolve()
        script = f"""
import fs from "node:fs";
const src = fs.readFileSync({json.dumps(str(pa_path))}, "utf8")
  .replace('from "/modules/manual-activity.js"', 'from "data:text/javascript,export const MANUAL_ACTIVITY=\\x27manual_checkpoint\\x27;export const manualActivity=()=>false;"')
  .replace('from "/modules/phone-roles.js"', 'from "data:text/javascript,export const assignedLaneRole=()=>null;"');
const mod = await import("data:text/javascript;base64," + Buffer.from(src).toString("base64"));
let toasted = 0;
const api = mod.createPlanAuthoring({{
  state: {{}}, api: async () => ({{}}), guardMatchingRunOverlayEdit: () => false,
  playSound: () => {{}}, renderCanvas: () => {{}}, renderInventory: () => {{}},
  renderSuggestionBar: () => {{}}, scenarioDirtyFingerprint: () => "",
  scheduleValidation: () => {{}}, snapshotHistory: () => {{}},
  toast: () => {{ toasted += 1; }}, validateCurrentScenario: async () => null,
}});
const ret = api.spawnControlNode("loop", "Loop");
if (ret !== null || toasted !== 0) {{
  console.error("UNEXPECTED:" + JSON.stringify({{ ret, toasted }}));
  process.exit(1);
}}
console.log("NO_STUB_TOAST");
"""
        proc = _run_node_module(script)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
        self.assertEqual(proc.stdout.strip(), "NO_STUB_TOAST")

    def test_copy_paste_handlers_and_draft_autosave_present(self) -> None:
        canvas_js = (REPO_ROOT / "ui" / "canvas.js").read_text(encoding="utf-8")
        self.assertIn("function copySelected()", canvas_js)
        self.assertIn("function pasteClipboard()", canvas_js)
        self.assertIn('e.key.toLowerCase() === "c"', canvas_js)
        self.assertIn('e.key.toLowerCase() === "v"', canvas_js)
        self.assertIn("isContentEditable", canvas_js)
        self.assertIn("[contenteditable='true']", canvas_js)
        self.assertIn("const offset = 40 * clip.pasteCount;", canvas_js)
        self.assertIn("puma_canvas_unsaved_draft_v1", canvas_js)
        self.assertIn("const DRAFT_AUTOSAVE_DELAY_MS = 1200;", canvas_js)
        self.assertIn("Recover unsaved draft", canvas_js)
        self.assertIn("Discard", canvas_js)
        self.assertIn("localStorage.setItem(DRAFT_AUTOSAVE_KEY", canvas_js)
        self.assertIn("localStorage.removeItem(DRAFT_AUTOSAVE_KEY)", canvas_js)

    def test_role_colours_and_swap_phones(self) -> None:
        pr_path = (REPO_ROOT / "ui" / "modules" / "phone-roles.js").resolve()
        pr_text = pr_path.read_text(encoding="utf-8")
        self.assertIn("Swap phones", pr_text)
        self.assertIn("plan-role-swap", pr_text)
        self.assertIn("roles.length !== 2", pr_text)

        script = f"""
import fs from "node:fs";
const src = fs.readFileSync({json.dumps(str(pr_path))}, "utf8")
  .replace('from "/modules/text.js"', 'from "data:text/javascript,export const esc=s=>String(s??\\x27\\x27);export const phoneDisplayName=d=>d?.alias||d?.id||\\x27\\x27;"');
const mod = await import("data:text/javascript;base64," + Buffer.from(src).toString("base64"));
const roles = [{{ role_id: "r-alice", label: "Alice", device_id: "dev-1" }}, {{ role_id: "r-bob", label: "Bob", device_id: "dev-2" }}];
const c0 = mod.roleColorFor("r-alice", roles);
const c1 = mod.roleColorFor("r-bob", roles);
if (!c0 || !c1 || c0 === c1 || c0 !== mod.roleColorFor(0, roles) || c1 !== mod.roleColorFor(1, roles)) {{
  console.error("BAD_COLORS:" + JSON.stringify({{ c0, c1 }}));
  process.exit(1);
}}
console.log("ROLE_COLORS_OK");
"""
        proc = _run_node_module(script)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
        self.assertEqual(proc.stdout.strip(), "ROLE_COLORS_OK")

        gr_text = (REPO_ROOT / "ui" / "modules" / "graph-renderer.js").read_text(encoding="utf-8")
        self.assertIn("roleColorFor", gr_text)
        self.assertIn("ic-role-chip", gr_text)
        self.assertIn("data-role-color=", gr_text)

    def test_manual_boundary_panel_polish_and_honesty_note(self) -> None:
        ma_path = (REPO_ROOT / "ui" / "modules" / "manual-activity.js").resolve()
        script = f"""
import fs from "node:fs";
const src = fs.readFileSync({json.dumps(str(ma_path))}, "utf8")
  .replace('from "/modules/text.js"', 'from "data:text/javascript,export const phoneDisplayName=()=>\\x27\\x27;"');
const mod = await import("data:text/javascript;base64," + Buffer.from(src).toString("base64"));
const el = () => ({{ hidden: false, disabled: false, textContent: "", value: "", onsubmit: null, onclick: null, onchange: null }});
const container = {{ innerHTML: "", querySelector() {{ return el(); }} }};
mod.renderManualBoundaryPanel(container, {{
  scenarioRunId: "srun-demo123456",
  boundary: {{
    node_id: "m-check",
    state: "paused_at_manual_boundary",
    device_label: "Bob Test Phone",
    instruction: "Inspect the chat thread and note what appears.",
    started_at: new Date(Date.now() - 65000).toISOString(),
    epoch_id: "ep-demo-1",
  }},
  api: async () => ({{}}),
}});
const html = container.innerHTML;
for (const token of [
  "Bob Test Phone",
  "Inspect the chat thread and note what appears.",
  "data-bv-elapsed",
  "data-bv-note",
  "data-bv-evidence-file",
  "data-bv-evidence-path",
  "Confirm completed &amp; resume",
  "Skip step",
  "Stop scenario",
  "Showing this instruction does not prove the activity happened.",
]) {{
  if (!html.includes(token)) {{
    console.error("MISSING:" + token);
    process.exit(1);
  }}
}}
console.log("MANUAL_PANEL_OK");
"""
        proc = _run_node_module(script)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
        self.assertEqual(proc.stdout.strip(), "MANUAL_PANEL_OK")

    def test_js_syntax_checks(self) -> None:
        for rel in (
            "ui/canvas.js",
            "ui/modules/plan-authoring.js",
            "ui/modules/phone-roles.js",
            "ui/modules/manual-activity.js",
            "ui/modules/graph-renderer.js",
        ):
            proc = subprocess.run(
                ["node", "--check", str(REPO_ROOT / rel)],
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(proc.returncode, 0, msg=f"{rel}: {proc.stderr}{proc.stdout}")


if __name__ == "__main__":
    unittest.main()
