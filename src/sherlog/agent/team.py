"""The investigation team.

A single agent follows the first plausible lead. The team works the way an incident
room does: a lead proposes competing hypotheses, investigators test them in parallel
and are asked to refute as well as confirm, and a reviewer tries to break the lead's
report before a human sees it.

    lead (plan) -> investigator x N in parallel -> lead (report) -> reviewer -> lead (revise, once)

Only the lead writes the report, and that report still goes through the guardrails.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Literal

from langchain_core.messages import AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import Runnable
from pydantic import BaseModel, Field, ValidationError

from .report import Evidence

PLAN_TOOL, FINDING_TOOL, REVIEW_TOOL = "submit_plan", "submit_finding", "submit_review"


class Hypothesis(BaseModel):
    statement: str = Field(description="One sentence: what failed, where, and why")
    suspect: str = Field(description="The one service or container to inspect first")
    test: str = Field(description="What evidence would confirm it, and what would refute it")


class Plan(BaseModel):
    """Your investigation plan: competing hypotheses for the team to test in parallel."""

    hypotheses: list[Hypothesis] = Field(min_length=1)


class Finding(BaseModel):
    """Your verdict on the hypothesis you were assigned. Base it only on tool outputs you saw."""

    verdict: Literal["supported", "refuted", "inconclusive"]
    summary: str = Field(description="Two sentences: what you checked and what it showed")
    evidence: list[Evidence] = Field(default_factory=list)
    other_suspect: str | None = Field(
        default=None, description="If the evidence points at a different service instead, name it")


class Review(BaseModel):
    """Your review of the lead's root cause report."""

    verdict: Literal["accept", "challenge"]
    reasoning: str = Field(description="One or two sentences")
    objections: list[str] = Field(
        default_factory=list, description="For a challenge: each concrete gap, with the check that would settle it")


GUIDE = "\n\nFor reference, the team's investigation guide. Only the lead calls submit_report, not you.\n---\n{guide}"

PLAN_SYSTEM = """You lead an incident investigation team. Read the briefing and propose up to {limit} competing
hypotheses about the root cause, most likely first. Your investigators will test them in parallel.

- Each hypothesis names one suspect from the known services and one failure mode.
- Make them genuinely different: different suspects, or different failure modes of the same suspect.
  Include at least one hypothesis that is not the most obvious reading of the symptom.
- Say what evidence would confirm each one and what would refute it.

- The briefing may show stopped containers. Hypothesise about one only if it plausibly sits on the
  path of the reported symptom; an old, unrelated stopped container is not a suspect.
- The reported problem may not exist. Your investigators will check whether the symptom is real.

Call submit_plan."""

INVESTIGATOR_SYSTEM = """You are an investigator on an incident team. You are assigned ONE hypothesis. Test it.

- Look for evidence that refutes it as hard as for evidence that confirms it.
- You have {budget} tool calls. Ask for several in the same turn when they are independent.
- Then call submit_finding: supported, refuted or inconclusive. Quote numbers and log text.
- Say whether what you found is happening NOW or already stopped (compare last_error_seen with
  newest_line_seen in get_logs).
- Also check whether the reported symptom shows up at all (the error they named, failing requests).
  If you find no trace of it, say so plainly in your summary.
- If the evidence points at a different service, name it in other_suspect.
- Only state facts that appear in tool outputs."""

FORCE_FINDING = "Your tool calls are used up. Call submit_finding now with what you have seen."

BRIEF = """TEAM FINDINGS. {count} investigators each tested one hypothesis in parallel:

{findings}

You are the lead. Weigh these findings against each other. Their tool results are reliable: cite them
as evidence and do not repeat a check an investigator already ran. Only if something essential was
never checked, run that check yourself (you have {budget} tool calls). Then call submit_report.
If every hypothesis was refuted and no finding shows the reported symptom, the answer is not_reproduced
with root_cause_service "none": do not fall back on blaming whatever container happens to be stopped."""

REVIEW_SYSTEM = """You are the reviewer on an incident team. Try to disprove the lead's root cause report before
it reaches a human. You see the briefing, the investigators' findings, the lead's own checks and the report.

Check the timing too: if the evidence shows the errors stopped and requests succeed since, the report must say
still_happening=false and must not describe the problem as current. Challenge a report that presents a
recovered problem, or brief start-up errors, as an ongoing failure.

Start with the most important check: does the evidence show the problem the developer REPORTED, and does it
link the blamed container to that problem? A container that is merely stopped, with nothing connecting it
to the reported symptom (no error naming it, no matching timing, stopped long before), is not a root cause.
If the report blames one anyway, challenge it and say the answer should be not_reproduced. A report of
not_reproduced is acceptable when the checks cover the path the symptom describes.

Otherwise, challenge only for a concrete gap:
- evidence that contradicts the conclusion, or timing that does not line up
- another service that explains the same evidence better (often a dependency of the one blamed)
- a category that does not fit the evidence
- a recommended action that would not fix the stated cause

Do not challenge to ask for more certainty than the evidence can give, or for wording.
Call submit_review. For a challenge, list each objection with the check that would settle it."""

CHALLENGE = """THE REVIEWER CHALLENGED YOUR REPORT: {reasoning}
{objections}

Address each objection: run the missing checks if you can, then call submit_report again.
Submit the same conclusion if the evidence holds, or a revised one if it does not."""


def render_findings(findings: list[dict]) -> str:
    blocks = []
    for f in sorted(findings, key=lambda f: f["id"]):
        lines = [f"{f['id']} [{f['verdict'].upper()}] {f['statement']} (suspect: {f['suspect']})", f"  {f['summary']}"]
        lines += [f"  - {e['source_tool']}: {e['finding']}" for e in f["evidence"]]
        if f.get("other_suspect"):
            lines.append(f"  Points instead at: {f['other_suspect']}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def usage_of(reply) -> list[dict]:
    meta = getattr(reply, "usage_metadata", None)
    return [{"input_tokens": meta["input_tokens"], "output_tokens": meta["output_tokens"]}] if meta else []


async def run_investigator(agent: str, hypothesis: dict, briefing: str, *, worker: Runnable, finisher: Runnable,
                           system: str, call_tool: Callable[[str, dict, str], Awaitable[ToolMessage]],
                           text_of: Callable[[ToolMessage], str], read_tools: tuple[str, ...], budget: int,
                           emit: Callable[[dict], None]) -> dict:
    """One investigator tests one hypothesis with its own tool budget. Returns a state update."""
    messages: list[AnyMessage] = [SystemMessage(system), HumanMessage(
        f"{briefing}\n\nYOUR HYPOTHESIS ({agent}): {hypothesis['statement']}\n"
        f"Start at: {hypothesis['suspect']}\nWhat would settle it: {hypothesis['test']}")]
    calls: list[dict] = []
    usage: list[dict] = []
    finding: Finding | None = None
    emit({"type": "agent_started", "agent": agent})
    try:
        while finding is None:
            forced = len(calls) >= budget
            if forced:
                messages.append(HumanMessage(FORCE_FINDING))
            reply = await (finisher if forced else worker).ainvoke(messages)
            messages.append(reply)
            usage += usage_of(reply)
            for call in reply.tool_calls:
                if call["name"] == FINDING_TOOL:
                    try:
                        finding = Finding.model_validate(call["args"])
                        result = ToolMessage(content="recorded", tool_call_id=call["id"], name=FINDING_TOOL)
                    except ValidationError as exc:
                        result = ToolMessage(content=f"Malformed finding: {exc}", tool_call_id=call["id"],
                                             name=FINDING_TOOL)
                elif call["name"] in read_tools:
                    calls.append({"name": call["name"], "args": call["args"], "agent": agent})
                    emit({"type": "tool_call", "agent": agent, "id": call["id"], "name": call["name"],
                          "args": call["args"]})
                    result = await call_tool(call["name"], call["args"], call["id"])
                    emit({"type": "tool_result", "agent": agent, "id": call["id"], "name": call["name"],
                          "content": text_of(result)[:1500]})
                else:
                    result = ToolMessage(content=f"Tool error: '{call['name']}' is not available.",
                                         tool_call_id=call["id"], name=call["name"])
                messages.append(result)
            if forced or not reply.tool_calls:
                break  # asked for a finding and got none, or answered in prose
        summary = "The investigator did not report a finding."
    except Exception as exc:  # one investigator failing (rate limit, bad reply) must not stop the team
        summary = f"The investigator failed: {type(exc).__name__}: {exc}"[:300]
    result = (finding or Finding(verdict="inconclusive", summary=summary)).model_dump()
    used = {c["name"] for c in calls}
    result["evidence"] = [e for e in result["evidence"] if e["source_tool"] in used]  # only tools it really called
    record = {"id": agent, "statement": hypothesis["statement"], "suspect": hypothesis["suspect"], **result}
    emit({"type": "finding", "agent": agent, **{k: record[k] for k in ("verdict", "summary", "other_suspect")}})
    return {"findings": [record], "team_calls": calls, "usage": usage}
