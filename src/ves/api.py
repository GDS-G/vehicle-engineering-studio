"""Local REST adapter. No separate rules and no arbitrary file/shell endpoints."""

import json
import os
import re
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from ves import rule_job
from ves.assembly import Digest, Finding
from ves.buildrules.book import Deviation
from ves.buildrules.rules import Rule, RuleId
from ves.capabilities import capabilities
from ves.concern_store import ConcernStore
from ves.contracts import (
    MAX_REQUEST_BYTES,
    AcceptDeviation,
    ActivateRule,
    ActivityList,
    AddedConcern,
    BuildRules,
    BuildRulesReport,
    ChangeRule,
    CloseConcern,
    Command,
    CommandResult,
    ConfirmRule,
    CreateProject,
    Deviations,
    Drawing,
    DrawingDeleted,
    DrawingList,
    DrawingsDeleted,
    DrawnView,
    FileName,
    GraphStatus,
    Job,
    JobRequest,
    KeptFilesDeleted,
    KeptFilesList,
    PlacedDrawing,
    PlaceDrawing,
    ProjectSummary,
    ProposeRule,
    ReplaceRule,
    RevisionSummary,
    RuleFindings,
    SetDrawingAccess,
    SetSettings,
    Settings,
    SettleDeviation,
    Snapshot,
    Storage,
    VehicleCheck,
    VehicleConcerns,
)
from ves.drawings import DrawingService
from ves.jobs import JobRunner, JobService
from ves.rule_store import RuleStore
from ves.service import CheckedFile, DomainError, ProjectService, default_folder
from ves.vehicle_job import vehicle_check

# SQLite integers are signed 64-bit.
StoredInt = Annotated[int, Query(ge=0, le=2**63 - 1)]
PageSize = Annotated[int, Query(ge=1, le=500)]


# The bytes of a drawing. This route checks the token first and then writes them straight to a file.
DRAWING_BYTES = re.compile(r"/v1/projects/[^/]+/drawings/[^/]+")


class BodyLimit:
    """Bound request bytes before JSON parsing, including chunked requests."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        drawing = scope.get("method") == "PUT" and DRAWING_BYTES.fullmatch(scope["path"])
        if scope["type"] != "http" or drawing:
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

    def __init__(
        self, file: CheckedFile, headers: dict[str, str], media_type="application/octet-stream"
    ):
        self.file = file
        headers = {**headers, "Content-Length": str(file.size_bytes)}
        super().__init__(file, headers=headers, media_type=media_type)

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
    jobs, runner, drawings = JobService(store), JobRunner(store), DrawingService(store)
    rules = RuleStore(store, "api")
    added = ConcernStore(jobs)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        drawings.clear_left()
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
        return added.all(job_id)

    @app.post("/v1/jobs/{job_id}/added-concerns/{concern_id}/close", response_model=AddedConcern)
    def close_concern(job_id: UUID, concern_id: UUID, request: CloseConcern):
        """Close a concern that an AI client added. For a person only."""
        return added.close(job_id, concern_id, request)

    @app.get("/v1/kept-files", response_model=KeptFilesList)
    def list_kept_files(limit: PageSize = 500):
        """Files that ended jobs of all projects left on the disk."""
        return jobs.kept_files(limit)

    @app.delete("/v1/jobs/{job_id}/kept-files", response_model=KeptFilesDeleted)
    def delete_kept_files(job_id: UUID):
        """Delete what the attempts of one ended job left. Repeating it does no harm."""
        return jobs.delete_kept_files(job_id)

    @app.get("/v1/settings", response_model=Settings)
    def get_settings():
        return drawings.settings()

    @app.put("/v1/settings", response_model=Settings)
    def change_settings(change: SetSettings):
        return drawings.change_settings(change)

    @app.get("/v1/storage", response_model=Storage)
    def get_storage():
        """Disk space by use, for all projects."""
        return drawings.storage(jobs)

    @app.get("/v1/activity", response_model=ActivityList)
    def get_activity(
        project_id: UUID | None = None, limit: PageSize = 100, deletions: bool = False
    ):
        """Pictures that AI clients read, and what was deleted by whom, newest first."""
        return store.activity(project_id, limit, deletions)

    @app.get("/v1/projects/{project_id}/drawings", response_model=DrawingList)
    def list_drawings(project_id: UUID):
        return drawings.list(project_id)

    @app.put("/v1/projects/{project_id}/drawings/{sha256}", response_model=Drawing)
    async def keep_drawing(project_id: UUID, sha256: Digest, name: FileName, request: Request):
        """Keep one PNG, JPEG or WebP picture. The body is its bytes, at most 64 MiB."""
        incoming = await run_in_threadpool(drawings.receive, project_id, sha256, name)
        try:
            block = bytearray()
            async for data in request.stream():
                block += data
                if len(block) >= 1024 * 1024:
                    await run_in_threadpool(incoming.write, bytes(block))
                    block.clear()
            await run_in_threadpool(incoming.write, bytes(block))
            return await run_in_threadpool(incoming.finish)
        finally:
            incoming.close()

    @app.get(
        "/v1/projects/{project_id}/drawings/{sha256}",
        response_class=Response,
        responses={200: {"content": {"image/png": {}, "image/jpeg": {}, "image/webp": {}}}},
    )
    def get_drawing(project_id: UUID, sha256: Digest):
        drawing, file = drawings.open(project_id, sha256)
        headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"}
        return FileReply(file, headers, drawing.media_type)

    @app.delete("/v1/projects/{project_id}/drawings/{sha256}", response_model=DrawingDeleted)
    def delete_drawing(project_id: UUID, sha256: Digest, in_use: bool = False):
        """Delete one drawing. in_use=true also deletes one that a view or outline names."""
        return drawings.delete(project_id, sha256, in_use)

    @app.delete("/v1/projects/{project_id}/unused-drawings", response_model=DrawingsDeleted)
    def delete_unused_drawings(project_id: UUID):
        return drawings.delete_unused(project_id)

    @app.put("/v1/projects/{project_id}/drawing-views/{view}", response_model=PlacedDrawing)
    def place_drawing(project_id: UUID, view: DrawnView, change: PlaceDrawing):
        """Lay a kept drawing into a view, or move it there."""
        return drawings.place(project_id, view, change)

    @app.delete("/v1/projects/{project_id}/drawing-views/{view}", response_model=DrawingList)
    def clear_view(project_id: UUID, view: DrawnView, expected_version: StoredInt):
        """Take the drawing out of a view. The project still keeps it."""
        return drawings.clear_view(project_id, view, expected_version)

    @app.put("/v1/projects/{project_id}/drawing-access", response_model=DrawingList)
    def share_drawings(project_id: UUID, access: SetDrawingAccess):
        """Whether AI clients may see the drawings of this project. For a person only."""
        return drawings.share(project_id, access.ai_may_see)

    @app.get("/v1/build-rules", response_model=BuildRules)
    def list_build_rules():
        """How vehicles are built: the public rules and those of this data folder."""
        return rules.rules()

    # Whoever holds the token of this service counts as a person.
    @app.post("/v1/build-rules", response_model=Rule)
    def add_build_rule(request: ProposeRule):
        return rules.propose("person", request)

    @app.put("/v1/build-rules/{rule_id}", response_model=Rule)
    def change_build_rule(rule_id: RuleId, request: ChangeRule):
        return rules.change("person", rule_id, request)

    @app.post("/v1/build-rules/{rule_id}/confirm", response_model=Rule)
    def confirm_build_rule(rule_id: RuleId, request: ActivateRule):
        return rules.confirm(rule_id, request)

    @app.post("/v1/build-rules/{rule_id}/withdraw", response_model=Rule)
    def withdraw_build_rule(rule_id: RuleId, request: ConfirmRule):
        """Refuse a proposed rule, or end one of this data folder. Its versions are kept."""
        return rules.withdraw(rule_id, request)

    @app.post("/v1/build-rules/{rule_id}/replace", response_model=Rule)
    def replace_build_rule(rule_id: RuleId, request: ReplaceRule):
        return rules.replace(rule_id, request)

    @app.get("/v1/projects/{project_id}/deviations", response_model=Deviations)
    def list_deviations(project_id: UUID):
        """What was accepted for the vehicle of this project, although it breaks a build rule."""
        return rules.deviations(project_id)

    @app.post("/v1/projects/{project_id}/deviations", response_model=Deviation)
    def accept_deviation(project_id: UUID, request: AcceptDeviation):
        """Accept one finding of a report for the vehicle of this project. For a person only."""
        return rule_job.accept(jobs, rules, project_id, request)

    @app.get("/v1/jobs/{job_id}/build-rules", response_model=BuildRulesReport)
    def get_rule_report(job_id: UUID):
        """What a build-rules-check job found, rule by rule."""
        return rule_job.overview(jobs, job_id)

    @app.get("/v1/jobs/{job_id}/build-rules/{rule_id}", response_model=RuleFindings)
    def get_rule_findings(
        job_id: UUID, rule_id: RuleId, limit: Annotated[int, Query(ge=1, le=6000)] = 1000
    ):
        return rule_job.findings(jobs, job_id, rule_id, limit)

    @app.post(
        "/v1/projects/{project_id}/deviations/{deviation_id}/settle", response_model=Deviation
    )
    def settle_deviation(project_id: UUID, deviation_id: UUID, request: SettleDeviation):
        return rules.settle(project_id, deviation_id, request)

    return app
