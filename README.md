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
- [Structured Logging](#structured-logging)
- [Available Tools](#available-tools)
- [Strategy](#strategy)
- [Testing](#testing)
- [Development model](#development-model)
- [Contributing](#contributing)
- [License](#license)

## Features

- 🔍 **Category-Based Schema Access**: Fetch and explore focused subsets of the Open Targets Platform GraphQL schema using category-based subschemas
- 🚀 **Cached Schema**: The GraphQL schema is fetched on the first schema tool call and reused by every later one
- 📊 **Query Execution**: Execute custom GraphQL queries against the Open Targets Platform API
- ⚡ **Batch Query Processing**: Execute the same query multiple times with different parameters efficiently
- 🔎 **Entity Search**: Search for entities across multiple types (targets, diseases, drugs, variants, studies)
- 🛠️ **Configurable Settings**: Business settings come from `OTP_MCP_*` environment variables; see [SETTINGS.md](SETTINGS.md)
- 📝 **Structured Logging**: Single-line JSON logs for raw HTTP and RPC observations, with configurable full templates, built-in defaults, and `traceparent` correlation; see [LOGGING.md](LOGGING.md)
- 🎯 **jq Filtering** (Optional): Server-side JSON processing using [jq](https://jqlang.org/) to reduce token consumption and improve performance. See [jq Filtering](#jq-filtering-optional) for details.

## Official MCP Server

The easiest way to use Open Targets Platform MCP is through the hosted service provided by Open Targets infrastructure at `https://mcp.platform.opentargets.org/mcp`.

## Local Deployment

All three methods launch `otp-mcp`, a thin wrapper around `fastmcp run` that uses the defaults in the packaged [`fastmcp.json`](src/open_targets_platform_mcp/fastmcp.json). Business settings come from `OTP_MCP_*` environment variables documented in [SETTINGS.md](SETTINGS.md).

### Via uvx

```bash
uvx --from git+https://github.com/opentargets/open-targets-platform-mcp otp-mcp
```

### Docker

```bash
docker pull ghcr.io/opentargets/open-targets-platform-mcp
docker run -p 8000:8000 ghcr.io/opentargets/open-targets-platform-mcp --host 0.0.0.0
```

### From a Clone

```bash
git clone https://github.com/opentargets/open-targets-platform-mcp.git
cd open-targets-platform-mcp
uv sync
uv run otp-mcp
```

The Docker command overrides the bind host to `0.0.0.0` so the published port reaches the container.

## FastMCP CLI

`otp-mcp` forwards its arguments to `fastmcp run` with the packaged [`fastmcp.json`](src/open_targets_platform_mcp/fastmcp.json), so custom deployments can use FastMCP's CLI options, alternative config files, or environment settings:

- **Deployment arguments** override the config's `deployment` fields (CLI flags > `fastmcp.json` > FastMCP defaults), for example `uv run otp-mcp --port 9000`, `uv run otp-mcp --transport stdio`, or `docker run -p 9000:9000 ghcr.io/opentargets/open-targets-platform-mcp --host 0.0.0.0 --port 9000`.
- **Alternative config file**: run FastMCP's CLI with another config path, for example `uv run fastmcp run path/to/other.fastmcp.json`. [`prod.fastmcp.json`](src/open_targets_platform_mcp/prod.fastmcp.json) is kept as the production reference and includes the Google Cloud Logging templates and logging toggles used with Cloud Run; see the [FastMCP project configuration documentation](https://gofastmcp.com/deployment/server-configuration) for the format.
- **Business settings**: the canonical `fastmcp.json` leaves `deployment.env` empty, so `OTP_MCP_*` values come from the process environment, for example `OTP_MCP_JQ_ENABLED=true uv run otp-mcp` or `docker run -e OTP_MCP_JQ_ENABLED=true ...`; see [SETTINGS.md](SETTINGS.md).
- **Development tools**: `fastmcp dev inspector` and `fastmcp inspect` take the config path explicitly, for example `uv run fastmcp dev inspector src/open_targets_platform_mcp/fastmcp.json`. `fastmcp run` auto-detects only a `fastmcp.json` in the current working directory; configs in subdirectories or with other names must be passed explicitly.

> **Note**: For all FastMCP CLI options, see the [FastMCP documentation](https://gofastmcp.com/patterns/cli#fastmcp-run).

## Structured Logging

The server writes one single-line JSON object to stdout for every HTTP request and every dispatched MCP RPC message. Middleware captures raw observed fields only; full per-event templates define the output schema and are compiled at startup into Pydantic data classes. Built-in default templates preserve the default payloads, while `OTP_MCP_HTTP_LOG_TEMPLATE` and `OTP_MCP_RPC_LOG_TEMPLATE` can override them. HTTP and RPC logging are controlled independently by `OTP_MCP_HTTP_LOG_ENABLED` and `OTP_MCP_RPC_LOG_ENABLED`.

The trace ID from inbound W3C `traceparent` headers is attached to both HTTP and RPC records. Uvicorn's default HTTP access log is disabled so stdout contains only the structured JSON records. The production reference [`prod.fastmcp.json`](src/open_targets_platform_mcp/prod.fastmcp.json) shows the Google Cloud Run setup with Cloud Logging field mappings and HTTP logging disabled because Cloud Run already records HTTP requests.

See [LOGGING.md](LOGGING.md) for payload fields, template syntax, trace propagation, and deployment details; logging environment variables are listed in [SETTINGS.md](SETTINGS.md).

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

The LLM calls `get_open_targets_graphql_schema` with specific categories (e.g., `"clinical-genetics"`, `"drug-mechanisms"`) to retrieve a focused subset of the schema. This provides detailed documentation for relevant types and fields, enabling the LLM to construct valid queries without being overwhelmed by the entire schema. The schema also includes specific guidance on how to properly declare GraphQL variables to avoid variable resolution errors.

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

## jq Filtering (Optional)

The MCP server supports optional server-side JSON processing using jq expressions. This feature is **disabled by default**; enable it by setting `OTP_MCP_JQ_ENABLED` to `"true"` in the environment.

### Enable jq Filtering When:
- You want to reduce token consumption by extracting only specific fields from API responses
- Working with large API responses where only a subset of data is needed
- The calling LLM is proficient at tool calling and can reliably construct jq filters

### Disable jq Filtering When:
- Simplicity is preferred over optimization
- Working with straightforward queries that don't benefit from filtering
- The LLM should receive complete API responses

### How jq Filtering Works

When jq filtering is enabled, the query tools expose a `jq_filter` parameter. The jq filter is applied server-side before the response is returned, extracting only the relevant data and discarding unnecessary fields.

**Example:** To extract only the gene symbol and ID from a target query:

```jq
jq_filter: ".data.target | {id, symbol: .approvedSymbol}"
```

This significantly reduces token consumption by returning only the requested fields instead of the full API response.

## Testing

Tests drive the server through [FastMCP](https://gofastmcp.com/)'s in-process client (`Client.call_tool()`)—the same interface an LLM uses at runtime—and replay recorded GraphQL responses from `test/fixtures/generated/graphql_cassette.json`, so runs are deterministic and need no network. Regenerate the cassette when queries change:

```bash
uv run python scripts/generate_fixtures.py
```

Run against the live API instead of the cassette:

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
