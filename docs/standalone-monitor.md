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

The [MC14 inventory fixture](../contracts/examples/valid/runtime-config.inventory-all-null.json) illustrates the three profile bindings and an inventory with no route-stage sources. Set the configured paths and remove any unneeded gateway binding when preparing the foreground test. The [MC15 fixture](../contracts/examples/valid/approved-route-policy.json) illustrates the private policy shape. A fake handoff needs an enabled fake binding and a current approval interval. Service-route evidence and other deferred profiles are reported as unknown during foreground polling.

```sh
python3 -B scripts/pulse run --config /path/to/config/monitor.json --bootstrap --cycles 3
python3 -B scripts/pulse inspect health --config /path/to/config/monitor.json --json
python3 -B scripts/pulse run --config /path/to/config/monitor.json
```

Use `--bootstrap` for the first start with a new state directory. Later starts reuse that state. Replay and foreground stores have separate identities, so synthetic notices and evidence cannot supply foreground incident history. The command prints one JSON record per completed cycle, with probe outcomes and fake handoffs. When `--cycles` is omitted, use Ctrl+C or SIGTERM to stop the foreground process.

The default cadence is five seconds. A probe has up to two seconds within the four-second collection deadline. A probe that exceeds its deadline produces `TIMEOUT`. At startup, timestamp-dependent claims wait for stable synchronized clock samples. A live worker can still report `DOWN` through its health file. Missing or stale file evidence yields `UNKNOWN` readiness. A previously confirmed outage can remain open during that gap.
