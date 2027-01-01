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
_FASTMCP_JSON = _REPO_ROOT / "src" / "open_targets_platform_mcp" / "fastmcp.json"
_PROD_FASTMCP_JSON = _REPO_ROOT / "src" / "open_targets_platform_mcp" / "prod.fastmcp.json"
_CUSTOM_TIMEOUT = 45
_LOCAL_PORT = 8000
_LOCAL_HOST = "127.0.0.1"
_PROD_MAX_REQUESTS_PER_SECOND = 500
_PROD_BURST_CAPACITY = 5000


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


def _declared_env(path: Path) -> dict[str, str]:
    """Return the `deployment.env` block of a FastMCP config file."""
    document = json.loads(path.read_text(encoding="utf-8"))
    return document["deployment"]["env"]


class TestCanonicalConfig:
    def test_canonical_file_defines_source_and_local_deployment(self) -> None:
        """The canonical file points at the server and local HTTP defaults."""
        server_spec = MCPServerConfig.from_file(_FASTMCP_JSON)

        assert Path(server_spec.source.path) == _REPO_ROOT / "src/open_targets_platform_mcp/server.py"
        assert server_spec.source.entrypoint == "create_server"
        assert server_spec.deployment.transport == "http"
        assert server_spec.deployment.host == _LOCAL_HOST
        assert server_spec.deployment.port == _LOCAL_PORT

    def test_canonical_file_leaves_the_environment_empty(self) -> None:
        """Business settings stay in the process environment, not the file."""
        assert _declared_env(_FASTMCP_JSON) == {}


class TestProdReference:
    def test_prod_reference_records_the_production_settings(self) -> None:
        """The production reference parses and records the production values."""
        server_spec = MCPServerConfig.from_file(_PROD_FASTMCP_JSON)

        assert server_spec.deployment.transport == "http"

        settings = Settings.from_env(_declared_env(_PROD_FASTMCP_JSON))

        assert settings.http_base_url is not None
        assert settings.http_base_url.host == "mcp.platform.opentargets.org"
        assert settings.rate_limiting_enabled is True
        assert settings.rate_limiting_max_requests_per_second == _PROD_MAX_REQUESTS_PER_SECOND
        assert settings.rate_limiting_burst_capacity == _PROD_BURST_CAPACITY
        assert settings.detailed_timing_enabled is True
