# Memory leaks
Symptoms: intermittent failures; a container is OOMKilled (exit 137) and restarts; callers see "connection refused" during restarts.
Confirm: memory_pct of the service climbs steadily over hours (query at least 240 minutes back), usually starting at a release long before the alert.
Tell it apart: unlike resource exhaustion from load, the growth is gradual and resets on restart.
Fix: roll back the release that started the growth; restarting only buys time.
