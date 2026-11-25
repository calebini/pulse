"""Admit foreground config and its policy as one immutable pair."""
import json
import subprocess

from .config import ConfigError, FAKE_PROFILE, Snapshot, _absolute_path, admit_primary_profile
from .probes import ENV, _kill_group, worker_command


def _store_identity(config):
    return (_absolute_path(config["state_dir"]), _absolute_path(config["artifact_root"]),
            config["host_id"], config["service_routes"][0]["service_id"])


class ConfigReload:
    def __init__(self, path, profile=FAKE_PROFILE):
        self.profile = profile
        self.path = _absolute_path(path)
        self.cancelled = None

    def _read(self, kind, path):
        if self.cancelled is not None:
            if self.cancelled.poll() is None:
                raise ConfigError("CONFIG_READ_TIMEOUT")
            self.cancelled = None
        try:
            process = subprocess.Popen(worker_command(kind, path), env=ENV, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as exc:
            raise ConfigError("CONFIG_READ_UNAVAILABLE") from exc
        try:
            output, _ = process.communicate(timeout=2)
        except subprocess.TimeoutExpired as exc:
            _kill_group(process)
            self.cancelled = process
            raise ConfigError("CONFIG_READ_TIMEOUT") from exc
        finally:
            process.stdout.close()
        if process.returncode != 0:
            raise ConfigError("CONFIG_READ_UNAVAILABLE")
        # This checkout-owned worker emits at most two admitted 64 KiB documents
        # and their digests. Its output is private and never logged.
        try:
            result = json.loads(output)
        except (ValueError, RecursionError) as exc:
            raise ConfigError("CONFIG_READ_UNAVAILABLE") from exc
        if "error" in result:
            raise ConfigError(result["error"])
        return result

    def admit(self, previous=None):
        pair = self._read("configuration", self.path)
        config, policy = Snapshot(*pair["config"]), Snapshot(*pair["policy"])
        admit_primary_profile(policy, self.profile)
        if previous is not None and _store_identity(config) != _store_identity(previous):
            raise ConfigError("RELOAD_STORE_IDENTITY_CHANGED")
        return config, policy

    def check_dispatch(self, config, policy):
        current = self._read("policy-digest", config["route_policy_path"])
        if current["policy_digest"] != policy.digest:
            raise ConfigError("POLICY_CHANGED_DURING_CYCLE")

    def close(self):
        if self.cancelled is not None:
            try:
                self.cancelled.wait(timeout=0.05)
            except subprocess.TimeoutExpired:
                pass
