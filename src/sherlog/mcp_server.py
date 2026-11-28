"""MCP server that exposes the telemetry of one incident.

Run with:  SHERLOG_DB=path/to/scenario.db python -m sherlog.mcp_server
Any MCP client can connect to it over stdio, not only the Sherlog agent.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from . import knowledge, telemetry

mcp = FastMCP("sherlog-telemetry", log_level="WARNING")


def _db() -> Path:
    return Path(os.environ["SHERLOG_DB"])


def _reply(fn, *args, **kwargs) -> str:
    try:
        return json.dumps(fn(*args, **kwargs), separators=(",", ":"))
    except telemetry.TelemetryError as exc:
        return json.dumps({"error": str(exc)})


@mcp.tool()
def get_alert() -> str:
    """Return the alert that triggered this investigation."""
    return _reply(telemetry.get_alert, _db())


@mcp.tool()
def get_service_map() -> str:
    """Return every service, what it depends on, and which metrics it has."""
    return _reply(telemetry.get_service_map)


@mcp.tool()
def query_metric(service: str, metric: str, minutes_back: int = 60) -> str:
    """Return one metric for one service as time buckets, oldest first.

    Compare the recent buckets with `healthy_baseline` to see when a metric changed.
    `minutes_back` can be up to 240.
    """
    return _reply(telemetry.query_metric, _db(), service, metric, minutes_back)


@mcp.tool()
def search_logs(service: str, level: str | None = None, contains: str | None = None,
                minutes_back: int = 30, limit: int = 10) -> str:
    """Return log lines for one service, grouped by message with counts.

    `level` is ERROR, WARN or INFO. `contains` filters by substring.
    Errors are listed first. Each group shows when it was first and last seen.
    """
    return _reply(telemetry.search_logs, _db(), service, level, contains, minutes_back, limit)


@mcp.tool()
def list_changes(minutes_back: int = 240, service: str | None = None) -> str:
    """Return deploys, config changes and migrations, most recent first."""
    return _reply(telemetry.list_changes, _db(), minutes_back, service)


@mcp.tool()
def search_runbooks(query: str, limit: int = 2) -> str:
    """Search internal runbooks for how to confirm or rule out a failure mode.

    Use symptom words as the query, for example "certificate expired" or "OOMKilled restarts".
    """
    return _reply(knowledge.search, query, limit)


@mcp.tool()
def execute_remediation(service: str, action: str) -> str:
    """Apply a remediation to a service. Only called after a human approves it."""
    return _reply(telemetry.execute_remediation, _db(), service, action)


if __name__ == "__main__":
    mcp.run()
