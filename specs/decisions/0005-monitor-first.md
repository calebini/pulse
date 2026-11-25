# D05 — Deliver standalone Monitor first

Deliver Monitor first with heartbeats disabled. Defer Deadman to a later deployment. This decision establishes the deployment order. The contract and runtime details await design ratification for the exact revision.

The first delivery provides the on-host evaluation, incident, artifact, inspection and primary notification paths. An explicit disabled heartbeat mode lets an operator deploy that service before choosing a separate host, receiver credential or independent provider. Missing receiver credentials on an enabled installation still indicate a configuration error. An established remote watcher continues its own silence policy if the sender is disabled locally.

Operators can use local records to diagnose gateway or delivery failure while the host remains accessible. Independent notification during gateway failure and detection of total Monitor or host loss require the paired deployment. The off-host architecture and its conformance obligations from D04 remain available for that later stage.

[HLD deployment and acceptance](../HLD.md) · [L10 configuration admission](../leaves/governance.md) · [C25 acceptance](../conformance/requirements.md#c25)
