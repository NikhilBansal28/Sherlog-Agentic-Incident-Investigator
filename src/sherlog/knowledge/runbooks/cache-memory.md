# Cache out of memory
Symptoms: redis reports "OOM command not allowed", evictions spike, services that store sessions in the cache start failing.
Confirm: cache memory_pct ramps to 100% and evictions_per_min jumps before the dependent service errors begin.
Tell it apart: the failing service usually has no recent change of its own.
Fix: increase cache capacity or set TTLs on the growing keys.
