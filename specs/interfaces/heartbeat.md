# Heartbeat and Deadman interfaces

I09 is active only in the paired Monitor profile. Standalone acceptance under C25 verifies that no heartbeat work crosses this interface. I10 belongs to the deferred Deadman deployment.

## Shared boundary rules

All sections below inherit these requirements unless a more restrictive rule is stated. Receive one bounded request, reject duplicate JSON keys, unsupported versions, unknown enums/fields and malformed shape before side effects. JSON request/response shape is the referenced MC schema; leaf text owns cross-record/state semantics. Error taxonomy: INVALID, INCOMPATIBLE, UNAUTHORIZED, TIMEOUT, UNAVAILABLE, CONFLICT, STORAGE_FAILURE, UNKNOWN_OUTCOME. An error never means healthy. Calls carry correlation/provenance; record duration, profile/version and reason code without raw payload/secrets. Local boundaries authenticate through process identity and private OS permissions; no fabricated network auth field is required. External send boundaries additionally reauthorize the exact route binding immediately before dispatch.

Per-component singleton ownership and SQLite single-writer transactions serialize persistent mutations. Pure-function boundaries have no locks, persistence or retries of their own. No ordering is assumed across different hosts/providers; same incident revisions and route queue ordering are explicit. Unknown send outcome is terminal for automatic replay under L06. Native external protocols retain their real shape and use a versioned Pulse adapter profile, not invented upstream fields. No boundary may invoke an LLM, agent loop, Spine ledger, scheduler or timezone resolver. Every timeout includes bounded cleanup; no child may keep sending after local cancellation without the outcome being marked uncertain.

<a id="i09"></a>

## I09 — Monitor heartbeat client to off-host receiver

Stable identifier: PULSE-I09; interface version 1.0.0. Producer: L08 Monitor client. Consumer: L08/L09 Deadman receiver. Owning side: Receiver owns admission and durable freshness. Derived leaf: L08. Contracts: MC05 → MC16.

| Boundary property | Behavior |
|---|---|
| Protocol / path / port | HTTPS POST `/v1/heartbeats`, default 443; Content-Type application/json, no redirects. Deployment may terminate TLS in a separately supervised proxy on Deadman host; cert trust/profile must qualify. |
| Request / response | ≤32 KiB MC05; 200 ≤16 KiB MC16 authenticated ACK after durable admission. ACK binds exact canonical full request digest. No command channel. |
| Authentication / authorization | TLS + per-host HMAC and enrolled key/host/boot replay fence; signature rules L08. Authentication precedes state change; rate-limits before expensive parsing. |
| Timeout / retry | 5-second call; at most one same-byte retry after 5 seconds before next fresh pulse. Exact duplicate gets same ack without freshness renewal. |
| Idempotency / order / concurrency / locking | Host/boot/sequence + exact body digest; conflicting same-sequence rejects. Serialize one host admission transaction; lower/retired sequence rejects. Accept gaps; concurrent requests cannot race high-water. |
| Version / compatibility | Exact 1.0.0 initially. Unsupported version HTTP 422 and no freshness extension; no silent downgrade. I15 governs future overlap. |
| Errors / exits | 400 malformed, 401 auth/key, 403 unenrolled host, 409 replay/conflict/retired boot, 413 too large, 422 incompatible/semantic invalid, 429 rate limit, 503 durable store unavailable. Error body limited to safe code + correlation; never echoed request; no signed success ack on failure. |
| Degraded / unavailable | Authenticated degraded pulse preserves continuity but triggers semantic/fallback rules. Old progress/auth-failed data cannot reset silence. Lost ack is a Monitor coverage warning, not proof Deadman missed pulse. |
| Observability / security / privacy | Counts, sequence age and safe reason only; no raw body/key/address logs. Received-time monotonic clock owns silence. |

Acceptance: C01, C17–C19, C21 in [conformance](../conformance/INDEX.md).

<a id="i10"></a>

## I10 — Admitted Monitor progress to Deadman evaluator

Stable identifier: PULSE-I10; interface version 1.0.0. Producer: L08 receiver durable admission. Consumer: L09 silence/fallback evaluator. Owning side: Deadman. Derived leaf: L09. Contracts: MC05 admitted summary → MC12.

| Boundary property | Behavior |
|---|---|
| Protocol / path | Private on-host Deadman state transaction at `/var/lib/pulse/deadman.sqlite`; Monitor never mounts/reads this store. |
| Request / response | Admitted heartbeat identity/summary/receipt-time or scheduled evaluator tick; output MC12 plus local incident/transition/outbox transaction. |
| Authentication / authorization | Only receiver-admitted progress; never direct unverified request body. Evaluator uses independent OS identity/store. |
| Timeout / retry | Evaluate at least every 5 seconds; DB lock timeout 1 second. Transaction failure does not advance accepted time. Next tick retries evaluation, never previous send. |
| Idempotency / order / concurrency / locking | Single writer/high-water; duplicate heartbeat does not advance age; one silence episode per host and unique fallback origin/route. No distributed locks. |
| Version / compatibility | Admitted MC05 exact version; MC12 explicit state. Receiver store schema upgrade cannot drop epochs or counters. |
| Errors / exits | STORAGE_FAILURE, INCOMPATIBLE, CONFLICT; clock uncertainty is explicit SUSPECT/restart-gap, not healthy. |
| Degraded / unavailable | Never-seen arming and 90/180-second thresholds L09. Deadman store failure prevents unsafe sends/acks; Monitor warns only while alive. |
| Observability / security / privacy | Continuity state/age/evaluator lag and fallback key counters; no raw source content. Service recovery and continuity recovery remain distinct. |

Acceptance: C14, C17–C19, C21 in [conformance](../conformance/INDEX.md).
