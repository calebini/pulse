"""Read a page of durable IDs or one redacted operator view in a single snapshot."""
import hashlib
import json
import re
import sqlite3
from time import monotonic

from . import artifacts, conditions
from .config import ConfigError, LOCAL_OPENCLAW_PROFILE, validate_contract
from .engine import _stamp


_DECISION_KEY = "decision_id(episode_id,route_id,kind,slot,policy_digest,reason)"
# Prefixes distinguish notification intents from routing decisions without an intent.
_LISTS = {
    "incidents": "SELECT 'incident:' || episode_id AS ref FROM episodes",
    "outbox": f"""SELECT 'outbox:' || substr(notification_key,8) AS ref FROM notices
                 UNION ALL SELECT {_DECISION_KEY} AS ref FROM decisions""",
}


def _one(db, sql, params):
    row = db.execute(sql, params).fetchone()
    if row is None:
        raise ConfigError("UNKNOWN_RECORD_REF")
    return dict(row)


def _detail(db, operation, ref):
    if operation == "incidents" and re.fullmatch(r"incident:[a-f0-9-]{36}", ref):
        row = _one(db, """SELECT episode_id,host_id,service_id,state,revision,severity,operational,
                          created_at,changed_at,context FROM episodes WHERE episode_id=?""", (ref[9:],))
        history = json.loads(row.pop("context")).get("conditions")
        row["conditions_recorded"] = history is not None
        if history is None:
            history = conditions.retained(db, row["episode_id"])
        history.sort(key=lambda c: (c["status"] == "SATISFACTORY", c["condition_class"], c["scope_id"]))
        row["conditions_truncated"] = len(history) > 100
        row["conditions"] = conditions.public(history[:100])
        routes = db.execute("""SELECT n.route_id,
                                  max(a.outcome IN ('ACCEPTED','CONFIRMED')) AS reached,
                                  max(a.outcome='UNKNOWN') AS uncertain
                               FROM attempts a JOIN notices n USING(notification_key)
                               WHERE n.episode_id=? AND n.kind<>'RESOLVED'
                               AND a.outcome IN ('ACCEPTED','CONFIRMED','UNKNOWN')
                               GROUP BY n.route_id ORDER BY n.route_id LIMIT 101""", (row["episode_id"],)).fetchall()
        row["route_history_truncated"] = len(routes) > 100
        row["accepted_routes"] = [r["route_id"] for r in routes[:100] if r["reached"]]
        row["uncertain_routes"] = [r["route_id"] for r in routes[:100] if r["uncertain"]]
        for key in ("created_at", "changed_at"):
            row[key] = _stamp(row[key])
        return row
    if operation == "outbox" and re.fullmatch(r"decision:[a-f0-9]{64}", ref):
        return _one(db, f"""SELECT episode_id,route_id,kind,slot,reason AS reason_code,policy_digest
                           FROM decisions WHERE {_DECISION_KEY}=?""", (ref,))
    if operation == "outbox" and re.fullmatch(r"outbox:[a-f0-9]{64}", ref):
        key = "sha256:" + ref[7:]
        row = _one(db, """SELECT episode_id,route_id,audience,kind,slot,severity,incident_revision,
                          policy_digest,state,attempts AS attempt_count,created_at,expires_at
                          FROM notices WHERE notification_key=?""", (key,))
        for field in ("created_at", "expires_at"):
            row[field] = _stamp(row[field])
        row["attempts"] = []
        for attempt in db.execute("""SELECT attempt_id,binding,ordinal,COALESCE(outcome,'IN_FLIGHT') AS outcome
                                      FROM attempts WHERE notification_key=? ORDER BY ordinal LIMIT 3""", (key,)):
            summary = {"ordinal": attempt["ordinal"], "outcome": attempt["outcome"]}
            if json.loads(attempt["binding"])[2] == LOCAL_OPENCLAW_PROFILE:
                audit = _one(db, "SELECT attempt FROM transport_attempts WHERE attempt_id=?", (attempt["attempt_id"],))
                summary["reason_code"] = json.loads(audit["attempt"])["reason_code"]
            row["attempts"].append(summary)
        return row
    raise ConfigError("INVALID_RECORD_REF")


def _page(health, refs):
    return {"record_refs": refs, "correlation_id": health["correlation_id"],
            "provenance": health["provenance"], "reason_code": "INSPECTION_COMPLETE"}


def _decision_id(*fields):
    return "decision:" + hashlib.sha256(json.dumps(fields).encode()).hexdigest()


def records(config, operation, *, cursor=None, limit=100, ref=None, deadline):
    if not 1 <= limit <= 100 or (cursor and ref):
        raise ConfigError("INVALID_PAGE")
    with artifacts.reader(config) as (db, mode, store_id):
        db.create_function("decision_id", 6, _decision_id, deterministic=True)
        db.set_progress_handler(lambda: monotonic() >= deadline, 100)
        try:
            current = db.execute("SELECT snapshot FROM evaluations ORDER BY rowid DESC LIMIT 1").fetchone()
            if current is None:
                raise ConfigError("NO_COMMITTED_EVALUATION")
            health = json.loads(current[0])
            if isinstance(health, dict) and health.get("version") != "1.0.0":
                raise ConfigError("UNSUPPORTED_RECORD_VERSION")
            validate_contract(health, "health-snapshot")
            if (health["host_id"] != config["host_id"]
                    or health["service_id"] != config["service_routes"][0]["service_id"]
                    or health["provenance"]["basis"] != artifacts._STORE_BASIS[mode]):
                raise ConfigError("STORE_IDENTITY_MISMATCH")
            if ref is not None:
                return {"record_ref": ref, "as_of_evaluation": health["created_at"],
                        "provenance": health["provenance"],
                        "record": _detail(db, operation, ref)}
            offset = 0
            if cursor is not None:
                parts = re.fullmatch(r"page:([a-f0-9]{32}):([1-9][0-9]{0,15})", cursor)
                if not parts:
                    raise ConfigError("INVALID_OR_STALE_CURSOR")
                offset = int(parts[2])
            ordered = _LISTS[operation] + " ORDER BY ref"
            if cursor is None:
                first = db.execute(ordered + " LIMIT ?", (limit + 1,)).fetchall()
                if len(first) <= limit:
                    return _page(health, [r[0] for r in first])

            # Only the IDs form an MC19 page. Hash their ordered membership so
            # updates to a live incident don't invalidate an operator's next page.
            signature = hashlib.sha256(json.dumps([store_id, operation]).encode())
            refs = []
            for index, (record_ref,) in enumerate(db.execute(ordered)):
                signature.update(record_ref.encode() + b"\x00")
                if offset <= index <= offset + limit:
                    refs.append(record_ref)
            def cursor_for(position):
                sealed = signature.copy()
                sealed.update(str(position).encode())
                return f"page:{sealed.hexdigest()[:32]}:{position}"
            if cursor is not None and cursor != cursor_for(offset):
                raise ConfigError("INVALID_OR_STALE_CURSOR")
            page = _page(health, refs[:limit])
            if len(refs) > limit:
                page["next_cursor"] = cursor_for(offset + limit)
            return page
        except sqlite3.OperationalError as exc:
            if getattr(exc, "sqlite_errorname", "") in {"SQLITE_INTERRUPT", "SQLITE_BUSY", "SQLITE_LOCKED"} or monotonic() >= deadline:
                raise ConfigError("INSPECTION_TIMEOUT") from exc
            raise
