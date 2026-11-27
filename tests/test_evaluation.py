from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import unittest

from pulse_monitor.evaluation import ObservationClock, evaluate_cycle


EXAMPLES = Path(__file__).resolve().parents[1] / "contracts" / "examples" / "valid"
NOW = datetime(2026, 11, 24, 20, tzinfo=timezone.utc)
STAMP = "2026-11-24T20:00:00Z"
BOOT = "00000000-0000-4000-8000-000000000001"
DIGEST = "sha256:" + "d" * 64


def example(name):
    return json.loads((EXAMPLES / (name + ".json")).read_text())


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.config = example("runtime-config.two-routes")
        self.policy = example("approved-route-policy")
        self.obs = {}
        for binding in self.config["source_bindings"]:
            if binding["check_id"] == "gateway.ready":
                binding["check_id"] = "gateway.reachable"
        for check in ("spine.process", "gateway.reachable", "host.clock"):
            probe = example("probe-result")
            del probe["producer_state"], probe["readiness"]
            probe.update(check_id=check, outcome="PASS", reason_code="SYNTHETIC_CHECK_OK")
            probe["provenance"]["config_digest"] = DIGEST
            if check == "spine.process":
                probe["liveness"] = "ALIVE"
            self.obs[check] = probe
        self.obs["spine.semantic"] = example("spine-health-legacy")
        self.obs["spine.semantic"].update(state="UP", is_ready=True, last_successful_cycle_id="work-1")
        for suffix in ("a", "b"):
            source = example("delivery-capability.producer-a")
            source["id"] = "assessment:producer-" + suffix
            source["routes"][0]["route_id"] = "reminders-" + suffix
            self.obs["service.delivery-" + suffix] = source

    def cycle(self, **options):
        return evaluate_cycle(self.config, self.policy, self.obs, boot_id=BOOT,
                              sequence=options.pop("sequence", 1), now=options.pop("now", NOW),
                              config_digest=DIGEST, **options)

    def test_synthetic_work_and_dimensions_are_separate(self):
        self.policy["routes"][0]["enabled"] = True
        cycle = self.cycle()
        self.assertEqual("UP", cycle.snapshot["operational"])
        self.assertEqual("AVAILABLE", cycle.snapshot["service_delivery"])
        self.assertEqual("UNKNOWN", cycle.snapshot["alert_delivery"])
        self.assertEqual(["service", "alert"], [a["subject"] for a in cycle.assessments])
        self.assertEqual(("service.delivery-a", "service.delivery-b", "spine.semantic"),
                         cycle.required_sources)
        expected = "cycle:" + sha256(b"assessment:producer-a").hexdigest()
        self.assertEqual((expected, STAMP), cycle.progress["service.delivery-a"])
        self.assertEqual(cycle.progress, self.cycle(sequence=2, now=NOW + timedelta(seconds=1)).progress)

    def test_inventory_preserves_missing_and_all_null_rows(self):
        del self.obs["service.delivery-b"]
        self.config["service_routes"].append({"service_id": "spine", "route_id": "reminders-c",
            "stage_sources": {"scheduling": None, "dispatch": None, "provider": None}})
        self.config["service_routes"].reverse()
        cycle = self.cycle()
        rows = cycle.assessments[0]["routes"]
        self.assertEqual(["reminders-a", "reminders-b", "reminders-c"], [r["route_id"] for r in rows])
        self.assertEqual(["AVAILABLE", "UNKNOWN", "UNKNOWN"], [r["capability"] for r in rows])
        self.assertEqual([], rows[1]["evidence_refs"])
        self.assertEqual("PARTIAL", cycle.snapshot["service_delivery"])
        self.assertEqual("DEGRADED", cycle.snapshot["operational"])
        self.assertNotIn("service.delivery-b", cycle.progress)
        self.assertEqual(len(self.config["source_bindings"]), len(cycle.results))

    def test_semantic_down_is_global_and_does_not_affect_alert_routes(self):
        self.obs["spine.semantic"] = example("spine-health-legacy")
        self.config["service_routes"][1]["stage_sources"] = dict.fromkeys(("scheduling", "dispatch", "provider"))
        self.policy["routes"][0]["enabled"] = True
        cycle = self.cycle()
        self.assertEqual(("ALIVE", "DOWN", "NOT_READY", "UNAVAILABLE", "UNKNOWN"),
                         tuple(cycle.snapshot[k] for k in
                               ("liveness", "operational", "readiness", "service_delivery", "alert_delivery")))
        self.assertTrue(all(r["capability"] == "UNAVAILABLE" for r in cycle.assessments[0]["routes"]))
        del self.obs["spine.semantic"]
        self.assertEqual("DEGRADED", self.cycle().snapshot["operational"])

    def test_production_spine_unit_provides_worker_liveness(self):
        from pulse_monitor.probes import command
        binding = next(b for b in self.config["source_bindings"] if b["check_id"] == "spine.process")
        binding["unit_name"] = "prod-spine-worker.service"
        self.assertEqual(command(binding)[-2:], ["--", "prod-spine-worker.service"])
        self.assertEqual(self.cycle().snapshot["liveness"], "ALIVE")
        binding["unit_name"] = "openclaw-gateway.service"
        self.assertEqual(self.cycle().snapshot["liveness"], "UNKNOWN")

    def test_untrusted_clock_never_witnesses_up_or_recovery(self):
        del self.obs["host.clock"]
        cycle = self.cycle()
        self.assertEqual("DEGRADED", cycle.snapshot["operational"])
        self.assertEqual("UNKNOWN", cycle.snapshot["service_delivery"])
        self.assertFalse(cycle.progress)
        self.assertIn("CLOCK_UNTRUSTED", cycle.snapshot["reason_codes"])

    def test_stale_future_malformed_and_reread_semantic_evidence(self):
        for stamp, quality in (("2026-11-24T19:59:54Z", "STALE"),
                               ("2026-11-24T20:00:02.000001Z", "INVALID"),
                               ("invalid", "INVALID")):
            with self.subTest(stamp=stamp):
                self.obs["spine.semantic"]["snapshot_ts_utc"] = stamp
                cycle = self.cycle()
                semantic = next(p for p in cycle.results if p["check_id"] == "spine.semantic")
                self.assertEqual(quality, semantic["quality"])
                self.assertNotIn("spine.semantic", cycle.progress)
                self.assertEqual("UNKNOWN", cycle.snapshot["readiness"])
        self.obs["spine.semantic"]["snapshot_ts_utc"] = "2026-11-24T21:00:00+01:00"
        self.assertEqual(STAMP, self.cycle().progress["spine.semantic"][1])

    def test_publisher_subject_route_age_and_feedback_are_qualified(self):
        key = "service.delivery-b"
        original = self.obs[key]
        variants = []
        for prop, value in (("subject", "alert"), ("host_id", "another-host"),
                            ("service_id", "another-service"), ("assessed_at", "2026-11-24T19:59:29Z")):
            variants.append(dict(original, **{prop: value}))
        variants.extend([dict(original, routes=self.obs["service.delivery-a"]["routes"]),
                         dict(original, provenance=dict(original["provenance"], component="monitor")),
                         dict(original, provenance=dict(original["provenance"], build_id="other-build")),
                         dict(original, routes=[original["routes"][0],
                                                dict(original["routes"][0], reason_code="OTHER")])])
        for source in variants:
            with self.subTest(record=source):
                self.obs[key] = source
                cycle = self.cycle()
                self.assertEqual("UNKNOWN", cycle.assessments[0]["routes"][1]["capability"])
                self.assertNotIn(key, cycle.progress)
        self.obs[key] = dict(original, routes=original["routes"] + self.obs["service.delivery-a"]["routes"])
        self.assertEqual("AVAILABLE", self.cycle().snapshot["service_delivery"])

    def test_partial_requires_same_qualified_subset_and_all_three_bound_stages(self):
        self.obs["service.delivery-a"]["routes"][0]["capability"] = "PARTIAL"
        self.assertEqual("PARTIAL", self.cycle().assessments[0]["routes"][0]["capability"])
        self.config["service_routes"][0]["stage_sources"]["provider"] = None
        self.assertEqual("UNKNOWN", self.cycle().assessments[0]["routes"][0]["capability"])

    def test_scope_digest_and_native_claims_do_not_cross_boundaries(self):
        probe = self.obs["gateway.reachable"]
        probe["capability"] = "AVAILABLE"
        cycle = self.cycle()
        self.assertEqual("DEGRADED", cycle.snapshot["operational"])
        self.assertNotIn("gateway.reachable", cycle.progress)
        self.assertEqual("AVAILABLE", cycle.snapshot["service_delivery"])
        del probe["capability"]
        probe["provenance"]["config_digest"] = "sha256:" + "0" * 64
        self.assertEqual("DEGRADED", self.cycle().snapshot["operational"])
        self.assertEqual("UNKNOWN", self.cycle().snapshot["alert_delivery"])
        self.assertEqual(1, len(self.cycle().assessments))

    def test_binding_identity_and_evidence_refs_are_stable(self):
        first = self.cycle()
        self.config["source_bindings"].reverse()
        self.config["service_routes"].reverse()
        self.assertEqual(first, self.cycle())
        self.config["service_routes"][0]["stage_sources"]["provider"] = None
        self.assertNotEqual(first.binding_digest, self.cycle().binding_digest)
        self.obs["unconfigured"] = {}
        with self.assertRaises(ValueError):
            self.cycle()

    def test_no_work_token_leaves_capability_intact(self):
        self.obs["spine.semantic"]["last_successful_cycle_id"] = None
        cycle = self.cycle()
        self.assertEqual("AVAILABLE", cycle.snapshot["service_delivery"])
        self.assertNotIn("spine.semantic", cycle.progress)
        self.assertIn("spine.semantic", cycle.required_sources)
        self.assertIn("SOURCE_PROGRESS_UNCONFIRMED", cycle.snapshot["reason_codes"])

    def test_bare_tcp_reachability_does_not_prove_gateway_ready(self):
        binding = next(b for b in self.config["source_bindings"] if b["check_id"] == "gateway.reachable")
        probe = self.obs.pop("gateway.reachable")
        binding["check_id"] = probe["check_id"] = "gateway.ready"
        self.obs["gateway.ready"] = probe
        cycle = self.cycle()
        self.assertEqual("DEGRADED", cycle.snapshot["operational"])
        self.assertIn("GATEWAY_SEMANTICS_UNOBSERVED", cycle.snapshot["reason_codes"])

    def test_almost_future_producer_completion_cannot_verify_recovery(self):
        self.obs["service.delivery-b"]["assessed_at"] = "2026-11-24T20:00:01Z"
        cycle = self.cycle()
        self.assertEqual("AVAILABLE", cycle.snapshot["service_delivery"])
        self.assertNotIn("service.delivery-b", cycle.progress)

    def test_expired_alert_approval_is_independent_of_service_health(self):
        route = self.policy["routes"][0]
        route["enabled"] = True
        route["approval"]["expires_at"] = STAMP
        cycle = self.cycle()
        self.assertEqual("UNAVAILABLE", cycle.snapshot["alert_delivery"])
        self.assertEqual("AVAILABLE", cycle.snapshot["service_delivery"])

    def test_process_death_does_not_fabricate_scheduler_or_transport_evidence(self):
        self.obs["spine.process"].update(outcome="FAIL", liveness="DEAD")
        cycle = self.cycle()
        self.assertEqual(("DOWN", "DEAD", "AVAILABLE", "UNKNOWN"),
                         tuple(cycle.snapshot[k] for k in
                               ("operational", "liveness", "service_delivery", "alert_delivery")))

    def test_unobserved_liveness_cannot_produce_up(self):
        self.config["source_bindings"] = [b for b in self.config["source_bindings"] if b["check_id"] != "spine.process"]
        del self.obs["spine.process"]
        snapshot = self.cycle().snapshot
        self.assertEqual("DEGRADED", snapshot["operational"])
        self.assertIn("LIVENESS_UNKNOWN", snapshot["reason_codes"])

    def test_live_worker_can_report_synthetic_restart_storm(self):
        self.obs["spine.process"].update(outcome="FAIL", liveness="ALIVE", reason_code="RESTART_STORM")
        snapshot = self.cycle().snapshot
        self.assertEqual(("DEGRADED", "ALIVE"), (snapshot["operational"], snapshot["liveness"]))
        self.assertIn("RESTART_STORM", snapshot["reason_codes"])

    def test_wall_jump_invalidates_clock_and_producer_age(self):
        clock = ObservationClock()

        def frame(seconds, offset):
            now = NOW + timedelta(seconds=seconds)
            stamp = now.isoformat().replace("+00:00", "Z")
            for key, record in self.obs.items():
                if key == "spine.semantic":
                    record["snapshot_ts_utc"] = stamp
                elif key.startswith("service.delivery"):
                    record["assessed_at"] = stamp
                else:
                    record["observed_at"] = stamp
            return self.cycle(now=now, clock=clock, offset_ms=offset)

        self.assertEqual("UP", frame(0, 0).snapshot["operational"])
        for seconds, offset in ((15, 5000), (20, 10000)):
            cycle = frame(seconds, offset)
            self.assertFalse(clock.trusted)
            self.assertFalse(cycle.progress)
            self.assertIn("CLOCK_UNTRUSTED", cycle.snapshot["reason_codes"])
        self.assertIn("SOURCE_TIME_REBASELINING", frame(25, 15000).snapshot["reason_codes"])
        self.assertTrue(clock.trusted)
        self.assertEqual("UP", frame(30, 20000).snapshot["operational"])

    def test_future_source_requires_two_new_samples_to_rebaseline_its_age(self):
        clock = ObservationClock()
        source = self.obs["service.delivery-a"]
        for i, (stamp, cap) in enumerate((("2026-11-24T20:00:05Z", "UNKNOWN"),
                                          (STAMP, "UNKNOWN"), (STAMP, "UNKNOWN"),
                                          ("2026-11-24T20:00:01Z", "AVAILABLE"))):
            source["assessed_at"] = stamp
            cycle = self.cycle(now=NOW + timedelta(seconds=i), clock=clock, offset_ms=i * 1000)
            self.assertEqual(cap, cycle.assessments[0]["routes"][0]["capability"])

    def test_expected_integration_result_is_scoped_and_does_not_establish_route_delivery(self):
        check = "integration.daily-agenda"
        self.config["source_bindings"].append({"check_id": check, "source_kind": "FILE",
            "source_path": "/example/agenda.json", "profile_id": "integration-result-v1",
            "required": True, "expected_at": STAMP, "grace_seconds": 5})
        def sample(now):
            cycle = self.cycle(now=now)
            return cycle, next(p for p in cycle.results if p["check_id"] == check)
        early, p = sample(NOW)
        self.assertEqual((early.snapshot["operational"], p["reason_code"]), ("UP", "INTEGRATION_NOT_DUE"))
        _, p = sample(NOW + timedelta(seconds=5))
        self.assertEqual((p["outcome"], p["reason_code"]), ("UNKNOWN", "EXPECTED_RESULT_MISSING"))
        record = self.obs[check] = example("integration-result")
        failure, p = sample(NOW)
        self.assertEqual((p["outcome"], p["reason_code"]), ("FAIL", "INTEGRATION_FAILURE"))
        self.assertEqual((failure.snapshot["operational"], failure.snapshot["service_delivery"]), ("DEGRADED", "AVAILABLE"))
        record.update(structured_stdout="SUCCESS", semantic_outcome="SUCCESS")
        self.obs.pop("service.delivery-b")
        healthy, p = sample(NOW)
        self.assertEqual((p["outcome"], healthy.snapshot["service_delivery"]), ("PASS", "PARTIAL"))
        self.assertNotIn(check, healthy.progress)
        record["integration_id"] = "another-run"
        _, p = sample(NOW)
        self.assertEqual(p["reason_code"], "INTEGRATION_SCOPE_INVALID")


if __name__ == "__main__":
    unittest.main()
