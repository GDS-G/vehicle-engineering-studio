"""Back up, verify and restore one project store. See docs/runbooks/backup.md.

A backup is one zip file: manifest.json, projects.sqlite, artifacts/<digest> and, if projects keep
drawings, drawings/<project ID>/<digest>. The live store is only read. Every result is built under a
temporary name beside its target, checked, and renamed last, so an interrupted run never leaves an
incomplete result under the final name.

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
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import Field, TypeAdapter, ValidationError, model_validator

from ves.assembly import Contract
from ves.capabilities import installed_version
from ves.concern_store import ConcernStore
from ves.contracts import JobArtifact, Snapshot
from ves.jobs import JobService
from ves.rule_store import RuleStore
from ves.service import (
    ADDED_TABLES,
    LOCK_TIMEOUT_S,
    STORE_VERSION,
    TABLES,
    ArtifactStore,
    CheckedFile,
    DomainError,
    in_checkout,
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


class StoredDrawing(StoredFile):
    project_id: UUID

    @property
    def key(self) -> tuple[str, str]:
        return str(self.project_id), self.sha256


def drawing_file(key: tuple[str, str]) -> str:
    return f"drawings/{key[0]}/{key[1]}"


class Manifest(Contract):
    """damage names every item that was already lost in the live store. It is normally empty."""

    format: Literal["ves-backup"] = "ves-backup"
    # 2 if projects keep drawings. Older builds do not know them and refuse such a backup.
    format_version: Literal[1, 2] = 1
    store_version: Literal[3] = STORE_VERSION
    ves_version: str | None
    created_at: str
    projects: Count
    revisions: Count
    jobs: Count
    database: StoredFile
    artifacts: list[StoredFile]
    drawings: list[StoredDrawing] = Field(default_factory=list, exclude_if=lambda value: not value)
    damage: list[str]

    @model_validator(mode="after")
    def check_version(self):
        if self.drawings and self.format_version == 1:
            raise ValueError("Drawings need format version 2")
        return self

    def summary(self) -> dict:
        return {
            "status": "damaged" if self.damage else "ok",
            "created_at": self.created_at,
            "projects": self.projects,
            "revisions": self.revisions,
            "jobs": self.jobs,
            "artifacts": len(self.artifacts),
            "drawings": len(self.drawings),
            "drawing_bytes": sum(d.size_bytes for d in self.drawings),
            "damage": self.damage,
        }


@dataclass
class Contents:
    """What a database copy holds. needed maps each artifact digest to its first user."""

    projects: int = 0
    revisions: int = 0
    jobs: int = 0
    needed: dict[str, str] = field(default_factory=dict)
    drawings: set[tuple[str, str]] = field(default_factory=set)  # Project ID and digest.
    damage: list[str] = field(default_factory=list)

    def need(self, artifact_id: str, user: str):
        self.needed.setdefault(artifact_id.removeprefix("sha256:"), user)

    def all_damage(self, included: set[str], drawings: set[tuple[str, str]]) -> list[str]:
        lost = sorted(self.needed.keys() - included)
        return [
            *self.damage,
            *(f"artifact sha256:{d} is missing or damaged, used by {self.needed[d]}" for d in lost),
            *lost_drawings(self.drawings - drawings),
        ]


def lost_drawings(keys: set[tuple[str, str]]) -> list[str]:
    return [
        f"drawing sha256:{digest} of project {project} is missing or damaged"
        for project, digest in sorted(keys)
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
        if has_table(db, "drawings"):
            examine_drawings(db, found)
        if has_table(db, "build_rules"):
            found.damage += [f"build {name} cannot be read" for name in RuleStore._read(db)[2]]
        if has_table(db, "added_concerns"):
            lost = ConcernStore.read(db)[1]
            found.damage += [f"added concern {name} cannot be read" for name in lost]
        return found
    finally:
        db.close()


def has_table(db, name: str) -> bool:
    """False for a store that no newer build has opened yet."""
    query = "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?"
    return db.execute(query, (name,)).fetchone() is not None


def holds_rules(path: Path) -> bool:
    with closing(sqlite3.connect(path)) as db:
        query = "SELECT 1 FROM build_rules LIMIT 1"
        return has_table(db, "build_rules") and db.execute(query).fetchone() is not None


def examine_drawings(db, found: Contents):
    columns = "rowid,CAST(project_id AS BLOB),CAST(sha256 AS BLOB)"
    for row, *texts in db.execute(f"SELECT {columns} FROM drawings WHERE state='kept'"):
        project, digest = ((t or b"").decode("utf-8", "backslashreplace") for t in texts)
        try:
            stored = StoredDrawing(
                project_id=project, sha256=digest.removeprefix("sha256:"), size_bytes=0
            )
        except ValidationError:
            found.damage.append(f"drawing record {row} cannot be read")
            continue
        found.drawings.add(stored.key)


def change_copy(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path)
    db.execute("PRAGMA secure_delete=ON")  # Names that leave the copy must not stay in its bytes.
    return db


def prepare_drawings(path: Path, leave_out: bool) -> int:
    """Take uploads and deletions that did not finish out of the copy, or all drawings.

    Returns how many kept drawings it took out.
    """
    db = change_copy(path)
    try:
        if not has_table(db, "drawings"):
            return 0
        count = db.execute("SELECT count(*) FROM drawings WHERE state='kept'").fetchone()[0]
        with db:
            db.execute("DELETE FROM drawings WHERE ? OR state<>'kept'", (leave_out,))
            if leave_out:
                db.execute("DELETE FROM drawing_views")
        return count if leave_out else 0
    finally:
        db.close()


def save_drawings(
    archive: zipfile.ZipFile, data_dir: Path, copy: Path, found: Contents
) -> list[StoredDrawing]:
    """Add the pictures. One that a person deleted meanwhile leaves the copy too."""
    saved, gone, whole = [], [], copy.with_name("drawing")
    for key in sorted(found.drawings):
        try:
            with (data_dir / drawing_file(key)).open("rb") as stream:
                checked = CheckedFile(stream, key[1], ArtifactStore.MAX)
                with whole.open("wb") as out:  # A change now must not leave half an entry.
                    out.writelines(checked)
        except (FileNotFoundError, PermissionError, DomainError):
            if not still_kept(data_dir / DATABASE, key):
                gone.append(key)
            continue  # Otherwise reported as missing or damaged.
        entry = zipfile.ZipInfo(drawing_file(key))  # Not compressed: pictures already are.
        with whole.open("rb") as stream, archive.open(entry, "w") as out:
            shutil.copyfileobj(stream, out)
        saved.append(StoredDrawing(project_id=key[0], sha256=key[1], size_bytes=checked.size_bytes))
    db = change_copy(copy)
    try:
        with db:
            for project, digest in gone:
                key = (project, f"sha256:{digest}")
                db.execute("DELETE FROM drawings WHERE project_id=? AND sha256=?", key)
                db.execute("DELETE FROM drawing_views WHERE project_id=? AND sha256=?", key)
    finally:
        db.close()
    found.drawings.difference_update(gone)
    return saved


def still_kept(database: Path, key: tuple[str, str]) -> bool:
    live = open_database(database, "mode=ro")
    try:
        query = "SELECT 1 FROM drawings WHERE project_id=? AND sha256=? AND state='kept'"
        return live.execute(query, (key[0], f"sha256:{key[1]}")).fetchone() is not None
    finally:
        live.close()


def clean_restored(path: Path):
    """The person decides again what AI clients may see. Records that VES never saves go, because
    a start acts on those with the state "deleting"."""
    db = change_copy(path)
    try:
        if has_table(db, "drawings"):
            with db:
                db.execute("DELETE FROM settings WHERE name='ai_may_see_drawings'")
                known = "project_id IN (SELECT id FROM projects)"
                db.execute(f"DELETE FROM drawings WHERE state<>'kept' OR NOT {known}")
                db.execute(f"DELETE FROM drawing_views WHERE NOT {known}")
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
    if missing := expected - present - ADDED_TABLES:  # Opening a store adds these.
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


def create_backup(
    data_dir: Path, target: Path, allow_damaged: bool = False, leave_out_drawings: bool = False
) -> dict:
    data_dir, target = data_dir.resolve(), new_target(target)
    if not (data_dir / DATABASE).is_file():
        raise DomainError("not_found", f"No project store in {data_dir}", 404)
    if data_dir == target or data_dir in target.parents:
        raise DomainError("output_path", "Save the backup outside the data directory")
    if os.path.lexists(target):
        raise DomainError("output_path", f"Already exists and is not replaced: {target}", 409)
    with clear_errors(), staging_folder(target) as folder:
        copy_database(data_dir / DATABASE, folder / DATABASE)
        left_out = prepare_drawings(folder / DATABASE, leave_out_drawings)
        found = examine(folder / DATABASE)
        store, artifacts, staged = ArtifactStore(data_dir / "artifacts"), [], folder / "backup.zip"
        with zipfile.ZipFile(staged, "x", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
            drawings = []
            if found.drawings:  # First, because this can still change the copy of the database.
                drawings = save_drawings(archive, data_dir, folder / DATABASE, found)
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
                format_version=2 if found.drawings else 1,
                ves_version=installed_version("vehicle-engineering-studio"),
                created_at=now(),
                projects=found.projects,
                revisions=found.revisions,
                jobs=found.jobs,
                database=database,
                artifacts=artifacts,
                drawings=drawings,
                damage=found.all_damage({a.sha256 for a in artifacts}, {d.key for d in drawings}),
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
    result = {**manifest.summary(), "backup": str(target), "size_bytes": target.stat().st_size}
    if left_out:
        result["drawings_left_out"] = left_out
    return result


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
        if raw.get("format_version") not in (1, 2) or raw.get("store_version") != STORE_VERSION:
            raise DomainError("unsupported_backup", "This backup needs another version of VES")
        manifest = Manifest.model_validate(raw)
    except (ValueError, RecursionError) as error:
        raise invalid("the manifest cannot be read") from error
    files = {DATABASE: manifest.database}
    files |= {f"artifacts/{a.sha256}": a for a in manifest.artifacts}
    files |= {drawing_file(d.key): d for d in manifest.drawings}
    count = 1 + len(manifest.artifacts) + len(manifest.drawings)
    if len(files) != count or entries.keys() != {MANIFEST, *files}:
        raise invalid("its files are not the ones in the manifest")
    for name, stored in files.items():
        too_large = name != DATABASE and stored.size_bytes > ArtifactStore.MAX
        if entries[name].file_size != stored.size_bytes or too_large:
            raise invalid(f"{name} has the wrong size")
    return manifest


def read_files(archive: zipfile.ZipFile, manifest: Manifest, folder: Path | None = None):
    """Check every digest. With a folder, also write the database there, and the other files if it
    has a folder for artifacts.

    Target names come from the checked manifest and never from the archive.
    """
    copy_entry(archive, DATABASE, manifest.database, folder and folder / DATABASE)
    keep = folder is not None and (folder / "artifacts").is_dir()
    for stored in manifest.artifacts:
        name = f"artifacts/{stored.sha256}"
        copy_entry(archive, name, stored, folder / "artifacts" / stored.sha256 if keep else None)
    for stored in manifest.drawings:
        name = drawing_file(stored.key)
        if keep:
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
        copy_entry(archive, name, stored, folder / name if keep else None)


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
    drawings = {d.key for d in manifest.drawings}
    counts = (manifest.projects, manifest.revisions, manifest.jobs)
    if (found.projects, found.revisions, found.jobs) != counts:
        raise invalid("its contents are not the ones in the manifest")
    if included - found.needed.keys() or drawings - found.drawings:
        raise invalid("its contents are not the ones in the manifest")
    damage = found.all_damage(included, drawings)
    unnoticed = set(found.damage) - set(manifest.damage)
    if manifest.format_version == 1:  # A build that does not know drawings left them out.
        unnoticed |= set(lost_drawings(found.drawings))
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
        if manifest.drawings and in_checkout(target):
            message = "This backup holds drawings. Restore it to a folder outside any Git checkout"
            raise DomainError("unsuitable_folder", message, 409)
        files = [manifest.database, *manifest.artifacts, *manifest.drawings]
        size = sum(stored.size_bytes for stored in files)
        require_space(target.parent, size)
        with staging_folder(target) as folder:
            (folder / "artifacts").mkdir()
            read_files(archive, manifest, folder)
            manifest = check_contents(folder, manifest)
            refuse_damage(manifest.damage, allow_damaged, "This backup")
            if in_checkout(target) and holds_rules(folder / DATABASE):
                message = "This backup holds build rules. Restore it outside any Git checkout"
                raise DomainError("unsuitable_folder", message, 409)
            clean_restored(folder / DATABASE)
            for place in (folder / DATABASE, *(p for p in folder.rglob("*") if p.is_dir()), folder):
                flush(place)
            if os.name == "nt" and target.exists():
                target.rmdir()  # Fails if something was added meanwhile.
            os.rename(folder, target)  # POSIX replaces only an empty folder.
            flush(target.parent)
    return {**manifest.summary(), "data_dir": str(target)}


def is_empty_folder(path: Path) -> bool:
    return path.is_dir() and not path.is_symlink() and not any(path.iterdir())
