"""Read-only views of real Docker containers, shaped for an LLM.

Everything goes through the `docker` CLI. Outputs are compact: logs are grouped
by message pattern, secrets in environment variables are redacted, and container
names are validated against the real list before they reach a command line.

Set SHERLOG_DOCKER_PROJECT to limit the agent to one Compose project.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from datetime import UTC, datetime

SECRET_NAME = re.compile(r"KEY|SECRET|TOKEN|PASSWORD|PASSWD|CREDENTIAL|PRIVATE", re.IGNORECASE)
URL_PASSWORD = re.compile(r"(://[^:/@\s]+:)[^@\s]+@")
ERROR_WORDS = re.compile(
    r"error|exception|fatal|panic|refused|timeout|timed out|denied|killed|unreachable|failed|"
    r"cannot|could not|unavailable|critical|traceback|oom|\b5\d\d\b", re.IGNORECASE)
VARIABLE_PARTS = re.compile(r"\b[0-9a-f]{8,}\b|\d+(\.\d+)?")
EVENTS = {"create", "start", "die", "oom", "kill", "stop", "restart", "destroy"}


class LiveError(ValueError):
    """A problem that is safe to show the model (bad name, docker unavailable)."""


def _docker(*args: str, timeout: int = 20) -> str:
    try:
        done = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout,
                              check=False)
    except FileNotFoundError as exc:
        raise LiveError("The docker CLI is not installed on this machine.") from exc
    except subprocess.TimeoutExpired as exc:
        raise LiveError(f"docker {args[0]} timed out after {timeout}s.") from exc
    if done.returncode != 0:
        raise LiveError(f"docker {args[0]} failed: {done.stderr.strip()[:300]}")
    return done.stdout + done.stderr  # `docker logs` writes the app's stderr to stderr


def _ago(timestamp: str) -> str | None:
    """'2026-11-25T10:00:00.123456789Z' -> '4m ago'."""
    if not timestamp or timestamp.startswith("0001"):
        return None
    cleaned = re.sub(r"(\.\d{6})\d*", r"\1", timestamp).replace("Z", "+00:00")
    seconds = int((datetime.now(UTC) - datetime.fromisoformat(cleaned)).total_seconds())
    if seconds < 90:
        return f"{max(seconds, 0)}s ago"
    return f"{seconds // 60}m ago" if seconds < 5400 else f"{seconds // 3600}h ago"


def _inspect_all(project: str | None = None) -> dict[str, dict]:
    """Every container in scope, keyed by a friendly name (the Compose service name when there is one)."""
    args = ["ps", "-aq"]
    if project := project or os.environ.get("SHERLOG_DOCKER_PROJECT"):
        args += ["--filter", f"label=com.docker.compose.project={project}"]
    for attempt in range(3):
        ids = _docker(*args).split()
        if not ids:
            return {}
        try:
            inspected = json.loads(_docker("inspect", *ids))
            break
        except LiveError as exc:
            # a container was removed between listing and inspecting (a redeploy in progress): list again
            if "no such object" not in str(exc).lower() or attempt == 2:
                raise
            time.sleep(0.3)
    containers = {}
    for item in inspected:
        labels = item["Config"].get("Labels") or {}
        name = labels.get("com.docker.compose.service") or item["Name"].lstrip("/")
        if name in containers:  # scaled services or name clashes: fall back to the unique container name
            name = item["Name"].lstrip("/")
        containers[name] = item
    return containers


def _get(service: str) -> dict:
    containers = _inspect_all()
    if service not in containers:
        raise LiveError(f"Unknown container '{service}'. Containers: {', '.join(containers) or 'none found'}")
    return containers[service]


def _redact(variable: str) -> str:
    name, _, value = variable.partition("=")
    if SECRET_NAME.search(name):
        return f"{name}=***"
    return f"{name}={URL_PASSWORD.sub(r'\1***@', value)}"


def list_projects() -> list[str]:
    """Docker Compose projects that have containers on this machine."""
    labels = _docker("ps", "-a", "--format", '{{.Label "com.docker.compose.project"}}').split()
    return sorted(set(labels))


def list_containers(project: str | None = None) -> dict:
    rows = []
    for name, item in _inspect_all(project).items():
        state, labels = item["State"], item["Config"].get("Labels") or {}
        row = {"service": name, "container_name": item["Name"].lstrip("/"), "image": item["Config"]["Image"],
               "state": state["Status"],
               "created": _ago(item["Created"]), "started": _ago(state.get("StartedAt", "")),
               "restart_count": item.get("RestartCount", 0)}
        if state["Status"] != "running":
            row |= {"exit_code": state.get("ExitCode"), "stopped": _ago(state.get("FinishedAt", ""))}
        if state.get("OOMKilled"):
            row["oom_killed"] = True
        if health := state.get("Health"):
            row["health"] = health["Status"]
        if depends := labels.get("com.docker.compose.depends_on"):
            row["depends_on"] = [d.split(":")[0] for d in depends.split(",") if d]
        rows.append(row)
    return {"containers": rows}


def inspect_container(service: str) -> dict:
    item = _get(service)
    state, host = item["State"], item["HostConfig"]
    details = {
        "service": service, "image": item["Config"]["Image"], "created": _ago(item["Created"]),
        "state": state["Status"], "exit_code": state.get("ExitCode"), "oom_killed": state.get("OOMKilled", False),
        "error": state.get("Error") or None, "started": _ago(state.get("StartedAt", "")),
        "stopped": _ago(state.get("FinishedAt", "")), "restart_count": item.get("RestartCount", 0),
        "restart_policy": host.get("RestartPolicy", {}).get("Name"),
        "memory_limit_mb": round(host.get("Memory", 0) / 1_048_576) or None,
        "environment": [_redact(v) for v in item["Config"].get("Env") or []
                        if not v.startswith(("PATH=", "LANG=", "GPG_KEY=", "PYTHON_", "HOME="))],
    }
    if health := state.get("Health"):
        last = (health.get("Log") or [{}])[-1]
        details["health"] = {"status": health["Status"], "last_output": (last.get("Output") or "")[:300]}
    return {k: v for k, v in details.items() if v is not None}


def get_logs(service: str, minutes_back: int = 15, contains: str | None = None, limit: int = 12) -> dict:
    """Logs grouped by message pattern, errors first."""
    item = _get(service)
    window = max(1, min(int(minutes_back), 240))
    raw = _docker("logs", "--timestamps", "--since", f"{window}m", "--tail", "5000", item["Id"])
    groups: dict[str, dict] = {}
    total = 0
    newest = newest_error = ""  # so the model can tell an ongoing failure from one that is already over
    for line in raw.splitlines():
        stamp, _, text = line.partition(" ")
        if not text.strip() or text[0].isspace() or text.startswith("Traceback"):
            continue  # skip stack frames; the final exception line is kept
        if contains and contains.lower() not in text.lower():
            continue
        total += 1
        pattern = VARIABLE_PARTS.sub("#", text)[:200]
        group = groups.setdefault(pattern, {"count": 0, "first_seen": stamp, "example": text[:300]})
        group["count"] += 1
        group["last_seen"], group["example"] = stamp, text[:300]
        newest = stamp
        if ERROR_WORDS.search(text):
            newest_error = stamp
    ranked = sorted(groups.values(), key=lambda g: (not ERROR_WORDS.search(g["example"]), -g["count"]))
    return {"service": service, "state": item["State"]["Status"], "window_minutes": window, "total_lines": total,
            "newest_line_seen": _ago(newest), "last_error_seen": _ago(newest_error) or "no error lines",
            "log_groups": [{"example": g["example"], "count": g["count"], "first_seen": _ago(g["first_seen"]),
                            "last_seen": _ago(g["last_seen"])} for g in ranked[: max(1, min(int(limit), 25))]]}


def get_stats(service: str) -> dict:
    item = _get(service)
    if item["State"]["Status"] != "running":
        return {"service": service, "state": item["State"]["Status"], "note": "not running, so no live stats"}
    stats = json.loads(_docker("stats", "--no-stream", "--format", "{{json .}}", item["Id"]).strip().splitlines()[-1])
    return {"service": service, "cpu": stats["CPUPerc"], "memory": stats["MemUsage"],
            "memory_pct_of_limit": stats["MemPerc"], "processes": stats["PIDs"]}


def get_events(minutes_back: int = 30) -> dict:
    """Container lifecycle events: created (a new release or config), died, OOM-killed, restarted."""
    window = max(1, min(int(minutes_back), 240))
    by_id = {item["Id"]: name for name, item in _inspect_all().items()}
    now = int(time.time())
    raw = _docker("events", "--since", str(now - window * 60), "--until", str(now), "--filter", "type=container",
                  "--format", "{{json .}}")
    events = []
    for line in raw.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        actor = event.get("Actor", {})
        if event.get("Action") not in EVENTS or actor.get("ID") not in by_id:
            continue
        row = {"when": _ago(datetime.fromtimestamp(event["time"], UTC).isoformat()),
               "service": by_id[actor["ID"]], "event": event["Action"]}
        if event["Action"] == "die":
            row["exit_code"] = actor.get("Attributes", {}).get("exitCode")
        events.append(row)
    return {"window_minutes": window, "events": events[-40:],
            "note": "create = container was recreated (new image or configuration); oom = killed for memory"}


def restart_container(service: str) -> dict:
    """The one action Sherlog can take. Called only after a human approves."""
    item = _get(service)
    _docker("restart", item["Id"], timeout=60)
    return {"status": "executed", "service": service, "action": "restart_container"}
