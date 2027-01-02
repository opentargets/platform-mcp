"""Middleware for the Open Targets Platform MCP server."""

from open_targets_platform_mcp.middleware.handshake_exempt_rate_limiting import (
    HandshakeExemptRateLimitingMiddleware,
)
from open_targets_platform_mcp.middleware.http_logging import HttpLogMiddleware
from open_targets_platform_mcp.middleware.rpc_logging import RpcLogMiddleware
from open_targets_platform_mcp.middleware.trace_id import TraceIdInjectorMiddleware

__all__ = [
    "HandshakeExemptRateLimitingMiddleware",
    "HttpLogMiddleware",
    "RpcLogMiddleware",
    "TraceIdInjectorMiddleware",
]
