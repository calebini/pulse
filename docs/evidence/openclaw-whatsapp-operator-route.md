# Disabled WhatsApp operator test route

On 26 November 2026 the operator requested preparation of the `caleb-loop` group on `cortext1`. The staged route is `operator-whatsapp-test`, audience `operator`, channel `whatsapp`, classes `CRITICAL` and `RECOVERY`, with `enabled=false`. Heartbeats remain disabled in the intended Monitor profile and Deadman remains deferred. [Target-host inspection](openclaw-target-host-20261126.md)

## Private staging

The host's Spine provisioning records `06-group-caleb-loop.json` and `09-route-caleb-loop.json` in run `spine-production-20260921T085952Z` link the active named group to the active WhatsApp target `caleb-loop-whatsapp-target`. The exact stored group JID matched an entry under the enabled WhatsApp `default` account. Its group setting was `listenOnly=false`. This establishes a destination mapping. Pulse trial authorization is separate.

Under the SSH account on the target, `~/.pulse-qualification/whatsapp-operator/` contains the private UTF-8 destination file `caleb-loop` and the MC15 route fragment `operator-route.pending.json`. Directory mode is 0700 and both files were verified as 0600. The fragment references that file by alias, binds its exact SHA-256, names the planned credential reference `pulse-openclaw-operator-test` and requests the existing candidate sender profile. The digest was recomputed from the staged file. The approval field is null. Offline MC15 validation rejected it pending approval and accepted the remaining structure with a fixture approval supplied in memory. That fixture was never written to the host.

The files are private staging inputs. Provision the destination under the eventual Monitor account's protected resolver, establish the credential grant, and assemble the actual MC14/MC15 pair before rerunning the [binding check](../openclaw-target-host.md#3-match-the-candidate-monitor-binding). Leave the route disabled until the exact destination and two-message window receive approval.

## Live sender requirements

- **Account and egress.** Pin the gateway (`2026.6.6+listenonly`) and separately qualify the WhatsApp plugin. The persistent plugin index names the enabled `2026.5.12` package. Its compiled `dist/index.js` SHA-256 was `09e516abfa58f26f7dccb7a9cfc79fd371968e9305a329fc8cee08ef78881db3`. A separate `2026.6.6` npm package was also discovered at gateway startup. Confirm which package the running worker uses and that the four-parameter call selects a linked, active listener for `default` under the Monitor principal. Two accounts are configured and only `default` explicitly listed this group. Respect group egress settings at send time.
- **Request.** Resolve the approved JID and recheck its digest before each attempt. Use the pinned loopback gateway and protected least-privilege grant with channel `whatsapp`, the exact group JID in `to`, one bounded redacted text message and the immutable notification key in `idempotencyKey`. The indexed package's outbound text adapter defaults to 4000 characters. Pulse's 600-character ASCII limit fits that default. Verify one text handoff per notice for the effective channel configuration.
- **Receipt.** In the indexed package, `dist/send-DDPNZZU7.js` (SHA-256 `b4e5d90735e5a4cff5acf75d874e3f730f815a7ceb58472792a310a7d03927ac`) uses the WhatsApp listener, reads the provider message ID with an `unknown` fallback and returns `messageId` and `toJid`. The indexed build returns the normalized target JID, so that field is a consistency check only. The gateway result builder can project it alongside `runId`, `messageId` and `channel`. An offline parser check with synthetic values returned `ACCEPTED` for the base shape and `UNKNOWN / GATEWAY_RESULT_INVALID` when `toJid` was present.
- **Required adapter work.** Implement the live binding and review an explicit WhatsApp response mapping. Validate any returned `toJid` against the approved group in memory, verify the channel and preserve a meaningful, case-sensitive provider message ID. Keep the raw JID out of receipts and inspection. Mismatches, placeholder IDs and ambiguous post-dispatch failures stay `UNKNOWN` with automatic replay frozen. Provider acceptance and observation of both messages in the group are separate trial evidence.

No live policy was activated, no credential was provisioned and no WhatsApp message was sent.

## Running sender check on 27 November 2026 (Paris)

With Pulse at `d850a5e`, strict SSH host verification reached `cortext1` as `agent`. At 23:30 UTC on 26 November the active gateway worker was PID 3059700 under system unit `openclaw-gateway.service`, running from `/opt/agent/openclaw-2026.6.6+listenonly`.

| Check | Evidence |
|---|---|
| Executed plugin | Existing outbound log records for 25 and 26 November give the source location `@openclaw/whatsapp/dist/send-kdW7I0kI.js` at lines 644 and 670 in the per-plugin npm installation. The active worker's journal independently records discovery of that installation and execution of its WhatsApp dependency. The package manifest reports **2026.6.6**. The entry module SHA-256 is `555115cc78f68e1d704810235d217e225e0aeb7353fc2905c983167395578a51` and the sender module SHA-256 is `b9969c57c6cdfe1e2be27142cb387e45daa2c91910c2c2ea08c53ab1aa8e160a`. Both files predate this worker's start. The older `2026.5.12` entry remains catalog evidence only. |
| Account selection | A loopback `channels.status` read restricted to WhatsApp with `probe=false` returned `channelDefaultAccountId.whatsapp=default`. Both `default` and `main` reported enabled, configured, linked, running and connected. The gateway handler passes the optional request account into the delivery batch (`send-D-T1MdwZ.js`, lines 496 and 606). The WhatsApp text adapter forwards the account option and the executed sender resolves an omitted account through `resolveDefaultWhatsAppAccountId`, then selects that account's active listener (`send-kdW7I0kI.js`, lines 552–562). Under the observed configuration the four-field Pulse request therefore selects **default**. |
| Staged destination | The protected destination matched the staged digest and the explicit group entry under `default`, which has `listenOnly=false`. The Pulse route remained disabled with approval unset. System and login-user managers both reported `pulse-monitor.service` absent. The check issued no send, provider probe or heartbeat. |

This qualifies the runtime build and account evidence for the inspected gateway. Provisioning the Monitor principal, checking its loopback grant and approving a trial window remain open. The new receipt mapping at `d850a5e` has offline coverage.

## Monitor identity and grant check on 27 November 2026 (Paris)

Read-only SSH as `agent` found no Pulse service identity in the host account directory. Direct lookups for `pulse-monitor`, `cortext-pulse`, `cortext1-pulse` and `pulse` returned no entry. Both system and login-user managers reported `pulse-monitor.service` absent. The gateway's nine paired-device records had no Pulse label. The SSH account could not list the system credential stores, so an unlabeled or separately stored grant remains unverified. The staged route still had `enabled=false`, null approval and the reserved credential reference.

The installed gateway descriptor in `dist/core-descriptors-CqQ0q50E.js` assigns `operator.write` to `send`, `message.action` and `agent`. The CLI selects the known method's scope. That grant alone cannot restrict a caller to one WhatsApp group.

## Credential decision for the controlled trial

On 27 November the operator chose to run Pulse as Linux user `agent` for this trial and reuse the credential source used by production Spine. The deployed Spine worker invokes `/usr/local/bin/openclaw` with the `agent` home directory and no Spine-specific token or password override. The local CLI reads the shared gateway token from the account's protected OpenClaw configuration. Gateway authentication compares the token with its configured value and imposes no time-based expiry. The paired CLI identity has administration, approvals and pairing scopes. The operator accepted the shared access and revocation implications.

The private pending route on `cortext1` now carries the non-secret reference `agent-openclaw-local-config`. The read-back verified file mode 0600, a disabled route and null approval. The live adapter must resolve that reference by invoking the pinned CLI under the selected identity with the verified loopback configuration. Keep the token in its existing configuration and keep Pulse's state and outbox separate from Spine's.

This is a trial-specific exception to the least-privilege credential requirement in [L07.1](../../specs/leaves/openclaw.md). Production qualification still requires that control.

The foreground trial sender is wired to this binding. An in-memory preflight over SSH checked the actual identity, launcher, release, loopback configuration, private destination digest and disabled route with subprocess launches and network connections blocked. An offline foreground trial used the local executable for the two labeled messages. Installing the live sender and approving the two-message window are still pending. [Trial operation](../standalone-monitor.md#openclaw-operator-trial-on-cortext1)

## Live operator trial on 27 November 2026

The operator approved one labeled opening and one verified resolution to `caleb-loop` within 30 minutes. The private trial policy used 08:07:56–08:37:00 UTC and the shared Spine credential. The installed sender bundle had SHA-256 `f28c82b4ead3ffde7b966ee7c6afaa21296f10987a0761d016fa289f8b78564c`. Trial state and controlled evidence are under `~/.pulse-qualification/whatsapp-operator/trial-20261127T0807Z/` on the target. The foreground process used real systemd and clock observations alongside simulated semantic and delivery files.

- OpenClaw accepted one opening on the first attempt at 08:09:31 UTC. Its provider reference also appeared in the WhatsApp outbound module's existing log. The operator confirmed seeing this first trial's opening in `caleb-loop`.
- Incident `a55c904c-c5cf-4f06-9ce7-e93b57847b0f` survived the Monitor restart. Thirteen polls reported partial coverage while the second route was silent.
- After both simulated routes recovered, all 27 remaining polls reported available service routes. The live `spine-worker.service` check reported restarting in 15 of them. The separately named `prod-spine-worker.service` reported running with zero restarts when inspected. The configured worker prevented a complete 60-second recovery window. Monitor produced zero verified resolutions and queued no second notice.
- At close, the database had one incident across two Monitor boots, one accepted opening and zero other attempts. Both the trial policy and staged route were disabled, heartbeats were off and the trial Monitor was stopped. Live opening delivery reached provider acceptance. Live resolution delivery remains unqualified.

## Fresh controlled trial on 27 November 2026

The operator approved a fresh opening and resolution to the same group before 09:37 Paris time. The run used the same verified sender bundle and credential source with a new private store in `~/.pulse-qualification/whatsapp-operator/trial-20261127T0814Z-controlled/`. The trial driver supplied controlled process, semantic health and service-route evidence. The host clock, Monitor, SQLite store, OpenClaw gateway and WhatsApp sender were real.

| Notice | Provider acceptance (UTC) | Attempts | Provider reference SHA-256 |
|---|---|---:|---|
| OPEN | 08:16:13 | 1 | `e6273db1411490407a7f9dc90077a64949923c8ac1603a948b8c612195518adb` |
| RESOLVED | 08:18:49 | 1 | `dce261c94a748d380d69f581992317e3b5ef30770d2f976b3f18643024846339` |

Incident `7f006525-fbee-4393-949f-051bb4b70893` survived two Monitor boots. Thirteen polls reported partial coverage while the second route was silent. After both routes recovered, Monitor committed three successful observations spanning 64,934 milliseconds and resolved that incident. Both distinct provider references matched the WhatsApp outbound log. The operator confirmed seeing both fresh messages in `caleb-loop`, roughly two minutes apart. The gateway receipts remain recorded as `ACCEPTED`. Both trial policies and the staged route were verified disabled. Heartbeats were off and the trial process had stopped.
