"""Standalone retention under the Monitor writer lock. All cutoffs use admitted time."""
import hashlib
import json
import os
from pathlib import Path
import stat

from . import artifacts
from .config import ConfigError, _bounded_read

DAY = 86400
ARCHIVE_AGE = 7 * DAY
EPISODE_AGE = 90 * DAY
ARCHIVE_CAP = 256 * 1024 * 1024
BATCH = 16


def _retire_episodes(db, now, boot, mono):
    # Keep a resolved successor head while an older episode might still admit a
    # late receipt. Removing the head must never make its predecessor current.
    rows = db.execute("""
        SELECT e.episode_id FROM episodes e JOIN transitions t
            ON t.episode_id=e.episode_id AND t.revision=e.revision AND t.state='RESOLVED'
        JOIN evaluations v ON v.snapshot_id=t.snapshot_id
        WHERE e.state='RESOLVED' AND e.changed_at<=? AND (v.boot_id<>? OR v.mono<=?)
        AND NOT EXISTS (SELECT 1 FROM notices n WHERE n.episode_id=e.episode_id AND
                        (n.state IN ('QUEUED','RETRY_WAIT','IN_FLIGHT','UNKNOWN') OR n.created_at>?
                         OR (n.boot_id=? AND n.created_mono>?)))
        AND NOT EXISTS (SELECT 1 FROM attempts a JOIN notices n USING(notification_key)
                        WHERE n.episode_id=e.episode_id AND (a.outcome IS NULL OR a.outcome='UNKNOWN'))
        AND NOT EXISTS (SELECT 1 FROM heads h JOIN episodes older USING(fingerprint)
                        WHERE h.episode_id=e.episode_id AND older.episode_id<>e.episode_id)
        ORDER BY e.changed_at,e.episode_id LIMIT ?""", (now - EPISODE_AGE, boot, mono - EPISODE_AGE, now - 600, boot, mono - 600, BATCH)).fetchall()
    for (eid,) in rows:
        db.execute("""DELETE FROM receipts WHERE attempt_id IN
                   (SELECT a.attempt_id FROM attempts a JOIN notices n USING(notification_key)
                    WHERE n.episode_id=?)""", (eid,))
        db.execute("""DELETE FROM attempts WHERE notification_key IN
                   (SELECT notification_key FROM notices WHERE episode_id=?)""", (eid,))
        for table in ("notices", "decisions", "transitions", "progress_tokens", "heads", "episodes"):
            db.execute(f"DELETE FROM {table} WHERE episode_id=?", (eid,))
    return len(rows)


def _files(directory):
    # Only these two private files belong to a published generation.
    artifacts._directory(directory)
    files = {}
    for path in directory.iterdir():
        info = path.lstat()
        if (path.name not in {"pulse.json", "sha256.json"} or not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid() or info.st_nlink != 1 or info.st_mode & 0o077):
            raise ConfigError("UNSAFE_ARCHIVE_GENERATION")
        files[path.name] = info.st_size
    return files


def _discard(root, relative, committed):
    directory = root / relative
    staged = directory.with_name(".prune-" + directory.name)
    if directory.exists():
        files = _files(directory)
        if (len(files) != 2 or staged.exists() or
                artifacts.read_generation(root, relative) != artifacts._artifact(committed)):
            raise ConfigError("ARCHIVE_GENERATION_MISMATCH")
        directory.rename(staged)
        artifacts._sync_dir(staged.parent)
    # The rename precedes deletion. A crash between unlinks leaves a recognizable
    # tombstone and the next pass finishes exactly these files.
    if staged.exists():
        names = _files(staged)
        expected = artifacts._bytes(artifacts._artifact(committed))
        contents = {"pulse.json": expected, "sha256.json": artifacts._bytes(hashlib.sha256(expected).hexdigest())}
        for name in names:
            if _bounded_read(staged / name, len(contents[name]), True) != contents[name]:
                raise ConfigError("ARCHIVE_GENERATION_MISMATCH")
        for name in names:
            (staged / name).unlink()
        staged.rmdir()
        artifacts._sync_dir(staged.parent)


class Retention:
    def __init__(self, engine):
        self.engine = engine
        self.db = engine.db
        self.scanned = 0
        self.size = 0
        self.last_sweep = None
        # This disposable index is rebuilt from committed generation identities.
        # Older version-1 stores therefore need no persistent schema migration.
        self.db.execute("DROP TABLE IF EXISTS temp.archive_sizes")
        self.db.execute("""CREATE TEMP TABLE archive_sizes(
                         ev INTEGER PRIMARY KEY, size INTEGER, episode TEXT, state TEXT, at REAL NOT NULL, config TEXT NOT NULL)""")
        self.db.execute("CREATE INDEX IF NOT EXISTS temp.archive_age ON archive_sizes(at,ev)")

    def _index(self, root, latest):
        rows = self.db.execute("""SELECT rowid,snapshot,result,at FROM evaluations
                                WHERE rowid>? AND published=1 ORDER BY rowid LIMIT ?""",
                               (self.scanned, BATCH)).fetchall()
        for row in rows:
            health = json.loads(row["snapshot"])
            relative = artifacts._relative_generation(health)
            directory = root / relative
            staged = directory.with_name(".prune-" + directory.name)
            size = None
            result = json.loads(row["result"]) or {}
            if staged.exists():
                if relative == latest or directory.exists():
                    raise ConfigError("ARCHIVE_GENERATION_MISMATCH")
                assessments, = self.db.execute("SELECT assessments FROM evaluations WHERE rowid=?",
                                               (row["rowid"],)).fetchone()
                refs = ["incident:" + result["episode_id"]] if result else []
                _discard(root, relative, {"snapshot": health, "assessments": json.loads(assessments),
                                          "incident_refs": refs})
            elif directory.exists():
                size = sum(_files(directory).values())
            self.db.execute("INSERT INTO archive_sizes VALUES (?,?,?,?,?,?)",
                            (row["rowid"], size, result.get("episode_id"), result.get("state"),
                             row["at"], health["provenance"]["config_digest"]))
            self.size += size or 0
            self.scanned = row["rowid"]
        return len(rows) < BATCH

    def run(self, config, snapshot, publication, policy_digest):
        if "CLOCK_UNTRUSTED" in snapshot["reason_codes"]:
            return {"state": "CLOCK_UNTRUSTED"}
        if publication != "PUBLISHED":
            return {"state": "ARCHIVE_UNAVAILABLE"}
        try:
            return self._sweep(config, snapshot, policy_digest)
        except (OSError, ConfigError) as exc:
            return {"state": "ARCHIVE_UNAVAILABLE",
                    "reason_code": str(exc) if isinstance(exc, ConfigError) else "ARCHIVE_IO_ERROR"}

    def _sweep(self, config, snapshot, policy_digest):
        mode = "foreground" if snapshot["provenance"]["basis"] == "OBSERVED" else "synthetic"
        root = artifacts._archive_root(config, mode)
        latest = artifacts._relative_generation(snapshot)
        if Path(os.readlink(root / "latest")) != latest:
            raise ConfigError("ARCHIVE_GENERATION_MISMATCH")
        latest_id, now, mono = self.db.execute(
            "SELECT rowid,at,mono FROM evaluations ORDER BY rowid DESC LIMIT 1").fetchone()
        caught_up = self._index(root, latest)
        cutoff = now - ARCHIVE_AGE
        candidates = self.db.execute("""
            SELECT s.*,v.snapshot,v.result,v.assessments FROM archive_sizes s JOIN evaluations v ON v.rowid=s.ev
            LEFT JOIN episodes e ON s.episode=e.episode_id
            WHERE s.ev<>? AND s.size IS NOT NULL AND s.at<=? AND (e.episode_id IS NULL OR e.state='RESOLVED' OR
                (s.state NOT IN ('RECOVERING','RESOLVED') AND NOT EXISTS
                 (SELECT 1 FROM transitions t WHERE t.episode_id=e.episode_id AND t.snapshot_id=v.snapshot_id)))
            ORDER BY s.at,s.ev LIMIT ?""", (latest_id, float("inf") if self.size > ARCHIVE_CAP else cutoff, BATCH)).fetchall()
        removed = 0
        for row in candidates:
            if row["at"] > cutoff and self.size <= ARCHIVE_CAP:
                break
            health = json.loads(row["snapshot"])
            relative = artifacts._relative_generation(health)
            if relative == latest:
                raise ConfigError("ARCHIVE_GENERATION_MISMATCH")
            result = json.loads(row["result"])
            refs = ["incident:" + result["episode_id"]] if result else []
            _discard(root, relative, {"snapshot": health, "assessments": json.loads(row["assessments"]),
                                      "incident_refs": refs})
            self.db.execute("UPDATE archive_sizes SET size=NULL WHERE ev=?", (row["ev"],))
            self.size -= row["size"]
            removed += 1
        retired = 0
        if self.last_sweep is None:
            first_mono, = self.db.execute("SELECT mono FROM evaluations WHERE boot_id=? ORDER BY seq LIMIT 1",
                                          (snapshot["boot_id"],)).fetchone()
            # L05 holds all prior-boot reservations for the first ten minutes.
            self.last_sweep = first_mono + 600 - 3600
        if mono - self.last_sweep >= 3600:
            with self.engine.transaction():
                retired = _retire_episodes(self.db, now, snapshot["boot_id"], mono)
                self.db.execute("""DELETE FROM policies WHERE policy_digest<>? AND policy_digest NOT IN
                    (SELECT policy_digest FROM attempts UNION SELECT policy_digest FROM notices
                     UNION SELECT policy_digest FROM decisions)""", (policy_digest,))
            self.last_sweep = mono
        # Indexed evaluations without a generation may expire once their episode
        # is gone. Keep all intervening evidence for a retained episode.
        with self.engine.transaction():
            expired = self.db.execute("""SELECT s.ev FROM archive_sizes s
                WHERE s.size IS NULL AND s.at<=? AND s.ev<>?
                AND NOT EXISTS (SELECT 1 FROM episodes e WHERE e.episode_id=s.episode)
                ORDER BY s.at,s.ev LIMIT ?""", (cutoff, latest_id, BATCH)).fetchall()
            self.db.executemany("DELETE FROM evaluations WHERE rowid=?", expired)
            self.db.executemany("DELETE FROM archive_sizes WHERE ev=?", expired)
            if caught_up and (expired or retired):
                self.db.execute("""DELETE FROM inventories WHERE config_digest<>? AND config_digest NOT IN
                    (SELECT config FROM archive_sizes UNION SELECT config_digest FROM transitions)""",
                                (snapshot["provenance"]["config_digest"],))
        state = "PRESSURE" if self.size > ARCHIVE_CAP else "READY" if caught_up else "INDEXING"
        return {"state": state, "indexed_archive_bytes": self.size, "archives_pruned": removed,
                "episodes_pruned": retired, "evaluations_pruned": len(expired)}
