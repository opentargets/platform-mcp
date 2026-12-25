"""Middleware for the Open Targets Platform MCP server."""

from open_targets_platform_mcp.middleware.handshake_exempt_rate_limiting import (
    HandshakeExemptRateLimitingMiddleware,
)

__all__ = ["HandshakeExemptRateLimitingMiddleware"]
