"""Static, read-only integration snapshots. Never import inspected source."""

import ast
import hashlib
import json
import os
from pathlib import PurePosixPath
import re
import subprocess
import tempfile
import time


UPSTREAM = "https://github.com/NetherlandsForensicInstitute/puma.git"
REF = "refs/heads/main"
OID = re.compile(r"[0-9a-f]{40}")
PACKAGE = re.compile(r"[a-zA-Z0-9_]+(?:\.[a-zA-Z0-9_-]+)+")
APP_ROOT = "puma/apps"
RUNTIME_SUFFIXES = {".py", ".json", ".xml", ".yaml", ".yml", ".txt", ".png", ".jpg", ".jpeg", ".csv"}
DEPENDENCY_FILES = {"requirements.txt", "setup.py", "setup.cfg", "pyproject.toml"}


class CheckError(ValueError):
    """The snapshot could not be analysed safely."""


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def git(repo, *args, file_transport=False, optional=False, allowed=None):
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
    options = ["-c", "credential.helper=", "-c", "protocol.allow=never", "-c", "protocol.https.allow=always"]
    if file_transport:
        options += ["-c", "protocol.file.allow=always"]
    command = ["git", *options]
    if repo is not None:
        command += ["-C", str(repo)]
    try:
        if allowed is None:
            result = subprocess.run([*command, *args], env=env, capture_output=True, timeout=20)
            output, code = result.stdout, result.returncode
        else:
            if not allowed():
                raise CheckError("Upstream checks are offline.")
            deadline = time.monotonic() + 20
            with subprocess.Popen([*command, *args], env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL) as process:
                try:
                    while allowed() and time.monotonic() < deadline:
                        try:
                            output, _ = process.communicate(timeout=0.2)
                            code = process.returncode
                            break
                        except subprocess.TimeoutExpired:
                            continue
                    else:
                        if not allowed():
                            raise CheckError("Upstream checks are offline.")
                        raise CheckError("Git is unavailable or the operation timed out.")
                finally:
                    if process.poll() is None:
                        process.kill()
                        process.communicate()
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CheckError("Git is unavailable or the operation timed out.") from error
    if code:
        if optional:
            return None
        raise CheckError("Git could not read the requested revision.")
    return output


class GitSource:
    def __init__(self, url=UPSTREAM, ref=REF, *, file_transport=False):
        self.url, self.ref, self.file_transport = url, ref, file_transport

    def revision(self, allowed=None):
        output = git(None, "ls-remote", "--exit-code", self.url, self.ref,
                     file_transport=self.file_transport, allowed=allowed).decode()
        fields = output.strip().split()
        if len(fields) != 2 or not OID.fullmatch(fields[0]) or fields[1] != self.ref:
            raise CheckError("The configured upstream ref did not return an exact commit.")
        return fields[0]

    def snapshot(self, revision, allowed):
        for attempt in range(2):
            if not allowed():
                raise CheckError("Upstream checks are offline.")
            with tempfile.TemporaryDirectory(prefix="canvas-upstream-") as scratch:
                git(scratch, "init", "--bare", "--quiet")
                if not allowed():
                    raise CheckError("Upstream checks are offline.")
                git(scratch, "fetch", "--quiet", "--no-tags", "--no-recurse-submodules",
                    "--depth=1", self.url, self.ref, file_transport=self.file_transport, allowed=allowed)
                fetched = git(scratch, "rev-parse", "FETCH_HEAD^{commit}").decode().strip()
                if fetched != revision:
                    if attempt == 0 and allowed():
                        revision = self.revision(allowed)
                        continue
                    raise CheckError("The upstream ref moved during the check. Try again.")
                return scan_tree(scratch, fetched)
        raise CheckError("Unable to capture the checked upstream revision.")


def source_files(repo, revision, folder):
    rows = git(repo, "ls-tree", "-rlz", revision, "--", folder).split(b"\0")
    files, size = {}, 0
    for row in filter(None, rows):
        metadata, raw_path = row.split(b"\t", 1)
        mode, kind, oid, length = metadata.decode().split()
        path = PurePosixPath(raw_path.decode())
        if path.suffix.lower() not in RUNTIME_SUFFIXES or path.name.lower().startswith(("readme", "license", "notice", "changelog", "contributing")):
            continue
        if kind != "blob" or mode not in {"100644", "100755"}:
            raise CheckError("An integration source path was not a regular file.")
        length = int(length)
        size += length
        if length > 2_000_000 or size > 20_000_000 or len(files) >= 800:
            raise CheckError("The integration snapshot exceeds the inspection size limit.")
        files[path.as_posix()] = git(repo, "cat-file", "blob", oid)
    return files


class StripDocumentation(ast.NodeTransformer):
    def visit(self, node):
        body = getattr(node, "body", None)
        if (isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                and body and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str)):
            node.body = body[1:]
        return super().visit(node)


def parsed(data):
    try:
        return StripDocumentation().visit(ast.parse(data))
    except (SyntaxError, ValueError, RecursionError) as error:
        raise CheckError("An integration source file could not be parsed.") from error


def text(node):
    return ast.dump(node, include_attributes=False)


def terminal(node):
    if isinstance(node, ast.Call):
        return terminal(node.func)
    return getattr(node, "id", None) or getattr(node, "attr", "")


def literal(node, constants):
    if isinstance(node, ast.Name):
        return constants.get(node.id)
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def action_contract(method, entry_class):
    decorators = [text(item) for item in method.decorator_list
                  if terminal(item) not in {"staticmethod", "classmethod"}]
    return {"signature": text(method.args), "returns": text(method.returns) if method.returns else "",
            "decorators": decorators, "binding": [
                terminal(item) for item in method.decorator_list if terminal(item) in {"staticmethod", "classmethod"}
            ], "graph_bases": [text(item) for item in entry_class.bases]}


def scan_family(files, folder, platform, package_hint=None):
    modules = {path: parsed(data) for path, data in files.items() if path.endswith(".py")}
    constants = {}
    for module in modules.values():
        for statement in module.body:
            if isinstance(statement, (ast.AnnAssign, ast.Assign)):
                targets = [statement.target] if isinstance(statement, ast.AnnAssign) else statement.targets
                for target in targets:
                    value = literal(statement.value, {})
                    if isinstance(target, ast.Name) and value and PACKAGE.fullmatch(value):
                        constants.setdefault(target.id, set()).add(value)
    constants = {key: next(iter(values)) for key, values in constants.items() if len(values) == 1}
    candidates, incomplete = [], False
    for path, module in modules.items():
        for cls in (item for item in module.body if isinstance(item, ast.ClassDef)):
            version_decorator = next((item for item in cls.decorator_list if terminal(item) == "supported_version"), None)
            methods = [item for item in cls.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))]
            actions = {method.name: action_contract(method, cls) for method in methods
                       if any(terminal(item) == "action" for item in method.decorator_list)}
            if not version_decorator and not actions:
                continue
            initializer = next((method for method in methods if method.name == "__init__"), None)
            identities = set()
            if initializer:
                for item in ast.walk(initializer):
                    if not isinstance(item, ast.Call) or terminal(item) != "__init__":
                        continue
                    values = [literal(arg, constants) for arg in item.args]
                    values += [literal(arg.value, constants) for arg in item.keywords
                               if arg.arg in {"package", "package_name", "bundle_id", "app_package"}]
                    identities.update(value for value in values if value and PACKAGE.fullmatch(value))
            package = next(iter(identities), None) if len(identities) == 1 else package_hint if not identities else None
            if not package and not identities:
                relevant = {value for key, value in constants.items()
                            if key.endswith(("_PACKAGE", "_PACKAGE_NAME", "_BUNDLE", "_BUNDLE_ID"))}
                if len(relevant) == 1:
                    package = next(iter(relevant))
            version = (literal(version_decorator.args[0], {})
                       if isinstance(version_decorator, ast.Call) and version_decorator.args else None)
            if not package or not version or not actions:
                incomplete = True
                continue
            semantic_files = {
                PurePosixPath(file).relative_to(folder).as_posix():
                    digest(text(modules[file])) if file in modules else hashlib.sha256(data).hexdigest()
                for file, data in files.items()
            }
            dependency_files = {PurePosixPath(file).relative_to(folder).as_posix(): data
                                for file, data in files.items()
                                if PurePosixPath(file).name in DEPENDENCY_FILES}
            candidates.append({"identity": f"{platform}:{package}", "label": cls.name, "scope": folder,
                               "version": version, "actions": actions, "source": path,
                               "implementation": digest(semantic_files),
                               "dependencies": parse_requirements(dependency_files)})
    return candidates, incomplete


def parse_requirements(files):
    entries, unknown = [], []
    for path, data in sorted(files.items()):
        if path.endswith("setup.py"):
            entry = parsed(data)
            found = False
            for node in ast.walk(entry):
                if isinstance(node, ast.keyword) and node.arg in {"install_requires", "extras_require", "python_requires"}:
                    try:
                        value = ast.literal_eval(node.value)
                    except (ValueError, TypeError, SyntaxError):
                        unknown.append(path + ":" + node.arg)
                    else:
                        if isinstance(value, list) and all(isinstance(item, str) for item in value):
                            value = sorted(value)
                        try:
                            json.dumps(value, sort_keys=True)
                        except (TypeError, ValueError):
                            unknown.append(path + ":" + node.arg)
                        else:
                            entries.append([path, node.arg, value])
                    found = True
            if not found:
                unknown.append(path)
        elif path.endswith("pyproject.toml"):
            import tomllib
            try:
                metadata = tomllib.loads(data.decode())
            except (ValueError, UnicodeDecodeError) as error:
                raise CheckError("An upstream dependency declaration could not be parsed.") from error
            for key, value in metadata.get("project", {}).items():
                if key in {"dependencies", "optional-dependencies", "requires-python", "dynamic"}:
                    entries.append([path, key, value])
                    if key == "dynamic" and "dependencies" in value:
                        unknown.append(path + ":dynamic dependencies")
            if "build-system" in metadata:
                entries.append([path, "build-system", metadata["build-system"]])
        else:
            lines = [re.split(r"\s+#", line.strip(), maxsplit=1)[0] for line in data.decode().splitlines()
                     if line.strip() and not line.lstrip().startswith(("#", ";"))]
            entries.extend([path, "declaration", line] for line in lines)
            if any(line.startswith(("-r ", "--requirement ", "-c ", "--constraint ")) for line in lines):
                unknown.append(path + ":included declarations")
    return {"entries": sorted(entries, key=lambda entry: json.dumps(entry, sort_keys=True)), "unknown": sorted(set(unknown))}


def scan_tree(repo, revision):
    data = source_files(repo, revision, APP_ROOT)
    groups = {}
    for path, contents in data.items():
        parts = PurePosixPath(path).parts
        if len(parts) >= 5 and parts[2] in {"android", "ios"}:
            groups.setdefault("/".join(parts[:4]), {})[path] = contents
    apps, unresolved = {}, []
    for folder, files in sorted(groups.items()):
        candidates, incomplete = scan_family(files, folder, folder.split("/")[2])
        if incomplete:
            unresolved.append(folder)
        for entry in candidates:
            apps.setdefault(entry["identity"], []).append(entry)
    dependencies = {}
    for file in sorted(DEPENDENCY_FILES):
        value = git(repo, "show", f"{revision}:{file}", optional=True)
        if value is not None:
            if len(value) > 500_000:
                raise CheckError("An upstream dependency declaration exceeds the size limit.")
            dependencies[file] = value
    shared = {path: digest(text(parsed(contents))) for path, contents in data.items()
              if path.endswith(".py") and len(PurePosixPath(path).parts) < 5}
    framework = source_files(repo, revision, "puma/state_graph")
    shared.update({path: digest(text(parsed(contents))) for path, contents in framework.items() if path.endswith(".py")})
    return {"revision": revision, "apps": apps, "unresolved": unresolved, "shared_source": digest(shared),
            "dependencies": parse_requirements(dependencies)}
