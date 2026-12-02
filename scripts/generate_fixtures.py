"""Run this script once to capture real API responses into fixture files.

    uv run python scripts/generate_fixtures.py

Reads queries from queries.json, which sits next to this script.
Writes:
  test/fixtures/generated/graphql_cassette.json  – stored query/response pairs
  test/fixtures/generated/schema.graphql          – full schema SDL

Both output files are auto-generated and must not be edited manually.

Every input, output and the API endpoint has a default that matches this
repository layout, and each can be overridden on the command line. Run with
--help to see the options.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from gql import Client, GraphQLRequest
from gql.transport.aiohttp import AIOHTTPTransport
from gql.transport.exceptions import TransportQueryError
from graphql import print_ast, print_schema

DEFAULT_API_URL = "https://api.platform.opentargets.org/api/v4/graphql"
DEFAULT_TIMEOUT = 30.0

_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SCRIPT_DIR.parent
_FIXTURES_DIR = _REPO_ROOT / "test" / "fixtures" / "generated"

DEFAULT_QUERIES_PATH = _SCRIPT_DIR / "queries.json"
DEFAULT_CASSETTE_PATH = _FIXTURES_DIR / "graphql_cassette.json"
DEFAULT_SCHEMA_SDL_PATH = _FIXTURES_DIR / "schema.graphql"

_COMMENT = "AUTO-GENERATED — DO NOT EDIT MANUALLY. Regenerate with: uv run python scripts/generate_fixtures.py"


def _load_queries(queries_path: Path) -> list[dict]:
    with queries_path.open() as f:
        return json.load(f)["queries"]


async def _run(
    *,
    api_url: str,
    queries_path: Path,
    cassette_path: Path,
    schema_sdl_path: Path,
    timeout: float,
) -> None:
    transport = AIOHTTPTransport(
        url=api_url,
        headers={"Content-Type": "application/json", "User-Agent": "otp-mcp-fixture-gen/0"},
        timeout=timeout,
    )

    queries = _load_queries(queries_path)
    records: list[dict] = []

    # --- Data queries ---
    async with Client(transport=transport) as session:
        for entry in queries:
            label = entry["label"]
            query_str = entry["query"]
            variables = entry.get("variables")
            expect_error = entry.get("expect_error", False)

            print(f"Fetching: {label} ...", end=" ", flush=True)
            request = GraphQLRequest(query_str, variable_values=variables)
            try:
                response = await session.execute(request)
                if expect_error:
                    print(f"WARNING — expected error but got success: {json.dumps(response)[:120]}")
                else:
                    print("OK")
                    print(f"  result: {json.dumps(response)[:200]}")
                records.append(
                    {
                        "request": {"query": print_ast(request.document), "variables": variables},
                        "response": response,
                    },
                )
            except TransportQueryError as exc:
                if not expect_error:
                    print(f"WARNING — unexpected error: {exc}")
                else:
                    print("OK (error recorded)")
                records.append(
                    {
                        "request": {"query": print_ast(request.document), "variables": variables},
                        "response": {
                            "_error": str(exc),
                            "_error_type": type(exc).__qualname__,
                        },
                    },
                )

    cassette_doc = {"_comment": _COMMENT, "records": records}
    with cassette_path.open("w") as f:
        json.dump(cassette_doc, f, indent=2)
    print(f"\nSaved cassette → {cassette_path}")

    # --- Schema ---
    print("Fetching schema ...", end=" ", flush=True)
    schema_client = Client(transport=transport, fetch_schema_from_transport=True)
    async with schema_client:
        schema = schema_client.schema
        if schema is None:
            raise RuntimeError("Failed to fetch schema")
        sdl = print_schema(schema)
        schema_sdl_path.write_text(f"# {_COMMENT}\n\n{sdl}", encoding="utf-8")
    print("OK")
    print(f"Saved schema SDL → {schema_sdl_path}  ({len(sdl):,} chars)")


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Capture live Open Targets Platform API responses into test fixtures.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--api-url",
        default=DEFAULT_API_URL,
        help="GraphQL endpoint to record from.",
    )
    parser.add_argument(
        "--queries",
        type=Path,
        default=DEFAULT_QUERIES_PATH,
        help="JSON file listing the queries to record.",
    )
    parser.add_argument(
        "--cassette",
        type=Path,
        default=DEFAULT_CASSETTE_PATH,
        help="Output path for the recorded query/response pairs.",
    )
    parser.add_argument(
        "--schema",
        type=Path,
        default=DEFAULT_SCHEMA_SDL_PATH,
        help="Output path for the full schema SDL.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help="Per-request timeout in seconds.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    """Parse command-line arguments and record fixtures from the live API."""
    args = _parse_args(argv)
    asyncio.run(
        _run(
            api_url=args.api_url,
            queries_path=args.queries,
            cassette_path=args.cassette,
            schema_sdl_path=args.schema,
            timeout=args.timeout,
        ),
    )


if __name__ == "__main__":
    main()
