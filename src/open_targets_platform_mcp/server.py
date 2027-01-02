"""Server setup and configuration for Open Targets Platform MCP."""

import base64
import logging
import sys
from collections.abc import AsyncIterator, Callable, Sequence
from functools import wraps
from importlib import metadata, resources
from typing import ParamSpec, Protocol, TypeVar, cast

import fastmcp
from fastmcp import FastMCP
from fastmcp.server.http import StarletteWithLifespan
from fastmcp.server.lifespan import Lifespan, lifespan
from fastmcp.server.providers import LocalProvider
from fastmcp.server.transforms import ToolTransform
from mcp.server.context import ServerMiddleware
from mcp.types import Icon
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse
from starlette.types import ASGIApp

from open_targets_platform_mcp import __version__
from open_targets_platform_mcp.di import Container
from open_targets_platform_mcp.logger import (
    JsonEncoder,
    StructuredFormatter,
    StructuredStreamHandler,
    compile_template,
)
from open_targets_platform_mcp.middleware import (
    HandshakeExemptRateLimitingMiddleware,
    HttpLogMiddleware,
    RpcLogMiddleware,
    TraceIdInjectorMiddleware,
)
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

LOGGER_NAME = "open_targets_platform_mcp"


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


_P = ParamSpec("_P")
_MW_P = ParamSpec("_MW_P")
_R = TypeVar("_R")


class _AsgiMiddlewareFactory(Protocol[_MW_P]):
    """ASGI middleware constructor accepting the app plus extra arguments."""

    def __call__(self, app: ASGIApp, /, *args: _MW_P.args, **kwargs: _MW_P.kwargs) -> ASGIApp: ...


def _wrap_http_app(http_app: Callable[_P, StarletteWithLifespan]) -> Callable[_P, StarletteWithLifespan]:
    """Wrap FastMCP's HTTP app factory to install ASGI request middleware."""

    @wraps(http_app)
    def wrapper(*args: _P.args, **kwargs: _P.kwargs) -> StarletteWithLifespan:
        app = http_app(*args, **kwargs)
        server = cast("_LoggingFastMCP", args[0])
        app.user_middleware[:0] = list(server.asgi_middleware)
        return app

    return wrapper


def _wrap_run_http_async(run_http_async: Callable[_P, _R]) -> Callable[_P, _R]:
    """Wrap FastMCP's HTTP runner to disable Uvicorn's duplicate access log."""

    @wraps(run_http_async)
    def wrapper(*args: _P.args, **kwargs: _P.kwargs) -> _R:
        raw_kwargs = cast("dict[str, object]", kwargs)
        uvicorn_config = raw_kwargs.get("uvicorn_config")
        if isinstance(uvicorn_config, dict):
            raw_kwargs["uvicorn_config"] = {
                "access_log": False,
                **cast("dict[str, object]", uvicorn_config),
            }
        else:
            raw_kwargs["uvicorn_config"] = {"access_log": False}
        return run_http_async(*args, **kwargs)

    return wrapper


class _LoggingFastMCP(FastMCP[dict[str, object]]):
    """FastMCP server that installs request logging on HTTP apps."""

    _asgi_middleware: tuple[Middleware, ...] = ()
    http_app = _wrap_http_app(FastMCP.http_app)
    run_http_async = _wrap_run_http_async(FastMCP.run_http_async)

    @property
    def asgi_middleware(self) -> tuple[Middleware, ...]:
        """Return the outermost-first ASGI middleware for HTTP apps."""
        return self._asgi_middleware

    def add_asgi_middleware(
        self,
        middleware: _AsgiMiddlewareFactory[_MW_P],
        *args: _MW_P.args,
        **kwargs: _MW_P.kwargs,
    ) -> None:
        """Append an outermost-first ASGI middleware for HTTP apps."""
        self._asgi_middleware = (*self._asgi_middleware, Middleware(middleware, *args, **kwargs))

    def add_sdk_middleware(self, middleware: ServerMiddleware[dict[str, object]]) -> None:
        """Register an SDK server middleware as the outermost middleware."""
        self._mcp_server.middleware.insert(0, middleware)


def _configure_logger(*, enabled: bool, encoder: JsonEncoder) -> None:
    """Install the stdout structured handler on the named logger."""
    log = logging.getLogger(LOGGER_NAME)
    log.setLevel(logging.INFO)
    log.disabled = not enabled
    formatter = StructuredFormatter(encoder)
    for handler in list(log.handlers):
        if isinstance(handler, StructuredStreamHandler):
            log.removeHandler(handler)
    handler = StructuredStreamHandler(sys.stdout)
    handler.setFormatter(formatter)
    log.addHandler(handler)
    log.propagate = False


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
            from the process environment.

    Returns:
        FastMCP: Configured MCP server instance with all tools registered
    """
    settings = settings if settings is not None else Settings.from_env()
    http_template = compile_template(settings.http_log_template, name="HttpLogRecord")
    rpc_template = compile_template(settings.rpc_log_template, name="RpcLogRecord")
    encoder = JsonEncoder(http_template=http_template, rpc_template=rpc_template)
    _configure_logger(
        enabled=settings.http_log_enabled or settings.rpc_log_enabled,
        encoder=encoder,
    )
    favicon_bytes = resources.files("open_targets_platform_mcp.static").joinpath("favicon.png").read_bytes()
    data_uri = f"data:image/png;base64,{base64.b64encode(favicon_bytes).decode('utf-8')}"

    # Our tool list never changes at runtime, so there are no change events to
    # deliver. Left on (fastmcp >= 4.2.5 default), every 2026-07-28 client that
    # supports it would hold a `subscriptions/listen` request open for its whole
    # connection, tying up server concurrency and hitting request timeouts.
    # Read when FastMCP() is constructed, so it must be set before that.
    fastmcp.settings.enable_subscriptions_listen = False

    # Always serve statelessly: FastMCP's HTTP transport reads the mode from
    # this runtime setting, which is not a product setting.
    fastmcp.settings.stateless_http = True

    transforms: Sequence[ToolTransform] = []
    if not settings.jq_enabled:
        transforms.append(_build_nojq_transform())

    mcp = _LoggingFastMCP(
        name=settings.server_name,
        version=__version__,
        icons=[Icon(src=data_uri, mime_type="image/png")],
        mask_error_details=True,
        lifespan=_build_server_lifespan(container, settings),
        transforms=transforms,
        providers=[_build_tool_provider()],
    )
    if settings.rpc_log_enabled:
        # Registered on the low-level SDK server so it sees every dispatched
        # message on both protocol revisions, before FastMCP's bridge.
        mcp.add_sdk_middleware(RpcLogMiddleware(logger_name=LOGGER_NAME))
    if settings.http_log_enabled or settings.rpc_log_enabled:
        mcp.add_asgi_middleware(TraceIdInjectorMiddleware)
    if settings.http_log_enabled:
        mcp.add_asgi_middleware(HttpLogMiddleware, logger_name=LOGGER_NAME)

    if settings.rate_limiting_enabled:
        mcp.add_middleware(
            HandshakeExemptRateLimitingMiddleware(
                settings.rate_limiting_max_requests_per_second,
                settings.rate_limiting_burst_capacity,
            ),
        )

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
