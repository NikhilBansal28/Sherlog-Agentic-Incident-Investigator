"""Watch mode, fix verification, incident memory, follow-up questions and postmortems."""

import json

from conftest import ScriptedModel, call, report
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from langchain_core.tools import StructuredTool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from sherlog import postmortem
from sherlog.agent.environments import LIVE
from sherlog.agent.graph import build_graph
from sherlog.api import app, get_model
from sherlog.live import docker_tools as docker
from sherlog.live.watcher import Finding, Watcher, describe, detect
from sherlog.store import Store, memory_text


# ---------- fix verification and memory (the live graph, with fake Docker tools) ----------
def _live_tools(restarted: list[str]) -> list[StructuredTool]:
    listing = json.dumps({"containers": [{"service": "orders", "state": "running"},
                                         {"service": "redis", "state": "exited"}]})

    def list_containers() -> str:
        return listing

    def get_logs(service: str, minutes_back: int = 15) -> str:
        return json.dumps({"service": service, "log_groups": [{"example": "Connection refused", "count": 3}]})

    def inspect_container(service: str) -> str:
        return json.dumps({"service": service, "state": "exited"})

    def restart_container(service: str) -> str:
        restarted.append(service)
        return json.dumps({"status": "executed", "service": service}, separators=(",", ":"))

    functions = [list_containers, get_logs, inspect_container, restart_container]
    return [StructuredTool.from_function(f, name=f.__name__, description=f.__name__) for f in functions] + [
        StructuredTool.from_function(lambda: "{}", name=name, description=name) for name in ("get_stats", "get_events")]


def _live_report() -> AIMessage:
    return call("submit_report", root_cause_service="redis", category="dependency_down", summary="redis is stopped",
                evidence=[{"source_tool": "inspect_container", "finding": "state exited"}],
                recommended_action="restart_container", confidence=0.9, fix_steps=["docker start redis"])


async def _diagnose_and_approve(verdict: AIMessage, graph_input: dict | None = None):
    restarted: list[str] = []
    model = ScriptedModel(replies=[call("get_logs", service="orders"), call("inspect_container", service="redis"),
                                   _live_report(), verdict])
    graph = build_graph(model, _live_tools(restarted), env=LIVE, require_approval=True, verify_delay=0,
                        checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "t"}}
    await graph.ainvoke({"messages": [], "problem": "checkout fails"} | (graph_input or {}), config)
    assert restarted == []  # nothing runs before approval
    state = await graph.ainvoke(Command(resume="approve"), config)
    return state, restarted


async def test_fix_is_verified_after_it_is_executed():
    state, restarted = await _diagnose_and_approve(
        call("submit_verification", resolved=True, summary="redis is running and the errors stopped"))
    assert restarted == ["redis"]
    assert state["verification"] == {"resolved": True, "summary": "redis is running and the errors stopped"}
    fresh = state["messages"][-3].content  # the data the verdict was based on
    assert "CONTAINERS NOW" in fresh and "LOGS OF redis" in fresh and "LOGS OF orders" in fresh


async def test_verification_reports_a_fix_that_did_not_work():
    state, _ = await _diagnose_and_approve(call("submit_verification", resolved=False, summary="still refusing"))
    assert state["verification"]["resolved"] is False


async def test_missing_verdict_is_reported_as_unverified():
    state, restarted = await _diagnose_and_approve(AIMessage(content="looks fine to me"))
    assert restarted == ["redis"] and state["verification"]["resolved"] is None


def _nothing_found(**changes) -> AIMessage:
    args = {"root_cause_service": "none", "category": "not_reproduced", "recommended_action": "none",
            "summary": "No container shows a 401, and every service on the path is answering.", "confidence": 0.8,
            "evidence": [{"source_tool": "get_logs", "finding": "orders logs show only successful requests"}],
            "fix_steps": ["Tell me the exact error text and when it happened"]} | changes
    return call("submit_report", **args)


async def test_a_problem_that_cannot_be_found_is_reported_as_such():
    """An old stopped container must not be blamed, and nothing is offered for restart."""
    restarted: list[str] = []
    model = ScriptedModel(replies=[
        call("get_logs", service="orders"),
        _nothing_found(),  # rejected: only one container inspected so far
        call("inspect_container", service="redis"),
        _nothing_found(root_cause_service="redis"),  # rejected: a cause and "not found" cannot be mixed
        _nothing_found(),
    ])
    graph = build_graph(model, _live_tools(restarted), env=LIVE, require_approval=True, checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "t"}}
    state = await graph.ainvoke({"messages": [], "problem": "getting error 401"}, config)
    rejections = [m.content for m in state["messages"] if "REJECTED" in str(m.content)]
    assert "at least two containers" in rejections[0] and "together" in rejections[1]
    assert state["report"]["root_cause_service"] == "none" and state["report"]["category"] == "not_reproduced"
    assert not (await graph.aget_state(config)).next and restarted == []  # finished: there is nothing to approve


def test_nothing_found_is_not_recalled_as_a_past_cause(tmp_path):
    store = Store(tmp_path)
    record = _live_record(store, "a", "getting error 401", "none")
    record["report"]["category"] = "not_reproduced"
    store.save(record)
    assert store.similar("getting error 401", None) == []
    text = postmortem.render(record)
    assert "The reported problem was not found" in text and "## Root cause" not in text


async def test_past_incidents_are_given_as_hints():
    state, _ = await _diagnose_and_approve(call("submit_verification", resolved=True, summary="ok"),
                                           {"memory": "- earlier: redis was stopped"})
    briefing = state["messages"][0].content
    assert "SIMILAR PAST INCIDENTS" in briefing and "redis was stopped" in briefing and "not evidence" in briefing


def _live_record(store: Store, record_id: str, problem: str, service: str, project: str | None = None, **extra) -> dict:
    record = {"id": record_id, "scenario_id": "live", "mode": "live", "status": "completed", "problem": problem,
              "project": project, "events": [{"type": "tool_call", "name": "get_logs", "args": {"service": service}},
                                              {"type": "tool_result", "name": "get_logs", "content": "refused"}],
              "report": {"root_cause_service": service, "category": "dependency_down", "summary": f"{service} is down.",
                         "evidence": [{"source_tool": "get_logs", "finding": "refused"}], "ruled_out": [],
                         "recommended_action": "restart_container", "confidence": 0.9,
                         "fix_steps": [f"docker start {service}"]}} | extra
    store.save(record)
    return record


def test_memory_finds_similar_incidents_of_the_same_project(tmp_path):
    store = Store(tmp_path)
    _live_record(store, "a", "checkout returns 502 errors", "redis", remediation="done",
                 verification={"resolved": True, "summary": "ok"})
    _live_record(store, "b", "login page is slow", "postgres")
    _live_record(store, "c", "checkout returns 502 errors", "payments", project="other-project")
    found = store.similar("checkout gives 502 errors again", None)
    assert [r["id"] for r in found] == ["a"]
    text = memory_text(found)
    assert "root cause redis" in text and "executed and verified" in text
    assert store.similar("the disk is full", None) == []


# ---------- watch mode ----------
def _row(state: str = "running", **extra) -> dict:
    return {"state": state, "restart_count": 0} | extra


def test_detects_what_went_wrong_between_two_checks():
    before = {"redis": _row(), "orders": _row(), "payments": _row(health="healthy"), "gateway": _row()}
    after = {"redis": _row("exited", exit_code=0), "orders": _row(restart_count=2),
             "payments": _row(health="unhealthy"), "gateway": _row(), "new": _row("exited")}
    findings = detect(before, after)
    assert [(f.service, f.reason) for f in findings] == [
        ("redis", "stopped"), ("orders", "restarted"), ("payments", "unhealthy")]
    assert "container 'redis' stopped running" in describe(findings)
    assert detect(after, after) == []  # an existing failure is not reported again
    killed = detect({"api": _row()}, {"api": _row("exited", exit_code=137, oom_killed=True)})
    assert killed[0].reason == "oom_killed"


async def test_watcher_investigates_once_and_respects_the_cooldown(monkeypatch):
    listings = iter([{"redis": _row()}, {"redis": _row("exited", exit_code=1)}, {"redis": _row()},
                     {"redis": _row()}, {"redis": _row("exited", exit_code=1)}, {"redis": _row("exited")}])
    investigated: list[str] = []

    async def investigate(problem: str, findings: list[Finding]) -> dict:
        investigated.append(problem)
        return {"id": "inv-1"}

    watcher = Watcher(investigate, settle=0, cooldown=600)
    monkeypatch.setattr(watcher, "_listing", lambda: next(listings))
    assert await watcher.poll_once() is None  # the first check only records the starting state
    detection = await watcher.poll_once()  # redis went down: investigate (and re-read the state afterwards)
    assert detection["investigation_id"] == "inv-1" and "redis" in investigated[0]
    assert await watcher.poll_once() is None  # nothing changed
    assert await watcher.poll_once() is None  # down again, but inside the cooldown
    assert len(investigated) == 1 and len(watcher.status()["detections"]) == 1


async def test_watcher_stops_at_the_hourly_cap(monkeypatch):
    states = [{"a": _row(), "b": _row()}, {"a": _row("exited"), "b": _row()}, {"a": _row("exited"), "b": _row()},
              {"a": _row("exited"), "b": _row("exited")}]
    listings = iter(states)
    runs = []

    async def investigate(problem, findings):
        runs.append(problem)

    watcher = Watcher(investigate, settle=0, max_per_hour=1)
    monkeypatch.setattr(watcher, "_listing", lambda: next(listings))
    for _ in range(3):
        await watcher.poll_once()
    assert len(runs) == 1  # the second failure is not investigated: the cap protects the model quota


def test_watch_can_be_switched_on_and_off(monkeypatch):
    monkeypatch.setattr(docker, "list_containers", lambda project=None: {"containers": []})
    app.dependency_overrides[get_model] = lambda: ScriptedModel(replies=[AIMessage(content="")])
    try:
        with TestClient(app) as client:
            assert client.get("/watch").json()["enabled"] is False
            started = client.post("/watch", json={"enabled": True, "project": "shop"}).json()
            assert started["enabled"] is True and started["project"] == "shop"
            assert client.get("/watch").json()["enabled"] is True
            assert client.post("/watch", json={"enabled": False}).json()["enabled"] is False
    finally:
        app.dependency_overrides.clear()


# ---------- follow-up questions and postmortems ----------
def test_follow_up_question_and_postmortem():
    script = [call("search_logs", service="payments-service"), report()]
    app.dependency_overrides[get_model] = lambda: ScriptedModel(replies=script)
    try:
        client = TestClient(app)
        record = client.post("/investigations", json={"scenario_id": "payments-bad-deploy",
                                                      "require_approval": False}).json()
        app.dependency_overrides[get_model] = lambda: ScriptedModel(
            replies=[AIMessage(content=[{"type": "text", "text": "The KeyError started right after v2.14.0."}])])
        reply = client.post(f"/investigations/{record['id']}/ask", json={"question": "Why payments?"})
        assert reply.json() == {"question": "Why payments?", "answer": "The KeyError started right after v2.14.0."}
        assert client.post(f"/investigations/{record['id']}/ask", json={"question": ""}).status_code == 422

        document = client.get(f"/investigations/{record['id']}/postmortem")
        assert document.headers["content-type"].startswith("text/markdown")
        assert "## Root cause" in document.text and "**payments-service**" in document.text
        assert "`search_logs(" in document.text and "Why payments?" in document.text
        assert client.get("/investigations/nope/postmortem").status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_postmortem_records_the_outcome_of_the_fix(tmp_path):
    record = _live_record(Store(tmp_path), "a", "checkout fails", "redis", trigger="watch", decision="approve",
                          remediation='{"status":"executed"}', verification={"resolved": False, "summary": "Still down."})
    text = postmortem.render(record)
    assert "Sherlog watch mode" in text and "Fix did NOT resolve the problem" in text and "Still down." in text
    assert "1. docker start redis" in text
    assert "did not produce a grounded report" in postmortem.render(record | {"report": None})
