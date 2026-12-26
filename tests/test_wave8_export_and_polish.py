"""Wave 8 verification: traffic-light colours, offline IANA timezones, and beautified CSV/XLSX exports."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
import shutil
import os
import tempfile
import unittest
from unittest import mock
import zipfile

from openpyxl import load_workbook

_TMP_ROOT = tempfile.mkdtemp(prefix="puma_wave8_test_")
os.environ.setdefault("PUMA_WORKBENCH_DATA", _TMP_ROOT)

import check_package
import export
from puma_canvas import timezones as canvas_tz
import server
import workbench as wb
from tests.test_wave1_exports_markers_ux22 import _build_physical_run_fixture

REPO_ROOT = Path(__file__).resolve().parents[1]
CANVAS_CSS = REPO_ROOT / "ui" / "canvas.css"
CONCEPT_CSS = REPO_ROOT / "ui" / "concept-shell.css"
TOKENS_CSS = REPO_ROOT / "ui" / "design-tokens.css"
NOTICE_MD = REPO_ROOT / "ui" / "assets" / "sounds" / "NOTICE.md"


def _hex_contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    def _rel_lum(h: str) -> float:
        h = h.strip().lstrip("#")
        rgb = [int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
        lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    l1, l2 = _rel_lum(fg_hex), _rel_lum(bg_hex)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def _extract_css_vars(block: str) -> dict[str, str]:
    import re
    return {m.group(1): m.group(2).strip() for m in re.finditer(r"(--[a-z0-9-]+)\s*:\s*(#[0-9a-fA-F]{6})\s*;", block)}


class TestWave8TrafficLightAndSoundProvenance(unittest.TestCase):
    def test_traffic_light_execution_colours(self) -> None:
        import re
        css = CANVAS_CSS.read_text(encoding="utf-8")
        concept = CONCEPT_CSS.read_text(encoding="utf-8")
        tokens = TOKENS_CSS.read_text(encoding="utf-8")

        # Warning traffic-light token must bind through semantic --puma-warn in both light and dark themes.
        self.assertGreaterEqual(
            len(re.findall(r"--ic-warn:\s*var\(--puma-warn,\s*#[0-9a-fA-F]{6}\);", css)),
            2,
            "Expected --ic-warn to reference semantic --puma-warn in both light and dark theme blocks.",
        )

        # Verify light & dark semantic tokens exist, stay distinct across traffic lights, and meet WCAG AA >= 4.5:1.
        dark_split = tokens.split(':root:not([data-theme="light"])', 1)
        self.assertEqual(len(dark_split), 2, "Expected dark theme block in design-tokens.css.")
        light_vars = _extract_css_vars(dark_split[0])
        dark_vars = _extract_css_vars(dark_split[1])

        for theme_name, tvars in (("light", light_vars), ("dark", dark_vars)):
            for key in ("--puma-warn", "--puma-warn-pill-bg", "--puma-good", "--puma-bad", "--puma-bg-surface"):
                self.assertIn(key, tvars, f"Missing {key} in {theme_name} theme")
            self.assertNotEqual(tvars["--puma-warn"].lower(), tvars["--puma-good"].lower())
            self.assertNotEqual(tvars["--puma-warn"].lower(), tvars["--puma-bad"].lower())
            self.assertGreaterEqual(
                _hex_contrast_ratio(tvars["--puma-warn"], tvars["--puma-bg-surface"]),
                4.5,
                f"{theme_name} --puma-warn fails WCAG AA on surface",
            )
            self.assertGreaterEqual(
                _hex_contrast_ratio(tvars["--puma-warn"], tvars["--puma-warn-pill-bg"]),
                4.5,
                f"{theme_name} --puma-warn fails WCAG AA on pill background",
            )

        self.assertIn(".ic-node.ic-exec-review", css)
        self.assertIn(".ic-node.ic-exec-returned", css)
        self.assertRegex(
            css,
            r"\.ic-bp-prog-seg-verified,\s*\.ic-bp-prog-seg-confirmed,\s*\.ic-bp-prog-seg-returned,\s*\.ic-bp-prog-seg-passed\s*\{\s*background:\s*var\(--ic-good\);",
        )
        self.assertRegex(
            css,
            r"\.ic-st-returned\s*\{[^}]*var\(--ic-good-tint\)[^}]*var\(--ic-good-ink\)",
        )
        self.assertIn(".ic-exec-popover.tone-returned::before { background: var(--ic-good); }", css)
        self.assertIn("#plan-projection-content .ic-projection-card.ic-exec-returned", concept)
        self.assertIn("#plan-projection-content .ic-projection-card.ic-exec-review", concept)

    def test_notice_md_covers_all_24_soft_mp3s(self) -> None:
        notice = NOTICE_MD.read_text(encoding="utf-8")
        mp3_files = sorted(p.name for p in (REPO_ROOT / "ui" / "assets" / "sounds" / "soft").glob("*.mp3"))
        self.assertEqual(len(mp3_files), 24)
        for name in mp3_files:
            self.assertIn(f"soft/{name}", notice)


class TestWave8OfflineTimezones(unittest.TestCase):
    def test_full_listing_and_uk_default(self) -> None:
        self.assertEqual(canvas_tz.DEFAULT_TIMEZONE, "Europe/London")
        items = canvas_tz.list_timezones()
        self.assertGreaterEqual(len(items), 400)
        self.assertEqual(items[0]["id"], "Europe/London")
        self.assertEqual(items[1]["id"], "UTC")

    def test_uk_winter_gmt_and_summer_bst_and_ny_dst(self) -> None:
        winter = canvas_tz.format_timestamp("2026-12-19T06:34:31.123+00:00", "Europe/London")
        self.assertEqual(winter, "19/12/2026 06:34:31.123 GMT (+00:00)")
        summer = canvas_tz.format_timestamp("2026-07-19T06:34:31.456Z", "Europe/London")
        self.assertEqual(summer, "19/07/2026 07:34:31.456 BST (+01:00)")
        ny_summer = canvas_tz.format_timestamp("2026-07-19T12:00:00Z", "America/New_York")
        self.assertIn("08:00:00.000", ny_summer)
        self.assertIn("(-04:00)", ny_summer)
        ny_winter = canvas_tz.format_timestamp("2026-12-19T12:00:00Z", "America/New_York")
        self.assertIn("07:00:00.000", ny_winter)
        self.assertIn("(-05:00)", ny_winter)
        self.assertEqual(canvas_tz.excel_date_number_format("Europe/London"), "dd/mm/yyyy hh:mm:ss.000")
        self.assertEqual(canvas_tz.excel_date_number_format("UTC"), "yyyy-mm-dd hh:mm:ss.000")

    def test_invalid_timezone_rejected(self) -> None:
        with self.assertRaises(ValueError):
            canvas_tz.normalize_timezone("Mars/Olympus_Mons")

    def test_api_timezones_endpoint(self) -> None:
        from http.server import ThreadingHTTPServer
        import threading
        import urllib.request
        import urllib.error

        class _TestServer(ThreadingHTTPServer):
            preview = True

        httpd = _TestServer(("127.0.0.1", 0), server.Handler)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/timezones", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                payload = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(payload["default"], "Europe/London")
            self.assertGreaterEqual(len(payload["timezones"]), 400)
        finally:
            httpd.shutdown()
            httpd.server_close()


class TestWave8BeautifiedExports(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="puma-wave8-exp-")
        cls.fixture_dir = Path(cls._tmp.name) / "fixtures"
        cls.fixture_dir.mkdir(parents=True, exist_ok=True)
        wb.setup()
        cls.fixture = _build_physical_run_fixture(
            cls.fixture_dir,
            srun_id="srun-wave8-001",
            add_observation=True,
        )

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_beautified_xlsx_styles_tz_and_formula_safety(self) -> None:
        _, xlsx_bytes = export.make_scenario_run_workbook(self.fixture["srun_id"], tz_name="Europe/London")
        book = load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
        self.assertIn("Execution summary", book.sheetnames)
        self.assertIn("Activities & attempts", book.sheetnames)

        summary_ws = book["Execution summary"]
        self.assertEqual(summary_ws.sheet_properties.tabColor.rgb[-6:], "1E3A8A")
        self.assertEqual(summary_ws.page_setup.orientation, "landscape")
        self.assertEqual(summary_ws.page_setup.fitToWidth, 1)
        self.assertEqual(summary_ws.print_title_rows, "$1:$4")
        self.assertEqual(summary_ws.cell(1, 1).font.name, "Segoe UI")
        self.assertEqual(summary_ws.cell(5, 1).fill.fgColor.rgb[-6:], "F1F5F9")
        summary_map = {summary_ws.cell(r, 1).value: summary_ws.cell(r, 2).value for r in range(5, summary_ws.max_row + 1)}
        self.assertEqual(summary_map.get("Display timezone"), "Europe/London")
        self.assertIn("19/12/2026 01:00:00.000 GMT (+00:00)", str(summary_map.get("Started (Europe/London)")))
        # Execution summary puts Scenario & Execution state at the top.
        self.assertEqual(summary_ws.cell(5, 1).value, "Scenario")
        self.assertEqual(summary_ws.cell(6, 1).value, "Execution state")
        # Execution state "completed" gets green badge fill
        exec_state_row = [r for r in range(5, summary_ws.max_row + 1) if summary_ws.cell(r, 1).value == "Execution state"][0]
        self.assertEqual(summary_ws.cell(exec_state_row, 2).fill.fgColor.rgb[-6:], "DCFCE7")

        act_ws = book["Activities & attempts"]
        self.assertEqual(act_ws.sheet_properties.tabColor.rgb[-6:], "2563EB")
        headers = [act_ws.cell(4, c).value for c in range(1, act_ws.max_column + 1)]
        # Most important operational columns sit leftmost; Planned test markers stays last.
        self.assertEqual(
            headers[:7],
            ["Sequence", "Activity", "Application", "Device", "Execution outcome", "Practitioner review", "Started (Europe/London)"],
        )
        self.assertEqual(headers[-1], "Planned test markers")
        self.assertEqual(act_ws.cell(5, 7).number_format, "dd/mm/yyyy hh:mm:ss.000")
        # Non-uniform auto-fitted widths
        widths = {act_ws.column_dimensions[col].width for col in act_ws.column_dimensions}
        self.assertGreater(len(widths), 2)
        # All native sheets honor tz_name as well (Run summary / Step review / Timeline / Hash checks).
        run_ws = book["Run summary"]
        run_headers = [run_ws.cell(4, c).value for c in range(1, run_ws.max_column + 1)]
        self.assertIn("Started (Europe/London)", run_headers)
        self.assertEqual(run_headers[:4], ["Application", "Execution", "Verification", "Started (Europe/London)"])
        self.assertEqual(run_ws.cell(5, 4).number_format, "dd/mm/yyyy hh:mm:ss.000")
        step_ws = book["Step review"]
        step_headers = [step_ws.cell(4, c).value for c in range(1, step_ws.max_column + 1)]
        self.assertIn("Observed (Europe/London)", step_headers)
        self.assertEqual(step_headers[:5], ["Application", "Action", "Execution", "Verification", "Observed (Europe/London)"])
        # _safe_scope uses app_name instead of "Other app" when unknown to catalog.
        self.assertEqual(export._safe_scope({"app_id": "google_chrome", "app_name": "Google Chrome"}, {}), "Google Chrome")
        # Check non-zero offset conversion (America/New_York: 01:00 UTC -> 20:00 prev day)
        _, ny_bytes = export.make_scenario_run_workbook(self.fixture["srun_id"], tz_name="America/New_York")
        ny_book = load_workbook(io.BytesIO(ny_bytes), data_only=False)
        ny_ws = ny_book["Activities & attempts"]
        ny_headers = [ny_ws.cell(4, c).value for c in range(1, ny_ws.max_column + 1)]
        started_col = ny_headers.index("Started (America/New_York)") + 1
        self.assertEqual(ny_ws.cell(5, started_col).value.hour, 20)
        self.assertEqual(ny_ws.cell(5, started_col).value.day, 18)

    def test_beautified_csv_tz_newlines_and_package_consistency(self) -> None:
        _, csv_bytes = export.make_scenario_run_csv(self.fixture["srun_id"], tz_name="Europe/London")
        self.assertTrue(csv_bytes.startswith(b"\xef\xbb\xbf"))
        self.assertIn(b"\r\n", csv_bytes)
        text = csv_bytes.decode("utf-8-sig")
        rows = list(csv.reader(io.StringIO(text)))
        headers = rows[0]
        self.assertEqual(headers[0], "Execution ID")
        self.assertEqual(
            headers[1:8],
            ["Sequence", "Activity", "Application", "Device", "Execution outcome", "Practitioner review", "Started (Europe/London)"],
        )
        self.assertEqual(headers[-2], "Observation / error")
        self.assertEqual(headers[-1], "Planned test markers")
        started_idx = headers.index("Started (Europe/London)")
        self.assertEqual(rows[1][started_idx], "19/12/2026 01:00:00.000 GMT (+00:00)")
        self.assertEqual(export._clean_csv_text("line 1\r\nline 2\n=SUM(A1)"), "line 1 | line 2 | =SUM(A1)")
        self.assertEqual(export._clean_csv_text("=SUM(A1)\nline 2"), "'=SUM(A1) | line 2")

        # Full package in Europe/London preserves canonical UTC in manifest/JSONL, formats OPEN-FIRST.html, and passes check_package.
        _, zip_bytes = export.make_scenario_run_evidence_package(self.fixture["srun_id"], tz_name="Europe/London")
        receipt = check_package.check(zip_bytes, run_id=self.fixture["srun_id"])
        self.assertEqual(receipt["status"], "consistent")
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            manifest = json.loads(zf.read("manifest.json"))
            self.assertEqual(manifest["execution"]["started_at"], "2026-12-19T01:00:00.000Z")
            pkg_csv = zf.read("activities.csv").decode("utf-8-sig")
            self.assertIn("Started (Europe/London)", pkg_csv)
            self.assertIn("19/12/2026 01:00:00.000 GMT (+00:00)", pkg_csv)
            html_text = zf.read("OPEN-FIRST.html").decode("utf-8")
            self.assertIn("19/12/2026 01:00:00.000 GMT (+00:00)", html_text)
            self.assertIn("Step · Europe/London", html_text)


class TestWave9LongRunningDetection(unittest.TestCase):
    def test_evaluate_long_running_thresholds_and_prompt_html(self) -> None:
        import subprocess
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
const {{ LONG_RUNNING_WARN_MS, LONG_RUNNING_CRITICAL_MS, evaluateLongRunningState, buildLongRunPromptHtml }} = await import(uiRoot + "/modules/run-overlay.js");
assert.equal(LONG_RUNNING_WARN_MS, 60000);
assert.equal(LONG_RUNNING_CRITICAL_MS, 120000);
const t0 = Date.parse("2026-12-19T06:00:00.000Z");
assert.equal(evaluateLongRunningState(t0, t0 + 59000).isLong, false);
const warn = evaluateLongRunningState(t0, t0 + 60000);
assert.equal(warn.isLong, true);
assert.equal(warn.isCritical, false);
const crit = evaluateLongRunningState(t0, t0 + 120000);
assert.equal(crit.isLong, true);
assert.equal(crit.isCritical, true);
const html = buildLongRunPromptHtml({{ nodeId: "n1", promptKey: "r1:n1", elapsedText: "1m 05s", isCritical: false }});
assert.match(html, /Do you want to dismiss it\\?/);
assert.match(html, /data-long-run-log="n1"/);
assert.match(html, /data-long-run-stop="1"/);
assert.match(html, /data-long-run-dismiss="r1:n1"/);
console.log("WAVE9_LR_OK");
"""
        proc = subprocess.run([node, "--input-type=module", "-e", js], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}")
        self.assertIn("WAVE9_LR_OK", proc.stdout)

    def test_render_blueprint_and_action_nodes_without_active_run(self) -> None:
        import subprocess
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
    id,
    hidden: false,
    disabled: false,
    inert: false,
    value: "",
    textContent: "",
    innerHTML: "",
    outerHTML: "<defs></defs>",
    dataset: {{}},
    style: {{}},
    title: "",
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
    chrome: {{ id: "chrome", name: "Google Chrome", actions: [{{ id: "open_url", label: "Open URL", fields: [] }}] }},
  }},
  devices: [],
  nodeDensity: "detailed",
  zoom: 1,
  panX: 0,
  panY: 0,
  selectedNodes: new Set(),
  selectedEdgeId: "",
  editingGroupId: "",
  activeRun: null,
  activeRunId: "",
  lastRunId: "",
  activeTest: null,
  lastValidation: null,
  nodeIssues: {{}},
  nodeFixes: {{}},
  bpActiveRep: {{}},
  phoneLanePlacement: "",
  scenario: {{
    id: "scn-1",
    name: "Test",
    phone_roles: [],
    groups: [],
    edges: [],
    nodes: [
      {{
        id: "bp-1",
        kind: "blueprint",
        app_id: "blueprint",
        action_id: "bp-builtin-browser-activity",
        label: "Browser activity (Chrome)",
        device_id: "",
        x: 100,
        y: 120,
        inputs: {{}},
        blueprint: {{
          blueprint_id: "bp-builtin-browser-activity",
          version: "1.0",
          expanded: false,
          repetitions: 1,
          role_bindings: {{}},
          param_values: {{}},
          pinned_snapshot: {{
            name: "Browser activity (Chrome)",
            version: "1.0",
            roles: [],
            exposed_params: [],
            steps: [{{ id: "s1", app_id: "chrome", action_id: "open_url", label: "Open URL" }}],
          }},
        }},
      }},
      {{
        id: "n-1",
        kind: "action",
        app_id: "chrome",
        action_id: "open_url",
        label: "Open URL",
        device_id: "",
        x: 380,
        y: 120,
        inputs: {{}},
        repeat: {{ count: 1, delay_ms: 0 }},
      }},
    ],
  }},
}};
const {{ createGraphRenderer }} = await import(uiRoot + "/modules/graph-renderer.js");
const renderer = createGraphRenderer({{
  $, $$, state,
  bpEntryRepIndex: () => 1,
  deriveExecNodeBadge: () => ({{ key: "pending", pillCls: "", accentCls: "", label: "Pending", tooltip: "" }}),
  deviceById: () => null,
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
renderer.renderCanvas();
const html = $("#node-layer").innerHTML;
assert.match(html, /ic-node-blueprint/);
assert.match(html, /data-node-id="bp-1"/);
assert.match(html, /data-node-id="n-1"/);
console.log("WAVE9B_RENDER_OK");
"""
        proc = subprocess.run([node, "--input-type=module", "-e", js], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}")
        self.assertIn("WAVE9B_RENDER_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
