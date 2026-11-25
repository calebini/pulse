# Persistence interfaces

## Shared boundary rules

All sections below inherit these requirements unless a more restrictive rule is stated. Receive one bounded request, reject duplicate JSON keys, unsupported versions, unknown enums/fields and malformed shape before side effects. JSON request/response shape is the referenced MC schema; leaf text owns cross-record/state semantics. Error taxonomy: INVALID, INCOMPATIBLE, UNAUTHORIZED, TIMEOUT, UNAVAILABLE, CONFLICT, STORAGE_FAILURE, UNKNOWN_OUTCOME. An error never means healthy. Calls carry correlation/provenance; record duration, profile/version and reason code without raw payload/secrets. Local boundaries authenticate through process identity and private OS permissions; no fabricated network auth field is required. External send boundaries additionally reauthorize the exact route binding immediately before dispatch.

Per-component singleton ownership and SQLite single-writer transactions serialize persistent mutations. Pure-function boundaries have no locks, persistence or retries of their own. No ordering is assumed across different hosts/providers; same incident revisions and route queue ordering are explicit. Unknown send outcome is terminal for automatic replay under L06. Native external protocols retain their real shape and use a versioned Pulse adapter profile, not invented upstream fields. No boundary may invoke an LLM, agent loop, Spine ledger, scheduler or timezone resolver. Every timeout includes bounded cleanup; no child may keep sending after local cancellation without the outcome being marked uncertain.

<a id="i05"></a>

## I05 — Monitor to artifact filesystem

Stable identifier: PULSE-I05; interface version 1.0.0. Producer: L03 writer. Consumer: Filesystem and read-only consumers. Owning side: Pulse writer. Derived leaf: L03. Contracts: MC04 with MC02/MC03.

| Boundary property | Behavior |
|---|---|
| Protocol / paths | Same-filesystem write/fsync/rename; `/var/lib/pulse/artifacts/pulse/archive/YYYY/MM/DD/<stamp>-<boot>-<seq>/pulse.json`, `latest` relative symlink to generation. Config may choose an isolated root. |
| Request / response | Committed MC02 with its service MC03 and any applicable alert MC03 under L02.4. L03 verifies matching IDs, dimensions and configuration before publishing MC04. Success returns generation reference and SHA-256 of exact final bytes. Publication failure is explicit state, not fresh healthy marker. |
| Authentication / authorization | Pulse writer owns private root; readers granted explicitly. No untrusted path segments or link escape. |
| Timeout / retry | Bounded cycle publication; a slow filesystem cannot authorize a send without DB commit. Reconcile same committed revision on next cycle/restart; never create duplicate incident intent. |
| Idempotency / order / concurrency / locks | Generation identified by boot/sequence; immutable once published. Commit → artifact in both profiles. An enabled heartbeat follows publication. Single writer; readers resolve one complete generation and validate it; directory fsync required. |
| Version / compatibility | MC04 exact version; readers reject unsupported health/artifact nested versions. POSIX artifact operations need no JSON request schema. |
| Errors / exits | STORAGE_FAILURE, INVALID, CONFLICT; internal result, no separate CLI exit. Failure cannot silently leave latest claiming current healthy state. |
| Degraded / unavailable | Retain previous complete generation with its original time; stale remains visible. Publication-only failure may have separately committed degraded heartbeat; DB failure stops progress. |
| Observability / security / privacy | Publication age/digest, failure code, archive bytes; redacted records only. No source secret/raw content. |

Acceptance: C01, C07, C18 in [conformance](../conformance/INDEX.md).

<a id="i06"></a>

## I06 — Monitor to incident state

Stable identifier: PULSE-I06; interface version 1.0.0. Producer: L02 evaluation / L04 engine. Consumer: L03 incident store. Owning side: L04 state machine; L03 transaction. Derived leaf: L04. Contracts: MC06/MC07/MC13.

| Boundary property | Behavior |
|---|---|
| Protocol / path | Private transactional store at `/var/lib/pulse/pulse.sqlite` (proposed); no external SQL API. |
| Request / response | Expected incident revision plus proposed MC06/MC07 and optional MC13; response committed revision or CONFLICT. Accepted recipient history derived from receipt joins. |
| Authentication / authorization | Single service writer; operator inspector read-only. No Spine DB handle/path is accepted. |
| Timeout / retries | 1-second busy timeout. Retry full evaluation against latest state later; never blindly replay old revision. |
| Idempotency / ordering / concurrency / locks | Fingerprint+active episode unique; episode/revision unique. Single write transaction includes routing/outbox; serializable revision CAS. No external IO while transaction open. |
| Version / compatibility | JSON records exact contracts; private DB schema version explicit. Unknown schema rejects startup, no automatic destructive migration. |
| Errors / exits | CONFLICT, STORAGE_FAILURE, INCOMPATIBLE; retain previous committed truth. |
| Degraded / unavailable | Known open incident remains; no implied resolution. Store unavailable prevents new sends/progress and allows silence detection by an independently armed Deadman. |
| Observability / security / privacy | Transition/recovery counters and refs; full diagnostic content never stored. Authorized readers see redacted records. |

Acceptance: C08–C11, C18 in [conformance](../conformance/INDEX.md).

<a id="i07"></a>

## I07 — Policy/incident transaction to durable outbox

Stable identifier: PULSE-I07; interface version 1.0.0. Producer: L04/L05. Consumer: L06 queue. Owning side: Outbox persistence owner L03/L06. Derived leaf: L05/L06. Contracts: MC08/MC09; MC10/MC11 feedback.

| Boundary property | Behavior |
|---|---|
| Protocol / path | Same private DB transaction as incident transition; queue worker uses a short claim transaction. |
| Request / response | MC08 decision + one MC09 immutable intent per selected route/slot; returns existing/new key. MC10/MC11 later update status and recipients atomically. Every newly qualifying primary ACCEPTED/CONFIRMED receipt establishing resolution-recipient eligibility, including OPEN, ESCALATE, UPDATE, RECOVERING and CURRENT_STATUS, also performs L04.4 resolution-recipient reconciliation atomically, serialized against recovery, relapse and successor creation for the same fingerprint. Eligible reconciliation reuses the current verified transition and existing key/budgets without changing incident state. RESOLVED receipts update delivery history without recursively triggering reconciliation. |
| Authentication / authorization | Current route-policy digest and approval metadata required; dispatch rechecks latest authorization. |
| Timeout / retries | 1-second DB lock timeout; no send on failed persistence. L06 owns finite dispatch retry, policy owns escalation slots. |
| Idempotency / ordering / concurrency / locks | Unique logical notification key; same key/different payload or route binding→CONFLICT. One in-flight attempt/route, stable incident revision order; priority may replace unsent stale OPEN via recorded current-status intent. |
| Version / compatibility | MC08–MC11 keep their wire versions. L05.3 admits only slot 0 for a new CURRENT_STATUS intent. Preserve earlier keys, bindings and consumed budgets on upgrade. Any retained status intent for the same episode and route counts as used regardless of its original slot. Refuse an upgrade that cannot preserve this history. Unsupported pending work cannot dispatch or replay. |
| Errors / exits | ROUTE_BLOCKED, CONFLICT, STORAGE_FAILURE, QUEUE_FULL map to explicit reasons; no invented success receipt. |
| Degraded / unavailable | Queue holds bounded backlog, coalesces eligible updates, expires stale notices, freezes UNKNOWN. Saturation/storage failure surfaces via independent observer. |
| Observability / security / privacy | Queue depth/age, slots, blocked/unknown outcomes. Credentials absent, safe message text only. |

Acceptance: C08, C11–C16 in [conformance](../conformance/INDEX.md).
