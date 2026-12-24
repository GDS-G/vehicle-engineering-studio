"""Local REST adapter. No separate rules and no arbitrary file/shell endpoints."""

import json
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from ves.assembly import Finding
from ves.capabilities import capabilities
from ves.contracts import (
    MAX_REQUEST_BYTES,
    Command,
    CommandResult,
    CreateProject,
    GraphStatus,
    Job,
    JobRequest,
    KeptFilesDeleted,
    KeptFilesList,
    ProjectSummary,
    RevisionSummary,
    Snapshot,
    VehicleCheck,
    VehicleConcerns,
)
from ves.jobs import JobRunner, JobService
from ves.service import CheckedFile, DomainError, ProjectService, default_folder
from ves.vehicle_job import concerns, vehicle_check

# SQLite integers are signed 64-bit.
StoredInt = Annotated[int, Query(ge=0, le=2**63 - 1)]
PageSize = Annotated[int, Query(ge=1, le=500)]


class BodyLimit:
    """Bound request bytes before JSON parsing, including chunked requests."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        messages = []
        size = 0
        while True:
            message = await receive()
            size += len(message.get("body", b""))
            if size > MAX_REQUEST_BYTES:
                response = JSONResponse(status_code=413, content={"error": "Request exceeds 4 MiB"})
                return await response(scope, receive, send)
            messages.append(message)
            if message["type"] == "http.disconnect" or not message.get("more_body", False):
                break

        async def replay():
            if messages:
                return messages.pop(0)
            return await receive()

        return await self.app(scope, replay, send)


class FileReply(StreamingResponse):
    """Send a checked file block by block, and close it however the reply ends."""

    def __init__(self, file: CheckedFile, headers: dict[str, str]):
        self.file = file
        headers = {**headers, "Content-Length": str(file.size_bytes)}
        super().__init__(file, headers=headers, media_type="application/octet-stream")

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.file.close()


def create_app(
    root: Path | None = None, token: str | None = None, run_jobs: bool = True
) -> FastAPI:
    token = token or os.environ.get("VES_API_TOKEN")
    if not token or len(token) < 32:
        raise ValueError("VES_API_TOKEN must contain at least 32 characters")
    store = ProjectService(root or default_folder())
    jobs, runner = JobService(store), JobRunner(store)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if run_jobs:
            runner.start()
        yield
        runner.stop()

    bearer = HTTPBearer(auto_error=False)

    def authorize(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
        if not credentials or not secrets.compare_digest(
            credentials.credentials.encode("utf-8"), token.encode("utf-8")
        ):
            raise HTTPException(status_code=403, detail="Invalid or missing bearer token")

    app = FastAPI(
        title="Vehicle Engineering Studio",
        version="0.1.0.dev1",
        dependencies=[Depends(authorize)],
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.add_middleware(BodyLimit)

    @app.exception_handler(DomainError)
    async def domain_error(_request: Request, error: DomainError):
        return JSONResponse(status_code=error.status, content={"error": error.as_dict()})

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, error: RequestValidationError):
        # The rejected value is left out: NaN and lone surrogates cannot be encoded.
        detail = [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in error.errors()]
        return Response(json.dumps({"detail": detail}), 422, media_type="application/json")

    @app.get("/v1/capabilities")
    def get_capabilities():
        return capabilities()

    @app.get("/v1/openapi.json")
    def schema():
        return app.openapi()

    @app.post("/v1/projects", response_model=Snapshot)
    def create_project(request: CreateProject):
        return store.create_project(request)

    @app.get("/v1/projects", response_model=list[ProjectSummary])
    def list_projects(limit: PageSize = 100, after: UUID | None = None):
        return store.list_projects(limit, after)

    @app.get("/v1/projects/{project_id}/revisions", response_model=list[RevisionSummary])
    def list_revisions(project_id: UUID, limit: PageSize = 100, before: StoredInt | None = None):
        return store.list_revisions(project_id, limit, before)

    @app.get("/v1/projects/{project_id}/snapshot", response_model=Snapshot)
    def get_project(project_id: UUID, revision: StoredInt | None = None):
        return store.get_project(project_id, revision)

    @app.get("/v1/projects/{project_id}/findings", response_model=list[Finding])
    def inspect_assembly(project_id: UUID, revision: StoredInt | None = None):
        return store.inspect(project_id, revision)

    @app.post("/v1/projects/{project_id}/commands", response_model=CommandResult)
    def submit_command(project_id: UUID, command: Command):
        if project_id != command.project_id:
            raise DomainError("project_mismatch", "Route and command project IDs differ")
        return store.submit(command)

    @app.get("/v1/projects/{project_id}/graph", response_model=GraphStatus)
    def graph_status(project_id: UUID, revision: StoredInt | None = None):
        return store.graph_status(project_id, revision)

    @app.get("/v1/projects/{project_id}/vehicle-check", response_model=VehicleCheck)
    def check_vehicle(project_id: UUID, revision: StoredInt | None = None, plan: bool = False):
        """What a vehicle build would lack or assume. plan=true finds more and takes seconds."""
        return vehicle_check(store, project_id, revision, plan)

    @app.post("/v1/projects/{project_id}/jobs", response_model=Job, status_code=202)
    def submit_job(project_id: UUID, request: JobRequest):
        if project_id != request.project_id:
            raise DomainError("project_mismatch", "Route and job project IDs differ")
        return jobs.submit(request)

    @app.get("/v1/projects/{project_id}/jobs", response_model=list[Job])
    def list_jobs(project_id: UUID, limit: PageSize = 100):
        return jobs.list(project_id, limit)

    @app.get("/v1/jobs/{job_id}", response_model=Job)
    def get_job(job_id: UUID):
        return jobs.get(job_id)

    @app.get(
        "/v1/jobs/{job_id}/artifacts/{name}",
        response_class=Response,
        responses={200: {"content": {"application/octet-stream": {}}}},
    )
    def get_job_artifact(job_id: UUID, name: str):
        """One checked output file. It is always a download, so a browser never opens it here."""
        filename = quote(name, safe="", errors="replace")
        return FileReply(
            jobs.artifact(job_id, name),
            {
                "Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.post("/v1/jobs/{job_id}/cancel", response_model=Job)
    def cancel_job(job_id: UUID):
        return jobs.cancel(job_id)

    @app.get("/v1/jobs/{job_id}/concerns", response_model=VehicleConcerns)
    def list_concerns(job_id: UUID):
        """What a person should look at in a finished vehicle build, high ones first."""
        return concerns(jobs.get(job_id))

    @app.get("/v1/kept-files", response_model=KeptFilesList)
    def list_kept_files(limit: PageSize = 500):
        """Files that ended jobs of all projects left on the disk."""
        return jobs.kept_files(limit)

    @app.delete("/v1/jobs/{job_id}/kept-files", response_model=KeptFilesDeleted)
    def delete_kept_files(job_id: UUID):
        """Delete what the attempts of one ended job left. Repeating it does no harm."""
        return jobs.delete_kept_files(job_id)

    return app
