# D01 — Independent observation and read-only presentation

This design decision is proposed and awaits ratification.

Monitor owns health evaluation and publishes timestamped observations with an atomic latest selection. Its local store holds incident and delivery-attempt records. Monitor runs independently of Spine and OpenClaw so an outage in either service can still be observed while Monitor and its host are available.

An optional private dashboard can read published artifacts. An optional 15-minute healthy-status message defaults to disabled and requires a separately approved presentation route and budget. Sampling, incident notification and paired machine heartbeats follow their own rules.

The [HLD](../HLD.md) and its leaves define behavior. The [contracts](../../contracts/INDEX.md) define record shapes. The [implementation plan](../../docs/implementation-plan.md) records execution, review and approval status. The [roadmap](../../docs/roadmap.md) records future work. [D05](0005-monitor-first.md) defines deployment order.
