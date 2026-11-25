"""Read-only adapters executed in a child with an externally enforced deadline."""
import json
import os
from pathlib import Path
import sys


def source_file(path):
    from pulse_monitor.config import ConfigError, _bounded_read

    try:
        data = _bounded_read(path, 65536, False)
    except ConfigError as exc:
        if isinstance(exc.__cause__, FileNotFoundError):
            error = {"reason_code": "EVIDENCE_MISSING", "quality": "MISSING"}
        else:
            error = {"reason_code": str(exc), "quality": "INVALID"}
        print(json.dumps(error))
        return 2
    sys.stdout.buffer.write(data)
    return 0


def kernel_clock():
    if sys.platform != "linux":
        return {"outcome": "UNKNOWN", "reason_code": "KERNEL_CLOCK_UNAVAILABLE"}
    import ctypes

    try:
        adjtimex = ctypes.CDLL(None, use_errno=True).adjtimex
    except AttributeError:
        return {"outcome": "UNKNOWN", "reason_code": "KERNEL_CLOCK_UNAVAILABLE"}
    adjtimex.argtypes = [ctypes.c_void_p]
    adjtimex.restype = ctypes.c_int
    # Aligned, zero-initialized storage for struct timex. modes=0 is a query
    # across the Linux libc ABIs, and requires no clock-setting privileges.
    timex = (ctypes.c_long * 128)()
    state = adjtimex(ctypes.byref(timex))
    if 0 <= state < 5:  # TIME_OK through TIME_WAIT
        return {"outcome": "PASS", "reason_code": "KERNEL_CLOCK_SYNCHRONIZED"}
    reason = "KERNEL_CLOCK_UNSYNCHRONIZED" if state == 5 else "KERNEL_CLOCK_UNAVAILABLE"
    return {"outcome": "UNKNOWN", "reason_code": reason}


def loopback_connect(port):
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(1.5)
        try:
            sock.connect(("127.0.0.1", int(port)))
        except ConnectionRefusedError:
            return {"reachable": False}
        except OSError:
            return {"reason_code": "GATEWAY_PROBE_UNAVAILABLE"}
    return {"reachable": True}


def storage(roots):
    available = []
    try:
        for root in roots:
            fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                info = os.fstatvfs(fd)
                available.append(info.f_bavail * info.f_frsize)
            finally:
                os.close(fd)
    except OSError:
        return {"reason_code": "STORAGE_UNAVAILABLE"}
    return {"available_bytes": min(available)}


def configuration(kind, path):
    from pulse_monitor.config import ConfigError, load_config, load_fake_policy

    try:
        if kind == "configuration":
            config = load_config(path)
            policy = load_fake_policy(config["route_policy_path"])
            return {"config": [config, config.digest], "policy": [policy, policy.digest]}
        policy = load_fake_policy(path)
        return {"policy_digest": policy.digest}
    except ConfigError as exc:
        return {"error": str(exc)}


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    kind, *args = sys.argv[1:]
    if kind == "source-file":
        raise SystemExit(source_file(*args))
    if kind == "kernel-clock":
        result = kernel_clock()
    elif kind == "loopback-connect" and len(args) == 1:
        result = loopback_connect(args[0])
    elif kind == "storage" and len(args) == 2:
        result = storage(args)
    elif kind in {"configuration", "policy-digest"} and len(args) == 1:
        result = configuration(kind, args[0])
    else:
        raise SystemExit(2)
    print(json.dumps(result, separators=(",", ":"), ensure_ascii=False))
