"""Exercise the overdue CLI with a read-only fixture ledger and durable fake sends."""
from contextlib import closing, redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from pulse_monitor.cli import main
from pulse_monitor.config import ConfigError, OVERDUE_OPENCLAW_PROFILE, check_overdue_policy
from pulse_monitor.demo import example, prepare
from pulse_monitor.engine import Engine
from pulse_monitor.config import load_policy
from pulse_monitor.openclaw import OverdueOpenClawTransport
from pulse_monitor.overdue import OverdueMonitor, TARGETS, read_reminders


class OverdueTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cfg, _ = prepare(self.root / "demo")
        cfg = json.loads(self.cfg.read_bytes())
        for route, name in zip(cfg["service_routes"], TARGETS):
            route["route_id"] = name
        self.cfg.write_text(json.dumps(cfg))
        state = Path(cfg["state_dir"])
        state.mkdir(mode=0o700)
        self.store = state / "overdue-fake/pulse.sqlite"
        self.policy = self.root / "overdue-policy.json"
        policy = example("approved-route-policy")
        route = policy["routes"][0]
        route.pop("fallback")
        route.update(enabled=True, route_id="overdue-caleb-loop", allowed_classes=["CRITICAL", "RECOVERY"])
        route["primary"].update(profile_id="fake-primary-v1", channel="whatsapp", destination_ref="caleb-loop")
        route["approval"].update(approved_at="2025-01-01T00:00:00Z", expires_at="2030-01-01T00:00:00Z")
        policy["routes"] = [route]
        self.policy.write_text(json.dumps(policy))
        self.policy.chmod(0o600)
        self.path = self.root / "spine.sqlite"
        self.spine = sqlite3.connect(self.path)
        self.addCleanup(self.spine.close)
        self.spine.executescript("""
            CREATE TABLE delivery_targets(delivery_target_id PRIMARY KEY,status,channel,adapter_name);
            CREATE TABLE work_instances(work_instance_id PRIMARY KEY,delivery_target_id,work_kind,status,
                                        eligible_at_utc,next_attempt_at_utc);
            CREATE TABLE side_effect_attempts(work_instance_id,adapter_name,attempt_status,
                                              reason_code,completed_at_utc,provider_ref);
        """)
        self.spine.executemany("insert into delivery_targets values (?,'active','whatsapp','openclaw')",
                               [(t,) for t in TARGETS])
        self.spine.commit()
        self.due = datetime(2026, 11, 29, tzinfo=timezone.utc)

    def reminder(self, work, route, status="eligible"):
        self.spine.execute("insert into work_instances values (?,?,'notification_reminder',?,?,?)",
                           (work, route, status, self.due.isoformat(), (self.due + timedelta(hours=1)).isoformat()))
        self.spine.commit()

    def receipt(self, work, ref):
        self.spine.execute("insert into side_effect_attempts values (?,'openclaw','succeeded','openclaw_delivered',?,?)",
                           (work, self.due.isoformat(), ref))
        self.spine.commit()

    def poll(self, seconds):
        output = StringIO()
        with patch("pulse_monitor.overdue.datetime", wraps=datetime) as clock, redirect_stdout(output):
            clock.now.return_value = self.due + timedelta(seconds=seconds)
            self.assertEqual(main(["overdue", "--config", str(self.cfg), "--ledger", str(self.path),
                                   "--policy", str(self.policy), "--cycles", "1"]), 0)
        return json.loads(output.getvalue())

    def notices(self):
        with closing(sqlite3.connect(self.store)) as db:
            return list(db.execute("select kind,route_id,state,attempts from notices order by rowid"))

    def test_overlapping_routes_one_pair_across_restarts(self):
        self.reminder("a", TARGETS[0])
        self.reminder("b", TARGETS[1], "in_progress")
        self.reminder("ignored", "elsewhere")
        self.assertEqual(self.poll(119)["status"], "QUIET")
        self.assertEqual(self.poll(120)["attempt"], {"kind": "OPEN", "outcome": "ACCEPTED"})
        self.assertIsNone(self.poll(125)["attempt"])
        self.receipt("a", "first")
        self.spine.execute("update work_instances set status='succeeded' where work_instance_id='b'")
        self.spine.commit()
        self.receipt("b", "")
        self.assertEqual(self.poll(130)["status"], "AWAITING_HANDOFF")
        self.receipt("b", "second")
        self.assertEqual(self.poll(135)["attempt"], {"kind": "RESOLVED", "outcome": "ACCEPTED"})
        self.assertEqual(self.poll(140)["status"], "QUIET")
        self.assertEqual(self.notices(), [(k, "overdue-caleb-loop", "ACCEPTED", 1) for k in ("OPEN","RESOLVED")])

    def test_each_route_can_trigger_and_catchup_before_threshold_is_quiet(self):
        self.reminder("ontime", TARGETS[0])
        self.receipt("ontime", "on-time")
        self.reminder("cancelled", TARGETS[1], "cancelled")
        self.assertEqual(self.poll(150)["status"], "QUIET")
        for i, target in enumerate(TARGETS):
            work = f"late{i}"
            self.reminder(work, target, "failed")
            self.assertEqual(self.poll(155 + i*10)["attempt"]["kind"], "OPEN")
            self.receipt(work, "recovered")
            self.assertEqual(self.poll(160 + i*10)["attempt"]["kind"], "RESOLVED")

    def test_missing_route_or_missing_work_never_clears_incident(self):
        self.reminder("late", TARGETS[1])
        self.poll(120)
        self.spine.execute("delete from work_instances")
        self.spine.commit()
        self.assertEqual(self.poll(125)["status"], "AWAITING_HANDOFF")
        self.spine.execute("delete from delivery_targets")
        self.spine.commit()
        self.assertEqual(self.poll(130)["status"], "UNKNOWN")
        self.assertEqual(len(self.notices()), 1)
        with self.assertRaises(sqlite3.OperationalError):
            read_reminders(self.root / "absent", self.due, {})
        self.assertFalse((self.root / "absent").exists())

    def test_cancellation_does_not_claim_handoff(self):
        self.reminder("late", TARGETS[1])
        self.poll(120)
        self.spine.execute("update work_instances set status='cancelled'")
        self.spine.commit()
        self.assertEqual(self.poll(125)["status"], "REMINDER_CANCELLED")
        self.assertEqual(len(self.notices()), 1)

    def test_policy_cannot_redirect_or_use_the_trial(self):
        policy = json.loads(self.policy.read_bytes())
        primary = policy["routes"][0]["primary"]
        primary.update(profile_id=OVERDUE_OPENCLAW_PROFILE, credential_ref="pulse-overdue-gateway")
        check_overdue_policy(policy, OVERDUE_OPENCLAW_PROFILE)
        primary["destination_ref"] = "family-loop"
        with self.assertRaises(ConfigError):
            check_overdue_policy(policy, OVERDUE_OPENCLAW_PROFILE)

    def test_production_profile_with_offline_gateway_receipts(self):
        policy = json.loads(self.policy.read_bytes())
        policy["routes"][0]["primary"].update(profile_id=OVERDUE_OPENCLAW_PROFILE,
                                              credential_ref="pulse-overdue-gateway")
        self.policy.write_text(json.dumps(policy))
        admitted = load_policy(self.policy)
        self.reminder("a", TARGETS[1])
        sender = OverdueOpenClawTransport()
        destination = "12345@g.us"
        messages = []

        def gateway(argv, *, env):
            params = json.loads(argv[argv.index("--params") + 1])
            self.assertEqual(params["to"], destination)
            messages.append(params["message"])
            return "GATEWAY_RESULT", {"messageId": str(len(messages)), "channel": "whatsapp", "toJid": destination}

        config_digest = admitted.digest
        with Engine(self.root / "outbox.sqlite", primary_profile=sender.profile) as engine, patch.object(
                sender, "binding", return_value=(destination, {})), patch("pulse_monitor.openclaw._invoke", gateway):
            monitor = OverdueMonitor(engine, "cortext1", "boot")
            for second in (120, 125, 130, 135):
                if second == 130:
                    self.receipt("a", "handed-off")
                now = self.due + timedelta(seconds=second)
                monitor.observe(self.path, now, second, admitted, config_digest)
                monitor.dispatch(sender, admitted, self.policy, now, second, config_digest)
            self.assertEqual([m.split(".")[0] for m in messages], ["OPEN", "RESOLVED"])
            self.assertEqual([r["state"] for r in engine.outbox()], ["ACCEPTED", "ACCEPTED"])

    def test_disabling_the_operator_route_prevents_both_sends(self):
        data = json.loads(self.policy.read_bytes())
        data["routes"][0]["enabled"] = False
        self.policy.write_text(json.dumps(data))
        self.reminder("late", TARGETS[0])
        self.assertIsNone(self.poll(120)["attempt"])
        self.receipt("late", "caught-up")
        self.assertIsNone(self.poll(125)["attempt"])
        self.assertEqual(self.notices(), [])
