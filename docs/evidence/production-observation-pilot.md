# Production Spine observation pilot

On 27 November 2026 at 08:24:34 UTC the `agent` user manager on `cortext1` started `pulse-monitor.service`. The unit is enabled at the user's default target, login lingering is enabled, and systemd restarts the process after failure. Monitor polls every five seconds. The command selects the in-process fake primary and every alert route is disabled. Heartbeats are disabled.

The private release directory is `~/.local/share/pulse-monitor/releases/3e33605182b7d928106cf351e409c8e69d4b42f3fb5a9606ec26d49b342fe681/`. The directory name is the verified SHA-256 of the installed tar archive. The service uses the host's `/usr/bin/python3` and jsonschema 4.10.3. Its config and route policy live in `~/.config/pulse-monitor/`. The SQLite store and archive are separate from Spine and from the WhatsApp trials, under `~/.local/share/pulse-monitor/`.

| Observation | Startup verification |
|---|---|
| Spine worker | The process binding selects `prod-spine-worker.service`. The production worker's state directory supplies `/var/lib/prod-spine/worker/health.json`. The probes reported `PROCESS_RUNNING` and `PRODUCER_UP`. |
| Gateway, clock and disk | The gateway system unit was running and the loopback port was reachable. The kernel clock was synchronized and Monitor reported `STORAGE_OK`. |
| Delivery coverage | The inventory contains both active WhatsApp targets found by querying the production Spine registry read-only. No qualified current assessment files were identified. Both rows reported `UNKNOWN / ROUTE_EVIDENCE_INCOMPLETE`. Qualify the route evidence publisher and bind its files before relying on delivery health or enabling alerts. |
| Persistence and dispatch | Three bootstrap cycles ran before systemd started Monitor on the same store. At 08:24:50 UTC seven evaluations across two Monitor boots had published, live inspection returned `OK / OBSERVED`, and the database contained zero notices and zero attempts. Spine was `ALIVE / READY`. Overall status was `DEGRADED`. |

Run these commands as `agent` on the host. The health inspection reads committed observations.

```sh
systemctl --user status pulse-monitor.service
release="$HOME/.local/share/pulse-monitor/releases/3e33605182b7d928106cf351e409c8e69d4b42f3fb5a9606ec26d49b342fe681"
/usr/bin/python3 -IB "$release/scripts/pulse" inspect health --config "$HOME/.config/pulse-monitor/monitor.json"
```

To stop the pilot and disable automatic startup, use `systemctl --user disable --now pulse-monitor.service`. The private store retains its evidence. Use `systemctl --user enable --now pulse-monitor.service` to resume with the same store.

## Evidence Spine already records

On 27 November 2026 at 16:35 UTC, two read-only snapshots of the running production worker's ledger on `cortext1` covered the same two active WhatsApp targets as the pilot configuration. The worker ran Spine `0.13.1+a3f231d`. Counts below cover retained ledger history. The due count applies only to work already generated.

| WhatsApp target | Active policies with schedules | Generated work (eligible / succeeded / cancelled) | OpenClaw attempts (succeeded / failed) | Latest successful handoff (UTC) |
|---|---:|---:|---:|---|
| `caleb-loop-whatsapp-target` | 26 | 92 / 50 / 8 | 50 / 5 | 24 Nov 22:16 |
| `family-loop-whatsapp-target` | 157 | 58 / 101 / 29 | 101 / 11 | 27 Nov 10:30 |

- **Scheduling.** Join `notification_schedules.policy_id` to `notification_policies.policy_id` for the configured schedule and target. Each generated reminder in `work_instances` carries its own `delivery_target_id`, eligibility time, status and optional next-attempt time. Neither route had eligible work due by both the eligibility and retry clocks at inspection. Detecting a missed generation requires comparing expected occurrences with generated work.
- **Dispatch.** Join `side_effect_attempts.work_instance_id` to `work_instances.work_instance_id` and select the OpenClaw adapter. Spine records the attempt start before the external write, and records completion time, outcome and reason when available. Retry attempts count separately. Caleb-loop had five historical gateway CLI timeouts. Family-loop had nine timeouts and two transient gateway errors.
- **Delivery.** Every successful attempt on both routes carried `openclaw_delivered`, a provider reference and a response hash. The deployed adapter assigns that result after a successful gateway command returns a usable reference. This is evidence of provider handoff. Receipt by a group member or device remains unverified by these records.

The worker health file reports service-wide readiness and cycle progress. Both routes still have unbound scheduling, dispatch and delivery sources in Monitor. The next step is to qualify a read-only assessment that compares expected work with observed progress and preserves uncertainty during quiet periods. Re-reading an old handoff cannot establish fresh delivery capability. At inspection the pilot was active with the fake primary, all alert routes and heartbeats disabled, and zero Pulse notices or attempts.

## Overdue alert staging on 29 November 2026

The staged overdue release archive had SHA-256 `5a466cae26cb9a615da5a5999657e4b853cd2f99558878ec2e792da4f2d6a848`. A single poll under `agent` read the two production targets with the fake primary and reported `QUIET` and zero attempts. The private destination matched the staged operator route's digest. The existing shared sender passed its local binding checks without a gateway call, and the kernel clock reported synchronized. Heartbeats were disabled. The live overdue service was inactive at staging.

The operator subsequently approved ongoing use of Spine's shared OpenClaw identity under Linux `agent` for this alert, including shared gateway permissions and revocation. The dedicated live policy enables only `overdue-caleb-loop` for openings and resolutions. Its authorization runs until revoked (the MC15 expiry is 31 December 9999). At 16:35:43 UTC the login-user manager reported `pulse-overdue.service` active and enabled with zero restarts. The live poll was quiet, the live outbox held zero notices and attempts, the general pilot had zero enabled alert routes, and heartbeats were off.
