"""Exercise the real foreground scheduler and bounded adapters in private stores."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import tempfile
from threading import Event, Timer
from time import monotonic
import unittest
from unittest.mock import patch

from pulse_monitor.cli import foreground, inspect_health, replay
from pulse_monitor.config import ConfigError, load_config
from pulse_monitor.demo import example
from pulse_monitor.probes import HostProbes, command


PROCESS = ("ActiveState=active\nSubState=running\nResult=success\n"
           "NRestarts=0\nInvocationID=fedcba98765432100123456789abcdef\n")


def child(code):
    return [sys.executable, "-B", "-I", "-c", code]


class ForegroundMonitor(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        conf = root / "config"
        conf.mkdir()
        producer = root / "producer"
        producer.mkdir()
        self.source = producer / "health.json"
        self.config_path = conf / "monitor.json"
        self.policy_path = conf / "policy.json"
        self.state = root / "state"
        self.config = example("runtime-config.inventory-all-null")
        self.config["source_bindings"] = [b for b in self.config["source_bindings"] if b["source_kind"] != "TCP"]
        self.config["source_bindings"][0]["source_path"] = str(self.source)
        self.config.update(state_dir=str(self.state), artifact_root=str(self.state / "archive-root"),
                           route_policy_path=str(self.policy_path), poll_interval_ms=1000,
                           probe_timeout_ms=650, cycle_deadline_ms=900)
        self.write(self.config_path, self.config)
        policy = example("approved-route-policy")
        route = policy["routes"][0]
        route["enabled"] = True
        del route["fallback"]
        route["primary"]["profile_id"] = "fake-primary-v1"
        now = datetime.now(timezone.utc)
        route["approval"]["approved_at"] = self.stamp(now - timedelta(hours=1))
        route["approval"]["expires_at"] = self.stamp(now + timedelta(hours=1))
        self.write(self.policy_path, policy)

    @staticmethod
    def stamp(instant):
        return instant.isoformat().replace("+00:00", "Z")

    @staticmethod
    def write(path, record):
        path.write_text(json.dumps(record))
        path.chmod(0o600)

    def sample(self, *, stale=False):
        record = example("spine-health-legacy")
        record["snapshot_ts_utc"] = self.stamp(datetime.now(timezone.utc) - timedelta(seconds=60 if stale else 0))
        self.write(self.source, record)

    @staticmethod
    def fixture_command(binding):
        if binding["source_kind"] == "SYSTEMD":
            return child(f"print({PROCESS!r}, end='')")
        if binding["source_kind"] == "KERNEL":
            return child('print(\'{"outcome":"PASS","reason_code":"KERNEL_CLOCK_SYNCHRONIZED"}\')')
        return command(binding)

    def test_observed_down_with_live_process_stale_and_missing_then_timeout(self):
        self.sample()
        reports = []
        process_queries = 0

        def probe_command(binding):
            nonlocal process_queries
            if binding["source_kind"] == "SYSTEMD":
                process_queries += 1
                if process_queries == 5:
                    # Spawn a second member in the probe group and have both hold
                    # stdout open. Killing only systemctl's stand-in would leak it.
                    return child("import subprocess,sys,time; "
                                 "subprocess.Popen([sys.executable,'-c','import time; time.sleep(30)']); "
                                 "time.sleep(30)")
            return self.fixture_command(binding)

        def report(record):
            reports.append(record)
            if record["sequence"] == 1:
                self.sample()  # keep the outage current as the clock stabilizes
            if record["sequence"] == 2 and record["health"] != "DOWN":
                self.sample()  # give scheduler jitter another stable clock sample
            if record["sequence"] == 3:
                self.sample(stale=True)
            if record["sequence"] == 4:
                self.source.unlink()

        start = monotonic()
        self.assertEqual(foreground(self.config_path, bootstrap=True, stop=Event(), report=report,
                                    cycle_limit=6, probes=HostProbes(command_for=probe_command)), 0)
        self.assertLess(monotonic() - start, 8.5)
        self.assertIn("DOWN", [r["health"] for r in reports[1:3]])
        down = next(r for r in reports if r["health"] == "DOWN")
        self.assertEqual((down["liveness"], down["readiness"]), ("ALIVE", "NOT_READY"))
        self.assertEqual([a for r in reports for a in r["fake_attempts"]], ["OPEN"])
        self.assertTrue(all(r["off_host_monitoring"] == "DISABLED" and r["primary_transport"] == "FAKE" for r in reports))
        self.assertEqual(reports[3]["readiness"], "UNKNOWN")
        self.assertEqual(reports[4]["readiness"], "UNKNOWN")
        def probes(i):
            return {p["check_id"]: p for p in reports[i]["probes"]}

        self.assertEqual(probes(3)["spine.semantic"]["quality"], "STALE")
        self.assertEqual(probes(4)["spine.semantic"]["quality"], "MISSING")
        self.assertEqual((probes(4)["spine.process"]["outcome"], probes(4)["spine.process"]["reason_code"]),
                         ("TIMEOUT", "PROBE_TIMEOUT"))
        self.assertEqual(probes(5)["spine.process"]["outcome"], "PASS")
        self.assertEqual(reports[5]["health"], "DOWN")
        health = inspect_health(load_config(self.config_path))
        self.assertEqual(health["off_host_monitoring"], "DISABLED")
        self.assertEqual(health["reason_code"], "LAST_OBSERVED_EVALUATION")
        self.assertEqual(health["provenance"]["basis"], "OBSERVED")
        with sqlite3.connect(self.state / "pulse.sqlite") as db:
            stored = [json.loads(row[0]) for row in db.execute("SELECT probes FROM evaluations ORDER BY rowid")]
        semantic = next(p for p in stored[0] if p["check_id"] == "spine.semantic")
        self.assertIn("source_digest", semantic)
        self.assertNotIn("last_failure_reason", semantic)

    def test_cycle_deadline_accounts_for_unstarted_probes(self):
        config = dict(self.config, probe_timeout_ms=110, cycle_deadline_ms=160,
                      source_bindings=[dict(self.config["source_bindings"][1], check_id=f"check.{i}") for i in range(32)])
        probes = HostProbes(command_for=lambda _: child("import time; time.sleep(30)"))
        self.addCleanup(probes.close)
        start = monotonic()
        result = probes.collect(config, Event())
        self.assertLess(monotonic() - start, 0.8)
        self.assertEqual(len(result), 32)
        self.assertEqual({p.outcome for p in result.values()}, {"TIMEOUT"})
        self.assertEqual({p.reason_code for p in result.values()}, {"PROBE_TIMEOUT", "CYCLE_DEADLINE"})
        self.assertGreater(sum(p.duration_ms == 0 for p in result.values()), 0)

    def test_stop_kills_outstanding_probes(self):
        stop = Event()
        probes = HostProbes(command_for=lambda _: child("import time; time.sleep(30)"))
        self.addCleanup(probes.close)
        timer = Timer(0.1, stop.set)
        timer.start()
        start = monotonic()
        try:
            self.assertIsNone(probes.collect(self.config, stop))
            self.assertLess(monotonic() - start, 0.55)
        finally:
            timer.cancel()
        for child_process in probes.retired:
            self.assertEqual(child_process.wait(timeout=1), -signal.SIGKILL)

    def test_file_ownership_format_and_size_errors_are_independent(self):
        probes = HostProbes(command_for=self.fixture_command)
        self.sample()
        self.source.chmod(0o666)
        for reason, setup in [("UNSAFE_FILE_PERMISSIONS", lambda: None),
                              ("INVALID_JSON", lambda: self.source.write_text("{")),
                              ("FILE_TOO_LARGE", lambda: self.source.write_bytes(b"x" * 65537))]:
            with self.subTest(reason=reason):
                setup()
                records = probes.collect(self.config, Event())
                self.assertEqual(records["spine.semantic"].reason_code, reason)
                self.assertEqual(records["spine.process"].outcome, "PASS")
                self.source.chmod(0o600)

    def test_probe_output_limit_and_fixed_systemctl_query(self):
        argv = command(self.config["source_bindings"][1])
        self.assertEqual(argv[:2], ["/usr/bin/systemctl", "show"])
        self.assertEqual(argv[-2:], ["--", "spine-worker.service"])
        probes = HostProbes(command_for=lambda _: child('print("x" * 70000)'))
        self.addCleanup(probes.close)
        results = probes.collect(self.config, Event())
        self.assertEqual({p.reason_code for p in results.values()}, {"PROBE_OUTPUT_TOO_LARGE"})

    def test_restart_window_uses_deltas_and_resets_on_new_invocation(self):
        probes = HostProbes(command_for=self.fixture_command)
        def status(counter, at, invocation="fedcba98765432100123456789abcdef"):
            output = PROCESS.replace("NRestarts=0", f"NRestarts={counter}").rsplit("=", 1)[0] + "=" + invocation
            return probes._systemd("spine.process", output.encode(), at)

        self.assertEqual(status(100, 1).outcome, "PASS")
        self.assertEqual(status(102, 15).outcome, "PASS")
        self.assertEqual(status(103, 30).reason_code, "RESTART_STORM")
        self.assertEqual(status(104, 340).outcome, "PASS")
        self.assertEqual(status(500, 345, "a" * 32).outcome, "PASS")
        self.assertEqual(status(0, 350, "a" * 32).outcome, "PASS")

    def test_launch_through_cli(self):
        self.config["source_bindings"] = [b for b in self.config["source_bindings"] if b["source_kind"] != "SYSTEMD"]
        self.config.update(poll_interval_ms=5000, probe_timeout_ms=2000, cycle_deadline_ms=4000)
        self.write(self.config_path, self.config)
        root = Path(__file__).resolve().parents[1]
        start = monotonic()
        result = subprocess.run([sys.executable, "-B", str(root / "scripts/pulse"), "run",
                                 "--config", str(self.config_path), "--bootstrap", "--cycles", "2"],
                                capture_output=True, text=True, check=True, timeout=10)
        self.assertGreaterEqual(monotonic() - start, 5)
        reports = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual([r["sequence"] for r in reports], [1, 2])
        for report in reports:
            self.assertEqual((report["readiness"], report["off_host_monitoring"]), ("UNKNOWN", "DISABLED"))
            self.assertEqual(report["basis"], "OBSERVED")
            self.assertEqual(report["fake_attempts"], [])

    def test_replay_cannot_use_foreground_store(self):
        foreground(self.config_path, bootstrap=True, stop=Event(), report=lambda _: None,
                   cycle_limit=1, probes=HostProbes(command_for=self.fixture_command))
        timeline = self.config_path.parent / "frames.json"
        self.write(timeline, [{"at": self.stamp(datetime.now(timezone.utc)), "offset_ms": 0, "observations": {}}])
        with self.assertRaisesRegex(ConfigError, "FILE_UNAVAILABLE"):
            replay(self.config_path, timeline)

    def test_heartbeat_and_live_transport_rejected_before_probes(self):
        policy = json.loads(self.policy_path.read_bytes())
        policy["routes"][0]["primary"]["profile_id"] = "openclaw-send-2026.6.6-1"
        self.write(self.policy_path, policy)
        with patch("pulse_monitor.probes.subprocess.Popen", side_effect=AssertionError("probe started")):
            with self.assertRaisesRegex(ConfigError, "FAKE_PRIMARY_REQUIRED"):
                foreground(self.config_path, bootstrap=True, stop=Event(), report=lambda _: None, cycle_limit=1)
            self.config["heartbeat"]["enabled"] = True
            self.write(self.config_path, self.config)
            with self.assertRaises(ConfigError):
                foreground(self.config_path, bootstrap=True, stop=Event(), report=lambda _: None, cycle_limit=1)
        self.assertFalse(self.state.exists())


if __name__ == "__main__":
    unittest.main()
