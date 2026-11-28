# Disk space exhaustion
Symptoms: "No space left on device"; writes fail while reads work.
Confirm: disk usage at 100% on the affected volume; often caused by log growth after enabling debug logging.
Fix: free space, rotate logs, expand the volume.
