# D02 — Independent runtimes, explicit health dimensions, durable truth

This design decision is proposed and awaits ratification.

Use an independently installed Python Monitor and an off-host standalone Go Deadman. No Spine imports, ledger reads, OpenClaw cron or model responses. Use a foreground monotonic loop and ordinary service supervision. Process liveness, semantic readiness, evidence quality, operational state and service/alert delivery capability are separate facts. Unknown evidence cannot imply healthy.

Use one local SQLite transaction for incident/transition/outbox state; publish immutable JSON generations and atomic latest selection. Deadman owns a different store. Native Go persistence implementation may use a reviewed SQLite driver; a standalone binary does not mean a no-dependency build. Driver choice is an implementation detail subject to the same crash tests, not authorization to install it now.

Alternatives: shared Spine environment/database, shell-only logic, distributed shared database, or Grafana/Prometheus as a required core. Rejected because they add failure coupling or initial complexity. Consequences: two small deployments, explicit source-adapter compatibility and no all-failures delivery guarantee. See H3/H4/H8 and L01–L04/L09.
