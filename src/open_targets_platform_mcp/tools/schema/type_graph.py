"""Type relationship graph for the OpenTargets GraphQL schema."""

from typing import Annotated

from fastmcp.exceptions import ToolError
from pydantic import Field

from open_targets_platform_mcp.di import Inject
from open_targets_platform_mcp.services.graphql import SchemaCatalog
from open_targets_platform_mcp.services.graphql.helper import (
    get_reachable_types,
    types_to_sdl,
)


def _build_type_not_found_message(type_name: str, available_types: list[str]) -> str:
    """Build a helpful error message for type not found errors."""
    similar = [t for t in available_types if type_name.lower() in t.lower()][:5]
    if similar:
        suggestion = f" Similar types: {', '.join(similar)}"
    else:
        suggestion = f" Available types include: {', '.join(available_types[:10])}"
    return f"Type '{type_name}' not found in schema.{suggestion}"


async def get_type_dependencies(
    type_names: Annotated[
        list[str],
        Field(
            description="List of GraphQL type names to start exploration from.",
            min_length=1,
            examples=[["Target", "Drug"]],
        ),
    ],
    *,
    catalog: SchemaCatalog = Inject(),
) -> Annotated[
    dict[str, str],
    "Dictionary with one key per input type: SDL for types ONLY reachable from that type and 'shared' key: "
    "SDL for types reachable from multiple input types.",
]:
    graph = await catalog.type_graph()
    available_types = sorted(graph.types.keys())

    # Validate all type names first
    invalid_types = [t for t in type_names if t not in graph.types]
    if invalid_types:
        msg = _build_type_not_found_message(invalid_types[0], available_types)
        raise ToolError(msg)

    # Get reachable types for each input type
    reachable_by_type: dict[str, set[str]] = {}
    for type_name in type_names:
        reachable_by_type[type_name] = get_reachable_types(graph, type_name)

    # Find shared types (reachable from 2+ input types)
    all_types: set[str] = set()
    for types in reachable_by_type.values():
        all_types.update(types)

    type_counts: dict[str, int] = {}
    for types in reachable_by_type.values():
        for t in types:
            type_counts[t] = type_counts.get(t, 0) + 1

    shared_types = {t for t, count in type_counts.items() if count > 1}

    # Build result dict
    result: dict[str, str] = {}

    # Add type-specific dependencies (excluding shared)
    for type_name in type_names:
        specific_types = reachable_by_type[type_name] - shared_types
        if specific_types:
            result[type_name] = types_to_sdl(specific_types, await catalog.schema())
        else:
            result[type_name] = ""

    # Add shared dependencies
    if shared_types:
        result["shared"] = types_to_sdl(shared_types, await catalog.schema())
    else:
        result["shared"] = ""

    return result
