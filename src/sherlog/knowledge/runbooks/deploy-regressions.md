# Deploy regressions
Symptoms: errors, exceptions or latency on one service begin within a few minutes of its own release.
Confirm: the first error log on the service appears after the deploy time, and the error text points at application code (stack trace, KeyError, NullPointer, N+1 query warnings).
Tell it apart: a deploy shortly before an incident is common and often unrelated. If the errors are timeouts or connection failures to a dependency, inspect that dependency before blaming the release.
Fix: roll back the release.
