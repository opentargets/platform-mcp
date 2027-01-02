"""RPC logging middleware for dispatched JSON-RPC traffic."""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

from pydantic import BaseModel
from starlette.requests import Request

from open_targets_platform_mcp.middleware.log_payload import build_log_payload, duration_ms
from open_targets_platform_mcp.middleware.trace_id import TraceContext, trace_from_scope

if TYPE_CHECKING:
    from mcp.server.context import CallNext, HandlerResult, ServerRequestContext


def _is_error_result(result: HandlerResult) -> bool:
    if result is None:
        return False
    if isinstance(result, BaseModel):
        return getattr(result, "isError", None) is True
    return result.get("isError") is True


def _result_field(result: HandlerResult) -> object:
    if result is None:
        return None
    if isinstance(result, BaseModel):
        return result.model_dump(mode="json", by_alias=True, exclude_none=True)
    return dict(result)


def _request_trace(ctx: ServerRequestContext) -> TraceContext | None:
    request: object = ctx.request
    if isinstance(request, Request):
        return trace_from_scope(request.scope)
    return None


class RpcLogMiddleware:
    """SDK middleware emitting one flat payload dict per RPC message."""

    def __init__(self, *, logger_name: str) -> None:
        """Resolve the standard logger used to emit RPC records."""
        self.logger = logging.getLogger(logger_name)

    async def __call__(self, ctx: ServerRequestContext, call_next: CallNext) -> HandlerResult:
        """Log one dispatched message's raw inputs and failed result."""
        start = time.perf_counter()
        trace = _request_trace(ctx)
        fields: dict[str, object] = {
            "method": ctx.method,
            "params": None if ctx.params is None else dict(ctx.params),
            "request_id": ctx.request_id,
            "protocol_version": ctx.protocol_version,
        }

        try:
            result = await call_next(ctx)
        except Exception as exc:
            fields["duration_ms"] = duration_ms(start)
            fields["error_type"] = type(exc).__name__
            fields["error"] = str(exc)
            code: object = getattr(exc, "code", None)
            if code is not None:
                fields["code"] = code
            self.logger.info(build_log_payload("rpc", fields, trace))
            raise

        fields["duration_ms"] = duration_ms(start)
        if _is_error_result(result):
            fields["result"] = _result_field(result)
        self.logger.info(build_log_payload("rpc", fields, trace))
        return result
