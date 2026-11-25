# L07 — Deterministic OpenClaw transport adapter

Stable identifier: PULSE-L07; specification version: 0.2.0.

| Design link | Value |
|---|---|
| HLD origin | [HLD H3, H6, H9](../HLD.md) |
| Owning component | Monitor adapter |
| Dependencies | L06, L10 |
| Machine Contracts | MC10, MC11, MC18; [contract index](../../contracts/INDEX.md) |
| Interface Specifications | I08; [interface index](../interfaces/INDEX.md) |
| Conformance / acceptance | C15, C16, C20, C25; [requirements](../conformance/INDEX.md) |
| Implementation order | 7; separate implementation authorization required |

Every acceptance reference is a planned implementation check unless the [execution plan](../../docs/implementation-plan.md) records actual evidence for an exact revision.

## Purpose, scope and origin

H3/H6/H9 require a deterministic host transport independent of Spine scheduling. This leaf owns the OpenClaw adapter only. Input MC18 request and current allowlisted binding; output normalized MC11 receipt referencing MC10. No LLM, agent invocation, Spine ledger, scheduled job or timezone lookup is permitted. No module imports from Spine's inspected adapter are permitted.

## Requirements and invariant boundary

**L07.1** MUST use a qualified pinned profile for `/usr/local/bin/openclaw gateway call send --timeout 8000 --params <JSON> --json`, invoked as an argv array with overall 10-second deadline. Params are exactly approved channel/to/message/idempotencyKey; no agent, schedule, media or session content. The endpoint is an explicitly configured loopback gateway binding; authorization uses a least-privilege credential supplied through a protected runtime mechanism, never a token command-line flag or logged environment. The credential mechanism and installed CLI behavior must qualify before dispatch. If the installed wrapper cannot honor this profile securely, adapter stays unavailable until a supported direct RPC profile is specified and reviewed; no silent profile substitution.

**L07.2** MUST inspect exit status, stdout's structured result and provider reference independently. stderr warning cannot replace structured stdout. Exit zero without an admitted provider result is UNKNOWN; an explicit structured failure is never accepted because exit was zero. Receipt reference must be nonempty transport-meaningful, not local/generated placeholders. Preserve opaque provider-reference case/bytes; do not lowercase it to fit a Pulse identifier. Source inspection found a send RPC and idempotency key; it did not prove installed end-to-end delivery or durable dedupe. Treat unknown after-dispatch failures conservatively under L06.

**L07.3** MUST cap stdout/stderr independently at 64 KiB and reject trailing/multiple JSON objects or incompatible payload shape. Profile `openclaw-send-2026.6.6-1` admits a JSON result object with required `messageId` and optional `runId`, `channel`, `to`; exact installed output wrapper and required provider fields are an explicit qualification prerequisite. Extra fields are discarded only by an explicitly documented profile mapping, never interpreted as success. Provider raw response is external native data; MC11 is the versioned normalized Pulse contract.

**L07.4** MUST emit SAFE_RETRY only with evidence of no dispatch (e.g. executable missing before invocation, connection refused before request write); unknown CLI failure phases remain UNKNOWN. No retry inside the CLI adapter beyond qualified upstream behavior; Pulse never assumes the CLI provides unbounded retry safety. The adapter may not alter gateway runtime/config or choose routes by inference.

## State, lifecycle, degraded/unavailable and persistence

States READY, UNQUALIFIED, UNAVAILABLE. Startup loads pinned profile and validates binding access without sending. Gateway health/readiness is observed via separate probes; sending is never a readiness canary. Missing executable/config/auth/profile blocks invocation with a reason code. Gateway timeout invokes L06 unknown handling and, in the paired profile, a summary to Deadman; independent detection continues. Persistence belongs entirely to L06, not duplicate adapter files. On a safe retry the adapter uses the original `notification_key` as the provider idempotency key and sends the original message bytes. Their `payload_digest` stays constant. Each MC18 request names its own `attempt_ref`. L06 persists the digest of that complete request in its MC10 attempt before dispatch. The queue enforces ordering.

## Security, privacy and observability

Only already-redacted templates enter the process. Disable tracing of argv payloads and credentials, avoid inherited shell environment, use absolute executable plus qualified installed build. Log adapter/profile identifier, durations, phase, outcome and provider-ref digest. Family content remains safe even if command output leaks into the local journal; raw credential output must still be filtered.

## Acceptance, scenarios and compatibility

C20 verifies no agent/cron/Spine/tzdata dependency; C15/C16 simulate stderr-warning plus stdout-failure, zero-exit/no receipt, malformed output, restart dedupe expiry and ambiguous delivery. Actual messages, production canaries and installed receipt qualification are NOT performed in this assignment. H12 retains exact CLI wrapper/credential profile qualification as an essential external-binding gate. C01 validates the Pulse normalized envelopes; source evidence does not replace this gate.
