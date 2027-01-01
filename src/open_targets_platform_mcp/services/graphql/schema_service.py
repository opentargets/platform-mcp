"""The schema service: type graph, category seeds, rendering, and refusals.

Everything here answers one question — what does this schema contain — so the
service owns the derivations it answers with. The schema itself comes from the
transport service on first use, which keeps boot network-free and lets the
derivations be tested against a hand-built schema.
"""

import asyncio
import json
from copy import copy
from dataclasses import dataclass
from importlib import resources
from typing import Protocol, cast

from fastmcp.exceptions import ToolError
from graphql import (
    GraphQLFieldMap,
    GraphQLInputFieldMap,
    GraphQLInputObjectType,
    GraphQLInterfaceType,
    GraphQLNamedType,
    GraphQLObjectType,
    GraphQLSchema,
    GraphQLType,
    GraphQLUnionType,
    get_named_type,
    print_type,
)

from open_targets_platform_mcp.di import Inject
from open_targets_platform_mcp.services.graphql.transport_service import GraphQLTransportService
from open_targets_platform_mcp.settings import Settings

# Built-in scalar types to filter out
_BUILTIN_SCALARS = {"String", "Int", "Float", "Boolean", "ID"}


class _TypeReference(Protocol):
    """Structural view of GraphQL definitions that carry a type reference.

    graphql-core declares the ``type`` attribute of ``GraphQLField``,
    ``GraphQLArgument``, and ``GraphQLInputField`` through unions that
    embed the bare generic ``GraphQLWrappingType``; pyright cannot bind
    that slice, so direct reads come back partially unknown. Casting
    through this Protocol restores the precise ``GraphQLType`` shape.
    Drop the casts once upstream resolves those unions.
    """

    @property
    def type(self) -> GraphQLType: ...


@dataclass(frozen=True)
class _TypeGraph:
    """Each custom type name mapped to the custom types it references.

    Every custom type in the schema is a key, holding the empty set when it
    references nothing. Edges cover output field return types, field
    argument types, input object field types, and union members.
    """

    references: dict[str, set[str]]


def _build_type_graph(schema: GraphQLSchema) -> _TypeGraph:
    """Build the reference graph of every custom type in *schema*."""
    references = {
        type_name: _referenced_types(graphql_type)
        for type_name, graphql_type in schema.type_map.items()
        if _is_custom_type(type_name)
    }
    return _TypeGraph(references)


def _reachable(graph: _TypeGraph, start: str) -> set[str]:
    """Return every type reachable from *start*, exhaustively."""
    return _reachable_within(graph, {start}, None)


def _reachable_within(graph: _TypeGraph, starts: set[str], max_depth: int | None) -> set[str]:
    """Return every type reachable from *starts* in at most *max_depth* hops.

    One breadth-first traversal covers both modes: *max_depth* bounds the
    number of reference hops that count, and ``None`` traverses
    exhaustively. The start types are always included in the result.
    """
    visited: set[str] = set(starts)
    current_level: set[str] = set(starts)
    current_depth = 0

    while current_level:
        if max_depth is not None and current_depth >= max_depth:
            break

        next_level = {
            referenced
            for type_name in current_level
            for referenced in graph.references.get(type_name, set())
            if referenced not in visited
        }

        visited |= next_level
        current_level = next_level
        current_depth += 1

    return visited


def _partition_reach(graph: _TypeGraph, names: list[str]) -> tuple[dict[str, set[str]], set[str]]:
    """Split each input's reachable types into input-only and shared groups.

    The first group keeps the input order and holds, per input, the types
    reachable from that input alone. The second group holds the types
    reachable from two or more inputs.
    """
    reaches = [_reachable(graph, name) for name in names]

    counts: dict[str, int] = {}
    for reach in reaches:
        for type_name in reach:
            counts[type_name] = counts.get(type_name, 0) + 1

    shared = {type_name for type_name, count in counts.items() if count > 1}
    specific = {name: reach - shared for name, reach in zip(names, reaches, strict=True)}
    return specific, shared


def _is_custom_type(type_name: str) -> bool:
    """Check if a type name represents a custom (non-built-in) type.

    Filters out:
    - Introspection types (starting with __)
    - Built-in scalars (String, Int, Float, Boolean, ID)
    """
    return not type_name.startswith("__") and type_name not in _BUILTIN_SCALARS


def _referenced_types(graphql_type: GraphQLNamedType) -> set[str]:
    """Return the custom types *graphql_type* references.

    Enums and scalars reference nothing.
    """
    if isinstance(graphql_type, (GraphQLObjectType, GraphQLInterfaceType)):
        # Pin the field map's type: pyright does not resolve graphql-core's
        # ``fields`` cached properties. Drop the annotation once upstream
        # stubs resolve the descriptors.
        fields: GraphQLFieldMap = graphql_type.fields
        return _output_references(fields)
    if isinstance(graphql_type, GraphQLInputObjectType):
        input_fields: GraphQLInputFieldMap = graphql_type.fields
        return _input_references(input_fields)
    if isinstance(graphql_type, GraphQLUnionType):
        return {member.name for member in graphql_type.types if _is_custom_type(member.name)}
    return set()


def _output_references(fields: GraphQLFieldMap) -> set[str]:
    """Custom types an output field map references.

    Covers field return types and argument types. Argument types (e.g.
    ``Page``, ``*Search``, ``*Sort`` inputs) are included so that a
    category's types show the inputs needed to call each field, not just
    what the field returns.
    """
    references: set[str] = set()
    for field_obj in fields.values():
        references |= _named_custom_type(cast("_TypeReference", field_obj).type)
        for arg_obj in field_obj.args.values():
            references |= _named_custom_type(cast("_TypeReference", arg_obj).type)
    return references


def _input_references(fields: GraphQLInputFieldMap) -> set[str]:
    """Custom types an input field map references through its field types."""
    references: set[str] = set()
    for field_obj in fields.values():
        references |= _named_custom_type(cast("_TypeReference", field_obj).type)
    return references


def _named_custom_type(graphql_type: GraphQLType) -> set[str]:
    """Return the custom type name behind a type reference."""
    name = get_named_type(graphql_type).name
    return {name} if _is_custom_type(name) else set()


@dataclass(frozen=True)
class _Category:
    """One curated group of seed types and the description callers see."""

    name: str
    description: str
    seed_types: tuple[str, ...]


def _load_categories() -> dict[str, _Category]:
    """Read categories.json into typed records, tolerating malformed entries.

    A non-list ``types`` value becomes an empty seed tuple and a non-string
    ``description`` becomes the empty string.
    """
    raw: dict[str, object] = json.loads(
        resources.files("open_targets_platform_mcp.assets").joinpath("categories.json").read_bytes(),
    )
    return {name: _parse_category(name, entry) for name, entry in raw.items()}


def _expand_types(category: _Category, graph: _TypeGraph, max_depth: int | None) -> set[str]:
    """Return every type reachable from *category*'s seeds within *max_depth*.

    Seeds naming types the graph does not hold are dropped before the
    traversal.
    """
    seeds = {type_name for type_name in category.seed_types if type_name in graph.references}
    return _reachable_within(graph, seeds, max_depth)


def _parse_category(name: str, entry: object) -> _Category:
    """Build one category record from its raw categories.json entry."""
    if not isinstance(entry, dict):
        return _Category(name=name, description="", seed_types=())

    fields = cast("dict[str, object]", entry)
    description = fields.get("description")
    return _Category(
        name=name,
        description=description if isinstance(description, str) else "",
        seed_types=_seed_types(fields.get("types")),
    )


def _seed_types(value: object) -> tuple[str, ...]:
    """Return the string entries of a raw ``types`` value, else empty."""
    if not isinstance(value, list):
        return ()
    return tuple(type_name for type_name in cast("list[object]", value) if isinstance(type_name, str))


def _render_sdl(type_names: set[str], schema: GraphQLSchema, *, without_descriptions: bool = False) -> str:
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


def _render_schema_document(type_names: set[str], schema: GraphQLSchema) -> str:
    """Render *type_names* to SDL without descriptions and append the guide."""
    guide = (
        resources.files("open_targets_platform_mcp.assets")
        .joinpath("common_mistakes_guide.md")
        .read_text(encoding="utf-8")
    )
    return _render_sdl(type_names, schema, without_descriptions=True) + "\n" + guide


def _render_type_dependencies(
    specific: dict[str, set[str]],
    shared: set[str],
    schema: GraphQLSchema,
) -> dict[str, str]:
    """Render each input's own types to SDL, then the shared types last.

    Inputs whose reach adds nothing beyond shared types render as the empty
    string. Dict order is the wire order: input order, then ``"shared"``.
    """
    rendered = {type_name: _render_sdl(types, schema) for type_name, types in specific.items()}
    rendered["shared"] = _render_sdl(shared, schema)
    return rendered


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


class GraphQLSchemaService:
    """Serve schema payloads to the schema tools from the transport's schema.

    The schema comes from the transport service rather than from a container
    key: one service reads it, so it is asked for where it is used. One
    container materializes one service per server, so composition happens on
    the first tool call and boot stays network-free.
    """

    def __init__(self, transport: GraphQLTransportService = Inject(), settings: Settings = Inject()) -> None:
        """Hold the transport that supplies the schema, plus the depth limit."""
        self._transport = transport
        self._categories: dict[str, _Category] = _load_categories()
        self._max_depth = None if settings.subschema_depth == "exhaustive" else settings.subschema_depth
        self._artifacts: tuple[GraphQLSchema, _TypeGraph] | None = None
        self._compose_lock = asyncio.Lock()

    # Hack: the schema tool needs categories before the  # noqa: FIX004
    # server is wired and the container is ready, so no service instance
    # exists yet. Drop this when the description can be built from a resolved
    # service.
    @staticmethod
    def category_summaries() -> list[tuple[str, str]]:
        """Return each category's (name, description) pair, sorted by name."""
        categories = _load_categories()
        return [(name, categories[name].description) for name in sorted(categories)]

    async def _composed(self) -> tuple[GraphQLSchema, _TypeGraph]:
        """Return the schema and its type graph, composing them once.

        The lock makes the first composition the only composition: a caller
        that arrives while the schema is being fetched waits and then reads
        the cached pair.
        """
        artifacts = self._artifacts
        if artifacts is None:
            async with self._compose_lock:
                artifacts = self._artifacts
                if artifacts is None:
                    schema = await self._transport.schema()
                    artifacts = (schema, _build_type_graph(schema))
                    self._artifacts = artifacts
        return artifacts

    async def schema_document(self, categories: list[str]) -> str:
        """Return the SDL document for the requested categories plus the guide.

        Validates the category names, renders the union of their types to
        SDL without type descriptions, and appends the common mistakes
        guide.
        """
        schema, graph = await self._composed()
        invalid_categories = [name for name in categories if name not in self._categories]
        if invalid_categories:
            raise ToolError(_category_names_error(invalid_categories, sorted(self._categories)))

        types: set[str] = set()
        for category_name in categories:
            types |= _expand_types(self._categories[category_name], graph, self._max_depth)

        return _render_schema_document(types, schema)

    async def type_dependencies(self, type_names: list[str]) -> dict[str, str]:
        """Return per-input SDL plus the SDL shared across the inputs.

        Validates every type name against the type graph, then renders each
        input's own types and the types shared by two or more inputs.
        """
        schema, graph = await self._composed()
        invalid_types = [type_name for type_name in type_names if type_name not in graph.references]
        if invalid_types:
            raise ToolError(_type_not_found_error(invalid_types[0], sorted(graph.references)))

        specific, shared = _partition_reach(graph, type_names)
        return _render_type_dependencies(specific, shared, schema)
