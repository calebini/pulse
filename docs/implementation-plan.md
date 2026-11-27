# Pulse implementation plan

**Done.** Standalone Monitor polls the host, reloads its configuration between polls, and verifies recovery across both required routes after a process restart. The controlled foreground run used disabled heartbeats and the fake primary. [Restart verification](evidence/foreground-step3.json)

**Operator inspection.** The CLI lists incidents, fake primary intents and recorded routing decisions. Operators can open a reference to see the incident revision, blocked route reason or individual attempt outcomes. [CLI usage](standalone-monitor.md#inspect-an-incident-or-a-fake-handoff) · [Local verification](evidence/inspection-and-updates.json)

**Standalone pre-integration milestone.** Monitor groups overlapping failures for the configured host and service into one durable episode. Inspection reports each contributing condition and its current evidence. Each eligible primary destination gets one opening. A worker restart with a route still impaired holds the episode open. The verified resolution uses the reached destinations that remain authorized. Periodic updates, outbox pressure, archive and database retention, and host storage observations are implemented. [Local milestone verification](evidence/standalone-preintegration.json) · [Operator guide](standalone-monitor.md#inspect-an-incident-or-a-fake-handoff)

## Next milestone — qualify OpenClaw primary delivery

**Proposed scope.** Starting at `c9f0fe6`, qualify one pinned OpenClaw installation and one explicitly approved operator test destination. Keep Monitor in standalone mode with heartbeats disabled throughout. Use controlled service observations to drive the incident. Production service-route publishers have their own qualification gate for scheduling, dispatch and provider evidence. Supervision, production rollout and Deadman belong to later milestones.

1. **Done. Connect the outbox to a local OpenClaw test executable.** The foreground rehearsal commits the redacted notice, MC18 request and corresponding MC10 digest before invoking the child. It normalizes the response to MC11 with synthetic provenance. Tests verify that revocation stops the next destination, a changed private address blocks invocation, and a legacy fake receipt cannot authorize a resolution on a different profile. [Run the offline qualification](standalone-monitor.md#exercise-the-openclaw-sender-offline) [Outbox contract](../specs/leaves/outbox.md) · [Transport interface](../specs/interfaces/delivery.md#i08)
2. **Done. Verify local transport failures across restart.** The test executable recorded one simulated handoff before losing its reply. Monitor retained one uncertain attempt after a hard exit before receipt commit. A hung sender reached the 10-second deadline while Monitor continued polling. Clearing the fixture's dedupe cache and restarting Monitor six simulated minutes later preserved the incident and prevented another handoff. A missing launcher supplied proof of non-dispatch. Two such failures followed by a successful third attempt used the original key and message, with a distinct request digest per attempt. Three launch failures exhausted the budget with zero handoffs. Local inspection exposes the attempt reason and disabled off-host status. [Reproduce the trials](standalone-monitor.md#exercise-the-openclaw-sender-offline) · [C15 and C16](../specs/conformance/requirements.md#c15) · [Dependency audit](../specs/conformance/requirements.md#c20) · [Standalone checks](../specs/conformance/requirements.md#c25)
3. **Trial sender wired and checked on cortext1.** For this controlled trial Monitor runs as Linux user `agent` and uses Spine’s existing local OpenClaw credential. The sender preflight matched the staged WhatsApp group and loopback binding. An offline test exercised the labeled opening and resolution. The verified sender and isolated MC14/MC15 were installed for the 27 November trial. The route is disabled after the run. [Credential decision and host evidence](evidence/openclaw-whatsapp-operator-route.md) · [Operator trial](standalone-monitor.md#openclaw-operator-trial-on-cortext1)
4. **Both live handoffs accepted in the fresh controlled trial.** The first trial sent the opening and correctly withheld resolution while its worker check kept failing. The fresh trial used controlled worker and service evidence, preserved one incident across restart, and waited for recovery on both routes. OpenClaw accepted one labeled opening and one resolution on the first attempt each. Both references matched the WhatsApp outbound log. The operator confirmed both messages appeared in `caleb-loop`. The trial route is disabled. [Trial evidence](evidence/openclaw-whatsapp-operator-route.md#fresh-controlled-trial-on-27-november-2026)

**Exit evidence.** Record the exact Monitor revision, installed profile/builds, redacted policy and destination digests, incident and attempt references, receipt outcomes, recipient observations, failure-case results and disabled-heartbeat inspection. Report which binding passed, or the first unmet criterion. Qualification applies only to the tested installation and destination. A successful Pulse alert supplies evidence for the alert path only. [Service and alert evidence](../specs/conformance/requirements.md#c05)

## Production observation pilot

On 27 November 2026 the alerts-disabled pilot began continuous observation of `prod-spine-worker.service` on `cortext1`. Monitor reads the production worker health file and observes the worker, gateway, clock and storage. Both active WhatsApp service routes are present in its versioned configuration. Scheduling, dispatch and provider evidence bindings are null pending qualification of a production assessment publisher. Monitor reports incomplete delivery coverage even when Spine reports ready. Live alerts and off-host heartbeats remain disabled. [Deployment evidence and operator commands](evidence/production-observation-pilot.md)

## Steps to a Monitor that polls the host

1. **Done. Build the polling loop and the first read-only probes.** The foreground command uses Spine’s public health file, worker process properties and the kernel clock. Tests observed `DOWN` while the worker remained alive, `UNKNOWN` readiness for a stale or missing file, and a timed-out process probe followed by a successful next poll. The controlled outage produced one fake opening notice. [Foreground verification](evidence/foreground-step1.json) · [Run Monitor](standalone-monitor.md#poll-the-host-in-the-foreground)
2. **Done. Read evidence for every configured service route.** In the foreground test, one required route stayed silent for 70 seconds. The other stayed available and Monitor kept the incident open. The restored route began a new 60-second recovery window before the fake resolution. Config and policy reload together at a poll boundary. Rejected edits retain the active pair, and a changed route binding starts a fresh recovery window. [Step 2 verification](evidence/foreground-step2.json)
3. **Done. Prove the full path across a process restart.** The first process opened the incident and sent one fake opening notice. The second process retained that incident while one route remained unavailable. Once both routes recovered, three coordinated witnesses over at least 60 seconds supported one fake resolution. [Step 3 test](../tests/test_foreground.py)

**Deferred.** Deadman and off-host heartbeats belong to a later deployment with an independent host and transport. A future incident handoff could let Anchor initiate a system-specific recovery playbook. The standalone milestone covers detection, notification and verification of recovery.

## Design scope and evidence

Deliver Pulse Monitor first with heartbeats explicitly disabled. Monitor evaluates incidents, publishes local evidence and sends approved alerts through its primary transport. If the host or Monitor stops, an independent observer is needed to detect the silence. If the gateway fails, local evidence can remain available while an alert cannot reach its recipient. Deadman and its independent transport are deferred. [Deployment decision](../specs/decisions/0005-monitor-first.md)

The project operator ratified **PULSE-DESIGN-20261125-R7** on 25 November 2026 for standalone Monitor. The operator authorized implementation with heartbeats disabled and a fake primary transport. The [ratification record](evidence/ratification-r7.json) binds that approval to the exact manifest and corrected proposal. Separate approval is required for production integration or deployment.

| Design stage | Artifacts and acceptance |
|---|---|
| Architecture | The [High-Level Design](../specs/HLD.md) defines the failure domains, standalone coverage and later paired deployment. |
| Leaf specifications | The [leaf index](../specs/leaves/INDEX.md) identifies Monitor behavior, startup and reload semantics and the deferred heartbeat and Deadman behavior. |
| Machine contracts | The [contract index](../contracts/INDEX.md) defines configuration (MC14), approved routes (MC15) and health inspection (MC19). |
| Interfaces | The [interface index](../specs/interfaces/INDEX.md) defines configuration admission, inspection, heartbeat states and process lifecycle. |
| Conformance and traceability | [C25](../specs/conformance/requirements.md#c25) and [R25](../specs/TRACEABILITY.md) cover standalone startup, absence of heartbeat side effects, mode changes and accurate reporting of independent coverage. |

## Current revision and verification

The [ratified R7 manifest](evidence/reviewed-manifest.json) identifies 214 design and verification files. Its SHA-256 is `66f7b7a764eef4c942ae952449f89782959548b1a00788249cfe58d26948429f`. R7 adopts the five-file corrected proposal verbatim. It requires coordinated producer progress for recovery, reconciles eligible late primary receipts, and fences stale resolutions at enqueue and claim whenever a newer episode exists for the same fingerprint.

On 25 November 2026 two design decisions were accepted for standalone Monitor. [D06](../specs/decisions/0006-required-service-routes.md) places the expected service routes and their evidence bindings in MC14 configuration. [D07](../specs/decisions/0007-single-current-status.md) limits the optional current-status notice to one per episode and logical route. R6 incorporated both, and the operator subsequently ratified R7 for standalone Monitor.

The [two-route classification case](../specs/conformance/requirements.md#c05) exercises a silent expected route. The [handoff case](../specs/conformance/requirements.md#c12) exercises a second destination change, including restart and cancellation. The replay tests now exercise these behaviors. The offline verifier checks the contracts and synthetic examples.

R5 adopted the approved three-file patch (SHA-256 `98565e982f8d73046c3e303ece775f26e3eee74933e58a52fd25267f3a68cb10`). For standalone Monitor, a resolution requires evidence that the exact, currently authorized destination previously received the incident notice. A same-episode relapse cancels a pending resolution. An attempt claimed before relapse can finish late and update delivery history. [Incident lifecycle](../specs/leaves/incidents.md) · [Outbox](../specs/leaves/outbox.md) · [C11 acceptance cases](../specs/conformance/requirements.md#c11)

R4 introduced operational roles for destinations and approvals. Approved-route policy MC15 advances to **2.0.0** because two required fields now use the operator role, `operator_update_seconds` and `operator_cap_per_10min`. The [configuration loader interface](../specs/interfaces/operations.md#i13) advances to 3.0.0. A policy reissue preserves existing route IDs, notification history and consumed limits. The audience limits and approval requirements still apply. The schema, positive and negative fixtures, and dependent identity and signing examples use the revised vocabulary.

| Scope | Check and evidence |
|---|---|
| Offline checks at R7 (C01, C24 and C25) | The [validation report](evidence/validation-final.json) records the schema, fixture, identity, signing-vector, link and inventory checks performed against this revision. |
| Monitor behavior | The replay exercises disabled-mode admission and synthetic incidents. Foreground polling collects Spine file, process, clock and qualified route evidence. It activates config and policy snapshots together between polls. A controlled foreground restart verified durable episode and notice identity through recovery. First-ACK behavior belongs to the deferred paired profile. |
| Integration and usefulness | Qualify the primary transport and authorized destinations, then perform the applicable [conformance checks](../specs/conformance/requirements.md) and [usefulness trials](../specs/conformance/usefulness.md). Cross-host testing and fallback-provider qualification belong to the paired deployment. |

## First standalone implementation

The [replay instructions](standalone-monitor.md) run the service-wide semantic incident path through the checkout's [CLI](../scripts/pulse). A synthetic outage on two required routes produces one episode. The fake primary accepts an opening notice and, after coordinated producer progress over a full recovery window, a resolution. Restart preserves recipient history and notification identity. Archive failure leaves committed incident processing available and queues the affected generations for publication. Read-only health inspection reports the last synthetic evaluation and disabled off-host coverage.

| Ratified behavior exercised | Implementation evidence |
|---|---|
| MC14/MC15 admission and C25 standalone operation | [Configuration tests](../tests/test_config.py) and [CLI tests](../tests/test_monitor.py) cover rejected heartbeat fields, Deadman configurations, real primary profiles and a full offline run with socket, DNS and subprocess use prohibited. |
| C05 service-route denominator and evidence quality | [Evaluator tests](../tests/test_evaluation.py) exercise missing routes, qualification, source-time validity and clock discontinuities. |
| C08–C12 recovery and primary delivery | [Engine tests](../tests/test_engine.py) exercise transactional rollback, recovery across all affected bindings, retained budgets, one current-status slot, late receipts and stale-resolution fencing at enqueue and claim. |
| Local publication and recovery | [CLI tests](../tests/test_monitor.py) exercise singleton exclusion, immutable MC04 replay, missing state, archive failures, digest verification and MC19 health inspection. |

The [implementation verification record](evidence/standalone-implementation.json) identifies the exact source and test files exercised on both platforms.

## Whetstone assessments on 24 November 2026

Both assessments used the reviewer-only `audit-change` command with the **consistency** lens, Whetstone 0.1.0 (commit `6e19fe3e72dedda50a372781a43c08e5d7e7480a`) and the Codex `gpt-6-astra` reviewer. Each received 198 input files, including 146 positive and negative fixture files. The verdicts apply to the input hashes for the stated pass. A subsequent Phase 1 vertical reviewed an isolated set of standalone Monitor excerpts from R4.

| Revision and scope | Outcome |
|---|---|
| R2, consistency of the Monitor-first change across the family. [Inputs](evidence/whetstone/family-audit-001/input-sha256.json) · [Report](evidence/whetstone/family-audit-001/change_audit_report.json) | `needs_revision`, with two major findings. The [feedback](evidence/whetstone/family-audit-001/change_audit_feedback.json) identifies conflicting rules for retry identity and repeated resolution after relapse. |
| R3, recheck of those corrections against the full family. [Inputs](evidence/whetstone/family-audit-002/input-sha256.json) · [Report](evidence/whetstone/family-audit-002/change_audit_report.json) | `pass`, with zero findings in the scoped recheck. The [R3 design manifest](evidence/whetstone/family-audit-002/package-manifest-r3.json) identifies that revision. |

R3 preserves the logical notification key and payload digest across safe retries. Each attempt binds its own complete request digest. A verified resolution after a relapse uses its own durable transition revision, while replaying a resolution reuses the existing notification key. Independent review records retain the original brief, findings and input hashes. The project no longer distributes the earlier input archives.

### Standalone Monitor Phase 1 vertical

Structural integrity, determinism and operability each reported zero findings in the final review of the isolated candidate (`b5d97db08ef0c5a2ef6e9922901a0cdb9374fc7d12983f0c3e1025e0c49a5e3a`). Whetstone recorded `PHASE_1_STABLE` for that candidate. R5 adopts the smaller patch selected for adoption and has offline validation only. Its new C11 scenarios require a future implementation to exercise.

The review raised questions about completeness of service-route evidence and repeated destination changes. The R6 decisions above settle both for the first delivery. R6 has undergone offline validation. The Whetstone result applies to the isolated draft identified above.

[Source observations](evidence/orientation.md) · [Artifact catalog](evidence/artifact-catalog.md)
