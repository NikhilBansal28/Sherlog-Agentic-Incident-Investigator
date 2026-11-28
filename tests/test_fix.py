"""The fix agent and the delivery of its fix. Uses a real temporary git repository."""

import json
import subprocess

import pytest
from conftest import ScriptedModel, call
from fastapi.testclient import TestClient

from sherlog import repo as git
from sherlog.agent.fixer import apply_edits, propose_fix
from sherlog.api import app, get_model
from sherlog.live import chaos
from sherlog.store import Store

BUGGY = "amount[\"currency_code\"]"
RECORD = {"problem": "checkout fails", "report": {
    "root_cause_service": "payments", "category": "application_error", "summary": "KeyError 'currency_code'.",
    "evidence": [{"source_tool": "get_logs", "finding": "KeyError: 'currency_code'"}], "fix_steps": ["fix the key"],
    "ruled_out": [], "recommended_action": "fix_application_code", "confidence": 0.9}}


def sh(repo, *args) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def shop(tmp_path):
    repo = chaos.demo_repo(tmp_path)
    (repo / ".env").write_text("DB_PASSWORD=hunter2\n")
    sh(repo, "add", "-f", ".env")
    sh(repo, "commit", "-m", "oops: commit a secret")
    return repo


FIXED = '            return amount["value"] * {"USD": 1.0}[amount["currency"]]'


def bug_line(repo) -> int:
    return next(i for i, line in enumerate((repo / "app/main.py").read_text().splitlines(), 1) if BUGGY in line)


def fix(line: int, new_text: str = FIXED, path: str = "app/main.py", end: int | None = None):
    return call("submit_fix", title="Fix KeyError in convert", explanation="The field is called currency.",
                edits=[{"path": path, "start_line": line, "end_line": end or line, "new_text": new_text}],
                test_plan="Call /charge.", introduced_by=None)


def test_repository_is_read_at_head_and_secrets_are_withheld(shop):
    assert "app/main.py" in git.files(shop) and ".env" not in git.files(shop)
    with pytest.raises(git.RepoError):
        git.read(shop, ".env")
    with pytest.raises(git.RepoError):
        git.read(shop, "../outside.txt")
    assert git.search(shop, "hunter2") == []
    assert [hit["path"] for hit in git.search(shop, "currency_code")] == ["app/main.py"]
    assert "payments 1.5.0" in git.log(shop, "app/main.py")[0]["subject"]
    with pytest.raises(git.RepoError):
        git.show(shop, "HEAD; rm -rf /")
    with pytest.raises(git.RepoError, match="not a git repository"):
        git.open_repo(shop.parent)


async def test_fix_agent_proposes_a_diff_and_writes_nothing(shop):
    events = []
    model = ScriptedModel(replies=[call("search_code", text="currency_code"), call("read_file", path="app/main.py"),
                                   fix(bug_line(shop))])
    result = await propose_fix(RECORD, shop, model, on_event=events.append)
    assert result["status"] == "proposed" and result["tool_calls"] == 2
    diff = result["files"][0]["diff"]
    assert '-            return amount["value"] * {"USD": 1.0}[amount["currency_code"]]' in diff
    assert '+            return amount["value"] * {"USD": 1.0}[amount["currency"]]' in diff
    assert sh(shop, "status", "--porcelain") == "" and sh(shop, "branch", "--list") == "* main"
    assert [e["type"] for e in events] == ["fix_started", "tool_call", "tool_result", "tool_call", "tool_result",
                                           "fix_proposed"]


async def test_fix_guardrails(shop):
    read, line = call("read_file", path="app/main.py"), bug_line(shop)
    good = fix(line)
    cases = {
        "not read": [good, read, good],  # must read a file before editing it
        "lines outside": [read, fix(9999), good],
        "changes nothing": [read, fix(line, (shop / "app/main.py").read_text().splitlines()[line - 1]), good],
        "not valid Python": [read, fix(line, "return amount[")],  # also catches lost indentation
        "have not read '.env'": [read, fix(1, "x", path=".env"), good],  # secrets can be neither read nor edited
    }
    for expected, replies in cases.items():
        events = []
        result = await propose_fix(RECORD, shop, ScriptedModel(replies=replies), on_event=events.append)
        rejected = [e["detail"] for e in events if e["type"] == "fix_rejected"]
        assert rejected and expected in rejected[0], expected
        assert result["status"] == ("failed" if expected == "not valid Python" else "proposed")


async def test_fix_agent_can_say_no_fix_is_possible(shop):
    model = ScriptedModel(replies=[call("cannot_fix", reason="The password comes from the environment.")])
    result = await propose_fix(RECORD, shop, model)
    assert result == {"status": "not_possible", "reason": "The password comes from the environment.",
                      "repo": str(git.open_repo(shop)), "tool_calls": 0, "tokens": 0}


def test_branch_is_committed_without_touching_the_working_tree(shop):
    (shop / "notes.txt").write_text("my uncommitted work")
    edits = [{"path": "app/main.py", "start_line": bug_line(shop), "end_line": bug_line(shop), "new_text": FIXED}]
    contents, problems = apply_edits(shop, edits)
    assert problems == []
    two = [*edits, {"path": "app/main.py", "start_line": 1, "end_line": 1, "new_text": '"""Shop."""\n# second line'}]
    assert apply_edits(shop, two)[0]["app/main.py"].splitlines()[bug_line(shop)] == FIXED  # shifted by one added line
    assert "overlap" in apply_edits(shop, [*edits, *edits])[1][0]
    done = git.commit_on_branch(shop, "sherlog/fix-abc123", "Fix KeyError", contents)
    assert sh(shop, "rev-parse", "--abbrev-ref", "HEAD") == "main"  # still on the user's branch
    assert (shop / "notes.txt").read_text() == "my uncommitted work" and BUGGY in (shop / "app/main.py").read_text()
    assert 'amount["currency"]' in sh(shop, "show", "sherlog/fix-abc123:app/main.py")
    assert sh(shop, "rev-parse", "--short", "sherlog/fix-abc123") == done["commit"]
    assert sh(shop, "worktree", "list").count("\n") == 0
    with pytest.raises(git.RepoError, match="already exists"):
        git.commit_on_branch(shop, "sherlog/fix-abc123", "again", contents)


@pytest.fixture
def diagnosed(tmp_path, monkeypatch):
    """A stored live diagnosis, and a client whose fix agent is scripted."""
    monkeypatch.setenv("SHERLOG_DATA_DIR", str(tmp_path / "data"))
    store = Store(tmp_path / "data")
    store.save(RECORD | {"id": "abc123def", "scenario_id": "live", "mode": "live", "status": "completed", "events": []})
    line = bug_line(chaos.demo_repo(tmp_path / "data"))
    app.dependency_overrides[get_model] = lambda: ScriptedModel(
        replies=[call("read_file", path="app/main.py"), fix(line)])
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_api_proposes_then_delivers_a_local_branch(diagnosed, tmp_path):
    options = diagnosed.get("/fix/options", params={"project": "sherlog-demo"}).json()
    assert options["valid"] and options["github"]["available"] is False  # the demo repository has no remote
    repo = options["repo"]
    assert diagnosed.get("/fix/options", params={"repo": str(tmp_path / "nope")}).json()["valid"] is False

    body = diagnosed.get("/investigations/abc123def/fix/stream", params={"repo": repo}).text
    events = [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]
    assert events[-1]["type"] == "result" and events[-1]["fix"]["status"] == "proposed"
    assert sh(repo, "branch", "--list") == "* main"  # proposing wrote nothing

    refused = diagnosed.post("/investigations/abc123def/fix/deliver", json={"delivery": "pull_request"})
    assert refused.status_code == 409 and "no GitHub remote" in refused.json()["detail"]
    assert sh(repo, "branch", "--list") == "* main"

    done = diagnosed.post("/investigations/abc123def/fix/deliver", json={"delivery": "branch"}).json()["fix"]
    assert done["status"] == "delivered" and done["branch"] == "sherlog/fix-abc123"
    message = sh(repo, "log", "-1", "--format=%B", "sherlog/fix-abc123")
    assert message.startswith("Fix KeyError in convert") and "INC-ABC123" in message and "Review before merging" in message
    assert diagnosed.post("/investigations/abc123def/fix/deliver", json={"delivery": "branch"}).status_code == 409


def test_api_opens_a_draft_pull_request_only_when_asked(diagnosed, monkeypatch):
    repo = diagnosed.get("/fix/options", params={"project": "sherlog-demo"}).json()["repo"]
    sh(repo, "remote", "add", "origin", "https://github.com/example/shop.git")
    commands = []
    real_run = git._run

    def fake_run(args, cwd, timeout=60):
        if args[0] == "gh" or args[:2] == ["git", "push"]:
            commands.append(args)
            return "https://github.com/example/shop/pull/7\n"
        return real_run(args, cwd, timeout)

    monkeypatch.setattr(git, "_run", fake_run)
    assert diagnosed.get("/fix/options", params={"repo": repo}).json()["github"] == {
        "available": True, "repo": "example/shop", "detail": "Opens a draft pull request on example/shop."}
    diagnosed.get("/investigations/abc123def/fix/stream", params={"repo": repo})
    assert not any(c[:2] == ["git", "push"] or c[:2] == ["gh", "pr"] for c in commands)  # nothing leaves before approval

    done = diagnosed.post("/investigations/abc123def/fix/deliver", json={"delivery": "pull_request"}).json()["fix"]
    assert done["pr_url"] == "https://github.com/example/shop/pull/7" and done["delivery"] == "pull_request"
    pr = next(c for c in commands if c[:3] == ["gh", "pr", "create"])
    assert "--draft" in pr and pr[pr.index("--head") + 1] == "sherlog/fix-abc123"
