# Message queue backlog
Symptoms: consumer lag grows, asynchronous work is delayed, no synchronous errors.
Confirm: queue depth and consumer lag rise while producer rate is steady.
Fix: scale consumers, check for poison messages.
