"""Score an investigator against every scenario's known root cause."""

from __future__ import annotations

import json
import tempfile
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from langchain_core.language_models import BaseChatModel

from ..agent.runner import investigate
from ..simulator import SCENARIOS, Scenario, generate
from .baseline import investigate_baseline


@dataclass
class Row:
    scenario: str
    difficulty: str
    seed: int
    expected_service: str
    expected_category: str
    got_service: str | None
    got_category: str | None
    service_correct: bool
    category_correct: bool
    tool_calls: int = 0
    rejections: int = 0
    tokens: int = 0
    duration_s: float = 0.0
    error: str | None = None


def _row(scenario: Scenario, seed: int, report, **stats) -> Row:
    service = report.root_cause_service if report else None
    category = report.category if report else None
    return Row(scenario.id, scenario.difficulty, seed, scenario.truth_service, scenario.truth_category,
               service, category, service == scenario.truth_service,
               service == scenario.truth_service and category == scenario.truth_category, **stats)


async def run_evals(investigator: str, model: BaseChatModel | None = None, *, seeds: int = 1,
                    max_tool_calls: int = 12, callbacks: list | None = None, use_runbooks: bool = True,
                    scenarios: tuple[Scenario, ...] = SCENARIOS, on_row=None, team: bool = False) -> list[Row]:
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for scenario in scenarios:
            for seed in range(seeds):
                db = generate(scenario, Path(tmp) / f"{scenario.id}-{seed}.db", seed)
                if investigator == "baseline":
                    row = _row(scenario, seed, investigate_baseline(db))
                else:
                    try:
                        result = await investigate(db, model, max_tool_calls=max_tool_calls, callbacks=callbacks,
                                                   use_runbooks=use_runbooks, team=team)
                        row = _row(scenario, seed, result.report, tool_calls=len(result.tool_calls),
                                   rejections=result.rejections,
                                   tokens=result.input_tokens + result.output_tokens,
                                   duration_s=result.duration_s)
                    except Exception as exc:  # one failed run must not lose the rest
                        row = _row(scenario, seed, None, error=f"{type(exc).__name__}: {exc}"[:300])
                rows.append(row)
                if on_row:
                    on_row(row)
    return rows


def summarise(rows: list[Row]) -> dict:
    n = len(rows)
    return {
        "runs": n,
        "service_accuracy": round(sum(r.service_correct for r in rows) / n, 3),
        "full_accuracy": round(sum(r.category_correct for r in rows) / n, 3),
        "avg_tool_calls": round(sum(r.tool_calls for r in rows) / n, 1),
        "avg_tokens": round(sum(r.tokens for r in rows) / n),
        "avg_duration_s": round(sum(r.duration_s for r in rows) / n, 1),
        "guardrail_rejections": sum(r.rejections for r in rows),
        "errors": sum(r.error is not None for r in rows),
    }


def save(rows: list[Row], label: str, out_dir: Path = Path("evals/results")) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{label.replace('/', '_').replace(':', '_')}.json"
    path.write_text(json.dumps({
        "label": label, "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "summary": summarise(rows), "rows": [asdict(r) for r in rows]}, indent=2))
    return path
