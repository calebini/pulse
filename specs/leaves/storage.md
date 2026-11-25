# L03 — Durable state and atomic Pulse artifacts

Stable identifier: PULSE-L03; specification version: 0.2.0.

| Design link | Value |
|---|---|
| HLD origin | [HLD H3, H8, H9](../HLD.md) |
| Owning component | Monitor; storage rules reused by Deadman |
| Dependencies | L02, L10 |
| Machine Contracts | MC02–MC04, MC06, MC07, MC09; [contract index](../../contracts/INDEX.md) |
| Interface Specifications | I05–I07; [interface index](../interfaces/INDEX.md) |
| Conformance / acceptance | C07, C08, C18, C25; [requirements](../conformance/INDEX.md) |
| Implementation order | 3; separate implementation authorization required |

Every acceptance reference is a planned implementation check unless the [execution plan](../../docs/implementation-plan.md) records actual evidence for an exact revision.

## Purpose, scope and origin

Implement H8's durable truth and H3's artifact boundary. Inputs: admitted evaluation, incident transitions and proposed notifications. Outputs: committed revisions and MC04 immutable Pulse artifacts. Non-goals: shared Spine storage, remote database, dashboard, autonomous cleanup of other components. Dependencies: local filesystem, SQLite transactions and L10 retention.

## Requirements and invariants

**L03.1** MUST use one Pulse-owned SQLite store with foreign keys, WAL on a supported local filesystem, synchronous=FULL, a single writer and a 1-second busy timeout. Logical tables: evaluations (boot/sequence unique), incidents (fingerprint/open-episode uniqueness), transitions (incident/revision unique), routing decisions, outbox (logical key unique), attempts (outbox/ordinal unique), receipts, recipient history, escalation slots and config revisions. JSON records follow MC contracts; implementation DDL is private but must enforce these uniqueness relations. Active incident changes, transition, routing decision and outbox inserts commit atomically; no external send inside a database transaction.

**L03.2** MUST persist dispatch intent before side effects. A read-only inspector uses a consistent snapshot; a writer lock excludes a second Monitor instance. Store corruption or failed commit prevents new sends and fresh healthy heartbeats. Do not create a replacement empty DB automatically. Record a bounded stderr/journal failure; an independently armed Deadman can escalate silence in the paired deployment. A new DB requires explicit bootstrap/recovery action and cannot reset notification identity silently.

**L03.3** MUST publish under configured artifact root, default `/var/lib/pulse/artifacts/pulse/`: immutable `archive/YYYY/MM/DD/<UTC-stamp>-<boot>-<seq>/pulse.json` and `latest` symlink to a generation directory. Write same-filesystem temporary directory, bounded JSON, fsync file, rename generation, fsync parent; create temporary relative symlink and atomically replace `latest`, then fsync its parent. Readers open a stable generation, validate hash/sequence/schema and never follow links outside the artifact root. A safer filesystem lacking these guarantees is unsupported until separately qualified. No archive pathname can be supplied by an upstream probe.

**L03.4** MUST commit evaluation first, publish its artifact second, then allow that generation's normal heartbeat only in the paired profile. Standalone publication completes at the local generation. Holding a local evaluation or notification commit for a heartbeat ACK is forbidden in either profile. Failed publication does not undo committed incident intent; heartbeat may carry a fresh DEGRADED summary with `artifact_state=UNAVAILABLE` and no fabricated digest after a subsequent durable publication-failure evaluation. If no durable evaluation can commit, heartbeat progress stops. Recovery on restart reconciles committed generations, removes only owned unreferenced temp files and republishes the same committed revision without new notification identities.

Each MC04 contains the MC02 and its MC03 assessments from the same committed evaluation. `health.assessment_refs` names precisely the enclosed assessment IDs, with one service assessment and the alert assessment when L02.4 produces one. Each subject's MC02 dimension equals its MC03 aggregate. The service rows cover the admitted MC14 inventory even when all evidence is missing. If no enabled primary alert route exists the single service assessment satisfies MC04 and the separate MC02 alert dimension is UNKNOWN. Retain the same host, correlation, Monitor configuration digest, boot and evaluation sequence wherever those fields are defined. Replay renders the committed inventory and evaluation.

## State, lifecycle, degraded and timeout behavior

Store states: READY, PRESSURE, UNAVAILABLE, CORRUPT. Publication states: PENDING, PUBLISHED, UNAVAILABLE. Startup runs bounded DB open/schema checks and verifies singleton ownership; no automatic migration. Write timeout aborts transaction; retry is on a future bounded loop and does not send partial results. Archive-only failure allows durable incident/outbox operations but marks publication impaired. Critical storage prevents pruning active incidents/outbox/unknown attempts. Quota pruning removes expired immutable archives first, not latest or references needed by live incidents.

## Security, privacy and observability

Directories 0700/files 0600 by default; explicitly approved read-only group may inspect redacted artifacts. No secrets or raw message text. Evidence references are opaque IDs resolved only inside the private root. Logs expose reason codes, byte/free-space counts and correlation, not filesystem contents. Metrics include last commit/last publication age, queue depth, archive bytes and failed fsync/lock operations.

## Acceptance, scenarios and compatibility

C07/C08 exercise crashes before/after commit, generation rename and latest switch; parallel readers must see a complete old or new generation. C18 covers corrupted/missing stores, outbox commit failure, archive-only failure, disk full and restart without duplicate intents. C01 validates MC04. State schema migration/rollback preserves sent/unknown records and rejects unreadable new versions. No unresolved architectural choice; filesystem and SQLite library qualification remains an implementation gate. MC04 is the published observation source, while incident/attempt truth remains the durable store, as D01 clarifies.
