"""Answer a follow-up question about a finished investigation, from its own transcript."""

from __future__ import annotations

import json

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

SYSTEM = """You are the engineer who just investigated an incident. Below is the full record of that
investigation: the problem, every tool call with its output, and your final report.
Answer the developer's follow-up question from this record. Be concrete and brief.
If the record does not contain the answer, say so and name the check that would settle it.
Never invent log lines, numbers or container names."""

MAX_OUTPUT = 1200  # characters of each tool output kept in the transcript


def transcript(record: dict) -> str:
    """The investigation as plain text: problem, tool calls with outputs, report, outcome."""
    lines = [f"PROBLEM: {record.get('problem') or record.get('scenario_id')}", "", "TOOL CALLS:"]
    for event in record.get("events", []):
        if event["type"] == "tool_call":
            lines.append(f"> {event['name']}({json.dumps(event['args'])})")
        elif event["type"] == "tool_result":
            lines.append(event["content"][:MAX_OUTPUT])
        elif event["type"] == "report_rejected":
            lines.append(f"(a draft report was rejected: {event['detail'][:300]})")
    if team := record.get("team"):
        lines += ["", "HYPOTHESES TESTED BY THE TEAM:"]
        lines += [f"{f['id']} [{f['verdict']}] {f['statement']} {f['summary']}" for f in team["findings"]]
        if team.get("review"):
            lines.append(f"REVIEWER: {team['review']['verdict']}. {team['review']['reasoning']}")
    lines += ["", "FINAL REPORT:", json.dumps(record.get("report"), indent=1)]
    if record.get("remediation"):
        lines.append(f"FIX EXECUTED: {record['remediation']}")
    if record.get("verification"):
        lines.append(f"FIX VERIFICATION: {json.dumps(record['verification'])}")
    return "\n".join(lines)


def _text(content) -> str:
    if isinstance(content, str):
        return content
    return "".join(block.get("text", "") if isinstance(block, dict) else str(block) for block in content)


async def answer(record: dict, question: str, model: BaseChatModel) -> str:
    earlier = [f"Q: {item['question']}\nA: {item['answer']}" for item in record.get("followups", [])]
    prompt = "\n\n".join([transcript(record), *(["EARLIER FOLLOW-UPS:", *earlier] if earlier else []),
                          f"QUESTION: {question}"])
    reply = await model.with_retry(stop_after_attempt=5, wait_exponential_jitter=True).ainvoke(
        [SystemMessage(SYSTEM), HumanMessage(prompt)])
    return _text(reply.content).strip()
