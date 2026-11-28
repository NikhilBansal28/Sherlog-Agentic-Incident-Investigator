"""Run one investigation: start the MCP server, run the graph, collect stats."""

from __future__ import annotations

import os
import sys
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from .environments import LIVE, SIMULATED, Environment
from .graph import _text, build_graph
from .report import REPORT_TOOL, RootCauseReport, calls_made

CHECKPOINTER = InMemorySaver()  # used when no checkpoint file is given (CLI, evals)


@asynccontextmanager
async def _checkpointer(path: Path | None):
    """Paused investigations live in a SQLite file when given one, so they survive a restart."""
    if path is None:
        yield CHECKPOINTER
    else:
        async with AsyncSqliteSaver.from_conn_string(str(path)) as saver:
            yield saver


@dataclass
class InvestigationResult:
    thread_id: str
    status: str  # completed | awaiting_approval | failed
    report: RootCauseReport | None
    tool_calls: list[dict] = field(default_factory=list)
    rejections: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    duration_s: float = 0.0
    remediation: str | None = None
    verification: dict | None = None  # did the executed fix work?
    team: dict | None = None  # team mode: {"hypotheses": [...], "findings": [...], "review": {...}}


@asynccontextmanager
async def open_tools(env: Environment, server_env: dict[str, str]):
    """Start the environment's MCP server and yield its tools."""
    client = MultiServerMCPClient({"telemetry": {
        "transport": "stdio",
        "command": sys.executable,
        "args": ["-m", env.server_module],
        "env": {**os.environ, **server_env},
    }})
    async with client.session("telemetry") as session:
        yield await load_mcp_tools(session)


def _events(chunk: dict) -> list[dict]:
    """Turn one graph step into progress events for a live UI."""
    events = []
    for node, update in chunk.items():
        if not isinstance(update, dict):
            continue
        if node == "remediate":
            events.append({"type": "remediation", "detail": update.get("remediation")})
            continue
        if node == "verify":
            events.append({"type": "verification", **update["verification"]})
            continue
        for message in update.get("messages", []):
            if isinstance(message, AIMessage):
                for call in message.tool_calls:
                    kind = "report_submitted" if call["name"] == REPORT_TOOL else "tool_call"
                    events.append({"type": kind, "id": call["id"], "name": call["name"], "args": call["args"]})
            elif isinstance(message, ToolMessage):
                text = _text(message)
                if message.name == REPORT_TOOL:
                    kind = "report_accepted" if text.startswith("Report accepted") else "report_rejected"
                    events.append({"type": kind, "detail": text})
                else:
                    events.append({"type": "tool_result", "id": message.tool_call_id, "name": message.name,
                                   "content": text[:1500]})
            elif isinstance(message, HumanMessage) and node == "force_report":
                events.append({"type": "budget_exhausted"})
    return events


async def _run(env: Environment, server_env: dict[str, str], model: BaseChatModel, graph_input, thread_id: str, *,
               max_tool_calls: int, require_approval: bool, callbacks: list | None,
               on_event=None, use_runbooks: bool = True, checkpoint_db: Path | None = None,
               verify_delay: float = 10.0, team: bool = False) -> InvestigationResult:
    started = time.perf_counter()
    config = {"configurable": {"thread_id": thread_id}, "callbacks": callbacks or [],
              "recursion_limit": 4 * max_tool_calls + 20}
    async with open_tools(env, server_env) as tools, _checkpointer(checkpoint_db) as checkpointer:
        graph = build_graph(model, tools, env=env, max_tool_calls=max_tool_calls,
                            require_approval=require_approval, use_runbooks=use_runbooks,
                            verify_delay=verify_delay, team=team, checkpointer=checkpointer)
        # "updates" carries each finished graph step; "custom" carries what investigators emit while they work
        async for mode, chunk in graph.astream(graph_input, config, stream_mode=["updates", "custom"]):
            if on_event:
                for event in [chunk] if mode == "custom" else _events(chunk):
                    on_event(event)
        snapshot = await graph.aget_state(config)
    state = snapshot.values
    messages = state.get("messages", [])
    usage = [m.usage_metadata for m in messages if isinstance(m, AIMessage) and m.usage_metadata]
    usage += state.get("usage", [])  # planner, investigators and reviewer
    team_state = ({"hypotheses": state["hypotheses"], "findings": sorted(state.get("findings", []), key=lambda f: f["id"]),
                   "review": state.get("review")} if state.get("hypotheses") else None)
    report = env.report_model.model_validate(state["report"]) if state.get("report") else None
    status = "awaiting_approval" if snapshot.next else ("completed" if report else "failed")
    return InvestigationResult(
        thread_id=thread_id, status=status, report=report,
        tool_calls=[*state.get("team_calls", []),
                    *({"name": c["name"], "args": c["args"]} for c in calls_made(messages))],
        rejections=state.get("rejections", 0),
        input_tokens=sum(u["input_tokens"] for u in usage),
        output_tokens=sum(u["output_tokens"] for u in usage),
        duration_s=round(time.perf_counter() - started, 2),
        remediation=state.get("remediation"),
        verification=state.get("verification"),
        team=team_state,
    )


async def investigate(db_path: Path, model: BaseChatModel, *, max_tool_calls: int = 12,
                      require_approval: bool = False, callbacks: list | None = None,
                      thread_id: str | None = None, on_event=None, use_runbooks: bool = True,
                      checkpoint_db: Path | None = None, team: bool = False) -> InvestigationResult:
    """Investigate one incident. `on_event` receives a dict for every step as it happens.

    With team=True a lead, parallel investigators and a reviewer work the incident (see team.py).
    """
    return await _run(SIMULATED, {"SHERLOG_DB": str(db_path)}, model, {"messages": []},
                      thread_id or uuid.uuid4().hex,
                      max_tool_calls=max_tool_calls, require_approval=require_approval, callbacks=callbacks,
                      on_event=on_event, use_runbooks=use_runbooks, checkpoint_db=checkpoint_db, team=team)


async def diagnose(problem: str, model: BaseChatModel, *, project: str | None = None, max_tool_calls: int = 12,
                   require_approval: bool = False, callbacks: list | None = None, thread_id: str | None = None,
                   on_event=None, checkpoint_db: Path | None = None,
                   memory: str | None = None, team: bool = False) -> InvestigationResult:
    """Investigate the user's real Docker containers. `project` limits it to one Compose project.

    `memory` is a short text about similar past incidents, given to the agent as hints.
    """
    graph_input = {"messages": [], "problem": problem} | ({"memory": memory} if memory else {})
    return await _run(LIVE, _live_env(project), model, graph_input,
                      thread_id or uuid.uuid4().hex, max_tool_calls=max_tool_calls,
                      require_approval=require_approval, callbacks=callbacks, on_event=on_event,
                      checkpoint_db=checkpoint_db, team=team)


def _live_env(project: str | None) -> dict[str, str]:
    from ..config import Settings
    env = {"SHERLOG_DOCKER_PROJECT": project} if project else {}
    if url := Settings().prometheus_url:  # the live MCP server offers the metrics tool only when this is set
        env["SHERLOG_PROMETHEUS_URL"] = url
    return env


async def resume(db_path: Path | None, model: BaseChatModel, thread_id: str, decision: str, *,
                 max_tool_calls: int = 12, callbacks: list | None = None, use_runbooks: bool = True,
                 checkpoint_db: Path | None = None, project: str | None = None, on_event=None,
                 verify_delay: float = 10.0) -> InvestigationResult:
    """Continue an investigation that is waiting for approval. decision: approve | reject.

    Pass `db_path` for a simulated incident, or None (plus `project`) for a live one.
    """
    env, server_env = (LIVE, _live_env(project)) if db_path is None else (SIMULATED, {"SHERLOG_DB": str(db_path)})
    return await _run(env, server_env, model, Command(resume=decision), thread_id,
                      max_tool_calls=max_tool_calls, require_approval=True, callbacks=callbacks,
                      use_runbooks=use_runbooks, checkpoint_db=checkpoint_db, on_event=on_event,
                      verify_delay=verify_delay)
