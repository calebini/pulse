"""Exercise the real foreground scheduler and bounded adapters in private stores."""
from contextlib import closing, contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
from select import select
import signal
import sqlite3
import subprocess
import sys
import tempfile
from threading import Event, Timer
from time import monotonic
import unittest
from unittest.mock import patch
import uuid

from pulse_monitor.cli import foreground, inspect_health, replay
from pulse_monitor.config import ConfigError, LOCAL_OPENCLAW_PROFILE, load_config, load_policy, validate_contract
from pulse_monitor.config_reload import ConfigReload
from pulse_monitor.demo import example
from pulse_monitor.evaluation import evaluate_cycle
from pulse_monitor.openclaw import (LOCAL_COMMAND, LiveOpenClawTransport, LocalOpenClawTransport,
                                   _gateway_send, _invoke)
from pulse_monitor.probes import HostProbes, command


PROCESS = ("ActiveState=active\nSubState=running\nResult=success\n"
           "NRestarts=0\nInvocationID=fedcba98765432100123456789abcdef\n")

START_FOREGROUND = """
import sys
from unittest.mock import patch
from pulse_monitor.cli import main
from pulse_monitor.probes import HostProbes
from test_foreground import ForegroundMonitor

with patch("pulse_monitor.cli.HostProbes", return_value=HostProbes(command_for=ForegroundMonitor.fixture_command)):
    raise SystemExit(main(sys.argv[1:]))
"""


def child(code):
    return [sys.executable, "-B", "-I", "-c", code]


class PollClock:
    """Advance the scheduler's wall and monotonic clocks while running real adapters."""

    def __init__(self):
        self.epoch = datetime.now(timezone.utc)
        self.elapsed = 0.0

    def now(self, tz):
        return (self.epoch + timedelta(seconds=self.elapsed)).astimezone(tz)

    def monotonic(self):
        return self.elapsed

    def wait(self, seconds):
        self.elapsed += seconds
        return False

    def is_set(self):
        return False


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

    def add_service_routes(self):
        inventory = example("runtime-config.two-routes")
        self.config["service_routes"] = inventory["service_routes"]
        sources = [b for b in inventory["source_bindings"] if b["profile_id"] == "service-route-assessment-v1"]
        self.route_paths = {}
        for binding in sources:
            route = "reminders-" + binding["check_id"][-1]
            path = self.source.parent / (route + ".json")
            self.route_paths[route] = path
            binding["source_path"] = str(path)
            self.config["source_bindings"].append(binding)
        self.config.update(poll_interval_ms=5000, probe_timeout_ms=2000, cycle_deadline_ms=4000)
        self.write(self.config_path, self.config)

    def route_record(self, route, stamp, sequence):
        record = example("delivery-capability.producer-a")
        record.update(id=f"assessment:{route}:{sequence}", assessed_at=stamp, created_at=stamp)
        record["provenance"].update(basis="OBSERVED", build_id="service-route-assessment-v1")
        record["routes"][0]["route_id"] = route
        return record

    def publish_cycle(self, clock, sequence, *, down=False, silent=False, advance=0):
        stamp = self.stamp(clock.now(timezone.utc) + timedelta(seconds=advance))
        semantic = example("spine-health-legacy")
        semantic["snapshot_ts_utc"] = stamp
        if not down:
            semantic.update(state="UP", is_ready=True, last_successful_cycle_id=f"work-{sequence}",
                            last_failure_reason=None)
        self.write(self.source, semantic)
        for route, path in self.route_paths.items():
            if silent and route == "reminders-b":
                path.unlink(missing_ok=True)
            else:
                self.write(path, self.route_record(route, stamp, sequence))

    def run_on_clock(self, clock, cycles, report, *, probes=None, transport=None, bootstrap=True):
        probes = probes or HostProbes(command_for=self.fixture_command)
        with patch("pulse_monitor.cli.datetime", clock), patch("pulse_monitor.cli.monotonic", clock.monotonic), \
                patch("pulse_monitor.openclaw.datetime", clock):
            self.assertEqual(foreground(self.config_path, bootstrap=bootstrap, stop=clock, report=report,
                                        cycle_limit=cycles, probes=probes, transport=transport), 0)

    def prepare_local_sender(self, *, dest="Offline-Recipient", channel=None):
        policy = json.loads(self.policy_path.read_bytes())
        primary = policy["routes"][0]["primary"]
        if channel is not None:
            primary["channel"] = channel
        primary.update(profile_id=LOCAL_OPENCLAW_PROFILE, credential_ref="local-test",
                       destination_digest="sha256:" + sha256(dest.encode()).hexdigest())
        directory = self.policy_path.parent / "test-destinations"
        directory.mkdir(mode=0o700)
        path = directory / primary["destination_ref"]
        path.write_bytes(dest.encode())
        path.chmod(0o600)
        self.write(self.policy_path, policy)
        self.sample()
        return policy, path

    def test_local_openclaw_commits_request_before_exec_and_records_bound_receipt(self):
        policy, dest = self.prepare_local_sender()
        # Give the dispatcher a second eligible route. Revoke it while the first child runs.
        other = deepcopy(policy["routes"][0])
        other["route_id"] = "second-operator"
        policy["routes"].append(other)
        self.write(self.policy_path, policy)
        db_path = self.state / "pulse.sqlite"
        invoked = []
        def run_fixture(argv):
            with closing(sqlite3.connect(db_path)) as db:
                request, attempt, state = db.execute("""SELECT t.request,t.attempt,n.state FROM transport_attempts t
                    JOIN attempts a USING(attempt_id) JOIN notices n USING(notification_key)""").fetchone()
            req, att = json.loads(request), json.loads(attempt)
            validate_contract(req, "transport-request")
            validate_contract(att, "delivery-attempt")
            self.assertEqual((state, att["outcome"]), ("IN_FLIGHT", "IN_FLIGHT"))
            self.assertEqual(att["request_digest"], "sha256:" + sha256(request.encode()).hexdigest())
            self.assertEqual(req["payload_digest"], "sha256:" + sha256(req["message"].encode()).hexdigest())
            self.assertEqual((req["attempt_ref"], req["notification_key"]), (att["id"], att["notification_key"]))
            params = json.loads(argv[-2])
            self.assertEqual(params, {"channel": other["primary"]["channel"], "to": dest.read_text(),
                                      "message": req["message"], "idempotencyKey": req["notification_key"]})
            self.assertNotIn(dest.read_text(), request + attempt)
            other["enabled"] = False
            self.write(self.policy_path, policy)
            invoked.append(req)
            return _invoke(argv)

        reports = []
        with patch("pulse_monitor.openclaw._invoke", side_effect=run_fixture):
            self.run_on_clock(PollClock(), 3, reports.append, transport=LocalOpenClawTransport())
        self.assertEqual(len(invoked), 1)
        self.assertEqual(sum(r["local_test_attempts"] for r in reports), 1)
        self.assertTrue(all((r["off_host_monitoring"], r["primary_transport"]) ==
                            ("DISABLED", "OPENCLAW_LOCAL_TEST") for r in reports))
        with closing(sqlite3.connect(db_path)) as db:
            receipt, attempt = [json.loads(x) for x in db.execute("SELECT receipt,attempt FROM transport_attempts").fetchone()]
            states = dict(db.execute("SELECT route_id,state FROM notices WHERE kind='OPEN'"))
        validate_contract(receipt, "delivery-receipt")
        self.assertEqual(states, {"operator-primary": "ACCEPTED", "second-operator": "CANCELLED"})
        self.assertEqual(receipt["outcome"], "ACCEPTED")
        self.assertEqual(receipt["attempt_ref"], invoked[0]["attempt_ref"])
        self.assertEqual(receipt["provenance"]["basis"], "SYNTHETIC")
        self.assertEqual(attempt["receipt_ref"], receipt["id"])
        self.assertRegex(receipt["provider_ref"], r"^Msg-[a-f0-9]{32}$")
        self.assertEqual(receipt["provider_ref_digest"], "sha256:" + sha256(receipt["provider_ref"].encode()).hexdigest())

    def test_local_openclaw_blocks_changed_destination_and_replay_refuses_profile(self):
        _, dest = self.prepare_local_sender()
        with self.assertRaisesRegex(ConfigError, "UNSUPPORTED_REPLAY_TRANSPORT"):
            replay(self.config_path, self.source)
        dest.write_text("Replacement")
        with patch("pulse_monitor.openclaw._invoke", side_effect=AssertionError("unapproved destination")):
            self.run_on_clock(PollClock(), 2, lambda _: None, transport=LocalOpenClawTransport())
        with closing(sqlite3.connect(self.state / "pulse.sqlite")) as db:
            receipt = json.loads(db.execute("SELECT receipt FROM transport_attempts").fetchone()[0])
        self.assertEqual((receipt["outcome"], receipt["reason_code"]), ("FAILED", "DESTINATION_MISMATCH"))

    def local_trial(self, mode):
        directory = self.policy_path.parent.parent / "gateway-trial"
        directory.mkdir()
        (directory / "mode").write_text(mode)
        return directory, (*LOCAL_COMMAND, "--trial", str(directory))

    def inspect_local(self, operation, *args):
        cmd = [sys.executable, "-B", str(Path(__file__).resolve().parents[1] / "scripts/pulse"), "inspect",
               operation, "--config", str(self.config_path), *args]
        return json.loads(subprocess.check_output(cmd))

    def test_openclaw_native_failure_results_and_output_limits(self):
        directory, command = self.local_trial("accept")
        request = example("transport-request")
        cases = {"lost-reply": "GATEWAY_EXIT", "missing-id": "GATEWAY_RESULT_INVALID",
                 "truncated": "GATEWAY_RESULT_INVALID", "multiple": "GATEWAY_RESULT_INVALID",
                 "stderr-only": "GATEWAY_RESULT_INVALID", "rate-limit": "GATEWAY_RESULT_INVALID",
                 "server-error": "GATEWAY_RESULT_INVALID", "partial": "GATEWAY_RESULT_INVALID",
                 "oversize-stdout": "GATEWAY_OUTPUT_LIMIT", "oversize-stderr": "GATEWAY_OUTPUT_LIMIT",
                 "warn-and-accept": "PROVIDER_ACCEPTED"}
        for mode, reason in cases.items():
            with self.subTest(mode=mode):
                (directory / "mode").write_text(mode)
                receipt = _gateway_send(command, request, "test-channel", "Offline-Recipient")
                self.assertEqual(receipt["reason_code"], reason)
                self.assertEqual(receipt["outcome"], "ACCEPTED" if mode == "warn-and-accept" else "UNKNOWN")
                self.assertNotIn("safe_retry_proof", receipt)

    def exercise_whatsapp_receipt(self, mode):
        destination = "111-1@g.us"
        self.prepare_local_sender(dest=destination, channel="whatsapp")
        directory, command = self.local_trial(mode)
        reports = []
        with patch("pulse_monitor.openclaw.LOCAL_COMMAND", command):
            self.run_on_clock(PollClock(), 3, reports.append, transport=LocalOpenClawTransport())
            self.assertTrue(all(r["off_host_monitoring"] == "DISABLED" for r in reports))
            effect = json.loads((directory / "effects.jsonl").read_text())
            with closing(sqlite3.connect(self.state / "pulse.sqlite")) as db:
                raw_receipt, = db.execute("SELECT receipt FROM transport_attempts").fetchone()
            receipt = json.loads(raw_receipt)
            self.assertNotIn("@g.us", raw_receipt)
            if mode == "accept":
                self.assertEqual((receipt["outcome"], receipt["provider_ref"]), ("ACCEPTED", effect["id"]))
                self.assertEqual(receipt["provider_ref_digest"], "sha256:" + sha256(effect["id"].encode()).hexdigest())
            else:
                self.assertEqual((receipt["outcome"], receipt["reason_code"]), ("UNKNOWN", "GATEWAY_RESULT_INVALID"))
                self.assertNotIn("provider_ref", receipt)
                self.assertNotIn("safe_retry_proof", receipt)
                self.verify_openclaw_restart(directory, effect, "GATEWAY_RESULT_INVALID")

    def test_openclaw_whatsapp_matching_tojid_accepts_provider_id(self):
        self.exercise_whatsapp_receipt("accept")

    def prepare_operator_trial(self):
        home = self.policy_path.parent
        dest = home / ".pulse-qualification/whatsapp-operator/caleb-loop"
        dest.parent.mkdir(parents=True)
        dest.write_text("111-1@g.us")
        dest.chmod(0o600)
        policy = json.loads(self.policy_path.read_bytes())
        route = policy["routes"][0]
        route.update(route_id="operator-whatsapp-test", allowed_classes=["CRITICAL", "RECOVERY"])
        route["primary"].update(profile_id=LiveOpenClawTransport.profile, channel="whatsapp",
                                credential_ref="agent-openclaw-local-config", destination_ref="caleb-loop",
                                destination_digest="sha256:" + sha256(dest.read_bytes()).hexdigest())
        self.write(self.policy_path, policy)
        return home, policy

    def test_openclaw_trial_uses_two_labeled_slots_and_observed_receipts(self):
        home, _ = self.prepare_operator_trial()
        self.add_service_routes()
        clock = PollClock()
        self.publish_cycle(clock, 1, down=True)
        reports = []

        def publish(cycle):
            reports.append(cycle)
            seq = cycle["sequence"] + 1
            if seq == 18:
                clock.elapsed += 360
            self.publish_cycle(clock, seq, down=seq <= 2 or seq >= 18, advance=5)

        directory, command = self.local_trial("accept")
        with patch("pulse_monitor.openclaw.AGENT_HOME", home), patch("pulse_monitor.openclaw.LIVE_COMMAND", command), \
                patch("pulse_monitor.openclaw._trial_environment", return_value={"LC_ALL": "C"}) as preflight:
            self.run_on_clock(clock, 21, publish, transport=LiveOpenClawTransport())
        self.assertEqual(preflight.call_count, 2)
        self.assertEqual(len((directory / "effects.jsonl").read_text().splitlines()), 2)
        self.assertTrue(all((r["primary_transport"], r["off_host_monitoring"]) == ("OPENCLAW_TRIAL", "DISABLED")
                            for r in reports))
        with closing(sqlite3.connect(self.state / "pulse.sqlite")) as db:
            rows = db.execute("SELECT request,receipt FROM transport_attempts ORDER BY rowid").fetchall()
            self.assertEqual(db.execute("SELECT count(DISTINCT episode_id) FROM trial_slots").fetchone()[0], 1)
            self.assertGreater(db.execute("SELECT count(*) FROM episodes").fetchone()[0], 1)
        for (request, receipt), kind in zip(rows, ("OPEN", "RESOLVED"), strict=True):
            self.assertTrue(json.loads(request)["message"].startswith(f"Operator trial. {kind}."))
            self.assertEqual(json.loads(receipt)["provenance"]["basis"], "OBSERVED")
            self.assertEqual(json.loads(receipt)["outcome"], "ACCEPTED")
            self.assertNotIn("@g.us", request + receipt)

    def test_openclaw_trial_disabled_and_wrong_credential_block_dispatch(self):
        _, policy = self.prepare_operator_trial()
        route = policy["routes"][0]
        route["enabled"] = False
        self.write(self.policy_path, policy)
        self.sample()
        with patch("pulse_monitor.openclaw._invoke", side_effect=AssertionError("unexpected send")):
            self.run_on_clock(PollClock(), 2, lambda _: None, transport=LiveOpenClawTransport())
            route["enabled"] = True
            route["primary"]["credential_ref"] = "local-test"
            self.write(self.policy_path, policy)
            with self.assertRaisesRegex(ConfigError, "OPERATOR_TRIAL_BINDING_REQUIRED"):
                self.run_on_clock(PollClock(), 1, lambda _: None, transport=LiveOpenClawTransport(), bootstrap=False)

    def test_openclaw_trial_rechecks_policy_after_claim(self):
        home, policy = self.prepare_operator_trial()
        self.sample()

        def revoke(_destination):
            policy["routes"][0]["enabled"] = False
            self.write(self.policy_path, policy)
            return {"LC_ALL": "C"}

        with patch("pulse_monitor.openclaw.AGENT_HOME", home), \
                patch("pulse_monitor.openclaw._trial_environment", side_effect=revoke), \
                patch("pulse_monitor.openclaw._invoke", side_effect=AssertionError("revoked route")):
            self.run_on_clock(PollClock(), 3, lambda _: None, transport=LiveOpenClawTransport())
        with closing(sqlite3.connect(self.state / "pulse.sqlite")) as db:
            receipt = json.loads(db.execute("SELECT receipt FROM transport_attempts").fetchone()[0])
        self.assertEqual((receipt["outcome"], receipt["reason_code"]), ("FAILED", "TRIAL_POLICY_CHANGED"))
        with self.assertRaisesRegex(ValueError, "TRIAL_STORE_PROFILE_MISMATCH"):
            self.run_on_clock(PollClock(), 1, lambda _: None, bootstrap=False)

    def test_openclaw_whatsapp_mismatched_tojid_freezes_replay(self):
        self.exercise_whatsapp_receipt("wrong-jid")

    def test_openclaw_whatsapp_tojid_mapping_is_narrow(self):
        destination = "111-1@g.us"
        base = {"messageId": "Msg-Ab12", "toJid": destination}
        cases = [
            ("whatsapp", base),
            ("test-channel", dict(base, channel="test-channel")),
            ("whatsapp", dict(base, channel="test-channel")),
            ("whatsapp", dict(base, channel="whatsapp", to="222-2@g.us")),
            ("whatsapp", dict(base, channel="whatsapp", toJid=None)),
            ("whatsapp", dict(base, channel="whatsapp", error="partial")),
            ("whatsapp", dict(base, channel="whatsapp", messageId="unknown")),
            ("whatsapp", dict(base, channel="whatsapp", messageId="Msg-" + destination)),
        ]
        for channel, result in cases:
            with self.subTest(channel=channel, result=result), patch(
                    "pulse_monitor.openclaw._invoke", return_value=("GATEWAY_RESULT", result)):
                receipt = _gateway_send(LOCAL_COMMAND, example("transport-request"), channel, destination)
                self.assertEqual((receipt["outcome"], receipt["reason_code"]), ("UNKNOWN", "GATEWAY_RESULT_INVALID"))
                self.assertNotIn("provider_ref", receipt)

    def test_openclaw_timeout_keeps_polling_and_restart_freezes_unknown(self):
        self.prepare_local_sender()
        directory, command = self.local_trial("hang-after-send")
        in_flight_polls = []
        elapsed_sends = []

        def timed_invoke(argv):
            start = monotonic()
            result = _invoke(argv)
            elapsed_sends.append(monotonic() - start)
            return result

        def report(cycle):
            self.assertEqual(cycle["off_host_monitoring"], "DISABLED")
            self.assertNotIn("deadman.ack", [p["check_id"] for p in cycle["probes"]])
            self.sample()
            if (directory / "effects.jsonl").exists():
                with closing(sqlite3.connect(self.state / "pulse.sqlite")) as db:
                    if db.execute("SELECT state FROM notices WHERE kind='OPEN'").fetchone() == ("IN_FLIGHT",):
                        in_flight_polls.append(cycle["sequence"])

        with patch("pulse_monitor.openclaw.LOCAL_COMMAND", command), \
                patch("pulse_monitor.openclaw._invoke", side_effect=timed_invoke), \
                patch("socket.socket", side_effect=AssertionError("unexpected Monitor network access")):
            self.assertEqual(foreground(self.config_path, bootstrap=True, stop=Event(), report=report, cycle_limit=5,
                                        probes=HostProbes(command_for=self.fixture_command),
                                        transport=LocalOpenClawTransport()), 0)
            self.assertEqual(len(elapsed_sends), 1)
            self.assertGreaterEqual(elapsed_sends[0], 9.9)
            self.assertLess(elapsed_sends[0], 12)
            self.assertGreaterEqual(len(in_flight_polls), 2)
            effect = json.loads((directory / "effects.jsonl").read_text())
            with self.assertRaises(ProcessLookupError):
                os.kill(effect["pid"], 0)
            self.verify_openclaw_restart(directory, effect, "GATEWAY_TIMEOUT")

    def verify_openclaw_restart(self, directory, effect, reason):
        # A fresh gateway cache cannot deduplicate the old handoff. Restart Monitor
        # beyond the five-minute cache interval, within the opening notice's TTL.
        (directory / "gateway-cache.json").unlink()
        (directory / "mode").write_text("accept")
        clock = PollClock()
        clock.elapsed = 360
        semantic = example("spine-health-legacy")
        semantic["snapshot_ts_utc"] = self.stamp(clock.now(timezone.utc))
        self.write(self.source, semantic)
        episode_ref, = self.inspect_local("incidents")["record_refs"]
        reports = []
        self.run_on_clock(clock, 3, reports.append, transport=LocalOpenClawTransport(), bootstrap=False)
        self.assertTrue(all(r["local_test_attempts"] == 0 for r in reports))
        self.assertEqual(self.inspect_local("incidents")["record_refs"], [episode_ref])
        incident = self.inspect_local("incidents", "--show", episode_ref)["record"]
        self.assertEqual(incident["uncertain_routes"], ["operator-primary"])
        notice_ref = "outbox:" + effect["key"].split(":")[1]
        notice = self.inspect_local("outbox", "--show", notice_ref)["record"]
        self.assertEqual((notice["state"], notice["attempt_count"]), ("UNKNOWN", 1))
        self.assertEqual(notice["attempts"][0]["reason_code"], reason)
        self.assertEqual(self.inspect_local("health")["off_host_monitoring"], "DISABLED")
        with closing(sqlite3.connect(self.state / "pulse.sqlite")) as db:
            self.assertEqual(db.execute("SELECT DISTINCT kind FROM notices").fetchall(), [("OPEN",)])
            self.assertEqual(db.execute("SELECT count(DISTINCT boot_id) FROM evaluations").fetchone()[0], 2)
        self.assertEqual(json.loads((directory / "effects.jsonl").read_text()), effect)
        self.assertFalse((directory / "gateway-cache.json").exists())

    def test_openclaw_restart_after_effect_before_receipt_commit(self):
        self.prepare_local_sender()
        directory, command = self.local_trial("lost-reply")
        harness = """
import os
from pulse_monitor.engine import Engine
from pulse_monitor import openclaw
def crash(self, claim, outcome, **kwargs):
    assert outcome == "UNKNOWN" and kwargs["receipt"]["reason_code"] == "GATEWAY_EXIT"
    os._exit(73)
Engine.complete = crash
openclaw.LOCAL_COMMAND = """ + repr(command) + "\n"
        root = Path(__file__).resolve().parents[1]
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(root / "src"), str(root / "tests")]))
        run = subprocess.run([sys.executable, "-B", "-c", harness + START_FOREGROUND, "run", "--openclaw-local-test",
                              "--bootstrap", "--cycles", "4", "--config", str(self.config_path)],
                             env=env, capture_output=True, timeout=12)
        self.assertEqual(run.returncode, 73, run.stderr)
        with closing(sqlite3.connect(self.state / "pulse.sqlite")) as db:
            self.assertEqual(db.execute("SELECT state FROM notices").fetchall(), [("IN_FLIGHT",)])
        effect = json.loads((directory / "effects.jsonl").read_text())
        with patch("pulse_monitor.openclaw.LOCAL_COMMAND", command):
            self.verify_openclaw_restart(directory, effect, "INTERRUPTED_ATTEMPT")

    def exercise_openclaw_safe_retry(self, restore_sender):
        self.prepare_local_sender()
        directory, command = self.local_trial("accept")
        launcher = directory / "launcher"
        command = (str(launcher), *command[1:])
        self.config["poll_interval_ms"] = 15000
        self.write(self.config_path, self.config)
        clock = PollClock()
        def publish(cycle):
            # Keep the original outage observable through the backoffs.
            semantic = example("spine-health-legacy")
            semantic["snapshot_ts_utc"] = self.stamp(clock.now(timezone.utc) + timedelta(seconds=15))
            self.write(self.source, semantic)
            if restore_sender and not launcher.exists():
                with closing(sqlite3.connect(self.state / "pulse.sqlite")) as db:
                    failures = db.execute("SELECT count(*) FROM attempts WHERE outcome='SAFE_RETRY'").fetchone()[0]
                if failures == 2:
                    launcher.symlink_to(sys.executable)
        reports = []
        with patch("pulse_monitor.openclaw.LOCAL_COMMAND", command):
            self.run_on_clock(clock, 2, publish, transport=LocalOpenClawTransport())
            with closing(sqlite3.connect(self.state / "pulse.sqlite")) as db:
                self.assertEqual(db.execute("SELECT attempts,state FROM notices").fetchall(), [(1, "RETRY_WAIT")])
            clock.elapsed += 15
            def report(cycle):
                reports.append(cycle)
                publish(cycle)
            self.run_on_clock(clock, 8, report, transport=LocalOpenClawTransport(), bootstrap=False)
        with closing(sqlite3.connect(self.state / "pulse.sqlite")) as db:
            rows = db.execute("""SELECT t.request,t.attempt,t.receipt FROM transport_attempts t
                                 JOIN attempts a USING(attempt_id) ORDER BY a.ordinal""").fetchall()
            state, = db.execute("SELECT state FROM notices WHERE kind='OPEN'").fetchone()
        self.assertEqual(len(rows), 3)
        requests = []
        for ordinal, (request, attempt, receipt) in enumerate(rows, 1):
            att, rec = json.loads(attempt), json.loads(receipt)
            req = json.loads(request)
            self.assertEqual(att["request_digest"], "sha256:" + sha256(request.encode()).hexdigest())
            self.assertEqual((att["ordinal"], att["id"]), (ordinal, req["attempt_ref"]))
            if ordinal < 3 or not restore_sender:
                self.assertEqual((rec["outcome"], rec["safe_retry_proof"]), ("SAFE_RETRY", "NOT_INVOKED"))
            requests.append(req)
        self.assertEqual(len({r["attempt_ref"] for r in requests}), 3)
        starts = [datetime.fromisoformat(r["created_at"].replace("Z", "+00:00")) for r in requests]
        self.assertGreaterEqual((starts[1] - starts[0]).total_seconds(), 10)
        self.assertGreaterEqual((starts[2] - starts[1]).total_seconds(), 30)
        for key in ("message", "payload_digest", "notification_key"):
            self.assertEqual(len({r[key] for r in requests}), 1)
        self.assertEqual(state, "ACCEPTED" if restore_sender else "FAILED")
        self.assertEqual(sum(r["local_test_attempts"] for r in reports), 2)
        effects = directory / "effects.jsonl"
        if restore_sender:
            effect = json.loads(effects.read_text())
            self.assertEqual(effect["key"], requests[0]["notification_key"])
            self.assertEqual("sha256:" + effect["message_hash"], requests[0]["payload_digest"])
        else:
            self.assertFalse(effects.exists())

    def test_openclaw_proven_safe_retries_then_one_effect_across_restart(self):
        self.exercise_openclaw_safe_retry(True)

    def test_openclaw_proven_safe_retries_exhaust_cap_across_restart(self):
        self.exercise_openclaw_safe_retry(False)

    def test_silent_required_route_blocks_recovery_until_new_full_window(self):
        self.add_service_routes()
        clock = PollClock()
        self.publish_cycle(clock, 1, down=True)
        reports = []

        def report(cycle):
            reports.append(cycle)
            sequence = cycle["sequence"] + 1
            if sequence <= 30:
                self.publish_cycle(clock, sequence, down=sequence == 2, silent=4 <= sequence <= 17, advance=5)

        self.run_on_clock(clock, 30, report)
        self.assertEqual(reports[1]["fake_attempts"], ["OPEN"])
        self.assertEqual(reports[2]["health"], "RECOVERING")
        self.assertEqual(reports[16]["service_delivery"], "PARTIAL")
        self.assertNotIn(reports[16]["health"], {"UP", "RECOVERING"})
        self.assertTrue(all(r["off_host_monitoring"] == "DISABLED" and r["primary_transport"] == "FAKE" for r in reports))
        self.assertEqual([(r["sequence"], r["fake_attempts"]) for r in reports if r["fake_attempts"]],
                         [(2, ["OPEN"]), (30, ["RESOLVED"])])
        self.assertTrue(all(r["health"] == "RECOVERING" for r in reports[17:29]))
        cli = [sys.executable, "-B", str(Path(__file__).resolve().parents[1] / "scripts/pulse"), "inspect"]
        for operation in ("incidents", "outbox"):
            output = subprocess.check_output([*cli, operation, "--config", str(self.config_path), "--json"])
            page = json.loads(output)
            self.assertEqual((page["result"], page["provenance"]["basis"]), ("OK", "OBSERVED"))
            self.assertTrue(page["record_refs"])
        with sqlite3.connect(self.state / "pulse.sqlite") as db:
            assessments, probes = db.execute("SELECT assessments, probes FROM evaluations WHERE seq=17").fetchone()
            evidence, = db.execute("SELECT evidence FROM transitions WHERE state='RESOLVED'").fetchone()
            episode_count, = db.execute("SELECT count(*) FROM episodes").fetchone()
        rows = json.loads(assessments)[0]["routes"]
        self.assertEqual([(r["route_id"], r["capability"]) for r in rows],
                         [("reminders-a", "AVAILABLE"), ("reminders-b", "UNKNOWN")])
        missing = next(p for p in json.loads(probes) if p["check_id"] == "service.delivery-b")
        self.assertEqual((missing["outcome"], missing["quality"], missing["evidence_refs"]), ("UNKNOWN", "MISSING", []))
        evidence = json.loads(evidence)
        self.assertEqual((episode_count, evidence["successful_samples"], evidence["window_ms"]), (1, 3, 60000))
        self.assertEqual([int(ref.rsplit(":", 1)[-1]) for ref in evidence["snapshot_refs"]], [18, 19, 30])

    @contextmanager
    def monitor_process(self, *, bootstrap=False):
        root = Path(__file__).resolve().parents[1]
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(root / "src"), str(root / "tests")]))
        argv = [sys.executable, "-B", "-c", START_FOREGROUND, "run", "--config", str(self.config_path)]
        if bootstrap:
            argv.append("--bootstrap")
        with subprocess.Popen(argv, cwd=root, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
            try:
                yield process
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=7)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=3)

    def cycle_from(self, process):
        ready, _, _ = select([process.stdout], [], [], 9)
        self.assertTrue(ready, "Monitor did not report a foreground cycle")
        line = process.stdout.readline()
        self.assertTrue(line, process.stderr.read() if process.poll() is not None else "Monitor closed stdout")
        cycle = json.loads(line)
        self.assertEqual((cycle["off_host_monitoring"], cycle["primary_transport"], cycle["publication"]),
                         ("DISABLED", "FAKE", "PUBLISHED"))
        return cycle

    def test_foreground_process_restart_preserves_incident_and_exactly_one_notice_each(self):
        self.add_service_routes()
        self.config.update(poll_interval_ms=2000, probe_timeout_ms=1000, cycle_deadline_ms=1700)
        self.write(self.config_path, self.config)
        generation = 0

        def publish(*, spine_up=False, route_a_up=False, route_b_up=False):
            nonlocal generation
            generation += 1
            stamp = self.stamp(datetime.now(timezone.utc))
            health = example("spine-health-legacy")
            health["snapshot_ts_utc"] = stamp
            if spine_up:
                health.update(state="UP", is_ready=True, last_successful_cycle_id=f"work-restart-{generation}",
                              last_failure_reason=None)
            # Each publication lands after a completed cycle, so the next poll
            # sees one stable generation of each independent producer file.
            self.write(self.source, health)
            for route, up in (("reminders-a", route_a_up), ("reminders-b", route_b_up)):
                record = self.route_record(route, stamp, generation)
                if not up:
                    record["capability"] = "UNAVAILABLE"
                    record["routes"][0].update(capability="UNAVAILABLE", reason_code="PROVIDER_UNAVAILABLE")
                self.write(self.route_paths[route], record)

        db_path = self.state / "pulse.sqlite"
        publish()
        first_notices = []
        with self.monitor_process(bootstrap=True) as original:
            for _ in range(5):
                cycle = self.cycle_from(original)
                first_notices.extend(cycle["fake_attempts"])
                if first_notices:
                    break
                publish()
            self.assertEqual(first_notices, ["OPEN"])
            self.assertEqual(cycle["health"], "DOWN")
            with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
                original_id, state = db.execute("SELECT episode_id,state FROM episodes").fetchone()
                first_boot, = db.execute("SELECT boot_id FROM evaluations LIMIT 1").fetchone()
            self.assertEqual(state, "OPEN")
        self.assertEqual(original.returncode, 0)

        publish()
        after_restart = []
        with self.monitor_process() as replacement:
            self.assertNotEqual(original.pid, replacement.pid)
            first = self.cycle_from(replacement)
            self.assertEqual((first["sequence"], first["health"], first["fake_attempts"]), (1, "DOWN", []))
            with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
                self.assertEqual(db.execute("SELECT episode_id,state FROM episodes").fetchall(),
                                 [(original_id, "OPEN")])
                second_boot, = db.execute("SELECT boot_id FROM evaluations ORDER BY rowid DESC LIMIT 1").fetchone()
            self.assertNotEqual(first_boot, second_boot)

            for _ in range(5):
                publish(spine_up=True, route_a_up=True)
                cycle = self.cycle_from(replacement)
                after_restart.extend(cycle["fake_attempts"])
                if cycle["service_delivery"] == "PARTIAL":
                    break
            self.assertEqual(cycle["service_delivery"], "PARTIAL")
            self.assertNotIn(cycle["health"], {"UP", "RECOVERING"})
            self.assertEqual(after_restart, [])

            recovery_started = None
            for _ in range(39):
                publish(spine_up=True, route_a_up=True, route_b_up=True)
                cycle = self.cycle_from(replacement)
                after_restart.extend(cycle["fake_attempts"])
                if recovery_started is None and cycle["health"] == "RECOVERING":
                    recovery_started = cycle["sequence"]
                if "RESOLVED" in cycle["fake_attempts"]:
                    break
            self.assertIsNotNone(recovery_started)
            self.assertEqual(after_restart, ["RESOLVED"])
            self.assertEqual((cycle["health"], cycle["service_delivery"]), ("UP", "AVAILABLE"))
            publish(spine_up=True, route_a_up=True, route_b_up=True)
            self.assertEqual(self.cycle_from(replacement)["fake_attempts"], [])
        self.assertEqual(replacement.returncode, 0)

        with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
            self.assertEqual(db.execute("SELECT episode_id,state FROM episodes").fetchall(),
                             [(original_id, "RESOLVED")])
            notices = db.execute("SELECT episode_id,kind,state,attempts FROM notices ORDER BY rowid").fetchall()
            self.assertEqual(notices, [(original_id, "OPEN", "ACCEPTED", 1), (original_id, "RESOLVED", "ACCEPTED", 1)])
            evidence, = db.execute("SELECT evidence FROM transitions WHERE state='RESOLVED'").fetchone()
            evidence = json.loads(evidence)
            self.assertGreaterEqual(evidence["window_ms"], 60000)
            self.assertEqual(evidence["successful_samples"], 3)
            self.assertEqual(evidence["snapshot_refs"][0], f"snapshot:{second_boot}:{recovery_started}")
            self.assertTrue(all(ref.startswith(f"snapshot:{second_boot}:") for ref in evidence["snapshot_refs"]))
        health = inspect_health(load_config(self.config_path))
        self.assertEqual((health["health_state"], health["off_host_monitoring"]), ("UP", "DISABLED"))
        print(json.dumps({"case": "foreground_process_restart", "episode_count": 1, "monitor_boots": 2,
                          "evidence_window_ms": evidence["window_ms"], "successful_samples": 3,
                          "fake_notices": first_notices + after_restart, "final_health": "UP",
                          "off_host_monitoring": "DISABLED"}), flush=True)

    def test_reload_admits_whole_pair_at_boundary_and_restarts_recovery_after_rebinding(self):
        self.add_service_routes()
        clock = PollClock()
        initial_digest = load_config(self.config_path).digest
        new_path = self.source.parent / "replacement-b.json"
        policy_path = self.policy_path.with_name("replacement-policy.json")
        candidate = deepcopy(self.config)
        candidate["route_policy_path"] = str(policy_path)
        candidate["source_bindings"][-1]["source_path"] = str(new_path)
        self.publish_cycle(clock, 1, down=True)
        reports = []
        applied_digest = None

        def report(cycle):
            nonlocal applied_digest
            reports.append(cycle)
            sequence = cycle["sequence"]
            if sequence == 3:
                bad = deepcopy(candidate)
                bad["service_routes"][-1]["stage_sources"]["provider"] = "missing.check"
                self.write(self.config_path, bad)
            elif sequence == 4:
                self.write(self.config_path, candidate)  # policy still absent
            elif sequence == 5:
                self.write(policy_path, json.loads(self.policy_path.read_bytes()))
                applied_digest = load_config(self.config_path).digest
            elif sequence == 6:
                self.write(self.config_path, dict(candidate, state_dir=str(self.state.with_name("replacement-state"))))
            elif sequence == 7:
                self.write(self.config_path, dict(candidate, heartbeat={"enabled": True}))
            elif sequence == 8:
                self.write(self.config_path, candidate)
            self.publish_cycle(clock, sequence + 1, down=sequence == 1, advance=5)
            self.write(new_path, self.route_record("reminders-b", self.stamp(clock.now(timezone.utc) + timedelta(seconds=5)),
                                                   f"new-{sequence + 1}"))

        self.run_on_clock(clock, 21, report)
        self.assertEqual([r["config_reload"]["status"] for r in reports[:9]],
                         ["STARTUP", "UNCHANGED", "UNCHANGED", "REJECTED", "REJECTED",
                          "APPLIED", "REJECTED", "REJECTED", "UNCHANGED"])
        self.assertEqual(reports[3]["config_reload"]["reason_code"], "UNBOUND_OR_OPTIONAL_CHECK")
        self.assertEqual(reports[4]["config_reload"]["reason_code"], "FILE_UNAVAILABLE")
        self.assertEqual(reports[6]["config_reload"]["reason_code"], "RELOAD_STORE_IDENTITY_CHANGED")
        self.assertTrue(all(r["config_digest"] == initial_digest for r in reports[:5]))
        self.assertTrue(all(r["config_digest"] == applied_digest for r in reports[5:]))
        self.assertTrue(all(r["off_host_monitoring"] == "DISABLED" for r in reports))
        self.assertEqual([(r["sequence"], r["fake_attempts"]) for r in reports if r["fake_attempts"]],
                         [(2, ["OPEN"]), (21, ["RESOLVED"])])
        with sqlite3.connect(self.state / "pulse.sqlite") as db:
            old, new = [json.loads(row[0]) for row in db.execute("SELECT probes FROM evaluations WHERE seq IN (5,6) ORDER BY seq")]
            evidence, = db.execute("SELECT evidence FROM transitions WHERE state='RESOLVED'").fetchone()
        for probes, path_id in ((old, "5"), (new, "new-6")):
            route = next(p for p in probes if p["check_id"] == "service.delivery-b")
            self.assertEqual(route["evidence_refs"], [f"assessment:reminders-b:{path_id}"])
        self.assertEqual([int(ref.rsplit(":", 1)[-1]) for ref in json.loads(evidence)["snapshot_refs"]], [9, 10, 21])

    def test_policy_replaced_during_poll_fences_fake_dispatch(self):
        clock = PollClock()
        initial = example("spine-health-legacy")
        initial["snapshot_ts_utc"] = self.stamp(clock.now(timezone.utc))
        self.write(self.source, initial)
        policy = json.loads(self.policy_path.read_bytes())
        initial_digest = load_policy(self.policy_path).digest
        reports = []
        replaced = False

        def command_for(binding):
            nonlocal replaced
            if clock.elapsed == 1 and not replaced:
                policy["routes"][0]["enabled"] = False
                policy["policy_revision"] += 1
                self.write(self.policy_path, policy)
                replaced = True
            return self.fixture_command(binding)

        def report(cycle):
            reports.append(cycle)
            record = example("spine-health-legacy")
            record["snapshot_ts_utc"] = self.stamp(clock.now(timezone.utc) + timedelta(seconds=1))
            self.write(self.source, record)

        self.run_on_clock(clock, 3, report, probes=HostProbes(command_for=command_for))
        self.assertEqual(reports[1]["health"], "DOWN")
        self.assertEqual(reports[1]["policy"], "UNAVAILABLE")
        self.assertEqual(reports[2]["config_reload"]["status"], "APPLIED")
        self.assertEqual([notice for r in reports for notice in r["fake_attempts"]], [])
        with sqlite3.connect(self.state / "pulse.sqlite") as db:
            state, digest = db.execute("SELECT state,policy_digest FROM notices").fetchone()
        self.assertEqual((state, digest), ("CANCELLED", initial_digest))

    def test_foreground_route_file_checks_publisher_scope_and_selects_one_row(self):
        self.add_service_routes()
        config = load_config(self.config_path)
        policy = load_policy(self.policy_path)
        probes = HostProbes(command_for=self.fixture_command)
        self.addCleanup(probes.close)
        clock = PollClock()
        self.publish_cycle(clock, 1)
        path = self.route_paths["reminders-a"]
        record = json.loads(path.read_bytes())

        def check(mutator, expected):
            sample = deepcopy(record)
            mutator(sample)
            self.write(path, sample)
            inputs = probes.collect(config, Event())
            evaluation = evaluate_cycle(config, policy, inputs, now=clock.now(timezone.utc), boot_id=str(uuid.uuid4()),
                                        sequence=1, config_digest=config.digest, observed=True)
            row = next(p for p in evaluation.results if p["check_id"] == "service.delivery-a")
            self.assertEqual(row["reason_code"], expected)
            self.assertEqual(row["source_digest"], "sha256:" + sha256(path.read_bytes()).hexdigest())

        check(lambda r: r.update(capability="UNAVAILABLE"), "QUALIFIED_ROUTE_AVAILABLE")
        check(lambda r: r["provenance"].update(basis="SYNTHETIC", build_id="spec-fixture-v1"),
              "ASSESSMENT_SCOPE_INVALID")
        check(lambda r: r["provenance"].update(build_id="unqualified-publisher"), "ASSESSMENT_SCOPE_INVALID")
        check(lambda r: r.update(host_id="other-host"), "ASSESSMENT_SCOPE_INVALID")
        check(lambda r: r["routes"][0].update(route_id="reminders-b"), "ROUTE_ROW_ABSENT")
        check(lambda r: r["routes"].append(r["routes"][0]), "ROUTE_ROW_AMBIGUOUS")
        check(lambda r: r.update(assessed_at=self.stamp(clock.now(timezone.utc) + timedelta(seconds=1))),
              "SOURCE_TIME_FUTURE")

    def test_hung_config_read_times_out(self):
        with closing(ConfigReload(self.config_path)) as reload, \
                patch("pulse_monitor.config_reload.worker_command", return_value=child("import time; time.sleep(30)")):
            start = monotonic()
            with self.assertRaisesRegex(ConfigError, "CONFIG_READ_TIMEOUT"):
                reload.admit()
            self.assertLess(monotonic() - start, 3)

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
        with patch("pulse_monitor.probes.HostProbes.collect", side_effect=AssertionError("probe started")):
            with self.assertRaisesRegex(ConfigError, "FAKE_PRIMARY_REQUIRED"):
                foreground(self.config_path, bootstrap=True, stop=Event(), report=lambda _: None, cycle_limit=1)
            self.config["heartbeat"]["enabled"] = True
            self.write(self.config_path, self.config)
            with self.assertRaises(ConfigError):
                foreground(self.config_path, bootstrap=True, stop=Event(), report=lambda _: None, cycle_limit=1)
        self.assertFalse(self.state.exists())

    def test_storage_probe_uses_both_admitted_roots_and_preserves_service_capability(self):
        self.add_service_routes()
        binding = {"check_id": "host.storage", "profile_id": "statvfs-1", "source_kind": "INTERNAL", "required": True}
        self.config["source_bindings"].append(binding)
        self.write(self.config_path, self.config)
        available = iter([1024**3, 1024**3 - 1, 256 * 1024**2, 256 * 1024**2 - 1])
        def adapter(source):
            if source["check_id"] == "host.storage":
                argv = command(source)
                self.assertEqual(argv[-2:], [self.config["state_dir"], self.config["artifact_root"]])
                return child("print(" + repr(json.dumps({"available_bytes": next(available)})) + ")")
            return self.fixture_command(source)
        clock = PollClock()
        self.publish_cycle(clock, 1)
        reports = []
        def report(cycle):
            reports.append(cycle)
            self.publish_cycle(clock, cycle["sequence"] + 1, advance=5)
        self.run_on_clock(clock, 4, report, probes=HostProbes(command_for=adapter))
        codes = [next(p["reason_code"] for p in cycle["probes"] if p["check_id"] == "host.storage")
                 for cycle in reports]
        self.assertEqual(codes, ["STORAGE_OK", "STORAGE_LOW", "STORAGE_LOW", "STORAGE_CRITICAL"])
        self.assertEqual(reports[-1]["service_delivery"], "AVAILABLE")
        self.assertEqual(reports[-1]["off_host_monitoring"], "DISABLED")
        from pulse_monitor.probe_worker import storage
        roots = [self.config["state_dir"], self.config["artifact_root"]]
        self.assertGreaterEqual(storage(roots)["available_bytes"], 0)
        self.assertEqual(storage([*roots, self.state / "missing"]), {"reason_code": "STORAGE_UNAVAILABLE"})

    def test_one_service_incident_for_worker_and_delivery_outage(self):
        self.add_service_routes()
        clock = PollClock()
        notices, inspections = [], {}
        sequence = 1

        def publish(n, advance):
            self.publish_cycle(clock, n, advance=advance)
            if n < 18:
                path = self.route_paths["reminders-b"]
                record = json.loads(path.read_bytes())
                record["capability"] = record["routes"][0]["capability"] = "UNAVAILABLE"
                self.write(path, record)

        def adapter(b):
            if b["source_kind"] == "SYSTEMD" and sequence <= 2:
                return child(f"print({PROCESS.replace('ActiveState=active', 'ActiveState=failed')!r}, end='')")
            return self.fixture_command(b)

        def inspect(*args):
            script = Path(__file__).resolve().parents[1] / "scripts/pulse"
            return json.loads(subprocess.check_output(
                [sys.executable, "-B", str(script), "inspect", "incidents", "--config", self.config_path, *args]))

        def report(cycle):
            nonlocal sequence
            notices.extend(cycle["fake_attempts"])
            if sequence in (2, 17, 18, 30):
                ref, = inspect("--json")["record_refs"]
                record = inspect("--show", ref)["record"]
                states = {(c["condition_class"], c["scope_id"]): c["status"] for c in record["conditions"]}
                inspections[sequence] = (ref, record["state"], states["process", "spine.process"],
                                         states["delivery", "reminders-b"], list(notices))
            sequence += 1
            publish(sequence, 5)

        publish(1, 0)
        self.run_on_clock(clock, 31, report, probes=HostProbes(command_for=adapter))
        self.assertEqual(len({item[0] for item in inspections.values()}), 1)
        self.assertEqual(inspections[2][1:], ("OPEN", "FAILING", "FAILING", ["OPEN"]))
        self.assertEqual(inspections[17][1:], ("OPEN", "SATISFACTORY", "FAILING", ["OPEN"]))
        self.assertEqual(inspections[18][1:], ("RECOVERING", "SATISFACTORY", "SATISFACTORY", ["OPEN"]))
        self.assertEqual(inspections[30][1:], ("RESOLVED", "SATISFACTORY", "SATISFACTORY", ["OPEN", "RESOLVED"]))
        self.assertEqual(notices, ["OPEN", "RESOLVED"])
        print(json.dumps({"case": "overlapping_worker_and_route", "episodes": 1,
                          "poll_interval_ms": self.config["poll_interval_ms"],
                          "polls": [{"sequence": n, "incident": row[1], "worker": row[2],
                                     "route_b": row[3], "fake_notices_to_date": row[4]}
                                    for n, row in inspections.items()]}))

    def test_storage_gateway_and_integration_failures_share_one_low_impact_incident(self):
        self.add_service_routes()
        clock = PollClock()
        stamp = self.stamp(clock.now(timezone.utc))
        path = self.source.parent / "agenda-result.json"
        self.config["source_bindings"].extend([
            {"check_id": "host.storage", "profile_id": "statvfs-1", "source_kind": "INTERNAL", "required": True},
            {"check_id": "gateway.process", "profile_id": "systemd-show-1", "source_kind": "SYSTEMD",
             "unit_name": "openclaw-gateway.service", "required": True},
            {"check_id": "integration.daily-agenda", "profile_id": "integration-result-v1", "source_kind": "FILE",
             "source_path": str(path), "expected_at": stamp, "grace_seconds": 5, "required": True}])
        self.write(self.config_path, self.config)
        result = example("integration-result")
        result["provenance"].update(component="producer", build_id="integration-result-v1", basis="OBSERVED")
        result.update(expected_at=stamp, completed_at=stamp, created_at=stamp)
        self.write(path, result)
        self.publish_cycle(clock, 1)
        def adapter(b):
            if b["check_id"] == "host.storage":
                return child("print(" + repr('{"available_bytes": 1000}') + ")")
            if b["check_id"] == "gateway.process":
                self.assertEqual(command(b)[-1], "openclaw-gateway.service")
                return child(f"print({PROCESS.replace('ActiveState=active', 'ActiveState=failed')!r}, end='')")
            return self.fixture_command(b)
        reports = []
        def report(cycle):
            reports.append(cycle)
            self.publish_cycle(clock, cycle["sequence"] + 1, advance=5)
        self.run_on_clock(clock, 4, report, probes=HostProbes(command_for=adapter))
        args = [sys.executable, "-B", str(Path(__file__).resolve().parents[1] / "scripts/pulse"),
                "inspect", "incidents", "--config", self.config_path]
        ref, = json.loads(subprocess.check_output(args))["record_refs"]
        row = json.loads(subprocess.check_output([*args, "--show", ref]))["record"]
        failures = {c["condition_class"]: c["reason_code"] for c in row["conditions"] if c["status"] == "FAILING"}
        self.assertEqual(failures, {"gateway": "PROCESS_INACTIVE", "storage": "STORAGE_CRITICAL",
                                    "integration": "INTEGRATION_FAILURE"})
        self.assertEqual(row["severity"], "LOW")
        self.assertEqual((reports[-1]["liveness"], reports[-1]["service_delivery"]), ("ALIVE", "AVAILABLE"))
        self.assertEqual([n for r in reports for n in r["fake_attempts"]], ["OPEN"])

    def test_tcp_gateway_connection_is_scoped_to_loopback_and_sends_no_payload(self):
        from pulse_monitor.probe_worker import loopback_connect
        from types import SimpleNamespace
        for name, outcome in (("gateway.ready", "UNKNOWN"), ("gateway.reachable", "PASS")):
            b = {"check_id": name, "profile_id": "tcp-reachability-1", "endpoint": "tcp://localhost:9876"}
            self.assertEqual(command(b)[-2:], ["loopback-connect", "9876"])
            with patch("socket.socket") as socket_factory:
                sock = socket_factory.return_value.__enter__.return_value
                result = loopback_connect("9876")
                sock.connect.assert_called_once_with(("127.0.0.1", 9876))
                sock.send.assert_not_called()
                sock.sendall.assert_not_called()
            probe = SimpleNamespace(binding=b, output=json.dumps(result).encode())
            self.assertEqual(HostProbes()._result(probe, 0, 0).outcome, outcome)
        with patch("socket.socket") as socket_factory:
            socket_factory.return_value.__enter__.return_value.connect.side_effect = ConnectionRefusedError()
            probe.output = json.dumps(loopback_connect("9876")).encode()
        self.assertEqual(HostProbes()._result(probe, 0, 0).reason_code, "GATEWAY_UNREACHABLE")


if __name__ == "__main__":
    unittest.main()
