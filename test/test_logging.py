# ruff: noqa: INP001
"""Tests for structured HTTP and RPC request logging."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast, get_args, get_origin

import httpx2
import pytest
from mcp.shared.exceptions import MCPError
from pydantic import BaseModel
from starlette.requests import Request

from open_targets_platform_mcp import logger as structured_logging
from open_targets_platform_mcp.middleware.http_logging import HttpLogMiddleware
from open_targets_platform_mcp.middleware.rpc_logging import RpcLogMiddleware
from open_targets_platform_mcp.middleware.trace_id import TraceContext, TraceIdInjectorMiddleware, trace_from_scope
from open_targets_platform_mcp.server import LOGGER_NAME, create_server
from open_targets_platform_mcp.settings import (
    DEFAULT_HTTP_LOG_TEMPLATE,
    DEFAULT_RPC_LOG_TEMPLATE,
    Settings,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Iterator

    from fastmcp import Client
    from fastmcp.server.http import StarletteWithLifespan
    from mcp.server.context import CallNext, HandlerResult, ServerRequestContext
    from starlette.types import Message, Receive, Scope, Send

MODERN = "2026-07-28"
LEGACY = "2025-06-18"
MODERN_META = {
    "io.modelcontextprotocol/protocolVersion": MODERN,
    "io.modelcontextprotocol/clientInfo": {"name": "pytest", "version": "0.0.0"},
    "io.modelcontextprotocol/clientCapabilities": {},
}
_TRACE_ID = "a" * 32
_SPAN_ID = "b" * 16
_TRACEPARENT = f"00-{_TRACE_ID}-{_SPAN_ID}-01"
_HTTP_OK = 200
_HTTP_BAD_REQUEST = 400
_HTTP_NOT_FOUND = 404
_HTTP_TEAPOT = 418
_METHOD_NOT_FOUND = -32601
_JSON_PARSE_ERROR = -32700
_REQUEST_ID = 7
_DIRECT_PEER_PORT = 12345
_SERVER_PEER_PORT = 4567
_EXPECTED_SENT_MESSAGES = 2
_EXPECTED_HTTP_RECORDS = 2
_DEFAULT_HTTP_TEMPLATE = structured_logging.compile_template(
    DEFAULT_HTTP_LOG_TEMPLATE,
    name="DefaultHttpLogRecord",
)
_DEFAULT_RPC_TEMPLATE = structured_logging.compile_template(
    DEFAULT_RPC_LOG_TEMPLATE,
    name="DefaultRpcLogRecord",
)


def _default_encoder() -> structured_logging.JsonEncoder:
    return structured_logging.JsonEncoder(
        http_template=_DEFAULT_HTTP_TEMPLATE,
        rpc_template=_DEFAULT_RPC_TEMPLATE,
    )


def _installed_encoder() -> structured_logging.JsonEncoder:
    logger = logging.getLogger(LOGGER_NAME)
    for handler in logger.handlers:
        formatter = handler.formatter
        if isinstance(formatter, structured_logging.StructuredFormatter):
            return formatter.encoder
    message = "structured logging handler is not installed"
    raise AssertionError(message)


@pytest.fixture
def logs() -> Iterator[list[str]]:
    """Enable structured logging and capture the emitted JSON lines."""
    log = logging.getLogger(LOGGER_NAME)
    log.setLevel(logging.INFO)
    log.disabled = False
    log.propagate = False
    captured: list[str] = []

    class _CaptureHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            captured.append(self.format(record))

    handler = _CaptureHandler()
    handler.setFormatter(structured_logging.StructuredFormatter(_default_encoder()))
    log.addHandler(handler)
    try:
        yield captured
    finally:
        log.removeHandler(handler)
        log.disabled = True


def _decode(lines: list[str]) -> list[dict[str, object]]:
    return [cast("dict[str, object]", json.loads(line)) for line in lines]


@asynccontextmanager
async def _serve(app: StarletteWithLifespan) -> AsyncIterator[httpx2.AsyncClient]:
    async with app.router.lifespan_context(app):
        transport = httpx2.ASGITransport(app=app, client=("192.0.2.10", _SERVER_PEER_PORT))
        async with httpx2.AsyncClient(transport=transport, base_url="http://testserver") as client:
            yield client


def _modern_discover_headers(
    traceparent: str | None = _TRACEPARENT,
) -> list[tuple[str, str]]:
    headers = [
        ("content-type", "application/json"),
        ("accept", "application/json, text/event-stream"),
        ("mcp-protocol-version", MODERN),
        ("mcp-method", "server/discover"),
    ]
    if traceparent is not None:
        headers.append(("traceparent", traceparent))
    return headers


def _modern_discover_body() -> dict[str, object]:
    return {
        "jsonrpc": "2.0",
        "id": "d1",
        "method": "server/discover",
        "params": {"_meta": MODERN_META},
    }


# ---------------------------------------------------------------------------
# Payloads and encoders
# ---------------------------------------------------------------------------


def _payload(event: str, **fields: object) -> dict[str, object]:
    return {"ts": "2027-01-01T00:00:00+00:00", "event": event, **fields}


def test_json_encoder_default_template_emits_observed_fields() -> None:
    payload = _decode(
        [
            _default_encoder().encode(
                _payload(
                    "rpc",
                    method="tools/list",
                    params={},
                    trace_id="abc",
                ),
            ),
        ],
    )[0]

    assert payload == {
        "ts": "2027-01-01T00:00:00+00:00",
        "event": "rpc",
        "method": "tools/list",
        "params": {},
        "trace_id": "abc",
    }
    assert not {"level", "message", "service", "severity"} & payload.keys()


def test_json_encoder_full_template_outputs_only_template_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_TEST_PROJECT", "proj")
    payload = _payload(
        "rpc",
        method="tools/call",
        params={"name": "search_entities"},
        trace_id="abc",
    )
    template: dict[str, object] = {
        "time": "${ts}",
        "trace": "projects/${env:LOG_TEST_PROJECT}/traces/${trace_id}",
        "raw_params": "${params}",
        "literal_null": None,
        "method": "${method}",
    }

    compiled = structured_logging.compile_template(template)
    encoder = structured_logging.JsonEncoder(http_template=_DEFAULT_HTTP_TEMPLATE, rpc_template=compiled)
    encoded = encoder.encode(payload)
    decoded = cast("dict[str, object]", json.loads(encoded))

    assert decoded == {
        "time": "2027-01-01T00:00:00+00:00",
        "trace": "projects/proj/traces/abc",
        "raw_params": {"name": "search_entities"},
        "literal_null": None,
        "method": "tools/call",
    }
    assert not {"level", "message", "service", "severity"} & decoded.keys()


def test_json_encoder_template_applies_to_http_records(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_TEST_PROJECT", "proj")
    payload = _payload(
        "http",
        method="POST",
        path="/mcp",
        status=_HTTP_OK,
        trace_id="abc",
    )
    template: dict[str, object] = {
        "timestamp": "${ts}",
        "trace": "projects/${env:LOG_TEST_PROJECT}/traces/${trace_id}",
        "event": "${event}",
        "method": "${method}",
        "path": "${path}",
        "status": "${status}",
    }

    compiled = structured_logging.compile_template(template)
    encoded = structured_logging.JsonEncoder(http_template=compiled, rpc_template=_DEFAULT_RPC_TEMPLATE).encode(payload)
    decoded = cast("dict[str, object]", json.loads(encoded))

    assert decoded == {
        "timestamp": "2027-01-01T00:00:00+00:00",
        "trace": "projects/proj/traces/abc",
        "event": "http",
        "method": "POST",
        "path": "/mcp",
        "status": _HTTP_OK,
    }


def test_compiled_template_generates_nested_record_data_classes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_TEST_PROJECT", "proj")
    template: dict[str, object] = {
        "timestamp": "${ts}",
        "meta": {
            "method": "${method}",
            "path": "prefix/${path}",
            "env": "${env:LOG_TEST_PROJECT}",
            "literal_null": None,
            "nested": {"trace": "${trace_id}"},
            "params": "${params}",
        },
        "items": [{"method": "${method}"}, "x/${path}"],
    }
    compiled = structured_logging.compile_template(template, name="NestedRecord")

    meta_type = compiled.model_fields["meta"].annotation
    assert isinstance(meta_type, type)
    assert issubclass(meta_type, BaseModel)
    nested_type = meta_type.model_fields["nested"].annotation
    assert isinstance(nested_type, type)
    assert issubclass(nested_type, BaseModel)
    assert nested_type is not meta_type
    assert meta_type.model_fields["method"].annotation is object
    assert meta_type.model_fields["env"].annotation is str
    assert meta_type.model_fields["literal_null"].annotation is type(None)

    direct = compiled(
        timestamp="2027-01-01T00:00:00+00:00",
        meta={"method": "POST", "nested": {"trace": "abc"}},
    )
    assert isinstance(direct.meta, meta_type)  # pyright: ignore[reportAttributeAccessIssue]
    assert isinstance(direct.meta.nested, nested_type)  # pyright: ignore[reportAttributeAccessIssue]
    assert direct.meta.method == "POST"  # pyright: ignore[reportAttributeAccessIssue]
    assert direct.meta.literal_null is None  # pyright: ignore[reportAttributeAccessIssue]

    payload = _payload(
        "http",
        method="GET",
        path="/x",
        params={"a": 1},
        trace_id="abc",
    )
    encoded = structured_logging.JsonEncoder(http_template=compiled, rpc_template=_DEFAULT_RPC_TEMPLATE).encode(payload)
    decoded = cast("dict[str, object]", json.loads(encoded))

    assert decoded == {
        "timestamp": "2027-01-01T00:00:00+00:00",
        "meta": {
            "method": "GET",
            "path": "prefix//x",
            "env": "proj",
            "literal_null": None,
            "nested": {"trace": "abc"},
            "params": {"a": 1},
        },
        "items": [{"method": "GET"}, "x//x"],
    }


def test_compiled_list_of_objects_uses_generated_data_class() -> None:
    compiled = structured_logging.compile_template(
        {"items": [{"method": "${method}"}]},
        name="ListRecord",
    )
    items_type = compiled.model_fields["items"].annotation
    assert get_origin(items_type) is list
    args = get_args(items_type)
    assert len(args) == 1
    item_type = args[0]
    assert isinstance(item_type, type)
    assert issubclass(item_type, BaseModel)

    direct = compiled(items=[{"method": "GET"}])
    assert isinstance(direct.items[0], item_type)  # pyright: ignore[reportAttributeAccessIssue]

    encoded = structured_logging.JsonEncoder(http_template=_DEFAULT_HTTP_TEMPLATE, rpc_template=compiled).encode(
        _payload("rpc", method="tools/call"),
    )
    decoded = cast("dict[str, object]", json.loads(encoded))
    assert decoded == {"items": [{"method": "tools/call"}]}


def test_http_and_rpc_templates_are_scoped_to_their_event() -> None:
    encoder = structured_logging.JsonEncoder(
        http_template=structured_logging.compile_template({"http.method": "${method}"}),
        rpc_template=structured_logging.compile_template({"rpc.method": "${method}"}),
    )
    http_payload = _decode([encoder.encode(_payload("http", method="POST"))])[0]
    rpc_payload = _decode([encoder.encode(_payload("rpc", method="tools/call"))])[0]

    assert http_payload == {"http.method": "POST"}
    assert rpc_payload == {"rpc.method": "tools/call"}


def test_payload_template_is_reusable_across_records() -> None:
    template = structured_logging.compile_template(
        {"time": "${ts}", "event": "${event}", "method": "${method}"},
        name="TestLogRecord",
    )
    encoder = structured_logging.JsonEncoder(http_template=template, rpc_template=template)

    direct = template(time="t", event="http", method="POST")
    assert direct.model_dump(exclude_unset=True) == {"time": "t", "event": "http", "method": "POST"}

    for event in ("http", "rpc"):
        payload = _decode([encoder.encode(_payload(event, method="POST"))])[0]
        assert payload == {"time": "2027-01-01T00:00:00+00:00", "event": event, "method": "POST"}


def test_server_compiles_http_and_rpc_templates_separately(logs: list[str]) -> None:
    same_template = {"time": "${ts}"}
    create_server(
        settings=Settings(
            http_log_template=same_template,
            rpc_log_template=same_template,
        ),
    )

    encoder = _installed_encoder()
    assert encoder.http_template is not encoder.rpc_template
    assert logs == []


def test_server_compiles_default_templates_when_settings_are_default(logs: list[str]) -> None:
    create_server(settings=Settings())

    encoder = _installed_encoder()
    assert encoder.http_template is not encoder.rpc_template
    assert "ts" in encoder.http_template.model_fields
    assert "method" in encoder.rpc_template.model_fields
    assert logs == []


def test_json_encoder_rejects_uncompiled_template() -> None:
    with pytest.raises(TypeError):
        structured_logging.JsonEncoder(http_template=cast("Any", {"time": "${ts}"}), rpc_template=_DEFAULT_RPC_TEMPLATE)


def test_encoder_requires_event_key() -> None:
    with pytest.raises(ValueError, match="event"):
        _default_encoder().encode({"ts": "t", "path": "/health"})


def test_encoder_omits_trace_keys_when_no_trace() -> None:
    payload = _decode([_default_encoder().encode(_payload("http", path="/health"))])[0]
    assert payload == {
        "ts": "2027-01-01T00:00:00+00:00",
        "event": "http",
        "path": "/health",
    }
    assert "trace_id" not in payload


# ---------------------------------------------------------------------------
# HTTP middleware
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_http_middleware_logs_raw_headers_and_trace(logs: list[str]) -> None:
    observed_trace: list[TraceContext | None] = []

    async def app(scope: Scope, _receive: Receive, send: Send) -> None:
        observed_trace.append(trace_from_scope(scope))
        await send(
            {
                "type": "http.response.start",
                "status": _HTTP_TEAPOT,
                "headers": [
                    (b"x-dup", b"one"),
                    (b"x-dup", b"two"),
                    (b"x-raw", b"\xff"),
                ],
            },
        )
        await send({"type": "http.response.body", "body": b"body-is-not-logged"})

    sent: list[Message] = []

    async def send(message: Message) -> None:
        sent.append(message)

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    scope: Scope = {
        "type": "http",
        "method": "POST",
        "path": "/mcp",
        "query_string": b"q=1&raw=%FF",
        "client": ("203.0.113.4", _DIRECT_PEER_PORT),
        "headers": [
            (b"X-Dup", b"one"),
            (b"x-dup", b"two"),
            (b"x-raw", b"\xff"),
            (b"traceparent", _TRACEPARENT.encode()),
        ],
    }

    http_middleware = HttpLogMiddleware(app, logger_name=LOGGER_NAME)
    await TraceIdInjectorMiddleware(http_middleware)(scope, receive, send)

    expected_trace = TraceContext(trace_id=_TRACE_ID)
    assert observed_trace == [expected_trace]
    assert len(sent) == _EXPECTED_SENT_MESSAGES

    record = _decode(logs)[0]
    assert record["event"] == "http"
    assert record["method"] == "POST"
    assert record["path"] == "/mcp"
    assert record["query_string"] == "q=1&raw=%FF"
    assert record["status"] == _HTTP_TEAPOT
    assert isinstance(record["duration_ms"], float)
    assert record["peer_ip"] == "203.0.113.4"
    assert record["peer_port"] == _DIRECT_PEER_PORT
    assert record["request_headers"] == [
        ["X-Dup", "one"],
        ["x-dup", "two"],
        ["x-raw", "ÿ"],
        ["traceparent", _TRACEPARENT],
    ]
    assert record["response_headers"] == [
        ["x-dup", "one"],
        ["x-dup", "two"],
        ["x-raw", "ÿ"],
    ]
    assert record["response_body"] == "body-is-not-logged"
    assert record["trace_id"] == _TRACE_ID
    assert "forwarded_for" not in record
    assert "level" not in record
    assert "message" not in record


@pytest.mark.asyncio
async def test_trace_injector_injects_without_logging(logs: list[str]) -> None:
    observed_trace: list[TraceContext | None] = []

    async def app(scope: Scope, _receive: Receive, send: Send) -> None:
        observed_trace.append(trace_from_scope(scope))
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def send(_message: Message) -> None:
        pass

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    scope: Scope = {
        "type": "http",
        "method": "GET",
        "path": "/health",
        "headers": [(b"traceparent", _TRACEPARENT.encode())],
    }

    await TraceIdInjectorMiddleware(app)(scope, receive, send)

    assert observed_trace == [TraceContext(trace_id=_TRACE_ID)]
    assert logs == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ([], None),
        (
            [(b"traceparent", _TRACEPARENT.encode())],
            TraceContext(trace_id=_TRACE_ID),
        ),
        (
            [(b"TRACEPARENT", _TRACEPARENT.encode())],
            TraceContext(trace_id=_TRACE_ID),
        ),
        (
            [(b"traceparent", b"not-a-valid-traceparent")],
            None,
        ),
        (
            [(b"traceparent", f"0-{_TRACE_ID}-{_SPAN_ID}-01".encode())],
            None,
        ),
    ],
)
async def test_http_trace_header_parsing(
    headers: list[tuple[bytes, bytes]],
    expected: TraceContext | None,
) -> None:
    observed_trace: list[TraceContext | None] = []

    async def app(scope: Scope, _receive: Receive, send: Send) -> None:
        observed_trace.append(trace_from_scope(scope))
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def send(_message: Message) -> None:
        pass

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    scope: Scope = {"type": "http", "method": "GET", "path": "/", "headers": headers}
    await TraceIdInjectorMiddleware(app)(scope, receive, send)

    assert observed_trace == [expected]


@pytest.mark.asyncio
async def test_http_middleware_logs_failed_exchange(logs: list[str]) -> None:
    async def app(_scope: Scope, _receive: Receive, _send: Send) -> None:
        message = "boom"
        raise RuntimeError(message)

    async def send(_message: Message) -> None:
        pass

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    scope: Scope = {
        "type": "http",
        "method": "GET",
        "path": "/boom",
        "headers": [(b"traceparent", _TRACEPARENT.encode())],
    }

    http_middleware = HttpLogMiddleware(app, logger_name=LOGGER_NAME)
    with pytest.raises(RuntimeError, match="boom"):
        await TraceIdInjectorMiddleware(http_middleware)(scope, receive, send)

    record = _decode(logs)[0]
    assert record["event"] == "http"
    assert record["status"] is None
    assert record["response_headers"] is None
    assert record["response_body"] is None
    assert record["trace_id"] == _TRACE_ID


# ---------------------------------------------------------------------------
# RPC middleware
# ---------------------------------------------------------------------------


def _rpc_context(
    *,
    method: str = "tools/call",
    params: dict[str, object] | None = None,
    request_id: object = _REQUEST_ID,
    protocol_version: str = MODERN,
    trace: TraceContext | None = None,
) -> ServerRequestContext[dict[str, Any], Any]:
    request = (
        Request({"type": "http", "method": "POST", "path": "/mcp", "headers": [], "otp_trace": trace})
        if trace is not None
        else None
    )
    return cast(
        "ServerRequestContext[dict[str, Any], Any]",
        SimpleNamespace(
            method=method,
            params=params,
            request_id=request_id,
            protocol_version=protocol_version,
            request=request,
        ),
    )


@pytest.mark.asyncio
async def test_rpc_middleware_logs_raw_params_and_error_fields(logs: list[str]) -> None:
    ctx = _rpc_context(
        params={"name": "search_entities", "arguments": {"query_strings": ["BRCA1"]}},
        trace=TraceContext(trace_id=_TRACE_ID),
    )

    async def call_next(_ctx: ServerRequestContext[dict[str, Any], Any]) -> dict[str, object]:
        return {"content": [{"type": "text", "text": "ok"}], "isError": False}

    result = await RpcLogMiddleware(logger_name=LOGGER_NAME)(ctx, cast("CallNext", call_next))
    assert result == {"content": [{"type": "text", "text": "ok"}], "isError": False}

    record = _decode(logs)[0]
    assert record["event"] == "rpc"
    assert record["method"] == "tools/call"
    assert record["params"] == {"name": "search_entities", "arguments": {"query_strings": ["BRCA1"]}}
    assert record["request_id"] == _REQUEST_ID
    assert record["protocol_version"] == MODERN
    assert "result" not in record
    assert record["trace_id"] == _TRACE_ID
    assert not {"tool", "era", "kind", "outcome", "message"} & record.keys()

    failing = _rpc_context(
        method="tools/bogus",
        params={"x": 1},
        request_id="bad",
        trace=TraceContext(trace_id=_TRACE_ID),
    )

    async def fail(_ctx: ServerRequestContext[dict[str, Any], Any]) -> HandlerResult:
        raise MCPError(code=-32601, message="Method not found")

    with pytest.raises(MCPError):
        await RpcLogMiddleware(logger_name=LOGGER_NAME)(failing, cast("CallNext", fail))

    error_record = _decode(logs)[1]
    assert error_record["event"] == "rpc"
    assert error_record["method"] == "tools/bogus"
    assert error_record["params"] == {"x": 1}
    assert error_record["request_id"] == "bad"
    assert error_record["error_type"] == "MCPError"
    assert error_record["error"] == "Method not found"
    assert error_record["code"] == _METHOD_NOT_FOUND
    assert "result" not in error_record


@pytest.mark.asyncio
async def test_rpc_middleware_logs_notification(logs: list[str]) -> None:
    ctx = _rpc_context(
        method="notifications/initialized",
        params=None,
        request_id=None,
        protocol_version=LEGACY,
    )

    async def call_next(_ctx: ServerRequestContext[dict[str, Any], Any]) -> None:
        return None

    result = await RpcLogMiddleware(logger_name=LOGGER_NAME)(ctx, cast("CallNext", call_next))

    assert result is None
    record = _decode(logs)[0]
    assert record["event"] == "rpc"
    assert record["method"] == "notifications/initialized"
    assert record["params"] is None
    assert record["request_id"] is None
    assert "result" not in record
    assert record["protocol_version"] == LEGACY


@pytest.mark.asyncio
async def test_rpc_middleware_logs_failed_result_only(logs: list[str]) -> None:
    ctx = _rpc_context(
        params={"name": "search_entities", "arguments": {"query_strings": ["BRCA1"]}},
    )
    error_result = {"content": [{"type": "text", "text": "tool failed"}], "isError": True}

    async def call_next(_ctx: ServerRequestContext[dict[str, Any], Any]) -> dict[str, object]:
        return error_result

    result = await RpcLogMiddleware(logger_name=LOGGER_NAME)(ctx, cast("CallNext", call_next))

    assert result is error_result
    record = _decode(logs)[0]
    assert record["result"] == error_result
    assert "error" not in record
    assert "error_type" not in record


# ---------------------------------------------------------------------------
# End-to-end server logging
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_stateless_http_logs_http_and_rpc_with_trace(logs: list[str]) -> None:
    server = create_server(settings=Settings())
    app = server.http_app(stateless_http=True)

    async with _serve(app) as client:
        response = await client.post(
            "/mcp?foo=bar",
            headers=[*_modern_discover_headers(), ("x-dup", "one"), ("x-dup", "two")],
            json=_modern_discover_body(),
        )
        assert response.status_code == _HTTP_OK
        health = await client.get("/health")
        assert health.status_code == _HTTP_OK

    records = _decode(logs)
    rpc = next(record for record in records if record["event"] == "rpc")
    http_records = [record for record in records if record["event"] == "http"]

    assert rpc["method"] == "server/discover"
    assert rpc["params"] == {"_meta": MODERN_META}
    assert rpc["request_id"] == "d1"
    assert rpc["protocol_version"] == MODERN
    assert "result" not in rpc
    assert rpc["trace_id"] == _TRACE_ID
    assert "tool" not in rpc

    assert len(http_records) == _EXPECTED_HTTP_RECORDS
    discover_http = next(record for record in http_records if record["path"] == "/mcp")
    assert discover_http["method"] == "POST"
    assert discover_http["query_string"] == "foo=bar"
    assert discover_http["status"] == _HTTP_OK
    assert discover_http["peer_ip"] == "192.0.2.10"
    assert discover_http["peer_port"] == _SERVER_PEER_PORT
    assert discover_http["response_body"] is None
    assert discover_http["trace_id"] == _TRACE_ID
    request_headers = cast("list[list[str]]", discover_http["request_headers"])
    assert ["traceparent", _TRACEPARENT] in request_headers
    assert ["x-dup", "one"] in request_headers
    assert ["x-dup", "two"] in request_headers
    assert isinstance(discover_http["response_headers"], list)

    health_http = next(record for record in http_records if record["path"] == "/health")
    assert health_http["method"] == "GET"
    assert health_http["status"] == _HTTP_OK
    assert health_http["response_body"] is None
    assert "trace_id" not in health_http


@pytest.mark.asyncio
async def test_concurrent_requests_keep_their_own_trace_context(logs: list[str]) -> None:
    server = create_server(settings=Settings())
    app = server.http_app(stateless_http=True)
    count = 8

    async with _serve(app) as client:

        async def send_request(index: int) -> None:
            trace_id = f"{index + 1:032x}"
            span_id = f"{index + 1:016x}"
            response = await client.post(
                "/mcp",
                headers=_modern_discover_headers(f"00-{trace_id}-{span_id}-01"),
                json={
                    "jsonrpc": "2.0",
                    "id": f"request-{index}",
                    "method": "server/discover",
                    "params": {"_meta": MODERN_META},
                },
            )
            assert response.status_code == _HTTP_OK

        await asyncio.gather(*(send_request(index) for index in range(count)))

    records = _decode(logs)
    rpc_records = [record for record in records if record["event"] == "rpc"]
    http_records = [record for record in records if record["event"] == "http"]
    assert len(rpc_records) == count
    assert len(http_records) == count

    for index in range(count):
        trace_id = f"{index + 1:032x}"
        request_id = f"request-{index}"
        rpc = next(record for record in rpc_records if record["request_id"] == request_id)
        assert rpc["trace_id"] == trace_id
        assert any(
            record["trace_id"] == trace_id and record["path"] == "/mcp"
            for record in http_records
        )


@pytest.mark.asyncio
async def test_rpc_only_mode_keeps_rpc_trace_without_http_records(logs: list[str]) -> None:
    server = create_server(settings=Settings(http_log_enabled=False))
    app = server.http_app(stateless_http=True)

    async with _serve(app) as client:
        response = await client.post(
            "/mcp",
            headers=_modern_discover_headers(),
            json=_modern_discover_body(),
        )
        assert response.status_code == _HTTP_OK
        health = await client.get("/health")
        assert health.status_code == _HTTP_OK

    records = _decode(logs)
    assert [record["event"] for record in records] == ["rpc"]
    assert records[0]["trace_id"] == _TRACE_ID


@pytest.mark.asyncio
async def test_legacy_initialize_logs_raw_params_and_result(logs: list[str]) -> None:
    server = create_server(settings=Settings(http_log_enabled=False))
    app = server.http_app(stateless_http=True)

    async with _serve(app) as client:
        response = await client.post(
            "/mcp",
            headers={
                "content-type": "application/json",
                "accept": "application/json, text/event-stream",
                "mcp-protocol-version": LEGACY,
            },
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": LEGACY,
                    "capabilities": {},
                    "clientInfo": {"name": "pytest", "version": "0.0.0"},
                },
            },
        )
        assert response.status_code == _HTTP_OK

    record = _decode(logs)[0]
    assert record["event"] == "rpc"
    assert record["method"] == "initialize"
    assert record["request_id"] == 1
    assert record["protocol_version"] == LEGACY
    assert "result" not in record
    assert "era" not in record
    assert "kind" not in record
    assert "outcome" not in record
    assert "ts" in record
    assert "timestamp" not in record
    assert "severity" not in record


@pytest.mark.asyncio
async def test_tool_call_logs_raw_params_without_inferred_tool_field(
    logs: list[str],
    mcp_client_no_jq: object,
) -> None:
    client = cast("Client", mcp_client_no_jq)
    await client.call_tool("search_entities", {"query_strings": ["BRCA1"]})

    records = _decode(logs)
    call = next(
        record
        for record in records
        if record["event"] == "rpc" and record["method"] == "tools/call"
    )
    params = cast("dict[str, object]", call["params"])
    assert params["name"] == "search_entities"
    assert params["arguments"] == {"query_strings": ["BRCA1"]}
    assert "tool" not in call
    assert "era" not in call
    assert "kind" not in call
    assert "outcome" not in call
    assert "message" not in call
    assert "result" not in call


@pytest.mark.asyncio
async def test_pre_dispatch_invalid_rpc_logs_http_response_body(logs: list[str]) -> None:
    server = create_server(settings=Settings(http_log_enabled=True))
    app = server.http_app(stateless_http=True)

    async with _serve(app) as client:
        response = await client.post(
            "/mcp",
            headers={
                "content-type": "application/json",
                "accept": "application/json, text/event-stream",
                "mcp-protocol-version": MODERN,
            },
            content="{not json",
        )
        assert response.status_code == _HTTP_BAD_REQUEST

    records = _decode(logs)
    assert [record["event"] for record in records] == ["http"]
    http_record = records[0]
    assert http_record["status"] == _HTTP_BAD_REQUEST
    assert isinstance(http_record["response_body"], str)
    error = json.loads(cast("str", http_record["response_body"]))
    assert error["error"]["code"] == _JSON_PARSE_ERROR


@pytest.mark.asyncio
async def test_unknown_method_logs_raw_error_fields(logs: list[str]) -> None:
    server = create_server(settings=Settings(http_log_enabled=False))
    app = server.http_app(stateless_http=True)

    async with _serve(app) as client:
        await client.post(
            "/mcp",
            headers=[
                ("content-type", "application/json"),
                ("accept", "application/json, text/event-stream"),
                ("mcp-protocol-version", MODERN),
                ("mcp-method", "tools/bogus"),
            ],
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/bogus",
                "params": {"_meta": MODERN_META},
            },
        )

    record = _decode(logs)[0]
    assert record["event"] == "rpc"
    assert record["method"] == "tools/bogus"
    assert record["error_type"] == "MCPError"
    assert isinstance(record["error"], str)
    assert record["code"] == _METHOD_NOT_FOUND
    assert "result" not in record


@pytest.mark.asyncio
async def test_registered_middleware_toggles(logs: list[str]) -> None:
    both_server = create_server(settings=Settings())
    both_app = both_server.http_app(stateless_http=True)
    trace_index = next(
        index
        for index, middleware in enumerate(both_app.user_middleware)
        if middleware.cls is TraceIdInjectorMiddleware
    )
    http_index = next(
        index
        for index, middleware in enumerate(both_app.user_middleware)
        if middleware.cls is HttpLogMiddleware
    )
    assert trace_index < http_index
    assert any(isinstance(middleware, RpcLogMiddleware) for middleware in both_server._mcp_server.middleware)

    rpc_only_server = create_server(settings=Settings(http_log_enabled=False))
    rpc_only_app = rpc_only_server.http_app(stateless_http=True)
    assert any(middleware.cls is TraceIdInjectorMiddleware for middleware in rpc_only_app.user_middleware)
    assert not any(middleware.cls is HttpLogMiddleware for middleware in rpc_only_app.user_middleware)
    assert any(isinstance(middleware, RpcLogMiddleware) for middleware in rpc_only_server._mcp_server.middleware)

    http_only_server = create_server(settings=Settings(rpc_log_enabled=False))
    http_only_app = http_only_server.http_app(stateless_http=True)
    assert any(middleware.cls is TraceIdInjectorMiddleware for middleware in http_only_app.user_middleware)
    assert any(middleware.cls is HttpLogMiddleware for middleware in http_only_app.user_middleware)
    assert not any(isinstance(middleware, RpcLogMiddleware) for middleware in http_only_server._mcp_server.middleware)

    assert logs == []


@pytest.mark.asyncio
async def test_disabled_logging_emits_nothing(logs: list[str]) -> None:
    server = create_server(settings=Settings(http_log_enabled=False, rpc_log_enabled=False))
    app = server.http_app(stateless_http=True)

    assert not any(middleware.cls is HttpLogMiddleware for middleware in app.user_middleware)
    assert not any(middleware.cls is TraceIdInjectorMiddleware for middleware in app.user_middleware)
    assert not any(isinstance(middleware, RpcLogMiddleware) for middleware in server._mcp_server.middleware)

    async with _serve(app) as client:
        response = await client.get("/health")
        assert response.status_code == _HTTP_OK

    assert logs == []
