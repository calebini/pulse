from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
import uuid

from pulse_monitor.config import validate_contract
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


if __name__ == "__main__":
    unittest.main()
