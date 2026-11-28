# Slow queries and missing indexes
Symptoms: database query_p99_ms and cpu_pct rise by orders of magnitude; services log slow queries with "Seq Scan".
Confirm: a migration on the database (dropped index, schema change) precedes the slowdown.
Tell it apart: if query time rises only modestly but query volume explodes after an application release (N+1 warnings), the application is at fault, not the database.
Fix: recreate the index or revert the migration.
