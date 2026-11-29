"""Qualify a sustained worker outage from Monitor's committed host observations."""
from contextlib import closing
import json
import math
from pathlib import Path
import sqlite3

from .config import SPINE_WORKER_UNITS


def worker_state(config, now):
    interval = config["poll_interval_ms"] / 1000
    process = [b["check_id"] for b in config["source_bindings"]
               if b["profile_id"] == "systemd-show-1" and b["unit_name"] in SPINE_WORKER_UNITS]
    health = [b["check_id"] for b in config["source_bindings"] if b["profile_id"] == "spine-tickerd-legacy-1"]
    if len(process) != 1 or len(health) != 1:
        return "UNKNOWN"
    path = Path(config["state_dir"]) / "pulse.sqlite"
    max_gap = interval * 1.75
    newest = previous = None
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            rows = db.execute("""SELECT boot_id,seq,mono,at,snapshot,probes FROM evaluations
                                 ORDER BY rowid DESC LIMIT ?""", (math.ceil(240 / interval) + 2,))
            for boot, seq, mono, at, snapshot, probes in rows:
                s = json.loads(snapshot)
                if newest is None and not -2 <= now.timestamp() - at <= max_gap:
                    return "UNKNOWN"
                if (s["provenance"]["basis"] != "OBSERVED" or s["provenance"]["config_digest"] != config.digest
                        or s["host_id"] != config["host_id"] or s["service_id"] != "spine"
                        or "CLOCK_UNTRUSTED" in s["reason_codes"]):
                    break
                if previous and (boot != previous[0] or seq != previous[1] - 1
                                 or not 0 < previous[2] - mono <= max_gap):
                    break
                signals = {p["check_id"]: p["reason_code"] for p in json.loads(probes) if p["quality"] == "FRESH"}
                proc = signals.get(process[0])
                semantic = signals.get(health[0])
                down = proc in ("PROCESS_INACTIVE", "PROCESS_RESTARTING") or semantic == "PRODUCER_DOWN"
                if newest is None and not down:
                    return "UP" if proc == "PROCESS_RUNNING" and semantic == "PRODUCER_UP" else "UNKNOWN"
                if not down:
                    break
                if newest is None:
                    newest = mono
                if newest - mono >= 120:
                    return "DOWN"
                if "POLL_CYCLES_MISSED" in s["reason_codes"]:
                    break
                previous = boot, seq, mono
    except (sqlite3.Error, ValueError, TypeError, KeyError):
        return "UNKNOWN"
    return "PENDING" if newest is not None else "UNKNOWN"
