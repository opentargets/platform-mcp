"""ASGI middleware that injects inbound trace IDs into the request scope."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Mapping

    from starlette.types import ASGIApp, Receive, Scope, Send

_TRACEPARENT = "traceparent"
_TRACEPARENT_PARTS = 4
_VERSION_LENGTH = 2
_TRACE_ID_LENGTH = 32
_SPAN_ID_LENGTH = 16
_FLAGS_LENGTH = 2
_TRACE_SCOPE_KEY = "otp_trace"


@dataclass(frozen=True, slots=True)
class TraceContext:
    """Trace identifier parsed from the inbound trace header."""

    trace_id: str

    def to_fields(self) -> dict[str, object]:
        """Return the trace identifier as a flat log field."""
        return {"trace_id": self.trace_id}


def trace_from_scope(scope: Mapping[str, object]) -> TraceContext | None:
    """Return the trace context injected into an ASGI scope, if any."""
    trace = scope.get(_TRACE_SCOPE_KEY)
    return trace if isinstance(trace, TraceContext) else None


def _parse_traceparent(value: str) -> TraceContext | None:
    parts = value.strip().split("-")
    if len(parts) != _TRACEPARENT_PARTS:
        return None
    _version, trace_id, span_id, flags = parts
    if (
        len(_version) != _VERSION_LENGTH
        or len(trace_id) != _TRACE_ID_LENGTH
        or len(span_id) != _SPAN_ID_LENGTH
        or len(flags) != _FLAGS_LENGTH
    ):
        return None
    try:
        int(_version, 16)
        int(trace_id, 16)
        int(span_id, 16)
        int(flags, 16)
    except ValueError:
        return None
    return TraceContext(trace_id=trace_id)


def _trace_from_headers(headers: list[tuple[bytes, bytes]]) -> TraceContext | None:
    """Return the W3C trace context carried by request headers."""
    for raw_name, raw_value in headers:
        if raw_name.decode("latin-1").lower() == _TRACEPARENT:
            return _parse_traceparent(raw_value.decode("latin-1"))
    return None


class TraceIdInjectorMiddleware:
    """ASGI wrapper that stores inbound trace context on the request scope."""

    def __init__(self, app: ASGIApp) -> None:
        """Wrap ``app`` with inbound trace context injection."""
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Parse trace headers and attach the trace context to HTTP scopes."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = cast("list[tuple[bytes, bytes]]", scope.get("headers", []))
        trace = _trace_from_headers(headers)
        if trace is not None:
            scope[_TRACE_SCOPE_KEY] = trace
        await self.app(scope, receive, send)
