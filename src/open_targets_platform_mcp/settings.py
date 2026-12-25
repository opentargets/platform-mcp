"""Business settings, read from environment variables.

The values are written down in one place: the `deployment.env` block of
`fastmcp.json`, which FastMCP applies before it imports the server. Each
variable is `OTP_MCP_` followed by the field name, and `Settings` validates
them into a frozen model that the services read their fields from.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, HttpUrl

from open_targets_platform_mcp import __version__

if TYPE_CHECKING:
    from collections.abc import Mapping

# Open Targets Platform release this server targets. Keep in step with the
# pinned api_endpoint default below.
PLATFORM_VERSION = "26.12"

ENV_PREFIX = "OTP_MCP_"


class Settings(BaseModel):
    """The server's own settings, validated from the environment.

    Unknown environment variables are ignored because the environment is
    shared with everything else in the process; a typo in `fastmcp.json`
    therefore falls back to the default rather than failing, so the file
    lists every knob explicitly (see `test_settings.py`). The model is
    frozen: settings are values consumers receive, not process state they
    mutate.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    api_endpoint: HttpUrl = HttpUrl("https://api.2612.platform.opentargets.org/graphql")
    api_call_timeout: int = 30
    server_name: str = (
        f"Model Context Protocol server (version {__version__}) for Open Targets Platform (version {PLATFORM_VERSION})"
    )
    http_base_url: HttpUrl | None = None
    stateless_http: bool = True
    rate_limiting_enabled: bool = False
    rate_limiting_max_requests_per_second: float = 3
    rate_limiting_burst_capacity: int = 100
    detailed_timing_enabled: bool = False
    jq_enabled: bool = False
    subschema_depth: int | Literal["exhaustive"] = 1

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        """Validate settings from the environment, defaulting what is absent.

        Args:
            env: Variables to read; defaults to the process environment.
        """
        source = os.environ if env is None else env
        supplied = {name: source[var] for name, var in env_names().items() if var in source}
        return cls.model_validate(supplied)


def env_names() -> dict[str, str]:
    """Map each setting to the environment variable that supplies it."""
    return {name: f"{ENV_PREFIX}{name.upper()}" for name in Settings.model_fields}
