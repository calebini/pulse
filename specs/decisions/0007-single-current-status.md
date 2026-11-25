# D07 — Allow one optional current-status notice per incident and route

Selected on 25 November 2026 for standalone Monitor. A newly approved destination may receive a summary of an ongoing incident if the logical route still has its one current-status slot. Creating the intent consumes that slot for the episode. Restart, policy reload, destination replacement and same-episode relapse preserve it.

This bounds unsolicited handoff traffic and keeps retries tied to the original recipient. A later replacement can miss the immediate summary. Repeat handoff notices are deferred. Future incident updates and verified resolutions follow their own eligibility rules.

[Alert policy](../leaves/policy.md) · [Outbox](../leaves/outbox.md) · [Handoff acceptance cases](../conformance/requirements.md#c12)
