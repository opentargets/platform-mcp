"""Tool for fetching the Open Targets Platform GraphQL schema document."""

from importlib import resources
from typing import Annotated

from fastmcp.tools import tool
from pydantic import Field

from open_targets_platform_mcp.di import Inject
from open_targets_platform_mcp.services.graphql import GraphQLSchemaService
from open_targets_platform_mcp.tools.render import build_description

_DESCRIPTIONS = resources.files("open_targets_platform_mcp.tools.schema")


async def get_open_targets_graphql_schema(
    categories: Annotated[
        list[str],
        Field(
            description="List of category names to filter the schema. "
            "Returns only types relevant to the specified categories.",
            min_length=1,
            examples=[["drug-mechanisms"], ["target-safety", "drug-safety"]],
        ),
    ],
    *,
    service: GraphQLSchemaService = Inject(),
) -> Annotated[
    str,
    "The schema text in SDL (Schema Definition Language) format.",
]:
    """Retrieve the Open Targets Platform GraphQL schema by category."""
    return await service.schema_document(categories)


def _description() -> str:
    """Return the description prefix followed by the category catalog."""
    prefix = _DESCRIPTIONS.joinpath("description_prefix.md").read_text(encoding="utf-8")
    categories = "\n".join(
        f"  - {name}: {description}" for name, description in GraphQLSchemaService.category_summaries()
    )
    return f"{prefix}\n\nAvailable categories:\n{categories}\n"


get_open_targets_graphql_schema = tool(
    name="get_open_targets_graphql_schema",
    description=build_description(get_open_targets_graphql_schema, _description()),
    annotations={"readOnlyHint": True},
)(get_open_targets_graphql_schema)
