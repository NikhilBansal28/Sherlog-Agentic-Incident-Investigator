import sqlite3

import pytest

from sherlog import knowledge, telemetry
from sherlog.simulator import SCENARIOS, SERVICES, generate


def test_generation_is_deterministic(tmp_path):
    a = generate(SCENARIOS[0], tmp_path / "a.db", seed=1)
    b = generate(SCENARIOS[0], tmp_path / "b.db", seed=1)
    dump = lambda p: list(sqlite3.connect(p).execute("SELECT * FROM metrics ORDER BY rowid"))
    assert dump(a) == dump(b)


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.id)
def test_scenarios_are_well_formed(scenario, tmp_path):
    assert scenario.truth_service in SERVICES
    db = generate(scenario, tmp_path / "s.db")
    for effect in scenario.effects:  # every declared effect is visible through the query layer
        points = telemetry.query_metric(db, effect.service, effect.metric, 6)["points"]
        latest = sum(p["avg"] for p in points) / len(points)
        assert abs(latest - effect.value) < abs(effect.value) * 0.35 + 1
    for pattern in scenario.logs:
        groups = telemetry.search_logs(db, pattern.service, pattern.level, minutes_back=240)["log_groups"]
        assert pattern.message in [g["message"] for g in groups]


def test_metric_shows_when_the_fault_started(incident_db):
    points = telemetry.query_metric(incident_db, "payments-service", "error_rate_pct", 60)["points"]
    assert points[0]["avg"] < 2 and points[-1]["avg"] > 30
    assert [p["from_minutes_ago"] for p in points] == sorted((p["from_minutes_ago"] for p in points), reverse=True)


def test_logs_are_grouped_with_errors_first(incident_db):
    groups = telemetry.search_logs(incident_db, "payments-service")["log_groups"]
    assert groups[0]["level"] == "ERROR" and "KeyError" in groups[0]["message"]
    assert groups[0]["count"] > 100 and groups[0]["first_seen_minutes_ago"] == 13


def test_bad_arguments_give_helpful_errors(incident_db):
    with pytest.raises(telemetry.TelemetryError, match="Valid services"):
        telemetry.search_logs(incident_db, "billing")
    with pytest.raises(telemetry.TelemetryError, match="Available"):
        telemetry.query_metric(incident_db, "orders-db", "error_rate_pct")


@pytest.mark.parametrize(("query", "expected"), [
    ("x509 certificate has expired", "Expired TLS certificates"),
    ("OOMKilled container restarting memory climbing", "Memory leaks"),
    ("QueuePool limit reached connection timed out", "Application connection pool exhaustion"),
    ("ReadTimeout calling external payment API", "Third-party provider degradation"),
])
def test_runbook_search_ranks_the_relevant_runbook_first(query, expected):
    assert knowledge.search(query)["runbooks"][0]["title"] == expected


def test_runbook_search_handles_empty_and_odd_queries():
    assert knowledge.search("")["runbooks"] == []
    assert isinstance(knowledge.search('"; DROP TABLE runbooks; -- AND OR NOT')["runbooks"], list)
