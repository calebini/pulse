"""Classify standalone observations without opening any source locators."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json

from .config import ConfigError, SPINE_WORKER_UNITS, validate_contract


SEMANTIC = "spine-tickerd-legacy-1"
ASSESSMENT = "service-route-assessment-v1"
INTEGRATION = "integration-result-v1"
NATIVE = {"systemd-show-1": "SYSTEMD", "tcp-reachability-1": "TCP", "kernel-clock-1": "KERNEL",
          "statvfs-1": "INTERNAL"}
STAGES = ("scheduling", "dispatch", "provider")
SOURCE_MAX_AGE_MS = 30_000
ASSESSMENT_PUBLISHERS = {"SYNTHETIC": "spec-fixture-v1", "OBSERVED": "service-route-assessment-v1"}


@dataclass
class Evaluation:
    results: list[dict]
    snapshot: dict
    assessments: list[dict]
    progress: dict[str, tuple[str, str]]
    required_sources: tuple[str, ...]
    binding_digest: str


@dataclass
class HostObservation:
    """An internal adapter result, distinct from caller-supplied replay evidence."""

    reason_code: str
    outcome: str = "UNKNOWN"
    quality: str = "INVALID"
    liveness: str | None = None
    duration_ms: int = 0
    record: object = None
    digest: str | None = None


@dataclass
class ObservationClock:
    """Wall and monotonic continuity with source re-baselines after lost trust."""

    allow_initial_sync: bool = True
    trusted: bool = False
    _had_trust: bool = False
    _previous: tuple[datetime, int] | None = None
    _baseline: tuple[datetime, int] | None = None
    _source_baselines: dict[str, datetime | None] = field(default_factory=dict)

    def activate_bindings(self, previous, current):
        bindings = {b["check_id"]: b for b in current}
        for binding in previous:
            check = binding["check_id"]
            if binding != bindings.get(check):
                self._source_baselines.pop(check, None)

    def observe(self, now, offset_ms, synchronized, poll_ms):
        if type(offset_ms) is not int or offset_ms < 0:
            raise ValueError("a cycle clock requires a nonnegative integer offset_ms")
        point = now, offset_ms
        previous = self._previous
        self._previous = point
        if previous is None:
            # The first qualified synthetic MC01 may represent a pre-stabilized clock.
            self.trusted = synchronized and self.allow_initial_sync
            self._baseline = point if synchronized else None
        elif not synchronized or offset_ms <= previous[1] or any(
            abs((now - prior[0]).total_seconds() * 1000 - (offset_ms - prior[1])) > 2000
            for prior in (previous, self._baseline) if prior is not None
        ):
            self.trusted = False
            self._baseline = None
        elif self._baseline is None:
            self._baseline = point
        elif offset_ms - self._baseline[1] >= poll_ms:
            self.trusted = True
        self._had_trust |= self.trusted
        return self.trusted

    def source_usable(self, check, probe, now):
        if probe["reason_code"] == "SOURCE_TIME_FUTURE" or ((self.allow_initial_sync or self._had_trust) and not self.trusted):
            self._source_baselines[check] = None
            return False
        if not self.trusted:
            return False
        if check not in self._source_baselines:
            return True
        if probe["quality"] != "FRESH" or "source_time" not in probe:
            self._source_baselines[check] = None
            return False
        moment = _parse(probe["source_time"])
        prior = self._source_baselines[check]
        if moment > now:
            self._source_baselines[check] = None
        elif prior is None or moment <= prior:
            self._source_baselines[check] = moment
        else:
            del self._source_baselines[check]
            return True
        return False


def _encode(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True,
                      allow_nan=False).encode("ascii")


def _hash(value):
    return sha256(value).hexdigest()


def _stamp(moment):
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse(stamp):
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def _gap(code, quality="INVALID"):
    return {"outcome": "UNKNOWN", "reason_code": code, "quality": quality}


def _age_gap(now, timestamp, max_age_ms):
    age_ms = (now - _parse(timestamp)).total_seconds() * 1000
    if age_ms < -2000:
        return _gap("SOURCE_TIME_FUTURE")
    if age_ms > max_age_ms:
        return _gap("SOURCE_STALE", "STALE")
    return None


def _work_token(value):
    return "cycle:" + _hash(value.encode("utf-8"))


def _semantic(raw, now):
    validate_contract(raw, "spine-health-legacy")
    stamp = raw["snapshot_ts_utc"]
    gap = _age_gap(now, stamp, min(SOURCE_MAX_AGE_MS, raw["max_health_age_ms"]))
    if gap:
        return gap
    state = raw["state"]
    ready = raw["is_ready"]
    success = state == "UP" and ready
    result = {
        "quality": "FRESH", "outcome": "PASS" if success else "FAIL",
        "producer_state": state, "readiness": "READY" if ready else "NOT_READY",
        "source_time": _stamp(_parse(stamp)),
        "reason_code": "PRODUCER_" + state if state != "UP" or ready else "PRODUCER_NOT_READY",
    }
    if success and raw["last_successful_cycle_id"] is not None and _parse(stamp) <= now:
        result["source_cycle_id"] = _work_token(raw["last_successful_cycle_id"])
    return result


def _assessment(raw, now, host_id, service_id, route_id, *, basis):
    validate_contract(raw, "delivery-capability")
    provenance = raw["provenance"]
    if (provenance["component"] != "producer" or provenance["basis"] != basis
            or provenance["build_id"] != ASSESSMENT_PUBLISHERS[basis]
            or raw["subject"] != "service" or raw["host_id"] != host_id
            or raw["service_id"] != service_id):
        return _gap("ASSESSMENT_SCOPE_INVALID")
    rows = [row for row in raw["routes"] if row["route_id"] == route_id]
    if len(rows) != 1:
        return _gap("ROUTE_ROW_AMBIGUOUS" if rows else "ROUTE_ROW_ABSENT",
                    "INVALID" if rows else "MISSING")
    stamp = raw["assessed_at"]
    gap = _age_gap(now, stamp, SOURCE_MAX_AGE_MS)
    if gap:
        return gap
    row = rows[0]
    cap = row["capability"]
    if cap != "UNKNOWN" and not row["evidence_refs"]:
        return _gap("ROUTE_EVIDENCE_ABSENT", "MISSING")
    outcomes = {"AVAILABLE": "PASS", "UNAVAILABLE": "FAIL", "PARTIAL": "FAIL", "UNKNOWN": "UNKNOWN"}
    result = {
        "outcome": outcomes[cap], "quality": "FRESH", "capability": cap,
        "reason_code": "QUALIFIED_ROUTE_" + cap, "source_time": _stamp(_parse(stamp)),
        "evidence_refs": [raw["id"]],
    }
    if cap == "AVAILABLE" and _parse(stamp) <= now:
        result["source_cycle_id"] = _work_token(raw["id"])
    return result


def _integration(raw, binding, now, basis):
    validate_contract(raw, "integration-result")
    p = raw["provenance"]
    expected = _parse(binding["expected_at"])
    completed = _parse(raw["completed_at"])
    if (raw["integration_id"] != binding["check_id"].split(".", 1)[1]
            or _parse(raw["expected_at"]) != expected or completed < expected
            or p["basis"] != basis or (basis == "OBSERVED" and
                (p["component"] != "producer" or p["build_id"] != INTEGRATION))):
        return _gap("INTEGRATION_SCOPE_INVALID")
    gap = _age_gap(now, raw["completed_at"], 86400000)
    if gap or completed > now:
        return gap or _gap("SOURCE_TIME_FUTURE")
    outcome = {"SUCCESS": "PASS", "FAILURE": "FAIL", "UNKNOWN": "UNKNOWN"}[raw["semantic_outcome"]]
    return {"outcome": outcome, "reason_code": "INTEGRATION_" + raw["semantic_outcome"],
            "quality": "FRESH", "source_time": raw["completed_at"], "evidence_refs": [raw["id"]]}


def _native(raw, now, binding, host_id, service_id, config_digest):
    validate_contract(raw, "probe-result")
    if (raw["check_id"] != binding["check_id"] or raw["host_id"] != host_id
            or raw["service_id"] != service_id or raw["required"] != binding["required"]
            or raw["provenance"]["component"] != "monitor"
            or raw["provenance"]["basis"] != "SYNTHETIC"
            or raw["provenance"]["config_digest"] != config_digest):
        return _gap("PROBE_SCOPE_INVALID")
    if any(key in raw for key in ("producer_state", "capability", "readiness", "source_cycle_id")):
        return _gap("PROBE_CLAIM_OUT_OF_SCOPE")
    if raw["quality"] != "FRESH":
        return {**_gap("PROBE_" + raw["quality"], raw["quality"]),
                "outcome": "TIMEOUT" if raw["outcome"] == "TIMEOUT" else "UNKNOWN"}
    for stamp in (raw["observed_at"], raw.get("source_time", raw["observed_at"])):
        gap = _age_gap(now, stamp, SOURCE_MAX_AGE_MS)
        if gap:
            return gap
        if _parse(stamp) > now:
            return _gap("PROBE_NOT_YET_OBSERVED")
    outcome = raw["outcome"]
    result = {"outcome": outcome, "quality": "FRESH", "reason_code": "PROBE_" + outcome,
              "duration_ms": raw["duration_ms"], "evidence_refs": [raw["id"]],
              "source_time": raw.get("source_time", raw["observed_at"])}
    if binding["profile_id"] == "systemd-show-1":
        live = raw.get("liveness", "UNKNOWN")
        if (outcome, live) in {("PASS", "ALIVE"), ("FAIL", "ALIVE"), ("FAIL", "DEAD")}:
            result["liveness"] = live
            if outcome == "FAIL" and live == "ALIVE" and raw["reason_code"] == "RESTART_STORM":
                result["reason_code"] = "RESTART_STORM"
        elif outcome == "PASS" or live != "UNKNOWN":
            return _gap("LIVENESS_INCONSISTENT")
    elif "liveness" in raw:
        return _gap("PROBE_CLAIM_OUT_OF_SCOPE")
    if binding["profile_id"] == "statvfs-1":
        allowed = {"STORAGE_OK": "PASS", "STORAGE_LOW": "FAIL", "STORAGE_CRITICAL": "FAIL"}
        if allowed.get(raw["reason_code"]) != outcome:
            return _gap("STORAGE_SAMPLE_INVALID")
        result["reason_code"] = raw["reason_code"]
    if (binding["profile_id"] == "tcp-reachability-1" and binding["check_id"] == "gateway.ready"
            and outcome == "PASS"):
        result.update(outcome="UNKNOWN", reason_code="GATEWAY_SEMANTICS_UNOBSERVED")
    return result


def _observe(binding, raw, now, host, service, route, config_digest):
    if raw is None:
        return _gap("EVIDENCE_MISSING", "MISSING")
    profile, kind = binding["profile_id"], binding["source_kind"]
    try:
        encoded = _encode(raw)
        if len(encoded) > 65536:
            return _gap("SOURCE_TOO_LARGE")
        if profile == SEMANTIC and kind == "FILE":
            result = _semantic(raw, now)
        elif profile == ASSESSMENT and kind == "FILE" and route:
            result = _assessment(raw, now, host, service, route, basis="SYNTHETIC")
        elif profile == INTEGRATION and kind == "FILE":
            result = _integration(raw, binding, now, "SYNTHETIC")
        elif NATIVE.get(profile) == kind:
            result = _native(raw, now, binding, host, service, config_digest)
        else:
            return _gap("SOURCE_PROFILE_UNQUALIFIED", "INCOMPATIBLE")
        if result["quality"] == "FRESH":
            result["source_digest"] = "sha256:" + _hash(encoded)
        return result
    except (ConfigError, ValueError, TypeError, OverflowError, RecursionError):
        return _gap("SOURCE_INVALID")


def _host_observe(binding, sample, now, host, service, route):
    if not isinstance(sample, HostObservation):
        return _gap("EVIDENCE_MISSING", "MISSING")
    fields = {"duration_ms": sample.duration_ms, "outcome": sample.outcome,
              "reason_code": sample.reason_code, "quality": sample.quality}
    if sample.digest is not None:
        profile = binding["profile_id"]
        fields["source_digest"] = sample.digest
        try:
            if profile == SEMANTIC:
                source = _semantic(sample.record, now)
            elif profile == INTEGRATION:
                source = _integration(sample.record, binding, now, "OBSERVED")
            elif profile == ASSESSMENT and route is not None:
                source = _assessment(sample.record, now, host, service, route, basis="OBSERVED")
            else:
                source = _gap("SOURCE_PROFILE_UNQUALIFIED", "INCOMPATIBLE")
            if "source_time" in source and _parse(source["source_time"]) > now:
                source = _gap("SOURCE_TIME_FUTURE")
        except (ConfigError, ValueError, OverflowError):
            source = _gap("SOURCE_INVALID")
        fields.update(source)
    if sample.liveness is not None:
        fields["liveness"] = sample.liveness
    return fields


def _aggregate(rows):
    caps = {r["capability"] for r in rows}
    if caps == {"AVAILABLE"}:
        return "AVAILABLE"
    if caps == {"UNAVAILABLE"}:
        return "UNAVAILABLE"
    if "PARTIAL" in caps or "AVAILABLE" in caps:
        return "PARTIAL"
    return "UNKNOWN"


def _row(route, capability, reason, results=()):
    return {"route_id": route, "capability": capability, "reason_code": reason,
            "evidence_refs": sorted({r["id"] for r in results})}


def _service_row(route, probes, fatal):
    route_id = route["route_id"]
    if fatal:
        return _row(route_id, "UNAVAILABLE", "SCHEDULER_DOWN", fatal)
    source_ids = [route["stage_sources"][stage] for stage in STAGES]
    evidence = [probes[check] for check in source_ids if check is not None]
    hard = [r for r in evidence if r.get("capability") == "UNAVAILABLE"]
    if hard:
        return _row(route_id, "UNAVAILABLE", "QUALIFIED_STAGE_UNAVAILABLE", hard)
    caps = [r.get("capability") for r in evidence]
    if len(caps) == len(STAGES):
        if all(c == "AVAILABLE" for c in caps):
            return _row(route_id, "AVAILABLE", "QUALIFIED_ROUTE_AVAILABLE", evidence)
        if len(set(source_ids)) == 1 and caps[0] == "PARTIAL":
            return _row(route_id, "PARTIAL", "QUALIFIED_ROUTE_PARTIAL", evidence)
    return _row(route_id, "UNKNOWN", "ROUTE_EVIDENCE_INCOMPLETE")


def _alert_row(route, now, clock_trusted):
    approval = route["approval"]
    if clock_trusted and not (_parse(approval["approved_at"]) <= now < _parse(approval["expires_at"])):
        return _row(route["route_id"], "UNAVAILABLE", "ROUTE_APPROVAL_INACTIVE")
    return _row(route["route_id"], "UNKNOWN", "ALERT_TRANSPORT_UNOBSERVED")


def _dimension(probes, key, negative, positive):
    values = [p.get(key, "UNKNOWN") for p in probes]
    if negative in values:
        return negative
    if values and all(value == positive for value in values):
        return positive
    return "UNKNOWN"


def evaluate_cycle(config: dict, policy: dict, observations: dict, *, now: datetime,
                   boot_id: str, sequence: int, config_digest: str, clock: ObservationClock | None = None,
                   offset_ms: int | None = None, observed: bool = False,
                   missed_cycles: int = 0, config_rejected: bool = False) -> Evaluation:
    """Evaluate one cycle of an admitted standalone configuration.

    Replay inputs are source records or scoped synthetic MC01. Foreground inputs
    come from the internal bounded adapters. The incident engine retains critical
    severity and applies the recovery criteria to this result.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("cycle time requires a UTC offset")
    if (clock is None) != (offset_ms is None):
        raise ValueError("clock and offset_ms must be supplied together")
    if config["component"] != "monitor" or config["heartbeat"]["enabled"] is not False:
        raise ValueError("only standalone Monitor is supported")
    bindings = {b["check_id"]: b for b in config["source_bindings"]}
    if not isinstance(observations, dict) or set(observations) - bindings.keys():
        raise ValueError("observations must be keyed by configured check ID")
    routes = sorted(config["service_routes"], key=lambda r: r["route_id"])
    host, service = config["host_id"], routes[0]["service_id"]
    route_by_check = {check: route["route_id"] for route in routes
                      for check in route["stage_sources"].values() if check is not None}
    stamp = _stamp(now)
    cycle = f"cycle:{boot_id}:{sequence}"
    common = {"version": "1.0.0", "created_at": stamp, "correlation_id": cycle,
              "provenance": {"component": "monitor", "basis": "OBSERVED" if observed else "SYNTHETIC",
                             "build_id": ("standalone-monitor-foreground-v1" if observed
                                          else "standalone-monitor-replay-v1"), "config_digest": config_digest},
              "host_id": host, "service_id": service}
    probes = {}
    for check, binding in sorted(bindings.items()):
        sample, route = observations.get(check), route_by_check.get(check)
        if observed:
            fields = _host_observe(binding, sample, now, host, service, route)
        else:
            fields = _observe(binding, sample, now, host, service, route, config_digest)
        probes[check] = {**common, "contract": "pulse.probe-result",
                         "id": "probe:" + _hash(_encode([cycle, check])),
                         "check_id": check, "required": binding["required"],
                         "observed_at": stamp, "duration_ms": 0, "evidence_refs": [], **fields}
    clock_checks = [p for c, p in probes.items() if bindings[c]["profile_id"] == "kernel-clock-1"]
    clock_trusted = bool(clock_checks) and all(p["outcome"] == "PASS" for p in clock_checks)
    if clock is not None:
        clock_trusted = clock.observe(now, offset_ms, clock_trusted, config["poll_interval_ms"])
        if not clock_trusted:
            for probe in clock_checks:
                if probe["outcome"] == "PASS":
                    probe.update(_gap("CLOCK_UNTRUSTED"))
    for check, probe in probes.items():
        binding = bindings[check]
        if binding["profile_id"] == INTEGRATION and probe["reason_code"] == "EVIDENCE_MISSING":
            due = _parse(binding["expected_at"]) + timedelta(seconds=binding["grace_seconds"])
            if clock_trusted:
                probe["reason_code"] = "INTEGRATION_NOT_DUE" if now < due else "EXPECTED_RESULT_MISSING"
            else:
                probe["reason_code"] = "INTEGRATION_EXPECTATION_UNCERTAIN"
        if binding["profile_id"] not in (SEMANTIC, ASSESSMENT, INTEGRATION):
            continue
        usable = clock.source_usable(check, probe, now) if clock is not None else clock_trusted
        if not usable and probe["quality"] == "FRESH":
            for key in ("producer_state", "readiness", "capability", "source_cycle_id"):
                probe.pop(key, None)
            probe.update(_gap("SOURCE_TIME_REBASELINING" if clock_trusted else "CLOCK_UNTRUSTED"))
    results = list(probes.values())
    for probe in results:
        validate_contract(probe, "probe-result")
    semantic = [p for c, p in probes.items() if bindings[c]["profile_id"] == SEMANTIC]
    processes = [p for c, p in probes.items() if bindings[c]["profile_id"] == "systemd-show-1"
                 and bindings[c].get("unit_name") in SPINE_WORKER_UNITS and service == "spine"]
    fatal = [p for p in semantic if p.get("producer_state") == "DOWN"]
    readiness = _dimension([p for p in semantic if p["required"]], "readiness", "NOT_READY", "READY")
    liveness = _dimension(processes, "liveness", "DEAD", "ALIVE")
    required = [p for p in results if p["required"] and p["reason_code"] != "INTEGRATION_NOT_DUE"]
    unsatisfactory = [p for p in required if p["outcome"] != "PASS"]
    if fatal or liveness == "DEAD":
        operational = "DOWN"
    elif config_rejected or unsatisfactory or readiness != "READY" or liveness != "ALIVE" or not clock_trusted:
        operational = "DEGRADED"
    else:
        operational = "UP"
    service_rows = [_service_row(route, probes, fatal) for route in routes]
    alert_rows = [_alert_row(r, now, clock_trusted) for r in sorted(policy["routes"], key=lambda r: r["route_id"])
                  if r["enabled"] and r.get("primary")]
    assessments = []
    for subject, rows in (("service", service_rows), ("alert", alert_rows)):
        if rows:
            refs = sorted({ref for row in rows for ref in row["evidence_refs"]})
            assessment = {**common, "contract": "pulse.delivery-capability",
                          "id": f"assessment:{subject}:{boot_id}:{sequence}", "subject": subject,
                          "capability": _aggregate(rows), "assessed_at": stamp, "routes": rows,
                          "evidence_refs": refs}
            validate_contract(assessment, "delivery-capability")
            assessments.append(assessment)
    reasons = {"CONFIG_RELOAD_REJECTED"} if config_rejected else set()
    if not clock_trusted:
        reasons.add("CLOCK_UNTRUSTED")
    if missed_cycles:
        reasons.add("POLL_CYCLES_MISSED")
    source_ids = set(route_by_check) | {p["check_id"] for p in semantic if p["required"]}
    if any(probes[c]["outcome"] == "PASS" and "source_cycle_id" not in probes[c] for c in source_ids):
        reasons.add("SOURCE_PROGRESS_UNCONFIRMED")
    if readiness == "UNKNOWN":
        reasons.add("READINESS_UNKNOWN")
    if liveness == "DEAD":
        reasons.add("CRITICAL_PROCESS_DEAD")
    elif liveness == "UNKNOWN":
        reasons.add("LIVENESS_UNKNOWN")
    if not alert_rows:
        reasons.add("ALERT_ROUTE_INVENTORY_ABSENT")
    qualities = {p["quality"] for p in required}
    quality = next((q for q in ("INVALID", "INCOMPATIBLE", "MISSING", "STALE") if q in qualities), "FRESH")
    probe_reasons = {p["reason_code"] for p in unsatisfactory + fatal}
    reasons.update(sorted(probe_reasons - reasons)[:32 - len(reasons)])
    snapshot = {**common, "contract": "pulse.health-snapshot", "id": f"snapshot:{boot_id}:{sequence}",
                "boot_id": boot_id, "evaluation_sequence": sequence, "operational": operational,
                "liveness": liveness, "readiness": readiness, "quality": quality,
                "service_delivery": _aggregate(service_rows), "alert_delivery": _aggregate(alert_rows),
                "probe_refs": [p["id"] for p in results], "assessment_refs": [a["id"] for a in assessments],
                "reason_codes": sorted(reasons or {"REQUIRED_CHECKS_SATISFACTORY"})}
    validate_contract(snapshot, "health-snapshot")
    progress = {check: (probes[check]["source_cycle_id"], probes[check]["source_time"])
                for check in sorted(source_ids) if "source_cycle_id" in probes[check]}
    mapping = [host, service, routes, [bindings[c] for c in sorted(source_ids)]]
    return Evaluation(results, snapshot, assessments, progress, tuple(sorted(source_ids)),
                      "sha256:" + _hash(_encode(mapping)))
