"""Offline gateway-send stand-in. Optional fault controls belong to the test harness."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import time
import uuid


def effect(directory, params):
    # Losing the gateway cache simulates restart or dedupe expiry. The independent
    # effect log survives so a duplicate handoff remains observable to the test.
    cache_path = directory / "gateway-cache.json"
    cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
    key = params["idempotencyKey"]
    if key not in cache:
        cache[key] = "Msg-" + uuid.uuid4().hex
        with (directory / "effects.jsonl").open("a") as stream:
            print(json.dumps({"key": key, "message_hash": sha256(params["message"].encode()).hexdigest(),
                              "id": cache[key], "pid": os.getpid()}), file=stream)
        cache_path.write_text(json.dumps(cache))
    return cache[key]


def main(args):
    directory = None
    mode = "accept"
    if args[:1] == ["--trial"]:
        directory = Path(args[1])
        mode = (directory / "mode").read_text()
        args = args[2:]
    if len(args) != 8 or args[:6] != ["gateway", "call", "send", "--timeout", "8000", "--params"] or args[7] != "--json":
        return 2
    params = json.loads(args[6])
    if set(params) != {"channel", "to", "message", "idempotencyKey"} or not all(params.values()):
        return 2
    if mode in {"accept", "warn-and-accept", "lost-reply", "hang-after-send", "wrong-jid"}:
        ref = effect(directory, params) if directory else "Msg-" + uuid.uuid4().hex
        if mode == "lost-reply":
            return 7
        if mode == "hang-after-send":
            time.sleep(60)
            return 7
        if mode == "warn-and-accept":
            print("test warning", file=sys.stderr)
        result = {"messageId": ref, "channel": params["channel"]}
        if params["channel"] == "whatsapp":
            result["toJid"] = "222-2@g.us" if mode == "wrong-jid" else params["to"]
        else:
            result["to"] = params["to"]
        print(json.dumps(result))
    elif mode in {"rate-limit", "server-error", "partial"}:
        failures = {"rate-limit": {"status": 429, "retryAfterSeconds": 3600},
                    "server-error": {"status": 503}, "partial": {"partial": True}}
        print(json.dumps({"error": failures[mode], "messageId": "unusable-on-failure"}))
    elif mode == "missing-id":
        print("{}")
    elif mode == "truncated":
        print('{"messageId":')
    elif mode == "multiple":
        print('{"messageId":"First"} {"messageId":"Second"}')
    elif mode == "stderr-only":
        print('{"messageId":"OnlyOnStderr"}', file=sys.stderr)
    elif mode in {"oversize-stdout", "oversize-stderr"}:
        print('{"messageId":"WouldOtherwisePass"}')
        stream = sys.stdout if mode == "oversize-stdout" else sys.stderr
        stream.write(" " * 65537)
    else:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
