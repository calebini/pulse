"""Admission of standalone Monitor configuration, policy and wire records."""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
from datetime import datetime, timedelta
from functools import lru_cache

from jsonschema import Draft202012Validator, FormatChecker, ValidationError, validators


class ConfigError(ValueError):
    """A bounded public error code, safe to report without input contents."""


def _immutable(*args, **kwargs):
    raise TypeError("immutable configuration snapshot")


class _FrozenDict(dict):
    __setitem__ = __delitem__ = clear = update = pop = popitem = setdefault = __ior__ = _immutable


class _FrozenList(list):
    __setitem__ = __delitem__ = __iadd__ = __imul__ = _immutable
    append = clear = extend = insert = pop = remove = reverse = sort = _immutable


def _freeze(value):
    if isinstance(value, dict):
        return _FrozenDict((key, _freeze(child)) for key, child in value.items())
    if isinstance(value, list):
        return _FrozenList(_freeze(child) for child in value)
    return value


class Snapshot(_FrozenDict):
    """One immutable JSON document and the digest of its exact admitted bytes."""

    __slots__ = ("_digest",)

    def __init__(self, document, digest):
        super().__init__((key, _freeze(value)) for key, value in document.items())
        self._digest = digest

    @property
    def digest(self):
        return self._digest


_CONFIG_LIMIT = 65536
SPINE_WORKER_UNITS = frozenset({"spine-worker.service", "prod-spine-worker.service"})
_SCHEMA_DIR = Path(__file__).resolve().parents[2] / "contracts" / "schemas"
_PROFILE_KINDS = {
    "spine-tickerd-legacy-1": "FILE",
    "service-route-assessment-v1": "FILE",
    "systemd-show-1": "SYSTEMD",
    "tcp-reachability-1": "TCP",
    "kernel-clock-1": "KERNEL",
    "statvfs-1": "INTERNAL",
    "integration-result-v1": "FILE",
}
_STAGE_CLAIMS = {
    "spine-tickerd-legacy-1": {"scheduling"},
    "service-route-assessment-v1": {"scheduling", "dispatch", "provider"},
}
_FORMATS = FormatChecker()


@_FORMATS.checks("date-time", raises=(ValueError, OverflowError))
def _valid_datetime(value):
    if not isinstance(value, str):
        return True
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
                        r"(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])", value):
        return False
    return datetime.fromisoformat(value.replace("Z", "+00:00")).tzinfo is not None


def _decode(raw):
    def object_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ConfigError("DUPLICATE_JSON_KEY")
            result[key] = value
        return result

    def finite(value):
        number = float(value)
        if not math.isfinite(number):
            raise ConfigError("NONFINITE_JSON_NUMBER")
        return number

    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=object_pairs,
                          parse_constant=finite, parse_float=finite)
    except ConfigError:
        raise
    except (ValueError, RecursionError) as exc:
        raise ConfigError("INVALID_JSON") from exc


def _absolute_path(path):
    path = Path(path)
    if ".." in path.parts or path.anchor == "//":
        raise ConfigError("INVALID_PATH")
    path = path.absolute()
    if path == Path("/"):
        raise ConfigError("INVALID_PATH")
    # Darwin places these shared system locations beneath /private.
    top = Path("/", path.parts[1])
    if top.name in {"etc", "tmp", "var"} and top.is_symlink():
        if top.lstat().st_uid == 0 and os.readlink(top) == "private/" + top.name:
            path = Path("/private", *path.parts[1:])
    return path


def _bounded_read(path, max_bytes, private):
    path = _absolute_path(path)
    dirs = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    trusted = {0, os.geteuid()}
    try:
        directory = os.open("/", dirs)
        try:
            for part in path.parts[1:-1]:
                child = os.open(part, dirs, dir_fd=directory)
                os.close(directory)
                directory = child
                info = os.fstat(directory)
                system_sticky = info.st_uid == 0 and info.st_mode & stat.S_ISVTX
                if info.st_uid not in trusted or (info.st_mode & 0o022 and not system_sticky):
                    raise ConfigError("UNTRUSTED_FILE_ANCESTRY")
            entry = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
            if not stat.S_ISREG(entry.st_mode):
                raise ConfigError("NOT_REGULAR_FILE")
            flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
            fd = os.open(path.name, flags, dir_fd=directory)
            with os.fdopen(fd, "rb") as stream:
                before = os.fstat(fd)
                if not stat.S_ISREG(before.st_mode):
                    raise ConfigError("NOT_REGULAR_FILE")
                unsafe_mode = 0o077 if private else 0o022
                if before.st_uid not in trusted or before.st_mode & unsafe_mode:
                    raise ConfigError("UNSAFE_FILE_PERMISSIONS")
                if before.st_size > max_bytes:
                    raise ConfigError("FILE_TOO_LARGE")
                raw = stream.read(max_bytes + 1)
                if len(raw) > max_bytes:
                    raise ConfigError("FILE_TOO_LARGE")
                after = os.fstat(fd)
                if (before.st_size, before.st_ctime_ns) != (len(raw), after.st_ctime_ns):
                    raise ConfigError("FILE_CHANGED")
                return raw
        finally:
            os.close(directory)
    except OSError as exc:
        raise ConfigError("FILE_UNAVAILABLE") from exc


def read_json_file(path, *, max_bytes, private=False):
    """Read one regular file through pinned directory descriptors."""
    return _decode(_bounded_read(path, max_bytes, private))


@lru_cache(maxsize=1)
def _validators():
    schemas = {p.name.removesuffix(".schema.json"): json.loads(p.read_bytes())
               for p in _SCHEMA_DIR.glob("*.schema.json")}
    by_id = {s["$id"]: s for s in schemas.values()}

    def bundled(node):
        if isinstance(node, list):
            return [bundled(child) for child in node]
        if isinstance(node, dict):
            if "$ref" in node:
                # MC04 uses whole-document references to MC02 and MC03. Resolve
                # only reviewed local documents; never ask a resolver for a URI.
                if set(node) != {"$ref"} or node["$ref"] not in by_id:
                    raise ConfigError("UNBUNDLED_SCHEMA_REFERENCE")
                target = dict(by_id[node["$ref"]])
                # The embedded document inherits the enclosing 2020-12 dialect
                # and its strict ASCII token validator.
                if target.pop("$schema") != "https://json-schema.org/draft/2020-12/schema":
                    raise ConfigError("UNSUPPORTED_SCHEMA_DIALECT")
                return bundled(target)
            return {key: bundled(value) for key, value in node.items()}
        return node

    def token_pattern(validator, pattern, instance, schema):
        # The canonical schemas use anchored ASCII protocol tokens. Python's
        # '$' also matches before a final newline, unlike ECMA-262 without /m.
        if not pattern.startswith("^") or not pattern.endswith("$"):
            yield from Draft202012Validator.VALIDATORS["pattern"](validator, pattern, instance, schema)
        elif isinstance(instance, str) and re.fullmatch(pattern, instance, re.ASCII) is None:
            yield ValidationError("INVALID_TOKEN")

    contract_validator = validators.extend(Draft202012Validator, {"pattern": token_pattern})
    return {name: (contract_validator(bundled(schema), format_checker=_FORMATS),
                   schema["x-contract"]["maximum_encoded_bytes"])
            for name, schema in schemas.items()}


def validate_contract(record, schema_name):
    """Validate a record against a closed, bundled contract selected by slug."""
    try:
        validator, limit = _validators()[schema_name]
    except KeyError as exc:
        raise ConfigError("UNSUPPORTED_CONTRACT") from exc
    try:
        encoded = json.dumps(record, ensure_ascii=False, allow_nan=False,
                             separators=(",", ":")).encode("utf-8")
        if len(encoded) > limit or not validator.is_valid(record):
            raise ConfigError("INVALID_CONTRACT")
    except ConfigError:
        raise
    except (ValueError, TypeError, RecursionError) as exc:
        raise ConfigError("INVALID_CONTRACT") from exc


def _load(path, schema_name):
    raw = _bounded_read(path, _CONFIG_LIMIT, True)
    record = _decode(raw)
    validate_contract(record, schema_name)
    return Snapshot(record, "sha256:" + hashlib.sha256(raw).hexdigest())


def _locator(path):
    path = _absolute_path(path)
    # A producer file or a state directory can be absent at startup. Existing
    # path components cannot redirect an approved locator through another store.
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ConfigError("SYMLINK_LOCATOR")
    return path


def _overlap(a, b):
    return a == b or a in b.parents or b in a.parents


def load_config(path):
    config = _load(path, "runtime-config")
    if config["component"] != "monitor" or config["heartbeat"]["enabled"]:
        raise ConfigError("UNSUPPORTED_DEPLOYMENT_PROFILE")
    if not config["probe_timeout_ms"] < config["cycle_deadline_ms"] < config["poll_interval_ms"]:
        raise ConfigError("INVALID_TIMING_ORDER")

    state, artifact, policy = (_locator(config[k]) for k in
                               ("state_dir", "artifact_root", "route_policy_path"))
    monitor_file = _absolute_path(path)
    roots = (state, artifact, policy.parent, monitor_file.parent)
    if any(_overlap(writable, f) for writable in (state, artifact) for f in (policy, monitor_file)):
        raise ConfigError("WRITABLE_POLICY_PATH")
    checks = {}
    for binding in config["source_bindings"]:
        check = binding["check_id"]
        if check in checks:
            raise ConfigError("DUPLICATE_CHECK_ID")
        checks[check] = binding
        kind = binding["source_kind"]
        if kind != _PROFILE_KINDS.get(binding["profile_id"]):
            raise ConfigError("UNSUPPORTED_PROBE_PROFILE")
        if binding["profile_id"] == "statvfs-1" and check != "host.storage":
            raise ConfigError("INVALID_STORAGE_BINDING")
        if binding["profile_id"] == "integration-result-v1" and (
                not re.fullmatch(r"integration\.[a-z][a-z0-9._:-]*", check)
                or "expected_at" not in binding or "grace_seconds" not in binding):
            raise ConfigError("INVALID_INTEGRATION_BINDING")
        if kind == "FILE":
            store = _locator(binding["source_path"]).parent
            if any(_overlap(store, root) for root in roots):
                raise ConfigError("OVERLAPPING_PRODUCER_STORE")
        if kind == "TCP" and not 1 <= int(binding["endpoint"].rsplit(":", 1)[1]) <= 65535:
            raise ConfigError("INVALID_PROBE_PORT")

    routes = config["service_routes"]
    if len({r["service_id"] for r in routes}) != 1:
        raise ConfigError("MIXED_SERVICE_INVENTORY")
    if len({r["route_id"] for r in routes}) != len(routes):
        raise ConfigError("DUPLICATE_ROUTE")
    assigned = {}
    for route in routes:
        for stage, check in route["stage_sources"].items():
            if check is None:
                continue
            binding = checks.get(check)
            if not binding or not binding["required"]:
                raise ConfigError("UNBOUND_OR_OPTIONAL_CHECK")
            if stage not in _STAGE_CLAIMS.get(binding["profile_id"], ()):
                raise ConfigError("UNSUPPORTED_STAGE_SOURCE")
            if assigned.setdefault(check, route["route_id"]) != route["route_id"]:
                raise ConfigError("AMBIGUOUS_ROUTE_SOURCE")
    return config


def _utc(timestamp):
    return datetime.fromisoformat(timestamp.replace("Z", "+00:00"))


def load_policy(path):
    policy = _load(path, "approved-route-policy")
    routes = {route["route_id"]: route for route in policy["routes"]}
    if len(routes) != len(policy["routes"]):
        raise ConfigError("DUPLICATE_ROUTE")
    for route in routes.values():
        approval = route["approval"]
        if _utc(approval["approved_at"]) >= _utc(approval["expires_at"]):
            raise ConfigError("INVALID_APPROVAL_INTERVAL")
    if policy["green_pulse_enabled"]:
        route = routes.get(policy["green_route_id"])
        if not route or route["audience"] != "presentation":
            raise ConfigError("INVALID_PRESENTATION_ROUTE")
    for rule in policy["suppression"]:
        if _utc(rule["expires_at"]) - _utc(policy["created_at"]) > timedelta(hours=24):
            raise ConfigError("INVALID_SUPPRESSION_INTERVAL")
    return policy


FAKE_PROFILE = "fake-primary-v1"
LOCAL_OPENCLAW_PROFILE = "openclaw-local-test-v1"
LIVE_OPENCLAW_PROFILE = "openclaw-send-2026.6.6-1"
OVERDUE_OPENCLAW_PROFILE = "openclaw-overdue-caleb-loop-v1"
OPENCLAW_PROFILES = (LOCAL_OPENCLAW_PROFILE, LIVE_OPENCLAW_PROFILE, OVERDUE_OPENCLAW_PROFILE)


def check_trial_route(route):
    primary = route.get("primary") or {}
    if (route["route_id"] != "operator-whatsapp-test" or route["audience"] != "operator"
            or set(route["allowed_classes"]) != {"CRITICAL", "RECOVERY"} or route.get("fallback")
            or primary.get("profile_id") != LIVE_OPENCLAW_PROFILE or primary.get("channel") != "whatsapp"
            or primary.get("destination_ref") != "caleb-loop"
            or primary.get("credential_ref") != "agent-openclaw-local-config"):
        raise ConfigError("OPERATOR_TRIAL_BINDING_REQUIRED")


def check_overdue_policy(policy, profile):
    routes = policy["routes"]
    if len(routes) != 1 or policy["green_pulse_enabled"]:
        raise ConfigError("OVERDUE_OPERATOR_ROUTE_REQUIRED")
    route = routes[0]
    primary = route.get("primary") or {}
    if (route["route_id"] != "overdue-caleb-loop" or route["audience"] != "operator"
            or set(route["allowed_classes"]) != {"CRITICAL", "RECOVERY"} or route.get("fallback")
            or primary.get("profile_id") != profile or primary.get("channel") != "whatsapp"
            or primary.get("destination_ref") != "caleb-loop"
            or (profile == OVERDUE_OPENCLAW_PROFILE and primary.get("credential_ref") not in
                 {"pulse-overdue-gateway", "agent-openclaw-local-config"})):
        raise ConfigError("OVERDUE_OPERATOR_ROUTE_REQUIRED")
    return route


def admit_primary_profile(policy, profile):
    if profile == LIVE_OPENCLAW_PROFILE:
        for route in policy["routes"]:
            if route["enabled"]:
                check_trial_route(route)
        return policy
    if any(r["enabled"] and r.get("primary") and r["primary"]["profile_id"] != profile
           for r in policy["routes"]):
        raise ConfigError("FAKE_PRIMARY_REQUIRED" if profile == FAKE_PROFILE else "LOCAL_OPENCLAW_PROFILE_REQUIRED")
    return policy


def load_fake_policy(path):
    return admit_primary_profile(load_policy(path), FAKE_PROFILE)
