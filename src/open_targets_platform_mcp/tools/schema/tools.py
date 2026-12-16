"""Schema and type-dependency tools for the Open Targets Platform API."""

from importlib import resources

from fastmcp.tools import tool

from open_targets_platform_mcp.helper import build_description
from open_targets_platform_mcp.tools.schema.schema import build_schema_docstring, get_open_targets_graphql_schema
from open_targets_platform_mcp.tools.schema.type_graph import get_type_dependencies

_TYPE_GRAPH_DESCRIPTION = (
    resources.files("open_targets_platform_mcp.tools.schema").joinpath("type_graph_description.md").read_text(encoding="utf-8")
)

get_open_targets_graphql_schema = tool(
    name="get_open_targets_graphql_schema",
    description=build_description(get_open_targets_graphql_schema, build_schema_docstring()),
    annotations={"readOnlyHint": True},
)(get_open_targets_graphql_schema)

get_type_dependencies = tool(
    name="get_type_dependencies",
    description=build_description(get_type_dependencies, _TYPE_GRAPH_DESCRIPTION),
    annotations={"readOnlyHint": True},
)(get_type_dependencies)
