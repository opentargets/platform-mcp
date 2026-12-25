# ruff: noqa: INP001
"""Tests for the environment variables that carry business settings."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastmcp.utilities.mcp_server_config import MCPServerConfig
from pydantic import ValidationError

from open_targets_platform_mcp.settings import ENV_PREFIX, Settings, env_names

_REPO_ROOT = Path(__file__).resolve().parent.parent
_FASTMCP_JSON = _REPO_ROOT / "fastmcp.json"
_CUSTOM_TIMEOUT = 45
_DEFAULT_DEPTH = 1


class TestFromEnv:
    def test_reads_the_prefixed_variable(self) -> None:
        """A declared variable supplies its field."""
        assert Settings.from_env({"OTP_MCP_API_CALL_TIMEOUT": str(_CUSTOM_TIMEOUT)}).api_call_timeout == _CUSTOM_TIMEOUT

    def test_absent_variable_keeps_the_default(self) -> None:
        """An empty environment yields the model defaults."""
        assert Settings.from_env({}) == Settings()

    def test_unrelated_variables_are_ignored(self) -> None:
        """The environment is shared, so only the prefixed names are read."""
        assert Settings.from_env({"PATH": "/usr/bin", "OTP_MCP_TYPO": "1"}) == Settings()

    def test_invalid_value_is_rejected(self) -> None:
        """A declaration that cannot be validated fails at startup."""
        with pytest.raises(ValidationError):
            Settings.from_env({"OTP_MCP_API_CALL_TIMEOUT": "soon"})

    def test_reads_the_process_environment(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Without an explicit mapping the process environment is read."""
        monkeypatch.setenv("OTP_MCP_SUBSCHEMA_DEPTH", "exhaustive")

        assert Settings.from_env().subschema_depth == "exhaustive"

    def test_is_frozen(self) -> None:
        """Settings cannot be mutated after construction."""
        with pytest.raises(ValidationError):
            Settings().jq_enabled = True  # pyright: ignore[reportAttributeAccessIssue]


class TestEnvNames:
    def test_every_setting_has_a_prefixed_name(self) -> None:
        """The variable for a setting is the prefix plus its upper-case name."""
        names = env_names()

        assert set(names) == set(Settings.model_fields)
        assert names["api_call_timeout"] == f"{ENV_PREFIX}API_CALL_TIMEOUT"


class TestShippedFile:
    def test_fastmcp_parses_the_file_it_shares_with_the_server(self) -> None:
        """The file must satisfy FastMCP's model and this server's reader."""
        server_spec = MCPServerConfig.from_file(_FASTMCP_JSON)

        assert server_spec.deployment.transport == "http"
        assert server_spec.deployment.port == 8000
        assert server_spec.deployment.cwd == "."
        assert server_spec.source.entrypoint == "create_server"

    def test_the_file_declares_every_business_setting(self) -> None:
        """Each knob is written down in `deployment.env`.

        `server_name` is derived from the package version and `http_base_url`
        has no meaningful default to declare, so both are absent.
        """
        declared = set(_declared_env(_FASTMCP_JSON))
        names = env_names()
        expected = set(names.values()) - {names["server_name"], names["http_base_url"]}

        assert declared == expected

    def test_the_declared_values_are_valid(self) -> None:
        """The declared block validates, and changes reach the model."""
        settings = Settings.from_env(_declared_env(_FASTMCP_JSON))

        assert settings.api_endpoint.host == "api.2612.platform.opentargets.org"
        assert settings.subschema_depth == _DEFAULT_DEPTH
        assert settings.jq_enabled is False


def _declared_env(path: Path) -> dict[str, str]:
    """Return the `deployment.env` block of `fastmcp.json`."""
    document = json.loads(path.read_text(encoding="utf-8"))
    return document["deployment"]["env"]
