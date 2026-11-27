"""Collect one bounded cycle of configured, read-only foreground observations."""
from collections import deque
from dataclasses import dataclass, field
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from selectors import DefaultSelector, EVENT_READ
import signal
import subprocess
import sys
from time import monotonic

from .config import ConfigError, SPINE_WORKER_UNITS, _decode
from .evaluation import HostObservation


FILE_PROFILES = {"spine-tickerd-legacy-1", "service-route-assessment-v1", "integration-result-v1"}
PROCESS_PROFILE = "systemd-show-1"
CLOCK_PROFILE = "kernel-clock-1"
OUTPUT_LIMIT = 65536
SYSTEMD_FIELDS = {"ActiveState", "SubState", "Result", "NRestarts", "InvocationID"}
ENV = {"LANG": "C", "LC_ALL": "C", "PATH": "/usr/bin:/bin"}
WORKER = Path(__file__).with_name("probe_worker.py").resolve()


def worker_command(kind, path=None):
    command = [sys.executable, "-B", "-I", str(WORKER), kind]
    return command if path is None else command + [str(path)]


def command(binding):
    profile = binding["profile_id"]
    if profile in FILE_PROFILES:
        return worker_command("source-file", binding["source_path"])
    if profile == "statvfs-1":
        return worker_command("storage", binding["state_dir"]) + [binding["artifact_root"]]
    if profile == CLOCK_PROFILE:
        return worker_command("kernel-clock")
    if profile == "tcp-reachability-1":
        return worker_command("loopback-connect", binding["endpoint"].rsplit(":", 1)[1])
    if profile == PROCESS_PROFILE and (binding["unit_name"] in SPINE_WORKER_UNITS
                                       or binding["unit_name"] == "openclaw-gateway.service"):
        return ["/usr/bin/systemctl", "show", "--no-pager",
                "--property=ActiveState,SubState,Result,NRestarts,InvocationID", "--",
                binding["unit_name"]]
    return None


@dataclass
class _Probe:
    binding: dict
    process: subprocess.Popen
    started: float
    deadline: float
    output: bytearray = field(default_factory=bytearray)
    eof: bool = False


class HostProbes:
    def __init__(self, *, command_for=command):
        self.command_for = command_for
        self.rotation = 0
        self.restarts = {}
        self.retired = []

    def _systemd(self, check, output, now):
        values = {}
        for line in output.decode("ascii").splitlines():
            key, separator, value = line.partition("=")
            if not separator or key not in SYSTEMD_FIELDS or key in values:
                raise ValueError("invalid property")
            values[key] = value
        if (values.keys() != SYSTEMD_FIELDS
                or not re.fullmatch(r"[0-9]{1,10}", values["NRestarts"])
                or not re.fullmatch(r"(?:[0-9a-f]{32})?", values["InvocationID"])
                or not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", values["SubState"])
                or not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", values["Result"])):
            raise ValueError("invalid properties")
        active, sub = values["ActiveState"], values["SubState"]
        if active in {"inactive", "failed"}:
            return HostObservation("PROCESS_INACTIVE", outcome="FAIL", quality="FRESH", liveness="DEAD")
        if active == "activating" and sub.startswith("auto-restart"):
            return HostObservation("PROCESS_RESTARTING", outcome="FAIL", quality="FRESH")
        if active not in {"active", "reloading", "refreshing"} or sub != "running":
            return HostObservation("PROCESS_STATE_UNCONFIRMED")
        invocation = values["InvocationID"]
        count = int(values["NRestarts"])
        if not invocation or invocation == "0" * 32:
            return HostObservation("PROCESS_INVOCATION_UNAVAILABLE")
        previous, samples = self.restarts.setdefault(check, (invocation, deque()))
        if previous != invocation or (samples and count < samples[-1][1]):
            samples.clear()
        self.restarts[check] = invocation, samples
        # Discard counter readings outside the window. One reading establishes
        # a baseline and cannot on its own claim any recent restart.
        while samples and samples[0][0] < now - 300:
            samples.popleft()
        samples.append((now, count))
        if count - samples[0][1] >= 3:
            return HostObservation("RESTART_STORM", outcome="FAIL", quality="FRESH", liveness="ALIVE")
        return HostObservation("PROCESS_RUNNING", outcome="PASS", quality="FRESH", liveness="ALIVE")

    def _result(self, probe, now, code):
        profile = probe.binding["profile_id"]
        if profile in FILE_PROFILES:
            try:
                if code == 0:
                    return HostObservation("SOURCE_READ", record=_decode(probe.output),
                                           digest="sha256:" + sha256(probe.output).hexdigest())
                if code == 2:
                    error = json.loads(probe.output)
                    return HostObservation(error["reason_code"], quality=error["quality"])
            except ConfigError as exc:
                return HostObservation(str(exc))
            except (KeyError, ValueError, TypeError, RecursionError):
                return HostObservation("PROBE_OUTPUT_INVALID")
        if code != 0:
            return HostObservation("PROBE_UNAVAILABLE")
        try:
            if profile == PROCESS_PROFILE:
                return self._systemd(probe.binding["check_id"], probe.output, now)
            result = json.loads(probe.output)
            if profile == "tcp-reachability-1":
                if result == {"reachable": True}:
                    if probe.binding["check_id"] == "gateway.ready":
                        return HostObservation("GATEWAY_SEMANTICS_UNOBSERVED", quality="FRESH")
                    return HostObservation("GATEWAY_REACHABLE", outcome="PASS", quality="FRESH")
                if result == {"reachable": False}:
                    return HostObservation("GATEWAY_UNREACHABLE", outcome="FAIL", quality="FRESH")
                return HostObservation("GATEWAY_PROBE_UNAVAILABLE")
            if profile == "statvfs-1":
                free = result.get("available_bytes")
                if type(free) is not int or free < 0:
                    return HostObservation("STORAGE_UNAVAILABLE")
                if free < 256 * 1024**2:
                    return HostObservation("STORAGE_CRITICAL", outcome="FAIL", quality="FRESH")
                if free < 1024**3:
                    return HostObservation("STORAGE_LOW", outcome="FAIL", quality="FRESH")
                return HostObservation("STORAGE_OK", outcome="PASS", quality="FRESH")
            if result.get("outcome") == "PASS" and profile == CLOCK_PROFILE:
                return HostObservation("KERNEL_CLOCK_SYNCHRONIZED", outcome="PASS", quality="FRESH")
            return HostObservation(result["reason_code"], quality=result.get("quality", "INVALID"))
        except (KeyError, ValueError, TypeError, RecursionError):
            return HostObservation("PROBE_OUTPUT_INVALID")

    def collect(self, config, stop, *, elapsed_before_probes=0):
        """Return one result per binding, or None if stopping an incomplete cycle."""
        cycle_started = monotonic()
        cycle_deadline = cycle_started + min(4000, config["cycle_deadline_ms"]) / 1000 - elapsed_before_probes
        probe_seconds = min(2000, config["probe_timeout_ms"]) / 1000
        bindings = list(config["source_bindings"])
        start = self.rotation % len(bindings) if bindings else 0
        self.rotation += 1
        pending = deque(bindings[start:] + bindings[:start])
        results = {}
        running = {}
        with DefaultSelector() as events:
            def finish(probe, sample, *, cancel=False):
                if not probe.eof:
                    events.unregister(probe.process.stdout)
                probe.process.stdout.close()
                running.pop(probe.process.pid)
                if cancel:
                    _kill_group(probe.process)
                    self.retired.append(probe.process)
                sample.duration_ms = min(4000, max(0, round((monotonic() - probe.started) * 1000)))
                results[probe.binding["check_id"]] = sample

            try:
                while (pending or running) and not stop.is_set():
                    self._reap()
                    while pending and len(running) + len(self.retired) < 4 and not stop.is_set():
                        binding = pending.popleft()
                        started = monotonic()
                        if started >= cycle_deadline:
                            results[binding["check_id"]] = HostObservation("CYCLE_DEADLINE", outcome="TIMEOUT")
                            continue
                        source = binding
                        if binding["profile_id"] == "statvfs-1":
                            source = dict(binding, state_dir=config["state_dir"], artifact_root=config["artifact_root"])
                        argv = self.command_for(source)
                        if argv is None:
                            results[binding["check_id"]] = HostObservation("PROBE_PROFILE_DEFERRED",
                                                                          quality="INCOMPATIBLE")
                            continue
                        try:
                            process = subprocess.Popen(argv, env=ENV, stdin=subprocess.DEVNULL,
                                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                                       start_new_session=True)
                        except OSError:
                            results[binding["check_id"]] = HostObservation("PROBE_UNAVAILABLE")
                            continue
                        probe = _Probe(binding, process, started, min(started + probe_seconds, cycle_deadline))
                        running[process.pid] = probe
                        os.set_blocking(process.stdout.fileno(), False)
                        events.register(process.stdout, EVENT_READ, probe)
                    if monotonic() >= cycle_deadline:
                        for binding in pending:
                            results[binding["check_id"]] = HostObservation("CYCLE_DEADLINE", outcome="TIMEOUT")
                        pending.clear()
                    for probe in tuple(running.values()):
                        now = monotonic()
                        if now >= probe.deadline:
                            reason = "CYCLE_DEADLINE" if probe.deadline == cycle_deadline else "PROBE_TIMEOUT"
                            finish(probe, HostObservation(reason, outcome="TIMEOUT"), cancel=True)
                        elif probe.eof and (code := probe.process.poll()) is not None:
                            finish(probe, self._result(probe, now, code))
                    if pending and len(running) + len(self.retired) < 4:
                        continue
                    if not running:
                        if pending:
                            stop.wait(min(0.05, max(0, cycle_deadline - monotonic())))
                        continue
                    wait = min(p.deadline for p in running.values()) - monotonic()
                    for key, _ in events.select(min(0.05, max(0, wait))):
                        probe = key.data
                        try:
                            block = os.read(key.fd, min(8192, OUTPUT_LIMIT + 1 - len(probe.output)))
                        except BlockingIOError:
                            continue
                        if not block:
                            events.unregister(key.fileobj)
                            probe.eof = True
                        else:
                            probe.output.extend(block)
                            if len(probe.output) > OUTPUT_LIMIT:
                                finish(probe, HostObservation("PROBE_OUTPUT_TOO_LARGE"), cancel=True)
            finally:
                for probe in running.values():
                    _kill_group(probe.process)
                    probe.process.stdout.close()
                    self.retired.append(probe.process)
                # SIGKILL is asynchronous. A bounded reap keeps a wedged kernel
                # read from blocking the sampling loop or shutdown.
                self._reap()
        return None if stop.is_set() else results

    def close(self):
        deadline = monotonic() + 0.05
        for child in self.retired:
            try:
                child.wait(timeout=max(0, deadline - monotonic()))
            except subprocess.TimeoutExpired:
                pass
        self._reap()

    def _reap(self):
        self.retired = [child for child in self.retired if child.poll() is None]


def _kill_group(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
