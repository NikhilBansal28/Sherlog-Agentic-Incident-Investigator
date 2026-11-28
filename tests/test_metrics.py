"""Metric history and early warnings. Prometheus is faked."""

import time

import pytest

from sherlog.live import metrics
from sherlog.live.watcher import Finding, Watcher


def ramp(start: float, per_minute: float, minutes: int = 10, step_s: int = 15) -> list[tuple[float, float]]:
    now = time.time()
    count = minutes * 60 // step_s
    return [(now - (count - i) * step_s, start + per_minute * i * step_s / 60) for i in range(count + 1)]


def test_series_summary_shows_shape_and_when_a_rise_started():
    flat_then_up = [(t, 50.0) for t, _ in ramp(0, 0, 6)]
    flat_then_up = [(t - 240, v) for t, v in flat_then_up] + ramp(50, 20, 4)
    summary = metrics.summarise(flat_then_up)
    assert summary["at_start"] == 50 and summary["latest"] > 100 and len(summary["history"]) <= 10
    assert 18 < summary["trend_per_minute"] < 22
    assert 1 < summary["rise_started_minutes_ago"] < 4
    steady = metrics.summarise(ramp(80, 0))
    assert steady["trend_per_minute"] == 0 and "rise_started_minutes_ago" not in steady
    assert metrics.summarise([])["samples"] == 0


@pytest.fixture
def prometheus(monkeypatch):
    monkeypatch.setenv("SHERLOG_PROMETHEUS_URL", "http://prom:9090")
    monkeypatch.setattr(metrics, "series", lambda query, minutes, step_s=None: ramp(70, 18, 4))
    monkeypatch.setattr(metrics, "instant", lambda query: {"": 168.0})


def test_memory_history_includes_the_limit_and_time_left(prometheus):
    result = metrics.get_metric_history("orders", "memory_mb", 10)
    assert result["limit_mb"] == 168 and result["pct_of_limit"] > 75
    assert 0 < result["minutes_until_limit_at_this_rate"] < 3
    with pytest.raises(metrics.MetricsError, match="Unknown metric"):
        metrics.get_metric_history("orders", "disk")
    with pytest.raises(metrics.MetricsError, match="not a valid service"):
        metrics.get_metric_history('orders"} or up{job="x', "memory_mb")  # nothing is spliced into the query


def test_no_prometheus_is_reported_not_raised_as_a_crash():
    with pytest.raises(metrics.MetricsError, match="not set"):
        metrics.get_metric_history("orders")


def test_only_a_steady_climb_towards_the_limit_is_a_warning():
    services = {
        "leaking": {"memory_mb": 120, "limit_mb": 168, "trend_mb_per_min": 18, "recent_samples": 12},
        "busy-but-flat": {"memory_mb": 150, "limit_mb": 168, "trend_mb_per_min": 0.2, "recent_samples": 12},
        "rising-but-far": {"memory_mb": 60, "limit_mb": 1000, "trend_mb_per_min": 5, "recent_samples": 12},
        "no-limit": {"memory_mb": 500, "trend_mb_per_min": 50, "recent_samples": 12},
        "just-started": {"memory_mb": 120, "limit_mb": 168, "trend_mb_per_min": 30, "recent_samples": 3},
    }
    [warning] = metrics.memory_warnings(services)
    assert warning["service"] == "leaking" and 2 < warning["minutes_left"] < 3
    assert "reaches its memory limit in about 3 minutes" in metrics.describe_warning(warning)


async def test_watch_mode_investigates_a_leak_before_the_container_dies(monkeypatch):
    investigated = []

    async def investigate(problem, findings):
        investigated.append((problem, [f.reason for f in findings]))
        return {"id": "inv-1"}

    warnings = [Finding("orders", "memory_trend", "container 'orders' memory is climbing"),
                Finding("gone", "memory_trend", "not in this project")]
    watcher = Watcher(investigate, settle=0, trends=lambda: warnings)
    monkeypatch.setattr(watcher, "_listing", lambda: {"orders": {"state": "running", "restart_count": 0}})
    await watcher.poll_once()  # records the starting state
    detection = await watcher.poll_once()
    assert investigated == [("Detected automatically by watch mode: container 'orders' memory is climbing.",
                             ["memory_trend"])]
    assert detection["investigation_id"] == "inv-1" and watcher.status()["early_warning"] is True
    assert await watcher.poll_once() is None  # same warning, inside the cooldown

    def broken():
        raise metrics.MetricsError("Prometheus is not reachable")

    watcher.trends = broken
    assert await watcher.poll_once() is None and "not reachable" in watcher.last_error  # crash detection goes on
