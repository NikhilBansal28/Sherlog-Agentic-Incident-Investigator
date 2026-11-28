"""Metric history from Prometheus, shaped for an LLM, and memory forecasts for watch mode.

Docker only reports the present. Prometheus keeps history, so the agent can see when a
number started to change, and watch mode can warn before a container runs out of memory.

A container is matched to its metrics by the Prometheus `job` label, which must equal the
container's service name. The metric names are the ones Prometheus client libraries export
by default (process_resident_memory_bytes) plus http_requests_total{status} and
http_request_duration_seconds; app_memory_limit_bytes is optional.
"""

from __future__ import annotations

import os
import re
import time

import httpx

SERVICE = re.compile(r"^[A-Za-z0-9_.-]+$")
QUERIES = {
    "memory_mb": 'max(process_resident_memory_bytes{{job="{job}"}}) / 1e6',
    "error_rate_pct": ('100 * sum(rate(http_requests_total{{job="{job}",status=~"5.."}}[1m])) '
                       '/ sum(rate(http_requests_total{{job="{job}"}}[1m]))'),
    "latency_p95_ms": ('1000 * histogram_quantile(0.95, sum by (le) '
                       '(rate(http_request_duration_seconds_bucket{{job="{job}"}}[1m])))'),
    "requests_per_second": 'sum(rate(http_requests_total{{job="{job}"}}[1m]))',
}
LIMIT_QUERY = 'max(app_memory_limit_bytes{{job="{job}"}}) / 1e6'


class MetricsError(ValueError):
    """A problem that is safe to show the model."""


def base_url() -> str | None:
    from ..config import Settings
    return (os.environ.get("SHERLOG_PROMETHEUS_URL") or Settings().prometheus_url or "").rstrip("/") or None


def _get(path: str, params: dict) -> dict:
    url = base_url()
    if not url:
        raise MetricsError("No metrics: SHERLOG_PROMETHEUS_URL is not set.")
    try:
        response = httpx.get(f"{url}{path}", params=params, timeout=8)
        response.raise_for_status()
        return response.json()["data"]
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        raise MetricsError(f"Prometheus is not reachable at {url}: {type(exc).__name__}") from exc


def series(query: str, minutes_back: int, step_s: int | None = None) -> list[tuple[float, float]]:
    """(unix time, value) samples of one PromQL expression over the last `minutes_back` minutes."""
    end = time.time()
    step = step_s or max(5, minutes_back * 60 // 120)
    data = _get("/api/v1/query_range", {"query": query, "start": end - minutes_back * 60, "end": end, "step": step})
    values = data["result"][0]["values"] if data.get("result") else []
    return [(float(t), float(v)) for t, v in values if v not in ("NaN", "+Inf", "-Inf")]


def instant(query: str) -> dict[str, float]:
    """The current value of a PromQL expression, per job."""
    data = _get("/api/v1/query", {"query": query})
    return {r["metric"].get("job", ""): float(r["value"][1]) for r in data.get("result", [])
            if r["value"][1] not in ("NaN", "+Inf", "-Inf")}


def slope_per_minute(points: list[tuple[float, float]]) -> float:
    """Least-squares slope of the samples, in units per minute."""
    if len(points) < 2:
        return 0.0
    mean_t = sum(t for t, _ in points) / len(points)
    mean_v = sum(v for _, v in points) / len(points)
    spread = sum((t - mean_t) ** 2 for t, _ in points)
    return 60 * sum((t - mean_t) * (v - mean_v) for t, v in points) / spread if spread else 0.0


def summarise(points: list[tuple[float, float]], now: float | None = None) -> dict:
    """A series as a few numbers and at most ten samples: enough to see the shape, cheap to read."""
    if not points:
        return {"samples": 0, "note": "no data for this metric in this window"}
    now = now or time.time()
    values = [v for _, v in points]
    quarter = max(1, len(values) // 4)
    before, latest = sum(values[:quarter]) / quarter, sum(values[-quarter:]) / quarter
    summary = {"samples": len(points), "at_start": round(before, 2), "latest": round(latest, 2),
               "min": round(min(values), 2), "max": round(max(values), 2),
               "trend_per_minute": round(slope_per_minute(points[-max(4, len(points) // 3):]), 2)}
    threshold = before + max(abs(before) * 0.5, (max(values) - min(values)) * 0.25, 1e-9)
    changed = next((t for t, v in points[quarter:] if v > threshold), None)
    if changed is not None and latest > threshold:
        summary["rise_started_minutes_ago"] = round((now - changed) / 60, 1)
    step = max(1, len(points) // 10)
    summary["history"] = [{"minutes_ago": round((now - t) / 60, 1), "value": round(v, 2)} for t, v in points[::step]][-10:]
    return summary


def get_metric_history(service: str, metric: str = "memory_mb", minutes_back: int = 30) -> dict:
    if metric not in QUERIES:
        raise MetricsError(f"Unknown metric '{metric}'. Choose one of: {', '.join(QUERIES)}.")
    if not SERVICE.match(service):
        raise MetricsError(f"'{service}' is not a valid service name.")
    window = max(2, min(int(minutes_back), 360))
    result = {"service": service, "metric": metric, "window_minutes": window,
              **summarise(series(QUERIES[metric].format(job=service), window))}
    if metric == "memory_mb" and result["samples"]:
        limit = instant(LIMIT_QUERY.format(job=service)).get("", 0)
        if limit > 0:
            result["limit_mb"] = round(limit)
            result["pct_of_limit"] = round(100 * result["latest"] / limit)
            if result["trend_per_minute"] > 0.5:
                result["minutes_until_limit_at_this_rate"] = round((limit - result["latest"]) / result["trend_per_minute"], 1)
    return result


def overview(minutes_back: int = 15) -> dict[str, dict]:
    """Per service: memory now, its limit, its trend and a short history. For the UI and for watch mode."""
    end = time.time()
    data = _get("/api/v1/query_range", {"query": "max by (job) (process_resident_memory_bytes) / 1e6",
                                        "start": end - minutes_back * 60, "end": end, "step": 15})
    limits = instant("max by (job) (app_memory_limit_bytes) / 1e6")
    errors = instant('100 * sum by (job) (rate(http_requests_total{status=~"5.."}[1m])) '
                     "/ sum by (job) (rate(http_requests_total[1m]))")
    services = {}
    for row in data.get("result", []):
        points = [(float(t), float(v)) for t, v in row["values"]]
        if not points:
            continue
        job = row["metric"].get("job", "")
        recent = points[-12:]  # the last three minutes
        entry = {"memory_mb": round(points[-1][1], 1), "trend_mb_per_min": round(slope_per_minute(recent), 2),
                 "history": [round(v, 1) for _, v in points[::2]][-30:], "recent_samples": len(recent)}
        if limits.get(job, 0) > 0:
            entry["limit_mb"] = round(limits[job])
        if job in errors:
            entry["error_rate_pct"] = round(errors[job], 1)
        services[job] = entry
    return services


def describe_warning(w: dict) -> str:
    return (f"container '{w['service']}' is still running but its memory is climbing steadily: {w['memory_mb']:.0f} MB "
            f"of a {w['limit_mb']} MB limit, rising {w['rate_mb_per_min']:.0f} MB a minute. At this rate it reaches "
            f"its memory limit in about {w['minutes_left']:.0f} minutes, and is killed once it cannot get more")


def memory_warnings(services: dict[str, dict], horizon_minutes: float = 15, min_samples: int = 8) -> list[dict]:
    """Services whose memory, at its current steady rise, reaches the limit within the horizon."""
    warnings = []
    for service, m in services.items():
        limit, rate = m.get("limit_mb"), m["trend_mb_per_min"]
        if not limit or rate < 1 or m.get("recent_samples", 0) < min_samples or m["memory_mb"] < 0.5 * limit:
            continue
        minutes = (limit - m["memory_mb"]) / rate
        if minutes <= horizon_minutes:
            warnings.append({"service": service, "memory_mb": m["memory_mb"], "limit_mb": limit,
                             "rate_mb_per_min": rate, "minutes_left": round(max(minutes, 0), 1)})
    return warnings
