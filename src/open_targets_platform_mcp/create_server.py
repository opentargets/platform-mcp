"""Server setup and configuration for Open Targets Platform MCP."""

import base64
from collections.abc import AsyncIterator, Sequence
from importlib import metadata, resources

import fastmcp
from fastmcp import FastMCP
from fastmcp.server.lifespan import Lifespan, lifespan
from fastmcp.server.middleware.timing import DetailedTimingMiddleware
from fastmcp.server.providers import LocalProvider
from fastmcp.server.transforms import ToolTransform
from mcp.types import Icon
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse

from open_targets_platform_mcp import __version__
from open_targets_platform_mcp.di import Container
from open_targets_platform_mcp.middleware import HandshakeExemptRateLimitingMiddleware
from open_targets_platform_mcp.services.graphql import (
    GraphQLSchemaService,
    GraphQLSessionTransportService,
    GraphQLTransportService,
)
from open_targets_platform_mcp.settings import Settings
from open_targets_platform_mcp.tools.batch_query.tool import NO_JQ_TRANSFORM as BATCH_NO_JQ_TRANSFORM
from open_targets_platform_mcp.tools.batch_query.tool import batch_query_open_targets_graphql
from open_targets_platform_mcp.tools.query.tool import NO_JQ_TRANSFORM as QUERY_NO_JQ_TRANSFORM
from open_targets_platform_mcp.tools.query.tool import query_open_targets_graphql
from open_targets_platform_mcp.tools.schema.tool import get_open_targets_graphql_schema
from open_targets_platform_mcp.tools.search_entities.tool import search_entities
from open_targets_platform_mcp.tools.type_dependencies.tool import get_type_dependencies


def _build_server_lifespan(container: Container | None, settings: Settings) -> Lifespan:
    """Build the lifespan that publishes a container to the served requests.

    Args:
        container: Container to publish; when None, the lifespan creates a
            fresh container for its server.
        settings: Settings this server was built from, bound for the
            services that read it.
    """

    @lifespan
    async def _server_lifespan(_server: FastMCP[dict[str, object]]) -> AsyncIterator[dict[str, object]]:
        """Publish this server's container and register the bindings."""
        server_container = container if container is not None else Container()
        server_container.bind_default(Settings, settings)
        server_container.bind_default(GraphQLTransportService, GraphQLSessionTransportService)
        server_container.bind_default(GraphQLSchemaService, GraphQLSchemaService)
        yield {"container": server_container}

    return _server_lifespan


def _build_tool_provider() -> LocalProvider:
    """Register the tool surface; the calls below are the inventory."""
    provider = LocalProvider()
    provider.add_tool(query_open_targets_graphql)
    provider.add_tool(batch_query_open_targets_graphql)
    provider.add_tool(search_entities)
    provider.add_tool(get_open_targets_graphql_schema)
    provider.add_tool(get_type_dependencies)
    return provider


def _build_nojq_transform() -> ToolTransform:
    """Hide the jq_filter argument and swap in the jq-free descriptions."""
    return ToolTransform(
        {
            "query_open_targets_graphql": QUERY_NO_JQ_TRANSFORM,
            "batch_query_open_targets_graphql": BATCH_NO_JQ_TRANSFORM,
        },
    )


def create_server(container: Container | None = None, settings: Settings | None = None) -> FastMCP:
    """Set up the MCP server with its registered tools.

    Tool components are imported from their modules and registered through a
    LocalProvider, so a broken tool module fails at startup rather than
    silently shrinking the surface. When jq filtering is disabled, a tool
    transform hides the jq_filter argument and swaps in the jq-free
    descriptions at construction time.

    Args:
        container: DI container to publish to the server lifespan. Each
            server carries its own container; pass one to control the
            bindings a served app resolves. When omitted, the lifespan
            creates a fresh container for this server.
        settings: Settings for this server. When omitted, it is read
            from the environment that `fastmcp.json` declares.

    Returns:
        FastMCP: Configured MCP server instance with all tools registered
    """
    settings = settings if settings is not None else Settings.from_env()
    favicon_bytes = resources.files("open_targets_platform_mcp.static").joinpath("favicon.png").read_bytes()
    data_uri = f"data:image/png;base64,{base64.b64encode(favicon_bytes).decode('utf-8')}"

    # Our tool list never changes at runtime, so there are no change events to
    # deliver. Left on (fastmcp >= 4.2.5 default), every 2026-07-28 client that
    # supports it would hold a `subscriptions/listen` request open for its whole
    # connection, tying up Cloud Run concurrency and hitting request timeouts.
    # Read when FastMCP() is constructed, so it must be set before that.
    fastmcp.settings.enable_subscriptions_listen = False

    # fastmcp.json has no field for statelessness, so the
    # HTTP transport reads it from the runtime settings at run time instead.
    fastmcp.settings.stateless_http = settings.stateless_http

    transforms: Sequence[ToolTransform] = []
    if not settings.jq_enabled:
        transforms.append(_build_nojq_transform())

    mcp = FastMCP(
        name=settings.server_name,
        version=__version__,
        icons=[Icon(src=data_uri, mime_type="image/png")],
        mask_error_details=True,
        lifespan=_build_server_lifespan(container, settings),
        transforms=transforms,
        providers=[_build_tool_provider()],
    )

    if settings.rate_limiting_enabled:
        mcp.add_middleware(
            HandshakeExemptRateLimitingMiddleware(
                settings.rate_limiting_max_requests_per_second,
                settings.rate_limiting_burst_capacity,
            ),
        )

    if settings.detailed_timing_enabled:
        mcp.add_middleware(DetailedTimingMiddleware())

    # Register custom HTTP routes
    @mcp.custom_route("/", methods=["GET"])
    async def homepage(request: Request) -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        """Serve the homepage for the MCP server."""
        template_content = (
            resources.files("open_targets_platform_mcp.templates").joinpath("homepage.html").read_text(encoding="utf-8")
        )

        # Load the logo as a data URI
        logo_bytes = resources.files("open_targets_platform_mcp.static").joinpath("logo.png").read_bytes()
        logo_data_uri = f"data:image/png;base64,{base64.b64encode(logo_bytes).decode('utf-8')}"

        # Build full URL for MCP endpoint
        base_url = str(request.base_url).rstrip("/")
        mcp_url = f"{base_url}/mcp"

        # Get registered tools dynamically using the async API
        tools = await mcp.list_tools(run_middleware=False)
        tools_html = ""
        for tool_info in tools:
            tool_name = tool_info.name
            description = tool_info.description or "No description available"
            # Extract first sentence for brief description
            brief_desc = description.split(".")[0] + "." if "." in description else description
            # Use the raw tool name without formatting
            tools_html += f"""
                    <tr>
                        <td class="tool-name">{tool_name}</td>
                        <td>{brief_desc}</td>
                    </tr>
            """

        # Get package version
        version = metadata.version("open_targets_platform_mcp")

        # Replace template variables
        html_content = template_content.replace("{{ server_name }}", settings.server_name)
        html_content = html_content.replace("{{ logo_url }}", logo_data_uri)
        html_content = html_content.replace("{{ version }}", version)
        html_content = html_content.replace("{{ tools }}", tools_html)
        html_content = html_content.replace("{{ mcp_url }}", mcp_url)
        return HTMLResponse(content=html_content)

    @mcp.custom_route("/health", methods=["GET"])
    async def health_check(_: Request) -> JSONResponse:
        return JSONResponse({"status": "healthy", "service": "mcp-server"})

    return mcp
