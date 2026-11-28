# Application connection pool exhaustion
Symptoms: a service times out waiting for a database connection ("QueuePool limit reached", "connection timed out") while the database itself is idle or under-used.
Confirm: database connections_active_pct is low or normal, and a config change to pool size or timeouts on the service precedes the errors.
Tell it apart: if the database reports "too many clients" and its connections are near 100%, the database is saturated, not the service pool.
Fix: revert the pool configuration.
