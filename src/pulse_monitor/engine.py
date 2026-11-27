"""Synthetic standalone Monitor state machine. Caller holds the singleton lock."""

from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sqlite3
from time import monotonic
import uuid

from . import conditions
from .config import FAKE_PROFILE, LIVE_OPENCLAW_PROFILE, OPENCLAW_PROFILES
from .openclaw import LiveOpenClawTransport, LocalOpenClawTransport
from .delivery import DELIVERY_SCHEMA, TRANSPORT_SCHEMA, Claim, Delivery, FakePrimaryTransport, digest, encode, revision, timestamp


SCHEMA = """
CREATE TABLE IF NOT EXISTS episodes (
    episode_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, host_id TEXT NOT NULL,
    service_id TEXT NOT NULL, state TEXT NOT NULL, revision INTEGER NOT NULL,
    severity TEXT NOT NULL, operational TEXT NOT NULL, created_at REAL NOT NULL,
    changed_at REAL NOT NULL, sustained_unknown INTEGER NOT NULL DEFAULT 0,
    context TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS active_episode ON episodes(fingerprint) WHERE state<>'RESOLVED';
CREATE TABLE IF NOT EXISTS heads (
    fingerprint TEXT PRIMARY KEY, episode_id TEXT NOT NULL REFERENCES episodes
);
CREATE TABLE IF NOT EXISTS transitions (
    episode_id TEXT NOT NULL REFERENCES episodes, revision INTEGER NOT NULL, state TEXT NOT NULL,
    reason TEXT NOT NULL, changed_at REAL NOT NULL, snapshot_id TEXT NOT NULL,
    evidence TEXT, inventory TEXT NOT NULL, config_digest TEXT NOT NULL,
    PRIMARY KEY(episode_id,revision)
);
CREATE TABLE IF NOT EXISTS evaluations (
    boot_id TEXT NOT NULL, seq INTEGER NOT NULL, snapshot_id TEXT NOT NULL UNIQUE,
    mono REAL NOT NULL, at REAL NOT NULL, input_digest TEXT NOT NULL, snapshot TEXT NOT NULL,
    assessments TEXT NOT NULL, probes TEXT NOT NULL, result TEXT, published INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(boot_id,seq)
);
CREATE TABLE IF NOT EXISTS progress_tokens (
    episode_id TEXT NOT NULL REFERENCES episodes, binding_digest TEXT NOT NULL, check_id TEXT NOT NULL,
    token TEXT NOT NULL, PRIMARY KEY(episode_id,binding_digest,check_id,token)
);
CREATE TABLE IF NOT EXISTS inventories (
    config_digest TEXT PRIMARY KEY, service_routes TEXT NOT NULL, source_bindings TEXT NOT NULL
);
"""


def _stamp(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat().replace("+00:00", "Z")


def _severity(snapshot):
    if snapshot["operational"] == "DOWN" or snapshot["service_delivery"] == "UNAVAILABLE":
        return "CRITICAL"
    if snapshot["service_delivery"] == "PARTIAL":
        return "IMPACT"
    if (snapshot["quality"] != "FRESH" or snapshot["readiness"] == "UNKNOWN" or snapshot["liveness"] == "UNKNOWN"
            or snapshot["service_delivery"] == "UNKNOWN"):
        return "UNCERTAIN"
    if snapshot["operational"] != "UP" or snapshot["readiness"] != "READY":
        return "LOW"
    return None


def _public(episode):
    return {key: episode[key] for key in ("episode_id", "fingerprint", "host_id", "service_id",
                                         "revision", "state", "severity", "operational")}


class Engine:
    def __init__(self, path, *, initialize=True, primary_profile=FAKE_PROFILE):
        if primary_profile not in (FAKE_PROFILE, *OPENCLAW_PROFILES):
            raise ValueError("UNSUPPORTED_PRIMARY")
        location = path if initialize else Path(path).absolute().as_uri() + "?mode=rw"
        self.sender = None
        self.pending_send = None
        self.db = sqlite3.connect(location, uri=not initialize, timeout=1, isolation_level=None)
        try:
            self.db.row_factory = sqlite3.Row
            self.db.execute("PRAGMA foreign_keys=ON")
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=FULL")
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1):
                raise ValueError("UNSUPPORTED_STATE_VERSION")
            if version == 1:
                trial_store = self.db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='trial_slots'").fetchone()
                if bool(trial_store) != (primary_profile == LIVE_OPENCLAW_PROFILE):
                    raise ValueError("TRIAL_STORE_PROFILE_MISMATCH")
            if version == 0:
                if not initialize or self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
                    raise ValueError("UNRECOGNIZED_STATE")
                trial_schema = ("CREATE TABLE trial_slots (kind TEXT PRIMARY KEY, episode_id TEXT NOT NULL);"
                                if primary_profile == LIVE_OPENCLAW_PROFILE else "")
                self.db.executescript("BEGIN IMMEDIATE;" + SCHEMA + DELIVERY_SCHEMA + trial_schema
                                      + "PRAGMA user_version=1; COMMIT;")
            self.db.executescript(TRANSPORT_SCHEMA)
            self.delivery = Delivery(self.db, primary_profile)
            # Lock ownership guarantees that outstanding claims belonged to an interrupted run.
            with self.transaction():
                self.db.execute("""INSERT OR IGNORE INTO receipts
                                   SELECT attempt_id,'UNKNOWN',NULL,NULL FROM attempts WHERE outcome IS NULL""")
                for row in self.db.execute("""SELECT t.attempt_id,t.attempt FROM transport_attempts t
                                              JOIN attempts a USING(attempt_id) WHERE a.outcome IS NULL""").fetchall():
                    record = json.loads(row["attempt"])
                    record.update(outcome="UNKNOWN", reason_code="INTERRUPTED_ATTEMPT")
                    self.db.execute("UPDATE transport_attempts SET attempt=? WHERE attempt_id=?",
                                    (encode(record), row["attempt_id"]))
                self.db.execute("UPDATE attempts SET outcome='UNKNOWN' WHERE outcome IS NULL")
                self.db.execute("UPDATE notices SET state='UNKNOWN' WHERE state='IN_FLIGHT'")
                for row in self.db.execute("SELECT episode_id,context FROM episodes WHERE state='RECOVERING'").fetchall():
                    context = json.loads(row["context"])
                    context.update(window=[], floor=context["highwater"].copy())
                    self.db.execute("UPDATE episodes SET context=? WHERE episode_id=?",
                                    (encode(context), row["episode_id"]))
        except BaseException:
            self.db.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self.sender is not None:
            self.sender.shutdown(wait=True)
        self.db.close()

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def next_sequence(self, boot_id):
        return self.db.execute("SELECT COALESCE(max(seq),0)+1 FROM evaluations WHERE boot_id=?",
                               (boot_id,)).fetchone()[0]

    def incidents(self):
        return [_public(row) for row in self.db.execute("SELECT * FROM episodes ORDER BY rowid")]

    def outbox(self):
        return [dict(row) for row in self.db.execute(
            """SELECT notification_key, episode_id, route_id, audience, kind, slot, severity,
               state, attempts FROM notices ORDER BY rowid""")]

    def pending_publications(self):
        for row in self.db.execute(
                "SELECT snapshot,assessments,result FROM evaluations WHERE published=0 ORDER BY rowid"):
            result = json.loads(row["result"])
            refs = ["incident:" + result["episode_id"]] if result else []
            yield {"snapshot": json.loads(row["snapshot"]), "assessments": json.loads(row["assessments"]),
                   "incident_refs": refs}

    def mark_published(self, boot_id, sequence):
        with self.transaction():
            result = self.db.execute("UPDATE evaluations SET published=1 WHERE boot_id=? AND seq=?",
                                     (boot_id, sequence))
            if not result.rowcount:
                raise ValueError("MISSING_EVALUATION")

    def observe(self, *, config, policy, snapshot, assessments, progress, required_sources,
                binding_digest, now, monotonic, boot_id, probes=()):
        at, mono = timestamp(now), float(monotonic)
        if not math.isfinite(mono) or mono < 0 or snapshot["boot_id"] != boot_id:
            raise ValueError("INVALID_EVALUATION_CLOCK")
        seq = snapshot["evaluation_sequence"]
        inputs = digest(encode([snapshot, assessments, probes, progress, list(required_sources),
                                binding_digest, revision(config), revision(policy), at, mono]))
        with self.transaction():
            previous = self.db.execute("SELECT * FROM evaluations WHERE boot_id=? AND seq=?",
                                       (boot_id, seq)).fetchone()
            if previous:
                if previous["input_digest"] != inputs:
                    raise ValueError("EVALUATION_CONFLICT")
                return json.loads(previous["result"])
            if self.next_sequence(boot_id) != seq:
                raise ValueError("EVALUATION_OUT_OF_ORDER")
            prior = self.db.execute("SELECT boot_id,mono,at FROM evaluations ORDER BY rowid DESC LIMIT 1").fetchone()
            if prior and ((prior["boot_id"] == boot_id and mono < prior["mono"])
                          or (prior["boot_id"] != boot_id and (seq != 1 or at <= prior["at"]))):
                raise ValueError("EVALUATION_CLOCK_REGRESSED")
            if (prior and prior["boot_id"] == boot_id and abs((at-prior["at"]) - (mono-prior["mono"])) > 2
                    and "CLOCK_UNTRUSTED" not in snapshot["reason_codes"]):
                raise ValueError("EVALUATION_CLOCK_DIVERGED")
            self.delivery.retain_policy(policy)
            config_digest = revision(config)
            if not self.db.execute("SELECT 1 FROM inventories WHERE config_digest=?", (config_digest,)).fetchone():
                bindings = [{**{k: b[k] for k in ("check_id", "profile_id", "unit_name") if k in b},
                             "digest": digest(encode(b))} for b in config["source_bindings"]]
                self.db.execute("INSERT INTO inventories VALUES (?,?,?)",
                                (config_digest, encode(config["service_routes"]), encode(bindings)))
            self.db.execute(
                "INSERT INTO evaluations(boot_id,seq,snapshot_id,mono,at,input_digest,snapshot,assessments,probes) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (boot_id, seq, snapshot["id"], mono, at, inputs, encode(snapshot), encode(assessments), encode(probes)))
            result = self._apply(config, policy, snapshot, assessments, progress, sorted(set(required_sources)),
                                 binding_digest, at, mono, boot_id, probes)
            committed = dict(snapshot)
            if result is not None:
                committed["operational"] = result["operational"]
                if committed["operational"] != snapshot["operational"] and len(snapshot["reason_codes"]) < 32:
                    reason = ("VERIFIED_RECOVERY_PENDING" if result["state"] == "RECOVERING"
                              else "PRIOR_IMPAIRMENT_RETAINED")
                    committed["reason_codes"] = sorted(set(snapshot["reason_codes"]) | {reason})
            self.db.execute("UPDATE evaluations SET result=?,snapshot=? WHERE boot_id=? AND seq=?",
                            (encode(result), encode(committed), boot_id, seq))
            return result

    def _new(self, fingerprint, snapshot, severity, now):
        eid = str(uuid.uuid4())
        context = {"affected": [], "window": [], "highwater": {}, "floor": {}, "policy": None}
        self.db.execute(
            """INSERT INTO episodes(episode_id,fingerprint,host_id,service_id,state,revision,severity,
               operational,created_at,changed_at,context) VALUES (?,?,?,?,'PENDING',0,?,?,?,?,?)""",
            (eid, fingerprint, snapshot["host_id"], snapshot["service_id"], severity,
             snapshot["operational"], now, now, encode(context)))
        self.db.execute(
            """UPDATE notices SET state='CANCELLED' WHERE kind='RESOLVED'
               AND state IN ('QUEUED','RETRY_WAIT') AND episode_id IN
               (SELECT episode_id FROM episodes WHERE fingerprint=? AND episode_id<>?)""",
            (fingerprint, eid))
        self.db.execute("INSERT OR REPLACE INTO heads VALUES (?,?)", (fingerprint, eid))
        return dict(self.db.execute("SELECT * FROM episodes WHERE episode_id=?", (eid,)).fetchone())

    def _transition(self, episode, state, reason, snapshot, now, inventory, evidence=None):
        episode.update(state=state, revision=episode["revision"] + 1, changed_at=now)
        self.db.execute(
            "UPDATE episodes SET state=?,revision=?,changed_at=?,severity=?,operational=? WHERE episode_id=?",
            (state, episode["revision"], now, episode["severity"], episode["operational"], episode["episode_id"]))
        self.db.execute("INSERT INTO transitions VALUES (?,?,?,?,?,?,?,?,?)",
                        (episode["episode_id"], episode["revision"], state, reason, now, snapshot["id"],
                         encode(evidence) if evidence else None, encode(inventory),
                         snapshot["provenance"]["config_digest"]))

    def _apply(self, config, policy, snapshot, assessments, progress, sources, identity, now, mono, boot, probes):
        host, service = snapshot["host_id"], snapshot["service_id"]
        # Keep the existing service-wide fingerprint and notification budget for every contributor.
        fp = digest(f"pulse-fp-v1\n{host}\n{service}\nsemantic\n{service}")
        head = self.db.execute("SELECT e.* FROM heads h JOIN episodes e USING(episode_id) WHERE h.fingerprint=?",
                               (fp,)).fetchone()
        episode = dict(head) if head else None
        severity = _severity(snapshot)
        samples = conditions.observations(config["source_bindings"], probes, assessments, snapshot)
        if severity is None and any(status == "FAILING" for status, *_ in samples.values()):
            severity = "LOW"
        if severity is None and (not episode or episode["state"] == "RESOLVED"):
            return None
        new = not episode
        if episode and episode["state"] == "RESOLVED":
            # Prefer same-boot monotonic age. Reboot or a backwards wall
            # discontinuity cannot reopen budgets by manufacturing elapsed time.
            c = json.loads(episode["context"])
            elapsed = mono - c["changed_mono"] if c["changed_boot"] == boot else now - episode["changed_at"]
            new = elapsed > 300
        if new:
            episode = self._new(fp, snapshot, severity, now)
        context = json.loads(episode["context"])
        previous_conditions = context.get("conditions")
        if previous_conditions is None:
            previous_conditions = [] if new else conditions.retained(self.db, episode["episode_id"])
        contributors = conditions.merge(previous_conditions, samples, snapshot)
        context["conditions"] = contributors
        episode["context"] = encode(context)  # Routing evaluates the same contributors as this transition.
        state, eid = episode["state"], episode["episode_id"]
        gap_budget = (config["poll_interval_ms"] + config["cycle_deadline_ms"]) / 1000
        missed = ("last_mono" in context and
                  (context["boot"] != boot or mono - context["last_mono"] > gap_budget))
        if missed:
            context.update(window=[], floor=context["highwater"].copy())
            context.pop("unknown_start", None)
        inv = [r for r in config["service_routes"] if r["service_id"] == service]
        by_id = {r["route_id"]: r["stage_sources"] for r in inv}
        affected = set(context["affected"]) | set(by_id)
        context["affected"] = sorted(affected)
        route_health = {r["route_id"]: r["capability"] for a in assessments
                        if a["subject"] == "service" for r in a["routes"]}
        if snapshot["liveness"] == "DEAD":
            context["process_implicated"] = True
        satisfactory = (severity is None and all(c["status"] == "SATISFACTORY" for c in contributors)
                        and affected and affected == set(by_id)
                        and all(route_health.get(rid) == "AVAILABLE" for rid in affected)
                        and (not context.get("process_implicated") or snapshot["liveness"] == "ALIVE")
                        and "CLOCK_UNTRUSTED" not in snapshot["reason_codes"]
                        and all(set(stages.values()) <= set(sources) and None not in stages.values()
                                for stages in by_id.values())
                        and bool(sources) and len(sources) <= 32 and bool(identity)
                        and all(source in progress for source in sources))
        if not satisfactory and not severity:
            severity = "UNCERTAIN"
        changed = False
        if severity:
            context["window"] = []
            previous_severity = episode["severity"]
            rank = {"UNCERTAIN": 1, "LOW": 1, "IMPACT": 2, "CRITICAL": 3}
            # Missing evidence preserves both severity and operational state of known impairment.
            if state != "RESOLVED" and severity == "UNCERTAIN" and previous_severity in {"CRITICAL","IMPACT"}:
                if episode["operational"] == "RECOVERING":
                    episode["operational"] = context.get("impaired_operational", "DEGRADED")
            else:
                episode["severity"] = severity
                episode["operational"] = snapshot["operational"] if snapshot["operational"] != "UP" else "DEGRADED"
            context["impaired_operational"] = episode["operational"]
            uncertain = severity == episode["severity"] == "UNCERTAIN"
            if uncertain and ("unknown_start" not in context or context.get("boot") != boot):
                context["unknown_start"] = mono
            if not uncertain:
                context.pop("unknown_start", None)
            sustained = uncertain and mono - context["unknown_start"] >= policy["unknown_escalate_seconds"]
            newly_sustained = sustained and not episode["sustained_unknown"]
            episode["sustained_unknown"] = int(sustained)
            kind, slot = None, 0
            if new and severity != "CRITICAL":
                self._transition(episode, "PENDING", "FIRST_SEEN", snapshot, now, inv)
                changed = True
            elif state == "PENDING" and missed and severity != "CRITICAL":
                pass  # Debounce again after an unobserved interval.
            elif state in {"PENDING","RESOLVED"}:
                reason = "RELAPSE" if state == "RESOLVED" else "OPEN"
                if reason == "RELAPSE":
                    self.db.execute("""UPDATE notices SET state='CANCELLED' WHERE episode_id=?
                                      AND kind='RESOLVED' AND state IN ('QUEUED','RETRY_WAIT')""", (eid,))
                self._transition(episode, "OPEN", reason, snapshot, now, inv)
                kind, changed = "OPEN", True
            elif (state == "RECOVERING" or previous_severity != episode["severity"] or newly_sustained):
                self._transition(episode, "OPEN", "RECLASSIFIED", snapshot, now, inv)
                changed = True
                if rank[episode["severity"]] > rank[previous_severity] or newly_sustained:
                    kind = "ESCALATE"
                    slot = 2 if newly_sustained else rank[episode["severity"]]
            if episode["state"] == "OPEN":
                previous_peak = context.get("peak_rank")
                if kind == "ESCALATE" and not newly_sustained and previous_peak is not None and slot <= previous_peak:
                    kind = None
                context["peak_rank"] = max(previous_peak or 0, rank[episode["severity"]])
            if kind:
                self.delivery.route_event(episode, policy, now, boot, mono, kind, slot)
        elif state == "PENDING":
            episode["operational"] = "UP"
            self._transition(episode, "RESOLVED", "PENDING_CLEARED", snapshot, now, inv)
            changed = True
        else:
            # A changed participating non-route binding needs fresh witnesses too.
            gates = [(c["condition_class"], c["scope_id"], c["binding"]) for c in contributors if c["binding"]]
            if gates:
                identity = digest(encode([identity, gates]))
            evidence, valid = self._witness(episode, context, snapshot, progress, sources,
                                            identity, now, mono, boot, config["recovery_window_ms"])
            if evidence:
                episode["operational"] = "UP"
                self._transition(episode, "RESOLVED", "VERIFIED", snapshot, now, inv, evidence)
                self.db.execute("""UPDATE notices SET state='CANCELLED' WHERE episode_id=?
                                  AND state IN ('QUEUED','RETRY_WAIT') AND kind<>'RESOLVED'""", (eid,))
                self.delivery.resolve(episode, policy, now, boot, mono)
                changed = True
            elif valid:
                episode["operational"] = "RECOVERING"
                if state == "OPEN":
                    self._transition(episode, "RECOVERING", "SATISFACTORY", snapshot, now, inv)
                    changed = True
            else:
                episode["operational"] = context.get("impaired_operational", "DEGRADED")
                if state == "RECOVERING":
                    self._transition(episode, "OPEN", "PROGRESS_RESET", snapshot, now, inv)
                    changed = True
        if episode["state"] in {"OPEN","RECOVERING"} and context["policy"] != revision(policy) and context["policy"]:
            self.delivery.status(episode, policy, now, boot, mono)
        if episode["state"] == "OPEN":
            if state != "OPEN" or missed or context.get("boot") != boot:
                context["update_baseline"] = mono
            baseline = context.setdefault("update_baseline", mono)
            if "CLOCK_UNTRUSTED" not in snapshot["reason_codes"]:
                self.delivery.periodic(episode, policy, now, boot, mono, baseline)
        if episode["state"] == "RESOLVED":
            for c in contributors:
                c["verified"] = True
        if changed:
            context["changed_mono"] = mono
            context["changed_boot"] = boot
        context.update(boot=boot, last_mono=mono, policy=revision(policy))
        self.db.execute("UPDATE episodes SET context=?,severity=?,operational=?,sustained_unknown=? WHERE episode_id=?",
                        (encode(context), episode["severity"], episode["operational"], episode["sustained_unknown"], eid))
        return _public(episode)

    def _witness(self, episode, context, snapshot, progress, sources, identity, now, mono, boot, window_ms):
        eid = episode["episode_id"]
        identity = digest(encode([identity, sources]))
        if context.get("identity") != identity:
            context.update(identity=identity, window=[], highwater={}, floor={})
        if context.get("progress_boot") != boot:
            context["window"] = []
            context["floor"] = context["highwater"].copy()
        context["progress_boot"] = boot
        high = context["highwater"]
        points = {s: [progress[s][0], timestamp(progress[s][1])] for s in sources}
        reset = False
        for check, (token, at) in points.items():
            prior = high.get(check)
            if prior == [token, at]:
                continue
            if (at > now or not token or (prior and at <= prior[1]) or self.db.execute(
                    "SELECT 1 FROM progress_tokens WHERE episode_id=? AND binding_digest=? AND check_id=? AND token=?",
                    (eid, identity, check, token)).fetchone()):
                reset = True
            else:
                self.db.execute("INSERT INTO progress_tokens VALUES (?,?,?,?)", (eid, identity, check, token))
                high[check] = [token, at]
        if reset:
            context["window"] = []
            context["floor"] = high.copy()
            return None, False
        floor = context["floor"]
        if floor and any(s in floor and points[s][1] <= floor[s][1] for s in sources):
            return None, False
        context["floor"] = {}
        window = context["window"]
        if window and any(points[s][1] <= window[-1]["points"][s][1] for s in sources):
            return None, True
        elapsed = int((mono - window[0]["mono"]) * 1000) if window else 0
        if len(window) == 2 and elapsed < max(60000, window_ms):
            return None, True
        if elapsed > 2147483647:
            context["window"] = []
            context["floor"] = high.copy()
            return None, False
        window.append({"snapshot": snapshot["id"], "mono": mono, "time": now, "points": points})
        if len(window) < 3:
            return None, True
        cycles = list(dict.fromkeys(w["points"][s][0] for w in window for s in sources))
        if len(cycles) < 3:
            context["window"] = []
            return None, False
        return {"contract":"pulse.recovery-evidence", "version":"1.0.0", "id":"recovery:"+str(uuid.uuid4()),
                "created_at":_stamp(now), "correlation_id":snapshot["correlation_id"],
                "provenance":snapshot["provenance"], "episode_id":eid,
                "snapshot_refs":[w["snapshot"] for w in window], "source_cycle_ids":cycles,
                "window_ms":elapsed, "successful_samples":3, "readiness":"READY",
                "affected_capability":"AVAILABLE", "clock_trusted":True, "verified":True,
                "started_at":_stamp(window[0]["time"]), "completed_at":_stamp(now)}, True

    def _clock(self):
        row = self.db.execute("SELECT boot_id,mono FROM evaluations ORDER BY rowid DESC LIMIT 1").fetchone()
        return (row["boot_id"], row["mono"]) if row else ("", 0.0)

    def claim(self, *, policy, now, max_attempts=3):
        with self.transaction():
            latest = self.db.execute("SELECT snapshot FROM evaluations ORDER BY rowid DESC LIMIT 1").fetchone()
            snapshot = json.loads(latest["snapshot"]) if latest else None
            if not snapshot or "CLOCK_UNTRUSTED" in snapshot["reason_codes"]:
                return None
            self.delivery.retain_policy(policy)
            return self.delivery.claim(policy, timestamp(now), *self._clock(), min(3, max_attempts), snapshot["provenance"])

    def complete(self, claim, outcome, *, policy, now, max_attempts=3, provider_ref=None, receipt=None):
        with self.transaction():
            self.delivery.retain_policy(policy)
            self.delivery.complete(claim, outcome, policy, timestamp(now), *self._clock(),
                                   min(3, max_attempts), provider_ref, receipt)

    def finish_send(self, *, policy, now, max_attempts, timeout=None):
        """Only the foreground writer settles the claim, using the currently admitted policy."""
        if self.pending_send is None:
            return True
        claim, future = self.pending_send
        done, _ = wait((future,), timeout=timeout)
        if not done:
            return False
        receipt = future.result()
        # The gateway may return after the poll timestamp used to start this wait.
        if timestamp(receipt["received_at"]) > timestamp(now):
            now = receipt["received_at"]
        self.complete(claim, receipt["outcome"], provider_ref=receipt.get("provider_ref"), receipt=receipt,
                      policy=policy, now=now, max_attempts=max_attempts)
        self.pending_send = None
        return True

    def dispatch(self, *, policy, now, transport, max_attempts=3, stopping=None, authorize=None, policy_path=None,
                 wait_seconds=None):
        if type(transport) not in (FakePrimaryTransport, LocalOpenClawTransport, LiveOpenClawTransport) or transport.profile != self.delivery.profile:
            raise ValueError("UNSUPPORTED_PRIMARY")
        deadline = None if wait_seconds is None else monotonic() + wait_seconds
        count = 0
        while stopping is None or not stopping():
            timeout = None if deadline is None else max(0, deadline - monotonic())
            if not self.finish_send(policy=policy, now=now, max_attempts=max_attempts, timeout=timeout):
                break
            if count and deadline is not None and monotonic() >= deadline:
                break
            if authorize:
                now = authorize()
                if now is None or (stopping and stopping()):
                    break
            claim = self.claim(policy=policy, now=now, max_attempts=max_attempts)
            if claim is None:
                break
            if isinstance(transport, (LocalOpenClawTransport, LiveOpenClawTransport)):
                primary = next(r["primary"] for r in policy["routes"] if r["route_id"] == claim.route_id)
                if self.sender is None:
                    self.sender = ThreadPoolExecutor(max_workers=1, thread_name_prefix="primary-send")
                future = self.sender.submit(transport.send, claim.request, primary, policy_path)
                self.pending_send = (claim, future)
            else:
                outcome, reference = transport.send(claim)
                self.complete(claim, outcome, provider_ref=reference, policy=policy, now=now, max_attempts=max_attempts)
            count += 1
        return count
