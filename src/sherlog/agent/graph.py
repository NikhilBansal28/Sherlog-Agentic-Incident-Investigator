"""The investigation agent as a LangGraph state machine.

    triage -> agent <-> tools -> (approval -> remediate -> verify) -> END
                 \\-> force_report -> tools

With team=True the lead does not work alone (see team.py):

    triage -> plan -> investigate x N (parallel) -> brief -> agent <-> tools -> critic -> ...

- triage       fetches the starting context without spending an LLM call
- agent        the model picks the next query, or submits a report
- tools        runs the queries; a submitted report goes through guardrails here
- force_report when the tool budget runs out, the model may only submit a report
- approval     pauses for a human before any remediation is executed
- verify       after a fix is executed, fresh data is collected and the model judges whether it worked
- plan         the lead proposes competing hypotheses
- investigate  one investigator per hypothesis, in parallel, each with its own tool budget
- brief        hands the investigators' findings to the lead, which then works as `agent`
- critic       a reviewer tries to disprove the accepted report; a challenge sends it back once

The same graph runs against simulated telemetry and live Docker containers:
the Environment supplies the tools, prompt and report schema.
"""

from __future__ import annotations

import asyncio
import operator
from typing import Annotated, TypedDict

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool, StructuredTool
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Send, interrupt
from pydantic import ValidationError

from .environments import SIMULATED, Environment
from .prompts import FORCE_REPORT, METRICS_HINT, RUNBOOKS_HINT, VERIFY_SYSTEM
from .report import REPORT_TOOL, VERIFY_TOOL, Verification, calls_made, check_report
from .team import (
    BRIEF,
    CHALLENGE,
    FINDING_TOOL,
    GUIDE,
    INVESTIGATOR_SYSTEM,
    PLAN_SYSTEM,
    PLAN_TOOL,
    REVIEW_SYSTEM,
    REVIEW_TOOL,
    Finding,
    Plan,
    Review,
    render_findings,
    run_investigator,
    usage_of,
)

MAX_REJECTIONS = 2
MAX_REVIEWS = 1  # the reviewer may send a report back once


class State(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    problem: str  # the user's own description of what is wrong (live mode)
    memory: str  # similar past incidents, given as hints
    services: list[str]  # names the report is allowed to blame
    report: dict | None
    tool_calls_used: int
    rejections: int
    forced: bool
    approved: bool | None
    remediation: str | None
    verification: dict | None  # {"resolved": bool | None, "summary": str}
    # team mode
    hypotheses: list[dict]
    findings: Annotated[list[dict], operator.add]  # one per investigator
    team_calls: Annotated[list[dict], operator.add]  # tool calls made by investigators
    usage: Annotated[list[dict], operator.add]  # tokens of model calls that are not in `messages`
    review: dict | None  # the reviewer's verdict on the report
    reviews: int
    revising: bool  # the lead is answering a challenge; `report` holds the challenged version meanwhile


def _text(message: ToolMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    return "".join(block.get("text", "") if isinstance(block, dict) else str(block) for block in content)


def build_graph(model: BaseChatModel, tools: list[BaseTool], *, env: Environment = SIMULATED,
                max_tool_calls: int = 12, require_approval: bool = False, use_runbooks: bool = True,
                verify_delay: float = 10.0, team: bool = False, max_hypotheses: int = 3,
                investigator_budget: int = 4, checkpointer=None):
    by_name = {t.name: t for t in tools}
    runbooks = bool(use_runbooks and env.runbook_tool)
    read_tools = (*env.read_tools, env.runbook_tool) if runbooks else env.read_tools
    read_tools = (*read_tools, *(t for t in env.optional_tools if t in by_name))
    hints = [RUNBOOKS_HINT] if runbooks else []
    hints += [METRICS_HINT] if "get_metric_history" in read_tools else []
    system = SystemMessage(env.system_prompt.format(runbooks="\n".join(hints)))
    report_tool = StructuredTool.from_function(
        func=lambda **_: "received", name=REPORT_TOOL,
        description=env.report_model.__doc__, args_schema=env.report_model)
    # Providers on free tiers often return transient 429/503 errors: retry with backoff.
    retry = {"stop_after_attempt": 5, "wait_exponential_jitter": True}
    investigator = model.bind_tools([*(by_name[n] for n in read_tools), report_tool]).with_retry(**retry)
    reporter = model.bind_tools([report_tool]).with_retry(**retry)
    verify_tool = StructuredTool.from_function(
        func=lambda **_: "received", name=VERIFY_TOOL, description=Verification.__doc__, args_schema=Verification)
    verifier = model.bind_tools([verify_tool]).with_retry(**retry)

    def structured(name: str, schema: type):
        return StructuredTool.from_function(func=lambda **_: "received", name=name, description=schema.__doc__,
                                            args_schema=schema)

    guide = GUIDE.format(guide=system.content)
    finding_tool = structured(FINDING_TOOL, Finding)
    planner = model.bind_tools([structured(PLAN_TOOL, Plan)]).with_retry(**retry)
    worker = model.bind_tools([*(by_name[n] for n in read_tools), finding_tool]).with_retry(**retry)
    finisher = model.bind_tools([finding_tool]).with_retry(**retry)
    reviewer = model.bind_tools([structured(REVIEW_TOOL, Review)]).with_retry(**retry)
    # In a team the investigators do most of the looking, so the lead keeps a smaller budget for follow-ups.
    lead_budget = max(3, max_tool_calls // 2) if team else max_tool_calls

    async def call_tool(name: str, args: dict, call_id: str) -> ToolMessage:
        try:
            return await by_name[name].ainvoke({"name": name, "args": args, "id": call_id, "type": "tool_call"})
        except Exception as exc:  # a bad tool call must not crash the investigation
            return ToolMessage(content=f"Tool error: {exc}", tool_call_id=call_id, name=name)

    async def triage(state: State) -> State:
        context = {heading: _text(await call_tool(tool, {}, f"triage-{tool}")) for heading, tool in env.triage}
        parts = [f"USER REPORT: {state['problem']}"] if state.get("problem") else []
        parts += [f"{heading}: {text}" for heading, text in context.items()]
        if state.get("memory"):
            parts.append("SIMILAR PAST INCIDENTS on this system. These are hints about where to look first, "
                         f"not evidence: confirm everything with the tools.\n{state['memory']}")
        parts.append("Investigate and find the root cause.")
        return {"messages": [HumanMessage("\n\n".join(parts))], "services": sorted(env.services_from(context)),
                "tool_calls_used": 0, "rejections": 0, "forced": False}

    async def agent(state: State) -> State:
        reply = await investigator.ainvoke([system, *state["messages"]])
        return {"messages": [reply]}

    async def force_report(state: State) -> State:
        nudge = HumanMessage(FORCE_REPORT)
        reply = await reporter.ainvoke([system, *state["messages"], nudge])
        return {"messages": [nudge, reply], "forced": True}

    async def run_tools(state: State) -> State:
        last = state["messages"][-1]
        update: State = {"messages": []}
        used, rejections = state["tool_calls_used"], state["rejections"]
        for call in last.tool_calls:
            if call["name"] == REPORT_TOOL:
                try:
                    report = env.report_model.model_validate(call["args"])
                    problems = check_report(report, state["messages"], set(state["services"]),
                                            state.get("team_calls"))
                except ValidationError as exc:
                    problems = [f"Report is malformed: {exc}"]
                if problems:
                    rejections += 1
                    reply = "REJECTED. Fix these and submit again:\n- " + "\n- ".join(problems)
                else:
                    update["report"], update["revising"] = report.model_dump(), False
                    reply = "Report accepted."
                update["messages"].append(ToolMessage(content=reply, tool_call_id=call["id"], name=REPORT_TOOL))
            elif call["name"] in read_tools:
                used += 1
                update["messages"].append(await call_tool(call["name"], call["args"], call["id"]))
            else:
                update["messages"].append(ToolMessage(
                    content=f"Tool error: '{call['name']}' is not available.",
                    tool_call_id=call["id"], name=call["name"]))
        update["tool_calls_used"], update["rejections"] = used, rejections
        return update

    async def approval(state: State) -> State:
        report = state["report"]
        decision = interrupt({"question": "Approve this remediation?",
                              "service": report["root_cause_service"],
                              "action": report["recommended_action"]})
        return {"approved": decision == "approve"}

    async def remediate(state: State) -> State:
        result = await call_tool(env.remediation_tool, env.remediation_args(state["report"]), "remediate")
        return {"remediation": _text(result)}

    async def verify(state: State) -> State:
        """Collect fresh data after the fix and let the model judge whether it worked."""
        await asyncio.sleep(verify_delay)  # give the system time to show whether errors stopped
        report = state["report"]
        inspected = [c["args"]["service"] for c in [*calls_made(state["messages"]), *state.get("team_calls", [])]
                     if c["args"].get("service")]
        fresh = [f"{heading}: {_text(await call_tool(tool, args, f'verify-{i}'))}"
                 for i, (heading, tool, args) in enumerate(env.verify(report, inspected))]
        prompt = HumanMessage("\n\n".join([
            f"PROBLEM REPORTED: {state.get('problem') or 'see diagnosis'}",
            f"DIAGNOSIS: {report['root_cause_service']} ({report['category']}). {report['summary']}",
            (f"ACTION EXECUTED about {round(verify_delay)} seconds ago: {report['recommended_action']} on "
            f"{report['root_cause_service']}. Result: {state.get('remediation')}"),
            *fresh, "Did the fix work?"]))
        verdict = {"resolved": None, "summary": "The agent did not return a verdict."}
        messages: list[AnyMessage] = [prompt]
        try:
            reply = await verifier.ainvoke([SystemMessage(VERIFY_SYSTEM), prompt])
            messages.append(reply)
            for call in reply.tool_calls:
                messages.append(ToolMessage(content="recorded", tool_call_id=call["id"], name=call["name"]))
                if call["name"] == VERIFY_TOOL:
                    verdict = Verification.model_validate(call["args"]).model_dump()
        except Exception as exc:  # a failed check must not hide that the fix was executed
            verdict["summary"] = f"Verification could not run: {exc}"[:300]
        return {"messages": messages, "verification": verdict}

    # ---------- team mode ----------
    async def plan(state: State) -> State:
        """The lead proposes competing hypotheses. With no usable plan, the lead investigates alone."""
        emit = get_stream_writer()
        hypotheses: list[dict] = []
        usage: list[dict] = []
        try:
            prompt = PLAN_SYSTEM.format(limit=max_hypotheses) + guide
            reply = await planner.ainvoke([SystemMessage(prompt), state["messages"][0]])
            usage = usage_of(reply)
            for call in reply.tool_calls:
                if call["name"] == PLAN_TOOL:
                    hypotheses = [h.model_dump() for h in Plan.model_validate(call["args"]).hypotheses]
        except Exception:  # a failed plan is not a failed investigation
            hypotheses = []
        hypotheses = [{"id": f"H{i}", **h} for i, h in enumerate(hypotheses[:max_hypotheses], 1)]
        emit({"type": "plan", "hypotheses": hypotheses})
        return {"hypotheses": hypotheses, "usage": usage}

    def fan_out(state: State):
        briefing = state["messages"][0].content
        return [Send("investigate", {"hypothesis": h, "briefing": briefing})
                for h in state["hypotheses"]] or "agent"

    async def investigate(payload: dict) -> State:
        hypothesis = payload["hypothesis"]
        return await run_investigator(
            hypothesis["id"], hypothesis, payload["briefing"], worker=worker, finisher=finisher,
            system=INVESTIGATOR_SYSTEM.format(budget=investigator_budget) + guide, call_tool=call_tool,
            text_of=_text, read_tools=read_tools, budget=investigator_budget, emit=get_stream_writer())

    async def brief(state: State) -> State:
        findings = state.get("findings", [])
        return {"messages": [HumanMessage(BRIEF.format(count=len(findings), findings=render_findings(findings),
                                                       budget=lead_budget))]}

    async def critic(state: State) -> State:
        """A reviewer tries to disprove the report. It sees everything the team saw, and has no tools."""
        emit = get_stream_writer()
        report = state["report"]
        checks = [f"{m.name}: {_text(m)[:800]}" for m in state["messages"]
                  if isinstance(m, ToolMessage) and m.name != REPORT_TOOL]
        prompt = HumanMessage("\n\n".join([
            f"BRIEFING:\n{state['messages'][0].content[:4000]}",
            f"INVESTIGATORS' FINDINGS:\n{render_findings(state.get('findings', [])) or 'none'}",
            "THE LEAD'S OWN CHECKS:\n" + ("\n".join(checks) or "none"),
            f"THE REPORT UNDER REVIEW:\n{report}"]))
        review = Review(verdict="accept", reasoning="The reviewer returned no verdict, so the report stands.")
        usage: list[dict] = []
        try:
            reply = await reviewer.ainvoke([SystemMessage(REVIEW_SYSTEM + guide), prompt])
            usage = usage_of(reply)
            for call in reply.tool_calls:
                if call["name"] == REVIEW_TOOL:
                    review = Review.model_validate(call["args"])
        except Exception as exc:  # a failed review must not discard a report that passed the guardrails
            review.reasoning = f"The review could not run: {type(exc).__name__}"
        update: State = {"review": review.model_dump(), "reviews": state.get("reviews", 0) + 1, "usage": usage}
        if review.verdict == "challenge" and review.objections:
            update["revising"] = True
            update["messages"] = [HumanMessage(CHALLENGE.format(
                reasoning=review.reasoning, objections="\n".join(f"- {o}" for o in review.objections)))]
        else:
            update["review"]["verdict"] = "accept"
        emit({"type": "review", **update["review"]})
        return update

    # ---------- routing ----------
    def can_execute(report: dict) -> bool:
        return env.executable_actions is None or report["recommended_action"] in env.executable_actions

    def finish(state: State) -> str:
        """Where a run ends: at the approval step when there is an executable fix, otherwise at END.

        While the lead answers a challenge, `report` still holds the challenged report. It passed the
        guardrails, so if the revision goes nowhere that report stands.
        """
        report = state.get("report")
        return "approval" if report and require_approval and can_execute(report) else END

    def after_model(state: State) -> str:
        last = state["messages"][-1]
        if isinstance(last, AIMessage) and last.tool_calls:
            return "tools"
        # The model answered in prose instead of calling a tool: demand a report once, then stop.
        return finish(state) if state.get("forced") else "force_report"

    def after_tools(state: State) -> str:
        if state.get("report") and not state.get("revising"):
            return "critic" if team and state.get("reviews", 0) < MAX_REVIEWS else finish(state)
        if state["rejections"] > MAX_REJECTIONS:
            return finish(state)  # fail closed: no report is better than an ungrounded one
        if state["tool_calls_used"] >= lead_budget:
            return finish(state) if state.get("forced") and state["rejections"] == 0 else "force_report"
        return "agent"

    graph = StateGraph(State)
    graph.add_node("triage", triage)
    graph.add_node("agent", agent)
    graph.add_node("tools", run_tools)
    graph.add_node("force_report", force_report)
    graph.add_node("approval", approval)
    graph.add_node("remediate", remediate)
    graph.add_node("verify", verify)
    graph.add_edge(START, "triage")
    graph.add_node("plan", plan)
    graph.add_node("investigate", investigate)
    graph.add_node("brief", brief)
    graph.add_node("critic", critic)
    graph.add_edge("triage", "plan" if team else "agent")
    graph.add_conditional_edges("plan", fan_out, ["investigate", "agent"])
    graph.add_edge("investigate", "brief")
    graph.add_edge("brief", "agent")
    graph.add_conditional_edges("critic", lambda s: "agent" if s.get("revising") else finish(s),
                                ["agent", "approval", END])
    graph.add_conditional_edges("agent", after_model, ["tools", "force_report", "approval", END])
    graph.add_conditional_edges("force_report", after_model, ["tools", "force_report", "approval", END])
    graph.add_conditional_edges("tools", after_tools, ["agent", "force_report", "critic", "approval", END])
    graph.add_conditional_edges("approval", lambda s: "remediate" if s.get("approved") else END,
                                ["remediate", END])
    graph.add_conditional_edges(
        "remediate", lambda s: "verify" if env.verify and '"status":"executed"' in (s.get("remediation") or "")
        else END, ["verify", END])
    graph.add_edge("verify", END)
    return graph.compile(checkpointer=checkpointer)
