"""Tool for executing GraphQL queries against the Open Targets Platform API."""

from importlib import resources
from typing import Annotated, Any

from fastmcp.tools import tool
from pydantic import Field

from open_targets_platform_mcp.di import Inject
from open_targets_platform_mcp.model.query_result import QueryResult
from open_targets_platform_mcp.services.graphql import GraphQLTransportService
from open_targets_platform_mcp.tools.render import build_description, without_parameter

_DESCRIPTIONS = resources.files("open_targets_platform_mcp.tools.query")


async def query_open_targets_graphql(
    query_string: Annotated[
        str,
        Field(
            description="GraphQL query string starting with 'query' keyword.",
            examples=[
                "query TargetQuery($ensemblId: String!) { target(ensemblId: $ensemblId) "
                "{ id approvedSymbol approvedName } }",
            ],
        ),
    ],
    variables: Annotated[
        dict[str, Any] | None,
        Field(
            description="Optional dict or JSON string with query variables.",
            examples=[{"ensemblId": "ENSG00000139618"}],
        ),
    ] = None,
    jq_filter: Annotated[
        str | None,
        Field(
            description="Optional jq filter to pre-filter the JSON response server-side. "
            "Always use null coalescing (`//`) to handle null or missing values gracefully, "
            'for example: `// empty`, `// []`, `// {}`, `// ""`, or any other sensible default.',
            examples=[".target.approvedSymbol // empty"],
        ),
    ] = None,
    *,
    executor: GraphQLTransportService = Inject(),
) -> Annotated[
    QueryResult,
    "GraphQL response with data field containing targets, diseases, drugs, variants, studies or error message.",
]:
    """Run one GraphQL query and return its data or error message."""
    return await executor.execute(query_string, variables, jq_filter)


NO_JQ_TRANSFORM = without_parameter(
    query_open_targets_graphql,
    "jq_filter",
    _DESCRIPTIONS.joinpath("without_jq_description.md").read_text(encoding="utf-8"),
)

query_open_targets_graphql = tool(
    name="query_open_targets_graphql",
    description=build_description(
        query_open_targets_graphql,
        _DESCRIPTIONS.joinpath("with_jq_description.md").read_text(encoding="utf-8"),
    ),
    annotations={"readOnlyHint": True},
)(query_open_targets_graphql)
