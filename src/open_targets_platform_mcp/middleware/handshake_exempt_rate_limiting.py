"""Rate limiting middleware that exempts client registration requests."""

from fastmcp.server.middleware.middleware import CallNext, MiddlewareContext
from fastmcp.server.middleware.rate_limiting import RateLimitingMiddleware

# Clients must always be able to register the server and check liveness,
# so the negotiation requests ("initialize" for the handshake era,
# "server/discover" for the 2026-07-28 era), tool discovery ("tools/list"),
# and "ping" are exempt.
_EXEMPT_METHODS = frozenset({"initialize", "server/discover", "tools/list", "ping"})


class HandshakeExemptRateLimitingMiddleware(RateLimitingMiddleware):
    """RateLimitingMiddleware that never rate limits client registration.

    Exempting the negotiation requests ('initialize', 'server/discover'),
    tool discovery ('tools/list') and liveness checks ('ping') always allows
    agent clients to register the MCP server.
    """

    async def on_request(self, context: MiddlewareContext, call_next: CallNext) -> object:
        if context.method in _EXEMPT_METHODS:
            return await call_next(context)
        return await super().on_request(context, call_next)
