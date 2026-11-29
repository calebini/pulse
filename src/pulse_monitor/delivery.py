"""Durable recipient selection, primary attempts and normalized receipts."""

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import uuid

from .config import FAKE_PROFILE, LIVE_OPENCLAW_PROFILE, OPENCLAW_PROFILES, OVERDUE_OPENCLAW_PROFILE, validate_contract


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
    request: dict | None = None


class FakePrimaryTransport:
    """Deterministic local simulation. No destination, credential or network adapter."""

    profile = FAKE_PROFILE
    label = "FAKE"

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


# Additive tables also open existing v1 stores. Deleting their owner retires the audit.
TRANSPORT_SCHEMA = """
CREATE TABLE IF NOT EXISTS notice_payloads (
    notification_key TEXT PRIMARY KEY REFERENCES notices ON DELETE CASCADE,
    message TEXT NOT NULL, payload_digest TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS transport_attempts (
    attempt_id TEXT PRIMARY KEY REFERENCES attempts ON DELETE CASCADE,
    request TEXT NOT NULL, attempt TEXT NOT NULL, receipt TEXT
);
"""


def render_message(episode_id, audience, kind, severity):
    if kind == "RESOLVED":
        text = "Cortext1 reminder service has passed recovery checks."
    elif severity == "UNCERTAIN":
        text = "Cortext1 reminder delivery cannot currently be verified. Please check reminders manually."
    else:
        text = "Cortext1 reminders may be interrupted. Please check reminders manually."
    prefix = f"{kind}. " if audience == "operator" else ""
    return f"{prefix}{text} Reference {episode_id[:8]}."


OPERATOR_MESSAGES = {
    "reminder": {
        "OPEN": "A Spine WhatsApp reminder is at least two minutes overdue.",
        "RESOLVED": "Spine recorded provider handoff for all reminders in this overdue incident.",
    },
    "worker": {
        "OPEN": "The Spine worker has been down for at least two minutes.",
        "CURRENT_STATUS": "The Spine worker has also been down for at least two minutes.",
        "RESOLVED": "The Spine worker is running and ready again.",
    },
    "combined": {
        "RESOLVED": "The Spine worker is running and ready again. All overdue reminders have recorded provider handoffs.",
    },
}


def overdue_message(episode_id, kind, subject="reminder"):
    label = "UPDATE" if kind == "CURRENT_STATUS" else kind
    return f"{label}. {OPERATOR_MESSAGES[subject][kind]} Reference {episode_id[:8]}."


def _operator_subject(episode, kind):
    context = json.loads(episode["context"])
    if kind == "CURRENT_STATUS":
        return "worker"
    if kind == "RESOLVED" and context.get("worker_affected"):
        return "combined" if context.get("had_reminders") and not context.get("cancelled") else "worker"
    return context.get("opening_subject", "reminder")


MAX_OUTSTANDING_ROWS = 10000
MAX_OUTSTANDING_BYTES = 64 * 1024 * 1024
_OUTSTANDING = "state IN ('QUEUED','RETRY_WAIT','IN_FLIGHT','UNKNOWN')"
# Reserve text bytes, both boot IDs, and 256 bytes for the remaining bounded
# state, ordinals, timestamps and record header, including future retry fields.
_INTENT_BYTES = """(length(CAST(notification_key || episode_id || route_id || audience || binding ||
                   destination_digest || policy_digest || kind || severity || boot_id || boot_id AS BLOB)) + coalesce((SELECT length(message) + length(payload_digest) FROM notice_payloads p
                   WHERE p.notification_key=notices.notification_key), 0) + 256)"""


class Delivery:
    def __init__(self, connection, profile):
        self.profile = profile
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
                and route["primary"]["profile_id"] == self.profile
                and approval["reference"] and approval["approver"]
                and timestamp(approval["approved_at"]) <= now < timestamp(approval["expires_at"])):
            return False
        if route["audience"] == "family":
            if severity == "LOW" or (severity == "UNCERTAIN" and not episode["sustained_unknown"]):
                return False
        suppressed = {rule["scope_id"] for rule in policy["suppression"]
                      if severity in rule["classes"] and now < timestamp(rule["expires_at"])}
        if not suppressed:
            return True
        if suppressed.intersection((episode["host_id"], episode["service_id"])):
            return False
        contributors = json.loads(episode["context"]).get("conditions", [])
        relevant = [c for c in contributors if c["status"] != "SATISFACTORY"] or contributors
        if not relevant:
            return "semantic" not in suppressed
        return any(c["condition_class"] not in suppressed and c["scope_id"] not in suppressed for c in relevant)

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
        if self.profile == LIVE_OPENCLAW_PROFILE:
            # The isolated trial store admits one opening and one resolution, including across restarts.
            if kind not in {"OPEN", "RESOLVED"} or self.db.execute(
                    "SELECT 1 FROM trial_slots WHERE kind=? OR episode_id<>?", (kind, eid)).fetchone():
                self.record(episode, rid, kind, slot, policy, "TRIAL_SLOT_BLOCKED")
                return
        primary = route["primary"]
        cap = policy[route["audience"] + "_cap_per_10min"]
        # Budgets belong to logical intents. Across boot boundaries, hold prior
        # reservations for the first ten minutes of observed monotonic uptime.
        count = self.db.execute(
            """SELECT count(*) FROM notices WHERE audience=? AND destination_digest=? AND
            ((boot_id=? AND created_mono>?) OR (boot_id<>? AND
             (? - coalesce((SELECT min(mono) FROM evaluations WHERE boot_id=?),0) < 600 OR created_at>?)))""",
            (route["audience"], primary["destination_digest"], boot, mono - 600,
             boot, mono, boot, now - 600)).fetchone()[0]
        reserved = kind == "RESOLVED" or (kind == "OPEN" and severity == "CRITICAL")
        if count >= cap - (0 if reserved else 1):
            self.record(episode, rid, kind, slot, policy, "RATE_LIMITED")
            return
        self.db.execute(
            """INSERT INTO notices(notification_key,episode_id,route_id,audience,binding,destination_digest,
               policy_digest,kind,slot,severity,incident_revision,state,created_at,expires_at,boot_id,created_mono)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,'QUEUED',?,?,?,?)""",
            (key, eid, rid, route["audience"], binding(route), primary["destination_digest"], revision(policy),
             kind, slot, severity, episode["revision"], now, expiry, boot, mono))

        if self.profile in OPENCLAW_PROFILES:
            if self.profile == OVERDUE_OPENCLAW_PROFILE:
                message = overdue_message(eid, kind, _operator_subject(episode, kind))
            else:
                message = render_message(eid, route["audience"], kind, severity)
            if self.profile == LIVE_OPENCLAW_PROFILE:
                self.db.execute("INSERT INTO trial_slots VALUES (?,?)", (kind, eid))
                message = "Operator trial. " + message
            self.db.execute("INSERT INTO notice_payloads VALUES (?,?,?)", (key, message, digest(message)))
        self.enforce_capacity()

    def enforce_capacity(self):
        count, size = self.db.execute(
            f"SELECT count(*),coalesce(sum({_INTENT_BYTES}),0) FROM notices WHERE {_OUTSTANDING}").fetchone()
        if count <= MAX_OUTSTANDING_ROWS and size <= MAX_OUTSTANDING_BYTES:
            return
        candidates = self.db.execute(
            f"""SELECT *, {_INTENT_BYTES} AS size FROM notices
                WHERE kind='UPDATE' AND state='QUEUED' AND attempts=0 ORDER BY rowid""")
        for row in candidates:
            self.db.execute("UPDATE notices SET state='CANCELLED' WHERE notification_key=?", (row["notification_key"],))
            self.db.execute("INSERT OR IGNORE INTO decisions VALUES (?,?,?,?,?,?)",
                            (row["episode_id"], row["route_id"], "UPDATE", row["slot"],
                             row["policy_digest"], "QUEUE_PRESSURE"))
            count -= 1
            size -= row["size"]
            if count <= MAX_OUTSTANDING_ROWS and size <= MAX_OUTSTANDING_BYTES:
                return
        raise RuntimeError("OUTBOX_SATURATED")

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

    def periodic(self, episode, policy, now, boot, mono, baseline):
        """Coalesce missed intervals and reserve each committed update slot once."""
        for route in policy["routes"]:
            interval = policy[route["audience"] + "_update_seconds"]
            if mono - baseline < interval:
                continue
            previous = self.db.execute(
                """SELECT max(slot) AS last_slot,
                          max(CASE WHEN boot_id=? THEN created_mono END) AS last_update
                   FROM notices WHERE episode_id=? AND route_id=? AND kind='UPDATE'""",
                (boot, episode["episode_id"], route["route_id"])).fetchone()
            if previous["last_update"] is not None and mono - previous["last_update"] < interval:
                continue
            self.select(episode, route, "UPDATE", (previous["last_slot"] or 0) + 1,
                        policy, now, boot, mono)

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
        if notice["kind"] == "UPDATE" and episode["state"] != "OPEN":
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

    def claim(self, policy, now, boot, mono, max_attempts, provenance):
        pending = self.db.execute(
            """SELECT * FROM notices WHERE state IN ('QUEUED','RETRY_WAIT')
               ORDER BY CASE WHEN kind='OPEN' AND severity='CRITICAL' THEN 0
                             WHEN kind='UPDATE' THEN 2 ELSE 1 END,rowid""").fetchall()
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
            attempt_id = str(uuid.uuid4())
            ordinal = row["attempts"] + 1
            self.db.execute("INSERT INTO attempts VALUES (?,?,?,?,?,NULL,NULL)",
                            (attempt_id, key, ordinal, row["binding"], revision(policy)))
            request = None
            if self.profile in OPENCLAW_PROFILES:
                request = self.record_request(row, attempt_id, ordinal, revision(policy), now, provenance)
            claim = Claim(attempt_id, key, row["route_id"], row["audience"], row["kind"],
                          row["severity"], ordinal, request)
            self.db.execute("UPDATE notices SET state='IN_FLIGHT', attempts=? WHERE notification_key=?",
                            (claim.ordinal, key))
            return claim
        return None

    def record_request(self, row, attempt_id, ordinal, policy_digest, now, provenance):
        payload = self.db.execute("SELECT * FROM notice_payloads WHERE notification_key=?",
                                  (row["notification_key"],)).fetchone()
        stamp = datetime.fromtimestamp(now, timezone.utc).isoformat().replace("+00:00", "Z")
        basis = provenance["basis"] if self.profile in (LIVE_OPENCLAW_PROFILE, OVERDUE_OPENCLAW_PROFILE) else "SYNTHETIC"
        common = dict(version="1.0.0", created_at=stamp, correlation_id="incident:" + row["episode_id"],
                      provenance=dict(provenance, component="monitor", basis=basis, build_id=self.profile),
                      notification_key=row["notification_key"], policy_digest=policy_digest, route_id=row["route_id"])
        attempt_ref = "delivery-attempt:" + attempt_id
        request = dict(common, contract="pulse.transport-request", id="request:" + attempt_id, attempt_ref=attempt_ref,
                       binding_profile=self.profile, audience=row["audience"], deadline_ms=10000,
                       message=payload["message"], payload_digest=payload["payload_digest"])
        validate_contract(request, "transport-request")
        encoded = encode(request)
        attempt = dict(common, contract="pulse.delivery-attempt", id=attempt_ref, ordinal=ordinal,
                       notification_ref="outbox:" + row["notification_key"].split(":")[1],
                       request_digest=digest(encoded), adapter_profile=self.profile, started_at=stamp,
                       outcome="IN_FLIGHT", reason_code="CLAIM_COMMITTED")
        validate_contract(attempt, "delivery-attempt")
        self.db.execute("INSERT INTO transport_attempts VALUES (?,?,?,NULL)", (attempt_id, encoded, encode(attempt)))
        return request

    def complete(self, claim, outcome, policy, now, boot, mono, max_attempts, provider_ref, receipt=None):
        attempt = self.db.execute("SELECT * FROM attempts WHERE attempt_id=?", (claim.attempt_id,)).fetchone()
        if not attempt or attempt["notification_key"] != claim.notification_key or attempt["ordinal"] != claim.ordinal:
            raise ValueError("UNMATCHED_RECEIPT")
        key = claim.notification_key
        notice = self.db.execute("SELECT * FROM notices WHERE notification_key=?", (key,)).fetchone()
        episode = self.db.execute("SELECT * FROM episodes WHERE episode_id=?", (notice["episode_id"],)).fetchone()
        if outcome not in {"ACCEPTED","CONFIRMED","SAFE_RETRY","FAILED","UNKNOWN"}:
            outcome = "UNKNOWN"
        audit = None
        if json.loads(attempt["binding"])[2] in OPENCLAW_PROFILES:
            audit = self.db.execute("SELECT * FROM transport_attempts WHERE attempt_id=?", (claim.attempt_id,)).fetchone()
            if receipt is None or not audit:
                raise ValueError("UNMATCHED_RECEIPT")
            validate_contract(receipt, "delivery-receipt")
            request = json.loads(audit["request"])
            if (any(receipt[k] != request[k] for k in ("attempt_ref", "notification_key", "route_id", "correlation_id"))
                    or outcome != receipt["outcome"] or provider_ref != receipt.get("provider_ref")
                    or (provider_ref and digest(provider_ref) != receipt["provider_ref_digest"])):
                raise ValueError("UNMATCHED_RECEIPT")
        elif receipt is not None:
            raise ValueError("UNMATCHED_RECEIPT")
        elif outcome in {"ACCEPTED","CONFIRMED"} and provider_ref != "fake:" + claim.attempt_id:
            outcome = "UNKNOWN"
        prior = attempt["outcome"]
        if prior is not None and not (prior == "UNKNOWN" and outcome in {"ACCEPTED","CONFIRMED"}
                                      or prior == "ACCEPTED" and outcome == "CONFIRMED"):
            if prior != outcome:
                self.record(episode, notice["route_id"], notice["kind"], notice["slot"], policy, "RECEIPT_CONFLICT")
            return
        if audit is not None:
            record = json.loads(audit["attempt"])
            record.update(outcome=outcome, reason_code=receipt["reason_code"], finished_at=receipt["received_at"],
                          receipt_ref=receipt["id"])
            validate_contract(record, "delivery-attempt")
            self.db.execute("UPDATE transport_attempts SET attempt=?,receipt=? WHERE attempt_id=?",
                            (encode(record), encode(receipt), claim.attempt_id))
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
