"""What the agent is investigating: the simulated benchmark, or live Docker containers.

An environment says which MCP server provides the tools, which tools are for reading,
how to brief the agent, what the report looks like and which fix can actually be executed.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass

from ..simulator.topology import SERVICES
from .prompts import LIVE_SYSTEM, SYSTEM
from .report import LiveReport, RootCauseReport


@dataclass(frozen=True)
class Environment:
    name: str
    server_module: str  # started as `python -m <server_module>`
    read_tools: tuple[str, ...]
    triage: tuple[tuple[str, str], ...]  # (heading, tool) pairs fetched before the first model call
    system_prompt: str
    report_model: type[RootCauseReport]
    services_from: Callable[[dict[str, str]], set[str]]  # triage outputs -> names the report may blame
    remediation_tool: str
    remediation_args: Callable[[dict], dict]
    executable_actions: frozenset[str] | None = None  # None: every recommended action can be executed
    runbook_tool: str | None = None
    optional_tools: tuple[str, ...] = ()  # read tools the server offers only in some setups
    # After a fix is executed: (report, services the agent inspected) -> (heading, tool, args) checks to
    # run so the agent can judge whether the fix worked. None: no verification.
    verify: Callable[[dict, list[str]], list[tuple[str, str, dict]]] | None = None


def _container_names(triage: dict[str, str]) -> set[str]:
    try:
        return {c["service"] for c in json.loads(triage["CONTAINERS"])["containers"]}
    except (KeyError, ValueError, TypeError):
        return set()


def _live_checks(report: dict, inspected: list[str]) -> list[tuple[str, str, dict]]:
    services = list(dict.fromkeys([report["root_cause_service"], *inspected]))[:4]
    return [("CONTAINERS NOW", "list_containers", {})] + [
        (f"LOGS OF {service} FROM THE LAST MINUTE", "get_logs", {"service": service, "minutes_back": 1})
        for service in services]


SIMULATED = Environment(
    name="simulated",
    server_module="sherlog.mcp_server",
    read_tools=("query_metric", "search_logs", "list_changes"),
    triage=(("ALERT", "get_alert"), ("SERVICE MAP", "get_service_map")),
    system_prompt=SYSTEM,
    report_model=RootCauseReport,
    services_from=lambda _triage: set(SERVICES),
    remediation_tool="execute_remediation",
    remediation_args=lambda report: {"service": report["root_cause_service"], "action": report["recommended_action"]},
    runbook_tool="search_runbooks",
)

LIVE = Environment(
    name="live",
    server_module="sherlog.live.server",
    read_tools=("get_logs", "inspect_container", "get_stats", "get_events"),
    optional_tools=("get_metric_history",),  # present only when Prometheus is configured
    triage=(("CONTAINERS", "list_containers"),),
    system_prompt=LIVE_SYSTEM,
    report_model=LiveReport,
    services_from=_container_names,
    remediation_tool="restart_container",
    remediation_args=lambda report: {"service": report["root_cause_service"]},
    executable_actions=frozenset({"restart_container"}),
    verify=_live_checks,
)
