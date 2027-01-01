"""Shared payload construction for request logging middleware."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

    from open_targets_platform_mcp.middleware.trace_id import TraceContext


def duration_ms(start: float) -> float:
    """Return elapsed milliseconds rounded to two decimals."""
    return round((time.perf_counter() - start) * 1000, 2)


def build_log_payload(
    event: str,
    fields: Mapping[str, object],
    trace: TraceContext | None,
) -> dict[str, object]:
    """Build one flat logging payload from fields and optional trace data."""
    payload: dict[str, object] = {
        "ts": datetime.now(UTC).isoformat(),
        "event": event,
        **fields,
    }
    if trace is not None:
        payload.update(trace.to_fields())
    return payload
