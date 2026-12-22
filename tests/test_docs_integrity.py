"""Automated documentation integrity, consistency, and hygiene checks."""

from __future__ import annotations

import ast
import json
import re
import unittest
from pathlib import Path
from urllib.parse import unquote

REPO_ROOT = Path(__file__).resolve().parents[1]

VERSIONED_DOCS = (
    "README.md",
    "GETTING_STARTED.md",
    "USER_GUIDE.md",
    "TROUBLESHOOTING.md",
    "KNOWN_LIMITATIONS.md",
    "CONTRIBUTING.md",
    "THIRD_PARTY_NOTICES.md",
    "docs/README.md",
    "docs/CANVAS_NATIVE_INSTALL.md",
    "docs/release-notes.md",
    ".github/ISSUE_TEMPLATE/bug_report.yml",
)

COUPLED_PATHS = (
    "README.md",
    "AGENTS.md",
    "GETTING_STARTED.md",
    "USER_GUIDE.md",
    "KNOWN_LIMITATIONS.md",
    "TROUBLESHOOTING.md",
    "SECURITY.md",
    "CONTRIBUTING.md",
    "THIRD_PARTY_NOTICES.md",
    "LICENSE",
    "docs/CANVAS_NATIVE_INSTALL.md",
    "docs/WINDOWS-NORMAL-ELIGIBILITY.md",
    "docs/puma_app_capabilities.json",
    "docs/research_notes/android_brightness_gamma_mapping.md",
    "docs/upstream_contributions/UPSTREAM_CONTRIBUTION_CANDIDATES.md",
    "docs/upstream_contributions/nfi_puma_android15_settings_search_bar.patch",
)

MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
IMG_SRC_RE = re.compile(r"""<img[^>]+src=["']([^"']+)["']""", re.IGNORECASE)
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
FENCE_RE = re.compile(r"^```")
PRIVATE_PATH_RE = re.compile(r"(?:C:\\Users\\|C:\\Dev\\Canvas-|libfile_[0-9a-f]+)", re.IGNORECASE)
PRIVATE_IP_RE = re.compile(r"\b(?:192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3})\b")


def _strip_fenced_code(text: str) -> str:
    lines: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if FENCE_RE.match(line.strip()):
            in_fence = not in_fence
            continue
        if not in_fence:
            lines.append(line)
    return "\n".join(lines)


def _strip_inline_code(line: str) -> str:
    return re.sub(r"`[^`]*`", "", line)


def _github_slug(heading: str) -> str:
    clean = re.sub(r"`([^`]*)`", r"\1", heading)
    clean = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", clean)
    clean = re.sub(r"<[^>]+>", "", clean)
    clean = clean.strip().lower()
    clean = re.sub(r"[^\w\s-]", "", clean, flags=re.UNICODE)
    clean = re.sub(r"\s+", "-", clean)
    return clean.strip("-")


def _heading_anchors(path: Path) -> set[str]:
    anchors: set[str] = set()
    counts: dict[str, int] = {}
    body = _strip_fenced_code(path.read_text(encoding="utf-8"))
    for line in body.splitlines():
        m = HEADING_RE.match(line)
        if not m:
            continue
        base = _github_slug(m.group(2))
        if not base:
            continue
        seen = counts.get(base, 0)
        counts[base] = seen + 1
        anchors.add(base if seen == 0 else f"{base}-{seen}")
    return anchors


def _all_maintained_markdown() -> list[Path]:
    docs = sorted(p for p in REPO_ROOT.glob("*.md"))
    docs.extend(sorted(p for p in (REPO_ROOT / "docs").rglob("*.md")))
    return docs


def _cli_subcommands() -> set[str]:
    tree = ast.parse((REPO_ROOT / "puma_canvas" / "cli.py").read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add_parser":
            if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                names.add(node.args[0].value)
    return names


class TestDocsIntegrity(unittest.TestCase):
    def test_coupled_paths_exist(self) -> None:
        missing = [rel for rel in COUPLED_PATHS if not (REPO_ROOT / rel).is_file()]
        self.assertEqual(missing, [], f"Missing coupled documentation/allowlist files: {missing}")

    def test_version_alignment(self) -> None:
        version = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
        self.assertTrue(version, "VERSION file must not be empty.")
        stale = [
            rel for rel in VERSIONED_DOCS if version not in (REPO_ROOT / rel).read_text(encoding="utf-8")
        ]
        self.assertEqual(stale, [], f"Documents missing current VERSION '{version}': {stale}")

    def test_relative_links_and_anchors(self) -> None:
        broken: list[str] = []
        for md_path in _all_maintained_markdown():
            raw = _strip_fenced_code(md_path.read_text(encoding="utf-8"))
            targets: list[str] = []
            for line in raw.splitlines():
                no_code = _strip_inline_code(line)
                targets.extend(MD_LINK_RE.findall(no_code))
                targets.extend(IMG_SRC_RE.findall(line))
            for raw_target in targets:
                if raw_target.startswith(("http://", "https://", "mailto:")):
                    continue
                target_part, _, frag = raw_target.partition("#")
                decoded_path = unquote(target_part)
                if not decoded_path:
                    resolved = md_path
                else:
                    resolved = (md_path.parent / decoded_path).resolve()
                try:
                    resolved.relative_to(REPO_ROOT.resolve())
                except ValueError:
                    broken.append(f"{md_path.relative_to(REPO_ROOT)} -> escapes repo: {raw_target}")
                    continue
                if not resolved.exists():
                    broken.append(f"{md_path.relative_to(REPO_ROOT)} -> missing target: {raw_target}")
                    continue
                if frag and resolved.suffix.lower() == ".md":
                    slugs = _heading_anchors(resolved)
                    if unquote(frag).lower() not in slugs:
                        broken.append(f"{md_path.relative_to(REPO_ROOT)} -> missing anchor '#{frag}' in {resolved.relative_to(REPO_ROOT)}")
        self.assertEqual(broken, [], "Broken links/anchors:\n" + "\n".join(broken))

    def test_media_assets_referenced(self) -> None:
        media_dir = REPO_ROOT / "docs" / "media"
        if not media_dir.is_dir():
            return
        corpus = "\n".join(p.read_text(encoding="utf-8") for p in _all_maintained_markdown())
        unreferenced = [
            f.name
            for f in sorted(media_dir.iterdir())
            if f.is_file() and f.name not in corpus
        ]
        self.assertEqual(unreferenced, [], f"Unreferenced files in docs/media/: {unreferenced}")

    def test_fenced_code_blocks_balanced(self) -> None:
        unbalanced: list[str] = []
        for md_path in _all_maintained_markdown():
            count = sum(1 for line in md_path.read_text(encoding="utf-8").splitlines() if FENCE_RE.match(line.strip()))
            if count % 2 != 0:
                unbalanced.append(f"{md_path.relative_to(REPO_ROOT)} ({count} fence lines)")
        self.assertEqual(unbalanced, [], f"Unbalanced code fences: {unbalanced}")

    def test_cli_subcommands_documented(self) -> None:
        feature_ref = (REPO_ROOT / "docs" / "feature-reference.md").read_text(encoding="utf-8")
        commands = _cli_subcommands()
        self.assertGreaterEqual(len(commands), 15)
        missing = sorted(cmd for cmd in commands if f"`{cmd}`" not in feature_ref)
        self.assertEqual(missing, [], f"CLI subcommands missing from docs/feature-reference.md: {missing}")

    def test_blueprints_documented(self) -> None:
        bp_doc = (REPO_ROOT / "docs" / "blueprint-development.md").read_text(encoding="utf-8")
        blueprints = sorted(p.name for p in (REPO_ROOT / "blueprints").glob("*.yaml"))
        self.assertGreaterEqual(len(blueprints), 1)
        missing = [name for name in blueprints if f"`{name}`" not in bp_doc]
        self.assertEqual(missing, [], f"Blueprints missing from docs/blueprint-development.md: {missing}")

    def test_capability_apps_documented(self) -> None:
        compat_doc = (REPO_ROOT / "docs" / "application-compatibility.md").read_text(encoding="utf-8")
        caps = json.loads((REPO_ROOT / "docs" / "puma_app_capabilities.json").read_text(encoding="utf-8"))
        entries = list(caps.get("applications") or []) + list(caps.get("ios_applications") or [])
        apps = sorted(str(item["id"]) for item in entries if isinstance(item, dict) and item.get("id"))
        self.assertGreaterEqual(len(apps), 20)
        missing = [app for app in apps if f"`{app}`" not in compat_doc]
        self.assertEqual(missing, [], f"Apps missing from docs/application-compatibility.md: {missing}")

    def test_root_powershell_scripts_documented(self) -> None:
        install_doc = (REPO_ROOT / "docs" / "installation-and-configuration.md").read_text(encoding="utf-8")
        dev_doc = (REPO_ROOT / "docs" / "development-and-contribution.md").read_text(encoding="utf-8")
        combined = install_doc + "\n" + dev_doc
        scripts = sorted(p.name for p in REPO_ROOT.glob("*.ps1"))
        missing = [name for name in scripts if f"`{name}`" not in combined]
        self.assertEqual(missing, [], f"PowerShell scripts missing from docs: {missing}")

    def test_no_private_paths_or_ids(self) -> None:
        hits: list[str] = []
        for md_path in _all_maintained_markdown():
            text = md_path.read_text(encoding="utf-8")
            for idx, line in enumerate(text.splitlines(), 1):
                if PRIVATE_PATH_RE.search(line) or PRIVATE_IP_RE.search(line):
                    hits.append(f"{md_path.relative_to(REPO_ROOT)}:{idx}: {line.strip()}")
        self.assertEqual(hits, [], "Private paths/IDs/LAN IPs found in docs:\n" + "\n".join(hits))


if __name__ == "__main__":
    unittest.main()
