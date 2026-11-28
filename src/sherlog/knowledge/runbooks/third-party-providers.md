# Third-party provider degradation
Symptoms: timeouts ("ReadTimeout", 504) calling an external API; latency and error rate of the external dependency rise sharply.
Confirm: query the external dependency's latency_p99_ms and error_rate_pct. A jump of many times the baseline at the moment the errors begin is the cause. A small constant elevation is not.
Tell it apart: a release of the calling service just before the incident is frequently a coincidence. Check what the release changed and whether errors are about the provider.
Fix: escalate to the vendor, enable fallbacks.
