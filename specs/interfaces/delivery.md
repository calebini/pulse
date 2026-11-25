# Delivery interfaces

## Shared boundary rules

All sections below inherit these requirements unless a more restrictive rule is stated. Receive one bounded request, reject duplicate JSON keys, unsupported versions, unknown enums/fields and malformed shape before side effects. JSON request/response shape is the referenced MC schema; leaf text owns cross-record/state semantics. Error taxonomy: INVALID, INCOMPATIBLE, UNAUTHORIZED, TIMEOUT, UNAVAILABLE, CONFLICT, STORAGE_FAILURE, UNKNOWN_OUTCOME. An error never means healthy. Calls carry correlation/provenance; record duration, profile/version and reason code without raw payload/secrets. Local boundaries authenticate through process identity and private OS permissions; no fabricated network auth field is required. External send boundaries additionally reauthorize the exact route binding immediately before dispatch.

Per-component singleton ownership and SQLite single-writer transactions serialize persistent mutations. Pure-function boundaries have no locks, persistence or retries of their own. No ordering is assumed across different hosts/providers; same incident revisions and route queue ordering are explicit. Unknown send outcome is terminal for automatic replay under L06. Native external protocols retain their real shape and use a versioned Pulse adapter profile, not invented upstream fields. No boundary may invoke an LLM, agent loop, Spine ledger, scheduler or timezone resolver. Every timeout includes bounded cleanup; no child may keep sending after local cancellation without the outcome being marked uncertain.

<a id="i08"></a>

## I08 — Monitor to deterministic OpenClaw transport

Stable identifier: PULSE-I08; interface version 1.0.0. Producer: L06 Monitor dispatcher. Consumer: L07 gateway adapter and OpenClaw send RPC. Owning side: Pulse owns normalization; OpenClaw owns provider send. Derived leaf: L07. Contracts: MC18 → MC11 (MC10 audit); native send profile.

| Boundary property | Behavior |
|---|---|
| Protocol / command / endpoint | Pinned argv `/usr/local/bin/openclaw gateway call send --timeout 8000 --params <JSON> --json`; explicitly configured loopback gateway. No agent/cron/scheduled-job method. |
| Request / response | MC18 normalized request resolves approved binding to native `{channel,to,message,idempotencyKey}`. Pinned native result maps transport-meaningful messageId/provider ref to MC11. L07 records unqualified wrapper/credential details as a gate; source-native shape is not a Pulse versioned payload. |
| Authentication / authorization | Gateway credential via protected installed mechanism, no token argv; exact route/channel/profile must be allowlisted. Runtime may not create/approve routes. |
| Timeout / retry | 8-second RPC within 10-second total deadline, bounded output/process cleanup. L06 alone retries proven-safe failures; timeout/ambiguous exit→UNKNOWN. |
| Idempotency / order / concurrency / locks | Stable notification key; one primary potentially effectful handoff absent qualified dedupe guarantee. Per-route serialization; no transaction lock across RPC. Provider ordering/duplicate behavior not inferred from key. |
| Version / compatibility | Pin installed runtime/profile and inspect supported output. Admission of changed payloads requires explicit compatibility fixtures/qualification; reject unknown result. |
| Errors / exits | Exit nonzero does not prove no send. Zero plus malformed/semantic failure/missing provider ref is never accepted. stderr is diagnostic; structured stdout is parsed independently. Normalized SAFE_RETRY/UNKNOWN/FAILED/ACCEPTED/CONFIRMED. |
| Degraded / unavailable | Local incident evaluation continues; severe unaccepted intent is recorded locally, and the paired profile can report it to Deadman. Missing/failed gateway does not stop Monitor. |
| Observability / security / privacy | No token/payload dump or raw stderr forwarding. Record profile, attempt, outcome, duration, provider-ref digest. |

Acceptance: C15, C16, C20 in [conformance](../conformance/INDEX.md).

<a id="i11"></a>

## I11 — Deadman to independent notification transport

Stable identifier: PULSE-I11; interface version 1.0.0. Producer: L06 Deadman outbox. Consumer: L09 independent provider adapter. Owning side: Deadman owns adapter/policy; external provider owns delivery. Derived leaf: L09. Contracts: MC18 → MC11; provider-specific native profile must qualify.

| Boundary property | Behavior |
|---|---|
| Protocol / endpoint | Direct HTTPS to separately allowlisted provider endpoint, port 443 default, no redirect to arbitrary host. No endpoint/account is created by this design. Until profile/address/credential selection, state is UNBOUND. |
| Request / response | Same normalized MC18/MC11 semantics as I08; selected provider profile specifies exact native body, receipt and limits before implementation of that binding. Unknown provider response/timeout cannot count as success. |
| Authentication / authorization | Separate credential/egress from Cortext1 and OpenClaw; certificate/hostname validation. Approval covers exact destination and audience/event class. |
| Timeout / retries | 10-second total; L06 finite safe retry only; no adapter-owned unbounded loop. Rate-limit/Retry-After honored within TTL. |
| Idempotency / ordering / concurrency / locks | Persist key/attempt before handoff. Serialize by logical route; no guarantee cross-provider global ordering. L09 delayed fallback and origin-key coalescing apply. |
| Version / compatibility | MC18/MC11 exact 1.0.0; provider profile is independently pinned. Profile UNBOUND is an essential dispatch gate, not a guessed generic API. |
| Errors / exits | UNBOUND/UNAUTHORIZED before handoff is safe no-send; ambiguous provider error is UNKNOWN. Explicit rejection is FAILED unless non-dispatch is proven. |
| Degraded / unavailable | Retain durable failure/unknown state, use another independently approved binding only via a new policy-owned fallback slot; no arbitrary recipient substitution. Monitor ack feedback may report impaired coverage. |
| Observability / security / privacy | Safe provider outcome/ref digest only; same family templates. Independent transport is not qualified merely because hostname differs. |

Acceptance: C14–C16, C21, C22 in [conformance](../conformance/INDEX.md).

## Human-facing rendering contract

Templates are data in the implementation, selected by approved template_id; supplied probe text is never interpolated. `family-impact-v1`: “Cortext1 reminders may be interrupted. Please check reminders manually. Reference <short-id>.” `family-uncertain-v1`: “Cortext1 reminder delivery cannot currently be verified. Please check reminders manually. Reference <short-id>.” `family-silence-v1`: “Cortext1 cannot currently be observed. Please check reminders manually. Reference <short-id>.” `family-resolved-v1`: “Cortext1 reminder service has passed recovery checks. Reference <short-id>.” `continuity-restored-v1` says monitoring contact has returned and does not claim service recovery. Operator template may add allowlisted reason codes and opaque evidence reference, never raw paths/content/secrets. UTC time is optional safe suffix, never local-zone conversion. Maximum 600 ASCII characters prevents channel splitting in the initial profile; actual provider limit must still qualify.
