"""Immutable MC04 generations and singleton ownership for Monitor stores."""
from contextlib import closing, contextmanager
from datetime import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sqlite3
import tempfile
import uuid

from .config import ConfigError, _absolute_path, _bounded_read, _decode, read_json_file, validate_contract


def _sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _trusted_parents(path):
    for parent in reversed(path.parents):
        info = parent.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid not in {0, os.geteuid()}
                or (info.st_mode & 0o022 and not (info.st_uid == 0 and info.st_mode & stat.S_ISVTX))):
            raise ConfigError("UNTRUSTED_STORE_ANCESTRY")


def _directory(path, *, create=False):
    if create and not path.exists():
        if not path.parent.exists():
            _directory(path.parent, create=True)
        _trusted_parents(path)
        path.mkdir(mode=0o700)
        _sync_dir(path.parent)
    _trusted_parents(path)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ConfigError("UNSAFE_STORE_DIRECTORY")
    return path


def _write_private(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())


_STORE_BASIS = {"synthetic": "SYNTHETIC", "foreground": "OBSERVED"}


def _identity(config, mode):
    profile = "standalone-replay-v1" if mode == "synthetic" else "standalone-foreground-v1"
    return {"profile": profile, "host_id": config["host_id"],
            "service_id": config["service_routes"][0]["service_id"],
            "artifact_root": str(_absolute_path(config["artifact_root"]))}


def _store_marker(config, mode):
    state = _directory(_absolute_path(config["state_dir"]))
    marker = read_json_file(state / f"{mode}-store.json", max_bytes=4096, private=True)
    if (not isinstance(marker, dict) or not isinstance(marker.get("store_id"), str)
            or marker != dict(_identity(config, mode), store_id=marker["store_id"])):
        raise ConfigError("STORE_IDENTITY_MISMATCH")
    return marker


def _archive_root(config, mode):
    root = _directory(_absolute_path(config["artifact_root"]))
    marker = read_json_file(root / f"{mode}-archive.json", max_bytes=4096, private=True)
    if marker != _store_marker(config, mode):
        raise ConfigError("ARCHIVE_IDENTITY_MISMATCH")
    return root


def _check_database(db, *, allow_empty=False):
    state = db.parent
    for file in (db, state / "pulse.sqlite-wal", state / "pulse.sqlite-shm"):
        try:
            info = file.lstat()
        except FileNotFoundError:
            if file == db:
                raise ConfigError("STORE_MISSING")
            continue
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o077 or info.st_nlink != 1):
            raise ConfigError("UNSAFE_STORE_FILE")
        if file == db and not allow_empty and not info.st_size:
            raise ConfigError("STORE_EMPTY")


@contextmanager
def writer(config, *, bootstrap, mode="synthetic"):
    state = _absolute_path(config["state_dir"])
    _trusted_parents(state)
    archive = _absolute_path(config["artifact_root"])
    if bootstrap:
        if archive.exists() or (archive != state and archive in state.parents):
            raise ConfigError("ARCHIVE_ROOT_IN_USE")
        # An existing directory may contain retained budgets or unclassified state.
        # An explicit bootstrap may only take ownership of a brand new location.
        state.mkdir(mode=0o700)
        _sync_dir(state.parent)
    _directory(state)
    path = state / "monitor.lock"
    flags = os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(path, flags | (os.O_CREAT | os.O_EXCL if bootstrap else 0), 0o600)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o077 or info.st_nlink != 1):
            raise ConfigError("UNSAFE_STORE_LOCK")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ConfigError("WRITER_ALREADY_ACTIVE") from exc
        marker = state / f"{mode}-store.json"
        db = state / "pulse.sqlite"
        if bootstrap:
            if archive != state:
                if not archive.parent.exists():
                    _directory(archive.parent, create=True)
                _trusted_parents(archive)
                archive.mkdir(mode=0o700)
                _sync_dir(archive.parent)
            archive_id = dict(_identity(config, mode), store_id=uuid.uuid4().hex)
            _write_private(archive / f"{mode}-archive.json", _bytes(archive_id))
            _write_private(marker, _bytes(archive_id))
            _sync_dir(archive)
            # Precreate under the lock with private permissions, independent of umask.
            _write_private(db, b"")
            _sync_dir(state)
        else:
            _store_marker(config, mode)
        _check_database(db, allow_empty=bootstrap)
        yield db
    finally:
        os.close(fd)


def _relative_generation(health):
    now = datetime.fromisoformat(health["created_at"].replace("Z", "+00:00"))
    name = f"{now:%Y%m%dT%H%M%S%fZ}-{health['boot_id']}-{health['evaluation_sequence']}"
    relative = Path("archive", now.strftime("%Y"), now.strftime("%m"), now.strftime("%d"), name)
    _validate_generation_path(relative)
    return relative


def _artifact(committed):
    health = committed["snapshot"]
    record = {key: health[key] for key in ("created_at", "correlation_id", "provenance", "boot_id", "host_id")}
    record.update(contract="pulse.pulse-artifact", version="1.0.0",
                  id=f"artifact:{health['boot_id']}:{health['evaluation_sequence']}",
                  sequence=health["evaluation_sequence"], health=health,
                  assessments=committed["assessments"], incident_refs=committed["incident_refs"],
                  publication_state="PUBLISHED", evidence_refs=[health["id"]])
    validate_contract(record, "pulse-artifact")
    return record


def _bytes(record):
    return json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def publish(config, committed):
    basis = committed["snapshot"]["provenance"]["basis"]
    mode = next((name for name, value in _STORE_BASIS.items() if value == basis), None)
    if mode is None:
        raise ConfigError("ARCHIVE_IDENTITY_MISMATCH")
    root = _archive_root(config, mode)
    record = _artifact(committed)
    relative = _relative_generation(record["health"])
    dest = root / relative
    _directory(dest.parent, create=True)
    data = _bytes(record)
    if dest.exists():
        if read_generation(root, relative) != record:
            raise ConfigError("ARCHIVE_GENERATION_CONFLICT")
    else:
        with tempfile.TemporaryDirectory(prefix=".publish-", dir=dest.parent) as temporary:
            stage = Path(temporary) / "generation"
            stage.mkdir(mode=0o700)
            _write_private(stage / "pulse.json", data)
            _write_private(stage / "sha256.json", _bytes(hashlib.sha256(data).hexdigest()))
            _sync_dir(stage)
            os.rename(stage, dest)
    _sync_dir(dest.parent)
    pointer = root / (".latest-" + uuid.uuid4().hex)
    try:
        pointer.symlink_to(relative)
        os.replace(pointer, root / "latest")
        _sync_dir(root)
    finally:
        pointer.unlink(missing_ok=True)


def _validate_generation_path(relative):
    if not re.fullmatch(r"archive/\d{4}/\d{2}/\d{2}/\d{8}T\d{12}Z-[0-9a-f-]{36}-[1-9]\d*", str(relative)):
        raise ConfigError("INVALID_GENERATION_PATH")


def read_generation(root, relative):
    _validate_generation_path(relative)
    directory = _directory(root / relative)
    # Pin one immutable generation, then verify the digest of the exact file bytes.
    data = _bounded_read(directory / "pulse.json", 262144, True)
    expected = read_json_file(directory / "sha256.json", max_bytes=80, private=True)
    if hashlib.sha256(data).hexdigest() != expected:
        raise ConfigError("ARCHIVE_DIGEST_MISMATCH")
    record = _decode(data)
    validate_contract(record, "pulse-artifact")
    h = record["health"]
    if (relative != _relative_generation(h) or record["sequence"] != h["evaluation_sequence"]
            or any(h[key] != record[key] for key in ("boot_id", "host_id", "provenance", "correlation_id"))):
        raise ConfigError("ARCHIVE_GENERATION_MISMATCH")
    return record


@contextmanager
def reader(config):
    state = _directory(_absolute_path(config["state_dir"]))
    modes = [name for name in _STORE_BASIS if (state / f"{name}-store.json").exists()]
    if len(modes) != 1:
        raise ConfigError("STORE_IDENTITY_MISMATCH")
    mode = modes[0]
    marker = _store_marker(config, mode)
    db = state / "pulse.sqlite"
    _check_database(db)
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=1)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only=ON")
        connection.execute("BEGIN")
        if connection.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise ConfigError("UNSUPPORTED_STATE_VERSION")
        yield connection, mode, marker["store_id"]


def latest(config):
    with reader(config) as (connection, mode, _):
        root = _archive_root(config, mode)
        row = connection.execute(
            "SELECT snapshot, assessments, result, published FROM evaluations ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        if not row or not row[3]:
            raise ConfigError("PUBLICATION_PENDING")
        incident = json.loads(row[2])
        committed = {"snapshot": json.loads(row[0]), "assessments": json.loads(row[1]),
                     "incident_refs": ["incident:" + incident["episode_id"]] if incident else []}
        record = read_generation(root, Path(os.readlink(root / "latest")))
        if record != _artifact(committed) or record["provenance"]["basis"] != _STORE_BASIS[mode]:
            raise ConfigError("ARCHIVE_GENERATION_MISMATCH")
        return record
