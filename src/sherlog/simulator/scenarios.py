"""Incident scenarios with a known root cause.

Every scenario is declarative: which metrics move, which log lines appear,
which changes (deploys, config edits, migrations) happened, and what the true
root cause is. Each one also contains at least one distractor, usually a
harmless recent change, so "blame the latest deploy" does not work.

All times are minutes before the alert fired.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Category = Literal[
    "bad_deploy",
    "config_change",
    "resource_exhaustion",
    "memory_leak",
    "external_dependency",
    "slow_query",
    "certificate_expiry",
]


@dataclass(frozen=True)
class Effect:
    service: str
    metric: str
    start: int
    value: float
    shape: Literal["step", "ramp"] = "step"


@dataclass(frozen=True)
class LogPattern:
    service: str
    level: Literal["WARN", "ERROR"]
    message: str
    start: int
    per_min: float
    end: int = 0


@dataclass(frozen=True)
class Change:
    service: str
    kind: Literal["deploy", "config", "migration"]
    minutes_ago: int
    description: str


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    difficulty: Literal["easy", "medium", "hard"]
    alert_service: str
    alert_text: str
    effects: tuple[Effect, ...]
    logs: tuple[LogPattern, ...]
    changes: tuple[Change, ...]
    truth_service: str
    truth_category: Category


SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        id="payments-bad-deploy",
        title="Checkout 5xx after a payments release",
        difficulty="easy",
        alert_service="api-gateway",
        alert_text="api-gateway 5xx rate above 5% for 5 minutes on POST /checkout",
        effects=(
            Effect("payments-service", "error_rate_pct", 13, 38.0),
            Effect("orders-service", "error_rate_pct", 13, 22.0),
            Effect("api-gateway", "error_rate_pct", 12, 12.0),
        ),
        logs=(
            LogPattern("payments-service", "ERROR",
                       "KeyError: 'currency_code' in convert_amount (payments/fx.py:88)", 13, 40),
            LogPattern("orders-service", "ERROR",
                       "upstream payments-service returned 500 for POST /charge", 13, 25),
            LogPattern("api-gateway", "ERROR",
                       "502 Bad Gateway from orders-service on POST /checkout", 12, 15),
        ),
        changes=(
            Change("payments-service", "deploy", 14, "Release v2.14.0: refactor currency conversion"),
            Change("auth-service", "config", 6, "Rotate JWT signing key (scheduled)"),
            Change("inventory-service", "deploy", 95, "Release v3.1.4: dependency bumps"),
        ),
        truth_service="payments-service",
        truth_category="bad_deploy",
    ),
    Scenario(
        id="orders-pool-config",
        title="Order timeouts after a connection pool change",
        difficulty="medium",
        alert_service="orders-service",
        alert_text="orders-service p99 latency above 3000 ms for 10 minutes",
        effects=(
            Effect("orders-service", "latency_p99_ms", 21, 5200.0),
            Effect("orders-service", "error_rate_pct", 21, 17.0),
            Effect("orders-db", "connections_active_pct", 21, 5.0),
            Effect("api-gateway", "latency_p99_ms", 20, 5400.0),
            Effect("api-gateway", "error_rate_pct", 20, 9.0),
        ),
        logs=(
            LogPattern("orders-service", "ERROR",
                       "QueuePool limit of size 5 overflow 0 reached, connection timed out, timeout 30.00", 21, 30),
            LogPattern("api-gateway", "ERROR",
                       "504 Gateway Timeout from orders-service on POST /checkout", 20, 12),
        ),
        changes=(
            Change("orders-service", "config", 22, "DB_POOL_SIZE 50 -> 5 (cost optimisation)"),
            Change("inventory-service", "deploy", 8, "Release v3.1.5: fix typo in health endpoint"),
            Change("payments-service", "deploy", 150, "Release v2.13.9: logging cleanup"),
        ),
        truth_service="orders-service",
        truth_category="config_change",
    ),
    Scenario(
        id="redis-memory-full",
        title="Logins failing while the cache fills up",
        difficulty="medium",
        alert_service="api-gateway",
        alert_text="api-gateway 5xx rate above 5% for 5 minutes on POST /login",
        effects=(
            Effect("redis-cache", "memory_pct", 70, 100.0, "ramp"),
            Effect("redis-cache", "evictions_per_min", 16, 4200.0),
            Effect("auth-service", "error_rate_pct", 15, 31.0),
            Effect("auth-service", "latency_p99_ms", 15, 900.0),
            Effect("api-gateway", "error_rate_pct", 14, 11.0),
        ),
        logs=(
            LogPattern("redis-cache", "WARN", "used_memory above 90% of maxmemory", 30, 1),
            LogPattern("auth-service", "ERROR",
                       "redis: OOM command not allowed when used memory > 'maxmemory' (SET session)", 15, 35),
            LogPattern("api-gateway", "ERROR", "503 from auth-service on POST /login", 14, 14),
        ),
        changes=(
            Change("auth-service", "deploy", 200, "Release v1.8.2: update password hashing library"),
            Change("orders-service", "config", 9, "LOG_LEVEL info -> debug"),
        ),
        truth_service="redis-cache",
        truth_category="resource_exhaustion",
    ),
    Scenario(
        id="stripe-outage",
        title="Payment timeouts right after an unrelated release",
        difficulty="hard",
        alert_service="orders-service",
        alert_text="orders-service error rate above 10% for 5 minutes on POST /orders",
        effects=(
            Effect("stripe-api", "latency_p99_ms", 18, 9500.0),
            Effect("stripe-api", "error_rate_pct", 18, 44.0),
            Effect("payments-service", "latency_p99_ms", 18, 9800.0),
            Effect("payments-service", "error_rate_pct", 18, 41.0),
            Effect("orders-service", "error_rate_pct", 17, 24.0),
            Effect("api-gateway", "error_rate_pct", 17, 13.0),
        ),
        logs=(
            LogPattern("payments-service", "ERROR",
                       "ReadTimeout calling https://api.stripe.example/v1/charges after 10s", 18, 38),
            LogPattern("orders-service", "ERROR",
                       "upstream payments-service returned 504 for POST /charge", 17, 22),
        ),
        changes=(
            Change("payments-service", "deploy", 25, "Release v2.14.1: change log line format"),
            Change("inventory-service", "deploy", 110, "Release v3.1.4: dependency bumps"),
        ),
        truth_service="stripe-api",
        truth_category="external_dependency",
    ),
    Scenario(
        id="inventory-memory-leak",
        title="Intermittent order failures from a slow leak",
        difficulty="hard",
        alert_service="orders-service",
        alert_text="orders-service error rate above 10% for 5 minutes on POST /orders",
        effects=(
            Effect("inventory-service", "memory_pct", 180, 98.0, "ramp"),
            Effect("inventory-service", "error_rate_pct", 7, 35.0),
            Effect("orders-service", "error_rate_pct", 7, 19.0),
        ),
        logs=(
            LogPattern("inventory-service", "ERROR",
                       "container killed: OOMKilled (exit 137), restarting", 22, 0.5, end=20),
            LogPattern("inventory-service", "ERROR",
                       "container killed: OOMKilled (exit 137), restarting", 7, 0.4),
            LogPattern("inventory-service", "WARN", "heap usage above 90%, GC pause 2100 ms", 45, 3),
            LogPattern("orders-service", "ERROR",
                       "connection refused calling inventory-service GET /stock", 7, 20),
        ),
        changes=(
            Change("inventory-service", "deploy", 182, "Release v3.2.0: add in-process stock cache"),
            Change("orders-service", "config", 30, "LOG_LEVEL info -> debug"),
        ),
        truth_service="inventory-service",
        truth_category="memory_leak",
    ),
    Scenario(
        id="gateway-rate-limit",
        title="Customers rejected after a rate limit edit",
        difficulty="easy",
        alert_service="api-gateway",
        alert_text="api-gateway 4xx rate above 30% for 5 minutes",
        effects=(
            Effect("api-gateway", "error_rate_pct", 10, 62.0),
            Effect("orders-service", "request_rate", 10, 28.0),
            Effect("auth-service", "request_rate", 10, 30.0),
        ),
        logs=(
            LogPattern("api-gateway", "WARN",
                       "429 Too Many Requests: per-client rate limit exceeded (limit=10 rps)", 10, 60),
        ),
        changes=(
            Change("api-gateway", "config", 11, "rate_limit.per_client_rps 100 -> 10"),
            Change("orders-service", "deploy", 4, "Release v5.0.3: update README and CI config"),
        ),
        truth_service="api-gateway",
        truth_category="config_change",
    ),
    Scenario(
        id="inventory-missing-index",
        title="Slow stock lookups after an index was dropped",
        difficulty="medium",
        alert_service="orders-service",
        alert_text="orders-service p99 latency above 3000 ms for 10 minutes",
        effects=(
            Effect("inventory-db", "query_p99_ms", 34, 4300.0),
            Effect("inventory-db", "cpu_pct", 34, 96.0),
            Effect("inventory-service", "latency_p99_ms", 34, 4600.0),
            Effect("orders-service", "latency_p99_ms", 33, 4900.0),
            Effect("orders-service", "error_rate_pct", 33, 8.0),
        ),
        logs=(
            LogPattern("inventory-service", "WARN",
                       "slow query (4312 ms): SELECT qty FROM stock WHERE sku = $1 -- plan: Seq Scan on stock", 34, 25),
            LogPattern("orders-service", "ERROR",
                       "timeout after 5s calling inventory-service GET /stock", 33, 10),
        ),
        changes=(
            Change("inventory-db", "migration", 35, "Migration 0042: drop index idx_stock_sku (unused index cleanup)"),
            Change("api-gateway", "config", 12, "Update CORS allowlist"),
        ),
        truth_service="inventory-db",
        truth_category="slow_query",
    ),
    Scenario(
        id="auth-cert-expired",
        title="All logins fail with no recent change to auth",
        difficulty="medium",
        alert_service="api-gateway",
        alert_text="api-gateway 5xx rate above 5% for 5 minutes on POST /login",
        effects=(
            Effect("auth-service", "request_rate", 9, 0.5),
            Effect("api-gateway", "error_rate_pct", 9, 21.0),
        ),
        logs=(
            LogPattern("api-gateway", "ERROR",
                       "TLS handshake with auth-service failed: x509: certificate has expired or is not yet valid "
                       "(CN=auth-service.internal)", 9, 45),
            LogPattern("redis-cache", "WARN", "client idle timeout, closing connection", 60, 0.3),
        ),
        changes=(
            Change("orders-service", "deploy", 16, "Release v5.0.2: add order export endpoint"),
            Change("auth-service", "deploy", 220, "Release v1.8.2: update password hashing library"),
        ),
        truth_service="auth-service",
        truth_category="certificate_expiry",
    ),
    Scenario(
        id="payments-db-connections",
        title="Charges fail as a batch job holds database connections",
        difficulty="medium",
        alert_service="orders-service",
        alert_text="orders-service error rate above 10% for 5 minutes on POST /orders",
        effects=(
            Effect("payments-db", "connections_active_pct", 50, 100.0, "ramp"),
            Effect("payments-service", "error_rate_pct", 12, 33.0),
            Effect("orders-service", "error_rate_pct", 12, 18.0),
        ),
        logs=(
            LogPattern("payments-db", "WARN",
                       "connections 98/100 in use: 61 held by user=reconciliation_batch (idle in transaction)", 30, 1),
            LogPattern("payments-service", "WARN", "waited 4.8s for a database connection", 25, 6),
            LogPattern("payments-service", "ERROR", "FATAL: sorry, too many clients already (payments-db)", 12, 30),
            LogPattern("orders-service", "ERROR",
                       "upstream payments-service returned 500 for POST /charge", 12, 16),
        ),
        changes=(
            Change("payments-service", "deploy", 20, "Release v2.14.2: bump HTTP client library"),
            Change("inventory-service", "deploy", 130, "Release v3.1.4: dependency bumps"),
        ),
        truth_service="payments-db",
        truth_category="resource_exhaustion",
    ),
    Scenario(
        id="payments-flag-sync-fraud",
        title="Slow checkouts after a feature flag flip",
        difficulty="hard",
        alert_service="api-gateway",
        alert_text="api-gateway p99 latency above 3000 ms for 10 minutes on POST /checkout",
        effects=(
            Effect("payments-service", "latency_p99_ms", 16, 4100.0),
            Effect("payments-service", "cpu_pct", 16, 88.0),
            Effect("orders-service", "latency_p99_ms", 16, 4300.0),
            Effect("api-gateway", "latency_p99_ms", 15, 4500.0),
            Effect("stripe-api", "latency_p99_ms", 240, 420.0),  # mildly elevated all along: a distractor
        ),
        logs=(
            LogPattern("payments-service", "WARN",
                       "fraud_check ran synchronously in the request path, took 3840 ms", 16, 30),
            LogPattern("orders-service", "WARN",
                       "slow upstream: payments-service POST /charge took 4.1s", 16, 18),
        ),
        changes=(
            Change("payments-service", "config", 17, "feature flag fraud_check_mode: async -> sync"),
            Change("orders-service", "deploy", 9, "Release v5.0.4: add request id to log lines"),
        ),
        truth_service="payments-service",
        truth_category="config_change",
    ),
    Scenario(
        id="payments-db-cert-expired",
        title="Payments cannot reach its database right after a release",
        difficulty="hard",
        alert_service="orders-service",
        alert_text="orders-service error rate above 10% for 5 minutes on POST /orders",
        effects=(
            Effect("payments-service", "error_rate_pct", 11, 96.0),
            Effect("payments-db", "connections_active_pct", 11, 1.0),
            Effect("orders-service", "error_rate_pct", 11, 29.0),
        ),
        logs=(
            LogPattern("payments-service", "ERROR",
                       "could not connect to payments-db: SSL error: server certificate has expired "
                       "(CN=payments-db.internal)", 11, 45),
            LogPattern("payments-db", "WARN",
                       "TLS handshake rejected by client: certificate expired (CN=payments-db.internal)", 11, 40),
            LogPattern("orders-service", "ERROR",
                       "upstream payments-service returned 500 for POST /charge", 11, 20),
        ),
        changes=(
            Change("payments-service", "deploy", 13, "Release v2.14.3: update dependency lockfile"),
            Change("inventory-service", "config", 60, "Raise stock cache TTL to 300s"),
        ),
        truth_service="payments-db",
        truth_category="certificate_expiry",
    ),
    Scenario(
        id="orders-n-plus-one",
        title="Database under heavy load after an orders release",
        difficulty="hard",
        alert_service="api-gateway",
        alert_text="api-gateway p99 latency above 3000 ms for 10 minutes on GET /orders",
        effects=(
            Effect("orders-db", "cpu_pct", 19, 94.0),
            Effect("orders-db", "connections_active_pct", 19, 97.0),
            Effect("orders-db", "query_p99_ms", 19, 160.0),
            Effect("orders-service", "latency_p99_ms", 19, 3900.0),
            Effect("api-gateway", "latency_p99_ms", 18, 4100.0),
        ),
        logs=(
            LogPattern("orders-service", "WARN",
                       "GET /orders/{id} issued 241 queries (possible N+1 on order_items)", 19, 28),
            LogPattern("api-gateway", "WARN", "slow upstream: orders-service GET /orders took 3.9s", 18, 15),
        ),
        changes=(
            Change("orders-service", "deploy", 20, "Release v5.1.0: show line items on the order page"),
            Change("orders-db", "config", 75, "Enable slow query log"),
        ),
        truth_service="orders-service",
        truth_category="bad_deploy",
    ),
)

SCENARIOS_BY_ID = {s.id: s for s in SCENARIOS}
