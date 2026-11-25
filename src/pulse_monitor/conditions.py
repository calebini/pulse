"""Redacted contributors to one durable service incident."""
import json

from .delivery import digest, encode


def observations(bindings, probes, assessments, snapshot):
    """Classify each admitted observation independently of episode identity."""
    bindings = {b["check_id"]: b for b in bindings}
    samples = {}
    for p in probes:
        check = p["check_id"]
        b = bindings[check]
        profile = b["profile_id"]
        if profile == "service-route-assessment-v1":
            continue  # The assessment below identifies the logical route across rebindings.
        if profile == "systemd-show-1":
            kind = "gateway" if b.get("unit_name") == "openclaw-gateway.service" else "process"
        else:
            kind = {"spine-tickerd-legacy-1": "semantic", "tcp-reachability-1": "gateway",
                    "integration-result-v1": "integration", "statvfs-1": "storage"}.get(profile, "evidence")
        status = {"FAIL": "FAILING", "PASS": "SATISFACTORY"}.get(p["outcome"], "UNKNOWN")
        if p["quality"] != "FRESH":
            status = "UNKNOWN"
        required = p["required"] and p["reason_code"] not in {"INTEGRATION_NOT_DUE", "INTEGRATION_EXPECTATION_UNCERTAIN"}
        identity = b.get("digest") or digest(encode(b))
        samples[kind, "check", check] = (status, p["reason_code"], required, identity)
        if kind != "evidence":
            gap = status == "UNKNOWN"
            samples["evidence", "check", check] = ("UNKNOWN" if gap else "SATISFACTORY",
                                          p["reason_code"] if gap else "EVIDENCE_PRESENT", required, identity)
    for assessment in assessments:
        if assessment["subject"] == "service":
            for r in assessment["routes"]:
                status = {"AVAILABLE": "SATISFACTORY", "UNKNOWN": "UNKNOWN"}.get(r["capability"], "FAILING")
                samples["delivery", "route", r["route_id"]] = (status, r.get("reason_code", "ROUTE_" + r["capability"]),
                                                      True, None)
    rejected = "CONFIG_RELOAD_REJECTED" in snapshot["reason_codes"]
    samples["evidence", "runtime", "monitor.config"] = ("FAILING" if rejected else "SATISFACTORY",
                                            "CONFIG_RELOAD_REJECTED" if rejected else "CONFIG_ADMITTED", True, None)
    return samples


def _scope_type(row):
    if "scope_type" in row:
        return row["scope_type"]
    if row["condition_class"] == "delivery":
        return "route"
    if row["condition_class"] == "evidence" and row["scope_id"] == "monitor.config":
        return "runtime"
    return "check"


def merge(previous, samples, snapshot):
    """Retain a participating condition until a qualified observation clears it."""
    history = {(r["condition_class"], _scope_type(r), r["scope_id"]): dict(r, scope_type=_scope_type(r))
               for r in previous}
    for key in sorted(history.keys() | samples.keys()):
        prior = history.get(key)
        sample = samples.get(key)
        if sample is None:
            if prior.get("verified"):
                continue
            status, reason, required, binding = "UNKNOWN", "SCOPE_UNOBSERVED", True, None
        else:
            status, reason, required, binding = sample
        if prior and prior.get("verified") and status == "UNKNOWN" and not required:
            continue
        if prior is None:
            if status == "SATISFACTORY" or (status == "UNKNOWN" and not required):
                continue
            prior = {"condition_class": key[0], "scope_type": key[1], "scope_id": key[2], "first_observed_at": snapshot["created_at"]}
            history[key] = prior
        prior.update(status=status, reason_code=reason, snapshot_ref=snapshot["id"], binding=binding)
        if status != "SATISFACTORY":
            prior["last_problem_reason"] = reason
            prior["verified"] = False
    return [history[key] for key in sorted(history)]


def retained(db, eid):
    """Replay private version-1 evidence for episodes written before condition tracking."""
    first = db.execute("""SELECT v.rowid FROM transitions t JOIN evaluations v USING(snapshot_id)
                          WHERE t.episode_id=? ORDER BY t.revision LIMIT 1""", (eid,)).fetchone()
    if first is None:
        return []
    last = db.execute("""SELECT v.rowid FROM episodes e JOIN transitions t
                         ON t.episode_id=e.episode_id AND t.revision=e.revision
                         JOIN evaluations v USING(snapshot_id)
                         WHERE e.episode_id=? AND e.state='RESOLVED'""", (eid,)).fetchone()
    rows = db.execute("""SELECT v.snapshot,v.probes,v.assessments,v.result
                         FROM evaluations v WHERE v.rowid BETWEEN ? AND ? ORDER BY v.rowid""",
                      (first[0], last[0] if last else 2**63 - 1))
    inventory = None
    bindings = []
    history = []
    for row in rows:
        result = json.loads(row["result"] or "null")
        if not result or result["episode_id"] != eid:
            # A same-episode relapse may follow an interval of healthy evaluations.
            if result:
                break
            continue
        snap = json.loads(row["snapshot"])
        config_digest = snap["provenance"]["config_digest"]
        if inventory != config_digest:
            found = db.execute("SELECT source_bindings FROM inventories WHERE config_digest=?", (config_digest,)).fetchone()
            bindings = json.loads(found[0]) if found else []
            inventory = config_digest
        probes = json.loads(row["probes"]) if bindings else []
        samples = observations(bindings, probes, json.loads(row["assessments"]), snap)
        history = merge(history, samples, snap)
        if result["state"] == "RESOLVED":
            for condition in history:
                condition["verified"] = True
    return history


def public(rows):
    return [{"scope_type": _scope_type(r), **{k: r[k] for k in ("condition_class", "scope_id", "status",
             "reason_code", "first_observed_at", "last_problem_reason", "snapshot_ref")}} for r in rows]
