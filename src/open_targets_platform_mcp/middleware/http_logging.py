"""HTTP logging middleware for raw request and response metadata."""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, cast

from open_targets_platform_mcp.middleware.log_payload import build_log_payload, duration_ms
from open_targets_platform_mcp.middleware.trace_id import trace_from_scope

if TYPE_CHECKING:
    from collections.abc import Iterable

    from starlette.types import ASGIApp, Message, Receive, Scope, Send

_SUCCESS_STATUS_MIN = 200
_SUCCESS_STATUS_MAX = 300


def _raw_headers(headers: Iterable[tuple[bytes, bytes]]) -> list[list[str]]:
    """Decode ASGI headers without dropping duplicates or reordering them."""
    return [[name.decode("latin-1"), value.decode("latin-1")] for name, value in headers]


def _http_fields(  # noqa: PLR0913
    *,
    scope: Scope,
    headers: list[tuple[bytes, bytes]],
    status: int | None,
    response_headers: list[list[str]] | None,
    response_body: str | None,
    start: float,
) -> dict[str, object]:
    client = cast("tuple[str, int] | None", scope.get("client"))
    peer_ip = client[0] if client is not None else None
    peer_port = client[1] if client is not None else None

    query_string = cast("bytes", scope.get("query_string", b"")).decode("latin-1")
    return {
        "method": cast("str", scope.get("method", "")),
        "path": cast("str", scope.get("path", "")),
        "query_string": query_string,
        "status": status,
        "duration_ms": duration_ms(start),
        "peer_ip": peer_ip,
        "peer_port": peer_port,
        "request_headers": _raw_headers(headers),
        "response_headers": response_headers,
        "response_body": response_body,
    }


class HttpLogMiddleware:
    """ASGI wrapper that emits one flat payload dict per HTTP request."""

    def __init__(self, app: ASGIApp, *, logger_name: str) -> None:
        """Wrap ``app`` with raw HTTP request logging."""
        self.app = app
        self.logger = logging.getLogger(logger_name)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Log the HTTP exchange, including raw headers and response status."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = cast("list[tuple[bytes, bytes]]", scope.get("headers", []))
        start = time.perf_counter()
        status: int | None = None
        response_headers: list[list[str]] | None = None
        response_body_chunks: list[bytes] = []
        capture_body = False

        async def send_wrapper(message: Message) -> None:
            nonlocal status, response_headers, capture_body
            message_type = message.get("type")
            if message_type == "http.response.start":
                raw_status = message.get("status")
                if isinstance(raw_status, int):
                    status = raw_status
                    capture_body = not (_SUCCESS_STATUS_MIN <= raw_status < _SUCCESS_STATUS_MAX)
                raw_headers = cast("list[tuple[bytes, bytes]]", message.get("headers", []))
                response_headers = _raw_headers(raw_headers)
            elif message_type == "http.response.body" and capture_body:
                body = message.get("body")
                if isinstance(body, bytes):
                    response_body_chunks.append(body)
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            response_body = (
                b"".join(response_body_chunks).decode("utf-8", errors="replace") if capture_body else None
            )
            fields = _http_fields(
                scope=scope,
                headers=headers,
                status=status,
                response_headers=response_headers,
                response_body=response_body,
                start=start,
            )
            self.logger.info(build_log_payload("http", fields, trace_from_scope(scope)))
