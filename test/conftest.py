"""Shared pytest fixtures and the cassette-based gql session mock."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from graphql import GraphQLSchema, build_schema

from open_targets_platform_mcp.di import Container
from open_targets_platform_mcp.services.graphql.transport_service import (
    GraphQLTransportService,
    _execute_graphql_query,
)

if TYPE_CHECKING:
    from gql.client import AsyncClientSession

    from open_targets_platform_mcp.model.query_result import QueryResult

# ---------------------------------------------------------------------------
# --live flag
# ---------------------------------------------------------------------------


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--live",
        action="store_true",
        default=False,
        help="Run tests against the real GraphQL API instead of the cassette.",
    )


@pytest.fixture(scope="session")
def live(request: pytest.FixtureRequest) -> bool:
    return bool(request.config.getoption("--live"))


# ---------------------------------------------------------------------------
# Fixture file paths
# ---------------------------------------------------------------------------
FIXTURES_DIR = Path(__file__).parent / "fixtures" / "generated"
CASSETTE_PATH = FIXTURES_DIR / "graphql_cassette.json"
SCHEMA_SDL_PATH = FIXTURES_DIR / "schema.graphql"


# ---------------------------------------------------------------------------
# Cassette helpers
# ---------------------------------------------------------------------------


def _normalize(query: str) -> str:
    return re.sub(r"\s+", " ", query.strip())


def _load_cassette() -> list[dict]:
    with CASSETTE_PATH.open() as f:
        return json.load(f)["records"]


def _cassette_lookup(cassette: list[dict], query: str, variables: dict | None) -> dict:
    """Return the recorded response for the given query + variables pair.

    Raises KeyError if no matching entry is found.
    """
    norm = _normalize(query)
    for entry in cassette:
        if _normalize(entry["request"]["query"]) == norm and entry["request"]["variables"] == variables:
            return entry["response"]
    raise KeyError(
        f"No cassette entry for query={norm!r} variables={variables!r}",
    )


# ---------------------------------------------------------------------------
# Low-level gql session mock
# ---------------------------------------------------------------------------


class CassetteSession:
    """Async mock that replays responses from the cassette JSON file."""

    def __init__(self, cassette: list[dict]) -> None:
        self._cassette = cassette

    async def close(self) -> None:
        """Mirror AsyncClientSession.close so shutdown paths can call it."""

    async def execute(self, request: Any) -> dict:  # noqa: ANN401
        from gql import GraphQLRequest
        from gql.transport.exceptions import TransportQueryError
        from graphql import print_ast

        if isinstance(request, GraphQLRequest):
            query_str = print_ast(request.document)
            variables = request.variable_values or None
        else:
            query_str = str(request)
            variables = None

        response = _cassette_lookup(self._cassette, query_str, variables)
        if "_error" in response:
            import gql.transport.exceptions as _gql_exc

            exc_cls = getattr(_gql_exc, response.get("_error_type", ""), TransportQueryError)
            if not (isinstance(exc_cls, type) and issubclass(exc_cls, Exception)):
                exc_cls = TransportQueryError
            raise exc_cls(response["_error"])
        return response


# ---------------------------------------------------------------------------
# Pytest fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def cassette() -> list[dict]:
    return _load_cassette()


@pytest.fixture
def graphql_schema():
    """Return a real GraphQLSchema object built from the captured SDL."""
    sdl = SCHEMA_SDL_PATH.read_text(encoding="utf-8")
    return build_schema(sdl)


@pytest.fixture
def di_container() -> Container:
    """Return a fresh container for the server instance under test."""
    return Container()


@pytest.fixture
def mock_gql_session(live, cassette):
    """Return a cassette-backed session, or None in live mode.

    When --live is passed the real session is used.
    """
    if live:
        yield None
        return

    yield CassetteSession(cassette)


class FixtureGraphQLTransportService:
    """Transport service backed by the cassette session and a captured schema.

    Queries run over the cassette; the schema is the captured SDL, so the
    suite never fetches one.
    """

    def __init__(self, session: AsyncClientSession, schema: GraphQLSchema) -> None:
        self._session = session
        self._captured = schema

    async def execute(
        self,
        query_string: str,
        variables: dict[str, object] | None = None,
        jq_filter: str | None = None,
    ) -> QueryResult:
        return await _execute_graphql_query(query_string, variables, jq_filter=jq_filter, session=self._session)

    async def schema(self) -> GraphQLSchema:
        return self._captured


@pytest.fixture
def mock_schema_resource(
    live,
    graphql_schema: GraphQLSchema,
    di_container: Container,
    mock_gql_session,
) -> GraphQLSchema | None:
    """Override the transport service with one serving the captured schema.

    The schema is not a container key: the schema service asks the transport
    for it. The override replaces the transport with a cassette-backed one
    holding the captured SDL, so nothing is fetched.
    When --live is passed the override is skipped so the production binding
    fetches from the real API on first use.
    """
    if live:
        return None

    di_container.override(GraphQLTransportService, FixtureGraphQLTransportService(mock_gql_session, graphql_schema))
    return graphql_schema


@pytest.fixture
async def mcp_client_no_jq(mock_gql_session, mock_schema_resource, di_container: Container):
    """Open an in-process fastmcp Client with all mocks active.

    Depends on both mock_gql_session and mock_schema_resource so that all
    tool categories work correctly. In live mode both mocks are no-ops.
    """
    from fastmcp import Client

    from open_targets_platform_mcp.create_server import create_server
    from open_targets_platform_mcp.settings import Settings

    server = create_server(container=di_container, settings=Settings())
    async with Client(server) as client:
        yield client


@pytest.fixture
async def mcp_client_jq(mock_gql_session, mock_schema_resource, di_container: Container):
    """Like mcp_client but with jq_enabled=True.

    Used to test jq-specific tool behaviour through the MCP protocol.
    """
    from fastmcp import Client

    from open_targets_platform_mcp.create_server import create_server
    from open_targets_platform_mcp.settings import Settings

    server = create_server(container=di_container, settings=Settings(jq_enabled=True))
    async with Client(server) as client:
        yield client
