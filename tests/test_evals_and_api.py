import asyncio
import json

from conftest import ScriptedModel, call, report
from fastapi.testclient import TestClient

from sherlog.api import app, get_model
from sherlog.evals import run_evals, summarise
from sherlog.simulator import SCENARIOS


async def test_baseline_runs_on_every_scenario():
    rows = await run_evals("baseline")
    assert len(rows) == len(SCENARIOS)
    summary = summarise(rows)
    assert 0 < summary["full_accuracy"] < 1  # useful as a baseline: neither trivial nor perfect


async def test_agent_eval_scores_against_ground_truth():
    model = ScriptedModel(replies=[call("search_logs", service="payments-service"), report()])
    rows = await run_evals("agent", model, scenarios=SCENARIOS[:2])
    assert [r.category_correct for r in rows] == [True, False]  # scripted answer only fits scenario 1
    assert rows[0].tool_calls == 1


def test_api_investigation_with_approval():
    script = [call("search_logs", service="payments-service"), report()]
    app.dependency_overrides[get_model] = lambda: ScriptedModel(replies=script)
    try:
        client = TestClient(app)
        assert len(client.get("/scenarios").json()) == len(SCENARIOS)
        assert client.post("/investigations", json={"scenario_id": "nope"}).status_code == 404

        started = client.post("/investigations", json={"scenario_id": "payments-bad-deploy"}).json()
        assert started["status"] == "awaiting_approval"
        assert started["report"]["root_cause_service"] == "payments-service"

        url = f"/investigations/{started['id']}/decision"
        done = client.post(url, json={"decision": "approve"}).json()
        assert done["status"] == "completed" and "executed" in done["remediation"]
        assert client.post(url, json={"decision": "approve"}).status_code == 404

        listed = client.get("/investigations").json()
        assert [r["id"] for r in listed] == [started["id"]] and listed[0]["decision"] == "approve"
        saved = client.get(f"/investigations/{started['id']}").json()
        assert [e["type"] for e in saved["events"]][:2] == ["tool_call", "tool_result"]
        assert client.get("/investigations/unknown").status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_ui_and_live_event_stream():
    script = [call("search_logs", service="api-gateway"), report(), call("search_logs", service="payments-service"),
              report()]
    app.dependency_overrides[get_model] = lambda: ScriptedModel(replies=script)
    try:
        client = TestClient(app)
        assert "<title>Sherlog</title>" in client.get("/").text
        assert "api-gateway" in client.get("/service-map").json()

        body = client.get("/investigations/stream", params={"scenario_id": "payments-bad-deploy"}).text
        events = [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]
        assert [e["type"] for e in events] == [
            "tool_call", "tool_result", "report_submitted", "report_rejected",
            "tool_call", "tool_result", "report_submitted", "report_accepted", "result"]
        assert events[-1]["status"] == "awaiting_approval"
        assert events[-1]["expected"] == {"service": "payments-service", "category": "bad_deploy"}
    finally:
        app.dependency_overrides.clear()


def test_eval_results_endpoint(tmp_path, monkeypatch):
    from sherlog import api
    from sherlog.evals import save

    monkeypatch.setattr(api, "EVAL_RESULTS", tmp_path)
    assert TestClient(app).get("/evals").json() == []
    rows = asyncio.run(run_evals("baseline"))
    save(rows, "baseline", tmp_path)
    [run] = TestClient(app).get("/evals").json()
    assert run["label"] == "baseline" and len(run["rows"]) == len(SCENARIOS)


def test_health_is_always_open():
    assert TestClient(app).get("/health").json() == {"status": "ok"}


def test_access_token_guards_every_route(monkeypatch):
    monkeypatch.setenv("SHERLOG_API_TOKEN", "s3cret-token")
    client = TestClient(app)
    assert client.get("/health").status_code == 200  # a liveness probe has no token
    assert client.get("/").status_code == 200  # the page loads, then asks for the token
    for path in ("/status", "/investigations", "/live/containers", "/evals", "/watch"):
        assert client.get(path).status_code == 401, path
    assert client.post("/watch", json={"enabled": False}).status_code == 401

    assert client.get("/status", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/status", headers={"Authorization": "Bearer s3cret-token"}).status_code == 200


def test_login_trades_the_token_for_a_cookie(monkeypatch):
    monkeypatch.setenv("SHERLOG_API_TOKEN", "s3cret-token")
    client = TestClient(app)
    assert client.post("/login", json={"token": "nope"}).status_code == 401
    assert client.get("/status").status_code == 401

    reply = client.post("/login", json={"token": "s3cret-token"})
    assert reply.status_code == 200
    cookie = reply.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert client.get("/status").status_code == 200  # the browser, and its event streams, now get in


def test_serve_refuses_a_network_address_without_a_token(monkeypatch):
    from typer.testing import CliRunner

    from sherlog import cli

    started = []
    monkeypatch.setattr("uvicorn.run", lambda *args, **kwargs: started.append(kwargs))
    refused = CliRunner().invoke(cli.app, ["serve", "--host", "0.0.0.0"])
    assert refused.exit_code == 1 and "SHERLOG_API_TOKEN" in refused.output and not started

    monkeypatch.setenv("SHERLOG_API_TOKEN", "s3cret-token")
    assert CliRunner().invoke(cli.app, ["serve", "--host", "0.0.0.0"]).exit_code == 0
    assert started == [{"host": "0.0.0.0", "port": 8000}]
    assert CliRunner().invoke(cli.app, ["serve"]).exit_code == 0  # localhost never needs one
