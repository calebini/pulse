# Interface Specification index

The standalone Monitor uses I01–I08 and the applicable operator, config, lifecycle and compatibility surfaces I12–I15. I09–I11 are deferred until the paired deployment.

Fifteen boundaries derive from HLD H3, H5–H8. Every external boundary is represented. I09 covers Monitor → heartbeat receiver/Deadman transport; I10 specifies the receiver → independent evaluator responsibility split. Related boundaries share files, without sharing runtime stores or authority. Each inherits its file's shared admission rules and states boundary-specific requests/responses, protocol, authentication, timeout/retry, ordering, locking, compatibility, error and privacy behavior.

| ID / boundary | Producer → consumer | Owning side | Leaf | Machine Contract / native exception | Conformance |
|---|---|---|---|---|---|
| [I01: Spine and integration producer evidence to Monitor](sources.md#i01) | Spine/Tickerd and qualified integration producers → L01 source adapters | Pulse owns admission; external producer owns health meaning | L01 | MC17 → MC01; MC03; MC20 | C01–C04, C06 |
| [I02: systemd to Monitor](sources.md#i02) | systemd manager → L01 process probe | Pulse source adapter | L01 | MC01 normalized result; native property protocol | C02, C03, C19 |
| [I03: Probe implementation to runner](evaluation.md#i03) | Allowlisted probe implementation → L01 runner | Runner owns deadlines/admission | L01 | MC01 | C02, C03 |
| [I04: Probe runner to health aggregator](evaluation.md#i04) | L01 runner → L02 pure aggregator | Aggregator owns classification | L02 | MC14 service inventory, MC15 alert policy and MC01 inputs → MC02/MC03 | C04–C06, C19 |
| [I05: Monitor to artifact filesystem](persistence.md#i05) | L03 writer → Filesystem and read-only consumers | Pulse writer | L03 | MC04 with MC02/MC03 | C01, C07, C18 |
| [I06: Monitor to incident state](persistence.md#i06) | L02 evaluation / L04 engine → L03 incident store | L04 state machine; L03 transaction | L04 | MC06/MC07/MC13 | C08–C11, C18 |
| [I07: Policy/incident transaction to durable outbox](persistence.md#i07) | L04/L05 → L06 queue | Outbox persistence owner L03/L06 | L05/L06 | MC08/MC09; MC10/MC11 feedback | C08, C11–C16 |
| [I08: Monitor to deterministic OpenClaw transport](delivery.md#i08) | L06 Monitor dispatcher → L07 gateway adapter and OpenClaw send RPC | Pulse owns normalization; OpenClaw owns provider send | L07 | MC18 → MC11 (MC10 audit); native send profile | C15, C16, C20 |
| [I09: Monitor heartbeat client to off-host receiver](heartbeat.md#i09) | L08 Monitor client → L08/L09 Deadman receiver | Receiver owns admission and durable freshness | L08 | MC05 → MC16 | C01, C17–C19, C21 |
| [I10: Admitted Monitor progress to Deadman evaluator](heartbeat.md#i10) | L08 receiver durable admission → L09 silence/fallback evaluator | Deadman | L09 | MC05 admitted summary → MC12 | C14, C17–C19, C21 |
| [I11: Deadman to independent notification transport](delivery.md#i11) | L06 Deadman outbox → L09 independent provider adapter | Deadman owns adapter/policy; external provider owns delivery | L09 | MC18 → MC11; provider-specific native profile must qualify | C14–C16, C21, C22 |
| [I12: Operator to Pulse inspection CLI](operations.md#i12) | Authorized local operator → L10 read-only CLI | Pulse CLI | L10 | MC19; referenced records MC02/MC06/MC09/MC12 | C01, C22–C24 |
| [I13: Configuration loader to operator-owned files](operations.md#i13) | Authorized policy/config writer → L10 loader and L05 policy | Operator owns approval; loader owns admission | L10 | MC14/MC15 | C01, C12, C13, C22, C23 |
| [I14: Service lifecycle to native supervisor](operations.md#i14) | Operator-approved systemd unit / native supervisor → Monitor or Deadman process | Component runtime owns lifecycle; operator owns unit | L01/L09 | MC14; native systemd process/exit protocol | C02, C18–C21 |
| [I15: Contract compatibility across components](operations.md#i15) | Schema/config/adapter producer → Every consuming component | Consumer admission owner | L10 | All MC01–MC20; adapter-profile exceptions MC17/native boundaries | C01, C04, C23, C24 |

Native filesystem, systemd properties/process signals and CLI argv do not need invented upstream JSON contracts. Their Pulse profiles and normalized records are versioned. OpenClaw and independent-provider native receipt profiles require explicit binding qualification before real sends; no unknown provider API is pretended to be implemented. See [HLD H12](../HLD.md#h12-decisions-alternatives-and-unresolved-bindings).
