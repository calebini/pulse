"""Run standalone Monitor with heartbeats disabled and an explicitly selected primary transport."""
import argparse
from contextlib import ExitStack, closing, contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import signal
import sqlite3
import sys
from threading import Event, current_thread, main_thread
from time import monotonic
import uuid

from . import artifacts, inspection
from .config import (ConfigError, LIVE_OPENCLAW_PROFILE, LOCAL_OPENCLAW_PROFILE, admit_primary_profile, load_config,
                     load_fake_policy, load_policy, read_json_file, validate_contract)
from .config_reload import ConfigReload
from .delivery import FakePrimaryTransport
from .openclaw import LiveOpenClawTransport, LocalOpenClawTransport
from .engine import Engine
from .evaluation import evaluate_cycle, ObservationClock
from .probes import HostProbes
from .retention import Retention


def _frames(path, config):
    frames = read_json_file(path, max_bytes=8 * 1024 * 1024, private=True)
    if not isinstance(frames, list) or not 1 <= len(frames) <= 1024:
        raise ConfigError("INVALID_REPLAY_LENGTH")
    admitted = []
    checks = {binding["check_id"] for binding in config["source_bindings"]}
    for frame in frames:
        if not isinstance(frame, dict) or set(frame) != {"at", "offset_ms", "observations"}:
            raise ConfigError("INVALID_REPLAY_FRAME")
        at, offset, obs = frame["at"], frame["offset_ms"], frame["observations"]
        if (not isinstance(at, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z", at) or type(offset) is not int
                or not 0 <= offset <= 2**53 or not isinstance(obs, dict) or obs.keys() - checks):
            raise ConfigError("INVALID_REPLAY_FRAME")
        try:
            moment = datetime.fromisoformat(at[:-1] + "+00:00")
        except (ValueError, OverflowError) as exc:
            raise ConfigError("INVALID_REPLAY_CLOCK") from exc
        if admitted and offset <= admitted[-1][1]:
            raise ConfigError("REPLAY_TIME_REGRESSION")
        admitted.append((moment, offset, obs))
    return admitted


def _policy(config):
    try:
        return load_fake_policy(config["route_policy_path"])
    except ConfigError as exc:
        if str(exc) == "FAKE_PRIMARY_REQUIRED":
            raise ConfigError("UNSUPPORTED_REPLAY_TRANSPORT") from exc
        raise


def reconcile(engine, config):
    for item in engine.pending_publications():
        try:
            artifacts.publish(config, item)
        except (OSError, ConfigError):
            return "UNAVAILABLE"
        snapshot = item["snapshot"]
        engine.mark_published(snapshot["boot_id"], snapshot["evaluation_sequence"])
    return "PUBLISHED"


def _commit_cycle(engine, config, policy, observations, *, boot, clock, moment, offset,
                  observed=False, missed_cycles=0, config_rejected=False):
    evaluation = evaluate_cycle(config, policy, observations, now=moment, boot_id=boot,
                                sequence=engine.next_sequence(boot), config_digest=config.digest,
                                clock=clock, offset_ms=offset, observed=observed, missed_cycles=missed_cycles,
                                config_rejected=config_rejected)
    incident = engine.observe(config=config, policy=policy, snapshot=evaluation.snapshot,
                              assessments=evaluation.assessments, probes=evaluation.results,
                              progress=evaluation.progress, required_sources=evaluation.required_sources,
                              binding_digest=evaluation.binding_digest, now=moment, monotonic=offset / 1000,
                              boot_id=boot)
    return evaluation, incident, reconcile(engine, config)


def replay(config_path, input_path, *, bootstrap=False, transport=None):
    config = load_config(config_path)
    _policy(config)
    frames = _frames(input_path, config)
    boot = str(uuid.uuid4())
    clock = ObservationClock()
    transport = FakePrimaryTransport() if transport is None else transport
    with artifacts.writer(config, bootstrap=bootstrap) as db, Engine(db, initialize=bootstrap) as engine:
        reconcile(engine, config)
        retention = Retention(engine)
        for moment, offset, observations in frames:
            policy = _policy(config)
            ev, _, publication = _commit_cycle(engine, config, policy, observations, boot=boot,
                                                clock=clock, moment=moment, offset=offset)
            if "CLOCK_UNTRUSTED" not in ev.snapshot["reason_codes"]:
                engine.dispatch(policy=_policy(config), now=moment, transport=transport,
                                max_attempts=config["max_attempts"])
            maintenance = retention.run(config, ev.snapshot, publication, policy.digest)
        incidents = engine.incidents()
        return {"cycles": len(frames), "basis": "SYNTHETIC", "off_host_monitoring": "DISABLED",
                "publication": publication, "retention": maintenance, "primary_transport": "FAKE", "fake_attempts": [claim.kind for claim in transport.calls],
                "incidents": [{"episode_id": i["episode_id"], "revision": i["revision"], "state": i["state"]}
                              for i in incidents]}


@contextmanager
def _stop_on_signals():
    stop = Event()
    signals = (signal.SIGINT, signal.SIGTERM)
    previous = {sig: signal.signal(sig, lambda *_: stop.set()) for sig in signals}
    try:
        yield stop
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def foreground(config_path, *, bootstrap, stop, report, cycle_limit=None, probes=None, transport=None):
    probes = HostProbes() if probes is None else probes
    transport = FakePrimaryTransport() if transport is None else transport
    boot = str(uuid.uuid4())
    clock = ObservationClock(allow_initial_sync=False)
    gateway_sender = isinstance(transport, (LocalOpenClawTransport, LiveOpenClawTransport))
    live = isinstance(transport, LiveOpenClawTransport)
    reloader = ConfigReload(config_path, transport.profile)
    with ExitStack() as stack:
        stack.enter_context(closing(reloader))
        stack.enter_context(closing(probes))
        config, policy = reloader.admit()
        db = stack.enter_context(artifacts.writer(config, bootstrap=bootstrap, mode="foreground"))
        engine = stack.enter_context(Engine(db, initialize=bootstrap, primary_profile=transport.profile))
        retention = Retention(engine)
        cycles = missed = 0
        publication = reconcile(engine, config)
        start = scheduled = monotonic()
        while cycle_limit is None or cycles < cycle_limit:
            if stop.wait(max(0, scheduled - monotonic())):
                break
            cycle_started = monotonic()
            config_reload = {"status": "STARTUP"}
            if cycles:
                try:
                    candidate, candidate_policy = reloader.admit(config)
                    changed = (candidate.digest, candidate_policy.digest) != (config.digest, policy.digest)
                    if changed:
                        clock.activate_bindings(config["source_bindings"], candidate["source_bindings"])
                        config, policy = candidate, candidate_policy
                    config_reload = {"status": "APPLIED" if changed else "UNCHANGED"}
                except ConfigError as exc:
                    config_reload = {"status": "REJECTED", "reason_code": str(exc)}
            observations = probes.collect(config, stop, elapsed_before_probes=monotonic() - cycle_started)
            if observations is None:
                break
            moment, sampled_at = datetime.now(timezone.utc), monotonic()
            offset = round((sampled_at - start) * 1000)
            ev, incident, publication = _commit_cycle(
                engine, config, policy, observations, boot=boot, clock=clock, moment=moment,
                offset=offset, observed=True, missed_cycles=missed,
                config_rejected=config_reload["status"] == "REJECTED")
            policy_status = "ADMITTED"

            def authorize():
                nonlocal policy_status
                try:
                    reloader.check_dispatch(config, policy)
                except ConfigError:
                    policy_status = "UNAVAILABLE"
                    return None
                dispatch_time = datetime.now(timezone.utc)
                drift = (dispatch_time - moment).total_seconds() - (monotonic() - sampled_at)
                if dispatch_time < moment or abs(drift) > 2:
                    return None
                return dispatch_time

            interval = config["poll_interval_ms"] / 1000
            cycle_deadline = scheduled + config["cycle_deadline_ms"] / 1000
            dispatch_count = 0
            if not stop.is_set() and "CLOCK_UNTRUSTED" not in ev.snapshot["reason_codes"]:
                dispatch_count = engine.dispatch(policy=policy, now=moment, transport=transport,
                                                 max_attempts=config["max_attempts"], stopping=stop.is_set,
                                                 authorize=authorize, policy_path=config["route_policy_path"],
                                                 wait_seconds=max(0, cycle_deadline - monotonic()) if gateway_sender else None)
            elif gateway_sender:
                engine.finish_send(policy=policy, now=moment, max_attempts=config["max_attempts"], timeout=0)
            maintenance = retention.run(config, ev.snapshot, publication, policy.digest)
            report({"sequence": ev.snapshot["evaluation_sequence"], "basis": "OBSERVED",
                    "health": incident["operational"] if incident else ev.snapshot["operational"],
                    "liveness": ev.snapshot["liveness"], "readiness": ev.snapshot["readiness"],
                    "service_delivery": ev.snapshot["service_delivery"], "missed_cycles": missed,
                    "config_digest": config.digest, "config_reload": config_reload,
                    "off_host_monitoring": "DISABLED", "primary_transport": transport.label,
                    "publication": publication, "policy": policy_status, "retention": maintenance,
                    **({"trial_attempts" if live else "local_test_attempts": dispatch_count} if gateway_sender else
                       {"fake_attempts": [claim.kind for claim in transport.calls]}),
                    "probes": [{k: p[k] for k in ("check_id", "outcome", "reason_code", "quality", "duration_ms")}
                               for p in ev.results]})
            if not gateway_sender:
                transport.calls.clear()
            cycles += 1
            scheduled += interval
            now = monotonic()
            missed = int((now - scheduled) // interval) + 1 if now >= scheduled else 0
            scheduled += missed * interval
        engine.finish_send(policy=policy, now=datetime.now(timezone.utc), max_attempts=config["max_attempts"])
        return 3 if publication == "UNAVAILABLE" else 0


def _inspection(config, operation, *, record=None, error=None):
    ref = "inspection:" + str(uuid.uuid4())
    result = {"contract": "pulse.inspection-result", "version": "2.0.0", "id": ref, "correlation_id": ref,
              "created_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
              "operation": operation, "provenance": {"component": "monitor", "build_id": "standalone-monitor-replay-v1",
              "config_digest": config.digest, "basis": "SYNTHETIC"}, "result": "UNAVAILABLE" if error else "OK",
              "reason_code": error or "CONFIG_VALID", "record_refs": []}
    if record:
        health = record["health"]
        result["provenance"] = health["provenance"]
        reason = ("LAST_SYNTHETIC_EVALUATION" if health["provenance"]["basis"] == "SYNTHETIC"
                  else "LAST_OBSERVED_EVALUATION")
        result.update(health_state=health["operational"], off_host_monitoring="DISABLED",
                      reason_code=reason, record_refs=[health["id"]],
                      correlation_id=health["correlation_id"])
    if error == "INSPECTION_TIMEOUT":
        result["result"] = "TIMEOUT"
    if error == "UNSUPPORTED_STATE_VERSION":
        result["result"] = "INCOMPATIBLE"
    validate_contract(result, "inspection-result")
    return result


def inspect_health(config):
    try:
        record = artifacts.latest(config)
        if (record["host_id"] != config["host_id"]
                or record["health"]["service_id"] != config["service_routes"][0]["service_id"]
                or record["provenance"]["config_digest"] != config.digest):
            raise ConfigError("ARCHIVE_IDENTITY_MISMATCH")
    except (OSError, ConfigError, sqlite3.Error, json.JSONDecodeError) as exc:
        return _inspection(config, "health", error=str(exc) if isinstance(exc, ConfigError) else "ARCHIVE_UNAVAILABLE")
    return _inspection(config, "health", record=record)


@contextmanager
def _inspection_deadline():
    # CLI inspection owns its process timer. Bound filesystem waits as well as SQL.
    def expired(*_):
        raise ConfigError("INSPECTION_TIMEOUT")

    if current_thread() is not main_thread() or signal.getitimer(signal.ITIMER_REAL)[0]:
        yield
        return
    previous = signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, 5)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def inspect_command(args):
    deadline = monotonic() + 5
    config = load_config(args.config)
    operation = args.command_action
    if operation == "health":
        return inspect_health(config)
    result = _inspection(config, operation)
    try:
        page = inspection.records(config, operation, cursor=args.cursor, limit=args.limit,
                                  ref=args.show, deadline=deadline)
        if monotonic() >= deadline:
            raise ConfigError("INSPECTION_TIMEOUT")
        if args.show is not None:
            return page
        result.update(page)
    except (ConfigError, OSError, ValueError, sqlite3.Error) as exc:
        reason = str(exc) if isinstance(exc, ConfigError) else "STORE_UNAVAILABLE"
        status = {"INSPECTION_TIMEOUT": "TIMEOUT", "UNSUPPORTED_STATE_VERSION": "INCOMPATIBLE",
                  "UNSUPPORTED_RECORD_VERSION": "INCOMPATIBLE", "INVALID_RECORD_REF": "INVALID", "UNKNOWN_RECORD_REF": "INVALID",
                  "INVALID_OR_STALE_CURSOR": "INVALID", "INVALID_PAGE": "INVALID"}
        result.update(result=status.get(reason, "UNAVAILABLE"), reason_code=reason)
    validate_contract(result, "inspection-result")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(prog="pulse", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("replay", help="process synthetic evidence with the local fake primary")
    run.add_argument("--config", required=True, type=Path)
    run.add_argument("--input", required=True, type=Path)
    run.add_argument("--bootstrap", action="store_true", help="initialize a brand new private replay store")
    poll = commands.add_parser("run", help="poll the host in the foreground (default primary is fake)")
    poll.add_argument("--config", required=True, type=Path)
    poll.add_argument("--bootstrap", action="store_true", help="initialize a brand new private foreground store")
    sender = poll.add_mutually_exclusive_group()
    sender.add_argument("--openclaw-trial", action="store_true", help="use the approved cortext1 WhatsApp trial route")
    sender.add_argument("--openclaw-local-test", action="store_true",
                      help="use the checkout's offline gateway-send fixture and local-test policy")
    poll.add_argument("--cycles", type=int, help="stop after this many completed cycles")
    overdue = commands.add_parser("overdue", help="watch both Spine WhatsApp routes for two-minute overdue reminders")
    overdue.add_argument("--config", required=True, type=Path, help="existing heartbeat-disabled Monitor configuration")
    overdue.add_argument("--policy", required=True, type=Path, help="dedicated overdue-caleb-loop alert policy")
    overdue.add_argument("--ledger", type=Path, default=Path("/var/lib/prod-spine/spine.sqlite"))
    overdue.add_argument("--worker-down", action="store_true", help="also alert on two minutes of confirmed worker downtime")
    overdue.add_argument("--live", action="store_true", help="enable the qualified caleb-loop sender (default is fake)")
    overdue.add_argument("--cycles", type=int)
    demo = commands.add_parser("demo", help="create and run the two-route synthetic outage scenario")
    demo.add_argument("directory", type=Path)
    validate = commands.add_parser("config").add_subparsers(dest="command_action", required=True).add_parser("validate")
    validate.add_argument("--file", required=True, type=Path)
    validation = validate.add_mutually_exclusive_group()
    validation.add_argument("--openclaw-trial", action="store_true", help="validate the cortext1 trial policy offline")
    validation.add_argument("--openclaw-local-test", action="store_true", help="validate a local-test policy")
    inspections = commands.add_parser("inspect").add_subparsers(dest="command_action", required=True)
    for operation in ("health", "incidents", "outbox"):
        inspect = inspections.add_parser(operation)
        inspect.add_argument("--config", required=True, type=Path)
        inspect.add_argument("--json", action="store_true", help="emit JSON (default)")
        if operation != "health":
            selection = inspect.add_mutually_exclusive_group()
            selection.add_argument("--cursor", help="continue a page of record references")
            selection.add_argument("--show", help="resolve one reference to its redacted operator view")
            inspect.add_argument("--limit", type=int, default=100, help="records per page, 1 to 100")
    args = parser.parse_args(argv)
    try:
        if args.command == "overdue":
            from .overdue import run as run_overdue
            with _stop_on_signals() as stop:
                return run_overdue(args, stop)
        if args.command == "demo":
            from .demo import prepare
            cfg, frames = prepare(args.directory)
            result = replay(cfg, frames, bootstrap=True)
        elif args.command == "replay":
            result = replay(args.config, args.input, bootstrap=args.bootstrap)
        elif args.command == "run":
            if args.cycles is not None and args.cycles < 1:
                raise ConfigError("INVALID_CYCLE_LIMIT")
            transport = None
            if args.openclaw_trial:
                transport = LiveOpenClawTransport()
            elif args.openclaw_local_test:
                transport = LocalOpenClawTransport()
            with _stop_on_signals() as stop:
                return foreground(args.config, bootstrap=args.bootstrap, stop=stop, cycle_limit=args.cycles,
                                  transport=transport,
                                  report=lambda cycle: print(json.dumps(cycle), flush=True))
        elif args.command == "inspect":
            with _inspection_deadline():
                result = inspect_command(args)
        else:
            config = load_config(args.file)
            if args.openclaw_trial:
                admit_primary_profile(load_policy(config["route_policy_path"]), LIVE_OPENCLAW_PROFILE)
            elif args.openclaw_local_test:
                admit_primary_profile(load_policy(config["route_policy_path"]), LOCAL_OPENCLAW_PROFILE)
            else:
                _policy(config)
            result = _inspection(config, "config-validate")
    except ConfigError as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        if str(exc) == "INSPECTION_TIMEOUT":
            return 5
        if str(exc) == "WRITER_ALREADY_ACTIVE":
            return 4
        return 3 if str(exc) in {"STORE_MISSING", "STORE_EMPTY", "STORE_IDENTITY_MISMATCH", "UNSAFE_STORE_FILE"} else 2
    except ValueError as exc:
        code = "INCOMPATIBLE" if str(exc) in {"UNSUPPORTED_STATE_VERSION", "UNRECOGNIZED_STATE",
                                               "TRIAL_STORE_PROFILE_MISMATCH"} else "INVALID_EVALUATION"
        print(json.dumps({"error": code}), file=sys.stderr)
        return 4 if code == "INCOMPATIBLE" else 2
    except (OSError, sqlite3.Error, RuntimeError) as exc:
        print(json.dumps({"error": "STORE_UNAVAILABLE", "cause": type(exc).__name__}), file=sys.stderr)
        return 3
    print(json.dumps(result, indent=2))
    if result.get("result") in {"INVALID", "INCOMPATIBLE", "TIMEOUT"}:
        return {"INVALID": 2, "INCOMPATIBLE": 4, "TIMEOUT": 5}[result["result"]]
    return 3 if "UNAVAILABLE" in (result.get("result"), result.get("publication")) else 0
