# Structured Logging

The server writes raw, single-line JSON records to stdout for HTTP transport traffic and MCP RPC dispatch. The design keeps observation separate from presentation:

- middleware produces a flat dict containing only directly observed values;
- full per-event templates define the complete output schema;
- each template is compiled at startup into a recursive Pydantic data class.

Built-in default templates preserve the standard JSON output when no environment template is configured.

## Capture layers

Three middleware components are registered by `create_server()` in `src/open_targets_platform_mcp/server.py`:

1. **`TraceIdInjectorMiddleware`** (ASGI)
   - Parses inbound trace headers for every HTTP request.
   - Stores the resulting `TraceContext` on the ASGI request scope (`scope["otp_trace"]`).
   - Registered whenever HTTP or RPC logging is enabled.

2. **`HttpLogMiddleware`** (ASGI)
   - Records every HTTP request, regardless of path or status: transport metadata, raw request/response headers, status, timing, and the raw response body for non-2xx responses.
   - Emits one flat payload dict to the logger.
   - Registered when `OTP_MCP_HTTP_LOG_ENABLED=true`.
   - Placed inside the trace injector so it can read the scope trace context.

3. **`RpcLogMiddleware`** (MCP SDK `ServerMiddleware`)
   - Wraps every dispatched JSON-RPC request and notification across both protocol revisions.
   - Reads trace context from the Starlette `Request` carried on `ServerRequestContext.request`.
   - Emits one flat payload dict to the logger.
   - Registered when `OTP_MCP_RPC_LOG_ENABLED=true`.

The two logging middlewares are independent. HTTP logging can be enabled while RPC logging is disabled and vice versa. When both toggles are false, no logging middleware is registered and the named logger is disabled.

FastMCP's built-in `LoggingMiddleware` and `DetailedTimingMiddleware` are not used: the former does not provide a uniform raw dispatch boundary, and the latter duplicates `duration_ms` already recorded by our middleware.

## Output and Python logging

- Logger name: `open_targets_platform_mcp` (defined in `server.py`).
- Handler: `StructuredStreamHandler` writing to stdout.
- Formatter: `StructuredFormatter`, which reads a dict payload passed directly to `logger.info(payload)` and encodes it with `JsonEncoder`.
- Middleware receives the logger name via its constructor and resolves it with standard `logging.getLogger(logger_name)`.
- Uvicorn's built-in HTTP access log is disabled by the HTTP runner wrapper in `server.py` (`uvicorn_config={"access_log": False}`) to avoid duplicate, non-JSON request lines. Other FastMCP/Uvicorn startup and error logs remain on stderr.
- No log prefixes, no synthetic `message`/`severity`/`level` fields.

## Middleware payload dict

Every emitted payload dict has these common keys:

| Key | Meaning |
|---|---|
| `ts` | UTC ISO 8601 timestamp when the record is emitted |
| `event` | `"http"` or `"rpc"` |
| event-specific keys | Raw observed values; see below |
| `trace_id` | Present only when an inbound trace header supplied one |

Only the trace ID is retained from the inbound `traceparent` header; its span ID and sampling flag are validated as part of the header format but are not output. No inferred or synthetic fields are added. Raw keys such as `params` are preserved as received; query-side consumers can compose their own classifications.

### HTTP payload keys

- `method` — HTTP method from the ASGI scope
- `path` — request path
- `query_string` — raw query bytes decoded as Latin-1
- `status` — response HTTP status, or `null` if the app raised before sending a response
- `duration_ms` — measured ASGI request duration
- `peer_ip`, `peer_port` — socket peer from `scope["client"]` (`null` when unavailable)
- `request_headers` — `[[name, value], ...]` in received order, preserving duplicates and original case; bytes decoded as Latin-1
- `response_headers` — `[[name, value], ...]` in sent order, preserving duplicates; `null` if no response started
- `response_body` — raw response body decoded as UTF-8 (replacement characters on invalid UTF-8) for non-2xx responses; `null` for 2xx responses or when no response started
- `trace_id` — from the ASGI scope trace context when supplied

Notes:

- HTTP request and response bodies are not logged on successful responses.
- Headers and failed response bodies are logged in full with no redaction; do not expose secrets in headers/errors if that is a concern for your deployment.
- The middleware does not parse or transform request bodies.

### RPC payload keys

- `method` — JSON-RPC method
- `params` — raw inbound params mapping, or `null`
- `request_id` — raw JSON-RPC id; `null` for notifications
- `protocol_version` — negotiated/inbound protocol version
- `duration_ms` — measured dispatch duration
- On success: `result` is omitted
- On a returned failed result (`isError: true`): `result` contains the raw failed result object
- On a raised exception: `error_type` (exception class name), `error` (stringified exception), and `code` when the exception has a non-null `code` attribute
- `trace_id` — from the HTTP request scope when the transport is HTTP

Notes:

- Successful RPC results are omitted to avoid duplicating large payloads already serialized into the response.
- Only messages that reach MCP dispatch are logged. Invalid JSON, malformed envelopes, bad protocol headers/`_meta`, or other pre-dispatch rejections never reach `RpcLogMiddleware`; if HTTP logging is enabled, they are visible on the `http` record via `status` and the non-2xx `response_body`.
- Notifications have `request_id: null`; some notification validation failures are swallowed inside the SDK and therefore appear as a normally completed record without error fields.
- On stdio or other non-HTTP transports there is no Starlette request scope, so trace fields are absent while RPC logging still works.

## Trace propagation

- `traceparent` (W3C) carries inbound trace context. Invalid or absent headers produce no `trace_id`.
- The injector stores a `TraceContext` on the ASGI scope with key `otp_trace`.
- `HttpLogMiddleware` reads it from its scope.
- `RpcLogMiddleware` reads it from `ctx.request.scope` for HTTP transports.
- Because trace data lives on the per-request ASGI scope, concurrent requests are isolated without relying on ContextVar task inheritance.

## Settings

Logging settings are standard `OTP_MCP_*` variables (also listed in [`SETTINGS.md`](SETTINGS.md)):

| Environment variable | Default | Description |
|---|---|---|
| `OTP_MCP_HTTP_LOG_ENABLED` | `true` | Register `HttpLogMiddleware` and emit one record per HTTP request |
| `OTP_MCP_RPC_LOG_ENABLED` | `true` | Register `RpcLogMiddleware` and emit one record per dispatched RPC message |
| `OTP_MCP_HTTP_LOG_TEMPLATE` | built-in full template | Full JSON output template for `http` records |
| `OTP_MCP_RPC_LOG_TEMPLATE` | built-in full template | Full JSON output template for `rpc` records |

The built-in defaults are `DEFAULT_HTTP_LOG_TEMPLATE` and `DEFAULT_RPC_LOG_TEMPLATE` in `settings.py`. They map every key listed above to `${key}`, preserving the raw schema when no environment template is set.

Template option values are plain JSON objects (validated by Pydantic as a mapping from string keys). They are validated when settings are loaded and compiled independently at server startup for HTTP and RPC into generated Pydantic record classes. Compilation is recursive: every nested template object becomes its own generated Pydantic data class, with concrete annotations for template-derived fields (including generated nested classes as field types). Compilation emits the record classes and their constructors at startup. If both environment variables contain the same JSON, two independent record class trees are created.

A compiled record class is a real Pydantic data class and can be instantiated directly with output field values:

```python
record_class = compile_template(settings.http_log_template, name="HttpLogRecord")
record = record_class(timestamp="...", event="http", meta={"method": "POST"})
record.model_dump(exclude_unset=True)
```

Passing a mapping for a nested template field validates it into the generated nested record class. The encoder selects the template from the payload's `event` key, calls the compiled class's generated `from_dict(payload)` method, and serializes the resulting Pydantic instance with `model_dump(exclude_unset=True)`.

## Payload templates

A template is a full definition of the output record. It is a JSON object whose keys are the exact top-level output keys, configured with `OTP_MCP_HTTP_LOG_TEMPLATE` and `OTP_MCP_RPC_LOG_TEMPLATE`, and compiled at startup. Unmentioned middleware payload keys are not copied into the output. Use the built-in default templates as the starting point when customizing.

### Syntax

```json
{
  "timestamp": "${ts}",
  "trace": "traces/${trace_id}",
  "service": "${env:LOG_SERVICE}",
  "params": "${params}",
  "literal_null": null,
  "method": "${method}"
}
```

- String values substitute `${field}` from the middleware payload dict and `${env:NAME}` from the process environment.
  - If a string is exactly one placeholder (for example `"${params}"` or `"${status}"`), the original value and type (object, bool, number, etc.) are preserved.
  - If placeholders are mixed with literal text, values are converted to strings; missing placeholders become empty strings.
  - Missing environment variables resolve to empty strings.
- Exact placeholders missing from the middleware payload leave an object field unset (omitted from the serialized record); inside a JSON array they resolve to `null`.
- Non-string scalar JSON values — written literally, including `null`.
- Nested JSON objects — compiled recursively into their own generated Pydantic record classes; placeholders and nested objects inside them resolve with the same rules.
- JSON arrays — compiled item by item. Objects inside arrays also become generated record classes; homogeneous arrays are typed with that record class, while mixed arrays fall back to `list[object]`.
- Because middleware omits absent optional keys (such as `trace_id` when no trace header arrived), placeholders for those keys remain unset and are omitted from the output; use a literal `null` if a key must always appear.

### Default HTTP template

```json
{
  "ts": "${ts}",
  "event": "${event}",
  "method": "${method}",
  "path": "${path}",
  "query_string": "${query_string}",
  "status": "${status}",
  "duration_ms": "${duration_ms}",
  "peer_ip": "${peer_ip}",
  "peer_port": "${peer_port}",
  "request_headers": "${request_headers}",
  "response_headers": "${response_headers}",
  "response_body": "${response_body}",
  "trace_id": "${trace_id}"
}
```

### Default RPC template

```json
{
  "ts": "${ts}",
  "event": "${event}",
  "method": "${method}",
  "params": "${params}",
  "request_id": "${request_id}",
  "protocol_version": "${protocol_version}",
  "duration_ms": "${duration_ms}",
  "result": "${result}",
  "error_type": "${error_type}",
  "error": "${error}",
  "code": "${code}",
  "trace_id": "${trace_id}"
}
```

### Example: Google Cloud Logging RPC template

For Google Cloud Logging, map the common fields to Cloud Logging keys while listing every RPC output field explicitly:

```json
{
  "timestamp": "${ts}",
  "logging.googleapis.com/trace": "projects/${env:GOOGLE_CLOUD_PROJECT}/traces/${trace_id}",
  "event": "${event}",
  "method": "${method}",
  "params": "${params}",
  "request_id": "${request_id}",
  "protocol_version": "${protocol_version}",
  "duration_ms": "${duration_ms}",
  "result": "${result}",
  "error_type": "${error_type}",
  "error": "${error}",
  "code": "${code}"
}
```

On Google Cloud Run, `GOOGLE_CLOUD_PROJECT` is normally provided by the runtime. If it is unset, `${env:GOOGLE_CLOUD_PROJECT}` resolves to an empty string, so ensure the variable is available when trace correlation matters.

### Example: HTTP/RPC-specific field names

Use separate full templates when the same payload key should map differently per event type:

```bash
OTP_MCP_HTTP_LOG_TEMPLATE='{"timestamp": "${ts}", "http.method": "${method}", "path": "${path}"}'
OTP_MCP_RPC_LOG_TEMPLATE='{"timestamp": "${ts}", "rpc.method": "${method}", "params": "${params}"}'
```

## Production example

[`prod.fastmcp.json`](src/open_targets_platform_mcp/prod.fastmcp.json) is the deployment reference for production values on Google Cloud Run, including Google Cloud Logging templates and the HTTP/RPC logging toggles. HTTP logging is disabled there because Cloud Run already records HTTP request metadata, while RPC logging stays enabled and carries trace identifiers through its template fields.

```bash
HTTP_LOG_TEMPLATE='{"timestamp": "${ts}", "logging.googleapis.com/trace": "projects/${env:GOOGLE_CLOUD_PROJECT}/traces/${trace_id}", "event": "${event}", "method": "${method}", "path": "${path}", "query_string": "${query_string}", "status": "${status}", "duration_ms": "${duration_ms}", "peer_ip": "${peer_ip}", "peer_port": "${peer_port}", "request_headers": "${request_headers}", "response_headers": "${response_headers}", "response_body": "${response_body}"}'
RPC_LOG_TEMPLATE='{"timestamp": "${ts}", "logging.googleapis.com/trace": "projects/${env:GOOGLE_CLOUD_PROJECT}/traces/${trace_id}", "event": "${event}", "method": "${method}", "params": "${params}", "request_id": "${request_id}", "protocol_version": "${protocol_version}", "duration_ms": "${duration_ms}", "result": "${result}", "error_type": "${error_type}", "error": "${error}", "code": "${code}"}'

docker run -p 8000:8000 \
  -e OTP_MCP_RATE_LIMITING_ENABLED=true \
  -e OTP_MCP_RATE_LIMITING_MAX_REQUESTS_PER_SECOND=500 \
  -e OTP_MCP_RATE_LIMITING_BURST_CAPACITY=5000 \
  -e OTP_MCP_HTTP_LOG_TEMPLATE="$HTTP_LOG_TEMPLATE" \
  -e OTP_MCP_RPC_LOG_TEMPLATE="$RPC_LOG_TEMPLATE" \
  -e OTP_MCP_HTTP_LOG_ENABLED=false \
  -e OTP_MCP_RPC_LOG_ENABLED=true \
  -e OTP_MCP_HTTP_BASE_URL=https://mcp.platform.opentargets.org \
  ghcr.io/opentargets/open-targets-platform-mcp --host 0.0.0.0
```

For local development the defaults (`OTP_MCP_HTTP_LOG_ENABLED=true`, `OTP_MCP_RPC_LOG_ENABLED=true`, built-in full templates) emit raw JSON records for both HTTP and RPC events.

## Operational notes

- **Synchronous serialization**: `JsonEncoder.encode()` and stdout writes run on the server event loop. Successful RPC results and successful HTTP bodies are omitted to keep the common path small, but failed RPC results and non-2xx response bodies can still be large.
- **Pre-dispatch visibility**: pre-dispatch rejections are only visible through the HTTP record's `status` and `response_body` (when HTTP logging is enabled); they do not produce an RPC record.
- **No redaction**: headers, failed response bodies, and RPC params/failed results are logged as observed. Configure retention/access controls at the log platform if needed.
- **Templates are startup-only**: changing environment variables or templates requires restarting the server; malformed templates fail startup. Template compilation generates the Pydantic record classes and their constructors once; per-record work is direct field construction and Pydantic serialization.
