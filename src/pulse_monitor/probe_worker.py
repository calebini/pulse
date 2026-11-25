"""Read-only adapters executed in a child with an externally enforced deadline."""
from hashlib import sha256
import json
from pathlib import Path
import sys


def spine_file(path):
    from pulse_monitor.config import ConfigError, _bounded_read, _decode

    try:
        data = _bounded_read(path, 65536, False)
        record = _decode(data)
    except ConfigError as exc:
        if isinstance(exc.__cause__, FileNotFoundError):
            return {"reason_code": "EVIDENCE_MISSING", "quality": "MISSING"}
        return {"reason_code": str(exc), "quality": "INVALID"}
    return {"record": record, "digest": "sha256:" + sha256(data).hexdigest()}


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


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    kind, *args = sys.argv[1:]
    result = spine_file(*args) if kind == "spine-file" else kernel_clock()
    print(json.dumps(result, separators=(",", ":"), ensure_ascii=False))
