"""Transactional local project authority. Adapters never maintain their own state."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID, uuid4

from pydantic import ValidationError

from ves.assembly import Assembly, Finding, inspect_assembly
from ves.contracts import (
    Artifact,
    Checkpoint,
    Command,
    CommandResult,
    CreateProject,
    Snapshot,
)


class DomainError(Exception):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status

    def as_dict(self):
        return {"code": self.code, "message": self.message}


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def upsert(items: list, item, field: str) -> list:
    key = getattr(item, field)
    if any(getattr(i, field) == key for i in items):
        return [item if getattr(i, field) == key else i for i in items]
    return [*items, item]


def remove(items: list, key, field: str, label: str) -> list:
    if not any(getattr(i, field) == key for i in items):
        raise DomainError("not_found", f"{label} does not exist", 404)
    return [i for i in items if getattr(i, field) != key]


def edit_assembly(assembly: Assembly, command: Command) -> Assembly:
    """Apply one typed edit. The whole result is revalidated, so references cannot dangle."""
    args, changes = command.args, {}
    if command.operation == "define_material":
        changes["materials"] = upsert(assembly.materials, args, "material_id")
    elif command.operation == "define_part":
        latest = max((p.revision for p in assembly.parts if p.part_id == args.part_id), default=0)
        if args.revision != latest + 1:
            raise DomainError(
                "part_revision", f"Part revisions are immutable; next is {latest + 1}", 409
            )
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
        reasons = "; ".join(e["msg"].removeprefix("Value error, ") for e in error.errors())
        raise DomainError("invalid_assembly", reasons) from error


class ProjectService:
    """Single-user local store. SQLite BEGIN IMMEDIATE serializes process writers."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / "projects.sqlite"
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            # The version is read and set under one write lock, so a slow opener cannot lower it.
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1, 2):
                raise DomainError(
                    "unsupported_store", f"Store version {version} is unsupported", 503
                )
            tables = """
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY, revision INTEGER NOT NULL,
                    creation_key TEXT UNIQUE NOT NULL, create_request TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS revisions (
                    project_id TEXT NOT NULL REFERENCES projects(id), revision INTEGER NOT NULL,
                    snapshot TEXT NOT NULL, PRIMARY KEY(project_id, revision));
                CREATE TABLE IF NOT EXISTS receipts (
                    project_id TEXT NOT NULL REFERENCES projects(id), key TEXT NOT NULL,
                    request TEXT NOT NULL, result TEXT NOT NULL, PRIMARY KEY(project_id, key))
                """
            for statement in tables.split(";"):
                db.execute(statement)
            if version == 0:
                db.execute("PRAGMA user_version=1")

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.db_path, timeout=10)
        db.execute("PRAGMA foreign_keys=ON")
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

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
            db.execute(
                "INSERT INTO revisions VALUES (?,?,?)",
                (str(snapshot.project_id), 0, snapshot.model_dump_json()),
            )
            return snapshot

    @staticmethod
    def _snapshot(db, project_id, revision=None) -> Snapshot:
        project = db.execute(
            "SELECT revision FROM projects WHERE id=?", (str(project_id),)
        ).fetchone()
        if not project:
            raise DomainError("not_found", "Project does not exist", 404)
        revision = project[0] if revision is None else revision
        row = db.execute(
            "SELECT snapshot FROM revisions WHERE project_id=? AND revision=?",
            (str(project_id), revision),
        ).fetchone()
        if not row:
            raise DomainError("not_found", "Revision does not exist", 404)
        return Snapshot.model_validate_json(row[0])

    def get_project(self, project_id: UUID, revision: int | None = None) -> Snapshot:
        with self._connect() as db:
            return self._snapshot(db, project_id, revision)

    def inspect(self, project_id: UUID, revision: int | None = None) -> list[Finding]:
        snapshot = self.get_project(project_id, revision)
        return inspect_assembly(snapshot.assembly) if snapshot.assembly else []

    def submit(self, command: Command) -> CommandResult:
        request = canonical(command.model_dump(mode="json"))
        project_id = str(command.project_id)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute(
                "SELECT request,result FROM receipts WHERE project_id=? AND key=?",
                (project_id, command.idempotency_key),
            ).fetchone()
            if prior:
                if prior[0] != request:
                    raise DomainError(
                        "idempotency_conflict", "Key reused with different command", 409
                    )
                return CommandResult.model_validate_json(prior[1]).model_copy(
                    update={"replayed": True}
                )
            current = self._snapshot(db, project_id)
            if current.revision != command.base_revision:
                raise DomainError("stale_revision", f"Current revision is {current.revision}", 409)
            changes = {"revision": current.revision + 1}
            if command.operation == "set_vehicle_spec":
                old = current.vehicle_spec
                if old and old.vehicle_id != command.args.vehicle_id:
                    raise DomainError("identity_change", "A vehicle ID cannot be replaced")
                changes["vehicle_spec"] = command.args
            elif command.operation == "create_checkpoint":
                if len(current.checkpoints) >= 256:
                    raise DomainError("checkpoint_limit", "This prototype allows 256 checkpoints")
                changes["checkpoints"] = [
                    *current.checkpoints,
                    Checkpoint(
                        checkpoint_id=uuid4(),
                        label=command.args.label,
                        source_revision=current.revision,
                    ),
                ]
            else:
                changes["schema_version"] = "1.1"
                changes["assembly"] = edit_assembly(current.assembly or Assembly(), command)
            candidate = Snapshot.model_validate({**current.model_dump(), **changes})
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
            db.execute(
                "INSERT INTO revisions VALUES (?,?,?)",
                (project_id, candidate.revision, candidate.model_dump_json()),
            )
            if candidate.assembly is not None:
                # Older builds cannot read 1.1 snapshots, so they must refuse this store.
                db.execute("PRAGMA user_version=2")
            db.execute(
                "UPDATE projects SET revision=? WHERE id=?", (candidate.revision, project_id)
            )
            db.execute(
                "INSERT INTO receipts VALUES (?,?,?,?)",
                (project_id, command.idempotency_key, request, result.model_dump_json()),
            )
            return result


class ArtifactStore:
    """Immutable digest-addressed bytes; transport upload is intentionally not exposed yet."""

    LIMIT = 16 * 1024 * 1024

    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def put(self, data: bytes) -> Artifact:
        if len(data) > self.LIMIT:
            raise DomainError("artifact_limit", "Prototype artifact exceeds 16 MiB")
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

    def get(self, artifact_id: str) -> bytes:
        import re

        if not re.fullmatch(r"sha256:[0-9a-f]{64}", artifact_id):
            raise DomainError("invalid_artifact_id", "Expected a SHA-256 artifact identifier")
        path = self.root / artifact_id[7:]
        if path.is_symlink():
            raise DomainError("unsafe_artifact", "Artifact symlinks are unsupported")
        try:
            if path.stat().st_size > self.LIMIT:
                raise DomainError("artifact_limit", "Stored artifact exceeds the prototype limit")
            data = path.read_bytes()
        except FileNotFoundError as error:
            raise DomainError("not_found", "Artifact does not exist", 404) from error
        if hashlib.sha256(data).hexdigest() != artifact_id[7:]:
            raise DomainError("artifact_corrupt", "Artifact digest mismatch", 409)
        return data
