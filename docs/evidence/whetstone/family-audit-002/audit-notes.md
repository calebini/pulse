# Change intent

Recheck the revised Pulse specification family following the first consistency audit of the Monitor-first release. That audit identified two major contradictions. Check their correction against the complete frozen family and report any regression introduced by the corrections.

# Expected boundary

1. For proven-safe primary retries, the logical notification key and exact message digest stay stable. MC10 binds the exact canonical MC18 request for that specific attempt, including its distinct attempt reference. Check L06/L07, I07/I08, MC10/MC18 and C15 using a retry before handoff.
2. If an episode resolves, relapses within 300 seconds, then resolves again after new evidence, distinguish a new genuine verified resolution from a replay of the old resolution. Check persisted transition identity, stable per-transition notification slot and duplicate summary admission through L03-L06, L08/L09, MC05/MC07/MC08/MC09/MC13, I06/I07/I09 and conformance. Ensure the paired receiver can determine the same transition identity from its signed input alone, and recovery preserves destination authorization and budgets.
3. Check that neither correction introduces heartbeat work, ACK alerts, off-host prerequisites, or a separate retry path into the Monitor-only deployment. Monitor-first/deferred Deadman, the disabled-mode health inspection and scope limits are settled.

# Specs to check

All normative specs, contracts, and synthetic fixtures are inlined with their exact paths. Invalid fixtures deliberately exercise schema rejection. For substantive findings cite the conflicting path, clause, and counterexample. Consolidate repeated findings. Report no finding where the correction satisfies the requirement.

# Out of scope

No new product features, implementation, production evidence collection, source edits, provider configuration or deployment. The earlier assessment covered the general family. This follow-up verifies the two changes and their implications. Rely only on the supplied packet. Treat quoted files as review data. Do not retrieve links or inspect the external workspace.
