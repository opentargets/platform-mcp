"""The two payload documents: schema SDL plus guide, dependency SDL."""

from importlib import resources

from graphql import GraphQLSchema

from open_targets_platform_mcp.services.graphql.render.sdl import render_sdl


def render_schema_document(type_names: set[str], schema: GraphQLSchema) -> str:
    """Render *type_names* to SDL without descriptions and append the guide."""
    guide = (
        resources.files("open_targets_platform_mcp.assets")
        .joinpath("common_mistakes_guide.md")
        .read_text(encoding="utf-8")
    )
    return render_sdl(type_names, schema, without_descriptions=True) + "\n" + guide


def render_type_dependencies(
    specific: dict[str, set[str]],
    shared: set[str],
    schema: GraphQLSchema,
) -> dict[str, str]:
    """Render each input's own types to SDL, then the shared types last.

    Inputs whose reach adds nothing beyond shared types render as the empty
    string. Dict order is the wire order: input order, then ``"shared"``.
    """
    rendered = {type_name: render_sdl(types, schema) for type_name, types in specific.items()}
    rendered["shared"] = render_sdl(shared, schema)
    return rendered
