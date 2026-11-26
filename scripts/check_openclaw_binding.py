"""Inspect the candidate Monitor binding for the read-only OpenClaw host review."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pulse_monitor.config import ConfigError, _bounded_read, load_config, load_policy


PROFILE = "openclaw-send-2026.6.6-1"


def inspect_binding(config_path, route_id, destination_file, now):
    config = load_config(config_path)
    policy = load_policy(config["route_policy_path"])
    route = next((item for item in policy["routes"] if item["route_id"] == route_id), None)
    if route is None or route["audience"] != "operator" or not route.get("primary"):
        raise ConfigError("OPERATOR_PRIMARY_BINDING_REQUIRED")
    primary = route["primary"]
    if primary["profile_id"] != PROFILE:
        raise ConfigError("PRIMARY_PROFILE_MISMATCH")
    raw = _bounded_read(destination_file, 65536, private=True)
    if not raw:
        raise ConfigError("EMPTY_DESTINATION")
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ConfigError("INVALID_DESTINATION_ENCODING") from exc
    actual = "sha256:" + hashlib.sha256(raw).hexdigest()
    if actual != primary["destination_digest"]:
        raise ConfigError("DESTINATION_DIGEST_MISMATCH")
    approval = route["approval"]
    start, end = (datetime.fromisoformat(approval[k].replace("Z", "+00:00")) for k in ("approved_at", "expires_at"))
    if not start <= now < end:
        raise ConfigError("APPROVAL_OUTSIDE_VALIDITY_WINDOW")
    if not {"CRITICAL", "RECOVERY"}.issubset(route["allowed_classes"]):
        raise ConfigError("OUTAGE_OR_RECOVERY_CLASS_MISSING")
    return {
        "check": "candidate_binding", "result": "MATCH", "checked_at": now.isoformat(),
        "config_digest": config.digest, "policy_digest": policy.digest, "route_id": route_id,
        "profile": PROFILE, "destination_digest": actual, "heartbeat_enabled": False,
        "route_enabled": route["enabled"], "other_enabled_routes": sum(
            r["enabled"] for r in policy["routes"] if r["route_id"] != route_id),
        "approval_expires_at": approval["expires_at"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True, help="private candidate MC14 file")
    parser.add_argument("--route", required=True, help="operator test route ID in the referenced MC15")
    parser.add_argument("--destination-file", type=Path, required=True, help="protected file mapped by destination_ref")
    args = parser.parse_args()
    try:
        report = inspect_binding(args.config, args.route, args.destination_file, datetime.now(timezone.utc))
    except ConfigError as exc:
        print(json.dumps({"check": "candidate_binding", "result": "BLOCKED", "reason": str(exc)}))
        return 2
    except OSError:
        print(json.dumps({"check": "candidate_binding", "result": "BLOCKED", "reason": "INPUT_UNAVAILABLE"}))
        return 2
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
