# Inspect the OpenClaw target host without sending

Slice 3 asks whether one Linux installation and one operator test destination match the pinned Monitor sender profile closely enough to propose a live trial. Perform these checks as the intended Monitor account, in its service namespace where applicable. Inspect the candidate configuration in place. Leave the route in its current enabled or disabled state. The commands below read files, service metadata and the local socket table. They never invoke OpenClaw, start Monitor, send a message or contact a receiver. [Pinned sender requirements](../specs/leaves/openclaw.md) · [Monitor transport interface](../specs/interfaces/delivery.md#i08)

### 1. Identify the installed CLI and running gateway

From the Pulse checkout, record UTC time, an operator-chosen host alias and the Monitor revision. On a system-managed installation, run the following locally.

```sh
date -u '+%Y-%m-%dT%H:%M:%SZ'
git rev-parse HEAD
uname -s
test -f /usr/local/bin/openclaw && test -x /usr/local/bin/openclaw && sha256sum -- /usr/local/bin/openclaw
readlink -e -- /usr/local/bin/openclaw
systemctl show openclaw-gateway.service -p LoadState -p ActiveState -p SubState -p MainPID -p ExecMainStartTimestamp
```

The pinned path must resolve to the intended executable. Compare the resolved launcher and the code it loads with the installed package/build inventory and its trusted release reference. Identify the running gateway build independently through deployment metadata for the active PID. A launcher digest alone covers only the launcher. Check for package replacement since the process started. If a user service or container owns the gateway, inspect the corresponding supervisor and namespace. Record the CLI and gateway versions/build digests, their evidence references and any mismatch. Missing access or ambiguous running-build identity leaves this gate open.

### 2. Verify the effective loopback endpoint and credential mechanism

Read the installed wrapper's configuration resolution order and the gateway's effective listener setting locally. Determine the exact endpoint selected by the pinned invocation under the Monitor account, including configuration or environment overrides. Use a literal loopback address or existing local evidence of loopback-only resolution. Match the address, protocol and port to the running gateway in the same namespace. For TCP, set `gateway_port` to the reviewed numeric port and inspect its listening sockets.

```sh
ss -H -n -l -t -p "sport = :$gateway_port"
```

Check both IPv4 and IPv6 rows. A wildcard or external listener on that gateway port, a different owning process, an overriding remote endpoint or an unverified namespace needs review. If process ownership is hidden, use existing supervisor/socket evidence or record the gap. A listening socket gives no evidence of authenticated readiness.

Trace the candidate binding's `credential_ref` to the protected mechanism the installed CLI would actually use. Verify account access, ownership, mode/ACL and trusted parent directories using metadata. Compare the granted principal, scopes and any channel restrictions with the ordinary gateway send method using existing provisioning records. Verify that the pinned invocation requires no token flag, interactive login, secret dump or ambient admin credential. Record a mechanism label, a redacted grant reference and a verdict. For a file-backed mechanism, set `credential_file` locally to the provisioned locator. These commands check readability and numeric ownership/mode. Inspect ACLs and the parent chain locally if they participate in the grant.

```sh
test -f "$credential_file" && test -r "$credential_file" && stat -Lc 'mode=%a uid=%u gid=%g' -- "$credential_file"
```

Keep tokens, credential contents, environment blocks, command lines containing secrets and raw destinations out of the evidence record.

### 3. Match the candidate Monitor binding

Use MC14 with heartbeats disabled and its referenced MC15. Privately trace the selected route's `destination_ref` to the exact destination file in the target's provisioning records. Also check that the approved channel and recipient correspond to the intended operator test destination. From the checkout, set the three shell variables below to the candidate config path, the logical route ID and that mapped private file path. Use the existing Python environment with the checkout dependencies installed.

```sh
python3 -IB scripts/check_openclaw_binding.py \
  --config "$monitor_config" --route "$operator_route" --destination-file "$destination_file"
```

Exit 0 and `MATCH` cover file-backed evidence only. The helper admits standalone MC14 and MC15, checks the pinned operator primary, current approval interval and critical/recovery classes, then compares the SHA-256 of the exact protected UTF-8 destination bytes (including any newline). It uses Pulse's private-file reader with a 64 KiB inspection limit. Exit 2 and `BLOCKED` identify a failed check. A missing provisioning mapping, unavailable input or dependency prevents verification. Passing an unrelated copy of an address cannot establish what the installed resolver uses.

Check the recorded approval reference against the operator's actual authorization for this exact channel, profile and destination. Review host clock evidence when interpreting the interval. The helper reports enabled state and the number of other enabled routes so the candidate can be inspected while disabled. A live-trial policy must isolate the one test destination, permit the opening and resolution under its suppression and budget rules, and cover the agreed window. Stage or activate that policy only as part of the separately authorized trial.

### 4. Establish the native response mapping

Inspect the installed CLI printer, gateway handler and channel/provider implementation from step 1, or matching build-specific artifacts. Trace the four request fields `channel`, `to`, `message` and `idempotencyKey` through the deterministic gateway `send` method. Check support for the pinned 8000 ms RPC timeout, JSON stdout and the exact argument shape in I08. Record any internal retry, splitting or deduplication behavior that could affect the number of handoffs.

Trace a provider-originated, case-preserving `messageId` through the CLI output. Record the exact object shape, optional `runId`, `channel` and `to`, and how structured errors, partial results, stderr and exit status are represented. Cite a build-matched source location or an existing redacted sample. A wrapper that nests the result, adds unmapped fields, substitutes a local ID or loses provider failures needs profile review. Local rehearsal receipts describe the fixture. Actual provider acceptance and observation at the destination require the later authorized trial.

### Record the decision

| Evidence to retain | Target result |
|---|---|
| UTC time, host alias, Monitor revision and intended account role | |
| Pinned CLI path, launcher and package identity, running gateway build and supervisor evidence | |
| Effective endpoint, matching listener/owner and namespace evidence | |
| Credential mechanism, scoped grant reference and file-access verdict | |
| Candidate binding report, route approval reference, channel match and provisioning mapping verdict | |
| Native request/result mapping and retry/dedupe evidence references | |
| First mismatch or missing evidence, with the affected gate | |

Use **ready to propose a live trial** only when all four checks have matching evidence. Use **blocked** for a demonstrated mismatch and **unverified** for missing evidence. The foreground CLI offers an explicit operator-trial sender in addition to the fake and local-test transports. The trial requires a reviewed binding to the installed sender and separate authorization for its two messages. Deadman and off-host heartbeats stay deferred. [Trial operation](standalone-monitor.md#openclaw-operator-trial-on-cortext1)
