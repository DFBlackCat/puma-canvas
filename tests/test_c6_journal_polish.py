"""Cycle 6 Journal OpenVAL enhancements & en-GB microcopy polish tests."""

from __future__ import annotations

import pathlib
import subprocess
import unittest


REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
UI_DIR = REPO_ROOT / "ui"
JOURNAL_DIR = UI_DIR / "journal"
MODULES_DIR = UI_DIR / "modules"


def _run_node_esm(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )


class TestC6JournalPolish(unittest.TestCase):
    def test_formula_neutralization_in_batch_bar_tsv_and_workspace(self) -> None:
        batch_js = (JOURNAL_DIR / "batch-bar.js").as_posix()
        qr_js = (JOURNAL_DIR / "quick-record.js").as_posix()
        script = f"""
import assert from 'node:assert/strict';
import {{ neutralizeFormulaCell, formatRowsAsCsv, formatRowsAsJson }} from 'file:///{batch_js}';
import {{ formatRowsAsTsv }} from 'file:///{qr_js}';

// Formula-triggering prefixes
assert.equal(neutralizeFormulaCell('=1+1'), "'=1+1");
assert.equal(neutralizeFormulaCell('+cmd'), "'+cmd");
assert.equal(neutralizeFormulaCell('-42'), "'-42");
assert.equal(neutralizeFormulaCell('@SUM(A1)'), "'@SUM(A1)");
assert.equal(neutralizeFormulaCell('\\tfoo'), "'\\tfoo");
assert.equal(neutralizeFormulaCell('\\rfoo'), "'\\rfoo");
assert.equal(neutralizeFormulaCell('\\n=SUM(A1)'), "'\\n=SUM(A1)");
assert.equal(neutralizeFormulaCell('\\r\\n\\t+EVIL()', {{ stripControlWhitespace: true }}), "'+EVIL()");
assert.equal(neutralizeFormulaCell('  \\t\\n@macro', {{ stripControlWhitespace: true }}), "'@macro");

// Safe values & idempotency
assert.equal(neutralizeFormulaCell("'=1+1"), "'=1+1");
assert.equal(neutralizeFormulaCell('Normal note'), 'Normal note');
assert.equal(neutralizeFormulaCell(0), '0');
assert.equal(neutralizeFormulaCell(false), 'false');
assert.equal(neutralizeFormulaCell(null), '');
assert.equal(neutralizeFormulaCell(undefined), '');

// CSV export neutralises formulas + RFC 4180 quotes commas/quotes
const rows = [
  {{ id: 'je-1', seq: 1, app_name: 'Chrome', action_label: '=HYPERLINK("http://x")', practitioner_note: '\\n-bad, "quote"', run_outcome: 'passed', practitioner_outcome: 'confirmed' }},
  {{ id: 'je-2', seq: 2, app_name: 'Notes', action_label: 'Plain action', practitioner_note: '0', run_outcome: 'failed', practitioner_outcome: 'unreviewed' }},
];
const cols = [
  {{ id: 'id', label: 'ID' }},
  {{ id: 'app', label: 'App' }},
  {{ id: 'activity', label: 'Activity' }},
  {{ id: 'notes', label: 'Notes' }},
];
const csv = formatRowsAsCsv(rows, cols);
const csvLines = csv.split('\\n');
assert.equal(csvLines[0], 'ID,App,Activity,Notes');
assert.equal(csvLines[1], 'JRN-0001,Chrome,\\x22\\x27=HYPERLINK(\\x22\\x22http://x\\x22\\x22)\\x22,\\x22\\x27');
assert.equal(csvLines[2], '-bad, \\x22\\x22quote\\x22\\x22\\x22');
assert.equal(csvLines[3], 'JRN-0002,Notes,Plain action,0');

// JSON export preserves raw structured values
const jsonRows = formatRowsAsJson([{{ id: 'je-3', count: 0, ok: false, empty: '', missing: null }}], null);
const parsed = JSON.parse(jsonRows);
assert.equal(parsed[0].count, 0);
assert.equal(parsed[0].ok, false);
assert.equal(parsed[0].empty, '');
assert.equal(parsed[0].missing, null);

// TSV export strips CR/LF/TAB and re-checks formula prefixes
const tsv = formatRowsAsTsv([
  {{ seq: 1, action_label: '\\r\\n\\t=SUM(A1:A2)', practitioner_note: '\\t+123' }},
  {{ seq: 2, action_label: 'Hello\\tworld', practitioner_note: 'Normal' }},
], [
  {{ id: 'id', label: 'ID' }},
  {{ id: 'activity', label: 'Activity' }},
  {{ id: 'notes', label: 'Notes' }},
]);
const tsvLines = tsv.split('\\n');
assert.equal(tsvLines[1], "JRN-0001\\t'=SUM(A1:A2)\\t'+123");
assert.equal(tsvLines[2], 'JRN-0002\\tHello world\\tNormal');
console.log('OK');
"""
        proc = _run_node_esm(script)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        self.assertIn("OK", proc.stdout)

        ws_src = (MODULES_DIR / "journal-workspace.js").read_text(encoding="utf-8")
        self.assertIn('import { neutralizeFormulaCell, renderBatchBar as renderBatchBarView } from "/journal/batch-bar.js";', ws_src)
        self.assertIn("const safeCell = (v) => neutralizeFormulaCell(v);", ws_src)
        self.assertIn("neutralizeFormulaCell(cell, { stripControlWhitespace: true })", ws_src)

    def test_batch_bar_copy_selected_visibility_and_callbacks(self) -> None:
        batch_js = (JOURNAL_DIR / "batch-bar.js").as_posix()
        script = f"""
import assert from 'node:assert/strict';
import {{ renderBatchBar }} from 'file:///{batch_js}';

const handlers = new Map();
const el = {{
  hidden: false,
  innerHTML: 'stale',
  addEventListener: (type, fn) => handlers.set(type, fn),
}};

// Hidden and empty when selectedCount === 0
renderBatchBar({{ el, selectedCount: 0, totalVisible: 5 }});
assert.equal(el.hidden, true);
assert.equal(el.innerHTML, '');

// Visible with Copy selected (CSV / JSON) strictly when selectedCount > 0
let copiedCsv = '';
let copiedJson = '';
renderBatchBar({{
  el,
  selectedCount: 1,
  totalVisible: 5,
  selectedRows: [{{ id: 'je-9', seq: 9, action_label: '=EVIL()', practitioner_note: 'ok' }}],
  columns: [{{ id: 'id', label: 'ID' }}, {{ id: 'activity', label: 'Activity' }}, {{ id: 'notes', label: 'Notes' }}],
  onCopyCsv: (csv) => {{ copiedCsv = csv; }},
  onCopyJson: (json) => {{ copiedJson = json; }},
}});
assert.equal(el.hidden, false);
assert.match(el.innerHTML, /Copy selected:/);
assert.match(el.innerHTML, /data-ov-batch-copy="csv"/);
assert.match(el.innerHTML, /data-ov-batch-copy="json"/);
assert.doesNotMatch(el.innerHTML, /!/);

// Simulated click dispatches CSV and JSON exports with formula neutralisation
const clickFn = handlers.get('click');
assert.equal(typeof clickFn, 'function');
const mkBtn = (fmt) => ({{
  disabled: false,
  textContent: fmt.toUpperCase(),
  dataset: {{}},
  getAttribute: (name) => (name === 'data-ov-batch-copy' ? fmt : null),
}});
const csvBtn = mkBtn('csv');
clickFn({{ target: {{ closest: (sel) => (sel === '[data-ov-batch-copy]' ? csvBtn : null) }} }});
assert.match(copiedCsv, /'=EVIL\\(\\)/);
const jsonBtn = mkBtn('json');
clickFn({{ target: {{ closest: (sel) => (sel === '[data-ov-batch-copy]' ? jsonBtn : null) }} }});
assert.equal(JSON.parse(copiedJson)[0].id, 'JRN-0009');
console.log('OK');
"""
        proc = _run_node_esm(script)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        self.assertIn("OK", proc.stdout)

    def test_inspector_terminology_and_value_clarity(self) -> None:
        insp_js = (JOURNAL_DIR / "inspector.js").as_posix()
        script = f"""
import assert from 'node:assert/strict';
import {{ renderInspector, formatInspectorParamValue }} from 'file:///{insp_js}';

// Value formatter edge cases
assert.equal(formatInspectorParamValue(null), '<span class="ov-null-val">&lt;NULL&gt;</span>');
assert.equal(formatInspectorParamValue(undefined), '<span class="ov-null-val">&lt;NULL&gt;</span>');
assert.match(formatInspectorParamValue(''), /&quot;&quot; \\(empty string, 0 bytes\\)/);
assert.match(formatInspectorParamValue(0), />0</);
assert.match(formatInspectorParamValue(false), />false</);
assert.match(formatInspectorParamValue(true), />true</);

const baseEntry = {{
  id: 'je-101',
  seq: 101,
  device_id: 'dev-1',
  app_name: 'Chrome',
  action_label: 'Navigate',
  parameters: {{
    absent: null,
    missing: undefined,
    blank: '',
    retries: 0,
    verified: false,
    note: 'ok',
  }},
  environment_lifecycle_events: [
    {{ event_type: 'epoch_started', environment_epoch_id: 'ep-001', clock_offset_ms: 120 }},
    {{ event_type: 'snapshot_restored', environment_epoch_id: 'ep-002', clock_offset_ms: -80 }},
  ],
}};

// Record tab: no Epoch/Snapshot collisions, no value viewer Pretty JSON button
const recHtml = renderInspector({{ entry: baseEntry, tab: 'record', disableLazyEnrich: true }});
assert.match(recHtml, /Baseline started/);
assert.match(recHtml, /Phone baseline: ep-001/);
assert.match(recHtml, /Phone state restored/);
assert.doesNotMatch(recHtml, /Epoch started/);
assert.doesNotMatch(recHtml, /title="Epoch:/);
assert.doesNotMatch(recHtml, /Snapshot restored/);
assert.doesNotMatch(recHtml, /data-ov-pretty-json/);

// Values tab: distinguishes <NULL>, empty string, 0, false; hosts Pretty JSON / Copy
const valHtml = renderInspector({{ entry: baseEntry, tab: 'values', disableLazyEnrich: true }});
assert.match(valHtml, /&lt;NULL&gt;/);
assert.match(valHtml, /&quot;&quot; \\(empty string, 0 bytes\\)/);
assert.match(valHtml, /<span class="ov-num-val">0<\\/span>/);
assert.match(valHtml, /<span class="ov-bool-val">false<\\/span>/);
assert.match(valHtml, /data-ov-pretty-json="1"[^>]*>Pretty JSON</);
assert.match(valHtml, /data-ov-copy-json="1"[^>]*>Copy</);
assert.match(valHtml, /data-ov-value-viewer="1"/);

// Interactive Pretty JSON toggle via delegated click handler
const listeners = new Map();
const pre = {{
  textContent: '{{\\n  "retries": 0,\\n  "verified": false\\n}}',
  attrs: {{ 'data-ov-json-mode': 'pretty' }},
  getAttribute(k) {{ return this.attrs[k] ?? null; }},
  setAttribute(k, v) {{ this.attrs[k] = v; }},
}};
const prettyBtn = {{
  attrs: {{ 'aria-pressed': 'true' }},
  setAttribute(k, v) {{ this.attrs[k] = v; }},
  closest: (sel) => (sel === '[data-ov-value-viewer]' ? {{ querySelector: () => pre }} : null),
}};
const host = {{
  innerHTML: '',
  addEventListener: (type, fn) => listeners.set(type, fn),
  querySelector: () => pre,
}};
renderInspector({{ el: host, entry: baseEntry, tab: 'values', disableLazyEnrich: true }});
const onClick = listeners.get('click');
onClick({{ target: {{ closest: (sel) => (sel === '[data-ov-pretty-json]' ? prettyBtn : null) }} }});
assert.equal(pre.getAttribute('data-ov-json-mode'), 'compact');
assert.equal(prettyBtn.attrs['aria-pressed'], 'false');
assert.equal(pre.textContent, '{{"retries":0,"verified":false}}');
onClick({{ target: {{ closest: (sel) => (sel === '[data-ov-pretty-json]' ? prettyBtn : null) }} }});
assert.equal(pre.getAttribute('data-ov-json-mode'), 'pretty');
assert.equal(prettyBtn.attrs['aria-pressed'], 'true');
assert.ok(pre.textContent.includes('\\n  "retries": 0'));
console.log('OK');
"""
        proc = _run_node_esm(script)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        self.assertIn("OK", proc.stdout)

    def test_shell_pagination_copy_restore_filter_and_toolbar_recent_filters(self) -> None:
        shell_js = (JOURNAL_DIR / "shell.js").as_posix()
        toolbar_js = (JOURNAL_DIR / "toolbar.js").as_posix()
        script = f"""
import assert from 'node:assert/strict';
import {{
  RECENT_FILTERS_STORAGE_KEY,
  MAX_RECENT_FILTERS,
  loadRecentFilters,
  recordRecentFilter,
  getLastValidFilter,
  renderWhereErrorHtml,
  renderPaginationBar,
}} from 'file:///{shell_js}';
import {{ renderBarOne, renderFiltersPopoverHtml }} from 'file:///{toolbar_js}';

// Pagination microcopy replaces Snapshot/seq jargon
const pg = {{ hidden: true, innerHTML: '' }};
renderPaginationBar({{
  el: pg,
  page: 1,
  pageSize: 100,
  totalRows: 500,
  filteredTotal: 500,
  returnedCount: 100,
  snapshotMaxSeq: 420,
}});
assert.match(pg.innerHTML, /View frozen at entry #420 to prevent duplicates\\. Select Refresh for newer entries\\./);
assert.doesNotMatch(pg.innerHTML, /Snapshot pinned at seq/);

// Restore last valid filter hidden at rest, rendered inside .ov-where-error on parse error
assert.equal(renderWhereErrorHtml({{ error: null, lastValidFilter: "app = 'Chrome'" }}), '');
const errHtml = renderWhereErrorHtml({{
  error: {{ message: 'Unexpected token', position: 4, hint: "Use '='" }},
  lastValidFilter: "app = 'Chrome'",
}});
assert.match(errHtml, /class="ov-where-error"/);
assert.match(errHtml, /Restore last valid filter/);
assert.match(errHtml, /data-ov-action="where-restore-last"/);
assert.match(errHtml, /data-ov-last-filter="app = &#39;Chrome&#39;"/);
assert.doesNotMatch(errHtml, /!/);

// Recent filters stored under puma_journal_recent_filters, deduped and capped at 5
const mem = new Map();
const storage = {{
  getItem: (k) => mem.get(k) ?? null,
  setItem: (k, v) => mem.set(k, v),
}};
assert.equal(RECENT_FILTERS_STORAGE_KEY, 'puma_journal_recent_filters');
assert.equal(MAX_RECENT_FILTERS, 5);
recordRecentFilter('__clock_skew__', storage);
assert.deepEqual(loadRecentFilters(storage), []);
for (const q of ['q1', 'q2', 'q3', 'q4', 'q5', 'q6', 'q4']) {{
  recordRecentFilter(q, storage);
}}
assert.deepEqual(loadRecentFilters(storage), ['q4', 'q6', 'q5', 'q3', 'q2']);
assert.equal(getLastValidFilter(storage), 'q4');

// Toolbar bar one adds zero extra buttons; Filters popover shows Recent filters only when populated
globalThis.localStorage = storage;
const barEl = {{ innerHTML: '', querySelector: () => null }};
renderBarOne({{ el: barEl }});
assert.doesNotMatch(barEl.innerHTML, /Recent filters/);
assert.doesNotMatch(barEl.innerHTML, /Restore last valid filter/);

const popEmpty = renderFiltersPopoverHtml({{ recentFilters: [] }});
assert.doesNotMatch(popEmpty, /id="ov-fp-recent"/);

const popWithRecent = renderFiltersPopoverHtml({{}});
assert.match(popWithRecent, /id="ov-fp-recent"/);
assert.match(popWithRecent, /Recent filters/);
assert.equal((popWithRecent.match(/data-ov-fp-recent=/g) || []).length, 5);
assert.match(popWithRecent, /data-ov-fp-recent="q4"/);
console.log('OK');
"""
        proc = _run_node_esm(script)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        self.assertIn("OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
