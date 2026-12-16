"""Executor interface for the GraphQL capability consumed by tools."""

from typing import Protocol

from open_targets_platform_mcp.model.query_result import QueryResult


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
