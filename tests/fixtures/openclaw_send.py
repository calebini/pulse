"""Local gateway-send stand-in. No gateway, environment credentials or network."""
import json
import sys
import uuid

if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) != 8 or args[:6] != ["gateway", "call", "send", "--timeout", "8000", "--params"] or args[7] != "--json":
        raise SystemExit(2)
    params = json.loads(args[6])
    if set(params) != {"channel", "to", "message", "idempotencyKey"} or not all(params.values()):
        raise SystemExit(2)
    print(json.dumps({"messageId": "Msg-" + uuid.uuid4().hex, "channel": params["channel"], "to": params["to"]}))
