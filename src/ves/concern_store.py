"""Quality concerns that AI clients add to a vehicle build. The report of the build never changes.

One row for each version, never changed afterwards. An AI adds, and only a person closes.
"""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID, uuid4

from pydantic import ValidationError

from ves.contracts import (
    AddConcern,
    AddedConcern,
    CloseConcern,
    Job,
    VehicleConcern,
    VehicleConcerns,
)
from ves.jobs import JobService
from ves.service import DomainError, canonical, now, validation_reasons
from ves.vehicle_job import JOB_TYPE, concerns

CODE = "from_ai_client"
MOST_OPEN = 50  # For one build, until the person closes some.
MOST = 1000


def part_names(job: Job) -> list[str]:
    """The parts of a build, also those that it could not make."""
    parts = (job.report or {}).get("parts")
    parts = parts if isinstance(parts, list) else []
    return [str(p["name"]) for p in parts if isinstance(p, dict) and p.get("name")]


class ConcernStore:
    def __init__(self, jobs: JobService):
        self.jobs = jobs

    @staticmethod
    def read(db, job_id: str | None = None) -> tuple[list[AddedConcern], list[str]]:
        """The last version of each, oldest first, and the IDs of those that cannot be read."""
        last, lost = {}, set()
        for job, name, version, data in db.execute(
            """SELECT CAST(job_id AS BLOB),CAST(id AS BLOB),version,CAST(data AS BLOB)
               FROM added_concerns WHERE ? IS NULL OR job_id=? ORDER BY rowid""",
            (job_id, job_id),
        ):
            job, name = (v.decode("utf-8", "backslashreplace") for v in (job, name))
            try:
                entry = AddedConcern.model_validate_json(data)
                if (str(entry.job_id), entry.concern.id, entry.version) != (job, name, version):
                    raise ValueError("The entry belongs to another row")
                last[name] = entry
            except ValueError:
                lost.add(name)
        return [e for name, e in last.items() if name not in lost], sorted(lost)

    def all(self, job_id: UUID) -> VehicleConcerns:
        """Those of the report and, in a list of their own, those that AI clients added."""
        found = concerns(self.jobs.get(job_id))
        with self.jobs.projects._connect() as db:
            added, lost = self.read(db, str(job_id))
        return found.model_copy(update={"added": added, "added_unreadable": len(lost)})

    def _save(self, job: Job, request: dict, key: str, change: Callable) -> AddedConcern:
        """The same request gives the same entry again."""
        text = canonical(request | {"job_id": str(job.job_id)})
        with self.jobs.projects._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            done = db.execute("SELECT request,data FROM added_concerns WHERE key=?", (key,))
            if row := done.fetchone():
                if row[0] != text:
                    raise DomainError("idempotency_conflict", "This key has other input", 409)
                try:
                    return AddedConcern.model_validate_json(row[1])
                except ValidationError as error:
                    raise DomainError("concern_unreadable", "This entry is damaged", 409) from error
            entry = change(db)
            db.execute(
                "INSERT INTO added_concerns VALUES (?,?,?,?,?,?)",
                (
                    str(job.job_id),
                    entry.concern.id,
                    entry.version,
                    entry.model_dump_json(),
                    key,
                    text,
                ),
            )
            return entry

    def add(self, job_id: UUID, request: AddConcern) -> AddedConcern:
        job = self.jobs.get(job_id)
        if job.job_type != JOB_TYPE or job.status != "succeeded":
            raise DomainError("no_finished_build", "This job is not a finished vehicle build", 409)
        fields = request.model_dump(exclude={"idempotency_key"})
        known = part_names(job)
        try:
            concern = VehicleConcern(**fields, id=str(uuid4()), code=CODE)
        except ValidationError as error:
            raise DomainError("invalid_concern", validation_reasons(error)) from error

        def change(db):
            if known and concern.part is not None and concern.part not in known:
                message = f"This build has no part {concern.part}. Its parts are "
                message += f"{', '.join(known)}. If yours is not there, leave part out and name it "
                raise DomainError("unknown_part", message + "in the title")
            there, lost = self.read(db, str(job_id))
            waiting = sum(e.state == "open" for e in there) + len(lost)
            if waiting >= MOST_OPEN or len(there) >= MOST:
                message = f"{waiting} added concerns of this build are open. The person decides"
                raise DomainError("concerns_full", message, 409)
            return AddedConcern(job_id=job_id, by="ai", added_at=now(), concern=concern)

        content = {"add": request.model_dump(mode="json")}
        return self._save(job, content, request.idempotency_key, change)

    def close(self, job_id: UUID, concern_id: UUID, request: CloseConcern) -> AddedConcern:
        """For a person only. The entry stays in the list as closed."""
        job = self.jobs.get(job_id)

        def change(db):
            there, lost = self.read(db, str(job_id))
            if str(concern_id) in lost:
                raise DomainError("concern_unreadable", "This entry is damaged", 409)
            old = next((e for e in there if e.concern.id == str(concern_id)), None)
            if old is None:
                raise DomainError("not_found", "An AI client added no such concern", 404)
            if old.version != request.expected_version:
                message = "This concern has changed. Read it again"
                raise DomainError("stale_version", message, 409)
            if old.state == "closed":
                raise DomainError("already_closed", "This concern is closed", 409)
            closed = {"state": "closed", "version": old.version + 1, "closed_at": now()}
            return AddedConcern(**(old.model_dump() | closed | {"reason": request.reason}))

        content = {"close": request.model_dump(mode="json"), "concern_id": str(concern_id)}
        return self._save(job, content, request.idempotency_key, change)
