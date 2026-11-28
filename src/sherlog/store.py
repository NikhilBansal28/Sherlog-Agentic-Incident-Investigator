"""Durable storage for the API: investigation history and paused runs."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

STOPWORDS = frozenset({
    "the", "and", "for", "with", "from", "that", "this", "was", "were", "has", "have", "are", "not", "but", "its",
    "all", "any", "when", "since", "container", "containers", "detected", "automatically", "watch", "mode",
    "state", "code"})


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9_-]{3,}", text.lower()) if w not in STOPWORDS}


class Store:
    def __init__(self, data_dir: Path) -> None:
        self.incidents = data_dir / "incidents"  # telemetry of each investigated incident
        self.incidents.mkdir(parents=True, exist_ok=True)
        self.checkpoints = data_dir / "checkpoints.db"  # LangGraph state of paused investigations
        self._db = data_dir / "history.db"
        with self._connect() as con:
            con.execute("CREATE TABLE IF NOT EXISTS investigations ("
                        "id TEXT PRIMARY KEY, scenario_id TEXT, started_at TEXT, status TEXT, record TEXT)")

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        # sqlite3's own context manager commits but never closes, and Windows cannot delete an open file
        con = sqlite3.connect(self._db)
        try:
            with con:
                yield con
        finally:
            con.close()

    def incident_db(self, investigation_id: str) -> Path:
        return self.incidents / f"{investigation_id}.db"

    def save(self, record: dict) -> None:
        record.setdefault("started_at", datetime.now(UTC).isoformat(timespec="seconds"))
        with self._connect() as con:
            con.execute("INSERT OR REPLACE INTO investigations VALUES (?, ?, ?, ?, ?)",
                        (record["id"], record["scenario_id"], record["started_at"], record["status"],
                         json.dumps(record)))

    def get(self, investigation_id: str) -> dict | None:
        with self._connect() as con:
            row = con.execute("SELECT record FROM investigations WHERE id=?", (investigation_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def recent(self, limit: int = 30) -> list[dict]:
        with self._connect() as con:
            rows = con.execute("SELECT record FROM investigations ORDER BY started_at DESC, rowid DESC LIMIT ?",
                               (limit,)).fetchall()
        return [json.loads(r[0]) for r in rows]

    def similar(self, problem: str, project: str | None, limit: int = 2, threshold: float = 0.2) -> list[dict]:
        """Past live diagnoses of the same project whose problem statement resembles this one."""
        words = _words(problem)
        scored = []
        for record in self.recent(200):
            if (record.get("mode") != "live" or not record.get("report") or record.get("project") != project
                    or record["report"]["category"] == "not_reproduced"):
                continue
            other = _words(record.get("problem", ""))
            score = len(words & other) / len(words | other) if words | other else 0
            if score >= threshold:
                scored.append((score, record))
        return [record for _, record in sorted(scored, key=lambda pair: -pair[0])[:limit]]


def memory_text(records: list[dict]) -> str:
    """Past incidents as a few lines the agent can read."""
    lines = []
    for record in records:
        report, verification = record["report"], record.get("verification") or {}
        outcome = ("the fix was executed and verified" if verification.get("resolved")
                   else "the fix was executed but did not resolve it" if verification.get("resolved") is False
                   else "the fix was executed" if record.get("remediation") else "no fix was executed by Sherlog")
        lines.append(f"- {record['started_at']}: \"{record['problem'][:160]}\" -> root cause {report['root_cause_service']} "
                     f"({report['category']}): {report['summary'][:240]} Recommended {report['recommended_action']}; "
                     f"{outcome}.")
    return "\n".join(lines)
