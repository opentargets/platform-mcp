"""The transport service: client, session, schema fetch, and query execution.

This is the only module that knows how the server reaches the Open Targets
Platform API. The service opens its own session and fetches its own schema,
each once, the first time it is needed.
"""

import asyncio
from typing import Protocol, cast

import jq
from gql import Client, GraphQLRequest
from gql.client import AsyncClientSession
from gql.transport.aiohttp import AIOHTTPTransport
from graphql import GraphQLSchema

from open_targets_platform_mcp import __dist_name__, __version__
from open_targets_platform_mcp.di import Inject
from open_targets_platform_mcp.model.exception import JqCompilationError
from open_targets_platform_mcp.model.query_result import QueryResult
from open_targets_platform_mcp.settings import Settings


class GraphQLTransportService(Protocol):
    """Execute GraphQL queries against the Open Targets Platform."""

    async def execute(
        self,
        query_string: str,
        variables: dict[str, object] | None = None,
        jq_filter: str | None = None,
    ) -> QueryResult:
        """Run one GraphQL query, optionally jq-filtered."""
        ...

    async def schema(self) -> GraphQLSchema:
        """Return the Platform's schema, fetched once per service."""
        ...


class GraphQLSessionTransportService:
    """Transport service that opens a session on first use and runs queries.

    The service keeps the session it opens and the schema it fetches; both
    load the first time a query or a schema request needs them.
    """

    def __init__(self, settings: Settings = Inject()) -> None:
        """Hold the settings the session and schema fetch need."""
        self._settings = settings
        self._session: AsyncClientSession | None = None
        self._session_lock = asyncio.Lock()
        self._schema: GraphQLSchema | None = None
        self._schema_lock = asyncio.Lock()

    async def execute(
        self,
        query_string: str,
        variables: dict[str, object] | None = None,
        jq_filter: str | None = None,
    ) -> QueryResult:
        """Run one GraphQL query over the service's session."""
        session = await self._connected()
        return await _execute_graphql_query(query_string, variables, jq_filter=jq_filter, session=session)

    async def _connected(self) -> AsyncClientSession:
        """Return the session, connecting it once however many callers ask.

        The lock makes the first connection the only connection: a caller
        that arrives while it runs waits and then reads the cached session.
        """
        session = self._session
        if session is None:
            async with self._session_lock:
                session = self._session
                if session is None:
                    session = await _connect_graphql_session(self._settings)
                    self._session = session
        return session

    async def schema(self) -> GraphQLSchema:
        """Return the schema, fetching it once however many callers ask.

        The lock makes the first fetch the only fetch: a caller that arrives
        while it runs waits and then reads the cached schema.
        """
        schema = self._schema
        if schema is None:
            async with self._schema_lock:
                schema = self._schema
                if schema is None:
                    schema = await _fetch_graphql_schema(self._settings)
                    self._schema = schema
        return schema


async def _connect_graphql_session(settings: Settings) -> AsyncClientSession:
    """Create a GraphQL client and return the session it connects with.

    The session holds the client and the client holds the transport, so
    referencing the session keeps the whole connection alive.
    """
    client = _create_graphql_client(settings)
    connected = await client.connect_async()  # pyright: ignore[reportUnknownMemberType]
    return cast("AsyncClientSession", connected)


async def _fetch_graphql_schema(settings: Settings) -> GraphQLSchema:
    """Fetch the GraphQL schema from the configured endpoint URL."""
    # Create a client with schema fetching enabled.
    client = _create_graphql_client(settings, fetch_schema_from_transport=True)

    async with client:
        # The schema is automatically fetched and stored in the client
        if not client.schema:
            error_msg = "Failed to fetch schema from the GraphQL endpoint."
            raise ValueError(error_msg)

        return client.schema


def _create_graphql_client(settings: Settings, *, fetch_schema_from_transport: bool = False) -> Client:
    user_agent = f"{__dist_name__}/{__version__}"
    if settings.http_base_url:
        user_agent += f" ({settings.http_base_url})"
    transport = AIOHTTPTransport(
        url=str(settings.api_endpoint),
        headers={
            "Content-Type": "application/json",
            "User-Agent": user_agent,
        },
        timeout=settings.api_call_timeout,
    )
    return Client(transport=transport, fetch_schema_from_transport=fetch_schema_from_transport)


class _JqResult(Protocol):
    """The values a compiled jq filter emits for one input."""

    def all(self) -> list[object]: ...


class _JqProgram(Protocol):
    """A compiled jq filter over one input value."""

    def input_value(self, value: object) -> _JqResult: ...


def _compile_jq_filter(jq_filter: str | None) -> _JqProgram | None:
    if jq_filter is None:
        return None

    try:
        return cast("_JqProgram", jq.compile(jq_filter))  # pyright: ignore[reportUnknownMemberType]
    except Exception as e:
        raise JqCompilationError(e) from e


def _apply_optional_filter(
    result: object,
    compiled_filter: _JqProgram | None,
    jq_filter: str | None,
) -> QueryResult:
    if compiled_filter:
        try:
            filtered_results = compiled_filter.input_value(result).all()
            return QueryResult.create_success(filtered_results)
        except Exception as jq_error:  # noqa: BLE001
            return QueryResult.create_warning(
                result,
                f"jq filter failed: {jq_error!s}. "
                "Tip: Use '// empty' or '// []' to handle null values. "
                f"Example: '{jq_filter} // empty'",
            )
    else:
        return QueryResult.create_success(result)


async def _execute_graphql_query(
    query_string: str,
    variables: dict[str, object] | None = None,
    jq_filter: str | None = None,
    *,
    session: AsyncClientSession,
) -> QueryResult:
    """Make a generic GraphQL API call and apply a jq filter to the result."""
    try:
        request = GraphQLRequest(query_string, variable_values=variables)
        compiled_filter = _compile_jq_filter(jq_filter)
        result = await session.execute(request)
        result = _apply_optional_filter(result, compiled_filter, jq_filter)
    except Exception as exception:
        result = QueryResult.create_error(
            str(exception),
            error_type=type(exception).__name__,
        )
    return result
