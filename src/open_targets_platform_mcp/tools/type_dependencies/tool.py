"""Tool for exploring the types a set of GraphQL types depends on."""

from importlib import resources
from typing import Annotated

from fastmcp.tools import tool
from pydantic import Field

from open_targets_platform_mcp.di import Inject
from open_targets_platform_mcp.services.graphql import GraphQLSchemaService
from open_targets_platform_mcp.tools.render import build_description

_DESCRIPTIONS = resources.files("open_targets_platform_mcp.tools.type_dependencies")


async def get_type_dependencies(
    type_names: Annotated[
        list[str],
        Field(
            description="List of GraphQL type names to start exploration from.",
            min_length=1,
            examples=[["Target", "Drug"]],
        ),
    ],
    *,
    service: GraphQLSchemaService = Inject(),
) -> Annotated[
    dict[str, str],
    "Dictionary with one key per input type: SDL for types ONLY reachable from that type and 'shared' key: "
    "SDL for types reachable from multiple input types.",
]:
    """Return the SDL each type owns, plus the SDL its types share."""
    return await service.type_dependencies(type_names)


get_type_dependencies = tool(
    name="get_type_dependencies",
    description=build_description(
        get_type_dependencies,
        _DESCRIPTIONS.joinpath("description.md").read_text(encoding="utf-8"),
    ),
    annotations={"readOnlyHint": True},
)(get_type_dependencies)
