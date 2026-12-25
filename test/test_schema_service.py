# ruff: noqa: INP001
"""Tests for the GraphQLSchemaService and its container wiring."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from graphql import GraphQLSchema, build_schema
from mcp.types import TextContent

from open_targets_platform_mcp.create_server import create_server
from open_targets_platform_mcp.di import Container
from open_targets_platform_mcp.services.graphql import GraphQLSchemaService, GraphQLTransportService
from open_targets_platform_mcp.settings import Settings

if TYPE_CHECKING:
    from fastmcp.client.client import CallToolResult

    from open_targets_platform_mcp.model.query_result import QueryResult

_TINY_SDL = "type Tiny { name: String }"
_SHALLOW_DEPTH = 1
_DEEP_DEPTH = 3
_NO_QUERIES = "schema tests never execute queries"
_CATEGORY = "clinical-genetics"


class _StubTransport:
    """Transport double: serves a schema, counts fetches, runs no queries."""

    def __init__(self, schema: GraphQLSchema) -> None:
        self._schema = schema
        self.schema_calls = 0

    async def execute(self, *_args: object, **_kwargs: object) -> QueryResult:
        raise AssertionError(_NO_QUERIES)

    async def schema(self) -> GraphQLSchema:
        self.schema_calls += 1
        return self._schema


def _rendered_types(document: str) -> set[str]:
    """Return the type names a rendered schema document defines."""
    return {
        line.split()[1].rstrip("{").strip()
        for line in document.splitlines()
        if line.startswith(("type ", "input ", "enum ", "interface ", "union "))
    }


def _container_with(
    schema: GraphQLSchema,
    max_depth: int | None = None,
) -> tuple[Container, _StubTransport]:
    """Return a container holding a stub transport, plus the stub itself."""
    transport = _StubTransport(schema)
    container = Container()
    container.override(GraphQLTransportService, transport)
    container.bind_default(GraphQLSchemaService, GraphQLSchemaService)
    if max_depth is not None:
        container.override(Settings, Settings(subschema_depth=max_depth))
    return container, transport


def _text(result: CallToolResult) -> str:
    """Return the text payload of a tool result."""
    content = result.content[0]
    assert isinstance(content, TextContent)
    return content.text


async def test_lifespan_registers_the_service_and_defers_materialization(
    graphql_schema: GraphQLSchema,
) -> None:
    """The server lifespan binds the service and fetches nothing at boot.

    Entering the client only binds the keys, so the schema is not fetched
    until the first tool call; a schema tool call then fetches it once.
    """
    container, transport = _container_with(graphql_schema)

    async with Client(create_server(container=container, settings=Settings())) as client:
        assert transport.schema_calls == 0

        result = await client.call_tool(
            "get_open_targets_graphql_schema",
            {"categories": [_CATEGORY]},
        )

        assert not result.is_error
        assert transport.schema_calls == 1


async def test_servers_never_cross_share_schemas(graphql_schema: GraphQLSchema) -> None:
    """Two servers with different schemas never share them.

    Each container materializes its own service around its own schema
    instance, so the type that exists only in the first server's schema is
    unknown to the second server's service.
    """
    tiny_schema = build_schema(_TINY_SDL)

    first, _ = _container_with(graphql_schema)
    second, _ = _container_with(tiny_schema)

    async with Client(create_server(container=first, settings=Settings())) as client:
        result = await client.call_tool("get_type_dependencies", {"type_names": ["Target"]})
        assert not result.is_error

    async with Client(create_server(container=second, settings=Settings())) as client:
        with pytest.raises(ToolError):
            await client.call_tool("get_type_dependencies", {"type_names": ["Target"]})

    assert await first.resolve(GraphQLSchemaService) is not await second.resolve(GraphQLSchemaService)


async def test_each_container_serves_its_own_settings(graphql_schema: GraphQLSchema) -> None:
    """The depth limit comes from the container's settings, not process state.

    Two containers bound to different settings render the same category at
    different depths, which is the point of injecting configuration.
    """
    shallow, _ = _container_with(graphql_schema, max_depth=_SHALLOW_DEPTH)
    deep, _ = _container_with(graphql_schema, max_depth=_DEEP_DEPTH)

    shallow_types = _rendered_types(
        await (await shallow.resolve(GraphQLSchemaService)).schema_document([_CATEGORY]),
    )
    deep_types = _rendered_types(
        await (await deep.resolve(GraphQLSchemaService)).schema_document([_CATEGORY]),
    )

    assert shallow_types < deep_types


async def test_concurrent_calls_compose_the_graph_once(graphql_schema: GraphQLSchema) -> None:
    """Two calls that overlap compose the schema and graph once.

    The second caller waits for the first composition, then reads the cached
    pair instead of fetching and building its own.
    """
    release = asyncio.Event()
    calls = 0

    class BlockingTransport:
        """Transport double whose schema call blocks until released."""

        async def execute(self, *_args: object, **_kwargs: object) -> QueryResult:
            raise AssertionError(_NO_QUERIES)

        async def schema(self) -> GraphQLSchema:
            nonlocal calls
            calls += 1
            await release.wait()
            return graphql_schema

    service = GraphQLSchemaService(
        transport=BlockingTransport(),
        settings=Settings(subschema_depth=_SHALLOW_DEPTH),
    )
    first = asyncio.create_task(service.schema_document([_CATEGORY]))
    second = asyncio.create_task(service.schema_document([_CATEGORY]))
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    release.set()

    documents = await asyncio.gather(first, second)

    assert calls == 1
    assert documents[0] == documents[1]


async def test_lifespan_binds_the_settings_it_was_built_from(di_container: Container) -> None:
    """The composition root binds the settings the server was built from.

    Consumers resolve the immutable settings record the server received, so
    every service in one server reads the same configuration.
    """
    settings = Settings(subschema_depth=_DEEP_DEPTH)

    async with Client(create_server(container=di_container, settings=settings)):
        bound = await di_container.resolve(Settings)

    assert bound == settings


async def test_repeated_schema_tool_calls_fetch_the_schema_once(graphql_schema: GraphQLSchema) -> None:
    """N schema-tool calls fetch and share one schema.

    The container hands out one service instance, so every later resolve and
    every tool call reads the schema that service fetched once.
    """
    container, transport = _container_with(graphql_schema)

    async with Client(create_server(container=container, settings=Settings())) as client:
        for _ in range(3):
            result = await client.call_tool(
                "get_open_targets_graphql_schema",
                {"categories": [_CATEGORY]},
            )
            assert not result.is_error

        first = await container.resolve(GraphQLSchemaService)
        second = await container.resolve(GraphQLSchemaService)

    assert first is second
    assert transport.schema_calls == 1


async def test_tool_calls_observe_identical_composed_artifacts(graphql_schema: GraphQLSchema) -> None:
    """Two rounds of the same tool calls return identical output.

    Composition happens once, so the second round answers from the same
    composed graph instead of recomposing it.
    """
    container, transport = _container_with(graphql_schema)

    calls = [
        ("get_open_targets_graphql_schema", {"categories": [_CATEGORY]}),
        ("get_type_dependencies", {"type_names": ["Target"]}),
    ]

    async with Client(create_server(container=container, settings=Settings())) as client:
        first_round = [await client.call_tool(name, arguments) for name, arguments in calls]
        second_round = [await client.call_tool(name, arguments) for name, arguments in calls]

    assert [_text(result) for result in first_round] == [_text(result) for result in second_round]
    assert transport.schema_calls == 1
