"""Tool for executing GraphQL queries against the Open Targets Platform API."""

from importlib import resources
from typing import Annotated, Any

from fastmcp.tools import tool
from fastmcp.tools.tool_transform import ArgTransformConfig, ToolTransformConfig

from open_targets_platform_mcp.di import Inject
from open_targets_platform_mcp.helper import build_description, clone_function_with_removed_parameter
from open_targets_platform_mcp.model.query_result import QueryResult
from open_targets_platform_mcp.services.graphql import GraphQLExecutor
from open_targets_platform_mcp.tools.query.impl import run_query

_DESCRIPTIONS = resources.files("open_targets_platform_mcp.tools.query")


async def query_with_jq(
    query_string: Annotated[
        str,
        "GraphQL query string starting with 'query' keyword.",
    ],
    variables: Annotated[
        dict[str, Any] | None,
        "Optional dict or JSON string with query variables.",
    ] = None,
    jq_filter: Annotated[
        str | None,
        "Optional jq filter to pre-filter the JSON response server-side. "
        "Always use null coalescing (`//`) to handle null or missing values gracefully, "
        'for example: `// empty`, `// []`, `// {}`, `// ""`, or any other sensible default.',
    ] = None,
    *,
    executor: GraphQLExecutor = Inject(),
) -> Annotated[
    QueryResult,
    "GraphQL response with data field containing targets, diseases, drugs, variants, studies or error message.",
]:
    return await run_query(query_string, variables, jq_filter, executor=executor)


_NO_JQ_DESCRIPTION = build_description(
    clone_function_with_removed_parameter(query_with_jq, "jq_filter"),
    _DESCRIPTIONS.joinpath("without_jq_description.md").read_text(encoding="utf-8"),
)

query_with_jq = tool(
    name="query_open_targets_graphql",
    description=build_description(
        query_with_jq,
        _DESCRIPTIONS.joinpath("with_jq_description.md").read_text(encoding="utf-8"),
    ),
    annotations={"readOnlyHint": True},
)(query_with_jq)

NO_JQ_TRANSFORM = ToolTransformConfig(
    description=_NO_JQ_DESCRIPTION,
    arguments={"jq_filter": ArgTransformConfig(hide=True)},
)
