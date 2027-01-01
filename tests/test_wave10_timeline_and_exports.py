"""Wave 10 regression tests: DaVinci-style Phone Timeline, shared stage sequence, and beautified Excel/CSV exports."""

from __future__ import annotations

import csv
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from openpyxl import load_workbook

REPO_ROOT = Path(__file__).resolve().parent.parent

import export  # noqa: E402
import journal_store  # noqa: E402
from puma_canvas.engine import intervention  # noqa: E402
import session_recorder  # noqa: E402
import workbench as wb  # noqa: E402
from tests.test_wave1_exports_markers_ux22 import _build_physical_run_fixture  # noqa: E402


class TestWave10PlanSequenceAndTimeline(unittest.TestCase):
    def test_plan_sequence_cross_phone_chain_parallel_and_cycles(self) -> None:
        node = shutil.which("node")
        self.assertIsNotNone(node)
        ui_root = (REPO_ROOT / "ui").resolve().as_uri()
        js = f"""
import assert from "node:assert/strict";
import {{ registerHooks }} from "node:module";
const uiRoot = {json.dumps(ui_root)};
registerHooks({{
  resolve(spec, ctx, next) {{
    if (spec.startsWith("/")) return next(uiRoot + spec, ctx);
    return next(spec, ctx);
  }},
}});
const {{ computePlanSequence }} = await import(uiRoot + "/modules/plan-sequence.js");
const nodes = [
  {{ id: "a1", label: "Send message", device_id: "pA", x: 100, y: 100 }},
  {{ id: "b1", label: "Reply from B", device_id: "pB", x: 350, y: 260 }},
  {{ id: "a2", label: "Reply from A", device_id: "pA", x: 600, y: 100 }},
  {{ id: "b0", label: "Open Chrome", device_id: "pB", x: 100, y: 260 }},
];
// Intentionally reversed array order to verify topological stage ordering beats insertion order.
const reversed = [nodes[2], nodes[1], nodes[0], nodes[3]];
const edges = [
  {{ id: "e1", from: "a1", to: "b1", condition: "always" }},
  {{ id: "e2", from: "b1", to: "a2", condition: "on_success" }},
];
const seq = computePlanSequence(reversed, edges, {{ nodes: {{ b1: {{ state: "running" }} }} }});
assert.equal(seq.hasCycle, false);
assert.equal(seq.stages.length, 3);
assert.equal(seq.stages[0].isParallel, true);
assert.deepEqual(seq.stages[0].nodeIds, ["a1", "b0"]);
assert.deepEqual(seq.stages[1].nodeIds, ["b1"]);
assert.deepEqual(seq.stages[2].nodeIds, ["a2"]);
assert.equal(seq.activeStageIndex, 1);
assert.equal(seq.byNode.a1.stageNumber, 1);
assert.equal(seq.byNode.a1.perPhoneStep.pA, 1);
assert.equal(seq.byNode.b0.perPhoneStep.pB, 1);
assert.equal(seq.byNode.b1.stageNumber, 2);
assert.equal(seq.byNode.b1.perPhoneStep.pB, 2);
assert.equal(seq.byNode.b1.predecessors[0].fromId, "a1");
assert.equal(seq.byNode.a2.stageNumber, 3);
assert.equal(seq.byNode.a2.perPhoneStep.pA, 2);
assert.equal(seq.byNode.a2.predecessors[0].condition, "on_success");

// Cycle safety: never drops nodes or hangs.
const cyc = computePlanSequence(
  [{{ id: "x", label: "X", device_id: "pA" }}, {{ id: "y", label: "Y", device_id: "pA" }}],
  [{{ from: "x", to: "y" }}, {{ from: "y", to: "x" }}],
);
assert.equal(cyc.hasCycle, true);
assert.equal(cyc.orderedNodes.length, 2);
assert.equal(cyc.stages[0].inCycle, true);
console.log("WAVE10_SEQ_OK");
"""
        proc = subprocess.run([node, "--input-type=module", "-e", js], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}")
        self.assertIn("WAVE10_SEQ_OK", proc.stdout)

    def test_renderer_canvas_stack_and_phone_timeline_share_sequence(self) -> None:
        node = shutil.which("node")
        self.assertIsNotNone(node)
        ui_root = (REPO_ROOT / "ui").resolve().as_uri()
        js = f"""
import assert from "node:assert/strict";
import {{ registerHooks }} from "node:module";
const uiRoot = {json.dumps(ui_root)};
registerHooks({{
  resolve(spec, ctx, next) {{
    if (spec.startsWith("/")) return next(uiRoot + spec, ctx);
    return next(spec, ctx);
  }},
}});
globalThis.document = {{ activeElement: null }};
globalThis.CSS = {{ escape: (s) => String(s) }};
function makeEl(id = "") {{
  const classes = new Set();
  const attrs = new Map();
  return {{
    id, hidden: false, disabled: false, inert: false, value: "", textContent: "", innerHTML: "",
    outerHTML: "<defs></defs>", dataset: {{}}, style: {{}}, title: "",
    classList: {{
      toggle(k, on) {{ if (on === undefined) {{ if (classes.has(k)) classes.delete(k); else classes.add(k); }} else if (on) classes.add(k); else classes.delete(k); }},
      add(k) {{ classes.add(k); }},
      remove(k) {{ classes.delete(k); }},
      contains(k) {{ return classes.has(k); }},
    }},
    setAttribute(k, v) {{ attrs.set(k, String(v)); }},
    removeAttribute(k) {{ attrs.delete(k); }},
    getAttribute(k) {{ return attrs.get(k); }},
    querySelector(sel) {{ if (sel === "defs") return {{ outerHTML: "<defs></defs>" }}; return null; }},
    closest() {{ return null; }},
    matches() {{ return false; }},
    focus() {{}},
  }};
}}
const els = new Map();
const $ = (sel) => {{
  if (!els.has(sel)) els.set(sel, makeEl(sel));
  return els.get(sel);
}};
const $$ = () => [];
const state = {{
  config: {{}},
  apps: {{
    whatsapp: {{ id: "whatsapp", name: "WhatsApp", actions: [{{ id: "send_message", label: "Send message", fields: [] }}] }},
  }},
  devices: [
    {{ id: "pA", name: "Phone A", model: "moto g32", color: "#db2777", state: "device", platform: "android" }},
    {{ id: "pB", name: "Phone B", model: "moto g32", color: "#b45309", state: "device", platform: "android" }},
  ],
  nodeDensity: "detailed", zoom: 1, panX: 0, panY: 0,
  selectedNodes: new Set(), selectedEdgeId: "", editingGroupId: "",
  activeRun: null, activeRunId: "", lastRunId: "", activeTest: null, lastValidation: null,
  nodeIssues: {{}}, nodeFixes: {{}}, bpActiveRep: {{}}, phoneLanePlacement: "", phoneLaneChainFrom: "",
  scenario: {{
    id: "scn-seq", name: "Chat", phone_roles: [], groups: [],
    edges: [{{ id: "e1", from: "n1", to: "n2", condition: "always" }}],
    nodes: [
      {{ id: "n2", kind: "action", app_id: "whatsapp", action_id: "send_message", label: "Reply from B", device_id: "pB", x: 380, y: 120, inputs: {{ message: "Got it" }}, timing: {{ delay_before_ms: 5000 }}, repeat: {{ count: 1, delay_ms: 0 }} }},
      {{ id: "n1", kind: "action", app_id: "whatsapp", action_id: "send_message", label: "Send from A", device_id: "pA", x: 100, y: 120, inputs: {{ message: "Hello" }}, repeat: {{ count: 1, delay_ms: 0 }} }},
    ],
  }},
}};
const {{ createGraphRenderer }} = await import(uiRoot + "/modules/graph-renderer.js");
const renderer = createGraphRenderer({{
  $, $$, state,
  bpEntryRepIndex: () => 1,
  deriveExecNodeBadge: () => ({{ key: "pending", pillCls: "", accentCls: "", label: "Pending", tooltip: "" }}),
  deviceById: (id) => state.devices.find((d) => d.id === id) || null,
  execBadgeIconSvg: () => "",
  formatExecDuration: (ms) => `${{Math.round(ms / 1000)}}s`,
  formatMagicVarInfo: () => "",
  inventoryAppName: (a) => a?.name || "",
  isRunHistoricalAgainstCanvas: () => false,
  isScenarioDirty: () => false,
  parseActionRepetition: () => ({{ current: 1, total: 1 }}),
  positionExecNodePopover: () => {{}},
  renderRunOverlayPill: () => {{}},
  renderStatusIndicators: () => {{}},
  readSnapTarget: () => null,
  readWire: () => null,
  syncDirtyIndicator: () => {{}},
}});

// 1. Canvas gets inherited S1 / S2 stage pills.
renderer.setPlanProjection("");
renderer.renderCanvas();
const canvasHtml = $("#node-layer").innerHTML;
assert.match(canvasHtml, /class="ic-node-stage-pill"[^>]*>S1</);
assert.match(canvasHtml, /class="ic-node-stage-pill"[^>]*>S2</);

// 2. Phone Lanes renders DaVinci timeline grid with Stage 1 before Stage 2, SVG links, +5s wait, and + Next buttons.
renderer.setPlanProjection("lanes");
renderer.renderPlanProjection();
const laneHtml = $("#plan-projection-content").innerHTML;
assert.match(laneHtml, /ic-timeline-board/);
assert.match(laneHtml, /ic-timeline-links/);
assert.match(laneHtml, /data-stage-head="0"/);
assert.match(laneHtml, /data-stage-head="1"/);
assert.match(laneHtml, /\\+5s wait/);
assert.match(laneHtml, /data-chain-next-from="n1" data-chain-next-phone="pB"/);
assert.ok(laneHtml.indexOf("Send from A") < laneHtml.indexOf("Reply from B"), "Stage 1 must appear before Stage 2 in Phone Lanes");

// 3. Step Stack groups by Stage 1 then Stage 2 with explicit predecessor badge.
renderer.setPlanProjection("stack");
renderer.renderPlanProjection();
const stackHtml = $("#plan-projection-content").innerHTML;
assert.match(stackHtml, /ic-stage-group/);
assert.match(stackHtml, /Stage 1/);
assert.match(stackHtml, /Stage 2/);
assert.match(stackHtml, /↳ After S1/);
assert.ok(stackHtml.indexOf("Send from A") < stackHtml.indexOf("Reply from B"), "Stage 1 must precede Stage 2 in Step Stack");
console.log("WAVE10_RENDER_OK");
"""
        proc = subprocess.run([node, "--input-type=module", "-e", js], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}")
        self.assertIn("WAVE10_RENDER_OK", proc.stdout)


class TestWave10BeautifiedAllExports(unittest.TestCase):
    @classmethod
    def _restore_and_cleanup(cls) -> None:
        journal_store._reset_schema_cache()
        journal_store.clear_dataset_meta_cache()
        intervention.reset_schema_cache()
        wb.DATA = cls._orig_data
        if cls._orig_env_data is None:
            os.environ.pop("PUMA_WORKBENCH_DATA", None)
        else:
            os.environ["PUMA_WORKBENCH_DATA"] = cls._orig_env_data
        cls._tmp.cleanup()

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="puma-wave10-exp-")
        cls._orig_data = wb.DATA
        cls._orig_env_data = os.environ.get("PUMA_WORKBENCH_DATA")
        data_dir = Path(cls._tmp.name).resolve() / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        os.environ["PUMA_WORKBENCH_DATA"] = str(data_dir)
        wb.DATA = data_dir
        journal_store._reset_schema_cache()
        journal_store.clear_dataset_meta_cache()
        intervention.reset_schema_cache()
        cls.fixture_dir = Path(cls._tmp.name).resolve() / "fixtures"
        cls.fixture_dir.mkdir(parents=True, exist_ok=True)
        try:
            wb.setup()
            cls.fixture = _build_physical_run_fixture(
                cls.fixture_dir,
                srun_id="srun-wave10-001",
                add_observation=True,
            )
        except Exception:
            cls._restore_and_cleanup()
            raise

    @classmethod
    def tearDownClass(cls) -> None:
        cls._restore_and_cleanup()

    def test_scenario_xlsx_autofilter_banners_widths_and_headers(self) -> None:
        _, xlsx_bytes = export.make_scenario_run_workbook(self.fixture["srun_id"], tz_name="Europe/London")
        book = load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
        act_ws = book["Activities & attempts"]
        self.assertEqual(len(act_ws.tables), 0, "TableStyleLight9 must not override custom fills/borders")
        self.assertTrue(act_ws.auto_filter.ref.startswith("A4:"))
        self.assertEqual(act_ws.cell(1, 1).fill.fgColor.rgb[-6:], "0F172A")
        self.assertEqual(act_ws.cell(2, 1).fill.fgColor.rgb[-6:], "EFF6FF")
        self.assertEqual(act_ws.cell(2, 2).border.bottom.color.rgb[-6:], "2563EB")
        self.assertEqual(act_ws.cell(2, 5).border.bottom.color.rgb[-6:], "2563EB")
        # Primary operational columns A–K use deep navy; secondary audit columns L+ use slate navy.
        self.assertEqual(act_ws.cell(4, 11).fill.fgColor.rgb[-6:], "1E3A5F")
        self.assertEqual(act_ws.cell(4, 12).fill.fgColor.rgb[-6:], "334155")
        headers = [act_ws.cell(4, c).value for c in range(1, act_ws.max_column + 1)]
        started_col_letter = act_ws.cell(4, headers.index("Started (Europe/London)") + 1).column_letter
        self.assertGreaterEqual(act_ws.column_dimensions[started_col_letter].width, 27)
        self.assertEqual(act_ws.cell(5, headers.index("Started (Europe/London)") + 1).number_format, "dd/mm/yyyy hh:mm:ss.000")

        # Run summary / Step review also receive traffic-light Execution badges.
        run_ws = book["Run summary"]
        run_headers = [run_ws.cell(4, c).value for c in range(1, run_ws.max_column + 1)]
        exec_col = run_headers.index("Execution") + 1
        self.assertIn(run_ws.cell(5, exec_col).fill.fgColor.rgb[-6:], {"DCFCE7", "FFEDD5", "FEE2E2", "DBEAFE", "F1F5F9"})

    def test_scenario_csv_utc_is_cleanly_formatted(self) -> None:
        _, csv_bytes = export.make_scenario_run_csv(self.fixture["srun_id"], tz_name="UTC")
        self.assertTrue(csv_bytes.startswith(b"\xef\xbb\xbf"))
        self.assertIn(b"\r\n", csv_bytes)
        rows = list(csv.reader(io.StringIO(csv_bytes.decode("utf-8-sig"))))
        headers = rows[0]
        self.assertEqual(headers[0], "Execution ID")
        self.assertEqual(headers[-2], "Observation / error")
        self.assertEqual(headers[-1], "Planned test markers")
        started_idx = headers.index("Started UTC")
        self.assertEqual(rows[1][started_idx], "19/12/2026 01:00:00.000 UTC")

    def test_session_recorder_xlsx_and_csv_beautified_and_tz_aware(self) -> None:
        sess = session_recorder.start_session("Wave 10 Session")
        session_recorder.add_manual_activity(
            sess["id"],
            {
                "device": "moto g32",
                "application": "WhatsApp",
                "activity": "Send message",
                "details": "Line 1\nLine 2",
                "occurred_at": "2026-12-19T06:00:00.000Z",
            },
        )
        _, csv_bytes = session_recorder.session_csv(sess["id"], tz_name="Europe/London")
        self.assertTrue(csv_bytes.startswith(b"\xef\xbb\xbf"))
        csv_rows = list(csv.reader(io.StringIO(csv_bytes.decode("utf-8-sig"))))
        self.assertEqual(csv_rows[0][0], "Time (Europe/London)")
        self.assertIn("19/12/2026 06:00:00.000 GMT (+00:00)", csv_rows[1][0])
        self.assertIn("Line 1 | Line 2", csv_rows[1][4])

        _, xlsx_bytes = session_recorder.session_xlsx(sess["id"], tz_name="Europe/London")
        book = load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
        ws = book["Activity Record"]
        self.assertEqual(ws.sheet_properties.tabColor.rgb[-6:], "2563EB")
        self.assertEqual(ws.cell(1, 1).fill.fgColor.rgb[-6:], "0F172A")
        self.assertEqual(ws.cell(2, 1).fill.fgColor.rgb[-6:], "EFF6FF")
        self.assertEqual(ws.cell(4, 1).value, "Time (Europe/London)")
        self.assertIn("19/12/2026 06:00:00.000 GMT (+00:00)", str(ws.cell(5, 1).value))
        self.assertEqual(ws.cell(5, 7).value, "Operator reported")
        self.assertTrue(ws.auto_filter.ref.startswith("A4:"))


if __name__ == "__main__":
    unittest.main()
