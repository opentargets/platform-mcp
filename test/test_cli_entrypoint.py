# ruff: noqa: INP001
"""Tests for the thin FastMCP CLI entry point."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING

from open_targets_platform_mcp import cli

if TYPE_CHECKING:
    import pytest


def test_entry_point_runs_the_packaged_config_through_fastmcp(monkeypatch: pytest.MonkeyPatch) -> None:
    """The wrapper forwards flags to FastMCP's run command with its config."""
    calls: list[list[str]] = []
    monkeypatch.setattr(cli, "app", lambda args: calls.append(list(args)))
    monkeypatch.setattr(sys, "argv", ["otp-mcp", "--transport", "http", "--port", "9000"])

    cli.main()

    cli_file = cli.__file__
    assert cli_file is not None
    config = Path(cli_file).with_name("fastmcp.json")
    assert config.exists()
    assert calls == [["run", str(config), "--transport", "http", "--port", "9000"]]
