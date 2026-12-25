# ruff: noqa: INP001
"""Tests for the GraphQLSchemaService and its container wiring."""

from __future__ import annotations

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from graphql import GraphQLSchema, build_schema

from open_targets_platform_mcp.create_server import create_server
from open_targets_platform_mcp.di import Container
from open_targets_platform_mcp.model.query_result import QueryResult
from open_targets_platform_mcp.services.graphql import GraphQLSchemaService, GraphQLTransportService
from open_targets_platform_mcp.settings import Settings

_TINY_SDL = "type Tiny { name: String }"
_SHALLOW_DEPTH = 1
_DEEP_DEPTH = 3
_NO_QUERIES = "schema tests never execute queries"


class _StubTransport:
    """Transport double: serves a fixed schema, runs no queries."""

    def __init__(self, schema: GraphQLSchema) -> None:
        self._schema = schema

    async def execute(self, *_args: object, **_kwargs: object) -> QueryResult:
        raise AssertionError(_NO_QUERIES)

    async def schema(self) -> GraphQLSchema:
        return self._schema


async def test_lifespan_registers_the_service_and_defers_materialization(
    mock_schema_resource: GraphQLSchema | None,
    di_container: Container,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The server lifespan registers the service and resolves nothing at boot.

    Entering the client only binds the keys: no key resolves at boot, so the
    schema is not fetched until the first tool call. With the mocked
    transport the resolve still composes nothing; in live mode it would
    reach the network, so boot laziness is the whole assertion there.
    """
    c = di_container
    resolved_keys: list[type[object]] = []
    original_resolve = c.resolve

    async def recording_resolve(key: type[object]) -> object:
        value = await original_resolve(key)
        resolved_keys.append(key)
        return value

    monkeypatch.setattr(c, "resolve", recording_resolve)

    async with Client(create_server(container=c, settings=Settings())):
        assert resolved_keys == []

        if mock_schema_resource is not None:
            service = await c.resolve(GraphQLSchemaService)
            assert isinstance(service, GraphQLSchemaService)
            assert service._schema is None


async def test_servers_never_cross_share_schemas(graphql_schema: GraphQLSchema) -> None:
    """Two servers with different schemas never share them.

    Each container materializes its own service around its own schema
    instance, so the type that exists only in the first server's schema is
    unknown to the second server's service.
    """
    tiny_schema = build_schema(_TINY_SDL)

    first = Container()
    first.override(GraphQLTransportService, _StubTransport(graphql_schema))
    second = Container()
    second.override(GraphQLTransportService, _StubTransport(tiny_schema))

    async with Client(create_server(container=first, settings=Settings())) as client:
        result = await client.call_tool("get_type_dependencies", {"type_names": ["Target"]})
        assert not result.is_error

    async with Client(create_server(container=second, settings=Settings())) as client:
        with pytest.raises(ToolError):
            await client.call_tool("get_type_dependencies", {"type_names": ["Target"]})

    first_service = await first.resolve(GraphQLSchemaService)
    second_service = await second.resolve(GraphQLSchemaService)

    assert first_service is not second_service
    assert first_service._schema is graphql_schema
    assert second_service._schema is tiny_schema


async def test_each_container_serves_its_own_settings(graphql_schema: GraphQLSchema) -> None:
    """The depth limit comes from the container's settings, not process state.

    Two containers bound to different settings materialize services with
    different limits, which is the point of injecting configuration.
    """
    shallow = Container()
    deep = Container()
    for container, depth in ((shallow, _SHALLOW_DEPTH), (deep, _DEEP_DEPTH)):
        container.bind_default(GraphQLTransportService, _StubTransport(graphql_schema))
        container.bind_default(Settings, Settings(subschema_depth=depth))
        container.bind_default(GraphQLSchemaService, GraphQLSchemaService)

    shallow_service = await shallow.resolve(GraphQLSchemaService)
    deep_service = await deep.resolve(GraphQLSchemaService)

    assert shallow_service._max_depth == _SHALLOW_DEPTH
    assert deep_service._max_depth == _DEEP_DEPTH


async def test_lifespan_binds_the_settings_it_was_built_from(di_container: Container) -> None:
    """The composition root binds the settings the server was built from.

    Services resolve the settings record the server received, so every
    service in one server reads the same settings.
    """
    settings = Settings(subschema_depth=_DEEP_DEPTH)

    async with Client(create_server(container=di_container, settings=settings)):
        bound = await di_container.resolve(Settings)

    assert bound == settings


async def test_repeated_schema_tool_calls_share_one_service_and_schema(graphql_schema: GraphQLSchema) -> None:
    """N schema-tool calls see one consistent schema from one service.

    The container hands out one service instance, so every later resolve and
    every tool call reuses the schema that service was built with.
    """
    c = Container()
    c.override(GraphQLTransportService, _StubTransport(graphql_schema))

    async with Client(create_server(container=c, settings=Settings())) as client:
        for _ in range(3):
            result = await client.call_tool(
                "get_open_targets_graphql_schema",
                {"categories": ["clinical-genetics"]},
            )
            assert not result.is_error
        first = await c.resolve(GraphQLSchemaService)
        second = await c.resolve(GraphQLSchemaService)

    assert first is second
    assert first._schema is graphql_schema
    assert second._schema is graphql_schema


async def test_tool_calls_observe_identical_composed_artifacts(graphql_schema: GraphQLSchema) -> None:
    """N schema-tool calls see one service holding the same composed graph.

    Construction composes the type graph once; later tool calls read that
    same instance rather than recomposing it.
    """
    c = Container()
    c.override(GraphQLTransportService, _StubTransport(graphql_schema))

    calls = [
        ("get_open_targets_graphql_schema", {"categories": ["clinical-genetics"]}),
        ("get_type_dependencies", {"type_names": ["Target"]}),
    ]

    async with Client(create_server(container=c, settings=Settings())) as client:
        for tool_name, arguments in calls:
            result = await client.call_tool(tool_name, arguments)
            assert not result.is_error
        service = await c.resolve(GraphQLSchemaService)
        graph = service._graph

        for tool_name, arguments in calls:
            result = await client.call_tool(tool_name, arguments)
            assert not result.is_error

    assert (await c.resolve(GraphQLSchemaService)) is service
    assert service._graph is graph
