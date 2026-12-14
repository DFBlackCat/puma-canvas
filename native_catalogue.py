"""Generate the recipient capability register from the pinned public PUMA release."""

import argparse
import ast
import json
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile

import upstream_snapshot as snapshot


VERSION = "7.1.0"
REVISION = "2692ddc896c624d12ea8f8c877948992375cb877"
TREE = "8336f526e5e216a666745e0f697bad457e2009ef"
REGISTER = Path("docs") / "puma_app_capabilities.json"
APP_TITLES = {
    "app_store": "App Store",
    "apple_maps": "Apple Maps",
    "google_camera": "Google Camera",
    "google_chrome": "Google Chrome",
    "google_maps": "Google Maps",
    "google_play_store": "Google Play Store",
    "open_camera": "Open Camera",
    "telegram_web": "Telegram Web",
    "whatsapp_business": "WhatsApp Business",
}
# Public app methods can wrap internal StateGraph actions or provide predicates.
# Framework overrides and app navigation helpers are excluded from the register.
INTERNAL_METHODS = {
    "get_route_simulator", "is_supported_version", "open_more_options", "recover_state",
}
IOS_LIMIT = "iOS execution requires macOS, Xcode and WebDriverAgent."
LEGACY_LIMIT = "WhatsApp Business uses the deprecated Android Appium implementation."


def _version(owner):
    decorator = next(
        item for item in owner.decorator_list if snapshot.terminal(item) == "supported_version"
    )
    return ast.literal_eval(decorator.args[0])


def _module(repo, path):
    return ast.parse(snapshot.git(repo, "show", f"{REVISION}:{path}"))


def _class(module, name):
    return next(node for node in module.body if isinstance(node, ast.ClassDef) and node.name == name)


def _methods(owner):
    return [node for node in owner.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]


def _action(owner, path, method, *, legacy=False):
    decorated = any(snapshot.terminal(item) == "action" for item in method.decorator_list)
    doc = ast.get_docstring(method)
    return {
        "name": method.name,
        "owner": owner.name,
        "file": path,
        "line": method.lineno,
        "stategraph_action": decorated,
        "description": doc.split("\n\n", 1)[0].replace("\n", " ")[:300] if doc else "",
        "declaration": "legacy_method" if legacy else "state_graph_action" if decorated else "public_method",
    }


def _entry(owner, path, actions):
    return {
        "source": path,
        "supported_version": _version(owner),
        "bases": [ast.unparse(base) for base in owner.bases],
        "actions": actions,
    }


def _app(stem, platform, package, owner, entry, files, *, defaults=None, legacy=False):
    executable = platform == "android" and not legacy
    app_id = f"ios_{stem}" if platform == "ios" else stem
    name = "Android Settings" if app_id == "settings" else APP_TITLES.get(stem, owner.name)
    row = {
        "id": app_id,
        "name": name,
        "platform": platform,
        "package": package,
        "upstream_support": {"ref": REVISION, "entrypoints": {owner.name: entry}, "files": files},
        "support_status": ["UPSTREAM_SUPPORTED"],
        "version_comparison": {
            "upstream": {
                "declared_pins": [entry["supported_version"]],
                "basis": "OS release" if app_id == "settings" or package.startswith("com.apple.") else "App version",
            },
        },
        "known_prerequisites_or_blockers": [],
        "native_capability": {
            "implementation_kind": "legacy_appium" if legacy else "state_graph",
            "executable_on_host": executable,
            "declared_actions": entry["actions"],
            "physical_verification": {"status": "not_verified"},
        },
    }
    if platform == "android":
        row["android_package"] = package
    else:
        row["support_status"].append("IOS_REQUIRES_MACOS")
        row["known_prerequisites_or_blockers"].append(IOS_LIMIT)
    if legacy:
        row["support_status"].append("LEGACY_INVENTORY_ONLY")
        row["known_prerequisites_or_blockers"].append(LEGACY_LIMIT)
    if defaults is not None:
        row["native_session_defaults"] = defaults
    return row


def _state_graph_entry(owner, path, declared_names):
    actions = [
        _action(owner, path, method)
        for method in _methods(owner)
        if method.name in declared_names
        or (not method.name.startswith("_") and method.name not in INTERNAL_METHODS)
    ]
    return _entry(owner, path, actions)


def _telegram(repo, files):
    path = "puma/apps/android/telegram/telegram.py"
    module = _module(repo, path)
    owner = _class(module, "Telegram")
    constructor = next(method for method in _methods(owner) if method.name == "__init__")
    flag = "telegram_web_version"
    arguments = constructor.args.args[-len(constructor.args.defaults):]
    defaults = dict(zip((argument.arg for argument in arguments), constructor.args.defaults))
    selector = next(node.value for node in constructor.body if isinstance(node, ast.Assign)
                    and any(isinstance(target, ast.Name) and target.id == "package" for target in node.targets))
    binding = next(node for node in ast.walk(constructor) if isinstance(node, ast.Call)
                   and isinstance(node.func, ast.Attribute) and node.func.attr == "__init__"
                   and isinstance(node.func.value, ast.Name) and node.func.value.id == "StateGraph")
    if (ast.literal_eval(defaults[flag]) is not False or not isinstance(selector, ast.IfExp)
            or not isinstance(selector.test, ast.Name) or selector.test.id != flag
            or not isinstance(binding.args[2], ast.Name) or binding.args[2].id != "package"):
        raise snapshot.CheckError("The pinned Telegram package selection could not be established.")
    constants = {
        target.id: statement.value for statement in module.body if isinstance(statement, ast.Assign)
        for target in statement.targets if isinstance(target, ast.Name)
    }
    primary, web = (ast.literal_eval(constants[node.id]) for node in (selector.orelse, selector.body))
    if (primary, web) != ("org.telegram.messenger", "org.telegram.messenger.web"):
        raise snapshot.CheckError("The pinned Telegram package identities could not be established.")
    decorated = {method.name for method in _methods(owner)
                 if any(snapshot.terminal(item) == "action" for item in method.decorator_list)}
    entry = _state_graph_entry(owner, path, decorated)
    return [
        _app("telegram", "android", primary, owner, entry, files, defaults={flag: False}),
        _app("telegram_web", "android", web, owner, entry, files, defaults={flag: True}),
    ]


def _whatsapp_business(repo, files):
    folder = "puma/apps/android/whatsapp_business"
    path = f"{folder}/whatsapp_business.py"
    inherited_path = f"{folder}/whatsapp_common.py"
    owner = _class(_module(repo, path), "WhatsappBusinessActions")
    inherited = _class(_module(repo, inherited_path), "WhatsAppCommon")
    constructor = next(method for method in _methods(owner) if method.name == "__init__")
    initializer = next(node for node in ast.walk(constructor) if isinstance(node, ast.Call)
                       and snapshot.terminal(node) == "__init__")
    package = ast.literal_eval(initializer.args[2])
    if package != "com.whatsapp.w4b" or inherited.name not in [snapshot.terminal(base) for base in owner.bases]:
        raise snapshot.CheckError("The pinned WhatsApp Business implementation could not be established.")
    direct = {method.name: _action(owner, path, method, legacy=True)
              for method in _methods(owner) if not method.name.startswith("_")}
    actions = [
        _action(inherited, inherited_path, method, legacy=True)
        for method in _methods(inherited)
        if method.name not in direct and not method.name.startswith("_")
        and any(snapshot.terminal(item) == "log_action" for item in method.decorator_list)
        and not any(snapshot.terminal(item) == "abstractmethod" for item in method.decorator_list)
    ]
    entry = _entry(owner, path, sorted([*direct.values(), *actions], key=lambda action: action["name"]))
    return _app("whatsapp_business", "android", package, owner, entry, files, legacy=True)


def _release_source(repo):
    """Verify the Git objects used for generation independently of checkout state."""
    if snapshot.git(repo, "rev-parse", f"{REVISION}^{{tree}}").decode().strip() != TREE:
        raise snapshot.CheckError("The PUMA release tree does not match the pinned public source.")
    module = _module(repo, "puma/version.py")
    version = next(node.value for node in module.body if isinstance(node, ast.Assign)
                   and any(isinstance(target, ast.Name) and target.id == "version" for target in node.targets))
    if ast.literal_eval(version) != VERSION:
        raise snapshot.CheckError("The PUMA source does not declare the pinned release version.")


def build_register(recipient_root):
    """Derive the deterministic register from the recipient's pinned PUMA Git objects."""
    root = Path(recipient_root)
    repo = root / "puma"
    _release_source(repo)
    scanned = snapshot.scan_tree(repo, REVISION)
    expected_exceptions = {"puma/apps/android/telegram", "puma/apps/android/whatsapp_business"}
    if set(scanned["unresolved"]) != expected_exceptions:
        raise snapshot.CheckError("The pinned release contains unexpected unresolved integrations.")
    upstream_paths = snapshot.git(repo, "ls-tree", "-r", "--name-only", REVISION, "--",
                                  snapshot.APP_ROOT).decode().splitlines()
    def family_files(folder):
        return [name for name in upstream_paths if name.startswith(f"{folder}/")]

    rows = []
    for identity, candidates in scanned["apps"].items():
        platform, package = identity.split(":", 1)
        for candidate in candidates:
            path = candidate["source"]
            folder = candidate["scope"]
            stem = PurePosixPath(folder).name
            owner = _class(_module(repo, path), candidate["label"])
            entry = _state_graph_entry(owner, path, candidate["actions"])
            rows.append(_app(stem, platform, package, owner, entry, family_files(folder)))
    rows.extend(_telegram(repo, family_files("puma/apps/android/telegram")))
    rows.append(_whatsapp_business(repo, family_files("puma/apps/android/whatsapp_business")))
    if len({row["id"] for row in rows}) != len(rows):
        raise snapshot.CheckError("The pinned release produced duplicate application IDs.")
    rows.sort(key=lambda row: row["id"])
    return {
        "schema_version": 1,
        "native_distribution": {"version": VERSION, "revision": REVISION, "tree": TREE,
                                "repository": snapshot.UPSTREAM},
        "applications": [row for row in rows if row["platform"] == "android"],
        "ios_applications": [row for row in rows if row["platform"] == "ios"],
    }


def generate_register(recipient_root):
    """Publish the generated register in a separate recipient installation."""
    data = build_register(recipient_root)
    path = Path(recipient_root) / REGISTER
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=path.parent,
                                delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recipient_root", type=Path)
    args = parser.parse_args()
    try:
        print(generate_register(args.recipient_root))
    except snapshot.CheckError as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
