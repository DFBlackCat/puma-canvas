"""Wave 6 verification for the offline help guide and aligned UI/server contracts."""

from __future__ import annotations

import ast
from html.parser import HTMLParser
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
HELP_HTML = ROOT / "ui" / "help.html"
CANVAS_HTML = ROOT / "ui" / "canvas.html"
WORKBENCH_SETTINGS_JS = ROOT / "ui" / "modules" / "workbench-settings.js"
RUN_CONTROLS_JS = ROOT / "ui" / "modules" / "run-controls.js"
SERVER_PY = ROOT / "server.py"

REQUIRED_HELP_SECTION_IDS = (
    "quick-start",
    "adb",
    "appium",
    "building-plans",
    "running-plans",
    "strict-bench",
    "interruptions",
    "evidence",
    "troubleshooting",
)

BANNED_DICTATION_PHRASES = (
    "local procedures",
    "use your approved local procedure",
    "use your local procedures",
)

EXTERNAL_URL_RE = re.compile(r"^\s*https?://", re.IGNORECASE)
VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)


class _StrictHTMLCollector(HTMLParser):
    """Collects tags, IDs, attributes, and structural balance for offline checks."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.saw_doctype = False
        self.ids: set[str] = set()
        self.external_refs: list[tuple[str, str, str]] = []
        self.tags_with_attrs: list[tuple[str, dict[str, str | None]]] = []
        self.open_stack: list[str] = []
        self.balance_errors: list[str] = []
        self.group_btn_text: list[str] = []
        self._inside_group_btn_depth = 0
        self.has_search_input = False
        self.has_back_to_canvas_link = False
        self.has_inline_style = False
        self.has_inline_script = False

    def handle_decl(self, decl: str) -> None:
        if decl.strip().lower().startswith("doctype html"):
            self.saw_doctype = True

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        attr_map = {k.lower(): v for k, v in attrs}
        self.tags_with_attrs.append((tag_l, attr_map))

        el_id = attr_map.get("id")
        if el_id:
            self.ids.add(el_id)

        if tag_l == "script" and attr_map.get("src"):
            if EXTERNAL_URL_RE.match(attr_map["src"] or ""):
                self.external_refs.append((tag_l, "src", attr_map["src"] or ""))
        elif tag_l == "script":
            self.has_inline_script = True
        elif tag_l == "link" and attr_map.get("href"):
            if EXTERNAL_URL_RE.match(attr_map["href"] or ""):
                self.external_refs.append((tag_l, "href", attr_map["href"] or ""))
        elif tag_l == "img" and attr_map.get("src"):
            if EXTERNAL_URL_RE.match(attr_map["src"] or ""):
                self.external_refs.append((tag_l, "src", attr_map["src"] or ""))
        elif tag_l == "style":
            self.has_inline_style = True
        elif tag_l == "input" and (attr_map.get("type") or "").lower() == "search":
            self.has_search_input = True
        elif tag_l == "a" and attr_map.get("href") == "/":
            self.has_back_to_canvas_link = True

        if self._inside_group_btn_depth > 0:
            self._inside_group_btn_depth += 1
        elif el_id == "group-btn":
            self._inside_group_btn_depth = 1

        if tag_l not in VOID_TAGS:
            self.open_stack.append(tag_l)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        tag_l = tag.lower()
        if tag_l not in VOID_TAGS and self.open_stack and self.open_stack[-1] == tag_l:
            self.open_stack.pop()
            if self._inside_group_btn_depth > 0:
                self._inside_group_btn_depth -= 1

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l in VOID_TAGS:
            return
        if self._inside_group_btn_depth > 0:
            self._inside_group_btn_depth -= 1
        if not self.open_stack or self.open_stack[-1] != tag_l:
            top = self.open_stack[-1] if self.open_stack else "<empty>"
            self.balance_errors.append(f"Unexpected </{tag_l}> while <{top}> is open")
            if tag_l in self.open_stack:
                while self.open_stack and self.open_stack.pop() != tag_l:
                    pass
            return
        self.open_stack.pop()

    def handle_data(self, data: str) -> None:
        if self._inside_group_btn_depth > 0:
            self.group_btn_text.append(data)


def _parse_html(path: Path) -> tuple[str, _StrictHTMLCollector]:
    text = path.read_text(encoding="utf-8")
    collector = _StrictHTMLCollector()
    collector.feed(text)
    collector.close()
    return text, collector


def _load_server_serve_map() -> dict[str, str]:
    """Read the static SERVE dictionary from server.py without executing side effects."""
    source = SERVER_PY.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(SERVER_PY))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "SERVE":
                    value = ast.literal_eval(node.value)
                    return {
                        route: entry[0] if isinstance(entry, tuple) else entry
                        for route, entry in value.items()
                    }
    return {}


class TestWave6HelpGuide(unittest.TestCase):
    def test_help_html_exists_parses_cleanly_and_is_offline(self) -> None:
        self.assertTrue(HELP_HTML.is_file(), f"Missing {HELP_HTML}")
        text, parsed = _parse_html(HELP_HTML)

        self.assertTrue(parsed.saw_doctype, "ui/help.html should declare <!doctype html>")
        self.assertEqual(parsed.balance_errors, [], f"HTML tag errors: {parsed.balance_errors}")
        self.assertEqual(parsed.open_stack, [], f"Unclosed HTML tags: {parsed.open_stack}")
        self.assertEqual(
            parsed.external_refs,
            [],
            f"ui/help.html must not reference external resources: {parsed.external_refs}",
        )
        self.assertTrue(parsed.has_inline_style, "ui/help.html should include inline CSS")
        self.assertTrue(parsed.has_inline_script, "ui/help.html should include inline JS")
        self.assertTrue(parsed.has_search_input, "ui/help.html should include <input type=\"search\">")
        self.assertTrue(parsed.has_back_to_canvas_link, "ui/help.html should link back to '/'")
        self.assertIn("prefers-color-scheme: dark", text)

    def test_help_html_contains_required_sections(self) -> None:
        _, parsed = _parse_html(HELP_HTML)
        missing = [sec_id for sec_id in REQUIRED_HELP_SECTION_IDS if sec_id not in parsed.ids]
        self.assertEqual(missing, [], f"Missing required help section IDs: {missing}")

    def test_help_html_contains_no_sop_dictation_strings(self) -> None:
        lower = HELP_HTML.read_text(encoding="utf-8").lower()
        found = [phrase for phrase in BANNED_DICTATION_PHRASES if phrase in lower]
        self.assertEqual(found, [], f"Forbidden SOP-dictation strings found in ui/help.html: {found}")


class TestWave6UIAndServerContracts(unittest.TestCase):
    def test_canvas_html_help_button_group_label_and_no_synthetic_toggle(self) -> None:
        _, parsed = _parse_html(CANVAS_HTML)
        self.assertIn("help-btn", parsed.ids, "ui/canvas.html must include id='help-btn'")
        help_matches = [
            attrs for tag, attrs in parsed.tags_with_attrs if attrs.get("id") == "help-btn"
        ]
        self.assertTrue(
            any(attrs.get("href") == "/help.html" for attrs in help_matches),
            "Element #help-btn must have href='/help.html'",
        )
        self.assertNotIn(
            "rec-synthetic",
            parsed.ids,
            "ui/canvas.html must not contain id='rec-synthetic'",
        )
        group_text = " ".join("".join(parsed.group_btn_text).split())
        self.assertIn("Select group", group_text, f"Expected 'Select group' inside #group-btn, got {group_text!r}")
        self.assertNotIn("Group selected", group_text, f"Unexpected 'Group selected' inside #group-btn: {group_text!r}")

    def test_js_modules_contain_no_local_procedure_dictation(self) -> None:
        banned = ("use your approved local procedure", "use your local procedures")
        for path in (WORKBENCH_SETTINGS_JS, RUN_CONTROLS_JS):
            lower = path.read_text(encoding="utf-8").lower()
            found = [phrase for phrase in banned if phrase in lower]
            self.assertEqual(found, [], f"Forbidden dictation strings found in {path.name}: {found}")

    def test_server_maps_help_routes_to_help_html(self) -> None:
        serve_map = _load_server_serve_map()
        self.assertEqual(serve_map.get("/help.html"), "help.html")
        self.assertEqual(serve_map.get("/help"), "help.html")


if __name__ == "__main__":
    unittest.main()
