# D03 — Bounded retries and explicit overlap instead of exactly-once claims

This design decision is proposed and awaits ratification.

Monitor owns semantic incident notices; Deadman owns silence and delayed severe fallback. Reuse immutable logical keys across proven-safe retries, cap attempts, and freeze UNKNOWN outcomes. OpenClaw source exposes idempotency keys, but inspected source has a bounded dedupe mechanism and has not been qualified here for end-to-end crash/replay safety. Do not infer permanent provider deduplication.

A severe origin key may produce one primary handoff and one delayed fallback handoff per authorized route. Coalesce silence with known severe incidents; without correlation evidence, one separate silence notice is possible. Mark correlated fallback as uncertainty/escalation, not proof of non-delivery. Persist all slot/counter state across restarts. See L05/L06/L09 for exact caps and timing.

Alternatives: retry all timeouts (unbounded duplicate risk); forbid all retries (loses safe transient recovery); distributed leases depending on receiver availability (makes local alerting fragile); claim exactly-once from a gateway key (unsupported). Chosen compromise permits a bounded duplicate and possible loss after an ambiguous dispatch; operator visibility is mandatory.
