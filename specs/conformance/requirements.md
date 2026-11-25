# Conformance requirements

Use controlled fake clocks, temporary stores, mock systemd/producers and fake transport endpoints unless a later explicit authorization permits real integration or sends. Pin implementation commit/build, contract versions, config/route policy hashes, OS/runtime/profile and fixture seed in every result. Record observed result, failures/skips, logs/digests and remaining limits, not just a pass label.

<a id="c01"></a>
## C01 — Schema and fixture admission

Owner scope: L01–L10. Machine Contracts: MC01–MC20. Interfaces: I01–I15.

**Required check:** Validate every schema using Draft202012Validator and FormatChecker with offline reference registry; all positive fixtures accept and all negative fixtures reject. Check byte caps, unknown enums/fields, exact versions, date formats, required fields and expressed state constraints. Verify each manifest path exactly once; no orphan JSON examples.

**Acceptance and limits:** Pass only with zero unexpected accept/reject, missing schema/fixture or external resolution. Shape validation does not prove privacy, freshness, HMAC authenticity or live behavior.

<a id="c02"></a>
## C02 — Independent runtime and supervision

Owner scope: L01/L09. Machine Contracts: MC01/MC14. Interfaces: I02/I03/I14.

**Required check:** In an isolated implementation harness remove Spine venv/import path/DB access and OpenClaw availability, stop their fake units, then run Monitor cycles and independently simulated reporting. Verify singleton and proposed stop/restart limits.

**Acceptance and limits:** Monitor remains functional, no Spine imports/DB/scheduler/timezone/agent calls, no stop-propagation unit dependency. Runtime/source dependency audit is separate from current document checks.

<a id="c03"></a>
## C03 — Bounded probes and process evidence

Owner scope: L01. Machine Contracts: MC01/MC17/MC20. Interfaces: I01–I03.

**Required check:** Fake hanging probes/systemctl, oversize output, invalid properties, restart-count reset, 3 restarts within 300 seconds and healthy intervals between restarts. Include 32 probes under four-worker limit.

**Acceptance and limits:** All due probes receive a result; deadlines/cleanup/cycle limit hold, no loop hang or false semantic success. Cumulative restart counter alone does not cause a storm incident.

<a id="c04"></a>
## C04 — Malformed stale incompatible and missing evidence

Owner scope: L01/L02/L10. Machine Contracts: MC01–MC04/MC17/MC20. Interfaces: I01/I04/I15.

**Required check:** Inject missing file, symlink escape, partial JSON, duplicate key, future timestamp, stale unchanged bytes, unknown UP-like enum, unsupported version, wrong ownership and changed legacy shape.

**Acceptance and limits:** Never healthy from rejected evidence; quality/reason distinct, known fatal incident retained until positive recovery. Repeat read does not renew age.

<a id="c05"></a>
## C05 — Two-dimensional classification

Owner scope: L02/L10. Machine Contracts: MC01–MC03/MC14. Interfaces: I04/I13.

**Required check:** Table-driven tests for all 16 H4 operational/capability combinations plus readiness/liveness combinations, empty/mixed/unknown per-route sets and explicitly partial route.

**Configured service routes.** Admit two required service routes, A and B, in MC14. Use fresh, qualified positive evidence for every required stage of A. Withhold B's mapped input and inject a healthy observation for an unlisted route. The service MC03 contains A as AVAILABLE and B as UNKNOWN, and reports PARTIAL overall. Reorder the evidence, remove all usable B observations, and restart with the same config. The required set and result stay the same. When neither route has usable evidence, both remain present and the aggregate is UNKNOWN. A fresh matching result for each required stage of B can bring service delivery to AVAILABLE. An accepted Pulse alert supplies no service-stage evidence.

**Uninstrumented deployment.** In a separate config, declare a single required route with all three stage sources explicitly null. The first cycle emits a service assessment with that route UNKNOWN. A separate, qualified service-wide fatal scheduler failure can establish UNAVAILABLE for the route.

**Acceptance and limits:** Matches H4 and L02 precedence/aggregation; service and alert capability remain separate; empty or unknown evidence never AVAILABLE.

<a id="c06"></a>
## C06 — Semantic readiness and masked integration failure

Owner scope: L01/L02. Machine Contracts: MC01–MC03/MC20. Interfaces: I01/I04.

**Required check:** Active process with fresh semantic DOWN, DEGRADED with unaffected delivery, partial route failure, stderr warning plus structured stdout failure and exit zero, cron successful/delivered metadata, absent semantic result and quiet expected-no-work interval.

**Acceptance and limits:** Semantic failure overrides superficial process/exit/cron success; known impact escalates, absent evidence stays UNKNOWN, legitimate quiet periods do not assert failure. Producer MC20 qualification is required to claim actual integration coverage.

<a id="c07"></a>
## C07 — Atomic artifacts

Owner scope: L03. Machine Contracts: MC02–MC04. Interfaces: I05.

**Required check:** Crash at file write, fsync, generation rename, symlink replacement and directory fsync; concurrent readers and path traversal/symlink attacks; artifact failure with DB intact.

**Acceptance and limits:** Readers get one full admitted old/new generation; no partial healthy data. Failed publication preserves old timestamp and explicit impairment; identical committed revision republishes without new alert identity.

<a id="c08"></a>
## C08 — Atomic incident/outbox and crash boundaries

Owner scope: L03/L04/L06. Machine Contracts: MC06–MC11. Interfaces: I06/I07.

**Required check:** Kill before/after incident transaction, outbox insert, attempt-start commit, external handoff and receipt commit. Retry conflicting revisions and duplicate intent inserts.

**Acceptance and limits:** No send without durable attempt; transition+outbox all-or-none; IN_FLIGHT without receipt restarts UNKNOWN; no duplicate open key or budget reset.

<a id="c09"></a>
## C09 — Incident transitions and fingerprint identity

Owner scope: L04. Machine Contracts: MC06/MC07. Interfaces: I06.

**Required check:** Exercise every L04 edge; severity changes with stable failure, noisy error strings/timestamps, 10,000 identical polls, transient pending clear, two concurrent opens and relapse inside/outside 300 seconds.

**Acceptance and limits:** Stable fingerprint, one active episode, unique ordered revisions, only eligible transitions/slots enqueue. No per-poll alert, no severity embedded in fingerprint.

<a id="c10"></a>
## C10 — Verified recovery

Owner scope: L04. Machine Contracts: MC02/MC03/MC13/MC14. Interfaces: I04/I06.

**Required check:** Restart alone, old UP artifact, repeated same successful cycle, readiness NOT_READY, UNKNOWN/partial affected route, interrupted window, clock uncertainty, then ≥3 distinct successes across 60 seconds.

**Inventory change during recovery.** Open an incident affecting service route B. Supply fresh positive evidence for A while B is silent. Reload a config that removes B or changes B's evidence mapping. Removing an affected route cannot prove its recovery. A changed mapping requires fresh qualified evidence for the affected route under the new configuration before it can satisfy the recovery window. Restarting or reusing observations from the previous mapping cannot resolve the incident.

**Independent producer progress.** Bind B's scheduling, dispatch and provider stages to separate qualified MC03/MC20 sources and require MC17 semantic readiness. Keep all observations fresh and positive, but hold the provider token unchanged while the other sources advance three times across 60 seconds. Recovery must remain incomplete. Advance each source independently until three coordinated L04.3 witnesses exist; only then may recovery verify. Repeat with one end-to-end check covering all stages, identical tokens from different bindings, changed bytes with an unchanged token, reused tokens, regressing source time and an unqualified progress identity. None may fabricate progress. Restart between witnesses, both with reconstructable elapsed time and without it; the latter requires a new full window. Replace B's binding after witness 2 and verify that all three witnesses belong to the new baseline. Trace MC13's flat token union through its witness snapshots and MC01 checks to each retained binding; array length alone never establishes success.

**Acceptance and limits:** Only uninterrupted positive evidence resolves; RECOVERING retains severity; rejection does not erase incident; evidence references explain decision.

<a id="c11"></a>
## C11 — Recovery recipients and late delivery

Owner scope: L04/L05/L06. Machine Contracts: MC06/MC08–MC11/MC13. Interfaces: I06/I07.

**Required check:** Accepted/confirmed primary and fallback histories, UNKNOWN history, revoked route, queued unsent OPEN at resolution, late primary completion after resolved.

**Same-episode relapse case:** Open one episode at revision 1, enter RECOVERING at 2, then verify recovery at 3. For a previously reached, still-authorized route, record one RESOLVED intent with slot 3 and accept its receipt before relapse. Reopen on relapse within 300 seconds at revision 4, enter RECOVERING at 5 and verify recovery again at 6. Assert the same episode and recipient history, two different resolution keys with slots 3 and 6, and preserved rate and attempt counters. Within available budgets each verified resolution can reach the eligible route once per owning transport. With the route revoked before revision 6, retain its revision-3 receipt and create no revision-6 delivery to it.

**Standalone Monitor, replaced destination.** Deliver an OPEN to A, then approve B under the same route ID before recovery. Assert no primary RESOLVED to B on the strength of A's receipt. Repeat with a policy reissue that approves the same binding A, and with an attempt whose reached binding cannot be established. Only the exact, currently authorized match is eligible.

**Standalone Monitor, pending resolution.** Repeat the relapse case with the slot-3 intent QUEUED and then with it in RETRY_WAIT. Relapse cancels each pending intent. Restart and replay cannot dispatch slot 3 or refill its budgets. Slot 6 remains eligible under its own key. Race the slot-3 claim with relapse. If relapse commits first, the claim makes no send. If the claim commits first, a late acceptance updates delivery history only, and a late SAFE_RETRY or an UNKNOWN outcome permits no replay.

**Standalone Monitor, late OPEN receipt.** Leave A's OPEN in flight and commit its qualifying acceptance immediately before, then immediately after, verified resolution at revision 3. With A still authorized, available budgets and an unexpired resolution deadline, both orderings produce exactly one slot-3 RESOLVED intent to A. Replay the receipt and restart around the transaction boundary; neither creates a second key nor refills budgets. Repeat with A revoked, B replacing A, exhausted budgets and a receipt after the transition's resolution TTL; record the respective blocked, suppressed or expired outcome without unauthorized delivery or a new CURRENT_STATUS slot. Race the late receipt with relapse at revision 4: relapse first yields history only, reconciliation first yields a pending resolution cancelled by relapse, and a claim already committed remains a late-delivery risk. Recovery at revision 6 may use A's retained receipt under current authorization and its own slot, never revive slot 3.

**Standalone Monitor, other late incident receipts.** Deliver OPEN to A, replace A with B under the same logical route, and claim B's one impairment CURRENT_STATUS before verified recovery. Commit B's qualifying acceptance immediately before, then immediately after, recovery. With B still authorized, available budgets, no existing resolution intent for that route/transition and an unexpired resolution deadline, both orderings produce exactly one RESOLVED intent to B using the recovery transition's revision as its slot. B qualifies through its own receipt, never A's. Repeat for a recipient first reached by ESCALATE, including the family audience added after sustained uncertainty, and by an eligible UPDATE or optional RECOVERING notice. Exercise ACCEPTED and CONFIRMED receipts, receipt replay and restart around each transaction boundary. Apply the preceding late-OPEN authorization, expiry, budget and relapse cases to each kind; no case creates a second status slot, changes an existing key's binding or refills budgets. Accept and replay the resulting RESOLVED receipt and assert delivery-history updates only, with no recursive reconciliation or additional intent.
**Standalone Monitor, a newer episode supersedes an all-clear.** Resolve E1, then open E2 for the same fingerprint 301 seconds later, while E1's 15-minute resolution TTL is still valid. Repeat with E2 initially PENDING. A qualifying E1 receipt committed after E2 is created updates only E1's history. If the receipt enqueued an E1 resolution first, E2 creation cancels it in QUEUED or RETRY_WAIT. Race E2 creation with the final claim: when E2 commits first, the adapter sees zero E1 calls. When the claim commits first, at most the already-claimed attempt can complete and its receipt stays with E1. Reconcile a late SAFE_RETRY and an UNKNOWN outcome in separate trials and assert no replay, restored budget or second current-status notice.

Restart and replay the E1 receipt both while E2 is active and after it has resolved. Neither replay can revive E1's resolution or authorize a notice for E2. An independently verified E2 resolution uses its own reached recipients and transition. Repeat with E2 on a different fingerprint: its creation leaves an otherwise eligible E1 resolution deliverable. Verify the ordering using durable episode creation, even when the successor has a smaller per-episode revision number.


In the paired harness, replay the signed recovery summaries before and after receiver restart, both as an identical request and in a new progressing heartbeat. Drop an ACK, and deliver the older summary after the newer one. Deadman derives the same respective slots from the L08 evidence references and enqueues at most one resolution for each eligible route and revision. A reference with a mismatched episode or invalid revision is rejected before a side effect.

**Acceptance and limits:** Resolution only to prior accepted/confirmed recipients still authorized; uncertain routes may receive the one separately worded current-status notice allowed by L05.3 when its slot is unused. Cancel unsent old notices; retain late-delivery uncertainty.

<a id="c12"></a>
## C12 — Formal routing and authorization

Owner scope: L05/L10. Machine Contracts: MC08/MC14/MC15. Interfaces: I07/I13.

**Required check:** Every H4 class plus LOW family exclusion, critical selection of operator and family audiences, route absent/disabled/expired/revoked, wrong audience/provider credential, changed policy between enqueue and dispatch, mutated destination-ref bytes, irrelevant source locator, explicit host/key arming, future/uncertain clock.

**One optional status per incident and route.** Give A the original alert. Approve B under the same logical route and use the optional CURRENT_STATUS intent for B. Revoke B and approve C. Repeat with B's intent queued, cancelled, failed, in doubt and accepted. After a reload, restart, or same-episode relapse, verify that C cannot receive B's intent or a second status. A permitted retry uses B's original key and binding and requires current authorization. Repeat with no intent created for B. C may then get the first status if eligible. Check an independent episode and another logical route to verify that each has its own slot. Ordinary eligible transitions still follow their existing rules and budgets.

**Acceptance and limits:** Exact allowlist intersection, no inferred destination, visible blocked coverage; no send after revocation check fails. UNKNOWN escalates with uncertainty wording after 120 seconds, never claims outage as fact.

<a id="c13"></a>
## C13 — Noise budgets and suppression

Owner scope: L05. Machine Contracts: MC08/MC09/MC15. Interfaces: I07/I13.

**Required check:** Rapid flapping/new episodes, per-destination saturation, 6h/24h update slots, suppression expiry/overbroad class, optional green route, restart/backwards clock.

**Handoff budgets.** Exhaust the status slot under one approved binding and rebind the same logical route. Verify that cancellation, expiry, a new policy revision and repeated reloads retain consumed rate and attempt budgets. A fresh episode may use its own status slot while the existing rate cap continues to apply.

**Acceptance and limits:** Caps/reserved slot/coalescing enforced and persisted; new episode cannot bypass route cap; suppression never makes health UP. Green pulses disabled unless separately approved.

<a id="c14"></a>
## C14 — Primary/fallback ownership and duplicate bounds

Owner scope: L05/L06/L09. Machine Contracts: MC05/MC08–MC12/MC16. Interfaces: I07–I11.

**Required check:** Lost severe summary, summary truncation, absent/late primary receipt, accepted before fallback, ambiguous primary, lost ack, silence correlated/uncorrelated, both components reboot.

**Acceptance and limits:** 120-second semantic fallback/180-second silence delay; one fallback per origin key/route; coalesced when known; at most primary+fallback+one uncorrelated silence handoff per origin/window under unqualified profile. Six invocation cap per primary/fallback pair; separate aggregate rate-limit bound recorded.

<a id="c15"></a>
## C15 — Finite retries idempotency and receipts

Owner scope: L06/L07/L09. Machine Contracts: MC09–MC11/MC18. Interfaces: I07/I08/I11.

**Required check:** Proven no-dispatch failures then success; timeout after effect; gateway restart/dedupe expiry; duplicate/conflicting receipt; safe-retry proof absent; same key/different payload; Retry-After beyond TTL.

**Acceptance and limits:** At most three attempts are persisted. After a proven safe retry, assert that both dispatches use the same provider `notification_key`, message bytes and `payload_digest`. Each MC10 `request_digest` must equal the canonical digest of its own full MC18 request with its distinct `attempt_ref`. The two request digests must differ. UNKNOWN freezes replay. Acceptance requires a meaningful provider reference and confirmation requires a qualified receipt. Attempt counters persist across restart.

<a id="c16"></a>
## C16 — Timeout and transport parsing

Owner scope: L06/L07/L09. Machine Contracts: MC10/MC11/MC18. Interfaces: I08/I11.

**Required check:** 8-second gateway timeout/10-second total, child-process hang, truncated/multiple JSON stdout, stderr-only warning, structured error with exit zero, nonzero after remote effect, provider 429/5xx/partial failure.

**Acceptance and limits:** Bounded cleanup, no false acceptance from exit/stderr, UNKNOWN unless non-dispatch proven; provider retries/splitting remain separately qualified, not inferred.

<a id="c17"></a>
## C17 — Heartbeat authentication replay and protocol

Owner scope: L08/L09. Machine Contracts: MC05/MC16. Interfaces: I09/I10.

**Required check:** Cross-language canonical-byte/HMAC vectors; tamper, unknown key/host, expired key, replay, retired epoch, sequence conflict, duplicate request, oversized body, unsupported version and failure before receiver commit.

**Acceptance and limits:** Only valid newly progressing admitted pulse refreshes freshness. Duplicate ACK does not refresh. Signed ACK binds exact request. Rate limits and safe HTTP errors hold. Offline vector check is narrower than receiver conformance.

<a id="c18"></a>
## C18 — Restart disk pressure and retained truth

Owner scope: L03/L06/L08/L09. Machine Contracts: MC04–MC12/MC16. Interfaces: I05–I10/I14.

**Required check:** Full disk, corruption, busy store, queue quota, archive quota, lost DB, sender/evaluator restart and no clock trust. Inspect safe pruning and sent/unknown records.

**Acceptance and limits:** No unsafe fallback empty DB, no send without state, no budget/key reset; archive-only failure differs from DB failure; active evidence retained; off-host state failure yields 503 and no fabricated acceptance.

<a id="c19"></a>
## C19 — Clocks and timezone independence

Owner scope: L01/L02/L08/L09. Machine Contracts: MC01/MC02/MC05/MC12/MC13/MC16. Interfaces: I01/I02/I04/I09/I10/I14.

**Required check:** Fake monotonic time with wall jumps ±24h, reboot epoch reset, future source time, sender skew, DST boundaries and missing/updated tzdata. Repeat deadline/expiry/recovery scenarios.

**Acceptance and limits:** No IANA lookup for alerting; UTC parsing works; elapsed deadlines monotonic; clock uncertainty cannot recover or refill budget; restart grace bounded at 180 seconds. External provider TLS wall-clock dependency is acknowledged as a network-auth condition, not hidden.

<a id="c20"></a>
## C20 — Outage-path dependency audit

Owner scope: L01/L07. Machine Contracts: MC14/MC18. Interfaces: I08/I14.

**Required check:** Inspect import graphs/units/call trace and run isolated fake transports with Spine database/worker/tz resolver and OpenClaw cron/agent/model inaccessible.

**Acceptance and limits:** Independent Monitor runtime; only deterministic send; no ledger/scheduler/LLM dependency; no autonomous remediation. Source inspection alone does not prove future implementation.

<a id="c21"></a>
## C21 — Deadman and failure-domain behavior

Owner scope: L09. Machine Contracts: MC05/MC09–MC12/MC16. Interfaces: I09–I11/I14.

**Required check:** Failure injection in isolated hosts: gateway death, monitor crash, loop stall with sender replay, total host loss, network partition, never-seen host, degraded returning pulse, Deadman crash/disk loss and fallback provider outage.

**Acceptance and limits:** LIVE/SUSPECT/MISSING/RECOVERING thresholds correct; report unobservability honestly via independent route when available; continuity restore is not semantic recovery. Document simultaneous-host/provider-loss coverage limit.

<a id="c22"></a>
## C22 — Privacy and security boundaries

Owner scope: L01/L03/L05/L08/L10. Machine Contracts: MC01–MC20. Interfaces: I01/I05/I08/I09/I11–I13.

**Required check:** Seed fake schedule bodies, secrets, paths, addresses, exception JSON, newline injection, malicious symlink/config path and unsafe provider redirect. Inspect every persisted/logged/exported/family payload.

**Acceptance and limits:** Only allowlisted fields/templates; no raw content/secret leak; family excludes internal paths and JSON. HMAC synthetic fixture key never enters deployment. Schema acceptance alone does not satisfy privacy.

<a id="c23"></a>
## C23 — Upgrade compatibility and rollback

Owner scope: L03/L08/L10. Machine Contracts: MC01–MC20. Interfaces: I05–I07/I09/I13/I15.

**Required check:** Receiver-before-sender supported profiles, unknown/additive/major versions, private DB migration with queued/unknown/sent rows, rollback incompatible old binary and stale backup restoration attempt.

**Monitor config admission.** Start with an earlier MC14 version and no service inventory. Cold start must reject the unsupported config. Reissue it at the current version with explicit routes and evidence checks. Verify enabled and heartbeat-disabled Monitor examples, and reject missing or empty inventory, mixed monitored service IDs, duplicate route entries, an omitted stage key, and a named check ID that cannot be resolved under the admitted config. With a running Monitor, reject the same invalid edits on reload and retain the last admitted snapshot. A well-formed config with a temporarily silent source still admits; C05 covers the resulting uncertainty. Deadman config omits the Monitor inventory.

**Retained status history.** Import a retained CURRENT_STATUS for the same episode and route, including a previously recorded nonzero slot if present. Preserve its key, binding and budget. It blocks a new slot-0 intent. Unsupported pending work cannot produce a handoff.

**Acceptance and limits:** Unsupported versions rejected; no healthy reinterpretation or sent-key reuse; old binary cannot consume unreadable state; rollback preserves newest attempt history or refuses. No installed runtime change in specification checks.

<a id="c24"></a>
## C24 — Authority traceability and operator inspection

Owner scope: L10. Machine Contracts: MC19 plus inventory. Interfaces: I12–I15.

**Required check:** Check HLD→leaf→contract/interface→conformance coverage, local relative links and exact content hashes; later test read-only CLI with DOWN health, pagination, unavailable/old schema store and permissions.

**Acceptance and limits:** Documentation gate: no missing IDs/links/fixture records. Runtime gate: CLI success distinct from healthy; no writes/repairs. Reviewed scope/revision and pending ratification explicit.

<a id="c25"></a>
## C25 — Standalone Monitor and mode transitions

Owner scope includes L01/L02/L03/L07/L08/L09/L10. Trace R25 through MC02, MC04, MC05, MC14, MC16 and MC19, and I04/I05/I08–I10/I12–I15.

| Check | Expected evidence |
|---|---|
| Cold start and restart with a valid disabled MC14 config, no receiver, heartbeat key, network route or Deadman process. Advance a fake clock beyond 180 seconds, run healthy cycles, then inject Spine DOWN and verified recovery. | MC19 health exposes DISABLED. Observe zero heartbeat credential lookups, DNS/TLS attempts, scheduled sends/retries, due ACK checks, MC05/MC16 records, fallback intents or missing-ACK alerts. The artifact advances, evidence can support UP, and a real service fault produces ordinary incident, primary fake-send and recovery records. Disabling the feature alone produces no degradation or recovery. |
| With heartbeats disabled, fail the gateway while Monitor continues running. Then terminate the fake Monitor/host. | The gateway failure and primary delivery impairment are locally visible while the process runs. The test expects no independent outage notification for the subsequent loss. |
| Try a missing selector, disabled configuration with receiver/key, heartbeat timing or ACK source, and enabled configuration with a missing receiver/key. Reload a malformed or unsupported profile from a working one. | MC14 fixtures reject invalid shapes. Runtime rejects invalid/unusable bindings before switching. An unsupported paired profile fails admission in a standalone-only build. Restart and failed reload preserve local history and the appropriate prior active settings. |
| In a paired-capable build, enable with valid bindings. Inspect at 0, 119 and 120 seconds without an ACK. Inject an authentic fresh ACK, a duplicate and an ACK from an old activation. Reload the same enabled config, disable with a send/retry pending, then re-enable. | AWAITING_ACK advances to ACK_OVERDUE once at the deadline. Only current-activation progress produces ACK_CURRENT. Equivalent reload preserves the clock. Disabled mode fences the old exchange, cancels pending ACK notices and prevents new heartbeat work. On re-enable, retained incident history and primary budgets survive and the new epoch requires fresh evidence. |
| Independently arm a fake receiver, disable Monitor, then advance the receiver clock to its missing deadline. | The receiver evaluates MISSING under its own policy. Local disable cannot disarm it or prove restored service. Off-host silence, authentication and fallback qualification are separate paired-deployment checks. |

The first three rows qualify the standalone profile, using the applicable config admission cases. The final two rows require a paired-capable build. Schema validation covers shape and version only. Runtime observations require an authorized implementation.
