"""Agent tests. They use the real MCP server over stdio and a scripted model."""

import sqlite3

from conftest import ScriptedModel, call, report
from langchain_core.messages import AIMessage

from sherlog.agent import investigate, resume


async def test_investigates_and_reports(incident_db):
    model = ScriptedModel(replies=[
        call("search_logs", service="payments-service", level="ERROR"),
        call("list_changes", service="payments-service"),
        report(),
    ])
    result = await investigate(incident_db, model)
    assert result.status == "completed"
    assert result.report.root_cause_service == "payments-service"
    assert [c["name"] for c in result.tool_calls] == ["search_logs", "list_changes"]
    assert result.rejections == 0


async def test_rejects_blaming_a_service_it_never_inspected(incident_db):
    model = ScriptedModel(replies=[
        call("search_logs", service="api-gateway"),
        report(service="payments-service"),  # never looked at payments-service
        call("search_logs", service="payments-service"),
        report(service="payments-service"),
    ])
    result = await investigate(incident_db, model)
    assert result.rejections == 1
    assert result.status == "completed"


async def test_rejects_evidence_from_a_tool_it_never_called(incident_db):
    model = ScriptedModel(replies=[
        call("search_logs", service="payments-service"),
        report(tool="query_metric"),
        report(tool="search_logs"),
    ])
    result = await investigate(incident_db, model)
    assert result.rejections == 1 and result.report is not None


async def test_fails_closed_when_report_is_never_grounded(incident_db):
    model = ScriptedModel(replies=[report(service="not-a-service")])
    result = await investigate(incident_db, model)
    assert result.status == "failed" and result.report is None
    assert result.rejections == 3


async def test_tool_budget_forces_a_report(incident_db):
    model = ScriptedModel(replies=[
        call("search_logs", service="payments-service"),
        call("search_logs", service="orders-service"),
        report(),
    ])
    result = await investigate(incident_db, model, max_tool_calls=2)
    assert len(result.tool_calls) == 2 and result.status == "completed"


async def test_prose_answer_without_report_fails(incident_db):
    model = ScriptedModel(replies=[AIMessage(content="I think payments is broken.")])
    result = await investigate(incident_db, model)
    assert result.status == "failed"


async def test_bad_tool_arguments_do_not_crash(incident_db):
    model = ScriptedModel(replies=[
        call("search_logs", service="billing"),
        call("query_metric", service="payments-service"),  # missing required argument
        call("search_logs", service="payments-service"),
        report(),
    ])
    result = await investigate(incident_db, model)
    assert result.status == "completed"


def _remediations(db):
    return list(sqlite3.connect(db).execute("SELECT service, description FROM changes WHERE kind='remediation'"))


async def test_remediation_waits_for_approval(incident_db):
    model = ScriptedModel(replies=[call("search_logs", service="payments-service"), report()])
    paused = await investigate(incident_db, model, require_approval=True)
    assert paused.status == "awaiting_approval"
    assert _remediations(incident_db) == []

    done = await resume(incident_db, model, paused.thread_id, "approve")
    assert done.status == "completed"
    assert _remediations(incident_db) == [("payments-service", "rollback_deploy")]


async def test_rejected_remediation_is_not_executed(incident_db):
    model = ScriptedModel(replies=[call("search_logs", service="payments-service"), report()])
    paused = await investigate(incident_db, model, require_approval=True)
    done = await resume(incident_db, model, paused.thread_id, "reject")
    assert done.status == "completed" and done.remediation is None
    assert _remediations(incident_db) == []


async def test_paused_investigation_survives_a_restart(incident_db, tmp_path):
    checkpoints = tmp_path / "checkpoints.db"
    model = ScriptedModel(replies=[call("search_logs", service="payments-service"), report()])
    paused = await investigate(incident_db, model, require_approval=True, checkpoint_db=checkpoints)
    assert paused.status == "awaiting_approval"

    # resume opens a new connection to the checkpoint file, as a restarted process would
    done = await resume(incident_db, model, paused.thread_id, "approve", checkpoint_db=checkpoints)
    assert done.status == "completed" and done.report.root_cause_service == "payments-service"
    assert _remediations(incident_db) == [("payments-service", "rollback_deploy")]


async def test_runbook_search_is_a_tool_but_not_evidence(incident_db):
    model = ScriptedModel(replies=[
        call("search_logs", service="payments-service"),
        call("search_runbooks", query="KeyError after release"),
        report(tool="search_runbooks"),  # runbooks alone are not evidence
        report(tool="search_logs"),
    ])
    result = await investigate(incident_db, model)
    assert [c["name"] for c in result.tool_calls] == ["search_logs", "search_runbooks"]
    assert result.rejections == 1 and result.status == "completed"


async def test_runbook_tool_can_be_switched_off(incident_db):
    model = ScriptedModel(replies=[
        call("search_runbooks", query="anything"),
        call("search_logs", service="payments-service"),
        report(),
    ])
    result = await investigate(incident_db, model, use_runbooks=False)
    assert result.status == "completed"  # the unavailable tool is refused, the run continues
