# Conformance Requirement index

Conformance IDs below are testable requirements derived from the authoritative HLD/leaves/contracts/interfaces. Methods describe what an implementation must demonstrate; actual performed results and exact revisions belong only to [the implementation plan](../../docs/implementation-plan.md). A document/schema check cannot satisfy a runtime requirement by association. No production failure injection, delivery test, integration qualification or user trial is part of specification review.

| ID | Requirement | Leaves | Contracts | Interfaces |
|---|---|---|---|---|
| [C01: Schema and fixture admission](requirements.md#c01) | Schema and fixture admission | L01–L10 | MC01–MC20 | I01–I15 |
| [C02: Independent runtime and supervision](requirements.md#c02) | Independent runtime and supervision | L01/L09 | MC01/MC14 | I02/I03/I14 |
| [C03: Bounded probes and process evidence](requirements.md#c03) | Bounded probes and process evidence | L01 | MC01/MC17/MC20 | I01–I03 |
| [C04: Malformed stale incompatible and missing evidence](requirements.md#c04) | Malformed stale incompatible and missing evidence | L01/L02/L10 | MC01–MC04/MC17/MC20 | I01/I04/I15 |
| [C05: Two-dimensional classification](requirements.md#c05) | Two-dimensional classification | L02/L10 | MC01–MC03/MC14 | I04/I13 |
| [C06: Semantic readiness and masked integration failure](requirements.md#c06) | Semantic readiness and masked integration failure | L01/L02 | MC01–MC03/MC20 | I01/I04 |
| [C07: Atomic artifacts](requirements.md#c07) | Atomic artifacts | L03 | MC02–MC04 | I05 |
| [C08: Atomic incident/outbox and crash boundaries](requirements.md#c08) | Atomic incident/outbox and crash boundaries | L03/L04/L06 | MC06–MC11 | I06/I07 |
| [C09: Incident transitions and fingerprint identity](requirements.md#c09) | Incident transitions and fingerprint identity | L04 | MC06/MC07 | I06 |
| [C10: Verified recovery](requirements.md#c10) | Verified recovery | L04 | MC02/MC03/MC13/MC14 | I04/I06 |
| [C11: Recovery recipients and late delivery](requirements.md#c11) | Recovery recipients and late delivery | L04/L05/L06 | MC06/MC08–MC11/MC13 | I06/I07 |
| [C12: Formal routing and authorization](requirements.md#c12) | Formal routing and authorization | L05/L10 | MC08/MC14/MC15 | I07/I13 |
| [C13: Noise budgets and suppression](requirements.md#c13) | Noise budgets and suppression | L05 | MC08/MC09/MC15 | I07/I13 |
| [C14: Primary/fallback ownership and duplicate bounds](requirements.md#c14) | Primary/fallback ownership and duplicate bounds | L05/L06/L09 | MC05/MC08–MC12/MC16 | I07–I11 |
| [C15: Finite retries idempotency and receipts](requirements.md#c15) | Finite retries idempotency and receipts | L06/L07/L09 | MC09–MC11/MC18 | I07/I08/I11 |
| [C16: Timeout and transport parsing](requirements.md#c16) | Timeout and transport parsing | L06/L07/L09 | MC10/MC11/MC18 | I08/I11 |
| [C17: Heartbeat authentication replay and protocol](requirements.md#c17) | Heartbeat authentication replay and protocol | L08/L09 | MC05/MC16 | I09/I10 |
| [C18: Restart disk pressure and retained truth](requirements.md#c18) | Restart disk pressure and retained truth | L03/L06/L08/L09 | MC04–MC12/MC16 | I05–I10/I14 |
| [C19: Clocks and timezone independence](requirements.md#c19) | Clocks and timezone independence | L01/L02/L08/L09 | MC01/MC02/MC05/MC12/MC13/MC16 | I01/I02/I04/I09/I10/I14 |
| [C20: Outage-path dependency audit](requirements.md#c20) | Outage-path dependency audit | L01/L07 | MC14/MC18 | I08/I14 |
| [C21: Deadman and failure-domain behavior](requirements.md#c21) | Deadman and failure-domain behavior | L09 | MC05/MC09–MC12/MC16 | I09–I11/I14 |
| [C22: Privacy and security boundaries](requirements.md#c22) | Privacy and security boundaries | L01/L03/L05/L08/L10 | MC01–MC20 | I01/I05/I08/I09/I11–I13 |
| [C23: Upgrade compatibility and rollback](requirements.md#c23) | Upgrade compatibility and rollback | L03/L08/L10 | MC01–MC20 | I05–I07/I09/I13/I15 |
| [C24: Authority traceability and operator inspection](requirements.md#c24) | Authority traceability and operator inspection | L10 | MC19 plus inventory | I12–I15 |
| [C25: Standalone Monitor and mode transitions](requirements.md#c25) | First delivery and paired compatibility | L01/L02/L03/L07/L08/L09/L10 | MC02/MC04/MC05/MC14/MC16/MC19 | I04/I05/I08–I10/I12–I15 |

Use [TRACEABILITY](../TRACEABILITY.md) for system acceptance and complete failure inventory. [Usefulness trials](usefulness.md) test whether the design helps operators/family; those trials are not substitutes for conformance or release authorization.
