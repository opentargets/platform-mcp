# Settings

Business settings are `OTP_MCP_*` environment variables; defaults live in `Settings` (`settings.py`). The canonical [`fastmcp.json`](src/open_targets_platform_mcp/fastmcp.json) leaves `deployment.env` empty, so values come only from the process environment. See [README.md](README.md#fastmcp-cli) for launching the server.

## Server Settings

| Environment variable | Default | Description |
|---------------------|---------|-------------|
| `OTP_MCP_API_ENDPOINT` | `https://api.2612.platform.opentargets.org/graphql` | Open Targets Platform GraphQL endpoint |
| `OTP_MCP_API_CALL_TIMEOUT` | `30` | API request timeout in seconds |
| `OTP_MCP_SERVER_NAME` | derived from the package version | Server name shown to clients |
| `OTP_MCP_HTTP_BASE_URL` | unset | Public base URL appended to the HTTP User-Agent |
| `OTP_MCP_RATE_LIMITING_ENABLED` | `false` | Enable request rate limiting |
| `OTP_MCP_RATE_LIMITING_MAX_REQUESTS_PER_SECOND` | `3` | Sustained rate when rate limiting is enabled |
| `OTP_MCP_RATE_LIMITING_BURST_CAPACITY` | `100` | Burst capacity when rate limiting is enabled |
| `OTP_MCP_DETAILED_TIMING_ENABLED` | `false` | Log per-request timing |
| `OTP_MCP_JQ_ENABLED` | `false` | Enable jq filtering (adds a `jq_filter` argument to the query tools) |
| `OTP_MCP_SUBSCHEMA_DEPTH` | `1` | Reference expansion depth for category subschemas; an integer (`0` = none) or `"exhaustive"` |

`OTP_MCP_SERVER_NAME` is derived from the package version and `OTP_MCP_HTTP_BASE_URL` defaults to unset; set them explicitly if needed. Unknown `OTP_MCP_*` variables are ignored, so a typo silently falls back to the default.

## FastMCP config reference

[`fastmcp.json`](src/open_targets_platform_mcp/fastmcp.json) is the canonical config: it points at `server.py` beside it, sets local deployment defaults (`http`, `127.0.0.1:8000`), and leaves `deployment.env` empty; it ships in the wheel as package data. [`prod.fastmcp.json`](src/open_targets_platform_mcp/prod.fastmcp.json) is kept as a reference for the production parameter values. Both follow the FastMCP `fastmcp.json` v1 format; see the [FastMCP project configuration documentation](https://gofastmcp.com/deployment/server-configuration) for details.

Production Docker example, passing the values from `prod.fastmcp.json` through the environment:

```bash
docker run -p 8000:8000 \
  -e OTP_MCP_RATE_LIMITING_ENABLED=true \
  -e OTP_MCP_RATE_LIMITING_MAX_REQUESTS_PER_SECOND=500 \
  -e OTP_MCP_RATE_LIMITING_BURST_CAPACITY=5000 \
  -e OTP_MCP_DETAILED_TIMING_ENABLED=true \
  -e OTP_MCP_HTTP_BASE_URL=https://mcp.platform.opentargets.org \
  ghcr.io/opentargets/open-targets-platform-mcp --host 0.0.0.0
```
