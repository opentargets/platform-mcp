"""What a caller receives: payload text rendered from schema types."""

from copy import copy

from graphql import GraphQLNamedType, GraphQLSchema, print_type


def render_sdl(type_names: set[str], schema: GraphQLSchema, *, without_descriptions: bool = False) -> str:
    """Convert a set of type names to an SDL string.

    Args:
        type_names: Set of type names to convert
        schema: The GraphQL schema object
        without_descriptions: If True, prints type-level descriptions of a
            cloned type as absent while preserving field/argument
            descriptions. The shared schema type is never mutated.
    """
    sdl_parts: list[str] = []
    for type_name in sorted(type_names):
        graphql_type = schema.type_map.get(type_name)
        if graphql_type is None:
            continue

        printable = _clone_without_description(graphql_type) if without_descriptions else graphql_type
        sdl_parts.append(print_type(printable))

    return "\n\n".join(sdl_parts)


def _clone_without_description(graphql_type: GraphQLNamedType) -> GraphQLNamedType:
    """Return a shallow clone of *graphql_type* without its description."""
    clone = copy(graphql_type)
    clone.description = None
    return clone
