"""Durable jobs: SQLite state, isolated worker processes and an allowlist of job types.

A job is claimed under a lease. If the service dies, the lease expires and any runner on the same
store requeues the job. Every attempt has its own lease token and work directory, so a late worker
can never publish over a newer attempt. Project changes and job success share one transaction.

Add a job type with one register() call at the end of the job type section below.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID, uuid4

from pydantic import Field, StrictBool, ValidationError

from ves import rule_job, vehicle_job
from ves.assembly import Assembly, Contract
from ves.cad import CadReport, Recipe, part_definition, part_provenance
from ves.contracts import (
    Asker,
    Command,
    GraphNode,
    Job,
    JobArtifact,
    JobError,
    JobProgress,
    JobRequest,
    KeptFiles,
    KeptFilesCleared,
    KeptFilesDeleted,
    KeptFilesList,
    Label,
    Snapshot,
)
from ves.mesh import job_type as blender
from ves.process import Worker
from ves.service import (
    ArtifactStore,
    CheckedFile,
    DomainError,
    ProjectService,
    canonical,
    dirty_nodes,
    now,
    older_than_a_day,
    page_size,
    record_activity,
    stored_name,
    validation_reasons,
)

MAX_OUTPUT_FILES = 64
MAX_REPORT_BYTES = 256 * 1024
GIB = 1024**3
REMOVE = ".remove"  # Added to the name of a work folder for a note that it must go.
PROGRESS = "progress.json"  # In the work folder of the attempt, so it goes with the attempt.


class JobFailure(Exception):
    """Raised by a worker to report a clear failure. Not retried unless retryable is true."""

    def __init__(self, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.code, self.message, self.retryable = code, message, retryable


@dataclass
class JobContext:
    """What a worker receives. Write result files directly into output, which must be created."""

    params: Any
    output: Path
    attempt: int
    spec: dict[str, float | None] = field(default_factory=dict)
    materials: list[dict] = field(default_factory=list)
    upstream: dict[str, list[dict]] = field(default_factory=dict)
    artifact_root: Path | None = None
    assembly: Assembly | None = None
    base_revision: int | None = None
    project: Snapshot | None = None
    timeout_s: int | None = None
    frozen: dict = field(default_factory=dict)

    def artifact(self, artifact_id: str) -> bytes:
        return ArtifactStore(self.artifact_root).get(artifact_id)

    def progress(self, step: str, done: int, total: int):
        """Say what the job does now. Never worth a failed job, so a bad or lost update is fine."""
        try:
            shown = JobProgress(step=step[:200], done=done, total=total)
        except (TypeError, ValidationError) as error:
            print(f"progress ignored: {error}", file=sys.stderr)  # Goes to worker.log.
            return
        staging = self.output.with_name("progress.staging")
        try:
            staging.write_text(shown.model_dump_json(), encoding="utf-8")
            os.replace(staging, self.output.with_name(PROGRESS))
        except OSError:  # Windows refuses the change while the service reads the file.
            pass


@dataclass(frozen=True)
class JobType:
    """worker is "module:function" taking a JobContext and returning a JSON report dict.

    It is imported only in the worker process, so heavy packages never load in the service.
    memory_bytes covers the worker and its children on Windows, and each process alone on Linux.
    commit may turn a finished job into one project command: (operation, args) or None.
    needs_commit is asked at submission and again in the success transaction. It returns False when
    the project already holds the result, and raises DomainError when the job can never commit.
    With uses_assembly the worker gets the assembly of the job's base revision, and check_assembly
    may refuse it at submission. check_ready names what this computer lacks, beyond requires.
    With uses_project the worker gets the whole project at that revision, and check_project gets it
    with the store folder. reports_checks takes Job.checks from "result" in the report.
    freeze gives the worker more input from the store, as it is at submission.
    timeout_s applies when the request names none. artifact_bytes limits each output file.
    """

    name: str
    version: str
    params: type[Contract]
    worker: str
    summary: str
    requires: str | None = None
    memory_bytes: int = 4 * GIB
    timeout_s: int = 120
    artifact_bytes: int = ArtifactStore.LIMIT
    commit: Callable[[Any, dict, list[JobArtifact]], tuple[str, dict] | None] | None = None
    needs_commit: Callable[[Any, Any, Snapshot], bool] | None = None
    uses_assembly: bool = False
    check_assembly: Callable[[Assembly | None], None] | None = None
    check_ready: Callable[[], str | None] | None = None
    uses_project: bool = False
    check_project: Callable[[Snapshot, Path], None] | None = None
    reports_checks: bool = False
    freeze: Callable[[Any, Any, str], dict] | None = None

    def missing(self) -> str | None:
        if self.requires is not None:
            try:
                version(self.requires)
            except PackageNotFoundError:
                return f"Install {self.requires}"
        return self.check_ready() if self.check_ready else None


JOB_TYPES: dict[str, JobType] = {}


def current_type(name: str, submitted: str | None) -> JobType:
    """A queued job never runs at another version than it was submitted for."""
    kind = JOB_TYPES.get(name)
    found = kind.version if kind else None
    if kind is None or found != submitted:
        raise JobFailure("generator_version", f"{name} was queued at {submitted}, now {found}")
    return kind


def register(kind: JobType):
    if kind.name in JOB_TYPES:
        raise ValueError(f"Job type {kind.name} is already registered")
    JOB_TYPES[kind.name] = kind


# --- Job types -----------------------------------------------------------------------------------


class MockParams(Contract):
    """Test worker. checkpoint_label makes success commit one checkpoint to the project."""

    seconds: Annotated[float, Field(ge=0, le=600, allow_inf_nan=False)] = 0
    crash_attempts: Annotated[int, Field(ge=0, le=10, strict=True)] = 0
    fail: StrictBool = False
    text: Annotated[str, Field(max_length=1000)] = "mock"
    checkpoint_label: Label | None = None


def mock_worker(context: JobContext) -> dict:
    params = context.params
    context.output.mkdir()
    (context.output / "partial.txt").write_text("unfinished", encoding="utf-8")
    time.sleep(params.seconds)
    if context.attempt <= params.crash_attempts:
        os._exit(70)
    if params.fail:
        raise JobFailure("mock_failure", "The mock job was asked to fail")
    (context.output / "partial.txt").unlink()
    (context.output / "mock.txt").write_text(params.text, encoding="utf-8")
    return {"attempt": context.attempt, "spec": context.spec, "upstream": context.upstream}


def mock_commit(params: MockParams, _report: dict, _artifacts: list[JobArtifact]):
    if params.checkpoint_label is None:
        return None
    return "create_checkpoint", {"label": params.checkpoint_label}


class NoParams(Contract):
    pass


def cad_smoke_worker(context: JobContext) -> dict:
    from ves.cad_worker import smoke

    return smoke(context.output)


register(
    JobType(
        "mock", "1", MockParams, "ves.jobs:mock_worker", "Test worker, no CAD", commit=mock_commit
    )
)
register(
    JobType(
        "cad-smoke",
        "1",
        NoParams,
        "ves.jobs:cad_smoke_worker",
        "Synthetic box STEP/BREP round trip",
        requires="build123d",
    )
)


class CadRecipeParams(Contract):
    """One ves.cad recipe for a synthetic or preliminary test, never approved geometry."""

    recipe: Recipe


def cad_recipe_commit(params: CadRecipeParams, report: dict, _artifacts: list[JobArtifact]):
    part = part_definition(params.recipe, CadReport.model_validate(report))
    return "define_part", part.model_dump(mode="json")


def cad_recipe_needs_commit(params: CadRecipeParams, db, current: Snapshot) -> bool:
    """One part ID and revision can only ever mean one recipe."""
    recipe = params.recipe
    for part in current.assembly.parts if current.assembly else []:
        if (part.part_id, part.revision) == (recipe.part_id, recipe.revision):
            if part.provenance == part_provenance(recipe):
                return False
            raise DomainError(
                "recipe_conflict", f"{part.slug} revision {part.revision} has another source", 409
            )
    ProjectService._require_next_revision(
        db, str(current.project_id), recipe.part_id, recipe.revision
    )
    return True


register(
    JobType(
        "cad-recipe",
        "1",
        CadRecipeParams,
        "ves.cad.job:build",
        "Build one synthetic or preliminary test CAD recipe and define it as a part",
        requires="build123d",
        memory_bytes=5 * GIB,  # The CAD process alone may use 4 GiB.
        commit=cad_recipe_commit,
        needs_commit=cad_recipe_needs_commit,
    )
)
register(
    JobType(
        "blender-export",
        "1",
        blender.BlenderExportParams,
        "ves.mesh.job_type:build",
        "Export the placed parts of one project revision to a checked GLB file",
        requires="build123d",
        memory_bytes=10 * GIB,  # Blender alone may use 8 GiB.
        uses_assembly=True,
        check_assembly=blender.check_assembly,
        check_ready=blender.check_ready,
    )
)

register(
    JobType(
        "vehicle-build",
        "1",
        NoParams,
        "ves.vehicle_job:build",
        "Build and check the vehicle of one project revision from its sizes and outlines",
        requires="build123d",
        memory_bytes=5 * GIB,  # The parts are built one after the other, each with up to 4 GiB.
        timeout_s=3600,  # A body that needs the kernel's second try is slow on a busy computer.
        artifact_bytes=ArtifactStore.MAX,
        check_ready=vehicle_job.check_ready,
        uses_project=True,
        check_project=vehicle_job.check_project,
        freeze=vehicle_job.freeze,
        reports_checks=True,
    )
)
register(
    JobType(
        rule_job.JOB_TYPE,
        "1",
        rule_job.BuildRulesParams,
        "ves.rule_job:check",
        "Check the parts of a finished vehicle build against the build rules",
        requires="build123d",
        memory_bytes=5 * GIB,
        timeout_s=1800,
        freeze=rule_job.freeze,
    )
)


# --- Requests ------------------------------------------------------------------------------------


class JobService:
    """Submit, query and cancel. Shares the project store and never runs a worker itself."""

    COLUMNS = (
        "id,project_id,key,job_type,params,node_id,base_revision,status,attempts,max_attempts,"
        "timeout_s,cancel_requested,created_at,started_at,finished_at,error,report,artifacts,"
        "new_revision"
    )

    def __init__(self, projects: ProjectService):
        self.projects = projects

    @staticmethod
    def _view(row, replayed=False) -> Job:
        def load(value):
            return None if value is None else json.loads(value)

        report, kind = load(row[16]), JOB_TYPES.get(row[3])
        return Job(
            job_id=row[0],
            project_id=row[1],
            idempotency_key=row[2],
            job_type=row[3],
            params=load(row[4]),
            node_id=row[5],
            base_revision=row[6],
            status=row[7],
            attempts=row[8],
            max_attempts=row[9],
            timeout_s=row[10],
            cancel_requested=bool(row[11]),
            created_at=row[12],
            started_at=row[13],
            finished_at=row[14],
            error=load(row[15]),
            report=report,
            artifacts=load(row[17]) or [],
            new_revision=row[18],
            replayed=replayed,
            checks=report.get("result") if report and kind and kind.reports_checks else None,
        )

    def _get(self, db, job_id: UUID, replayed=False) -> Job:
        row = db.execute(f"SELECT {self.COLUMNS} FROM jobs WHERE id=?", (str(job_id),)).fetchone()
        if not row:
            raise DomainError("not_found", "Job does not exist", 404)
        return self._view(row, replayed)

    def get(self, job_id: UUID) -> Job:
        with self.projects._connect() as db:
            return self._progress(db, self._get(db, job_id))

    def _progress(self, db, job: Job) -> Job:
        if job.status != "running":
            return job
        row = db.execute("SELECT lease FROM jobs WHERE id=?", (str(job.job_id),)).fetchone()
        path = self.projects.root / "jobs" / str(job.job_id) / str(row[0]) / PROGRESS
        try:
            shown = JobProgress.model_validate_json(path.read_bytes())
        except (OSError, ValidationError):  # Nothing said yet, or the attempt has just ended.
            return job
        return job.model_copy(update={"progress": shown})

    def artifact(self, job_id: UUID, name: str) -> CheckedFile:
        """One checked output file of a job, to be closed by the caller.

        name is only compared with the job record, never a path.
        """
        found = [a for a in self.get(job_id).artifacts if a.name == name]
        if not found:
            raise DomainError("not_found", "The job has no such file", 404)
        try:
            return self.projects.artifacts.open(found[0].artifact_id)
        except DomainError as error:
            if error.code != "not_found":
                raise
            raise DomainError(
                "artifact_missing", "The file is no longer in the store", 404
            ) from error
        except OSError as error:
            raise DomainError("store_error", "The file cannot be read", 503) from error

    def list(self, project_id: UUID, limit: int = 100) -> list[Job]:
        """Newest first."""
        with self.projects._connect() as db:
            if not db.execute("SELECT 1 FROM projects WHERE id=?", (str(project_id),)).fetchone():
                raise DomainError("not_found", "Project does not exist", 404)
            rows = db.execute(
                f"SELECT {self.COLUMNS} FROM jobs WHERE project_id=? "
                "ORDER BY created_at DESC,id LIMIT ?",
                (str(project_id), page_size(limit)),
            ).fetchall()
            return [self._progress(db, self._view(row)) for row in rows]

    def submit(self, request: JobRequest) -> Job:
        encoded = canonical(request.model_dump(mode="json"))
        project_id = str(request.project_id)
        early = JOB_TYPES.get(request.job_type)
        if early and early.check_project:
            # This check can take a while, so it runs before the lock that keeps others from saving.
            # A revision never changes. The lock below still finds a newer one.
            with self.projects._connect() as db:
                db.execute("BEGIN")
                prior, found = self._admit(db, request, encoded)
            if prior:
                return prior
            early.check_project(found[0], self.projects.root)
        with self.projects._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            prior, found = self._admit(db, request, encoded)
            if prior:
                return prior
            _current, kind, job_type, params, fingerprint, inputs = found
            chosen = "timeout_s" in request.model_fields_set
            timeout_s = request.timeout_s if chosen else kind.timeout_s
            job_id = str(uuid4())
            db.execute(
                """INSERT INTO jobs (id,project_id,key,request,job_type,params,inputs,node_id,
                   fingerprint,base_revision,status,max_attempts,timeout_s,next_run,created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,'queued',?,?,?,?)""",
                (
                    job_id,
                    project_id,
                    request.idempotency_key,
                    encoded,
                    job_type,
                    canonical(params),
                    canonical({**inputs, "job_version": kind.version}),
                    request.node_id,
                    fingerprint,
                    request.base_revision,
                    request.max_attempts,
                    timeout_s,
                    time.time(),
                    now(),
                ),
            )
            return self._get(db, job_id)

    def _admit(self, db, request: JobRequest, encoded: str) -> tuple[Job | None, tuple | None]:
        """The job that this request already has, or what a new one needs. Refuses bad requests."""
        project_id = str(request.project_id)
        prior = db.execute(
            "SELECT id,request FROM jobs WHERE project_id=? AND key=?",
            (project_id, request.idempotency_key),
        ).fetchone()
        if prior:
            if prior[1] != encoded:
                raise DomainError("idempotency_conflict", "Key reused with different job", 409)
            return self._get(db, prior[0], replayed=True), None
        current = self.projects._snapshot(db, project_id)
        if current.revision != request.base_revision:
            raise DomainError("stale_revision", f"Current revision is {current.revision}", 409)
        job_type, params, fingerprint, inputs = request.job_type, request.params, None, {}
        if request.node_id is not None:
            node, fingerprint, inputs = self._node_inputs(db, current, request.node_id)
            job_type, params = node.generator, node.parameters
        kind = JOB_TYPES.get(job_type)
        if kind is None:
            raise DomainError("unsupported_job", f"{job_type} is not an allowed job type")
        if request.node_id is not None and (kind.uses_assembly or kind.uses_project or kind.freeze):
            # A node's fingerprint does not cover the project, so it would stay clean too long.
            raise DomainError("unsupported_job", f"{job_type} cannot build a graph node")
        if request.node_id is not None and node.generator_version != kind.version:
            raise DomainError("generator_version", f"{job_type} is at version {kind.version}", 409)
        try:
            typed = kind.params.model_validate(params)
        except ValidationError as error:
            raise DomainError("invalid_params", validation_reasons(error)) from error
        params = typed.model_dump(mode="json")
        if kind.needs_commit:
            kind.needs_commit(typed, db, current)
        if kind.check_assembly:
            kind.check_assembly(current.assembly)
        missing = kind.missing()
        if missing:
            raise DomainError("adapter_unavailable", missing, 503)
        if kind.freeze:
            inputs = {**inputs, "frozen": kind.freeze(typed, db, project_id)}
        return None, (current, kind, job_type, params, fingerprint, inputs)

    def _node_inputs(self, db, snapshot, node_id: str) -> tuple[GraphNode, str, dict]:
        """Freeze everything the node reads, so later edits cannot change a queued job."""
        nodes = {n.node_id: n for n in snapshot.graph.nodes} if snapshot.graph else {}
        node = nodes.get(node_id)
        if node is None:
            raise DomainError("not_found", "Graph node does not exist", 404)
        prints = self.projects._fingerprints(snapshot)
        sources = {i: prints[i] for i in node.inputs}
        built, _missing = self.projects._built(db, snapshot.project_id, sources)
        waiting = dirty_nodes(sources, built)
        if waiting:
            raise DomainError("inputs_dirty", f"Build these inputs first: {waiting}", 409)
        upstream = {
            i: [a.model_dump() for a in self._get(db, built[digest]).artifacts]
            for i, digest in sources.items()
        }
        materials = snapshot.assembly.materials if snapshot.assembly else []
        inputs = {
            "spec": {name: getattr(snapshot.vehicle_spec, name, None) for name in node.spec_fields},
            "materials": [
                m.model_dump(mode="json") for m in materials if m.material_id in node.material_ids
            ],
            "upstream": upstream,
        }
        return node, prints[node_id], inputs

    def cancel(self, job_id: UUID) -> Job:
        """A queued job stops now, a running job as soon as its runner sees the request.
        A finished job is returned unchanged."""
        with self.projects._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._get(db, job_id)
            db.execute(
                "UPDATE jobs SET cancel_requested=1 WHERE id=? AND status IN ('queued','running')",
                (str(job_id),),
            )
            db.execute(
                "UPDATE jobs SET status='cancelled',finished_at=? WHERE id=? AND status='queued'",
                (now(), str(job_id)),
            )
            job = self._get(db, job_id)
        if job.status == "cancelled":  # Earlier attempts may have left files. No runner comes by.
            for directory in attempt_folders(self.projects.root / "jobs", str(job_id)):
                remove_folder(directory)
        return job

    def all_kept_files(self) -> list[KeptFiles]:
        """What ended jobs of all projects left on the disk, newest first. Never an active job.

        A damaged record must not hide the others, so its unreadable fields are null.
        """
        with self.projects._connect() as db:
            rows = db.execute(
                """SELECT CAST(jobs.id AS BLOB),CAST(status AS BLOB),CAST(project_id AS BLOB),
                   CAST(job_type AS BLOB),CAST(base_revision AS BLOB),CAST(finished_at AS BLOB),
                   CAST(error AS BLOB),CAST(create_request AS BLOB) FROM jobs
                   LEFT JOIN projects ON projects.id=project_id
                   WHERE typeof(jobs.id)='text' AND status NOT IN ('queued','running')
                   ORDER BY finished_at DESC,jobs.id"""
            ).fetchall()
        found = []
        for *texts, request in rows:
            job_id, status, project_id, job_type, revision, finished, error = map(as_text, texts)
            # A job that has just succeeded is still deleting the folder with its report.
            folders = [
                f
                for f in attempt_folders(self.projects.root / "jobs", job_id)
                if status != "succeeded" or removal_note(f).exists() or not has_report(f)
            ]
            if not folders:
                continue
            fields = {
                "job_id": job_id,
                "project_id": project_id,
                "project_name": stored_name(request or b""),
                "job_type": job_type,
                "status": status,
                "base_revision": revision,
                "finished_at": None,
                "error": None,
                "attempts": len(folders),
                "size_bytes": sum(map(folder_size, folders)),
                "delete_pending": any(goes_at_start(status, f) for f in folders),
            }
            with contextlib.suppress(ValueError):
                fields["finished_at"] = finished and datetime.fromisoformat(finished) and finished
            with contextlib.suppress(ValidationError):
                fields["error"] = error and JobError.model_validate_json(error)
            try:
                found.append(KeptFiles(**fields))
            except ValidationError as damaged:
                unreadable = {str(e["loc"][0]): None for e in damaged.errors()}
                found.append(KeptFiles(**fields | unreadable))
        return found

    def kept_files(self, limit: int = 500) -> KeptFilesList:
        found, limit = self.all_kept_files(), page_size(limit)
        return KeptFilesList(
            jobs=found[:limit],
            total_jobs=len(found),
            total_bytes=sum(job.size_bytes for job in found),
        )

    def clear_old_kept_files(self, by: Asker = "person") -> KeptFilesCleared:
        """What an AI client may delete: files of jobs that failed or were cancelled, once they
        ended more than a day ago. Files of a job that succeeded stay."""
        done, failed, freed = [], [], 0
        for job in self.all_kept_files():
            if job.status not in ("failed", "cancelled") or not older_than_a_day(job.finished_at):
                continue
            try:
                done.append(self.delete_kept_files(job.job_id, by))
                freed += max(0, job.size_bytes - done[-1].left_bytes)
            except DomainError:  # The other jobs must still get their turn.
                failed.append(job.job_id)
        return KeptFilesCleared(jobs=done, freed_bytes=freed, failed_jobs=failed)

    def delete_kept_files(self, job_id: UUID, by: Asker = "person") -> KeptFilesDeleted:
        """Delete what the attempts of one ended job left. The job itself stays in the history."""
        with self.projects._connect() as db:  # Only the status: the rest may be damaged.
            row = db.execute(
                "SELECT CAST(status AS BLOB),project_id FROM jobs WHERE id=?", (str(job_id),)
            ).fetchone()
        if not row:
            raise DomainError("not_found", "Job does not exist", 404)
        status = as_text(row[0])
        if status in ("queued", "running"):
            message = "The job has not ended. Cancel it first, or wait"
            raise DomainError("job_active", message, 409)
        work = self.projects.root / "jobs"
        folders = attempt_folders(work, str(job_id))
        # A folder with a note was asked for before and waits for the next start.
        before = sum(folder_size(f) for f in folders if not removal_note(f).exists())
        entry = None
        if before:  # Recorded first: without a record nothing is deleted.
            with self.projects._connect() as db:
                entry = record_activity(db, "job_files_deleted", by, row[1], str(job_id), before)
        for directory in folders:
            remove_folder(directory, pauses=(0.1, 0.5))
        kept = attempt_folders(work, str(job_id))
        pending = [goes_at_start(status, path) for path in kept]
        # Another request may have deleted a folder a moment ago.
        left = [path for path in kept if path.exists()]
        left_bytes = sum(map(folder_size, left))
        stays = [p for goes, p in zip(pending, kept, strict=True) if not goes and p in left]
        if entry and stays:  # What goes at the next start counts as deleted.
            freed = before - sum(map(folder_size, stays))
            with self.projects._connect() as db:
                if freed > 0:
                    db.execute("UPDATE activity SET size_bytes=? WHERE id=?", (freed, entry))
                else:
                    db.execute("DELETE FROM activity WHERE id=?", (entry,))
        if stays:
            message = "Another program uses files of this job, and the disk may be full. Try again"
            raise DomainError("files_in_use", message, 503)
        return KeptFilesDeleted(job_id=job_id, left_bytes=left_bytes, delete_pending=bool(left))


# --- Work folders --------------------------------------------------------------------------------


def as_text(stored: bytes | None) -> str | None:
    """Text that was read as a BLOB, so that damage does not stop the query."""
    return stored if stored is None else stored.decode("utf-8", "replace")


def is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def job_folder(work: Path, job_id: str) -> Path | None:
    """The folder of a job in the store. A link is never followed: it may lead anywhere."""
    try:
        if str(UUID(job_id)) != job_id:  # A damaged ID must not name another place.
            return None
    except ValueError:
        return None
    job = work / job_id
    return job if job.is_dir() and not is_link(work) and not is_link(job) else None


def attempt_folders(work: Path, job_id: str) -> list[Path]:
    if (job := job_folder(work, job_id)) is None:
        return []
    return [path for path in job.glob("*") if path.is_dir() and not is_link(path)]


def folder_size(directory: Path) -> int:
    size = 0
    for folder, _, names in os.walk(directory):
        for name in names:
            with contextlib.suppress(OSError):  # Deleted a moment ago.
                size += os.lstat(os.path.join(folder, name)).st_size
    return size


def removal_note(directory: Path) -> Path:
    return directory.with_name(directory.name + REMOVE)


def goes_at_start(status: str | None, directory: Path) -> bool:
    """Whether the next start deletes this folder. All other folders are kept for the person."""
    done = status == "succeeded" and has_report(directory)
    return status == "cancelled" or done or removal_note(directory).exists()


def has_report(directory: Path) -> bool:
    try:
        return "report" in json.loads((directory / "result.json").read_text("utf-8"))
    except (OSError, ValueError):
        return False


def remove_folder(directory: Path, pauses: Sequence[float] = (), wait: Callable = time.sleep):
    """Delete the folder of an attempt, which can hold a copy of a person's model.

    The note beside it stays until the folder is gone, so the next start tries again.
    """
    if not directory.exists():
        return
    note = removal_note(directory)
    with contextlib.suppress(OSError):  # A full disk must not keep the folder.
        note.touch()
    errors: list[BaseException] = []
    for pause in (*pauses, None):
        errors.clear()
        shutil.rmtree(directory, onexc=lambda _call, _path, error: errors.append(error))
        if not directory.exists():
            with contextlib.suppress(OSError):
                note.unlink(missing_ok=True)
            return
        if pause is not None:
            wait(pause)
    print(f"ves jobs: {directory} is not deleted yet: {errors[:1]}", file=sys.stderr)


# --- Runner --------------------------------------------------------------------------------------


# Workers need no secrets, so only these names are passed on. Compared in upper case.
PASSED_ENVIRONMENT = {
    "APPDATA", "COMSPEC", "HOME", "LANG", "LC_ALL", "LD_LIBRARY_PATH", "LOCALAPPDATA",
    "NUMBER_OF_PROCESSORS", "PATH", "PATHEXT", "SYSTEMDRIVE", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR",
    "USERPROFILE", "VES_BLENDER_PATH", "VES_GLTF_VALIDATOR_PATH", "WINDIR",
}  # fmt: skip


def worker_environment() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k.upper() in PASSED_ENVIRONMENT}


@dataclass
class Claimed:
    job_id: str
    project_id: str
    key: str
    job_type: str
    params: str
    inputs: str
    fingerprint: str | None
    base_revision: int
    attempts: int
    max_attempts: int
    timeout_s: int
    lease: str


class JobRunner:
    """Runs queued jobs. Several runners, in one or many processes, may share a store."""

    def __init__(
        self,
        projects: ProjectService,
        workers: int = 1,
        lease_s: float = 15,
        poll_s: float = 0.1,
        backoff_s: float = 1,
    ):
        self.projects, self.workers = projects, workers
        self.lease_s, self.poll_s, self.backoff_s = lease_s, poll_s, backoff_s
        self.work = projects.root / "jobs"
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    def start(self):
        self._stop.clear()
        self._remove_left()
        self._threads = [
            threading.Thread(target=self._loop, name=f"ves-job-{i}", daemon=True)
            for i in range(self.workers)
        ]
        for thread in self._threads:
            thread.start()

    def stop(self):
        """Stop workers and requeue their jobs without using up an attempt."""
        self._stop.set()
        for thread in self._threads:
            thread.join()
        self._threads = []

    def _loop(self):
        while not self._stop.is_set():
            try:
                if self.step():
                    continue
            except Exception as error:  # A runner must outlive one bad job or a busy store.
                print(f"ves job runner: {type(error).__name__}: {error}", file=sys.stderr)
            self._stop.wait(self.poll_s)

    def run_until_idle(self):
        """Finish all queued work, including retries and jobs whose runner died."""
        self._remove_left()
        while not self._stop.is_set():
            if self.step():
                continue
            with self.projects._connect() as db:
                query = "SELECT 1 FROM jobs WHERE status IN ('queued','running') LIMIT 1"
                if not db.execute(query).fetchone():
                    return
            self._stop.wait(self.poll_s)

    def step(self) -> bool:
        """Run at most one job to the end of one attempt."""
        lost: list[str] = []
        job = self._claim_next(lost)
        for job_id in lost:
            self._remove_cancelled(job_id)
        if job is None:
            return False
        self._run(job)
        self._remove_cancelled(job.job_id)
        return True

    def _remove(self, directory: Path, pauses: Sequence[float] = (0.1, 0.5, 2)):
        remove_folder(directory, pauses, self._stop.wait)

    def _remove_cancelled(self, job_id: str):
        """A cancelled job keeps nothing, not even the folders of its earlier attempts."""
        with self.projects._connect() as db:
            query = "SELECT 1 FROM jobs WHERE id=? AND status='cancelled'"
            if not db.execute(query, (job_id,)).fetchone():
                return
        for directory in attempt_folders(self.work, job_id):
            self._remove(directory)

    def _remove_left(self):
        """Delete at the start what an earlier runner could not delete before it ended.

        Only below the folders of jobs in the store. Anything else in the work folder stays.
        """
        with self.projects._connect() as db:
            jobs = db.execute(
                """SELECT CAST(id AS BLOB),CAST(status AS BLOB) FROM jobs
                   WHERE typeof(id)='text'"""
            ).fetchall()
        for job_id, status in (map(as_text, row) for row in jobs):
            for directory in attempt_folders(self.work, job_id):
                if goes_at_start(status, directory):
                    self._remove(directory, pauses=())
            if folder := job_folder(self.work, job_id):
                for note in folder.glob(f"?*{REMOVE}"):
                    if note.is_file() and not (folder / note.stem).exists():
                        with contextlib.suppress(OSError):
                            note.unlink(missing_ok=True)

    def _claim_next(self, lost: list[str] | None = None) -> Claimed | None:
        with self.projects._connect() as db:
            due = "(status='queued' AND next_run<=:t) OR (status='running' AND lease_expires<:t)"
            # Checked without the write lock first, so idle polling never blocks an editor.
            if not db.execute(
                f"SELECT 1 FROM jobs WHERE {due} LIMIT 1", {"t": time.time()}
            ).fetchone():
                return None
            db.commit()
            db.execute("BEGIN IMMEDIATE")
            found = self._recover(db)
            if lost is not None:
                lost += found
            row = db.execute(
                """SELECT id,project_id,key,job_type,params,inputs,fingerprint,base_revision,
                   attempts+1,max_attempts,timeout_s FROM jobs
                   WHERE status='queued' AND next_run<=? ORDER BY next_run,created_at LIMIT 1""",
                (time.time(),),
            ).fetchone()
            if not row:
                return None
            job = Claimed(*row, lease=str(uuid4()))
            db.execute(
                """UPDATE jobs SET status='running',attempts=attempts+1,lease=?,lease_expires=?,
                   started_at=coalesce(started_at,?) WHERE id=?""",
                (job.lease, time.time() + self.lease_s, now(), job.job_id),
            )
            return job

    def _recover(self, db) -> list[str]:
        """Requeue, fail or cancel jobs whose runner stopped renewing its lease.
        Returns their IDs."""
        rows = db.execute(
            """SELECT id,lease,attempts,max_attempts FROM jobs
               WHERE status='running' AND lease_expires<?""",
            (time.time(),),
        ).fetchall()
        error = ("worker_lost", "The service stopped while this job was running")
        for job_id, lease, attempts, limit in rows:
            self._retry_or_fail(db, job_id, lease, attempts, limit, error)
        return [row[0] for row in rows]

    @staticmethod
    def _finish(db, job_id: str, lease: str, status: str, error: tuple | None = None):
        encoded = error and canonical({"code": error[0], "message": error[1][-4000:]})
        db.execute(
            """UPDATE jobs SET status=?,error=?,finished_at=?,lease=NULL,lease_expires=NULL
               WHERE id=? AND lease=? AND status='running'""",
            (status, encoded, now(), job_id, lease),
        )

    def _retry_or_fail(self, db, job_id, lease, attempts, limit, error):
        query = "SELECT 1 FROM jobs WHERE id=? AND lease=? AND cancel_requested=1"
        if db.execute(query, (job_id, lease)).fetchone():
            return self._finish(db, job_id, lease, "cancelled")
        if attempts >= limit:
            return self._finish(db, job_id, lease, "failed", error)
        db.execute(
            """UPDATE jobs SET status='queued',error=?,next_run=?,lease=NULL,lease_expires=NULL
               WHERE id=? AND lease=? AND status='running'""",
            (
                canonical({"code": error[0], "message": error[1][-4000:]}),
                time.time() + self.backoff_s * 2 ** (attempts - 1),
                job_id,
                lease,
            ),
        )

    def _run(self, job: Claimed):
        inputs = json.loads(job.inputs)
        try:
            kind = current_type(job.job_type, inputs.get("job_version"))
        except JobFailure as error:
            return self._fail(job, error)
        directory = self.work / job.job_id / job.lease
        directory.mkdir(parents=True)
        request = {
            "job_type": job.job_type,
            "params": json.loads(job.params),
            "attempt": job.attempts,
            "base_revision": job.base_revision,
            "timeout_s": job.timeout_s,
            "artifact_root": str(self.projects.artifacts.root),
            **inputs,
        }
        if kind.uses_assembly or kind.uses_project:
            # Revisions never change, so this is what the job was queued for.
            source = self.projects.get_project(UUID(job.project_id), job.base_revision)
            if kind.uses_project:
                request["project"] = source.model_dump(mode="json")
            else:
                request["assembly"] = source.assembly and source.assembly.model_dump(mode="json")
        (directory / "request.json").write_text(canonical(request), encoding="utf-8")
        try:
            with (directory / "worker.log").open("wb") as log:
                worker = Worker(
                    # -P keeps the work directory off sys.path, so its files are never imported.
                    [sys.executable, "-P", "-m", "ves.jobs", str(directory)],
                    cwd=directory,
                    env=worker_environment(),
                    log=log,
                    memory_bytes=kind.memory_bytes,
                )
        except OSError as error:
            return self._fail(job, JobFailure("worker_start_failed", f"No worker started: {error}"))
        with worker:
            outcome = self._watch(job, worker)
        if outcome == "exited":
            self._settle(job, directory, worker.returncode)
        elif outcome == "cancelled":
            with self.projects._connect() as db:
                self._finish(db, job.job_id, job.lease, "cancelled")
        elif outcome == "timeout":
            self._fail(job, JobFailure("timeout", f"Stopped after {job.timeout_s} s"))
        elif outcome == "stopping":
            with self.projects._connect() as db:
                db.execute("BEGIN IMMEDIATE")
                query = "SELECT 1 FROM jobs WHERE id=? AND lease=? AND cancel_requested=1"
                if db.execute(query, (job.job_id, job.lease)).fetchone():
                    self._finish(db, job.job_id, job.lease, "cancelled")
                db.execute(
                    """UPDATE jobs SET status='queued',attempts=attempts-1,next_run=?,lease=NULL,
                       lease_expires=NULL WHERE id=? AND lease=? AND status='running'""",
                    (time.time(), job.job_id, job.lease),
                )
        if outcome == "stopping":
            self._remove(directory)

    def _watch(self, job: Claimed, worker: Worker) -> str:
        deadline = time.monotonic() + job.timeout_s
        renew = time.monotonic() + self.lease_s / 4
        while True:
            try:
                worker.wait(self.poll_s)
                return "exited"
            except subprocess.TimeoutExpired:
                pass
            if self._stop.is_set():
                return "stopping"
            if time.monotonic() >= deadline:
                return "timeout"
            with self.projects._connect() as db:
                row = db.execute(
                    "SELECT cancel_requested FROM jobs WHERE id=? AND lease=?",
                    (job.job_id, job.lease),
                ).fetchone()
                if row is None:
                    return "lost"  # Another runner took over. Its attempt is the real one.
                if row[0]:
                    return "cancelled"
                if time.monotonic() >= renew:
                    db.execute(
                        "UPDATE jobs SET lease_expires=? WHERE id=? AND lease=?",
                        (time.time() + self.lease_s, job.job_id, job.lease),
                    )
                    renew = time.monotonic() + self.lease_s / 4

    def _settle(self, job: Claimed, directory: Path, returncode: int):
        """Record the end of an attempt. Success and any project change commit together."""
        try:
            report = self._read_result(directory, returncode)
            artifacts = self._collect(directory / "output", JOB_TYPES[job.job_type].artifact_bytes)
            self._succeed(job, report, artifacts)
        except JobFailure as error:
            self._fail(job, error)
        except OSError:
            with self.projects._connect() as db:
                query = "SELECT 1 FROM jobs WHERE id=? AND lease=?"
                if db.execute(query, (job.job_id, job.lease)).fetchone():
                    raise
            # Another runner took the job over and may have deleted this folder already.
        else:
            self._remove(directory)

    def _fail(self, job: Claimed, error: JobFailure):
        detail = (error.code, error.message)
        with self.projects._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            limit = job.max_attempts if error.retryable else 0
            self._retry_or_fail(db, job.job_id, job.lease, job.attempts, limit, detail)

    @staticmethod
    def _read_result(directory: Path, returncode: int) -> dict:
        path = directory / "result.json"
        if returncode or not path.is_file():
            with (directory / "worker.log").open("rb") as log:
                log.seek(max(0, log.seek(0, os.SEEK_END) - 2000))
                tail = log.read().decode("utf-8", "replace")
            raise JobFailure("worker_crashed", f"Exit code {returncode}. {tail}".strip(), True)
        if path.stat().st_size > MAX_REPORT_BYTES:
            raise JobFailure("report_limit", "The worker report is too large")
        result = json.loads(path.read_text("utf-8"))
        if "error" in result:
            raise JobFailure(*result["error"])
        if not isinstance(result["report"], dict):
            raise JobFailure("invalid_report", "The worker report must be a JSON object")
        return result["report"]

    def _collect(self, output: Path, limit: int) -> list[JobArtifact]:
        files = sorted(output.iterdir()) if output.is_dir() else []
        if len(files) > MAX_OUTPUT_FILES:
            raise JobFailure("output_limit", f"More than {MAX_OUTPUT_FILES} output files")
        artifacts = []
        for path in files:
            if path.is_symlink() or not path.is_file():
                raise JobFailure("invalid_output", f"{path.name} is not a regular file")
            if path.stat().st_size > limit:
                raise JobFailure("artifact_limit", f"{path.name} is over the artifact size limit")
            try:
                stored = self.projects.artifacts.put(path.read_bytes(), limit)
            except DomainError as error:
                raise JobFailure(error.code, error.message) from error
            artifacts.append(
                JobArtifact(
                    name=path.name, artifact_id=stored.artifact_id, size_bytes=stored.size_bytes
                )
            )
        return artifacts

    def _succeed(self, job: Claimed, report: dict, artifacts: list[JobArtifact]):
        kind = JOB_TYPES[job.job_type]
        edit, params = None, kind.params.model_validate_json(job.params)
        if kind.commit:
            try:
                edit = kind.commit(params, report, artifacts)
            except Exception as error:
                raise JobFailure("invalid_commit", f"{type(error).__name__}: {error}") from error
        try:
            with self.projects._connect() as db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute(
                    "SELECT cancel_requested FROM jobs WHERE id=? AND lease=?",
                    (job.job_id, job.lease),
                ).fetchone()
                if row is None:
                    return
                if row[0]:  # Cancelled after the worker ended but before this commit.
                    self._finish(db, job.job_id, job.lease, "cancelled")
                    return
                revision = None
                if edit and kind.needs_commit:
                    current = self.projects._snapshot(db, job.project_id)
                    if not kind.needs_commit(params, db, current):
                        edit = None
                if edit:
                    command = Command(
                        schema_version="1.2",
                        project_id=job.project_id,
                        base_revision=job.base_revision,
                        idempotency_key=f"job:{job.job_id}",
                        operation=edit[0],
                        args=edit[1],
                    )
                    revision = self.projects._apply(db, command).new_revision
                if job.fingerprint:
                    db.execute(
                        "INSERT OR REPLACE INTO builds VALUES (?,?,?)",
                        (job.project_id, job.fingerprint, job.job_id),
                    )
                db.execute(
                    "UPDATE jobs SET report=?,artifacts=?,new_revision=? WHERE id=?",
                    (
                        canonical(report),
                        canonical([a.model_dump() for a in artifacts]),
                        revision,
                        job.job_id,
                    ),
                )
                self._finish(db, job.job_id, job.lease, "succeeded")
        except (DomainError, ValidationError) as error:
            if isinstance(error, DomainError) and error.code.startswith("store_"):
                raise  # Not the job's fault. The lease expires and the attempt runs again.
            code = error.code if isinstance(error, DomainError) else "invalid_commit"
            raise JobFailure(code, str(error)) from error


# --- Worker process ------------------------------------------------------------------------------


def work(directory: Path) -> dict:
    request = json.loads((directory / "request.json").read_text("utf-8"))
    try:
        kind = current_type(request["job_type"], request.get("job_version"))
        module, function = kind.worker.split(":")
        context = JobContext(
            params=kind.params.model_validate(request["params"]),
            output=directory / "output",
            attempt=request["attempt"],
            spec=request.get("spec", {}),
            materials=request.get("materials", []),
            upstream=request.get("upstream", {}),
            artifact_root=Path(request["artifact_root"]),
            base_revision=request.get("base_revision"),
            assembly=(a := request.get("assembly")) and Assembly.model_validate(a),
            project=(p := request.get("project")) and Snapshot.model_validate(p),
            timeout_s=request.get("timeout_s"),
            frozen=request.get("frozen", {}),
        )
        return {"report": getattr(importlib.import_module(module), function)(context)}
    except JobFailure as error:
        return {"error": [error.code, error.message, error.retryable]}
    except MemoryError:
        return {"error": ["memory_limit", "The worker reached its memory limit", False]}


def main():
    parser = argparse.ArgumentParser(description="Internal worker entry point")
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    staging = args.directory / "result.staging"
    staging.write_text(json.dumps(work(args.directory), allow_nan=False), encoding="utf-8")
    os.replace(staging, args.directory / "result.json")


if __name__ == "__main__":
    # Delegate to the imported module so classes and the registry exist only once.
    importlib.import_module("ves.jobs").main()
