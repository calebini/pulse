# D06 — Declare the required service routes in Monitor configuration

Selected on 25 November 2026 for standalone Monitor. The deployment declares its expected service routes and the evidence sources for each in versioned Monitor configuration. An operator can see which routes a claim of service availability covers. A silent route remains part of the assessment. A profile may interpret source evidence, but the deployment controls which routes are required.

Monitor can operate with incomplete evidence and heartbeats disabled. Positive service-capability and recovery claims require qualified evidence for the affected routes. Pulse uses a separate policy to authorize its own alert destinations.

[Configuration admission](../leaves/governance.md) · [Capability evaluation](../leaves/health.md) · [Two-route acceptance case](../conformance/requirements.md#c05)
