"""The structured report the agent must submit, and the checks it must pass."""

from __future__ import annotations

from typing import Literal

from langchain_core.messages import AIMessage, AnyMessage
from pydantic import BaseModel, Field

from ..simulator.scenarios import Category

Action = Literal[
    "rollback_deploy", "revert_config", "increase_capacity", "restart_service",
    "escalate_to_vendor", "renew_certificate", "other",
]

REPORT_TOOL = "submit_report"
RUNBOOK_TOOL = "search_runbooks"
VERIFY_TOOL = "submit_verification"


class Evidence(BaseModel):
    source_tool: str = Field(description="Name of the tool whose output supports this finding")
    finding: str = Field(description="What that tool output showed, with numbers or log text")


class RootCauseReport(BaseModel):
    """Final root cause report. Submit it only once the evidence supports it."""

    root_cause_service: str = Field(description="The one service where the problem originates")
    category: Category
    summary: str = Field(description="Two or three sentences: what broke, why, and how it spread")
    evidence: list[Evidence] = Field(min_length=1)
    ruled_out: list[str] = Field(default_factory=list,
                                 description="Other suspects you checked and why they are not the cause")
    recommended_action: Action
    confidence: float = Field(ge=0, le=1)


def calls_made(messages: list[AnyMessage]) -> list[dict]:
    """Every telemetry tool call the agent made so far."""
    return [call for m in messages if isinstance(m, AIMessage)
            for call in m.tool_calls if call["name"] not in (REPORT_TOOL, VERIFY_TOOL)]


NO_SERVICE, NOT_REPRODUCED, NO_ACTION = "none", "not_reproduced", "none"
LiveCategory = Literal["application_error", "misconfiguration", "dependency_down", "resource_exhaustion",
                       "performance_degradation", "unknown", "not_reproduced"]
LiveAction = Literal["restart_container", "fix_configuration", "rollback_release", "increase_resources",
                     "fix_application_code", "other", "none"]


class LiveReport(RootCauseReport):
    """Final diagnosis of a live system. Submit it only once the evidence supports it."""

    root_cause_service: str = Field(description="The one container where the problem originates, or 'none' when "
                                                "nothing you saw shows the reported problem")
    category: LiveCategory
    recommended_action: LiveAction
    still_happening: bool = Field(default=True, description=(
        "Is the problem occurring right now? False when the errors stopped some time ago and requests have "
        "succeeded since (compare last_error_seen with newest_line_seen in get_logs). A problem that is over "
        "must not be reported in the present tense"))
    fix_steps: list[str] = Field(min_length=1, description="Concrete steps or commands the developer should run, "
                                                           "in order, to fix the problem. For not_reproduced: "
                                                           "what to check or tell you next")


class Verification(BaseModel):
    """Your verdict on whether the fix worked. Base it only on the fresh container state and logs."""

    resolved: bool = Field(description="True only if the fresh data shows the problem is gone")
    summary: str = Field(description="One or two sentences citing what the fresh data shows")


def check_report(report: RootCauseReport, messages: list[AnyMessage], valid_services: set[str],
                 team_calls: list[dict] | None = None) -> list[str]:
    """Guardrails. Returns the reasons the report is rejected; empty means accepted.

    The agent cannot blame a service it never looked at, cannot cite a tool it
    never called, and cannot rest its case on runbooks alone.
    """
    calls = [*calls_made(messages), *(team_calls or [])]  # the lead's own calls and its investigators'
    used_tools = {c["name"] for c in calls}
    inspected = {c["args"].get("service") for c in calls}
    problems = []
    action = getattr(report, "recommended_action", None)
    ongoing = getattr(report, "still_happening", True)
    no_service, no_category = report.root_cause_service == NO_SERVICE, report.category == NOT_REPRODUCED
    if no_service != no_category or (no_service and action != NO_ACTION):
        problems.append("A report that found no sign of the problem must use root_cause_service 'none', category "
                        "'not_reproduced' and recommended_action 'none' together. Otherwise name a real cause.")
    elif no_service:
        if len(inspected - {None}) < 2 and len(valid_services) > 1:
            problems.append("Before reporting that the problem cannot be found, inspect at least two containers "
                            "on the path the symptom describes.")
        return problems + _evidence_problems(report, used_tools)
    if not ongoing and action == "restart_container":
        problems.append("You report that the problem is no longer happening, so there is nothing to restart. "
                        "Use recommended_action 'none', or an action that prevents it from happening again.")
    if ongoing and action == NO_ACTION:
        problems.append("A problem that is still happening needs a recommended action other than 'none'.")
    if no_service or no_category:
        pass
    elif report.root_cause_service not in valid_services:
        problems.append(f"'{report.root_cause_service}' is not a known service. "
                        f"Choose one of: {', '.join(sorted(valid_services))}.")
    elif report.root_cause_service not in inspected:
        problems.append(f"You never queried logs, metrics or changes for '{report.root_cause_service}'. "
                        "Inspect it directly before naming it as the root cause.")
    return problems + _evidence_problems(report, used_tools)


def _evidence_problems(report: RootCauseReport, used_tools: set[str]) -> list[str]:
    problems = []
    if all(item.source_tool == RUNBOOK_TOOL for item in report.evidence):
        problems.append("Runbooks are general guidance, not evidence. Cite at least one finding from "
                        "logs, metrics or changes for this incident.")
    for item in report.evidence:
        if item.source_tool not in used_tools:
            problems.append(f"Evidence cites tool '{item.source_tool}', which you did not call. "
                            f"Tools you called: {', '.join(sorted(used_tools)) or 'none'}.")
    return problems
