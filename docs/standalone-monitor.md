# Run the standalone Monitor replay

This first implementation runs the R7 service-wide incident path on synthetic observations. It reads an admitted MC14 configuration, its MC15 policy and a finite timeline. It evaluates the configured service routes, commits incidents and notification intents to SQLite, publishes immutable MC04 generations, and hands eligible notices to an in-process fake primary transport. Health inspection identifies each result as synthetic and reports off-host monitoring as disabled.

## Run the two-route outage

Run these commands from the project root on Linux or macOS with Python 3.10 or later and the dependency in [requirements.txt](../requirements.txt) available in a dedicated environment. The demo creates its files beneath a new private directory.

```sh
workdir=$(mktemp -d)
python3 -B scripts/pulse demo "$workdir/scenario"
python3 -B scripts/pulse inspect health --config "$workdir/scenario/config/monitor.json" --json
```

The first of 14 five-second samples reports a fatal producer failure. The remaining samples establish 60 seconds of satisfactory evidence from the semantic producer and both configured service routes. Expect one incident, an `OPEN` fake handoff and a `RESOLVED` fake handoff. The final synthetic snapshot reports service health `UP` and off-host monitoring `DISABLED`. Alert delivery can remain `UNKNOWN` because these receipts only describe the fake handoffs.

## Run a different timeline

```sh
python3 -B scripts/pulse config validate --file /path/to/config/monitor.json
python3 -B scripts/pulse replay --config /path/to/config/monitor.json --input /path/to/cycles.json --bootstrap
python3 -B scripts/pulse replay --config /path/to/config/monitor.json --input /path/to/later-cycles.json
```

Use a private config directory, a separate producer directory and a new state directory. The archive may live under the state directory. The parent of the state directory must already exist. Configuration, policy and timeline files must be private, readable regular files owned by the process user or root. The bootstrap flag reserves fresh locations for the replay database and archive. Subsequent invocations reuse the same state and begin a fresh Monitor boot. Continue with later evidence to preserve the original episode, handoff history and recipient budgets.

The timeline is a UTF-8 JSON array of 1–1,024 frames, up to 8 MiB. Each frame contains a UTC `at` timestamp ending in `Z`, a strictly increasing integer `offset_ms` and an `observations` object keyed by configured check ID. Omitted checks produce missing evidence. The generated `cycles.json` illustrates each input shape.

- The semantic file profile accepts the native MC17 Spine health shape. A fresh UP record supplies semantic readiness and its own successful-work token.
- A service-route file profile accepts a synthetic MC03 producer assessment for its configured route. The fixture build `spec-fixture-v1` models one newly completed assessment per advancing producer ID. The inventory determines which checks cover scheduling, dispatch and provider evidence.
- Process, reachability and clock checks accept scoped synthetic MC01 observations with the exact digest of the configuration bytes. The demo uses `gateway.reachable` for TCP reachability. A successful TCP observation cannot establish semantic gateway readiness. The first supplied kernel-clock PASS may represent an already-stabilized clock. Later clock discontinuities invalidate timestamp evidence and suspend fake dispatch pending a stable baseline.

Active primary bindings use `fake-primary-v1`. The replay never resolves destination or credential references. Local MC04 generations and the SQLite store retain the evidence across restarts. On archive failure the summary reports `publication=UNAVAILABLE`, evaluation and eligible fake handoffs continue, and the process exits 3. Once the archive is available, the next invocation reconciles pending generations in commit order. Health inspection checks the generation and its digest against the latest committed database evaluation.

For the implementation boundary and remaining work, see the [implementation plan](implementation-plan.md). The [runtime](../specs/leaves/runtime.md), [storage](../specs/leaves/storage.md) and [incident](../specs/leaves/incidents.md) specifications define the full standalone behavior.

## Verify the checkout

```sh
PYTHONPATH=src python3 -B -m unittest discover -s tests
python3 -B scripts/validate_spec.py
```

## Poll the host in the foreground

The first foreground implementation targets Linux. It reads the configured Spine health file, queries the system-scope `spine-worker.service` with read-only `systemctl show`, and uses the kernel clock synchronization state with a monotonic timer. Test the command from a private work directory with an isolated configuration and fresh state and archive paths. Use MC14 with `heartbeat.enabled=false` and a private MC15 policy whose enabled primary bindings use `fake-primary-v1`. Give Monitor read access to the health file under a trusted directory. This slice accepts file owners matching the Monitor UID or root.

The [MC14 inventory fixture](../contracts/examples/valid/runtime-config.inventory-all-null.json) illustrates the three profile bindings and an inventory with no route-stage sources. Set the configured paths and remove any unneeded gateway binding when preparing the foreground test. The [MC15 fixture](../contracts/examples/valid/approved-route-policy.json) illustrates the private policy shape. A fake handoff needs an enabled fake binding and a current approval interval. Use the two-route fixture to add delivery evidence as described below.

```sh
python3 -B scripts/pulse run --config /path/to/config/monitor.json --bootstrap --cycles 3
python3 -B scripts/pulse inspect health --config /path/to/config/monitor.json --json
python3 -B scripts/pulse run --config /path/to/config/monitor.json
```

Use `--bootstrap` for the first start with a new state directory. Later starts reuse that state. Replay and foreground stores have separate identities, so synthetic notices and evidence cannot supply foreground incident history. The command prints one JSON record per completed cycle, with probe outcomes and fake handoffs. When `--cycles` is omitted, use Ctrl+C or SIGTERM to stop the foreground process.

The default cadence is five seconds. A probe has up to two seconds within the four-second collection deadline. A probe that exceeds its deadline produces `TIMEOUT`. At startup, timestamp-dependent claims wait for stable synchronized clock samples. A live worker can still report `DOWN` through its health file. Missing or stale file evidence yields `UNKNOWN` readiness. A previously confirmed outage can remain open during that gap.

### Bind required route files

Declare each required service route in MC14 `service_routes` and map its three stages to qualified FILE bindings. The foreground reader supports `service-route-assessment-v1` for an end-to-end producer that measures scheduling, dispatch and provider delivery. Pin each source path to the publisher when preparing the configuration. Use the [two-route MC14 example](../contracts/examples/valid/runtime-config.two-routes.json) for the binding shape.

The foreground reader accepts MC03 1.0.0 service assessments from the pinned publisher profile. It requires `provenance.component=producer`, `basis=OBSERVED`, `build_id=service-route-assessment-v1`, and the configured host and service. It selects the single row for the route bound to that file. An assessment must be current within 30 seconds, and a positive or negative capability claim must carry evidence references. The publisher issues a unique ID for every completed assessment and advances `assessed_at` with it. Repeated reads of the same assessment cannot advance recovery. The [MC03 example](../contracts/examples/valid/delivery-capability.producer-a.json) illustrates the shape with replay provenance. Qualification of a production publisher and its file ownership settings remains a deployment gate.

A missing, stale or rejected required file leaves the route visible with a coverage gap. For example, an available route and a silent route give a `PARTIAL` service assessment with individual rows `AVAILABLE` and `UNKNOWN`. After the silent route returns, Monitor requires a full new recovery window across all affected routes.

### Reload the configuration

Atomically replace the private configuration or policy file. For a coordinated config and policy update, write the new policy at a fresh private path first, then atomically replace the config with one that references it. Monitor admits the pair between polls, and each cycle uses a single immutable snapshot. Active config digests and reload results appear in the cycle output. An invalid edit or a timeout leaves the prior configuration and collection schedule active. Changes to the host, monitored service, state directory or archive root require a new invocation and compatible store. A change to the configured evidence binding resets the recovery window for the affected incident.

Before dispatch, Monitor confirms that the policy file still matches the admitted policy. If the file changed during collection or became unreadable, fake dispatch waits for a subsequent admitted cycle.

### Verify recovery after a Monitor restart

Run the restart test from the project root. It launches two foreground Monitor processes against a shared private store and uses test files for Spine and both service routes. The test stops the first process with SIGTERM during the outage. The replacement holds the same incident open while one route remains unavailable and verifies recovery once all required sources make progress. It uses a two-second poll interval and waits a full minute of real elapsed time for recovery.

```sh
PYTHONPATH=src python3 -B -m unittest discover -s tests -p test_foreground.py -k foreground_process_restart -v
```

The test checks the durable incident ID, both fake receipts, the recovery witnesses and the disabled off-host status. [Verification record](evidence/foreground-step3.json)
