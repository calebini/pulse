# L02 — Health aggregation and delivery capability

Stable identifier: PULSE-L02; specification version: 0.2.0.

| Design link | Value |
|---|---|
| HLD origin | [HLD H4, H9](../HLD.md) |
| Owning component | Monitor |
| Dependencies | L01, L10 |
| Machine Contracts | MC01–MC03, MC14, MC15; [contract index](../../contracts/INDEX.md) |
| Interface Specifications | I04; [interface index](../interfaces/INDEX.md) |
| Conformance / acceptance | C04, C05, C06, C19, C25; [requirements](../conformance/INDEX.md) |
| Implementation order | 2; separate implementation authorization required |

Every acceptance reference is a planned implementation check unless the [execution plan](../../docs/implementation-plan.md) records actual evidence for an exact revision.

## Purpose, scope and origin

H4's pure aggregation unit separates producer truth from observer interpretation. Non-goals: probe execution, transport or incident routing. Inputs are the complete bounded MC01 set and configured critical capability routes; outputs are MC02 health and MC03 route assessments. No IO or retries inside aggregation.

## Requirements and invariants

**L02.1** MUST preserve producer state/readiness as evidence and compute observer operational state separately. Operational classification, in precedence order: (1) evidenced fatal producer DOWN or confirmed critical process death ⇒ DOWN immediately; (2) already-open critical impairment remains at its prior severity while evidence is missing; (3) first fully satisfactory sample after an incident ⇒ RECOVERING until L04 evidence completes; (4) any required UNKNOWN, STALE, INVALID, INCOMPATIBLE, NOT_READY, restart storm, or fresh producer DEGRADED ⇒ DEGRADED; (5) all required fresh success and readiness READY ⇒ UP. A liveness ALIVE result cannot override semantic DOWN/NOT_READY. State retention is supplied as an explicit previous-state input, not hidden mutable state.

**L02.2** MUST compute freshness on receipt using producer timestamp and a trusted wall-clock check, then age within the same boot using monotonic elapsed time. MC17 permitted maximum age is `min(max_health_age_ms, 30000)` with a required positive producer age; source age over that limit is STALE. More than 2 seconds in the future or wall/monotonic divergence over 2 seconds makes source freshness UNKNOWN until two fresh progressing samples re-baseline source age. That re-baseline alone does not restore authorization-clock trust: after a detected wall jump, L10 requires the read-only kernel clock synchronization status and stable wall/monotonic samples to restore clock trust before expiry-based dispatch resumes. Re-read identical bytes never refreshes age. Missing successful cycle IDs do not become fabricated success. Clock uncertainty prevents recovery.

**L02.3** MUST enumerate the current service's MC14 `service_routes` before examining producer evidence. Emit one MC03 `subject=service` route row for each required route in route ID order. Join each non-null stage binding to one admitted MC01 for the same cycle configuration, host, service and check ID, scoped by its qualified I01 profile. A null stage, missing observation, timeout, stale source, invalid scope or unsupported evidence yields UNKNOWN for that stage. Unlisted routes never enter the calculation. Evaluate the following route rules in order.

| Evidence for a service route | Route capability |
|---|---|
| Fresh evidence establishes fatal loss of the monitored service's scheduler, or establishes a hard failure that blocks the whole route at a necessary stage | UNAVAILABLE. A service-wide scheduling failure applies to every route of that service, including uninstrumented ones. |
| All three stages have fresh positive evidence establishing capability across the whole configured route | AVAILABLE |
| An admitted producer explicitly establishes both a working and an impaired subset on the end-to-end route, with a qualified non-null binding at each necessary stage covering the same working subset | PARTIAL |
| All other cases, including three null stage bindings or just one working stage | UNKNOWN |

Use the source assessment or completion time and the qualified profile's evidence-age bound under L02.2. Re-reading identical bytes cannot renew evidence. A scoped producer MC03 PARTIAL row from a profile qualified for end-to-end subsets can supply the third rule. Combining independent stage fractions without evidence of the same working subset cannot. Record the reason for each row and attach only references to evidence actually used. A gap can have empty route evidence references. MC02 probe references retain the actual bound-check results, including timeouts or missing evidence. The configuration digest identifies the stage mapping used to explain the gap. Keep conflicting observations visible and refuse a positive claim without coherent evidence.

Aggregate over the emitted rows. All AVAILABLE gives AVAILABLE. All UNAVAILABLE gives UNAVAILABLE. Any PARTIAL, or at least one AVAILABLE with at least one other non-AVAILABLE route, gives PARTIAL. The remaining combinations give UNKNOWN, including UNAVAILABLE with UNKNOWN. An empty inventory gives UNKNOWN for an unconfigured assessment subject. MC14 admission requires a nonempty service inventory. A scheduler failure supplies no evidence about Pulse alert routes.

The required probe set is scoped to the active L10.6 profile. Exclude the disabled ACK probe from completeness, service readiness, aggregate capability, incident and recovery calculations. Keep any unrelated missing producer evidence UNKNOWN.

**L02.4** MUST produce separate `service_delivery` and `alert_delivery`. DEGRADED + AVAILABLE remains meaningful; DEGRADED + PARTIAL/UNAVAILABLE is impact-bearing. An absence of send attempts is not a provider failure and successful Pulse sends do not prove Spine notifications work. Unknown optional activity probes do not degrade critical service health unless policy explicitly marks them required.

For Monitor alert delivery, enumerate the enabled routes with a primary binding in the admitted MC15 policy separately. Use only scoped Pulse transport evidence and current binding/authorization for those routes. Apply the same aggregate rule to their rows. When that inventory is nonempty, emit a distinct MC03 with `subject=alert`, including UNKNOWN rows for missing evidence. If no enabled primary route exists, set MC02 `alert_delivery=UNKNOWN`, record `ALERT_ROUTE_INVENTORY_ABSENT` in `reason_codes` and omit the alert MC03. The mandatory service assessment still publishes. A configured primary route with no current usable transport evidence stays UNKNOWN unless a known hard blocker establishes UNAVAILABLE. Monitor assesses only its own primary path in either heartbeat profile.

## State, lifecycle and failure behavior

The pure function accepts previous incident/recovery context and a single cycle's observations; returns one deterministic snapshot with ordered reason codes and references. At startup lacking evidence: DEGRADED, readiness UNKNOWN, capability UNKNOWN. DOWN is never promoted directly to UP following restart. TIMEOUT, schema rejection and stale sources become uncertainty; retain causal known failures until positive recovery evidence. Ties use stable check ID ordering. The function has no retry/persistence owner; L01 owns future sampling, L03 persists outputs, L04 owns recovery state. Aggregation must complete within the remaining cycle budget; failure to complete prevents progress heartbeats.

## Security, privacy and observability

Accept only admitted MC01 objects. Raw exceptions, paths and provider addresses are not aggregation keys. Observability includes dimension/quality counts, critical gap IDs and freshness ages, not private payloads. Snapshot provenance records producer adapters/config hash and observation versus inference.

## Acceptance, scenarios and compatibility

C05 tests all 16 operational/capability table cells and empty/mixed/unknown route sets. C06 tests UNKNOWN does not become AVAILABLE, DEGRADED can be delivery-unaffected, fatal semantic failure wins over active process, and successful alert receipt cannot recover service capability. C04/C19 test stale/future/replayed evidence and clock shifts. Unknown enum/version is rejected by C01 first. The observed Spine source does not assert positive route capability. L02.3 keeps that scope UNKNOWN until a qualified producer supplies sufficient evidence. This limits factual certainty, not deterministic classification architecture.
