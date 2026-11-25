# L05 — Allowlisted routing, escalation and suppression

Stable identifier: PULSE-L05; specification version: 0.1.0.

| Design link | Value |
|---|---|
| HLD origin | [HLD H4, H6](../HLD.md) |
| Owning component | Monitor and Deadman policy engines |
| Dependencies | L04, L10 |
| Machine Contracts | MC08, MC15; [contract index](../../contracts/INDEX.md) |
| Interface Specifications | I07, I13; [interface index](../interfaces/INDEX.md) |
| Conformance / acceptance | C12, C13, C14; [requirements](../conformance/INDEX.md) |
| Implementation order | 5; separate implementation authorization required |

Every acceptance reference is a planned implementation check unless the [execution plan](../../docs/implementation-plan.md) records actual evidence for an exact revision.

## Purpose, scope and origin

Own H4/H6's policy mechanism, independent of transport. Inputs: transition, dimensions, affected scopes, current MC15 policy and durable notification history. Outputs: MC08 routing decision and one immutable logical intent per selected route/slot. Non-goals: arbitrary destinations, address discovery, content generation by an LLM or provider-specific retry.

## Requirements and routing model

**L05.1** MUST map dimensions using H4 and these classes: `LOW` (delivery-unaffected degradation), `IMPACT` (PARTIAL), `CRITICAL` (DOWN or UNAVAILABLE), `UNCERTAIN` (critical evidence UNKNOWN), `RECOVERY`. `LOW` selects the operator audience only. `IMPACT` and `CRITICAL` select both operator and family audiences. `UNCERTAIN` selects the operator audience immediately after debounce and adds the family audience after 120 continuous seconds of unknown critical capability. Recovery uses L04 recipient history. The escalated uncertainty message MUST say delivery cannot be verified, not that delivery is down. Per-route receipt failures alter alert capability, not service capability.

**L05.2** MUST select entries from MC15 `routes` whose `audience` matches an eligible L05.1 audience. For recovery, L04 recipient history also limits eligible route IDs. Use each entry's configured `route_id`. A route is eligible for dispatch only when enabled, its `allowed_classes` includes the event class, and its current approval covers the audience and exact provider binding for the dispatching transport. Check approval reference, approver and validity times. Record `ROUTE_BLOCKED` and expose the coverage gap if a required audience has no eligible route or a required binding is missing, expired or revoked. A newly approved binding may receive a fresh CURRENT_STATUS notice for an eligible incident if the L05.3 slot is unused. Earlier notices and their recipient history stay with their original bindings. Recheck the policy hash and authorization at dispatch. Revocation cancels queued deliveries and future resolutions to that binding.

**L05.3** MUST persist logical notification keys: `sha256:` of `pulse-notify-v1\n<episode_id>\n<route_id>\n<kind>\n<slot>`. Kinds OPEN, ESCALATE, UPDATE, RECOVERING, RESOLVED, CURRENT_STATUS, FALLBACK. OPEN slot=0; ESCALATE slot is the newly reached severity rank (IMPACT=2, CRITICAL=3, sustained UNCERTAIN=2); UPDATE slots are monotonically persisted counters. FALLBACK slots are a monotonically assigned durable ordinal for each newly seen origin_notification_key within the episode/route; reuse that ordinal for the same origin key forever within retained history. For RESOLVED, use the committed MC07 revision of the transition into RESOLVED as the slot. Render that positive integer in ordinary base-10 digits without leading zeros when deriving the notification key. Reuse this revision on replay, retry and restart. A subsequent verified recovery after a same-episode relapse uses its own transition revision. Existing recipient authorizations, per-route rate limits and counters still govern dispatch. One RECOVERING operational notice per episode is optional and disabled by default. Payloads are immutable once dispatched; same key cannot represent new text or addresses.

CURRENT_STATUS has one optional slot, 0, per episode and logical route ID. When policy selects a status notice under L05.2 or L04.4, check current authorization and the L05.4 budgets and commit the unique intent with its original binding in the L03 transaction. Committing the intent consumes the slot even if delivery later fails, expires, or is cancelled. Rebinding, policy renewal, reload, restart and same-episode relapse preserve the key and consumed budgets. A proven-safe retry uses the original intent and binding under L06. A later eligible OPEN, ESCALATE, UPDATE or RESOLVED follows its own selection and recipient rules.

**L05.4** MUST default persistent updates to at most once per 6 hours for operator routes and once per 24 hours for family routes, only while actionable impairment persists. Across episodes, each operator destination allows at most 6 notices per 10 minutes and each family destination allows 3. Each limit reserves one slot for a critical first notice or verified resolution. Suppressed noncritical notices coalesce into one latest-status candidate. If a route is saturated, defer/coalesce within its remaining slots and expose suppression locally; never bypass the cap through a new episode. Critical first notices take precedence over pending low-priority updates, not over the absolute cap. Delay/drop has a recorded reason and is visible to operators.

**L05.5** MUST allow only explicit time-bounded suppression by host/service/condition scope, approval reference and expiry (maximum 24 hours). It suppresses routine low-impact updates only by default; critical/silence incidents remain eligible unless the policy explicitly authorizes suppressing those exact classes. Suppression never changes health, pulse production or local incident evidence. Expiry/restart cannot refill counters. Optional 15-minute healthy-status messages default to disabled and require a dedicated, separately approved presentation route and budget.

## State, lifecycle, timeouts and retries

Pure policy evaluation runs within the cycle budget; no external lookup or retry. L03 persists route decisions, token windows and suppression use with incident state. Re-evaluate at transition/escalation-slot eligibility and on approved policy revision; never generate a new slot each poll. After boot with uncertain elapsed time, retain counts and delay noncritical refill for a full window. Hard revocations are immediate at next dispatch authorization check. Degraded config reload retains the last valid policy; cold invalid policy blocks sends per L10.

## Security, privacy and observability

Family templates use a bounded safe service/impact vocabulary, UTC timestamp, short correlation and an action such as “Please check reminders manually.” No schedule, private body, secret, internal path or diagnostic JSON. Operator templates may include reason codes and opaque references. Both templates exclude secrets and message bodies. Log selected/denied routes, policy hash, suppression reasons and next eligibility; never log raw destination addresses. Exact templates are in the interface specification, not arbitrary strings from source evidence.

## Acceptance, scenarios and compatibility

C12 tests all dimension classes and approved-route intersection, including missing/expired/revoked authorization. C13 proves family low-noise and finite persisted budgets under flapping and restart. C14 proves Monitor/Deadman origin-key coalescing. Family timing is a proposed policy default; usefulness trials remain planned. Machine policy is MC15 and shape/version changes follow L10. No unknown event class obtains a route by fallback-to-default behavior.
