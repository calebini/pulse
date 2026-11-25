# L01 — Monitor runtime and bounded probes

Stable identifier: PULSE-L01; specification version: 0.2.0.

| Design link | Value |
|---|---|
| HLD origin | [HLD H3, H5, H9](../HLD.md) |
| Owning component | Monitor |
| Dependencies | L10 |
| Machine Contracts | MC01, MC14, MC17, MC20; [contract index](../../contracts/INDEX.md) |
| Interface Specifications | I01–I04, I14; [interface index](../interfaces/INDEX.md) |
| Conformance / acceptance | C01, C02, C03, C04, C19, C25; [requirements](../conformance/INDEX.md) |
| Implementation order | 1; separate implementation authorization required |

Every acceptance reference is a planned implementation check unless the [execution plan](../../docs/implementation-plan.md) records actual evidence for an exact revision.

## Purpose, scope and origin

Own the independent foreground execution unit and read-only source adapters from H3/H5/H9. Non-goals: Spine repairs, ledger queries, agent execution, scheduling or message canaries. Dependencies are validated immutable configuration, OS process/file APIs and public producer evidence, never Spine imports. Inputs: configured probe inventory/source paths and monotonic deadlines. Output: one MC01 per due check, including timed-out/missing checks.

## Requirements and invariants

**L01.1** MUST start in the standalone profile without a receiver, key or reachable Deadman, and without Spine/OpenClaw, use a dedicated environment and service account, obtain a nonblocking singleton file lock, and run a monotonic 5-second loop. The cycle deadline is 4 seconds, each probe at most 2 seconds, at most four concurrent probes and 32 configured probes. Missed cycles are recorded, not replayed in a burst. Rotate runnable checks fairly between cycles; checks that cannot start before the cycle deadline receive TIMEOUT rather than disappearing from coverage. Bound captured output to 64 KiB and source reads to 256 KiB; terminate subprocess groups on deadline. No shell interpolation. A completed cycle includes explicit TIMEOUT results; a wedged cycle cannot advance healthy heartbeat progress.

**L01.2** MUST use the following baseline inventory. L10.6 first selects the active probe inventory. The active configuration classifies probes as required or optional and selects a profile with a finite evidence-age bound. A bound route check with missing evidence leaves its stage UNKNOWN. A route whose stages are all null schedules no route-specific check.

| Probe | Read-only source | Meaning and default behavior |
|---|---|---|
| `spine.semantic` | configured public Spine health file | Strict MC17 legacy profile; state/readiness/cycle evidence; ignore producer `health_age_ms=0`, calculate actual freshness |
| `spine.process` | systemd properties for explicit `spine-worker.service` | ActiveState/SubState/Result/NRestarts and invocation identity; 3 restarts in a 300-second monotonic window is instability even between active intervals |
| `gateway.process` | explicit system unit `openclaw-gateway.service` | Process liveness only; user-unit absence is not production failure |
| `gateway.ready` | configured read-only adapter probe, bounded TCP connection plus available authenticated readiness profile | TCP alone proves reachable, not ready or deliverable; unqualified semantic profile ⇒ UNKNOWN |
| Service route stage checks | Required MC14 check IDs and read-only profiles from L10.7. A qualified FILE reader may select a public MC03 service route row | Emit one MC01 per distinct due check. Missing route rows or lack of usable source evidence leave the mapped stages UNKNOWN. |
| `integration.result` | latest expected run result MC20 | Structured success/failure plus exit/parse evidence; zero exit cannot override semantic failure; absence after configured expected run+grace ⇒ coverage gap |
| `host.clock` | read-only kernel synchronization indicator plus wall/monotonic comparison | UNKNOWN until synchronized with stable samples; wall jump invalidates trust |
| `host.storage` | statvfs on Pulse state/archive filesystems | Warn below 1 GiB, critical below 256 MiB; commit failure takes precedence; do not delete other components' data |
| `pulse.artifact` | last committed generation hash/readback | Publication consistency; never raw producer self-assertion |
| `control.readability` | explicitly allowlisted control-plane files | Optional non-delivery operational warning; no content retained |
| `activity.freshness` | optional privacy-safe session/task completion metadata | Disabled unless expected activity/window is configured; quiet periods are not outages |
| `deadman.ack` | authenticated ack/high-water and elapsed time | Paired Monitor only. At 120 seconds without fresh authenticated progress, warn the operator once under incident policy. I12 defines the coverage states and timing baseline. Disabled Monitor excludes this probe from the inventory and all aggregate inputs. |

For each service stage check, capture the cycle's admitted host, service, route, stages, check ID and pinned profile. A FILE profile for public MC03 (`service-route-assessment-v1`) selects exactly one matching row after checking the qualified publisher, `subject=service`, host, service and route ID. Missing or duplicate matching rows yield UNKNOWN with a coverage reason. Ignore extra routes when deciding the denominator. A producer aggregate, a Pulse-generated assessment fed back to the reader, or another route's row supplies no stage evidence. Qualification records which stages the publisher actually tests, allowed positive and failure claims, the source timestamp and a finite maximum age. A producer's end-to-end row can cover all three stages only when qualified for that claim.

An MC20 integration result carries no host/service/route tuple. Use its semantic delivery impact only when the admitted source locator, expected integration/run and pinned qualification uniquely scope it to the route and claimed stage(s). A successful run or zero exit alone supplies no positive delivery evidence. The MC17 Spine semantic profile may establish failure of the service scheduler from fresh fatal evidence. UP, READY or a successful producer cycle alone supplies no route success. Use MC01 `check_id`, `host_id`, `service_id`, quality, reason and scoped capability to pass observations to L02. For actual producer evidence retain the source digest, original source time and safe evidence references. A missing source yields a real missing-check result with no invented upstream reference.

For standalone recovery, qualification MUST also identify the producer's successful-work token, its ordering and reset behavior. MC03 uses its producer `id` as the token and `assessed_at` as the ordering time only when the pinned qualification establishes that each new ID represents a new completed assessment of the claimed stages, rather than republication. MC20 uses `run_id` and `completed_at` only for a qualified, successfully completed expected run with the required positive semantic claims. Normalize either token to MC01 `source_cycle_id` as `cycle:` plus lowercase SHA-256 of its exact UTF-8 bytes; retain the original source time in `source_time`. MC17 keeps L01.3 normalization. Associate every progress ID with the retained qualified binding identity, host, service and check ID; IDs from different bindings are never interchangeable.

A subsequent progress point requires a distinct token, a strictly later qualified source time and no detected reset or ordering ambiguity. An unchanged token counts once even if other bytes or timestamps change. Qualification must establish non-reuse of tokens and how producer restarts affect continuity; a profile that cannot establish this supplies no recovery progress. A reused token, regressing source time, detected reset or ambiguous continuity invalidates the recovery window. Establish a new baseline only from subsequently qualified fresh evidence; the reset observation itself is not a success witness. Preserve progress high-water evidence across Monitor restart. Neither a Monitor evaluation ID nor file-read time supplies producer progress. Evidence may still support its qualified current capability claim when progress is unavailable, but cannot complete L04 recovery; expose the progress gap separately.

**L01.3** MUST pin the unversioned Spine shape to MC17 and adapter profile `spine-tickerd-legacy-1`, with explicit runtime build/hash evidence at qualification. Source field additions are not silently accepted. The observed producer emits UTC offsets and a 5000 ms age limit. Accept RFC 3339 offset syntax at this adapter only and normalize to UTC. File ownership/mode/type and size must pass before parsing. Normalize a non-null successful producer cycle token to `cycle:` plus SHA-256 of its exact UTF-8 bytes for Pulse source_cycle_id; unchanged token must yield unchanged ID and null yields no success ID. Never fabricate cycle progress from the observation timestamp. Never follow untrusted symlinks or execute a producer artifact.

**L01.4** MUST treat a structured integration failure as failure even if stderr contains only a warning, exit is zero, or cron claims delivered. Inspect only approved semantic result records; do not run agenda commands or mine message transcripts. MC20 producer availability is an explicit integration gate. Before that gate, Pulse exposes coverage UNKNOWN; it cannot reconstruct missing historical stdout. Adapter must record observed versus inferred provenance.

## State and lifecycle

States: STARTING → RUNNING → STOPPING; FAILED on invalid cold configuration, singleton collision or unrecoverable durable-store error. systemd is supervisor, not health authority. Proposed unit `pulse-monitor.service` has Restart=on-failure, RestartSec=10s, StartLimitBurst=5/300s, TimeoutStopSec=15s; no dependencies propagating Spine/OpenClaw stops. Timers/cron are not required. Shutdown cancels probes, persists completed work and stops before dispatching new attempts; incomplete attempts follow L06 restart rules.

Normal operation evaluates only due probes. Degraded operation still runs healthy probes when one fails. systemd query failure returns liveness UNKNOWN; it does not stop the loop. Source timeout has no in-cycle retry; the next scheduled observation is a new sample. A confirmed failure that becomes readable just after a poll is evaluated within the next 5-second poll plus its 4-second cycle budget when the runtime is functioning; debounce and rate-policy delays are separate. Three restarts require an observation window, not an absolute cumulative NRestarts value; a unit invocation/counter reset invalidates the baseline conservatively.

## Persistence, security, privacy and observability

Persist evaluation sequence and restart-window evidence through L03. Do not persist full source JSON beyond redacted approved fields. Log probe ID, outcome, elapsed milliseconds, byte-limit/deadline failures and correlation ID. No raw paths in family outputs. Probe subprocesses receive an allowlisted environment; no Spine PYTHONPATH/venv, IANA timezone resolver or gateway credential unless needed by that one adapter.

## Acceptance, scenarios and compatibility

Accept when C02/C03 demonstrate independent startup and bounded completion for hangs, missing/corrupt/stale/future/version-changed health, worker crash/restart storm, unavailable systemd and zero-exit semantic failure. C19 must prove clock/tzdata independence. C01 checks schema shape, not those runtime claims. Unknown enums become INVALID/INCOMPATIBLE MC01 results, never PASS. Outstanding source bindings are recorded in H12; recommended default is UNKNOWN until qualified. No adapter may infer a future producer version from a filename.
