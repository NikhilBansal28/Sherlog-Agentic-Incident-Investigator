"""Read a git repository at HEAD, and deliver a proposed fix as a branch or a draft pull request.

Everything is read from the HEAD commit, never from the working tree, and a fix is
committed in a temporary worktree. The user's checked-out files and current branch
are never touched.
"""

from __future__ import annotations

import difflib
import re
import subprocess
import tempfile
from pathlib import Path

SECRET_FILE = re.compile(r"(^|/)(\.env[^/]*|[^/]*\.(pem|key|p12|pfx)|id_[rd]sa[^/]*|[^/]*(secret|credential)[^/]*)$",
                         re.IGNORECASE)
MAX_FILE_BYTES = 80_000
COMMIT = re.compile(r"^[0-9a-f]{6,40}$")
GITHUB_REMOTE = re.compile(r"github\.com[:/]([^/\s]+)/([^/\s]+?)(?:\.git)?/?$")


class RepoError(ValueError):
    """A problem that is safe to show the model or the user."""


def _run(args: list[str], cwd: Path, timeout: int = 60) -> str:
    try:
        done = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False)
    except FileNotFoundError as exc:
        raise RepoError(f"{args[0]} is not installed.") from exc
    except subprocess.TimeoutExpired as exc:
        raise RepoError(f"{' '.join(args[:2])} timed out.") from exc
    if done.returncode != 0:
        raise RepoError(f"{' '.join(args[:2])} failed: {(done.stderr or done.stdout).strip()[:300]}")
    return done.stdout


def _git(repo: Path, *args: str) -> str:
    return _run(["git", *args], repo)


def open_repo(path: str | Path) -> Path:
    """The repository root for `path`. It must be a git repository with at least one commit."""
    folder = Path(path).expanduser()
    if not folder.is_dir():
        raise RepoError(f"'{path}' is not a folder.")
    try:
        root = Path(_git(folder, "rev-parse", "--show-toplevel").strip())
        _git(root, "rev-parse", "--verify", "HEAD")
    except RepoError as exc:
        raise RepoError(f"'{path}' is not a git repository with at least one commit.") from exc
    return root


def head(repo: Path) -> str:
    return _git(repo, "rev-parse", "HEAD").strip()


def files(repo: Path) -> list[str]:
    """Tracked files at HEAD, without files that usually hold secrets."""
    return [f for f in _git(repo, "ls-tree", "-r", "--name-only", "HEAD").splitlines() if not SECRET_FILE.search(f)]


def read(repo: Path, path: str) -> str:
    if path not in files(repo):
        raise RepoError(f"'{path}' is not a readable tracked file. Call list_files to see the files.")
    text = _git(repo, "show", f"HEAD:{path}")
    if len(text.encode()) > MAX_FILE_BYTES or "\x00" in text:
        raise RepoError(f"'{path}' is too large or not a text file.")
    return text


def search(repo: Path, text: str, limit: int = 40) -> list[dict]:
    try:
        out = _git(repo, "grep", "-n", "-I", "-F", "-e", text, "HEAD", "--")
    except RepoError:
        return []  # git grep exits 1 when nothing matches
    hits = []
    for line in out.splitlines():
        _head, path, number, content = line.split(":", 3)
        if not SECRET_FILE.search(path):
            hits.append({"path": path, "line": int(number), "text": content.strip()[:200]})
    return hits[:limit]


def log(repo: Path, path: str | None = None, limit: int = 6) -> list[dict]:
    args = ["log", f"-{max(1, min(limit, 20))}", "--date=short", "--format=%h%x09%ad%x09%an%x09%s"]
    if path:
        args += ["--", path]
    return [dict(zip(("commit", "date", "author", "subject"), line.split("\t", 3), strict=False))
            for line in _git(repo, *args).splitlines()]


def show(repo: Path, commit: str, path: str | None = None) -> str:
    if not COMMIT.match(commit):
        raise RepoError("commit must be a hash from git_log.")
    if path and SECRET_FILE.search(path):
        raise RepoError(f"'{path}' is not readable.")
    args = ["show", "--stat", "--patch", "--format=%h %ad %an%n%s%n%b", "--date=short", commit]
    return _git(repo, *args, *(["--", path] if path else []))[:6000]


def diff(path: str, old: str, new: str) -> str:
    return "".join(difflib.unified_diff(old.splitlines(keepends=True), new.splitlines(keepends=True),
                                        f"a/{path}", f"b/{path}"))


def github(repo: Path) -> dict:
    """Whether a draft pull request can be opened from this repository."""
    try:
        match = GITHUB_REMOTE.search(_git(repo, "remote", "get-url", "origin").strip())
    except RepoError:
        match = None
    if not match:
        return {"available": False, "detail": "This repository has no GitHub remote named origin."}
    name = f"{match.group(1)}/{match.group(2)}"
    try:
        _run(["gh", "auth", "status"], repo, timeout=20)
    except RepoError:
        return {"available": False, "repo": name, "detail": "The GitHub CLI is not installed or not logged in "
                                                            "(run: gh auth login)."}
    return {"available": True, "repo": name, "detail": f"Opens a draft pull request on {name}."}


def commit_on_branch(repo: Path, branch: str, message: str, contents: dict[str, str]) -> dict:
    """Commit `contents` (path -> new text) on a new branch cut from HEAD, without touching the working tree."""
    if _git(repo, "branch", "--list", branch).strip():
        raise RepoError(f"Branch '{branch}' already exists.")
    with tempfile.TemporaryDirectory(prefix="sherlog-fix-") as tmp:
        tree = Path(tmp) / "tree"
        _git(repo, "worktree", "add", "-b", branch, str(tree), "HEAD")
        try:
            for path, text in contents.items():
                (tree / path).write_text(text)
            _git(tree, "add", "--", *contents)
            _git(tree, "commit", "-m", message)
            commit = _git(tree, "rev-parse", "--short", "HEAD").strip()
        except RepoError:
            _git(repo, "worktree", "remove", "--force", str(tree))
            _git(repo, "branch", "-D", branch)
            raise
        _git(repo, "worktree", "remove", "--force", str(tree))
    return {"branch": branch, "commit": commit}


def open_draft_pull_request(repo: Path, branch: str, title: str, body: str) -> str:
    """Push the branch and open a DRAFT pull request. Returns its URL."""
    _git(repo, "push", "-u", "origin", branch)
    out = _run(["gh", "pr", "create", "--draft", "--head", branch, "--title", title, "--body", body], repo)
    return out.strip().splitlines()[-1]
