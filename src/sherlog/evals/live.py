"""Score the agent on real faults injected into the demo shop.

Unlike the simulated benchmark, nothing here is scripted: the containers really
stop, crash or slow down, and the agent reads whatever Docker reports.
"""

from __future__ import annotations

import asyncio

from langchain_core.language_models import BaseChatModel

from ..agent.runner import diagnose
from ..live import chaos
from .runner import Row

PROBLEM = "Customers report that checkout on the shop is failing or very slow."


async def run_live_evals(model: BaseChatModel, *, settle_seconds: int = 45, max_tool_calls: int = 12,
                         callbacks: list | None = None, faults: list[str] | None = None, on_row=None,
                         team: bool = False) -> list[Row]:
    rows = []
    try:
        for fault in faults or list(chaos.FAULTS):
            _action, service, category = chaos.FAULTS[fault]
            await asyncio.to_thread(chaos.reset, True)
            await asyncio.sleep(10)  # let healthy traffic flow first
            await asyncio.to_thread(chaos.inject, fault)
            await asyncio.sleep(settle_seconds)  # let the fault show up in logs and container state
            stats: dict = {}
            report = None
            try:
                result = await diagnose(PROBLEM, model, project=chaos.PROJECT, max_tool_calls=max_tool_calls,
                                        callbacks=callbacks, team=team)
                report = result.report
                stats = {"tool_calls": len(result.tool_calls), "rejections": result.rejections,
                         "tokens": result.input_tokens + result.output_tokens, "duration_s": result.duration_s}
            except Exception as exc:
                stats = {"error": f"{type(exc).__name__}: {exc}"[:300]}
            got_service = report.root_cause_service if report else None
            got_category = report.category if report else None
            row = Row(fault, "live", 0, service, category, got_service, got_category, got_service == service,
                      got_service == service and got_category == category, **stats)
            rows.append(row)
            if on_row:
                on_row(row)
    finally:
        await asyncio.to_thread(chaos.reset)
    return rows
