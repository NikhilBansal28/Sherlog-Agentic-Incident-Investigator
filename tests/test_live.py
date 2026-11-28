"""Live mode tests. Docker itself is faked, so these run anywhere."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from conftest import call
from langchain_core.messages import AIMessage

from sherlog.agent.environments import LIVE
from sherlog.agent.report import LiveReport, check_report
from sherlog.live import docker_tools as docker


def _stamp(seconds_ago: int) -> str:
    return (datetime.now(UTC) - timedelta(seconds=seconds_ago)).strftime("%Y-%m-%dT%H:%M:%S.%f000Z")


def _container(service: str, status: str = "running", **state) -> dict:
    return {
        "Id": f"id-{service}", "Name": f"/shop-{service}-1", "Created": _stamp(600), "RestartCount": 0,
        "State": {"Status": status, "ExitCode": 0, "OOMKilled": False, "StartedAt": _stamp(600),
                  "FinishedAt": _stamp(120), **state},
        "Config": {"Image": f"shop-{service}", "Labels": {"com.docker.compose.service": service,
                                                           "com.docker.compose.depends_on": "redis:service_started:false"},
                   "Env": ["PATH=/usr/bin", "DB_HOST=postgres", "API_TOKEN=abc123", "STRIPE_SECRET_KEY=sk_live_x",
                           "DATABASE_URL=postgresql://shop:hunter2@postgres:5432/shop"]},
        "HostConfig": {"Memory": 160 * 1_048_576, "RestartPolicy": {"Name": "unless-stopped"}},
    }


@pytest.fixture
def fake_docker(monkeypatch):
    containers = [_container("orders"), _container("redis", "exited", ExitCode=137, OOMKilled=True)]
    logs = "\n".join([
        f"{_stamp(90)} 2026-01-01 INFO request 1041 completed in 12 ms",
        f"{_stamp(80)} 2026-01-01 INFO request 1042 completed in 15 ms",
        f"{_stamp(70)} Traceback (most recent call last):",
        f'{_stamp(70)}   File "/app/main.py", line 88, in charge',
        f"{_stamp(70)} redis.exceptions.ConnectionError: Error 111 connecting to redis:6379. Connection refused.",
        f"{_stamp(40)} redis.exceptions.ConnectionError: Error 111 connecting to redis:6379. Connection refused.",
    ])
    calls = []

    def run(*args, timeout=20):
        calls.append(args)
        if args[0] == "ps":
            return "id-orders\nid-redis\n"
        if args[0] == "inspect":
            return json.dumps(containers)
        if args[0] == "logs":
            return logs
        return ""

    monkeypatch.setattr(docker, "_docker", run)
    return calls


def test_lists_containers_with_failure_details(fake_docker):
    rows = {row["service"]: row for row in docker.list_containers()["containers"]}
    assert rows["orders"]["state"] == "running" and rows["orders"]["depends_on"] == ["redis"]
    assert rows["redis"]["exit_code"] == 137 and rows["redis"]["oom_killed"] is True
    assert rows["redis"]["stopped"] == "2m ago"


def test_secrets_never_reach_the_model(fake_docker):
    text = json.dumps(docker.inspect_container("orders"))
    assert "abc123" not in text and "sk_live_x" not in text and "hunter2" not in text
    assert "DB_HOST=postgres" in text  # ordinary settings stay visible: wrong hosts are a common cause
    assert "postgresql://shop:***@postgres:5432/shop" in text


def test_logs_are_grouped_with_errors_first_and_stack_frames_dropped(fake_docker):
    groups = docker.get_logs("orders")["log_groups"]
    assert "ConnectionError" in groups[0]["example"] and groups[0]["count"] == 2
    assert groups[1]["count"] == 2 and "completed" in groups[1]["example"]  # 1041 and 1042 share a pattern
    assert not any("File " in g["example"] or "Traceback" in g["example"] for g in groups)


def test_only_known_containers_reach_the_docker_command_line(fake_docker):
    with pytest.raises(docker.LiveError, match="Unknown container"):
        docker.get_logs("orders; rm -rf /")
    with pytest.raises(docker.LiveError, match="Unknown container"):
        docker.restart_container("--help")
    assert all(args[0] in ("ps", "inspect") for args in fake_docker)


def test_live_report_guardrails():
    def live_report(service: str) -> LiveReport:
        return LiveReport(root_cause_service=service, category="dependency_down", summary="redis is stopped",
                          evidence=[{"source_tool": "inspect_container", "finding": "state exited"}],
                          recommended_action="restart_container", confidence=0.9, fix_steps=["docker start redis"])

    history: list[AIMessage] = [call("get_logs", service="orders"), call("inspect_container", service="redis")]
    listing = {"containers": [{"service": "orders"}, {"service": "redis"}]}
    containers = LIVE.services_from({"CONTAINERS": json.dumps(listing)})
    assert containers == {"orders", "redis"}
    assert check_report(live_report("redis"), history, containers) == []
    assert "not a known service" in check_report(live_report("mysql"), history, containers)[0]
    assert "never queried" in check_report(live_report("redis"), history[:1], containers)[0]


def test_logs_say_when_the_last_error_and_the_newest_line_were_seen(fake_docker):
    result = docker.get_logs("orders")  # the fixture's last error is 40 s old; nothing newer follows it
    assert result["last_error_seen"] == "40s ago" and result["newest_line_seen"] == "40s ago"
    assert docker.get_logs("orders", contains="completed")["last_error_seen"] == "no error lines"


def test_a_recovered_problem_cannot_be_restarted_or_left_without_a_decision():
    def report(**changes) -> LiveReport:
        return LiveReport(**({"root_cause_service": "redis", "category": "dependency_down", "confidence": 0.9,
                              "summary": "redis was down for a minute", "recommended_action": "restart_container",
                              "evidence": [{"source_tool": "get_logs", "finding": "errors stopped 3m ago"}],
                              "fix_steps": ["add a restart policy"]} | changes))

    history: list[AIMessage] = [call("get_logs", service="orders"), call("inspect_container", service="redis")]
    names = {"orders", "redis"}
    assert check_report(report(), history, names) == []  # still happening: a restart is a fair proposal
    assert "nothing to restart" in check_report(report(still_happening=False), history, names)[0]
    assert check_report(report(still_happening=False, recommended_action="none"), history, names) == []
    assert check_report(report(still_happening=False, recommended_action="fix_configuration"), history, names) == []
    assert "needs a recommended action" in check_report(report(recommended_action="none"), history, names)[0]


def test_a_container_removed_while_listing_is_not_an_error(monkeypatch):
    calls = {"inspect": 0}

    def run(*args, timeout=20):
        if args[0] == "ps":
            return "id-orders\nid-gone\n" if calls["inspect"] == 0 else "id-orders\n"
        calls["inspect"] += 1
        if calls["inspect"] == 1:
            raise docker.LiveError("docker inspect failed: error: no such object: id-gone")
        return json.dumps([_container("orders")])

    monkeypatch.setattr(docker, "_docker", run)
    monkeypatch.setattr(docker.time, "sleep", lambda _s: None)
    assert [row["service"] for row in docker.list_containers()["containers"]] == ["orders"]
