"""Tool for fetching the Open Targets Platform GraphQL schema."""

from importlib import resources
from typing import Annotated

from fastmcp.exceptions import ToolError
from pydantic import Field

from open_targets_platform_mcp.di import Inject
from open_targets_platform_mcp.services.graphql import SchemaCatalog
from open_targets_platform_mcp.services.graphql.helper import load_categories, types_to_sdl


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
    catalog: SchemaCatalog = Inject(),
) -> Annotated[
    str,
    "The schema text in SDL (Schema Definition Language) format.",
]:
    """Retrieve the Open Targets Platform GraphQL schema by category."""
    # Get subschemas for requested categories
    subschemas = await catalog.subschemas()
    available_categories = sorted(subschemas.subschemas.keys())

    # Validate category names
    invalid_categories = [c for c in categories if c not in subschemas.subschemas]
    if invalid_categories:
        msg = (
            f"Invalid category name(s): {', '.join(invalid_categories)}. "
            f"Available categories: {', '.join(available_categories)}"
        )
        raise ToolError(msg)

    # Collect all types from requested categories
    all_types: set[str] = set()
    for category_name in categories:
        all_types.update(subschemas.subschemas[category_name].types)

    # Generate combined SDL
    schema_obj = await catalog.schema()
    sdl = types_to_sdl(all_types, schema_obj, strip_descriptions=True)

    # Append common mistakes guide
    common_mistakes_guide = (
        resources.files("open_targets_platform_mcp.tools.schema")
        .joinpath("common_mistakes_guide.md")
        .read_text(encoding="utf-8")
    )
    return sdl + "\n" + common_mistakes_guide


def get_categories_for_docstring() -> str:
    """Format categories for inclusion in tool docstring.

    Returns:
        Formatted string listing all categories with descriptions.
    """
    categories = load_categories()

    lines = ["Available categories:"]
    for name, data in sorted(categories.items()):
        description = data.get("description", "")
        if isinstance(description, str):
            lines.append(f"  - {name}: {description}")
        else:
            lines.append(f"  - {name}")

    return "\n".join(lines)


def build_schema_docstring() -> str:
    """Build the complete docstring for the schema tool.

    Reads the base docstring from schema_docstring.txt and appends
    the dynamically generated categories list.
    """
    base_docstring = (
        resources.files("open_targets_platform_mcp.tools.schema")
        .joinpath("schema_docstring_prefix.md")
        .read_text(encoding="utf-8")
    )
    categories = get_categories_for_docstring()
    return f"{base_docstring}\n\n{categories}\n"
