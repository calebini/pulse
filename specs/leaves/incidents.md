# L04 — Incident identity, lifecycle and verified recovery

Stable identifier: PULSE-L04; specification version: 0.1.0.

| Design link | Value |
|---|---|
| HLD origin | [HLD H5, H7](../HLD.md) |
| Owning component | Monitor |
| Dependencies | L02, L03 |
| Machine Contracts | MC02, MC03, MC06, MC07, MC13, MC14; [contract index](../../contracts/INDEX.md) |
| Interface Specifications | I06; [interface index](../interfaces/INDEX.md) |
| Conformance / acceptance | C09, C10, C11; [requirements](../conformance/INDEX.md) |
| Implementation order | 4; separate implementation authorization required |

Every acceptance reference is a planned implementation check unless the [execution plan](../../docs/implementation-plan.md) records actual evidence for an exact revision.

## Purpose, scope and origin

Own H5/H7's terminal incident/recovery state machine. Inputs: MC02/MC03, prior durable state and policy classes. Outputs: MC06 incidents, MC07 transitions, MC13 recovery evidence and notification intent. Non-goals: remediation, gateway sends or policy addresses. Dependencies: L02 classifications and L03 atomic state.

## Identity, requirements and invariants

**L04.1** MUST compute fingerprint `sha256:` plus lowercase SHA-256 of UTF-8 `pulse-fp-v1\n<host_id>\n<service_id>\n<condition_class>\n<scope_id>`. Inputs are bounded ASCII identifiers, no newline. Allowed classes: semantic, delivery, evidence, process, gateway, storage, observer, silence, integration. A scope ID is a stable configured route/check/service scope, not raw exception text. Severity/state/timestamps are excluded. Episode ID is a generated UUID persisted once when PENDING begins. Only one non-resolved episode per fingerprint may exist.

**L04.2** MUST use this transition table; each actual change increments incident revision once in the same transaction as its notifications.

| Current | Evidence | Next / action |
|---|---|---|
| absent | low-impact/uncertain condition | PENDING; persist first-seen, no send |
| PENDING | same condition at 2 consecutive cycles | OPEN; first notice |
| absent/PENDING | confirmed DOWN or UNAVAILABLE | OPEN immediately; critical notice |
| PENDING | fresh condition clears | RESOLVED silently (no recipients) |
| OPEN | same severity/evidence | OPEN; no notice except eligible escalation slot |
| OPEN | higher severity or newly affected authorized route | OPEN; one escalation/route intent |
| OPEN | first complete satisfactory sample | RECOVERING; retain severity and recipients |
| RECOVERING | any failing/unknown required evidence | OPEN; no fresh first-notice budget; severity escalation only if needed |
| RECOVERING | recovery criteria complete | RESOLVED. Persist the new MC07 revision and MC13 evidence together. Use this transition to identify each eligible resolution notice under L05.3. |
| RESOLVED | same condition within 300 seconds | reopen same episode; retain counters, record RELAPSE |
| RESOLVED | condition after 300 seconds | new episode with same fingerprint; retain destination rate limits |

Relapse within the 300-second window retains the episode ID, previous transitions, delivered and uncertain route histories, and existing attempt and rate budgets. A later verified recovery in that episode creates a new MC07 RESOLVED transition with its own revision and MC13 evidence. Replaying an already committed recovery uses the recorded transition.

When Monitor commits RELAPSE, the same I06 transaction MUST cancel any QUEUED or RETRY_WAIT primary RESOLVED intent for the superseded transition. Retain its slot, key, evidence and consumed budgets. L06.1 governs attempts already claimed.

Restart cannot supply successful evidence. Acknowledgement is an optional annotation; it never closes, resolves or suppresses critical routing by itself. No public mutation CLI is required in v1; authorized suppression is governed by L05/L10 configuration.

**L04.3** MUST require at least three distinct progressing successful source cycles spanning at least 60 monotonic seconds, with all intervening required observations satisfactory; affected service routes must be AVAILABLE and required readiness READY. Require current liveness ALIVE when process was implicated. No missing/invalid/future sample, reset cycle ID or unresolved clock uncertainty can satisfy recovery. The exact MC13 snapshot/result references and duration are durable. During RECOVERING the previous severity remains until resolution; no message may say recovered early.

For a service delivery incident persist the affected route IDs, their qualified stage bindings and the evaluation's admitted MC14 revision with the transition. A service-wide failure affects every route in that service's inventory. A route still requires positive evidence for all three stages to recover. A missing row, PARTIAL or UNKNOWN route, or a removed route cannot satisfy MC13. An authorized change to an affected binding can establish a new baseline on the same service route, using a new full recovery window with the required progressing source cycles and fresh, satisfactory route observations throughout. Never use pre-change evidence for a changed binding. Keep an unresolved removed route and its episode history visible. A future verified recovery requires that scope to be observed again. For service-wide incidents, verify both the originally affected routes and all currently required routes before resolution. Policy edits, successful Pulse sends and administrative scope changes cannot clear the episode.

For standalone service recovery, the progressing-source set comprises every distinct qualified stage binding needed for the routes being verified and every required producer source supplying semantic readiness. A single qualified binding covering several stages of one route appears once. Required process, clock and other non-producer checks remain satisfactory-observation gates; they cannot substitute for producer progress. Persist this set and its route/stage associations with the recovery baseline. Any change to the set or one of its bindings restarts the full window.

Count coordinated witnesses, not pooled producer IDs. The first complete satisfactory evaluation with qualified successful tokens for every source is witness 1. Witness 2 is the first subsequent satisfactory evaluation at which every source has advanced beyond its witness-1 token under L01. Witness 3 is the first satisfactory evaluation at least the configured recovery window after witness 1, and at least 60 monotonic seconds later, at which every source has advanced beyond its witness-2 token. Independently timed advances are allowed; each witness must still contain fresh evidence for every source. An unchanged-but-fresh source can keep observations satisfactory but cannot advance a witness. Any failing/unknown required observation or source reset invalidates the window. Restart preserves the witnesses, source identities and high-water evidence; if continuity or elapsed time cannot be reconstructed safely, begin a new full window without counting restart as progress.

For this standalone window, MC13 `snapshot_refs` contains the three witness snapshots in order and `successful_samples` is 3. Each snapshot's MC01 references and retained configuration identify every source's successful token and route/stage association. MC13 `source_cycle_ids` is the distinct union of those tokens, ordered by witness then check ID, with duplicates omitted; its length is never the recovery count. At most 32 distinct checks across three witnesses require at most 96 entries. Retain intervening observation evidence with the window so uninterrupted success is auditable. Missing association, unqualified progress or an unrepresentable witness set prevents verification rather than weakening the requirement.

**L04.4** MUST record recipients from ACCEPTED/CONFIRMED receipts separately from UNKNOWN attempts. Resolution targets the accepted/confirmed union intersected with current authorization; a possibly-received route with UNKNOWN history may get a clearly scoped current-status notice, tracked separately, never a claim it received the earlier alert. Unsent open notices are cancelled at resolution; an in-flight/UNKNOWN old notice cannot be recalled and is recorded as a late-delivery risk.

For a primary RESOLVED notice, Monitor MUST use the I06 receipt join to identify the reached binding. Follow the accepted or confirmed MC11 receipt to its MC10 attempt and MC09 intent for the episode. Use the attempt's retained MC15 dispatch policy and L06.4 to match the route ID, audience, primary profile, channel and destination digest against the current approval. A reused route ID or an ambiguous attempt-to-binding match cannot establish a recipient. A policy reissue may authorize the same binding.

For each L04.1 fingerprint, Monitor retains the ID of the last episode created, in durable transaction order. Creating a new episode in PENDING or directly in OPEN records that ID and cancels all QUEUED or RETRY_WAIT primary RESOLVED intents for earlier episodes of that fingerprint in the same I06 transaction. Preserve the old keys, receipts and consumed budgets. Resolving or pruning the successor must never make a predecessor current again. Retain the ordering evidence for as long as an earlier intent or receipt can still be processed. If the store cannot establish the latest episode after a restart or migration, withhold the affected all-clear and expose the reason locally.

Creating a primary RESOLVED intent requires both the latest episode ID for the fingerprint and that episode's current verified RESOLVED revision. Check both in the transaction that enqueues the intent, including when a late receipt newly establishes a recipient. Record a superseded episode's late receipt against its original episode and binding without creating a resolution or transferring recipient eligibility to its successor.

A newly qualifying primary ACCEPTED/CONFIRMED receipt for any incident notice that establishes resolution-recipient eligibility MUST reconcile that eligibility in the same transaction that records the receipt and recipient history. This includes OPEN, ESCALATE, UPDATE, RECOVERING and CURRENT_STATUS; RESOLVED receipts update delivery history without recursively triggering reconciliation. If the episode passes both checks above and has committed MC13 verification, evaluate resolution routing against that current RESOLVED transition, using its existing L05.3 slot/key, exact reached binding, current authorization and remaining budgets. Do not create another incident transition or reset an existing intent, expiry or attempt count. The resolution eligibility deadline is the owning transition's commit time plus the L06.3 RESOLVED TTL; late reconciliation cannot extend it. Before that deadline, an eligible route without an intent can receive the one ordinary RESOLVED intent; an existing key remains authoritative and cannot be rebound or replayed. Record blocked, suppressed, expired or conflicting selection locally. CURRENT_STATUS remains independently limited to its one slot.

Serialize receipt reconciliation with resolution, same-episode relapse and same-fingerprint successor creation through I06/I07. A receipt committed before recovery is included by the recovery transaction; one committed after recovery performs the reconciliation above. If relapse commits first, update recipient history without creating a notice for the superseded recovery. If reconciliation commits first, relapse cancels its pending resolution under L04.2; a claimed attempt follows L06.1 late-delivery handling. Receipt replay is idempotent, and a later verified recovery uses its own transition and the recipient history of its own episode.

## Lifecycle, retries and persistence

L03 owns transaction retries and revision compare-and-swap; stale revisions must fail without re-emitting transitions. The engine is pure over inputs and transaction state; no IO timeouts or transport retries. Across restart keep episode IDs, pending elapsed budget and recipient/slot history. If elapsed time cannot safely be reconstructed, hold RECOVERING and start a new evidence window; never resolve from wall-clock age alone.

## Security, privacy and observability

Reason codes and opaque evidence refs only. Family rendering receives severity, safe service label, impact class, episode correlation and verified status; never evidence paths or raw JSON. Emit transition counters, pending/open ages, relapse and failed recovery reasons. An unknown condition class is incompatible, not a new arbitrary fingerprint family.

## Acceptance, scenarios and compatibility

C09 verifies every table edge, duplicates, stale revisions and sustained unchanged polling. C10 verifies restart/stale/clock-shift cannot resolve and relapses retain budgets. C11 verifies routing return history and revoked routes. Contract fields are in MC06/MC07/MC13; unknown revisions/enums reject. Recommended defaults are the stated 2-cycle debounce, 60-second recovery and 300-second relapse window, awaiting package ratification rather than additional architecture.
