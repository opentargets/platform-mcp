# ruff: noqa: INP001
"""Tests for the DI container, the server lifespan, and executor injection."""

from __future__ import annotations

import asyncio
import json
from typing import Annotated

import pytest
from conftest import CassetteSession
from fastmcp import Client
from graphql import GraphQLSchema, build_schema
from uncalled_for.frames import frame_scope

import open_targets_platform_mcp.services.graphql.transport_service as gql_module
from open_targets_platform_mcp.create_server import create_server
from open_targets_platform_mcp.di import Container, Inject
from open_targets_platform_mcp.model.query_result import QueryResult
from open_targets_platform_mcp.services.graphql import GraphQLTransportService
from open_targets_platform_mcp.services.graphql.transport_service import (
    GraphQLSessionTransportService,
    _connect_graphql_session,
)
from open_targets_platform_mcp.settings import Settings

_TARGET_QUERY = """
query TargetQuery($ensemblId: String!) {
  target(ensemblId: $ensemblId) {
    id
    approvedSymbol
    approvedName
  }
}
"""

_META_QUERY = """
query {
  meta {
    name
    apiVersion { year month revision }
    dataVersion { year month revision }
  }
}
"""

_TINY_SCHEMA_SDL = "type Tiny { name: String }"


EXPECTED_TOOL_COUNT = 5
EXPECTED_RESOLVES = 3


# ---------------------------------------------------------------------------
# Container behaviour
# ---------------------------------------------------------------------------


async def test_container_resolve_is_stable() -> None:
    """Resolving the same key repeatedly returns the identical instance."""
    fresh = Container()
    impl = GraphQLSessionTransportService(Settings())
    fresh.bind_default(GraphQLTransportService, impl)

    assert await fresh.resolve(GraphQLTransportService) is impl
    assert await fresh.resolve(GraphQLTransportService) is impl


async def test_container_override_and_reset() -> None:
    """An override replaces the bound implementation until reset()."""
    fresh = Container()
    default = GraphQLSessionTransportService(Settings())
    fresh.bind_default(GraphQLTransportService, default)
    stub = GraphQLSessionTransportService(Settings())

    fresh.override(GraphQLTransportService, stub)
    assert await fresh.resolve(GraphQLTransportService) is stub

    fresh.reset()
    assert await fresh.resolve(GraphQLTransportService) is default


async def test_resolve_unbound_key_raises() -> None:
    """Resolving a key with no binding raises LookupError."""
    fresh = Container()

    with pytest.raises(LookupError):
        await fresh.resolve(GraphQLTransportService)


# ---------------------------------------------------------------------------
# Factory-class bindings
# ---------------------------------------------------------------------------


class _StubSource:
    """Stub dependency injected into factory-constructed classes."""


class _Widget:
    """Factory-class binding that receives an injected dependency."""

    def __init__(self, source: _StubSource = Inject()) -> None:
        """Hold the injected dependency."""
        self.source = source


class _Outer:
    """Factory-class binding whose dependency is another factory binding."""

    def __init__(self, widget: _Widget = Inject()) -> None:
        """Hold the product of the inner factory binding."""
        self.widget = widget


class _CycleA:
    """Cycle member that depends on _CycleB."""

    def __init__(self, partner: _CycleB = Inject()) -> None:
        """Hold the injected partner."""
        self.partner = partner


class _CycleB:
    """Cycle member that depends on _CycleA."""

    def __init__(self, partner: _CycleA = Inject()) -> None:
        """Hold the injected partner."""
        self.partner = partner


# This module defers annotations, so bind the factory classes' parameter
# annotations to the plain types that container construction inspects.
_Widget.__init__.__annotations__["source"] = _StubSource
_Outer.__init__.__annotations__["widget"] = _Widget
_CycleA.__init__.__annotations__["partner"] = _CycleB
_CycleB.__init__.__annotations__["partner"] = _CycleA


async def test_factory_class_materializes_once_and_is_shared() -> None:
    """A factory-class binding is constructed once, then shared.

    The constructed object receives the bound stub, and a second resolve
    returns the same constructed instance.
    """
    fresh = Container()
    stub = _StubSource()
    fresh.bind_default(_StubSource, stub)
    fresh.bind_default(_Widget, _Widget)

    first = await fresh.resolve(_Widget)
    second = await fresh.resolve(_Widget)

    assert isinstance(first, _Widget)
    assert first is second
    assert first.source is stub


async def test_async_factory_binding_is_called_once_then_cached() -> None:
    """An async factory-function binding is awaited once, then shared."""
    fresh = Container()
    calls = 0

    async def make_source() -> _StubSource:
        nonlocal calls
        calls += 1
        return _StubSource()

    fresh.bind_default(_StubSource, make_source)

    first = await fresh.resolve(_StubSource)
    second = await fresh.resolve(_StubSource)

    assert calls == 1
    assert first is second
    assert isinstance(first, _StubSource)


async def test_failed_materialization_is_not_cached_and_retries() -> None:
    """A failing factory is retried on the next resolve; success is cached."""
    fresh = Container()
    failed_once = False

    async def flaky_source() -> _StubSource:
        nonlocal failed_once
        if not failed_once:
            failed_once = True
            msg = "transient failure"
            raise ConnectionError(msg)
        return _StubSource()

    fresh.bind_default(_StubSource, flaky_source)

    with pytest.raises(ConnectionError):
        await fresh.resolve(_StubSource)

    first = await fresh.resolve(_StubSource)
    second = await fresh.resolve(_StubSource)

    assert failed_once
    assert first is second


async def test_failing_schema_factory_binding_retries_then_caches() -> None:
    """A failing async factory under the GraphQLSchema key retries.

    The production schema binding is an async factory function; a transient
    failure caches nothing, and the next resolve runs the factory again and
    shares the schema it returns.
    """
    fresh = Container()
    failed_once = False

    async def flaky_schema() -> GraphQLSchema:
        nonlocal failed_once
        if not failed_once:
            failed_once = True
            msg = "transient fetch failure"
            raise ConnectionError(msg)
        return build_schema(_TINY_SCHEMA_SDL)

    fresh.bind_default(GraphQLSchema, flaky_schema)

    with pytest.raises(ConnectionError):
        await fresh.resolve(GraphQLSchema)

    first = await fresh.resolve(GraphQLSchema)
    second = await fresh.resolve(GraphQLSchema)

    assert failed_once
    assert isinstance(first, GraphQLSchema)
    assert first is second


async def test_nested_factory_chain_resolves_to_the_innermost_binding() -> None:
    """Resolving a factory that depends on another factory constructs both."""
    fresh = Container()
    stub = _StubSource()
    fresh.bind_default(_StubSource, stub)
    fresh.bind_default(_Widget, _Widget)
    fresh.bind_default(_Outer, _Outer)

    outer = await fresh.resolve(_Outer)

    assert isinstance(outer, _Outer)
    assert isinstance(outer.widget, _Widget)
    assert outer.widget.source is stub


async def test_factory_cycle_raises_naming_the_chain() -> None:
    """Mutually dependent factory bindings fail with the cycle chain named."""
    fresh = Container()
    fresh.bind_default(_CycleA, _CycleA)
    fresh.bind_default(_CycleB, _CycleB)

    with pytest.raises(TypeError) as excinfo:
        await fresh.resolve(_CycleA)

    assert "_CycleA -> _CycleB -> _CycleA" in str(excinfo.value)


# ---------------------------------------------------------------------------
# Lifespan registration
# ---------------------------------------------------------------------------


async def test_lifespan_binds_the_transport_service(
    di_container: Container,
) -> None:
    """The server lifespan registers the transport binding.

    Resolution only, so no network activity happens: the transport opens its
    session on the first query, not when the container constructs it.
    """
    c = di_container
    async with Client(create_server(container=c, settings=Settings())):
        transport = await c.resolve(GraphQLTransportService)

        assert isinstance(transport, GraphQLSessionTransportService)


async def test_materialized_executor_is_shared_across_resolves(
    di_container: Container,
) -> None:
    """Repeated resolves of the transport key return the same transport.

    The container materializes the factory class once per container, so every
    resolve shares one transport service.
    """
    c = di_container
    async with Client(create_server(container=c, settings=Settings())):
        first = await c.resolve(GraphQLTransportService)
        second = await c.resolve(GraphQLTransportService)

        assert isinstance(first, GraphQLSessionTransportService)
        assert first is second


async def test_concurrent_resolves_materialize_the_key_once() -> None:
    """Two tasks racing to resolve one key call its factory once.

    Both tasks receive the same instance: the task that loses the race reads
    what the winner cached instead of materializing a second one.
    """
    fresh = Container()
    release = asyncio.Event()
    calls = 0

    async def slow_widget() -> _Widget:
        nonlocal calls
        calls += 1
        await release.wait()
        return _Widget(_StubSource())

    fresh.bind_default(_Widget, slow_widget)
    first = asyncio.create_task(fresh.resolve(_Widget))
    second = asyncio.create_task(fresh.resolve(_Widget))
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    release.set()

    a, b = await asyncio.gather(first, second)

    assert calls == 1
    assert a is b


# ---------------------------------------------------------------------------
# Wire schema exclusion
# ---------------------------------------------------------------------------


async def test_injected_executor_absent_from_wire_schemas_no_jq(mcp_client_no_jq: Client) -> None:
    """The wire schema hides the injected executor parameter (jq off)."""
    tools = await mcp_client_no_jq.list_tools()

    assert len(tools) == EXPECTED_TOOL_COUNT
    for tool in tools:
        properties = tool.input_schema.get("properties", {})
        assert "executor" not in properties
        assert "session" not in properties


async def test_injected_executor_absent_from_wire_schemas_jq(mcp_client_jq: Client) -> None:
    """The wire schema hides the injected executor parameter (jq on)."""
    tools = await mcp_client_jq.list_tools()

    assert len(tools) == EXPECTED_TOOL_COUNT
    for tool in tools:
        properties = tool.input_schema.get("properties", {})
        assert "executor" not in properties
        assert "session" not in properties


# ---------------------------------------------------------------------------
# Session reuse across calls
# ---------------------------------------------------------------------------


async def test_one_connect_shared_across_calls(
    cassette: list[dict[str, object]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two queries and one two-item batch connect once, resolving per call.

    The transport opens its session through the client factory; only client
    creation is faked, so the single connect and the per-call container
    resolution of the executor key are all exercised for real.
    """
    session = CassetteSession(cassette)
    connects = 0
    seen: list[Settings] = []

    class FakeClient:
        def __init__(self, settings: Settings) -> None:
            seen.append(settings)

        async def connect_async(self) -> CassetteSession:
            nonlocal connects
            connects += 1
            return session
    monkeypatch.setattr(gql_module, "_create_graphql_client", FakeClient)

    server_container = Container()
    resolves = 0
    original_resolve = server_container.resolve

    async def counting_resolve(key: type[GraphQLTransportService]) -> GraphQLTransportService:
        nonlocal resolves
        if key is GraphQLTransportService:
            resolves += 1
        return await original_resolve(key)

    monkeypatch.setattr(server_container, "resolve", counting_resolve)

    async with Client(create_server(container=server_container, settings=Settings())) as client:
        await client.call_tool("query_open_targets_graphql", {"query_string": _META_QUERY})
        await client.call_tool("query_open_targets_graphql", {"query_string": _META_QUERY})
        await client.call_tool(
            "batch_query_open_targets_graphql",
            {
                "query_string": _TARGET_QUERY,
                "variables_list": [
                    {"ensemblId": "ENSG00000139618"},
                    {"ensemblId": "ENSG00000141510"},
                ],
                "key_field": "ensemblId",
            },
        )

    assert connects == 1
    assert resolves == EXPECTED_RESOLVES
    assert len(seen) == 1


async def test_the_private_session_factory_returns_a_connected_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """The session factory connects a client and returns its session."""
    session = CassetteSession([])
    settings = Settings()
    received: list[Settings] = []

    class FakeClient:
        def __init__(self, supplied: Settings) -> None:
            received.append(supplied)

        async def connect_async(self) -> CassetteSession:
            return session

    monkeypatch.setattr(gql_module, "_create_graphql_client", FakeClient)

    connected = await _connect_graphql_session(settings)

    assert received == [settings]

    assert connected is session


# ---------------------------------------------------------------------------
# Default-form marker binding
# ---------------------------------------------------------------------------


class _RecordingExecutor:
    """GraphQL executor stub that records queries instead of calling the API."""

    def __init__(self) -> None:
        self.queries: list[str] = []

    async def execute(
        self,
        query_string: str,
        variables: dict[str, object] | None = None,  # noqa: ARG002
        jq_filter: str | None = None,  # noqa: ARG002
    ) -> QueryResult:
        self.queries.append(query_string)
        return QueryResult.create_success(data={"ok": True})


async def echo_query(query_string: str, *, executor: GraphQLTransportService = Inject()) -> str:
    """Run one query through the injected executor."""
    result = await executor.execute(query_string)
    return result.status.value


# This module defers annotations, so bind the dummy tool's executor annotation
# to the plain type that the production tool modules carry at runtime.
echo_query.__annotations__["executor"] = GraphQLTransportService


async def test_default_form_marker_resolves_the_annotated_type() -> None:
    """A default-form Inject() resolves the binding of the annotated type.

    A throwaway tool declares `executor: GraphQLTransportService = Inject()`.
    Calling it through an in-process client drives the real resolution path,
    and the container override must reach the stub.
    """
    stub = _RecordingExecutor()
    c = Container()
    c.override(GraphQLTransportService, stub)

    mcp = create_server(container=c, settings=Settings())
    mcp.tool(echo_query)

    async with Client(mcp) as client:
        result = await client.call_tool("echo_query", {"query_string": _META_QUERY})

    assert not result.is_error
    assert result.content[0].text == "success"
    assert stub.queries == [_META_QUERY]


async def test_marker_rejects_non_plain_annotation() -> None:
    """An Inject() marker on a non-plain annotation raises TypeError.

    The Annotated form keeps the keyless marker in metadata; derivation needs
    a plain type, so resolution fails with a message naming the parameter and
    the offending annotation.
    """

    async def _misused(executor: Annotated[GraphQLTransportService, Inject()]) -> None:
        """Unreachable body: resolution rejects the annotation form."""

    # Bind the real Annotated form; this module's deferred annotations would
    # otherwise store it as a string.
    _misused.__annotations__["executor"] = Annotated[GraphQLTransportService, Inject()]

    with frame_scope(_misused, {}) as frame, pytest.raises(TypeError) as excinfo:
        await frame.resolve("executor")

    message = str(excinfo.value)
    assert "parameter 'executor'" in message
    assert "requires a plain type annotation" in message


# ---------------------------------------------------------------------------
# Per-server container isolation
# ---------------------------------------------------------------------------


async def test_override_on_one_server_is_invisible_to_another() -> None:
    """Each served server resolves from its own container.

    Two servers carry different stub executors; each call must reach only
    the stub bound to its own container, proving no shared DI state exists.
    """
    first_stub = _RecordingExecutor()
    second_stub = _RecordingExecutor()

    first = Container()
    first.override(GraphQLTransportService, first_stub)
    second = Container()
    second.override(GraphQLTransportService, second_stub)

    async with Client(create_server(container=first, settings=Settings())) as client:
        await client.call_tool("query_open_targets_graphql", {"query_string": _META_QUERY})

    async with Client(create_server(container=second, settings=Settings())) as client:
        await client.call_tool("query_open_targets_graphql", {"query_string": _META_QUERY})

    assert first_stub.queries == [_META_QUERY]
    assert second_stub.queries == [_META_QUERY]


async def test_servers_never_cross_share_sessions(
    cassette: list[dict],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two servers with different cassette sessions never cross-share them.

    Each server's transport opens its own session, so each query replays only
    its own cassette; the mirrored call on the first server fails because its
    cassette lacks the target record.
    """
    meta_records = [record for record in cassette if "meta" in record["request"]["query"]]
    target_records = [
        record
        for record in cassette
        if record["request"]["variables"] in ({"ensemblId": "ENSG00000139618"}, {"ensemblId": "ENSG00000141510"})
    ]
    sessions = iter([CassetteSession(meta_records), CassetteSession(target_records)])

    async def fake_connect(_settings: Settings) -> CassetteSession:
        return next(sessions)

    monkeypatch.setattr(gql_module, "_connect_graphql_session", fake_connect)

    first = Container()
    second = Container()

    async with Client(create_server(container=first, settings=Settings())) as client:
        result = await client.call_tool("query_open_targets_graphql", {"query_string": _META_QUERY})
        assert json.loads(result.content[0].text)["status"] == "success"

        mirrored = await client.call_tool(
            "query_open_targets_graphql",
            {"query_string": _TARGET_QUERY, "variables": {"ensemblId": "ENSG00000139618"}},
        )
        assert json.loads(mirrored.content[0].text)["status"] == "error"

    async with Client(create_server(container=second, settings=Settings())) as client:
        result = await client.call_tool(
            "query_open_targets_graphql",
            {"query_string": _TARGET_QUERY, "variables": {"ensemblId": "ENSG00000139618"}},
        )
        assert json.loads(result.content[0].text)["status"] == "success"
