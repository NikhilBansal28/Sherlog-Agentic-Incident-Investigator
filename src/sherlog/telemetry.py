"""Read-side queries over a scenario database.

These are what the MCP server exposes. Outputs are kept small on purpose:
metrics are bucketed and logs are grouped by message, so one investigation
fits inside free-tier token limits.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .simulator.generator import WINDOW_MIN
from .simulator.topology import SERVICES, metrics_for

LEVEL_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}


class TelemetryError(ValueError):
    """Bad arguments from the caller. The message is safe to show the model."""


@contextmanager
def _connect(db: Path) -> Iterator[sqlite3.Connection]:
    # sqlite3's own context manager commits but never closes, and Windows cannot delete an open file
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    try:
        with con:
            yield con
    finally:
        con.close()


def _check_service(service: str) -> None:
    if service not in SERVICES:
        raise TelemetryError(f"Unknown service '{service}'. Valid services: {', '.join(SERVICES)}")


def _clamp_window(minutes_back: int) -> int:
    return max(1, min(int(minutes_back), WINDOW_MIN))


def get_alert(db: Path) -> dict:
    with _connect(db) as con:
        row = con.execute("SELECT service, text FROM alert").fetchone()
    return {"service": row["service"], "alert": row["text"], "fired": "0 minutes ago"}


def get_service_map() -> dict:
    return {
        name: {"kind": info["kind"], "depends_on": info["depends_on"],
               "metrics": list(metrics_for(name))}
        for name, info in SERVICES.items()
    }


def query_metric(db: Path, service: str, metric: str, minutes_back: int = 60) -> dict:
    _check_service(service)
    available = metrics_for(service)
    if metric not in available:
        raise TelemetryError(f"'{service}' has no metric '{metric}'. Available: {', '.join(available)}")
    window = _clamp_window(minutes_back)
    with _connect(db) as con:
        rows = con.execute(
            "SELECT minutes_ago, value FROM metrics WHERE service=? AND metric=? AND minutes_ago<=? "
            "ORDER BY minutes_ago DESC", (service, metric, window)).fetchall()
    bucket = max(1, window // 8)
    points = []
    for start in range(window, 0, -bucket):
        end = max(start - bucket, 0)
        values = [r["value"] for r in rows
                  if end < r["minutes_ago"] <= start or (end == 0 and r["minutes_ago"] == 0)]
        if values:
            points.append({"from_minutes_ago": start, "to_minutes_ago": end,
                           "avg": round(sum(values) / len(values), 1),
                           "max": round(max(values), 1)})
    return {"service": service, "metric": metric, "unit": available[metric][2],
            "healthy_baseline": available[metric][0], "points": points}


def search_logs(db: Path, service: str, level: str | None = None, contains: str | None = None,
                minutes_back: int = 30, limit: int = 10) -> dict:
    _check_service(service)
    window = _clamp_window(minutes_back)
    sql = ("SELECT level, message, COUNT(*) AS count, MAX(minutes_ago) AS first_seen, "
           "MIN(minutes_ago) AS last_seen FROM logs WHERE service=? AND minutes_ago<=?")
    params: list = [service, window]
    if level:
        level = level.upper()
        if level not in LEVEL_ORDER:
            raise TelemetryError("level must be one of ERROR, WARN, INFO")
        sql += " AND level=?"
        params.append(level)
    if contains:
        sql += " AND message LIKE ?"
        params.append(f"%{contains}%")
    sql += " GROUP BY level, message"
    with _connect(db) as con:
        rows = [dict(r) for r in con.execute(sql, params)]
    rows.sort(key=lambda r: (LEVEL_ORDER[r["level"]], -r["count"]))
    groups = [{"level": r["level"], "message": r["message"], "count": r["count"],
               "first_seen_minutes_ago": r["first_seen"], "last_seen_minutes_ago": r["last_seen"]}
              for r in rows[: max(1, min(int(limit), 25))]]
    return {"service": service, "window_minutes": window, "log_groups": groups}


def list_changes(db: Path, minutes_back: int = WINDOW_MIN, service: str | None = None) -> dict:
    if service:
        _check_service(service)
    window = _clamp_window(minutes_back)
    sql = "SELECT minutes_ago, service, kind, description FROM changes WHERE minutes_ago<=?"
    params: list = [window]
    if service:
        sql += " AND service=?"
        params.append(service)
    with _connect(db) as con:
        rows = [dict(r) for r in con.execute(sql + " ORDER BY minutes_ago", params)]
    return {"window_minutes": window, "changes": rows}


def execute_remediation(db: Path, service: str, action: str) -> dict:
    """Record a remediation. In this simulator it only writes an audit row."""
    _check_service(service)
    with _connect(db) as con:
        con.execute("INSERT INTO changes VALUES (0, ?, 'remediation', ?)", (service, action))
    return {"status": "executed", "service": service, "action": action}
