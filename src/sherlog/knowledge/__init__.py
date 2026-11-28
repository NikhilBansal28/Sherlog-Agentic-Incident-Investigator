"""Runbook retrieval: BM25 search over internal runbooks, using SQLite FTS5.

Keyword search is enough here: runbooks are short and incident queries reuse
their vocabulary ("OOM", "certificate", "pool"). Swapping in embeddings would
only change `search`.
"""

from __future__ import annotations

import re
import sqlite3
from functools import cache
from pathlib import Path

RUNBOOK_DIR = Path(__file__).parent / "runbooks"


@cache
def _index() -> sqlite3.Connection:
    con = sqlite3.connect(":memory:", check_same_thread=False)
    con.execute("CREATE VIRTUAL TABLE runbooks USING fts5(title, body, tokenize='porter')")
    for path in sorted(RUNBOOK_DIR.glob("*.md")):
        title, _, body = path.read_text().partition("\n")
        con.execute("INSERT INTO runbooks VALUES (?, ?)", (title.lstrip("# ").strip(), body.strip()))
    return con


def search(query: str, limit: int = 2) -> dict:
    """Return the runbooks that best match `query`, best first."""
    terms = re.findall(r"[A-Za-z0-9]{2,}", query)
    if not terms:
        return {"runbooks": []}
    match = " OR ".join(f'"{t}"' for t in terms[:30])
    rows = _index().execute(
        "SELECT title, body FROM runbooks WHERE runbooks MATCH ? ORDER BY bm25(runbooks, 3.0, 1.0) LIMIT ?",
        (match, max(1, min(int(limit), 3)))).fetchall()
    return {"runbooks": [{"title": title, "guidance": body} for title, body in rows]}
