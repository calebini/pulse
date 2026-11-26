"""MC18 to deterministic gateway send, using the checkout's local qualification executable."""
from datetime import datetime, timezone
import os
from pathlib import Path
import re
from selectors import DefaultSelector, EVENT_READ
import signal
import subprocess
import sys
from time import monotonic

from .delivery import digest, encode
from .config import ConfigError, LOCAL_OPENCLAW_PROFILE, _bounded_read, _decode, validate_contract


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


def _invoke(command):
    deadline = monotonic() + 10
    try:
        proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                env={"LC_ALL": "C"}, start_new_session=True)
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


def _gateway_send(command, request, channel, destination):
    params = {"channel": channel, "to": destination, "message": request["message"],
              "idempotencyKey": request["notification_key"]}
    reason, result = _invoke([*command, "gateway", "call", "send", "--timeout", "8000",
                              "--params", encode(params), "--json"])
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
