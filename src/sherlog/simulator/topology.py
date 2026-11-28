"""The fake production system the agent investigates.

A small e-commerce backend: a gateway, four services, three databases,
a cache and one external payment provider.
"""

from __future__ import annotations

SERVICES: dict[str, dict] = {
    "api-gateway": {"kind": "service", "depends_on": ["auth-service", "orders-service"]},
    "auth-service": {"kind": "service", "depends_on": ["redis-cache"]},
    "orders-service": {
        "kind": "service",
        "depends_on": ["payments-service", "inventory-service", "orders-db", "redis-cache"],
    },
    "payments-service": {"kind": "service", "depends_on": ["payments-db", "stripe-api"]},
    "inventory-service": {"kind": "service", "depends_on": ["inventory-db"]},
    "orders-db": {"kind": "database", "depends_on": []},
    "payments-db": {"kind": "database", "depends_on": []},
    "inventory-db": {"kind": "database", "depends_on": []},
    "redis-cache": {"kind": "cache", "depends_on": []},
    "stripe-api": {"kind": "external", "depends_on": []},
}

# metric -> (healthy baseline, noise as a fraction of the baseline, unit)
METRICS_BY_KIND: dict[str, dict[str, tuple[float, float, str]]] = {
    "service": {
        "request_rate": (120.0, 0.06, "req/s"),
        "error_rate_pct": (0.3, 0.25, "%"),
        "latency_p99_ms": (180.0, 0.08, "ms"),
        "cpu_pct": (35.0, 0.08, "%"),
        "memory_pct": (45.0, 0.03, "%"),
    },
    "database": {
        "connections_active_pct": (40.0, 0.08, "%"),
        "query_p99_ms": (12.0, 0.15, "ms"),
        "cpu_pct": (30.0, 0.08, "%"),
    },
    "cache": {
        "memory_pct": (55.0, 0.03, "%"),
        "evictions_per_min": (2.0, 0.2, "keys/min"),
        "latency_p99_ms": (2.0, 0.2, "ms"),
    },
    "external": {
        "latency_p99_ms": (300.0, 0.1, "ms"),
        "error_rate_pct": (0.2, 0.25, "%"),
    },
}


def metrics_for(service: str) -> dict[str, tuple[float, float, str]]:
    return METRICS_BY_KIND[SERVICES[service]["kind"]]
