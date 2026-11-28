# Rate limiting misconfiguration
Symptoms: a surge of 429 responses at the gateway; downstream request rates drop while downstream services look healthy.
Confirm: a config change to rate limits on the gateway precedes the 429s; the log line shows the limit value.
Tell it apart: low traffic on downstream services is a consequence, not a fault in them.
Fix: revert the rate limit configuration.
