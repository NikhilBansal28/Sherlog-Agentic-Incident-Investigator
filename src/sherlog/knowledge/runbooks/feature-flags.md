# Feature flags and runtime configuration
Symptoms: latency or errors begin right after a flag or config edit with no code release.
Confirm: list changes for the service and compare the edit time with the first slow or failing request; logs usually name the code path the flag enabled.
Tell it apart: slightly elevated metrics on a dependency that have been constant for hours are background, not the cause.
Fix: revert the flag.
