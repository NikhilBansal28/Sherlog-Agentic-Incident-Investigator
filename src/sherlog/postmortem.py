"""Render an investigation record as a Markdown postmortem. No model call: it only formats what was recorded."""

from __future__ import annotations

import json


def render(record: dict) -> str:
    report = record.get("report")
    problem = record.get("problem") or record.get("scenario_id")
    lines = [f"# Postmortem: {problem}", "",
             f"- **Investigation started:** {record.get('started_at', 'unknown')}",
             f"- **Detected by:** {'Sherlog watch mode' if record.get('trigger') == 'watch' else 'user report'}",
             f"- **Status:** {record['status']}", ""]
    if not report:
        return "\n".join([*lines, "The agent did not produce a grounded report for this investigation.", ""])

    if report["category"] == "not_reproduced":
        lines += ["## Finding", "", "**The reported problem was not found.** No container was identified as a cause.",
                  "", report["summary"], "", "## What was checked", ""]
    else:
        lines += ["## Root cause", "",
              (f"**{report['root_cause_service']}** ({report['category']}, "
              f"confidence {round(report['confidence'] * 100)}%)"), "", report["summary"], "",
              *(["The problem had already recovered when it was investigated.", ""]
                if report.get("still_happening") is False else []),
              "## Evidence", ""]
    lines += [f"- `{item['source_tool']}`: {item['finding']}" for item in report["evidence"]]
    if report.get("ruled_out"):
        lines += ["", "## Ruled out", "", *(f"- {item}" for item in report["ruled_out"])]

    if team := record.get("team"):
        lines += ["", "## Hypotheses tested", ""]
        lines += [f"- **{f['id']} ({f['verdict']}):** {f['statement']} {f['summary']}" for f in team["findings"]]
        if review := team.get("review"):
            lines += ["", f"Peer review: **{review['verdict']}**. {review['reasoning']}"]

    lines += ["", "## Resolution", "", f"Recommended action: `{report['recommended_action']}`", ""]
    lines += [f"{i}. {step}" for i, step in enumerate(report.get("fix_steps") or [], 1)]
    decision = record.get("decision")
    if decision == "approve":
        lines += ["", f"The action was approved and executed by Sherlog: `{record.get('remediation')}`"]
    elif decision == "reject":
        lines += ["", "The proposed action was rejected. Sherlog executed nothing."]
    if verification := record.get("verification"):
        outcome = {True: "Fix verified", False: "Fix did NOT resolve the problem"}.get(
            verification.get("resolved"), "Fix could not be verified")
        lines += ["", f"**{outcome}.** {verification.get('summary', '')}"]

    fix = record.get("fix") or {}
    if fix.get("status") in ("proposed", "delivered"):
        where = (f"Draft pull request: {fix['pr_url']}" if fix.get("pr_url")
                 else f"Committed to branch `{fix['branch']}` ({fix['commit']})" if fix.get("branch")
                 else "Proposed, not yet written to the repository")
        lines += ["", "## Code fix", "", f"**{fix['title']}.** {fix['explanation']}", "", f"{where}.", "",
                  *(f"```diff\n{f['diff']}```" for f in fix["files"])]

    lines += ["", "## Investigation timeline", ""]
    step = 0
    for event in record.get("events", []):
        if event["type"] == "tool_call":
            step += 1
            args = ", ".join(f"{k}={json.dumps(v)}" for k, v in event["args"].items() if v is not None)
            who = f" ({event['agent']})" if event.get("agent") else ""
            lines.append(f"{step}. `{event['name']}({args})`{who}")
        elif event["type"] == "report_rejected":
            lines.append("   - A draft report was rejected by the guardrails and revised.")
    tokens = record.get("input_tokens", 0) + record.get("output_tokens", 0)
    lines += ["", (f"_{step} tool calls, {tokens:,} tokens, {record.get('duration_s', 0)} s, "
                  f"{record.get('rejections', 0)} guardrail rejections._")]
    if followups := record.get("followups"):
        lines += ["", "## Follow-up questions", ""]
        for item in followups:
            lines += [f"**Q: {item['question']}**", "", item["answer"], ""]
    return "\n".join(lines) + "\n"
