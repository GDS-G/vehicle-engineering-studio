"""Back up, verify and restore one project store. See docs/runbooks/backup.md.

A backup is one zip file: manifest.json, projects.sqlite and artifacts/<digest>. The live store is
only read. Every result is built under a temporary name beside its target, checked, and renamed
last, so an interrupted run never leaves an incomplete result under the final name.

Digests detect damage. They do not prove who made a backup.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import shutil
import sqlite3
import struct
import tempfile
import zipfile
import zlib
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field, TypeAdapter, ValidationError

from ves.assembly import Contract
from ves.capabilities import installed_version
from ves.contracts import JobArtifact, Snapshot
from ves.jobs import JobService
from ves.service import (
    LOCK_TIMEOUT_S,
    STORE_VERSION,
    TABLES,
    ArtifactStore,
    DomainError,
    now,
    read_revision,
)

DATABASE = "projects.sqlite"
MANIFEST = "manifest.json"
MAX_MANIFEST_BYTES = 64 * 1024 * 1024
CHUNK = 1024 * 1024

Hex = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Count = Annotated[int, Field(ge=0, strict=True)]
JobArtifacts = TypeAdapter(list[JobArtifact])


class StoredFile(Contract):
    sha256: Hex
    size_bytes: Count


class Manifest(Contract):
    """damage names every item that was already lost in the live store. It is normally empty."""

    format: Literal["ves-backup"] = "ves-backup"
    format_version: Literal[1] = 1
    store_version: Literal[3] = STORE_VERSION
    ves_version: str | None
    created_at: str
    projects: Count
    revisions: Count
    jobs: Count
    database: StoredFile
    artifacts: list[StoredFile]
    damage: list[str]

    def summary(self) -> dict:
        return {
            "status": "damaged" if self.damage else "ok",
            "created_at": self.created_at,
            "projects": self.projects,
            "revisions": self.revisions,
            "jobs": self.jobs,
            "artifacts": len(self.artifacts),
            "damage": self.damage,
        }


@dataclass
class Contents:
    """What a database copy holds. needed maps each artifact digest to its first user."""

    projects: int = 0
    revisions: int = 0
    jobs: int = 0
    needed: dict[str, str] = field(default_factory=dict)
    damage: list[str] = field(default_factory=list)

    def need(self, artifact_id: str, user: str):
        self.needed.setdefault(artifact_id.removeprefix("sha256:"), user)

    def all_damage(self, included: set[str]) -> list[str]:
        lost = sorted(self.needed.keys() - included)
        return [
            *self.damage,
            *(f"artifact sha256:{d} is missing or damaged, used by {self.needed[d]}" for d in lost),
        ]


def invalid(message: str) -> DomainError:
    return DomainError("backup_invalid", f"Not a usable backup: {message}")


@contextmanager
def clear_errors():
    """Name the failures that an operator can act on."""
    try:
        yield
    except sqlite3.Error as error:
        code = getattr(error, "sqlite_errorcode", 0) & 0xFF
        if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise DomainError("store_busy", "Another writer is active; retry", 503) from error
        if code == sqlite3.SQLITE_FULL:
            raise DomainError("no_space", "The disk is full", 503) from error
        raise DomainError("store_error", f"Database failed: {error}", 503) from error
    except OSError as error:
        if error.errno in (errno.ENOSPC, errno.EDQUOT, errno.EFBIG):
            message = f"The disk is full or does not allow a file this large: {error}"
            raise DomainError("no_space", message, 503) from error
        raise


def open_database(path: Path, options: str) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.as_uri()}?{options}", uri=True, timeout=LOCK_TIMEOUT_S)


def copy_database(source: Path, target: Path):
    """One backup step reads one consistent state. Writers continue meanwhile."""
    live = open_database(source, "mode=ro")
    try:
        copy = sqlite3.connect(target)
        try:
            copy.execute("PRAGMA synchronous=OFF")  # The finished backup is flushed instead.
            live.backup(copy)
        finally:
            copy.close()
    finally:
        live.close()


def examine(path: Path) -> Contents:
    """Read everything in a database copy that nothing else is using."""
    db = open_database(path, "immutable=1")
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version != STORE_VERSION:
            message = f"Store version {version}, but backups need version {STORE_VERSION}"
            raise DomainError("unsupported_store", f"{message}. Open the store once to upgrade it")
        found = Contents()
        for (problem,) in db.execute("PRAGMA integrity_check(20)").fetchall():
            if problem != "ok":
                found.damage.append(f"database: {problem}")
        for table, row, parent, _ in db.execute("PRAGMA foreign_key_check").fetchall():
            found.damage.append(f"database: {table} row {row} has no {parent} row")
        check_schema(db)
        for project_id, head in db.execute("SELECT id,revision FROM projects ORDER BY id"):
            found.projects += 1
            examine_project(db, found, project_id, head)
        # As bytes, because one text that is not valid UTF-8 would stop the whole query.
        columns = "rowid,CAST(id AS BLOB),CAST(artifacts AS BLOB)"
        for row, name, artifacts in db.execute(f"SELECT {columns} FROM jobs ORDER BY id"):
            found.jobs += 1
            job_id = (name or b"").decode("utf-8", "backslashreplace")
            try:
                for artifact in JobArtifacts.validate_json(artifacts or b"[]"):
                    found.need(artifact.artifact_id, f"job {job_id}")
            except ValidationError:
                found.damage.append(f"job {job_id} has an unreadable file list")
                continue
            if not readable_job(db, row):
                found.damage.append(f"job {job_id} cannot be read")
        return found
    finally:
        db.close()


def readable_job(db, row: int) -> bool:
    """Read and write the row the way the job list does.

    One bad row there hides every job of its project.
    """
    try:
        query = f"SELECT {JobService.COLUMNS} FROM jobs WHERE rowid=?"
        JobService._view(db.execute(query, (row,)).fetchone()).model_dump_json()
    except (sqlite3.OperationalError, ValueError, TypeError, RecursionError):
        return False  # OperationalError: a text is not valid UTF-8.
    return True


def check_schema(db):
    """Older stores keep their own SQL text, so only names are compared."""
    fresh = sqlite3.connect(":memory:")
    try:
        fresh.executescript(TABLES)
        query = "SELECT name FROM sqlite_master WHERE type='table'"
        expected = {name for (name,) in fresh.execute(query)}
    finally:
        fresh.close()
    present = {name for (name,) in db.execute(query)}
    if missing := expected - present - {"revision_log"}:  # Opening a store adds the log.
        raise DomainError("store_error", f"Database has no table {', '.join(sorted(missing))}")
    if db.execute("SELECT 1 FROM sqlite_master WHERE type IN ('trigger','view')").fetchone():
        raise DomainError("store_error", "Database holds triggers or views, which VES never makes")


def examine_project(db, found: Contents, project_id: str, head):
    expected = 0
    rows = db.execute(
        "SELECT revision FROM revision_data WHERE project_id=? ORDER BY revision", (project_id,)
    )
    for (revision,) in rows:
        found.revisions += 1
        if revision != expected:
            found.damage.append(f"project {project_id} has no revision before {revision}")
        expected = revision + 1
        user = f"project {project_id} revision {revision}"
        try:
            snapshot = Snapshot.model_validate_json(read_revision(db, project_id, revision))
            if (str(snapshot.project_id), snapshot.revision) != (project_id, revision):
                raise ValueError("Snapshot belongs to another row")
        except (DomainError, ValueError, TypeError):
            found.damage.append(f"{user} cannot be read")
            continue
        for part in snapshot.assembly.parts if snapshot.assembly else ():
            for artifact in part.artifacts:
                found.need(artifact.artifact_id, user)
    if head != expected - 1:
        found.damage.append(f"project {project_id} is at revision {head}, not {expected - 1}")


def refuse_damage(damage: list[str], allowed: bool, what: str):
    if damage and not allowed:
        message = f"{what} is damaged. Use --allow-damaged to continue without: "
        raise DomainError("store_damaged", message + "; ".join(damage), 409)


def new_target(path: Path) -> Path:
    path = path.absolute()
    if not path.name or not path.parent.is_dir():
        raise DomainError("output_path", f"Folder does not exist: {path.parent}")
    return path.parent.resolve() / path.name


@contextmanager
def staging_folder(target: Path):
    """A private folder on the target's disk, removed at the end unless it was renamed."""
    folder = target.with_name(f".{target.name}.partial-{uuid4()}")
    folder.mkdir()
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def flush(path: Path):
    """Make a file durable, or on POSIX the names in a folder."""
    if path.is_dir() and os.name == "nt":
        return
    descriptor = os.open(path, os.O_RDONLY if path.is_dir() else os.O_RDWR)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def publish_file(source: Path, target: Path):
    """Give a finished file its name in one step, without ever replacing another file."""
    if os.name == "nt":
        os.rename(source, target)  # Windows refuses an existing target.
    else:
        try:
            os.link(source, target)
        except FileExistsError:
            raise
        except OSError:  # Some disks, such as exFAT, have no hard links.
            target.open("xb").close()
            os.replace(source, target)
    flush(target.parent)


def add(archive: zipfile.ZipFile, name: str, stream) -> StoredFile:
    digest, size = hashlib.sha256(), 0
    with archive.open(name, "w", force_zip64=True) as entry:
        while chunk := stream.read(CHUNK):
            entry.write(chunk)
            digest.update(chunk)
            size += len(chunk)
    return StoredFile(sha256=digest.hexdigest(), size_bytes=size)


def create_backup(data_dir: Path, target: Path, allow_damaged: bool = False) -> dict:
    data_dir, target = data_dir.resolve(), new_target(target)
    if not (data_dir / DATABASE).is_file():
        raise DomainError("not_found", f"No project store in {data_dir}", 404)
    if data_dir == target or data_dir in target.parents:
        raise DomainError("output_path", "Save the backup outside the data directory")
    if os.path.lexists(target):
        raise DomainError("output_path", f"Already exists and is not replaced: {target}", 409)
    with clear_errors(), staging_folder(target) as folder:
        copy_database(data_dir / DATABASE, folder / DATABASE)
        found = examine(folder / DATABASE)
        store, artifacts, staged = ArtifactStore(data_dir / "artifacts"), [], folder / "backup.zip"
        with zipfile.ZipFile(staged, "x", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
            with (folder / DATABASE).open("rb") as stream:
                database = add(archive, DATABASE, stream)
            for digest in sorted(found.needed):
                try:
                    data = store.get(f"sha256:{digest}")
                except (DomainError, OSError):
                    continue  # Reported below as missing or damaged.
                archive.writestr(f"artifacts/{digest}", data)
                artifacts.append(StoredFile(sha256=digest, size_bytes=len(data)))
            manifest = Manifest(
                ves_version=installed_version("vehicle-engineering-studio"),
                created_at=now(),
                projects=found.projects,
                revisions=found.revisions,
                jobs=found.jobs,
                database=database,
                artifacts=artifacts,
                damage=found.all_damage({a.sha256 for a in artifacts}),
            )
            refuse_damage(manifest.damage, allow_damaged, "The store")
            archive.writestr(MANIFEST, manifest.model_dump_json(indent=2))
        with open_backup(staged) as (archive, written):
            read_files(archive, written)
        flush(staged)
        try:
            publish_file(staged, target)
        except FileExistsError as error:
            message = f"Already exists and is not replaced: {target}"
            raise DomainError("output_path", message, 409) from error
    return {**manifest.summary(), "backup": str(target), "size_bytes": target.stat().st_size}


@contextmanager
def damaged_offsets():
    """A damaged zip can point outside the file. Real file errors, such as no access, pass on."""
    try:
        yield
    except (OSError, ValueError, struct.error) as error:
        if isinstance(error, OSError) and error.errno != errno.EINVAL:
            raise
        raise invalid(f"damaged or incomplete file ({error})") from error


@contextmanager
def open_backup(path: Path):
    """Yield the archive and its manifest once names and sizes match. No entry is written yet."""
    try:
        with damaged_offsets():
            archive = zipfile.ZipFile(path)
        with archive:
            yield archive, read_manifest(archive)
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError) as error:
        raise invalid(f"damaged or incomplete file ({error})") from error


def read_manifest(archive: zipfile.ZipFile) -> Manifest:
    entries = {info.filename: info for info in archive.infolist()}
    if len(entries) != len(archive.infolist()):
        raise invalid("it holds the same name twice")
    if MANIFEST not in entries or entries[MANIFEST].file_size > MAX_MANIFEST_BYTES:
        raise invalid("the manifest is missing or too large")
    try:
        with damaged_offsets():
            entry = archive.open(MANIFEST)
        with entry:
            raw = json.loads(entry.read())
        if not isinstance(raw, dict) or raw.get("format") != "ves-backup":
            raise invalid("the manifest is not from VES")
        if (raw.get("format_version"), raw.get("store_version")) != (1, STORE_VERSION):
            raise DomainError("unsupported_backup", "This backup needs another version of VES")
        manifest = Manifest.model_validate(raw)
    except (ValueError, RecursionError) as error:
        raise invalid("the manifest cannot be read") from error
    files = {DATABASE: manifest.database}
    files |= {f"artifacts/{a.sha256}": a for a in manifest.artifacts}
    if len(files) != len(manifest.artifacts) + 1 or entries.keys() != {MANIFEST, *files}:
        raise invalid("its files are not the ones in the manifest")
    for name, stored in files.items():
        too_large = name != DATABASE and stored.size_bytes > ArtifactStore.LIMIT
        if entries[name].file_size != stored.size_bytes or too_large:
            raise invalid(f"{name} has the wrong size")
    return manifest


def read_files(archive: zipfile.ZipFile, manifest: Manifest, folder: Path | None = None):
    """Check every digest. With a folder, also write the database there, and artifacts if possible.

    Target names come from the checked manifest and never from the archive.
    """
    copy_entry(archive, DATABASE, manifest.database, folder and folder / DATABASE)
    keep = folder is not None and (folder / "artifacts").is_dir()
    for stored in manifest.artifacts:
        name = f"artifacts/{stored.sha256}"
        copy_entry(archive, name, stored, folder / "artifacts" / stored.sha256 if keep else None)


def copy_entry(archive: zipfile.ZipFile, name: str, stored: StoredFile, target: Path | None):
    digest = hashlib.sha256()
    with damaged_offsets():
        entry = archive.open(name)
    with entry, open(target or os.devnull, "xb" if target else "wb") as out:
        while chunk := entry.read(CHUNK):
            digest.update(chunk)
            out.write(chunk)
        if target:
            out.flush()
            os.fsync(out.fileno())
    if digest.hexdigest() != stored.sha256:
        raise invalid(f"{name} failed its digest")


def check_contents(folder: Path, manifest: Manifest) -> Manifest:
    """The database must hold exactly what the manifest says, with the same known damage.

    An older build may have saved damage that it did not notice. The database is still the one that
    was saved, so the returned manifest adds it and the backup stays usable.
    """
    try:
        found = examine(folder / DATABASE)
    except (sqlite3.DatabaseError, DomainError) as error:
        raise invalid(f"the database cannot be used ({error})") from error
    included = {a.sha256 for a in manifest.artifacts}
    counts = (manifest.projects, manifest.revisions, manifest.jobs)
    if (found.projects, found.revisions, found.jobs) != counts or included - found.needed.keys():
        raise invalid("its contents are not the ones in the manifest")
    damage = found.all_damage(included)
    unnoticed = set(found.damage) - set(manifest.damage)
    if [item for item in damage if item not in unnoticed] != manifest.damage:
        raise invalid(f"the manifest names damage {manifest.damage}, but it has {damage}")
    return manifest.model_copy(update={"damage": damage})


def require_space(folder: Path, needed: int):
    free = shutil.disk_usage(folder).free
    if needed > free:
        raise DomainError("no_space", f"{folder} needs {needed} bytes free but has {free}", 503)


def verify_backup(source: Path) -> dict:
    """Read the whole backup. The database needs its own size in temporary disk space."""
    with (
        clear_errors(),
        tempfile.TemporaryDirectory(prefix="ves-verify-", ignore_cleanup_errors=True) as name,
        open_backup(source) as (archive, manifest),
    ):
        folder = Path(name).resolve()
        require_space(folder, manifest.database.size_bytes)
        read_files(archive, manifest, folder)
        manifest = check_contents(folder, manifest)
    return {**manifest.summary(), "backup": str(source.resolve())}


def restore_backup(source: Path, target: Path, allow_damaged: bool = False) -> dict:
    """Build and check the whole store beside the target, then rename it into place."""
    target = new_target(target)
    if os.path.lexists(target) and not is_empty_folder(target):
        raise DomainError("output_path", f"Restore needs a new or empty folder: {target}", 409)
    if store := next((p for p in target.parents if (p / DATABASE).exists()), None):
        raise DomainError("output_path", f"Restore outside the existing store in {store}")
    with clear_errors(), open_backup(source) as (archive, manifest):
        refuse_damage(manifest.damage, allow_damaged, "This backup")
        size = manifest.database.size_bytes + sum(a.size_bytes for a in manifest.artifacts)
        require_space(target.parent, size)
        with staging_folder(target) as folder:
            (folder / "artifacts").mkdir()
            read_files(archive, manifest, folder)
            manifest = check_contents(folder, manifest)
            refuse_damage(manifest.damage, allow_damaged, "This backup")
            flush(folder / "artifacts")
            flush(folder)
            if os.name == "nt" and target.exists():
                target.rmdir()  # Fails if something was added meanwhile.
            os.rename(folder, target)  # POSIX replaces only an empty folder.
            flush(target.parent)
    return {**manifest.summary(), "data_dir": str(target)}


def is_empty_folder(path: Path) -> bool:
    return path.is_dir() and not path.is_symlink() and not any(path.iterdir())
