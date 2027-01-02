# ruff: noqa: INP001
"""Tests that the settings reach the GraphQL transport."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from pydantic import HttpUrl

from open_targets_platform_mcp.services.graphql.transport_service import _create_graphql_client
from open_targets_platform_mcp.settings import Settings

if TYPE_CHECKING:
    from collections.abc import Mapping

    from gql.client import Client
    from gql.transport.aiohttp import AIOHTTPTransport

_DEFAULT_TIMEOUT = 30
_CUSTOM_TIMEOUT = 60


def _transport(client: Client) -> AIOHTTPTransport:
    """Return the concrete transport the client was built around."""
    return cast("AIOHTTPTransport", client.transport)


def _user_agent(client: Client) -> str:
    """Return the user agent header the transport was built with."""
    headers = cast("Mapping[str, str]", _transport(client).headers)
    return headers["User-Agent"]


class TestApiEndpoint:
    def test_default_endpoint_is_open_targets(self) -> None:
        """The default endpoint points at the platform API."""
        client = _create_graphql_client(Settings())
        assert "opentargets.org" in str(_transport(client).url)

    def test_custom_endpoint_is_used(self) -> None:
        """A configured endpoint reaches the transport unchanged."""
        settings = Settings(api_endpoint=HttpUrl("https://example.com/graphql"))
        client = _create_graphql_client(settings)
        assert "example.com/graphql" in str(_transport(client).url)


class TestApiCallTimeout:
    def test_default_timeout_is_30(self) -> None:
        """The default call timeout is 30 seconds."""
        client = _create_graphql_client(Settings())
        assert _transport(client).timeout == _DEFAULT_TIMEOUT

    def test_custom_timeout_is_used(self) -> None:
        """A configured timeout reaches the transport unchanged."""
        settings = Settings(api_call_timeout=_CUSTOM_TIMEOUT)
        client = _create_graphql_client(settings)
        assert _transport(client).timeout == _CUSTOM_TIMEOUT


class TestHttpBaseUrl:
    def test_no_base_url_omits_parenthetical_from_user_agent(self) -> None:
        """Without a base URL the user agent carries no parenthetical."""
        settings = Settings()
        client = _create_graphql_client(settings)
        assert "(" not in _user_agent(client)

    def test_base_url_is_appended_to_user_agent(self) -> None:
        """A base URL is appended to the user agent in parentheses."""
        settings = Settings(http_base_url=HttpUrl("https://myapp.example.com"))
        client = _create_graphql_client(settings)
        assert " (https://myapp.example.com/)" in _user_agent(client)
