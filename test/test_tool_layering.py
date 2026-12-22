# ruff: noqa: INP001
"""Tool layer: one package per tool, and packages only reach the tools root."""

from __future__ import annotations

import ast
import importlib
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from fastmcp.decorators import get_fastmcp_meta

from open_targets_platform_mcp.create_server import create_server
from open_targets_platform_mcp.di import Container

if TYPE_CHECKING:
    from types import ModuleType

_TOOLS = Path(__file__).resolve().parent.parent / "src" / "open_targets_platform_mcp" / "tools"
_PACKAGE = "open_targets_platform_mcp.tools"
_ROOT = "open_targets_platform_mcp"
_STDLIB = frozenset(sys.stdlib_module_names)
# Shared, non-component modules that every tool package may import.
_TOOLS_ROOT_MODULES = frozenset({f"{_PACKAGE}.batch", f"{_PACKAGE}.render"})
_THIRD_PARTY = frozenset({"fastmcp", "pydantic"})
_TOOL_NAMES = (
    "batch_query_open_targets_graphql",
    "get_open_targets_graphql_schema",
    "get_type_dependencies",
    "query_open_targets_graphql",
    "search_entities",
)


def test_every_tool_package_holds_one_component_module() -> None:
    """Each tool package is __init__.py, tool.py, and its assets."""
    packages = sorted(path for path in _TOOLS.iterdir() if path.is_dir() and not path.name.startswith("__"))
    assert packages, "no tool packages found"

    for package in packages:
        modules = sorted(path.name for path in package.glob("*.py"))
        assert modules == ["__init__.py", "tool.py"], f"{package.name} holds {modules}"


def test_tools_root_holds_only_shared_modules() -> None:
    """Component-free code lives at the tools root; nothing else does."""
    modules = sorted(path.name for path in _TOOLS.glob("*.py"))
    assert modules == ["__init__.py", "batch.py", "render.py"], modules


def test_tool_packages_import_only_the_tools_root() -> None:
    """A tool package never imports another tool package."""
    violations: list[str] = []
    for path in sorted(_TOOLS.rglob("*.py")):
        parts = path.relative_to(_TOOLS).parts
        if len(parts) == 1:
            continue
        own_package = f"{_PACKAGE}.{parts[0]}"
        violations.extend(
            f"{path.relative_to(_TOOLS)}:{lineno}: {module}"
            for module, lineno in _imports(path)
            if not _fits(module, own_package)
        )
    assert violations == [], "tool packages reaching outside their root:\n" + "\n".join(violations)


def test_declared_tools_are_the_registered_inventory() -> None:
    """Each tool package declares exactly one named tool."""
    declared: dict[str, str] = {}
    for package in sorted(path for path in _TOOLS.iterdir() if path.is_dir() and not path.name.startswith("__")):
        module = importlib.import_module(f"{_PACKAGE}.{package.name}.tool")
        declared.update(_declared_tools(module, package.name))

    assert tuple(sorted(declared)) == _TOOL_NAMES


async def test_registered_tools_are_the_declared_inventory() -> None:
    """The composition root serves exactly the declared tool names."""
    server = create_server(container=Container())
    registered = tuple(sorted(tool.name for tool in await server.list_tools()))
    assert registered == _TOOL_NAMES


def _declared_tools(module: ModuleType, package: str) -> dict[str, str]:
    """Return the tool *module* declares, keyed by its published name."""
    found = {
        name: meta
        for name, value in vars(module).items()
        if (meta := get_fastmcp_meta(value)) is not None
    }
    assert len(found) == 1, f"{package}/tool.py declares {sorted(found)}"
    name, meta = next(iter(found.items()))
    assert meta.type == "tool", f"{package}/tool.py declares a {meta.type}"
    assert name == meta.name, f"{package}/tool.py publishes {name} as {meta.name}"
    return {meta.name: package}


def _imports(path: Path) -> list[tuple[str, int]]:
    """Return every imported module name and line number in *path*."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend((alias.name, node.lineno) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            found.append(("." * node.level + (node.module or ""), node.lineno))
    return found


def _below(module: str, prefix: str) -> bool:
    """Whether *module* is *prefix* itself or below it."""
    return module == prefix or module.startswith(f"{prefix}.")


def _fits(module: str, own_package: str) -> bool:
    """Whether *module* is reachable from a tool package."""
    if module.startswith("."):
        return False
    top_level = module.split(".")[0]
    if top_level == _ROOT:
        allowed = (
            own_package,
            f"{_ROOT}.di",
            f"{_ROOT}.model",
            f"{_ROOT}.services.graphql",
            *_TOOLS_ROOT_MODULES,
        )
        return any(_below(module, prefix) for prefix in allowed)
    return top_level in _STDLIB or top_level in _THIRD_PARTY
