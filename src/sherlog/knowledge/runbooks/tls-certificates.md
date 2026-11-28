# Expired TLS certificates
Symptoms: sudden, total failure of connections to one component with "certificate has expired" in the caller's logs; traffic to that component drops to near zero.
Confirm: the certificate's CN names the component that owns it. That component is the root cause, even when the error is logged by its callers.
Tell it apart: expiry is time-based, so no change on the component is expected. A release of the caller at around the same time is unrelated.
Fix: renew the certificate.
