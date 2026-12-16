"""Shared GraphQL query execution for the Open Targets Platform query tool."""

from open_targets_platform_mcp.model.query_result import QueryResult
from open_targets_platform_mcp.services.graphql import GraphQLExecutor


async def run_query(
    query_string: str,
    variables: dict[str, object] | None = None,
    jq_filter: str | None = None,
    *,
    executor: GraphQLExecutor,
) -> QueryResult:
    """Run one GraphQL query through the executor."""
    return await executor.execute(query_string, variables, jq_filter)
