"""Local REST adapter. No separate rules and no arbitrary file/shell endpoints."""

import os
import secrets
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from ves.assembly import Finding
from ves.capabilities import capabilities
from ves.contracts import Command, CommandResult, CreateProject, Snapshot
from ves.service import DomainError, ProjectService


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
            if size > 64 * 1024:
                response = JSONResponse(
                    status_code=413, content={"error": "Request exceeds 64 KiB"}
                )
                return await response(scope, receive, send)
            messages.append(message)
            if message["type"] == "http.disconnect" or not message.get("more_body", False):
                break

        async def replay():
            if messages:
                return messages.pop(0)
            return await receive()

        return await self.app(scope, replay, send)


def create_app(root: Path | None = None, token: str | None = None) -> FastAPI:
    token = token or os.environ.get("VES_API_TOKEN")
    if not token or len(token) < 32:
        raise ValueError("VES_API_TOKEN must contain at least 32 characters")
    store = ProjectService(root or Path(os.environ.get("VES_DATA_DIR", "Build/projects")))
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
    )
    app.add_middleware(BodyLimit)

    @app.exception_handler(DomainError)
    async def domain_error(_request: Request, error: DomainError):
        return JSONResponse(status_code=error.status, content={"error": error.as_dict()})

    @app.get("/v1/capabilities")
    def get_capabilities():
        return capabilities()

    @app.get("/v1/openapi.json")
    def schema():
        return app.openapi()

    @app.post("/v1/projects", response_model=Snapshot)
    def create_project(request: CreateProject):
        return store.create_project(request)

    @app.get("/v1/projects/{project_id}/snapshot", response_model=Snapshot)
    def get_project(project_id: UUID, revision: int | None = Query(default=None, ge=0)):
        return store.get_project(project_id, revision)

    @app.get("/v1/projects/{project_id}/findings", response_model=list[Finding])
    def inspect_assembly(project_id: UUID, revision: int | None = Query(default=None, ge=0)):
        return store.inspect(project_id, revision)

    @app.post("/v1/projects/{project_id}/commands", response_model=CommandResult)
    def submit_command(project_id: UUID, command: Command):
        if project_id != command.project_id:
            raise DomainError("project_mismatch", "Route and command project IDs differ")
        return store.submit(command)

    return app
