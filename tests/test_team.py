"""Team mode: a lead plans hypotheses, investigators test them in parallel, a reviewer challenges the report."""

import asyncio
from typing import Any

from conftest import call, report
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from sherlog.agent import investigate, resume


class TeamModel(BaseChatModel):
    """Plays every role. The role is known from the tools the model was bound to, as with a real provider."""

    # typed Any so that every bound copy shares the same objects
    scripts: Any  # role -> replies, replayed in order (the last one repeats)
    cursors: Any  # role -> how many replies were used
    role: str = "lead"
    seen: Any  # role -> the prompts it received

    @property
    def _llm_type(self) -> str:
        return "team"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "TeamModel":
        names = {t.name for t in tools}
        role = next((r for r, tool in [("planner", "submit_plan"), ("reviewer", "submit_review"),
                                       ("investigator", "submit_finding")] if tool in names), "lead")
        return self.model_copy(update={"role": role})  # scripts and cursors stay shared

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        self.seen.setdefault(self.role, []).append(messages)
        if self.role == "investigator":  # stateless, because investigators run concurrently
            done = any(isinstance(m, ToolMessage) for m in messages)
            hypothesis = next(h for h in ("H1", "H2", "H3") if f"({h})" in messages[1].content)
            reply = self.scripts["investigator"][hypothesis][1 if done else 0]
        else:
            script = self.scripts[self.role]
            reply = script[min(self.cursors.get(self.role, 0), len(script) - 1)]
            self.cursors[self.role] = self.cursors.get(self.role, 0) + 1
        if isinstance(reply, Exception):
            raise reply
        return ChatResult(generations=[ChatGeneration(message=reply.model_copy(update={"id": None}))])


PLAN = call("submit_plan", hypotheses=[
    {"statement": "A payments release broke checkout", "suspect": "payments-service", "test": "errors start at the deploy"},
    {"statement": "The payments database is slow", "suspect": "payments-db", "test": "latency rises on the database"},
])


def finding(verdict: str, tool: str = "search_logs") -> AIMessage:
    return call("submit_finding", verdict=verdict, summary=f"{verdict} by the logs",
                evidence=[{"source_tool": tool, "finding": "KeyError 'currency_code'"}])


def team_model(**overrides) -> TeamModel:
    scripts = {
        "planner": [PLAN],
        "investigator": {"H1": [call("search_logs", service="payments-service"), finding("supported")],
                         "H2": [call("query_metric", service="payments-db", metric="latency_p99_ms"), finding("refuted", "query_metric")]},
        "lead": [report()],
        "reviewer": [call("submit_review", verdict="accept", reasoning="The evidence lines up.")],
    } | overrides
    return TeamModel(scripts=scripts, cursors={}, seen={})


async def test_team_plans_investigates_in_parallel_and_reviews(incident_db):
    events = []
    model = team_model()
    result = await investigate(incident_db, model, team=True, on_event=events.append)
    assert result.status == "completed" and result.report.root_cause_service == "payments-service"
    assert [h["id"] for h in result.team["hypotheses"]] == ["H1", "H2"]
    assert [(f["id"], f["verdict"]) for f in result.team["findings"]] == [("H1", "supported"), ("H2", "refuted")]
    assert result.team["review"]["verdict"] == "accept"
    # every investigator's tool call is counted and attributed
    assert sorted((c["agent"], c["name"]) for c in result.tool_calls) == [("H1", "search_logs"), ("H2", "query_metric")]
    types = [e["type"] for e in events]
    assert types[0] == "plan" and types.count("finding") == 2 and types[-1] == "review"
    assert {e["agent"] for e in events if e["type"] == "tool_call"} == {"H1", "H2"}
    # the lead received both findings before it reported
    briefing = model.seen["lead"][0][-1].content
    assert "H1 [SUPPORTED]" in briefing and "H2 [REFUTED]" in briefing


async def test_lead_may_blame_a_service_only_an_investigator_inspected(incident_db):
    # the lead itself makes no tool calls: the guardrail accepts the investigators' inspection and tools
    result = await investigate(incident_db, team_model(), team=True)
    assert result.rejections == 0
    # but not a service nobody on the team looked at
    model = team_model(lead=[report(service="orders-service"), report()])
    result = await investigate(incident_db, model, team=True)
    assert result.rejections == 1 and result.report.root_cause_service == "payments-service"


async def test_reviewer_challenge_sends_the_report_back_once(incident_db):
    challenge = call("submit_review", verdict="challenge", reasoning="The database was not ruled out.",
                     objections=["Check payments-db latency before blaming the release"])
    model = team_model(reviewer=[challenge], lead=[
        report(), call("query_metric", service="payments-db", metric="latency_p99_ms"), report()])
    events = []
    result = await investigate(incident_db, model, team=True, on_event=events.append)
    assert result.status == "completed" and result.team["review"]["verdict"] == "challenge"
    assert model.cursors["reviewer"] == 1  # the revised report is not reviewed again
    assert ("lead" not in [c.get("agent") for c in result.tool_calls]) and len(result.tool_calls) == 3
    assert "REVIEWER CHALLENGED" in model.seen["lead"][1][-1].content
    assert [e["type"] for e in events].count("report_accepted") == 2


async def test_challenged_report_stands_if_the_revision_goes_nowhere(incident_db):
    challenge = call("submit_review", verdict="challenge", reasoning="Not convinced.", objections=["Look again"])
    model = team_model(reviewer=[challenge], lead=[report(), AIMessage(content="I stand by it.")])
    result = await investigate(incident_db, model, team=True)
    assert result.status == "completed" and result.report.root_cause_service == "payments-service"


async def test_failures_inside_the_team_do_not_fail_the_investigation(incident_db, monkeypatch):
    real_sleep = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda _seconds: real_sleep(0))  # skip the retry backoff
    # one investigator crashes, another cites a tool it never called, and the reviewer errors out
    model = team_model(
        investigator={"H1": [RuntimeError("429 quota"), finding("supported")],
                      "H2": [call("search_logs", service="payments-db"), finding("supported", tool="query_metric")]},
        lead=[call("search_logs", service="payments-service"), report()],
        reviewer=[RuntimeError("503")])
    result = await investigate(incident_db, model, team=True)
    h1, h2 = result.team["findings"]
    assert h1["verdict"] == "inconclusive" and "failed" in h1["summary"]
    assert h2["evidence"] == []  # evidence from a tool the investigator did not call is dropped
    assert result.status == "completed" and result.team["review"]["verdict"] == "accept"


async def test_without_a_plan_the_lead_investigates_alone(incident_db):
    model = team_model(planner=[AIMessage(content="no idea")],
                       lead=[call("search_logs", service="payments-service"), report()])
    result = await investigate(incident_db, model, team=True)
    assert result.status == "completed" and result.team is None and len(result.tool_calls) == 1


async def test_team_report_still_waits_for_approval(incident_db):
    paused = await investigate(incident_db, team_model(), team=True, require_approval=True)
    assert paused.status == "awaiting_approval"
    done = await resume(incident_db, team_model(), paused.thread_id, "approve")
    assert done.status == "completed" and done.remediation and done.team["hypotheses"]
