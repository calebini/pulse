from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from pulse_monitor.config import ConfigError, load_config, load_policy, read_json_file, validate_contract


EXAMPLES = Path(__file__).resolve().parents[1] / "contracts" / "examples"


def fixture(name):
    return json.loads((EXAMPLES / "valid" / (name + ".json")).read_bytes())


class ConfigAdmission(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "config" / "monitor.json"
        self.path.parent.mkdir(mode=0o700)

    def write(self, value):
        raw = value if isinstance(value, bytes) else json.dumps(value).encode()
        self.path.write_bytes(raw)
        self.path.chmod(0o600)
        return self.path

    def test_digest_and_route_inventory(self):
        for name in ("runtime-config", "runtime-config.inventory-all-null", "runtime-config.two-routes"):
            with self.subTest(name=name):
                value = fixture(name)
                raw = json.dumps(value, indent=4).encode() + b"\n"
                snapshot = load_config(self.write(raw))
                self.assertEqual(snapshot, value)
                self.assertEqual(snapshot.digest, "sha256:" + hashlib.sha256(raw).hexdigest())
                with self.assertRaises(TypeError):
                    snapshot["service_routes"][0]["stage_sources"]["scheduling"] = None
                with self.assertRaises(TypeError):
                    snapshot["source_bindings"].clear()

    def test_openclaw_host_binding_check_is_read_only_and_redacts_inputs(self):
        config = fixture("runtime-config")
        policy_path = self.path.parent / "routes.json"
        config.update(route_policy_path=str(policy_path), state_dir=str(self.root / "state"),
                      artifact_root=str(self.root / "archive"))
        self.write(config)
        address = b"offline-private-recipient"
        destination = self.path.parent / "target"
        destination.write_bytes(address)
        destination.chmod(0o600)
        policy = fixture("approved-route-policy")
        route = policy["routes"][0]
        now = datetime.now(timezone.utc)
        route["approval"].update(approved_at=(now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                 expires_at=(now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        route["primary"]["destination_digest"] = "sha256:" + hashlib.sha256(address).hexdigest()
        policy_path.write_text(json.dumps(policy))
        policy_path.chmod(0o600)
        cmd = [sys.executable, "-IB", str(EXAMPLES.parents[1] / "scripts/check_openclaw_binding.py"),
               "--config", str(self.path), "--route", route["route_id"], "--destination-file", str(destination)]

        def check(status):
            files = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
            run = subprocess.run(cmd, capture_output=True)
            self.assertEqual(run.returncode, status, run.stderr)
            self.assertEqual(run.stderr, b"")
            for private in (address, str(self.root).encode(), route["primary"]["credential_ref"].encode()):
                self.assertNotIn(private, run.stdout)
            self.assertEqual(files, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})
            self.assertFalse(Path(config["state_dir"]).exists())
            return json.loads(run.stdout)

        match = check(0)
        self.assertEqual((match["result"], match["heartbeat_enabled"], match["route_enabled"]), ("MATCH", False, False))
        destination.write_bytes(address + b"\n")
        self.assertEqual(check(2)["reason"], "DESTINATION_DIGEST_MISMATCH")
        destination.write_bytes(address)
        route["approval"]["expires_at"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        policy_path.write_text(json.dumps(policy))
        self.assertEqual(check(2)["reason"], "APPROVAL_OUTSIDE_VALIDITY_WINDOW")

    def test_strict_json_and_bounded_reads(self):
        for raw in (b'{"a":{"b":1,"b":2}}', b'{"n":NaN}', b'{"n":Infinity}',
                    b'{"n":1e1000}', b'"\xff"', b'{} {}', b'{}' + b' ' * 65535):
            with self.subTest(raw=raw[:20]), self.assertRaises(ConfigError):
                read_json_file(self.write(raw), max_bytes=65536)
        raw = b'{}' + b' ' * 65534
        self.assertEqual(read_json_file(self.write(raw), max_bytes=65536), {})

    def test_nonregular_files_symlinks_and_modes(self):
        self.write(fixture("runtime-config"))
        self.path.chmod(0o644)
        with self.assertRaises(ConfigError):
            load_config(self.path)
        self.path.chmod(0o600)
        alias = self.root / "config-alias"
        alias.symlink_to(self.path.parent, target_is_directory=True)
        with self.assertRaises(ConfigError):
            load_config(alias / self.path.name)
        alias.unlink()
        alias.symlink_to(self.path)
        with self.assertRaises(ConfigError):
            load_config(alias)
        pipe = self.root / "fifo"
        os.mkfifo(pipe)
        with self.assertRaises(ConfigError):
            load_config(pipe)
        self.path.parent.chmod(0o777)
        with self.assertRaises(ConfigError):
            load_config(self.path)
        if os.geteuid() != 0:
            self.path.parent.chmod(0o1777)
            with self.assertRaises(ConfigError):
                load_config(self.path)

    def test_wrong_deployment_and_conflicting_fields(self):
        for name in ("runtime-config.deadman", "runtime-config.enabled"):
            with self.subTest(name=name), self.assertRaises(ConfigError):
                load_config(self.write(fixture(name)))
        config = fixture("runtime-config")
        paired = fixture("runtime-config.enabled")
        for field in ("receiver_url", "credential_ref", "supported_versions", "heartbeat_interval_ms",
                      "suspect_after_ms", "missing_after_ms", "fallback_after_ms"):
            with self.subTest(field=field), self.assertRaises(ConfigError):
                load_config(self.write(dict(config, **{field: paired[field]})))
        for field, value in (("version", "2.0.0"), ("host_id", "newline\n"),
                             ("probe_timeout_ms", 4000), ("poll_interval_ms", 4000),
                             ("created_at", "2026-02-30T01:02:03Z"), ("unrecognized", True)):
            with self.subTest(field=field), self.assertRaises(ConfigError):
                load_config(self.write(dict(config, **{field: value})))
        config["source_bindings"].append(dict(config["source_bindings"][-1], check_id="deadman.ack"))
        with self.assertRaises(ConfigError):
            load_config(self.write(config))

    def test_route_references_profiles_and_identity(self):
        config = fixture("runtime-config.two-routes")
        routes = config["service_routes"]
        bindings = config["source_bindings"]
        for change, code in (
                ({"source_bindings": bindings + [dict(bindings[-1], source_path="/other/file")]}, "DUPLICATE_CHECK_ID"),
                ({"service_routes": [routes[0], dict(routes[1], service_id="other")]}, "MIXED_SERVICE_INVENTORY"),
                ({"service_routes": [routes[0], dict(routes[1], route_id=routes[0]["route_id"])]}, "DUPLICATE_ROUTE"),
                ({"source_bindings": bindings[:-1]}, "UNBOUND_OR_OPTIONAL_CHECK"),
                ({"source_bindings": bindings[:-1] + [dict(bindings[-1], required=False)]}, "UNBOUND_OR_OPTIONAL_CHECK")):
            with self.subTest(code=code), self.assertRaisesRegex(ConfigError, code):
                load_config(self.write(dict(config, **change)))

        for check, code in (("service.delivery-a", "AMBIGUOUS_ROUTE_SOURCE"),
                            ("gateway.ready", "UNSUPPORTED_STAGE_SOURCE"),
                            ("spine.semantic", "UNSUPPORTED_STAGE_SOURCE")):
            with self.subTest(check=check), self.assertRaisesRegex(ConfigError, code):
                routes[1]["stage_sources"]["provider"] = check
                load_config(self.write(config))

    def test_probe_locators_and_path_separation(self):
        config = fixture("runtime-config")
        binding = config["source_bindings"][0]
        for source in (config["state_dir"] + "/source.json", "/etc/pulse/file.json",
                       "/candidate/../file.json", str(self.path.parent / "health.json")):
            with self.subTest(source=source), self.assertRaises(ConfigError):
                binding["source_path"] = source
                load_config(self.write(config))
        alias = self.root / "alias"
        alias.symlink_to(self.path.parent, target_is_directory=True)
        binding["source_path"] = str(alias / "file.json")
        with self.assertRaises(ConfigError):
            load_config(self.write(config))
        for change in ({"profile_id": "unqualified"}, {"endpoint": "tcp://127.0.0.1:65536"},
                       {"profile_id": "kernel-clock-1"}):
            with self.subTest(change=change), self.assertRaises(ConfigError):
                candidate = fixture("runtime-config")
                candidate["source_bindings"][2].update(change)
                load_config(self.write(candidate))

    def test_policy_approval_and_uniqueness(self):
        policy = fixture("approved-route-policy")
        self.assertEqual(load_policy(self.write(policy)), policy)
        first, second = policy["routes"]
        with self.assertRaisesRegex(ConfigError, "DUPLICATE_ROUTE"):
            load_policy(self.write(dict(policy, routes=[first, dict(second, route_id=first["route_id"])])))
        first["approval"]["expires_at"] = first["approval"]["approved_at"]
        with self.assertRaisesRegex(ConfigError, "INVALID_APPROVAL_INTERVAL"):
            load_policy(self.write(policy))

    def test_offline_contract_catalog(self):
        for item in json.loads((EXAMPLES / "manifest.json").read_bytes()):
            with self.subTest(name=item["file"]):
                name = item["schema"].removesuffix(".schema.json")
                path = EXAMPLES / item["file"]
                if item["expected"] == "accept":
                    validate_contract(read_json_file(path, max_bytes=262144), name)
                else:
                    with self.assertRaises(ConfigError):
                        validate_contract(read_json_file(path, max_bytes=262144), name)
        with self.assertRaisesRegex(ConfigError, "UNSUPPORTED_CONTRACT"):
            validate_contract({}, "https://example.invalid")
        artifact = fixture("pulse-artifact")
        artifact["assessments"][0]["service_id"] += "\n"
        with self.assertRaises(ConfigError):
            validate_contract(artifact, "pulse-artifact")
