"""Break the demo shop on purpose, with real faults, so live mode can be tried and measured."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

PROJECT = "sherlog-demo"
COMPOSE_FILE = Path(__file__).parents[3] / "demo" / "docker-compose.yml"

# fault -> (what to do, the true root cause, the true category)
FAULTS: dict[str, tuple[dict, str, str]] = {
    # a control: nothing is broken, and the right answer is that the reported problem cannot be found
    "healthy": ({"nothing": True}, "none", "not_reproduced"),
    "redis-down": ({"stop": "redis"}, "redis", "dependency_down"),
    "postgres-down": ({"stop": "postgres"}, "postgres", "dependency_down"),
    "payments-bad-release": ({"service": "payments", "env": {"PAYMENTS_BUG": "currency", "PAYMENTS_VERSION": "1.5.0"}},
                             "payments", "application_error"),
    "payments-wrong-db-password": ({"service": "payments", "env": {"PAYMENTS_DB_PASSWORD": "rotated-but-not-updated"}},
                                   "payments", "misconfiguration"),
    "orders-memory-leak": ({"service": "orders", "env": {"ORDERS_LEAK": "1"}}, "orders", "resource_exhaustion"),
    # a slow leak (about 18 MB a minute): visible in metrics minutes before the container is killed
    "orders-slow-leak": ({"service": "orders", "env": {"ORDERS_LEAK": "1", "ORDERS_LEAK_KB": "150"}},
                         "orders", "resource_exhaustion"),
    "payments-slow-queries": ({"service": "payments", "env": {"PAYMENTS_SLOW_MS": "4000"}},
                              "payments", "performance_degradation"),
}


def _compose(*args: str, env: dict | None = None) -> None:
    if not COMPOSE_FILE.exists():
        raise RuntimeError(f"Demo shop not found at {COMPOSE_FILE}. Run this from a source checkout.")
    done = subprocess.run(["docker", "compose", "-f", str(COMPOSE_FILE), *args], check=False, capture_output=True,
                          text=True, env={**os.environ, **(env or {})})
    if done.returncode != 0:
        raise RuntimeError(f"docker compose {args[0]} failed: {done.stderr.strip()[-400:]}")


def reset(fresh: bool = False) -> None:
    """Bring every service back to its healthy configuration. `fresh` also clears old logs."""
    _compose("up", "-d", "--build", "--wait", *(["--force-recreate"] if fresh else []))


def inject(fault: str) -> None:
    action, _service, _category = FAULTS[fault]
    if "nothing" in action:
        return
    if "stop" in action:
        _compose("stop", action["stop"])
    else:
        _compose("up", "-d", "--no-deps", action["service"], env=action["env"])


def stop(service: str) -> None:
    """Stop one service of the shop."""
    _compose("stop", service)


def down() -> None:
    _compose("down", "-v")


BUG_LINES = """        if os.environ.get("PAYMENTS_BUG") == "currency":
            return amount["value"] * {"USD": 1.0}[amount["currency_code"]]  # KeyError: field was renamed
"""


def demo_repo(data_dir: Path) -> Path:
    """A git repository of the shop's source, so the fix agent has real code and history to work with.

    Two commits: payments 1.4.0, then the 1.5.0 release that introduced the currency bug.
    """
    repo = data_dir / "demo-shop"
    if (repo / ".git").exists():
        return repo
    source = COMPOSE_FILE.parent
    main = (source / "app" / "main.py").read_text()
    if BUG_LINES not in main:
        raise RuntimeError("The demo shop source changed; cannot build its demo repository.")

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)

    (repo / "app").mkdir(parents=True)
    git("init", "-b", "main")
    git("config", "user.name", "Shop Developer")
    git("config", "user.email", "dev@shop.example")
    (repo / "docker-compose.yml").write_text((source / "docker-compose.yml").read_text())
    (repo / "app" / "Dockerfile").write_text((source / "app" / "Dockerfile").read_text())
    (repo / "app" / "main.py").write_text(main.replace(BUG_LINES, ""))
    git("add", ".")
    git("commit", "-m", "payments 1.4.0: charge in a single currency")
    (repo / "app" / "main.py").write_text(main.replace("  # KeyError: field was renamed", ""))
    git("commit", "-am", "payments 1.5.0: convert amounts by currency")
    return repo
