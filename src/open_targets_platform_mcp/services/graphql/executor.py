"""The GraphQL executor contract and its session-backed implementation."""

from typing import Protocol

from gql.client import AsyncClientSession

from open_targets_platform_mcp.di import Inject
from open_targets_platform_mcp.model.query_result import QueryResult
from open_targets_platform_mcp.services.graphql.transport.client import execute_graphql_query


class GraphQLExecutor(Protocol):
    """Execute GraphQL queries against the Open Targets Platform."""

    async def execute(
        self,
        query_string: str,
        variables: dict[str, object] | None = None,
        jq_filter: str | None = None,
    ) -> QueryResult:
        """Run one GraphQL query, optionally jq-filtered."""
        ...


class SessionGraphQLExecutor:
    """GraphQL executor that runs each query over an injected session."""

    def __init__(self, session: AsyncClientSession = Inject()) -> None:
        """Hold the GraphQL session that runs the queries."""
        self._session = session

    async def execute(
        self,
        query_string: str,
        variables: dict[str, object] | None = None,
        jq_filter: str | None = None,
    ) -> QueryResult:
        """Run one GraphQL query on the injected session."""
        return await execute_graphql_query(query_string, variables, jq_filter=jq_filter, session=self._session)
