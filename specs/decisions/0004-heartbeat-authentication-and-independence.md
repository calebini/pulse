# D04 — Off-host authenticated progress protocol

This design decision is proposed and awaits ratification.

Use HTTPS plus per-host HMAC-SHA256 over an exact restricted canonical byte representation. Register host identity/key out of band; store receiver high-water sequence and boot epochs durably. Duplicate retry acknowledgements do not refresh liveness. Use receiver monotonic deadlines and fresh progress, not host wall-clock claims. Fresh source uncertainty is reported as uncertainty, not erased by a signed heartbeat.

Independent provider and destination bindings must be chosen/approved before real dispatch. No external endpoint/account is created here. Shared-host polling and OpenClaw-only fallback are rejected because total host/gateway loss defeats them. Public unauthenticated pulse URLs are rejected due to spoofed liveness. A second external watcher for Deadman itself is deferred; Monitor ack-loss checks and native supervision cover only the stated failure envelope.

Consequences: key lifecycle, replay fencing, conservative restart behavior and provider qualification are part of L08–L10, rather than hidden implementation choices.
