from enum import Enum
from typing import Any, Literal

from pydantic import HttpUrl
from pydantic_settings import BaseSettings, SettingsConfigDict

from open_targets_platform_mcp import __version__

# Open Targets Platform release this server targets. Keep in step with the
# pinned api_endpoint below.
PLATFORM_VERSION = "26.12"


class TransportType(str, Enum):
    """Transport the server serves on."""

    STDIO = "stdio"
    HTTP = "http"


class Settings(BaseSettings):
    """Settings for the server.

    pydantic_settings automatically scans environmental variables and validates
    the provided values.
    """

    model_config = SettingsConfigDict(env_prefix="OTP_MCP_", frozen=False, validate_assignment=True)

    api_endpoint: HttpUrl = HttpUrl("https://api.2612.platform.opentargets.org/graphql")
    api_call_timeout: int = 30
    server_name: str = (
        f"Model Context Protocol server (version {__version__}) for Open Targets Platform (version {PLATFORM_VERSION})"
    )
    transport: TransportType = TransportType.HTTP
    http_host: str = "localhost"
    http_port: int = 8000
    http_base_url: HttpUrl | None = None
    stateless_http: bool = True
    rate_limiting_enabled: bool = False
    rate_limiting_max_requests_per_second: float = 3
    rate_limiting_burst_capacity: int = 100
    detailed_timing_enabled: bool = False
    jq_enabled: bool = False
    subschema_depth: int | Literal["exhaustive"] = 1

    def update(self, **kwargs: Any) -> None:
        for k, v in kwargs.items():
            if k in Settings.model_fields:
                setattr(self, k, v)


settings = Settings()
