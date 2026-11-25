# Requirement traceability

The HLD H2 owns system acceptance requirements; leaf clauses refine bounded behavior. This matrix connects requirement → HLD → Leaf Specification → Machine Contract → Interface Specification → Conformance Requirement. Ranges include every intervening ID. [Leaf index](leaves/INDEX.md), [contract index](../contracts/INDEX.md), [interface index](interfaces/INDEX.md) and [conformance index](conformance/INDEX.md) resolve each ID to its authoritative artifact. No requirement is marked passed here; exact execution state/evidence belongs to the implementation plan.

| Requirement | HLD | Leaf | Machine Contract | Interface | Conformance |
|---|---|---|---|---|---|
| R01 | H1/H3/H9 | L01/L07/L09 | MC01/MC05/MC18 | I01/I08–I11/I14 | C02/C20/C21 |
| R02 | H8/H9 | L01/L08/L10 | MC01/MC05/MC14 | I01/I08/I09/I14 | C19/C20 |
| R03 | H4 | L01/L02/L10 | MC01–MC03/MC14/MC17 | I01/I02/I04/I13 | C03/C05/C06/C23 |
| R04 | H4 | L02 | MC02/MC03 | I04 | C05/C06 |
| R05 | H4/H6 | L02/L05 | MC02/MC03/MC08/MC15 | I04/I07/I13 | C05/C12 |
| R06 | H4/H6 | L05/L09 | MC08/MC15/MC18 | I07/I08/I11/I13 | C12/C21 |
| R07 | H4/H6 | L05 | MC08/MC15 | I07/I13 | C12/C13 |
| R08 | H5/H6 | L04/L05/L06 | MC06–MC10 | I06/I07 | C09/C12/C13/C15 |
| R09 | H3/H9 | L01/L07/L09 | MC01/MC05/MC12/MC18 | I02/I08–I11 | C02/C20/C21 |
| R10 | H7 | L02/L04 | MC02/MC03/MC13/MC14 | I04/I06 | C10/C19 |
| R11 | H6/H7 | L05/L06/L08/L09 | MC05/MC09–MC12/MC16 | I07–I11 | C14/C15/C21 |
| R12 | H6/H8 | L05/L08/L10 | MC05/MC09/MC15/MC18 | I08/I09/I11/I13 | C22 |
| R13 | H3/H8 | L01/L07/L08/L09/L10 | MC01–MC20; native exceptions I02/I14 | I01–I15 | C01/C23/C24 |
| R14 | H4/H8 | L01/L02/L10 | MC01–MC05/MC14/MC17/MC20 | I01/I04/I09/I15 | C01/C04/C05/C23 |
| R15 | H1/H3 | L01/L03/L07 | MC01/MC14/MC18 | I01/I08/I14 | C02/C20 |
| R16 | H3/H7/H9 | L08/L09 | MC05/MC12/MC16/MC18 | I09–I11/I14 | C20/C21 |
| R17 | H6 | L05/L06/L09 | MC08–MC11/MC18 | I07/I08/I11 | C13–C16 |
| R18 | H7 | L04/L05/L06/L09 | MC06/MC08/MC11/MC13/MC16 | I06–I11/I13 | C11/C12/C14 |
| R19 | H6/H8 | L05/L10 | MC08/MC14/MC15 | I07/I13 | C12/C22 |
| R20 | H1/H10 | L01/L03/L09/L10 | MC04/MC14/MC19 | I05/I12/I14 | C02/C20/C24 |
| R21 | H9 | L01–L10 | MC01–MC20 | I01–I15 | C02–C23; failure matrix below |
| R22 | H3/H11 | L01–L10 | MC01–MC20 | I01–I15 | C01/C24 |
| R23 | H8/H11 | L03/L06/L09/L10 | MC04/MC06–MC12 | I05–I11/I15 | C07/C08/C18/C23 |
| R24 | H11/H12 | L10 | MC19; evidence manifest is harness data | I12/I15 | C24; U01–U04 separately |
| R25 | H3/H4/H9–H11 | L01/L02/L03/L07/L08/L09/L10 | MC02/MC04/MC05/MC14/MC16/MC19 | I04/I05/I08–I10/I12–I15 | C01/C02/C17/C21/C24/C25 |

The first delivery applies the Monitor clauses of R01–R25. R09 includes local gateway detection in standalone. Its independent reporting guarantee and the paired parts of R11/R16 are deferred. C25 specifies the absence of heartbeat work and the precise limits of outage coverage in standalone. The paired cases of C14, C17, C19, C21 and C25 remain in the spec family for later qualification.

## Complete failure-matrix coverage

Each failure is defined once in HLD H9; the owning leaves carry its contracts/interfaces above and in their headers.

| HLD failure | Leaf | Conformance |
|---|---|---|
| F01 | L01/L02/L04 | C04/C05/C06/C09 |
| F02 | L01/L02 | C02/C03 |
| F03 | L01/L02 | C04/C07 |
| F04 | L01/L10 | C01/C04/C23 |
| F05 | L01/L07/L09 | C16/C20/C21 |
| F06 | L06/L07 | C15/C16 |
| F07 | L01 | C03 |
| F08 | L08/L09 | C17/C21 |
| F09 | L01/L08/L09 | C03/C17/C21 |
| F10 | L03/L09 | C08/C18 |
| F11 | L03/L06/L09 | C08/C18 |
| F12 | L10 | C12/C23 |
| F13 | L01/L03/L10 | C18 |
| F14 | L01/L02/L09 | C19 |
| F15 | L01/L07/L10 | C19/C20 |
| F16 | L06/L08/L09 | C16/C17/C21 |
| F17 | L02/L06/L09 | C05/C15/C16 |
| F18 | L08/L09 | C17 |
| F19 | L09 | C18/C21 |
| F20 | L09 | C18/C21 |
| F21 | L06/L09 | C15/C16/C21 |
| F22 | L09 | C21 |
| F23 | L01/L02 | C06 |

## Every artifact has a conformance owner

| Artifact scope | Required conformance |
|---|---|
| HLD H1–H12 / R01–R25 | C02–C25, matrices above |
| All ten leaves | Each leaf header and C01–C25 index; no unowned implementation unit |
| MC01–MC20 schema/fixture shape | C01, per-fixture manifest |
| MC01/MC17/MC20 source semantics | C03/C04/C06 |
| MC02/MC03 aggregation semantics | C05/C06/C10 |
| MC04 artifact semantics | C07/C18 |
| MC05/MC16 authentication/progress | C17/C19/C21 |
| MC06/MC07/MC13 incident/recovery | C09–C11 |
| MC08/MC14/MC15 routing/config | C12/C13/C22/C23 |
| MC09/MC10/MC11/MC18 delivery | C08/C14–C16 |
| MC12 deadman observation | C18/C19/C21 |
| MC19 inspection | C24/C25 |
| I01–I15 | Each interface acceptance clause + C01/C23/C24; native exceptions explicitly reasoned |
| D01–D05 | C24 authority/dependency preservation plus associated leaf conformance |

## Preservation of task coverage

H1–H12 cover purpose, principles, context, topology, trust/failure boundaries, deployment, ownership/dependencies, health/readiness/capability, probe/incident/routing/outbox/heartbeat/recovery flows, storage/auth/privacy/clocks/retention/observability, upgrades/compatibility/rollback, phased testing/implementation, alternatives/decisions and open defaults. H3 combines component and deployment topology in one diagram; the diagram labels separate environments, host placement, disk and credential ownership. All eleven requested diagram views remain represented by ten diagrams.

The leaf index explicitly maps every candidate area. The contract index covers all fifteen minimum contract areas plus acknowledgement, pinned legacy input, normalized transport, inspection and semantic integration result. Interfaces cover all requested boundaries; I09/I10 deliberately split transport from admitted observation. The C01–C25 inventory covers all requested conformance dimensions, and F01–F23 includes every specified failure plus masked integration failure. D01 covers optional read-only presentation. L01 covers activity and control-file probes, and L03 covers the artifacts they contribute to.
