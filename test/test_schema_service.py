# ruff: noqa: INP001
"""Tests for the SchemaService and its container wiring."""

from __future__ import annotations

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from graphql import GraphQLSchema, build_schema

from open_targets_platform_mcp.create_server import create_server
from open_targets_platform_mcp.di import Container
from open_targets_platform_mcp.services.graphql import SchemaService

_TINY_SDL = "type Tiny { name: String }"


async def test_lifespan_registers_schema_and_service_and_defers_materialization(
    mock_schema_resource: GraphQLSchema | None,
    di_container: Container,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The server lifespan registers the schema and service bindings.

    Entering the client only binds the keys: no key resolves at boot, so
    nothing is fetched or constructed until the first use. With the mocked
    schema override both keys then serve the fixture schema instance; in
    live mode resolving them would reach the network, so boot laziness is
    the whole assertion there.
    """
    c = di_container
    resolved_keys: list[type[object]] = []
    original_resolve = c.resolve

    async def recording_resolve(key: type[object]) -> object:
        value = await original_resolve(key)
        resolved_keys.append(key)
        return value

    monkeypatch.setattr(c, "resolve", recording_resolve)

    async with Client(create_server(container=c)):
        assert resolved_keys == []

        if mock_schema_resource is not None:
            schema = await c.resolve(GraphQLSchema)
            assert schema is mock_schema_resource

            service = await c.resolve(SchemaService)
            assert isinstance(service, SchemaService)
            assert service._schema is mock_schema_resource


async def test_servers_never_cross_share_schemas(graphql_schema: GraphQLSchema) -> None:
    """Two servers with different schema overrides never share schemas.

    Each container materializes its own service around its own schema
    instance, so the type that exists only in the first server's schema is
    unknown to the second server's service.
    """
    tiny_schema = build_schema(_TINY_SDL)

    first = Container()
    first.override(GraphQLSchema, graphql_schema)
    second = Container()
    second.override(GraphQLSchema, tiny_schema)

    async with Client(create_server(container=first)) as client:
        result = await client.call_tool("get_type_dependencies", {"type_names": ["Target"]})
        assert not result.is_error

    async with Client(create_server(container=second)) as client:
        with pytest.raises(ToolError):
            await client.call_tool("get_type_dependencies", {"type_names": ["Target"]})

    first_service = await first.resolve(SchemaService)
    second_service = await second.resolve(SchemaService)

    assert first_service is not second_service
    assert first_service._schema is graphql_schema
    assert second_service._schema is tiny_schema


async def test_repeated_schema_tool_calls_share_one_service_and_schema(graphql_schema: GraphQLSchema) -> None:
    """N schema-tool calls see one consistent schema from one service.

    The container materializes the service once and the schema binding hands
    out the same instance every time, so every later resolve and every tool
    call reuses both.
    """
    c = Container()
    c.override(GraphQLSchema, graphql_schema)

    async with Client(create_server(container=c)) as client:
        for _ in range(3):
            result = await client.call_tool(
                "get_open_targets_graphql_schema",
                {"categories": ["clinical-genetics"]},
            )
            assert not result.is_error
        first = await c.resolve(SchemaService)
        second = await c.resolve(SchemaService)

    assert first is second
    assert first._schema is graphql_schema
    assert second._schema is graphql_schema


async def test_tool_calls_observe_identical_composed_artifacts(graphql_schema: GraphQLSchema) -> None:
    """N schema-tool calls see one service holding the same composed graph.

    Construction composes the type graph once; later tool calls read that
    same instance rather than recomposing it.
    """
    c = Container()
    c.override(GraphQLSchema, graphql_schema)

    calls = [
        ("get_open_targets_graphql_schema", {"categories": ["clinical-genetics"]}),
        ("get_type_dependencies", {"type_names": ["Target"]}),
    ]

    async with Client(create_server(container=c)) as client:
        for tool_name, arguments in calls:
            result = await client.call_tool(tool_name, arguments)
            assert not result.is_error
        service = await c.resolve(SchemaService)
        graph = service._graph

        for tool_name, arguments in calls:
            result = await client.call_tool(tool_name, arguments)
            assert not result.is_error

    assert (await c.resolve(SchemaService)) is service
    assert service._graph is graph