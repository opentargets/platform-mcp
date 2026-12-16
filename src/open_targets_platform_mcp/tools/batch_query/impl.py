"""Shared batch query execution for the Open Targets Platform batch tool."""

import asyncio

from fastmcp.exceptions import ToolError

from open_targets_platform_mcp.model.query_result import (
    BatchQueryResult,
    BatchQueryResultItem,
    BatchQueryStatusCounts,
    QueryResultStatus,
)
from open_targets_platform_mcp.services.graphql import GraphQLExecutor


async def _handle_single_query(
    index: int,
    query_string: str,
    variables: dict[str, object],
    key_field: str,
    jq_filter: str | None,
    semaphore: asyncio.Semaphore,
    *,
    executor: GraphQLExecutor,
) -> BatchQueryResultItem:
    async with semaphore:
        query_id = str(variables[key_field])
        result = await executor.execute(query_string, variables, jq_filter)
        if result.status in (QueryResultStatus.ERROR, QueryResultStatus.WARNING):
            result = result.model_copy(update={"variables": variables})

        return BatchQueryResultItem(index=index, id=query_id, result=result)


async def run_batch_query(
    query_string: str,
    variables_list: list[dict[str, object]],
    key_field: str,
    jq_filter: str | None = None,
    *,
    executor: GraphQLExecutor,
) -> BatchQueryResult:
    """Execute the query once per variable set and summarize the outcomes."""
    for idx, variables in enumerate(variables_list):
        if key_field not in variables:
            msg = f"Key field '{key_field}' not found in variables at index {idx}: {variables}"
            raise ToolError(msg)

    # Serialise execution; drop the semaphore once a client cache lands.
    semaphore = asyncio.Semaphore(1)
    tasks = [
        _handle_single_query(idx, query_string, variables, key_field, jq_filter, semaphore, executor=executor)
        for idx, variables in enumerate(variables_list)
    ]
    results = await asyncio.gather(*tasks)
    return BatchQueryResult(
        results=results,
        status_counts=BatchQueryStatusCounts(
            total=len(variables_list),
            successful=len([result for result in results if result.result.status == QueryResultStatus.SUCCESS]),
            failed=len([result for result in results if result.result.status == QueryResultStatus.ERROR]),
            warning=len([result for result in results if result.result.status == QueryResultStatus.WARNING]),
        ),
    )
