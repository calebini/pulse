# Leaf Specification index

Derived from [HLD H3](../HLD.md#h3-components-dependencies-and-topology), after the component/boundary/state-machine decomposition. These ten terminal units are the minimum complete inventory for this design; they combine related candidate areas without omitting their behavior. Exact review status is owned by [the plan](../../docs/implementation-plan.md), not this inventory.

| Identifier and title | HLD source | Owner | Dependencies | Contracts | Interfaces | Order | Design status reference |
|---|---|---|---|---|---|---|---|
| [L01: Monitor runtime and bounded probes](runtime.md) | H3, H5, H9 | Monitor | L10 | MC01, MC14, MC17, MC20 | I01–I04, I14 | 1 | Proposed; exact lifecycle in plan |
| [L02: Health aggregation and delivery capability](health.md) | H4, H9 | Monitor | L01, L10 | MC01–MC03, MC14, MC15 | I04 | 2 | Proposed; exact lifecycle in plan |
| [L03: Durable state and atomic Pulse artifacts](storage.md) | H3, H8, H9 | Monitor; storage rules reused by Deadman | L02, L10 | MC02–MC04, MC06, MC07, MC09 | I05–I07 | 3 | Proposed; exact lifecycle in plan |
| [L04: Incident identity, lifecycle and verified recovery](incidents.md) | H5, H7 | Monitor | L02, L03 | MC02, MC03, MC06, MC07, MC13, MC14 | I06 | 4 | Proposed; exact lifecycle in plan |
| [L05: Allowlisted routing, escalation and suppression](policy.md) | H4, H6 | Monitor and Deadman policy engines | L04, L10 | MC08, MC15 | I07, I13 | 5 | Proposed; exact lifecycle in plan |
| [L06: Notification outbox, attempts and receipts](outbox.md) | H6, H8 | Monitor and independent Deadman stores | L03, L05 | MC09–MC11, MC18 | I07, I08, I11 | 6 | Proposed; exact lifecycle in plan |
| [L07: Deterministic OpenClaw transport adapter](openclaw.md) | H3, H6, H9 | Monitor adapter | L06, L10 | MC10, MC11, MC18 | I08 | 7 | Proposed; exact lifecycle in plan |
| [L08: Authenticated progress heartbeat protocol](heartbeat.md) | H7, H8 | Monitor sender and Deadman receiver | L03, L10 | MC04, MC05, MC14, MC16 | I09 | 8 | Proposed; exact lifecycle in plan |
| [L09: Independent Deadman, missing pulse and fallback](deadman.md) | H3, H6, H7, H9 | Deadman | L05, L06, L08, L10 | MC05, MC09–MC12, MC16, MC18 | I10, I11, I14 | 9 | Proposed; exact lifecycle in plan |
| [L10: Configuration, privacy, compatibility and inspection](governance.md) | H8, H10, H11 | Both components; operator owns policy | None (foundation) | MC14, MC15, MC19; compatibility rules apply to all | I12–I15 | 0 | Proposed; exact lifecycle in plan |

The first implementation covers L01–L07 and the Monitor clauses of L10. Its only L08 obligation is the disabled-mode boundary tested by C25. The transmitting sender, receiver, independent fallback, and positive evidence of off-host coverage are deferred. Primary OpenClaw delivery qualification can proceed before selecting a Deadman host or fallback provider.

## Candidate-area coverage

Monitor/runtime, framework and systemd → L01. Individual results → L01 + MC01. Aggregation, operational classification and delivery classification → L02. Pulse artifacts and atomic persistence → L03. Fingerprinting, incident lifecycle and verified recovery → L04. Routing/escalation/suppression/rate limiting → L05. Outbox/attempts/receipts → L06. Deterministic OpenClaw → L07. Heartbeat production/authentication → L08. Deadman/missing pulse/independent fallback → L09. Config/allowlists/evidence retention/privacy/redaction/versioning/operator inspection → L10. External components and deferred presentation have explicit no-leaf decisions in HLD H3.

Dependencies denote specification prerequisites; L10 is the foundation despite its index position. Shared L03/L05/L06 rules do not imply shared runtime storage or process coupling between Monitor and Deadman.
