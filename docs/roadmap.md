# Pulse roadmap

The [implementation plan](implementation-plan.md) records review and delivery status. The [High-Level Design](../specs/HLD.md#h11-rollout-upgrade-rollback-and-verification) defines rollout constraints.

1. Ratify the standalone Monitor scope. Deliver read-only probes, health evaluation, incident recovery, local evidence, configuration and inspection, and the durable notification outbox. Qualify this deployment with heartbeats explicitly disabled and a fake primary transport.
2. Qualify the OpenClaw sender and approved primary destinations. Verify how operators observe primary delivery failures. Qualify producer evidence before claiming service-delivery capability.
3. Run the applicable conformance checks and operator usefulness trials. In this deployment, loss of the host or Monitor can go undetected, and loss of the primary transport can prevent an alert from arriving.
4. Add Deadman in a later delivery. Select a separate host and provider, approve fallback destinations, qualify the authenticated heartbeat exchange and cross-host failure and recovery behavior, then arm the receiver.
5. Consider a separately approved 15-minute healthy-status message and a private dashboard after the artifact format stabilizes. Both consume Monitor's published evidence. An additional independent observer could later cover loss of Deadman itself.
