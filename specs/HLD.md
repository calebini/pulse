# Cortext1 Pulse — High-Level Design

Design identity: **PULSE-HLD-1**, version 0.2.0. This is proposed normative design; exact review and ratification state belongs only to [the implementation plan](../docs/implementation-plan.md). MUST, MUST NOT, SHOULD and MAY express requirements. Detailed mechanisms are owned by the linked Leaf Specifications; JSON shape is owned by contracts. No installed behavior is implied.

## H1. Purpose, authority and boundaries

Pulse is the Cortext1 suite's independent health evaluation, incident detection, outage reporting, escalation and silence detection subsystem. Spine publishes coordination health meaning; Pulse observes and interprets it without importing Spine or accessing its ledger. OpenClaw is a communication/agent gateway and MAY provide deterministic transport. Anchor owns operational control and governed execution. Pulse reports; Anchor or a human decides remediation. A dashboard is a later read-only projection.

**Monitor is the first delivery.** In this deployment the on-host service observes Spine and OpenClaw, maintains artifacts and incidents, and sends through approved primary routes. Off-host monitoring is disabled. A running Monitor can record a gateway outage locally. Loss of the Monitor, its host or its only working alert route can leave operators without a notification. The off-host receiver, independent fallback and silence detection remain the scope of the deferred Deadman deployment. [Deployment decision](decisions/0005-monitor-first.md)

A timezone reconciliation failure illustrates the need to observe semantic health. A worker can cycle through restarts while reporting DEGRADED and then DOWN. An integration wrapper can return success despite a structured failure in stderr. Pulse must distinguish these conditions using public evidence. [Source observations](../docs/evidence/orientation.md)

Monitor produces durable observations independently of OpenClaw. Status displays read the published artifacts. An optional 15-minute healthy-status message requires a separately approved route and defaults to disabled. Sampling and machine heartbeats have their own cadences. [Decision D01](decisions/0001-authority-and-history.md)

Goals: deterministic observation, bounded detection latency, actionable low-noise notices, durable incident/attempt evidence, explicit uncertainty, and survival across Spine/OpenClaw outages. Non-goals: remediation, scheduling, coordination truth, message-content inspection, an LLM/agent loop, and large monitoring platforms.

## H2. System acceptance requirements

These requirements are authoritative here; derived conformance is in [TRACEABILITY](TRACEABILITY.md).

| ID | Required system behavior |
|---|---|
| R01 | A Spine-only failure MUST NOT prevent Pulse detection or reporting through an otherwise available approved transport. |
| R02 | Pulse alerting MUST NOT require IANA timezone data or Spine timezone reconciliation. UTC and monotonic clocks own timing. |
| R03 | Process liveness, semantic readiness and notification capability MUST be separately observable. |
| R04 | DEGRADED MUST NOT imply unavailable delivery. |
| R05 | Delivery-impacting degradation MUST use higher-severity routing than low-impact degradation. |
| R06 | DOWN or delivery UNAVAILABLE MUST select the operator and family audiences, subject to current explicit authorization and transport availability for each route. Incomplete authorization MUST be visible. |
| R07 | Low-impact degradation MUST NOT notify the family audience by default. |
| R08 | Alerts MUST follow durable transitions/escalation slots, never polling frequency. |
| R09 | Monitor MUST detect and record observable gateway failures locally. The combined Monitor/Deadman deployment MUST also report through the independent path while OpenClaw cannot send. |
| R10 | Recovery MUST require fresh semantic and capability evidence, never merely a restart. |
| R11 | Monitor/Deadman overlap MUST have explicit ownership, handoff delay and bounded duplicates. |
| R12 | Family messages MUST exclude schedules, private message content, secrets, internal paths and diagnostic JSON. |
| R13 | Every external boundary MUST have a versioned contract or an explicit reason for a non-JSON/native boundary. |
| R14 | Unknown states/versions, malformed or stale evidence MUST NOT count as healthy. |
| R15 | Monitor MUST have independent execution and storage; MUST NOT depend on Spine database, scheduler, timezone resolver or worker environment. |
| R16 | Deadman MUST run off the Cortext1 host with independent storage, network egress and transport credentials; it MUST NOT use Cortext1 or its gateway to decide or send. |
| R17 | Retries MUST have durable finite budgets and MUST NOT create unbounded duplicates, including across restart. |
| R18 | Resolution MUST return to incident recipients subject to current authorization; uncertain delivery history MUST remain distinguishable. |
| R19 | Routing MUST be configuration-driven, explicitly allowlisted and rechecked immediately before dispatch. |
| R20 | Initial implementation MUST require no large observability platform or dashboard. |
| R21 | All failures in H9 MUST have deterministic detection, uncertainty and reporting behavior. |
| R22 | Every implementation unit/boundary MUST trace through a leaf, contract/interface and executable conformance expectation. |
| R23 | Artifact, incident and delivery truth MUST survive process restart or explicitly become unavailable; partial writes MUST NOT create healthy evidence. |
| R24 | Specification checks, implementation verification, usefulness validation, human ratification and release authorization MUST remain distinct gates. |
| R25 | Monitor MUST support standalone operation with an explicit disabled heartbeat setting, continue local monitoring and approved primary delivery, and expose the off-host coverage state independently of service health. |

R11 and R16 apply to the combined deployment. The Monitor-only profile can qualify independently under R25. R01/R09/R16 are failure-domain guarantees, not claims of delivery when all networks/providers fail. A compromised host can lie about its own health; authenticated pulses prove identity and progress, not host integrity. A lone Deadman cannot detect its own complete power/network loss. Those limits and their operational ownership are explicit in H9/H12.

## H3. Components, dependencies and topology

Monitor (Python preferred, separate venv/service account) contains a bounded probe runner, pure aggregator, incident engine, policy evaluator, SQLite state/outbox, artifact writer, OpenClaw adapter and heartbeat client. Deadman (Go preferred, standalone binary) contains authenticated receiver, monotonic silence evaluator, independent journal/outbox and fallback adapter. Components depend inward on Pulse contracts, never Spine imports. Host probes read public artifacts/systemd metadata only. OpenClaw is an optional outbound dependency, never a prerequisite of Monitor service startup.

```mermaid
flowchart LR
  S[Spine: coordination and producer health] -->|I01 public evidence| M[Pulse Monitor]
  Y[systemd and host observations] -->|I02| M
  A[Anchor / human operator] -->|I12 inspection / I13 policy| M
  M -->|I08 deterministic send| O[OpenClaw gateway]
  O --> C[Approved operator and family destinations]
  M -->|I09 only when enabled| D[Deferred off-host Pulse Deadman]
  D -->|I11 independent provider| C
  M --> P[Pulse artifacts]
  P --> V[Future private presentation]
```

```mermaid
flowchart TB
 subgraph Host[Failure domain A: Cortext1 host]
  subgraph SpineEnv[Spine environment]
   S[Spine worker / health.json]
  end
  subgraph MonitorEnv[Independent Pulse process and environment]
   PR[Probe runner L01] --> AG[Aggregation L02]
   AG --> IE[Incidents / recovery L04]
   IE --> PO[Routing / limits L05]
   PO --> ST[State and outbox L03/L06]
   AG --> AW[Artifact writer L03]
   ST --> OC[OpenClaw adapter L07]
   ST --> HB[Optional heartbeat client L08]
   AW --> HB
   CFG[Config / privacy / diagnostics L10] --> PR
  end
  S --> PR
  OC --> G[OpenClaw environment]
 end
 subgraph Outside[Failure domain B: different host, disk and power where practical]
  HB --> RX[Deadman receiver L08/L09]
  RX --> DS[Independent durable state L09]
  DS --> DET[Silence and fallback evaluator L09]
  DET --> FT[Independent notification adapter L09]
 end
 FT --> Provider[Independent provider / approved destination bindings]
```

```mermaid
flowchart LR
 subgraph U[Untrusted or lower-trust input]
  F[Spine files / systemd output]
  N[Network requests]
 end
 subgraph H[Host trust boundary]
  F --> V[Size / schema / ownership / freshness validation]
  V --> M[Least-privilege Monitor]
  M --> DB[Private Pulse DB and redacted artifacts]
  M --> G[Credential-scoped gateway adapter]
 end
 subgraph R[Deferred off-host trust boundary]
  N --> TLS[TLS + HMAC + replay checks]
  M --> TLS
  TLS --> D[Deadman private state]
  D --> K[Separate credential store / provider]
 end
```

The diagrams show the eventual combined deployment. In the standalone profile Monitor executes the local flows through I08. I09, I10 and I11 belong to the paired profile. Deployment profiles and lifecycle are specified in L01/L10: a foreground `pulse-monitor.service` with monotonic loop, not Spine/OpenClaw cron, and `pulse-deadman.service` off-host. Neither unit may use `Requires=`, `PartOf=` or stop propagation from the monitored services. `After=network.target` is only ordering. Proposed paths: `/etc/pulse/`, `/var/lib/pulse/`, `/run/pulse/`; no provisioning is performed. No remote shared filesystem is required by Deadman.

### Complete decomposition

| HLD unit / boundary | Leaf owner | Interfaces | Why terminal |
|---|---|---|---|
| Runtime, scheduler, probes and systemd | L01 | I01–I04, I14 | Bounded runner and public source adapters; no scheduler architecture left open |
| Health/readiness/capability aggregation | L02 | I04 | Pure deterministic classification |
| Atomic artifacts and common persistence | L03 | I05–I07 | One local transaction and publication protocol |
| Incident fingerprint, lifecycle, recovery | L04 | I06 | One state machine |
| Routes, escalation, suppression | L05 | I07, I13 | Pure policy with persisted accounting |
| Outbox, attempts and receipts | L06 | I07, I08, I11 | One delivery state machine shared behavior, separate stores |
| Deterministic OpenClaw binding | L07 | I08 | Specific host adapter, no Spine coupling |
| Heartbeat envelope/authentication | L08 | I09 | One authenticated protocol |
| Independent receiver/evaluator/fallback | L09 | I10, I11, I14 | Separate deployment and durable ownership |
| Configuration, redaction, retention, compatibility and inspection | L10 | I12–I15 | Cross-cutting policy and operator boundary |
| Spine, systemd, OpenClaw and providers | No implementation leaf: external owners | I01, I02, I08, I11 | Pulse specifies adapters, not these products |
| Anchor and human ratification | No runtime leaf | I12, I13 | Existing operational authority, no autonomous remediation |
| Optional dashboard / visible pulse presentation | No initial implementation leaf | I05 read-only | Deferred presentation; cannot alter truth |

## H4. Health dimensions and evidence

[L02](leaves/health.md) owns the exact classification algorithm. Operational state is UP, DEGRADED, DOWN or RECOVERING. Readiness is READY, NOT_READY or UNKNOWN. Liveness is ALIVE, DEAD or UNKNOWN. Evidence quality is FRESH, STALE, INVALID, INCOMPATIBLE or MISSING. Capability is evaluated per delivery route and then aggregated into AVAILABLE, PARTIAL, UNAVAILABLE or UNKNOWN. The snapshot separately records **service delivery** (Spine reminder capability) and **Pulse alert delivery**; an alert succeeding does not prove reminder scheduling works.

In either Monitor profile, the operator declares the required reminder routes and their scheduling, dispatch and provider evidence bindings in MC14. Each evaluation includes every declared route, including those with gaps. Missing provider evidence can leave one route UNKNOWN while other routes have proven capability. L02 aggregates the complete inventory, and L04 retains the affected routes for recovery. MC15 separately governs Pulse alert destinations. A service route grants no permission to send. [Decision D06](decisions/0006-required-service-routes.md) · [Inventory admission](leaves/governance.md#l107-required-service-routes)

The route-capability interpretation is ability supported by fresh passive evidence, not a guarantee every message reached a human. Process-active alone cannot prove either capability. No workload or delivery activity is not a failure by itself. An optional check's absence cannot mark critical capability available. Missing semantic integration evidence becomes a named coverage gap.

| Operational state | AVAILABLE | PARTIAL | UNAVAILABLE | UNKNOWN |
|---|---|---|---|---|
| UP | No incident | Delivery-impact incident, both audiences | Critical delivery incident, both | Evidence incident for the operator, escalating if critical uncertainty persists |
| DEGRADED | Low-impact operator incident | Delivery-impact incident, both | Critical delivery incident, both | Evidence incident for the operator, escalating if critical uncertainty persists |
| DOWN | Critical incident, both | Critical incident, both | Critical incident, both | Critical incident, both |
| RECOVERING | Keep incident open; operational progress only | Keep highest severity | Keep highest severity | Keep highest severity; no resolution |

This table selects policy classes, not literal destinations. L05 owns allowlist intersection, persistent UNKNOWN escalation and exact timing. Operational UP with UNAVAILABLE is possible when the execution core is running but required provider routes are known broken. Lack of valid semantic evidence prevents UP even if an old producer state says UP.

## H5. Evaluation and incident flows

```mermaid
sequenceDiagram
 participant R as Monotonic runner
 participant P as Read-only probes
 participant A as Aggregator
 participant S as Pulse state/artifacts
 R->>P: bounded cycle with deadlines
 P-->>A: validated results + evidence quality
 A->>S: health, capability, evidence references
 S-->>R: durable commit and publication result
 Note over R,S: unchanged health does not enqueue another incident alert
```

```mermaid
sequenceDiagram
 participant A as Aggregator
 participant I as Incident engine
 participant P as Policy
 participant O as Durable outbox
 A->>I: DEGRADED / delivery assessment
 I->>I: debounce and stable fingerprint
 I->>P: OPEN or severity escalation
 alt delivery unaffected
 P->>O: Operator audience only
 else PARTIAL or UNAVAILABLE
 P->>O: Operator and family audiences, separate templates
 end
 Note over I,O: transition and outbox commit atomically
```

```mermaid
sequenceDiagram
 participant A as Aggregator
 participant I as Incident engine
 participant O as Outbox
 participant D as Off-host Deadman
 A->>I: DOWN / dead process / fatal producer state
 I->>O: critical transition, approved operational + family routes
 opt Paired deployment
 I->>D: authenticated summary on next pulse
 alt Monitor route not accepted within fallback delay
 D->>D: independent fallback slot, coalesced by origin key
 end
 end
```

L04 owns `PENDING → OPEN → RECOVERING → RESOLVED` and relapse. ACKNOWLEDGED is an operator annotation, not health. Fingerprints omit timestamps, random exception messages and mutable severity; episode IDs distinguish a genuinely later outage. State updates use optimistic revision and transaction ordering. Durable incident and notification IDs survive restarts. Untrusted diagnostic text never becomes a fingerprint or outbound text.

## H6. Routing, outbox and duplicates

[L05](leaves/policy.md) owns policy; [L06](leaves/outbox.md) owns delivery mechanics. Routing policy binds each audience to configured route IDs. Example primary route IDs are `operator-primary` and `family-primary`. Provider addresses and secret references are operator bindings with approval metadata. No address is inferred from display names or Spine data. Default family templates state impact and action plainly; operator artifacts retain bounded diagnostic reason codes.

```mermaid
sequenceDiagram
 participant I as Incident transaction
 participant Q as Outbox
 participant T as Deterministic adapter
 participant P as Provider
 I->>Q: immutable key + redacted payload + route policy hash
 Q->>Q: reauthorize; durable attempt start
 Q->>T: request (same key across safe retries)
 T->>P: one bounded dispatch
 alt verified provider acceptance
 P-->>Q: receipt with provider reference
 else proven before-dispatch transient failure
 T-->>Q: SAFE_RETRY, finite persisted backoff
 else timeout / lost acknowledgement
 T-->>Q: UNKNOWN, freeze automatic replay
 end
```

The design does **not** promise exactly-once delivery. A request accepted before timeout can be delivered after Pulse marks it UNKNOWN. Unknown outcomes are not blindly retried. Logical notifications have at most three attempts, immutable payload/key and persisted counters. Escalation slots are finite per time window and are not retry-budget resets. Bounded late delivery and provider-owned retries remain qualification concerns.

Monitor owns semantic notices in both profiles. In the combined deployment, Deadman owns silence notices and delayed severe fallback. Heartbeat summaries carry origin notification keys, acceptance/uncertainty and route identifiers. Deadman waits 120 seconds after the first authenticated severe summary lacking acceptance, then allows one fallback notification per origin key and route. Silence uses 180 seconds without accepted progress. A late primary may overlap one fallback; they use the same correlation label and never assert the other did not send. L09 defines coalescing, restart behavior and provider limits. No distributed consensus, gateway-dependent coordination or lease dependency is imposed on Monitor.

## H7. Recovery and heartbeats

```mermaid
sequenceDiagram
 participant P as Probes
 participant I as Incident engine
 participant Q as Outbox
 P->>I: first fresh all-required-success sample
 I->>I: RECOVERING; retain incident and recipients
 P->>I: distinct successful cycles across recovery window
 I->>I: verify semantics, liveness, affected routes and no regression
 I->>Q: RESOLVED to prior recipients still authorized
 Note over I,Q: restarting a process is never recovery evidence
```

```mermaid
sequenceDiagram
 participant M as Monitor
 participant DB as Local state
 participant H as Heartbeat client
 participant D as Deadman
 Note over M,D: Paired profile only
 M->>DB: commit evaluation and pulse artifact digest
 DB->>H: immutable sequence + summary
 H->>H: sign bounded canonical envelope
 H->>D: HTTPS POST /v1/heartbeats
 D->>D: auth + replay + progress + durable commit
 D-->>H: authenticated acknowledgement
 Note over H,D: duplicate retry does not refresh liveness
```

```mermaid
sequenceDiagram
 participant D as Off-host monotonic evaluator
 participant S as Independent durable state
 participant T as Independent fallback transport
 Note over D,T: Independently armed Deadman only
 D->>S: read last accepted progress
 alt age over suspect threshold
 D->>S: SUSPECT; no family claim of definite host death
 end
 alt age at least missing threshold
 D->>S: MISSING transition and outbox atomically
 S->>T: Cortext1 unavailable or unobservable
 end
 Note over D,T: gateway, monitor, host or network loss can cause silence
```

Local recovery runs in both profiles. Heartbeat progress in the paired profile means a newly committed evaluation with increasing sequence within a registered boot epoch; a separate sender thread replaying an old healthy payload cannot keep the system alive. Invalid/auth-failed/stale/replayed pulses do not reset timers. A degraded pulse is still live but carries its impairment. A valid pulse after silence first means RECOVERING; three distinct progressing pulses over 60 seconds restore observer continuity, while semantic incidents remain governed by L04.

## H8. Security, persistence, clocks and compatibility

[L03](leaves/storage.md) owns filesystem and SQLite atomicity, [L08](leaves/heartbeat.md) authentication, [L10](leaves/governance.md) configuration/redaction/versioning. Use an allowlisted, least-privilege read-only source surface; no raw ledger or journal ingestion. Pulse state and outbox share one local SQLite transaction; Deadman has an independent store. A committed artifact is a projection of durable evaluation truth, not a substitute for the incident/attempt ledger. `latest/` points atomically to an immutable generation; an archive failure is surfaced and never hidden by refreshing a healthy marker.

All interchange timestamps MUST be RFC 3339; Pulse produces UTC `Z`, accepts valid offsets only at specified external adapters and normalizes without IANA lookups. Internal deadlines and durations use monotonic elapsed time. Boot identities delimit monotonic epochs. Wall-clock jumps cause evidence quarantine/re-baselining, never mass replay or instant recovery. Restart uses conservative elapsed reconstruction and persisted event budgets; it cannot recreate consumed attempts. Deadman freshness depends on receiver time and accepted sequence progress, never sender wall time alone.

Contracts are closed, versioned JSON Schema agreements with byte limits, unknown-state rejection and provenance. Protocol negotiation selects an explicitly supported version; it never downgrades unknown data to UP. Native systemd/CLI boundaries have pinned adapter profiles rather than fictitious upstream schema versions. Secrets are never payloads. Evidence contains opaque references and reason codes; family messages are template rendered from a safe vocabulary. Local files are private, symlinks and path traversal are rejected at untrusted boundaries, and external endpoints use authenticated TLS.

## H9. Failure matrix

This table describes the full failure-domain inventory. In standalone Monitor, actions using Deadman, authenticated summaries, silence detection or independent fallback are deferred. F08/F09/F22 can interrupt local evaluation entirely. F18–F21 apply only once the off-host path is configured. Fxx maps to conformance cases; thresholds and actions are owned by the linked leaves.

| ID | Failure | Observation / classification | Reporting and containment | Leaf |
|---|---|---|---|---|
| F01 | Spine semantic health | Fresh DEGRADED/DOWN and readiness, not PID | Semantic incident with independent capability | L01/L02/L04 |
| F02 | Worker process death/restart storm | systemd inactive/failed, restart deltas; even active between failures | Immediate DOWN or persistent instability; never restart it | L01/L02 |
| F03 | Missing/stale/corrupt health artifact | Safe read, freshness, strict parser | Evidence incident; UNKNOWN capability; fatal evidence retained until verified recovery | L01/L02 |
| F04 | Spine schema/contract change | Pinned legacy adapter or explicit supported version only | INCOMPATIBLE, never UP | L01/L10 |
| F05 | OpenClaw gateway | Read-only reachability/ready checks; no send canary | Persist local gateway impairment and affected delivery attempts. Paired deployment adds independent fallback or silence reporting | L01/L07/L09 |
| F06 | Deterministic sender fails/masks failure | Exit + structured stdout + receipt semantics independently | No false success; UNKNOWN or failure; finite attempts | L06/L07 |
| F07 | systemd unavailable | Query error/timeout | Liveness UNKNOWN; continue independent loop; deadman if process dies | L01 |
| F08 | Monitor failure | No progressing heartbeats/artifacts | Off-host MISSING; one incident | L08/L09 |
| F09 | Monitor timer/scheduler stall | New evaluation sequence stops even if sender runs | Old pulse replay rejected; off-host MISSING | L01/L08/L09 |
| F10 | Pulse state storage failure | Commit/lock/integrity error | Stop new dispatch and healthy heartbeat; stderr reason; deadman silence | L03/L09 |
| F11 | Pulse outbox persistence failure | Same transaction rolls back | No send without durable attempt; deadman | L03/L06/L09 |
| F12 | Invalid configuration | Strict load and cross-field validation | Retain valid snapshot on reload; cold-start refuse; no unauthorized send | L10 |
| F13 | Host storage pressure | statvfs, bounded archive quotas, commit failures | Low-space incident; safe pruning only; never delete active dedupe state | L01/L03/L10 |
| F14 | Host clock changes | Wall/monotonic divergence or future source time | CLOCK_UNCERTAIN; re-baseline; no false freshness/recovery | L01/L02/L09 |
| F15 | tzdata change | Alert process has no IANA dependency; producer may fail | Observe semantic failure; UTC alert flow still works | L01/L07/L10 |
| F16 | Network loss | Bounded request failures; off-host silence | Describe unobservability, finite retry and later recovery | L06/L08/L09 |
| F17 | Notification provider failure | Per-route receipt/error; partial routes remain distinct | Other authorized route/provider; fallback; delivery UNKNOWN/UNAVAILABLE | L02/L06/L09 |
| F18 | Heartbeat authentication failure | Reject MAC/key/replay; rate-limited security counters | Does not refresh freshness; last good pulse expires | L08/L09 |
| F19 | Deadman failure | Independent service supervision; ack missing seen by live Monitor | Notify the operator of lost observer coverage. Simultaneous loss of Monitor and Deadman remains uncovered | L09 |
| F20 | Off-host storage failure | Receiver commit fails, returns 503 and no acceptance | No fabricated ack or duplicate-unsafe send; off-host supervisor/operator action | L09 |
| F21 | Fallback transport failure | Durable failed/unknown attempt | Retry only provably safe; local diagnostics and Monitor ack feedback where possible | L06/L09 |
| F22 | Total Cortext1 host loss | No accepted progress at off-host receiver | MISSING via independent provider; cannot identify host versus network with certainty | L09 |
| F23 | Masked integration failure | Semantic run result beats exit status/stderr; absent result is a coverage gap | DEGRADED/UNKNOWN or evidenced delivery impact; never cron-success ⇒ healthy | L01/L02 |

## H10. Observation, audit and operating model

Monitor health inspection reports the configured off-host monitoring state alongside the observed service state under I12. Local inspection returns redacted machine records and meaningful exit codes. Minimal counters cover probe deadlines, cycle age, source quality, incident transitions, queue depth/oldest age, attempts by outcome, last accepted pulse, auth rejection and fallback state. Metrics/logs are optional outputs, not a platform dependency. Journal messages use bounded reason codes and correlation IDs; no copied exception text or private messages. Retention and privacy are specified in L10. Operators can inspect or validate config; acknowledgement/suppression requires an authorized audited operator action and cannot make health green.

## H11. Rollout, upgrade, rollback and verification

First deliver Monitor with heartbeats disabled. Qualify the config loader and probes, aggregation and artifacts, incidents, routing, outbox, then the deterministic sender against a fake gateway. A separately authorized primary-route trial needs the relevant primary approval and installed sender qualification. Gaps in producer evidence remain visible as UNKNOWN. Standalone acceptance is R25/C25 plus the Monitor clauses of the shared requirements. A Monitor-only build that does not implement the paired protocol rejects an enabled configuration at admission.

Deadman is a later delivery. Select its independent host, provider and route bindings, qualify L08/L09, then test the combined deployment and explicitly enable heartbeats. Receiver arming and independent-provider qualification are gates for off-host coverage. Design ratification, implementation authority and release remain separate gates.

Monitor/Deadman keep explicit supported contract versions. Upgrade receiver before sender, with tested overlap for one prior approved version; each consumer admits only the contract versions pinned for its boundary. MC14 configuration uses 3.0.0. MC15 routing policy and MC19 inspection use 2.0.0. Migrating Monitor requires an explicit service inventory and its evidence bindings under L10.7. MC05/MC16 heartbeat exchange remains at 1.0.0. Back up consistent private state before offline migrations. A rollback MUST NOT replay sent/unknown rows, erase dedupe history or reinterpret newer state; if old binary cannot read the durable schema, fail closed and restore the compatible binary, not stale attempt data. Candidate old/new compatibility is a conformance trial, not assumed by semantic version numbers.

[Conformance](conformance/INDEX.md) specifies schema, deterministic state tables, crash boundaries, fake clocks, transport failures, privacy and isolation checks. Offline document, schema and fixture checks verify the package. Whetstone reviews the revised specification family. The implementation plan records actual review scope and outcomes. Runtime injection, provider sends, integration qualification and representative operator/family usefulness trials remain planned.

## H12. Decisions, alternatives and unresolved bindings

[D02](decisions/0002-runtime-health-and-storage.md) chooses separate Python Monitor / Go Deadman and multi-dimensional health with private SQLite + immutable JSON projections. Alternatives rejected for initial scope: Spine plugin (circular failure), OpenClaw cron/LLM loop (gateway/model dependency), shell-only semantic engine (state/privacy complexity), dashboard-as-truth, and large observability stacks (unnecessary initial cost). D03 chooses conservative unknown-outcome handling and bounded fallback overlap instead of an unproven exactly-once claim. D04 chooses authenticated off-host push instead of shared-host file polling.

| Question | Recommended default / boundary | Gate affected |
|---|---|---|
| Actual off-host machine and independent provider | Small separately powered/hosted Go service and separately credentialed provider, one that can reach approved recipients outside OpenClaw; choose after assessing existing accounts | Deferred Deadman deployment and independent fallback qualification |
| Provider addresses and authorization for operator and family routes | Operator-owned policy with separate primary and fallback bindings and approval reference; example values remain synthetic | Each transport requires its own approved binding for dispatch |
| Gateway version/receipt and provider replay semantics | Pin installed build and qualify one deterministic send profile with fake then separately authorized live tests; unknown send outcomes are never auto-replayed | Adapter qualification; source inspection is not runtime send proof |
| Passive service-delivery and integration-result producers | Bind expected service routes before sampling. Qualify passive public evidence for the exact producer, route and stages. Keep missing evidence visible under L02. Separately authorize any producer work | Full delivery capability and integration coverage; do not infer readiness from cron success |
| Deadman self-loss beyond one watcher | Independent machine supervisor plus ack-loss warning at Monitor; later optional third-party watch with separate authorization | Residual simultaneous-loss risk, not an initial platform requirement |
| Proposed timings and noise limits | Adopt leaf defaults for ratification, evaluate with fake-clock conformance and operator/family trials | Human design ratification/usefulness validation |

Architecture is review-ready as a proposal. Deployment bindings and unavailable capability evidence are explicitly unresolved; full integration readiness MUST NOT be claimed until those gates are resolved. No open item authorizes provisioning or changes to sibling components.
