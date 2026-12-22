"""The schema service: validation, orchestration, and refusal wording."""

from fastmcp.exceptions import ToolError
from graphql import GraphQLSchema

from open_targets_platform_mcp.di import Inject
from open_targets_platform_mcp.services.graphql.domain.categories import Category, expand_types, load_categories
from open_targets_platform_mcp.services.graphql.domain.type_graph import build_type_graph, partition_reach
from open_targets_platform_mcp.services.graphql.render.documents import render_schema_document, render_type_dependencies
from open_targets_platform_mcp.settings import settings


def _category_names_error(invalid: list[str], available: list[str]) -> str:
    """Return the message naming unknown categories and the available ones."""
    return f"Invalid category name(s): {', '.join(invalid)}. Available categories: {', '.join(available)}"


def _type_not_found_error(type_name: str, available: list[str]) -> str:
    """Return the message naming the unknown type plus a suggestion."""
    similar = [name for name in available if type_name.lower() in name.lower()][:5]
    if similar:
        suggestion = f" Similar types: {', '.join(similar)}"
    else:
        suggestion = f" Available types include: {', '.join(available[:10])}"
    return f"Type '{type_name}' not found in schema.{suggestion}"


class SchemaService:
    """Serve schema payloads to the schema tools from the injected schema.

    One container materializes one service per server, so composition
    happens on first resolve — the first tool call — and boot stays
    network-free.
    """

    def __init__(self, schema: GraphQLSchema = Inject()) -> None:
        """Compose graph, categories, and depth limit from the schema."""
        self._schema = schema
        self._graph = build_type_graph(schema)
        self._categories: dict[str, Category] = load_categories()
        self._max_depth: int | None = None if settings.subschema_depth == "exhaustive" else settings.subschema_depth

    async def schema_document(self, categories: list[str]) -> str:
        """Return the SDL document for the requested categories plus the guide.

        Validates the category names, renders the union of their types to
        SDL without type descriptions, and appends the common mistakes
        guide.
        """
        invalid_categories = [name for name in categories if name not in self._categories]
        if invalid_categories:
            raise ToolError(_category_names_error(invalid_categories, sorted(self._categories)))

        types: set[str] = set()
        for category_name in categories:
            types |= expand_types(self._categories[category_name], self._graph, self._max_depth)

        return render_schema_document(types, self._schema)

    async def type_dependencies(self, type_names: list[str]) -> dict[str, str]:
        """Return per-input SDL plus the SDL shared across the inputs.

        Validates every type name against the type graph, then renders each
        input's own types and the types shared by two or more inputs.
        """
        invalid_types = [name for name in type_names if name not in self._graph.references]
        if invalid_types:
            raise ToolError(_type_not_found_error(invalid_types[0], sorted(self._graph.references)))

        specific, shared = partition_reach(self._graph, type_names)
        return render_type_dependencies(specific, shared, self._schema)
