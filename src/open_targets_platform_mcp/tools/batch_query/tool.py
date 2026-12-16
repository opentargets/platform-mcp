"""Batch query execution tool for Open Targets Platform GraphQL API."""

from importlib import resources
from typing import Annotated, Any

from fastmcp.tools import tool
from fastmcp.tools.tool_transform import ArgTransformConfig, ToolTransformConfig

from open_targets_platform_mcp.di import Inject
from open_targets_platform_mcp.helper import build_description, clone_function_with_removed_parameter
from open_targets_platform_mcp.model.query_result import BatchQueryResult
from open_targets_platform_mcp.services.graphql import GraphQLExecutor
from open_targets_platform_mcp.tools.batch_query.impl import run_batch_query

_DESCRIPTIONS = resources.files("open_targets_platform_mcp.tools.batch_query")


async def batch_query_with_jq(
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
    executor: GraphQLExecutor = Inject(),
) -> Annotated[
    BatchQueryResult,
    "Results keyed by the specified field value, with execution summary.",
]:
    return await run_batch_query(query_string, variables_list, key_field, jq_filter, executor=executor)


_NO_JQ_DESCRIPTION = build_description(
    clone_function_with_removed_parameter(batch_query_with_jq, "jq_filter"),
    _DESCRIPTIONS.joinpath("without_jq_description.md").read_text(encoding="utf-8"),
)

batch_query_with_jq = tool(
    name="batch_query_open_targets_graphql",
    description=build_description(
        batch_query_with_jq,
        _DESCRIPTIONS.joinpath("with_jq_description.md").read_text(encoding="utf-8"),
    ),
    annotations={"readOnlyHint": True},
)(batch_query_with_jq)

NO_JQ_TRANSFORM = ToolTransformConfig(
    description=_NO_JQ_DESCRIPTION,
    arguments={"jq_filter": ArgTransformConfig(hide=True)},
)
