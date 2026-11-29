"""Observe already-generated Spine reminders without altering the worker or its ledger."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import sqlite3
from time import monotonic
import uuid

from . import artifacts
from .config import ConfigError, check_overdue_policy, load_config, load_policy
from .delivery import FakePrimaryTransport, digest, encode
from .engine import Engine
from .openclaw import OverdueOpenClawTransport
from .probe_worker import kernel_clock


TARGETS = ("caleb-loop-whatsapp-target", "family-loop-whatsapp-target")
PRODUCTION_LEDGER = Path("/var/lib/prod-spine/spine.sqlite")
HANDOFF = """EXISTS (
    SELECT 1 FROM side_effect_attempts a WHERE a.work_instance_id=w.work_instance_id
    AND a.adapter_name='openclaw' AND a.attempt_status='succeeded'
    AND a.reason_code='openclaw_delivered' AND a.completed_at_utc IS NOT NULL
    AND length(trim(a.provider_ref))>0)"""


def read_reminders(path, now, tracked):
    cutoff = (now - timedelta(minutes=2)).astimezone(timezone.utc).isoformat()
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        targets = db.execute("""SELECT delivery_target_id FROM delivery_targets
            WHERE delivery_target_id IN (?,?) AND status='active'
            AND channel='whatsapp' AND adapter_name='openclaw'""", TARGETS)
        if {row[0] for row in targets} != set(TARGETS):
            raise ConfigError("OVERDUE_ROUTE_EVIDENCE_MISSING")
        pending = dict(db.execute(f"""SELECT w.work_instance_id,w.delivery_target_id FROM work_instances w
            WHERE w.work_kind='notification_reminder' AND w.delivery_target_id IN (?,?)
            AND w.status IN ('eligible','in_progress','failed')
            AND julianday(w.eligible_at_utc)<=julianday(?) AND NOT {HANDOFF}""", (*TARGETS, cutoff)))
        # An absent row (including a pruned work item) is never proof of handoff.
        finished = {}
        ids = list(tracked.keys() - pending.keys())
        for start in range(0, len(ids), 400):
            batch = ids[start:start+400]
            slots = ",".join("?" for _ in batch)
            rows = db.execute(f"""SELECT w.work_instance_id,w.delivery_target_id,w.status,{HANDOFF}
                FROM work_instances w WHERE w.work_kind='notification_reminder'
                AND w.work_instance_id IN ({slots})""", batch)
            for work, target, status, delivered in rows:
                if tracked[work] == target and (delivered or status == "cancelled"):
                    finished[work] = "handed_off" if delivered else "cancelled"
        return pending, finished


class OverdueMonitor:
    """One overlapping reminder incident for the two routes, with the ordinary durable outbox."""

    def __init__(self, engine, host, boot):
        self.engine = engine
        self.host = host
        self.boot = boot
        self.fingerprint = digest("pulse-overdue-v1\n" + host)
        engine.db.execute("""CREATE TABLE IF NOT EXISTS overdue_members (
            work TEXT PRIMARY KEY, target TEXT NOT NULL, episode_id TEXT NOT NULL REFERENCES episodes)""")

    def observe(self, ledger, now, mono, policy, config_digest):
        engine, db = self.engine, self.engine.db
        route = check_overdue_policy(policy, engine.delivery.profile)
        tracked = dict(db.execute("SELECT work,target FROM overdue_members"))
        pending, finished = read_reminders(ledger, now, tracked)
        at = now.timestamp()
        snapshot = {"host_id": self.host, "service_id": "spine-overdue", "operational": "DEGRADED",
                    "id": "overdue:" + str(uuid.uuid4()), "provenance": {"config_digest": config_digest}}
        with engine.transaction():
            engine.delivery.retain_policy(policy)
            row = db.execute("SELECT * FROM episodes WHERE fingerprint=? AND state='OPEN'",
                             (self.fingerprint,)).fetchone()
            if not row and not pending:
                # A budget can become available after the handoff was first observed.
                recent = db.execute("""SELECT e.* FROM heads h JOIN episodes e USING(episode_id)
                    JOIN transitions t ON t.episode_id=e.episode_id AND t.revision=e.revision
                    WHERE h.fingerprint=? AND t.reason='ALL_HANDOFFS_RECORDED' AND e.changed_at>?""",
                                    (self.fingerprint, at - 900)).fetchone()
                if recent:
                    engine.delivery.resolve(recent, policy, at, self.boot, mono)
                return "QUIET"
            if row:
                episode = dict(row)
            else:
                episode = engine._new(self.fingerprint, snapshot, "CRITICAL", at)
                engine._transition(episode, "OPEN", "REMINDER_OVERDUE", snapshot, at, TARGETS)
            eid = episode["episode_id"]
            db.executemany("INSERT OR IGNORE INTO overdue_members VALUES (?,?,?)",
                           ((work, target, eid) for work, target in pending.items()))
            db.executemany("DELETE FROM overdue_members WHERE work=?", ((work,) for work in finished))
            context = json.loads(episode["context"])
            if "cancelled" in finished.values():
                context["cancelled"] = True
                db.execute("UPDATE episodes SET context=? WHERE episode_id=?", (encode(context), eid))
            if db.execute("SELECT 1 FROM overdue_members LIMIT 1").fetchone():
                # Missing previously tracked rows hold the incident open. Only fresh overdue
                # evidence may select an opening, including after an earlier rate limit.
                if pending:
                    engine.delivery.select(episode, route, "OPEN", 1, policy, at, self.boot, mono)
                return "OVERDUE" if pending else "AWAITING_HANDOFF"
            episode["operational"] = "UP"
            reason = "REMINDER_CANCELLED" if context.get("cancelled") else "ALL_HANDOFFS_RECORDED"
            engine._transition(episode, "RESOLVED", reason, snapshot, at, TARGETS, evidence={"reason": reason})
            if not context.get("cancelled"):
                engine.delivery.resolve(episode, policy, at, self.boot, mono)
            return reason

    def dispatch(self, transport, policy, policy_path, now, mono, config_digest):
        delivery = self.engine.delivery
        provenance = {"component": "monitor", "build_id": "pulse-overdue-v1", "config_digest": config_digest,
                      "basis": "OBSERVED"}
        with self.engine.transaction():
            claim = delivery.claim(policy, now.timestamp(), self.boot, mono, 3, provenance)
        if claim is None:
            return
        receipt = None
        if isinstance(transport, FakePrimaryTransport):
            outcome, ref = transport.send(claim)
        else:
            primary = check_overdue_policy(policy, transport.profile)["primary"]
            receipt = transport.send(claim.request, primary, policy_path)
            outcome, ref = receipt["outcome"], receipt.get("provider_ref")
        with self.engine.transaction():
            delivery.complete(claim, outcome, policy, now.timestamp(), self.boot, mono, 3, ref, receipt)
        return {"kind": claim.kind, "outcome": outcome}


def run(args, stop):
    config = load_config(args.config)
    if {(r["service_id"], r["route_id"]) for r in config["service_routes"]} != {("spine", t) for t in TARGETS}:
        raise ConfigError("OVERDUE_ROUTE_INVENTORY_MISMATCH")
    if args.live and (args.ledger != PRODUCTION_LEDGER or config["host_id"] != "cortext1"):
        raise ConfigError("OVERDUE_PRODUCTION_BINDING_REQUIRED")
    transport = OverdueOpenClawTransport() if args.live else FakePrimaryTransport()
    check_overdue_policy(load_policy(args.policy), transport.profile)
    # The dedicated policy and store keep general pilot conditions and trial budgets
    # out of this alert, and prevent fake receipts from acknowledging live notices.
    state = Path(config["state_dir"]) / ("overdue-live" if args.live else "overdue-fake")
    scoped = dict(config, state_dir=str(state), artifact_root=str(state))
    if args.cycles is not None and args.cycles < 1:
        raise ConfigError("INVALID_CYCLE_LIMIT")
    with artifacts.writer(scoped, bootstrap=not state.exists(), mode="foreground") as path, Engine(
            path, primary_profile=transport.profile) as engine:
        start = monotonic()
        monitor = OverdueMonitor(engine, config["host_id"], str(uuid.uuid4()))
        cycles = 0
        previous = previous_policy = None
        while not stop.is_set() and (args.cycles is None or cycles < args.cycles):
            try:
                current = load_config(args.config)
                if current.digest != config.digest:
                    raise ConfigError("OVERDUE_CONFIG_CHANGED")
                policy = load_policy(args.policy)
                now = datetime.now(timezone.utc)
                mono = monotonic() - start
                route = check_overdue_policy(policy, transport.profile)
                if args.live:
                    if kernel_clock()["outcome"] != "PASS":
                        raise ConfigError("CLOCK_UNTRUSTED")
                    if route["enabled"] and (previous is None or policy.digest != previous_policy):
                        transport.binding(route["primary"])
                status = monitor.observe(args.ledger, now, mono, policy, config.digest)
                attempt = monitor.dispatch(transport, policy, args.policy, now, mono, config.digest)
                previous_policy = policy.digest
                result = {"status": status, "attempt": attempt}
                if isinstance(transport, FakePrimaryTransport):
                    transport.calls.clear()
            except (sqlite3.Error, ConfigError) as exc:
                result = {"status": "UNKNOWN", "reason": str(exc) if isinstance(exc, ConfigError) else "STORE_UNAVAILABLE"}
            if result != previous or result.get("attempt"):
                print(json.dumps(result), flush=True)
            previous = result
            cycles += 1
            if cycles != args.cycles:
                stop.wait(config["poll_interval_ms"] / 1000)
    return 0
