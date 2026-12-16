"""Graph, subschema, and SDL helpers for the GraphQL schema service."""

from open_targets_platform_mcp.services.graphql.helper.graph import (
    TypeGraph,
    build_type_graph,
    get_reachable_types,
    get_reachable_types_with_depth,
)
from open_targets_platform_mcp.services.graphql.helper.subschema import (
    CategorySubschema,
    CategorySubschemas,
)
from open_targets_platform_mcp.services.graphql.helper.utils import (
    load_categories,
    types_to_sdl,
)

__all__ = [
    "CategorySubschema",
    "CategorySubschemas",
    "TypeGraph",
    "build_type_graph",
    "get_reachable_types",
    "get_reachable_types_with_depth",
    "load_categories",
    "types_to_sdl",
]
