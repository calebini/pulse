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
