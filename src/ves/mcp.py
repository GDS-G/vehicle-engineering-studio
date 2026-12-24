"""Trusted local stdio only. The client inherits the current OS user's project access."""

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import UUID

from mcp.server.fastmcp import FastMCP

from ves.assembly import Finding
from ves.capabilities import capabilities
from ves.contracts import (
    Command,
    CommandResult,
    CreateProject,
    GraphStatus,
    Job,
    JobRequest,
    KeptFilesList,
    ProjectSummary,
    RevisionSummary,
    Snapshot,
    VehicleCheck,
    VehicleConcerns,
)
from ves.jobs import JobRunner, JobService
from ves.service import ProjectService, default_folder
from ves.vehicle_job import concerns, vehicle_check


def create_server(root: Path | None = None) -> FastMCP:
    service = ProjectService(root or default_folder())
    jobs, runner = JobService(service), JobRunner(service)

    @asynccontextmanager
    async def lifespan(_server):
        runner.start()
        try:
            yield
        finally:
            runner.stop()

    server = FastMCP("Vehicle Engineering Studio", lifespan=lifespan)

    @server.tool()
    def list_capabilities() -> dict[str, Any]:
        """List actual available operations, versions, units and missing milestone gates."""
        return capabilities()

    @server.tool()
    def create_project(name: str, creation_key: str) -> Snapshot:
        """Create draft project; same creation key/input replays revision zero safely."""
        return service.create_project(CreateProject(name=name, creation_key=creation_key))

    @server.tool()
    def list_projects(limit: int = 100, after: str | None = None) -> list[ProjectSummary]:
        """List project IDs, names and current revisions, ordered by ID, at most 500 at a time.

        For the next page, pass the last project ID as after.
        """
        return service.list_projects(limit, UUID(after) if after else None)

    @server.tool()
    def list_revisions(
        project_id: str, limit: int = 100, before: int | None = None
    ) -> list[RevisionSummary]:
        """List revisions, newest first, with their command and UTC time, at most 500 at a time.

        For the next page, pass the last revision as before.
        """
        return service.list_revisions(UUID(project_id), limit, before)

    @server.tool()
    def get_project(project_id: str, revision: int | None = None) -> Snapshot:
        """Read current or historical revision. Does not generate or approve assets."""
        return service.get_project(UUID(project_id), revision)

    @server.tool()
    def submit_command(command: Command) -> CommandResult:
        """Edit the draft spec, checkpoint, assembly, generation graph or outlines, or roll back.

        Needs the base revision and a unique replay key. Units are mm, kg and rad. Assembly
        operations need schema_version 1.1; graph and rollback need 1.2; outlines need 1.3;
        construction, body type, separate tracks and a rounded length need 1.4; tyre
        sizes, and sizes that do not fit together, need 1.5; a front or rear silhouette, a closed
        or named panel line, and the size or tilt of a drawing need 1.6. Rollback restores an
        earlier design as a new revision and keeps all history.

        Rejects stale writes. No vehicle generation, source upload, approval or shell access.
        """
        return service.submit(command)

    @server.tool()
    def inspect_assembly(project_id: str, revision: int | None = None) -> list[Finding]:
        """Report rest-pose socket gaps, misalignment, open sockets and missing artifacts.

        Not a solid fit check.
        """
        return service.inspect(UUID(project_id), revision)

    @server.tool()
    def get_graph_status(project_id: str, revision: int | None = None) -> GraphStatus:
        """List generation graph nodes and which are dirty, both in build order."""
        return service.graph_status(UUID(project_id), revision)

    @server.tool()
    def check_vehicle(
        project_id: str, revision: int | None = None, plan: bool = False
    ) -> VehicleCheck:
        """What a vehicle build of a saved revision would lack or assume, without building it.

        The quick answer is not complete. plan=true finds more and takes seconds.
        """
        return vehicle_check(service, UUID(project_id), revision, plan)

    @server.tool()
    def submit_job(request: JobRequest) -> Job:
        """Queue one allowlisted job or build one graph node. Returns at once; poll get_job.

        list_capabilities gives job types and parameters. The same key and input returns the same
        job. A failed or cancelled job never changes the project.
        """
        return jobs.submit(request)

    @server.tool()
    def get_job(job_id: str) -> Job:
        """Read job status, attempts, error, report and artifact IDs."""
        return jobs.get(UUID(job_id))

    @server.tool()
    def list_jobs(project_id: str, limit: int = 100) -> list[Job]:
        """List a project's jobs, newest first."""
        return jobs.list(UUID(project_id), limit)

    @server.tool()
    def cancel_job(job_id: str) -> Job:
        """Cancel a queued or running job. A finished job is returned unchanged."""
        return jobs.cancel(UUID(job_id))

    @server.tool()
    def list_concerns(job_id: str) -> VehicleConcerns:
        """List what a person should look at in a finished vehicle build, without the whole report.

        Each entry is a place that was built with an assumption (unclear) or a flaw of the design.
        High ones come first. They never change the result of the checks.
        """
        return concerns(jobs.get(UUID(job_id)))

    @server.tool()
    def list_kept_files(limit: int = 100) -> KeptFilesList:
        """List files that failed attempts of ended jobs left on the disk, for all projects.

        Only a person can delete them, in the studio or on the command line.
        """
        return jobs.kept_files(limit)

    return server


def main():
    create_server().run(transport="stdio")


if __name__ == "__main__":
    main()
