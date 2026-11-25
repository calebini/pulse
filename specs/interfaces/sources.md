# Source interfaces

## Shared boundary rules

All sections below inherit these requirements unless a more restrictive rule is stated. Receive one bounded request, reject duplicate JSON keys, unsupported versions, unknown enums/fields and malformed shape before side effects. JSON request/response shape is the referenced MC schema; leaf text owns cross-record/state semantics. Error taxonomy: INVALID, INCOMPATIBLE, UNAUTHORIZED, TIMEOUT, UNAVAILABLE, CONFLICT, STORAGE_FAILURE, UNKNOWN_OUTCOME. An error never means healthy. Calls carry correlation/provenance; record duration, profile/version and reason code without raw payload/secrets. Local boundaries authenticate through process identity and private OS permissions; no fabricated network auth field is required. External send boundaries additionally reauthorize the exact route binding immediately before dispatch.

Per-component singleton ownership and SQLite single-writer transactions serialize persistent mutations. Pure-function boundaries have no locks, persistence or retries of their own. No ordering is assumed across different hosts/providers; same incident revisions and route queue ordering are explicit. Unknown send outcome is terminal for automatic replay under L06. Native external protocols retain their real shape and use a versioned Pulse adapter profile, not invented upstream fields. No boundary may invoke an LLM, agent loop, Spine ledger, scheduler or timezone resolver. Every timeout includes bounded cleanup; no child may keep sending after local cancellation without the outcome being marked uncertain.

<a id="i01"></a>

## I01 — Spine and integration producer evidence to Monitor

Stable identifier: PULSE-I01; interface version 1.1.0. Producer: Spine/Tickerd and qualified integration producers. Consumer: L01 source adapters. Owning side: Pulse owns admission; external producer owns health meaning. Derived leaf: L01. Contracts: MC17 → MC01; MC03; MC20.

| Boundary property | Behavior |
|---|---|
| Protocol / path | Read-only regular files. Configure the public Spine health path and explicitly bind integration and capability paths. No ledger access or producer invocation. |
| Request / response shape | Request is an allowlisted path/profile plus bounded read deadline; response is MC17, MC03 or MC20 according to binding, normalized to MC01. No response body written back. |
| Service evidence selection | Use the cycle's L10.7 binding. Select exactly one upstream MC03 `subject=service` row matching the expected host, service and route. Normalize only claims allowed by the pinned profile, using `assessed_at` as source time. A qualified MC20 binding checks expected integration/run and `completed_at` under L01.2. File read time, MC03 top-level capability and unscoped integration success supply no positive route evidence. |
| Authentication / authorization | Check expected owner, permitted mode, regular-file type and safe ancestry; Monitor has read permission only. Untrusted symlink/path changes reject. |
| Timeout / retries | 2-second maximum within 4-second cycle. No same-cycle retry; next poll is a new observation. |
| Idempotency / ordering / concurrency / locks | Read only. Hash+source cycle/time identifies evidence; repeated bytes never renew age. Open one file descriptor per observation; atomic upstream replacement yields old/new complete file. No source lock or upstream write. |
| Version / compatibility | MC17 pins `spine-tickerd-legacy-1` unversioned external format; MC03/MC20 require exact 1.0.0. Native filesystem read has no JSON request contract because there is no message protocol. Upstream new fields/version require reviewed adapter. |
| Errors / exit codes | Missing→MISSING, old→STALE, malformed→INVALID, unknown state/version→INCOMPATIBLE; no command exit code. Structured failure wins over integration exit/cron success. |
| Degraded / unavailable | Continue other probes, publish uncertainty; retain known fatal impairment until verified recovery. Missing integration result exposes a coverage gap. |
| Observability / security / privacy | Record check/profile/source digest and safe reason code; no raw stdout, agenda content, exception text or private path in family messages. |

Acceptance: C01–C04, C06 in [conformance](../conformance/INDEX.md).

<a id="i02"></a>

## I02 — systemd to Monitor

Stable identifier: PULSE-I02; interface version 1.0.0. Producer: systemd manager. Consumer: L01 process probe. Owning side: Pulse source adapter. Derived leaf: L01. Contracts: MC01 normalized result; native property protocol.

| Boundary property | Behavior |
|---|---|
| Protocol / commands | Bounded `/usr/bin/systemctl show <exact allowlisted unit> --property=ActiveState,SubState,Result,NRestarts,InvocationID --no-pager`; system scope by default. No sudo/start/stop/restart calls. |
| Request / response | Argv with one approved unit; parse key=value lines for selected fields, reject missing/duplicate/invalid properties; normalize to liveness/restart evidence MC01. |
| Authentication / authorization | Local service identity and systemd read-only permission; no privileged service-control grants. |
| Timeout / retries | 2 seconds; next poll only. A hung systemd cannot hang the Monitor. |
| Idempotency / ordering / concurrency / locking | Read only; no lock. Track deltas by invocation/counter epoch over 300 seconds; counter reset is unknown baseline, not zero restarts. Up to four runner probes may execute concurrently. |
| Version / compatibility | Adapter profile `systemd-show-1`; native service-manager properties need no new JSON wire schema. Qualified OS/systemd version recorded in provenance; new state enum does not imply active. |
| Errors / exits | Nonzero executable exit/timeout/missing bus→UNKNOWN; known inactive/failed→DEAD; activating auto-restart→instability, not ready. |
| Degraded / unavailable | Continue artifact and other evidence sources; systemd unavailable alone does not assert Spine is dead. |
| Observability / security / privacy | Retain only selected properties and counters. No Environment/ExecStart credential dump or full journal ingestion. |

Acceptance: C02, C03, C19 in [conformance](../conformance/INDEX.md).
