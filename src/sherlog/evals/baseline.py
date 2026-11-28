"""A non-LLM baseline, so the agent's score has something to be compared with.

Classic topology-based root cause analysis: walk the dependency graph from the
alerting service and blame the deepest service that has an anomalous metric.
The category is guessed from the latest change on that service.
"""

from __future__ import annotations

from pathlib import Path

from .. import telemetry
from ..agent.report import Evidence, RootCauseReport
from ..simulator.topology import SERVICES, metrics_for

ANOMALY_RATIO = 3.0
CHANGE_TO_CATEGORY = {"deploy": "bad_deploy", "config": "config_change", "migration": "slow_query"}
KIND_TO_CATEGORY = {"external": "external_dependency", "cache": "resource_exhaustion",
                    "database": "resource_exhaustion", "service": "bad_deploy"}


def _is_anomalous(db: Path, service: str) -> bool:
    for metric, (baseline, _noise, _unit) in metrics_for(service).items():
        recent = telemetry.query_metric(db, service, metric, minutes_back=8)["points"][-1]["avg"]
        ratio = max(recent, 0.01) / baseline
        if ratio > ANOMALY_RATIO or ratio < 1 / ANOMALY_RATIO:
            return True
    return False


def _deepest_anomalous(db: Path, service: str, seen: set[str]) -> str | None:
    seen.add(service)
    for dependency in SERVICES[service]["depends_on"]:
        if dependency not in seen and (found := _deepest_anomalous(db, dependency, seen)):
            return found
    return service if _is_anomalous(db, service) else None


def investigate_baseline(db: Path) -> RootCauseReport:
    alert_service = telemetry.get_alert(db)["service"]
    culprit = _deepest_anomalous(db, alert_service, set()) or alert_service
    changes = telemetry.list_changes(db, service=culprit)["changes"]
    category = (CHANGE_TO_CATEGORY[changes[0]["kind"]] if changes
                else KIND_TO_CATEGORY[SERVICES[culprit]["kind"]])
    return RootCauseReport(
        root_cause_service=culprit, category=category,
        summary=f"Deepest service with an anomalous metric below {alert_service}.",
        evidence=[Evidence(source_tool="query_metric", finding="metric deviates more than 3x from baseline")],
        recommended_action="other", confidence=0.5)
