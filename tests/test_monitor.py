"""Integration tests through replay, durable publication and operator inspection."""
from contextlib import redirect_stdout, redirect_stderr
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from pulse_monitor import artifacts
from pulse_monitor.cli import main, replay
from pulse_monitor.config import ConfigError, load_config, validate_contract
from pulse_monitor.demo import prepare


class StandaloneMonitor(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve() / "demo"
        self.cfg, self.file = prepare(self.root)
        self.config = load_config(self.cfg)
        self.frames = json.loads(self.file.read_bytes())
        self.state = Path(self.config["state_dir"])
        self.archive = Path(self.config["artifact_root"])

    def run_frames(self, frames, bootstrap=False):
        self.file.write_text(json.dumps(frames))
        return replay(self.cfg, self.file, bootstrap=bootstrap)

    def cli(self, *args):
        output, err = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(err):
            status = main(list(map(str, args)))
        return status, json.loads(output.getvalue() or err.getvalue())

    def health(self):
        return self.cli("inspect", "health", "--config", self.cfg, "--json")

    def test_outage_and_recovery_are_offline_and_schema_valid(self):
        with patch("socket.socket", side_effect=AssertionError("unexpected socket")), \
             patch("socket.getaddrinfo", side_effect=AssertionError("unexpected DNS")), \
             patch("subprocess.Popen", side_effect=AssertionError("unexpected process")):
            report = self.run_frames(self.frames, bootstrap=True)
        self.assertEqual(report["fake_attempts"], ["OPEN", "RESOLVED"])
        self.assertEqual([(i["state"], i["revision"]) for i in report["incidents"]], [("RESOLVED", 3)])
        records = [json.loads(f.read_bytes()) for f in sorted(self.archive.glob("archive/*/*/*/*/pulse.json"))]
        self.assertEqual(len(records), 14)
        for record in records:
            validate_contract(record, "pulse-artifact")
            self.assertEqual(record["provenance"]["basis"], "SYNTHETIC")
            self.assertEqual(record["health"]["alert_delivery"], "UNKNOWN")
            self.assertEqual(len(record["assessments"][0]["routes"]), 2)
        self.assertEqual([r["health"]["operational"] for r in records], ["DOWN"] + ["RECOVERING"] * 12 + ["UP"])
        status, health = self.health()
        self.assertEqual((status, health["health_state"], health["off_host_monitoring"]), (0, "UP", "DISABLED"))
        validate_contract(health, "inspection-result")
        self.assertFalse((self.root / "producer").exists())

    def test_restart_recovers_same_episode_without_resending_open(self):
        first = self.run_frames(self.frames[:1], bootstrap=True)
        second = self.run_frames(self.frames[1:])
        self.assertEqual(first["fake_attempts"], ["OPEN"])
        self.assertEqual(second["fake_attempts"], ["RESOLVED"])
        self.assertEqual(first["incidents"][0]["episode_id"], second["incidents"][0]["episode_id"])

    def test_lost_publication_recovers_original_generation(self):
        with patch("pulse_monitor.cli.artifacts.publish", side_effect=OSError("fsync")):
            report = self.run_frames(self.frames[:1], bootstrap=True)
        self.assertEqual(report["publication"], "UNAVAILABLE")
        self.assertEqual(self.health()[0], 3)
        resumed = self.run_frames(self.frames[1:2])
        self.assertEqual(resumed["fake_attempts"], [])
        records = sorted(self.archive.glob("archive/*/*/*/*/pulse.json"))
        self.assertEqual([json.loads(p.read_bytes())["health"]["operational"] for p in records], ["DOWN", "RECOVERING"])
        self.assertEqual(self.health()[1]["health_state"], "RECOVERING")

    def test_missing_archive_continues_in_same_store_across_restart(self):
        first = self.run_frames(self.frames[:1], bootstrap=True)
        self.archive.rename(self.state / "disconnected")
        completed = self.run_frames(self.frames[1:])
        self.assertEqual(completed["publication"], "UNAVAILABLE")
        self.assertEqual(first["incidents"][0]["episode_id"], completed["incidents"][0]["episode_id"])
        self.assertEqual(completed["fake_attempts"], ["RESOLVED"])
        self.assertEqual(self.health()[0], 3)

    def test_latest_pointer_rollback_and_artifact_tampering_block_health(self):
        self.run_frames(self.frames[:2], bootstrap=True)
        pointer = self.archive / "latest"
        original = pointer.readlink()
        older = sorted(self.archive.glob("archive/*/*/*/*"))[0]
        pointer.unlink()
        pointer.symlink_to(older.relative_to(self.archive))
        self.assertEqual(self.health()[1]["reason_code"], "ARCHIVE_GENERATION_MISMATCH")
        pointer.unlink()
        pointer.symlink_to(original)
        with (pointer / "pulse.json").open("ab") as generation:
            generation.write(b" ")
        self.assertEqual(self.health()[1]["reason_code"], "ARCHIVE_DIGEST_MISMATCH")
        pointer.unlink()
        pointer.symlink_to("../../unexpected")
        self.assertEqual(self.health()[1]["reason_code"], "INVALID_GENERATION_PATH")

    def test_lost_publication_ack_reuses_immutable_generation(self):
        with patch("pulse_monitor.engine.Engine.mark_published", side_effect=sqlite3.OperationalError):
            with self.assertRaises(sqlite3.OperationalError):
                self.run_frames(self.frames[:1], bootstrap=True)
        prior = (self.archive / "latest").resolve() / "pulse.json"
        contents, inode = prior.read_bytes(), prior.stat().st_ino
        self.assertEqual(self.health()[1]["reason_code"], "PUBLICATION_PENDING")
        resumed = self.run_frames(self.frames[1:2])
        self.assertEqual(resumed["fake_attempts"], ["OPEN"])
        self.assertEqual((prior.read_bytes(), prior.stat().st_ino), (contents, inode))

    def test_singleton_and_missing_database_fail_closed(self):
        self.run_frames(self.frames[:1], bootstrap=True)
        with artifacts.writer(self.config, bootstrap=False):
            with self.assertRaisesRegex(ConfigError, "WRITER_ALREADY_ACTIVE"):
                self.run_frames(self.frames[1:2])
        (self.state / "pulse.sqlite").unlink()
        with self.assertRaisesRegex(ConfigError, "STORE_MISSING"):
            self.run_frames(self.frames[1:2])
        self.assertFalse((self.state / "pulse.sqlite").exists())

    def test_invalid_config_or_frame_has_no_bootstrap_effect(self):
        frame = dict(self.frames[0], observations={"unknown.check": {}})
        with self.assertRaisesRegex(ConfigError, "INVALID_REPLAY_FRAME"):
            self.run_frames([self.frames[0], frame], bootstrap=True)
        config = json.loads(self.cfg.read_bytes())
        config["heartbeat"]["enabled"] = True
        self.cfg.write_text(json.dumps(config))
        self.assertEqual(self.cli("replay", "--config", self.cfg, "--input", self.file, "--bootstrap")[0], 2)
        self.assertFalse(self.state.exists())

    def test_timestamp_grammar_and_non_fake_binding_rejected_before_bootstrap(self):
        for stamp in ["2026-11-24Z", "2026-11-24T99:00:00Z", "2026-11-24 20:00:00Z"]:
            with self.subTest(stamp=stamp), self.assertRaises(ConfigError):
                self.run_frames([dict(self.frames[0], at=stamp)], bootstrap=True)
        policy_path = Path(self.config["route_policy_path"])
        policy = json.loads(policy_path.read_bytes())
        policy["routes"][0]["primary"]["profile_id"] = "openclaw-send-2026.6.6-1"
        policy_path.write_text(json.dumps(policy))
        with self.assertRaisesRegex(ConfigError, "UNSUPPORTED_REPLAY_TRANSPORT"):
            self.run_frames(self.frames[:1], bootstrap=True)
        self.assertFalse(self.state.exists())

    def test_missing_primary_keeps_incident_local(self):
        policy_path = Path(self.config["route_policy_path"])
        policy = json.loads(policy_path.read_bytes())
        del policy["routes"][0]["primary"]
        policy_path.write_text(json.dumps(policy))
        report = self.run_frames(self.frames[:1], bootstrap=True)
        self.assertEqual(report["fake_attempts"], [])
        self.assertEqual(report["incidents"][0]["state"], "OPEN")

    def test_initialization_is_explicit_and_inspection_read_only(self):
        self.assertEqual(self.health()[0], 3)
        self.assertFalse(self.state.exists())
        self.assertEqual(self.cli("replay", "--config", self.cfg, "--input", self.file)[0], 3)
        self.assertFalse(self.state.exists())
        self.assertEqual(self.cli("config", "validate", "--file", self.cfg)[1]["result"], "OK")
