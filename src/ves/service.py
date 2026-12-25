"""Transactional local project authority. Adapters never maintain their own state."""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import zlib
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import BinaryIO
from uuid import UUID, uuid4

from pydantic import ValidationError

from ves.assembly import Assembly, Finding, inspect_assembly
from ves.contracts import (
    Activity,
    ActivityList,
    Artifact,
    Asker,
    Checkpoint,
    Command,
    CommandResult,
    CreateProject,
    ProjectSummary,
    RevisionSummary,
    Snapshot,
    content_version,
)
from ves.graph import GenerationGraph, GraphStatus, dirty_nodes, fingerprints


class DomainError(Exception):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status

    def as_dict(self):
        return {"code": self.code, "message": self.message}


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


STORE_VERSION = 3
# What a rollback restores, in the order of content_version.
CONTENT = ("vehicle_spec", "assembly", "graph", "outlines")
LOCK_TIMEOUT_S = 10

TABLES = """
    CREATE TABLE IF NOT EXISTS projects (
        id TEXT PRIMARY KEY, revision INTEGER NOT NULL,
        creation_key TEXT UNIQUE NOT NULL, create_request TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS receipts (
        project_id TEXT NOT NULL REFERENCES projects(id), key TEXT NOT NULL,
        request TEXT NOT NULL, result TEXT NOT NULL, PRIMARY KEY(project_id, key));
    CREATE TABLE IF NOT EXISTS revision_data (
        project_id TEXT NOT NULL REFERENCES projects(id), revision INTEGER NOT NULL,
        data BLOB NOT NULL, sha256 TEXT NOT NULL, PRIMARY KEY(project_id, revision));
    CREATE TABLE IF NOT EXISTS revision_log (
        project_id TEXT NOT NULL REFERENCES projects(id), revision INTEGER NOT NULL,
        operation TEXT, created_at TEXT, PRIMARY KEY(project_id, revision)) WITHOUT ROWID;
    CREATE TABLE IF NOT EXISTS identities (
        project_id TEXT NOT NULL REFERENCES projects(id), kind TEXT NOT NULL, id TEXT NOT NULL,
        latest INTEGER NOT NULL, PRIMARY KEY(project_id, kind, id)) WITHOUT ROWID;
    CREATE TABLE IF NOT EXISTS builds (
        project_id TEXT NOT NULL REFERENCES projects(id), fingerprint TEXT NOT NULL,
        job_id TEXT NOT NULL, PRIMARY KEY(project_id, fingerprint)) WITHOUT ROWID;
    CREATE TABLE IF NOT EXISTS jobs (
        id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), key TEXT NOT NULL,
        request TEXT NOT NULL, job_type TEXT NOT NULL, params TEXT NOT NULL,
        inputs TEXT NOT NULL, node_id TEXT, fingerprint TEXT, base_revision INTEGER NOT NULL,
        status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL,
        timeout_s INTEGER NOT NULL, cancel_requested INTEGER NOT NULL DEFAULT 0,
        next_run REAL NOT NULL, lease TEXT, lease_expires REAL,
        created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT,
        error TEXT, report TEXT, artifacts TEXT, new_revision INTEGER,
        UNIQUE(project_id, key));
    CREATE INDEX IF NOT EXISTS jobs_by_status ON jobs(status, next_run);
    CREATE TABLE IF NOT EXISTS settings (
        scope TEXT NOT NULL, name TEXT NOT NULL, value TEXT NOT NULL, version INTEGER NOT NULL,
        PRIMARY KEY(scope, name)) WITHOUT ROWID;
    CREATE TABLE IF NOT EXISTS drawings (
        project_id TEXT NOT NULL REFERENCES projects(id), sha256 TEXT NOT NULL,
        state TEXT NOT NULL, name TEXT NOT NULL, media_type TEXT, size_bytes INTEGER,
        added_at TEXT NOT NULL, last_used_at TEXT NOT NULL, PRIMARY KEY(project_id, sha256));
    CREATE TABLE IF NOT EXISTS drawing_views (
        project_id TEXT NOT NULL REFERENCES projects(id), view TEXT NOT NULL,
        sha256 TEXT, place TEXT, version INTEGER NOT NULL, PRIMARY KEY(project_id, view));
    CREATE TABLE IF NOT EXISTS activity (
        id INTEGER PRIMARY KEY, at TEXT NOT NULL, action TEXT NOT NULL, by TEXT NOT NULL,
        project_id TEXT, subject TEXT NOT NULL, size_bytes INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS build_rules (
        kind TEXT NOT NULL, id TEXT NOT NULL, version INTEGER NOT NULL, data TEXT NOT NULL,
        key TEXT UNIQUE NOT NULL, request TEXT NOT NULL, created_at TEXT NOT NULL,
        PRIMARY KEY(kind, id, version));
    CREATE TABLE IF NOT EXISTS added_concerns (
        job_id TEXT NOT NULL REFERENCES jobs(id), id TEXT NOT NULL, version INTEGER NOT NULL,
        data TEXT NOT NULL, key TEXT UNIQUE NOT NULL, request TEXT NOT NULL,
        PRIMARY KEY(id, version));
    CREATE INDEX IF NOT EXISTS added_concerns_by_job ON added_concerns(job_id);
"""
# Added within version 3. Older builds ignore them, and opening a store adds them.
ADDED_TABLES = {
    "revision_log",
    "settings",
    "drawings",
    "drawing_views",
    "activity",
    "build_rules",
    "added_concerns",
}
ACTIVITIES = 10_000
READS = "('drawing_read','build_picture_read')"  # All other activities are deletions.


# Receipts name the command behind each older revision. Nothing recorded its time. Every lookup uses
# a full key, so the work grows with the number of rows and not with its square.
FILL_REVISION_LOG = (
    """INSERT OR IGNORE INTO revision_log
       SELECT project_id, revision, operation, NULL FROM (
           SELECT project_id,
               CASE WHEN json_valid(result)
                   THEN json_extract(result, '$.new_revision') END revision,
               CASE WHEN json_valid(request)
                   THEN json_extract(request, '$.operation') END operation
           FROM receipts) named
       WHERE EXISTS (SELECT 1 FROM revision_data d
           WHERE d.project_id=named.project_id AND d.revision=named.revision)""",
    """INSERT OR IGNORE INTO revision_log
       SELECT project_id, revision, CASE revision WHEN 0 THEN 'create_project' END, NULL
       FROM revision_data""",
)


# What the command behind each revision was about, for revisions from the second to the third value.
NAMES = """
    SELECT made, CAST(CASE WHEN json_valid(request) THEN coalesce(
        json_extract(request, '$.args.slug'), json_extract(request, '$.args.name'),
        json_extract(request, '$.args.label')) END AS BLOB)
    FROM (SELECT request, CASE WHEN json_valid(result)
              THEN json_extract(result, '$.new_revision') END made
          FROM receipts WHERE project_id=?)
    WHERE made BETWEEN ? AND ?"""


def stored_name(create_request: bytes) -> str | None:
    try:
        return CreateProject.model_validate_json(create_request).name
    except ValidationError:
        return None


def record_activity(
    db, action: str, by: Asker, project_id: str | None, subject: str, size_bytes: int
) -> int:
    """Part of the caller's transaction. It names no file: names of deleted drawings must go."""
    fields = (now(), action, by, project_id, subject, size_bytes)
    last = db.execute(
        "INSERT INTO activity (at,action,by,project_id,subject,size_bytes) VALUES (?,?,?,?,?,?)",
        fields,
    ).lastrowid
    # Reads and deletions have their own room, so that no number of reads pushes a deletion out.
    same = f"coalesce(action IN {READS},0)=?"
    db.execute(
        f"""DELETE FROM activity WHERE {same} AND id<=(SELECT id FROM activity WHERE {same}
            ORDER BY id DESC LIMIT 1 OFFSET ?)""",
        (*[action in READS] * 2, ACTIVITIES),
    )
    return last


def page_size(limit: int) -> int:
    return max(1, min(limit, 500))


def now() -> str:
    return datetime.now(UTC).isoformat()


def older_than_a_day(time: str | None) -> bool:
    """False for a time that is unknown, unreadable or in the future."""
    try:
        return datetime.now(UTC) - datetime.fromisoformat(time or "") > timedelta(days=1)
    except (ValueError, TypeError):
        return False


def log_revision(db, project_id: str, revision: int, operation: str):
    db.execute(
        "INSERT INTO revision_log VALUES (?,?,?,?)", (project_id, revision, operation, now())
    )


def write_revision(db, project_id: str, revision: int, data: bytes):
    db.execute(
        "INSERT INTO revision_data VALUES (?,?,?,?)",
        (project_id, revision, zlib.compress(data), hashlib.sha256(data).hexdigest()),
    )


def is_snapshot_of(data: bytes, project_id: str, revision: int) -> bool:
    """Whether data is a JSON object for this row. Its contents are not judged."""
    try:
        value = json.loads(data)
    except ValueError:
        return False
    return isinstance(value, dict) and (value.get("project_id"), value.get("revision")) == (
        project_id,
        revision,
    )


def not_upgraded(project_id: str, what: str) -> DomainError:
    message = f"Store not upgraded and not changed: project {project_id} {what}"
    return DomainError("revision_corrupt", message, 409)


def read_revision(db, project_id: str, revision: int) -> str:
    """Return the exact stored JSON text. Every read checks the digest."""
    row = db.execute(
        "SELECT data,sha256 FROM revision_data WHERE project_id=? AND revision=?",
        (project_id, revision),
    ).fetchone()
    if not row:
        raise DomainError("not_found", "Revision does not exist", 404)
    try:
        data = zlib.decompress(row[0])
    except zlib.error:
        data = b""
    if hashlib.sha256(data).hexdigest() != row[1]:
        raise DomainError("revision_corrupt", f"Revision {revision} failed its digest", 409)
    return data.decode()


def upsert(items: list, item, field: str) -> list:
    key = getattr(item, field)
    if any(getattr(i, field) == key for i in items):
        return [item if getattr(i, field) == key else i for i in items]
    return [*items, item]


def remove(items: list, key, field: str, label: str) -> list:
    if not any(getattr(i, field) == key for i in items):
        raise DomainError("not_found", f"{label} does not exist", 404)
    return [i for i in items if getattr(i, field) != key]


def validation_reasons(error: ValidationError) -> str:
    """Name the field of each problem, such as recipe.steps.0.extrude.distance."""
    reasons = []
    for problem in error.errors(include_url=False, include_input=False):
        text = problem["msg"].removeprefix("Value error, ")
        if problem["type"] == "union_tag_invalid":  # Pydantic's own text repeats the input.
            text = f"{problem['ctx']['discriminator']} must be {problem['ctx']['expected_tags']}"
        # A key can be any text from the request, so only a plain name is repeated.
        names = (str(part) for part in problem["loc"])
        field = ".".join(
            n if re.fullmatch(r"[\w.\[\]-]{1,64}", n, re.ASCII) else "?" for n in names
        )
        reasons.append(f"{field}: {text}" if field else text)
    return "; ".join(reasons)


def edit_assembly(assembly: Assembly, command: Command) -> Assembly:
    """Apply one typed edit. The whole result is revalidated, so references cannot dangle."""
    args, changes = command.args, {}
    if command.operation == "define_material":
        changes["materials"] = upsert(assembly.materials, args, "material_id")
    elif command.operation == "define_part":
        changes["parts"] = [*assembly.parts, args]
    elif command.operation == "attach_component":
        changes["instances"] = upsert(assembly.instances, args, "instance_id")
    elif command.operation == "detach_component":
        target = args.instance_id
        changes["instances"] = remove(assembly.instances, target, "instance_id", "Instance")
        if any(i.parent_id == target for i in assembly.instances):
            raise DomainError("has_children", "Detach or move child instances first", 409)
        changes["joints"] = [j for j in assembly.joints if j.child_instance_id != target]
        changes["mates"] = [
            m for m in assembly.mates if target not in (m.a.instance_id, m.b.instance_id)
        ]
    elif command.operation == "define_joint":
        changes["joints"] = upsert(assembly.joints, args, "joint_id")
    elif command.operation == "connect_sockets":
        changes["mates"] = upsert(assembly.mates, args, "mate_id")
    elif command.operation == "disconnect_sockets":
        changes["mates"] = remove(assembly.mates, args.mate_id, "mate_id", "Mate")
    elif command.operation == "remove_joint":
        changes["joints"] = remove(assembly.joints, args.joint_id, "joint_id", "Joint")
    else:
        raise DomainError("unsupported_operation", f"{command.operation} is not an assembly edit")
    fields = {name: getattr(assembly, name) for name in Assembly.model_fields}
    try:
        return Assembly(**{**fields, **changes})
    except ValidationError as error:
        raise DomainError("invalid_assembly", validation_reasons(error)) from error


FORMER_FOLDER = Path("Build/projects")  # The default of older builds, inside the checkout.


def user_folder() -> Path:
    """The project folder of the installed window, see main.rs. It lies outside any checkout."""
    if sys.platform == "win32":
        found = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 26, None, 0, found):  # Roaming AppData.
            raise DomainError("no_data_folder", "Windows names no AppData folder; use --data-dir")
        base = Path(found.value)
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", ""))
        if not base.is_absolute():
            base = Path.home() / ".local/share"
    return base / "studio.ves.desktop" / "projects"


def in_checkout(folder: Path) -> bool:
    """Whether what is written there could be published by mistake."""
    return any((place / ".git").exists() for place in (folder, *folder.parents))


def has_projects(folder: Path) -> bool:
    """False without a store, or with one that only a start of VES made. It creates nothing."""
    file = folder.resolve() / "projects.sqlite"
    if not file.exists():
        return False
    try:
        with closing(sqlite3.connect(f"{file.as_uri()}?mode=ro", uri=True)) as db:
            return db.execute("SELECT 1 FROM projects LIMIT 1").fetchone() is not None
    except sqlite3.Error:
        return True  # A store that cannot be read may hold projects.


def default_folder() -> Path:
    """Where projects are when nobody names a folder. Projects in the former folder stay in use."""
    if named := os.environ.get("VES_DATA_DIR"):
        return Path(named)
    return FORMER_FOLDER if has_projects(FORMER_FOLDER) else user_folder()


def folder_note(folder: Path) -> str | None:
    """How to leave the former folder, for a person who did not choose it."""
    if folder != FORMER_FOLDER or os.environ.get("VES_DATA_DIR"):
        return None
    old, new = folder.resolve(), user_folder()
    if has_projects(new):
        way = f"Other projects are in {new}, the folder of the desktop window. Open them with"
        way += " --data-dir."
    else:
        way = f"The new default is {new}. To change over, stop VES, run `ves backup NEW_FILE`,"
        if new.is_dir() and any(new.iterdir()):
            way += " rename that new folder, which holds no projects, run"
        way += f' `ves restore NEW_FILE "{new}"`, then rename the old folder.'
    return (
        f"Your projects are in {old}, the former default folder. VES goes on using them there, but"
        f" vehicles from real drawings cannot be built inside a Git checkout. {way}"
        " See docs/runbooks/backup.md."
    )


class ProjectService:
    """Single-user local store. SQLite BEGIN IMMEDIATE serializes process writers."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / "projects.sqlite"
        self.artifacts = ArtifactStore(self.root / "artifacts")
        deadline = time.monotonic() + LOCK_TIMEOUT_S
        while True:
            try:
                return self._open()
            except DomainError as error:
                # SQLite does not wait for its lock while a new file switches to WAL.
                if error.code != "store_busy" or time.monotonic() > deadline:
                    raise
            time.sleep(0.05)

    def _open(self):
        with self._connect() as db:
            if db.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
                db.execute("PRAGMA journal_mode=WAL")
            if not self._current(db):
                self._migrate(db)

    def _current(self, db) -> bool:
        tables = {name for (name,) in db.execute("SELECT name FROM sqlite_master")}
        return self._version(db) == STORE_VERSION and tables >= ADDED_TABLES

    @staticmethod
    def _version(db) -> int:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version not in range(STORE_VERSION + 1):
            raise DomainError("unsupported_store", f"Store version {version} is unsupported", 503)
        return version

    def _migrate(self, db):
        """Move any older store to version 3 in one transaction, after a full backup."""
        db.execute("BEGIN IMMEDIATE")
        if self._current(db):  # Another process finished first.
            return
        version = self._version(db)
        # Version 0 is a new file, or an old build stopped before it recorded version 1.
        old = db.execute("SELECT 1 FROM sqlite_master WHERE name='revisions'").fetchone()
        if old:
            self._backup(version)
        for statement in TABLES.split(";"):
            db.execute(statement)
        if old:
            for project_id, head in db.execute("SELECT id,revision FROM projects").fetchall():
                self._migrate_project(db, project_id, head)
            db.execute("DROP TABLE revisions")
        for statement in FILL_REVISION_LOG:
            db.execute(statement)
        db.execute(f"PRAGMA user_version={STORE_VERSION}")
        db.commit()
        if old:
            try:
                db.execute("VACUUM")
            except sqlite3.OperationalError:
                pass  # Another reader is open. The free pages are reused by later writes.

    def _backup(self, version: int):
        """Replacing an earlier backup is safe: the live store is still complete and older."""
        target = self.root / f"projects.v{version}.backup.sqlite"
        staging = self.root / f".backup-{uuid4()}"
        source, copy = sqlite3.connect(self.db_path), sqlite3.connect(staging)
        try:
            try:
                source.backup(copy)
            finally:
                copy.close()
                source.close()
            os.replace(staging, target)
        finally:
            for suffix in ("", "-journal"):  # A failed write can leave its journal behind.
                staging.with_name(staging.name + suffix).unlink(missing_ok=True)

    @staticmethod
    def _migrate_project(db, project_id: str, head: int):
        """Copy every revision byte for byte. Damaged history stops the whole upgrade."""
        rows = db.execute(
            """SELECT revision,CAST(snapshot AS BLOB) FROM revisions
               WHERE project_id=? ORDER BY revision""",
            (project_id,),
        )
        expected, latest = 0, b""
        for revision, data in rows:
            if revision != expected:
                break
            if not is_snapshot_of(data, project_id, revision):
                raise not_upgraded(project_id, f"revision {revision} is damaged")
            write_revision(db, project_id, revision, data)
            expected, latest = revision + 1, data
        if expected != head + 1:
            raise not_upgraded(project_id, f"revision {expected} is missing or unexpected")
        for key, text in db.execute(
            "SELECT key,result FROM receipts WHERE project_id=?", (project_id,)
        ).fetchall():
            try:
                result = json.loads(text)
                snapshot = canonical(result.pop("snapshot"))
                stored = json.loads(read_revision(db, project_id, result["new_revision"]))
            except (DomainError, ValueError, KeyError, TypeError, AttributeError) as error:
                raise not_upgraded(project_id, f"receipt {key!r} is damaged") from error
            # A receipt that disagrees with its revision keeps its own copy.
            if snapshot == canonical(stored):
                db.execute(
                    "UPDATE receipts SET result=? WHERE project_id=? AND key=?",
                    (canonical(result), project_id, key),
                )
        # Parts were never removed before version 3, so the last revision holds every number used.
        try:
            snapshot = Snapshot.model_validate_json(latest)
        except ValidationError as error:
            raise not_upgraded(project_id, f"revision {head} is not a valid snapshot") from error
        for part in snapshot.assembly.parts if snapshot.assembly else []:
            ProjectService._claim(db, project_id, "part", part.part_id, part.revision)
        if snapshot.vehicle_spec:
            ProjectService._claim(db, project_id, "vehicle", snapshot.vehicle_spec.vehicle_id, 1)

    @staticmethod
    def _claim(db, project_id: str, kind: str, identifier: UUID, latest: int):
        """Remember identities across rollback, so a number never gets a second meaning."""
        db.execute(
            """INSERT INTO identities VALUES (?,?,?,?) ON CONFLICT(project_id,kind,id)
               DO UPDATE SET latest=max(latest,excluded.latest)""",
            (project_id, kind, str(identifier), latest),
        )

    @contextmanager
    def _connect(self):
        try:
            db = sqlite3.connect(self.db_path, timeout=LOCK_TIMEOUT_S)
            try:
                db.execute("PRAGMA foreign_keys=ON")
                # Deleted text must not stay in the file or in a backup. Not every SQLite does this.
                db.execute("PRAGMA secure_delete=ON")
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise
            finally:
                db.close()
        except OverflowError as error:
            raise DomainError("out_of_range", "A number is too large for the store") from error
        except sqlite3.Error as error:
            code = getattr(error, "sqlite_errorcode", 0) & 0xFF
            if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise DomainError("store_busy", "Another writer is active; retry", 503) from error
            raise DomainError("store_error", f"Project store failed: {error}", 503) from error

    def create_project(self, request: CreateProject) -> Snapshot:
        encoded = canonical(request.model_dump(mode="json"))
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT id,create_request FROM projects WHERE creation_key=?",
                (request.creation_key,),
            ).fetchone()
            if existing:
                if existing[1] != encoded:
                    raise DomainError(
                        "idempotency_conflict", "Creation key has different input", 409
                    )
                return self._snapshot(db, existing[0], 0)
            snapshot = Snapshot(project_id=uuid4(), name=request.name, revision=0)
            db.execute(
                "INSERT INTO projects VALUES (?,?,?,?)",
                (str(snapshot.project_id), 0, request.creation_key, encoded),
            )
            write_revision(db, str(snapshot.project_id), 0, snapshot.model_dump_json().encode())
            log_revision(db, str(snapshot.project_id), 0, "create_project")
            return snapshot

    @staticmethod
    def _snapshot(db, project_id, revision=None) -> Snapshot:
        project = db.execute(
            "SELECT revision FROM projects WHERE id=?", (str(project_id),)
        ).fetchone()
        if not project:
            raise DomainError("not_found", "Project does not exist", 404)
        revision = project[0] if revision is None else revision
        return Snapshot.model_validate_json(read_revision(db, str(project_id), revision))

    def get_project(self, project_id: UUID, revision: int | None = None) -> Snapshot:
        with self._connect() as db:
            return self._snapshot(db, project_id, revision)

    def list_projects(self, limit: int = 100, after: UUID | None = None) -> list[ProjectSummary]:
        """Ordered by ID. For the next page, pass the last ID received as after."""
        with self._connect() as db:
            rows = db.execute(
                """SELECT id,CAST(create_request AS BLOB),revision FROM projects
                   WHERE id>? ORDER BY id LIMIT ?""",
                (str(after or ""), page_size(limit)),
            ).fetchall()
        return [
            ProjectSummary(project_id=i, name=stored_name(request), revision=head)
            for i, request, head in rows
        ]

    def list_revisions(
        self, project_id: UUID, limit: int = 100, before: int | None = None
    ) -> list[RevisionSummary]:
        """Newest first. For the next page, pass the last revision received as before."""
        with self._connect() as db:
            head = db.execute(
                "SELECT revision FROM projects WHERE id=?", (str(project_id),)
            ).fetchone()
            if not head:
                raise DomainError("not_found", "Project does not exist", 404)
            rows = db.execute(
                """SELECT revision,operation,created_at
                   FROM revision_data LEFT JOIN revision_log USING (project_id, revision)
                   WHERE project_id=? AND revision<? ORDER BY revision DESC LIMIT ?""",
                (str(project_id), head[0] + 1 if before is None else before, page_size(limit)),
            ).fetchall()
            names = {}
            if rows:
                span = (str(project_id), rows[-1][0], rows[0][0])
                names = {r: n.decode("utf-8", "replace") for r, n in db.execute(NAMES, span) if n}
        return [
            RevisionSummary(revision=r, operation=o, created_at=t, name=names.get(r))
            for r, o, t in rows
        ]

    def activity(
        self, project_id: UUID | None = None, limit: int = 100, deletions: bool = False
    ) -> ActivityList:
        """What AI clients read and what was deleted, newest first, or only the deletions."""
        texts = ("a.at", "a.action", "a.by", "a.project_id", "a.subject", "d.name")
        with self._connect() as db:
            rows = db.execute(
                f"""SELECT {",".join(f"CAST({t} AS BLOB)" for t in texts)},a.size_bytes
                    FROM activity a LEFT JOIN drawings d ON d.project_id=a.project_id
                    AND d.sha256=a.subject AND d.state='kept'
                    WHERE (? IS NULL OR a.project_id=?)
                    AND NOT (? AND coalesce(a.action IN {READS},0)) ORDER BY a.id DESC LIMIT ?""",
                (*[project_id and str(project_id)] * 2, deletions, page_size(limit)),
            ).fetchall()
        entries, unreadable = [], 0
        for *row, size in rows:
            try:
                at, action, by, project, subject, name = (t and t.decode() for t in row)
                entry = {"at": at, "action": action, "by": by, "project_id": project}
                entry |= {"subject": subject, "name": name, "size_bytes": size}
                entries.append(Activity.model_validate(entry))
            except ValueError:
                unreadable += 1
        return ActivityList(entries=entries, unreadable=unreadable)

    def inspect(self, project_id: UUID, revision: int | None = None) -> list[Finding]:
        snapshot = self.get_project(project_id, revision)
        if snapshot.assembly is None:
            return []
        missing = [
            Finding(
                rule="artifact-missing",
                severity="error",
                subject_ids=[part.part_id],
                part_revision=part.revision,
                message=f"{part.slug} revision {part.revision} needs {source.artifact_id}",
            )
            for part in snapshot.assembly.parts
            for source in part.artifacts
            if not self.artifacts.exists(source.artifact_id)
        ]
        return [*inspect_assembly(snapshot.assembly), *missing]

    @staticmethod
    def _fingerprints(snapshot: Snapshot) -> dict[str, str]:
        materials = snapshot.assembly.materials if snapshot.assembly else ()
        graph = snapshot.graph or GenerationGraph()
        return fingerprints(graph, snapshot.vehicle_spec, materials)

    def _built(self, db, project_id: UUID, prints: dict[str, str]) -> tuple[dict, list[str]]:
        """Job ID by fingerprint for usable builds, and the nodes whose build lost a file."""
        rows = db.execute(
            """SELECT b.fingerprint,b.job_id,j.artifacts FROM builds b
               LEFT JOIN jobs j ON j.id=b.job_id WHERE b.project_id=?""",
            (str(project_id),),
        )
        builds = {digest: (job_id, artifacts) for digest, job_id, artifacts in rows}
        built, missing = {}, []
        for node_id, digest in prints.items():
            if digest not in builds:
                continue
            job_id, artifacts = builds[digest]
            if all(self.artifacts.exists(a["artifact_id"]) for a in json.loads(artifacts or "[]")):
                built[digest] = job_id
            else:
                missing.append(node_id)
        return built, missing

    def graph_status(self, project_id: UUID, revision: int | None = None) -> GraphStatus:
        with self._connect() as db:
            db.execute("BEGIN")
            snapshot = self._snapshot(db, project_id, revision)
            prints = self._fingerprints(snapshot)
            built, missing = self._built(db, project_id, prints)
        return GraphStatus(
            revision=snapshot.revision,
            order=list(prints),
            dirty=dirty_nodes(prints, built),
            missing_outputs=missing,
        )

    def submit(self, command: Command) -> CommandResult:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            return self._apply(db, command)

    def _replay(self, db, project_id: str, result: str) -> CommandResult:
        value = json.loads(result)
        if "snapshot" not in value:
            value["snapshot"] = json.loads(read_revision(db, project_id, value["new_revision"]))
        return CommandResult.model_validate_json(json.dumps({**value, "replayed": True}))

    def _candidate(self, db, current: Snapshot, command: Command) -> Snapshot:
        """Build and validate the next snapshot without writing anything."""
        args, project_id = command.args, str(command.project_id)
        changes = {}
        if command.operation == "set_vehicle_spec":
            known = db.execute(
                "SELECT id FROM identities WHERE project_id=? AND kind='vehicle'", (project_id,)
            ).fetchone()
            if known and known[0] != str(args.vehicle_id):
                raise DomainError("identity_change", "A vehicle ID cannot be replaced")
            # Checked here and not in the contract, so specs saved by older builds stay readable.
            known_mm = [args.wheelbase_mm, args.front_overhang_mm, args.rear_overhang_mm]
            if args.length_mm and None in known_mm:
                if sum(v or 0 for v in known_mm) >= args.length_mm:
                    raise DomainError(
                        "invalid_dimensions", "Wheelbase and known overhang leave no length"
                    )
            changes["vehicle_spec"] = args
        elif command.operation == "create_checkpoint":
            if len(current.checkpoints) >= 256:
                raise DomainError("checkpoint_limit", "This prototype allows 256 checkpoints")
            changes["checkpoints"] = [
                *current.checkpoints,
                Checkpoint(
                    checkpoint_id=uuid4(), label=args.label, source_revision=current.revision
                ),
            ]
        elif command.operation == "rollback":
            if args.revision >= current.revision:
                raise DomainError("rollback_target", "Roll back to an earlier revision")
            target = self._snapshot(db, project_id, args.revision)
            for name in CONTENT:
                changes[name] = getattr(target, name)
        elif command.operation in ("define_node", "remove_node"):
            nodes = current.graph.nodes if current.graph else []
            if command.operation == "define_node":
                nodes = upsert(nodes, args, "node_id")
            else:
                nodes = remove(nodes, args.node_id, "node_id", "Graph node")
            try:
                changes["graph"] = GenerationGraph(nodes=nodes)
            except ValidationError as error:
                raise DomainError("invalid_graph", validation_reasons(error)) from error
        elif command.operation == "define_outline":
            changes["outlines"] = upsert(current.outlines or [], args, "outline_id")
        elif command.operation == "remove_outline":
            changes["outlines"] = remove(
                current.outlines or [], args.outline_id, "outline_id", "Outline"
            )
        else:
            if command.operation == "define_part":
                self._require_next_revision(db, project_id, args.part_id, args.revision)
                self._require_artifacts(args)
            changes["assembly"] = edit_assembly(current.assembly or Assembly(), command)
        # Content goes in as it is: checking the lines of a stored outline again takes long.
        content = {name: changes.pop(name, getattr(current, name)) for name in CONTENT}
        fields = {**current.model_dump(exclude=set(CONTENT)), **changes, **content}
        fields["schema_version"] = content_version(*content.values())
        try:
            return Snapshot.model_validate({**fields, "revision": current.revision + 1})
        except ValidationError as error:
            code = "invalid_outline" if command.operation == "define_outline" else "invalid_graph"
            raise DomainError(code, validation_reasons(error)) from error

    @staticmethod
    def _require_next_revision(db, project_id: str, part_id: UUID, revision: int):
        used = db.execute(
            "SELECT latest FROM identities WHERE project_id=? AND kind='part' AND id=?",
            (project_id, str(part_id)),
        ).fetchone()
        latest = used[0] if used else 0
        if revision != latest + 1:
            raise DomainError(
                "part_revision", f"Part revisions are immutable; next is {latest + 1}", 409
            )

    def _require_artifacts(self, part):
        """New part revisions need every artifact present and intact. Old revisions never do."""
        for source in part.artifacts:
            try:
                self.artifacts.get(source.artifact_id)
            except DomainError as error:
                if error.code != "not_found":
                    raise
                raise DomainError(
                    "artifact_missing", f"{part.slug} needs {source.artifact_id}"
                ) from error

    def _apply(self, db, command: Command) -> CommandResult:
        """Run one command inside the caller's write transaction."""
        request = canonical(command.model_dump(mode="json"))
        project_id = str(command.project_id)
        prior = db.execute(
            "SELECT request,result FROM receipts WHERE project_id=? AND key=?",
            (project_id, command.idempotency_key),
        ).fetchone()
        if prior:
            if prior[0] != request:
                raise DomainError("idempotency_conflict", "Key reused with different command", 409)
            return self._replay(db, project_id, prior[1])
        current = self._snapshot(db, project_id)
        if current.revision != command.base_revision:
            raise DomainError("stale_revision", f"Current revision is {current.revision}", 409)
        candidate = self._candidate(db, current, command)
        if command.dry_run:
            return CommandResult(
                status="dry_run",
                project_id=command.project_id,
                new_revision=current.revision,
                snapshot=current,
            )
        result = CommandResult(
            status="applied",
            project_id=command.project_id,
            new_revision=candidate.revision,
            snapshot=candidate,
        )
        write_revision(db, project_id, candidate.revision, candidate.model_dump_json().encode())
        log_revision(db, project_id, candidate.revision, command.operation)
        if command.operation == "define_part":
            self._claim(db, project_id, "part", command.args.part_id, command.args.revision)
        elif command.operation == "set_vehicle_spec":
            self._claim(db, project_id, "vehicle", command.args.vehicle_id, 1)
        db.execute("UPDATE projects SET revision=? WHERE id=?", (candidate.revision, project_id))
        db.execute(
            "INSERT INTO receipts VALUES (?,?,?,?)",
            (
                project_id,
                command.idempotency_key,
                request,
                canonical(result.model_dump(mode="json", exclude={"snapshot"})),
            ),
        )
        return result


class CheckedFile:
    """An open artifact whose bytes matched its digest.

    Another program can still write into the file. So every block is compared again after it is
    read, and a changed block is never handed out.
    """

    BLOCK = 64 * 1024

    def __init__(self, stream: BinaryIO, digest: str, limit: int):
        self.stream, self.size_bytes, self._blocks = stream, 0, []
        whole = hashlib.sha256()
        while block := stream.read(self.BLOCK):
            self.size_bytes += len(block)
            if self.size_bytes > limit:
                raise DomainError("artifact_limit", "Stored artifact exceeds the prototype limit")
            whole.update(block)
            self._blocks.append(hashlib.sha256(block).digest())
        if whole.hexdigest() != digest:
            raise DomainError("artifact_corrupt", "Artifact digest mismatch", 409)

    def __iter__(self) -> Iterator[bytes]:
        self.stream.seek(0)
        for expected in self._blocks:
            block = self.stream.read(self.BLOCK)
            if hashlib.sha256(block).digest() != expected:
                raise DomainError("artifact_corrupt", "The file changed while it was read", 409)
            yield block

    def close(self):
        self.stream.close()


class ArtifactStore:
    """Immutable digest-addressed bytes; transport upload is intentionally not exposed yet."""

    LIMIT = 16 * 1024 * 1024  # For new files, unless the caller allows more.
    MAX = 64 * 1024 * 1024  # No stored file is larger.

    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def put(self, data: bytes, limit: int = LIMIT) -> Artifact:
        limit = min(limit, self.MAX)
        if len(data) > limit:
            raise DomainError("artifact_limit", f"Artifact exceeds {limit // 1024**2} MiB")
        digest = hashlib.sha256(data).hexdigest()
        path = self.root / digest
        temporary = self.root / f".staging-{uuid4()}"
        try:
            with temporary.open("xb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                # Same-filesystem hard link atomically publishes complete bytes, without overwrite.
                os.link(temporary, path)
            except FileExistsError:
                self.get(f"sha256:{digest}")
        finally:
            temporary.unlink(missing_ok=True)
        return Artifact(artifact_id=f"sha256:{digest}", sha256=digest, size_bytes=len(data))

    def exists(self, artifact_id: str) -> bool:
        """Presence only. get() also verifies the digest."""
        path = self.root / artifact_id.removeprefix("sha256:")
        return path.is_file() and not path.is_symlink()

    def _path(self, artifact_id: str) -> Path:
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", artifact_id):
            raise DomainError("invalid_artifact_id", "Expected a SHA-256 artifact identifier")
        path = self.root / artifact_id[7:]
        if path.is_symlink():
            raise DomainError("unsafe_artifact", "Artifact symlinks are unsupported")
        return path

    def open(self, artifact_id: str) -> CheckedFile:
        """The same checks as get(), without holding the whole file in memory. Close the result."""
        path = self._path(artifact_id)
        try:
            stream = path.open("rb")
        except FileNotFoundError as error:
            raise DomainError("not_found", "Artifact does not exist", 404) from error
        try:
            return CheckedFile(stream, artifact_id[7:], self.MAX)
        except BaseException:
            stream.close()
            raise

    def get(self, artifact_id: str) -> bytes:
        path = self._path(artifact_id)
        try:
            if path.stat().st_size > self.MAX:
                raise DomainError("artifact_limit", "Stored artifact exceeds the prototype limit")
            data = path.read_bytes()
        except FileNotFoundError as error:
            raise DomainError("not_found", "Artifact does not exist", 404) from error
        if hashlib.sha256(data).hexdigest() != artifact_id[7:]:
            raise DomainError("artifact_corrupt", "Artifact digest mismatch", 409)
        return data
