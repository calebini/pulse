# L08 — Authenticated progress heartbeat protocol

Stable identifier: PULSE-L08; specification version: 0.2.0.

| Design link | Value |
|---|---|
| HLD origin | [HLD H7, H8](../HLD.md) |
| Owning component | Monitor sender and Deadman receiver |
| Dependencies | L03, L10 |
| Machine Contracts | MC04, MC05, MC14, MC16; [contract index](../../contracts/INDEX.md) |
| Interface Specifications | I09; [interface index](../interfaces/INDEX.md) |
| Conformance / acceptance | C17, C18, C19, C25; [requirements](../conformance/INDEX.md) |
| Implementation order | 8; separate implementation authorization required |

Every acceptance reference is a planned implementation check unless the [execution plan](../../docs/implementation-plan.md) records actual evidence for an exact revision.

## Purpose, scope and origin

Own H7/H8's Monitor → Deadman authenticated progress protocol. Input is a durably committed evaluation plus redacted summaries; output MC05 heartbeat and MC16 authenticated acknowledgement. Non-goals: remote dependence on Spine/OpenClaw, raw diagnostic transfer, command/control over the Monitor or a distributed lease.

The sender and wire protocol below apply to the paired profile. The first Monitor delivery implements disabled-mode admission, inspection and isolation under [L10.6](governance.md). Enabling the sender later requires a supported paired build and an operator-provisioned receiver. A sender activation uses a new boot UUID and starts at sequence 1. The first current evaluation after activation supplies its payload. Historical evaluations from the disabled interval cannot generate catch-up pulses or fallback notices for resolved episodes.

## Requirements, signing and replay model

**L08.1** MUST emit at most one fresh pulse every 30 seconds using a monotonic schedule, with host_id, sender boot UUID, persistent sequence, evaluation sequence, artifact state/digest, dimensions, active severe summaries (maximum 16), route outcome summaries and config/contract provenance. Overflow MUST set summary_truncated=true; it must not report all-clear. Normal health requires current committed evaluation progress. A separate sender cannot advance evaluation sequence or invent fresh timestamps. Heartbeat size limit is 32 KiB.

**L08.2** MUST use TLS with hostname/certificate validation and HMAC-SHA256 with a unique 256-bit per-host key. The signed object contains `key_id`; `mac` is removed before serialization. Canonical bytes: UTF-8 compact JSON, lexicographic ASCII object-key order, arrays in specified order, integers in decimal without leading zeros, no floating-point numbers, all strings ASCII printable with JSON escaping only for quote/backslash; newline/control characters forbidden. HMAC input is ASCII `PULSE-HB-V1\nPOST\n/v1/heartbeats\n` followed by canonical object bytes. MAC is 64 lowercase hex. Comparison is constant-time. ACK uses `PULSE-ACK-V1\n` plus its canonical object without mac and binds host/boot/sequence and request digest. C17 requires Python/Go golden-byte interoperability before qualification.

**L08.3** MUST pre-enroll host IDs, accepted key IDs and authorized boot epoch admission. Receiver may admit an unseen boot UUID only when signed with current key, wall timestamp within 120 seconds of receiver and sequence=1; retire the previous boot and reject its future requests. Persist retired epochs until key retirement plus 30 days, then remove the old key; never reopen retired boot IDs. Within a boot require strictly increasing sequence and evaluation sequence for liveness refresh. Exact duplicate body digest/sequence receives the existing ack without refreshing timers; same sequence/different body is CONFLICT. Heartbeats delayed over 120 seconds are STALE and do not refresh. A signed clock-skewed request is rejected rather than being treated healthy; Monitor exposes coverage loss, Deadman eventually reports silence.

**L08.4** MUST persist replay/high-water and observation before returning acceptance. Rate limit pre-auth requests to 10/second per connection origin with bounded resources and per-host accepted pulses to one/5 seconds. Reject unknown key/host/version, bad MAC, oversized/malformed payload, unregistered boot transition and replay without storing raw bodies in logs. Key rotation allows at most two named keys for a bounded 24-hour overlap, separately provisioned on receiver first; revoked keys reject immediately. Lost key requires operator re-enrollment, never automatic trust reset.

## Lifecycle, timeouts, retries and persistence

Sender captures immutable bytes for a 5-second HTTPS deadline. Retry same bytes once after 5 seconds only if before the next 30-second pulse; an ack loss cannot yield multiple freshness refreshes. New pulse supersedes unsent older data; no backlog flood. Pending semantic recovery summaries remain until an authenticated ACK for a containing pulse is committed locally; admit at most 16 per pulse in stable oldest-first order and set summary_truncated when more remain. For each verified resolution, Monitor MUST persist a recovery reference of the form `resolution:<episode UUID>:<revision>` mapped to the MC13 record in the same transaction as its MC07 RESOLVED transition. Here `revision` is the positive decimal revision of that transition as defined in L05.3. Carry this reference in the existing MC05 `semantic_recoveries[].evidence_ref` together with the same `episode_id`. Preserve both values across heartbeat regeneration, retransmission and sender restart. This reference fits the existing bounded ASCII field. Receiver commits eligible resolution intents with admission before ACK, per L09. Sequence increments durably per new pulse; gaps are allowed. Receiver elapsed age starts at local monotonic receipt of new progress. Restart limitations follow L09; sender restart begins a new boot epoch with sequence=1 but cannot clear incident IDs or route histories. Stopping the Monitor stops pulses; no synthetic healthy shutdown pulse.

## Security, privacy and observability

Secrets reside in 0600 operator provisioned files/credential store, not configuration JSON or command lines. Heartbeats contain only logical aliases, state/reason codes, digests and opaque IDs; no addresses, schedule text, raw paths or stack traces. ACK does not grant route authorization or execute commands. Observe accepted/duplicate/rejected/skewed/auth-failed counts and ack age with bounded hashed source identifiers.

## Acceptance, scenarios and compatibility

C17 covers golden signatures, tamper, unknown key, replay, retired boot, wrong host, same-sequence conflict, duplicate ack, clock skew and receiver persistence failure. C18/C19 cover stale/replayed progress and restarts/clock changes. JSON Schema cannot prove HMAC, freshness or sequence ordering. Initial receiver supports only contract 1.0.0; an incompatible response cannot extend health. Actual endpoint/key/host selection is a deployment gate in H12, not permission to create one.
