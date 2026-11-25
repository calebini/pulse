"""Durable recipient selection and fake primary handoffs for synthetic replay."""

from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
import uuid


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return "sha256:" + hashlib.sha256(value.encode("utf-8")).hexdigest()


def timestamp(when):
    if isinstance(when, str):
        when = datetime.fromisoformat(when.replace("Z", "+00:00"))
    if when.utcoffset() is None:
        raise ValueError("A timezone-aware clock is required")
    return when.timestamp()


def revision(policy):
    return getattr(policy, "digest", None) or digest(encode(policy))


def binding(route):
    primary = route.get("primary")
    if not primary:
        return None
    return encode([route["route_id"], route["audience"], primary["profile_id"],
                   primary["channel"], primary["destination_digest"]])


@dataclass(frozen=True)
class Claim:
    attempt_id: str
    notification_key: str
    route_id: str
    audience: str
    kind: str
    severity: str
    ordinal: int


class FakePrimaryTransport:
    """Deterministic local simulation. No destination, credential or network adapter."""

    def __init__(self, outcomes=()):
        self.outcomes = iter((outcomes,) if isinstance(outcomes, str) else outcomes)
        self.calls = []

    def send(self, claim):
        self.calls.append(claim)
        outcome = next(self.outcomes, "ACCEPTED")
        reference = "fake:" + claim.attempt_id if outcome in {"ACCEPTED", "CONFIRMED"} else None
        return outcome, reference


DELIVERY_SCHEMA = """
CREATE TABLE IF NOT EXISTS notices (
    notification_key TEXT PRIMARY KEY, episode_id TEXT NOT NULL REFERENCES episodes,
    route_id TEXT NOT NULL, audience TEXT NOT NULL, binding TEXT NOT NULL,
    destination_digest TEXT NOT NULL, policy_digest TEXT NOT NULL,
    kind TEXT NOT NULL, slot INTEGER NOT NULL, severity TEXT NOT NULL,
    incident_revision INTEGER NOT NULL, state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL, expires_at REAL NOT NULL, boot_id TEXT NOT NULL,
    created_mono REAL NOT NULL, retry_boot TEXT, retry_mono REAL,
    UNIQUE(episode_id,route_id,kind,slot)
);
CREATE INDEX IF NOT EXISTS notice_budget ON notices(audience,destination_digest,created_at);
CREATE INDEX IF NOT EXISTS notice_state ON notices(state,created_at);
CREATE TABLE IF NOT EXISTS attempts (
    attempt_id TEXT PRIMARY KEY, notification_key TEXT NOT NULL REFERENCES notices,
    ordinal INTEGER NOT NULL, binding TEXT NOT NULL, policy_digest TEXT NOT NULL,
    outcome TEXT, provider_ref TEXT, UNIQUE(notification_key,ordinal)
);
CREATE TABLE IF NOT EXISTS receipts (
    attempt_id TEXT NOT NULL REFERENCES attempts, outcome TEXT NOT NULL, provider_ref TEXT,
    at REAL, PRIMARY KEY(attempt_id,outcome)
);
CREATE TABLE IF NOT EXISTS policies (
    policy_digest TEXT PRIMARY KEY, primary_authorizations TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS decisions (
    episode_id TEXT NOT NULL, route_id TEXT NOT NULL, kind TEXT NOT NULL,
    slot INTEGER NOT NULL, policy_digest TEXT NOT NULL, reason TEXT NOT NULL,
    PRIMARY KEY(episode_id,route_id,kind,slot,policy_digest,reason)
);
"""


class Delivery:
    def __init__(self, connection):
        self.db = connection

    def record(self, episode, route_id, kind, slot, policy, reason):
        self.db.execute("INSERT OR IGNORE INTO decisions VALUES (?,?,?,?,?,?)",
                        (episode["episode_id"], route_id, kind, slot, revision(policy), reason))

    def retain_policy(self, policy):
        policy_digest = revision(policy)
        if self.db.execute("SELECT 1 FROM policies WHERE policy_digest=?", (policy_digest,)).fetchone():
            return
        routes = [{"route_id": r["route_id"], "audience": r["audience"], "binding": binding(r),
                   "enabled": r["enabled"], "classes": r["allowed_classes"], "approval": r["approval"]}
                  for r in policy["routes"]]
        self.db.execute("INSERT INTO policies VALUES (?,?)", (policy_digest, encode(routes)))

    def authorized(self, route, episode, severity, policy, now):
        approval = route["approval"]
        if not (route["enabled"] and severity in route["allowed_classes"] and binding(route)
                and route["primary"]["profile_id"] == "fake-primary-v1"
                and approval["reference"] and approval["approver"]
                and timestamp(approval["approved_at"]) <= now < timestamp(approval["expires_at"])):
            return False
        if route["audience"] == "family":
            if severity == "LOW" or (severity == "UNCERTAIN" and not episode["sustained_unknown"]):
                return False
        return not any(rule["scope_id"] in {episode["host_id"], episode["service_id"], "semantic"}
                       and severity in rule["classes"] and now < timestamp(rule["expires_at"])
                       for rule in policy["suppression"])

    def current_resolution(self, episode, slot):
        return episode["state"] == "RESOLVED" and episode["revision"] == slot and self.db.execute(
            """SELECT 1 FROM heads h JOIN transitions t ON t.episode_id=h.episode_id
               WHERE h.fingerprint=? AND h.episode_id=? AND t.revision=?
               AND t.state='RESOLVED' AND t.evidence IS NOT NULL""",
            (episode["fingerprint"], episode["episode_id"], slot)).fetchone() is not None

    def select(self, episode, route, kind, slot, policy, now, boot, mono):
        eid, rid = episode["episode_id"], route["route_id"]
        severity = "RECOVERY" if kind == "RESOLVED" else episode["severity"]
        key = digest(f"pulse-notify-v1\n{eid}\n{rid}\n{kind}\n{slot}")
        original = self.db.execute("SELECT binding FROM notices WHERE notification_key=?", (key,)).fetchone()
        if original:
            if original["binding"] != binding(route):
                self.record(episode, rid, kind, slot, policy, "SLOT_ALREADY_BOUND")
            return
        if kind == "RESOLVED" and not self.current_resolution(episode, slot):
            self.record(episode, rid, kind, slot, policy, "SUPERSEDED")
            return
        if not self.authorized(route, episode, severity, policy, now):
            self.record(episode, rid, kind, slot, policy, "ROUTE_BLOCKED")
            return
        expiry = (episode["changed_at"] if kind == "RESOLVED" else now) + (
            300 if kind in {"UPDATE", "CURRENT_STATUS", "RECOVERING"} else 900)
        if now >= expiry:
            self.record(episode, rid, kind, slot, policy, "TTL_EXPIRED")
            return
        primary = route["primary"]
        cap = policy[route["audience"] + "_cap_per_10min"]
        # Budgets belong to logical intents. Across boot boundaries, hold prior
        # reservations for the first ten minutes of observed monotonic uptime.
        count = self.db.execute(
            """SELECT count(*) FROM notices WHERE audience=? AND destination_digest=? AND
            ((boot_id=? AND created_mono>?) OR (boot_id<>? AND
             (? - (SELECT min(mono) FROM evaluations WHERE boot_id=?) < 600 OR created_at>?)))""",
            (route["audience"], primary["destination_digest"], boot, mono - 600,
             boot, mono, boot, now - 600)).fetchone()[0]
        reserved = kind == "RESOLVED" or (kind == "OPEN" and severity == "CRITICAL")
        if count >= cap - (0 if reserved else 1):
            self.record(episode, rid, kind, slot, policy, "RATE_LIMITED")
            return
        if self.db.execute(
                "SELECT count(*) FROM notices WHERE state IN ('QUEUED','RETRY_WAIT','IN_FLIGHT','UNKNOWN')"
                ).fetchone()[0] >= 10000:
            raise RuntimeError("OUTBOX_SATURATED")
        self.db.execute(
            """INSERT INTO notices(notification_key,episode_id,route_id,audience,binding,destination_digest,
               policy_digest,kind,slot,severity,incident_revision,state,created_at,expires_at,boot_id,created_mono)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,'QUEUED',?,?,?,?)""",
            (key, eid, rid, route["audience"], binding(route), primary["destination_digest"], revision(policy),
             kind, slot, severity, episode["revision"], now, expiry, boot, mono))

    def route_event(self, episode, policy, now, boot, mono, kind, slot):
        for route in policy["routes"]:
            self.select(episode, route, kind, slot, policy, now, boot, mono)

    def status(self, episode, policy, now, boot, mono):
        for route in policy["routes"]:
            if not self.authorized(route, episode, episode["severity"], policy, now):
                continue
            previous = self.db.execute(
                """SELECT 1 FROM notices WHERE episode_id=? AND route_id=? AND binding=?
                   AND state NOT IN ('CANCELLED','EXPIRED','FAILED') LIMIT 1""",
                (episode["episode_id"], route["route_id"], binding(route))).fetchone()
            if not previous:
                self.select(episode, route, "CURRENT_STATUS", 0, policy, now, boot, mono)

    def resolve(self, episode, policy, now, boot, mono, reached=None):
        bindings = [reached] if reached is not None else [r[0] for r in self.db.execute(
            """SELECT DISTINCT a.binding FROM receipts r JOIN attempts a USING(attempt_id)
               JOIN notices n USING(notification_key)
               WHERE n.episode_id=? AND r.outcome IN ('ACCEPTED','CONFIRMED') AND n.kind<>'RESOLVED'""",
            (episode["episode_id"],))]
        for retained in bindings:
            rid = json.loads(retained)[0]
            route = next((r for r in policy["routes"] if r["route_id"] == rid), None)
            if route and binding(route) == retained:
                self.select(episode, route, "RESOLVED", episode["revision"], policy, now, boot, mono)
            else:
                self.record(episode, rid, "RESOLVED", episode["revision"], policy, "BINDING_CHANGED")

    def disposition(self, notice, episode, policy, now):
        if notice["kind"] == "RESOLVED" and not self.current_resolution(episode, notice["slot"]):
            return "CANCELLED"
        if episode["state"] == "RESOLVED" and notice["kind"] != "RESOLVED":
            return "CANCELLED"
        if now >= notice["expires_at"]:
            return "EXPIRED"
        route = next((r for r in policy["routes"] if r["route_id"] == notice["route_id"]), None)
        if not route or binding(route) != notice["binding"] or not self.authorized(
                route, episode, notice["severity"], policy, now):
            return "CANCELLED"
        return None

    def claim(self, policy, now, boot, mono, max_attempts):
        pending = self.db.execute(
            """SELECT * FROM notices WHERE state IN ('QUEUED','RETRY_WAIT') ORDER BY rowid""").fetchall()
        for row in pending:
            key = row["notification_key"]
            episode = self.db.execute("SELECT * FROM episodes WHERE episode_id=?", (row["episode_id"],)).fetchone()
            disposition = self.disposition(row, episode, policy, now)
            if row["attempts"] >= max_attempts and not disposition:
                disposition = "FAILED"
            if disposition:
                self.db.execute("UPDATE notices SET state=? WHERE notification_key=?", (disposition, key))
                continue
            if row["state"] == "RETRY_WAIT":
                if row["retry_boot"] != boot:
                    delay = 10 if row["attempts"] == 1 else 30
                    self.db.execute("UPDATE notices SET retry_boot=?,retry_mono=? WHERE notification_key=?",
                                    (boot, mono + delay + int(key[-2:], 16) % 3, key))
                    continue
                if mono < row["retry_mono"]:
                    continue
            if self.db.execute(
                """SELECT 1 FROM notices WHERE route_id=? AND (state='IN_FLIGHT' OR
                   (episode_id=? AND kind='OPEN' AND state IN ('QUEUED','RETRY_WAIT') AND notification_key<>?))""",
                (row["route_id"], row["episode_id"], key)).fetchone():
                continue
            claim = Claim(str(uuid.uuid4()), key, row["route_id"], row["audience"], row["kind"],
                          row["severity"], row["attempts"] + 1)
            self.db.execute("INSERT INTO attempts VALUES (?,?,?,?,?,NULL,NULL)",
                            (claim.attempt_id, key, claim.ordinal, row["binding"], revision(policy)))
            self.db.execute("UPDATE notices SET state='IN_FLIGHT', attempts=? WHERE notification_key=?",
                            (claim.ordinal, key))
            return claim
        return None

    def complete(self, claim, outcome, policy, now, boot, mono, max_attempts, provider_ref):
        attempt = self.db.execute("SELECT * FROM attempts WHERE attempt_id=?", (claim.attempt_id,)).fetchone()
        if not attempt or attempt["notification_key"] != claim.notification_key or attempt["ordinal"] != claim.ordinal:
            raise ValueError("UNMATCHED_RECEIPT")
        key = claim.notification_key
        notice = self.db.execute("SELECT * FROM notices WHERE notification_key=?", (key,)).fetchone()
        episode = self.db.execute("SELECT * FROM episodes WHERE episode_id=?", (notice["episode_id"],)).fetchone()
        if outcome not in {"ACCEPTED","CONFIRMED","SAFE_RETRY","FAILED","UNKNOWN"}:
            outcome = "UNKNOWN"
        if outcome in {"ACCEPTED","CONFIRMED"} and provider_ref != "fake:" + claim.attempt_id:
            outcome = "UNKNOWN"
        prior = attempt["outcome"]
        if prior is not None and not (prior == "UNKNOWN" and outcome in {"ACCEPTED","CONFIRMED"}
                                      or prior == "ACCEPTED" and outcome == "CONFIRMED"):
            if prior != outcome:
                self.record(episode, notice["route_id"], notice["kind"], notice["slot"], policy, "RECEIPT_CONFLICT")
            return
        disposition = outcome
        if outcome == "SAFE_RETRY":
            disposition = self.disposition(notice, episode, policy, now)
            if not disposition:
                delay = (10 if claim.ordinal == 1 else 30) + int(key[-2:], 16) % 3
                if now + delay >= notice["expires_at"]:
                    disposition = "EXPIRED"
                elif claim.ordinal >= max_attempts:
                    disposition = "FAILED"
                else:
                    disposition = "RETRY_WAIT"
                    self.db.execute("UPDATE notices SET retry_boot=?,retry_mono=? WHERE notification_key=?",
                                    (boot, mono + delay, key))
        self.db.execute("UPDATE attempts SET outcome=?,provider_ref=? WHERE attempt_id=?",
                        (outcome, provider_ref if outcome in {"ACCEPTED","CONFIRMED"} else None, claim.attempt_id))
        self.db.execute("INSERT OR IGNORE INTO receipts VALUES (?,?,?,?)",
                        (claim.attempt_id, outcome, provider_ref if outcome in {"ACCEPTED","CONFIRMED"} else None, now))
        self.db.execute("UPDATE notices SET state=? WHERE notification_key=?", (disposition, key))
        if prior != "ACCEPTED" and outcome in {"ACCEPTED","CONFIRMED"} and notice["kind"] != "RESOLVED":
            if episode["state"] == "RESOLVED":
                self.resolve(episode, policy, now, boot, mono, reached=attempt["binding"])
