# DNS resolution failures
Symptoms: "no such host" or "temporary failure in name resolution" across many services at once.
Confirm: errors affect unrelated services simultaneously and name the resolver.
Fix: fail over the resolver, flush caches.
