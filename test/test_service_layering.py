# ruff: noqa: INP001
"""Import direction inside services/graphql, enforced mechanically."""

from __future__ import annotations

import ast
import sys
from dataclasses import dataclass
from pathlib import Path

_SERVICES = Path(__file__).resolve().parent.parent / "src" / "open_targets_platform_mcp" / "services"
_PACKAGE = "open_targets_platform_mcp.services.graphql"
_ROOT = "open_targets_platform_mcp"
_STDLIB = frozenset(sys.stdlib_module_names)


@dataclass(frozen=True)
class _Rule:
    """The import set one module or subpackage is allowed to use."""

    otp_prefixes: tuple[str, ...]
    third_party: frozenset[str]
    allow_package_root: bool = False


_RULES: dict[str, _Rule] = {
    "__init__.py": _Rule(
        otp_prefixes=(f"{_PACKAGE}.schema_service", f"{_PACKAGE}.executor", f"{_PACKAGE}.domain.categories"),
        third_party=frozenset(),
    ),
    "schema_service.py": _Rule(
        otp_prefixes=(f"{_PACKAGE}.domain", f"{_PACKAGE}.render", f"{_ROOT}.di", f"{_ROOT}.settings"),
        third_party=frozenset({"fastmcp", "graphql"}),
    ),
    "executor.py": _Rule(
        otp_prefixes=(f"{_PACKAGE}.transport", f"{_ROOT}.di", f"{_ROOT}.model"),
        third_party=frozenset({"gql", "graphql"}),
    ),
    "domain": _Rule(otp_prefixes=(f"{_PACKAGE}.domain",), third_party=frozenset({"graphql"})),
    "render": _Rule(
        otp_prefixes=(f"{_PACKAGE}.domain", f"{_PACKAGE}.render"),
        third_party=frozenset({"graphql"}),
    ),
    "transport": _Rule(
        otp_prefixes=(f"{_PACKAGE}.transport", f"{_ROOT}.settings", f"{_ROOT}.model"),
        third_party=frozenset({"gql", "jq", "graphql"}),
        allow_package_root=True,
    ),
}


def _below(module: str, prefix: str) -> bool:
    """Whether *module* is *prefix* itself or below it."""
    return module == prefix or module.startswith(f"{prefix}.")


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


def test_imports_follow_the_layer_rules() -> None:
    """Imports follow the layer arrows and tools only reach root modules."""
    violations = _layer_violations()
    assert violations == [], "imports crossing the layer rules:\n" + "\n".join(violations)

    # Converse of the headline rule: everything a tool imports from the
    # service is the public surface or a root module, never a subpackage.
    violations = _tool_violations()
    assert violations == [], "tools importing service internals:\n" + "\n".join(violations)


def _layer_violations() -> list[str]:
    """Return every import under services/graphql that breaks its layer rule."""
    package_dir = _SERVICES / "graphql"
    violations: list[str] = []
    for path in sorted(package_dir.rglob("*.py")):
        relative = path.relative_to(package_dir)
        rule = _RULES[relative.parts[0]]
        violations.extend(
            f"{relative}:{lineno}: {module}" for module, lineno in _imports(path) if not _fits(module, rule)
        )
    return violations


def _fits(module: str, rule: _Rule) -> bool:
    """Whether *module* is allowed by *rule*."""
    if module.startswith("."):
        return False
    top_level = module.split(".")[0]
    if top_level == _ROOT:
        return (module == _ROOT and rule.allow_package_root) or any(
            _below(module, prefix) for prefix in rule.otp_prefixes
        )
    return top_level in _STDLIB or top_level in rule.third_party


def _tool_violations() -> list[str]:
    """Return every tool import that reaches below the service root."""
    tools_dir = _SERVICES.parent / "tools"
    root_modules = {_PACKAGE, f"{_PACKAGE}.schema_service", f"{_PACKAGE}.executor"}
    violations: list[str] = []
    for path in sorted(tools_dir.rglob("*.py")):
        relative = path.relative_to(tools_dir.parent)
        violations.extend(
            f"{relative}:{lineno}: {module}"
            for module, lineno in _imports(path)
            if _below(module, _PACKAGE) and module not in root_modules
        )
    return violations
