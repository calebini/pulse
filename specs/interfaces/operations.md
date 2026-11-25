# Operator, configuration and lifecycle interfaces

## Shared boundary rules

All sections below inherit these requirements unless a more restrictive rule is stated. Receive one bounded request, reject duplicate JSON keys, unsupported versions, unknown enums/fields and malformed shape before side effects. JSON request/response shape is the referenced MC schema; leaf text owns cross-record/state semantics. Error taxonomy: INVALID, INCOMPATIBLE, UNAUTHORIZED, TIMEOUT, UNAVAILABLE, CONFLICT, STORAGE_FAILURE, UNKNOWN_OUTCOME. An error never means healthy. Calls carry correlation/provenance; record duration, profile/version and reason code without raw payload/secrets. Local boundaries authenticate through process identity and private OS permissions; no fabricated network auth field is required. External send boundaries additionally reauthorize the exact route binding immediately before dispatch.

Per-component singleton ownership and SQLite single-writer transactions serialize persistent mutations. Pure-function boundaries have no locks, persistence or retries of their own. No ordering is assumed across different hosts/providers; same incident revisions and route queue ordering are explicit. Unknown send outcome is terminal for automatic replay under L06. Native external protocols retain their real shape and use a versioned Pulse adapter profile, not invented upstream fields. No boundary may invoke an LLM, agent loop, Spine ledger, scheduler or timezone resolver. Every timeout includes bounded cleanup; no child may keep sending after local cancellation without the outcome being marked uncertain.

<a id="i12"></a>

## I12 — Operator to Pulse inspection CLI

Stable identifier: PULSE-I12; interface version 2.0.0. Producer: Authorized local operator. Consumer: L10 read-only CLI. Owning side: Pulse CLI. Derived leaf: L10. Contracts: MC19; referenced records MC02/MC06/MC09/MC12.

| Boundary property | Behavior |
|---|---|
| Protocol / commands | `pulse inspect health|incidents|outbox|deadman --json`; `pulse config validate --file <allowed-path>`; `pulse contracts check --file <path> --schema <id>`. No mutation/send/repair subcommands in v1. |
| Request / response | Argv command grammar, optional opaque pagination cursor; MC19 result with ≤100 refs/page. IDs resolve only through authorized read-only inspection; no raw file read endpoint. |
| Authentication / authorization | Local OS identity/group grants redacted store read access; no network port or new authentication system. |
| Timeout / retry | 5 seconds; no retries; nonblocking/consistent read snapshot. |
| Idempotency / ordering / concurrency / locking | Read only; stable ordering by durable ID/revision within a snapshot, cursor binds snapshot; multiple readers no write lock. |
| Version / compatibility | CLI commands keep their existing grammar. Consumers of MC19 inspection JSON must support 2.0.0. Unsupported record/store version returns incompatible, not partial healthy output. |
| Errors / exit codes | 0 operation succeeded even if health DOWN; 2 invalid input/config; 3 unavailable store; 4 incompatible; 5 timeout. Health is always separate response data. |
| Degraded / unavailable | Can inspect last committed evidence with age shown; store unreadable reports unavailable, never starts/reinitializes service. |
| Observability / security / privacy | Record operation/status only; no raw schedule, secrets, internal family diagnostics or arbitrary DB execution. |

A successful Monitor `pulse inspect health --json` response MUST carry MC19 `off_host_monitoring` beside the service state. It is derived from the active configuration and authenticated ACK history.

| Value | Meaning |
|---|---|
| `DISABLED` | Active config explicitly disables heartbeats. Render “Off-host monitoring disabled”. No ACK clock runs. |
| `AWAITING_ACK` | The paired sender is within the first 120 seconds of activation and has yet to receive a valid ACK for a progressing evaluation in this activation. The 120-second window starts at successful activation, including cold start. |
| `ACK_CURRENT` | A valid authenticated ACK bound to a progressing request in the current activation was observed less than 120 monotonic seconds ago. |
| `ACK_OVERDUE` | At least 120 monotonic seconds have elapsed since activation or the last qualifying ACK, whichever is later. Record an observer incident using L01 and ordinary deduplication. |

Charge elapsed time using the Monitor's monotonic clock. An ACK received twice for the same progress point refreshes the clock at most once. An ACK accepted after the deadline returns the diagnostic to ACK_CURRENT. Incident recovery still requires evidence under L04. A current ACK proves contact with the receiver for that request. Independent fallback delivery still needs its own evidence.

Acceptance: C01, C22–C25 in [conformance](../conformance/INDEX.md).

<a id="i13"></a>

## I13 — Configuration loader to operator-owned files

Stable identifier: PULSE-I13; interface version 4.0.0. Producer: Authorized policy/config writer. Consumer: L10 loader and L05 policy. Owning side: Operator owns approval; loader owns admission. Derived leaf: L10. Contracts: MC14/MC15.

| Boundary property | Behavior |
|---|---|
| Protocol / paths | Read private `/etc/pulse/monitor.json`, `/etc/pulse/deadman.json`, explicit route-policy path and named credential references. Operator atomically replaces files; runtime cannot edit them. |
| Request / response | Bounded strict file parse → immutable validated snapshot and digest, or safe validation report MC19. Credential/destination-ref resolution is a separate private permission boundary, never returned in JSON. Destination bytes must hash to the approved MC15 destination_digest; mismatch blocks dispatch. Native credential-file bytes are not a new JSON protocol. |
| Authentication / authorization | Expected owner/private modes, no untrusted symlink ancestry; policy approvals name exact audience/class/binding plus expiry. Config writer is not automatically route approver. |
| Timeout / retry | Read/validation within 2 seconds; invalid reload retains last valid snapshot and incident; cold failure refuses startup. No automatic fallback to permissive defaults. |
| Idempotency / ordering / concurrency / locks | Hash exact bytes; atomic validated snapshot swap. Dispatch checks current snapshot; configuration reload serializes with short authorization/claim boundary. Already in-flight request may complete; revocation cannot recall it. |
| Version / compatibility | MC14 requires 3.0.0 and MC15 requires 2.0.0. Reject unrecognized versions, fields and enums. L10.6 and L10.7 govern atomic admission of heartbeat mode and service inventory. Validate service route uniqueness, single service scope, stage-to-check references and profile eligibility before the swap. No shell/environment destination override. |
| Inventory migration | When migrating MC14 from 2.0.0, the operator declares the required routes and stage evidence bindings. Keep heartbeat selection and preserve history. On reload, apply one inventory per cycle and retain evidence for existing incidents under L04.3. MC15 routes grant no service evidence scope. |
| Policy reissue | To upgrade an existing MC15 policy, reissue it at 2.0.0 with the operator budget fields. Preserve each existing binding's opaque `route_id` and its delivery history, including deduplication records and consumed rate limits. The route IDs in fixtures are synthetic examples. |
| Errors / exits | INVALID, UNAUTHORIZED, INCOMPATIBLE, TIMEOUT; CLI exit 2/4/5. An enabled Monitor with a missing or unusable heartbeat credential fails configuration admission. Cold start exits 2 and a rejected reload retains the prior mode. Independent primary transport credential failures follow I08. |
| Degraded / unavailable | Keep valid prior config on reload only; expired approvals still expire even if reload failed. No arbitrarily extended approval due to clock uncertainty: block dispatch until clock trust returns. |
| Observability / security / privacy | Audit digest/revision/approval-ref and rejection codes; no secret bytes, actual private address exports or config content dumps. |

Acceptance: C01, C12, C13, C22, C23 in [conformance](../conformance/INDEX.md).

<a id="i14"></a>

## I14 — Service lifecycle to native supervisor

Stable identifier: PULSE-I14; interface version 1.0.0. Producer: Operator-approved systemd unit / native supervisor. Consumer: Monitor or Deadman process. Owning side: Component runtime owns lifecycle; operator owns unit. Derived leaf: L01/L09. Contracts: MC14; native systemd process/exit protocol.

| Boundary property | Behavior |
|---|---|
| Protocol / units | Proposed `pulse-monitor.service` on Cortext1; `pulse-deadman.service` elsewhere; foreground process and OS signals. No unit files are installed by this task. |
| Request / response | Start process with explicit config path; SIGTERM requests bounded stop. Readiness requires valid store/config and first completed evaluation/receiver admission readiness, not just running PID. |
| Authentication / authorization | Least-privilege service identity, read-only producer grants, separate writable roots/credentials. Supervisor control remains operator-authorized. |
| Timeout / retry | Monitor StopSec 15; dispatcher 10-second bound. Supervisor restarts at 10 seconds, max 5/300 seconds per proposed profile; no dependency-triggered Spine/OpenClaw restart. |
| Idempotency / ordering / concurrency / locking | Nonblocking singleton lock; second process exits without writes. Restart retains durable IDs/counters; no catch-up poll/send storm. |
| Version / compatibility | Native process/signals need no new JSON wire schema; explicit unit/runtime/config profile is compatibility boundary. No automatic state migration at startup. |
| Errors / exits | 0 orderly stop; 2 invalid config/contract; 3 store unavailable; 4 singleton ownership conflict; other fatal errors nonzero with safe reason. Unit Result alone is not semantic health. |
| Degraded / unavailable | No Requires/PartOf/stop coupling to Spine/OpenClaw; systemd loss while process lives does not stop monotonic loop. Standalone exposes local observations while running. Host/process loss can trigger an independent notification in the paired profile. |
| Observability / security / privacy | Safe journal lifecycle messages and progress age; no runtime selection change or privileged repair by Pulse. |

Acceptance: C02, C18–C21 in [conformance](../conformance/INDEX.md).

<a id="i15"></a>

## I15 — Contract compatibility across components

Stable identifier: PULSE-I15; interface version 1.0.0. Producer: Schema/config/adapter producer. Consumer: Every consuming component. Owning side: Consumer admission owner. Derived leaf: L10. Contracts: All MC01–MC20; adapter-profile exceptions MC17/native boundaries.

| Boundary property | Behavior |
|---|---|
| Protocol / negotiation | Local supported-version set plus envelope `contract`/`version`; network heartbeat rejects unsupported version with HTTP 422. No discovery call or permissive fallback. |
| Request / response | Exact schema selected by contract name/version; accepted shape then semantic checks, otherwise INCOMPATIBLE with safe supported-version identifiers. Native systemd/Spine/OpenClaw profile pins documented shape/build. |
| Authentication / authorization | Negotiation does not grant route/host/secret access. Authenticate network request before durable admission; never deserialize executable objects. |
| Timeout / retries | Within boundary deadline; incompatible version is nonretryable until approved upgrade/profile change. |
| Idempotency / ordering / concurrency / locking | Pure validation; no locks/side effects. Receiver-first upgrade and explicit overlap fixtures preserve durable key meaning; no changing keys for replay after upgrade. |
| Compatibility guarantees | Pin MC14 to 3.0.0, MC15 and MC19 to 2.0.0 and other versioned Pulse wire records to 1.0.0. MC17 retains its legacy adapter profile. One prior approved version supported only after fixtures and migrations qualify; additions to closed schemas are not silently compatible. Rollback cannot restore stale attempt state or treat unknown enum as UP. |
| Errors / exit codes | INCOMPATIBLE distinct from malformed INVALID; consuming CLI exit 4, network 422. Optional unsupported capabilities remain UNKNOWN. |
| Degraded / unavailable | Reject affected source/operation and surface coverage gap while independent sources continue. No false health or destructive migration. |
| Observability / security / privacy | Record contract/profile/producer build and rejection reason; no unbounded unknown-field echo. |

Acceptance: C01, C04, C23, C24 in [conformance](../conformance/INDEX.md).
