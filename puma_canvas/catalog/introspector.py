"""Inspect approved provider source without importing or evaluating it."""
import ast


def find_method(owner, name):
    """The existing runner uses synchronous methods only."""
    return next((node for node in owner.body if isinstance(node, ast.FunctionDef) and node.name == name), None)


def describe_method(method):
    documentation = ast.get_docstring(method) or ""
    return {
        "description": documentation.split("\n\n", 1)[0].replace("\n", " ")[:300],
        "docstring": documentation,
        "return_type": ast.unparse(method.returns) if method.returns else "unknown",
        "stategraph_action": any(_basename(d) == "action" for d in method.decorator_list),
    }


def _basename(node):
    if isinstance(node, ast.Call):
        node = node.func
    return getattr(node, "id", None) or getattr(node, "attr", None)
