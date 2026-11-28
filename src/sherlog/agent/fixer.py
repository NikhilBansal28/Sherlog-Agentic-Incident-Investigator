"""The fix agent: turns a diagnosis into a proposed code change.

It reads the application's repository (at HEAD, read-only), finds the code behind the
root cause and proposes the smallest change that fixes it. It writes nothing: the
proposal is a diff for a human, who then chooses a local branch or a draft pull request.
When the fix is not a change in this repository, it says so instead of inventing one.
"""

from __future__ import annotations

import ast
import itertools
import json
from pathlib import Path

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field, ValidationError

from .. import repo as git
from .team import usage_of

FIX_TOOL, NO_FIX_TOOL = "submit_fix", "cannot_fix"
MAX_REJECTIONS = 2

SYSTEM = """You are a software engineer. An incident was diagnosed, and you have read-only access to the
application's git repository. Propose the smallest code or configuration change that fixes the ROOT CAUSE.

How to work:
1. Find the code: search for the error text or names from the evidence, then read the file.
2. Use git_log and git_show on that file to see which commit introduced the problem.
3. Call submit_fix with line edits: the first and last line number to replace, as shown by read_file,
   and the complete new text for those lines with its indentation. Edit only files you have read.
4. Keep the change minimal. Do not refactor, rename or reformat anything else.

Call cannot_fix instead when the root cause is not fixable by changing a file in this repository:
for example a stopped container, a secret or setting supplied from outside the repository, or
when you cannot find the responsible code. Never invent a change just to submit something.
You have {budget} tool calls. Ask for several in one turn when they are independent."""

FORCE = "Your tool calls are used up. Call submit_fix or cannot_fix now."


class Edit(BaseModel):
    path: str = Field(description="A file you have read, relative to the repository root")
    start_line: int = Field(ge=1, description="First line to replace, as numbered by read_file")
    end_line: int = Field(ge=1, description="Last line to replace (the same as start_line for one line)")
    new_text: str = Field(description="Complete replacement for those lines, with indentation and without line "
                                      "numbers. Empty to delete the lines")


class FixProposal(BaseModel):
    """Propose the fix. Nothing is written: a human reviews the diff first."""

    title: str = Field(max_length=72, description="Commit title, imperative mood, e.g. 'Fix KeyError in convert'")
    explanation: str = Field(description="Two or three sentences: what was wrong in the code and why this fixes it")
    edits: list[Edit] = Field(min_length=1)
    test_plan: str = Field(description="How a reviewer can check that the fix works")
    introduced_by: str | None = Field(default=None, description="Hash of the commit that introduced the problem, "
                                                                "if git history shows it")


class CannotFix(BaseModel):
    """Say that this root cause cannot be fixed by a change in this repository."""

    reason: str = Field(description="Why not, and what the developer should do instead")


def apply_edits(repo: Path, edits: list[dict], read_files: set[str] | None = None) -> tuple[dict[str, str], list[str]]:
    """Apply line edits to the files at HEAD. Returns (path -> new text, problems)."""
    by_path: dict[str, list[dict]] = {}
    for edit in edits:
        by_path.setdefault(edit["path"], []).append(edit)
    contents: dict[str, str] = {}
    problems = []
    for path, group in by_path.items():
        if read_files is not None and path not in read_files:
            problems.append(f"You have not read '{path}'. Read a file before editing it.")
            continue
        try:
            text = git.read(repo, path)
        except git.RepoError as exc:
            problems.append(str(exc))
            continue
        lines = text.splitlines()
        group.sort(key=lambda e: e["start_line"], reverse=True)  # bottom up, so earlier line numbers stay valid
        bounds = [(e["start_line"], e["end_line"]) for e in group]
        if any(first > last or last > len(lines) for first, last in bounds):
            problems.append(f"'{path}' has {len(lines)} lines; an edit names lines outside it or ends before it starts.")
            continue
        if any(lower[1] >= upper[0] for upper, lower in itertools.pairwise(bounds)):
            problems.append(f"Two edits to '{path}' overlap. Merge them into one.")
            continue
        for edit in group:
            new = edit["new_text"].splitlines()
            lines[edit["start_line"] - 1:edit["end_line"]] = new
        new_text = "\n".join(lines) + ("\n" if text.endswith("\n") else "")
        if new_text == text:
            problems.append(f"The edit to '{path}' changes nothing.")
        else:
            contents[path] = new_text
    for path, text in contents.items():
        if path.endswith(".py"):
            try:
                ast.parse(text)
            except SyntaxError as exc:
                problems.append(f"After your edit, '{path}' is not valid Python: {exc.msg} (line {exc.lineno}). "
                                "new_text must be the complete lines with their indentation.")
    return contents, problems


def _numbered(text: str, start_line: int, limit: int = 300) -> str:
    lines = text.splitlines()
    first = max(1, start_line)
    chunk = lines[first - 1:first - 1 + limit]
    body = "\n".join(f"{first + i:>4}  {line}" for i, line in enumerate(chunk))
    more = len(lines) - (first - 1 + len(chunk))
    return body + (f"\n... {more} more lines; call read_file with start_line={first + limit}" if more > 0 else "")


def _brief(record: dict) -> str:
    report = record["report"]
    lines = [f"PROBLEM REPORTED: {record.get('problem')}",
             f"ROOT CAUSE: {report['root_cause_service']} ({report['category']}). {report['summary']}",
             "EVIDENCE:", *(f"- {e['source_tool']}: {e['finding']}" for e in report["evidence"])]
    if report.get("fix_steps"):
        lines += ["SUGGESTED BY THE DIAGNOSIS:", *(f"- {step}" for step in report["fix_steps"])]
    lines.append("The root cause is named by its container or service; find the source code that runs in it.")
    return "\n".join(lines)


async def propose_fix(record: dict, repo_path: str | Path, model: BaseChatModel, *, max_tool_calls: int = 10,
                      on_event=None) -> dict:
    """Run the fix agent. Returns {"status": "proposed" | "not_possible" | "failed", ...}."""
    emit = on_event or (lambda _event: None)
    repo = git.open_repo(repo_path)
    read_files: set[str] = set()

    def list_files() -> str:
        """List the files in the repository."""
        return "\n".join(git.files(repo)[:400])

    def read_file(path: str, start_line: int = 1) -> str:
        """Read a file with line numbers, 300 lines at a time."""
        text = git.read(repo, path)
        read_files.add(path)
        return _numbered(text, start_line)

    def search_code(text: str) -> str:
        """Find an exact piece of text (an error message, a function or variable name) in all files."""
        return json.dumps(git.search(repo, text)) if text.strip() else "Give some text to search for."

    def git_log(path: str | None = None, limit: int = 6) -> str:
        """Recent commits, newest first, for the repository or for one file."""
        return json.dumps(git.log(repo, path, limit))

    def git_show(commit: str, path: str | None = None) -> str:
        """Show what one commit changed (optionally in one file)."""
        return git.show(repo, commit, path)

    readers = {f.__name__: f for f in (list_files, read_file, search_code, git_log, git_show)}
    finals = [StructuredTool.from_function(func=lambda **_: "received", name=name, description=schema.__doc__,
                                           args_schema=schema)
              for name, schema in ((FIX_TOOL, FixProposal), (NO_FIX_TOOL, CannotFix))]
    retry = {"stop_after_attempt": 5, "wait_exponential_jitter": True}
    worker = model.bind_tools([*(StructuredTool.from_function(f) for f in readers.values()), *finals]).with_retry(**retry)
    finisher = model.bind_tools(finals).with_retry(**retry)

    messages: list[AnyMessage] = [SystemMessage(SYSTEM.format(budget=max_tool_calls)), HumanMessage(_brief(record))]
    usage: list[dict] = []
    used = rejections = 0
    outcome: dict | None = None
    emit({"type": "fix_started", "repo": str(repo)})
    while outcome is None:
        forced = used >= max_tool_calls
        if forced:
            messages.append(HumanMessage(FORCE))
        reply = await (finisher if forced else worker).ainvoke(messages)
        messages.append(reply)
        usage += usage_of(reply)
        for call in reply.tool_calls:
            name, args = call["name"], call["args"]
            if name == NO_FIX_TOOL:
                outcome = {"status": "not_possible", "reason": str(args.get("reason", "No reason given."))}
                text = "recorded"
            elif name == FIX_TOOL:
                try:
                    proposal = FixProposal.model_validate(args)
                    contents, problems = apply_edits(repo, [e.model_dump() for e in proposal.edits], read_files)
                except ValidationError as exc:
                    problems = [f"The fix is malformed: {exc}"]
                if problems:
                    rejections += 1
                    text = "REJECTED. Fix these and submit again:\n- " + "\n- ".join(problems)
                    emit({"type": "fix_rejected", "detail": text})
                else:
                    outcome = {"status": "proposed", **proposal.model_dump(), "base": git.head(repo),
                               "files": [{"path": p, "diff": git.diff(p, git.read(repo, p), new)}
                                         for p, new in contents.items()]}
                    text = "accepted"
            elif name in readers:
                used += 1
                emit({"type": "tool_call", "agent": "fix", "id": call["id"], "name": name, "args": args})
                try:
                    text = readers[name](**args)
                except (git.RepoError, TypeError) as exc:
                    text = f"Tool error: {exc}"
                emit({"type": "tool_result", "agent": "fix", "id": call["id"], "name": name, "content": text[:1500]})
            else:
                text = f"Tool error: '{name}' is not available."
            messages.append(ToolMessage(content=text, tool_call_id=call["id"], name=name))
        if outcome is None and (rejections > MAX_REJECTIONS or forced or not reply.tool_calls):
            outcome = {"status": "failed", "reason": "The fix agent could not produce a valid change."
                       if rejections else "The fix agent did not propose a change."}
    outcome |= {"repo": str(repo), "tool_calls": used,
                "tokens": sum(u["input_tokens"] + u["output_tokens"] for u in usage)}
    emit({"type": "fix_" + outcome["status"], **{k: outcome[k] for k in ("title", "reason") if k in outcome}})
    return outcome
