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

### Exercise the OpenClaw sender offline

Run the local qualification tests from the project root. They prepare private test destinations and exercise the foreground dispatcher with the checkout's local gateway executable. The executable accepts the OpenClaw `gateway call send` argument shape and returns a synthetic message ID. It uses only local computation.

```sh
PYTHONPATH=src python3 -B -m unittest discover -s tests -k openclaw -v
```

The suite records simulated handoffs in a private file separate from Monitor's store. It exercises lost replies, a hard exit between dispatch and receipt commit, a real 10-second subprocess timeout, capped safe retries and malformed or oversized responses. The restart trials clear the simulated gateway cache and advance Monitor's clock six minutes. All messages and receipts in these trials are synthetic.

The local test profile admits the optional WhatsApp result field `toJid` when the reply identifies its channel as `whatsapp` and the field exactly matches the resolved destination. If the reply also supplies `to`, both fields must match. Monitor checks the group identifier in memory. A matching reply with a meaningful provider message ID yields `ACCEPTED` and preserves the ID's case. A mismatch yields `UNKNOWN / GATEWAY_RESULT_INVALID` and freezes automatic replay across restart. The staged operator route still requires live sender qualification. [WhatsApp route findings](evidence/openclaw-whatsapp-operator-route.md)

Use `inspect outbox --show` to read a rehearsal attempt's outcome and reason. A timeout gives `UNKNOWN / GATEWAY_TIMEOUT`. An attempt interrupted before receipt commit gives `UNKNOWN / INTERRUPTED_ATTEMPT` after restart. Both keep the original handoff uncertain and freeze automatic replay. A launcher failure gives `SAFE_RETRY / NOT_INVOKED` and consumes one of the three attempts. The incident view lists routes with uncertain delivery.

For a manual foreground rehearsal, use an isolated test configuration with `heartbeat.enabled=false`. In its MC15 policy, use `profile_id=openclaw-local-test-v1`, `credential_ref=local-test`, a test channel and a current approval on each enabled primary. Place the synthetic destination text in a private 0600 file named for its `destination_ref` under `test-destinations/` beside the policy. Set `destination_digest` to `sha256:` followed by the lowercase SHA-256 of those exact UTF-8 bytes. Use a single printable line without a trailing newline.

```sh
python3 -B scripts/pulse config validate --openclaw-local-test --file "$config"
python3 -B scripts/pulse run --openclaw-local-test --config "$config" --bootstrap --cycles 3
```

The foreground summary reports `OPENCLAW_LOCAL_TEST` and a per-cycle attempt count. The outbox records the redacted message, the digest of the complete request committed before execution and the normalized synthetic receipt. The production profile has a different binding identity and requires target-host qualification. Replay continues to admit the in-process fake alone.

### OpenClaw operator trial on cortext1

The foreground command selects the live sender only with `--openclaw-trial`. Its default is the fake primary. Use `scripts/pulse config validate --openclaw-trial --file "$config"` to check an assembled MC14/MC15 pair offline. The private pending route fragment still needs an actual approval window before it can form part of a valid MC15. A disabled route produces zero attempts.

For the separately authorized trial, use a new private state directory, disabled heartbeats, and the approved `operator-whatsapp-test` route. The live sender runs as `agent`, checks the pinned launcher, release, loopback configuration and configured WhatsApp group, and resolves the protected `caleb-loop` file under `~/.pulse-qualification/whatsapp-operator/`. The CLI reads the existing shared credential through its protected OpenClaw configuration. Monitor reads back the approved policy and checks its digest and validity interval before invoking the sender.

The trial store reserves one labeled opening and one verified resolution for the same incident. The reservations survive restart. Continue the same trial with the same store. The foreground report identifies `OPENCLAW_TRIAL` and shows the number of attempts. Inspect the outbox for receipts and independently verify receipt of both messages in the group. Disable the route at the end of the window. [Trial binding and host evidence](evidence/openclaw-whatsapp-operator-route.md)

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

## Inspect an incident or a fake handoff

Run these commands with the configuration that identifies the Monitor store. Each list is an MC19 JSON page of up to 100 opaque references. Open a reference with the same command and `--show` to read its current redacted details.

```sh
scripts/pulse inspect incidents --config "$config" --json
scripts/pulse inspect incidents --config "$config" --show "$incident_ref"
scripts/pulse inspect outbox --config "$config" --json
scripts/pulse inspect outbox --config "$config" --show "$outbox_ref"
```

The incident view includes the episode ID, revision, state, severity, and times. Its `conditions` list shows each contributing class and scope, the current status, the last problem reason and an evaluation reference. For example, one episode can show `process / spine.process / SATISFACTORY` and `delivery / reminders-b / FAILING`. The episode stays open. A condition with missing evidence shows `UNKNOWN`. Once the contributing checks are satisfactory, the episode can enter its coordinated recovery window. A changed participating binding starts a fresh window.

Monitor groups semantic, delivery, process, evidence, gateway, integration and storage conditions for one configured host and service. Each eligible primary route shares the episode’s opening, escalation and update budgets across those conditions. A verified all-clear is eligible once per recovery revision and reached, currently authorized destination. A condition-specific suppression applies to a grouped notice when its active contributors are all covered. A host or service suppression applies to the whole group. Inspection reconstructs older episodes from retained observations when the condition summary predates this feature.

An outbox notice shows the episode and logical route, notice kind, slot, attempt count, and each attempt’s outcome. A decision reference explains why a route or slot was blocked at selection time. The reported evaluation time gives context when Monitor has stopped. The views read the committed database and remain available while the archive is offline.

Use `--limit N` and pass the returned `next_cursor` to `--cursor` for another page. If membership has changed, the CLI returns `INVALID_OR_STALE_CURSOR` and exit 2. Start a fresh list to see the new membership. Exit 3 indicates an unavailable store, 4 an incompatible version, and 5 a timeout.

During a persistent open outage, the fake primary can receive an UPDATE after the configured interval for its audience. The defaults are six hours for operators and 24 hours for family. Monitor retains update slots and delivery budgets across restarts and waits a full interval of observed impairment after an observation gap. Under queue pressure, Monitor cancels unattempted queued updates first and records the reason for inspection.

## Retention and disk space

After a successful publication with a trusted clock, Monitor prunes the oldest eligible generations after seven days or when their combined file contents exceed 256 MiB. It protects the latest generation, active transitions and recovery observations. If protected evidence exceeds the cap, the cycle reports `retention.state=PRESSURE`. A new process rebuilds its archive index in batches of 16 generations per poll. An interrupted deletion resumes after restart. An unexpected file or content mismatch is reported locally for investigation.

Monitor keeps evaluation details associated with retained incidents. Resolved episodes become eligible for removal after 90 days. Open episodes, pending sends, uncertain attempts and the ordering evidence needed for late receipts remain protected. On restart, cleanup waits for the ten-minute destination budget window before retiring episode history. Replay and foreground summaries include the number of archived generations, evaluations and episodes pruned by the last sweep.

To check free space, add this binding under the admitted MC14 `source_bindings` array. It samples space available to the service account on both the state and archive filesystems under the usual probe deadline.

```json
{"check_id": "host.storage", "profile_id": "statvfs-1", "source_kind": "INTERNAL", "required": true}
```

Below 1 GiB available on either filesystem, the check reports `STORAGE_LOW`. Below 256 MiB it reports `STORAGE_CRITICAL`. A failed read reports unavailable evidence. The local probe result and the separate service delivery assessment are visible in the foreground cycle. [Local verification](evidence/retention-and-storage.json)


## Gateway and expected integration results

The `systemd-show-1` adapter can observe the system unit `openclaw-gateway.service`. A configured `tcp-reachability-1` check connects to the admitted loopback port and closes the socket. Use `gateway.reachable` for reachability. The semantic `gateway.ready` check stays unknown on a successful TCP connection until a readiness profile is qualified.

Use the FILE profile `integration-result-v1` with check ID `integration.<integration_id>`, an explicit UTC `expected_at`, and `grace_seconds` for one expected MC20 result. The source path binds the configured producer. The foreground adapter requires producer provenance with basis `OBSERVED`, build ID `integration-result-v1`, a matching integration ID and expected time, and a completion within the last 24 hours. Provision and qualify the actual publisher in the integration milestone.

A missing result before its deadline is visible as `INTEGRATION_NOT_DUE`. After the deadline it becomes an evidence gap. A structured failure with exit code zero still counts as an integration failure. The service-route assessment continues to use its own bound stage evidence. An invalid config reload also appears in incident inspection and the prior admitted pair continues to govern polling and dispatch.

## Two-minute overdue reminder alert

The `pulse overdue` command polls the production Spine ledger read-only at the pilot's configured interval. It monitors generated WhatsApp reminders for `caleb-loop-whatsapp-target` and `family-loop-whatsapp-target`. The only alert destination is the operator's `caleb-loop` group. Heartbeats must be disabled in Monitor's configuration.

Eligible, in-progress and failed reminders can open one incident when at least 120 seconds have elapsed since `work_instances.eligible_at_utc`. The retry schedule does not change that timestamp. The two routes share an incident while overdue work overlaps. A matching successful OpenClaw attempt with a recorded provider reference clears that reminder. Resolution goes to the recipient of the accepted opening after every tracked reminder has a confirmed handoff. Missing ledger evidence holds the incident open. Explicit cancellation retires work without claiming successful delivery. New incidents get new notice keys.

Use a dedicated private MC15 policy with a single `overdue-caleb-loop` operator route, classes `CRITICAL` and `RECOVERY`, no fallback or green pulse, and a current approval. Bind the WhatsApp primary to the exact digest of the staged `caleb-loop` destination. The default sender is `fake-primary-v1`. A local rehearsal can select a fixture with `--ledger PATH` and run a bounded number of polls with `--cycles N`.

The live service uses the [user unit](../deploy/pulse-overdue.service), `--live`, and profile `openclaw-overdue-caleb-loop-v1`. A dedicated production identity uses credential reference `pulse-overdue-gateway` and the private sender home `/etc/pulse/sender/`. An operator-approved exception for this ongoing alert can explicitly select the shared Spine identity with `agent-openclaw-local-config`. The MC15 policy records the approval for the chosen binding. The sender uses the pinned local launcher and checks the destination, local gateway, default WhatsApp account and current policy before invocation. A new live deployment needs its protected sender binding verified on the target. The trial policy and trial store are separate.

Install each release under `/opt/agent/pulse-<revision>` and point `/opt/agent/pulse` to that release. Both user services run as `agent`. The [Monitor unit](../deploy/pulse-monitor.service) reads `/etc/pulse/monitor.json` and its general route policy. The overdue unit also reads `/etc/pulse/overdue-route.json` and the private destination at `/etc/pulse/destinations/caleb-loop`. The main store is `/var/lib/pulse/pulse.sqlite` and the archive root is `/var/lib/pulse/artifacts/pulse/`. The overdue command creates its private outbox under the pilot state directory in `overdue-live` or `overdue-fake`. It records notice keys, attempts and receipts there and reports status changes to the journal. Stop just this alert with `systemctl --user disable --now pulse-overdue.service`.

### Sustained Spine worker downtime

The deployed alert unit also passes `--worker-down`. On each poll it reads Monitor’s committed observations from the main store. A fresh systemd observation of an inactive, failed or auto-restarting worker, or a fresh Spine health report of `DOWN`, counts toward the two-minute interval. Consecutive observations must cover 120 seconds on Monitor’s monotonic clock. An interrupted observation sequence, Monitor boot change, or an untrusted clock breaks that interval. A missing or stale source alone cannot establish downtime.

The worker alert uses the existing operator route and durable outbox. It works with an empty reminder queue or an unreadable Spine ledger. It emits one opening, or one worker update if an overdue reminder already has an accepted opening on the same incident. Recovery requires fresh evidence that the worker is running and reporting ready. Previously tracked overdue work must also clear before resolution. Heartbeats remain off.
