from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
import uuid
from unittest.mock import patch

from pulse_monitor.config import LOCAL_OPENCLAW_PROFILE, validate_contract
from pulse_monitor.engine import Engine, FakePrimaryTransport


FIXTURES = Path(__file__).resolve().parents[1] / "contracts" / "examples" / "valid"


def fixture(name):
    return json.loads((FIXTURES / (name + ".json")).read_bytes())


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.path = Path(self.temp.name) / "pulse.sqlite"
        self.engine = Engine(self.path)
        self.addCleanup(lambda: self.engine.db.close())
        self.addCleanup(self.temp.cleanup)
        self.start = datetime(2026, 11, 24, 20, tzinfo=timezone.utc)
        self.boot = str(uuid.uuid4())
        self.policy = fixture("approved-route-policy")
        self.route = self.policy["routes"][0]
        self.route["enabled"] = True
        self.route["primary"]["profile_id"] = "fake-primary-v1"
        self.config = fixture("runtime-config.two-routes")
        self.source_ids = ("spine.semantic", "service.delivery-a", "service.delivery-b")
        self.identity = "bound-v1"
        self.fake = FakePrimaryTransport()
        self.now = self.start

    def observe(self, seconds, severity="CRITICAL", tokens=None, source_ids=None):
        self.now = self.start + timedelta(seconds=seconds)
        seq = self.engine.next_sequence(self.boot)
        snapshot = fixture("health-snapshot")
        snapshot.update(boot_id=self.boot, evaluation_sequence=seq, id=f"snapshot:{self.boot}:{seq}")
        capability = "UNAVAILABLE"
        if severity == "UNCERTAIN":
            snapshot.update(operational="DEGRADED", quality="MISSING", readiness="UNKNOWN")
            capability = "UNKNOWN"
        elif severity == "OK":
            snapshot.update(operational="UP", quality="FRESH", readiness="READY")
            capability = "AVAILABLE"
        snapshot["service_delivery"] = capability
        service = fixture("delivery-capability")
        service["routes"] = [dict(route_id=r["route_id"], capability=capability)
                             for r in self.config["service_routes"]]
        progress = {}
        if severity == "OK":
            for src, point in (tokens if tokens is not None else dict.fromkeys(self.source_ids, seconds)).items():
                stamp = (self.start + timedelta(seconds=point)).isoformat()
                progress[src] = ("cycle:" + src + ":" + str(point), stamp)
        self.last_call = dict(config=self.config, policy=self.policy, snapshot=snapshot,
                              assessments=[service], progress=progress, now=self.now, monotonic=seconds,
                              boot_id=self.boot, required_sources=source_ids or self.source_ids,
                              binding_digest=self.identity)
        return self.engine.observe(**self.last_call)

    def dispatch(self):
        return self.engine.dispatch(policy=self.policy, now=self.now, transport=self.fake)

    def claim(self):
        return self.engine.claim(policy=self.policy, now=self.now)

    def finish(self, claim, outcome="ACCEPTED"):
        ref = "fake:" + claim.attempt_id if outcome in {"ACCEPTED","CONFIRMED"} else None
        self.engine.complete(claim, outcome, policy=self.policy, now=self.now, provider_ref=ref)

    def recover(self, start):
        self.assertEqual(self.observe(start, "OK")["state"], "RECOVERING")
        for seconds in range(start + 5, start + 60, 5):
            self.observe(seconds, "OK")
        return self.observe(start + 60, "OK")

    def rows(self, kind):
        return [r for r in self.engine.outbox() if r["kind"] == kind]

    def restart(self):
        self.engine.db.close()
        self.engine = Engine(self.path)

    def test_verified_window_persists_exact_snapshot_refs_and_recipient_slot(self):
        opened = self.observe(0)
        self.assertEqual(self.dispatch(), 1)
        self.assertEqual(self.engine.observe(**self.last_call), opened)
        resolved = self.recover(4)
        self.assertEqual(resolved["state"], "RESOLVED")
        transition = self.engine.db.execute("SELECT evidence FROM transitions WHERE reason='VERIFIED'").fetchone()
        evidence = json.loads(transition["evidence"])
        validate_contract(evidence, "recovery-evidence")
        self.assertEqual(evidence["snapshot_refs"], [f"snapshot:{self.boot}:{n}" for n in (2, 3, 14)])
        self.assertEqual(len(evidence["source_cycle_ids"]), 9)
        self.assertEqual(self.rows("RESOLVED")[0]["slot"], resolved["revision"])
        self.assertEqual(self.dispatch(), 1)
        self.assertEqual(self.dispatch(), 0)
        entries = list(self.engine.pending_publications())
        self.assertEqual([e["snapshot"]["operational"] for e in entries], ["DOWN"]+["RECOVERING"]*12+["UP"])
        self.engine.mark_published(self.boot, 1)
        self.restart()
        self.assertEqual(len(list(self.engine.pending_publications())), 13)
        self.assertEqual(self.dispatch(), 0)

    def test_no_pooling_removed_route_missing_progress_or_old_binding_window(self):
        self.observe(0)
        self.observe(1, "OK")
        for seconds in range(6, 61, 5):
            stalled = dict.fromkeys(self.source_ids, seconds)
            stalled["service.delivery-a"] = 1
            self.observe(seconds, "OK", tokens=stalled)
        self.assertEqual(self.observe(61, "OK")["state"], "RECOVERING")
        self.identity = "changed-profile"
        self.assertEqual(self.observe(62, "OK")["state"], "RECOVERING")
        reduced = self.config["service_routes"].pop()
        self.assertEqual(self.observe(100, "OK")["state"], "OPEN")
        self.config["service_routes"].append(reduced)
        self.observe(101, "OK")
        missing = {s: 130 for s in self.source_ids[1:]}
        self.assertEqual(self.observe(130, "OK", tokens=missing)["state"], "OPEN")
        self.assertEqual(self.recover(131)["state"], "RESOLVED")

    def test_reused_token_invalidates_window_and_reboot_cannot_supply_witness(self):
        self.observe(0)
        for seconds in range(1, 61, 5):
            self.observe(seconds, "OK")
        self.assertEqual(self.observe(61, "OK", dict.fromkeys(self.source_ids, 1))["state"], "OPEN")
        self.observe(62, "OK")
        self.observe(90, "OK")
        self.restart()
        self.boot = str(uuid.uuid4())
        self.assertEqual(self.observe(130, "OK", dict.fromkeys(self.source_ids, 90))["state"], "OPEN")
        self.assertEqual(self.recover(131)["state"], "RESOLVED")

    def test_unobserved_polls_restart_full_window(self):
        self.observe(0)
        self.observe(5,"OK")
        self.observe(10,"OK")
        self.assertEqual(self.observe(65,"OK")["state"], "RECOVERING")
        for seconds in range(70,125,5):
            self.assertEqual(self.observe(seconds,"OK")["state"], "RECOVERING")
        self.assertEqual(self.observe(125,"OK")["state"], "RESOLVED")

    def test_clock_regression_on_restart_rolls_back_before_new_send(self):
        self.observe(10)
        self.restart()
        self.boot = str(uuid.uuid4())
        with self.assertRaisesRegex(ValueError, "EVALUATION_CLOCK_REGRESSED"):
            self.observe(9)
        self.assertEqual(self.engine.next_sequence(self.boot), 1)

    def test_superseded_successor_head_withholds_reconciliation_after_both_episodes_close(self):
        old = self.observe(0)
        old_claim = self.claim()
        self.recover(1)
        newer = self.observe(362, "UNCERTAIN")
        self.assertEqual(newer["state"], "PENDING")
        self.assertNotEqual(newer["episode_id"], old["episode_id"])
        self.assertEqual(self.observe(363, "OK")["state"], "RESOLVED")
        self.finish(old_claim)
        self.finish(old_claim)
        self.assertEqual(self.rows("OPEN")[0]["state"], "ACCEPTED")
        self.assertEqual(self.rows("RESOLVED"), [])
        self.restart()
        self.assertEqual(self.dispatch(), 0)

    def test_successor_creation_cancels_pending_resolution_and_keeps_its_key(self):
        self.observe(0)
        self.dispatch()
        self.recover(1)
        original = self.rows("RESOLVED")[0]
        self.observe(362)
        row = self.rows("RESOLVED")[0]
        self.assertEqual(row["notification_key"], original["notification_key"])
        self.assertEqual(row["state"], "CANCELLED")
        self.assertEqual(self.claim().kind, "OPEN")

    def test_final_claim_rechecks_head_even_if_stale_retry_is_encountered(self):
        self.observe(0)
        self.dispatch()
        self.recover(1)
        old = self.rows("RESOLVED")[0]
        self.finish(self.claim(), "SAFE_RETRY")
        self.observe(362, "UNCERTAIN")
        self.observe(363, "OK")
        # Exercise the independent claim guard with an otherwise due stale retry.
        self.engine.db.execute("UPDATE notices SET state='RETRY_WAIT' WHERE notification_key=?",
                               (old["notification_key"],))
        self.assertIsNone(self.claim())
        self.assertEqual(self.rows("RESOLVED")[0]["state"], "CANCELLED")

    def test_final_claim_rechecks_resolution_revision_in_same_episode(self):
        self.observe(0)
        self.dispatch()
        self.recover(1)
        first = self.rows("RESOLVED")[0]
        self.observe(62)
        latest = self.recover(63)
        self.engine.db.execute("UPDATE notices SET state='QUEUED' WHERE notification_key=?",
                               (first["notification_key"],))
        self.assertEqual(self.dispatch(), 1)
        self.assertEqual([(r["slot"],r["state"]) for r in self.rows("RESOLVED")],
                         [(first["slot"],"CANCELLED"),(latest["revision"],"ACCEPTED")])

    def test_published_missing_evidence_preserves_previous_down(self):
        self.observe(0)
        self.assertEqual(self.observe(5,"UNCERTAIN")["severity"], "CRITICAL")
        snap = list(self.engine.pending_publications())[-1]["snapshot"]
        self.assertEqual((snap["operational"],snap["quality"],snap["service_delivery"]),("DOWN","MISSING","UNKNOWN"))
        self.assertIn("PRIOR_IMPAIRMENT_RETAINED", snap["reason_codes"])

    def test_receipt_arriving_after_recovery_uses_current_revision_once(self):
        self.observe(0)
        claim = self.claim()
        resolved = self.recover(2)
        self.assertFalse(self.rows("RESOLVED"))
        self.finish(claim)
        self.finish(claim, "CONFIRMED")
        self.assertEqual([r["slot"] for r in self.rows("RESOLVED")], [resolved["revision"]])
        self.dispatch()
        self.assertEqual(len(self.rows("RESOLVED")), 1)

    def test_late_receipt_cannot_extend_resolution_deadline(self):
        self.observe(0)
        claim = self.claim()
        self.recover(1)
        self.now = self.start + timedelta(seconds=961)
        self.finish(claim)
        self.assertFalse(self.rows("RESOLVED"))

    def test_claimed_resolution_and_late_safe_retry_after_relapse(self):
        opened = self.observe(0)
        self.dispatch()
        first = self.recover(1)
        old = self.claim()
        self.assertEqual(old.kind, "RESOLVED")
        reopen = self.observe(62)
        self.assertEqual(reopen["episode_id"], opened["episode_id"])
        self.finish(old, "SAFE_RETRY")
        self.assertEqual(self.rows("RESOLVED")[0]["state"], "CANCELLED")
        later = self.recover(63)
        self.assertGreater(later["revision"], first["revision"])
        self.assertEqual([r["state"] for r in self.rows("RESOLVED")], ["CANCELLED","QUEUED"])
        self.assertEqual(self.claim().kind, "RESOLVED")

    def test_replacement_status_slot_survives_cancellation_and_restart(self):
        self.observe(0)
        self.dispatch()
        self.route["primary"]["destination_digest"] = "sha256:" + "c" * 64
        self.observe(1)
        self.assertEqual(self.rows("CURRENT_STATUS")[0]["state"], "QUEUED")
        self.route["primary"]["destination_digest"] = "sha256:" + "d" * 64
        self.observe(2)
        self.assertEqual(self.dispatch(), 0)
        self.assertEqual(self.rows("CURRENT_STATUS")[0]["state"], "CANCELLED")
        self.restart()
        self.observe(3)
        self.recover(4)
        self.assertFalse(self.rows("RESOLVED"))
        self.assertEqual(len(self.rows("CURRENT_STATUS")), 1)

    def test_late_current_status_acceptance_targets_exact_reached_binding(self):
        self.observe(0)
        self.dispatch()
        self.route["primary"]["destination_digest"] = "sha256:" + "e" * 64
        self.observe(1)
        status = self.claim()
        self.assertEqual(status.kind, "CURRENT_STATUS")
        self.recover(2)
        self.assertFalse(self.rows("RESOLVED"))
        self.finish(status)
        self.assertEqual(self.rows("RESOLVED")[0]["state"], "QUEUED")

    def test_legacy_fake_receipt_cannot_authorize_openclaw_resolution(self):
        self.observe(0)
        self.dispatch()
        # Simulate the previous milestone's store before the additive transport tables.
        self.engine.db.executescript("DROP TABLE transport_attempts; DROP TABLE notice_payloads;")
        self.engine.db.close()
        self.engine = Engine(self.path, initialize=False, primary_profile=LOCAL_OPENCLAW_PROFILE)
        self.route["primary"]["profile_id"] = LOCAL_OPENCLAW_PROFILE
        self.recover(2)
        self.assertEqual(self.rows("OPEN")[0]["state"], "ACCEPTED")
        self.assertEqual(self.rows("RESOLVED"), [])
        self.assertIsNone(self.claim())

    def test_ambiguous_and_interrupted_attempts_never_replay(self):
        self.observe(0)
        claim = self.claim()
        self.restart()
        self.assertEqual(self.rows("OPEN")[0]["state"], "UNKNOWN")
        self.assertEqual(self.dispatch(), 0)
        self.finish(claim, "SAFE_RETRY")
        self.assertEqual(self.dispatch(), 0)
        self.finish(claim)
        self.assertEqual(self.rows("OPEN")[0]["state"], "ACCEPTED")

    def test_retry_cap_delay_expiry_and_approval_checked_at_claim(self):
        self.observe(0)
        self.fake = FakePrimaryTransport(["SAFE_RETRY"] * 4)
        self.assertEqual(self.dispatch(), 1)
        self.observe(9)
        self.assertEqual(self.dispatch(), 0)
        self.observe(12)
        self.assertEqual(self.dispatch(), 1)
        self.observe(44)
        self.assertEqual(self.dispatch(), 1)
        self.assertEqual(self.rows("OPEN")[0]["state"], "FAILED")
        self.recover(46)
        self.observe(407)
        self.route["approval"]["expires_at"] = self.now.isoformat()
        self.assertEqual(self.dispatch(), 0)
        self.assertEqual(self.rows("OPEN")[-1]["state"], "CANCELLED")

    def test_failed_intent_rolls_back_episode_evaluation_and_counters(self):
        self.engine.db.execute("""CREATE TRIGGER full BEFORE INSERT ON notices BEGIN
                               SELECT RAISE(ABORT, 'OUTBOX_FULL'); END""")
        with self.assertRaises(sqlite3.Error):
            self.observe(0)
        self.assertEqual(self.engine.next_sequence(self.boot), 1)
        self.assertFalse(self.engine.incidents())
        self.engine.db.execute("DROP TRIGGER full")
        self.observe(0)
        self.assertEqual(self.dispatch(), 1)

    def test_periodic_updates_have_distinct_durable_slots_and_audience_intervals(self):
        family = self.policy["routes"][1]
        family.update(enabled=True, primary=dict(self.route["primary"]))
        family["approval"]["expires_at"] = self.route["approval"]["expires_at"] = "2026-12-01T00:00:00Z"
        self.config["poll_interval_ms"] = 60000
        for seconds in range(0, 86401, 60):
            self.observe(seconds)
            self.dispatch()
        updates = self.rows("UPDATE")
        self.assertEqual([(r["audience"],r["slot"]) for r in updates],
                         [("operator",1),("operator",2),("operator",3),("operator",4),("family",1)])
        self.restart()
        self.boot = str(uuid.uuid4())
        self.observe(86405)
        self.assertEqual(len(self.rows("UPDATE")), 5)
        self.assertEqual(self.dispatch(), 0)

    def test_queue_pressure_preserves_unknown_and_coalesces_unsent_update(self):
        self.observe(0)
        self.finish(self.claim(), "UNKNOWN")
        episode = self.engine.db.execute("SELECT * FROM episodes").fetchone()
        def enqueue(kind, slot):
            with self.engine.transaction():
                self.engine.delivery.select(episode, self.route, kind, slot, self.policy,
                                            self.start.timestamp(), self.boot, 0)
        with patch("pulse_monitor.delivery.MAX_OUTSTANDING_ROWS", 2):
            enqueue("UPDATE", 1)
            enqueue("ESCALATE", 3)
        self.assertEqual([(r["kind"], r["state"]) for r in self.engine.outbox()],
                         [("OPEN", "UNKNOWN"), ("UPDATE", "CANCELLED"), ("ESCALATE", "QUEUED")])
        self.assertEqual(self.engine.db.execute(
            "SELECT count(*) FROM decisions WHERE reason='QUEUE_PRESSURE'").fetchone()[0], 1)
        with patch("pulse_monitor.delivery.MAX_OUTSTANDING_BYTES", 1):
            with self.assertRaisesRegex(RuntimeError, "OUTBOX_SATURATED"):
                enqueue("ESCALATE", 2)
        self.assertEqual(len(self.engine.outbox()), 3)
        self.assertEqual(self.rows("OPEN")[0]["state"], "UNKNOWN")

    def test_retention_keeps_uncertain_receipt_and_successor_fence(self):
        from pulse_monitor.retention import _retire_episodes
        self.observe(0)
        claim = self.claim()
        self.finish(claim, "UNKNOWN")
        self.recover(1)
        self.observe(362, "UNCERTAIN")
        self.observe(363, "OK")
        self.restart()
        future = (self.now + timedelta(days=91)).timestamp()
        gc_args = self.engine.db, future, self.boot, 91 * 86400 + 363
        with self.engine.transaction():
            self.assertEqual(_retire_episodes(*gc_args), 0)
        self.now += timedelta(days=91)
        self.finish(claim)
        self.assertFalse(self.rows("RESOLVED"))
        self.assertEqual(self.dispatch(), 0)
        with self.engine.transaction():
            self.assertEqual(_retire_episodes(*gc_args), 1)
            self.assertEqual(_retire_episodes(*gc_args), 1)
            self.assertEqual(_retire_episodes(*gc_args), 0)

    def test_sqlite_full_rolls_back_cycle_and_can_resume_without_duplicate_open(self):
        self.observe(0)
        self.dispatch()
        pages = self.engine.db.execute("PRAGMA page_count").fetchone()[0]
        self.engine.db.execute(f"PRAGMA max_page_count={pages}")
        for second in range(1, 100):
            seq = self.engine.next_sequence(self.boot)
            try:
                self.observe(second)
            except sqlite3.OperationalError as exc:
                self.assertIn("full", str(exc).lower())
                break
        else:
            self.fail("expected SQLite page allocation to fail")
        self.assertEqual(self.engine.next_sequence(self.boot), seq)
        self.assertEqual(len(self.fake.calls), 1)
        self.engine.db.execute(f"PRAGMA max_page_count={pages + 128}")
        self.observe(second)
        self.assertEqual(self.engine.next_sequence(self.boot), seq + 1)
        self.assertEqual(self.dispatch(), 0)

    def test_stationary_outage_ten_thousand_polls_keeps_one_episode_and_opening(self):
        eid = self.observe(0)["episode_id"]
        self.dispatch()
        for second in range(1, 10000):
            self.assertEqual(self.observe(second)["episode_id"], eid)
        self.assertEqual(self.dispatch(), 0)
        self.assertEqual([n["kind"] for n in self.engine.outbox()], ["OPEN"])
        self.assertEqual(self.engine.incidents()[0]["revision"], 1)

    def test_group_suppression_requires_coverage_of_each_contributing_scope(self):
        episode = self.observe(0)
        stored = dict(self.engine.db.execute("SELECT * FROM episodes").fetchone())
        ctx = json.loads(stored["context"])
        ctx["conditions"] = [{"condition_class": c, "scope_id": scope, "status": "FAILING"}
                             for c, scope in [("process", "spine.process"), ("delivery", "reminders-b")]]
        stored["context"] = json.dumps(ctx)
        rule = {"scope_id": "process", "classes": ["CRITICAL"], "expires_at": "2026-11-24T21:00:00Z"}
        self.policy["suppression"] = [rule]
        def allowed():
            return self.engine.delivery.authorized(self.route, stored, episode["severity"], self.policy,
                                                   self.now.timestamp())
        self.assertTrue(allowed())
        self.policy["suppression"].append(dict(rule, scope_id="reminders-b"))
        self.assertFalse(allowed())
        self.now += timedelta(hours=1)
        self.assertTrue(allowed())


if __name__ == "__main__":
    unittest.main()
