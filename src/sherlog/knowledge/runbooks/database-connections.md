# Database connection saturation
Symptoms: clients get "too many clients already"; database connections_active_pct climbs to 100%.
Confirm: read the database's own logs to see which user or job holds the connections (batch jobs, idle-in-transaction sessions).
Tell it apart: a slow climb that starts before any release points at a job or leak on the database side, not at the most recent deploy of a client service.
Fix: terminate the offending sessions, then raise capacity or limit the job.
