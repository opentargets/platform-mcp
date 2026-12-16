"""Server setup and configuration for Open Targets Platform MCP."""

import base64
from collections.abc import AsyncIterator, Callable
from importlib import metadata, resources
from typing import Any

import fastmcp
from fastmcp import FastMCP
from fastmcp.server.lifespan import Lifespan, lifespan
from fastmcp.server.middleware.timing import DetailedTimingMiddleware
from gql.client import AsyncClientSession
from mcp.types import Icon
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse

from open_targets_platform_mcp import __version__
from open_targets_platform_mcp.client.graphql import (
    SessionGraphQLExecutor,
    connect_graphql_session,
)
from open_targets_platform_mcp.di import Container
from open_targets_platform_mcp.helper import build_description
from open_targets_platform_mcp.middleware.handshake_exempt_rate_limiting import HandshakeExemptRateLimitingMiddleware
from open_targets_platform_mcp.settings import settings
from open_targets_platform_mcp.tools import (
    batch_query_with_jq,
    batch_query_without_jq,
    get_open_targets_graphql_schema,
    get_type_dependencies,
    query_with_jq,
    query_without_jq,
    search_entities,
)
from open_targets_platform_mcp.tools.executors import GraphQLExecutor
from open_targets_platform_mcp.tools.schema.schema import build_schema_docstring


def _build_server_lifespan(container: Container | None) -> Lifespan:
    """Build the lifespan that publishes a container to the served requests.

    Args:
        container: Container to publish; when None, the lifespan creates a
            fresh container for its server.
    """

    @lifespan
    async def _server_lifespan(_server: FastMCP[dict[str, object]]) -> AsyncIterator[dict[str, object]]:
        """Publish this server's container and register the tool bindings."""
        server_container = container if container is not None else Container()
        server_container.bind_default(AsyncClientSession, connect_graphql_session)
        server_container.bind_default(GraphQLExecutor, SessionGraphQLExecutor)
        yield {"container": server_container}

    return _server_lifespan


def create_server(container: Container | None = None) -> FastMCP:
    """Set up the MCP server and register all tools.

    This function registers tools based on current configuration.

    Args:
        container: DI container to publish to the server lifespan. Each
            server carries its own container; pass one to control the
            bindings a served app resolves. When omitted, the lifespan
            creates a fresh container for this server.

    Returns:
        FastMCP: Configured MCP server instance with all tools registered
    """
    favicon_bytes = resources.files("open_targets_platform_mcp.static").joinpath("favicon.png").read_bytes()
    data_uri = f"data:image/png;base64,{base64.b64encode(favicon_bytes).decode('utf-8')}"

    # Our tool list never changes at runtime, so there are no change events to
    # deliver. Left on (fastmcp >= 4.2.5 default), every 2026-07-28 client that
    # supports it would hold a `subscriptions/listen` request open for its whole
    # connection, tying up Cloud Run concurrency and hitting request timeouts.
    # Read when FastMCP() is constructed, so it must be set before that.
    fastmcp.settings.enable_subscriptions_listen = False

    mcp = FastMCP(
        name=settings.server_name,
        version=__version__,
        icons=[Icon(src=data_uri, mimeType="image/png")],
        mask_error_details=True,
        lifespan=_build_server_lifespan(container),
    )

    def register_tool(
        func: Callable[..., Any],
        name: str | None = None,
        description_main_text: str | None = None,
    ) -> None:
        mcp.tool(
            func,
            name=name,
            description=build_description(func, description_main_text),
            annotations={"readOnlyHint": True},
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

    register_tool(
        get_open_targets_graphql_schema,
        description_main_text=build_schema_docstring(),
    )
    register_tool(
        get_type_dependencies,
        description_main_text=resources.files("open_targets_platform_mcp.tools.schema")
        .joinpath("type_graph_description.md")
        .read_text(encoding="utf-8"),
    )
    register_tool(
        search_entities,
        description_main_text=resources.files("open_targets_platform_mcp.tools.search_entities")
        .joinpath("description.md")
        .read_text(encoding="utf-8"),
    )

    if settings.jq_enabled:
        query_function = query_with_jq
        query_description = (
            resources.files("open_targets_platform_mcp.tools.query")
            .joinpath("with_jq_description.md")
            .read_text(encoding="utf-8")
        )
        batch_query_function = batch_query_with_jq
        batch_query_description = (
            resources.files("open_targets_platform_mcp.tools.batch_query")
            .joinpath("with_jq_description.md")
            .read_text(encoding="utf-8")
        )
    else:
        query_function = query_without_jq
        query_description = (
            resources.files("open_targets_platform_mcp.tools.query")
            .joinpath("without_jq_description.md")
            .read_text(encoding="utf-8")
        )
        batch_query_function = batch_query_without_jq
        batch_query_description = (
            resources.files("open_targets_platform_mcp.tools.batch_query")
            .joinpath("without_jq_description.md")
            .read_text(encoding="utf-8")
        )

    register_tool(
        query_function,
        name="query_open_targets_graphql",
        description_main_text=query_description,
    )
    register_tool(
        batch_query_function,
        name="batch_query_open_targets_graphql",
        description_main_text=batch_query_description,
    )

    return mcp
