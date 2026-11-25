# L09 — Independent Deadman, missing pulse and fallback

Stable identifier: PULSE-L09; specification version: 0.2.0.

| Design link | Value |
|---|---|
| HLD origin | [HLD H3, H6, H7, H9](../HLD.md) |
| Owning component | Deadman |
| Dependencies | L05, L06, L08, L10 |
| Machine Contracts | MC05, MC09–MC12, MC16, MC18; [contract index](../../contracts/INDEX.md) |
| Interface Specifications | I10, I11, I14; [interface index](../interfaces/INDEX.md) |
| Conformance / acceptance | C14, C17, C18, C19, C21, C25; [requirements](../conformance/INDEX.md) |
| Implementation order | 9; separate implementation authorization required |

Every acceptance reference is a planned implementation check unless the [execution plan](../../docs/implementation-plan.md) records actual evidence for an exact revision.

## Purpose, scope and origin

Own the off-host boundary in H3/H6/H7/H9: admitted heartbeat observations, silence state machine and independent fallback. Input MC05 after L08 admission; output MC12 observations, durable local incidents/outbox and MC16 ack. Non-goals: importing Cortext1/Spine state, depending on Monitor disk, replacing semantic truth, or repairing either host.

This leaf belongs to the deferred paired deployment. Its independently persisted enrollment keeps evaluating missing-pulse deadlines when Monitor disables its sender. Only an operator-authorized change to the receiver's own enrollment can retire a host from observation. Retiring an enrollment preserves prior incidents, replay fences, receipts and rate budgets. The receiver records the configuration change separately from a continuity restoration.

## Detection requirements and lifecycle

**L09.1** MUST run on a separately administered host with separate persistent storage and direct provider credentials/egress. A Go binary and ordinary native supervisor suffice. Proposed process `pulse-deadman.service` has no dependency on Cortext1 mounts, VPN-to-Cortext1 health, OpenClaw, Spine or agent execution. It needs outbound independent provider reachability; inbound heartbeat path may fail independently and must produce honest unobservability alerts.

**L09.2** MUST use states UNSEEN, LIVE, SUSPECT, MISSING, RECOVERING. Explicit enrolled_hosts[].armed_at/arm_after_ms makes a never-seen host eligible: default 180 seconds after arming, not infinite startup grace. From last admitted progress: LIVE below 90 seconds, SUSPECT at 90, MISSING at 180. Evaluate at least every 5 seconds on monotonic time. Under a healthy evaluator the missing transition is committed by last-progress +185 seconds; an immediately eligible available transport has a further 10-second local dispatch bound. Queue/rate limits, network/provider latency or failure can delay actual receipt, so no unconditional end-to-end delivery deadline is claimed. MISSING opens one silence episode and approved fallback intents; do not claim proven host death. Return pulse ⇒ RECOVERING; three progressing pulses across at least 60 seconds ⇒ LIVE, with one continuity-restored notice to prior recipients still authorized. Pulse semantic DOWN can coexist with LIVE; continuity recovery must not say Spine recovered.

**L09.3** MUST persist last accepted UTC receipt, boot/sequence, state, incidents, fallback origin keys, recipients and attempt/slot budgets. On receiver restart with trusted wall time use conservative age from persisted receipt and never reset an already-MISSING incident. If wall time cannot be trusted or moved backwards, enter SUSPECT with a 180-second maximum startup grace, preserve all budgets and require fresh authenticated progress; startup must not become permanent grace. Record restart-gap uncertainty. Disk commit failure returns 503, produces no acceptance, and prevents unrecorded sends. Off-host supervisor/operator owns that fault; Monitor ack-age can warn while alive.

## Fallback ownership, coalescing and duplicate bounds

**L09.4** MUST own one fallback intent per `(origin_notification_key, logical_route)` after 120 seconds from first admitted severe summary with no accepted/confirmed primary receipt. UNKNOWN primary outcome is eligible but wording states uncertainty. An accepted primary receipt arriving before fallback dispatch cancels pending fallback; after dispatch it cannot recall it. Receipt suppression is per origin key; it cannot suppress later independent severe transitions. A known semantic episode coalesces concurrent silence into its existing pending fallback; absent correlation evidence, one separate silence notice may coexist. If summary is truncated, raise coverage warning and use one host-level fallback, not invented per-incident claims.

**L09.5** MUST preserve this numerical bound: each logical origin notice permits at most one potentially effectful primary handoff plus one potentially effectful fallback handoff per route under the unqualified-provider profile; at most three dispatch invocations each (six total) where unsuccessful invocations are proven safe. When no correlation was received before silence, at most one additional silence handoff per route is possible. This is at most three potentially effectful notices for that origin/silence window; later persistent updates use L05's separate 6-hour/24-hour slots and global rate limits. Providers' internal duplication is outside this local bound and must qualify. Do not claim a global lifetime cap for a multi-day incident. Local per-route rate caps apply separately to Monitor and Deadman, so aggregate worst-case is twice each cap; delayed fallback/coalescing reduces normal overlap but does not create distributed atomic exclusion.

**L09.6** MUST use an independent provider adapter with MC18/MC11, fixed HTTPS endpoint allowlist, certificate validation, separately provisioned secret and exact logical-route approval. Default provider profile remains UNBOUND until selected and qualified; no shared OpenClaw token or call through the Cortext1 host. A send failure uses L06 finite budgets and local diagnostics. ACK summaries may tell Monitor the fallback transport is impaired; they never make Deadman dependent on Monitor to report.

## Recovery, security, privacy and observation

Deadman resolves its continuity incident only; semantic resolution requires fresh MC13-derived summary from Monitor and previously accepted fallback recipients. Monitor retains semantic recovery summaries until an authenticated ACK binds a heartbeat carrying them. Receiver admission verifies the L08 recovery-reference format, matching episode ID and revision in range for an MC07 revision. An inconsistent reference receives the existing semantic-invalid response. Persist the reference and eligible fallback-recipient resolution intents in the admission transaction, using the embedded resolution revision as the L05.3 slot. Duplicate summaries reuse the existing decision and delivery history, including when carried by a newer pulse. Track the latest verified resolution revision per episode. An older summary arriving later cannot create a new send after a newer resolution. A subsequent recovery after relapse advances that revision and remains subject to current authorization and retained route rate limits. If the response is lost, retransmission cannot create a second resolution. If semantic recovery cannot be verified, notify only continuity restoration. Apply L10 privacy and store access; family text says “Cortext1 cannot currently be observed; please check reminders manually.” Measure last-progress age, evaluator lag, state, auth rejects, disk commits, queue age and fallback acceptance/unknown count. No retries in evaluation; L08 owns heartbeat exchange retries and L06 delivery retries.

## Acceptance and compatibility

C21 exercises host/gateway/monitor/timer/network loss, never-seen host, returning degraded pulse, Deadman crash/disk failure and fallback outage. C14 tests lost summary/ack, late primary receipt, truncation, per-route coalescing and bound persistence through restart. C19 proves wall/monotonic handling. External provider/host bindings and independent-loss usefulness trials remain unperformed gates. A single Deadman plus Monitor does not cover simultaneous loss of both; this explicit residual risk must be ratified, not hidden behind “independent.”
