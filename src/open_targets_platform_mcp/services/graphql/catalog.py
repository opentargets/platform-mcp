"""The schema service: lazy artifacts built from the injected GraphQL schema."""

from graphql import GraphQLSchema

from open_targets_platform_mcp.cache import AsyncCache
from open_targets_platform_mcp.di import Inject
from open_targets_platform_mcp.services.graphql.helper import build_type_graph, load_categories
from open_targets_platform_mcp.services.graphql.helper.graph import TypeGraph
from open_targets_platform_mcp.services.graphql.helper.subschema import (
    CategorySubschema,
    CategorySubschemas,
    build_category_subschema,
)
from open_targets_platform_mcp.settings import settings


class SchemaCatalog:
    """Lazily built schema artifacts, cached for the lifetime of one instance.

    The schema arrives already fetched through the container's materialize-once
    binding; the type graph and category subschemas are computed on first
    access and shared by every later access. One catalog instance per
    container gives each server its own artifacts.
    """

    def __init__(self, schema: GraphQLSchema = Inject()) -> None:
        """Hold the schema and wire the artifact caches to compute from it."""
        self._schema = schema

        self._type_graph_cache: AsyncCache[TypeGraph] = AsyncCache()
        self._category_subschemas_cache: AsyncCache[CategorySubschemas] = AsyncCache()

        async def type_graph_factory() -> TypeGraph:
            """Build the type graph from the catalog's schema."""
            return build_type_graph(self._schema)

        async def category_subschemas_factory() -> CategorySubschemas:
            """Build subschemas for all categories."""
            graph = await self._type_graph_cache.get()
            categories = load_categories()

            subschemas: dict[str, CategorySubschema] = {}
            depth = settings.subschema_depth

            for category_name, category_data in categories.items():
                subschemas[category_name] = build_category_subschema(
                    category_name,
                    category_data,
                    graph,
                    self._schema,
                    depth,
                )

            return CategorySubschemas(subschemas=subschemas, depth=depth)

        self._type_graph_cache.set_factory(type_graph_factory)
        self._category_subschemas_cache.set_factory(category_subschemas_factory)

    async def schema(self) -> GraphQLSchema:
        """Return the full GraphQL schema held by this catalog."""
        return self._schema

    async def type_graph(self) -> TypeGraph:
        """Return the type relationship graph, built on first access."""
        return await self._type_graph_cache.get()

    async def subschemas(self) -> CategorySubschemas:
        """Return the per-category subschemas, built on first access."""
        return await self._category_subschemas_cache.get()
