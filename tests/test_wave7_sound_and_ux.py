"""Wave 7 verification for Offline Sound Engine v2.0, Top-Layer Toast, and UX ergonomics."""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
UI_DIR = ROOT / "ui"
SOUND_JS = UI_DIR / "uisfx-soft.js"
SOUNDS_DIR = UI_DIR / "assets" / "sounds" / "soft"
CANVAS_HTML = UI_DIR / "canvas.html"
CANVAS_CSS = UI_DIR / "canvas.css"
CANVAS_JS = UI_DIR / "canvas.js"
BOARD_JS = UI_DIR / "modules" / "board-interactions.js"
PLAN_AUTHORING_JS = UI_DIR / "modules" / "plan-authoring.js"
TOOLBAR_JS = UI_DIR / "modules" / "toolbar-interactions.js"
RUN_HISTORY_JS = UI_DIR / "modules" / "run-history.js"
WORKBENCH_SETTINGS_JS = UI_DIR / "modules" / "workbench-settings.js"

EXPECTED_CC0_MP3S = (
    "blocked.mp3",
    "cancel.mp3",
    "check.mp3",
    "checkpoint.mp3",
    "close.mp3",
    "complete.mp3",
    "connect.mp3",
    "delete.mp3",
    "disconnect.mp3",
    "drop.mp3",
    "error.mp3",
    "info.mp3",
    "notification.mp3",
    "open.mp3",
    "progress-step.mp3",
    "redo.mp3",
    "select.mp3",
    "snap.mp3",
    "start.mp3",
    "stop.mp3",
    "success.mp3",
    "uncheck.mp3",
    "undo.mp3",
    "warning.mp3",
)

FOCUSABLE_TAGS = frozenset({"input", "button", "select", "textarea", "a"})
VOID_TAGS = frozenset(
    {
        "area", "base", "br", "col", "embed", "hr", "img",
        "input", "link", "meta", "param", "source", "track", "wbr",
    }
)


class _CanvasHTMLInspector(HTMLParser):
    """Collects #toast attrs, #run-btn text, and #sound-popover focusable order."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.toast_attrs: dict[str, str | None] | None = None
        self.run_btn_text: list[str] = []
        self._run_btn_depth = 0
        self._sound_pop_depth = 0
        self._sound_pop_done = False
        self.sound_pop_focusables: list[dict[str, str | None]] = []
        self.sound_pop_ids: set[str] = set()
        self.sound_pop_presets: set[str] = set()
        self.sound_pop_previews: set[str] = set()
        self.ids: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        attr_map = {k.lower(): v for k, v in attrs}
        el_id = attr_map.get("id")
        if el_id:
            self.ids.add(el_id)

        if el_id == "toast":
            self.toast_attrs = attr_map

        if self._run_btn_depth > 0:
            if tag_l not in VOID_TAGS:
                self._run_btn_depth += 1
        elif el_id == "run-btn":
            self._run_btn_depth = 1

        if self._sound_pop_depth > 0:
            if el_id:
                self.sound_pop_ids.add(el_id)
            if attr_map.get("data-sound-preset"):
                self.sound_pop_presets.add(attr_map["data-sound-preset"])
            if attr_map.get("data-sound-preview"):
                self.sound_pop_previews.add(attr_map["data-sound-preview"])
            if tag_l in FOCUSABLE_TAGS and "disabled" not in attr_map:
                if tag_l != "input" or (attr_map.get("type") or "").lower() != "hidden":
                    self.sound_pop_focusables.append(attr_map)
            if tag_l not in VOID_TAGS:
                self._sound_pop_depth += 1
        elif not self._sound_pop_done and el_id == "sound-popover":
            self._sound_pop_depth = 1

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l in VOID_TAGS:
            return
        if self._run_btn_depth > 0:
            self._run_btn_depth -= 1
        if self._sound_pop_depth > 0:
            self._sound_pop_depth -= 1
            if self._sound_pop_depth == 0:
                self._sound_pop_done = True

    def handle_data(self, data: str) -> None:
        if self._run_btn_depth > 0:
            self.run_btn_text.append(data)


def _strip_css_comments_and_strings(css_text: str) -> str:
    pattern = re.compile(r"/\*.*?\*/|'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"", re.DOTALL)
    return pattern.sub("", css_text)


class TestWave7SoundEngineV2(unittest.TestCase):
    def setUp(self) -> None:
        self.src = SOUND_JS.read_text(encoding="utf-8")

    def test_storage_key_and_defaults(self) -> None:
        self.assertIn('STORAGE_KEY = "puma.canvas.sound.v2"', self.src)
        self.assertRegex(self.src, r"muted:\s*false")
        self.assertRegex(self.src, r"masterVolume:\s*0\.50?")
        self.assertRegex(self.src, r"ui:\s*\{\s*enabled:\s*true,\s*volume:\s*0\.35\s*\}")
        self.assertRegex(self.src, r"flow:\s*\{\s*enabled:\s*true,\s*volume:\s*0\.45\s*\}")
        self.assertRegex(self.src, r"devices:\s*\{\s*enabled:\s*true,\s*volume:\s*0\.55\s*\}")
        self.assertRegex(self.src, r"execution:\s*\{\s*enabled:\s*true,\s*volume:\s*0\.60?\s*\}")

    def test_all_twenty_four_cc0_mp3_assets_kept_and_referenced(self) -> None:
        existing = {p.name for p in SOUNDS_DIR.glob("*.mp3")}
        self.assertEqual(existing, set(EXPECTED_CC0_MP3S))
        for name in EXPECTED_CC0_MP3S:
            self.assertIn(name, self.src, f"Missing CC0 asset reference: {name}")
        # Verify valence mappings: positive, negative/low, and neutral cues
        self.assertIn('apply: Object.freeze({ url: `${MP3_BASE}/success.mp3`', self.src)
        self.assertIn('tick: Object.freeze({ url: `${MP3_BASE}/check.mp3`', self.src)
        self.assertIn('untick: Object.freeze({ url: `${MP3_BASE}/uncheck.mp3`', self.src)
        self.assertIn('delete: Object.freeze({ url: `${MP3_BASE}/delete.mp3`', self.src)
        self.assertIn('blocked: Object.freeze({ url: `${MP3_BASE}/blocked.mp3`', self.src)
        self.assertIn('disconnected: Object.freeze({ url: `${MP3_BASE}/disconnect.mp3`', self.src)
        self.assertIn('snap_hover: Object.freeze({ url: `${MP3_BASE}/snap.mp3`', self.src)
        self.assertIn('modal_open: Object.freeze({ url: `${MP3_BASE}/open.mp3`', self.src)
        self.assertIn('modal_close: Object.freeze({ url: `${MP3_BASE}/close.mp3`', self.src)

    def test_categories_legacy_aliases_and_presets(self) -> None:
        for cat in ("ui", "flow", "devices", "execution"):
            self.assertIn(f'"{cat}"', self.src)
        self.assertIn('interface: "flow"', self.src)
        self.assertIn('alerts: "execution"', self.src)
        for alias in ("interface.place", "interface.connect", "interface.save", "alerts.warning", "alerts.error"):
            self.assertIn(f'"{alias}"', self.src)
        self.assertIn("applyPreset", self.src)
        for preset in ("studio:", "execution:", "mute:"):
            self.assertIn(preset, self.src)
        self.assertIn("getSettings", self.src)

    def test_micro_synth_and_anti_annoyance_guards(self) -> None:
        for cue in ("group:", "phone_pick:", "apply:", "undo:", "redo:", "modal_open:", "tick:", "snap_hover:"):
            self.assertIn(cue, self.src)
        self.assertIn("DEFAULT_COOLDOWN_MS = 60", self.src)
        self.assertIn("cooldownMs: 180", self.src)
        self.assertIn("cooldownMs: 350", self.src)
        self.assertIn("ERROR_SUPPRESSION_AFTER_WARN_MS = 250", self.src)
        self.assertIn("reducedMotion ? 0.75 : 1", self.src)
        self.assertIn('addEventListener("click", handleUnlockGesture', self.src)
        self.assertIn('addEventListener("pointerup", handleUnlockGesture', self.src)
        self.assertIn('addEventListener("keydown", handleUnlockGesture', self.src)
        self.assertIn('audioContext.state === "running"', self.src)
        self.assertNotIn("reducedMotion && cat === \"interface\"", self.src)


class TestWave7CanvasJsAndModules(unittest.TestCase):
    def setUp(self) -> None:
        self.canvas_js = CANVAS_JS.read_text(encoding="utf-8")

    def test_toast_top_layer_popover_api(self) -> None:
        fn_match = re.search(r"function toast\(.*?\n\}", self.canvas_js, re.DOTALL)
        self.assertIsNotNone(fn_match)
        body = fn_match.group(0)
        self.assertIn("showPopover", body)
        self.assertIn("hidePopover", body)
        self.assertIn(":popover-open", body)

    def test_default_app_id_returns_all_apps(self) -> None:
        fn_match = re.search(r"function defaultAppId\(.*?\n\}", self.canvas_js, re.DOTALL)
        self.assertIsNotNone(fn_match)
        self.assertIn('return "";', fn_match.group(0))
        self.assertNotIn("firefox", fn_match.group(0))

    def test_fast_run_polling_and_cues(self) -> None:
        fn_match = re.search(r"function startRunPolling\(.*?\n\}", self.canvas_js, re.DOTALL)
        self.assertIsNotNone(fn_match)
        body = fn_match.group(0)
        self.assertIn(", 700);", body)
        self.assertNotIn(", 1500);", body)
        self.assertIn("step_start", body)
        self.assertIn("blueprint_complete", body)
        self.assertIn("stoppedRunIds", self.canvas_js)

    def test_module_hooks_present(self) -> None:
        board = BOARD_JS.read_text(encoding="utf-8")
        authoring = PLAN_AUTHORING_JS.read_text(encoding="utf-8")
        toolbar = TOOLBAR_JS.read_text(encoding="utf-8")
        history = RUN_HISTORY_JS.read_text(encoding="utf-8")
        self.assertIn('playSound("flow", "snap_hover")', board)
        self.assertIn('playSound("ui", "phone_pick")', board)
        self.assertIn('playSound("ui", "group")', board)
        self.assertIn('playSound("ui", "note_logged")', board)
        self.assertIn('playSound("flow", "place_action")', authoring)
        self.assertIn('playSound("flow", "place_blueprint")', authoring)
        self.assertIn('playSound("flow", "connect")', authoring)
        self.assertIn("bpObj.roles?.length === 1", authoring)
        self.assertIn('"Stopping…"', toolbar)
        self.assertIn("No connected phones found", toolbar)
        self.assertIn("export_ready", history)


class TestWave7CanvasHtmlAndCss(unittest.TestCase):
    def setUp(self) -> None:
        self.html = CANVAS_HTML.read_text(encoding="utf-8")
        self.css = CANVAS_CSS.read_text(encoding="utf-8")
        self.inspector = _CanvasHTMLInspector()
        self.inspector.feed(self.html)

    def test_toast_popover_manual(self) -> None:
        self.assertIsNotNone(self.inspector.toast_attrs)
        self.assertEqual(self.inspector.toast_attrs.get("popover"), "manual")

    def test_sound_popover_defaults_and_controls(self) -> None:
        settings_src = WORKBENCH_SETTINGS_JS.read_text(encoding="utf-8")
        # Sound controls moved from ui/canvas.html masthead into Settings -> Audio & Sound.
        self.assertNotIn('id="sound-popover"', self.html)
        self.assertNotIn('id="sound-btn"', self.html)
        match = re.search(r"<[a-zA-Z][a-zA-Z0-9-]*\b[^>]*\bid=[\"']settings-sound-panel[\"'][^>]*>", settings_src)
        self.assertIsNotNone(match, "#settings-sound-panel missing from ui/modules/workbench-settings.js")
        # Parse from the opening tag through the end of the containing template literal.
        pop_end = settings_src.find("`", match.start())
        pop_fragment = settings_src[match.start():pop_end if pop_end != -1 else len(settings_src)]
        # Reuse inspector logic targeting settings-sound-panel as the sound container.
        pop_fragment = pop_fragment.replace('id="sound-popover"', 'id="settings-sound-panel"').replace('id="settings-sound-panel"', 'id="sound-popover"', 1)
        settings_inspector = _CanvasHTMLInspector()
        settings_inspector.feed(pop_fragment)

        self.assertTrue(settings_inspector.sound_pop_focusables, "No focusables in #settings-sound-panel")
        first = settings_inspector.sound_pop_focusables[0]
        self.assertEqual(first.get("id"), "sound-master-mute")
        self.assertNotIn("checked", first)
        self.assertIn("sound-master-volume", settings_inspector.sound_pop_ids)
        for cat in ("ui", "flow", "devices", "execution"):
            self.assertIn(f"sound-{cat}-enabled", settings_inspector.sound_pop_ids)
            self.assertIn(f"sound-{cat}-volume", settings_inspector.sound_pop_ids)
            self.assertIn(cat, settings_inspector.sound_pop_previews)
        for preset in ("studio", "execution", "mute"):
            self.assertIn(preset, settings_inspector.sound_pop_presets)

    def test_run_button_label(self) -> None:
        text = "".join(self.inspector.run_btn_text).strip()
        self.assertEqual(text, "Run")

    def test_css_rules_and_brace_balance(self) -> None:
        stripped = _strip_css_comments_and_strings(self.css)
        self.assertEqual(stripped.count("{"), stripped.count("}"), "Unbalanced braces in ui/canvas.css")
        block = re.search(r"\.ic-quick-run-inline-check\s*\{([^}]*)\}", stripped)
        self.assertIsNotNone(block, ".ic-quick-run-inline-check missing")
        self.assertRegex(block.group(1), r"flex-direction\s*:\s*column")
        self.assertRegex(stripped, r"\.ic-btn-danger\b[^{]*\{")
        self.assertRegex(stripped, r"\.ic-st-error\b[^{]*\{")


if __name__ == "__main__":
    unittest.main()
