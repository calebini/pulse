# Read-only orientation evidence — 24 November 2026

The observations below informed the Pulse design. They cover source inspection and one runtime sample. Current service health, cause of failure and end-to-end notification delivery each require separate evidence.

## Spine and Tickerd health

| Evidence | Observation | Design implication |
|---|---|---|
| Spine `src/spine/runtime/tickerd_runner.py` | The worker constructs a Tickerd health sink and writes `health.json` in its configured state directory. | Monitor can read the public file independently of the worker process. |
| Tickerd `types.py` | The record carries `state` (UP, DEGRADED or DOWN), `is_ready`, `snapshot_ts_utc`, `max_health_age_ms`, `health_fail_mode`, `last_successful_cycle_id`, `last_failure_reason` and `health_age_ms`. The producer omits a version and delivery-capability field. | MC17 defines the accepted profile for this unversioned input. Delivery capability needs separate evidence. |
| Tickerd `health.py` and `config.py` | Freshness uses snapshot age. The producer defaults the maximum age to 5,000 ms and the fatal threshold to three cycles. | Pulse calculates age from the timestamp even when the producer reports `health_age_ms=0`. Pulse policy sets its own thresholds. |
| Tickerd `sinks.py` | The sink writes a temporary file and replaces `health.json`. | The reader checks the complete record and its freshness. File replacement alone gives no evidence of an `fsync` durability guarantee. |
| Tickerd `runner.py` and `kernel.py` | Reconciliation outcomes contribute to health. Fatal cycles can produce DOWN and exit code 2. | Monitor uses semantic health and requires fresh recovery evidence after a restart. |
| Service configuration and one read-only sample | The inspected worker depended on the gateway service and restarted on failure. At the sample it was restarting while the gateway was running. The worker's health record reported DOWN, `is_ready=false`, `fatal_threshold_exceeded` and no successful cycle ID. | Monitor must start independently of both services. The sample illustrates why gateway status, worker process status and worker readiness need separate observations. |

## OpenClaw delivery

| Evidence | Observation | Design implication |
|---|---|---|
| Spine `src/spine/adapters/openclaw.py` | The adapter builds gateway `send` arguments for the channel, destination, message and idempotency key. It parses stdout separately and requires a meaningful provider reference. | Pulse can use the same public operation through its own adapter. |
| OpenClaw `src/gateway/server-methods/send.ts` | The handler validates inputs, accepts an idempotency key, invokes the transport and returns a delivery result. Partial and failed outcomes take the failure path. | The source establishes the intended operation. Installed wrapper and provider behavior still need qualification. |
| OpenClaw `src/gateway/server-constants.ts` and `src/gateway/server-runtime-state.ts` | The inspected source uses a five-minute deduplication interval and a process-local map. | A repeated key can outlive the map or its entries. Pulse retains UNKNOWN when an attempt lacks a conclusive receipt. |

A supplied incident scenario described a wrapper reporting success while stderr contained a structured failure. Orientation established that a wrapper existed. Whether it produced the required evidence in that incident remains unverified. MC20 specifies the integration evidence that would let Monitor distinguish the two outcomes.

## Verification scope

Specification checks used offline schema resolution. An initial check accepted malformed dates when optional date-time support was absent. The bundled validator now supplies a strict RFC 3339 checker using the Python standard library. Specification archives must also exclude platform metadata sidecars, which caused a UTF-8 schema-loading failure during the initial transfer.

Diagram review during orientation was textual. Runtime inspection was read-only. The [implementation plan](../implementation-plan.md) records subsequent specification review and validation.
