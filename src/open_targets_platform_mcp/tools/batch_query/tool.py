"""Batch query execution tool for Open Targets Platform GraphQL API."""

from importlib import resources
from typing import Annotated, Any

from fastmcp.tools import tool

from open_targets_platform_mcp.di import Inject
from open_targets_platform_mcp.model.query_result import BatchQueryResult
from open_targets_platform_mcp.services.graphql import GraphQLTransportService
from open_targets_platform_mcp.tools.batch import run_batch_query
from open_targets_platform_mcp.tools.render import build_description, without_parameter

_DESCRIPTIONS = resources.files("open_targets_platform_mcp.tools.batch_query")


async def batch_query_open_targets_graphql(
    query_string: Annotated[
        str,
        "The GraphQL query string to execute for all variable sets.",
    ],
    variables_list: Annotated[
        list[dict[str, Any]],
        "List of variable dictionaries, one per query execution.",
    ],
    key_field: Annotated[
        str,
        "Variable field name to use as key in results mapping.",
    ],
    jq_filter: Annotated[
        str | None,
        "Optional jq filter applied identically and individually to all query results."
        "Always use null coalescing (`//`) to handle null or missing values gracefully, "
        'for example: `// empty`, `// []`, `// {}`, `// ""`, or any other sensible default.',
    ] = None,
    *,
    executor: GraphQLTransportService = Inject(),
) -> Annotated[
    BatchQueryResult,
    "Results keyed by the specified field value, with execution summary.",
]:
    """Run the query once per variable set and summarize the outcomes."""
    return await run_batch_query(query_string, variables_list, key_field, jq_filter, executor=executor)


NO_JQ_TRANSFORM = without_parameter(
    batch_query_open_targets_graphql,
    "jq_filter",
    _DESCRIPTIONS.joinpath("without_jq_description.md").read_text(encoding="utf-8"),
)

batch_query_open_targets_graphql = tool(
    name="batch_query_open_targets_graphql",
    description=build_description(
        batch_query_open_targets_graphql,
        _DESCRIPTIONS.joinpath("with_jq_description.md").read_text(encoding="utf-8"),
    ),
    annotations={"readOnlyHint": True},
)(batch_query_open_targets_graphql)
