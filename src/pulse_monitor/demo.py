"""Create a private, self-contained outage and recovery scenario."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from .artifacts import _trusted_parents, _write_private
from .config import _absolute_path, load_config


EXAMPLES = Path(__file__).resolve().parents[2] / "contracts" / "examples" / "valid"


def example(name):
    return json.loads((EXAMPLES / (name + ".json")).read_bytes())


def _save(path, record):
    _write_private(path, (json.dumps(record, indent=2) + "\n").encode())


def prepare(directory):
    root = _absolute_path(directory)
    _trusted_parents(root)
    root.mkdir(mode=0o700)
    config_dir = root / "config"
    config_dir.mkdir(mode=0o700)
    cfg = example("runtime-config.two-routes")
    cfg.update(state_dir=str(root / "state"), artifact_root=str(root / "state" / "artifacts"),
               route_policy_path=str(config_dir / "routes.json"))
    for binding in cfg["source_bindings"]:
        if binding["check_id"] == "gateway.ready":
            binding["check_id"] = "gateway.reachable"
        if binding["source_kind"] == "FILE":
            binding["source_path"] = str(root / "producer" / (binding["check_id"] + ".json"))
    policy = example("approved-route-policy")
    route = policy["routes"][0]
    del route["fallback"]
    route["enabled"] = True
    route["primary"]["profile_id"] = "fake-primary-v1"
    route["approval"]["reference"] = "synthetic-replay-only"
    _save(config_dir / "routes.json", policy)
    config_path = config_dir / "monitor.json"
    _save(config_path, cfg)
    cfg = load_config(config_path)
    frames = []
    for index in range(14):
        now = datetime(2026, 11, 24, 20, tzinfo=timezone.utc) + timedelta(seconds=5 * index)
        stamp = now.isoformat().replace("+00:00", "Z")
        obs = {}
        for binding in cfg["source_bindings"]:
            check = binding["check_id"]
            if check == "spine.semantic":
                record = example("spine-health-legacy")
                record["snapshot_ts_utc"] = stamp
                if index:
                    record.update(state="UP", is_ready=True, last_successful_cycle_id=f"work-{index}",
                                  last_failure_reason=None)
            elif check.startswith("service.delivery-"):
                record = example("delivery-capability.producer-a")
                route_id = "reminders-" + check[-1]
                record.update(id=f"assessment:{route_id}:{index}", created_at=stamp, assessed_at=stamp,
                              evidence_refs=[f"evidence:{route_id}:{index}"])
                row = record["routes"][0]
                row.update(route_id=route_id, evidence_refs=record["evidence_refs"])
                if not index:
                    row.update(capability="UNAVAILABLE", reason_code="SCHEDULER_DOWN")
                    record["capability"] = "UNAVAILABLE"
            else:
                record = example("probe-result")
                del record["producer_state"], record["readiness"]
                record.update(id=f"probe:{check}:{index}", check_id=check, created_at=stamp, observed_at=stamp,
                              outcome="PASS", reason_code="PROBE_PASS")
                record["provenance"]["config_digest"] = cfg.digest
                if check == "spine.process":
                    record["liveness"] = "ALIVE"
            obs[check] = record
        frames.append({"at": stamp, "offset_ms": index * 5000, "observations": obs})
    replay_path = root / "cycles.json"
    _save(replay_path, frames)
    return config_path, replay_path
