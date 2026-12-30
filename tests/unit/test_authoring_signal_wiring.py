"""Every ``connect(self.<method>)`` in the authoring pages must name a method that exists.

Found the hard way: a Qt button connected to a method that was never defined raised
AttributeError while the window was built, which failed the installed-app smoke test in CI.
ruff and mypy do not catch it because ``__init__`` is unannotated. This static check runs
without Qt, so it fails locally before the UI lane runs.
"""

from __future__ import annotations

import ast
from pathlib import Path

UI_DIR = Path(__file__).resolve().parents[2] / "src/drilling_intelligence/ui"
MODULES = sorted(UI_DIR.glob("*.py"))


def _defined_members(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    names.add(item.name)
        is_self_store = (
            isinstance(node, ast.Attribute)
            and isinstance(node.ctx, ast.Store)
            and isinstance(node.value, ast.Name)
            and node.value.id == "self"
        )
        if is_self_store:
            names.add(node.attr)
    return names


def _connected_self_methods(tree: ast.Module) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "connect"
            and node.args
        ):
            target = node.args[0]
            is_self_attr = (
                isinstance(target, ast.Attribute)
                and isinstance(target.value, ast.Name)
                and target.value.id == "self"
            )
            if is_self_attr:
                found.append((node.lineno, target.attr))
    return found


def test_every_connected_self_method_is_defined() -> None:
    assert MODULES, "no ui modules found"
    missing: list[tuple[str, int, str]] = []
    for path in MODULES:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        defined = _defined_members(tree)
        for line, name in _connected_self_methods(tree):
            if name not in defined:
                missing.append((path.name, line, name))
    assert missing == [], f"connect() targets with no definition: {missing}"


def test_parameter_table_handlers_are_defined() -> None:
    tree = ast.parse((UI_DIR / "authoring_pages.py").read_text(encoding="utf-8"))
    names = {
        item.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef)
        for item in node.body
        if isinstance(item, ast.FunctionDef)
    }
    for method in (
        "_on_add_parameter_clicked",
        "_on_remove_parameter_clicked",
        "_append_parameter_row",
        "_remove_parameter_rows",
    ):
        assert method in names, method
