"""Watch mode: notice a failing container without being asked, and start an investigation.

The watcher polls the container list, compares it with the previous poll and reports
transitions: a container stopped, was OOM-killed, restarted or became unhealthy.
Limits keep it from spending a free model quota: a cooldown per container and a cap per hour.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime

from . import docker_tools as docker


@dataclass(frozen=True)
class Finding:
    service: str
    reason: str  # stopped | oom_killed | restarted | unhealthy | memory_trend
    detail: str


def detect(previous: dict[str, dict], current: dict[str, dict]) -> list[Finding]:
    """Compare two container listings (keyed by service) and return what went wrong in between."""
    findings = []
    for service, now in current.items():
        before = previous.get(service)
        if before is None:
            continue  # new container: nothing to compare with yet
        if before["state"] == "running" and now["state"] != "running":
            if now.get("oom_killed"):
                findings.append(Finding(service, "oom_killed", f"container '{service}' was killed for "
                                                               "running out of memory"))
            else:
                findings.append(Finding(service, "stopped", f"container '{service}' stopped running "
                                        f"(state {now['state']}, exit code {now.get('exit_code')})"))
        elif now.get("restart_count", 0) > before.get("restart_count", 0):
            findings.append(Finding(service, "restarted", f"container '{service}' crashed and was restarted "
                                    f"by Docker (restart count is now {now['restart_count']})"))
        elif now.get("health") == "unhealthy" and before.get("health") != "unhealthy":
            findings.append(Finding(service, "unhealthy", f"container '{service}' is failing its health check"))
    return findings


def describe(findings: list[Finding]) -> str:
    """The problem statement handed to the agent."""
    return "Detected automatically by watch mode: " + "; ".join(f.detail for f in findings) + "."


class Watcher:
    def __init__(self, investigate: Callable[[str, list[Finding]], Awaitable[dict | None]], *,
                 project: str | None = None, trends: Callable[[], list[Finding]] | None = None, interval: float = 10, settle: float = 15,
                 cooldown: float = 600, max_per_hour: int = 6) -> None:
        self.investigate, self.project = investigate, project
        self.trends = trends  # early warnings from metrics, for containers that have not failed yet
        self.interval, self.settle, self.cooldown, self.max_per_hour = interval, settle, cooldown, max_per_hour
        self.started_at = datetime.now(UTC).isoformat(timespec="seconds")
        self.last_check: str | None = None
        self.last_error: str | None = None
        self.investigating = False
        self.detections: list[dict] = []  # newest first
        self._previous: dict[str, dict] | None = None
        self._last_run: dict[str, float] = {}  # service -> when it was last investigated
        self._runs: list[float] = []
        self._task: asyncio.Task | None = None

    def _listing(self) -> dict[str, dict]:
        return {row["service"]: row for row in docker.list_containers(self.project)["containers"]}

    def _allowed(self, findings: list[Finding], now: float) -> list[Finding]:
        """Drop findings for containers investigated recently, and everything once the hourly cap is hit."""
        self._runs = [t for t in self._runs if now - t < 3600]
        if len(self._runs) >= self.max_per_hour:
            return []
        return [f for f in findings if now - self._last_run.get(f.service, -1e12) >= self.cooldown]

    async def poll_once(self) -> dict | None:
        """One check. Returns the detection it acted on, if any."""
        current = await asyncio.to_thread(self._listing)
        self.last_check = datetime.now(UTC).isoformat(timespec="seconds")
        previous, self._previous = self._previous, current
        if previous is None:
            return None  # first poll only records the starting state
        now = time.monotonic()
        found = detect(previous, current)
        if self.trends:
            failed = {f.service for f in found}
            try:
                found += [f for f in await asyncio.to_thread(self.trends)
                          if current.get(f.service, {}).get("state") == "running" and f.service not in failed]
            except Exception as exc:  # metrics being down must not stop crash detection
                self.last_error = f"metrics: {exc}"[:300]
        findings = self._allowed(found, now)
        if not findings:
            return None
        self._runs.append(now)
        for finding in findings:
            self._last_run[finding.service] = now
        detection = {"at": self.last_check, "problem": describe(findings),
                     "findings": [asdict(f) for f in findings], "investigation_id": None}
        self.detections = [detection, *self.detections][:20]
        self.investigating = True
        try:
            await asyncio.sleep(self.settle)  # let the failure show up in the logs of dependent containers
            record = await self.investigate(detection["problem"], findings)
            detection["investigation_id"] = record["id"] if record else None
        finally:
            self.investigating = False
            self._previous = await asyncio.to_thread(self._listing)  # do not re-detect what was just handled
        return detection

    async def run_forever(self) -> None:
        while True:
            try:
                await self.poll_once()
                self.last_error = None
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # keep watching through docker hiccups and model errors
                self.last_error = f"{type(exc).__name__}: {exc}"[:300]
            await asyncio.sleep(self.interval)

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.get_running_loop().create_task(self.run_forever())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    def status(self) -> dict:
        return {"enabled": bool(self._task and not self._task.done()), "project": self.project,
                "interval_s": self.interval, "early_warning": self.trends is not None, "started_at": self.started_at, "last_check": self.last_check,
                "last_error": self.last_error, "investigating": self.investigating,
                "detections": self.detections}
