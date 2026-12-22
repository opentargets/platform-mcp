"""What the schema is: type-graph records and their derivations."""

from dataclasses import dataclass
from typing import Protocol, cast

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
)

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
class TypeGraph:
    """Each custom type name mapped to the custom types it references.

    Every custom type in the schema is a key, holding the empty set when it
    references nothing. Edges cover output field return types, field
    argument types, input object field types, and union members.
    """

    references: dict[str, set[str]]


def build_type_graph(schema: GraphQLSchema) -> TypeGraph:
    """Build the reference graph of every custom type in *schema*."""
    references = {
        type_name: _referenced_types(graphql_type)
        for type_name, graphql_type in schema.type_map.items()
        if _is_custom_type(type_name)
    }
    return TypeGraph(references)


def reachable(graph: TypeGraph, start: str) -> set[str]:
    """Return every type reachable from *start*, exhaustively."""
    return reachable_within(graph, {start}, None)


def reachable_within(graph: TypeGraph, starts: set[str], max_depth: int | None) -> set[str]:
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


def partition_reach(graph: TypeGraph, names: list[str]) -> tuple[dict[str, set[str]], set[str]]:
    """Split each input's reachable types into input-only and shared groups.

    The first group keeps the input order and holds, per input, the types
    reachable from that input alone. The second group holds the types
    reachable from two or more inputs.
    """
    reaches = [reachable(graph, name) for name in names]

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
