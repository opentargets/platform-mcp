"""Business settings, read from environment variables.

Each variable is `OTP_MCP_` followed by the field name; `Settings` validates
the process environment into a frozen model that the services read their
fields from.
"""

from __future__ import annotations

import os
from collections.abc import Mapping  # noqa: TC003  # Pydantic resolves field annotations at runtime.
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, Json

from open_targets_platform_mcp import __version__

DEFAULT_HTTP_LOG_TEMPLATE: dict[str, object] = {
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
    "trace_id": "${trace_id}",
}

DEFAULT_RPC_LOG_TEMPLATE: dict[str, object] = {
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
    "trace_id": "${trace_id}",
}

# Open Targets Platform release this server targets. Keep in step with the
# pinned api_endpoint default below.
PLATFORM_VERSION = "26.12"

ENV_PREFIX = "OTP_MCP_"


class Settings(BaseModel):
    """The server's own settings, validated from the environment.

    Unknown environment variables are ignored because the environment is
    shared with everything else in the process; a typo therefore falls back
    to the default rather than failing. The model is frozen: settings are
    values consumers receive, not process state they mutate.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    api_endpoint: HttpUrl = HttpUrl("https://api.2612.platform.opentargets.org/graphql")
    api_call_timeout: int = 30
    server_name: str = (
        f"Model Context Protocol server (version {__version__}) for Open Targets Platform (version {PLATFORM_VERSION})"
    )
    http_base_url: HttpUrl | None = None
    rate_limiting_enabled: bool = False
    rate_limiting_max_requests_per_second: float = 3
    rate_limiting_burst_capacity: int = 100
    http_log_enabled: bool = True
    rpc_log_enabled: bool = True
    # Json[...] parses JSON strings from the environment; both branches
    # validate the value as a JSON object.
    http_log_template: Json[dict[str, object]] | Mapping[str, object] = Field(
        default_factory=lambda: dict(DEFAULT_HTTP_LOG_TEMPLATE),
    )
    rpc_log_template: Json[dict[str, object]] | Mapping[str, object] = Field(
        default_factory=lambda: dict(DEFAULT_RPC_LOG_TEMPLATE),
    )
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
