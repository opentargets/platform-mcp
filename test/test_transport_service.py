# ruff: noqa: INP001
"""Tests for the transport service's lazy session and schema."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from graphql import GraphQLSchema, build_schema

import open_targets_platform_mcp.services.graphql.transport_service as transport_module
from open_targets_platform_mcp.services.graphql.transport_service import GraphQLSessionTransportService
from open_targets_platform_mcp.settings import Settings

if TYPE_CHECKING:
    import pytest

_SDL = "type Tiny { name: String }"
_QUERY = "query { meta { name } }"


async def test_concurrent_schema_calls_fetch_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two tasks asking for the schema at once trigger one fetch.

    The first task fetches while the lock is held; the second waits, then
    reads the schema the first cached instead of fetching another.
    """
    release = asyncio.Event()
    calls = 0

    async def slow_fetch(_settings: Settings) -> GraphQLSchema:
        nonlocal calls
        calls += 1
        await release.wait()
        return build_schema(_SDL)

    monkeypatch.setattr(transport_module, "_fetch_graphql_schema", slow_fetch)
    service = GraphQLSessionTransportService(settings=Settings())

    first = asyncio.create_task(service.schema())
    second = asyncio.create_task(service.schema())
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    release.set()

    schemas = await asyncio.gather(first, second)

    assert calls == 1
    assert schemas[0] is schemas[1]


async def test_concurrent_queries_connect_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two tasks running their first query connect the session once."""
    release = asyncio.Event()
    calls = 0

    class _Session:
        """Session double that answers every query with a fixed payload."""

        async def execute(self, _request: object) -> dict[str, object]:
            return {"meta": {"name": "Open Targets"}}

    async def slow_connect(_settings: Settings) -> _Session:
        nonlocal calls
        calls += 1
        await release.wait()
        return _Session()

    monkeypatch.setattr(transport_module, "_connect_graphql_session", slow_connect)
    service = GraphQLSessionTransportService(settings=Settings())

    first = asyncio.create_task(service.execute(_QUERY))
    second = asyncio.create_task(service.execute(_QUERY))
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    release.set()

    results = await asyncio.gather(first, second)

    assert calls == 1
    assert [result.status.value for result in results] == ["success", "success"]
