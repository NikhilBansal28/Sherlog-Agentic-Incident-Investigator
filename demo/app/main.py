"""A tiny real shop used to try Sherlog on live containers.

One image, four roles chosen by ROLE: gateway -> orders -> payments -> postgres,
with orders also using redis, plus a load generator. The fault switches
(PAYMENTS_BUG, LEAK, SLOW_MS) exist so `sherlog demo <fault>` can break it on purpose.

Every service exposes Prometheus metrics at /metrics: request counts by status, request
duration, the process's memory, and the container's memory limit.
"""

import logging
import os
import time

import httpx

ROLE = os.environ["ROLE"]
VERSION = os.environ.get("APP_VERSION", "1.0.0")
logging.basicConfig(level=logging.INFO, format=f"%(asctime)s %(levelname)s [{ROLE}] %(message)s")
log = logging.getLogger(ROLE)


def loadgen() -> None:
    target = os.environ["TARGET"]
    while True:
        try:
            response = httpx.get(target, timeout=6)
            log.info("GET /checkout -> %s", response.status_code)
        except httpx.HTTPError as exc:
            log.error("GET /checkout failed: %s", type(exc).__name__)
        time.sleep(0.5)


if ROLE == "loadgen":
    loadgen()

from fastapi import FastAPI, HTTPException  # noqa: E402

from prometheus_client import Counter, Gauge, Histogram, make_asgi_app  # noqa: E402

app = FastAPI()
log.info("starting %s version %s", ROLE, VERSION)

REQUESTS = Counter("http_requests_total", "Requests handled", ["status"])
DURATION = Histogram("http_request_duration_seconds", "Request duration",
                     buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10))
try:  # the container's memory limit (cgroup v2); absent or "max" when there is none
    with open("/sys/fs/cgroup/memory.max") as limit_file:
        Gauge("app_memory_limit_bytes", "Memory limit of this container").set(int(limit_file.read()))
except (OSError, ValueError):
    pass
app.mount("/metrics", make_asgi_app())


@app.middleware("http")
async def measure(request, call_next):
    if request.url.path in ("/health",) or request.url.path.startswith("/metrics"):
        return await call_next(request)
    started = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        REQUESTS.labels(status=str(status)).inc()
        DURATION.observe(time.perf_counter() - started)


@app.get("/health")
def health() -> dict:
    return {"role": ROLE, "version": VERSION}


if ROLE == "gateway":
    @app.get("/checkout")
    def checkout() -> dict:
        try:
            response = httpx.get(os.environ["ORDERS_URL"] + "/orders", timeout=3)
        except httpx.HTTPError as exc:
            log.error("orders unreachable: %s", type(exc).__name__)
            raise HTTPException(502, "orders unavailable") from exc
        if response.status_code != 200:
            log.error("orders returned %s", response.status_code)
            raise HTTPException(502, "orders failed")
        return {"status": "ok"}

if ROLE == "orders":
    import redis

    cache = redis.Redis.from_url(os.environ["REDIS_URL"], socket_timeout=2)
    leaked: list[bytes] = []

    @app.get("/orders")
    def orders() -> dict:
        if os.environ.get("LEAK") == "1":
            leaked.append(os.urandom(int(os.environ.get("LEAK_KB", "4000")) * 1000))  # the "leak": never released
        try:
            cache.incr("orders:count")
        except redis.RedisError as exc:
            log.error("redis error: %s: %s", type(exc).__name__, exc)
            raise HTTPException(500, "cache unavailable") from exc
        try:
            response = httpx.get(os.environ["PAYMENTS_URL"] + "/charge", timeout=2.5)
        except httpx.HTTPError as exc:
            log.error("payments call failed: %s", type(exc).__name__)
            raise HTTPException(500, "payments unavailable") from exc
        if response.status_code != 200:
            log.error("payments returned %s", response.status_code)
            raise HTTPException(500, "payment failed")
        return {"status": "ok"}

if ROLE == "payments":
    import psycopg

    def convert(amount: dict) -> float:
        if os.environ.get("PAYMENTS_BUG") == "currency":
            return amount["value"] * {"USD": 1.0}[amount["currency_code"]]  # KeyError: field was renamed
        return amount["value"]

    @app.get("/charge")
    def charge() -> dict:
        try:
            with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=3) as con:
                con.execute("CREATE TABLE IF NOT EXISTS charges (id serial PRIMARY KEY, amount numeric)")
                slow_ms = int(os.environ.get("SLOW_MS", "0"))
                if slow_ms:
                    log.warning("slow query: fraud scoring took %s ms", slow_ms)
                    con.execute("SELECT pg_sleep(%s)", (slow_ms / 1000,))
                con.execute("INSERT INTO charges (amount) VALUES (%s)", (convert({"value": 9.99, "currency": "USD"}),))
        except psycopg.Error as exc:
            log.error("database error: %s", str(exc).strip().splitlines()[0])
            raise HTTPException(500, "database unavailable") from exc
        return {"status": "charged"}
