"""Curated type categories: their asset, their records, and depth expansion."""

import json
from dataclasses import dataclass
from importlib import resources
from typing import cast

from open_targets_platform_mcp.services.graphql.domain.type_graph import TypeGraph, reachable_within


@dataclass(frozen=True)
class Category:
    """One curated group of seed types and the description callers see."""

    name: str
    description: str
    seed_types: tuple[str, ...]


def load_categories() -> dict[str, Category]:
    """Read categories.json into typed records, tolerating malformed entries.

    A non-list ``types`` value becomes an empty seed tuple and a non-string
    ``description`` becomes the empty string.
    """
    raw: dict[str, object] = json.loads(
        resources.files("open_targets_platform_mcp.assets").joinpath("categories.json").read_bytes(),
    )
    return {name: _parse_category(name, entry) for name, entry in raw.items()}


def expand_types(category: Category, graph: TypeGraph, max_depth: int | None) -> set[str]:
    """Return every type reachable from *category*'s seeds within *max_depth*.

    Seeds naming types the graph does not hold are dropped before the
    traversal.
    """
    seeds = {type_name for type_name in category.seed_types if type_name in graph.references}
    return reachable_within(graph, seeds, max_depth)


def category_summaries() -> list[tuple[str, str]]:
    """Return each category's (name, description) pair, sorted by name."""
    categories = load_categories()
    return [(name, categories[name].description) for name in sorted(categories)]


def _parse_category(name: str, entry: object) -> Category:
    """Build one category record from its raw categories.json entry."""
    if not isinstance(entry, dict):
        return Category(name=name, description="", seed_types=())

    fields = cast("dict[str, object]", entry)
    description = fields.get("description")
    return Category(
        name=name,
        description=description if isinstance(description, str) else "",
        seed_types=_seed_types(fields.get("types")),
    )


def _seed_types(value: object) -> tuple[str, ...]:
    """Return the string entries of a raw ``types`` value, else empty."""
    if not isinstance(value, list):
        return ()
    return tuple(type_name for type_name in cast("list[object]", value) if isinstance(type_name, str))
