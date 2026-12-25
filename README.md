# Open Targets Platform MCP

[![Commit activity](https://img.shields.io/github/commit-activity/m/opentargets/open-targets-platform-mcp)](https://github.com/opentargets/open-targets-platform-mcp/commits)
[![License](https://img.shields.io/github/license/opentargets/open-targets-platform-mcp)](https://github.com/opentargets/open-targets-platform-mcp/blob/main/LICENSE)

> **⚠️ DISCLAIMER: This project is currently experimental and under active development. Features, APIs, and documentation may change without notice ⚠️**

**Model Context Protocol (MCP) server for the [Open Targets Platform API](https://platform.opentargets.org/)**

This package is the official Open Targets Platform MCP server implementation that enables AI assistants to interact with the Open Targets Platform GraphQL API, a comprehensive resource for target-disease associations and drug discovery data.

## Quick Navigation

- [Features](#features)
- [Official MCP Server](#official-mcp-server)
- [Local Deployment](#local-deployment)
- [FastMCP CLI](#fastmcp-cli)
- [Server Settings](#server-settings)
- [Available Tools](#available-tools)
- [Strategy](#strategy)
- [Project Structure](#project-structure)
- [Testing](#testing)
- [Contributing](#contributing)
- [License](#license)

## Features

- 🔍 **Category-Based Schema Access**: Fetch and explore focused subsets of the Open Targets Platform GraphQL schema using category-based subschemas
- 🚀 **Cached Schema**: The GraphQL schema is fetched on the first schema tool call and reused by every later one
- 📊 **Query Execution**: Execute custom GraphQL queries against the Open Targets Platform API
- ⚡ **Batch Query Processing**: Execute the same query multiple times with different parameters efficiently
- 🔎 **Entity Search**: Search for entities across multiple types (targets, diseases, drugs, variants, studies)
- 🛠️ **Single-File Configuration**: Deployment and business settings are configured in `fastmcp.json`
- 🎯 **jq Filtering** (Optional): Server-side JSON processing using [jq](https://jqlang.org/) to reduce token consumption and improve performance. See [jq Filtering](#jq-filtering-optional) for details.

## Official MCP Server

The easiest way to use Open Targets Platform MCP is through the hosted service provided by Open Targets infrastructure at `https://mcp.platform.opentargets.org/mcp`

## Local Deployment

### From a Clone

```bash
# Clone the repository
git clone https://github.com/opentargets/open-targets-platform-mcp.git
cd open-targets-platform-mcp

# Install dependencies
uv sync
```

The repository ships a `fastmcp.json` describing the server source, the deployment, and the business settings. Run it with FastMCP's own CLI:

```bash
# HTTP server on 0.0.0.0:8000, as configured in fastmcp.json
uv run fastmcp run fastmcp.json
```

See [FastMCP CLI](#fastmcp-cli) for development reloads, tool listing and transport overrides.

### Use From Another Project

To use the package without keeping a clone, place two small files in your own directory:

```python
# server.py
from open_targets_platform_mcp.create_server import create_server
```

```json
{
  "source": {
    "path": "server.py",
    "entrypoint": "create_server"
  },
  "deployment": {
    "env": {
      "OTP_MCP_API_CALL_TIMEOUT": "60",
      "OTP_MCP_JQ_ENABLED": "true"
    }
  }
}
```

Every business setting is an environment variable declared in the `deployment.env` block; any variable from the [Server Settings](#server-settings) table can go there, written as a string. Without a `transport` in `deployment`, FastMCP serves stdio, which is what local clients expect; add `"transport": "http"` (with `host` and `port`) to serve HTTP.

Then run it from that directory:

```bash
uvx --from git+https://github.com/opentargets/open-targets-platform-mcp fastmcp run fastmcp.json
```

### Docker Deployment

You can run the MCP server using the official Docker image:

```bash
# Pull the latest image
docker pull ghcr.io/opentargets/open-targets-platform-mcp

# Run with HTTP transport on port 8000
docker run -p 8000:8000 ghcr.io/opentargets/open-targets-platform-mcp
```

The image ships `/app/fastmcp.json` and its command is `fastmcp run fastmcp.json`, which already binds `0.0.0.0:8000`; no environment variables are needed. To change settings, mount a file over the shipped one:

```bash
docker run -p 8000:8000 \
  -v "$PWD/fastmcp.json:/app/fastmcp.json:ro" \
  ghcr.io/opentargets/open-targets-platform-mcp
```

The file's `deployment.env` wins over the container environment: FastMCP writes those values into the process environment before importing the server, overwriting anything `-e` set. So a `-e OTP_MCP_JQ_ENABLED=true` alone has no effect while the file declares `false`; edit the mounted file instead. `-e` only matters for a variable the file leaves out, such as `OTP_MCP_HTTP_BASE_URL`.

## FastMCP CLI

FastMCP's CLI is the only supported entry point; the package itself installs no commands and accepts no flags. All configuration lives in `fastmcp.json`; see [Server Settings](#server-settings) for the variables it declares.

```bash
# Run the server described by fastmcp.json
uv run fastmcp run fastmcp.json

# Reload on file change
uv run fastmcp dev fastmcp.json

# List the server's tools
uv run fastmcp inspect fastmcp.json

# Serve stdio for a local desktop client
uv run fastmcp run fastmcp.json --transport stdio
```

`fastmcp.json` at the repository root is the single configuration file: `source`, `deployment`, and the `deployment.env` block holding every business setting. Edit it in place rather than adding a second file — a variant would have to duplicate the whole `deployment.env` block — and use the CLI's `--transport` flag when a single run needs a different transport.

The shipped file sets `deployment.cwd` to `"."`, which makes the working directory the config file's own directory, so `fastmcp run /path/to/fastmcp.json` works regardless of where you invoke it. If you copy the file elsewhere, keep `"cwd": "."`.

> **Note**: For all FastMCP CLI options, see the [FastMCP documentation](https://gofastmcp.com/patterns/cli#fastmcp-run).

## Server Settings

Business settings are environment variables. `fastmcp.json` at the repository root is the only place they are written down: FastMCP applies its `deployment.env` block before importing the server, so that block is the configuration. Each variable is `OTP_MCP_` followed by the upper-case setting name.

| Environment variable | Default | Description |
|---------------------|---------|-------------|
| `OTP_MCP_API_ENDPOINT` | `https://api.2612.platform.opentargets.org/graphql` | Open Targets Platform GraphQL endpoint |
| `OTP_MCP_API_CALL_TIMEOUT` | `30` | API request timeout in seconds |
| `OTP_MCP_SERVER_NAME` | derived from the package version | Server name shown to clients |
| `OTP_MCP_HTTP_BASE_URL` | unset | Public base URL appended to the HTTP User-Agent |
| `OTP_MCP_STATELESS_HTTP` | `true` | Serve HTTP without sessions |
| `OTP_MCP_RATE_LIMITING_ENABLED` | `false` | Enable request rate limiting |
| `OTP_MCP_RATE_LIMITING_MAX_REQUESTS_PER_SECOND` | `3` | Sustained rate when rate limiting is enabled |
| `OTP_MCP_RATE_LIMITING_BURST_CAPACITY` | `100` | Burst capacity when rate limiting is enabled |
| `OTP_MCP_DETAILED_TIMING_ENABLED` | `false` | Log per-request timing |
| `OTP_MCP_JQ_ENABLED` | `false` | Enable jq filtering (adds a `jq_filter` argument to the query tools) |
| `OTP_MCP_SUBSCHEMA_DEPTH` | `1` | Reference expansion depth for category subschemas; an integer (`0` = none) or `"exhaustive"` |

Every value is a string in the JSON. `OTP_MCP_SERVER_NAME` is derived from the package version and `OTP_MCP_HTTP_BASE_URL` is unset, so the shipped file omits both; add them to `deployment.env` to set them explicitly.

Unknown `OTP_MCP_*` variables are ignored, so a typo silently falls back to the default. The shipped file therefore declares every knob explicitly — keep it that way when editing.

The full shipped file:

```json
{
  "$schema": "https://gofastmcp.com/public/schemas/fastmcp.json/v1.json",
  "source": {
    "path": "src/open_targets_platform_mcp/create_server.py",
    "entrypoint": "create_server"
  },
  "deployment": {
    "cwd": ".",
    "transport": "http",
    "host": "0.0.0.0",
    "port": 8000,
    "env": {
      "OTP_MCP_API_ENDPOINT": "https://api.2612.platform.opentargets.org/graphql",
      "OTP_MCP_API_CALL_TIMEOUT": "30",
      "OTP_MCP_STATELESS_HTTP": "true",
      "OTP_MCP_RATE_LIMITING_ENABLED": "false",
      "OTP_MCP_RATE_LIMITING_MAX_REQUESTS_PER_SECOND": "3",
      "OTP_MCP_RATE_LIMITING_BURST_CAPACITY": "100",
      "OTP_MCP_DETAILED_TIMING_ENABLED": "false",
      "OTP_MCP_JQ_ENABLED": "false",
      "OTP_MCP_SUBSCHEMA_DEPTH": "1"
    }
  }
}
```

**Example** — jq filtering, a longer timeout and a deeper subschema. Change only the matching entries inside the `deployment.env` block above:

```json
"env": {
  "OTP_MCP_API_CALL_TIMEOUT": "60",
  "OTP_MCP_JQ_ENABLED": "true",
  "OTP_MCP_SUBSCHEMA_DEPTH": "2"
}
```

The `deployment` section is owned by FastMCP. The shipped values are:

| Key | Shipped value | Description |
|-----|---------------|-------------|
| `transport` | `http` | One of `stdio`, `http`, `sse`, `streamable-http` |
| `host` | `0.0.0.0` | HTTP bind host (HTTP transports only) |
| `port` | `8000` | HTTP port (HTTP transports only) |
| `cwd` | `.` | Working directory; `"."` makes it the config file's own directory |
| `env` | see the table above | Environment applied before the server is imported |

## Available Tools

The MCP server provides the following tools:

1. **`get_open_targets_graphql_schema`**: Fetch category-based subschemas from the Open Targets Platform API, including detailed documentation for relevant types and fields
2. **`get_type_dependencies`**: Explore schema type relationships by fetching the exact GraphQL SDL (Schema Definition Language) subset for specified types and all their recursively reachable dependencies
3. **`query_open_targets_graphql`**: Execute GraphQL queries to retrieve data about targets, diseases, drugs, and their associations
4. **`batch_query_open_targets_graphql`**: Execute the same GraphQL query multiple times with different variable sets for efficient batch processing
5. **`search_entities`**: Search for entities across multiple types (targets, diseases, drugs, variants, studies) and retrieve their standardized IDs

## Strategy

The MCP server implements a 3-step workflow that guides the LLM to efficiently retrieve data from the Open Targets Platform:

### Step 1: Learn Query Structure from Schema

The LLM calls `get_open_targets_graphql_schema` with specific categories (e.g., "targets", "drug-mechanisms") to retrieve a focused subset of the schema. This provides detailed documentation for relevant types and fields, enabling the LLM to construct valid queries without being overwhelmed by the entire schema. The schema also includes specific guidance on how to properly declare GraphQL variables to avoid variable resolution errors.

If deeper or more specific schema exploration is needed, the LLM can fall back to the `get_type_dependencies` tool to fetch the exact dependency tree and SDL subset for one or more specific types.

**Key entity types include:**

- **Targets/Genes**: Use ENSEMBL IDs (e.g., `ENSG00000139618` for BRCA2)
- **Diseases**: Use EFO/MONDO IDs (e.g., `MONDO_0007254` for breast cancer)
- **Drugs**: Use ChEMBL IDs (e.g., `CHEMBL25` for aspirin)
- **Variants**: Use "chr_pos_ref_alt" format or rsIDs

### Step 2: Resolve Identifiers (if needed)

When a user query contains common names (gene symbols, disease names, drug names), the LLM uses `search_entities` to convert them to standardized IDs required by the API.

### Step 3: Execute Query

The LLM constructs and executes GraphQL queries using:
- Standardized IDs from Step 2
- Query structure from the schema
- **jq filters** (optional, when enabled) to extract only requested fields, minimizing token consumption


**Tool selection:**
- `query_open_targets_graphql` for single queries
- `batch_query_open_targets_graphql` for multiple identical queries with different parameters (reduces latency and tokens)

### jq Filtering (Optional)

The MCP server supports optional server-side JSON processing using jq expressions. This feature is **disabled by default**; enable it by setting `OTP_MCP_JQ_ENABLED` to `"true"` in the `deployment.env` block of `fastmcp.json`.

#### Enable jq Filtering When:
- You want to reduce token consumption by extracting only specific fields from API responses
- Working with large API responses where only a subset of data is needed
- The calling LLM is proficient at tool calling and can reliably construct jq filters

#### Disable jq Filtering When:
- Simplicity is preferred over optimization
- Working with straightforward queries that don't benefit from filtering
- The LLM should receive complete API responses

#### How jq Filtering Works

When jq filtering is enabled, the query tools expose a `jq_filter` parameter. The jq filter is applied server-side before the response is returned, extracting only the relevant data and discarding unnecessary fields.

**Example:** To extract only the gene symbol and ID from a target query:

```jq
jq_filter: ".data.target | {id, symbol: .approvedSymbol}"
```

This significantly reduces token consumption by returning only the requested fields instead of the full API response.

## Testing

The test suite is built around two guiding principles:

**1. Test at the highest meaningful level.**
Tests exercise the server through the [fastmcp](https://gofastmcp.com/) in-process client (`Client.call_tool()`), the same interface an LLM uses at runtime. This makes every test a near-system test: tool registration, argument validation, description generation, and response serialisation are all covered as a single end-to-end path, rather than testing internal functions in isolation.

**2. Use GraphQL replay instead of live network calls.**
Real API responses are recorded once into a cassette file (`test/fixtures/generated/graphql_cassette.json`) by running the generator script against the live API. During normal test runs the cassette is replayed deterministically, so tests are fast, reproducible, and do not depend on network availability. The cassette is regenerated intentionally when new queries are needed:

```bash
uv run python scripts/generate_fixtures.py
```

To run tests against the live API instead of the cassette:

```bash
uv run python -m pytest --live
```

## Development model

One long-lived branch, `main`; everything else is a short-lived branch merged via PR.

- **Staging** — every push to `main` runs `.github/workflows/staging.yaml`, which pushes a `:staging` image.
- **Release** — a `20YY.MM.patch` tag on `main` runs `.github/workflows/release.yaml`, which pushes `:latest` and `:<tag>` images.

The version is derived from git tags at build time (`uv-dynamic-versioning` / `git describe`), not stored in a file. Tags mirror the targeted Open Targets Platform release (`2026.12.0` ↔ 26.12): a tagged build reports the tag; a build after a release reports `<last>.postN.dev0+<sha>`, e.g. `2026.12.0.post7.dev0+ab12cd3`; with no reachable tag it falls back to `0.0.0`.

To release, verify the change on staging, then tag and push the verified commit:

```bash
git tag 2026.12.0
git push origin 2026.12.0
```

## Contributing

Contributions are welcome! Please open an issue or submit a pull request on the [GitHub repository](https://github.com/opentargets/open-targets-platform-mcp).

## License

This project is licensed under the terms of the license specified in [LICENSE](LICENSE).
