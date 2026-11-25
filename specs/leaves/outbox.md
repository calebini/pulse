# L06 — Notification outbox, attempts and receipts

Stable identifier: PULSE-L06; specification version: 0.1.0.

| Design link | Value |
|---|---|
| HLD origin | [HLD H6, H8](../HLD.md) |
| Owning component | Monitor and independent Deadman stores |
| Dependencies | L03, L05 |
| Machine Contracts | MC09–MC11, MC18; [contract index](../../contracts/INDEX.md) |
| Interface Specifications | I07, I08, I11; [interface index](../interfaces/INDEX.md) |
| Conformance / acceptance | C08, C14, C15, C16; [requirements](../conformance/INDEX.md) |
| Implementation order | 6; separate implementation authorization required |

Every acceptance reference is a planned implementation check unless the [execution plan](../../docs/implementation-plan.md) records actual evidence for an exact revision.

## Purpose, scope and origin

Own H6's delivery state machine; reuse the same semantics in independent stores. Inputs: authorized MC08 decisions and immutable redacted MC09 notifications. Outputs: MC10 attempts, MC11 receipts and recipient history. Dependencies: durable local store and versioned adapters. Non-goals: an exactly-once promise, endless retries, mutating provider state except the authorized send.

## Requirements and invariants

**L06.1** MUST use `QUEUED → IN_FLIGHT → ACCEPTED | CONFIRMED | RETRY_WAIT | UNKNOWN | FAILED | CANCELLED | EXPIRED`. ACCEPTED means a real provider acceptance identifier, not human receipt; CONFIRMED requires separately qualified delivery acknowledgement. QUEUED/RETRY_WAIT may be CANCELLED on revocation/resolution and EXPIRED on notification expiry. One worker per component claims at most one attempt per route at a time; route ordering follows incident revision and notification priority. No later UPDATE precedes its unsent OPEN unless OPEN is explicitly superseded by a current-status notice before either is dispatched.

Before every primary RESOLVED attempt, including a safe retry, Monitor MUST compare the intent's episode ID with the last episode created for its fingerprint and its slot with the owning episode's current verified RESOLVED revision. Check both in the transaction that moves the intent to IN_FLIGHT, serialized with relapse and successor creation. If superseded, cancel the pending intent without sending. If the claim commits first, retain that attempt as a possible late delivery. Record a matching late receipt under L06.2 without changing the incident state. Preserve UNKNOWN without replay. A late SAFE_RETRY result cannot authorize another attempt for the superseded transition.

**L06.2** MUST transactionally persist attempt ordinal, request digest, authorization hash and IN_FLIGHT before invoking adapter. Unique `(notification_id, ordinal)` and logical notification key survive restart. On crash with IN_FLIGHT and no trustworthy receipt, classify UNKNOWN; do not requeue. An accepted/confirmed receipt matching key, payload digest and route completes the row idempotently. Contradictory duplicate receipts create a diagnostic incident; they never produce a second send.

**L06.3** MUST allow at most three total attempts per logical key, backoffs 10 then 30 seconds, no hidden adapter retries. Retry only `SAFE_RETRY`, meaning proven no provider handoff occurred or independently qualified durable idempotency covers the exact retry. A generic provider 5xx, connection reset after write, timeout, invalid response or killed sender is UNKNOWN, not safe. Without provider proof, only local pre-dispatch/unconnected failures qualify. Use deterministic bounded jitter derived from key (0–2 seconds), monotonic deadlines and persisted attempt count. Retry-After greater than remaining TTL expires the row rather than stretching it indefinitely. Default notification TTL is 15 minutes for OPEN/ESCALATE/FALLBACK/RESOLVED and 5 minutes for UPDATE/RECOVERING/CURRENT_STATUS; persistent impairment later uses a new policy UPDATE slot, never a reset OPEN.

**L06.4** MUST bound outstanding rows to 10,000 and 64 MiB. At saturation, coalesce undispatched UPDATEs first; retain active critical, UNKNOWN and dedupe records. If required intent cannot be durably recorded, raise storage failure and stop fresh healthy heartbeat progress; no ad hoc unaudited emergency send. Retain the policy snapshot needed to compare its exact destination digest, provider/profile and audience against the current approval. A current revision may reauthorize the same binding. A changed binding cancels pending work for the old binding and preserves any in-flight outcome or delivery uncertainty against that binding. L05 alone may select a fresh CURRENT_STATUS for the replacement while slot 0 is unused. Once that intent exists, its binding is fixed and its slot remains consumed. Reauthorize before every attempt; do not send to revoked/expired binding even if the queued policy was once valid.

## Lifecycle, degraded behavior, timeouts and persistence

Dispatch deadline is 10 seconds, including process/network handshake; no subprocess continues after cancellation. Timed-out dispatch might still complete remotely; retain UNKNOWN and report that uncertainty. On shutdown finish bounded current attempt or mark unknown; future retry eligibility is conservatively reconstructed after reboot and cannot release a burst. Down transport does not block probes/incident commits. L03 transactions own queue state; L09 owns an independent queue with the same finite budgets. One logical notification can cause at most one handoff absent a separately qualified idempotent retry; max three dispatch invocations is the unconditional local cap. Provider-internal fanout/retries need qualification and cannot be claimed controlled by Pulse.

## Security, privacy and observability

MC09 retains only rendered privacy-safe text and digest, logical route aliases, policy approval/hash and correlation; credentials resolve inside the adapter. Audit attempt durations and reason codes, accepted versus confirmed versus ambiguous counts, queue age and dead-letter rows. Raw stdout/stderr is parsed in memory with bounded size then discarded/redacted; do not persist tokens or private payloads.

## Acceptance, scenarios and compatibility

C08/C15/C16 cover pre-send crash, post-send lost acknowledgement, gateway restart, timeout, duplicate receipts, revoked routes, finite retries, queue saturation and persisted counters. C14 verifies fallback overlap bound. Transport changes require a new qualified adapter profile under I15; do not infer idempotency from a key's existence. Unknown result enums are UNKNOWN/contract error, not ACCEPTED. No unresolved retry architecture; provider-specific safe-retry evidence is a qualification gate.
