"""MC18 to deterministic gateway send for the offline fixture or the cortext1 operator trial."""
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import pwd
import re
from selectors import DefaultSelector, EVENT_READ
import signal
import subprocess
import sys
from time import monotonic

from .delivery import OPERATOR_MESSAGES, digest, encode, overdue_message, timestamp
from .config import (ConfigError, LIVE_OPENCLAW_PROFILE, LOCAL_OPENCLAW_PROFILE, _bounded_read, _decode,
                     OVERDUE_OPENCLAW_PROFILE, check_overdue_policy, check_trial_route, load_policy, read_json_file, validate_contract)


LOCAL_COMMAND = (sys.executable, "-I", "-B",
                 str(Path(__file__).resolve().parents[2] / "tests/fixtures/openclaw_send.py"))


def _meaningful_ref(value, request):
    if not isinstance(value, str) or not re.fullmatch(r"[!-~]{1,256}", value):
        return False
    if value in (request["attempt_ref"], request["notification_key"], request["payload_digest"], request["id"]):
        return False
    token = value.lower()
    return token not in {"none", "null", "n/a", "na", "placeholder", "synthetic", "unknown"} and not (
        token.startswith(("fake:", "local:", "att-", "rcpt:att-")))


def _invoke(command, *, env=None):
    deadline = monotonic() + 10
    try:
        proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                env=env if env is not None else {"LC_ALL": "C"}, start_new_session=True)
    except OSError:
        return "NOT_INVOKED", None
    finished = False
    try:
        with DefaultSelector() as selector:
            buffers = [bytearray(), bytearray()]
            for stream, buffer in zip((proc.stdout, proc.stderr), buffers):
                selector.register(stream, EVENT_READ, buffer)
            while selector.get_map():
                events = selector.select(max(0, deadline - monotonic()))
                if not events or monotonic() >= deadline:
                    return "GATEWAY_TIMEOUT", None
                for key, _ in events:
                    chunk = os.read(key.fd, 8192)
                    if not chunk:
                        selector.unregister(key.fileobj)
                    elif len(key.data) + len(chunk) > 65536:
                        return "GATEWAY_OUTPUT_LIMIT", None
                    else:
                        key.data.extend(chunk)
            status = proc.wait(timeout=max(0, deadline - monotonic()))
            finished = True
            if status != 0:
                return "GATEWAY_EXIT", None
            return "GATEWAY_RESULT", _decode(buffers[0])
    except subprocess.TimeoutExpired:
        return "GATEWAY_TIMEOUT", None
    except (ConfigError, OSError):
        return "GATEWAY_RESULT_INVALID", None
    finally:
        if not finished:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
        proc.stdout.close()
        proc.stderr.close()


def _receipt(request, outcome, reason, **details):
    stamp = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    receipt = {k: request[k] for k in ("version", "attempt_ref", "notification_key", "route_id", "correlation_id")}
    receipt.update(contract="pulse.delivery-receipt", id="receipt:" + request["attempt_ref"].split(":")[-1],
                   created_at=stamp, received_at=stamp, outcome=outcome, reason_code=reason,
                   provenance=dict(request["provenance"], component="adapter"), **details)
    validate_contract(receipt, "delivery-receipt")
    return receipt


def _gateway_send(command, request, channel, destination, *, env=None):
    params = {"channel": channel, "to": destination, "message": request["message"],
              "idempotencyKey": request["notification_key"]}
    argv = [*command, "gateway", "call", "send", "--timeout", "8000", "--params", encode(params), "--json"]
    reason, result = _invoke(argv) if env is None else _invoke(argv, env=env)
    if reason == "NOT_INVOKED":
        return _receipt(request, "SAFE_RETRY", reason, safe_retry_proof="NOT_INVOKED")
    if reason != "GATEWAY_RESULT":
        return _receipt(request, "UNKNOWN", reason)
    allowed_fields = {"messageId", "channel", "to", "runId"}
    if channel == "whatsapp":
        allowed_fields.add("toJid")
    if (not isinstance(result, dict) or result.keys() - allowed_fields
            or not _meaningful_ref(result.get("messageId"), request)
            or result.get("channel", channel) != channel or result.get("to", destination) != destination
            or ("runId" in result and not isinstance(result["runId"], str))):
        return _receipt(request, "UNKNOWN", "GATEWAY_RESULT_INVALID")
    ref = result["messageId"]
    if channel == "whatsapp":
        if "toJid" in result and (result.get("channel") != channel or result["toJid"] != destination):
            return _receipt(request, "UNKNOWN", "GATEWAY_RESULT_INVALID")
        if destination in ref:
            return _receipt(request, "UNKNOWN", "GATEWAY_RESULT_INVALID")
    return _receipt(request, "ACCEPTED", "PROVIDER_ACCEPTED", provider_ref=ref, provider_ref_digest=digest(ref))


class LocalOpenClawTransport:
    profile = LOCAL_OPENCLAW_PROFILE
    label = "OPENCLAW_LOCAL_TEST"

    def send(self, request, primary, policy_path):
        """Resolve the private test binding after claim. Only the local shim is callable."""
        if primary["credential_ref"] != "local-test":
            return _receipt(request, "FAILED", "TEST_CREDENTIAL_REQUIRED")
        path = Path(policy_path).parent / "test-destinations" / primary["destination_ref"]
        try:
            destination = _bounded_read(path, 1024, private=True).decode("utf-8")
        except (ConfigError, UnicodeError):
            return _receipt(request, "FAILED", "DESTINATION_UNAVAILABLE")
        if not destination or not destination.isprintable() or digest(destination) != primary["destination_digest"]:
            return _receipt(request, "FAILED", "DESTINATION_MISMATCH")
        return _gateway_send(LOCAL_COMMAND, request, primary["channel"], destination)


AGENT_HOME = Path("/home/agent")
LIVE_COMMAND = ("/usr/local/bin/openclaw",)
LIVE_RELEASE = Path("/opt/agent/openclaw-2026.6.6+listenonly")


def _gateway_environment(destination, *, home):
    account = pwd.getpwuid(os.geteuid())
    if (os.uname().nodename.split(".")[0] != "cortext1" or account.pw_name != "agent"
            or Path(account.pw_dir) != AGENT_HOME):
        raise ConfigError("TRIAL_IDENTITY_MISMATCH")
    launcher = _bounded_read(LIVE_COMMAND[0], 4096, private=False)
    if (hashlib.sha256(launcher).hexdigest() != "e11969fbe72394db47bdaf5dd53986bd85b9f39646f254b5d5caa1c274133875"
            or Path("/opt/agent/openclaw").resolve(strict=True) != LIVE_RELEASE):
        raise ConfigError("TRIAL_LAUNCHER_MISMATCH")
    path = home / ".openclaw/openclaw.json"
    config = read_json_file(path, max_bytes=1024 * 1024, private=True)
    gateway = config["gateway"]
    whatsapp = config["channels"]["whatsapp"]
    account = whatsapp["accounts"]["default"]
    if (gateway.get("mode") != "local" or gateway.get("bind") != "loopback" or gateway.get("port") != 18789
            or gateway.get("remote", {}).get("url") or gateway["auth"].get("mode") != "token"
            or not isinstance(gateway["auth"].get("token"), str) or not gateway["auth"]["token"]
            or whatsapp.get("defaultAccount", "default") != "default" or whatsapp.get("enabled") is False
            or account.get("enabled") is not True or account.get("groups", {}).get(destination, {}).get("listenOnly") is not False):
        raise ConfigError("TRIAL_GATEWAY_BINDING_MISMATCH")
    return {"LC_ALL": "C", "PATH": "/usr/bin:/bin", "HOME": str(home), "OPENCLAW_CONFIG_PATH": str(path)}


def _trial_environment(destination):
    return _gateway_environment(destination, home=AGENT_HOME)


def _caleb_loop_destination(primary, path):
    destination = _bounded_read(path, 1024, private=True).decode("ascii")
    if not re.fullmatch(r"[0-9]+(?:-[0-9]+)?@g\.us", destination) or digest(destination) != primary["destination_digest"]:
        raise ConfigError("DESTINATION_MISMATCH")
    return destination


class LiveOpenClawTransport:
    profile = LIVE_OPENCLAW_PROFILE
    label = "OPENCLAW_TRIAL"

    def send(self, request, primary, policy_path):
        try:
            destination = _caleb_loop_destination(primary, AGENT_HOME / ".pulse-qualification/whatsapp-operator/caleb-loop")
            env = _trial_environment(destination)
            policy = load_policy(policy_path)
            route = next((r for r in policy["routes"] if r["route_id"] == request["route_id"]), None)
            if not route or not route["enabled"] or policy.digest != request["policy_digest"] or route["primary"] != primary:
                raise ConfigError("TRIAL_POLICY_CHANGED")
            check_trial_route(route)
            now = datetime.now(timezone.utc).timestamp()
            approval = route["approval"]
            if not timestamp(approval["approved_at"]) <= now < timestamp(approval["expires_at"]):
                raise ConfigError("TRIAL_APPROVAL_EXPIRED")
        except ConfigError as exc:
            return _receipt(request, "FAILED", str(exc))
        except (KeyError, TypeError, AttributeError, UnicodeError, OSError, RuntimeError):
            return _receipt(request, "FAILED", "TRIAL_BINDING_UNAVAILABLE")
        return _gateway_send(LIVE_COMMAND, request, "whatsapp", destination, env=env)


class OverdueOpenClawTransport:
    profile = OVERDUE_OPENCLAW_PROFILE

    def binding(self, primary):
        destination = _caleb_loop_destination(primary, Path("/etc/pulse/destinations/caleb-loop"))
        if primary["credential_ref"] == "agent-openclaw-local-config":
            home = AGENT_HOME
        elif primary["credential_ref"] == "pulse-overdue-gateway":
            home = Path("/etc/pulse/sender")
        else:
            raise ConfigError("OVERDUE_CREDENTIAL_MISMATCH")
        try:
            return destination, _gateway_environment(destination, home=home)
        except (KeyError, TypeError, AttributeError, UnicodeError, OSError, RuntimeError) as exc:
            raise ConfigError("OVERDUE_BINDING_UNAVAILABLE") from exc

    def send(self, request, primary, policy_path):
        try:
            policy = load_policy(policy_path)
            route = check_overdue_policy(policy, self.profile)
            if (not route["enabled"] or route["primary"] != primary or route["route_id"] != request["route_id"]
                    or policy.digest != request["policy_digest"]):
                raise ConfigError("OVERDUE_POLICY_CHANGED")
            incident = request["correlation_id"].removeprefix("incident:")
            if not any(request["message"] == overdue_message(incident, kind, subject)
                       for subject, messages in OPERATOR_MESSAGES.items() for kind in messages):
                raise ConfigError("INVALID_OVERDUE_NOTICE")
            destination, env = self.binding(primary)
            approval = route["approval"]
            now = datetime.now(timezone.utc).timestamp()
            if not timestamp(approval["approved_at"]) <= now < timestamp(approval["expires_at"]):
                raise ConfigError("OVERDUE_APPROVAL_EXPIRED")
        except ConfigError as exc:
            return _receipt(request, "FAILED", str(exc))
        except (KeyError, TypeError, AttributeError, UnicodeError, OSError, RuntimeError):
            return _receipt(request, "FAILED", "OVERDUE_BINDING_UNAVAILABLE")
        return _gateway_send(LIVE_COMMAND, request, "whatsapp", destination, env=env)
