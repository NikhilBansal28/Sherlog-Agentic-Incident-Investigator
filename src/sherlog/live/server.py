"""MCP server exposing live Docker containers.  Run with: python -m sherlog.live.server"""

from __future__ import annotations

import json

from mcp.server.fastmcp import FastMCP

from . import docker_tools as docker
from . import metrics

mcp = FastMCP("sherlog-live", log_level="WARNING")


def _reply(fn, *args) -> str:
    try:
        return json.dumps(fn(*args), separators=(",", ":"))
    except (docker.LiveError, metrics.MetricsError) as exc:
        return json.dumps({"error": str(exc)})


@mcp.tool()
def list_containers() -> str:
    """List every container with its state, restarts, exit code, age and what it depends on."""
    return _reply(docker.list_containers)


@mcp.tool()
def get_logs(service: str, minutes_back: int = 15, contains: str | None = None, limit: int = 12) -> str:
    """Recent logs of one container, grouped by message pattern with counts. Errors are listed first.

    `contains` filters by substring. Works for stopped containers too.
    """
    return _reply(docker.get_logs, service, minutes_back, contains, limit)


@mcp.tool()
def inspect_container(service: str) -> str:
    """State of one container: exit code, OOM-killed flag, restart count, memory limit, image,
    how long ago it was created, and its environment variables (secrets shown as ***)."""
    return _reply(docker.inspect_container, service)


@mcp.tool()
def get_stats(service: str) -> str:
    """Live CPU and memory use of one running container."""
    return _reply(docker.get_stats, service)


@mcp.tool()
def get_events(minutes_back: int = 30) -> str:
    """Recent container lifecycle events across all containers: created, started, died, OOM-killed, restarted."""
    return _reply(docker.get_events, minutes_back)


if metrics.base_url():  # offered only when a Prometheus server is configured
    @mcp.tool()
    def get_metric_history(service: str, metric: str = "memory_mb", minutes_back: int = 30) -> str:
        """History of one metric for one service, from Prometheus: start and latest value, trend per minute,
        when a rise started, and up to ten samples. Docker tools only show the present; use this to see
        WHEN something changed and whether it is still getting worse.

        metric: memory_mb | error_rate_pct | latency_p95_ms | requests_per_second.
        For memory_mb it also gives the limit and the minutes until the limit at the current rate.
        Only application services export metrics; databases and caches usually return no data.
        """
        return _reply(metrics.get_metric_history, service, metric, minutes_back)


@mcp.tool()
def restart_container(service: str) -> str:
    """Restart one container. Only called after a human approves it."""
    return _reply(docker.restart_container, service)


if __name__ == "__main__":
    mcp.run()
