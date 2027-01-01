"""Thin console entry point that launches the FastMCP CLI."""

from __future__ import annotations

import sys
from pathlib import Path

from fastmcp.cli.cli import app


def _config_path() -> Path:
    """Return the packaged FastMCP config path."""
    return Path(__file__).with_name("fastmcp.json")


def main() -> None:
    """Run this package's server through the FastMCP CLI."""
    app(["run", str(_config_path()), *sys.argv[1:]])
