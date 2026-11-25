"""Integration tests through replay, durable publication and operator inspection."""
from contextlib import closing, redirect_stdout, redirect_stderr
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

    def test_inspect_committed_incident_outbox_and_blocked_route(self):
        self.assertEqual(self.cli("inspect", "outbox", "--config", self.cfg)[0], 3)
        self.assertFalse(self.state.exists())
        report = self.run_frames(self.frames, bootstrap=True)
        self.archive.rename(self.state / "offline-archive")
        def inspect(operation, *args):
            return self.cli("inspect", operation, "--config", self.cfg, "--json", *args)
        with artifacts.writer(self.config, bootstrap=False), patch("pulse_monitor.cli.Engine", side_effect=AssertionError):
            code, incidents = inspect("incidents")
            self.assertEqual(code, 0)
            validate_contract(incidents, "inspection-result")
            ref, = incidents["record_refs"]
            row = inspect("incidents", "--show", ref)[1]["record"]
            self.assertEqual((row["state"], row["episode_id"]), ("RESOLVED", report["incidents"][0]["episode_id"]))
            self.assertEqual((row["accepted_routes"], row["uncertain_routes"]), (["operator-primary"], []))
            code, page = inspect("outbox", "--limit", 1)
            self.assertEqual(code, 0)
            cursor = page["next_cursor"]
            self.assertEqual(inspect("incidents", "--cursor", cursor)[0], 2)
            self.assertEqual(inspect("outbox", "--limit", 101)[0], 2)
            self.assertEqual(inspect("outbox", "--show", "../monitor.json")[0], 2)
            refs = list(page["record_refs"])
            while "next_cursor" in page:
                code, page = inspect("outbox", "--limit", 1, "--cursor", page["next_cursor"])
                self.assertEqual(code, 0)
                refs.extend(page["record_refs"])
            self.assertEqual(refs, sorted(set(refs)))
            rows = [inspect("outbox", "--show", r)[1]["record"] for r in refs]
            notices = [r for r in rows if "attempt_count" in r]
            self.assertEqual(sorted(r["kind"] for r in notices), ["OPEN", "RESOLVED"])
            self.assertTrue(all(r["attempts"] == [{"ordinal": 1, "outcome": "ACCEPTED"}] for r in notices))
            self.assertTrue(any(r.get("reason_code") == "ROUTE_BLOCKED" for r in rows))
            self.assertFalse(any(k in str(rows) for k in ("destination_ref", "credential_ref", "provider_ref")))

    def test_inspection_does_not_recover_an_unfinished_claim(self):
        from pulse_monitor.engine import Engine
        from pulse_monitor.config import load_fake_policy
        with patch.object(Engine, "dispatch", return_value=0):
            self.run_frames(self.frames[:1], bootstrap=True)
        with artifacts.writer(self.config, bootstrap=False) as path, Engine(path, initialize=False) as engine:
            policy = load_fake_policy(self.config["route_policy_path"])
            claim = engine.claim(policy=policy, now=self.frames[0]["at"])
            code, detail = self.cli("inspect", "outbox", "--config", self.cfg, "--show",
                                    "outbox:" + claim.notification_key[7:])
            self.assertEqual(code, 0)
            self.assertEqual(detail["record"]["attempts"], [{"ordinal": 1, "outcome": "IN_FLIGHT"}])
            self.assertEqual(engine.outbox()[0]["state"], "IN_FLIGHT")
            self.assertEqual(engine.db.execute("SELECT count(*) FROM receipts").fetchone()[0], 0)

    def test_inspect_cursors_expire_on_new_records_and_report_version_errors(self):
        self.run_frames(self.frames[:1], bootstrap=True)
        cmd = ("inspect", "outbox", "--config", self.cfg)
        cursor = self.cli(*cmd, "--limit", 1)[1]["next_cursor"]
        self.run_frames(self.frames[1:])
        status, stale = self.cli(*cmd, "--cursor", cursor)
        self.assertEqual((status, stale["result"], stale["record_refs"]), (2, "INVALID", []))
        with sqlite3.connect(self.state / "pulse.sqlite") as db:
            db.execute("PRAGMA user_version=42")
        status, newer = self.cli(*cmd)
        self.assertEqual((status, newer["result"], newer["record_refs"]), (4, "INCOMPATIBLE", []))

    def test_inspection_deadline_has_a_machine_readable_timeout(self):
        import signal
        def expire(*args, **kwargs):
            signal.raise_signal(signal.SIGALRM)
        with patch("pulse_monitor.inspection.records", side_effect=expire):
            code, page = self.cli("inspect", "outbox", "--config", self.cfg, "--json")
        self.assertEqual((code, page["result"], page["record_refs"]), (5, "TIMEOUT", []))
        validate_contract(page, "inspection-result")

    def test_retention_expires_archives_before_resolved_incident_history(self):
        from datetime import datetime, timedelta
        self.run_frames(self.frames, bootstrap=True)
        def later(day):
            # Shift all evidence timestamps together so the clock and producer records agree.
            old = datetime.fromisoformat(self.frames[-1]["at"].replace("Z", "+00:00"))
            frame = json.loads(json.dumps(self.frames[-1]).replace(
                old.date().isoformat(), (old + timedelta(days=day)).date().isoformat()))
            frames = [frame]
            if day == 91:
                next_at = old + timedelta(days=day, minutes=10)
                following = json.loads(json.dumps(frame).replace(frame["at"], next_at.isoformat().replace("+00:00", "Z")))
                following["offset_ms"] += 600000
                frames.append(following)
            return self.run_frames(frames)
        week = later(8)
        self.assertEqual(week["retention"]["archives_pruned"], 14)
        self.assertEqual(len(week["incidents"]), 1)
        self.assertEqual(self.health()[0], 0)
        self.assertEqual(len(list(self.archive.glob("archive/*/*/*/*/pulse.json"))), 1)
        quarter = later(91)
        self.assertEqual(quarter["retention"]["episodes_pruned"], 1)
        self.assertEqual(quarter["incidents"], [])
        self.assertEqual(quarter["fake_attempts"], [])
        with sqlite3.connect(self.state / "pulse.sqlite") as db:
            for table in ("heads", "notices", "receipts", "attempts", "transitions", "progress_tokens", "decisions"):
                self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM evaluations").fetchone()[0], 2)
        self.assertEqual(self.health()[1]["off_host_monitoring"], "DISABLED")

    def test_quota_protects_latest_and_live_recovery_and_retains_fake_receipts(self):
        with patch("pulse_monitor.retention.ARCHIVE_CAP", 1):
            report = self.run_frames(self.frames[:5], bootstrap=True)
            self.assertEqual(report["retention"]["state"], "PRESSURE")
            self.assertEqual(len(list(self.archive.glob("archive/*/*/*/*/pulse.json"))), 5)
            # Restart invalidates the old in-progress window. Replaying one more
            # fresh frame must still preserve the opening transition and its budget.
            report = self.run_frames(self.frames[5:6])
        self.assertEqual(len(report["incidents"]), 1)
        self.assertEqual(self.health()[0], 0)
        with sqlite3.connect(self.state / "pulse.sqlite") as db:
            self.assertEqual(db.execute("SELECT kind,state FROM notices").fetchall(), [("OPEN","ACCEPTED")])
            self.assertEqual(db.execute("SELECT count(*) FROM evaluations").fetchone()[0], 6)

    def test_quota_refuses_unrecognized_generation_files(self):
        self.run_frames(self.frames, bootstrap=True)
        candidate = sorted(self.archive.glob("archive/*/*/*/*"))[0]
        foreign = candidate / "operator-note"
        foreign.write_text("preserve")
        with patch("pulse_monitor.retention.ARCHIVE_CAP", 1):
            report = self.run_frames([dict(self.frames[-1], at="2026-11-24T20:01:10Z")])
        self.assertEqual(report["retention"]["state"], "ARCHIVE_UNAVAILABLE")
        self.assertEqual(foreign.read_text(), "preserve")
        self.assertTrue((candidate / "pulse.json").exists())

    def test_restart_finishes_interrupted_archive_prune_with_relaxed_quota(self):
        self.run_frames(self.frames, bootstrap=True)
        unlink = Path.unlink
        def interrupt(path, *args, **kwargs):
            if path.parent.name.startswith(".prune-") and path.name == "sha256.json":
                raise OSError("interrupted")
            return unlink(path, *args, **kwargs)
        next_frame = dict(self.frames[-1], at="2026-11-24T20:01:10Z")
        with patch("pulse_monitor.retention.ARCHIVE_CAP", 1), patch.object(Path, "unlink", interrupt):
            report = self.run_frames([next_frame])
        self.assertEqual(report["retention"]["state"], "ARCHIVE_UNAVAILABLE")
        retired, = self.archive.glob("archive/*/*/*/.prune-*")
        resumed = self.run_frames([dict(next_frame, at="2026-11-24T20:01:15Z")])
        self.assertFalse(retired.exists())
        self.assertEqual(resumed["fake_attempts"], [])
        self.assertEqual(self.health()[0], 0)

    def test_legacy_episode_conditions_reconstruct_without_an_extra_notice(self):
        report = self.run_frames(self.frames[:2], bootstrap=True)
        eid = report["incidents"][0]["episode_id"]
        ref = "incident:" + eid
        def detail():
            status, page = self.cli("inspect", "incidents", "--config", self.cfg, "--show", ref)
            self.assertEqual(status, 0)
            return page["record"]
        before = detail()["conditions"]
        with sqlite3.connect(self.state / "pulse.sqlite") as db:
            ctx = json.loads(db.execute("SELECT context FROM episodes").fetchone()[0])
            del ctx["conditions"]
            db.execute("UPDATE episodes SET context=?", (json.dumps(ctx),))
        older = detail()
        self.assertFalse(older["conditions_recorded"])
        self.assertEqual(older["conditions"], before)
        resumed = self.run_frames(self.frames[2:3])
        self.assertEqual(resumed["fake_attempts"], [])
        self.assertTrue(detail()["conditions_recorded"])
        self.assertEqual(detail()["episode_id"], eid)

    def test_busy_and_corrupt_store_do_not_reopen_or_send(self):
        self.run_frames(self.frames[:1], bootstrap=True)
        path = self.state / "pulse.sqlite"
        with closing(sqlite3.connect(path)) as db:
            db.execute("BEGIN IMMEDIATE")
            with patch("pulse_monitor.delivery.FakePrimaryTransport.send", side_effect=AssertionError):
                self.assertEqual(self.cli("replay", "--config", self.cfg, "--input", self.file)[0], 3)
            db.rollback()
            self.assertEqual(db.execute("SELECT state,attempts FROM notices").fetchall(), [("ACCEPTED", 1)])
        data = b"corrupt pulse test store"
        path.write_bytes(data)
        with patch("pulse_monitor.delivery.FakePrimaryTransport.send", side_effect=AssertionError):
            self.assertEqual(self.cli("replay", "--config", self.cfg, "--input", self.file)[0], 3)
            self.assertEqual(self.cli("inspect", "outbox", "--config", self.cfg)[0], 3)
        self.assertEqual(path.read_bytes(), data)

    def test_rejected_producer_details_never_reach_incident_inspection_or_committed_records(self):
        sentinel = "PRIVATE_BODY_9831_example"
        for frame in self.frames[:2]:
            frame["observations"]["spine.semantic"]["unexpected"] = sentinel
        report = self.run_frames(self.frames[:2], bootstrap=True)
        ref = "incident:" + report["incidents"][0]["episode_id"]
        code, detail = self.cli("inspect", "incidents", "--config", self.cfg, "--show", ref)
        self.assertEqual(code, 0)
        self.assertTrue(any(c["condition_class"] == "evidence" and c["status"] == "UNKNOWN"
                            for c in detail["record"]["conditions"]))
        self.assertNotIn(sentinel, json.dumps(detail))
        with closing(sqlite3.connect(self.state / "pulse.sqlite")) as db:
            self.assertFalse(any(sentinel in line for line in db.iterdump()))
        self.assertFalse(any(sentinel in p.read_text() for p in self.archive.glob("archive/*/*/*/*/pulse.json")))
