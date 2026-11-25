# Evaluation interfaces

## Shared boundary rules

All sections below inherit these requirements unless a more restrictive rule is stated. Receive one bounded request, reject duplicate JSON keys, unsupported versions, unknown enums/fields and malformed shape before side effects. JSON request/response shape is the referenced MC schema; leaf text owns cross-record/state semantics. Error taxonomy: INVALID, INCOMPATIBLE, UNAUTHORIZED, TIMEOUT, UNAVAILABLE, CONFLICT, STORAGE_FAILURE, UNKNOWN_OUTCOME. An error never means healthy. Calls carry correlation/provenance; record duration, profile/version and reason code without raw payload/secrets. Local boundaries authenticate through process identity and private OS permissions; no fabricated network auth field is required. External send boundaries additionally reauthorize the exact route binding immediately before dispatch.

Per-component singleton ownership and SQLite single-writer transactions serialize persistent mutations. Pure-function boundaries have no locks, persistence or retries of their own. No ordering is assumed across different hosts/providers; same incident revisions and route queue ordering are explicit. Unknown send outcome is terminal for automatic replay under L06. Native external protocols retain their real shape and use a versioned Pulse adapter profile, not invented upstream fields. No boundary may invoke an LLM, agent loop, Spine ledger, scheduler or timezone resolver. Every timeout includes bounded cleanup; no child may keep sending after local cancellation without the outcome being marked uncertain.

<a id="i03"></a>

## I03 — Probe implementation to runner

Stable identifier: PULSE-I03; interface version 1.0.0. Producer: Allowlisted probe implementation. Consumer: L01 runner. Owning side: Runner owns deadlines/admission. Derived leaf: L01. Contracts: MC01.

| Boundary property | Behavior |
|---|---|
| Protocol / invocation | In-process `run(context)` or configured fixed argv adapter; no public network port. Context supplies check/host/service IDs, immutable config slice and monotonic deadline. |
| Request / response | Typed private context with deadline; exactly one MC01 result. A future plugin wire protocol is out of scope. MC01 is the stable output agreement. |
| Authentication / authorization | Only bundled/explicitly admitted read-only probe profiles; no arbitrary executable from untrusted JSON. The host.clock profile reads kernel synchronization status without setting time and compares wall/monotonic clocks; native syscall has no JSON input contract and no IANA dependency. |
| Timeout / retries | Per-probe 2 seconds; runner synthesizes TIMEOUT or UNKNOWN result if no valid return. No nested retries. |
| Idempotency / ordering / concurrency / locking | Read-only probing except owned artifact-integrity readback. Up to four concurrent probes; runner sorts results by check ID and rejects duplicate check IDs. Pure probes have no shared mutable state. |
| Version / compatibility | Result exact version 1.0.0; private call signature versioned with Monitor build, no fictitious external importable library during this spec task. |
| Errors / exits | Exception→safe UNKNOWN reason; subprocess exit is evidence, not semantic success. Unknown result enum rejects. |
| Degraded / unavailable | One failed probe does not prevent remaining results or cycle completion; unkillable work fails cycle and stops progress heartbeat. |
| Observability / security / privacy | Bound memory/output; no raw error strings. Safe duration/reason/result counters only. |

Acceptance: C02, C03 in [conformance](../conformance/INDEX.md).

<a id="i04"></a>

## I04 — Probe runner to health aggregator

Stable identifier: PULSE-I04; interface version 2.0.0. Producer: L01 runner. Consumer: L02 pure aggregator. Owning side: Aggregator owns classification. Derived leaf: L02. Contracts: MC14 service inventory, MC15 alert policy and MC01 inputs → MC02/MC03.

| Boundary property | Behavior |
|---|---|
| Protocol / invocation | Single in-process `evaluate(results, config_snapshot, previous_context, clock_context)`; no path/port. |
| Request / response | The immutable cycle snapshot supplies MC14 service routes and MC15 primary alert bindings. The runner supplies scoped MC01 results, including timeouts. Return one MC02, one service MC03 and an alert MC03 only for a nonempty alert inventory under L02.4. Previous recovery context is explicit. |
| Authentication / authorization | Validate each MC01 against its captured host, service, check and admitted source profile. L02.3 joins evidence to the declared stage mapping. A producer row or Pulse recipient binding cannot add a service route. |
| Timeout / retries | Remaining 4-second cycle budget; no retries. Failure means no committed progress. |
| Idempotency / ordering / concurrency / locking | Same admitted inputs/previous context produce same dimensions/reasons. Stable check ordering; no internal IO or locks. One evaluation sequence committed per cycle. |
| Version / compatibility | MC01–MC03 use 1.0.0. Admit MC14 3.0.0 and MC15 2.0.0 before evaluation. A rejected reload keeps the previous valid snapshot. Incompatible source data produces a scoped coverage gap. |
| Errors / exits | INVALID/INCOMPATIBLE input or missing required result→explicit uncertainty, no OS exit code. |
| Degraded / unavailable | L02 precedence and H4 matrix; known DOWN retained through uncertainty; delivery can remain AVAILABLE under DEGRADED. |
| Observability / security / privacy | Trace required-check coverage and reason codes; no raw messages. Pure classification cannot send or read a ledger. |

Acceptance: C04–C06, C19 in [conformance](../conformance/INDEX.md).
