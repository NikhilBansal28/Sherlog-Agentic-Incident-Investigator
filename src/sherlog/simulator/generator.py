"""Turn a scenario into a SQLite file of logs, metrics and change events."""

from __future__ import annotations

import random
import sqlite3
from pathlib import Path

from .scenarios import Scenario
from .topology import SERVICES, metrics_for

WINDOW_MIN = 240  # how much history exists before the alert

SCHEMA = """
CREATE TABLE alert (service TEXT, text TEXT, scenario_id TEXT);
CREATE TABLE metrics (minutes_ago INTEGER, service TEXT, metric TEXT, value REAL);
CREATE TABLE logs (minutes_ago INTEGER, service TEXT, level TEXT, message TEXT);
CREATE TABLE changes (minutes_ago INTEGER, service TEXT, kind TEXT, description TEXT);
CREATE INDEX idx_metrics ON metrics (service, metric, minutes_ago);
CREATE INDEX idx_logs ON logs (service, minutes_ago);
"""

BACKGROUND_INFO = "request completed"
BACKGROUND_WARN = "retrying idempotent request after transient network error"


def _metric_value(base: float, noise: float, effect, minute: int, rng: random.Random) -> float:
    target = base
    if effect is not None and minute <= effect.start:
        if effect.shape == "step":
            target = effect.value
        else:  # ramp: linear from baseline at `start` to `value` at the alert
            progress = (effect.start - minute) / max(effect.start, 1)
            target = base + (effect.value - base) * progress
    value = rng.gauss(target, abs(target) * noise)
    return max(value, 0.0)


def generate(scenario: Scenario, db_path: Path, seed: int = 0) -> Path:
    """Write the telemetry for `scenario` to `db_path`. Same seed, same data."""
    rng = random.Random(f"{scenario.id}:{seed}")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db_path.unlink(missing_ok=True)
    con = sqlite3.connect(db_path)
    con.executescript(SCHEMA)
    con.execute("INSERT INTO alert VALUES (?, ?, ?)",
                (scenario.alert_service, scenario.alert_text, scenario.id))

    effects = {(e.service, e.metric): e for e in scenario.effects}
    metric_rows, log_rows = [], []
    for minute in range(WINDOW_MIN, -1, -1):
        for service in SERVICES:
            for metric, (base, noise, _unit) in metrics_for(service).items():
                value = _metric_value(base, noise, effects.get((service, metric)), minute, rng)
                if metric.endswith("_pct"):
                    value = min(value, 100.0)
                metric_rows.append((minute, service, metric, round(value, 2)))
            if SERVICES[service]["kind"] == "service":
                log_rows.append((minute, service, "INFO", BACKGROUND_INFO))
                if rng.random() < 0.03:
                    log_rows.append((minute, service, "WARN", BACKGROUND_WARN))
        for pattern in scenario.logs:
            if pattern.end <= minute <= pattern.start:
                count = int(pattern.per_min) + (rng.random() < pattern.per_min % 1)
                log_rows.extend((minute, pattern.service, pattern.level, pattern.message)
                                for _ in range(count))

    con.executemany("INSERT INTO metrics VALUES (?, ?, ?, ?)", metric_rows)
    con.executemany("INSERT INTO logs VALUES (?, ?, ?, ?)", log_rows)
    con.executemany("INSERT INTO changes VALUES (?, ?, ?, ?)",
                    [(c.minutes_ago, c.service, c.kind, c.description) for c in scenario.changes])
    con.commit()
    con.close()
    return db_path
